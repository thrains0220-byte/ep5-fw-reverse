"""Verify an official E-P5 recovery card and its independence from a candidate card."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.stock_identity import StockIdentityError, recovery_card  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recovery", type=Path, required=True,
                        help="card that holds only the official 1.8 image and DCOLYMP/")
    parser.add_argument("--candidate", type=Path,
                        help="candidate EP5MODS card that must be physically separate")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        report = recovery_card(args.recovery, args.candidate)
    except StockIdentityError as error:
        print(json.dumps(dict(ok=False, reason=error.reason, detail=error.detail), indent=2))
        raise SystemExit(1)
    # Same-volume is reported, never assumed: it cannot prove media independence.
    report["ok"] = report["independent_of_candidate"] is not False
    report["physical_camera_test"] = False
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if not report["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
