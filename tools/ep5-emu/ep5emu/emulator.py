"""Orchestration layer: loader plan -> memory bus + CPU -> reproducible trace."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .cpu import CPUFault, MN103CPU, UnsupportedInstruction
from .devices import IntcBank, IscDevice, OSDStub, VSCStub, Regs98e, Regs988, Regs989, Regs9aa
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

    # Flash view (read-only).  For E-P5 the full flash window is 0x40000000.. and
    # all OE block payloads live at load_address+0x20; gaps are erased 0xFF.
    if profile.flash_window_base is not None and profile.flash_window_size is not None:
        for segment in plan.segments:
            if segment.name.startswith("flash-"):
                bus.add_rom(
                    segment.name,
                    segment.base,
                    segment.data,
                    size=segment.size,
                    fill=profile.erased_flash_fill,
                )
        # Background erased window is added last so specific block overlays win.
        bus.add_rom(
            "flash-window-erased",
            profile.flash_window_base,
            b"",
            size=profile.flash_window_size,
            fill=profile.erased_flash_fill,
        )
    else:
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
    if profile.onchip_base is not None and profile.onchip_size > 0:
        bus.add_ram(
            "onchip-ram",
            profile.onchip_base,
            profile.onchip_size,
            fill=profile.ram_fill,
        )
    for index, (base, size) in enumerate(profile.aux_read_windows):
        bus.add_rom(f"aux-read-window-{index}", base, b"", size=size, fill=0x00)

    for segment in plan.segments:
        if segment.name.startswith("flash-"):
            continue
        if segment.name == "runtime-main" or segment.name.startswith("reset-preload-"):
            dram.load_at(segment.base, segment.data)
            continue
        bus.add_ram(segment.name, segment.base, segment.size, data=segment.data)

    # Extra erased/static regions (flash gaps/tail are represented by ROM fills).
    for erased in plan.erased_regions:
        if erased.name.startswith("flash-erased-"):
            continue
        bus.add_ram(erased.name, erased.base, erased.size, fill=erased.fill)

    # E-P5-specific simple register blocks verified by static disassembly.
    for device in (
        IscDevice(),
        Regs98e(),
        Regs988(),
        Regs989(),
        Regs9aa(),
        IntcBank("intc-992", 0x99200000),
        IntcBank("intc-993", 0x99300000),
    ):
        bus.register_stub(device)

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
    boot_sync_hle: bool = False,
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
    boot_sync_events: list[dict] = []
    milestone_specs = (
        ("reset-head-runtime-entry", 0x7E101115),
        ("flash-copy-reader", 0x7E10187B),
        ("cache-refresh", 0x7E14B661),
        ("kernel-start-0x7e11008c", 0x7E11008C),
        ("kernel-boot-init-0x7e112d70", 0x7E112D70),
        ("bootsync-gxicr-wait-0x7e113ad0", 0x7E113AD0),
        ("bootsync-ready-wait-0x7e1138be", 0x7E1138BE),
        ("kernel-init-chain-0x7e112e20", 0x7E112E20),
        ("kernel-message-flush-0x7e113111", 0x7E113111),
        ("kernel-idle-queue-0x7e111d84", 0x7E111D84),
        ("display-task-init-0x7e387f1a", 0x7E387F1A),
        ("gui-task-0x7eab78e8", 0x7EAB78E8),
        ("gui-take-0x7eab7b0a", 0x7EAB7B0A),
    )
    milestones: dict[str, dict] = {}

    for index in range(1, max_steps + 1):
        pc = cpu.r[9]
        sp = cpu.r[8]
        bus._set_context(index, pc)
        attempted = index
        stop_step = index
        for name, addr in milestone_specs:
            if pc == addr and name not in milestones:
                milestones[name] = {"step": index, "pc": f"0x{pc:08x}", "sp": f"0x{sp:08x}"}
        # Explicit single-core boot-sync stand-in for the unmodelled second CPU.
        # It only completes the two documented cross-core boot handshakes when
        # the firmware actually polls them, and records each event in the trace.
        if boot_sync_hle and profile.name == "e-p5-1.8":
            if pc == 0x7E113AD0:
                cur = bus.peek(0x8958, 2)
                if cur is not None and not (cur & 0x10):
                    bus.poke(0x8958, 2, cur | 0x10)
                    boot_sync_events.append({
                        "step": index, "pc": f"0x{pc:08x}",
                        "action": "cpu1_boot_kick_gxicr_bit4",
                        "address": "0x00008958", "before": f"0x{cur:04x}",
                        "after": f"0x{cur | 0x10:04x}",
                    })
            elif pc == 0x7E1138BE:
                cur = bus.peek(0x8FF00000, 2)
                if cur is not None and cur != 3:
                    bus.poke(0x8FF00000, 2, 3)
                    boot_sync_events.append({
                        "step": index, "pc": f"0x{pc:08x}",
                        "action": "cpu1_boot_ready_sram_bit1",
                        "address": "0x8ff00000", "before": f"0x{cur:04x}",
                        "after": "0x0003",
                    })
        try:
            mnemonic = cpu.step()
        except UnimplementedMMIO as exc:
            steps.append(
                {
                    "index": index,
                    "pc": f"0x{pc:08x}",
                    "sp": f"0x{sp:08x}",
                    "bytes": cpu.last_bytes.hex(),
                    "mnemonic": cpu.last_mnemonic or "unknown",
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
                    "mnemonic": cpu.last_mnemonic or "unknown",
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
                    "mnemonic": cpu.last_mnemonic or "unknown",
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
                    "mnemonic": cpu.last_mnemonic or "unknown",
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
        "osd_vsc_stubs": bus.osd_vsc_snapshots(),
        "mmio_devices": bus.device_snapshots(),
        "milestones": milestones,
        "boot_sync_hle": {
            "enabled": bool(boot_sync_hle),
            "events": boot_sync_events,
            "note": "Explicit single-core stand-in for the missing second CPU boot barrier; disable with --no-boot-sync-hle for pure single-core behavior.",
        },
        "notes": [
            "Synthetic/offline model only; no physical camera I/O was performed.",
            "E-P5/E108 board register layouts are not the E118 placeholder layout; OSD/VSC stubs implement no registers in V0.",
            "Strict mode stops at the first unimplemented MMIO; permissive mode logs it and returns 0/ignores writes.",
            "The timer 989 model advances one count per emulated instruction; INTC banks store registers only and do not deliver interrupts yet.",
            "boot_sync_hle, when enabled, is an explicit single-core stand-in for the missing second CPU boot barrier and is recorded in boot_sync_hle.events.",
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
    boot_sync_hle: bool = False,
) -> RunResult:
    plan = load_image(image_path, profile, verify_hashes=verify_hashes)
    return run_plan(
        plan, profile, max_steps=max_steps, mmio_mode=mmio_mode,
        max_records=max_records, boot_sync_hle=boot_sync_hle,
    )
