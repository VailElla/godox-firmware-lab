# -*- coding: utf-8 -*-
"""Godox X2T-C (Z01 / CM4) V1.4 私有密钥 + 抗重放 + 16 组 + 1/1024..1.1/1 全功能补丁模块。"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import trigger_cm0_m4 as _fam  # noqa: E402

SPEC = _fam.TriggerSpec(
    device_id='x2tc_z01',
    name='Godox X2T-C (Z01 / CM4)',
    model='X2T-C Z01',
    firmware_version='V9.1.2',
    image='devices/x2tc_z01/firmware/X2T-C_V1.4.bin',
    base=0x08003000,
    sha256='98b7c58ec4ccefdfd179e1ed18b9a622517ec8c4ca875a3f382ea71145b0d2eb',
    image_size=70172,
    out_name='X2T-C_Z01_V1.4_key{key:04X}.bin',
    container_name='X2T-C_Z01_V1.4_key{key:04X}_container.bin',
    container_builtin=False,
    payload_size=0,
    payload_sha256='',
    embedded_name='',
    profile='cm4_cfn',
    notes='Z01 硬件版 (Cortex-M4, 70172B)。C.Fn 独立新增第 17 项 KEY（第 5 页第 1 项，settings[16]=0x200203EC）：OFF(0) 恢复原版 50024/(ID+1)；ON(1) 启用私有同步字 KEY^(ID&0x7F)；AR(2，抗重放) 启用 12B SPECK-64/128 滚动码 + 白化 + 8B 前导 + 密钥频偏 + 960us 发射窗。原版 LIGHT 与 BEEP 100% 完整保留；版本号显示 V9.1.2；C.Fn GROUP 新增 16(0-F) 全 16 组（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）；M 功率全档解锁 1/1024(0x64)..1/512(0x5A)..1/1(0x00)..1.1/1(0xFE) 且绝不跳过 1/1。',
    usage={'toggle': 'C.Fn 菜单第 5 页第 1 项独立 KEY 项：OFF(关闭) / ON(私有密钥) / AR(抗重放)，拨盘切换即时生效并随 Flash 持久化', 'on_state': 'ON: SYNC=KEY^(ID&0x7F)（支持 CH+ID 物理隔离）；AR: 同步启用 12B SPECK-64/128 滚动码与物理层防重放', 'off_state': 'OFF: 恢复原版同步字 50024/(ID+1) 及原版射频物理层参数', 'indicator': 'C.Fn 第 5 页第 1 项 KEY=OFF/ON/AR，右上角版本 V9.1.2；GROUP=16(0-F) 支持 16 组与 1/1024..1.1/1', 'side_effect': '无（原版 LIGHT 背光、BEEP 蜂鸣、CH、无线 ID 00..99 全部 100% 保留原版功能）', 'persistence': '是（KEY 与 16-bit 抗重放 Epoch 随原版 settings[0..19] 自动写入 Flash，掉电重启不丢失）'},
    sync_fn=0x0800D2CC,
    div_fn=0x00000000,
    write_reg=0x0801137A,
    delay_us=0x080110E4,
    strobe=0x0801148E,
    tail_helper=0x0800D2B0,
    flag_addr=0x200203EC,
    flag_on_val=1,
    id_addr=0x200203E2,
    reader_masks=(),
    pack_fn=0x08005324,
    x2t_enabled=True,
    x2t_is_9step=False,
    x2t_ram_base=0x20020000,
    x2t_fb_addr=0x200205C8,
    x2t_pack_end=0x0800580E,
    x2t_pack_prefix_hex='ff4910b5',
    x2t_pack_segs=((1, 85, 1), (1, 170, 1), (0, 63, 1), (1, 0, 1), (0, 924, 16), (0, 134, 16), (0, 940, 16), (0, 1136, 16), (0, 956, 32), (0, 860, 64), (0, 324, 1), (0, 65, 1), (0, 34, 2), (1, 0, 1), (0, 39, 1), (1, 255, 2), (0, 988, 20), (0, 1152, 16), (0, 150, 9), (1, 0, 3)),
    x2t_pack_b2_mask=0xE7,
    x2t_cc_init_fn=0x08011104,
    x2t_cc_init_prefix_hex='38b56ea0',
    x2t_wtx_fn=0x08011370,
    x2t_wb_fn=0x080114A6,
    x2t_wtx_callers=(0x080102B6, 0x08010366,),
    x2t_stx_delays=((134283980, '4ff41670', '4ff47070'), (134284144, '4ff4fa70', '4ff47070')),
    x2t_wreg_ar_sites=((134265540, 6, 4), (134265564, 8, 0)),
    x2t_rf_ch_fn=0x0800D284,
    x2t_rf_ch_orig8_hex='10b50446362004f0',
    x2t_sync_orig8_hex='10b54cf26831401c',
    x2t_freq_tbl=0x08012BDE,
    x2t_ar_ctr_addr=0x20021C14,
    x2t_cfn_orig_count=16,
    x2t_cfn_max_tbl=0x20020072,
    x2t_cfn_draw_fn=0x08004110,
    x2t_ver_start=0x0800414C,
    x2t_ver_end=0x08004180,
    x2t_ver_prefix_hex='1f220720',
    x2t_draw_small=0x08006F40,
    x2t_draw_glyph=0x08007108,
    x2t_draw_cfn_hl=0x080051F0,
    x2t_page_cnt_addr=0x08004182,
    x2t_page_cnt_orig_hex='0424',
    x2t_p4_cmp_addr=0x00000000,
    x2t_epilogue_addr=0x08005118,
    x2t_epilogue_orig_hex='089a0121',
    x2t_cursor_addr=0x20020047,
    x2t_group_draw_bl=0x08004E52,
    x2t_inc_cmp_addr=0x080093E8,
    x2t_inc_orig_hex='9d5cac42',
    x2t_inc_item_r=2,
    x2t_inc_cmax_addr=0x08009402,
    x2t_dec_hook_addr=0x08005A46,
    x2t_dec_orig_hex='435c03b35b1e4354',
    x2t_dec_cmax_addr=0x08005A5E,
    x2t_bv_fn=0x0800BE00,
    x2t_bv_pwr_addr=0x0800BE98,
    x2t_bv_pwr_orig_hex='bcf1500f',
    x2t_bv_pwr_new_hex='bcf1fe0f',
    x2t_bv_start=0x0800C008,
    x2t_bv_orig_hex='16f800c017f80080c44500d93454401cc0b21428f4d3',
    x2t_step_fn=0x0800CF84,
    x2t_step_end=0x0800D14E,
    x2t_step_prefix_hex='02467448',
    x2t_dec_all_min=((134241382, '4622'), (134241396, '5022')),
    x2t_inc_all_max=((134256152, '002a'),),
    x2t_psc_start=0x0800592C,
    x2t_psc_target=0x08005960,
    x2t_psc_orig_hex='d07a',
    x2t_dpm_start=0x08006978,
    x2t_dpm_end=0x08006C20,
    x2t_dpm_prefix_hex='2de9ff4f',
    x2t_dpm_helpers=(0x08006F78, 0x08006F40, 0x080070B0, 0x08006FB0, 0x08007060, 0x08007174,),
    x2t_state_base=0x20020020,
    x2t_page2_addr=0x2002003E,
    x2t_dec_gr=(134240698, '0a250f27', 5, 7),
    x2t_inc_gr=(134255446, '0a250f27', 5, 7),
    x2t_dec_pf=(134240994, '007b0028', 0),
    x2t_inc_pf=(134255756, '097b0029', 1),
    x2t_set_gr=(134271516, '1648a17f'),
    x2t_rf_gr_sites=((134263954, '387b012800d10d26', 4, 6), (134264810, '307b012800d10d27', 4, 7), (134269802, '387b012800d10d25', 4, 5)),
    x2t_hl_cmp_addr=0x08006E26,
    x2t_hl_cmp_orig_hex='0e2d',
    x2t_a9_fn=0x0800B41C,
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options)
