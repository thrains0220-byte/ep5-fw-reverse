"""Check the packed E-P5 photo color matrix using original MN103 instructions."""
import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.native_probe import MAIN_SHA256, REVISION, build_probe
from tools.verify_picture_tone_selectors import MATRIX_OFFSET, STOCK_MAIN, digest, read_trial

ROM_BASE = 0x7E101020
FIRST = ROM_BASE + MATRIX_OFFSET - 18
SECOND = ROM_BASE + MATRIX_OFFSET
BASES = ((128, 0, 0, 0, 128, 0, 0, 0, 128),
         (147, -13, -6, -9, 142, -5, -7, -15, 150))


def normalize(m):
    """Model the Q7 row sums and parity constraints at 0x7e230306."""
    a = list(m)
    a[1] &= ~1
    a[0] = 128 - a[1] - a[2]
    if (a[3] + a[5]) & 1:
        a[3] &= ~1
        a[5] &= ~1
    a[4] = 128 - a[3] - a[5]
    a[7] &= ~1
    a[8] = 128 - a[6] - a[7]
    return tuple(a)


def expected_words(base, table):
    if not table:
        return base, normalize(base)
    composed = tuple(sum(table[3*r+k] * base[3*k+c] for k in range(3)) // 256
                     for r in range(3) for c in range(3))
    return composed, normalize(composed)


def run_fixture(runner, payload, path):
    process = subprocess.run([str(runner), str(path)], capture_output=True, text=True, timeout=90)
    if process.returncode:
        raise ValueError(f"native matrix fixture failed: {process.stderr.strip()}")
    tables = {addr: struct.unpack_from("<9h", payload, addr - ROM_BASE) for addr in (FIRST, SECOND)}
    work_cases, capture_cases = {}, {}
    cmio_record = None
    for line in process.stdout.splitlines():
        kind, *fields = line.split()
        n = list(map(int, fields))
        if kind == "cmio" and len(n) == 64:
            if cmio_record is not None:
                raise ValueError("duplicate CMIO case")
            cmio_record = tuple(n)
            continue
        if kind == "work" and len(n) == 22:
            base_id, flags, mode = n[:3]
            key = (base_id, flags, mode)
            bucket, pos = work_cases, 3
            base = BASES[base_id]
        elif kind == "capture" and len(n) == 28:
            setting, variant, mode, color, wrote, *art = n[:9]
            key = (setting, variant)
            bucket, pos = capture_cases, 9
            base, flags = BASES[0], 0
        else:
            raise ValueError(f"unrecognized native output: {line}")
        addr = n[pos]
        chosen = {70: FIRST, 79: FIRST, 102: SECOND, 103: SECOND}.get(mode, 0) if not flags else 0
        words = tuple(n[pos+1:pos+10]), tuple(n[pos+10:pos+19])
        if addr != chosen or words != expected_words(base, tables.get(chosen)):
            raise ValueError(f"native {kind} {key}: unexpected ROM, composed or packed coefficients")
        if key in bucket:
            raise ValueError(f"duplicate native {kind} case {key}")
        record = {"rom": hex(addr) if addr else None, "composed_q7": words[0], "packed_q7": words[1]}
        if kind == "capture":
            record.update(ucExpose=mode, ucColor=color, rec_store_count=wrote, art_filter=art)
        bucket[key] = record
    expected_cases = {(base, flags, mode) for base in range(len(BASES))
                      for flags in (0, 65536, 131072) for mode in range(256)}
    if work_cases.keys() != expected_cases:
        raise ValueError("incomplete native work-mode sweep")
    if capture_cases.keys() != {(s, v) for s in range(100, 121) for v in (1, 2, 3)}:
        raise ValueError("incomplete native ART setting sweep")
    for variant, mode, tag in ((1, 70, 2), (2, 102, 16)):
        capture = capture_cases[100, variant]
        if (capture["ucExpose"], capture["ucColor"], capture["rec_store_count"],
                capture["art_filter"]) != (mode, 2, 1, [tag, 1280, 0, 0]):
            raise ValueError("unexpected original Pop Art parameter or metadata route")
    if cmio_record != struct.unpack_from("<63h", payload, 0x7e456e80 - ROM_BASE) + (0,):
        raise ValueError("native CMIO copy differs from ROM")
    return tables, work_cases, capture_cases, cmio_record


