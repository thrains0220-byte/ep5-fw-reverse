"""Build and execute a plugin-based E-P5 core in the pinned MN103 CPU.

Synthetic emulator mappings, never proposed executable camera RAM addresses.
"""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.check_mn103_lut import X,checked
from tools.native_probe import REVISION,build_probe


def build_core(build):
    build.mkdir(parents=True,exist_ok=True)
    sources=[ROOT/'tests/fixtures/plugin_core_target.c',
             *(ROOT/'firmware'/name for name in ('core/photo_core.c','core/camera_ui_service.c','core/plugin_loader.c',
                                                 'core/module_manager.c','core/runtime.c','film.c','lut.c'))]
    flags=['-std=c99','-O2','-mno-am33','-ffreestanding','-fno-builtin',
           '-fno-tree-loop-distribute-patterns','-fno-pic','-fno-common',
           '-ffunction-sections','-fdata-sections','-Wall','-Wextra','-Werror',
           '-nostdlib','-Wl,--gc-sections']
    elf,binary=build/'core.elf',build/'core.bin'
    checked([X/'mn10300-elf-gcc',*flags,*sources,'-T',ROOT/'tests/fixtures/plugin_core_target.ld',
             '-lgcc','-o',elf])
    plain=checked([X/'mn10300-elf-objdump','-d','-m','mn10300',elf]).splitlines()[3:]
    extended=checked([X/'mn10300-elf-objdump','-d','-m','am33-2',elf]).splitlines()[3:]
    if plain!=extended:raise ValueError('non-MN103 code in core')
    (build/'core.s').write_text('\n'.join(plain)+'\n')
    checked([X/'mn10300-elf-objcopy','-O','binary',elf,binary])
    return binary


def table(side):
    # Deliberately chromatic, channel-dependent mapping: plugin order matters.
    return b''.join(struct.pack('<3H',round(65535*r/(side-1)),round(32768*g/(side-1)),
                                round(8192*b/(side-1)))
                    for b in range(side) for g in range(side) for r in range(side))


