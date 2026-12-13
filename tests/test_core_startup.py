"""Exercise the FILEFGND startup transaction with the real registry and module manager."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless((os.name == "nt" and shutil.which("wsl.exe")) or
                     (sys.platform.startswith("linux") and shutil.which("cc")), "needs Linux cc or WSL")
class CoreStartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        exe = str(Path(tmp.name) / "core-startup")
        cls.prefix = []
        if os.name == "nt":
            cls.prefix = ["wsl.exe", "--cd", str(ROOT), "-e"]
            probe = subprocess.run([*cls.prefix, "wslpath", "-a", exe], capture_output=True,
                                   check=True, timeout=30)
            exe = probe.stdout.decode("utf-8").strip()
        cls.exe = exe
        compiled = subprocess.run([*cls.prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Werror",
                                   "-ffreestanding", "-fno-builtin", "-fno-pie", "-no-pie",
                                   "-fno-toplevel-reorder", "-Ifirmware/core",
                                   "tests/fixtures/core_startup_host.c", "firmware/core/startup.c",
                                   "firmware/core/boot_policy.c",
                                   "firmware/core/module_manager.c", "firmware/core/photo_core.c",
                                   "firmware/core/camera_ui_service.c",
                                   "firmware/core/runtime.c", "firmware/film.c", "firmware/lut.c",
                                   "-o", exe], cwd=ROOT, capture_output=True, timeout=90)
        if compiled.returncode:
            raise RuntimeError(compiled.stderr.decode("utf-8", errors="replace"))

    def run_cases(self, *cases):
        for name in cases:
            with self.subTest(case=name):
                result = subprocess.run([*self.prefix, self.exe, name], cwd=ROOT,
                                        capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
                self.assertEqual(result.stdout.strip(), name.encode("ascii"))

    def test_list_order_single_publication_and_both_table_sizes(self):
        self.run_cases("order", "lut33")

    def test_missing_list_bypasses_and_retry_loads(self):
        self.run_cases("missing")

    def test_bad_file_or_close_failure_never_executes(self):
        self.run_cases("short", "bad_crc", "close", "sync", "bad_module", "short_module", "read_error")

    def test_partial_failure_rollback_and_retry(self):
        self.run_cases("rollback")

    def test_card_change_waits_for_frame_and_stop(self):
        self.run_cases("swap_busy")

    def test_removal_during_chunked_read_closes_once(self):
        self.run_cases("mid_read")

    def test_duplicate_or_invalid_manifest_basename(self):
        self.run_cases("manifest")

    def test_typed_config_scratch_and_asset_mutual_exclusion(self):
        self.run_cases("film", "mono_film", "lut_film")

    def test_bad_config_scratch_allocation_and_overlap_fail_closed(self):
        self.run_cases("cfg_bad", "cfg_version", "cfg_scratch", "cfg_overlap")

    def test_film_stop_failure_retains_scratch_until_retry(self):
        self.run_cases("film_stop")

    def test_health_check_failure_never_publishes(self):
        self.run_cases("health_empty", "health_orphan")

    def test_one_shot_test_payload_runs_once_then_falls_back(self):
        self.run_cases("one_shot_test", "one_shot_bad", "test_requires_policy")
