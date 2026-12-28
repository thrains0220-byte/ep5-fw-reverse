import sys
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import common  # noqa: E402

from ep5emu.emulator import build_emulator  # noqa: E402
from ep5emu.memory_bus import (  # noqa: E402
    AlignmentTrap,
    MemoryBus,
    RomWriteFault,
    UnimplementedMMIO,
    UnmappedAccess,
)


class MemoryBusTests(unittest.TestCase):
    def setUp(self):
        self.bus = MemoryBus(strict_mmio=True)
        self.dram = self.bus.add_ram("dram", 0x60000000, 0x100000)
        self.rom = self.bus.add_rom("flash", 0x50000000, b"\x11\x22\x33\x44", size=0x100, fill=0xFF)
        self.bus.add_ram_alias("dram-uncached", 0xA0000000, self.dram, delta=-0x40000000)
        self.bus._set_context(3, 0x12345678)

    def test_ram_and_alias_read_write(self):
        self.bus.write(0x60000010, 4, 0xDEADBEEF)
        self.assertEqual(self.bus.read(0x60000010, 4), 0xDEADBEEF)
        self.assertEqual(self.bus.read(0xA0000010, 4), 0xDEADBEEF)
        self.bus.write(0xA0000010, 2, 0x1234)
        self.assertEqual(self.bus.read(0x60000010, 2), 0x1234)
        self.assertEqual(self.bus.read(0x60000012, 1), 0xAD)
        record = self.bus.records[-1]
        self.assertEqual(record.region, "dram")
        self.assertEqual(record.pc, 0x12345678)
        self.assertEqual(record.step, 3)

    def test_sparse_ram_default_fill(self):
        self.assertEqual(self.bus.read(0x60000100, 4), 0)
        erased = MemoryBus(ram_fill=0xA5)
        erased.add_ram("erased", 0x60000000, 0x10000)
        self.assertEqual(erased.read(0x60000010, 4), 0xA5A5A5A5)

    def test_rom_read_and_write_fault(self):
        self.assertEqual(self.bus.read(0x50000000, 4), 0x44332211)
        self.assertEqual(self.bus.read(0x500000F0, 1), 0xFF)  # erased/static fill tail
        with self.assertRaises(RomWriteFault) as ctx:
            self.bus.write(0x50000000, 4, 0)
        self.assertEqual(ctx.exception.code, 2)
        self.assertEqual(self.bus.bus_faults[-1]["kind"], "rom_write")


    def test_access_crossing_region_boundary_faults(self):
        # Use a RAM region whose end is not 4-byte aligned so an aligned
        # 4-byte access can start inside it and cross its end.
        self.bus.add_ram("small-ram", 0x61000000, 0x1002)
        with self.assertRaises(UnmappedAccess):
            self.bus.read(0x61001000, 4)
        with self.assertRaises(UnmappedAccess):
            self.bus.write(0x61001000, 4, 0x12345678)
        self.assertTrue(all("crosses" in f["message"] for f in self.bus.bus_faults[-2:]))
        self.bus.add_rom("small-rom", 0x51000000, b"abc", size=0x102, fill=0xFF)
        with self.assertRaises(UnmappedAccess):
            self.bus.read(0x51000100, 4)

    def test_unmapped_access_fault(self):
        with self.assertRaises(UnmappedAccess):
            self.bus.read(0x52000000, 4)
        with self.assertRaises(UnmappedAccess):
            self.bus.fetch(0x52000000)
        self.assertEqual(self.bus.bus_faults[-1]["kind"], "fetch_unmapped")

    def test_alignment_traps_32_and_16(self):
        for kind, width, addr in (("read", 4, 0x60000001), ("write", 4, 0x60000002),
                                  ("read", 2, 0x60000001), ("write", 2, 0x60000003)):
            with self.subTest(kind=kind, width=width, addr=addr):
                with self.assertRaises(AlignmentTrap) as ctx:
                    if kind == "read":
                        self.bus.read(addr, width)
                    else:
                        self.bus.write(addr, width, 0x12345678)
                self.assertEqual(ctx.exception.code, 3)
                self.assertEqual(ctx.exception.address, addr)
        self.assertEqual(len(self.bus.alignment_traps), 4)
        self.assertTrue(all(r.status == "alignment_trap" for r in self.bus.records if r.region == "alignment"))
        self.assertEqual(self.bus.bus_faults, [])

    def test_mmio_strict_unimplemented_registration_and_hotspot(self):
        with self.assertRaises(UnimplementedMMIO) as ctx:
            self.bus.read(0x9A000080, 4)
        self.assertEqual(ctx.exception.address, 0x9A000080)
        self.assertEqual(ctx.exception.direction, "read")
        rows = self.bus.unimplemented_registers()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["address"], "0x9a000080")
        self.assertEqual(rows[0]["count"], 1)
        self.assertEqual(rows[0]["first_pc"], "0x12345678")
        hotspots = self.bus.mmio_hotspots()
        self.assertEqual(hotspots[0]["device"], "peripheral-9a")
        self.assertEqual(hotspots[0]["status"], "unimplemented_mmio")

    def test_mmio_permissive_returns_zero_and_continues(self):
        bus = MemoryBus(strict_mmio=False)
        bus.add_ram("dram", 0x60000000, 0x1000)
        bus._set_context(1, 0x50000000)
        self.assertEqual(bus.read(0x9A000004, 4), 0)
        bus.write(0x9A000004, 4, 0x1)
        self.assertEqual(sorted(r["count"] for r in bus.unimplemented_registers()), [1, 1])
        self.assertEqual(bus.stats()["mmio_total"], 2)
        self.assertEqual(sum(h["count"] for h in bus.mmio_hotspots()), 2)

    def test_osd_vsc_stub_placeholders_record_accesses(self):
        bus = MemoryBus(strict_mmio=False)
        bus._set_context(1, 0x50000000)
        self.assertEqual(bus.read(0x9C000004, 4), 0)
        bus.write(0x9C100000, 4, 0x55)
        snapshots = bus.stub_snapshots()
        self.assertTrue(snapshots["vsc"]["placeholder"])
        self.assertEqual(snapshots["vsc"]["reads"], 1)
        self.assertTrue(snapshots["osd"]["placeholder"])
        self.assertEqual(snapshots["osd"]["writes"], 1)
        devices = {row["device"] for row in bus.unimplemented_registers()}
        self.assertEqual(devices, {"vsc", "osd"})

    def test_loader_plan_installs_preload_and_erased_flash_tail(self):
        payload = bytes(range(0x80)) * 2  # 0x100
        plan, profile = common.synthetic_plan(
            payload,
            image_base=0x7E101020,
            preloads=((0x20, 0x10, 0x60001000),),
        )
        bus, cpu = build_emulator(plan, profile, mmio_mode="strict")
        # flash view has payload + 0xFF erased tail within the synthetic 0x1000 flash window
        self.assertEqual(bus.read(0x50000000, 1), payload[0])
        self.assertEqual(bus.read(0x50000110, 1), 0xFF)
        # runtime copy and preload in cached DRAM, readable through uncached alias too
        self.assertEqual(bus.read(0x7E101020, 1), payload[0])
        self.assertEqual(bus.read(0x60001000, 4), int.from_bytes(payload[0x20:0x24], "little"))
        self.assertEqual(bus.read(0xA0001000, 4), int.from_bytes(payload[0x20:0x24], "little"))
        self.assertEqual(cpu.r[9], 0x50000000)
        self.assertEqual(cpu.r[8], 0xA33FF000)


if __name__ == "__main__":
    unittest.main()
