"""SHT option on the G1 flash transmitters."""

from __future__ import annotations

from families import g1_fri as v


def flag(spec, ar_on):
    # One extra byte after the radio's B3 shadow. Never share a counter.
    return spec["ar_ext"]["sram_base"] + (50 if ar_on else 1)


def draw(pool, draw_char):
    # Fixed-length records: left edge, up to 3 glyphs, terminator.
    # Reuse one renderer so the S builds also have room for an SHT row.
    table = bytearray()
    for text in ("KEY", "OPT", "SHT", "OFF", "ON", "AR", "ONE", "ALL"):
        table.append(136 if len(table) < 15 else 61 if len(text) == 3 else 57)
        table.extend(bytes(ord(c) - 55 for c in text).ljust(4, b"\0"))
    base = pool.alloc_fixed(bytes(table), "C.Fn glyphs: KEY OPT SHT", prefer="spd")
    low, high = v._avr_neg16(base)

    def body(addr):
        a = v._AvrAsm(addr)
        for r in (16, 17, 28):
            a.emit(v._avr_push(r))
        a.emit(v._avr_mov(17, 24))
        a.emit(v._avr_mov(16, 22))
        a.emit(v._avr_cpi(20, 2))
        a.brne("label")
        a.emit(v._avr_subi(16, 253))  # SHT values use ONE / ALL
        a.label("label")
        a.emit(v._avr_mov(24, 20))
        a.rcall("line")
        a.emit(v._avr_mov(24, 16))
        a.emit(v._avr_subi(24, 253))
        a.rcall("line")
        for r in (28, 17, 16):
            a.emit(v._avr_pop(r))
        a.emit(v._avr_ret())
        a.label("line")
        a.emit(v._avr_mov(30, 24))
        a.emit(v._avr_lsl(30))
        a.emit(v._avr_lsl(30))
        a.emit(v._avr_add(30, 24))
        a.emit(v._avr_ldi(31, 0))
        a.emit(v._avr_subi(30, low))
        a.emit(v._avr_sbci(31, high))
        a.emit(v._avr_lpm_z_inc(28))
        a.label("glyph")
        a.emit(v._avr_lpm_z_inc(20))
        a.emit(v._avr_and(20, 20))
        a.breq("done")
        a.emit(v._avr_mov(22, 28))
        a.emit(v._avr_mov(24, 17))
        a.emit(v._avr_push(30))
        a.emit(v._avr_push(31))
        a.emit(v._avr_call(draw_char))
        a.emit(v._avr_pop(31))
        a.emit(v._avr_pop(30))
        a.emit(v._avr_subi(28, 7))
        a.rjmp("glyph")
        a.label("done")
        a.emit(v._avr_ret())
        return a.link()

    return pool.alloc_code(body, "C.Fn label and value renderer")


def toggles(pool, fe, shoot):
    def body(addr):
        a = v._AvrAsm(addr)
        a.emit(v._avr_ldi(25, 1))
        if fe.get("opt_ram"):
            a.emit(v._avr_cpi(24, fe["cfn_count_orig"] + 1))
            a.brne("shot")
            a.emit(v._avr_lds(24, fe["opt_ram"]))
            a.emit(v._avr_eor(24, 25))
            a.emit(v._avr_sts(fe["opt_ram"], 24))
            a.breq("done")
            a.emit(v._avr_lds(24, fe["wireless_ram"]))
            a.emit(v._avr_dec(24))
            a.emit(v._avr_cpi(24, 2))
            a.brcc("done")
            a.emit(v._avr_sts(fe["wireless_ram"], 1))
            a.rjmp("done")
        a.label("shot")
        a.emit(v._avr_lds(24, shoot))
        a.emit(v._avr_eor(24, 25))
        a.emit(v._avr_sts(shoot, 24))
        a.label("done")
        a.emit(v._avr_ret())
        return a.link()

    return pool.alloc_code(body, "OPT and SHT toggles")


