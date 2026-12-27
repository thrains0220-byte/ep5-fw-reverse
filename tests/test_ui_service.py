"""W12 activation cases: the real core service, the real Stage1 owner glue and
the real camera-UI module, driven through the W8 key/render contract.

`tests/fixtures/ui_service_host.c` links `firmware/core/camera_ui_service.c`,
`firmware/core/ui_owner.c`, `firmware/core/ui_static.c` and the W9 module
(`plugins/ui/plugin.c` plus the W7 closure). Only the boot platform is a model:
the card is a directory, so a config write is a real file write and a second
process really reads it back.

These are model cases - no camera, no firmware execution, no SD card.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ZIG = os.environ.get("EP5_HOST_ZIG")
WINDOWS = os.name == "nt" and not ZIG

SOURCES = [
    "tests/fixtures/ui_service_host.c",
    "firmware/core/camera_ui_service.c",
    "firmware/core/ui_owner.c",
    "firmware/core/photo_core.c",
    "firmware/core/ui_static.c",
    "firmware/film.c",
    "firmware/lut.c",
    "plugins/ui/plugin.c",
    "firmware/camera_ui.c",
    "firmware/camera_ui_gui.c",
    "firmware/camera_ui_art.c",
    "firmware/ui_page.c",
    "firmware/lut_camera_menu.c",
    "firmware/lut_bank.c",
    "firmware/lut_job.c",
    "firmware/lut_menu.c",
    "firmware/lut_menu_index.c",
    "firmware/look_store.c",
    "firmware/lut_menu_adapter.c",
    "firmware/lut_wheel.c",
    "firmware/lut_wheel_view.c",
    "firmware/lut_wheel_draw.c",
]

CASES = ("service_published_v2", "start_requires_idle_core", "failure_falls_back_to_stock",
         "keys_navigate_and_confirm", "render_draws_the_page", "v1_plugin_compatibility",
         "key_binding_consumes_and_passes_through", "key_binding_navigates_and_confirms",
         "key_binding_opens_the_lut_enumeration", "key_binding_closes_to_stock",
         "key_binding_requires_a_surface", "key_binding_rejects_during_capture",
         "render_binding_draws_the_page", "render_binding_falls_back_to_stock")


@unittest.skipUnless(ZIG or (WINDOWS and shutil.which("wsl.exe")) or
                     (sys.platform.startswith("linux") and shutil.which("cc")),
                     "requires Linux cc or WSL with cc")
class UiServiceHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.temp = Path(temp.name)
        cls.exe = str(cls.temp / ("ui-service.exe" if os.name == "nt" and ZIG else "ui-service"))
        cls.prefix = ["wsl.exe", "--cd", str(ROOT), "-e"] if WINDOWS else []
        exe = cls.exe
        if WINDOWS:
            exe = subprocess.run([*cls.prefix, "wslpath", "-a", cls.exe], capture_output=True,
                                 check=True, timeout=30).stdout.decode().strip()
        cls.exe = exe
        compiler = [ZIG, "cc", "-UNDEBUG"] if ZIG else [*cls.prefix, "cc"]
        result = subprocess.run([*compiler, "-std=c99", "-O1", "-Wall", "-Wextra",
                                 "-Werror", "-DEP5_UI_HOST_TEST", "-DEP5_UI_HOST_SMOKE",
                                 "-DEP5_CAMERA_UI_ART_ENABLE=0",
                                 "-I", "firmware", "-I", "firmware/core", *SOURCES,
                                 "-o", cls.exe],
                                cwd=ROOT, capture_output=True, timeout=300)
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))

    def card(self, name="card"):
        path = self.temp / name
        (path / "EP5LUT").mkdir(parents=True, exist_ok=True)
        if WINDOWS:
            return subprocess.run([*self.prefix, "wslpath", "-a", str(path)],
                                  capture_output=True, check=True,
                                  timeout=30).stdout.decode().strip()
        return str(path)

    def run_case(self, case, card):
        result = subprocess.run([*self.prefix, self.exe, case, str(card)], cwd=ROOT,
                                capture_output=True, timeout=120)
        self.assertEqual(result.returncode, 0,
                         (result.stdout + result.stderr).decode("utf-8", errors="replace"))
        self.assertEqual(result.stdout.strip().decode("ascii"), case)

    def test_service_is_published_as_an_additive_v2_extension(self):
        self.run_case("service_published_v2", self.card())

    def test_activation_waits_for_an_idle_core_and_starts_once(self):
        self.run_case("start_requires_idle_core", self.card())

    def test_a_rejected_start_revokes_the_env_and_stays_stock(self):
        self.run_case("failure_falls_back_to_stock", self.card())

    def test_keys_navigate_confirm_and_redraw(self):
        self.run_case("keys_navigate_and_confirm", self.card())

    def test_the_render_surface_is_drawn_from_the_file_task(self):
        self.run_case("render_draws_the_page", self.card())

    def test_a_v1_plugin_still_sees_the_v1_contract(self):
        self.run_case("v1_plugin_compatibility", self.card())

    def test_the_key_binding_consumes_only_what_the_ui_owns(self):
        self.run_case("key_binding_consumes_and_passes_through", self.card("key_binding_consumes_and_passes_through"))

    def test_the_key_binding_navigates_and_confirms(self):
        self.run_case("key_binding_navigates_and_confirms", self.card("key_binding_navigates_and_confirms"))

    def test_the_key_binding_reaches_the_lut_enumeration_page(self):
        self.run_case("key_binding_opens_the_lut_enumeration", self.card("key_binding_opens_the_lut_enumeration"))

    def test_the_key_binding_returns_the_screen_to_stock(self):
        self.run_case("key_binding_closes_to_stock", self.card("key_binding_closes_to_stock"))

    def test_a_page_that_cannot_be_drawn_keeps_its_keys_stock(self):
        self.run_case("key_binding_requires_a_surface", self.card("key_binding_requires_a_surface"))

    def test_the_key_binding_is_disabled_while_a_capture_runs(self):
        self.run_case("key_binding_rejects_during_capture", self.card("key_binding_rejects_during_capture"))

    def test_the_render_binding_draws_the_foreground_page(self):
        self.run_case("render_binding_draws_the_page", self.card("render_binding_draws_the_page"))

    def test_priority_between_ticks(self):
        self.run_case("priority_between_ticks", self.card())

    def test_surface_between_ticks(self):
        self.run_case("surface_between_ticks", self.card())

    def test_phase_visibility_boundary(self):
        self.run_case("phase_visibility_boundary", self.card())

    def test_surface_page_requirements(self):
        self.run_case("surface_page_requirements", self.card("surface_page_requirements"))

    def test_key_aliases_and_dials(self):
        self.run_case("key_aliases_and_dials", self.card("key_aliases_and_dials"))

    def test_root_pixels(self):
        card = self.card("pixels")
        result = subprocess.run([*self.prefix, self.exe, "root_pixels", card,
                                 card + "/frames.rgb", card + "/labels.txt"],
                                cwd=ROOT, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        folder = self.temp / "pixels"
        data = (folder / "frames.rgb").read_bytes()
        width, height = 400, 288
        pitch = width * 3 + 17
        size = 31 + height * pitch + 31
        stock = b"\x27" * size
        self.assertEqual(len(data), size * 4)
        self.assertTrue(data[:size] == data[-size:] == stock)
        # Two opened frames: cursor on the LUT row, then after DOWN on the FILM row.
        for frame, highlight in ((1, 48), (2, 72)):
            opened = data[frame * size:(frame + 1) * size]
            self.assertEqual(opened[:31] + opened[-31:], stock[:62])
            for y in range(height):
                start = 31 + y * pitch
                color = ("1c2b36" if y < 48 else "28506a" if highlight <= y < highlight + 24
                         else "101418")
                expected = bytes.fromhex(color) * width + stock[:17]
                self.assertEqual(opened[start:start + pitch], expected,
                                 f"frame {frame} RGB row {y} + padding")

        lines = (folder / "labels.txt").read_text("ascii").splitlines()
        labels = []
        for line in lines:
            x, y, rgb, *units = line.split()
            labels.append((int(x), int(y), rgb, "".join(chr(int(u, 16)) for u in units)))
        hint = (1, 11, "9fb3c8", "\u4e0a\u4e0b\u9009\u62e9  OK\u786e\u8ba4")
        self.assertEqual(labels, [
            (1, 0, "ffffff", "EP5"), (1, 2, "ffffff", "LUT\u98ce\u683c"),
            (1, 3, "d8dee6", "Film\u80f6\u7247"), (1, 4, "d8dee6", "\u63d2\u4ef6"),
            (1, 5, "d8dee6", "Off"), (36, 5, "d8dee6", "OFF"),
            (1, 6, "d8dee6", "\u72b6\u6001"), hint,
            # Same frame after DOWN: the highlight bar and white text move to Film.
            (1, 0, "ffffff", "EP5"), (1, 2, "d8dee6", "LUT\u98ce\u683c"),
            (1, 3, "ffffff", "Film\u80f6\u7247"), (1, 4, "d8dee6", "\u63d2\u4ef6"),
            (1, 5, "d8dee6", "Off"), (36, 5, "d8dee6", "OFF"),
            (1, 6, "d8dee6", "\u72b6\u6001"), hint,
        ])

        # The optional host font affects only the report, never the RGB oracle.
        output = os.getenv("EP5_UI_REPORT")
        if output:
            from PIL import Image, ImageDraw, ImageFont

            font = ImageFont.truetype(os.getenv("EP5_UI_FONT", "msyh.ttc"), 16)
            sheet = Image.new("RGB", (4 * (width + 16) + 16, height + 88), "#101418")
            caption = ImageDraw.Draw(sheet)
            caption.text((16, 8), "E-P5   /   W13     HOST RGB     400 x 288     |     1217 bytes per row",
                         font=font, fill="#9fb3c8")
            for index, title in enumerate(("01   Closed", "02   OK   /   Root",
                                           "03   DOWN   /   Film row", "04   BACK   /   Exit")):
                offset = index * size + 31
                frame = Image.frombytes("RGB", (width, height), data[offset:offset + height * pitch],
                                        "raw", "RGB", pitch, 1)
                if index in (1, 2):
                    draw = ImageDraw.Draw(frame)
                    for x, y, rgb, label in labels[(index-1)*8:index*8]:
                        for char in label:
                            cells = 1 if ord(char) < 128 else 2
                            draw.text((x * 10 + cells * 5, y * 24 + 12), char, font=font, anchor="mm",
                                      fill="#" + rgb)
                            x += cells
                left = 16 + index * (width + 16)
                caption.text((left, 40), title, font=font, fill="white")
                sheet.paste(frame, (left, 72))
            sheet.save(output)

    def test_a_refused_render_falls_back_to_stock(self):
        self.run_case("render_binding_falls_back_to_stock", self.card("render_binding_falls_back_to_stock"))

    def test_the_config_record_persists_across_a_boot(self):
        card = self.card("persist")
        self.run_case("config_persist_write", card)
        record = (self.temp / "persist/EP5LUT/UI.EP5").read_bytes()
        self.assertEqual(len(record), 52)
        self.assertEqual(record[:7], b"EP5UI01")
        # A second process is a second boot: it must decode the stored record.
        self.run_case("config_persist_read", card)


class UiActivationContractTests(unittest.TestCase):
    """The constants the activation rests on are part of the delivery."""

    def header(self, name):
        return (ROOT / "firmware/core" / name).read_text(encoding="utf-8")

    def test_the_service_context_is_pinned_to_the_static_image(self):
        native = self.header("native_api.h")
        self.assertIn("#define EP5_UI_CTX_OFFSET 27720u", native)
        self.assertIn("#define EP5_UI_CTX ((void *)(uintptr_t)(EP5_UI_BASE+EP5_UI_CTX_OFFSET))",
                      native)

    def test_the_v1_layout_is_untouched(self):
        api = self.header("camera_ui_api.h")
        self.assertIn("#define EP5_CORE_ABI 1u", self.header("plugin_api.h"))
        self.assertIn("#define EP5_CORE_CAMERA_UI 2u", api)
        self.assertIn("#define EP5_CAP_CAMERA_UI_V2 (1u << 5)", api)
        self.assertIn("ep5_ui_assert_v1_first[(offsetof(struct ep5_core_api_v2, v1) == 0u)",
                      api)

    def test_the_scratch_buffer_is_the_boot_staging(self):
        runtime = self.header("native_runtime.c")
        self.assertIn("#define EP5_CORE_STARTUP_SCRATCH 4096u", runtime)
        self.assertIn("ep5_assert_chunk_covers_scratch[(EP5_STARTUP_CHUNK>=EP5_CORE_STARTUP_SCRATCH)?1:-1]",
                      runtime)

    def test_the_ui_region_and_arena_are_unchanged(self):
        native = self.header("native_api.h")
        self.assertIn("#define EP5_UI_BASE 0x7e120080u", native)
        self.assertIn("#define EP5_UI_LIMIT 0x7e128000u", native)
        self.assertIn("#define EP5_ARENA_BASE 0x7e12f000u", native)
        self.assertIn("#define EP5_ARENA_LIMIT 0x7e130000u", native)


if __name__ == "__main__":
    unittest.main()
