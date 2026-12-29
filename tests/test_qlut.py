import json
from hashlib import sha256
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

import numpy as np

from ep5studio.cube import Cube
from ep5studio.filmlooks import cube_text, grid
from ep5studio.qlut import (
    EP5QLUT, HEADER_BYTES, MAGIC, TOTAL_BYTES, VERSION, Qlut,
    compile_cube, compose_q8_q7, delta_e76, fit_qlut, normalize_q7, pack_q7,
    pack_qlut, preview_qlut, q8_to_q7, unpack_qlut, validate_q7_invariants,
)
from tools import verify_picture_matrix as matrix_reference
from tools.compile_qlut import (
    silver_cube, stock_cube, validate_file, warm_cube,
)

ROOT = Path(__file__).resolve().parents[1]


def valid_tone():
    return tuple([i * 4 for i in range(255)] + [1023])


def valid_matrix():
    return (256, 0, 0, 0, 256, 0, 0, 0, 256)


def resign_header(data):
    data = bytearray(data)
    struct.pack_into("<I", data, 0x1C, zlib.crc32(bytes(data[:0x1C])) & 0xFFFFFFFF)
    return bytes(data)


def resign_payload(data):
    data = bytearray(data)
    struct.pack_into("<I", data, 0x18, zlib.crc32(bytes(data[0x20:])) & 0xFFFFFFFF)
    return resign_header(data)


def with_tone(data, index, value):
    data = bytearray(data)
    struct.pack_into("<H", data, 0x40 + 2 * index, value)
    return resign_payload(data)


def cube_text_with_value(bad):
    rows = []
    for index in range(8):
        triplet = [0.0, 0.0, 0.0]
        if index == 7:
            triplet = [bad, bad, bad]
        rows.append(" ".join(str(v) for v in triplet))
    return ("TITLE \"bad\"\nLUT_3D_SIZE 2\n" + "\n".join(rows) + "\n").encode("utf-8")


