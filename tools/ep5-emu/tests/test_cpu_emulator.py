import sys
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import common  # noqa: E402

from ep5emu.emulator import run_plan  # noqa: E402


def run_code(code: bytes, *, max_steps: int = 20, mmio_mode: str = "strict", **plan_kwargs):
    payload = common.nop_padded(code, 0x40)
    plan, profile = common.synthetic_plan(payload, **plan_kwargs)
    return run_plan(plan, profile, max_steps=max_steps, mmio_mode=mmio_mode)


class CPUEmulatorTests(unittest.TestCase):

    def test_setlb_is_one_byte_and_loop_backs(self):
        # clr d0; setlb(1 byte, LIR=next 4 bytes, LAR=pc+5); inc d0; 3*nop;
        # cmp 2,d0; lne (jumps to LAR-4 = inc). d0 goes 0->1->2 and exits.
        code = b"\x00\xdb\x40\xcb\xcb\xcb\xa0\x02\xd9"
        payload = common.nop_padded(code, 0x40)
        plan, profile = common.synthetic_plan(payload)
        from ep5emu.emulator import build_emulator
        bus, cpu = build_emulator(plan, profile, mmio_mode="strict")
        self.assertEqual(cpu.step(), "clr")
        pc = cpu.r[9]
        self.assertEqual(cpu.step(), "setlb")
        expected_lir = int.from_bytes(code[2:6], "little")  # 40 cb cb cb
        self.assertEqual(cpu.r[12], expected_lir)
        self.assertEqual(cpu.r[13], (pc + 5) & 0xFFFFFFFF)
        self.assertEqual(cpu.r[9], (pc + 1) & 0xFFFFFFFF)
        result = run_code(code, max_steps=14, mmio_mode="strict")
        trace = result.trace
        self.assertEqual(trace["run"]["stop"]["reason"], "step_limit")
        self.assertEqual(trace["run"]["registers"]["d0"], "0x00000002")
        pcs = [s["pc"] for s in trace["steps"]]
        base = 0x50000000
        self.assertIn(f"0x{base + 0x8:x}", pcs)  # lne at offset 8
        # lne at offset 8 jumps back to offset 2 (observed as a PC after the lne)
        idx = pcs.index(f"0x{base + 0x8:x}")
        self.assertEqual(pcs[idx + 1], f"0x{base + 0x2:x}")

    def test_mulu_unsigned_high_word_and_mnemonic(self):
        # mov 0x80000000,d0; mov 2,d1; mulu d0,d1 -> d1=0, MDR=1 (unsigned)
        code = (
            common.mov_imm32_d(0, 0x80000000)
            + common.mov_imm32_d(1, 2)
            + b"\xf2\x51"
        )
        result = run_code(code, max_steps=3, mmio_mode="strict")
        self.assertEqual(result.trace["run"]["stop"]["reason"], "step_limit")
        self.assertEqual(result.cpu.r[1], 0x00000000)
        self.assertEqual(result.cpu.r[11], 0x00000001)
        self.assertEqual(result.trace["steps"][-1]["mnemonic"], "mulu")

    def test_shift_right_sets_carry_from_original_bit0(self):
        # mov 0x11,d0; lsr 4,d0 -> d0=1, C=1 (original bit0)
        lsr_code = common.mov_imm32_d(0, 0x11) + b"\xf8\xc4\x04"
        result = run_code(lsr_code, max_steps=2, mmio_mode="strict")
        self.assertEqual(result.cpu.r[0], 0x1)
        self.assertTrue(result.cpu.r[10] & 4)
        # mov 0x80000011,d0; asr 4,d0 -> d0=0xf8000001, C=1
        asr_code = common.mov_imm32_d(0, 0x80000011) + b"\xf8\xc8\x04"
        result = run_code(asr_code, max_steps=2, mmio_mode="strict")
        self.assertEqual(result.cpu.r[0], 0xF8000001)
        self.assertTrue(result.cpu.r[10] & 4)

    def test_loader_to_cpu_flash_then_runtime_and_ram(self):
        # flash view code -> jump into the runtime copy at image_base + 0x20 -> loop.
        base = 0x7E101020
        flash_code = (
            common.mov_imm32_a(0, 0x60000100)
            + common.mov_imm32_d(0, 0x12345678)
            + common.mov_st_a_d(0, 0)
            + common.mov_ld_a_d(0, 1)
            + common.mov_imm32_a(0, base + 0x20)
            + common.jmp_a(0)
        )
        runtime_code = (
            common.mov_imm32_a(0, 0x60000200)
            + common.mov_st_a_d(0, 1)
            + common.jmp_rel16(0)  # spin at this address
        )
        payload = common.nop_padded(flash_code, 0x20) + common.nop_padded(runtime_code, 0x20)
        # avoid payload truncation: 0x20 + 0x20 = 0x40
        plan, profile = common.synthetic_plan(payload)
        self.assertEqual(plan.reset.entry, base + 0x20)
        result = run_plan(plan, profile, max_steps=30, mmio_mode="strict")
        trace = result.trace
        self.assertEqual(trace["run"]["stop"]["reason"], "step_limit")
        self.assertEqual(trace["run"]["executed_steps"], 30)
        self.assertEqual(trace["run"]["registers"]["d1"], "0x12345678")
        self.assertEqual(result.bus.peek(0x60000100, 4), 0x12345678)
        self.assertEqual(result.bus.peek(0x60000200, 4), 0x12345678)
        pcs = [s["pc"] for s in trace["steps"]]
        self.assertIn("0x7e101040", pcs)  # runtime copy executed
        self.assertEqual(pcs[0], "0x50000000")  # reset vector in flash view
        self.assertEqual(trace["steps"][-1]["pc"], "0x7e101047")  # loop address
        self.assertEqual(trace["alignment_traps"], [])
        # deterministic JSON without timestamps
        self.assertEqual(result.to_json(), run_plan(plan, profile, max_steps=30, mmio_mode="strict").to_json())

    def test_cpu_unaligned_32bit_read_traps(self):
        code = (
            common.mov_imm32_a(0, 0x60000101)
            + common.mov_ld_a_d(0, 0)
        )
        result = run_code(code, max_steps=10, mmio_mode="strict")
        trace = result.trace
        self.assertEqual(trace["run"]["stop"]["reason"], "alignment_trap")
        self.assertEqual(trace["run"]["stop"]["step"], 2)
        self.assertEqual(trace["run"]["stop"]["pc"], "0x50000006")
        self.assertEqual(len(trace["alignment_traps"]), 1)
        trap = trace["alignment_traps"][0]
        self.assertEqual((trap["kind"], trap["width"], trap["address"]), ("read", 4, 0x60000101))
        self.assertEqual(result.cpu.r[14], 3)  # FAULT register holds alignment code 3

    def test_cpu_unaligned_32bit_write_traps(self):
        code = (
            common.mov_imm32_a(0, 0x60000102)
            + common.mov_imm8_d(0, 1)
            + common.mov_st_a_d(0, 0)
        )
        result = run_code(code, max_steps=10, mmio_mode="strict")
        self.assertEqual(result.trace["run"]["stop"]["reason"], "alignment_trap")
        self.assertEqual(result.trace["run"]["stop"]["step"], 3)
        self.assertEqual(result.trace["run"]["stop"]["pc"], "0x50000008")
        trap = result.trace["alignment_traps"][0]
        self.assertEqual((trap["kind"], trap["width"], trap["address"]), ("write", 4, 0x60000102))

    def test_unimplemented_mmio_strict_and_permissive(self):
        code = (
            common.mov_imm32_a(0, 0x9A000080)
            + common.mov_ld_a_d(0, 0)
        )
        strict = run_code(code, max_steps=10, mmio_mode="strict")
        strict_trace = strict.trace
        self.assertEqual(strict_trace["run"]["stop"]["reason"], "mmio_unimplemented")
        self.assertEqual(strict_trace["run"]["stop"]["step"], 2)
        self.assertEqual(strict_trace["run"]["stop"]["pc"], "0x50000006")
        self.assertIn("0x9a000080", strict_trace["run"]["stop"]["detail"])
        registers = strict_trace["unimplemented_mmio"]
        self.assertEqual(len(registers), 1)
        self.assertEqual(registers[0]["address"], "0x9a000080")
        self.assertEqual(registers[0]["direction"], "read")
        self.assertEqual(registers[0]["width"], 4)
        self.assertEqual(registers[0]["first_pc"], "0x50000006")
        self.assertEqual(strict_trace["mmio_accesses"][0]["status"], "unimplemented_mmio")
        self.assertEqual(strict_trace["osd_vsc_stubs"]["osd"]["accesses"], 0)
        self.assertEqual(strict_trace["steps"][-1]["mnemonic"], "mov_ld_a")

        permissive = run_code(code, max_steps=2, mmio_mode="permissive")
        p_trace = permissive.trace
        self.assertEqual(p_trace["run"]["stop"]["reason"], "step_limit")
        self.assertEqual(p_trace["run"]["registers"]["d0"], "0x00000000")
        self.assertEqual(len(p_trace["unimplemented_mmio"]), 1)
        self.assertEqual(p_trace["unimplemented_mmio"][0]["count"], 1)
        self.assertEqual(p_trace["mmio_hotspots"][0]["address"], "0x9a000080")

    def test_mmio_permissive_records_vsc_and_osd_stub_placeholders(self):
        code = (
            common.mov_imm32_a(0, 0x9C000004)
            + common.mov_imm8_d(0, 2)
            + common.mov_st_a_d(0, 0)
            + common.mov_imm32_a(0, 0x9C100000)
            + common.mov_ld_a_d(0, 0)
        )
        result = run_code(code, max_steps=5, mmio_mode="permissive")
        trace = result.trace
        self.assertEqual(trace["run"]["stop"]["reason"], "step_limit")
        stubs = trace["osd_vsc_stubs"]
        self.assertTrue(stubs["vsc"]["placeholder"])
        self.assertEqual(stubs["vsc"]["writes"], 1)
        self.assertTrue(stubs["osd"]["placeholder"])
        self.assertEqual(stubs["osd"]["reads"], 1)
        devices = [row["device"] for row in trace["mmio_accesses"]]
        self.assertEqual(devices, ["vsc", "osd"])

    def test_safe_step_limit_stops_self_loop(self):
        code = common.jmp_rel16(0)
        result = run_code(code, max_steps=5, mmio_mode="strict")
        trace = result.trace
        self.assertEqual(trace["run"]["stop"]["reason"], "step_limit")
        self.assertEqual(trace["run"]["attempted_steps"], 5)
        self.assertEqual(trace["run"]["executed_steps"], 5)
        self.assertEqual(len(trace["steps"]), 5)
        self.assertEqual(len({step["pc"] for step in trace["steps"]}), 1)
        self.assertIn("max_steps=5", trace["run"]["stop"]["detail"])

    def test_trace_text_contains_expected_sections(self):
        code = common.jmp_rel16(0)
        result = run_code(code, max_steps=2)
        text = result.to_text()
        for needle in ("EP5 1.8 offline emulator POC trace", "memory map:", "stop: reason=step_limit",
                       "unimplemented MMIO registers:", "stub vsc:", "stub osd:", "stack:"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
