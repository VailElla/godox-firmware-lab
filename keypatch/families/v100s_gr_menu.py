"""Full-size settings rows for all V100 mounts with the Gr overlay enabled.

The status bar has no custom children. The first row reuses the previous
three badge pointers (+4..+0f), the second the gap after AR_OFF_TITLE
(+34..+3f). Native group controls start at +40.
"""

from .v100_menu import MENU

MODE = 0x04
LED = 0x34


def rows(touch, led):
    if touch:
        yield MODE, "M", 0xE3C0, "Flash mode", "本机闪光"
    if led:
        yield LED, "L", 0x04B8, "LED flash", "造型灯闪光"


def append(a, ext, touch, led):
    """Use the native row creator and focus group. r4 = UI, r5 = extension."""
    for slot, icon, color, _, _ in rows(touch, led):
        off = ext.menu_cont_off
        a.ldr_w_i(0, 4, off)
        a.movw(1, ext.menu_row_w)
        a.movs_i(2, ext.menu_row_h)
        a.bl_abs(ext.menu_create_row_va)
        for src, dest in ((off - 0x14, slot), (off - 8, slot + 4), (off - 4, slot + 8)):
            a.ldr_w_i(0, 4, src)
            a.str_i(0, 5, dest)
        a.ldr_lit(1, MENU if slot == MODE else ext.menu_font)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.ldr_w_i(0, 4, off - 0x10)
        a.movw(1, color)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_bg_color)
        a.ldr_w_i(6, 4, off - 0x0C)
        a.mov(0, 6)
        a.ldr_lit(1, ext.ui_font)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_font)
        a.mov(0, 6)
        a.movw(1, 0xFFFF)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_color)
        a.mov(0, 6)
        a.adr_str(1, icon)
        a.bl_abs(ext.lv_set_text)


def refresh(a, ext, touch, led, menu_text):
    """Refresh in place, including after an in-menu language change."""
    for slot, icon, _, en, cn in rows(touch, led):
        tag = "v100_gr_" + icon
        for field in (4, 8):
            a.ldr_i(5, 4, slot + field)
            a.cmp_i(5, 0)
            a.bcond_w("eq", tag + "_done")
            a.mov(0, 5)
            a.bl_abs(ext.lv_is_valid)
            a.cmp_i(0, 0)
            a.bcond_w("eq", tag + "_done")
            if field == 4:
                a.mov(0, 5)
                menu_text(en, cn, tag + "_title")
        if slot == MODE:
            a.ldr_lit(0, ext.mode_byte_ram)
            a.ldrb_i(0, 0, 0)
            a.and_i(0, 0, 3)
            a.cmp_i(0, 0)
            a.bcond("eq", tag + "_ttl")
            a.cmp_i(0, 1)
            a.bcond("eq", tag + "_manual")
            a.mov(0, 5)
            menu_text("RPT", "频闪", tag + "_rpt_text")
            a.b(tag + "_white")
            a.label(tag + "_ttl")
            a.mov(0, 5)
            a.adr_str(1, "TTL")
            a.bl_abs(ext.lv_set_text)
            a.b(tag + "_white")
            a.label(tag + "_manual")
            a.mov(0, 5)
            menu_text("M", "手动", tag + "_m_text")
            a.label(tag + "_white")
            a.movw(1, 0xFFFF)
        else:
            a.ldrb_i(0, 4, 1)
            a.cbz(0, tag + "_off")
            a.mov(0, 5)
            menu_text("ON", "开", tag + "_on_txt")
            a.movw(1, 0x07E0)
            a.b(tag + "_color")
            a.label(tag + "_off")
            a.mov(0, 5)
            menu_text("OFF", "关", tag + "_off_txt")
            a.movw(1, 0x8410)
            a.label(tag + "_color")
        a.mov(0, 5)
        a.movs_i(2, 0)
        a.bl_abs(ext.lv_text_color)
        a.label(tag + "_done")


def click(a, ext, touch, led):
    """r4 = selected native row, r0 = extension. Never change a group here."""
    for slot, icon, _, _, _ in rows(touch, led):
        skip = "v100_gr_skip_" + icon
        a.ldr_i(1, 0, slot)
        a.cmp_r(4, 1)
        a.bcond("ne", skip)
        if slot == MODE:
            a.ldr_lit(2, ext.mode_byte_ram)
            a.ldrb_i(0, 2, 0)
            a.and_i(1, 0, 3)
            a.bic_i(0, 0, 3)
            a.adds_i3(1, 1, 1)
            a.cmp_i(1, 3)
            a.bcond("lo", "v100_gr_set_mode")
            a.movs_i(1, 0)
            a.label("v100_gr_set_mode")
            a.orrs(0, 1)
            a.strb_i(0, 2, 0)
            a.ldr_lit(2, ext.save_flag_addr)
            a.movs_i(1, 1)
            a.strb_i(1, 2, 0)
        else:
            a.ldrb_i(1, 0, 1)
            a.eor_i(1, 1, 1)
            a.strb_i(1, 0, 1)
            a.movs_i(1, 0)
            a.strb_i(1, 0, 2)
        a.bl("upd_menu_rows")
        a.pop_w(0x81F0)
        a.label(skip)
