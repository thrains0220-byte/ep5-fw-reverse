"""Static inventory of the stock display-layer contract (W15 route B)."""
import unittest
from pathlib import Path

from tools.inspect_surface_route_b import CHOSEN_CALLER, inventory

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"


@unittest.skipUnless(IMAGE.exists(), "decoded firmware image required")
class SurfaceRouteBTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = inventory()

    def test_every_stock_caller_uses_the_same_80_byte_frame(self):
        layer = self.report["layer_custom"]
        self.assertEqual(layer["caller_count"], 7)
        self.assertEqual(layer["caller_frame_bytes"], 80)
        sites = [row["site"] for row in layer["callers"]]
        self.assertEqual(sites, ["0x7e650246", "0x7e662e3b", "0x7e704170",
                                 "0x7e7bf63a", "0x7e7c7319", "0x7e7d687f",
                                 "0x7e875824"])
        for row in layer["callers"]:
            self.assertEqual(row["opcode"], "0xdd")
            self.assertEqual(row["registers"], "0xf0")
            self.assertEqual(row["frame"], 80)

    def test_request_scratch_is_a_four_slot_ring_owned_by_one_helper(self):
        scratch = self.report["request_scratch"]
        self.assertEqual(scratch["index_global"], "0x602ac82c")
        self.assertEqual(len(scratch["index_refs"]), 5)
        self.assertTrue(all(ref.startswith("0x7e34e1") for ref in scratch["index_refs"]))
        blocks = {row["base"]: row for row in scratch["blocks"]}
        self.assertEqual(blocks["0x605d6d8c"]["stride"], 316)
        self.assertEqual(blocks["0x605d727c"]["stride"], 40)
        for row in scratch["blocks"]:
            self.assertEqual(row["slots"], 4)
            self.assertEqual(len(row["refs"]), 1, "only the helper may name a request block")
            self.assertTrue(row["refs"][0].startswith("0x7e34e1"))

    def test_posts_go_to_a_trace_ring_and_a_forty_eight_byte_op_ring(self):
        posts = self.report["post_targets"]
        trace = posts["trace_ring"]
        self.assertEqual((trace["stride"], trace["slots"]), (24, 128))
        self.assertEqual(trace["base"], "0x605d9c74")
        self.assertEqual(len(trace["refs"]), 3)
        op = posts["op_ring"]
        self.assertEqual((op["stride"], op["slots"]), (48, 128))
        self.assertEqual(op["base"], "0x605d84a4")
        self.assertGreaterEqual(len(op["refs"]), 5)
        self.assertTrue(all(ref.startswith("0x7e3547") or ref.startswith("0x7e3548") or
                            ref.startswith("0x7e3549") or ref.startswith("0x7e354a")
                            for ref in op["refs"]))

    def test_op_codes_dispatch_to_nine_stock_handlers_and_op_35_only_sets_a_flag(self):
        dispatch = self.report["post_targets"]["op_dispatch"]
        self.assertEqual(dispatch["handler_count"], 36)
        self.assertEqual(dispatch["op35_handler"], "0x7e3658f5")
        self.assertEqual(dispatch["op35_handler"], dispatch["default_handler"])
        self.assertEqual(dispatch["distinct_handlers"], [
            "0x7e35b733", "0x7e35b754", "0x7e35b775", "0x7e35d071",
            "0x7e361151", "0x7e361500", "0x7e361c2f", "0x7e361c62",
            "0x7e36519d",
        ])
        facts = {row["address"]: row for row in self.report["verified_facts"]}
        self.assertEqual(facts[0x7E3658F5]["bytes"], "8001fc8318e25d60de00")

    def test_chosen_caller_passes_a_zero_address_trans_layer(self):
        chosen = self.report["chosen_caller"]
        self.assertEqual(chosen["site"], f"0x{CHOSEN_CALLER:08x}")
        self.assertEqual(chosen["layer_slot"], "param+4 = img1_info")
        self.assertEqual(chosen["layer_type"], 0)
        self.assertEqual(chosen["address_trans"], [0, 0])
        self.assertEqual(chosen["address_trans_stores_in_window"], [])
        self.assertEqual(chosen["osd_mixorder"], "0xffffffff")
        self.assertEqual((chosen["osd_blink_cycle"], chosen["color_range"]), (255, 255))

    def test_verdict_records_what_is_missing_rather_than_guessing(self):
        verdict = self.report["verdict"]
        self.assertEqual(verdict["stock_callers_supplying_a_buffer"], 0)
        for key in ("pixel_buffer_address_proven", "pixel_format_and_stride_proven",
                    "cache_or_dma_owner_proven"):
            self.assertFalse(verdict[key], key)
        self.assertFalse(self.report["camera_accessed"])
        self.assertFalse(self.report["firmware_created"])


if __name__ == "__main__":
    unittest.main()
