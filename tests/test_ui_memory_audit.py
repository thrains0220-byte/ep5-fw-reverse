"""Unit tests for the read-only W10 UI memory audit helpers."""
import json
from pathlib import Path
import struct
import unittest

from tools.audit_ui_memory import (
    CANDIDATE, ISLAND, PARTITIONS, RESERVED_UI_BYTES, aligned_references,
    classify_literal, ff_runs, kind_counts, reference_hits, region_contract,
)


class UiMemoryAuditTest(unittest.TestCase):
    def test_ff_runs_are_bounded_and_sorted(self):
        base = 0x1000
        data = bytes([0xFF, 0xFF, 0x00, 0xFF, 0xFF, 0xFF, 0x00])
        self.assertEqual(ff_runs(data, base, base, base + len(data)),
                         [(0x1000, 0x1002), (0x1003, 0x1006)])
        self.assertEqual(ff_runs(data, base, base + 1, base + 6, 2), [(0x1003, 0x1006)])

    def test_aligned_references_ignore_unaligned_words(self):
        base = 0x2000
        target = 0x2100
        data = bytearray(b"\x00" * 16)
        struct.pack_into("<I", data, 4, target)
        struct.pack_into("<I", data, 9, target + 4)
        self.assertEqual(aligned_references(data, base, target, target + 8),
                         [(base + 4, target)])

    def test_literal_classification_separates_words_immediates_and_noise(self):
        base = 0x3000
        data = bytearray(b"\x00" * 40)
        # 4-aligned data word
        struct.pack_into("<I", data, 0, CANDIDATE[0])
        self.assertEqual(classify_literal(data, base, base)["kind"], "aligned_word")
        # mov imm32 (the fc prefix sits two bytes before the operand)
        data[8:14] = bytes.fromhex("fccd") + struct.pack("<I", CANDIDATE[0])
        self.assertEqual(classify_literal(data, base, base + 10)["kind"], "imm32")
        # a byte-interleaved table: neither an aligned word nor an imm32
        data[17:21] = bytes.fromhex("2b028000")
        struct.pack_into("<I", data, 19, CANDIDATE[0])
        self.assertEqual(classify_literal(data, base, base + 19)["kind"], "encoding")
        hits = reference_hits(data, base, CANDIDATE[0], CANDIDATE[0] + 1)
        self.assertEqual(kind_counts(hits), {"aligned_word": 1, "imm32": 1, "encoding": 1})

    def test_candidate_fits_without_touching_frozen_arena(self):
        low, high = CANDIDATE
        self.assertEqual(high - low, 32640)
        self.assertGreaterEqual(high - low, RESERVED_UI_BYTES)
        rows = {row["name"]: row for row in region_contract()}
        self.assertLess(high, rows["stage1"]["base"])
        self.assertEqual(rows["plugin_arena"]["base"], 0x7E12F000)
        self.assertEqual(rows["plugin_arena"]["bytes"], 4096)
        self.assertEqual(rows["plugin_arena"]["headroom"], 0)
        self.assertEqual(rows["core"]["headroom"], 72)
        self.assertEqual(rows["stage1"]["headroom"], 3532)
        self.assertEqual(rows["ui_candidate"]["headroom"], 32640)
        # The proposed region ends on the 16-byte zero island that separates it
        # from the Stage1 window; it never overlaps a frozen partition.
        self.assertEqual(high, ISLAND[0])
        self.assertEqual(ISLAND[1], rows["stage1"]["base"])
        self.assertEqual([row[0] for row in PARTITIONS], ["stage1", "core", "plugin_arena"])

    def test_manifest_fixture_is_the_w9_measurement(self):
        path = Path(__file__).parent / "fixtures/ui_memory_manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["package_bytes"], 26584)
        self.assertEqual(manifest["initialized_bytes"], 25964)
        self.assertEqual(manifest["bss_bytes"], 4080)
        self.assertEqual(manifest["initialized_bytes"] + manifest["bss_bytes"], 30044)
        self.assertEqual(manifest["sha256"],
                         "6b37abbd4b0d091ceb0d4f1b494625c13b8ab50839a9a8b6903becced2b35c17")
        self.assertFalse(manifest["physical_camera_test"])
        self.assertFalse(manifest["installable"])
        self.assertFalse(manifest["camera_ready"])


if __name__ == "__main__":
    unittest.main()
