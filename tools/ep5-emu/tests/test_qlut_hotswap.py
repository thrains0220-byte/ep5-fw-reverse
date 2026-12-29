"""Ticket 07b function-level EP5QLUT hot-swap verification in the offline model.

Loads the delivered Stage1/UI overlay and CORE.BIN at their linked addresses,
serves a virtual C:\\EP5LUT\\Q0000001.QLT / Q0000002.QLT card through the stock
file-service ABI, drives the CORE FILEFGND idle hot-swap, then executes the
stock tone (0x7e2341c7 -> A+724) and matrix (0x7e230447 -> caller +160/+88/+6908)
consumers with real patched instructions. No camera, no physical card, no
hardware claim; installable/camera_ready/physical_camera_test stay false.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zlib

HERE = Path(__file__).resolve().parent
PACKAGE_ROOT = HERE.parent
REPO_ROOT = PACKAGE_ROOT.parents[1]
for entry in (PACKAGE_ROOT, REPO_ROOT):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

from ep5emu.function_harness import FunctionHarness, load_stock_plan  # noqa: E402
from ep5emu.loader import E_P5_PROFILE  # noqa: E402
from ep5emu.cpu import A0, A1, D0, D1  # noqa: E402
from ep5studio.qlut import pack_qlut, unpack_qlut  # noqa: E402
from tools import compile_qlut, verify_picture_matrix as matrix_reference  # noqa: E402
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
    ]
    for candidate in candidates:
        manifest = candidate / "stage1/manifest.json"
        overlay = candidate / "stage1/MAIN.overlay.bin"
        core_manifest = candidate / "core/manifest.json"
        core_bin = candidate / "core/CORE.BIN"
        if manifest.is_file() and overlay.is_file() and core_manifest.is_file() and core_bin.is_file():
            try:
                report = json.loads(manifest.read_text(encoding="utf-8"))
                core = json.loads(core_manifest.read_text(encoding="utf-8"))
                if report.get("qlut_hook") and core.get("qlut_hook"):
                    return candidate
            except (OSError, ValueError):
                continue
    return None


LOCAL_IMAGE = find_local_image()
CANDIDATE_BUILD = find_candidate_build()

# Shared synthetic memory addresses inside mapped DRAM (none are hardware claims).
BOOT_API = 0x60050000
FAKE_OPS = 0x60051000
CONTEXT = 0x60060000
SETTINGS = 0x60060800
TONE_OUTPUT = 0x60061000
TONE_TABLE = 0x60061800
TONE_GUARD = 0x600617F8
TONE_EXIT = 0x6008FF00
WORK = 0x60062000
JOB = 0x60063000
CALLER = 0x60040000
MATRIX_EXIT = 0x6009FF00
CMIO_SOURCE = 0x7E456E80
CMIO_TARGET = 0x60070000
TONE_BUILDER = 0x7E2341C7
TONE_AFTER_COPY = 0x7E23431B
MATRIX_CONSUMER = 0x7E230447
CMIO_INIT = 0x7E220AE9
TONE_STOCK_OFFSET = 0x349CA0
STOCK_OPEN = 0x7E291515
STOCK_READ = 0x7E2915EA
STOCK_WRITE = 0x7E29159B
STOCK_CLOSE = 0x7E291557
STOCK_TELL = 0x7E291639
STOCK_SEEK = 0x7E29167B


def cached(addr: int) -> int:
    if 0xA0000000 <= addr < 0xC0000000:
        return addr - 0x40000000
    return addr


def signed32(value: int) -> int:
    value &= 0xFFFFFFFF
    return value - 0x100000000 if value & 0x80000000 else value


class QlutHotswapFixture:
    """One virtual card/boot harness for the delivered overlay + CORE image."""

    def __init__(self, plan, overlay: bytes, core_bin: bytes, stage1: dict, core: dict,
                 files: dict[str, bytes]):
        self.harness = FunctionHarness(plan, E_P5_PROFILE)
        stock = plan.container.main_block.payload
        self.stock = stock
        self.harness.apply_bus_diff(stock, overlay)
        header_bytes = 64
        initialized = int(core["initialized_bytes"])
        body = core_bin[header_bytes:header_bytes + initialized]
        assert len(body) == initialized
        self.harness.write(0x7E12A000, body)
        memory = int(core["memory_bytes"])
        if memory > initialized:
            self.harness.write(0x7E12A000 + initialized,
                               b"\x00" * (memory - initialized))
        self.stage1_symbols = stage1["symbols"]
        self.core_symbols = core["symbols"]
        # Stage1 bootstrap.ops is published after a real CORE load; the function
        # level harness signs the same non-null lease so the Stage1 bridge calls
        # the CORE matrix ABI seam.
        bootstrap = cached(int(self.stage1_symbols["_bootstrap"], 16))
        self.harness.write_u32(bootstrap + 24, FAKE_OPS)
        # Boot API table: file requests route through the real Stage1 wrappers
        # and then the stock file-service ABI hooks below.
        api = bytearray(72)
        struct.pack_into("<3I", api, 0, 72, 1, 0x45108180)
        for offset, name in ((12, "_ep5_file_open"), (16, "_ep5_file_read"),
                             (24, "_ep5_file_close")):
            struct.pack_into("<I", api, offset,
                             int(self.stage1_symbols[name], 16))
        self.harness.write(BOOT_API, bytes(api))
        self.files = {path.upper(): data for path, data in files.items()}
        self.written: dict[str, bytes] = {}
        self.opened_paths: list[str] = []
        self.handles: dict[int, dict] = {}
        self.next_handle = 0x600A0000
        self._install_file_hooks()
        self._install_stop_patches()
        self._call(cored(self.core_symbols["_ep5_qlut_init"]), {"d0": BOOT_API})

    def _call(self, address: int, regs: dict | None = None, **kw):
        return self.harness.call(address, regs=regs, **kw)

    def _read_cstr(self, address: int) -> str | None:
        if not address:
            return None
        out = bytearray()
        for i in range(128):
            b = self.harness.bus.peek((address + i) & 0xFFFFFFFF, 1)
            if b is None:
                return None
            if b == 0:
                return out.decode("ascii", errors="replace")
            out.append(b)
        return None

    def _install_file_hooks(self):
        harness = self.harness

        def open_file(args):
            r = args["r"]
            path = self._read_cstr(r[A0])
            mode = self._read_cstr(r[A1])
            if not path or mode not in ("rb", "wb"):
                return {"a0": 0, "d0": 0}
            key = path.upper()
            self.opened_paths.append(path)
            if mode == "wb":
                handle = self.next_handle
                self.next_handle += 0x10
                self.handles[handle] = {"data": bytearray(), "pos": 0,
                                        "key": key, "write": True}
                return {"a0": handle, "d0": handle}
            data = self.files.get(key)
            if data is None:
                return {"a0": 0, "d0": 0}
            handle = self.next_handle
            self.next_handle += 0x10
            self.handles[handle] = {"data": data, "pos": 0, "key": key}
            return {"a0": handle, "d0": handle}

        def read_file(args):
            r = args["r"]
            dst, size, count, handle = r[A0], r[D0], r[D1], r[A1]
            entry = self.handles.get(handle)
            if entry is None or entry.get("write") or size != 1 or not count:
                return {"d0": -1, "a0": -1}
            chunk = entry["data"][entry["pos"]:entry["pos"] + count]
            if chunk:
                for i, byte in enumerate(chunk):
                    if not harness.bus.poke((dst + i) & 0xFFFFFFFF, 1, byte):
                        return {"d0": -1, "a0": -1}
                entry["pos"] += len(chunk)
            return {"d0": len(chunk), "a0": len(chunk)}

        def write_file(args):
            r = args["r"]
            buf, size, count, handle = r[A0], r[D0], r[D1], r[A1]
            entry = self.handles.get(handle)
            if entry is None or not entry.get("write") or size != 1 or count > 512:
                return {"d0": -1}
            chunk = bytearray()
            for i in range(count):
                value = harness.bus.peek((buf + i) & 0xFFFFFFFF, 1)
                if value is None:
                    return {"d0": -1}
                chunk.append(value)
            entry["data"].extend(chunk)
            entry["pos"] = len(entry["data"])
            return {"d0": count, "a0": count}

        def close_file(args):
            handle = args["r"][A0]
            entry = self.handles.get(handle)
            if entry is None:
                return {"d0": -1}
            if entry.get("write"):
                self.written[entry["key"]] = bytes(entry["data"])
            del self.handles[handle]
            return {"d0": 0}

        def tell_file(args):
            entry = self.handles.get(args["r"][A0])
            return {"d0": entry["pos"] if entry else -1}

        def seek_file(args):
            r = args["r"]
            handle, offset, origin = r[A0], signed32(r[D0]), r[D1]
            entry = self.handles.get(handle)
            if entry is None or origin not in (0, 1, 2):
                return {"d0": -1}
            base = entry["pos"] if origin == 1 else 0
            if origin == 2:
                base = len(entry["data"])
            new = base + offset
            if new < 0 or new > len(entry["data"]):
                return {"d0": -1}
            entry["pos"] = new
            return {"d0": 0}

        harness.hook(STOCK_OPEN, "stock_file_open", open_file)
        harness.hook(STOCK_READ, "stock_file_read", read_file)
        harness.hook(STOCK_WRITE, "stock_file_write", write_file)
        harness.hook(STOCK_CLOSE, "stock_file_close", close_file)
        harness.hook(STOCK_TELL, "stock_file_tell", tell_file)
        harness.hook(STOCK_SEEK, "stock_file_seek", seek_file)

    def _install_stop_patches(self):
        # Tone runs through the complete stock prefix and the real selector call
        # site, stopping right after the 512-byte copy to A+724.
        exit_pc = TONE_EXIT
        delta = signed32(exit_pc - (TONE_AFTER_COPY + 5))
        self.harness.write(TONE_AFTER_COPY,
                           b"\xdc" + struct.pack("<i", delta))

    def set_choice(self, choice: int):
        self.harness.write(0x7E127E6C, bytes([1, choice, choice, choice]))

    def qlut_tick(self, busy: int = 0):
        return self._call(cored(self.core_symbols["_ep5_qlut_file_tick"]), {"d0": busy})

    def capture(self, busy: int):
        return self._call(cored(self.core_symbols["_ep5_qlut_capture"]), {"d0": busy})

    def status(self):
        return {
            "status": self.harness.read_u32(0x7E12A024),
            "choice": self.harness.read_u32(0x7E12A028),
            "slot": self.harness.read_u32(0x7E12A02C),
            "sequence": self.harness.read_u32(0x7E12A030),
            "active": self.harness.read_u32(0x7E12A034),
            "generation": self.harness.read_u32(0x7E12A038),
            "tone_pointer": self.harness.read_u32(0x7E12A00C),
        }

    def write_tone_fixture(self, color=4, contrast=0, expose=0):
        h = self.harness
        for addr in (CONTEXT, SETTINGS, TONE_OUTPUT):
            h.write(addr, bytes(0x100))
        h.write(CONTEXT, bytes(0x300))
        h.write(TONE_GUARD, b"\xa5" * 8)
        h.write(TONE_TABLE + 512, b"\xa5" * 8)
        h.write_u32(CONTEXT + 96, SETTINGS)
        h.write(SETTINGS + 0x5B, bytes([color]))
        h.write(SETTINGS + 0x55, bytes([contrast & 0xFF]))
        h.write(SETTINGS + 0x57, bytes([expose]))
        h.write_u32(TONE_OUTPUT + 4, TONE_TABLE)

    def read_tone(self):
        return self.harness.read(TONE_TABLE, 512)

    def tone_run(self):
        self.write_tone_fixture()
        stop = self._call(TONE_BUILDER,
                          {"a0": CONTEXT, "a1": TONE_OUTPUT},
                          stack_top=0x600A0000 - 172,
                          sentinel=TONE_EXIT, max_steps=400_000)
        if stop.reason != "returned" or stop.alignment_traps or stop.bus_faults:
            raise AssertionError(f"tone run failed: {stop}")
        canaries = self.harness.read(TONE_GUARD, 4) + self.harness.read(TONE_TABLE + 512, 4)
        if canaries != b"\xa5" * 8:
            raise AssertionError(f"tone copy overwrote a guard: {canaries.hex()}")
        return self.read_tone()

    def matrix_run(self, base, mode, field_offset):
        h = self.harness
        h.write(WORK, bytes(0x200))
        h.write(JOB, bytes(0x200))
        h.write(CALLER, bytes(0x1C00))
        h.write_u32(JOB + 96, WORK)
        h.write(WORK + 87, bytes([mode & 0xFF]))
        h.write_u32(WORK + 20, 0)
        h.write(WORK + 24, struct.pack("<9h", *base))
        dest = CALLER + field_offset
        h.write(dest, b"\xa5" * 20)
        stack_top = 0x600A0000
        exit_pc = MATRIX_EXIT
        h.write_u32(stack_top + 96, exit_pc)
        stop = self._call(MATRIX_CONSUMER,
                          {"a0": JOB, "a1": dest, "d0": 0},
                          stack_top=stack_top, sentinel=exit_pc, max_steps=400_000)
        if stop.reason != "returned" or stop.alignment_traps or stop.bus_faults:
            raise AssertionError(f"matrix run failed: {stop}")
        return h.read(dest, 20)


def cored(value) -> int:
    return int(value, 16) if isinstance(value, str) else int(value)


@unittest.skipUnless(LOCAL_IMAGE is not None, "local E-P5 1.8 image not present (set EP5_IMAGE)")
@unittest.skipUnless(CANDIDATE_BUILD is not None,
                     "candidate build with processed QLUT hooks not present")
class QlutHotswapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = load_stock_plan(LOCAL_IMAGE)
        cls.stock_main = cls.plan.container.main_block.payload
        cls.overlay = (CANDIDATE_BUILD / "stage1/MAIN.overlay.bin").read_bytes()
        cls.stage1 = json.loads((CANDIDATE_BUILD / "stage1/manifest.json").read_text())
        cls.core_manifest = json.loads((CANDIDATE_BUILD / "core/manifest.json").read_text())
        cls.core_bin = (CANDIDATE_BUILD / "core/CORE.BIN").read_bytes()
        cls.stage1_symbols = cls.stage1["symbols"]
        cls.core_symbols = cls.core_manifest["symbols"]
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.preset_dir = Path(cls.temp.name) / "presets"
        cls.preset_manifest = compile_qlut.generate_presets(cls.preset_dir, sd_83=True)
        cls.q1 = (cls.preset_dir / "EP5LUT/Q0000001.QLT").read_bytes()
        cls.q2 = (cls.preset_dir / "EP5LUT/Q0000002.QLT").read_bytes()
        cls.warm = unpack_qlut(cls.q1)
        cls.silver = unpack_qlut(cls.q2)
        cls.stock_table = cls.stock_main[TONE_STOCK_OFFSET:TONE_STOCK_OFFSET + 512]
        cls.stock_matrix = struct.unpack_from("<9h", cls.stock_main, 0x355ECC)

    def fixture(self, files=None):
        if files is None:
            files = {"C:\\EP5LUT\\Q0000001.QLT": self.q1,
                     "C:\\EP5LUT\\Q0000002.QLT": self.q2}
        return QlutHotswapFixture(self.plan, self.overlay, self.core_bin,
                                  self.stage1, self.core_manifest, files)

    def expected_packed(self, matrix_q8, base, mode):
        _composed, packed = matrix_reference.expected_words(base, matrix_q8)
        return struct.pack("<9hH", *packed, 0)

    def assert_stock_outputs(self, fixture):
        self.assertEqual(fixture.tone_run(), self.stock_table)
        base = matrix_reference.BASES[0]
        for field in (160, 88, 6908):
            got = fixture.matrix_run(base, 70, field)
            self.assertEqual(got, self.expected_packed(self.stock_matrix, base, 70))
        self.assertEqual(fixture.status()["status"], 0)

    def test_choice_stock_off_and_missing_corrupt_fall_back_exactly(self):
        fixture = self.fixture()
        fixture.set_choice(0)
        stop = fixture.qlut_tick()
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(fixture.status()["status"], 0x0000)
        self.assertEqual(fixture.opened_paths, [])
        self.assert_stock_outputs(fixture)

        # Choice 3 (Off) also restores the original values with no file I/O.
        fixture.set_choice(3)
        stop = fixture.qlut_tick()
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(fixture.status()["status"], 0x0003)
        self.assertEqual(fixture.opened_paths, [])
        self.assertEqual(fixture.tone_run(), self.stock_table)
        base = matrix_reference.BASES[1]
        self.assertEqual(fixture.matrix_run(base, 102, 6908),
                         self.expected_packed(self.stock_matrix, base, 102))

        for label, files, expected in (
            ("missing", {}, 0x0010),
            ("short", {"C:\\EP5LUT\\Q0000001.QLT": self.q1[:-1]}, 0x0012),
            ("extra", {"C:\\EP5LUT\\Q0000001.QLT": self.q1 + b"\x00"}, 0x0012),
            ("magic", {"C:\\EP5LUT\\Q0000001.QLT": b"X" + self.q1[1:]}, 0x0013),
        ):
            with self.subTest(case=label):
                fixture = self.fixture(files)
                fixture.set_choice(1)
                stop = fixture.qlut_tick()
                self.assertEqual(stop.reason, "returned", stop)
                self.assertEqual(fixture.status()["status"], expected)
                self.assertEqual(fixture.status()["active"], 0)
                self.assertEqual(fixture.tone_run(), self.stock_table)
                base = matrix_reference.BASES[0]
                self.assertEqual(fixture.matrix_run(base, 70, 160),
                                 self.expected_packed(self.stock_matrix, base, 70))

        # A single corrupted payload byte still has a valid header CRC and must
        # be rejected by the payload CRC, then fail closed to stock.
        bad = bytearray(self.q1)
        bad[0x40] ^= 1
        fixture = self.fixture({"C:\\EP5LUT\\Q0000001.QLT": bytes(bad)})
        fixture.set_choice(1)
        fixture.qlut_tick()
        self.assertEqual(fixture.status()["status"], 0x0018)
        self.assertEqual(fixture.tone_run(), self.stock_table)
        self.assertEqual(fixture.matrix_run(matrix_reference.BASES[0], 70, 88),
                         self.expected_packed(self.stock_matrix, matrix_reference.BASES[0], 70))

    def test_choices_warm_silver_and_return_to_warm_drive_stock_consumers(self):
        fixture = self.fixture()
        self.addCleanup(lambda: self.assertEqual(fixture.harness.bus.alignment_traps, []))
        self.addCleanup(lambda: self.assertEqual(fixture.harness.bus.bus_faults, []))

        fixture.set_choice(1)
        stop = fixture.qlut_tick()
        self.assertEqual(stop.reason, "returned", stop)
        st = fixture.status()
        self.assertEqual(st["status"], 0x0002)
        self.assertEqual(st["choice"], 1)
        self.assertEqual(st["slot"], 1)
        self.assertEqual(st["sequence"], self.warm.sequence)
        self.assertEqual(st["active"], 1)
        self.assertNotEqual(st["tone_pointer"], 0)
        self.assertEqual(fixture.opened_paths, ["C:\\EP5LUT\\Q0000001.QLT"])
        self.assertEqual(fixture.tone_run(), self.q1[0x40:0x240])
        for base, mode, field in ((matrix_reference.BASES[0], 70, 160),
                                  (matrix_reference.BASES[1], 102, 88),
                                  (matrix_reference.BASES[0], 70, 6908)):
            got = fixture.matrix_run(base, mode, field)
            self.assertEqual(got, self.expected_packed(self.warm.matrix, base, mode))
        # Repeating the same choice is idle: no additional card open.
        fixture.qlut_tick()
        self.assertEqual(len(fixture.opened_paths), 1)

        fixture.set_choice(2)
        fixture.qlut_tick()
        st = fixture.status()
        self.assertEqual((st["status"], st["choice"], st["slot"], st["sequence"], st["active"]),
                         (0x0002, 2, 2, self.silver.sequence, 1))
        self.assertEqual(fixture.opened_paths[-1], "C:\\EP5LUT\\Q0000002.QLT")
        self.assertEqual(fixture.tone_run(), self.q2[0x40:0x240])
        self.assertEqual(fixture.matrix_run(matrix_reference.BASES[0], 70, 160),
                         self.expected_packed(self.silver.matrix, matrix_reference.BASES[0], 70))

        # Slot-scoped sequence fence: switching back to Warm (slot 1) works.
        fixture.set_choice(1)
        fixture.qlut_tick()
        st = fixture.status()
        self.assertEqual((st["status"], st["choice"], st["slot"], st["active"]),
                         (0x0002, 1, 1, 1))
        self.assertEqual(fixture.tone_run(), self.q1[0x40:0x240])
        self.assertEqual(fixture.matrix_run(matrix_reference.BASES[1], 102, 6908),
                         self.expected_packed(self.warm.matrix, matrix_reference.BASES[1], 102))

        # Off again returns exactly to the stock ROM bytes and does no file I/O.
        opens_before = len(fixture.opened_paths)
        fixture.set_choice(3)
        fixture.qlut_tick()
        st = fixture.status()
        self.assertEqual((st["status"], st["active"], st["choice"]), (0x0003, 0, 3))
        self.assertEqual(len(fixture.opened_paths), opens_before)
        self.assertEqual(fixture.tone_run(), self.stock_table)
        self.assertEqual(fixture.matrix_run(matrix_reference.BASES[0], 70, 88),
                         self.expected_packed(self.stock_matrix, matrix_reference.BASES[0], 70))

    def test_capture_busy_freezes_table_and_file_io_until_idle(self):
        fixture = self.fixture()
        fixture.set_choice(1)
        fixture.qlut_tick()
        st = fixture.status()
        self.assertEqual((st["status"], st["choice"], st["active"]), (0x0002, 1, 1))
        self.assertEqual(fixture.tone_run(), self.q1[0x40:0x240])
        opens_before = len(fixture.opened_paths)
        fixture.capture(1)
        fixture.set_choice(2)
        # Both the explicit capture fence and the file-tick busy argument block
        # all card I/O and every active table switch.
        for busy in (0, 1):
            stop = fixture.qlut_tick(busy)
            self.assertEqual(stop.reason, "returned", stop)
            self.assertEqual(fixture.status()["choice"], 1)
            self.assertEqual(fixture.status()["status"], 0x0002)
            self.assertEqual(len(fixture.opened_paths), opens_before)
            self.assertEqual(fixture.tone_run(), self.q1[0x40:0x240])
            self.assertEqual(fixture.matrix_run(matrix_reference.BASES[0], 70, 160),
                             self.expected_packed(self.warm.matrix, matrix_reference.BASES[0], 70))
        fixture.capture(0)
        fixture.qlut_tick()
        st = fixture.status()
        self.assertEqual((st["status"], st["choice"], st["slot"], st["active"]),
                         (0x0002, 2, 2, 1))
        self.assertEqual(len(fixture.opened_paths), opens_before + 1)
        self.assertEqual(fixture.tone_run(), self.q2[0x40:0x240])
        self.assertEqual(fixture.matrix_run(matrix_reference.BASES[0], 70, 160),
                         self.expected_packed(self.silver.matrix, matrix_reference.BASES[0], 70))

    def test_sequence_fence_wrap_stale_and_zero_sentinel(self):
        wrap_old = pack_qlut("OLD", self.warm.matrix, self.warm.tone,
                             slot=5, sequence=0xFFFFFFFF)
        wrap_new = pack_qlut("NEW", self.silver.matrix, self.silver.tone,
                             slot=5, sequence=1)
        fixture = self.fixture({"C:\\EP5LUT\\Q0000001.QLT": wrap_old,
                                "C:\\EP5LUT\\Q0000002.QLT": wrap_new})
        fixture.set_choice(1)
        fixture.qlut_tick()
        st = fixture.status()
        self.assertEqual((st["status"], st["slot"], st["sequence"], st["active"]),
                         (0x0002, 5, 0xFFFFFFFF, 1))
        self.assertEqual(fixture.tone_run(), self.warm.tone and
                         wrap_old[0x40:0x240])
        fixture.set_choice(2)
        fixture.qlut_tick()
        st = fixture.status()
        self.assertEqual((st["status"], st["slot"], st["sequence"], st["active"]),
                         (0x0002, 5, 1, 1))
        self.assertEqual(fixture.tone_run(), wrap_new[0x40:0x240])
        # 0xFFFFFFFF after 1 is stale under u32 serial arithmetic (1 -> 0xffffffff
        # is -2), so it is rejected and fail-closed to stock.
        fixture.set_choice(1)
        fixture.qlut_tick()
        st = fixture.status()
        self.assertEqual((st["status"], st["active"], st["tone_pointer"]),
                         (0x001C, 0, 0))
        self.assertEqual(fixture.tone_run(), self.stock_table)
        self.assertEqual(fixture.matrix_run(matrix_reference.BASES[0], 70, 6908),
                         self.expected_packed(self.stock_matrix, matrix_reference.BASES[0], 70))

        # sequence 0 is the unloaded sentinel even with valid CRCs.
        zero = bytearray(self.q1)
        struct.pack_into("<I", zero, 0x14, 0)
        struct.pack_into("<I", zero, 0x1C, zlib.crc32(bytes(zero[:0x1C])) & 0xFFFFFFFF)
        fixture = self.fixture({"C:\\EP5LUT\\Q0000001.QLT": bytes(zero),
                                "C:\\EP5LUT\\Q0000002.QLT": self.q2})
        fixture.set_choice(1)
        fixture.qlut_tick()
        st = fixture.status()
        self.assertEqual((st["status"], st["active"]), (0x001C, 0))
        self.assertEqual(fixture.tone_run(), self.stock_table)

    def test_shared_cmio_plus_300_sentinel_still_blocked_hardware_reader(self):
        fixture = self.fixture()
        fixture.set_choice(1)
        fixture.qlut_tick()
        self.assertEqual(fixture.status()["status"], 0x0002)
        target = CMIO_TARGET + 0x300
        fixture.harness.write(CMIO_TARGET, bytes(0x200))
        stop = fixture.harness.call(0x7E220AE9, regs={"a0": target}, max_steps=50_000)
        self.assertEqual(stop.reason, "returned", stop)
        expected = fixture.harness.read(cached(CMIO_SOURCE), 126) + b"\x00\x00"
        self.assertEqual(fixture.harness.read(target, 128), expected)
        sentinel = b"\xa5" * 128
        fixture.harness.write(target, sentinel)
        records_before = len(fixture.harness.bus.records)
        got = fixture.matrix_run(matrix_reference.BASES[0], 70, 160)
        self.assertEqual(got, self.expected_packed(self.warm.matrix, matrix_reference.BASES[0], 70))
        self.assertEqual(fixture.harness.read(target, 128), sentinel)
        for record in fixture.harness.bus.records[records_before:]:
            if record.kind in ("read", "write") and target <= record.address < target + 128:
                self.fail(f"matrix consumer read shared +0x300 copy at {record.address:#x}")
        # Honest hardware boundary: the shared 外层对象+12220 copy's real runtime
        # readers and absolute address remain blocked without a camera/model boot.

    def test_stage1_ep5ui_stat_q_line_reports_core_status(self):
        fixture = self.fixture()
        fake = 0x60080000
        fixture.harness.write(fake, bytes(128))
        fixture.harness.write_u32(fake + 32, 12)      # phase = EP5_CORE_RUNNING
        fixture.harness.write_u32(fake + 36, 17069)   # file_bytes
        fixture.harness.write_u32(fake + 56, 0x1234)  # crc
        fixture.harness.write_u32(fake + 60, ~0x1234 & 0xFFFFFFFF)
        stat_tick = cored(self.stage1_symbols["_ep5_ui_stat_tick"])
        fixture.set_choice(0)
        fixture.qlut_tick()
        stop = fixture.harness.call(stat_tick, regs={"d0": fake, "d1": 1}, max_steps=50_000)
        self.assertEqual(stop.reason, "returned", stop)
        self.assertEqual(stop.alignment_traps, [])
        stat = fixture.written["C:\\EP5UI.STAT"].decode("ascii")
        self.assertIn(" Q 0000 0000 0000 ffff 0000 0000\n", stat)
        fixture.set_choice(1)
        fixture.qlut_tick()
        stop = fixture.harness.call(stat_tick, regs={"d0": fake, "d1": 1}, max_steps=50_000)
        self.assertEqual(stop.reason, "returned", stop)
        stat = fixture.written["C:\\EP5UI.STAT"].decode("ascii")
        self.assertIn(" Q 0002 0001 0001 0001 0000 0002\n", stat)


if __name__ == "__main__":
    unittest.main()
