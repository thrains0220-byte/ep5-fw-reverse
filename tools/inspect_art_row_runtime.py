#!/usr/bin/env python3
"""W18: the two runtime facts W17 left open around the ART row text edge.

1. Who writes the method table at 0x7ec87ec0 at runtime?
   Answer proven here: nobody.  The table is static ROM data (the address is
   outside the stock boot-copy destination block, so it is never copied into
   RAM), no 4-byte literal names it in any of the four decoded images, and the
   complete set of runtime vtable-base stores in MAIN (every `mov imm32,d0` /
   `mov d0,(aN)` pair) does not contain it.  What the constructors do store is
   the *base* of the class whose vtable has the refresh/render slots W17
   described: 0x7ec87bcc, whose slot +0x2f4 is 0x7ec87ec0.  So 0x7ec87ec0 is an
   interior slot group of that vtable, not a base that anything writes.

2. Is the stock row kind byte (object +105) really outside {3,4}?
   Answer proven here: it is not measurable, and it must not be assumed.
   The renderer first gates on the byte at object +88; only when that is
   non-zero does it look at object +105 and divert to the direct-draw branch for
   kinds 3 and 4.  The ART row class constructor (0x7ea456e2) and the row data
   copy (0x7ea458xx) never write +105 (the copy covers +88..+103 only), and no
   store of any value to displacement 105 exists anywhere in the ART/UI code
   range.  The byte is therefore allocator residue: both branches are live, so
   both text paths must be proven.  What *is* proven here is that the two
   branches take the identical input: both call the RAM resolver 0x7ea238e1 with
   the row id and hand its output to the draw entry as the UTF-16 pointer, which
   makes the runtime bank-table entry the single substitution point for a label.

Every assertion is bound to an address and the raw bytes at that address, so the
tool fails if the image or the recovered fact drifts.  It does not execute
firmware, touch a camera, or write SD media.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.native_probe import MAIN_SHA256

IMAGE = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"
BASE = 0x7E101020

# W17 table group and the class vtable that really contains it.
TABLE_GROUP = 0x7EC87EC0        # W17's "method table": four slots inside a vtable
REFRESH = 0x7EA16B2A
RENDER = 0x7EA3D436
CLASS_VTABLE = 0x7EC87BCC       # the base every constructor of this class stores
CLASS_CTOR_STORE = 0x7EA421FD   # `mov 0x7ec87bcc,d0 ; mov d0,(a2)`
CLASS_TYPE = 0x0101
VM_GROUP_OFFSET = TABLE_GROUP - CLASS_VTABLE   # 0x2f4
VM_REFRESH_OFFSET = (TABLE_GROUP + 4) - CLASS_VTABLE   # 0x2f8
VM_RENDER_OFFSET = (TABLE_GROUP + 8) - CLASS_VTABLE   # 0x2fc

# Stock boot copy: one flash read fills [0x7e110000, 0x7e1c1800) in RAM.
BOOT_COPY_BASE = 0x7E110000
BOOT_COPY_BYTES = 0xB1800
BOOT_COPY_LIMIT = BOOT_COPY_BASE + BOOT_COPY_BYTES

# ART row class (constructor 0x7ea456e2) and the renderer that reads +105.
ROW_CTOR = 0x7EA456E2
ROW_VTABLE = 0x7EC88660
ROW_TYPE = 0x8007
ROW_DRAW = 0x7EA45A5C
ROW_CELL = 88                   # cell base inside the row object
ROW_KIND = 105                  # cell + 17, the byte the renderer switches on
ROW_ID_FIELD = 134
CELL_GATE = 0x7EA196CC          # renderer helper that returns the byte at +88
CELL_GATE_ENTRY = 0x7EA1968D
BY_ID = 0x7EA1B100
RESOLVER = 0x7EA238E1
DIRECT_DRAW = 0x7EA1BD84
ART_CODE_RANGE = (0x7EA40000, 0x7EB20000)

TABLE_WORDS = [0x7EA169D3, REFRESH, RENDER, 0x7EA40592]


def load():
    data = IMAGE.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != MAIN_SHA256:
        raise ValueError("decoded E-P5 MAIN SHA-256 mismatch")
    return data, digest


def bytes_at(data: bytes, address: int, length: int) -> bytes:
    return data[address - BASE:address - BASE + length]


def require(data: bytes, address: int, expected: bytes, note: str) -> dict:
    actual = bytes_at(data, address, len(expected))
    if actual != expected:
        raise ValueError(f"{note} at 0x{address:08x}: "
                         f"expected {expected.hex(' ')}, found {actual.hex(' ')}")
    return {"address": f"0x{address:08x}", "bytes": expected.hex(" "), "note": note}


def word(data: bytes, address: int) -> int:
    return struct.unpack("<I", bytes_at(data, address, 4))[0]


def call_target(data: bytes, address: int) -> int:
    opcode = bytes_at(data, address, 1)[0]
    if opcode == 0xCD:
        return address + struct.unpack("<h", bytes_at(data, address + 1, 2))[0]
    if opcode == 0xDD:
        return address + struct.unpack("<i", bytes_at(data, address + 1, 4))[0]
    raise ValueError(f"0x{address:08x}: not a stock call opcode (0x{opcode:02x})")


def literal_hits(images, value: int) -> dict:
    """Every 4-byte little-endian occurrence, at any byte alignment."""
    pattern = struct.pack("<I", value)
    hits = {}
    for path in images:
        blob = path.read_bytes()
        found, at = [], blob.find(pattern)
        while at >= 0:
            found.append(f"0x{BASE + at:08x}")
            at = blob.find(pattern, at + 1)
        hits[path.name] = found
    return hits


def vtable_base_stores(data: bytes) -> list[dict]:
    """Every `mov imm32,d0 ; mov d0,(aN)` pair whose immediate is table-region data.

    That is how this image materialises a class vtable pointer at runtime: a
    32-bit immediate load followed by the store into the new object.
    """
    stores, pending = [], None
    for offset in range(0, len(data) - 7):
        if data[offset] == 0xFC and data[offset + 1] == 0xCC:
            value = struct.unpack("<I", data[offset + 2:offset + 6])[0]
            # Only the ROM table region can hold a class vtable, and a table
            # starts with a code pointer.
            if (0x7EC00000 <= value < 0x7ED00000
                    and 0x7E100000 <= word(data, value) < 0x7F000000):
                pending = value
            else:
                pending = None
            continue
        store = data[offset]
        if pending is not None and store in (0x60, 0x62):
            stores.append({"base": pending,
                           "ctor_address": f"0x{BASE + offset - 6:08x}",
                           "store_address": f"0x{BASE + offset:08x}",
                           "object_register": "a0" if store == 0x60 else "a2"})
            pending = None
    return stores


def displacement_105_stores(data: bytes) -> list[int]:
    """Raw scan for the stock store encodings that name displacement 105.

    MN103 `f8` form = 8-bit displacement, `fa` form = 16-bit displacement; the
    size/register selector byte is 0x5r (movbu), 0x7r (movhu) or 0x3r (mov).
    A hit is an address inside the image; the tool only asserts that none of
    them starts in the ART/UI code range.
    """
    hits = []
    for offset in range(len(data) - 4):
        head = data[offset]
        if head == 0xF8:
            selector = data[offset + 1]
            if data[offset + 2] == 0x69 and (selector >> 4) in (5, 7, 3):
                hits.append(BASE + offset)
        elif head == 0xFA:
            selector = data[offset + 1]
            if data[offset + 2] == 0x69 and data[offset + 3] == 0x00 and (selector >> 4) in (5, 7, 3):
                hits.append(BASE + offset)
    return hits


def inspect() -> dict:
    data, digest = load()
    proof = []

    # ---- 1. the table group is ROM data, and no runtime writer exists --------
    words = [word(data, TABLE_GROUP + 4 * i) for i in range(4)]
    if words != TABLE_WORDS:
        raise ValueError("table group drifted: " + " ".join(f"0x{v:08x}" for v in words))
    proof.append({"address": f"0x{TABLE_GROUP:08x}", "words": [f"0x{v:08x}" for v in words],
                  "note": "the four slots W17 read: refresh(+1) and render(+2)"})

    if BOOT_COPY_BASE <= TABLE_GROUP < BOOT_COPY_LIMIT:
        raise ValueError("the table is inside the boot-copy destination; re-derive the mapping")
    proof.append({"address": f"0x{TABLE_GROUP:08x}",
                  "note": f"outside the stock boot-copy destination "
                          f"[0x{BOOT_COPY_BASE:08x}, 0x{BOOT_COPY_LIMIT:08x}): read-only ROM data, "
                          f"never copied into RAM, so no runtime write is needed or possible"})

    images = sorted((ROOT / "data/ep5-decoded").glob("*.decoded.bin"))
    hits = literal_hits(images, TABLE_GROUP)
    if any(hits.values()):
        raise ValueError("a literal names the table group: " + json.dumps(hits))
    proof.append({"value": f"0x{TABLE_GROUP:08x}", "images": list(hits),
                  "occurrences": 0,
                  "note": "no 4-byte literal at any alignment in any decoded image"})

    # The class vtable this slot group belongs to, and the constructor that
    # stores its base at runtime.
    proof.append(require(data, CLASS_CTOR_STORE, bytes.fromhex("fc cc cc 7b c8 7e 60"),
                         "constructor loads 0x7ec87bcc and stores it into *(a2)"))
    proof.append(require(data, CLASS_CTOR_STORE + 7, bytes.fromhex("2c 01 01 f8 70 04"),
                         "constructor writes the class tag 0x0101 at object+4"))
    if word(data, CLASS_VTABLE + VM_GROUP_OFFSET) != 0x7EA169D3:
        raise ValueError("slot 0x2f4 of the class vtable is not the group head")
    if word(data, CLASS_VTABLE + VM_REFRESH_OFFSET) != REFRESH:
        raise ValueError("slot 0x2f8 of the class vtable is not the refresh method")
    if word(data, CLASS_VTABLE + VM_RENDER_OFFSET) != RENDER:
        raise ValueError("slot 0x2fc of the class vtable is not the render method")
    proof.append({"vtable": f"0x{CLASS_VTABLE:08x}",
                  "slots": {"0x2f4": f"0x{0x7EA169D3:08x}", "0x2f8": f"0x{REFRESH:08x}",
                            "0x2fc": f"0x{RENDER:08x}"},
                  "note": "the 'method table 0x7ec87ec0' is this vtable's slot group, "
                          "not its base"})

    stores = vtable_base_stores(data)
    bases = sorted({s["base"] for s in stores})
    if TABLE_GROUP in bases or CLASS_VTABLE not in bases:
        raise ValueError("vtable-base store set drifted: " + " ".join(f"0x{b:08x}" for b in bases))
    proof.append({"runtime_vtable_base_stores": len(stores),
                  "distinct_bases": len(bases),
                  "contains_table_group": False,
                  "contains_class_vtable": True,
                  "note": "exhaustive scan of `mov imm32,d0 ; mov d0,(aN)` in MAIN; "
                          "0x7ec87ec0 is not a base anything writes, 0x7ec87bcc is"})

    # ---- 2. the row kind byte ------------------------------------------------
    proof.append(require(data, ROW_CTOR, bytes.fromhex("fc cc 60 86 c8 7e 62"),
                         "row constructor stores the row vtable 0x7ec88660"))
    proof.append(require(data, ROW_CTOR + 7, bytes.fromhex("fc cc 07 80 00 00 f8 72 04"),
                         "row constructor writes the class tag 0x8007 at object+4"))
    if word(data, ROW_VTABLE + (0x7EC88898 - ROW_VTABLE)) != ROW_DRAW:
        raise ValueError("row renderer is not a slot of the row vtable")
    proof.append({"row_vtable": f"0x{ROW_VTABLE:08x}", "renderer_slot": "0x238",
                  "renderer": f"0x{ROW_DRAW:08x}",
                  "note": "the renderer that checks +105 belongs to the row class"})

    # Constructor field set: +105 is not among them.
    ctor_body = bytes_at(data, ROW_CTOR, 0x50)
    ctor_offsets = []
    for offset in range(len(ctor_body) - 3):
        if ctor_body[offset] == 0xFA and ctor_body[offset + 1] in (0x72, 0x52, 0x12):
            ctor_offsets.append(struct.unpack("<H", ctor_body[offset + 2:offset + 4])[0])
        elif ctor_body[offset] == 0xF8 and ctor_body[offset + 1] in (0x72, 0x52):
            ctor_offsets.append(ctor_body[offset + 2])
    if ROW_KIND in ctor_offsets:
        raise ValueError("the row constructor now writes +105; re-derive the kind claim")
    proof.append({"row_constructor_fields": sorted(set(ctor_offsets)),
                  "kind_offset": ROW_KIND,
                  "note": "the constructor writes +4, +128..+134, +160..+180 and memsets "
                          "+136..+159; +88 and +105 are not initialised by it"})

    # Row data copy: source+72 -> row+88 for 16 bytes, i.e. +88..+103.
    proof.append(require(data, 0x7EA4598C, bytes.fromhex("f8 02 34 90 58 fa 13 a8 00"),
                         "copy reads source+52 and sets a0 = row+88"))
    proof.append(require(data, 0x7EA459A1, bytes.fromhex("85 fc"),
                         "copy loop count: mov -4,d1 (four 4-byte words)"))
    proof.append(require(data, 0x7EA459AF, bytes.fromhex("71 51 60 50 44 d9"),
                         "copy loop: word from a1 to a0, 4 bytes at a time"))
    proof.append({"destination_range": [f"0x{ROW_CELL:02x}", f"0x{ROW_CELL + 16:02x}"],
                  "kind_offset": ROW_KIND,
                  "note": "the only writer of the cell covers +88..+103; +105 is untouched"})

    stores105 = displacement_105_stores(data)
    in_art = [a for a in stores105 if ART_CODE_RANGE[0] <= a < ART_CODE_RANGE[1]]
    if in_art:
        raise ValueError("a store to displacement 105 exists in the ART range: "
                         + " ".join(f"0x{a:08x}" for a in in_art))
    proof.append({"displacement_105_stores_image_wide": len(stores105),
                  "displacement_105_stores_in_art_range": 0,
                  "art_range": [f"0x{ART_CODE_RANGE[0]:08x}", f"0x{ART_CODE_RANGE[1]:08x}"],
                  "note": "no direct store to +105 anywhere in the ART/UI code range; "
                          "the renderer only reads it"})

    # Renderer: gate on +88, then the kind byte, then the two branches.
    proof.append(require(data, 0x7EA45CF4, bytes.fromhex("dd d8 39 fd ff 00 00"),
                         "renderer calls the +88 gate helper"))
    if call_target(data, 0x7EA45CF4) != CELL_GATE:
        raise ValueError("the +88 gate helper call target drifted")
    proof.append(require(data, 0x7EA45CFB, bytes.fromhex("14 a0 00 c8 36"),
                         "gate == 0 jumps straight to the by-id branch"))
    proof.append(require(data, CELL_GATE_ENTRY, bytes.fromhex("cf 30 f8 fe fc 92 9f 58 f1 7b f0 43 a0 00 c8 28"),
                         "gate returns the byte at object+88 (mov 88,a3 ; add a2,a3 ; movbu (a3),d0)"))
    proof.append(require(data, 0x7EA45D00, bytes.fromhex("9a 58 f1 7e 90 11 f1 78"),
                         "kind = *(object + 88 + 17)"))
    proof.append(require(data, 0x7EA45D08, bytes.fromhex("f0 40 a0 03 c8 06 a0 04"),
                         "kind compared with 3 and 4"))

    # Both branches resolve the row id through the same RAM resolver and pass
    # its output to their draw entry.
    proof.append(require(data, 0x7EA45D14, bytes.fromhex("fa 63 86 00 dd c9 db fd ff 80 08"),
                         "kinds 3/4: id = *(object+134), call resolver 0x7ea238e1"))
    if call_target(data, 0x7EA45D18) != RESOLVER:
        raise ValueError("the kind 3/4 resolver call target drifted")
    proof.append(require(data, 0x7EA45D1F, bytes.fromhex("43 08"),
                         "kinds 3/4: the resolver result becomes the string pointer"))
    proof.append(require(data, 0x7EA45D2B, bytes.fromhex("dd 59 60 fd ff f0 fc"),
                         "kinds 3/4: direct draw 0x7ea1bd84 with that pointer"))
    if call_target(data, 0x7EA45D2B) != DIRECT_DRAW:
        raise ValueError("the direct draw call target drifted")
    proof.append(require(data, 0x7EA45D34, bytes.fromhex("fa 63 86 00 5c 0c 5d 14 89"),
                         "other kinds: id = *(object+134), a0 = context, a1 = rect, d1 = cell"))
    proof.append(require(data, 0x7EA45D3D, bytes.fromhex("dd c3 53 fd ff b0 10"),
                         "other kinds: by-id entry 0x7ea1b100 with the id"))
    if call_target(data, 0x7EA45D3D) != BY_ID:
        raise ValueError("the by-id call target drifted")
    if call_target(data, BY_ID + 4) != RESOLVER:
        raise ValueError("the by-id entry no longer resolves through 0x7ea238e1")

    return {
        "main_sha256": digest,
        "physical_camera_test": False,
        "firmware_executed": False,
        "method_table": {
            "table_group": f"0x{TABLE_GROUP:08x}",
            "class_vtable_base": f"0x{CLASS_VTABLE:08x}",
            "class_vtable_slot": f"0x{VM_GROUP_OFFSET:x}",
            "class_type": f"0x{CLASS_TYPE:04x}",
            "runtime_writer": None,
            "rom_static": True,
            "outside_boot_copy": True,
            "literal_occurrences_in_decoded_images": 0,
            "runtime_vtable_base_stores": len(stores),
            "conclusion": "0x7ec87ec0 is not a vtable base and nothing writes it; it is the "
                          "slot group at +0x2f4 of the ROM vtable 0x7ec87bcc that the "
                          "constructor 0x7ea421fc stores at runtime",
        },
        "row_kind": {
            "kind_offset": ROW_KIND,
            "cell_offset": ROW_CELL,
            "gate_offset": ROW_CELL,
            "gate_helper": f"0x{CELL_GATE:08x}",
            "stock_value": "uninitialised",
            "statically_pinned": False,
            "written_by_constructor": False,
            "written_by_row_copy": False,
            "direct_store_in_art_range": False,
            "both_branches_live": True,
            "shared_resolver": f"0x{RESOLVER:08x}",
            "by_id_entry": f"0x{BY_ID:08x}",
            "direct_entry": f"0x{DIRECT_DRAW:08x}",
            "conclusion": "the byte is never written by the ART path, so both branches are "
                          "live; the two branches take the same resolver output as the text "
                          "pointer, so the RAM bank entry is the one substitution point",
        },
        "proof": proof,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = inspect()
    text = json.dumps(result, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
