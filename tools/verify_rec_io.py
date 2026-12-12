"""Verify the assembled REC receive bridge and original REC task delay off-camera."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.native_probe import MAIN_SHA256, REVISION, build_probe
from tools.verify_rec_queue import MAIN, verify_under_wsl

PROBE = ROOT / "tests/native_rec_io_probe.c"
ASSEMBLY = ROOT / "firmware/core/ep5_rec_io.S"
LINKER_SCRIPT = ROOT / "firmware/core/stage1.ld"
TOOLCHAIN = ROOT / "toolchains/mn103/bin"
ENTRIES = {"_ep5_native_queue_route": 0x7E132FDE, "_ep5_native_queue_read": 0x7E117C7C,
           "_ep5_native_queue_read_remote": 0x7E13307E}


def build_bridge(directory):
    # Resolve the same three symbols that the platform resolves. The test's
    # independent absolute origin is in emulated scratch RAM, away from ROM.
    linker_source = LINKER_SCRIPT.read_text()
    symbols = {}
    for name in ENTRIES:
        match = re.search(rf"^\s*{name}\s*=\s*(0x[0-9a-fA-F]+)\s*;", linker_source, re.M)
        if not match or int(match.group(1), 16) != ENTRIES[name]:
            raise ValueError(f"unexpected E-P5 1.8 link target for {name}")
        symbols[name] = match.group(1)
    obj, elf, binary = [directory / ("rec_io." + ext) for ext in ("o", "elf", "bin")]
    subprocess.run([TOOLCHAIN / "mn10300-elf-as", "-o", obj, ASSEMBLY], check=True)
    subprocess.run([TOOLCHAIN / "mn10300-elf-ld", "-Ttext=0x10001000", "-e", "_ep5_rec_receive",
                    *(f"--defsym={sym}={value}" for sym, value in symbols.items()),
                    "-o", elf, obj], check=True)
    subprocess.run([TOOLCHAIN / "mn10300-elf-objcopy", "-O", "binary", "-j", ".text", elf, binary],
                   check=True)
    return binary


def verify(image=MAIN):
    image = Path(image).resolve()
    digest = sha256(image.read_bytes()).hexdigest()
    if digest != MAIN_SHA256:
        raise ValueError("unexpected stock E-P5 1.8 MAIN SHA-256")
    if os.name == "nt":
        return verify_under_wsl("tools/verify_rec_io.py", image)
    with TemporaryDirectory(prefix="ep5-rec-io-") as tmp:
        directory = Path(tmp)
        bridge = build_bridge(directory)
        probe = build_probe(PROBE, directory)
        output = subprocess.check_output([probe, image, bridge], text=True, timeout=30)
        assembled_digest = sha256(bridge.read_bytes()).hexdigest()
        decoder_digest = sha256((directory / "isa.inc").read_bytes()).hexdigest()
    rows = [json.loads(line) for line in output.splitlines()]
    receives = [row for row in rows if row["kind"] == "receive"]
    rejections = [row for row in rows if row["kind"] == "rejected_send"]
    delays = [row for row in rows if row["kind"] == "delay"]
    if ([row["return_count"] for row in receives] != [12, 16, 11, 12, 16, 12, 12, 16]
            or [(row["bytes"], row["send_status"]) for row in rejections] != [(17, -17)]
            or [(row["argument"], row["ticks_before_ready"]) for row in delays] != [(0, 1), (1, 2), (3, 4)]
            or len(rows) != len(receives) + len(rejections) + len(delays)):
        raise ValueError("incomplete or inconsistent REC I/O probe output")
    sources = [PROBE, ROOT / "tests/native_rec_queue_probe.c", ROOT / "tools/ep5_image_probe.c",
               ASSEMBLY, LINKER_SCRIPT, Path(__file__), ROOT / "tools/verify_rec_queue.py",
               ROOT / "tools/native_probe.py"]
    return {
        "main_sha256": digest, "cpu_revision": REVISION,
        "sources_sha256": {p.resolve().relative_to(ROOT).as_posix(): sha256(p.read_bytes()).hexdigest()
                           for p in sources},
        "assembled_bridge_sha256": assembled_digest, "generated_decoder_sha256": decoder_digest,
        "original_local_route": hex(ENTRIES["_ep5_native_queue_read"]), "queue": "REC_ART_POST",
        "stock_delay": {"entry": "0x7e3f7f93", "caller": "0x7e3f226b",
                        "kernel": "0x7e111687", "timeout_scan": "0x7e1176a6"},
        "receive": receives, "rejected_send": rejections, "delay": delays,
        "executed": ["stock B3 initialization, message size guard, ring send and receive",
                     "assembled receive bridge and original task/core routing",
                     "stock delay, timeout-queue traversal and ready-queue reinsertion"],
        "models": ["one CPU0 REC_IMAGE task, control RAM and allocator addresses",
                   "cross-core lock entry/exit, scheduler context switch and tick delivery"],
        "outside_scope": ["remote receives", "physical tick duration", "actual task interleaving",
                          "ISP and photo pipeline"], "physical_camera_test": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, default=MAIN)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    data = json.dumps(verify(args.image), indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(data, encoding="utf-8")
    else:
        sys.stdout.write(data)
