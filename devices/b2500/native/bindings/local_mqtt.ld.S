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
#ifdef EXTENDED
 .balance_forecast 0x0802ec00 : {
    *(.balance_forecast.entry)
    *(.balance_forecast.data)
    . = 510;
    SHORT(0xffff)
 }
 .telemetry 0x080146bc : { *(.telemetry) }
 .extension 0x0802ee00 : { *(.extension) *(.extra) }
#endif
#ifdef LIVE
 stock_number = 0x08007b8f;
 .policy 0x0801454c : { *(.policy_read) . = 68; *(.policy_code) }
 .policy_ui 0x08014c48 : { *(.policy_ui) *(.policy_data) }
#endif
 .task 0x0802f940 : { *(.task) *(.text*) *(.rodata*) }
 .table (DEFINED(controls_build) ? 0x0802fe30 : 0x0802fe60) : { *(.table) }
}
