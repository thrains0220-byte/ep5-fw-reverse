"""W17: the ART row id -> stock text entry edge is bound to exact bytes."""
import unittest

from tools.inspect_art_row_text_edge import inspect


class ArtRowTextEdgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.edge = inspect()

    def test_by_id_entry_has_exactly_eleven_direct_callers(self):
        self.assertEqual(self.edge['by_id_call_sites'], [
            '0x7ea1a854', '0x7ea43ce5', '0x7ea43db6', '0x7ea45c79', '0x7ea45d3d',
            '0x7ea4e008', '0x7ea4e0d9', '0x7ea50785', '0x7ea50858', '0x7ea517fe',
            '0x7ea518c4'])

    def test_art_view_reads_slot_58_and_feeds_row_ids(self):
        edge = self.edge['art_row_edge']
        self.assertEqual(edge['slot'], 58)
        self.assertEqual(edge['slot_bytes'], 188)
        self.assertEqual(edge['slot_read_by_view_at'], '0x7eaa0c9a')
        self.assertEqual(edge['row_id_setter_at'], '0x7eb0c000')
        self.assertTrue(edge['row_populate_resolves_eagerly'])

    def test_row_renderer_gates_on_kind_byte_105(self):
        edge = self.edge['art_row_edge']
        self.assertEqual(edge['row_renderer_at'], '0x7ea45a5c')
        self.assertEqual(edge['kind_byte_offset'], 105)
        self.assertEqual(edge['by_id_id_field_offset'], 134)
        self.assertIn('not in', edge['by_id_branch'])
        self.assertIn('in', edge['direct_branch'])

    def test_refresh_and_row_render_share_a_method_table(self):
        addresses = [item['address'] for item in self.edge['proof']]
        self.assertIn('0x7ec87ec0', addresses)
        self.assertEqual(self.edge['art_row_edge']['refresh_at'], '0x7ea16b2a')
        self.assertEqual(self.edge['art_row_edge']['dispatcher_at'], '0x7ea3d436')

    def test_edge_is_static_only_and_keeps_unproven_items_visible(self):
        self.assertFalse(self.edge['physical_camera_test'])
        self.assertFalse(self.edge['firmware_executed'])
        self.assertEqual(len(self.edge['unproven']), 3)


if __name__ == '__main__':
    unittest.main()
