# -*- coding: utf-8 -*-
"""Godox X3 全 6 款（C/S/N/F/O/L）8 槽位 A/B 原子预设保存/读取/删除引擎。

架构设计（对齐 X3 Pro 8 槽预设体验，并修复 X3 Pro 误覆写语言/亮度与无 CRC 的原版缺陷）：
1. **独立零冲突 Flash 区**：
   - 代码 + 7 字 4bpp 抗锯齿中文字库（预/保/存/读/删/除/空，fallback->原版 font_cn）：
     ``0x080F4000..0x080F4FFF``（4 KB，全 6 款原版 100% 全 0xFF 空白，零冲突）；
   - 运行时预设存储区：双 2 KB 独立扇区 ``0x080F6000`` (Sector A) & ``0x080F6800`` (Sector B)，
     A/B 乒乓原子写入（Footer 魔数 ``PRS3`` + 单调 ``gen`` + ``hdr_crc16`` + 末字节提交 ``0x5A``），
     任意写入瞬间断电自动回退至完好的上一代扇区，绝不触碰 ``0x080F7000`` IAP 标志与 ``0x080F7800`` 原版设置区；
   - 搬运缓冲使用 128 B 栈缓冲（RAM），彻底规避 AT32 Bank 2 同 Bank 读-写总线冲突。
2. **保存内容（96 B 分组 + 20 B 拍摄场景参数，严格隔离系统/加密参数）**：
   - 16 组 × 6 B ``grp_ram``（Mode / M 功率[完整支持 1/1024..1/8192 & 1.1/1..1.3/1] / TTL FEC / 显示开关掩码 / 造型灯 / PROP）；
   - 20 B 全局拍摄场景参数（CH / ID / id_off / dist / sync / sync_2nd / shoot / multi 4B / glob_mod / min_power / step / disp_fmt / tcm_head / glob_zoom / zoom_auto / legacy_hs / app_sub）；
   - 严禁覆写屏幕亮度、系统语言、锁屏、自动休眠、蜂鸣器、拨轮方向、``KEY_ON``、``AR_ON`` 与 ``AR_EPOCH``。
3. **双触屏入口（设置网格 + 下拉快捷栏一键直达）**：
   - 设置网格追加独立格 ``PRE / 预设 (Preset)``（Page 16）；
   - 下拉快捷栏 ``qp_build`` 上方卡片改组为对称 2×2 大圆钮网格（原版锁屏按钮宽度由 ``264`` 收缩为 ``108`` 居中左移，右下角腾出与原版 3 钮完全等大的 ``108×108`` 圆形快捷按钮 ``预设 / Preset``），零重叠且触控高度由 ``42px`` 扩至 ``108px``，按 ``<`` 或加载后直返主屏/频闪屏；
   - 加载完成后自动调用 ``save_wrap()`` 持久化当前状态，主循环 ``rf_diff_sync`` 自动重配 CC2500 并广播差异分组。
"""
from __future__ import annotations

import base64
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
#   +0x0C..+0x28: slot_btns[0..7] +0x2C: btn_save (u32)      +0x30: btn_back (u32)
#   +0x40..+0x5C: slot_lbls[0..7] +0x60: lbl_load (u32)      +0x64: lbl_save (u32)      +0x68: lbl_del (u32)

PRESET_HDR_MAGIC = b"PR\x01\x08"
PRESET_SECTOR_MAGIC = 0x50525333  # "3SRP" LE
PRESET_SLOT_MAGIC = 0x3350        # 'P', '3' LE
PRESET_COMMIT_BYTE = 0x5A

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


def _global_scene_addrs(spec, cfg: dict[str, int]) -> list[int]:
    """20 个随预设保存/恢复的拍摄场景全局字节地址（严格排除亮度/语言/锁屏/休眠/KEY/AR）。"""
    return [
        spec.channel_ram,          # 0: CH (1..32)
        spec.id_ram,               # 1: ID (0..99)
        spec.id_off_flag_ram,      # 2: id_off_flag
        spec.ram_dist,             # 3: dist (0=1-100m, 1=0-30m)
        0x20000058,                # 4: sync_mode
        cfg["sync_2nd_bak"],       # 5: sync_2nd_bak
        0x20000059,                # 6: shoot_mode
        0x20000034,                # 7: multi_mask (bit7=Multi ON, bits0..4=A..E)
        spec.multi_power_ram,      # 8: multi_pwr
        0x20000066,                # 9: multi_times
        0x20000067,                # 10: multi_hz
        cfg["glob_mod"],           # 11: glob_mod
        spec.min_power_ram,        # 12: min_power
        spec.step_mode_ram,        # 13: step_mode
        spec.dec_mode_ram,         # 14: disp_fmt
        0x2000006B,                # 15: tcm_head
        0x20000062,                # 16: glob_zoom
        0x20000063,                # 17: zoom_auto
        0x20000032,                # 18: legacy_hs
        0x2000005A,                # 19: app_sub
    ]


def _lsls_reg(a, rdn: int, rm: int) -> None:
    """Thumb-1 LSLS Rdn, Rm (0x4080 | (rm<<3) | rdn)."""
    a.emit(struct.pack("<H", 0x4080 | ((rm & 7) << 3) | (rdn & 7)))


