# -*- coding: utf-8 -*-
"""X3 P1–P4 lighting presets for A–F and 1–3.

Two 2 KiB areas at 0x080F6000 and 0x080F6800 contain alternating generations.
Each writes four 84-byte scenes and a 16-byte footer. The settings and IAP
areas start at 0x080F7800 and 0x080F7000 respectively and are never erased
here. Version 3 does not import the old eight-slot format or its global
device settings. See devices/x3s/controls/scenes.c for the on-device ABI.
"""
from __future__ import annotations

import base64
import hashlib
import struct
import zlib

PRESET_INJ_BASE = 0x080F4000
PRESET_INJ_SIZE = 0x1000
PRESET_FONT_BASE = 0x080F0000
PRESET_FONT_SIZE = 0x0780       # 1,920 B (0x080F0000..0x080F077F 全 6 款原生全 0xFF 空白)
PRESET_SECTOR_A = 0x080F6000
PRESET_SECTOR_B = 0x080F6800
PRESET_STATE_RAM = 0x2005FD00   # 128 B 零冲突高区 SRAM (0x2005FD00..0x2005FD7F，严格位于 lv_mem 之上、384KB 之下)
# Layout inside PRESET_STATE_RAM:
#   +0x00: selected_slot (u8)     +0x01: valid_mask (u8)     +0x02: from_drawer (u8)
#   +0x04: btn_load (u32)         +0x08: btn_del (u32)
#   +0x0C..+0x18: slot_btns[0..3] +0x2C: btn_save (u32)      +0x30: btn_back (u32)
#   +0x40..+0x4C: slot_lbls[0..3] +0x60: lbl_load (u32)      +0x64: lbl_save (u32)      +0x68: lbl_del (u32)

PRESET_HDR_MAGIC = b"PR\x03\x04"
PRESET_SLOTS = 4
PRESET_RECORD_SIZE = 84
PRESET_PAGE_SIZE = 352

PRESET_STR_ICON = "PRE"
PRESET_STR_TILE_CN = "预设"
PRESET_STR_TILE_EN = "Preset"
PRESET_STR_LOAD_CN = "读取"
PRESET_STR_LOAD_EN = "Load"
PRESET_STR_SAVE_CN = "保存"
PRESET_STR_SAVE_EN = "Save"
PRESET_STR_DEL_CN = "删除"
PRESET_STR_DEL_EN = "Del"

# 7 个缺失的 4bpp 抗锯齿中文点阵（保/删/存/空/读/除/预，按码点升序，adv=26 oy=-2 对齐原版 font_cn）
_PRESET_CN_GLYPHS_ZLIB_B64 = (
    "eNqVlH9oW1UUx8/Lr9eXt3TPYVsXrYl/CsPkz7k/TEGQ9Z+miGBRMBlzMiaSNxADE5OMxe7OTlM3Jqsg"
    "L3MwpFqS6kQYLp2dDv9oyTb/EelIVqWibmmSNVleYnM9976XV/8R5qG9/fTc877v3HPOfbfC3sEBW/d3"
    "AHjbDz0r2CmzvwEE3d6Oo90BcG3Ym2xzBWDbdQtDqoW5aA9tNNpTkBHb8eQ3qBDRorjrS+HyRcjCZwP7"
    "qWE6BPbF4++sV+LxNyGAAZHIJywC0fGHL90wcCzvSyWjDMWO4kv1tRUI7C9OM7HYGuIPXNe+yBWMV/wL"
    "/c97BwaN85q2PbWddh2UZgFaoL9UDh/4xXkPndGEoyZnI8EWNMVyWLn0v5xT5pEywdZz+qG1zFsrr/3X"
    "477xhNNwCg2xHAPuDAUTYpk7XTWx/DlcYnnOQcKTklmejx91/7TBnOHjdU2fe2h4OkMbe20HXPtow/Hx"
    "BX4u5wtsnXjZ6i/I89ahQ3njb4z2TB+dmenOcDuDvb5vhXpuWxhLG7FBECo7CNr71A99PFTIXcVsePsT"
    "6BBKDB0dHCm5zZEtmXQzZyh09jiaBwl5r0PIpLHHlwdEsWGik9JVE20nzgaRjhzxDj5s667wfO3XrNSF"
    "YpCXwDpvXm7PGpbLy9XeLDDcOQ+PnkYEGKqo4Cydx42h0oespKWv4Mn1UzzUtf7prlPmY49sFRbNbb4B"
    "G+VCeYq/UWOnshX0gOix8r3eN9uzVGfKO4hDXDdDA2ywhYsW2rv+HkLshqeXjdRxEZL5kZBxgItWwJYC"
    "mtmd2gJVJ7QWNvhk9aCmgqty+EVwVyGgYiXmCyCXESWsSwHEPKItdx4ucx0V7F/DsolofxlYNHSbiNj1"
    "kzohxyBwGAs01lJYwFwNxO7CGmKkOz5Uuuoofo/JLL5Or7FCn4M9yhvHmNLO7KsfeQdwnm+ZiS9gVyVK"
    "ceIiOv6rkVwUhn/eQGdVqoP86zYcDw0/SFIDnrqBzpDahwMUvgmaWJfYKI2tSdVvH9tk2d1ta54rZ/aS"
    "Ipn0jlYjmL9UY5pQwBw1hWk6G2YzNAgcJxhJJqWqoNv8ZmRMLSjaji9B2qSroWmpFv4OtEOn5dv4eDIr"
    "VcHVYpo5VQPhLo4kXpPRKnhHSjQP9nMam+zZo+xY6bPmFLP7+Rl/ZXs3vi9NSImQdwFsdzAfXoQLw6vs"
    "K81QK41A0ei1uw2wjJ/tBNZ4if3sVvqzGm7dW4JYsD87caIzZSLY7rvLFvZnlyDp57hrfAkyCkemcBl6"
    "KPxpodgdMRGeWWYrQ0fliRzeCLEJgnYTxE1/ktbhAx0zfuW3p/GWTrGraF/8B/NsT4U="
)

# 全 6 款 X3 精确 ROM Flash 驱动、下拉面板、编码器焦点组与界面路由锚点（100% Capstone 实证）
_X3_PRESET_MODELS: dict[str, dict[str, int]] = {
    "x3c": {
        "flash_unlock": 0x080218E8, "flash_lock": 0x080217B0,
        "flash_sector_erase": 0x0802182C, "flash_write_bytes": 0x08021A30,
        "qp_lock_w": 0x08007D42, "qp_tail_bl": 0x08008242, "qp_set_cb": 0x08014AF8,
        "ret_main": 0x080345B4, "ret_multi": 0x0800FE78,
        "ui_screen_id": 0x200003E7, "ui_page_redraw_flag": 0x2000065C,
        "rf_diff_sync": 0x080089D0, "sync_2nd_bak": 0x200000AE, "glob_mod": 0x200003DF,
        "enc_hook": 0x08037B06, "enc_grp_ptr": 0x20000470,
        "lv_group_add_obj": 0x0802B584, "lv_group_focus_obj": 0x0802B670,
    },
    "x3s": {
        "flash_unlock": 0x080217D0, "flash_lock": 0x08021698,
        "flash_sector_erase": 0x08021714, "flash_write_bytes": 0x08021918,
        "qp_lock_w": 0x08007D72, "qp_tail_bl": 0x08008272, "qp_set_cb": 0x080149E0,
        "ret_main": 0x08034494, "ret_multi": 0x0800FE14,
        "ui_screen_id": 0x200003E7, "ui_page_redraw_flag": 0x2000065C,
        "rf_diff_sync": 0x08008A00, "sync_2nd_bak": 0x200000AD, "glob_mod": 0x200003DF,
        "enc_hook": 0x080379E6, "enc_grp_ptr": 0x20000470,
        "lv_group_add_obj": 0x0802B46C, "lv_group_focus_obj": 0x0802B558,
    },
    "x3n": {
        "flash_unlock": 0x080217D0, "flash_lock": 0x08021698,
        "flash_sector_erase": 0x08021714, "flash_write_bytes": 0x08021918,
        "qp_lock_w": 0x08007D72, "qp_tail_bl": 0x08008272, "qp_set_cb": 0x080149E0,
        "ret_main": 0x08034494, "ret_multi": 0x0800FE14,
        "ui_screen_id": 0x200003E7, "ui_page_redraw_flag": 0x2000065C,
        "rf_diff_sync": 0x08008A00, "sync_2nd_bak": 0x200000AD, "glob_mod": 0x200003DF,
        "enc_hook": 0x080379E6, "enc_grp_ptr": 0x20000470,
        "lv_group_add_obj": 0x0802B46C, "lv_group_focus_obj": 0x0802B558,
    },
    "x3f": {
        "flash_unlock": 0x080217D0, "flash_lock": 0x08021698,
        "flash_sector_erase": 0x08021714, "flash_write_bytes": 0x08021918,
        "qp_lock_w": 0x08007D72, "qp_tail_bl": 0x08008272, "qp_set_cb": 0x080149E0,
        "ret_main": 0x08034494, "ret_multi": 0x0800FE14,
        "ui_screen_id": 0x200003E7, "ui_page_redraw_flag": 0x2000065C,
        "rf_diff_sync": 0x08008A00, "sync_2nd_bak": 0x200000AD, "glob_mod": 0x200003DF,
        "enc_hook": 0x080379E6, "enc_grp_ptr": 0x20000470,
        "lv_group_add_obj": 0x0802B46C, "lv_group_focus_obj": 0x0802B558,
    },
    "x3o": {
        "flash_unlock": 0x0802178C, "flash_lock": 0x08021654,
        "flash_sector_erase": 0x080216D0, "flash_write_bytes": 0x080218D4,
        "qp_lock_w": 0x08007D42, "qp_tail_bl": 0x08008242, "qp_set_cb": 0x080149A8,
        "ret_main": 0x08034450, "ret_multi": 0x0800FDE4,
        "ui_screen_id": 0x200003E3, "ui_page_redraw_flag": 0x20000658,
        "rf_diff_sync": 0x080089D0, "sync_2nd_bak": 0x200000AC, "glob_mod": 0x200003DB,
        "enc_hook": 0x080379A2, "enc_grp_ptr": 0x2000046C,
        "lv_group_add_obj": 0x0802B428, "lv_group_focus_obj": 0x0802B514,
    },
    "x3l": {
        "flash_unlock": 0x08021824, "flash_lock": 0x080216EC,
        "flash_sector_erase": 0x08021768, "flash_write_bytes": 0x0802196C,
        "qp_lock_w": 0x08007DB2, "qp_tail_bl": 0x08008326, "qp_set_cb": 0x08014A34,
        "ret_main": 0x080344F4, "ret_multi": 0x0800FE5C,
        "ui_screen_id": 0x200003E7, "ui_page_redraw_flag": 0x2000065C,
        "rf_diff_sync": 0x08008A48, "sync_2nd_bak": 0x200000AD, "glob_mod": 0x200003DF,
        "enc_hook": 0x08037A46, "enc_grp_ptr": 0x20000470,
        "lv_group_add_obj": 0x0802B4CC, "lv_group_focus_obj": 0x0802B5B8,
    },
}


