# -*- coding: utf-8 -*-
"""Godox X1R-C (G3)（Canon）V26 —— 私有密钥（CC2500 16 位硬件同步字）补丁模块。

基于共用引擎 ``keypatch/families/trigger_cm0_m4.py``（profile='cm0_x1r'）：
* 原版文件：``devices/x1rc/firmware/X1R-C_V26.bin``（24,024 B，sha256 ``caceafa3695ecb6c…``，基址 ``0x08003000``）。
* 开关机制：按住 CH 键同时开机切换私有密钥开关（全屏段码闪 1 秒 = 已开启 KEY；直接正常显示 = 已关闭回原版）。
* 兼容性：官方 CH 与 ID 100% 保持原版功能。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import trigger_cm0_m4 as _fam  # noqa: E402

SPEC = _fam.TriggerSpec(
    device_id='x1rc',
    name='Godox X1R-C (G3)',
    model='X1R-C',
    firmware_version='V9.1.2',
    image='devices/x1rc/firmware/X1R-C_V26.bin',
    base=0x08003000,
    sha256='caceafa3695ecb6ca02743c80350d5d852974fde5c0556ef4985a9f89bc95559',
    image_size=24024,
    out_name='X1R-C_V26_key{key:04X}.bin',
    profile='cm0_x1r',
    notes='STM32L0/L1 Data EEPROM[6]（0x08080006，独立开关零占原功能）按住 CH 键开机三态循环切换密钥模式（0=OFF 原版不闪 / 1=ON 私有密钥全屏闪 1 秒 / 2=AR 抗重放全屏闪 2 秒，TEST 复位清零）；AR 档开启 12B SPECK-64/128 滚动码 + 32-bit MAC + W=4096 滑动窗 + 4 机位独立计数 + KeeLoq 双帧重同步 + ATK 告警 + 硬件白化 + 8B 前导 + 密钥频偏；保留原版按住 GR+CH 开机设置无线 ID（00..99，写入 EEPROM[5] 后即时刷新同步字）；版本号改为 9.1（U 91）；接收组别扩展至全 16 组（A..F=0x0A..0x0F、0..9=0x00..0x09、ALL=0x50）并修复原版 5 字节数组越界写；Canon RF 功率映射扩展支持 1.1/1(0xFE) 与 1/512..1/1024(0x5A..0x64) 转发。',
    usage={'on': '按住 CH 键同时开机三态循环切换：OFF（不闪）-> ON 私有密钥（全屏闪 1 秒）-> AR 抗重放（全屏闪 2 秒）-> OFF', 'tip': '独立 EEPROM[6]（0x08080006）保存 0=OFF/1=ON/2=AR 三态；按住 GR+CH 开机调无线 ID（00..99）保存即时刷新同步字；AR 档同时支持 4 机位 TX_ID 0..3；GR 键循环切换全 16 组（A..F, 0..9）；按住 TEST 开机恢复出厂自动清零。', 'toggle': '按住 CH 键开机三态循环（ON 闪 1 秒 / AR 抗重放闪 2 秒 / OFF 不闪直接进主界面）', 'on_state': 'ON 档：CC2500 同步字切换为 KEY ^ (ID & 0x7F)；AR 档：同步字 + 12B SPECK-64/128 滚动码/MAC + 白化 + 8B 前导 + 密钥频偏', 'off_state': '恢复原版公式 50024/(ID+1) 及原版 4B 帧/频点，正常兼容原版引闪器', 'indicator': '按住 CH 开机切至 ON 闪约 1 秒、切至 AR 抗重放闪约 2 秒、切回 OFF 不闪；按住 GR 开机显示版本 U 91', 'side_effect': '仅复用原版隐藏按住 CH 开机全屏段码测试分支，CH/ID/GR 全部独立可用', 'persistence': '是（独立写入 STM32 Data EEPROM[6] = 0x08080006，按住 TEST 开机复位清零）'},
    container_name='X1R-C_V26_key{key:04X}_container.bin',
    sync_fn=0x080070FC,
    orig_sync_hex='0c4a10b5411c1046fbf7f4ff0446010a042001f066fbe1b2052001f062fb142001f016fa332001f0d1fb7d20c00001f00ffa10bd68c30000',
    div_fn=0x080030F0,
    write_reg=0x080087DE,
    delay_us=0x0800854C,
    strobe=0x080088C8,
    flag_addr=0x08080006,
    flag_on_val=1,
    id_addr=0x20000115,
    eread=0x08003938,
    ewrite=0x08003944,
    ch_pwr=0x08003852,
    ch_orig_hex='0d493c20087007480670',
    lcd_flag=0x20000119,
    lcd_test=0x2000011A,
    rst_bl=0x08003732,
    rst_orig_hex='00f007f9',
    rst_cave=0x08003010,
    rst_cave_orig_hex='00000000000000000000000000000000',
    tog_cave=0x08003080,
    tog_cave_orig_hex='00000000e73000080000000000000000e730000800000000e7300008e7300008e7300008e7300008e7300008e7300008e7300008e730000800000000e7300008',
    x1r_ver_entry=0x08005DA6,
    x1r_ver_end=0x08005DBC,
    x1r_draw14_fn=0x08005BEC,
    x1r_draw7_fn=0x08005C74,
    x1r_gr_addr=0x20000116,
    x1r_gr_eeload_cmp=0x08006BDA,
    x1r_gr_dec_wrap=0x08003640,
    x1r_gr_inc_wrap=0x0800591E,
    x1r_gr_draw_start=0x080038DA,
    x1r_gr_draw_orig_hex='002809d0012809d002280bd003280bd0042806d10e2002e00a2000e00b2002f078f9',
    x1r_rf_gr_hook=0x08006D0A,
    x1r_rf_gr_orig_hex='00780a30',
    x1r_rf_gr_reg=0,
    x1r_id_save_bl=0x08007052,
    x1r_id_save_orig_hex='fcf777fc',
    x1r_pwr1_addr=0x08006C2E,
    x1r_pwr1_orig_hex='ff2802d0502801d3402070474d2801d33d207047492801d33a207047462801d338207047432801d3352070473f2801d3322070473c2801d330207047392801d32d207047352801d32a207047322801d3282070472f2801d3252070472b2801d322207047282801d320207047252801d31d207047212801d31a2070471e2801d3182070471b2801d315207047172801d312207047142801d310207047112801d30d2070470d2801d30a2070470a2801d308207047072801d305207047032801d30220704700207047',
    x1r_pwr1_mode='canon',
    ver_patches=(
        (0x08005DAE, '0220', '0920', '版本号显示十位 2 -> 9（U 91）'),
        (0x08005DB6, '0620', '0120', '版本号显示个位 6 -> 1（U 91）'),
    ),
    extra_patches=(
        (0x080076D8, '8255', '0270', '修复 X1R-C 5 字节数组 strb r2,[r0,r6] -> strb r2,[r0,#0] 避免 16 组越界写'),
    ),
    rx_ar_cc_init_fn=0x08008570,
    rx_ar_cc_init_orig_hex='38b56ea00068009001252921002000f02ef92e21012000f02af90621022000f026f90121032000f022f9c321042000f01ef96821052000f01af90421062000f016f90021072000f012f90021082000f00ef90021092000f00af900210a2000f006f907210b2000f002f900210c2000f0fef8544c52482178415c0d2000f0f7f84f4821782030415c0e2000f0f0f84c4821784030415c0f2000f0e9f81d21102000f0e5f83b21112000f0e1f87321122000f0ddf82221132000f0d9f8f821142000f0d5f80021152000f0d1f80721162000f0cdf83021172000f0c9f80821182000f0c5f81d21192000f0c1f81c211a2000f0bdf8c7211b2000f0b9f800211c2000f0b5f8b2211d2000f0b1f878211f2000f0adf806211e2000f0a9f87121202000f0a5f8b621212000f0a1f81021222000f09df8ea21232000f099f80a21242000f095f80021252000f091f81121262000f08df84121272000f089f80021282000f085f85921292000f081f87f212a2000f07df83f212b2000f079f888212c2000f075f831212d2000f071f80b212e2000f06df82a4669467e2000f0e9f8332000f0daf87d24e4002046fff717ff392000f0d2f82046fff711ff38bdfe000000588c000814010020',
    rx_ar_rf_ch_fn=0x080070A8,
    rx_ar_rf_ch_orig_hex='10b50446362001f00bfc1148015d0d2001f091fb0e482030015d0e2001f08bfb0b484030015d0f2001f085fb142001f039fa332001f0f4fb7d20c00001f032fa3a2001f0edfb342001f0eafb10bd0000588c0008',
    rx_ar_rxf_fn=0x08008738,
    rx_ar_rxf_orig_hex='0a4610b50146ff2000f0acf810bd',
    rx_ar_wr_orig_hex='012201a9',
    rx_ar_rb_fn=0x0800889C,
    rx_ar_wb_fn=0x080088E0,
    rx_ar_ch_addr=0x20000114,
    rx_ar_freq_tbl=0x08008C58,
    rx_ar_state_addr=0x200002F0,
    rx_ar_k128_cave=0x08003068,
    rx_ar_k128_orig_hex='e7300008e7300008e7300008e7300008',
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options=options)
