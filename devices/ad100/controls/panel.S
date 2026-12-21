/* AD100 Pro V1.2, G3. Slot 7 in settings[] is a receive address.
 * Never use that byte for the new item. */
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
.equ cache, 0x20000034
.equ item, 0x2000017b

func render
    ldr r0,=item
    ldrb r0,[r0]
    cmp r0,#7
    beq page
    /* Plain UI can draw before KEY. The optional artwork clears its
       lower frame, so it receives a second title at its own epilogue. */
    ldr r0,cfg_art
    cmp r0,#0
    bne stock
    push {r3-r7,lr}
    bl ttl
    pop {r3-r7}
    pop {r0}
    mov lr,r0
stock:
    movs r0,#2
    movs r3,#2
    bx lr

page:
    movs r4,#2
    movs r5,#10
    adr r6,key_text
    movs r7,#2
    bl draw
    bl ttl
    ldr r0,=cache
    ldrb r0,[r0,#2]
    adr r6,aut_text
    cmp r0,#1
    bne 1f
    adr r6,std_text
1:  movs r4,#4
    movs r5,#74
    movs r7,#1
    bl draw
    ldr r0,=0x2000017a
    ldrb r0,[r0]
    cmp r0,#1
    bne focus_done
    ldr r0,=0x200004cc + 4*128 + 66
    movs r1,#31
    movs r2,#0xff
2:  ldrb r3,[r0,r1]
    eors r3,r2
    strb r3,[r0,r1]
    adds r0,#128
    ldrb r3,[r0,r1]
    eors r3,r2
    strb r3,[r0,r1]
    subs r0,#128
    subs r1,#1
    bpl 2b
focus_done:
    ldr r3,=0x08004319
    bx r3

func finish
    ldr r0,=item
    ldrb r0,[r0]
    cmp r0,#6
    bne 1f
    bl ttl
1:  add sp,#28
    pop {r4-r7,pc}

ttl:
    movs r4,#4
    movs r5,#10
    adr r6,ttl_text
    movs r7,#2
draw:
    push {r4-r7,lr}
    sub sp,#4
    str r7,[sp]
    movs r7,#3
1:  mov r0,r4
    mov r1,r5
    ldrb r2,[r6]
    ldr r3,=0x08004f31
    mov r12,r3
    ldr r3,[sp]
    blx r12
    adds r5,#7
    adds r6,#1
    subs r7,#1
    bne 1b
    add sp,#4
    pop {r4-r7,pc}
.balign 4
key_text: .byte 20,14,34,0
ttl_text: .byte 29,29,21,0
aut_text: .byte 10,30,29,0
std_text: .byte 28,29,13,0
.ltorg
word art

func scrollbar
    ldrb r2,[r2]
    cmp r2,#6
    bls 1f
    movs r2,#6
1:  ldr r4,=0x0800f262
    bx lr
func inc
    ldr r1,=0x20000480
    ldrb r0,[r4,#23]
    cmp r0,#7
    beq toggle
    bx lr
func dec
    ldr r0,=0x20000480
    ldrb r1,[r4,#23]
    cmp r1,#7
    beq toggle
    bx lr
toggle:
    ldr r1,=cache
    ldrb r0,[r1,#2]
    movs r2,#1
    eors r0,r2
    strb r0,[r1,#2]
    bl release
    pop {r4-r6,pc}
func wrap
    movs r1,#7
    strb r1,[r4,#23]
    pop {r4-r6,pc}
.ltorg

func save
    push {r4,lr}
    mov r4,r0
    ldr r3,=0x08004691
    blx r3
    ldr r1,=cache
    ldrb r1,[r1,#2]
    cmp r1,#1
    bne 1f
    ldrb r1,[r4,#1]
    movs r2,#31
    ands r1,r2
    adds r1,#0xa0
    strb r1,[r4,#1]
1:  pop {r4,pc}

func load
    ldr r0,=cache
    movs r1,#0
    str r1,[r0]
    ldr r1,=0x20000434
    ldrb r2,[r1,#1]
    lsrs r2,#5
    cmp r2,#5
    bne 1f
    movs r1,#1
    strb r1,[r0,#2]
1:  ldr r3,=0x0800ce6d
    bx r3

func reset
    strb r3,[r1]
    strb r0,[r1,#1]
    push {r0-r4,lr}
    bl release
    ldr r0,=cache
    movs r1,#0
    str r1,[r0]
    pop {r0-r4,pc}
.ltorg
#include "../../../keypatch/families/studio_receiver.inc"
