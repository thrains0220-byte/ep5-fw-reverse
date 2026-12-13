"""Contract tests for the Studio → EP5MODS bridge, EP5CFG01 and card inspection."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

import numpy as np

from ep5studio import native_card
from ep5studio.cube import parse_cube, compile_rgb_grid
from ep5studio.library import Library
from ep5studio.native_card import (ASSET_ARENA, Entry, FilmConfig, MAX_SCRATCH_BYTES, MODES,
                                   arena_bytes, inspect_card, pack_cfg01, parse_list,
                                   publish_film_card, publish_lut_card, render_list,
                                   require_grain_package, unpack_cfg01)
from ep5studio.wire import TABLE_BYTES_BY_SIDE, pack_lut, unpack_lut
from tools import build_native_card
from tools.prepare_native_core_card import validate_core, validate_plugin

PROFILE = 0x45108180
ROOT = Path(__file__).resolve().parents[1]


def executable(plugin=False, payload_bytes=16):
    payload = bytes(i & 0xff for i in range(payload_bytes))
    h = ([0x31503545, 64, 1, PROFILE, 89, payload_bytes, 4, payload_bytes, 0, 4, 0,
          zlib.crc32(payload), 0, 0, 0, 0] if plugin else
         [0x31433545, 64, 1, PROFILE, 0x7e12a000, payload_bytes, payload_bytes + 4, 0,
          zlib.crc32(payload), 0, 0, 0, 0, 0, 0, 0])
    raw = struct.pack("<16I", *h)
    h[-1] = zlib.crc32(raw[:60])
    return struct.pack("<16I", *h) + payload


def cube_text(n=17):
    lines = [f"LUT_3D_SIZE {n}"]
    for b in range(n):
        for g in range(n):
            for r in range(n):
                lines.append(f"{r/(n-1):.6f} {g/(n-1):.6f} {b/(n-1):.6f}")
    return "\n".join(lines)


class NativeCardBridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.core = executable()
        self.lut = executable(plugin=True)
        self.mono = executable(plugin=True)
        self.table17 = bytes(17 ** 3 * 6)
        self.table33 = bytes(33 ** 3 * 6)

    # ─── EP5CFG01 ────────────────────────────────────────────────────────────
    def test_cfg01_layout_defaults_and_scratch_arithmetic(self):
        default = FilmConfig()
        self.assertEqual(default.payload()[4:9], bytes((50, 0, 0, 0, 0)))
        self.assertEqual(default.scratch_bytes, 0)
        raw = pack_cfg01(default)
        self.assertEqual(len(raw), 68)
        self.assertEqual(raw[:8], b"EP5CFG01")
        self.assertEqual(struct.unpack_from("<HH", raw, 8), (1, 1))
        self.assertEqual(struct.unpack_from("<IIII", raw, 12), (36, 32, 0, 0))
        self.assertEqual(struct.unpack_from("<I", raw, 28)[0], zlib.crc32(raw[36:]))
        self.assertEqual(struct.unpack_from("<I", raw, 32)[0], zlib.crc32(raw[:32]))
        self.assertEqual(unpack_cfg01(raw), default)

        self.assertEqual(FilmConfig(halation=50).scratch_bytes, 9 * 4608)
        self.assertEqual(FilmConfig(bloom=1).scratch_bytes, 9 * 4608)
        self.assertEqual(FilmConfig(clarity=32).scratch_bytes, 1056)
        self.assertEqual(FilmConfig(halation=50, clarity=32).scratch_bytes, MAX_SCRATCH_BYTES)
        self.assertEqual(struct.unpack_from("<I", pack_cfg01(FilmConfig(clarity=32)), 20)[0], 1056)

    def test_cfg01_malformed_files_are_rejected(self):
        good = pack_cfg01(FilmConfig(grain=25))
        cases = [good[:60], good + b"x", b"EP5CFG02" + good[8:]]
        for data in cases:
            with self.subTest(data=data[:12]):
                with self.assertRaises(ValueError):
                    unpack_cfg01(data)
        for offset in (8, 10, 24, 28, 32, 36, 40, 44):
            data = bytearray(good)
            data[offset] ^= 1
            with self.subTest(offset=offset):
                with self.assertRaises(ValueError):
                    unpack_cfg01(bytes(data))
        short_scratch = bytearray(pack_cfg01(FilmConfig(halation=50)))
        struct.pack_into("<I", short_scratch, 20, 100)
        struct.pack_into("<I", short_scratch, 32, zlib.crc32(short_scratch[:32]))
        with self.assertRaises(ValueError):
            unpack_cfg01(bytes(short_scratch))
        for bad in (dict(amount_q8=257), dict(grain=101), dict(halation=101), dict(clarity=101),
                    dict(halo_tint=3), dict(seed_policy=1), dict(amount_q8=True)):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    FilmConfig(**bad)

    # ─── LIST.TXT ────────────────────────────────────────────────────────────
    def test_frozen_list_grammar_and_crlf(self):
        self.assertEqual(render_list(MODES["lut"]), b"LUT.E5P L0000001.LUT\r\n")
        self.assertEqual(render_list(MODES["mono-lut"]),
                         b"MONO.E5P\r\nLUT.E5P L0000001.LUT\r\n")
        self.assertEqual(render_list(MODES["off"]), b"")
        self.assertEqual(parse_list(render_list(MODES["film"])), MODES["film"])
        for bad in (b"LUT.E5P L0000001.LUT\n", b"LUT.E5P  L0000001.LUT\r\n", b"\r\n",
                    b"lut.e5p L0000001.LUT\r\n", b"LUT.E5P L0000001.LUT\r\nLUT.E5P L0000001.LUT\r\n",
                    b"GRAIN.E5P FILM0001.CFG"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_list(bad)
        # The frozen startup parser stops at 12 characters, so the descriptive
        # build name FILM_GRAIN.ep5p cannot be the on-card module name.
        with self.assertRaises(ValueError):
            Entry("FILM_GRAIN.E5P", "FILM0001.CFG")
        self.assertEqual(Entry("GRAIN.E5P", "FILM0001.CFG").line, "GRAIN.E5P FILM0001.CFG")
        self.assertEqual(Entry("FILMGRN.E5P").module, "FILMGRN.E5P")

    # ─── LUT cards ───────────────────────────────────────────────────────────
    def test_lut_cards_publish_all_modes_with_readback(self):
        expected = {"lut": (b"LUT.E5P L0000001.LUT\r\n", 3072, 4),
                    "mono": (b"MONO.E5P\r\n", 1024, 3),
                    "lut-mono": (b"LUT.E5P L0000001.LUT\r\nMONO.E5P\r\n", 4096, 5),
                    "mono-lut": (b"MONO.E5P\r\nLUT.E5P L0000001.LUT\r\n", 4096, 5),
                    "off": (b"", 0, 2)}
        for mode, (manifest, arena, members) in expected.items():
            out = self.root / f"卡包-{mode}"
            report = publish_lut_card(out, core=self.core, lut=self.lut, mono=self.mono,
                                      table=self.table17, mode=mode)
            self.assertEqual((out / "EP5MODS/LIST.TXT").read_bytes(), manifest)
            self.assertEqual(report["plugin_arena_bytes"], arena)
            self.assertEqual(len(list((out / "EP5MODS").iterdir())), members)
            self.assertEqual(json.loads((out / "manifest.json").read_text(encoding="utf-8")), report)
            self.assertFalse(report["installable"])
            self.assertFalse(report["camera_ready"])
            self.assertFalse(report["physical_camera_test"])
            sums = (out / "SHA256SUMS").read_text(encoding="ascii").splitlines()
            self.assertEqual(len(sums), members)
            for line in sums:
                digest, name = line.split("  ")
                self.assertEqual(hashlib.sha256((out / name).read_bytes()).hexdigest(), digest)
            self.assertTrue((out / "先读.txt").exists())
            inspected = inspect_card(out)
            self.assertEqual(inspected["entries"], [
                dict(module=e.module, asset=e.asset, arena_bytes=e.capacity,
                     package_bytes=len(self.lut if e.module == "LUT.E5P" else self.mono))
                for e in MODES[mode]])
            self.assertEqual(inspected["plugin_arena_bytes"], arena)
            self.assertEqual(inspected["modes"], [mode])

    def test_33_asset_and_compiled_grid_are_accepted(self):
        asset = self.root / "33.lut"
        asset.write_bytes(pack_lut(1, self.table33))
        out = self.root / "lut33"
        table, side, source = build_native_card.load_table(None, asset, None)
        self.assertEqual((len(table), side, source), (len(self.table33), 33, asset))
        publish_lut_card(out, core=self.core, lut=self.lut, table=table, mode="lut")
        self.assertEqual(unpack_lut((out / "EP5MODS/L0000001.LUT").read_bytes()), (1, self.table33))
        self.assertEqual(inspect_card(out)["assets"]["L0000001.LUT"]["side"], 33)
        with self.assertRaises(ValueError):
            build_native_card.load_table(None, asset, 17)
        asset.write_bytes(pack_lut(2, self.table33))
        with self.assertRaises(ValueError):
            build_native_card.load_table(None, asset, None)
        cube = self.root / "look.cube"
        cube.write_text(cube_text(9), encoding="utf-8")
        table, side, source = build_native_card.load_table(cube, None, 33)
        self.assertEqual((side, source, len(table)), (33, cube, TABLE_BYTES_BY_SIDE[33]))
        self.assertEqual(table, compile_rgb_grid(parse_cube(cube.read_bytes()), 33))
        with self.assertRaises(ValueError):
            build_native_card.load_table(None, None, 33)
        with self.assertRaises(ValueError):
            build_native_card.load_table(cube, asset, 33)

    def test_lut_and_film_are_mutually_exclusive(self):
        entries = (Entry("LUT.E5P", "L0000001.LUT"), Entry("GRAIN.E5P", "FILM0001.CFG"))
        with self.assertRaises(ValueError) as caught:
            arena_bytes(entries)
        self.assertIn("arena", str(caught.exception))
        with self.assertRaises(ValueError):
            native_card.publish(self.root / "both", entries,
                                {"CORE.BIN": self.core, "LUT.E5P": self.lut,
                                 "L0000001.LUT": pack_lut(1, self.table17),
                                 "GRAIN.E5P": self.lut, "FILM0001.CFG": pack_cfg01(FilmConfig()),
                                 "LIST.TXT": render_list(entries)},
                                purpose="x", extra=dict(mode="lut", lut_side=17, film=None))
        self.assertFalse((self.root / "both").exists())

    def test_library_card_table_supports_both_grids(self):
        library = Library(root=self.root / "library")
        look = library.import_bytes(cube_text(9).encode("utf-8"), filename="look.cube",
                                   input_encoding="srgb", output_encoding="srgb")
        self.assertEqual(library.card_table(look.id, 17), library.table(look.id))
        self.assertEqual(len(library.card_table(look.id, 33)), TABLE_BYTES_BY_SIDE[33])
        self.assertEqual(library.card_table(look.id, 33),
                         compile_rgb_grid(parse_cube(cube_text(9).encode("utf-8")), 33))
        with self.assertRaises(ValueError):
            library.card_table(look.id, 65)

    # ─── Film cards ──────────────────────────────────────────────────────────
    def test_grain_film_card_writes_zero_scratch_config(self):
        out = self.root / "film"
        report = publish_film_card(out, core=self.core, film_package=self.lut,
                                   config=FilmConfig(grain=75),
                                   manifest=dict(variant="grain", deployable=True,
                                                 sha256=hashlib.sha256(self.lut).hexdigest()))
        self.assertEqual((out / "EP5MODS/LIST.TXT").read_bytes(), b"GRAIN.E5P FILM0001.CFG\r\n")
        cfg = (out / "EP5MODS/FILM0001.CFG").read_bytes()
        self.assertEqual(struct.unpack_from("<I", cfg, 20)[0], 0)
        self.assertEqual(unpack_cfg01(cfg).payload()[4:9], bytes((75, 0, 0, 0, 0)))
        self.assertEqual(report["film"]["config"]["scratch_bytes"], 0)
        self.assertFalse(report["film"]["full_spatial_fx_deployed"])
        inspected = inspect_card(out)
        self.assertEqual(inspected["assets"]["FILM0001.CFG"]["config"]["grain"], 75)
        self.assertEqual(inspected["modes"], ["film"])

    def test_full_film_package_and_spatial_config_are_refused(self):
        manifest = dict(variant="grain", deployable=True,
                        sha256=hashlib.sha256(self.lut).hexdigest())
        for extra in (dict(halation=50), dict(bloom=5), dict(clarity=10)):
            with self.subTest(extra=extra):
                with self.assertRaises(ValueError):
                    publish_film_card(self.root / "spatial", core=self.core, film_package=self.lut,
                                      config=FilmConfig(**extra), manifest=manifest)
        with self.assertRaises(ValueError):
            publish_film_card(self.root / "full", core=self.core, film_package=self.lut,
                              config=FilmConfig(),
                              manifest=dict(variant="full", deployable=False,
                                            sha256=hashlib.sha256(self.lut).hexdigest()))
        big = executable(plugin=True, payload_bytes=4000)
        with self.assertRaises(ValueError) as caught:
            require_grain_package(big)
        message = str(caught.exception)
        self.assertIn("full", message)
        self.assertIn("4,148 B", message)
        self.assertIn("3,072", message)
        grain = require_grain_package(self.lut)
        self.assertEqual(grain["variant"], "grain")
        self.assertTrue(grain["variant_unverified"])
        confirmed = require_grain_package(self.lut, manifest)
        self.assertFalse(confirmed["variant_unverified"])
        self.assertFalse((self.root / "full").exists())
        self.assertFalse((self.root / "spatial").exists())
        self.assertFalse(list(self.root.glob(".ep5-card-*")))

    def test_cli_publishes_mono_only_and_off_cards(self):
        valid_manifest = dict(variant="grain", deployable=True,
                              sha256=hashlib.sha256(self.lut).hexdigest())
        self.assertFalse(require_grain_package(self.lut, valid_manifest)["variant_unverified"])
        core = self.root / "CORE.BIN"
        core.write_bytes(self.core)
        mono = self.root / "MONO.E5P"
        mono.write_bytes(self.mono)
        from tools.verify_native_card import inspect as inspect_tool
        for mode, listing, arena in (("mono", b"MONO.E5P\r\n", 1024), ("off", b"", 0)):
            with self.subTest(mode=mode):
                out = self.root / f"cli-{mode}"
                result = subprocess.run(
                    [sys.executable, "-X", "utf8", str(ROOT / "tools/build_native_card.py"),
                     "--out", str(out), "--mode", mode, "--core", str(core),
                     "--mono", str(mono)],
                    cwd=ROOT, capture_output=True, text=True, timeout=120)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'"mode": "{mode}"', result.stdout)
                self.assertEqual((out / "EP5MODS/LIST.TXT").read_bytes(), listing)
                report = inspect_card(out)
                self.assertEqual(report["modes"], [mode])
                self.assertEqual(report["plugin_arena_bytes"], arena)
                self.assertIsNone(report["assets"].get("L0000001.LUT"))
                self.assertFalse(report["installable"])
                evidence = self.root / f"evidence/cli-{mode}.json"
                verified = inspect_tool(out, evidence)
                self.assertEqual(verified["modes"], [mode])
                self.assertTrue(json.loads(evidence.read_text(encoding="utf-8"))
                                ["crc_is_not_a_signature"])

    def test_film_card_builds_through_the_grain_entry(self):
        calls = []
        import plugins.film.build_variant as build_variant_module
        real = build_variant_module.build_variant

        def fake(variant, out):
            calls.append(variant)
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            Path(out).write_bytes(self.lut)
            return dict(variant=variant, deployable=True, package_bytes=len(self.lut),
                        sha256=hashlib.sha256(self.lut).hexdigest())

        build_variant_module.build_variant = fake
        try:
            package, manifest, build = build_native_card.grain_film(self.root, None, None)
            self.assertEqual(calls, ["grain"])
            self.assertEqual(manifest["variant"], "grain")
            self.assertEqual(package.read_bytes(), self.lut)
            self.assertTrue(build.is_dir())
            supplied = self.root / "FILM_GRAIN.ep5p"
            supplied.write_bytes(self.lut)
            package, manifest, build = build_native_card.grain_film(self.root, supplied, None)
            self.assertEqual((package, manifest, build), (supplied, None, None))
            self.assertEqual(calls, ["grain"])
        finally:
            build_variant_module.build_variant = real

    # ─── failures ────────────────────────────────────────────────────────────
    def test_bad_inputs_never_publish_and_keep_existing_directories(self):
        corrupt = bytearray(self.lut)
        corrupt[-1] ^= 1
        with self.assertRaises(ValueError):
            publish_lut_card(self.root / "bad-lut", core=self.core, lut=bytes(corrupt),
                             table=self.table17)
        with self.assertRaises(ValueError):
            publish_lut_card(self.root / "bad-core", core=b"\0" * 80, lut=self.lut,
                             table=self.table17)
        with self.assertRaises(ValueError):
            publish_lut_card(self.root / "bad-table", core=self.core, lut=self.lut,
                             table=bytes(99))
        self.assertFalse((self.root / "bad-lut").exists())
        self.assertFalse((self.root / "bad-core").exists())
        self.assertFalse((self.root / "bad-table").exists())
        self.assertFalse(list(self.root.glob(".ep5-card-*")))
        existing = self.root / "existing"
        existing.mkdir()
        (existing / "keep").write_bytes(b"unchanged")
        with self.assertRaises(FileExistsError):
            publish_lut_card(existing, core=self.core, lut=self.lut, table=self.table17)
        self.assertEqual((existing / "keep").read_bytes(), b"unchanged")

    def test_inspection_rejects_tampered_cards(self):
        out = self.root / "tamper"
        publish_lut_card(out, core=self.core, lut=self.lut, table=self.table17)
        (out / "EP5MODS/LIST.TXT").write_bytes(b"LUT.E5P L0000001.LUT\n")
        with self.assertRaises(ValueError):
            inspect_card(out)
        (out / "EP5MODS/LIST.TXT").write_bytes(b"LUT.E5P L0000001.LUT\r\n")
        (out / "EP5MODS/EXTRA.E5P").write_bytes(self.lut)
        with self.assertRaises(ValueError):
            inspect_card(out)
        (out / "EP5MODS/EXTRA.E5P").unlink()
        (out / "EP5MODS/L0000001.LUT").write_bytes(pack_lut(2, self.table17))
        with self.assertRaises(ValueError):
            inspect_card(out)
        with self.assertRaises(ValueError):
            inspect_card(self.root / "missing")

    def test_verify_native_card_cli_writes_evidence(self):
        from tools.verify_native_card import inspect as inspect_tool
        out = self.root / "cli"
        publish_film_card(out, core=self.core, film_package=self.lut, config=FilmConfig(grain=25),
                          manifest=dict(variant="grain", deployable=True,
                                        sha256=hashlib.sha256(self.lut).hexdigest()))
        report = inspect_tool(out, self.root / "evidence/card.json")
        saved = json.loads((self.root / "evidence/card.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["root"], str(out))
        self.assertEqual(saved["entries"], report["entries"])
        self.assertFalse(saved["installable"])
        self.assertTrue(saved["crc_is_not_a_signature"])
        self.assertIn("commands", saved)
        with self.assertRaises(FileExistsError):
            inspect_tool(out, self.root / "evidence/card.json")


if __name__ == "__main__":
    unittest.main()
