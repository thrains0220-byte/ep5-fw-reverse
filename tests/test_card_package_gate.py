"""The delivery package must be a card, and the gate must reject a zip shell."""
import hashlib
import tempfile
import unittest
from pathlib import Path

from tools import card_docs, card_package

ROOT = Path(__file__).resolve().parents[1]


def raw_image():
    """A stand-in raw image: right size, right head, wrong (irrelevant) body."""
    return card_package.RAW_MAGIC + b"\x00" * (card_package.RAW_BYTES - 4)


class CardPackageGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.installer = raw_image()
        cls.recovery = raw_image()
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name)
        cls.card = root / "card"
        (cls.card / "EP5MODS").mkdir(parents=True)
        for name, data in (("CORE.BIN", b"E5C1core"), ("LUT.E5P", b"E5P1lut"),
                           ("L0000001.LUT", b"EP5LUT01table"), ("LIST.TXT", b"LUT.E5P\r\n")):
            (cls.card / "EP5MODS" / name).write_bytes(data)
        cls.members = card_package.assemble(
            cls.installer, cls.recovery, cls.card,
            card_docs.read_me(hashlib.sha256(cls.installer).hexdigest(),
                              hashlib.sha256(cls.recovery).hexdigest()),
            card_docs.read_sd_update(),
            "样张\n".encode("utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_the_layout_passes_and_lists_every_card_file(self):
        report = card_package.gate(self.members)
        self.assertTrue(report["ok"])
        self.assertIn("one_card_image", report["checks"])
        entries = card_package.parse_sums(self.members["SHA256SUMS"].decode("utf-8"))
        self.assertEqual(sorted(entries), sorted(card_package.expected_card_files(self.members)))
        self.assertEqual(entries[card_package.CARD_IMAGE],
                         hashlib.sha256(self.installer).hexdigest())

    def test_written_directory_rereads_identically(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "package"
            card_package.write_layout(self.members, out)
            reread = card_package.read_members(out)
            self.assertEqual(card_package.gate(reread)["checks"],
                             card_package.gate(self.members)["checks"])

    def test_a_zip_shell_at_the_card_path_fails(self):
        shell = card_package.shell_of(self.members)
        self.assertEqual(shell[:4], card_package.SHELL_MAGIC)
        members = dict(self.members, **{card_package.CARD_IMAGE: shell})
        with self.assertRaisesRegex(card_package.CardPackageError, "ZIP shell"):
            card_package.gate(members)

    def test_a_zip_shell_with_matching_sums_still_fails(self):
        members = dict(self.members, **{card_package.CARD_IMAGE: card_package.shell_of(self.members)})
        members["SHA256SUMS"] = card_package.sums_text(members)
        with self.assertRaisesRegex(card_package.CardPackageError, "ZIP shell"):
            card_package.gate(members)

    def test_the_old_installer_path_fails(self):
        members = dict(self.members)
        members["installer/" + card_package.CARD_IMAGE] = card_package.shell_of(self.members)
        with self.assertRaises(card_package.CardPackageError):
            card_package.gate(members)

    def test_a_second_same_named_bin_fails(self):
        members = dict(self.members)
        members["RECOVERY/" + card_package.CARD_IMAGE] = self.recovery
        with self.assertRaisesRegex(card_package.CardPackageError, "one_card_image"):
            card_package.gate(members)

    def test_a_shell_recovery_image_fails(self):
        members = dict(self.members,
                       **{card_package.RECOVERY_IMAGE: card_package.shell_of(self.members)})
        members["SHA256SUMS"] = card_package.sums_text(members)
        with self.assertRaisesRegex(card_package.CardPackageError, "ZIP shell"):
            card_package.gate(members)

    def test_stale_w16_documents_fail(self):
        text = self.members["READ-ME.txt"].decode("utf-8") + "真机目前看不到这个菜单\n"
        members = dict(self.members, **{"READ-ME.txt": text.encode("utf-8")})
        members["SHA256SUMS"] = card_package.sums_text(members)
        with self.assertRaisesRegex(card_package.CardPackageError, "docs_no_stale_claims"):
            card_package.gate(members)

    def test_negative_control_proves_the_gate_fails(self):
        controls = card_package.negative_control(self.members)
        self.assertEqual({item["observed"] for item in controls}, {"fail"})
        self.assertEqual({item["name"] for item in controls},
                         {"shell_at_card_path", "shell_with_matching_sums",
                          "old_installer_path", "second_same_named_bin"})


if __name__ == "__main__":
    unittest.main()
