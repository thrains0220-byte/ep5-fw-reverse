from pathlib import Path
import unittest

from tools.image_probe import run_image_probe, run_art_handoff, run_primary_jpeg

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"


@unittest.skipUnless(IMAGE.exists(), "requires exact stock E-P5 main")
class ImageProbeTests(unittest.TestCase):
    def test_primary_jpeg_source_selection(self):
        report = run_primary_jpeg(IMAGE)
        self.assertFalse(report["physical_camera_test"])
        self.assertEqual(report["source_evidence"]["lookup_calls"],
                         {path: ["0x7e26b511", "0x7e23d708"] for path in
                          ("direct", "conversion", "orf", "raw_edit")})
        converted = report["raw_edit_conversion"]
        self.assertEqual((converted["source"], converted["destination"]), (0x12000000, 0x14000000))
        self.assertEqual(converted["input_geometry"], [4640, 4624, 3472])
        self.assertEqual(converted["output_geometry"], [4608, 3456])
        cases = {(c["ucExpose"], c["ucType"], c["shSv"], c["geometry_row"]): c for c in report["cases"]}
        positive = [(0, 0, 2305, 0), (96, 0, 1537, 0)]
        direct = [(0, 0, 2304, 0), (96, 0, 1536, 0), (74, 0, 2305, 0), (0, 64, 2305, 0)]
        self.assertEqual(len(cases), 7)
        for key in positive:
            case = cases[key]
            self.assertTrue(case["intermediate_branch"])
            self.assertEqual(case["output_geometry"], [4608, 3456])
            self.assertEqual(case["driver_input_geometry"], [4608, 4608, 3456])
            self.assertEqual(case["requested_bytes"], 4608 * 3456 * 2)
            self.assertGreater(case["conversion_output"], 0)
            self.assertEqual(case["driver_source"], case["conversion_output"])
            self.assertEqual(case["release_after_jpeg_return"], case["conversion_output"])
            self.assertEqual(case["release_after_conversion_error"], case["conversion_output"])
            self.assertNotEqual(case["driver_source"], 0x12000000)
        self.assertNotEqual(cases[positive[0]]["driver_source"], cases[positive[1]]["driver_source"])
        for key in direct:
            case = cases[key]
            self.assertFalse(case["intermediate_branch"])
            self.assertIsNone(case["requested_bytes"])
            self.assertIsNone(case["conversion_output"])
            self.assertEqual(case["driver_source"], 0x12000000)
            self.assertEqual(case["output_geometry"], [4608, 3456])
            self.assertEqual(case["driver_input_geometry"], [4640, 4624, 3472])
        empty = cases[0, 0, 2305, 1]
        self.assertTrue(empty["intermediate_branch"])
        self.assertEqual(empty["requested_bytes"], 0)
        self.assertIsNone(empty["driver_source"])
        self.assertIsNone(empty["driver_input_geometry"])

    def test_original_art_to_jpeg_handoff_and_frames(self):
        report = run_art_handoff(IMAGE)
        self.assertFalse(report['physical_camera_test'])
        cases = report['cases']
        expected = {
            'art-full': ([4608, 3456, 4608, 3456], 0),
            'art-small': ([640, 480, 640, 480], 1),
            'art-crop': ([4608, 3456, 4608, 3072], 0),
            'art-full-intermediate': ([4608, 3456, 4608, 3456], 1),
        }
        self.assertEqual([case['name'] for case in cases], list(expected))
        for case in cases:
            geometry, picture_mode = expected[case['name']]
            self.assertEqual(case['geometry_u16'], geometry)
            self.assertEqual(case['buffer_address'], 0x12000000)
            self.assertEqual(case['request_words'][7], 0x20000000)
            self.assertEqual(case['picture_mode'], picture_mode)
            self.assertEqual(case['request_words'][9] & 2, 2 if picture_mode else 0)
            self.assertTrue(case['registers_and_stack_preserved'])
            self.assertEqual(case['codec_calls'], 1)
            self.assertEqual(case['native_result'], 0x1234)
            if picture_mode:
                self.assertEqual(case['codec_layout'], dict(route='intermediate_geometry'))
            else:
                width, height, active_width, active_height = geometry
                self.assertEqual(case['codec_layout'], dict(
                    route='direct_geometry', source=0x12000000, driver_entry='0x7e208630',
                    geometry_u16=[width, width, height, 0, active_width, active_height, width // 2, height // 2],
                    output_geometry_u16=[active_width, active_height]))
        self.assertIn('actual image production', report['not_tested'])
        self.assertEqual(report['jpeg_completion'], {
            'jpeg-success': dict(status=0, starts=1, waits=1, aborts=0, cleanups=1, locks=1, unlocks=1),
            'jpeg-status-error': dict(status=0x1234, starts=1, waits=1, aborts=0, cleanups=1, locks=1, unlocks=1),
            'jpeg-wait-error': dict(status=0xfffe, starts=1, waits=1, aborts=1, cleanups=1, locks=1, unlocks=1),
            'jpeg-setup-error': dict(status=0x9a07, starts=0, waits=0, aborts=0, cleanups=0, locks=1, unlocks=1),
        })

    def test_original_descriptor_reader_and_vendor_frame(self):
        report = run_image_probe(IMAGE)
        self.assertFalse(report["physical_camera_test"])
        self.assertEqual(report["entry"], "0x7e40fba4")
        self.assertEqual(report["frame"], {"register_mask": 32, "bytes": 8})
        self.assertTrue(report["registers_and_stack_preserved"])
        labels = [entry["label"] for entry in report["fields"]]
        self.assertEqual(labels[:6], ["pAddress", "pAddressC", "usDataFormat", "usMemHw", "usUseHw", "usUseVw"])
        self.assertEqual([e["offset"] for e in report["fields"]], [0, 4, *range(8, 28, 2), 28])
        self.assertEqual([e["value"] for e in report["fields"]],
                         [0x12345678, 0x87654321, *range(0x310, 0x31a), 0xabcdef01])


if __name__ == "__main__":
    unittest.main()