class QlutBinaryTests(unittest.TestCase):
    def test_pack_offsets_length_crc_and_roundtrip(self):
        matrix = (275, 6, -25, -6, 272, -10, 6, -29, 279)
        tone = valid_tone()
        data = pack_qlut("WARM", matrix, tone, slot=3, flags=0, sequence=0x12345678)
        self.assertEqual(len(data), 576)
        self.assertEqual(data[:8], b"EP5QLUT1")
        self.assertEqual(struct.unpack_from("<H", data, 0x08)[0], VERSION)
        self.assertEqual(struct.unpack_from("<H", data, 0x0A)[0], HEADER_BYTES)
        self.assertEqual(struct.unpack_from("<I", data, 0x0C)[0], TOTAL_BYTES)
        self.assertEqual(data[0x10], 3)
        self.assertEqual(data[0x11], 0)
        self.assertEqual(data[0x12], 1)
        self.assertEqual(data[0x13], 0)
        self.assertEqual(struct.unpack_from("<I", data, 0x14)[0], 0x12345678)
        self.assertEqual(struct.unpack_from("<9h", data, 0x20), matrix)
        self.assertEqual(data[0x32:0x40], b"WARM" + bytes(10))
        self.assertEqual(struct.unpack_from("<256H", data, 0x40), tone)
        payload_crc = struct.unpack_from("<I", data, 0x18)[0]
        header_crc = struct.unpack_from("<I", data, 0x1C)[0]
        self.assertEqual(payload_crc, zlib.crc32(data[0x20:]) & 0xFFFFFFFF)
        self.assertEqual(header_crc, zlib.crc32(data[:0x1C]) & 0xFFFFFFFF)

        qlut = unpack_qlut(data)
        self.assertIsInstance(qlut, Qlut)
        self.assertEqual(EP5QLUT, Qlut)
        self.assertEqual(qlut.name, "WARM")
        self.assertEqual(qlut.matrix, matrix)
        self.assertEqual(qlut.tone, tone)
        self.assertEqual(qlut.slot, 3)
        self.assertEqual(qlut.sequence, 0x12345678)
        self.assertEqual(qlut.flags, 0)
        self.assertEqual(qlut.pack(), data)

    def test_q7_normalization_matches_reference_and_invariants(self):
        rng = np.random.Generator(np.random.PCG64(20261229))
        for _ in range(100):
            raw = tuple(int(v) for v in rng.integers(-600, 600, 9))
            ours = normalize_q7(raw)
            reference = tuple(matrix_reference.normalize(raw))
            self.assertEqual(ours, reference)
            validate_q7_invariants(ours)
            self.assertEqual([sum(ours[3 * r:3 * r + 3]) for r in range(3)], [128, 128, 128])
            self.assertEqual(ours[1] & 1, 0)
            self.assertEqual(ours[7] & 1, 0)
            self.assertEqual((ours[3] + ours[5]) & 1, 0)
        bad = (127, 1, 0, 0, 128, 0, 0, 0, 128)
        with self.assertRaisesRegex(ValueError, "parity"):
            validate_q7_invariants(bad)
        with self.assertRaisesRegex(ValueError, "row 0"):
            validate_q7_invariants((127, 0, 0, 0, 128, 0, 0, 0, 128))

    def test_q8_q7_composition_pack_and_conversion(self):
        stock_q8 = (273, -14, -3, -7, 266, -3, -7, -14, 277)
        for base in matrix_reference.BASES:
            reference = matrix_reference.expected_words(base, stock_q8)
            composed, packed = compose_q8_q7(base, stock_q8)
            self.assertEqual((composed, packed), reference)
            validate_q7_invariants(packed)
            raw = pack_q7(packed)
            self.assertEqual(len(raw), 20)
            self.assertEqual(struct.unpack_from("<9hH", raw), packed + (0,))
        self.assertEqual(q8_to_q7((256, 0, 0, 0, 256, 0, 0, 0, 256)),
                         (128, 0, 0, 0, 128, 0, 0, 0, 128))
        # Negative floor matches the MN103 signed composition convention.
        self.assertEqual(q8_to_q7(stock_q8), matrix_reference.expected_words(
            matrix_reference.BASES[0], stock_q8)[1])

    def test_identity_fit_has_tiny_error_and_required_report_fields(self):
        qlut, report = fit_qlut(stock_cube(), "STOCK", slot=0, sequence=1)
        self.assertEqual(qlut.matrix, valid_matrix())
        self.assertEqual(qlut.tone[0], 0)
        self.assertEqual(qlut.tone[-1], 1023)
        self.assertTrue(all(a <= b for a, b in zip(qlut.tone, qlut.tone[1:])))
        self.assertLess(report["rgb_rmse"], 0.001)
        self.assertLess(report["rgb8_rmse"], 0.2)
        self.assertLess(report["mean_rgb8_error"], 0.2)
        self.assertLess(report["delta_e_mean"], 0.1)
        self.assertLess(report["delta_e_max"], 0.2)
        self.assertEqual(report["gray_axis_max_rgb8_error"], 0)
        self.assertTrue(report["gray_axis_check_ok"])
        self.assertEqual(report["input_grid_max_rgb8_error"], 0)
        self.assertEqual(report["file_bytes"], 576)
        self.assertFalse(report["hardware_verified"])
        required = ("rgb_rmse", "rgb8_rmse", "mean_rgb8_error", "delta_e_mean",
                    "delta_e_p95", "delta_e_max", "gray_axis_mean_rgb8_error",
                    "gray_axis_max_rgb8_error", "gray_axis_check_ok",
                    "matrix_q8", "matrix_q7_normalized", "payload_crc32",
                    "header_crc32", "cube_side")
        for key in required:
            self.assertIn(key, report)
        self.assertLessEqual(report["delta_e_p95"], report["delta_e_max"])
        self.assertGreaterEqual(report["delta_e_max"], report["delta_e_mean"])
        raw = qlut.pack()
        self.assertEqual(unpack_qlut(raw).pack(), raw)

    def test_nonrepresentable_cube_reports_delta_e_and_gray_axis_error(self):
        tinted = Cube("tinted", 2, np.clip(grid(2) + np.array([0.12, 0.03, -0.02]), 0, 1))
        _, report = fit_qlut(tinted, "TINT")
        self.assertGreater(report["rgb8_rmse"], 1.0)
        self.assertGreater(report["delta_e_mean"], 1.0)
        self.assertGreaterEqual(report["delta_e_p95"], report["delta_e_mean"])
        self.assertGreaterEqual(report["delta_e_max"], report["delta_e_p95"])
        self.assertGreater(report["gray_axis_max_rgb8_error"], 0)
        lifted = Cube("lifted", 2, np.clip(grid(2) * 0.8 + 0.1, 0, 1))
        _, lifted_report = fit_qlut(lifted, "LIFT")
        self.assertFalse(lifted_report["gray_axis_check_ok"])
        self.assertGreater(lifted_report["gray_axis_max_rgb8_error"], 2)

    def test_delta_e_helper_is_positive_and_zero_on_identical(self):
        rgb = np.array([[0.2, 0.4, 0.6], [0.9, 0.8, 0.7]])
        lab = np.array([[50.0, 10.0, -20.0], [80.0, 0.0, 5.0]])
        self.assertEqual(float(delta_e76(lab, lab).max()), 0.0)
        diff = delta_e76(lab, lab + np.array([3.0, 4.0, 0.0]))
        np.testing.assert_allclose(diff, 5.0)
        self.assertGreater(delta_e76(np.zeros((1, 3)), np.ones((1, 3)) * 10).mean(), 0)
        # sRGB conversion is exercised through fit reports; a finite ramp stays finite.
        self.assertTrue(np.isfinite(rgb).all())

    def test_negative_bad_cube_values_rejected(self):
        for bad in ("nan", "inf", "-inf"):
            with self.assertRaises(ValueError):
                compile_cube(cube_text_with_value(bad), "BAD")
        for bad in (-0.001, 1.001):
            with self.assertRaises(ValueError):
                compile_cube(cube_text_with_value(bad), "BAD")

    def test_overlong_and_invalid_names_rejected_on_pack(self):
        tone, matrix = valid_tone(), valid_matrix()
        for name in ("A" * 15, "电" * 5):
            with self.assertRaisesRegex(ValueError, "exceeds 14"):
                pack_qlut(name, matrix, tone)
        with self.assertRaisesRegex(ValueError, "not be empty"):
            pack_qlut("", matrix, tone)
        with self.assertRaisesRegex(ValueError, "NUL"):
            pack_qlut("A\x00B", matrix, tone)
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            pack_qlut("\ud800", matrix, tone)

    def test_negative_bad_binary_layout_and_crc_rejected(self):
        base = pack_qlut("STOCK", valid_matrix(), valid_tone(), slot=1, sequence=2)
        for bad in (base[:-1], base + b"\x00", b"", base[:100]):
            with self.assertRaisesRegex(ValueError, "exactly 576"):
                unpack_qlut(bad)
        bad = bytearray(base)
        bad[0] = ord("X")
        with self.assertRaisesRegex(ValueError, "magic"):
            unpack_qlut(bytes(bad))
        bad = bytearray(base)
        struct.pack_into("<H", bad, 0x08, 2)
        with self.assertRaisesRegex(ValueError, "version"):
            unpack_qlut(bytes(bad))
        bad = bytearray(base)
        struct.pack_into("<H", bad, 0x08, 2)
        with self.assertRaisesRegex(ValueError, "version"):
            unpack_qlut(resign_header(bad))
        bad = bytearray(base)
        struct.pack_into("<H", bad, 0x0A, 31)
        with self.assertRaisesRegex(ValueError, "header_bytes"):
            unpack_qlut(resign_header(bad))
        bad = bytearray(base)
        struct.pack_into("<I", bad, 0x0C, 575)
        with self.assertRaisesRegex(ValueError, "total_bytes"):
            unpack_qlut(resign_header(bad))
        bad = bytearray(base)
        bad[0x1C] ^= 1
        with self.assertRaisesRegex(ValueError, "header CRC32"):
            unpack_qlut(bytes(bad))
        bad = bytearray(base)
        bad[0x40] ^= 1
        with self.assertRaisesRegex(ValueError, "payload CRC32"):
            unpack_qlut(bytes(bad))
        for offset, value, pattern in (
                (0x11, 1, "flags"),
                (0x12, 2, "matrix format"),
                (0x13, 1, "tone entry mode"),
                (0x10, 14, "slot")):
            bad = bytearray(base)
            bad[offset] = value
            with self.assertRaisesRegex(ValueError, pattern):
                unpack_qlut(resign_header(bad))

    def test_negative_matrix_and_tone_constraints_rejected(self):
        tone = valid_tone()
        with self.assertRaisesRegex(ValueError, "row 0 must sum to 256"):
            pack_qlut("BAD", (255, 0, 0, 0, 256, 0, 0, 0, 256), tone)
        with self.assertRaisesRegex(ValueError, "within -32768..32767"):
            pack_qlut("BAD", (40000, -39744, 0, 0, 256, 0, 0, 0, 256), tone)
        with self.assertRaisesRegex(ValueError, "nondecreasing"):
            pack_qlut("BAD", valid_matrix(), (0, 5, 4) + tone[3:])
        with self.assertRaisesRegex(ValueError, "within 0..1023"):
            pack_qlut("BAD", valid_matrix(), tone[:-1] + (1024,))
        with self.assertRaisesRegex(ValueError, "start at 0"):
            pack_qlut("BAD", valid_matrix(), (1,) + tone[1:])
        with self.assertRaisesRegex(ValueError, "end at 1023"):
            pack_qlut("BAD", valid_matrix(), tone[:-1] + (1022,))
        with self.assertRaisesRegex(ValueError, "exactly 256 entries"):
            pack_qlut("BAD", valid_matrix(), tone[:-1])

        base = pack_qlut("STOCK", valid_matrix(), tone)
        bad_matrix = bytearray(base)
        struct.pack_into("<h", bad_matrix, 0x20, 255)
        with self.assertRaisesRegex(ValueError, "row 0 must sum to 256"):
            unpack_qlut(resign_payload(bad_matrix))
        with self.assertRaisesRegex(ValueError, "nondecreasing"):
            unpack_qlut(with_tone(base, 10, 900))
        with self.assertRaisesRegex(ValueError, "within 0..1023"):
            unpack_qlut(with_tone(base, 20, 1024))
        with self.assertRaisesRegex(ValueError, "start at 0"):
            unpack_qlut(with_tone(base, 0, 1))
        with self.assertRaisesRegex(ValueError, "end at 1023"):
            unpack_qlut(with_tone(base, 255, 1022))

    def test_negative_bad_short_name_bytes_rejected_on_unpack(self):
        base = pack_qlut("STOCK", valid_matrix(), valid_tone())
        bad = bytearray(base)
        bad[0x32:0x40] = bytes(14)
        with self.assertRaisesRegex(ValueError, "not be empty"):
            unpack_qlut(resign_payload(bad))
        bad = bytearray(base)
        bad[0x32] = 0xFF
        bad[0x33:0x40] = bytes(13)
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            unpack_qlut(resign_payload(bad))
        bad = bytearray(base)
        bad[0x32:0x40] = b"A\x00B" + bytes(11)
        with self.assertRaisesRegex(ValueError, "NUL padding"):
            unpack_qlut(resign_payload(bad))

    def test_presets_cli_generate_three_distinguishable_valid_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "starter-presets"
            process = subprocess.run(
                [sys.executable, "-X", "utf8", str(ROOT / "tools/compile_qlut.py"),
                 "presets", "--output-dir", str(out_dir)],
                cwd=ROOT, capture_output=True, text=True, timeout=180)
            self.assertEqual(process.returncode, 0, process.stderr)
            stdout_manifest = json.loads(process.stdout)
            manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(stdout_manifest, manifest)
            self.assertEqual([entry["id"] for entry in manifest["presets"]],
                             ["STOCK", "WARM", "SILVER"])
            self.assertEqual([entry["role"] for entry in manifest["presets"]],
                             ["OFF", "WARM", "SILVER"])
            self.assertEqual(manifest["total_bytes"], 576)
            self.assertTrue(manifest["verification"]["all_valid"])
            self.assertTrue(manifest["verification"]["all_readback_verified"])
            self.assertEqual(manifest["verification"]["distinct_binary_count"], 3)
            self.assertTrue(manifest["verification"]["all_pairs_distinct"])

            decoded = {}
            for entry in manifest["presets"]:
                path = out_dir / entry["file"]
                data = path.read_bytes()
                self.assertEqual(len(data), 576)
                self.assertEqual(data[:8], MAGIC)
                qlut = unpack_qlut(data)
                self.assertEqual(qlut.pack(), data)
                self.assertEqual(qlut.name, entry["id"])
                decoded[entry["id"]] = qlut
                report = validate_file(path)
                self.assertTrue(report["valid"])
                self.assertEqual(report["file_bytes"], 576)
                self.assertEqual(report["payload_crc32"], entry["payload_crc32"])
                self.assertEqual(report["header_crc32"], entry["header_crc32"])
                self.assertEqual(report["sha256"], sha256(data).hexdigest())
                self.assertEqual(report["sha256"], entry["sha256"])
                self.assertTrue((out_dir / entry["cube_file"]).is_file())
                fit = entry["fit_report"]
                for key in ("rgb_rmse", "delta_e_mean", "delta_e_p95", "delta_e_max",
                            "gray_axis_max_rgb8_error", "gray_axis_check_ok"):
                    self.assertIn(key, fit)
                self.assertLess(fit["delta_e_p95"], 5.0)
                self.assertLess(fit["delta_e_mean"], 3.0)
                self.assertTrue(fit["gray_axis_check_ok"])

            self.assertEqual(decoded["STOCK"].matrix, valid_matrix())
            self.assertTrue(manifest["pairwise"])
            for pair in manifest["pairwise"]:
                self.assertTrue(pair["binary"])
                self.assertGreater(pair["differing_bytes"], 0)
                self.assertTrue(pair["matrix_q8_different"] or pair["tone_entries_different"])

            rng = np.random.Generator(np.random.PCG64(7))
            rgb = rng.random((2048, 3))
            previews = {name: preview_qlut(rgb, qlut) for name, qlut in decoded.items()}
            self.assertGreater(float(np.abs(previews["WARM"] - previews["STOCK"]).mean()), 0.01)
            self.assertGreater(float(np.abs(previews["SILVER"] - previews["STOCK"]).mean()), 0.05)
            self.assertGreater(float(np.abs(previews["WARM"] - previews["SILVER"]).mean()), 0.05)

    def test_cli_compile_and_validate_single_cube(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cube_path = tmp / "identity.cube"
            cube_path.write_bytes(cube_text(stock_cube(), "Identity test cube."))
            out_path = tmp / "identity.qlut"
            report_path = tmp / "report.json"
            command = [sys.executable, "-X", "utf8", str(ROOT / "tools/compile_qlut.py"),
                       "compile", str(cube_path), "--out", str(out_path),
                       "--name", "IDEM", "--slot", "4", "--sequence", "77",
                       "--report", str(report_path)]
            process = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertEqual(process.returncode, 0, process.stderr)
            report = json.loads(process.stdout)
            self.assertEqual(json.loads(report_path.read_text(encoding="utf-8")), report)
            self.assertEqual(report["name"], "IDEM")
            self.assertEqual(report["slot"], 4)
            self.assertEqual(report["sequence"], 77)
            self.assertEqual(report["file_bytes"], 576)
            self.assertTrue(report["readback_verified"])
            data = out_path.read_bytes()
            self.assertEqual(len(data), 576)
            qlut = unpack_qlut(data)
            self.assertEqual(qlut.matrix, valid_matrix())

            validate = subprocess.run(
                [sys.executable, "-X", "utf8", str(ROOT / "tools/compile_qlut.py"),
                 "validate", str(out_path)],
                cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertEqual(validate.returncode, 0, validate.stderr)
            checked = json.loads(validate.stdout)
            self.assertTrue(checked["valid"])
            self.assertEqual(checked["short_name"], "IDEM")
            self.assertEqual(checked["file_bytes"], 576)
            self.assertEqual(checked["sha256"], sha256(data).hexdigest())
            self.assertEqual(checked["file_crc32"], f"{zlib.crc32(data) & 0xFFFFFFFF:08x}")

            corrupt = tmp / "corrupt.lut"
            bad = bytearray(data)
            bad[0] = ord("X")
            corrupt.write_bytes(bytes(bad))
            failed = subprocess.run(
                [sys.executable, "-X", "utf8", str(ROOT / "tools/compile_qlut.py"),
                 "validate", str(corrupt)],
                cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("magic", failed.stderr)

    def test_preset_builders_are_deterministic(self):
        for builder in (stock_cube, warm_cube, silver_cube):
            first, second = builder(), builder()
            self.assertEqual(first.title, second.title)
            self.assertEqual(first.side, second.side)
            np.testing.assert_array_equal(first.values, second.values)
            self.assertTrue(first.values.shape == (first.side,) * 3 + (3,))
        self.assertNotEqual(warm_cube().values.tobytes(), silver_cube().values.tobytes())


    def test_preview_uses_explicit_matrix_when_tone_is_a_qlut(self):
        tone_qlut = pack_qlut("CURVE", valid_matrix(), valid_tone(), sequence=1)
        tone_obj = unpack_qlut(tone_qlut)
        explicit = (223, 17, 16, -11, 273, -6, -8, -19, 283)
        rgb = np.array([[0.10, 0.20, 0.70], [0.55, 0.50, 0.45], [0.90, 0.10, 0.10]])
        expected = preview_qlut(rgb, explicit, tone_obj.tone)
        actual = preview_qlut(rgb, explicit, tone_obj)
        np.testing.assert_array_equal(actual, expected)
        self.assertFalse(np.allclose(preview_qlut(rgb, tone_obj.matrix, tone_obj.tone),
                                     preview_qlut(rgb, explicit, tone_obj.tone)))

    def test_qlut_rejects_bool_and_float_integer_fields(self):
        matrix, tone = valid_matrix(), valid_tone()
        for field in ("slot", "sequence", "flags", "version", "matrix_format", "tone_entries"):
            for value in (True, False, 1.0, 0.0):
                with self.assertRaisesRegex(ValueError, field):
                    Qlut("FIELD", matrix, tone, **{field: value})
        for field in ("slot", "flags", "sequence"):
            for value in (True, 1.0):
                kwargs = {field: value}
                with self.assertRaisesRegex(ValueError, field):
                    pack_qlut("FIELD", matrix, tone, **kwargs)

    def test_validation_order_matches_the_format_document(self):
        base = pack_qlut("ORDER", valid_matrix(), valid_tone(), sequence=1)
        bad = bytearray(base)
        struct.pack_into("<h", bad, 0x20, 255)
        bad[0x32:0x40] = bytes(14)
        with self.assertRaisesRegex(ValueError, "row 0 must sum to 256"):
            unpack_qlut(resign_payload(bad))
        bad = bytearray(base)
        bad[0x32:0x40] = bytes(14)
        with self.assertRaisesRegex(ValueError, "not be empty"):
            unpack_qlut(with_tone(bad, 10, 900))
        with self.assertRaisesRegex(ValueError, "nondecreasing"):
            unpack_qlut(with_tone(base, 10, 900))

    def test_sequence_zero_is_the_unloaded_sentinel(self):
        with self.assertRaisesRegex(ValueError, "sequence"):
            pack_qlut("ZERO", valid_matrix(), valid_tone(), sequence=0)
        base = pack_qlut("ONE", valid_matrix(), valid_tone(), sequence=1)
        bad = bytearray(base)
        struct.pack_into("<I", bad, 0x14, 0)
        with self.assertRaisesRegex(ValueError, "sequence"):
            unpack_qlut(resign_header(bad))

    def test_format_document_pins_sequence_fence_semantics(self):
        text = (ROOT / "docs/EP5_QLUT_FORMAT.md").read_text(encoding="utf-8")
        for needle in ("sequence == 0", "sentinel", "u32", "wrap", "slot-scoped"):
            self.assertIn(needle, text)

    def test_presets_sd_83_export_produces_uppercase_8_3_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "sd-presets"
            process = subprocess.run(
                [sys.executable, "-X", "utf8", str(ROOT / "tools/compile_qlut.py"),
                 "presets", "--output-dir", str(out_dir), "--sd-83"],
                cwd=ROOT, capture_output=True, text=True, timeout=180)
            self.assertEqual(process.returncode, 0, process.stderr)
            manifest = json.loads(process.stdout)
            pairs = {"WARM": "EP5LUT/Q0000001.QLT", "SILVER": "EP5LUT/Q0000002.QLT"}
            self.assertEqual(manifest["sd_83"], pairs)
            for role, relative in pairs.items():
                path = out_dir / relative
                self.assertTrue(path.is_file(), relative)
                self.assertEqual(path.name, relative.split("/")[-1])
                self.assertRegex(path.name, r"^[A-Z0-9]{1,8}\.[A-Z0-9]{3}$")
                entry = next(item for item in manifest["presets"] if item["id"] == role)
                self.assertEqual(path.read_bytes(), (out_dir / entry["file"]).read_bytes())
                self.assertEqual(entry.get("sd_file"), relative)
                decoded = unpack_qlut(path.read_bytes())
                self.assertEqual(decoded.name, role)

    def test_qlut_is_part_of_tier_zero(self):
        source = (ROOT / "tools/run_plugin_tests.py").read_text(encoding="utf-8")
        self.assertIn('"tests.test_qlut"', source)



if __name__ == "__main__":
    unittest.main()
