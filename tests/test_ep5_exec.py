import unittest

from tools.verify_ep5_exec import audit


class PlatformModelEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.native = dict(physical_camera_test=False, cpu_source_revision='model-a', main_sha256='factory',
                           boot=dict(covers_module=True, bytes=64),
                           art_cache=dict(irq_mask_and_call_frame_restored=True, words_read=[2, 2], busy_reads=1))
        self.plugins = dict(physical_camera_test=False, installable=False, cpu_revision='model-a',
                            cases=[dict(name='sync_failure', side=side, base=base, plugin_starts=0,
                                        plugin_stops=0, remaining_effects=0, modified=0, claims=0, submits=0,
                                        discards=0) for base in ('a', 'b') for side in (17, 33)])

    def test_observed_counts_carry_through_without_a_hardware_claim(self):
        report = audit(self.native, self.plugins)
        self.assertIs(report['physical_camera_test'], False)
        self.assertEqual(report['cache_helper']['simulated_bank_word_reads'], [2, 2])
        self.assertEqual(report['plugin_sync_failure']['matched_cases'], 4)

    def test_duplicating_a_case_cannot_replace_a_missing_combination(self):
        self.plugins['cases'][3] = self.plugins['cases'][2]
        with self.assertRaisesRegex(ValueError, 'coverage'):
            audit(self.native, self.plugins)

    def test_frame_claim_on_sync_failure_invalidates_evidence(self):
        self.plugins['cases'][1]['claims'] = 1
        with self.assertRaisesRegex(ValueError, 'changed'):
            audit(self.native, self.plugins)

    def test_cannot_promote_or_mix_model_traces(self):
        self.plugins['physical_camera_test'] = True
        with self.assertRaisesRegex(ValueError, 'model-only'):
            audit(self.native, self.plugins)
        self.plugins.update(physical_camera_test=False, cpu_revision='model-b')
        with self.assertRaisesRegex(ValueError, 'revisions'):
            audit(self.native, self.plugins)