def has_preset(spec) -> bool:
    return (
        getattr(spec, "device_id", "") in _X3_PRESET_MODELS
        and bool(getattr(spec, "lv_font_get_dsc_fn", 0))
        and bool(getattr(spec, "lv_font_get_bmp_fn", 0))
        and bool(getattr(spec, "obj_card_fn", 0))
        and bool(getattr(spec, "lbl_create_fn", 0))
        and bool(getattr(spec, "save_wrap", 0))
    )


def _decode_preset_cn_glyphs() -> list[tuple[int, int, int, int, int, int, bytes]]:
    blob = zlib.decompress(base64.b64decode(_PRESET_CN_GLYPHS_ZLIB_B64))
    out: list[tuple[int, int, int, int, int, int, bytes]] = []
    pos = 0
    while pos < len(blob):
        cp, adv, bw, bh, ox, oy, n = struct.unpack_from("<HBBBbbH", blob, pos)
        pos += 9
        raw = blob[pos:pos + n]
        pos += n
        out.append((cp, adv, bw, bh, ox, oy, raw))
    return out


def crc16_ccitt(data: bytes) -> int:
    """CRC-16/CCITT-FALSE (init=0xFFFF, poly=0x1021)，与固件 preset_crc16 逐位一致。"""
    crc = 0xFFFF
    for b in data:
        crc ^= (b << 8)
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def _emit_journal(a, spec, cfg, led_mgr):
    if led_mgr:
        from families import x3_scene_code as journal
    else:
        from families import x3_plain_scene_code as journal

    hooks = (
        cfg["flash_unlock"] | 1, cfg["flash_lock"] | 1, cfg["flash_sector_erase"] | 1,
        cfg["flash_write_bytes"] | 1, spec.grp_ram, spec.min_power_ram, 0x20000062,
        PRESET_STATE_RAM, spec.save_flag_ram, 0x20000034, 3 if spec.device_id == "x3n" else 5,
        spec.save_shadow_ram + 0x4F, 0x080F2820, 0x080F5118,
    )
    a.emit(struct.pack("<14I", *hooks))
    if journal.START != PRESET_INJ_BASE + 64 or hashlib.sha256(journal.CODE).hexdigest() != journal.SHA256:
        raise ValueError("X3 preset code mismatch")
    a.emit(bytes(journal.START - a.here()))
    a.labels.update(journal.ENTRIES)
    a.emit(journal.CODE)
    # Preserve the UI calling convention (active, generation, occupancy).
    a.label("preset_find_active")
    a.push(0x10, lr=True)
    a.bl("preset_active")
    a.movs(1, 0)
    a.movs(2, 0)
    a.cmp_imm(0, 0)
    a.beq("preset_empty")
    a.movw(3, PRESET_RECORD_SIZE * PRESET_SLOTS)
    a.adds_reg(3, 0, 3)
    a.ldr(1, 3, 4)
    a.ldrb(2, 3, 8)
    a.label("preset_empty")
    a.pop(0x10, pc=True)


def _lsls_reg(a, rdn: int, rm: int) -> None:
    """Thumb-1 LSLS Rdn, Rm (0x4080 | (rm<<3) | rdn)."""
    a.emit(struct.pack("<H", 0x4080 | ((rm & 7) << 3) | (rdn & 7)))