def verify(path, stock_path=STOCK_MAIN):
    update, trial_main, original_main, _ = read_trial(path, stock_path)
    with TemporaryDirectory(prefix="ep5-picture-matrix-") as tmp:
        work = Path(tmp)
        runner = build_probe(ROOT / "tests/native_picture_matrix_probe.c", work)
        stock, before, before_rec, before_cmio = run_fixture(runner, original_main, stock_path)
        trial = work / "candidate.main"
        trial.write_bytes(trial_main)
        candidate, after, after_rec, after_cmio = run_fixture(runner, trial_main, trial)
    if stock[FIRST] != stock[SECOND] or candidate[FIRST] != stock[FIRST] or candidate[SECOND] == stock[SECOND]:
        raise ValueError("expected two originally mirrored matrices with only the second changed")
    changed = {key for key in before if before[key]["packed_q7"] != after[key]["packed_q7"]}
    if changed != {(base, 0, mode) for base in range(2) for mode in (102, 103)}:
        raise ValueError("unexpected scope of the working matrix replacement")
    affected_capture = [key for key in before_rec if before_rec[key] != after_rec[key]]
    if affected_capture != [(100, 2)]:
        raise ValueError(f"unexpected changed ART capture records {affected_capture}")
    if (before_cmio[:54] != after_cmio[:54] or before_cmio[54:63] == after_cmio[54:63] or
            before_cmio[-1] != after_cmio[-1]):
        raise ValueError("unexpected scope of changes in shared CMIO parameter record")
    needle = struct.pack("<I", SECOND)
    for payload in (original_main, trial_main):
        positions, start = [], 0
        while (found := payload.find(needle, start)) != -1:
            positions.append(hex(ROM_BASE + found))
            start = found + 1
        if positions != ["0x7e220b76", "0x7e23050b"]:
            raise ValueError(f"unexpected literal references to second matrix: {positions}")
    return {
        "stock_main_sha256": MAIN_SHA256, "candidate_update_sha256": digest(update),
        "candidate_main_sha256": digest(trial_main), "cpu_emulator_revision": REVISION,
        "candidate_source": path.name, "physical_camera_test": False,
        "settings_builder_to_boundary": ["0x7e3f55c4", "0x7e3f58f0"],
        "rec_selector_call_and_write_to_work_plus_87": ["0x7e3f5892", "0x7e3f5899"],
        "art_metadata_builder_to_boundary": ["0x7e3ecd83", "0x7e3ed07e"],
        "tag_interpretation": "https://exiftool.org/TagNames/Olympus.html#CameraSettings",
        "matrix_consumer": "0x7e230447", "multiply_q8": "0x7e2300a7",
        "normalize_q7": "0x7e230306", "packed_output_bytes_checked": 20,
        "native_work_cases_per_image": len(before), "changed_work_cases": len(changed),
        "unmodified_work_cases": len(before) - len(changed),
        "base_matrices_q7_row_major": BASES,
        "working_modes_checked": "All 256 values under each base and flags 0, 65536 or 131072.",
        "changed_working_modes_without_override": [102, 103],
        "stock_rom_q8_both_slots": stock[FIRST], "trial_first_rom_q8": candidate[FIRST],
        "trial_second_rom_q8": candidate[SECOND],
        "native_capture_cases_per_image": len(before_rec),
        "capture_fixture": "Settings 100 through 120, variants 1 to 3, including unsupported combinations. "
                           "Execute the default photo constructor through the ucColor write; pass that "
                           "working record to the complete job-0 matrix consumer. On the same capture "
                           "record execute the vendor metadata builder through the four ART words.",
        "changed_capture_setting_variants": affected_capture,
        "pop_art_results": {name: {"capture_setting": 100, "variant": variant,
                                  "stock": before_rec[100, variant], "trial": after_rec[100, variant]}
                            for name, variant in (("Pop Art I", 1), ("Pop Art II", 2))},
        "other_mode_103": "The matrix consumer also selects the second ROM row for working mode 103. "
                          "None of the 63 tested capture settings produced this code.",
        "shared_cmio_initialization": {
            "native_routine": "0x7e220ae9", "literal_addresses_for_second_rom": positions,
            "checked_record_bytes_per_image": 128, "changed_entry_offset": 108,
            "stock_entry_q8": before_cmio[54:63], "trial_entry_q8": after_cmio[54:63],
            "scope": "A distinct original routine copies seven consecutive ROM matrices into a shared "
                     "record. The seventh entry changes even without setting an ART mode. Later consumers "
                     "of that record were not exercised. The two-mode result only applies to the direct "
                     "job-0 matrix consumer under the tested settings."
        },
        "scope": "Independent signed fixed-point reference checks every native ROM address, pre-normalization "
                 "coefficient and all packed words. Synthetic photo context, zero job flags and two base "
                 "matrices. REC diagnostics use synthetic RAM and a no-op metadata logger. No exposure/white "
                 "balance calibration, ISP processing, actual JPEG, menu interaction or movie pipeline sampled.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--stock-main", type=Path, default=STOCK_MAIN)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        report = json.dumps(verify(args.candidate, args.stock_main), indent=2)
        if args.out:
            with args.out.open("x", encoding="utf-8") as f:
                f.write(report + "\n")
        else:
            print(report)
    except (OSError, ValueError, BadZipFile, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")
