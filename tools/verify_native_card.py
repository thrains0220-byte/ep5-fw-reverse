"""Exercise a prepared card in the native startup/REC model, or inspect a card.

Three modes:
  * `--card DIR --out FILE` validates a published `EP5MODS` card on its own
    (frozen LIST.TXT grammar, E5P1 layout/relocation/CRC, arena fit,
    EP5LUT01/EP5CFG01 assets, SHA-256 readback). No toolchain is needed.
  * --pair-build DIR additionally matches the pinhole pair against the
    linked Stage1, background UI, core and LUT plugin, without a firmware image.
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


def check_pair_targets(build, core):
    from tools.build_native_core import PAIR_FILES, STAGE1_BASE, STAGE1_LIMIT, UI_BASE, UI_LIMIT
    targets = json.loads((build/"pair-targets.json").read_text(encoding="utf-8"))
    if (targets.get("profile") != "pinhole-pair" or
            targets.get("flags") != ["-DEP5_CAMERA_UI_ART_ENABLE=0", "-DEP5_PHOTO_PINHOLE_PAIR=1"] or
            any(targets.get(k) is not False for k in ("installable", "physical_camera_test", "stock_image_used")) or
            set(targets["files"]) != set(PAIR_FILES)):
        raise ValueError("inconsistent offline pair target profile")
    for name in PAIR_FILES:
        path = build/name
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != targets["files"][name]:
            raise ValueError("changed pair target: " + name)
    sources = targets["source_sha256"]
    required = {"firmware/core/stage1.c", "firmware/core/ui_owner.c", "firmware/core/native_api.h",
                "firmware/core/native_runtime.c", "plugins/ui/plugin.c", "plugins/lut/plugin.c"}
    if not required.issubset(sources):
        raise ValueError("incomplete pair source manifest")
    for name, digest in sources.items():
        path = (ROOT/name).resolve()
        if not path.is_relative_to(ROOT) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("stale target source: " + name)
    stage = targets["stage1"]
    ui = json.loads((build/"ui/ui-static.json").read_text(encoding="utf-8"))
    if any(sources.get(n) != h for record in (ui, core) for n,h in record["source_sha256"].items()):
        raise ValueError("mixed target source revisions")
    if (stage["base"] != STAGE1_BASE or stage["initialized"] != (build/"stage1/stage1.flat").stat().st_size
            or not 0 < stage["initialized"] <= stage["memory"] <= STAGE1_LIMIT-STAGE1_BASE
            or stage["headroom"] != STAGE1_LIMIT-STAGE1_BASE-stage["memory"]
            or not stage["ui_glue"]["call_point_first_in_file_tick"]
            or not stage["hooks"]["no_file_io_on_hook_path"] or stage["boot_probe"]["probe_calls"] != 1):
        raise ValueError("invalid pair Stage1 layout or service checks")
    context = UI_BASE + (build/"ui/ui-static.bin").stat().st_size
    runtime = (build/"core/CORE.BIN").read_bytes()[64:]
    if (ui["art_enabled"] is not False or ui["installable"] is not False
            or ui["bin_sha256"] != targets["files"]["ui/ui-static.bin"]
            or ui["elf_sha256"] != targets["files"]["ui/ui-static.elf"]
            or not UI_BASE == ui["entry"] == targets["ui_entry"] == core["camera_ui_service"]["ui_entry"]
            or not context == targets["ui_context"] == ui["service_context"]["address"] == ui["symbols"]["state"]
            or context+ui["bss_bytes"] != ui["symbols"]["memory_end"]
            or not UI_BASE < context < ui["symbols"]["memory_end"] <= UI_LIMIT <= STAGE1_BASE
            or any(v.to_bytes(4, "little") not in runtime for v in (UI_BASE, context))):
        raise ValueError("pair background UI does not match the core")
    return dict(stage1_headroom=stage["headroom"], ui_headroom=UI_LIMIT-ui["symbols"]["memory_end"],
                ui_context=hex(context), compiler=targets["compiler"], stock_image_used=False)


def check_pair_build(build, report):
    from tools.build_plugin import package_elf
    build = Path(build)
    if report["modes"] != ["pinhole-pair"]:
        raise ValueError("expected the exclusive pinhole pair profile")
    core = json.loads((build/"core/manifest.json").read_text(encoding="utf-8"))
    files = report["files"]
    if (core.get("pinhole_pair") is not True or core.get("art_enabled") is not False
            or core.get("sha256") != files["CORE.BIN"]
            or hashlib.sha256((build/"core/CORE.BIN").read_bytes()).hexdigest() != files["CORE.BIN"]
            or hashlib.sha256((build/"core/core.elf").read_bytes()).hexdigest() != core["elf_sha256"]):
        raise ValueError("pinhole pair build profile or core hash mismatch")
    linked = check_pair_targets(build, core)
    package, plugin = package_elf((build/"lut.elf").read_bytes())
    if package != (build/"lut.ep5p").read_bytes() or plugin["sha256"] != files["LUT.E5P"]:
        raise ValueError("LUT module differs from target ELF")
    report["target_link"] = dict(**linked, core_headroom=core["slot_headroom"],
                                 lut_headroom=3072-plugin["initialized_bytes"]-plugin["bss_bytes"],
                                 physical_camera_test=False, executed_on_camera=False)


def inspect(card,out,pair_build=None):
    """Validate a published EP5MODS card without the toolchain."""
    card,out=Path(card),Path(out)
    if out.exists():raise FileExistsError(out)
    report=inspect_card(card)
    if pair_build is not None:check_pair_build(pair_build,report)
    report['scope']='Exact card directory: frozen LIST.TXT grammar, E5P1 layout/relocation/CRC, arena fit, EP5LUT01/EP5CFG01 assets and SHA-256 readback; no ISP, cache or JPEG evidence'
    report['commands']={'this':' '.join(sys.argv)}
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    return report


def verify(build,card,out):
    build,card,out=map(Path,(build,card,out))
    if out.exists():raise FileExistsError(out)
    if (card/'manifest.json').is_file() and json.loads((card/'manifest.json').read_text(encoding='utf-8')).get('mode')=='pinhole-pair':
        raise ValueError('Use --pair-build for offline pair verification. The legacy REC probe requires slot 1.')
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
    group=p.add_mutually_exclusive_group()
    group.add_argument('--pair-build',type=Path,help='offline link set from build_native_core.py --pair-targets')
    group.add_argument('--build',type=Path,help='native core build with verification.json; omit for static card inspection')
    a=p.parse_args()
    result=inspect(a.card,a.out,a.pair_build) if a.build is None else verify(a.build,a.card,a.out)
    print(json.dumps(result,indent=2,ensure_ascii=False))
