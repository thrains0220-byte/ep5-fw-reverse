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
        self.assertEqual(self.plan.reset.pc, 0x402C0020)
        self.assertEqual(self.plan.reset.sp, 0xA33FF000)
        self.assertEqual(self.plan.onchip_base, 0x47000000)
        self.assertEqual(self.plan.onchip_size, 0x2000)
        segment_names = [s.name for s in self.plan.segments]
        for name in ("flash-view-main", "runtime-main", "flash-block-1", "flash-block-2",
                     "flash-block-3", "reset-preload-0", "reset-preload-1"):
            self.assertIn(name, segment_names)
        preloads = [s for s in self.plan.segments if s.name.startswith("reset-preload-")]
        self.assertEqual(
            [(s.base, s.size) for s in preloads],
            [(0x60000FE0, 0x6F4), (0x602A9B40, 0x1C3E4)],
        )
        erased = {(e.base, e.size, e.fill) for e in self.plan.erased_regions}
        self.assertIn((0x40000000, 0x2C0020, 0xFF), erased)
        self.assertIn((0x411BFFE0, 0x1600040, 0xFF), erased)
        self.assertIn((0x4437FFE0, 0x80020, 0xFF), erased)
        self.assertTrue(all(e.fill == 0xFF for e in self.plan.erased_regions))

    def test_memory_plan_installs_official_segments(self):
        bus, cpu = build_emulator(self.plan, E_P5_PROFILE, mmio_mode="strict")
        # E-P5 flash payload starts at 0x402c0020; erased gaps are 0xFF.
        self.assertEqual(bus.peek(0x40000000, 4), 0xFFFFFFFF)
        self.assertEqual(bus.peek(0x402C0020, 4), 0xF0FFFCFA)
        self.assertEqual(bus.peek(0x7E101020, 4), 0xF0FFFCFA)
        self.assertEqual(bus.peek(0x50EFFFC0, 1), None)  # outside E-P5 flash window
        self.assertEqual(bus.peek(0x427C0020, 1), self.plan.container.blocks[1].payload[0])
        # reset-head preload bytes come from MAIN at documented offsets and are
        # visible through the uncached DRAM alias too.
        self.assertEqual(bus.peek(0x60000FE0, 4), bus.peek(0x402CE020, 4))
        self.assertEqual(bus.peek(0x602A9B40, 4), bus.peek(0x4074E000, 4))
        self.assertEqual(bus.peek(0x60000FE0, 4), bus.peek(0xA0000FE0, 4))
        # on-chip 8 KiB RAM (stack target from reset head) and cache purge windows
        self.assertEqual(bus.peek(0x470017FC, 4), 0)
        self.assertEqual(bus.peek(0x28A00000, 4), 0)
        self.assertEqual(bus.peek(0x28A80000, 4), 0)
        self.assertTrue(bus.poke(0x47001000, 4, 0x12345678))
        self.assertEqual(bus.peek(0x47001000, 4), 0x12345678)
        self.assertEqual(cpu.r[9], 0x402C0020)
        self.assertEqual(cpu.r[8], 0xA33FF000)

    def test_real_cold_boot_strict_stops_at_first_unimplemented_after_fixes(self):
        result = run_plan(self.plan, E_P5_PROFILE, max_steps=5000, mmio_mode="strict")
        trace = result.trace
        stop = trace["run"]["stop"]
        self.assertEqual(stop["reason"], "mmio_unimplemented")
        self.assertEqual(stop["step"], 3649)
        self.assertEqual(stop["pc"], "0x7e101b86")
        self.assertIn("0x98d00068", stop["detail"])
        self.assertEqual(trace["steps"][-1]["mnemonic"], "mov_st_abs")
        self.assertEqual(trace["milestones"]["reset-head-runtime-entry"]["step"], 882)
        registers = trace["unimplemented_mmio"]
        self.assertEqual(registers[0]["address"], "0x98d00068")
        self.assertEqual(registers[0]["direction"], "write")
        self.assertEqual(trace["alignment_traps"], [])
        self.assertEqual(trace["bus_faults"], [])
        # 0x98e00060 / 0x988000d4 / 0x9aa00004 are now handled devices, not blockers.
        unimpl_addrs = {r["address"] for r in trace["unimplemented_mmio"]}
        for handled in ("0x98e00060", "0x988000d4", "0x9aa00004", "0x98900074"):
            self.assertNotIn(handled, unimpl_addrs)
        handshake = trace["mmio_devices"]["9aa-engine"]["handshake"]
        self.assertEqual(handshake["status"], "0x00000000")
        self.assertEqual(handshake["triggers"], 6)
        self.assertEqual(handshake["status_sets"], 6)
        self.assertEqual(handshake["status_clear_writes"], 6)
        self.assertEqual(handshake["fifo_writes"], 36)
        self.assertEqual(trace["osd_vsc_stubs"]["vsc"]["accesses"], 0)
        self.assertEqual(trace["osd_vsc_stubs"]["osd"]["accesses"], 0)

    def test_real_cold_boot_permissive_pure_stops_at_boot_sync_wait(self):
        result = run_plan(self.plan, E_P5_PROFILE, max_steps=20500, mmio_mode="permissive")
        trace = result.trace
        stop = trace["run"]["stop"]
        self.assertEqual(stop["reason"], "step_limit")
        self.assertEqual(trace["run"]["executed_steps"], 20500)
        milestones = trace["milestones"]
        self.assertEqual(milestones["reset-head-runtime-entry"]["step"], 882)
        self.assertEqual(milestones["flash-copy-reader"]["step"], 3874)
        self.assertEqual(milestones["cache-refresh"]["step"], 13639)
        self.assertEqual(milestones["kernel-start-0x7e11008c"]["step"], 19873)
        self.assertEqual(milestones["kernel-boot-init-0x7e112d70"]["step"], 19878)
        self.assertEqual(milestones["bootsync-gxicr-wait-0x7e113ad0"]["step"], 20172)
        self.assertNotIn("bootsync-ready-wait-0x7e1138be", milestones)
        self.assertFalse(trace["boot_sync_hle"]["enabled"])
        self.assertEqual(trace["boot_sync_hle"]["events"], [])
        self.assertIn(trace["run"]["registers"]["pc"], {"0x7e113ad0", "0x7e113ad2", "0x7e113ad4"})
        self.assertEqual(trace["alignment_traps"], [])
        self.assertEqual(trace["bus_faults"], [])
        self.assertEqual(trace["osd_vsc_stubs"]["vsc"]["accesses"], 0)
        self.assertEqual(trace["osd_vsc_stubs"]["osd"]["accesses"], 0)

    def test_real_cold_boot_with_explicit_boot_sync_hle_reaches_kernel_idle_queue(self):
        result = run_plan(
            self.plan, E_P5_PROFILE, max_steps=120000, mmio_mode="permissive", boot_sync_hle=True
        )
        trace = result.trace
        stop = trace["run"]["stop"]
        self.assertEqual(stop["reason"], "step_limit")
        self.assertEqual(trace["run"]["executed_steps"], 120000)
        milestones = trace["milestones"]
        expected_steps = {
            "reset-head-runtime-entry": 882,
            "flash-copy-reader": 3874,
            "cache-refresh": 13639,
            "kernel-start-0x7e11008c": 19873,
            "kernel-boot-init-0x7e112d70": 19878,
            "bootsync-gxicr-wait-0x7e113ad0": 20172,
            "kernel-init-chain-0x7e112e20": 20553,
            "kernel-message-flush-0x7e113111": 34205,
            "bootsync-ready-wait-0x7e1138be": 114806,
            "kernel-idle-queue-0x7e111d84": 114891,
        }
        for name, step in expected_steps.items():
            self.assertIn(name, milestones)
            self.assertEqual(milestones[name]["step"], step)
        self.assertNotIn("display-task-init-0x7e387f1a", milestones)
        self.assertNotIn("gui-task-0x7eab78e8", milestones)
        hle = trace["boot_sync_hle"]
        self.assertTrue(hle["enabled"])
        self.assertEqual(len(hle["events"]), 2)
        self.assertEqual(hle["events"][0]["action"], "cpu1_boot_kick_gxicr_bit4")
        self.assertEqual(hle["events"][1]["action"], "cpu1_boot_ready_sram_bit1")
        self.assertEqual(trace["alignment_traps"], [])
        self.assertEqual(trace["bus_faults"], [])
        # Kernel/queue loop ran without any VSC/OSD/display hits in this window.
        self.assertEqual(trace["osd_vsc_stubs"]["vsc"]["accesses"], 0)
        self.assertEqual(trace["osd_vsc_stubs"]["osd"]["accesses"], 0)
        devices = trace["mmio_devices"]
        self.assertGreater(devices["isc"]["accesses"], 10)
        self.assertGreater(devices["989-timer"]["reads"], 0)
        self.assertEqual(devices["989-timer"]["placeholder"], False)
        self.assertFalse(devices["intc-992"]["interrupt_delivery"])
        self.assertGreater(devices["intc-992"]["write_count"], 0)
        self.assertIn("0x98e00060", devices["98e-regs"]["registers"])
        self.assertEqual(devices["988-regs"]["registers"]["0x988000d4"], "0x00000010")


if __name__ == "__main__":
    unittest.main()
