from pathlib import Path
import os
import sys
import tempfile
import unittest
from tools.verify_plugin_core import verify


@unittest.skipUnless(sys.platform.startswith('linux'),'requires MN103 toolchain and host cc')
class PluginCoreTests(unittest.TestCase):
    def test_independent_modules_execute_ordered_core_lifecycle_at_two_addresses(self):
        with tempfile.TemporaryDirectory() as tmp:
            report=verify(Path(os.environ.get('EP5_CORE_REPORT_DIR',tmp)))
            self.assertEqual(len(report['cases']),64)
            self.assertEqual(len(report['malformed_cases']),25)
            self.assertFalse(report['installable'])
            self.assertFalse(report['physical_camera_test'])
            cases=report['cases']
            self.assertEqual({case['side'] for case in cases},{17,33})
            self.assertEqual(len({case['base'] for case in cases}),2)
            for side in (17,33):
                group={case['name']:case for case in cases if case['side']==side and case['base']=='0x22000000'}
                self.assertNotEqual(group['lut_then_mono']['output_sha256'],group['mono_then_lut']['output_sha256'])
