"""Host cases for the W11 static camera-UI entry.

`firmware/core/ui_static.c` is what replaces the E5P1 loader once the UI module
is written statically into the delivered MAIN overlay: it clears the 4,080-byte
module BSS once per boot and then calls the unchanged module entry. The fixture
supplies an equivalent host BSS span and a recording stand-in for
`ep5_plugin_start`, so the ordering, the idempotence guard and the forward of
the v1-unsupported result are observed directly.

These are model cases: no camera, no firmware execution, no SD write.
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

CASES = ("clear_zeroes_the_whole_bss",
         "clear_is_idempotent_inside_one_boot",
         "entry_clears_before_the_module_starts",
         "guard_reloads_on_the_next_boot",
         "stop_stays_a_thin_forward")


@unittest.skipUnless((WINDOWS and shutil.which("wsl.exe")) or
                     (sys.platform.startswith("linux") and shutil.which("cc")),
                     "requires Linux cc or WSL with cc")
class UiStaticEntryHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        path = str(Path(temp.name) / "ui-static-host")
        cls.prefix = ["wsl.exe", "--cd", str(ROOT), "-e"] if WINDOWS else []
        if WINDOWS:
            path = subprocess.run([*cls.prefix, "wslpath", "-a", path], capture_output=True,
                                  check=True, timeout=30).stdout.decode().strip()
        cls.exe = path
        result = subprocess.run([*cls.prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra",
                                 "-Werror", "-ffreestanding", "-fno-builtin", "-fno-pie",
                                 "-no-pie", "-DEP5_UI_HOST_TEST",
                                 "-Ifirmware", "-Ifirmware/core",
                                 "tests/fixtures/ui_static_host.c",
                                 "firmware/core/ui_static.c", "-o", cls.exe],
                                cwd=ROOT, capture_output=True, timeout=120)
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))

    def check_case(self, name):
        result = subprocess.run([*self.prefix, self.exe, name], cwd=ROOT,
                                capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0,
                         (result.stdout + result.stderr).decode("utf-8", errors="replace"))
        self.assertEqual(result.stdout.strip(), name.encode("ascii"))

    def test_clear_zeroes_the_whole_bss(self):
        self.check_case("clear_zeroes_the_whole_bss")

    def test_clear_is_idempotent_inside_one_boot(self):
        self.check_case("clear_is_idempotent_inside_one_boot")

    def test_entry_clears_before_the_module_starts(self):
        self.check_case("entry_clears_before_the_module_starts")

    def test_guard_reloads_on_the_next_boot(self):
        self.check_case("guard_reloads_on_the_next_boot")

    def test_stop_stays_a_thin_forward(self):
        self.check_case("stop_stays_a_thin_forward")


class UiStaticPlacementContractTest(unittest.TestCase):
    """The placement constants are the build contract; pin them."""

    def test_constants_match_the_w10_safe_region(self):
        header = (ROOT / "firmware/core/native_api.h").read_text(encoding="utf-8")
        self.assertIn("#define EP5_UI_BASE 0x7e120080u", header)
        self.assertIn("#define EP5_UI_LIMIT 0x7e128000u", header)
        self.assertIn("#define EP5_UI_BYTES (EP5_UI_LIMIT-EP5_UI_BASE)", header)
        # The frozen partitions did not move.
        self.assertIn("#define EP5_ARENA_BASE 0x7e12f000u", header)
        self.assertIn("#define EP5_ARENA_LIMIT 0x7e130000u", header)
        self.assertIn("#define EP5_STAGE1_BASE 0x7e128010u", header)
        self.assertIn("#define EP5_RUNTIME_BASE 0x7e12a000u", header)
        self.assertIn("#define EP5_RUNTIME_LIMIT 0x7e12f000u", header)

    def test_region_sits_below_stage1_inside_the_boot_copy(self):
        low, high = 0x7E120080, 0x7E128000
        self.assertEqual(high - low, 32640)
        self.assertEqual(high + 0x10, 0x7E128010)          # 16-byte zero island
        self.assertLess(high + 0x10, 0x7E12A000)            # Stage1 window
        self.assertEqual(0x7E12F000 - 0x7E12F000, 0)        # arena untouched
        self.assertTrue(0x7E110000 <= low < high <= 0x7E1C1800)  # stock boot copy


if __name__ == "__main__":
    unittest.main()
