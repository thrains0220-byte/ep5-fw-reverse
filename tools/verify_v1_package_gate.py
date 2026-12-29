#!/usr/bin/env python3
"""Fail-closed hard gate for the V1 Setup + Quasi-LUT SD card package.

Checks every delivered byte, the safety flags, the OE container, the recovery
image independence, CORE.BIN/LIST.TXT/QLUT assets and the human documents.
Importable (`verify_package`) and usable as a standalone CLI that exits non-zero
on any violation. No camera, card or firmware execution is involved.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ep5studio.native_card import validate_core as validate_core_image  # noqa: E402
from ep5studio.qlut import TOTAL_BYTES as QLUT_BYTES, unpack_qlut  # noqa: E402
from tools import setup_menu_hook, stock_identity  # noqa: E402
from tools.film_update import _check_helper, _edited_payload  # noqa: E402

CARD_IMAGE = "DCOLYMP/E1089999.BIN"
RECOVERY_IMAGE = "RECOVERY/E1089999.BIN.recovery"
CORE_IMAGE = "EP5MODS/CORE.BIN"
LIST_TXT = "EP5MODS/LIST.TXT"
QLUT_WARM = "EP5LUT/Q0000001.QLT"
QLUT_SILVER = "EP5LUT/Q0000002.QLT"
FIRST_READ = "先读.txt"
READ_ME = "READ-ME.txt"

PAYLOAD_FILES = (
    CARD_IMAGE, CORE_IMAGE, LIST_TXT, QLUT_WARM, QLUT_SILVER,
    RECOVERY_IMAGE, FIRST_READ, READ_ME,
)
METADATA_FILES = ("manifest.json", "SHA256SUMS")

RAW_BYTES = 44_826_624
RAW_HEAD = bytes.fromhex("4f451080")
STOCK_SHA256 = stock_identity.RECOVERY_SHA256  # cc59a4e1...b5cfd
BASELINE_HEAD = "3256df9e63c911b26abd76abe442605a9ffe8106"

# Main decoded image: everything may differ only inside these declared sites and
# static regions (the same declarations the Stage1 overlay build checks).
MAIN_BASE = stock_identity.MAIN_BASE
UI_BASE, UI_LIMIT = 0x7E120080, 0x7E128000
STAGE1_BASE, STAGE1_LIMIT = 0x7E128010, 0x7E12A000

SAFETY_FLAGS = ("installable", "camera_ready", "physical_camera_test")
EVIDENCE_LEVEL = "emu-verified"

# Human document hard anchors. Both 先读.txt and READ-ME.txt must carry every one.
DOC_ANCHORS = (
    "Setup", "Quasi-LUT", "Stock", "Warm", "Silver", "Off",
    "Q0000001.QLT", "Q0000002.QLT", "EP5UI.STAT",
    "installable=false", "camera_ready=false", "physical_camera_test=false",
    "官方恢复", "按住 OK", "常亮",
    "3D LUT", "胶片颗粒", "未经真机验证",
)
BANNED_DOC_PHRASES = (
    "针孔 I 选 Warm", "不显示自定义菜单", "仍然看不到菜单",
    "installable=true", "camera_ready=true", "physical_camera_test=true",
    "已通过真机验收",
)

MODULE_RULE = re.compile(r"[A-Z0-9_-]{1,8}\.E5P\Z")
ASSET_RULE = re.compile(r"[A-Z0-9_-]{1,8}\.(?:LUT|CFG)\Z")
HEX64 = re.compile(r"[0-9a-f]{64}\Z")


class V1PackageGateError(ValueError):
    """A hard V1 package gate check failed."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _dig(mapping, *keys):
    value = mapping
    for key in keys:
        if not isinstance(value, dict) or key not in value:
            raise V1PackageGateError("manifest.json is missing " + ".".join(keys))
        value = value[key]
    return value


