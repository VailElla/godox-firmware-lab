# -*- coding: utf-8 -*-
"""Godox XProII-L V1.51 —— 独立 C.Fn KEY（OFF/ON/AR 抗重放）+ V9.1.2 + 1/1024..1.1/1 补丁模块。

基于共用引擎 ``keypatch/families/trigger_cm0_m4.py``（profile='cm0_cfn'）：
* 原版文件：``devices/xpro2l/firmware/XProIIL_V1.51.bin``（79,200 B，sha256 ``58c3b4c43dc0070e…``，基址 ``0x08003000``）。
* 独立 KEY 开关：C.Fn 第 2 页末尾新增 KEY 项（OFF / ON / AR 抗重放），原版 LIGHT 100% 保留。
* 全功率解锁：1/1024(0x64) .. 1/512(0x5A) .. 1/1(0x00) .. 1.1/1(0xFE)（单组与 ALL 均绝不跳过 1/1）。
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
    device_id='xpro2l',
    name='Godox XProII-L',
    model='XProII-L',
    firmware_version='V9.1.2',
    image='devices/xpro2l/firmware/XProIIL_V1.51.bin',
    base=0x08003000,
    sha256='58c3b4c43dc0070e9406f05a8973302d57d3f828839a49537684dc6958f6aa85',
    image_size=79200,
    out_name='XProIIL_V1.51_key{key:04X}.bin',
    profile='cm0_cfn',
    notes='新增独立 C.Fn KEY 菜单项（settings[19]，原版 LIGHT 背光 100% 保留）：OFF(0)=原版 50024/(ID+1)；ON(1)=私有同步字 KEY^(ID&0x7F)；AR(2, 抗重放)=12B SPECK-64/128 滚动码+32 位 MAC+CC2500 硬件白化+8B 前导(768us)+密钥频偏+封堵 0x1A 旁路。固件版本显示 V9.1.2；保留 16 组（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）；全功率解锁 1/1024(0x64)..1/512(0x5A)..1/1(0x00)..1.1/1(0xFE)（单组与 ALL 群控均绝不跳过 1/1）。',
    usage={'on': 'C.Fn 菜单第 2 页末尾新增独立 KEY 项：OFF=原版模式，ON=私有密钥模式，AR=抗重放安全模式（拨盘调节即时生效）', 'tip': '原版 LIGHT 背光、CH、无线 ID(00..99) 100% 保持原版功能；恢复出厂自动将 KEY 复位为 OFF。', 'toggle': 'C.Fn 菜单 -> KEY：OFF / ON / AR 三态切换（掉电自动保存记忆）', 'on_state': 'ON 档：CC2500 SYNC=KEY^(ID&0x7F)；AR 抗重放档：同步开启 12B SPECK-64/128 滚动码 + 白化 + 8B 前导 + 密钥频偏', 'off_state': 'OFF 档：恢复原版 50024/(ID+1) 同步字与 4B 标准帧，100% 兼容原版未改灯具', 'indicator': 'C.Fn 菜单显示独立 KEY 项（OFF/ON/AR），右上角固件版本显示 V9.1.2', 'side_effect': '无（原版 LIGHT 背光、BEEP、STBY、CH、ID 与 16 组 100% 保留）', 'persistence': '是（随原版参数页自动 Flash 掉电保存）'},
    container_name='XProIIL_V1.51_key{key:04X}_container.bin',
    sync_fn=0x080113F4,
    orig_sync_hex='0c4a10b5411c1046f1f778fe0446010a042002f09afae1b2052002f096fa142002f038f9332002f0fffa7d20c00002f031f910bd68c30000',
    div_fn=0x080030F0,
    write_reg=0x0801393E,
    delay_us=0x08013688,
    strobe=0x08013A1C,
    tail_helper=0x080113D8,
    flag_addr=0x20001547,
    flag_on_val=1,
    id_addr=0x200001C4,
    reader_masks=(),
    pack_fn=0x08005948,
    pack_hook=0x0800594A,
    pack_orig_hex='e94b1970',
    pack_disp_rt=3,
    pack_disp_lit=0x20000144,
    pack_disp_ins2_hex='1970',
    hook_addr=0x08003010,
    hook_orig_hex='00000000000000000000000000000000000000000000000000000000',
    extra_patches=(
        (0x0800D82C, '0f28', '1028', 'C.Fn CW 光标上限扩展至 KEY(16)'),
        (0x08006120, '0f20', '1020', 'C.Fn CCW 光标回绕上限扩展至 KEY(16)'),
        (0x08005F8E, '02e0502700e05a27', '642700bf64276427', '最低功率步进限幅扩展至 1/1024(0x64)'),
        (0x0800DC1E, '002a', 'fe2a', 'ALL 群控递增上限由 1/1(0x00) 扩展至 1.1/1(0xFE)'),
        (0x08006508, '02e0502700e05a27', '642700bf64276427', 'ALL 群控递减下限扩展至 1/1024(0x64)'),
        (0x080147F4, '5a2b', '642b', '功率校验上限 1/512(0x5A) -> 1/1024(0x64)'),
        (0x08014846, '5a29', '6429', '功率校验上限 1/512(0x5A) -> 1/1024(0x64)'),
    ),
    xpro_kind='xpro2',
    xpro_settings_base=0x20001534,
    xpro_fb_addr=0x20000498,
    xpro_light_reader_addr=0x08003962,
    xpro_step_fn=0x08010EBC,
    xpro_step_orig_hex='70b50c46984906460a79032a75d2002a04d0012a04d0022a04d004e0462002e0502000e05a20002e0fd02f2c78d06adc172c76d057dc0a2c74d04ddc002c13d0032c70d0072c6fd18ce02f2c6dd022dc172c6bd010dc0a2c65d006dc002c75d0032c61d0072c5fd178e00d2c7ad0112c7ad0142c58d179e0252c69d006dc1b2c78d01e2c78d0212c4ed179e0282c7bd02b2c49d17ae0462c70d00edc3c2c6ed006dc322c76d0352c76d0392c3cd175e03f2c7ad0432c37d179e0532c70d006dc492c78d04d2c7fd0502c2dd182e0572c68d05a2c28d18be00d2c47d0112c47d0142c21d146e0252c50d007dc1b2c47d01e2c47d0212c17d146e07fe0282c47d02b2c11d146e0462c57d015dc3c2c4ed00ddc322c42d0352c45d0392c04d144e03ae029e020e01be075e031e020e03f2c3fd0432c6fd13ee0532c57d009dc492c44d04d2c48d0502c7dd14be043e009e018e0572c4ed05a2c75d183e0032481e007247fe00a247de00d247be0112479e0142477e0172475e01b2473e019e012e01e246fe021246de025246be0282469e02b2467e02f2465e0322463e0352461e01ee011e020e039245ce03c245ae03f2458e0432456e0462454e0502804d05a2802d04628f7d04de049244be0502801d05a2847d14d2445e0502801d05a2841d150243fe05a283dd153243be05a2839d1572437e05a2835d15a2433e003211046f2f718f8002904d0012905d0022905d005e0462503e016e0502500e05a251348002ec07e04d0082811d0022816d019e0002c17d0102802d0042806d012e00a2c01d30a3c06e000240ce0641e02e00a34ac4201d8e4b205e02c4603e0ac4201d2641cf7e7204670bd',
    xpro_dial_addr=0x20000164,
    xpro_draw_main_fn=0x080079A0,
    xpro_draw_main_hook_orig='0c4689b0',
    xpro_draw_zoom_fn=0x08009C14,
    xpro_draw_zoom_hook_off=2,
    xpro_draw_zoom_hook_orig='0c4684b0',
    xpro_draw_zoom_orig_hex='',
    xpro_small_norm_fn=0x080084B4,
    xpro_small_shift_fn=0x08008560,
    xpro_big_num_fn=0x08008260,
    xpro_med_num_fn=0x080081AC,
    xpro_cfn_chr_fn=0x08008504,
    xpro_ver_addr=0x08003E68,
    xpro_ver_orig_hex='6d2100231f22102004f0c8fa74210122102004f07ffa7b2100234622102004f0bdfa05227e21102004f074fa01228521102004f06ffa',
    xpro_ver_chr_fn=0x08008404,
    xpro_ver_dig_fn=0x0800837C,
    xpro_p2_bl_addr=0x080040DC,
    xpro_p2_bl_orig_hex='04f012fa',
    xpro_sub_b_addr=0x08004214,
    xpro_sub_b_orig_hex='27e6',
    xpro_sub_hi_fn=0x080057FC,
    xpro_key_cur=16,
    xpro_key_grid_x=0x3E,
    xpro_cfn_cur_addr=0x2000018E,
    xpro_cfn_cw_max_addr=0x0800D82C,
    xpro_cfn_ccw_max_addr=0x08006120,
    xpro_cfn_cw_hook_addr=0x0800D844,
    xpro_cfn_cw_hook_orig='855c6d1c',
    xpro_cfn_cw_cur_reg=2,
    xpro_cfn_cw_val_reg=5,
    xpro_cfn_ccw_hook_addr=0x08006132,
    xpro_cfn_ccw_hook_orig='835c002b',
    xpro_cfn_ccw_val_reg=3,
    xpro_rst_hook_addr=0x080058EA,
    xpro_rst_hook_orig='c8732c46',
    xpro_rst_clear_off=0x0F,
    xpro_clamp_lp_addr=0x08005FA6,
    xpro_clamp_lp_orig='ba4200d90f54',
    xpro_rf_a9_fn=0x0800F570,
    xpro_unpack_fn=0x08013B94,
    xpro_reset_fn=0x080058BC,
    xpro_unpack_cave_addr=0x08013BA6,
    xpro_unpack_cave_orig_hex='42680a60e34a0b7813704b7853708b789370cb78d37083680b600b7813714b7853718b789371cb78d371c3680b600b7813724b7853728b789372cb78d37203690b600b7813734b7853738b789373cb78d37342690a60cf4a0b7813704b7853708b789370cb78d37083690b600b7813714b7853718b789371cb78d371c3690b600b7813724b7853728b789372cb78d372036a0b600b7813734b7853738b789373cb78d373426a0a60bc4a0b7813704b7853708b789370cb78d370836a0b600b7813714b7853718b789371cb78d371c36a0b600b7813724b7853728b789372cb78d372036b0b600b7813734b7853738b789373cb78d373426b0a60a84a0b7813704b7853708b789370cb78d370836b0b600b7813714b7853718b789371cb78d371c36b0b600b7813724b7853728b789372cb78d372036c0b600b7813734b7853738b789373cb78d373426c0a60954a0b7813704b7853708b789370cb78d370836c0b600b7813714b7853718b789371cb78d371c36c0b600b7813724b7853728b789372cb78d372036d0b600b7813734b7853738b789373cb78d373426d0a60814a0b7813704b7853708b789370cb78d370836d0b600b7813714b7853718b789371cb78d371c36d0b600b7813724b7853728b789372cb78d372036e0b600b7813734b7853738b789373cb78d373426e0a606e4a0b7813704b7853708b789370cb78d370836e0b600b7813714b7853718b789371cb78d371c36e0b600b7813724b7853728b789372cb78d372036f0b600b7813734b7853738b789373cb78d373',
    xpro_unpack_dsts=(0x200014F4, 0x200001DC, 0x20001504, 0x20001514, 0x20001524, 0x200014C4, 0x200014D4),
    xpro_200j_addr=0x00000000,
    xpro_200j_orig_hex='',
    xpro_cc_init_fn=0x080136A8,
    xpro_cc_init_orig_hex='38b56ea00068009001252921002000f042f92e21012000f03ef90621022000f03af90121032000f036f9c321042000f032f96821052000f02ef90421062000f02af90021072000f026f90021082000f022f90021092000f01ef900210a2000f01af907210b2000f016f900210c2000f012f9534c53492078095c0d2000f00bf9504920782031095c0e2000f004f94d4920784031095c0f2000f0fdf81d21102000f0f9f83b21112000f0f5f87321122000f0f1f82221132000f0edf8f821142000f0e9f80021152000f0e5f80721162000f0e1f83021172000f0ddf80821182000f0d9f81d21192000f0d5f81c211a2000f0d1f8c7211b2000f0cdf800211c2000f0c9f8b2211d2000f0c5f887211f2000f0c1f86b211e2000f0bdf8f821202000f0b9f8b621212000f0b5f81021222000f0b1f8ea21232000f0adf80a21242000f0a9f80021252000f0a5f81121262000f0a1f84121272000f09df80021282000f099f85921292000f095f87f212a2000f091f83f212b2000f08df888212c2000f089f831212d2000f085f80b212e2000f081f82a4669467e2000f0f7f8332000f0e8f87d24e4002046fff719ff392000f0e0f82046fff713ff38bd',
    xpro_rf_ch_fn=0x080113AC,
    xpro_rf_ch_orig_hex='10b50446362002f033fb0e48015d0d2002f0bffa0b482030015d0e2002f0b9fa08484030015d0f2002f0b3fa',
    xpro_ch_addr=0x200001C3,
    xpro_freq_tbl=0x08016376,
    xpro_wt_fifo_fn=0x08013930,
    xpro_wt_fifo_orig_hex='0a4610b501467f2000f07cf810bd',
    xpro_wb_fn=0x08013A34,
    xpro_ar_ctr_addr=0x2000175C,
    xpro_stx_delays=(
        (0x08011DD4, '4b20', '7820', 'STX->SFTX 延时 600us->960us（保障 12B 抗重放帧完整发射）'),
        (0x08011F20, 'ff20f530', '7820c000', 'STX->SFTX 延时 500us->960us（保障 12B 抗重放帧完整发射）'),
)
)

DEVICE = _fam.make_device_dict(SPEC)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _fam.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _fam.verify(SPEC, patched, key, options=options)
