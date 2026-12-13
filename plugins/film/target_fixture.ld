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
  ASSERT(. < 0x2000fff0, "film target fixture overlaps stop address")
  /* W12: the model core publishes the camera-UI service (_ui, 28 B .bss);
     nothing else may be initialized in this fixture. */
  ASSERT(SIZEOF(.data)==0 && SIZEOF(.bss)==28, "unexpected film target fixture initialization")
  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
}
