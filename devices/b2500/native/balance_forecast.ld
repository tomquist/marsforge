 .balance_forecast 0x0802ec00 : {
    *(.balance_forecast.entry)
    *(.balance_forecast.data)
    . = 510;
    SHORT(0xffff)
 }