def save(addr, fe, shoot, reset):
    # Page 1 slots 0/1/2 retain KEY, group and optical disable. Slot 3 is
    # independent of the optional optical item. r16 survives EEPROM calls.
    a = v._AvrAsm(addr)
    a.emit(v._avr_push(16))
    a.emit(v._avr_ldi(16, 0))
    a.label("entry")
    if not reset:
        a.emit(v._avr_mov(22, 16))
        a.emit(v._avr_ldi(24, 1))
        a.emit(v._avr_call(fe["ee_rd_fn"]))
    a.emit(v._avr_cpi(16, 3))
    a.brne("linear")
    a.emit(v._avr_ldi(30, shoot & 255))
    a.emit(v._avr_ldi(31, shoot >> 8))
    a.rjmp("access")
    a.label("linear")
    low, high = v._avr_neg16(fe["key_ram"])
    a.emit(v._avr_mov(30, 16))
    a.emit(v._avr_ldi(31, 0))
    a.emit(v._avr_subi(30, low))
    a.emit(v._avr_sbci(31, high))
    a.label("access")
    if reset:
        a.emit(v._avr_st_z(1))
        a.emit(v._avr_ldi(20, 0))
    else:
        a.emit(v._avr_ldd_z(20))
        a.emit(v._avr_cp(24, 20))
        a.breq("next")
    a.emit(v._avr_mov(22, 16))
    a.emit(v._avr_ldi(24, 1))
    a.emit(v._avr_call(fe["ee_wr_fn"]))
    a.label("next")
    a.emit(v._avr_inc(16))
    if not fe.get("opt_ram"):
        a.emit(v._avr_cpi(16, 2))
        a.brne("test")
        a.emit(v._avr_inc(16))
    a.label("test")
    a.emit(v._avr_cpi(16, 4))
    a.brcs("entry")
    a.emit(v._avr_pop(16))
    key = "ee_reset" if reset else "ee_save"
    a.emit(bytes.fromhex(fe[key + "_orig"]))
    a.emit(v._avr_jmp(fe[key + "_end"] + 4))
    return a.link()


# Mode-only entry and full group refresh (no test trigger). The S bodies
# have an RCALL as well as an absolute CALL to the same routine.
_REFRESH = {
    "tt685s": (0xEF8C, 0xF6A8, 3),
    "v860iis": (0xF44E, 0xFB6A, 3),
    "tt685n": (0xE98C, 0xEF50, 2),
    "v860iin": (0xE96E, 0xEF32, 2),
    "tt685f": (0x10C28, 0x10FAA, 5),
    "v860iif": (0x110F8, 0x1147C, 5),
    "tt685o": (0xF526, 0xF8A8, 4),
    "v860iio": (0xFA22, 0xFDA4, 4),
    "ad360iin": (0xC96E, None, 2),
}
# The C variants have no common mode-only entry. Hook only the six C0
# calls in preparation, not their B4 release or the single-group test.
_C = {
    "ad360iic": (0x12454, 0x12488, 0x124A6, 0x125B0, 0x125C4, 0x125D8),
    "tt685c": (0x14582, 0x145B6, 0x145D4, 0x146E0, 0x146F4, 0x14708),
    "v860iic": (0x1454C, 0x14580, 0x1459E, 0x146AA, 0x146BE, 0x146D2),
}


def _load_indexed(a, r, base):
    lo, hi = v._avr_neg16(base)
    a.emit(v._avr_mov(30, 28))
    a.emit(v._avr_ldi(31, 0))
    a.emit(v._avr_subi(30, lo))
    a.emit(v._avr_sbci(31, hi))
    a.emit(v._avr_ldd_z(r))


