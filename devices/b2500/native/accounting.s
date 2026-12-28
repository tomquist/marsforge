/* V232.2 energy accounting only. On entry r0 is the pending state
 * (4 or 3). The caller stores the returned byte back to the same state.
 * Keep that state for a short radio response window. The next pass
 * retries. No loops or interrupt masking. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.thumb_func
retry:
    ldr r1, =0x20007c9c
    ldrb r2, [r1]
    cmp r2, #1
    bne save
    ldrh r1, [r1, #2]
    cbz r1, save
    ldr r2, =0x20007872
    ldrh r2, [r2]
    subs r2, r2, r1
    uxth r2, r2
    movw r3, #399
    subs r2, r2, r3
    cmp r2, #101
    bhi save
    bx lr
save:
    push {r4, lr}
    ldr r3, =0x08025ea9
    blx r3
    movs r0, #0
    pop {r4, pc}
.ltorg
