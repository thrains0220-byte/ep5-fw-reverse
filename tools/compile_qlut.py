#!/usr/bin/env python3
"""Compile, validate and generate presets for the fixed 576-byte EP5QLUT format.

Subcommands:
  compile <cube> --out <file.qlut> [--name NAME] [--slot N] [--sequence N] [--report JSON]
  validate <file.qlut|file.lut> [--json]
  presets --output-dir <dir> [--sequence-start N] [--sd-83]

The starter presets are project-original procedural display-sRGB looks:
STOCK/OFF (identity baseline), WARM (warm negative) and SILVER (high-contrast
monochrome). Generated files are data only; no camera interaction occurs.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import itertools
import json
from pathlib import Path
import sys
import zlib

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ep5studio.cube import Cube, MAX_BYTES
from ep5studio.filmlooks import cube_text, grid
from ep5studio.qlut import (
    HEADER_CRC_OFFSET, HEADER_BYTES, MATRIX_FORMAT_Q8, TOTAL_BYTES, VERSION,
    compile_cube, fit_qlut, unpack_qlut,
)

_LUMA = np.array([0.299, 0.587, 0.114], dtype=np.float64)


def stock_cube():
    return Cube("Stock identity", 2, grid(2))


def warm_cube():
    """Neutral-preserving warm negative: amber reds/yellows, lifted midtones."""
    side = 33
    rgb = grid(side)
    matrix = np.array([
        [1.10, 0.02, -0.12],
        [-0.03, 1.08, -0.05],
        [0.02, -0.14, 1.12],
    ], dtype=np.float64)
    mixed = np.clip(rgb @ matrix.T, 0.0, 1.0)
    y = mixed @ _LUMA
    delta = 0.05 * y * (1.0 - y)
    return Cube("Warm negative", side, np.clip(mixed + delta[..., None], 0.0, 1.0))


def silver_cube():
    """High-contrast monochrome with orange-filter weights and soft shoulder."""
    side = 33
    rgb = grid(side)
    weights = np.array([0.38, 0.55, 0.07], dtype=np.float64)
    y = rgb @ weights
    s = np.clip((y - 0.10) / 0.80, 0.0, 1.0)
    s = s * s * (3.0 - 2.0 * s)
    return Cube("Silver mono", side, np.repeat(s[..., None], 3, axis=-1))


PRESETS = (
    ("STOCK", "OFF", "Identity baseline; hot-swap should match stock.", stock_cube),
    ("WARM", "WARM", "Warm negative: amber reds/yellows and lifted midtones.", warm_cube),
    ("SILVER", "SILVER", "High-contrast black-and-white monochrome.", silver_cube),
)


def validation_report(data):
    """Validate raw bytes and return a JSON-safe report."""
    qlut = unpack_qlut(data)
    raw = bytes(data)
    file_crc = zlib.crc32(raw) & 0xFFFFFFFF
    payload_crc = int.from_bytes(raw[0x18:0x1C], "little")
    header_crc = int.from_bytes(raw[HEADER_CRC_OFFSET:HEADER_CRC_OFFSET + 4], "little")
    return {
        "valid": True,
        "file_bytes": len(raw),
        "sha256": sha256(raw).hexdigest(),
        "file_crc32": f"{file_crc:08x}",
        "magic": raw[:8].decode("ascii"),
        "version": VERSION,
        "header_bytes": HEADER_BYTES,
        "total_bytes": TOTAL_BYTES,
        "short_name": qlut.name,
        "slot": qlut.slot,
        "flags": qlut.flags,
        "matrix_format": MATRIX_FORMAT_Q8,
        "tone_entries": qlut.tone_entries,
        "sequence": qlut.sequence,
        "payload_crc32": f"{payload_crc:08x}",
        "header_crc32": f"{header_crc:08x}",
        "matrix_q8": list(qlut.matrix),
        "matrix_row_sums_q8": [sum(qlut.matrix[3 * r:3 * r + 3]) for r in range(3)],
        "matrix_q7_normalized": list(qlut.matrix_q7),
        "tone_first_last": [qlut.tone[0], qlut.tone[-1]],
        "tone_min": min(qlut.tone),
        "tone_max": max(qlut.tone),
        "tone_monotone": all(a <= b for a, b in zip(qlut.tone, qlut.tone[1:])),
    }


def compile_file(cube_path, out_path, *, name=None, slot=0, sequence=1, report_path=None):
    cube_path, out_path = Path(cube_path), Path(out_path)
    with cube_path.open("rb") as stream:
        source = stream.read(MAX_BYTES + 1)
    if len(source) > MAX_BYTES:
        raise ValueError(f"{cube_path}: .cube exceeds 32 MiB")
    binary, report = compile_cube(source, name, slot=slot, sequence=sequence)
    decoded = unpack_qlut(binary)
    if decoded.pack() != binary or len(binary) != TOTAL_BYTES:
        raise ValueError("compiled EP5QLUT failed readback verification")
    report = dict(report)
    report["cube_file"] = str(cube_path)
    report["output_file"] = str(out_path)
    report["output_bytes"] = len(binary)
    report["output_sha256"] = sha256(binary).hexdigest()
    report["readback_verified"] = True
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("xb") as stream:
        stream.write(binary)
    if report_path is not None:
        report_path = Path(report_path)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        with report_path.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return report


SD_83_NAMES = {"WARM": "EP5LUT/Q0000001.QLT", "SILVER": "EP5LUT/Q0000002.QLT"}


def generate_presets(output_dir, *, sequence_start=1, sd_83=False):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    entries, binaries, qluts = [], [], []
    for index, (preset_id, role, description, builder) in enumerate(PRESETS):
        cube = builder()
        slot = index
        sequence = sequence_start + index
        qlut, fit_report = fit_qlut(cube, preset_id, slot=slot, sequence=sequence)
        binary = qlut.pack()
        decoded = unpack_qlut(binary)
        if decoded.pack() != binary or len(binary) != TOTAL_BYTES:
            raise ValueError(f"preset {preset_id} failed readback verification")
        qlut_name = f"{preset_id}.qlut"
        cube_name = f"{preset_id}.cube"
        qlut_path = output_dir / qlut_name
        cube_path = output_dir / cube_name
        source = cube_text(cube, "Starter EP5QLUT preset generated by tools/compile_qlut.py.",
                           attribution="Original project procedural look")
        with cube_path.open("xb") as stream:
            stream.write(source)
        with qlut_path.open("xb") as stream:
            stream.write(binary)
        readback = qlut_path.read_bytes()
        if readback != binary:
            raise ValueError(f"preset {preset_id} disk readback differs")
        check = validation_report(readback)
        entries.append({
            "id": preset_id,
            "name": preset_id,
            "role": role,
            "description": description,
            "file": qlut_name,
            "cube_file": cube_name,
            "bytes": len(binary),
            "short_name": decoded.name,
            "slot": decoded.slot,
            "sequence": decoded.sequence,
            "header_crc32": check["header_crc32"],
            "payload_crc32": check["payload_crc32"],
            "file_crc32": check["file_crc32"],
            "sha256": check["sha256"],
            "matrix_q8": list(decoded.matrix),
            "matrix_q7_normalized": list(decoded.matrix_q7),
            "tone_first_last": [decoded.tone[0], decoded.tone[-1]],
            "tone_monotone": check["tone_monotone"],
            "fit_report": fit_report,
        })
        binaries.append(binary)
        qluts.append(decoded)
    sd_map = {}
    if sd_83:
        for entry, binary in zip(entries, binaries):
            relative = SD_83_NAMES.get(entry["id"])
            if not relative:
                continue
            path = output_dir / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(binary)
            if path.read_bytes() != binary:
                raise ValueError(f"SD 8.3 export readback differs: {relative}")
            entry["sd_file"] = relative
            sd_map[entry["id"]] = relative
    pairs = []
    for (i, a), (j, b) in itertools.combinations(enumerate(entries), 2):
        diff_bytes = sum(x != y for x, y in zip(binaries[i], binaries[j]))
        tone_diff = max(abs(x - y) for x, y in zip(qluts[i].tone, qluts[j].tone))
        pairs.append({
            "a": a["id"], "b": b["id"],
            "binary": binaries[i] != binaries[j],
            "differing_bytes": diff_bytes,
            "matrix_q8_different": qluts[i].matrix != qluts[j].matrix,
            "tone_entries_different": sum(x != y for x, y in zip(qluts[i].tone, qluts[j].tone)),
            "max_tone_difference": int(tone_diff),
        })
    manifest = {
        "format": "EP5QLUT",
        "version": VERSION,
        "total_bytes": TOTAL_BYTES,
        "header_bytes": HEADER_BYTES,
        "generated_by": "tools/compile_qlut.py",
        "sequence_start": sequence_start,
        "sd_83": sd_map,
        "verification": {
            "all_valid": all(entry["bytes"] == TOTAL_BYTES for entry in entries),
            "all_readback_verified": True,
            "distinct_binary_count": len(set(binaries)),
            "pair_count": len(pairs),
            "all_pairs_distinct": all(pair["binary"] for pair in pairs),
        },
        "presets": entries,
        "pairwise": pairs,
    }
    manifest_path = output_dir / "manifest.json"
    with manifest_path.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    return manifest


def validate_file(path):
    path = Path(path)
    with path.open("rb") as stream:
        data = stream.read(TOTAL_BYTES + 1)
    if len(data) != TOTAL_BYTES:
        raise ValueError(f"EP5QLUT length must be exactly {TOTAL_BYTES} bytes, got "
                         f"{len(data) if len(data) <= TOTAL_BYTES else 'more than ' + str(TOTAL_BYTES)}")
    report = validation_report(data)
    report["file"] = str(path)
    return report


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    compile_cmd = sub.add_parser("compile", help="compile one .cube into a 576 B EP5QLUT")
    compile_cmd.add_argument("cube", type=Path)
    compile_cmd.add_argument("--out", type=Path, required=True)
    compile_cmd.add_argument("--name", help="1..14 UTF-8 byte style short name")
    compile_cmd.add_argument("--slot", type=int, default=0)
    compile_cmd.add_argument("--sequence", type=int, default=1)
    compile_cmd.add_argument("--report", type=Path)

    validate_cmd = sub.add_parser("validate", help="independently validate a .qlut/.lut file")
    validate_cmd.add_argument("file", type=Path)
    validate_cmd.add_argument("--json", action="store_true", help="print JSON (default)")

    presets_cmd = sub.add_parser("presets", help="generate 3 validated starter presets + manifest")
    presets_cmd.add_argument("--output-dir", "--out-dir", dest="output_dir", type=Path, required=True)
    presets_cmd.add_argument("--sequence-start", type=int, default=1)
    presets_cmd.add_argument("--sd-83", action="store_true",
                             help="also export uppercase 8.3 EP5LUT/Q0000001.QLT (WARM) and "
                                  "EP5LUT/Q0000002.QLT (SILVER)")
    return parser


def main():
    args = build_parser().parse_args()
    try:
        if args.command == "compile":
            report = compile_file(args.cube, args.out, name=args.name, slot=args.slot,
                                  sequence=args.sequence, report_path=args.report)
            print(json.dumps(report, indent=2, ensure_ascii=False))
        elif args.command == "validate":
            report = validate_file(args.file)
            print(json.dumps(report, indent=2, ensure_ascii=False))
        elif args.command == "presets":
            manifest = generate_presets(args.output_dir, sequence_start=args.sequence_start,
                                        sd_83=args.sd_83)
            print(json.dumps(manifest, indent=2, ensure_ascii=False))
    except (OSError, ValueError, TypeError) as exc:
        parser = build_parser()
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
