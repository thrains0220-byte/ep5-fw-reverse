#!/usr/bin/env python3
"""Build and execute the grain-only Film E5P1 load/stop/reload target test."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from plugins.film.build_variant import build_variant  # noqa: E402
from tools.build_plugin import tool  # noqa: E402
from tools.native_probe import REVISION, build_probe  # noqa: E402

X = ROOT / "toolchains/mn103/bin"


def checked(command):
    result = subprocess.run([str(part) for part in command], capture_output=True,
                            text=True, timeout=120)
    if result.returncode:
        raise RuntimeError(f"Command failed: {command}\n{result.stdout[-2000:]}\n"
                           f"{result.stderr[-6000:]}")
    return result.stdout


def build_core(out):
    out.mkdir(parents=True, exist_ok=True)
    elf, binary = out / "film-core.elf", out / "film-core.bin"
    sources = [ROOT / "plugins/film/target_fixture.c", ROOT / "firmware/core/photo_core.c",
               ROOT / "firmware/core/camera_ui_service.c",
               ROOT / "firmware/core/plugin_loader.c", ROOT / "firmware/core/module_manager.c",
               ROOT / "firmware/core/runtime.c", ROOT / "firmware/film.c",
               ROOT / "firmware/lut.c"]
    flags = ["-std=c99", "-O2", "-mno-am33", "-ffreestanding", "-fno-builtin",
             "-fno-tree-loop-distribute-patterns", "-fno-pic", "-fno-common",
             "-ffunction-sections", "-fdata-sections", "-Wall", "-Wextra", "-Werror",
             "-nostdlib", "-I", ROOT / "firmware", "-I", ROOT / "firmware/core"]
    checked([X / "mn10300-elf-gcc", *flags, *sources,
             "-T", ROOT / "plugins/film/target_fixture.ld", "-Wl,--gc-sections",
             "-lgcc", "-o", elf])
    plain = checked([X / "mn10300-elf-objdump", "-d", "-m", "mn10300", elf]).splitlines()[3:]
    extended = checked([X / "mn10300-elf-objdump", "-d", "-m", "am33-2", elf]).splitlines()[3:]
    if plain != extended:
        raise ValueError("target fixture contains instructions that decode differently as AM33")
    (out / "film-core.s").write_text("\n".join(plain) + "\n")
    checked([X / "mn10300-elf-objcopy", "-O", "binary", elf, binary])
    return binary


def verify_target(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError(f"target output directory must be empty: {out}")
    grain = build_variant("grain", out / "FILM_GRAIN.ep5p")
    core = build_core(out)
    runner = build_probe(ROOT / "plugins/film/target_probe.c", out / "cpu")
    cases = []
    for base in (0x22000000, 0x22400000):
        for scenario, name in ((0, "grain_load_reload"), (1, "spatial_rejected"),
                               (2, "all_off_bypass")):
            frame = out / f"{base:x}-{name}.yuyv"
            run = subprocess.run([str(runner), str(core), str(out / "FILM_GRAIN.ep5p"),
                                  str(scenario), hex(base), str(frame)],
                                 capture_output=True, text=True, timeout=30)
            if run.returncode:
                raise RuntimeError(f"{name}/{base:x}: {run.stdout}\n{run.stderr}")
            case = json.loads(run.stdout)
            if case["result"]:
                raise AssertionError(case)
            if scenario == 0:
                assert case["token"] and case["next_token"] and case["token"] != case["next_token"]
                assert case["remaining_effects"] == 0
                assert (case["claims"], case["submits"], case["discards"]) == (2, 2, 0)
                assert case["busy_stop"] == 1 and case["owner_changed"] == 1
                assert case["start_result"] == case["reload_start_result"] == 0
                assert case["photo_result"] == case["reload_photo_result"] == 1
                assert case["modified"] == case["reload_modified"] == 1
                assert case["plugin_starts"] == case["plugin_stops"] == 2
            elif scenario == 1:
                assert case["start_result"] == -5
                assert case["remaining_effects"] == case["claims"] == 0
                assert case["plugin_starts"] == 1 and case["plugin_stops"] == 0
            else:
                assert case["start_result"] == 0 and case["token"] == 0
                assert case["claims"] == case["submits"] == case["discards"] == 0
                assert case["plugin_starts"] == case["plugin_stops"] == 1
            cases.append(dict(name=name, base=hex(base), **case,
                              output_sha256=hashlib.sha256(frame.read_bytes()).hexdigest()))
    paths = [ROOT / "plugins/film/grain_plugin.c", ROOT / "plugins/film/plugin.c",
             ROOT / "plugins/film/build_variant.py", ROOT / "plugins/film/target_fixture.c",
             ROOT / "plugins/film/target_fixture.ld", ROOT / "plugins/film/target_probe.c",
             ROOT / "plugins/film/verify_target.py", ROOT / "firmware/film_fx.c",
             ROOT / "firmware/film.c", ROOT / "firmware/lut.c",
             ROOT / "firmware/core/plugin_api.h", ROOT / "firmware/core/plugin_config.h",
             ROOT / "firmware/core/photo_core.c", ROOT / "firmware/core/plugin_loader.c",
             ROOT / "firmware/core/module_manager.c", ROOT / "tools/native_probe.py"]
    report = dict(scope="Actual MN103 E5P1 load, photo process, stop and reload in a 3072-byte arena",
                  cpu_revision=REVISION, grain=grain, cases=cases,
                  physical_camera_test=False,
                  dependencies_sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                                       for p in paths})
    (out / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = verify_target(args.out)
    print(json.dumps({"cases": len(report["cases"]), "grain_bytes": report["grain"]["package_bytes"],
                      "grain_sha256": report["grain"]["sha256"], "out": str(args.out)}))


if __name__ == "__main__":
    main()
