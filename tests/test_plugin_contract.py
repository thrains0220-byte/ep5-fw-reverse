"""Host checks for the additive EP5 plugin ABI v1 contract."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
HOST = r'''
#include <assert.h>
#include <stddef.h>
#include "plugin_api.h"
#include "photo_core.h"

static int process(void *context, const struct ep5_photo_pass *pass)
{ (void)context; (void)pass; return EP5_CORE_OK; }

int main(void)
{
    assert(EP5_CORE_ABI == 1u);
    assert(EP5_PROFILE_E108_18 == 0x45108180u);
    assert(EP5_CORE_PHOTO == 1u);
    assert(EP5_CAP_CONFIG_CFG01 == 0x2u);
    assert(EP5_CAP_PLATFORM_SCRATCH == 0x4u);
    assert(EP5_CAP_TOKEN_SEED == 0x8u);
    assert(EP5_CAP_FRAME_CONTRACT_V1 == 0x10u);
    assert(EP5_CORE_OK == 0 && EP5_CORE_STYLED == 1 && EP5_CORE_IGNORED == 2);
    assert(EP5_CORE_INVALID == -1 && EP5_CORE_BUSY == -2 && EP5_CORE_FAILED == -3);
    assert(EP5_CORE_DISCARDED == -4 && EP5_CORE_UNSUPPORTED == -5);
    assert(EP5_CORE_NO_MEMORY == -6 && EP5_CORE_CANCELLED == -7);
    assert(offsetof(struct ep5_photo_pass, token) == 4u);
    assert(offsetof(struct ep5_photo_pass, image) == 8u);
    assert(offsetof(struct ep5_photo_effect, formats) == 4u);
    assert(offsetof(struct ep5_photo_effect, flags) == 8u);
    assert(offsetof(struct ep5_core_api, capabilities) == 12u);
    assert(offsetof(struct ep5_plugin_env, owner) == 4u);

    struct ep5_photo_core core;
    struct ep5_plugin_env env;
    struct ep5_photo_effect effect = {sizeof effect, EP5_PHOTO_PACKED422, 0, 0, 0, process, 0};
    ep5_photo_core_init(&core);
    assert(ep5_core_plugin_env(&env, &core, 1) == EP5_CORE_OK);
    assert(env.api->photo_register(&env, &effect) == EP5_CORE_OK);
    assert(env.api->photo_unregister(&env) == EP5_CORE_OK);

    ep5_photo_core_init(&core);
    assert(ep5_core_plugin_env(&env, &core, 1) == EP5_CORE_OK);
    effect.formats = 2;
    assert(env.api->photo_register(&env, &effect) == EP5_CORE_INVALID);
    effect.formats = EP5_PHOTO_PACKED422;
    effect.flags = 2;
    assert(env.api->photo_register(&env, &effect) == EP5_CORE_INVALID);
    return 0;
}
'''


@unittest.skipUnless((WINDOWS and shutil.which("wsl.exe")) or
                     (sys.platform.startswith("linux") and shutil.which("cc")),
                     "requires Linux cc or WSL with cc")
class PluginContractHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        source = Path(temp.name) / "plugin_contract_host.c"
        source.write_text(HOST, encoding="utf-8")
        exe = str(Path(temp.name) / "plugin-contract-host")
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

    def test_additive_constants_layout_and_unknown_format_flags(self):
        result = subprocess.run([*self.prefix, self.exe], cwd=ROOT,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))


@unittest.skipUnless(sys.platform.startswith("linux") and
                     (ROOT / "toolchains/mn103/bin/mn10300-elf-gcc").exists(),
                     "requires the local Linux MN103 GCC")
class PluginContractTargetTests(unittest.TestCase):
    def test_target_pointer_width_and_offsets(self):
        compiler = ROOT / "toolchains/mn103/bin/mn10300-elf-gcc"
        # This toolchain ships no newlib target headers, so GCC's own hosted
        # `stdint.h` would fail on `#include_next <stdint.h>`. The assertions are
        # compile-time layout checks, so freestanding is the correct mode here
        # and matches every other target compile in this repository.
        result = subprocess.run(
            [str(compiler), "-std=c99", "-Wall", "-Wextra", "-Werror", "-fsyntax-only",
             "-ffreestanding", "-fno-builtin", "-Ifirmware/core",
             "tests/fixtures/plugin_abi_target.c"],
            cwd=ROOT, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
