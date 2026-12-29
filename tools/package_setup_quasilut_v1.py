#!/usr/bin/env python3
"""Build the V1 Setup + Quasi-LUT SD card package, then run the hard gate.

Outputs:
  <out>/card-root/       SD card root (DCOLYMP, EP5MODS, EP5LUT, RECOVERY, docs, manifests)
  <out>/ep5-setup-quasilut-v1-candidate.zip
  <out>/package-report.json

The build reuses a verified 3256df9 MN103 Stage1+UI+CORE build directory
(`--build-dir`) or builds it in WSL/Linux with the local toolchain, composes the
OE installer from the stock E-P5 1.8 image, generates EP5LUT presets with
`tools/compile_qlut.py presets --sd-83`, writes strict-CRLF LIST.TXT, manifest,
SHA256SUMS and both human documents, and finally invokes
`tools/verify_v1_package_gate.py` as a subprocess. Any gate violation is a
non-zero build failure. No camera, real SD card or firmware execution occurs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ep5studio.qlut import TOTAL_BYTES as QLUT_BYTES, unpack_qlut  # noqa: E402
from tools import setup_menu_hook, stock_identity  # noqa: E402
from tools.build_native_core import build_runtime, build_stage1  # noqa: E402
from tools.build_native_core_trial import compose  # noqa: E402
from tools.film_update import _check_helper, _edited_payload, build_update  # noqa: E402
from tools.inspect_ep5 import STOCK_SHA256, check_stock  # noqa: E402

CARD_IMAGE = "DCOLYMP/E1089999.BIN"
RECOVERY_IMAGE = "RECOVERY/E1089999.BIN.recovery"
CORE_IMAGE = "EP5MODS/CORE.BIN"
LIST_TXT = "EP5MODS/LIST.TXT"
QLUT_WARM = "EP5LUT/Q0000001.QLT"
QLUT_SILVER = "EP5LUT/Q0000002.QLT"
FIRST_READ = "先读.txt"
READ_ME = "READ-ME.txt"
ZIP_NAME = "ep5-setup-quasilut-v1-candidate.zip"
REPORT_NAME = "package-report.json"
RAW_BYTES = 44_826_624
RAW_HEAD = bytes.fromhex("4f451080")
BASELINE_HEAD = "3256df9e63c911b26abd76abe442605a9ffe8106"
DEFAULT_BUILD_DIR = ROOT / "build/v1/native-core"
DEFAULT_STOCK = ROOT / "data/ep5-stock/OLY_E_108_1800_0000_0000.BIN"
DEFAULT_DECODED_MAIN = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"


class PackageError(ValueError):
    """The V1 package could not be assembled from verified inputs."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_build(build: Path):
    """Verify an existing build directory and return its two manifests."""
    build = Path(build)
    stage1_path = build / "stage1/manifest.json"
    core_path = build / "core/manifest.json"
    required = (
        stage1_path, build / "stage1/MAIN.overlay.bin", build / "stage1/stage1.bin",
        build / "stage1/ui-static/ui-static.bin", core_path, build / "core/CORE.BIN",
    )
    if not all(path.is_file() for path in required):
        return None
    try:
        stage1 = json.loads(stage1_path.read_text(encoding="utf-8"))
        core = json.loads(core_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not stage1.get("qlut_hook") or not stage1.get("setup_hook") or not core.get("qlut_hook"):
        return None
    checks = (
        (build / "stage1/MAIN.overlay.bin", stage1.get("overlay_sha256")),
        (build / "stage1/stage1.bin", stage1.get("stage1_sha256")),
        (build / "stage1/ui-static/ui-static.bin", (stage1.get("ui") or {}).get("bin_sha256")),
        (build / "core/CORE.BIN", core.get("sha256")),
    )
    for path, digest in checks:
        if not digest or sha256(path.read_bytes()) != digest:
            return None
    for report in (stage1, core):
        for name, digest in (report.get("source_sha256") or {}).items():
            source = ROOT / name
            if not source.is_file() or sha256(source.read_bytes()) != digest:
                return None
    return {"stage1": stage1, "core": core, "build": build}


def ensure_build(build_dir: Path | None, *, allow_build: bool = True):
    """Return (build_info, reused). Reuse if valid; otherwise build Stage1+CORE."""
    build = Path(build_dir) if build_dir is not None else DEFAULT_BUILD_DIR
    info = _load_build(build)
    if info is not None:
        return info, True
    if not allow_build:
        raise PackageError(f"no valid Stage1/UI/CORE build under {build}")
    compiler = ROOT / "toolchains/mn103/bin/mn10300-elf-gcc"
    if not compiler.is_file():
        raise PackageError(
            f"no valid build under {build} and MN103 toolchain missing at {compiler}; "
            "run this packager under WSL/Linux or pass --build-dir")
    decoded = DEFAULT_DECODED_MAIN
    if not decoded.is_file():
        raise PackageError(f"decoded stock MAIN image is missing: {decoded}")
    build.mkdir(parents=True, exist_ok=True)
    stage1_dir, core_dir = build / "stage1", build / "core"
    for directory in (stage1_dir, core_dir):
        if directory.exists():
            shutil.rmtree(directory)
    build_stage1(stage1_dir, decoded)
    build_runtime(build / "core")
    info = _load_build(build)
    if info is None:
        raise PackageError(f"build at {build} failed its own manifest/source verification")
    return info, False


def compose_installer(build_info, stock_path: Path):
    """Compose the OE installer from verified build artifacts + official stock."""
    build = build_info["build"]
    stock = Path(stock_path).read_bytes()
    check_stock(stock)
    _check_helper()
    from external.oly_fw_analysis.tools import oly_container
    blocks = oly_container.parse(stock)
    if [block.kind for block in blocks] != [0x100, 0x101, 0x106, 0x104]:
        raise PackageError("unexpected E-P5 stock container block layout")
    profile = build_info["stage1"]
    main = bytes(blocks[0].payload)
    stock_identity.verify(main)
    overlay = (build / "stage1/MAIN.overlay.bin").read_bytes()
    stage1_bytes = (build / "stage1/stage1.bin").read_bytes()
    ui_bytes = (build / "stage1/ui-static/ui-static.bin").read_bytes()
    if (sha256(main) != profile["main_sha256"]
            or sha256(overlay) != profile["overlay_sha256"]
            or sha256(stage1_bytes) != profile["stage1_sha256"]
            or sha256(ui_bytes) != (profile.get("ui") or {}).get("bin_sha256")):
        raise PackageError("build artifacts changed after manifest verification")
    edits = compose(main, overlay, stage1_bytes, ui_bytes, profile)
    language_edits, language_report = setup_menu_hook.language_edits(bytes(blocks[1].payload))
    if profile.get("setup_hook", {}).get("language") != language_report:
        raise PackageError("Setup language plan differs from the Stage1 manifest")
    candidate = build_update(stock, edits, language_edits=language_edits)
    parsed = oly_container.parse(candidate)
    expected_lang = bytes(_edited_payload(blocks[1].payload, language_edits))
    if (bytes(parsed[0].payload) != overlay
            or bytes(parsed[1].payload) != expected_lang
            or parsed[2:] != blocks[2:]
            or any(block.header[:28] != block.trailer[:28] for block in parsed)
            or oly_container.reconstruct(parsed) != candidate
            or len(candidate) != RAW_BYTES):
        raise PackageError("OE container roundtrip/block/checksum gate failed")
    changed = [name for name, block, stock_block in
               zip(("MAIN", "LANGUAGE01", "BLOCK2", "BLOCK3"), parsed, blocks)
               if block.payload != stock_block.payload]
    if changed != ["MAIN", "LANGUAGE01"]:
        raise PackageError(f"unexpected changed blocks: {changed}")
    return {
        "installer": candidate,
        "stock": stock,
        "language_report": language_report,
        "language_edit_count": len(language_edits),
        "main_sha256": sha256(bytes(parsed[0].payload)),
        "overlay_sha256": profile["overlay_sha256"],
        "stage1_sha256": profile["stage1_sha256"],
        "ui_static_sha256": (profile.get("ui") or {}).get("bin_sha256"),
        "cores": build_info,
    }


def generate_qlut_presets(work_dir: Path):
    """Invoke tools/compile_qlut.py presets --sd-83 and return its files."""
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-X", "utf8", str(ROOT / "tools/compile_qlut.py"),
               "presets", "--output-dir", str(work_dir), "--sd-83"]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=600)
    if result.returncode != 0:
        raise PackageError(
            f"compile_qlut presets failed ({result.returncode}):\n{result.stderr[-4000:]}")
    manifest = json.loads(result.stdout)
    warm_path, silver_path = work_dir / QLUT_WARM, work_dir / QLUT_SILVER
    if not warm_path.is_file() or not silver_path.is_file():
        raise PackageError("compile_qlut presets --sd-83 did not create both EP5LUT files")
    warm, silver = warm_path.read_bytes(), silver_path.read_bytes()
    if len(warm) != QLUT_BYTES or len(silver) != QLUT_BYTES:
        raise PackageError("generated EP5QLUT files are not 576 B")
    decoded_warm, decoded_silver = unpack_qlut(warm), unpack_qlut(silver)
    if (decoded_warm.name, decoded_warm.slot, decoded_warm.sequence) != ("WARM", 1, 2):
        raise PackageError("Q0000001.QLT is not WARM slot=1 sequence=2")
    if (decoded_silver.name, decoded_silver.slot, decoded_silver.sequence) != ("SILVER", 2, 3):
        raise PackageError("Q0000002.QLT is not SILVER slot=2 sequence=3")
    if warm == silver:
        raise PackageError("WARM and SILVER EP5QLUT binaries are identical")
    return {
        "warm": warm, "silver": silver, "manifest": manifest,
        "entries": {
            QLUT_WARM: {
                "name": decoded_warm.name, "role": "WARM", "slot": decoded_warm.slot,
                "sequence": decoded_warm.sequence, "bytes": len(warm),
                "header_crc32": struct.unpack_from("<I", warm, 0x1C)[0].__format__("08x"),
                "payload_crc32": struct.unpack_from("<I", warm, 0x18)[0].__format__("08x"),
                "sha256": sha256(warm),
            },
            QLUT_SILVER: {
                "name": decoded_silver.name, "role": "SILVER", "slot": decoded_silver.slot,
                "sequence": decoded_silver.sequence, "bytes": len(silver),
                "header_crc32": struct.unpack_from("<I", silver, 0x1C)[0].__format__("08x"),
                "payload_crc32": struct.unpack_from("<I", silver, 0x18)[0].__format__("08x"),
                "sha256": sha256(silver),
            },
        },
    }