def _snapshot(addr, spec, tx):
    """C and AD360II-N have only a change poller, no full refresh."""
    a = v._AvrAsm(addr)
    ps = spec["power_spec"]
    fe = spec["flash_ext"]
    gr = fe["gr_ram"]
    is_c = spec["id"] in _C
    for r in (16, 17, 28, 29):
        a.emit(v._avr_push(r))
    a.emit(v._avr_ldi(28, 0))
    a.emit(v._avr_ldi(29, 3))
    if is_c:
        a.emit(v._avr_lds(24, gr + 1))
        a.emit(v._avr_cpi(24, 1))
        a.brne("group")
        a.emit(v._avr_ldi(29, 5))
    a.label("group")
    if is_c:
        a.emit(v._avr_cpi(29, 5))
        a.breq("individual")
        a.emit(v._avr_lds(16, gr + 8))
        a.emit(v._avr_andi(16, 3))
        a.emit(v._avr_cpi(16, 2))
        a.brne("manual")
        _load_indexed(a, 17, 0x3183 if spec["id"] == "ad360iic" else ps["multi_ram"] - 0x31)
        a.rjmp("mode")
        a.label("individual")
        _load_indexed(a, 16, gr - 5)
        a.emit(v._avr_cpi(16, 2))
        a.brcc("off")
    else:
        a.emit(v._avr_lds(16, 0x387E))
        a.emit(v._avr_andi(16, 3))
        _load_indexed(a, 17, 0x3897)
        a.emit(v._avr_cpi(16, 2))
        a.brne("normal")
        a.emit(v._avr_cpi(17, 1))
        a.brne("silent")
        a.emit(v._avr_lds(17, 0x303E))
        a.rjmp("mode")
        a.label("normal")
        a.emit(v._avr_and(17, 17))
        a.breq("off")
        _load_indexed(a, 16, 0x307A)
    a.label("manual")
    _load_indexed(a, 17, ps["pwr_arr"] + (0 if is_c else 1))
    a.rjmp("mode")
    a.label("off")
    a.emit(v._avr_ldi(16, 1))
    a.label("silent")
    a.emit(v._avr_ldi(17, 0xFF))
    a.label("mode")
    a.emit(v._avr_mov(24, 28))
    a.emit(v._avr_ldi(22, 0xB1))
    a.emit(v._avr_mov(20, 16))
    a.emit(v._avr_call(tx))
    a.emit(v._avr_and(16, 16))
    a.breq("next")
    a.emit(v._avr_mov(24, 17))
    a.emit(v._avr_cpi(24, 0xFF))
    a.breq("encoded")
    a.emit(v._avr_call(ps["enc_eep"]["start"]))
    a.label("encoded")
    a.emit(v._avr_mov(20, 24))
    a.emit(v._avr_ldi(22, 0xBB))
    a.emit(v._avr_add(22, 16))
    a.emit(v._avr_mov(24, 28))
    a.emit(v._avr_call(tx))
    a.label("next")
    a.emit(v._avr_inc(28))
    a.emit(v._avr_cp(28, 29))
    a.brcs("group")
    for r in (29, 28, 17, 16):
        a.emit(v._avr_pop(r))
    a.emit(v._avr_ret())
    return a.link()


def radio(spec, ar_on, pool, patches):
    from .avr_direct import TX

    device = spec["id"]
    shot = flag(spec, ar_on)
    tx = TX[device].entry
    if device not in _REFRESH or not _REFRESH[device][1]:
        refresh = pool.alloc_code(
            lambda a: _snapshot(a, spec, tx), "SHT: group modes and manual power"
        )
    else:
        refresh = _REFRESH[device][1]
    if device in _C:
        code = (
            v._avr_call(tx)
            + v._avr_lds(24, shot)
            + v._avr_sbrc(24, 0)
            + v._avr_jmp(refresh)
            + v._avr_ret()
        )
        helper = pool.alloc_code(lambda _: code, "SHT: after profile, before exposure")
        for pc in _C[device]:
            patches.append((pc, v._avr_call(tx), v._avr_call(helper), "SHT: C0 preparation"))
    else:
        entry, _, brand = _REFRESH[device]
        first = 11 if brand == 2 else 14
        old = v._avr_push(first) + v._avr_push(first + 1)
        code = (
            v._avr_ldi(20, brand)
            + v._avr_ldi(22, 0xC0)
            + v._avr_ldi(24, 80)
            + v._avr_call(tx)
            + v._avr_jmp(refresh)
        )
        all_mode = pool.alloc_code(lambda _: code, "SHT ALL: profile and full sync")
        gate = (
            v._avr_lds(24, shot)
            + v._avr_sbrc(24, 0)
            + v._avr_jmp(all_mode)
            + old
            + v._avr_jmp(entry + 4)
        )
        helper = pool.alloc_code(lambda _: gate, "SHT: mode selection")
        patches.append((entry, old, v._avr_jmp(helper), "SHT: preparation only"))


