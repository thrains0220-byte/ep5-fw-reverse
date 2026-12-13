import ctypes as C
import hashlib
import json
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

try:
    import numpy as np
except ImportError:  # The integer oracle and C tests remain runnable without numpy.
    np = None

from tools.compile_lut import compile_cube, warm_negative
from tools.rebake_lut import KERNEL_CONTRACT, rebake, sample_integer16
from tests.test_lut import cube_text

ROOT = Path(__file__).resolve().parents[1]
U8 = C.POINTER(C.c_uint8)
U16 = C.POINTER(C.c_uint16)
PACKINGS = {1: (0, 1, 2, 3), 16: (1, 0, 3, 2),
            17: (0, 3, 2, 1), 18: (3, 0, 1, 2)}


class Image(C.Structure):
    _fields_ = [("data", U8), ("capacity", C.c_size_t), ("width", C.c_uint32),
                ("height", C.c_uint32), ("stride", C.c_size_t)]


PROGRESS = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_uint32, C.c_uint32)


def grid(side, transform=lambda r, g, b: (r, g, b)):
    if side < 2:
        return 'TITLE "bad"\nLUT_3D_SIZE 1\n0 0 0'
    if side == 17:
        return cube_text(transform)
    return "TITLE \"test\"\nLUT_3D_SIZE %d\n" % side + "\n".join(
        " ".join(str(v) for v in transform(r / (side - 1), g / (side - 1), b / (side - 1)))
        for b in range(side) for g in range(side) for r in range(side))


