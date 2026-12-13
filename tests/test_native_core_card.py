import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from ep5studio.wire import pack_lut,unpack_lut
from tools.prepare_native_core_card import prepare,validate_core,validate_plugin
from tools.verify_native_core import card_inputs


def executable(plugin=False):
    payload=bytes(range(16))
    h=([0x31503545,64,1,0x45108180,89,16,4,16,0,4,0,zlib.crc32(payload),0,0,0,0] if plugin else
       [0x31433545,64,1,0x45108180,0x7e12a000,16,20,0,zlib.crc32(payload),0,0,0,0,0,0,0])
    raw=struct.pack('<16I',*h);h[-1]=zlib.crc32(raw[:60])
    return struct.pack('<16I',*h)+payload


class NativeCoreCardTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.core=self.root/'core.bin';self.lut=self.root/'lut.e5p';self.mono=self.root/'mono.e5p'
        self.core.write_bytes(executable());self.lut.write_bytes(executable(True));self.mono.write_bytes(executable(True))

    def test_all_explicit_lists_order_capacity_and_readback(self):
        expected={'lut':(b'LUT.E5P L0000001.LUT\r\n',3072),'mono':(b'MONO.E5P\r\n',1024),
                  'lut-mono':(b'LUT.E5P L0000001.LUT\r\nMONO.E5P\r\n',4096),
                  'mono-lut':(b'MONO.E5P\r\nLUT.E5P L0000001.LUT\r\n',4096),'off':(b'',0)}
        for mode,(manifest,size) in expected.items():
            out=self.root/mode
            report=prepare(self.core,self.lut,self.mono,out,mode=mode)
            self.assertEqual(report['plugin_arena_bytes'],size)
            self.assertEqual((out/'EP5MODS/LIST.TXT').read_bytes(),manifest)
            self.assertFalse(report['installable']);self.assertFalse(report['physical_camera_test'])
            self.assertEqual(json.loads((out/'manifest.json').read_text()),report)
            for name,digest in report['files'].items():
                self.assertEqual(hashlib.sha256((out/'EP5MODS'/name).read_bytes()).hexdigest(),digest)

    def test_33_asset_is_preserved_and_header_number_enforced(self):
        table=bytes(33**3*6);asset=self.root/'33.lut';asset.write_bytes(pack_lut(1,table))
        out=self.root/'out';report=prepare(self.core,self.lut,self.mono,out,asset=asset)
        self.assertEqual(report['lut_side'],33)
        self.assertEqual(unpack_lut((out/'EP5MODS/L0000001.LUT').read_bytes()),(1,table))
        asset.write_bytes(pack_lut(2,table))
        with self.assertRaises(ValueError):prepare(self.core,self.lut,self.mono,self.root/'bad-number',asset=asset)
        self.assertFalse((self.root/'bad-number').exists())

    def test_bad_core_plugin_or_asset_rejected_before_output(self):
        for source in (self.core,self.lut,self.mono):
            original=source.read_bytes();bad=bytearray(original);bad[-1]^=1;source.write_bytes(bad)
            with self.assertRaises(ValueError):prepare(self.core,self.lut,self.mono,self.root/'bad')
            self.assertFalse((self.root/'bad').exists());source.write_bytes(original)
        asset=self.root/'bad.lut';asset.write_bytes(pack_lut(1,bytes(17**3*6))+b'!')
        with self.assertRaises(ValueError):prepare(self.core,self.lut,self.mono,self.root/'bad',asset=asset)
        self.assertFalse((self.root/'bad').exists())

    def test_relocation_overlap_destination_and_scratch_limits(self):
        original=executable(True)
        for relocs,value in (([1,4],0),([13],0),([1],20)):
            raw=bytearray(original);payload=bytearray(raw[64:]);struct.pack_into('<I',payload,1,value)
            records=struct.pack('<'+'I'*len(relocs),*relocs)
            h=list(struct.unpack_from('<16I',raw));h[10]=len(relocs);h[11]=zlib.crc32(payload);h[12]=zlib.crc32(records)
            h[15]=zlib.crc32(struct.pack('<16I',*h)[:60]);raw=struct.pack('<16I',*h)+payload+records
            with self.assertRaises(ValueError):validate_plugin(raw,3072)
        with self.assertRaises(ValueError):validate_plugin(original,19)
        raw=bytearray(executable());struct.pack_into('<I',raw,24,0x5001)
        struct.pack_into('<I',raw,60,zlib.crc32(raw[:60]))
        with self.assertRaises(ValueError):validate_core(raw)

    def test_output_never_overwrites_existing_files(self):
        out=self.root/'existing';out.mkdir();(out/'keep').write_bytes(b'unchanged')
        with self.assertRaises(FileExistsError):prepare(self.core,self.lut,self.mono,out)
        self.assertEqual((out/'keep').read_bytes(),b'unchanged')

    def test_off_and_mono_cards_only_carry_the_listed_files(self):
        prepare(self.core,self.lut,self.mono,self.root/'off',mode='off')
        self.assertEqual(sorted(p.name for p in (self.root/'off/EP5MODS').iterdir()),
                         ['CORE.BIN','LIST.TXT'])
        report=prepare(self.core,self.lut,self.mono,self.root/'mono',mode='mono')
        self.assertEqual(sorted(p.name for p in (self.root/'mono/EP5MODS').iterdir()),
                         ['CORE.BIN','LIST.TXT','MONO.E5P'])
        self.assertEqual(report['plugin_arena_bytes'],1024)
        self.assertEqual(sorted(report['files']),['CORE.BIN','LIST.TXT','MONO.E5P'])

    def test_crlf_manifest_chinese_directory_and_sha256_readback(self):
        out=self.root/'中文 卡包 目录'
        report=prepare(self.core,self.lut,self.mono,out,mode='lut-mono')
        self.assertEqual((out/'EP5MODS/LIST.TXT').read_bytes(),
                         b'LUT.E5P L0000001.LUT\r\nMONO.E5P\r\n')
        self.assertEqual(report['plugin_arena_bytes'],4096)
        self.assertFalse(report['camera_ready'])
        lines=(out/'SHA256SUMS').read_text(encoding='ascii').splitlines()
        self.assertEqual(len(lines),len(report['files']))
        for line in lines:
            digest,name=line.split('  ')
            self.assertEqual(hashlib.sha256((out/name).read_bytes()).hexdigest(),digest)
        from ep5studio.native_card import inspect_card
        inspected=inspect_card(out)
        self.assertEqual(inspected['plugin_arena_bytes'],4096)
        self.assertEqual([row['module'] for row in inspected['entries']],['LUT.E5P','MONO.E5P'])
        self.assertEqual(inspected['modes'],['lut-mono'])

    def test_lut_only_card_uses_the_verified_mono_as_a_runner_input(self):
        """The full-frame card omits MONO.E5P but the mono plugin is still verified."""
        asset=self.root/'L0000001.LUT';asset.write_bytes(pack_lut(1,bytes(17**3*6)))
        built={'CORE.BIN':self.core,'LUT.E5P':self.lut,'MONO.E5P':self.mono,'L0000001.LUT':asset}
        full=prepare(self.core,self.lut,self.mono,self.root/'card-lut',mode='lut',asset=asset)
        self.assertEqual(full['mode'],'lut')
        self.assertNotIn('MONO.E5P',full['files'])
        self.assertFalse((self.root/'card-lut/EP5MODS/MONO.E5P').exists())
        self.assertEqual(card_inputs(self.root/'card-lut',full['files'],built),self.mono)
        combined=prepare(self.core,self.lut,self.mono,self.root/'card-lut-mono',mode='lut-mono',asset=asset)
        self.assertEqual(card_inputs(self.root/'card-lut-mono',combined['files'],built),
                         self.root/'card-lut-mono/EP5MODS/MONO.E5P')
        (self.root/'card-lut/EP5MODS/LUT.E5P').write_bytes(b'changed')
        with self.assertRaises(ValueError):card_inputs(self.root/'card-lut',full['files'],built)
        with self.assertRaises(ValueError):card_inputs(self.root/'card-lut',{'EXTRA.E5P':''},built)
