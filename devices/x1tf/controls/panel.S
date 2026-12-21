/* X1T-F / X1T-O. Generated profile fields are aligned flash literals.
 * All entry points below run in the application's existing Thumb context. */
.syntax unified
.cpu cortex-m0
.thumb
.text
.balign 4
.macro entry name
.global \name
.thumb_func
\name:
.endm
.macro field name
.balign 4
.global cfg_\name
cfg_\name: .word 0
.endm

/* Native Fn prefix and original page numbers for all existing settings.
 * Use the four remaining digit positions for two-letter names and values. */
entry render
    push {r3,lr}
    ldr r3,cfg_draw
    blx r3
    bl selection
    bhs page
    pop {r3,pc}
page:
    cmp r0,#0
    beq done
    mov r4,r0
    ldrb r0,[r4,#1]
    movs r1,#14
    bl glyph
    ldrb r0,[r4,#2]
    movs r1,#16
    bl glyph
    ldr r0,cfg_index
    subs r0,#1
    ldrb r0,[r0]
    cmp r0,#1
    bne 1f
    ldr r0,cfg_blink
    ldrb r0,[r0]
    cmp r0,#0
    beq done
1:  ldr r0,cfg_state
    ldrb r1,[r4]
    ldrb r2,[r0,#1]
    tst r2,r1
    beq 2f
    movs r0,#0xe6
    movs r5,#0xa1
    b 4f
2:  ldrb r0,[r0]
    tst r0,r1
    beq 3f
    adds r4,#2
3:  ldrb r0,[r4,#3]
    ldrb r5,[r4,#4]
4:  movs r1,#8
    bl glyph
    mov r0,r5
    movs r1,#10
    bl glyph
done:
    add sp,#8
    pop {r3-r7,pc}

/* Same bit order and LCD addresses as the local 7-segment character ROM. */
glyph:
    push {r3-r7,lr}
    mov r4,r0
    mov r5,r1
    adr r6,segments
    ldr r7,cfg_set
1:  lsrs r4,#1
    bcc 2f
    ldrb r0,[r6]
    movs r1,#1
    ands r1,r0
    adds r1,r5
    lsrs r0,#1
    blx r7
2:  adds r6,#1
    cmp r4,#0
    bne 1b
    pop {r3-r7,pc}
.balign 4
segments:
    .byte 6,7,3,0,0,4,5,2

/* Return C clear for an existing row, C set for an extension. */
selection:
    ldr r0,cfg_index
    ldrb r0,[r0]
    ldr r1,cfg_first
    subs r0,r1
    bhs 1f
    bx lr
1:  ldr r1,cfg_count
    cmp r0,r1
    blo 2f
    movs r0,#0
    bx lr
2:  adr r1,cfg_rows
    lsls r0,#3
    adds r0,r1
    cmp r0,#0
    bx lr

entry dec
    push {r0-r3,lr}
    bl toggle
    pop {r0-r3}
    ldrb r3,[r5,#22]
    ldrb r4,[r0,r3]
    pop {pc}
entry inc
    push {r0-r3,lr}
    bl toggle
    pop {r0-r3}
    ldrb r4,[r1,r3]
    adds r7,#94
    pop {pc}
toggle:
    push {r3,lr}
    bl selection
    bhs 1f
    ldr r0,cfg_index
    ldrb r0,[r0]
    cmp r0,#5
    bne 3f
    bl invalidate
3:  pop {r3,pc}
1:  cmp r0,#0
    beq 2f
    ldrb r0,[r0]
    ldr r1,cfg_state
    ldrb r2,[r1]
    eors r2,r0
    strb r2,[r1]
    ldrb r2,[r1,#1]
    bics r2,r0
    strb r2,[r1,#1]
    cmp r0,#1
    beq 2f
    bl invalidate
2:  add sp,#28
    pop {r3-r7,pc}
/* The change-only sender keeps five external group bytes immediately
 * below its radio buffer. Invalidate only these entries. */
invalidate:
    ldr r0,cfg_buffer
    subs r0,#5
    movs r1,#253
    strb r1,[r0]
    strb r1,[r0,#1]
    strb r1,[r0,#2]
    strb r1,[r0,#3]
    strb r1,[r0,#4]
    bx lr
field draw
field set
field index
field blink
field first
field count
.global cfg_rows
cfg_rows: .space 24

/* Only the high bits in the on-disk copy of C.Fn-01 carry settings.
 * The live single-contact byte is still exactly 0/1. */
entry save
    ldrb r1,[r5,r4]
    cmp r4,#1
    bne 2f
    push {r2,r3}
    ldr r3,cfg_state
    ldrb r3,[r3]
    cmp r3,#0
    beq 1f
    lsls r3,#1
    orrs r1,r3
    adds r1,#128
    lsrs r2,r1,#4
    eors r2,r1
    lsrs r3,r2,#2
    eors r2,r3
    lsrs r3,r2,#1
    eors r2,r3
    lsls r2,#31
    beq 1f
    adds r1,#64
1:  pop {r2,r3}
2:  cmp r0,r1
    bx lr

entry load
    push {r1-r4,lr}
    cmp r3,#1
    bne 1f
    ldr r2,cfg_state
    movs r1,#0
    strh r1,[r2]
    movs r1,#0xb0
    ands r1,r0
    cmp r1,#128
    bne 1f
    lsrs r1,r0,#4
    eors r1,r0
    lsrs r3,r1,#2
    eors r1,r3
    lsrs r3,r1,#1
    eors r1,r3
    lsls r1,#31
    bne 1f
    lsls r1,r0,#28
    lsrs r1,#29
    strb r1,[r2]
    movs r1,#1
    ands r0,r1
    strb r0,[r6,#1]
1:  pop {r1-r3}
    ldr r4,cfg_max
    blx r4
    pop {r4,pc}
entry reset
    push {r0,r1}
    ldr r0,cfg_state
    movs r1,#0
    strh r1,[r0]
    pop {r0,r1}
    ldr r3,cfg_reset
    bx r3
field max
field reset

/* Query the live settings again for each operation. r3 = UI limit
 * (six ticks per stop), r4 = enabled features after build masking. */
limits:
    ldr r4,cfg_state
    ldrb r4,[r4]
    ldr r3,cfg_features
    ands r4,r3
    lsls r3,r4,#30
    bmi 2f
    ldr r3,cfg_settings
    ldrb r3,[r3,#5]
    cmp r3,#1
    beq 1f
    movs r3,#42
    bx lr
1:  movs r3,#48
    bx lr
2:  movs r3,#60
    bx lr

/* R0 = request, R1 = direction, R2 = Multi mode. Preserve normal 1/1. */
entry step
    push {r3-r5,lr}
    /* An explicit edit dismisses the hold message. A later out-of-range
     * group will set it again on transmission. */
    ldr r3,cfg_state
    movs r4,#0
    strb r4,[r3,#1]
    bl limits
    cmp r0,#254
    beq 3f
    cmp r0,#60
    bhi invalid
    cmp r0,r3
    bhi clamp
    bne 1f
    cmp r1,#0
    beq clamp
1:  cmp r0,#0
    bne delegated
    cmp r1,#0
    beq delegated
    lsls r4,#29
    bmi delegated
    b full
3:  lsls r4,#29
    bmi delegated
full:
    movs r0,#0
    b same
invalid:
    movs r0,#255
    b same
clamp:
    mov r0,r3
same:
    mov r1,r0
    pop {r3-r5,pc}
delegated:
    ldr r3,cfg_step
    blx r3
    pop {r3-r5,pc}

/* Retain native ALL preflight. An edge on any enabled manual group
 * stops the edit before the first group is written. */
entry all_down
    push {r3,r4,lr}
    ldrb r2,[r2,r1]
    bl limits
    cmp r2,r3
    blo 1f
    cmp r2,#254
    beq 1f
    cmp r2,r2
    pop {r3,r4,pc}
1:  cmp r2,#255
    pop {r3,r4,pc}
entry all_limit
    push {r3,r4,lr}
    bl limits
    mov r1,r3
    pop {r3,r4,pc}
entry all_up_first
    push {r2-r4,lr}
    ldrb r1,[r1,r0]
    mov r2,r1
    b ceiling
entry all_up_other
    push {r2-r4,lr}
    ldrb r2,[r3,r0]
    str r2,[sp]
ceiling:
    bl limits
    cmp r2,#254
    beq 1f
    lsls r4,#29
    bmi 1f
    cmp r2,#0
1:  pop {r2-r4,pc}

/* A9 group translation has already run. B9 remains the fallback.
 * In single-contact mode never reuse an earlier digital measurement. */
entry wire
    push {r0-r5,lr}
    bl limits
    ldr r5,cfg_buffer
    ldrb r1,[r5,#2]
    ldrb r2,[r5,#3]
    cmp r1,#0xbc
    beq manual
    cmp r1,#0xbd
    beq manual
    ldr r0,cfg_settings
    ldrb r0,[r0,#1]
    cmp r1,#0xb9
    bne 1f
    cmp r0,#1
    beq off
    b emit
1:  subs r1,#0xe0
    cmp r1,#6
    bhi emit
    cmp r0,#1
    beq skip
    lsls r4,#31
    bmi emit
skip:
    pop {r0-r5,pc}
manual:
    cmp r2,#255
    beq emit
    cmp r2,#254
    bne 1f
    cmp r1,#0xbc
    bne off
    lsls r4,#29
    bmi emit
    movs r2,#4
    b hold
1:  cmp r2,#100
    bhi off
    /* UI limits are whole stops. Compare in tenths of a stop. */
    cmp r2,#70
    bls emit
    cmp r3,#60
    beq emit
    cmp r3,#42
    beq 2f
    cmp r2,#80
    bls emit
2:  movs r2,#2
hold:
    ldr r0,cfg_state
    ldrb r1,[r0,#1]
    orrs r1,r2
    strb r1,[r0,#1]
off:
    movs r2,#255
    strb r2,[r5,#3]
emit:
    ldr r0,cfg_radio
    mov r12,r0
    ldr r0,[sp,#24]
    mov lr,r0
    pop {r0-r5}
    add sp,#4
    bx r12
field state
field features
field settings
field step
field buffer
field radio
