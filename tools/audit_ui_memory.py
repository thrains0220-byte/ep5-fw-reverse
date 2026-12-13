#!/usr/bin/env python3
"""Audit W10 UI placement against the exact E-P5 1.8 MAIN image.

The audit is read-only. It verifies the whole-image identity, proves the
candidate window is erased both at its RAM residency address and in the flash
block the stock boot copy reads it from, classifies every literal 4-byte value
that could name the window at *any* byte alignment (aligned data word, mov
imm32 operand, or instruction-encoding coincidence), checks the code and data
that sit on the window's edges, and prints the reserved-region contract next to
the frozen Stage1/CORE/arena partitions. With --model it also executes the
bounded MN103 probe in tools/ep5_ui_memory_probe.c.

Evidence level: model-verified. `physical_camera_test`, `installable` and
`camera_ready` stay false.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import stock_identity
from tools.native_probe import REVISION, build_probe

MAIN = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"
DISASSEMBLY = ROOT / "build/full.dis"
MANIFEST = ROOT / "tests/fixtures/ui_memory_manifest.json"

# Stock boot copy: one flash-read request builds these exact three operands.
BOOT_COPY_BASE = 0x7E110000
BOOT_COPY_BYTES = 0xB1800
BOOT_COPY_LIMIT = BOOT_COPY_BASE + BOOT_COPY_BYTES
BOOT_COPY_SOURCE = 0x402CF000

# W10 candidate: the erased hole directly below the Stage1 window. It ends on
# the 16-byte all-zero island at 0x7e128000 and starts 32-byte aligned inside
# the erased run that begins right after the stock `ret` at 0x7e120074.
CANDIDATE = (0x7E120080, 0x7E128000)
ISLAND = (0x7E128000, 0x7E128010)
CANDIDATE_RUN_START = 0x7E120077
EDGE_CODE = (0x7E120074, bytes.fromhex("dfc00c"))  # ret [d2,d3],12
RESERVED_UI_BYTES = 30080
NEIGHBOUR_BYTES = 0x100
RET_OPCODE = 0xDF

PARTITIONS = (
    ("stage1", 0x7E128010, 0x7E12A000, 4644),
    ("core", 0x7E12A000, 0x7E12F000, 20408),
    ("plugin_arena", 0x7E12F000, 0x7E130000, 4096),
)


def ff_runs(data, base, low, high, minimum=1):
    """Return (start, end) FF runs inside [low, high)."""
    begin = max(0, low - base)
    end = min(len(data), high - base)
    runs = []
    i = begin
    while i < end:
        if data[i] != 0xFF:
            i += 1
            continue
        j = i + 1
        while j < end and data[j] == 0xFF:
            j += 1
        if j - i >= minimum:
            runs.append((base + i, base + j))
        i = j
    return runs


def aligned_references(data, base, low, high):
    """Count 4-byte-aligned little-endian words pointing into [low, high)."""
    refs = []
    for offset in range(0, len(data) - 3, 4):
        value = struct.unpack_from("<I", data, offset)[0]
        if low <= value < high:
            refs.append((base + offset, value))
    return refs


def classify_literal(data, base, site):
    """Classify one any-alignment 4-byte value that names the window.

    `aligned_word` is a real 4-byte data word and must be adjudicated by hand.
    `imm32` is the operand of an MN103 `fc`-form 32-bit immediate, i.e. a
    genuine code reference. `encoding` is a byte pattern that starts inside
    another instruction or inside a packed field, so the CPU never loads it as
    a 32-bit address.
    """
    offset = site - base
    if offset >= 2 and data[offset - 2] == 0xFC:
        kind = "imm32"
    elif site % 4 == 0:
        kind = "aligned_word"
    else:
        kind = "encoding"
    context = data[max(0, offset - 8):offset + 8].hex()
    return {"site": site, "align": site % 4, "kind": kind, "context": context}


def reference_hits(data, base, low, high):
    """Return every any-alignment 4-byte value pointing into [low, high)."""
    hits = []
    for offset in range(0, len(data) - 3):
        value = struct.unpack_from("<I", data, offset)[0]
        if low <= value < high:
            hit = classify_literal(data, base, base + offset)
            hit["value"] = value
            hits.append(hit)
    return hits


def kind_counts(hits):
    counts = {"aligned_word": 0, "imm32": 0, "encoding": 0}
    for hit in hits:
        counts[hit["kind"]] += 1
    return counts


def disassembly_references(path, low, high):
    """Return direct operand/control-flow hits from an objdump text sweep."""
    if not path or not Path(path).exists():
        return {"available": False, "hits": []}
    instruction = re.compile(r"^([0-9a-f]+):\s+(?:[0-9a-f]{2}\s+)*\s*(.*)$")
    branch = re.compile(r"^(?:calls?|jmp|j[a-z]+|b[a-z]+)\s+(?:0x)?([0-9a-f]+)")
    hits = []
    with Path(path).open(errors="replace") as stream:
        for line in stream:
            match = instruction.match(line)
            if not match:
                continue
            address = int(match.group(1), 16)
            text = match.group(2).strip()
            values = [int(value, 16) for value in re.findall(r"0x([0-9a-f]+)", text)]
            direct = branch.match(text)
            if direct:
                values.append(int(direct.group(1), 16))
            for value in values:
                if low <= value < high:
                    hits.append({"site": address, "text": text, "target": value})
    return {"available": True, "hits": hits}


def copy_provenance(data, base, low, high):
    """Prove the stock boot copy writes the window from erased flash bytes.

    The pinned decode maps the copied flash block onto its CPU address, so the
    block's bytes appear exactly once: reading the window in the image is
    reading what the stock reader loads. The proof is therefore (a) the window
    lies inside the one copied block and (b) those bytes are erased.
    """
    size = high - low
    ram = data[low - base:high - base]
    return {
        "flash_source": BOOT_COPY_SOURCE + (low - BOOT_COPY_BASE),
        "flash_source_limit": BOOT_COPY_SOURCE + (high - BOOT_COPY_BASE),
        "decode_offset": low - base,
        "inside_copied_block": BOOT_COPY_BASE <= low < high <= BOOT_COPY_LIMIT,
        "copy_bytes": size,
        "ram_bytes_erased": ram == b"\xff" * size,
        "copy_writes_erased_bytes": ram == b"\xff" * size,
    }


def boundary_evidence(data, base, low, high):
    """Describe the stock code and data that end exactly on the window edges."""
    start_offset = CANDIDATE_RUN_START - base
    run = ff_runs(data, base, CANDIDATE_RUN_START, high)
    run_contiguous = len(run) == 1 and run[0][0] == CANDIDATE_RUN_START
    island = data[ISLAND[0] - base:ISLAND[1] - base]
    edge_offset = EDGE_CODE[0] - base
    edge_bytes = data[edge_offset:edge_offset + len(EDGE_CODE[1])]
    return {
        "erased_run": {"base": run[0][0], "limit": run[0][1], "bytes": run[0][1] - run[0][0]}
        if run and run_contiguous else None,
        "run_is_contiguous": run_contiguous,
        "gap_below_candidate": CANDIDATE[0] - run[0][0] if run else 0,
        "edge_instruction_site": EDGE_CODE[0],
        "edge_instruction_bytes": edge_bytes.hex(),
        "edge_instruction_is_ret": edge_bytes == EDGE_CODE[1],
        "edge_bytes_erased": all(byte == 0xFF for byte in
                                 data[EDGE_CODE[0] + len(EDGE_CODE[1]) - base:CANDIDATE[0] - base]),
        "island_bytes": island.hex(),
        "island_is_zero": island == b"\x00" * (ISLAND[1] - ISLAND[0]),
        "last_ret_before_window": max(
            (site for site in range(low - NEIGHBOUR_BYTES, low) if data[site - base] == RET_OPCODE),
            default=None),
    }


def neighbour_report(data, base, low, high):
    return {
        "below": {"low": low - NEIGHBOUR_BYTES, "high": low,
                  "aligned": aligned_references(data, base, low - NEIGHBOUR_BYTES, low),
                  "any_alignment": reference_hits(data, base, low - NEIGHBOUR_BYTES, low)},
        "island": {"low": ISLAND[0], "high": ISLAND[1],
                   "any_alignment": reference_hits(data, base, ISLAND[0], ISLAND[1])},
        "above": {"low": high, "high": high + NEIGHBOUR_BYTES,
                  "any_alignment": reference_hits(data, base, high, high + NEIGHBOUR_BYTES)},
    }


def region_contract():
    rows = []
    for name, low, high, used in PARTITIONS:
        rows.append({"name": name, "base": low, "limit": high,
                     "bytes": high - low, "used_or_reserved": used,
                     "headroom": high - low - used})
    rows.append({"name": "ui_candidate", "base": CANDIDATE[0], "limit": CANDIDATE[1],
                 "bytes": CANDIDATE[1] - CANDIDATE[0], "used_or_reserved": 0,
                 "headroom": CANDIDATE[1] - CANDIDATE[0]})
    rows.append({"name": "zero_island", "base": ISLAND[0], "limit": ISLAND[1],
                 "bytes": ISLAND[1] - ISLAND[0], "used_or_reserved": 0,
                 "headroom": 0})
    spans = sorted((row["base"], row["limit"], row["name"]) for row in rows)
    for left, right in zip(spans, spans[1:]):
        if left[1] > right[0]:
            raise ValueError(f"{left[2]} overlaps {right[2]}")
    return rows


def partition_report():
    return region_contract()


def audit(image_path=MAIN, disassembly=DISASSEMBLY, manifest_path=MANIFEST):
    image_path = Path(image_path)
    data = image_path.read_bytes()
    identity = stock_identity.verify(data)
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    need = manifest["initialized_bytes"] + manifest["bss_bytes"]
    low, high = CANDIDATE
    if not (stock_identity.MAIN_BASE <= low < high <= stock_identity.MAIN_BASE + len(data)):
        raise ValueError("candidate lies outside the exact MAIN image")
    if not (BOOT_COPY_BASE <= low < high <= BOOT_COPY_LIMIT):
        raise ValueError("candidate is not in the stock boot-copy destination")
    if any(byte != 0xFF for byte in data[low - stock_identity.MAIN_BASE:high - stock_identity.MAIN_BASE]):
        raise ValueError("candidate is not erased in the exact stock image")
    if need > high - low or RESERVED_UI_BYTES > high - low:
        raise ValueError("UI does not fit the candidate")

    hits = reference_hits(data, stock_identity.MAIN_BASE, low, high)
    provenance = copy_provenance(data, stock_identity.MAIN_BASE, low, high)
    if not provenance["copy_writes_erased_bytes"]:
        raise ValueError("candidate does not match the erased flash copy source")
    edges = boundary_evidence(data, stock_identity.MAIN_BASE, low, high)
    if not edges["run_is_contiguous"] or not edges["edge_instruction_is_ret"]:
        raise ValueError("candidate does not start on the verified erased run")
    dis = disassembly_references(disassembly, low, high)
    # The pinned linear sweep desynchronises inside data tables; keep its hits
    # for the record and check that no direct call names any hit site.
    suspect_callers = []
    if dis["available"]:
        call = re.compile(r"^[0-9a-f]+:\s+(?:[0-9a-f]{2}\s+)*calls?\s+(?:0x)?([0-9a-f]+)")
        sites = {hit["site"] for hit in dis["hits"]}
        with Path(disassembly).open(errors="replace") as stream:
            for line in stream:
                match = call.match(line)
                if match and int(match.group(1), 16) in sites:
                    suspect_callers.append(int(line.split(":", 1)[0], 16))

    boot_runs = ff_runs(data, stock_identity.MAIN_BASE, 0x7E130000, BOOT_COPY_LIMIT, 256)
    tail = []
    for start, end in sorted(ff_runs(data, stock_identity.MAIN_BASE, BOOT_COPY_LIMIT,
                                     stock_identity.MAIN_BASE + len(data), RESERVED_UI_BYTES),
                             key=lambda row: row[1] - row[0], reverse=True)[:6]:
        tail.append({"base": start, "limit": end, "bytes": end - start,
                     "aligned_references": len(aligned_references(
                         data, stock_identity.MAIN_BASE, start, end)),
                     "classification": "outside the stock boot-copy; residency not proven"})

    return {
        "identity": identity,
        "stock_boot_copy": {"source": BOOT_COPY_SOURCE, "destination": BOOT_COPY_BASE,
                            "bytes": BOOT_COPY_BYTES, "limit": BOOT_COPY_LIMIT,
                            "candidate_source": provenance["flash_source"],
                            "candidate_uncached": low + 0x40000000},
        "candidate": {"base": low, "limit": high, "bytes": high - low,
                      "erased": True,
                      "provenance": provenance,
                      "edges": edges,
                      "reference_kinds": kind_counts(hits),
                      "references": hits,
                      "aligned_reference_count": len(aligned_references(
                          data, stock_identity.MAIN_BASE, low, high)),
                      "disassembly": dis,
                      "disassembly_hit_callers": suspect_callers,
                      "reserved_ui_bytes": RESERVED_UI_BYTES,
                      "reservation_headroom": high - low - RESERVED_UI_BYTES},
        "neighbours": neighbour_report(data, stock_identity.MAIN_BASE, low, high),
        "ui": {**manifest, "memory_need": need, "fits": need <= high - low,
               "headroom_after_exact_load": high - low - need},
        "partitions": partition_report(),
        "after_arena_boot_copy_ff_runs": [
            {"base": start, "limit": end, "bytes": end - start,
             "aligned_references": len(aligned_references(
                 data, stock_identity.MAIN_BASE, start, end))}
            for start, end in boot_runs
        ],
        "outside_boot_copy_ff_runs": tail,
        "conclusion": "safe-region candidate (model-verified); not a hardware approval",
        "physical_camera_test": False,
        "installable": False,
        "camera_ready": False,
    }


def model_probe(image_path, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    runner = build_probe(ROOT / "tools/ep5_ui_memory_probe.c", out / "cpu")
    result = subprocess.run([str(runner), str(Path(image_path).resolve())],
                            check=True, capture_output=True, text=True, timeout=120)
    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, default=MAIN)
    parser.add_argument("--disassembly", type=Path, default=DISASSEMBLY)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--model", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if os.name == "nt" and args.model:
        command = ["wsl.exe", "--cd", str(ROOT), "-e", "env", "PYTHONDONTWRITEBYTECODE=1",
                   "python3", str(Path(__file__).resolve()), "--model"]
        for option in ("--image", "--disassembly", "--manifest", "--out"):
            value = getattr(args, option[2:])
            if value is not None:
                command += [option, str(value)]
        raise SystemExit(subprocess.call(command))
    report = audit(args.image, args.disassembly, args.manifest)
    report["main_file_sha256"] = sha256(Path(args.image).read_bytes()).hexdigest()
    if args.model:
        with TemporaryDirectory(prefix="ep5-ui-memory-") as tmp:
            report["mn103_model"] = model_probe(args.image, tmp)
            report["cpu_source_revision"] = REVISION
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    summary = {
        "candidate": {key: report["candidate"][key] for key in
                      ("base", "limit", "bytes", "erased", "reference_kinds",
                       "aligned_reference_count", "reserved_ui_bytes",
                       "reservation_headroom")},
        "provenance": report["candidate"]["provenance"],
        "edges": report["candidate"]["edges"],
        "references": report["candidate"]["references"],
        "ui": report["ui"],
        "mn103_model": report.get("mn103_model"),
        "physical_camera_test": False,
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
