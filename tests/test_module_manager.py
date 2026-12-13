"""Host fault cases for the real module manager, registry and callback lifecycle.

The C fixture supplies an isolated loader stub and already-linked host entry
points. Actual package loading and MN103 execution use test_plugin_core.py.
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
class ModuleManagerHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        path = str(Path(temp.name) / "module-manager-host")
        cls.prefix = ["wsl.exe", "--cd", str(ROOT), "-e"] if WINDOWS else []
        if WINDOWS:
            result = subprocess.run([*cls.prefix, "wslpath", "-a", path],
                                    capture_output=True, check=True, timeout=30)
            path = result.stdout.decode("utf-8").strip()
        cls.exe = path
        # A non-PIE Linux executable provides host function addresses that fit
        # the manager's 32-bit target ABI. No hardware page permissions change.
        result = subprocess.run([*cls.prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Werror",
                                 "-ffreestanding", "-fno-builtin", "-fno-pie", "-no-pie",
                                 "-Ifirmware/core", "tests/fixtures/module_manager_host.c",
                                 "firmware/core/module_manager.c", "firmware/core/photo_core.c",
                                 "firmware/core/camera_ui_service.c",
                                 "firmware/core/runtime.c", "firmware/film.c", "firmware/lut.c",
                                 "-o", cls.exe], cwd=ROOT, capture_output=True, timeout=90)
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))

    def check_case(self, name):
        result = subprocess.run([*self.prefix, self.exe, name], cwd=ROOT, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
        self.assertEqual(result.stdout.strip(), name.encode("ascii"))

    def test_sync_failure_never_calls_plugin_start(self):
        self.check_case("sync_failure")

    def test_failed_start_rolls_back_only_new_owner(self):
        self.check_case("partial_start")

    def test_failed_stop_keeps_image_for_retry(self):
        self.check_case("stop_failure")

    def test_cleanup_retry_does_not_call_plugin_stop_again(self):
        self.check_case("stop_with_callbacks")

    def test_waiting_and_draining_refuse_stop(self):
        self.check_case("busy_capture")

    def test_owner_exhaustion_rejects_next_load(self):
        self.check_case("exhausted_owner")

    def test_overlapping_arena_rejected_before_load(self):
        self.check_case("overlapping_arena")
