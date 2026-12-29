"""Build production Stage1/card core and run their native integration model."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.build_native_core import build_runtime,build_stage1
from tools.build_plugin import build_plugin
from tools.check_mn103_lut import X,checked
from tools.native_probe import build_probe,MAIN_SHA256,REVISION
from tools.stock_identity import verify_file as verify_stock_identity, verify_language
from tools import setup_menu_hook
from tools.compile_lut import warm_negative
from ep5studio.wire import pack_lut
from tools.prepare_native_core_card import prepare


def card_inputs(card,files,built):
    """Bind every prepared card file to the verified build; return the MONO input.

    The full-frame proof uses the real LUT-only card directory, which omits
    MONO.E5P. The mono plugin therefore stays a runner input taken from the
    verified build instead of a file the card is required to carry.
    """
    for name in files:
        if name=='LIST.TXT':continue
        if name not in built:raise ValueError('unexpected card file: '+name)
        if (card/'EP5MODS'/name).read_bytes()!=built[name].read_bytes():
            raise ValueError('card differs from verified build: '+name)
    return card/'EP5MODS/MONO.E5P' if 'MONO.E5P' in files else built['MONO.E5P']


def verify(out,full=False,reuse=False):
    out=Path(out)
    if not reuse:out.mkdir(parents=True,exist_ok=False)
    image=ROOT/'data/ep5-decoded/00_0100_402c0020.decoded.bin'
    identity=verify_stock_identity(image)
    if reuse:
        stage1=json.loads((out/'stage1/manifest.json').read_text());core=json.loads((out/'core/manifest.json').read_text())
        for report in (stage1,core):
            for name,digest in report['source_sha256'].items():
                if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:raise ValueError('stale build: '+name)
        for path,digest in ((out/'stage1/MAIN.overlay.bin',stage1['overlay_sha256']),
                            (out/'stage1/stage1.bin',stage1['stage1_sha256']),
                            (out/'stage1/stage1.elf',stage1['elf_sha256']),
                            (out/'stage1/ui-static/ui-static.bin',stage1['ui']['bin_sha256']),
                            (out/'stage1/ui-static/ui-static.elf',stage1['ui']['elf_sha256']),
                            (out/'core/CORE.BIN',core['sha256']),(out/'core/core.elf',core['elf_sha256'])):
            if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('changed built binary: '+str(path))
    else:stage1=build_stage1(out/'stage1',image);core=build_runtime(out/'core')
    language_path=ROOT/'data/ep5-decoded/01_0101_427c0020.decoded.bin'
    language_identity=verify_language(language_path.read_bytes())
    language_edits,language_report=setup_menu_hook.language_edits(language_path.read_bytes())
    if stage1['setup_hook']['language']!=language_report:
        raise ValueError('Stage1 Setup language plan differs from the verified block 01 row')
    lut=out/'lut.ep5p';mono=out/'mono.ep5p'
    if reuse:
        built=json.loads((out/'plugin-builds.json').read_text())
        for name,digest in built['source_sha256'].items():
            if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:raise ValueError('stale plugin source: '+name)
        lut_build,mono_build=built['plugins']
        for path,report in zip((lut,mono),(lut_build,mono_build)):
            if hashlib.sha256(path.read_bytes()).hexdigest()!=report['sha256']:raise ValueError('changed plugin: '+str(path))
    else:
        lut_build=build_plugin(ROOT/'plugins/lut/plugin.c',lut,[ROOT/'firmware/film.c',ROOT/'firmware/lut.c'])
        mono_build=build_plugin(ROOT/'plugins/mono/plugin.c',mono)
        deps=[*sorted((ROOT/'firmware/core').glob('*.h')),*[ROOT/'firmware'/n for n in ('film.c','film.h','lut.c','lut.h','core/runtime.c')],
              ROOT/'plugins/lut/plugin.c',ROOT/'plugins/lut/lut_plugin.h',ROOT/'plugins/mono/plugin.c',ROOT/'tools/build_plugin.py']
        (out/'plugin-builds.json').write_text(json.dumps(dict(plugins=[lut_build,mono_build],
            source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in deps}),indent=2)+'\n')
    table=warm_negative()
    asset=out/'L0000001.LUT';asset.write_bytes(pack_lut(1,table))
    mode='lut' if full else 'lut-mono'
    card=out/('card-'+mode)
    if not card.exists():prepare(out/'core/CORE.BIN',lut,mono,card,mode=mode,asset=asset)
    card_report=json.loads((card/'manifest.json').read_text())
    if card_report['mode']!=mode:raise ValueError('changed prepared card mode')
    for name,digest in card_report['files'].items():
        if hashlib.sha256((card/'EP5MODS'/name).read_bytes()).hexdigest()!=digest:raise ValueError('changed card file: '+name)
    mono_input=card_inputs(card,card_report['files'],
        {'CORE.BIN':out/'core/CORE.BIN','LUT.E5P':lut,'MONO.E5P':mono,'L0000001.LUT':asset})
    manifest=card/'EP5MODS/LIST.TXT'
    runner=build_probe(ROOT/'tests/native_core_integration_probe.c',out/'cpu',[ROOT/'firmware/film.c',ROOT/'firmware/lut.c'],optimization='-O3')
    syms={line.split()[-1]:int(line.split()[0],16) for line in checked([X/'mn10300-elf-nm',out/'core/core.elf']).splitlines() if len(line.split())==3}
    cases=[]
    for scenario in ([0] if full else [1,2,3,4,5,6]):
        core_file=out/'core/CORE.BIN'
        if scenario==2:
            broken=bytearray(core_file.read_bytes());broken[-1]^=1
            core_file=out/'broken-core.bin';core_file.write_bytes(broken)
        cmd=[runner,out/'stage1/MAIN.overlay.bin',core_file,card/'EP5MODS/LUT.E5P',mono_input,
             card/'EP5MODS/L0000001.LUT',manifest,str(scenario),
             stage1['symbols']['_bootstrap'],hex(syms['_state']),stage1['symbols']['_ep5_art_neutral_finish'],
             hex(syms['_ep5_ui_service_state'])]
        run=subprocess.run([str(p) for p in cmd],capture_output=True,text=True,timeout=3600 if full else 60)
        if run.returncode or 'abort at ' in run.stderr:raise RuntimeError(f'scenario {scenario}: {run.stdout[-2000:]}\n{run.stderr[-10000:]}')
        case=json.loads(run.stdout)
        # W12: every capture scenario must run with the camera-UI service live,
        # published before the core's first card operation, and the mount lease
        # issued once. The photo path itself is the unchanged stock path.
        if scenario not in (1,2):
            for key,value in (('ui_published',1),('ui_phase',1),('ui_retries',1),
                              ('ui_published_at_first_core_open',1)):
                if case.get(key)!=value:
                    raise RuntimeError(f'scenario {scenario}: {key}={case.get(key)} != {value}')
            if not case.get('ui_mount'):
                raise RuntimeError(f'scenario {scenario}: no camera-UI mount lease')
        cases.append(case)
    report=dict(scope='Production native Stage1/card core/plugins at their linked addresses; explicit file, ISP, queue and codec backends.',
        physical_camera_test=False,installable=False,camera_ready=False,
        cpu_source_revision=REVISION,main_sha256=MAIN_SHA256,
        stock_identity=identity,
        stage1=stage1,core=core,plugins=[lut_build,mono_build],card=card_report,cases=cases,
        setup_menu_language=dict(identity=language_identity,plan=language_report,
            edits=[dict(offset=hex(offset),before=old.hex(),after=new.hex())
                   for offset,old,new in language_edits],
            edit_bytes=sum(len(new) for _,_,new in language_edits)),
        models=['SD contents and file data services','poll timeout and scheduling','ISP completion and full-size YUYV frame',
                'B3 delivery; original B3 routing/queue is verified separately','JPEG codec and pool allocation'],
        not_proven=['physical RAM residency and coherency','full-size ISP pixel packing, range and CPU ownership','hardware recovery'],
        host_probe_optimization='-O3',source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
            [ROOT/'tests/native_core_integration_probe.c',ROOT/'tools/native_probe.py',Path(__file__)]})
    (out/('verification-full.json' if full else 'verification.json')).write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True);p.add_argument('--full-frame',action='store_true')
    p.add_argument('--reuse-build',action='store_true',help='reuse source-hash-checked binaries; rebuild CPU probe')
    a=p.parse_args();result=verify(a.out,a.full_frame,a.reuse_build);print(json.dumps(result['cases'],indent=2))
