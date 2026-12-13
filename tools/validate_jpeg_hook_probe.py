"""W8 Hook-4 minimal working standard-JPEG pre-encode insertion-point proof.

Proves the standard (non-ART) JPEG entry 0x7e3f4884 (REC MISC YC2JPG) is a clean
pre-encode insertion point: intercept the entry, read A0(ctx)/A1(param) and the
marshaled param words, return via the caller's frame-16. Negative control: with
interception disabled and a bad ctx, the real entry dereferences (84,ctx) and
aborts. The standard path is selected when ctx+88==0x100F and gate
0x7e3ed3ca(ctx,3)==1; the ART/alternate path (0x7e3ed85c) is the else branch where
the existing pinhole-I before_jpeg hook lives. No encode runs, no card I/O.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.native_probe import MAIN_SHA256, REVISION, build_probe


def main():
    image = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"
    if hashlib.sha256(image.read_bytes()).hexdigest() != MAIN_SHA256:
        raise ValueError("decoded E-P5 MAIN SHA-256 mismatch")
    with tempfile.TemporaryDirectory(prefix="ep5-jpeg-hook-") as directory:
        binary = build_probe(ROOT / "tools/ep5_jpeg_hook_probe.c", Path(directory))
        result = subprocess.run([str(binary), str(image)], capture_output=True,
                                text=True, timeout=60)
        if result.returncode:
            raise RuntimeError(f"probe failed ({result.returncode}): {result.stderr}")
    report = {"result": json.loads(result.stdout), "main_sha256": MAIN_SHA256,
              "cpu_revision": REVISION, "physical_camera_test": False,
              "scope": ("standard YC2JPG entry interception; ctx/param read; param "
                        "block readable; frame-16 restore; bad-ctx abort control"),
              "not_tested": ["real REC-path dynamic execution to the entry",
                             "YC buffer layout / LUT-Film pixel processing",
                             "actual JPEG encode output", "full mode matrix",
                             "thumbnail / alternate-aspect paths", "camera UI"]}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
