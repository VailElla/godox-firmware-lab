# -*- coding: utf-8 -*-
"""X3 五大卡口（Sony / Nikon / Fuji / OM / Leica 适配）双 MCU 精准线性 TTL 协议引擎。

架构与 `keypatch/x3c_canon_ttl.py`（Canon E-TTL II）完全同源并共用 2.4G RF Native TTL v1 (`0xE0..0xE5`) 线协议：
- `0xE0` 高 4 位携带品牌原版协议 ID：
  `0x20` = Sony ADI/P-TTL (`x3s`)，`0x30` = Nikon i-TTL (`x3n`)，
  `0x40` = Fujifilm TTL (`x3f`)，`0x50` = OM/Olympus 4/3 TTL (`x3o`)，`0x60` = Leica SF TTL (`x3l`)；
- `0xE5` 统一输出经过 32-bit 有符号饱和运算、彻底消除各品牌原版爆闪/回绕/阶跃/高感归零缺陷的
  8 units/EV 标定能量（`0xC0`=1/1, `0xA0`=1/16, `0x80`=1/256, `0x58`=1/8192），仅适用于支持分组 E5 的接收端。
- 热靴 STM32F0 子 MCU 采用经全镜像零外部引用审计与 Unicorn-M0 实证的「SPI/Delay 去重双洞」94 B 通用桩
  （`cave1 = spi0+2`, `cave2 = dly0+4`），零 `__scatterload` 风险、镜像总长严格不变、100% 字节级可逆还原；
- 主控 AT32F435 注入位于全系 100% 原生全 0xFF 代码洞 `0x080ED000..0x080EDFFF` (4 KiB) 与字库洞
  `0x080F0780..0x080F0FFF` (2,176 B)，易失 UI/遥测状态位于零冲突高区 SRAM `0x2005FC00..0x2005FC7F`，
  持久化开关位于 `save_shadow_ram + 0x6F`（原版 0 引用），机内 Page 17 AMOLED「TTL协议」实时切换并异步热推 `0xA0`。
"""
from __future__ import annotations

import base64
import struct
import zlib

from families import ttl_labels, x3_ttl_font

MAIN_BASE = 0x08004800
BTTL_INJ_BASE = 0x080ED000
BTTL_INJ_SIZE = 0x1000              # 4 KiB 原生全 0xFF 洞
BTTL_FONT_BASE = 0x080F0780
BTTL_FONT_SIZE = 0x0880             # 2,176 B 原生全 0xFF 字库洞
N_D0_CACHE = 0x2005FC40         # D and E: mode/FEC from the main to shoe configuration
BTTL_STATE_RAM = 0x2005FC00         # 128 B 零冲突高区 SRAM（与 Page 17 旋钮编码器共享）
HS_MAIN_VA_BASE = 0x080F8000
HS_MCU_BASE = 0x08002000

BTTL_HDR_MAGIC_PREFIX = b"BT\x01"   # 第 4 字节为 proto_nibble<<4 (0x20..0x60)

# 7 个 4bpp 抗锯齿中文点阵池（准/协/原/性/标/精/议，24px adv=26 oy=-2 1:1 对齐原版 font_cn）
_BTTL_GLYPH_POOL_ZLIB_B64 = (
    "eNqVld+LG1UUx89MJpPJr3YeqoZgmzwpVGrmD6hsQB9UCjPSBxEWzKMvkiCFPLQw86S1ggmCSrrK5KEi"
    "BGl2KxRlwRR1BbGQReyDWWJ2K4JtYTNNNrvJ5Mf13HtnkqW/wPsw82Hu95w55557z/3ljWTiKWE2ATbO"
    "a4kyvsIGPjrp4wN86bcBpBFIMxW/oyzaA/gcvwudAuiEjT3Q+9D8tbIyqVQ+gchYJjmQhtSfsHZizgCN"
    "zpxDY5Pb4u+Eaya3zYG4AaavUYYLjvcWrK+CZ1uFhgG+rTiDuSY8XHCqt+BEFXxb5sr8vkLHp/rZZOJp"
    "YaYIkFrFz7bGYnwi19OP4gZ1PeX8ZZu027hgdUIczF0F5PONe2jQBGHMNae1DvIKt03vgujaaWRxhGLR"
    "XSojR3uiC4FRfBtZLwcPsBjKAPmMGtnDrMRbLIaj24BTPB6zDPI+Z4Goc45iysqAs42yUz3G4akaJ+QG"
    "Y2kNlPafWGj7rL8rMsQfA8jcW19f727h41vI0MS7PHHKkgseR7n8gPGIru8K5/t0PnjwsOYijksPaJaq"
    "C9bLC/3bFvr8Ysx85gvRqYYpUY2dhUZZGQR+pDtXDU0x1RDJgjgFvUfTzu9D+CBADMpBUshsv4jLEttD"
    "h/v1QtgKEYK/k6tJNJfaW6zQz+eSiWeE2THB23gpukgP8ZncgkuGx5NV+ItrlI3ZvsSjd2J/jHaTbq1+"
    "t1YrH7kyLJVucM3SuWGybnA2XxkGpp7/d48N4f3H/DfFfVqUkzXm03hinP+PI17Rx8hyjY+v5weZHuB3"
    "/CMDLiyGCyI3NCgL3FA7rCnh5KbHb12eVix/Qj7kJ3KIT7jqkl/+/OTOyVrtqlurXYHf3PoaltChm2Tg"
    "KuXTBuP4NtrauZhzsgCmhTHsqjEnswMfqy6EhqjH5vAcxoMtJeaItKu5kK9SP7ZFuaNRRgNwaURxByKY"
    "tSv9hHXahMAGyyXFGhfLF6I3v0Mn8MMFf7dAi86E2fY9xC+lW8HrXsNMFVrR28XihWGx+F50s5WyPI3c"
    "b5XSdV5Z8efWJXiTabIP+vTKM6LN7KsiG+de/XBy0ZiXx1XBZhoN4tN/wKZnrKHB8lbTsGm4pgbXW88O"
    "PI10vyVcsz9ANw0tXsV/eRpTo8w1l2kMnuZlWGhgznWf5fVv6MIyDhJyC65+NF8cOpZV9sJr5CbkyyD+"
    "C2I3B12I9yE4wvM+gGY6OIYQnmuZpPFoN7ORPhp8hkceXlfjzrztQIZtWDhCP5kWNlus1x69azRstg5r"
    "SwLeDGyfdFV6qXAuWXC053FqB0qrHiuuSDSPobvM9iFjnexwVnBF8VKj3O8Y2PL/ZgEQVz01e41N6LOs"
    "TH4Hc4ztMVaVmpiS1B3RXmlPs7SMhEZ4nPmAF6z/AOsSlRo="
)

# 全 5 品牌 X3 主控 + 热靴实证参数表（100% 与 x3_5brands_hotshoe_specs.json 及实机磁盘字节一致）
_MAIN_X3SNF = {
    "proto_ram": 0x20000DEF,
    "delay_us_fn": 0x0801C000,
    "tcm_buf_ram": 0x200000BC,
    "glob_flags_ram": 0x20000034,
    "gr_pend_ram": 0x20000110,
    "spi_rx_buf_ram": 0x20000C72,
    "a0_async_flag_ram": 0x200000AA,
    "sl_b1": 0x07, "sl_b1g": 0x09, "sl_hss": 0x0E, "sl_b6": 0x0F, "sl_chk": 0x14,
    "d0_hook": 0x08012B06, "a0_hook1": 0x080143D8, "a0_hook2": 0x0801459C,
    "spi_hdr_hook": 0x08012DC0, "spi_hdr_c4": 0x08012EB2, "spi_hdr_unk": 0x08012E78,
    "spi_rx_ret": 0x08012DE0, "spi_rx_fn": 0x08012D28, "spi_send_byte": 0x080380B6,
    "spi_disp_hook": 0x08012F74, "spi_tbb_resume": 0x08012F78,
    "spi_oob_exit": 0x08012FCA, "spi_done_exit": 0x0801353E,
    "tcm_hook": 0x080165B4, "tcm_resume": 0x080165B8,
    "a0_tx_buf": 0x20000C8B, "spi_skip_stubs": (
        0x0801C000, 0x080382E0, 0x08038008, 0x080381A8, 0x08038104, 0x080380F6,
        0x08037FA4, 0x08035B60, 0x080137B8, 0x0801355C, 0x0800BD78, 0x0800C068,
    ),
}

_MAIN_X3O = {
    "proto_ram": 0x20000DEB,
    "delay_us_fn": 0x0801BFBC,
    "tcm_buf_ram": 0x200000BA,
    "glob_flags_ram": 0x20000034,
    "gr_pend_ram": 0x2000010C,
    "spi_rx_buf_ram": 0x20000C6E,
    "a0_async_flag_ram": 0x200000A9,
    "sl_b1": 0x06, "sl_b1g": 0x08, "sl_hss": 0x0D, "sl_b6": 0x0E, "sl_chk": 0x13,
    "d0_hook": 0x08012AC6, "a0_hook1": 0x080143A0, "a0_hook2": 0x08014564,
    "spi_hdr_hook": 0x08012D80, "spi_hdr_c4": 0x08012E72, "spi_hdr_unk": 0x08012E38,
    "spi_rx_ret": 0x08012DA0, "spi_rx_fn": 0x08012CE8, "spi_send_byte": 0x08038072,
    "spi_disp_hook": 0x08012F36, "spi_tbb_resume": 0x08012F3A,
    "spi_oob_exit": 0x08012F8C, "spi_done_exit": 0x08013504,
    "tcm_hook": 0x0801657C, "tcm_resume": 0x08016580,
    "a0_tx_buf": 0x20000C87, "spi_skip_stubs": (0x0801BFBC,),
}

_MAIN_X3L = {
    "proto_ram": 0x20000DEF,
    "delay_us_fn": 0x0801C054,
    "tcm_buf_ram": 0x200000BC,
    "glob_flags_ram": 0x20000034,
    "gr_pend_ram": 0x20000110,
    "spi_rx_buf_ram": 0x20000C72,
    "a0_async_flag_ram": 0x200000AA,
    "sl_b1": 0x07, "sl_b1g": 0x09, "sl_hss": 0x0E, "sl_b6": 0x0F, "sl_chk": 0x14,
    "d0_hook": 0x08012B5A, "a0_hook1": 0x0801442C, "a0_hook2": 0x080145F0,
    "spi_hdr_hook": 0x08012E14, "spi_hdr_c4": 0x08012F06, "spi_hdr_unk": 0x08012ECC,
    "spi_rx_ret": 0x08012E34, "spi_rx_fn": 0x08012D7C, "spi_send_byte": 0x08038116,
    "spi_disp_hook": 0x08012FC8, "spi_tbb_resume": 0x08012FCC,
    "spi_oob_exit": 0x0801301E, "spi_done_exit": 0x08013592,
    "tcm_hook": 0x08016608, "tcm_resume": 0x0801660C,
    "a0_tx_buf": 0x20000C8B, "spi_skip_stubs": (0x0801C054,),
}

