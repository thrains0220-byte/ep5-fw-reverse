"""MMIO device hints and V0 OSD/VSC stub placeholders.

The E-P5 (E108) board layout is *not* the E118 layout used as a placeholder by
the upstream om-emu research port.  These hints come from the project's static
MMIO census recorded in docs/OM_EMU_EP5_PORT.md; they only label accesses for
the trace.  OSD and VSC stubs intentionally implement no register semantics in
V0: every access is recorded and still counts as unimplemented MMIO so a strict
run blocks at the first real register the boot needs.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class StubStats:
    name: str
    base: int
    size: int
    placeholder: bool = True
    registered: bool = True
    accesses: int = 0
    reads: int = 0
    writes: int = 0
    addresses: dict[int, int] = field(default_factory=dict)
    last: dict | None = None

    def snapshot(self) -> dict:
        addresses = sorted(self.addresses.items(), key=lambda kv: (-kv[1], kv[0]))
        return {
            "name": self.name,
            "base": f"0x{self.base:08x}",
            "size": f"0x{self.size:x}",
            "registered": self.registered,
            "placeholder": self.placeholder,
            "implemented": not self.placeholder,
            "accesses": self.accesses,
            "reads": self.reads,
            "writes": self.writes,
            "unique_addresses": len(addresses),
            "top_addresses": [
                {"address": f"0x{addr:08x}", "count": count} for addr, count in addresses[:16]
            ],
            "last": None
            if self.last is None
            else {
                **self.last,
                "address": f"0x{self.last['address']:08x}",
                "pc": f"0x{self.last['pc']:08x}",
                "value": f"0x{self.last['value']:08x}",
            },
        }


class StubDevice:
    name = "stub"
    base = 0
    size = 0

    def __init__(self, name: str, base: int, size: int):
        self.name = name
        self.base = base
        self.size = size
        self.stats = StubStats(name=name, base=base, size=size)

    def contains(self, address: int) -> bool:
        return self.base <= address < self.base + self.size

    def _note(self, address: int, width: int, value: int, pc: int, write: bool) -> None:
        self.stats.accesses += 1
        if write:
            self.stats.writes += 1
        else:
            self.stats.reads += 1
        self.stats.addresses[address] = self.stats.addresses.get(address, 0) + 1
        self.stats.last = {
            "direction": "write" if write else "read",
            "address": address,
            "width": width,
            "value": value,
            "pc": pc,
        }

    def read(self, address: int, width: int, pc: int) -> int | None:
        """Return a value, or ``None`` when the register is unimplemented in V0."""
        self._note(address, width, 0, pc, False)
        return None

    def write(self, address: int, width: int, value: int, pc: int) -> bool:
        """Return True when handled, False when unimplemented in V0."""
        self._note(address, width, value, pc, True)
        return False

    def advance(self, steps: int) -> None:
        """Called once per CPU instruction step for clock/timer devices."""
        return None

    def extra_snapshot(self) -> dict:
        return {}

    def snapshot(self) -> dict:
        data = self.stats.snapshot()
        data.update(self.extra_snapshot())
        return data


class VSCStub(StubDevice):
    """E-P5 VSC candidate block (only 18 static references in MAIN; layout unverified)."""

    def __init__(self, base: int = 0x9C000000, size: int = 0x4000):
        super().__init__("vsc", base, size)


class OSDStub(StubDevice):
    """Placeholder for the E118-family OSD engine at 0x9c100000.

    The E108/E-P5 census has no 0x9c100000 OSD engine; if firmware ever reaches
    this window it is recorded as a placeholder hit, not claimed as hardware.
    """

    def __init__(self, base: int = 0x9C100000, size: int = 0x10000):
        super().__init__("osd", base, size)


# Address-window labels: trace labels only; no register semantics are assumed.
#   * 0x8fe00000 ISC candidate (docs/OM_EMU_EP5_PORT.md census / 8 refs);
#   * 0x99990000, 0x99900000, 0x99b00000: INTC candidates per the E-P5 census in
#     docs/OM_EMU_EP5_PORT.md (probe-mmio);
#   * 0x99200000, 0x99300000: also observed in MAIN instructions, e.g.
#     0x7e101363 mov d0,(0x992001f0), 0x7e1069fa mov d0,(0x993001f0),
#     0x7e106a10 mov d0,(0x99200314) -- layout still unverified (not E118);
#   * 0x9a000000 main peripheral block (census), 0x9c000000 VSC candidate,
#     0x9c100000 OSD placeholder (E108 census has no OSD engine there),
#     0x98xxxxxx clock/serial region.
# A previous 0x9b800000 hint had no E-P5 source and was removed.
ADDRESS_HINTS: tuple[tuple[int, int, str], ...] = (
    (0x8FE00000, 0x00001000, "isc-candidate"),
    (0x99200000, 0x00001000, "intc-candidate-992"),
    (0x99300000, 0x00001000, "intc-candidate-993"),
    (0x99900000, 0x00001000, "intc-candidate-999"),
    (0x99990000, 0x00001000, "intc-candidate-9999"),
    (0x99B00000, 0x00001000, "intc-candidate-99b"),
    (0x9C000000, 0x00004000, "vsc"),
    (0x9C100000, 0x00010000, "osd"),
    (0x9A000000, 0x01000000, "peripheral-9a"),
)


def label_address(address: int) -> str:
    for base, size, name in ADDRESS_HINTS:
        if base <= address < base + size:
            return name
    if 0x98000000 <= address < 0x99000000:
        return "clock-serial-candidate"
    if 0x99000000 <= address < 0x9A000000:
        return "timer-99x-candidate"
    return f"mmio-0x{(address >> 20) & 0xFFF:03x}"


class RegisterBlockDevice(StubDevice):
    """Base for small register blocks whose offsets are evidenced by disassembly.

    Only offsets listed in ``offsets`` are implemented.  Unlisted offsets within
    the window still fall through as unimplemented MMIO so later discoveries are
    surfaced by the trace rather than silently absorbed.
    """

    def __init__(self, name: str, base: int, size: int, offsets: set[int]):
        super().__init__(name, base, size)
        self.stats.placeholder = False
        self.reg_offsets = set(offsets)
        self.registers = {offset: 0 for offset in offsets}

    def _aligned_register(self, address: int) -> tuple[int, int] | None:
        offset = address - self.base
        # Support 32-bit registers and byte/halfword accesses inside them.
        base_offset = offset & ~3
        if base_offset not in self.reg_offsets:
            return None
        return base_offset, offset - base_offset

    def read_register(self, offset: int, width: int, pc: int) -> int | None:
        """Return the register value for a 4-byte aligned access."""
        if offset not in self.reg_offsets:
            return None
        return self.registers[offset]

    def write_register(self, offset: int, width: int, value: int, pc: int) -> bool:
        """Store a register value for a 4-byte aligned access."""
        if offset not in self.reg_offsets:
            return False
        mask = (1 << (8 * width)) - 1
        self.registers[offset] = value & mask
        return True

    def read(self, address: int, width: int, pc: int) -> int | None:
        info = self._aligned_register(address)
        if info is None:
            self._note(address, width, 0, pc, False)
            return None
        base_offset, byte_offset = info
        if width not in (1, 2, 4) or byte_offset + width > 4 or (width > 1 and byte_offset & (width - 1)):
            self._note(address, width, 0, pc, False)
            return None
        if width == 4 and byte_offset == 0:
            result = self.read_register(base_offset, width, pc)
        else:
            full = self.read_register(base_offset, 4, pc)
            if full is None:
                self._note(address, width, 0, pc, False)
                return None
            result = (full >> (8 * byte_offset)) & ((1 << (8 * width)) - 1)
        self._note(address, width, result if result is not None else 0, pc, False)
        return result

    def write(self, address: int, width: int, value: int, pc: int) -> bool:
        info = self._aligned_register(address)
        if info is None:
            self._note(address, width, value, pc, True)
            return False
        base_offset, byte_offset = info
        if width not in (1, 2, 4) or byte_offset + width > 4 or (width > 1 and byte_offset & (width - 1)):
            self._note(address, width, value, pc, True)
            return False
        if width == 4 and byte_offset == 0:
            handled = self.write_register(base_offset, width, value, pc)
        else:
            full = self.registers[base_offset]
            shift = 8 * byte_offset
            mask = ((1 << (8 * width)) - 1) << shift
            self.registers[base_offset] = (full & ~mask) | ((value << shift) & mask)
            handled = True
        self._note(address, width, value, pc, True)
        return handled

    def extra_snapshot(self) -> dict:
        return {
            "registers": {
                f"0x{self.base + offset:08x}": f"0x{self.registers[offset]:08x}"
                for offset in sorted(self.reg_offsets)
            }
        }

    def snapshot(self) -> dict:
        data = self.stats.snapshot()
        data.update(self.extra_snapshot())
        return data


class Regs98e(RegisterBlockDevice):
    """0x98e00000 block: observed register file, with self-clearing command word 0xa4.

    Static evidence (MAIN disassembly):
      * reset head 0x7e101105..0x7e101113 reads 0x98e00060 and stores it to RAM 0x605112c0;
      * 0x7e14ac37..0x7e14ac9e writes 0x98e00040/48/50/58/5c/60/64/68/6c/74/78/7c/80/84/88/8c;
      * 0x7e14aed8 packs bit31 of 0x98e00058/5c/60/64/68;
      * 0x7e14b3c6 selects one of 0x98e00058..68 from an index;
      * 0x7e14abe0/0x7e14ac26/0x7e14af33/0x7e14af5f etc. poll 0x98e000a4 until it reads 0
        after writing a command word (0x20040001) or as a readiness gate.
    Only the observed offsets are implemented; other offsets stay unimplemented.
    """

    OBSERVED_OFFSETS = {
        0x00, 0x04, 0x40, 0x44, 0x48, 0x4C, 0x50, 0x54, 0x58, 0x5C,
        0x60, 0x64, 0x68, 0x6C, 0x70, 0x74, 0x78, 0x7C, 0x80, 0x84,
        0x88, 0x8C, 0x90, 0x94, 0x98, 0x9C, 0xA0, 0xA4,
    }

    def __init__(self):
        super().__init__("98e-regs", 0x98E00000, 0x1000, self.OBSERVED_OFFSETS)
        self.command_writes: list[dict] = []

    def read_register(self, offset: int, width: int, pc: int) -> int | None:
        if offset == 0xA4:
            # Command/ready word is cleared by hardware after acceptance; firmware
            # busy-waits until it reads 0 (0x7e14abdc, 0x7e14ac26, 0x7e14af33...).
            return 0
        return super().read_register(offset, width, pc)

    def write_register(self, offset: int, width: int, value: int, pc: int) -> bool:
        if offset == 0xA4:
            self.command_writes.append({"pc": pc, "value": value})
            self.registers[0xA4] = 0
            return True
        return super().write_register(offset, width, value, pc)

    def extra_snapshot(self) -> dict:
        data = super().extra_snapshot()
        data["command_writes"] = len(self.command_writes)
        data["last_command"] = (
            None
            if not self.command_writes
            else {
                "pc": f"0x{self.command_writes[-1]['pc']:08x}",
                "value": f"0x{self.command_writes[-1]['value']:08x}",
            }
        )
        return data


class Regs988(RegisterBlockDevice):
    """0x98800000 pin/control register words (observed offsets only).

    Static evidence:
      * 0x7e15c051..0x7e15c231 treats 0x988000d0/d4 as two 32-bit pin words
        (pin < 32 -> 0xd0, pin >= 32 -> 0xd4); 0x7e1014a2..0x7e1014ac reads
        0x988000d4, ORs bit 4, writes it back.
      * 0x7e101348..0x7e101355 uses 0xd0 (OR bit 8) and 0xf0 (write 1).
      * Observed in the real cold-boot trace: 0xd0, 0xd4, 0xd8, 0xe0, 0xf0
        (0xe0 RMW OR 0x10 at 0x402c05b8/5bc).
    Other offsets in the 0x988 block remain unimplemented until evidenced.
    """

    OBSERVED_OFFSETS = {0xD0, 0xD4, 0xD8, 0xE0, 0xF0}

    def __init__(self):
        super().__init__("988-regs", 0x98800000, 0x1000, self.OBSERVED_OFFSETS)


class Regs9aa(RegisterBlockDevice):
    """0x9aa00000 command/status engine with a real start -> done -> W1C handshake.

    Static evidence:
      * 0x7e1014a2..0x7e1015bc and 0x7e106d51..0x7e106e76 use the same sequence:
        write control 0x9aa00000, write a 6-word command stream to 0x9aa00028 (a
        FIFO-style data port), write 0x9aa00024 (start/trigger), then poll bit0
        of 0x9aa00004 until set, and finally write 1 to 0x9aa00004;
      * 0x7e9b5c62..0x7e9b5ccc writes 3 to 0x9aa00004 before a trigger, writes
        2 or 1 to 0x9aa00024, and checks bits 1/2 of 0x9aa00004 as error flags
        (0x7e9b5e42..0x7e9b5e61).
    V0 model: status bit0 is cleared at reset, set when a nonzero trigger is
    written to 0x9aa00024, and cleared by writing 1-bits to 0x9aa00004 (W1C).
    It does not return a constant 1 before a trigger.
    """

    OBSERVED_OFFSETS = {
        0x00, 0x04, 0x08, 0x0C, 0x18, 0x1C, 0x20, 0x24, 0x28,
        0x2C, 0x30, 0x34, 0x38, 0x3C, 0x40, 0x44, 0x48, 0x4C, 0x50,
    }

    def __init__(self):
        super().__init__("9aa-engine", 0x9AA00000, 0x1000, self.OBSERVED_OFFSETS)
        self.status = 0
        self.triggers: list[dict] = []
        self.fifo_words: list[int] = []
        self.status_sets = 0
        self.status_clear_writes = 0
        self.status_clear_bits = 0

    def read_register(self, offset: int, width: int, pc: int) -> int | None:
        if offset == 0x04:
            return self.status
        if offset == 0x28:
            return self.fifo_words[-1] if self.fifo_words else self.registers.get(0x28, 0)
        if offset in self.OBSERVED_OFFSETS:
            return self.registers[offset]
        return None

    def write_register(self, offset: int, width: int, value: int, pc: int) -> bool:
        if offset not in self.OBSERVED_OFFSETS:
            return False
        if offset == 0x04:
            self.status_clear_writes += 1
            cleared = value & self.status
            self.status_clear_bits += cleared.bit_count()
            self.status &= ~value & 0xFFFFFFFF
            self.registers[0x04] = self.status
            return True
        if offset == 0x24:
            self.registers[0x24] = value & 0xFFFFFFFF
            self.triggers.append({"pc": pc, "value": value & 0xFFFFFFFF})
            if value != 0:
                # Hardware handshake: start command completes and raises done bit0.
                self.status |= 0x1
                self.status_sets += 1
                self.registers[0x04] = self.status
            return True
        if offset == 0x28:
            self.registers[0x28] = value & 0xFFFFFFFF
            self.fifo_words.append(value & 0xFFFFFFFF)
            if len(self.fifo_words) > 64:
                self.fifo_words = self.fifo_words[-64:]
            return True
        self.registers[offset] = value & 0xFFFFFFFF
        return True

    def extra_snapshot(self) -> dict:
        data = super().extra_snapshot()
        data["handshake"] = {
            "status": f"0x{self.status:08x}",
            "status_sets": self.status_sets,
            "status_clear_writes": self.status_clear_writes,
            "status_clear_bits": self.status_clear_bits,
            "triggers": len(self.triggers),
            "last_trigger": None
            if not self.triggers
            else {
                "pc": f"0x{self.triggers[-1]['pc']:08x}",
                "value": f"0x{self.triggers[-1]['value']:08x}",
            },
            "fifo_writes": len(self.fifo_words),
            "fifo_last_words": [f"0x{v:08x}" for v in self.fifo_words[-6:]],
        }
        return data


class IscDevice(StubDevice):
    """Minimal 0x8fe00000 hardware-semaphore/lock byte block.

    Static evidence: MAIN accesses 0x8fe00000/0x8fe00002/0x8fe00004/0x8fe00006
    with bset/bclr/byte loads and stores (e.g. 0x7e112c32/3f, 0x7e1386f5..705,
    0x7e239f20..f60).  E118-family reference uses ISC base 0x8fe00000 with small
    byte lock registers.  V0 stores the bytes (single-core POC, no cross-core
    atomic contention).
    """

    def __init__(self, base: int = 0x8FE00000, size: int = 0x40):
        super().__init__("isc", base, size)
        self.stats.placeholder = False
        self.bytes = bytearray(size)

    def read(self, address: int, width: int, pc: int) -> int | None:
        offset = address - self.base
        if offset < 0 or offset + width > self.size:
            self._note(address, width, 0, pc, False)
            return None
        value = 0
        for i in range(width):
            value |= self.bytes[offset + i] << (8 * i)
        self._note(address, width, value, pc, False)
        return value

    def write(self, address: int, width: int, value: int, pc: int) -> bool:
        offset = address - self.base
        if offset < 0 or offset + width > self.size:
            self._note(address, width, value, pc, True)
            return False
        for i in range(width):
            self.bytes[offset + i] = (value >> (8 * i)) & 0xFF
        self._note(address, width, value & ((1 << (8 * width)) - 1), pc, True)
        return True

    def extra_snapshot(self) -> dict:
        return {
            "bytes": self.bytes[:16].hex(),
            "nonzero_offsets": [f"0x{self.base + i:08x}" for i, b in enumerate(self.bytes) if b],
        }


class Regs989(RegisterBlockDevice):
    """0x98900000 timer block: observed registers plus channel-9 free-running counter.

    Static evidence (MAIN disassembly 0x7e106356):
      * 0x7e106356 reads 0x98900074 as the E118-family channel-9 counter;
        0x7e10635c..362 computes clock = 0x3fffffff - counter (free-running
        microsecond clock used by 0x7e15cec8 delay loop / 0x7e151c2c).
      * Observed register offsets in MAIN instructions: 0x00, 0x04, 0x08,
        0x24, 0x28, 0x2c, 0x30, 0x4c, 0x74, 0x78, 0x7c.
    V0 model: the counter decrements by one count per emulated CPU step from
    the 0x3fffffff reload; other observed offsets are plain storage.  The
    exact hardware tick rate and timer IRQ/interrupt delivery remain unmodelled.
    """

    OBSERVED_OFFSETS = {0x00, 0x04, 0x08, 0x24, 0x28, 0x2C, 0x30, 0x4C, 0x74, 0x78, 0x7C}
    RELOAD = 0x3FFFFFFF

    def __init__(self):
        super().__init__("989-timer", 0x98900000, 0x1000, self.OBSERVED_OFFSETS)
        self.elapsed = 0

    def advance(self, steps: int) -> None:
        self.elapsed = (self.elapsed + steps) & 0xFFFFFFFF

    def read_register(self, offset: int, width: int, pc: int) -> int | None:
        if offset == 0x74:
            return (self.RELOAD - self.elapsed) & 0xFFFFFFFF
        if offset in self.OBSERVED_OFFSETS:
            return self.registers[offset]
        return None

    def write_register(self, offset: int, width: int, value: int, pc: int) -> bool:
        if offset == 0x74:
            self.registers[offset] = value & 0xFFFFFFFF
            # Reloading the channel counter is outside current boot needs; keep
            # elapsed time monotonic for the V0 delay loop.
            return True
        return super().write_register(offset, width, value, pc)

    def extra_snapshot(self) -> dict:
        data = super().extra_snapshot()
        data["timer"] = {
            "reload": f"0x{self.RELOAD:08x}",
            "elapsed_count": self.elapsed,
            "counter": f"0x{self.read_register(0x74, 4, 0):08x}",
            "clock": f"0x{self.elapsed:08x}",
        }
        return data


class IntcBank(RegisterBlockDevice):
    """Minimal INTC bank register storage for observed E-P5 offsets.

    This is not a full interrupt controller: it stores the registers the
    firmware writes during boot so strict/permissive traces can classify them,
    but it does not yet raise interrupts or implement presentation/level
    priority semantics.  Observed writes: 0x992001f0, 0x99200314, 0x993001f0,
    0x99300314, 0x99200044 (and possible 0x810/0x884/0x514 offsets cited in
    upstream docs; only the observed offsets are implemented).
    """

    OBSERVED_OFFSETS = {0x44, 0x1F0, 0x308, 0x30C, 0x310, 0x314, 0x514, 0x810, 0x884}

    def __init__(self, name: str, base: int):
        super().__init__(name, base, 0x1000, self.OBSERVED_OFFSETS)
        self.writes: list[dict] = []

    def write_register(self, offset: int, width: int, value: int, pc: int) -> bool:
        if offset not in self.OBSERVED_OFFSETS:
            return False
        self.writes.append({"pc": pc, "offset": offset, "value": value & 0xFFFFFFFF})
        return super().write_register(offset, width, value, pc)

    def extra_snapshot(self) -> dict:
        data = super().extra_snapshot()
        data["interrupt_delivery"] = False
        data["write_count"] = len(self.writes)
        return data
