"""W13 key/render binding probe on the pinned E-P5 MN103 model.

Builds the real Stage1 overlay (W12 activation + the two W13 cave veneers), the
W13 target fixture with the pinned mn10300-elf toolchain, and runs both in the
E-M10 CPU model at revision 6adb3bef. The probe proves, from executed code:

  A. the owner decisions on the target ABI: an idle tick arms, closed navigation
     and unknown events stay stock, OK is the UI's while closed, a capture
     disarms and clears the stale queue, an idle tick re-arms, a refused draw
     reports stock and writes nothing;
  B. the real GUI message-loop dispatch site 0x7eab7b4f: events the UI does not
     own reach the real dispatcher 0x7eab7761 with object/event/param1/param2
     unchanged, owned events never do, and the stock controller state survives;
  C. the real Disp_LayerCustom body behind the W13 render veneer: a foreground
     page is drawn into the borrowed surface, every other case draws nothing,
     and the stock layered post still happens (the fallback is the stock
     picture), with the frame-80 return restoring SP.

Synthetic mappings and a synthetic camera-UI service only; no camera, card or
display task. `installable`, `camera_ready` and `physical_camera_test` stay
false, and so does every hardware claim.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.build_native_core import build_stage1
from tools.check_mn103_lut import X, checked
from tools.native_probe import MAIN_SHA256, REVISION, build_probe

STOCK = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"
FIXTURE = ROOT / "tests/fixtures/ui_bind_target.c"
FIXTURE_LD = ROOT / "tests/fixtures/ui_bind_target.ld"
PROBE = ROOT / "tools/ep5_ui_bind_probe.c"
STAGE1_SYMBOLS = ("_ep5_ui_owner_tick", "_ep5_ui_owner_surface", "_ep5_ui_owner_key",
                  "_ep5_ui_owner_render", "_ep5_ui_owner_armed", "_ep5_ui_owner_queued",
                  "_ep5_key_entry", "_ep5_render_entry")


def build_fixture(out):
    out.mkdir(parents=True, exist_ok=True)
    elf, binary = out / "ui-bind.elf", out / "ui-bind.bin"
    flags = ["-std=c99", "-O2", "-mno-am33", "-ffreestanding", "-fno-builtin",
             "-fno-tree-loop-distribute-patterns", "-fno-pic", "-fno-common",
             "-ffunction-sections", "-fdata-sections", "-Wall", "-Wextra", "-Werror",
             "-nostdlib", "-Wl,--gc-sections"]
    checked([X / "mn10300-elf-gcc", *flags, "-I", ROOT / "firmware",
             "-I", ROOT / "firmware/core", FIXTURE, "-T", FIXTURE_LD, "-lgcc", "-o", elf])
    plain = checked([X / "mn10300-elf-objdump", "-d", "-m", "mn10300", elf]).splitlines()[3:]
    extended = checked([X / "mn10300-elf-objdump", "-d", "-m", "am33-2", elf]).splitlines()[3:]
    if plain != extended:
        raise ValueError("non-MN103 code in the W13 binding fixture")
    checked([X / "mn10300-elf-objcopy", "-O", "binary", elf, binary])
    symbols = {}
    for line in checked([X / "mn10300-elf-nm", "-n", elf]).splitlines():
        parts = line.split()
        if len(parts) == 3:
            symbols[parts[2]] = int(parts[0], 16)
    for name in ("_ep5_probe", "_ep5_fixture_state"):
        if name not in symbols:
            raise ValueError("the fixture is missing " + name)
    return dict(elf=elf, binary=binary, symbols=symbols,
                sha256=hashlib.sha256(binary.read_bytes()).hexdigest())


def stage1_symbols(elf):
    symbols = {}
    for line in checked([X / "mn10300-elf-nm", "-n", elf]).splitlines():
        parts = line.split()
        if len(parts) == 3:
            symbols[parts[2]] = int(parts[0], 16)
    missing = [name for name in STAGE1_SYMBOLS if name not in symbols]
    if missing:
        raise ValueError("Stage1 is missing the W13 binding: " + ", ".join(missing))
    return symbols


def verify(out, reuse=False):
    out = Path(out)
    if reuse and (out / "report.json").exists():
        return json.loads((out / "report.json").read_text())
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    if hashlib.sha256(STOCK.read_bytes()).hexdigest() != MAIN_SHA256:
        raise ValueError("decoded E-P5 MAIN SHA-256 mismatch")
    stage1 = build_stage1(out / "stage1", STOCK)
    overlay = out / "stage1/MAIN.overlay.bin"
    symbols = stage1_symbols(out / "stage1/stage1.elf")
    fixture = build_fixture(out / "fixture")
    binary = build_probe(PROBE, out / "probe")
    command = [str(binary), str(overlay), str(fixture["binary"]),
               hex(fixture["symbols"]["_ep5_probe"]), hex(fixture["symbols"]["_ep5_fixture_state"]),
               *[hex(symbols[name]) for name in STAGE1_SYMBOLS[:6]]]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise RuntimeError(f"probe failed ({result.returncode}): {result.stderr}")
    observations = json.loads(result.stdout)

    # The overlay must really carry the two W13 jumps, and both must land on the
    # Stage1 veneers rather than on a leftover stock call.
    image = overlay.read_bytes()
    sites = {"_ep5_key_entry": (0x7EAB7B61, 0x7EAB7B66),
             "_ep5_render_entry": (0x7E34E5EE, 0x7E34E5F8)}
    for name, (site, continuation) in sites.items():
        offset = site - 0x7E101020
        if image[offset] != 0xDC:
            raise ValueError(f"overlay site {site:#x} is not a jump")
        displacement = int.from_bytes(image[offset + 1:offset + 5], "little", signed=True)
        target = site + displacement
        if target != symbols[name]:
            raise ValueError(f"overlay site {site:#x} jumps to {target:#x}, not {name}")
        body = checked([X / "mn10300-elf-objdump", "-d", "-m", "mn10300",
                        out / "stage1/stage1.elf"]).splitlines()
        text = "\n".join(body)
        if not re.search(r"jmp\t%x\b" % continuation, text):
            raise ValueError("%s does not resume at %#x" % (name, continuation))

    report = dict(
        main_sha256=MAIN_SHA256, cpu_revision=REVISION,
        overlay_sha256=stage1["overlay_sha256"], stage1_sha256=stage1["stage1_sha256"],
        fixture_sha256=fixture["sha256"],
        binding=dict(key_site="0x7eab7b61", key_dispatch="0x7eab7761",
                     key_continuation="0x7eab7b66", key_veneer=hex(symbols["_ep5_key_entry"]),
                     render_site="0x7e34e5ee", render_body="0x7e34e5f8",
                     render_veneer=hex(symbols["_ep5_render_entry"]),
                     draw_service="0x7e354e62"),
        observations=observations,
        scope=("real patched MAIN overlay, real W13 cave veneers and the real "
               "Disp_LayerCustom body; synthetic GUI controller, synthetic camera-UI "
               "service and synthetic layer parameter; model only"),
        not_tested=["real key producer task and its parameter encoding",
                    "the stock display task consuming the posted layer message",
                    "real OSD layer buffer lifetime, cache sync and font resources",
                    "physical panel output", "SD I/O", "a real camera"],
        installable=False, camera_ready=False, physical_camera_test=False)
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/w13/bind")
    parser.add_argument("--reuse", action="store_true")
    args = parser.parse_args()
    print(json.dumps(verify(args.out, args.reuse), indent=2))
