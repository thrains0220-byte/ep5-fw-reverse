"""Exercise a prepared card in the native startup/REC model, or inspect a card.

Three modes:
  * `--card DIR --out FILE` validates a published `EP5MODS` card on its own
    (frozen LIST.TXT grammar, E5P1 layout/relocation/CRC, arena fit,
    EP5LUT01/EP5CFG01 assets, SHA-256 readback). No toolchain is needed.
  * `--build DIR --card DIR --out DIR` additionally runs the exact card in the
    MN103 REC/JPEG model of a production build; `--out` is then a new directory
    that receives `verification.json`.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.native_probe import build_probe
from tools.check_mn103_lut import X,checked
from ep5studio.native_card import inspect_card
from tools.prepare_native_core_card import validate_core,validate_plugin
from ep5studio.wire import unpack_lut


def inspect(card,out):
    """Validate a published EP5MODS card without the toolchain."""
    card,out=Path(card),Path(out)
    if out.exists():raise FileExistsError(out)
    report=inspect_card(card)
    report['scope']='Exact card directory: frozen LIST.TXT grammar, E5P1 layout/relocation/CRC, arena fit, EP5LUT01/EP5CFG01 assets and SHA-256 readback; no ISP, cache or JPEG evidence'
    report['commands']={'this':' '.join(sys.argv)}
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    return report


def verify(build,card,out):
    build,card,out=map(Path,(build,card,out))
    if out.exists():raise FileExistsError(out)
    report=json.loads((build/'verification.json').read_text())
    for record in (report,report['stage1'],report['core']):
        for name,digest in record['source_sha256'].items():
            if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:raise ValueError('stale source: '+name)
    for path,digest in ((build/'stage1/MAIN.overlay.bin',report['stage1']['overlay_sha256']),
                        (build/'core/core.elf',report['core']['elf_sha256'])):
        if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('changed native build: '+str(path))
    folder=card/'EP5MODS';raw=(folder/'CORE.BIN').read_bytes();validate_core(raw)
    if hashlib.sha256(raw).hexdigest()!=report['core']['sha256']:raise ValueError('card core differs from native build')
    for name,capacity,pkg in (('LUT.E5P',3072,report['plugins'][0]),('MONO.E5P',1024,report['plugins'][1])):
        raw=(folder/name).read_bytes();validate_plugin(raw,capacity)
        if hashlib.sha256(raw).hexdigest()!=pkg['sha256']:raise ValueError('card plugin differs from verified build')
    raw=(folder/'L0000001.LUT').read_bytes();number,table=unpack_lut(raw)
    if number!=1:raise ValueError('asset number must match filename')
    rows=(folder/'LIST.TXT').read_bytes().replace(b'\r\n',b'\n')
    if rows not in (b'LUT.E5P L0000001.LUT\n',b'LUT.E5P L0000001.LUT\nMONO.E5P\n',
                     b'MONO.E5P\nLUT.E5P L0000001.LUT\n'):
        raise ValueError('this probe requires LUT, optionally composed with MONO')
    out.mkdir(parents=True,exist_ok=False)
    runner=build_probe(ROOT/'tests/native_core_integration_probe.c',out/'cpu',[ROOT/'firmware/film.c',ROOT/'firmware/lut.c'],optimization='-O3')
    symbols={line.split()[-1]:line.split()[0] for line in checked([X/'mn10300-elf-nm',build/'core/core.elf']).splitlines() if len(line.split())==3}
    cases=[]
    for scenario in (3,4,5,6):
        cmd=[runner,build/'stage1/MAIN.overlay.bin',folder/'CORE.BIN',folder/'LUT.E5P',folder/'MONO.E5P',
            folder/'L0000001.LUT',folder/'LIST.TXT',str(scenario),report['stage1']['symbols']['_bootstrap'],
            '0x'+symbols['_state'],report['stage1']['symbols']['_ep5_art_neutral_finish']]
        result=subprocess.run([str(x) for x in cmd],capture_output=True,text=True,timeout=60)
        if result.returncode or 'abort at ' in result.stderr:raise RuntimeError(result.stdout+'\n'+result.stderr[-4000:])
        cases.append(json.loads(result.stdout))
    result=dict(lut_side=17 if len(table)==29478 else 33,cases=cases,physical_camera_test=False,
        installable=False,full_frame_processing=False,scope='Exact prepared card; production startup, REC epilogue/error/release paths, not ISP pixels or JPEG encoding',
        card_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.iterdir() if p.is_file()},
        source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
            [Path(__file__),ROOT/'tests/native_core_integration_probe.c']})
    (out/'verification.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--card',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True,help='FILE for --card inspection, new DIR for --build model runs')
    p.add_argument('--build',type=Path,help='native core build with verification.json; omit for static card inspection')
    a=p.parse_args()
    result=inspect(a.card,a.out) if a.build is None else verify(a.build,a.card,a.out)
    print(json.dumps(result,indent=2,ensure_ascii=False))
