"""Offline W13 menu replay. Run as python -m tools.replay_menu NEW_DIRECTORY."""
import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from ep5studio.cube import parse_cube
from ep5studio.library import Library
from ep5studio.photo_input import load_preview
from ep5studio.preview import preview_rgb8
from tools.plugin_preview import plugin_frame
from ep5studio.project import Binding, Project
from ep5studio.wire import pack_index, pack_lut, unpack_index, unpack_lut

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("camera_ui camera_ui_gui lut_camera_menu lut_bank lut_job lut_menu "
           "lut_menu_index look_store lut_menu_adapter lut_wheel lut_wheel_view "
           "lut_wheel_draw").split()


def build(exe, plugin=False):
    zig = os.getenv("EP5_HOST_ZIG")
    if not zig and not shutil.which("cc"):
        local = ROOT / ".git/localcc/ziglang/zig.exe"
        if local.is_file():
            zig = str(local)
        else:
            raise RuntimeError("Set EP5_HOST_ZIG to zig.exe or install a local cc")
    compiler = [zig, "cc"] if zig else ["cc"]
    sources = (["tools/replay_lut.c", "plugins/lut/plugin.c", "firmware/film.c", "firmware/lut.c"]
               if plugin else ["tests/test_camera_ui.c", *(f"firmware/{m}.c" for m in MODULES)])
    subprocess.run([*compiler, "-std=c99", "-O2", "-UNDEBUG", "-Wall", "-Wextra", "-Werror",
                    "-Ifirmware", *sources, "-s", "-o", str(exe)], cwd=ROOT, check=True)


def sample_cubes(root):
    paths = []
    for name, order in (("RGB", (0, 1, 2)), ("BRG", (2, 0, 1))):
        path = root / (name + ".cube")
        rows = [" ".join(str((i >> c) & 1) for c in order) for i in range(8)]
        path.write_bytes(("LUT_3D_SIZE 2\n" + "\n".join(rows) + "\n").encode("ascii"))
        paths.append(path)
    return paths


def make_card(root, cubes):
    library = Library(root / "library")
    folder = root / "EP5LUT"
    folder.mkdir()
    numbers, checksums, rows = {}, {}, []
    for number, (slot, path) in enumerate(zip(("pop-art-i", "soft-focus-i"), cubes), 1):
        look = library.import_file(path, input_encoding="srgb", output_encoding="srgb")
        rows.append(Binding(slot, look.id, path.stem[:6]))
        if look.id in numbers:
            continue
        table = library.table(look.id)
        numbers[look.id] = number
        checksums[look.id] = zlib.crc32(table)
        (folder / f"L{number:07d}.LUT").write_bytes(pack_lut(number, table))
    index = pack_index(Project("Replay", tuple(rows)), numbers, checksums)
    (folder / "INDEX.EP5").write_bytes(index)


def run_menu(exe, root, action, keys=""):
    proc = subprocess.run([str(exe), "--replay", action, keys], cwd=root,
                          capture_output=True, text=True, timeout=15)
    if proc.returncode == 3:
        raise ValueError("menu has no confirmed selection")
    proc.check_returncode()
    lines = proc.stdout.splitlines()
    tag, *values = lines.pop().split()
    if tag != "CHOICE" or len(values) != 8:
        raise ValueError("missing UI result")
    return tuple(map(int, values)), lines


def resolve(root, choice):
    """Check the reloaded C selection against the persisted record and card."""
    folder = root / "EP5LUT"
    cfg = (folder / "UI.EP5").read_bytes()
    if (len(cfg) != 52 or cfg[:12] != b"EP5UI01\0\x01\0\x01\0" or
            struct.unpack_from("<II", cfg, 12) != (zlib.crc32(cfg[:12]), zlib.crc32(cfg[20:]))):
        raise ValueError("invalid UI.EP5")
    stored = (*struct.unpack_from("<BHHIHHB", cfg, 25), cfg[20])
    bank, slot, number, crc, amount, mode, variant, off = choice
    rows = unpack_index((folder / "INDEX.EP5").read_bytes())
    if (stored != choice or bank != 1 or not 1 <= slot <= len(rows)
            or not 0 <= amount <= 256 or off not in (0, 1)):
        raise ValueError("configuration mismatch")
    row = rows[slot - 1]
    if (row["number"], row["table_crc32"], row["picture_mode"], row["variant"]) != (
            number, crc, mode, variant):
        raise ValueError("card index changed")
    ordinal, table = unpack_lut((folder / f"L{number:07d}.LUT").read_bytes())
    if ordinal != number or zlib.crc32(table) != crc:
        raise ValueError("table changed")
    return table, 0 if off else amount


def render(exe, root, pixels):
    # Only a fresh process can supply the selection. Never reuse the preceding frame.
    try:
        choice, trace = run_menu(exe, root, "reload")
        table, strength = resolve(root, choice)
    except (ValueError, FileNotFoundError, NotADirectoryError) as error:
        return pixels.copy(), {"fallback": str(error)}, []
    frame = preview_rgb8(pixels, table, strength)
    return frame, dict(choice=choice, effective_q8=strength,
                       table_sha256=hashlib.sha256(table).hexdigest()), trace


def save_copy(path, frame):
    # Exclusive creation also protects an existing original or hard link.
    with path.open("xb") as file:
        Image.fromarray(frame).save(file, "JPEG", quality=95, subsampling=0)


