"""Fit a display-sRGB .cube to Pin Hole I on E-P5 1.8 and package it for the camera."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ep5studio.cube import MAX_BYTES, parse_cube, sample_cube
from ep5studio.filmlooks import build_cube, cube_text, look_names
from ep5studio.native_chroma import fit_native_chroma, preview_native_chroma
from tools.build_native_film_pack import build_curve_firmware
from tools.build_trial_kit import (SIZE, STOCK_SHA256, STOCK_ZIP, publish_staged_folder,
                                   write_archive, write_recovery_archive)


def comparison(path, output, cube, cb, cr):
    import numpy as np
    from PIL import Image, ImageDraw
    from ep5studio.photo_input import load_preview

    photo, _ = load_preview(path, max_size=(540, 480))
    rgb = np.asarray(photo).astype(np.float64) / 255
    width, height = photo.size
    sheet = Image.new("RGB", (width * 3, height + 28), "white")
    draw = ImageDraw.Draw(sheet)
    for i, (label, array) in enumerate((
            ("Input JPEG", rgb), ("Full source LUT", sample_cube(cube, rgb)),
            ("E-P5 chroma prediction", preview_native_chroma(rgb, cb, cr)))):
        sheet.paste(Image.fromarray(np.rint(array * 255).astype(np.uint8)), (i * width, 28))
        draw.text((i * width + 6, 6), label, fill="black")
    sheet.save(output)


def build_kit(source, source_name, stock_path, dest, photo=None):
    if dest is not None and dest.exists():
        raise FileExistsError(f"Output already exists: {dest}")
    cube = parse_cube(source)
    cb, cr, fit = fit_native_chroma(cube)
    report = {
        "camera": "Olympus PEN E-P5 1.8", "slot": "Pin Hole I",
        "status": "offline fit", "input_encoding": "display sRGB",
        "source": source_name, "title": cube.title, "source_side": cube.side,
        "source_sha256": sha256(source).hexdigest(),
        "cb_table_hex": cb.hex(), "cr_table_hex": cr.hex(), "fit": fit,
    }
    if stock_path is None:
        return report
    with stock_path.open("rb") as stream:
        stock = stream.read(SIZE + 1)
    firmware = build_curve_firmware(stock, cb, cr, label_zh="针孔/自选I", label_zht="針孔/自選I")
    digest = sha256(firmware).hexdigest()
    name = f"E-P5-1.8-Native-Cube-{digest[:12]}-TRIAL.zip"
    install = (ROOT / "docs/SD_TRIAL.txt").read_text(encoding="utf-8")
    note = (
        f"Olympus PEN E-P5 1.8 — 个人色表（针孔 I）\n"
        f"源色表 {source_name}   标题 {cube.title}\n"
        f"DCOLYMP/E1089999.BIN   SHA-256 {digest}\n"
        "本包已在电脑回读校验，新色表待真机实拍。\n"
        "拍摄时进入 ART → 针孔/自选I（繁体：針孔/自選I），按右方向键选 I。"
        "其他语言沿用原厂 Pin Hole 名称。建议 4:3、最大尺寸、RAW+JPEG。\n"
        "机身执行固件中内置的两条色度曲线，保留原厂针孔暗角。"
        "换另一张个人色表需重建和更新。关闭效果可在 P/A/S/M 选 Natural。\n"
        f"离线模型相对完整 LUT 的平均 RGB8 误差 {fit['mean_rgb8_error']:.2f}/255，"
        f"逐像素最大通道误差的 P95 为 {fit['p95_rgb8_pixel_max_error']:.1f}/255。\n\n")
    report.update(status="packaged; this custom image has no hardware acceptance record",
                  firmware_sha256=digest, stock_sha256=STOCK_SHA256, archive=name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)
        write_archive(stage / name, firmware, digest, note + install)
        write_recovery_archive(stage / STOCK_ZIP, stock, install)
        (stage / "source.cube").write_bytes(source)
        (stage / "fit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                        encoding="utf-8")
        if photo:
            comparison(photo, stage / "comparison.png", cube, cb, cr)
        publish_staged_folder(stage, dest)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--cube", type=Path, help="normalized display sRGB to display sRGB .cube")
    inputs.add_argument("--builtin", choices=look_names(), help="original Studio recipe (17-grid)")
    parser.add_argument("--stock", type=Path, help="official E-P5 1.8 image; omit for fit report only")
    parser.add_argument("--out", type=Path, help="new kit directory, required with --stock")
    parser.add_argument("--photo", type=Path, help="optional sRGB JPEG/PNG for a three-way prediction sheet")
    args = parser.parse_args(argv)
    if bool(args.out) != bool(args.stock) or (args.photo and not args.out):
        parser.error("use --stock and --out together; --photo requires a kit directory")
    try:
        if args.cube:
            with args.cube.open("rb") as stream:
                source = stream.read(MAX_BYTES + 1)
            name = args.cube.name
        else:
            source = cube_text(*build_cube(args.builtin))
            name = args.builtin + ".cube"
        report = build_kit(source, name, args.stock, args.out, args.photo)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    if args.out:
        print(args.out / report["archive"])
    else:
        print(json.dumps(report, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
