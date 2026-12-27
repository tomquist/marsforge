ENTRY(task)
mqtt_task = 0x0801aca5;
format = 0x08026b55;
length = 0x08007b35;
send_line = 0x08024c55;
runtime = 0x0801b851;
cells = 0x0801af79;
electrical = 0x0801b3e9;
SECTIONS {
 .render 0x08014870 : { *(.render) *(.render_data) }
 .settings 0x080149dc : { *(.settings) }
 .config 0x0802f284 : { *(.config) *(.config_extra) }
 .commands 0x0802f728 : { *(.commands) }
 .task 0x0802f940 : { *(.task) *(.text*) *(.rodata*) }
 .table (DEFINED(controls_build) ? 0x0802fe30 : 0x0802fe60) : { *(.table) }
}
