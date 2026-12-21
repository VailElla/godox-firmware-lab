# -*- coding: utf-8 -*-
"""Godox iT32 V1.18 —— 私有密钥（CC2500 16 位硬件同步字）补丁模块。

复用设置菜单 **Trigger Dist（引闪距离）**：
* ``0-30m``（值 ``1``）-> CC2500 同步字 = 私有 ``KEY``（Master 发射与 Receiver 接收双模式生效）；
* ``1-80m``（值 ``0``，出厂默认）-> 原版公式 ``50024 // (ID + 1)``。

不占用 CH 与 ID，双同步字函数（S1 无线同步 + S2 常规设置）均跳转至空闲 ``0xFF`` 代码洞
``0x0809C300`` 保留全部原版 SCAL/延时尾段；主循环 TX/RX 轮询 hook 实现切档
毫秒级即时生效；旁路 PA 衰减分支保持满功率射频输出。同步通过磁吸 pogo-pin（ID 字节 bit7）联动全部 7 份内嵌 X5 无线热靴子固件，主控与离机链路 100% 一致。
原版固件为 G3 V2.0 容器（内嵌名 ``iT32_V1.18.bin``），``apply()`` 自动拆封、重算 MD5
并等长封回（``container_builtin=True``）。

共用引擎：``keypatch/families/cm4_proii.py``（Cortex-M4 真实基址 ``0x0800C000``）。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import common  # noqa: E402
from devices import it32_pr3_delta  # noqa: E402
from families import it32_panel  # noqa: E402
from families.cm4_proii import (  # noqa: E402
    BASE,
    IT_OPTIONS,
    IT30ProSpec,
    ITExtSpec,
    ITSonyGuardSpec,
    ORIG_S1_10,
    ORIG_S2_10,
    SyncSite10,
    X5SubSpec,
    apply_spec,
    verify_spec,
)

# 保留抗重放、机位 TX_ID 与独立 KEY/OPT UI 选项（1/1024、五卡口群拍、八槽预设、16 组与 Direct EV TTL 已由 T.hiery 正式版基线原生提供）
_IT32_PR3_OPTIONS = [
    opt for opt in IT_OPTIONS
    if opt.get("id") not in ("unlock_1024", "overdrive_11", "native_ttl")
]

DEVICE = {
    "id": 'it32',
    "name": 'Godox iT32',
    "kind": "flash",
    "model": 'iT32',
    "firmware_version": 'V9.1.2',
    "contributor": "T.hiery",
    "image": "devices/it32/firmware/iT32_V1.18.bin",
    "base": BASE,
    "sha256": '34667d1b2b9dabad7b368cd8c711ad56520b327eddf34e76273cef9985705dc2',
    "out_name": 'iT32_V9.1.2_key{key:04X}.bin',
    "container_builtin": True,
    "notes": (
        "T.hiery (@ggssghatsys-beep) 开发的 iT32 V1.18 X5 联动与 TTL 刷新版基线（it32-v1.18-x5-gr-test3 · commit ff7c4ed："
        "X5 联动与主控/从属浅睡节电、TTL 模式定向刷新、E6 补偿从灯数值与橙条同步、快慢拖动微调、USB 充电自动熄屏与防误关机、"
        "P1–P8 自定义预设储存功率/焦距/造型灯、群拍记忆、远控造型灯手势待机、下拉「联调」、五卡口群拍、循环拨轮、16 组逐组变焦、1/1024、低功率热靴保护与 Direct EV TTL 0xE0..0xE6）"
        "融合本工坊私有密钥 + 三层抗重放 + 7 份 X5 子固件同步字："
        "Settings 轮播新增独立 KEY 磁贴（关 / 开 / 抗重放）与 隐藏光控 开关（100% 保留原版 Trigger Dist 引闪距离，零占用）；"
        "关(0) -> 原版 50024/(ID+1)；开(1) -> SYNC=KEY^(ID&0x7F)；抗重放(2) -> 12B SPECK-64/128 滚动码 + 白化 + 24 位频偏 + 禁 0x1A 盲闪 + ATK 告警；"
        "原版 G3 V2.0 容器等长重算 MD5 封回；磁吸热靴 pogo-pin 同步 bit7 及全部 7 份 X5 子固件同步字。"
    ),
    "options": _IT32_PR3_OPTIONS,
    "usage": {
        "on": "Settings 轮播滑至独立 KEY 磁贴居中点击循环 关 -> 开 -> 抗重放；或直接点击主屏状态栏 STD/KEY/AR 胶囊",
        "tip": "由 T.hiery (@ggssghatsys-beep) 开发最新 X5 联动与 TTL 刷新版基线（it32-v1.18-x5-gr-test3：X5 联动、TTL 模式刷新、从灯数值与橙条同步、快慢拖动、主控/X5/从属节电、USB 充电熄屏保护、P1–P8 预设、造型灯手势待机、联调、16 组与 1/1024）；本工坊叠加独立 KEY/AR 三层抗重放、OPT 磁贴隐藏光控与 7 份 X5 子固件同步字",
        "toggle": "独立 KEY 磁贴或主屏状态栏胶囊循环 关 / 开 / 抗重放（毫秒级即时重配 CC2500，同时清除 ATK 告警）",
        "on_state": "开: SYNC=KEY^(ID&0x7F)；抗重放: TX/RX 全链路 12B SPECK-64/128 滚动码 + 白化 + 私钥频偏 + 禁 0x1A 盲闪",
        "off_state": "恢复原版 50024/(ID+1) 同步字与标准 4B 帧（完整保留 T.hiery 开发的全部节电/联调/群拍/预设/循环拨轮/逐组变焦/1/1024/16 组功能）",
        "indicator": "主屏状态栏零豆腐块 金色 KEY / 青色 AR / 红色 ATK 告警徽标；版本显示 V9.1.2",
        "side_effect": "无（原版 Trigger Dist 引闪距离与 PA 功率控制 100% 原版保留）",
        "persistence": "是（KEY/OPT 独立持久化至 Flash EEPROM 0x4F 槽，与 T.hiery 八槽预设存储零冲突）",
    },
}

SPEC = IT30ProSpec(
    device_id='it32',
    model='iT32',
    version='V1.18',
    file_size=921640,
    payload_size=921600,
    file_sha256=it32_pr3_delta.PR3_FILE_SHA256,
    payload_sha256=it32_pr3_delta.PR3_PAYLOAD_SHA256,
    embedded_name='iT32_V1.18.bin',
    s1=SyncSite10(
        fn=0x08022E3C,
        movw=0x08022E4C,
        resume=0x08022E56,
        orig10=ORIG_S1_10,
        pre_bl=0x08023128,
    ),
    s2=SyncSite10(
        fn=0x0802EAC8,
        movw=0x0802EACA,
        resume=0x0802EAD4,
        orig10=ORIG_S2_10,
    ),
    write_reg=0x0803E3C4,
    delay_us=0x08036C28,
    cs_wait=0x0803E508,
    strobe=0x0803E484,
    post_fn=0x0803D982,
    settings_addr=0x2000152C,
    dist_idx_addr=0x200000D0,
    pa_setter_fn=0x08026890,
    pa_cbz_va=0x080268B6,
    pa_cbz_target=0x080268E4,
    poll_tx_va=0x08027526,
    poll_rx_va=0x08027566,
    poll_orig_4b=bytes.fromhex('f97af878'),
    poll_base_reg=7,
    poll_cache_off=0x0B,
    poll_mode_off=0x17,
    rf_state_addr=0x20000828,
    # T.hiery it32-v1.18-x5-gr-test3 (ff7c4ed) 主 Flash 零引用纯 0xFF 空洞：
    # 基础 KEY 洞置于 0x0808F5D8 (252 B)，中文回退字库 512 B 置于 0x080871CC (516 B)，
    # 扩展洞穴分 5 段置于 0x0807B950 / 0x0807E7C0 / 0x08091338 / 0x080952E8 / 0x0809B298，
    # 全程零触碰 X5 子固件槽 (0x080AC000..0x080ECFFF)
    cave_addr=0x0808F5D8,
    power_note='由 T.hiery (@ggssghatsys-beep) 开发内置 X5 联动与 TTL 刷新版（it32-v1.18-x5-gr-test3 · ff7c4ed）、从灯 E6 数值/橙条同步、快慢拖动、主控与 X5 机顶节电、USB 充电熄屏保护、P1–P8 预设、造型灯手势待机、下拉「联调」、五卡口群拍、16 组逐组变焦、1/1024、低功率保护与 Direct EV TTL (0xE0..0xE6)。',
    pogo_id_va=0x080286CA,
    pogo_id_orig=bytes.fromhex('ae480078'),
    id_ram_addr=0x2000082B,
    x5_subs=(
        X5SubSpec('Sub#0', 0x0A0000, 0x8000, 0x08006740, 0x080022D8, 0x080089B2, 0x08008758, '0c4a10b5411c1046fbf7c6fd0446010a042002f02ef9e1b2052002f02af9142001f0faff332002f083f97d20c00001f0f3ff10bd68c30000', 0x08005EEA),
        X5SubSpec('Sub#1', 0x0A8000, 0x8000, 0x08006B90, 0x080022D8, 0x08008E42, 0x08008BE6, '0c4a10b5411c1046fbf79efb0446010a042002f04ef9e1b2052002f04af9142002f019f8332002f0a3f97d20c00002f012f810bd68c30000', 0x08005FC6),
        X5SubSpec('Sub#2', 0x0B0000, 0x8000, 0x0800617C, 0x080022F4, 0x080084F6, 0x0800829A, '0c4a10b5411c1046fcf7b6f80446010a042002f0b2f9e1b2052002f0aef9142002f07df8332002f007fa7d20c00002f076f810bd68c30000', 0x08005F1E),
        X5SubSpec('Sub#3', 0x0B8000, 0x9000, 0x080071BC, 0x080022F4, 0x0800A246, 0x08009FEA, '0c4a10b5411c1046fbf796f80446010a042003f03af8e1b2052003f036f8142002f005ff332003f08ff87d20c00002f0fefe10bd68c30000', 0x080065D2),
        X5SubSpec('Sub#4', 0x0C1000, 0xA000, 0x08007D74, 0x080022D8, 0x0800B3BE, 0x0800B154, '0c4a10b5411c1046faf7acfa0446010a042003f01afbe1b2052003f016fb142003f0def9332003f077fb7d20c00003f0d7f910bd68c30000', 0x08006ADA),
        X5SubSpec('Sub#5', 0x0CB000, 0x8000, 0x08006B80, 0x080022D8, 0x08008A2A, 0x080087D0, '0c4a10b5411c1046fbf7a6fb0446010a042001f04affe1b2052001f046ff142001f016fe332001f09fff7d20c00001f00ffe10bd68c30000', 0x0800621A),
        X5SubSpec('Sub#6', 0x0D3000, 0x9800, 0x080072E0, 0x080022F4, 0x0800A71E, 0x0800A4C2, '0c4a10b5411c1046fbf704f80446010a042003f014fae1b2052003f010fa142003f0dff8332003f069fa7d20c00003f0d8f810bd68c30000', 0x080066F6),
    ),
    ext=ITExtSpec(
        reset_main_lit_va=0x0800C2AC,
        ext_cave_va=0x0807B950,
        ext_cave_size=1048,
        step_m_va=0x0802E504,
        step_m_orig4=bytes.fromhex('40b1ff29'),
        mpwr_ram=0x20000B05,
        mode_ram=0x20000AF9,
        hss_ram=0x20000A23,
        cl46_sites=(0x0801D9D2, 0x0801DA04),
        cl46_loop_sites=(
            (0x0801FD86, "4ff0460e", "4ff0640e"),
            (0x0801FDE8, "bcf1460f", "bcf1640f"),
            (0x0801FDFC, "bcf1460f", "bcf1640f"),
            (0x0801FE5E, "bcf1460f", "bcf1640f"),
        ),
        slider_sync_46_va=0x080592C6,
        mp_sites=(
            (0x0800DCE0, bytes.fromhex('30f81100'), 0, 0, 1),
            (0x08017810, bytes.fromhex('32f81500'), 2, 0, 5),
            (0x0801EB0A, bytes.fromhex('32f81400'), 2, 0, 4),
            (0x080214C4, bytes.fromhex('30f81100'), 0, 0, 1),
            (0x08021EF2, bytes.fromhex('32f81400'), 2, 0, 4),
            (0x08027A2A, bytes.fromhex('32f81300'), 2, 0, 3),
        ),
        vcap_clamp_va=0x08024440,
        vcap_clamp_orig14=bytes.fromhex('41f27c5188422cbf41f27c5080b2'),
        vcap_clamp_dst_reg=0,
        scale_igbt_fn_va=0x08024430,
        low20_pulses=(15, 15, 16, 16, 16, 17, 17, 17, 18, 18, 19, 19, 20, 20, 20, 21, 21, 21, 22, 22),
        mtx_hook_va=0x08020074,
        mtx_orig6=bytes.fromhex('c0f15a0080b2'),
        mtx_done_va=0x080201AE,
        rx_hook_va=0x08021246,
        rx_orig6=bytes.fromhex('c0f15a0080b2'),
        rx_done_va=0x08021360,
        dec_flag_off=25,
        sbar_va=0x08055FDC,
        sbar_callers=(0x0805BA14, 0x0805DDDE, 0x0805E0CE),
        lv_label_create_va=0x08049E04,
        lv_label_set_text_va=0x0804AB8C,
        lv_label_set_text_fmt_va=0x0804AC0A,
        lv_set_text_font_va=0x0804FF04,
        lv_set_text_color_va=0x0804FEEC,
        lv_color_hex_va=0x08042A7C,  # Same RGB565 converter as the adjacent native tiles.
        large_glyphs=True,
        lv_obj_align_va=0x0804B8CA,
        lv_obj_add_flag_va=0x0804B792,
        lv_obj_add_event_cb_va=0x0804B6F0,
        lv_event_get_code_va=0x08047854,
        font17_va=0x080651AC,
        ver_en_va=0x0805B4A0,
        ver_cn_va=0x0805B4F8,
        lv_get_glyph_dsc_va=0x080479D8,
        lv_get_glyph_dsc_fmt_va=0x08047A94,
        lv_get_bitmap_fmt_va=0x08047998,
        lv_obj_clear_flag_va=0x0804C0BE,
        lv_obj_get_child_va=0x0804CBC0,
        lv_obj_scroll_to_view_va=0x0804F7B0,
        lv_set_bg_color_va=0x0804FDC8,
        font_33_va=0x0807A6E8,
        font_grp20_va=0x080679F0,
        font_menu24_va=0x0806FFD0,
        mtx_cl46_va=0x08020028,
        mtx_dec_font_va=0x08075068,
        rx_cl46_va=0x08021208,
        rx_dec_font_va=0x08090AF0,
        car_n_items=-1,
        car_cnt_ram=0x200000DB,
        cur_setting_ram=0x20000B2E,
        car_page_reg=5,
        car_cont_off=0xF8,
        car_spacer_off=0xF0,
        car_tile_lbl_off=0xF4,
        car_before_spacer_va=0x0805D524,
        car_create_tile_va=0x08057074,
        car_hook_after_create_va=0x0805D682,
        car_scroll_restore_va=0x0805D6A4,
        car_focus_restore_va=0x0805D698,
        car_restore_clamp_va=0x0805D690,
        car_snap_clamp_va=0x0802BBF6,
        car_click_miss_va=0x0802BB04,
        car_click_match_va=0x0802BAC0,
        car_click_same_va=0x0802BB08,
        car_click_done_va=0x0802BB24,
        car_title_fn_va=0x0806019C,
        car_title_settings_ram=0x2000152C,
        car_title_ui_ram=0x20001C24,
        lang_idx_ram=0x200000D8,
        photocell_car_idx=-1,
        photocell_idx_ram=0x200000D2,
        photocell_ram=0x20000B83,
        eep_pack_tail_va=0x0801487A,
        eep_pack_tail_orig6=bytes.fromhex('80f84f107047'),
        eep_slot_nibble=True,
        eep_unpack_va=0x08040A18,
        eep_unpack_orig4=bytes.fromhex('94f84f10'),
        eep_load_pop_va=0x080237BA,
        eep_load_pop_orig4=bytes.fromhex('bde8f09f'),
        fac_rst_pop_va=0x08015360,
        fac_rst_pop_orig4=bytes.fromhex('bde8f08f'),
        eep_ctrl_ram=0x2000081C,
        eep_dirty_off=4,
        eep_load_wire_va=0x00000000,
        eep_load_wire_orig10=bytes.fromhex(''),
        mode_apply_wire_va=0x0801458E,
        san_46_vas=(0x0802E694, 0x0802E6B6),
        san_mov46_va=0x00000000,
        eep_san_46_vas=(),
        eep_tail_46_vas=(),
        tcm_46_vas=(0x0802FAC2,),
        a9_rx_entry_va=0x08026DA2,
        send_a9_vas=(0x08022DBC, 0x08022DFC),
        rx_grp_ram=0x20000B3B,
        rx_grp_base=-1,
        brand_off_ram=0x200000C9,
        grp_upd_chk_va=0,  # 由 PR #3 基线提供完整 16 组与五卡口群拍，不覆盖其 4 处 RX 组标点
        grp_crt_chk_va=0x08055E68,
        grp_font_lit_va=0x08055FD4,
        grp_font_orig_va=0x0807867C,
        grp_dial_dec_va=0x08014EF8,
        grp_dial_dec_ret_va=0x08014F20,
        grp_dial_inc_va=0x0801DE44,
        grp_dial_inc_ret_va=0x0801DE68,
        set_ch_va=0x0802EA48,
        ftbl_f2=0x080620A2,
        ftbl_f1=0x080620C2,
        ftbl_f0=0x080620E2,
        rx_1a_va=0x08022EE4,
        rx_read_va=0x08022EEA,
        spi_rx_va=0x0803E3F8,
        tx4_ldbuf_va=0x08030B4E,
        tx_buf_ram=0x20000863,
        tx4_dly_va=0x08030B8E,
        tx4_v2_ldbuf_va=0x08030BC8,
        tx4_v2_dly_va=0x08030C08,
        aux_cave_va=0x080871CC,
        aux_cave_size=516,
        od11_loop_sites=(
            (0x0801FDEE, 'bcf1ff0f01d0', 'bcf1fe0f01d2'),
            (0x0801FE02, 'bcf1ff0f18bf', 'bcf1fe0f38bf'),
            (0x0801FE2C, 'bcf1ff0fe2d0', 'bcf1fe0fe2d2'),
            (0x0801FE4A, 'bcf1ff0fd3d0', 'bcf1fe0fd3d2'),
            (0x0801FE64, 'bcf1ff0fc6d0', 'bcf1fe0fc6d2'),
            (0x0801FE76, 'bcf1ff0f18bf', 'bcf1fe0f38bf'),
        ),
        # 低功率保护 (0x0801CF50..0x0801D0D6 + X5 Sub#0/#1/#2/#5) 与 Direct EV TTL 0xE0..0xE6
        # 均已由 T.hiery it32-v1.18-x5-gr-test3 基线原生提供
        sony_guard=None,
        ext_cave_segs=(
            (0x0807B950, 1048),  # seg#0: boot_init + EEPROM + Settings Carousel UI
            (0x0807E7C0, 908),   # seg#1: Anti-Replay SPECK-64/128 + CC2500 TX/RX
            (0x08091338, 294),   # seg#2: refresh_key_lbl + refresh_mode_lbl
            (0x080952E8, 280),   # seg#3: touch_key_cb + touch_mode_cb
            (0x0809B298, 272),   # seg#4: cave_sbar_wrap
            (0x08095C0C, 244),   # seg#5: String table
        ),
        skip_nttl=True,
    ),
)


_APPLY_DEVICE = {**DEVICE, "options": IT_OPTIONS}


def _effective_opts(options: dict | None) -> dict:
    norm = common.normalize_options(DEVICE, options)
    # 1/1024、16 组与 Direct EV TTL 均已由 T.hiery mounted-idle 基线原生实现，关闭旧版覆写避免冲突
    norm["unlock_1024"] = False
    norm["overdrive_11"] = False
    norm["native_ttl"] = False
    return norm


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    pr3_img = it32_pr3_delta.apply_pr3_baseline(data)
    patched, log = apply_spec(SPEC, _APPLY_DEVICE, pr3_img, key, options=_effective_opts(options))
    pr3_entry = [{
        "addr": BASE,
        "offset": 0,
        "before": "stock iT32 V1.18",
        "after": "T.hiery X5 Gr Test3 baseline (%d chunks, %d B)" % (it32_pr3_delta.PR3_CHUNK_COUNT, it32_pr3_delta.PR3_DIFF_BYTES),
        "desc": "应用 T.hiery (@ggssghatsys-beep) 开发的 iT32 V1.18 X5 联动与 TTL 刷新版基线 (it32-v1.18-x5-gr-test3 · ff7c4ed)",
    }]
    patched, controls = it32_panel.transform(SPEC, patched)
    return patched, pr3_entry + log + controls


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    from families import cm4_proii
    eff = _effective_opts(options) if options is not None else _effective_opts({})
    stock_file = cm4_proii._resolve_original(DEVICE)
    pr3_base = it32_pr3_delta.apply_pr3_baseline(stock_file) if stock_file is not None else None
    image, checks = it32_panel.restore(SPEC, patched)
    if not all(ok for ok, _ in checks):
        return checks
    return checks + verify_spec(SPEC, _APPLY_DEVICE, image, key, options=eff, orig_image=pr3_base)
