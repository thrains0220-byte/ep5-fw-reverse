/* SPDX-License-Identifier: GPL-3.0-or-later
 * Stage-1 profile veneers. GCC scratch/flushback space precedes every save.
 * The original callee masks and frame sizes are copied from stock callers.
 */
    .section .text.entry,"ax"
    .macro save_all
    add -64,sp
    mov d0,(24,sp)
    mov d1,(28,sp)
    mov a0,(32,sp)
    mov a1,(36,sp)
    mov d2,(40,sp)
    mov d3,(44,sp)
    mov a2,(48,sp)
    mov a3,(52,sp)
    mov mdr,d0
    mov d0,(56,sp)
    .endm
    .macro restore_all
    mov (56,sp),d0
    mov d0,mdr
    mov (24,sp),d0
    mov (28,sp),d1
    mov (32,sp),a0
    mov (36,sp),a1
    mov (40,sp),d2
    mov (44,sp),d3
    mov (48,sp),a2
    mov (52,sp),a3
    add 64,sp
    .endm
    .global _ep5_art_entry
_ep5_art_entry:
    save_all
    mov a1,d0
    mov a0,d1
    call _ep5_core_before_jpeg,[],0
    cmp 0,d0
    bne .Ljpeg_failed
    restore_all
    call _ep5_native_codec,[d2,d3,a2,a3],16
    jmp _ep5_native_continue
.Ljpeg_failed:
    mov d0,(24,sp)
    restore_all
    jmp _ep5_native_continue

    .global _ep5_param_entry
_ep5_param_entry:
    save_all
    mov (32,sp),d0
    mov d0,(12,sp)
    mov sp,a0
    add 64,a0
    mov a0,(16,sp)
    mov a2,d0
    mov a3,d1
    call _ep5_core_before_send,[],0
    restore_all
    .global _ep5_param_call
_ep5_param_call:
    call _ep5_native_send,[d2,a2],20
    save_all
    mov (24,sp),d0
    call _ep5_core_sent,[],0
    mov d0,(24,sp)
    restore_all
    add -4,sp
    mov d0,(0,sp)
    mov 0x7e3ed83c,d0
    mov d0,mdr
    mov (0,sp),d0
    add 4,sp
    jmp _ep5_param_continue

    .global _ep5_wait_entry
_ep5_wait_entry:
    save_all
    mov a3,d0
    mov a0,d1
    call _ep5_core_wait,[],0
    cmp 0x80000000,d0
    beq .Lstock_wait
    mov d0,(40,sp)
    restore_all
    jmp _ep5_wait_continue
.Lstock_wait:
    restore_all
    .global _ep5_wait_call
_ep5_wait_call:
    call _ep5_native_wait,[],20
    jmp _ep5_wait_continue

    .global _ep5_release_entry
_ep5_release_entry:
    save_all
    call _ep5_core_before_release,[],0
    cmp 0,d0
    bne .Lrelease_held
    restore_all
    call _ep5_native_release,[],4
    save_all
    call _ep5_core_released,[],0
    restore_all
    jmp _ep5_release_continue
.Lrelease_held:
    restore_all
    jmp _ep5_release_continue

    .global _ep5_art_list_entry
_ep5_art_list_entry:
    save_all
    mov a0,d0
    call _ep5_core_list,[],0
    restore_all
    call _ep5_native_effect_setup,[d2,a2,a3],16
    jmp _ep5_art_list_continue

    .global _ep5_caller_entry
_ep5_caller_entry:
    save_all
    mov (24,sp),d1
    mov a2,d0
    call _ep5_core_caller_status,[],0
    cmp 0,d0
    bne .Lcaller_failed
    restore_all
    mov d0,d3
    mov d3,d1
    exthu d1
    cmp 0,d1
    jmp _ep5_caller_continue
.Lcaller_failed:
    mov d0,(24,sp)
    restore_all
    mov d0,d3
    jmp _ep5_caller_error_continue

    /* W13 hook1: the GUI message loop's state-machine dispatch.
     *
     * Stock site 0x7eab7b61 is `cd 00 fc f0 30`
     * (`call 0x7eab7761,[d2,d3,a2,a3],48`): five bytes, exactly the width of the
     * profile's jump form, so the build turns the call itself into an entry to
     * this veneer. The stock contract is A0=object, D0=event, D1=param1,
     * A1=param2; the owner decision must not disturb any of them.
     *
     * `_ep5_ui_owner_key` only reads owner state and appends to its queue (no
     * file I/O, no blocking call), so the GUI task cannot deadlock here. A 0
     * answer reproduces the stock call byte for byte from this frame; a 1 means
     * the UI owns the event, so stock never sees it. Both paths resume at
     * `_ep5_key_continue` = 0x7eab7b66, where the loop re-reads the controller
     * state and refreshes exactly as it does after a stock dispatch. */
    .global _ep5_key_entry
