"""Drive the Luminol-style camera UI service vertical slice on the host.

Covers: top-level menu navigation, real LUT enumeration, Film/Plugins/Off
gating, the photo-mode support matrix, the additive ABI v2 service contract,
and CRC-protected atomic SD configuration that survives a process restart.
Every --persist invocation is a fresh process; only card bytes survive.
"""
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import unittest
from zipfile import ZipFile
import zlib

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "looks/EP5-Caduceus29-OneCard-FX.zip"
MODULES = ("camera_ui", "camera_ui_gui", "camera_ui_art", "ui_page", "lut_camera_menu",
           "lut_bank", "lut_job", "lut_menu", "lut_menu_index", "look_store",
           "lut_menu_adapter", "lut_wheel", "lut_wheel_view", "lut_wheel_draw")


@unittest.skipUnless(shutil.which("cc") and CARD.exists(), "requires cc and a generated 29-look card")
class CameraUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.dir = Path(tmp.name)
        cls.binary = cls.dir / "ui"
        subprocess.run(["cc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-DEP5_CAMERA_UI_ART_ENABLE=0",
                        "-I", ROOT / "firmware", ROOT / "tests/test_camera_ui.c",
                        *(ROOT / "firmware" / f"{m}.c" for m in MODULES),
                        "-o", cls.binary], check=True)
        with ZipFile(CARD) as archive:
            cls.catalog = json.loads(archive.read("CATALOG.JSON"))

    def setUp(self):
        with ZipFile(CARD) as archive:
            for bank in ("", "B02/", "B03/"):
                name = f"EP5LUT/{bank}INDEX.EP5"
                path = self.dir / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(archive.read(name))

    def run_ui(self, *args, cwd=None):
        return subprocess.check_output([self.binary, *args], cwd=cwd or self.dir, text=True)

    def persistence_card(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        card = Path(tmp.name)
        (card / "EP5LUT").mkdir(parents=True)
        shutil.copyfile(self.dir / "EP5LUT/INDEX.EP5", card / "EP5LUT/INDEX.EP5")
        return card

    def persist(self, card, operation, arg=None):
        args = ["--persist", operation] + ([str(arg)] if arg is not None else [])
        return subprocess.check_output([self.binary, *args], cwd=card, text=True)

    def bank1_looks(self):
        prefix = "EP5LUT/"
        expected = []
        with ZipFile(CARD) as archive:
            for number, look in enumerate(self.catalog["banks"][0]["looks"], 1):
                table = archive.read(prefix + f"L{number:07d}.LUT")[24:]
                expected.append((1, number, look["mode"], look["variant"],
                                 zlib.crc32(table) & 0xffffffff))
        return expected

    def test_browse_enumerates_every_real_bank1_recipe(self):
        out = self.run_ui("--browse")
        self.assertIn("BROWSE_OK", out)
        actual = []
        for line in out.splitlines():
            if line.startswith("LOOK "):
                _, bank, number, mode, variant, crc = line.split()
                actual.append((int(bank), int(number), int(mode), int(variant), int(crc, 16)))
        expected = self.bank1_looks()
        self.assertEqual(len(expected), 14)
        self.assertEqual(actual, expected)

    def test_photo_mode_matrix_never_claims_generic_jpeg(self):
        out = self.run_ui("--photo")
        self.assertIn("PHOTO_OK", out)
        self.assertIn("generic_jpeg=0", out)
        self.assertIn("supported_jpeg=0", out)
        self.assertIn("mode_art=1", out)

    def test_abi_v2_is_additive_and_publishes_the_service(self):
        self.assertIn("ABI_OK", self.run_ui("--abi"))

    def test_gui_input_matches_the_proven_dispatcher_shape(self):
        self.assertIn("GUI_OK", self.run_ui("--gui"))

    def test_gui_migration_exit_enter_passthrough_and_negative_codes(self):
        self.assertIn("MIGRATE_OK", self.run_ui("--gui-migrate"))

    def test_config_survives_restart_and_isolates_cards(self):
        a, b = self.persistence_card(), self.persistence_card()
        self.persist(a, "write", 2)  # film on, amount 224, plugin0 off, master off, look1
        first = self.persist(a, "read")
        self.assertIn("film=1", first)
        self.assertIn("amount=224", first)
        self.assertIn("mask=fe", first)
        self.assertIn("off=1", first)
        self.assertIn("has=1", first)
        # A fresh process (all RAM lost) reads the same committed state.
        self.assertEqual(self.persist(a, "read"), first)
        # An untouched card has defaults and no restored selection.
        other = self.persist(b, "read")
        self.assertIn("film=0", other)
        self.assertIn("mask=ff", other)
        self.assertIn("off=0", other)
        self.assertIn("has=0", other)

    def test_restart_remarks_the_committed_look_in_the_menu(self):
        card = self.persistence_card()
        self.persist(card, "write", 2)
        out = self.persist(card, "restore")
        self.assertIn("S restored slot=1", out)

    def test_corrupt_record_falls_back_to_defaults_without_rewriting(self):
        card = self.persistence_card()
        self.persist(card, "write", 0)
        path = card / "EP5LUT/UI.EP5"
        old = path.read_bytes()
        for raw in (old + b"\0", old[:-1], old[:-1] + bytes([old[-1] ^ 1])):
            path.write_bytes(raw)
            self.assertIn("D defaults", self.persist(card, "damaged"))
            self.assertEqual(path.read_bytes(), raw)  # never rewritten on read

    def test_atomic_failure_keeps_old_record_and_retry_commits(self):
        card = self.persistence_card()
        self.persist(card, "write", 0)
        path = card / "EP5LUT/UI.EP5"
        committed = path.read_bytes()
        self.assertIn("state=3", self.persist(card, "fail"))  # EP5_UI_CFG_FAILED
        self.assertEqual(path.read_bytes(), committed)
        self.assertEqual(list(path.parent.glob("*.tmp")), [])
        self.assertIn("film=1", self.persist(card, "read"))  # old state intact
        self.assertIn("state=4", self.persist(card, "retry"))  # EP5_UI_CFG_SAVED
        self.assertIn("film=0", self.persist(card, "read"))  # toggled commit landed

    def test_eject_never_writes(self):
        card = self.persistence_card()
        self.assertIn("E nowrite", self.persist(card, "eject"))
        self.assertFalse((card / "EP5LUT/UI.EP5").exists())

    def test_detached_worker_commits_once(self):
        card = self.persistence_card()
        self.assertIn("K worker", self.persist(card, "worker"))
        self.assertIn("film=1", self.persist(card, "read"))

    def test_draw_captions_for_root_film_and_status(self):
        def captions(*args):
            return ["".join(chr(int(code, 16)) for code in op.split()[4:])
                    for op in self.run_ui(*args).splitlines() if op.startswith("T ")]
        root = captions("--trace", "root")
        self.assertIn("LUT风格", root)
        self.assertIn("Film胶片", root)
        self.assertIn("插件", root)
        self.assertIn("状态", root)
        film = captions("--trace", "film")
        self.assertIn("Film开关", film)
        self.assertIn("强度", film)
        self.assertIn("100%", film)
        status = captions("--trace", "status")
        self.assertIn("ART I: OK", status)
        self.assertIn("JPEG: W8", status)


if __name__ == "__main__":
    unittest.main()