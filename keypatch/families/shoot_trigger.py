"""Complete the group snapshot used by the selectable SHOOT mode.

The editor and TEST already cover all banks. Several camera preparation
loops only cover A..E (A..C on P). Leave their meter, pre-flash and fire
paths in place. Send *only* missing manual/off records in ALL mode before
the native loop. An unmetered TTL group must never get a made-up B9.

These images have no free page. Fold one straight-line run of menu glyph
calls into a loop, checking every original instruction, call and target.
The selected run is independent of USB, presets, power and AR options.
"""

from __future__ import annotations

from native_ttl_rx import t16_b, t16_bl, t16_ldr_pc
from trigger_native_ttl import _T1Asm as Asm

F = 0x08000000

# Menu run, beginning of the native mode loop, expected LDR/MOV pair.
# XPro-C shares B3 across the three Gr/M paths instead. X2T-S and N Z01
# use the end of our table-driven main display (their menu has a literal
# pool between the calls).
_LAYOUT = {
    "xproc": (0x4094, 0, None),
    "xpron": (0x3C14, 0xB6BC, "124e0a24"),
    "xpros": (0x3EB6, 0xB778, "124e0a24"),
    "xprof": (0x3D40, 0xB7A8, "124e0a24"),
    "xproo": (0x4184, 0xB564, "124e0a24"),
    "xprop": (0x3C18, 0xBAD8, "0a24144e"),
    "xpro2c": (0x471E, 0x1119C, "0a244d4e"),
    "xpro2n": (0x436A, 0x10D64, "124e0a24"),
    "xpro2s": (0x4668, 0x1102C, "124e0a24"),
    "xpro2f": (0x444A, 0x111C6, "124e0a24"),
    "xpro2o": (0x44D6, 0x1013A, "124e0a24"),
    "xpro2l": (0x45B6, 0x10D68, "114e0a24"),
    "x2tn": (0x487C, 0xD3D8, "124e0a24"),
    "x2ts_v1": (0x4B1E, 0xD7EE, "124e0a24"),
    "x2to": (0x49D8, 0xC8D6, "114e0a24"),
    "x2tp": (0x4840, 0xD078, "0a24144e"),
    "x2ts": (0, 0xC456, "114e0a24"),
    "x2tn_z01": (0, 0xC094, "124e0a24"),
}

# Original glyph arguments. The assembler can order MOVs differently,
# including dynamic coordinates from registers and the caller's stack.
_LOADS = {
    "xpro2": "192100231522019800230e222021019827210023102201982e2100230a220198352100230c220198002322223c21019848210023112201984f21002318220198562100231d2201985d2100231c2201986421002311220198",
    "xpro": "5321002305220198002348226221019800230a2267210198002345226f21019800230e2275210198002349227d21019800230122284600993146002306222846002348226221284600231a4667212846002345226f21284600230f2275212846002349227d212846",
    "x2t": "0223052253212846022348223946284602230a2267212846022345223146284602230e2275212846022349227d2128460223032253210398022348223946039802230a2267210398022345223146039802230c2275210398022349227d210398",
}
_GLYPHS = {
    "xpro2": "1915200e27102e0a350c3c2248114f18561d5d1c6411",
    "xpro": "53056248670a6f45750e7d4900010106624867006f45750f7d49",
    "x2t": "53050048670a0145750e7d4953030048670a0145750c7d49",
}


def _family(d):
    return "x2t" if d.startswith("x2t") else "xpro2" if d.startswith("xpro2") else "xpro"


