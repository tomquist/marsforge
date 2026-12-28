ENTRY(task)
mqtt_task = 0x0801aa59;
format = 0x08026761;
length = 0x08007b35;
send_line = 0x08024861;
runtime = 0x0801b605;
cells = 0x0801ad2d;
electrical = 0x0801b19d;
SECTIONS {
 .render 0x08014624 : { *(.render) *(.render_data) }
 .settings 0x08014790 : { *(.settings) }
 .config 0x0802efd8 : { *(.config) *(.config_extra) }
 .commands 0x0802f47c : { *(.commands) }
#ifdef EXTENDED
 .balance_forecast 0x0802e954 : {
    *(.balance_forecast.entry)
    *(.balance_forecast.data)
    . = 510;
    SHORT(0xffff)
 }
 .telemetry 0x08014470 : { *(.telemetry) }
 .extension 0x0802eb54 : { *(.extension) *(.extra) }
#endif
#ifdef CONTROLS
 /* Move labels out of the 620-byte POST slot along with the table. */
 .table 0x0802fc00 : { *(.table) *(.rodata*) }
#else
 .table 0x0802fe60 : { *(.table) }
#endif
 .task 0x0802f694 : { *(.task) *(.text*) *(.rodata*) }
}
