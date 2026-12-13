"""Evidence archive contract: the ZIP must carry the sources it claims to prove."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
from zipfile import ZipFile
import zlib

from ep5studio.native_card import publish_lut_card
from tools import package_native_core

ROOT = Path(__file__).resolve().parents[1]
PROFILE = 0x45108180


def executable(plugin=False, payload_bytes=16):
    """Minimal valid E5P1/CORE container used only to exercise the archive."""
    payload = bytes(i & 0xff for i in range(payload_bytes))
    h = ([0x31503545, 64, 1, PROFILE, 89, payload_bytes, 4, payload_bytes, 0, 4, 0,
          zlib.crc32(payload), 0, 0, 0, 0] if plugin else
         [0x31433545, 64, 1, PROFILE, 0x7e12a000, payload_bytes, payload_bytes + 4, 0,
          zlib.crc32(payload), 0, 0, 0, 0, 0, 0, 0])
    raw = struct.pack("<16I", *h)
    h[-1] = zlib.crc32(raw[:60])
    return struct.pack("<16I", *h) + payload


def digest_of(name):
    return hashlib.sha256((ROOT / name).read_bytes()).hexdigest()


class EvidenceArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.card = self.root / "card"
        publish_lut_card(self.card, core=executable(), mono=executable(plugin=True), mode="mono")
        self.tier = self.root / "tier-demo.json"
        self.tier.write_text(json.dumps(dict(
            schema=1, ok=True, installable=False, camera_ready=False, physical_camera_test=False,
            records=[dict(tier="0", sources={
                "ep5studio/preview.py": digest_of("ep5studio/preview.py"),
                "tests/test_studio_preview.py": digest_of("tests/test_studio_preview.py")})],
            blocked=[]), indent=2), encoding="utf-8")

    def test_archive_collects_referenced_sources_and_flags_utf8_names(self):
        out = self.root / "evidence.zip"
        report = package_native_core.package_w4([self.card], out, [self.tier])
        self.assertFalse(report["installable"])
        with ZipFile(out) as bundle:
            names = set(bundle.namelist())
            self.assertIn("source/ep5studio/preview.py", names)
            self.assertIn("source/tests/test_studio_preview.py", names)
            self.assertEqual(bundle.read("source/ep5studio/preview.py"),
                             (ROOT / "ep5studio/preview.py").read_bytes())
            self.assertIn("verification/tier-demo.json", names)
            self.assertIn("cards/card/inspection.json", names)
            non_ascii = [info for info in bundle.infolist() if not info.filename.isascii()]
            self.assertTrue(non_ascii)
            for info in non_ascii:
                with self.subTest(member=info.filename):
                    self.assertTrue(info.flag_bits & 0x800)
                    self.assertIn(info.filename, names)
            self.assertIsNone(bundle.testzip())
        self.assertTrue(out.with_suffix(out.suffix + ".sha256").is_file())
        self.assertEqual(int(report["members"]), len(names))

    def test_archive_refuses_stale_or_missing_evidence_sources(self):
        stale = self.root / "stale.json"
        stale.write_text(json.dumps(dict(sources={"ep5studio/preview.py": "0" * 64})),
                         encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            package_native_core.package_w4([self.card], self.root / "stale.zip", [stale])
        self.assertIn("ep5studio/preview.py", str(caught.exception))
        self.assertFalse((self.root / "stale.zip").exists())
        missing = self.root / "missing.json"
        missing.write_text(json.dumps(dict(source_sha256={"no/such/source.c": "0" * 64})),
                           encoding="utf-8")
        with self.assertRaises(FileNotFoundError):
            package_native_core.package_w4([self.card], self.root / "missing.zip", [missing])
        self.assertFalse((self.root / "missing.zip").exists())


if __name__ == "__main__":
    unittest.main()