X3_BRAND_SPECS: dict[str, dict] = {
    "x3s": {
        "brand": "sony", "proto_hi": 0x20, "brand_id_ram_val": 3,
        "ui_cn": ttl_labels.LINEAR_CN, "ui_en": ttl_labels.LINEAR_EN,
        "sub_en": "RF 0xE0-E5 Direct EV (S)",
        "cn_glyphs": "准协原性标精议",
        "main": _MAIN_X3SNF,
        "hs": {
            "mode_ram": 0x20000032, "raw_base": 0x20000032,
            "b6_fn": 0x0800467C, "hook_va": 0x080046C0, "hook_orig": bytes.fromhex("3e480121"),
            "epilog_va": 0x08004788, "retry_kind": "reg_r7",
            "mode0_restore": ("ptr_add_imm_and_r1", 34, 1),
            "spi0": 0x08004318, "spi0_orig": bytes.fromhex("f8b5"), "spi1": 0x0800438C,
            "dly0": 0x08004400, "dly0_orig": bytes.fromhex("0021"), "dly1": 0x08004422,
            "cave1": 0x0800431A, "cave1_cap": 114,
            "cave2": 0x08004404, "cave2_cap": 30,
            "offs": bytes([34, 16, 17, 18, 19, 20, 29, 30, 31, 32, 33, 35, 36, 37, 38, 39, 45, 58, 60, 101]),
            "cave1_orig": bytes.fromhex(
                "06460024012080f31088184f082508213846fef7acfc300604d520213846fef7"
                "00fd03e020213846fef7a1fc7006060e00bf00bf00bf00bf08213846fef7f1fc"
                "6006040e10213846fef7e6fc002801d00120044300bf00bf00bf00bf6d1e"
            ),
            "cave2_orig": b"\x00\xbf" * 10,
            "preflash_cmd": 0xB2,
        },
    },
    "x3n": {
        "brand": "nikon", "proto_hi": 0x30, "brand_id_ram_val": 2,
        "ui_cn": ttl_labels.LINEAR_CN, "ui_en": ttl_labels.LINEAR_EN,
        "sub_en": "RF 0xE0-E5 Direct EV (N)",
        "cn_glyphs": "准协原性标精议",
        "main": _MAIN_X3SNF,
        "hs": {
            "mode_ram": 0x2000005E, "raw_base": 0x2000005E,
            "b6_fn": 0x08004C14, "hook_va": 0x08004C5E, "hook_orig": bytes.fromhex("43480078"),
            "epilog_va": 0x08004D2A, "retry_kind": "sp_0x0c",
            "mode0_restore": ("ldrb_add_imm", 133, 0),
            "spi0": 0x080047A0, "spi0_orig": bytes.fromhex("70b5"), "spi1": 0x08004818,
            "dly0": 0x08004890, "dly0_orig": bytes.fromhex("0021"), "dly1": 0x080048B2,
            "cave1": 0x080047A2, "cave1_cap": 118,
            "cave2": 0x08004894, "cave2_cap": 30,
            "offs": bytes([65, 133, 79, 84, 30, 31, 32, 33, 34, 46, 47, 48, 49, 50, 66, 67, 68, 29]),
            "cave1_orig": bytes.fromhex(
                "04460025012001f074fa08262ae008211848fef7f2f980202040002804d02021"
                "1448fef769fa03e020211148fef7e5f96006040e00bf00bf00bf00bf08210c48"
                "fef75afa6806050e10210948fef74afa002801d00120054300bf00bf00bf"
            ),
            "cave2_orig": b"\x00\xbf" * 9,
            "preflash_cmd": 0xB1,
        },
    },
    "x3f": {
        "brand": "fuji", "proto_hi": 0x40, "brand_id_ram_val": 4,
        "ui_cn": ttl_labels.LINEAR_CN, "ui_en": ttl_labels.LINEAR_EN,
        "sub_en": "RF 0xE0-E5 Direct EV (F)",
        "cn_glyphs": "准协原性标精议",
        "main": _MAIN_X3SNF,
        "hs": {
            "mode_ram": 0x20000030, "raw_base": 0x20000030,
            "b6_fn": 0x08004A80, "hook_va": 0x08004AC4, "hook_orig": bytes.fromhex("3e480021"),
            "epilog_va": 0x08004B8E, "retry_kind": "reg_r7",
            "mode0_restore": ("ptr_add_imm_and_r1", 38, 0),
            "spi0": 0x08004724, "spi0_orig": bytes.fromhex("f8b5"), "spi1": 0x08004790,
            "dly0": 0x08004804, "dly0_orig": bytes.fromhex("0021"), "dly1": 0x08004826,
            "cave1": 0x08004726, "cave1_cap": 106,
            "cave2": 0x08004808, "cave2_cap": 30,
            "offs": bytes([38, 69, 62, 49, 64, 19, 20, 21, 22, 23, 32, 33, 34, 35, 36, 39, 40, 41, 42, 43]),
            "cave1_orig": bytes.fromhex(
                "06460024012080f31088164f082508213846fef760f9300604d520213846fef7"
                "bef903e020213846fef755f97006060e00bf00bf00bf00bf08213846fef7aff9"
                "6006040e10213846fef7a4f9002801d0012004436d1e2d062d0ed8d10020"
            ),
            "cave2_orig": b"\x00\xbf" * 10,
            "preflash_cmd": 0xB2,
        },
    },
    "x3o": {
        "brand": "om", "proto_hi": 0x50, "brand_id_ram_val": 5,
        "ui_cn": ttl_labels.LINEAR_CN, "ui_en": ttl_labels.LINEAR_EN,
        "sub_en": "RF 0xE0-E5 Direct EV (O)",
        "cn_glyphs": "准协原性标精议",
        "main": _MAIN_X3O,
        "hs": {
            "mode_ram": 0x20000024, "raw_base": 0x20000024,
            "b6_fn": 0x08003DFC, "hook_va": 0x08003E40, "hook_orig": bytes.fromhex("34486d46"),
            "epilog_va": 0x08003EE0, "retry_kind": "reg_r7",
            "mode0_restore": ("ptr_add_imm_and_r5_sp", 36, 0),
            "spi0": 0x08003A88, "spi0_orig": bytes.fromhex("f8b5"), "spi1": 0x08003AFC,
            "dly0": 0x08003B70, "dly0_orig": bytes.fromhex("0021"), "dly1": 0x08003B92,
            "cave1": 0x08003A8A, "cave1_cap": 114,
            "cave2": 0x08003B74, "cave2_cap": 30,
            "offs": bytes([36, 43, 81, 17, 18, 19, 20, 21, 30, 31, 32, 33, 34, 37, 38, 39, 40, 41]),
            "cave1_orig": bytes.fromhex(
                "06460024012080f31088184f082508213846fef7d0ff300604d520213846fff7"
                "24f803e020213846fef7c5ff7006060e00bf00bf00bf00bf08213846fff715f8"
                "6006040e10213846fff70af8002801d00120044300bf00bf00bf00bf6d1e"
            ),
            "cave2_orig": b"\x00\xbf" * 9,
            "preflash_cmd": 0xB2,
        },
    },
    "x3l": {
        "brand": "leica", "proto_hi": 0x60, "brand_id_ram_val": 7,
        "ui_cn": ttl_labels.LINEAR_CN, "ui_en": ttl_labels.LINEAR_EN,
        "sub_en": "RF 0xE0-E5 Direct EV (L)",
        "cn_glyphs": "准协原性标精议",
        "main": _MAIN_X3L,
        "hs": {
            "mode_ram": 0x20000049, "raw_base": 0x20000008,
            "b6_fn": 0x080045EC, "hook_va": 0x08004630, "hook_orig": bytes.fromhex("43486d46"),
            "epilog_va": 0x080046FA, "retry_kind": "reg_r7",
            "mode0_restore": ("ptr_add_imm_and_r5_sp", 39, 0),
            "spi0": 0x08004260, "spi0_orig": bytes.fromhex("f8b5"), "spi1": 0x080042CC,
            "dly0": 0x08004340, "dly0_orig": bytes.fromhex("0021"), "dly1": 0x08004362,
            "cave1": 0x08004262, "cave1_cap": 106,
            "cave2": 0x08004344, "cave2_cap": 30,
            "offs": bytes([104, 14, 3, 0, 85, 86, 87, 88, 89, 98, 99, 100, 101, 102, 105, 106, 107, 108, 109]),
            "cave1_orig": bytes.fromhex(
                "06460024012080f31088164f082508213846fef772fc300604d520213846fef7"
                "c6fc03e020213846fef767fc7006060e00bf00bf00bf00bf08213846fef7b7fc"
                "6006040e10213846fef7acfc002801d0012004436d1e2d062d0ed8d10020"
            ),
            "cave2_orig": b"\x00\xbf" * 9 + b"\x00",
            "preflash_cmd": 0xB2,
        },
    },
}


def has_brand_ttl(spec) -> bool:
    return getattr(spec, "device_id", "") in X3_BRAND_SPECS


def _hs_va_to_main_va(hs_va: int) -> int:
    return HS_MAIN_VA_BASE + (hs_va - HS_MCU_BASE)


def _enc_b16(pc: int, tgt: int) -> bytes:
    d = tgt - (pc + 4)
    if d % 2 != 0 or not (-2048 <= d <= 2046):
        raise ValueError("b16 越界: 0x%08X -> 0x%08X" % (pc, tgt))
    return struct.pack("<H", 0xE000 | ((d >> 1) & 0x7FF))


