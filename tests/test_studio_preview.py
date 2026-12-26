import hashlib
import os
from pathlib import Path
import tempfile
import unittest

import numpy as np

from ep5studio.cube import Cube, compile_rgb17
from ep5studio.library import Library
from ep5studio.project import Binding, Project, load_project, save_project
from ep5studio.preview import preview_rgb8, resample_report, sample33_rgb16


class StudioPreviewTests(unittest.TestCase):
    def test_firmware_c_golden_raster(self):
        # Hash obtained by running firmware/lut.c:ep5_lut_rgb8 on this exact
        # LUT/input with cc -std=c99 -O2 under WSL. All RGB bytes participate.
        i = np.arange(17**3*3,dtype=np.int64)
        table = ((i*1051 + 871*(i//17)**2 + 113*(i//289)) & 65535).astype("<u2").tobytes()
        i = np.arange(257*3,dtype=np.int64)
        img = ((i*53 + (i//3)*i*11) & 255).astype(np.uint8).reshape(1,257,3)
        result = preview_rgb8(img,table)
        self.assertEqual(hashlib.sha256(result).hexdigest(),
                         "eb120f4b5e87d2560cb214bacbcd8494498f6c9abc25434b2bd218917d745296")

    def test_zero_half_and_full_strength_both_delta_signs(self):
        table = np.tile([65535,0,0],17**3).astype("<u2").tobytes()
        pix = np.array([[[0,255,128]]],dtype=np.uint8)
        np.testing.assert_array_equal(preview_rgb8(pix,table,128),[[[128,127,64]]])
        np.testing.assert_array_equal(preview_rgb8(pix,table),[[[255,0,0]]])
        bypass = preview_rgb8(pix,table,0)
        np.testing.assert_array_equal(bypass,pix)
        self.assertFalse(np.shares_memory(bypass,pix))
        np.testing.assert_array_equal(pix,[[[0,255,128]]])

    def test_original_grid_detail_invisible_to_runtime_is_reported(self):
        # Every even source knot is black, all odd R knots are red: decimation
        # onto 17^3 loses the entire pattern despite perfect agreement at vertices.
        data = np.zeros((33,33,33,3),np.float64)
        data[:,:,1::2,0] = 1.
        c = Cube("detail",33,data)
        result = resample_report(c,compile_rgb17(c))
        self.assertGreaterEqual(result["max_rgb8_error"],250)
        self.assertGreater(result["mean_rgb8_error"],30)
        self.assertEqual(result["sample_count"],33**3)
        self.assertFalse(result["camera_calibrated"])

    def test_identity_quality_and_non_contiguous_image(self):
        b,g,r = np.indices((2,2,2),dtype=float)
        c = Cube("identity",2,np.stack((r,g,b),axis=-1))
        table = compile_rgb17(c)
        src = np.arange(255,dtype=np.uint8).reshape(5,17,3)[:,::2,::-1]
        np.testing.assert_array_equal(preview_rgb8(src,table),src)
        self.assertEqual(resample_report(c,table)["max_rgb8_error"],0)

    def test_bypass_does_not_hide_bad_table_shape_or_amount(self):
        table = bytes(29478)
        img = np.zeros((1,1,3),np.uint8)
        for pixels,raw,amount in [(img,b"",0),(img,table,-1),(img,table,257),(img,table,True),
                                  (img.astype(float),table,0),(img[:,0],table,256),(img[:0],table,256)]:
            with self.assertRaises(ValueError):
                preview_rgb8(pixels,raw,amount)

    def test_firmware_c_golden_33_raster(self):
        # Hash produced by firmware/lut.c:ep5_lut33_sample16 through ep5_lut_rgb8
        # for this exact table and input with cc -std=c99 -O2 under WSL.
        i = np.arange(33**3*3,dtype=np.int64)
        table = ((i*1051 + 871*(i//33)**2 + 113*(i//1089)) & 65535).astype("<u2").tobytes()
        self.assertEqual(len(table),33**3*6)
        j = np.arange(257*3,dtype=np.int64)
        img = ((j*53 + (j//3)*j*11) & 255).astype(np.uint8).reshape(1,257,3)
        result = preview_rgb8(img,table)
        self.assertEqual(hashlib.sha256(result).hexdigest(),
                         "4fd66f7180573023865140a2c57d07cc90c73ae587ae208fa1714312bac521e4")

    def test_33_table_report_amount_and_rejections(self):
        i = np.arange(33**3*3,dtype=np.int64)
        table = ((i*4099) & 65535).astype("<u2").tobytes()
        b,g,r = np.indices((33,33,33),dtype=float)
        cube = Cube("grid33",33,np.stack((r,g,b),axis=-1)/(33-1))
        report = resample_report(cube,table)
        self.assertEqual(report["lut_side"],33)
        self.assertEqual(report["sample_grid_side"],33)
        self.assertIn("33-grid",report["metric"])
        pix = np.array([[[0,255,128]]],dtype=np.uint8)
        self.assertEqual(preview_rgb8(pix,table,0).tobytes(),pix.tobytes())
        delta = preview_rgb8(pix,table,128).astype(int)
        full = preview_rgb8(pix,table,256).astype(int)
        # Half strength moves each channel about half of the full delta, and the
        # source array is never modified in place.
        np.testing.assert_array_equal(pix,[[[0,255,128]]])
        self.assertLessEqual(np.abs(2*delta-(pix.astype(int)+full)).max(),2)
        with self.assertRaises(ValueError):
            preview_rgb8(pix,bytes(33**3*6-2))
        with self.assertRaises(ValueError):
            sample33_rgb16(bytes(6),np.zeros((1,3),np.int64))

    def test_import_switch_restore_and_bypass(self):
        # Red-fastest 2^3 nodes, compiled by the same library as Studio.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = Library(root / "library")
            project = root / "looks.json"
            y, x = np.indices((128, 256))
            source = np.stack((x, 2*y, x ^ y), axis=-1).astype(np.uint8)
            output = os.getenv("EP5_LUT_REPORT")
            if output:
                from ep5studio.app import sample_image
                from PIL import Image, ImageDraw, ImageFont
                source = np.array(sample_image())
            original = source.copy()
            tables = {}
            for label, order in (("RGB", (0, 1, 2)), ("BRG", (2, 0, 1))):
                rows = ["LUT_3D_SIZE 2"]
                for i in range(8):
                    rows.append(" ".join(str((i >> bit) & 1) for bit in order))
                path = root / (label + ".cube")
                path.write_bytes(("\n".join(rows) + "\n").encode("ascii"))
                look = library.import_file(path, input_encoding="srgb", output_encoding="srgb")
                tables[label] = look.id
                if output:
                    (Path(output) / path.name).write_bytes(path.read_bytes())
            with self.assertRaises(ValueError):
                library.import_bytes(b"LUT_3D_SIZE 2\n0 0 0\n")
            self.assertEqual(len(library.list_looks()), 2)

            frames = []
            for label, strength in (("RGB", 256), ("BRG", 128), ("BRG", 256), ("BRG", 0)):
                binding = Binding("pop-art-i", tables[label], label, strength)
                save_project(Project("Host", (binding,)), project)
                restored, = load_project(project).bindings
                self.assertEqual(restored, binding)
                table = Library(root / "library").table(restored.look_id)
                frame = preview_rgb8(source, table, restored.amount_q8)
                full = original if label == "RGB" else original[:, :, [2, 0, 1]]
                if strength == 128:
                    err = 2*frame.astype(int) - original - full
                    self.assertLessEqual(np.abs(err).max(), 2)
                else:
                    np.testing.assert_array_equal(frame, full if strength else original)
                np.testing.assert_array_equal(source, original)
                frames.append(frame)
            with self.assertRaises(ValueError):
                preview_rgb8(source, table, 257)
            if output:
                sheet = Image.new("RGB", (1328, 1008), "#101418")
                font = ImageFont.truetype(os.getenv("EP5_UI_FONT", "msyh.ttc"), 19)
                draw = ImageDraw.Draw(sheet)
                for i, title in enumerate(("RGB   /   100%", "BRG   /   50%",
                                           "BRG   /   100%", "Off   /   0%")):
                    x, y = 16 + 656*(i % 2), 8 + 496*(i // 2)
                    draw.text((x, y), title, fill="#d8dee6", font=font)
                    sheet.paste(Image.fromarray(frames[i]), (x, y+40))
                sheet.save(Path(output) / "lut-switch.png")
                jpeg = Path(output) / "brg-copy.jpg"
                Image.fromarray(frames[2]).save(jpeg, quality=95, subsampling=0)
                with Image.open(jpeg) as decoded:
                    pixels = np.array(decoded.convert("RGB"))
                    self.assertEqual(pixels.shape, original.shape)
                    self.assertLess(np.abs(pixels.astype(int) - frames[2]).mean(), 3)

    def test_plugin_on_studio_inputs(self):
        import json
        import shutil
        from tools.plugin_preview import plugin_frame
        from tools.replay_menu import build, sample_cubes

        if not os.getenv("EP5_HOST_ZIG") and not shutil.which("cc"):
            self.skipTest("needs cc or EP5_HOST_ZIG")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / ("lut.exe" if os.name == "nt" else "lut")
            build(exe, plugin=True)
            cubes = sample_cubes(root)
            nonlinear = root / "curve.cube"
            nodes = ["LUT_3D_SIZE 5"]
            for b, g, r in np.ndindex(5, 5, 5):
                nodes.append(f"{r*r/16} {g/4} {b*(4-r)/16}")
            nonlinear.write_text("\n".join(nodes)+"\n", encoding="ascii")
            cubes.append(nonlinear)
            # 12^3 tones, duplicated neighbours to isolate conversion, then
            # complementary neighbours to expose the 4:2:2 sharing loss.
            v = np.array([0, 1, 15, 16, 17, 63, 127, 128, 239, 240, 254, 255], dtype=np.uint8)
            grid = np.stack(np.meshgrid(v, v, v, indexing="ij"), -1).reshape(36, 48, 3)
            pairs = np.repeat(grid, 2, axis=1)
            edges = pairs.copy()
            edges[:, 1::2] = 255-grid
            cases = {"paired": pairs, "opposites": edges, "odd": edges[:, :-1]}
            log = {}
            library = Library(root/"library")
            for path in cubes:
                look = library.import_file(path, input_encoding="srgb", output_encoding="srgb")
                table = library.table(look.id)
                results = {}
                log[path.stem] = {"table_sha256": hashlib.sha256(table).hexdigest(),
                                  "cases": results}
                for name, pixels in cases.items():
                    original = pixels.copy()
                    for q in (0, 16, 128, 176, 256):
                        with self.subTest(table=path.stem, image=name, q8=q):
                            studio = preview_rgb8(pixels, table, q)
                            output, stats = plugin_frame(exe, pixels, table, q, studio)
                            results[f"{name}-{q}"] = stats
                            np.testing.assert_array_equal(pixels, original)
                            self.assertEqual(stats["rgb_sampler_vs_studio"]["max"], 0)
                            self.assertEqual(stats["width_pad"], pixels.shape[1] % 2)
                            self.assertEqual(output.shape, pixels.shape)
                            if not q or path.stem == "RGB":
                                self.assertTrue(stats["packed_unchanged"])
                                np.testing.assert_array_equal(output, pixels)
                            elif name == "opposites" and path.stem == "BRG":
                                # Every pair is neutral after shared chroma. A permutation
                                # cannot recover the lost hues, even at full strength.
                                self.assertTrue(stats["packed_unchanged"])
                                self.assertFalse(stats["rgb_bypass"])
                                self.assertGreater(stats["output_vs_studio"]["max"], 100)
                            else:
                                self.assertFalse(stats["packed_unchanged"])
                            if name == "paired":
                                self.assertLessEqual(stats["output_vs_studio"]["max"], 8)
            if os.getenv("EP5_BRIDGE_DIR"):
                folder = Path(os.environ["EP5_BRIDGE_DIR"])
                (folder/"matrix.json").write_text(json.dumps(log, indent=2), encoding="utf8")
                shutil.copyfile(nonlinear, folder/"curve.cube")
