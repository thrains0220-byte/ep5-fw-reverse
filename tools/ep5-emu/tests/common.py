"""Shared helpers for tools/ep5-emu synthetic tests."""

from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PACKAGE_ROOT = HERE.parent
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from ep5emu.loader import (  # noqa: E402
    LoaderProfile,
    build_plan,
    encode_block,
    encode_container,
    parse_container,
)

# --- tiny MN103 assembler snippets (verified against the POC decoder) ---
NOP = b"\xcb"


def mov_imm32_d(dst: int, value: int) -> bytes:
    # mov imm32,Dn: fc cc+reg imm32 (little endian)
    return bytes([0xFC, 0xCC + (dst & 3)]) + (value & 0xFFFFFFFF).to_bytes(4, "little")


def mov_imm32_a(dst: int, value: int) -> bytes:
    # mov imm32,An: fc dc+reg imm32
    return bytes([0xFC, 0xDC + (dst & 3)]) + (value & 0xFFFFFFFF).to_bytes(4, "little")


def mov_imm8_d(dst: int, value: int) -> bytes:
    # mov imm8,Dn: 0x80 | (reg<<2) | reg
    reg = dst & 3
    return bytes([0x80 | (reg << 2) | reg, value & 0xFF])


def mov_st_a_d(areg: int, dreg: int) -> bytes:
    # mov Dsrc,(Adst): 0x60 | (src<<2) | dst
    return bytes([0x60 | ((dreg & 3) << 2) | (areg & 3)])


def mov_ld_a_d(areg: int, dreg: int) -> bytes:
    # mov (Adst),Dsrc: 0x70 | (src<<2) | (areg & 3)
    return bytes([0x70 | ((dreg & 3) << 2) | (areg & 3)])


def jmp_a(areg: int) -> bytes:
    return bytes([0xF0, 0xF4 + (areg & 3)])


def jmp_rel16(disp: int) -> bytes:
    return bytes([0xCC]) + (disp & 0xFFFF).to_bytes(2, "little")


def nop_padded(code: bytes, length: int = 0x40) -> bytes:
    if len(code) > length:
        raise ValueError("code exceeds synthetic payload length")
    return code + b"\x00" * (length - len(code))


def generic_profile(*, image_base: int = 0x7E101020, preloads=(), flash_size: int = 0x1000) -> LoaderProfile:
    return LoaderProfile(
        name="synthetic",
        image_base=image_base,
        flash_size=flash_size,
        preloads=tuple(preloads),
        expected_entry=None,
    )


def synthetic_plan(payload: bytes, *, image_base: int = 0x7E101020, preloads=(), flags: int = 0x0100):
    block = encode_block(payload, load_address=0x402C0000, flags=flags)
    container = parse_container(encode_container([block]))
    profile = generic_profile(image_base=image_base, preloads=preloads)
    return build_plan(container, profile, verify_hashes=False), profile
