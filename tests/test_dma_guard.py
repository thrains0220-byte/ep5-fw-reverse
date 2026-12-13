"""Host negative controls for the real frame buffer guard.

Covers FREE/DMA_WRITE/READY/CPU_READ transitions, cache maintenance order,
cache-line alignment and frame/scratch overlap. These are model cases: the cache
operations are host callbacks, not camera cache maintenance.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"


@unittest.skipUnless((WINDOWS and shutil.which("wsl.exe")) or
                     (sys.platform.startswith("linux") and shutil.which("cc")),
                     "requires Linux cc or WSL with cc")
class DmaGuardHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        path = str(Path(temp.name) / "dma-guard-host")
        cls.prefix = ["wsl.exe", "--cd", str(ROOT), "-e"] if WINDOWS else []
        if WINDOWS:
            path = subprocess.run([*cls.prefix, "wslpath", "-a", path], capture_output=True,
                                  check=True, timeout=30).stdout.decode().strip()
        cls.exe = path
        result = subprocess.run([*cls.prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Werror",
                                 "-ffreestanding", "-fno-builtin", "-fno-pie", "-no-pie",
                                 "-Ifirmware", "-Ifirmware/core", "tests/fixtures/dma_guard_host.c",
                                 "firmware/core/dma_guard.c", "-o", cls.exe],
                                cwd=ROOT, capture_output=True, timeout=90)
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="replace"))

    def check_case(self, name):
        result = subprocess.run([*self.prefix, self.exe, name], cwd=ROOT,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
        self.assertEqual(result.stdout.strip(), name.encode("ascii"))

    def test_legal_cycle_orders_barrier_invalidate_barrier_clean(self):
        self.check_case("legal_cycle")

    def test_clean_only_happens_for_a_dirty_frame(self):
        self.check_case("clean_only_when_dirty")

    def test_no_read_before_dma_completion(self):
        self.check_case("read_before_dma_complete")

    def test_second_claim_drops_the_frame(self):
        self.check_case("double_dma_begin")

    def test_partial_cache_line_geometry_is_refused(self):
        self.check_case("unaligned_frame")

    def test_unaligned_padding_and_out_of_range_access_refused(self):
        self.check_case("unaligned_access")

    def test_capacity_stride_and_overflow_errors_fail_closed(self):
        self.check_case("bad_geometry")

    def test_frame_and_scratch_intersection_is_reported(self):
        self.check_case("frame_scratch_overlap")

    def test_maintenance_never_precedes_producer_completion(self):
        self.check_case("maintenance_order")

    def test_frozen_photo_abi_exposes_no_cache_or_mmio_entry(self):
        self.check_case("abi_has_no_cache_op")
