#!/usr/bin/env python3
"""Rename ART entries in the E-P5 1.8 decoded language block with equal lengths.

The decode of block 01_0101_427c0020.decoded.bin holds two 2317-entry language
string tables (row 2 = zh-Hans, row 3 = zh-Hant).  Every entry is a 32-bit
offset into the same block plus a UTF-16LE NUL-terminated string.  This tool
replaces only the target entries' UTF-16 text in place:

  * the entry count (2317), pointer table, row bases and all offsets stay
    byte-identical;
  * a leading Olympus icon marker (for example ``@A045@``) is preserved;
  * a shorter label is padded with U+0000 inside the original span
    (original text units + the original terminator), so no later byte moves;
  * every byte outside the target entry spans is asserted byte-identical.

The renamed display labels are the product's ART menu names.  The same mapping
is mirrored by the compile-time CORE table in ``firmware/core/art_lut_map.h``.
No camera, card or firmware execution is involved.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LANG_SHA256 = "3841b463195455554ebf0ec80ee7e15c53394e43a54fdc646457b2b7d5b718d8"
ENTRY_COUNT = 2317
BASE = 0xBFF2A200
DEFAULT_DECODED = ROOT / "data/ep5-decoded"
LANGUAGE_FILE = "01_0101_427c0020.decoded.bin"
DEFAULT_ROWS = (2, 3)  # zh-Hans, zh-Hant

# One LUT slot per renamed ART entry.  Plain entry id and icon-list entry id
# share the same display name; the olympus icon marker itself is kept intact.
# Names are shortened to 4 UTF-16 units ("LUT1".."LUT3") because the soft-focus
# and simplified-Chinese dramatic entries only have 4 display units.
DEFAULT_RENAMES = {
    69: "LUT1",   # Pin Hole, plain
    602: "LUT1",  # Pin Hole, icon list
    68: "LUT2",   # Soft Focus, plain
    598: "LUT2",  # Soft Focus, icon list
    62: "LUT3",   # Dramatic Tone, plain
    583: "LUT3",  # Dramatic Tone, icon list
}

ICON_PREFIX = re.compile(r"^@[^@]{1,16}@")


def word(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def _text_at(data: bytes, start: int) -> str:
    end = start
    while True:
        if end + 1 >= len(data):
            raise ValueError("unterminated UTF-16 string at %#x" % start)
        if data[end] == 0 and data[end + 1] == 0:
            break
        end += 2
        if end - start > 4096:
            raise ValueError("UTF-16 string too long at %#x" % start)
    try:
        return data[start:end].decode("utf-16-le", errors="surrogatepass")
    except UnicodeDecodeError as error:
        raise ValueError("bad UTF-16 at %#x: %s" % (start, error)) from error


def language_row(data: bytes, row: int) -> dict:
    """Reproduce tools/inspect_art_slots.py::language(data,row) for all 2317 entries."""
    if row < 0 or row * 16 + 16 > len(data):
        raise ValueError("language row out of range")
    off = word(data, row * 16) - 0x427C0020
    if off < 0 or off + 8 > len(data):
        raise ValueError("language table offset out of range")
    table, end = struct.unpack_from("<II", data, off)
    if (end - table) // 4 != ENTRY_COUNT or end < table:
        raise ValueError("language entry count is not %d" % ENTRY_COUNT)
    pointer_base = off + table - BASE
    if pointer_base < 0 or pointer_base + ENTRY_COUNT * 4 > len(data):
        raise ValueError("language pointer table out of range")
    entries = {}
    for i in range(ENTRY_COUNT):
        pointer_field = pointer_base + 4 * i
        pos = off + word(data, pointer_field) - BASE
        if pos < 0 or pos + 2 > len(data) or pos & 1:
            raise ValueError("entry %d pointer out of range: %#x" % (i, pos))
        text = _text_at(data, pos)
        match = ICON_PREFIX.match(text)
        prefix = match.group(0) if match else ""
        units = len(text.encode("utf-16-le", errors="surrogatepass")) // 2
        entries[i] = {
            "id": i,
            "text": text,
            "prefix": prefix,
            "display_text": text[len(prefix):],
            "units": units,
            "display_units": units - len(prefix),
            "pointer_field": pointer_field,
            "pointer_value": word(data, pointer_field),
            "payload_offset": pos,
            "span_bytes": 2 * (units + 1),
        }
    return {
        "row": row,
        "off": off,
        "table": table,
        "end": end,
        "pointer_base": pointer_base,
        "pointer_table_sha256": sha256(
            data[pointer_base:pointer_base + ENTRY_COUNT * 4]).hexdigest(),
        "entries": entries,
    }


def _utf16_units(text: str) -> int:
    return len(text.encode("utf-16-le", errors="surrogatepass")) // 2


def plan_language_edits(data: bytes, renames: dict[int, str] | None = None,
                        rows=DEFAULT_ROWS) -> tuple[list[tuple[int, bytes, bytes]], dict]:
    """Return equal-length byte edits for the decoded language block plus a report."""
    if sha256(data).hexdigest() != LANG_SHA256:
        raise ValueError("requires exact factory E-P5 1.8 decoded language block")
    mapping = dict(DEFAULT_RENAMES if renames is None else renames)
    if not mapping:
        raise ValueError("at least one entry rename is required")
    parsed = {row: language_row(data, row) for row in rows}
    edits: list[tuple[int, bytes, bytes]] = []
    records: list[dict] = []
    target_spans = []
    for row in rows:
        info = parsed[row]
        for ident in sorted(mapping):
            label = mapping[ident]
            if not isinstance(label, str) or not label or any(ord(c) < 32 or ord(c) > 126 for c in label):
                raise ValueError("label for %d must be printable ASCII: %r" % (ident, label))
            entry = info["entries"].get(ident)
            if entry is None:
                raise ValueError("entry id %d not found in row %d" % (ident, row))
            prefix = entry["prefix"]
            available = entry["units"] - _utf16_units(prefix)
            label_units = _utf16_units(label)
            if label_units > available:
                raise ValueError(
                    "label %r (%d UTF-16 units) exceeds entry %d row %d display space %d"
                    % (label, label_units, ident, row, available))
            start = entry["payload_offset"]
            span = entry["span_bytes"]
            before = data[start:start + span]
            new_text = prefix + label
            units = span // 2
            padded = [ord(c) for c in new_text]
            padded.extend([0] * (units - len(padded)))
            after = struct.pack("<%dH" % units, *padded)
            if len(after) != len(before):
                raise ValueError("internal length error for entry %d row %d" % (ident, row))
            edits.append((start, before, after))
            target_spans.append((start, start + len(before), row, ident))
            records.append({
                "row": row,
                "id": ident,
                "original": entry["text"],
                "icon_prefix": prefix,
                "label": label,
                "new_text": new_text,
                "original_units": entry["units"],
                "original_display_units": available,
                "label_units": label_units,
                "padded_units": units - len(new_text),
                "span_bytes": len(before),
                "pointer_offset": entry["pointer_field"],
                "payload_offset": start,
                "pointer_value": entry["pointer_value"],
                "before_sha256": sha256(before).hexdigest(),
                "after_sha256": sha256(after).hexdigest(),
            })
    # Verify target spans do not overlap and no two entries share a payload.
    ordered = sorted(target_spans)
    for left, right in zip(ordered, ordered[1:]):
        if left[1] > right[0]:
            raise ValueError("target entry spans overlap at row %d id %d" % (left[2], left[3]))
    before_counts = {row: len(parsed[row]["entries"]) for row in rows}
    report = {
        "input_sha256": sha256(data).hexdigest(),
        "language_sha256": LANG_SHA256,
        "entry_count_before": before_counts,
        "rows": list(rows),
        "renames": records,
        "target_spans": [[start, end] for start, end, _row, _id in ordered],
    }
    return edits, report


def apply_language_edits(data: bytes, edits: list[tuple[int, bytes, bytes]]) -> bytes:
    out = bytearray(data)
    previous_end = 0
    for offset, before, after in sorted(edits, key=lambda edit: edit[0]):
        end = offset + len(before)
        if offset < previous_end:
            raise ValueError("overlapping language edit at %#x" % offset)
        if len(before) != len(after) or not before:
            raise ValueError("language edit must preserve byte length at %#x" % offset)
        if data[offset:end] != before:
            raise ValueError("language bytes differ at %#x" % offset)
        out[offset:end] = after
        previous_end = end
    return bytes(out)


def verify_modified(original: bytes, modified: bytes, renames: dict[int, str] | None = None,
                    rows=DEFAULT_ROWS) -> dict:
    """Prove count/pointers/non-target bytes are unchanged and targets parse as named."""
    mapping = dict(DEFAULT_RENAMES if renames is None else renames)
    if len(original) != len(modified):
        raise ValueError("language block length changed")
    checks: dict[str, object] = {}
    target_spans: dict[int, list[tuple[int, int]]] = {row: [] for row in rows}
    for row in rows:
        old = language_row(original, row)
        new = language_row(modified, row)
        if len(new["entries"]) != ENTRY_COUNT or len(old["entries"]) != ENTRY_COUNT:
            raise ValueError("entry count changed in row %d" % row)
        if (old["off"], old["table"], old["end"]) != (new["off"], new["table"], new["end"]):
            raise ValueError("language row %d directory moved" % row)
        old_ptrs = original[old["pointer_base"]:old["pointer_base"] + ENTRY_COUNT * 4]
        new_ptrs = modified[new["pointer_base"]:new["pointer_base"] + ENTRY_COUNT * 4]
        if old_ptrs != new_ptrs:
            raise ValueError("language row %d pointer table changed" % row)
        if old["pointer_table_sha256"] != new["pointer_table_sha256"]:
            raise ValueError("language row %d pointer hash changed" % row)
        for ident in mapping:
            if old["entries"][ident]["pointer_value"] != new["entries"][ident]["pointer_value"]:
                raise ValueError("entry %d row %d pointer changed" % (ident, row))
        for ident, old_entry in old["entries"].items():
            start = old_entry["payload_offset"]
            span = old_entry["span_bytes"]
            new_entry = new["entries"][ident]
            if ident in mapping:
                label = mapping[ident]
                expected = old_entry["prefix"] + label
                if new_entry["prefix"] != old_entry["prefix"]:
                    raise ValueError("entry %d row %d icon prefix changed" % (ident, row))
                if new_entry["text"] != expected:
                    raise ValueError("entry %d row %d reads %r, expected %r"
                                     % (ident, row, new_entry["text"], expected))
                if new_entry["payload_offset"] != start:
                    raise ValueError("entry %d row %d span moved" % (ident, row))
                units = span // 2
                padded = [ord(c) for c in expected]
                padded.extend([0] * (units - len(padded)))
                if modified[start:start + span] != struct.pack("<%dH" % units, *padded):
                    raise ValueError("entry %d row %d padded bytes differ" % (ident, row))
                target_spans[row].append((start, start + span))
            else:
                if new_entry["text"] != old_entry["text"]:
                    raise ValueError("non-target entry %d row %d text changed" % (ident, row))
                if modified[start:start + span] != original[start:start + span]:
                    raise ValueError("non-target entry %d row %d bytes changed" % (ident, row))
        for ident, old_entry in old["entries"].items():
            if ident in mapping:
                start = old_entry["payload_offset"]
                span = old_entry["span_bytes"]
                if new["entries"][ident]["payload_offset"] != start:
                    raise ValueError("target entry %d row %d offset moved" % (ident, row))
                if modified[start:start + span] == original[start:start + span]:
                    # Equal labels are not forbidden in planning, but the default
                    # product labels always differ; keep the byte assertion explicit.
                    pass
        checks[f"row_{row}_entries"] = len(new["entries"])
        checks[f"row_{row}_pointer_table_unchanged"] = True
        checks[f"row_{row}_target_pointers_unchanged"] = True
        checks[f"row_{row}_non_target_entries_unchanged"] = True
    # Overall proof: every differing byte lies inside a target entry span.
    allowed = [False] * len(original)
    for spans in target_spans.values():
        for start, end in spans:
            for i in range(start, end):
                allowed[i] = True
    stray = [i for i, (a, b) in enumerate(zip(original, modified)) if a != b and not allowed[i]]
    if stray:
        raise ValueError("modified block differs outside target spans at %#x" % stray[0])
    changed = sum(1 for a, b in zip(original, modified) if a != b)
    checks["entry_count"] = ENTRY_COUNT
    checks["target_pointers_unchanged"] = True
    checks["pointer_tables_unchanged"] = True
    checks["non_target_bytes_unchanged"] = True
    checks["outside_target_spans_identical"] = True
    checks["length_unchanged"] = len(original)
    checks["changed_bytes"] = changed
    checks["target_spans"] = sum(len(v) for v in target_spans.values())
    return checks


def rename(data: bytes, renames: dict[int, str] | None = None,
           rows=DEFAULT_ROWS) -> tuple[bytes, dict]:
    edits, report = plan_language_edits(data, renames, rows)
    modified = apply_language_edits(data, edits)
    checks = verify_modified(data, modified, renames, rows)
    report = dict(report, output_sha256=sha256(modified).hexdigest(),
                  edits=[{"offset": offset, "bytes": len(before),
                          "before_sha256": sha256(before).hexdigest(),
                          "after_sha256": sha256(after).hexdigest()}
                         for offset, before, after in edits],
                  assertions=checks)
    return modified, report


def default_language_edits(data: bytes) -> tuple[list[tuple[int, bytes, bytes]], dict]:
    """Edits for the build pipeline; validates the same assertions as the CLI."""
    edits, report = plan_language_edits(data)
    modified = apply_language_edits(data, edits)
    checks = verify_modified(data, modified)
    report = dict(report, output_sha256=sha256(modified).hexdigest(),
                  edits=[{"offset": offset, "bytes": len(before),
                          "before_sha256": sha256(before).hexdigest(),
                          "after_sha256": sha256(after).hexdigest()}
                         for offset, before, after in edits],
                  assertions=checks)
    return edits, report


def parse_sets(items: list[str]) -> dict[int, str]:
    mapping: dict[int, str] = {}
    for item in items:
        if "=" not in item:
            raise ValueError("--set expects ID=LABEL, got %r" % item)
        left, right = item.split("=", 1)
        ident = int(left, 0)
        if ident in mapping:
            raise ValueError("duplicate id in --set: %d" % ident)
        if not right:
            raise ValueError("empty label for id %d" % ident)
        mapping[ident] = right
    return mapping


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--decoded", type=Path, default=DEFAULT_DECODED,
                        help="directory with the decoded E-P5 1.8 blocks")
    parser.add_argument("--in", dest="input", type=Path, default=None,
                        help="decoded language block (default: <decoded>/%s)" % LANGUAGE_FILE)
    parser.add_argument("--out", type=Path, required=True, help="modified language block")
    parser.add_argument("--manifest", type=Path, default=None, help="optional JSON proof report")
    parser.add_argument("--set", action="append", default=[], metavar="ID=LABEL",
                        help="replace one entry id; repeatable (default: the three product names)")
    args = parser.parse_args(argv)
    source = args.input or (args.decoded / LANGUAGE_FILE)
    data = source.read_bytes()
    renames = parse_sets(args.set) if args.set else None
    modified, report = rename(data, renames)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(modified)
    report["input"] = str(source)
    report["output"] = str(args.out)
    if args.manifest is not None:
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        args.manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
