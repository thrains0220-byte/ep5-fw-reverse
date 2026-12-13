"""Host tests for the EP5 plugin ABI v1 frame and ownership contract."""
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
#include "plugin_config.h"

static uint32_t pixels[8];
static unsigned calls[4];

struct backend_context {
    struct ep5_photo_core *core;
    const struct ep5_frame_backend *backend;
    struct ep5_image image;
    unsigned encoding;
    int claim_result, submit_result, process_result, reenter;
    unsigned flags;
    void *scratch;
    size_t scratch_bytes;
};

static int overlap_claim(void *context, uint32_t token,
                         struct ep5_image *image, unsigned *encoding)
{
    struct backend_context *c = context;
    ++calls[0];
    if (c->reenter)
        assert(ep5_core_photo_ready(c->core, token, c->backend) == EP5_CORE_IGNORED);
    if (c->flags & 1u) {
        size_t span = (size_t)(c->image.height - 1u) * c->image.stride +
                      (size_t)c->image.width * 2u;
        if (ep5_region_overlap((uintptr_t)c->image.data, span,
                               (uintptr_t)c->scratch, c->scratch_bytes))
            return 0;
    }
    *image = c->image;
    *encoding = c->encoding;
    return c->claim_result;
}

static int submit_frame(void *context, uint32_t token, int modified)
{
    struct backend_context *c = context;
    (void)token;
    ++calls[1];
    assert(modified == 0 || modified == 1);
    return c->submit_result;
}

static void discard_frame(void *context, uint32_t token)
{
    (void)context;
    (void)token;
    ++calls[2];
}

static int process_frame(void *context, const struct ep5_photo_pass *pass)
{
    struct backend_context *c = context;
    ++calls[3];
    assert(pass->bytes == sizeof *pass);
    if (c->process_result == EP5_CORE_STYLED) pass->image.data[0] ^= 1u;
    return c->process_result;
}

static void setup_backend(struct backend_context *c, struct ep5_photo_core *core,
                          const struct ep5_frame_backend *backend)
{
    c->core = core;
    c->backend = backend;
}

static void reset_context(struct backend_context *c)
{
    memset(c, 0, sizeof *c);
    c->image.data = (uint8_t *)pixels;
    c->image.capacity = sizeof pixels;
    c->image.width = 4;
    c->image.height = 4;
    c->image.stride = 8;
    c->encoding = EP5_BT601_FULL_YUYV;
    c->claim_result = 1;
    c->submit_result = 1;
    c->process_result = EP5_CORE_STYLED;
}

static int run_case(struct backend_context *c, unsigned flags)
{
    struct ep5_photo_core core;
    struct ep5_plugin_env env;
    struct ep5_photo_effect effect;
    struct ep5_frame_backend backend;
    memset(&core, 0, sizeof core);
    memset(&effect, 0, sizeof effect);
    ep5_photo_core_init(&core);
    assert(ep5_core_plugin_env(&env, &core, 1) == EP5_CORE_OK);
    effect.bytes = sizeof effect;
    effect.formats = EP5_PHOTO_PACKED422;
    effect.flags = flags;
    effect.context = c;
    c->flags = flags;
    effect.process = process_frame;
    assert(env.api->photo_register(&env, &effect) == EP5_CORE_OK);
    backend.context = c;
    backend.claim = overlap_claim;
    backend.submit = submit_frame;
    backend.discard = discard_frame;
    setup_backend(c, &core, &backend);
    uint32_t token = ep5_core_photo_begin(&core, 4, 4);
    assert(token);
    return ep5_core_photo_ready(&core, token, &backend);
}

