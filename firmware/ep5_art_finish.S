/* SPDX-License-Identifier: GPL-3.0-or-later
 * Neutral RAW-to-YC terminal callback for the original ART worker.
 * Native callback ABI: record body in A0, status in D0, calls/retf.
 * Registration is guarded separately by ep5_art_register_finish.
 */
    .text
    .global _ep5_art_neutral_finish
_ep5_art_neutral_finish:
    mov (12,a0),d0
    cmp 0xffff,d0
    bne .Lwaiting
    mov (16,a0),d0
    cmp 0,d0
    bne .Lfailed
    mov (8,a0),a1
    cmp 0x605f4510,a1
    bne .Lfailed
    mov (36,a0),d0
    cmp 0,d0
    beq .Lfailed
    mov (76,a1),d1
    cmp d1,d0
    bne .Lfailed
    mov 2,d0
    retf [],0
.Lwaiting:
    mov 1,d0
    retf [],0
.Lfailed:
    mov 0xfffe,d0
    retf [],0
