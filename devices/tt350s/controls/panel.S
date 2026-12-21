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

/* The first two native status segments are already set. Keep every
 * existing display path and blink the same pair of value digits. */
entry render
    push {r3,lr}
    ldr r3,cfg_segment
    blx r3
    ldr r3,cfg_index
    ldrb r0,[r3]
    halfslot first0
    subs r0,r1
    bhs 1f
    pop {r3,pc}
1:  halfslot count0
    cmp r0,r1
    bhs done
    lsls r0,#3
    adr r4,cfg_rows
    adds r4,r0
    ldr r5,cfg_digit
    ldrb r0,[r4,#1]
    movs r1,#17
    blx r5
    ldrb r0,[r4,#2]
    movs r1,#15
    blx r5
    ldr r0,cfg_index
    subs r0,#1
    ldrb r0,[r0]
    cmp r0,#1
    bne 2f
    ldr r0,cfg_blink
    ldrb r0,[r0,#1]
    cmp r0,#0
    beq done
2:  ldr r0,cfg_policy
    ldrb r1,[r4]
    ldrb r2,[r0,#1]
    tst r2,r1
    beq 3f
    movs r6,#27
    movs r0,#28
    b 5f
3:  ldrb r0,[r0]
    tst r0,r1
    beq 4f
    adds r4,#2
4:  ldrb r0,[r4,#3]
    ldrb r6,[r4,#4]
5:  movs r1,#13
    blx r5
    mov r0,r6
    movs r1,#11
    blx r5
done:
    add sp,#8
    pop {r4-r6,pc}

entry dec
    push {r0-r3,lr}
    bl toggle
    pop {r0-r3}
    halfslot dec1
    halfslot dec2
    pop {pc}
entry inc
    push {r0-r3,lr}
    bl toggle
    pop {r0-r3}
    halfslot inc1
    halfslot inc2
    pop {pc}
toggle:
    ldr r0,cfg_index
    ldrb r0,[r0]
    halfslot first1
    subs r0,r2
    bhs 1f
    bx lr
1:  halfslot count1
    cmp r0,r1
    bhs 2f
    adr r1,cfg_rows
    lsls r0,#3
    ldrb r0,[r1,r0]
    ldr r1,cfg_policy
    ldrb r2,[r1]
    eors r2,r0
    strb r2,[r1]
    ldrb r2,[r1,#1]
    bics r2,r0
    strb r2,[r1,#1]
    cmp r0,#2
    blo 2f
    beq 3f
    /* Invalidate only the three manual A-C sent values. Returning
     * to the same requested value must re-send it after a hold. */
    ldr r3,cfg_buffer
    subs r3,#6
    movs r2,#253
    strb r2,[r3]
    strb r2,[r3,#1]
    strb r2,[r3,#2]
    b 2f
3:  ldr r0,cfg_telemetry
    movs r1,#0
    str r1,[r0]
    strh r1,[r0,#4]
    strb r1,[r0,#6]
2:  add sp,#20
    pop {r3-r7,pc}
wordslot segment
wordslot digit
wordslot index
wordslot blink
wordslot telemetry
.global cfg_rows
cfg_rows: .space 32

/* Bit 0 belongs to St. Keep its old representation unless a preference
 * is enabled. The tag and even parity reject single-bit damage. */
encode:
    ldr r3,cfg_policy
    ldrb r3,[r3]
    lsls r3,#28
    lsrs r3,#27
    beq 1f
    movs r2,#1
    ands r1,r2
    orrs r1,r3
    adds r1,#128
    mov r2,r1
    lsrs r3,r2,#4
    eors r2,r3
    lsrs r3,r2,#2
    eors r2,r3
    lsrs r3,r2,#1
    eors r2,r3
    lsls r2,#31
    beq 1f
    adds r1,#64
1:  bx lr
decode:
    ldr r3,cfg_policy
    movs r1,#0
    strh r1,[r3]
    movs r1,#0xa0
    ands r1,r0
    cmp r1,#128
    bne 1f
    lsrs r1,r0,#4
    eors r1,r0
    lsrs r2,r1,#2
    eors r1,r2
    lsrs r2,r1,#1
    eors r1,r2
    lsls r1,#31
    bne 1f
    lsls r1,r0,#27
    lsrs r1,#28
    strb r1,[r3]
    movs r1,#1
    ands r0,r1
1:  bx lr
entry ee_load
    push {r2,r3,lr}
    halfslot load_index
    bne 1f
    bl decode
1:  pop {r2,r3}
    halfslot load1
    halfslot load2
    pop {pc}
entry ee_store
    ldrb r1,[r6]
    push {r2,r3,lr}
    cmp r4,#19
    bne 1f
    bl encode
1:  cmp r0,r1
    pop {r2,r3,pc}
entry save_p
    push {r0,r4,lr}
    ldr r1,cfg_save
    blx r1
    ldr r4,[sp]
    adds r4,#46
    ldrb r1,[r4]
    bl encode
    strb r1,[r4]
    pop {r0,r4,pc}
entry load_p
    push {r1,r3,lr}
    ldr r2,cfg_settings
    ldrb r0,[r2]
    bl decode
    ldr r2,cfg_settings
    strb r0,[r2]
    movs r0,#0
    pop {r1,r3,pc}
entry reset
    push {r0,r1}
    ldr r0,cfg_policy
    movs r1,#0
    strh r1,[r0]
    pop {r0,r1}
    ldr r3,cfg_reset
    bx r3
wordslot save
wordslot settings
wordslot reset

/* Final A9 buffer. The original converter has already applied the
 * model-specific group index and any per-group OD request. */
entry wire
    push {r0-r4,lr}
    ldr r4,cfg_buffer
    ldrb r1,[r4,#2]
    ldr r0,cfg_policy
    ldrb r3,[r0]
    halfslot available0
    ands r3,r2
    mov r2,r1
    subs r2,#0xe0
    cmp r2,#6
    bhi 1f
    lsls r3,#31
    bmi submit
    pop {r0-r4,pc}
1:  cmp r1,#0xbc
    beq 2f
    cmp r1,#0xbd
    bne submit
2:  ldrb r2,[r4,#3]
    cmp r2,#70
    bls submit
    cmp r2,#255
    beq submit
    cmp r2,#254
    bne 3f
    cmp r1,#0xbc
    bne reject
    lsls r3,#28
    bmi submit
    movs r2,#8
    b held
3:  cmp r2,#100
    bhi reject
    lsls r3,#29
    bmi submit
    movs r2,#4
held:
    ldrb r1,[r0,#1]
    orrs r1,r2
    strb r1,[r0,#1]
reject:
    movs r2,#255
    strb r2,[r4,#3]
submit:
    ldr r0,cfg_radio
    mov r12,r0
    ldr r0,[sp,#20]
    mov lr,r0
    pop {r0-r4}
    add sp,#4
    bx r12

entry receive
    mov r3,r1
    subs r3,#0xe0
    cmp r3,#6
    bhi 1f
    ldr r3,cfg_policy
    ldrb r3,[r3]
    lsls r3,#30
    bpl forward
    pop {r3-r7,pc}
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
    halfslot available1
    lsls r3,#28
    bmi forward
    movs r2,#0
    b forward
invalid:
    movs r2,#255
forward:
    halfslot n
    cmp r3,#0
    bne 2f
    ldr r3,cfg_slave
    cmp r0,#80
    bx lr
2:  mov r3,r0
    ldr r0,cfg_slave
    bx lr

/* Master detents only. The factory local and receiver entries bypass
 * both guards, including the local M row on non-C transmitters. */
entry down
    push {r0,r1,r4-r6,lr}
    ldr r3,cfg_down
    blx r3
    halfslot down_slot
    halfslot down_limit
    b bounds
entry up
    push {r0,r1,r4-r6,lr}
    ldr r3,cfg_up
    blx r3
    halfslot up_slot
    movs r5,#0
bounds:
    halfslot first_group
    cmp r1,r0
    blo finish
    cmp r1,#3
    bhi finish
    ldr r0,cfg_policy
    ldrb r2,[r0]
    halfslot available2
    ands r2,r3
    movs r3,#0
    strb r3,[r0,#1]
    lsls r0,r2,#29
    bmi 1f
    ldr r0,cfg_power
    ldrb r3,[r0,r1]
    cmp r3,#255
    beq finish
    halfslot limit
    cmp r3,r4
    bls 1f
    /* C master goes from its minimum directly to --. Up from --
     * returns to the active minimum. Other variants stop at it. */
    cmp r5,#0
    beq 3f
    strb r5,[r0,r1]
    b 1f
3:  strb r4,[r0,r1]
    halfslot stride
    strb r4,[r0,r1]
1:  lsls r2,#28
    bmi finish
    ldr r0,cfg_od
    halfslot p
    cmp r2,#0
    beq 2f
    movs r2,#0
    strb r2,[r0,r1]
    b finish
2:  movs r2,#1
    lsls r2,r1
    ldrb r3,[r0]
    bics r3,r2
    strb r3,[r0]
finish:
    pop {r0,r1,r4-r6,pc}
wordslot buffer
wordslot radio
wordslot policy
wordslot slave
wordslot down
wordslot up
wordslot power
wordslot od