def _enc_bl(pc: int, tgt: int) -> bytes:
    d = tgt - (pc + 4)
    if d % 2 != 0 or not (-(1 << 24) <= d < (1 << 24)):
        raise ValueError("bl 越界: 0x%08X -> 0x%08X" % (pc, tgt))
    s = (d >> 24) & 1
    i1 = (d >> 23) & 1
    i2 = (d >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    return struct.pack("<HH",
                       0xF000 | (s << 10) | ((d >> 12) & 0x3FF),
                       0xD000 | (j1 << 13) | (j2 << 11) | ((d >> 1) & 0x7FF))


def _decode_glyph_pool() -> dict[int, tuple[int, int, int, int, int, int, bytes]]:
    blob = zlib.decompress(base64.b64decode(_BTTL_GLYPH_POOL_ZLIB_B64))
    out: dict[int, tuple[int, int, int, int, int, int, bytes]] = {}
    pos = 0
    while pos < len(blob):
        cp, adv, bw, bh, ox, oy, n = struct.unpack_from("<HBBBbbH", blob, pos)
        pos += 9
        out[cp] = (cp, adv, bw, bh, ox, oy, blob[pos:pos + n])
        pos += n
    return out


# Thumb-2 辅助指令（与 x3c_canon_ttl.py 保持一致）
def _strb_w_reg(a, rt: int, rn: int, imm12: int) -> None:
    a.emit(struct.pack("<HH", 0xF880 | (rn & 0xF), ((rt & 0xF) << 12) | (imm12 & 0xFFF)))


def _ldrb_w_hi(a, rt: int, rn: int, imm12: int) -> None:
    a.emit(struct.pack("<HH", 0xF890 | (rn & 0xF), ((rt & 0xF) << 12) | (imm12 & 0xFFF)))


def _ldrb_w_idx(a, rt: int, rn: int, rm: int) -> None:
    a.emit(struct.pack("<HH", 0xF810 | (rn & 0xF), ((rt & 0xF) << 12) | (rm & 0xF)))


def _lsls_reg(a, rdn: int, rm: int) -> None:
    a.emit(struct.pack("<H", 0x4080 | ((rm & 7) << 3) | (rdn & 7)))


def _asrs_imm(a, rd: int, rm: int, imm5: int) -> None:
    a.emit(struct.pack("<H", 0x1000 | ((imm5 & 0x1F) << 6) | ((rm & 7) << 3) | (rd & 7)))


def _cmp_neg_branch(a, rn: int, target: str) -> None:
    a.cmp_imm(rn, 0)
    a.blt(target)


# ===========================================================================
# 1) 热靴 STM32F0 (Cortex-M0) 94B SPI/Delay 去重双洞桩生成器
# ===========================================================================
def build_hs_brand_stub(device_id: str) -> tuple[bytes, bytes]:
    """生成指定品牌热靴 MCU 的 94 B Cortex-M0 桩 (`cave1`) 与偏移表 (`cave2`)。"""
    hs = X3_BRAND_SPECS[device_id]["hs"]
    cave1 = hs["cave1"]
    cave2 = hs["cave2"]
    spi1 = hs["spi1"]
    dly1 = hs["dly1"]
    epi = hs["epilog_va"]
    mode_ram = hs["mode_ram"]
    raw_base = hs["raw_base"]
    offs = hs["offs"]

    buf = bytearray()
    fix: list[tuple] = []
    labels: dict[str, int] = {}

    def emit(b: bytes) -> None:
        buf.extend(b)

    def here() -> int:
        return cave1 + len(buf)

    # ldr r1, lit_mode; ldrb r0, [r1]; cmp r0, #1; beq tx
    fix.append(("ldr", len(buf), 1, "lit_mode")); emit(b"\x00\x00")
    emit(struct.pack("<H", 0x7808))   # ldrb r0, [r1, #0]
    emit(struct.pack("<H", 0x2801))   # cmp r0, #1
    fix.append(("beq", len(buf), "tx")); emit(b"\x00\x00")

    # mode == 0：精确恢复 hook_va 原 4B 语义并返回原版 0xB6
    op, delta, extra = hs["mode0_restore"]
    emit(struct.pack("<H", 0x4608))   # mov r0, r1
    if op == "ptr_add_imm_and_r1":
        emit(struct.pack("<H", 0x3000 | delta))
        emit(struct.pack("<H", 0x2100 | extra))
    elif op == "ldrb_add_imm":
        emit(struct.pack("<H", 0x3000 | delta))
        emit(struct.pack("<H", 0x7800))
    elif op == "ldrb_sub_imm":
        emit(struct.pack("<H", 0x3800 | delta))
        emit(struct.pack("<H", 0x7800))
    elif op == "ptr_add_imm_and_r5_sp":
        emit(struct.pack("<H", 0x3000 | delta))
        emit(struct.pack("<H", 0x466D))  # mov r5, sp
    else:
        raise ValueError("未知 mode0_restore: %r" % (op,))
    emit(struct.pack("<H", 0x4770))   # bx lr

    # mode == 1：流式发送 [0xBA] + raw_fields[N] + [sum8(init=0xBB)]，校验 ACK=0xBA
    labels["tx"] = here()
    emit(struct.pack("<H", 0x460E))   # mov r6, r1
    if raw_base != mode_ram:
        emit(struct.pack("<H", 0x3E00 | (mode_ram - raw_base)))  # subs r6, #delta
    emit(struct.pack("<H", 0x25BB))   # movs r5, #0xBB
    emit(struct.pack("<H", 0x20BA))   # movs r0, #0xBA
    emit(_enc_bl(here(), spi1))
    emit(struct.pack("<H", 0x2014))
    emit(_enc_bl(here(), dly1))
    d_adr = cave2 - ((here() + 4) & ~3)
    assert 0 <= d_adr <= 1020 and d_adr % 4 == 0
    emit(struct.pack("<H", 0xA400 | (d_adr // 4)))  # adr r4, cave2
    emit(struct.pack("<H", 0x2700))   # movs r7, #0

    labels["loop"] = here()
    emit(struct.pack("<H", 0x5DE0))   # ldrb r0, [r4, r7]
    emit(struct.pack("<H", 0x5C30))   # ldrb r0, [r6, r0]
    emit(struct.pack("<H", 0x182D))   # adds r5, r5, r0
    emit(struct.pack("<H", 0xB2ED))   # uxtb r5, r5
    emit(_enc_bl(here(), spi1))
    emit(struct.pack("<H", 0x2014))
    emit(_enc_bl(here(), dly1))
    emit(struct.pack("<H", 0x1C7F))   # adds r7, r7, #1
    emit(struct.pack("<H", 0x2F00 | len(offs)))  # cmp r7, #N
    fix.append(("blo", len(buf), "loop")); emit(b"\x00\x00")

    emit(struct.pack("<H", 0x4628))   # mov r0, r5
    emit(_enc_bl(here(), spi1))
    emit(struct.pack("<H", 0x2014))
    emit(_enc_bl(here(), dly1))
    emit(struct.pack("<H", 0x20FF))
    emit(_enc_bl(here(), spi1))

    if hs["retry_kind"] == "reg_r7":
        emit(struct.pack("<H", 0x2700))   # movs r7, #0
        emit(struct.pack("<H", 0x28BA))   # cmp r0, #0xBA
        fix.append(("beq", len(buf), "ok")); emit(b"\x00\x00")
        emit(struct.pack("<H", 0x2701))   # movs r7, #1
    else:
        emit(struct.pack("<H", 0x28BA))   # cmp r0, #0xBA
        fix.append(("beq", len(buf), "ok")); emit(b"\x00\x00")
        emit(struct.pack("<H", 0x2001))   # movs r0, #1
        emit(struct.pack("<H", 0x9003))   # str r0, [sp, #0x0C]

    labels["ok"] = here()
    emit(_enc_b16(here(), epi))
    while here() % 4:
        emit(b"\x00")
    labels["lit_mode"] = here()
    emit(struct.pack("<I", mode_ram))

    for f in fix:
        if f[0] == "ldr":
            _, o, reg, lbl = f
            dl = labels[lbl] - (((cave1 + o) + 4) & ~3)
            struct.pack_into("<H", buf, o, 0x4800 | (reg << 8) | (dl // 4))
        else:
            cond, o, lbl = f
            dl = (labels[lbl] - (cave1 + o + 4)) >> 1
            op_c = {"beq": 0xD000, "blo": 0xD300}[cond]
            struct.pack_into("<H", buf, o, op_c | (dl & 0xFF))

    if len(buf) > hs["cave1_cap"] or len(offs) > hs["cave2_cap"]:
        raise ValueError("%s 热靴桩超限: %d/%d, %d/%d"
                         % (device_id, len(buf), hs["cave1_cap"], len(offs), hs["cave2_cap"]))
    return bytes(buf), bytes(offs)


# ===========================================================================
# 2) 主控 7 字 4bpp 中文字库（放置于 0x080F0780..0x080F0FFF，<= 2,176 B）
# ===========================================================================
def build_brand_font_blob(spec, title_font: int) -> bytes:
    bcfg = X3_BRAND_SPECS[spec.device_id]
    pool = _decode_glyph_pool()
    glyphs = [pool[ord(ch)] for ch in sorted(set(bcfg["cn_glyphs"]))]
    blob = x3_ttl_font.build(spec, BTTL_FONT_BASE, glyphs, title_font)
    if len(blob) > BTTL_FONT_SIZE:
        raise ValueError("%s 品牌 TTL 字库 %d B 超出 %d B" % (spec.device_id, len(blob), BTTL_FONT_SIZE))
    return blob


# ===========================================================================
# 3) 主控 AT32F435 (Cortex-M4F) 多品牌原版 TTL 引擎 + TCM + Page 17 AMOLED UI
# ===========================================================================
def _emit_brand_eff_calc(a, brand: str) -> None:
    """在 `brand_rx_ba` 组循环内部，基于当前品牌精确公式计算 32-bit 有符号 `r0 = eff_b0`（未钳位）。

    入口寄存器约定：
      r1 = raw (u8), r2 = fec_s8 (u8), r4 = g (0..4), r6 = is_hss (0/1), r7 = brand_aux, fp = spi_rx_buf
    可用临时寄存器：r0, r1, r2, r3（保护 r4..r7, sl, fp）
    """
    if brand == "sony":
        # Sony: fp[18]=cam_fec_flag (in r7); 实证仅 ==2 表示机身已代算 FEC (1=未代算); Normal 4 u/EV, HSS 3 u/EV
        a.mov(0, 2); a.bl("hlp_fec_e5")   # r0 = delta_fec (signed)
        a.cmp_imm(7, 2); a.bne("se_fok")
        a.movs(0, 0)                      # cam_fec_flag == 2 -> 相机已代算 FEC，防双重补偿
        a.label("se_fok")
        a.mov(3, 0)                       # r3 = delta_fec
        a.cmp_imm(6, 0); a.bne("se_hss")
        a.lsls_imm(0, 1, 1); a.adds_imm(0, 0, 0x5A); a.adds_reg(0, 0, 3); a.b_w("se_done")
        a.label("se_hss")
        a.lsls_imm(0, 1, 3); a.bl("hlp_div3_round")
        a.adds_imm(0, 0, 0x6C); a.adds_reg(0, 0, 3)
        a.label("se_done")
    elif brand == "nikon":
        # Nikon i-TTL (12 u/EV): fp[3]=iso, fp[4]=cam_fec
        # e12_base = raw + 2*(0x90 - iso - sx8(cam_fec) - sx8(fec))
        # Normal: 0x80 + round(2*(e12_base - 0x11A)/3); HSS: 0x80 + round(2*(e12_base - 0x138)/3)
        a.movs(0, 0x90)
        _ldrb_w_hi(a, 3, 11, 3)           # iso
        a.subs_reg(0, 0, 3)
        _ldrb_w_hi(a, 3, 11, 4); a.sxtb(3, 3)  # sx8(cam_fec)
        a.subs_reg(0, 0, 3)
        a.sxtb(3, 2)                      # sx8(fec)
        a.subs_reg(0, 0, 3)
        a.lsls_imm(0, 0, 1)               # * 2
        a.adds_reg(0, 0, 1)               # + raw = e12_base
        a.cmp_imm(6, 0); a.bne("nk_hss")
        a.movw(3, 0x11A); a.b_w("nk_sub")
        a.label("nk_hss")
        a.movw(3, 0x138)
        a.label("nk_sub")
        a.subs_reg(0, 0, 3)
        a.lsls_imm(0, 0, 1)               # * 2
        a.bl("hlp_div3_round")            # round(/3)
        a.adds_imm(0, 0, 0x80)
    elif brand == "fuji":
        # Fuji (X / GFX / EF-X500): fp[1]=sync, fp[2]=proto_gen (in r7), fp[3]=cam_mode
        # 机身代算 FEC 防重补条件：cam_mode == 2 或 (sync & 0x0F) != 0x0A（如 sync=0x08/0x18）；gen0: 8 u/EV; gen1: 6 u/EV
        a.mov(0, 2); a.bl("hlp_fec_e5")
        _ldrb_w_hi(a, 3, 11, 3); a.cmp_imm(3, 2); a.beq("fj_fzero")
        _ldrb_w_hi(a, 3, 11, 1); a.movs(2, 0x0F); a.ands(3, 2)
        a.cmp_imm(3, 0x0A); a.beq("fj_fok")
        a.label("fj_fzero")
        a.movs(0, 0)                      # cam_mode == 2 或非 0x*A 分组帧 -> 防双重补偿
        a.label("fj_fok")
        a.mov(3, 0)                       # r3 = delta_fec
        a.cmp_imm(7, 0); a.bne("fj_g1")
        a.mov(0, 1)
        a.cmp_imm(6, 0); a.bne("fj_g0h")
        a.subs_imm(0, 0, 2); a.b_w("fj_add")
        a.label("fj_g0h")
        a.subs_imm(0, 0, 10); a.b_w("fj_add")
        a.label("fj_g1")
        a.mov(0, 1)
        a.cmp_imm(6, 0); a.bne("fj_g1h")
        a.subs_imm(0, 0, 0x19); a.b_w("fj_g1d")
        a.label("fj_g1h")
        a.subs_imm(0, 0, 0x1F)
        a.label("fj_g1d")
        a.lsls_imm(0, 0, 2); a.bl("hlp_div3_round")
        a.label("fj_add")
        a.adds_imm(0, 0, 0x6C); a.adds_reg(0, 0, 3)
    elif brand == "om":
        # Panasonic Lumix (M4/3 + L-Mount S) & OM/Olympus (native 8 u/EV): fp[1]=sync, fp[2]=hss_param (in r7)
        # (sync & 0x0F) != 0x0A (0x08/0x18 机身代算 FEC/ALL-TTL 模式) -> 强制 delta_fec = 0 防双重补偿
        # Normal: 0x76 + raw + dfec; HSS: 0x67 + raw + max(0, (hss_param-0x15)>>1) + dfec (32-bit signed!)
        a.mov(0, 2); a.bl("hlp_fec_e5")
        _ldrb_w_hi(a, 3, 11, 1); a.movs(2, 0x0F); a.ands(3, 2)
        a.cmp_imm(3, 0x0A); a.beq("om_fok")
        a.movs(0, 0)
        a.label("om_fok")
        a.mov(3, 0)
        a.cmp_imm(6, 0); a.bne("om_hss")
        a.mov(0, 1); a.adds_imm(0, 0, 0x76); a.adds_reg(0, 0, 3); a.b_w("om_done")
        a.label("om_hss")
        a.mov(0, 7); a.subs_imm(0, 0, 0x15)
        _cmp_neg_branch(a, 0, "om_hp0")
        _asrs_imm(a, 0, 0, 1); a.b_w("om_hadd")
        a.label("om_hp0")
        a.movs(0, 0)
        a.label("om_hadd")
        a.adds_reg(0, 0, 1); a.adds_imm(0, 0, 0x67); a.adds_reg(0, 0, 3)
        a.label("om_done")
    elif brand == "leica":
        # Leica SF (INVERTED polarity: higher raw = dimmer): fp[2]=cam_id (in r7), fp[3]=base_off, fp[4]=zoom_idx
        a.mov(0, 2); a.bl("hlp_fec_e5"); a.str_sp(0, 20)  # save delta_fec in [sp+20]
        a.cmp_imm(7, 0); a.bne("lc_chk5")
        # cam_id == 0: base(0x80/0x82) + round((0x6E - (raw&0x7F))*4/3) + dfec
        a.movs(0, 0x7F); a.ands(1, 0)
        a.movs(0, 0x6E); a.subs_reg(0, 0, 1); a.lsls_imm(0, 0, 2); a.bl("hlp_div3_round")
        a.cmp_imm(6, 0); a.bne("lc_0h")
        a.adds_imm(0, 0, 0x80); a.b_w("lc_addf")
        a.label("lc_0h")
        a.adds_imm(0, 0, 0x82); a.b_w("lc_addf")

        a.label("lc_chk5")
        a.cmp_imm(7, 5); a.bne("lc_other")
        a.cmp_imm(6, 0); a.bne("lc_5h")
        # cam_id == 5 Normal: 0xC0 - round(((raw&0x7F)+base_off - 0xA1)*8/3) + dfec
        a.movs(0, 0x7F); a.ands(1, 0)
        _ldrb_w_hi(a, 3, 11, 3); a.adds_reg(0, 1, 3)
        a.subs_imm(0, 0, 0xA1); a.lsls_imm(0, 0, 3); a.bl("hlp_div3_round")
        a.movs(3, 0xC0); a.subs_reg(0, 3, 0); a.b_w("lc_addf")
        a.label("lc_5h")
        # cam_id == 5 HSS: 0xB0 - round((raw - 0xC0)*4/3) + dfec
        a.mov(0, 1); a.subs_imm(0, 0, 0xC0); a.lsls_imm(0, 0, 2); a.bl("hlp_div3_round")
        a.movs(3, 0xB0); a.subs_reg(0, 3, 0); a.b_w("lc_addf")

        a.label("lc_other")
        a.cmp_imm(6, 0); a.bne("lc_oh")
        # cam_id 1/6/7 Normal: 0xC0 - round(((raw&0x7F)+base_off - 0xA1)*8/3) + zoom_e5[min(zoom,8)] + dfec
        a.movs(0, 0x7F); a.ands(1, 0)
        _ldrb_w_hi(a, 3, 11, 3); a.adds_reg(0, 1, 3)
        a.subs_imm(0, 0, 0xA1); a.lsls_imm(0, 0, 3); a.bl("hlp_div3_round")
        a.movs(3, 0xC0); a.subs_reg(0, 3, 0)
        _ldrb_w_hi(a, 1, 11, 4)
        a.cmp_imm(1, 8); a.bls("lc_zok"); a.movs(1, 8)
        a.label("lc_zok")
        a.addr_label(3, "lc_zoom_e5_tbl"); a.ldrb_reg(1, 3, 1)
        a.adds_reg(0, 0, 1); a.b_w("lc_addf")
        a.label("lc_oh")
        # cam_id 1/6/7 HSS: 0x6D + round((0x39 - (raw + base_off))*8/3) + dfec
        _ldrb_w_hi(a, 3, 11, 3); a.adds_reg(1, 1, 3)
        a.movs(0, 0x39); a.subs_reg(0, 0, 1); a.lsls_imm(0, 0, 3); a.bl("hlp_div3_round")
        a.adds_imm(0, 0, 0x6D)

        a.label("lc_addf")
        a.ldr_sp(3, 20); a.adds_reg(0, 0, 3)
    else:
        raise ValueError("不支持品牌: %r" % (brand,))


def build_main_brand_ttl_injection(spec) -> tuple[bytes, dict]:
    """构建主控 MCU 多品牌原版 TTL 引擎 + 线性 TCM + Page 17 AMOLED UI（0x080ED000 起 <= 4 KiB）。"""
    from families import x3_family
    _Asm = x3_family._Asm
    _emit_addr = x3_family._emit_addr

    bcfg = X3_BRAND_SPECS[spec.device_id]
    brand = bcfg["brand"]
    proto_hi = bcfg["proto_hi"]
    mc = bcfg["main"]
    hs = bcfg["hs"]
    ba_total_len = len(hs["offs"]) + 2
    proto_ram = mc["proto_ram"]

    a = _Asm(BTTL_INJ_BASE)

    # 0) 4B 识别头: "BT\x01" + proto_hi (0x20/0x30/0x40/0x50/0x60)
    a.label("bttl_hdr")
    a.emit(BTTL_HDR_MAGIC_PREFIX + bytes([proto_hi]))

    # -------------------------------------------------------------------------
    # 1) 0xD0 / 0xA0 协议模式同步钩子
    # -------------------------------------------------------------------------
    a.label("hook_sync_d0_mode")
    _emit_addr(a, 0, proto_ram)
    a.ldrb(0, 0, 0)
    a.cmp_imm(0, 1); a.beq("sd0_st")
    a.movs(0, 0)
    a.label("sd0_st")
    _strb_w_reg(a, 0, 13, 0x13)           # [sp, #0x13] = D0 byte 8 -> HS mode_ram
    a.bx_lr()

    if brand == "nikon":
        # The N shoe maps D/E to M before it builds BA. Save the two
        # outgoing mode/FEC pairs before that loss, with the same D0
        # snapshot as the radio settings. Never apply FEC twice.
        a.label("cache_d0_fec")
        a.movs(0, 0xd1)
        _strb_w_reg(a, 0, 13, 0x23)
        a.push(6, lr=True)
        _emit_addr(a, 1, N_D0_CACHE)
        a.movs(2, 0)
        a.strb_imm(2, 1, 4)
        for j in range(4):
            a.ldrb(2, 6, 19 + j)
            a.strb_imm(2, 1, j)
        a.ldrb(2, 6, 7)
        a.strb_imm(2, 1, 4)
        a.pop(6, pc=True)

    a.label("hook_sync_a0_mode")
    a.strb_imm(0, 3, 7)
    _emit_addr(a, 0, proto_ram)
    a.ldrb(0, 0, 0)
    a.cmp_imm(0, 1); a.beq("sa0_st")
    a.movs(0, 0)
    a.label("sa0_st")
    a.strb_imm(0, 3, 8)                   # [r3, #8] = A0 byte 8 -> HS mode_ram
    a.bx_lr()

    # -------------------------------------------------------------------------
    # 2) SPI1 RX 帧头识别钩子（扩展 0xBA，长度 ba_total_len<=25，校验初值 0xBB）
    # -------------------------------------------------------------------------
    a.label("hook_spi_rx_hdr")
    a.cmp_imm(0, 0xC4); a.beq("hdr_c4")
    a.cmp_imm(0, 0xBA); a.bne("hdr_unk")
    a.movs(0, ba_total_len)
    _strb_w_reg(a, 0, 10, 3)              # [sl, #3] = ba_total_len
    a.movs(0, 0xBB)
    _strb_w_reg(a, 0, 10, mc["sl_chk"])   # [sl, #sl_chk] = 0xBB
    a.str(1, 4, 0)
    a.ldr(0, 2, 0)
    a.str(0, 3, 0)
    a.b_w(mc["spi_rx_ret"])
    a.label("hdr_c4")
    a.b_w(mc["spi_hdr_c4"])
    a.label("hdr_unk")
    a.b_w(mc["spi_hdr_unk"])

    # -------------------------------------------------------------------------
    # 3) SPI1 RX 分发钩子：拦截 0xBA 与 Native 模式下的 0xB1/0xB2 预闪，Stock 回原版 TBB
    # -------------------------------------------------------------------------
    a.label("hook_spi_rx_dispatch")
    a.cmp_imm(2, 0x0A); a.beq_far("brand_rx_ba")     # 0xBA
    a.cmp_imm(2, 0x01); a.beq("disp_pre_chk")        # 0xB1
    a.cmp_imm(2, 0x02); a.bne("disp_stock")          # 0xB2
    a.label("disp_pre_chk")
    _emit_addr(a, 4, proto_ram)
    a.ldrb(4, 4, 0)
    a.cmp_imm(4, 1); a.beq("brand_rx_pre")
    a.movs(4, 0)                                     # 严格还原 r4 = 0 再回原版 TBB
    a.label("disp_stock")
    a.cmp_imm(2, 0x1A); a.bhs("disp_oob")
    a.b_w(mc["spi_tbb_resume"])
    a.label("disp_oob")
    a.b_w(mc["spi_oob_exit"])

    # -------------------------------------------------------------------------
    # 4) brand_rx_pre：多品牌 Native 预闪分发（0xB1 / 0xB2，剥离 HSS bit7 零越界）
    # -------------------------------------------------------------------------
    a.label("brand_rx_pre")
    a.mov(3, 2)                           # r3 = 1 (0xB1) or 2 (0xB2)
    a.movs(0, 1)
    _strb_w_reg(a, 0, 10, mc["sl_b1"])    # [sl, #sl_b1] = 1
    _ldrb_w_hi(a, 4, 11, 1)               # r4 = raw fp[1]
    a.lsrs_imm(5, 4, 7)                   # r5 = is_hss_pre (0/1)
    a.movs(0, 0x7F); a.ands(4, 0)         # r4 = grp (0x50 或 0x0A..0x0E)
    # 若 0xB2 预闪（Sony/Fuji/OM/Leica 非 HSS 预闪），按原版先置 0xB3=0
    a.cmp_imm(3, 2); a.bne("pre_scan_init")
    a.movs(0, 0x50); a.movs(1, 0xB3); a.movs(2, 0); a.bl("hlp_tx_delay")

    a.label("pre_scan_init")
    _emit_addr(a, 1, spec.grp_ram)
    a.movs(6, 0)                          # r6 = active_ttl_mask
    a.movs(2, 0)
    a.label("pre_scan")
    a.movs(3, 6); a.muls(3, 2); a.adds_reg(3, 1, 3)
    a.ldrb(0, 3, 0); a.cmp_imm(0, 1); a.bne("pre_scan_nx")
    a.ldrb(0, 3, 3); a.lsrs_imm(0, 0, 6); a.cmp_imm(0, 3); a.bne("pre_scan_nx")
    a.movs(0, 1); _lsls_reg(a, 0, 2); a.orrs(6, 0)
    a.label("pre_scan_nx")
    a.adds_imm(2, 2, 1); a.cmp_imm(2, 5); a.blo("pre_scan")

    a.cmp_imm(4, 0x50); a.beq("pre_is_all")
    a.cmp_imm(4, 0x0A); a.blo_far("pre_done")
    a.cmp_imm(4, 0x0E); a.bhi_far("pre_done")
    a.subs_imm(2, 4, 7); a.subs_imm(2, 2, 3)         # r2 = g (0..4)
    a.movs(0, 1); _lsls_reg(a, 0, 2); a.ands(0, 6)
    a.cmp_imm(0, 0); a.beq_far("pre_done")
    a.movs(6, 0x20); a.orrs(6, 0)                    # pre_mask = 0x20 | (1<<g)
    a.cmp_imm(5, 0); a.bne("pre_code_hss")
    a.addr_label(0, "pre_code_tbl"); a.ldrb_reg(7, 0, 2); a.b_w("pre_emit")
    a.label("pre_is_all")
    a.cmp_imm(6, 0); a.beq_far("pre_done")
    a.cmp_imm(5, 0); a.bne("pre_code_hss")
    a.movs(7, 0x23); a.b_w("pre_emit")
    a.label("pre_code_hss")
    a.movs(7, 0x05)

    a.label("pre_emit")
    _emit_addr(a, 0, mc["glob_flags_ram"])
    a.ldrb(0, 0, 0); a.lsrs_imm(0, 0, 7); a.lsls_imm(0, 0, 1)
    a.movs(2, proto_hi); a.orrs(2, 0); a.orrs(2, 5)
    a.movs(0, 0x50); a.movs(1, 0xE0); a.bl("hlp_tx_delay")
    a.movs(0, 0x50); a.movs(1, 0xE1); a.mov(2, 7); a.bl("hlp_tx_delay")
    a.movs(0, 0x50); a.movs(1, 0xE5); a.mov(2, 6); a.bl("hlp_tx_delay")
    a.mov(0, 4); a.movs(1, 0xB4); a.movs(2, 3); a.bl(spec.send_prop)
    _strb_w_reg(a, 4, 10, mc["sl_b1g"])
    a.label("pre_done")
    a.movs(7, 0)
    a.b_w(mc["spi_done_exit"])

    # 共用小助手：hlp_tx_delay / hlp_div3_round / hlp_fec_e5
    a.label("hlp_tx_delay")
    a.push(0x08, lr=True)
    a.bl(spec.send_prop)
    a.movs(0, 0xC8); a.bl(mc["delay_us_fn"])
    a.pop(0x08, pc=True)

    # hlp_div3_round(r0 = signed i32) -> r0 = round(r0 / 3) (保护 r1..r7)
    a.label("hlp_div3_round")
    a.push(0x02, lr=False)                # push {r1}
    a.cmp_imm(0, 0); a.bge("d3_pos")
    a.subs_imm(0, 0, 1); a.b_w("d3_div")
    a.label("d3_pos")
    a.adds_imm(0, 0, 1)
    a.label("d3_div")
    a.movs(1, 3); a.sdiv(0, 0, 1)
    a.pop(0x02, pc=False)
    a.bx_lr()

    # hlp_fec_e5(r0 = fec_u8 at -6 u/EV) -> r0 = round(-4 * sx8(fec) / 3) (保护 r1..r7)
    a.label("hlp_fec_e5")
    a.push(0x02, lr=True)                 # push {r1, lr} (8B对齐)
    a.sxtb(0, 0)
    a.movs(1, 0); a.subs_reg(0, 1, 0)     # -sx8(fec)
    a.lsls_imm(0, 0, 2)                   # * 4
    a.bl("hlp_div3_round")
    a.pop(0x02, pc=True)

    # -------------------------------------------------------------------------
    # 5) brand_rx_ba：各品牌 0xBA 原生遥测帧解码 -> 32-bit 饱和 0xE5 + 0xE0..0xE5 发射 + TCM 更新
    # -------------------------------------------------------------------------
    a.label("brand_rx_ba")
    a.movs(0, 1); _strb_w_reg(a, 0, 10, mc["sl_b6"])
    a.movs(0, 0); _strb_w_reg(a, 0, 10, mc["sl_b1"])
    _emit_addr(a, 0, mc["glob_flags_ram"])
    a.ldrb(0, 0, 0); a.lsrs_imm(0, 0, 7)
    a.cmp_imm(0, 0); a.beq("ba_nogr")
    _emit_addr(a, 1, mc["gr_pend_ram"]); a.movs(0, 1); a.strb_imm(0, 1, 0)
    a.label("ba_nogr")

    # 判定 is_hss (r6), b4_wire (r5), hdr (r4), brand_aux (r7)
    _ldrb_w_hi(a, 2, 11, 1)               # r2 = sync (fp[1] 全 5 品牌统一为 sync!)
    a.movs(6, 0)
    a.movs(4, proto_hi)
    a.movs(5, 0x3D)                       # Normal 1st-curtain wire code
    if brand == "nikon":
        _ldrb_w_hi(a, 3, 11, 2)           # fp[2] = is_hss
        a.cmp_imm(3, 0); a.bne("ba_is_hss")
    elif brand == "fuji":
        # Fujifilm X/GFX 卡口 FP-HSS 兼容：除 sync==0x1A 外，sync==0x08 且 fp[4](fp_flag)==1 且 fp[5](fp_sub)==1 也激活 HSS
        a.cmp_imm(2, 0x08); a.bne("fj_no_fp08")
        _ldrb_w_hi(a, 3, 11, 4); a.cmp_imm(3, 1); a.bne("fj_no_fp08")
        _ldrb_w_hi(a, 3, 11, 5); a.cmp_imm(3, 1); a.beq("ba_is_hss")
        a.label("fj_no_fp08")
    elif brand == "om":
        _ldrb_w_hi(a, 3, 11, 3)           # fp[3] = pkt2_raw (bit7 = is_hss)
        a.lsrs_imm(3, 3, 7); a.cmp_imm(3, 0); a.bne("ba_is_hss")
    elif brand == "sony":
        # Sony MI 热靴与 X3 Pro-S 同源：sync==0x08 的 HSS 回退分支
        #   hss_aux(fp[17])==1 且 (aux_70(fp[19])==1 || (aux_70==0 && mi_rx9(fp[20])!=0x3C))
        # 原版 F0 0x080046C8..0x080046EA 实证；缺此分支时 M 档 + HSS 会被当普通同步，
        # 不置 HSS 标志也不发预装帧（issue #32）。
        a.cmp_imm(2, 0x08); a.bne("sony_chk_1a")
        _ldrb_w_hi(a, 3, 11, 17); a.cmp_imm(3, 1); a.bne("sony_chk_1a")
        _ldrb_w_hi(a, 3, 11, 19); a.cmp_imm(3, 1); a.beq("ba_is_hss")
        a.cmp_imm(3, 0); a.bne("sony_chk_1a")
        _ldrb_w_hi(a, 3, 11, 20); a.cmp_imm(3, 0x3C); a.beq("sony_chk_1a")
        a.b_w("ba_is_hss")
        a.label("sony_chk_1a")
    a.cmp_imm(2, 0x1A); a.bne("ba_chk_2nd")
    a.label("ba_is_hss")
    a.movs(6, 1)
    a.movs(5, 0x25)                       # HSS main wire code
    a.movs(0, 0x01); a.orrs(4, 0)
    a.b_w("ba_chk_gr")
    a.label("ba_chk_2nd")
    a.cmp_imm(2, 0x2A); a.bne("ba_chk_gr")
    a.movs(0, 0x04); a.orrs(4, 0)         # bit2 = 2nd_curtain
    a.movs(5, 0x2D)
    a.label("ba_chk_gr")
    _emit_addr(a, 0, mc["glob_flags_ram"]); a.ldrb(0, 0, 0); a.lsrs_imm(0, 0, 7)
    a.cmp_imm(0, 0); a.beq("ba_aux_load")
    a.movs(0, 0x02); a.orrs(4, 0)         # bit1 = Gr mode
    a.label("ba_aux_load")
    if brand == "sony":
        _ldrb_w_hi(a, 7, 11, 18)          # fp[18] = cam_fec_flag (仅 ==2 表示机身已代算 FEC)
        a.cmp_imm(7, 2); a.bne("ba_hdr_ok")
        a.movs(0, 0x08); a.orrs(4, 0)     # bit3 = cam_fec_applied
    elif brand == "fuji":
        _ldrb_w_hi(a, 7, 11, 2)           # fp[2] = proto_gen
        _ldrb_w_hi(a, 3, 11, 3)           # fp[3] = cam_mode (==2 表示机身已代算 FEC)
        a.cmp_imm(3, 2); a.beq("fj_hdr_cf")
        _ldrb_w_hi(a, 3, 11, 1)           # fp[1] = sync ((sync & 0x0F) != 0x0A -> 机身已代算 FEC)
        a.movs(0, 0x0F); a.ands(3, 0)
        a.cmp_imm(3, 0x0A); a.beq("ba_hdr_ok")
        a.label("fj_hdr_cf")
        a.movs(0, 0x08); a.orrs(4, 0)     # bit3 = cam_fec_applied
    elif brand == "om":
        _ldrb_w_hi(a, 7, 11, 2)           # fp[2] = hss_param
        _ldrb_w_hi(a, 3, 11, 1)           # fp[1] = sync ((sync & 0x0F) != 0x0A -> Panasonic/奥巴机身代算 FEC)
        a.movs(0, 0x0F); a.ands(3, 0)
        a.cmp_imm(3, 0x0A); a.beq("ba_hdr_ok")
        a.movs(0, 0x08); a.orrs(4, 0)     # bit3 = cam_fec_applied
    elif brand == "leica":
        _ldrb_w_hi(a, 7, 11, 2)           # fp[2] = cam_id
    else:
        a.movs(7, 0)
    a.label("ba_hdr_ok")

    # 遥测快照头 BTTL_STATE_RAM + 0x20
    _emit_addr(a, 0, BTTL_STATE_RAM + 0x20)
    a.strb_imm(4, 0, 0x00)                # last_hdr
    a.strb_imm(5, 0, 0x01)                # last_b4
    a.strb_imm(6, 0, 0x03)                # last_hss

    # 发射全局会话头：0xE0, 0xE1, 0xB3 (HSS)
    a.movs(0, 0x50); a.movs(1, 0xE0); a.mov(2, 4); a.bl("hlp_tx_delay")
    a.movs(0, 0x50); a.movs(1, 0xE1); a.mov(2, 5); a.bl("hlp_tx_delay")
    a.movs(0, 0x50); a.movs(1, 0xB3); a.mov(2, 6); a.bl("hlp_tx_delay")
    _strb_w_reg(a, 6, 10, mc["sl_hss"])

    # 逐组 g = 0..4 (A..E) 解码与 32-bit 饱和计算
    # 查各品牌在 fp[1..] 中的 fec0 与 raw0 偏移（+1 跳过 fp[0]=0xBA）
    fec_base_off = {"sony": 7, "nikon": 10, "fuji": 11, "om": 9, "leica": 10}[brand]
    raw_base_off = {"sony": 12, "nikon": 15, "fuji": 16, "om": 14, "leica": 15}[brand]

    a.sub_sp(24)                          # [0]=g, [4]=raw, [8]=meta_e2, [12]=fec, [16]=ttl_mask, [20]=scratch
    a.movs(0, 0); a.str_sp(0, 0); a.str_sp(0, 16)
    a.label("ba_grp_loop")
    a.ldr_sp(4, 0)                        # r4 = g (0..4)
    # 读 fec = fp[fec_base_off + g]
    a.movs(0, fec_base_off); a.adds_reg(0, 0, 4)
    _ldrb_w_idx(a, 2, 11, 0); a.str_sp(2, 12)
    # 读 raw (Nikon 原生 3 组 A/B/C，D/E 镜像 A 组实现全 5 组 TTL 解锁)
    if brand == "nikon":
        a.mov(0, 4); a.cmp_imm(0, 3); a.blo("nk_raw_g")
        # An echoed TTL row has valid BA compensation. For an M echo
        # use only a recorded TTL request from the same linear D0 path.
        a.movs(0, 5); a.adds_reg(0, 0, 4)
        _ldrb_w_idx(a, 1, 11, 0)
        a.cmp_imm(1, 1); a.bne("nk_use_a")
        _emit_addr(a, 0, N_D0_CACHE)
        a.ldrb(1, 0, 4)
        a.cmp_imm(1, 1); a.bne("nk_use_a")
        a.cmp_imm(4, 3); a.beq("nk_pair")
        a.adds_imm(0, 0, 2)
        a.label("nk_pair")
        a.ldrb(1, 0, 0)
        a.cmp_imm(1, 0); a.bne("nk_use_a")
        a.ldrb(2, 0, 1); a.str_sp(2, 12)
        a.label("nk_use_a")
        a.movs(0, 0)
        a.label("nk_raw_g")
        a.adds_imm(0, 0, raw_base_off - 7); a.adds_imm(0, 0, 7)
        _ldrb_w_idx(a, 1, 11, 0)
        _ldrb_w_hi(a, 0, 11, 3); a.str_sp(0, 8)  # 0xE2 遥测传 ISO
    else:
        a.movs(0, raw_base_off); a.adds_reg(0, 0, 4)
        _ldrb_w_idx(a, 1, 11, 0)
        a.str_sp(7, 8)                    # 0xE2 遥测传品牌辅助参数 (cam_fec/proto_gen/hss_param/cam_id)
    a.str_sp(1, 4)

    # 品牌原版公式 -> r0 (32-bit signed)
    _emit_brand_eff_calc(a, brand)
    _cmp_neg_branch(a, 0, "ba_cl_lo")
    a.cmp_imm(0, 0xFF); a.bls("ba_cl_ok")
    a.movs(0, 0xFF); a.b_w("ba_cl_ok")
    a.label("ba_cl_lo")
    a.movs(0, 0)
    a.label("ba_cl_ok")
    a.mov(5, 0)                           # r5 = eff_b0 (0..255)

    # 写遥测快照 BTTL_STATE_RAM + 0x20
    _emit_addr(a, 3, BTTL_STATE_RAM + 0x20)
    a.adds_reg(3, 3, 4)
    a.ldr_sp(1, 4); a.strb_imm(1, 3, 0x04)
    a.ldr_sp(1, 8); a.strb_imm(1, 3, 0x09)
    a.ldr_sp(1, 12); a.strb_imm(1, 3, 0x0E)
    a.strb_imm(5, 3, 0x13)

    # 过滤主控 grp_ram[g] 活跃 TTL 组（mode==1 且 flags>>6 == 3）
    _emit_addr(a, 1, spec.grp_ram)
    a.movs(2, 6); a.muls(2, 4); a.adds_reg(1, 1, 2)
    a.ldrb(0, 1, 0); a.cmp_imm(0, 1); a.bne_far("ba_grp_next")
    a.ldrb(0, 1, 3); a.lsrs_imm(0, 0, 6); a.cmp_imm(0, 3); a.bne_far("ba_grp_next")

    a.ldr_sp(1, 16); a.movs(0, 1); _lsls_reg(a, 0, 4); a.orrs(1, 0); a.str_sp(1, 16)

    # 更新 TCM 能量缓冲 (u16)eff_b0
    _emit_addr(a, 1, mc["tcm_buf_ram"])
    a.lsls_imm(2, 4, 1); a.adds_reg(1, 1, 2); a.strh(5, 1, 0)

    # 发射组遥测与统一 0xE5
    a.adds_imm(4, 4, 7); a.adds_imm(4, 4, 3)  # grp_wire = 0x0A + g
    a.mov(0, 4); a.movs(1, 0xE2); a.ldr_sp(2, 8); a.bl("hlp_tx_delay")
    a.mov(0, 4); a.movs(1, 0xE3); a.ldr_sp(2, 4); a.bl("hlp_tx_delay")
    a.mov(0, 4); a.movs(1, 0xE4); a.ldr_sp(2, 12); a.bl("hlp_tx_delay")
    a.mov(0, 4); a.movs(1, 0xE5); a.mov(2, 5); a.bl("hlp_tx_delay")

    a.label("ba_grp_next")
    a.ldr_sp(4, 0); a.adds_imm(4, 4, 1); a.str_sp(4, 0)
    a.cmp_imm(4, 5); a.blo_far("ba_grp_loop")
    a.ldr_sp(1, 16)
    _emit_addr(a, 3, BTTL_STATE_RAM + 0x20); a.strb_imm(1, 3, 0x02)
    a.add_sp(24)

    # 主闪同步臂 0xB4 = 2 + HSS 热靴预装触发
    a.movs(0, 0x50); a.movs(1, 0xB4); a.movs(2, 2); a.bl("hlp_tx_delay")
    a.cmp_imm(6, 1); a.bne("ba_exit")
    _emit_addr(a, 1, spec.prearm_flag_ram); a.movs(0, 0x28); a.strb_imm(0, 1, 0)
    a.bl(spec.hotshoe_prearm)
    a.label("ba_exit")
    a.movs(7, 0)
    a.b_w(mc["spi_done_exit"])

    # -------------------------------------------------------------------------
    # 6) hook_brand_tcm：Native 模式 8->10 u/EV 精确线性 TCM (1/1..1/8192)，Stock 回原版
    # -------------------------------------------------------------------------
    a.label("hook_brand_tcm")
    _emit_addr(a, 1, proto_ram); a.ldrb(1, 1, 0)
    a.cmp_imm(1, 1); a.beq("tcm_nat")
    a.emit(bytes.fromhex("2de9f04f"))     # push.w {r4..fp, lr}
    a.b_w(mc["tcm_resume"])

    a.label("tcm_nat")
    a.movs(1, 0xC0); a.subs_reg(1, 1, 0)
    _cmp_neg_branch(a, 1, "tcm_full")
    a.cmp_imm(1, 0); a.beq("tcm_full")
    a.movs(2, 10); a.muls(1, 2); a.adds_imm(1, 1, 4); a.lsrs_imm(0, 1, 3)
    _emit_addr(a, 2, spec.min_power_ram); a.ldrb(2, 2, 0)
    a.cmp_reg(0, 2); a.bls("tcm_step")
    a.mov(0, 2)
    a.label("tcm_step")
    _emit_addr(a, 3, spec.step_mode_ram); a.ldrb(3, 3, 0)
    a.cmp_imm(3, 1); a.bne("tcm_ret")
    a.movs(3, 10); a.udiv(1, 0, 3)
    a.mov(3, 1); a.movs(1, 10); a.muls(1, 3)
    a.subs_reg(0, 0, 1)
    a.addr_label(3, "tcm_rem_tbl"); a.ldrb_reg(0, 3, 0)
    a.adds_reg(0, 1, 0)
    a.cmp_reg(0, 2); a.bls("tcm_ret")
    a.mov(0, 2); a.b_w("tcm_ret")
    a.label("tcm_full")
    a.movs(0, 0)
    a.label("tcm_ret")
    a.bx_lr()

    # -------------------------------------------------------------------------
    # 7) Page 17 AMOLED「TTL协议」高质感单选卡片页（与 X3-C 视觉 100% 统一）
    # -------------------------------------------------------------------------
    a.label("hlp_bttl_pal")
    a.addr_label(3, "bttl_pal_tbl")
    a.lsls_imm(1, 0, 1); a.adds_reg(1, 1, 0); a.adds_reg(3, 3, 1)
    a.ldrb(0, 3, 0); a.ldrb(1, 3, 1); a.ldrb(2, 3, 2)
    a.b_w(spec.lv_color_rgb)

    a.label("hlp_bttl_style")
    a.push(0xF8, lr=True)
    a.mov(4, 0); a.mov(5, 1); a.mov(6, 2); a.mov(7, 3)
    a.cmp_imm(4, 0); a.beq("bs_ret")
    a.mov(0, 4); a.mov(1, 5); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
    a.mov(0, 4); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)
    a.mov(0, 4); a.mov(1, 7); a.movs(2, 0); a.bl(spec.lv_obj_set_border_width)
    a.mov(0, 4); a.mov(1, 6); a.movs(2, 0); a.bl(spec.lv_obj_set_border_color)
    a.mov(0, 4); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_border_opa)
    a.label("bs_ret")
    a.pop(0xF8, pc=True)

    ui_items = [
        (14,  12,  46,  46, 0x00, 0x01, "s_bt_back",    "s_bt_back"),
        (72,  12, 224,  46, 0xFF, 0x00, "s_bt_en",      "s_bt_cn"),
        (14,  84, 340, 118, 0x04, 0x01, "s_godox_en",   "s_godox_cn"),
        (14, 218, 340, 118, 0x08, 0x01, "s_brand_en",   "s_brand_cn"),
        (14, 354, 340,  64, 0x0C, 0x02, "s_stat_godox", "s_stat_godox"),
    ]

    a.label("build_brand_ttl_page")
    a.push(0xF8, lr=True)
    a.sub_sp(16)
    a.mov(4, 0)
    _emit_addr(a, 5, BTTL_STATE_RAM)
    _emit_addr(a, 0, proto_ram)
    a.ldrb(1, 0, 0); a.cmp_imm(1, 1); a.bls("bp_norm")
    a.movs(1, 0); a.strb_imm(1, 0, 0)
    a.label("bp_norm")

    # 顶部细分割线 (20, 66, 328, 1)
    a.movw(0, 328); a.str_sp(0, 0); a.movs(0, 1); a.str_sp(0, 4)
    a.mov(0, 4); a.movs(1, 1); a.movs(2, 20); a.movs(3, 66)
    a.bl(spec.obj_rect_fn); a.str_sp(0, 12)
    a.movs(1, 2); a.bl(spec.lv_obj_clear_flag)
    a.movs(0, 6); a.bl("hlp_bttl_pal")
    a.mov(1, 0); a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
    a.ldr_sp(0, 12); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)

    a.movs(6, 0)
    a.label("bp_loop")
    a.addr_label(0, "bttl_ui_table")
    a.movs(1, 20); a.mov(7, 6); a.muls(7, 1); a.adds_reg(7, 7, 0)
    a.ldrh(0, 7, 4); a.str_sp(0, 0)
    a.ldrh(0, 7, 6); a.str_sp(0, 4)
    a.ldrh(2, 7, 0); a.ldrh(3, 7, 2)
    a.mov(0, 4); a.movs(1, 1); a.bl(spec.obj_card_fn); a.str_sp(0, 12)
    a.addr_label(2, "bttl_rad_tbl"); a.ldrb_reg(1, 2, 6)
    a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)

    a.cmp_imm(6, 0); a.beq("bp_st0")
    a.cmp_imm(6, 4); a.bne("bp_f_sel")
    a.movs(0, 8); a.b_w("bp_st_go")
    a.label("bp_st0")
    a.movs(0, 7)
    a.label("bp_st_go")
    a.bl("hlp_bttl_pal"); a.str_sp(0, 8)
    a.movs(0, 9); a.bl("hlp_bttl_pal"); a.mov(2, 0)
    a.ldr_sp(0, 12); a.ldr_sp(1, 8); a.movs(3, 1); a.bl("hlp_bttl_style")

    a.label("bp_f_sel")
    a.cmp_imm(6, 4); a.bne("bp_f_c0")
    _emit_addr(a, 0, spec.font_16_addr); a.str_sp(0, 0)
    a.ldr(0, 7, 12); a.str_sp(0, 8); a.b_w("bp_f_mk")
    a.label("bp_f_c0")
    a.cmp_imm(6, 0); a.beq("bp_f_en")
    _emit_addr(a, 0, spec.ui_busy_ram); a.ldrb(0, 0, 3); a.cmp_imm(0, 0); a.bne("bp_f_en")
    _emit_addr(a, 0, BTTL_FONT_BASE); a.str_sp(0, 0)
    a.ldr(0, 7, 16); a.str_sp(0, 8); a.b_w("bp_f_mk")
    a.label("bp_f_en")
    _emit_addr(a, 0, spec.font_en_addr); a.str_sp(0, 0)
    a.ldr(0, 7, 12); a.str_sp(0, 8)
    a.label("bp_f_mk")
    a.bl(spec.lv_color_white); a.str_sp(0, 4)
    a.ldr_sp(0, 12)
    a.cmp_imm(6, 2); a.beq("bp_tl")
    a.cmp_imm(6, 3); a.beq("bp_tl")
    a.movs(1, 9); a.movs(2, 0); a.movs(3, 0); a.b_w("bp_mk_l")
    a.label("bp_tl")
    a.movs(1, 1); a.movs(2, 22); a.movs(3, 22)
    a.label("bp_mk_l")
    a.bl(spec.lbl_create_fn)

    a.cmp_imm(6, 2); a.beq("bp_radio")
    a.cmp_imm(6, 3); a.bne("bp_st_obj")
    a.label("bp_radio")
    a.subs_imm(3, 6, 2); a.lsls_imm(3, 3, 2); a.adds_reg(3, 5, 3)
    a.str(0, 3, 0x18)
    a.cmp_imm(6, 2); a.bne("bp_rc")
    a.addr_label(1, "s_sub_godox"); a.b_w("bp_rsub")
    a.label("bp_rc")
    a.addr_label(1, "s_sub_brand")
    a.label("bp_rsub")
    a.str_sp(1, 8)
    a.movs(0, 10); a.bl("hlp_bttl_pal"); a.str_sp(0, 4)
    _emit_addr(a, 0, spec.font_16_addr); a.str_sp(0, 0)
    a.ldr_sp(0, 12); a.movs(1, 1); a.movs(2, 22); a.movs(3, 74); a.bl(spec.lbl_create_fn)
    a.movs(0, 26); a.str_sp(0, 0); a.str_sp(0, 4)
    a.ldr_sp(0, 12); a.movs(1, 1); a.movw(2, 292); a.movs(3, 46)
    a.bl(spec.obj_rect_fn); a.str_sp(0, 8)
    a.movs(1, 2); a.bl(spec.lv_obj_clear_flag)
    a.ldr_sp(0, 8); a.movs(1, 13); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)
    a.subs_imm(3, 6, 2); a.lsls_imm(3, 3, 2); a.adds_reg(3, 5, 3)
    a.ldr_sp(0, 8); a.str(0, 3, 0x10)

    a.label("bp_st_obj")
    a.ldrb(1, 7, 8); a.cmp_imm(1, 0xFF); a.beq("bp_chk_cb")
    a.ldrb(2, 7, 9); a.movs(3, 2); a.ands(2, 3); a.cmp_imm(2, 0); a.bne("bp_store")
    a.ldr_sp(0, 12)
    a.label("bp_store")
    a.str_reg(0, 5, 1)

    a.label("bp_chk_cb")
    a.ldrb(2, 7, 9); a.movs(3, 1); a.ands(2, 3); a.cmp_imm(2, 0); a.beq("bp_next")
    a.ldr_sp(0, 12); a.addr_label(1, "bttl_page_cb", add=1); a.movs(2, 0); a.movs(3, 0)
    a.bl(spec.lv_obj_add_event_cb)

    a.label("bp_next")
    a.adds_imm(6, 6, 1); a.cmp_imm(6, len(ui_items)); a.blo_far("bp_loop")

    # 左侧原生白色滑动退出提示条
    a.movs(0, 4); a.str_sp(0, 0); a.movs(0, 0x5C); a.str_sp(0, 4)
    a.mov(0, 4); a.movs(1, 1); a.movs(2, 0); a.movs(3, 0xB2); a.bl(spec.obj_rect_fn); a.str_sp(0, 12)
    a.bl(spec.lv_color_white); a.mov(1, 0); a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
    a.ldr_sp(0, 12); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)

    a.bl("hlp_refresh_bttl_ui")
    a.add_sp(16); a.pop(0xF8, pc=True)

    a.label("hlp_refresh_bttl_ui")
    a.push(0xF8, lr=True)
    a.sub_sp(24)
    _emit_addr(a, 5, BTTL_STATE_RAM)
    _emit_addr(a, 0, proto_ram); a.ldrb(4, 0, 0)
    a.cmp_imm(4, 1); a.beq("rf_ok")
    a.movs(4, 0)
    a.label("rf_ok")
    a.movs(6, 0)
    a.label("rf_plp")
    a.mov(0, 6); a.bl("hlp_bttl_pal")
    a.lsls_imm(1, 6, 2); a.mov(2, 13); a.str_reg(0, 2, 1)
    a.adds_imm(6, 6, 1); a.cmp_imm(6, 6); a.blo("rf_plp")

    a.movs(6, 0)
    a.label("rf_clp")
    a.lsls_imm(7, 6, 2); a.adds_reg(7, 5, 7)
    a.ldr(0, 7, 4)
    a.cmp_reg(6, 4); a.bne("rf_in")
    a.ldr_sp(1, 4); a.ldr_sp(2, 0); a.movs(3, 2); a.bl("hlp_bttl_style")
    a.ldr(0, 7, 0x10); a.ldr_sp(1, 0); a.ldr_sp(2, 0); a.movs(3, 2); a.bl("hlp_bttl_style")
    a.ldr(0, 7, 0x18); a.ldr_sp(1, 0); a.b_w("rf_tc")
    a.label("rf_in")
    a.ldr_sp(1, 8); a.ldr_sp(2, 12); a.movs(3, 1); a.bl("hlp_bttl_style")
    a.ldr(0, 7, 0x10); a.ldr_sp(1, 8); a.ldr_sp(2, 16); a.movs(3, 2); a.bl("hlp_bttl_style")
    a.ldr(0, 7, 0x18); a.ldr_sp(1, 20)
    a.label("rf_tc")
    a.cmp_imm(0, 0); a.beq("rf_cnx")
    a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
    a.label("rf_cnx")
    a.adds_imm(6, 6, 1); a.cmp_imm(6, 2); a.blo("rf_clp")

    a.ldr(6, 5, 0x0C); a.cmp_imm(6, 0); a.beq("rf_end")
    a.cmp_imm(4, 1); a.beq("rf_sn")
    a.ldr_sp(1, 16); a.addr_label(7, "s_stat_godox"); a.b_w("rf_ss")
    a.label("rf_sn")
    a.ldr_sp(1, 0); a.addr_label(7, "s_stat_native")
    a.label("rf_ss")
    a.mov(0, 6); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
    a.mov(0, 6); a.mov(1, 7); a.bl(spec.lv_label_set_text)
    a.label("rf_end")
    a.add_sp(24); a.pop(0xF8, pc=True)

    a.label("bttl_page_cb")
    a.push(0xF8, lr=True)
    a.ldrb(1, 0, 8); a.cmp_imm(1, 4); a.bne("bcb_ret")
    _emit_addr(a, 1, spec.ui_busy_ram); a.ldrb(1, 1, 0xB); a.cmp_imm(1, 0); a.bne("bcb_ret")
    a.ldr(4, 0, 4); a.cmp_imm(4, 0); a.beq("bcb_ret")
    _emit_addr(a, 5, BTTL_STATE_RAM)
    a.ldr(0, 5, 0); a.cmp_reg(4, 0); a.bne("bcb_g")
    _emit_addr(a, 1, spec.ui_busy_ram)
    a.movs(0, 0); a.strb_imm(0, 1, 0)
    a.movs(0, 1); a.strb_imm(0, 1, 0xA)
    a.b_w("bcb_ret")
    a.label("bcb_g")
    a.ldr(0, 5, 4); a.cmp_reg(4, 0); a.bne("bcb_n")
    a.movs(6, 0); a.b_w("bcb_ap")
    a.label("bcb_n")
    a.ldr(0, 5, 8); a.cmp_reg(4, 0); a.bne("bcb_ret")
    a.movs(6, 1)
    a.label("bcb_ap")
    _emit_addr(a, 1, proto_ram); a.ldrb(7, 1, 0); a.strb_imm(6, 1, 0)
    a.bl("hlp_refresh_bttl_ui")
    a.cmp_reg(7, 6); a.beq("bcb_ret")
    a.bl(spec.save_wrap)
    _emit_addr(a, 1, mc["a0_async_flag_ram"]); a.movs(0, 1); a.strb_imm(0, 1, 0)
    a.label("bcb_ret")
    a.pop(0xF8, pc=True)

    # 数据表与字符串
    a.label("pre_code_tbl")
    a.emit(bytes([0x23, 0x63, 0xA3, 0xE3, 0xE3]))
    a.label("tcm_rem_tbl")
    a.emit(bytes([0, 0, 3, 3, 3, 7, 7, 7, 7, 10]))
    if brand == "leica":
        a.label("lc_zoom_e5_tbl")
        a.emit(bytes([0, 0, 0, 2, 6, 8, 8, 8, 8]))
    a.label("bttl_rad_tbl")
    a.emit(bytes([23, 0, 20, 20, 16]))
    a.label("bttl_pal_tbl")
    a.emit(bytes([
        0xFD, 0x9F, 0x0A, 0x28, 0x1D, 0x0A, 0x16, 0x16, 0x18,
        0x2C, 0x2C, 0x32, 0x58, 0x58, 0x60, 0xFF, 0xFF, 0xFF,
        0x26, 0x26, 0x2C, 0x1C, 0x1C, 0x1E, 0x11, 0x11, 0x13,
        0x2E, 0x2E, 0x34, 0x8E, 0x8E, 0x93,
    ]))
    a.cstr("s_bt_back", "<")
    a.cstr("s_bt_cn", ttl_labels.TX_CN)
    a.cstr("s_bt_en", ttl_labels.TX_EN)
    a.cstr("s_godox_cn", ttl_labels.STANDARD_CN)
    a.cstr("s_godox_en", ttl_labels.STANDARD_EN)
    a.cstr("s_brand_cn", bcfg["ui_cn"])
    a.cstr("s_brand_en", bcfg["ui_en"])
    a.cstr("s_sub_godox", "RF 0xB9 Stock")
    a.cstr("s_sub_brand", bcfg["sub_en"])
    a.cstr("s_stat_godox", "RF: 0xB9 Stock")
    a.cstr("s_stat_native", "RF: 0xE0-E5 Direct")

    a.align(4)
    a.label("bttl_ui_table")
    for x, y, w, h, st_off, flags, en_lbl, cn_lbl in ui_items:
        a.emit(struct.pack("<HHHHBBH", x, y, w, h, st_off, flags, 0))
        a.word_label(en_lbl)
        a.word_label(cn_lbl)
    a.align(4)

    x3_ttl_font.tx_fallback(a, spec)
    code = a.build()
    if len(code) > BTTL_INJ_SIZE:
        raise ValueError("%s 主控 Native TTL 注入 %d B 超出 %d B" % (spec.device_id, len(code), BTTL_INJ_SIZE))
    return code, {
        "cache_d0_fec": a.labels.get("cache_d0_fec"),
        "hook_sync_d0_mode": a.labels["hook_sync_d0_mode"],
        "hook_sync_a0_mode": a.labels["hook_sync_a0_mode"],
        "hook_spi_rx_hdr": a.labels["hook_spi_rx_hdr"],
        "hook_spi_rx_dispatch": a.labels["hook_spi_rx_dispatch"],
        "brand_rx_pre": a.labels["brand_rx_pre"],
        "brand_rx_ba": a.labels["brand_rx_ba"],
        "hook_brand_tcm": a.labels["hook_brand_tcm"],
        "build_brand_ttl_page": a.labels["build_brand_ttl_page"],
        "hlp_refresh_bttl_ui": a.labels["hlp_refresh_bttl_ui"],
        "bttl_page_cb": a.labels["bttl_page_cb"],
        "font_bttl_cn": BTTL_FONT_BASE,
        "ttl_title_font": a.labels["ttl_title_font"],
        "size": len(code),
    }


