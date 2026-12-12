import unittest

import numpy as np

from ep5studio.cube import Cube
from ep5studio.picture_tone import fit_picture_tone, preview_picture_tone, soft_shoulder_cube


def make_cube(transform):
    b, g, r = np.indices((2, 2, 2), dtype=float)
    return Cube("test", 2, transform(np.stack((r, g, b), axis=-1)))


# Nonlinear, with repeated low codes and finite headroom at both ends.
STOCK = np.rint(15 + 995 * (np.arange(256) / 255)**1.6).astype("<u2").tobytes()


class PictureToneTests(unittest.TestCase):
    def test_identity_preserves_nonlinear_factory_curve_and_display(self):
        result, report = fit_picture_tone(make_cube(lambda x: x), STOCK)
        self.assertEqual(result, STOCK)
        self.assertEqual(report["changed_entries"], 0)
        self.assertEqual(report["mean_rgb8_error"], 0)
        self.assertEqual(report["baseline_mean_rgb8_error"], 0)
        self.assertEqual(report["input_grid_max_rgb8_error"], 0)
        self.assertEqual(report["gray_sample_count"], 256)
        self.assertEqual(report["validation_sample_count"], 65536)
        rgb = np.eye(3, dtype=float)
        np.testing.assert_array_equal(preview_picture_tone(rgb, STOCK, result), rgb)

    def test_linear_look_is_composed_at_stock_output_codes(self):
        # Composing on the 256 uniform input indices instead would destroy
        # the factory's original toe and fail this full-table comparison.
        cube = make_cube(lambda rgb: 0.1 + 0.75 * rgb)
        result, report = fit_picture_tone(cube, STOCK)
        stock = np.frombuffer(STOCK, dtype="<u2").astype(float)
        expected = 0.1 * 1023 + 0.75 * stock
        np.testing.assert_allclose(np.frombuffer(result, dtype="<u2"), expected, atol=0.5)
        self.assertEqual(report["stock_range"], [15, 1010])
        self.assertLess(report["gray_mean_rgb8_error"], 0.2)
        self.assertGreater(report["non_gray_mean_rgb8_error"], 2)

    def test_soft_shoulder_is_visible_and_matches_the_display_approximation(self):
        result, report = fit_picture_tone(soft_shoulder_cube(), STOCK)
        values = np.frombuffer(result, dtype="<u2").astype(int)
        self.assertTrue(np.all(np.diff(values) >= 0))
        self.assertGreater(report["candidate_range"][0], 50)
        self.assertLess(report["candidate_range"][1], 950)
        self.assertGreater(report["baseline_mean_rgb8_error"], 3)
        self.assertLess(report["mean_rgb8_error"], 0.2)
        self.assertLessEqual(report["p95_rgb8_pixel_max_error"], 1)
        self.assertFalse(report["hardware_verified"])
        self.assertEqual(soft_shoulder_cube().values.tobytes(), soft_shoulder_cube().values.tobytes())

    def test_nonmonotonic_and_chromatic_targets_report_residual(self):
        result, report = fit_picture_tone(make_cube(lambda x: 1 - x), STOCK)
        values = np.frombuffer(result, dtype="<u2").astype(int)
        self.assertTrue(np.all(np.diff(values) >= 0))
        self.assertLessEqual(values.max() - values.min(), 1)
        self.assertGreater(report["gray_monotone_projection_mean_error_10bit"], 200)
        result, report = fit_picture_tone(make_cube(lambda x: x[..., ::-1]), STOCK)
        self.assertEqual(result, STOCK)
        self.assertEqual(report["gray_mean_rgb8_error"], 0)
        self.assertGreater(report["non_gray_mean_rgb8_error"], 40)
        self.assertEqual(report["mean_rgb8_error"], report["baseline_mean_rgb8_error"])

    def test_invalid_factory_tables_and_cube_are_rejected(self):
        cube = soft_shoulder_cube()
        for table in (STOCK[:-1], STOCK[::-1], bytes(512), b"\xff\xff" * 256,
                      np.arange(255, -1, -1, dtype="<u2").tobytes()):
            with self.subTest(), self.assertRaises(ValueError):
                fit_picture_tone(cube, table)
        with self.assertRaises(TypeError):
            fit_picture_tone(None, STOCK)
