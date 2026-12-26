"""Run the host LUT plugin on a full-range BT.601 YUYV copy, never on the source."""
import hashlib
import struct
import subprocess

import numpy as np

from ep5studio.preview import preview_rgb8
from ep5studio.wire import TABLE_BYTES


def quantize(values):
    return np.clip(np.floor(values + 0.5), 0, 255).astype(np.uint8)


def pack(rgb):
    r, g, b = rgb.astype(np.float64).transpose(2, 0, 1)
    y = .299*r + .587*g + .114*b
    cb = (b-y) / 1.772 + 128
    cr = (r-y) / 1.402 + 128
    return quantize(np.stack((y[:, ::2], (cb[:, ::2]+cb[:, 1::2])/2,
                              y[:, 1::2], (cr[:, ::2]+cr[:, 1::2])/2), axis=2))


def decode(packed):
    y = packed[:, :, ::2].reshape(len(packed), -1).astype(np.float64)
    cb = packed[:, :, 1].repeat(2, axis=1).astype(np.float64) - 128
    cr = packed[:, :, 3].repeat(2, axis=1).astype(np.float64) - 128
    return quantize(np.stack((y + 1.402*cr, y - .344136*cb - .714136*cr, y + 1.772*cb), axis=2))


def error(a, b):
    diff = np.abs(a.astype(np.int16) - b)
    return {"max": int(diff.max()), "mae": round(float(diff.mean()), 6),
            "different_pixels": int(np.any(diff, axis=2).sum())}


def plugin_frame(exe, pixels, table, amount, studio):
    if (pixels.ndim != 3 or pixels.shape[2] != 3 or pixels.dtype != np.uint8 or
            not 1 <= pixels.shape[0] <= 4096 or not 1 <= pixels.shape[1] <= 4096 or
            len(table) != TABLE_BYTES or type(amount) is not int or not 0 <= amount <= 256):
        raise ValueError("invalid RGB8 image, 17-grid table or Q8 amount")
    width = pixels.shape[1]
    padded = np.pad(pixels, ((0, 0), (0, width % 2), (0, 0)), mode="edge")
    h, w, _ = padded.shape
    yuv = pack(padded)
    payload = struct.pack("<III", w, h, amount) + table + padded.tobytes() + yuv.tobytes()
    raw = subprocess.run([str(exe)], input=payload, capture_output=True,
                         check=True, timeout=30).stdout
    if len(raw) != w*h*5:
        raise RuntimeError("incomplete plugin response")
    after = np.frombuffer(raw, np.uint8, w*h*2).reshape(yuv.shape)
    control = np.frombuffer(raw, np.uint8, offset=w*h*2).reshape(h, w, 3)[:, :width]
    initial = decode(yuv)[:, :width]
    decoded = decode(after)[:, :width]
    same = np.array_equal(yuv, after)
    # Opposite colours can also yield an unchanged packed frame. Only bypass
    # display conversion for Off or an explicitly verified identity table.
    b, g, r = np.indices((17, 17, 17))
    identity = np.rint(np.stack((r, g, b), -1) * (65535/16)).astype("<u2").tobytes()
    bypass = not amount or table == identity
    if bypass and not same:
        raise RuntimeError("unexpected change on an identity/bypass frame")
    output = pixels.copy() if bypass else decoded
    report = {"packed_unchanged": same, "rgb_bypass": bypass, "q8": amount, "width_pad": width % 2,
              "rgb_sampler_vs_studio": error(control, studio),
              "input_422_roundtrip": error(initial, pixels),
              "raw_decoded_vs_studio": error(decoded, studio),
              "decoded_vs_studio_on_422": error(decoded, preview_rgb8(initial, table, amount)),
              "output_vs_studio": error(output, studio),
              "output_rgb_sha256": hashlib.sha256(output.tobytes()).hexdigest()}
    return output, report
