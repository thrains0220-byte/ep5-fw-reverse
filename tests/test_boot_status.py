"""Host cases for the production boot status mapping.

The probe arguments are derived from two stock words; these cases pin the mapping
(which stock values count as a normal entry and which reset causes hold STOCK)
and the late-evidence recheck. The values are synthetic: no camera was read, and
the two stock addresses are replaced by injected readers.
"""
import os
import re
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
             "recheck_reset_holds", "recheck_never_relaxes", "recheck_passes")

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

    def veneer_body(self):
        source = (ROOT / "firmware/core/native_veneers.S").read_text()
        body = source.split("_ep5_file_entry:", 1)[1].split("_ep5_file_open:", 1)[0]
        # Drop block comments so the ordering below only sees emitted instructions.
        return re.sub(r"/\*.*?\*/", "", body, flags=re.S)

    def test_probe_is_the_first_effective_operation_and_bracketed(self):
        body = self.veneer_body()
        positions = {"save_all": body.find("save_all"),
                     "probe": body.find("call _ep5_core_boot_probe"),
                     "restore_all": body.find("restore_all"),
                     "file receive": body.find("call _ep5_native_file_receive"),
                     "loader tick": body.find("call _ep5_core_file_tick")}
        for name, index in positions.items():
            self.assertNotEqual(index, -1, f"the veneer lost {name}")
        self.assertLess(positions["save_all"], positions["probe"],
                        "the probe is not behind save_all")
        self.assertLess(positions["probe"], positions["restore_all"],
                        "the probe is not ahead of restore_all")
        self.assertLess(positions["restore_all"], positions["file receive"],
                        "the probe frame is not closed before the stock receive")
        self.assertLess(positions["probe"], positions["file receive"],
                        "the probe runs after the stock file receive")
        self.assertLess(positions["probe"], positions["loader tick"],
                        "the probe runs after the loader tick")

    def counts(self):
        """Every mention of the two entry points in production sources, per file."""
        found = {}
        for path in sorted(path for path in (ROOT / "firmware").rglob("*")
                           if path.is_file() and path.suffix in (".c", ".h", ".S")):
            # Comments are not call sites.
            text = re.sub(r"/\*.*?\*/", "", path.read_text(), flags=re.S)
            key = path.relative_to(ROOT).as_posix()
            found[key] = (text.count("ep5_core_boot_probe("),
                          text.count("ep5_core_boot_notice("),
                          len(re.findall(r"\bcall\s+_ep5_core_boot_probe\b", text)))
        return found

    def test_probe_has_exactly_one_production_caller(self):
        found = self.counts()
        self.assertTrue(found, "no production sources were scanned")
        self.assertEqual({name: calls for name, (_, _, calls) in found.items() if calls},
                         {"firmware/core/native_veneers.S": 1},
                         "the probe is called from more than one production site")
        self.assertEqual({name: mentions for name, (mentions, _, _) in found.items()
                          if mentions},
                         {"firmware/core/stage1.c": 1, "firmware/core/stage1.h": 1},
                         "the probe is defined or mentioned outside stage1")
        # One definition plus the single notice inside the probe body; nothing else
        # in firmware/ may give the notice itself.
        self.assertEqual({name: notices for name, (_, notices, _) in found.items()
                          if notices},
                         {"firmware/core/stage1.c": 2, "firmware/core/stage1.h": 1},
                         "ep5_core_boot_notice is referenced outside the probe")
        stage1 = (ROOT / "firmware/core/stage1.c").read_text()
        self.assertIn("void ep5_core_boot_probe(void)", stage1)
        probe_body = stage1.split("void ep5_core_boot_probe(void)", 1)[1].split("\n}", 1)[0]
        self.assertIn("if(noticed)return;", probe_body)
        self.assertIn("ep5_core_boot_notice(", probe_body)
        self.assertIn("ep5_boot_status_entry()", probe_body)
        self.assertIn("ep5_boot_status_reset()", probe_body)


if __name__ == "__main__":
    unittest.main()