# Addresses of enable A, mode A and the delay in the stock full refresh.
_GROUPS = {
    "tt685f": (0x36D9, 0x2E54, 0xFF36),
    "v860iif": (0x38DB, 0x3056, 0x103AC),
    "tt685n": (0x3901, 0x30DD, 0xDB98),
    "v860iin": (0x3900, 0x30DC, 0xDB7A),
    "tt685o": (0x35C6, 0x2D7B, 0xE87A),
    "v860iio": (0x37C8, 0x2F7D, 0xED1C),
    "tt685s": (0x35BA, 0x2D7F, 0xE33E),
    "v860iis": (0x37BC, 0x2F81, 0xE7A6),
    "ad360iin": (0x3897, 0x307A, None),
}


def verify(spec, image, ar_on):
    from .avr_direct import TX

    dev = spec["id"]
    ps, fe = spec["power_spec"], spec["flash_ext"]
    tx = TX[dev]
    shot = flag(spec, ar_on)
    call = tx.entry + (26 if tx.proto in (0x20, 0x40, 0x50) else 24)
    ins = int.from_bytes(image[call : call + 2], "little")
    if ins >> 12 not in (12, 13):
        return False, "unexpected A9 handoff"
    send = call + 2 + (((ins & 4095) ^ 2048) - 2048) * 2
    frames = []

    def capture(cpu):
        frames.append(tuple(cpu.sram[tx.buf : tx.buf + 4]))
        for i in range(18, 28):
            cpu.regs[i] = 0xAD

    cpu = v.AvrEmu(image, stubs={send: capture})
    cpu.load_data_section(ps["df"])
    cpu.sram[fe["wireless_ram"]] = 3
    power = ps["pwr_arr"]
    step = 8 if ps["is_8ev"] else 6
    cpu.sram[power : power + 5] = bytes(i * step for i in range(5))
    if dev in _C:
        entries = _C[dev]
        brand = 1
        g = fe["gr_ram"]
        cpu.sram[g + 1] = 1
        cpu.sram[g - 5 : g] = bytes([0, 1, 2, 1, 1])
        expected = [(11, 10), (12, 255), (13, 30), (14, 40)]
        for entry in entries:
            cpu.stubs[entry + 4] = lambda u: "stop"
    else:
        entry, _, brand = _REFRESH[dev]
        entries = (entry,)
        enabled, modes, delay = _GROUPS[dev]
        cpu.sram[enabled : enabled + 3] = bytes([1, 1, 0])
        cpu.sram[modes : modes + 3] = bytes([0, 1, 1])
        if delay:
            cpu.stubs[delay] = lambda u: None
        expected = [(11, 20), (12, 255)]
    ok = True
    initial = cpu.sp
    for setting in (0, 1, 1, 0):
        for entry in entries:
            frames.clear()
            cpu.sram[shot] = setting
            cpu.regs[24], cpu.regs[22], cpu.regs[20] = 80, 192, brand
            ok &= cpu.run(entry, max_insns=12000) and cpu.sp == initial
            ok &= frames[:1] == [(169, 80, 192, brand)]
            ok &= [(f[1], f[3]) for f in frames if f[2] == 188] == (expected if setting else [])
            ok &= not any(f[2] == 180 for f in frames)
            if setting:
                ok &= (169, 10, 177, 0) in frames
    encoder = v.AvrEmu(image)
    encoder.regs[24] = 255
    ok &= encoder.run(ps["enc_eep"]["start"], max_insns=300) and encoder.regs[24] == 255
    return ok, "SHT: One / All / All / One, camera preparation, A9 TTL, manual and OFF"


