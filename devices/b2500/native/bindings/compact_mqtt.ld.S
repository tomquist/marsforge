ENTRY(task)
mqtt_task = 0x0801aa59;
format = 0x08026761;
length = 0x08007b35;
send_line = 0x08024861;
runtime = 0x0801b605;
cells = 0x0801ad2d;
electrical = 0x0801b19d;
SECTIONS {
 .config 0x0802efd8 : { *(.config) }
 .commands 0x0802f47c : { *(.commands) }
 .task 0x0802f694 : { *(.task) *(.text*) *(.rodata*) }
 .table 0x0802fe60 : { *(.table) }
}
