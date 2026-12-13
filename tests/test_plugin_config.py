"""Host contract tests for EP5CFG01 parsing and region overlap guards."""
import ctypes
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = r'''
#include <stddef.h>
#include <stdint.h>
#include "plugin_config.h"
int test_parse(const uint8_t *data, size_t bytes, uint32_t *scratch)
{
    struct ep5_cfg01_header header;
    const uint8_t *payload = 0;
    int result = ep5_cfg01_parse(data, bytes, &header, &payload);
    if (result == EP5_CORE_OK) *scratch = header.scratch_bytes;
    return result;
}
int test_overlap(uintptr_t a, size_t n, uintptr_t b, size_t m)
{
    return ep5_region_overlap(a, n, b, m);
}
'''


def config_bytes(*, magic=b"EP5CFG01", version=1, kind=1, header_bytes=36,
                 payload_bytes=32, scratch=0, reserved=0, amount=256,
                 grain=0, halation=0, bloom=0, tint=0, clarity=0,
                 seed_policy=0, payload_reserved0=b"\0\0\0",
                 payload_reserved1=b"\0" * 16):
    payload = bytearray(32)
    struct.pack_into("<I", payload, 0, amount)
    payload[4:9] = bytes((grain, halation, bloom, tint, clarity))
    payload[9:12] = payload_reserved0
    struct.pack_into("<I", payload, 12, seed_policy)
    payload[16:32] = payload_reserved1
    header = bytearray(36)
    header[:8] = magic
    struct.pack_into("<HH", header, 8, version, kind)
    struct.pack_into("<IIII", header, 12, header_bytes, payload_bytes, scratch, reserved)
    struct.pack_into("<I", header, 28, zlib.crc32(payload))
    struct.pack_into("<I", header, 32, zlib.crc32(header[:32]))
    return bytes(header + payload)


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("cc"),
                     "requires Linux cc")
class PluginConfigHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        source = Path(temp.name) / "plugin_config_wrapper.c"
        source.write_text(WRAPPER, encoding="utf-8")
        library = Path(temp.name) / "plugin_config_wrapper.so"
        compiled = subprocess.run(
            ["cc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
             "-Ifirmware/core", str(source), "-o", str(library)],
            cwd=ROOT, capture_output=True, timeout=60)
        if compiled.returncode:
            raise RuntimeError(compiled.stderr.decode("utf-8", errors="replace"))
        cls.lib = ctypes.CDLL(str(library))
        cls.lib.test_parse.argtypes = [ctypes.c_void_p, ctypes.c_size_t,
                                       ctypes.POINTER(ctypes.c_uint32)]
        cls.lib.test_parse.restype = ctypes.c_int
        cls.lib.test_overlap.argtypes = [ctypes.c_size_t, ctypes.c_size_t,
                                         ctypes.c_size_t, ctypes.c_size_t]
        cls.lib.test_overlap.restype = ctypes.c_int

    def parse(self, data):
        buffer = ctypes.create_string_buffer(data, len(data))
        scratch = ctypes.c_uint32(0xdeadbeef)
        result = self.lib.test_parse(buffer, len(data), ctypes.byref(scratch))
        return result, scratch.value

    def test_valid_grain_and_sparse_spatial_configs(self):
        self.assertEqual(self.parse(config_bytes(scratch=0, grain=25)), (0, 0))
        self.assertEqual(self.parse(config_bytes(scratch=41472, halation=50)), (0, 41472))
        self.assertEqual(self.parse(config_bytes(scratch=42528, halation=50, bloom=50,
                                                 clarity=32)), (0, 42528))

    def test_malformed_header_and_checksums_are_rejected(self):
        cases = [
            config_bytes(magic=b"EP5CFG02"),
            config_bytes(version=2),
            config_bytes(kind=2),
            config_bytes(header_bytes=32),
            config_bytes(payload_bytes=31),
            config_bytes(reserved=1),
            config_bytes(scratch=42529),
        ]
        for data in cases:
            with self.subTest(data=data[:36].hex()):
                self.assertEqual(self.parse(data)[0], -5 if data[8:10] == b"\x02\x00" or
                                 data[10:12] == b"\x02\x00" else -1)
        valid = bytearray(config_bytes())
        valid[0] ^= 1
        self.assertEqual(self.parse(bytes(valid))[0], -1)
        valid = bytearray(config_bytes())
        valid[28] ^= 1
        struct.pack_into("<I", valid, 32, zlib.crc32(valid[:32]))
        self.assertEqual(self.parse(bytes(valid))[0], -1)
        valid = bytearray(config_bytes())
        valid[32] ^= 1
        self.assertEqual(self.parse(bytes(valid))[0], -1)
        self.assertEqual(self.parse(config_bytes() + b"x")[0], -1)

    def test_payload_ranges_reserved_fields_and_scratch_minimum(self):
        cases = [
            config_bytes(amount=257), config_bytes(grain=101),
            config_bytes(halation=101), config_bytes(bloom=101),
            config_bytes(tint=3), config_bytes(clarity=101),
            config_bytes(seed_policy=1),
            config_bytes(payload_reserved0=b"\x01\0\0"),
            config_bytes(payload_reserved1=b"\x01" + b"\0" * 15),
            config_bytes(scratch=41471, halation=1),
            config_bytes(scratch=1055, clarity=1),
        ]
        for data in cases:
            with self.subTest(data=data.hex()):
                self.assertEqual(self.parse(data)[0], -1)

    def test_region_overlap_handles_empty_and_wraparound(self):
        self.assertFalse(self.lib.test_overlap(100, 0, 100, 10))
        self.assertFalse(self.lib.test_overlap(100, 10, 200, 10))
        self.assertTrue(self.lib.test_overlap(100, 10, 109, 10))
        self.assertTrue(self.lib.test_overlap(0xfffffffffffffff8, 16, 0xfffffffffffffffe, 4))

    def test_ep5studio_packer_matches_the_frozen_parser(self):
        """EP5CFG01 files written by ep5studio/native_card.py must load in C."""
        from ep5studio.native_card import FilmConfig, pack_cfg01
        for config in (FilmConfig(), FilmConfig(grain=0), FilmConfig(amount_q8=0, grain=100)):
            raw = pack_cfg01(config)
            self.assertEqual(len(raw), 68)
            self.assertEqual(self.parse(raw), (0, 0))
        # The card builder refuses spatial FX for the deployable grain variant,
        # so only scratch=0 configurations reach a default Film card.
        self.assertEqual(self.parse(pack_cfg01(FilmConfig(grain=25)))[1], 0)


if __name__ == "__main__":
    unittest.main()