def build_preset_injection(spec, preset_page_id: int = 16) -> tuple[bytes, dict]:
    """构建 X3 8 槽位预设引擎 + Page 16 UI + 下拉快捷按钮 + 7 字 4bpp 中文字库（0x080F4000 起）。"""
    from families.x3_family import _Asm, _emit_addr

    if not has_preset(spec):
        raise ValueError("%s 尚未配置 X3 预设参数" % spec.device_id)
    cfg = _X3_PRESET_MODELS[spec.device_id]
    g_addrs = _global_scene_addrs(spec, cfg)
    assert len(g_addrs) == 20

    a = _Asm(PRESET_INJ_BASE)

    # 0) 4B 识别头（离线 verify 与状态检测用）
    a.label("preset_hdr")
    a.emit(PRESET_HDR_MAGIC)

    # -------------------------------------------------------------------------
    # 1) preset_crc16(r0=ptr, r1=len) -> r0=crc16 (CRC-16/CCITT-FALSE)
    # -------------------------------------------------------------------------
    a.label("preset_crc16")
    a.push(0x30, lr=True)                 # push {r4, r5, lr}
    a.movw(2, 0xFFFF)
    a.movw(5, 0x1021)
    a.cmp_imm(1, 0); a.beq("crc_done")
    a.label("crc_blp")
    a.ldrb(3, 0, 0); a.adds_imm(0, 0, 1)
    a.lsls_imm(3, 3, 8); a.eors(2, 3)
    a.movs(4, 8)
    a.label("crc_bit")
    a.lsls_imm(2, 2, 1)
    a.lsrs_imm(3, 2, 16)
    a.cmp_imm(3, 0); a.beq("crc_nx")
    a.eors(2, 5)
    a.label("crc_nx")
    a.uxth(2, 2)
    a.subs_imm(4, 4, 1); a.bne("crc_bit")
    a.subs_imm(1, 1, 1); a.bne("crc_blp")
    a.label("crc_done")
    a.mov(0, 2)
    a.pop(0x30, pc=True)

    # -------------------------------------------------------------------------
    # 2) preset_check_sector(r0=sec_addr) -> r0=gen (0 if invalid)
    # -------------------------------------------------------------------------
    a.label("preset_check_sector")
    a.push(0x30, lr=True)                 # push {r4, r5, lr}
    a.movw(1, 0x0400); a.adds_reg(4, 0, 1)  # r4 = footer
    a.ldr(0, 4, 0)
    _emit_addr(a, 1, PRESET_SECTOR_MAGIC)
    a.cmp_reg(0, 1); a.bne("pcs_bad")
    a.ldrb(0, 4, 0x0C); a.cmp_imm(0, PRESET_COMMIT_BYTE); a.bne("pcs_bad")
    a.ldr(5, 4, 4); a.cmp_imm(5, 0); a.beq("pcs_bad")
    a.mov(0, 4); a.movs(1, 10); a.bl("preset_crc16")
    a.ldrh(1, 4, 0x0A); a.cmp_reg(0, 1); a.bne("pcs_bad")
    a.mov(0, 5); a.pop(0x30, pc=True)
    a.label("pcs_bad")
    a.movs(0, 0); a.pop(0x30, pc=True)

    # -------------------------------------------------------------------------
    # 3) preset_find_active() -> r0=sec_addr (0 if none), r1=gen, r2=valid_mask
    # -------------------------------------------------------------------------
    a.label("preset_find_active")
    a.push(0x30, lr=True)
    _emit_addr(a, 0, PRESET_SECTOR_A); a.bl("preset_check_sector"); a.mov(4, 0)
    _emit_addr(a, 0, PRESET_SECTOR_B); a.bl("preset_check_sector"); a.mov(5, 0)
    a.mov(0, 4); a.orrs(0, 5); a.cmp_imm(0, 0); a.bne("pfa_nz")
    a.movs(0, 0); a.movs(1, 0); a.movs(2, 0); a.pop(0x30, pc=True)
    a.label("pfa_nz")
    a.cmp_reg(5, 4); a.bhi("pfa_b")
    _emit_addr(a, 0, PRESET_SECTOR_A); a.mov(1, 4); a.b_w("pfa_mask")
    a.label("pfa_b")
    _emit_addr(a, 0, PRESET_SECTOR_B); a.mov(1, 5)
    a.label("pfa_mask")
    a.movw(3, 0x0408); a.adds_reg(3, 0, 3); a.ldrb(2, 3, 0)
    a.pop(0x30, pc=True)

    # -------------------------------------------------------------------------
    # 4) preset_commit_slot(r0=slot[0..7], r1=is_save[0/1]) -> r0=1/0
    #    A/B 乒乓双扇区原子提交 + 128 B 栈缓冲规避 AT32 Bank 2 同 Bank 读写冲突
    # -------------------------------------------------------------------------
    a.label("preset_commit_slot")
    a.push(0xF8, lr=True)                 # push {r3, r4, r5, r6, r7, lr} (24B)
    a.sub_sp(144)                         # [0..127]=sp_buf, [128]=slot, [132]=is_save, [136]=src_sec, [140]=new_gen
    a.cmp_imm(0, 8); a.bhs_far("pcm_fail")
    a.str_sp(0, 128); a.str_sp(1, 132)

    a.bl("preset_find_active")            # r0=src_sec, r1=old_gen, r2=old_mask
    a.str_sp(0, 136)
    a.adds_imm(1, 1, 1); a.str_sp(1, 140)

    # r6 = new_mask
    a.movs(3, 1); a.ldr_sp(7, 128); _lsls_reg(a, 3, 7)
    a.ldr_sp(7, 132); a.cmp_imm(7, 0); a.beq("pcm_clr")
    a.orrs(2, 3); a.b_w("pcm_m_ok")
    a.label("pcm_clr")
    a.bics(2, 3)
    a.label("pcm_m_ok")
    a.uxtb(6, 2)

    # r5 = dst_sec（A/B 交替）
    _emit_addr(a, 5, PRESET_SECTOR_A)
    a.cmp_reg(0, 5); a.bne("pcm_dst_ok")
    _emit_addr(a, 5, PRESET_SECTOR_B)
    a.label("pcm_dst_ok")

    a.bl(cfg["flash_unlock"])
    a.mov(0, 5); a.bl(cfg["flash_sector_erase"])

    # 循环拷贝/构造 8 个 128 B 槽位（全部经 RAM sp_buf 写入，零同 Bank 冲突）
    a.movs(4, 0)                          # r4 = i (0..7)
    a.label("pcm_slp")
    # 清零 sp_buf[0..127]
    a.mov(0, 13); a.movs(1, 0); a.movs(2, 0)
    a.label("pcm_zlp")
    a.str_reg(2, 0, 1); a.adds_imm(1, 1, 4); a.cmp_imm(1, 128); a.blo("pcm_zlp")

    a.ldr_sp(7, 128); a.cmp_reg(4, 7); a.bne("pcm_copy_old")
    # 当前槽位：Delete 保持全 0；Save 打包 96B grp_ram + 20B globals + CRC16
    a.ldr_sp(7, 132); a.cmp_imm(7, 0); a.beq_far("pcm_wr_slot")
    a.mov(7, 13)                          # r7 = sp_buf
    a.movw(0, PRESET_SLOT_MAGIC); a.strh(0, 7, 0)
    a.movs(0, 1); a.strb_imm(0, 7, 2)     # version = 1
    a.strb_imm(4, 7, 3)                   # slot_id = i
    a.strb_imm(0, 7, 4)                   # valid_flag = 1
    # 拷贝 96 B grp_ram -> sp_buf + 8
    _emit_addr(a, 0, spec.grp_ram)
    a.mov(1, 7); a.adds_imm(1, 1, 8)
    a.movs(2, 0)
    a.label("pcm_glp")
    a.ldrb_reg(3, 0, 2); a.strb_reg(3, 1, 2)
    a.adds_imm(2, 2, 1); a.cmp_imm(2, 96); a.blo("pcm_glp")
    # 拷贝 20 B 全局场景字节 -> sp_buf + 104
    a.addr_label(0, "global_addrs_tbl")
    a.movs(1, 104); a.adds_reg(1, 7, 1)
    a.movs(2, 0)
    a.label("pcm_alp")
    a.lsls_imm(3, 2, 2); a.ldr_reg(3, 0, 3); a.ldrb(3, 3, 0)
    a.strb_reg(3, 1, 2)
    a.adds_imm(2, 2, 1); a.cmp_imm(2, 20); a.blo("pcm_alp")
    # slot_crc16 覆盖 sp_buf[8..127] (120 B)
    a.mov(0, 7); a.adds_imm(0, 0, 8); a.movs(1, 120); a.bl("preset_crc16")
    a.strh(0, 7, 6)
    a.b_w("pcm_wr_slot")

    a.label("pcm_copy_old")
    a.ldr_sp(0, 136); a.cmp_imm(0, 0); a.beq("pcm_wr_slot")
    a.lsls_imm(1, 4, 7); a.adds_reg(0, 0, 1)  # r0 = src_sec + i*128
    a.mov(1, 13); a.movs(2, 0)
    a.label("pcm_clp")
    a.ldr_reg(3, 0, 2); a.str_reg(3, 1, 2)
    a.adds_imm(2, 2, 4); a.cmp_imm(2, 128); a.blo("pcm_clp")

    a.label("pcm_wr_slot")
    a.lsls_imm(0, 4, 7); a.adds_reg(0, 5, 0)
    a.mov(1, 13); a.movs(2, 128)
    a.bl(cfg["flash_write_bytes"])
    a.adds_imm(4, 4, 1); a.cmp_imm(4, 8); a.blo_far("pcm_slp")

    # 构造 16 B Footer 并最后提交（commit=0x5A）
    a.mov(7, 13)
    _emit_addr(a, 0, PRESET_SECTOR_MAGIC); a.str(0, 7, 0)
    a.ldr_sp(0, 140); a.str(0, 7, 4)      # gen
    a.strb_imm(6, 7, 8)                   # valid_mask
    a.ldr_sp(0, 128); a.strb_imm(0, 7, 9) # last_slot
    a.mov(0, 7); a.movs(1, 10); a.bl("preset_crc16")
    a.strh(0, 7, 10)                      # hdr_crc16
    a.movs(0, PRESET_COMMIT_BYTE); a.strb_imm(0, 7, 12)
    a.movs(0, 0); a.strb_imm(0, 7, 13); a.strb_imm(0, 7, 14); a.strb_imm(0, 7, 15)

    a.movw(0, 0x0400); a.adds_reg(0, 5, 0)
    a.mov(1, 7); a.movs(2, 16)
    a.bl(cfg["flash_write_bytes"])
    a.bl(cfg["flash_lock"])

    _emit_addr(a, 0, PRESET_STATE_RAM)
    a.strb_imm(6, 0, 1)                   # 更新 valid_mask 缓存
    a.movs(0, 1); a.add_sp(144); a.pop(0xF8, pc=True)

    a.label("pcm_fail")
    a.movs(0, 0); a.add_sp(144); a.pop(0xF8, pc=True)

    # -------------------------------------------------------------------------
    # 5) preset_load_slot(r0=slot[0..7]) -> r0=1/0
    #    校验魔数+CRC16 -> 还原 96B grp_ram + 20B 场景参数 -> 钳位 CH/ID -> save_wrap()
    #    严禁触碰语言/亮度/锁屏/KEY_ON/AR_ON/AR_EPOCH！
    # -------------------------------------------------------------------------
    a.label("preset_load_slot")
    a.push(0xF8, lr=True)                 # push {r3..r7, lr} (24B)
    a.cmp_imm(0, 8); a.bhs_far("pld_fail")
    a.mov(4, 0)
    a.bl("preset_find_active")            # r0=src_sec, r1=gen, r2=mask
    a.cmp_imm(0, 0); a.beq_far("pld_fail")
    a.movs(3, 1); _lsls_reg(a, 3, 4); a.ands(3, 2)
    a.cmp_imm(3, 0); a.beq_far("pld_fail")

    a.lsls_imm(1, 4, 7); a.adds_reg(5, 0, 1)  # r5 = slot_ptr
    a.ldrh(0, 5, 0); a.movw(1, PRESET_SLOT_MAGIC)
    a.cmp_reg(0, 1); a.bne_far("pld_fail")
    a.ldrb(0, 5, 4); a.cmp_imm(0, 1); a.bne_far("pld_fail")
    a.mov(0, 5); a.adds_imm(0, 0, 8); a.movs(1, 120); a.bl("preset_crc16")
    a.ldrh(1, 5, 6); a.cmp_reg(0, 1); a.bne_far("pld_fail")

    # 还原 96 B grp_ram
    a.mov(0, 5); a.adds_imm(0, 0, 8)
    _emit_addr(a, 1, spec.grp_ram)
    a.movs(2, 0)
    a.label("pld_glp")
    a.ldrb_reg(3, 0, 2); a.strb_reg(3, 1, 2)
    a.adds_imm(2, 2, 1); a.cmp_imm(2, 96); a.blo("pld_glp")

    # 还原 20 B 全局拍摄场景参数
    a.addr_label(0, "global_addrs_tbl")
    a.movs(1, 104); a.adds_reg(1, 5, 1)
    a.movs(2, 0)
    a.label("pld_alp")
    a.ldrb_reg(6, 1, 2)
    a.lsls_imm(3, 2, 2); a.ldr_reg(3, 0, 3)
    a.strb_imm(6, 3, 0)
    a.adds_imm(2, 2, 1); a.cmp_imm(2, 20); a.blo("pld_alp")

    # 合法性钳位：CH in [1..32], ID in [0..99]
    _emit_addr(a, 0, spec.channel_ram); a.ldrb(1, 0, 0)
    a.cmp_imm(1, 1); a.bhs("pld_ch_lo"); a.movs(1, 1)
    a.label("pld_ch_lo")
    a.cmp_imm(1, 32); a.bls("pld_ch_ok"); a.movs(1, 32)
    a.label("pld_ch_ok")
    a.strb_imm(1, 0, 0)

    _emit_addr(a, 0, spec.id_ram); a.ldrb(1, 0, 0)
    a.cmp_imm(1, 99); a.bls("pld_id_ok"); a.movs(1, 0); a.strb_imm(1, 0, 0)
    a.label("pld_id_ok")

    a.bl(spec.save_wrap)                  # 立即将恢复后的场景持久化至原版 0x080F7800 环形区
    a.movs(0, 1); a.pop(0xF8, pc=True)

    a.label("pld_fail")
    a.movs(0, 0); a.pop(0xF8, pc=True)

    # -------------------------------------------------------------------------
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
    # 7) AMOLED 样式助手 + hlp_refresh_preset_ui()：统一高对比极简风刷新 8 槽卡片及 读/删 按钮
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
    a.ldrb(6, 5, 0)                       # r6 = selected_slot (0..7)
    a.ldrb(7, 5, 1)                       # r7 = valid_mask
    a.movs(4, 0)                          # r4 = i (0..7)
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
    a.adds_imm(4, 4, 1); a.cmp_imm(4, 8); a.blo("rpu_lp")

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
    # 8) build_preset_page(r0=win)：构建 368×448 AMOLED Page 16 预设页（圆返回 + 悬浮标题 + 细线 + 2×4槽 + 读/存/删）
    # -------------------------------------------------------------------------
    a.label("build_preset_page")
    a.push(0xF8, lr=True)                 # push {r3..r7, lr} (24B)
    a.sub_sp(40)                          # [0..11]=args, [12]=card_tmp, [16..31]=str_buf, [32]=src_sec, [36]=valid_mask
    a.mov(4, 0)                           # r4 = win
    _emit_addr(a, 5, PRESET_STATE_RAM)
    a.ldrb(0, 5, 0); a.cmp_imm(0, 8); a.blo("bpp_sel_ok")
    a.movs(0, 0); a.strb_imm(0, 5, 0)
    a.label("bpp_sel_ok")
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

    # 8b) 2 列 × 4 行 槽位网格（P1..P8：已存显示 "P1 CH21"，空槽显示 "P1 空" / "P1 --"）
    a.movs(6, 0)                          # r6 = slot i (0..7)
    a.label("bpp_slp")
    a.movs(0, 166); a.str_sp(0, 0)        # w = 166
    a.movs(0, 58); a.str_sp(0, 4)         # h = 58
    a.movs(2, 14); a.movs(0, 1); a.ands(0, 6); a.cmp_imm(0, 0); a.beq("bpp_sx")
    a.movs(2, 188)                        # col1 x = 188 (12px 中缝，左右 14px 对称)
    a.label("bpp_sx")
    a.lsrs_imm(3, 6, 1); a.movs(0, 68); a.muls(3, 0); a.adds_imm(3, 3, 72)  # y = 72 + row*68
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
    # 已存槽位：读 Flash 中保存的 CH -> "P1 CH21"
    a.ldr_sp(0, 32); a.lsls_imm(1, 6, 7); a.adds_reg(0, 0, 1)
    a.movs(1, 0x68); a.ldrb_reg(0, 0, 1)  # r0 = saved CH (1..32)
    a.movs(1, 10); a.udiv(2, 0, 1)        # r2 = tens
    a.muls(1, 2); a.subs_reg(3, 0, 1)     # r3 = ones
    a.movs(0, ord("C")); a.strb_imm(0, 7, 3)
    a.movs(0, ord("H")); a.strb_imm(0, 7, 4)
    a.movs(0, ord("0")); a.adds_reg(2, 2, 0); a.strb_imm(2, 7, 5)
    a.adds_reg(3, 3, 0); a.strb_imm(3, 7, 6)
    a.movs(0, 0); a.strb_imm(0, 7, 7)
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
    a.adds_imm(6, 6, 1); a.cmp_imm(6, 8); a.blo_far("bpp_slp")

    # 左侧原生白色滑动退出提示条（0, 0xB2, 4, 0x5C）
    a.movs(0, 4); a.str_sp(0, 0); a.movs(0, 0x5C); a.str_sp(0, 4)
    a.mov(0, 4); a.movs(1, 1); a.movs(2, 0); a.movs(3, 0xB2); a.bl(spec.obj_rect_fn); a.str_sp(0, 12)
    a.bl(spec.lv_color_white); a.mov(1, 0); a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
    a.ldr_sp(0, 12); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)

    a.bl("hlp_refresh_preset_ui")
    a.add_sp(40); a.pop(0xF8, pc=True)

    # -------------------------------------------------------------------------
    # 9) preset_page_cb(lv_event_t *e)：通过 e->user_data [r0, #0x0C] 分发 0..7 槽位 / 8 返回 / 9 读 / 10 存 / 11 删
    # -------------------------------------------------------------------------
    a.label("preset_page_cb")
    a.push(0xF8, lr=True)                 # push {r3..r7, lr} (24B)
    a.ldrb(1, 0, 8); a.cmp_imm(1, 7); a.bne_far("pcb_ret")  # LV_EVENT_CLICKED == 7（触屏与滚轮按压均稳定单次触发）
    _emit_addr(a, 1, spec.ui_busy_ram)
    a.ldrb(1, 1, 0xB); a.cmp_imm(1, 0); a.bne_far("pcb_ret")
    a.ldr(4, 0, 0x0C)                     # r4 = e->user_data
    _emit_addr(a, 5, PRESET_STATE_RAM)

    a.cmp_imm(4, 8); a.bhs("pcb_act")
    # 0..7: 选中槽位
    a.strb_imm(4, 5, 0)
    a.bl("hlp_refresh_preset_ui")
    a.b_w("pcb_ret")

    a.label("pcb_act")
    a.cmp_imm(4, 8); a.bne("pcb_chk_ld")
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

    a.label("pcb_chk_ld")
    a.cmp_imm(4, 9); a.bne("pcb_chk_sv")
    # 9: Load 读取选中槽位，成功则直返主屏生效
    a.ldrb(0, 5, 0); a.bl("preset_load_slot")
    a.cmp_imm(0, 0); a.beq("pcb_ret")
    a.movs(0, 0); a.strb_imm(0, 5, 2)
    a.bl("hlp_exit_to_main")
    a.b_w("pcb_ret")

    a.label("pcb_chk_sv")
    a.cmp_imm(4, 10); a.bne("pcb_chk_dl")
    # 10: Save 保存当前场景至选中槽位并刷新页面
    a.ldrb(0, 5, 0); a.movs(1, 1); a.bl("preset_commit_slot")
    a.b_w("pcb_redraw")

    a.label("pcb_chk_dl")
    a.cmp_imm(4, 11); a.bne("pcb_ret")
    # 11: Delete 删除选中槽位（仅有效槽触发擦写）
    a.ldrb(0, 5, 0); a.ldrb(1, 5, 1)
    a.movs(2, 1); _lsls_reg(a, 2, 0); a.ands(2, 1)
    a.cmp_imm(2, 0); a.beq("pcb_ret")
    a.movs(1, 0); a.bl("preset_commit_slot")

    a.label("pcb_redraw")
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

    # 匹配 Page 16 (preset_page_id) -> 12 按钮，聚焦当前槽位
    a.cmp_imm(4, preset_page_id); a.bne("pe_chk_other")
    _emit_addr(a, 7, PRESET_STATE_RAM)
    a.addr_label(0, "pe_offs_tbl"); a.movs(1, 12); a.bl("hlp_enc_add_list")
    a.ldrb(0, 7, 0); a.cmp_imm(0, 8); a.blo("pe_fok")
    a.movs(0, 0)
    a.label("pe_fok")
    a.lsls_imm(0, 0, 2); a.adds_imm(0, 0, 0x0C)
    a.ldr_reg(0, 7, 0); a.b_w("pe_focus")

    a.label("pe_chk_other")
    if preset_page_id == 16:
        # Page 14 (LED): 11 按钮，聚焦 LED ON (+0x20)
        a.cmp_imm(4, 14); a.bne("pe_chk15")
        _emit_addr(a, 7, spec.led_state_ram)
        a.addr_label(0, "pe_led_offs"); a.movs(1, 11); a.bl("hlp_enc_add_list")
        a.ldr(0, 7, 0x20); a.b_w("pe_focus")
        # Page 15 (KEY): 4 按钮，聚焦 KEY ON (+0x04)
        a.label("pe_chk15")
        a.cmp_imm(4, 15); a.bne("pe_chk17")
        _emit_addr(a, 7, spec.key_ui_state_ram)
        a.addr_label(0, "pe_key_offs"); a.movs(1, 4); a.bl("hlp_enc_add_list")
        a.ldr(0, 7, 0x04); a.b_w("pe_focus")
        # Page 17 (TTL): 3 按钮，聚焦 Godox (+0x04)
        a.label("pe_chk17")
        a.cmp_imm(4, 17); a.bne("pe_exit")
        try:
            import x3c_canon_ttl as _cttl_m  # noqa: E402
            _cttl_ram = int(getattr(_cttl_m, "CTTL_STATE_RAM", 0x2005FC00))
        except Exception:
            _cttl_ram = 0x2005FC00
        _emit_addr(a, 7, _cttl_ram)        # CTTL_STATE_RAM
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
    a.emit(bytes([0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24, 0x28, 0x04, 0x2C, 0x08, 0x30]))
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
    # 12) 数据表（20 全局地址表 + 固定 UI 表 + 字符串 + 7 字 4bpp LVGL fallback 字库）
    # -------------------------------------------------------------------------
    a.align(4)
    a.label("global_addrs_tbl")
    for ga in g_addrs:
        a.emit(struct.pack("<I", ga))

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