def table(data):
    return (C.c_uint16 * (len(data) // 2)).from_buffer_copy(data)


def pack_frame(data, width, height, stride, order):
    packed = bytearray(data)
    for y in range(height):
        for pos in range(y * stride, y * stride + 2 * width, 4):
            packed[pos:pos + 4] = bytes(data[pos + i] for i in order)
    return packed


def unpack_frame(data, width, height, stride, order):
    inverse = tuple(order.index(i) for i in range(4))
    return pack_frame(data, width, height, stride, inverse)


def rnd(value, denominator):
    return (value + denominator // 2) // denominator if value >= 0 else -((-value + denominator // 2) // denominator)


def clip(value):
    return max(0, min(255, value))


def float_yuyv_reference(source, table16, side, amount=256):
    """Scalar BT.601 full-range RGB -> YCbCr reference (not C's residual path)."""
    def sample(rgb):
        coord = [v * (side - 1) / 65535 for v in rgb]
        cell = [min(int(v), side - 2) for v in coord]
        frac = [v - c for v, c in zip(coord, cell)]
        result = []
        for channel in range(3):
            total = 0.0
            for dz in (0, 1):
                for dy in (0, 1):
                    for dx in (0, 1):
                        at = (((cell[2] + dz) * side + cell[1] + dy) * side + cell[0] + dx) * 3 + channel
                        weight = (frac[0] if dx else 1 - frac[0]) * (frac[1] if dy else 1 - frac[1]) * (frac[2] if dz else 1 - frac[2])
                        total += table16[at] / 65535 * weight
            result.append(total)
        return result

    out = bytearray(source)
    for at in range(0, len(source), 4):
        y0, cb, y1, cr = source[at:at + 4]
        rgb = []
        for y in (y0, y1):
            color = [y / 255 + d / 255 for d in (1.402 * (cr - 128), -0.344136 * (cb - 128) - 0.714136 * (cr - 128), 1.772 * (cb - 128))]
            target = sample([round(max(0, min(1, v)) * 65535) for v in color])
            delta = [(t - v) * amount / 256 for t, v in zip(target, color)]
            rgb.append(([y / 255 + d for d in delta],
                        [0.299 * t + 0.587 * t + 0.114 * t for t in target],
                        [128 + 255 * (-0.168736 * t - 0.331264 * t + 0.5 * t) for t in target],
                        [128 + 255 * (0.5 * t - 0.418688 * t - 0.081312 * t) for t in target]))
        # Re-encode the average target RGB independently, rather than applying
        # the production signed-delta/residual approximation.
        mean = [(a + b) / 2 for a, b in zip(rgb[0][1], rgb[1][1])]
        out[at] = clip(round(255 * (0.299 * rgb[0][1][0] + 0.587 * rgb[0][1][1] + 0.114 * rgb[0][1][2])))
        out[at + 1] = clip(round(128 + 255 * (-0.168736 * mean[0] - 0.331264 * mean[1] + 0.5 * mean[2])))
        out[at + 2] = clip(round(255 * (0.299 * rgb[1][1][0] + 0.587 * rgb[1][1][1] + 0.114 * rgb[1][1][2])))
        out[at + 3] = clip(round(128 + 255 * (0.5 * mean[0] - 0.418688 * mean[1] - 0.081312 * mean[2])))
    return out


@unittest.skipUnless(np is not None, "requires numpy for float64 rebaking")
class RebakeTests(unittest.TestCase):
    def test_supported_input_sizes_axes_cross_channel_and_endpoints(self):
        for side in (2, 3, 17, 33, 65):
            for target in (17, 33):
                with self.subTest(source=side, target=target):
                    text = grid(side, lambda r, g, b: (b, 1 - r, g))
                    result = rebake(text, target)
                    raw = np.frombuffer(result.table, dtype="<u2").reshape(target, target, target, 3)
                    self.assertEqual(tuple(int(v) for v in raw[-1, 0, 0]), (65535, 65535, 0))
                    self.assertEqual(tuple(int(v) for v in raw[0, -1, 0]), (0, 65535, 65535))
                    self.assertEqual(int(raw[0, 0, -1, 1]), 0)
                    self.assertLessEqual(result.report["resampling_error"]["max"], 1)
                    self.assertFalse(result.report["physical_camera_test"])

    def test_non_aligned_cross_channel_quantization_and_report(self):
        text = grid(3, lambda r, g, b: (r * g, g * b, r * b))
        result = rebake(text, 17, source_name="cross.cube")
        report = result.report
        self.assertEqual(report["source"]["side"], 3)
        self.assertEqual(report["target"]["values"], 14739)
        self.assertEqual(report["resampling_error"]["max"], 0)  # all source nodes lie on 17-grid nodes
        self.assertIn("max", json.loads(json.dumps(report))["resampling_error"])
        # Off-grid source nodes exercise actual trilinear interpolation.
        result = rebake(grid(4), 17)
        self.assertEqual(result.report["resampling_error"]["max"], 0)
        result = rebake(grid(5), 17)
        self.assertGreater(result.report["resampling_error"]["exact_nodes"], 0)
        self.assertLessEqual(result.report["resampling_error"]["max"], 1)

    def test_identity_and_off_are_byte_exact_and_golden_locked(self):
        golden = {
            "identity17": "1d348cf63bbd6c84b93bad25f28894d7191c74d87d8f5e4deb09b8e23522a186",
            "swap17": "6ced2d633fabfa49e2cddc13b1c8a5862b349768d6af6aa589bad31b7a4f6f3d",
            "warm17": "e447c12fbc01a284e3933696b8a6eb2631968d32f0b6e97a27a5430becae9cf5",
        }
        for name, data in (("identity17", rebake(grid(17), 17).table),
                           ("swap17", rebake(grid(17, lambda r, g, b: (b, 1 - r, g)), 17).table),
                           ("warm17", warm_negative())):
            self.assertEqual(hashlib.sha256(data).hexdigest(), golden[name])
        self.assertEqual(rebake(grid(17), 17).table, compile_cube(grid(17)))
        self.assertEqual(KERNEL_CONTRACT["interpolation_by_side"], {"17": "trilinear", "33": "tetrahedral"})
        self.assertEqual(KERNEL_CONTRACT["encoding"], 1)
        # No default switch: the actual 17-grid golden remains the old table.
        self.assertNotEqual(rebake(grid(17), 17).table, warm_negative())

    def test_ep5lut01_wrapper_and_cli_reproducibility(self):
        text = grid(2, lambda r, g, b: (b, g, r))
        result = rebake(text, 17, source_name="tiny.cube", asset_number=7)
        magic, side, encoding, number, size, crc = struct.unpack_from("<8sHHIII", result.table)
        self.assertEqual((magic, side, encoding, number), (b"EP5LUT01", 17, 1, 7))
        self.assertEqual(size, 29478)
        import zlib
        self.assertEqual(crc, zlib.crc32(result.table[24:]))
        self.assertEqual(len(result.table), 29502)
        self.assertEqual(hashlib.sha256(result.table).hexdigest(), result.report["target"]["sha256"])
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            source = tmp / "tiny.cube"
            source.write_text(text, encoding="utf-8")
            digests = []
            for index in (1, 2):
                out, report = tmp / f"{index}.bin", tmp / f"{index}.json"
                run = subprocess.run([sys.executable, str(ROOT / "tools/rebake_lut.py"), str(source),
                                      "--side", "17", "--out", str(out), "--report", str(report)],
                                     capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stderr)
                digests.append((hashlib.sha256(out.read_bytes()).hexdigest(), report.read_bytes()))
            self.assertEqual(digests[0], digests[1])

    def test_bad_inputs_and_existing_outputs_are_rejected(self):
        for text in (grid(1), grid(66), grid(17).rsplit("\n", 1)[0], grid(17) + "\n0 0 0",
                     grid(17).replace("LUT_3D_SIZE 17", "LUT_1D_SIZE 17"),
                     grid(17).replace("LUT_3D_SIZE 17", "DOMAIN_MIN 0.1 0 0\nLUT_3D_SIZE 17"),
                     grid(17).replace("0.0 0.0 0.0", "nan 0 0", 1)):
            with self.subTest(text=text[:40]), self.assertRaises(ValueError):
                rebake(text, 17)
        with self.assertRaises(ValueError):
            rebake(grid(17), 16)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            source, out, report = tmp / "in.cube", tmp / "out.bin", tmp / "report.json"
            source.write_text(grid(2))
            out.write_bytes(b"keep")
            run = subprocess.run([sys.executable, str(ROOT / "tools/rebake_lut.py"), str(source),
                                  "--out", str(out), "--report", str(report)], capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertEqual(out.read_bytes(), b"keep")
            self.assertFalse(report.exists())


class KernelReferenceTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc"), "requires host C compiler")
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        so = Path(cls.temp.name) / "lut.so"
        subprocess.run(["cc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                        str(ROOT / "firmware/lut.c"), "-o", str(so)], check=True)
        cls.lib = C.CDLL(str(so))
        for name in ("ep5_lut_sample16", "ep5_lut33_sample16"):
            fn = getattr(cls.lib, name)
            fn.argtypes = [U16, U16, U16]
            fn.restype = None
        cls.lib.ep5_lut_rgb8.argtypes = [U8, C.c_size_t, C.c_uint32, C.c_uint32,
                                         C.c_size_t, U16, C.c_size_t]
        cls.lib.ep5_lut_rgb8.restype = C.c_int

    def test_integer_reference_matches_c_random_and_boundary_samples(self):
        rng = random.Random(0xE517)
        for side in (17, 33):
            values = [rng.randrange(65536) for _ in range(side ** 3 * 3)]
            c_table = table(struct.pack(f"<{len(values)}H", *values))
            function = self.lib.ep5_lut_sample16 if side == 17 else self.lib.ep5_lut33_sample16
            shift = 12 if side == 17 else 11
            cases = [(0, 0, 0), (65535, 65535, 65535), (65535, 0, 65535)]
            for boundary in range(16 if side == 17 else 32):
                value = boundary << shift
                cases.extend(((value, 0, 0), (65535 - value, value, boundary)))
            cases.extend(tuple(rng.randrange(65536) for _ in range(3)) for _ in range(200))
            for rgb in cases:
                source, out = (C.c_uint16 * 3)(*rgb), (C.c_uint16 * 3)()
                function(c_table, source, out)
                self.assertEqual(list(out), sample_integer16(values, side, rgb), (side, rgb))

    def test_rgb8_kernel_matches_integer_reference_and_endpoints(self):
        cases = [(0, 0, 0), (255, 255, 255), (255, 0, 255), (1, 127, 254), (64, 128, 192)]
        pixels = bytes(v for rgb in cases for v in rgb)
        for side in (17, 33):
            if side == 17:
                result_table = compile_cube(grid(side, lambda r, g, b: (r * g, g * b, r * b)))
            else:
                result_table = struct.pack(f"<{side ** 3 * 3}H", *(
                    min(65535, round(c * 65535 / 32)) for b in range(side) for g in range(side) for r in range(side)
                    for c in (round(r * 65535 / 32) * round(g * 65535 / 32) / 65535,
                              round(g * 65535 / 32) * round(b * 65535 / 32) / 65535,
                              round(r * 65535 / 32) * round(b * 65535 / 32) / 65535)))
            values = list(struct.unpack(f"<{len(result_table) // 2}H", result_table))
            expected = bytes((v + 128) // 257 for rgb in cases for v in sample_integer16(values, side, [c * 257 for c in rgb]))
            image = (C.c_uint8 * len(pixels)).from_buffer_copy(pixels)
            self.assertEqual(self.lib.ep5_lut_rgb8(image, len(pixels), len(cases), 1,
                                                   len(cases) * 3, table(result_table), len(values)), 0)
            self.assertEqual(bytes(image), expected)

    def test_float_resampling_reference_is_independent_and_ties_to_even(self):
        if np is None:
            self.skipTest("requires numpy for float64 rebaking")
        # A 2-grid is linear between its corners; off-grid points must interpolate.
        text = grid(2, lambda r, g, b: (r * g, b, r))
        result = rebake(text, 17)
        values = struct.unpack(f"<{len(result.table) // 2}H", result.table)
        for rgb in ((0, 0, 0), (65535, 65535, 65535), (32768, 0, 65535), (12345, 54321, 22222)):
            exact = [rgb[0] * rgb[1] / 65535, rgb[2], rgb[0]]
            got = sample_integer16(values, 17, rgb)
            for a, b in zip(got, exact):
                self.assertLessEqual(abs(a - b), 1)
        # Direct table quantization preserves legacy ties-to-even behavior.
        values17 = "LUT_3D_SIZE 17\n" + "\n".join(
            f"{v / 65535!r} {v / 65535!r} {v / 65535!r}"
            for v in [0.5, 1.5, 2.5, 3.5] + list(range(4, 17 ** 3)))
        raw = rebake(values17, 17).table
        self.assertEqual(list(struct.unpack("<12H", raw[:24])), [0, 0, 0, 2, 2, 2, 2, 2, 2, 4, 4, 4])


class PackedFilmReferenceTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc"), "requires host C compiler")
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        so = Path(cls.temp.name) / "film.so"
        subprocess.run(["cc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                        str(ROOT / "firmware/lut.c"), str(ROOT / "firmware/film.c"), "-o", str(so)], check=True)
        cls.lib = C.CDLL(str(so))
        cls.lib.ep5_film_apply.argtypes = [C.POINTER(Image), U16, C.c_size_t,
                                          C.c_uint, C.c_uint, PROGRESS, C.c_void_p]
        cls.lib.ep5_film_apply.restype = C.c_int

    def apply(self, data, width, height, stride, raw, side, encoding=1, amount=256, capacity=None, offset=0):
        buf = (C.c_uint8 * len(data)).from_buffer(data)
        pointer = C.cast(C.byref(buf, offset), U8)
        image = Image(pointer, len(data) - offset if capacity is None else capacity, width, height, stride)
        result = self.lib.ep5_film_apply(C.byref(image), table(raw), len(raw) // 2,
                                         encoding, amount, PROGRESS(), None)
        return result, bytes(buf)

    def test_four_packings_identity_off_odd_stride_and_guards(self):
        width, height, stride = 8, 4, 19
        canonical = bytes((i * 71 + 19) % 256 for i in range(stride * height))
        raw = warm_negative()
        for encoding, order in PACKINGS.items():
            for amount in (0, 256):
                with self.subTest(encoding=encoding, amount=amount):
                    source = pack_frame(canonical, width, height, stride, order)
                    data = bytearray([0xA5] * 7) + source + bytearray([0x5A] * 9)
                    before = bytes(data)
                    result, output = self.apply(data, width, height, stride, raw, 17,
                                                encoding, amount, capacity=len(source), offset=7)
                    self.assertEqual(result, 0)
                    self.assertEqual(output[:7], before[:7])
                    self.assertEqual(output[-9:], before[-9:])
                    for y in range(height):
                        self.assertEqual(output[7 + y * stride + width * 2:7 + (y + 1) * stride],
                                         before[7 + y * stride + width * 2:7 + (y + 1) * stride])
                    if amount == 0:
                        self.assertEqual(output, before)

    def test_identity_all_codes_all_packings_byte_exact(self):
        canonical = bytes(v for cb in range(256) for cr in range(0, 256, 4)
                          for v in ((cb + cr) % 256, cb, (cr * 3) % 256, cr))
        for side in (17, 33):
            raw = compile_cube(grid(side)) if side == 17 else struct.pack(f"<{side ** 3 * 3}H", *(
                round(c * 65535 / 32) for b in range(side) for g in range(side) for r in range(side)
                for c in (r, g, b)))
            for encoding, order in PACKINGS.items():
                source = pack_frame(canonical, 512, 64, 1024, order)
                result, output = self.apply(bytearray(source), 512, 64, 1024, raw, side, encoding)
                self.assertEqual(result, 0)
                self.assertEqual(output, source, (side, encoding))

    def test_rebaked_output_matches_independent_float_reference(self):
        if np is None:
            self.skipTest("requires numpy for float64 rebaking")
        canonical = bytes([80, 128, 100, 128, 90, 138, 150, 118, 20, 128, 220, 128, 255, 128, 1, 128])
        raw = rebake(grid(17, lambda r, g, b: (0.25 + 0.5 * r, 0.25 + 0.5 * g, 0.25 + 0.5 * b)), 17).table
        values = struct.unpack(f"<{len(raw) // 2}H", raw)
        expected = float_yuyv_reference(canonical, values, 17)
        for encoding, order in PACKINGS.items():
            source = pack_frame(canonical, 8, 1, 16, order)
            result, output = self.apply(bytearray(source), 8, 1, 16, raw, 17, encoding)
            self.assertEqual(result, 0)
            unpacked = unpack_frame(output, 8, 1, 16, order)
            for got, want in zip(unpacked, expected):
                # Production uses Q14 matrix coefficients and preserves the
                # source YCC residual; an independent ideal BT.601 re-encode
                # can differ by several codes at saturated luma endpoints.
                self.assertLessEqual(abs(got - want), 6, (encoding, got, want))

    def test_invalid_geometry_capacity_encoding_and_amount_do_not_mutate(self):
        source = bytes(range(32))
        raw = warm_negative()
        for changes in (dict(width=3), dict(width=0), dict(height=0), dict(stride=7),
                        dict(capacity=31), dict(encoding=0), dict(encoding=0x302),
                        dict(amount=257), dict(width=0xffffffff),
                        dict(height=0xffffffff, stride=0xfffffff0)):
            kwargs = dict(width=4, height=4, stride=8, encoding=1, amount=256, capacity=32)
            kwargs.update(changes)
            data = bytearray(source)
            result, output = self.apply(data, raw=raw, side=17, **kwargs)
            self.assertNotEqual(result, 0, changes)
            self.assertEqual(output, source)

    def test_full_resolution_odd_stride_and_protection_bytes(self):
        width, height, stride = 4608, 3456, 4608 * 2 + 8
        row = bytes([100, 128, 160, 128]) * (width // 2) + bytes([0xA5] * 8)
        data = bytearray([0x5A] * 16) + row * height + bytearray([0xA5] * 16)
        before = bytes(data)
        raw = compile_cube(grid(17))
        result, output = self.apply(data, width, height, stride, raw, 17, capacity=height * stride, offset=16)
        self.assertEqual(result, 0)
        self.assertEqual(output[:16], before[:16])
        self.assertEqual(output[-16:], before[-16:])
        self.assertEqual(output[16:20], before[16:20])  # identity full-range neutral pair
        for y in range(height):
            self.assertEqual(output[16 + y * stride + width * 2:16 + (y + 1) * stride],
                             bytes([0xA5] * 8))


if __name__ == "__main__":
    unittest.main()
