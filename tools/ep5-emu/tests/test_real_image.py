import os
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
PACKAGE_ROOT = HERE.parent
REPO_ROOT = PACKAGE_ROOT.parents[1]
sys.path.insert(0, str(PACKAGE_ROOT))

from ep5emu.emulator import build_emulator, run_plan  # noqa: E402
from ep5emu.loader import (  # noqa: E402
    E_P5_CONTAINER_SHA256,
    E_P5_MAIN_SHA256,
    E_P5_PROFILE,
    load_image,
)


def find_local_image() -> Path | None:
    env = os.environ.get("EP5_IMAGE")
    candidates = []
    if env:
        candidates.append(Path(env))
    candidates.extend(
        [
            REPO_ROOT / "data/ep5-stock/OLY_E_108_1800_0000_0000.BIN",
            REPO_ROOT.parent / "ep5-w21-neutralize/data/ep5-stock/OLY_E_108_1800_0000_0000.BIN",
        ]
    )
    for candidate in candidates:
        try:
            if candidate.is_file() and candidate.stat().st_size == 44826624:
                return candidate
        except OSError:
            continue
    return None


LOCAL_IMAGE = find_local_image()


@unittest.skipUnless(LOCAL_IMAGE is not None, "local E-P5 1.8 official image not present (set EP5_IMAGE)")
class RealImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = LOCAL_IMAGE
        cls.plan = load_image(cls.image, E_P5_PROFILE, verify_hashes=True)

    def test_official_container_and_main_hashes(self):
        self.assertEqual(self.plan.container_sha256, E_P5_CONTAINER_SHA256)
        self.assertEqual(self.plan.main_sha256, E_P5_MAIN_SHA256)
        self.assertEqual(self.plan.main_length, 0xEFFFC0)
        self.assertEqual(len(self.plan.container.blocks), 4)
        self.assertEqual(
            [(b.offset, b.flags, b.length) for b in self.plan.container.blocks],
            [
                (0x0, 0x0100, 0xEFFFC0),
                (0xF00000, 0x0101, 0x15DFFC0),
                (0x24E0000, 0x0106, 0x25FFC0),
                (0x2740000, 0x0104, 0x37FFC0),
            ],
        )
        self.assertTrue(all(b.checksum_valid for b in self.plan.container.blocks))
        self.assertEqual(self.plan.reset.entry, 0x7E101115)
        self.assertEqual(self.plan.reset.vector_page, 0x7E110000)
        self.assertEqual(self.plan.reset.pc, 0x50000000)
        self.assertEqual(self.plan.reset.sp, 0xA33FF000)
        preloads = [s for s in self.plan.segments if s.name.startswith("reset-preload-")]
        self.assertEqual(
            [(s.base, s.size) for s in preloads],
            [(0x60000FE0, 0x6F4), (0x602A9B40, 0x1C3E4)],
        )
        erased = self.plan.erased_regions[0]
        self.assertEqual((erased.base, erased.size, erased.fill), (0x50EFFFC0, 0x1100040, 0xFF))

    def test_memory_plan_installs_official_segments(self):
        bus, cpu = build_emulator(self.plan, E_P5_PROFILE, mmio_mode="strict")
        # flash view and runtime copy both hold MAIN byte 0; flash erased tail is 0xFF.
        self.assertEqual(bus.peek(0x50000000, 4), 0xF0FFFCFA)
        self.assertEqual(bus.peek(0x7E101020, 4), 0xF0FFFCFA)
        self.assertEqual(bus.peek(0x50EFFFC0, 1), 0xFF)
        # reset-head preload bytes come from MAIN at documented offsets and are visible through the DRAM alias.
        self.assertEqual(bus.peek(0x60000FE0, 4), bus.peek(0x5000E000, 4))
        self.assertEqual(bus.peek(0x602A9B40, 4), bus.peek(0x5048DFE0, 4))
        self.assertEqual(bus.peek(0x60000FE0, 4), bus.peek(0xA0000FE0, 4))
        self.assertEqual(cpu.r[9], 0x50000000)
        self.assertEqual(cpu.r[8], 0xA33FF000)
        self.assertEqual(bus.peek(0x60000FE0, 4), int.from_bytes(self.plan.segments[0].data[0xE000:0xE004], "little"))

    def test_real_cold_boot_strict_stops_at_first_blocking_mmio(self):
        result = run_plan(self.plan, E_P5_PROFILE, max_steps=100, mmio_mode="strict")
        trace = result.trace
        stop = trace["run"]["stop"]
        self.assertEqual(stop["reason"], "mmio_unimplemented")
        self.assertEqual(stop["step"], 7)
        self.assertEqual(stop["pc"], "0x500000eb")
        self.assertIn("0x98e00060", stop["detail"])
        self.assertEqual(trace["run"]["executed_steps"], 7)
        self.assertEqual(trace["steps"][-1]["pc"], "0x500000eb")
        self.assertEqual(trace["steps"][-1]["bytes"], "70")
        self.assertEqual(trace["run"]["registers"]["a0"], "0x98e00060")
        self.assertEqual(trace["run"]["registers"]["sp"], "0xa33feffc")
        self.assertEqual(trace["run"]["stack"]["words"][0], "0x5000000f")
        registers = trace["unimplemented_mmio"]
        self.assertEqual(len(registers), 1)
        self.assertEqual(registers[0]["address"], "0x98e00060")
        self.assertEqual(registers[0]["direction"], "read")
        self.assertEqual(registers[0]["first_pc"], "0x500000eb")
        self.assertEqual(registers[0]["device"], "clock-serial-candidate")
        self.assertEqual(trace["alignment_traps"], [])
        self.assertEqual(trace["bus_faults"], [])
        self.assertEqual(trace["osd_vsc_stubs"]["vsc"]["accesses"], 0)
        self.assertEqual(trace["osd_vsc_stubs"]["osd"]["accesses"], 0)

    def test_real_cold_boot_permissive_reaches_9a_status_poll(self):
        result = run_plan(self.plan, E_P5_PROFILE, max_steps=300, mmio_mode="permissive")
        trace = result.trace
        stop = trace["run"]["stop"]
        self.assertEqual(stop["reason"], "step_limit")
        self.assertEqual(trace["run"]["executed_steps"], 300)
        self.assertEqual(trace["alignment_traps"], [])
        self.assertEqual(trace["bus_faults"], [])
        rows = trace["unimplemented_mmio"]
        addresses = {row["address"] for row in rows}
        for address in ("0x98e00060", "0x988000d4", "0x9aa00000", "0x9aa00004", "0x9aa00028"):
            self.assertIn(address, addresses)
        # The permissive run spins on 0x9aa00004 (bit 0 status) at pc 0x5000058a..0x50000590.
        poll_read = next(row for row in rows if row["address"] == "0x9aa00004" and row["direction"] == "read")
        self.assertGreater(poll_read["count"], 20)
        self.assertEqual(poll_read["first_step"], 158)
        self.assertEqual(poll_read["first_pc"], "0x5000058a")
        self.assertIn("0x5000058a", {step["pc"] for step in trace["steps"]})
        self.assertEqual(trace["osd_vsc_stubs"]["vsc"]["accesses"], 0)
        self.assertEqual(trace["osd_vsc_stubs"]["osd"]["accesses"], 0)


if __name__ == "__main__":
    unittest.main()
