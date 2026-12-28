import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
PACKAGE_ROOT = HERE.parent
sys.path.insert(0, str(PACKAGE_ROOT))
sys.path.insert(0, str(HERE))
import common  # noqa: E402

from ep5emu.loader import encode_block, encode_container, parse_container, build_plan  # noqa: E402

RUN = PACKAGE_ROOT / "run.py"


class CliTests(unittest.TestCase):
    def test_cli_json_text_and_loader_only(self):
        # Synthetic container: spin loop so stepped run reaches the safe step limit.
        payload = common.nop_padded(common.jmp_rel16(0), 0x40)
        block = encode_block(payload, load_address=0x402C0000, flags=0x0100)
        container_bytes = encode_container([block])
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            image = tmp_path / "SYNTHETIC.BIN"
            image.write_bytes(container_bytes)
            json_out = tmp_path / "trace.json"
            text_out = tmp_path / "trace.txt"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(RUN),
                    "--image",
                    str(image),
                    "--profile",
                    "generic",
                    "--no-hash-check",
                    "--max-steps",
                    "4",
                    "--mmio",
                    "strict",
                    "--json-out",
                    str(json_out),
                    "--text-out",
                    str(text_out),
                    "--quiet",
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout, "")
            trace = json.loads(json_out.read_text(encoding="utf-8"))
            self.assertEqual(trace["schema"], "ep5-emu-trace/1")
            self.assertEqual(trace["run"]["stop"]["reason"], "step_limit")
            self.assertEqual(trace["run"]["executed_steps"], 4)
            self.assertIn("stub vsc:", text_out.read_text(encoding="utf-8"))

            proc2 = subprocess.run(
                [
                    sys.executable,
                    str(RUN),
                    "--image",
                    str(image),
                    "--profile",
                    "generic",
                    "--no-hash-check",
                    "--loader-only",
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc2.returncode, 0, proc2.stderr)
            plan_summary = json.loads(proc2.stdout)
            self.assertEqual(plan_summary["main"]["length"], 0x40)
            self.assertEqual(plan_summary["profile"], "generic")

            # CLI rejects a corrupted image with exit code 2.
            corrupt = tmp_path / "CORRUPT.BIN"
            bad = bytearray(container_bytes)
            bad[40] ^= 1
            corrupt.write_bytes(bytes(bad))
            proc3 = subprocess.run(
                [
                    sys.executable,
                    str(RUN),
                    "--image",
                    str(corrupt),
                    "--profile",
                    "generic",
                    "--no-hash-check",
                    "--loader-only",
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(proc3.returncode, 2)
            self.assertIn("loader error", proc3.stderr)

    def test_gitignore_protects_firmware_and_traces(self):
        gitignore = PACKAGE_ROOT / ".gitignore"
        self.assertTrue(gitignore.is_file())
        repo_root = PACKAGE_ROOT.parents[1]
        ignored = [
            "tools/ep5-emu/trace.json",
            "tools/ep5-emu/trace.txt",
            "tools/ep5-emu/dump.bin",
            "tools/ep5-emu/dump.BIN",
            "tools/ep5-emu/dump.bIn",
            "tools/ep5-emu/dump.ROM",
            "tools/ep5-emu/dump.Rom",
            "tools/ep5-emu/unpacked/main.bin",
            "tools/ep5-emu/out/real.trace.json",
            "tools/ep5-emu/traces/run.txt",
        ]
        for path in ignored:
            with self.subTest(ignored=path):
                proc = subprocess.run(
                    ["git", "-C", str(repo_root), "check-ignore", "--no-index", "-q", path],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(proc.returncode, 0, f"{path} should be ignored: {proc.stderr}")
        for path in ("tools/ep5-emu/run.py", "tools/ep5-emu/ep5emu/cpu.py", "tools/ep5-emu/tests/test_cli.py"):
            with self.subTest(tracked=path):
                proc = subprocess.run(
                    ["git", "-C", str(repo_root), "check-ignore", "--no-index", "-q", path],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertNotEqual(proc.returncode, 0, f"{path} must not be ignored")


if __name__ == "__main__":
    unittest.main()
