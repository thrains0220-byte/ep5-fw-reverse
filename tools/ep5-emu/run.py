#!/usr/bin/env python3
"""CLI for the EP5 1.8 offline emulator POC.

Examples:
  python tools/ep5-emu/run.py --image <OLY_E_108_1800_0000_0000.BIN> --max-steps 2000
  python tools/ep5-emu/run.py --image <BIN> --mmio permissive --max-steps 2000 --json-out /tmp/trace.json
  python tools/ep5-emu/run.py --image <BIN> --profile generic --no-hash-check --loader-only
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from ep5emu.emulator import run_plan  # noqa: E402
from ep5emu.loader import (  # noqa: E402
    E_P5_PROFILE,
    LoaderError,
    LoaderProfile,
    load_image,
    plan_to_dict,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, type=Path, help="official OE container (.BIN)")
    parser.add_argument(
        "--profile",
        choices=("e-p5-1.8", "generic"),
        default="e-p5-1.8",
        help="memory-map and hash-check profile",
    )
    parser.add_argument("--max-steps", type=int, default=2000, help="safe instruction-step limit")
    parser.add_argument(
        "--mmio",
        choices=("strict", "permissive"),
        default="strict",
        help="stop at first unimplemented MMIO (strict) or log/continue with 0 (permissive)",
    )
    parser.add_argument("--no-hash-check", action="store_true", help="allow non-matching image hashes")
    parser.add_argument(
        "--boot-sync-hle",
        action="store_true",
        help="enable explicit single-core stand-in for the missing second CPU boot barrier",
    )
    parser.add_argument("--loader-only", action="store_true", help="parse/validate/map only, do not step CPU")
    parser.add_argument("--json-out", type=Path, help="write full JSON trace to this local path")
    parser.add_argument("--text-out", type=Path, help="write text summary to this local path")
    parser.add_argument("--quiet", action="store_true", help="do not print the text summary to stdout")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    profile: LoaderProfile = E_P5_PROFILE if args.profile == "e-p5-1.8" else LoaderProfile(name="generic")
    try:
        plan = load_image(args.image, profile, verify_hashes=not args.no_hash_check)
    except (LoaderError, OSError) as exc:
        print(f"ep5-emu: loader error: {exc}", file=sys.stderr)
        return 2

    if args.loader_only:
        import json

        print(json.dumps(plan_to_dict(plan), indent=2))
        return 0

    try:
        result = run_plan(
            plan, profile, max_steps=args.max_steps, mmio_mode=args.mmio,
            boot_sync_hle=args.boot_sync_hle,
        )
    except ValueError as exc:
        print(f"ep5-emu: argument error: {exc}", file=sys.stderr)
        return 2
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(result.to_json(), encoding="utf-8")
    text = result.to_text()
    if args.text_out:
        args.text_out.parent.mkdir(parents=True, exist_ok=True)
        args.text_out.write_text(text, encoding="utf-8")
    if not args.quiet:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