def build_preset_injection(spec, preset_page_id: int = 15, *, led_mgr: bool = False) -> tuple[bytes, dict]:
    """构建 X3 4 槽位预设引擎 + Page 16 UI + 下拉快捷按钮 + 7 字 4bpp 中文字库（0x080F4000 起）。"""
    from families.x3_family import _Asm, _emit_addr

    if not has_preset(spec):
        raise ValueError("%s 尚未配置 X3 预设参数" % spec.device_id)
    cfg = _X3_PRESET_MODELS[spec.device_id]

    a = _Asm(PRESET_INJ_BASE)

    # 0) 4B 识别头（离线 verify 与状态检测用）
    a.label("preset_hdr")
    a.emit(PRESET_HDR_MAGIC)

    # -------------------------------------------------------------------------
    _emit_journal(a, spec, cfg, led_mgr)

    # 6) hlp_exit_to_main()：与原版 set_exit_cb 完全一致，退出设置并重建主屏/频闪屏
    # -------------------------------------------------------------------------
    a.label("hlp_exit_to_main")
    a.push(0x10, lr=True)                 # push {r4, lr}
    _emit_addr(a, 4, spec.ui_busy_ram)
    _emit_addr(a, 0, 0x20000034); a.ldrb(0, 0, 0)
    a.lsrs_imm(0, 0, 7)                   # r0 = 1 if Multi active else 0
    _emit_addr(a, 1, cfg["ui_screen_id"]); a.strb_imm(0, 1, 0)
    a.movs(1, 1); a.strb_imm(1, 4, 8)     # ui_busy_ram[8] = 1
    a.movs(2, 0); a.str(2, 4, 0x50)       # *(u32*)(ui_busy_ram+0x50) = 0
    a.cmp_imm(0, 0); a.bne("hetm_multi")
    a.movs(0, 0); a.bl(cfg["ret_main"]); a.pop(0x10, pc=True)
    a.label("hetm_multi")
    a.bl(cfg["ret_multi"]); a.pop(0x10, pc=True)

    # -------------------------------------------------------------------------
    # 7) AMOLED 样式助手 + hlp_refresh_preset_ui()：统一高对比极简风刷新 4 槽卡片及 读/删 按钮
    # -------------------------------------------------------------------------
    a.label("hlp_pr_pal")
    a.addr_label(3, "pr_pal_tbl")
    a.lsls_imm(1, 0, 1); a.adds_reg(1, 1, 0); a.adds_reg(3, 3, 1)
    a.ldrb(0, 3, 0); a.ldrb(1, 3, 1); a.ldrb(2, 3, 2)
    a.b_w(spec.lv_color_rgb)

    # hlp_pr_style(r0=obj, r1=bg_col, r2=bdr_col, r3=bdr_w)
    a.label("hlp_pr_style")
    a.push(0xF8, lr=True)
    a.mov(4, 0); a.mov(5, 1); a.mov(6, 2); a.mov(7, 3)
    a.cmp_imm(4, 0); a.beq("prs_ret")
    a.mov(0, 4); a.mov(1, 5); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
    a.mov(0, 4); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)
    a.mov(0, 4); a.mov(1, 7); a.movs(2, 0); a.bl(spec.lv_obj_set_border_width)
    a.cmp_imm(7, 0); a.beq("prs_nobdr")
    a.mov(0, 4); a.mov(1, 6); a.movs(2, 0); a.bl(spec.lv_obj_set_border_color)
    a.mov(0, 4); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_border_opa)
    a.b_w("prs_ret")
    a.label("prs_nobdr")
    a.mov(0, 4); a.movs(1, 0); a.movs(2, 0); a.bl(spec.lv_obj_set_border_opa)
    a.label("prs_ret")
    a.pop(0xF8, pc=True)

    a.label("hlp_refresh_preset_ui")
    a.push(0xF8, lr=True)                 # push {r3..r7, lr} (24B)
    a.sub_sp(48)                          # 12 colors [0..44] (8B 对齐)
    a.movs(4, 0)
    a.label("rpu_plp")
    a.mov(0, 4); a.bl("hlp_pr_pal")
    a.lsls_imm(1, 4, 2); a.mov(2, 13); a.str_reg(0, 2, 1)
    a.adds_imm(4, 4, 1); a.cmp_imm(4, 12); a.blo("rpu_plp")
    # pal idx: 0:amber(#FD9F0A) 1:sel_bg(#281D0A) 2:occ_bg(#222226) 3:occ_bdr(#484852)
    #          4:emp_bg(#131315) 5:emp_bdr(#26262C) 6:emp_txt(#686870) 7:white(#FFFFFF)
    #          8:black(#000000) 9:dis_bg(#161618) 10:dis_txt(#52525A) 11:del_bg(#2C1416)

    _emit_addr(a, 5, PRESET_STATE_RAM)
    a.ldrb(6, 5, 0)                       # r6 = selected_slot (0..3)
    a.ldrb(7, 5, 1)                       # r7 = valid_mask
    a.movs(4, 0)                          # r4 = i (0..3)
    a.label("rpu_lp")
    a.lsls_imm(0, 4, 2); a.adds_imm(0, 0, 0x0C); a.ldr_reg(0, 5, 0)  # slot_btns[i]
    a.cmp_imm(0, 0); a.beq("rpu_nxt")
    a.cmp_reg(4, 6); a.bne("rpu_nsel")
    a.ldr_sp(1, 4); a.ldr_sp(2, 0); a.movs(3, 2); a.bl("hlp_pr_style")
    a.ldr_sp(1, 0); a.b_w("rpu_tc")       # selected text = amber
    a.label("rpu_nsel")
    a.movs(2, 1); _lsls_reg(a, 2, 4); a.ands(2, 7)
    a.cmp_imm(2, 0); a.beq("rpu_emp")
    a.ldr_sp(1, 8); a.ldr_sp(2, 12); a.movs(3, 1); a.bl("hlp_pr_style")
    a.ldr_sp(1, 28); a.b_w("rpu_tc")      # occupied text = white
    a.label("rpu_emp")
    a.ldr_sp(1, 16); a.ldr_sp(2, 20); a.movs(3, 1); a.bl("hlp_pr_style")
    a.ldr_sp(1, 24)                       # empty text = muted #686870
    a.label("rpu_tc")
    a.lsls_imm(0, 4, 2); a.adds_imm(0, 0, 0x40); a.ldr_reg(0, 5, 0)  # slot_lbls[i]
    a.cmp_imm(0, 0); a.beq("rpu_nxt")
    a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
    a.label("rpu_nxt")
    a.adds_imm(4, 4, 1); a.cmp_imm(4, PRESET_SLOTS); a.blo("rpu_lp")

    # 刷新 btn_load（可用：#FD9F0A 琥珀金 + 黑字；空槽：#161618 + 暗灰字）与 btn_del（可用：#2C1416 + 红框粉红字；空槽：暗灰）
    a.movs(4, 1); _lsls_reg(a, 4, 6); a.ands(4, 7)  # r4 != 0 iff selected occupied
    a.ldr(0, 5, 4)                        # btn_load
    a.cmp_imm(0, 0); a.beq("rpu_del")
    a.cmp_imm(4, 0); a.beq("rpu_ld_off")
    a.ldr_sp(1, 0); a.movs(2, 0); a.movs(3, 0); a.bl("hlp_pr_style")
    a.ldr_sp(1, 32); a.b_w("rpu_ld_tc")   # black text
    a.label("rpu_ld_off")
    a.ldr_sp(1, 36); a.ldr_sp(2, 20); a.movs(3, 1); a.bl("hlp_pr_style")
    a.ldr_sp(1, 40)                       # muted text
    a.label("rpu_ld_tc")
    a.ldr(0, 5, 0x60); a.cmp_imm(0, 0); a.beq("rpu_del")
    a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)

    a.label("rpu_del")
    a.ldr(0, 5, 8)                        # btn_del
    a.cmp_imm(0, 0); a.beq("rpu_done")
    a.cmp_imm(4, 0); a.beq("rpu_dl_off")
    a.movs(0, 12); a.bl("hlp_pr_pal"); a.mov(2, 0)  # del_bdr (#E04848)
    a.ldr(0, 5, 8); a.ldr_sp(1, 44); a.movs(3, 1); a.bl("hlp_pr_style")
    a.movs(0, 13); a.bl("hlp_pr_pal"); a.mov(1, 0); a.b_w("rpu_dl_tc")  # del_txt (#FF6B6B)
    a.label("rpu_dl_off")
    a.ldr_sp(1, 36); a.ldr_sp(2, 20); a.movs(3, 1); a.bl("hlp_pr_style")
    a.ldr_sp(1, 40)
    a.label("rpu_dl_tc")
    a.ldr(0, 5, 0x68); a.cmp_imm(0, 0); a.beq("rpu_done")
    a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)

    a.label("rpu_done")
    a.add_sp(48); a.pop(0xF8, pc=True)

    # -------------------------------------------------------------------------
    # 8) build_preset_page(r0=win)：构建 368×448 AMOLED Page 16 预设页（圆返回 + 悬浮标题 + 细线 + 2×2 槽 + 读/存/删）
    # -------------------------------------------------------------------------
    a.label("build_preset_page")
    a.push(0xF8, lr=True)                 # push {r3..r7, lr} (24B)
    a.sub_sp(40)                          # [0..11]=args, [12]=card_tmp, [16..31]=str_buf, [32]=src_sec, [36]=valid_mask
    a.mov(4, 0)                           # r4 = win
    _emit_addr(a, 5, PRESET_STATE_RAM)
    a.ldrb(0, 5, 0); a.cmp_imm(0, PRESET_SLOTS); a.blo("bpp_sel_ok")
    a.movs(0, 0); a.strb_imm(0, 5, 0)
    a.label("bpp_sel_ok")
    a.movs(0, 0); a.strb_imm(0, 5, 3)     # no pending action on entry
    a.bl("preset_find_active")            # r0=src_sec, r1=gen, r2=valid_mask
    a.str_sp(0, 32); a.str_sp(2, 36)
    a.strb_imm(2, 5, 1)

    # 顶部细分割线 (20, 60, 328, 1)
    a.movw(0, 328); a.str_sp(0, 0); a.movs(0, 1); a.str_sp(0, 4)
    a.mov(0, 4); a.movs(1, 1); a.movs(2, 20); a.movs(3, 60)
    a.bl(spec.obj_rect_fn); a.str_sp(0, 12)
    a.movs(1, 2); a.bl(spec.lv_obj_clear_flag)
    a.movs(0, 5); a.bl("hlp_pr_pal")      # #26262C
    a.mov(1, 0); a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
    a.ldr_sp(0, 12); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)

    # 8a) 顶栏 + 底部 3 操作键（Back / Title / Load / Save / Del）
    a.movs(6, 0)
    a.label("bpp_flp")
    a.addr_label(0, "preset_fixed_tbl")
    a.movs(1, 20); a.mov(7, 6); a.muls(7, 1); a.adds_reg(7, 7, 0)
    a.ldrh(0, 7, 4); a.str_sp(0, 0)       # w
    a.ldrh(0, 7, 6); a.str_sp(0, 4)       # h
    a.ldrh(2, 7, 0); a.ldrh(3, 7, 2)      # x, y
    a.mov(0, 4); a.movs(1, 1); a.bl(spec.obj_card_fn); a.str_sp(0, 12)
    # 圆角表: [22, 0, 18, 18, 18]
    a.addr_label(2, "pr_rad_tbl"); a.ldrb_reg(1, 2, 6)
    a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)
    # 样式：idx=1 标题透明无底框；idx=0 返回圆钮 (#1C1C1E + 1px #34343A)；idx=3 Save (#26262C + 1px #4E4E58)；idx=2/4 由 refresh 着色
    a.cmp_imm(6, 1); a.bne("bpp_chk_st")
    a.ldr_sp(0, 12); a.movs(1, 0); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)
    a.b_w("bpp_f_sel")
    a.label("bpp_chk_st")
    a.cmp_imm(6, 0); a.beq("bpp_st_bk")
    a.cmp_imm(6, 3); a.bne("bpp_f_sel")
    a.movs(0, 5); a.bl("hlp_pr_pal"); a.str_sp(0, 8)   # #26262C
    a.movs(0, 16); a.bl("hlp_pr_pal"); a.mov(2, 0)     # #4E4E58
    a.b_w("bpp_st_apply")
    a.label("bpp_st_bk")
    a.movs(0, 14); a.bl("hlp_pr_pal"); a.str_sp(0, 8)  # #1C1C1E
    a.movs(0, 15); a.bl("hlp_pr_pal"); a.mov(2, 0)     # #34343A
    a.label("bpp_st_apply")
    a.ldr_sp(0, 12); a.ldr_sp(1, 8); a.movs(3, 1); a.bl("hlp_pr_style")

    # 文本与字体（flags bit4=支持中文 font_preset_cn）
    a.label("bpp_f_sel")
    a.ldrb(1, 7, 9); a.lsrs_imm(1, 1, 4); a.cmp_imm(1, 0); a.beq("bpp_f_en")
    _emit_addr(a, 0, spec.ui_busy_ram); a.ldrb(0, 0, 3); a.cmp_imm(0, 0); a.bne("bpp_f_en")
    _emit_addr(a, 0, PRESET_FONT_BASE); a.str_sp(0, 0)
    a.ldr(0, 7, 16); a.str_sp(0, 8); a.b_w("bpp_f_mk")
    a.label("bpp_f_en")
    _emit_addr(a, 0, spec.font_en_addr); a.str_sp(0, 0)
    a.ldr(0, 7, 12); a.str_sp(0, 8)
    a.label("bpp_f_mk")
    a.bl(spec.lv_color_white); a.str_sp(0, 4)
    a.ldr_sp(0, 12); a.movs(1, 9); a.movs(2, 0); a.movs(3, 0); a.bl(spec.lbl_create_fn)
    # 保存底部 3 键子 label 指针 (idx=2->+0x60, 3->+0x64, 4->+0x68)
    a.cmp_imm(6, 2); a.blo("bpp_f_ptr")
    a.subs_imm(1, 6, 2); a.lsls_imm(1, 1, 2); a.adds_imm(1, 1, 0x60)
    a.str_reg(0, 5, 1)
    a.label("bpp_f_ptr")
    a.ldrb(1, 7, 8); a.cmp_imm(1, 0xFF); a.beq("bpp_f_cb")
    a.ldr_sp(0, 12); a.str_reg(0, 5, 1)
    a.label("bpp_f_cb")
    a.ldrb(3, 7, 10); a.cmp_imm(3, 0xFF); a.beq("bpp_f_nxt")  # user_data
    a.ldr_sp(0, 12); a.movs(1, 3); a.movs(2, 4); a.bl(spec.lv_obj_set_border_width)  # LV_STATE_FOCUS_KEY=4 醒目 3px 白色滚轮焦点框
    a.ldr_sp(0, 12); a.addr_label(1, "preset_page_cb", add=1); a.movs(2, 0)
    a.ldrb(3, 7, 10); a.bl(spec.lv_obj_add_event_cb)
    a.label("bpp_f_nxt")
    a.adds_imm(6, 6, 1); a.cmp_imm(6, 5); a.blo_far("bpp_flp")

    # P1–P4, 2 × 2 cards, 10 px gap. Occupied cards show actual group names.
    a.movs(6, 0)                          # r6 = slot i (0..3)
    a.label("bpp_slp")
    a.movs(0, 166); a.str_sp(0, 0)        # w = 166
    a.movs(0, 126); a.str_sp(0, 4)        # h = 126
    a.movs(2, 14); a.movs(0, 1); a.ands(0, 6); a.cmp_imm(0, 0); a.beq("bpp_sx")
    a.movs(2, 188)                        # col1 x = 188 (12px 中缝，左右 14px 对称)
    a.label("bpp_sx")
    a.lsrs_imm(3, 6, 1); a.movs(0, 136); a.muls(3, 0); a.adds_imm(3, 3, 72)  # y = 72 + row*136
    a.mov(0, 4); a.movs(1, 1); a.bl(spec.obj_card_fn); a.str_sp(0, 12)
    a.movs(1, 16); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)
    a.ldr_sp(0, 12); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)
    # 存入 slot_btns[i] = PRESET_STATE_RAM + 0x0C + i*4
    a.lsls_imm(1, 6, 2); a.adds_imm(1, 1, 0x0C)
    a.ldr_sp(0, 12); a.str_reg(0, 5, 1)
    # 格式化槽位文字至 [sp+16..31]
    a.add_sp_imm(7, 16)
    a.movs(0, ord("P")); a.strb_imm(0, 7, 0)
    a.movs(0, ord("1")); a.adds_reg(0, 0, 6); a.strb_imm(0, 7, 1)
    a.movs(0, ord(" ")); a.strb_imm(0, 7, 2)
    a.ldr_sp(2, 36); a.movs(3, 1); _lsls_reg(a, 3, 6); a.ands(3, 2)
    a.cmp_imm(3, 0); a.beq("bpp_s_emp")
    a.ldr_sp(0, 32); a.movs(1, PRESET_RECORD_SIZE); a.muls(1, 6); a.adds_reg(0, 0, 1)
    a.mov(1, 7); a.bl("preset_title")
    _emit_addr(a, 0, spec.font_en_addr); a.str_sp(0, 0)
    a.b_w("bpp_s_lbl")

    a.label("bpp_s_emp")
    _emit_addr(a, 0, spec.ui_busy_ram); a.ldrb(0, 0, 3); a.cmp_imm(0, 0); a.bne("bpp_se_en")
    # CN: "P1 空" (UTF-8: E7 A9 BA)
    a.movs(0, 0xE7); a.strb_imm(0, 7, 3)
    a.movs(0, 0xA9); a.strb_imm(0, 7, 4)
    a.movs(0, 0xBA); a.strb_imm(0, 7, 5)
    a.movs(0, 0); a.strb_imm(0, 7, 6)
    _emit_addr(a, 0, PRESET_FONT_BASE); a.str_sp(0, 0)
    a.b_w("bpp_s_lbl")
    a.label("bpp_se_en")
    a.movs(0, ord("-")); a.strb_imm(0, 7, 3); a.strb_imm(0, 7, 4)
    a.movs(0, 0); a.strb_imm(0, 7, 5)
    _emit_addr(a, 0, spec.font_en_addr); a.str_sp(0, 0)

    a.label("bpp_s_lbl")
    a.str_sp(7, 8)
    a.bl(spec.lv_color_white); a.str_sp(0, 4)
    a.ldr_sp(0, 12); a.movs(1, 9); a.movs(2, 0); a.movs(3, 0); a.bl(spec.lbl_create_fn)
    # 存入 slot_lbls[i] = PRESET_STATE_RAM + 0x40 + i*4
    a.lsls_imm(1, 6, 2); a.adds_imm(1, 1, 0x40); a.str_reg(0, 5, 1)
    a.ldr_sp(0, 12); a.movs(1, 3); a.movs(2, 4); a.bl(spec.lv_obj_set_border_width)  # LV_STATE_FOCUS_KEY=4 醒目 3px 白色滚轮焦点框
    a.ldr_sp(0, 12); a.addr_label(1, "preset_page_cb", add=1); a.movs(2, 0); a.mov(3, 6)
    a.bl(spec.lv_obj_add_event_cb)
    a.adds_imm(6, 6, 1); a.cmp_imm(6, PRESET_SLOTS); a.blo_far("bpp_slp")

    # 左侧原生白色滑动退出提示条（0, 0xB2, 4, 0x5C）
    a.movs(0, 4); a.str_sp(0, 0); a.movs(0, 0x5C); a.str_sp(0, 4)
    a.mov(0, 4); a.movs(1, 1); a.movs(2, 0); a.movs(3, 0xB2); a.bl(spec.obj_rect_fn); a.str_sp(0, 12)
    a.bl(spec.lv_color_white); a.mov(1, 0); a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
    a.ldr_sp(0, 12); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)

    a.bl("hlp_refresh_preset_ui")
    a.add_sp(40); a.pop(0xF8, pc=True)

    # -------------------------------------------------------------------------
    # 9) preset_page_cb(lv_event_t *e)：通过 e->user_data [r0, #0x0C] 分发 0..3 槽位 / 8 返回 / 9 读 / 10 存 / 11 删
    # -------------------------------------------------------------------------
    a.label("preset_page_cb")
    a.push(0xF8, lr=True)                 # push {r3..r7, lr} (24B)
    a.ldrb(1, 0, 8); a.cmp_imm(1, 7); a.bne_far("pcb_ret")  # LV_EVENT_CLICKED == 7（触屏与滚轮按压均稳定单次触发）
    _emit_addr(a, 1, spec.ui_busy_ram)
    a.ldrb(1, 1, 0xB); a.cmp_imm(1, 0); a.bne_far("pcb_ret")
    a.ldr(4, 0, 0x0C)                     # r4 = e->user_data
    _emit_addr(a, 5, PRESET_STATE_RAM)

    a.cmp_imm(4, 8); a.bhs("pcb_act")
    a.cmp_imm(4, PRESET_SLOTS); a.bhs_far("pcb_ret")
    a.strb_imm(4, 5, 0)
    a.ldrb(0, 5, 3); a.cmp_imm(0, 0); a.bne_far("pcb_redraw")
    a.bl("hlp_refresh_preset_ui")
    a.b_w("pcb_ret")

    a.label("pcb_act")
    a.cmp_imm(4, 8); a.bne("pcb_chk_ld")
    a.movs(0, 0); a.strb_imm(0, 5, 3)
    # 8: < 返回（从下拉进入直返主屏，从设置进入返回设置网格）
    a.ldrb(0, 5, 2); a.cmp_imm(0, 0); a.beq("pcb_back_set")
    a.movs(0, 0); a.strb_imm(0, 5, 2)
    a.bl("hlp_exit_to_main")
    a.b_w("pcb_ret")
    a.label("pcb_back_set")
    _emit_addr(a, 1, spec.ui_busy_ram)
    a.movs(0, 0); a.strb_imm(0, 1, 0)
    a.movs(0, 1); a.strb_imm(0, 1, 0xA)
    a.b_w("pcb_ret")

    # Save and delete require a distinct OK tap, including with the dial.
    # Selecting any card, leaving, or rebuilding the page cancels the prompt.
    a.label("pcb_chk_ld")
    a.ldrb(6, 5, 0); a.cmp_imm(6, PRESET_SLOTS); a.bhs_far("pcb_ret")
    a.lsls_imm(0, 6, 2); a.adds_imm(0, 0, 0x40); a.ldr_reg(7, 5, 0)
    a.cmp_imm(4, 9); a.bne("pcb_prompt")
    a.ldrb(1, 5, 3)
    a.cmp_imm(1, 0); a.bne("pcb_confirm")
    a.mov(0, 6); a.bl("preset_load_slot")
    a.cmp_imm(0, 0); a.beq("pcb_error")
    a.movs(0, 0); a.strb_imm(0, 5, 2)
    a.bl("hlp_exit_to_main")
    a.b_w("pcb_ret")

    a.label("pcb_confirm")
    a.movs(0, 0); a.strb_imm(0, 5, 3)
    a.cmp_imm(1, 10); a.beq("pcb_save")
    a.cmp_imm(1, 11); a.bne("pcb_redraw")
    a.movs(1, 0); a.b_w("pcb_commit")
    a.label("pcb_save")
    a.movs(1, 1)
    a.label("pcb_commit")
    a.mov(0, 6); a.bl("preset_commit_slot")
    a.cmp_imm(0, 0); a.bne("pcb_redraw")
    a.label("pcb_error")
    a.movs(0, 1); a.strb_imm(0, 5, 3)
    a.addr_label(1, "s_pr_error")
    a.b_w("pcb_msg")

    a.label("pcb_prompt")
    a.cmp_imm(4, 11); a.bhi("pcb_ret")
    a.cmp_imm(4, 10); a.beq("pcb_store")
    a.ldrb(1, 5, 1); a.movs(2, 1); _lsls_reg(a, 2, 6); a.ands(2, 1)
    a.cmp_imm(2, 0); a.beq("pcb_ret")
    a.addr_label(1, "s_pr_remove")
    a.b_w("pcb_ask")
    a.label("pcb_store")
    a.addr_label(1, "s_pr_store")
    a.label("pcb_ask")
    a.strb_imm(4, 5, 3)
    a.label("pcb_msg")
    a.mov(0, 7); a.bl(spec.lv_label_set_text)
    a.ldr(0, 5, 0x60); a.addr_label(1, "s_pr_ok"); a.bl(spec.lv_label_set_text)
    a.b_w("pcb_ret")

    a.label("pcb_redraw")
    a.movs(0, 0); a.strb_imm(0, 5, 3)
    _emit_addr(a, 1, spec.ui_busy_ram)
    a.movs(0, 10); a.strb_imm(0, 1, 7)    # 触发重建编码器焦点组，确保 Save/Del 重绘后滚轮继续可用
    a.movs(0, preset_page_id)
    a.strb_imm(0, 1, 0); a.strb_imm(0, 1, 4)
    _emit_addr(a, 1, cfg["ui_page_redraw_flag"])
    a.movs(0, 1); a.strb_imm(0, 1, 0)

    a.label("pcb_ret")
    a.pop(0xF8, pc=True)

    # -------------------------------------------------------------------------
    # 10) qp_preset_pill_hook（挂钩 qp_tail_bl）：先补执行原 lv_obj_set_bg_color，
    #     再在 r9 (368×448 下拉容器) 上方卡片 2×2 右下角追加与原版 3 钮完全对称的
    #     108×108 正圆大按钮 (208, 184, 108, 108, radius=108)，与缩窄后的锁屏圆钮
    #     (52, 184, 108, 108) 保持 48px 水平间距、与第一行保持 24px 垂直间距，0 重叠
    # -------------------------------------------------------------------------
    a.label("qp_preset_pill_hook")
    a.push(0xF8, lr=True)                 # push {r3..r7, lr} (24B)，严守 r4/r9/sp 不破坏
    a.sub_sp(16)                          # [0..11]=args, [12]=pill
    a.bl(spec.lv_obj_set_bg_color)        # 补执行原底部白条着色调用

    a.movs(0, 108); a.str_sp(0, 0)        # w = 108（与原版 3 个大圆钮等宽）
    a.str_sp(0, 4)                        # h = 108（触控高度由 42px 扩大至 108px）
    a.mov(0, 9); a.movs(1, 1); a.movs(2, 208); a.movs(3, 184)
    a.bl(spec.obj_card_fn); a.str_sp(0, 12)
    a.movs(1, 108); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)
    a.movs(0, 17); a.bl("hlp_pr_pal"); a.str_sp(0, 8)  # #272727 (与原版 3 大圆钮同色)
    a.movs(0, 18); a.bl("hlp_pr_pal"); a.mov(2, 0)     # #44444C (精致 1px 细环)
    a.ldr_sp(0, 12); a.ldr_sp(1, 8); a.movs(3, 1); a.bl("hlp_pr_style")

    _emit_addr(a, 0, spec.ui_busy_ram); a.ldrb(0, 0, 3); a.cmp_imm(0, 0); a.bne("qpp_en")
    _emit_addr(a, 0, PRESET_FONT_BASE); a.str_sp(0, 0)
    a.addr_label(0, "s_pr_tile_cn"); a.str_sp(0, 8); a.b_w("qpp_lbl")
    a.label("qpp_en")
    _emit_addr(a, 0, spec.font_en_addr); a.str_sp(0, 0)
    a.addr_label(0, "s_pr_tile_en"); a.str_sp(0, 8)
    a.label("qpp_lbl")
    a.bl(spec.lv_color_white); a.str_sp(0, 4)
    a.ldr_sp(0, 12); a.movs(1, 9); a.movs(2, 0); a.movs(3, 0); a.bl(spec.lbl_create_fn)
    a.ldr_sp(0, 12); a.addr_label(1, "qp_preset_cb", add=1); a.movs(2, 0); a.movs(3, 0)
    a.bl(spec.lv_obj_add_event_cb)

    a.add_sp(16); a.pop(0xF8, pc=True)

    # -------------------------------------------------------------------------
    # 11) qp_preset_cb(e)：点击下拉「预设 / Preset」胶囊 -> 复用 qp_set_cb 打开设置并直跳 Page 16
    # -------------------------------------------------------------------------
    a.label("qp_preset_cb")
    a.push(0x10, lr=True)
    a.ldrb(1, 0, 8); a.cmp_imm(1, 7); a.bne("qpc_ret")  # LV_EVENT_CLICKED == 7
    a.bl(cfg["qp_set_cb"])                # 自动清理下拉面板状态并调用 open_settings()
    _emit_addr(a, 1, PRESET_STATE_RAM)
    a.movs(0, 1); a.strb_imm(0, 1, 2)     # from_drawer = 1
    _emit_addr(a, 1, spec.ui_busy_ram)
    a.movs(0, 10); a.strb_imm(0, 1, 7)
    a.movs(0, preset_page_id); a.strb_imm(0, 1, 0); a.strb_imm(0, 1, 4)
    _emit_addr(a, 1, cfg["ui_page_redraw_flag"])
    a.movs(0, 1); a.strb_imm(0, 1, 0)
    a.label("qpc_ret")
    a.pop(0x10, pc=True)

    # -------------------------------------------------------------------------
    # 11b) hook_preset_enc（挂钩 set_enc_group_rebuild 的 cmp r4,#0xE; bhs exit）：
    #      1) 修复原版 Case 0 越界缺陷：退出 Page 14..17 回设置网格时将 last_page 钳位至 13；
    #      2) 为全部 4 个自定义页（LED=14 / KEY=15 / 预设=16 / TTL=17）建立完整滚轮焦点组！
    # -------------------------------------------------------------------------
    a.label("hook_preset_enc")
    a.cmp_imm(4, 0); a.bne("pe_chk14")
    _emit_addr(a, 0, spec.ui_busy_ram)
    a.ldrb(1, 0, 4)
    a.cmp_imm(1, 1); a.blo("pe_clamp13")
    a.cmp_imm(1, 13); a.bls("pe_native")
    a.label("pe_clamp13")
    a.movs(1, 13); a.strb_imm(1, 0, 4)
    a.label("pe_native")
    a.b_w(cfg["enc_hook"] + 4)            # Page 0..13 原样回跳 tbb [pc, r4]

    a.label("pe_chk14")
    a.cmp_imm(4, 0x0E)
    a.blo("pe_native")
    a.ldr(6, 5, 0)                        # r6 = *enc_grp_ptr (lv_group_t*)
    a.cmp_imm(6, 0); a.beq_far("pe_exit")

    # 匹配 Page 16 (preset_page_id) -> 8 按钮，聚焦当前槽位
    a.cmp_imm(4, preset_page_id); a.bne("pe_chk_other")
    _emit_addr(a, 7, PRESET_STATE_RAM)
    a.addr_label(0, "pe_offs_tbl"); a.movs(1, 8); a.bl("hlp_enc_add_list")
    a.ldrb(0, 7, 0); a.cmp_imm(0, PRESET_SLOTS); a.blo("pe_fok")
    a.movs(0, 0)
    a.label("pe_fok")
    a.lsls_imm(0, 0, 2); a.adds_imm(0, 0, 0x0C)
    a.ldr_reg(0, 7, 0); a.b_w("pe_focus")

    a.label("pe_chk_other")
    # The key, preset and TTL pages move when the LED tile is absent.
    key_page = 14 + int(led_mgr)
    if led_mgr:
        a.cmp_imm(4, 14); a.bne("pe_after_led")
        _emit_addr(a, 7, spec.led_state_ram)
        a.addr_label(0, "pe_led_offs"); a.movs(1, 11); a.bl("hlp_enc_add_list")
        a.ldr(0, 7, 0x20); a.b_w("pe_focus")
        a.label("pe_after_led")
    if preset_page_id == key_page + 1:
        a.cmp_imm(4, key_page); a.bne("pe_after_key")
        _emit_addr(a, 7, spec.key_ui_state_ram)
        a.addr_label(0, "pe_key_offs"); a.movs(1, 4); a.bl("hlp_enc_add_list")
        a.ldr(0, 7, 0x04); a.b_w("pe_focus")
        a.label("pe_after_key")
    a.cmp_imm(4, preset_page_id + 1); a.bne("pe_exit")
    _emit_addr(a, 7, 0x2005FC00)
    a.addr_label(0, "pe_ttl_offs"); a.movs(1, 3); a.bl("hlp_enc_add_list")
    a.ldr(0, 7, 0x04)

    a.label("pe_focus")
    a.cmp_imm(0, 0); a.beq("pe_exit")
    a.bl(cfg["lv_group_focus_obj"])
    a.label("pe_exit")
    a.emit(bytes.fromhex("bde8f081"))     # pop.w {r4, r5, r6, r7, r8, pc}（与原版出口完全一致）

    # hlp_enc_add_list(r0=offs_tbl, r1=count; r6=grp, r7=state_ram)
    a.label("hlp_enc_add_list")
    a.push(0x38, lr=True)                 # push {r3, r4, r5, lr} (16B)
    a.mov(4, 0); a.mov(5, 1); a.movs(3, 0)
    a.label("eal_lp")
    a.cmp_reg(3, 5); a.bhs("eal_done")
    a.ldrb_reg(1, 4, 3); a.ldr_reg(1, 7, 1)
    a.cmp_imm(1, 0); a.beq("eal_nx")
    a.push(0x0C, lr=False)                # 保存 r3 (及 r2 对齐 8B)
    a.mov(0, 6); a.bl(cfg["lv_group_add_obj"])
    a.pop(0x0C, pc=False)
    a.label("eal_nx")
    a.adds_imm(3, 3, 1); a.b_w("eal_lp")
    a.label("eal_done")
    a.pop(0x38, pc=True)

    a.align(4)
    a.label("pe_offs_tbl")
    a.emit(bytes([0x0C, 0x10, 0x14, 0x18, 0x04, 0x2C, 0x08, 0x30]))
    if led_mgr:
        a.label("pe_led_offs")
        a.emit(bytes([0x08, 0x0C, 0x14, 0x20, 0x24, 0x34, 0x38, 0x3C, 0x40, 0x44, 0x30]))
    a.label("pe_key_offs")
    a.emit(bytes([0x04, 0x08, 0x0C, 0x00]))
    a.label("pe_ttl_offs")
    a.emit(bytes([0x04, 0x08, 0x00]))
    a.label("pr_rad_tbl")
    a.emit(bytes([22, 0, 18, 18, 18]))
    a.label("pr_pal_tbl")
    # 0:amber 1:sel_bg 2:occ_bg 3:occ_bdr 4:emp_bg 5:emp_bdr 6:emp_txt 7:white 8:black 9:dis_bg 10:dis_txt
    # 11:del_bg 12:del_bdr 13:del_txt 14:bk_bg 15:bk_bdr 16:sv_bdr 17:qp_bg 18:qp_bdr
    a.emit(bytes([
        0xFD, 0x9F, 0x0A, 0x28, 0x1D, 0x0A, 0x22, 0x22, 0x26, 0x48, 0x48, 0x52,
        0x13, 0x13, 0x15, 0x26, 0x26, 0x2C, 0x68, 0x68, 0x70, 0xFF, 0xFF, 0xFF,
        0x00, 0x00, 0x00, 0x16, 0x16, 0x18, 0x52, 0x52, 0x5A, 0x2C, 0x14, 0x16,
        0xE0, 0x48, 0x48, 0xFF, 0x6B, 0x6B, 0x1C, 0x1C, 0x1E, 0x34, 0x34, 0x3A,
        0x4E, 0x4E, 0x58, 0x27, 0x27, 0x27, 0x44, 0x44, 0x4C,
    ]))

    # -------------------------------------------------------------------------
    a.align(4)
    a.cstr("s_pr_store", "Save?")
    a.cstr("s_pr_remove", "Delete?")
    a.cstr("s_pr_error", "!")
    a.cstr("s_pr_ok", "OK")
    a.cstr("s_pr_back", "<")
    a.cstr("s_pr_tile_cn", PRESET_STR_TILE_CN)
    a.cstr("s_pr_tile_en", PRESET_STR_TILE_EN)
    a.cstr("s_pr_load_cn", PRESET_STR_LOAD_CN)
    a.cstr("s_pr_load_en", PRESET_STR_LOAD_EN)
    a.cstr("s_pr_save_cn", PRESET_STR_SAVE_CN)
    a.cstr("s_pr_save_en", PRESET_STR_SAVE_EN)
    a.cstr("s_pr_del_cn", PRESET_STR_DEL_CN)
    a.cstr("s_pr_del_en", PRESET_STR_DEL_EN)

    # 固定 5 项表: (x, y, w, h, st_off, flags, uid, en_lbl, cn_lbl) -> 20 B/项
    # flags: bit4=CN font_preset_cn
    fixed_items = [
        (14,   10,  44, 44, 0x30, 0x00, 8,    "s_pr_back",    "s_pr_back"),
        (70,   10, 228, 44, 0xFF, 0x10, 0xFF, "s_pr_tile_en", "s_pr_tile_cn"),
        (14,  354, 108, 68, 0x04, 0x10, 9,    "s_pr_load_en", "s_pr_load_cn"),
        (130, 354, 108, 68, 0x2C, 0x10, 10,   "s_pr_save_en", "s_pr_save_cn"),
        (246, 354, 108, 68, 0x08, 0x10, 11,   "s_pr_del_en",  "s_pr_del_cn"),
    ]
    a.align(4)
    a.label("preset_fixed_tbl")
    for x, y, w, h, st_off, flags, uid, en_l, cn_l in fixed_items:
        a.emit(struct.pack("<HHHHBBBB", x, y, w, h, st_off, flags, uid, 0))
        a.word_label(en_l)
        a.word_label(cn_l)
    a.align(4)

    code = a.build()
    if len(code) > PRESET_INJ_SIZE:
        raise ValueError("X3 预设注入代码 %d B 超出预留空闲区 %d B" % (len(code), PRESET_INJ_SIZE))
    return code, {
        "preset_hdr": a.labels["preset_hdr"],
        "preset_crc16": a.labels["preset_crc16"],
        "preset_check_sector": a.labels["preset_check_sector"],
        "preset_find_active": a.labels["preset_find_active"],
        "preset_commit_slot": a.labels["preset_commit_slot"],
        "preset_load_slot": a.labels["preset_load_slot"],
        "build_preset_page": a.labels["build_preset_page"],
        "preset_page_cb": a.labels["preset_page_cb"],
        "qp_preset_pill_hook": a.labels["qp_preset_pill_hook"],
        "qp_preset_cb": a.labels["qp_preset_cb"],
        "hook_preset_enc": a.labels["hook_preset_enc"],
        "font_preset_cn": PRESET_FONT_BASE,
        "size": len(code),
    }


