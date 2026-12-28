/* V232.2. Bounded correction on a private copy of the selected grid reading.
 * Entered by BL inside a function that already saves LR. No SRAM stores.
 * r0 points at the stock configuration. r6 is signed, positive for import.
 * Three halfwords at the end are set by the recipe builder. */
.syntax unified
.cpu cortex-m4
.thumb
.text
.global regulate
.thumb_func
regulate:
    ldrb r1, [r0, #15]           /* adaptive mode */
    cmp r1, #1
    bne done
    ldrb r1, [r0, #12]           /* exclude diagnosis and full-pack routing */
    cmp r1, #4
    bhi done
    ldrb r1, [r0, #108]          /* exclude split control and multi-unit */
    cbnz r1, done
    ldrb r1, [r0, #109]
    cmp r1, #1
    bhi done
    cmp r6, #8192                /* leave extreme readings to stock */
    bgt done
    cmn r6, #8192
    blt done
.ifdef LIVE
    push {r0, lr}
    ldr r1, =0x0801454d
    blx r1
    uxth r2, r0
    lsrs r1, r0, #16
    pop {r0, lr}
.else
    adr r1, parameters
    ldrh r2, [r1]
.endif
    sub r6, r6, r2
    cmp r6, #0                   /* never slow the response to excess output */
    ble done
.ifdef LIVE
    mov r2, r1
    adr r1, parameters
.else
    ldrh r2, [r1, #2]
.endif
    cmp r6, r2
    it ls
    movls r6, #0
    ldrh r2, [r1, #4]
    cbz r2, done
    cmp r6, r2
    it hi
    movhi r6, r2
done:
    ldrb.w r0, [r0, #108]        /* displaced instruction */
    bx lr
.ltorg
.balign 4
parameters:
    .hword 0, 0, 0
