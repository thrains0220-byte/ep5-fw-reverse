from pathlib import Path
import sys
import unittest

from tools.verify_art_finish import verify

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"


@unittest.skipUnless(sys.platform.startswith("linux") and MAIN.exists(), "requires stock image and POSIX toolchain")
class ArtFinishTests(unittest.TestCase):
    def test_production_finalizer_is_installed_by_original_list_builder(self):
        report = verify(MAIN)
        cases = {case["name"]: case for case in report["cases"]}
        self.assertEqual(len(cases), 9)
        self.assertEqual(cases["reuse"]["replies"], 2)
        self.assertEqual(cases["reuse"]["codec_calls"], 2)
        self.assertEqual(cases["failed"]["reply_status"], 0x9a08)
        self.assertEqual(cases["empty"]["reply_status"], 0x9a06)
        self.assertEqual(cases["mismatch"]["reply_status"], 0x9a06)
        self.assertEqual(cases["mismatch"]["codec_calls"], 0)
        self.assertTrue(all(case["manual_terminal_insertions"] == 0 for case in cases.values()))
        self.assertEqual(report["module"]["list_patch"]["cpu_address"], "0x7e40b4e1")
        self.assertFalse(report["installable"])
        self.assertFalse(report["physical_camera_test"])
