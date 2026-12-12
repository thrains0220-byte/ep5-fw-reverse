#!/usr/bin/env python3
"""Hash-guarded, read-only E-P5 video evidence. No camera I/O or firmware output."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import struct

ROOT = Path(__file__).resolve().parents[1]
BASE = 0x7E101020
MAIN_SHA256 = "dfe255e4d5a43329712c1fdfd6861ee1f3ef54a268b6096628bf045d8cc590df"
DEFAULT = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"


def inspect(data: bytes) -> dict:
    digest = hashlib.sha256(data).hexdigest()
    if digest != MAIN_SHA256:
        raise ValueError("requires exact decoded stock E-P5 1.8 MAIN")

    def read(address, length):
        offset = address - BASE
        if offset < 0 or offset + length > len(data):
            raise ValueError(f"out of image: {address:#x}")
        return data[offset:offset + length]

    def require(address, expected):
        if read(address, len(expected)) != expected:
            raise ValueError(f"unexpected bytes at {address:#x}")

    def string(address):
        offset = address - BASE
        return data[offset:data.index(b"\0", offset, offset + 256)].decode("ascii")

    def refs(address):
        # Raw literal candidates only: these can occur in data, and do not
        # establish reachability or all computed/address-relative references.
        return [hex(BASE + match.start()) for match in
                re.finditer(re.escape(struct.pack("<I", address)), data)]

    # Exact original instruction boundaries, checked against MN103 objdump.
    # A byte guard proves this static observation, not hardware acceptance.
    checks = [
        (0x7E3B4FB5, "f041a005c814a006c810a003c854a004c905cc9500ccdF00",
         "QT quality selector: 5/6 -> FHD, 3 -> HD, 4 -> VGA, else error"),
        (0x7E3B4FE7, "fc812c978560", "input frame-rate field = same D0 as nominal output field"),
        (0x7E3B4FDE, "2cb50bfc81f8968560", "FHD frame-rate value 2997 -> 0x608596f8; units inferred with official 29.97p"),
        (0x7E3B4FED, "2c8007fc8100978560", "FHD width 1920 -> 0x60859700"),
        (0x7E3B4FF6, "2c3804fc8104978560", "FHD height 1080 -> 0x60859704"),
        (0x7E3B5035, "2c0005fc8100978560", "HD width 1280"),
        (0x7E3B503E, "2cd002fc8104978560", "HD height 720"),
        (0x7E3B507C, "2c8002fc8100978560", "VGA width 640"),
        (0x7E3B5085, "2ce001fc8104978560", "VGA height 480"),
        (0x7E3B50DD, "2d8007fc8508978560", "max width 1920 -> 0x60859708"),
        (0x7E3B50E6, "2d3804fc850c978560", "max height 1080 -> 0x6085970c"),
        (0x7E3B4E88, "fcddf0968560fcdc1c96856085e6db7151605044d9",
         "copy 26 words of video parameters from 0x608596f0 to 0x6085961c"),
        (0x7E3B5E9A, "fca52c968560", "width log loads 0x6085962c"),
        (0x7E3B5EB1, "fca530968560", "height log loads 0x60859630"),
        (0x7E3B5EC8, "fca534968560", "max-width log loads 0x60859634"),
        (0x7E3B5EDF, "fca538968560", "max-height log loads 0x60859638"),
        (0x7E31CDD0, "fcdc59cb4a7e8006", "FULL label associated with mode ID 6"),
        (0x7E31CDFD, "fcd088cb4a7e", "sensor lookup uses table 0x7e4acb88"),
        (0x7E31CE0A, "af08", "sensor lookup scans eight records"),
        (0x7E31C183, "f86006", "sensor table +6 is consumed as u16, semantic not fully decoded"),
    ]
    byte_checks = []
    for address, expected_hex, meaning in checks:
        expected = bytes.fromhex(expected_hex)
        require(address, expected)
        byte_checks.append({"address": hex(address), "bytes": expected.hex(), "observation": meaning})

    labels = {}
    for address, expected in [
        (0x7E4FB6AA, "[AVCHD] ulHsize"),
        (0x7E4FB6C7, "[AVCHD] ulVsize"),
        (0x7E4FB6E4, "[AVCHD] ulMaxHsize"),
        (0x7E4FB701, "[AVCHD] ulMaxVsize"),
        (0x7E4ACB59, "        MOVIE_FULL"),
    ]:
        text = string(address)
        if not text.startswith(expected):
            raise ValueError(f"unexpected label at {address:#x}")
        labels[hex(address)] = {"text": text, "raw_pointer_candidates": refs(address)}

    sensor_records = []
    for index in range(8):
        address = 0x7E4ACB88 + index * 72
        raw = read(address, 72)
        mode_id = struct.unpack_from("<I", raw)[0]
        if mode_id != index:
            raise ValueError("unexpected sensor table mode ID")
        sensor_records.append({"address": hex(address), "mode_id": mode_id,
                               "u16_at_6": struct.unpack_from("<H", raw, 6)[0],
                               "u32_at_8": struct.unpack_from("<I", raw, 8)[0],
                               "bytes": raw.hex()})

    strings = []
    pattern = re.compile(r"CAM_SENSOR_MODE_MOVIE|CAM_SENSOR_MODE_STILL|mov_func_H264|mov dump|dump all.*(YUV|video)|YCC420", re.I)
    for match in re.finditer(rb"[\x20-\x7e]{6,}", data):
        text = match.group().decode("ascii")
        if pattern.search(text):
            strings.append({"address": hex(BASE + match.start()), "text": text})

    geometry = {}
    for width, height in [(1920, 1080), (1280, 720), (3840, 2160), (4096, 2160), (4608, 3456)]:
        geometry[f"{width}x{height}"] = {}
        for fmt in ("<HH", "<II"):
            signature = struct.pack(fmt, width, height)
            geometry[f"{width}x{height}"][fmt] = [hex(BASE + m.start()) for m in
                                                    re.finditer(re.escape(signature), data)]

    pixels = 3840 * 2160
    budgets = {"uhd_pixels_per_frame": pixels,
               "packed_raw12_or_yuv420_8_frame_bytes": pixels * 3 // 2,
               "yuv422_8_frame_bytes": pixels * 2,
               "yuv422_8_three_frame_bytes": pixels * 2 * 3,
               "packed_raw12_30fps_bytes_per_second": pixels * 3 // 2 * 30,
               "packed_raw12_24fps_bytes_per_second": pixels * 3 // 2 * 24,
               "yuv422_8_30fps_bytes_per_second": pixels * 2 * 30}
    return {
        "main_sha256": digest, "main_size": len(data), "cpu_base": hex(BASE),
        "scope": "static fixed-input observations and arithmetic; no ISP, codec, sensor, task scheduling or hardware execution",
        "camera_accessed": False, "flashable_output_created": False,
        "byte_checks": byte_checks, "encoder_field_labels": labels,
        "sensor_records": sensor_records,
        "sensor_record_limit": "+6 is a rate-like consumed value, not a proved FPS or physical ceiling; FULL ID6 has 10, STILL ID7 has 1",
        "video_debug_strings": strings,
        "adjacent_little_endian_geometry_candidates": geometry,
        "geometry_search_limit": "only adjacent width,height HH/II in MAIN, excludes computed/separate/other-block representations; absence is not hardware proof",
        "theoretical_budgets": budgets,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main", type=Path, default=DEFAULT)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = inspect(args.main.read_bytes())
    report["inspector_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(json.dumps({"main_sha256": report["main_sha256"], "byte_checks": len(report["byte_checks"]),
                      "sensor_records": len(report["sensor_records"]), "out": str(args.out),
                      "physical_camera_test": False}, ensure_ascii=False))


if __name__ == "__main__":
    main()
