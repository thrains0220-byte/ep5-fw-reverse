"""Host cases for the production boot status mapping.

The probe arguments are derived from two stock words; these cases pin the mapping
(which stock values count as a normal entry and which reset causes hold STOCK)
and the late-evidence recheck. The values are synthetic: no camera was read, and
the two stock addresses are replaced by injected readers.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"


@unittest.skipUnless((WINDOWS and shutil.which("wsl.exe")) or
                     (sys.platform.startswith("linux") and shutil.which("cc")),
                     "requires Linux cc or WSL with cc")
class BootStatusHostTests(unittest.TestCase):
    CASES = ("entry", "reset", "unproven_holds", "late_entry", "recheck_keeps",
             "recheck_passes")

    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        path = str(Path(temp.name) / "boot-status-host")
        cls.prefix = ["wsl.exe", "--cd", str(ROOT), "-e"] if WINDOWS else []
        if WINDOWS:
            path = subprocess.run([*cls.prefix, "wslpath", "-a", path], capture_output=True,
                                  check=True, timeout=30).stdout.decode().strip()
        cls.exe = path
        result = subprocess.run([*cls.prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra",
                                 "-Werror", "-ffreestanding", "-fno-builtin", "-fno-pie",
                                 "-no-pie", "-Ifirmware", "-Ifirmware/core",
                                 "tests/fixtures/boot_status_host.c",
                                 "firmware/core/boot_status.c",
                                 "firmware/core/boot_policy.c", "-o", cls.exe],
                                cwd=ROOT, capture_output=True, timeout=90)
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))

    def check_case(self, name):
        result = subprocess.run([*self.prefix, self.exe, name], cwd=ROOT,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))

    def test_cases(self):
        for name in self.CASES:
            with self.subTest(case=name):
                self.check_case(name)


class ProductionCallSiteTests(unittest.TestCase):
    """The shipped FILEFGND veneer must announce the boot before it can tick."""

    def test_probe_precedes_the_file_tick(self):
        source = (ROOT / "firmware/core/native_veneers.S").read_text()
        body = source.split("_ep5_file_entry:", 1)[1].split("_ep5_file_open:", 1)[0]
        probe = body.find("call _ep5_core_boot_probe")
        receive = body.find("call _ep5_native_file_receive")
        tick = body.find("call _ep5_core_file_tick")
        self.assertNotEqual(probe, -1, "the veneer does not call the boot probe")
        self.assertNotEqual(tick, -1, "the veneer no longer calls the file tick")
        self.assertLess(probe, receive, "the probe runs after the stock file receive")
        self.assertLess(probe, tick, "the probe runs after the loader tick")

    def test_probe_is_the_only_production_caller(self):
        stage1 = (ROOT / "firmware/core/stage1.c").read_text()
        self.assertIn("void ep5_core_boot_probe(void)", stage1)
        self.assertIn("if(noticed)return;", stage1)
        self.assertIn("ep5_boot_status_entry()", stage1)
        self.assertIn("ep5_boot_status_reset()", stage1)


if __name__ == "__main__":
    unittest.main()
