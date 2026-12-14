"""Model probe: does real Disp_LayerCustom ever read a caller-supplied buffer?"""
import os
import shutil
import unittest
from pathlib import Path

from tools.validate_surface_probe import run_probe

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"


@unittest.skipUnless(IMAGE.exists() and (os.environ.get("CC") or shutil.which("cc"))
                     and shutil.which("git"),
                     "decoded firmware and native C toolchain required")
class SurfaceProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run_probe()["result"]

    def test_both_stock_branches_return_with_the_frame_and_callee_saved_registers(self):
        self.assertEqual(self.result["frame"], 80)
        self.assertEqual(self.result["disp_layer_custom"], "0x7e34e5ee")
        self.assertTrue(self.result["state0"]["trace_post"])
        self.assertEqual(self.result["state0"]["trace_d1"], 6)
        self.assertEqual(self.result["state0"]["trace_api_string"], "0x7e4b662a")
        self.assertTrue(self.result["state1"]["op_post"])
        self.assertEqual(self.result["state1"]["op_code"], 35)
        self.assertEqual(self.result["state1"]["op_arg"], 16)

    def test_the_marshaled_request_is_a_global_scratch_record_not_a_stack_frame(self):
        self.assertEqual(self.result["state0"]["marshaled_global"], "0x605d727c")
        self.assertEqual(self.result["state0"]["scratch_index_after"], 1)
        self.assertEqual(self.result["state1"]["payload_marshaled"], "0x605d727c")
        block = self.result["marshaled_block_40_state0"]
        self.assertEqual(block[0], "10001100")   # bg pointer
        self.assertEqual(block[1], "10001300")   # img1_info pointer
        self.assertEqual(block[8], "ffffffff")   # osd_mixorder
        self.assertEqual(block[9], "000000ff")   # color_range

    def test_the_op_branch_copies_the_layer_record_into_the_316_byte_block(self):
        result = self.result
        self.assertEqual(result["state1_rect_storage_316"],
                         ["00f00140", "00f00140", "00000000", "00f00140", "00000000"])
        copy = result["state1_layer_copy"]
        self.assertEqual(copy[0], "605d6d8c")    # from_area -> the block's rect storage
        self.assertEqual(copy[4], "605d6d9c")
        self.assertTrue(result["state1_layer_copy_holds_address_trans"])
        self.assertEqual(copy[5], "10002000")    # the canary that was handed in

    def test_a_caller_buffer_is_carried_as_data_and_never_read(self):
        self.assertEqual(self.result["state0"]["canary_reads"], 0)
        self.assertEqual(self.result["state1"]["canary_reads"], 0)
        self.assertFalse(self.result["pixel_path_in_executed_code"])
        self.assertEqual(self.result["writes_outside_frame_and_scratch_blocks"], 0)
        self.assertEqual(self.result["state0"]["out_of_frame_writes"], 0)
        self.assertEqual(self.result["state1"]["out_of_frame_writes"], 0)

    def test_negative_control_and_scope(self):
        self.assertTrue(self.result["bad_layer_pointer_aborts"])
        self.assertTrue(self.result["helper_0x7e34e1a1_real"])
        self.assertEqual(self.result["display_services_stubbed"],
                         ["0x7e354e62", "0x7e35477f", "0x7e354852"])
        self.assertFalse(self.result["physical_camera_test"])


if __name__ == "__main__":
    unittest.main()
