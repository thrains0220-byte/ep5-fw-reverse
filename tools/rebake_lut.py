#!/usr/bin/env python3
"""Reproducibly rebake a normalized .cube into an EP5 RGB16LE table.

The default output is the legacy raw red-fastest table (no header).  With
--asset-number it is wrapped in the existing EP5LUT01 asset format.  This tool
never changes the runtime interpolation selected by the table length: 17^3 is
trilinear and 33^3 is tetrahedral.  The JSON report records the colour contract,
both SHA-256 digests, and resampling/quantization error; it is evidence, not a
camera calibration or a signature.
"""
import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.compile_lut import compile_cube  # noqa: E402

TOOL_VERSION = "ep5-rebake/1"
TARGET_SIDES = (17, 33)
# EP5LUT01 encoding 1 means display-referred sRGB RGB16.  It is not an
# interpolation selector.  Freeze the legacy side -> kernel mapping here and
# in golden tests; changing 17^3 requires a new versioned asset contract.
KERNEL_CONTRACT = {
    "asset_magic": "EP5LUT01",
    "encoding": 1,
    "encoding_name": "display-referred sRGB RGB16LE",
    "axis_order": "red-fastest [blue, green, red, channel]",
    "interpolation_by_side": {"17": "trilinear", "33": "tetrahedral"},
}


@dataclass(frozen=True)
class Rebake:
    table: bytes
    report: dict


def _quantize(values):
    import numpy as np

    # np.rint is round-to-nearest, ties-to-even, matching the legacy compiler.
    return np.rint(np.asarray(values, dtype=np.float64) * 65535).astype("<u2")


def _sample_float(values, source_side, target_side):
    import numpy as np

    """Independent scalar float64 trilinear reference, red fastest."""
    source = np.asarray(values, dtype=np.float64).reshape(source_side, source_side, source_side, 3)
    result = np.empty((target_side, target_side, target_side, 3), dtype=np.float64)
    for b in range(target_side):
        z = b * (source_side - 1) / (target_side - 1)
        b0 = min(int(z), source_side - 2)
        fb = z - b0
        for g in range(target_side):
            y = g * (source_side - 1) / (target_side - 1)
            g0 = min(int(y), source_side - 2)
            fg = y - g0
            for r in range(target_side):
                x = r * (source_side - 1) / (target_side - 1)
                r0 = min(int(x), source_side - 2)
                fr = x - r0
                low = source[b0, g0, r0] * (1 - fr) + source[b0, g0, r0 + 1] * fr
                high = source[b0, g0 + 1, r0] * (1 - fr) + source[b0, g0 + 1, r0 + 1] * fr
                middle = low * (1 - fg) + high * fg
                low = source[b0 + 1, g0, r0] * (1 - fr) + source[b0 + 1, g0, r0 + 1] * fr
                high = source[b0 + 1, g0 + 1, r0] * (1 - fr) + source[b0 + 1, g0 + 1, r0 + 1] * fr
                result[b, g, r] = middle * (1 - fb) + (low * (1 - fg) + high * fg) * fb
    return result


