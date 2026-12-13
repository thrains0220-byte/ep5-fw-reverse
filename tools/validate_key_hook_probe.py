"""W8 Hook-1 minimal working hook proof on the pinned E-P5 MN103 CPU model.

Executes the real dispatcher 0x7eab775c (entered at the after-prologue 0x7eab7761
used by the real GUI caller) against a synthetic descriptor whose callback is a
custom hook. Proves argument forwarding, exit->enter transition ordering,
descriptor/state update, passthrough, and negative return codes 1/2/3/4.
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
    with tempfile.TemporaryDirectory(prefix="ep5-key-hook-") as directory:
        binary = build_probe(ROOT / "tools/ep5_key_hook_probe.c", Path(directory))
        result = subprocess.run([str(binary), str(image)], capture_output=True,
                                text=True, timeout=60)
        if result.returncode:
            raise RuntimeError(f"probe failed ({result.returncode}): {result.stderr}")
    report = {"result": json.loads(result.stdout), "main_sha256": MAIN_SHA256,
              "cpu_revision": REVISION, "physical_camera_test": False,
              "scope": ("real dispatcher execution with synthetic descriptor/object; "
                        "custom hook callback; exit/enter transition; negative controls"),
              "not_tested": ["physical key generation", "firmware dial callback bodies",
                             "drawing", "SD I/O", "camera UI"]}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
