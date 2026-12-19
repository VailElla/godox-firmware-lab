# -*- coding: utf-8 -*-
"""Godox X2T-N (标准版 · CM0) V1.43 私有密钥 + 抗重放 + 16 组 + 1/1024..1.1/1 全功能补丁模块。"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import trigger_cm0_m4 as _fam  # noqa: E402

SPEC = _fam.TriggerSpec(
    device_id='x2tn',
    name='Godox X2T-N (标准版 · CM0)',
    model='X2T-N',
    firmware_version='V9.1.2',
    image='devices/x2tn/firmware/X2TN_V1.43.bin',
    base=0x08003000,
    sha256='8c8b4832ca24a5fe4198fa30246c40cab6439d000ad3c6801c97dfb8778e72ed',
    image_size=69064,
    out_name='X2TN_V1.43_key{key:04X}.bin',
    container_name='X2TN_V1.43_key{key:04X}_container.bin',
    container_builtin=False,
    payload_size=0,
    payload_sha256='',
    embedded_name='',
    profile='cm0_cfn',
    notes='标准版 (Cortex-M0)。C.Fn 独立新增第 17 项 KEY（第 5 页第 1 项，settings[16]=0x20000D9F）：OFF(0) 恢复原版 50024/(ID+1)；ON(1) 启用私有同步字 KEY^(ID&0x7F)；AR(2，抗重放) 启用 12B SPECK-64/128 滚动码 + 白化 + 8B 前导 + 密钥频偏 + 960us 发射窗。原版 LIGHT 与 BEEP 100% 完整保留；版本号显示 V9.1.2；C.Fn GROUP 新增 16(0-F) 全 16 组（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）；M 功率全档解锁 1/1024(0x64)..1/512(0x5A)..1/1(0x00)..1.1/1(0xFE) 且绝不跳过 1/1。',
    usage={'toggle': 'C.Fn 菜单第 5 页第 1 项独立 KEY 项：OFF(关闭) / ON(私有密钥) / AR(抗重放)，拨盘切换即时生效并随 Flash 持久化', 'on_state': 'ON: SYNC=KEY^(ID&0x7F)（支持 CH+ID 物理隔离）；AR: 同步启用 12B SPECK-64/128 滚动码与物理层防重放', 'off_state': 'OFF: 恢复原版同步字 50024/(ID+1) 及原版射频物理层参数', 'indicator': 'C.Fn 第 5 页第 1 项 KEY=OFF/ON/AR，右上角版本 V9.1.2；GROUP=16(0-F) 支持 16 组与 1/1024..1.1/1', 'side_effect': '无（原版 LIGHT 背光、BEEP 蜂鸣、CH、无线 ID 00..99 全部 100% 保留原版功能）', 'persistence': '是（KEY 与 16-bit 抗重放 Epoch 随原版 settings[0..19] 自动写入 Flash，掉电重启不丢失）'},
    sync_fn=0x0800D890,
    div_fn=0x080030F0,
    write_reg=0x08011366,
    delay_us=0x08011100,
    strobe=0x08011424,
    tail_helper=0x0800D874,
    flag_addr=0x20000D9F,
    flag_on_val=1,
    id_addr=0x20000D95,
    reader_masks=(),
    pack_fn=0x08004F34,
    x2t_enabled=True,
    x2t_is_9step=False,
    x2t_ram_base=0x20000000,
    x2t_fb_addr=0x200005DC,
    x2t_pack_end=0x080053F6,
    x2t_pack_prefix_hex='10b5ff49',
    x2t_pack_segs=((1, 85, 1), (1, 170, 1), (0, 361, 1), (1, 0, 1), (0, 3407, 16), (0, 426, 16), (0, 3423, 16), (0, 3718, 16), (0, 3439, 32), (0, 3343, 64), (0, 278, 1), (0, 363, 1), (0, 330, 2), (1, 0, 1), (0, 335, 1), (1, 255, 2), (0, 3471, 20), (0, 3734, 16), (0, 442, 9), (1, 0, 3)),
    x2t_pack_b2_mask=0xF7,
    x2t_cc_init_fn=0x08011120,
    x2t_cc_init_prefix_hex='38b56ea0',
    x2t_wtx_fn=0x08011358,
    x2t_wb_fn=0x08011440,
    x2t_wtx_callers=(0x0800F7B2, 0x0800F870, 0x0800F8AE,),
    x2t_stx_delays=((134281148, '4b20', '7820'), (134281400, 'ff20f530', '7820c000')),
    x2t_wreg_ar_sites=((134268992, 6, 4), (134269016, 8, 0), (134269868, 6, 4), (134281276, 6, 4), (134281314, 6, 1)),
    x2t_rf_ch_fn=0x0800D848,
    x2t_rf_ch_orig8_hex='10b50446362003f0',
    x2t_sync_orig8_hex='0c4a10b5411c1046',
    x2t_freq_tbl=0x08013B3E,
    x2t_ar_ctr_addr=0x20000FF4,
    x2t_cfn_orig_count=16,
    x2t_cfn_max_tbl=0x20000196,
    x2t_cfn_draw_fn=0x08003C50,
    x2t_ver_start=0x08003C88,
    x2t_ver_end=0x08003CAE,
    x2t_ver_prefix_hex='1f220720',
    x2t_draw_small=0x08006A68,
    x2t_draw_glyph=0x08006C28,
    x2t_draw_cfn_hl=0x08004CB8,
    x2t_page_cnt_addr=0x08003CB0,
    x2t_page_cnt_orig_hex='0424',
    x2t_p4_cmp_addr=0x00000000,
    x2t_epilogue_addr=0x08004BE2,
    x2t_epilogue_orig_hex='089b0624',
    x2t_cursor_addr=0x20000171,
    x2t_group_draw_bl=0x0800491C,
    x2t_inc_cmp_addr=0x0800AC02,
    x2t_inc_orig_hex='555cac42',
    x2t_inc_item_r=1,
    x2t_inc_cmax_addr=0x0800AC18,
    x2t_dec_hook_addr=0x0800563E,
    x2t_dec_orig_hex='435c002b22d05b1e4354',
    x2t_dec_cmax_addr=0x08005656,
    x2t_bv_fn=0x0800C948,
    x2t_bv_pwr_addr=0x0800C9BA,
    x2t_bv_pwr_orig_hex='502e',
    x2t_bv_pwr_new_hex='fe2e',
    x2t_bv_start=0x0800CAAC,
    x2t_bv_orig_hex='154b165c1b1d1b5c9e4200d91454401cc0b21428f4d3',
    x2t_step_fn=0x0800D548,
    x2t_step_end=0x0800D71A,
    x2t_step_prefix_hex='02467648',
    x2t_dec_all_min=((134240332, '4621'), (134240346, '5021')),
    x2t_inc_all_max=((134262302, '0029'),),
    x2t_psc_start=0x08005572,
    x2t_psc_target=0x080055A0,
    x2t_psc_orig_hex='d87a',
    x2t_dpm_start=0x08006478,
    x2t_dpm_end=0x080066EC,
    x2t_dpm_prefix_hex='ffb50c46',
    x2t_dpm_helpers=(0x08006AA0, 0x08006A68, 0x08006BD8, 0x08006AD8, 0x08006B88, 0x08006C84,),
    x2t_state_base=0x20000148,
    x2t_page2_addr=0x20000148,
    x2t_dec_gr=(134239702, '0a260f27', 6, 7),
    x2t_inc_gr=(134261646, '0a260f27', 6, 7),
    x2t_dec_pf=(134239958, '007b0028', 0),
    x2t_inc_pf=(134261920, '097b0029', 1),
    x2t_set_gr=(134272992, '16482978'),
    x2t_rf_gr_sites=((134267334, '387b0f26012800d10d26', 4, 6), (134268262, '307b0f27012800d10d27', 4, 7)),
    x2t_hl_cmp_addr=0x0800694C,
    x2t_hl_cmp_orig_hex='0e2b',
    x2t_a9_fn=0x0800C148,
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options)
