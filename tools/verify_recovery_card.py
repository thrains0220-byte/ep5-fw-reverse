"""Verify an official E-P5 recovery card and its independence from a candidate card."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.stock_identity import recovery_report  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recovery", type=Path, required=True,
                        help="card that holds only the official 1.8 image and DCOLYMP/")
    parser.add_argument("--candidate", type=Path,
                        help="candidate EP5MODS card that must be physically separate; without "
                             "it independence is not verified and the command exits 1")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report = recovery_report(args.recovery, args.candidate)
    report["physical_camera_test"] = False
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if not report["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
