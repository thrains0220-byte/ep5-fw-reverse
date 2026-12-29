"""Ticket 06 function-level Setup menu hook verification.

Runs the real E-P5 1.8 Setup menu lookup, visibility loop and f12 callback
dispatch in the offline MN103 model, then (when a candidate build is present)
executes the delivered Stage1 callback/visibility/key/release code and the
fixed-address Setup page drawing blob.  This is deliberately function-level:
owner decision e576 keeps the full cold boot out of scope.  No camera, no SD
card write, no hardware claim; evidence level is emu-verified.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import sys
import unittest

HERE = Path(__file__).resolve().parent
PACKAGE_ROOT = HERE.parent
REPO_ROOT = PACKAGE_ROOT.parents[1]
for entry in (PACKAGE_ROOT, REPO_ROOT):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

from ep5emu.function_harness import FunctionHarness, load_stock_plan  # noqa: E402
from ep5emu.loader import E_P5_PROFILE  # noqa: E402
from tools import setup_menu_hook as hook  # noqa: E402
from tools import stock_identity  # noqa: E402


def find_local_image() -> Path | None:
    env = os.environ.get("EP5_IMAGE")
    candidates = [Path(env)] if env else []
    candidates += [
        REPO_ROOT / "data/ep5-stock/OLY_E_108_1800_0000_0000.BIN",
        REPO_ROOT.parent / "ep5-w21-neutralize/data/ep5-stock/OLY_E_108_1800_0000_0000.BIN",
    ]
    for candidate in candidates:
        try:
            if candidate.is_file() and candidate.stat().st_size == 44826624:
                return candidate
        except OSError:
            continue
    return None


def find_candidate_build() -> Path | None:
    env = os.environ.get("EP5_CANDIDATE_BUILD")
    candidates = [Path(env)] if env else []
    candidates += [
        REPO_ROOT / "build/ticket06",
        REPO_ROOT / "build/ticket06-try",
    ]
    for candidate in candidates:
        manifest = candidate / "stage1/manifest.json"
        overlay = candidate / "stage1/MAIN.overlay.bin"
        if manifest.is_file() and overlay.is_file():
            try:
                report = json.loads(manifest.read_text(encoding="utf-8"))
                if report.get("setup_hook", {}).get("item_id") == hex(hook.NEW_ITEM_ID):
                    return candidate
            except (OSError, ValueError):
                continue
    return None


LOCAL_IMAGE = find_local_image()
CANDIDATE_BUILD = find_candidate_build()
STOCK_LANG = REPO_ROOT / "data/ep5-decoded/01_0101_427c0020.decoded.bin"
STOCK_MAIN = REPO_ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"

# synthetic HLE addresses inside mapped DRAM (not proposed E-P5 RAM)
CB_ADDR = 0x60080000
VIS_ADDR = 0x60080010
FN1_ADDR = 0x60080020
FN2_ADDR = 0x60080024
FILL_ADDR = 0x60080030
TEXT_ADDR = 0x60080040
OBJ_ADDR = 0x60020000
INNER_ADDR = 0x60021000
VTABLE_ADDR = 0x60021100
SINGLETON_ADDR = 0x60060000
SINGLETON_TABLE = 0x60060100
SURFACE_ADDR = 0x60022000
SURFACE_CTX = 0x60023000


def patched_harness(callback=CB_ADDR, visibility=VIS_ADDR, cave_code=b""):
    plan = load_stock_plan(LOCAL_IMAGE)
    stock = plan.container.main_block.payload
    harness = FunctionHarness(plan, E_P5_PROFILE)
    edit_set = [(address, old, new) for address, old, new, _ in
                hook.main_edits(stock, callback, visibility)]
    for address, old, new in edit_set:
        offset = address - stock_identity.MAIN_BASE
        assert stock[offset:offset + len(old)] == old
        harness.write(address, new)
    cave = hook.build_cave(stock, callback, visibility, cave_code)
    # synthetic runs leave the code tail absent but keep the fixed data/state
    harness.write(hook.CAVE_BASE, cave)
    return harness, stock, cave


@unittest.skipUnless(LOCAL_IMAGE is not None, "local E-P5 1.8 image not present (set EP5_IMAGE)")
class SetupMenuTableHookTests(unittest.TestCase):
    """Always-on function-level table lookup, visibility and callback dispatch."""

    @classmethod
    def setUpClass(cls):
        cls.plan = load_stock_plan(LOCAL_IMAGE)
        cls.stock = cls.plan.container.main_block.payload
        hook.check_main(cls.stock)

    def test_lossless_table_edits_point_into_the_ui_tail_cave(self):
        edits = hook.main_edits(self.stock, CB_ADDR, VIS_ADDR)
        by_addr = {address: (old, new, label) for address, old, new, label in edits}
        self.assertEqual(len(edits), 7)
        self.assertEqual(set(by_addr), set(hook.main_edit_addresses()))
        self.assertEqual(struct.unpack("<H", by_addr[0x7ED9A82A][1])[0], 8)
        self.assertEqual(struct.unpack("<I", by_addr[0x7ED9A82C][1])[0],
                         hook.CAVE_BASE + hook.ITEMS_OFFSET)
        self.assertEqual(struct.unpack("<I", by_addr[0x7ED98C9C][1])[0],
                         hook.CAVE_BASE + hook.F12_OFFSET)
        self.assertEqual(struct.unpack("<H", by_addr[0x7ED98CA0][1])[0], 2)
        self.assertEqual(struct.unpack("<H", by_addr[0x7EDB6A46][1])[0], 8)
        self.assertEqual(struct.unpack("<I", by_addr[0x7EDB6A48][1])[0],
                         hook.CAVE_BASE + hook.LABELS_OFFSET)
        self.assertEqual(struct.unpack("<I", by_addr[0x7E8E3F30][1])[0], VIS_ADDR)
        self.assertNotIn(0x7EDB6A4C, by_addr, "stock help pointer stays untouched")
        # The adjacent record read when help count becomes 8 is valid in image.
        help_extra = hook.STOCK_HELP_ADDR + 7 * 24
        self.assertLessEqual(help_extra + 24,
                             stock_identity.MAIN_BASE + len(self.stock))
        off = help_extra - stock_identity.MAIN_BASE
        key, lang = struct.unpack_from("<II", self.stock, off)
        self.assertNotEqual(key, hook.NEW_ITEM_ID)
        self.assertEqual(lang, 1504)

    def test_cave_copies_stock_records_and_appends_new_label_and_f12_record(self):
        cave = hook.build_cave(self.stock, CB_ADDR, VIS_ADDR)
        base = hook.STOCK_LABEL_ADDR - stock_identity.MAIN_BASE
        labels = cave[hook.LABELS_OFFSET:hook.LABELS_OFFSET + hook.LABELS_BYTES]
        self.assertEqual(labels[:7 * 24], self.stock[base:base + 7 * 24])
        key, lang, pad, kind = hook.RECORD.unpack_from(labels, 7 * 24)
        self.assertEqual((key, lang, pad, kind), (hook.NEW_ITEM_ID, hook.LABEL_LANG_ID,
                                                 b"\x00" * 14, 4))
        items = struct.unpack_from("<8H", cave, hook.ITEMS_OFFSET)
        self.assertEqual(items, (*hook.STOCK_SETUP_ITEMS, hook.NEW_ITEM_ID))
        f12 = cave[hook.F12_OFFSET:hook.F12_OFFSET + hook.F12_BYTES]
        self.assertEqual(f12[:12], self.stock[0x7ED98204 - stock_identity.MAIN_BASE:
                                              0x7ED98204 - stock_identity.MAIN_BASE + 12])
        self.assertEqual(struct.unpack_from("<IHHI", f12, 12),
                         (0, hook.NEW_ITEM_ID, 0, CB_ADDR))
        self.assertEqual(len(cave), hook.CAVE_BYTES)
        self.assertEqual(cave[hook.STATE_OFFSET:hook.STATE_OFFSET + 4], b"\x00\x00\x00\x00")

    def test_language_row8_empty_slots_get_custom_strings_without_resizing(self):
        lang = STOCK_LANG.read_bytes()
        identity = stock_identity.verify_language(lang)
        self.assertEqual(identity["sha256"], stock_identity.LANGUAGE_SHA256)
        edits, report = hook.language_edits(lang)
        self.assertEqual(report, hook.language_plan())
        patched = bytearray(lang)
        for offset, old, new in edits:
            self.assertEqual(patched[offset:offset + len(old)], old)
            self.assertNotEqual(old, new)
            patched[offset:offset + len(new)] = new
        self.assertEqual(len(patched), len(lang))
        for entry in report["entries"]:
            ptr_pos = int(entry["pointer_offset"], 16)
            new_ptr = struct.unpack_from("<I", patched, ptr_pos)[0]
            text_pos = int(entry["text_offset"], 16)
            self.assertEqual(new_ptr, hook.LANGUAGE_BASE + (text_pos - hook.LANGUAGE_ROW_FILE_OFFSET))
            units = patched[text_pos:text_pos + entry["bytes"]]
            text = units.decode("utf-16-le", errors="strict").rstrip("\x00")
            self.assertEqual(text, entry["text"])
        # Directory count, row header and row length are untouched.
        base = hook.LANGUAGE_ROW_FILE_OFFSET
        table, end = struct.unpack_from("<II", patched, base)
        self.assertEqual((end - table) // 4, hook.LANGUAGE_PTR_COUNT)
        row_start, row_len = struct.unpack_from("<II", patched, 8 * 16)
        self.assertEqual((row_start, row_len), (0x42B0EA00, hook.LANGUAGE_ROW_BYTES))

    def _install_lookup_hles(self, harness, visibility_fn):
        alloc_next = [0x60050000]
        calls = {"alloc": [], "memcpy": [], "visible": []}

        def alloc(args):
            size = args["r"][0]
            ptr = alloc_next[0]
            alloc_next[0] = (ptr + size + 15) & ~15
            calls["alloc"].append((size, ptr))
            return {"a0": ptr}

        def memcpy(args):
            dst, src, count = args["r"][4], args["r"][5], args["r"][0]
            harness.write(dst, harness.read(src, count))
            calls["memcpy"].append((dst, src, count))
            return {}

        def singleton(args):
            # The builder dereferences singleton[0] -> table -> slot0 predicate.
            harness.write_u32(SINGLETON_ADDR, SINGLETON_TABLE)
            harness.write_u32(SINGLETON_TABLE, VIS_ADDR)
            return {"a0": SINGLETON_ADDR}

        def visible(args):
            item = args["r"][0] & 0xFFFF
            calls["visible"].append(item)
            return {"d0": visibility_fn(item)}

        harness.hook(0x7E8901FB, "alloc", alloc)
        harness.hook(0x7E10646F, "memcpy", memcpy)
        harness.hook(0x7E66E78D, "singleton", singleton)
        harness.hook(VIS_ADDR, "visibility_slot0", visible)
        return calls

    def test_real_setup_lookup_runs_visibility_checker_over_eight_items(self):
        harness, stock, _cave = patched_harness()
        # 0x08f2 is disabled to verify 0 -> flag 1 and the next-enabled track.
        calls = self._install_lookup_hles(harness, lambda item: 0 if item == 0x08F2 else 1)
        obj = OBJ_ADDR
        harness.write(obj, bytes(256))
        harness.write_u32(obj + 52, hook.SETUP_PAGE_ID)
        harness.write_u32(obj + 56, 0x1234)
        harness.write_u16(obj + 62, 0xFFFF)
        harness.write_u16(obj + 72, 0xFFFF)
        harness.write_u16(obj + 74, 0xFFFF)
        stop = harness.call(0x7EAC1E39, regs={"a0": obj})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.alignment_traps, [])
        self.assertEqual(stop.bus_faults, [])
        self.assertEqual(len(calls["visible"]), 8)
        self.assertEqual(calls["visible"], [*hook.STOCK_SETUP_ITEMS, hook.NEW_ITEM_ID])
        self.assertEqual(harness.read_u16(obj + 60), 8)
        items_ptr = harness.read_u32(obj + 68)
        flags_ptr = harness.read_u32(obj + 64)
        copied = struct.unpack("<8H", harness.read(items_ptr, 16))
        self.assertEqual(copied, (*hook.STOCK_SETUP_ITEMS, hook.NEW_ITEM_ID))
        flags = struct.unpack("<8H", harness.read(flags_ptr, 16))
        self.assertEqual(flags, (0, 0, 0, 0, 0, 1, 0, 0))
        self.assertEqual(harness.read_u16(obj + 72), 0)
        self.assertEqual(harness.read_u16(obj + 74), 7)
        self.assertEqual(harness.read_u16(obj + 62), 7)

    def test_real_f12_special_handler_dispatches_appended_callback_with_a0_object(self):
        harness, stock, cave = patched_harness()
        hit = {}

        def record_check(args):
            return {"d0": 0}

        def first_virtual(args):
            return {"d0": 0}

        def second_virtual(args):
            return {"d0": hook.NEW_ITEM_ID}

        def callback(args):
            hit["a0"] = args["r"][4]
            hit["d0"] = args["r"][0]
            return {"d0": 0}

        harness.hook(0x7EABF7E4, "record_check", record_check)
        harness.hook(FN1_ADDR, "list_current_a", first_virtual)
        harness.hook(FN2_ADDR, "list_current_b", second_virtual)
        harness.hook(CB_ADDR, "setup_enter_callback", callback)
        obj = OBJ_ADDR
        harness.write(obj, bytes(0x100))
        # object fields used by 0x7eabf000: +76 count==1 check, +84 inner object,
        # +92 f12 records, +96 count, +100/+104 args to 0x7eabf7e4.
        harness.write_u16(obj + 76, 1)
        harness.write_u32(obj + 84, INNER_ADDR)
        harness.write_u32(obj + 92, hook.CAVE_BASE + hook.F12_OFFSET)
        harness.write_u16(obj + 96, 2)
        harness.write_u32(obj + 100, 0)
        harness.write_u16(obj + 104, 1)
        harness.write_u32(INNER_ADDR, VTABLE_ADDR)
        harness.write_u32(VTABLE_ADDR + 4, FN1_ADDR)
        harness.write_u32(VTABLE_ADDR + 16, FN2_ADDR)
        stop = harness.call(0x7EABEFFE, regs={"a0": obj})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.alignment_traps, [])
        self.assertEqual(stop.bus_faults, [])
        self.assertEqual(stop.registers[0], 1)  # handler returns 1
        self.assertEqual(hit.get("a0"), obj, "f12 callback ABI passes the menu object in a0")
        self.assertEqual(harness.read_u32(obj + 116), CB_ADDR)
        self.assertEqual(harness.read_u16(obj + 76), 2)
        self.assertEqual([entry["name"] for entry in stop.hle_calls].count("setup_enter_callback"), 1)


@unittest.skipUnless(CANDIDATE_BUILD is not None,
                     "candidate build (build/ticket06 or EP5_CANDIDATE_BUILD) not present")
class DeliveredSetupPageTests(unittest.TestCase):
    """Execute the delivered Stage1 callback, wrappers, keys, release and draw."""

    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads((CANDIDATE_BUILD / "stage1/manifest.json").read_text(encoding="utf-8"))
        cls.overlay = (CANDIDATE_BUILD / "stage1/MAIN.overlay.bin").read_bytes()
        cls.plan = load_stock_plan(LOCAL_IMAGE)
        cls.stock = cls.plan.container.main_block.payload
        symbols = cls.manifest["symbols"]
        cls.sym_enter = int(symbols["_ep5_setup_enter"], 16)
        cls.sym_visible = int(symbols["_ep5_setup_visible"], 16)
        cls.sym_key = int(symbols["_ep5_ui_owner_key"], 16)
        cls.sym_surface = int(symbols["_ep5_ui_owner_surface"], 16)
        cls.sym_release = int(symbols["_ep5_ui_owner_release"], 16)
        cls.sym_capture = int(symbols["_ep5_ui_owner_capture"], 16)
        cls.draw_address = hook.CAVE_BASE + hook.CODE_OFFSET
        cls.state_address = hook.CAVE_BASE + hook.STATE_OFFSET

    def candidate_harness(self):
        harness = FunctionHarness(self.plan, E_P5_PROFILE)
        harness.apply_bus_diff(self.stock, self.overlay)
        self.assertEqual(harness.read(self.state_address, 4), b"\x00\x00\x00\x00")
        return harness

    def write_surface(self, harness):
        # MN103 32-bit ep5_wheel_surface: ctx, columns, rows, fill, text.
        harness.write(SURFACE_ADDR, struct.pack("<5I", SURFACE_CTX, 40, 12,
                                                FILL_ADDR, TEXT_ADDR))

    def test_stage1_manifest_pins_the_setup_hook_and_capacity_gates(self):
        sh = self.manifest["setup_hook"]
        self.assertEqual(sh["callback_address"], self.sym_enter)
        self.assertEqual(sh["visibility_address"], self.sym_visible)
        self.assertEqual(sh["item_id"], hex(hook.NEW_ITEM_ID))
        self.assertEqual(sh["language"], hook.language_plan())
        self.assertEqual(sh["cave_base"], hex(hook.CAVE_BASE))
        self.assertEqual(self.manifest["assertions"]["setup_cave_at_ui_end"], True)
        self.assertLessEqual(self.manifest["memory_bytes"], self.manifest["memory_limit_bytes"])
        self.assertGreaterEqual(self.manifest["assertions"]["ui_static_region_headroom_bytes"], 0)
        self.assertEqual(self.manifest["assertions"]["setup_cave_tail_bytes"],
                         len(self.overlay[hook.CAVE_BASE - stock_identity.MAIN_BASE:
                                           hook.CAVE_BASE - stock_identity.MAIN_BASE +
                                           self.manifest["setup_hook"]["cave_bytes"]]))
        self.assertTrue(all(flag is False for flag in (
            self.manifest["installable"], self.manifest["physical_camera_test"])))

    def test_visibility_wrapper_enables_new_item_and_forwards_stock_ids(self):
        harness = self.candidate_harness()
        seen = []

        def stock_visible(args):
            item = args["r"][0] & 0xFFFF
            seen.append(item)
            return {"d0": 1 if item == 0x0014 else 0}

        harness.hook(setup_menu_hook_visible_stock(), "stock_visible", stock_visible)
        stop = harness.call(self.sym_visible, regs={"d0": hook.NEW_ITEM_ID})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.registers[0], 1)
        self.assertEqual(seen, [])
        stop = harness.call(self.sym_visible, regs={"d0": 0x0014})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.registers[0], 1)
        self.assertEqual(seen, [0x0014])
        stop = harness.call(self.sym_visible, regs={"d0": 0x001F})
        self.assertEqual(stop.registers[0], 0)
        self.assertEqual(seen, [0x0014, 0x001F])

    def test_callback_page_keys_and_draw_show_placeholders_and_state(self):
        harness = self.candidate_harness()
        self.write_surface(harness)
        stop = harness.call(self.sym_surface, regs={"d0": SURFACE_ADDR})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.alignment_traps, [])
        self.assertEqual(stop.bus_faults, [])

        stop = harness.call(self.sym_enter, regs={"d0": 0})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(harness.read(self.state_address, 4), b"\x01\x00\x00\x00")

        # DOWN -> cursor 1, OK -> choice 1, UP -> cursor 0, DOWN x2 -> cursor 2.
        for event, expected in ((0x9006, (1, 8)), (0x900C, (1, 1 << 16)),
                                (0x9004, (0, 1 << 16)), (0x9006, (1, 1 << 16)),
                                (0x9006, (2, 1 << 16))):
            stop = harness.call(self.sym_key, regs={"d0": event, "d1": 0})
            self.assertEqual(stop.reason, "returned", stop)
            self.assertEqual(stop.alignment_traps, [])
            self.assertEqual(stop.registers[0], 1, "setup page consumes navigation/OK")
            state = harness.read(self.state_address, 4)
            self.assertEqual(state[0], 1)
            self.assertEqual(state[1], expected[0])
            self.assertEqual(state[2], expected[1] >> 16)

        # Draw in the delivered blob (fixed address) and decode surface text.
        state = bytearray(harness.read(self.state_address, 4))
        state[1] = 1      # cursor = Warm
        state[2] = 2      # choice = Mono
        state[3] = 1      # service state = LUT
        harness.write(self.state_address, bytes(state))
        fills, texts = [], []

        def fill(args):
            sp = args["sp"]
            fills.append(dict(x=args["r"][1], y=harness.read_u32(sp + 12),
                              w=harness.read_u32(sp + 16), h=harness.read_u32(sp + 20),
                              rgb=harness.read_u32(sp + 24)))
            return {}

        def text(args):
            sp = args["sp"]
            ptr = harness.read_u32(sp + 16)
            units = bytearray()
            for index in range(16):
                ch = harness.read_u16(ptr + 2 * index)
                if not ch:
                    break
                units += struct.pack("<H", ch)
            texts.append(dict(x=args["r"][1], y=harness.read_u32(sp + 12),
                              text=units.decode("utf-16-le"), rgb=harness.read_u32(sp + 20)))
            return {}

        harness.hook(FILL_ADDR, "surface_fill", fill)
        harness.hook(TEXT_ADDR, "surface_text", text)
        stop = harness.call(self.draw_address, regs={"d0": SURFACE_ADDR})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.alignment_traps, [])
        self.assertEqual(stop.bus_faults, [])
        self.assertEqual(stop.registers[0], 1)
        self.assertEqual(fills[0]["w"], 40)
        self.assertEqual(fills[0]["h"], 12)
        self.assertIn({"x": 0, "y": 3, "w": 40, "h": 1, "rgb": 0x28506A}, fills[1:])
        by_y = {entry["y"]: entry["text"] for entry in texts}
        self.assertEqual(by_y[0], "EP5")
        self.assertEqual([by_y[2], by_y[3], by_y[4], by_y[5]],
                         ["Stock", "Warm", "Mono", "Off"])
        self.assertEqual(texts[[e["y"] for e in texts].index(3)]["rgb"], 0xFFFFFF,
                         "focused row is highlighted")
        self.assertEqual(by_y[8], "LUT")
        self.assertGreaterEqual(len(texts), 6)

    def test_back_half_press_playback_power_off_and_capture_close_cleanly(self):
        harness = self.candidate_harness()
        self.write_surface(harness)
        # IRQ lock/unlock veneers call the stock lock sites; model them as no-op.
        harness.hook(0x7E13487F, "irq_lock", lambda args: {"d0": 0})
        harness.hook(0x7E1348A0, "irq_unlock", lambda args: {})

        def open_page():
            stop = harness.call(self.sym_surface, regs={"d0": SURFACE_ADDR})
            self.assertEqual(stop.reason, "returned", stop)
            stop = harness.call(self.sym_enter, regs={"d0": 0})
            self.assertEqual(stop.reason, "returned", stop)
            self.assertEqual(harness.read(self.state_address, 1), b"\x01")

        # Back closes our page and returns 0 so stock handles the same key.
        open_page()
        stop = harness.call(self.sym_key, regs={"d0": 0x9014, "d1": 0})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.registers[0], 0)
        self.assertEqual(harness.read(self.state_address, 1), b"\x00")
        self.assertEqual(stop.alignment_traps, [])
        # After closing, the same surface no longer captures keys for the page.
        stop = harness.call(self.sym_key, regs={"d0": 0x9006, "d1": 0})
        self.assertEqual(stop.registers[0], 0)

        # Half-shutter (2), playback (3), power-off (4): release clears the page
        # synchronously before stock gets the event; key then passes through.
        for reason in (2, 3, 4):
            open_page()
            stop = harness.call(self.sym_release, regs={"d0": reason})
            self.assertEqual(stop.reason, "returned", stop)
            self.assertEqual(stop.alignment_traps, [])
            self.assertEqual(harness.read(self.state_address, 1), b"\x00")
            stop = harness.call(self.sym_key, regs={"d0": 0x9006, "d1": 0})
            self.assertEqual(stop.registers[0], 0)
        # Capture (REC send) also revokes the page without doing file work.
        open_page()
        stop = harness.call(self.sym_capture, regs={})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.alignment_traps, [])
        self.assertEqual(harness.read(self.state_address, 1), b"\x00")
        stop = harness.call(self.sym_key, regs={"d0": 0x9006, "d1": 0})
        self.assertEqual(stop.registers[0], 0)

    def test_draw_without_a_surface_leaves_stock_visible(self):
        harness = self.candidate_harness()
        # no surface bound: key hook must not capture keys, draw returns 0.
        harness.call(self.sym_enter, regs={"d0": 0})
        stop = harness.call(self.sym_key, regs={"d0": 0x9006, "d1": 0})
        self.assertEqual(stop.registers[0], 0, "no surface = stock keeps the keys")
        harness.write(self.state_address, b"\x01\x00\x00\x00")
        stop = harness.call(self.draw_address, regs={"d0": 0})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.registers[0], 0, "no surface = no drawing/no black screen")


def setup_menu_hook_visible_stock():
    return hook.STOCK_VISIBLE


if __name__ == "__main__":
    unittest.main()