def _round_ratio(numerator, denominator=65535):
    """C's (n + denominator/2 + correction) / denominator for n >= 0."""
    return (numerator + denominator // 2 + 1 + (numerator >> 16)) >> 16


def _lerp16(a, b, fraction):
    # Exact equivalent of firmware/lut.c lerp(), including its final divide.
    return _round_ratio(((a << 16) - a) + (b - a) * fraction)


def sample_integer16(table, side, rgb):
    """Independent integer reference for the frozen 17^3/33^3 runtime sampler.

    table is a flat sequence of uint16 values in red-fastest RGB order; rgb is
    three uint16 codes.  This deliberately mirrors production arithmetic, not
    the float resampler, so host/native parity can be checked independently.
    """
    if side not in TARGET_SIDES or len(table) != side ** 3 * 3:
        raise ValueError("unsupported table side or length")
    if len(rgb) != 3 or any(type(v) is not int or not 0 <= v <= 65535 for v in rgb):
        raise ValueError("rgb must contain three uint16 integers")
    shift = 12 if side == 17 else 11
    cell = [v >> shift for v in rgb]
    frac = [((v & ((1 << shift) - 1)) << (4 if side == 17 else 5)) + c for v, c in zip(rgb, cell)]
    base = (cell[2] * side + cell[1]) * side + cell[0]
    if side == 17:
        out = []
        for channel in range(3):
            at = (base * 3) + channel
            low = _lerp16(table[at], table[at + 3], frac[0])
            high = _lerp16(table[at + 51], table[at + 54], frac[0])
            plane0 = _lerp16(low, high, frac[1])
            low = _lerp16(table[at + 867], table[at + 870], frac[0])
            high = _lerp16(table[at + 918], table[at + 921], frac[0])
            plane1 = _lerp16(low, high, frac[1])
            out.append(_lerp16(plane0, plane1, frac[2]))
        return out
    steps = [1, side, side * side]
    order = sorted(range(3), key=lambda c: -frac[c])
    f0, f1, f2 = (frac[c] for c in order)
    s0, s1, s2 = (steps[c] for c in order)
    indices = [base, base + s0, base + s0 + s1, base + s0 + s1 + s2]
    weights = [65535 - f0, f0 - f1, f1 - f2, f2]
    return [_round_ratio(sum(table[index * 3 + channel] * weight
                             for index, weight in zip(indices, weights)))
            for channel in range(3)]


def rebake(text, target_side, *, source_name="<memory>", asset_number=None):
    if target_side not in TARGET_SIDES:
        raise ValueError("target side must be 17 or 33")
    from ep5studio.cube import parse_cube, sample_cube

    cube = parse_cube(text)
    raw = text.encode("utf-8") if isinstance(text, str) else text
    import numpy as np

    # Keep the legacy 17^3 fast path byte-for-byte compatible with compile_lut.
    if cube.side == 17 and target_side == 17:
        table = compile_cube(raw.decode("utf-8"))
    elif cube.side == target_side:
        table = _quantize(cube.values).tobytes()
    else:
        b, g, r = np.indices((target_side, target_side, target_side), dtype=np.float64)
        sampled = sample_cube(cube, np.stack((r, g, b), axis=-1) / (target_side - 1))
        table = _quantize(sampled).tobytes()
    ideal_float = _sample_float(cube.values, cube.side, target_side)
    expected = _quantize(ideal_float).tobytes()
    if table != expected:
        raise AssertionError("rebake disagrees with independent float64 reference")
    codes = np.frombuffer(table, dtype="<u2").astype(np.int32)
    ideal = np.rint(ideal_float * 65535).astype(np.int32)
    error = np.abs(codes - ideal.reshape(-1))
    target = bytearray(struct.pack("<8sHHIII", b"EP5LUT01", target_side, 1,
                                   asset_number if asset_number is not None else 0,
                                   len(table), zlib.crc32(table)))
    target.extend(table)
    asset_bytes = target if asset_number is not None else table
    report = {
        "tool_version": TOOL_VERSION,
        "source": {"name": source_name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                   "title": cube.title, "side": cube.side},
        "target": {"side": target_side, "values": target_side ** 3 * 3,
                   "table_bytes": len(table), "asset_number": asset_number,
                   "format": "EP5LUT01" if asset_number is not None else "raw RGB16LE",
                   "sha256": hashlib.sha256(asset_bytes).hexdigest(),
                   "table_sha256": hashlib.sha256(table).hexdigest()},
        "colour_contract": {**KERNEL_CONTRACT, "domain_min": [0, 0, 0], "domain_max": [1, 1, 1],
                            "resampling": "trilinear float64", "quantization": "round-to-nearest ties-to-even",
                            "conversion": "none; output channels remain the source .cube channels",
                            "camera_calibrated": False},
        "resampling_error": {"unit": "RGB16 code", "samples": int(error.size),
                             "max": int(error.max()), "mean": float(error.mean()),
                             "p95": float(np.percentile(error, 95)),
                             "exact_nodes": int(np.count_nonzero(error == 0)),
                             "reference": "independent scalar float64 trilinear, same tie-to-even quantization"},
        "compatibility": {"legacy_17_path_used": target_side == 17 and cube.side == 17,
                          "default_kernel_unchanged": True,
                          "note": "33^3 assets are sampled trilinearly here but evaluated tetrahedrally at runtime."},
        "physical_camera_test": False,
    }
    return Rebake(bytes(asset_bytes), report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cube", type=Path)
    parser.add_argument("--side", type=int, choices=TARGET_SIDES, default=17)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--asset-number", type=int, choices=range(1, 17), metavar="1..16",
                        help="wrap output in EP5LUT01 instead of writing a raw table")
    args = parser.parse_args()
    raw = args.cube.read_bytes()
    result = rebake(raw, args.side, source_name=args.cube.name, asset_number=args.asset_number)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("xb") as stream:
        stream.write(result.table)
    with args.report.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result.report, stream, indent=2, sort_keys=True, ensure_ascii=False)
        stream.write("\n")
    print(json.dumps({"out": str(args.out), "report": str(args.report),
                      "target_sha256": result.report["target"]["sha256"],
                      "max_error_codes": result.report["resampling_error"]["max"]}, sort_keys=True))


if __name__ == "__main__":
    main()
