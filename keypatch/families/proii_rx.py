"""Independent reception preference for the four TTL Pro II boards.

Store a single marked value in the unused byte after KEY. Stock records,
partial writes, erased records and reset all choose automatic reception.
The fifth byte after the telemetry base is free on the studio boards.
"""

STANDARD = 0xA5
OFFSET = 5


def filter_extensions(a, state):
    # The transmitter has already sent the compatibility B9. Only E0..E5
    # reach here. Keep group, packet, B9 profile and energy registers intact.
    a.ldrb_i(4, 4, OFFSET)
    a.cmp_i(4, STANDARD)
    a.bcc16("eq", "nttl_pop_exit")
    a.ldr_lit(4, state)


def restore(a, page, offset, temp, pointer, state):
    a.ldrb_i(temp, page, offset)
    a.cmp_i(temp, STANDARD)
    a.bcc16("eq", "rx_valid")
    a.movs(temp, 0)
    a.label("rx_valid")
    a.ldr_lit(pointer, state)
    a.strb_i(temp, pointer, OFFSET)


def toggle(a, state):
    a.ldr_lit(2, state)
    a.ldrb_i(3, 2, OFFSET)
    a.eor_i(3, 3, STANDARD)
    a.strb_i(3, 2, OFFSET)


# AD300/400/600 Pro II can reuse the dedicated row-pointer area of the
# manual-only board. The on-device arrays hold exactly sixteen entries.
ROW = 0x2001FF50
EEPROM = 0x1B


def focus_sites(ext):
    # The create function uses r5 as the base on the two larger screens.
    # The task uses r4 on all three. Preserve the native scroll and blink.
    small = ext.mtask_chk_kind == "ad300"
    reg = 4 if small else 5
    yield ext.mc_bclr_va + 12, reg, f"rx_select_{reg}"
    yield ext.mc_bclr_va + 38, reg, f"rx_select_{reg}"
    yield ext.mc_bclr_va + 0xDC, reg, f"rx_select_{reg}"  # offscreen scroll
    yield ext.mtask_bclr_va + 10, 4, "rx_clear"
    yield ext.mtask_bclr_va + (28 if small else 44), 4, "rx_select_4"


def row_address(reg):
    return bytes([reg, 0xEB, 0x80, 0])  # add.w r0, rN, r0, lsl #2


def focus(a, ext):
    a.label("rx_clear")
    a.push([0, 1, 2, 3, 4], lr=True)
    a.ldr_lit(0, ROW)
    a.ldr_i(0, 0, 0)
    a.cmp_i(0, 0)
    a.bcc16("eq", "rx_cleared")
    a.movs(1, 0)
    a.movs(2, 0)
    a.bl(ext.style_b_opa_va)
    a.label("rx_cleared")
    a.pop([0, 1, 2, 3, 4], lr=True)
    for reg in sorted({reg for _, reg, _ in focus_sites(ext)}):
        a.label(f"rx_select_{reg}")
        a.cmp_i(0, 16)
        a.bcc16("hs", "rx_last")
        a.raw(row_address(reg))
        a.bx_lr()
    a.label("rx_last")
    a.ldr_lit(0, ROW - 8)  # the next instruction reads [r0,#8]
    a.bx_lr()


def refresh(a, spec, state):
    a.label("rx_refresh")
    a.ldr_lit(0, ROW)
    a.ldr_i(0, 0, 8)
    a.cmp_i(0, 0)
    a.bcc16("ne", "rx_value")
    a.bx_lr()
    a.label("rx_value")
    a.ldr_lit(1, spec.settings_addr)
    a.ldrb_i(1, 1, 12)
    a.ldr_lit(2, state)
    a.ldrb_i(2, 2, OFFSET)
    a.cmp_i(2, STANDARD)
    a.bcc16("eq", "rx_standard")
    a.cmp_i(1, 0)
    a.bcc16("ne", "rx_auto_en")
    a.adr(1, "rx_auto")
    a.b16("rx_show")
    a.label("rx_auto_en")
    a.adr(1, "rx_auto_short")
    a.b16("rx_show")
    a.label("rx_standard")
    a.cmp_i(1, 0)
    a.bcc16("ne", "rx_standard_en")
    a.adr(1, "rx_std")
    a.b16("rx_show")
    a.label("rx_standard_en")
    a.adr(1, "rx_std_short")
    a.label("rx_show")
    a.b(spec.ext.lv_label_set_text_va)
    a.cstr("rx_auto", "自动")
    a.cstr("rx_auto_short", "Auto")
    a.cstr("rx_std", "标准")
    a.cstr("rx_std_short", "Std")
