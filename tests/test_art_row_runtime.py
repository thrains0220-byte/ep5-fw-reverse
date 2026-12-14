"""W18: the two runtime facts around the ART row text edge are bound to bytes."""
import unittest

from tools.inspect_art_row_runtime import inspect, literal_hits, ROW_CTOR, ROW_KIND, TABLE_GROUP, CLASS_VTABLE

ROOT_IMAGES = None


class ArtRowRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = inspect()

    def test_method_table_has_no_runtime_writer(self):
        table = self.facts['method_table']
        self.assertIsNone(table['runtime_writer'])
        self.assertTrue(table['rom_static'])
        self.assertTrue(table['outside_boot_copy'])
        self.assertEqual(table['literal_occurrences_in_decoded_images'], 0)

    def test_table_group_is_a_slot_group_of_the_class_vtable(self):
        table = self.facts['method_table']
        self.assertEqual(table['table_group'], f'0x{TABLE_GROUP:08x}')
        self.assertEqual(table['class_vtable_base'], f'0x{CLASS_VTABLE:08x}')
        self.assertEqual(table['class_vtable_slot'], '0x2f4')
        self.assertEqual(table['class_type'], '0x0101')

    def test_runtime_base_store_set_contains_the_class_and_not_the_group(self):
        proof = [item for item in self.facts['proof']
                 if 'runtime_vtable_base_stores' in item][0]
        self.assertTrue(proof['contains_class_vtable'])
        self.assertFalse(proof['contains_table_group'])
        self.assertGreater(proof['distinct_bases'], 40)

    def test_row_kind_is_never_written_by_the_art_path(self):
        kind = self.facts['row_kind']
        self.assertEqual(kind['kind_offset'], ROW_KIND)
        self.assertFalse(kind['statically_pinned'])
        self.assertFalse(kind['written_by_constructor'])
        self.assertFalse(kind['written_by_row_copy'])
        self.assertFalse(kind['direct_store_in_art_range'])
        self.assertTrue(kind['both_branches_live'])

    def test_both_branches_take_the_same_resolved_text_pointer(self):
        kind = self.facts['row_kind']
        self.assertEqual(kind['shared_resolver'], '0x7ea238e1')
        self.assertEqual(kind['by_id_entry'], '0x7ea1b100')
        self.assertEqual(kind['direct_entry'], '0x7ea1bd84')

    def test_row_constructor_really_skips_the_kind_byte(self):
        field_set = self.facts['proof']
        entry = [item for item in field_set if 'row_constructor_fields' in item][0]
        self.assertNotIn(ROW_KIND, entry['row_constructor_fields'])
        self.assertIn(4, entry['row_constructor_fields'])
        self.assertIn(128, entry['row_constructor_fields'])

    def test_no_literal_names_the_table_group_in_any_image(self):
        from pathlib import Path
        images = sorted((Path(__file__).resolve().parents[1] / 'data/ep5-decoded').glob('*.decoded.bin'))
        hits = literal_hits(images, TABLE_GROUP)
        self.assertEqual(len(hits), 4)
        self.assertEqual(sum(len(v) for v in hits.values()), 0)

    def test_evidence_stays_static(self):
        self.assertFalse(self.facts['physical_camera_test'])
        self.assertFalse(self.facts['firmware_executed'])


if __name__ == '__main__':
    unittest.main()
