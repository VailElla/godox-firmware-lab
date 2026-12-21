/* Cortex-M0. The builder fills only the named profile words, instructions
 * and row records. Everything else uses PC-relative addressing. */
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
.macro wordslot name
.balign 4
.global cfg_\name
cfg_\name: .word 0
.endm
.macro halfslot name
.global op_\name
op_\name: .short 0
.endm

/* Decode the original two-byte columns as they are drawn. Header high
 * nibble is width. Dictionary escape FF is followed by a literal pair. */
entry render
    push {r4-r7,lr}
    movs r4,#168
    muls r0,r4
    adds r0,r1
    ldr r4,cfg_screen
    adds r4,r0
    movs r0,#168
    adds r5,r4,r0
    ldr r7,cfg_font
    lsls r2,#1
    ldrh r2,[r7,r2]
    lsrs r6,r2,#12
    lsls r2,#20
    lsrs r2,#20
    adds r2,r7
    ldr r7,cfg_dict
    cmp r6,#0
    beq 4f
1:  ldrb r0,[r2]
    adds r2,#1
    cmp r0,#255
    beq 2f
    lsls r0,#1
    adds r0,r7
    b 3f
2:  mov r0,r2
    adds r2,#2
3:  ldrb r1,[r0,#1]
    ldrb r0,[r0]
    lsls r0,#8
    orrs r0,r1
    ldrb r1,[r5]
    orrs r0,r1
    ldrb r1,[r4]
    lsls r1,#8
    orrs r0,r1
    lsls r0,r3
    strb r0,[r5]
    lsrs r0,#8
    strb r0,[r4]
    adds r4,#1
    adds r5,#1
    subs r6,#1
    bne 1b
4:  pop {r4-r7,pc}
wordslot screen
wordslot font
wordslot dict

/* The stock drawing prologue and title have already run. */
entry menu
    ldr r0,cfg_index
    ldrb r1,[r0]
    ldr r2,cfg_first
    cmp r1,r2
    bhs 1f
    movs r4,#97
    bx lr
1:  subs r6,r1,r2
    ldr r5,cfg_count
    cmp r6,r5
    blo 2f
    movs r6,#0
    strb r2,[r0]
2:  adr r4,cfg_rows
    movs r5,#2
    ldr r7,cfg_flags
    ldrb r7,[r7]
    ldr r0,cfg_visible
    ands r7,r0
3:  movs r1,#7
    adds r2,r4,#1
    bl text
    ldrb r1,[r4]
    tst r7,r1
    beq 4f
    adds r2,r4,#7
    adds r2,#5
    b 5f
4:  mov r2,r4
    adds r2,#8
5:  movs r1,#93
    bl text
    adds r4,#16
    adds r5,#2
    ldr r0,cfg_count
    lsls r0,#1
    cmp r5,r0
    bls 3b
    /* Warn about suspended M requests without altering the requested values. */
    ldr r0,cfg_index
    ldrb r0,[r0,#1]
    cmp r0,#3
    bne 9f
    ldr r1,cfg_status_modes
    ldr r2,cfg_status_values
    movs r3,#3
10: cmp r3,#0
    bne 14f
    ldr r0,cfg_slots
    cmp r0,#3
    beq 9f
14: ldrb r0,[r1,r3]
    cmp r0,#1
    bne 11f
    ldrb r0,[r2,r3]
    cmp r0,#0
    beq 12f
    cmp r0,#80
    bls 11f
    lsls r0,r7,#29
    bpl 13f
    b 11f
12: ldr r0,cfg_out
    ldrb r0,[r0]
    cmp r0,#1
    bne 11f
    lsls r0,r7,#28
    bpl 13f
11: subs r3,#1
    bpl 10b
    b 9f
13: movs r5,#10
    movs r1,#7
    adr r2,paused
    bl text
9:  /* Invert focus on the row or its current value, matching edit mode. */
    lsls r6,#1
    adds r6,#2
    movs r0,#168
    muls r6,r0
    ldr r0,cfg_fb
    adds r6,r0
    adds r6,#2
    ldr r0,cfg_edit
    ldrb r0,[r0]
    cmp r0,#0
    beq 6f
    adds r6,#84
6:  movs r4,#2
7:  movs r1,#77
8:  ldrb r2,[r6,r1]
    mvns r2,r2
    strb r2,[r6,r1]
    subs r1,#1
    bpl 8b
    adds r6,#168
    subs r4,#1
    bne 7b
    add sp,#44
    pop {r4-r7,pc}

text:
    push {r4-r7,lr}
    mov r6,r1
    mov r4,r2
    ldr r7,cfg_draw
1:  ldrb r2,[r4]
    cmp r2,#255
    beq 2f
    cmp r2,#254
    beq 3f
    mov r0,r5
    mov r1,r6
    movs r3,#1
    blx r7
3:  adds r4,#1
    adds r6,#8
    cmp r6,#125
    bne 1b
2:  pop {r4-r7,pc}

entry inc
    push {r0-r3,lr}
    bl toggle
    pop {r0-r3}
    halfslot inc_idx
    ldr r5,cfg_maxima
    pop {pc}
entry dec
    push {r0-r3,lr}
    bl toggle
    pop {r0-r3}
    halfslot dec_idx
    halfslot dec_value
    pop {pc}

/* Called after native menu, edit, role and busy checks. A new item never
 * reaches the original array lookup. Original items take the same path. */
toggle:
    ldr r0,cfg_index
    ldrb r1,[r0]
    ldr r2,cfg_first
    cmp r1,r2
    blo 1f
    subs r1,r2
    ldr r2,cfg_count
    cmp r1,r2
    bhs 2f
    adr r0,cfg_rows
    lsls r1,#4
    ldrb r1,[r0,r1]
    ldr r0,cfg_flags
    ldrb r2,[r0]
    eors r2,r1
    strb r2,[r0]
    cmp r1,#2
    blo 2f
    beq 3f
    ldr r0,cfg_cache
    ldr r1,cfg_slots
    movs r2,#253
4:  subs r1,#1
    strb r2,[r0,r1]
    bne 4b
    b 2f
3:
    /* No stale conversion in either direction after a receiver change. */
    ldr r0,cfg_telemetry
    movs r1,#0
    strh r1,[r0]
    strh r1,[r0,#4]
2:  add sp,#20
    pop {r3-r7,pc}
1:  bx lr
wordslot visible
wordslot status_modes
wordslot status_values
wordslot cache
wordslot slots
wordslot out
.balign 4
paused: .byte 17,24,21,13,255
wordslot fb
wordslot draw
wordslot index
wordslot edit
wordslot maxima
wordslot first
wordslot count
wordslot flags
wordslot telemetry
.global cfg_rows
cfg_rows: .space 64

/* The native copy loop leaves the settings pointer in r2 and record+60
 * in r4. Keep every unextended record byte-for-byte, including C's A4/A5.
 * Tagged values: [odd parity | OD LOW RX TX | C shoot | tag | NO-OPT]. */
entry save
    ldr r5,cfg_delta
    subs r4,r5
    ldrb r0,[r4]
    movs r3,#1
    ands r0,r3
    ldrb r1,[r2,#15]
    lsls r1,#28
    lsrs r1,#25
    cmp r1,#0
    beq old
    orrs r0,r1
    adds r0,#2
    cmp r5,#1
    bne 1f
    ldrb r1,[r2,#14]
    cmp r1,#1
    bne 1f
    adds r0,#4
1:  mov r7,lr
    bl parity
    mov lr,r7
    bne write
    adds r0,#128
    b write
old:
    cmp r5,#1
    bne write
    ldrb r1,[r2,#14]
    cmp r1,#1
    bne write
    adds r0,#0xa4
write:
    /* Reserve A7: changing one bit of legacy A5 must not opt into LOW. */
    cmp r0,#0xa7
    bne 1f
    movs r0,#0x86
1:  strb r0,[r4]
    bx lr

entry load
    ldr r5,cfg_delta
    subs r4,r5
    ldrb r0,[r4]
    movs r1,#0
    strb r1,[r2,#15]
    cmp r5,#1
    bne 1f
    strb r1,[r2,#14]
1:  cmp r0,#0xa7
    beq bad
    cmp r0,#0x86
    bne 3f
    movs r0,#0xa7
3:  movs r3,#2
    tst r0,r3
    beq legacy
    mov r7,lr
    bl parity
    mov lr,r7
    beq bad
    lsls r1,r0,#25
    lsrs r1,#28
    beq bad
    strb r1,[r2,#15]
    b unpack
legacy:
    cmp r0,#1
    bls unpack
    cmp r5,#1
    bne bad
    mov r1,r0
    subs r1,#0xa4
    cmp r1,#1
    bls unpack
bad:
    movs r0,#0
unpack:
    movs r1,#14
    subs r1,r5
    movs r3,#1
    ands r3,r0
    strb r3,[r2,r1]
    cmp r5,#1
    bne 2f
    lsls r0,#29
    lsrs r0,#31
    strb r0,[r2,#14]
2:  bx lr
parity:
    lsrs r1,r0,#4
    eors r1,r0
    lsrs r3,r1,#2
    eors r1,r3
    lsrs r3,r1,#1
    eors r1,r3
    lsls r1,#31
    bx lr
wordslot delta

/* The original group filter and local metering corrections are shared. */
entry receive
    mov r3,r1
    subs r3,#0xe0
    cmp r3,#6
    bhi 1f
    ldr r3,cfg_live
    ldrb r3,[r3]
    lsls r3,#30
    bpl forward
    movs r3,#1
    bx lr
1:  cmp r1,#0xbc
    bne forward
    cmp r2,#100
    bls forward
    cmp r2,#130
    bhi 5f
    movs r2,#100
    b forward
5:  cmp r2,#254
    bne invalid
    ldr r3,cfg_features
    lsls r3,#28
    bmi forward
    movs r2,#0
    b forward
invalid:
    movs r2,#255
forward:
    ldr r3,cfg_rx
    bx r3

entry send
    ldr r3,cfg_live
    ldrb r4,[r3]
    ldr r3,cfg_features
    ands r4,r3
    mov r3,r1
    subs r3,#0xe0
    cmp r3,#6
    bhi 1f
    lsls r3,r4,#31
    bmi submit
    pop {r4,pc}
1:  cmp r1,#0xbc
    beq 2f
    cmp r1,#0xbd
    bne submit
    b range
2:  cmp r2,#0
    bne range
    ldr r3,cfg_latch
    ldrb r3,[r3]
    cmp r3,#1
    bne submit
    lsls r3,r4,#28
    bpl pause
    movs r2,#254
    b submit
range:
    cmp r2,#80
    bls submit
    cmp r2,#100
    bhi pause
    lsls r3,r4,#29
    bmi submit
pause:
    movs r2,#255
submit:
    movs r4,#0xa9
    ldr r3,cfg_fifo
    bx lr
wordslot live
wordslot fifo
wordslot rx
wordslot latch
wordslot features

/* Native single-row and ALL stepping still own local and RX controls. */
entry step
    ldr r3,cfg_role
    ldrb r3,[r3]
    cmp r3,#3
    bne plain
    ldr r3,cfg_user
    ldrb r3,[r3]
    cmp r0,#0
    bne low
    cmp r1,#0
    bne plain
    lsls r3,#28
    bpl frozen
plain:
    ldr r3,cfg_adjust
    bx r3
low:
    lsls r3,#29
    bmi plain
    cmp r1,#80
    blo clamp
frozen:
    mov r0,r1
    bx lr
clamp:
    push {r4,lr}
    ldr r3,cfg_adjust
    blx r3
    cmp r0,#80
    bls 1f
    movs r0,#80
1:  pop {r4,pc}

entry together
    push {r0-r7,lr}
    ldr r3,cfg_role
    ldrb r3,[r3]
    cmp r3,#3
    bne 6f
    ldr r3,cfg_user
    ldrb r3,[r3]
    movs r4,#3
    ldr r5,cfg_modes
    ldr r6,cfg_values
1:  ldrb r7,[r5,r4]
    cmp r7,#1
    bne 4f
    ldrb r7,[r6,r4]
    cmp r0,#0
    bne 3f
    cmp r7,#0
    bne 4f
    lsls r2,r3,#28
    bpl 5f
    b 4f
3:  lsls r2,r3,#29
    bmi 6f
    adds r7,r1
    cmp r7,#80
    bhi 5f
4:  subs r4,#1
    bpl 1b
    b 6f
5:  pop {r0-r7,pc}
6:  pop {r0-r7}
    pop {r3}
    mov lr,r3
    ldr r3,cfg_all
    bx r3
wordslot role
wordslot user
wordslot adjust
wordslot modes
wordslot values
wordslot all
