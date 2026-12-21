"""X3 368 × 448 selector, native power range and explicit controller choices."""

from __future__ import annotations

import hashlib
import struct

import ext_8192
from families import x3_family as x3
from families import x3_detail_code as detail_light
from families import x3_zoom_code as zoom
from families import x3_group_code as grid
from families import x3_meter_code as meter
from families import x3_power_code as power


BASE = 0x080F2800
GROUPS = (0, 1, 2, 3, 4, 5, 7, 8, 9)
NAMES = "ABCDEF123"
POWER = power.ENTRIES
GRID = grid.ENTRIES
RETIRED = (6, 10, 11, 12, 13, 14, 15)


def _branch(site, target, link=False):
    a = x3._Asm(site)
    (a.bl if link else a.b_w)(target)
    return a.build()


def _board(spec, limit, od, sender, restricted, extended):
    import x3_preset

    cfg = x3_preset._X3_PRESET_MODELS[spec.device_id]
    # Keep in sync with Board in devices/x3s/controls/controls.h.
    words = (
        spec.grp_ram, spec.save_shadow_ram, spec.min_power_ram, spec.step_mode_ram,
        spec.dec_mode_ram, spec.save_flag_ram, spec.ui_busy_ram, limit, int(od),
        3 if spec.device_id == "x3n" else 5,
        spec.obj_card_fn | 1, spec.lbl_create_fn | 1, spec.lv_label_set_text | 1,
        spec.lv_obj_set_bg_color | 1, spec.lv_obj_set_bg_opa | 1,
        spec.lv_obj_set_radius | 1, spec.lv_obj_add_event_cb | 1,
        spec.lv_obj_add_flag | 1, spec.topbar_reflow_align_fn | 1, spec.font_en_addr,
        spec.lv_roller_get_selected | 1, spec.lv_roller_set_selected | 1,
        POWER["x3p_enforce"] | 1, restricted, extended,
        cfg["lv_group_add_obj"] | 1, cfg["enc_grp_ptr"],
        spec.lv_obj_set_style_text_font | 1, spec.font_big45_addr,
        sender, (spec.lv_label_set_text + 0x188C) | 1, spec.lv_obj_set_border_width | 1,
    )
    return struct.pack("<32I", *words)


