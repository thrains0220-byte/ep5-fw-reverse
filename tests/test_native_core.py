import hashlib
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest

from tools.verify_native_core import verify,ROOT,X


@unittest.skipUnless(sys.platform.startswith('linux') and (X/'mn10300-elf-gcc').exists(),
                     'run with the local Linux MN103 toolchain (WSL on Windows)')
class NativeCoreIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.tmp.cleanup)
        cls.report=verify(Path(cls.tmp.name)/'integration')
        cls.cases={row['scenario']:row for row in cls.report['cases']}

    def test_core_missing_and_bad_crc_never_publish(self):
        for scenario,closes in ((1,0),(2,1)):
            self.assertTrue(self.cases[scenario]['bootstrap_rejected'])
            self.assertEqual(self.cases[scenario]['opens'],1)
            self.assertEqual(self.cases[scenario]['closes'],closes)

    def test_probe_assertions_fail_closed_outside_cpu_slices(self):
        runner=Path(self.tmp.name)/'integration/cpu/native-core-integration-probe'
        result=subprocess.run([str(runner),*(['unused']*6),'8',*(['unused']*3)],capture_output=True,timeout=5)
        self.assertEqual(result.returncode,1)
        self.assertFalse(result.stdout)
        self.assertIn(b'native integration assertion',result.stderr)

    def test_real_send_wait_epilogue_and_caller_preserve_lifetimes(self):
        for scenario in (3,4,5,6):
            row=self.cases[scenario]
            self.assertEqual(row['first_wire'],0x80000001)
            self.assertEqual(row['last_wire'],0x80000002)
            self.assertEqual(row['opens'],row['closes'])
            self.assertEqual(row['exec_sync_calls'],3)
            self.assertEqual(row['sends'],2)
            self.assertEqual(row['codecs'],0)
            self.assertGreater(row['instructions'],10000)
        self.assertEqual(self.cases[3]['receives'],5) # malformed 16B and stale token
        self.assertEqual(self.cases[4]['receives'],0) # proven unsent
        self.assertEqual(self.cases[4]['frees'],0)
        self.assertEqual(self.cases[5]['frees'],2)
        self.assertEqual(self.cases[6]['receives'],7)
        self.assertEqual(self.cases[6]['yields'],2)
        self.assertEqual(self.cases[6]['frees'],2)

    def test_exact_stock_edits_prepared_card_and_source_evidence(self):
        report=self.report
        self.assertFalse(report['installable']);self.assertFalse(report['physical_camera_test'])
        edits=report['stage1']['edits']
        labels=[entry['label'] for entry in edits]
        # The eight W6 profile sites plus the W13 key hook site; the retired
        # Disp_LayerCustom render hook stays stock. Each edit is proven to carry
        # its exact stock bytes before patching.
        self.assertEqual(len(edits),9)
        self.assertIn('_ep5_key_entry',labels)
        self.assertNotIn('_ep5_render_entry',labels)
        self.assertGreater(report['stage1']['memory_bytes'],0)
        self.assertLessEqual(report['stage1']['memory_bytes'],0x1ff0)
        self.assertLessEqual(report['core']['memory_bytes'],0x5000)
        self.assertEqual(report['card']['mode'],'lut-mono')
        self.assertEqual(report['card']['plugin_arena_bytes'],4096)
        for record in (report,report['stage1'],report['core']):
            for name,digest in record['source_sha256'].items():
                self.assertEqual(hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),digest)