def first_read_text(installer_sha: str, recovery_sha: str) -> str:
    return (
        "E-P5 1.8 Setup + Quasi-LUT（V1）离线候选卡包 · 先读\n"
        "=====================================================\n"
        "证据等级：emu-verified。installable=false、camera_ready=false、physical_camera_test=false。\n"
        "本包未经真机验证：没有在实体 E-P5 上刷入、启动、拍摄或恢复过。下面是按离线模型证据\n"
        "整理的试用说明与安全底线，不是“已可日常使用”的声明。V1 是 Quasi-LUT（3×3 混色矩阵 +\n"
        "256 点亮度曲线），不是 3D LUT，也不含胶片颗粒（这些属于 V2）。\n"
        "\n"
        "一、试刷 4 条安全底线\n"
        "1. 机身基线必须是 Olympus PEN E-P5 1.8；先备份照片与设置，电池充满，用备份 SD 卡。\n"
        "2. 物理独立恢复卡：另取一张空白卡，只放 DCOLYMP/E1089999.BIN（把\n"
        "   RECOVERY/E1089999.BIN.recovery 原样改名复制过去），不得与 EP5MODS/、EP5LUT/ 同卡。\n"
        "3. 官方 SD 更新中 AF 辅助灯常亮期间不可关机、断电、拔卡或取电池；只有常亮后转为\n"
        "   约每秒两次均匀闪烁，才把电源开关拨到 OFF，等至少 5 秒再松开 OK。灯态异常时保持\n"
        "   供电并记录，不要按成功处理。\n"
        "4. 出现黑屏、按键无响应、关机卡住或成片异常时立即停止，拔卡并按官方恢复步骤还原 1.8。\n"
        "\n"
        "二、卡根内容与关键 SHA-256\n"
        "  DCOLYMP/E1089999.BIN              44,826,624 B，头 4F 45 10 80，本次安装用的原始镜像\n"
        "  EP5MODS/CORE.BIN                  卡上核心（Setup 入口与 Quasi-LUT 热换都在 CORE/Stage1）\n"
        "  EP5MODS/LIST.TXT                  空名单（只含 CRLF 空行，不加载任何插件）\n"
        "  EP5LUT/Q0000001.QLT              Warm 风格（576 B EP5QLUT1，slot=1，sequence=2）\n"
        "  EP5LUT/Q0000002.QLT              Silver 风格（576 B EP5QLUT1，slot=2，sequence=3）\n"
        "  RECOVERY/E1089999.BIN.recovery    官方 1.8 原样恢复镜像（44,826,624 B）\n"
        "  SHA256SUMS                        卡上每个文件（除自身）的 SHA-256\n"
        "  manifest.json                     包描述、三安全标志与产物哈希\n"
        "  先读.txt / READ-ME.txt            本说明与操作手册\n"
        "关键 SHA-256：\n"
        f"  DCOLYMP/E1089999.BIN            {installer_sha}\n"
        f"  RECOVERY/E1089999.BIN.recovery  {recovery_sha}\n"
        "\n"
        "三、Setup 菜单路径与换风格方法\n"
        "开机正常进入拍摄界面后，进入原厂 Setup 菜单，最后一项是独立入口 Quasi-LUT。\n"
        "进入后有四个选项：Stock / Warm / Silver / Off：\n"
        "  Stock（choice 0）：原厂矩阵与亮度曲线，不读 EP5LUT；\n"
        "  Warm（choice 1）：读取卡上 EP5LUT/Q0000001.QLT；\n"
        "  Silver（choice 2）：读取卡上 EP5LUT/Q0000002.QLT；\n"
        "  Off（choice 3）：关闭覆盖并恢复原厂值，不读卡。\n"
        "用方向键选择并按 OK 提交，返回键退出子页。热换只在文件任务空闲 tick 执行；半按快门、\n"
        "拍摄中、回放或关机时不会切换，也不会读写卡。换风格只需替换 EP5LUT/ 下的\n"
        "Q0000001.QLT / Q0000002.QLT（保持大写 8.3 文件名与 576 B 格式），无需重新刷机。\n"
        "V1 只替换原厂 3×3 混色矩阵与 1D 亮度曲线，不是 3D LUT，也不含胶片颗粒。\n"
        "\n"
        "四、EP5UI.STAT 判读\n"
        "卡根会生成 EP5UI.STAT，固定三行 C/U/Q（十六进制）：\n"
        "  C <phase> <file_bytes> <crc_ok> <entry> <initialized> <memory>\n"
        "  U <flags> <mount> <plugins> <pair>\n"
        "  Q <status> <choice> <active> <slot> <seq_hi> <seq_lo>\n"
        "Q 行状态码：0000=Stock，0002=Active（QLUT 已验证并发布），0003=Off，0010=打开失败，\n"
        "0011=I/O 失败，0012=长度非 576 B，0013=magic 错误，0014=version 错误，0015=头长度错误，\n"
        "0016=header CRC32 错，0017=flags/matrix_format/tone_entries/slot 非法，0018=payload CRC32 错，\n"
        "0019=矩阵行和/范围错误，001a=短名填充/UTF-8 错误，001b=亮度曲线错误，001c=sequence=0\n"
        "或旧代次被拒。选择 Warm/Silver 后 Q 行应为 0002 且 active=1；选 Stock 回到 0000，\n"
        "选 Off 为 0003。任何非 0002 的状态都会 fail-closed 回到原厂表，不阻塞拍摄。\n"
        "\n"
        "五、官方恢复步骤\n"
        "1. 另取一张空白卡，只放 DCOLYMP/E1089999.BIN（来自 RECOVERY/E1089999.BIN.recovery）。\n"
        "2. 关机插卡，按住 OK 再打开电源，进入原厂 SD 更新。\n"
        "3. 更新中 AF 辅助灯常亮；常亮期间不可断电、拔卡或取电池。\n"
        "4. 常亮后转为约每秒两次均匀闪烁时，把电源开关拨到 OFF，等至少 5 秒，再松开 OK，\n"
        "   然后正常开机，确认原厂菜单与拍摄恢复。\n"
        "5. 若更新入口也进不去，恢复镜像与 USB 线都不保证能救；停止反复通电并保留现场。\n"
        "本包按 V1 范围交付，未包含 V2 的 3D LUT / 胶片颗粒功能；所有步骤均为离线文档说明，\n"
        "未经真机验证，实际效果与风险需由持卡人自行判断。\n"
    )


