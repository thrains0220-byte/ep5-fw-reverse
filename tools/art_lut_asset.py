#!/usr/bin/env python3
"""Build the W20 three-slot EP5LUT01 asset from existing factory LUT assets.

The camera-side LUT plugin keeps its v1 config shape and 4 KiB arena.  A
standard 33^3-sized EP5LUT01 asset is reused as a container: its table payload
starts with the two UTF-16 words "E5M1", followed by three ordinary 17^3 RGB16
tables copied byte-for-byte from existing ``looks/`` assets.  The plugin picks
one table using the current ART entry's product slot (1..3) stored in the core
photo state.  Ordinary 17^3/33^3 assets are still accepted unchanged.

    slot 1 (LUT1, Pin Hole)      <- looks/EP5-Caduceus29-OneCard-FX.zip
                                    EP5LUT/L0000006.LUT (number 6, Reala)
    slot 2 (LUT2, Soft Focus)    <- EP5LUT/L0000002.LUT (number 2, Astia)
    slot 3 (LUT3, Dramatic Tone) <- EP5LUT/L0000012.LUT (number 12, Gold)

No new colour effect is created; only existing ``.LUT`` tables are placed in
one card-side asset so the renamed ART entries can select between them.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ep5studio.wire import TABLE_BYTES_BY_SIDE, pack_lut, unpack_lut

DEFAULT_LOOKS = ROOT / "looks/EP5-Caduceus29-OneCard-FX.zip"
MAGIC = b"E5M1"  # exactly two little-endian UTF-16 words: 0x3545, 0x314d
SIDE = 33
SLOT_TABLES = {
    1: ("EP5LUT/L0000006.LUT", 6, "Reala"),
    2: ("EP5LUT/L0000002.LUT", 2, "Astia"),
    3: ("EP5LUT/L0000012.LUT", 12, "Gold"),
}


def build_asset(source: Path = DEFAULT_LOOKS, number: int = 1):
    """Return (EP5LUT01 bytes, report) for the three renamed ART slots."""
    source = Path(source)
    with ZipFile(source) as archive:
        reports = []
        tables = []
        for slot in sorted(SLOT_TABLES):
            member, expected_number, label = SLOT_TABLES[slot]
            raw = archive.read(member)
            got_number, table = unpack_lut(raw)
            if got_number != expected_number:
                raise ValueError("%s number %d != %d" % (member, got_number, expected_number))
            if len(table) != TABLE_BYTES_BY_SIDE[17]:
                raise ValueError("%s is not a 17^3 RGB16 table" % member)
            tables.append(table)
            reports.append({
                "slot": slot,
                "member": member,
                "label": label,
                "number": got_number,
                "bytes": len(table),
                "sha256": sha256(table).hexdigest(),
            })
    body = MAGIC + b"".join(tables)
    total = TABLE_BYTES_BY_SIDE[SIDE]
    if len(body) > total:
        raise ValueError("three 17^3 tables no longer fit a 33^3 asset payload")
    payload = body + b"\0" * (total - len(body))
    asset = pack_lut(number, payload)
    if len(asset) != 24 + total:
        raise ValueError("unexpected EP5LUT01 asset size")
    report = {
        "asset": "EP5LUT01",
        "asset_number": number,
        "container_side": SIDE,
        "source": str(source),
        "source_sha256": sha256(source.read_bytes()).hexdigest(),
        "magic": MAGIC.decode("ascii"),
        "magic_words": ["0x3545", "0x314d"],
        "tables": reports,
        "payload_bytes": total,
        "asset_sha256": sha256(asset).hexdigest(),
    }
    return asset, report


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source", type=Path, default=DEFAULT_LOOKS)
    args = parser.parse_args()
    data, report = build_asset(args.source)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(data)
    print(json.dumps(report, indent=2, ensure_ascii=False))
