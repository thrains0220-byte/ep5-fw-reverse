import sys
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from ep5emu.devices import IntcBank, IscDevice, Regs98e, Regs988, Regs989, Regs9aa  # noqa: E402


class DeviceModelTests(unittest.TestCase):
    def test_9aa_engine_handshake_trigger_done_w1c_and_fifo(self):
        dev = Regs9aa()
        pc = 0x7E101523
        # Status bit0 is clear before any start trigger (not a constant 1).
        self.assertEqual(dev.read(0x9AA00004, 4, pc), 0)
        # FIFO-style data port records command words.
        for value in (0x510, 0, 0x12345678, 0x203FF800, 0xFF, 0):
            dev.write(0x9AA00028, 4, value, 0x7E10150A)
        # Start trigger raises done bit0; W1C clears it.
        dev.write(0x9AA00024, 4, 2, 0x7E101522)
        self.assertEqual(dev.read(0x9AA00004, 4, pc), 1)
        dev.write(0x9AA00004, 4, 3, 0x7E10152F)
        self.assertEqual(dev.read(0x9AA00004, 4, pc), 0)
        # A zero trigger does not set done.
        dev.write(0x9AA00024, 4, 0, 0x7E101522)
        self.assertEqual(dev.read(0x9AA00004, 4, pc), 0)
        # Trigger value 1 also completes.
        dev.write(0x9AA00024, 4, 1, 0x7E101522)
        self.assertEqual(dev.read(0x9AA00004, 4, pc), 1)
        snap = dev.snapshot()
        self.assertEqual(snap["handshake"]["triggers"], 3)
        self.assertEqual(snap["handshake"]["status_sets"], 2)
        self.assertEqual(snap["handshake"]["status_clear_writes"], 1)
        self.assertEqual(snap["handshake"]["status_clear_bits"], 1)
        self.assertEqual(snap["handshake"]["fifo_writes"], 6)
        self.assertEqual(snap["handshake"]["fifo_last_words"], ["0x00000510", "0x00000000",
                                                                "0x12345678", "0x203ff800",
                                                                "0x000000ff", "0x00000000"])
        self.assertEqual(snap["registers"]["0x9aa0002c"], "0x00000000")

    def test_98e_register_60_and_self_clearing_command_a4(self):
        dev = Regs98e()
        pc = 0x7E101107
        self.assertEqual(dev.read(0x98E00060, 4, pc), 0)
        dev.write(0x98E00060, 4, 0xFFEE, 0x7E14AC74)
        self.assertEqual(dev.read(0x98E00060, 4, 0x7E14AEF1), 0xFFEE)
        dev.write(0x98E000A4, 4, 0x20040001, 0x7E14AC74)
        self.assertEqual(dev.read(0x98E000A4, 4, pc), 0)
        snap = dev.snapshot()
        self.assertEqual(snap["command_writes"], 1)
        self.assertEqual(snap["registers"]["0x98e00060"], "0x0000ffee")

    def test_988_register_d4_and_other_evidenced_words(self):
        dev = Regs988()
        pc = 0x402C05B8
        self.assertEqual(dev.read(0x988000D4, 4, pc), 0)
        dev.write(0x988000D4, 4, 0x10, 0x402C05BC)
        self.assertEqual(dev.read(0x988000D4, 4, pc), 0x10)
        dev.write(0x988000E0, 4, 0x10, 0x402C05BC)
        self.assertEqual(dev.read(0x988000E0, 4, pc), 0x10)
        snap = dev.snapshot()
        self.assertEqual(snap["registers"]["0x988000d4"], "0x00000010")
        self.assertFalse(snap["placeholder"])

    def test_989_timer_counter_advances_with_steps(self):
        dev = Regs989()
        self.assertEqual(dev.read(0x98900074, 4, 0x7E106356), 0x3FFFFFFF)
        dev.advance(5)
        counter = dev.read(0x98900074, 4, 0x7E106356)
        self.assertEqual(counter, 0x3FFFFFFF - 5)
        self.assertEqual((0x3FFFFFFF - counter) & 0xFFFFFFFF, 5)  # clock = reload - counter
        snap = dev.snapshot()
        self.assertEqual(snap["timer"]["elapsed_count"], 5)
        # Other observed timer registers persist.
        dev.write(0x98900028, 4, 0xA1, 0x7E10637C)
        self.assertEqual(dev.read(0x98900028, 4, 0x7E10637C), 0xA1)

    def test_isc_semaphore_bytes_persist(self):
        dev = IscDevice()
        self.assertEqual(dev.read(0x8FE00000, 1, 0x7E112C32), 0)
        self.assertTrue(dev.write(0x8FE00000, 1, 2, 0x7E112C32))
        self.assertEqual(dev.read(0x8FE00000, 1, 0x7E112C3F), 2)
        self.assertTrue(dev.write(0x8FE00000, 1, 0, 0x7E112C3F))
        self.assertEqual(dev.read(0x8FE00000, 1, 0x7E112C3F), 0)
        dev.write(0x8FE00004, 1, 1, 0x7E1386FD)
        self.assertEqual(dev.read(0x8FE00004, 1, 0x7E1386FD), 1)
        self.assertFalse(dev.snapshot()["placeholder"])

    def test_intc_banks_store_observed_registers_without_irq_delivery(self):
        bank = IntcBank("intc-992", 0x99200000)
        bank.write(0x992001F0, 4, 0x40, 0x7E101363)
        bank.write(0x99200314, 4, 1, 0x7E106A10)
        self.assertEqual(bank.read(0x992001F0, 4, 0x7E101363), 0x40)
        self.assertEqual(bank.read(0x99200314, 4, 0x7E106A10), 1)
        snap = bank.snapshot()
        self.assertEqual(snap["write_count"], 2)
        self.assertFalse(snap["interrupt_delivery"])


if __name__ == "__main__":
    unittest.main()
