"""Build E-P5 picture-mode tone LUTs and an optional Pop Art II color matrix."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ep5studio.cube import MAX_BYTES, Cube, parse_cube
from ep5studio.filmlooks import cube_text, grid
from ep5studio.picture_tone import fit_picture_tone, preview_picture_tone, soft_shoulder_cube
from tools.build_trial_kit import (CARD_FILE, SIZE, STOCK_ZIP, publish_staged_folder,
                                   write_archive, write_recovery_archive)
from tools.film_update import build_update, _check_helper
from tools.inspect_ep5 import STOCK_SHA256, check_stock

SLOTS = (
    ("minus-one", 0x349aa0, "029ffc8a51d9a671ba25e0bd24ab3c27282778608eb8c1ef813cd93f458a2e38"),
    ("plus-one", 0x349ea0, "fc1a7abb01a3c4a330adfb87c6bc739db4ac39475b91718160a106d240a75016"),
)
ARCHIVE = "E-P5-1.8-Portrait-Tone-TRIAL.zip"
COLOR_ARCHIVE = "E-P5-1.8-Picture-Looks-TRIAL.zip"
COLOR_OFFSET = 0x355ecc
COLOR_SHA256 = "95019c4223df3cc57a55c06860abfd577cf4c07bea2ce88fea9e4507ac039b18"


def input_look(slot, path):
    if path:
        with path.open("rb") as stream:
            source = stream.read(MAX_BYTES + 1)
        return parse_cube(source), source
    if slot == "minus-one":
        cube = soft_shoulder_cube()
    else:
        rgb = grid(33)
        luma = rgb @ np.array([0.299, 0.587, 0.114])
        # A gentle S-curve with fixed black, middle gray and white.
        delta = 0.7 * luma * (1 - luma) * (2 * luma - 1)
        cube = Cube("Print contrast", 33, np.clip(rgb + delta[..., None], 0, 1))
    source = cube_text(cube, "E-P5 native picture-tone example, display sRGB input/output.",
                       attribution="Original project tone curve")
    return parse_cube(source), source


def color_input(path):
    if path:
        with path.open("rb") as stream:
            source = stream.read(MAX_BYTES + 1)
        return parse_cube(source), source
    # Red gains a little green, blue shifts towards cyan; neutral grays stay neutral.
    rgb = grid(2)
    mix = np.array([[0.96, 0.04, 0], [0.14, 0.72, 0.14], [0, 0.06, 0.94]])
    cube = Cube("Amber red, cyan blue", 2, np.clip(rgb @ mix.T, 0, 1))
    source = cube_text(cube, "Display sRGB, neutral-preserving channel mix.",
                       attribution="Original project color look")
    return parse_cube(source), source


def build_kit(stock_path, dest, minus=None, plus=None, photo=None, *, color=False, color_path=None):
    if dest.exists():
        raise FileExistsError(f"Output already exists: {dest}")
    with stock_path.open("rb") as stream:
        stock = stream.read(SIZE + 1)
    check_stock(stock)
    _check_helper()
    from external.oly_fw_analysis.tools import oly_container
    original = oly_container.parse(stock)
    main = original[0].payload
    expected = bytearray(main)
    edits, slots, sources, tables = [], {}, {}, {}
    for (slot, offset, fingerprint), path in zip(SLOTS, (minus, plus)):
        raw = main[offset:offset + 512]
        if sha256(raw).hexdigest() != fingerprint:
            raise ValueError(f"unexpected factory table for {slot}")
        cube, source = input_look(slot, path)
        fitted, report = fit_picture_tone(cube, raw)
        if fitted != raw:
            edits.append((offset, raw, fitted))
        expected[offset:offset + 512] = fitted
        sources[slot] = source
        tables[slot] = (raw, fitted)
        slots[slot] = dict(title=cube.title, source_sha256=sha256(source).hexdigest(),
                           stock_table_sha256=fingerprint, table_sha256=sha256(fitted).hexdigest(),
                           payload_offset=offset, fit=report)
    archive_name = ARCHIVE
    color_note = ""
    if color or color_path:
        from ep5studio.picture_matrix import fit_picture_matrix
        raw = main[COLOR_OFFSET:COLOR_OFFSET + 18]
        if sha256(raw).hexdigest() != COLOR_SHA256:
            raise ValueError("unexpected factory color matrix")
        cube, source = color_input(color_path)
        fitted, report = fit_picture_matrix(cube, raw, fraction_bits=8)
        if fitted != raw:
            edits.append((COLOR_OFFSET, raw, fitted))
        expected[COLOR_OFFSET:COLOR_OFFSET + 18] = fitted
        sources["color"] = source
        slots["color"] = dict(title=cube.title, source_sha256=sha256(source).hexdigest(),
                              stock_table_sha256=COLOR_SHA256, table_sha256=sha256(fitted).hexdigest(),
                              payload_offset=COLOR_OFFSET, fit=report)
        archive_name = COLOR_ARCHIVE
        color_note = (f"彩色风格 {cube.title}：ART 1 → 浓郁色调效果（Pop Art）→ II。"
                      "比较该风格请用刷前和刷后同一变体 II，固定曝光和白平衡。"
                      "录像路径也会选用这张矩阵，选此滤镜录像时颜色也可能变化；"
                      "取景与录像实际效果待机身核对。\n")
    if not edits:
        raise ValueError("the looks retain the original tables; stock already supplies this result")
    candidate = build_update(stock, edits)
    digest = sha256(candidate).hexdigest()
    install = (ROOT / "docs/SD_TRIAL.txt").read_text(encoding="utf-8")
    note = (
        "Olympus PEN E-P5 1.8 机内影像风格试拍版\n"
        f"{CARD_FILE}   {SIZE:,} 字节   SHA-256 {digest}\n"
        "本包已在电脑核对固件和原厂选表。本版尚无上机、直出、回放或录像验收。\n"
        "上机后用 P/A/S/M，拍摄菜单 1 → 影像模式 → 人像，进入对比度。\n"
        f"−1 选择 {slots['minus-one']['title']}；+1 选择 {slots['plus-one']['title']}。"
        "人像对比度 0 可作对照。RAW+JPEG、4:3、最大尺寸。\n"
        f"{color_note}本包调整原厂影像数据表。共用同一原厂设置的路径也可能读取它们。"
        "替换固件会覆盖已装的其它改版。\n"
        f"恢复包 {STOCK_ZIP}   BIN SHA-256 {STOCK_SHA256}\n\n"
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as directory:
        stage = Path(directory)
        write_archive(stage / archive_name, candidate, digest, note + install)
        write_recovery_archive(stage / STOCK_ZIP, stock, install)
        with ZipFile(stage / archive_name) as archive:
            decoded = oly_container.parse(archive.read(CARD_FILE))
        if decoded[0].payload != expected or decoded[1:] != original[1:]:
            raise ValueError("packaged firmware differs outside the declared image data tables")
        info = dict(camera="Olympus PEN E-P5", version="1.8", archive=archive_name, stock_sha256=STOCK_SHA256,
                    firmware_sha256=digest, changed_tables=len(edits),
                    main_changed_bytes=sum(x != y for x, y in zip(main, expected)),
                    output_readback_verified=True, camera_tested=False, slots=slots)
        for slot, source in sources.items():
            (stage / (slot + ".cube")).write_bytes(source)
        (stage / "verification.json").write_text(json.dumps(info, indent=2, ensure_ascii=False)
                                                  + "\n", encoding="utf-8")
        (stage / "使用说明.txt").write_text(note + install, encoding="utf-8-sig")
        if photo:
            write_preview(photo, tables, stage / "tone-preview.png")
        publish_staged_folder(stage, dest)
    return info


def write_preview(path, tables, dest):
    from PIL import Image, ImageDraw
    from ep5studio.photo_input import load_preview
    photo, _ = load_preview(path, max_size=(540, 460))
    rgb = np.asarray(photo).astype(float) / 255
    w, h = photo.size
    sheet = Image.new("RGB", (3 * w, h + 28), "white")
    labels = ["Input JPEG", "Portrait -1 / tone prediction", "Portrait +1 / tone prediction"]
    for i, (label, img) in enumerate(zip(labels, [photo] + [
            Image.fromarray(np.rint(255 * preview_picture_tone(rgb, *pair)).astype(np.uint8))
            for pair in tables.values()])):
        sheet.paste(img, (i*w, 28))
        ImageDraw.Draw(sheet).text((i*w+8, 6), label, fill="black")
    sheet.save(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="new local kit directory")
    parser.add_argument("--minus-one-cube", type=Path, help="replace the soft-shadow example")
    parser.add_argument("--plus-one-cube", type=Path, help="replace the print-contrast example")
    color = parser.add_mutually_exclusive_group()
    color.add_argument("--color-example", action="store_true", help="also build the warm-red / cyan-blue matrix")
    color.add_argument("--color-cube", type=Path, help="fit this display sRGB cube to the color matrix")
    parser.add_argument("--photo", type=Path, help="sRGB JPEG/PNG for an optional prediction sheet")
    args = parser.parse_args()
    try:
        result = build_kit(args.stock, args.out, args.minus_one_cube, args.plus_one_cube, args.photo,
                           color=args.color_example, color_path=args.color_cube)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"{exc}\n")
    print(result["firmware_sha256"], args.out / result["archive"])


if __name__ == "__main__":
    main()
