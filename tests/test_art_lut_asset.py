import hashlib
from pathlib import Path
import unittest
from zipfile import ZipFile

from ep5studio.wire import TABLE_BYTES_BY_SIDE, unpack_lut
from tools.art_lut_asset import DEFAULT_LOOKS, SLOT_TABLES, build_asset

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(DEFAULT_LOOKS.is_file(), "existing looks ZIP not available")
class ArtLutAssetTests(unittest.TestCase):
    def test_three_existing_tables_are_packed_verbatim_into_one_33_asset(self):
        asset, report = build_asset()
        self.assertEqual(len(asset), 24 + TABLE_BYTES_BY_SIDE[33])
        self.assertEqual(asset[:8], b"EP5LUT01")
        number, payload = unpack_lut(asset)
        self.assertEqual(number, 1)
        self.assertEqual(len(payload), TABLE_BYTES_BY_SIDE[33])
        self.assertEqual(payload[:4], b"E5M1")
        self.assertEqual(report["magic_words"], ["0x3545", "0x314d"])
        self.assertEqual(report["container_side"], 33)
        self.assertEqual([t["slot"] for t in report["tables"]], [1, 2, 3])
        with ZipFile(DEFAULT_LOOKS) as archive:
            for slot, entry in zip((1, 2, 3), report["tables"]):
                member, expected_number, label = SLOT_TABLES[slot]
                _, source_table = unpack_lut(archive.read(member))
                self.assertEqual(entry["number"], expected_number)
                self.assertEqual(entry["label"], label)
                self.assertEqual(entry["sha256"],
                                 hashlib.sha256(source_table).hexdigest())
                start = 4 + (slot - 1) * len(source_table)
                self.assertEqual(payload[start:start + len(source_table)], source_table)
        self.assertEqual(report["asset_sha256"], hashlib.sha256(asset).hexdigest())


if __name__ == "__main__":
    unittest.main()
