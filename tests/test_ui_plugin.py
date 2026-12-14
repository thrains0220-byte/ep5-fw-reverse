"""W9 host integration smoke for the camera-UI E5P1 module entry.

Drives plugins/ui/plugin.c through start/stop and the published ABI v2 ops
vtable: menu navigation, real bank-1 LUT enumeration, Film/plugin gating,
config persistence across a module reload, host-model dispatcher
exit->enter, and rejection on a stock v1 core. Complements the W7 service
slice (tests/test_camera_ui.py) by exercising the module boundary itself.
"""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
CARD = ROOT / "looks/EP5-Caduceus29-OneCard-FX.zip"
MODULES = ("camera_ui", "camera_ui_gui", "camera_ui_art", "ui_page", "lut_camera_menu",
           "lut_bank", "lut_job", "lut_menu", "lut_menu_index", "look_store",
           "lut_menu_adapter", "lut_wheel", "lut_wheel_view", "lut_wheel_draw")
MARKERS = ("START_OK", "SERVICE_OK", "LUT_OK", "FILM_OK", "PLUGINS_OK", "OFF_OK",
           "PERSIST_OK", "BUSY_OK", "STOP_OK", "RELOAD_OK", "GUI_OK", "V1_OK",
           "NEG_OK", "SMOKE_OK")


@unittest.skipUnless(shutil.which("cc") and CARD.exists(), "requires cc and a generated 29-look card")
class UiPluginSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.dir = Path(tmp.name)
        cls.binary = cls.dir / "ui_plugin_smoke"
        subprocess.run(["cc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-DEP5_CAMERA_UI_ART_ENABLE=0",
                        "-DEP5_UI_HOST_SMOKE",
                        "-I", ROOT / "firmware", ROOT / "tests/test_ui_plugin.c",
                        ROOT / "plugins/ui/plugin.c",
                        *(ROOT / "firmware" / f"{m}.c" for m in MODULES),
                        "-o", cls.binary], check=True)

    def setUp(self):
        self.card = tempfile.TemporaryDirectory()
        self.addCleanup(self.card.cleanup)
        card = Path(self.card.name)
        with ZipFile(CARD) as archive:
            for bank in ("", "B02/", "B03/"):
                name = f"EP5LUT/{bank}INDEX.EP5"
                path = card / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(archive.read(name))
        self.card_dir = card

    def test_module_smoke_end_to_end(self):
        out = subprocess.check_output([self.binary], cwd=self.card_dir, text=True)
        for marker in MARKERS:
            self.assertIn(marker, out)
        lut_line = next(line for line in out.splitlines() if line.startswith("LUT_OK "))
        _, number, crc = lut_line.split()
        self.assertEqual(number, "1")
        self.assertEqual(len(crc), 8)
        record = (self.card_dir / "EP5LUT/UI.EP5").read_bytes()
        self.assertEqual(len(record), 52)
        self.assertEqual(record[:7], b"EP5UI01")
        self.assertFalse(list((self.card_dir / "EP5LUT").glob("*.tmp")))


if __name__ == "__main__":
    unittest.main()