_ep5_key_entry:
    /* save_all parks the incoming d0/d1 first, but it ends by moving mdr into
     * d0. Reload the event and parameter from the frame before asking the
     * owner, otherwise the decision would always see a zero event. */
    save_all
    mov (24,sp),d0
    mov (28,sp),d1
    call _ep5_ui_owner_key,[],0
    cmp 0,d0
    bne .Lkey_owned
    restore_all
    call _ep5_native_key_dispatch,[d2,d3,a2,a3],48
    jmp _ep5_key_continue
.Lkey_owned:
    restore_all
    jmp _ep5_key_continue

    /* W13 hook2: Disp_LayerCustom 0x7e34e5ee entry.
     *
     * The stock site starts with three instructions that the five-byte jump
     * overwrites (`43 20` mov a0,(32,sp) ; `80 01` mov 1,d0 ; the first byte of
     * `fc dc ...` mov 0x7e4b6984,a0), so this veneer reproduces all three and
     * resumes at 0x7e34e5f8 with the caller's 80-byte frame untouched.
     * `_ep5_ui_owner_render` draws only when the UI owns the screen and a
     * surface is bound; whatever it answers, the stock body still runs and
     * posts its own layered update, so a refused or failed draw is exactly the
     * stock picture. */
    .global _ep5_render_entry
_ep5_render_entry:
    save_all
    call _ep5_ui_owner_render,[],0
    restore_all
    mov a0,(32,sp)
    mov 1,d0
    mov 0x7e4b6984,a0
    jmp _ep5_render_continue

    .global _ep5_file_entry
_ep5_file_entry:
    /* Production boot notice: the first effective operation of the only hook
     * through which Stage1 can reach the card. It runs before the stock file
     * receive, before any EP5 file operation, patch execution or plug-in load,
     * and it is idempotent.
     *
     * It is wrapped in the same save_all/restore_all pair as every other hook in
     * this file because stock callers may rely on mdr surviving the call: MN103
     * GCC does not preserve mdr around mul/div, so a future addition to the probe
     * chain could otherwise corrupt the stock file path silently. The 64-byte
     * frame is paid on each FILEFGND message; the probe itself returns after two
     * instructions once it has noticed this boot. */
    save_all
    call _ep5_core_boot_probe,[],0
    restore_all
    call _ep5_native_file_receive,[a2],8
    cmp 0,d0
    beq .Lfile_message
    cmp -2,d0
    bne .Lfile_retry
    save_all
    call _ep5_core_file_tick,[],0
    restore_all
.Lfile_retry:
    jmp _ep5_file_loop
.Lfile_message:
    jmp _ep5_file_continue

    .text
    .global _ep5_file_open
_ep5_file_open:
    add -44,sp
    mov d2,(28,sp)
    mov d3,(32,sp)
    mov a2,(36,sp)
    mov a3,(40,sp)
    mov d0,a0
    mov d1,a1
    mov a0,a2
    mov a1,a3
    call _ep5_native_file_open,[a2,a3],28
    mov (28,sp),d2
    mov (32,sp),d3
    mov (36,sp),a2
    mov (40,sp),a3
    add 44,sp
    ret [],0
    .global _ep5_file_read
_ep5_file_read:
    mov (12,sp),a0
    mov (16,sp),a1
    add -60,sp
    mov d2,(40,sp)
    mov d3,(44,sp)
    mov a2,(48,sp)
    mov a3,(52,sp)
    mov d0,(56,sp)
    mov d1,d0
    mov a0,d1
    mov (56,sp),a0
    call _ep5_native_file_read,[d2,d3,a2,a3],40
    mov (40,sp),d2
    mov (44,sp),d3
    mov (48,sp),a2
    mov (52,sp),a3
    add 60,sp
    ret [],0
    /* W12: the write veneer 0x7e29159b takes the same four arguments in the
     * same registers as read (a0=buf, d0=size, d1=count, a1=file), so this
     * wrapper mirrors _ep5_file_read exactly and only the stock target differs.
     * The W8 hook3 proof pinned that contract (ret [d2,d3,a2,a3],40). */
    .global _ep5_file_write
_ep5_file_write:
    mov (12,sp),a0
    mov (16,sp),a1
    add -60,sp
    mov d2,(40,sp)
    mov d3,(44,sp)
    mov a2,(48,sp)
    mov a3,(52,sp)
    mov d0,(56,sp)
    mov d1,d0
    mov a0,d1
    mov (56,sp),a0
    call _ep5_native_file_write,[d2,d3,a2,a3],40
    mov (40,sp),d2
    mov (44,sp),d3
    mov (48,sp),a2
    mov (52,sp),a3
    add 60,sp
    ret [],0
    .global _ep5_file_close
