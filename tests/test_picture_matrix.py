import unittest

import numpy as np

from ep5studio.cube import Cube
from ep5studio.picture_matrix import fit_picture_matrix, preview_picture_matrix, red_blue_mix_cube


def make_cube(transform):
    b, g, r = np.indices((2, 2, 2), dtype=float)
    return Cube("matrix-test", 2, transform(np.stack((r, g, b), axis=-1)))


class PictureMatrixTests(unittest.TestCase):
    def test_identity_reproduces_factory_middle_slot(self):
        table, report = fit_picture_matrix(make_cube(lambda x: x))
        self.assertEqual(table, (np.eye(3, dtype="<i2") * 128).tobytes())
        self.assertEqual(report["mean_rgb8_error"], 0)
        self.assertEqual(report["baseline_mean_rgb8_error"], 0)

    def test_asymmetric_red_blue_mix_checks_rows_axes_and_quantization(self):
        table, report = fit_picture_matrix(red_blue_mix_cube())
        self.assertEqual(report["matrix_q7"], [[112, 0, 16], [0, 128, 0], [32, 0, 96]])
        rgb = np.array([[1., 0., 0.], [0., 0., 1.], [.42, .42, .42]])
        predicted = preview_picture_matrix(rgb, table)
        np.testing.assert_allclose(predicted, [[.875, 0, .25], [.125, 0, .75], [.42]*3])
        self.assertEqual(report["mean_rgb8_error"], 0)
        self.assertGreater(report["baseline_mean_rgb8_error"], 5)
        self.assertFalse(report["hardware_verified"])

    def test_neutral_tint_and_nonlinear_target_expose_residual(self):
        table, report = fit_picture_matrix(make_cube(lambda x: 0.6*x + [0.35, 0.10, 0.15]))
        coeff = np.frombuffer(table, dtype="<i2").reshape(3, 3)
        np.testing.assert_array_equal(coeff.sum(axis=1), [128]*3)
        self.assertGreater(report["max_target_gray_channel_spread_rgb8"], 50)
        self.assertGreater(report["gray_mean_rgb8_error"], 20)
        self.assertGreater(report["p95_rgb8_pixel_max_error"], 35)
        table, report = fit_picture_matrix(make_cube(lambda x: 1-x))
        self.assertGreater(report["mean_rgb8_error"], 25)
        self.assertGreater(report["max_rgb8_error"], 200)

    def test_signed_saturation_and_output_clipping(self):
        factory_plus1 = np.array([[137,-8,-1],[-4,133,-1],[-4,-8,140]], dtype="<i2").tobytes()
        rgb = np.array([[1.,0.,0.], [.2,.2,.2], [.5,.2,.2]])
        out = preview_picture_matrix(rgb, factory_plus1)
        np.testing.assert_allclose(out[0], rgb[0])
        np.testing.assert_allclose(out[1], rgb[1])
        self.assertGreater(out[2,0], rgb[2,0])
        self.assertLess(out[2,1], rgb[2,1])

    def test_q8_identity_preserves_factory_coefficients_and_clipped_reference(self):
        stock = np.array([[273, -14, -3], [-7, 266, -3], [-7, -14, 277]], dtype="<i2")
        table, report = fit_picture_matrix(make_cube(lambda x: x), stock.tobytes(), fraction_bits=8)
        self.assertEqual(table, stock.tobytes())
        self.assertEqual(report["matrix_q8"], stock.tolist())
        self.assertEqual(report["baseline_mean_rgb8_error"], 0)
        self.assertEqual(report["mean_rgb8_error"], 0)
        self.assertGreater(report["fraction_pixels_requiring_clip"], 0)

    def test_alternating_cube_cannot_hide_its_vertex_errors_at_cell_centers(self):
        indices = np.indices((33, 33, 33))
        b, g, r = indices / 32
        rgb = np.stack((r, g, b), axis=-1)
        alternates = (indices.sum(axis=0) % 2)[..., None]
        cube = Cube("Alternating", 33, np.where(alternates, rgb[..., ::-1], rgb))
        _, report = fit_picture_matrix(cube)
        self.assertGreater(report["mean_rgb8_error"], 3)
        self.assertGreaterEqual(report["input_grid_max_rgb8_error"], 127)
        self.assertGreaterEqual(report["source_grid_look_max_rgb8_error"], 127)
        self.assertEqual(report["gray_mean_rgb8_error"], 0)
        self.assertEqual(report["validation_sample_count"], 65536)

    def test_q8_composes_noncommuting_look_after_stock_and_quantizes_once(self):
        # Mixed channel bases make reversed multiplication measurably wrong.
        stock = np.array([[225, 31, 0], [5, 217, 34], [0, 2, 254]], dtype="<i2")
        look = np.array([[.875, 0, .125], [0, 1, 0], [.25, 0, .75]])
        table, report = fit_picture_matrix(red_blue_mix_cube(), stock.tobytes(), fraction_bits=8)
        coeff = np.frombuffer(table, dtype="<i2").reshape(3, 3)
        np.testing.assert_array_equal(coeff.sum(axis=1), [256] * 3)
        np.testing.assert_allclose(coeff, look @ stock, atol=1)
        self.assertGreater(np.max(np.abs(coeff - stock @ look)), 3)
        self.assertLess(report["mean_rgb8_error"], 0.5)
        self.assertGreater(report["baseline_mean_rgb8_error"], 5)
        rgb = np.array([[0.82, 0.29, 0.15]])
        np.testing.assert_allclose(preview_picture_matrix(rgb, table, fraction_bits=8),
                                   rgb @ (stock.T / 256) @ look.T, atol=2/255)

    def test_invalid_input(self):
        with self.assertRaises(TypeError):
            fit_picture_matrix(None)
        with self.assertRaises(ValueError):
            preview_picture_matrix(np.ones(3), bytes(18))
        with self.assertRaises(ValueError):
            preview_picture_matrix(np.ones(3), bytes(17))
        with self.assertRaises(ValueError):
            fit_picture_matrix(red_blue_mix_cube(), bytes(18), fraction_bits=8)
        with self.assertRaises(ValueError):
            fit_picture_matrix(red_blue_mix_cube(), fraction_bits=15)
