"""Desktop-side firmware builder: assign looks to the 7 verified ART slots,
build a custom full-7 firmware, and package it with recovery.

This is the REAL camera path (chroma curves, pure data patch).
It does NOT use the SD LUT runtime (which is still pending hardware proof).
"""
from __future__ import annotations
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.native_film_curves_hq import HQ_LOOKS

# The 7 verified reachable slots (from build_full_film.py / ART_SLOT_AUDIT)
FW_SLOTS = [
    {"id": "soft-focus", "menu": "人像柔暖", "original": "柔焦效果", "mode": 69},
    {"id": "pinhole-i", "menu": "胶片色彩 I", "original": "针孔相机 I", "mode": 73},
    {"id": "pinhole-ii", "menu": "胶片色彩 II", "original": "针孔相机 II", "mode": 106},
    {"id": "pinhole-iii", "menu": "胶片色彩 III", "original": "针孔相机 III", "mode": 108},
    {"id": "diorama", "menu": "风景鲜艳", "original": "立体效果", "mode": 86},
    {"id": "gentle-sepia", "menu": "电影色调", "original": "浓郁色调效果", "mode": 91},
    {"id": "cross-process", "menu": "森山黑白", "original": "负片冲印效果", "mode": 153},
]

# Default assignment (matches the verified full-7 build)
DEFAULT_ASSIGNMENT = {
    "soft-focus": "portra400_hq",
    "pinhole-i": "velvia50_hq",
    "pinhole-ii": "classicchrome_hq",
    "pinhole-iii": "gold200_hq",
    "diorama": "ektar100_hq",
    "gentle-sepia": "cinestill800t_hq",
    "cross-process": "moriyama_bw_hq",
}


def available_hq_looks():
    """Return the built-in HQ looks as (key, name_zh, note) tuples."""
    return [(l.key, l.name_zh, l.note) for l in HQ_LOOKS]


def build_firmware_from_assignment(stock_path: Path, assignment: dict,
                                   labels: dict | None = None,
                                   out_dir: Path | None = None):
    """Build a custom full-7 firmware.

    assignment: {slot_id: look_key_or_cube_path}
    labels: {slot_id: {"zh": "...", "zht": "..."}} (optional menu renames)
    out_dir: output directory (must not exist)

    Returns (firmware_bytes, sha256, report_dict).
    """
    from tools.build_custom_full import SLOT_MAP, build_custom, build_report, write_build
    from tools.build_full_film import SIZE

    config = {"slots": []}
    for slot_id, look_spec in assignment.items():
        if slot_id not in SLOT_MAP:
            raise ValueError(f"unknown slot: {slot_id}")
        entry = {"slot": slot_id, "look": look_spec}
        if labels and slot_id in labels:
            entry["label_zh"] = labels[slot_id].get("zh", "")
            entry["label_zht"] = labels[slot_id].get("zht", "")
        config["slots"].append(entry)

    stock = stock_path.read_bytes()
    fw, slots = build_custom(stock, config)
    assert len(fw) == SIZE
    digest = hashlib.sha256(fw).hexdigest()

    report = build_report(slots, digest)
    if out_dir:
        write_build(out_dir, fw, slots, report)

    return fw, digest, report


def package_kit(stock_path: Path, fw: bytes, digest: str, out_dir: Path, *, report=None):
    """Package the selected factory-preserving curves and a separate recovery ZIP."""
    from tools.build_full_film_kit import write_archive
    from tools.inspect_ep5 import CPU_BASE, STOCK_SHA256, check_stock
    from tools.build_full_film import CARD_FILE, EFFECT_OFFSETS, SIZE
    from external.oly_fw_analysis.tools import oly_container
    import tempfile
    from contextlib import ExitStack

    out_dir = Path(out_dir)
    if out_dir.exists():
        raise FileExistsError(f"Output already exists: {out_dir}")
    stock = stock_path.read_bytes()
    install = (ROOT / "docs/SD_TRIAL.txt").read_text(encoding="utf-8")
    recovery = ("Olympus PEN E-P5 1.8 — 原厂恢复包\n"
                f"{CARD_FILE}，{SIZE:,} 字节，SHA-256：{STOCK_SHA256}\n\n")
    check_stock(stock)
    original = oly_container.parse(stock)[0].payload
    current = oly_container.parse(fw)[0].payload
    for addr in EFFECT_OFFSETS:
        offset = addr - CPU_BASE
        if original[offset:offset+4] != current[offset:offset+4]:
            raise ValueError("custom color kit requires the original ART effect handlers")
    note = (f"Olympus PEN E-P5 1.8 — 自选 ART 色度曲线\n{CARD_FILE} SHA-256 {digest}\n"
            f"官方恢复包 SHA-256 {STOCK_SHA256}\n"
            "机内 ART 使用原厂空间效果，导入的 .cube 由两条色度曲线近似。"
            "本组合待真机验证。针孔菜单用右方向键切换 I/II/III。\n")
    if report is not None:
        if report["firmware_sha256"] != digest:
            raise ValueError("slot report does not describe this firmware")
        for slot in report["slots"]:
            if slot["look"]:
                note += f"{slot['slot']}  {slot.get('label') or ''}  {slot.get('name') or slot['look']}\n"
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    full_name = "E-P5-1.8-Film-CUSTOM-7.zip"
    rec_name = "E-P5-1.8-STOCK-RECOVERY.zip"
    with tempfile.TemporaryDirectory(dir=out_dir.parent) as tmp:
        stage = Path(tmp)
        write_archive(stage / full_name, fw, digest, note + "\n" + install)
        write_archive(stage / rec_name, stock, STOCK_SHA256, recovery + install)
        with ExitStack() as rollback:
            out_dir.mkdir(); rollback.callback(out_dir.rmdir)
            for name in (full_name, rec_name):
                (stage / name).rename(out_dir / name)
                rollback.callback((out_dir / name).unlink)
            rollback.pop_all()
    return out_dir
