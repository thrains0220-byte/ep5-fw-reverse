"""Assemble the delivery card layout from a native build and gate it (tier 3).

This is the deployment gate the packer and the audit share, driven from the
tier-3 build instead of the W18 artefacts:

  1. compose the raw installer image from `<build>/stage1` (same `compose()`
     the trial builder uses, so a container can only carry declared edits);
  2. take the official stock image from `--stock` as the recovery image;
  3. assemble the one card layout with the canonical documents;
  4. run `card_package.gate()` on the in-memory package and on the written
     directory;
  5. run the negative controls: a shell at the card path, a shell with matching
     SHA256SUMS, the old `installer/` path and a second same-named BIN.

Nothing is executed, no camera is opened and no card is written.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import card_docs, card_package, setup_menu_hook, stock_identity
from tools.build_native_core_trial import compose
from tools.film_update import build_update, _check_helper, _edited_payload
from tools.inspect_ep5 import STOCK_SHA256, check_stock


def compose_installer(build, stock_path):
    """Rebuild the raw installer image from the verified native build."""
    build = Path(build)
    fast = json.loads((build / "verification.json").read_text(encoding="utf-8"))
    profile = fast["stage1"]
    stock = Path(stock_path).read_bytes()
    check_stock(stock)
    _check_helper()
    from external.oly_fw_analysis.tools import oly_container
    blocks = oly_container.parse(stock)
    main = bytes(blocks[0].payload)
    stock_identity.verify(main)
    overlay = (build / "stage1/MAIN.overlay.bin").read_bytes()
    stage1 = (build / "stage1/stage1.bin").read_bytes()
    ui_bytes = (build / "stage1/ui-static/ui-static.bin").read_bytes()
    if (hashlib.sha256(main).hexdigest() != profile["main_sha256"]
            or hashlib.sha256(overlay).hexdigest() != profile["overlay_sha256"]
            or hashlib.sha256(stage1).hexdigest() != profile["stage1_sha256"]
            or hashlib.sha256(ui_bytes).hexdigest() != profile["ui"]["bin_sha256"]):
        raise ValueError("changed native overlay")
    edits = compose(main, overlay, stage1, ui_bytes, profile)
    language_edits, language_report = setup_menu_hook.language_edits(bytes(blocks[1].payload))
    if profile.get("setup_hook", {}).get("language") != language_report:
        raise ValueError("Setup language plan differs from the stage1 manifest")
    candidate = build_update(stock, edits, language_edits=language_edits)
    parsed = oly_container.parse(candidate)
    expected_lang = bytes(_edited_payload(blocks[1].payload, language_edits))
    if (bytes(parsed[0].payload) != overlay or bytes(parsed[1].payload) != expected_lang
            or parsed[2:] != blocks[2:]
            or any(b.header[:28] != b.trailer[:28] for b in parsed)
            or oly_container.reconstruct(parsed) != candidate
            or len(candidate) != len(stock)):
        raise ValueError("independent container roundtrip/block/checksum gate failed")
    return candidate, stock, language_report


def pick_card(build, explicit):
    if explicit:
        return Path(explicit)
    for name in ("card-lut", "card-lut-mono"):
        path = Path(build) / name
        if (path / "EP5MODS").is_dir():
            return path
    raise ValueError("no prepared card under %s" % build)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True,
                        help="native build directory from tools/verify_native_core.py")
    parser.add_argument("--stock", type=Path,
                        default=ROOT / "data/ep5-stock/OLY_E_108_1800_0000_0000.BIN")
    parser.add_argument("--card", type=Path, default=None,
                        help="prepared card directory (default: <build>/card-lut[-mono])")
    parser.add_argument("--out", type=Path, required=True, help="package directory to write")
    parser.add_argument("--json", type=Path, required=True)
    args = parser.parse_args()

    installer, stock, language = compose_installer(args.build, args.stock)
    if hashlib.sha256(stock).hexdigest() != STOCK_SHA256:
        raise ValueError("recovery image is not the stock 1.8 image")
    card = pick_card(args.build, args.card)
    members = card_package.assemble(
        installer, stock, card,
        card_docs.read_me(hashlib.sha256(installer).hexdigest(),
                          hashlib.sha256(stock).hexdigest()),
        card_docs.read_sd_update(),
        ("E-P5 卡包自检样张（tier3 card-package-deployability）\n"
         "本文件由 tools/verify_card_package.py 生成，只用于证明包结构可部署；\n"
         "它不是交付包，也没有在机身上验证过。\n").encode("utf-8"))
    report = card_package.gate(members)
    out = card_package.write_layout(members, args.out)
    reread = card_package.gate(card_package.read_members(out))
    if reread["checks"] != report["checks"]:
        raise ValueError("written package differs from the in-memory package")
    controls = card_package.negative_control(members)
    summary = dict(ok=True, package=str(out),
                   locale_row8=language,
                   blocks_changed=["MAIN", "LANGUAGE01"], checksum_valid=True,
                   installer_bytes=len(installer),
                   installer_sha256=hashlib.sha256(installer).hexdigest(),
                   recovery_bytes=len(stock), recovery_sha256=hashlib.sha256(stock).hexdigest(),
                   members=len(members), checks=report["checks"],
                   negative_controls=controls,
                   cases=len(report["checks"]) + len(controls) + 1)
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                         encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