_ep5_file_close:
    add -32,sp
    mov d2,(16,sp)
    mov d3,(20,sp)
    mov a2,(24,sp)
    mov a3,(28,sp)
    mov d0,a0
    mov a0,a2
    call _ep5_native_file_close,[a2],16
    mov (16,sp),d2
    mov (20,sp),d3
    mov (24,sp),a2
    mov (28,sp),a3
    add 32,sp
    ret [],0
    .global _ep5_file_tell
_ep5_file_tell:
    add -32,sp
    mov d2,(16,sp)
    mov d3,(20,sp)
    mov a2,(24,sp)
    mov a3,(28,sp)
    mov d0,a0
    call _ep5_native_file_tell,[a2],16
    mov (16,sp),d2
    mov (20,sp),d3
    mov (24,sp),a2
    mov (28,sp),a3
    add 32,sp
    ret [],0
    .global _ep5_file_seek
_ep5_file_seek:
    mov (12,sp),a0
    add -52,sp
    mov d2,(32,sp)
    mov d3,(36,sp)
    mov a2,(40,sp)
    mov a3,(44,sp)
    mov d0,(48,sp)
    mov d1,d0
    mov a0,d1
    mov (48,sp),a0
    call _ep5_native_file_seek,[d2,d3,a2],32
    mov (32,sp),d2
    mov (36,sp),d3
    mov (40,sp),a2
    mov (44,sp),a3
    add 52,sp
    ret [],0
    .global _ep5_pool_alloc
_ep5_pool_alloc:
    add -52,sp
    mov d2,(36,sp)
    mov d3,(40,sp)
    mov a2,(44,sp)
    mov a3,(48,sp)
    mov d1,a0
    mov _ep5_pool_tag,a1
    mov 3,d1
    mov d1,(4,sp)
    mov 0x4e4,d1
    mov d1,(8,sp)
    mov 0,d1
    call _ep5_native_pool_alloc,[d2,d3,a2,a3],32
    mov (36,sp),d2
    mov (40,sp),d3
    mov (44,sp),a2
    mov (48,sp),a3
    add 52,sp
    ret [],0
    .global _ep5_pool_free
_ep5_pool_free:
    add -28,sp
    mov d0,(4,sp)
    mov d2,(12,sp)
    mov d3,(16,sp)
    mov a2,(20,sp)
    mov a3,(24,sp)
    mov 3,d1
    mov d0,d2
    mov d1,d3
    call _ep5_native_pool_free,[d2,d3],12
    mov (12,sp),d2
    mov (16,sp),d3
    mov (20,sp),a2
    mov (24,sp),a3
    mov (4,sp),d0
    add 28,sp
    ret [],0
    .global _ep5_irq_lock
    .global _ep5_rec_yield
_ep5_rec_yield:
    add -28,sp
    mov d2,(12,sp)
    mov d3,(16,sp)
    mov a2,(20,sp)
    mov a3,(24,sp)
    mov 0,d0
    call _ep5_native_delay,[],4
    mov (12,sp),d2
    mov (16,sp),d3
    mov (20,sp),a2
    mov (24,sp),a3
    add 28,sp
    ret [],0
_ep5_irq_lock:
    add -4,sp
    mov 0,d0
    call _ep5_native_irq_lock,[],0
    add 4,sp
    ret [],0
    .global _ep5_irq_unlock
_ep5_irq_unlock:
    add -4,sp
    call _ep5_native_irq_unlock,[],0
    add 4,sp
    ret [],0
    .global _ep5_data_sync
_ep5_data_sync:
    add -36,sp
    mov d2,(12,sp)
    mov d3,(16,sp)
    mov a2,(20,sp)
    mov a3,(24,sp)
    mov 0,d0
    call _ep5_native_irq_lock,[],0
    mov d0,(28,sp)
    call _ep5_native_data_flush,[d2],8
    mov (28,sp),d0
    call _ep5_native_irq_unlock,[],0
    mov (12,sp),d2
    mov (16,sp),d3
    mov (20,sp),a2
    mov (24,sp),a3
    add 36,sp
    ret [],0
    .global _ep5_instruction_sync
_ep5_instruction_sync:
    add -48,sp
    mov d2,(24,sp)
    mov d3,(28,sp)
    mov a2,(32,sp)
    mov a3,(36,sp)
    mov 0,d0
    call _ep5_native_irq_lock,[],0
    mov d0,(40,sp)
    mov 0,d0
    call _ep5_native_cache_maintain,[d2,d3,a2],16
    mov (40,sp),d0
    call _ep5_native_irq_unlock,[],0
    mov (24,sp),d2
    mov (28,sp),d3
    mov (32,sp),a2
    mov (36,sp),a3
    add 48,sp
    ret [],0
    .section .rodata
_ep5_pool_tag:
    .asciz "EP5CORE"
