/* AD200 family and AD300. Only the new Fn page uses this renderer. */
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

/* At the second title digit the stock C.Fn prefix is already present.
 * F1..F9 stay unchanged. The last single-digit title wraps to F0. */
func render
    ldr r2,cfg_title
    cmp r0,r2
    beq ours
    ldr r3,cfg_digit
    bx r3
ours:
    cmp r0,#10
    bne 1f
    movs r0,#0
1:  ldr r3,cfg_digit
    blx r3
    ldr r0,cfg_edit
    ldrb r0,[r0]
    cmp r0,#1
    bne text
    ldr r0,cfg_blink
    ldrb r0,[r0]
    cmp r0,#0
    beq done
text:
    ldr r0,cfg_state
    ldrb r0,[r0]
    cmp r0,#1
    beq standard
    movs r0,#10
    movs r4,#19
    b pair
standard:
    movs r0,#5
    movs r4,#21
pair:
    ldr r5,cfg_position
    mov r1,r5
    ldr r3,cfg_value
    blx r3
    mov r0,r4
    adds r1,r5,#2
    ldr r3,cfg_value
    blx r3
done:
    pop {r3-r7,pc}

func dec
    ldr r0,cfg_settings
    half dec_index
    b check
func dec300
    ldr r1,cfg_settings
    ldrb r2,[r4,#23]
    b check
func inc
    ldr r1,cfg_settings
    half inc_index
check:
    push {r0,r1}
    ldr r0,cfg_index
    ldrb r0,[r0]
    adds r0,#1
    ldr r1,cfg_title
    cmp r0,r1
    pop {r0,r1}
    beq change
    bx lr
change:
    ldr r0,cfg_state
    ldrb r1,[r0]
    movs r2,#1
    eors r1,r2
    strb r1,[r0]
    bl release
    ldr r1,cfg_long
    cmp r1,#0
    bne done
    pop {r4-r6,pc}
word index
word edit
word blink
word digit
word title
word settings
word position
word value
word long
word state

/* The 32-byte AD200 Pro records have a spare byte at 15. The AD300
 * loader always retains the low five mode bits. Do not touch its packed
 * radio byte, modeling lamp values, or its local or extended groups. */
func save200
    ldr r3,cfg_pref
    ldrb r3,[r3]
    cmp r3,#1
    bne keep
    movs r3,#0xa6
    strb r3,[r0,#15]
keep:
    ldr r3,cfg_save
    bx r3

func load200
    push {r0-r3}
    ldrb r3,[r1,#15]
    cmp r3,#0xa6
    beq valid
    b legacy
func save300
    push {r0-r2,lr}
    ldr r3,cfg_save
    blx r3
    pop {r0-r2}
    ldr r3,cfg_pref
    ldrb r3,[r3]
    cmp r3,#1
    bne 1f
    ldrb r1,[r0,#1]
    movs r2,#31
    ands r1,r2
    adds r1,#0xa0
    strb r1,[r0,#1]
1:  pop {pc}

func load300
    push {r0-r3}
    ldr r0,=0x20000440
    ldrb r1,[r0,#1]
    lsrs r1,#5
    cmp r1,#5
    bne legacy
    ldrb r1,[r0,#15]
    subs r1,#0x80
    cmp r1,#0x30
    bhs legacy
valid:
    movs r0,#1
    b set_pref
legacy:
    movs r0,#0
set_pref:
    ldr r1,cfg_pref
    strb r0,[r1]
    movs r0,#0
    strb r0,[r1,#1]
    ldr r1,cfg_cache
    strb r0,[r1]
    strb r0,[r1,#1]
    pop {r0-r3}
    ldr r3,cfg_load
    bx r3

func reset_flash
    half reset0
    half reset1
    push {r0-r4,lr}
    ldr r0,cfg_pref
    movs r1,#0
    strb r1,[r0]
    bl release
    pop {r0-r4,pc}

/* The L-series boards read settings 0x20..0x27, then 0x2a. Use two
 * otherwise unused EEPROM bytes and the native write-on-change helper.
 * AUT and an erased or incomplete pair all read as zero. */
func ee_load
    push {r0-r4,lr}
    ldr r4,cfg_read
    movs r0,#0x28
    blx r4
    cmp r0,#0xa6
    bne ee_auto
    movs r0,#0x29
    blx r4
    cmp r0,#0x59
    bne ee_auto
    movs r0,#1
    b ee_got
ee_auto:
    movs r0,#0
ee_got:
    ldr r1,cfg_pref
    strb r0,[r1]
    movs r0,#0
    strb r0,[r1,#1]
    ldr r1,cfg_cache
    strb r0,[r1]
    strb r0,[r1,#1]
    b ee_return
func ee_save
    push {r0-r4,lr}
    bl save_pair
ee_return:
    pop {r0-r4}
    pop {r1}
    mov lr,r1
    ldr r1,cfg_read
    bx r1
func ee_reset
    push {r0-r4,lr}
    ldr r0,cfg_pref
    movs r1,#0
    strb r1,[r0]
    bl release
    bl save_pair
    pop {r0-r4}
    pop {r3}
    mov lr,r3
    ldr r3,cfg_write
    bx r3

save_pair:
    push {r4-r6,lr}
    ldr r5,cfg_pref
    ldrb r5,[r5]
    cmp r5,#1
    bne 1f
    movs r5,#0xa6
    b 2f
1:  movs r5,#0
2:  movs r4,#0x28
3:  mov r0,r4
    ldr r6,cfg_read
    blx r6
    cmp r0,r5
    beq 4f
    mov r0,r4
    mov r1,r5
    ldr r6,cfg_write
    blx r6
4:  mvns r5,r5
    uxtb r5,r5
    adds r4,#1
    cmp r4,#0x2a
    blo 3b
    pop {r4-r6,pc}
.ltorg
word save
word load
word read
word write
word pref
word cache

release:
    ldr r0,cfg_marker
    ldrb r1,[r0]
    cmp r1,#1
    bne 1f
    ldrb r1,[r0,#1]
    ldr r2,cfg_profile
    strb r1,[r2]
    ldr r2,cfg_store
    ldrb r1,[r2,#1]
    ldr r2,cfg_energy
    strb r1,[r2]
1:  movs r1,#0
    strb r1,[r0]
    strb r1,[r0,#1]
    ldr r2,cfg_telemetry
    str r1,[r2]
    bx lr

/* Preserve r3 (the incoming address on AD300) and the caller's stack.
 * Its existing matcher consults [sp] for a legacy local group. */
func receive
    push {r0,r3}
    mov r3,r1
    subs r3,#0xe0
    cmp r3,#6
    bhi manual
    ldr r3,cfg_store
    ldrb r3,[r3]
    cmp r3,#1
    bne forward
    pop {r0,r3}
    movs r0,#0
    movs r3,#1
    bx lr
manual:
    cmp r1,#0xbc
    beq single
    cmp r1,#0xbd
    bne forward
    cmp r2,#130
    bhi off
    movs r3,#80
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
    mov r12,r3
    pop {r0,r3}
    bx r12

func policy
    cmp r1,#0xe5
    bne 1f
    ldrb r0,[r4]
    cmp r0,#0
    bne 1f
    ldr r0,cfg_energy
    ldrb r0,[r0]
    push {r1}
    ldr r1,cfg_store
    strb r0,[r1,#1]
    pop {r1}
1:  ldr r0,cfg_policy
    bx r0

word marker
word profile
word energy
word telemetry
word receive
word policy
word od
word limit
word store
