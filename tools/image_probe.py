#!/usr/bin/env python3
"""Inspect stock E-P5 descriptor and JPEG request instructions offline."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.native_probe import MAIN_SHA256, REVISION, build_probe


def run_image_probe(image):
    image = Path(image).resolve()
    if hashlib.sha256(image.read_bytes()).hexdigest() != MAIN_SHA256:
        raise ValueError("decoded E-P5 main SHA-256 mismatch")
    build = ROOT / "build/image-probe"
    runner = build_probe(ROOT / "tools/ep5_image_probe.c", build)
    result = subprocess.run([str(runner), str(image)], capture_output=True, text=True, timeout=10, check=True)
    report = json.loads(result.stdout)
    for entry, offset in zip(report["fields"], [0, 4, *range(8, 28, 2), 28], strict=True):
        entry["label"] = entry["label"].strip()
        entry["offset"] = offset
    paths = [ROOT / "tools/ep5_image_probe.c", ROOT / "tools/image_probe.py",
             ROOT / "tools/native_probe.py", build / "cpu.c", build / "isa.inc", runner]
    report.update(main_sha256=MAIN_SHA256, cpu_source_revision=REVISION, entry="0x7e40fba4",
                  frame=dict(register_mask=32, bytes=8), physical_camera_test=False,
                  models=["log header/value sinks return using native frame [a2],16", "synthetic descriptor, read-only"],
                  not_tested=["actual pixel buffer", "0x302 byte order", "YCbCr colour matrix/range", "cache", "residency"],
                  dependencies_sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths})
    return report


def run_art_handoff(image):
    image = Path(image).resolve()
    if hashlib.sha256(image.read_bytes()).hexdigest() != MAIN_SHA256:
        raise ValueError('decoded E-P5 main SHA-256 mismatch')
    build = ROOT / 'build/art-handoff'
    runner = build_probe(ROOT / 'tools/ep5_image_probe.c', build)
    cases = []
    for mode in ('art-full', 'art-small', 'art-crop', 'art-full-intermediate'):
        result = subprocess.run([str(runner), str(image), mode], capture_output=True, text=True, timeout=10, check=True)
        cases.append(dict(name=mode, **json.loads(result.stdout)))
    jpeg_completion = {}
    for mode in ('jpeg-success', 'jpeg-status-error', 'jpeg-wait-error', 'jpeg-setup-error'):
        result = subprocess.run([str(runner), str(image), mode], capture_output=True, text=True, timeout=10)
        if result.returncode:
            raise RuntimeError(f'{mode}: probe exited {result.returncode}\n{result.stderr}')
        jpeg_completion[mode] = json.loads(result.stdout)
    paths = [ROOT / 'tools/ep5_image_probe.c', ROOT / 'tools/image_probe.py',
             ROOT / 'tools/native_probe.py', build / 'cpu.c', build / 'isa.inc', runner]
    return dict(main_sha256=MAIN_SHA256, cpu_source_revision=REVISION, cases=cases,
                jpeg_completion=jpeg_completion,
                entry='0x7e3ed85c', frame=dict(register_mask=0xb0, bytes=56),
                codec='0x7e3f4884', codec_call='0x7e3ed8d1', codec_frame=dict(register_mask=0xf0, bytes=16),
                globals=dict(buffer='0x605f455c', geometry='0x605f4560'), physical_camera_test=False,
                models=['REC log returns with [d2,a2],12',
                        'first pass captures the 40-byte request and returns the synthetic status 0x1234',
                        'second pass runs the stock codec entry with that request',
                        'for direct routing, common settings are a no-op and only the two known parameter reads return fixtures',
                        'ART buffer globals are synthetic read-only inputs; codec may update context width and height',
                        'JPEG completion cases reuse the full-size descriptor produced by the stock ART codec path, then execute driver dispatch at 0x7e208630, wait at 0x7e208edf, status readback, abort and cleanup calls',
                        'driver setup/start/cleanup/abort/log, lock and event delivery are fixtures; no hardware is accessed'],
                not_tested=['actual image production', 'buffer format/colour', 'normal-still routing', 'cache',
                            'intermediate processing', 'live IRQ or device completion',
                            'code residency', 'JPEG encoding', 'camera installation/recovery'],
                dependencies_sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths})


def primary_source_evidence(rom):
    """Read stock call operands shared by primary JPEG and ORF image setup."""
    base = 0x7e101020
    paths = {}
    for name, pc, load in (("direct", 0x7e3f345d, 3), ("conversion", 0x7e3f3197, 3),
                           ("orf", 0x7e3f9510, 3), ("raw_edit", 0x7e3f2809, 2)):
        start = pc - base
        # Load context +28 via a2/a3, resolve the handle, then resolve its address.
        if (rom[start:start+4] != bytes((0xf8, load, 0x1c, 0xdd)) or
                rom[start+8:start+12] != bytes.fromhex("00 18 1c dd") or
                rom[start+16:start+18] != bytes.fromhex("f0 2c")):
            raise ValueError(f"unexpected source lookup in {name}")
        paths[name] = [hex(pc + i + struct.unpack_from("<i", rom, start + i + 1)[0]) for i in (3, 11)]
    return dict(context_handle_offset=28, lookup_calls=paths,
                note="Shared resolver and handle field. This does not establish the live pixel format.")


def run_primary_jpeg(image):
    image = Path(image).resolve()
    rom = image.read_bytes()
    if hashlib.sha256(rom).hexdigest() != MAIN_SHA256:
        raise ValueError("decoded E-P5 main SHA-256 mismatch")
    runner = build_probe(ROOT / "tools/ep5_image_probe.c", ROOT / "build/primary-jpeg")
    result = subprocess.run([str(runner), str(image), "primary-jpeg"],
                            capture_output=True, text=True, timeout=10, check=True)
    cases = json.loads(result.stdout)
    conversion = subprocess.run([str(runner), str(image), "still-conversion"],
                                capture_output=True, text=True, timeout=10, check=True)
    for case in cases:
        if not case["conversion_output"]:
            case["conversion_output"] = None
            case["release_after_conversion_error"] = None
            case["release_after_jpeg_return"] = None
        if not case["driver_source"]:
            case["driver_source"] = None
            case["driver_input_geometry"] = None
            case["output_geometry"] = None
        if not case["intermediate_branch"]:
            case["requested_bytes"] = None
    return dict(main_sha256=MAIN_SHA256, cpu_source_revision=REVISION, physical_camera_test=False,
                scope="Bounded stock instruction segments inside REC JPG prim, before hardware I/O",
                settings_offsets=dict(ucExpose=87, ucType=107, shSv=70),
                driver_input_geometry_fields=["input memory width (pixels)", "input used width", "input used height"],
                source_evidence=primary_source_evidence(rom),
                raw_edit_conversion=dict(**json.loads(conversion.stdout),
                                         scope="Stock RAW-edit fallback caller and still-conversion descriptor setup",
                                         modeled="Two resolved addresses; no live conversion, submission or file output"),
                executed=["common geometry builder prologue and ROM geometry stores",
                          "settings predicate and branch", "stock geometry table lookup and allocation size",
                          "conversion descriptor setup", "JPEG submission descriptor through driver entry",
                          "stock release call arguments after conversion error and after successful JPEG return"],
                models=["synthetic shot, controls, geometry selector and resolved input address 0x12000000",
                        "allocator returns a different synthetic buffer in each positive case",
                        "separate experiments supply conversion status 0x1234 or 0 and JPEG return 0",
                        "synchronization, logging and config services modeled or skipped; release stops at pool entry"],
                not_tested=["which camera modes reach the routine", "actual conversion, pixel layout or colour range",
                            "cache ownership and timing", "LUT execution on camera", "encoded image or SD installation"],
                null_fields="No observation for this field in this run. A measured zero-byte request is retained.",
                cases=cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--art-handoff', action='store_true', help='trace a stock ART request to the JPEG driver boundary')
    modes.add_argument('--primary-jpeg', action='store_true', help='trace both stock primary JPEG source paths')
    args = parser.parse_args()
    if args.primary_jpeg:
        report = run_primary_jpeg(args.image)
    elif args.art_handoff:
        report = run_art_handoff(args.image)
    else:
        report = run_image_probe(args.image)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
