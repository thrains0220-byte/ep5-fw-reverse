from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from ep5studio.filmlooks import build_cube, cube_text
from tools.build_picture_tone_kit import (
    ARCHIVE, CARD_FILE, COLOR_ARCHIVE, COLOR_OFFSET, SLOTS, STOCK_ZIP, build_kit,
)

ROOT = Path(__file__).resolve().parents[1]
STOCK = ROOT / "data/ep5-stock/OLY_E_108_1800_0000_0000.BIN"


class PictureToneKitTests(unittest.TestCase):
    def test_foreign_input_creates_no_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "other.bin", Path(tmp) / "kit"
            src.write_bytes(b"unsupported")
            with self.assertRaisesRegex(ValueError, "stock SHA-256"):
                build_kit(src, out)
            self.assertFalse(out.exists())

    @unittest.skipUnless(STOCK.is_file(), "requires official E-P5 1.8 and container helper")
    def test_zip_differences_and_optional_identity_slot(self):
        from external.oly_fw_analysis.tools import oly_container
        stock = STOCK.read_bytes()
        baseline = oly_container.parse(stock)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            identity = folder / "identity.cube"
            identity.write_bytes(cube_text(*build_cube("Identity", side=2)))
            out = folder / "kit"
            with self.assertRaisesRegex(ValueError, "stock already supplies"):
                build_kit(STOCK, out, identity, identity)
            self.assertFalse(out.exists())
            report = build_kit(STOCK, out, minus=identity)
            self.assertEqual(report, json.loads((out / "verification.json").read_bytes()))
            self.assertEqual(report["changed_tables"], 1)
            self.assertEqual((out / "minus-one.cube").read_bytes(), identity.read_bytes())
            with ZipFile(out / STOCK_ZIP) as z:
                self.assertEqual(z.read(CARD_FILE), stock)
            with ZipFile(out / ARCHIVE) as z:
                self.assertIsNone(z.testzip())
                fw = z.read(CARD_FILE)
            self.assertEqual(sha256(fw).hexdigest(), report["firmware_sha256"])
            blocks = oly_container.parse(fw)
            self.assertEqual(blocks[1:], baseline[1:])
            _, offset, _ = SLOTS[1]
            main = blocks[0].payload
            self.assertEqual(main[:offset], baseline[0].payload[:offset])
            self.assertEqual(main[offset+512:], baseline[0].payload[offset+512:])
            self.assertNotEqual(main[offset:offset+512], baseline[0].payload[offset:offset+512])
            with self.assertRaises(FileExistsError):
                build_kit(STOCK, out)

    @unittest.skipUnless(STOCK.is_file(), "requires official E-P5 1.8 and container helper")
    def test_combined_kit_has_three_declared_tables_and_original_recovery(self):
        from external.oly_fw_analysis.tools import oly_container
        from ep5studio.cube import parse_cube
        from ep5studio.picture_matrix import fit_picture_matrix
        from ep5studio.picture_tone import fit_picture_tone
        stock = STOCK.read_bytes()
        original = oly_container.parse(stock)
        main = original[0].payload
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "kit"
            report = build_kit(STOCK, out, color=True)
            self.assertEqual(report["archive"], COLOR_ARCHIVE)
            self.assertEqual(report["changed_tables"], 3)
            with ZipFile(out / COLOR_ARCHIVE) as archive:
                image = archive.read(CARD_FILE)
                self.assertIn("录像路径也会选用", archive.read("READ-ME.txt").decode())
                self.assertIn(report["firmware_sha256"].encode(), archive.read("SHA256SUMS"))
            decoded = oly_container.parse(image)
            expected = bytearray(main)
            for slot, offset, _ in SLOTS:
                cube = parse_cube((out / (slot + ".cube")).read_bytes())
                table, _ = fit_picture_tone(cube, main[offset:offset+512])
                expected[offset:offset+512] = table
            cube = parse_cube((out / "color.cube").read_bytes())
            matrix, _ = fit_picture_matrix(cube, main[COLOR_OFFSET:COLOR_OFFSET+18], fraction_bits=8)
            expected[COLOR_OFFSET:COLOR_OFFSET+18] = matrix
            self.assertEqual(decoded[0].payload, expected)
            self.assertEqual(decoded[1:], original[1:])
            self.assertEqual(sha256(image).hexdigest(), report["firmware_sha256"])
            with ZipFile(out / STOCK_ZIP) as archive:
                self.assertEqual(archive.read(CARD_FILE), stock)

    @unittest.skipUnless(STOCK.is_file(), "requires official E-P5 1.8 and container helper")
    def test_personal_color_only_keeps_both_factory_tone_tables(self):
        from external.oly_fw_analysis.tools import oly_container
        from ep5studio.picture_matrix import red_blue_mix_cube
        stock = STOCK.read_bytes()
        original = oly_container.parse(stock)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            identity = folder / "identity.cube"
            identity.write_bytes(cube_text(*build_cube("Identity", side=2)))
            color = folder / "color.cube"
            color.write_bytes(cube_text(red_blue_mix_cube(), "Personal display RGB mix"))
            out = folder / "kit"
            report = build_kit(STOCK, out, minus=identity, plus=identity, color_path=color)
            self.assertEqual(report["changed_tables"], 1)
            self.assertEqual((out / "color.cube").read_bytes(), color.read_bytes())
            with ZipFile(out / COLOR_ARCHIVE) as archive:
                blocks = oly_container.parse(archive.read(CARD_FILE))
            main = blocks[0].payload
            self.assertEqual(main[:COLOR_OFFSET], original[0].payload[:COLOR_OFFSET])
            self.assertEqual(main[COLOR_OFFSET+18:], original[0].payload[COLOR_OFFSET+18:])
            self.assertNotEqual(main[COLOR_OFFSET:COLOR_OFFSET+18],
                                original[0].payload[COLOR_OFFSET:COLOR_OFFSET+18])
            self.assertEqual(blocks[1:], original[1:])
