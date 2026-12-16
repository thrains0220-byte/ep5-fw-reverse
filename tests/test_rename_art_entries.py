import json
from pathlib import Path
import tempfile
import unittest

from tools import rename_art_entries as rename

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "data/ep5-decoded/01_0101_427c0020.decoded.bin"


@unittest.skipUnless(IMAGE.exists(), "decoded E-P5 language block not available")
class RenameArtEntriesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = IMAGE.read_bytes()
        cls.modified, cls.report = rename.rename(cls.original)
        cls.checks = rename.verify_modified(
            cls.original, cls.modified, rename.DEFAULT_RENAMES)

    def test_factory_row_has_2317_entries_and_expected_names(self):
        for row in (2, 3):
            parsed = rename.language_row(self.original, row)
            self.assertEqual(len(parsed["entries"]), 2317)
        hans = rename.language_row(self.original, 2)["entries"]
        hant = rename.language_row(self.original, 3)["entries"]
        self.assertEqual(hans[69]["text"], "\u9488\u5b54\u76f8\u673a\u6548\u679c")
        self.assertEqual(hans[602]["text"], "@A045@\u9488\u5b54\u76f8\u673a\u6548\u679c")
        self.assertEqual(hans[68]["text"], "\u67d4\u7126\u6548\u679c")
        self.assertEqual(hant[62]["text"], "\u6232\u5287\u6027\u7684\u8272\u8abf")

    def test_default_renames_preserve_structure_and_icons(self):
        for row in (2, 3):
            old = rename.language_row(self.original, row)
            new = rename.language_row(self.modified, row)
            self.assertEqual(len(new["entries"]), 2317)
            self.assertEqual((new["off"], new["table"], new["end"]),
                             (old["off"], old["table"], old["end"]))
            self.assertEqual(new["pointer_table_sha256"], old["pointer_table_sha256"])
            for ident in rename.DEFAULT_RENAMES:
                self.assertEqual(new["entries"][ident]["pointer_value"],
                                 old["entries"][ident]["pointer_value"])
                self.assertEqual(new["entries"][ident]["payload_offset"],
                                 old["entries"][ident]["payload_offset"])
                expected = old["entries"][ident]["prefix"] + rename.DEFAULT_RENAMES[ident]
                self.assertEqual(new["entries"][ident]["text"], expected)
            self.assertEqual(new["entries"][69]["text"], "LUT1")
            self.assertEqual(new["entries"][602]["text"], "@A045@LUT1")
            self.assertEqual(new["entries"][598]["text"], "@A041@LUT2")
            self.assertEqual(new["entries"][583]["text"], "@A040@LUT3")
        # Whole block: only target character spans differ.
        self.assertTrue(self.checks["outside_target_spans_identical"])
        self.assertTrue(self.checks["non_target_bytes_unchanged"])
        self.assertEqual(len(self.modified), len(self.original))

    def test_report_records_original_units_and_padding(self):
        rows = {(r["row"], r["id"]): r for r in self.report["renames"]}
        self.assertEqual(rows[(2, 69)]["original_units"], 6)
        self.assertEqual(rows[(2, 69)]["label_units"], 4)
        self.assertEqual(rows[(2, 69)]["padded_units"], 3)  # 2 pad NUL + terminator
        self.assertEqual(rows[(2, 602)]["icon_prefix"], "@A045@")
        self.assertEqual(rows[(2, 598)]["original_display_units"], 4)
        self.assertEqual(rows[(2, 598)]["label_units"], 4)
        self.assertEqual(rows[(3, 583)]["original_display_units"], 6)
        self.assertEqual(rows[(3, 583)]["label_units"], 4)

    def test_label_too_long_for_entry_space_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "exceeds entry 68"):
            rename.plan_language_edits(self.original, {68: "LUT-2"})
        with self.assertRaisesRegex(ValueError, "exceeds entry 602"):
            rename.plan_language_edits(self.original, {602: "LUT-100"})

    def test_pointer_tamper_and_trailing_byte_tamper_are_rejected(self):
        parsed = rename.language_row(self.original, 2)
        pointer = parsed["pointer_base"] + 4 * 69
        tampered = bytearray(self.modified)
        tampered[pointer] ^= 1
        with self.assertRaisesRegex(ValueError, "pointer"):
            rename.verify_modified(self.original, bytes(tampered))
        tampered = bytearray(self.modified)
        # A byte outside every target span must not change.
        tampered[0] ^= 1
        with self.assertRaisesRegex(ValueError, "outside target spans"):
            rename.verify_modified(self.original, bytes(tampered))

    def test_modified_input_hash_is_rejected(self):
        changed = bytearray(self.original)
        changed[0] ^= 1
        with self.assertRaisesRegex(ValueError, "factory E-P5 1.8"):
            rename.plan_language_edits(bytes(changed))

    def test_cli_writes_block_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "lang.bin"
            manifest = Path(tmp) / "rename.json"
            code = rename.main(["--in", str(IMAGE), "--out", str(out),
                                "--manifest", str(manifest)])
            self.assertEqual(code, 0)
            self.assertEqual(out.read_bytes(), self.modified)
            report = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(report["assertions"]["entry_count"], 2317)
            self.assertTrue(report["assertions"]["target_pointers_unchanged"])


if __name__ == "__main__":
    unittest.main()
