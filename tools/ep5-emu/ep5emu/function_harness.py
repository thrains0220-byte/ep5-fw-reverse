"""Bounded function-level MN103 harness for the E-P5 1.8 offline emulator.

The full cold-boot emulator stops at the kernel/boot-sync waits (Ticket 05 was
explicitly bounded by owner decision e576).  Ticket 06 therefore verifies the
Setup menu hook the same way the repository's native probes do: build the stock
memory plan, patch the candidate bytes into RAM, set up a stack and call the
real stock/Stage1 functions with small, explicit HLE stubs for the few external
services they call (allocator, memcpy, visibility predicate, IRQ lock).

It is not a substitute for a camera or for a full boot.  Every stop reason,
alignment trap and bus fault is recorded in the returned trace.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .cpu import A0, A1, A2, A3, D0, D1, D2, D3, MDR, PC, SP, MN103CPU
from .emulator import build_emulator
from .loader import E_P5_PROFILE, LoaderProfile, MemoryPlan, load_image
from .memory_bus import AlignmentTrap, BusError, MemoryBus, UnimplementedMMIO
from .cpu import CPUFault, UnsupportedInstruction

REGISTERS = {
    "d0": D0, "d1": D1, "d2": D2, "d3": D3,
    "a0": A0, "a1": A1, "a2": A2, "a3": A3,
    "sp": SP, "pc": PC, "mdr": MDR,
}


@dataclass
class FunctionStop:
    reason: str
    detail: str
    steps: int
    pc: int
    registers: list[int]
    alignment_traps: list
    bus_faults: list
    hle_calls: list[dict] = field(default_factory=list)


class FunctionHarness:
    """Run single MN103 functions on a patched copy of the stock memory plan."""

    def __init__(self, plan: MemoryPlan, profile: LoaderProfile = E_P5_PROFILE,
                 *, mmio_mode: str = "permissive"):
        self.plan = plan
        self.profile = profile
        self.bus, self.cpu = build_emulator(plan, profile, mmio_mode=mmio_mode)
        self.hooks: dict[int, tuple[str, Callable[[dict], dict]]] = {}
        self.stack_top = 0x600F0000
        self.sentinel = 0x600FFF00
        self.hle_log: list[dict] = []

    # ---- memory helpers -------------------------------------------------
    def write(self, address: int, data: bytes) -> None:
        self.bus.write_bytes(address, data)

    def read(self, address: int, length: int) -> bytes:
        return self.bus.read_bytes(address, length)

    def write_u16(self, address: int, value: int) -> None:
        self.write(address, int(value & 0xFFFF).to_bytes(2, "little"))

    def write_u32(self, address: int, value: int) -> None:
        self.write(address, int(value & 0xFFFFFFFF).to_bytes(4, "little"))

    def read_u16(self, address: int) -> int:
        return int.from_bytes(self.read(address, 2), "little")

    def read_u32(self, address: int) -> int:
        return int.from_bytes(self.read(address, 4), "little")

    def apply_main_overlay(self, stock_main: bytes, cave: bytes = b"", edits=()):
        """Patch declared MAIN edits/cave into the runtime DRAM view."""
        base = self.profile.image_base
        for address, old, new in edits:
            offset = address - base
            if stock_main[offset:offset + len(old)] != old:
                raise ValueError(f"edit at {address:#x} does not match stock")
        # runtime-main is the DRAM copy at image_base; flash view stays stock.
        for address, _old, new in edits:
            self.write(address, new)
        # setup cave is in the UI tail, already mapped as DRAM.
        if cave:
            # caller passes the cave bytes and its base via explicit write; this
            # helper is only for edits, tests write cave separately.
            raise ValueError("write the cave with write(cave_base, cave)")

    def apply_bus_diff(self, stock_main: bytes, candidate_main: bytes) -> int:
        """Copy byte ranges differing from stock into the DRAM runtime view."""
        if len(stock_main) != len(candidate_main):
            raise ValueError("candidate MAIN length differs")
        changed = 0
        at = 0
        while at < len(stock_main):
            if stock_main[at] == candidate_main[at]:
                at += 1
                continue
            start = at
            while at < len(stock_main) and stock_main[at] != candidate_main[at]:
                at += 1
            self.write(self.profile.image_base + start, candidate_main[start:at])
            changed += at - start
        return changed

    # ---- HLE hooks ------------------------------------------------------
    def hook(self, address: int, name: str, fn: Callable[[dict], dict]) -> None:
        self.hooks[address] = (name, fn)

    def _apply_result(self, snapshot: dict, result: dict) -> None:
        for key, value in (result or {}).items():
            if key in REGISTERS:
                self.cpu.r[REGISTERS[key]] = value & 0xFFFFFFFF
            else:
                raise KeyError(f"unknown HLE register result: {key}")

    def call(self, address: int, *, regs: dict | None = None, max_steps: int = 300_000,
             stack_top: int | None = None, sentinel: int | None = None) -> FunctionStop:
        """Call a function until it returns to the sentinel or stops with a fault."""
        cpu = self.cpu
        r = cpu.r
        for i in range(len(r)):
            r[i] = 0
        top = self.stack_top if stack_top is None else stack_top
        end = self.sentinel if sentinel is None else sentinel
        self.write_u32(top, end)
        r[SP] = top
        r[MDR] = end
        r[PC] = address & 0xFFFFFFFF
        for key, value in (regs or {}).items():
            if key not in REGISTERS:
                raise KeyError(f"unknown register argument: {key}")
            r[REGISTERS[key]] = value & 0xFFFFFFFF
        self.hle_log = []
        steps = 0
        previous = None
        stop_reason, stop_detail, stop_pc = "step_limit", f"reached max_steps={max_steps}", address
        while steps < max_steps:
            pc = r[PC] & 0xFFFFFFFF
            if pc == end:
                stop_reason, stop_detail, stop_pc = "returned", "sentinel reached", pc
                break
            if previous is not None and pc in self.hooks:
                name, fn = self.hooks[pc]
                # The previous step was the call/calls instruction that landed
                # on the HLE target.  The return PC is in MDR; restore the
                # caller's register snapshot, apply the chosen result register
                # and continue as if the function had returned normally.
                return_pc = r[MDR] & 0xFFFFFFFF
                args = {"r": previous["r"][:], "sp": previous["r"][SP],
                        "reads": self.read_u16, "read32": self.read_u32}
                result = fn(args) or {}
                r[:] = previous["r"][:]
                r[PC] = return_pc
                self._apply_result(previous, result)
                self.hle_log.append({"name": name, "address": hex(pc),
                                     "return": hex(return_pc), "step": steps})
                previous = None
                steps += 1
                continue
            self.bus._set_context(steps + 1, pc)
            snapshot = r[:]
            try:
                cpu.step()
            except UnimplementedMMIO as exc:
                stop_reason, stop_detail, stop_pc = "mmio_unimplemented", str(exc), pc
                break
            except AlignmentTrap as exc:
                stop_reason, stop_detail, stop_pc = "alignment_trap", str(exc), pc
                break
            except BusError as exc:
                stop_reason, stop_detail, stop_pc = "bus_fault", str(exc), pc
                break
            except UnsupportedInstruction as exc:
                stop_reason, stop_detail, stop_pc = "unsupported_instruction", str(exc), pc
                break
            except CPUFault as exc:
                stop_reason, stop_detail, stop_pc = "cpu_fault", f"fault code {exc.code}", pc
                break
            previous = {"r": snapshot}
            steps += 1
        return FunctionStop(stop_reason, stop_detail, steps, r[PC] & 0xFFFFFFFF,
                            r[:], list(self.bus.alignment_traps),
                            list(self.bus.bus_faults), list(self.hle_log))


def load_stock_plan(image_path: str | Path) -> MemoryPlan:
    return load_image(Path(image_path), E_P5_PROFILE, verify_hashes=True)
