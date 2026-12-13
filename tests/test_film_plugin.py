"""Host lifecycle and ABI tests for the independent Film FX plugin."""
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
#include <stdio.h>
#include <string.h>
#include "plugin_api.h"
#include "plugin_config.h"
#include "photo_core.h"
#include "film_fx.h"

int ep5_plugin_start(const struct ep5_plugin_env *, const void *);
int ep5_plugin_stop(const struct ep5_plugin_env *);

static uint32_t pixel_words[512];
static uint32_t scratch_words[11000];
static unsigned partial_failure, force_scratch_short;

size_t __real_ep5_film_fx_scratch_bytes(uint32_t, const struct ep5_film_fx_settings *);
size_t __wrap_ep5_film_fx_scratch_bytes(uint32_t width,
                                       const struct ep5_film_fx_settings *settings)
{
    if (force_scratch_short && width != EP5_CFG01_MAX_WIDTH) return SIZE_MAX;
    return __real_ep5_film_fx_scratch_bytes(width, settings);
}

int __real_ep5_film_fx_apply(const struct ep5_image *, unsigned,
                            const struct ep5_film_fx_settings *, void *, size_t,
                            int (*)(void *, uint32_t, uint32_t), void *);
int __wrap_ep5_film_fx_apply(const struct ep5_image *image, unsigned encoding,
                            const struct ep5_film_fx_settings *settings,
                            void *scratch, size_t scratch_bytes,
                            int (*progress)(void *, uint32_t, uint32_t), void *context)
{
    if (partial_failure) {
        image->data[0] ^= 1u;
        return EP5_FILM_DISCARD;
    }
    return __real_ep5_film_fx_apply(image, encoding, settings, scratch,
                                    scratch_bytes, progress, context);
}

struct fake_api_state {
    struct ep5_photo_effect effect;
    unsigned registrations, unregistrations, fail_unregister;
};
static int fake_register(const struct ep5_plugin_env *env,
                         const struct ep5_photo_effect *effect)
{
    struct fake_api_state *fake = env->core;
    assert(effect && effect->bytes == sizeof *effect);
    fake->effect = *effect;
    ++fake->registrations;
    return EP5_CORE_OK;
}
static int fake_unregister(const struct ep5_plugin_env *env)
{
    struct fake_api_state *fake = env->core;
    ++fake->unregistrations;
    if (fake->fail_unregister) {
        --fake->fail_unregister;
        return EP5_CORE_FAILED;
    }
    return EP5_CORE_OK;
}

static void payload(uint8_t out[32], uint32_t amount, unsigned grain,
                    unsigned halation, unsigned bloom, unsigned tint, unsigned clarity)
{
    memset(out, 0, 32);
    out[0] = amount; out[1] = amount >> 8; out[2] = amount >> 16; out[3] = amount >> 24;
    out[4] = grain; out[5] = halation; out[6] = bloom; out[7] = tint; out[8] = clarity;
}

static void fill_pixels(unsigned width, unsigned height, size_t stride)
{
    size_t bytes = stride * height;
    assert(bytes <= sizeof pixel_words);
    uint8_t *p = (uint8_t *)pixel_words;
    for (size_t i = 0; i < bytes; ++i) p[i] = 0xa5;
    for (unsigned y = 0; y < height; ++y) {
        for (unsigned x = 0; x < width; ++x) {
            size_t pos = (size_t)y * stride + 2u * x;
            p[pos] = (uint8_t)((x * 37u + y * 53u) & 255u);
            p[pos + 1] = 128;
        }
    }
}

static void assert_grain_contract(unsigned width, unsigned height, size_t stride,
                                  const uint8_t *source)
{
    const uint8_t *result = (const uint8_t *)pixel_words;
    for (unsigned y = 0; y < height; ++y) {
        for (size_t i = 1; i < 2u * width; i += 2)
            assert(result[(size_t)y * stride + i] == source[(size_t)y * stride + i]);
        for (size_t i = 2u * width; i < stride; ++i)
            assert(result[(size_t)y * stride + i] == source[(size_t)y * stride + i]);
    }
}

