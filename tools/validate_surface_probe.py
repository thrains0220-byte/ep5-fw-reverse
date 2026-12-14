"""W15 route-B surface probe: does real Disp_LayerCustom dereference a caller buffer?

Runs tools/ep5_surface_probe.c on the pinned E-P5 MN103 model. The probe enters
the real 0x7e34e5ee through the stock caller frame (call [d2,d3,a2,a3],80) with
the real scratch-block helper 0x7e34e1a1, a caller-shaped layer parameter whose
address_trans[0] is a mapped 16-byte canary, and one run per stock branch of the
display-state global. It reports how many times the executed stock code read the
canary, the exact out-of-frame write set, and the two posts' arguments.

Pass here means the probe is consistent with the static facts and the canary was
never read; it does not by itself prove the display task never consumes the
buffer, because that task is not executed. The report states the scope exactly.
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

NOT_TESTED = [
    "the display task that consumes the 48-byte op ring at 0x605d84a4",
    "the flag poller for 0x605de218 that the op-35 handler 0x7e3658f5 sets",
    "real layer buffer lifetime, cache/DMA ownership and pixel format",
    "physical panel output; the camera was not connected",
]


def run_probe():
    image = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"
    if hashlib.sha256(image.read_bytes()).hexdigest() != MAIN_SHA256:
        raise ValueError("decoded E-P5 MAIN SHA-256 mismatch")
    with tempfile.TemporaryDirectory(prefix="ep5-surface-") as directory:
        binary = build_probe(ROOT / "tools/ep5_surface_probe.c", Path(directory))
        result = subprocess.run([str(binary), str(image)], capture_output=True,
                                text=True, timeout=120)
        if result.returncode:
            raise RuntimeError(f"probe failed ({result.returncode}): {result.stderr}")
        return {
            "result": json.loads(result.stdout),
            "main_sha256": MAIN_SHA256,
            "cpu_revision": REVISION,
            "physical_camera_test": False,
            "scope": ("real Disp_LayerCustom with the real scratch-block helper, a caller-shaped "
                      "layer parameter and a mapped canary in address_trans[0]; both stock "
                      "display-state branches; exact write allowlist; canary read count"),
            "not_tested": NOT_TESTED,
            "dependencies_sha256": {
                str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in (ROOT / "tools/ep5_surface_probe.c", Path(__file__),
                             ROOT / "tools/native_probe.py")
            },
        }


def main():
    print(json.dumps(run_probe(), indent=2))


if __name__ == "__main__":
    main()
