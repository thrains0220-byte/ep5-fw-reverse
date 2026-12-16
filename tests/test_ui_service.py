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
WINDOWS = os.name == "nt"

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


@unittest.skipUnless((WINDOWS and shutil.which("wsl.exe")) or
                     (sys.platform.startswith("linux") and shutil.which("cc")),
                     "requires Linux cc or WSL with cc")
class UiServiceHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.temp = Path(temp.name)
        cls.exe = str(cls.temp / "ui-service")
        cls.prefix = ["wsl.exe", "--cd", str(ROOT), "-e"] if WINDOWS else []
        exe = cls.exe
        if WINDOWS:
            exe = subprocess.run([*cls.prefix, "wslpath", "-a", cls.exe], capture_output=True,
                                 check=True, timeout=30).stdout.decode().strip()
        cls.exe = exe
        result = subprocess.run([*cls.prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra",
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
        self.assertIn("#define EP5_UI_CTX_OFFSET 27544u", native)
        self.assertIn("#define EP5_UI_CTX ((void *)(uintptr_t)(EP5_UI_BASE+EP5_UI_CTX_OFFSET))",
                      native)

    def test_the_v1_layout_is_untouched(self):
        api = self.header("camera_ui_api.h")
        self.assertIn("#define EP5_CORE_ABI 1u", self.header("plugin_api.h"))
        self.assertIn("#define EP5_CORE_CAMERA_UI 2u", api)
        self.assertIn("#define EP5_CAP_CAMERA_UI_V2 (1u << 5)", api)
        self.assertIn("ep5_ui_assert_v1_first[(offsetof(struct ep5_core_api_v2, v1) == 0u)",
                      api)

    def test_the_scratch_buffer_is_the_w10_split(self):
        runtime = self.header("native_runtime.c")
        self.assertIn("#define EP5_CORE_STARTUP_SCRATCH 3200u", runtime)
        self.assertIn("ep5_assert_scratch_freed[(EP5_CORE_STARTUP_SCRATCH<4096u)?1:-1]",
                      runtime)

    def test_the_ui_region_and_arena_are_unchanged(self):
        native = self.header("native_api.h")
        self.assertIn("#define EP5_UI_BASE 0x7e120080u", native)
        self.assertIn("#define EP5_UI_LIMIT 0x7e128000u", native)
        self.assertIn("#define EP5_ARENA_BASE 0x7e12f000u", native)
        self.assertIn("#define EP5_ARENA_LIMIT 0x7e130000u", native)


if __name__ == "__main__":
    unittest.main()
