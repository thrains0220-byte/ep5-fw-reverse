"""Run the E-P5 1.8 CPU0 message-buffer initializer and inspect REC_ART_POST."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.native_probe import MAIN_SHA256, REVISION, UPSTREAM, build_probe

MAIN = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"
SOURCE = ROOT / "tests/native_rec_queue_probe.c"
BASE = 0x7E101020
B3_DESCRIPTOR = 0x7E11C5C4
B3_NAME = 0x7E165342


def verify_under_wsl(script, image):
    """Run one of the original-kernel tests with the POSIX CPU model."""
    linux_image = subprocess.check_output(
        ["wsl.exe", "-e", "wslpath", "-u", str(image)], text=True, timeout=30
    ).strip()
    output = subprocess.check_output(
        ["wsl.exe", "--cd", str(ROOT), "-e", "env", "PYTHONDONTWRITEBYTECODE=1",
         "python3", script, "--image", linux_image], timeout=180,
    )
    return json.loads(output)


def verify(image=MAIN):
    image = Path(image).resolve()
    main = image.read_bytes()
    digest = sha256(main).hexdigest()
    if digest != MAIN_SHA256:
        raise ValueError("unexpected stock E-P5 1.8 MAIN SHA-256")
    if os.name == "nt":
        return verify_under_wsl("tools/verify_rec_queue.py", image)

    descriptor = struct.unpack_from("<5I", main, B3_DESCRIPTOR - BASE)
    name, queue_id = struct.unpack_from("<24sH", main, B3_NAME - BASE)
    name = name.rstrip(b"\0").decode("ascii")
    if descriptor != (0xB3, 0, 16, 20, 0) or name != "REC_ART_POST" or queue_id != 0xB3:
        raise ValueError("unexpected stock REC_ART_POST descriptor or name record")
    with TemporaryDirectory(prefix="ep5-rec-queue-") as tmp:
        build = Path(tmp)
        probe = build_probe(SOURCE, build)
        results = json.loads(subprocess.check_output([str(probe), str(image)], timeout=30))
        decoder_sha = sha256((build / "isa.inc").read_bytes()).hexdigest()
    expected = {
        "initialized_rows": 238, "modeled_allocations": 226, "configuration_end": 0x7E11C984,
        "b3_control": 0xA089184C, "b3_maximum_message_bytes": 16, "b3_ring_bytes": 20,
        "b3_allocator_request_bytes": 20, "b3_initial_free_bytes": 20, "b3_initial_item_count": 0,
    }
    if results != expected:
        raise ValueError(f"unexpected original message-buffer initialization: {results}")
    sources = [SOURCE, Path(__file__), ROOT / "tools/ep5_image_probe.c",
               ROOT / "tools/native_probe.py", UPSTREAM / "emu/cpu.c", UPSTREAM / "emu/emu.h",
               UPSTREAM / "emu/gen.py", *sorted((UPSTREAM / "emu/isa").glob("*.igen"))]
    return {
        "main_sha256": digest, "cpu_revision": REVISION,
        "queue_name": name, "queue_id": queue_id,
        "config_address": hex(B3_DESCRIPTOR), "descriptor_words": list(descriptor),
        "cpu_results": results,
        "sources_sha256": {p.resolve().relative_to(ROOT).as_posix(): sha256(p.read_bytes()).hexdigest()
                           for p in sources},
        "generated_decoder_sha256": decoder_sha,
        "executed": ["CPU0 configuration pointer registration", "all message-buffer descriptors",
                     "kernel control-block initialization and allocator size requests"],
        "models": ["CPU0 number, local control RAM and stack",
                   "allocator returns distinct aligned host-chosen addresses"],
        "outside_scope": ["complete system boot", "queue scheduling and runtime traffic",
                          "FILE and ISP completion", "physical camera"],
        "physical_camera_test": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, default=MAIN)
    parser.add_argument("--out", type=Path, help="save the JSON report")
    args = parser.parse_args()
    report = json.dumps(verify(args.image), indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
    else:
        sys.stdout.write(report)


if __name__ == "__main__":
    main()
