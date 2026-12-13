"""Exact stock identity and recovery-card independence, with negative controls.

Every image here is synthetic except the pinned-constants drift guard: the tests
prove the gate rejects a same-version different image, a wrong hash, a wrong load
address, a wrong profile word and an occupied candidate region.
"""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import stock_identity as si  # noqa: E402

BASE = si.MAIN_BASE
SIZE = 0x400
CAVE = (BASE + 0x100, BASE + 0x200)
SITES = ((BASE + 0x10, "aabbccdd", "site-one"), (BASE + 0x40, "11223344", "site-two"))


def build_image():
    """A synthetic 'stock' image with two pinned patch points and an erased cave."""
    image = bytearray((0x40 + (i * 7) % 0x30) for i in range(SIZE))
    for address, expected, _ in SITES:
        blob = bytes.fromhex(expected)
        offset = address - BASE
        image[offset:offset + len(blob)] = blob
    image[CAVE[0] - BASE:CAVE[1] - BASE] = b"\xff" * (CAVE[1] - CAVE[0])
    return bytes(image)


def synthetic_profile(image, **overrides):
    values = dict(model="E-P5", version="1.8", profile_word=si.PROFILE_WORD, base=BASE,
                  bytes=len(image), sha256=hashlib.sha256(image).hexdigest(), cave=CAVE)
    values.update(overrides)
    return si.Profile(**values)


