"""Minimal MN103 interpreter for the EP5 offline POC.

Provenance and licence boundary
-------------------------------
This Python module is a port/adaptation of the MN103/AM33 decoder structure and
instruction semantics of the MIT-licensed ``flatpanda/om-emu`` project::

    upstream: https://github.com/flatpanda/om-emu
    commit:   4b24000b0a17fde4a810952c3de4fd1ec046a77d
    file:     emu/src/core/cpu.mjs
    copyright (c) 2026 flatpanda; MIT licence (text in ../LICENSE-OM-EMU)

The helper layout (``insn_length``, ``saved_regs``, ``condition``, ``_bit_op``,
the ``step`` decode structure and opcode semantics) closely follows that MIT
source; the Python translation and trace/emulator scaffolding are this project's
work.  No source from GPL-3.0 ``cmdada/em10-fw`` (or any other GPL-3.0 project)
is copied, linked, or executed by this package.

Unsupported/AM33 extension opcodes stop the run with an explicit
``unsupported_instruction`` trace event rather than silently guessing.
"""

from __future__ import annotations

from .memory_bus import BusError, UnimplementedMMIO

# Register indices (mirrors the public MN103 register naming).
D0, D1, D2, D3 = 0, 1, 2, 3
A0, A1, A2, A3 = 4, 5, 6, 7
SP, PC, PSW, MDR, LIR, LAR, FAULT = 8, 9, 10, 11, 12, 13, 14
HI, UC, UD, UV = 18, 19, 20, 21
Z, N, C, V = 1, 2, 4, 8

MASK32 = 0xFFFFFFFF


class CPUFault(Exception):
    def __init__(self, code: int, pc: int):
        super().__init__(f"CPU fault {code} at pc 0x{pc:08x}")
        self.code = code
        self.pc = pc
        self.kind = "cpu_fault"


class UnsupportedInstruction(Exception):
    def __init__(self, pc: int, opcode: int, prefix: int | None, data: bytes):
        self.pc = pc
        self.opcode = opcode
        self.prefix = prefix
        self.data = data
        self.kind = "unsupported_instruction"
        super().__init__(
            f"unsupported MN103 instruction at pc 0x{pc:08x}: bytes={data.hex()}"
        )


def u32(x: int) -> int:
    return x & MASK32


def s32(x: int) -> int:
    x &= MASK32
    return x - 0x100000000 if x & 0x80000000 else x


def s8(x: int) -> int:
    x &= 0xFF
    return x - 0x100 if x & 0x80 else x


def s16(x: int) -> int:
    x &= 0xFFFF
    return x - 0x10000 if x & 0x8000 else x


def insn_length(op: int, p: int) -> int:
    """Instruction length in bytes, matching the MN103/AM33 decoder table."""
    if op <= 0x0F:
        return 3 if (op & 3) else 1
    if op <= 0x1F:
        return 1
    if op <= 0x23 or 0x28 <= op <= 0x2B:
        return 2
    if op <= 0x3B:
        return 3
    if op <= 0x3F:
        return 1
    if op <= 0x4F:
        return 2 if (op & 3) >= 2 else 1
    if op <= 0x57:
        return 1
    if op <= 0x5F:
        return 2
    if op <= 0x7F:
        return 1
    if op <= 0xBF:
        return 2 if ((op >> 2) & 3) == (op & 3) else 1
    if op <= 0xCA:
        return 2
    if op == 0xCB:
        return 1
    if op == 0xCC:
        return 3
    if op == 0xCD:
        return 5
    if op in (0xCE, 0xCF):
        return 2
    if op == 0xDB:
        return 1
    if op == 0xDC:
        return 5
    if op == 0xDD:
        return 7
    if op in (0xDE, 0xDF):
        return 3
    if op == 0xF7:
        return 1
    if op in (0xF8, 0xF9):
        return 3
    if op in (0xFA, 0xFB):
        return 4
    if op in (0xFC, 0xFD):
        return 6
    if op == 0xFE:
        return 5 if (p & 0x80) else 7
    if op == 0xFF:
        return 1
    if op <= 0xEF:
        return 1
    return 2


def saved_regs(mask: int) -> list[int]:
    if mask & 7:
        raise ValueError("invalid movm/register-save mask")
    regs: list[int] = []
    if mask & 0x80:
        regs.append(D2)
    if mask & 0x40:
        regs.append(D3)
    if mask & 0x20:
        regs.append(A2)
    if mask & 0x10:
        regs.append(A3)
    if mask & 0x08:
        regs.extend([D0, D1, A0, A1, MDR, LIR, LAR])
    return regs


