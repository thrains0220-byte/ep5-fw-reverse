/* W13 MN103 binding fixture: fixed emulator model addresses, never proposed
 * E-P5 RAM. `.text.probe` is kept first so the host probe can start at the
 * image base without a symbol lookup; both entries are noreturn. */
ENTRY(_ep5_probe)
SECTIONS
{
    .text 0x28000000 : {
        KEEP(*(.text.probe)) *(.text .text.*)
        LONG(0xcbcbcbcb) LONG(0xcbcbcbcb)
    }
    .rodata : { *(.rodata .rodata.*) }
    .data : { *(.data .data.* .sdata .sdata.*) }
    .bss : { *(.bss .bss.* .sbss .sbss.* COMMON) }
    ASSERT(. < 0x2800fff0, "W13 binding fixture overlaps a sentinel")
    /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
}
