"""Build E-P5 still-photo chroma tables for selected factory ART slots.

Usage: python tools/build_custom_full.py <stock.BIN> --config my-looks.json --out build/custom

Example configuration:
{"slots": [{"slot": "pinhole-i", "look": "looks/personal.cube", "label_zh": "个人色彩"},
           {"slot": "pinhole-ii", "look": "classicchrome_hq"}]}

Cube and legacy look-report JSON paths are relative to the configuration file.
Factory ART processing runs with the new color tables.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ep5studio.cube import MAX_BYTES, parse_cube
from ep5studio.native_chroma import fit_native_chroma
from tools.build_full_film import CARD_FILE, NEUTRAL_CASE, SIZE, SLOTS, _IDENTITY, _NEUTRAL_PTRS
from tools.film_update import build_update
from tools.inspect_ep5 import CPU_BASE, check_stock
from tools.native_film_curves_hq import HQ_LOOKS, build_hq_table

SLOT_MAP = {
    "soft-focus": 0, "pinhole-i": 1, "pinhole-ii": 2, "pinhole-iii": 3,
    "diorama": 4, "gentle-sepia": 5, "cross-process": 6,
}


def _legacy_table(points):
    if (not isinstance(points, list) or not 2 <= len(points) <= 15
            or any(not isinstance(p, list) or len(p) != 2 or
                   any(type(v) is not int or not 0 <= v <= 255 for v in p) for p in points)):
        raise ValueError("invalid legacy HQ curve points")
    xs = [x for x, y in points]
    if xs[0] != 0 or xs[-1] != 255 or any(b <= a for a, b in zip(xs, xs[1:])):
        raise ValueError("legacy HQ curve must span 0..255 with increasing input knots")
    return build_hq_table(points)


def resolve_look(spec, base_dir):
    if not isinstance(spec, str) or not spec:
        raise ValueError("look must be a preset key or file path")
    for look in HQ_LOOKS:
        if look.key == spec:
            return (build_hq_table(look.cb_points), build_hq_table(look.cr_points),
                    look.name_zh, None)
    path = Path(base_dir) / spec
    if path.suffix.lower() == ".cube":
        with path.open("rb") as stream:
            source = stream.read(MAX_BYTES + 1)
        cube = parse_cube(source)
        cb, cr, report = fit_native_chroma(cube)
        report["source_cube_sha256"] = hashlib.sha256(source).hexdigest()
        return cb, cr, cube.title or path.stem, report
    if path.suffix.lower() == ".json":
        legacy = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(legacy, dict):
            raise ValueError("expected legacy HQ look-report object")
        return (_legacy_table(legacy.get("cb_points")), _legacy_table(legacy.get("cr_points")),
                legacy.get("name_zh") or path.stem, None)
    raise ValueError(f"unknown look spec {spec!r}")


def _menu_edits(slot, assignment):
    edits = []
    for key, lang in (("label_zh", "lang"), ("label_zht", "lang_zht")):
        label = assignment.get(key) or slot[key]
        if not label:
            continue
        if not slot.get(f"{lang}_off"):
            raise ValueError(f"{assignment['slot']} shares the Pinhole I menu label")
        original = slot[f"{lang}_old"]
        if not isinstance(label, str) or any(ord(char) < 32 or char == "@" for char in label):
            raise ValueError(f"invalid menu label {label!r}")
        for suffix in ("", "_icon"):
            old = slot[f"{lang}{suffix}_old"]
            prefix = old.removesuffix(original)
            before = (old + "\0").encode("utf-16-le")
            after = (prefix + label + "\0").encode("utf-16-le")
            if len(after) > len(before):
                raise ValueError(f"label {label!r} exceeds the menu space for {assignment['slot']}")
            new = after.ljust(len(before), b"\0")
            if new != before:
                edits.append((slot[f"{lang}{suffix}_off"], before, new))
        slot[key] = label
    return edits


def build_custom(stock, config, *, base_dir=ROOT):
    check_stock(stock)
    if not isinstance(config, dict) or not isinstance(config.get("slots"), list) or not config["slots"]:
        raise ValueError("assign at least one ART slot")
    assigned = {}
    for item in config["slots"]:
        if not isinstance(item, dict) or not isinstance(item.get("slot"), str) or item["slot"] not in SLOT_MAP:
            raise ValueError(f"unknown or missing slot in {item!r}")
        if item["slot"] in assigned:
            raise ValueError(f"duplicate slot {item['slot']}")
        assigned[item["slot"]] = item

    from external.oly_fw_analysis.tools import oly_container
    main = oly_container.parse(stock)[0].payload
    edits, language, slots = [], [], []
    for sid, index in SLOT_MAP.items():
        # Preserve factory names for unassigned and newly repurposed slots.
        default = SLOTS[index]
        slot = dict(default, id=sid, look=None, label_zh=None, label_zht=None,
                    curve_changed=False, rerouted=False)
        slots.append(slot)
        if sid not in assigned:
            continue
        item = assigned[sid]
        spec = item.get("look")
        cb, cr, name, report = resolve_look(spec, base_dir)
        slot.update(look=spec, name=name, fit_report=report,
                    cb_table_hex=cb.hex(), cr_table_hex=cr.hex())
        if spec == default["look"]:
            slot.update(label_zh=default["label_zh"], label_zht=default["label_zht"])
        language.extend(_menu_edits(slot, item))
        slot["curve_changed"] = (cb + cr != _IDENTITY * 2)
        if slot["curve_changed"]:
            edits.append((slot["pair"] - CPU_BASE, _IDENTITY * 2, cb + cr))

    soft_changed = slots[0]["curve_changed"]
    # A label-only build still needs one original, byte-equivalent shared
    # reader reroute for the checked MAIN packer. Choose its labeled slot.
    label_only_slot = next((s["id"] for s in slots if s["label_zh"] or s["label_zht"]),
                           None) if language and not edits else None
    for slot in slots:
        if not slot["curve_changed"] and slot["id"] != label_only_slot:
            continue
        offset = slot["jt"] - CPU_BASE
        edits.append((offset, main[offset:offset + 4], struct.pack("<I", NEUTRAL_CASE)))
        slot["rerouted"] = True
        for addr, old, neutral in slot["cmio"]:
            # Legacy per-slot isolation referenced the soft-focus identity.
            # If that slot now has a look, use the matching words of mode 72.
            if soft_changed:
                neutral += _NEUTRAL_PTRS[0] - SLOTS[0]["pair"]
            edits.append((addr - CPU_BASE, struct.pack("<I", old), struct.pack("<I", neutral)))
    if soft_changed:
        for addr, idx in ((0x7e21ced9, 1), (0x7e21ceee, 2), (0x7e21cf19, 4), (0x7e21cf2f, 5)):
            offset = addr - CPU_BASE
            edits.append((offset, main[offset:offset + 4], struct.pack("<I", _NEUTRAL_PTRS[idx])))
    return (build_update(stock, edits, language_edits=language) if edits else stock), slots


def build_report(slots, digest):
    keys = ("look", "name", "label_zh", "label_zht", "curve_changed", "rerouted",
            "cb_table_hex", "cr_table_hex", "fit_report")
    return {"slots": [dict({k: s[k] for k in keys if k in s},
                            slot=s["id"], label=s["label_zh"]) for s in slots],
            "firmware_sha256": digest, "total_slots": len(slots), "effects": "factory-preserved",
            "status": "offline-built", "hardware_verified": False}


def write_build(out, fw, slots, report):
    out = Path(out)
    digest = report["firmware_sha256"]
    labels = [{"off": hex(s[addr]), "want": s[key]} for s in slots
              for key, addr in (("label_zh", "lang_off"), ("label_zht", "lang_zht_off")) if s[key]]
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "build"
        card = stage / CARD_FILE
        card.parent.mkdir(parents=True)
        card.write_bytes(fw)
        if len(fw) != SIZE or hashlib.sha256(card.read_bytes()).hexdigest() != digest:
            raise OSError("firmware read-back mismatch")
        (stage / "SHA256SUMS").write_text(f"{digest}  {CARD_FILE}\n", encoding="ascii")
        for name, data in (("full-report.json", report), ("labels.json", labels)):
            (stage / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        with ExitStack() as rollback:
            out.mkdir()
            rollback.callback(out.rmdir)
            for name in ("SHA256SUMS", "labels.json", "full-report.json", CARD_FILE):
                target = out / name
                if target.parent != out:
                    target.parent.mkdir()
                    rollback.callback(target.parent.rmdir)
                (stage / name).rename(target)
                rollback.callback(target.unlink)
            rollback.pop_all()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.out.exists():
            raise FileExistsError(f"Output already exists: {args.out}")
        config = json.loads(args.config.read_text(encoding="utf-8-sig"))
        fw, slots = build_custom(args.stock.read_bytes(), config, base_dir=args.config.parent)
        digest = hashlib.sha256(fw).hexdigest()
        write_build(args.out, fw, slots, build_report(slots, digest))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(f"{digest}  {args.out / CARD_FILE}")


if __name__ == "__main__":
    main()
