"""Host state-machine cases for the real boot policy.

Covers the explicit STOCK/UPDATE_CHECK/VALIDATE/LOAD_ADDON/HEALTH_CHECK/RUN
machine, the update-entry and watchdog holds, the consecutive-abort breaker and
the one-shot test payload. These are model cases: no camera, no SD write.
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
class BootPolicyHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        path = str(Path(temp.name) / "boot-policy-host")
        cls.prefix = ["wsl.exe", "--cd", str(ROOT), "-e"] if WINDOWS else []
        if WINDOWS:
            path = subprocess.run([*cls.prefix, "wslpath", "-a", path], capture_output=True,
                                  check=True, timeout=30).stdout.decode().strip()
        cls.exe = path
        result = subprocess.run([*cls.prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Werror",
                                 "-ffreestanding", "-fno-builtin", "-fno-pie", "-no-pie",
                                 "-Ifirmware", "-Ifirmware/core",
                                 "tests/fixtures/boot_policy_host.c",
                                 "firmware/core/boot_policy.c", "-o", cls.exe],
                                cwd=ROOT, capture_output=True, timeout=90)
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))

    def check_case(self, name):
        result = subprocess.run([*self.prefix, self.exe, name], cwd=ROOT,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
        self.assertEqual(result.stdout.strip(), name.encode("ascii"))

    def test_cold_boot_walks_every_step_to_run(self):
        self.check_case("cold_run")

    def test_no_step_may_be_skipped_or_reversed(self):
        self.check_case("illegal_skip")
        self.check_case("no_backwards")

    def test_sd_and_usb_update_entries_never_arm_addons(self):
        self.check_case("sd_update")
        self.check_case("usb_update")

    def test_watchdog_and_unknown_reset_hold_stock(self):
        self.check_case("watchdog")
        self.check_case("unknown_reset")

    def test_consecutive_abort_breaker_opens_and_stays_open(self):
        self.check_case("abort_limit")

    def test_completed_run_clears_the_abort_streak(self):
        self.check_case("healthy_resets")

    def test_one_shot_test_payload_is_consumed_once_per_mount(self):
        self.check_case("test_once")

    def test_test_module_name_fits_the_frozen_83_grammar(self):
        self.check_case("test_module_name")

    def test_every_startup_failure_keeps_its_own_reason(self):
        self.check_case("failure_reason_map")
