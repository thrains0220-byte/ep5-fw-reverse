ENTRY(_ep5_core_start)
SECTIONS
{
    /* Ticket 07b fixed CORE hook block: magic, tone/matrix hook pointers,
     * 18-byte consumer matrix cache and published QLUT status fields. */
    .core_hooks 0x7e12a000 : { KEEP(*(.core_hooks)) }
    .text 0x7e12a040 : { KEEP(*(.text.entry)) *(.text .text.*) }
    .rodata : { *(.rodata .rodata.*) }
    _ep5_core_data_load = ALIGN(.,4);
    .data (_ep5_core_data_load+0x40000000) : AT(_ep5_core_data_load) {
        *(.data .data.* .sdata .sdata.*)
    }
    _ep5_core_initialized_end = LOADADDR(.data)+SIZEOF(.data);
    .bss (NOLOAD) : { *(.bss .bss.* .sbss .sbss.* COMMON) }
    _ep5_core_memory_end = ADDR(.bss)-0x40000000+SIZEOF(.bss);
    ASSERT(_ep5_core_memory_end<=0x7e12f000,"SD core exceeds reserved profile slot")
    /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
}
