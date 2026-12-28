import hashlib
import sys
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import common  # noqa: E402

from ep5emu.loader import (  # noqa: E402
    E_P5_MAIN_SHA256,
    LoaderError,
    LoaderProfile,
    build_plan,
    descramble,
    detect_reset_entry,
    encode_block,
    encode_container,
    parse_container,
    scramble,
    sha256,
    sum32,
)


class LoaderTests(unittest.TestCase):
    def test_scramble_roundtrip_and_tail(self):
        payload = bytes(range(256)) * 3 + b"\xaa\xbb\xcc\xdd\xee"  # unaligned tail kept as-is
        encoded = scramble(payload)
        self.assertEqual(descramble(encoded), payload)
        self.assertEqual(encoded[-5:], payload[-5:])

    def test_parse_synthetic_container_with_two_blocks(self):
        main = common.nop_padded(b"\xcb" * 32, 0x40)
        res = bytes(range(32)) * 2
        block0 = encode_block(main, load_address=0x402C0000, flags=0x0100)
        block1 = encode_block(res, load_address=0x427C0000, flags=0x0101)
        data = encode_container([block0, block1])
        container = parse_container(data)
        self.assertEqual(container.source_sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(len(container.blocks), 2)
        self.assertEqual(container.blocks[0].flags, 0x0100)
        self.assertEqual(container.blocks[0].length, 0x40)
        self.assertEqual(container.blocks[0].payload, main)
        self.assertEqual(container.blocks[0].payload_sha256, sha256(main))
        self.assertEqual(container.blocks[1].flags, 0x0101)
        self.assertEqual(container.blocks[1].payload, res)
        self.assertTrue(all(b.checksum_valid and b.header_matches_trailer for b in container.blocks))
        self.assertEqual(container.main_block.offset, 0)

    def test_unscrambled_block_supported(self):
        payload = common.nop_padded(b"\xcb" * 16, 0x10)
        block = encode_block(payload, load_address=0x402C0000, flags=0, signature="OE")
        container = parse_container(block)
        self.assertFalse(container.blocks[0].scrambled)
        self.assertEqual(container.blocks[0].payload, payload)
        self.assertTrue(container.blocks[0].checksum_valid)

    def test_corrupt_payload_rejected(self):
        payload = common.nop_padded(b"\xcb" * 16, 0x20)
        data = bytearray(encode_block(payload, load_address=0x402C0000))
        data[40] ^= 0x01
        with self.assertRaisesRegex(LoaderError, "checksum mismatch"):
            parse_container(bytes(data))

    def test_corrupt_header_trailer_rejected(self):
        payload = common.nop_padded(b"\xcb" * 16, 0x20)
        data = bytearray(encode_block(payload, load_address=0x402C0000))
        data[8] ^= 0x01  # header load address no longer matches trailer
        with self.assertRaisesRegex(LoaderError, "metadata mismatch|checksum mismatch"):
            parse_container(bytes(data))

    def test_truncated_and_bad_signature_rejected(self):
        data = encode_block(common.nop_padded(b"\xcb" * 16, 0x20), load_address=0x402C0000)
        with self.assertRaisesRegex(LoaderError, "overruns"):
            parse_container(data[:-5])
        bad = bytearray(data)
        bad[0:2] = b"XX"
        with self.assertRaisesRegex(LoaderError, "signature"):
            parse_container(bytes(bad))
        with self.assertRaisesRegex(LoaderError, "empty"):
            parse_container(b"")

    def test_plan_segments_preload_and_erased_tail(self):
        payload = bytes(range(256))  # length 0x100
        block = encode_block(payload, load_address=0x402C0000, flags=0x0100)
        container = parse_container(encode_container([block]))
        profile = LoaderProfile(
            name="synthetic-plan",
            image_base=0x7E101020,
            flash_size=0x1000,
            preloads=((0x20, 0x10, 0x60001000),),
            expected_entry=None,
        )
        plan = build_plan(container, profile, verify_hashes=False)
        segment_names = [s.name for s in plan.segments]
        self.assertEqual(
            segment_names,
            ["flash-view-main", "runtime-main", "reset-preload-0"],
        )
        flash = plan.segments[0]
        self.assertEqual(flash.base, 0x50000000)
        self.assertFalse(flash.writable)
        self.assertEqual(flash.data, payload)
        runtime = plan.segments[1]
        self.assertEqual(runtime.base, 0x7E101020)
        self.assertTrue(runtime.writable)
        preload = plan.segments[2]
        self.assertEqual(preload.base, 0x60001000)
        self.assertEqual(preload.data, payload[0x20:0x30])
        erased = plan.erased_regions
        self.assertEqual(len(erased), 1)
        self.assertEqual((erased[0].name, erased[0].base, erased[0].size, erased[0].fill),
                         ("flash-erased-static-tail", 0x50000100, 0xF00, 0xFF))
        self.assertEqual(plan.reset.pc, 0x50000000)
        self.assertEqual(plan.reset.sp, 0xA33FF000)
        self.assertEqual(plan.reset.vector_page, 0x7E110000)
        self.assertEqual(plan.main_sha256, sha256(payload))

    def test_plan_hash_verification_rejects_mismatch(self):
        payload = common.nop_padded(b"\xcb" * 16, 0x20)
        container = parse_container(encode_container([encode_block(payload, load_address=0x402C0000)]))
        wrong_main = LoaderProfile(name="wrong", main_sha256="00" * 32)
        with self.assertRaisesRegex(LoaderError, "MAIN payload SHA-256 mismatch"):
            build_plan(container, wrong_main, verify_hashes=True)
        wrong_container = LoaderProfile(name="wrong", container_sha256="11" * 32)
        with self.assertRaisesRegex(LoaderError, "container SHA-256 mismatch"):
            build_plan(container, wrong_container, verify_hashes=True)

    def test_detect_reset_entry(self):
        base = 0x7E101020
        target = base + 0x80
        payload = bytearray(b"\xcb" * 0x100)
        payload[0x20:0x2A] = b"\xfc\xdc" + target.to_bytes(4, "little") + b"\xf0\xf4"
        self.assertEqual(detect_reset_entry(bytes(payload), base), target)
        self.assertIsNone(detect_reset_entry(b"\xcb" * 0x100, base))

    def test_expected_entry_enforced_when_verifying(self):
        payload = common.nop_padded(b"\xcb" * 16, 0x20)
        container = parse_container(encode_container([encode_block(payload, load_address=0x402C0000)]))
        profile = LoaderProfile(name="expects-entry", expected_entry=0x7E101115)
        with self.assertRaisesRegex(LoaderError, "reset-head jump target not found"):
            build_plan(container, profile, verify_hashes=True)


if __name__ == "__main__":
    unittest.main()
