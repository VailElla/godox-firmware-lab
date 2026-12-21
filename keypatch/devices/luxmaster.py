# -*- coding: utf-8 -*-
"""Godox Lux Master V1.02 —— 私有密钥（CC2500 16 位硬件同步字）与增强功能补丁模块。

独立设置按钮 **KEY（ON / OFF）**（与 TTL RX 共用第 3 页，支持 AR 的构建另有 AR 按钮，绝不占用标准 Auto Off）：
* ``KEY ON``（RAM ``0x20029620 = 1``）-> CC2500 同步字 = 私有 ``KEY ^ (ID & 0x7F)``；
* ``KEY OFF``（RAM ``0x20029620 = 0``，出厂默认）-> 标准 ``50024 // (ID + 1)``。
标准 **Auto Off（自动关机）** 100% 保留原始功能与行为；独立 KEY 状态通过 Flash 打包持久化并在恢复出厂设置时自动归零，点击即置 ``prev_id`` @ ``0x200000D7`` = 0xFF 触发即时生效。

常开核心增强：
* 本机版本号显示统一更新为 **``V9.1.2``**；
* 2.4G 无线组别全面拓展至 **16 组（``A..F, 0..9``，线协议 ``0..9=0x00..0x09, A..F=0x0A..0x0F``）**，主屏字库替换至 ``0x0804DA78`` 零豆腐块；
* 2.4G 0xA9 接收引闪模式完整支持 ``1/1024(0x64)..1/1(0x00)`` 与 ``1.1/1(0xFE)`` 满放档并实时刷新屏幕。

可选增强功能（默认全部开启，支持独立关闭）：
* ``unlock_1024``：在代码洞构建 101 档单调 IGBT 脉宽表（最低安全下限 20us / 24us，1/256..1/1 沿用标准表、电压零改动），同步修复 HSS 81 档表下溢保护，拓展编码器/滚轮/无线限幅与 M/Multi 渲染至 1/512 与 1/1024。
* ``overdrive_11``：途径 A 安全满放档 1.1/1（绝不升压，Path1 3500->5600us / Path2 4500->7200us，vcomp 上限 7200us），严格保留 1/2+0.9 <-> 1/1 <-> 1.1/1 不跳档，分数显示 " 1.1/"+"1"、小数显示 "11.0"，并支持 2.4G 接收 0xFE 触发。
* ``ui_redesign``：在 240x240 圆屏模式栏上方 (120, 11) 注入高对比翠绿 KEY 锁定徽章，KEY OFF 自动隐藏恢复标准显示。
（注：Lux Master 硬件无内置 LED 造型灯，0x0800A0F0/0x0800A138 实为 LCD 背光休眠/唤醒，不提供 led_flash_mode 选项。）

共用引擎：``keypatch/families/cm4_v100.py``（Cortex-M4 基址 ``0x08008000``）。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families.cm4_v100 import (  # noqa: E402
    BASE,
    ORIG_S1_10,
    ORIG_S2_10,
    AntiReplaySpec,
    ClickHookLux,
    ClickHookV100,
    FamilySpec,
    LuxMasterExtSpec,
    ReaderMask,
    SyncSite,
    apply_spec,
    make_luxmaster_options,
    verify_spec,
)

DEVICE = {
    "id": 'luxmaster',
    "name": 'Godox Lux Master',
    "kind": "flash",
    "model": 'Lux Master',
    "firmware_version": 'V9.1.2',
    "image": "devices/luxmaster/firmware/Lux_Master_V1.02.bin",
    "base": BASE,
    "sha256": '79e6e1ceb482b26a8aba1b4ccce64890ad7d7ab22fee403455c8103795cd3130',
    "out_name": "Lux_Master_V1.02_key{key:04X}.bin",
    "container_name": "Lux_Master_V1.02_key{key:04X}_container.bin",
    "notes": '设置第 3 页提供 KEY、可选 AR 和独立 TTL 接收选择，默认 AUT，可改为 STD。保留 Auto Off 自动关机功能：KEY ON -> SYNC=KEY^(ID&0x7F)；AR ON -> 12B SPECK-64/128 滚动码+32位MAC+CC2500白化/8B前导/密钥频偏/重放ATK告警；KEY OFF -> 标准 50024/(ID+1)。含 Flash 持久化、版本号 V9.1.2、16 组(A..F, 0..9，字库 0x0804DA78 零豆腐块)、1/1024..1/1..1.1/1(含 2.4G 接收 0xFE 与 HSS 下溢保护)。',
    "options": make_luxmaster_options(),
    "usage": {
        "on": '设置菜单第 3 页 -> 点击独立圆形 KEY 按钮开启密钥模式，支持 AR 时点击中间按钮开启抗重放（机内显示 AR，重放告警显示红底 ATK）',
        "tip": '点 TTL 在 AUT 自动接收与 STD 仅标准之间切换并保存。红色 KEY ATK 出现时，第一次点 KEY 只确认告警。',
        "toggle": '设置菜单第 3 页 -> KEY、可选 AR 及 TTL 接收按钮，分别保存',
        "on_state": 'CC2500 同步字切换为私有 KEY^(ID&0x7F)，开启 AR 后升级 12B SPECK-64/128 滚动码+白化+密钥频偏+重放拦截，支持 16 组与 1/1024..1.1/1(含 0xFE)',
        "off_state": '恢复标准公式 50024/(ID+1) 与标准 4B 协议，可与使用标准模式的引闪器配合',
        "indicator": '设置第 3 页的 AR PAUSE 表示已关闭 KEY，保护偏好仍保留。主屏模式栏上方显示绿色 KEY、青色 AR 或红色 ATK 告警。',
        "side_effect": '保留自动关机、频道、ID 和无线模式设置。',
        "persistence": '是（随标准参数页自动持久化保存，恢复出厂设置自动复位为 KEY OFF、AR OFF 与 TTL AUT）',
    },
}

SPEC = FamilySpec(
    device_id='luxmaster',
    model='Lux Master',
    version='V1.02',
    file_size=740358,
    payload_size=740358,
    file_sha256='79e6e1ceb482b26a8aba1b4ccce64890ad7d7ab22fee403455c8103795cd3130',
    payload_sha256='79e6e1ceb482b26a8aba1b4ccce64890ad7d7ab22fee403455c8103795cd3130',
    is_g3_container=False,
    embedded_name=None,
    s2=SyncSite(fn=0x08011844, movw=0x08011846, resume=0x08011850, orig10=ORIG_S2_10),
    s1=None,
    write_reg=0x0801F220,
    delay_us=0x08017DB0,
    cs_wait=0x0801F31C,
    strobe=0x0801F2B4,
    post_fn=None,
    cave_addr=0x080AE000,
    flag_addr=0x20029620,
    flag_on_val=1,
    settings_base=0x20000CB4,
    rf_cfg_base=0x200000CE,
    id_addr=0x200000D1,
    prev_id_addr=0x200000D7,
    click_v100=None,
    click_lux=None,
    reader_masks=(),
    ext_lm=LuxMasterExtSpec(
        ext_sram=0x20029610,
        m81_va=0x08040452,
        t2_va=0x080404F4,
        m_lookup_va=0x0800B0FC,
        multi_lookup_va=0x0800B150,
        idx_ram=0x200001B5,
        mode_byte_ram=0x2000016A,
        m_arr_ram=0x20000184,
        multi_arr_ram=0x2000018A,
        cur_grp_ram=0x20000177,
        vcomp_va=0x0800DC1C,
        vcomp_orig14=bytes.fromhex('41f27c5188422cbf41f27c5080b2'),
        enc_inc_va=0x08009BF8,
        enc_dec_va=0x0800B654,
        enc_inc_m_va=0x08009C3E,
        enc_inc_m_resume=0x08009C5A,
        enc_inc_m_orig4=bytes.fromhex('6d4c215c'),
        enc_dec_m_va=0x0800B69A,
        enc_dec_m_resume=0x0800B6C4,
        enc_dec_m_orig4=bytes.fromhex('6b4f395c'),
        enc_inc_multi_va=0x08009C90,
        enc_inc_multi_resume=0x08009D1C,
        enc_inc_multi_orig4=bytes.fromhex('594b195c'),
        enc_dec_multi_va=0x0800B6EC,
        enc_dec_multi_resume=0x0800B776,
        enc_dec_multi_orig4=bytes.fromhex('574b195c'),
        imm_patches=(
            (0x0800D9A0, bytes.fromhex('5022'), bytes.fromhex('6422'), 'san_m_mov50'),
            (0x0800D9B0, bytes.fromhex('502b'), bytes.fromhex('642b'), 'san_m_cmp50'),
            (0x0800D9BA, bytes.fromhex('3d2b'), bytes.fromhex('512b'), 'san_multi_3d'),
            (0x0800E008, bytes.fromhex('502a'), bytes.fromhex('642a'), 'a9_m_cmp50'),
            (0x0800E044, bytes.fromhex('502a'), bytes.fromhex('642a'), 'a9_multi_cmp50'),
            (0x0800E050, bytes.fromhex('5022'), bytes.fromhex('6422'), 'a9_multi_mov50'),
            (0x0800F794, bytes.fromhex('5028'), bytes.fromhex('6428'), 'roller_m_1_cmp'),
            (0x0800F79C, bytes.fromhex('5020'), bytes.fromhex('6420'), 'roller_m_1_mov'),
            (0x0800F940, bytes.fromhex('5028'), bytes.fromhex('6428'), 'roller_m_2_cmp'),
            (0x0800F946, bytes.fromhex('5020'), bytes.fromhex('6420'), 'roller_m_2_mov'),
            (0x0800FAEA, bytes.fromhex('5028'), bytes.fromhex('6428'), 'roller_m_3_cmp'),
            (0x0800FAF0, bytes.fromhex('5020'), bytes.fromhex('6420'), 'roller_m_3_mov'),
            (0x080100BE, bytes.fromhex('c0f15000'), bytes.fromhex('c0f16400'), 'roller_multi_rsb50'),
            (0x080101A0, bytes.fromhex('5028'), bytes.fromhex('6428'), 'roller_multi_cmp50'),
            (0x080101A6, bytes.fromhex('5020'), bytes.fromhex('6420'), 'roller_multi_mov50'),
        ),
        m_render_va=0x0800C4D0,
        m_render_rsb50_va=0x0800C50A,
        m_render_post_tbb_va=0x0800C584,
        m_render_set1_va=0x0800C5C4,
        m_render_set1_orig8=bytes.fromhex('25a130681ef01efd'),
        m_render_dec10_va=0x0800C5E4,
        m_render_dec10_orig6=bytes.fromhex('1ca11ef04afd'),
        multi_render_va=0x0800C8C0,
        multi_render_rsb50_va=0x0800C8D2,
        multi_render_post_tbb_va=0x0800C930,
        disp_state_ram=0x200005C0,
        topbar_create_va=0x08034538,
        topbar_upd_va=0x080340E0,
        ui_font=0x08042FDC,
        main_frac_font=0x08062214,
        lv_is_valid=0x0802E8D4,
        lv_lbl_create=0x0802A278,
        lv_set_text=0x0802B008,
        lv_set_text_fmt=0x0802B07E,
        lv_set_pos=0x0802FEA4,
        lv_set_size=0x0802FF6A,
        lv_bg_color=0x08030252,
        lv_bg_opa=0x0803026A,
        lv_text_color=0x080303C0,
        lv_text_font=0x080303D8,
        lv_text_align=0x080303B6,
        lv_radius=0x080303A2,
        lv_add_flag=0x0802BC3E,
        lv_clear_flag=0x0802C566,
        ver_site=0x080386F0,
        ver_font=0x0804A538,
        grp_font_lit=0x08034998,
        grp_font_orig=0x0805232C,
        grp_font_new=0x0804DA78,
        lv_btn_create=0x08021F70,
        lv_obj_create=0x0802B170,
        lv_align=0x0802BD76,
        lv_add_event_cb=0x0802BBA0,
        lv_event_get_code=0x08027AFC,
        lv_roller_get_sel=0x08030E8E,
        save_flag_addr=0x200000B6,
        ui_redraw_addr=0x20000009,
        rf_rx_grp_ram=0x200000D0,
        rf_mode_ram=0x200000CE,
        setting_p3_hook_va=0x0803A39A,
        setting_p3_orig8=bytes.fromhex('d4f8a400f0f7e7fe'),
        pack_key_va=0x08009AF2,
        pack_key_orig4=bytes.fromhex('13780b70'),
        unpack_key_va=0x08020C4C,
        unpack_key_orig4=bytes.fromhex('03781370'),
        freset_bl_va=0x0800A070,
        freset_orig4=bytes.fromhex('01f0f0ff'),
        freset_target_va=0x0800C054,
        hss_rsb50_va=0x0800B0C8,
        rf_rx_m_va=0x0800E004,
        rf_rx_m_orig4=bytes.fromhex('0b480d49'),
        rf_rx_m_done_va=0x0800E0C2,
        grp_str1_va=0x0803C810,
        grp_str1_orig8=bytes.fromhex('08bfd4f8805003d0'),
        grp_str2_va=0x08012B62,
        grp_str2_orig4=bytes.fromhex('d7f88010'),
        grp_roller_idx_vas=(0x08012B72, 0x0803C8D2),
        grp_boot_cmp_va=0x0800DA80,
        grp_sync_va=0x0800AEC4,
        grp_sync_orig10=bytes.fromhex('1448007809388cf81300'),
        grp_cb_va=0x08012456,
        grp_cb_orig4=bytes.fromhex('0c480c4c'),
        grp_char_va=0x0803472C,
        grp_char_orig4=bytes.fromhex('00f13702'),
        dec_mode_ram=0x20000075,
        denom_1024_font=0x08057714,
        ar=AntiReplaySpec(
            ch_fn=0x080117C8,
            ch_hook_va=0x080117D6,
            ch_hook_orig4=bytes.fromhex('1748015d'),
            ch_resume_va=0x080117F4,
            ch_freq2_tbl=0x080403F2,
            ch_freq1_tbl=0x08040412,
            ch_freq0_tbl=0x08040432,
            ch_ram_addr=0x200000CF,
            rx_1a_va=0x0800D63C,
            rx_1a_beq_tgt=0x0800D64C,
            rx_1a_orig6=bytes.fromhex('38781a2804d0'),
            rx_hook_va=0x0800D68E,
            rx_hook_orig4=bytes.fromhex('11f045fe'),
            rx_resume_va=0x0800D6B4,
            rx_cs_wait=0x0801F31C,
            rx_tx_byte=0x0801F2B4,
            rx_spi_rx=0x0801F250,
            rx_gpio_set=0,
            rx_cs_pin=0x8000,
        ),
    ),
)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    """对标准 Lux Master V1.02 固件打私有密钥补丁（原位等长）。"""
    return apply_spec(SPEC, DEVICE, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    """静态校验 + Unicorn Cortex-M4 真机器码调用级验证。"""
    if options is None:
        # Each of these four original instructions changes independently.
        # These hints only select a layout. The full patch and reconstructed
        # source digest must still agree before emulation.
        ext = SPEC.ext_lm
        sites = {
            "unlock_1024": (ext.hss_rsb50_va, bytes.fromhex("c0f15000")),
            "overdrive_11": (ext.m_render_set1_va, ext.m_render_set1_orig8[:4]),
            "ui_redesign": (ext.topbar_create_va, bytes.fromhex("2de9f041")),
            "anti_replay": (ext.ar.rx_1a_va, ext.ar.rx_1a_orig6[:4]),
        }
        options = {
            name: patched[site - BASE:site - BASE + 4] != original
            for name, (site, original) in sites.items()
        }
    return verify_spec(SPEC, DEVICE, patched, key, options=options)