def x1tn():
    """Unify the N shutter and settings encoders, and restore B1 in ALL.

    The legacy duplicate encoder at AC9C maps anything over 1/256 to 70.
    The existing extended encoder has identical outputs at every stock
    detent, including OFF. Use the retired block for the prep dispatchers.
    """
    before = bytes.fromhex(
        "8f3fd9f1e82ff0e0e133f105a0f5eb5ffb4f0c94be7180e0089587e008958ae0"
        "08958de0089581e1089584e1089587e108958be108958ee1089581e2089585e2"
        "089588e208958be208958fe2"
    )
    a = v._AvrAsm(0xAC9C)
    a.emit(v._avr_jmp(0xB2B4))
    # The existing loop is already guarded by the App and Multi selectors.
    # Keep TTL live in ONE. M and OFF need B1=1 before their later BC.
    a.label("slot")
    a.emit(v._avr_mov(20, 24))
    a.emit(v._avr_and(24, 24))
    a.breq("send")
    a.emit(v._avr_cpi(24, 1))
    a.breq("manual")
    a.emit(v._avr_cpi(24, 6))
    a.brne("next")
    a.label("manual")
    a.emit(v._avr_lds(20, 0x26A3))
    a.emit(v._avr_cpi(20, 1))
    a.brne("next")
    a.label("send")
    a.emit(v._avr_jmp(0xD268))
    a.label("next")
    a.emit(v._avr_jmp(0xD270))
    # In Multi the normal loop is skipped. Reuse the native full refresh
    # (including C0) only in this mode and only before the shoot command.
    a.label("multi")
    for addr, value in ((0x26A3, 1), (0x26A4, 0), (0x269E, 1)):
        a.emit(v._avr_lds(25, addr))
        a.emit(v._avr_cpi(25, value))
        a.brne("original")
    a.emit(v._avr_jmp(0xB890))
    a.label("original")
    a.emit(v._avr_jmp(0xB5E4))
    out = a.link()
    assert len(out) <= len(before)
    return [
        (0xAC9C, before, out.ljust(len(before), b"\x00"), "X1T-N common BC/BD power encoder"),
        (
            0xD25A,
            bytes.fromhex("813049f0863039f0811105c040e0"),
            v._avr_jmp(a.labels["slot"]) + v._avr_nop() * 5,
            "C.Fn-09 M/TTL/OFF preparation",
        ),
        (0xD236, v._avr_call(0xB5E4), v._avr_call(a.labels["multi"]), "C.Fn-09 Multi preparation"),
    ]


def x1ts(a):
    """The second S shutter routine skipped App's group-parameter guard."""
    a.label("s_app")
    a.emit(v._avr_lds(24, 0x21F2))
    a.emit(v._avr_and(24, 24))
    a.breq("s_params")
    a.rjmp(0x867E)  # leave trigger and the original register restore alone
    a.label("s_params")
    a.emit(v._avr_ldi(16, 0x21))
    a.emit(v._avr_ldi(17, 0x22))
    a.rjmp(0x8602)
    return 0x85FE, bytes.fromhex("01e212e2"), v._avr_jmp(a.labels["s_app"]), "X1T-S HSS App gate"


