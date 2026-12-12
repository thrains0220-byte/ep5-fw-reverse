"""Verify the linked neutral ART finalizer in original E-P5 1.8 control flow.

This produces offline evidence, never an installable firmware image.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.cave_entry import build_payload
from tools.native_contracts import CAPTURE_SOURCES
from tools.native_probe import MAIN_SHA256, REVISION, build_probe


def verify(image):
    image = Path(image).resolve()
    with TemporaryDirectory(prefix="ep5-art-finish-") as tmp:
        tmp = Path(tmp)
        module = build_payload(image, tmp / "module")
        runner = build_probe(ROOT / "tests/native_art_finish_probe.c", tmp / "cpu", CAPTURE_SOURCES)
        offsets = [str(module[k]) for k in ("control_offset", "look_state_offset",
                                            "art_list_entry_offset", "art_neutral_finish_offset")]
        cases = []
        for name in ("disabled", "pinhole", "no-table", "zero-amount", "success", "failed", "empty", "mismatch", "reuse"):
            result = subprocess.run([str(runner), str(image), str(tmp / "module/film.bin"), name, *offsets],
                                    capture_output=True, text=True, timeout=15)
            if result.returncode:
                raise RuntimeError(f"{name}: exit {result.returncode}: {result.stderr}")
            case = json.loads(result.stdout)
            shots = 2 if name == "reuse" else int(name in ("success", "failed", "empty", "mismatch"))
            failed, empty, mismatch = name == "failed", name == "empty", name == "mismatch"
            expected = dict(name=name, shots=shots, terminal_calls=shots*(1 if failed else 2),
                            replies=shots, reply_status=0x9a08 if failed else 0x9a06 if empty or mismatch else 0,
                            codec_calls=0 if failed or empty or mismatch else shots, releases=0 if empty else shots,
                            allocations=shots, manual_terminal_insertions=0, list_registers_preserved=True)
            if case != expected:
                raise AssertionError(f"{name}: {case} != {expected}")
            cases.append(case)
    paths = [ROOT / p for p in ("firmware/ep5_art_finish.S", "firmware/ep5_art_entry.S",
                                "firmware/ep5_art_entry.c", "firmware/ep5_art_entry.ld",
                                "tests/native_art_finish_probe.c", "tools/ep5_contract_probe.c",
                                "tools/cave_entry.py", "tools/verify_art_finish.py", "tools/native_contracts.py",
                                "tools/native_probe.py", "tests/test_art_finish.py")]
    paths += [*CAPTURE_SOURCES, *(p.with_suffix(".h") for p in CAPTURE_SOURCES)]
    return dict(main_sha256=MAIN_SHA256, cpu_revision=REVISION, installable=False,
                physical_camera_test=False, module=module, cases=cases,
                scope="Original list builder enters the linked registration veneer and installs the production "
                      "callback. Original RAW-to-YC initializer, ISP-result ingestion, final pass, worker "
                      "reply assembly, REC queue receive, JPEG descriptor builder and buffer release execute.",
                models=["active LUT state is prepublished by the fixture; file loading is tested separately",
                        "allocator, queue services and JPEG request are inherited explicit sinks",
                        "RAW-to-YC submission and preceding ISP stages are represented by a stage-six result",
                        "the fixture invokes the original initializer and models worker consumption of its pointer",
                        "the preceding REC geometry reset is represented when reusing the same packet"],
                not_tested=["ISP pixel output or full-frame surface layout", "DMA/cache ownership",
                            "hardware task timing", "actual JPEG encoding", "boot or camera installation"],
                dependencies_sha256={str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest() for p in paths})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, default=ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = verify(args.image)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    print(json.dumps({"cases": len(report["cases"]), "installable": False, "out": str(args.out)}))


if __name__ == "__main__":
    main()
