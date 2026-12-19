# -*- coding: utf-8 -*-
"""Godox X2T-S (Z01 / CM4) V1.4 私有密钥 + 抗重放 + 16 组 + 1/1024..1.1/1 全功能补丁模块。"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import trigger_cm0_m4 as _fam  # noqa: E402

SPEC = _fam.TriggerSpec(
    device_id='x2ts',
    name='Godox X2T-S (Z01 / CM4)',
    model='X2T-S Z01',
    firmware_version='V9.1.2',
    image='devices/x2ts/firmware/X2T-S_V1.4.bin',
    base=0x08003000,
    sha256='478476447ff8d55496180facf578662dcbf9a1af0cf21f79df048b7df0a76efc',
    image_size=58628,
    out_name='X2T-S_Z01_V1.4_key{key:04X}.bin',
    container_name='X2TS_Z01_V1.4_key{key:04X}_container.bin',
    container_builtin=False,
    payload_size=0,
    payload_sha256='',
    embedded_name='',
    profile='cm4_cfn',
    notes='Z01 硬件版 (Cortex-M4, 58628B)。C.Fn 独立新增第 18 项 KEY（第 5 页第 2 项，settings[17]=0x200203F1）：OFF(0) 恢复原版 50024/(ID+1)；ON(1) 启用私有同步字 KEY^(ID&0x7F)；AR(2，抗重放) 启用 12B SPECK-64/128 滚动码 + 白化 + 8B 前导 + 密钥频偏 + 960us 发射窗。原版 LIGHT 与 BEEP 100% 完整保留；版本号显示 V9.1.2；C.Fn GROUP 新增 16(0-F) 全 16 组（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）；M 功率全档解锁 1/1024(0x64)..1/512(0x5A)..1/1(0x00)..1.1/1(0xFE) 且绝不跳过 1/1。',
    usage={'toggle': 'C.Fn 菜单第 5 页第 2 项独立 KEY 项：OFF(关闭) / ON(私有密钥) / AR(抗重放)，拨盘切换即时生效并随 Flash 持久化', 'on_state': 'ON: SYNC=KEY^(ID&0x7F)（支持 CH+ID 物理隔离）；AR: 同步启用 12B SPECK-64/128 滚动码与物理层防重放', 'off_state': 'OFF: 恢复原版同步字 50024/(ID+1) 及原版射频物理层参数', 'indicator': 'C.Fn 第 5 页第 2 项 KEY=OFF/ON/AR，右上角版本 V9.1.2；GROUP=16(0-F) 支持 16 组与 1/1024..1.1/1', 'side_effect': '无（原版 LIGHT 背光、BEEP 蜂鸣、CH、无线 ID 00..99 全部 100% 保留原版功能）', 'persistence': '是（KEY 与 16-bit 抗重放 Epoch 随原版 settings[0..19] 自动写入 Flash，掉电重启不丢失）'},
    sync_fn=0x0800C8F8,
    div_fn=0x00000000,
    write_reg=0x0800E842,
    delay_us=0x0800E5AA,
    strobe=0x0800E932,
    tail_helper=0x0800C8DC,
    flag_addr=0x200203F1,
    flag_on_val=1,
    id_addr=0x200203E6,
    reader_masks=(),
    pack_fn=0x08005554,
    x2t_enabled=True,
    x2t_is_9step=False,
    x2t_ram_base=0x20020000,
    x2t_fb_addr=0x200205F4,
    x2t_pack_end=0x08005A3A,
    x2t_pack_prefix_hex='ff4910b5',
    x2t_pack_segs=((1, 85, 1), (1, 170, 1), (0, 70, 1), (1, 0, 1), (0, 928, 16), (0, 134, 16), (0, 944, 16), (0, 1140, 16), (0, 960, 32), (0, 864, 64), (0, 318, 1), (0, 72, 1), (0, 42, 2), (1, 0, 1), (0, 47, 1), (1, 255, 2), (0, 992, 20), (0, 1156, 16), (0, 150, 9), (1, 0, 3)),
    x2t_cc_init_fn=0x0800E5CC,
    x2t_cc_init_prefix_hex='38b56ea0',
    x2t_wtx_fn=0x0800E838,
    x2t_wb_fn=0x0800E94A,
    x2t_wtx_callers=(0x0800D38E, 0x0800D3BE,),
    x2t_stx_delays=((134271896, '4ff41670', '4ff47070'), (134271944, '4ff4fa70', '4ff47070')),
    x2t_wreg_ar_sites=((134263732, 6, 4), (134263756, 8, 0)),
    x2t_rf_ch_fn=0x0800C8B0,
    x2t_rf_ch_orig8_hex='10b50446362002f0',
    x2t_sync_orig8_hex='10b54cf26831401c',
    x2t_freq_tbl=0x0800FF94,
    x2t_ar_ctr_addr=0x20021C3C,
    x2t_cfn_orig_count=17,
    x2t_cfn_max_tbl=0x20020072,
    x2t_cfn_draw_fn=0x080040B4,
    x2t_ver_start=0x080040F0,
    x2t_ver_end=0x08004124,
    x2t_ver_prefix_hex='1f220720',
    x2t_draw_small=0x080070D8,
    x2t_draw_glyph=0x080072A0,
    x2t_draw_cfn_hl=0x08005248,
    x2t_page_cnt_addr=0x00000000,
    x2t_page_cnt_orig_hex='',
    x2t_p4_cmp_addr=0x00000000,
    x2t_epilogue_addr=0x08005170,
    x2t_epilogue_orig_hex='089a0121',
    x2t_cursor_addr=0x2002004E,
    x2t_group_draw_bl=0x08004DDE,
    x2t_inc_cmp_addr=0x08009234,
    x2t_inc_orig_hex='9d5cac42',
    x2t_inc_item_r=2,
    x2t_inc_cmax_addr=0x0800924E,
    x2t_dec_hook_addr=0x08005C8A,
    x2t_dec_orig_hex='435c03b35b1e4354',
    x2t_dec_cmax_addr=0x08005CA2,
    x2t_bv_fn=0x0800B6F4,
    x2t_bv_pwr_addr=0x0800B784,
    x2t_bv_pwr_orig_hex='bcf1500f',
    x2t_bv_pwr_new_hex='bcf1fe0f',
    x2t_bv_start=0x0800B8F4,
    x2t_bv_orig_hex='16f800c017f80080c44500d93454401cc0b21428f4d3',
    x2t_step_fn=0x0800C5B8,
    x2t_step_end=0x0800C782,
    x2t_step_prefix_hex='02467448',
    x2t_dec_all_min=((134241962, '4622'), (134241976, '5022')),
    x2t_inc_all_max=((134255716, '002a'),),
    x2t_psc_start=0x08005B56,
    x2t_psc_target=0x08005B8A,
    x2t_psc_orig_hex='d87a',
    x2t_dpm_start=0x08006B10,
    x2t_dpm_end=0x08006DB8,
    x2t_dpm_prefix_hex='2de9ff4f',
    x2t_dpm_helpers=(0x08007110, 0x080070D8, 0x08007248, 0x08007148, 0x080071F8, 0x0800730C,),
    x2t_state_base=0x20020028,
    x2t_page2_addr=0x20020045,
    x2t_dec_gr=(134241278, '0a250f27', 5, 7),
    x2t_inc_gr=(134255010, '0a250f27', 5, 7),
    x2t_dec_pf=(134241574, '007b0028', 0),
    x2t_inc_pf=(134255320, '097b0029', 1),
    x2t_set_gr=(134269002, '1648617f'),
    x2t_rf_gr_sites=((134262166, '387b012800d10d26', 4, 6), (134262998, '087b012800d10d27', 4, 7)),
    x2t_hl_cmp_addr=0x08006FBE,
    x2t_hl_cmp_orig_hex='0e2d',
    x2t_a9_fn=0x0800AD1C,
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options)