static void test_grain_determinism(void)
{
    struct fake_api_state fake;
    struct ep5_core_api api;
    struct ep5_plugin_env env;
    struct ep5_plugin_runtime_config config;
    uint8_t body[32];
    uint8_t source[512];
    const unsigned width = 16, height = 8;
    const size_t stride = 40;

    memset(&fake, 0, sizeof fake);
    memset(&api, 0, sizeof api);
    api.bytes = sizeof api; api.abi = EP5_CORE_ABI; api.profile = EP5_PROFILE_E108_18;
    api.capabilities = EP5_CORE_PHOTO | EP5_CAP_CONFIG_CFG01 |
        EP5_CAP_PLATFORM_SCRATCH | EP5_CAP_TOKEN_SEED | EP5_CAP_FRAME_CONTRACT_V1;
    api.photo_register = fake_register; api.photo_unregister = fake_unregister;
    env.bytes = sizeof env; env.owner = 1; env.api = &api; env.core = &fake;
    payload(body, 256, 100, 0, 0, 0, 0);
    config.header.bytes = sizeof config; config.header.kind = EP5_CONFIG_KIND_FILM_FX;
    config.header.version = 1; config.payload = body;
    config.scratch = 0; config.scratch_bytes = 0;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_OK);
    assert(fake.registrations == 1 && fake.effect.formats == EP5_PHOTO_PACKED422);
    assert(fake.effect.flags == 0 && fake.effect.begin && fake.effect.process && fake.effect.end);

    fill_pixels(width, height, stride);
    memcpy(source, pixel_words, stride * height);
    struct ep5_photo_pass pass;
    memset(&pass, 0, sizeof pass);
    pass.bytes = sizeof pass; pass.token = 77; pass.encoding = EP5_BT601_FULL_YUYV;
    pass.image.data = (uint8_t *)pixel_words; pass.image.capacity = sizeof pixel_words;
    pass.image.width = width; pass.image.height = height; pass.image.stride = stride;

    assert(fake.effect.begin(fake.effect.context, 77) == 1);
    assert(fake.effect.process(fake.effect.context, &pass) == EP5_CORE_STYLED);
    uint8_t first[512]; memcpy(first, pixel_words, stride * height);
    assert(memcmp(first, source, stride * height) != 0);
    assert_grain_contract(width, height, stride, source);
    fake.effect.end(fake.effect.context, 77, EP5_CORE_STYLED);

    memcpy(pixel_words, source, stride * height);
    assert(fake.effect.begin(fake.effect.context, 77) == 1);
    assert(fake.effect.process(fake.effect.context, &pass) == EP5_CORE_STYLED);
    assert(memcmp(first, pixel_words, stride * height) == 0);
    fake.effect.end(fake.effect.context, 77, EP5_CORE_STYLED);

    memcpy(pixel_words, source, stride * height);
    pass.token = 78;
    assert(fake.effect.begin(fake.effect.context, 78) == 1);
    assert(fake.effect.process(fake.effect.context, &pass) == EP5_CORE_STYLED);
    assert(memcmp(first, pixel_words, stride * height) != 0);
    assert_grain_contract(width, height, stride, source);
    fake.effect.end(fake.effect.context, 78, EP5_CORE_STYLED);

    memcpy(pixel_words, source, stride * height);
    assert(fake.effect.process(fake.effect.context, &pass) == EP5_CORE_INVALID);
    assert(memcmp(source, pixel_words, stride * height) == 0);
    assert(ep5_plugin_stop(&env) == EP5_CORE_OK);
    assert(fake.unregistrations == 1);
}

static void test_all_off_and_validation(void)
{
    struct fake_api_state fake;
    struct ep5_core_api api;
    struct ep5_plugin_env env;
    struct ep5_plugin_runtime_config config;
    uint8_t body[32];
    memset(&fake, 0, sizeof fake); memset(&api, 0, sizeof api);
    api.bytes = sizeof api; api.abi = EP5_CORE_ABI; api.profile = EP5_PROFILE_E108_18;
    api.capabilities = EP5_CORE_PHOTO | EP5_CAP_CONFIG_CFG01 |
        EP5_CAP_PLATFORM_SCRATCH | EP5_CAP_TOKEN_SEED | EP5_CAP_FRAME_CONTRACT_V1;
    api.photo_register = fake_register; api.photo_unregister = fake_unregister;
    env.bytes = sizeof env; env.owner = 1; env.api = &api; env.core = &fake;
    payload(body, 256, 0, 0, 0, 0, 0);
    config.header.bytes = sizeof config; config.header.kind = EP5_CONFIG_KIND_FILM_FX;
    config.header.version = 1; config.payload = body; config.scratch = 0; config.scratch_bytes = 0;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_OK);
    assert(fake.effect.begin(fake.effect.context, 1) == 0);
    assert(ep5_plugin_stop(&env) == EP5_CORE_OK);

    api.capabilities &= ~EP5_CAP_TOKEN_SEED;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_UNSUPPORTED);
    api.capabilities |= EP5_CAP_TOKEN_SEED;
    body[4] = 101;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_INVALID);
    body[4] = 0; body[12] = 1;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_INVALID);
    body[12] = 0; body[5] = 1;
    config.scratch = scratch_words; config.scratch_bytes = 42528;
