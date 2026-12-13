"""Build the profile-specific card runtime. Does not generate a camera update."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.check_mn103_lut import X,checked
from tools import stock_identity

BASE,LIMIT=0x7e12a000,0x7e12f000
STAGE1_BASE,STAGE1_LIMIT=0x7e128010,BASE
MAIN_BASE=stock_identity.MAIN_BASE
MAIN_SHA256=stock_identity.STOCK_HASH


def build_stage1(out, stock):
    """Produce a decoded research overlay, never an updater container."""
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    stock=Path(stock).read_bytes()
    # Before any patch or relocation: whole-image SHA-256, model/version profile,
    # every patch point and the erased candidate region, or nothing happens.
    identity=stock_identity.verify(stock)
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
    checked([X/'mn10300-elf-objcopy','-O','binary',elf,flat])
    initialized=symbols['_ep5_stage1_initialized_end']-STAGE1_BASE
    memory=symbols['_ep5_stage1_memory_end']-STAGE1_BASE
    if not 0<initialized<=memory<=STAGE1_LIMIT-STAGE1_BASE:raise ValueError('invalid stage1 span')
    raw=flat.read_bytes()
    if len(raw)>initialized:raise ValueError('unexpected stage1 flat span')
    raw+=bytes(memory-len(raw))
    edits=[]
    def edit(address,expected,replacement,label):
        nonlocal stock
        offset=address-MAIN_BASE
        if len(expected)!=len(replacement) or stock[offset:offset+len(expected)]!=expected:
            raise ValueError('stock bytes differ: '+label)
        edits.append(dict(address=hex(address),before=expected.hex(),after=replacement.hex(),label=label))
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
    edit(STAGE1_BASE,b'\xff'*len(raw),raw,'Stage1 initialized image and zeroed BSS')
    (out/'stage1.bin').write_bytes(raw)
    (out/'MAIN.overlay.bin').write_bytes(stock)
    report=dict(base=hex(STAGE1_BASE),initialized_bytes=initialized,memory_bytes=memory,
        symbols={k:hex(v) for k,v in symbols.items()},edits=edits[:-1],
        main_sha256=MAIN_SHA256,identity=identity,overlay_sha256=hashlib.sha256(stock).hexdigest(),
        stage1_sha256=hashlib.sha256(raw).hexdigest(),elf_sha256=hashlib.sha256(elf.read_bytes()).hexdigest(),
        installable=False,physical_camera_test=False,
        source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
            [*sources,ROOT/'firmware/core/stage1.ld',*sorted((ROOT/'firmware/core').glob('*.h')),ROOT/'firmware/film.h',ROOT/'firmware/lut.h',Path(__file__)]})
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
    files=[*sources,*sorted((ROOT/'firmware/core').glob('*.h')),ROOT/'firmware/core/native_runtime.ld',
           ROOT/'firmware/core/plugin_config.h',ROOT/'firmware/film.h',ROOT/'firmware/lut.h',
           ROOT/'plugins/lut/lut_plugin.h',ROOT/'tools/build_native_core.py']
    report=dict(load_base=hex(BASE),initialized_bytes=initialized,memory_bytes=memory,entry_offset=entry,
                sha256=hashlib.sha256(payload).hexdigest(),package_bytes=len(payload),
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
