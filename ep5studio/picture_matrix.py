"""Fit neutral-preserving RGB matrices in signed Q7 or Q8 fixed point."""
from __future__ import annotations

import numpy as np

from ep5studio.cube import Cube, sample_cube


def red_blue_mix_cube() -> Cube:
    """A reproducible neutral-preserving look with blue in reds and red in blues."""
    b, g, r = np.indices((2, 2, 2), dtype=float)
    return Cube("Red-blue mix", 2, np.stack(((7*r + b)/8, g, (r + 3*b)/4), axis=-1))


def _decode(table, fraction_bits):
    if type(fraction_bits) is not int or fraction_bits not in (7, 8):
        raise ValueError("expected Q7 or Q8 matrix")
    if not isinstance(table, bytes) or len(table) != 18:
        raise ValueError("expected nine little-endian signed coefficients")
    coeff = np.frombuffer(table, dtype="<i2").reshape(3, 3)
    if np.any(coeff.sum(axis=1) != 2**fraction_bits):
        raise ValueError("each matrix row must sum to one in the selected Q format")
    return coeff / 2**fraction_bits


def preview_picture_matrix(rgb: np.ndarray, table: bytes, *, fraction_bits: int = 7) -> np.ndarray:
    """Apply the whole table to normalized pre-matrix RGB and clip to gamut."""
    if (not isinstance(rgb, np.ndarray) or rgb.ndim < 1 or rgb.shape[-1] != 3 or not rgb.size
            or rgb.dtype.kind != "f" or not np.isfinite(rgb).all() or rgb.min() < 0 or rgb.max() > 1):
        raise ValueError("expected finite normalized floating point RGB")
    return np.clip(rgb @ _decode(table, fraction_bits).T, 0, 1)


def _grid(levels):
    return np.stack(np.meshgrid(levels, levels, levels, indexing="ij"), axis=-1).reshape(-1, 3)


def _rgb8(rgb):
    return np.floor(rgb * 255 + 0.5 + 1e-12)


def fit_picture_matrix(cube: Cube, stock_table: bytes | None = None, *,
                       fraction_bits: int = 7) -> tuple[bytes, dict]:
    """Fit a look on rendered RGB, compose look @ stock, and quantize once.

    Each row predicts B + a*(R-B) + b*(G-B). Unit row sums fix both black
    and neutral gray. Largest-remainder rounding selects the closest integer
    row to each composed row in coefficient space. An omitted stock table
    uses the identity, which fits a replacement look on the input directly.
    """
    if not isinstance(cube, Cube):
        raise TypeError("expected Cube")
    if type(fraction_bits) is not int or fraction_bits not in (7, 8):
        raise ValueError("expected Q7 or Q8 matrix")
    scale = 2**fraction_bits
    stock = np.eye(3) if stock_table is None else _decode(stock_table, fraction_bits)
    side = max(33, cube.side)
    train = _grid(np.linspace(0, 1, side))
    design = train[:, :2] - train[:, 2:]
    target = sample_cube(cube, train)
    two, *_ = np.linalg.lstsq(design, target - train[:, 2:], rcond=None)
    look_matrix = np.column_stack((two.T, 1 - two.sum(axis=0)))
    continuous = (look_matrix @ stock) * scale
    coeff = np.floor(continuous).astype(int)
    for row in range(3):
        count = scale - int(coeff[row].sum())
        order = np.argsort(-(continuous[row] - coeff[row]), kind="stable")
        coeff[row, order[:count]] += 1
    if np.any(coeff < -32768) or np.any(coeff > 32767) or np.any(coeff.sum(axis=1) != scale):
        raise ValueError("fitted coefficients exceed signed row constraints")
    table = coeff.astype("<i2").tobytes()

    # Cell centers alone can completely cancel a LUT whose vertices
    # alternate between two unrelated looks. Check three populations.
    seed = 20261208
    rgb = np.random.Generator(np.random.PCG64(seed)).random((65536, 3))
    stock_rgb = np.clip(rgb @ stock.T, 0, 1)
    ideal = _rgb8(sample_cube(cube, stock_rgb))
    actual = _rgb8(preview_picture_matrix(rgb, table, fraction_bits=fraction_bits))
    error = np.abs(ideal - actual)
    grey = np.repeat(np.linspace(0, 1, 256)[:, None], 3, axis=1)
    gray_target = _rgb8(sample_cube(cube, grey))
    gray_error = np.abs(gray_target - _rgb8(grey))  # All encoded rows have unit sum.
    nodes = _grid(np.linspace(0, 1, cube.side))
    target_nodes = _rgb8(sample_cube(cube, np.clip(nodes @ stock.T, 0, 1)))
    packed_nodes = _rgb8(preview_picture_matrix(nodes, table, fraction_bits=fraction_bits))
    # Also measure the look at *exact source LUT vertices*, before stock
    # composition. These need not be reachable through an arbitrary stock matrix.
    source_target = _rgb8(cube.values.transpose(2, 1, 0, 3).reshape(-1, 3))
    look_nodes = _rgb8(np.clip(nodes @ look_matrix.T, 0, 1))
    before_clip = rgb @ (coeff.T / scale)
    report = {
        f"matrix_q{fraction_bits}": coeff.tolist(),
        "fraction_bits": fraction_bits,
        "stock_coefficients": np.rint(stock * scale).astype(int).tolist(),
        "look_matrix": look_matrix.tolist(),
        "training_grid_side": side,
        "validation_sampling": "uniform independent pre-stock RGB, NumPy PCG64",
        "validation_seed": seed,
        "validation_sample_count": len(rgb),
        "mean_rgb8_error": float(error.mean()),
        "baseline_mean_rgb8_error": float(np.abs(_rgb8(stock_rgb) - ideal).mean()),
        "p95_rgb8_pixel_max_error": float(np.percentile(error.max(axis=1), 95)),
        "max_rgb8_error": int(error.max()),
        "gray_sample_count": len(grey),
        "gray_mean_rgb8_error": float(gray_error.mean()),
        "non_gray_mean_rgb8_error": float(error.mean()),
        "input_grid_side": cube.side,
        "input_grid_max_rgb8_error": int(np.abs(target_nodes - packed_nodes).max()),
        "source_grid_look_max_rgb8_error": int(np.abs(source_target - look_nodes).max()),
        "max_target_gray_channel_spread_rgb8": int(np.max(np.ptp(gray_target, axis=1))),
        "fraction_pixels_requiring_clip": float(np.mean(np.any((before_clip < 0) | (before_clip > 1), axis=1))),
        "model": "Stock-relative display-RGB fit. Rows are output RGB, columns input RGB. "
                 "Compose look @ stock before quantization. Validation compares the clipped "
                 "composed output to the source cube applied to clipped stock RGB. Neutral "
                 "gray and black are preserved. Identical RGB basis across matrix and JPEG, "
                 "channel ordering, processing order and actual camera clipping are unverified.",
        "hardware_verified": False,
    }
    return table, report