int main(void)
{
    struct ep5_image image = {(uint8_t *)pixels, sizeof pixels, 4, 4, 8};
    assert(ep5_image_contract_valid(&image));
    assert(ep5_photo_frame_valid(&image, EP5_BT601_FULL_YUYV, 4, 4));
    assert(ep5_photo_frame_valid(&image, EP5_BT601_FULL_UYVY, 4, 4));
    assert(ep5_photo_frame_valid(&image, EP5_BT601_FULL_YVYU, 4, 4));
    assert(ep5_photo_frame_valid(&image, EP5_BT601_FULL_VYUY, 4, 4));
    assert(!ep5_photo_frame_valid(&image, 99, 4, 4));
    image.stride = 9;
    image.capacity = 35;
    assert(ep5_image_contract_valid(&image));
    image.data = (uint8_t *)pixels + 1;
    assert(!ep5_image_contract_valid(&image));
    image.data = (uint8_t *)pixels;
    image.width = 3;
    assert(!ep5_image_contract_valid(&image));
    image.width = 4;
    image.height = 0;
    assert(!ep5_image_contract_valid(&image));
    image.height = 4;
    image.stride = 7;
    assert(!ep5_image_contract_valid(&image));
    image.stride = 8;
    image.capacity = 31;
    assert(!ep5_image_contract_valid(&image));
    image.capacity = sizeof pixels;
    image.width = 0x80000000u;
    image.height = 2;
    image.stride = 0;
    assert(!ep5_image_contract_valid(&image));

    const unsigned encodings[] = {EP5_BT601_FULL_YUYV, EP5_BT601_FULL_UYVY,
                                  EP5_BT601_FULL_YVYU, EP5_BT601_FULL_VYUY};
    struct backend_context c;
    for (unsigned i = 0; i < 4; ++i) {
        memset(calls, 0, sizeof calls);
        reset_context(&c);
        c.encoding = encodings[i];
        int result = run_case(&c, 0);
        assert(result == EP5_CORE_STYLED && calls[0] == 1 && calls[1] == 1 &&
               calls[2] == 0 && calls[3] == 1);
    }

    memset(calls, 0, sizeof calls);
    reset_context(&c);
    c.encoding = 99;
    assert(run_case(&c, 0) == EP5_CORE_OK && calls[3] == 0 && calls[1] == 1);

    memset(calls, 0, sizeof calls);
    reset_context(&c);
    c.reenter = 1;
    assert(run_case(&c, 0) == EP5_CORE_STYLED && calls[0] == 1 && calls[3] == 1);

    memset(calls, 0, sizeof calls);
    reset_context(&c);
    c.submit_result = 0;
    assert(run_case(&c, 0) == EP5_CORE_DISCARDED && calls[1] == 1 && calls[2] == 1);

    memset(calls, 0, sizeof calls);
    reset_context(&c);
    c.process_result = EP5_CORE_FAILED;
    assert(run_case(&c, 0) == EP5_CORE_DISCARDED && calls[1] == 0 && calls[2] == 1);

    memset(calls, 0, sizeof calls);
    reset_context(&c);
    c.process_result = EP5_CORE_STYLED;
    assert(run_case(&c, EP5_EFFECT_READ_ONLY) == EP5_CORE_DISCARDED &&
           calls[1] == 0 && calls[2] == 1);

    memset(calls, 0, sizeof calls);
    reset_context(&c);
    c.claim_result = 0;
    assert(run_case(&c, 0) == EP5_CORE_FAILED && calls[1] == 0 && calls[2] == 0);

    memset(calls, 0, sizeof calls);
    reset_context(&c);
    c.scratch = (uint8_t *)pixels + 16;
    c.scratch_bytes = 16;
    assert(run_case(&c, 1u) == EP5_CORE_FAILED && calls[1] == 0 && calls[2] == 0);

    memset(calls, 0, sizeof calls);
    reset_context(&c);
    c.image.data = (uint8_t *)pixels + 1;
    assert(run_case(&c, 0) == EP5_CORE_DISCARDED && calls[3] == 0 &&
           calls[1] == 0 && calls[2] == 1);

    memset(calls, 0, sizeof calls);
    reset_context(&c);
    c.image.capacity = 31;
    assert(run_case(&c, 0) == EP5_CORE_DISCARDED && calls[3] == 0 && calls[2] == 1);

    memset(calls, 0, sizeof calls);
    reset_context(&c);
    c.image.stride = 7;
    assert(run_case(&c, 0) == EP5_CORE_DISCARDED && calls[3] == 0 && calls[2] == 1);
    return 0;
}
'''


@unittest.skipUnless((WINDOWS and shutil.which("wsl.exe")) or
                     (sys.platform.startswith("linux") and shutil.which("cc")),
                     "requires Linux cc or WSL with cc")
class PhotoCoreContractHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        source = Path(temp.name) / "photo_core_contract.c"
        source.write_text(PROGRAM, encoding="utf-8")
        exe = str(Path(temp.name) / "photo-core-contract")
        cls.prefix = []
        if WINDOWS:
            cls.prefix = ["wsl.exe", "--cd", str(ROOT), "-e"]
            probe = subprocess.run([*cls.prefix, "wslpath", "-a", exe],
                                   capture_output=True, check=True, timeout=30)
            exe = probe.stdout.decode("utf-8").strip()
            source_arg = subprocess.run(
                [*cls.prefix, "wslpath", "-a", str(source)],
                capture_output=True, check=True, timeout=30).stdout.decode("utf-8").strip()
        else:
            source_arg = str(source)
        compiled = subprocess.run(
            [*cls.prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Werror",
             "-ffreestanding", "-fno-builtin", "-fno-pie", "-no-pie", "-Ifirmware/core",
             source_arg, "firmware/core/photo_core.c", "firmware/core/camera_ui_service.c",
             "firmware/core/runtime.c", "firmware/film.c", "firmware/lut.c", "-o", exe],
            cwd=ROOT, capture_output=True, timeout=90)
        if compiled.returncode:
            raise RuntimeError(compiled.stderr.decode("utf-8", errors="replace"))
        cls.exe = exe

    def test_frame_geometry_encoding_reentry_and_submit_ownership(self):
        result = subprocess.run([*self.prefix, self.exe], cwd=ROOT,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))


if __name__ == "__main__":
    unittest.main()
