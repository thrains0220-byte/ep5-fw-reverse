"""Verify an E-P5 tone candidate using the original MN103 parameter builder."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.film_update import _check_helper
from tools.native_probe import MAIN_SHA256, REVISION, build_probe

STOCK_MAIN = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"
TARGETS = {-1: 0x349AA0, 1: 0x349EA0}
TABLE_BYTES = 512
MATRIX_OFFSET = 0x355ECC
STOCK_MATRIX_SHA256 = "95019c4223df3cc57a55c06860abfd577cf4c07bea2ce88fea9e4507ac039b18"
NORMAL_TABLES = {
    1: (0x3490A0, 0x3492A0, 0x3478A0, 0x3494A0, 0x3496A0),
    2: (0x3490A0, 0x3492A0, 0x3478A0, 0x3494A0, 0x3496A0),
    3: (0x348EA0, 0x3490A0, 0x3492A0, 0x3478A0, 0x3494A0),
    4: (0x3498A0, 0x349AA0, 0x349CA0, 0x349EA0, 0x34A0A0),
    5: (0x3490A0, 0x3492A0, 0x3478A0, 0x3494A0, 0x3496A0),
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sweep(runner, main):
    process = subprocess.run([str(runner), str(main)], check=True, capture_output=True,
                             text=True, timeout=90)
    results = {}
    for line in process.stdout.splitlines():
        color, contrast, expose, offset = line.split()
        case = int(color), int(contrast), int(expose)
        if case in results:
            raise ValueError(f"duplicate native case {case}")
        results[case] = int(offset, 16)
    expected_cases = {(g, c, e) for g in NORMAL_TABLES for c in range(-2, 3)
                      for e in range(256)}
    if results.keys() != expected_cases:
        raise ValueError("missing or unexpected native selector case")
    return results


def read_trial(candidate_path, stock_path=STOCK_MAIN):
    stock = stock_path.read_bytes()
    if digest(stock) != MAIN_SHA256:
        raise ValueError("expected the decoded stock E-P5 1.8 MAIN payload")
    _check_helper()
    from external.oly_fw_analysis.tools import oly_container
    if candidate_path.suffix.lower() == ".zip":
        with ZipFile(candidate_path) as archive:
            entries = [i for i in archive.infolist() if i.filename == "DCOLYMP/E1089999.BIN"]
            if len(entries) != 1 or entries[0].file_size != 44826624:
                raise ValueError("expected one full E-P5 update BIN in the trial ZIP")
            candidate = archive.read(entries[0])
    else:
        candidate = candidate_path.read_bytes()
    blocks = oly_container.parse(candidate)
    if not blocks or blocks[0].kind != 0x100:
        raise ValueError("expected an Olympus update starting with MAIN")
    modified = blocks[0].payload
    if len(modified) != len(stock):
        raise ValueError("MAIN length changed")
    # The combined kit may additionally replace one known 3x3 color matrix.
    restored = bytearray(modified)
    hashes = {}
    for contrast, offset in TARGETS.items():
        section = slice(offset, offset + TABLE_BYTES)
        if modified[section] == stock[section]:
            raise ValueError(f"candidate lacks the table change at {offset:#x}")
        hashes[str(contrast)] = {"main_offset": hex(offset), "stock": digest(stock[section]),
                                 "candidate": digest(modified[section])}
        restored[section] = stock[section]
    matrix = slice(MATRIX_OFFSET, MATRIX_OFFSET + 18)
    if digest(stock[matrix]) != STOCK_MATRIX_SHA256:
        raise ValueError("unexpected original color matrix")
    restored[matrix] = stock[matrix]
    if restored != stock:
        raise ValueError("candidate MAIN differs outside the two tone tables and color matrix")
    return candidate, modified, stock, hashes


def verify(candidate_path, stock_path=STOCK_MAIN):
    candidate, modified, stock, hashes = read_trial(candidate_path, stock_path)

    with TemporaryDirectory(prefix="ep5-picture-tone-") as tmp:
        work = Path(tmp)
        runner = build_probe(ROOT / "tests/native_picture_tone_probe.c", work)
        original = sweep(runner, stock_path)
        image = work / "candidate.main"
        image.write_bytes(modified)
        changed = sweep(runner, image)
    if changed != original:
        raise ValueError("candidate changed which ROM table the original builder selected")

    used_exposes = {}
    for (color, contrast, expose), off in original.items():
        if expose == 0 and off != NORMAL_TABLES[color][contrast + 2]:
            raise ValueError(f"ordinary selector mismatch at {(color, contrast, expose)}")
        if expose in (9, 13, 55, 129, 133) and off != 0x349CA0:
            raise ValueError(f"shared center-table case {expose} changed")
        if expose in (31, 32, 56, 57, 148, 149) and off != 0x347EA0:
            raise ValueError(f"fixed exposure case {expose} changed")
        if off in TARGETS.values():
            if color != 4 or off != TARGETS.get(contrast):
                raise ValueError(f"unexpected changed output at {(color, contrast, expose)}")
            used_exposes.setdefault(contrast, []).append(expose)
    if used_exposes.get(-1) != used_exposes.get(1) or len(used_exposes.get(-1, [])) != 137:
        raise ValueError("scope of the two adjusted curves differs from the original dispatcher")
    return {
        "stock_main_sha256": MAIN_SHA256, "candidate_update_sha256": digest(candidate),
        "candidate_main_sha256": digest(modified), "cpu_emulator_revision": REVISION,
        "separately_checked_color_matrix_changed":
            stock[MATRIX_OFFSET:MATRIX_OFFSET+18] != modified[MATRIX_OFFSET:MATRIX_OFFSET+18],
        "native_builder": "0x7e2341c7", "native_selector": "0x7e23267b",
        "stop_after_copy": "0x7e23431b", "cases_per_image": len(original),
        "changed_table_copies": sum(map(len, used_exposes.values())),
        "unchanged_table_copies": len(original) - sum(map(len, used_exposes.values())),
        "bytes_checked_per_native_copy": TABLE_BYTES, "table_sha256": hashes,
        "affected_ucExpose_for_ucColor4_contrast_minus_or_plus_one": used_exposes[-1],
        "scope": "Synthetic ucColor 1..5, chContrast -2..2 and every ucExpose byte. "
                 "Other request controls zero, including chTone and ISO input. "
                 "In each case the original instructions populate a guarded 512-byte "
                 "destination that must equal the selected ROM data. The ucExpose list "
                 "includes unassigned values. This measures parameter selection and copying. "
                 "ISP image response, live settings, video and card output require hardware.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path, help="two-table E-P5 update BIN or trial ZIP")
    parser.add_argument("--stock-main", type=Path, default=STOCK_MAIN)
    parser.add_argument("--out", type=Path, help="new report path (default: stdout)")
    args = parser.parse_args()
    try:
        result = json.dumps(verify(args.candidate, args.stock_main), indent=2)
        if args.out:
            with args.out.open("x", encoding="utf-8") as f:
                f.write(result + "\n")
        else:
            print(result)
    except (OSError, ValueError, BadZipFile, subprocess.SubprocessError) as exc:
        parser.exit(1, f"{exc}\n")
