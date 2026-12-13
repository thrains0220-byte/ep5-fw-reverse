#!/usr/bin/env python3
"""Disassemble address windows of the pinned E-P5 1.8 MAIN (hash-gated).

Run under WSL so the MN103 objdump is reachable, e.g.:
  wsl.exe -e sh -c 'cd /mnt/c/<repo> && python3 tools/ep5_disasm.py 7eab775c-7eab789f'
Each argument is START-STOP in hex (STOP optional -> START+0x80). The objdump
binary is resolved from $EP5_OBJDUMP, then <repo>/toolchains, then PATH, then the
sibling main checkout. Output is raw objdump text at the true instruction VMA.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMG = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"
BASE = 0x7E101020
STOCK_SHA = "dfe255e4d5a43329712c1fdfd6861ee1f3ef54a268b6096628bf045d8cc590df"


def find_objdump():
    env = os.environ.get("EP5_OBJDUMP")
    candidates = [env] if env else []
    candidates += [
        str(ROOT / "toolchains/mn103/bin/mn10300-elf-objdump"),
        shutil.which("mn10300-elf-objdump"),
        "/mnt/d/0_Project/01Test/ep5-fw-reverse/toolchains/mn103/bin/mn10300-elf-objdump",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    raise SystemExit("mn10300-elf-objdump not found; set EP5_OBJDUMP")


def dis(objdump, data, start, stop):
    with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as fh:
        fh.write(data[start - BASE:stop - BASE])
        chunk = fh.name
    try:
        out = subprocess.run(
            [objdump, "-D", "-b", "binary", "-m", "mn10300", "-z",
             f"--adjust-vma=0x{start:x}", chunk],
            capture_output=True, text=True)
        return "\n".join(out.stdout.splitlines()[7:])
    finally:
        os.unlink(chunk)


def main():
    data = IMG.read_bytes()
    if hashlib.sha256(data).hexdigest() != STOCK_SHA:
        raise SystemExit("MAIN SHA-256 mismatch; refusing to disassemble")
    objdump = find_objdump()
    for arg in sys.argv[1:]:
        a, b = arg.split("-")
        start = int(a, 16)
        stop = int(b, 16) if b else start + 0x80
        print(f"== {start:08x}..{stop:08x} ==")
        print(dis(objdump, data, start, stop))


if __name__ == "__main__":
    main()
