ENTRY(_ep5_setup_draw)
SECTIONS
{
    . = 0x7e127e74;
    .text : { KEEP(*(.text.ep5_setup_draw)) *(.text .text.*) }
    .rodata : { *(.rodata .rodata.*) }
    . = ALIGN(4);
    ___ep5_setup_page_end = .;
    ASSERT(___ep5_setup_page_end <= 0x7e128000, "Setup page blob exceeds the UI tail")
    /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
}
