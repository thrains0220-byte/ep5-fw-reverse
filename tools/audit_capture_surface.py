"""Compare native E-P5 colour writes and image input controls with the full-size ART JPEG route."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.native_probe import MAIN_SHA256, REVISION, build_probe

MAIN = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"
PHOTO = ROOT / "build/card-backup-20261113/DCIM/100OLYMP/PB130080.JPG"

SNAPSHOT_SIZES = {"descriptor_prefix": 196, "driver": 8760, "input_params": 512, "preset_opcodes": 60}


def colour_input_evidence(snapshots, colours):
    """Keep every difference. Only a few of the control fields have known semantics."""
    widths = {"descriptor_prefix": 1, "driver": 4, "input_params": 1, "preset_opcodes": 1}
    compared = {}
    for name, size in SNAPSHOT_SIZES.items():
        still = snapshots.get(("still", name), b"")
        movie = snapshots.get(("movie", name), b"")
        if len(still) != size or len(movie) != size:
            raise ValueError(f"incomplete paired snapshot: {name}")
        step = widths[name]
        differences = []
        for pos in range(0, size, step):
            a = int.from_bytes(still[pos:pos+step], "little")
            b = int.from_bytes(movie[pos:pos+step], "little")
            if a != b:
                differences.append(dict(offset=pos, still=a, movie=b))
        compared[name] = dict(bytes=size, value_bytes=step, differences=differences,
                              still_sha256=sha256(still).hexdigest(), movie_sha256=sha256(movie).hexdigest())

    expected = {(255, 0, 0): "4c544cff", (0, 0, 255): "1dff1d6b", (0, 255, 0): "952b9515",
                (0, 0, 0): "00800080", (255, 255, 255): "ff80ff80"}
    if colours != expected:
        raise ValueError("unexpected native MOV colour stores")
    inputs = {}
    for route in ("still", "movie"):
        job = snapshots[route, "descriptor_prefix"]
        driver = snapshots[route, "driver"]
        words = [int.from_bytes(driver[i:i+4], "little") for i in range(3040, 3184, 4)]
        inputs[route] = dict(source=int.from_bytes(job[0:4], "little"), job=job[194],
                             descriptor_flags_84=int.from_bytes(job[84:88], "little"),
                             memory_width=int.from_bytes(job[106:108], "little"),
                             used_height=int.from_bytes(job[110:112], "little"),
                             input_words_le=words, input_format=words[100//4], row_bytes=words[84//4])
    return dict(
        source_pixels=[dict(rgb=list(rgb), pair_bytes_hex=value) for rgb, value in colours.items()],
        original_routines=dict(movie_colour_arithmetic="0x7e3baa9e", movie_pair_store="0x7e3bab2a",
                               movie_source_field_store="0x7e3bab33", movie_job_store="0x7e3babb5",
                               preset_selector="0x7e234495", movie_preset="0x7e238877", still_preset="0x7e2384b8",
                               input_setup_start="0x7e20c31a", input_builder_entry="0x7e20c42e",
                               stride_store="0x7e20c58d", input_builder_return="0x7e20c7f2",
                               flag_test="0x7e20c463", flag_store="0x7e20c471"),
        inputs=inputs, input_words_base_in_driver=3040,
        input_word_differences=[dict(offset=i*4, still=x, movie=y) for i, (x, y) in
                                enumerate(zip(inputs["still"]["input_words_le"], inputs["movie"]["input_words_le"]))
                                if x != y],
        snapshots=compared,
        scope="Each MOV colour was written by the original CPU into all 1,024 words of an allocated "
              "fixture surface. Allocation and its logger are modeled. The five original 196-byte "
              "descriptor prefixes match. The red descriptor is passed in place to the same preset "
              "selector and input builder used for the full-size ART JPEG. The fixture compares the "
              "complete modeled driver state, parameters, opcode lists and descriptor prefixes. "
              "Other route settings differ, including input-block offset 140. Its value is one when "
              "bit 28 is clear in descriptor word +84, zero when set. The hardware meaning is unknown. "
              "A later byte swap or range conversion, ISP output range, transfer function and chroma "
              "siting remain unverified. No pixel from the developed full-size frame was sampled.")


def cpu_results():
    if sha256(MAIN.read_bytes()).hexdigest() != MAIN_SHA256:
        raise ValueError("unexpected stock E-P5 1.8 MAIN")
    if os.name == "nt":
        # build_probe uses the pinned upstream CPU and a POSIX C compiler.
        out = subprocess.check_output(["wsl.exe", "--cd", str(ROOT), "-e", "env",
                                       "PYTHONDONTWRITEBYTECODE=1", "python3",
                                       "tools/audit_capture_surface.py", "--native-only"],
                                      timeout=180)
        return json.loads(out)
    with TemporaryDirectory(prefix="ep5-capture-surface-") as tmp:
        runner = build_probe(ROOT / "tests/native_capture_surface_probe.c", Path(tmp))
        lines = subprocess.check_output([str(runner), str(MAIN)], text=True, timeout=30).splitlines()
    rows, strides, full, boot, preset = [], [], None, None, None
    snapshots, colours = {}, {}
    for line in lines:
        kind, *values = line.split()
        if kind == "snapshot":
            route, part, hexadecimal = values
            if route not in ("still", "movie") or part not in SNAPSHOT_SIZES or (route, part) in snapshots:
                raise ValueError("unexpected or repeated native driver snapshot")
            snapshots[route, part] = bytes.fromhex(hexadecimal)
            continue
        if kind == "movcolor":
            r, g, b, word = map(int, values)
            if (r, g, b) in colours:
                raise ValueError("repeated MOV colour")
            colours[r, g, b] = word.to_bytes(4, "little").hex()
            continue
        if kind == "bootdata":
            source, destination, size, rom = map(int, values)
            if boot is not None or (source, destination, size, rom) != (0x4074e000, 0xa02a9b40, 0x1c3e4, 0x7e58f000):
                raise ValueError("unexpected original initialized-data copy")
            boot = dict(flash_source=source, destination=destination, bytes=size, main_cpu_source=rom,
                        source_sha256=sha256(MAIN.read_bytes()[rom-0x7e101020:rom-0x7e101020+size]).hexdigest())
            continue
        if kind == "fullpreset":
            config, row_bytes, reads = map(int, values)
            if preset is not None or config != 4 or row_bytes != 9216 or reads < 1:
                raise ValueError("unexpected genuine descriptor preset/stride")
            preset = dict(input_configuration=config, row_bytes=row_bytes, initialized_data_reads=reads)
            continue
        if kind == "stride":
            width, denominator, blocks, stride = map(int, values)
            if denominator != 32 or blocks != 1 or stride != (width // 32) * 64:
                raise ValueError("unexpected original input stride")
            strides.append(dict(pixel_width=width, pixel_block=denominator,
                                block_factor=blocks, row_bytes=stride))
            continue
        if kind == "full":
            source, job, width, height = map(int, values)
            if full is not None or job != 19 or source != 0x12000000 or (width,height) != (4608,3456):
                raise ValueError("unexpected full-size descriptor")
            full = dict(source=source, job=job, memory_pixel_width=width, used_height=height)
            continue
        if kind != "thumbnail":
            raise ValueError("unrecognized native surface result")
        aspect, t, b, l, r, writes, small_job, full_job = map(int, values)
        if (small_job != 19 or full_job != small_job or
                writes != ((t+b)*160 + (120-t-b)*(l+r)) // 2):
            raise ValueError("unexpected native border or selector result")
        rows.append({"aspect_setting": aspect, "top_bottom_left_right": [t, b, l, r],
                     "32bit_store_count": writes, "thumbnail_job": small_job, "art_full_job": full_job})
    if [r["top_bottom_left_right"] for r in rows] != [[6, 6, 0, 0], [15, 15, 0, 0],
                                                       [0, 0, 20, 20], [0, 0, 6, 6]] or [
            r["aspect_setting"] for r in rows] != [2, 3, 4, 5]:
        raise ValueError("original thumbnail geometry changed")
    if ([r["pixel_width"] for r in strides] != [160, 640, 2304, 4608] or
            full is None or boot is None or preset is None):
        raise ValueError("missing native input-stride cases")
    return dict(thumbnails=rows, input_strides=strides, full_size_descriptor=full,
                initialized_data_copy=boot, genuine_full_preset=preset,
                colour_input_comparison=colour_input_evidence(snapshots, colours))


def photograph(path):
    from PIL import Image

    def frame(image):
        if image.format != "JPEG":
            raise ValueError("expected a JPEG image")
        image.load()
        return {"size": list(image.size), "precision_bits": image.bits,
                "components_id_h_v": [list(component[:3]) for component in image.layer]}

    raw = path.read_bytes()
    with Image.open(BytesIO(raw)) as main:
        exif = main.getexif()
        model = exif.get(272, "").strip()
        if model != "E-P5":
            raise ValueError("expected a camera-generated E-P5 JPEG with embedded thumbnail")
        thumbnail_ifd = exif.get_ifd(-1)
        tiff = main.info.get("exif", b"")
        if not tiff.startswith(b"Exif\0\0"):
            raise ValueError("missing EXIF data")
        start, length = thumbnail_ifd.get(513, -1), thumbnail_ifd.get(514, 0)
        if start < 0 or length <= 0 or start + length > len(tiff) - 6:
            raise ValueError("invalid embedded thumbnail range")
        thumb = tiff[6+start:6+start+length]
        with Image.open(BytesIO(thumb)) as small:
            return {"name": path.name, "sha256": sha256(raw).hexdigest(), "model": model,
                    "main": frame(main), "thumbnail": frame(small),
                    "thumbnail_sha256": sha256(thumb).hexdigest(),
                    "main_ifd_ycbcr_positioning": exif.get(531),
                    "thumbnail_ifd_ycbcr_positioning": thumbnail_ifd.get(531)}


def audit(photo):
    native = cpu_results()
    return {
        "stock_main_sha256": MAIN_SHA256, "cpu_revision": REVISION,
        "camera_connected": False, "physical_camera_test": False, "installable": False,
        "dependencies_sha256": {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in (
            "tests/native_capture_surface_probe.c", "tools/ep5_image_probe.c",
            "tools/audit_capture_surface.py", "tools/native_probe.py", "tests/test_capture_surface.py")},
        "native_thumbnail_cases": native["thumbnails"],
        "native_stride_cases": native["input_strides"],
        "full_size_descriptor": native["full_size_descriptor"],
        "initialized_data_copy": native["initialized_data_copy"],
        "genuine_full_preset": native["genuine_full_preset"],
        "colour_input_comparison": native["colour_input_comparison"],
        "thumbnail": {
            "source_address": "0xbcf78600", "size": [160, 120], "row_bytes": 320,
            "cpu_store_word": "0x80008000", "bytes_in_address_order": [0, 128, 0, 128],
            "verified_bytes_per_case": 38400, "fill_function": "0x7e3f539f",
            "fill_call": "0x7e3f9fd3", "jpeg_input_write": "0x7e3f9fe3",
            "scope": "The parent selects the thumbnail buffer; its preceding resize returns synthetic "
                     "success. Run the original geometry and complete CPU border loop. Every store "
                     "and every byte of the resulting surface is checked, including untouched interior. "
                     "This packing interleaves black luma and neutral chroma on this thumbnail route; "
                     "the identical chroma values cannot distinguish Cb from Cr."
        },
        "jpeg_dispatch": {
            "thumbnail_job_write": "0x7e3fa16d", "art_full_job_write": "0x7e3f4ab2",
            "job_offset": 194, "job": 19, "first_table_selected": "0x7e2384b8",
            "second_table_selected": "0x7e22569f",
            "scope": "The thumbnail and full-size ART YC-to-JPEG path select the same original "
                     "job and driver dispatch. Other descriptor fields and subsequent ISP work can "
                     "differ. This job number is not itself a memory layout identifier."
        },
        "file_observations": photograph(photo),
        "input_stride": {
            "preset_selector": "0x7e234495", "preset_routine": "0x7e2384b8",
            "input_builder": "0x7e20c42e", "stride_store": "0x7e20c58d",
            "scope": "The original job preset selects input configuration 4. Its original input "
                     "builder derives row bytes as (pixel_width / 32) * 64 for aligned widths. "
                     "The four-width experiment uses synthetic descriptors. The original ART JPEG "
                     "caller separately builds a genuine full-size descriptor, which is fed to the "
                     "complete original preset and the input stride builder, yielding 9216 bytes. "
                     "Original boot instructions 0x7e101198..0x7e1011fc establish a 115684-byte "
                     "copy from flash 0x4074e000 (MAIN CPU mapping 0x7e58f000) to 0xa02a9b40. "
                     "The preceding code-copy DMA is modeled successful; initialized-data DMA "
                     "is modeled by an exact byte copy from that verified image span. This recovers "
                     "the original selector pointers at 0x602aad34 without inventing table values. "
                     "The driver register image is modeled reset state. No peripheral registers, "
                     "actual DMA or complete hardware driver submission are executed.",
        },
        "interpretation": "The original MOV CPU writer explicitly stores Y0,Cb,Y1,Cr for non-neutral "
                          "RGB sources and the MOV and full-size ART descriptors request input format 4. "
                          "This supports packed YUYV as the candidate ordering of the developed ART "
                          "frame. Its genuine input stride is 9216 bytes at width 4608. Colour range "
                          "of the MOV generator is measured; colour range of the full-size ISP output "
                          "and ordinary RAW input are unverified. Camera JPEG sampling and EXIF apply "
                          "only to the compressed file carrying those fields.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--photo", type=Path, default=PHOTO)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--native-only", action="store_true", help="run only the bounded MN103 fixture")
    args = parser.parse_args()
    try:
        data = cpu_results() if args.native_only else audit(args.photo)
        body = json.dumps(data, indent=2)
        if args.out:
            with args.out.open("x", encoding="utf-8") as f:
                f.write(body + "\n")
        else:
            print(body)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"{exc}\n")