def build_preset_font_blob(spec) -> bytes:
    """构建独立放置于 0x080F0000 的 LVGL v8 7 字 4bpp 抗锯齿中文字库（保/删/存/空/读/除/预）。"""
    from families.x3_family import _Asm
    a = _Asm(PRESET_FONT_BASE)
    glyphs = _decode_preset_cn_glyphs()
    r_start = glyphs[0][0]
    r_end = glyphs[-1][0]
    r_len = (r_end - r_start) + 1
    deltas = [g[0] - r_start for g in glyphs]

    a.label("font_preset_cn")
    a.emit(struct.pack("<IIIII",
                       spec.lv_font_get_dsc_fn,
                       spec.lv_font_get_bmp_fn,
                       33, 8, 0x0001FD00))
    a.word_label("pr_font_dsc")
    a.emit(struct.pack("<II", spec.font_cn_addr, 0))

    a.label("pr_font_dsc")
    a.word_label("pr_glyph_bmp")
    a.word_label("pr_glyph_dsc")
    a.word_label("pr_cmap")
    a.emit(struct.pack("<IHHI", 0, 0x0010, 0x0801, 0))

    a.label("pr_cmap")
    a.emit(struct.pack("<IHH", r_start, r_len, 1))
    a.word_label("pr_cmap_ulist")
    a.emit(struct.pack("<IHBB", 0, len(glyphs), 3, 0))

    a.label("pr_cmap_ulist")
    for d in deltas:
        a.emit(struct.pack("<H", d))
    a.align(4)

    a.label("pr_glyph_dsc")
    a.emit(b"\x00" * 8)
    bmp_blob = bytearray()
    for _cp, adv, bw, bh, ox, oy, raw in glyphs:
        bidx = len(bmp_blob)
        w0 = ((adv * 16) << 20) | (bidx & 0xFFFFF)
        a.emit(struct.pack("<IBBbb", w0, bw, bh, ox, oy))
        bmp_blob.extend(raw)

    a.label("pr_glyph_bmp")
    a.emit(bytes(bmp_blob))
    a.align(4)
    blob = a.build()
    if len(blob) > PRESET_FONT_SIZE:
        raise ValueError("X3 预设中文字库 %d B 超出 0x080F0000 预留区 %d B" % (len(blob), PRESET_FONT_SIZE))
    return blob


