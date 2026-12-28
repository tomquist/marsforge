/* Bounded correction on a private copy of the selected grid reading.
 * Both callers already save LR and overwrite r2 after the split-mode load.
 * V230.7 saves r5 in the prologue. A positive signed reading means import.
 * Three halfwords at the end are set by the recipe builder. */
.ifdef COMPACT
config .req r4
watts .req r1
tmp .req r5
.else
config .req r0
watts .req r6
tmp .req r1
.endif
.syntax unified
.cpu cortex-m4
.thumb
.text
.global regulate
.thumb_func
regulate:
    ldrb tmp, [config, #15]           /* adaptive mode */
    cmp tmp, #1
    bne done
    ldrb tmp, [config, #12]           /* exclude diagnosis and full-pack routing */
    cmp tmp, #4
    bhi done
    ldrb tmp, [config, #108]          /* exclude split control and multi-unit */
    cbnz tmp, done
    ldrb tmp, [config, #109]
    cmp tmp, #1
    bhi done
    cmp watts, #8192                /* leave extreme readings to stock */
    bgt done
    cmn watts, #8192
    blt done
.ifdef LIVE
    push {config, lr}
    ldr tmp, =0x0801454d
    blx tmp
    uxth r2, config
    lsrs tmp, config, #16
    pop {config, lr}
.else
    adr tmp, parameters
    ldrh r2, [tmp]
.endif
    sub watts, watts, r2
    cmp watts, #0                   /* never slow the response to excess output */
    ble done
.ifdef LIVE
    mov r2, tmp
    adr tmp, parameters
.else
    ldrh r2, [tmp, #2]
.endif
    cmp watts, r2
    it ls
    movls watts, #0
    ldrh r2, [tmp, #4]
    cbz r2, done
    cmp watts, r2
    it hi
    movhi watts, r2
done:
    ldrb.w config, [config, #108]        /* displaced instruction */
    bx lr
.ltorg
.balign 4
parameters:
    .hword 0, 0, 0
