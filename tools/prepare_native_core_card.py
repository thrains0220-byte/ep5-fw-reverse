"""Prepare a local research card directory for the native core (no device I/O)."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ep5studio.wire import pack_lut,unpack_lut
from tools.compile_lut import warm_negative

PROFILE=0x45108180
MODES={'lut':['LUT.E5P L0000001.LUT'],'mono':['MONO.E5P'],
       'lut-mono':['LUT.E5P L0000001.LUT','MONO.E5P'],
       'mono-lut':['MONO.E5P','LUT.E5P L0000001.LUT'],'off':[]}


def header(raw,magic):
    if len(raw)<64:raise ValueError('truncated executable header')
    h=struct.unpack_from('<16I',raw)
    if h[:4]!=(magic,64,1,PROFILE) or zlib.crc32(raw[:60])!=h[15]:
        raise ValueError('wrong executable profile/header CRC')
    return h


def validate_core(raw):
    h=header(raw,0x31433545)
    if (h[4]!=0x7e12a000 or not 0<=h[7]<h[5]<=h[6]<=0x5000 or
            len(raw)!=64+h[5] or any(h[9:15]) or zlib.crc32(raw[64:])!=h[8]):
        raise ValueError('invalid core layout or payload CRC')
    return {'initialized_bytes':h[5],'memory_bytes':h[6],'load_base':hex(h[4])}


def validate_plugin(raw,capacity):
    h=header(raw,0x31503545)
    initialized,bss,executable,start,stop,count=h[5:11]
    if (h[4]!=89 or not 0<initialized<=0x40000 or bss>0x40000-initialized or
            initialized+bss>capacity or not 0<executable<=initialized or
            start>=executable or stop>=executable or count>initialized//4 or
            len(raw)!=64+initialized+count*4 or len(raw)>4096 or any(h[13:15])):
        raise ValueError('invalid plugin layout or arena capacity')
    payload,relocations=raw[64:64+initialized],raw[64+initialized:]
    if zlib.crc32(payload)!=h[11] or zlib.crc32(relocations)!=h[12]:
        raise ValueError('invalid plugin payload/relocation CRC')
    previous=-4
    for offset, in struct.iter_unpack('<I',relocations):
        if (offset<previous+4 or offset+4>initialized or
                struct.unpack_from('<I',payload,offset)[0]>=initialized+bss):
            raise ValueError('invalid plugin relocation')
        previous=offset
    return {'initialized_bytes':initialized,'memory_bytes':initialized+bss,'arena_bytes':capacity}


def prepare(core,lut,mono,out,*,mode='lut',asset=None,cube=None,side=17):
    if mode not in MODES or side not in (17,33) or (asset is not None and cube is not None):
        raise ValueError('invalid mode/table options')
    out=Path(out)
    if out.exists():raise FileExistsError(out)
    files={'CORE.BIN':Path(core).read_bytes(),'LUT.E5P':Path(lut).read_bytes(),'MONO.E5P':Path(mono).read_bytes()}
    core_info=validate_core(files['CORE.BIN'])
    plugin_info={'LUT.E5P':validate_plugin(files['LUT.E5P'],3072),
                 'MONO.E5P':validate_plugin(files['MONO.E5P'],1024)}
    # Match the platform's allocation policy, including alignment and order.
    used=0
    for row in MODES[mode]:
        used=(used+31)&~31;used+=plugin_info[row.split()[0]]['arena_bytes']
    if used>4096:raise ValueError('plugin list exceeds native arena')
    if asset is not None:
        asset_raw=Path(asset).read_bytes();number,table=unpack_lut(asset_raw)
        if number!=1:raise ValueError('L0000001.LUT requires asset number 1')
    elif cube is not None:
        from ep5studio.cube import parse_cube,compile_rgb_grid
        table=compile_rgb_grid(parse_cube(Path(cube).read_bytes()),side)
        asset_raw=pack_lut(1,table)
    else:
        if side!=17:raise ValueError('33-point output requires --cube or --asset')
        table=warm_negative();asset_raw=pack_lut(1,table)
    files['L0000001.LUT']=asset_raw
    files['LIST.TXT']=('\r\n'.join(MODES[mode])+ ('\r\n' if MODES[mode] else '')).encode('ascii')
    report={'installable':False,'physical_camera_test':False,'mode':mode,'plugin_arena_bytes':used,
            'core':core_info,'plugins':plugin_info,'lut_side':17 if len(table)==29478 else 33,
            'files':{name:hashlib.sha256(data).hexdigest() for name,data in files.items()},
            'constraints':['requires the matching experimental Stage1 profile',
                'cold boot only; change files with camera powered off',
                'full-size 4:3 ordinary pinhole I capture path only',
                'ISP packing/range, cache coherence, RAM residency and hardware recovery unverified']}
    out.mkdir(parents=True,exist_ok=False);card=out/'EP5MODS';card.mkdir()
    for name,data in files.items():(card/name).write_bytes(data)
    (out/'manifest.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    (out/'SHA256SUMS').write_text(''.join(f'{digest}  EP5MODS/{name}\n' for name,digest in sorted(report['files'].items())),encoding='ascii')
    (out/'先读.txt').write_text(
        'E-P5 原生基座研究目录，尚未通过机身验收。\n'
        '这不是可直接安装的升级固件；原厂固件不会读取这些文件。\n'
        'CORE.BIN 由配套 Stage1 启动，业务功能来自 LIST.TXT 指定的独立插件。\n'
        'LUT.E5P 为 17³/33³ 三维 LUT；MONO.E5P 为去色；清空 LIST.TXT 可关闭全部业务插件。\n'
        '当前版本更换名单/色表须关机，使用针孔 I、全尺寸 4:3 路径；不支持热换卡或机内选表。\n'
        '内存驻留、缓存、ISP 像素格式和实际成片仍须机身确认，不能视为已完成直出固件。\n',encoding='utf-8')
    for name,digest in report['files'].items():
        if hashlib.sha256((card/name).read_bytes()).hexdigest()!=digest:raise ValueError('output readback mismatch')
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('core','lut','mono','out'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--mode',choices=MODES,default='lut');p.add_argument('--side',type=int,choices=(17,33),default=17)
    source=p.add_mutually_exclusive_group();source.add_argument('--asset',type=Path);source.add_argument('--cube',type=Path)
    a=p.parse_args();print(json.dumps(prepare(a.core,a.lut,a.mono,a.out,mode=a.mode,side=a.side,asset=a.asset,cube=a.cube),indent=2))
