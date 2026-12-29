"""Ticket 06: lossless Setup-menu append hook for the pinned E-P5 1.8 image.

This module is the single source of truth for the Setup menu table edits, the
fixed cave data they point at, and the borrowed language-row-8 strings. Both
the firmware overlay builder (tools/build_native_core.py), the OE container
composer (tools/verify_card_package.py) and the local function-level ep5-emu
tests read the addresses and bytes from here.

Design (all addresses are CPU addresses in the decoded MAIN image):

  * Setup variant 0 â€” the only statically reachable variant, table entry at
    0x7ed9a828 â€” gets item_count 7 -> 8 at 0x7ed9a82a and its item_ids pointer
    repointed from 0x7ed9a532 to the 8-item cave array at 0x7e127d84.
  * Screen descriptor 0x7ed98c90 keeps its 36 B record: the f12 special table
    pointer at 0x7ed98c9c moves to the cave's 2x12 B table and count at
    0x7ed98ca0 goes 1 -> 2, preserving the stock Rec View record and appending
    one record whose callback is _ep5_setup_enter.
  * The Setup label descriptor at 0x7edb6a44 (the sixth 28 B entry of
    0x7edb69b8) gets count 7 -> 12 and its label array moves into the cave:
    12 x 24 B records. The original 7 records are copied byte for byte; the
    parent 0x0fa1 plus four stock page option ids 0x0fa2..0x0fa5 are appended
    with borrowed empty row-8 language slots. The stock help pointer stays
    untouched.
  * 0x7e8e3f30 slot0 (stock visibility predicate 0x7e66e7f4) points at the
    Stage1 wrapper _ep5_setup_visible so the new id is enabled while every
    stock id still forwards to the original predicate.
  * The cave also holds a copy of the real stock Setup page object vtable
    0x7ed9b000 with only the destructor and key-event slots replaced by Stage1
    hooks, plus the writable ep5_setup_state. _ep5_setup_enter creates a real
    stock page object through the stock factory 0x7eabe21a, patches it to the
    four option item ids, and stores it at menu_object + 88. No self-drawn
    surface page exists; stock rendering and key lifecycle stay in charge.
  * Language block 01 row 8: five borrowed empty ids (1459 parent label plus
    8, 9, 10, 11 option labels) get their pointer entries repointed into the
    row's zero-filled tail. No table length, row header or pointer count
    changes and the original bytes there are verified zero first.

Evidence level: model-verified / emu-verified only. No camera was executed.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import struct

from tools import stock_identity

# --- stock identity of the language block (block 01) -----------------------
LANGUAGE_SHA256 = "3841b463195455554ebf0ec80ee7e15c53394e43a54fdc646457b2b7d5b718d8"
LANGUAGE_BYTES = 22_937_536
LANGUAGE_ROW = 8  # English row
LANGUAGE_PTR_COUNT = 2317

# --- MAIN patch points (CPU addresses, pinned stock bytes checked by identity)
# The eight byte sites are verified by stock_identity.verify() as SETUP_MENU_SITES.
VARIANT_COUNT = (0x7ED9A82A, "0700")
VARIANT_TABLE = (0x7ED9A82C, "32a5d97e")
PAGE_F12_PTR = (0x7ED98C9C, "0482d97e")
PAGE_F12_COUNT = (0x7ED98CA0, "0100")
LABEL_COUNT = (0x7EDB6A46, "0700")
LABEL_PTR = (0x7EDB6A48, "685bdb7e")
HELP_PTR = (0x7EDB6A4C, "f85edb7e")
VISIBILITY_SLOT = (0x7E8E3F30, "f4e7667e")
STOCK_VISIBLE = 0x7E66E7F4
SETUP_PAGE_ID = 0x36
STOCK_SETUP_ITEMS = (0x0014, 0x03F1, 0x001F, 0x0013, 0x0937, 0x08F2, 0x0824)
STOCK_F12_RECORD = (0, 0x0013, 0, 0)  # type, item_id, pad, callback
STOCK_LABEL_ADDR = 0x7EDB5B68
STOCK_HELP_ADDR = 0x7EDB5EF8
STOCK_DESCRIPTOR_ADDR = 0x7EDB69B8
STOCK_DESCRIPTOR_COUNT = 6
STOCK_DESCRIPTOR_STRIDE = 28
STOCK_VARIANT_TABLE = 0x7ED9A828
STOCK_TOP_TABLE = 0x7ED9A898

# --- the appended entry and borrowed language slots ------------------------
# 0x0FA1 is the appended Setup menu item. Its native stock subpage uses four
# stock page items 0x0FA2..0x0FA5 (rendered through the same Setup page label
# descriptor table and stock page object vtable) so the option labels live in
# LANGUAGE01 row 8 borrowed empty slots just like the parent label.
NEW_ITEM_ID = 0x0FA1
LABEL_LANG_ID = 1459
LABEL_TEXT = "Quasi-LUT"
OPTION_ITEM_IDS = (0x0FA2, 0x0FA3, 0x0FA4, 0x0FA5)
OPTION_LANG_IDS = (8, 9, 10, 11)
OPTION_TEXTS = ("Stock", "Warm", "Silver", "Off")
LABEL_POINTER = 0xBFF44784  # row 8 string directory address inside the row
LANGUAGE_BASE = 0xBFF2A200   # row-local pointer base recorded in the row
LANGUAGE_TAIL_OFFSET = 0x1CA48  # first recommended aligned zero-fill byte
LANGUAGE_ROW_FILE_OFFSET = 0x34E9E0
LANGUAGE_ROW_BYTES = 0x1CC00

# --- the cave in the unused tail of the UI safe region ---------------------
# The UI static image ends at 0x7e120080 + 32004 = 0x7e127d84; the region ends
# at 0x7e128000, leaving 636 B that is still inside both the UI safe window and
# the stock boot-copy block.  Layout (fixed addresses, no linker symbols):
#   +0x00  16 B  8-item u16 array (7 stock + new id)
#   +0x10  24 B  2 x 12 B f12 records (stock Rec View + new enter callback)
#   +0x28  72 B  copy of stock Setup page vtable with Stage1 destroy/event hooks
#   +0xE8   4 B  writable ep5_setup_state {open, cursor, choice, state}
#   +0xF0 288 B  12 x 24 B label records (7 stock + parent + 4 option labels)
CAVE_BASE = 0x7E127D84
CAVE_LIMIT = 0x7E128000
ITEMS_OFFSET = 0x00
ITEMS_BYTES = 16          # 8 x u16
F12_OFFSET = 0x10
F12_BYTES = 24            # 2 x 12 B records
VTABLE_OFFSET = 0x28
VTABLE_BYTES = 72         # stock 0x7ed9b000 object vtable (through +0x44)
STOCK_SUBPAGE_VTABLE = 0x7ED9B000
DESTRUCTOR_SLOT = 0x28
EVENT_SLOT = 0x44
STATE_OFFSET = 0xE8
STATE_BYTES = 4
LABELS_OFFSET = 0xF0
LABELS_BYTES = 288        # 12 x 24 B records
CAVE_BYTES = LABELS_OFFSET + LABELS_BYTES  # fixed, no cave code blob

RECORD = struct.Struct("<II14sH")  # {u32 key; u32 lang_id; 14 zero; u16 kind}


class SetupHookError(ValueError):
    """Raised when a stock byte, table shape or language row does not match."""


def _expected(hex_bytes: str) -> bytes:
    return bytes.fromhex(hex_bytes)


def main_sites():
    """Return ((address, expected_hex, label), ...) for the stock identity gate."""
    return (
        (*VARIANT_COUNT, "setup_variant0_count"),
        (*VARIANT_TABLE, "setup_variant0_items"),
        (*PAGE_F12_PTR, "setup_page_f12_table"),
        (*PAGE_F12_COUNT, "setup_page_f12_count"),
        (*LABEL_COUNT, "setup_label_descriptor_count"),
        (*LABEL_PTR, "setup_label_descriptor_labels"),
        (*HELP_PTR, "setup_label_descriptor_help"),
        (*VISIBILITY_SLOT, "setup_visibility_slot0"),
    )


def check_main(stock: bytes):
    """Verify every Setup stock byte and table invariant; fail closed."""
    if hashlib.sha256(stock).hexdigest() != stock_identity.STOCK_HASH:
        raise SetupHookError("MAIN is not the pinned E-P5 1.8 image")
    base = stock_identity.MAIN_BASE
    for address, expected, label in main_sites():
        offset = address - base
        if stock[offset:offset + len(expected) // 2] != _expected(expected):
            raise SetupHookError(f"stock bytes differ at {label} ({address:#x})")
    # The label descriptor is the sixth 28-byte group descriptor for page 0x36.
    desc = STOCK_DESCRIPTOR_ADDR + 5 * STOCK_DESCRIPTOR_STRIDE
    key, count, labels, help_addr = struct.unpack_from("<HHI I", stock, desc - base)
    if (key, count, labels, help_addr) != (5, 7, STOCK_LABEL_ADDR, STOCK_HELP_ADDR):
        raise SetupHookError("Setup label descriptor shape changed")
    # Original 7 item ids owned by variant 0 must be the documented stock list.
    items_off = 0x7ED9A532 - base
    ids = struct.unpack_from("<7H", stock, items_off)
    if ids != STOCK_SETUP_ITEMS:
        raise SetupHookError("Setup variant 0 item ids changed")
    # The stock f12 record is exactly the Rec View record with a zero callback.
    f12 = struct.unpack_from("<IHHI", stock, 0x7ED98204 - base)
    if f12 != STOCK_F12_RECORD:
        raise SetupHookError("stock f12 special record changed")
    # Visibility slot0 is the stock predicate.
    slot = struct.unpack_from("<I", stock, VISIBILITY_SLOT[0] - base)[0]
    if slot != STOCK_VISIBLE:
        raise SetupHookError("visibility slot0 is not the stock predicate")
    return True


def build_cave(stock: bytes, callback_address: int, visibility_address: int,
               event_address: int, destroy_address: int) -> bytes:
    """Assemble the cave tail: item/f12/vtable/label data and writable state.

    The stock Setup help pointer stays untouched; descriptor count becomes 12,
    so one extra 24 B record at 0x7edb5ef8+12*24 is read while scanning; that
    is a valid in-image record whose key cannot match, so the original seven
    help records are preserved and the new items resolve to no help text.
    """
    check_main(stock)
    if not callback_address or not visibility_address or not event_address or not destroy_address:
        raise SetupHookError("callback, visibility, event and destroy addresses are required")
    base = stock_identity.MAIN_BASE
    items = struct.pack("<8H", *STOCK_SETUP_ITEMS, NEW_ITEM_ID)
    f12 = struct.pack("<IHHI", *STOCK_F12_RECORD)
    f12 += struct.pack("<IHHI", 0, NEW_ITEM_ID, 0, callback_address)
    stock_labels = stock[STOCK_LABEL_ADDR - base:STOCK_LABEL_ADDR - base + 7 * 24]
    labels = stock_labels
    labels += RECORD.pack(NEW_ITEM_ID, LABEL_LANG_ID, b"\x00" * 14, 4)
    for item_id, lang_id in zip(OPTION_ITEM_IDS, OPTION_LANG_IDS):
        labels += RECORD.pack(item_id, lang_id, b"\x00" * 14, 4)
    if len(labels) != LABELS_BYTES:
        raise SetupHookError("label array size mismatch")
    vt_off = STOCK_SUBPAGE_VTABLE - base
    vtable = bytearray(stock[vt_off:vt_off + VTABLE_BYTES])
    if len(vtable) != VTABLE_BYTES:
        raise SetupHookError("stock subpage vtable is outside MAIN")
    struct.pack_into("<I", vtable, DESTRUCTOR_SLOT, destroy_address)
    struct.pack_into("<I", vtable, EVENT_SLOT, event_address)
    cave = bytearray(CAVE_BYTES)
    cave[ITEMS_OFFSET:ITEMS_OFFSET + ITEMS_BYTES] = items
    cave[F12_OFFSET:F12_OFFSET + F12_BYTES] = f12
    cave[VTABLE_OFFSET:VTABLE_OFFSET + VTABLE_BYTES] = vtable
    cave[LABELS_OFFSET:LABELS_OFFSET + LABELS_BYTES] = labels
    # state at +0xE8 stays zero in the image (boot copy makes it writable RAM)
    return bytes(cave)


def main_edit_addresses():
    """Addresses main_edits() writes, in a deterministic order."""
    return (VARIANT_COUNT[0], VARIANT_TABLE[0], PAGE_F12_PTR[0], PAGE_F12_COUNT[0],
            LABEL_COUNT[0], LABEL_PTR[0], VISIBILITY_SLOT[0])


def main_edits(stock: bytes, callback_address: int, visibility_address: int):
    """Return [(cpu_address, expected_bytes, replacement_bytes, label), ...]."""
    check_main(stock)
    base = stock_identity.MAIN_BASE

    def stock_slice(address: int, length: int) -> bytes:
        return stock[address - base:address - base + length]

    def replace(address: int, old: bytes, new: bytes, label: str):
        if len(old) != len(new):
            raise SetupHookError(f"edit does not preserve size: {label}")
        if stock_slice(address, len(old)) != old:
            raise SetupHookError(f"unexpected stock bytes at {label}")
        return (address, old, new, label)

    cave = CAVE_BASE
    edits = [
        replace(VARIANT_COUNT[0], b"\x07\x00", struct.pack("<H", 8), "Setup variant0 count 7->8"),
        replace(VARIANT_TABLE[0], struct.pack("<I", 0x7ED9A532), struct.pack("<I", cave + ITEMS_OFFSET),
                "Setup variant0 items -> cave"),
        replace(PAGE_F12_PTR[0], struct.pack("<I", 0x7ED98204), struct.pack("<I", cave + F12_OFFSET),
                "Setup page f12 table -> cave"),
        replace(PAGE_F12_COUNT[0], b"\x01\x00", struct.pack("<H", 2), "Setup page f12 count 1->2"),
        replace(LABEL_COUNT[0], b"\x07\x00", struct.pack("<H", 12), "Setup label descriptor count 7->12"),
        replace(LABEL_PTR[0], struct.pack("<I", STOCK_LABEL_ADDR), struct.pack("<I", cave + LABELS_OFFSET),
                "Setup label array -> cave"),
        replace(VISIBILITY_SLOT[0], struct.pack("<I", STOCK_VISIBLE),
                struct.pack("<I", visibility_address), "Setup visibility slot0 -> Stage1 wrapper"),
    ]
    return edits


def language_plan():
    """Static layout of the borrowed row-8 entries (no stock read)."""
    base_off = LANGUAGE_ROW_FILE_OFFSET
    dir_off = base_off + (0xBFF44784 - LANGUAGE_BASE)
    entries = []
    text_off = base_off + LANGUAGE_TAIL_OFFSET
    specs = [("label", LABEL_LANG_ID, LABEL_TEXT)]
    specs += [("option_label", lang_id, text)
              for lang_id, text in zip(OPTION_LANG_IDS, OPTION_TEXTS)]
    for kind, lang_id, text in specs:
        length = (len(text) + 1) * 2
        if text_off + length > base_off + LANGUAGE_ROW_BYTES:
            raise SetupHookError("borrowed language string exceeds row tail")
        entries.append(dict(kind=kind, lang_id=lang_id, text=text,
                            pointer_offset=hex(dir_off + 4 * lang_id),
                            text_offset=hex(text_off), bytes=length))
        text_off += length
    return dict(
        row=LANGUAGE_ROW, row_file_offset=hex(base_off),
        pointer_directory_offset=hex(dir_off),
        entries=entries,
        pointer_count_unchanged=LANGUAGE_PTR_COUNT, row_length_unchanged=True,
        tail_was_zero_filled=True, language_sha256=LANGUAGE_SHA256,
    )


def language_edits(stock_lang: bytes):
    """Return (edits, report) for the borrowed row-8 language entries.

    `edits` is the (file offset, old bytes, new bytes) list consumed by
    tools.film_update.build_update(..., language_edits=edits).  Pointer entries
    and texts are verified against the stock block first; row length, directory
    count and header stay untouched.
    """
    if len(stock_lang) != LANGUAGE_BYTES or \
            hashlib.sha256(stock_lang).hexdigest() != LANGUAGE_SHA256:
        raise SetupHookError("language block is not the pinned E-1.8 block 01")
    row_off = LANGUAGE_ROW * 16
    start, length = struct.unpack_from("<II", stock_lang, row_off)
    if start != 0x42B0EA00 or length != LANGUAGE_ROW_BYTES:
        raise SetupHookError("language row 8 descriptor changed")
    if LANGUAGE_ROW_FILE_OFFSET != start - 0x427C0020:
        raise SetupHookError("language row 8 file offset mismatch")
    base_off = LANGUAGE_ROW_FILE_OFFSET
    table = struct.unpack_from("<I", stock_lang, base_off)[0]
    end = struct.unpack_from("<I", stock_lang, base_off + 4)[0]
    if table != 0xBFF44784 or (end - table) // 4 != LANGUAGE_PTR_COUNT:
        raise SetupHookError("language row 8 directory changed")
    dir_off = base_off + (table - LANGUAGE_BASE)
    plan = language_plan()
    tail_start = base_off + LANGUAGE_TAIL_OFFSET
    if any(stock_lang[tail_start:base_off + LANGUAGE_ROW_BYTES]):
        raise SetupHookError("language row tail is not zero-filled")

    def enc(text: str) -> bytes:
        return text.encode("utf-16-le") + b"\x00\x00"

    edits = []
    for entry in plan["entries"]:
        entry_id = entry["lang_id"]
        text = enc(entry["text"])
        text_off = int(entry["text_offset"], 16)
        if len(text) != entry["bytes"]:
            raise SetupHookError("language entry byte count drifted")
        ptr_pos = dir_off + 4 * entry_id
        old_ptr = struct.unpack_from("<I", stock_lang, ptr_pos)[0]
        old_pos = base_off + (old_ptr - LANGUAGE_BASE)
        if old_pos < base_off or old_pos + 2 > base_off + LANGUAGE_ROW_BYTES or \
                stock_lang[old_pos:old_pos + 2] != b"\x00\x00":
            raise SetupHookError(f"language entry {entry_id} is not an empty string")
        new_ptr = LANGUAGE_BASE + (text_off - base_off)
        edits.append((ptr_pos, struct.pack("<I", old_ptr), struct.pack("<I", new_ptr)))
        edits.append((text_off, bytes(len(text)), text))
    spans = sorted((offset, offset + len(old)) for offset, old, _ in edits)
    for (a, b), (c, d) in zip(spans, spans[1:]):
        if c < b:
            raise SetupHookError("overlapping language edits")
    return edits, plan


def apply_main_overlay(stock: bytes, cave: bytes, edits) -> bytes:
    """Apply Setup edits + cave to a copy of stock; enforce declared-only changes."""
    out = bytearray(stock)
    base = stock_identity.MAIN_BASE
    declared = bytearray(len(out))
    for address, old, new, _ in edits:
        offset = address - base
        if bytes(out[offset:offset + len(old)]) != old:
            raise SetupHookError(f"edit conflict at {address:#x}")
        out[offset:offset + len(new)] = new
        for i in range(len(new)):
            declared[offset + i] = 1
    cave_off = CAVE_BASE - base
    if bytes(out[cave_off:cave_off + len(cave)]) != b"\xff" * len(cave):
        raise SetupHookError("Setup cave region is not erased in stock")
    out[cave_off:cave_off + len(cave)] = cave
    for i in range(len(cave)):
        declared[cave_off + i] = 1
    return bytes(out), declared
