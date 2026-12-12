import itertools
from pathlib import Path
import tempfile
import unittest

import numpy as np
from PIL import Image

from tools.compare_capture_frame import compare_capture, sampled_semiplanar
from tools.render_sd_photo import frame_from_image


class CaptureFrameTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.frame = Path(temp.name) / "scene.yuv"
        self.jpeg = Path(temp.name) / "scene.jpg"
        self.w, self.h = 128, 96
        rng = np.random.default_rng(2044)
        patches = rng.integers(15, 241, (self.h//8, self.w//8, 3), dtype=np.uint8)
        self.scene = np.repeat(np.repeat(patches, 8, axis=0), 8, axis=1)

    def reference(self, scene):
        Image.fromarray(scene).save(self.jpeg, quality=98, subsampling=0)

    def test_all_sixteen_layouts_with_padded_rows(self):
        self.reference(self.scene)
        # Independent forward encoders. Full-range BT.601 uses the existing
        # renderer fixture; BT.709 comes from RGB-to-YCbCr coefficients.
        rgb = self.scene.astype(float) / 255
        for matrix, limits in itertools.product(("BT.601","BT.709"), ("full","limited")):
            if matrix == "BT.601":
                data = frame_from_image(Image.fromarray(self.scene))
                canon = np.frombuffer(data, np.uint8).reshape(self.h, self.w//2, 4).copy()
            else:
                y = np.dot(rgb, [0.2126,0.7152,0.0722])
                u = np.dot(rgb, [-0.114572,-0.385428,0.5]).reshape(self.h,-1,2).mean(axis=-1)
                v = np.dot(rgb, [0.5,-0.454153,-0.045847]).reshape(self.h,-1,2).mean(axis=-1)
                canon = np.rint(np.stack((255*y[:,::2],128+255*u,255*y[:,1::2],128+255*v),
                                         axis=-1)).clip(0,255).astype(np.uint8)
            if limits == "limited":
                canon[...,::2] = np.rint(canon[...,::2] * (219/255) + 16)
                canon[...,1::2] = np.rint((canon[...,1::2].astype(float)-128) * (224/255) + 128)
            for order, sequence in (("YUYV",[0,1,2,3]),("UYVY",[1,0,3,2]),
                                    ("YVYU",[0,3,2,1]),("VYUY",[3,0,1,2])):
                with self.subTest(order=order, matrix=matrix, limits=limits):
                    stride = self.w*2 + 12
                    rows = np.full((self.h,stride), 91, dtype=np.uint8)
                    rows[:,:self.w*2] = canon[...,sequence].reshape(self.h,-1)
                    self.frame.write_bytes(rows.tobytes()[:-12])
                    report = compare_capture(self.frame, self.jpeg, self.w, self.h, stride)
                    self.assertEqual(report["candidate"], dict(order=order,matrix=matrix,range=limits),
                                     report["reasons"])

    def test_gray_weak_colour_wrong_frame_and_local_mismatch(self):
        gray = np.repeat(self.scene[:,:,:1], 3, axis=2)
        weak = gray.copy()
        weak[:,:,0] = weak[:,:,0] + 2
        partial = self.scene.copy()
        partial[:self.h//2,:self.w//2] = 255 - partial[:self.h//2,:self.w//2]
        for frame, ref, reason in ((gray,gray,"insufficient_luma_or_colour_signal"),
                                   (weak,weak,"insufficient_luma_or_colour_signal"),
                                   (self.scene,np.roll(self.scene,16,axis=1),"poor_same_frame_fit"),
                                   (self.scene,partial,"poor_same_frame_fit")):
            with self.subTest(reason=reason):
                self.reference(ref)
                self.frame.write_bytes(frame_from_image(Image.fromarray(frame)))
                report = compare_capture(self.frame, self.jpeg, self.w, self.h)
                self.assertIsNone(report["candidate"])
                self.assertIn(reason, report["reasons"])

    def test_reject_unaligned_dimensions_and_truncated_file(self):
        self.reference(self.scene)
        data = frame_from_image(Image.fromarray(self.scene))
        for w,h,stride,buf in ((self.w+1,self.h,None,data),(self.w,self.h,self.w*2-1,data),
                               (self.w,self.h,None,data[:-1]),(self.w//2,self.h,None,data[:len(data)//2])):
            self.frame.write_bytes(buf)
            with self.assertRaises(ValueError):
                compare_capture(self.frame,self.jpeg,w,h,stride)

    def test_semiplanar_formats_ranges_and_matrices_with_independent_strides(self):
        self.reference(self.scene)
        for matrix, kr, kb in (("BT.601", .299, .114), ("BT.709", .2126, .0722)):
            for storage, limits, reverse in itertools.product(("NV16", "NV12"), ("full", "limited"),
                                                              (False, True)):
                with self.subTest(storage=storage, limits=limits, reverse=reverse, matrix=matrix):
                    scene = self.scene.astype(np.int16)
                    if storage == "NV16":
                        # Give odd rows distinct chroma so NV12 cannot discard them.
                        scene[1::2,:,0] += 24
                        scene[1::2,:,2] -= 24
                    scene = scene.clip(0,255).astype(np.uint8)
                    self.reference(scene)
                    rgb = scene.astype(float)
                    y = rgb @ np.array([kr, 1-kr-kb, kb])
                    cb = (rgb[...,2] - y) / (2*(1-kb))
                    cr = (rgb[...,0] - y) / (2*(1-kr))
                    lines = 2 if storage == "NV12" else 1
                    uv = np.stack((cb,cr),axis=-1)
                    uv = uv.reshape(self.h//lines, lines, self.w//2, 2, 2).mean(axis=(1,3))
                    if reverse:
                        uv = uv[...,::-1]
                    y_codes = y * (219/255) + 16 if limits == "limited" else y
                    uv = uv * (224/255) + 128 if limits == "limited" else uv + 128
                    y_stride, uv_stride = self.w+10, self.w+18
                    offset = self.h*y_stride + 24
                    # The planes have different pitch and an explicit inter-plane gap.
                    raw = np.full(offset + uv_stride*(self.h//lines), 231, np.uint8)
                    y_plane = np.ndarray((self.h,y_stride),np.uint8,buffer=raw)
                    y_plane[:,:self.w] = np.rint(y_codes).clip(0,255).astype(np.uint8)
                    uv_plane = np.ndarray((self.h//lines,uv_stride),np.uint8,buffer=raw,offset=offset)
                    uv_plane[:,:self.w] = np.rint(uv).clip(0,255).astype(np.uint8).reshape(self.h//lines,self.w)
                    self.frame.write_bytes(raw.tobytes()[:-18])
                    report = compare_capture(self.frame,self.jpeg,self.w,self.h,y_stride,storage=storage,
                                             chroma_stride=uv_stride,chroma_offset=offset)
                    order = ("NV21" if storage=="NV12" else "NV61") if reverse else storage
                    self.assertEqual(report["candidate"],dict(order=order,range=limits,matrix=matrix),
                                     report["reasons"])
                    self.assertEqual(report["chroma_offset"],offset)
                    self.assertEqual(report["chroma_stride"],uv_stride)

    def test_semiplanar_invalid_geometry_rejected_before_sampling(self):
        self.reference(self.scene)
        self.frame.write_bytes(bytes(self.w*self.h*2))
        for storage, kwargs in (
                ("NV12",dict(chroma_offset=self.w*self.h-1)),
                ("NV16",dict(chroma_stride=self.w-1)),
                ("NV12",dict(chroma_stride=self.w+2)),
                ("packed422",dict(chroma_offset=self.w*self.h)),
                ("other",{})):
            with self.subTest(storage=storage,kwargs=kwargs),self.assertRaises(ValueError):
                compare_capture(self.frame,self.jpeg,self.w,self.h,storage=storage,**kwargs)

    def test_nv12_odd_height_last_chroma_row_and_wrong_reference(self):
        scene = self.scene[:-1].copy()
        scene[-1] = [180,70,210]
        h = scene.shape[0]
        self.reference(scene)
        rgb = scene.astype(float)
        y = rgb @ np.array([.299,.587,.114])
        uv = np.stack(((rgb[...,2]-y)/1.772,(rgb[...,0]-y)/1.402),axis=-1)
        # Replicate the last source row for the final 4:2:0 block.
        uv = np.concatenate((uv,uv[-1:]),axis=0).reshape((h+1)//2,2,self.w//2,2,2).mean(axis=(1,3))
        raw = np.concatenate((np.rint(y).astype(np.uint8).reshape(-1),
                              np.rint(uv+128).astype(np.uint8).reshape(-1)))
        self.frame.write_bytes(raw.tobytes())
        pairs = sampled_semiplanar(raw,np.array([0]),np.array([h-1]),self.w,
                                    "NV12",self.w,self.w*h)
        np.testing.assert_array_equal(pairs[0,2:],np.rint(uv[-1,0]+128))
        report = compare_capture(self.frame,self.jpeg,self.w,h,storage="NV12")
        self.assertEqual(report["candidate"],dict(order="NV12",range="full",matrix="BT.601"))
        self.reference(np.roll(scene,16,axis=1))
        report = compare_capture(self.frame,self.jpeg,self.w,h,storage="NV12")
        self.assertIsNone(report["candidate"])
        self.assertIn("poor_same_frame_fit",report["reasons"])

    def test_length_compatible_wrong_or_ambiguous_chroma_layout_is_uncertain(self):
        # Both NV16/pitch W and NV12/pitch 2W occupy the same byte count.
        for shift in (0,5):
            scene = self.scene.astype(np.int16)
            scene[1::2,:,0] += shift
            scene[1::2,:,2] -= shift
            scene = scene.clip(0,255).astype(np.uint8)
            self.reference(scene)
            rgb = scene.astype(float)
            y = rgb @ np.array([.299,.587,.114])
            uv = np.stack(((rgb[...,2]-y)/1.772,(rgb[...,0]-y)/1.402),axis=-1)
            uv = uv.reshape(self.h,self.w//2,2,2).mean(axis=2)
            raw = np.concatenate((np.rint(y).astype(np.uint8).reshape(-1),
                                  np.rint(uv+128).astype(np.uint8).reshape(-1)))
            self.frame.write_bytes(raw.tobytes())
            report = compare_capture(self.frame,self.jpeg,self.w,self.h,storage="NV12",
                                     chroma_stride=self.w*2)
            self.assertIsNone(report["candidate"])
            self.assertEqual({r["storage"] for r in report["rankings"]},{"NV12","NV16"})
            if shift:
                self.assertIn("declared_chroma_layout_is_not_best",report["reasons"])
            else:
                self.assertIn("ambiguous_runner_up",report["reasons"])