def mono(pixels):
    result=bytearray(pixels)
    result[1::2]=bytes([128])*(len(result)//2)
    return bytes(result)


def verify(out):
    from tools.build_plugin import build_plugin
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    lut=out/'lut.ep5p';desaturate=out/'mono.ep5p'
    lut_manifest=build_plugin(ROOT/'plugins/lut/plugin.c',lut,
                              [ROOT/'firmware/film.c',ROOT/'firmware/lut.c'])
    mono_manifest=build_plugin(ROOT/'plugins/mono/plugin.c',desaturate)
    binary=build_core(out/'core')
    runner=build_probe(ROOT/'tools/ep5_plugin_core_probe.c',out/'cpu')
    shared=out/'host-film.so'
    checked(['cc','-std=c99','-O2','-shared','-fPIC',ROOT/'firmware/film.c',ROOT/'firmware/lut.c','-o',shared])
    class Image(ctypes.Structure):
        _fields_=[('data',ctypes.c_void_p),('capacity',ctypes.c_size_t),('width',ctypes.c_uint32),
                  ('height',ctypes.c_uint32),('stride',ctypes.c_size_t)]
    kernel=ctypes.CDLL(str(shared.resolve())).ep5_film_apply
    kernel.argtypes=[ctypes.POINTER(Image),ctypes.c_void_p,ctypes.c_size_t,ctypes.c_uint,
                     ctypes.c_uint,ctypes.c_void_p,ctypes.c_void_p]
    original=bytes([76,84,76,255,29,255,29,107,149,43,149,21,255,128,0,128]*2)
    source=out/'original.yuyv';source.write_bytes(original)
    def styled(pixels,raw_table):
        frame=ctypes.create_string_buffer(pixels,len(pixels));lut_bytes=ctypes.create_string_buffer(raw_table,len(raw_table))
        image=Image(ctypes.addressof(frame),len(pixels),4,4,8)
        if kernel(ctypes.byref(image),ctypes.addressof(lut_bytes),len(raw_table)//2,1,256,None,None):
            raise AssertionError('host reference rejected valid frame')
        return frame.raw
    cases=[]
    names={1:'lut',2:'mono',3:'lut_then_mono',4:'mono_then_lut',5:'reuse',6:'draining',
           7:'unsupported',8:'wrong_geometry',9:'submit_failure',10:'plugin_failure',
           11:'reentrant_ready',12:'all_off',13:'begin_end_reentry',14:'sync_failure',15:'start_failure',
           16:'unload_reload'}
    for side in (17,33):
        raw_table=table(side);asset=out/f'table-{side}.bin';asset.write_bytes(raw_table)
        for base in (0x22000000,0x22400000):
            for scenario,name in names.items():
                output=out/f'{side}-{base:x}-{name}.yuyv'
                run=subprocess.run([str(runner),str(binary),str(lut),str(desaturate),str(asset),str(source),
                                    hex(base),str(scenario),str(output)],capture_output=True,text=True,timeout=30)
                if run.returncode:raise RuntimeError(f'{side}/{base:x}/{name}: {run.stdout} {run.stderr}')
                case=json.loads(run.stdout)
                if case['result'] or case['remaining_effects']:raise AssertionError(case)
                expected=original if scenario in (6,7,8,12,14,15) else mono(original) if scenario==2 else \
                         mono(styled(original,raw_table)) if scenario==3 else \
                         styled(mono(original),raw_table) if scenario==4 else styled(original,raw_table)
                if scenario==10:
                    expected=bytes([expected[0]^1])+expected[1:]
                if output.read_bytes()!=expected:raise AssertionError(f'pixel mismatch {side}/{name}')
                claims=0 if scenario in (6,12,14,15) else 2 if scenario in (5,16) else 1
                submits=0 if scenario in (6,8,10,12,14,15) else claims
                discards=int(scenario in (8,9,10))
                if (case['claims'],case['submits'],case['discards'])!=(claims,submits,discards):raise AssertionError(case)
                if scenario in (5,16) and case['next_token']==case['token']:raise AssertionError('token reused')
                if scenario==6 and not case['drain_guard']:raise AssertionError('unconfirmed frame released')
                if scenario==11 and not case['reentrant_ready']:raise AssertionError('reentrant claim')
                if scenario==13 and not(case['begin_guard'] and case['end_guard']):raise AssertionError('lifecycle reentry')
                if submits and not case['submit_stop_busy']:raise AssertionError('unloaded during submit')
                entries=2 if scenario in (3,4,16) else 1
                if (case['plugin_starts'],case['plugin_stops']) != (
                        0 if scenario==14 else entries,0 if scenario in (14,15) else entries):
                    raise AssertionError(f'plugin entry lifetime: {case}')
                cases.append(dict(name=name,side=side,base=hex(base),**case,output_sha256=hashlib.sha256(expected).hexdigest()))
    # Accidental metadata corruption must be caught before any destination/out write.
    valid=lut.read_bytes();bad=[]
    for offset,name in ((0,'magic'),(8,'abi'),(12,'profile'),(16,'isa'),(24,'bss'),
                        (32,'start'),(36,'stop'),(60,'header_crc'),(64,'payload_crc'),(len(valid)-1,'reloc_crc')):
        data=bytearray(valid);data[offset]^=1;bad.append((name,bytes(data)))
    bad.extend([('truncated',valid[:-1]),('trailing',valid+b'x')])
    def checked_header(data):
        struct.pack_into('<I',data,60,zlib.crc32(data[:60]))
        return bytes(data)
    for offset,value,name in ((8,2,'abi_valid_crc'),(12,0,'profile_valid_crc'),(16,40,'isa_valid_crc'),
                              (24,0x40000,'memory_valid_crc'),(32,struct.unpack_from('<I',valid,28)[0],'entry_valid_crc'),
                              (52,1,'flags_valid_crc'),(56,1,'reserved_valid_crc')):
        data=bytearray(valid);struct.pack_into('<I',data,offset,value);bad.append((name,checked_header(data)))
    initialized,bss=struct.unpack_from('<2I',valid,20)
    count=struct.unpack_from('<I',valid,40)[0]
    if count<2:raise AssertionError('LUT plugin did not require real relocations')
    reloc_start=64+initialized
    for name in ('last_reloc_oob','overlap_reloc','target_oob'):
        data=bytearray(valid)
        if name=='last_reloc_oob':struct.pack_into('<I',data,len(data)-4,initialized-3)
        elif name=='overlap_reloc':struct.pack_into('<I',data,len(data)-4,struct.unpack_from('<I',data,len(data)-8)[0])
        else:struct.pack_into('<I',data,64+struct.unpack_from('<I',data,reloc_start)[0],initialized+bss)
        struct.pack_into('<I',data,44,zlib.crc32(data[64:reloc_start]))
        struct.pack_into('<I',data,48,zlib.crc32(data[reloc_start:]))
        bad.append((name,checked_header(data)))
    bad.extend([('execution_wrap',valid),('arena_small',valid),('source_overlap',valid)])
    for name,data in bad:
        file=out/f'bad-{name}.ep5p';file.write_bytes(data);output=out/f'bad-{name}.yuyv'
        run=subprocess.run([str(runner),str(binary),str(file),str(desaturate),str(asset),str(source),
                            '0x22000000',str({'execution_wrap':101,'arena_small':102,'source_overlap':103}.get(name,100)),
                            str(output)],capture_output=True,text=True,timeout=30)
        if run.returncode:raise RuntimeError(f'bad-{name}: {run.stdout} {run.stderr}')
        result=json.loads(run.stdout)
        if not result['rejected_unchanged'] or output.read_bytes()!=original:raise AssertionError(name)
    paths=[ROOT/p for p in ('firmware/core/plugin_api.h','firmware/core/photo_core.h','firmware/core/photo_core.c',
                            'firmware/core/plugin_loader.h','firmware/core/plugin_loader.c','firmware/core/runtime.c',
                            'firmware/core/module_manager.h','firmware/core/module_manager.c',
                            'plugins/lut/plugin.c','plugins/lut/lut_plugin.h','plugins/mono/plugin.c',
                            'tests/fixtures/plugin_core_target.c','tests/fixtures/plugin_core_target.ld',
                            'tools/ep5_plugin_core_probe.c','tools/verify_plugin_core.py','tools/build_plugin.py')]
    report=dict(core_abi=1,installable=False,physical_camera_test=False,cpu_revision=REVISION,
                plugins=[lut_manifest,mono_manifest],cases=cases,malformed_cases=[name for name,_ in bad],
                scope='Actual MN103 core loads and relocates independent LUT/mono plugin binaries at two bases, '
                      'calls their registration/process/stop through the shared API and a modeled frame lease.',
                not_tested=['native E-P5 boot/SD executable residency','instruction/data cache synchronization',
                            'actual ISP producer frame and REC wire token integration','native encoder/timeouts/timing',
                            'liveview, UI, hot mount and shutdown'],
                dependencies_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths})
    (out/'verification.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args();report=verify(args.out)
    print(json.dumps({'photo_cases':len(report['cases']),'malformed_cases':len(report['malformed_cases']),
                      'installable':False,'out':str(args.out)}))
if __name__=='__main__':main()
