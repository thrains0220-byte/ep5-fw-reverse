"""Project a normalized display-RGB cube onto the E-P5 RC2 chroma tables."""
from __future__ import annotations

import numpy as np

from ep5studio.cube import Cube, sample_cube
from tools.native_film_curves import KNOT_X, build_table


_KR, _KG, _KB = 0.299, 0.587, 0.114
_X = np.array(KNOT_X)
_ACTIVE = [3, 4, 5, 6, 7]
_PADDED_X = build_table(list(KNOT_X))[:16]


def _components(rgb):
    r, g, b = np.moveaxis(rgb * 255.0, -1, 0)
    y = _KR * r + _KG * g + _KB * b
    cb = 128.0 + (b - y) / (2 * (1 - _KB))
    cr = 128.0 + (r - y) / (2 * (1 - _KR))
    return y, np.clip(cb, 0, 255), np.clip(cr, 0, 255)


def _fit_axis(inputs, targets):
    """Minimize summed chroma squared error over the allowed integer tables.

    Each segment depends on just its two endpoint bytes. A shortest path
    through five layers of 256 values selects the lowest total cost. The
    regression uses the same rounded Q7 slope that build_table will encode.
    """
    levels = np.arange(256, dtype=np.float64)
    start = levels[:, None]
    delta = levels[None, :] - start
    previous = np.zeros(256)
    parents = []
    for lo, hi in zip(_X[:-1], _X[1:]):
        slope = np.rint(delta * 128 / (hi - lo))
        mask = (inputs >= lo) & (inputs < hi)
        z = (inputs[mask] - lo) / 128
        target = targets[mask]
        # Expand sum((start + slope * z - target)**2). The constant
        # sum(target**2) is independent of both endpoint choices.
        cost = (z.size * start**2 + 2 * start * (slope * z.sum() - target.sum())
                + slope**2 * np.sum(z * z) - 2 * slope * np.sum(z * target))
        cost += previous[:, None]
        cost[(slope < 0) | (slope > 255)] = np.inf
        best_start = np.argmin(cost, axis=0)
        parents.append(best_start)
        previous = cost[best_start, np.arange(256)]

    # At the terminal knot the hardware table supplies the last ordinate.
    target = targets[inputs == 255]
    previous += target.size * levels**2 - 2 * levels * target.sum()
    knots = [int(np.argmin(previous))]
    for best_start in reversed(parents):
        knots.append(int(best_start[knots[-1]]))
    return knots[::-1]


def _map_axis(values, table):
    if not isinstance(table, bytes) or len(table) != 49:
        raise ValueError("expected a 49-byte RC2 chroma table")
    fields = np.frombuffer(table, dtype=np.uint8)
    x = fields[_ACTIVE]
    if table[:16] != _PADDED_X:
        raise ValueError("unexpected RC2 chroma knot positions")
    y = fields[16:32][_ACTIVE]
    slope = fields[36:41]  # Four Q7 segments, then the flat terminal segment.
    segment = np.searchsorted(x, values, side="right") - 1
    return np.clip(y[segment] + slope[segment] * ((values - x[segment]) / 128), 0, 255)


def _apply_tables(rgb, cb_table, cr_table):
    _, cb, cr = _components(rgb)
    cb_new = _map_axis(cb, cb_table)
    cr_new = _map_axis(cr, cr_table)
    # Apply chroma changes to the original RGB. This retains the input
    # exactly for identity tables, including saturated RGB endpoints whose
    # theoretical full-range chroma lies a half code above 255.
    dr = 2 * (1 - _KR) * (cr_new - cr)
    db = 2 * (1 - _KB) * (cb_new - cb)
    dg = -(_KR * dr + _KB * db) / _KG
    result = np.clip(rgb + np.stack((dr, dg, db), axis=-1) / 255.0, 0, 1)
    return result, cb_new, cr_new


def preview_native_chroma(rgb: np.ndarray, cb_table: bytes, cr_table: bytes) -> np.ndarray:
    """Preview the two encoded tables on normalized display RGB at constant input luma."""
    if (not isinstance(rgb, np.ndarray) or rgb.dtype.kind != "f" or rgb.ndim < 1
            or rgb.shape[-1] != 3 or not np.isfinite(rgb).all()
            or np.any(rgb < 0) or np.any(rgb > 1)):
        raise ValueError("expected finite float RGB array [...,3] in [0,1]")
    return _apply_tables(rgb.astype(np.float64, copy=False), cb_table, cr_table)[0]


def _rgb_grid(levels):
    return np.stack(np.meshgrid(levels, levels, levels, indexing="ij"), axis=-1).reshape(-1, 3)


def fit_native_chroma(cube: Cube) -> tuple[bytes, bytes, dict]:
    """Return Cb/Cr tables and held-out RGB errors against the full source cube."""
    if not isinstance(cube, Cube):
        raise TypeError("expected Cube")
    # Fit at cell centers, then score a separate endpoint-inclusive lattice.
    side = max(32, cube.side - 1)
    train = _rgb_grid((np.arange(side) + 0.5) / side)
    _, cb, cr = _components(train)
    _, target_cb, target_cr = _components(sample_cube(cube, train))
    cb_knots = _fit_axis(cb, target_cb)
    cr_knots = _fit_axis(cr, target_cr)
    cb_table = build_table(cb_knots)
    cr_table = build_table(cr_knots)

    rgb = _rgb_grid(np.linspace(0, 1, side + 1))
    target = sample_cube(cube, rgb)
    fitted, cb_new, cr_new = _apply_tables(rgb, cb_table, cr_table)
    target_y, target_cb, target_cr = _components(target)
    target8 = np.rint(target * 255)
    error = np.abs(np.rint(fitted * 255) - target8)
    report = {
        "cb_knots": cb_knots,
        "cr_knots": cr_knots,
        "training_grid_side": side,
        "validation_grid_side": side + 1,
        "validation_sample_count": len(rgb),
        "mean_rgb8_error": float(error.mean()),
        "max_rgb8_error": int(error.max()),
        "p95_rgb8_pixel_max_error": float(np.percentile(error.max(axis=1), 95)),
        "baseline_mean_rgb8_error": float(np.abs(np.rint(rgb * 255) - target8).mean()),
        "mean_target_luma_change": float(np.abs(target_y - _components(rgb)[0]).mean()),
        "mean_cb_error": float(np.abs(cb_new - target_cb).mean()),
        "mean_cr_error": float(np.abs(cr_new - target_cr).mean()),
        "model": "Normalized display RGB, full-range BT.601, independent Cb/Cr and "
                 "constant input luma. Encoded Q7 slopes evaluated in floating point. "
                 "RGB clipped and rounded to 8-bit for comparison. Factory ART processing "
                 "and JPEG compression are outside the model.",
        "camera_calibrated": False,
    }
    return cb_table, cr_table, report
