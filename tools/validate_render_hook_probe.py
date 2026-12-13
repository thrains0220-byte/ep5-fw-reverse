"""W8 Hook-2 minimal working render-hook proof on the pinned E-P5 MN103 model.

Executes the real Disp_LayerCustom 0x7e34e5ee with a synthetic layer parameter
struct. Log/field-report helpers and alternate-branch display services are
replaced by matching `ret` instructions; the buffer-address helper publishes two
scratch pointers; the draw service 0x7e354e62 is intercepted to record the
marshaled parameter. Proves the named param struct is read and marshaled, the
draw service is reached with the stock argument contract (async message post),
the frame-80 return restores SP, and a bad param pointer aborts (negative).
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
    with tempfile.TemporaryDirectory(prefix="ep5-render-hook-") as directory:
        binary = build_probe(ROOT / "tools/ep5_render_hook_probe.c", Path(directory))
        result = subprocess.run([str(binary), str(image)], capture_output=True,
                                text=True, timeout=60)
        if result.returncode:
            raise RuntimeError(f"probe failed ({result.returncode}): {result.stderr}")
    report = {"result": json.loads(result.stdout), "main_sha256": MAIN_SHA256,
              "cpu_revision": REVISION, "physical_camera_test": False,
              "scope": ("real Disp_LayerCustom execution with synthetic param; "
                        "param read + marshal; async draw-service post; frame-80 "
                        "return; bad-pointer negative control"),
              "not_tested": ["display task consumption of the posted message",
                             "real layer buffer lifetime / cache sync",
                             "font/OSD coordinate + language resources",
                             "physical panel output", "SD I/O", "camera UI"]}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
