/* V860II-N V2.0 (G3 only). The packer pins every displaced call. */
.syntax unified
.cpu cortex-m0
.thumb
.equ state,    0x200000f0   /* prefs, original slot, saved energy, saved profile */
.equ idx,      0x20000430
.equ record,   0x20000f9c
.equ profile,  0x200004a0
.equ backup,   0x200010bf
.equ energy,   0x20000456
.equ role,     0x20000431
.equ power,    0x2000040d
.equ group,    0x20000434
.equ frame,    0x20000501

.macro func name
.global \name
.thumb_func
\name:
.endm

/* Original pages and focus rectangle draw as usual. Page four has no
 * stock items. Only fill the unused row on page three and the new page. */
func render
    push {r3-r7,lr}
    ldr r0, =idx
    ldrb r0, [r0]
    cmp r0, #8
    blo painted
    ldr r4, =state
    ldrb r4, [r4]
    cmp r0, #12
    bhs receiver
    movs r6, #3
    adr r5, txt_tx
    bl pair
    b painted
receiver:
    movs r6, #9
    adr r5, txt_rx
    lsrs r4, #1
    bl pair
    adr r0, compiled
    ldrb r0, [r0]
    cmp r0, #7
    bne painted
    movs r6, #7
    adr r5, txt_low
    lsrs r4, #1
    bl pair
    /* A saved out-of-range remote M setting remains suspended. */
    lsls r0, r4, #31
    bne painted
    ldr r0, =power
    movs r1, #3
1:  ldrb r2, [r0,r1]
    subs r2, #44
    cmp r2, #16
    bls warn
    subs r1, #1
    bne 1b
    b painted
warn:
    adr r5, txt_hld
    movs r7, #34
    bl word
