import ctypes as C
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

from tools.compile_lut import warm_negative

ROOT = Path(__file__).resolve().parents[1]
U8 = C.POINTER(C.c_uint8)
U16 = C.POINTER(C.c_uint16)


class Image(C.Structure):
    _fields_ = [("data", U8), ("capacity", C.c_size_t), ("width", C.c_uint32),
                ("height", C.c_uint32), ("stride", C.c_size_t)]


class Pass(C.Structure):
    _fields_ = [("bytes", C.c_uint32), ("token", C.c_uint32), ("image", Image),
                ("encoding", C.c_uint32)]


class Effect(C.Structure):
    _fields_ = [("bytes", C.c_uint32), ("formats", C.c_uint32), ("flags", C.c_uint32),
                ("context", C.c_void_p), ("begin", C.c_void_p), ("process", C.c_void_p),
                ("end", C.c_void_p)]


BEGIN = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_uint32)
PROCESS = C.CFUNCTYPE(C.c_int, C.c_void_p, C.POINTER(Pass))
END = C.CFUNCTYPE(None, C.c_void_p, C.c_uint32, C.c_int)


class API(C.Structure):
    _fields_ = [("bytes", C.c_uint32), ("abi", C.c_uint32), ("profile", C.c_uint32),
                ("capabilities", C.c_uint32),
                ("photo_register", C.CFUNCTYPE(C.c_int, C.POINTER(C.c_void_p), C.POINTER(Effect))),
                ("photo_unregister", C.CFUNCTYPE(C.c_int, C.POINTER(C.c_void_p)))]


class Env(C.Structure):
    _fields_ = [("bytes", C.c_uint32), ("owner", C.c_uint32), ("api", C.POINTER(API)),
                ("core", C.c_void_p)]


class Config(C.Structure):
    _fields_ = [("bytes", C.c_uint32), ("table", U16), ("values", C.c_uint32),
                ("amount", C.c_uint32)]


REGISTER = C.CFUNCTYPE(C.c_int, C.POINTER(C.c_void_p), C.POINTER(Effect))
UNREGISTER = C.CFUNCTYPE(C.c_int, C.POINTER(C.c_void_p))