def _glue(spec, limit, od, sender):
    detail = detail_light if sender in (0x080EE0B6, 0x080EE0D4) else zoom
    for code in (grid, power, meter, detail):
        if hashlib.sha256(code.CODE).hexdigest() != code.SHA256:
            raise ValueError("X3 controls data changed")
    if not (grid.START == BASE + 128 and power.START == 0x080EE600
            and power.START + len(power.CODE) <= 0x080EEE00):
        raise ValueError("X3 controls overlap")
    a = x3._Asm(grid.START)
    a.emit(grid.CODE)
    a.label("options")
    a.push(0x08, lr=True)
    a.mov(0, 4)
    a.bl(POWER["x3p_options"])
    a.mov(1, 0)
    a.mov(0, 4)
    a.movs(2, 0)
    a.pop(0x08, pc=True)

    # Native framebuffer, wheel and group arrays are addressed by the
    # original group number. Only placement is compacted.
    a.label("palette")
    a.movs(0, 114); a.str_sp(0, 0)
    a.movs(0, 54); a.str_sp(0, 4)
    a.movw(3, 382); a.movs(2, 4); a.movs(1, 1); a.ldr_sp(0, 20)
    a.b_w(0x08005424)
    a.label("footer")
    a.ldr_sp(0, 20)
    a.bl(GRID["x3g_footer"])
    a.add_sp(36)
    a.emit(bytes.fromhex("bde8f08f"))
    for key, dest in (("restore", 0x20000069), ("reset", 0x2000006F)):
        a.label(key)
        a.push(0x1F, lr=True)
        x3._emit_addr(a, 1, dest)
        a.strb_imm(0, 1, 0)
        a.bl(POWER["x3p_" + key])
        a.pop(0x1F, pc=True)

    # The firmware has two writers: delayed comparison and full pack.
    # Skip the retired positions in both. Their old data survives upgrades,
    # and the two independent markers cannot trigger a perpetual dirty loop.
    for reg in (3, 4):
        a.label(f"advance{reg}")
        if reg == 3:
            a.adds_imm(reg, reg, 1)
        a.cmp_imm(reg, 6)
        a.bne(f"next{reg}")
        a.adds_imm(reg, reg, 1)
        a.label(f"next{reg}")
        a.cmp_imm(reg, 10)
        a.bx_lr()

    a.label("advance_focus")
    a.adds_imm(4, 4, 1); a.b_w("advance4")
    a.label("detail")
    a.ldr_sp(0, 0x84)
    a.mov(1, 5)
    a.bl(detail.ENTRIES["x3d_cards"])
    a.add_sp(0x8C)
    a.emit(bytes.fromhex("bde8f08f"))
    a.label("queue")
    a.bl(detail.ENTRIES["x3d_tick"])
    a.emit(bytes.fromhex("bde8f09f"))
    a.label("detail_focus")
    a.push(0x10, lr=True)
    a.mov(0, 6)
    a.bl(detail.ENTRIES["x3d_focus"])
    a.mov(0, 7)
    a.bl(spec.lv_label_set_text + 0x1A3E)
    a.pop(0x10, pc=True)

    a.label("permit")
    if spec.device_id == "x3n":
        # A saved D/E TTL row can outlive a change of protocol. Do not
        # emit the N shoe's placeholder B9=0 as a real exposure command.
        a.cmp_imm(0, 13)
        a.blo("checked_n")
        a.cmp_imm(0, 15)
        a.bhs("checked_n")
        a.cmp_imm(1, 0xB9)
        a.beq("guard_n")
        a.cmp_imm(1, 0xE5)
        a.beq("guard_n")
        a.cmp_imm(1, 0xB1)
        a.bne("checked_n")
        a.cmp_imm(2, 0)
        a.bne("checked_n")
        a.label("guard_n")
        a.push(0x1F, lr=True)
        a.bl(POWER["x3p_ttl_limit"])
        a.cmp_imm(0, 5)
        a.pop(0x1F)
        a.emit(bytes.fromhex("5df804eb"))
        a.beq("checked_n")
        a.movs(1, 0xBC)
        a.movs(2, 255)
        a.b_w("send")
        a.label("checked_n")
    a.cmp_imm(1, 0xBC)
    a.beq("manual")
    for code in (0xB3, 0xB4, 0xB9, 0xE5):
        a.cmp_imm(1, code)
        a.beq("meter")
    a.b_w("send")
    a.label("meter")
    a.push(0x1F, lr=True)
    a.mov(3, 14)
    a.bl(meter.ENTRIES["x3m_observe"])
    a.b_w("restore_args")
    a.label("manual")
    a.push(0x1F, lr=True)
    a.bl(POWER["x3p_filter"])
    a.str_sp(0, 8)
    a.label("restore_args")
    a.pop(0x1F)
    a.emit(bytes.fromhex("5df804eb"))  # ldr lr,[sp],#4
    a.label("send")
    a.b_w(sender)

    # Keep both normal D5 19 transmissions and the preloaded HSS path.
    # The conversion cache is committed after the last radio operation.
    fire = spec.hotshoe_fire
    short = spec.device_id == "x3o"
    a.label("cancel")
    a.bl(meter.ENTRIES["x3m_cancel"])
    a.emit(bytes.fromhex("bde8f081"))
    a.label("preloaded")
    a.strb_imm(5, 6, 0)
    a.b_w("commit")
    a.label("first")
    a.ldrb(0, 4, {"x3o": 13, "x3c": 15}.get(spec.device_id, 14))
    a.cmp_imm(0, 0)
    a.beq_far(fire + (0xEE if short else 0xF0))
    a.label("commit")
    a.bl(meter.ENTRIES["x3m_done"])
    a.emit(bytes.fromhex("bde8f081"))
    a.label("last")
    a.push(0x10, lr=True)
    a.bl(spec.send_short)
    a.bl(meter.ENTRIES["x3m_done"])
    a.pop(0x10, pc=True)
    a.label("take")
    a.mov(0, 1)
    a.b_w(meter.ENTRIES["x3m_take"])
    a.label("membership")
    a.push(0x10, lr=True)
    a.mov(0, 4)
    a.bl(meter.ENTRIES["x3m_membership"])
    x3._emit_addr(a, 5, spec.grp_ram)
    a.movs(1, 6)
    a.muls(1, 4)
    a.adds_reg(0, 5, 1)
    a.ldrb(0, 0, 3)
    x3._emit_addr(a, 5, 0x20041AD8 + {"x3o": -4, "x3c": 4}.get(spec.device_id, 0))
    a.pop(0x10, pc=True)

    if spec.device_id == "x3n":
        a.label("ttl_select")
        a.push(0x1F, lr=True)
        a.bl(POWER["x3p_ttl_limit"])
        a.ldr_sp(1, 4)
        a.cmp_reg(1, 0)
        a.pop(0x1F)
        a.emit(bytes.fromhex("5df804eb"))
        a.bhs_far(0x0800BA10)
        a.b_w(0x0800B9BE)

    a.label("all_inc")
    a.push(0x1F, lr=True)
    a.ldrb(1, 1, 1)
    a.mov(4, 1)
    a.bl(POWER["x3p_top"])
    a.cmp_reg(4, 0)
    a.str_sp(4, 4)
    a.pop(0x1F)
    a.emit(bytes.fromhex("5df804eb"))
    a.bne_far(spec.all_inc_chk + 0x48)
    a.b_w(spec.all_inc_chk + 4)
    a.label("all_step")
    a.push(0x70, lr=True)
    a.mov(4, 2)
    a.bl(POWER["x3p_step"])
    a.strb_imm(0, 4, 1)
    a.mov(5, 0)
    a.bl(POWER["x3p_top"])
    a.cmp_reg(5, 0)
    a.bne("more")
    a.movs(0, 0)
    a.pop(0x70, pc=True)
    a.label("more")
    a.movs(0, 1)
    a.pop(0x70, pc=True)
    a.cstr("native", ext_8192.x3_minpwr_roller_opts(3))
    a.cstr("limits", ext_8192.x3_minpwr_roller_opts(limit // 10 - 6))
    a.align(4)
    board = _board(spec, limit, od, sender, a.labels["native"], a.labels["limits"])
    blob = board + a.build()
    if BASE + len(blob) > 0x080F3000:
        raise ValueError("X3 selector exceeds its reservation")
    return blob, a.labels


def _regions(spec, image, installed):
    minimum, level = x3.detect_power_range_from_image(spec, image)
    stops, limit, _ = ext_8192.X3_MIN_POWER_STOPS[minimum]
    od = level != "off"
    if installed:
        sender, = struct.unpack_from("<I", image, BASE + 116 - spec.base)
    else:
        sender = x3._decode_bw(spec, image, spec.send_prop)
    if sender not in (0x080EE064, 0x080EE080, 0x080EE0B6, 0x080EE0D4):
        raise ValueError("X3 sender layout changed")
    builder = ext_8192.build_x3_ext_ui_8192 if stops > 4 else x3.build_ext_ui_injection
    base = builder(spec, overdrive_en=od, min_stops=stops)[1]
    overlay, hook = _glue(spec, limit, od, sender)
    direct = image[0x080ED000 - spec.base:0x080ED002 - spec.base] in (b"BT", b"CT")
    short = spec.device_id == "x3o"
    hss = {"x3c": 15, "x3o": 13}.get(spec.device_id, 14)
    params = struct.pack(
        "<8I", spec.save_shadow_ram + 0x6F if direct else 0, 0x200000A0 + hss,
        0x2000030C if short else 0x20000310, 0x08013200, 0x08013600, 0, 0, 0,
    )
    control = params + meter.CODE
    if meter.START != 0x080F3A20 or len(control) > 0x600:
        raise ValueError("X3 meter size changed")
    yield 0x080F3A00, b"\xff" * len(control), control, "X3 main flash measurement"
    fire = spec.hotshoe_fire
    site = fire + (0xD8 if short else 0xDE)
    prev = "3570bae7" if short else "3570b7e7"
    yield site, bytes.fromhex(prev), _branch(site, hook["preloaded"]), "X3 HSS completion"
    yield fire + 0x52, bytes.fromhex("bde8f081"), _branch(fire + 0x52, hook["cancel"]), "X3 cancel"
    site = fire + (0xE8 if short else 0xEA)
    prev = {"x3c": "e07b0028b0d1", "x3o": "607b0028b1d1"}.get(spec.device_id, "a07b0028b0d1")
    yield site, bytes.fromhex(prev), _branch(site, hook["first"]) + b"\x00\xbf", "X3 HSS main"
    site = fire + (0xFA if short else 0xFC)
    yield site, _branch(site, spec.send_short), _branch(site, hook["last"]), "X3 normal main"
    site = fire + 0x278A
    yield site, bytes.fromhex("0f4830f81100"), _branch(site, hook["take"], True) + b"\x00\xbf", "X3 meter lookup"
    yield 0x080051DC, bytes.fromhex("c0781f4d"), _branch(0x080051DC, hook["membership"], True), "X3 membership"
    yield BASE, b"\xff" * len(overlay), overlay, "X3 nine-group controls"
    yield power.START, b"\xff" * len(power.CODE), power.CODE, "X3 controller limits"
    for loc, old, target, link in (
        (spec.power_step, "power_step", POWER["x3p_step"], False),
        (spec.bar_max, "bar_max", POWER["x3p_max"], False),
        (spec.bar_pos, "bar_pos", POWER["x3p_position"], False),
        (spec.slider_val2pwr, "slider_val2pwr", POWER["x3p_slider"], False),
        (spec.min_power_cb, "min_power_cb", POWER["x3p_minimum"], False),
        (spec.minpwr_opts_hook, "minpwr_opts", hook["options"], True),
        (spec.minpwr_sel_bl, "minpwr_initsel", POWER["x3p_init_selection"], True),
        (spec.all_inc_chk, "all_inc_chk", hook["all_inc"], False),
        (spec.all_step_top1 + 4, "step_and_chk_fe", hook["all_step"], True),
        (spec.all_step_top2 + 4, "step_and_chk_fe", hook["all_step"], True),
        (spec.calc_all_headroom, "calc_all_headroom", POWER["x3p_room"], False),
    ):
        if loc:
            yield loc, _branch(loc, base["hook_" + old], link), _branch(loc, target, link), old
    loc = spec.send_prop
    yield loc, _branch(loc, sender), _branch(loc, hook["permit"]), "X3 manual output"
    small = spec.device_id in ("x3c", "x3o")
    shift = 4 if small else 0
    for loc, prev, label in (
        (spec.reset_settings + 0xB4, "1e490870", "reset"),
        (spec.boot_clamp_pop - 4, "25490870", "restore"),
        (0x08006A42 - shift, "e4b2102c", "advance4"),
        (0x08006D1E - shift, "5b1cdbb2", "advance3"),
    ):
        yield loc, bytes.fromhex(prev), _branch(loc, hook[label], True), label
    # The delayed writer branches over an unrelated jump before advance4.
    yield 0x08006D22 - shift, bytes.fromhex("102b"), bytes.fromhex("0a2b"), "X3 pack"

    focus = 0x08022A12 + {"x3c": 0x118, "x3o": -0x44, "x3l": 0x54}.get(spec.device_id, 0)
    yield focus, bytes.fromhex("641ce4b2102c"), (
        _branch(focus, hook["advance_focus"], True) + bytes.fromhex("0a2c")), "X3 dial order"
    import x3_preset
    add = x3_preset._X3_PRESET_MODELS[spec.device_id]["lv_group_add_obj"]
    focus += 16
    yield focus, _branch(focus, add, True), _branch(focus, GRID["x3g_focus"], True), "X3 dial switches"

    # Detail cards use the 56px left below the existing modelling-light row.
    # No queue entries are created by page construction or focus changes.
    detail_at = 0x0800E0C6 + {"x3c": 96, "x3o": -52, "x3l": 72}.get(spec.device_id, 0)
    yield detail_at, bytes.fromhex("23b0bde8f08f"), (
        _branch(detail_at, hook["detail"]) + b"\x00\xbf"), "X3 detail footer"
    frame = x3_preset._X3_PRESET_MODELS[spec.device_id]["rf_diff_sync"] + 0x4CA
    yield frame, bytes.fromhex("bde8f09f"), _branch(frame, hook["queue"]), "X3 idle lighting queue"
    extra = focus - 0x58
    prev = b"\x38\x46" + _branch(extra + 2, spec.lv_label_set_text + 0x1A3E, True)
    yield extra, prev, _branch(extra, hook["detail_focus"], True) + b"\x00\xbf", "X3 detail focus"
    led = sender in (0x080EE0B6, 0x080EE0D4)
    detail = detail_light if led else zoom
    params = struct.pack(
        "<8I", (spec.lv_label_set_text - 0xD40) | 1, (spec.lv_label_set_text - 0xD08) | 1,
        spec.send_prop | 1, 0x2000030C if short else 0x20000310, spec.prearm_flag_ram,
        0x200003E0 if short else 0x200003E4, int(led), 0,
    )
    blob = params + detail.CODE
    if spec.has_batt_num or detail.START != 0x080F5120 or len(blob) > 0x900:
        raise ValueError("X3 detail overlaps hardware bindings")
    yield 0x080F5100, b"\xff" * len(blob), blob, "X3 zoom and continuous CCT controls"
    if spec.device_id == "x3n":
        yield 0x0800B9BA, bytes.fromhex("052928d2"), (
            _branch(0x0800B9BA, hook["ttl_select"])), "X3 N protocol-specific TTL selection"
    yield 0x0800528C, bytes.fromhex("4ff08008"), bytes.fromhex("4ff06708"), "X3 tile height"
    yield 0x0800539E, bytes.fromhex("6023"), bytes.fromhex("5423"), "X3 colour line"
    place = 0x080052BA
    old = bytes.fromhex("b4fbf9f101ebc10202ebc113b4fbf9f109fb114101eb8102c2ebc1123033121d0121")
    old += _branch(place + len(old), spec.topbar_reflow_align_fn, True)
    a = x3._Asm(place)
    a.mov(1, 4)
    a.bl(GRID["x3g_place"])
    a.b_w(place + len(old))
    yield place, old, a.build().ljust(len(old), b"\x00"), "X3 A-F, 1-3 grid"

    yield 0x08005414, bytes.fromhex("ed20cde9"), _branch(0x08005414, hook["palette"]), "X3 palette"
    for at, reg, current, dest in (
        (0x08005522, 10, 894, 455),
        (0x08005526, 11, 891, 452),
    ):
        prev, replacement = x3._Asm(at), x3._Asm(at)
        prev.movw(reg, current)
        replacement.movw(reg, dest)
        yield at, prev.build(), replacement.build(), "X3 TTL hint"
    for at in (0x080055BE - shift, 0x08005636 - shift,
               0x0800577A - shift // 2, 0x080057F6 - shift // 2):
        a = x3._Asm(at)
        a.movw(3, 489)
        yield at, bytes.fromhex("4ff46873"), a.build(), "X3 manual hint"
    for at, start in ((0x080056F4, "F"), (0x08005888 - shift, "D")):
        groups = "F/1-3" if start == "F" else "D-F/1-3"
        for offset, before, after in (
            (0, f"{start}~9组仅用于M模式", f"{groups} 仅 M 模式"),
            (48, f"GR {start}-9 for M mode only", f"{groups} M only"),
        ):
            if spec.device_id == "x3n" and start == "D":
                after = "D/E LIN  F/1-3 M" if offset else "D/E 线性 F/1-3 M"
            if len(after.encode()) > len(before.encode()):
                raise ValueError("X3 mode hint too long")
            yield at + offset, before.encode(), after.encode().ljust(len(before.encode()), b"\0"), "X3 manual groups"
    tail = 0x08005880 - shift // 2
    yield tail, bytes.fromhex("09b0bde8f08f"), _branch(tail, hook["footer"]) + b"\x00\xbf", "X3 footer"


def _edit(spec, image, log=None):
    installed = log is None
    data = bytearray(image)
    for va, before, after, name in _regions(spec, image, installed):
        expected, patch = (after, before) if installed else (before, after)
        start = va - spec.base
        if (len(before) != len(after) or start < 0 or
                data[start:start + len(expected)] != expected):
            raise ValueError(f"{spec.device_id} {name} at {va:#x} did not match")
        data[start:start + len(patch)] = patch
        if not installed:
            log.append({"addr": va, "offset": start, "before": before.hex(),
                        "after": after.hex(), "desc": name})
    return bytes(data)


def apply(spec, image, log):
    return _edit(spec, image, log), log


def previous(spec, image):
    return _edit(spec, image)