def verify_x1t(spec, image):
    """Run the stock selector and actual prep/shot pair right to RF_Send."""
    d = spec["id"]
    x = spec["x1t_ext"]
    index = 9 if d == "x1tn" else 8
    switch = spec["settings_base"] + index
    displays = []
    for action, value in (("up", 1), ("dn", 0)):
        fn = "cfn_val_" + action
        p = v.AvrEmu(
            image,
            stubs={x[fn + "_exit"]: lambda u: "stop", x["cfn_disp_v2_done"]: lambda u: "stop"},
        )
        p.load_data_section(x["df"])
        p.sram[x["cfn_sel_ram"]] = index
        p.sram[switch] = 1 - value
        if not p.run(x[fn], max_insns=2500) or p.sram[switch] != value:
            return False, f"C.Fn-{index:02d} {action}"
        p.regs[30] = index
        if not p.run(x["cfn_disp_v2"], max_insns=2000):
            return False, "C.Fn display"
        displays.append(bytes(p.sram[x["lcd_buf"] : x["lcd_buf"] + 20]))
    frames = []

    def capture(cpu):
        addr = x["send_a9_buf"] - 1
        frames.append(tuple(cpu.sram[addr : addr + 4]))
        for k in range(18, 28):
            cpu.regs[k] = 0xA1

    ok = displays[0] != displays[1]
    for hss in (0, 1):
        for enabled, app in ((0, 0), (1, 0), (1, 1)):
            cpu = v.AvrEmu(image, stubs={x["send_a9_tx"]: capture})
            cpu.load_data_section(x["df"])
            mem = cpu.sram
            mem[switch : switch + 2] = bytes([enabled, app])
            if d == "x1tn":
                modes, power = 0x26D5, 0x2715
                mem[0x262F] = hss
                for wait in (0xAF24, 0xA350, 0xB71C):
                    cpu.stubs[wait] = lambda u: None
                cpu.stubs[0xD298] = lambda u: "stop"
                steps = (0xD230, 0xB73C)
            elif d == "x1tc":
                modes, power = 0x23CF, 0x2404
                mem[0x2367] = 26 if hss else 10
                mem[0x23D6] = mem[0x23E3] = 1
                mem[0x234E] = 0x12
                steps = (0xA8DE,)
            else:
                modes, power = 0x2221, 0x224A
                mem[0x768] = 2
                mem[0x21B6] = 5
                mem[0x21BC] = 10
                mem[0x21A9] = hss
                steps = (0x838E, 0x85C6 if hss else 0x842A)
            mem[modes : modes + 5] = bytes([0, 1, 6, 1, 1])
            unit = 8 if d == "x1tc" else 6
            mem[power : power + 5] = bytes([0, 10 * unit, 8 * unit, 9 * unit, 0xFE])
            for _ in range(2):
                frames.clear()
                for entry in steps:
                    ok &= cpu.run(entry, max_insns=18000)
                b1 = [p[1:] for p in frames if p[2] == 0xB1]
                manual = [(p[1], p[3]) for p in frames if p[2] == 0xBC]
                expected = [] if app else [(10, 0xB1, 0)]
                if enabled and not app:
                    expected.extend((g, 0xB1, 1) for g in range(11, 15))
                    ok &= manual == [(11, 100), (12, 255), (13, 90), (14, 254)]
                if app:
                    ok &= not manual
                ok &= b1 == expected and (0xA9, 80, 0xB3, hss) in frames
                ok &= any(p[2] == 0xB4 for p in frames)
            if d == "x1tn":
                # Multi is gated separately from the M/TTL preparation.
                # 0x0A enables A/C and mutes B/D/E after the broadcast.
                mem[0x269E] = 1
                mem[0x262E] = 0x0A
                mem[0x263D] = 36
                frames.clear()
                ok &= cpu.run(0xD230, max_insns=18000)
                multi = [p[1:] for p in frames if p[2] in (0xB1, 0xBD)]
                want = [(80, 0xB1, 2), (80, 0xBD, 60)]
                want.extend((g, 0xBD, 255) for g in (11, 13, 14))
                ok &= multi == (want if enabled and not app else [])
    return ok, f"C.Fn-{index:02d} ONE / ALL, LCD, normal / HSS and App"