def _walk_files(root: Path):
    if root.is_symlink() or not root.is_dir():
        raise V1PackageGateError(f"card-root is not a plain directory: {root}")
    files = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        for directory in list(dirnames):
            candidate = current / directory
            if candidate.is_symlink():
                raise V1PackageGateError(f"symlink directory is not allowed: {candidate}")
        for filename in filenames:
            path = current / filename
            if path.is_symlink() or not path.is_file():
                raise V1PackageGateError(f"non-regular card file is not allowed: {path}")
            files[path.relative_to(root).as_posix()] = path
    return files


def _parse_sums(text: str):
    entries = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            raise V1PackageGateError(f"SHA256SUMS line {number} is blank")
        parts = line.split(None, 1)
        if len(parts) != 2 or not HEX64.match(parts[0]):
            raise V1PackageGateError(f"SHA256SUMS line {number} is malformed: {line!r}")
        name = parts[1].strip()
        if not name:
            raise V1PackageGateError(f"SHA256SUMS line {number} has no file name")
        if name in entries:
            raise V1PackageGateError(f"SHA256SUMS lists {name} twice")
        entries[name] = parts[0]
    return entries


def _parse_startup_list(data: bytes):
    """Mirror firmware/core/startup.c parse() plus the requested strict CRLF."""
    if len(data) > 256:
        raise V1PackageGateError(
            f"LIST.TXT is {len(data)} B; startup.c reads at most 256 B")
    if not data:
        return []
    if not data.endswith(b"\r\n"):
        raise V1PackageGateError("LIST.TXT is not strict CRLF (missing final CRLF)")
    for index, byte in enumerate(data):
        if byte == 0x0A and (index == 0 or data[index - 1] != 0x0D):
            raise V1PackageGateError("LIST.TXT contains a bare LF; strict CRLF is required")
        if byte == 0x0D and (index + 1 >= len(data) or data[index + 1] != 0x0A):
            raise V1PackageGateError("LIST.TXT contains a bare CR; strict CRLF is required")
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        raise V1PackageGateError("LIST.TXT must be ASCII") from None
    entries = []
    seen = set()
    for number, raw_line in enumerate(text.split("\r\n")[:-1], 1):
        if not raw_line:
            continue  # startup.c skips blank lines
        line = raw_line
        split = len(line)
        for index, char in enumerate(line):
            if char in (" ", "\t"):
                split = index
                break
        module = line[:split]
        if not MODULE_RULE.match(module):
            raise V1PackageGateError(
                f"LIST.TXT line {number} module name is not valid startup.c 8.3 syntax: {line!r}")
        if module in seen:
            raise V1PackageGateError(f"LIST.TXT line {number} repeats module {module}")
        if len(entries) == 8:
            raise V1PackageGateError("LIST.TXT exceeds EP5_STARTUP_LIMIT (8 entries)")
        asset = None
        rest = line[split:]
        if rest:
            rest = rest.lstrip(" \t")
            if rest:
                if not ASSET_RULE.match(rest):
                    raise V1PackageGateError(
                        f"LIST.TXT line {number} asset name is not valid startup.c 8.3 "
                        f"syntax: {line!r}")
                asset = rest
        entries.append({"module": module, "asset": asset})
        seen.add(module)
    return entries


