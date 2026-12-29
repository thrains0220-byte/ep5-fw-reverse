ENTRY(_ep5_art_entry)
_ep5_native_codec = 0x7e3f4884;
_ep5_native_continue = 0x7e3ed8d6;
_ep5_native_send = 0x7e3fca97;
_ep5_param_continue = 0x7e3ed83c;
_ep5_native_wait = 0x7e3f7fa7;
_ep5_wait_continue = 0x7e3ed857;
_ep5_native_release = 0x7e3edac1;
_ep5_release_continue = 0x7e3f247b;
_ep5_native_effect_setup = 0x7e40be8c;
_ep5_art_list_continue = 0x7e40b4e6;
_ep5_caller_continue = 0x7e3f2434;
_ep5_caller_error_continue = 0x7e3f246e;
_ep5_native_file_receive = 0x7e28de40;
_ep5_file_loop = 0x7e28dd36;
_ep5_file_continue = 0x7e28dd3c;
/* W13: stock key-dispatch call site and its continuation. The build replaces
 * the five-byte `call 0x7eab7761,[d2,d3,a2,a3],48` at 0x7eab7b61 with a jump to
 * _ep5_key_entry, which replays the call for every event the UI does not own. */
_ep5_native_key_dispatch = 0x7eab7761;
_ep5_key_continue = 0x7eab7b66;
_ep5_native_file_open = 0x7e291515;
_ep5_native_file_read = 0x7e2915ea;
/* W12: the W8-proven SD write veneer (msg 0x10003, channel 0x22, frame 40). */
_ep5_native_file_write = 0x7e29159b;
_ep5_native_file_close = 0x7e291557;
_ep5_native_file_tell = 0x7e291639;
_ep5_native_file_seek = 0x7e29167b;
_ep5_native_pool_alloc = 0x7e40a3fc;
_ep5_native_pool_free = 0x7e40a4f0;
_ep5_native_irq_lock = 0x7e13487f;
_ep5_native_irq_unlock = 0x7e1348a0;
_ep5_native_data_flush = 0x7e14b661;
_ep5_native_cache_maintain = 0x7e14b601;
_ep5_native_queue_route = 0x7e132fde;
_ep5_native_queue_read = 0x7e117c7c;
_ep5_native_queue_read_remote = 0x7e13307e;
_ep5_native_delay = 0x7e3f7f93;
_ep5_native_setup_visible = 0x7e66e7f4;
_ep5_native_setup_factory = 0x7eabe21a;
_ep5_native_setup_destroy = 0x7eac1a6a;
_ep5_native_setup_pop = 0x7eabef79;
_ep5_setup_state = 0x7e127e6c;
_ep5_setup_menu_object = 0x7e127df4;
/* Ticket 07b: stock tone/matrix consumer hook continuations and CORE hook
 * block pointers fixed at the head of the CORE slot. */
_ep5_native_tone_select = 0x7e23267b;
_ep5_qlut_tone_continue = 0x7e2342ec;
_ep5_qlut_matrix_continue = 0x7e23044d;
_ep5_core_qlut_matrix_table = 0x7e12a008;
SECTIONS
{
    .text 0x7e128010 : { KEEP(*(.text.entry)) KEEP(*(.ui_hooks)) *(.text .text.*) }
    .rodata : { *(.rodata .rodata.*) }
    _ep5_stage1_data_load = ALIGN(.,4);
    .data (_ep5_stage1_data_load+0x40000000) : AT(_ep5_stage1_data_load) {
        *(.data .data.* .sdata .sdata.*)
    }
    _ep5_stage1_initialized_end = LOADADDR(.data)+SIZEOF(.data);
    .bss (NOLOAD) : { *(.bss .bss.* .sbss .sbss.* COMMON) }
    _ep5_stage1_memory_end = ADDR(.bss)-0x40000000+SIZEOF(.bss);
    ASSERT(_ep5_stage1_memory_end<=0x7e12a000,"stage1 overlaps card runtime")
    /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
}
