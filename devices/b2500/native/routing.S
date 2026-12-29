.syntax unified
.thumb
/* Redirect each driver's prologue. A veto converts an enable to the driver's
 * own disable case, keeping the stock status bits synchronized. */
.macro gate name, bit, saved, resume
.global \name
.thumb_func
\name:
    /* Break before make, even for calls outside the regular dispatch. */
    ldr r12, =0x40010c0c
    ldr r12, [r12]
.if \bit == 4
    tst r12, #0xc000
    it eq
    tsteq r12, #0xc0
.else
    tst r12, #0x3000
.endif
    it ne
    movne r1, #0
    ldr r12, =0x20014000
    ldrb r12, [r12]
    tst r12, #\bit
    it ne
    movne r1, #0
    push {r4,r5,r6,lr}
    mov \saved,r0
    b.w \resume
.endm
gate pv,1,r4,pv_resume
gate output,2,r5,output_resume
gate direct,4,r5,direct_resume
.balign 4
.global defaults
defaults:
.space 8
.global previous_number
.thumb_func
previous_number:
    b.w delegate
