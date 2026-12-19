# -*- coding: utf-8 -*-
"""Godox XR（通用热靴接收器）V1.04 —— 私有密钥（CC2500 16 位硬件同步字）补丁模块。

基于共用引擎 ``keypatch/families/trigger_cm0_m4.py``（profile='cm4_xr'）：
* 原版文件：``devices/xr/firmware/XR_V1.04.bin``（63,126 B，sha256 ``53e3ba0abbc9e622…``，基址 ``0x08005000``）。
* 开关机制：菜单中将 STBY（自动休眠）设为 OFF 开启私有密钥；设为 60 / 30 / 90 恢复原版公式。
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
    device_id='xr',
    name='Godox XR',
    model='XR',
    firmware_version='V9.1.2',
    image='devices/xr/firmware/XR_V1.04.bin',
    base=0x08005000,
    sha256='53e3ba0abbc9e6229dfb9221236831d0a11685a637744690a8af1239de750a58',
    image_size=63126,
    out_name='XR_V1.04_key{key:04X}.bin',
    profile='cm4_xr',
    notes='菜单项数由 6 项扩展为 7 项（新增独立第 7 项 KEY，存入 menu[6] = RAM 0x200001EE，支持 OFF / ON / AR(抗重放) 三态，随原版 16 字节参数区自动读写 Flash 并支持出厂重置，原 STBY/自动休眠 100% 恢复原版功能零劫持）；内置原生 2-bpp LVGL 字符 K 字体，轮播与子菜单完整显示 KEY 与 OFF/ON/AR 三胶囊，按 +/- 即时刷新 CC2500 同步字与射频物理层；AR(抗重放) 档开启 12B SPECK-64/128 滚动码 + 32-bit MAC + W=4096 滑动窗 + 4 机位独立计数 + KeeLoq 双帧重同步 + ATK 重放告警 + 硬件白化 + 8B 前导 + 密钥频偏并封堵 0x1A 盲闪绕过；版本号改为 V9.1.2；接收组别扩展至全 16 组（A..F=0x0A..0x0F、0..9=0x00..0x09、ALL=0x50）；Canon/Nikon/通用功率透传支持 1.1/1(0xFE) 与 1/512..1/1024(0x5A..0x64)。输出重算 MD5 保持等长 G3 V2.0 容器。',
    usage={'on': '进入菜单翻到新增的独立 KEY 项，按 SET 进入后设为 ON 开启私有密钥，或设为 AR 开启 12B SPECK 抗重放；设为 OFF 恢复原版公式', 'tip': '原 STBY 自动休眠、CH、ID(OFF/01..99) 100% 保留原版功能；KEY 项支持 OFF / ON / AR 三态且按 +/- 立即刷新同步字与射频参数并断电记忆；AR 档同时支持 4 机位 TX_ID 0..3 并发；GR 支持全 16 组（A..F, 0..9）。', 'toggle': '菜单独立 KEY 项切换 OFF / ON / AR(抗重放)（按 +/- 即时生效）', 'on_state': 'ON 档：CC2500 同步字切换为 KEY ^ (ID & 0x7F)；AR 档：同步字 + 12B SPECK-64/128 滚动码/MAC + 白化 + 8B 前导 + 密钥频偏 + 封堵 0x1A 旁路', 'off_state': '恢复原版公式 50024/(ID+1) 及原版 4B 帧/频点，正常兼容原版引闪器', 'indicator': '菜单新增独立 KEY 项（OFF / ON / AR 三胶囊高亮框），Info 界面显示版本 V9.1.2', 'side_effect': '无（不劫持任何原版菜单项，STBY/BEEP/语言/复位 100% 原版功能）', 'persistence': '是（存入原版 16 字节 menu[6] 参数区自动存 Flash，恢复出厂同步清零）'},
    container_builtin=True,
    payload_size=63088,
    payload_sha256='d62d346c20269fdb15a091618e11f4c29ee84a7a73b50ddc39b0311aae3de9a5',
    embedded_name='XR_V1.04.bin',
    sync_fn=0x0800A984,
    orig_sync_hex='10b54cf26831401cb1fbf0f4210a042003f094ffe1b2052003f090ff142003f07ffbbde81040332003f0fcbf',
    write_reg=0x0800E8C0,
    delay_us=0x0800E0A4,
    strobe=0x0800E9A8,
    flag_addr=0x200001EE,
    flag_on_val=1,
    id_addr=0x200000C3,
    reader_masks=(),
    dec_hook=0x08006130,
    dec_orig_hex='491e1154',
    inc_hook=0x08008282,
    inc_orig_hex='491c1154',
    cave_addr=0x08005064,
    cave_orig_hex='6f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f520008',
    xr_menu_cur_max=0x08008296,
    xr_max_hook=0x0800827A,
    xr_max_orig_hex='12331b5c',
    xr_set_hook=0x08008DBE,
    xr_set_orig_hex='0128cdd1',
    xr_set_is1=0x08008DC2,
    xr_set_wr_dirty=0x08008D94,
    xr_set_ret=0x08008D5E,
    xr_car_hook=0x080073A8,
    xr_car_orig_hex='052f42d1',
    xr_car_orig5=0x080073AC,
    xr_car_ret=0x08007432,
    xr_sub_hook=0x080058C0,
    xr_sub_orig_hex='052810d1',
    xr_sub_orig5=0x080058C4,
    xr_sub_ret=0x080058E6,
    xr_fill_rect=0x08008790,
    xr_draw_rrect=0x0800785E,
    xr_draw_str=0x0800ECE4,
    xr_font_ascii=0x080110E0,
    xr_font_group=0x0801158C,
    xr_get_gid=0x0800E3EC,
    xr_lcd_win=0x0800DB06,
    xr_lcd_wr16=0x0800D904,
    xr_fill_low=0x0800EB00,
    xr_fg_addr=0x2000005A,
    xr_bg_addr=0x20000058,
    xr_ui_dirty_addr=0x20000091,
    xr_is_xrs=False,
    xr_cave2_addr=0x080050A8,
    xr_cave2_orig_hex='6f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f5200086f520008',
    xr_cave3_addr=0x080050E8,
    xr_cave3_orig_hex='6f5200080000000000000000000000000000000000000000000000006f5200086f520008000000006f5200086f52000800000000000000006f5200086f5200086f5200086f520008000000000000000000000000000000000000000000000000000000006f52000800000000000000006f5200086f5200080000000000000000000000006f520008',
    xr_gr_addr=0x200000C5,
    xr_gr_inc_cmp=0x0800619E,
    xr_gr_dec_addr=0x080082EE,
    xr_gr_dec_orig_hex='10b1401e087000e00a70',
    xr_gr_str_addr=0x0800E388,
    xr_gr_str_orig_hex='4123002239b1012907d0022909d0032909d0042909d0037001e0422106e042707047432102e0442100e045210170f6e7',
    xr_rf_gr_hook=0x0800A212,
    xr_rf_gr_orig_hex='00780a30',
    xr_rf_gr_reg=0,
    xr_ver_fn=0x08006F4C,
    xr_ver_buf=0x20000221,
    xr_sprintf_fn=0x08005384,
    xr_pwr_canon_addr=0x0800A06C,
    xr_pwr_canon_orig_hex='ff2802d0502801d3402070474d2801d33d207047492801d33a207047462801d338207047432801d3352070473f2801d3322070473c2801d330207047392801d32d207047352801d32a207047322801d3282070472f2801d3252070472b2801d322207047282801d320207047252801d31d207047212801d31a2070471e2801d3182070471b2801d315207047172801d312207047142801d310207047112801d30d2070470d2801d30a2070470a2801d308207047072801d305207047032801d30220704700207047',
    xr_pwr_pass_addr=0x0800A134,
    xr_pwr_pass_orig_hex='ff2802d0502801d3502070474d2801d34d207047492801d349207047462801d346207047432801d3432070473f2801d33f2070473c2801d33c207047392801d339207047352801d335207047322801d3322070472f2801d32f2070472b2801d32b207047282801d328207047252801d325207047212801d3212070471e2801d31e2070471b2801d31b207047172801d317207047142801d314207047112801d3112070470d2801d30d2070470a2801d30a207047072801d307207047032801d30320704700207047',
    xr_pwr2_addr=0x08007EF2,
    xr_pwr2_orig_hex='ff2801d0502801d348245ce04d2801d34c2458e0492801d3502454e0462801d3542450e0432801d358244ce03f2801d35c2448e03c2801d3602444e0392801d3642440e0352801d368243ce0322801d36c2438e02f2801d3702434e02b2801d3742430e0282801d378242ce0252801d37c2428e0212801d3802424e01e2801d3842420e01b2801d388241ce0172801d38c2418e0142801d3902414e0112801d3942410e00d2801d398240ce00a2801d39c2408e0072801d3a02404e0032801d3a42400e0a824',
    xr_pwr2_mode='nikon_r4',
    ver_patches=(
        (0x08006F50, '0424', '0c24', '版本号次版本 04 -> 12（1.2）'),
        (0x08006F6A, '0122', '0922', '版本号主版本 1 -> 9'),
        (0x08006F94, '5625642e2564256400000000', '5625642e25642e2564000000', '版本号格式串 V%d.%d%d -> V%d.%d.%d（V9.1.2）'),
    ),
    rx_ar_cc_init_fn=0x0800E674,
    rx_ar_cc_init_orig_hex='38b56ea00125006800902921002000f01df92e21012000f019f90621022000f015f90121032000f011f9c321042000f00df96821052000f009f90421062000f005f90021072000f001f90021082000f0fdf80021092000f0f9f800210a2000f0f5f807210b2000f0f1f800210c2000f0edf8544c52482178415c0d2000f0e6f84f4821782030415c0e2000f0dff84c4821784030415c0f2000f0d8f81d21102000f0d4f83b21112000f0d0f87321122000f0ccf82221132000f0c8f8f821142000f0c4f80021152000f0c0f80721162000f0bcf83021172000f0b8f80821182000f0b4f81d21192000f0b0f81c211a2000f0acf8c7211b2000f0a8f800211c2000f0a4f8b2211d2000f0a0f878211f2000f09cf806211e2000f098f87121202000f094f8b621212000f090f81021222000f08cf8ea21232000f088f80a21242000f084f80021252000f080f81121262000f07cf84121272000f078f80021282000f074f85921292000f070f87f212a2000f06cf83f212b2000f068f888212c2000f064f831212d2000f060f80b212e2000f05cf82a4669467e2000f0d7f8332000f0c8f84ff47a742046fff741fc392000f0c0f82046fff73bfc38bdfe000000e2070108c2000020',
    rx_ar_rf_ch_fn=0x0800A904,
    rx_ar_rf_ch_orig_hex='10b50446202828d01f2c00d91f24362004f048f81948015d0d2003f0cfff17482030015d0e2003f0c9ff14484030015d0f2003f0c3ff142003f0b2fb332004f031f84ff47a7003f0abfb3a2004f02af8bde81040342004f025b8362004f022f85f210d2003f0aaff4e210e2003f0a6ffc4210f2003f0a2ffe0e70000e2070108',
    rx_ar_rxf_fn=0x0800E83C,
    rx_ar_rxf_orig_hex='0a460146ff2000f099b8',
    rx_ar_wr_orig_hex='012201a9',
    rx_ar_rb_fn=0x0800E978,
    rx_ar_wb_fn=0x0800E9C0,
    rx_ar_ch_addr=0x200000C2,
    rx_ar_freq_tbl=0x080107E2,
    rx_ar_state_addr=0x200004E0,
    rx_ar_k128_cave=0x0800501C,
    rx_ar_k128_orig_hex='00000000000000000000000000000000',
    rx_ar_1a_hook=0x08009242,
    rx_ar_1a_orig_hex='fe480078',
    rx_ar_1a_target=0x200000D2,
    rx_ar_1a_cave=0x08005040,
    rx_ar_1a_cave_orig_hex='6f5200086f5200086f5200086f5200086f5200086f5200086f5200086f520008',
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options=options)
