/* V232.2 foreground dispatch. Leave energy accounting, flash and the
 * stock MQTT task untouched. Defer extra publications near a 1 s tick. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
quiet:
    ldr r0, =0x20007bce
    ldrb r1, [r0]
    cmp r1, #4
    beq stock
    ldrb r1, [r0, #10]
    cmp r1, #3
    beq stock
    ldr r2, =0x20007872
    ldrh r2, [r2]
    movw r3, #850
    subs r2, r2, r3
    ldrh r1, [r0, #2]
    cbz r1, second
    subs r1, r2, r1
    uxth r1, r1
    cmp r1, #200
    blo stock
second:
    ldrh r1, [r0, #18]
    cbz r1, normal
    subs r1, r2, r1
    uxth r1, r1
    cmp r1, #200
    blo stock
normal:
    ldr r3, =0x0802f941
    bx r3
stock:
    ldr r3, =0x0801aca5
    bx r3
.ltorg
