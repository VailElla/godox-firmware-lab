# -*- coding: utf-8 -*-
"""Godox X2T-C (Z02) V1.01 私有密钥 + 抗重放 + 16 组 + 1/1024..1.1/1 全功能补丁模块。"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import trigger_cm0_m4 as _fam  # noqa: E402

SPEC = _fam.TriggerSpec(
    device_id='x2tc',
    name='Godox X2T-C (Z02)',
    model='X2T-C Z02',
    firmware_version='V9.1.2',
    image='devices/x2tc/firmware/X2TC_Z02_V1.01.bin',
    base=0x08005000,
    sha256='d185e4101ad61422f2ac2bc9ee7ade1e6c245c6002361dfd50ed5f9e7b90210b',
    image_size=79748,
    out_name='X2TC_Z02_V1.01_key{key:04X}.bin',
    container_name=None,
    container_builtin=True,
    payload_size=79704,
    payload_sha256='f12927c54209ef258ae2246f9375063baad973ef0c857821169143aab2dde438',
    embedded_name='X2TC_Z02_V1.01.bin',
    profile='cm0_cfn',
    notes='Z02 硬件版 (Cortex-M0, G3 V2.0 原生容器 79748B)。C.Fn 独立新增第 18 项 KEY（第 5 页第 2 项，settings[17]=0x200009C9）：OFF(0) 恢复原版 50024/(ID+1)；ON(1) 启用私有同步字 KEY^(ID&0x7F)；AR(2，抗重放) 启用 12B SPECK-64/128 滚动码 + 白化 + 8B 前导 + 密钥频偏 + 960us 发射窗。原版 LIGHT 与 BEEP 100% 完整保留；版本号显示 V9.1.2；C.Fn GROUP 新增 16(0-F) 全 16 组（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）；M 功率全档解锁 1/1024(0x64)..1/512(0x5A)..1/1(0x00)..1.1/1(0xFE) 且绝不跳过 1/1。原版为 G3 V2.0 容器，输出自动重算 MD5 封回等长容器。',
    usage={'toggle': 'C.Fn 菜单第 5 页第 2 项独立 KEY 项：OFF(关闭) / ON(私有密钥) / AR(抗重放)，拨盘切换即时生效并随 Flash 持久化', 'on_state': 'ON: SYNC=KEY^(ID&0x7F)（支持 CH+ID 物理隔离）；AR: 同步启用 12B SPECK-64/128 滚动码与物理层防重放', 'off_state': 'OFF: 恢复原版同步字 50024/(ID+1) 及原版射频物理层参数', 'indicator': 'C.Fn 第 5 页第 2 项 KEY=OFF/ON/AR，右上角版本 V9.1.2；GROUP=16(0-F) 支持 16 组与 1/1024..1.1/1', 'side_effect': '无（原版 LIGHT 背光、BEEP 蜂鸣、CH、无线 ID 00..99 全部 100% 保留原版功能）', 'persistence': '是（KEY 与 16-bit 抗重放 Epoch 随原版 settings[0..19] 自动写入 Flash，掉电重启不丢失）'},
    sync_fn=0x0801184C,
    div_fn=0x080050EC,
    write_reg=0x08015CCE,
    delay_us=0x08015A2C,
    strobe=0x08015DB8,
    tail_helper=0x08011830,
    flag_addr=0x200009C9,
    flag_on_val=1,
    id_addr=0x200009BE,
    reader_masks=(),
    pack_fn=0x080073B4,
    x2t_enabled=True,
    x2t_is_9step=True,
    x2t_ram_base=0x20000000,
    x2t_fb_addr=0x20000268,
    x2t_pack_end=0x0800783C,
    x2t_pack_prefix_hex='70b5ff49',
    x2t_pack_segs=((1, 85, 1), (1, 170, 1), (0, 98, 1), (1, 0, 1), (0, 2424, 16), (0, 166, 16), (0, 2440, 16), (0, 2636, 16), (0, 2456, 32), (0, 2360, 64), (0, 13, 1), (0, 100, 1), (0, 70, 2), (1, 0, 1), (0, 75, 1), (1, 255, 2), (0, 2488, 20), (0, 2652, 16)),
    x2t_cc_init_fn=0x08015A4C,
    x2t_cc_init_prefix_hex='38b56ea0',
    x2t_wtx_fn=0x08015CC0,
    x2t_wb_fn=0x08015DD0,
    x2t_wtx_callers=(0x08014442, 0x080144FA,),
    x2t_stx_delays=((134300750, '4b24', '7824'), (134300932, 'ff20f530', '7820c000')),
    x2t_wreg_ar_sites=((134282996, 6, 4), (134283020, 8, 0)),
    x2t_rf_ch_fn=0x08011804,
    x2t_rf_ch_orig8_hex='10b50446362004f0',
    x2t_sync_orig8_hex='0c4a10b5411c1046',
    x2t_freq_tbl=0x08018514,
    x2t_ar_ctr_addr=0x20000D5C,
    x2t_cfn_orig_count=17,
    x2t_cfn_max_tbl=0x20000092,
    x2t_cfn_draw_fn=0x08006140,
    x2t_ver_start=0x08006174,
    x2t_ver_end=0x0800619C,
    x2t_ver_prefix_hex='1f222146',
    x2t_draw_small=0x08008F18,
    x2t_draw_glyph=0x080090D8,
    x2t_draw_cfn_hl=0x0800727C,
    x2t_page_cnt_addr=0x00000000,
    x2t_page_cnt_orig_hex='',
    x2t_p4_cmp_addr=0x00000000,
    x2t_epilogue_addr=0x080071A6,
    x2t_epilogue_orig_hex='089b0624',
    x2t_cursor_addr=0x2000006A,
    x2t_group_draw_bl=0x08006EA6,
    x2t_inc_cmp_addr=0x0800DC46,
    x2t_inc_orig_hex='8d5cac42',
    x2t_inc_item_r=2,
    x2t_inc_cmax_addr=0x0800DC5C,
    x2t_dec_hook_addr=0x08007AAE,
    x2t_dec_orig_hex='435c002b22d05b1e4354',
    x2t_dec_cmax_addr=0x08007AC6,
    x2t_bv_fn=0x0801004C,
    x2t_bv_pwr_addr=0x080100C8,
    x2t_bv_pwr_orig_hex='502f',
    x2t_bv_pwr_new_hex='fe2f',
    x2t_bv_start=0x080101DA,
    x2t_bv_orig_hex='164e275c0836365cb74201d900262654401cc0b21428f3d3',
    x2t_step_fn=0x080114A0,
    x2t_step_end=0x080116CE,
    x2t_step_prefix_hex='70b50c46',
    x2t_dec_all_min=((134249674, '4624'), (134249694, '5024'), (134249698, '5a24')),
    x2t_inc_all_max=((134274672, '0029'),),
    x2t_psc_start=0x080079AC,
    x2t_psc_target=0x080079E2,
    x2t_psc_orig_hex='0321',
    x2t_dpm_start=0x08008914,
    x2t_dpm_end=0x08008B9C,
    x2t_dpm_prefix_hex='ffb50c46',
    x2t_dpm_helpers=(0x08008F50, 0x08008F18, 0x08009088, 0x08008F88, 0x08009038, 0x08009134,),
    x2t_state_base=0x20000044,
    x2t_page2_addr=0x20000061,
    x2t_dec_gr=(134249030, '0a260f27', 6, 7),
    x2t_inc_gr=(134274002, '0a260f27', 6, 7),
    x2t_dec_pf=(134249288, '007b0028', 0),
    x2t_inc_pf=(134274274, '097b0029', 1),
    x2t_set_gr=(134289306, '1748697f'),
    x2t_rf_gr_sites=((134281326, '387b0f26012800d10d26', 4, 6), (134282226, '017b0f27012900d10d27', 4, 7), (134287494, '387b0f25012800d10d25', 4, 5)),
    x2t_hl_cmp_addr=0x08008DFC,
    x2t_hl_cmp_orig_hex='0e2b',
    x2t_a9_fn=0x0800F7E0,
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options)
