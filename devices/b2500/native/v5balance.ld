 .v5balance 0x0802ec00 : {
    *(.v5balance.entry)
    *(.v5balance.data)
    . = 510;
    SHORT(0xffff)
 }
