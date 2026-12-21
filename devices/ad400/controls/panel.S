/* AD400 / AD600 Pro / AD1200. Relocatable Cortex-M0 C.Fn and RX controls. */
.syntax unified
.cpu cortex-m0
.thumb
.text
.macro func name
.global \name
.thumb_func
\name:
.endm
.macro word name
.balign 4
.global cfg_\name
cfg_\name: .word 0
.endm
.macro half name
.global op_\name
op_\name: .short 0
.endm

/* Slot 13 is the existing directed-reading cache. Its low two bytes
 * belong to the profile, byte two selects STD, three holds the last B9. */
.equ cache, 0x20000034

func render
    push {r0-r7,lr}
    sub sp,#4
    ldr r0,cfg_index
    ldrb r4,[r0]
    ldr r5,cfg_first
    cmp r4,#12
    blo legacy
    cmp r5,#13
    bne room
    movs r6,#6
    cmp r4,r5
    bne title
    adr r7,key_text
    movs r6,#3
    bl label
    movs r6,#6
    b title
room:
    movs r6,#9
title:
    adr r7,ttl_text
    bl label
    cmp r4,r5
    beq selection
legacy:
    add sp,#4
    pop {r0-r7}
    pop {r0}
    mov lr,r0
    ldr r0,cfg_page
    cmp r0,#0
    bne old_page
    ldr r0,cfg_index
    ldrb r7,[r0]
    bx lr
old_page:
    bx r0