#ifdef EP5_FILM_PLUGIN_GRAIN_ONLY
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_UNSUPPORTED);
    assert(fake.registrations == 1);
#else
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_OK);
    assert(fake.effect.begin(fake.effect.context, 1) == 1);
    fake.effect.end(fake.effect.context, 1, EP5_CORE_STYLED);
    assert(ep5_plugin_stop(&env) == EP5_CORE_OK);
    assert(fake.registrations == 2);
#endif
}

struct backend_counts {
    struct ep5_image image;
    unsigned encoding, claims, submits, discards;
};
static int claim_frame(void *context, uint32_t token, struct ep5_image *image,
                       unsigned *encoding)
{
    struct backend_counts *c = context;
    (void)token; ++c->claims; *image = c->image; *encoding = c->encoding;
    return 1;
}
static int submit_frame(void *context, uint32_t token, int modified)
{
    struct backend_counts *c = context;
    (void)token; assert(modified == 0 || modified == 1); ++c->submits; return 1;
}
static void discard_frame(void *context, uint32_t token)
{
    struct backend_counts *c = context;
    (void)token; ++c->discards;
}

static void test_core_cancellation_discard_and_reload(void)
{
    struct ep5_photo_core core;
    struct ep5_plugin_env env;
    struct ep5_plugin_runtime_config config;
    struct ep5_frame_backend backend;
    struct backend_counts counts;
    uint8_t body[32], source[512];
    const unsigned width = 16, height = 8;
    const size_t stride = 40;
    ep5_photo_core_init(&core);
    assert(ep5_core_plugin_env(&env, &core, 1) == EP5_CORE_OK);
    payload(body, 256, 100, 0, 0, 0, 0);
    config.header.bytes = sizeof config; config.header.kind = EP5_CONFIG_KIND_FILM_FX;
    config.header.version = 1; config.payload = body; config.scratch = 0; config.scratch_bytes = 0;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_OK);

    memset(&counts, 0, sizeof counts);
    fill_pixels(width, height, stride); memcpy(source, pixel_words, stride * height);
    counts.image.data = (uint8_t *)pixel_words; counts.image.capacity = sizeof pixel_words;
    counts.image.width = width; counts.image.height = height; counts.image.stride = stride;
    counts.encoding = EP5_BT601_FULL_YUYV;
    backend.context = &counts; backend.claim = claim_frame;
    backend.submit = submit_frame; backend.discard = discard_frame;

    uint32_t token = ep5_core_photo_begin(&core, width, height);
    assert(token && ep5_plugin_stop(&env) == EP5_CORE_BUSY);
    assert(ep5_core_photo_wait_failed(&core, token) == EP5_CORE_OK);
    assert(ep5_core_photo_terminated(&core, token) == EP5_CORE_OK);
    assert(ep5_core_photo_ready(&core, token, &backend) == EP5_CORE_IGNORED);
    assert(!counts.claims && !counts.submits && !counts.discards);
    assert(ep5_plugin_stop(&env) == EP5_CORE_OK);

    /* A fresh load/register cycle must work after stop. */
    assert(ep5_core_plugin_env(&env, &core, 2) == EP5_CORE_OK);
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_OK);
    token = ep5_core_photo_begin(&core, width, height);
    assert(token);
    partial_failure = 1;
    assert(ep5_core_photo_ready(&core, token, &backend) == EP5_CORE_DISCARDED);
    partial_failure = 0;
    assert(counts.claims == 1 && counts.submits == 0 && counts.discards == 1);
    assert(memcmp(source, pixel_words, stride * height) != 0);
    assert(ep5_plugin_stop(&env) == EP5_CORE_OK);
}