@unittest.skipUnless(shutil.which("cc"), "requires host C compiler")
class LutPluginContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        so = Path(cls.temp.name) / "lut-plugin.so"
        subprocess.run(["cc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                        "-I", str(ROOT / "firmware"), "-I", str(ROOT / "firmware/core"),
                        str(ROOT / "plugins/lut/plugin.c"), str(ROOT / "firmware/film.c"),
                        str(ROOT / "firmware/lut.c"), "-o", str(so)], check=True)
        cls.lib = C.CDLL(str(so))
        cls.lib.ep5_plugin_start.argtypes = [C.POINTER(Env), C.c_void_p]
        cls.lib.ep5_plugin_start.restype = C.c_int
        cls.lib.ep5_plugin_stop.argtypes = [C.POINTER(Env)]
        cls.lib.ep5_plugin_stop.restype = C.c_int
        cls.raw = warm_negative()
        cls.table = (C.c_uint16 * (len(cls.raw) // 2)).from_buffer_copy(cls.raw)
        cls.register_calls = 0
        cls.unregister_calls = 0
        cls.register_result = 0
        cls.unregister_result = 0
        cls.effect = Effect()

        @REGISTER
        def register(env, effect):
            cls.register_calls += 1
            # The registration argument is local to ep5_plugin_start.
            # Mirror the registry and retain the descriptor by value.
            cls.effect = Effect.from_buffer_copy(effect.contents)
            return cls.register_result

        @UNREGISTER
        def unregister(env):
            cls.unregister_calls += 1
            return cls.unregister_result

        cls.register_callback = register
        cls.unregister_callback = unregister

    def setUp(self):
        type(self).register_calls = type(self).unregister_calls = 0
        type(self).register_result = type(self).unregister_result = 0
        type(self).effect = Effect()
        self.api = API(C.sizeof(API), 1, 0x45108180, 0x11,
                       self.register_callback, self.unregister_callback)
        self.env = Env(C.sizeof(Env), 7, C.pointer(self.api), C.c_void_p(0x1234))
        self.config = Config(C.sizeof(Config), self.table, 14739, 256)
        self.registered = False

    def tearDown(self):
        if self.registered:
            self.unregister_result = 0
            self.assertEqual(self.lib.ep5_plugin_stop(C.byref(self.env)), 0)

    def start(self):
        result = self.lib.ep5_plugin_start(C.byref(self.env), C.byref(self.config))
        if result == 0:
            self.registered = True
            self.begin_fn = BEGIN(self.effect.begin)
            self.process_fn = PROCESS(self.effect.process)
            self.end_fn = END(self.effect.end)
        return result

    def test_required_capabilities_and_forward_compatible_offered_bits(self):
        for capabilities in (0, 1, 0x10):
            with self.subTest(capabilities=capabilities):
                self.api.capabilities = capabilities
                self.assertEqual(self.start(), -5)  # UNSUPPORTED, before registration
        self.assertEqual(self.register_calls, 0)
        self.api.capabilities = 0x11
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.api.capabilities & 0x11, 0x11)
        self.assertEqual(self.effect.formats, 1)
        self.assertEqual(self.effect.flags, 0)

    def test_legacy_config_does_not_require_cfg01_or_scratch(self):
        # CFG01 is Film-only. Offering it must not change legacy interpretation,
        # and lacking it must not reject an EP5LUT01 configuration.
        self.api.capabilities = 0x11
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.lib.ep5_plugin_stop(C.byref(self.env)), 0)
        self.registered = False
        self.config.values = 107811
        table33 = (C.c_uint16 * 107811)()  # keep the full immutable asset alive
        self.config.table = table33
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.lib.ep5_plugin_stop(C.byref(self.env)), 0)
        self.registered = False
        self.api.capabilities = 0x80000013
        self.config.values = 14739
        self.config.table = self.table
        self.assertEqual(self.start(), 0)

    def test_unknown_abi_profile_and_config_are_rejected_before_registration(self):
        for field, value, expected in (("abi", 2, -5), ("profile", 0, -5)):
            original = getattr(self.api, field)
            setattr(self.api, field, value)
            self.assertEqual(self.start(), expected)
            setattr(self.api, field, original)
        configs = [None, Config(0, self.table, 14739, 256),
                   Config(64, self.table, 14739, 256),  # unsupported runtime wrapper shape
                   Config(C.sizeof(Config), None, 14739, 256),
                   Config(C.sizeof(Config), C.cast(C.c_void_p(C.addressof(self.table) + 1), U16), 14739, 256),
                   Config(C.sizeof(Config), self.table, 14739, 257),
                   Config(C.sizeof(Config), self.table, 1, 256)]
        self.api.capabilities = 0x13  # even CFG01 offered: no guessed LUT migration
        for config in configs:
            with self.subTest(config=bool(config)):
                result = self.lib.ep5_plugin_start(C.byref(self.env),
                                                   C.byref(config) if config is not None else None)
                self.assertEqual(result, -1)
        self.assertEqual(self.register_calls, 0)

    def test_bad_env_api_and_duplicate_start_do_not_register(self):
        for field, value in (("bytes", 0), ("api", None)):
            env = Env(C.sizeof(Env), 7, C.pointer(self.api), C.c_void_p(0x1234))
            setattr(env, field, value)
            self.assertEqual(self.lib.ep5_plugin_start(C.byref(env), C.byref(self.config)), -1)
        original = self.api.bytes
        self.api.bytes = 0
        self.assertEqual(self.start(), -1)
        self.api.bytes = original
        self.api.photo_register = REGISTER()
        self.assertEqual(self.start(), -1)
        self.api.photo_register = self.register_callback
        self.assertEqual(self.register_calls, 0)
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.start(), -1)
        self.assertEqual(self.register_calls, 1)

    def test_registration_failure_is_not_partially_registered(self):
        type(self).register_result = -6
        self.assertEqual(self.start(), -6)
        self.registered = False
        self.assertEqual(self.lib.ep5_plugin_stop(C.byref(self.env)), -1)
        self.assertEqual(self.unregister_calls, 0)
        type(self).register_result = 0
        self.assertEqual(self.start(), 0)

    def test_compiled_cube_rgb8_stride_and_capacity(self):
        from ep5studio.cube import compile_rgb17, parse_cube

        render = self.lib.ep5_lut_rgb8
        render.argtypes = [U8, C.c_size_t, C.c_uint32, C.c_uint32, C.c_size_t, U16, C.c_size_t]
        render.restype = C.c_int
        for order in ((0, 1, 2), (2, 0, 1)):
            rows = [" ".join(str((i >> bit) & 1) for bit in order) for i in range(8)]
            raw = compile_rgb17(parse_cube("LUT_3D_SIZE 2\n" + "\n".join(rows)))
            table = (C.c_uint16 * (len(raw) // 2)).from_buffer_copy(raw)
            source = bytes((i * 53 + 7) % 256 for i in range(3 * 256))
            buf = (C.c_uint8 * len(source)).from_buffer_copy(source)
            # 64 rows, three RGB pixels and three sentinel bytes per row.
            self.assertEqual(render(buf, len(buf)-4, 3, 64, 12, table, len(table)), -1)
            self.assertEqual(render(buf, len(buf), 3, 64, 8, table, len(table)), -1)
            self.assertEqual(bytes(buf), source)
            self.assertEqual(render(buf, len(buf)-3, 3, 64, 12, table, len(table)), 0)
            expected = bytearray(source)
            for row in range(64):
                for x in range(3):
                    start = row * 12 + x * 3
                    expected[start:start+3] = bytes(source[start+c] for c in order)
            self.assertEqual(bytes(buf), expected)

    def test_bypass_lifecycle_wrong_pass_and_stop_ownership(self):
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.begin_fn(None, 0), -1)
        self.assertEqual(self.begin_fn(None, 42), 1)
        self.assertEqual(self.begin_fn(None, 43), -2)
        self.assertEqual(self.lib.ep5_plugin_stop(C.byref(self.env)), -2)
        pixels = (C.c_uint8 * 8)(80, 128, 100, 128, 90, 128, 150, 128)
        image = Image(pixels, 8, 4, 1, 8)
        for bad in (Pass(0, 42, image, 1), Pass(C.sizeof(Pass), 43, image, 1),
                    Pass(C.sizeof(Pass), 42, image, 99)):
            self.assertEqual(self.process_fn(None, C.byref(bad)), -1)
        good = Pass(C.sizeof(Pass), 42, image, 1)
        self.assertEqual(self.process_fn(None, C.byref(good)), 1)
        self.assertNotEqual(bytes(pixels), bytes([80, 128, 100, 128, 90, 128, 150, 128]))
        self.end_fn(None, 42, 1)
        self.assertEqual(self.begin_fn(None, 44), 1)
        self.end_fn(None, 44, 1)
        self.assertEqual(self.lib.ep5_plugin_stop(C.byref(self.env)), 0)
        self.registered = False
        self.config.amount = 0
        self.assertEqual(self.start(), 0)
        self.assertEqual(self.begin_fn(None, 45), 0)

    def test_unregister_failure_keeps_registration_and_allows_retry(self):
        self.assertEqual(self.start(), 0)
        type(self).unregister_result = -2
        self.assertEqual(self.lib.ep5_plugin_stop(C.byref(self.env)), -2)
        self.assertEqual(self.lib.ep5_plugin_stop(C.byref(self.env)), -2)
        type(self).unregister_result = 0
        self.assertEqual(self.lib.ep5_plugin_stop(C.byref(self.env)), 0)
        self.registered = False
        stale = Env(C.sizeof(Env), 8, C.pointer(self.api), C.c_void_p(0x1234))
        self.assertEqual(self.lib.ep5_plugin_stop(C.byref(stale)), -1)

    @unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("nm"),
                         "requires Linux nm for exported-symbol audit")
    def test_no_new_exported_kernel_symbols(self):
        output = subprocess.check_output(["nm", "-D", "--defined-only", self.lib._name], text=True)
        names = {line.split()[-1] for line in output.splitlines() if line.split()} - {"_init", "_fini"}
        self.assertEqual(names, {"ep5_plugin_start", "ep5_plugin_stop", "ep5_film_layout",
                                 "ep5_image_valid", "ep5_image_from_desc", "ep5_film_apply",
                                 "ep5_lut_sample16", "ep5_lut33_sample16", "ep5_lut_rgb8"})


@unittest.skipUnless(sys.platform.startswith("linux") and
                     (ROOT / "toolchains/mn103/bin/mn10300-elf-gcc").exists(),
                     "requires local MN103 GCC")
class LutPluginManifestTests(unittest.TestCase):
    def test_manifest_freezes_abi_profile_and_isa(self):
        from tools.build_plugin import build_plugin

        with tempfile.TemporaryDirectory() as tmp:
            report = build_plugin(ROOT / "plugins/lut/plugin.c", Path(tmp) / "lut.ep5p",
                                  [ROOT / "firmware/film.c", ROOT / "firmware/lut.c"])
        self.assertEqual((report["abi"], report["profile"], report["isa"]), (1, 0x45108180, 89))
        self.assertGreaterEqual(report["reloc_count"], 2)
        self.assertFalse(report["physical_camera_test"])


if __name__ == "__main__":
    unittest.main()
