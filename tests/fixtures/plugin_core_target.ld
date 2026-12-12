ENTRY(_ep5_probe)
_ep5_probe_done = 0x2000fff0;
SECTIONS
{
    .text 0x20000000 : {
        KEEP(*(.text.probe)) *(.text .text.*)
        LONG(0xcbcbcbcb) LONG(0xcbcbcbcb)
    }
    .rodata : { *(.rodata .rodata.*) }
    .data : { *(.data .data.* .sdata .sdata.*) }
    .bss : { *(.bss .bss.* .sbss .sbss.* COMMON) }
    ASSERT(. < 0x2000fff0, "core fixture overlaps stop address")
    ASSERT(SIZEOF(.data)==0 && SIZEOF(.bss)==0, "unexpected core fixture initialization")
    /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
}