static void test_spatial_scratch_and_output(void)
{
    struct fake_api_state fake;
    struct ep5_core_api api;
    struct ep5_plugin_env env;
    struct ep5_plugin_runtime_config config;
    struct ep5_photo_pass pass;
    uint8_t body[32], source[2048], first[2048];
    const unsigned width = 32, height = 17;
    const size_t stride = 72;
    memset(&fake, 0, sizeof fake); memset(&api, 0, sizeof api);
    api.bytes = sizeof api; api.abi = EP5_CORE_ABI; api.profile = EP5_PROFILE_E108_18;
    api.capabilities = EP5_CORE_PHOTO | EP5_CAP_CONFIG_CFG01 |
        EP5_CAP_PLATFORM_SCRATCH | EP5_CAP_TOKEN_SEED | EP5_CAP_FRAME_CONTRACT_V1;
    api.photo_register = fake_register; api.photo_unregister = fake_unregister;
    env.bytes = sizeof env; env.owner = 1; env.api = &api; env.core = &fake;
    payload(body, 256, 0, 100, 80, 1, 40);
    config.header.bytes = sizeof config; config.header.kind = EP5_CONFIG_KIND_FILM_FX;
    config.header.version = 1; config.payload = body;
    config.scratch = scratch_words; config.scratch_bytes = 42528;
#ifdef EP5_FILM_PLUGIN_GRAIN_ONLY
    (void)width; (void)height; (void)stride;
    (void)pass; (void)source; (void)first;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_UNSUPPORTED);
    assert(fake.registrations == 0);
    return;
#else
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_OK);

    fill_pixels(width, height, stride); memcpy(source, pixel_words, stride * height);
    memset(&pass, 0, sizeof pass);
    pass.bytes = sizeof pass; pass.token = 11; pass.encoding = EP5_BT601_FULL_YUYV;
    pass.image.data = (uint8_t *)pixel_words; pass.image.capacity = sizeof pixel_words;
    pass.image.width = width; pass.image.height = height; pass.image.stride = stride;
    assert(fake.effect.begin(fake.effect.context, 11) == 1);
    assert(fake.effect.process(fake.effect.context, &pass) == EP5_CORE_STYLED);
    memcpy(first, pixel_words, stride * height);
    assert(memcmp(first, source, stride * height) != 0);
    for (unsigned y = 0; y < height; ++y) {
        for (size_t i = 2u * width; i < stride; ++i)
            assert(first[(size_t)y * stride + i] == source[(size_t)y * stride + i]);
    }
    fake.effect.end(fake.effect.context, 11, EP5_CORE_STYLED);
    memcpy(pixel_words, source, stride * height);
    assert(fake.effect.begin(fake.effect.context, 11) == 1);
    assert(fake.effect.process(fake.effect.context, &pass) == EP5_CORE_STYLED);
    assert(memcmp(first, pixel_words, stride * height) == 0);
    fake.effect.end(fake.effect.context, 11, EP5_CORE_STYLED);

    /* Force the claimed-width query to exceed the allocation. The plugin must
     * reject before writing even though start accepted the 4608-wide budget. */
    memcpy(pixel_words, source, stride * height);
    force_scratch_short = 1;
    assert(fake.effect.begin(fake.effect.context, 12) == 1);
    assert(fake.effect.process(fake.effect.context, &pass) == EP5_CORE_INVALID);
    assert(memcmp(source, pixel_words, stride * height) == 0);
    fake.effect.end(fake.effect.context, 12, EP5_CORE_INVALID);
    force_scratch_short = 0;
    assert(ep5_plugin_stop(&env) == EP5_CORE_OK);

    /* Maximum-width start preflight: one byte short must not publish. */
    payload(body, 256, 0, 1, 0, 0, 0);
    config.scratch_bytes = 41471;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_INVALID);
    assert(fake.registrations == 1);
    config.scratch_bytes = 41472;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_OK);
    assert(ep5_plugin_stop(&env) == EP5_CORE_OK);

    payload(body, 256, 0, 100, 100, 2, 100);
    config.scratch_bytes = 42527;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_INVALID);
    config.scratch_bytes = 42528;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_OK);
    assert(ep5_plugin_stop(&env) == EP5_CORE_OK);

    /* Allocation failure and frame/scratch overlap fail before writing. */
    config.scratch = 0;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_INVALID);
    config.scratch = scratch_words;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_OK);
    uint8_t *overlap_frame = (uint8_t *)scratch_words + 8;
    memcpy(overlap_frame, source, stride * height);
    pass.image.data = overlap_frame;
    pass.image.capacity = sizeof scratch_words - 8;
    assert(fake.effect.begin(fake.effect.context, 12) == 1);
    pass.token = 12;
    assert(fake.effect.process(fake.effect.context, &pass) == EP5_CORE_INVALID);
    assert(memcmp(source, overlap_frame, stride * height) == 0);
    fake.effect.end(fake.effect.context, 12, EP5_CORE_INVALID);
    assert(ep5_plugin_stop(&env) == EP5_CORE_OK);

    /* amount_q8=0 bypasses even explicitly populated spatial controls. */
    payload(body, 0, 100, 100, 100, 0, 100);
    config.scratch = scratch_words;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_OK);
    assert(fake.effect.begin(fake.effect.context, 13) == 0);
    assert(ep5_plugin_stop(&env) == EP5_CORE_OK);
