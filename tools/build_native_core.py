"""Build the profile-specific card runtime. Does not generate a camera update."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import zlib

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.check_mn103_lut import X,checked
from tools import stock_identity
from tools.build_ui_static import UI_BASE, UI_LIMIT, build_ui_static

BASE,LIMIT=0x7e12a000,0x7e12f000
STAGE1_BASE,STAGE1_LIMIT=0x7e128010,BASE
MAIN_BASE=stock_identity.MAIN_BASE
MAIN_SHA256=stock_identity.STOCK_HASH
CORE_SLOT_BYTES=LIMIT-BASE
ARENA_BASE,ARENA_LIMIT=0x7e12f000,0x7e130000
ZERO_ISLAND=(UI_LIMIT,STAGE1_BASE)
UI_EDGE=(0x7e120074,bytes.fromhex('dfc00c'))  # stock ret [d2,d3],12 above the hole


def aligned_words_into(image,low,high):
    """Return (offset, value) for every 4-byte-aligned word inside [low,high).

    A real aligned pointer table is the one thing a static UI region must never
    collide with, and it is cheap to exclude on every build; the full
    any-alignment classification lives in tools/audit_ui_memory.py and
    tools/audit_ui_final.py.
    """
    found=[]
    for offset in range(0,len(image)-3,4):
        value=int.from_bytes(image[offset:offset+4],'little')
        if low<=value<high:found.append((offset,value))
    return found


def check_boot_probe_order(disassembly):
    """Fail the build unless the FILEFGND veneer announces the boot first.

    The probe must be the only call to itself in the image, the first call of
    `_ep5_file_entry`, and it must come before the stock file receive and the
    loader tick. `save_all` must bracket it, because stock callers may rely on
    mdr and MN103 GCC does not preserve mdr around mul/div. Disassembly, not a
    source grep: this is what the shipped image does.
    """
    call=re.compile(r'\bcalls?\s+[0-9a-f]+\s+<([^>]+)>')
    blocks=[]
    for line in disassembly:
        header=re.match(r'^([0-9a-f]+) <([^>]+)>:',line)
        if header:
            blocks.append((header.group(2),[]))
        elif blocks:
            blocks[-1][1].append(line)
    image=[line for _,lines in blocks for line in lines]
    calls=[m.group(1) for line in image if (m:=call.search(line))]
    if calls.count('_ep5_core_boot_probe')!=1:
        raise ValueError('expected exactly one call to the boot probe, found %d'
                         %calls.count('_ep5_core_boot_probe'))
    body=dict(blocks).get('_ep5_file_entry')
    if not body:
        raise ValueError('the FILEFGND veneer _ep5_file_entry is missing')
    instructions=[]
    for line in body:
        m=re.match(r'^[0-9a-f]+:\t[0-9a-f ]+\t(\S+)\t?(.*)$',line)
        if m:
            instructions.append('%s\t%s'%(m.group(1),m.group(2).strip()))
    order=[m.group(1) for line in body if (m:=call.search(line))]
    for needed in ('_ep5_core_boot_probe','_ep5_native_file_receive','_ep5_core_file_tick'):
        if needed not in order:
            raise ValueError('the veneer no longer calls '+needed)
    if order[0]!='_ep5_core_boot_probe':
        raise ValueError('the probe is not the first call of the veneer: '+', '.join(order))
    if order.index('_ep5_native_file_receive')!=1:
        raise ValueError('the stock file receive is not the call after the probe')
    if order.index('_ep5_core_file_tick')<2:
        raise ValueError('the loader tick moved before the file receive')
    first=instructions[0] if instructions else ''
    if not first.startswith('add\t-64,sp'):
        raise ValueError('the probe is not bracketed by save_all: '+first)
    saves=[i for i,x in enumerate(instructions) if x.startswith('mov\tmdr,d0')]
    restores=[i for i,x in enumerate(instructions) if x.startswith('mov\t(56,sp),d0')]
    probe=next((i for i,x in enumerate(instructions) if '<_ep5_core_boot_probe>' in x),None)
    receive=next((i for i,x in enumerate(instructions) if '<_ep5_native_file_receive>' in x),None)
    if probe is None or receive is None or not saves or not restores:
        raise ValueError('the veneer lost the probe, the receive or the mdr pair')
    if not saves[0]<probe<restores[0]<receive:
        raise ValueError('mdr is not saved and restored around the probe call')
    return dict(probe_calls=1,veneer_calls=order[:3],mdr_saved=True)


def build_stage1(out, stock, ui_static=None):
    """Produce a decoded research overlay, never an updater container.

    The overlay carries two static regions next to the eight stock patch sites:
    Stage1 at 0x7e128010 and, since W11, the camera-UI module at EP5_UI_BASE
    (the W10 safe region). `ui_static` may name an already built directory; by
    default the UI static image is built into `out/ui-static` with the same
    assertions as `tools/build_ui_static.py`.
    """
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    stock=Path(stock).read_bytes()
    original=stock
    # Before any patch or relocation: whole-image SHA-256, model/version profile,
    # every patch point and the erased candidate region, or nothing happens.
    identity=stock_identity.verify(stock)
    if ui_static is None:
        ui=build_ui_static(out/'ui-static')
        ui_static=out/'ui-static'
    else:
        ui=json.loads((Path(ui_static)/'ui-static.json').read_text())
    ui_raw=(Path(ui_static)/'ui-static.bin').read_bytes()
    if hashlib.sha256(ui_raw).hexdigest()!=ui['bin_sha256']:
        raise ValueError('UI static image does not match its manifest')
    if (ui['base'],ui['limit'])!=(UI_BASE,UI_LIMIT):
        raise ValueError('UI static image was not linked at the declared region')
    if ui['memory_bytes']>UI_LIMIT-UI_BASE or ui['module_memory_bytes']>UI_LIMIT-UI_BASE:
        raise ValueError('UI does not fit the safe region')
    if len(ui_raw)>UI_LIMIT-UI_BASE:
        raise ValueError('UI initialized image is larger than the safe region')
    sources=[ROOT/'firmware'/name for name in ('core/native_veneers.S','core/stage1.c',
        'core/bootstrap.c','core/boot_policy.c','core/boot_status.c','core/ep5_rec_io.S',
        'ep5_art_finish.S','core/runtime.c')]
    flags=['-std=c99','-Os','-mno-am33','-ffreestanding','-fno-builtin','-fno-pic','-fno-common',
           '-fno-tree-loop-distribute-patterns','-ffunction-sections','-fdata-sections',
           '-Wall','-Wextra','-Werror','-nostdlib','-Wl,--gc-sections,--no-undefined']
    elf,flat=out/'stage1.elf',out/'stage1.flat'
    checked([X/'mn10300-elf-gcc',*flags,*sources,'-T',ROOT/'firmware/core/stage1.ld','-lgcc','-o',elf])
    symbols={line.split()[-1]:int(line.split()[0],16) for line in checked([X/'mn10300-elf-nm','-n',elf]).splitlines()
             if len(line.split())==3}
    plain=checked([X/'mn10300-elf-objdump','-d','-m','mn10300',elf]).splitlines()[3:]
    am33=checked([X/'mn10300-elf-objdump','-d','-m','am33-2',elf]).splitlines()[3:]
    if plain!=am33:raise ValueError('non-MN103 instructions in stage1')
    (out/'stage1.s').write_text('\n'.join(plain)+'\n')
    probe_order=check_boot_probe_order(plain)
    checked([X/'mn10300-elf-objcopy','-O','binary',elf,flat])
    initialized=symbols['_ep5_stage1_initialized_end']-STAGE1_BASE
    memory=symbols['_ep5_stage1_memory_end']-STAGE1_BASE
    if not 0<initialized<=memory<=STAGE1_LIMIT-STAGE1_BASE:raise ValueError('invalid stage1 span')
    raw=flat.read_bytes()
    if len(raw)>initialized:raise ValueError('unexpected stage1 flat span')
    raw+=bytes(memory-len(raw))
    edits=[];regions=[]
    def edit(address,expected,replacement,label,bucket=None):
        nonlocal stock
        offset=address-MAIN_BASE
        if len(expected)!=len(replacement) or stock[offset:offset+len(expected)]!=expected:
            raise ValueError('stock bytes differ: '+label)
        (edits if bucket is None else bucket).append(dict(address=hex(address),before=expected.hex(),after=replacement.hex(),label=label))
        stock=stock[:offset]+replacement+stock[offset+len(expected):]
    def jump(address,before,symbol):
        target=symbols[symbol]
        edit(address,bytes.fromhex(before),b'\xdc'+struct.pack('<i',target-address)+b'\xcb'*(len(bytes.fromhex(before))-5),symbol)
    # The jump table is the identity table: same pinned addresses and bytes.
    for address,expected,label in stock_identity.PATCH_SITES[:7]:jump(address,expected,label)
    address,expected,label=stock_identity.PATCH_SITES[7]
    edit(address,bytes.fromhex(expected),bytes.fromhex('9501cbcbcbcb'),label)
    cave=STAGE1_BASE-MAIN_BASE
    if stock[cave:cave+(0x7e130000-STAGE1_BASE)]!=b'\xff'*(0x7e130000-STAGE1_BASE):
        raise ValueError('candidate code cave is occupied')
    # W11: the UI region must be erased stock flash that the boot copy carries
    # in, its lower edge must still be the stock `ret` that ends the function
    # above it, the separating zero island must be intact, and no 4-byte-aligned
    # word may point into the window. Only then is the static image written.
    ui_offset=UI_BASE-MAIN_BASE
    ui_span=UI_LIMIT-UI_BASE
    if stock[ui_offset:ui_offset+ui_span]!=b'\xff'*ui_span:
        raise ValueError('UI safe region is not erased in the exact stock image')
    edge=UI_EDGE[0]-MAIN_BASE
    if stock[edge:edge+len(UI_EDGE[1])]!=UI_EDGE[1]:
        raise ValueError('UI region lower edge is not the stock ret')
    if stock[ZERO_ISLAND[0]-MAIN_BASE:ZERO_ISLAND[1]-MAIN_BASE]!=b'\x00'*(ZERO_ISLAND[1]-ZERO_ISLAND[0]):
        raise ValueError('UI region upper edge lost its zero island')
    if UI_LIMIT>STAGE1_BASE:
        raise ValueError('UI region overlaps the Stage1 window')
    references=aligned_words_into(stock,UI_BASE,UI_LIMIT)
    if references:
        raise ValueError('the stock image points into the UI region at %#x' % (MAIN_BASE+references[0][0]))
    edit(UI_BASE,b'\xff'*len(ui_raw),ui_raw,'W11 UI static module (EP5_UI_BASE)',regions)
    edit(STAGE1_BASE,b'\xff'*len(raw),raw,'Stage1 initialized image and zeroed BSS',regions)
    # Nothing outside the declared edits and regions may differ from stock.
    declared=bytearray(len(stock))
    for entry in (*edits,*regions):
        start=int(entry['address'],16)-MAIN_BASE
        declared[start:start+len(entry['after'])//2]=b'\x01'*(len(entry['after'])//2)
    stray=[i for i,(before,after) in enumerate(zip(original,stock)) if before!=after and not declared[i]]
    if stray:
        raise ValueError('overlay changed undeclared stock bytes at %#x' % (MAIN_BASE+stray[0]))
    (out/'stage1.bin').write_bytes(raw)
    (out/'MAIN.overlay.bin').write_bytes(stock)
    assertions=dict(ui_fits_safe_region=ui['memory_bytes']<=UI_LIMIT-UI_BASE,
        ui_module_need_bytes=ui['module_memory_bytes'],ui_static_memory_bytes=ui['memory_bytes'],
        ui_region_bytes=UI_LIMIT-UI_BASE,ui_region_erased_in_stock=True,
        ui_lower_edge_is_stock_ret=True,ui_zero_island_intact=True,
        ui_aligned_references=len(references),ui_outside_arena=True,
        arena_bytes=ARENA_LIMIT-ARENA_BASE,abi_v1_layout_changed=False,
        unchanged_bytes_only_within_declared_edits=True,ui_region_within_boot_copy=0x7e110000<=UI_BASE<UI_LIMIT<=0x7e1c1800)
    report=dict(base=hex(STAGE1_BASE),initialized_bytes=initialized,memory_bytes=memory,
        boot_probe_order=probe_order,
        symbols={k:hex(v) for k,v in symbols.items()},edits=edits,regions=regions,
        ui=dict(base=hex(UI_BASE),limit=hex(UI_LIMIT),entry=hex(ui['entry']),
            initialized_bytes=ui['initialized_bytes'],bss_bytes=ui['bss_bytes'],
            memory_bytes=ui['memory_bytes'],module_memory_bytes=ui['module_memory_bytes'],
            bin_sha256=ui['bin_sha256'],elf_sha256=ui['elf_sha256'],
            bss_cleared_by=ui['bss_cleared_by'],source_sha256=ui['source_sha256']),
        assertions=assertions,
        main_sha256=MAIN_SHA256,identity=identity,overlay_sha256=hashlib.sha256(stock).hexdigest(),
        stage1_sha256=hashlib.sha256(raw).hexdigest(),elf_sha256=hashlib.sha256(elf.read_bytes()).hexdigest(),
        installable=False,physical_camera_test=False,
        source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
            [*sources,ROOT/'firmware/core/stage1.ld',*sorted((ROOT/'firmware/core').glob('*.h')),ROOT/'firmware/film.h',ROOT/'firmware/lut.h',Path(__file__),ROOT/'tools/build_ui_static.py']})
    (out/'manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


def build_runtime(out):
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    sources=[ROOT/'firmware'/name for name in ('core/native_runtime.c','core/ep5_rec.c',
        'core/startup.c','core/module_manager.c','core/photo_core.c','core/plugin_loader.c',
        'core/boot_policy.c','core/dma_guard.c','core/runtime.c','film.c')]
    flags=['-std=c99','-Os','-mno-am33','-ffreestanding','-fno-builtin','-fno-pic','-fno-common',
           '-fno-tree-loop-distribute-patterns','-ffunction-sections','-fdata-sections',
           '-Wall','-Wextra','-Werror','-nostdlib','-Wl,--gc-sections,--no-undefined']
    elf,flat=out/'core.elf',out/'core.flat'
    checked([X/'mn10300-elf-gcc',*flags,*sources,'-T',ROOT/'firmware/core/native_runtime.ld','-lgcc','-o',elf])
    symbols={line.split()[-1]:int(line.split()[0],16) for line in checked([X/'mn10300-elf-nm','-n',elf]).splitlines()
             if len(line.split())==3}
    plain=checked([X/'mn10300-elf-objdump','-d','-m','mn10300',elf]).splitlines()[3:]
    am33=checked([X/'mn10300-elf-objdump','-d','-m','am33-2',elf]).splitlines()[3:]
    if plain!=am33:raise ValueError('non-MN103 instructions in runtime')
    (out/'core.s').write_text('\n'.join(plain)+'\n')
    checked([X/'mn10300-elf-objcopy','-O','binary',elf,flat])
    initialized=symbols['_ep5_core_initialized_end']-BASE
    memory=symbols['_ep5_core_memory_end']-BASE
    entry=symbols['_ep5_core_start']-BASE
    if not 0<=entry<initialized<=memory<=LIMIT-BASE:raise ValueError('invalid SD core layout')
    raw=flat.read_bytes()
    if len(raw)>initialized:raise ValueError('unexpected flat image span')
    raw+=bytes(initialized-len(raw))
    head=[0x31433545,64,1,0x45108180,BASE,initialized,memory,entry,zlib.crc32(raw),0,0,0,0,0,0,0]
    header=struct.pack('<16I',*head);head[-1]=zlib.crc32(header[:60]);header=struct.pack('<16I',*head)
    payload=header+raw;(out/'CORE.BIN').write_bytes(payload)
    # W11 size gate: the runtime must still fit the reserved 20,480 B slot and
    # the 4 KiB plugin arena is untouched (no UI bytes are linked into the core).
    if memory>CORE_SLOT_BYTES:raise ValueError('runtime memory %d B exceeds the %d B slot' % (memory,CORE_SLOT_BYTES))
    if len(payload)>CORE_SLOT_BYTES:raise ValueError('CORE.BIN %d B exceeds the %d B slot' % (len(payload),CORE_SLOT_BYTES))
    if ARENA_LIMIT-ARENA_BASE!=4096:raise ValueError('the plugin arena is no longer 4 KiB')
    files=[*sources,*sorted((ROOT/'firmware/core').glob('*.h')),ROOT/'firmware/core/native_runtime.ld',
           ROOT/'firmware/core/plugin_config.h',ROOT/'firmware/film.h',ROOT/'firmware/lut.h',
           ROOT/'plugins/lut/lut_plugin.h',ROOT/'tools/build_native_core.py']
    report=dict(load_base=hex(BASE),initialized_bytes=initialized,memory_bytes=memory,entry_offset=entry,
                sha256=hashlib.sha256(payload).hexdigest(),package_bytes=len(payload),
                slot_bytes=CORE_SLOT_BYTES,slot_headroom=CORE_SLOT_BYTES-memory,
                core_bin_limit_bytes=CORE_SLOT_BYTES,arena_bytes=ARENA_LIMIT-ARENA_BASE,
                within_slot=memory<=CORE_SLOT_BYTES,core_bin_within_slot=len(payload)<=CORE_SLOT_BYTES,
                ui_linked_into_core=False,
                elf_sha256=hashlib.sha256(elf.read_bytes()).hexdigest(),
                installable=False,physical_camera_test=False,plain_mn103_instruction_set=True,
                scope='Profile runtime linked to original REC/native APIs; stage1 residency, cache and camera pipeline not yet validated.',
                source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files})
    (out/'manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--stage1-stock',type=Path)
    a=p.parse_args();print(json.dumps(build_stage1(a.out,a.stage1_stock) if a.stage1_stock else build_runtime(a.out),indent=2))
