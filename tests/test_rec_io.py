from hashlib import sha256
import unittest

from tools.verify_rec_io import ASSEMBLY, MAIN, MAIN_SHA256, REVISION, verify


@unittest.skipUnless(MAIN.exists(), "requires exact locally decoded E-P5 1.8 MAIN")
class RecIoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = verify()

    def test_native_b3_receive_preserves_count_call_frame_and_buffers(self):
        self.assertEqual(self.report["main_sha256"], MAIN_SHA256)
        self.assertEqual(self.report["cpu_revision"], REVISION)
        self.assertEqual(self.report["sources_sha256"]["firmware/core/ep5_rec_io.S"],
                         sha256(ASSEMBLY.read_bytes()).hexdigest())
        self.assertEqual(self.report["original_local_route"], "0x7e117c7c")
        cases = self.report["receive"]
        self.assertEqual([row["return_count"] for row in cases], [12, 16, 11, 12, 16, 12, 12, 16])
        self.assertTrue(any(row["ring_start"] + 4 > 20 for row in cases))
        self.assertTrue(any(row["ring_start"] + 4 + row["bytes"] > 20 for row in cases))
        for case in cases:
            self.assertEqual(case["bytes"], case["return_count"])
            self.assertTrue(all(case[key] for key in ("callee_saved", "stack_restored",
                                                       "sentinels_intact")))

    def test_stock_send_rejects_oversize_before_writing_the_ring(self):
        self.assertEqual(self.report["rejected_send"],
                         [{"kind": "rejected_send", "bytes": 17, "send_status": -17}])

    def test_stock_rec_image_delay_yields_and_resumes_on_tick(self):
        self.assertEqual([(row["argument"], row["ticks_before_ready"], row["return_status"])
                          for row in self.report["delay"]], [(0, 1, 0), (1, 2, 0), (3, 4, 0)])
        self.assertFalse(self.report["physical_camera_test"])