def _display(d, va, draw):
    family = _family(d)
    loads = bytes.fromhex(_LOADS[family])
    if d == "xpros":
        loads = loads[:48] + loads[48:].replace(b"\x28\x46", b"\x20\x46").replace(
            b"\x31\x46", b"\x29\x46"
        )
    table = bytes.fromhex(_GLYPHS[family])
    if d == "xproc":
        # The C layout sets [sp] to 0x50 just above this run (0x08004088).
        table = table[:12] + b"\x50" + table[13:]
    assert len(loads) == 4 * len(table)
    orig = b"".join(
        loads[i : i + 8] + t16_bl(va + i // 8 * 12 + 8, draw) for i in range(0, len(loads), 8)
    )
    a = Asm(va)
    a.push(0x30)
    a.adr(4, "cells")
    a.movs(5, len(table) // 2)
    a.label("cell")
    if family == "x2t":
        a.emit16(0x9801)  # saved r5
        a.cmp_imm(5, 6)
        a.bcc("bhi", "row")
        a.emit16(0x9805)  # original [sp, #12]
    else:
        a.emit16(0x9803)  # original [sp, #4]
        if family == "xpro":
            a.cmp_imm(5, 7)
            a.bcc("bhi", "row")
            a.emit16(0x9800 if d == "xpros" else 0x9801)
    a.label("row")
    a.ldrb_imm(1, 4)
    a.ldrb_imm(2, 4, 1)
    if d == "xproc":
        a.cmp_imm(1, 1)
        a.bcc("bne", "glyph")
        a.mov(1, 6)
    elif family != "xpro2":
        # Only columns 0/1 are indirect. All other columns are literal.
        a.cmp_imm(1, 1)
        a.bcc("bhi", "glyph")
        a.bcc("beq", "second")
        if family == "x2t":
            a.mov(1, 7)
        else:
            a.emit16(0x9902)
        a.b("glyph")
        a.label("second")
        if d == "xpros":
            a.emit16(0x9901)
        else:
            a.mov(1, 6)
    a.label("glyph")
    a.movs(3, 2 if family == "x2t" else 0)
    a.bl(draw)
    a.adds_imm8(4, 2)
    a.subs_imm8(5, 1)
    a.bcc("bne", "cell")
    a.pop(0x30)
    a.raw(t16_b(a.pc(), va + len(orig)))
    a.data_bytes("cells", table)
    return orig, a.finish()[0]


def _extra(d, va, settings, send, emit=0):
    family = _family(d)
    is_p = d.endswith("p")
    if family == "x2t":
        from .x2t_panel_code import ENTRIES
        a = Asm(va)
        a.push(0x180)
        a.bl(ENTRIES["panel_all"])
        a.mov(6, 5)
        a.subs_imm8(6, 64)
        a.movs(4, 10)
        a.pop(0x180)
        return a.finish()
    first = 13 if is_p else 15
    a = Asm(va)
    mask = 0x1F8 if d == "xproc" else 0x1A8 if d == "xpro2c" else 0x180
    a.push(mask)
    if d == "xproc":
        a.bl(send)
        a.ldr_lit(5, settings)
    elif d == "xpro2c":
        a.mov(5, 6)
    # C.Fn is 64 bytes past the mode vector, M power follows modes.
    if d != "xpro2c":
        a.mov(6, 5)
    a.subs_imm8(6, 64)
    a.ldrb_imm(0, 5, {"xpro": 7, "xpro2": 5, "x2t": 9}[family])
    a.cmp_imm(0, 1)
    a.bcc("bne", "done")
    if family == "xpro2":
        a.ldr_lit(0, 0x200001C7 if d == "xpro2l" else 0x200001BF)
        a.ldrb_imm(0, 0)
    else:
        a.ldrb_imm(0, 5, 12 if family == "x2t" else 5)
    if d == "x2tp":
        a.cmp_imm(0, 1)
        a.bcc("beq", "done")
    wide = 2 if family == "x2t" else 1
    a.cmp_imm(0, wide)
    if is_p:
        a.bcc("beq", "wide")
        a.movs(4, 14)
        a.b("loop")
        a.label("wide")
    else:
        a.bcc("bne", "done")
    a.movs(4, 15)
    a.label("loop")
    a.ldrb_reg(2, 6, 4)
    a.mov(7, 6)
    a.adds_imm8(7, 16)
    a.ldrb_reg(7, 7, 4)
    a.cmp_imm(2, 1)
    a.bcc("beq", "emit")
    a.cmp_imm(2, 2)
    a.bcc("bne", "next")
    a.movs(7, 255)
    a.label("emit")
    if d == "xproc":
        a.bl("pair")
    elif emit:
        a.bl(emit)
    else:
        _pair(a, send)
    a.label("next")
    a.cmp_imm(4, first)
    a.bcc("bne", "decr")
    if is_p:
        a.ldrb_imm(0, 5, 12 if family == "x2t" else 5)
        a.cmp_imm(0, wide)
        a.bcc("bne", "done")
    a.movs(4, 10)
    a.label("decr")
    a.subs_imm8(4, 1)
    a.bcc("bpl", "loop")
    a.label("done")
    if d != "xproc":
        a.movs(4, 10)
    a.pop(mask)
    if d == "xproc":
        a.label("pair")
        a.push(0x108)
        _pair(a, send)
        a.pop(0x108)
    return a.finish()


def _pair(a, send):
    a.mov(0, 4)
    a.movs(1, 0xB1)
    a.movs(2, 1)
    a.bl(send)
    a.mov(0, 4)
    a.movs(1, 0xBC)
    a.mov(2, 7)
    a.bl(send)


# UXTB/CMP at the end of mode, level, HSS and Multi loops. The existing
# BLO follows each call. On N, the BC pass is in the C0 caller.
_THREE = {
    "x2tn": ((4, 0xD40C, 0x10AEE, 0x10B0E, 0xD2EC),),
    "x2tn_z01": ((4, 0xC0C8, 0xBFA8), (5, 0xFB1A, 0xFB3A)),
    "x2ts": ((4, 0xC48A, 0xC2F0, 0xC34E, 0xC400),),
    "x2ts_v1": ((4, 0xD822, 0xD658, 0xD6B4, 0xD798),),
    "x2to": ((4, 0xC90A, 0xC7B0, 0xC802, 0xC88E),),
}


def _tail(patches, start, at, blob, label):
    for idx, (site, old, new, desc) in enumerate(patches):
        if site == start:
            offset = at - start
            if offset < 0 or new[offset : offset + len(blob)] != b"\x00\xbf" * (len(blob) // 2):
                raise ValueError(f"{label}: no reserved padding at {at:#x}")
            patches[idx] = (
                site,
                old,
                new[:offset] + blob + new[offset + len(blob) :],
                desc + " + " + label,
            )
            return
    raise ValueError(f"{label}: no patch for {start:#x}")


def _x2t_bounds(spec, settings, send, patches):
    d = spec.device_id
    # The existing BL to draw_ver_912 must branch OVER this code on return.
    va = spec.x2t_ver_start + 4
    a = Asm(va)
    a.raw(t16_b(va, spec.x2t_ver_end))
    if d == "x2tp":
        a.push(0x108)
        _pair(a, send)
        a.pop(0x108)
    else:
        for reg, *sites in _THREE[d]:
            lab = f"short{reg}"
            for addr in sites:
                orig = bytes.fromhex("e4b20f2c" if reg == 4 else "edb20f2d")
                patches.append(
                    (
                        F + addr,
                        orig,
                        t16_bl(F + addr, a.pc()),
                        "SHOOT: keep three-group shutter traffic in A..C",
                    )
                )
            a.ldr_lit(0, settings)
            a.ldrb_imm(0, 0, 12)
            a.cmp_imm(0, 1)
            a.bcc("beq", lab)
            a.cmp_imm(reg, 15)
            a.bx_lr()
            a.label(lab)
            a.cmp_imm(reg, 13)
            a.bx_lr()
    _tail(patches, spec.x2t_ver_start, va, a.finish()[0], "SHOOT / GROUP")
    return va + 2 if d == "x2tp" else 0


def install(spec, patches, xpro=None):
    if xpro:
        from cm0_dfuse_native_ttl import _MODEL_SPECS

        d = spec.device["id"]
        settings = spec.settings_base
        send = _MODEL_SPECS[d]["send_prop"]
        draw = xpro.draw_char_va
    else:
        d = spec.device_id
        if d in ("x2tf", "xpro2f"):
            _f_prepare(d, spec.x2t_a9_fn or spec.xpro_rf_a9_fn, patches)
        if d not in _LAYOUT:
            return
        if d.startswith("x2t"):
            settings = spec.id_addr - 6
            send = spec.x2t_a9_fn
            draw = spec.x2t_draw_glyph
        else:
            settings = spec.xpro_settings_base
            send = spec.xpro_rf_a9_fn
            draw = spec.xpro_cfn_chr_fn

    _gate_levels(d, patches)
    disp, hook, original = _LAYOUT[d]
    emit = _x2t_bounds(spec, settings, send, patches) if d.startswith("x2t") else 0
    note = "SHOOT ALL: restore unvisited manual/off groups before firing"
    if disp:
        start = F + disp
        old, ui = _display(d, start, draw)
        entry = start + len(ui)
        code, labels = _extra(d, entry, settings, send, emit)
        new = ui + code
        if len(new) > len(old):
            raise ValueError(f"{d}: SHOOT {len(new)}/{len(old)}")
        patches.append(
            (
                start,
                old,
                new + b"\x00\xbf" * ((len(old) - len(new)) // 2),
                "C.Fn glyph loop / " + note,
            )
        )
    else:
        entry = spec.x2t_dpm_end - 80
        _tail(patches, spec.x2t_dpm_start, entry, _extra(d, entry, settings, send)[0], note)
    if d == "xproc":
        # Gr can also be entered without the earlier B4=3 preflash (DB1C).
        # BC on its own leaves a unit in the previous controller's TTL mode.
        site = F + 0xBE7C
        a = Asm(site)
        a.raw(t16_ldr_pc(1, a.pc(), F + 0xBECC))
        a.ldrb_reg(7, 1, 4)
        a.cmp_imm(0, 1)
        a.bcc("beq", "emit")
        a.cmp_imm(0, 2)
        a.bcc("bne", "skip")
        a.movs(7, 255)
        a.label("emit")
        a.bl(labels["pair"])
        a.label("skip")
        a.raw(t16_b(a.pc(), F + 0xBE96))
        patches.append(
            (site, bytes.fromhex("022802d0012802d007e0ff2201e01048025dbc21"), a.finish()[0], note)
        )
        for addr in (0xBBA8, 0xBC28, 0xBE08):
            site = F + addr
            patches.append((site, t16_bl(site, send), t16_bl(site, entry), note))
    else:
        site = F + hook
        patches.append((site, bytes.fromhex(original), t16_bl(site, entry), note))

    # N was preparing just three modes before the five-group level pass.
    # S fills meter slots A..E at 0x08013052 but HSS stopped after C.
    if d in ("xpro2s", "xpro2n"):
        site = F + (0x10FD8 if d == "xpro2s" else 0x10D9A)
        patches.append(
            (site, b"\x0d\x2c", b"\x0f\x2c", "SHOOT: keep A..E mode and power loops in sync")
        )
    if d == "xpro2c":
        # Reload modes after the meter borrows r6. Relocate the loop back
        # edge off the second halfword of the new BL. r4 is bounded by 15.
        patches.append(
            (
                F + 0x11250,
                bytes.fromhex("e4b20f2ca3d3"),
                bytes.fromhex("204e0f2ca4d3"),
                "SHOOT: reload mode vector on each group",
            )
        )


def _f_prepare(d, send, patches):
    # F only sent BC on the optional state-8 preflash. At state 10 and
    # in HSS a manual-only shot could reach FIRE with stale power. Move
    # the BC behind the existing ALL-only B1 branch in the common prep.
    # Leave the TTL and Multi branches and their timing intact.
    x2 = d == "x2tf"
    site, tail, hook, modes, pool = (
        (0xDA28, 0xDA4A, 0xDB54, 7, 0xDA88) if x2 else (0x110AA, 0x110CC, 0x111EE, 6, 0x11110)
    )
    orig = bytes.fromhex(
        "1649097808290cd1022802d0012802d007e0ff2201e0"
        + ("1248025dbc21" if x2 else "1348025dbc212046fef7b8fa")
    )
    a = Asm(F + site)
    a.raw(t16_b(a.pc(), F + tail))
    a.movs(2, 1)
    a.movs(1, 0xB1)
    a.mov(0, 4)
    a.bl(send)
    a.raw(t16_ldr_pc(0, a.pc(), F + pool))
    a.ldrb_reg(2, 0, 4)
    a.ldrb_reg(0, modes, 4)
    a.cmp_imm(0, 1)
    a.bcc("beq", "level")
    a.movs(2, 255)
    a.label("level")
    a.movs(1, 0xBC)
    a.raw(t16_b(a.pc(), F + hook + 4))
    blob = a.finish()[0]
    if len(blob) > len(orig):
        raise ValueError(f"{d} SHOOT prep too large")
    note = "SHOOT: restore M/off in F preparation, including HSS without preflash"
    patches.append((F + site, orig, blob + b"\0\xbf" * ((len(orig) - len(blob)) // 2), note))
    patches.append((F + hook, b"\x01\x22", t16_b(F + hook, F + site + 2), note))


def _gate_levels(d, patches):
    """These two builds gated OFF but unconditionally overwrote manual groups."""
    from native_ttl_rx import t16_bcond

    for start, manual, skip, base, old in {
        "xpro2l": (
            (0x10B02, 0x10BD0, 0x10BE4, 7, "012864d07979012964d06ae0"),
            (0x10C74, 0x10CEE, 0x10D02, 6, "01283ad0717901293ad040e0"),
        ),
        "x2ts_v1": (
            (0xD680, 0xD69E, 0xD6B2, 0xD724, "01280cd02749497a01290bd011e0"),
            (0xD762, 0xD782, 0xD796, 0xD7C4, "01280dd01749497a01290cd012e0"),
        ),
    }.get(d, ()):
        a = Asm(F + start)
        if d == "xpro2l":
            a.ldrb_imm(1, base, 5)
        else:
            a.raw(t16_ldr_pc(1, a.pc(), F + base))
            a.ldrb_imm(1, 1, 9)
        a.cmp_imm(1, 1)
        a.raw(t16_bcond(a.pc(), F + skip, 1))
        a.cmp_imm(0, 1)
        a.raw(t16_bcond(a.pc(), F + manual, 0))
        a.raw(t16_b(a.pc(), F + manual + 6))
        patches.append(
            (
                F + start,
                bytes.fromhex(old),
                bytes(a.buf),
                "SHOOT: no manual level refresh in ONE / APP",
            )
        )
