import ctypes
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

from tools.build_plugin import ROOT, TOOLCHAIN, build_plugin, package_elf, tool


SAMPLE = '''
extern int add_one(int);
static int counter;
static int advance(void) { counter = add_one(counter); return counter; }
static int (*volatile callback)(void) = advance;
int ep5_plugin_start(void) { return callback(); }
int ep5_plugin_stop(void) { return counter; }
'''
HELPER = 'int add_one(int value) { return value + 1; }'


@unittest.skipUnless(sys.platform.startswith('linux') and (TOOLCHAIN / 'mn10300-elf-gcc').exists(),
                     'requires the local Linux MN103 GCC')
class PluginPackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.source = self.directory / 'sample.c'
        self.source.write_text(SAMPLE)
        self.helper = self.directory / 'helper.c'
        self.helper.write_text(HELPER)
        self.out = self.directory / 'out/sample.ep5p'

    def build(self, *extra):
        return build_plugin(self.source, self.out, (self.helper, *extra))

    def test_actual_c_loader_matches_separate_nonzero_link(self):
        manifest = self.build()
        package = self.out.read_bytes()
        head = struct.unpack_from('<16I', package)
        self.assertEqual(head[:5], (0x31503545, 64, 1, 0x45108180, 89))
        self.assertGreaterEqual(head[6], 4)  # counter is in zero-initialized BSS
        self.assertGreaterEqual(head[10], 3)  # code immediates and an initialized function pointer
        self.assertEqual(head[15], zlib.crc32(package[:60]))
        self.assertEqual(head[11], zlib.crc32(package[64:64 + head[5]]))
        self.assertEqual(head[12], zlib.crc32(package[64 + head[5]:]))
        self.assertEqual(head[13:15], (0, 0))
        self.assertTrue(manifest['plain_mn103_instruction_set'])
        load_lib = self.directory / 'loader.so'
        subprocess.run(['cc', '-std=c99', '-O2', '-fPIC', '-shared', ROOT / 'firmware/core/plugin_loader.c',
                        '-o', load_lib], check=True)
        loader = ctypes.CDLL(str(load_lib)).ep5_plugin_load
        loader.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
                           ctypes.c_uint32, ctypes.c_void_p]
        symbols = tool('readelf', '-rW', self.out.with_suffix('.elf'))
        self.assertIn('R_MN10300_PCREL', symbols)
        for base in (0x24000, 0x12340000):
            out = (ctypes.c_ubyte * (head[5] + head[6]))(*([0xa5] * (head[5] + head[6])))
            info = (ctypes.c_uint32 * 3)()
            self.assertEqual(loader(package, len(package), out, len(out), base, info), 0)
            self.assertEqual(tuple(info), (len(out), head[8], head[9]))
            # Ask GNU ld to resolve every symbol again at the actual destination.
            # This oracle exercises absolute instruction fields, a function pointer,
            # an internal cross-object relative call, and references into BSS.
            script = self.directory / 'oracle.ld'
            script.write_text(self.out.with_suffix('.ld').read_text().replace('. = 0;', f'. = {base};'))
            elf, flat = self.directory / 'oracle.elf', self.directory / 'oracle.bin'
            tool('gcc', '-std=c99', '-Os', '-mno-am33', '-ffreestanding', '-fno-builtin',
                 '-fno-pic', '-fno-common', '-fno-tree-loop-distribute-patterns',
                 '-fno-unwind-tables', '-fno-asynchronous-unwind-tables', '-nostdlib',
                 self.source, self.helper, ROOT / 'firmware/core/runtime.c', '-T', script,
                 '-Wl,--no-relax', '-lgcc', '-o', elf)
            tool('objcopy', '-O', 'binary', elf, flat)
            self.assertEqual(bytes(out), flat.read_bytes() + bytes(head[6]))
        before = self.out.with_suffix('.elf').read_bytes()
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertEqual(self.out.with_suffix('.elf').read_bytes(), before)

    def test_external_symbols_and_small_absolute_relocations_rejected(self):
        self.source.write_text(SAMPLE.replace('return callback();', 'extern int missing(void); return callback() + missing();'))
        with self.assertRaisesRegex(ValueError, 'undefined reference'):
            self.build()
        self.source.write_text(SAMPLE)
        for directive in ('.byte', '.short'):
            assembly = self.directory / 'small.S'
            assembly.write_text(f'.section .rodata\n{directive} _ep5_plugin_start\n')
            with self.assertRaisesRegex(ValueError, 'unsupported MN103 relocation'):
                self.build(assembly)
        self.assertFalse(self.out.exists())

    def test_relocations_must_stay_in_section_and_cannot_overlap(self):
        self.build()
        elf = bytearray(self.out.with_suffix('.elf').read_bytes())
        shoff = struct.unpack_from('<I', elf, 32)[0]
        count = struct.unpack_from('<H', elf, 48)[0]
        sections = [struct.unpack_from('<10I', elf, shoff + i * 40) for i in range(count)]
        rel = next(s for s in sections if s[1] == 4 and s[5] >= 24)
        off = rel[4]
        duplicate = bytearray(elf)
        duplicate[off + 12:off + 24] = duplicate[off:off + 12]
        with self.assertRaisesRegex(ValueError, 'overlapping'):
            package_elf(duplicate)
        struct.pack_into('<I', elf, off, 0xffffffff)
        with self.assertRaisesRegex(ValueError, 'outside'):
            package_elf(elf)
