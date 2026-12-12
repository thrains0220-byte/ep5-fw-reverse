import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from ep5studio.filmlooks import build_cube, cube_text
from tools.build_native_cube_kit import build_kit
from tools.build_trial_kit import CARD_FILE, STOCK_SHA256, STOCK_ZIP

ROOT = Path(__file__).resolve().parents[1]
STOCK = ROOT / "data/ep5-stock/OLY_E_108_1800_0000_0000.BIN"


class NativeCubeKitTests(unittest.TestCase):
    def test_report_only_and_failed_inputs(self):
        source = cube_text(*build_cube("Identity", side=2))
        self.assertEqual(build_kit(source, "id.cube", None, None)["fit"]["mean_rgb8_error"], 0)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dest = root / "kit"
            stock = root / "stock.bin"
            stock.write_bytes(b"other model")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                build_kit(source, "id.cube", stock, dest)
            self.assertFalse(dest.exists())
            dest.mkdir()
            with self.assertRaises(FileExistsError):
                build_kit(source, "id.cube", stock, dest)

    @unittest.skipUnless(STOCK.is_file(), "requires stock 1.8 and container helper")
    def test_packaged_personal_cube_and_original_recovery(self):
        from external.oly_fw_analysis.tools import oly_container
        from tools.build_native_film import build_film
        from tools.inspect_ep5 import CPU_BASE

        source = cube_text(*build_cube("Portra160"))
        stock = STOCK.read_bytes()
        reference = oly_container.parse(build_film(stock))
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "kit"
            build_kit(source, "portrait.cube", STOCK, out)
            report = json.loads((out / "fit.json").read_bytes())
            self.assertEqual((out / "source.cube").read_bytes(), source)
            self.assertEqual(hashlib.sha256(source).hexdigest(), report["source_sha256"])
            with ZipFile(out / STOCK_ZIP) as archive:
                self.assertEqual(archive.read(CARD_FILE), stock)
                self.assertIn(STOCK_SHA256.encode(), archive.read("SHA256SUMS"))
            with ZipFile(out / report["archive"]) as archive:
                firmware = archive.read(CARD_FILE)
                self.assertEqual(hashlib.sha256(firmware).hexdigest(), report["firmware_sha256"])
                self.assertIn(report["firmware_sha256"].encode(), archive.read("SHA256SUMS"))
                self.assertIn("针孔/自选I", archive.read("READ-ME.txt").decode())
            actual = oly_container.parse(firmware)
            offset = 0x7e438bb0 - CPU_BASE
            main = actual[0].payload
            expected = bytearray(reference[0].payload)
            expected[offset:offset+98] = bytes.fromhex(report["cb_table_hex"] + report["cr_table_hex"])
            self.assertEqual(main, expected)
            self.assertNotEqual(main[offset:offset+98], reference[0].payload[offset:offset+98])
            lang = reference[1].payload
            for old, new in (("针孔/柔彩I", "针孔/自选I"), ("針孔/柔彩I", "針孔/自選I")):
                old_bytes = old.encode("utf-16le")
                self.assertEqual(lang.count(old_bytes), 2)
                lang = lang.replace(old_bytes, new.encode("utf-16le"))
            self.assertEqual(actual[1].payload, lang)
            self.assertEqual(actual[2:], reference[2:])
