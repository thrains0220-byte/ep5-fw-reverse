"""Project a display-RGB look onto a stock 256-entry, 10-bit picture tone table.

The display approximation uses v94 CamTables' additive luma change. E-P5
camera-specific transforms before and after this table are unmeasured.
"""
from __future__ import annotations

import numpy as np

from ep5studio.cube import Cube, sample_cube


_WEIGHTS = np.array([0.299, 0.587, 0.114])
_CODES = np.arange(1024) / 1023.0


def _read_table(raw):
    if not isinstance(raw, bytes) or len(raw) != 512:
        raise ValueError("expected exactly 512 bytes of little-endian u16 tone values")
    values = np.frombuffer(raw, dtype="<u2").astype(np.int32)
    if values.max() > 1023 or np.any(np.diff(values) < 0):
        raise ValueError("tone values must be nondecreasing and within 0..1023")
    return values


def _monotone_response(data):
    """Equal-weight isotonic regression by pooling adjacent violated blocks."""
    means, counts = [], []
    for value in data:
        means.append(float(value))
        counts.append(1)
        while len(means) >= 2 and means[-2] > means[-1]:
            count = counts[-2] + counts[-1]
            means[-2:] = [(means[-2] * counts[-2] + means[-1] * counts[-1]) / count]
            counts[-2:] = [count]
    return np.repeat(means, counts)


def _preview(rgb, stock, fitted):
    # Compose by stock output, so equal factory ordinates have equal new
    # ordinates. Interpolate the change from the *quantized* two tables.
    levels, first = np.unique(stock, return_index=True)
    delta = np.interp(rgb @ _WEIGHTS, levels / 1023.0, (fitted[first] - levels) / 1023.0)
    return np.clip(rgb + delta[..., None], 0.0, 1.0)


def _rgb8(rgb):
    # Algebraically identical trilinear paths can differ by a few float ULPs
    # at exactly half an RGB8 code. Give such ties one consistent direction.
    return np.floor(rgb * 255 + 0.5 + 1e-12)


def preview_picture_tone(rgb: np.ndarray, stock_table: bytes, fitted_table: bytes) -> np.ndarray:
    """Preview a fitted table on normalized display RGB, using stock luma as its index."""
    if (not isinstance(rgb, np.ndarray) or not rgb.size or rgb.ndim < 1 or rgb.shape[-1] != 3
            or rgb.dtype.kind != "f" or not np.isfinite(rgb).all() or rgb.min() < 0 or rgb.max() > 1):
        raise ValueError("expected finite normalized floating point RGB")
    stock, fitted = _read_table(stock_table), _read_table(fitted_table)
    if stock[-1] == stock[0] or np.any((np.diff(stock) == 0) & (np.diff(fitted) != 0)):
        raise ValueError("fitted table must be a function of a nonconstant stock response")
    return _preview(rgb, stock, fitted)


def soft_shoulder_cube() -> Cube:
    """Original display-RGB look with lifted shadows and compressed highlights."""
    b, g, r = np.indices((33, 33, 33)) / 32
    rgb = np.stack((r, g, b), axis=-1)
    y = rgb @ _WEIGHTS
    delta = 0.06 * (1 - y)**2 - 0.09 * y**2
    return Cube("Soft shoulder", 33, np.clip(rgb + delta[..., None], 0, 1))


def fit_picture_tone(cube: Cube, stock_table: bytes) -> tuple[bytes, dict]:
    """Compose the cube's neutral response with the factory tone table.

    The source look expects normalized display RGB. Sample its gray axis at
    every 10-bit code, fit a nondecreasing luma response, then evaluate it at
    the original table's output codes. A stock plateau remains a plateau.
    """
    if not isinstance(cube, Cube):
        raise TypeError("expected Cube")
    stock = _read_table(stock_table)
    if stock[-1] == stock[0]:
        raise ValueError("expected a nonconstant factory tone table")
    gray = np.repeat(_CODES[:, None], 3, axis=1)
    source_luma = sample_cube(cube, gray) @ _WEIGHTS
    response = _monotone_response(source_luma)
    fitted = np.rint(1023 * response[stock]).astype(np.int32)
    encoded = fitted.astype("<u2").tobytes()

    seed = 20261208
    rgb = np.random.Generator(np.random.PCG64(seed)).random((65536, 3))
    target8 = _rgb8(sample_cube(cube, rgb))
    error = np.abs(_rgb8(_preview(rgb, stock, fitted)) - target8)
    grey = np.repeat(np.linspace(0, 1, 256)[:, None], 3, axis=1)
    gray_error = np.abs(_rgb8(_preview(grey, stock, fitted)) - _rgb8(sample_cube(cube, grey)))
    b, g, r = np.indices((cube.side,) * 3) / (cube.side - 1)
    nodes = np.stack((r, g, b), axis=-1)
    node_error = np.abs(_rgb8(_preview(nodes, stock, fitted)) - _rgb8(cube.values))
    report = {
        "stock_range": [int(stock[0]), int(stock[-1])],
        "candidate_range": [int(fitted[0]), int(fitted[-1])],
        "changed_entries": int(np.count_nonzero(stock != fitted)),
        "max_10bit_change": int(np.max(np.abs(stock - fitted))),
        "gray_monotone_projection_mean_error_10bit": float(np.abs(source_luma - response).mean() * 1023),
        "training_gray_samples": len(_CODES),
        "validation_sampling": "uniform independent display RGB, NumPy PCG64",
        "validation_seed": seed,
        "validation_sample_count": len(rgb),
        "mean_rgb8_error": float(error.mean()),
        "baseline_mean_rgb8_error": float(np.abs(_rgb8(rgb) - target8).mean()),
        "p95_rgb8_pixel_max_error": float(np.percentile(error.max(axis=1), 95)),
        "max_rgb8_error": int(error.max()),
        "gray_sample_count": len(grey),
        "gray_mean_rgb8_error": float(gray_error.mean()),
        "non_gray_mean_rgb8_error": float(error.mean()),
        "input_grid_side": cube.side,
        "input_grid_max_rgb8_error": int(node_error.max()),
        "model": "Normalized display RGB; additive BT.601 luma change sampled from the "
                 "encoded stock and fitted tables, with RGB gamut clipping. Validation "
                 "uses seeded uniform random RGB, plus a separate gray ramp and source nodes. E-P5 ISP ordering, "
                 "color transforms and physical JPEG output are unverified.",
        "hardware_verified": False,
    }
    return encoded, report
