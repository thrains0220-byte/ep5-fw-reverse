"""Bounded execution of the stock E-P5 ART page assembly."""
import os
import shutil
import unittest
from pathlib import Path

from tools.validate_art_render_probe import run_probe

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / 'data/ep5-decoded/00_0100_402c0020.decoded.bin'


@unittest.skipUnless(IMAGE.exists() and (os.environ.get('CC') or shutil.which('cc'))
                     and shutil.which('git'),
                     'decoded firmware and native C toolchain required')
class ArtRenderProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = run_probe()

    def test_page_assembly_and_resource_rows(self):
        result = self.report
        self.assertEqual(result['result']['cases'], 19)
        self.assertTrue(result['result']['resource_rows_and_paging_verified'])
        self.assertEqual(result['result']['updates_per_case'], 3)
        self.assertTrue(result['result']['stack_and_callee_saved_preserved'])
        self.assertTrue(result['result']['modeled_services'])
        self.assertFalse(result['physical_camera_test'])

    def test_stock_gui_copies_page_payloads_before_notifying(self):
        result = self.report['result']
        self.assertTrue(result.get('stock_gui_transfer_executed'))
        self.assertTrue(result['copied_payloads_verified'])
        self.assertTrue(result['stock_listener_bits_verified'])
        self.assertTrue(result['lock_copy_notify_order_verified'])
        self.assertTrue(result['stock_notification_queue_verified'])
        self.assertTrue(result['stock_notification_dispatch_verified'])
        self.assertTrue(result['stock_observer_snapshot_verified'])
        self.assertTrue(result['stock_base_refresh_verified'])
        self.assertTrue(result['stock_observer_lifecycle_verified'])
        self.assertTrue(result['stock_target_prune_verified'])
        self.assertEqual(result['refresh_cases'], ['children_and_view', 'empty_children'])
        self.assertEqual(result['notification_code'], 0x1900)

    def test_service_rejects_invalid_requests_and_bounds_copy(self):
        self.assertIn('service_contract_cases', self.report['result'])
        self.assertEqual(self.report['result']['service_contract_cases'], [
            'exact', 'oversized', 'short', 'zero_length', 'null_payload',
            'invalid_id', 'lock_failure', 'no_manager', 'no_notify',
        ])

    def test_sd_refresh_hands_only_published_names_to_stock_text_layout(self):
        result = self.report['result']
        self.assertTrue(result['stock_text_borrows_label_during_draw'])
        self.assertEqual(result['text_cases'], ['direct_label', 'direct_max', 'locale_zero',
                         'locale_one', 'missing_resource', 'missing_font', 'alloc_failure', 'empty_label',
                         'resource_card_label', 'art_row_label'])
        self.assertEqual(result['sd_display_cases'], ['first_card', 'replacement', 'bad_crc', 'closed'])

    def test_route_a_page_adapter_is_consumed_by_the_stock_assembly(self):
        page = self.report['result']['ui_page']
        self.assertEqual(page['cases'], 15)
        self.assertEqual(page['rows'], 55)
        self.assertEqual(page['published'], 15)
        self.assertEqual(page['labels_laid_out'], 15)
        self.assertTrue(page['empty_page_payload_zeroed'])
        self.assertTrue(page['records_copied_from_stock_template'])
        self.assertTrue(page['stock_payload_byte_identical'])
        self.assertEqual(page['published_slot'], 58)
        self.assertEqual(page['rejected_shapes'], ['too_many_rows', 'cursor_out_of_range',
                                                    'no_records_address', 'closed_page'])

    def test_route_a_record_contract_is_only_partially_proven(self):
        page = self.report['result']['ui_page']
        # A fabricated zero row record still assembles the predicted page...
        self.assertTrue(page['zero_record_assembles'])
        # ...but the rest of the record is consumed: both experiments diverge.
        self.assertTrue(page['unexplained_bytes_change_control_flow'])
        self.assertTrue(page['stock_record_with_foreign_ids_diverges'])
        self.assertTrue(page['record_read_offsets'])

    def test_stock_by_id_entry_draws_our_label_from_the_ram_text_table(self):
        result = self.report['result']
        # W16: the stock ART record's +6 resource id is resolved through the RAM
        # text table (bank selector 0x602b7730, bank table 0x602be06c, per-bank
        # pointer table) to a UTF-16 string in the delivered UI window, and the
        # stock by-id entry 0x7ea1b100 then lays out our own characters.
        self.assertIn('resource_card_label', result['text_cases'])
        self.assertTrue(result['stock_text_borrows_label_during_draw'])
        # W17: the id is read from the stock ART page payload in update slot 58.
        self.assertIn('art_row_label', result['text_cases'])
        self.assertTrue(result['art_row_id_from_slot58'])
        self.assertEqual(result['art_row_id'], 202)

    def test_stock_read_copies_existing_payload_and_preserves_tail(self):
        self.assertIn('read_contract_cases', self.report['result'])
        self.assertEqual(self.report['result']['read_contract_cases'], [
            'exact', 'oversized', 'short', 'zero_length', 'null_payload',
            'invalid_id', 'lock_failure', 'no_manager',
        ])