#endif
}

static void test_stop_failure_retains_registration(void)
{
    struct fake_api_state fake;
    struct ep5_core_api api;
    struct ep5_plugin_env env;
    struct ep5_plugin_runtime_config config;
    uint8_t body[32];
    memset(&fake, 0, sizeof fake); memset(&api, 0, sizeof api);
    api.bytes = sizeof api; api.abi = EP5_CORE_ABI; api.profile = EP5_PROFILE_E108_18;
    api.capabilities = EP5_CORE_PHOTO | EP5_CAP_CONFIG_CFG01 |
        EP5_CAP_PLATFORM_SCRATCH | EP5_CAP_TOKEN_SEED | EP5_CAP_FRAME_CONTRACT_V1;
    api.photo_register = fake_register; api.photo_unregister = fake_unregister;
    env.bytes = sizeof env; env.owner = 1; env.api = &api; env.core = &fake;
    payload(body, 256, 50, 0, 0, 0, 0);
    config.header.bytes = sizeof config; config.header.kind = EP5_CONFIG_KIND_FILM_FX;
    config.header.version = 1; config.payload = body; config.scratch = 0; config.scratch_bytes = 0;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_OK);
    assert(fake.effect.begin(fake.effect.context, 9) == 1);
    assert(ep5_plugin_stop(&env) == EP5_CORE_BUSY && fake.unregistrations == 0);
    fake.effect.end(fake.effect.context, 9, EP5_CORE_STYLED);
    fake.fail_unregister = 1;
    assert(ep5_plugin_stop(&env) == EP5_CORE_FAILED && fake.unregistrations == 1);
    assert(ep5_plugin_stop(&env) == EP5_CORE_OK && fake.unregistrations == 2);
    env.owner = 2;
    assert(ep5_plugin_start(&env, &config) == EP5_CORE_OK && fake.registrations == 2);
    assert(ep5_plugin_stop(&env) == EP5_CORE_OK);
}

