# -*- coding: utf-8 -*-
"""Godox X1R-S (G3)（Sony）V05 —— 私有密钥（CC2500 16 位硬件同步字）补丁模块。

基于共用引擎 ``keypatch/families/trigger_cm0_m4.py``（profile='cm0_x1r'）：
* 原版文件：``devices/x1rs/firmware/X1R-S_V05.bin``（23,884 B，sha256 ``fd9a48f69b6df59f…``，基址 ``0x08003000``）。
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
    device_id='x1rs',
    name='Godox X1R-S (G3)',
    model='X1R-S',
    firmware_version='V9.1.2',
    image='devices/x1rs/firmware/X1R-S_V05.bin',
    base=0x08003000,
    sha256='fd9a48f69b6df59f99df97c803e767b6101a57ebb2856394e54d1c677bf913f3',
    image_size=23884,
    out_name='X1R-S_V05_key{key:04X}.bin',
    profile='cm0_x1r',
    notes='STM32L0/L1 Data EEPROM[6]（0x08080006，独立开关零占原功能）按住 CH 键开机三态循环切换密钥模式（0=OFF 原版不闪 / 1=ON 私有密钥全屏闪 1 秒 / 2=AR 抗重放全屏闪 2 秒，TEST 复位清零）；AR 档开启 12B SPECK-64/128 滚动码 + 32-bit MAC + W=4096 滑动窗 + 4 机位独立计数 + KeeLoq 双帧重同步 + ATK 告警 + 硬件白化 + 8B 前导 + 密钥频偏；保留原版按住 GR+CH 开机设置无线 ID（00..99，写入 EEPROM[5] 后即时刷新同步字）；版本号改为 9.1（U 91）；接收组别扩展至全 16 组（A..F=0x0A..0x0F、0..9=0x00..0x09、ALL=0x50）；Sony RF 两阶段功率映射扩展支持 1.1/1(0xFE) 与 1/512..1/1024(0x5A..0x64) 转发。',
    usage={'on': '按住 CH 键同时开机三态循环切换：OFF（不闪）-> ON 私有密钥（全屏闪 1 秒）-> AR 抗重放（全屏闪 2 秒）-> OFF', 'tip': '独立 EEPROM[6]（0x08080006）保存 0=OFF/1=ON/2=AR 三态；按住 GR+CH 开机调无线 ID（00..99）保存即时刷新同步字；AR 档同时支持 4 机位 TX_ID 0..3；GR 键循环切换全 16 组（A..F, 0..9）；按住 TEST 开机恢复出厂自动清零。', 'toggle': '按住 CH 键开机三态循环（ON 闪 1 秒 / AR 抗重放闪 2 秒 / OFF 不闪直接进主界面）', 'on_state': 'ON 档：CC2500 同步字切换为 KEY ^ (ID & 0x7F)；AR 档：同步字 + 12B SPECK-64/128 滚动码/MAC + 白化 + 8B 前导 + 密钥频偏', 'off_state': '恢复原版公式 50024/(ID+1) 及原版 4B 帧/频点，正常兼容原版引闪器', 'indicator': '按住 CH 开机切至 ON 闪约 1 秒、切至 AR 抗重放闪约 2 秒、切回 OFF 不闪；按住 GR 开机显示版本 U 91', 'side_effect': '仅复用原版隐藏按住 CH 开机全屏段码测试分支，CH/ID/GR 全部独立可用', 'persistence': '是（独立写入 STM32 Data EEPROM[6] = 0x08080006，按住 TEST 开机复位清零）'},
    container_name='X1R-S_V05_key{key:04X}_container.bin',
    sync_fn=0x080070E0,
    orig_sync_hex='0c4a10b5411c1046fcf702f80446010a042001f07ef9e1b2052001f07af9142001f03bf8332001f0e9f97d20c00001f034f810bd68c30000',
    div_fn=0x080030F0,
    write_reg=0x080083F2,
    delay_us=0x0800817A,
    strobe=0x080084DC,
    flag_addr=0x08080006,
    flag_on_val=1,
    id_addr=0x2000011A,
    eread=0x08003914,
    ewrite=0x08003920,
    ch_pwr=0x0800382E,
    ch_orig_hex='0d493c20087007480670',
    lcd_flag=0x2000011F,
    lcd_test=0x20000120,
    rst_bl=0x0800370E,
    rst_orig_hex='00f007f9',
    rst_cave=0x08003010,
    rst_cave_orig_hex='00000000000000000000000000000000',
    tog_cave=0x08003080,
    tog_cave_orig_hex='00000000e73000080000000000000000e730000800000000e7300008e7300008e7300008e7300008e7300008e7300008e7300008e730000800000000e7300008',
    x1r_ver_entry=0x08005F44,
    x1r_ver_end=0x08005F56,
    x1r_draw14_fn=0x08005DFC,
    x1r_draw7_fn=0x08005E84,
    x1r_gr_addr=0x2000011B,
    x1r_gr_eeload_cmp=0x08006AB6,
    x1r_gr_dec_wrap=0x0800361C,
    x1r_gr_inc_wrap=0x08005B2A,
    x1r_gr_draw_start=0x080038B6,
    x1r_gr_draw_orig_hex='002809d0012809d002280bd003280bd0042806d10e2002e00a2000e00b2002f092fa',
    x1r_rf_gr_hook=0x08006BE6,
    x1r_rf_gr_orig_hex='1b780a33',
    x1r_rf_gr_reg=3,
    x1r_id_save_bl=0x08007036,
    x1r_id_save_orig_hex='fcf773fc',
    x1r_pwr1_addr=0x08006B0A,
    x1r_pwr1_orig_hex='ff2802d0502801d3502070474d2801d34d207047492801d349207047462801d346207047432801d3432070473f2801d33f2070473c2801d33c207047392801d339207047352801d335207047322801d3322070472f2801d32f2070472b2801d32b207047282801d328207047252801d325207047212801d3212070471e2801d31e2070471b2801d31b207047172801d317207047142801d314207047112801d3112070470d2801d30d2070470a2801d30a207047072801d307207047032801d30320704700207047',
    x1r_pwr1_mode='passthrough',
    x1r_pwr2_addr=0x08003CF0,
    x1r_pwr2_orig_hex='012905d0ff2802d0502869d3f02070476249ff2862d0502801d3e72036e04d2801d3e82032e0492801d3e9202ee0462801d3ea202ae0432801d3eb2026e03f2801d3ec2022e03c2801d3ed201ee0392801d3ee201ae0352801d3ef2016e0322801d3f02012e02f2801d3f1200ee02b2801d3f2200ae0282801d3f32006e0252801d3f42002e0212803d3f52000220a7070471e2801d3f62020e01b2801d3f7201ce0172801d3f82018e0142801d3f92014e0112801d3fa2010e00d2801d3fb200ce00a2801d3fc2008e0072801d3fd2004e0032801d3fe2000e0ff200122d6e74d2801d3f1207047492801d3f3207047462801d3f4207047432801d3f52070473f2801d3f72070473c2801d3f8207047392801d3f9207047352801d3fb207047322801d3fc2070472f2801d3fd2070472b2801d3ff207047282801d3c0207047252801d3c1207047212801d3c32070471e2801d3c42070471b2801d3c5207047172801d3c7207047142801d3c8207047112801d3c92070470d2801d3cb2070470a2801d3cc207047072801d3cd207047032801d3cf207047d0207047',
    x1r_pwr2_mode='sony',
    x1r_sony_flag_addr=0x20000126,
    ver_patches=(
        (0x08005F4C, '0846', '0920', '版本号显示十位 0 -> 9（U 91）'),
        (0x08005F54, '0520', '0120', '版本号显示个位 5 -> 1（U 91）'),
    ),
    rx_ar_cc_init_fn=0x0800819C,
    rx_ar_cc_init_orig_hex='38b56aa00068009001242921002000f022f92e21012000f01ef90621022000f01af90121032000f016f9c321042000f012f96821052000f00ef90421062000f00af90021072000f006f90021082000f002f90021092000f0fef800210a2000f0faf807210b2000f0f6f800210c2000f0f2f85c210d2000f0eef8ce210e2000f0eaf8c4210f2000f0e6f81d21102000f0e2f83b21112000f0def87321122000f0daf82221132000f0d6f8f821142000f0d2f80021152000f0cef80721162000f0caf83021172000f0c6f80821182000f0c2f81d21192000f0bef81c211a2000f0baf8c7211b2000f0b6f800211c2000f0b2f8b2211d2000f0aef878211f2000f0aaf806211e2000f0a6f87121202000f0a2f8b621212000f09ef81021222000f09af8ea21232000f096f80a21242000f092f80021252000f08ef81121262000f08af84121272000f086f80021282000f082f85921292000f07ef87f212a2000f07af83f212b2000f076f888212c2000f072f831212d2000f06ef80b212e2000f06af8224669467e2000f0e6f8332000f0d7f87d24e4002046fff721ff392000f0cff82046fff71bff38bd0000fe000000',
    rx_ar_rf_ch_fn=0x0800708C,
    rx_ar_rf_ch_orig_hex='10b50446362001f023fa1148015d0d2001f0a9f90e482030015d0e2001f0a3f90b484030015d0f2001f09df9142001f05ef8332001f00cfa7d20c00001f057f83a2001f005fa342001f002fa10bd0000188a0008',
    rx_ar_rxf_fn=0x0800834C,
    rx_ar_rxf_orig_hex='0a4610b50146ff2000f0acf810bd',
    rx_ar_wr_orig_hex='012201a9',
    rx_ar_rb_fn=0x080084B0,
    rx_ar_wb_fn=0x080084F4,
    rx_ar_ch_addr=0x20000119,
    rx_ar_freq_tbl=0x08008A18,
    rx_ar_state_addr=0x20000310,
    rx_ar_k128_cave=0x08003068,
    rx_ar_k128_orig_hex='e7300008e7300008e7300008e7300008',
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options=options)
