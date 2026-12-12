from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.verify_rec_queue import MAIN, MAIN_SHA256, REVISION, SOURCE, verify


class RecQueueTests(unittest.TestCase):
    def test_rejects_a_different_image_before_execution(self):
        with TemporaryDirectory() as tmp:
            image = Path(tmp) / "other.bin"
            image.write_bytes(b"different firmware")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                verify(image)

    @unittest.skipUnless(MAIN.exists(), "requires exact locally decoded E-P5 1.8 MAIN")
    def test_cpu0_initializes_the_b3_message_buffer_from_rom(self):
        report = verify()
        self.assertEqual(report["main_sha256"], MAIN_SHA256)
        self.assertEqual(report["cpu_revision"], REVISION)
        self.assertEqual(report["sources_sha256"]["tests/native_rec_queue_probe.c"],
                         sha256(SOURCE.read_bytes()).hexdigest())
        self.assertEqual((report["queue_id"], report["queue_name"]), (0xB3, "REC_ART_POST"))
        self.assertEqual(report["descriptor_words"], [0xB3, 0, 16, 20, 0])
        cpu = report["cpu_results"]
        self.assertEqual((cpu["initialized_rows"], cpu["modeled_allocations"]), (238, 226))
        self.assertEqual(cpu["b3_control"], 0xA089184C)
        self.assertEqual(cpu["b3_maximum_message_bytes"], 16)
        self.assertEqual((cpu["b3_ring_bytes"], cpu["b3_allocator_request_bytes"],
                          cpu["b3_initial_free_bytes"], cpu["b3_initial_item_count"]),
                         (20, 20, 20, 0))
        self.assertFalse(report["physical_camera_test"])
