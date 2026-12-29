"""Build the profile-specific card runtime. Does not generate a camera update."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import sys
import zlib

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.check_mn103_lut import X,checked
from tools import stock_identity, setup_menu_hook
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


def calls_of(disassembly,symbol):
    """Return the direct call targets, in order, of one function body.

    None when the symbol does not appear at all, [] when it has no direct call,
    so a caller can tell a missing function from a function without calls.
    """
    call=re.compile(r'\bcalls?\s+[0-9a-f]+\s+<([^>]+)>')
    order=None
    for line in disassembly:
        header=re.match(r'^[0-9a-f]+ <([^>]+)>:',line)
        if header and not header.group(1).startswith('.'):
            if order is not None: break
            order=[] if header.group(1)==symbol else None
        elif order is not None:
            match=call.search(line)
            if match: order.append(match.group(1))
    return order


def body_lines(disassembly,symbol):
    """Return the instruction lines of one function, ignoring its local labels."""
    body=None
    for line in disassembly:
        header=re.match(r'^[0-9a-f]+ <([^>]+)>:',line)
        if header and not header.group(1).startswith('.'):
            if body is not None: break
            body=[] if header.group(1)==symbol else None
        elif body is not None:
            body.append(line)
    return body


def check_camera_ui_glue(disassembly,symbols):
    """Fail the build unless the Stage1 image owns the W12 activation call point.

    The UI must be started and driven from the file task, before that tick's
    file work, so `_ep5_ui_owner_tick` has to be the first call of
    `_ep5_core_file_tick`. The write veneer, the hook surface and the module
    entry constant are part of the same delivery and are pinned here.
    """
    for needed in ('_ep5_ui_owner_tick','_ep5_ui_owner_event','_ep5_ui_owner_surface',
                   '_ep5_ui_owner_release','_ep5_ui_owner_ops','_ep5_ui_owner_mount',
                   '_ep5_file_write','_ep5_native_file_write'):
        if needed not in symbols:
            raise ValueError('Stage1 is missing the W12 camera-UI glue: '+needed)
    order=calls_of(disassembly,'_ep5_core_file_tick') or []
    if '_ep5_ui_owner_tick' not in order:
        raise ValueError('the file tick never calls the camera-UI call point: %s' %', '.join(order))
    body=body_lines(disassembly,'_ep5_core_file_tick') or []
    ui=next((i for i,line in enumerate(body) if '<_ep5_ui_owner_tick>' in line),None)
    # Before the loader tick and before the first indirect call (ops->file_tick):
    # nothing on this path may touch the card before the service is published and
    # the UI started, and the UI itself runs on the same file task.
    loader=next((i for i,line in enumerate(body) if '<_ep5_bootstrap_tick>' in line),None)
    if loader is None:
        raise ValueError('the file tick no longer drives the loader')
    indirect=[i for i,line in enumerate(body) if re.search(r'\b(calls?|jx)\s+\(',line)]
    if ui is None or ui>loader or (indirect and indirect[0]<ui):
        raise ValueError('the camera-UI call point moved after the loader/file work: %d/%d/%s'
                         %(ui if ui is not None else -1,loader,indirect[:2]))
    write_order=calls_of(disassembly,'_ep5_file_write')
    if write_order!=['_ep5_native_file_write']:
        raise ValueError('the write veneer does not forward to 0x7e29159b: %s' %write_order)
    if symbols['_ep5_native_file_write']!=0x7e29159b:
        raise ValueError('the write veneer target moved: %#x' %symbols['_ep5_native_file_write'])
    return dict(call_point_first_in_file_tick=True,file_tick_calls=order[:4],
                ui_owner_tick=symbols['_ep5_ui_owner_tick'],
                ui_owner_event=symbols['_ep5_ui_owner_event'],
                ui_owner_surface=symbols['_ep5_ui_owner_surface'],
                ui_owner_release=symbols['_ep5_ui_owner_release'],
                write_veneer=symbols['_ep5_file_write'],
                write_target=symbols['_ep5_native_file_write'],
                write_veneer_forward=write_order)


def check_ui_hook_binding(disassembly,symbols):
    """Fail the build unless the W13 stock key hook is really bound.

    The message-loop key dispatch (0x7eab7b61) is the only place the delivered
    image reaches the real controller, so the veneer, its stock target and the
    "no file I/O on the hook path" property are pinned from the linked image.
    The self-drawn page render hook (Disp_LayerCustom) is retired and stays stock.
    """
    needed=('_ep5_ui_owner_key','_ep5_ui_owner_armed',
            '_ep5_ui_owner_queued','_ep5_key_entry',
            '_ep5_native_key_dispatch','_ep5_key_continue')
    for name in needed:
        if name not in symbols:
            raise ValueError('Stage1 is missing the W13 hook binding: '+name)
    if '_ep5_render_entry' in symbols or '_ep5_render_continue' in symbols:
        raise ValueError('Stage1 still carries the retired self-drawn render hook')
    if symbols['_ep5_native_key_dispatch']!=0x7eab7761:
        raise ValueError('the stock key dispatcher moved: %#x'%symbols['_ep5_native_key_dispatch'])
    if symbols['_ep5_key_continue']!=0x7eab7b66:
        raise ValueError('the key continuation moved: %#x'%symbols['_ep5_key_continue'])
    key_calls=calls_of(disassembly,'_ep5_key_entry')
    if key_calls!=['_ep5_ui_owner_key','_ep5_native_key_dispatch']:
        raise ValueError('the key veneer does not ask the owner and then replay the stock '
                         'call: %s'%(key_calls,))
    # save_all ends by moving mdr into d0, so the veneer must reload the event
    # and parameter from its frame before the owner decision.
    key_texts=(body_lines(disassembly,'_ep5_key_entry') or [])
    key_texts=[re.sub(r'\s+',' ',m.group(1).strip()) for line in key_texts
               if (m:=re.match(r'^[0-9a-f]+:\t[0-9a-f ]+\t(.+)$',line))]
    owner_call=next((i for i,x in enumerate(key_texts) if '<_ep5_ui_owner_key>' in x),None)
    if owner_call is None or 'mov (24,sp),d0' not in key_texts[:owner_call] or \
            'mov (28,sp),d1' not in key_texts[:owner_call]:
        raise ValueError('the key veneer does not reload event/parameter after save_all: %s'
                         %key_texts[:6])
    # The key decision may not reach the card: the write veneer blocks in FILEFGND.
    forbidden=re.compile(r'(_ep5_file_|_ep5_native_file_|_ep5_boot_platform|'
                         r'_ep5_core_file_tick|_ep5_ui_owner_tick|_ep5_native_delay)')
    calls=calls_of(disassembly,'_ep5_ui_owner_key') or []
    bad=[name for name in calls if forbidden.search(name)]
    if bad:
        raise ValueError('_ep5_ui_owner_key reaches a card/file entry: %s'%', '.join(bad))
    return dict(key_site='0x7eab7b61',key_target='0x7eab7761',
                key_continue='0x7eab7b66',key_calls=key_calls,
                render_site='stock',self_drawn_render_hook_removed=True,
                ui_owner_key=symbols['_ep5_ui_owner_key'],
                no_file_io_on_hook_path=True)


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


def v2_api_words(raw,symbols,label):
    """Read the published v2 object out of the linked image, word by word.

    The core advertises the camera-UI service through this object, so its exact
    bytes - not a source-level promise - are what the audit has to see: a v1
    header of `sizeof(struct ep5_core_api)`, ABI 1, the profile word, the v1
    capability bits plus EP5_CAP_CAMERA_UI_V2, the v2 size and three non-null
    service pointers.
    """
    address=symbols.get(label)
    if address is None or not BASE<=address<BASE+len(raw):
        return None
    offset=address-BASE
    words=struct.unpack('<10I',raw[offset:offset+40])
    # struct ep5_core_api_v2 on MN103: 6 v1 words (bytes, abi, profile,
    # capabilities, photo_register, photo_unregister), then v2_bytes, then the
    # three additive service pointers.
    v1_bytes,v1_abi,v1_profile,v1_caps=words[:4]
    photo=words[4:6]
    v2_bytes=words[6]
    pointers=words[7:10]
    if not all(photo):
        raise ValueError('published api lost the v1 photo entries')
    expected_caps=0x1|0x2|0x4|0x8|0x10|0x20|0x40  # PHOTO, CFG01, SCRATCH, SEED, FRAME_V1, CAMERA_UI_V2, LUT_AMOUNT
    if v1_bytes!=24 or v1_abi!=1 or v1_profile!=0x45108180 or v2_bytes!=40:
        raise ValueError('published camera-UI api object is malformed: %r' % (words,))
    if (v1_caps&expected_caps)!=expected_caps:
        raise ValueError('published api lost a capability bit: %#x' % v1_caps)
    if not all(pointers):
        raise ValueError('published api is missing a service entry point')
    return dict(address=address,v1_bytes=v1_bytes,v1_abi=v1_abi,v1_profile=v1_profile,
                v1_capabilities=v1_caps,v2_bytes=v2_bytes,
                camera_ui_register=pointers[0],camera_ui_unregister=pointers[1],
                service_query=pointers[2],service_id=2,capability_bit=0x20,
                ui_service_state=symbols.get('_ep5_ui_service_state'),
                ui_tick=symbols.get('_ui_tick'),ui_entry=0x7e120080)


def visible_calls_match(disassembly):
    """The wrapper must forward every stock id to 0x7e66e7f4, directly or via
    the linker absolute symbol."""
    calls=calls_of(disassembly,'_ep5_setup_visible') or []
    return calls==['_ep5_native_setup_visible'] or calls==['0x7e66e7f4']


def check_setup_menu_hook(disassembly,symbols):
    """Fail the build unless the Ticket-06 Setup hook symbols and shapes exist."""
    required=('_ep5_setup_enter','_ep5_setup_visible','_ep5_setup_subpage_event',
              '_ep5_setup_subpage_destroy','_ep5_setup_factory','_ep5_setup_pop',
              '_ep5_ui_owner_key')
    for name in required:
        if name not in symbols:
            raise ValueError('Stage1 is missing the Setup hook symbol: '+name)
    for name in required[:3]:
        address=symbols[name]
        if not STAGE1_BASE<=address<STAGE1_LIMIT:
            raise ValueError(f'{name} is outside the Stage1 window: %#x' %address)
    forbidden=re.compile(r'(_ep5_file_|_ep5_native_file_|_ep5_boot_platform|'
                         r'_ep5_core_file_tick|_ep5_ui_owner_tick|_ep5_native_delay)')
    entry_calls=calls_of(disassembly,'_ep5_setup_enter') or []
    bad=[name for name in entry_calls if forbidden.search(name)]
    if bad:
        raise ValueError('_ep5_setup_enter reaches a card/file entry: '+', '.join(bad))
    impl_calls=calls_of(disassembly,'_ep5_setup_enter_impl') or []
    bad=[name for name in impl_calls if forbidden.search(name)]
    if bad:
        raise ValueError('_ep5_setup_enter reaches a card/file entry: '+', '.join(bad))
    factory_calls=calls_of(disassembly,'_ep5_setup_factory') or []
    if '_ep5_native_setup_factory' not in factory_calls and '0x7eabe21a' not in factory_calls:
        raise ValueError('_ep5_setup_factory does not call the stock page factory 0x7eabe21a')
    destroy_body='\n'.join(body_lines(disassembly,'_ep5_setup_subpage_destroy') or [])
    if not ('_ep5_native_setup_destroy' in destroy_body or '0x7eac1a6a' in destroy_body):
        raise ValueError('Setup subpage destroy does not reach stock 0x7eac1a6a')
    visible_body='\n'.join(body_lines(disassembly,'_ep5_setup_visible') or [])
    stock_text=str(setup_menu_hook.STOCK_VISIBLE)
    if not (visible_calls_match(disassembly) or stock_text in visible_body or
            '%x' %setup_menu_hook.STOCK_VISIBLE in visible_body):
        raise ValueError('_ep5_setup_visible does not forward to the stock predicate')
    key_calls=calls_of(disassembly,'_ep5_ui_owner_key') or []
    bad=[name for name in key_calls if forbidden.search(name)]
    if bad:
        raise ValueError('_ep5_ui_owner_key reaches a card/file entry: '+', '.join(bad))
    visible_calls=calls_of(disassembly,'_ep5_setup_visible') or []
    return dict(callback_symbol='_ep5_setup_enter',
                callback_address=symbols['_ep5_setup_enter'],
                visibility_symbol='_ep5_setup_visible',
                visibility_address=symbols['_ep5_setup_visible'],
                visibility_stock=setup_menu_hook.STOCK_VISIBLE,
                subpage_event_symbol='_ep5_setup_subpage_event',
                subpage_event_address=symbols['_ep5_setup_subpage_event'],
                subpage_destroy_symbol='_ep5_setup_subpage_destroy',
                subpage_destroy_address=symbols['_ep5_setup_subpage_destroy'],
                factory_symbol='_ep5_setup_factory',
                enter_calls=entry_calls,visible_calls=visible_calls,
                no_file_io_on_setup_entry=True,item_id=setup_menu_hook.NEW_ITEM_ID,
                label_lang_id=setup_menu_hook.LABEL_LANG_ID,
                option_item_ids=[hex(x) for x in setup_menu_hook.OPTION_ITEM_IDS],
                option_lang_ids=list(setup_menu_hook.OPTION_LANG_IDS))


def check_qlut_stage1_hook(disassembly,symbols):
    """Fail the build unless the two thin Ticket-07b QLUT veneers exist."""
    required=('_ep5_qlut_tone_entry','_ep5_qlut_matrix_entry',
              '_ep5_core_qlut_matrix')
    for name in required:
        if name not in symbols:
            raise ValueError('Stage1 is missing the QLUT hook symbol: '+name)
        if not STAGE1_BASE<=symbols[name]<STAGE1_LIMIT:
            raise ValueError(f'{name} is outside the Stage1 window: %#x'%symbols[name])
    forbidden=re.compile(r'(_ep5_file_|_ep5_native_file_|_ep5_boot_platform|'
                         r'_ep5_core_file_tick|_ep5_ui_owner_tick|_ep5_native_delay)')
    for hook in ('_ep5_qlut_tone_entry','_ep5_qlut_matrix_entry'):
        calls=calls_of(disassembly,hook) or []
        bad=[name for name in calls if forbidden.search(name)]
        if bad:
            raise ValueError(f'{hook} reaches a card/file entry: '+', '.join(bad))
    tone_calls=calls_of(disassembly,'_ep5_qlut_tone_entry') or []
    if tone_calls!=['_ep5_native_tone_select']:
        raise ValueError('Tone QLUT veneer does not replay the stock selector: %s'%(tone_calls,))
    tone_body='\n'.join(body_lines(disassembly,'_ep5_qlut_tone_entry') or [])
    if not any(token in tone_body for token in ('0x7e12a00c','7e12a00c','2115149836')):
        raise ValueError('Tone QLUT veneer does not read the CORE tone pointer block')
    matrix_calls=calls_of(disassembly,'_ep5_qlut_matrix_entry') or []
    if matrix_calls!=['_ep5_core_qlut_matrix']:
        raise ValueError('Matrix QLUT veneer does not call CORE: %s'%(matrix_calls,))
    return dict(tone_veneer_symbol='_ep5_qlut_tone_entry',
                tone_veneer_address=symbols['_ep5_qlut_tone_entry'],
                matrix_veneer_symbol='_ep5_qlut_matrix_entry',
                matrix_veneer_address=symbols['_ep5_qlut_matrix_entry'],
                tone_pointer_block='0x7e12a00c',
                matrix_core_bridge=symbols['_ep5_core_qlut_matrix'],
                tone_calls=tone_calls,matrix_calls=matrix_calls,
                no_file_io_on_qlut_consumer_hooks=True,
                matrix_cache_address='0x7e12a010',tone_selector_continue='0x7e23267b',
                matrix_continue='0x7e23044d')


def check_core_qlut_hook(disassembly,symbols,raw):
    """Fail the build unless CORE owns the QLUT parser, controller and hook block."""
    required=('_ep5_qlut_validate','_ep5_qlut_init','_ep5_qlut_file_tick',
              '_ep5_qlut_capture','_ep5_qlut_tone_hook','_ep5_qlut_matrix_hook')
    for name in required:
        address=symbols.get(name)
        if address is None or not BASE<=address<LIMIT:
            raise ValueError('CORE is missing the QLUT symbol: '+name)
    if len(raw)<64:
        raise ValueError('CORE image lost the fixed QLUT hook block')
    magic,tone,matrix,reserved=struct.unpack_from('<4I',raw,0)
    if magic!=0x31485145 or tone!=symbols['_ep5_qlut_tone_hook'] or             matrix!=symbols['_ep5_qlut_matrix_hook'] or reserved!=0:
        raise ValueError('CORE QLUT hook block header is malformed: %#x/%#x/%#x/%#x'
                         %(magic,tone,matrix,reserved))
    cache=raw[0x10:0x22]
    if cache!=bytes.fromhex('1101f2fffdfff9ff0a01fdfff9fff2ff1501'):
        raise ValueError('CORE QLUT matrix cache does not start with the stock matrix')
    file_calls=calls_of(disassembly,'_file_tick') or []
    if '_ep5_qlut_file_tick' not in file_calls:
        raise ValueError('CORE file_tick never drives the QLUT idle hot-swap: %s'%file_calls)
    for caller in ('_before_send','_released'):
        calls=calls_of(disassembly,caller) or []
        if caller=='_before_send' and '_ep5_qlut_capture' not in calls:
            raise ValueError('CORE before_send does not freeze QLUT: %s'%calls)
        if caller=='_released' and '_ep5_qlut_capture' not in calls:
            raise ValueError('CORE released does not clear the QLUT freeze: %s'%calls)
    return dict(hook_block_base='0x7e12a000',hook_magic='0x31485145',
                tone_hook_address=tone,matrix_hook_address=matrix,
                matrix_cache_address='0x7e12a010',matrix_cache_initial_stock=cache.hex(),
                status_base='0x7e12a024',file_tick_calls=file_calls,
                parser_address=symbols['_ep5_qlut_validate'],
                controller_address=symbols['_ep5_qlut_file_tick'],
                init_address=symbols['_ep5_qlut_init'],
                capture_fence_address=symbols['_ep5_qlut_capture'])


def link_stage1(out):
    """Link and check the target objects only. No stock image is opened here."""
    sources=[ROOT/'firmware'/name for name in ('core/native_veneers.S','core/stage1.c',
        'core/bootstrap.c','core/boot_policy.c','core/boot_status.c','core/ep5_rec_io.S',
        'ep5_art_finish.S','core/runtime.c','core/ui_owner.c','core/ui_art_bank.c','core/ui_stat.c')]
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
    camera_ui_glue=check_camera_ui_glue(plain,symbols)
    ui_hook_binding=check_ui_hook_binding(plain,symbols)
    setup_hook=check_setup_menu_hook(plain,symbols)
    qlut_hook=check_qlut_stage1_hook(plain,symbols)
    checked([X/'mn10300-elf-objcopy','-O','binary',elf,flat])
    initialized=symbols['_ep5_stage1_initialized_end']-STAGE1_BASE
    memory=symbols['_ep5_stage1_memory_end']-STAGE1_BASE
    if not 0<initialized<=memory<=STAGE1_LIMIT-STAGE1_BASE:raise ValueError('invalid stage1 span')
    raw=flat.read_bytes()
    if len(raw)>initialized:raise ValueError('unexpected stage1 flat span')
    raw+=bytes(memory-len(raw))
    return (sources,elf,symbols,probe_order,camera_ui_glue,ui_hook_binding,setup_hook,
            qlut_hook,initialized,memory,raw)


def build_stage1(out, stock, ui_static=None):
    """Produce a decoded research overlay, never an updater container.

    The overlay carries two static regions next to the nine stock patch sites
    (the W6 profile set plus the W13 camera-UI key hook site): Stage1 at
    0x7e128010 and, since W11, the camera-UI module at EP5_UI_BASE (the W10 safe
    region). `ui_static` may name an already built directory; by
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
    (sources,elf,symbols,probe_order,camera_ui_glue,ui_hook_binding,setup_hook,
     qlut_hook,initialized,memory,raw) = link_stage1(out)
    setup_cave=setup_menu_hook.build_cave(original,symbols['_ep5_setup_enter'],
                                          symbols['_ep5_setup_visible'],
                                          symbols['_ep5_setup_subpage_event'],
                                          symbols['_ep5_setup_subpage_destroy'])
    if setup_menu_hook.CAVE_BASE != UI_BASE + ui['memory_bytes']:
        raise ValueError('Setup cave base is not the end of the UI static image')
    if len(setup_cave) > UI_LIMIT - setup_menu_hook.CAVE_BASE:
        raise ValueError('Setup menu hook cave does not fit the UI safe region')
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
    # W13: the camera-UI key dispatch hook site (the render hook is retired).
    for address,expected,label in stock_identity.PATCH_SITES[8:]:jump(address,expected,label)
    # Ticket 06: lossless Setup menu append. Every stock byte is checked before
    # the table moves; the cave is written as a declared region below.
    for address,expected,replacement,label in setup_menu_hook.main_edits(
            original,symbols['_ep5_setup_enter'],symbols['_ep5_setup_visible']):
        edit(address,expected,replacement,label)
    # Ticket 07b: QLUT consumer hook sites and the two matrix ROM literals
    # redirected to the CORE-owned fixed matrix cache at 0x7e12a010.
    qlut_sites=stock_identity.QLUT_SITES
    for (address,expected,label),symbol in (
            (qlut_sites[0],'_ep5_qlut_tone_entry'),
            (qlut_sites[1],'_ep5_qlut_matrix_entry')):
        target=symbols[symbol]
        edit(address,bytes.fromhex(expected),
             b'\xdc'+struct.pack('<i',target-address)+b'\xcb'*(len(bytes.fromhex(expected))-5),
             label)
    for address,expected,label in qlut_sites[2:]:
        edit(address,bytes.fromhex(expected),struct.pack('<I',0x7e12a010),label)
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
    references=aligned_words_into(original,UI_BASE,UI_LIMIT)
    if references:
        raise ValueError('the stock image points into the UI region at %#x' % (MAIN_BASE+references[0][0]))
    edit(UI_BASE,b'\xff'*len(ui_raw),ui_raw,'W11 UI static module (EP5_UI_BASE)',regions)
    edit(STAGE1_BASE,b'\xff'*len(raw),raw,'Stage1 initialized image and zeroed BSS',regions)
    edit(setup_menu_hook.CAVE_BASE,b'\xff'*len(setup_cave),setup_cave,
         'Ticket 06 Setup native subpage cave (tables, vtable, state)',regions)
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
        setup_cave_at_ui_end=setup_menu_hook.CAVE_BASE==UI_BASE+ui['memory_bytes'],
        setup_cave_tail_bytes=len(setup_cave),
        ui_static_region_used_bytes=ui['memory_bytes']+len(setup_cave),
        ui_static_region_headroom_bytes=(UI_LIMIT-UI_BASE)-(ui['memory_bytes']+len(setup_cave)),
        unchanged_bytes_only_within_declared_edits=True,ui_region_within_boot_copy=0x7e110000<=UI_BASE<UI_LIMIT<=0x7e1c1800)
    setup_hook=dict(setup_hook,
        main_edits=[dict(address=hex(address),before=expected.hex(),after=replacement.hex(),
                         label=label) for address,expected,replacement,label in
                    setup_menu_hook.main_edits(original,symbols['_ep5_setup_enter'],
                                               symbols['_ep5_setup_visible'])],
        main_edit_bytes=sum(len(e[2]) for e in setup_menu_hook.main_edits(
            original,symbols['_ep5_setup_enter'],symbols['_ep5_setup_visible'])),
        variant0_count_old=7, variant0_count_new=8,
        f12_count_old=1, f12_count_new=2,
        label_descriptor_count_old=7, label_descriptor_count_new=12,
        help_pointer='stock 0x7edb5ef8 (count 12 reads five adjacent valid records)',
        cave_base=hex(setup_menu_hook.CAVE_BASE),
        cave_limit=hex(setup_menu_hook.CAVE_LIMIT),
        cave_bytes=len(setup_cave),
        vtable_base=hex(setup_menu_hook.CAVE_BASE + setup_menu_hook.VTABLE_OFFSET),
        vtable_stock=hex(setup_menu_hook.STOCK_SUBPAGE_VTABLE),
        language=setup_menu_hook.language_plan(),
        item_id=hex(setup_menu_hook.NEW_ITEM_ID),
        option_item_ids=[hex(x) for x in setup_menu_hook.OPTION_ITEM_IDS],
        option_lang_ids=list(setup_menu_hook.OPTION_LANG_IDS))
    report=dict(base=hex(STAGE1_BASE),initialized_bytes=initialized,memory_bytes=memory,
        memory_limit_bytes=STAGE1_LIMIT-STAGE1_BASE,
        memory_headroom_bytes=(STAGE1_LIMIT-STAGE1_BASE)-memory,
        boot_probe_order=probe_order,camera_ui_glue=camera_ui_glue,
        ui_hook_binding=ui_hook_binding,setup_hook=setup_hook,qlut_hook=qlut_hook,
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
            [*sources,ROOT/'firmware/core/stage1.ld',*sorted((ROOT/'firmware/core').glob('*.h')),ROOT/'firmware/film.h',ROOT/'firmware/lut.h',Path(__file__),ROOT/'tools/build_ui_static.py',
             ROOT/'tools/setup_menu_hook.py']})
    (out/'manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


def build_runtime(out):
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    sources=[ROOT/'firmware'/name for name in ('core/native_runtime.c','core/qlut_loader.c','core/ep5_rec.c',
        'core/startup.c','core/module_manager.c','core/photo_core.c','core/plugin_loader.c',
        'core/boot_policy.c','core/dma_guard.c','core/runtime.c','film.c',
        'core/camera_ui_service.c')]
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
    qlut_hook=check_core_qlut_hook(plain,symbols,raw)
    head=[0x31433545,64,1,0x45108180,BASE,initialized,memory,entry,zlib.crc32(raw),0,0,0,0,0,0,0]
    header=struct.pack('<16I',*head);head[-1]=zlib.crc32(header[:60]);header=struct.pack('<16I',*head)
    payload=header+raw;(out/'CORE.BIN').write_bytes(payload)
    # W11 size gate: the runtime must still fit the reserved 20,480 B slot and
    # the 4 KiB plugin arena is untouched (no UI bytes are linked into the core).
    # Boot-owned module staging allocation, outside the core image.
    scratch=int(re.search(r'#define\s+EP5_CORE_STARTUP_SCRATCH\s+(\d+)u',
                          (ROOT/'firmware/core/native_runtime.c').read_text()).group(1))
    if scratch!=4096:raise ValueError('startup staging must equal the 4096 B read chunk')
    if memory>CORE_SLOT_BYTES:raise ValueError('runtime memory %d B exceeds the %d B slot' % (memory,CORE_SLOT_BYTES))
    if len(payload)>CORE_SLOT_BYTES:raise ValueError('CORE.BIN %d B exceeds the %d B slot' % (len(payload),CORE_SLOT_BYTES))
    if ARENA_LIMIT-ARENA_BASE!=4096:raise ValueError('the plugin arena is no longer 4 KiB')
    # W12: the published camera-UI service is a delivered object, so its words
    # are read back from the flat image rather than trusted from the source.
    api_words=v2_api_words(raw,symbols,'_ep5_core_api_v2')
    if api_words is None:
        raise ValueError('the runtime does not publish ep5_core_api_v2')
    files=[*sources,*sorted((ROOT/'firmware/core').glob('*.h')),ROOT/'firmware/core/native_runtime.ld',
           ROOT/'firmware/core/plugin_config.h',ROOT/'firmware/film.h',ROOT/'firmware/lut.h',
           ROOT/'plugins/lut/lut_plugin.h',ROOT/'tools/build_native_core.py']
    report=dict(load_base=hex(BASE),initialized_bytes=initialized,memory_bytes=memory,entry_offset=entry,
                startup_scratch_bytes=scratch,camera_ui_service=api_words,qlut_hook=qlut_hook,
                symbols={k:hex(v) for k,v in symbols.items()},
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
    a=p.parse_args()
    result=(build_stage1(a.out,a.stage1_stock) if a.stage1_stock
            else build_runtime(a.out))
    print(json.dumps(result,indent=2))
