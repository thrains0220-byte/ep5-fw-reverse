/* SPDX-License-Identifier: GPL-3.0-or-later
 * GCC -> original E-P5 raw message-buffer receive. Retain the actual length.
 * Caller storage must be >= the verified B3 maximum of 16 bytes.
 */
    .text
    .global _ep5_rec_receive
_ep5_rec_receive:
    add -56,sp
    mov d2,(36,sp)
    mov d3,(40,sp)
    mov a2,(44,sp)
    mov a3,(48,sp)
    mov d0,(52,sp)
    mov 0xb3,d0
    call _ep5_native_queue_route,[d2,d3],16
    cmp 0,d0
    bne .Lremote
    mov (52,sp),a0
    mov 0xb3,d0
    mov -1,d1
    call _ep5_native_queue_read,[d2,d3,a2,a3],32
    bra .Lreceived
.Lremote:
    mov (52,sp),a0
    mov 0xb3,d0
    mov -1,d1
    call _ep5_native_queue_read_remote,[d2,d3,a2,a3],24
.Lreceived:
    mov (36,sp),d2
    mov (40,sp),d3
    mov (44,sp),a2
    mov (48,sp),a3
    add 56,sp
    ret [],0
