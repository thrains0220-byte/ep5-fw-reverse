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

    def snapshot(self) -> dict:
        return self.stats.snapshot()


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


# Address-window labels from the E-P5 census (docs/OM_EMU_EP5_PORT.md):
#   0x8fe00000 ISC candidate, 0x992/0x993/0x99b INTC candidates, 0x9a000000
#   main peripheral block, 0x9c000000 VSC candidate, 0x98xxxxxx clock/serial.
# These are trace labels only; no register semantics are assumed.
ADDRESS_HINTS: tuple[tuple[int, int, str], ...] = (
    (0x8FE00000, 0x00001000, "isc-candidate"),
    (0x99200000, 0x00001000, "intc-candidate-992"),
    (0x99300000, 0x00001000, "intc-candidate-993"),
    (0x99B00000, 0x00001000, "intc-candidate-99b"),
    (0x9C000000, 0x00004000, "vsc"),
    (0x9C100000, 0x00010000, "osd"),
    (0x9A000000, 0x01000000, "peripheral-9a"),
    (0x9B800000, 0x00002000, "stub-page-9b8"),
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
