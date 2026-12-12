import hashlib
from pathlib import Path
import struct
import unittest

from tools.audit_picture_color import FINGERPRINTS, art_family, fingerprint_hits, packed_t3_axes, portrait_rows


class ToneEvidenceTests(unittest.TestCase):
    def test_pop_art_and_gentle_sepia_are_distinct_families(self):
        decoded = Path(__file__).resolve().parents[1] / "data" / "ep5-decoded"
        main = decoded / "00_0100_402c0020.decoded.bin"
        lang = decoded / "01_0101_427c0020.decoded.bin"
        if not main.is_file() or not lang.is_file():
            self.skipTest("requires local E-P5 1.8 decoded main and language images")
        result = art_family(main.read_bytes(), lang.read_bytes())
        families = {family["base_mode"]: family for family in result["families"]}
        self.assertEqual(families[70]["en"], "Pop Art")
        self.assertEqual(families[70]["zh-Hans"], "浓郁色调效果")
        self.assertEqual(families[91]["en"], "Gentle Sepia")
        self.assertEqual(result["rec_setting_100_by_variation"], {"1": 70, "2": 102})
        self.assertEqual(result["movie_variation_2_by_base_mode"], {"70": 102, "79": 103})

    def test_scan_t3_checks_knots_and_piecewise_continuity(self):
        channel = b"".join(struct.pack("<II", 128 * k | 100 << 12, 100 * k) for k in range(8))
        self.assertEqual(packed_t3_axes(b"x" + 3 * channel), [1, 65, 129])
        damaged = bytearray(channel)
        damaged[12] += 1
        self.assertEqual(packed_t3_axes(damaged), [])
        self.assertEqual(packed_t3_axes(channel[:-1]), [])

    def test_search_all_alignments_and_keep_shared_matches(self):
        table = bytes(range(256)) * 2
        digest = hashlib.sha256(table).hexdigest()
        data = [b"X" + table, table + b"xyz" + table, b"short"]
        self.assertEqual(fingerprint_hits(data, {"table": digest})["table"], [
            {"block": 0, "offset": "0x1"}, {"block": 1, "offset": "0x0"},
            {"block": 1, "offset": "0x203"},
        ])

    def test_stock_portrait_rows_have_different_selector_coverage(self):
        path = (Path(__file__).resolve().parents[1] / "data" / "ep5-decoded"
                / "00_0100_402c0020.decoded.bin")
        if not path.is_file():
            self.skipTest("requires local E-P5 1.8 decoded main image")
        rows = portrait_rows([path.read_bytes()])
        self.assertEqual([r["effective_contrast"] for r in rows], [-2, -1, 0, 1, 2])
        self.assertEqual(rows[2]["sha256"], FINGERPRINTS["T2 Portrait"])
        self.assertEqual(rows[2]["direct_special_selectors"], [9, 13, 55, 129, 133])
        for row in (rows[1], rows[3]):
            self.assertEqual(row["direct_special_selectors"], [])
            self.assertEqual(len(row["literal_offsets_by_block"]["0"]), 1)


if __name__ == "__main__":
    unittest.main()