selection:
    adr r7,aut_text
    movs r6,#6
    bl option
    adr r7,std_text
    movs r6,#8
    bl option
    ldr r0,=cache
    ldrb r4,[r0,#2]
    lsls r0,r4,#1
    adds r0,#6
    movs r1,#150
    movs r2,#64
    ldr r3,cfg_small
    blx r3
    mov r0,r4
    ldr r3,cfg_box
    blx r3
    add sp,#4
    pop {r0-r7}
    pop {r0}
    mov lr,r0
    ldr r0,cfg_continue
    cmp r0,#0
    bne resume
    /* AD600 Pro original page tail reads the row saved on the stack. */
    movs r3,#45
    ldr r1,[sp,#20]
    bx lr
resume:
    bx r0

label:
    push {r4,r5,r6,lr}
    movs r4,#30
    mov r5,r7
1:  mov r0,r6
    mov r1,r4
    ldrb r2,[r5]
    movs r3,#6
    ldr r7,cfg_large
    blx r7
    adds r5,#1
    adds r4,#12
    cmp r4,#66
    blo 1b
    pop {r4,r5,r6,pc}

option:
    push {r4,r5,r6,lr}
    movs r4,#160
    movs r5,#3
1:  mov r0,r6
    mov r1,r4
    ldrb r2,[r7]
    ldr r3,cfg_small
    blx r3
    adds r7,#1
    adds r4,#11
    subs r5,#1
    bne 1b
    pop {r4,r5,r6,pc}

.balign 4
key_text: .byte 20,14,34,0
ttl_text: .byte 29,29,21,0
aut_text: .byte 10,30,29,0
std_text: .byte 28,29,13,0
.ltorg
word index
word first
word large
word small
word box
word page
word continue

func dec
    ldr r3,cfg_dec
    cmp r3,#0
    bne check
    ldr r0,cfg_settings
    half read_dec
    b check
func inc1200
    ldr r0,cfg_settings
    ldrb r1,[r4,#25]
    movs r3,#0
    b check
func inc
    ldr r3,cfg_inc
    cmp r3,#0
    bne check
    ldr r2,cfg_settings
    half read_inc
check:
    push {r0,r1}
    ldr r0,cfg_item
    ldrb r0,[r0]
    ldr r1,cfg_last
    cmp r0,r1
    pop {r0,r1}
    beq change
    cmp r3,#0
    bne native
    bx lr
native:
    bx r3
change:
    ldr r6,cfg_dec
    subs r6,r3,r6
    ldr r4,=cache
    ldrb r2,[r4,#2]
    movs r1,#1
    eors r2,r1
    strb r2,[r4,#2]
    bl release
    /* Both dial directions have the same saved frame except AD600. */
    ldr r0,cfg_shape
    cmp r0,#0
    beq short_frame
    cmp r0,#1
    beq long_frame
    /* AD600 uses the short frame only for increment. */
    cmp r6,#0
    bne short_frame
long_frame:
    pop {r3-r7,pc}
short_frame:
    pop {r4-r6,pc}

func wrap
    movs r5,#13
    strb r5,[r4,#26]
    pop {r3-r7,pc}
.ltorg
word dec
word inc
word settings
word item
word last
word shape

/* Keep the original low byte. The native loader narrows each 32-bit
 * C.Fn field to eight bits before comparing against the stock limit. */
func save
    push {r0-r3}
    ldr r0,cfg_record
    ldr r1,=cache
    ldrb r1,[r1,#2]
    cmp r1,#1
    bne 1f
    movs r1,#0x59
    strb r1,[r0,#1]
    movs r1,#0xa6
    strb r1,[r0,#2]
    movs r1,#0x83
    strb r1,[r0,#3]
1:  pop {r0-r3}
    ldr r3,cfg_save
    bx r3

func load
    push {r0-r3}
    ldr r0,cfg_record
    ldr r0,[r0]
    lsrs r0,#8
    ldr r1,=0x83a659
    ldr r2,=cache
    movs r3,#0
    str r3,[r2]
    cmp r0,r1
    bne 1f
    movs r3,#1
    strb r3,[r2,#2]
1:  pop {r0-r3}
    ldr r0,cfg_load
    bx r0
func reset
    push {r0-r4,lr}
    bl release
    ldr r1,=cache
    movs r0,#0
    str r0,[r1]
    pop {r0-r4}
    pop {r3}
    mov lr,r3
    ldr r3,cfg_reset
    bx r3
.ltorg
word record
word load
word save
word reset

release:
    ldr r0,=cache
    ldrb r1,[r0]
    cmp r1,#1
    bne 1f
    ldrb r1,[r0,#1]
    ldr r2,cfg_profile
    strb r1,[r2]
    ldrb r1,[r0,#3]
    ldr r2,cfg_energy
    strb r1,[r2]
1:  movs r1,#0
    strh r1,[r0]
    strb r1,[r0,#3]
    ldr r2,cfg_telemetry
    str r1,[r2]
    bx lr

/* Skip the linear extension in STD. Group matching remains in the
 * original receiver. Invalid M codes and OFF never become a dim flash. */
func receive
    mov r3,r1
    subs r3,#0xe0
    cmp r3,#6
    bhi manual
    ldr r3,=cache
    ldrb r3,[r3,#2]
    cmp r3,#1
    bne forward
    bx lr
manual:
    cmp r1,#0xbc
    beq single
    cmp r1,#0xbd
    bne forward
    cmp r2,#130
    bhi off
    ldr r3,cfg_multi
    b bound
single:
    cmp r2,#254
    bne regular
    ldr r3,cfg_od
    cmp r3,#0
    bne forward
    movs r2,#0
    b forward
regular:
    cmp r2,#130
    bhi off
    ldr r3,cfg_limit
bound:
    cmp r2,r3
    bls forward
    mov r2,r3
    b forward
off:
    movs r2,#255
forward:
    ldr r3,cfg_receive
    bx r3

/* This site is reached only for a matched directed value or a stock
 * property. The existing profile handler handles trailing C0 and B9. */
func policy
    cmp r1,#0xe5
    bne 1f
    ldrb r0,[r4]
    cmp r0,#0
    bne 1f
    ldr r0,cfg_energy
    ldrb r0,[r0]
    strb r0,[r4,#3]
1:  ldr r0,cfg_policy
    bx r0
.ltorg
word profile
word energy
word telemetry
word receive
word policy
word od
word limit
word multi
