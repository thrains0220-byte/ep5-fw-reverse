"""Offline checks for the pinhole-pair SD card document and checksum layer."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from tools import package_pinhole_pair_sd as pair_sd


class PinholePairDocumentsTests(unittest.TestCase):
    INSTALLER = "11" * 32
    RECOVERY = "22" * 32

    def test_read_me_states_the_stock_pinhole_pair_facts(self):
        text = pair_sd.read_me(self.INSTALLER, self.RECOVERY).decode("utf-8")
        for token in pair_sd.READ_ME_REQUIRED:
            self.assertIn(token, text)
        self.assertIn(self.INSTALLER, text)
        self.assertIn(self.RECOVERY, text)
        self.assertIn("3a82b352", text)
        self.assertIn("4073bceb", text)
        self.assertIn("afad5d57", text)
        self.assertIn("80cc8052", text)
        self.assertIn("b4ae5a57", text)
        for marker in pair_sd.STALE_MARKERS:
            self.assertNotIn(marker, text)

    def test_first_read_states_the_same_facts(self):
        text = pair_sd.first_read(self.INSTALLER, self.RECOVERY).decode("utf-8")
        for token in ("不改名", "不显示自定义菜单", "取景仍原厂", "CPU0",
                      "REC_IMAGE", "全尺寸 4:3", "EP5LUT", "EP5UI.STAT",
                      "插回电脑", "常亮", "慢闪", "快闪", "C 行 000c", "U 行 U 0003"):
            self.assertIn(token, text)
        self.assertIn(self.INSTALLER, text)
        self.assertIn(self.RECOVERY, text)
        for marker in pair_sd.STALE_MARKERS:
            self.assertNotIn(marker, text)

    def test_image_gate_rejects_zip_shell_and_wrong_size(self):
        for data in (b"PK\x03\x04" + b"\0" * (pair_sd.RAW_BYTES - 4),
                     pair_sd.RAW_MAGIC + b"\0" * 10):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                pair_sd._check_image("test", data)
        pair_sd._check_image("test", pair_sd.RAW_MAGIC + b"\0" * (pair_sd.RAW_BYTES - 4))

    def test_sums_are_lf_only_and_zip_roundtrips(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "root"
            root.mkdir()
            files = {
                "READ-ME.txt": b"readme\n",
                "先读.txt": "先读\n".encode("utf-8"),
                "DCOLYMP/E1089999.BIN": b"image",
            }
            for name, data in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            sums = pair_sd._sums_bytes(root)
            self.assertNotIn(b"\r", sums)
            lines = sums.decode("utf-8").splitlines()
            self.assertEqual(len(lines), len(files))
            for line in lines:
                digest, name = line.split("  ", 1)
                self.assertEqual(digest, hashlib.sha256(files[name]).hexdigest())
            zip_path = Path(tmp) / "card.zip"
            pair_sd._write_zip(files, zip_path)
            with ZipFile(zip_path) as bundle:
                self.assertEqual(sorted(bundle.namelist()), sorted(files))
                for name, data in files.items():
                    self.assertEqual(bundle.read(name), data)


if __name__ == "__main__":
    unittest.main()
