#!/usr/bin/env python3
"""Build the deployable grain-only or future full Film E5P1 variant.

The shared tools/build_plugin.py intentionally preserves every linked function.
Film needs section GC so the frozen 3 KiB .CFG arena does not pay for unused
LUT/spatial code. Packaging and CRC validation remain the frozen E5P1 oracle.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.build_plugin import LINK_SCRIPT, package_elf, tool  # noqa: E402

VARIANTS = {
    "grain": {
        "filename": "FILM_GRAIN.ep5p",
        "sources": [ROOT / "plugins/film/grain_plugin.c", ROOT / "firmware/film.c",
                    ROOT / "firmware/lut.c", ROOT / "firmware/core/runtime.c"],
        "deployable": True,
    },
    "full": {
        "filename": "FILM_FULL_FUTURE.ep5p",
        "sources": [ROOT / "plugins/film/plugin.c", ROOT / "firmware/film_fx.c",
                    ROOT / "firmware/film.c", ROOT / "firmware/lut.c",
                    ROOT / "firmware/core/runtime.c"],
        "deployable": False,
    },
}


def build_variant(variant, out):
    spec = VARIANTS[variant]
    out = Path(out)
    if out.suffix != ".ep5p":
        out = out / spec["filename"]
    if out.exists():
        raise FileExistsError(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        tmp = Path(tmp)
        script, elf, flat = tmp / "film.ld", tmp / "film.elf", tmp / "film.bin"
        script.write_text(LINK_SCRIPT, encoding="ascii")
        tool("gcc", "-std=c99", "-Os", "-mno-am33", "-ffreestanding", "-fno-builtin",
             "-fno-pic", "-fno-common", "-fno-unwind-tables", "-fno-asynchronous-unwind-tables",
             "-fno-tree-loop-distribute-patterns", "-ffunction-sections", "-fdata-sections",
             "-Wall", "-Wextra", "-Werror", "-nostdlib", "-I", ROOT / "firmware",
             "-I", ROOT / "firmware/core", *spec["sources"], "-T", script,
             "-Wl,--gc-sections,--emit-relocs,--no-relax,--no-undefined,--undefined=_ep5_plugin_stop",
             "-lgcc", "-o", elf)
        if tool("objdump", "-d", "-m", "mn10300", elf) != tool("objdump", "-d", "-m", "am33-2", elf):
            raise ValueError("plugin disassembles differently with AM33 enabled")
        package, report = package_elf(elf.read_bytes())
        tool("objcopy", "-O", "binary", elf, flat)
        if flat.read_bytes() != package[64:64 + report["initialized_bytes"]]:
            raise ValueError("objcopy and ELF section layout disagree")
        report.update(variant=variant, deployable=spec["deployable"],
                      arena_limit_bytes=3072, package_bytes=len(package),
                      package=str(out), plain_mn103_instruction_set=True,
                      section_gc=True, physical_camera_test=False)
        if variant == "grain" and len(package) > 3072:
            raise ValueError(f"grain-only package exceeds 3 KiB arena: {len(package)} bytes")
        if variant == "full":
            report["status"] = "non-deployable/future"
        packed = tmp / "complete.ep5p"
        packed.write_bytes(package)
        os.replace(packed, out)
        for source, suffix in ((script, ".ld"), (elf, ".elf"), (flat, ".bin")):
            os.replace(source, out.with_suffix(suffix))
    manifest = out.with_suffix(".json")
    manifest.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    report["manifest"] = str(manifest)
    report["sha256"] = hashlib.sha256(out.read_bytes()).hexdigest()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=tuple(VARIANTS), default="grain")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build_variant(args.variant, args.out), indent=2))


if __name__ == "__main__":
    main()
