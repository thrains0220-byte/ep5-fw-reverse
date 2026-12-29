"""Address-space model for the E-P5 offline POC.

Responsibilities:
  * sparse cached/uncached DRAM, low RAM and SRAM;
  * read-only flash view plus erased/static fill regions;
  * access logging (RAM/ROM/MMIO) with width/address/value/PC;
  * 16/32-bit alignment traps (32-bit unaligned access is fault code 3);
  * MMIO access classification, unimplemented-register aggregation and
    hotspot statistics;
  * strict vs permissive policy for unimplemented MMIO registers.

Nothing here talks to hardware.  All stale/erased fill values are explicit model
choices and are recorded in the trace.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable

from .devices import StubDevice, VSCStub, OSDStub, IscDevice, Regs98e, Regs988, Regs989, Regs9aa, label_address

PAGE_SIZE = 0x10000
MMIO_BASE = 0x80000000
MMIO_END = 0xA0000000
UNCACHED_BASE = 0xA0000000

Z = 1
N = 2
C = 4
V = 8


class BusError(Exception):
    code = 2

    def __init__(self, address: int, width: int, message: str):
        super().__init__(message)
        self.address = address & 0xFFFFFFFF
        self.width = width
        self.message = message


class AlignmentTrap(BusError):
    code = 3

    def __init__(self, address: int, width: int):
        super().__init__(address, width, f"unaligned {width}-byte access at 0x{address:08x}")
        self.kind = "alignment_trap"


class UnmappedAccess(BusError):
    code = 2

    def __init__(self, address: int, width: int, *, fetch: bool = False):
        what = "code fetch" if fetch else "access"
        super().__init__(address, width, f"unmapped {what} at 0x{address:08x} (width {width})")
        self.kind = "fetch_unmapped" if fetch else "unmapped"


class RomWriteFault(BusError):
    code = 2

    def __init__(self, address: int, width: int, value: int):
        super().__init__(address, width, f"write to read-only flash view at 0x{address:08x}")
        self.kind = "rom_write"
        self.value = value


class UnimplementedMMIO(Exception):
    """Strict-policy stop: MMIO access has no V0 implementation."""

    kind = "mmio_unimplemented"

    def __init__(self, *, direction: str, address: int, width: int, value: int, device: str, pc: int):
        self.direction = direction
        self.address = address
        self.width = width
        self.value = value
        self.device = device
        self.pc = pc
        self.record = {
            "direction": direction,
            "address": address,
            "width": width,
            "value": value,
            "device": device,
            "pc": pc,
        }
        super().__init__(
            f"unimplemented MMIO {direction} at 0x{address:08x} "
            f"(width {width}, {device}, pc 0x{pc:08x})"
        )


@dataclass
class AccessRecord:
    seq: int
    step: int
    pc: int
    kind: str
    width: int
    address: int
    value: int
    region: str
    status: str = "ok"
    device: str | None = None

    def summary(self) -> dict:
        return {
            "seq": self.seq,
            "step": self.step,
            "pc": f"0x{self.pc:08x}",
            "kind": self.kind,
            "width": self.width,
            "address": f"0x{self.address:08x}",
            "value": f"0x{self.value:08x}",
            "region": self.region,
            "status": self.status,
            "device": self.device,
        }


class RamRegion:
    kind = "ram"

    def __init__(self, name: str, base: int, size: int, fill: int = 0):
        self.name = name
        self.base = base
        self.size = size
        self.fill = fill & 0xFF
        self.pages: dict[int, bytearray] = {}

    def _page(self, page_index: int, create: bool) -> bytearray | None:
        page = self.pages.get(page_index)
        if page is None and create:
            page = bytearray([self.fill]) * PAGE_SIZE
            self.pages[page_index] = page
        return page

    def read_byte(self, address: int) -> int:
        offset = address - self.base
        page = self._page(offset // PAGE_SIZE, False)
        if page is None:
            return self.fill
        return page[offset % PAGE_SIZE]

    def write_byte(self, address: int, value: int) -> None:
        offset = address - self.base
        page = self._page(offset // PAGE_SIZE, True)
        assert page is not None
        page[offset % PAGE_SIZE] = value & 0xFF

    def read(self, address: int, width: int) -> int:
        value = 0
        for i in range(width):
            value |= self.read_byte(address + i) << (8 * i)
        return value

    def write(self, address: int, width: int, value: int) -> None:
        for i in range(width):
            self.write_byte(address + i, value >> (8 * i))

    def load_at(self, address: int, data: bytes) -> None:
        offset = address - self.base
        if offset < 0 or offset + len(data) > self.size:
            raise ValueError("loaded segment lies outside RAM region")
        pos = 0
        while pos < len(data):
            absolute_offset = offset + pos
            page_index = absolute_offset // PAGE_SIZE
            start = absolute_offset % PAGE_SIZE
            take = min(len(data) - pos, PAGE_SIZE - start)
            page = self._page(page_index, True)
            assert page is not None
            page[start : start + take] = data[pos : pos + take]
            pos += take

    def load(self, data: bytes) -> None:
        self.load_at(self.base, data)

    def dump(self, address: int, length: int) -> bytes:
        return bytes(self.read_byte(address + i) for i in range(length))


class RamAlias:
    """Alias of another RAM region (cached/uncached DRAM views share storage)."""

    kind = "ram"

    def __init__(self, name: str, base: int, size: int, target: RamRegion, delta: int):
        self.name = name
        self.base = base
        self.size = size
        self.target = target
        self.delta = delta

    def read(self, address: int, width: int) -> int:
        return self.target.read(address + self.delta, width)

    def write(self, address: int, width: int, value: int) -> None:
        self.target.write(address + self.delta, width, value)

    def read_byte(self, address: int) -> int:
        return self.target.read_byte(address + self.delta)


class RomRegion:
    kind = "rom"

    def __init__(self, name: str, base: int, data: bytes, size: int | None = None, fill: int = 0xFF):
        self.name = name
        self.base = base
        self.data = data
        self.size = max(len(data), size or 0)
        self.fill = fill & 0xFF

    def read_byte(self, address: int) -> int:
        offset = address - self.base
        if 0 <= offset < len(self.data):
            return self.data[offset]
        return self.fill

    def read(self, address: int, width: int) -> int:
        value = 0
        for i in range(width):
            value |= self.read_byte(address + i) << (8 * i)
        return value


class MemoryBus:
    """Sparse memory and MMIO bus with access tracing."""

    def __init__(
        self,
        *,
        ram_fill: int = 0x00,
        strict_mmio: bool = True,
        max_records: int = 200_000,
    ):
        self.ram_fill = ram_fill
        self.strict_mmio = strict_mmio
        self.max_records = max_records
        self.ram_regions: list[RamRegion] = []
        self.rom_regions: list[RomRegion] = []
        self.stubs: list[StubDevice] = []
        self.current_pc = 0
        self.current_step = 0
        self.records: list[AccessRecord] = []
        self.record_count = 0
        self.dropped_records = 0
        self.alignment_traps: list[dict] = []
        self.bus_faults: list[dict] = []
        self.mmio_counts: Counter = Counter()
        self.unimplemented: dict[tuple, dict] = {}
        self.mmio_accesses: list[dict] = []
        self.mmio_total = 0
        self.max_mmio_accesses = 20_000
        self.mmio_dropped = 0
        self.stub_stats: list[StubDevice] = []
        self.register_stub(VSCStub())
        self.register_stub(OSDStub())

    # ---- region setup -------------------------------------------------
    def add_ram(self, name: str, base: int, size: int, *, fill: int | None = None, data: bytes | None = None) -> RamRegion:
        region = RamRegion(name, base, size, self.ram_fill if fill is None else fill)
        self.ram_regions.append(region)
        if data:
            if len(data) > size:
                raise ValueError(f"segment {name} exceeds RAM region size")
            region.load(data)
        return region

    def add_ram_alias(self, name: str, base: int, target: RamRegion, *, delta: int = 0) -> RamAlias:
        alias = RamAlias(name, base, target.size, target, delta)
        self.ram_regions.append(alias)
        return alias

    def poke(self, address: int, width: int, value: int) -> bool:
        """Write RAM without logging (used by explicit model HLE hooks, not CPU)."""
        address &= 0xFFFFFFFF
        for region in self.ram_regions:
            if region.base <= address and address + width <= region.base + region.size:
                region.write(address, width, value)
                return True
        return False

    def peek(self, address: int, width: int) -> int | None:
        """Side-effect-free read for post-run stack/register reporting."""
        address &= 0xFFFFFFFF
        for region in self.ram_regions:
            if region.base <= address and address + width <= region.base + region.size:
                return region.read(address, width)
        for region in self.rom_regions:
            if region.base <= address and address + width <= region.base + region.size:
                return region.read(address, width)
        return None

    def write_bytes(self, address: int, data: bytes) -> None:
        """Load raw bytes into RAM without logging (HLE/fixture patching)."""
        address &= 0xFFFFFFFF
        if not data:
            return
        region = self._find_ram(address, len(data))
        if region is None or isinstance(region, tuple):
            raise BusError("unmapped write", address, 1, 0)
        load = getattr(region, "load_at", None)
        if load is None:
            raise BusError("non-contiguous write", address, 1, 0)
        load(address, bytes(data))

    def read_bytes(self, address: int, length: int) -> bytes:
        """Side-effect-free RAM read for fixtures and function-level tests."""
        address &= 0xFFFFFFFF
        if length <= 0:
            return b""
        region = self._find_ram(address, length)
        if region is None or isinstance(region, tuple):
            raise BusError("unmapped read", address, 1, 0)
        return bytes(region.read_byte(address + i) for i in range(length))

    def add_rom(
        self,
        name: str,
        base: int,
        data: bytes,
        *,
        size: int | None = None,
        fill: int = 0xFF,
    ) -> RomRegion:
        region = RomRegion(name, base, data, size=size, fill=fill)
        self.rom_regions.append(region)
        return region

    def register_stub(self, stub: StubDevice) -> None:
        self.stubs.append(stub)
        self.stub_stats.append(stub)

    # ---- region lookup ------------------------------------------------
    def _find_ram(self, address: int, width: int = 1):
        for region in self.ram_regions:
            if region.base <= address < region.base + region.size:
                if address + width > region.base + region.size:
                    return ("cross", region)
                return region
        return None

    def _find_rom(self, address: int, width: int = 1):
        for region in self.rom_regions:
            if region.base <= address < region.base + region.size:
                if address + width > region.base + region.size:
                    return ("cross", region)
                return region
        return None

    def _stub_for(self, address: int) -> StubDevice | None:
        for stub in self.stubs:
            if stub.contains(address):
                return stub
        return None

    @staticmethod
    def _in_mmio(address: int) -> bool:
        return MMIO_BASE <= address < MMIO_END

    # ---- logging helpers ----------------------------------------------
    def _set_context(self, step: int, pc: int) -> None:
        delta = step - self.current_step
        self.current_step = step
        self.current_pc = pc
        if delta > 0:
            for stub in self.stubs:
                stub.advance(delta)

    def _add_record(self, record: AccessRecord) -> None:
        self.record_count += 1
        if len(self.records) < self.max_records:
            self.records.append(record)
        else:
            self.dropped_records += 1

    def _note_mmio(self, record: AccessRecord) -> None:
        self.mmio_total += 1
        key = (record.device or "mmio", record.address, record.width, record.kind)
        self.mmio_counts[key + (record.status,)] += 1
        if len(self.mmio_accesses) < self.max_mmio_accesses:
            self.mmio_accesses.append(record.summary())
        else:
            self.mmio_dropped += 1
        if record.status == "unimplemented_mmio":
            agg_key = key
            entry = self.unimplemented.get(agg_key)
            if entry is None:
                entry = {
                    "device": record.device,
                    "address": record.address,
                    "width": record.width,
                    "direction": record.kind,
                    "count": 0,
                    "first_pc": record.pc,
                    "first_step": record.step,
                    "first_value": record.value,
                    "last_pc": record.pc,
                    "last_step": record.step,
                }
                self.unimplemented[agg_key] = entry
            entry["count"] += 1
            entry["last_pc"] = record.pc
            entry["last_step"] = record.step

    def _record_alignment(self, kind: str, width: int, address: int, pc: int) -> None:
        self.alignment_traps.append(
            {
                "step": self.current_step,
                "pc": pc,
                "kind": kind,
                "width": width,
                "address": address,
            }
        )
        rec = AccessRecord(
            seq=self.record_count,
            step=self.current_step,
            pc=pc,
            kind=kind,
            width=width,
            address=address,
            value=0,
            region="alignment",
            status="alignment_trap",
        )
        self._add_record(rec)

    def _record_fault(self, kind: str, width: int, address: int, value: int, message: str, region: str = "unmapped") -> None:
        self.bus_faults.append(
            {
                "step": self.current_step,
                "pc": self.current_pc,
                "kind": kind,
                "width": width,
                "address": address,
                "value": value,
                "message": message,
            }
        )
        self._add_record(
            AccessRecord(
                seq=self.record_count,
                step=self.current_step,
                pc=self.current_pc,
                kind="fetch" if kind == "fetch_unmapped" else ("write" if kind == "rom_write" else "read"),
                width=width,
                address=address,
                value=value,
                region=region,
                status=kind,
            )
        )

    # ---- public access API --------------------------------------------
    def read(self, address: int, width: int, pc: int | None = None) -> int:
        address &= 0xFFFFFFFF
        pc = self.current_pc if pc is None else pc
        self.current_pc = pc
        if width not in (1, 2, 4):
            raise ValueError("width must be 1, 2 or 4")
        if width > 1 and (address & (width - 1)):
            self._record_alignment("read", width, address, pc)
            raise AlignmentTrap(address, width)
        region = self._find_ram(address, width)
        if isinstance(region, tuple):
            self._record_fault("unmapped", width, address, 0, f"{width}-byte read crosses {region[1].name} boundary at 0x{address:08x}")
            raise UnmappedAccess(address, width)
        if region is not None:
            value = region.read(address, width)
            self._add_record(
                AccessRecord(self.record_count, self.current_step, pc, "read", width, address, value, region.name)
            )
            return value
        rom = self._find_rom(address, width)
        if isinstance(rom, tuple):
            self._record_fault("unmapped", width, address, 0, f"{width}-byte read crosses {rom[1].name} boundary at 0x{address:08x}")
            raise UnmappedAccess(address, width)
        if rom is not None:
            value = rom.read(address, width)
            self._add_record(
                AccessRecord(self.record_count, self.current_step, pc, "read", width, address, value, rom.name)
            )
            return value
        if self._in_mmio(address):
            return self._mmio_read(address, width, pc)
        self._record_fault("unmapped", width, address, 0, f"unmapped read at 0x{address:08x}")
        raise UnmappedAccess(address, width)

    def write(self, address: int, width: int, value: int, pc: int | None = None) -> None:
        address &= 0xFFFFFFFF
        value &= 0xFFFFFFFF
        if width == 1:
            value &= 0xFF
        elif width == 2:
            value &= 0xFFFF
        pc = self.current_pc if pc is None else pc
        self.current_pc = pc
        if width not in (1, 2, 4):
            raise ValueError("width must be 1, 2 or 4")
        if width > 1 and (address & (width - 1)):
            self._record_alignment("write", width, address, pc)
            raise AlignmentTrap(address, width)
        region = self._find_ram(address, width)
        if isinstance(region, tuple):
            self._record_fault("unmapped", width, address, value, f"{width}-byte write crosses {region[1].name} boundary at 0x{address:08x}")
            raise UnmappedAccess(address, width)
        if region is not None:
            region.write(address, width, value)
            self._add_record(
                AccessRecord(self.record_count, self.current_step, pc, "write", width, address, value, region.name)
            )
            return
        rom = self._find_rom(address, width)
        if isinstance(rom, tuple):
            self._record_fault("unmapped", width, address, value, f"{width}-byte write crosses {rom[1].name} boundary at 0x{address:08x}")
            raise UnmappedAccess(address, width)
        if rom is not None:
            self._record_fault("rom_write", width, address, value, f"rom write at 0x{address:08x}", region=rom.name)
            raise RomWriteFault(address, width, value)
        if self._in_mmio(address):
            self._mmio_write(address, width, value, pc)
            return
        self._record_fault("unmapped", width, address, value, f"unmapped write at 0x{address:08x}")
        raise UnmappedAccess(address, width)

    def fetch(self, address: int) -> int:
        address &= 0xFFFFFFFF
        rom = self._find_rom(address)
        if rom is not None:
            return rom.read_byte(address)
        region = self._find_ram(address)
        if region is not None:
            return region.read_byte(address)
        if self._in_mmio(address):
            self._record_fault("fetch_unmapped", 1, address, 0, f"code fetch from MMIO at 0x{address:08x}")
            raise UnmappedAccess(address, 1, fetch=True)
        self._record_fault("fetch_unmapped", 1, address, 0, f"unmapped fetch at 0x{address:08x}")
        raise UnmappedAccess(address, 1, fetch=True)

    # ---- MMIO ---------------------------------------------------------
    def _device_info(self, address: int) -> tuple[str, StubDevice | None]:
        stub = self._stub_for(address)
        if stub is not None:
            return stub.name, stub
        return label_address(address), None

    def _mmio_read(self, address: int, width: int, pc: int) -> int:
        device, stub = self._device_info(address)
        handled = False
        value = 0
        if stub is not None:
            result = stub.read(address, width, pc)
            if result is not None:
                value = result & ((1 << (8 * width)) - 1)
                handled = True
        status = "ok" if handled else "unimplemented_mmio"
        rec = AccessRecord(
            self.record_count,
            self.current_step,
            pc,
            "read",
            width,
            address,
            value,
            "mmio",
            status,
            device,
        )
        self._add_record(rec)
        self._note_mmio(rec)
        if not handled and self.strict_mmio:
            raise UnimplementedMMIO(
                direction="read", address=address, width=width, value=value, device=device, pc=pc
            )
        return value

    def _mmio_write(self, address: int, width: int, value: int, pc: int) -> None:
        device, stub = self._device_info(address)
        handled = False
        if stub is not None:
            handled = bool(stub.write(address, width, value, pc))
        status = "ok" if handled else "unimplemented_mmio"
        rec = AccessRecord(
            self.record_count,
            self.current_step,
            pc,
            "write",
            width,
            address,
            value,
            "mmio",
            status,
            device,
        )
        self._add_record(rec)
        self._note_mmio(rec)
        if not handled and self.strict_mmio:
            raise UnimplementedMMIO(
                direction="write", address=address, width=width, value=value, device=device, pc=pc
            )

    # ---- reporting ----------------------------------------------------
    def mmio_hotspots(self, limit: int | None = 64) -> list[dict]:
        rows = []
        for (device, address, width, kind, status), count in self.mmio_counts.items():
            rows.append(
                {
                    "device": device,
                    "address": f"0x{address:08x}",
                    "width": width,
                    "direction": kind,
                    "status": status,
                    "count": count,
                }
            )
        rows.sort(key=lambda r: (-r["count"], r["address"], r["direction"]))
        return rows if limit is None else rows[:limit]

    def unimplemented_registers(self) -> list[dict]:
        rows = []
        for entry in self.unimplemented.values():
            rows.append(
                {
                    "device": entry["device"],
                    "address": f"0x{entry['address']:08x}",
                    "width": entry["width"],
                    "direction": entry["direction"],
                    "count": entry["count"],
                    "first_pc": f"0x{entry['first_pc']:08x}",
                    "first_step": entry["first_step"],
                    "first_value": f"0x{entry['first_value']:08x}",
                    "last_pc": f"0x{entry['last_pc']:08x}",
                    "last_step": entry["last_step"],
                }
            )
        rows.sort(key=lambda r: (-r["count"], r["address"], r["direction"]))
        return rows

    def stub_snapshots(self) -> dict:
        return {stub.name: stub.snapshot() for stub in self.stub_stats}

    def osd_vsc_snapshots(self) -> dict:
        return {stub.name: stub.snapshot() for stub in self.stub_stats if stub.name in ("vsc", "osd")}

    def device_snapshots(self) -> dict:
        return {stub.name: stub.snapshot() for stub in self.stub_stats}

    def stats(self) -> dict:
        return {
            "access_records": self.record_count,
            "records_kept": len(self.records),
            "records_dropped": self.dropped_records,
            "mmio_total": self.mmio_total,
            "mmio_accesses_kept": len(self.mmio_accesses),
            "mmio_accesses_dropped": self.mmio_dropped,
            "alignment_traps": len(self.alignment_traps),
            "bus_faults": len(self.bus_faults),
            "unimplemented_registers": len(self.unimplemented),
        }
