.syntax unified
.cpu cortex-m4
.thumb
.section .gate,"ax"
.thumb_func
clock_ready:
    ldr r2, =0x20007dbc
    ldrh r3, [r2]
    cbnz r3, busy
    ldrh r3, [r2, #10]
    cbnz r3, busy
    b.w timer
busy:
    movs r0, #0
    bx lr
    .ltorg
.section .call,"ax"
    bl clock_ready