def preset_patched_regions(spec, preset_page_id: int = 15, *, led_mgr: bool = False) -> list[tuple[int, bytes, bytes, str]]:
    """返回 X3 预设模块的全部补丁区间（下拉 2×2 钩子 + 4 页滚轮焦点组钩子 + 0x080F4000 引擎/UI + 0x080F0000 字库）。"""
    from families.x3_family import _Asm

    if not has_preset(spec):
        return []
    cfg = _X3_PRESET_MODELS[spec.device_id]
    code, layout = build_preset_injection(spec, preset_page_id=preset_page_id, led_mgr=led_mgr)
    font_blob = build_preset_font_blob(spec)
    qp_bl_orig = _Asm(cfg["qp_tail_bl"])
    qp_bl_orig.bl(spec.lv_obj_set_bg_color)
    qp_bl_new = _Asm(cfg["qp_tail_bl"])
    qp_bl_new.bl(layout["qp_preset_pill_hook"])
    enc_bw = _Asm(cfg["enc_hook"])
    enc_bw.b_w(layout["hook_preset_enc"])
    return [
        (cfg["qp_lock_w"], bytes.fromhex("4ff48470"), bytes.fromhex("4ff06c00"),
         "qp_build(0x%08X): 锁屏按钮宽度 264->108，腾出 2×2 右下角 108×108 预设大圆钮位" % cfg["qp_lock_w"]),
        (cfg["qp_tail_bl"], qp_bl_orig.build(), qp_bl_new.build(),
         "qp_build(0x%08X): BL -> 下拉快捷栏 2×2 右下角 108×108「预设 / Preset」大圆钮" % cfg["qp_tail_bl"]),
        (cfg["enc_hook"], bytes.fromhex("0e2c7bd2"), enc_bw.build(),
         "set_enc_group_rebuild(0x%08X): B.W -> 4 页自定义滚轮焦点组(LED/KEY/Preset/TTL) + Case0 越界保护"
         % cfg["enc_hook"]),
        (PRESET_INJ_BASE, b"\xff" * len(code), code,
         "空闲闪存 0x%08X 4 槽位 A/B 原子预设引擎 + Page %d AMOLED UI/滚轮（%d/%d B）"
         % (PRESET_INJ_BASE, preset_page_id, len(code), PRESET_INJ_SIZE)),
        (PRESET_FONT_BASE, b"\xff" * len(font_blob), font_blob,
         "空闲闪存 0x%08X 7 字 4bpp 抗锯齿中文字库 font_preset_cn（%d/%d B）"
         % (PRESET_FONT_BASE, len(font_blob), PRESET_FONT_SIZE)),
    ]


