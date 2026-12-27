timer = 0x08024385;
SECTIONS {
 .call 0x08012ae8 : { *(.call) }
 .gate 0x0802f790 : { *(.gate) }
}