painted:
    ldr r1, [sp,#24]
    movs r2, #8
    pop {r3-r7,pc}

pair:
    push {r3,lr}
    movs r7, #138
    bl word
    lsls r0, r4, #31
    beq 1f
    adds r5, #3
1:  movs r7, #61
    bl word
    pop {r3,pc}

word:
    push {r4,lr}
    movs r4, #3
1:  ldrb r2, [r5]
    cmp r2, #32
    beq 2f
    cmp r2, #87
    beq custom
    cmp r2, #88
    beq custom
    subs r2, #55
    mov r0, r6
    mov r1, r7
    ldr r3, =0x080064c5
    blx r3
    b 2f
custom:
    /* W carries stray pixels in this ROM. Use two clean glyphs for
       the new labels only, before the native focus inversion. */
    adr r3, glyphs
    cmp r2, #87
    beq 3f
    adds r3, #14
3:  movs r0, #160
    muls r0, r6
    ldr r1, =0x200007e4
    adds r0, r1
    adds r0, r7
    mov r1, r0
    subs r1, #160
    movs r2, #7
    push {r4, r5}
4:  ldrh r4, [r3]
    lsrs r5, r4, #8
    strb r5, [r0]
    strb r4, [r1]
    subs r0, #1
    subs r1, #1
    adds r3, #2
    subs r2, #1
    bne 4b
    pop {r4,r5}
2:  adds r5, #1
    subs r7, #7
    subs r4, #1
    bne 1b
    pop {r4,pc}

.balign 4
glyphs: .hword 0xfc0, 0xf8, 0x30, 0x3e0, 0x30, 0xf8, 0xfc0, 0xc18, 0xe38, 0x3e0, 0x3e0, 0xe38, 0xc18, 0x0
txt_tx: .ascii "TX STDLIN"
.balign 4
txt_rx: .ascii "RX AUTSTD"
.balign 4
txt_low: .ascii "LOWOFFON "
.balign 4
txt_hld: .ascii "HLD"
.balign 4
.ltorg

func dec
    ldrb r1, [r0]
    cmp r1, #11
    bhs toggle
    ldr r3, =0x0800f2c9
    bx r3
func inc
    cmp r1, #11
    bhs toggle
    ldr r3, =0x0800f2d3
    bx r3
toggle:
    subs r1, #11
    movs r3, #1
    lsls r3, r1
    adr r0, compiled
    ldrb r0, [r0]
    tst r3, r0
    beq edited
    ldr r4, =state
    ldrb r2, [r4]
    eors r2, r3
    strb r2, [r4]
    cmp r3, #2
    bne edited
    bl restore
edited:
    pop {r3-r7,pc}

/* The native packer consumes r0 and r1 again after returning. Leave
 * record byte 59 to SHT and byte 55 to the existing KEY menu. */
func save
    push {r4,lr}
    ldr r3, =0x0800f2e9
    blx r3
    movs r2, #0xa7
    strb r2, [r1]
    ldr r3, =state
    ldrb r3, [r3]
    strb r3, [r1,#1]
    mvns r3, r3
    strb r3, [r1,#2]
    pop {r4,pc}

func load
    push {r4,lr}
    ldr r3, =0x0800f2f3
    blx r3
    ldr r4, =state
    movs r2, #0
    str r2, [r4]
    ldr r1, =backup
    strb r2, [r1]
    ldr r1, =record
    ldrb r3, [r1]
    cmp r3, #0xa7
    bne 1f
    ldrb r2, [r1,#1]
    cmp r2, #7
    bhi 1f
    ldrb r3, [r1,#2]
    eors r3, r2
    cmp r3, #255
    bne 1f
    adr r3, compiled
    ldrb r3, [r3]
    ands r2, r3
    strb r2, [r4]
1:  pop {r4,pc}

func reset
    ldr r0, =0x0800f309
    b clear_common
func clear
    ldr r0, =0x0800f317
clear_common:
    push {r0,lr}
    bl restore
    ldr r2, =state
    movs r1, #0
    str r1, [r2]
    pop {r0,r1}
    mov lr, r1
    bx r0
.ltorg

/* Restore a temporary E5 assignment at its original slot, even if the
 * receive address has moved. Profile 1 is a valid saved profile. */
restore:
    ldr r0, =state
    ldrb r1, [r0,#1]
    cmp r1, #1
    blo 1f
    cmp r1, #5
    bhi 1f
    ldr r2, =energy
    ldrb r3, [r0,#2]
    strb r3, [r2,r1]
    ldr r2, =profile
    ldrb r3, [r0,#3]
    strb r3, [r2]
1:  movs r1, #0
    strb r1, [r0,#1]
    ldr r2, =backup
    strb r1, [r2]
    bx lr

func receive
    cmp r1, #0xe5
    beq direct
    cmp r1, #0xb9
    beq ordinary
    cmp r1, #0xc0
    bne check_manual
    /* The S HSS trailer updates the profile, not the just-read E5. */
    ldr r3, =state
    strb r2, [r3,#3]
    b dispatch
check_manual:
    cmp r1, #0xbc
    beq manual
    cmp r1, #0xbd
    bne dispatch
manual:
    /* 101..130 are valid low requests, saturated by the existing
       bounded decoder. BC FE falls back to full without overdrive. */
    cmp r2, #130
    bls dispatch
    cmp r2, #254
    bne invalid
    cmp r1, #0xbc
    bne invalid
    movs r2, #0
    b dispatch
invalid:
    movs r2, #255
    b dispatch
ordinary:
    push {r0-r2,lr}
    bl restore
    pop {r0-r3}
    mov lr, r3
    b dispatch
direct:
    cmp r0, #80
    beq ignore
    ldr r4, =state
    ldrb r3, [r4]
    lsls r3, #30
    bmi ignore
    ldr r5, =group
    ldrb r5, [r5]
    cmp r5, #1
    blo ignore
    cmp r5, #5
    bhi ignore
    ldrb r3, [r4,#1]
    cmp r3, r5
    beq dispatch
    push {r0-r2,lr}
    bl restore
    pop {r0-r3}
    mov lr, r3
    strb r5, [r4,#1]
    ldr r3, =energy
    ldrb r3, [r3,r5]
    strb r3, [r4,#2]
    ldr r3, =profile
    ldrb r3, [r3]
    strb r3, [r4,#3]
dispatch:
    ldr r3, =0x08006921
    bx r3
ignore:
    pop {r3-r7,pc}

func wire
    ldr r3, =state
    ldrb r3, [r3]
    cmp r1, #0xe0
    blo check_m
    cmp r1, #0xe6
    bhi send
    lsls r3, #31
    bne send
    bx lr
check_m:
    cmp r1, #0xbc
    beq single
    cmp r1, #0xbd
    bne send
    cmp r2, #100
    bhi off
    cmp r2, #70
    bls send
    movs r2, #70
    b modify
single:
    cmp r2, #100
    bhi off
    cmp r2, #70
    bls send
    lsls r3, #29
    bmi send
off:
    movs r2, #255
modify:
    ldr r3, =frame
    strb r2, [r3,#3]
send:
    ldr r3, =0x080121a5
    bx r3

func dim
    cmp r3, #3
    bne dim_old
    cmp r4, #0
    beq dim_old
    ldr r0, =state
    ldrb r0, [r0]
    lsls r0, #29
    bmi dim_old
    movs r0, #255
    strb r0, [r5,r4]
    strb r0, [r2,r4]
    bx lr
dim_old:
    ldr r0, =0x0800f227
    bx r0

func bright
    cmp r6, #0
    beq bright_old
    ldr r0, =role
    ldrb r0, [r0]
    cmp r0, #3
    bne bright_old
    ldr r0, =state
    ldrb r0, [r0]
    lsls r0, #29
    bmi bright_old
    cmp r7, #42
    bls bright_old
    movs r0, #42
    strb r0, [r5,r6]
    strb r0, [r2,r6]
    bx lr
bright_old:
    ldr r0, =0x0800f243
    bx r0
.balign 4
.ltorg
.global compiled
compiled: .word 7
