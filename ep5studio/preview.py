"""Desktop RGB preview of the E-P5 experimental 17³/33³ samplers (not the native ISP)."""
import numpy as np

from .cube import Cube, sample_cube
from .wire import TABLE_BYTES_BY_SIDE

_STEPS33 = np.array([3, 99, 3267], dtype=np.int64)


def _sample33(lut: np.ndarray, rgb16: np.ndarray) -> np.ndarray:
    """Mirror firmware/lut.c:ep5_lut33_sample16 for lut[side³,3] and [N,3] RGB16."""
    if (not isinstance(rgb16, np.ndarray) or rgb16.ndim != 2 or rgb16.shape[1] != 3
            or rgb16.dtype.kind not in "iu" or rgb16.min() < 0 or rgb16.max() > 65535):
        raise ValueError("expected an [N,3] integer RGB16 array")
    src = rgb16.astype(np.int64, copy=False)
    cell = src >> 11
    frac = ((src & 2047) << 5) + cell
    base = cell @ _STEPS33 // 3
    # Descending fractional order, stable for equal fractions like the C loop.
    order = np.argsort(-frac, axis=1, kind="stable")
    frac = np.take_along_axis(frac, order, axis=1)
    step = _STEPS33[order] // 3
    index = np.empty((len(src), 4), dtype=np.int64)
    index[:, 0] = base
    index[:, 1] = index[:, 0] + step[:, 0]
    index[:, 2] = index[:, 1] + step[:, 1]
    index[:, 3] = index[:, 2] + step[:, 2]
    if index.min() < 0 or index.max() >= len(lut):
        raise ValueError("33-point cell left the table")
    a, b, c, d = (lut[index[:, i]] for i in range(4))
    f0, f1, f2 = frac[:, 0:1], frac[:, 1:2], frac[:, 2:3]
    total = (a * (65535 - f0) + b * (f0 - f1) + c * (f1 - f2) + d * f2 + 32767)
    return (total + 1 + (total >> 16)) >> 16


def sample33_rgb16(table: bytes, rgb16: np.ndarray) -> np.ndarray:
    """Mirror firmware/lut.c:ep5_lut33_sample16 for an [N,3] RGB16 array."""
    if not isinstance(table, bytes) or len(table) != TABLE_BYTES_BY_SIDE[33]:
        raise ValueError("expected a 215622-byte RGB16LE 33-point table "
                         "(215646-byte EP5LUT01 asset file)")
    return _sample33(np.frombuffer(table, dtype="<u2").reshape(-1, 3), rgb16)


def preview_rgb8(pixels: np.ndarray, table: bytes, amount_q8: int = 256) -> np.ndarray:
    """Mirror lut.c's interpolation and film.c's signed Q8 delta on RGB8."""
    if (not isinstance(pixels, np.ndarray) or pixels.dtype != np.uint8 or pixels.ndim != 3
            or pixels.shape[2] != 3 or min(pixels.shape[:2]) < 1):
        raise ValueError("expected a nonempty uint8 RGB image [H,W,3]")
    if not isinstance(table, bytes) or len(table) not in TABLE_BYTES_BY_SIDE.values():
        raise ValueError("expected a 29478- or 215622-byte RGB16LE table "
                         "(asset files are 24 B larger: 29502 / 215646 bytes)")
    if type(amount_q8) is not int or not 0 <= amount_q8 <= 256:
        raise ValueError("strength must be an integer from 0 through 256")
    if amount_q8 == 0:
        return pixels.copy()
    side = next(s for s, n in TABLE_BYTES_BY_SIDE.items() if n == len(table))
    lut = np.frombuffer(table, dtype="<u2").reshape(-1, 3)
    src = pixels.reshape(-1, 3)
    dest = np.empty(src.shape, dtype=np.uint8)
    for start in range(0, len(src), 65536):
        rgb16 = src[start:start+65536].astype(np.int64) * 257
        if side == 33:
            out = _sample33(lut, rgb16)
        else:
            grid = lut.reshape(side, side, side, 3)
            pos = rgb16 * 16
            cell = np.minimum(pos // 65535, 15)
            r, g, b = cell.T
            fr, fg, fb = (v[:, None] for v in (pos - cell * 65535).T)
            def lerp(a, b, f):
                return (a * (65535 - f) + b * f + 32767) // 65535
            def plane(b):
                return lerp(lerp(grid[b, g, r], grid[b, g, r+1], fr),
                            lerp(grid[b, g+1, r], grid[b, g+1, r+1], fr), fg)
            out = lerp(plane(b), plane(b+1), fb)
        if amount_q8 != 256:
            delta = (out - rgb16) * amount_q8
            out = rgb16 + np.sign(delta) * ((np.abs(delta) + 128) // 256)
        dest[start:start+len(out)] = (out + 128) // 257
    return dest.reshape(pixels.shape)


def resample_report(cube: Cube, table: bytes) -> dict:
    """Measure the table against the source at fixed RGB8 locations (including endpoints)."""
    if not isinstance(cube, Cube):
        raise TypeError("expected Cube")
    if len(table) not in TABLE_BYTES_BY_SIDE.values():
        raise ValueError("expected a 17- or 33-point RGB16LE table")
    side = next(s for s, n in TABLE_BYTES_BY_SIDE.items() if n == len(table))
    n = max(side, cube.side)
    levels = np.rint(np.linspace(0, 255, n)).astype(np.uint8)
    b, g, r = np.meshgrid(levels, levels, levels, indexing="ij")
    samples = np.stack((r, g, b), axis=-1).reshape(n*n, n, 3)
    preview = preview_rgb8(samples, table)
    ideal = np.rint(sample_cube(cube, samples.astype(np.float64)/255.0)*255.0)
    diff = np.abs(preview.astype(np.float64) - ideal)
    return {"metric": f"source cube vs RGB8 preview of compiled {side}-grid table",
            "lut_side": side, "sample_grid_side": n, "sample_count": n**3,
            "max_rgb8_error": int(diff.max()), "mean_rgb8_error": float(diff.mean()),
            "camera_calibrated": False}