def preset_patched_regions(spec, preset_page_id: int = 16) -> list[tuple[int, bytes, bytes, str]]:
    """返回 X3 预设模块的全部补丁区间（下拉 2×2 钩子 + 4 页滚轮焦点组钩子 + 0x080F4000 引擎/UI + 0x080F0000 字库）。"""
    from families.x3_family import _Asm

    if not has_preset(spec):
        return []
    cfg = _X3_PRESET_MODELS[spec.device_id]
    code, layout = build_preset_injection(spec, preset_page_id=preset_page_id)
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
         "空闲闪存 0x%08X 8 槽位 A/B 原子预设引擎 + Page %d AMOLED UI/滚轮（%d/%d B）"
         % (PRESET_INJ_BASE, preset_page_id, len(code), PRESET_INJ_SIZE)),
        (PRESET_FONT_BASE, b"\xff" * len(font_blob), font_blob,
         "空闲闪存 0x%08X 7 字 4bpp 抗锯齿中文字库 font_preset_cn（%d/%d B）"
         % (PRESET_FONT_BASE, len(font_blob), PRESET_FONT_SIZE)),
    ]


def detect_preset_from_image(spec, patched: bytes) -> bool:
    o = PRESET_INJ_BASE - spec.base
    return 0 <= o and (o + 4) <= len(patched) and patched[o:o + 4] == PRESET_HDR_MAGIC


