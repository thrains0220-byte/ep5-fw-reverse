"""W9 MN103 UI-module load smoke.

The real plugin loader loads and relocates the independently built camera-UI
E5P1 package at two arena bases; a fixture owner core publishes the additive
ABI v2 service and drives the published ops vtable through the same flow as the
host smoke (menu navigation, real LUT enumeration, Film/plugin gating, config
persistence across a module reload, host-model dispatcher exit->enter, v1-core
rejection and malformed-config negatives). Reports a model stack high-water
estimate. Synthetic emulator mappings only; installable/camera_ready/
physical_camera_test all stay false. Runs on Linux/WSL with the pinned toolchain
and emulator.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_mn103_lut import X, checked
from tools.native_probe import REVISION, build_probe
from tools.build_camera_ui import build_camera_ui

CARD = ROOT / "looks/EP5-Caduceus29-OneCard-FX.zip"
INDEX_NAMES = ("EP5LUT/INDEX.EP5", "EP5LUT/B02/INDEX.EP5", "EP5LUT/B03/INDEX.EP5")
UI_CONFIG_PATH = "EP5LUT/UI.EP5"


def build_core(build):
    build.mkdir(parents=True, exist_ok=True)
    sources = [ROOT / "tests/fixtures/ui_core_target.c",
               ROOT / "firmware/core/plugin_loader.c"]
    flags = ["-std=c99", "-O2", "-mno-am33", "-ffreestanding", "-fno-builtin",
             "-fno-tree-loop-distribute-patterns", "-fno-pic", "-fno-common",
             "-ffunction-sections", "-fdata-sections", "-Wall", "-Wextra", "-Werror",
             "-nostdlib", "-Wl,--gc-sections"]
    elf, binary = build / "core.elf", build / "core.bin"
    checked([X / "mn10300-elf-gcc", *flags, *sources,
             "-T", ROOT / "tests/fixtures/ui_core_target.ld", "-lgcc", "-o", elf])
    plain = checked([X / "mn10300-elf-objdump", "-d", "-m", "mn10300", elf]).splitlines()[3:]
    extended = checked([X / "mn10300-elf-objdump", "-d", "-m", "am33-2", elf]).splitlines()[3:]
    if plain != extended:
        raise ValueError("non-MN103 code in UI core fixture")
    checked([X / "mn10300-elf-objcopy", "-O", "binary", elf, binary])
    return binary


def symbol_offsets(elf):
    offsets = {}
    for line in checked([X / "mn10300-elf-nm", elf]).splitlines():
        parts = line.split()
        if len(parts) == 3:
            value, kind, name = parts
            name = name.lstrip("_")  # MN103 toolchain prefixes symbols with '_'
            if name in ("state", "ep5_ui_gui_bind", "ep5_ui_gui_object"):
                offsets[name] = int(value, 16)
    for name in ("state", "ep5_ui_gui_bind", "ep5_ui_gui_object"):
        if name not in offsets:
            raise ValueError(f"missing module symbol {name}")
    return offsets


def build_card():
    with ZipFile(CARD) as archive:
        payloads = [archive.read(name) for name in INDEX_NAMES]
    names = list(INDEX_NAMES) + [UI_CONFIG_PATH]
    dir_size = 4 + len(names) * 36
    entries, data = [], bytearray()
    off = dir_size
    for i, name in enumerate(names):
        if name == UI_CONFIG_PATH:
            payload, cap = b"", 64
        else:
            payload, cap = payloads[i], len(payloads[i])
        entries.append((name, off, len(payload), cap))
        data += payload
        if name == UI_CONFIG_PATH:
            data += b"\x00" * 64
        off += len(payload) + (64 if name == UI_CONFIG_PATH else 0)
    blob = bytearray(struct.pack("<I", len(entries)))
    for name, o, size, cap in entries:
        blob += name.encode().ljust(24, b"\x00") + struct.pack("<III", o, size, cap)
    blob += data
    return bytes(blob), entries


def run_case(runner, core, package, card, base, scenario, offs, flags, out_card):
    cmd = [str(runner), str(core), str(package), str(card), hex(base), str(scenario),
           str(offs["state"]), str(offs["ep5_ui_gui_bind"]), str(offs["ep5_ui_gui_object"]),
           "17", "3", str(flags), str(out_card)]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise RuntimeError(f"scenario {scenario} base {base:x}: {result.stdout} {result.stderr}")
    return json.loads(result.stdout)


def verify(out):
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = build_camera_ui(out / "module")
    package = out / "module/UI.ep5p"
    elf = out / "module/UI.elf"
    core = build_core(out / "core")
    runner = build_probe(ROOT / "tools/ep5_ui_smoke_probe.c", out / "cpu")
    offs = symbol_offsets(elf)
    card_bytes, entries = build_card()
    card = out / "card.bin"
    card.write_bytes(card_bytes)
    ui_off = next(o for n, o, s, c in entries if n == UI_CONFIG_PATH)

    cases = []
    for base in (0x22000000, 0x22400000):
        out_card = out / f"card-after-{base:x}.bin"
        case = run_case(runner, core, package, card, base, 1, offs, 1, out_card)
        if case["result"] or case["phase"] != 14:
            raise AssertionError(f"full flow failed: {case}")
        if (case["lut_number"], case["film_percent"], case["persist_magic"],
                case["reload_film"], case["reload_lut"], case["gui_ok"]) != (1, 94, 1, 1, 1, 1):
            raise AssertionError(f"full flow markers: {case}")
        if case["plugin_gate_bits"] != 31 or case["opened"] != case["closed"]:
            raise AssertionError(f"gating/io balance: {case}")
        if case["store_loads"] < 1 or case["store_replaces"] < 1:
            raise AssertionError(f"config store not exercised: {case}")
        record = out_card.read_bytes()[ui_off:ui_off + 52]
        if record[:7] != b"EP5UI01":
            raise AssertionError("persisted config record magic")
        cases.append(dict(name="full", base=hex(base), **case,
                          config_sha256=hashlib.sha256(record).hexdigest()))

    bad = out / "bad-header.ep5p"
    raw = bytearray(package.read_bytes())
    raw[60] ^= 1
    bad.write_bytes(raw)
    case = run_case(runner, core, bad, card, 0x22000000, 3, offs, 1, out / "card-bad.bin")
    if case["result"] or case["phase"] != 1 or case["opened"] != 0:
        raise AssertionError(f"malformed package not rejected cleanly: {case}")
    cases.append(dict(name="bad_package", base="0x22000000", **case))

    case = run_case(runner, core, package, card, 0x22000000, 2, offs, 1, out / "card-v1.bin")
    if case["result"] or case["phase"] != 1 or case["opened"] != 0:
        raise AssertionError(f"v1 core did not fail closed: {case}")
    cases.append(dict(name="v1_unsupported", base="0x22000000", **case))

    case = run_case(runner, core, package, card, 0x22000000, 4, offs, 0, out / "card-ram.bin")
    if case["result"] or case["phase"] != 14 or case["store_loads"] or case["store_replaces"]:
        raise AssertionError(f"RAM-only mode wrong: {case}")
    if case["opened"] != case["closed"]:
        raise AssertionError(f"RAM-only io balance: {case}")
    cases.append(dict(name="ram_only", base="0x22000000", **case))

    paths = [ROOT / p for p in (
        "firmware/core/plugin_loader.h", "firmware/core/plugin_loader.c",
        "firmware/core/camera_ui_api.h", "firmware/camera_ui.h", "firmware/camera_ui_gui.h",
        "plugins/ui/plugin.c", "plugins/ui/ui_plugin.h",
        "tests/fixtures/ui_core_target.c", "tests/fixtures/ui_core_target.ld",
        "tools/ep5_ui_smoke_probe.c", "tools/verify_ui_smoke.py", "tools/build_camera_ui.py",
        "tools/build_plugin.py")]
    report = dict(
        core_abi=1, ui_abi=2, installable=False, camera_ready=False, physical_camera_test=False,
        cpu_revision=REVISION, module=manifest, symbol_offsets=offs, cases=cases,
        stack_high_water_bytes=max(c["stack_high_water_bytes"] for c in cases),
        scope="Actual MN103 loader loads and relocates the independent camera-UI E5P1 package at "
              "two bases; the owner drives the published ABI v2 ops vtable through navigation, LUT "
              "enumeration, Film/plugin gating, config persistence across reload, dispatcher "
              "exit->enter, v1 rejection and malformed-config negatives.",
        art_bridge="the model maps the stock language-bank window zero-filled; the bridge must "
                   "decline before any slot-58 access, so a run that completes proves the ART page "
                   "and slot 58 are untouched while the bank table is not ready",
        not_tested=["production arena placement (frozen 4096 B region; awaiting W10 decision)",
                    "native E-P5 boot/SD executable residency", "instruction/data cache synchronization",
                    "real key/render/JPEG hook execution on camera", "physical stack high-water",
                    "the ART bridge against a filled language bank (needs the camera)"],
        dependencies_sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                             for p in paths})
    (out / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = verify(args.out)
    print(json.dumps({"cases": len(report["cases"]),
                      "stack_high_water_bytes": report["stack_high_water_bytes"],
                      "installable": False, "out": str(args.out)}))


if __name__ == "__main__":
    main()