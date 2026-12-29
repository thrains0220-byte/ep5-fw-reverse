"""Host contract tests for the C EP5QLUT parser and Q7 helpers."""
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
sys.path.insert(0, str(ROOT))
from ep5studio.qlut import pack_qlut, unpack_qlut
from tools import verify_picture_matrix as matrix_reference

WINDOWS = os.name == "nt"
VALID_MATRIX = (256, 0, 0, 0, 256, 0, 0, 0, 256)
VALID_TONE = tuple([i * 4 for i in range(255)] + [1023])


def resign(data, header=True, payload=True):
    data = bytearray(data)
    if payload:
        struct.pack_into("<I", data, 0x18, zlib.crc32(bytes(data[0x20:])) & 0xFFFFFFFF)
    if header:
        struct.pack_into("<I", data, 0x1C, zlib.crc32(bytes(data[:0x1C])) & 0xFFFFFFFF)
    return bytes(data)


def parse_kv(text):
    out = {"rc": None, "raw": text}
    for token in text.strip().split():
        if "=" in token:
            key, value = token.split("=", 1)
            out[key] = value
    return out


@unittest.skipUnless((WINDOWS and shutil.which("wsl.exe")) or
                     (sys.platform.startswith("linux") and shutil.which("cc")),
                     "requires Linux cc or WSL with cc")
class QlutLoaderHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        path = str(Path(temp.name) / "qlut-loader-host")
        cls.prefix = ["wsl.exe", "--cd", str(ROOT), "-e"] if WINDOWS else []
        if WINDOWS:
            path = subprocess.run([*cls.prefix, "wslpath", "-a", path], capture_output=True,
                                  check=True, timeout=30).stdout.decode().strip()
        cls.exe = path
        result = subprocess.run(
            [*cls.prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Werror",
             "-DEP5_QLUT_HOST_TEST", "-I", "firmware/core",
             "tests/fixtures/qlut_loader_host.c", "firmware/core/qlut_loader.c",
             "-o", cls.exe],
            cwd=ROOT, capture_output=True, timeout=120)
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))

    def run_exe(self, args, data=None):
        result = subprocess.run([*self.prefix, self.exe, *args], cwd=ROOT,
                                input=data, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        return result.stdout.decode("ascii")

    def parse(self, data):
        return parse_kv(self.run_exe(["parse"], data))

    def compose(self, base, table):
        args = ["compose", *map(str, base), *map(str, table)]
        return parse_kv(self.run_exe(args))

    def test_valid_record_parses_all_fields(self):
        matrix = (275, 6, -25, -6, 272, -10, 6, -29, 279)
        tone = tuple([i * 4 for i in range(255)] + [1023])
        raw = pack_qlut("WARM", matrix, tone, slot=3, sequence=0x12345678)
        result = self.parse(raw)
        self.assertEqual(result["rc"], "0")
        self.assertEqual(int(result["slot"]), 3)
        self.assertEqual(int(result["seq"]), 0x12345678)
        self.assertEqual(result["name"], b"WARM".hex() + "00" * 10)
        self.assertEqual(result["matrix"], ",".join(map(str, matrix)))
        self.assertEqual(result["tone"], ",".join(map(str, tone)))

    def test_negative_records_reject_with_field_codes(self):
        base = pack_qlut("STOCK", VALID_MATRIX, VALID_TONE, slot=1, sequence=2)
        cases = [
            ("length_short", base[:-1], 0x12),
            ("length_long", base + b"\x00", 0x12),
            ("magic", b"X" + base[1:], 0x13),
            ("version", resign(bytes(base[:8]) + struct.pack("<H", 2) + bytes(base[10:])), 0x14),
            ("header_bytes", resign(bytes(base[:10]) + struct.pack("<H", 31) + bytes(base[12:])), 0x15),
            ("total_bytes", resign(bytes(base[:12]) + struct.pack("<I", 575) + bytes(base[16:])), 0x15),
            ("header_crc", bytes(base[:0x1C]) + bytes([base[0x1C] ^ 1]) + bytes(base[0x1D:]), 0x16),
        ]
        bad = bytearray(base); bad[0x11] = 1
        cases.append(("flags", resign(bad), 0x17))
        bad = bytearray(base); bad[0x12] = 2
        cases.append(("matrix_format", resign(bad), 0x17))
        bad = bytearray(base); bad[0x13] = 1
        cases.append(("tone_entries", resign(bad), 0x17))
        bad = bytearray(base); bad[0x10] = 14
        cases.append(("slot", resign(bad), 0x17))
        bad = bytearray(base); struct.pack_into("<I", bad, 0x14, 0)
        cases.append(("sequence_zero", resign(bad), 0x1C))
        bad = bytearray(base); bad[0x40] ^= 1
        cases.append(("payload_crc", bytes(bad), 0x18))
        bad = bytearray(base); struct.pack_into("<h", bad, 0x20, 255)
        cases.append(("matrix_row", resign(bad), 0x19))
        bad = bytearray(base); bad[0x32:0x40] = bytes(14)
        cases.append(("name_empty", resign(bad), 0x1A))
        bad = bytearray(base); struct.pack_into("<H", bad, 0x40, 1024)
        cases.append(("tone_range", resign(bad), 0x1B))
        for name, data, expected in cases:
            with self.subTest(name=name):
                result = self.parse(data)
                self.assertEqual(int(result["rc"]), expected, result)

    def test_name_is_strict_utf8_with_zero_padding(self):
        def with_name(raw_name):
            data = bytearray(pack_qlut("OK", VALID_MATRIX, VALID_TONE, sequence=1))
            data[0x32:0x40] = raw_name
            return resign(data)
        good = [b"WARM" + bytes(10), b"\xe6\x9a\x96" + bytes(11),
                b"\xf0\x9f\x98\x80" + bytes(10), b"A" * 14]
        for name in good:
            with self.subTest(good=name):
                self.assertEqual(int(self.parse(with_name(name))["rc"]), 0)
        bad = [bytes(14), b"A\x00B" + bytes(11), b"\xff" + bytes(13),
               b"\xc0\x80" + bytes(12), b"\x80" + bytes(13),
               b"\xe2\x82" + bytes(12), b"\xed\xa0\x80" + bytes(11),
               b"\xf4\x90\x80\x80" + bytes(10)]
        for name in bad:
            with self.subTest(bad=name):
                self.assertEqual(int(self.parse(with_name(name))["rc"]), 0x1A)

    def test_tone_and_matrix_boundaries(self):
        base = pack_qlut("EDGE", VALID_MATRIX, VALID_TONE, sequence=1)
        for index, value in ((10, 900), (20, 1024), (0, 1), (255, 1022)):
            bad = bytearray(base)
            struct.pack_into("<H", bad, 0x40 + 2 * index, value)
            result = self.parse(resign(bad))
            self.assertEqual(int(result["rc"]), 0x1B, (index, value, result))
        # Extreme but valid signed row sum still parses: row sum is int32.
        matrix = (32767, 257, -32768, 0, 256, 0, 0, 0, 256)
        good = bytearray(base)
        struct.pack_into("<9h", good, 0x20, *matrix)
        result = self.parse(resign(good))
        self.assertEqual(int(result["rc"]), 0)
        self.assertEqual(result["matrix"], ",".join(map(str, matrix)))
        bad = bytearray(base)
        struct.pack_into("<9h", bad, 0x20, 255, 0, 0, 0, 256, 0, 0, 0, 256)
        self.assertEqual(int(self.parse(resign(bad))["rc"]), 0x19)

    def test_q7_composition_matches_independent_reference_and_floor(self):
        stock_q8 = (273, -14, -3, -7, 266, -3, -7, -14, 277)
        for base in matrix_reference.BASES:
            expected_composed, expected_packed = matrix_reference.expected_words(base, stock_q8)
            result = self.compose(base, stock_q8)
            self.assertEqual(int(result["rc"]), 0, result)
            self.assertEqual(result["composed"], ",".join(map(str, expected_composed)))
            self.assertEqual(result["packed"], ",".join(map(str, expected_packed)))
        _composed, expected_packed = matrix_reference.expected_words(
            matrix_reference.BASES[0], (273, -14, -3, -7, 266, -3, -7, -14, 277))
        identity = matrix_reference.BASES[0]
        for table in ((256, 0, 0, 0, 256, 0, 0, 0, 256),
                      (-1, 257, 0, 0, 256, 0, 0, 0, 256),
                      (32767, 257, -32768, 0, 256, 0, 0, 0, 256)):
            expected_composed = tuple(
                sum(table[3 * r + k] * identity[3 * k + c] for k in range(3)) // 256
                for r in range(3) for c in range(3))
            expected_packed = matrix_reference.normalize(expected_composed)
            result = self.compose(identity, table)
            self.assertEqual(int(result["rc"]), 0, result)
            self.assertEqual(result["composed"], ",".join(map(str, expected_composed)))
            self.assertEqual(result["packed"], ",".join(map(str, expected_packed)))
        # Negative non-multiple floor: -128 // 256 == -1, not truncation-zero.
        result = self.compose(identity, (-1, 257, 0, 0, 256, 0, 0, 0, 256))
        self.assertTrue(result["composed"].startswith("-1,128,0,"), result)
        bad = self.compose((127, 0, 0, 0, 128, 0, 0, 0, 128), stock_q8)
        self.assertEqual(int(bad["rc"]), 0x1D)

    def test_sequence_zero_and_tier1_registration(self):
        source = (ROOT / "tools/run_plugin_tests.py").read_text(encoding="utf-8")
        self.assertIn('"tests.test_qlut_loader"', source)


if __name__ == "__main__":
    unittest.main()
