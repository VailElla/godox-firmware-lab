/* Common addressed TTL and manual paths. Bind the per-board literals in the packer. */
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