class StockIdentityTests(unittest.TestCase):
    def setUp(self):
        self.image = build_image()
        self.profile = synthetic_profile(self.image)

    def check(self, data, reason, profile=None):
        with self.assertRaises(si.StockIdentityError) as caught:
            si.verify(data, profile or self.profile, SITES)
        self.assertEqual(caught.exception.reason, reason, caught.exception.detail)
        return caught.exception

    def test_exact_image_passes_with_every_site_checked(self):
        report = si.verify(self.image, self.profile, SITES)
        self.assertEqual(report["model"], "E-P5")
        self.assertEqual(report["version"], "1.8")
        self.assertEqual(len(report["sites"]), 2)
        self.assertTrue(report["cave"]["erased"])
        self.assertTrue(report["version_or_prefix_is_not_identity"])

    def test_same_version_different_image_is_rejected_by_hash(self):
        # One changed byte far from every patch point: the version string, the file
        # name and all patch points still match, only the whole-image hash differs.
        broken = bytearray(self.image)
        broken[0x200] ^= 0x01
        self.check(bytes(broken), "EP5_STOCK_HASH")

    def test_prefix_signature_is_not_an_identity(self):
        # Identical first 0x180 bytes (a prefix match) but a different tail.
        broken = bytearray(self.image)
        broken[-1] ^= 0x80
        self.check(bytes(broken), "EP5_STOCK_HASH")

    def test_wrong_patch_point_bytes_are_rejected(self):
        broken = bytearray(self.image)
        broken[0x10] ^= 0xff
        self.check(bytes(broken), "EP5_STOCK_SITE",
                   synthetic_profile(bytes(broken)))

    def test_site_outside_the_image_is_rejected(self):
        sites = SITES + ((BASE + SIZE - 1, "00112233", "past-the-end"),)
        with self.assertRaises(si.StockIdentityError) as caught:
            si.verify(self.image, self.profile, sites)
        self.assertEqual(caught.exception.reason, "EP5_STOCK_LOAD_ADDRESS")

    def test_wrong_load_base_or_profile_word_is_rejected(self):
        with self.assertRaises(si.StockIdentityError) as caught:
            si.verify(self.image, synthetic_profile(self.image, base=BASE + 0x1000), SITES)
        self.assertEqual(caught.exception.reason, "EP5_STOCK_LOAD_ADDRESS")
        with self.assertRaises(si.StockIdentityError) as caught:
            si.verify(self.image, synthetic_profile(self.image, profile_word=0x45108181), SITES)
        self.assertEqual(caught.exception.reason, "EP5_STOCK_PROFILE")

    def test_truncated_image_is_rejected_before_any_patch(self):
        self.check(self.image[:-4], "EP5_STOCK_SIZE")

    def test_occupied_candidate_region_is_rejected(self):
        broken = bytearray(self.image)
        broken[CAVE[0] - BASE] = 0x00
        self.check(bytes(broken), "EP5_STOCK_CAVE", synthetic_profile(bytes(broken)))

    def test_pinned_constants_match_the_documented_profile(self):
        # Drift guard: the deployed image is E-P5 1.8, decoded MAIN dfe255e4…
        self.assertEqual(si.PROFILE.sha256,
                         "dfe255e4d5a43329712c1fdfd6861ee1f3ef54a268b6096628bf045d8cc590df")
        self.assertEqual(si.PROFILE.bytes, 15728576)
        self.assertEqual(si.PROFILE.profile_word, 0x45108180)
        self.assertEqual(si.PROFILE.base, 0x7E101020)
        self.assertEqual(si.PROFILE.model, "E-P5")
        self.assertEqual(si.PROFILE.version, "1.8")
        for address, expected, label in si.PATCH_SITES:
            self.assertGreaterEqual(address, si.MAIN_BASE, label)
            self.assertLess(address + len(expected) // 2, si.MAIN_BASE + si.MAIN_BYTES, label)
            self.assertTrue(label)


class RecoveryCardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.recovery = self.root / "recovery"
        self.candidate = self.root / "candidate"
        (self.recovery / si.RECOVERY_DIR).mkdir(parents=True)
        (self.candidate / "EP5MODS").mkdir(parents=True)
        self.image = b"synthetic-official-image"
        (self.recovery / si.RECOVERY_NAME).write_bytes(self.image)
        (self.recovery / "先读.txt").write_text("official\n", encoding="utf-8")
        self.patch = mock.patch.object(si, "RECOVERY_SHA256",
                                       hashlib.sha256(self.image).hexdigest())
        self.patch.start()
        self.addCleanup(self.patch.stop)
        # The pinned size is checked too, so the synthetic card declares its own.
        self.size = mock.patch.object(si, "RECOVERY_BYTES", len(self.image))
        self.size.start()
        self.addCleanup(self.size.stop)

    def test_clean_recovery_card_is_accepted(self):
        report = si.recovery_card(self.recovery)
        self.assertEqual(report["addon_files_found"], [])
        self.assertEqual(report["image"], si.RECOVERY_NAME)
        self.assertFalse(report["physical_media_proven"])

    def test_contents_alone_never_report_ok(self):
        # L5: a valid recovery card without a candidate proves nothing about
        # independence, so it must not come back as ok=true.
        report = si.recovery_report(self.recovery)
        self.assertFalse(report["ok"])
        self.assertFalse(report["candidate_checked"])
        self.assertEqual(report["blocked"], "EP5_RECOVERY_INDEPENDENCE_NOT_CHECKED")
        self.assertEqual(report["sha256"], hashlib.sha256(self.image).hexdigest())
        self.assertEqual(report["addon_files_found"], [])

    def test_same_volume_candidate_is_not_reported_as_ok(self):
        report = si.recovery_report(self.recovery, self.candidate)
        self.assertFalse(report["ok"])
        self.assertTrue(report["candidate_checked"])
        self.assertFalse(report["separate_volume"])
        self.assertIn(report["blocked"], ("EP5_RECOVERY_SAME_VOLUME",
                                          "EP5_RECOVERY_INDEPENDENCE_NOT_CHECKED"))

    def test_report_path_returns_reasons_instead_of_raising(self):
        (self.recovery / "CORE.BIN").write_bytes(b"x")
        report = si.recovery_report(self.recovery, self.candidate)
        self.assertFalse(report["ok"])
        self.assertEqual(report["reason"], "EP5_RECOVERY_NOT_INDEPENDENT")
        (self.recovery / "CORE.BIN").unlink()
        report = si.recovery_report(self.root / "absent")
        self.assertFalse(report["ok"])
        self.assertEqual(report["reason"], "EP5_RECOVERY_MISSING")

    def test_every_addon_artefact_is_refused(self):
        for name in ("CORE.BIN", "LIST.TXT", "Stage1.research.bin", "LUT.E5P", "GRAIN.E5P",
                     "FILM0001.CFG", "L0000001.LUT", "manifest.json", "EP5MODS/LIST.TXT"):
            with self.subTest(name=name):
                path = self.recovery / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"x")
                with self.assertRaises(si.StockIdentityError) as caught:
                    si.recovery_card(self.recovery)
                self.assertEqual(caught.exception.reason, "EP5_RECOVERY_NOT_INDEPENDENT")
                self.assertIn(name, caught.exception.detail)
                path.unlink()
                if path.parent != self.recovery:
                    path.parent.rmdir()

    def test_stack1_named_file_inside_a_subdirectory_is_refused(self):
        nested = self.recovery / "EP5MODS"
        nested.mkdir()
        (nested / "Stage1.research.bin").write_bytes(b"x")
        with self.assertRaises(si.StockIdentityError) as caught:
            si.recovery_card(self.recovery)
        self.assertEqual(caught.exception.reason, "EP5_RECOVERY_NOT_INDEPENDENT")

    def test_same_path_or_nested_candidate_is_not_independent(self):
        with self.assertRaises(si.StockIdentityError) as caught:
            si.recovery_card(self.recovery, self.recovery)
        self.assertEqual(caught.exception.reason, "EP5_RECOVERY_NOT_INDEPENDENT")
        nested = self.recovery / "candidate"
        (nested / "EP5MODS").mkdir(parents=True)
        with self.assertRaises(si.StockIdentityError):
            si.recovery_card(self.recovery, nested)
        inside = self.candidate / "recovery"
        (inside / si.RECOVERY_DIR).mkdir(parents=True)
        (inside / si.RECOVERY_NAME).write_bytes(self.image)
        with self.assertRaises(si.StockIdentityError):
            si.recovery_card(inside, self.candidate)

    def test_same_volume_is_reported_not_assumed(self):
        report = si.recovery_card(self.recovery, self.candidate)
        self.assertEqual(report["independent_of_candidate"],
                         report["separate_volume"])
        self.assertIn("candidate", report)

    def test_modified_recovery_image_is_refused(self):
        # Same size, one changed byte: the container hash is the identity.
        broken = bytearray(self.image)
        broken[-1] ^= 0x01
        (self.recovery / si.RECOVERY_NAME).write_bytes(bytes(broken))
        with self.assertRaises(si.StockIdentityError) as caught:
            si.recovery_card(self.recovery)
        self.assertEqual(caught.exception.reason, "EP5_RECOVERY_HASH")

    def test_truncated_recovery_image_is_refused(self):
        (self.recovery / si.RECOVERY_NAME).write_bytes(self.image[:-1])
        with self.assertRaises(si.StockIdentityError) as caught:
            si.recovery_card(self.recovery)
        self.assertEqual(caught.exception.reason, "EP5_RECOVERY_SIZE")

    def test_rebuild_inside_dcolymp_is_accepted_and_sidecars_allowed(self):
        # The project rebuild lives at DCOLYMP/E1089999.BIN; checksum sidecars and
        # the readme are not add-on artefacts.
        root = self.root / "rebuild"
        (root / si.RECOVERY_DIR).mkdir(parents=True)
        (root / si.RECOVERY_CONTAINER).write_bytes(self.image)
        (root / "SHA256SUMS").write_text("x\n", encoding="utf-8")
        (root / "READ-ME.txt").write_text("x\n", encoding="utf-8")
        report = si.recovery_card(root)
        self.assertEqual(report["image"], si.RECOVERY_CONTAINER)
        self.assertEqual(report["addon_files_found"], [])

    def test_missing_image_or_directory_is_refused(self):
        (self.recovery / si.RECOVERY_NAME).unlink()
        with self.assertRaises(si.StockIdentityError) as caught:
            si.recovery_card(self.recovery)
        self.assertEqual(caught.exception.reason, "EP5_RECOVERY_MISSING")
        with self.assertRaises(si.StockIdentityError):
            si.recovery_card(self.root / "absent")


if __name__ == "__main__":
    unittest.main()