class MN103CPU:
    def __init__(self, bus, *, reset_pc: int = 0x50000000, reset_sp: int = 0xA33FF000):
        self.bus = bus
        self.r = [0] * 24
        self.r[PC] = reset_pc & MASK32
        self.r[SP] = reset_sp & MASK32
        self.r[PSW] = 0
        self.insns = 0
        self.last_mnemonic = ""
        self.last_bytes = b""

    # ---- flags --------------------------------------------------------
    @property
    def psw(self) -> int:
        return self.r[PSW] & 0xFFFF

    def _set_psw_flags(self, value: int, mask: int = 0xF) -> None:
        psw = self.r[PSW] & ~mask & 0xFFFF
        self.r[PSW] = (psw | (value & mask)) & 0xFFFF

    def _flags_add(self, left: int, right: int) -> int:
        l = left & MASK32
        r = right & MASK32
        result = (l + r) & MASK32
        carry = 1 if l + r > MASK32 else 0
        overflow = 1 if ((~(l ^ r) & (l ^ result)) & 0x80000000) else 0
        flags = (Z if result == 0 else 0) | (N if result & 0x80000000 else 0) | (C if carry else 0) | (V if overflow else 0)
        self._set_psw_flags(flags)
        return result

    def _flags_sub(self, left: int, right: int) -> int:
        l = left & MASK32
        r = right & MASK32
        result = (l - r) & MASK32
        borrow = 1 if l < r else 0
        overflow = 1 if (((l ^ r) & (l ^ result)) & 0x80000000) else 0
        flags = (Z if result == 0 else 0) | (N if result & 0x80000000 else 0) | (C if borrow else 0) | (V if overflow else 0)
        self._set_psw_flags(flags)
        return result

    def _flags_logic(self, result: int) -> int:
        result &= MASK32
        flags = (Z if result == 0 else 0) | (N if result & 0x80000000 else 0)
        self._set_psw_flags(flags)
        return result

    def condition(self, cc: int) -> bool:
        psw = self.psw
        z = bool(psw & Z)
        c = bool(psw & C)
        n = bool(psw & N)
        v = bool(psw & V)
        lt = n != v
        return {
            0: lt,
            1: (not lt) and (not z),
            2: not lt,
            3: lt or z,
            4: c,
            5: (not c) and (not z),
            6: not c,
            7: c or z,
            8: z,
            9: not z,
            10: not v,
            11: v,
            12: not n,
            13: n,
        }.get(cc & 15, False)

    def _shift(self, value: int, count: int, kind: int) -> int:
        value &= MASK32
        count &= 31
        if count == 0:
            result = value
            carry = 0
        elif kind == 0:  # asl
            raw = value << count
            carry = 1 if (value >> (32 - count)) & 1 else 0
            result = raw & MASK32
        elif kind == 1:  # lsr: C is the original value's bit 0 (MN103/AM33)
            carry = value & 1
            result = value >> count
        else:  # asr: C is the original value's bit 0 (MN103/AM33)
            signed = s32(value)
            carry = value & 1
            result = (signed >> count) & MASK32
        flags = (Z if result == 0 else 0) | (N if result & 0x80000000 else 0) | (C if carry else 0)
        self._set_psw_flags(flags)
        return result

    # ---- memory helpers ----------------------------------------------
    def _ld8(self, address: int) -> int:
        return self.bus.read(u32(address), 1, self.r[PC])

    def _ld16(self, address: int) -> int:
        return self.bus.read(u32(address), 2, self.r[PC])

    def _ld32(self, address: int) -> int:
        return self.bus.read(u32(address), 4, self.r[PC])

    def _st8(self, address: int, value: int) -> None:
        self.bus.write(u32(address), 1, value, self.r[PC])

    def _st16(self, address: int, value: int) -> None:
        self.bus.write(u32(address), 2, value, self.r[PC])

    def _st32(self, address: int, value: int) -> None:
        self.bus.write(u32(address), 4, value, self.r[PC])

    def _save(self, mask: int, top: int) -> None:
        regs = saved_regs(mask)
        for i, reg in enumerate(regs):
            self._st32(u32(top - 4 * (i + 1)), self.r[reg])

    def _restore(self, mask: int, top: int) -> None:
        regs = saved_regs(mask)
        values = [self._ld32(u32(top - 4 * (i + 1))) for i in range(len(regs))]
        for reg, value in zip(regs, values):
            self.r[reg] = value

    def _bit_op(self, address: int, bits: int, kind: int) -> None:
        old = self._ld8(address)
        if kind == 1:
            self._st8(address, old | bits)
        elif kind == 2:
            self._st8(address, old & (~bits & 0xFF))
        self._set_psw_flags(Z if (old & bits & 0xFF) == 0 else 0)

    # ---- decode/execute ----------------------------------------------
    def step(self) -> str:
        pc = self.r[PC] & MASK32
        # Fetch full instruction bytes first (mirrors MN103 code-fetch behavior).
        raw = bytearray()
        op = self.bus.fetch(pc)
        raw.append(op)
        pre = 0xF0 <= op <= 0xFE and op != 0xF7
        p = 0
        if pre:
            p = self.bus.fetch((pc + 1) & MASK32)
            raw.append(p)
        length = insn_length(op, p)
        for i in range(2 if pre else 1, length):
            raw.append(self.bus.fetch((pc + i) & MASK32))
        self.last_bytes = bytes(raw)
        pos = 2 if pre else 1

        def take_u8() -> int:
            nonlocal pos
            value = raw[pos]
            pos += 1
            return value

        def take_u16() -> int:
            nonlocal pos
            value = raw[pos] | (raw[pos + 1] << 8)
            pos += 2
            return value

        def take_u32() -> int:
            nonlocal pos
            value = raw[pos] | (raw[pos + 1] << 8) | (raw[pos + 2] << 16) | (raw[pos + 3] << 24)
            pos += 4
            return value

        r = self.r
        src = (op >> 2) & 3
        dst = op & 3
        jump = False
        target = 0
        next_pc = (pc + length) & MASK32
        mnemonic = "unknown"

        try:
            if op <= 0x0F:
                if (op & 3) == 0:
                    r[D0 + src] = 0
                    self._flags_logic(0)
                    mnemonic = "clr"
                else:
                    mnemonic = "mov_abs"
                    address = take_u16()
                    width = (0, 4, 1, 2)[op & 3]
                    if width == 4:
                        self._st32(address, r[D0 + src])
                    elif width == 1:
                        self._st8(address, r[D0 + src])
                    else:
                        self._st16(address, r[D0 + src])
            elif op <= 0x1F:
                x = r[D0 + dst]
                kind = (op - 0x10) >> 2
                if kind == 0:
                    r[D0 + dst] = u32(s8(x))
                    mnemonic = "extb"
                elif kind == 1:
                    r[D0 + dst] = x & 0xFF
                    mnemonic = "extbu"
                elif kind == 2:
                    r[D0 + dst] = u32(s16(x))
                    mnemonic = "exth"
                else:
                    r[D0 + dst] = x & 0xFFFF
                    mnemonic = "exthu"
            elif op <= 0x23:
                r[A0 + dst] = self._flags_add(r[A0 + dst], s8(take_u8()))
                mnemonic = "add_a_imm"
            elif op <= 0x27:
                r[A0 + dst] = take_u16()
                mnemonic = "mov_a_u16"
            elif op <= 0x2B:
                r[D0 + dst] = self._flags_add(r[D0 + dst], s8(take_u8()))
                mnemonic = "add_d_imm"
            elif op <= 0x2F:
                r[D0 + dst] = u32(s16(take_u16()))
                mnemonic = "mov_d_imm16"
            elif op <= 0x3B:
                mnemonic = "mov_abs32_d" if op < 0x34 else "movbu_abs16_d" if op < 0x38 else "movhu_abs16_d"
                address = take_u16()
                if op < 0x34:
                    r[D0 + dst] = self._ld32(address)
                elif op < 0x38:
                    r[D0 + dst] = self._ld8(address)
                else:
                    r[D0 + dst] = self._ld16(address)
            elif op <= 0x3F:
                r[A0 + dst] = r[SP]
                mnemonic = "mov_sp_a"
            elif op <= 0x4F:
                if dst == 0:
                    r[D0 + src] = self._flags_add(r[D0 + src], 1)
                    mnemonic = "inc"
                elif dst == 1:
                    r[A0 + src] = u32(r[A0 + src] + 1)
                    mnemonic = "inc_a"
                else:
                    mnemonic = "mov_st_sp"
                    address = u32(r[SP] + take_u8())
                    self._st32(address, r[D0 + src] if dst == 2 else r[A0 + src])
            elif op <= 0x53:
                r[A0 + dst] = u32(r[A0 + dst] + 4)
                mnemonic = "inc4"
            elif op <= 0x57:
                r[D0 + dst] = self._shift(r[D0 + dst], 2, 0)
                mnemonic = "asl2"
            elif op <= 0x5F:
                mnemonic = "mov_ld_sp_d" if op < 0x5C else "mov_ld_sp_a"
                value = self._ld32(u32(r[SP] + take_u8()))
                if op < 0x5C:
                    r[D0 + dst] = value
                else:
                    r[A0 + dst] = value
            elif op <= 0x6F:
                mnemonic = "mov_st_a"
                self._st32(r[A0 + dst], r[D0 + src])
            elif op <= 0x7F:
                mnemonic = "mov_ld_a"
                r[D0 + src] = self._ld32(r[A0 + dst])
            elif op <= 0x8F:
                if src == dst:
                    r[D0 + dst] = u32(s8(take_u8()))
                    mnemonic = "mov_d_imm8"
                else:
                    r[D0 + dst] = r[D0 + src]
                    mnemonic = "mov_d_d"
            elif op <= 0x9F:
                if src == dst:
                    r[A0 + dst] = take_u8()
                    mnemonic = "mov_a_imm8"
                else:
                    r[A0 + dst] = r[A0 + src]
                    mnemonic = "mov_a_a"
            elif op <= 0xBF:
                data = op < 0xB0
                value = r[D0 + dst] if data else r[A0 + dst]
                if src == dst:
                    imm = take_u8()
                    if data:
                        imm = s8(imm)
                else:
                    imm = u32(r[D0 + src] if data else r[A0 + src])
                self._flags_sub(value, imm)
                mnemonic = "cmp"
            elif op <= 0xCA:
                disp = s8(take_u8())
                if op == 0xCA or self.condition(op & 15):
                    jump = True
                    target = (pc + disp) & MASK32
                mnemonic = "bra" if op == 0xCA else "bcc"
            elif op == 0xCB:
                mnemonic = "nop"
            elif op == 0xCC:
                imm = s16(take_u16())
                jump = True
                target = (pc + imm) & MASK32
                mnemonic = "jmp"
            elif op in (0xCD, 0xDD):
                mnemonic = "call"
                w = 2 if op == 0xCD else 4
                imm = take_u16() if w == 2 else take_u32()
                if w == 2:
                    imm = s16(imm)
                mask = take_u8()
                value = take_u8()
                try:
                    saved_regs(mask)
                except ValueError:
                    raise CPUFault(4, pc)
                self._st32(r[SP], next_pc)
                self._save(mask, r[SP])
                r[SP] = u32(r[SP] - value)
                r[MDR] = next_pc
                jump = True
                target = (pc + imm) & MASK32
            elif op in (0xCE, 0xCF):
                mask = take_u8()
                try:
                    regs = saved_regs(mask)
                except ValueError:
                    raise CPUFault(4, pc)
                value = 4 * (len(regs) + (1 if mask & 8 else 0))
                if op == 0xCF:
                    self._save(mask, r[SP])
                    r[SP] = u32(r[SP] - value)
                    mnemonic = "movm_save"
                else:
                    self._restore(mask, u32(r[SP] + value))
                    r[SP] = u32(r[SP] + value)
                    mnemonic = "movm_restore"
            elif op <= 0xD9:
                if self.condition(op & 15):
                    jump = True
                    target = u32(r[LAR] - 4)
                mnemonic = "ret_cond"
            elif op == 0xDA:
                jump = True
                target = u32(r[LAR] - 4)
                mnemonic = "jmp_lar"
            elif op == 0xDB:
                # setlb: 1-byte loop marker; LAR = pc + 5, LIR captures the next
                # four bytes (no PC advance).
                lir = 0
                for i in range(4):
                    lir |= self.bus.fetch((pc + 1 + i) & MASK32) << (8 * i)
                r[LIR] = lir
                r[LAR] = (pc + 5) & MASK32
                mnemonic = "setlb"
            elif op == 0xDC:
                imm = take_u32()
                jump = True
                target = (pc + imm) & MASK32
                mnemonic = "jmp_abs"
            elif op in (0xDE, 0xDF):
                mnemonic = "retf" if op == 0xDE else "ret"
                mask = take_u8()
                sp = u32(r[SP] + take_u8())
                if op == 0xDE:
                    target = r[MDR]
                else:
                    target = self._ld32(sp)
                try:
                    self._restore(mask, sp)
                except ValueError:
                    raise CPUFault(4, pc)
                r[SP] = sp
                jump = True
            elif op <= 0xEF:
                r[D0 + dst] = self._flags_add(r[D0 + dst], r[D0 + src])
                mnemonic = "add"
            elif op == 0xF0:
                src = (p >> 2) & 3
                dst = p & 3
                kind = p & 0xF0
                if kind == 0x00:
                    r[A0 + src] = self._ld32(r[A0 + dst])
                    mnemonic = "mov_ld_a_a"
                elif kind == 0x10:
                    self._st32(r[A0 + dst], r[A0 + src])
                    mnemonic = "mov_st_a_a"
                elif kind == 0x40:
                    mnemonic = "movbu_ld_a"
                    r[D0 + src] = self._ld8(r[A0 + dst])
                elif kind == 0x50:
                    mnemonic = "movbu_st_a"
                    self._st8(r[A0 + dst], r[D0 + src])
                elif kind == 0x60:
                    mnemonic = "movhu_ld_a"
                    r[D0 + src] = self._ld16(r[A0 + dst])
                elif kind == 0x70:
                    mnemonic = "movhu_st_a"
                    self._st16(r[A0 + dst], r[D0 + src])
                elif kind in (0x80, 0x90):
                    self._bit_op(r[A0 + dst], r[D0 + src], 1 if kind == 0x80 else 2)
                    mnemonic = "bset" if kind == 0x80 else "bclr"
                elif kind == 0xF0:
                    if p < 0xF4:
                        self._st32(r[SP], next_pc)
                        r[MDR] = next_pc
                        jump = True
                        target = r[A0 + dst]
                        mnemonic = "calls"
                    elif p < 0xF8:
                        jump = True
                        target = r[A0 + dst]
                        mnemonic = "jmp_a"
                    elif p == 0xFC:
                        jump = True
                        target = self._ld32(r[SP])
                        mnemonic = "rets"
                    elif p == 0xFD:
                        value = self._ld16(r[SP])
                        target = self._ld32(u32(r[SP] + 4))
                        r[SP] = u32(r[SP] + 8)
                        r[PSW] = value
                        jump = True
                        mnemonic = "rti"
                    else:
                        raise CPUFault(1, pc)
                else:
                    raise CPUFault(1, pc)
            elif op == 0xF1:
                src = (p >> 2) & 3
                dst = p & 3
                kind = p & 0xF0
                if kind == 0x00:
                    r[D0 + dst] = self._flags_sub(r[D0 + dst], r[D0 + src])
                    mnemonic = "sub"
                elif kind == 0x10:
                    r[D0 + dst] = self._flags_sub(r[D0 + dst], r[A0 + src])
                    mnemonic = "sub_da"
                elif kind == 0x20:
                    r[A0 + dst] = self._flags_sub(r[A0 + dst], r[D0 + src])
                    mnemonic = "sub_ad"
                elif kind == 0x30:
                    r[A0 + dst] = self._flags_sub(r[A0 + dst], r[A0 + src])
                    mnemonic = "sub_aa"
                elif kind in (0x40, 0x80):
                    l = r[D0 + dst]
                    rr = r[D0 + src]
                    carry = 1 if (r[PSW] & C) else 0
                    if kind == 0x40:
                        r[D0 + dst] = self._flags_add(l, rr + carry)
                        mnemonic = "addc"
                    else:
                        r[D0 + dst] = self._flags_sub(l, rr + carry)
                        mnemonic = "subc"
                elif kind == 0x50:
                    r[D0 + dst] = self._flags_add(r[D0 + dst], r[A0 + src])
                    mnemonic = "add_da"
                elif kind == 0x60:
                    r[A0 + dst] = self._flags_add(r[A0 + dst], r[D0 + src])
                    mnemonic = "add_ad"
                elif kind == 0x70:
                    r[A0 + dst] = self._flags_add(r[A0 + dst], r[A0 + src])
                    mnemonic = "add_aa"
                elif kind == 0x90:
                    self._flags_sub(r[D0 + dst], r[A0 + src])
                    mnemonic = "cmp_da"
                elif kind == 0xA0:
                    self._flags_sub(r[A0 + dst], r[D0 + src])
                    mnemonic = "cmp_ad"
                elif kind == 0xD0:
                    r[D0 + dst] = r[A0 + src]
                    mnemonic = "mov_a_d"
                elif kind == 0xE0:
                    r[A0 + dst] = r[D0 + src]
                    mnemonic = "mov_d_a"
                else:
                    raise CPUFault(1, pc)
            elif op == 0xF2:
                src = (p >> 2) & 3
                dst = p & 3
                kind = p >> 4
                if kind == 0:
                    r[D0 + dst] = self._flags_logic(r[D0 + dst] & r[D0 + src])
                    mnemonic = "and"
                elif kind == 1:
                    r[D0 + dst] = self._flags_logic(r[D0 + dst] | r[D0 + src])
                    mnemonic = "or"
                elif kind == 2:
                    r[D0 + dst] = self._flags_logic(r[D0 + dst] ^ r[D0 + src])
                    mnemonic = "xor"
                elif kind == 3:
                    if p > 0x33:
                        raise CPUFault(1, pc)
                    r[D0 + dst] = self._flags_logic(~r[D0 + dst])
                    mnemonic = "not"
                elif kind == 4:
                    a = s32(r[D0 + dst])
                    b = s32(r[D0 + src])
                    product = a * b
                    r[D0 + dst] = u32(product)
                    r[MDR] = u32(product >> 32)
                    lo = r[D0 + dst]
                    self._set_psw_flags((Z if lo == 0 else 0) | (N if lo & 0x80000000 else 0))
                    mnemonic = "mul"
                elif kind == 5:
                    a = r[D0 + dst] & MASK32
                    b = r[D0 + src] & MASK32
                    product = a * b
                    r[D0 + dst] = product & MASK32
                    r[MDR] = (product >> 32) & MASK32
                    lo = r[D0 + dst]
                    self._set_psw_flags((Z if lo == 0 else 0) | (N if lo & 0x80000000 else 0))
                    mnemonic = "mulu"
                elif kind == 6:
                    dividend = s32(r[D0 + dst]) + (s32(r[MDR]) << 32)
                    divisor = s32(r[D0 + src])
                    if divisor == 0:
                        raise CPUFault(6, pc)
                    q = abs(dividend) // abs(divisor)
                    if (dividend < 0) != (divisor < 0):
                        q = -q
                    if q < -(1 << 31) or q > (1 << 31) - 1:
                        raise CPUFault(6, pc)
                    rem = dividend - q * divisor
                    r[D0 + dst] = u32(q)
                    r[MDR] = u32(rem)
                    mnemonic = "div"
                elif kind == 7:
                    dividend = (r[MDR] & MASK32) * (1 << 32) + (r[D0 + dst] & MASK32)
                    divisor = r[D0 + src] & MASK32
                    if divisor == 0:
                        raise CPUFault(6, pc)
                    q = dividend // divisor
                    rem = dividend % divisor
                    if q > MASK32:
                        raise CPUFault(6, pc)
                    r[D0 + dst] = u32(q)
                    r[MDR] = u32(rem)
                    mnemonic = "divu"
                elif kind == 8:
                    if p > 0x87:
                        raise CPUFault(1, pc)
                    carry_in = 1 if (r[PSW] & C) else 0
                    x = r[D0 + dst]
                    if p < 0x84:
                        out = (x >> 31) & 1
                        res = ((x << 1) | carry_in) & MASK32
                    else:
                        out = x & 1
                        res = (x >> 1) | (carry_in << 31)
                    r[D0 + dst] = res
                    self._set_psw_flags((Z if res == 0 else 0) | (N if res & 0x80000000 else 0) | (C if out else 0))
                    mnemonic = "rot"
                elif kind in (9, 10, 11):
                    r[D0 + dst] = self._shift(r[D0 + dst], r[D0 + src], kind - 9)
                    mnemonic = "shift"
                elif kind == 13:
                    if p > 0xD3:
                        raise CPUFault(1, pc)
                    r[MDR] = 0xFFFFFFFF if s32(r[D0 + dst]) < 0 else 0
                    mnemonic = "sign_ext_mdr"
                elif kind == 14:
                    if p < 0xE4:
                        r[D0 + dst] = r[MDR]
                        mnemonic = "mov_mdr_d"
                    elif p < 0xE8:
                        r[D0 + dst] = r[PSW] & 0xFFFF
                        mnemonic = "mov_psw_d"
                    else:
                        raise CPUFault(1, pc)
                elif kind == 15:
                    if (p & 3) == 0:
                        if r[A0 + src] & 3:
                            raise CPUFault(3, r[A0 + src])
                        r[SP] = r[A0 + src]
                        mnemonic = "mov_a_sp"
                    elif (p & 3) == 2:
                        r[MDR] = r[D0 + src]
                        mnemonic = "mov_d_mdr"
                    elif (p & 3) == 3:
                        r[PSW] = r[D0 + src] & 0xFFFF
                        mnemonic = "mov_d_psw"
                    else:
                        raise CPUFault(1, pc)
                else:
                    raise CPUFault(1, pc)
            elif op in (0xF3, 0xF4):
                mnemonic = "indexed32" if op == 0xF3 else "indexed16"
                src = (p >> 4) & 3
                addr = u32(r[A0 + (p & 3)] + r[D0 + ((p >> 2) & 3)])
                if op == 0xF3:
                    if p < 0x40:
                        r[D0 + src] = self._ld32(addr)
                    elif p < 0x80:
                        self._st32(addr, r[D0 + src])
                    elif p < 0xC0:
                        r[A0 + src] = self._ld32(addr)
                    else:
                        self._st32(addr, r[A0 + src])
                else:
                    width = 1 if p < 0x80 else 2
                    if not (p & 0x40):
                        r[D0 + src] = self._ld8(addr) if width == 1 else self._ld16(addr)
                    else:
                        (self._st8 if width == 1 else self._st16)(addr, r[D0 + src])
            elif op == 0xF5:
                nn = p >> 4
                m = (p >> 2) & 3
                n = p & 3
                if nn == 0:
                    if m != n:
                        raise CPUFault(1, pc)
                    r[HI] = r[D0 + n]
                    mnemonic = "mov_d_hi"
                elif nn == 1:
                    r[UC] = r[D0 + m]
                    r[UD] = r[D0 + n]
                    r[UV] = 1 if (r[PSW] & V) else 0
                    mnemonic = "udf_check"
                else:
                    raise CPUFault(1, pc)
            elif op == 0xF6:
                nn = p >> 4
                m = (p >> 2) & 3
                n = p & 3
                if nn == 0:
                    a = s32(r[D0 + n])
                    b = s32(r[D0 + m])
                    product = a * b
                    r[D0 + n] = u32(product)
                    r[HI] = u32(product >> 32)
                    mnemonic = "mul_hi"
                elif nn == 1:
                    r[D0 + n] = u32(r[D0 + n] * r[D0 + m])
                    mnemonic = "mul_hi_lo"
                elif nn == 12 and m == n:
                    r[D0 + n] = r[UC]
                    mnemonic = "mov_uc_d"
                elif nn == 13 and m == n:
                    r[D0 + n] = r[UD]
                    mnemonic = "mov_ud_d"
                elif nn == 15 and m == n:
                    r[D0 + n] = r[HI]
                    mnemonic = "mov_hi_d"
                else:
                    raise UnsupportedInstruction(pc, op, p, self.last_bytes)
            elif op in (0xF9, 0xFB, 0xFD):
                w = 1 if op == 0xF9 else 2 if op == 0xFB else 4
                nn = p >> 4
                tt = (p >> 2) & 3
                n = p & 3
                imm = take_u8() if w == 1 else take_u16() if w == 2 else take_u32()
                if nn == 0 and tt == 0:
                    simm = s8(imm) if w == 1 else s16(imm) if w == 2 else imm
                    r[D0 + n] = u32(r[D0 + n] * simm)
                elif nn == 1 and tt == 1:
                    r[D0 + n] = u32(r[D0 + n] * imm)
                else:
                    raise UnsupportedInstruction(pc, op, p, self.last_bytes)
                mnemonic = "mul_imm"
            elif op in (0xF8, 0xFA, 0xFC):
                w = 1 if op == 0xF8 else 2 if op == 0xFA else 4
                src = (p >> 2) & 3
                dst = p & 3
                if op == 0xFA and 0xF0 <= p <= 0xFB:
                    addr = u32(r[A0 + dst] + s8(take_u8()))
                    imm = take_u8()
                    kind = 1 if p < 0xF4 else 2 if p < 0xF8 else 0
                    self._bit_op(addr, imm, kind)
                    mnemonic = "bit_imm"
                else:
                    imm = take_u8() if w == 1 else take_u16() if w == 2 else take_u32()
                    simm = s8(imm) if w == 1 else s16(imm) if w == 2 else imm
                    if w < 4:
                        imm = imm & (0xFF if w == 1 else 0xFFFF)
                    if p < 0x80:
                        mnemonic = "mov_st_imm_disp" if (p & 0x10) else "mov_ld_imm_disp"
                        addr = u32(r[A0 + dst] + simm)
                        mw = 4 if p < 0x40 else 1 if p < 0x60 else 2
                        if p & 0x10:
                            v = r[A0 + src] if (p & 0xE0) == 0x20 else r[D0 + src]
                            (self._st32 if mw == 4 else self._st8 if mw == 1 else self._st16)(addr, v)
                        else:
                            val = self._ld32(addr) if mw == 4 else self._ld8(addr) if mw == 1 else self._ld16(addr)
                            if (p & 0xE0) == 0x20:
                                r[A0 + src] = val
                            else:
                                r[D0 + src] = val
                    elif p < 0x90:
                        if op == 0xFC:
                            mnemonic = "mov_st_abs"
                            k = p & 3
                            v = r[A0 + src] if k == 0 else r[D0 + src]
                            (self._st32 if k < 2 else self._st8 if k == 2 else self._st16)(imm, v)
                        elif op == 0xFA and (p & 3) == 0:
                            mnemonic = "mov_st_abs"
                            self._st32(imm, r[A0 + src])
                        else:
                            raise CPUFault(1, pc)
                    elif p < 0xA0:
                        mnemonic = "mov_st_sp_imm"
                        k = p & 3
                        if op == 0xF8 and k < 2:
                            raise CPUFault(1, pc)
                        v = r[A0 + src] if k == 0 else r[D0 + src]
                        addr = u32(r[SP] + imm)
                        (self._st32 if k < 2 else self._st8 if k == 2 else self._st16)(addr, v)
                    elif p < 0xB0:
                        if op == 0xFC:
                            mnemonic = "mov_ld_abs"
                            val = self._ld32(imm) if p < 0xA8 else self._ld8(imm) if p < 0xAC else self._ld16(imm)
                            if p < 0xA4:
                                r[A0 + dst] = val
                            else:
                                r[D0 + dst] = val
                        elif op == 0xFA and p <= 0xA3:
                            mnemonic = "mov_ld_abs"
                            r[A0 + dst] = self._ld32(imm)
                        else:
                            raise CPUFault(1, pc)
                    elif p < 0xC0:
                        mnemonic = "mov_ld_sp_imm"
                        if op == 0xF8 and p < 0xB8:
                            raise CPUFault(1, pc)
                        addr = u32(r[SP] + imm)
                        val = self._ld32(addr) if p < 0xB8 else self._ld8(addr) if p < 0xBC else self._ld16(addr)
                        if p < 0xB4:
                            r[A0 + dst] = val
                        else:
                            r[D0 + dst] = val
                    elif op == 0xF8:
                        if p <= 0xCB:
                            r[D0 + dst] = self._shift(r[D0 + dst], imm, (p - 0xC0) >> 2)
                            mnemonic = "shift_imm"
                        elif 0xE0 <= p <= 0xE3:
                            r[D0 + dst] = self._flags_logic(r[D0 + dst] & imm)
                            mnemonic = "and_imm"
                        elif 0xE4 <= p <= 0xE7:
                            r[D0 + dst] = self._flags_logic(r[D0 + dst] | imm)
                            mnemonic = "or_imm"
                        elif 0xE8 <= p <= 0xEB:
                            if self.condition(10 + (p - 0xE8)):
                                jump = True
                                target = (pc + simm) & MASK32
                            mnemonic = "bcc_imm"
                        elif 0xEC <= p <= 0xEF:
                            self._flags_logic(r[D0 + dst] & imm)
                            mnemonic = "btst_imm"
                        elif 0xF0 <= p <= 0xF3:
                            mnemonic = "mov_a_sp_disp"
                            value = self._ld32(u32(r[A0 + dst] + simm))
                            if value & 3:
                                raise CPUFault(3, value)
                            r[SP] = value
                        elif 0xF4 <= p <= 0xF7:
                            mnemonic = "mov_sp_a_disp"
                            self._st32(u32(r[A0 + dst] + simm), r[SP])
                        elif p == 0xFE:
                            r[SP] = u32(r[SP] + simm)
                            mnemonic = "add_sp_imm"
                        else:
                            raise CPUFault(1, pc)
                    else:
                        wide = op == 0xFC
                        kind = p & 0xFC
                        if kind == 0xC0:
                            r[D0 + dst] = self._flags_add(r[D0 + dst], simm)
                            mnemonic = "add_imm"
                        elif kind == 0xC8:
                            # CMP imm,Dn: flags only, destination is not written.
                            self._flags_sub(r[D0 + dst], simm)
                            mnemonic = "cmp_imm"
                        elif kind == 0xD0:
                            r[A0 + dst] = self._flags_add(r[A0 + dst], simm)
                            mnemonic = "add_a_imm"
                        elif kind == 0xD8:
                            # CMP imm,An: flags only, destination is not written.
                            self._flags_sub(r[A0 + dst], imm)
                            mnemonic = "cmp_a_imm"
                        elif kind == 0xE0:
                            r[D0 + dst] = self._flags_logic(r[D0 + dst] & imm)
                            mnemonic = "and_imm"
                        elif kind == 0xE4:
                            r[D0 + dst] = self._flags_logic(r[D0 + dst] | imm)
                            mnemonic = "or_imm"
                        elif kind == 0xE8:
                            r[D0 + dst] = self._flags_logic(r[D0 + dst] ^ imm)
                            mnemonic = "xor_imm"
                        elif kind == 0xEC:
                            self._flags_logic(r[D0 + dst] & imm)
                            mnemonic = "btst_imm"
                        elif kind in (0xC4, 0xCC, 0xD4, 0xDC):
                            if not wide:
                                raise CPUFault(1, pc)
                            if kind == 0xC4:
                                r[D0 + dst] = self._flags_sub(r[D0 + dst], imm)
                                mnemonic = "sub_imm"
                            elif kind == 0xCC:
                                r[D0 + dst] = imm
                                mnemonic = "mov_d_imm32"
                            elif kind == 0xD4:
                                r[A0 + dst] = self._flags_sub(r[A0 + dst], imm)
                                mnemonic = "sub_a_imm"
                            else:
                                r[A0 + dst] = imm
                                mnemonic = "mov_a_imm32"
                        elif kind == 0xFC:
                            if p == 0xFE:
                                r[SP] = u32(r[SP] + simm)
                                mnemonic = "add_sp_imm"
                            elif p == 0xFF:
                                self._st32(r[SP], next_pc)
                                r[MDR] = next_pc
                                jump = True
                                target = (pc + simm) & MASK32
                                mnemonic = "calls"
                            elif not wide:
                                value = (r[PSW] & imm) if p == 0xFC else (r[PSW] | imm)
                                r[PSW] = value & 0xFFFF
                                mnemonic = "psw_imm"
                            else:
                                raise CPUFault(1, pc)
                        else:
                            raise CPUFault(1, pc)
            elif op == 0xFE:
                mnemonic = "bit_abs"
                w = 2 if (p & 0x80) else 4
                if (p & 0x7F) > 2:
                    raise CPUFault(1, pc)
                addr = take_u16() if w == 2 else take_u32()
                if w == 2:
                    addr &= 0xFFFF
                imm = take_u8()
                k = p & 3
                self._bit_op(addr, imm, 0 if k == 2 else 1 if k == 0 else 2)
            else:
                raise UnsupportedInstruction(pc, op, p if pre else None, self.last_bytes)
        except (BusError, CPUFault, UnimplementedMMIO) as exc:
            if isinstance(exc, CPUFault):
                self.r[FAULT] = exc.code
            elif isinstance(exc, BusError):
                self.r[FAULT] = exc.code
            if mnemonic != "unknown":
                self.last_mnemonic = mnemonic
            self.insns += 1
            raise
        except UnsupportedInstruction:
            self.insns += 1
            raise

        if jump:
            r[PC] = target & MASK32
        else:
            r[PC] = next_pc
        self.insns += 1
        self.last_mnemonic = mnemonic
        return mnemonic