# ===========================================================================
# 4) 补丁区间清单与镜像探测
# ===========================================================================
def brand_ttl_patched_regions(spec) -> list[tuple[int, bytes, bytes, str]]:
    from families import x3_family
    _Asm = x3_family._Asm
    if not has_brand_ttl(spec):
        return []
    bcfg = X3_BRAND_SPECS[spec.device_id]
    mc = bcfg["main"]
    hs = bcfg["hs"]

    main_code, mlo = build_main_brand_ttl_injection(spec)
    font_blob = build_brand_font_blob(spec, mlo["ttl_title_font"])
    hs_stub, hs_offs = build_hs_brand_stub(spec.device_id)

    def _bl(src: int, dst: int) -> bytes:
        b = _Asm(src); b.bl(dst); return b.build()

    def _bw(src: int, dst: int) -> bytes:
        b = _Asm(src); b.b_w(dst); return b.build()

    extra = []
    if spec.device_id == "x3n":
        site = 0x08012BFE
        extra.append((site, bytes.fromhex("d1208df82300"),
                      _bl(site, mlo["cache_d0_fec"]) + b"\x00\xbf",
                      "X3 N linear D/E group compensation snapshot"))
    return extra + [
        (BTTL_INJ_BASE, b"\xff" * len(main_code), main_code,
         "主控 %s 原版 TTL 引擎 + 线性 TCM + Page 17 AMOLED UI (%d/%d B)"
         % (bcfg["brand"].upper(), len(main_code), BTTL_INJ_SIZE)),
        (BTTL_FONT_BASE, b"\xff" * len(font_blob), font_blob,
         "主控 0x080F0780 7字4bpp抗锯齿中文字库 font_bttl_cn (%d/%d B)"
         % (len(font_blob), BTTL_FONT_SIZE)),
        (mc["d0_hook"], bytes.fromhex("8df81340"), _bl(mc["d0_hook"], mlo["hook_sync_d0_mode"]),
         "0xD0 字节+8: BL -> 注入 TTL_PROTO_MODE(0x%08X) 至热靴 0x%08X" % (mc["proto_ram"], hs["mode_ram"])),
        (mc["a0_hook1"], bytes.fromhex("d8711c72"), _bl(mc["a0_hook1"], mlo["hook_sync_a0_mode"]),
         "0xA0#1 字节+8: BL -> 注入 TTL_PROTO_MODE"),
        (mc["a0_hook2"], bytes.fromhex("d8711d72"), _bl(mc["a0_hook2"], mlo["hook_sync_a0_mode"]),
         "0xA0#2 字节+8: BL -> 注入 TTL_PROTO_MODE"),
        (mc["spi_hdr_hook"], bytes.fromhex("c42859d1"), _bw(mc["spi_hdr_hook"], mlo["hook_spi_rx_hdr"]),
         "SPI1 RX 帧头识别: B.W -> 扩展 0xBA(%dB, csum=0xBB)" % (len(hs_offs) + 2)),
        (mc["spi_disp_hook"], bytes.fromhex("1a2a28d2"), _bw(mc["spi_disp_hook"], mlo["hook_spi_rx_dispatch"]),
         "SPI1 RX 分发: B.W -> %s Native 0xBA/预闪 0xE0..0xE5（Godox模式回原版）" % bcfg["brand"].upper()),
        (mc["tcm_hook"], bytes.fromhex("2de9f04f"), _bw(mc["tcm_hook"], mlo["hook_brand_tcm"]),
         "TCM: B.W -> 8->10 units/EV 线性无损 TCM (1/1..1/8192)"),
        # 热靴 MCU 去重双洞补丁（零 __scatterload 风险，100% 字节级可逆）
        (_hs_va_to_main_va(hs["spi0"]), hs["spi0_orig"], _enc_b16(hs["spi0"], hs["spi1"]),
         "热靴 spi0(0x%08X): B -> spi1(0x%08X) 去重释放 cave1(%dB)" % (hs["spi0"], hs["spi1"], hs["cave1_cap"])),
        (_hs_va_to_main_va(hs["cave1"]), hs["cave1_orig"], hs_stub,
         "热靴 cave1(0x%08X): %dB 0xBA 原始遥测流式发送桩" % (hs["cave1"], len(hs_stub))),
        (_hs_va_to_main_va(hs["dly0"]), hs["dly0_orig"], _enc_b16(hs["dly0"], hs["dly1"]),
         "热靴 dly0(0x%08X): B -> dly1(0x%08X) 去重释放 cave2(%dB)" % (hs["dly0"], hs["dly1"], hs["cave2_cap"])),
        (_hs_va_to_main_va(hs["cave2"]), hs["cave2_orig"], hs_offs,
         "热靴 cave2(0x%08X): %dB 原始字段偏移表" % (hs["cave2"], len(hs_offs))),
        (_hs_va_to_main_va(hs["hook_va"]), hs["hook_orig"], _enc_bl(hs["hook_va"], hs["cave1"]),
         "热靴 0xB6(0x%08X): BL -> cave1 Native/Stock 模式分流" % hs["hook_va"]),
    ]


