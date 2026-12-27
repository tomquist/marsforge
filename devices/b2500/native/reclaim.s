/* V232.2. Restore the three printable strings in the same RAM slots used
 * by stock. Fixed counts in groups of four characters, no unaligned reads.
 * The caller enters with r0 pointing to the last destination. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.global restore
.thumb_func
restore:
    push {r4-r6, lr}
    ldr r1, =0x0802daf0
    adr r2, alphabet
    sub.w r0, r0, #4096
    movw r3, #406
    bl unpack
    movs r4, #'='
    strb r4, [r0, #-1]
    strb r4, [r0, #-2]
    adds r0, #212
    adds r0, #212
    movw r3, #416
    bl unpack
    add.w r0, r0, #384
    movw r3, #571
    bl unpack
    movs r4, #'='
    strb r4, [r0, #-1]
    pop {r4-r6, pc}

.thumb_func
unpack:
    ldrb r4, [r1]
    ldrb r5, [r1, #1]
    ldrb r6, [r1, #2]
    orr.w r4, r4, r5, lsl #8
    orr.w r4, r4, r6, lsl #16
    adds r1, #3
    movs r6, #4
1:
    and r5, r4, #63
    ldrb r5, [r2, r5]
    strb r5, [r0], #1
    lsrs r4, #6
    subs r6, #1
    bne 1b
    subs r3, #1
    bne unpack
    strb r3, [r0]
    bx lr
.ltorg
alphabet:
    .ascii "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
