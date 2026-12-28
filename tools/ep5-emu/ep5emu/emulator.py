"""Orchestration layer: loader plan -> memory bus + CPU -> reproducible trace."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .cpu import CPUFault, MN103CPU, UnsupportedInstruction
from .devices import OSDStub, VSCStub
from .loader import E_P5_PROFILE, LoaderProfile, MemoryPlan, load_image, profile_to_dict
from .memory_bus import (
    AlignmentTrap,
    BusError,
    MemoryBus,
    UnimplementedMMIO,
)
from .trace import SCHEMA, format_text


@dataclass
class RunResult:
    trace: dict
    bus: MemoryBus
    cpu: MN103CPU
    plan: MemoryPlan

    def to_json(self) -> str:
        import json

        return json.dumps(self.trace, indent=2, sort_keys=False) + "\n"

    def to_text(self) -> str:
        return format_text(self.trace)


def build_emulator(plan: MemoryPlan, profile: LoaderProfile, *, mmio_mode: str = "strict", max_records: int = 200_000) -> tuple[MemoryBus, MN103CPU]:
    if mmio_mode not in ("strict", "permissive"):
        raise ValueError("mmio_mode must be 'strict' or 'permissive'")
    bus = MemoryBus(ram_fill=profile.ram_fill, strict_mmio=(mmio_mode == "strict"), max_records=max_records)

    # Flash view (read-only main image plus erased 0xFF tail).
    main_segment = next(s for s in plan.segments if s.name == "flash-view-main")
    bus.add_rom(
        "flash-view-main",
        profile.flash_base,
        main_segment.data,
        size=profile.flash_size,
        fill=profile.erased_flash_fill,
    )

    # Cached DRAM and its uncached alias share one sparse backing region.
    dram = bus.add_ram("dram", profile.dram_base, profile.dram_size, fill=profile.ram_fill)
    bus.add_ram_alias(
        "dram-uncached",
        0xA0000000,
        dram,
        delta=profile.dram_base - 0xA0000000,
    )
    bus.add_ram("low-ram", 0x00000000, profile.low_ram_size, fill=profile.ram_fill)
    bus.add_ram("sram", profile.sram_base, profile.sram_size, fill=profile.ram_fill)

    for segment in plan.segments:
        if segment.name == "flash-view-main":
            continue
        if segment.name == "runtime-main" or segment.name.startswith("reset-preload-"):
            dram.load_at(segment.base, segment.data)
            continue
        bus.add_ram(segment.name, segment.base, segment.size, data=segment.data)

    # Extra erased/static regions (the flash tail is already represented by ROM fill).
    for erased in plan.erased_regions:
        if erased.name == "flash-erased-static-tail":
            continue
        bus.add_ram(erased.name, erased.base, erased.size, fill=erased.fill)

    cpu = MN103CPU(bus, reset_pc=plan.reset.pc, reset_sp=plan.reset.sp)
    bus._set_context(0, cpu.r[9])
    return bus, cpu


def run_plan(
    plan: MemoryPlan,
    profile: LoaderProfile = E_P5_PROFILE,
    *,
    max_steps: int = 2000,
    mmio_mode: str = "strict",
    max_records: int = 200_000,
) -> RunResult:
    if max_steps <= 0:
        raise ValueError("max_steps must be positive")
    bus, cpu = build_emulator(plan, profile, mmio_mode=mmio_mode, max_records=max_records)
    steps: list[dict] = []
    stop_reason = "step_limit"
    stop_step = 0
    stop_detail = ""
    stop_pc = cpu.r[9]
    attempted = 0

    for index in range(1, max_steps + 1):
        pc = cpu.r[9]
        sp = cpu.r[8]
        bus._set_context(index, pc)
        attempted = index
        stop_step = index
        try:
            mnemonic = cpu.step()
        except UnimplementedMMIO as exc:
            steps.append(
                {
                    "index": index,
                    "pc": f"0x{pc:08x}",
                    "sp": f"0x{sp:08x}",
                    "bytes": cpu.last_bytes.hex(),
                    "mnemonic": "mmio_access",
                    "error": "mmio_unimplemented",
                }
            )
            stop_reason = "mmio_unimplemented"
            stop_pc = pc
            stop_detail = str(exc)
            break
        except AlignmentTrap as exc:
            steps.append(
                {
                    "index": index,
                    "pc": f"0x{pc:08x}",
                    "sp": f"0x{sp:08x}",
                    "bytes": cpu.last_bytes.hex(),
                    "mnemonic": "fault",
                    "error": "alignment_trap",
                }
            )
            stop_reason = "alignment_trap"
            stop_pc = pc
            stop_detail = str(exc)
            break
        except BusError as exc:
            steps.append(
                {
                    "index": index,
                    "pc": f"0x{pc:08x}",
                    "sp": f"0x{sp:08x}",
                    "bytes": cpu.last_bytes.hex(),
                    "mnemonic": "fault",
                    "error": exc.kind,
                }
            )
            stop_reason = "bus_fault"
            stop_pc = pc
            stop_detail = str(exc)
            break
        except UnsupportedInstruction as exc:
            steps.append(
                {
                    "index": index,
                    "pc": f"0x{pc:08x}",
                    "sp": f"0x{sp:08x}",
                    "bytes": cpu.last_bytes.hex(),
                    "mnemonic": "unsupported",
                    "error": "unsupported_instruction",
                }
            )
            stop_reason = "unsupported_instruction"
            stop_pc = pc
            stop_detail = str(exc)
            break
        except CPUFault as exc:
            steps.append(
                {
                    "index": index,
                    "pc": f"0x{pc:08x}",
                    "sp": f"0x{sp:08x}",
                    "bytes": cpu.last_bytes.hex(),
                    "mnemonic": "fault",
                    "error": "cpu_fault",
                }
            )
            stop_reason = "cpu_fault"
            stop_pc = pc
            stop_detail = f"fault code {exc.code} at 0x{pc:08x}"
            break
        steps.append(
            {
                "index": index,
                "pc": f"0x{pc:08x}",
                "sp": f"0x{sp:08x}",
                "bytes": cpu.last_bytes.hex(),
                "mnemonic": mnemonic,
            }
        )
        if index == max_steps:
            stop_reason = "step_limit"
            stop_step = index
            stop_pc = cpu.r[9]
            stop_detail = f"reached max_steps={max_steps}"
            break
    executed = cpu.insns
    sp = cpu.r[8]
    stack_words = []
    for i in range(12):
        value = bus.peek((sp + 4 * i) & 0xFFFFFFFF, 4)
        if value is None:
            break
        stack_words.append(f"0x{value:08x}")
    registers = {
        "d0": f"0x{cpu.r[0]:08x}",
        "d1": f"0x{cpu.r[1]:08x}",
        "d2": f"0x{cpu.r[2]:08x}",
        "d3": f"0x{cpu.r[3]:08x}",
        "a0": f"0x{cpu.r[4]:08x}",
        "a1": f"0x{cpu.r[5]:08x}",
        "a2": f"0x{cpu.r[6]:08x}",
        "a3": f"0x{cpu.r[7]:08x}",
        "sp": f"0x{cpu.r[8]:08x}",
        "pc": f"0x{cpu.r[9]:08x}",
        "psw": f"0x{cpu.r[10] & 0xffff:04x}",
        "mdr": f"0x{cpu.r[11]:08x}",
        "lir": f"0x{cpu.r[12]:08x}",
        "lar": f"0x{cpu.r[13]:08x}",
        "fault": f"0x{cpu.r[14]:08x}",
    }
    trace = {
        "schema": SCHEMA,
        "tool": {"name": "ep5-emu", "version": __version__},
        "profile": profile_to_dict(profile),
        "image": {
            "source_size": plan.container.source_size,
            "source_sha256": plan.container_sha256,
            "main_length": plan.main_length,
            "main_sha256": plan.main_sha256,
            "blocks": plan.container.summary(include_payload_hashes=True)["blocks"],
        },
        "memory_map": {
            "segments": [s.summary() for s in plan.segments],
            "erased_regions": [e.summary() for e in plan.erased_regions],
        },
        "reset": plan.reset.summary(),
        "run": {
            "max_steps": max_steps,
            "mmio_mode": mmio_mode,
            "attempted_steps": attempted,
            "executed_steps": executed,
            "stop": {
                "reason": stop_reason,
                "step": stop_step,
                "pc": f"0x{stop_pc:08x}",
                "detail": stop_detail,
            },
            "registers": registers,
            "stack": {"sp": f"0x{sp:08x}", "words": stack_words},
        },
        "steps": steps,
        "mmio_accesses": list(bus.mmio_accesses),
        "mmio_hotspots": bus.mmio_hotspots(limit=None),
        "unimplemented_mmio": bus.unimplemented_registers(),
        "alignment_traps": list(bus.alignment_traps),
        "bus_faults": list(bus.bus_faults),
        "memory_bus_stats": bus.stats(),
        "osd_vsc_stubs": bus.stub_snapshots(),
        "notes": [
            "Synthetic/offline model only; no physical camera I/O was performed.",
            "E-P5/E108 board register layouts are not the E118 placeholder layout; OSD/VSC stubs implement no registers in V0.",
            "Strict mode stops at the first unimplemented MMIO; permissive mode logs it and returns 0/ignores writes.",
            "Firmware payloads and trace JSON are local inputs/outputs and must never be committed.",
        ],
    }
    return RunResult(trace=trace, bus=bus, cpu=cpu, plan=plan)


def run_file(
    image_path: str | Path,
    *,
    profile: LoaderProfile = E_P5_PROFILE,
    verify_hashes: bool = True,
    max_steps: int = 2000,
    mmio_mode: str = "strict",
    max_records: int = 200_000,
) -> RunResult:
    plan = load_image(image_path, profile, verify_hashes=verify_hashes)
    return run_plan(plan, profile, max_steps=max_steps, mmio_mode=mmio_mode, max_records=max_records)
