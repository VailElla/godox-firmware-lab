"""Versioned X3 Pro light programs. The older, linked protocol stays intact.

BD commands have a version/type byte. The BLE dispatcher has already copied
them to a private queue before this code runs in the 5 ms service loop.
The active timeline and the upload buffer never alias. Only commit after
receiving all the expected steps in order. No writes to device settings.
"""

# Offsets relative to the lighting engine, within its reserved 4 KiB.
CURRENT = 0x3C
PEAK = 0x3D
BASELINE = 0x3E
STAGE = 0x280
TOTAL = 0x380
RECEIVED = 0x381
STEP_FLASH = 13
STEP_VERSION = 14
END = 0x384


def add_flash_temperature(a, register, offset):
    """Pack the optional flash value above the existing modeling value."""
    a.ldrb_w(0, register, offset)
    a.lsls_imm(0, 0, 8)
    a.orrs(3, 0)


def emit_commands(a, *, loops, count, steps):
    # Same register contract as the existing command handlers.
    # r4 = engine, r5 = payload, r6 = command, r7 = payload length.
    fail = "bd_abort"

    def length(n):
        a.cmp_imm(7, n)
        a.bne_w(fail)

    def bounds(offset, low, high):
        a.ldrb(0, 5, offset)
        if low:
            a.cmp_imm(0, low)
            a.bcc_w(fail)
        a.cmp_imm(0, high)
        a.bhi_w(fail)

    def temperature(offset, name):
        # Zero on the wire leaves C3 alone. Internally zero means
        # legacy linked behavior, so encode an explicit hold as 255.
        a.ldrb(0, 5, offset)
        a.cmp_imm(0, 0)
        a.bne_w(name)
        a.movs(0, 255)
        a.b_w(name + "_ok")
        a.label(name)
        a.cmp_imm(0, 18)
        a.bcc_w(fail)
        a.cmp_imm(0, 100)
        a.bhi_w(fail)
        a.label(name + "_ok")

    a.label("cmd_bd")
    a.cmp_imm(7, 1)
    a.bcc_w(fail)
    a.ldrb(0, 5, 0)
    a.adds_imm3(5, 5, 1)
    for tag, target in (
        (0x11, "live"),
        (0x13, "step"),
        (0x14, "control"),
        (0x15, "sync"),
    ):
        a.cmp_imm(0, tag)
        a.beq_w("bd_" + target)

    a.label(fail)
    a.movs(0, 0)
    a.strb_w(0, 4, TOTAL)
    a.b_w("dq_loop")

    a.label("bd_live")
    length(8)
    bounds(1, 0, 15)
    bounds(2, 0, 1)
    bounds(3, 0, 100)
    bounds(4, 18, 100)
    bounds(5, 0, 3)
    temperature(6, "bd_live_c3")
    a.strb_w(0, 4, CURRENT)
    a.b_w("b1_apply")

    a.label("bd_sync")
    length(11)
    a.ldrb(0, 5, 0)
    a.ldrb(1, 5, 1)
    a.orrs(0, 1)
    a.beq_w(fail)
    bounds(2, 0, 100)
    bounds(3, 18, 100)
    bounds(4, 0, 100)
    bounds(5, 18, 100)
    bounds(7, 0, 15)
    temperature(8, "bd_peak")
    a.mov(1, 0)
    temperature(9, "bd_base")
    a.strb_w(1, 4, PEAK)
    a.strb_w(0, 4, BASELINE)
    a.b_w("b5_apply")

    a.label("bd_step")
    length(16)
    bounds(2, 0, 15)
    bounds(3, 0, 3)
    bounds(4, 0, 100)
    bounds(5, 18, 100)
    bounds(8, 0, 100)
    a.ldrb(0, 5, 7)
    a.lsls_imm(0, 0, 8)
    a.ldrb(1, 5, 6)
    a.orrs(0, 1)
    a.movw(1, 360)
    a.cmp_reg(0, 1)
    a.bhi_w(fail)
    a.ldrb(0, 5, 9)
    a.ldrb(1, 5, 10)
    a.orrs(0, 1)
    a.beq_w(fail)
    a.ldrb(0, 5, 0)
    a.ldrb_w(1, 4, TOTAL)
    a.cmp_reg(0, 1)
    a.bhs_w(fail)
    a.ldrb_w(1, 4, RECEIVED)
    a.cmp_reg(0, 1)
    a.bne_w(fail)
    a.lsls_imm(0, 0, 4)
    a.addw(6, 4, STAGE)
    a.add_reg(6, 0)
    temperature(14, "bd_step_c3")
    a.strb(0, 6, STEP_FLASH)
    a.movs(0, 1)
    a.strb(0, 6, STEP_VERSION)
    a.adds_imm3(1, 1, 1)
    a.strb_w(1, 4, RECEIVED)
    a.b_w("b3_write")

    # 14, op (begin / play / install stopped), count, loop count.
    a.label("bd_control")
    length(4)
    bounds(2, 1, 255)
    bounds(1, 1, 16)
    a.mov(1, 0)
    bounds(0, 0, 2)
    a.mov(6, 0)
    a.cmp_imm(6, 0)
    a.bne_w("bd_commit")
    a.strb_w(1, 4, TOTAL)
    a.strb_w(0, 4, RECEIVED)
    a.b_w("dq_loop")

    a.label("bd_commit")
    for offset in (TOTAL, RECEIVED):
        a.ldrb_w(0, 4, offset)
        a.cmp_reg(0, 1)
        a.bne_w(fail)
    a.ldrb(7, 5, 2)
    a.strb_w(7, 4, loops)
    a.strb_w(1, 4, count)
    a.movs(0, 0)
    a.strb_w(0, 4, TOTAL)
    a.addw(2, 4, STAGE)
    a.addw(3, 4, steps)
    a.label("bd_copy")
    for offset in (0, 4, 8, 12):
        a.ldr(0, 2, offset)
        a.str(0, 3, offset)
    a.adds_imm8(2, 16)
    a.adds_imm8(3, 16)
    a.subs_imm8(1, 1)
    a.bne_w("bd_copy")
    a.cmp_imm(6, 1)
    a.beq_w("b4_play")
    a.b_w("b4_stop")
