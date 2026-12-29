"""Ticket 06 function-level Setup menu hook verification.

Runs the real E-P5 1.8 Setup menu lookup, visibility loop, f12 callback
dispatch, stock menu screen factory and native 0x7ed9b000 subpage key/event
lifecycle in the offline MN103 model, then (when a candidate build is present)
executes the delivered Stage1 factory bridge, visibility wrapper, vtable event/
destroy hooks and release/capture glue with no self-drawn surface. This is
deliberately function-level: owner decision e576 keeps the full cold boot out
of scope. No camera, no SD card write, no hardware claim; evidence level is
emu-verified.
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
        REPO_ROOT / "build/ticket07b",
        REPO_ROOT / "build/ticket07b-try",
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
EVT_ADDR = 0x60080014
DST_ADDR = 0x60080018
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
    cave = hook.build_cave(stock, callback, visibility, EVT_ADDR, DST_ADDR)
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
        self.assertEqual(struct.unpack("<H", by_addr[0x7EDB6A46][1])[0], 12)
        self.assertEqual(struct.unpack("<I", by_addr[0x7EDB6A48][1])[0],
                         hook.CAVE_BASE + hook.LABELS_OFFSET)
        self.assertEqual(struct.unpack("<I", by_addr[0x7E8E3F30][1])[0], VIS_ADDR)
        self.assertNotIn(0x7EDB6A4C, by_addr, "stock help pointer stays untouched")
        # The adjacent record read when help count becomes 12 is valid in image.
        help_extra = hook.STOCK_HELP_ADDR + 7 * 24
        self.assertLessEqual(help_extra + 24,
                             stock_identity.MAIN_BASE + len(self.stock))
        off = help_extra - stock_identity.MAIN_BASE
        key, lang = struct.unpack_from("<II", self.stock, off)
        self.assertNotEqual(key, hook.NEW_ITEM_ID)
        self.assertEqual(lang, 1504)

    def test_cave_copies_stock_records_and_appends_labels_f12_vtable(self):
        cave = hook.build_cave(self.stock, CB_ADDR, VIS_ADDR, EVT_ADDR, DST_ADDR)
        base = hook.STOCK_LABEL_ADDR - stock_identity.MAIN_BASE
        labels = cave[hook.LABELS_OFFSET:hook.LABELS_OFFSET + hook.LABELS_BYTES]
        self.assertEqual(len(labels), 12 * 24)
        self.assertEqual(labels[:7 * 24], self.stock[base:base + 7 * 24])
        key, lang, pad, kind = hook.RECORD.unpack_from(labels, 7 * 24)
        self.assertEqual((key, lang, pad, kind), (hook.NEW_ITEM_ID, hook.LABEL_LANG_ID,
                                                 b"\x00" * 14, 4))
        for index, (item_id, lang_id) in enumerate(
                zip(hook.OPTION_ITEM_IDS, hook.OPTION_LANG_IDS)):
            key, lang, pad, kind = hook.RECORD.unpack_from(labels, (8 + index) * 24)
            self.assertEqual((key, lang, pad, kind),
                             (item_id, lang_id, b"\x00" * 14, 4))
        vt_off = hook.STOCK_SUBPAGE_VTABLE - stock_identity.MAIN_BASE
        vt = bytearray(self.stock[vt_off:vt_off + hook.VTABLE_BYTES])
        vt[hook.DESTRUCTOR_SLOT:hook.DESTRUCTOR_SLOT + 4] = struct.pack("<I", DST_ADDR)
        vt[hook.EVENT_SLOT:hook.EVENT_SLOT + 4] = struct.pack("<I", EVT_ADDR)
        self.assertEqual(cave[hook.VTABLE_OFFSET:hook.VTABLE_OFFSET + hook.VTABLE_BYTES],
                         bytes(vt))
        items = struct.unpack_from("<8H", cave, hook.ITEMS_OFFSET)
        self.assertEqual(items, (*hook.STOCK_SETUP_ITEMS, hook.NEW_ITEM_ID))
        f12 = cave[hook.F12_OFFSET:hook.F12_OFFSET + hook.F12_BYTES]
        self.assertEqual(f12[:12], self.stock[0x7ED98204 - stock_identity.MAIN_BASE:
                                              0x7ED98204 - stock_identity.MAIN_BASE + 12])
        self.assertEqual(struct.unpack_from("<IHHI", f12, 12),
                         (0, hook.NEW_ITEM_ID, 0, CB_ADDR))
        self.assertEqual(len(cave), hook.CAVE_BYTES)
        self.assertEqual(cave[hook.STATE_OFFSET:hook.STATE_OFFSET + 4], b"\x00\x00\x00\x00")
        self.assertEqual(hook.CAVE_BASE + hook.STATE_OFFSET, 0x7E127E6C)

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
        seen_ids = set()
        for entry in report["entries"]:
            ptr_pos = int(entry["pointer_offset"], 16)
            new_ptr = struct.unpack_from("<I", patched, ptr_pos)[0]
            text_pos = int(entry["text_offset"], 16)
            self.assertEqual(new_ptr, hook.LANGUAGE_BASE + (text_pos - hook.LANGUAGE_ROW_FILE_OFFSET))
            units = patched[text_pos:text_pos + entry["bytes"]]
            text = units.decode("utf-16-le", errors="strict").rstrip("\x00")
            self.assertEqual(text, entry["text"])
            seen_ids.add(entry["lang_id"])
        self.assertEqual(seen_ids, {hook.LABEL_LANG_ID, *hook.OPTION_LANG_IDS})
        self.assertEqual(set(hook.OPTION_TEXTS), {"Stock", "Warm", "Silver", "Off"})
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
class DeliveredNativeSubpageTests(unittest.TestCase):
    """Execute the delivered stock page factory and native key lifecycle."""

    DESC_ADDR = 0x60081000
    SINGLETON_ADDR = 0x60082000

    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads((CANDIDATE_BUILD / "stage1/manifest.json").read_text(encoding="utf-8"))
        cls.overlay = (CANDIDATE_BUILD / "stage1/MAIN.overlay.bin").read_bytes()
        cls.plan = load_stock_plan(LOCAL_IMAGE)
        cls.stock = cls.plan.container.main_block.payload
        cls.symbols = cls.manifest["symbols"]
        cls.state_addr = hook.CAVE_BASE + hook.STATE_OFFSET
        cls.vtable_addr = hook.CAVE_BASE + hook.VTABLE_OFFSET

    def symbol(self, name):
        if name not in self.symbols:
            raise AssertionError(f"Stage1 is missing the required stock-binding symbol: {name}")
        return int(self.symbols[name], 16)

    def candidate_harness(self):
        harness = FunctionHarness(self.plan, E_P5_PROFILE)
        harness.apply_bus_diff(self.stock, self.overlay)
        # Stock runtime has completed its first UI notify once menus exist; skip
        # the unrelated async service delay marker in the function-level model.
        harness.write_u32(0x602BEF28, 1)
        alloc_next = [0x60050000]
        calls = {"alloc": [], "free": [], "memcpy": [], "visible": []}

        def alloc(args):
            size = args["r"][0]
            ptr = alloc_next[0]
            alloc_next[0] = (ptr + size + 15) & ~15
            calls["alloc"].append((size, ptr))
            return {"a0": ptr}

        def free(args):
            ptr = args["r"][4]
            calls["free"].append(ptr)
            return {}

        def memcpy(args):
            dst, src, count = args["r"][4], args["r"][5], args["r"][0]
            harness.write(dst, harness.read(src, count))
            calls["memcpy"].append((dst, src, count))
            return {}

        def singleton(args):
            # The stock UI singleton vtable slot0 is the patched stock visibility
            # table slot; point straight at that real table address in RAM.
            harness.write_u32(self.SINGLETON_ADDR, 0x7E8E3F30)
            return {"a0": self.SINGLETON_ADDR}

        def stock_visible(args):
            item = args["r"][0] & 0xFFFF
            calls["visible"].append(item)
            return {"d0": 1}

        harness.hook(0x7E8901F3, "alloc_obj", alloc)
        harness.hook(0x7E8901FB, "alloc_arr", alloc)
        harness.hook(0x7E89020B, "free", free)
        harness.hook(0x7E890203, "free_object", free)
        harness.hook(0x7E10646F, "memcpy", memcpy)
        harness.hook(0x7E66E78D, "singleton", singleton)
        harness.hook(0x7E66E7F4, "stock_visible", stock_visible)
        # Stock async UI notify / delay services are outside function scope.
        harness.hook(0x7EB1A475, "ui_notify", lambda args: {})
        harness.hook(0x7EB1A49C, "ui_delay", lambda args: {})
        harness.hook(0x7E13487F, "irq_lock", lambda args: {"d0": 0})
        harness.hook(0x7E1348A0, "irq_unlock", lambda args: {})
        return harness, calls

    def make_setup_menu(self, harness):
        harness.write_u32(self.DESC_ADDR, 0x37)
        stop = harness.call(self.symbol("_ep5_setup_factory"),
                            regs={"d0": self.DESC_ADDR, "d1": 5})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.alignment_traps, [])
        self.assertEqual(stop.bus_faults, [])
        return stop.registers[0]

    def menu_event(self, harness, menu, event):
        stop = harness.call(0x7EABE257, regs={"a0": menu, "d0": event, "d1": 0})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.alignment_traps, [])
        self.assertEqual(stop.bus_faults, [])
        return stop

    def test_stock_menu_right_enters_native_subpage_at_plus_88(self):
        harness, _calls = self.candidate_harness()
        menu = self.make_setup_menu(harness)
        self.assertNotEqual(menu, 0)
        root = harness.read_u32(menu + 84)
        self.assertNotEqual(root, 0)
        self.assertEqual(harness.read_u16(root + 60), 8)
        for _ in range(7):
            self.menu_event(harness, menu, 0x9006)  # stock DOWN navigation
        self.assertEqual(harness.read_u16(root + 62), 7)
        self.menu_event(harness, menu, 0x900A)      # stock RIGHT/enter path
        self.assertEqual(harness.read_u16(menu + 76), 2)
        sub = harness.read_u32(menu + 88)
        self.assertNotEqual(sub, 0, "f12 callback must write a native object to +88")
        self.assertEqual(harness.read_u32(sub), self.vtable_addr)
        self.assertEqual(harness.read_u16(sub + 60), 4)
        self.assertEqual(harness.read_u16(sub + 62), 0)
        self.assertEqual(harness.read_u16(sub + 72), 0)
        self.assertEqual(harness.read_u16(sub + 74), 3)
        items_ptr = harness.read_u32(sub + 68)
        flags_ptr = harness.read_u32(sub + 64)
        self.assertEqual(struct.unpack("<4H", harness.read(items_ptr, 8)),
                         hook.OPTION_ITEM_IDS)
        self.assertEqual(struct.unpack("<4H", harness.read(flags_ptr, 8)),
                         (0, 0, 0, 0))
        self.assertEqual(harness.read(self.state_addr, 4), b"\x01\x00\x00\x00")
        # The stock Setup page label table now resolves all four option labels.
        labels = harness.read(hook.CAVE_BASE + hook.LABELS_OFFSET, hook.LABELS_BYTES)
        for index, (item_id, lang_id) in enumerate(
                zip(hook.OPTION_ITEM_IDS, hook.OPTION_LANG_IDS)):
            key, lang, pad, kind = hook.RECORD.unpack_from(labels, (8 + index) * 24)
            self.assertEqual((key, lang, pad, kind),
                             (item_id, lang_id, b"\x00" * 14, 4))

    def test_native_subpage_navigation_and_ok_commits_choice(self):
        harness, _calls = self.candidate_harness()
        menu = self.make_setup_menu(harness)
        for _ in range(7):
            self.menu_event(harness, menu, 0x9006)
        self.menu_event(harness, menu, 0x900A)
        sub = harness.read_u32(menu + 88)
        self.assertNotEqual(sub, 0)
        self.assertEqual(harness.read_u16(sub + 62), 0)
        # Stock DOWN/UP move the stock page cursor through the real prev/next slots.
        self.menu_event(harness, menu, 0x9006)
        self.assertEqual(harness.read_u16(sub + 62), 1)
        self.menu_event(harness, menu, 0x9004)
        self.assertEqual(harness.read_u16(sub + 62), 0)
        self.menu_event(harness, menu, 0x9006)
        self.menu_event(harness, menu, 0x9006)
        self.assertEqual(harness.read_u16(sub + 62), 2)
        state = harness.read(self.state_addr, 4)
        self.assertEqual(state[:3], b"\x01\x00\x00", "navigation leaves commit slot untouched before OK")
        self.menu_event(harness, menu, 0x900C)
        self.assertEqual(harness.read(self.state_addr, 4), b"\x01\x02\x02\x02")
        # OK must not have replaced or detached the native subpage object.
        self.assertEqual(harness.read_u32(menu + 88), sub)
        self.assertEqual(harness.read_u16(menu + 76), 2)

    def test_native_subpage_can_commit_each_option_choice_0_to_3(self):
        for choice in range(4):
            harness, _calls = self.candidate_harness()
            menu = self.make_setup_menu(harness)
            for _ in range(7):
                self.menu_event(harness, menu, 0x9006)
            self.menu_event(harness, menu, 0x900A)
            sub = harness.read_u32(menu + 88)
            self.assertNotEqual(sub, 0)
            for _ in range(choice):
                self.menu_event(harness, menu, 0x9006)
            self.assertEqual(harness.read_u16(sub + 62), choice)
            self.menu_event(harness, menu, 0x900C)
            self.assertEqual(harness.read(self.state_addr, 4),
                             bytes([1, choice, choice, choice]))

    def test_native_subpage_back_pops_depth_clears_open_and_frees_arrays(self):
        harness, calls = self.candidate_harness()
        menu = self.make_setup_menu(harness)
        for _ in range(7):
            self.menu_event(harness, menu, 0x9006)
        self.menu_event(harness, menu, 0x900A)
        sub = harness.read_u32(menu + 88)
        self.assertNotEqual(sub, 0)
        items_ptr = harness.read_u32(sub + 68)
        flags_ptr = harness.read_u32(sub + 64)
        self.assertEqual(harness.read_u16(menu + 76), 2)
        self.assertEqual(harness.read(self.state_addr, 1), b"\x01")
        self.menu_event(harness, menu, 0x9014)  # BACK through stock menu framework
        self.assertEqual(harness.read_u16(menu + 76), 1)
        self.assertEqual(harness.read_u32(menu + 88), 0)
        self.assertEqual(harness.read(self.state_addr, 1), b"\x00")
        self.assertIn(items_ptr, calls["free"])
        self.assertIn(flags_ptr, calls["free"])
        # The root page remains selected on the appended item and can reopen.
        root = harness.read_u32(menu + 84)
        self.assertEqual(harness.read_u16(root + 62), 7)
        self.menu_event(harness, menu, 0x900A)
        self.assertEqual(harness.read_u16(menu + 76), 2)
        self.assertNotEqual(harness.read_u32(menu + 88), 0)
        self.assertEqual(harness.read(self.state_addr, 4), b"\x01\x00\x00\x00")



    def test_stage1_manifest_pins_the_setup_hook_and_capacity_gates(self):
        sh = self.manifest["setup_hook"]
        self.assertEqual(sh["callback_address"], self.symbol("_ep5_setup_enter"))
        self.assertEqual(sh["visibility_address"], self.symbol("_ep5_setup_visible"))
        self.assertEqual(sh["subpage_event_address"], self.symbol("_ep5_setup_subpage_event"))
        self.assertEqual(sh["subpage_destroy_address"], self.symbol("_ep5_setup_subpage_destroy"))
        self.assertEqual(sh["factory_symbol"], "_ep5_setup_factory")
        self.assertEqual(sh["item_id"], hex(hook.NEW_ITEM_ID))
        self.assertEqual(sh["option_item_ids"], [hex(x) for x in hook.OPTION_ITEM_IDS])
        self.assertEqual(sh["label_descriptor_count_new"], 12)
        self.assertEqual(sh["language"], hook.language_plan())
        self.assertEqual(sh["cave_base"], hex(hook.CAVE_BASE))
        self.assertEqual(sh["cave_bytes"], hook.CAVE_BYTES)
        self.assertEqual(sh["vtable_base"], hex(self.vtable_addr))
        self.assertEqual(sh["vtable_stock"], hex(hook.STOCK_SUBPAGE_VTABLE))
        self.assertNotIn("code", sh, "no self-drawn cave code blob")
        self.assertNotIn("_ep5_setup_draw", self.symbols)
        self.assertEqual(self.manifest["assertions"]["setup_cave_at_ui_end"], True)
        self.assertEqual(self.manifest["assertions"]["setup_cave_tail_bytes"], hook.CAVE_BYTES)
        self.assertLessEqual(self.manifest["memory_bytes"], self.manifest["memory_limit_bytes"])
        self.assertGreaterEqual(self.manifest["assertions"]["ui_static_region_headroom_bytes"], 0)
        self.assertTrue(all(flag is False for flag in (
            self.manifest["installable"], self.manifest["physical_camera_test"])))
    def test_enter_open_byte_is_one_for_every_initial_state(self):
        ctx_addr = 0x60030000
        for state, setup in ((1, "lut"), (2, "film"), (3, "off")):
            harness, _calls = self.candidate_harness()
            menu = self.make_setup_menu(harness)
            owner = self.symbol("_owner")
            if owner >= 0x7E000000 and not 0x7E101020 <= owner < 0x7E101020 + 15728576:
                owner -= 0x40000000  # uncached symbol alias -> cached DRAM view
            harness.write_u32(owner, 0x60031000)  # non-null ops
            harness.write_u32(owner + 8, ctx_addr)  # ctx
            harness.write(ctx_addr, bytes(0x1000))
            if setup == "film":
                harness.write(ctx_addr + 3729, b"\x01")
            elif setup == "lut":
                harness.write_u16(ctx_addr + 3734, 1)
            else:
                harness.write(ctx_addr + 3728, b"\x01")
            stop = harness.call(self.symbol("_ep5_setup_enter_impl"), regs={"d0": menu})
            self.assertEqual(stop.reason, "returned", stop)
            self.assertEqual(stop.alignment_traps, [])
            self.assertEqual(stop.bus_faults, [])
            self.assertEqual(harness.read(self.state_addr, 4),
                             bytes([1, state, state, state]))

    def test_subpage_0x900e_returns_stock_3_and_does_not_commit(self):
        harness, _calls = self.candidate_harness()
        menu = self.make_setup_menu(harness)
        for _ in range(7):
            self.menu_event(harness, menu, 0x9006)
        self.menu_event(harness, menu, 0x900A)
        sub = harness.read_u32(menu + 88)
        self.assertNotEqual(sub, 0)
        self.assertEqual(harness.read_u16(sub + 62), 0)
        harness.write_u16(sub + 62, 2)
        before = harness.read(self.state_addr, 4)
        stop = harness.call(self.symbol("_ep5_setup_subpage_event"),
                            regs={"a0": sub, "d0": 0x900E})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.alignment_traps, [])
        self.assertEqual(stop.bus_faults, [])
        self.assertEqual(stop.registers[0], 3, "0x900e keeps the stock event return code 3")
        self.assertEqual(harness.read(self.state_addr, 4), before,
                         "0x900e must not commit the cursor")

    def test_subpage_first_slot_is_forced_zero(self):
        harness, _calls = self.candidate_harness()
        menu = self.make_setup_menu(harness)
        for _ in range(7):
            self.menu_event(harness, menu, 0x9006)
        self.menu_event(harness, menu, 0x900A)
        sub = harness.read_u32(menu + 88)
        self.assertNotEqual(sub, 0)
        self.assertEqual(harness.read_u16(sub + 72), 0)
        self.assertEqual(harness.read_u16(sub + 74), 3)


    def test_visibility_wrapper_enables_new_item_and_forwards_stock_ids(self):
        harness, _calls = self.candidate_harness()
        seen = []

        def stock_visible(args):
            item = args["r"][0] & 0xFFFF
            seen.append(item)
            return {"d0": 1 if item == 0x0014 else 0}

        harness.hook(0x7E66E7F4, "stock_visible_exact", stock_visible)
        visible = self.symbol("_ep5_setup_visible")
        stop = harness.call(visible, regs={"d0": hook.NEW_ITEM_ID})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.registers[0], 1)
        self.assertEqual(seen, [])
        stop = harness.call(visible, regs={"d0": 0x0014})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.registers[0], 1)
        self.assertEqual(seen, [0x0014])
        stop = harness.call(visible, regs={"d0": 0x001F})
        self.assertEqual(stop.registers[0], 0)
        self.assertEqual(seen, [0x0014, 0x001F])

    def test_release_and_capture_clear_native_state_without_surface(self):
        key = self.symbol("_ep5_ui_owner_key")
        release = self.symbol("_ep5_ui_owner_release")
        capture = self.symbol("_ep5_ui_owner_capture")

        def open_native():
            harness, _calls = self.candidate_harness()
            menu = self.make_setup_menu(harness)
            for _ in range(7):
                self.menu_event(harness, menu, 0x9006)
            self.menu_event(harness, menu, 0x900A)
            self.assertEqual(harness.read(self.state_addr, 1), b"\x01")
            return harness

        for reason in (2, 3, 4):  # half-shutter, playback, power-off
            harness = open_native()
            stop = harness.call(release, regs={"d0": reason})
            self.assertEqual(stop.reason, "returned", stop)
            self.assertEqual(stop.alignment_traps, [])
            self.assertEqual(harness.read(self.state_addr, 1), b"\x00")
            # No self-drawn page or surface: the key hook leaves stock in charge.
            stop = harness.call(key, regs={"d0": 0x9006, "d1": 0})
            self.assertEqual(stop.reason, "returned", stop)
            self.assertEqual(stop.registers[0], 0)
        harness = open_native()
        stop = harness.call(capture, regs={})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.alignment_traps, [])
        self.assertEqual(harness.read(self.state_addr, 1), b"\x00")
        stop = harness.call(key, regs={"d0": 0x9006, "d1": 0})
        self.assertEqual(stop.registers[0], 0)

    def test_native_page_does_not_depend_on_borrowed_surface(self):
        # Production leaves owner.surface NULL (Disp_LayerCustom stays stock). The
        # native subpage must work and commit with no surface binding at all.
        harness, _calls = self.candidate_harness()
        menu = self.make_setup_menu(harness)
        for _ in range(7):
            self.menu_event(harness, menu, 0x9006)
        self.menu_event(harness, menu, 0x900A)
        self.assertNotEqual(harness.read_u32(menu + 88), 0)
        self.menu_event(harness, menu, 0x9006)
        self.menu_event(harness, menu, 0x900C)
        self.assertEqual(harness.read(self.state_addr, 4), b"\x01\x01\x01\x01")
        surface = self.symbol("_ep5_ui_owner_surface")
        stop = harness.call(surface, regs={"d0": 0})
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.alignment_traps, [])

if __name__ == "__main__":
    unittest.main()