def detect_brand_ttl_from_image(spec, patched: bytes) -> bool:
    if not has_brand_ttl(spec):
        return False
    bcfg = X3_BRAND_SPECS[spec.device_id]
    off = BTTL_INJ_BASE - spec.base
    if off < 0 or off + 4 > len(patched):
        return False
    return patched[off:off + 4] == BTTL_HDR_MAGIC_PREFIX + bytes([bcfg["proto_hi"]])


# ===========================================================================
# 5) 双 MCU Unicorn 完整实证验证套件（Cortex-M0 热靴 + Cortex-M4 主控）
# ===========================================================================
def verify_brand_ttl_suite(spec, patched: bytes, ttl_page_id: int = 17) -> list[tuple[bool, str]]:
    if not has_brand_ttl(spec) or not detect_brand_ttl_from_image(spec, patched):
        return []
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R7,
        UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR,
    )

    bcfg = X3_BRAND_SPECS[spec.device_id]
    brand = bcfg["brand"]
    proto_hi = bcfg["proto_hi"]
    mc = bcfg["main"]
    hs = bcfg["hs"]
    results: list[tuple[bool, str]] = []

    main_code, mlo = build_main_brand_ttl_injection(spec)
    font_blob = build_brand_font_blob(spec, mlo["ttl_title_font"])
    hs_stub, hs_offs = build_hs_brand_stub(spec.device_id)

    # 1) 静态区域边界校验
    o_m = BTTL_INJ_BASE - spec.base
    o_f = BTTL_FONT_BASE - spec.base
    ok_m = (patched[o_m:o_m + len(main_code)] == main_code
            and patched[o_m + len(main_code):o_m + BTTL_INJ_SIZE] == b"\xff" * (BTTL_INJ_SIZE - len(main_code)))
    ok_f = (patched[o_f:o_f + len(font_blob)] == font_blob)
    results.append((ok_m and ok_f,
                    "[%s TTL] 主控洞(%d/%d B) + 字库洞(%d/%d B) 内容一致且余量全 0xFF"
                    % (brand.upper(), len(main_code), BTTL_INJ_SIZE, len(font_blob), BTTL_FONT_SIZE)))

    # 2) 热靴 Cortex-M0 仿真（Mode=0 还原 + Mode=1 0xBA/校验/ACK + NACK 重试）
    hs_bin = patched[_hs_va_to_main_va(HS_MCU_BASE) - spec.base:]

    def sim_hs(mode_val: int, payload_vals: list[int], ack: int = 0xBA):
        mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        mu.mem_map(0x08000000, 0x10000)
        mu.mem_map(0x20000000, 0x4000)
        mu.mem_write(HS_MCU_BASE, hs_bin)
        for off_b, v in zip(hs_offs, payload_vals):
            mu.mem_write(hs["raw_base"] + off_b, bytes([v & 0xFF]))
        mu.mem_write(hs["mode_ram"], bytes([mode_val & 0xFF]))
        mu.mem_write(0x20001800, b"\x00" * 0x40)
        mu.reg_write(UC_ARM_REG_SP, 0x20001800)
        mu.reg_write(UC_ARM_REG_R7, 0)
        tx: list[int] = []

        def hk(u, addr, _sz, _ud):
            if addr == hs["spi1"]:
                b = u.reg_read(UC_ARM_REG_R0) & 0xFF
                tx.append(b)
                u.reg_write(UC_ARM_REG_R0, ack if b == 0xFF else 0)
                u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            elif addr == hs["dly1"]:
                u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            elif addr in (hs["hook_va"] + 4, hs["epilog_va"]):
                u.emu_stop()

        mu.hook_add(UC_HOOK_CODE, hk)
        mu.emu_start(hs["hook_va"] | 1, 0x0800FFFF, count=10000)
        retry = mu.reg_read(UC_ARM_REG_R7) if hs["retry_kind"] == "reg_r7" else struct.unpack_from("<I", mu.mem_read(0x2000180C, 4))[0]
        return mu.reg_read(UC_ARM_REG_PC), retry, tx

    # 构造各品牌真实物理测光用例（直接命中并验证各品牌原版爆闪/高感/断层/回绕缺陷的根治！）
    if brand == "sony":
        # Case 1 (Normal): rawA=0x28(->0xAA)+fec=-6(+1EV->+8)=>0xB2, rawB=0x13(->0x80)+fec=0=>0x80, cam_fec=0
        case1 = [0x0A, 0, 0, 1, 6, 0, 0xFA, 0x00, 0, 0, 0x12, 0x28, 0x13, 0, 0, 0x13, 0, 0, 0, 0]
        want1 = {0x0A: 0xB2, 0x0B: 0x80, 0x0E: 0x68}
        # Case 2 (HSS 爆闪修复用例!): rawA=0x0A + fec=+18(-3EV -> -24) 原版下溢爆闪返 0x1E，Native 必须安全饱和至 0x6C+27-24=0x6F; rawB=0x00+fec=+18->0x54; rawE=0x00+fec=+18(且极端负向) -> 用 rawA=0x01, fec=+18->0x57;测极端 0x3F 上溢饱和
        case2 = [0x1A, 0, 0, 1, 6, 0, 0x12, 0xEE, 0, 0, 0x00, 0x0A, 0x3F, 0, 0, 0x22, 1, 0, 0, 0]
        want2 = {0x0A: 0x6F, 0x0B: 0xFF, 0x0E: 0xC7}
        want_hdr2 = proto_hi | 0x01
    elif brand == "nikon":
        # Case 1 (Normal): ISO=0x68 (>0x60 高感 Z9 原版归零!), cam_fec=0, rawA=0xE0, rawB=0xC8, rawC=0xB0, fecA=0, fecB=-6(+1EV), fecE=+6(-1EV, D/E TTL解锁!)
        # E12_A = 0xE0 + 2*(0x90-0x68) = 0xE0+0x50 = 0x130; e5_A = 0x80 + round(2*(0x130-0x11A)/3) = 0x80+15 = 0x8F
        # E12_B = 0xC8 + 2*(0x90-0x68+6) = 0xC8+0x5C = 0x124; e5_B = 0x80 + round(2*(0x124-0x11A)/3) = 0x80+7 = 0x87
        # E12_E(mirrors rawA) = 0xE0 + 2*(0x90-0x68-6) = 0x124; e5_E = 0x87
        case1 = [0x0A, 0, 0x68, 0, 0, 0, 1, 6, 0, 0, 0xFA, 0, 0, 0x06, 0xE0, 0xC8, 0xB0, 0]
        want1 = {0x0A: 0x8F, 0x0B: 0x87, 0x0E: 0x87}
        # Case 2 (HSS 无 uxtb 回绕!): is_hss=1, ISO=0x1E (ISO100), rawA=0x80 -> E12=0x80+0xE4=0x164 -> e5=0x80+round(2*0x2C/3)=0x80+29=0x9D; rawB=0x10+fec=+18->E12=0x10+2*(0x72-18)=0xD0->e5=0x80+round(2*(-0x68)/3)=0x80-69=0x3B
        case2 = [0x1A, 1, 0x1E, 0, 0, 0, 1, 6, 0, 0, 0x12, 0, 0, 0xEE, 0x80, 0x10, 0x50, 0]
        want2 = {0x0A: 0x9D, 0x0B: 0x3B, 0x0E: 0xB5}
        want_hdr2 = proto_hi | 0x01
    elif brand == "fuji":
        # Case 1 (gen1 连续无 0x1D->0x1E 跳变!): rawA=0x1D -> 0x6C+round(4*4/3)=0x71; rawB=0x1E -> 0x6C+round(5*4/3)=0x73 (平滑 +2 而非原版 0->8 断层!); rawE=0x31 -> 0x6C+round(24*4/3)=0x8C
        case1 = [0x0A, 1, 0, 0, 0, 0, 0, 1, 6, 0, 0, 0, 0, 0, 0, 0x1D, 0x1E, 0, 0, 0x31]
        want1 = {0x0A: 0x71, 0x0B: 0x73, 0x0E: 0x8C}
        # Case 2 (gen0 8u/EV HSS): rawA=0x40+fec=-6(+8) -> 0x6C+0x36+8=0xAA; rawB=0x02+fec=+18(-24) -> 0x6C-8-24=0x4C; rawE=0xF0 -> 0xFF 饱和
        case2 = [0x1A, 0, 0, 0, 0, 0, 0, 1, 6, 0, 0xFA, 0x12, 0, 0, 0, 0x40, 0x02, 0, 0, 0xF0]
        want2 = {0x0A: 0xAA, 0x0B: 0x4C, 0x0E: 0xFF}
        want_hdr2 = proto_hi | 0x01
    elif brand == "om":
        # Case 1 (Normal 8u/EV): rawA=0x4A -> 0xC0(1/1); rawB=0x0A -> 0x80(1/256); rawE=0x0A+fec=+18(-24) -> 0x68
        case1 = [0x0A, 0x6D, 0x4A, 0, 0, 1, 6, 0, 0, 0, 0, 0, 0x12, 0x4A, 0x0A, 0, 0, 0x0A]
        want1 = {0x0A: 0xC0, 0x0B: 0x80, 0x0E: 0x68}
        # Case 2 (HSS 高速快门防 uxtb 黑片 + 防负 FEC 爆闪!): hss_param=0x6D (+44=0x2C), rawA=0x7F -> 0x67+0x7F+0x2C=0x112->0xFF 饱和无黑片! rawB=0x02+fec=+18(-24) -> 0x67+2+0x2C-24=0x7D
        case2 = [0x1A, 0x6D, 0xFF, 0, 0, 1, 6, 0, 0, 0x12, 0, 0, 0, 0x7F, 0x02, 0, 0, 0x20]
        want2 = {0x0A: 0xFF, 0x0B: 0x7D, 0x0E: 0xB3}
        want_hdr2 = proto_hi | 0x01
    else:  # leica
        # Case 1 (cam_id=0 Normal 反极性): rawA=0x3E -> 0x80+round(0x30*4/3)=0xC0(1/1); rawB=0x6E -> 0x80(1/256); rawE=0x7F+fec=+18(-24) -> 0x80-23-24=0x51 (无爆闪!)
        case1 = [0x0A, 0, 0, 0, 0, 0, 1, 6, 0, 0, 0, 0, 0, 0x12, 0x3E, 0x6E, 0, 0, 0x7F]
        want1 = {0x0A: 0xC0, 0x0B: 0x80, 0x0E: 0x51}
        # Case 2 (cam_id=5 HSS + 防下溢爆闪): rawA=0xC0 -> 0xB0; rawB=0xFF+fec=+18(-24) -> 0xB0-84-24=0x44; rawE=0x90 -> 0xB0+64=0xF0
        case2 = [0x1A, 5, 0x40, 5, 0, 0, 1, 6, 0, 0, 0x12, 0, 0, 0, 0xC0, 0xFF, 0, 0, 0x90]
        want2 = {0x0A: 0xB0, 0x0B: 0x44, 0x0E: 0xF0}
        want_hdr2 = proto_hi | 0x01

    pc0, _, tx0 = sim_hs(0, case1, 0xBA)
    pc1, r1, tx1 = sim_hs(1, case1, 0xBA)
    pc2, r2, tx2 = sim_hs(1, case2, 0x00)
    ok_hs = (pc0 == hs["hook_va"] + 4 and tx0 == []
             and pc1 == hs["epilog_va"] and r1 == 0
             and tx1 == [0xBA] + case1 + [(0xBB + sum(case1)) & 0xFF, 0xFF]
             and pc2 == hs["epilog_va"] and r2 == 1
             and tx2 == [0xBA] + case2 + [(0xBB + sum(case2)) & 0xFF, 0xFF])
    results.append((ok_hs,
                    "[热靴 M0 %s] 去重双洞 94B 桩实跑: Mode0 还原 + Mode1 %dB 0xBA 帧/校验/ACK/NACK 重试全通过"
                    % (brand.upper(), len(case1) + 2)))

    # 3) 主控 Cortex-M4F 仿真环境
    UC_FLASH = 0x08004000
    UC_RAM = 0x20000000
    UC_STACK = 0x20047000
    UC_SENTINEL = 0x20040000

    def make_main_uc():
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(UC_FLASH, 0x100000)
        uc.mem_map(UC_RAM, 0x80000)
        uc.mem_map(0x40000000, 0x100000)
        uc.mem_write(spec.base, patched)
        uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
        rec = {"send_prop": [], "spi_ack": [], "prearm": 0, "save": 0, "lv_txt": []}
        nxt = [0x20030000]
        skips = set(mc["spi_skip_stubs"]) | {
            spec.lv_obj_set_bg_color, spec.lv_obj_set_bg_opa, spec.lv_obj_set_radius,
            spec.lv_obj_set_border_color, spec.lv_obj_set_border_opa,
            spec.lv_obj_set_border_width, spec.lv_obj_set_text_color,
            spec.lv_obj_add_flag, spec.lv_obj_clear_flag, spec.lv_obj_add_event_cb,
        }

        def m_hook(u, addr, _sz, _ud):
            if addr == UC_SENTINEL:
                u.emu_stop()
                return
            if addr == spec.send_prop:
                rec["send_prop"].append((
                    u.reg_read(UC_ARM_REG_R0) & 0xFF,
                    u.reg_read(UC_ARM_REG_R1) & 0xFF,
                    u.reg_read(UC_ARM_REG_R2) & 0xFF,
                ))
            elif addr == mc["spi_send_byte"]:
                rec["spi_ack"].append(u.reg_read(UC_ARM_REG_R1) & 0xFF)
            elif addr == spec.hotshoe_prearm:
                rec["prearm"] += 1
            elif addr == spec.save_wrap:
                rec["save"] += 1
            elif addr in (spec.obj_card_fn, spec.obj_rect_fn, spec.lbl_create_fn):
                p = nxt[0]; nxt[0] += 0x20
                u.reg_write(UC_ARM_REG_R0, p)
            elif addr == spec.lv_color_rgb:
                c = ((u.reg_read(UC_ARM_REG_R0) & 0xFF) << 16
                     | (u.reg_read(UC_ARM_REG_R1) & 0xFF) << 8
                     | (u.reg_read(UC_ARM_REG_R2) & 0xFF))
                u.reg_write(UC_ARM_REG_R0, c)
            elif addr == spec.lv_color_white:
                u.reg_write(UC_ARM_REG_R0, 0xFFFFFF)
            elif addr == spec.lv_label_set_text:
                p = u.reg_read(UC_ARM_REG_R1)
                s = bytes(u.mem_read(p, 32)).split(b"\x00", 1)[0].decode("utf-8", "replace")
                rec["lv_txt"].append((u.reg_read(UC_ARM_REG_R0), s))
            elif addr in skips:
                pass
            else:
                return
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

        uc.hook_add(UC_HOOK_CODE, m_hook)
        return uc, rec

    def call_m(uc, entry: int, r0: int = 0, r1: int = 0, r2: int = 0, r3: int = 0) -> int:
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.reg_write(UC_ARM_REG_R0, r0); uc.reg_write(UC_ARM_REG_R1, r1)
        uc.reg_write(UC_ARM_REG_R2, r2); uc.reg_write(UC_ARM_REG_R3, r3)
        uc.emu_start(entry | 1, 0, count=500000)
        return uc.reg_read(UC_ARM_REG_R0)

    def feed_spi1(uc, frame: bytes):
        uc.mem_write(0x200000A0 + 2, b"\x00")
        uc.mem_write(0x200000A0 + 4, b"\x00")
        for b in frame:
            call_m(uc, mc["spi_rx_fn"], r0=b)

    # 3a) D0/A0 同步测试
    uc, _ = make_main_uc()
    sync_ok = True
    for raw_v, want_b in ((0, 0), (1, 1), (0xFF, 0)):
        uc.mem_write(mc["proto_ram"], bytes([raw_v]))
        uc.mem_write(mc["a0_tx_buf"], b"\x00" * 16)
        call_m(uc, mlo["hook_sync_a0_mode"], r0=0x55, r3=mc["a0_tx_buf"])
        g7, g8 = uc.mem_read(mc["a0_tx_buf"] + 7, 2)
        uc.mem_write(UC_STACK + 0x13, b"\xAA")
        call_m(uc, mlo["hook_sync_d0_mode"])
        gd0 = uc.mem_read(UC_STACK + 0x13, 1)[0]
        sync_ok &= (g7 == 0x55 and g8 == want_b and gd0 == want_b)
    results.append((sync_ok, "[主控 M4 %s] 0xD0 / 0xA0 模式同步钩子 (0/1/0xFF -> 0/1/0)" % brand.upper()))

    # 3b) 真实热靴 M0 产出的 0xBA 帧 -> 主控解码 -> 0xE0..0xE5 + TCM（Case1 Normal + Case2 HSS/缺陷修复）
    grp_init = bytearray(30)
    for g, (m, flg) in enumerate([(1, 0xC0), (1, 0xC0), (0, 0xC0), (1, 0x00), (1, 0xC0)]):
        grp_init[g * 6 + 0] = m
        grp_init[g * 6 + 3] = flg

    uc, rec = make_main_uc()
    uc.mem_write(mc["proto_ram"], b"\x01")
    uc.mem_write(spec.grp_ram, bytes(grp_init))
    feed_spi1(uc, bytes(tx1[:-1]))
    e5_1 = {g: v for (g, k, v) in rec["send_prop"] if k == 0xE5}
    e0_1 = [v for (g, k, v) in rec["send_prop"] if k == 0xE0]
    tcm_a = struct.unpack_from("<H", uc.mem_read(mc["tcm_buf_ram"], 2), 0)[0]
    ok_c1 = (e5_1 == want1 and e0_1 == [proto_hi] and rec["spi_ack"] == [0xBA] and tcm_a == want1[0x0A])

    uc, rec = make_main_uc()
    uc.mem_write(mc["proto_ram"], b"\x01")
    uc.mem_write(spec.grp_ram, bytes(grp_init))
    feed_spi1(uc, bytes(tx2[:-1]))
    e5_2 = {g: v for (g, k, v) in rec["send_prop"] if k == 0xE5}
    e0_2 = [v for (g, k, v) in rec["send_prop"] if k == 0xE0]
    ok_c2 = (e5_2 == want2 and e0_2 == [want_hdr2] and rec["prearm"] == 1)
    # 3b-ext) Fujifilm / Panasonic·奥巴卡口兼容协议扩展实证：sync=0x08 机身代算 FEC 防重补 + Fujifilm FP-HSS (fp_flag=1,fp_sub=1) + 0x2A 后帘同步
    ok_ext = True
    ext_msg = ""
    if brand == "fuji":
        # Case 3a: sync=0x08, gen=1, cam_mode=0, fp_flag=1, fp_sub=1, fecA=+18(-3EV) -> HSS 激活 + 机身代算防重补 (rawA=0x28 -> 0x6C+round(4*9/3)=0x78)
        case_fj_fp = [0x08, 1, 0, 1, 1, 0, 0, 1, 6, 0, 0x12, 0, 0, 0, 0, 0x28, 0x28, 0, 0, 0x28]
        _, _, tx_fp = sim_hs(1, case_fj_fp, 0xBA)
        uc, rec = make_main_uc()
        uc.mem_write(mc["proto_ram"], b"\x01")
        uc.mem_write(spec.grp_ram, bytes(grp_init))
        feed_spi1(uc, bytes(tx_fp[:-1]))
        e5_fp = {g: v for (g, k, v) in rec["send_prop"] if k == 0xE5}
        e0_fp = [v for (g, k, v) in rec["send_prop"] if k == 0xE0]
        e1_fp = [v for (g, k, v) in rec["send_prop"] if k == 0xE1]
        # Case 3b: sync=0x2A 后帘同步 -> hdr=0x44, wire=0x2D
        case_fj_2nd = [0x2A, 1, 0, 0, 0, 0, 0, 1, 6, 0, 0, 0, 0, 0, 0, 0x28, 0x28, 0, 0, 0x28]
        _, _, tx_2nd = sim_hs(1, case_fj_2nd, 0xBA)
        uc, rec2 = make_main_uc()
        uc.mem_write(mc["proto_ram"], b"\x01")
        uc.mem_write(spec.grp_ram, bytes(grp_init))
        feed_spi1(uc, bytes(tx_2nd[:-1]))
        e0_2n = [v for (g, k, v) in rec2["send_prop"] if k == 0xE0]
        e1_2n = [v for (g, k, v) in rec2["send_prop"] if k == 0xE1]
        ok_ext = (e5_fp.get(0x0A) == 0x78 and e0_fp == [proto_hi | 0x09] and e1_fp == [0x25] and rec["prearm"] == 1
                  and e0_2n == [proto_hi | 0x04] and e1_2n == [0x2D])
        ext_msg = " Fuji(FP08+防重补+后帘)=%s" % ok_ext
    elif brand == "om":
        # Case 3a: Panasonic/奥巴 sync=0x08 机身代算 FEC 模式 (rawA=0x20, fecA=+18 -> 必须忽略 fec 返 0x76+0x20=0x96, hdr=0x58)
        case_om_08 = [0x08, 0x15, 0x20, 0, 0, 1, 6, 0, 0x12, 0, 0, 0, 0, 0x20, 0x20, 0, 0, 0x20]
        _, _, tx_08 = sim_hs(1, case_om_08, 0xBA)
        uc, rec = make_main_uc()
        uc.mem_write(mc["proto_ram"], b"\x01")
        uc.mem_write(spec.grp_ram, bytes(grp_init))
        feed_spi1(uc, bytes(tx_08[:-1]))
        e5_08 = {g: v for (g, k, v) in rec["send_prop"] if k == 0xE5}
        e0_08 = [v for (g, k, v) in rec["send_prop"] if k == 0xE0]
        # Case 3b: Panasonic/奥巴 sync=0x2A 后帘同步 -> hdr=0x54, wire=0x2D
        case_om_2nd = [0x2A, 0x15, 0x20, 0, 0, 1, 6, 0, 0, 0, 0, 0, 0, 0x20, 0x20, 0, 0, 0x20]
        _, _, tx_2nd = sim_hs(1, case_om_2nd, 0xBA)
        uc, rec2 = make_main_uc()
        uc.mem_write(mc["proto_ram"], b"\x01")
        uc.mem_write(spec.grp_ram, bytes(grp_init))
        feed_spi1(uc, bytes(tx_2nd[:-1]))
        e0_2n = [v for (g, k, v) in rec2["send_prop"] if k == 0xE0]
        e1_2n = [v for (g, k, v) in rec2["send_prop"] if k == 0xE1]
        ok_ext = (e5_08.get(0x0A) == 0x96 and e0_08 == [proto_hi | 0x08]
                  and e0_2n == [proto_hi | 0x04] and e1_2n == [0x2D])
        ext_msg = " Panasonic/OM(0x08防重补+后帘)=%s" % ok_ext
    elif brand == "sony":
        # Case 3a: sync=0x08 + hss_aux=1 + aux_70=1 -> 必须识别为 HSS（与 X3 Pro-S 同一回退条件）
        case_sony_08 = [0x08, 0, 0, 1, 6, 0, 0x12, 0xEE, 0, 0, 0x00, 0x0A, 0x3F, 0, 0, 0x22, 1, 0, 1, 0]
        _, _, tx_08 = sim_hs(1, case_sony_08, 0xBA)
        uc, rec = make_main_uc()
        uc.mem_write(mc["proto_ram"], b"\x01")
        uc.mem_write(spec.grp_ram, bytes(grp_init))
        feed_spi1(uc, bytes(tx_08[:-1]))
        e5_08 = {g: v for (g, k, v) in rec["send_prop"] if k == 0xE5}
        e0_08 = [v for (g, k, v) in rec["send_prop"] if k == 0xE0]
        # Case 3b: 反例 aux_70=0 且 mi_rx9=0x3C -> 不满足 HSS 回退条件，必须仍走普通同步
        case_sony_08n = [0x08, 0, 0, 1, 6, 0, 0x12, 0xEE, 0, 0, 0x00, 0x0A, 0x3F, 0, 0, 0x22, 1, 0, 0, 0x3C]
        _, _, tx_08n = sim_hs(1, case_sony_08n, 0xBA)
        uc, rec2 = make_main_uc()
        uc.mem_write(mc["proto_ram"], b"\x01")
        uc.mem_write(spec.grp_ram, bytes(grp_init))
        feed_spi1(uc, bytes(tx_08n[:-1]))
        e0_08n = [v for (g, k, v) in rec2["send_prop"] if k == 0xE0]
        e1_08n = [v for (g, k, v) in rec2["send_prop"] if k == 0xE1]
        ok_ext = (e5_08 == want2 and e0_08 == [proto_hi | 0x01] and rec["prearm"] == 1
                  and e0_08n == [proto_hi] and e1_08n == [0x3D] and rec2["prearm"] == 0)
        ext_msg = " Sony(sync=0x08 回退 HSS + 反例)=%s" % ok_ext
    results.append((ok_c1 and ok_c2 and ok_ext,
                    "[主控 M4 %s] 双 MCU 闭环 0xBA -> 0xE0(0x%02X)..0xE5 实测: Normal=%s HSS/爆闪溢出修复=%s%s"
                    % (brand.upper(), proto_hi,
                       {hex(k): hex(v) for k, v in e5_1.items()},
                       {hex(k): hex(v) for k, v in e5_2.items()}, ext_msg)))

    # 3c) 预闪 + 线性 TCM (1/1..1/8192, 0.1/0.3 EV) + Page 17 AMOLED UI + lv_indev_data_t 免疫 + 真实 LVGL 查字
    uc, rec = make_main_uc()
    uc.mem_write(mc["proto_ram"], b"\x01")
    uc.mem_write(spec.grp_ram, bytes(grp_init))
    pcmd = hs["preflash_cmd"]
    if pcmd == 0xB1:
        feed_spi1(uc, bytes([0xB1, 0xD0, (0xB2 + 0xD0) & 0xFF]))
        ok_pre = ((0x50, 0xE0, proto_hi | 1) in rec["send_prop"] and (0x50, 0xB4, 3) in rec["send_prop"])
    else:
        feed_spi1(uc, bytes([0xB2, 0x50, 0x00, (0xB3 + 0x50) & 0xFF]))
        ok_pre = ((0x50, 0xE0, proto_hi) in rec["send_prop"] and (0x50, 0xB4, 3) in rec["send_prop"])

    uc, _ = make_main_uc()
    uc.mem_write(mc["proto_ram"], b"\x01")
    uc.mem_write(spec.min_power_ram, bytes([0x82]))
    uc.mem_write(spec.step_mode_ram, b"\x00")
    tcm_ok = all(call_m(uc, mc["tcm_hook"], r0=b0) == w
                 for b0, w in ((0xC0, 0x00), (0xB8, 0x0A), (0xA0, 0x28), (0x80, 0x50), (0x58, 0x82)))
    uc.mem_write(spec.step_mode_ram, b"\x01")
    tcm_ok &= all(call_m(uc, mc["tcm_hook"], r0=b0) == w
                  for b0, w in ((0xC0, 0x00), (0xB5, 0x0D), (0xB3, 0x11), (0x58, 0x82)))

    uc, rec = make_main_uc()
    uc.mem_write(mc["proto_ram"], b"\xFF")
    uc.mem_write(spec.ui_busy_ram, b"\x00" * 16)
    uc.mem_write(mc["a0_async_flag_ram"], b"\x00")
    call_m(uc, mlo["build_brand_ttl_page"], r0=0x2002F000)
    norm_v = uc.mem_read(mc["proto_ram"], 1)[0]
    btn_bk, btn_g, btn_n, lbl_s = struct.unpack("<IIII", uc.mem_read(BTTL_STATE_RAM, 16))
    uc.mem_write(0x20001148, b"\x55" * 20)  # lv_indev_data_t 覆写抗回归测试
    ev_p = 0x20035000
    uc.mem_write(ev_p, struct.pack("<IIBB", 0, btn_n, 4, 0))
    call_m(uc, mlo["bttl_page_cb"], r0=ev_p)
    v1, a0_1, s1 = uc.mem_read(mc["proto_ram"], 1)[0], uc.mem_read(mc["a0_async_flag_ram"], 1)[0], rec["save"]
    uc.mem_write(ev_p, struct.pack("<IIBB", 0, btn_g, 4, 0))
    call_m(uc, mlo["bttl_page_cb"], r0=ev_p)
    v0, s2 = uc.mem_read(mc["proto_ram"], 1)[0], rec["save"]

    # 真实 LVGL 查字零豆腐块
    uc_f, _ = make_main_uc()
    dsc_buf = 0x20036000
    all_cn = ttl_labels.TX_CN + ttl_labels.STANDARD_CN + bcfg["ui_cn"]
    miss = []
    for ch in sorted({c for c in all_cn if ord(c) > 127}):
        uc_f.mem_write(dsc_buf, b"\x00" * 32)
        if not call_m(uc_f, spec.lv_font_get_glyph_dsc_api, r0=BTTL_FONT_BASE, r1=dsc_buf, r2=ord(ch), r3=0):
            miss.append(ch)

    ok_all = (ok_pre and tcm_ok and norm_v == 0 and v1 == 1 and a0_1 == 1 and s1 == 1
              and v0 == 0 and s2 == 2 and btn_bk != 0 and lbl_s != 0 and len(miss) == 0)
    results.append((ok_all,
                    "[主控 M4 %s] 预闪=%s 线性TCM(1/8192)=%s Page %d AMOLED 切换(0x2005FC00/A0=%d) 零缺字=%r"
                    % (brand.upper(), ok_pre, tcm_ok, ttl_page_id, a0_1, miss)))
    return results