def verify_preset_suite(spec, patched: bytes, preset_page_id: int = 16) -> list[tuple[bool, str]]:
    """对 X3 8 槽位预设引擎执行离线全链路 Unicorn 真实机器码仿真验证。"""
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
    _code, lo = build_preset_injection(spec, preset_page_id=preset_page_id)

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
            if src >= 0x08080000 and src < 0x08100000:
                state["bank2_src"] = True
            if (not state["unlocked"]) or not (PRESET_SECTOR_A <= dst and dst + cnt <= PRESET_SECTOR_A + 0x1000):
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

    uc.hook_add(UC_HOOK_CODE, on_stub)

    def call(fn_addr: int, *args: int, max_ins: int = 80000) -> int:
        uc.reg_write(UC_ARM_REG_SP, x3_family.UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, x3_family.UC_SENTINEL | 1)
        for ri, rv in enumerate(args):
            uc.reg_write([UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3][ri], rv)
        uc.emu_start(fn_addr | 1, x3_family.UC_SENTINEL, count=max_ins)
        assert uc.reg_read(UC_ARM_REG_SP) == x3_family.UC_STACK, "SP 不平衡!"
        return uc.reg_read(UC_ARM_REG_R0)

    # 2a) CRC-16/CCITT-FALSE 精确校验
    crc_buf = 0x20020000
    test_msg = b"123456789GodoxX3Preset!"
    uc.mem_write(crc_buf, test_msg)
    got_crc = call(lo["preset_crc16"], crc_buf, len(test_msg))
    want_crc = crc16_ccitt(test_msg)
    crc_ok = (got_crc == want_crc)

    # 2b) A/B 双扇区原子保存/掉电回滚/读取/隔离/删除全链实测
    g_addrs = _global_scene_addrs(spec, cfg)
    ab_ok = crc_ok
    ab_det: list[str] = [] if crc_ok else ["crc=0x%04X!=0x%04X" % (got_crc, want_crc)]

    # 构造差异化场景 1（含 1/1024=0x64, 1.1/1=0xFE, 16 组, CH=21, ID=37）存入 Slot 0 -> Sector A (gen=1)
    grp_s0 = bytes([0, 0x64, 0x1E, 0xC0, 0xB2, 0,
                    0, 0xFE, 0x21, 0xC0, 0x90, 1] + [((i * 13 + 5) & 0x7F) for i in range(84)])
    glob_s0 = [21, 37, 0, 1, 1, 1, 1, 0x05, 0x46, 8, 12, 1, 0x64, 0, 0, 3, 0x32, 0, 1, 0]
    uc.mem_write(spec.grp_ram, grp_s0)
    for ga, gv in zip(g_addrs, glob_s0):
        uc.mem_write(ga, bytes([gv]))
    r_sv0 = call(lo["preset_commit_slot"], 0, 1)

    # 构造场景 2 (CH=7, ID=12) 存入 Slot 3 -> Sector B (gen=2)
    uc.mem_write(spec.grp_ram, bytes([0x22] * 96))
    uc.mem_write(spec.channel_ram, bytes([7]))
    uc.mem_write(spec.id_ram, bytes([12]))
    r_sv3 = call(lo["preset_commit_slot"], 3, 1)

    # 构造场景 3 (CH=31, ID=88) 存入 Slot 7 -> Sector A (gen=3)
    uc.mem_write(spec.channel_ram, bytes([31]))
    uc.mem_write(spec.id_ram, bytes([88]))
    r_sv7 = call(lo["preset_commit_slot"], 7, 1)

    sec_now = call(lo["preset_find_active"])
    gen_now = uc.reg_read(UC_ARM_REG_R1)
    msk_now = uc.reg_read(UC_ARM_REG_R2)
    if (r_sv0 != 1 or r_sv3 != 1 or r_sv7 != 1
            or state["oob"] or state["bank2_src"]
            or state["erased"] != [PRESET_SECTOR_A, PRESET_SECTOR_B, PRESET_SECTOR_A]
            or sec_now != PRESET_SECTOR_A or gen_now != 3 or msk_now != 0x89
            or bytes(uc.mem_read(0x080F7000, 0x1000)) != iap_canary):
        ab_ok = False
        ab_det.append("AB pingpong fail sec=0x%X gen=%d mask=0x%X oob=%s b2=%s"
                      % (sec_now, gen_now, msk_now, state["oob"], state["bank2_src"]))

    # 掉电原子回滚：模拟 Sector A 写到一半断电（commit != 0x5A）-> 必须自动回退 Sector B (gen=2, mask=0x09)
    saved_commit = bytes(uc.mem_read(PRESET_SECTOR_A + 0x40C, 1))
    uc.mem_write(PRESET_SECTOR_A + 0x40C, b"\xFF")
    rb_sec = call(lo["preset_find_active"])
    rb_gen = uc.reg_read(UC_ARM_REG_R1)
    rb_msk = uc.reg_read(UC_ARM_REG_R2)
    uc.mem_write(PRESET_SECTOR_A + 0x40C, saved_commit)
    if rb_sec != PRESET_SECTOR_B or rb_gen != 2 or rb_msk != 0x09:
        ab_ok = False
        ab_det.append("powerloss rollback fail sec=0x%X gen=%d msk=0x%X" % (rb_sec, rb_gen, rb_msk))

    # 读取 Slot 0 + 系统/加密参数 0 污染验证 + 空槽拒绝验证
    uc.mem_write(spec.grp_ram, b"\x77" * 96)
    for ga in g_addrs:
        uc.mem_write(ga, b"\x02")
    # 设定受保护的系统与加密参数
    lang_addr = spec.ui_busy_ram + 3
    bright_addr = 0x2000006E
    uc.mem_write(lang_addr, bytes([1]))
    uc.mem_write(bright_addr, bytes([85]))
    uc.mem_write(spec.persisted_key_ram, bytes([1]))
    uc.mem_write(spec.persisted_ar_ram, bytes([1]))
    uc.mem_write(spec.persisted_epoch_ram, struct.pack("<H", 0x1234))

    # 尝试加载空槽 Slot 2 -> 返回 0 且绝不覆盖 RAM
    if call(lo["preset_load_slot"], 2) != 0 or uc.mem_read(spec.grp_ram, 1)[0] != 0x77:
        ab_ok = False
        ab_det.append("empty slot 2 load not rejected")

    # 加载 Slot 0 -> 返回 1，全部 96B+20B 还原，受保护参数 0 字节被改，save_wrap 调用 1 次
    state["save_wrap_cnt"] = 0
    r_ld0 = call(lo["preset_load_slot"], 0)
    got_grp0 = bytes(uc.mem_read(spec.grp_ram, 96))
    got_glob0 = [uc.mem_read(ga, 1)[0] for ga in g_addrs]
    prot_ok = (
        uc.mem_read(lang_addr, 1)[0] == 1
        and uc.mem_read(bright_addr, 1)[0] == 85
        and uc.mem_read(spec.persisted_key_ram, 1)[0] == 1
        and uc.mem_read(spec.persisted_ar_ram, 1)[0] == 1
        and struct.unpack_from("<H", uc.mem_read(spec.persisted_epoch_ram, 2), 0)[0] == 0x1234
    )
    if r_ld0 != 1 or got_grp0 != grp_s0 or got_glob0 != glob_s0 or not prot_ok or state["save_wrap_cnt"] != 1:
        ab_ok = False
        ab_det.append("load0 fail r=%d grp=%s glob=%s prot=%s sw=%d"
                      % (r_ld0, got_grp0 == grp_s0, got_glob0 == glob_s0, prot_ok, state["save_wrap_cnt"]))

    # 删除 Slot 3 -> mask 0x89 -> 0x81，Slot 0 与 Slot 7 依然完好
    r_del3 = call(lo["preset_commit_slot"], 3, 0)
    call(lo["preset_find_active"])
    if r_del3 != 1 or uc.reg_read(UC_ARM_REG_R2) != 0x81 or call(lo["preset_load_slot"], 3) != 0 or call(lo["preset_load_slot"], 7) != 1:
        ab_ok = False
        ab_det.append("delete slot 3 isolation fail")

    results.append((
        ab_ok,
        "Unicorn X3 8 槽位 A/B 原子预设引擎实测（CRC16/乒乓擦写/掉电回滚/零 Bank2 冲突/96B+20B 精准还原/语言亮度KEY+AR_Epoch 零覆盖/空槽拒绝/删除隔离）%s"
        % ("" if ab_ok else " 失败: " + "; ".join(ab_det[:3])),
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
    uc.mem_write(lang_addr, bytes([0]))  # 中文模式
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

    # 3c) build_preset_page：验证 8 槽位标签（P1 CH21 / P2 空 / P8 CH31）、12 按钮 3px 白色滚轮焦点框与按钮回调
    state["cards"].clear(); state["lbls"].clear(); state["cbs"].clear(); state["focus_bdr_w"].clear()
    call(lo["build_preset_page"], 0x20038888)
    txts = [x[2] for x in state["lbls"]]
    if ("预设" not in txts or "读取" not in txts or "保存" not in txts or "删除" not in txts
            or "P1 CH21" not in txts or "P2 空" not in txts or "P8 CH31" not in txts
            or len(state["focus_bdr_w"]) != 12 or any(w != 3 for _, w in state["focus_bdr_w"])):
        ui_ok = False
        ui_det.append("page txts=%r focus_bdr=%d" % (txts, len(state["focus_bdr_w"])))

    # 3d) preset_page_cb(LV_EVENT_CLICKED=7)：选中 Slot 0 -> 点 Load -> 恢复并调用 ret_main(0)，且确认 SHORT_CLICKED(4) 不重复触发
    uc.mem_write(spec.ui_busy_ram + 0xB, b"\x00")
    uc.mem_write(PRESET_STATE_RAM, bytes([5]))
    uc.mem_write(ev_a, struct.pack("<IIII", 0, 0, 4, 0))  # code=4 不应重复触发
    call(lo["preset_page_cb"], ev_a)
    if uc.mem_read(PRESET_STATE_RAM, 1)[0] != 5:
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

    # 3e) hook_preset_enc：验证 Page 5 原样跳回 tbb、Page 16 将 12 按钮全部加入滚轮焦点组并聚焦选中槽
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
        and len(state["enc_added"]) == 12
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
        "Unicorn X3 Page %d 预设触屏/滚轮 12 按钮焦点组 + 下拉快捷胶囊全链路实测（中文字库/P1..P8/滚轮聚焦/加载直返主屏）%s"
        % (preset_page_id, "" if ui_ok else " 失败: " + "; ".join(ui_det[:3])),
    ))

    return results