def detect_preset_from_image(spec, patched: bytes) -> bool:
    o = PRESET_INJ_BASE - spec.base
    return 0 <= o and (o + 4) <= len(patched) and patched[o:o + 4] == PRESET_HDR_MAGIC


def verify_preset_suite(spec, patched: bytes, preset_page_id: int = 15, *, led_mgr: bool = False, exhaustive=False) -> list[tuple[bool, str]]:
    """对 X3 4 槽位预设引擎执行离线全链路 Unicorn 真实机器码仿真验证。"""
    results: list[tuple[bool, str]] = []
    if not has_preset(spec) or not detect_preset_from_image(spec, patched):
        return results

    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R9, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
    )
    from families import x3_family

    cfg = _X3_PRESET_MODELS[spec.device_id]
    _code, lo = build_preset_injection(spec, preset_page_id=preset_page_id, led_mgr=led_mgr)

    # 1) 校验 7 字 4bpp 中文字库 + fallback 原版 font_cn 完整覆盖全部预设中文字符
    pr_chars = x3_family.parse_lv_font_chars(patched, lo["font_preset_cn"], spec.base)
    cn_chars = x3_family.parse_lv_font_chars(patched, spec.font_cn_addr, spec.base)
    all_cn = pr_chars | cn_chars
    need_cn = "预设保存读取删除空"
    miss = [c for c in need_cn if ord(c) not in all_cn]
    results.append((
        len(miss) == 0,
        "X3 预设 4bpp 中文字库覆盖校验（7 新增字形 + fallback 原版 font_cn，缺失=%r，占用=%d/%d B）"
        % (miss, lo["size"], PRESET_INJ_SIZE),
    ))

    # 2) 构建 Unicorn ARM Cortex-M4 仿真器（含虚拟 AT32 双 2KB NOR Flash 扇区 + LVGL 桩）
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(x3_family.UC_FLASH_ALIGN, x3_family.UC_FLASH_SIZE)
    uc.mem_map(x3_family.UC_RAM, x3_family.UC_RAM_SIZE)
    uc.mem_map(x3_family.UC_PERIPH, x3_family.UC_PERIPH_SIZE)
    uc.mem_write(spec.base, patched)
    uc.mem_write(PRESET_SECTOR_A, b"\xFF" * 0x1000)
    # 哨兵保护 0x080F7000 IAP 扇区与 0x080F7800 原版配置扇区
    iap_canary = b"\xC3\x3C" * 0x800
    uc.mem_write(0x080F7000, iap_canary)

    state = {
        "unlocked": False, "erased": [], "oob": False, "bank2_src": False,
        "save_wrap_cnt": 0, "qp_set_cnt": 0, "ret_main_cnt": 0, "ret_multi_cnt": 0,
        "next_obj": 0x20030000, "cards": [], "lbls": [], "cbs": [], "bg_calls": [],
        "enc_added": [], "enc_focused": [], "focus_bdr_w": [],
    }
    stubs = {
        cfg["flash_unlock"]: "f_unlock",
        cfg["flash_lock"]: "f_lock",
        cfg["flash_sector_erase"]: "f_erase",
        cfg["flash_write_bytes"]: "f_write",
        spec.save_wrap: "save_wrap",
        cfg["qp_set_cb"]: "qp_set_cb",
        cfg["ret_main"]: "ret_main",
        cfg["ret_multi"]: "ret_multi",
        cfg["lv_group_add_obj"]: "grp_add",
        cfg["lv_group_focus_obj"]: "grp_focus",
        spec.obj_card_fn: "obj_card",
        spec.obj_rect_fn: "obj_rect",
        spec.lbl_create_fn: "lbl_create",
        spec.lv_obj_set_bg_color: "set_bg",
        spec.lv_obj_set_bg_opa: "set_opa",
        spec.lv_obj_set_radius: "set_rad",
        spec.lv_obj_set_border_color: "set_bdr_c",
        spec.lv_obj_set_border_opa: "set_bdr_o",
        spec.lv_obj_set_border_width: "set_bdr_w",
        spec.lv_obj_set_text_color: "set_txt_c",
        spec.lv_obj_clear_flag: "clr_flag",
        spec.lv_color_rgb: "color_rgb",
        spec.lv_color_white: "color_white",
        spec.lv_obj_add_event_cb: "add_cb",
        spec.lv_label_set_text: "set_text",
    }
    for sa in stubs:
        uc.mem_write(sa, b"\x70\x47")

    def on_stub(u, addr, sz, ud):
        tag = stubs.get(addr)
        if tag == "f_unlock":
            state["unlocked"] = True
        elif tag == "f_lock":
            state["unlocked"] = False
        elif tag == "f_erase":
            sec = u.reg_read(UC_ARM_REG_R0)
            if (not state["unlocked"]) or sec not in (PRESET_SECTOR_A, PRESET_SECTOR_B):
                state["oob"] = True
            else:
                u.mem_write(sec, b"\xFF" * 0x800)
                state["erased"].append(sec)
            u.reg_write(UC_ARM_REG_R0, 3)
        elif tag == "f_write":
            dst = u.reg_read(UC_ARM_REG_R0)
            src = u.reg_read(UC_ARM_REG_R1)
            cnt = u.reg_read(UC_ARM_REG_R2)
            if state.get("remaining") is not None:
                cnt = min(cnt, state["remaining"])
                state["remaining"] -= cnt
            if src >= 0x08080000 and src < 0x08100000:
                state["bank2_src"] = True
            if (not state["unlocked"] or not state["erased"]
                    or not state["erased"][-1] <= dst <= dst + cnt <= state["erased"][-1] + 352):
                state["oob"] = True
            else:
                cur = bytes(u.mem_read(dst, cnt))
                nw = bytes(u.mem_read(src, cnt))
                u.mem_write(dst, bytes(x & y for x, y in zip(cur, nw)))
            u.reg_write(UC_ARM_REG_R0, 1)
        elif tag == "save_wrap":
            state["save_wrap_cnt"] += 1
        elif tag == "qp_set_cb":
            state["qp_set_cnt"] += 1
        elif tag == "ret_main":
            state["ret_main_cnt"] += 1
        elif tag == "ret_multi":
            state["ret_multi_cnt"] += 1
        elif tag in ("obj_card", "obj_rect"):
            obj = state["next_obj"]
            state["next_obj"] += 0x40
            sp_v = u.reg_read(UC_ARM_REG_SP)
            w, h = struct.unpack_from("<II", u.mem_read(sp_v, 8), 0)
            state["cards"].append((tag, u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R2), u.reg_read(UC_ARM_REG_R3), w, h, obj))
            u.reg_write(UC_ARM_REG_R0, obj)
        elif tag == "lbl_create":
            sp_v = u.reg_read(UC_ARM_REG_SP)
            fnt_p, _col, txt_p = struct.unpack_from("<III", u.mem_read(sp_v, 12), 0)
            raw_s = bytes(u.mem_read(txt_p, 24)).split(b"\x00")[0].decode("utf-8", "replace")
            obj = state["next_obj"]
            state["next_obj"] += 0x40
            state["lbls"].append((u.reg_read(UC_ARM_REG_R0), fnt_p, raw_s))
            u.reg_write(UC_ARM_REG_R0, obj)
        elif tag == "set_text":
            value = bytes(u.mem_read(u.reg_read(UC_ARM_REG_R1), 16)).split(b"\0")[0]
            state.setdefault("messages", []).append(value)
        elif tag == "set_bg":
            state["bg_calls"].append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)))
        elif tag == "color_rgb":
            r, g, b = u.reg_read(UC_ARM_REG_R0) & 0xFF, u.reg_read(UC_ARM_REG_R1) & 0xFF, u.reg_read(UC_ARM_REG_R2) & 0xFF
            u.reg_write(UC_ARM_REG_R0, (r << 16) | (g << 8) | b)
        elif tag == "color_white":
            u.reg_write(UC_ARM_REG_R0, 0xFFFFFF)
        elif tag == "add_cb":
            state["cbs"].append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_R3)))
        elif tag == "grp_add":
            state["enc_added"].append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)))
        elif tag == "grp_focus":
            state["enc_focused"].append(u.reg_read(UC_ARM_REG_R0))
        elif tag == "set_bdr_w":
            if u.reg_read(UC_ARM_REG_R2) == 4:
                state["focus_bdr_w"].append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1)))

    for sa in stubs:
        uc.hook_add(UC_HOOK_CODE, on_stub, begin=sa, end=sa)

    def call(fn_addr: int, *args: int, max_ins: int = 500000) -> int:
        uc.reg_write(UC_ARM_REG_SP, x3_family.UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, x3_family.UC_SENTINEL | 1)
        for ri, rv in enumerate(args):
            uc.reg_write([UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3][ri], rv)
        uc.emu_start(fn_addr | 1, x3_family.UC_SENTINEL, count=max_ins)
        assert uc.reg_read(UC_ARM_REG_PC) == x3_family.UC_SENTINEL
        assert uc.reg_read(UC_ARM_REG_SP) == x3_family.UC_STACK, "SP 不平衡!"
        return uc.reg_read(UC_ARM_REG_R0)

    # 2a) CRC-16/CCITT-FALSE 精确校验
    crc_buf = 0x20020000
    test_msg = b"123456789GodoxX3Preset!"
    uc.mem_write(crc_buf, test_msg)
    got_crc = call(lo["preset_crc16"], crc_buf, len(test_msg))
    want_crc = crc16_ccitt(test_msg)
    crc_ok = (got_crc == want_crc)

    # Fixed independent expectations. Compare the on-device write trace,
    # page format, reserved groups and all non-lighting settings.
    ab_det = []

    def require(ok, cause):
        if not ok:
            ab_det.append(cause)

    def commit(slot, save=1):
        return call(lo["preset_commit_slot"], slot, save)

    def recall(slot):
        return call(lo["preset_load_slot"], slot)

    def active():
        addr = call(lo["preset_find_active"])
        return addr, uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)

    inputs = (0, 1, 2, 3, 4, 5, 7, 8, 9)
    scene = bytearray(96)
    for i in inputs:
        scene[6*i:6*i+6] = bytes([int(i == 0), 23 + i, 30, 0xC0, 0x8A, i % 2])
    scene[6*6:7*6] = b"\1\x31\x20\xc0\xa0\1"  # numeric 0 is reserved
    uc.mem_write(spec.grp_ram, bytes(scene))
    uc.mem_write(spec.min_power_ram, b"\x46")
    uc.mem_write(0x20000062, bytes([50, 0]))
    uc.mem_write(spec.channel_ram, b"\x15")
    uc.mem_write(spec.id_ram, b"\x25")
    require(crc_ok and not any(active()), "initial CRC and empty journal")
    detail = 0x2005FDD0
    has_detail = led_mgr and bytes(uc.mem_read(0x080F5118, 4)) == b"\x01\0\0\0"
    if has_detail:
        uc.mem_write(detail + 7, bytes([105]))
        uc.mem_write(detail + 17, bytes([43]))
    require(commit(0) == 1 and active() == (PRESET_SECTOR_A, 1, 1), "save P1")
    raw = bytes(uc.mem_read(PRESET_SECTOR_A, 352))
    require(raw[0:6] == b"P4\x03\x00\x01\x09" and raw[62:64] == b"\x32\x00"
            and raw[8:62] == b"".join(scene[6*i:6*i+6] for i in inputs)
            and raw[336:346] == b"PSR4\x01\x00\x00\x00\x01\x00"
            and raw[346:348] == struct.pack("<H", crc16_ccitt(raw[:346]))
            and raw[348:] == b"ZZ\xa5Z", "unexpected scene layout")
    blocked = bytes(uc.mem_read(PRESET_SECTOR_A, 0x1000))
    for slot in (4, 5, 6, 7, 255):
        require(not commit(slot) and not recall(slot), "retired slot")
    for i in ((3, 4) if spec.device_id == "x3n" else ()) + (5, 7, 8, 9):
        uc.mem_write(spec.grp_ram + i * 6, b"\1")
        require(not commit(1), f"TTL allowed on manual group {i}")
        uc.mem_write(spec.grp_ram + i * 6, b"\0")
    uc.mem_write(0x20000034, b"\x80")
    require(not commit(2) and not recall(0), "Multi was overwritten")
    uc.mem_write(0x20000034, b"\x00")
    require(blocked == bytes(uc.mem_read(PRESET_SECTOR_A, 0x1000)), "invalid input wrote flash")
    uc.mem_write(spec.grp_ram, bytes(96))
    uc.mem_write(spec.grp_ram + 9 * 6, b"\x00\x2b\x1e\xc0\x8a\1")
    require(commit(3) == 1 and active() == (PRESET_SECTOR_B, 2, 9), "save P4")
    # A short write at either call must leave B and the active mask intact.
    for cut in (range(352) if exhaustive else (0, 83, 335, 347, 348, 351)):
        state["remaining"] = cut
        require(not commit(2) and active() == (PRESET_SECTOR_B, 2, 9)
                and not state["unlocked"], f"interruption {cut}")
    state["remaining"] = None
    require(commit(2) == 1 and active() == (PRESET_SECTOR_A, 3, 13), "save P3")
    good = bytes(uc.mem_read(PRESET_SECTOR_A, 352))
    for offset in (range(352) if exhaustive else (0, 33, 159, 335, 340, 346, 351)):
        uc.mem_write(PRESET_SECTOR_A + offset, bytes([good[offset] ^ 1]))
        require(active() == (PRESET_SECTOR_B, 2, 9), f"damaged page {offset}")
        uc.mem_write(PRESET_SECTOR_A + offset, good[offset:offset+1])

    # Save is never an implicit load. The new controller keeps its own
    # contact mode, protocol, power limits, channel, pairing and UI settings.
    local = (spec.channel_ram, spec.id_ram, spec.id_off_flag_ram, spec.ram_dist,
             0x20000058, cfg["sync_2nd_bak"], 0x20000059, 0x20000034, spec.multi_power_ram,
             0x20000066, 0x20000067, cfg["glob_mod"], spec.min_power_ram,
             spec.step_mode_ram, spec.dec_mode_ram, 0x2000006B, 0x20000032,
             0x2000005A, spec.persisted_key_ram, spec.save_shadow_ram + 0x6F,
             spec.save_shadow_ram + 0x6E, spec.save_shadow_ram + 0x70, spec.ui_busy_ram + 3)
    for addr, value in zip(local, (7, 53, 1, 1, 1, 1, 1, 5, 45, 9, 13, 1, 80,
                                  1, 1, 2, 1, 1, 1, 1, 1, 43, 0)):
        uc.mem_write(addr, bytes([value]))
    expected = [uc.mem_read(addr, 1)[0] for addr in local]
    uc.mem_write(0x20000062, b"\x55\x01")
    before = bytes([0x77] * 96)
    uc.mem_write(spec.grp_ram, before)
    require(not recall(1) and bytes(uc.mem_read(spec.grp_ram, 96)) == before, "empty recall")
    uc.mem_write(detail, bytes(48))
    require(recall(0) == 1, "recall P1")
    if has_detail:
        require(uc.mem_read(detail + 7, 1)[0] == 105 and uc.mem_read(detail + 17, 1)[0] == 43
                and bytes(uc.mem_read(detail + 20, 4)) == b"\x80\0\x80\0", "per-group lens/CCT")
    got = bytes(uc.mem_read(spec.grp_ram, 96))
    require(all(got[6*i:6*i+6] == (scene if i in inputs else before)[6*i:6*i+6]
                for i in range(16)), "visible and reserved groups")
    require([uc.mem_read(addr, 1)[0] for addr in local] == expected and
            bytes(uc.mem_read(0x20000062, 2)) == b"\x32\x00", "device preference leak")
    require(commit(2, 0) and not recall(2) and active() == (PRESET_SECTOR_B, 4, 9)
            and recall(3) and recall(0), "delete isolation")
    require(not state["oob"] and not state["bank2_src"] and not state["unlocked"]
            and bytes(uc.mem_read(0x080F7000, 0x1000)) == iap_canary, "protected storage")
    results.append((
        not ab_det,
        "Unicorn X3 P1–P4 双区存取、写后校验、掉电回退、九组与设备设置隔离"
        + ("" if not ab_det else " 失败 " + ", ".join(ab_det[:4])),
    ))

    # 3) UI 路由、下拉快捷胶囊与 Page 16 交互回调实测
    ui_ok = True
    ui_det: list[str] = []
    # 3a) qp_preset_pill_hook：校验锁屏钮已缩窄为 108px，并保留 r4/r9/sp、补调 lv_obj_set_bg_color、
    #     在 r9 2×2 右下角创建 108×108 预设大圆钮 (208, 184, 108, 108)
    lock_w_off = cfg["qp_lock_w"] - spec.base
    if patched[lock_w_off:lock_w_off + 4] != bytes.fromhex("4ff06c00"):
        ui_ok = False
        ui_det.append("qp_lock_w mismatch @0x%08X=%s" % (cfg["qp_lock_w"], patched[lock_w_off:lock_w_off + 4].hex()))
    state["cards"].clear(); state["lbls"].clear(); state["cbs"].clear(); state["bg_calls"].clear()
    uc.mem_write(spec.ui_busy_ram + 3, bytes([0]))  # 中文模式
    uc.reg_write(UC_ARM_REG_R4, 0x2003AAAA)
    uc.reg_write(UC_ARM_REG_R9, 0x20039999)
    uc.reg_write(UC_ARM_REG_R0, 0x2003AAAA)
    uc.reg_write(UC_ARM_REG_R1, 0xFFFFFF)
    uc.reg_write(UC_ARM_REG_R2, 0)
    uc.reg_write(UC_ARM_REG_SP, x3_family.UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, x3_family.UC_SENTINEL | 1)
    uc.emu_start(lo["qp_preset_pill_hook"] | 1, x3_family.UC_SENTINEL, count=20000)
    if (uc.reg_read(UC_ARM_REG_R4) != 0x2003AAAA or uc.reg_read(UC_ARM_REG_SP) != x3_family.UC_STACK
            or (0x2003AAAA, 0xFFFFFF) not in state["bg_calls"]
            or not any(c[1] == 0x20039999 and c[2] == 208 and c[3] == 184 and c[4] == 108 and c[5] == 108 for c in state["cards"])
            or not any(t[2] == "预设" and t[1] == lo["font_preset_cn"] for t in state["lbls"])):
        ui_ok = False
        ui_det.append("qp_pill fail cards=%r lbls=%r" % (state["cards"], state["lbls"]))

    # 3b) qp_preset_cb(LV_EVENT_CLICKED=7)：调用 qp_set_cb，置 from_drawer=1 与 page=preset_page_id
    ev_a = 0x20021000
    uc.mem_write(ev_a, struct.pack("<IIII", 0, 0, 7, 0))
    state["qp_set_cnt"] = 0
    call(lo["qp_preset_cb"], ev_a)
    if (state["qp_set_cnt"] != 1
            or uc.mem_read(PRESET_STATE_RAM + 2, 1)[0] != 1
            or uc.mem_read(spec.ui_busy_ram, 1)[0] != preset_page_id
            or uc.mem_read(cfg["ui_page_redraw_flag"], 1)[0] != 1):
        ui_ok = False
        ui_det.append("qp_cb fail")

    # Four 166 x 126 cards, two rows and a separate confirmation action.
    state["cards"].clear(); state["lbls"].clear(); state["cbs"].clear(); state["focus_bdr_w"].clear()
    call(lo["build_preset_page"], 0x20038888)
    txts = [x[2] for x in state["lbls"]]
    boxes = [card[2:4] for card in state["cards"] if card[4:6] == (166, 126)]
    if (not {"预设", "读取", "保存", "删除", "P1\nABCDEF\n123", "P2 空", "P3 空", "P4\n3"}.issubset(txts)
            or boxes != [(14, 72), (188, 72), (14, 208), (188, 208)]
            or len(state["focus_bdr_w"]) != 8 or any(w != 3 for _, w in state["focus_bdr_w"])):
        ui_ok = False
        ui_det.append("page txts=%r boxes=%r" % (txts, boxes))

    def click(index):
        uc.mem_write(ev_a, struct.pack("<IIII", 0, 0, 7, index))
        call(lo["preset_page_cb"], ev_a)

    last = active()
    for button, prompt in ((10, b"Save?"), (11, b"Delete?")):
        click(0)
        click(button)
        click(button)
        if state.get("messages", [])[-2:] != [prompt, b"OK"] or active() != last:
            ui_ok = False
            ui_det.append("premature write or missing prompt")
        click(1)
        if uc.mem_read(PRESET_STATE_RAM + 3, 1)[0] or active() != last:
            ui_ok = False
            ui_det.append("cancel wrote flash")
    click(1)
    click(10)
    click(9)
    if active()[1:] != (5, 11):
        ui_ok = False
        ui_det.append("confirm save")
    click(11)
    click(9)
    if active()[1:] != (6, 9):
        ui_ok = False
        ui_det.append("confirm delete")

    # 3d) preset_page_cb(LV_EVENT_CLICKED=7)：选中 Slot 0 -> 点 Load -> 恢复并调用 ret_main(0)，且确认 SHORT_CLICKED(4) 不重复触发
    uc.mem_write(spec.ui_busy_ram + 0xB, b"\x00")
    uc.mem_write(PRESET_STATE_RAM, bytes([3]))
    uc.mem_write(ev_a, struct.pack("<IIII", 0, 0, 4, 0))  # code=4 不应重复触发
    call(lo["preset_page_cb"], ev_a)
    if uc.mem_read(PRESET_STATE_RAM, 1)[0] != 3:
        ui_ok = False
        ui_det.append("cb double-fire on code=4")
    uc.mem_write(ev_a, struct.pack("<IIII", 0, 0, 7, 0))  # uid=0 (Slot 0, LV_EVENT_CLICKED=7)
    call(lo["preset_page_cb"], ev_a)
    uc.mem_write(ev_a, struct.pack("<IIII", 0, 0, 7, 9))  # uid=9 (Load)
    state["ret_main_cnt"] = 0
    call(lo["preset_page_cb"], ev_a)
    if uc.mem_read(PRESET_STATE_RAM, 1)[0] != 0 or state["ret_main_cnt"] != 1:
        ui_ok = False
        ui_det.append("cb load fail sel=%d rm=%d" % (uc.mem_read(PRESET_STATE_RAM, 1)[0], state["ret_main_cnt"]))

    # 3e) hook_preset_enc：验证 Page 5 原样跳回 tbb、Page 16 将 8 按钮全部加入滚轮焦点组并聚焦选中槽
    fake_grp = 0x20035555
    uc.mem_write(cfg["enc_grp_ptr"], struct.pack("<I", fake_grp))
    uc.mem_write(PRESET_STATE_RAM, bytes([3]))  # 选中 Slot 3 (P4)
    # 模拟 set_enc_group_rebuild 栈帧 push {r4,r5,r6,r7,r8,lr} (24B)
    sp_frame = x3_family.UC_STACK - 24
    uc.mem_write(sp_frame, struct.pack("<6I", 0, 0, 0, 0, 0, x3_family.UC_SENTINEL | 1))
    state["enc_added"].clear(); state["enc_focused"].clear()
    uc.reg_write(UC_ARM_REG_SP, sp_frame)
    uc.reg_write(UC_ARM_REG_R4, preset_page_id)
    uc.reg_write(UC_ARM_REG_R5, cfg["enc_grp_ptr"])
    uc.emu_start(cfg["enc_hook"] | 1, x3_family.UC_SENTINEL, count=20000)
    slot3_obj = struct.unpack_from("<I", bytes(uc.mem_read(PRESET_STATE_RAM + 0x0C + 3 * 4, 4)), 0)[0]
    enc_ok = (
        uc.reg_read(UC_ARM_REG_SP) == x3_family.UC_STACK
        and len(state["enc_added"]) == 8
        and all(g == fake_grp and o != 0 for g, o in state["enc_added"])
        and state["enc_focused"] == [slot3_obj]
    )
    # Case 0 (r4=0) 退出 Page 16 回设置网格时必须把 last_page (16) 安全钳位到 13 再回跳 tbb
    uc.mem_write(spec.ui_busy_ram + 4, bytes([preset_page_id]))
    uc.reg_write(UC_ARM_REG_SP, sp_frame)
    uc.reg_write(UC_ARM_REG_R4, 0)
    uc.reg_write(UC_ARM_REG_R5, cfg["enc_grp_ptr"])
    uc.emu_start(cfg["enc_hook"] | 1, cfg["enc_hook"] + 4, count=40)
    if (uc.reg_read(UC_ARM_REG_PC) & ~1) != (cfg["enc_hook"] + 4) or uc.mem_read(spec.ui_busy_ram + 4, 1)[0] != 13:
        enc_ok = False
    # Page 5 (< 14) 必须无条件跳回 enc_hook + 4 (tbb)
    uc.reg_write(UC_ARM_REG_SP, sp_frame)
    uc.reg_write(UC_ARM_REG_R4, 5)
    uc.reg_write(UC_ARM_REG_R5, cfg["enc_grp_ptr"])
    uc.emu_start(cfg["enc_hook"] | 1, cfg["enc_hook"] + 4, count=20)
    if (uc.reg_read(UC_ARM_REG_PC) & ~1) != (cfg["enc_hook"] + 4):
        enc_ok = False
    if not enc_ok:
        ui_ok = False
        ui_det.append("enc_wheel fail added=%d foc=%r want=0x%X"
                      % (len(state["enc_added"]), [hex(x) for x in state["enc_focused"]], slot3_obj))

    results.append((
        ui_ok,
        "Unicorn X3 Page %d 预设触屏/滚轮 8 按钮焦点组 + 下拉快捷胶囊全链路实测（中文字库/P1..P4/滚轮聚焦/加载直返主屏）%s"
        % (preset_page_id, "" if ui_ok else " 失败: " + "; ".join(ui_det[:3])),
    ))

    return results