def read_me_text(installer_sha: str, recovery_sha: str) -> str:
    return (
        "E-P5 1.8 Setup + Quasi-LUT（V1）操作手册 · READ-ME\n"
        "==================================================\n"
        "证据等级：emu-verified。installable=false、camera_ready=false、physical_camera_test=false。\n"
        "本包未经真机验证，未在机身上安装、启动、拍摄或恢复过；不是可日常使用固件。\n"
        "V1 是 Quasi-LUT（3×3 混色矩阵 + 256 点亮度曲线），不是 3D LUT，也不含胶片颗粒。\n"
        "\n"
        "1. 卡根布局\n"
        "   DCOLYMP/E1089999.BIN            44,826,624 B，头 4F 45 10 80\n"
        "   EP5MODS/CORE.BIN               卡上核心\n"
        "   EP5MODS/LIST.TXT               严格 CRLF 的空名单（不加载插件）\n"
        "   EP5LUT/Q0000001.QLT            Warm 风格数据（576 B）\n"
        "   EP5LUT/Q0000002.QLT            Silver 风格数据（576 B）\n"
        "   RECOVERY/E1089999.BIN.recovery 官方 1.8 原样恢复镜像，仅此一份\n"
        "   SHA256SUMS、manifest.json、先读.txt、READ-ME.txt\n"
        "\n"
        "2. 核对哈希（上机前必须做）\n"
        f"   DCOLYMP/E1089999.BIN            {installer_sha}\n"
        f"   RECOVERY/E1089999.BIN.recovery  {recovery_sha}\n"
        "   Windows 可用 Get-FileHash <文件> -Algorithm SHA256 逐项核对 SHA256SUMS。\n"
        "\n"
        "3. 安装与菜单\n"
        "   - 备份照片与设置，电池充满；候选卡与恢复卡必须物理分开。\n"
        "   - 关机插卡，按住 OK 再打开电源进入原厂 SD 更新；常亮期间不可断电、拔卡或取电池；\n"
        "     常亮后转为约每秒两次均匀闪烁时，把电源开关拨到 OFF，等至少 5 秒，再松开 OK。\n"
        "   - 开机后进入原厂 Setup 菜单，最后一项为独立入口 Quasi-LUT；选项为\n"
        "     Stock / Warm / Silver / Off。Warm 读取 EP5LUT/Q0000001.QLT，\n"
        "     Silver 读取 Q0000002.QLT，Stock/Off 恢复原厂矩阵与曲线且不读卡。\n"
        "   - 方向键移动、OK 提交、返回键退出；半按快门、回放、关机时原厂行为优先。\n"
        "\n"
        "4. 热换与 EP5UI.STAT\n"
        "   换风格只需关机后替换 EP5LUT/Q0000001.QLT 或 Q0000002.QLT（大写 8.3 名称、576 B）。\n"
        "   卡根 EP5UI.STAT 固定三行 C/U/Q：Q 行 <status> <choice> <active> <slot> <seq_hi> <seq_lo>；\n"
        "   0000=Stock、0002=Active、0003=Off、0010..001c 为对应 fail-closed 错误码。\n"
        "   选 Warm/Silver 后应为 0002 且 active=1；失败时自动回原厂表。\n"
        "\n"
        "5. 官方恢复步骤\n"
        "   1) 另取空白卡，只放 DCOLYMP/E1089999.BIN（由 RECOVERY/E1089999.BIN.recovery 改名），\n"
        "      不得同时包含 EP5MODS/ 或 EP5LUT/。\n"
        "   2) 关机插卡，按住 OK 再打开电源进入原厂 SD 更新；常亮期间不可断电、拔卡或取电池。\n"
        "   3) 常亮后转为约每秒两次均匀闪烁时，电源开关拨到 OFF，等至少 5 秒后松开 OK。\n"
        "   4) 正常开机，确认原厂菜单与拍摄恢复；更新入口进不去时不保证能救。\n"
        "\n"
        "6. V1 / V2 范围\n"
        "   本包只交付 V1：Setup 独立入口 + SD 可热换 Quasi-LUT（矩阵 + 亮度曲线）。\n"
        "   3D LUT（17³/33³ 完整三维映射）与胶片颗粒/光晕等空间效果属于 V2，本包未包含。\n"
        "   未经真机验证的边界：机身启动、菜单按键/绘制、取景与直出 JPEG、ORF 完整性、\n"
        "   缓存/并发、耗时与恢复都需要真机验收后才能升级证据等级。\n"
    )


