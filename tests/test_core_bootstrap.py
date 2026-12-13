"""Fault injection for the bootstrap parser. All payload bytes are inert test data."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib


ROOT = Path(__file__).resolve().parents[1]
BODY = bytes((3 * i + 7) % 256 for i in range(5001))


def sample_header(index=None, replacement=0):
    words = [0x31433545, 64, 1, 0x45108180, 0x7E12A000, len(BODY), 14000, 0,
             zlib.crc32(BODY), 0, 0, 0, 0, 0, 0]
    if index is not None:
        words[index] = replacement
    prefix = struct.pack("<15I", *words)
    return prefix + struct.pack("<I", zlib.crc32(prefix))


@unittest.skipUnless((os.name == "nt" and shutil.which("wsl.exe")) or
                     (sys.platform.startswith("linux") and shutil.which("cc")), "needs Linux cc or WSL")
class CoreBootstrapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        exe = str(Path(tmp.name) / "core-bootstrap-host")
        cls.prefix = []
        if os.name == "nt":
            cls.prefix = ["wsl.exe", "--cd", str(ROOT), "-e"]
            exe = subprocess.check_output([*cls.prefix, "wslpath", "-a", exe],
                                          timeout=30).decode().strip()
        cls.exe = exe
        subprocess.run([*cls.prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=undefined", "-fsanitize-undefined-trap-on-error", "-fno-pie", "-no-pie",
                        "-Ifirmware/core", "tests/fixtures/core_bootstrap_host.c",
                        "firmware/core/bootstrap.c", "-o", exe], cwd=ROOT, check=True, timeout=90)

    def case(self, name, header=None):
        with self.subTest(name=name):
            result = subprocess.run([*self.prefix, self.exe, name], cwd=ROOT, capture_output=True,
                                    input=sample_header() if header is None else header, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
            self.assertEqual(result.stdout.strip(), name.encode())

    def test_io_failures_and_retries(self):
        for name in ("open", "seek_end", "size_error", "small", "large", "rewind", "extra_byte",
                     "header_error", "header_overread", "short_header", "short_body", "body_overread",
                     "body_error", "tell_error", "position", "close", "cleanup_close"):
            self.case(name)

    def test_crc_and_header_rejections(self):
        original = sample_header()
        self.case("corrupt_header", original[:63] + bytes([original[63] ^ 1]))
        self.case("corrupt_body")
        for i, value in ((0, 1), (1, 60), (2, 2), (3, 0), (4, 0), (5, 0),
                         (5, 0xffffffff), (6, len(BODY)-1), (6, 14001), (7, len(BODY)),
                         *((k, 1) for k in range(9, 15))):
            self.case(f"field_{i}_{value}", sample_header(i, value))

    def test_partial_reads_crc_close_zero_and_sync_must_precede_entry(self):
        for name in ("through_entry", "sync_zero", "sync_negative", "retry_recovery"):
            self.case(name)
        self.case("no_bss", sample_header(6, len(BODY)))

    def test_invalid_ops_and_callback_addresses_never_publish(self):
        for name in ("ops_null", "ops_below", "ops_partial", "ops_unaligned", "ops_abi", "ops_bytes",
                     "callback_null", *(f"callback_{i}" for i in range(10))):
            self.case(name)

    def test_published_table_cannot_be_retried(self):
        self.case("ops_valid")
