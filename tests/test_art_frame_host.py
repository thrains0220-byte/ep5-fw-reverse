from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform.startswith('linux'), 'requires Linux private mmap and a non-PIE executable')
class ArtFrameTests(unittest.TestCase):
    def test_qualification_and_all_pixels_in_a_full_size_33_grid_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp) / 'art-frame'
            sources = [ROOT / 'tests/fixtures/art_frame_host.c',
                       *(ROOT / 'firmware' / name for name in ('ep5_art_entry.c', 'film.c', 'lut.c'))]
            subprocess.run(['cc', '-std=c99', '-O2', '-Wall', '-Wextra', '-Werror',
                            '-fno-pie', '-no-pie', '-ffunction-sections', '-Wl,--gc-sections',
                            '-DEP5_MODEL_PRELOAD', '-I', ROOT / 'firmware', *sources,
                            '-o', program], check=True)
            subprocess.run([program], check=True, timeout=120)
