"""Build an offline EP5MODS candidate: LUT, pinhole pair, MONO, or grain-only Film.

LUT-family cards (`lut`, `lut-mono`, `mono-lut`) take already built `CORE.BIN`,
`LUT.E5P` and an optional `MONO.E5P`; the 17³/33³ `L0000001.LUT` asset is compiled
from a `.cube` in the same run. `mono` and `off` are LUT-family cards too (no LUT
plugin, no colour table; `off` writes an empty `LIST.TXT`). Film cards always use
the grain-only build entry `plugins/film/build_variant.py` (`--variant grain`),
never `FILM_FULL_FUTURE.ep5p`, and write an `EP5CFG01` with
halation/bloom/clarity=0 and scratch=0. Building the MN103 binaries requires the
cross toolchain, so run this under WSL together with `tools/build_native_core.py`
and `plugins/film/build_variant.py`.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ep5studio.native_card import (  # noqa: E402
    FILM_MODES, LUT_MODES, MODES, FilmConfig, publish_film_card, publish_lut_card, publish_pinhole_pair)
from ep5studio.wire import TABLE_BYTES_BY_SIDE, unpack_lut  # noqa: E402
from tools.prepare_native_core_card import validate_core  # noqa: E402


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_table(cube, asset, side):
    """Resolve the runtime table from a .cube or an existing EP5LUT01 asset."""
    if cube is not None and asset is not None:
        raise ValueError("--cube 与 --asset 互斥")
    if asset is not None:
        number, table = unpack_lut(Path(asset).read_bytes())
        if number != 1:
            raise ValueError("L0000001.LUT 要求资产编号为 1")
        found = next(s for s, n in TABLE_BYTES_BY_SIDE.items() if n == len(table))
        if side is not None and side != found:
            raise ValueError(f"资产实际为 {found}³，与 --side {side} 不符")
        return table, found, Path(asset)
    if cube is not None:
        from ep5studio.cube import compile_rgb_grid, parse_cube
        table = compile_rgb_grid(parse_cube(Path(cube).read_bytes()), side or 17)
        return table, side or 17, Path(cube)
    if side == 33:
        raise ValueError("33³ 输出需要 --cube 或 --asset")
    from tools.compile_lut import warm_negative
    return warm_negative(), 17, None


def grain_film(out_parent, film_package, film_manifest):
    """Return (package, manifest, build_dir) for the grain-only Film variant."""
    if film_package is not None:
        manifest = json.loads(Path(film_manifest).read_text()) if film_manifest else None
        return Path(film_package), manifest, None
    from plugins.film.build_variant import build_variant
    build = Path(tempfile.mkdtemp(dir=out_parent, prefix=".ep5-film-"))
    report = build_variant("grain", build / "FILM_GRAIN.ep5p")
    if report["variant"] != "grain" or report["deployable"] is not True:
        raise ValueError("build_variant 没有返回可部署的 grain 变体")
    return build / "FILM_GRAIN.ep5p", report, build


def build(args):
    mode = args.mode
    if mode not in MODES and mode != "pinhole-pair":
        raise ValueError(f"未知模式：{mode}")
    core = Path(args.core).read_bytes()
    core_info = validate_core(core)
    manifest_path = Path(args.core).with_name("manifest.json")
    if mode == "pinhole-pair":
        if any((args.mono, args.asset, args.cube, args.side, args.film_package, args.film_manifest)) or not args.lut:
            raise ValueError("双片只接受专用 CORE.BIN 和 LUT.E5P，使用固定的 Warm/Silver 数据")
        if any(os.environ.get(k, "0") != "0" for k in ("EP5_CAMERA_UI_ART_ENABLE", "EP5_UI_ART_BANK_ENABLE")):
            raise ValueError("双片与 ART 菜单或语言表改写互斥")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        from tools.build_plugin import package_elf
        elf = Path(args.lut).with_suffix(".elf").read_bytes()
        package, _ = package_elf(elf)
        if package != Path(args.lut).read_bytes() or b"_ep5_film_apply\0" not in elf or b"_ep5_lut_sample16\0" not in elf:
            raise ValueError("双片模式需要与 LUT 模块 ELF 一致的色表插件")
        return publish_pinhole_pair(args.out, core, package, manifest)
    if manifest_path.is_file() and json.loads(manifest_path.read_text(encoding="utf-8")).get("pinhole_pair"):
        raise ValueError("双片核心需要 --mode pinhole-pair")
    mono = Path(args.mono).read_bytes() if args.mono else None
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    # `mono` and `off` are LUT-family cards: they publish through
    # `publish_lut_card` and must never be routed into the Film branch.
    if mode not in FILM_MODES:
        lut = Path(args.lut).read_bytes() if args.lut else None
        table = side = source = None
        if mode in LUT_MODES:
            table, side, source = load_table(args.cube, args.asset, args.side)
        report = publish_lut_card(
            out, core=core, lut=lut, mono=mono, table=table, mode=mode,
            purpose=(f"LUT 卡包（{side}³）：CORE.BIN + LUT 插件 + EP5LUT01 色表。"
                     if table is not None else
                     f"原生基座卡包（{mode}）：CORE.BIN" +
                     (" + MONO 插件。" if mono is not None else "，LIST.TXT 为空。")),
            project=(dict(source=str(source) if source else None,
                          source_sha256=digest(source) if source else None,
                          table_sha256=hashlib.sha256(table).hexdigest())
                     if table is not None else None))
    else:
        package, manifest, build = grain_film(out.parent, args.film_package, args.film_manifest)
        config = FilmConfig(amount_q8=args.amount, grain=args.grain, halo_tint=args.halo_tint)
        try:
            report = publish_film_card(out, core=core, film_package=package.read_bytes(),
                                       config=config, manifest=manifest, mono=mono, mode=mode)
        finally:
            if build is not None:
                shutil.rmtree(build, ignore_errors=True)
        report["film"]["source_package"] = str(package)
        report["film"]["build_manifest"] = manifest
    report["build"] = dict(mode=mode, core=str(args.core), lut=str(args.lut) if args.lut else None,
                           mono=str(args.mono) if args.mono else None,
                           core_initialized_bytes=core_info["initialized_bytes"],
                           commands=dict(this=" ".join(sys.argv)))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="新卡包目录，必须不存在")
    parser.add_argument("--mode", choices=(*MODES, "pinhole-pair"), default="lut",
                        help="pinhole-pair requires matching core/manifest.json and --lut with sibling .elf; lut/lut-mono/mono-lut need --lut plus --cube/--asset; "
                             "mono/off are LUT-family cards without a colour table; "
                             "film/film-mono/mono-film always build the grain-only variant")
    parser.add_argument("--core", type=Path, required=True, help="已构建的 CORE.BIN")
    parser.add_argument("--lut", type=Path, help="已构建的 LUT.E5P（仅 LUT 模式需要）")
    parser.add_argument("--mono", type=Path, help="可选的 MONO.E5P")
    parser.add_argument("--cube", type=Path, help="个人 .cube 源文件")
    parser.add_argument("--asset", type=Path, help="已有 EP5LUT01 资产（17³/33³）")
    parser.add_argument("--side", type=int, choices=(17, 33))
    parser.add_argument("--film-package", type=Path, help="已构建的 FILM_GRAIN.ep5p")
    parser.add_argument("--film-manifest", type=Path, help="对应 FILM_GRAIN.json")
    parser.add_argument("--grain", type=int, default=50, help="颗粒强度 0..100")
    parser.add_argument("--amount", type=int, default=256, help="总强度 Q8 0..256")
    parser.add_argument("--halo-tint", type=int, choices=(0, 1, 2), default=0,
                        help="halo tint；grain-only 卡包只在空间 FX 关闭时生效")
    args = parser.parse_args()
    if args.mode in LUT_MODES and not args.lut:
        parser.error("LUT 模式需要 --lut")
    report = build(args)
    print(json.dumps(dict(card=report["card"], mode=report["mode"],
                          plugin_arena_bytes=report["plugin_arena_bytes"],
                          files=report["files"], installable=report["installable"]), indent=2))


if __name__ == "__main__":
    main()
