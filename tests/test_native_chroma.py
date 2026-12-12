import unittest
from pathlib import Path

import numpy as np

from ep5studio.cube import Cube
from ep5studio.native_chroma import fit_native_chroma, preview_native_chroma
from tools.native_film_curves import build_table

SESSIONS = Path(__file__).resolve().parents[1] / "sessions"
STOCK_JPEG = SESSIONS / "mtp-stock-validation-20261113-01" / "PB130090.JPG"
RC2_JPEG = SESSIONS / "mtp-rc2-validation-20261113-01" / "PB130086.JPG"


def make_cube(transform, side=2):
    b, g, r = np.indices((side, side, side), dtype=np.float64) / (side - 1)
    rgb = np.stack((r, g, b), axis=-1)
    return Cube("fixture", side, transform(rgb))


def desaturate(rgb):
    y = rgb @ [0.299, 0.587, 0.114]
    return 0.5 * rgb + 0.5 * y[..., None]


class NativeChromaTests(unittest.TestCase):
    def test_identity_reproduces_both_factory_tables_and_rgb_endpoints(self):
        cb, cr, report = fit_native_chroma(make_cube(lambda rgb: rgb))
        x = bytes([0] * 4 + [64, 128, 192] + [255] * 9)
        factory = x + x + bytes([0] * 4 + [128] * 4 + [0] * 9)
        self.assertEqual(cb, factory)
        self.assertEqual(cr, factory)
        self.assertEqual(report["mean_rgb8_error"], 0)
        self.assertEqual(report["baseline_mean_rgb8_error"], 0)
        endpoints = np.eye(3)
        np.testing.assert_array_equal(preview_native_chroma(endpoints, cb, cr), endpoints)

    def test_low_saturation_cube_has_small_held_out_error(self):
        cb, cr, report = fit_native_chroma(make_cube(desaturate))
        self.assertEqual(report["validation_sample_count"], 33**3)
        self.assertFalse(report["camera_calibrated"])
        self.assertLess(report["mean_rgb8_error"], 0.2)
        self.assertLessEqual(report["max_rgb8_error"], 2)
        self.assertGreater(report["baseline_mean_rgb8_error"], 20)
        self.assertLess(report["mean_target_luma_change"], 0.01)
        rgb = np.array([[0.13, 0.57, 0.82], [0.73, 0.48, 0.21]])
        np.testing.assert_allclose(preview_native_chroma(rgb, cb, cr), desaturate(rgb), atol=1/255)

    def test_preview_uses_rc2_q7_segment_slopes(self):
        points = [40, 74, 128, 182, 215]
        rc2 = build_table(points)
        self.assertEqual(list(rc2[36:40]), [68, 108, 108, 67])
        # A blue-rich RGB sample stays in the final segment (Cb between
        # 192 and 255). Its quantized Q7 slope differs from ideal interpolation.
        rgb = np.array([0.12, 0.13, 0.82])
        y = rgb @ [0.299, 0.587, 0.114]
        cb = 128 + (rgb[2] - y) * 255 / 1.772
        predicted_cb = 182 + (cb - 192) * 67 / 128
        result = preview_native_chroma(rgb, rc2, build_table([0, 64, 128, 192, 255]))
        self.assertAlmostEqual(result[2], rgb[2] + 1.772 * (predicted_cb - cb) / 255)

    def test_hue_permutation_and_luma_transform_keep_visible_residuals(self):
        for transform in (lambda rgb: rgb[..., [1, 2, 0]], lambda rgb: rgb / 2):
            with self.subTest(transform=transform):
                cb, cr, report = fit_native_chroma(make_cube(transform))
                self.assertGreater(report["mean_rgb8_error"], 20)
                self.assertGreater(report["mean_target_luma_change"], 20)
                self.assertGreater(report["p95_rgb8_pixel_max_error"], 50)
                for table in (cb, cr):
                    knots = np.array([table[19], *table[20:24]], dtype=int)
                    slopes = np.rint(np.diff(knots) * 128 / np.diff([0, 64, 128, 192, 255]))
                    np.testing.assert_array_equal(slopes, list(table[36:40]))
                    self.assertTrue(np.all((slopes >= 0) & (slopes <= 255)))

    def test_invalid_inputs_fail_clearly(self):
        with self.assertRaises(TypeError):
            fit_native_chroma(None)
        table = build_table([0, 64, 128, 192, 255])
        with self.assertRaises(ValueError):
            preview_native_chroma(np.array([np.nan, 0, 1]), table, table)
        with self.assertRaises(ValueError):
            preview_native_chroma(np.zeros(3), bytes(49), table)

    @unittest.skipUnless(STOCK_JPEG.is_file() and RC2_JPEG.is_file(), "owner's local JPEG pair required")
    def test_historical_same_orf_jpegs_improve_with_known_rc2_curve(self):
        from PIL import Image

        # Both JPEGs are on-camera developments of PB130080.ORF. Check one
        # fixed pixel per 4x4 region; the owner photos stay outside the repo.
        with Image.open(STOCK_JPEG) as image:
            stock = np.asarray(image.convert("RGB"))[::4, ::4].astype(float)
        with Image.open(RC2_JPEG) as image:
            actual = np.asarray(image.convert("RGB"))[::4, ::4].astype(float)
        rc2 = build_table([40, 74, 128, 182, 215])
        predicted = np.rint(preview_native_chroma(stock / 255, rc2, rc2) * 255)
        residual = np.abs(actual - predicted)
        self.assertLess(residual.mean(), np.abs(stock - actual).mean() / 3)
        self.assertLessEqual(np.percentile(residual.max(axis=-1), 95), 5)
