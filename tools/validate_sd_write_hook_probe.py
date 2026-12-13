"""W8 Hook-3 minimal working SD-write hook proof on the pinned E-P5 MN103 model.

Executes the real stock write veneer 0x7e29159b with a synthetic buffer/handle.
The backend selector 0x7e2914f1 is intercepted to force the message path; the
RTOS message backend 0x7e13452b is intercepted to record the marshaled request.
Proves the 4 args are read, the stack param block is built, message 0x10003 is
posted on the FILEFGND channel with buf/size/count/file, the backend result is
returned via ret [d2,d3,a2,a3],40, and forcing the selector to 1 reaches the
direct backend 0x7e296798 instead (branch-selection control). No card I/O.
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
    with tempfile.TemporaryDirectory(prefix="ep5-sd-write-hook-") as directory:
        binary = build_probe(ROOT / "tools/ep5_sd_write_hook_probe.c", Path(directory))
        result = subprocess.run([str(binary), str(image)], capture_output=True,
                                text=True, timeout=60)
        if result.returncode:
            raise RuntimeError(f"probe failed ({result.returncode}): {result.stderr}")
    report = {"result": json.loads(result.stdout), "main_sha256": MAIN_SHA256,
              "cpu_revision": REVISION, "physical_camera_test": False,
              "scope": ("real write veneer execution with synthetic buffer/handle; "
                        "message 0x10003 param marshal; result return; frame-40; "
                        "direct-branch selection control"),
              "not_tested": ["physical SD mount/write/latency", "FILEFGND consumption",
                             "rename/delete veneers", "atomic multi-file commit",
                             "camera UI", "drawing"]}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
