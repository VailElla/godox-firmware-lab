"""X3 and X3 Pro camera-side All-Shoot preparation.

B3 (N) and B8 may already have requested a snapshot. Consume that request
once, whether the following main-frame handler is B6 or BA. The stock
routine owns A..E and Multi. The extension visits configured F and numeric
records (1..3 on X3, 0..9 on Pro), using the same A9 driver and delays as the rest of preparation.
"""

from __future__ import annotations

from native_ttl_rx import t16_b, t16_bl
from trigger_native_ttl import _T1Asm as Asm

# End of the button-code page (after its reserved region), and the last
# 512 bytes of the Pro patch area before LED programs.
X3 = 0x080EEE00
PRO = 0x081CFE00
SIZE = 0x200
F = 0x08000000

# Native full snapshot, early prep call(s), main call, N exclusion.
_S = (0xBE0C, (0x13304, 0x1350E), 0x13454, 0x1343C)
SITES = {
    "x3s": _S,
    "x3n": _S,
    "x3f": _S,
    "x3c": (0xBDDC, (0x133D0, 0x1363A), 0x13524, 0x1350C),
    "x3o": (0xBDDC, (0x13288, 0x134D4), 0x133DC, 0x133C4),
    "x3l": (0xBE54, (0x13358, 0x13562), 0x134A8, 0x13490),
    "x3pros": (0x2D930, (0x262FC,), 0x268D2, 0x2638E),
    "x3pro": (0x2D8B0, (0x26350,), 0x26938, 0x263E2),
    "x3pron": (0x2D868, (0x26310,), 0x26900, 0x26390),
    "x3prof": (0x2D8CC, (0x262F4,), 0x268E4, 0x26386),
    "x3proo": (0x2D874, (0x26326,), 0x26900, 0x263BC),
}


def _config(spec):
    d = spec.device_id
    if d.startswith("x3pro"):
        import x3pro_native_ttl as ttl

        t = ttl.get_spec(d)
        return (
            PRO,
            t.glob_flags_ram - 0x33,
            t.glob_flags_ram,
            t.g_groups,
            t.send_prop_fn,
            t.delay_us_tim_fn,
            t.g_sys_cfg + 11,
        )
    if d == "x3c":
        from x3c_canon_ttl import MAIN_DELAY_US_FN as delay
    else:
        from x3_brand_ttl import X3_BRAND_SPECS

        delay = X3_BRAND_SPECS[d]["main"]["delay_us_fn"]
    return X3, 0x20000059, 0x20000034, spec.grp_ram, spec.send_prop, delay, 0


def _clock(d):
    # Pro HAL tick and X3 LVGL tick, incremented by the original timer
    # handlers. Only read the counters, never alter either interrupt.
    if d.startswith("x3pro"):
        return 0x20002064 if d == "x3prof" else 0x2000206C
    return 0x2000030C if d == "x3o" else 0x20000310


def _snapshot(spec):
    base, shoot, flags, groups, send, delay, cct = _config(spec)
    stride = 10 if base == PRO else 6
    # Last two words of the volatile telemetry area, never in a preset.
    # A canceled release must not suppress a subsequent photographer's
    # setup. Consume once, expire after 250 ms and clear on ONE / APP.
    pending = 0x20182838 if base == PRO else 0x2005FC78
    tag = 0x47525031
    a = Asm(base)
    a.label("main")
    a.movs(0, 0)
    a.b("check")
    a.label("early")
    a.ldr_lit(0, tag)
    a.label("check")
    a.push(0x1F8)
    a.ldr_lit(2, pending)
    a.ldr_imm(4, 2)
    a.movs(3, 0)
    a.str_imm(3, 2)
    a.ldr_lit(1, shoot)
    a.ldrb_imm(1, 1)
    a.cmp_imm(1, 1)
    a.bcc("bne", "done")
    a.ldr_lit(1, _clock(spec.device_id))
    a.ldr_imm(1, 1)
    a.cmp_imm(0, 0)
    a.bcc("beq", "consume")
    a.str_imm(0, 2)
    a.str_imm(1, 2, 1)
    a.b("refresh")
    a.label("consume")
    a.ldr_lit(3, tag)
    a.cmp_reg(4, 3)
    a.bcc("bne", "refresh")
    a.ldr_imm(3, 2, 1)
    a.subs_reg(1, 1, 3)
    a.cmp_imm(1, 250)
    a.bcc("blo", "done")
    a.label("refresh")
    a.bl(F + SITES[spec.device_id][0])
    a.ldr_lit(0, flags)
    a.ldrb_imm(0, 0)
    a.cmp_imm(0, 128)
    a.bcc("bhs", "done")  # Multi is a five-bit mask

    def prop(cmd, value):
        a.mov(0, 4)
        a.movs(1, cmd)
        if value is not None:
            a.movs(2, value)
        a.bl(send)
        a.movs(0, 200)
        a.bl(delay)

    a.ldr_lit(5, groups + 5 * stride)
    a.movs(4, 15)
    a.label("group")
    a.ldrb_imm(0, 5, 3)
    a.cmp_imm(0, 128)
    a.bcc("blo", "next")  # hidden, not owned by this controller
    a.cmp_imm(0, 192)
    a.bcc("blo", "off")
    a.ldrb_imm(0, 5)
    a.cmp_imm(0, 0)
    a.bcc("bne", "next")  # no meter slot for a TTL value
    if cct:
        a.ldr_lit(0, cct)
        a.ldrb_imm(0, 0)
        a.cmp_imm(0, 1)
        a.bcc("bne", "manual")
        a.ldrb_imm(2, 5, 9)
        prop(0xC3, None)
        a.label("manual")
    a.ldrb_imm(6, 5, 1)
    a.b("level")
    a.label("off")
    a.movs(6, 255)
    a.label("level")
    prop(0xB1, 1)
    a.mov(2, 6)
    prop(0xBC, None)
    a.label("next")
    a.adds_imm8(5, stride)
    a.adds_imm8(4, 1)
    a.cmp_imm(4, 16)
    a.bcc("bne", "digits")
    if base == X3:
        # The compact panel retains native address 1 immediately after F.
        # Do not rely on the retired addresses already having been cleared.
        a.adds_imm8(5, stride)
        a.movs(4, 1)
    else:
        a.movs(4, 0)
    a.label("digits")
    a.cmp_imm(4, 4 if base == X3 else 10)
    a.bcc("blo", "group")
    a.label("done")
    a.pop(0x1F8)
    code, labels = a.finish()
    if len(code) > SIZE:
        raise ValueError("All-Shoot slot exceeded")
    return code.ljust(SIZE, b"\xff"), labels


def regions(spec):
    code, labels = _snapshot(spec)
    pro = labels["main"] == PRO
    stock, early, main, gate = SITES[spec.device_id]
    desc = "All-Shoot / standard + Direct EV / configured groups"
    result = [(labels["main"], b"\xff" * SIZE, code, desc)]
    for site in (*early, main):
        label = "main" if site == main else "early"
        result.append(
            (F + site, t16_bl(F + site, F + stock), t16_bl(F + site, labels[label]), desc)
        )
    # Route B6 to the shared mode check even after a canceled B3 and a
    # menu change. N can also receive B6 without an earlier B3.
    result.append((F + gate, bytes([4 if pro else 12, 0xD0]), t16_b(F + gate, F + main), desc))
    return result