def _write_file(root: Path, relative: str, data: bytes):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def _make_zip(card_root: Path, target: Path):
    files = sorted(path for path in card_root.rglob("*") if path.is_file())
    with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED) as bundle:
        for path in files:
            relative = path.relative_to(card_root).as_posix()
            info = zipfile.ZipInfo(relative, (2026, 12, 30, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            if not relative.isascii():
                info.flag_bits |= 0x800
            bundle.writestr(info, path.read_bytes())
    with zipfile.ZipFile(target) as bundle:
        if bundle.testzip():
            raise PackageError(f"ZIP CRC failure: {target}")
        names = sorted(bundle.namelist())
        if names != sorted(path.relative_to(card_root).as_posix() for path in files):
            raise PackageError("ZIP member list differs from card-root")
        for path in files:
            relative = path.relative_to(card_root).as_posix()
            if bundle.read(relative) != path.read_bytes():
                raise PackageError(f"ZIP readback mismatch: {relative}")


def _git_state():
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, timeout=30).stdout.strip()
        status = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True,
                                text=True, timeout=30).stdout
        return head or None, bool(status.strip())
    except (OSError, subprocess.SubprocessError):
        return None, None


def build_package(out_dir: Path, *, build_dir: Path | None = None,
                  stock_path: Path | None = None, force: bool = False,
                  make_zip: bool = True):
    """Build the full V1 deliverable and run the hard gate; return its report."""
    out = Path(out_dir)
    if out.exists():
        if not force:
            raise FileExistsError(out)
        if out.is_dir():
            shutil.rmtree(out)
        else:
            out.unlink()
    stock_path = Path(stock_path) if stock_path is not None else DEFAULT_STOCK
    if not stock_path.is_file():
        raise PackageError(f"official stock 1.8 image not found: {stock_path}")
    build_info, reused = ensure_build(build_dir)
    composed = compose_installer(build_info, stock_path)
    installer, stock = composed["installer"], composed["stock"]
    if sha256(stock) != STOCK_SHA256:
        raise PackageError("recovery image is not the official E-P5 1.8 image")
    installer_sha = sha256(installer)
    recovery_sha = sha256(stock)

    out.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=out.parent, prefix=".ep5-v1-pkg-"))
    try:
        qlut_work = Path(tempfile.mkdtemp(prefix="ep5-v1-qlut-"))
        try:
            qlut = generate_qlut_presets(qlut_work / "presets")
        finally:
            shutil.rmtree(qlut_work, ignore_errors=True)
        card = stage / "card-root"
        core_bytes = (composed["cores"]["build"] / "core/CORE.BIN").read_bytes()
        list_bytes = b"\r\n"  # strict CRLF, empty plugin list (startup.c skips blank line)
        first = first_read_text(installer_sha, recovery_sha).encode("utf-8")
        readme = read_me_text(installer_sha, recovery_sha).encode("utf-8")
        payload = {
            CARD_IMAGE: installer,
            CORE_IMAGE: core_bytes,
            LIST_TXT: list_bytes,
            QLUT_WARM: qlut["warm"],
            QLUT_SILVER: qlut["silver"],
            RECOVERY_IMAGE: stock,
            FIRST_READ: first,
            READ_ME: readme,
        }
        for relative, data in payload.items():
            _write_file(card, relative, data)
        manifest = {
            "schema": 1,
            "package": "ep5-setup-quasilut-v1",
            "product": "E-P5 1.8 Setup + Quasi-LUT V1 SD card package",
            "evidence_level": "emu-verified",
            "installable": False,
            "camera_ready": False,
            "physical_camera_test": False,
            "scope": {
                "v1": "Setup independent subpage + SD hot-swap Quasi-LUT (3x3 Q8 matrix + 256-point luma curve)",
                "not_v1": ["3D LUT", "film grain/spatial effects", "physical camera verification"],
            },
            "files": {name: sha256(data) for name, data in sorted(payload.items())},
            "images": {
                "installer": {
                    "path": CARD_IMAGE, "bytes": len(installer),
                    "head": "4f 45 10 80", "sha256": installer_sha,
                },
                "recovery": {
                    "path": RECOVERY_IMAGE, "bytes": len(stock),
                    "head": "4f 45 10 80", "sha256": recovery_sha,
                    "official_stock_sha256": STOCK_SHA256,
                },
            },
            "build": {
                "baseline_head": BASELINE_HEAD,
                "core_sha256": sha256(core_bytes),
                "core_bytes": len(core_bytes),
                "core_manifest_sha256": sha256(
                    (composed["cores"]["build"] / "core/manifest.json").read_bytes()),
                "main_sha256": composed["main_sha256"],
                "overlay_sha256": composed["overlay_sha256"],
                "stage1_sha256": composed["stage1_sha256"],
                "ui_static_sha256": composed["ui_static_sha256"],
                "reused_build": reused,
            },
            "oe_container": {
                "checksum_valid": True,
                "blocks": 4,
                "blocks_changed": ["MAIN", "LANGUAGE01"],
                "language_edit_count": composed["language_edit_count"],
            },
            "qlut": qlut["entries"],
            "list_txt": {"path": LIST_TXT, "crlf": True, "entries": [], "bytes": len(list_bytes)},
            "recovery": {
                "path": RECOVERY_IMAGE, "bytes": len(stock), "sha256": recovery_sha,
                "only_file": True,
            },
            "docs": {
                FIRST_READ: {"bytes": len(first), "sha256": sha256(first)},
                READ_ME: {"bytes": len(readme), "sha256": sha256(readme)},
            },
        }
        manifest_bytes = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        _write_file(card, "manifest.json", manifest_bytes)
        sums = "".join(f"{sha256(payload[name])}  {name}\n" for name in sorted(payload))
        _write_file(card, "SHA256SUMS", sums.encode("utf-8"))
        zip_path = stage / ZIP_NAME
        if make_zip:
            _make_zip(card, zip_path)
        else:
            zip_path = None
        stage.rename(out)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise

    card_root = out / "card-root"
    zip_path = out / ZIP_NAME if make_zip else None
    gate_command = [sys.executable, "-X", "utf8", str(ROOT / "tools/verify_v1_package_gate.py"),
                    "--package", str(out), "--build-dir", str(build_info["build"])]
    gate_run = subprocess.run(gate_command, cwd=ROOT, capture_output=True, text=True,
                              timeout=600)
    gate_report = None
    try:
        gate_report = json.loads(gate_run.stdout)
    except ValueError:
        gate_report = {"ok": False, "error": (gate_run.stdout + gate_run.stderr)[-4000:]}
    head, dirty = _git_state()
    report = {
        "schema": 1,
        "ok": gate_run.returncode == 0 and gate_report.get("ok") is True,
        "package": str(out),
        "card_root": str(card_root),
        "zip": ({"path": str(zip_path), "bytes": zip_path.stat().st_size,
                 "sha256": sha256(zip_path.read_bytes())} if zip_path is not None else None),
        "package_report": str(out / REPORT_NAME),
        "manifest": str(card_root / "manifest.json"),
        "manifest_sha256": sha256((card_root / "manifest.json").read_bytes()),
        "evidence_level": "emu-verified",
        "installable": False,
        "camera_ready": False,
        "physical_camera_test": False,
        "build": {
            "dir": str(build_info["build"]),
            "reused": reused,
            "baseline_head": BASELINE_HEAD,
            "git_head": head,
            "git_dirty": dirty,
        },
        "files": {
            name: {"bytes": len(data), "sha256": sha256(data)}
            for name, data in sorted(payload.items())
        },
        "key_files": {
            "DCOLYMP/E1089999.BIN": {
                "bytes": len(installer), "sha256": installer_sha,
                "head": "4f 45 10 80",
            },
            "RECOVERY/E1089999.BIN.recovery": {
                "bytes": len(stock), "sha256": recovery_sha,
            },
            "EP5MODS/CORE.BIN": {
                "bytes": len(core_bytes), "sha256": sha256(core_bytes),
            },
            "EP5MODS/LIST.TXT": {
                "bytes": len(list_bytes), "sha256": sha256(list_bytes),
            },
            "EP5LUT/Q0000001.QLT": {
                "bytes": len(qlut["warm"]), "sha256": sha256(qlut["warm"]),
            },
            "EP5LUT/Q0000002.QLT": {
                "bytes": len(qlut["silver"]), "sha256": sha256(qlut["silver"]),
            },
        },
        "qlut_assets": qlut["entries"],
        "oe_container": {
            "checksum_valid": True,
            "blocks_changed": ["MAIN", "LANGUAGE01"],
            "installer_bytes": len(installer),
        },
        "gate": gate_report,
        "gate_command": " ".join(gate_command),
        "gate_exit_code": gate_run.returncode,
        "gate_stderr": gate_run.stderr[-2000:],
    }
    report_path = out / REPORT_NAME
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8")
    if not report["ok"]:
        print(json.dumps({"ok": False, "error": gate_report.get("error"),
                          "gate": gate_report}, indent=2, ensure_ascii=False),
              file=sys.stderr)
        raise SystemExit(1)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True,
                        help="deliverable directory (writes card-root/, zip and package-report.json)")
    parser.add_argument("--build-dir", type=Path, default=None,
                        help="reuse/build MN103 Stage1+UI+CORE artifacts here "
                             f"(default: {DEFAULT_BUILD_DIR})")
    parser.add_argument("--stock", type=Path, default=DEFAULT_STOCK,
                        help="official E-P5 1.8 image OLY_E_108_1800_0000_0000.BIN")
    parser.add_argument("--force", action="store_true", help="overwrite an existing output directory")
    args = parser.parse_args()
    try:
        report = build_package(args.out, build_dir=args.build_dir, stock_path=args.stock,
                               force=args.force)
    except PackageError as error:
        print(f"error: {error}", file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps({
        "ok": report["ok"],
        "package": report["package"],
        "card_root": report["card_root"],
        "zip": report["zip"],
        "evidence_level": report["evidence_level"],
        "installable": report["installable"],
        "camera_ready": report["camera_ready"],
        "physical_camera_test": report["physical_camera_test"],
        "key_files": report["key_files"],
        "gate_exit_code": report["gate_exit_code"],
        "gate_counts": report["gate"].get("counts"),
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
