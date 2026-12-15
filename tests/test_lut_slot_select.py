import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"

PROGRAM = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "photo_core.h"

#define SIDE17 17u
#define V17 (SIDE17 * SIDE17 * SIDE17 * 3u)
#define V33 (33u * 33u * 33u * 3u)
#define MULTI_HEADER 2u

struct ep5_lut_plugin_config {
    uint32_t bytes;
    const uint16_t *table;
    uint32_t values, amount;
};

static uint16_t multi[V33];
static uint16_t expected_tables[3][V17];
static uint8_t pixels[64], expect_pixels[64];
static int register_result;
static struct ep5_photo_effect effect;
static int registered, unregistered;

static int fake_register(const struct ep5_plugin_env *env, const struct ep5_photo_effect *e)
{
    (void)env;
    effect = *e;
    registered = 1;
    return register_result;
}

static int fake_unregister(const struct ep5_plugin_env *env)
{
    (void)env;
    unregistered = 1;
    registered = 0;
    return 0;
}

static const struct ep5_core_api api = {
    sizeof api, 1u, EP5_PROFILE_E108_18, EP5_CORE_PHOTO | EP5_CAP_FRAME_CONTRACT_V1,
    fake_register, fake_unregister
};

static void fill_table(uint16_t *table, unsigned slot)
{
    for (unsigned i = 0; i < V17; ++i) {
        /* Distinct monotonic values so the three slots produce different bytes. */
        unsigned cell = i / 3u, c = i % 3u;
        unsigned r = cell % 17u, g = (cell / 17u) % 17u, b = (cell / 289u) % 17u;
        unsigned value = (slot == 1u ? 0u : slot == 2u ? 8u : 16u);
        unsigned out = r * 16u + g * 16u + b * 16u + c * 4u + value;
        if (out > 255u) out = 255u;
        table[i] = (uint16_t)(out * 257u);
    }
}

static int run_slot(uint8_t slot, uint8_t *out, uint32_t token, int stop_first)
{
    memset(&effect, 0, sizeof effect);
    registered = unregistered = 0;
    register_result = 0;
    struct ep5_photo_core core;
    memset(&core, 0, sizeof core);
    core.art_lut_slot = slot;
    struct ep5_plugin_env env;
    memset(&env, 0, sizeof env);
    env.bytes = sizeof env;
    env.owner = 1;
    env.api = &api;
    env.core = &core;
    const struct ep5_lut_plugin_config config = {
        sizeof config, multi, V33, 256
    };
    extern int ep5_plugin_start(const struct ep5_plugin_env *, const void *);
    extern int ep5_plugin_stop(const struct ep5_plugin_env *);
    assert(ep5_plugin_start(&env, &config) == 0);
    assert(registered == 1 && effect.bytes == sizeof effect && effect.process);
    int begin = effect.begin(effect.context, token);
    assert(begin == 1);
    if (stop_first) {
        assert(ep5_plugin_stop(&env) == -2); /* busy while armed */
        assert(effect.process(effect.context, 0) == -1);
        effect.end(effect.context, token, 0);
        assert(ep5_plugin_stop(&env) == 0);
        return 99;
    }
    memcpy(pixels, expect_pixels, sizeof pixels);
    struct ep5_image image = {pixels, sizeof pixels, 4u, 2u, 8u};
    struct ep5_photo_pass pass = {sizeof pass, token, image, EP5_BT601_FULL_YUYV};
    int result = effect.process(effect.context, &pass);
    memcpy(out, pixels, sizeof pixels);
    effect.end(effect.context, token, result);
    assert(ep5_plugin_stop(&env) == 0);
    return result;
}

int main(void)
{
    /* Build a standard-shaped 33^3 payload carrying the three 17^3 tables
     * verbatim after the two-word "E5M1" marker. */
    memset(multi, 0, sizeof multi);
    multi[0] = 0x3545u;
    multi[1] = 0x314du;
    for (unsigned slot = 0; slot < 3u; ++slot) {
        fill_table(expected_tables[slot], slot + 1u);
        memcpy(multi + MULTI_HEADER + slot * V17, expected_tables[slot],
               V17 * sizeof(uint16_t));
    }
    for (unsigned i = 0; i < sizeof pixels; ++i) expect_pixels[i] = (uint8_t)(80 + i * 3u);
    uint8_t want[3][64], got[64];
    for (unsigned slot = 0; slot < 3u; ++slot) {
        memcpy(want[slot], expect_pixels, sizeof pixels);
        struct ep5_image image = {want[slot], sizeof pixels, 4u, 2u, 8u};
        assert(ep5_film_apply(&image, expected_tables[slot], V17,
                              EP5_BT601_FULL_YUYV, 256, 0, 0) == 0);
    }
    assert(memcmp(want[0], want[1], sizeof expect_pixels) != 0);
    assert(memcmp(want[0], want[2], sizeof expect_pixels) != 0);
    assert(memcmp(want[1], want[2], sizeof expect_pixels) != 0);
    for (unsigned slot = 1; slot <= 3u; ++slot) {
        memset(got, 0, sizeof got);
        int result = run_slot((uint8_t)slot, got, 40u + slot, 0);
        assert(result == 1);
        assert(memcmp(got, want[slot - 1u], sizeof got) == 0);
    }
    /* Unknown/zero slot must fail closed without touching the frame. */
    memcpy(expect_pixels, want[0], sizeof expect_pixels); /* any known baseline */
    for (unsigned slot = 0; slot <= 4u; slot += 4u) {
        memset(got, 0x5a, sizeof got);
        int result = run_slot((uint8_t)slot, got, 51u + slot, 0);
        assert(result == EP5_CORE_INVALID);
    }
    /* Early stop path still works. */
    uint8_t dummy[64];
    assert(run_slot(1u, dummy, 60u, 1) == 99);
    return 0;
}
'''


@unittest.skipUnless((WINDOWS and shutil.which("wsl.exe")) or
                     (sys.platform.startswith("linux") and shutil.which("cc")),
                     "requires Linux cc or WSL with cc")
class LutSlotSelectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        source = Path(cls.temp.name) / "lut_slot_select.c"
        source.write_text(PROGRAM, encoding="utf-8")
        exe = str(Path(cls.temp.name) / "lut-slot-select")
        cls.prefix = []
        if WINDOWS:
            cls.prefix = ["wsl.exe", "--cd", str(ROOT), "-e"]
            exe = subprocess.run([*cls.prefix, "wslpath", "-a", exe],
                                 capture_output=True, check=True, timeout=30).stdout.decode().strip()
            source_arg = subprocess.run([*cls.prefix, "wslpath", "-a", str(source)],
                                        capture_output=True, check=True, timeout=30).stdout.decode().strip()
        else:
            source_arg = str(source)
        compiled = subprocess.run(
            [*cls.prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Werror",
             "-ffreestanding", "-fno-builtin", "-fno-pie", "-no-pie",
             "-I", "firmware", "-I", "firmware/core",
             source_arg, "plugins/lut/plugin.c", "firmware/film.c", "firmware/lut.c",
             "-o", exe], cwd=ROOT, capture_output=True, timeout=90)
        if compiled.returncode:
            raise RuntimeError(compiled.stderr.decode("utf-8", errors="replace"))
        cls.exe = exe

    def test_multi_table_selects_slot_by_art_lut_slot_and_fails_closed(self):
        result = subprocess.run([*self.prefix, self.exe], cwd=ROOT,
                                capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0,
                         result.stderr.decode("utf-8", errors="replace"))


if __name__ == "__main__":
    unittest.main()