def menu_image(lines, font):
    image = Image.new("RGB", (420, 312))
    draw = ImageDraw.Draw(image)
    for line in lines:
        tag, sx, sy, *fields = line.split()
        x, y = int(sx)*10, int(sy)*24
        if tag == "F":
            w, h, rgb = fields
            draw.rectangle((x, y, x+int(w)*10-1, y+int(h)*24-1), fill="#"+rgb)
        elif tag == "T":
            color, *units = fields
            for unit in units:
                code = int(unit, 16)
                step = 10 if code < 128 else 20
                draw.text((x+step//2, y+12), chr(code), font=font, anchor="mm", fill="#"+color)
                x += step
        else:
            raise ValueError("bad draw trace")
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--input", type=Path, help="local sRGB JPEG or PNG for preview copies")
    parser.add_argument("--assume-srgb", action="store_true", help="accept untagged sRGB input")
    parser.add_argument("--lut", type=Path, help="an sRGB-to-sRGB 3D .cube file")
    parser.add_argument("--left", type=int, choices=range(17), default=5)
    parser.add_argument("--prebuilt", action="store_true", help="use bundled Windows host binaries")
    parser.add_argument("--reverse", action="store_true", help="swap the two menu rows")
    args = parser.parse_args()
    root = args.output.absolute()
    if root.exists() or root.is_symlink():
        parser.error("output already exists, choose a new directory")
    if args.lut:
        lut = args.lut.resolve(strict=True)
        if lut.suffix.lower() != ".cube" or not lut.is_file():
            parser.error("--lut requires a local .cube file")
        with lut.open("rb") as handle:
            data = handle.read(32 * 1024 * 1024 + 1)
        try:
            parse_cube(data)
        except ValueError as error:
            parser.error(str(error))
    if args.prebuilt and not args.input:
        args.input = ROOT / "samples/source.png"
        args.assume_srgb = True
    if args.input:
        source = args.input.resolve(strict=True)
        photo, _ = load_preview(source, assume_srgb=args.assume_srgb)
        root.mkdir()
    else:
        from ep5studio.app import sample_image
        root.mkdir()
        source = root / "source.jpg"
        save_copy(source, np.array(sample_image()))
        photo, _ = load_preview(source, assume_srgb=True)
    original = source.read_bytes()
    pixels = np.array(photo)
    baseline = pixels.copy()
    cubes = sample_cubes(root)
    if args.lut:
        cubes[1] = root / "USER.cube"
        cubes[1].write_bytes(data)
    if args.reverse:
        cubes.reverse()
    make_card(root, cubes)
    sheet = Image.new("RGB", (1320, 670), "#101418")
    font = ImageFont.truetype(os.getenv("EP5_UI_FONT", "msyh.ttc"), 16)
    log = {"lut_source_sha256": hashlib.sha256(data).hexdigest() if args.lut else None,
           "preview_size": list(photo.size)}
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / ("menu.exe" if os.name == "nt" else "menu")
        engine = Path(tmp) / ("lut-host.exe" if os.name == "nt" else "lut-host")
        if args.prebuilt:
            exe = ROOT / "bin/menu.exe"
            engine = ROOT / "bin/lut-host.exe"
        else:
            build(exe)
            build(engine, plugin=True)
        comparison = Image.new("RGB", (1320, 700), "#101418")
        down = "D" if not args.reverse else ""
        for i, (name, action, keys) in enumerate([
                ("full", "pick", down), ("adjusted", "pick", "L"*args.left),
                ("off", "off", "")]):
            if name == "adjusted" and not args.left:
                action = "reload"
            saved, draw = run_menu(exe, root, action, keys)
            frame, record, trace = render(exe, root, pixels)
            if record.get("choice") != saved:
                raise ValueError(f"reload failed: {record}")
            if not np.array_equal(pixels, baseline) or source.read_bytes() != original:
                raise RuntimeError("source changed")
            table, amount = resolve(root, saved)
            if hashlib.sha256(table).hexdigest() != record["table_sha256"] or amount != record["effective_q8"]:
                raise ValueError("table changed between renders")
            styled, record["plugin"] = plugin_frame(engine, pixels, table, amount, frame)
            if not np.array_equal(pixels, baseline):
                raise RuntimeError("plugin changed the source")
            save_copy(root / ("plugin-"+name+".jpg"), styled)
            save_copy(root / (name+".jpg"), frame)
            (root / (name+".ep5")).write_bytes((root/"EP5LUT/UI.EP5").read_bytes())
            record.update(keys=keys, action=action, rgb_sha256=hashlib.sha256(frame).hexdigest())
            log[name] = record
            x = 10+i*440
            caption = f"{i+1}   {name}   /   LUT {saved[2]}   /   Q8 {record['effective_q8']}"
            ImageDraw.Draw(sheet).text((x, 8), caption, font=font, fill="white")
            sheet.paste(menu_image(draw if name == "off" else trace, font), (x, 42))
            sheet.paste(ImageOps.pad(Image.fromarray(frame), (420, 289), color="#101418"), (x, 364))
            for top, label, view in ((0, "Studio RGB", frame), (345, "C plugin YUYV", styled)):
                ImageDraw.Draw(comparison).text((x, top+8), f"{label}  /  {name}  /  Q8 {amount}",
                                               font=font, fill="white")
                comparison.paste(ImageOps.pad(Image.fromarray(view), (420, 289), color="#101418"),
                                 (x, top+40))
    comparison.save(root / "comparison.png")
    sheet.save(root / "replay.png")
    log["source_sha256"] = hashlib.sha256(original).hexdigest()
    (root/"replay.json").write_text(json.dumps(log, indent=2)+"\n", encoding="utf8")
    print(root/"replay.png")


if __name__ == "__main__":
    main()
