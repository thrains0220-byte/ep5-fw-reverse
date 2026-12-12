import unittest

from tools.audit_capture_surface import MAIN, PHOTO, cpu_results, photograph


@unittest.skipUnless(MAIN.exists(), "requires exact original E-P5 MAIN")
class CaptureSurfaceTests(unittest.TestCase):
    def test_original_border_writer_and_separate_input_stride_builder(self):
        native = cpu_results()
        self.assertEqual([case["32bit_store_count"] for case in native["thumbnails"]],
                         [960, 2400, 2400, 720])
        self.assertEqual([case["row_bytes"] for case in native["input_strides"]],
                         [320, 1280, 4608, 9216])
        self.assertEqual(native["full_size_descriptor"], dict(
            source=0x12000000, job=19, memory_pixel_width=4608, used_height=3456))
        self.assertEqual(native["initialized_data_copy"]["bytes"], 115684)
        self.assertEqual(native["initialized_data_copy"]["destination"], 0xa02a9b40)
        self.assertEqual(native["genuine_full_preset"]["input_configuration"], 4)
        self.assertEqual(native["genuine_full_preset"]["row_bytes"], 9216)
        self.assertGreater(native["genuine_full_preset"]["initialized_data_reads"], 0)
        bridge = native["colour_input_comparison"]
        colours = {tuple(row["rgb"]): row["pair_bytes_hex"] for row in bridge["source_pixels"]}
        self.assertEqual(colours, {(255, 0, 0): "4c544cff", (0, 0, 255): "1dff1d6b",
                                   (0, 255, 0): "952b9515", (0, 0, 0): "00800080",
                                   (255, 255, 255): "ff80ff80"})
        still, movie = bridge["inputs"]["still"], bridge["inputs"]["movie"]
        for record, expected in ((still, (19, 4608, 3456, 9216)), (movie, (21, 32, 64, 64))):
            self.assertEqual(tuple(record[key] for key in ("job", "memory_width", "used_height", "row_bytes")),
                             expected)
            self.assertEqual(record["input_format"], 4)
            self.assertEqual(len(record["input_words_le"]), 36)
            self.assertEqual(record["input_words_le"][140//4], int(not record["descriptor_flags_84"] & (1 << 28)))
        self.assertNotEqual(still["source"], movie["source"])
        self.assertEqual(bridge["input_word_differences"], [
            dict(offset=84, still=9216, movie=64), dict(offset=140, still=1, movie=0)])
        for block in bridge["snapshots"].values():
            self.assertNotEqual(block["still_sha256"], block["movie_sha256"])
            self.assertTrue(block["differences"])
        driver = bridge["snapshots"]["driver"]
        self.assertEqual((driver["bytes"], driver["value_bytes"]), (8760, 4))
        self.assertEqual([dict(row, offset=row["offset"]-3040) for row in driver["differences"]
                          if 3040 <= row["offset"] < 3184], bridge["input_word_differences"])

    @unittest.skipUnless(PHOTO.exists(), "requires archived camera JPEG")
    def test_archived_jpeg_and_its_thumbnail_have_independent_sampling_metadata(self):
        data = photograph(PHOTO)
        self.assertEqual(data["model"], "E-P5")
        self.assertEqual(data["main"]["size"], [4608, 3456])
        self.assertEqual(data["thumbnail"]["size"], [160, 120])
        for name in ("main", "thumbnail"):
            self.assertEqual(data[name]["components_id_h_v"], [[1, 2, 1], [2, 1, 1], [3, 1, 1]])
        self.assertEqual(data["main_ifd_ycbcr_positioning"], 2)
        self.assertIsNone(data["thumbnail_ifd_ycbcr_positioning"])