int main(void)
{
    test_grain_determinism();
    test_all_off_and_validation();
    test_core_cancellation_discard_and_reload();
    test_spatial_scratch_and_output();
    test_stop_failure_retains_registration();
    puts("film plugin host contract: ok");
    return 0;
}
'''


@unittest.skipUnless((WINDOWS and shutil.which("wsl.exe")) or
                     (sys.platform.startswith("linux") and shutil.which("cc")),
                     "requires Linux cc or WSL with cc")
class FilmPluginHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        source = Path(temp.name) / "film_plugin_contract.c"
        source.write_text(PROGRAM, encoding="utf-8")
        exe = str(Path(temp.name) / "film-plugin-contract")
        prefix = []
        if WINDOWS:
            prefix = ["wsl.exe", "--cd", str(ROOT), "-e"]
            def wslpath(path):
                result = subprocess.run([*prefix, "wslpath", "-a", str(path)],
                                        capture_output=True, check=True, timeout=30)
                return result.stdout.decode("utf-8").strip()
            exe = wslpath(exe)
            source_arg = wslpath(source)
        else:
            source_arg = str(source)
        compiled = subprocess.run(
            [*prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Werror",
             "-fno-pie", "-no-pie", "-Ifirmware/core", "-Ifirmware",
             source_arg, "plugins/film/plugin.c", "firmware/film_fx.c",
             "firmware/film.c", "firmware/lut.c", "firmware/core/photo_core.c",
             "firmware/core/camera_ui_service.c",
             "firmware/core/runtime.c", "-Wl,--wrap=ep5_film_fx_apply",
             "-Wl,--wrap=ep5_film_fx_scratch_bytes", "-o", exe],
            cwd=ROOT, capture_output=True, timeout=90)
        if compiled.returncode:
            raise RuntimeError(compiled.stderr.decode("utf-8", errors="replace"))
        cls.prefix, cls.exe = prefix, exe
        grain_exe = str(Path(temp.name) / "film-grain-contract")
        if WINDOWS:
            grain_exe = wslpath(grain_exe)
        grain_compiled = subprocess.run(
            [*prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Werror",
             "-DEP5_FILM_PLUGIN_GRAIN_ONLY", "-DEP5_FILM_FX_GRAIN_ONLY",
             "-fno-pie", "-no-pie", "-Ifirmware/core", "-Ifirmware",
             source_arg, "plugins/film/plugin.c", "firmware/film_fx.c",
             "firmware/film.c", "firmware/lut.c", "firmware/core/photo_core.c",
             "firmware/core/camera_ui_service.c",
             "firmware/core/runtime.c",
             "-Wl,--wrap=ep5_film_fx_apply",
             "-Wl,--wrap=ep5_film_fx_scratch_bytes", "-o", grain_exe],
            cwd=ROOT, capture_output=True, timeout=90)
        if grain_compiled.returncode:
            raise RuntimeError(grain_compiled.stderr.decode("utf-8", errors="replace"))
        cls.grain_exe = grain_exe

    def test_host_lifecycle_and_failure_contract(self):
        result = subprocess.run([*self.prefix, self.exe], cwd=ROOT,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
        self.assertIn(b"film plugin host contract: ok", result.stdout)

    def test_grain_variant_rejects_spatial_and_keeps_lifecycle(self):
        result = subprocess.run([*self.prefix, self.grain_exe], cwd=ROOT,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
        self.assertIn(b"film plugin host contract: ok", result.stdout)

    @unittest.skipUnless(sys.platform.startswith("linux") and
                         (ROOT / "toolchains/mn103/bin/mn10300-elf-gcc").exists(),
                         "requires the pinned MN103 cross-toolchain")
    def test_e5p1_variants_and_arena_limit(self):
        from plugins.film.build_variant import build_variant
        with tempfile.TemporaryDirectory() as tmp:
            grain = build_variant("grain", Path(tmp) / "FILM_GRAIN.ep5p")
            repeat = build_variant("grain", Path(tmp) / "FILM_GRAIN_REPEAT.ep5p")
            full = build_variant("full", Path(tmp) / "FILM_FULL_FUTURE.ep5p")
            self.assertEqual(grain["sha256"], repeat["sha256"])
            self.assertLessEqual(grain["package_bytes"], 3072)
            self.assertTrue(grain["deployable"])
            self.assertGreater(full["package_bytes"], 3072)
            self.assertFalse(full["deployable"])
            self.assertEqual(full["status"], "non-deployable/future")
            for manifest in (grain, full):
                self.assertEqual(manifest["abi"], 1)
                self.assertEqual(manifest["isa"], 89)
                self.assertTrue(manifest["plain_mn103_instruction_set"])
                self.assertFalse(manifest["physical_camera_test"])

    @unittest.skipUnless(sys.platform.startswith("linux") and
                         (ROOT / "toolchains/mn103/bin/mn10300-elf-gcc").exists() and
                         (ROOT / "external/em10-fw/emu/cpu.c").exists(),
                         "requires the pinned MN103 toolchain and CPU emulator")
    def test_target_load_stop_reload_in_3k_arena(self):
        from plugins.film.verify_target import verify_target
        with tempfile.TemporaryDirectory() as tmp:
            report = verify_target(Path(tmp))
            self.assertEqual(len(report["cases"]), 6)
            self.assertLessEqual(report["grain"]["package_bytes"], 3072)
            self.assertFalse(report["physical_camera_test"])
            for case in report["cases"]:
                self.assertEqual(case["result"], 0)
                if case["name"] == "grain_load_reload":
                    self.assertEqual(case["plugin_starts"], 2)
                    self.assertEqual(case["plugin_stops"], 2)
                    self.assertEqual(case["owner_changed"], 1)


if __name__ == "__main__":
    unittest.main()