def _load_manifest_and_files(card_root: Path):
    files = _walk_files(card_root)
    for name in (*PAYLOAD_FILES, *METADATA_FILES):
        if name not in files:
            raise V1PackageGateError(f"card-root is missing required file: {name}")
    payload = set(files) - set(METADATA_FILES)
    if payload != set(PAYLOAD_FILES):
        extra = sorted(payload - set(PAYLOAD_FILES))
        missing = sorted(set(PAYLOAD_FILES) - payload)
        raise V1PackageGateError(
            f"card-root payload file set differs from V1 layout (extra: {extra or 'none'}; "
            f"missing: {missing or 'none'})")
    try:
        manifest = json.loads(files["manifest.json"].read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise V1PackageGateError(f"manifest.json is not valid UTF-8 JSON: {exc}") from None
    if not isinstance(manifest, dict):
        raise V1PackageGateError("manifest.json must be a JSON object")
    return files, payload, manifest


def _check_manifest_safety(manifest, checks):
    for flag in SAFETY_FLAGS:
        if flag not in manifest:
            raise V1PackageGateError(f"manifest.json is missing safety flag: {flag}")
        value = manifest[flag]
        if type(value) is not bool or value is not False:
            raise V1PackageGateError(
                f"manifest.json safety flag {flag} must be strict boolean false, saw {value!r}")
    checks["manifest_safety_flags"] = "installable=false, camera_ready=false, physical_camera_test=false"
    level = manifest.get("evidence_level")
    if level != EVIDENCE_LEVEL:
        raise V1PackageGateError(
            f"manifest.json evidence_level must be {EVIDENCE_LEVEL!r}, saw {level!r}")
    checks["manifest_evidence_level"] = level


def _check_hashes(card_root, files, payload, manifest, checks):
    recomputed = {name: sha256(files[name].read_bytes()) for name in sorted(payload)}
    manifest_files = _dig(manifest, "files")
    if not isinstance(manifest_files, dict):
        raise V1PackageGateError("manifest.json files must be an object")
    if set(manifest_files) != payload:
        extra = sorted(set(manifest_files) - payload)
        missing = sorted(payload - set(manifest_files))
        raise V1PackageGateError(
            "manifest.json files set differs from card-root payload "
            f"(extra: {extra or 'none'}; missing: {missing or 'none'})")
    wrong = [name for name, digest in recomputed.items() if manifest_files.get(name) != digest]
    if wrong:
        raise V1PackageGateError("manifest.json hash mismatch: " + ", ".join(wrong))
    checks["manifest_hashes"] = f"{len(payload)} card payload files match manifest.json"

    try:
        sums_text = files["SHA256SUMS"].read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise V1PackageGateError("SHA256SUMS must be UTF-8") from None
    sums = _parse_sums(sums_text)
    if set(sums) != payload:
        extra = sorted(set(sums) - payload)
        missing = sorted(payload - set(sums))
        raise V1PackageGateError(
            "SHA256SUMS file set differs from card-root payload "
            f"(extra: {extra or 'none'}; missing: {missing or 'none'})")
    wrong = [name for name, digest in recomputed.items() if sums.get(name) != digest]
    if wrong:
        raise V1PackageGateError("SHA256SUMS hash mismatch: " + ", ".join(wrong))
    checks["sha256sums"] = f"{len(sums)} card payload files match SHA256SUMS"
    return recomputed


def _check_build_binding(manifest, recomputed, build_dir, checks):
    build_meta = _dig(manifest, "build")
    if build_meta.get("baseline_head") != BASELINE_HEAD:
        raise V1PackageGateError(
            f"manifest build.baseline_head must be {BASELINE_HEAD}, saw "
            f"{build_meta.get('baseline_head')!r}")
    core_sha = recomputed[CORE_IMAGE]
    if build_meta.get("core_sha256") != core_sha:
        raise V1PackageGateError("manifest build.core_sha256 does not match EP5MODS/CORE.BIN")
    checks["core_build_sha256"] = core_sha
    expected_overlay = None
    if build_dir is None:
        return expected_overlay
    build = Path(build_dir)
    core_build = build / "core/CORE.BIN"
    core_manifest = build / "core/manifest.json"
    stage1_manifest_path = build / "stage1/manifest.json"
    overlay = build / "stage1/MAIN.overlay.bin"
    stage1 = build / "stage1/stage1.bin"
    ui_bin = build / "stage1/ui-static/ui-static.bin"
    for path in (core_build, core_manifest, stage1_manifest_path, overlay, stage1, ui_bin):
        if not path.is_file():
            raise V1PackageGateError(f"build directory is incomplete: missing {path}")
    if sha256(core_build.read_bytes()) != core_sha:
        raise V1PackageGateError("EP5MODS/CORE.BIN differs from build/core/CORE.BIN hash")
    core_report = json.loads(core_manifest.read_text(encoding="utf-8"))
    if core_report.get("sha256") != core_sha:
        raise V1PackageGateError("build core manifest sha256 differs from EP5MODS/CORE.BIN")
    stage1_report = json.loads(stage1_manifest_path.read_text(encoding="utf-8"))
    for report, label in ((core_report, "core"), (stage1_report, "stage1")):
        for name, digest in (report.get("source_sha256") or {}).items():
            source = ROOT / name
            if not source.is_file() or sha256(source.read_bytes()) != digest:
                raise V1PackageGateError(f"stale {label} build source: {name}")
    overlay_bytes = overlay.read_bytes()
    if sha256(overlay_bytes) != stage1_report.get("overlay_sha256"):
        raise V1PackageGateError("build MAIN.overlay.bin hash differs from stage1 manifest")
    if sha256(stage1.read_bytes()) != stage1_report.get("stage1_sha256"):
        raise V1PackageGateError("build stage1.bin hash differs from stage1 manifest")
    ui_report = stage1_report.get("ui") or {}
    if sha256(ui_bin.read_bytes()) != ui_report.get("bin_sha256"):
        raise V1PackageGateError("build ui-static.bin hash differs from stage1 manifest")
    if build_meta.get("overlay_sha256") != stage1_report.get("overlay_sha256"):
        raise V1PackageGateError("manifest build.overlay_sha256 differs from build manifest")
    if build_meta.get("stage1_sha256") != stage1_report.get("stage1_sha256"):
        raise V1PackageGateError("manifest build.stage1_sha256 differs from build manifest")
    if build_meta.get("ui_static_sha256") != ui_report.get("bin_sha256"):
        raise V1PackageGateError("manifest build.ui_static_sha256 differs from build manifest")
    expected_overlay = overlay_bytes
    checks["build_binding"] = f"build artifacts match {build}"
    return expected_overlay


def _check_recovery(card_root, files, recomputed, manifest, checks):
    recovery_dir = card_root / "RECOVERY"
    if not recovery_dir.is_dir() or recovery_dir.is_symlink():
        raise V1PackageGateError("RECOVERY/ must be a plain directory")
    for dirpath, dirnames, filenames in os.walk(recovery_dir, followlinks=False):
        current = Path(dirpath)
        if current != recovery_dir:
            raise V1PackageGateError(
                f"RECOVERY/ must not contain subdirectories: {current.relative_to(card_root)}")
        if dirnames:
            raise V1PackageGateError(
                "RECOVERY/ must not contain subdirectories: " + ", ".join(sorted(dirnames)))
        for filename in filenames:
            relative = (current / filename).relative_to(card_root).as_posix()
            if relative != RECOVERY_IMAGE:
                raise V1PackageGateError(
                    f"RECOVERY/ may contain only {RECOVERY_IMAGE}, found {relative}")
    if sorted(name for name in files if name.startswith("RECOVERY/")) != [RECOVERY_IMAGE]:
        raise V1PackageGateError("RECOVERY/ must contain exactly one recovery image")
    data = files[RECOVERY_IMAGE].read_bytes()
    if len(data) != RAW_BYTES:
        raise V1PackageGateError(
            f"{RECOVERY_IMAGE} is {len(data)} B, expected {RAW_BYTES}")
    if data[:4] != RAW_HEAD:
        raise V1PackageGateError(
            f"{RECOVERY_IMAGE} head is {data[:4].hex(' ')}, expected 4f 45 10 80")
    digest = recomputed[RECOVERY_IMAGE]
    if digest != STOCK_SHA256:
        raise V1PackageGateError(
            f"{RECOVERY_IMAGE} SHA-256 {digest} is not official 1.8 {STOCK_SHA256}")
    require_manifest = _dig(manifest, "recovery")
    if require_manifest.get("sha256") != STOCK_SHA256:
        raise V1PackageGateError("manifest recovery.sha256 is not the official 1.8 fingerprint")
    if require_manifest.get("path") != RECOVERY_IMAGE:
        raise V1PackageGateError("manifest recovery.path is not RECOVERY/E1089999.BIN.recovery")
    checks["recovery_independence"] = (
        f"RECOVERY/ contains only {RECOVERY_IMAGE} (sha256 {digest})")
    return data


def _allowed_main_intervals():
    intervals = []
    for table in (stock_identity.PATCH_SITES, stock_identity.SETUP_MENU_SITES,
                  stock_identity.QLUT_SITES):
        for address, expected, _label in table:
            start = address - MAIN_BASE
            intervals.append((start, start + len(bytes.fromhex(expected))))
    intervals.append((UI_BASE - MAIN_BASE, UI_LIMIT - MAIN_BASE))
    intervals.append((STAGE1_BASE - MAIN_BASE, STAGE1_LIMIT - MAIN_BASE))
    return intervals


def _check_oe_container(candidate, recovery, manifest, checks, expected_overlay=None):
    if len(candidate) != RAW_BYTES:
        raise V1PackageGateError(
            f"{CARD_IMAGE} is {len(candidate)} B, expected {RAW_BYTES}")
    if candidate[:4] != RAW_HEAD:
        raise V1PackageGateError(
            f"{CARD_IMAGE} head is {candidate[:4].hex(' ')}, expected 4f 45 10 80")
    if len(recovery) != RAW_BYTES or recovery[:4] != RAW_HEAD:
        raise V1PackageGateError("recovery image is not a 44,826,624 B raw OE container")
    _check_helper()
    from external.oly_fw_analysis.tools import oly_container
    candidate_blocks = oly_container.parse(candidate)
    stock_blocks = oly_container.parse(recovery)
    if len(candidate_blocks) != 4 or len(stock_blocks) != 4:
        raise V1PackageGateError("OE container block count is not the pinned 4-block layout")
    if [b.kind for b in candidate_blocks] != [0x100, 0x101, 0x106, 0x104]:
        raise V1PackageGateError("OE container block kinds differ from E-P5 1.8 layout")
    if oly_container.reconstruct(candidate_blocks) != candidate:
        raise V1PackageGateError("candidate OE container round-trip failed")
    if oly_container.reconstruct(stock_blocks) != recovery:
        raise V1PackageGateError("stock recovery OE container round-trip failed")
    for block in candidate_blocks:
        total = (oly_container.sum32(block.header) + oly_container.sum32(block.payload) +
                 oly_container.sum32(block.trailer)) & 0xFFFFFFFF
        if total != 0 or block.header[:28] != block.trailer[:28]:
            raise V1PackageGateError(
                f"candidate OE block {block.index} checksum/header mismatch")
    checks["oe_checksum_valid"] = "4/4 OE blocks checksum_valid=true"
    for index, (block, stock_block) in enumerate(zip(candidate_blocks, stock_blocks)):
        if block.header != stock_block.header:
            raise V1PackageGateError(f"OE block {index} header differs from stock")
        if block.trailer[:28] != stock_block.trailer[:28]:
            raise V1PackageGateError(f"OE block {index} trailer metadata differs from stock")
    names = ("MAIN", "LANGUAGE01", "BLOCK2", "BLOCK3")
    changed = [name for name, block, stock_block in
               zip(names, candidate_blocks, stock_blocks)
               if block.payload != stock_block.payload]
    if changed != ["MAIN", "LANGUAGE01"]:
        raise V1PackageGateError(
            f"OE blocks_changed must be ['MAIN', 'LANGUAGE01'], saw {changed!r}")
    for index in (2, 3):
        if candidate_blocks[index].payload != stock_blocks[index].payload:
            raise V1PackageGateError(f"OE block {index} payload changed but is undeclared")
    stock_main = stock_blocks[0].payload
    candidate_main = candidate_blocks[0].payload
    stock_lang = stock_blocks[1].payload
    candidate_lang = candidate_blocks[1].payload
    if len(candidate_main) != len(stock_main) or len(candidate_lang) != len(stock_lang):
        raise V1PackageGateError("decoded MAIN/LANGUAGE01 payload sizes differ from stock")
    language_edits, _language_report = setup_menu_hook.language_edits(stock_lang)
    expected_language = bytes(_edited_payload(stock_lang, language_edits))
    if candidate_lang != expected_language:
        raise V1PackageGateError(
            "LANGUAGE01 payload is not exactly the declared Setup option language edit")
    import numpy as np
    left = np.frombuffer(candidate_main, dtype=np.uint8)
    right = np.frombuffer(stock_main, dtype=np.uint8)
    differing = np.flatnonzero(left != right)
    allowed = np.zeros(len(stock_main), dtype=bool)
    for start, end in _allowed_main_intervals():
        if start < 0 or end > len(stock_main) or start >= end:
            raise V1PackageGateError("declared MAIN patch interval lies outside MAIN")
        allowed[start:end] = True
    stray = differing[~allowed[differing]] if len(differing) else differing
    if len(stray):
        address = MAIN_BASE + int(stray[0])
        raise V1PackageGateError(
            f"MAIN changed {len(stray)} byte(s) outside declared patch sites/static regions "
            f"(first at {address:#010x})")
    if expected_overlay is not None and candidate_main != expected_overlay:
        raise V1PackageGateError(
            "DCOLYMP MAIN payload differs from the build's MAIN.overlay.bin")
    block_meta = _dig(manifest, "oe_container")
    if block_meta.get("checksum_valid") is not True:
        raise V1PackageGateError("manifest oe_container.checksum_valid must be true")
    if block_meta.get("blocks_changed") != ["MAIN", "LANGUAGE01"]:
        raise V1PackageGateError(
            "manifest oe_container.blocks_changed must be ['MAIN', 'LANGUAGE01']")
    build_meta = _dig(manifest, "build")
    main_sha = sha256(candidate_main)
    if build_meta.get("main_sha256") != main_sha:
        raise V1PackageGateError("manifest build.main_sha256 does not match candidate MAIN")
    if build_meta.get("overlay_sha256") != sha256(candidate_main):
        raise V1PackageGateError(
            "manifest build.overlay_sha256 does not match candidate MAIN overlay")
    checks["oe_container_blocks"] = "checksum_valid=true, blocks_changed=['MAIN','LANGUAGE01']"
    checks["main_declared_changes_only"] = (
        f"{len(differing)} changed MAIN bytes all inside declared patch sites/static regions")
    return {
        "checksum_valid": True,
        "blocks_changed": changed,
        "main_sha256": main_sha,
        "differing_main_bytes": int(len(differing)),
    }


def _check_core(core_bytes, manifest, checks):
    try:
        info = validate_core_image(core_bytes)
    except ValueError as exc:
        raise V1PackageGateError(f"{CORE_IMAGE} failed CORE image validation: {exc}") from None
    checks["core_image"] = (
        f"valid CORE.BIN header/CRC, init={info['initialized_bytes']} B, "
        f"memory={info['memory_bytes']} B")
    return info


def _check_list(list_bytes, manifest, checks):
    entries = _parse_startup_list(list_bytes)
    meta = _dig(manifest, "list_txt")
    if meta.get("crlf") is not True:
        raise V1PackageGateError("manifest list_txt.crlf must be true")
    if meta.get("entries") != entries:
        raise V1PackageGateError("manifest list_txt.entries differs from LIST.TXT parse")
    checks["list_txt"] = f"strict CRLF startup.c syntax, {len(entries)} entries"
    return entries


def _check_qlut(warm_raw, silver_raw, manifest, checks):
    for name, raw in (("Q0000001.QLT", warm_raw), ("Q0000002.QLT", silver_raw)):
        if len(raw) != QLUT_BYTES or len(raw) != 576:
            raise V1PackageGateError(f"{name} is {len(raw)} B, expected 576")
    try:
        warm = unpack_qlut(warm_raw)
        silver = unpack_qlut(silver_raw)
    except ValueError as exc:
        raise V1PackageGateError(f"EP5QLUT unpack validation failed: {exc}") from None
    for name, raw in (("Q0000001.QLT", warm_raw), ("Q0000002.QLT", silver_raw)):
        payload_crc = struct.unpack_from("<I", raw, 0x18)[0]
        header_crc = struct.unpack_from("<I", raw, 0x1C)[0]
        if payload_crc != (zlib.crc32(raw[0x20:]) & 0xFFFFFFFF):
            raise V1PackageGateError(f"{name} payload CRC32 mismatch")
        if header_crc != (zlib.crc32(raw[:0x1C]) & 0xFFFFFFFF):
            raise V1PackageGateError(f"{name} header CRC32 mismatch")
    if (warm.name, warm.slot, warm.sequence) != ("WARM", 1, 2):
        raise V1PackageGateError(
            f"Q0000001.QLT must be WARM slot=1 sequence=2, saw "
            f"{warm.name}/{warm.slot}/{warm.sequence}")
    if (silver.name, silver.slot, silver.sequence) != ("SILVER", 2, 3):
        raise V1PackageGateError(
            f"Q0000002.QLT must be SILVER slot=2 sequence=3, saw "
            f"{silver.name}/{silver.slot}/{silver.sequence}")
    if warm_raw == silver_raw or (warm.matrix == silver.matrix and warm.tone == silver.tone):
        raise V1PackageGateError("WARM and SILVER EP5QLUT binaries are not distinguishable")
    qlut_meta = _dig(manifest, "qlut")
    for path, expected, raw in ((QLUT_WARM, warm, warm_raw), (QLUT_SILVER, silver, silver_raw)):
        entry = _dig(qlut_meta, path)
        if (entry.get("name"), entry.get("slot"), entry.get("sequence"),
                entry.get("sha256")) != (expected.name, expected.slot, expected.sequence,
                                         sha256(raw)):
            raise V1PackageGateError(f"manifest qlut entry differs from {path}")
    checks["qlut_assets"] = (
        "Q0000001.QLT=WARM slot=1 seq=2, Q0000002.QLT=SILVER slot=2 seq=3, "
        "576 B, dual CRC32 valid, distinct binaries")
    return {"warm": {"name": warm.name, "slot": warm.slot, "sequence": warm.sequence,
                     "sha256": sha256(warm_raw)},
            "silver": {"name": silver.name, "slot": silver.slot, "sequence": silver.sequence,
                       "sha256": sha256(silver_raw)}}


def _check_documents(first_raw, readme_raw, manifest, recomputed, checks):
    installer_sha = recomputed[CARD_IMAGE]
    recovery_sha = recomputed[RECOVERY_IMAGE]
    if _dig(manifest, "images", "installer", "sha256") != installer_sha:
        raise V1PackageGateError("manifest images.installer.sha256 differs from card image")
    if _dig(manifest, "images", "recovery", "sha256") != recovery_sha:
        raise V1PackageGateError("manifest images.recovery.sha256 differs from recovery image")
    if _dig(manifest, "images", "installer", "head") != "4f 45 10 80":
        raise V1PackageGateError("manifest images.installer.head must be 4f 45 10 80")
    if int(_dig(manifest, "images", "installer", "bytes")) != RAW_BYTES:
        raise V1PackageGateError("manifest images.installer.bytes must be 44826624")
    for name, raw in ((FIRST_READ, first_raw), (READ_ME, readme_raw)):
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise V1PackageGateError(f"{name} is not valid UTF-8: {exc}") from None
        for label, digest in (("installer", installer_sha), ("recovery", recovery_sha)):
            if digest not in text:
                raise V1PackageGateError(
                    f"{name} does not contain the exact {label} manifest SHA-256 {digest}")
        missing = [anchor for anchor in DOC_ANCHORS if anchor not in text]
        if missing:
            raise V1PackageGateError(
                f"{name} is missing required fact anchors: " + ", ".join(missing))
        banned = [phrase for phrase in BANNED_DOC_PHRASES if phrase in text]
        if banned:
            raise V1PackageGateError(
                f"{name} contains banned stale/false wording: " + ", ".join(banned))
    checks["human_documents"] = (
        f"{FIRST_READ} and {READ_ME} carry exact manifest hashes, all {len(DOC_ANCHORS)} "
        "fact anchors and zero banned phrases")


def verify_package(package=None, *, card_root=None, build_dir=None):
    """Run every hard check and return a report; raise V1PackageGateError on failure."""
    if card_root is not None:
        root = Path(card_root)
    elif package is not None:
        package = Path(package)
        if (package / "card-root").is_dir():
            root = package / "card-root"
        elif (package / "manifest.json").is_file():
            root = package
        else:
            raise V1PackageGateError(
                f"{package} has neither card-root/ nor manifest.json")
    else:
        raise V1PackageGateError("verify_package needs package or card_root")
    checks = {}
    files, payload, manifest = _load_manifest_and_files(root)
    _check_manifest_safety(manifest, checks)
    recomputed = _check_hashes(root, files, payload, manifest, checks)
    expected_overlay = _check_build_binding(manifest, recomputed, build_dir, checks)
    recovery_bytes = _check_recovery(root, files, recomputed, manifest, checks)
    candidate_bytes = files[CARD_IMAGE].read_bytes()
    oe_report = _check_oe_container(candidate_bytes, recovery_bytes, manifest, checks,
                                    expected_overlay=expected_overlay)
    core_info = _check_core(files[CORE_IMAGE].read_bytes(), manifest, checks)
    list_entries = _check_list(files[LIST_TXT].read_bytes(), manifest, checks)
    qlut_report = _check_qlut(files[QLUT_WARM].read_bytes(), files[QLUT_SILVER].read_bytes(),
                              manifest, checks)
    _check_documents(files[FIRST_READ].read_bytes(), files[READ_ME].read_bytes(),
                     manifest, recomputed, checks)
    if manifest.get("package") not in (None, "ep5-setup-quasilut-v1"):
        raise V1PackageGateError("manifest.json package name is not ep5-setup-quasilut-v1")
    return {
        "ok": True,
        "package": str(root),
        "manifest": str(root / "manifest.json"),
        "evidence_level": EVIDENCE_LEVEL,
        "installable": False,
        "camera_ready": False,
        "physical_camera_test": False,
        "blocks_changed": oe_report["blocks_changed"],
        "checksum_valid": oe_report["checksum_valid"],
        "installer_bytes": RAW_BYTES,
        "installer_sha256": recomputed[CARD_IMAGE],
        "recovery_bytes": len(recovery_bytes),
        "recovery_sha256": recomputed[RECOVERY_IMAGE],
        "core_sha256": recomputed[CORE_IMAGE],
        "qlut": qlut_report,
        "list_entries": len(list_entries),
        "payload_files": len(payload),
        "sha256sums_entries": len(payload),
        "counts": {
            "checks": len(checks),
            "payload_files": len(payload),
            "sha256_files": len(payload),
            "main_changed_bytes": oe_report["differing_main_bytes"],
            "oe_blocks": 4,
            "qlut_files": 2,
            "doc_anchors_per_file": len(DOC_ANCHORS),
        },
        "checks": checks,
    }


# Short alias for callers that prefer gate(...).
gate = verify_package
check_package = verify_package


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--package", type=Path, default=None,
                        help="delivery directory containing card-root/ (or a card-root)")
    parser.add_argument("--card-root", type=Path, default=None,
                        help="explicit card-root directory")
    parser.add_argument("--build-dir", type=Path, default=None,
                        help="native Stage1/UI/CORE build directory to bind CORE/overlay hashes")
    parser.add_argument("--out", type=Path, default=None, help="write the JSON report here")
    args = parser.parse_args()
    try:
        if args.package is None and args.card_root is None:
            raise V1PackageGateError("one of --package or --card-root is required")
        report = verify_package(args.package, card_root=args.card_root,
                                build_dir=args.build_dir)
    except V1PackageGateError as error:
        report = {"ok": False, "error": str(error)}
    except (OSError, ValueError, KeyError, TypeError) as error:
        report = {"ok": False, "error": f"{type(error).__name__}: {error}"}
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if report.get("ok") is not True:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
