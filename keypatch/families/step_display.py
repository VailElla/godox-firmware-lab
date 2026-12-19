"""Render the configured minimum in the last STEP choice of each format.

The step sizes and the selected indices are unchanged. A three-digit label
cannot represent the extended range. Use the existing glyph renderer, with a
compact list of (column, glyph) pairs in place of the unrolled draw calls.
"""

# XPro and XPro P share the same row, including the opening parenthesis.
# Keep the 0 and 2 separated, and one blank column before the step size.
XPRO_1024 = bytes((74, 1, 80, 0x44, 85, 1, 91, 0, 98, 2, 105, 4, 112, 0x48, 116, 0))

# Start of the last 0.3 EV choice. The other two choices share their
# offsets and native continuations within each of the three layouts.
X2T = {
    "x2tc": 0x08006C2A,
    "x2ts": 0x08004B80,
    "x2tc_z01": 0x08004BF4,
    "x2tn_z01": 0x08004818,
    "x2tc_v1": 0x08004ABE,
    "x2tn": 0x080046CA,
    "x2ts_v1": 0x0800496C,
    "x2tf": 0x08004854,
    "x2to": 0x08004826,
    "x2tp": 0x0800468E,
}
XPRO_II = {
    "xpro2c": 0x080094C2,
    "xpro2n": 0x080092EE,
    "xpro2s": 0x080095FE,
    "xpro2f": 0x0800920A,
    "xpro2o": 0x08009192,
    "xpro2l": 0x08009076,
}


def _drawer(a, glyph, *, stacked=False, style=0):
    a.label("draw")
    a.push(0x170)  # r4-r6, lr
    a.mov(4, 0)
    a.mov(6, 1)
    if stacked:
        a.ldr_sp(5, 16 + 12)  # XPro II row argument saved by the caller
    a.label("loop")
    a.mov(0, 5)
    a.ldrb_imm(1, 4, 0)
    a.ldrb_imm(2, 4, 1)
    a.movs(3, style)
    a.bl(glyph)
    a.adds_imm8(4, 2)
    a.subs_imm8(6, 1)
    a.bne("loop")
    a.pop(0x170)


def _call(a, label, row, draw, resume):
    a.adr(0, label)
    a.movs(1, len(row) // 2)
    a.bl(draw)
    a.b(resume)


def _pairs(columns, codes):
    return bytes(v for pair in zip(columns, codes, strict=True) for v in pair)


def _xpro_p(spec):
    from .trigger_cm0_m4 import _Thumb1Asm

    # P has the six-choice menu and a fixed 1/1024 extension. The native
    # code already saved the first digit and step size at sp+4 and sp+7.
    start = 0x0800394E
    a = _Thumb1Asm(start)
    a.ldr_sp(0, 4)
    a.uxtb(0, 0)
    a.cmp_imm(0, 1)
    a.beq("standard")
    a.adr(0, "low")
    a.movs(1, 8)
    a.b("emit")
    a.label("standard")
    a.adr(0, "normal")
    a.movs(1, 7)
    a.label("emit")
    a.bl("draw")
    a.b(0x080039A6)
    _drawer(a, spec.xpro_cfn_chr_fn)
    a.data_bytes("low", XPRO_1024)
    a.data_bytes("normal", _pairs((77, 83, 89, 96, 103, 111, 116), (1, 68, 1, 2, 8, 72, 0)))
    body, _ = a.finish()
    assert start + len(body) <= 0x080039A6
    return [
        (start, (len(body), bytes.fromhex("002301222846")), body, "XPro P STEP 1/1024"),
        (0x080039DC, b"\x02\x22", b"\x00\x22", "XPro P STEP 0.0"),
    ]


def patches(spec, minimum):
    from .trigger_cm0_m4 import _Thumb1Asm

    d = spec.device_id
    if d == "xprop":
        return _xpro_p(spec)
    xp = d in XPRO_II
    if xp:
        third = XPRO_II[d]
        tenth, decimal = third + 0xAE, third - 0x112
        suffix = (third - 0x2A, tenth + 0x3E, decimal + 0x24)
        glyph, x = spec.xpro_cfn_chr_fn, 60
        signature = bytes.fromhex("002301220398")
    else:
        third = X2T[d]
        if spec.x2t_is_9step:
            tenth, decimal = third + 0xD6, third + 0x118
            suffix = (third - 0x20, tenth - 0x20, decimal + 0x22)
        else:
            tenth, decimal = third + 0x96, third + 0xFC
            suffix = (third + 0x3A, tenth + 0x40, decimal + 0x22)
        glyph, x = spec.x2t_draw_glyph, 71
        signature = bytes.fromhex("022301222846")

    # Leave the native suffix and selection arrow intact. In particular,
    # the six-choice X2T contains live branches at tenth+44 and tenth+46.
    digits = tuple(map(int, minimum))
    if len(digits) == 4:
        # The 7 px font has 6 px of ink except for 1 (4 px) and
        # slash (5 px). Preserve a gap even before the first digit.
        pos = x - (4 if xp else 2)
        columns = [pos, pos + 6]
        cursor = pos + 12
        for digit in digits:
            columns.append(cursor - (digit == 1))
            cursor += 5 if digit == 1 else 7
    else:
        columns = [x + 7 * i for i in range(5)]
    fraction = _pairs(columns, (1, 0x44, *digits))
    ev = 10 - (int(minimum).bit_length() - 1)
    if ev < 0:
        x -= 3 if xp else 1
        number = _pairs((x, x + 7, x + 14, x + 17), (0x42, -ev, 0x40, 0))
    else:
        number = _pairs((x, x + 7, x + 12), (ev, 0x40, 0))

    a = _Thumb1Asm(third)
    _call(a, "frac", fraction, "draw", suffix[0])
    _drawer(a, glyph, stacked=xp, style=0 if xp else 2)
    a.data_bytes("frac", fraction)
    first, labels = a.finish()
    b = _Thumb1Asm(tenth)
    _call(b, "frac", fraction, labels["draw"], suffix[1])
    b.label("decimal")
    _call(b, "ev", number, labels["draw"], suffix[2])
    b.data_bytes("frac", fraction)
    b.data_bytes("ev", number)
    second, entries = b.finish()
    assert len(first) <= 52 and len(second) <= 44
    c = _Thumb1Asm(decimal)
    c.b(entries["decimal"])
    jump, _ = c.finish()
    return [
        (third, (len(first), signature), first, f"STEP 1/{minimum} 0.3 EV"),
        (tenth, (len(second), signature), second, f"STEP 1/{minimum} 0.1 EV"),
        (decimal, signature[:2], jump, f"STEP {ev}.0"),
    ]
