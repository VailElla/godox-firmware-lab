# -*- coding: utf-8 -*-
"""Godox X3 Pro 全 5 款家族（STM32U5x9 Cortex-M33 主控 + STM32F0 热靴子 MCU）多品牌可扩展原版 TTL 协议引擎。

架构与内存布局（严格零碰撞，与 keypatch 0x081C0000..0x081CFFFF、x3pro_led_prog 0x081D0000..0x081E7FFF、
Shadow Flash 环形存储区 0x081EC000..0x081F3FFF 均 0 字节重叠）：
- 主控代码洞：`0x081E8000..0x081EBFFF`（16 KiB，全 5 款 C/S/N/F/O 均实测全 `0xFF`），魔数头 `b"XT\\x01\\xBA"` + 4B 品牌码；
- 热靴内嵌镜像：`0x081F4000+`（主控开机校验和自动 IAP 刷写 STM32F0 热靴子 MCU）；
- 掉电持久化字节：`TTL_PROTO_RAM = 0x20000E11`（`SHADOW_RAM + 0xD9`，0=Godox原版，1=品牌原版，随原版 224B 环形区掉电保存）；
- 易失运行槽：
  - `TTL_A0_PUSH_REQ_RAM = 0x200010A3`（1B，机内切换后异步热推 `0xA0` 至热靴，避免阻塞触摸回调）；
  - `TTL_ITEM_RAM = 0x20182400`（0x3E4 B，设置页独立第 16 项 `SetView_Item` 对象，紧邻 `PRESET_ITEM_RAM=0x20182000`）；
  - `TTL_TELEM_RAM = 0x20182800`（64 B，`0xBA` 帧遥测快照：`hdr/b4/mask/hss/raw/aux/fec/eff`）。

当前全 5 款机型均已完整启用双 MCU 原版 TTL 协议引擎（统一输出 8 units/EV `0xE0..0xE5` 与线性 1/1..1/8192 TCM）：
- **X3 Pro-C (`x3pro`, Canon E-TTL II, Proto `0x10`)**：热靴与 X3-C V1.38 0 字节差（复用 `x3c_canon_ttl` 124B 桩），25B `0xBA` + `0xB1` 预闪；
- **X3 Pro-S (`x3pros`, Sony ADI/P-TTL, Proto `0x20`)**：94B SPI/Delay 去重双洞热靴桩，22B `0xBA` + `0xB2` 预闪，根除 HSS 下溢 +3 EV 爆闪与 `cam_fec` 误判；
- **X3 Pro-N (`x3pron`, Nikon i-TTL, Proto `0x30`)**：94B 去重双洞热靴桩（`raw_base=0x20000028`, `sp+0x0C` 重试），21B `0xBA` + `0xB1` 顺序预闪，根除高 ISO 归零、HSS 8-bit 回绕、20% TCM 拉伸误差及 D/E 组强转 M；
- **X3 Pro-F (`x3prof`, Fuji TTL, Proto `0x40`)**：热靴与 X3-F V1.21 0 字节差，94B 去重双洞热靴桩，22B `0xBA` + `0xB2` 预闪，支持 gen0(8u/EV)/gen1(6u/EV) 并根除 `raw=0x1D->0x1E` 暗部 +0.8 EV 断层跳变；
- **X3 Pro-O (`x3proo`, OM 4/3 TTL, Proto `0x50`)**：94B 去重双洞热靴桩，20B `0xBA` + `0xB2` 预闪，原生 8u/EV 1:1 对齐并根除 HSS 下溢 +3 EV 爆闪与 8-bit `uxtb` 溢出黑片。
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import os
import struct
import sys
import zlib

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from families import ttl_labels, x3_ttl_glyphs  # noqa: E402
import x3c_canon_ttl  # noqa: E402
import x3pro_led_prog as _led_prog  # noqa: E402

# ===========================================================================
# 公共 Flash / SRAM 地址常量（全 5 款 X3Pro 均经 Capstone 0 引用验证）
# ===========================================================================
NTTL_INJ_BASE = 0x081E8000       # 16 KiB 主控原版 TTL 协议引擎专属代码洞（紧邻 led_prog 结束 0x081E8000）
NTTL_INJ_SIZE = 0x4000           # 0x081E8000..0x081EBFFF（严格 < 0x081EC000 Shadow Flash 保护区）
NTTL_MAGIC = b"XT\x01\xBA"       # 4B 自动探测魔数头（X3Pro Native TTL v1, 0xBA）

SHADOW_RAM = 0x20000D38          # 224 B (0xE0) Flash 环形区镜像（原版仅用到 +0xD8）
TTL_PROTO_RAM = 0x20000E11       # SHADOW_RAM + 0xD9 (1B): 0=标准原版, 1=精准线性协议（掉电持久化）
FORCE_SAVE_RAM = 0x2000067D      # 写 1 触发原版 save_shadow_to_flash
TTL_A0_PUSH_REQ_RAM = 0x200010A3 # 1B 易失标志：GUI tick 异步热推 0xA0 至热靴
TTL_ITEM_RAM = 0x20182400        # 0x3E4 B：SetView 独立第 16 项 SetView_Item 静态对象
TTL_TELEM_RAM = 0x20182800       # 64 B：0xBA 帧遥测快照（+00 hdr/+01 b4/+02 mask/+03 hss/+04..08 raw/+09..0D pre/+0E..12 fec/+13..17 eff）

# ===========================================================================
# Font[43] 预渲染校准 4bpp A4 协议字形（Noto Sans SC 36px，1:1 对齐原版基线/度量）
# 协议选项 7 字加标题 2 字：准/协/原/性/标/精/议/发/射（全 5 卡口共用，'T'/'L'/'版'/'线' 在全 5 款 X3Pro 原版 Font[43] 中均已存在）
# ===========================================================================
TTL_FONT43_GLYPHS_ZLIB_B64 = (
    "eNrlmUmOLDUQQO9S6154dvpfBbHwFAIJCRZMEuLuRHjO8VcDG4TV6srOep22wzHnN3+8fnl9EcxJ9fH67fWFPr7DD/Hx+vnH"
    "n/CCf7x+yPDz6wte+PQr3jEfr5++//315cV2w0vhGONMB3YzwFhgLIoETPR7nCk/r8HLyNjGALjrdyOfvGKQ8Wsig4YxM/Gx"
    "Xm8MaUVXWW+AYH9y8o3PyrUrnMIuq5MA9Gy82uA0WGLM4Dw6MyZxFdcE/q+n1TqOZNQ0DERTrzTTRCQRcF2gcSdt5xD4Tma4"
    "fC8YRHzmDVF3WmZ9IEDhI8I9gXMkHSFc7KXJjXbKDa3kjkApSkGncd5tGZoJX2a6XUeg85VPBIgIz89AzcpPBOmLSJW43gt+"
    "Ayw8ERvLgCrArnZr6snSTvjTOkBXLXwgAmnYPVHWmZ4I0ouqx3dEop3ITpx3q4GzsI35LomdFgUVtFa7wfWeYP7sD15/flTv"
    "w6WwO++j3vQ+WZi8WISQ28kGhIXVItaV/1cJcAftLL7PcmthC2AtYpcEiP63AmccDggeymc+E11jZZ0zsnizUis6EW4IVMny"
    "mc7ExrmhHbFcCe6lOuxW0/PBN/+agu/+e8qDvusrhLy5dCQSOXuUg6sEhoAWUypRrEpL+m3KXYw/47oQ5PsZt/RbVYJtOKOf"
    "BG4ffweyrepxgOF5tH0VAiSdKfAAw5Jt3d0gAvFgzCQMCDMIVf6H9sqh+Wdcd2ZueUayjJf7vkVMJOraOkGuO4yd6HKlWbXY"
    "eXIYwNpV2bs8ny0kCYvP4UfCsRmfyvVZk00e/xdZOhG0DzXudsmtRFZVIoIzjjJ39kBQxtCkI6tmiwOhKadw1S82a1l8V+IG"
    "dcupHpktjunbpgfDb6oHk/v8SbgnDyYZPAzS5/cI6+3NoL3IpjXdG8e23zn2hGmx8J6IO43YE6IMkBHEGCuhL3aU4fPEekrT"
    "7t4mzHvE3TqqXb1H3M2iv0pUy3siikcSRAgjlhFFhtXynlbqy9OeiL1tkkfnh+iEhg4j2bompIWhf6YTQS4xwVRbj22/lYDN"
    "Tw/gePP4zaYL4UfGUzx9apKN6zog1NlViwKgco8AjUi8zlqeJinzHTGwEeiPsywePHbPY47yqM8FSz47CKxAcEbKEDFWjBND"
    "QmHcyz3ZN2yN0kWEdkqyR5MMLs26aed9lOF6lz/JN/MnzyPs9covfvyzhOMYaPgTESV990QAVW2PszTZXhAJ3FazTaoir4ii"
    "0ZpiAvdHgjOfvEqAZxnshS1gqoIn5xWmwxg1MABfEIoIrFYcxluwAQO5MVgiYHliymDSoiUFFjEu4YN8zV736/D4l2exWWTN"
    "2vdEwrShEp7npoN7AoTKVWJRdOs5EIY1Aiv27YrwioV/Uz+waDiM7lPeJ6yocpwy1ebzevp/IfhlJwOg+s73CPRO0lwMaa7W"
    "cVPfIc7/ln9SbO0VXY33CcmOfQwPnyU4JgV7OSjz2XXc9MYW3T9mZ+8SWmgddAZtMKmQdzOt/bSbtYivEiYBF+SLz7oji0+B"
    "mAArEXlHSJRGRgPn0Tb9KitvfpJqQse2jMdhZvTfRt9ieLmUwIgZ/U/EprAW5BycCFeEwL+ULB07yeTGZOiE5dxXb0y+ussj"
    "SaxARCXA6+a1zEJQdOLtGRlzYLJK9LVp1TEROuFbppNRsTphWh5diRKrYm1UdiJQP0zOvcxeaCfAbLDuNqu4I6i7KONKxFEP"
    "VsKMnKoTsyqoRKLdidFzlWtFWAmw28hBh3xaNlcJW7qDRbK6Py3yGtGmTDc2vBK/tqieQcl0Z3OSuc0549YndP8k+bH7/a5/"
    "Egeb1pR/yn2P9Z8RmHTESkRp9EXOkRPTUAlMN/wVsWE2QgTaQaAmmcAftJosdKvOhMQzFugXJO/d8/NKIQmMulvJJ8Cc6gTS"
    "800EtFil8x0RpUBNRFvDU5f8tI5/RWKg5pzuwvsY+DohuZQe/YJUUnJOEtsPLka/99lPqqH3+jhHf+NRPekdIUrmn0Kxam2y"
    "FLKNLA106yNPSvYMWi0WkFjrHHGTYmn1o9e6JvDkEihOvuZqHeQnhS46plf5TcLjKkTzHMyB1hmF1EYuHSxQBubJXa0Dtq7r"
    "d/IASW8Kngi704+rdbADcSWPe6JL/UwItm3WovtP6pbo+UV/W3WepXbbfan0hn/SVm87/6Q//XZurc3XYewua0Qhnd8yjd4D"
    "6eCoJzYhTK+KVevmUY3rZo/UdFll2SJV6SaLWZ07uXRLeCq62ir89szAZvW/0XepdRpAtJ5mnnVzDZS+dStKdBWCnfMl2/qV"
    "ivqipXvSK/kZOcY92Z90su4832rkNqcTrowmAc/y7H/s+5Ctu6yX/qZVVwR3k4izqzK71aUbxEfHOJwJM65257kQnHaT1p0c"
    "iZJNtYzH3hH9TBK/IUrfWZulM3wkqiZknncSl7szAo9ly2bh1H8cRBbznew1UWv8Hu0OhOoySXDR5TSe86Fh+520njV6ga7H"
    "eakj5g7L211Hbz8xa8kUlNa3gDWf0fWdZiLbMSUOzNWSHGvGRBl2zXuyLjPxnqPXGSJ669Du4tqowZGbz1Glk1K0bfZ2Xels"
    "1MzNFkmQvxe7fnCUtOr5N6p7PFpHUMyyr47Xn9/+BTozOrQ="
)

_TTL_GLYPH_MAP: dict[int, dict] | None = None


def _get_all_ttl_glyphs() -> dict[int, dict]:
    global _TTL_GLYPH_MAP
    if _TTL_GLYPH_MAP is None:
        raw = zlib.decompress(base64.b64decode(TTL_FONT43_GLYPHS_ZLIB_B64))
        items = json.loads(raw.decode("ascii"))
        _TTL_GLYPH_MAP = {int(g["u"]): g for g in [*items, *x3_ttl_glyphs.TOUCHGFX]}
    return _TTL_GLYPH_MAP


def get_ttl_font43_glyphs(chars: str) -> list[dict]:
    """按需返回指定中文字符集的 Font[43] 4bpp A4 校准字形（自动去重并按码位排序）。"""
    gmap = _get_all_ttl_glyphs()
    out: list[dict] = []
    seen: set[int] = set()
    for ch in chars:
        u = ord(ch)
        if u in gmap and u not in seen:
            seen.add(u)
            out.append(dict(gmap[u]))
    out.sort(key=lambda g: g["u"])
    return out


# ===========================================================================
# 多品牌可扩展配置表（C/S/N/F/O 全 5 款主控钩子均经 Capstone 反汇编核实）
# ===========================================================================
@dataclass(frozen=True)
class HotshoePatchSpec:
    """内嵌 STM32F0 热靴子 MCU 补丁配置（主控开机校验和自动 IAP 更新）。"""
    hs_main_va_base: int         # 热靴二进制在主控固件中的 VA（例如 0x081F4000）
    hs_img_size: int             # 热靴应用二进制长度（字节）
    hs_sha256: str               # 热靴应用原始 SHA-256（安全校验）
    hs_flash_base: int           # STM32F0 应用基址（0x08002000）
    hs_hook_va: int              # 热靴原位钩子 VA
    hs_cave_va: int              # 热靴主代码洞 VA（canon_x3c_v1 或 dual_cave_94b cave1）
    hs_cave_size: int            # 热靴主代码洞总容量（字节）
    builder_name: str            # 热靴补丁构造器名（"canon_x3c_v1" 或 "dual_cave_94b"）
    # 以下字段仅用于 dual_cave_94b（Sony / Nikon / Fuji / OM 通用 94B SPI/Delay 去重双洞方案）
    b6_fn_va: int = 0
    mode_ram: int = 0
    raw_base_ram: int = 0
    epilog_va: int = 0
    hook_orig_hex: str = ""
    mode0_restore_op: str = ""   # ptr_add_imm_and_r1 / ldrb_add_imm / ldrb_sub_imm / ptr_add_imm_and_r5_sp
    mode0_restore_delta: int = 0
    mode0_restore_r1_imm: int = 0
    retry_kind: str = "reg_r7"   # reg_r7 / sp_0x0c
    epilog_releases_cs: bool = True
    spi0_va: int = 0
    spi1_va: int = 0
    dly0_va: int = 0
    dly1_va: int = 0
    cave2_va: int = 0
    cave2_size: int = 0
    offs: tuple[int, ...] = ()
    spi0_orig96_hex: str = ""    # 原版 spi0_va 起 96B（2B spi0 + 94B cave1），支持无原版镜像可逆还原
    dly0_orig2_hex: str = ""     # 原版 dly0_va 起 2B
    cave2_orig_hex: str = ""     # 原版 cave2_va 起 len(offs) B
    b6_noop_stubs: tuple[int, ...] = ()  # Unicorn 全函数实跑时需 stub 的 GPIO/timer 辅助函数


@dataclass(frozen=True)
class X3ProNativeTtlSpec:
    """X3Pro 单款机型的双 MCU 原版 TTL 协议规格表。"""
    device_id: str               # "x3pro" / "x3pros" / "x3pron" / "x3prof" / "x3proo"
    ver_id: str                  # "x3pro_c" / "x3pro_s" / "x3pro_n" / "x3pro_f" / "x3pro_o"
    brand_key: str               # "canon" / "sony" / "nikon" / "fuji" / "olympus"
    proto_id: int                # 0xE0 高 4 位品牌 ID：1=Canon, 2=Sony, 3=Nikon, 4=Fuji, 5=OM
    brand_tag: bytes             # 4B 魔数品牌码（b"CAN\x00" 等）
    brand_cn: str                # "Canon" / "Sony" / "Nikon" / "Fuji" / "奥巴"
    brand_proto_name: str        # "Canon原版 E-TTL II" 等
    # 机内设置菜单文案（TouchGFX Font[43] 中文 / Font[42]&Font[27] 英文）
    menu_cn: str                 # "TTL 发射"
    menu_en: str                 # "TTL TX"
    stock_cn: str                # "标准原版协议"
    stock_en: str                # "Standard"
    native_cn: str               # "精准线性协议"
    native_en: str               # "Linear"
    extra_cn_chars: str          # Font[43] 需补全的中文字符
    # 主控 0xD0 / 0xA0 同步
    d0_build_fn: int
    d0_strh_hook: int            # 4B `strh.w r1, [r4, #7]` (a4 f8 07 10)
    d0_buf_ram: int
    hs_master_tx_fn: int
    # 主控 SPI1 RX 帧头识别与分发
    spi_rx_fn: int
    spi_rx_hdr_hook: int         # 4B `subs r0, #0xa0; cmp r0, #0x40` (a0 38 40 28)
    spi_rx_len_epilog: int
    spi_rx_done_exit: int
    spi_slave_tx_fn: int
    ba_frame_len: int            # 0xBA 总帧长：25(C), 22(S), 21(N), 22(F), 20(O)
    preflash_cmd: int            # 热靴预闪命令：0xB1(C/N) 或 0xB2(S/F/O)
    disp_tbl: int
    disp_b1_slot: int
    disp_b1_orig: int            # 含 Thumb bit
    disp_b2_slot: int            # 0 表示不挂钩（C/N）；S/F/O 为 disp_tbl[0xB2-0xB0]
    disp_b2_orig: int            # 含 Thumb bit
    disp_ba_slot: int
    disp_ba_orig: int            # 含 Thumb bit
    # 主控 2.4G RF、延时、HSS 快门与 TCM
    send_prop_fn: int
    send_short_fn: int
    delay_us_tim_fn: int
    hotshoe_prearm_fn: int
    tcm_conv_fn: int
    tcm_orig4: bytes
    tcm_has_push_r4r5: bool
    tcm_brand_ram: int
    tcm_caller_fn: int
    # 主控核心 RAM 布局（注意 g_groups 步长为 10B，g_sys_cfg[+2] 0=0.3EV / 1=0.1EV）
    g_groups: int
    g_sys_cfg: int
    rx_idx_ram: int
    rx_buf_ram: int
    rx_flag1_ram: int            # SPI RX 状态辅助字节1 (0x20000EAF / 0x20000EB3)
    rx_flag2_ram: int            # SPI RX 状态辅助字节2 (0x20000ED0 / 0x20000ED4)
    tcm_en_base_ram: int         # tcm_caller 使能基址 (0x200010D4 / 0x200010DC, 读 +3)
    tcm_buf_ram: int
    glob_flags_ram: int
    gr_pend_ram: int
    rx_b6_flag_ram: int
    rx_hss_ram: int
    rx_b1_state_ram: int
    rx_b1_grp_ram: int
    prearm_flag_ram: int
    rf_mute_ram: int
    # 热靴子 MCU 补丁配置
    hs_spec: HotshoePatchSpec | None = None


_CANON_X3PRO_HS_SPEC = HotshoePatchSpec(
    hs_main_va_base=0x081F4000,
    hs_img_size=24092,
    hs_sha256="f42c0ce0aecfa23729415a39d61d86914afa8e1c865bf35e09af56841485f294",
    hs_flash_base=0x08002000,
    hs_hook_va=x3c_canon_ttl.HS_HOOK_VA,   # 0x08004C16
    hs_cave_va=x3c_canon_ttl.HS_CAVE_VA,   # 0x08007D9C
    hs_cave_size=x3c_canon_ttl.HS_CAVE_SIZE,  # 128 B
    builder_name="canon_x3c_v1",
    b6_fn_va=0x08004BC0,
    mode_ram=x3c_canon_ttl.HS_MODE_RAM,
)

_SONY_X3PROS_HS_SPEC = HotshoePatchSpec(
    hs_main_va_base=0x081F4000,
    hs_img_size=14940,
    hs_sha256="9fa17388e212a4fc5a83ff732342efcf2eb2898010a46247ae0410d2e8b2ba54",
    hs_flash_base=0x08002000,
    hs_hook_va=0x080046C0,
    hs_cave_va=0x0800431A,
    hs_cave_size=114,
    builder_name="dual_cave_94b",
    b6_fn_va=0x0800467C,
    mode_ram=0x20000034,
    raw_base_ram=0x20000034,
    epilog_va=0x08004788,
    hook_orig_hex="3e480121",
    mode0_restore_op="ptr_add_imm_and_r1",
    mode0_restore_delta=34,
    mode0_restore_r1_imm=1,
    retry_kind="reg_r7",
    epilog_releases_cs=True,
    spi0_va=0x08004318,
    spi1_va=0x0800438C,
    dly0_va=0x08004400,
    dly1_va=0x08004422,
    cave2_va=0x08004404,
    cave2_size=30,
    offs=(34, 16, 17, 18, 19, 20, 29, 30, 31, 32, 33, 35, 36, 37, 38, 39, 45, 58, 60, 103),
    spi0_orig96_hex=(
        "f8b506460024012080f31088184f082508213846fef7acfc300604d520213846"
        "fef700fd03e020213846fef7a1fc7006060e00bf00bf00bf00bf08213846fef7"
        "f1fc6006040e10213846fef7e6fc002801d00120044300bf00bf00bf00bf6d1e"
    ),
    dly0_orig2_hex="0021",
    cave2_orig_hex="00bf" * 10,
    b6_noop_stubs=(0x080026C8, 0x08002D3C, 0x08005108, 0x08002C88),
)

_NIKON_X3PRON_HS_SPEC = HotshoePatchSpec(
    hs_main_va_base=0x081F4000,
    hs_img_size=22120,
    hs_sha256="d8589d1c730b3e3600e701cdb9c9f7a36c9f16d389dbc3a98e1edf899bb7d493",
    hs_flash_base=0x08002000,
    hs_hook_va=0x08004C1E,
    hs_cave_va=0x08004762,
    hs_cave_size=118,
    builder_name="dual_cave_94b",
    b6_fn_va=0x08004BD4,
    mode_ram=0x2000005E,
    raw_base_ram=0x20000028,
    epilog_va=0x08004CF8,
    hook_orig_hex="3a480078",
    mode0_restore_op="ldrb_sub_imm",
    mode0_restore_delta=54,
    mode0_restore_r1_imm=0,
    retry_kind="sp_0x0c",
    epilog_releases_cs=False,
    spi0_va=0x08004760,
    spi1_va=0x080047D8,
    dly0_va=0x08004850,
    dly1_va=0x08004872,
    cave2_va=0x08004854,
    cave2_size=30,
    offs=(119, 187, 133, 138, 84, 85, 86, 87, 88, 100, 101, 102, 103, 104, 120, 121, 122, 83, 0),
    spi0_orig96_hex=(
        "70b504460025012001f060fa08262ae008211848fef710fa80202040002804d0"
        "20211448fef787fa03e020211148fef703fa6006040e00bf00bf00bf00bf0821"
        "0c48fef778fa6806050e10210948fef768fa002801d00120054300bf00bf00bf"
    ),
    dly0_orig2_hex="0021",
    cave2_orig_hex=("00bf" * 9) + "00",
    b6_noop_stubs=(0x080024A8, 0x08002B98),
)

_FUJI_X3PROF_HS_SPEC = HotshoePatchSpec(
    hs_main_va_base=0x081F4000,
    hs_img_size=18964,
    hs_sha256="d98534a0488bb41fc50926619bf79d00ee9a81ecd7ca029590baa3cb2f64c90e",
    hs_flash_base=0x08002000,
    hs_hook_va=0x08004AC4,
    hs_cave_va=0x08004726,
    hs_cave_size=106,
    builder_name="dual_cave_94b",
    b6_fn_va=0x08004A80,
    mode_ram=0x20000030,
    raw_base_ram=0x20000030,
    epilog_va=0x08004B8E,
    hook_orig_hex="3e480021",
    mode0_restore_op="ptr_add_imm_and_r1",
    mode0_restore_delta=38,
    mode0_restore_r1_imm=0,
    retry_kind="reg_r7",
    epilog_releases_cs=True,
    spi0_va=0x08004724,
    spi1_va=0x08004790,
    dly0_va=0x08004804,
    dly1_va=0x08004826,
    cave2_va=0x08004808,
    cave2_size=30,
    offs=(38, 69, 62, 49, 64, 19, 20, 21, 22, 23, 32, 33, 34, 35, 36, 39, 40, 41, 42, 43),
    spi0_orig96_hex=(
        "f8b506460024012080f31088164f082508213846fef760f9300604d520213846"
        "fef7bef903e020213846fef755f97006060e00bf00bf00bf00bf08213846fef7"
        "aff96006040e10213846fef7a4f9002801d0012004436d1e2d062d0ed8d10020"
    ),
    dly0_orig2_hex="0021",
    cave2_orig_hex="00bf" * 10,
    b6_noop_stubs=(0x08002424, 0x08002AC4, 0x08005C92, 0x080029FC),
)

_OM_X3PROO_HS_SPEC = HotshoePatchSpec(
    hs_main_va_base=0x081F4000,
    hs_img_size=14476,
    hs_sha256="8848984d57a911bd1ef5cda97fb555bf3f4f2c6203b894881fc3cabf68927cd3",
    hs_flash_base=0x08002000,
    hs_hook_va=0x08003EB4,
    hs_cave_va=0x08003B0E,
    hs_cave_size=114,
    builder_name="dual_cave_94b",
    b6_fn_va=0x08003E70,
    mode_ram=0x20000028,
    raw_base_ram=0x20000028,
    epilog_va=0x08003F54,
    hook_orig_hex="34486d46",
    mode0_restore_op="ptr_add_imm_and_r5_sp",
    mode0_restore_delta=36,
    mode0_restore_r1_imm=0,
    retry_kind="reg_r7",
    epilog_releases_cs=True,
    spi0_va=0x08003B0C,
    spi1_va=0x08003B80,
    dly0_va=0x08003BF4,
    dly1_va=0x08003C16,
    cave2_va=0x08003BF8,
    cave2_size=30,
    offs=(36, 43, 81, 17, 18, 19, 20, 21, 30, 31, 32, 33, 34, 37, 38, 39, 40, 41),
    spi0_orig96_hex=(
        "f8b506460024012080f31088184f082508213846fef7ccff300604d520213846"
        "fff720f803e020213846fef7c1ff7006060e00bf00bf00bf00bf08213846fff7"
        "11f86006040e10213846fff706f8002801d00120044300bf00bf00bf00bf6d1e"
    ),
    dly0_orig2_hex="0021",
    cave2_orig_hex="00bf" * 9,
    b6_noop_stubs=(0x080024A0, 0x08002B70, 0x08004F32, 0x08002ABC),
)


X3PRO_NATIVE_TTL_SPECS: dict[str, X3ProNativeTtlSpec] = {
    "x3pro": X3ProNativeTtlSpec(
        device_id="x3pro",
        ver_id="x3pro_c",
        brand_key="canon",
        proto_id=1,
        brand_tag=b"CAN\x00",
        brand_cn="Canon",
        brand_proto_name="精准线性 TTL (Canon卡口)",
        menu_cn=ttl_labels.TX_CN,
        menu_en=ttl_labels.TX_EN,
        stock_cn=ttl_labels.STANDARD_CN,
        stock_en=ttl_labels.STANDARD_EN,
        native_cn=ttl_labels.LINEAR_CN,
        native_en=ttl_labels.LINEAR_EN,
        extra_cn_chars="准协原性标精议发射",
        d0_build_fn=0x08025DE4,
        d0_strh_hook=0x08025E46,
        d0_buf_ram=0x20000E20,
        hs_master_tx_fn=0x080255E8,
        spi_rx_fn=0x08025F84,
        spi_rx_hdr_hook=0x08025FB0,
        spi_rx_len_epilog=0x08026244,
        spi_rx_done_exit=0x08026096,
        spi_slave_tx_fn=0x0802FFB8,
        ba_frame_len=25,
        preflash_cmd=0xB1,
        disp_tbl=0x08026170,
        disp_b1_slot=0x08026174,
        disp_b1_orig=0x0802662B,
        disp_b2_slot=0,
        disp_b2_orig=0,
        disp_ba_slot=0x08026198,
        disp_ba_orig=0x08026097,
        send_prop_fn=0x0802CADC,
        send_short_fn=0x0802CAC0,
        delay_us_tim_fn=0x0802B5AC,
        hotshoe_prearm_fn=0x0802FBB4,
        tcm_conv_fn=0x0802C75C,
        tcm_orig4=bytes.fromhex("30b4984b"),
        tcm_has_push_r4r5=True,
        tcm_brand_ram=0x20000097,
        tcm_caller_fn=0x0802CA84,
        g_groups=0x20001644,
        g_sys_cfg=0x20001744,
        rx_idx_ram=0x20000EB2,
        rx_buf_ram=0x20000EB4,
        rx_flag1_ram=0x20000EAF,
        rx_flag2_ram=0x20000ED0,
        tcm_en_base_ram=0x200010D4,
        tcm_buf_ram=0x20000064,
        glob_flags_ram=0x20001108,
        gr_pend_ram=0x200018B1,
        rx_b6_flag_ram=0x20000E1C,
        rx_hss_ram=0x20000E1E,
        rx_b1_state_ram=0x20000084,
        rx_b1_grp_ram=0x20000E90,
        prearm_flag_ram=0x20001966,
        rf_mute_ram=0x20001998,
        hs_spec=_CANON_X3PRO_HS_SPEC,
    ),
    "x3pros": X3ProNativeTtlSpec(
        device_id="x3pros",
        ver_id="x3pro_s",
        brand_key="sony",
        proto_id=2,
        brand_tag=b"SON\x00",
        brand_cn="Sony",
        brand_proto_name="精准线性 TTL (Sony卡口)",
        menu_cn=ttl_labels.TX_CN,
        menu_en=ttl_labels.TX_EN,
        stock_cn=ttl_labels.STANDARD_CN,
        stock_en=ttl_labels.STANDARD_EN,
        native_cn=ttl_labels.LINEAR_CN,
        native_en=ttl_labels.LINEAR_EN,
        extra_cn_chars="准协原性标精议发射",
        d0_build_fn=0x08025DB8,
        d0_strh_hook=0x08025E1A,
        d0_buf_ram=0x20000E20,
        hs_master_tx_fn=0x080255A4,
        spi_rx_fn=0x08025F30,
        spi_rx_hdr_hook=0x08025F5C,
        spi_rx_len_epilog=0x080261F0,
        spi_rx_done_exit=0x08026042,
        spi_slave_tx_fn=0x08030018,
        ba_frame_len=22,
        preflash_cmd=0xB2,
        disp_tbl=0x0802611C,
        disp_b1_slot=0x08026120,
        disp_b1_orig=0x080265D7,
        disp_b2_slot=0x08026124,
        disp_b2_orig=0x08026525,
        disp_ba_slot=0x08026144,
        disp_ba_orig=0x08026043,
        send_prop_fn=0x0802CB5C,
        send_short_fn=0x0802CB40,
        delay_us_tim_fn=0x0802B648,
        hotshoe_prearm_fn=0x0802FC14,
        tcm_conv_fn=0x0802C7C0,
        tcm_orig4=bytes.fromhex("984b1b78"),
        tcm_has_push_r4r5=False,
        tcm_brand_ram=0x20000097,
        tcm_caller_fn=0x0802CB04,
        g_groups=0x20001644,
        g_sys_cfg=0x20001744,
        rx_idx_ram=0x20000EB2,
        rx_buf_ram=0x20000EB4,
        rx_flag1_ram=0x20000EAF,
        rx_flag2_ram=0x20000ED0,
        tcm_en_base_ram=0x200010D4,
        tcm_buf_ram=0x20000064,
        glob_flags_ram=0x20001108,
        gr_pend_ram=0x200018B1,
        rx_b6_flag_ram=0x20000E1C,
        rx_hss_ram=0x20000E1E,
        rx_b1_state_ram=0x20000084,
        rx_b1_grp_ram=0x20000E90,
        prearm_flag_ram=0x20001966,
        rf_mute_ram=0x20001998,
        hs_spec=_SONY_X3PROS_HS_SPEC,
    ),
    "x3pron": X3ProNativeTtlSpec(
        device_id="x3pron",
        ver_id="x3pro_n",
        brand_key="nikon",
        proto_id=3,
        brand_tag=b"NIK\x00",
        brand_cn="Nikon",
        brand_proto_name="精准线性 TTL (Nikon卡口)",
        menu_cn=ttl_labels.TX_CN,
        menu_en=ttl_labels.TX_EN,
        stock_cn=ttl_labels.STANDARD_CN,
        stock_en=ttl_labels.STANDARD_EN,
        native_cn=ttl_labels.LINEAR_CN,
        native_en=ttl_labels.LINEAR_EN,
        extra_cn_chars="准协原性标精议发射",
        d0_build_fn=0x08025DCC,
        d0_strh_hook=0x08025E2E,
        d0_buf_ram=0x20000E20,
        hs_master_tx_fn=0x080255B8,
        spi_rx_fn=0x08025F44,
        spi_rx_hdr_hook=0x08025F70,
        spi_rx_len_epilog=0x08026204,
        spi_rx_done_exit=0x08026056,
        spi_slave_tx_fn=0x0802FF98,
        ba_frame_len=21,
        preflash_cmd=0xB1,
        disp_tbl=0x08026130,
        disp_b1_slot=0x08026134,
        disp_b1_orig=0x080265DB,
        disp_b2_slot=0,
        disp_b2_orig=0,
        disp_ba_slot=0x08026158,
        disp_ba_orig=0x08026057,
        send_prop_fn=0x0802CA94,
        send_short_fn=0x0802CA78,
        delay_us_tim_fn=0x0802B57C,
        hotshoe_prearm_fn=0x0802FB90,
        tcm_conv_fn=0x0802C714,
        tcm_orig4=bytes.fromhex("924b1b78"),
        tcm_has_push_r4r5=False,
        tcm_brand_ram=0x20000097,
        tcm_caller_fn=0x0802CA3C,
        g_groups=0x20001644,
        g_sys_cfg=0x20001744,
        rx_idx_ram=0x20000EB2,
        rx_buf_ram=0x20000EB4,
        rx_flag1_ram=0x20000EAF,
        rx_flag2_ram=0x20000ED0,
        tcm_en_base_ram=0x200010D4,
        tcm_buf_ram=0x20000064,
        glob_flags_ram=0x20001108,
        gr_pend_ram=0x200018B1,
        rx_b6_flag_ram=0x20000E1C,
        rx_hss_ram=0x20000E1E,
        rx_b1_state_ram=0x20000084,
        rx_b1_grp_ram=0x20000E90,
        prearm_flag_ram=0x20001966,
        rf_mute_ram=0x20001998,
        hs_spec=_NIKON_X3PRON_HS_SPEC,
    ),
    "x3prof": X3ProNativeTtlSpec(
        device_id="x3prof",
        ver_id="x3pro_f",
        brand_key="fuji",
        proto_id=4,
        brand_tag=b"FUJ\x00",
        brand_cn="Fuji",
        brand_proto_name="精准线性 TTL (Fuji卡口)",
        menu_cn=ttl_labels.TX_CN,
        menu_en=ttl_labels.TX_EN,
        stock_cn=ttl_labels.STANDARD_CN,
        stock_en=ttl_labels.STANDARD_EN,
        native_cn=ttl_labels.LINEAR_CN,
        native_en=ttl_labels.LINEAR_EN,
        extra_cn_chars="准协原性标精议发射",
        d0_build_fn=0x08025DB0,
        d0_strh_hook=0x08025E12,
        d0_buf_ram=0x20000E20,
        hs_master_tx_fn=0x0802559C,
        spi_rx_fn=0x08025F28,
        spi_rx_hdr_hook=0x08025F54,
        spi_rx_len_epilog=0x080261E8,
        spi_rx_done_exit=0x0802603A,
        spi_slave_tx_fn=0x0802FFB8,
        ba_frame_len=22,
        preflash_cmd=0xB2,
        disp_tbl=0x08026114,
        disp_b1_slot=0x08026118,
        disp_b1_orig=0x080265CF,
        disp_b2_slot=0x0802611C,
        disp_b2_orig=0x0802651D,
        disp_ba_slot=0x0802613C,
        disp_ba_orig=0x0802603B,
        send_prop_fn=0x0802CAF8,
        send_short_fn=0x0802CADC,
        delay_us_tim_fn=0x0802B624,
        hotshoe_prearm_fn=0x0802FBB0,
        tcm_conv_fn=0x0802C7A4,
        tcm_orig4=bytes.fromhex("934b1b78"),
        tcm_has_push_r4r5=False,
        tcm_brand_ram=0x20000097,
        tcm_caller_fn=0x0802CAA0,
        g_groups=0x20001644,
        g_sys_cfg=0x20001744,
        rx_idx_ram=0x20000EB2,
        rx_buf_ram=0x20000EB4,
        rx_flag1_ram=0x20000EAF,
        rx_flag2_ram=0x20000ED0,
        tcm_en_base_ram=0x200010D4,
        tcm_buf_ram=0x20000064,
        glob_flags_ram=0x20001108,
        gr_pend_ram=0x200018AE,
        rx_b6_flag_ram=0x20000E1C,
        rx_hss_ram=0x20000E1E,
        rx_b1_state_ram=0x20000084,
        rx_b1_grp_ram=0x20000E90,
        prearm_flag_ram=0x20001962,
        rf_mute_ram=0x20001990,
        hs_spec=_FUJI_X3PROF_HS_SPEC,
    ),
    "x3proo": X3ProNativeTtlSpec(
        device_id="x3proo",
        ver_id="x3pro_o",
        brand_key="olympus",
        proto_id=5,
        brand_tag=b"OLY\x00",
        brand_cn="奥巴",
        brand_proto_name="精准线性 TTL (M4/3卡口)",
        menu_cn=ttl_labels.TX_CN,
        menu_en=ttl_labels.TX_EN,
        stock_cn=ttl_labels.STANDARD_CN,
        stock_en=ttl_labels.STANDARD_EN,
        native_cn=ttl_labels.LINEAR_CN,
        native_en=ttl_labels.LINEAR_EN,
        extra_cn_chars="准协原性标精议发射",
        d0_build_fn=0x08025DD0,
        d0_strh_hook=0x08025E32,
        d0_buf_ram=0x20000E24,
        hs_master_tx_fn=0x080255BC,
        spi_rx_fn=0x08025F48,
        spi_rx_hdr_hook=0x08025F74,
        spi_rx_len_epilog=0x08026208,
        spi_rx_done_exit=0x0802605A,
        spi_slave_tx_fn=0x0802FF80,
        ba_frame_len=20,
        preflash_cmd=0xB2,
        disp_tbl=0x08026134,
        disp_b1_slot=0x08026138,
        disp_b1_orig=0x0802660B,
        disp_b2_slot=0x0802613C,
        disp_b2_orig=0x08026553,
        disp_ba_slot=0x0802615C,
        disp_ba_orig=0x0802605B,
        send_prop_fn=0x0802CAA0,
        send_short_fn=0x0802CA84,
        delay_us_tim_fn=0x0802B5CC,
        hotshoe_prearm_fn=0x0802FB78,
        tcm_conv_fn=0x0802C748,
        tcm_orig4=bytes.fromhex("944b1b78"),
        tcm_has_push_r4r5=False,
        tcm_brand_ram=0x20000097,
        tcm_caller_fn=0x0802CA48,
        g_groups=0x2000164C,
        g_sys_cfg=0x2000174C,
        rx_idx_ram=0x20000EB6,
        rx_buf_ram=0x20000EB8,
        rx_flag1_ram=0x20000EB3,
        rx_flag2_ram=0x20000ED4,
        tcm_en_base_ram=0x200010DC,
        tcm_buf_ram=0x20000064,
        glob_flags_ram=0x20001110,
        gr_pend_ram=0x200018B6,
        rx_b6_flag_ram=0x20000E1C,
        rx_hss_ram=0x20000E1E,
        rx_b1_state_ram=0x20000084,
        rx_b1_grp_ram=0x20000E94,
        prearm_flag_ram=0x2000196A,
        rf_mute_ram=0x20001998,
        hs_spec=_OM_X3PROO_HS_SPEC,
    ),
}

_VER_ID_TO_DEV_ID = {s.ver_id: s.device_id for s in X3PRO_NATIVE_TTL_SPECS.values()}


def get_spec(device_or_ver_id: str) -> X3ProNativeTtlSpec | None:
    key = _VER_ID_TO_DEV_ID.get(device_or_ver_id, device_or_ver_id)
    return X3PRO_NATIVE_TTL_SPECS.get(key)


def is_enabled_device(device_or_ver_id: str) -> bool:
    """仅当主控规格与热靴规格均完整就绪时返回 True。"""
    sp = get_spec(device_or_ver_id)
    return sp is not None and sp.hs_spec is not None


def make_native_ttl_option(device_or_ver_id: str) -> dict:
    """构造符合 keypatch/INTERFACE.md 规范的 native_ttl 布尔选项字典（严格 0 Emoji）。"""
    sp = get_spec(device_or_ver_id)
    proto = sp.brand_proto_name if sp is not None else "原版 TTL"
    return {
        "id": "native_ttl",
        "type": "bool",
        "default": True,
        "label": "多品牌原版 TTL 协议引擎（%s，机内实时切换）" % proto,
        "desc": (
            "开启（默认）：在 0x081E8000 注入双 MCU 原版 TTL 协议引擎并同步修补内嵌热靴子 MCU 镜像（开机自动更新热靴）；"
            "设置页新增独立第 16 项「TTL 发射 / TTL TX」（支持触屏与旋钮），可实时切换「标准原版协议 / %s」（掉电持久化并异步热推 0xA0）；"
            "原版模式下彻底消除相机机身偏置、支持 32-bit 饱和防爆闪/黑屏、cam_fec 防双重补偿、HSS 预闪零越界及 1/1..1/8192 无损线性 TCM；"
            "搭配未改机灯具请选择标准原版协议；关闭：不注入原版 TTL 引擎与热靴补丁" % (sp.native_cn if sp else "原版协议")
        ),
        "risk": "low",
        "filename_tag": {False: "nonttl"},
    }


# ===========================================================================
# 轻量 Thumb-2 汇编器（纯标准库，面向 STM32U5x9 Cortex-M33）
# ===========================================================================
_COND = {
    "beq": 0xD000,
    "bne": 0xD100,
    "bcs": 0xD200,
    "bhs": 0xD200,
    "bcc": 0xD300,
    "blo": 0xD300,
    "bhi": 0xD800,
    "bls": 0xD900,
    "bge": 0xDA00,
    "blt": 0xDB00,
    "bgt": 0xDC00,
    "ble": 0xDD00,
}

_COND_INV = {
    "beq": "bne",
    "bne": "beq",
    "blo": "bhs",
    "bhs": "blo",
    "bhi": "bls",
    "bls": "bhi",
    "blt": "bge",
    "bge": "blt",
    "ble": "bgt",
    "bgt": "ble",
}


def _h(v: int) -> bytes:
    return struct.pack("<H", v & 0xFFFF)


class _TtlAsm:
    def __init__(self, base: int) -> None:
        self.base = base
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self.fix: list[tuple] = []
        self._auto_id = 0

    def here(self) -> int:
        return self.base + len(self.buf)

    def label(self, name: str) -> None:
        if name in self.labels:
            raise ValueError("重复标签 %s" % name)
        self.labels[name] = self.here()

    def align4(self, pad: int = 0xFF) -> None:
        while len(self.buf) % 4:
            self.buf.append(pad)

    def emit(self, raw: bytes) -> None:
        self.buf += raw

    def nop(self) -> None:
        self.emit(b"\x00\xbf")

    def movs(self, rd: int, imm8: int) -> None:
        assert 0 <= rd <= 7 and 0 <= imm8 <= 0xFF
        self.emit(_h(0x2000 | (rd << 8) | imm8))

    def mov(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 15 and 0 <= rm <= 15
        self.emit(_h(0x4600 | ((rd & 8) << 4) | (rm << 3) | (rd & 7)))

    def movw(self, rd: int, imm16: int) -> None:
        imm4 = (imm16 >> 12) & 0xF
        i = (imm16 >> 11) & 1
        imm3 = (imm16 >> 8) & 7
        imm8 = imm16 & 0xFF
        self.emit(struct.pack("<HH", 0xF240 | (i << 10) | imm4,
                              (imm3 << 12) | ((rd & 0xF) << 8) | imm8))

    def movt(self, rd: int, imm16: int) -> None:
        imm4 = (imm16 >> 12) & 0xF
        i = (imm16 >> 11) & 1
        imm3 = (imm16 >> 8) & 7
        imm8 = imm16 & 0xFF
        self.emit(struct.pack("<HH", 0xF2C0 | (i << 10) | imm4,
                              (imm3 << 12) | ((rd & 0xF) << 8) | imm8))

    def mov_addr(self, rd: int, addr: int) -> None:
        self.movw(rd, addr & 0xFFFF)
        self.movt(rd, (addr >> 16) & 0xFFFF)

    def mov_label(self, rd: int, target: str) -> None:
        """通过 8B movw+movt 加载任意标签绝对地址（零对齐限制、支持 16 KiB 全域）。"""
        off = len(self.buf)
        self.emit(b"\x00" * 8)
        self.fix.append(("addr32", off, (rd, target)))

    def cmp_imm(self, rn: int, imm8: int) -> None:
        assert 0 <= rn <= 7 and 0 <= imm8 <= 0xFF
        self.emit(_h(0x2800 | (rn << 8) | imm8))

    def cmp_reg(self, rn: int, rm: int) -> None:
        assert 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x4280 | (rm << 3) | rn))

    def adds_imm3(self, rd: int, rn: int, imm3: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= imm3 <= 7
        self.emit(_h(0x1C00 | (imm3 << 6) | (rn << 3) | rd))

    def adds_imm8(self, rdn: int, imm8: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
        self.emit(_h(0x3000 | (rdn << 8) | imm8))

    def subs_imm3(self, rd: int, rn: int, imm3: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= imm3 <= 7
        self.emit(_h(0x1E00 | (imm3 << 6) | (rn << 3) | rd))

    def subs_imm8(self, rdn: int, imm8: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= imm8 <= 0xFF
        self.emit(_h(0x3800 | (rdn << 8) | imm8))

    def adds_reg(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x1800 | (rm << 6) | (rn << 3) | rd))

    def subs_reg(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x1A00 | (rm << 6) | (rn << 3) | rd))

    def muls(self, rdm: int, rn: int) -> None:
        assert 0 <= rdm <= 7 and 0 <= rn <= 7
        self.emit(_h(0x4340 | (rn << 3) | rdm))

    def mul10(self, rd: int, rn: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7
        self.emit(struct.pack("<HH", 0xEB00 | rn, 0x0080 | (rd << 8) | rn))
        self.emit(_h(0x0040 | (rd << 3) | rd))

    def udiv(self, rd: int, rn: int, rm: int) -> None:
        self.emit(struct.pack("<HH", 0xFBB0 | (rn & 0xF),
                              0xF0F0 | ((rd & 0xF) << 8) | (rm & 0xF)))

    def sdiv(self, rd: int, rn: int, rm: int) -> None:
        self.emit(struct.pack("<HH", 0xFB90 | (rn & 0xF),
                              0xF0F0 | ((rd & 0xF) << 8) | (rm & 0xF)))

    def rsbs_zero(self, rd: int, rn: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7
        self.emit(_h(0x4240 | (rn << 3) | rd))

    def asrs_imm(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 1 <= imm5 <= 31
        self.emit(_h(0x1000 | (imm5 << 6) | (rm << 3) | rd))

    def ands(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x4000 | (rm << 3) | rdn))

    def orrs(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x4300 | (rm << 3) | rdn))

    def and_imm(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= imm8 <= 0xFF
        self.emit(struct.pack("<HH", 0xF000 | rn, (rd << 8) | imm8))

    def orr_imm(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= imm8 <= 0xFF
        self.emit(struct.pack("<HH", 0xF040 | rn, (rd << 8) | imm8))

    def lsls_imm(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 0 <= imm5 <= 31
        self.emit(_h(0x0000 | (imm5 << 6) | (rm << 3) | rd))

    def lsrs_imm(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 1 <= imm5 <= 31
        self.emit(_h(0x0800 | (imm5 << 6) | (rm << 3) | rd))

    def lsls_reg(self, rdn: int, rm: int) -> None:
        assert 0 <= rdn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x4080 | (rm << 3) | rdn))

    def uxtb(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.emit(_h(0xB2C0 | (rm << 3) | rd))

    def sxtb(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.emit(_h(0xB240 | (rm << 3) | rd))

    def ldrb(self, rt: int, rn: int, imm5: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
        self.emit(_h(0x7800 | (imm5 << 6) | (rn << 3) | rt))

    def strb(self, rt: int, rn: int, imm5: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31
        self.emit(_h(0x7000 | (imm5 << 6) | (rn << 3) | rt))

    def ldrb_reg(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x5C00 | (rm << 6) | (rn << 3) | rt))

    def strb_reg(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.emit(_h(0x5400 | (rm << 6) | (rn << 3) | rt))

    def strh(self, rt: int, rn: int, imm: int = 0) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm <= 62 and imm % 2 == 0
        self.emit(_h(0x8000 | ((imm // 2) << 6) | (rn << 3) | rt))

    def strh_w_imm12(self, rt: int, rn: int, imm12: int) -> None:
        assert 0 <= rt <= 12 and 0 <= rn <= 12 and 0 <= imm12 <= 0xFFF
        self.emit(struct.pack("<HH", 0xF8A0 | rn, (rt << 12) | imm12))

    def ldr_sp(self, rt: int, imm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= imm <= 1020 and imm % 4 == 0
        self.emit(_h(0x9800 | (rt << 8) | (imm // 4)))

    def str_sp(self, rt: int, imm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= imm <= 1020 and imm % 4 == 0
        self.emit(_h(0x9000 | (rt << 8) | (imm // 4)))

    def sub_sp(self, imm: int) -> None:
        assert 0 <= imm <= 0x1FC and imm % 4 == 0
        self.emit(_h(0xB080 | (imm // 4)))

    def add_sp(self, imm: int) -> None:
        assert 0 <= imm <= 0x1FC and imm % 4 == 0
        self.emit(_h(0xB000 | (imm // 4)))

    def push(self, low_regs: int, lr: bool = False) -> None:
        self.emit(_h(0xB400 | (0x100 if lr else 0) | (low_regs & 0xFF)))

    def pop(self, low_regs: int, pc: bool = False) -> None:
        self.emit(_h(0xBC00 | (0x100 if pc else 0) | (low_regs & 0xFF)))

    def bx_lr(self) -> None:
        self.emit(b"\x70\x47")

    def _cond(self, kind: str, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append((kind, off, target))

    def beq(self, t) -> None: self._cond("beq", t)
    def bne(self, t) -> None: self._cond("bne", t)
    def blo(self, t) -> None: self._cond("blo", t)
    def bhs(self, t) -> None: self._cond("bhs", t)
    def bhi(self, t) -> None: self._cond("bhi", t)
    def bls(self, t) -> None: self._cond("bls", t)
    def blt(self, t) -> None: self._cond("blt", t)
    def bge(self, t) -> None: self._cond("bge", t)
    def ble(self, t) -> None: self._cond("ble", t)
    def bgt(self, t) -> None: self._cond("bgt", t)

    def _cond_far(self, kind: str, target) -> None:
        self._auto_id += 1
        skip = "__cf_skip_%d" % self._auto_id
        self._cond(_COND_INV[kind], skip)
        self.b_w(target)
        self.label(skip)

    def beq_far(self, t) -> None: self._cond_far("beq", t)
    def bne_far(self, t) -> None: self._cond_far("bne", t)
    def blo_far(self, t) -> None: self._cond_far("blo", t)
    def bhs_far(self, t) -> None: self._cond_far("bhs", t)
    def bhi_far(self, t) -> None: self._cond_far("bhi", t)
    def bls_far(self, t) -> None: self._cond_far("bls", t)
    def blt_far(self, t) -> None: self._cond_far("blt", t)
    def bge_far(self, t) -> None: self._cond_far("bge", t)

    def b_w(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00\x00\x00")
        self.fix.append(("bw", off, target))

    def bl(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00\x00\x00")
        self.fix.append(("bl", off, target))

    def _resolve(self, target) -> int:
        if isinstance(target, str):
            if target not in self.labels:
                raise ValueError("未定义标签 %s" % target)
            return self.labels[target]
        return int(target)

    @staticmethod
    def _enc_bw_bl(off: int, is_bl: bool) -> bytes:
        if off % 2 or not (-(1 << 24) <= off < (1 << 24)):
            raise ValueError("分支越界或未对齐: %d" % off)
        s = 1 if off < 0 else 0
        imm = off & 0x1FFFFFF
        i1 = (imm >> 23) & 1
        i2 = (imm >> 22) & 1
        imm10 = (imm >> 12) & 0x3FF
        imm11 = (imm >> 1) & 0x7FF
        j1 = (1 - i1) ^ s
        j2 = (1 - i2) ^ s
        hw1 = 0xF000 | (s << 10) | imm10
        hw2 = (0xD000 if is_bl else 0x9000) | (j1 << 13) | (j2 << 11) | imm11
        return struct.pack("<HH", hw1, hw2)

    @staticmethod
    def _enc_movw_movt(rd: int, val: int) -> bytes:
        out = bytearray()
        for op, imm16 in ((0xF240, val & 0xFFFF), (0xF2C0, (val >> 16) & 0xFFFF)):
            imm4 = (imm16 >> 12) & 0xF
            i = (imm16 >> 11) & 1
            imm3 = (imm16 >> 8) & 7
            imm8 = imm16 & 0xFF
            out += struct.pack("<HH", op | (i << 10) | imm4,
                               (imm3 << 12) | ((rd & 0xF) << 8) | imm8)
        return bytes(out)

    def build(self) -> bytes:
        for kind, off, target in self.fix:
            addr = self.base + off
            if kind == "addr32":
                rd, lbl = target
                tgt = self._resolve(lbl)
                self.buf[off:off + 8] = self._enc_movw_movt(rd, tgt)
            elif kind in _COND:
                tgt = self._resolve(target)
                imm = tgt - (addr + 4)
                if imm % 2 or not (-256 <= imm <= 254):
                    raise ValueError("%s 越界: 0x%08X -> 0x%08X (%d)" % (kind, addr, tgt, imm))
                self.buf[off:off + 2] = _h(_COND[kind] | ((imm // 2) & 0xFF))
            elif kind in ("bw", "bl"):
                tgt = self._resolve(target)
                self.buf[off:off + 4] = self._enc_bw_bl(tgt - (addr + 4), is_bl=(kind == "bl"))
            else:
                raise ValueError("未知重定位类型 %s" % kind)
        return bytes(self.buf)


def _bw_bytes(src: int, dst: int) -> bytes:
    a = _TtlAsm(src)
    a.b_w(dst)
    return a.build()


def _bl_bytes(src: int, dst: int) -> bytes:
    a = _TtlAsm(src)
    a.bl(dst)
    return a.build()


# ===========================================================================
# 主控 STM32U5x9 原版 TTL 协议引擎代码生成（0x081E8000..0x081EBFFF）
# ===========================================================================
def build_main_native_ttl_injection(nspec: X3ProNativeTtlSpec) -> tuple[bytes, dict]:
    """在 0x081E8000 组装主控侧完整原版 TTL 协议引擎，返回 (code_bytes, layout_dict)。"""
    a = _TtlAsm(NTTL_INJ_BASE)

    # 0) 8B 固定标识头（魔数 + 4B 品牌标签）
    a.emit(NTTL_MAGIC)
    a.emit(nspec.brand_tag)

    # 1) 异步热推 0xA0 辅助函数 hlp_push_a0_async()
    #    调用原版 d0_build_fn 刷新 d0_buf[0..22]（已含 TTL_PROTO_MODE @ [7]），
    #    拼装 24B [0xA0, d0_buf[0..22]] 后调用原版 hs_master_tx_fn(sp, 24)（自动附加 0xA1 校验和发 25B）。
    a.label("hlp_push_a0_async")
    a.push(0x30, lr=True)            # push {r4, r5, lr} (12B)
    a.sub_sp(28)                     # +28B = 40B (8B 对齐)
    a.bl(nspec.d0_build_fn)
    a.mov(4, 13)                     # r4 = sp
    a.movs(0, 0xA0)
    a.strb(0, 4, 0)                  # frame[0] = 0xA0
    a.mov_addr(5, nspec.d0_buf_ram)
    a.movs(2, 0)
    a.label("a0_cp_lp")
    a.ldrb_reg(3, 5, 2)              # d0_buf[i]
    a.adds_imm3(2, 2, 1)
    a.strb_reg(3, 4, 2)              # frame[i+1] = d0_buf[i]
    a.cmp_imm(2, 23)
    a.blo("a0_cp_lp")
    a.mov(0, 13)                     # r0 = frame
    a.movs(1, 24)                    # r1 = 24
    a.bl(nspec.hs_master_tx_fn)
    a.add_sp(28)
    a.pop(0x30, pc=True)

    # 2) hook_sync_d0_mode（在 d0_strh_hook 处 4B `bl` 调入）
    #    原指令: strh.w r1, [r4, #7]（其中 r1 = 0x8100 -> buf[7]=0x00, buf[8]=0x81）
    #    严格保护除 r1 低位以外全部寄存器；仅当 TTL_PROTO_RAM == 1 时置 buf[7] = 1（0xFF 擦除态安全回落 0）。
    a.label("hook_sync_d0_mode")
    a.push(0x05)                     # push {r0, r2} (8B 对齐)
    a.mov_addr(0, TTL_PROTO_RAM)
    a.ldrb(2, 0, 0)
    a.cmp_imm(2, 1)
    a.bne("sd0_stock")
    a.orr_imm(1, 1, 1)               # r1 = 0x8101 (buf[7]=1 -> HS 0x2000011F=1, buf[8]=0x81 不变)
    a.label("sd0_stock")
    a.strh_w_imm12(1, 4, 7)          # 重建原版 strh.w r1, [r4, #7]
    a.pop(0x05)
    a.bx_lr()

    # 3) hook_spi_rx_hdr（在 spi_rx_hdr_hook 处 4B `b.w` 跳入）
    #    原 4B: `subs r0, #0xa0; cmp r0, #0x40`
    #    识别扩展帧头 0xBA -> rx_len=ba_frame_len (20..25), rx_csum=0xBB -> 跳 spi_rx_len_epilog；其余 100% 走原版 TBH！
    a.label("hook_spi_rx_hdr")
    a.cmp_imm(0, 0xBA)
    a.bne("hdr_orig")
    a.movs(0, nspec.ba_frame_len)    # 25(C)/22(S)/21(N)/22(F)/20(O)
    a.movs(5, 0xBB)                  # csum 初值 0xBB
    a.b_w(nspec.spi_rx_len_epilog)
    a.label("hdr_orig")
    a.subs_imm8(0, 0xA0)
    a.cmp_imm(0, 0x40)
    a.b_w(nspec.spi_rx_hdr_hook + 4)

    # 4) 共用发射+延时 helper: hlp_tx_delay(r0=grp, r1=key, r2=val)
    a.label("hlp_tx_delay")
    a.push(0x08, lr=True)            # push {r3, lr} (8B 对齐)
    a.bl(nspec.send_prop_fn)
    a.movs(0, 0xC8)                  # 200 us 硬件定时器延时
    a.bl(nspec.delay_us_tim_fn)
    a.pop(0x08, pc=True)

    # 4b) 有符号四舍五入除 3 & FEC(-6 u/EV) -> E5(8 u/EV) 换算 helper（Sony/Nikon/Fuji/OM 共用）
    #     hlp_div3_round(r0=i32 num) -> r0 = round_half_away_zero(num / 3)（仅破坏 r0/r1，严格保留 r2..r9）
    #     hlp_fec_to_e5(r0=u8 fec)   -> r0 = round(-4 * sx8(fec) / 3)
    if nspec.brand_key != "canon":
        a.label("hlp_div3_round")
        a.cmp_imm(0, 0)
        a.blt("div3_neg")
        a.adds_imm3(0, 0, 1)
        a.b_w("div3_go")
        a.label("div3_neg")
        a.subs_imm3(0, 0, 1)
        a.label("div3_go")
        a.movs(1, 3)
        a.sdiv(0, 0, 1)
        a.bx_lr()

        if nspec.brand_key in ("sony", "fuji", "olympus"):
            a.label("hlp_fec_to_e5")
            a.sxtb(0, 0)             # sx8(fec): -18(+3EV)..+18(-3EV)
            a.lsls_imm(0, 0, 2)      # * 4 (signed i32)
            a.rsbs_zero(0, 0)        # * -4
            a.b_w("hlp_div3_round")  # 尾调用 round(-4 * sx8(fec) / 3)

    # 5) hook_rx_b1（替换 disp_tbl[0xB1 - 0xB0] 槽位；入口 r4=rx_idx_ram, r5=rx_buf_ram）
    #    - TTL_PROTO_RAM != 1：零改动直跳原版 disp_b1_orig！
    #    - TTL_PROTO_RAM == 1：精准线性模式预闪（Canon/Nikon 顺序预闪，剥离 bit7 HSS 标志防数组越界，
    #      10B 步长扫描 g_groups[0..4]，发射 0xE0(proto_id<<4) / 0xE1 / 0xE5 + 0xB4=3）。
    proto_hi = (nspec.proto_id & 0x0F) << 4
    a.label("hook_rx_b1")
    a.mov_addr(0, TTL_PROTO_RAM)
    a.ldrb(0, 0, 0)
    a.cmp_imm(0, 1)
    a.beq("b1_native")
    a.b_w(nspec.disp_b1_orig & ~1)

    a.label("b1_native")
    a.mov_addr(0, nspec.rx_b1_state_ram)
    a.movs(1, 1)
    a.strb(1, 0, 0)
    a.ldrb(0, 5, 1)
    a.lsrs_imm(7, 0, 7)              # r7 = is_hss_pre (0/1)
    a.and_imm(6, 0, 0x7F)            # r6 = grp (0x50 或 0x0A..0x0E)

    # 扫描 g_groups[0..4]（X3Pro 步长 = 10 B）：mode==1 && (flags>>6)==3 -> active_ttl_mask (r3)
    a.mov_addr(1, nspec.g_groups)
    a.movs(3, 0)
    a.movs(2, 0)
    a.label("b1_scan")
    a.ldrb(0, 1, 0)
    a.cmp_imm(0, 1)
    a.bne("b1_scan_nx")
    a.ldrb(0, 1, 3)
    a.lsrs_imm(0, 0, 6)
    a.cmp_imm(0, 3)
    a.bne("b1_scan_nx")
    a.movs(0, 1)
    a.lsls_reg(0, 2)
    a.orrs(3, 0)
    a.label("b1_scan_nx")
    a.adds_imm8(1, 10)
    a.adds_imm3(2, 2, 1)
    a.cmp_imm(2, 5)
    a.blo("b1_scan")

    a.cmp_imm(6, 0x50)
    a.beq("b1_is_all")
    a.cmp_imm(6, 0x0A)
    a.blo_far("b1_done")
    a.cmp_imm(6, 0x0E)
    a.bhi_far("b1_done")
    a.mov(2, 6)
    a.subs_imm8(2, 0x0A)
    a.movs(0, 1)
    a.lsls_reg(0, 2)
    a.ands(0, 3)
    a.cmp_imm(0, 0)
    a.beq_far("b1_done")
    a.orr_imm(0, 0, 0x20)
    a.mov(8, 0)
    a.cmp_imm(7, 0)
    a.bne("b1_code_hss")
    a.mov_label(0, "b1_code_tbl")
    a.ldrb_reg(0, 0, 2)
    a.mov(9, 0)
    a.b_w("b1_emit")

    a.label("b1_is_all")
    a.cmp_imm(3, 0)
    a.beq_far("b1_done")
    a.mov(8, 3)
    a.cmp_imm(7, 0)
    a.bne("b1_code_hss")
    a.movs(0, 0x23)
    a.mov(9, 0)
    a.b_w("b1_emit")

    a.label("b1_code_hss")
    a.movs(0, 0x05)
    a.mov(9, 0)

    a.label("b1_emit")
    # 1) 0xE0: proto_hi | (is_gr << 1) | is_hss_pre
    a.mov_addr(0, nspec.glob_flags_ram)
    a.ldrb(0, 0, 0)
    a.lsrs_imm(0, 0, 7)
    a.lsls_imm(0, 0, 1)
    a.movs(2, proto_hi)
    a.orrs(2, 0)
    a.orrs(2, 7)
    a.movs(0, 0x50)
    a.movs(1, 0xE0)
    a.bl("hlp_tx_delay")
    # 2) 0xE1: b4_pre (r9)
    a.movs(0, 0x50)
    a.movs(1, 0xE1)
    a.mov(2, 9)
    a.bl("hlp_tx_delay")
    # 3) 0xE5: pre_mask (r8)
    a.movs(0, 0x50)
    a.movs(1, 0xE5)
    a.mov(2, 8)
    a.bl("hlp_tx_delay")
    # 4) 0xB4 = 3 触发预闪同步臂 + 记录 rx_b1_grp_ram = grp
    a.mov(0, 6)
    a.movs(1, 0xB4)
    a.movs(2, 3)
    a.bl(nspec.send_prop_fn)
    a.mov_addr(0, nspec.rx_b1_grp_ram)
    a.strb(6, 0, 0)

    a.label("b1_done")
    a.b_w(nspec.spi_rx_done_exit)

    # 5b) hook_rx_b2（仅 Sony / Fuji / OM 启用：热靴预闪命令为 0xB2 [0xB2, grp, pre_pwr, csum]）
    #     - TTL_PROTO_RAM != 1：零改动直跳原版 disp_b2_orig；
    #     - TTL_PROTO_RAM == 1：在保持 r4=rx_idx_ram / r5=rx_buf_ram 完整前提下，先发品牌原版预闪会话头
    #       0xE0(proto_hi | gr<<1) / 0xE1(b4_pre) / 0xE5(group=0x50, pre_mask)，再交还原版 disp_b2_orig
    #       执行精确预闪发包（0xB3=0 / 0xB1 / 0xC0 / 0xB9=pre_pwr / 0xB4=3），确保相机测光预闪能量 100% 准确！
    if nspec.disp_b2_slot != 0:
        a.label("hook_rx_b2")
        a.mov_addr(0, TTL_PROTO_RAM)
        a.ldrb(0, 0, 0)
        a.cmp_imm(0, 1)
        a.beq("b2_native")
        a.b_w(nspec.disp_b2_orig & ~1)

        a.label("b2_native")
        a.ldrb(0, 5, 1)
        a.and_imm(6, 0, 0x7F)        # r6 = grp (0x50 或 0x0A..0x0E)
        a.mov_addr(1, nspec.g_groups)
        a.movs(3, 0)                 # r3 = active_ttl_mask
        a.movs(2, 0)
        a.label("b2_scan")
        a.ldrb(0, 1, 0)
        a.cmp_imm(0, 1)
        a.bne("b2_scan_nx")
        a.ldrb(0, 1, 3)
        a.lsrs_imm(0, 0, 6)
        a.cmp_imm(0, 3)
        a.bne("b2_scan_nx")
        a.movs(0, 1)
        a.lsls_reg(0, 2)
        a.orrs(3, 0)
        a.label("b2_scan_nx")
        a.adds_imm8(1, 10)
        a.adds_imm3(2, 2, 1)
        a.cmp_imm(2, 5)
        a.blo("b2_scan")

        a.cmp_imm(6, 0x50)
        a.beq("b2_is_all")
        a.cmp_imm(6, 0x0A)
        a.blo_far("b2_tail_orig")
        a.cmp_imm(6, 0x0E)
        a.bhi_far("b2_tail_orig")
        a.mov(2, 6)
        a.subs_imm8(2, 0x0A)
        a.movs(0, 1)
        a.lsls_reg(0, 2)
        a.ands(0, 3)
        a.cmp_imm(0, 0)
        a.beq_far("b2_tail_orig")
        a.orr_imm(0, 0, 0x20)
        a.mov(8, 0)                  # r8 = pre_mask
        a.mov_label(0, "b1_code_tbl")
        a.ldrb_reg(0, 0, 2)
        a.mov(9, 0)                  # r9 = b4_pre
        a.b_w("b2_emit")

        a.label("b2_is_all")
        a.cmp_imm(3, 0)
        a.beq_far("b2_tail_orig")
        a.mov(8, 3)
        a.movs(0, 0x23)
        a.mov(9, 0)

        a.label("b2_emit")
        a.mov_addr(0, nspec.glob_flags_ram)
        a.ldrb(0, 0, 0)
        a.lsrs_imm(0, 0, 7)
        a.lsls_imm(0, 0, 1)
        a.movs(2, proto_hi)
        a.orrs(2, 0)
        a.movs(0, 0x50)
        a.movs(1, 0xE0)
        a.bl("hlp_tx_delay")
        a.movs(0, 0x50)
        a.movs(1, 0xE1)
        a.mov(2, 9)
        a.bl("hlp_tx_delay")
        a.movs(0, 0x50)
        a.movs(1, 0xE5)
        a.mov(2, 8)
        a.bl("hlp_tx_delay")

        a.label("b2_tail_orig")
        a.b_w(nspec.disp_b2_orig & ~1)

    # 6) hook_rx_ba（替换 disp_tbl[0xBA - 0xB0] 槽位；入口 r4=rx_idx_ram, r5=rx_buf_ram）
    #    多品牌原生 0xBA 遥测帧解析 + 32-bit 有符号饱和 eff_b0 (统一 8 u/EV, 0xC0=1/1, 0x80=1/256)
    #    + 2.4G 0xE0..0xE5 + HSS 快门 + 遥测快照 + TCM 缓冲
    a.label("hook_rx_ba")
    a.mov_addr(0, TTL_PROTO_RAM)
    a.ldrb(0, 0, 0)
    a.cmp_imm(0, 1)
    a.bne_far("ba_done_direct")

    # 维护原版主闪状态字节（同 0xB6 路径）
    a.mov_addr(0, nspec.rx_b6_flag_ram)
    a.movs(1, 1)
    a.strb(1, 0, 0)
    a.mov_addr(0, nspec.rx_b1_state_ram)
    a.movs(1, 0)
    a.strb(1, 0, 0)
    a.mov_addr(0, nspec.glob_flags_ram)
    a.ldrb(0, 0, 0)
    a.lsrs_imm(0, 0, 7)
    a.cmp_imm(0, 0)
    a.beq("ba_no_gr_pend")
    a.mov_addr(1, nspec.gr_pend_ram)
    a.movs(0, 1)
    a.strb(0, 1, 0)
    a.label("ba_no_gr_pend")

    # ---- 品牌差异化会话头解析 -> r6=is_hss (0/1), r7=cam_fec (0/1), r8=hdr, r9=b4_wire ----
    # 注意：全程严格保持 r4 = rx_idx_ram, r5 = rx_buf_ram！
    if nspec.brand_key == "canon":
        # Canon 25B: [1]=cam_fec, [2]=mode_sync, [3..7]=hs_grp, [8..12]=fec, [13]=b4_state, [14..18]=raw, [19..23]=pre_ref
        a.ldrb(7, 5, 1)
        a.ldrb(2, 5, 2)
        a.ldrb(3, 5, 13)
        a.movs(6, 0)
        a.cmp_imm(3, 0x1A)
        a.bne("ba_chk_2nd")
        a.movs(6, 1)
        a.movs(0, 0x11)
        a.mov(8, 0)
        a.movs(0, 0x25)
        a.mov(9, 0)
        a.b_w("ba_chk_gr")

        a.label("ba_chk_2nd")
        a.movs(0, 0x10)
        a.mov(8, 0)
        a.movs(0, 0x3D)
        a.mov(9, 0)
        a.cmp_imm(3, 0x2A)
        a.beq("ba_is_2nd")
        a.and_imm(0, 2, 0x18)
        a.cmp_imm(0, 0x08)
        a.bne("ba_chk_gr")
        a.label("ba_is_2nd")
        a.mov(0, 8)
        a.orr_imm(0, 0, 0x04)
        a.mov(8, 0)
        a.movs(0, 0x2D)
        a.mov(9, 0)

        a.label("ba_chk_gr")
        a.and_imm(0, 2, 0x03)
        a.cmp_imm(0, 2)
        a.bne("ba_chk_cfec")
        a.mov(0, 8)
        a.orr_imm(0, 0, 0x02)
        a.mov(8, 0)

        a.label("ba_chk_cfec")
        a.cmp_imm(7, 0)
        a.beq("ba_hdr_done")
        a.mov(0, 8)
        a.orr_imm(0, 0, 0x08)
        a.mov(8, 0)

    elif nspec.brand_key == "sony":
        # Sony 22B: [1]=sync, [2..6]=grp0..4, [7..11]=fec0..4, [12..16]=raw0..4, [17]=hss_aux, [18]=cam_fec_flag, [19]=aux_70, [20]=mi_rx9
        # HSS 判定（与 0x080046C4..0x0800470C 完全一致）：
        #   sync==0x1A || (sync==0x08 && hss_aux==1 && (aux_70==1 || (aux_70==0 && mi_rx9!=0x3C)))
        a.movs(6, 0)                 # r6 = is_hss = 0
        a.ldrb(2, 5, 1)              # r2 = sync
        a.cmp_imm(2, 0x1A)
        a.beq("son_is_hss")
        a.cmp_imm(2, 0x08)
        a.bne("son_hss_done")
        a.ldrb(0, 5, 17)             # hss_aux
        a.cmp_imm(0, 1)
        a.bne("son_hss_done")
        a.ldrb(0, 5, 19)             # aux_70
        a.cmp_imm(0, 1)
        a.beq("son_is_hss")
        a.cmp_imm(0, 0)
        a.bne("son_hss_done")
        a.ldrb(0, 5, 20)             # mi_rx9
        a.cmp_imm(0, 0x3C)
        a.beq("son_hss_done")
        a.label("son_is_hss")
        a.movs(6, 1)
        a.label("son_hss_done")
        # cam_fec_applied = (cam_fec_flag == 2)（实证 0x080022F6: cmp r3, #2; beq skip_fec）
        a.movs(7, 0)
        a.ldrb(0, 5, 18)
        a.cmp_imm(0, 2)
        a.bne("son_cf_done")
        a.movs(7, 1)
        a.label("son_cf_done")

    elif nspec.brand_key == "nikon":
        # Nikon 21B: [1]=sync, [2]=is_hss_raw, [3]=iso, [4]=cam_fec, [5..9]=grp0..4, [10..14]=fec0..4,
        #            [15..17]=rawA/B/C, [18]=cam_flags, [19]=eshutter_fp_flag (0x20000028)
        # 实证 0x08004C22: eshutter_fp_flag == 1 时强制清零 is_hss！
        a.movs(6, 0)
        a.ldrb(0, 5, 19)             # eshutter_fp_flag
        a.cmp_imm(0, 1)
        a.beq("nik_hss_done")
        a.ldrb(0, 5, 2)              # is_hss_raw
        a.cmp_imm(0, 1)
        a.bne("nik_hss_done")
        a.movs(6, 1)
        a.label("nik_hss_done")
        # r7 = (cam_fec != 0) 仅作 0xE0 bit3 遥测标志（公式本身已显式包含 cam_fec）
        a.movs(7, 0)
        a.ldrb(0, 5, 4)
        a.cmp_imm(0, 0)
        a.beq("nik_cf_done")
        a.movs(7, 1)
        a.label("nik_cf_done")

    elif nspec.brand_key == "fuji":
        # Fuji (X / GFX / EF-X500) 22B: [1]=sync, [2]=proto_gen, [3]=cam_mode, [4]=fuji_fp_flag, [5]=fuji_fp_sub,
        #                               [6..10]=grp0..4, [11..15]=fec0..4, [16..20]=raw0..4
        a.movs(6, 0)
        a.ldrb(0, 5, 1)              # sync
        a.cmp_imm(0, 0x1A)
        a.beq("fuj_is_hss")
        a.cmp_imm(0, 0x08)
        a.bne("fuj_hss_done")
        a.ldrb(1, 5, 4)              # fuji_fp_flag (0x20000061)
        a.cmp_imm(1, 1)
        a.bne("fuj_hss_done")
        a.ldrb(1, 5, 5)              # fuji_fp_sub (0x20000070)
        a.cmp_imm(1, 1)
        a.bne("fuj_hss_done")
        a.label("fuj_is_hss")
        a.movs(6, 1)
        a.label("fuj_hss_done")
        # cam_fec_applied = (cam_mode == 2) || ((sync & 0x0F) != 0x0A)（防机身已代算 FEC 时双重补偿）
        a.movs(7, 0)
        a.ldrb(0, 5, 3)              # cam_mode
        a.cmp_imm(0, 2)
        a.beq("fuj_cf_on")
        a.ldrb(0, 5, 1)              # sync
        a.movs(1, 0x0F)
        a.ands(0, 1)
        a.cmp_imm(0, 0x0A)
        a.beq("fuj_cf_done")
        a.label("fuj_cf_on")
        a.movs(7, 1)
        a.label("fuj_cf_done")

    elif nspec.brand_key == "olympus":
        # Panasonic Lumix (M4/3 + L-Mount S) & OM/Olympus 20B:
        # [1]=sync, [2]=hss_param, [3]=pkt2_raw (bit7=is_hss), [4..8]=grp0..4, [9..13]=fec0..4, [14..18]=raw0..4
        a.movs(6, 0)
        a.ldrb(0, 5, 1)              # sync
        a.cmp_imm(0, 0x1A)
        a.beq("om_is_hss")
        a.ldrb(0, 5, 3)              # pkt2_raw
        a.lsrs_imm(0, 0, 7)
        a.cmp_imm(0, 0)
        a.beq("om_hss_done")
        a.label("om_is_hss")
        a.movs(6, 1)
        a.label("om_hss_done")
        # cam_fec_applied = ((sync & 0x0F) != 0x0A)（Panasonic/奥巴 0x08/0x18 机身代算 FEC 模式防双重补偿）
        a.movs(7, 0)
        a.ldrb(0, 5, 1)
        a.movs(1, 0x0F)
        a.ands(0, 1)
        a.cmp_imm(0, 0x0A)
        a.beq("om_cf_done")
        a.movs(7, 1)
        a.label("om_cf_done")

    # 非 Canon 统一组装 r8 = hdr = proto_hi | (cam_fec<<3) | (is_2nd<<2) | (is_gr<<1) | is_hss，r9 = b4_wire (0x25/0x2D/0x3D)
    if nspec.brand_key != "canon":
        a.movs(0, proto_hi)
        a.orrs(0, 6)                 # bit0 = is_hss
        a.lsls_imm(1, 7, 3)          # bit3 = cam_fec
        a.orrs(0, 1)
        a.mov_addr(2, nspec.glob_flags_ram)
        a.ldrb(2, 2, 0)
        a.lsrs_imm(2, 2, 7)
        a.lsls_imm(2, 2, 1)          # bit1 = is_gr
        a.orrs(0, 2)
        a.movs(3, 0x3D)
        a.cmp_imm(6, 0)
        a.beq("ba_chk_2nd")
        a.movs(3, 0x25)
        a.b_w("ba_wire_norm")
        a.label("ba_chk_2nd")
        a.ldrb(1, 5, 1)              # sync == 0x2A -> 后帘同步 (bit2 = 0x04, wire = 0x2D)
        a.cmp_imm(1, 0x2A)
        a.bne("ba_wire_norm")
        a.movs(1, 0x04)
        a.orrs(0, 1)
        a.movs(3, 0x2D)
        a.label("ba_wire_norm")
        a.mov(8, 0)
        a.mov(9, 3)

    a.label("ba_hdr_done")
    # 写遥测快照头 TTL_TELEM_RAM (+00 hdr, +01 b4_wire, +03 is_hss)
    a.mov_addr(0, TTL_TELEM_RAM)
    a.mov(1, 8)
    a.strb(1, 0, 0)
    a.mov(1, 9)
    a.strb(1, 0, 1)
    a.strb(6, 0, 3)

    # 发射全局 Native TTL 会话头：0xE0 (hdr), 0xE1 (b4_wire), 0xB3 (is_hss)
    a.movs(0, 0x50)
    a.movs(1, 0xE0)
    a.mov(2, 8)
    a.bl("hlp_tx_delay")
    a.movs(0, 0x50)
    a.movs(1, 0xE1)
    a.mov(2, 9)
    a.bl("hlp_tx_delay")
    a.movs(0, 0x50)
    a.movs(1, 0xB3)
    a.mov(2, 6)
    a.bl("hlp_tx_delay")
    a.mov_addr(0, nspec.rx_hss_ram)
    a.strb(6, 0, 0)

    from families import shoot_x3
    a.bl(shoot_x3.PRO)  # BA replaces the normal B6 final preparation.

    # 循环 g = 0..4 (Groups A..E)：32-bit 饱和计算 eff_b0 (统一 8 u/EV)，更新快照 + TCM 缓冲 + 发射 0xE2..0xE5
    # 栈帧 24B (8B 对齐)：[0]=g, [4]=raw, [8]=aux_e2, [12]=fec, [16]=ttl_mask, [20]=eff_b0
    a.sub_sp(24)
    a.movs(0, 0)
    a.str_sp(0, 0)
    a.str_sp(0, 16)

    a.label("ba_grp_loop")
    if nspec.brand_key == "canon":
        a.ldr_sp(0, 0)               # r0 = g (0..4)
        a.adds_imm8(0, 14)
        a.ldrb_reg(1, 5, 0)          # r1 = raw_b0 = rx_buf[14 + g]
        a.str_sp(1, 4)
        a.adds_imm3(0, 0, 5)
        a.ldrb_reg(2, 5, 0)          # r2 = pre_ref = rx_buf[19 + g]
        a.str_sp(2, 8)
        a.ldr_sp(0, 0)
        a.adds_imm8(0, 8)
        a.ldrb_reg(3, 5, 0)          # r3 = fec_canon = rx_buf[8 + g]
        a.str_sp(3, 12)
        # eff = raw_b0 + (0xA0 - pre_ref) - (cam_fec==0 ? sx8(fec) : 0)
        a.movs(0, 0xA0)
        a.subs_reg(0, 0, 2)
        a.adds_reg(0, 1, 0)
        a.cmp_imm(7, 0)
        a.bne("ba_calc_done")
        a.sxtb(3, 3)
        a.subs_reg(0, 0, 3)

    elif nspec.brand_key == "sony":
        # Normal: eff = 0x5A + 2*raw + delta_e5_fec (4 u/EV -> 8 u/EV)
        # HSS   : eff = 0x6C + round(8*raw/3) + delta_e5_fec (3 u/EV -> 8 u/EV)
        a.ldr_sp(0, 0)
        a.adds_imm8(0, 12)
        a.ldrb_reg(1, 5, 0)          # r1 = raw = rx[12 + g]
        a.str_sp(1, 4)
        a.ldrb(2, 5, 20)             # r2 = aux_e2 = mi_rx9
        a.str_sp(2, 8)
        a.ldr_sp(0, 0)
        a.adds_imm8(0, 7)
        a.ldrb_reg(3, 5, 0)          # r3 = fec = rx[7 + g]
        a.str_sp(3, 12)
        a.cmp_imm(6, 0)
        a.bne("son_calc_hss")
        a.lsls_imm(0, 1, 1)          # 2 * raw
        a.adds_imm8(0, 0x5A)
        a.b_w("son_calc_fec")
        a.label("son_calc_hss")
        a.lsls_imm(0, 1, 3)          # 8 * raw
        a.bl("hlp_div3_round")       # round(8 * raw / 3)
        a.adds_imm8(0, 0x6C)
        a.label("son_calc_fec")
        a.cmp_imm(7, 0)              # cam_fec == 1 (cam_fec_flag == 2) -> 不重复叠加 FEC
        a.bne("ba_calc_done")
        a.mov(2, 0)                  # r2 保留 base (hlp_fec_to_e5 严格保留 r2)
        a.ldr_sp(0, 12)
        a.bl("hlp_fec_to_e5")
        a.adds_reg(0, 2, 0)

    elif nspec.brand_key == "nikon":
        # Nikon 12 u/EV -> 8 u/EV（彻底根除 ISO>0x60 归零、HSS 8-bit 回绕、20% TCM 拉伸及 D/E 强转 M）：
        #   E12 = raw + 2 * (0x90 - iso - sx8(cam_fec) - sx8(fec))
        #   Normal: eff = 0x80 + round(2 * (E12 - 0x11A) / 3)
        #   HSS   : eff = 0x80 + round(2 * (E12 - 0x138) / 3)
        a.ldr_sp(0, 0)
        a.cmp_imm(0, 3)
        a.blo("nik_raw_abc")
        a.ldrb(1, 5, 15)             # D/E 组回退至 rawA (各自仍独立应用组 FEC)
        a.b_w("nik_raw_ok")
        a.label("nik_raw_abc")
        a.adds_imm8(0, 15)
        a.ldrb_reg(1, 5, 0)          # rawA/B/C = rx[15 + g]
        a.label("nik_raw_ok")
        a.str_sp(1, 4)
        a.ldrb(2, 5, 3)              # r2 = iso = rx[3] (aux_e2)
        a.str_sp(2, 8)
        a.ldr_sp(0, 0)
        a.adds_imm8(0, 10)
        a.ldrb_reg(3, 5, 0)          # r3 = fec = rx[10 + g]
        a.str_sp(3, 12)
        a.movs(0, 0x90)
        a.subs_reg(0, 0, 2)          # 0x90 - iso
        a.ldrb(2, 5, 4)              # cam_fec = rx[4]
        a.sxtb(2, 2)
        a.subs_reg(0, 0, 2)          # - sx8(cam_fec)
        a.sxtb(3, 3)
        a.subs_reg(0, 0, 3)          # - sx8(fec)
        a.lsls_imm(0, 0, 1)          # * 2 (signed i32)
        a.adds_reg(0, 0, 1)          # E12 = raw + 2*(...)
        a.movw(2, 0x11A)             # Normal: 0xC8 + 0x52
        a.cmp_imm(6, 0)
        a.beq("nik_bias_ok")
        a.movw(2, 0x138)             # HSS: 0x38 + 0x100
        a.label("nik_bias_ok")
        a.subs_reg(0, 0, 2)          # diff12 = E12 - bias
        a.lsls_imm(0, 0, 1)          # 2 * diff12 (signed i32)
        a.bl("hlp_div3_round")       # round(2 * diff12 / 3)
        a.adds_imm8(0, 0x80)         # 0x80 = 1/256

    elif nspec.brand_key == "fuji":
        # Fuji gen0 (8 u/EV): Normal 0x6C+(raw-2), HSS 0x6C+(raw-10)
        # Fuji gen1 (6 u/EV): Normal 0x6C+round(4*(raw-0x19)/3), HSS 0x6C+round(4*(raw-0x1F)/3)
        # （彻底根除 gen1 Normal raw=0x1D->0x1E +0.8 EV 断层跳变与硬上限截断）
        a.ldr_sp(0, 0)
        a.adds_imm8(0, 16)
        a.ldrb_reg(1, 5, 0)          # r1 = raw = rx[16 + g]
        a.str_sp(1, 4)
        a.ldrb(2, 5, 2)              # r2 = proto_gen = rx[2] (aux_e2)
        a.str_sp(2, 8)
        a.ldr_sp(0, 0)
        a.adds_imm8(0, 11)
        a.ldrb_reg(3, 5, 0)          # r3 = fec = rx[11 + g]
        a.str_sp(3, 12)
        a.mov(0, 1)                  # r0 = raw
        a.cmp_imm(2, 0)
        a.bne("fuj_gen1")
        # gen0: 8 u/EV 直接平移
        a.cmp_imm(6, 0)
        a.bne("fuj_g0_hss")
        a.adds_imm8(0, 0x6A)         # 0x6C - 2
        a.b_w("fuj_calc_fec")
        a.label("fuj_g0_hss")
        a.adds_imm8(0, 0x62)         # 0x6C - 10
        a.b_w("fuj_calc_fec")
        # gen1: 6 u/EV -> 8 u/EV (* 4 / 3)
        a.label("fuj_gen1")
        a.cmp_imm(6, 0)
        a.bne("fuj_g1_hss")
        a.subs_imm8(0, 0x19)
        a.b_w("fuj_g1_div")
        a.label("fuj_g1_hss")
        a.subs_imm8(0, 0x1F)
        a.label("fuj_g1_div")
        a.lsls_imm(0, 0, 2)          # 4 * (raw - bias) (signed i32)
        a.bl("hlp_div3_round")
        a.adds_imm8(0, 0x6C)
        a.label("fuj_calc_fec")
        a.cmp_imm(7, 0)              # cam_mode == 2 -> 不重复叠加 FEC
        a.bne("ba_calc_done")
        a.mov(2, 0)
        a.ldr_sp(0, 12)
        a.bl("hlp_fec_to_e5")
        a.adds_reg(0, 2, 0)

    elif nspec.brand_key == "olympus":
        # OM 4/3 原生 8 u/EV（彻底根除 HSS 负 FEC 下溢 +3 EV 爆闪与 8-bit uxtb 上溢黑片）：
        #   Normal: eff = 0x76 + raw + delta_e5_fec (raw=0x0A->0x80=1/256, raw=0x4A->0xC0=1/1)
        #   HSS   : eff = 0x67 + raw + max(0, (hss_param-0x15)>>1) + delta_e5_fec
        a.ldr_sp(0, 0)
        a.adds_imm8(0, 14)
        a.ldrb_reg(1, 5, 0)          # r1 = raw = rx[14 + g]
        a.str_sp(1, 4)
        a.ldrb(2, 5, 2)              # r2 = hss_param = rx[2] (aux_e2)
        a.str_sp(2, 8)
        a.ldr_sp(0, 0)
        a.adds_imm8(0, 9)
        a.ldrb_reg(3, 5, 0)          # r3 = fec = rx[9 + g]
        a.str_sp(3, 12)
        a.mov(0, 1)
        a.cmp_imm(6, 0)
        a.bne("om_calc_hss")
        a.adds_imm8(0, 0x76)
        a.b_w("om_calc_fec")
        a.label("om_calc_hss")
        a.adds_imm8(0, 0x67)
        a.cmp_imm(2, 0x15)
        a.bls("om_calc_fec")
        a.subs_imm8(2, 0x15)
        a.lsrs_imm(2, 2, 1)          # (hss_param - 0x15) >> 1
        a.adds_reg(0, 0, 2)
        a.label("om_calc_fec")
        a.cmp_imm(7, 0)              # (sync & 0x0F) != 0x0A -> Panasonic/奥巴机身已代算 FEC，防双重补偿
        a.bne("ba_calc_done")
        a.mov(2, 0)
        a.ldr_sp(0, 12)
        a.bl("hlp_fec_to_e5")
        a.adds_reg(0, 2, 0)

    # 统一 32-bit 有符号饱和钳位至 [0, 255]（绝不 8-bit 回绕爆闪或黑片！）
    a.label("ba_calc_done")
    a.cmp_imm(0, 0)
    a.blt("ba_clamp_lo")
    a.cmp_imm(0, 0xFF)
    a.bls("ba_clamp_ok")
    a.movs(0, 0xFF)
    a.b_w("ba_clamp_ok")
    a.label("ba_clamp_lo")
    a.movs(0, 0)
    a.label("ba_clamp_ok")
    a.str_sp(0, 20)                  # [sp+20] = eff_b0 (0..255)

    # 写入遥测快照 TTL_TELEM_RAM (+04 raw, +09 aux_e2, +0E fec, +13 eff)
    a.ldr_sp(2, 0)                   # r2 = g
    a.mov_addr(3, TTL_TELEM_RAM)
    a.adds_reg(3, 3, 2)              # TTL_TELEM_RAM + g
    a.ldr_sp(1, 4)                   # 从栈安全重载 raw（避免被 div3 破坏 r1）
    a.strb(1, 3, 0x04)               # last_raw[g]
    a.ldr_sp(1, 8)
    a.strb(1, 3, 0x09)               # last_aux_e2[g]
    a.ldr_sp(1, 12)
    a.strb(1, 3, 0x0E)               # last_fec[g]
    a.strb(0, 3, 0x13)               # last_eff_b0[g]

    # 检查主控 g_groups[g * 10] 是否为活跃 TTL 组（mode==1 && (flags>>6)==3）
    a.mov_addr(1, nspec.g_groups)
    a.mul10(3, 2)                    # r3 = g * 10
    a.adds_reg(1, 1, 3)
    a.ldrb(0, 1, 0)
    a.cmp_imm(0, 1)
    a.bne_far("ba_grp_next")
    a.ldrb(0, 1, 3)
    a.lsrs_imm(0, 0, 6)
    a.cmp_imm(0, 3)
    a.bne_far("ba_grp_next")

    # 置位 ttl_mask |= (1 << g)
    a.ldr_sp(1, 16)
    a.movs(0, 1)
    a.lsls_reg(0, 2)
    a.orrs(1, 0)
    a.str_sp(1, 16)

    # 更新 TCM 能量缓冲 tcm_buf_ram[g] = (u16)eff_b0
    a.mov_addr(1, nspec.tcm_buf_ram)
    a.lsls_imm(3, 2, 1)              # g * 2
    a.adds_reg(1, 1, 3)
    a.ldr_sp(0, 20)                  # eff_b0
    a.strh(0, 1, 0)

    # 按组发射 0xE2 (aux/pre_ref), 0xE3 (raw), 0xE4 (fec), 0xE5 (eff_b0)
    a.mov(3, 2)
    a.adds_imm8(3, 0x0A)             # r3 = grp_wire = 0x0A + g
    a.mov(8, 3)                      # 暂存 grp_wire 到 r8（跨 bl 保持）
    a.mov(0, 8)
    a.movs(1, 0xE2)
    a.ldr_sp(2, 8)                   # aux_e2 / pre_ref
    a.bl("hlp_tx_delay")
    a.mov(0, 8)
    a.movs(1, 0xE3)
    a.ldr_sp(2, 4)                   # raw
    a.bl("hlp_tx_delay")
    a.mov(0, 8)
    a.movs(1, 0xE4)
    a.ldr_sp(2, 12)                  # fec
    a.bl("hlp_tx_delay")
    a.mov(0, 8)
    a.movs(1, 0xE5)
    a.ldr_sp(2, 20)                  # eff_b0
    a.bl("hlp_tx_delay")

    a.label("ba_grp_next")
    a.ldr_sp(0, 0)
    a.adds_imm3(0, 0, 1)
    a.str_sp(0, 0)
    a.cmp_imm(0, 5)
    a.blo_far("ba_grp_loop")

    # 写入遥测 ttl_mask 并释放栈帧
    a.ldr_sp(1, 16)
    a.mov_addr(3, TTL_TELEM_RAM)
    a.strb(1, 3, 0x02)
    a.add_sp(24)

    # B3 selects HSS. B6 has a separate request for a one-byte preload
    # (byte 2), but Direct EV's BA has no such field. Its receivers can
    # be waiting for D5 19, including manual groups without an E5 packet.
    # Keep rx_hss_ram intact for shutter timing and the single HSS send.
    a.mov_addr(1, nspec.prearm_flag_ram)
    a.movs(0, 0)
    a.strb(0, 1, 0)
    # Manual groups never see a group E5. Select the same decoder as
    # TTL groups so a previous fast-preload profile cannot leave them
    # listening for a single byte when B4 arms the main flash.
    a.cmp_imm(6, 1)
    a.bne("ba_arm_full")
    a.movs(0, 0x50)
    a.movs(1, 0xC0)
    a.movs(2, 1)
    a.bl("hlp_tx_delay")
    a.label("ba_arm_full")
    a.movs(0, 0x50)
    a.movs(1, 0xB4)
    a.movs(2, 2)
    a.bl("hlp_tx_delay")

    a.label("ba_done_direct")
    a.b_w(nspec.spi_rx_done_exit)    # r4 仍为 rx_idx_ram

    # 7) hook_canon_tcm（在 tcm_conv_fn 处 4B `b.w` 跳入）
    #    - TTL_PROTO_RAM != 1：使用 r3 检测（100% 保护入口 r0/r1/r2！），精确重建原版前 4B 并跳回 tcm_conv_fn + 4；
    #    - TTL_PROTO_RAM == 1：无损线性映射 (8 units/EV -> 10 units/EV)，支持 1/1..1/8192 全扩展档位！
    #      关键极性实证：X3Pro `g_sys_cfg[+2] == 0` 为 0.3 EV（按 10*q+{0,3,7} 贴齐），`!= 0` 为 0.1 EV！
    a.label("hook_canon_tcm")
    a.mov_addr(3, TTL_PROTO_RAM)
    a.ldrb(3, 3, 0)
    a.cmp_imm(3, 1)
    a.beq("tcm_canon")
    # Godox 原版回退（此时 r0, r1, r2 均零破坏！）
    if nspec.tcm_has_push_r4r5:
        a.push(0x30)                 # 重建原版 push {r4, r5}
        a.mov_addr(3, nspec.tcm_brand_ram)  # 重建原版 ldr r3, [pc, #...] (=0x20000097)
    else:
        a.mov_addr(3, nspec.tcm_brand_ram)  # 重建原版 ldr r3, [pc, #...]
        a.ldrb(3, 3, 0)              # 重建原版 ldrb r3, [r3]
    a.b_w(nspec.tcm_conv_fn + 4)

    a.label("tcm_canon")
    # r0 = eff_b0 (0..255); diff = 0xC0 - r0
    a.movs(1, 0xC0)
    a.subs_reg(1, 1, 0)              # signed diff
    a.cmp_imm(1, 0)
    a.blt("tcm_full")
    a.beq("tcm_full")
    # m_01 = ((diff * 10) + 4) >> 3
    a.mul10(1, 1)
    a.adds_imm3(1, 1, 4)
    a.lsrs_imm(0, 1, 3)
    # 钳位至 [0, g_sys_cfg[+1]]（0x46=1/128 .. 0x82=1/8192）
    a.mov_addr(2, nspec.g_sys_cfg)
    a.ldrb(3, 2, 2)                  # r3 = step_mode (X3Pro: 0=0.3EV, 1=0.1EV!)
    a.ldrb(2, 2, 1)                  # r2 = min_power_max
    a.cmp_reg(0, 2)
    a.bls("tcm_chk_step")
    a.mov(0, 2)
    a.label("tcm_chk_step")
    # X3Pro: step_mode == 0 -> 0.3 EV 网格贴齐；step_mode != 0 -> 0.1 EV 原样返回
    a.cmp_imm(3, 0)
    a.bne("tcm_ret")
    a.movs(3, 10)
    a.udiv(1, 0, 3)                  # r1 = q = m_01 // 10
    a.mul10(1, 1)                    # r1 = q * 10
    a.subs_reg(0, 0, 1)              # r0 = rem (0..9)
    a.mov_label(3, "tcm_rem_tbl")
    a.ldrb_reg(0, 3, 0)              # snap[rem] in {0, 3, 7, 10}
    a.adds_reg(0, 1, 0)              # m = q * 10 + snap[rem]
    a.cmp_reg(0, 2)
    a.bls("tcm_ret")
    a.mov(0, 2)
    a.b_w("tcm_ret")
    a.label("tcm_full")
    a.movs(0, 0)
    a.label("tcm_ret")
    a.bx_lr()

    # 8) 常量查表区（4B 对齐）
    a.align4()
    a.label("b1_code_tbl")
    a.emit(bytes([0x23, 0x63, 0xA3, 0xE3, 0xE3]))
    a.align4()
    a.label("tcm_rem_tbl")
    a.emit(bytes([0, 0, 3, 3, 3, 7, 7, 7, 7, 10]))
    a.align4()

    blob = a.build()
    if len(blob) > NTTL_INJ_SIZE:
        raise ValueError("原版 TTL 主控注入区 %d B 超过预留 %d B" % (len(blob), NTTL_INJ_SIZE))
    layout = {
        "base": NTTL_INJ_BASE,
        "size": len(blob),
        "hlp_push_a0_async": a.labels["hlp_push_a0_async"],
        "hook_sync_d0_mode": a.labels["hook_sync_d0_mode"],
        "hook_spi_rx_hdr": a.labels["hook_spi_rx_hdr"],
        "hlp_tx_delay": a.labels["hlp_tx_delay"],
        "hook_rx_b1": a.labels["hook_rx_b1"],
        "hook_rx_ba": a.labels["hook_rx_ba"],
        "hook_canon_tcm": a.labels["hook_canon_tcm"],
    }
    if nspec.disp_b2_slot != 0:
        layout["hook_rx_b2"] = a.labels["hook_rx_b2"]
    return blob, layout


def get_main_layout(device_or_ver_id: str) -> dict | None:
    sp = get_spec(device_or_ver_id)
    if sp is None or sp.hs_spec is None:
        return None
    _blob, layout = build_main_native_ttl_injection(sp)
    return layout


# ===========================================================================
# 热靴子 MCU 补丁生成（多品牌可插拔：canon_x3c_v1 + 通用 94B dual_cave_94b）
# ===========================================================================
def _enc_m0_b16(pc: int, tgt: int) -> bytes:
    d = tgt - (pc + 4)
    if d % 2 != 0 or not (-2048 <= d <= 2046):
        raise ValueError("M0 b16 越界: 0x%08X -> 0x%08X (%d)" % (pc, tgt, d))
    return struct.pack("<H", 0xE000 | ((d >> 1) & 0x7FF))


def _enc_m0_bl(pc: int, tgt: int) -> bytes:
    d = tgt - (pc + 4)
    if d % 2 != 0 or not (-(1 << 24) <= d < (1 << 24)):
        raise ValueError("M0 bl 越界: 0x%08X -> 0x%08X (%d)" % (pc, tgt, d))
    s = (d >> 24) & 1
    i1 = (d >> 23) & 1
    i2 = (d >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    return struct.pack(
        "<HH",
        0xF000 | (s << 10) | ((d >> 12) & 0x3FF),
        0xD000 | (j1 << 13) | (j2 << 11) | ((d >> 1) & 0x7FF),
    )


def build_hs_dual_cave_94b_injection(hs: HotshoePatchSpec) -> tuple[bytes, bytes, dict]:
    """为 Sony / Nikon / Fuji / OM 热靴子 MCU 生成 94 B 纯 ARMv6-M 双洞桩代码与偏移表。

    - cave1 (spi0_va + 2): 94 B 纯 Thumb-1 桩 + 4B mode_ram 文字池
    - cave2 (dly0_va + 4): len(offs) B 偏移表（4B 对齐，供 2B `adr r4, cave2` 寻址）
    """
    cave1 = hs.hs_cave_va
    cave2 = hs.cave2_va
    spi1 = hs.spi1_va
    dly1 = hs.dly1_va
    epi = hs.epilog_va
    mode_ram = hs.mode_ram
    raw_base = hs.raw_base_ram
    offs = bytes(hs.offs)
    if len(offs) > hs.cave2_size:
        raise ValueError("cave2 偏移表 %d B 超出容量 %d B" % (len(offs), hs.cave2_size))

    buf = bytearray()
    fix: list[tuple] = []
    labels: dict[str, int] = {}

    def emit(b: bytes) -> None:
        buf.extend(b)

    def here() -> int:
        return cave1 + len(buf)

    # ldr r1, lit_mode; ldrb r0, [r1]; cmp r0, #1; beq tx
    fix.append(("ldr", len(buf), 1, "lit_mode"))
    emit(b"\x00\x00")
    emit(struct.pack("<H", 0x7808))  # ldrb r0, [r1]
    emit(struct.pack("<H", 0x2801))  # cmp r0, #1
    fix.append(("beq", len(buf), "tx"))
    emit(b"\x00\x00")

    # mode == 0：精确恢复 hook_va 处原版 4B 语义并返回
    emit(struct.pack("<H", 0x4608))  # mov r0, r1
    op = hs.mode0_restore_op
    if op == "ptr_add_imm_and_r1":
        emit(struct.pack("<H", 0x3000 | hs.mode0_restore_delta))
        emit(struct.pack("<H", 0x2100 | hs.mode0_restore_r1_imm))
    elif op == "ldrb_add_imm":
        emit(struct.pack("<H", 0x3000 | hs.mode0_restore_delta))
        emit(struct.pack("<H", 0x7800))
    elif op == "ldrb_sub_imm":
        emit(struct.pack("<H", 0x3800 | hs.mode0_restore_delta))
        emit(struct.pack("<H", 0x7800))
    elif op == "ptr_add_imm_and_r5_sp":
        emit(struct.pack("<H", 0x3000 | hs.mode0_restore_delta))
        emit(struct.pack("<H", 0x466D))  # mov r5, sp
    else:
        raise ValueError("未知 mode0_restore_op: %s" % op)
    emit(struct.pack("<H", 0x4770))  # bx lr

    # mode == 1：流式发送 [0xBA] + raw_fields[0..N-1] + [sum8] + 0xFF 读 ACK
    labels["tx"] = here()
    emit(struct.pack("<H", 0x460E))  # mov r6, r1
    if raw_base != mode_ram:
        delta = mode_ram - raw_base
        if not (0 < delta <= 0xFF):
            raise ValueError("raw_base 偏移越界: %d" % delta)
        emit(struct.pack("<H", 0x3E00 | delta))  # subs r6, #delta
    emit(struct.pack("<H", 0x25BB))  # movs r5, #0xBB
    emit(struct.pack("<H", 0x20BA))  # movs r0, #0xBA
    emit(_enc_m0_bl(here(), spi1))
    emit(struct.pack("<H", 0x2014))  # movs r0, #0x14
    emit(_enc_m0_bl(here(), dly1))
    # adr r4, cave2
    d_adr = cave2 - ((here() + 4) & ~3)
    if not (0 <= d_adr <= 1020 and d_adr % 4 == 0):
        raise ValueError("adr cave2 越界或未 4B 对齐: %d" % d_adr)
    emit(struct.pack("<H", 0xA400 | (d_adr // 4)))
    emit(struct.pack("<H", 0x2700))  # movs r7, #0
    labels["loop"] = here()
    emit(struct.pack("<H", 0x5DE0))  # ldrb r0, [r4, r7]
    emit(struct.pack("<H", 0x5C30))  # ldrb r0, [r6, r0]
    emit(struct.pack("<H", 0x182D))  # adds r5, r5, r0
    emit(struct.pack("<H", 0xB2ED))  # uxtb r5, r5
    emit(_enc_m0_bl(here(), spi1))
    emit(struct.pack("<H", 0x2014))
    emit(_enc_m0_bl(here(), dly1))
    emit(struct.pack("<H", 0x1C7F))  # adds r7, r7, #1
    emit(struct.pack("<H", 0x2F00 | len(offs)))  # cmp r7, #N
    fix.append(("blo", len(buf), "loop"))
    emit(b"\x00\x00")
    emit(struct.pack("<H", 0x4628))  # mov r0, r5
    emit(_enc_m0_bl(here(), spi1))
    emit(struct.pack("<H", 0x2014))
    emit(_enc_m0_bl(here(), dly1))
    emit(struct.pack("<H", 0x20FF))  # movs r0, #0xFF
    emit(_enc_m0_bl(here(), spi1))
    if hs.retry_kind == "reg_r7":
        emit(struct.pack("<H", 0x2700))  # movs r7, #0
        emit(struct.pack("<H", 0x28BA))  # cmp r0, #0xBA
        fix.append(("beq", len(buf), "ok"))
        emit(b"\x00\x00")
        emit(struct.pack("<H", 0x2701))  # movs r7, #1
    elif hs.retry_kind == "sp_0x0c":
        emit(struct.pack("<H", 0x28BA))  # cmp r0, #0xBA
        fix.append(("beq", len(buf), "ok"))
        emit(b"\x00\x00")
        emit(struct.pack("<H", 0x2001))  # movs r0, #1
        emit(struct.pack("<H", 0x9003))  # str r0, [sp, #0x0C]
    else:
        raise ValueError("未知 retry_kind: %s" % hs.retry_kind)
    labels["ok"] = here()
    emit(_enc_m0_b16(here(), epi))
    while here() % 4:
        emit(b"\x00")
    labels["lit_mode"] = here()
    emit(struct.pack("<I", mode_ram))

    for f in fix:
        if f[0] == "ldr":
            _, o, reg, lbl = f
            dl = labels[lbl] - (((cave1 + o) + 4) & ~3)
            if not (0 <= dl <= 1020 and dl % 4 == 0):
                raise ValueError("M0 ldr lit 越界: %d" % dl)
            struct.pack_into("<H", buf, o, 0x4800 | (reg << 8) | (dl // 4))
        else:
            cond, o, lbl = f
            dl = (labels[lbl] - (cave1 + o + 4)) >> 1
            if not (-128 <= dl <= 127):
                raise ValueError("M0 %s 越界: %d" % (cond, dl))
            op_code = 0xD000 if cond == "beq" else 0xD300
            struct.pack_into("<H", buf, o, op_code | (dl & 0xFF))

    stub = bytes(buf)
    if len(stub) > hs.hs_cave_size:
        raise ValueError("dual_cave_94b 桩 %d B 超过 cave1 容量 %d B" % (len(stub), hs.hs_cave_size))
    info = {
        "builder": "dual_cave_94b",
        "size": len(stub),
        "cave1_va": cave1,
        "cave1_cap": hs.hs_cave_size,
        "cave2_va": cave2,
        "cave2_size": len(offs),
        "cave2_cap": hs.cave2_size,
        "frame_len": len(offs) + 2,
    }
    return stub, offs, info


def _build_hotshoe_regions(nspec: X3ProNativeTtlSpec, orig_image: bytes | None,
                           base: int = 0x08020000) -> tuple[list[tuple[int, bytes, bytes, str]], dict]:
    hs = nspec.hs_spec
    if hs is None:
        return [], {}
    if orig_image is not None:
        hs_off = hs.hs_main_va_base - base
        hs_slice = bytes(orig_image[hs_off:hs_off + hs.hs_img_size])
        got_hs_sha = hashlib.sha256(hs_slice).hexdigest()
        if got_hs_sha != hs.hs_sha256:
            raise ValueError(
                "%s 内嵌热靴二进制 (0x%08X, %d B) SHA-256 不符: %s (期望 %s)"
                % (nspec.device_id, hs.hs_main_va_base, hs.hs_img_size, got_hs_sha, hs.hs_sha256)
            )

    def _mva(hs_va: int) -> int:
        return hs.hs_main_va_base + (hs_va - hs.hs_flash_base)

    if hs.builder_name == "canon_x3c_v1":
        hs_cave, hs_info = x3c_canon_ttl.build_hs_canon_ttl_injection()
        hs_hook4 = x3c_canon_ttl._encode_thumb_bl(hs.hs_hook_va, hs_info["hook_hs_canon_ttl"])
        hook_main_va = _mva(hs.hs_hook_va)
        cave_main_va = _mva(hs.hs_cave_va)
        regions = [
            (
                hook_main_va,
                x3c_canon_ttl.HS_HOOK_ORIG,
                hs_hook4,
                "内嵌热靴 STM32F0 (HS 0x%08X -> 主控 0x%08X) -> Canon E-TTL II 钩子（开机自动 IAP 同步热靴）"
                % (hs.hs_hook_va, hook_main_va),
            ),
            (
                cave_main_va,
                b"\x00" * len(hs_cave),
                hs_cave,
                "内嵌热靴 STM32F0 代码洞 (HS 0x%08X -> 主控 0x%08X, %d/%d B): 零偏置 25B 0xBA 构造器"
                % (hs.hs_cave_va, cave_main_va, len(hs_cave), hs.hs_cave_size),
            ),
        ]
        return regions, hs_info

    if hs.builder_name == "dual_cave_94b":
        stub, offs, hs_info = build_hs_dual_cave_94b_injection(hs)
        spi0_after = _enc_m0_b16(hs.spi0_va, hs.spi1_va) + stub
        spi0_orig = bytes.fromhex(hs.spi0_orig96_hex)
        dly0_after = _enc_m0_b16(hs.dly0_va, hs.dly1_va)
        dly0_orig = bytes.fromhex(hs.dly0_orig2_hex)
        cave2_orig = bytes.fromhex(hs.cave2_orig_hex)
        hook_orig = bytes.fromhex(hs.hook_orig_hex)
        hook_after = _enc_m0_bl(hs.hs_hook_va, hs.hs_cave_va)
        regions = [
            (
                _mva(hs.spi0_va),
                spi0_orig,
                spi0_after,
                "内嵌热靴 STM32F0 SPI 去重洞1 (HS 0x%08X -> 主控 0x%08X, 2B b spi1 + %d/%d B 桩)"
                % (hs.spi0_va, _mva(hs.spi0_va), len(stub), hs.hs_cave_size),
            ),
            (
                _mva(hs.dly0_va),
                dly0_orig,
                dly0_after,
                "内嵌热靴 STM32F0 Delay 去重入口 (HS 0x%08X -> b 0x%08X)"
                % (hs.dly0_va, hs.dly1_va),
            ),
            (
                _mva(hs.cave2_va),
                cave2_orig,
                offs,
                "内嵌热靴 STM32F0 去重洞2 偏移表 (HS 0x%08X -> 主控 0x%08X, %d/%d B -> %dB 0xBA)"
                % (hs.cave2_va, _mva(hs.cave2_va), len(offs), hs.cave2_size, len(offs) + 2),
            ),
            (
                _mva(hs.hs_hook_va),
                hook_orig,
                hook_after,
                "内嵌热靴 STM32F0 0xB6 钩子 (HS 0x%08X -> 主控 0x%08X, %s 开机自动 IAP 同步)"
                % (hs.hs_hook_va, _mva(hs.hs_hook_va), nspec.brand_proto_name),
            ),
        ]
        return regions, hs_info

    raise ValueError("未知热靴补丁构造器: %s" % hs.builder_name)


# ===========================================================================
# 完整补丁区域列表 / 无冲突叠加 / 还原 / 自动探测 / 精确差异偏移
# ===========================================================================
def native_ttl_patched_regions(nspec: X3ProNativeTtlSpec, orig_image: bytes | None = None,
                               base: int = 0x08020000,
                               include_hotshoe: bool = True) -> tuple[list[tuple[int, bytes, bytes, str]], dict]:
    """生成主控 + 内嵌热靴的全部原版 TTL 补丁点 (va, before, after, desc) 与符号表。"""
    main_blob, main_layout = build_main_native_ttl_injection(nspec)
    hs_mode_va = nspec.hs_spec.mode_ram if nspec.hs_spec is not None else 0
    regions: list[tuple[int, bytes, bytes, str]] = [
        (
            nspec.d0_strh_hook,
            bytes.fromhex("a4f80710"),
            _bl_bytes(nspec.d0_strh_hook, main_layout["hook_sync_d0_mode"]),
            "0xD0/0xA0 同步帧构造 0x%08X -> hook_sync_d0_mode（注入 TTL_PROTO_MODE 至热靴 0x%08X）"
            % (nspec.d0_strh_hook, hs_mode_va),
        ),
        (
            nspec.spi_rx_hdr_hook,
            bytes.fromhex("a0384028"),
            _bw_bytes(nspec.spi_rx_hdr_hook, main_layout["hook_spi_rx_hdr"]),
            "SPI1 RX 帧头识别 0x%08X -> hook_spi_rx_hdr（支持 %dB 0xBA / csum=0xBB）"
            % (nspec.spi_rx_hdr_hook, nspec.ba_frame_len),
        ),
        (
            nspec.disp_b1_slot,
            struct.pack("<I", nspec.disp_b1_orig),
            struct.pack("<I", main_layout["hook_rx_b1"] | 1),
            "SPI1 RX 0xB1 分发槽 0x%08X -> hook_rx_b1（Proto 0x%02X 预闪零越界，标准模式回原版）"
            % (nspec.disp_b1_slot, nspec.proto_id << 4),
        ),
    ]
    if nspec.disp_b2_slot != 0:
        regions.append((
            nspec.disp_b2_slot,
            struct.pack("<I", nspec.disp_b2_orig),
            struct.pack("<I", main_layout["hook_rx_b2"] | 1),
            "SPI1 RX 0xB2 分发槽 0x%08X -> hook_rx_b2（Proto 0x%02X 预闪 0xE0/0xE1/0xE5 + 原版触发，标准模式回原版）"
            % (nspec.disp_b2_slot, nspec.proto_id << 4),
        ))
    regions += [
        (
            nspec.disp_ba_slot,
            struct.pack("<I", nspec.disp_ba_orig),
            struct.pack("<I", main_layout["hook_rx_ba"] | 1),
            "SPI1 RX 0xBA 分发槽 0x%08X -> hook_rx_ba（%dB %s 0xE0..0xE5 + 32-bit 饱和 + HSS + TCM）"
            % (nspec.disp_ba_slot, nspec.ba_frame_len, nspec.brand_proto_name),
        ),
        (
            nspec.tcm_conv_fn,
            nspec.tcm_orig4,
            _bw_bytes(nspec.tcm_conv_fn, main_layout["hook_canon_tcm"]),
            "TCM 转换 0x%08X -> hook_canon_tcm（1/1..1/8192 无损线性映射 0.1/0.3 EV，标准模式回原版）"
            % nspec.tcm_conv_fn,
        ),
        (
            NTTL_INJ_BASE,
            b"\xff" * len(main_blob),
            main_blob,
            "原版 TTL 协议引擎主控代码洞 0x%08X（%d/%d B，%s）"
            % (NTTL_INJ_BASE, len(main_blob), NTTL_INJ_SIZE, nspec.brand_proto_name),
        ),
    ]
    hs_info: dict = {}
    if include_hotshoe and nspec.hs_spec is not None:
        hs_regs, hs_info = _build_hotshoe_regions(nspec, orig_image, base=base)
        regions += hs_regs
    meta = {"main": main_layout, "hotshoe": hs_info}
    return regions, meta


def detect_native_ttl(patched: bytes, base: int = 0x08020000) -> bool:
    """零歧义自动检测镜像中是否已注入原版 TTL 协议引擎（0x081E8000 魔数头）。"""
    off = NTTL_INJ_BASE - base
    if off < 0 or off + 4 > len(patched):
        return False
    return bytes(patched[off:off + 4]) == NTTL_MAGIC


def overlay_native_ttl(patched: bytes, device_or_ver_id: str, log: list[dict],
                       kp_regions: list[tuple[int, bytes, bytes, str]],
                       base: int = 0x08020000,
                       check_led_prog: bool = True) -> bytes:
    """在 keypatch 与 x3pro_led_prog 之后无冲突叠加原版 TTL 双 MCU 补丁，并严格断言 0 字节重叠。"""
    nspec = get_spec(device_or_ver_id)
    if nspec is None or nspec.hs_spec is None:
        raise ValueError("机型 %s 尚未启用原版 TTL 热靴配置" % device_or_ver_id)

    # 校验 0x081E8000..0x081EBFFF 在叠加前为 100% 全 0xFF 空白
    cave_off = NTTL_INJ_BASE - base
    if bytes(patched[cave_off:cave_off + NTTL_INJ_SIZE]) != b"\xff" * NTTL_INJ_SIZE:
        raise RuntimeError("主控代码洞 0x%08X..0x%08X 非全 0xFF，拒绝叠加 native_ttl"
                           % (NTTL_INJ_BASE, NTTL_INJ_BASE + NTTL_INJ_SIZE - 1))

    nttl_regions, _meta = native_ttl_patched_regions(nspec, orig_image=patched, base=base)

    # 防碰撞硬断言：与 keypatch 补丁集 0 字节重叠
    occupied: set[int] = set()
    for addr, _b, after, _d in kp_regions:
        for i in range(len(after)):
            occupied.add(addr + i)
    if check_led_prog and nspec.ver_id in _led_prog.SPECS:
        lplan, _lsyms = _led_prog.build_patch_plan(_led_prog.SPECS[nspec.ver_id])
        for va, _o, after, _d in lplan:
            for i in range(len(after)):
                occupied.add(va + i)
    for va, _orig, after, desc in nttl_regions:
        for i in range(len(after)):
            if (va + i) in occupied:
                raise RuntimeError("地址碰撞：native_ttl 与已有补丁在 0x%08X 重叠（%s）" % (va + i, desc))

    buf = bytearray(patched)
    for va, before, after, desc in nttl_regions:
        o = va - base
        got = bytes(buf[o:o + len(before)])
        if got != before:
            raise ValueError("native_ttl 补丁点 0x%08X 原始字节不符：%s（预期 %s）"
                             % (va, got[:8].hex(" "), before[:8].hex(" ")))
        if len(before) != len(after):
            raise ValueError("native_ttl 补丁点 0x%08X 长度不一致" % va)
        buf[o:o + len(after)] = after
        log.append({
            "addr": va,
            "offset": o,
            "before": before.hex(" ") if len(before) <= 10 else before[:4].hex(" ") + " …(%d B)" % len(before),
            "after": after.hex(" ") if len(after) <= 10 else after[:4].hex(" ") + " …(%d B)" % len(after),
            "desc": "[native_ttl] " + desc,
        })
    out = bytes(buf)
    if len(out) != len(patched):
        raise RuntimeError("native_ttl 叠加改变了镜像长度 (%d -> %d)" % (len(patched), len(out)))
    return out


def unpatch_native_ttl(patched: bytes, device_or_ver_id: str, base: int = 0x08020000) -> bytes:
    """精确还原 native_ttl 的全部主控与热靴补丁字节（须在 unpatch_led_prog 之前调用）。"""
    nspec = get_spec(device_or_ver_id)
    if nspec is None or nspec.hs_spec is None:
        return patched
    nttl_regions, _meta = native_ttl_patched_regions(nspec, orig_image=None, base=base)
    buf = bytearray(patched)
    for va, before, _after, _desc in nttl_regions:
        o = va - base
        buf[o:o + len(before)] = before
    return bytes(buf)


def expected_native_ttl_offsets(device_or_ver_id: str, base: int = 0x08020000) -> set[int]:
    """返回 native_ttl 产生差异的全部文件偏移集合（含热靴区）。"""
    nspec = get_spec(device_or_ver_id)
    if nspec is None or nspec.hs_spec is None:
        return set()
    nttl_regions, _meta = native_ttl_patched_regions(nspec, orig_image=None, base=base)
    offs: set[int] = set()
    for va, orig, after, _desc in nttl_regions:
        o = va - base
        for i, (b, a) in enumerate(zip(orig, after)):
            if b != a:
                offs.add(o + i)
    return offs


# ===========================================================================
# 完整双 MCU（Cortex-M0 热靴 + Cortex-M33 主控）全 5 品牌 Unicorn 端到端验证套件
# ===========================================================================
def _emu_hs_dual_cave_hook(hs_patched: bytes, hs: HotshoePatchSpec,
                           proto_mode: int, ack: int = 0xBA,
                           ram_init: dict[int, int] | None = None) -> dict:
    """在 Unicorn Cortex-M0 中从 hs.hs_hook_va 精确检验 94B 双洞桩的 mode=0 恢复与 mode=1 0xBA/ACK/NACK。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R5, UC_ARM_REG_R7,
        UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR,
    )
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    mu.mem_map(0x08000000, 0x00010000)
    mu.mem_map(0x20000000, 0x00004000)
    mu.mem_write(hs.hs_flash_base, hs_patched)
    exp: list[int] = []
    if ram_init is None:
        for idx, off in enumerate(hs.offs):
            v = (0x31 + idx * 5) & 0xFF
            mu.mem_write(hs.raw_base_ram + off, bytes([v]))
            exp.append(v)
    else:
        for addr, val in ram_init.items():
            mu.mem_write(addr, bytes([val & 0xFF]))
        for off in hs.offs:
            exp.append(mu.mem_read(hs.raw_base_ram + off, 1)[0])
    mu.mem_write(hs.mode_ram, bytes([proto_mode & 0xFF]))
    mu.mem_write(0x20001800, b"\x00" * 0x40)
    mu.reg_write(UC_ARM_REG_SP, 0x20001800)
    mu.reg_write(UC_ARM_REG_R7, 0)
    mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)

    tx: list[int] = []

    def _hk(uc, addr, _sz, _ud):
        if addr == hs.spi1_va:
            b = uc.reg_read(UC_ARM_REG_R0) & 0xFF
            tx.append(b)
            uc.reg_write(UC_ARM_REG_R0, ack if b == 0xFF else 0)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif addr == hs.dly1_va:
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif addr == hs.hs_hook_va + 4 or addr == hs.epilog_va:
            uc.emu_stop()

    h = mu.hook_add(UC_HOOK_CODE, _hk)
    try:
        mu.emu_start(hs.hs_hook_va | 1, 0x0800FFFF, count=20000)
        pc = mu.reg_read(UC_ARM_REG_PC) & ~1
        r0 = mu.reg_read(UC_ARM_REG_R0)
        r1 = mu.reg_read(UC_ARM_REG_R1)
        r5 = mu.reg_read(UC_ARM_REG_R5)
        r7 = mu.reg_read(UC_ARM_REG_R7)
        sp_c = struct.unpack_from("<I", mu.mem_read(0x2000180C, 4))[0]
    finally:
        mu.hook_del(h)
    return {
        "pc": pc, "r0": r0, "r1": r1, "r5": r5, "r7": r7,
        "sp_c": sp_c, "tx": bytes(tx), "exp": bytes(exp),
    }


def _emu_hs_dual_cave_b6_full(hs_patched: bytes, hs: HotshoePatchSpec,
                              proto_mode: int, ram_init: dict[int, int]) -> tuple[bool, bytes]:
    """在 Unicorn Cortex-M0 中从 b6_fn_va 端到端完整实跑热靴 0xB6 函数（实证 spi0->b spi1 与 dly0->b dly1 去重链路！）。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR,
    )
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    mu.mem_map(0x08000000, 0x00010000)
    mu.mem_map(0x20000000, 0x00004000)
    mu.mem_map(0x48000000, 0x00010000)      # STM32F0 GPIOA/GPIOB
    mu.mem_write(hs.hs_flash_base, hs_patched)
    for addr, val in ram_init.items():
        mu.mem_write(addr, bytes([val & 0xFF]))
    mu.mem_write(hs.mode_ram, bytes([proto_mode & 0xFF]))

    sentinel = 0x20003F00
    mu.mem_write(sentinel, bytes.fromhex("fee7"))
    tx = bytearray()
    noops = set(hs.b6_noop_stubs) | {hs.dly1_va}

    def _hk(uc, addr, _sz, _ud):
        if addr == sentinel:
            uc.emu_stop()
            return
        if addr == hs.spi1_va:
            b = uc.reg_read(UC_ARM_REG_R0) & 0xFF
            tx.append(b)
            uc.reg_write(UC_ARM_REG_R0, tx[0] if (b == 0xFF and tx) else 0)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif addr in noops:
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    h = mu.hook_add(UC_HOOK_CODE, _hk)
    try:
        mu.reg_write(UC_ARM_REG_SP, 0x20003800)
        mu.reg_write(UC_ARM_REG_LR, sentinel | 1)
        mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        mu.emu_start(hs.b6_fn_va | 1, 0, count=200000)
        ok = (mu.reg_read(UC_ARM_REG_PC) & ~1) == sentinel and (mu.reg_read(UC_ARM_REG_R0) == 0)
    finally:
        mu.hook_del(h)
    return ok, bytes(tx)


def verify_native_ttl_suite(spec, patched: bytes, orig: bytes,
                            touch_ui: bool = True) -> list[tuple[bool, str]]:
    """全 5 品牌（Canon / Sony / Nikon / Fuji / OM）双 MCU Unicorn 端到端实证套件。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR,
    )

    nspec = get_spec(spec.device_id)
    assert nspec is not None and nspec.hs_spec is not None
    hs = nspec.hs_spec
    base = spec.base
    out: list[tuple[bool, str]] = []

    # ---- 1) 静态一致性与边界保护校验 ----
    nttl_regions, meta = native_ttl_patched_regions(nspec, orig_image=orig, base=base)
    main_layout = meta["main"]
    main_sz = main_layout["size"]
    all_match = all(
        bytes(patched[va - base : va - base + len(after)]) == after
        for va, _b, after, _d in nttl_regions
    )
    cave_rest = bytes(patched[NTTL_INJ_BASE - base + main_sz : NTTL_INJ_BASE - base + NTTL_INJ_SIZE])
    cave_ff_ok = (cave_rest == b"\xff" * len(cave_rest))
    shadow_ring_ok = (
        patched[0x081EC000 - base : 0x081F4000 - base] == orig[0x081EC000 - base : 0x081F4000 - base]
    )
    hs_cave_sz = meta["hotshoe"]["size"]
    if hs.builder_name == "canon_x3c_v1":
        hs_cave_main_off = (hs.hs_main_va_base + (hs.hs_cave_va - hs.hs_flash_base)) - base
        hs_rest = bytes(patched[hs_cave_main_off + hs_cave_sz : hs_cave_main_off + hs.hs_cave_size])
        hs_tail_ok = (hs_rest == b"\x00" * len(hs_rest))
        hs_desc = "热靴洞=%d/%d B(余0x00=%s)" % (hs_cave_sz, hs.hs_cave_size, hs_tail_ok)
    else:
        hs_c2_sz = meta["hotshoe"]["cave2_size"]
        hs_tail_ok = (hs_cave_sz == 94 and hs_cave_sz <= hs.hs_cave_size and hs_c2_sz <= hs.cave2_size)
        hs_desc = "热靴双洞=cave1:%d/%d B + cave2:%d/%d B(%dB 0xBA)" % (
            hs_cave_sz, hs.hs_cave_size, hs_c2_sz, hs.cave2_size, nspec.ba_frame_len,
        )
    out.append((
        all_match and cave_ff_ok and shadow_ring_ok and hs_tail_ok,
        "native_ttl(%s) 静态边界实证: %d 补丁点匹配=%s 主控洞=%d/%d B(余0xFF=%s) Shadow环0差异=%s %s"
        % (nspec.device_id, len(nttl_regions), all_match, main_sz, NTTL_INJ_SIZE, cave_ff_ok,
           shadow_ring_ok, hs_desc),
    ))

    # ---- 2) Cortex-M0 热靴子 MCU Unicorn 实证（从主控 0x081F4000 切出已修补热靴二进制运行！）----
    hs_patched = bytes(patched[hs.hs_main_va_base - base : hs.hs_main_va_base - base + hs.hs_img_size])
    m0_godox_frame = b""
    ba_ref_frame = b""
    exp_a_e5_ref = 0x78

    if nspec.brand_key == "canon":
        m0_godox_ok, m0_godox_raw = _emu_hs_m0_frame(
            hs_patched, proto_mode=0, cam_id=0x1B, cam_fec_applied=1,
            mode_sync=0x00, b4_state=0x0A, stale_179=0,
            hs_grp_mode=[0, 0, 6, 6, 6],
            fec_canon=[0, 0, 0, 0, 0],
            raw_b0=[0xA8, 0xA0, 0x80, 0x80, 0x80],
            pre_ref=[0xA0, 0xA0, 0xA0, 0xA0, 0xA0],
        )
        m0_godox_frame = m0_godox_raw[:9]
        out.append((
            m0_godox_ok and len(m0_godox_raw) == 10 and m0_godox_frame[0] == 0xB6
            and m0_godox_frame[3] == 0xA0 and m0_godox_frame[4] == 0x98,
            "热靴 STM32F0 Godox 原版实证: 9B 0xB6=%s (cam_id=0x1B 原版-8偏置 grpA=0x%02X grpB=0x%02X)"
            % (m0_godox_frame.hex(" "), m0_godox_frame[3] if len(m0_godox_frame) > 3 else 0,
               m0_godox_frame[4] if len(m0_godox_frame) > 4 else 0),
        ))
        canon_frames: dict[int, bytes] = {}
        all_canon_ok = True
        for cid in (0x09, 0x11, 0x1B, 0x21, 0x39, 0x27):
            ok_c, raw_c = _emu_hs_m0_frame(
                hs_patched, proto_mode=1, cam_id=cid, cam_fec_applied=0,
                mode_sync=0x02, b4_state=0x0A, stale_179=1,
                hs_grp_mode=[1, 0, 1, 6, 6],
                fec_canon=[0x00, 0x00, 0xF8, 0x00, 0x00],
                raw_b0=[0x70, 0x60, 0x80, 0xA0, 0xA0],
                pre_ref=[0x98, 0xA0, 0xA4, 0xA0, 0xA0],
            )
            fr = raw_c[:25]
            csum_exp = (0xBB + sum(fr[1:24])) & 0xFF if len(fr) == 25 else -1
            if not (ok_c and len(raw_c) == 26 and fr[0] == 0xBA and fr[24] == csum_exp):
                all_canon_ok = False
            canon_frames[cid] = fr
        unique_frames = set(canon_frames.values())
        ba_ref_frame = canon_frames[0x1B]
        exp_a_e5_ref = 0x78
        out.append((
            all_canon_ok and len(unique_frames) == 1 and len(ba_ref_frame) == 25,
            "热靴 STM32F0 Canon 原版 6 机身零偏置实证 (09/11/1B/21/39/27 + stale_179=1): 全部产出完全一致 25B 0xBA (csum=0x%02X)"
            % (ba_ref_frame[24] if len(ba_ref_frame) == 25 else 0),
        ))
    else:
        # 通用 94B 双洞 M0 实证：1) hook_va mode=0 精确恢复 + mode=1 ACK=0xBA + NACK=0x00 重试
        r_m0 = _emu_hs_dual_cave_hook(hs_patched, hs, proto_mode=0, ack=0xBA)
        m0_rest_ok = (r_m0["pc"] == hs.hs_hook_va + 4 and r_m0["tx"] == b"")
        if hs.mode0_restore_op == "ptr_add_imm_and_r1":
            m0_rest_ok &= (r_m0["r0"] == hs.mode_ram + hs.mode0_restore_delta and r_m0["r1"] == hs.mode0_restore_r1_imm)
        elif hs.mode0_restore_op == "ldrb_sub_imm":
            m0_rest_ok &= (r_m0["r0"] == r_m0["exp"][18])
        elif hs.mode0_restore_op == "ptr_add_imm_and_r5_sp":
            m0_rest_ok &= (r_m0["r0"] == hs.mode_ram + hs.mode0_restore_delta and r_m0["r5"] == 0x20001800)

        r_ack = _emu_hs_dual_cave_hook(hs_patched, hs, proto_mode=1, ack=0xBA)
        exp_tx_ack = bytes([0xBA]) + r_ack["exp"] + bytes([(0xBB + sum(r_ack["exp"])) & 0xFF, 0xFF])
        retry_ack = r_ack["r7"] if hs.retry_kind == "reg_r7" else r_ack["sp_c"]
        m1_ack_ok = (r_ack["pc"] == hs.epilog_va and r_ack["tx"] == exp_tx_ack and retry_ack == 0)

        r_nack = _emu_hs_dual_cave_hook(hs_patched, hs, proto_mode=1, ack=0x00)
        retry_nack = r_nack["r7"] if hs.retry_kind == "reg_r7" else r_nack["sp_c"]
        m1_nack_ok = (r_nack["pc"] == hs.epilog_va and retry_nack == 1)
        out.append((
            m0_rest_ok and m1_ack_ok and m1_nack_ok,
            "热靴 STM32F0 94B 双洞桩实证 (%s): mode0原版恢复=%s | mode1 %dB 0xBA+ACK(retry=%d)=%s | NACK(retry=%d)=%s"
            % (nspec.device_id, m0_rest_ok, nspec.ba_frame_len, retry_ack, m1_ack_ok, retry_nack, m1_nack_ok),
        ))

        # 2) 从 b6_fn_va 端到端完整实跑热靴（同时证明 spi0->b spi1 与 dly0->b dly1 去重跳转 100% 正常工作！）
        if nspec.brand_key == "sony":
            ref_ram = {
                0x20000056: 0x0A,                                         # sync=Normal
                0x20000044: 0, 0x20000045: 1, 0x20000046: 0, 0x20000047: 6, 0x20000048: 6,
                0x20000051: 0, 0x20000052: 0, 0x20000053: 0xFA, 0x20000054: 0, 0x20000055: 0,  # C=+1.0EV (-6)
                0x20000057: 0x13, 0x20000058: 0x20, 0x20000059: 0x23, 0x2000005A: 0, 0x2000005B: 0,
                0x20000061: 0, 0x2000006E: 1, 0x20000070: 0, 0x2000009B: 0x33,
            }
            exp_a_e5_ref = 0x80
        elif nspec.brand_key == "nikon":
            ref_ram = {
                0x20000028: 0,                                            # eshutter_fp_flag = 0
                0x2000007B: 0,
                0x2000007C: 0, 0x2000007D: 1, 0x2000007E: 0, 0x2000007F: 0, 0x20000080: 6,
                0x2000008C: 0, 0x2000008D: 0, 0x2000008E: 0, 0x2000008F: 0xFA, 0x20000090: 0,  # D=+1.0EV (-6)
                0x2000009F: 0x0A,
                0x200000A0: 0x36, 0x200000A1: 0x60, 0x200000A2: 0x96,     # rawA=0x36(1/256), rawC=0x96(1/1)
                0x200000AD: 0x1E,                                         # ISO 100
                0x200000B2: 0x00,                                         # cam_fec = 0
                0x200000E3: 0,                                            # is_hss = 0
            }
            exp_a_e5_ref = 0x80
        elif nspec.brand_key == "fuji":
            ref_ram = {
                0x20000056: 0x0A, 0x20000075: 1, 0x2000006E: 0, 0x20000061: 0, 0x20000070: 0,
                0x20000043: 0, 0x20000044: 1, 0x20000045: 0, 0x20000046: 6, 0x20000047: 6,
                0x20000050: 0, 0x20000051: 0, 0x20000052: 0xFA, 0x20000053: 0, 0x20000054: 0,
                0x20000057: 0x28, 0x20000058: 0x28, 0x20000059: 0x40, 0x2000005A: 0, 0x2000005B: 0,
            }
            exp_a_e5_ref = 0x80
        else:  # olympus
            ref_ram = {
                0x2000004C: 0x0A, 0x20000053: 0x6D, 0x20000079: 0x0A,
                0x20000039: 0, 0x2000003A: 1, 0x2000003B: 0, 0x2000003C: 6, 0x2000003D: 6,
                0x20000046: 0, 0x20000047: 0, 0x20000048: 0, 0x20000049: 0, 0x2000004A: 0,
                0x2000004D: 0x0A, 0x2000004E: 0x20, 0x2000004F: 0x4A, 0x20000050: 0, 0x20000051: 0,
            }
            exp_a_e5_ref = 0x80

        ok_g0, raw_g0 = _emu_hs_dual_cave_b6_full(hs_patched, hs, proto_mode=0, ram_init=ref_ram)
        m0_godox_frame = raw_g0[:9]
        ok_n1, raw_n1 = _emu_hs_dual_cave_b6_full(hs_patched, hs, proto_mode=1, ram_init=ref_ram)
        ba_ref_frame = raw_n1[:nspec.ba_frame_len]
        csum_n1 = (0xBB + sum(ba_ref_frame[1:-1])) & 0xFF if len(ba_ref_frame) == nspec.ba_frame_len else -1
        out.append((
            ok_g0 and len(raw_g0) == 10 and m0_godox_frame[0] == 0xB6
            and ok_n1 and len(raw_n1) == nspec.ba_frame_len + 1
            and ba_ref_frame[0] == 0xBA and ba_ref_frame[-1] == csum_n1,
            "热靴 STM32F0 全函数 b6_fn_va 端到端实证 (spi0->spi1/dly0->dly1): mode0->9B 0xB6=%s | mode1->%dB 0xBA(csum=0x%02X)=%s"
            % (m0_godox_frame.hex(" "), len(ba_ref_frame), ba_ref_frame[-1] if ba_ref_frame else 0, ok_n1),
        ))

    # ---- 3) Cortex-M33 主控 Unicorn 仿真环境初始化 ----
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x08000000, 0x00200000)
    uc.mem_map(0x20000000, 0x00040000)
    uc.mem_map(0x20180000, 0x00010000)      # TTL_ITEM_RAM + TTL_TELEM_RAM
    uc.mem_map(0x42020000, 0x00002000)      # GPIO
    uc.mem_map(0x46002000, 0x00001000)      # SPI1 MMIO
    uc.mem_write(base, patched)
    sentinel = 0x2003E000
    stack_top = 0x2003FF00
    uc.mem_write(sentinel, bytes.fromhex("fee7"))

    rf_props: list[tuple[int, int, int]] = []
    spi_acks: list[bytes] = []
    a0_tx_calls: list[tuple[bytes, int]] = []
    prearm_cnt = [0]

    def _hk_main(_u, addr, _sz, _ud):
        if addr == nspec.send_prop_fn:
            rf_props.append((
                _u.reg_read(UC_ARM_REG_R0) & 0xFF,
                _u.reg_read(UC_ARM_REG_R1) & 0xFF,
                _u.reg_read(UC_ARM_REG_R2) & 0xFF,
            ))
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == nspec.delay_us_tim_fn:
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == nspec.spi_slave_tx_fn:
            ptr = _u.reg_read(UC_ARM_REG_R0)
            ln = _u.reg_read(UC_ARM_REG_R1) & 0xFF
            spi_acks.append(bytes(_u.mem_read(ptr, ln)))
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == nspec.hotshoe_prearm_fn:
            prearm_cnt[0] += 1
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == nspec.hs_master_tx_fn:
            ptr = _u.reg_read(UC_ARM_REG_R0)
            ln = _u.reg_read(UC_ARM_REG_R1) & 0xFF
            a0_tx_calls.append((bytes(_u.mem_read(ptr, ln)), ln))
            _u.reg_write(UC_ARM_REG_R0, 0)
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR) | 1)

    h_m = uc.hook_add(UC_HOOK_CODE, _hk_main)

    def _call_m(va: int, r0: int = 0, r1: int = 0, r2: int = 0, max_n: int = 200000) -> int:
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.reg_write(UC_ARM_REG_R0, r0 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R1, r1 & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_R2, r2 & 0xFFFFFFFF)
        uc.emu_start(va | 1, sentinel, count=max_n)
        return uc.reg_read(UC_ARM_REG_R0)

    def _feed_spi_frame(frame: bytes) -> None:
        uc.mem_write(nspec.rx_idx_ram, b"\x00")
        uc.mem_write(nspec.rx_buf_ram, b"\x00" * 26)
        uc.mem_write(nspec.rx_flag1_ram, b"\x00")
        uc.mem_write(nspec.rx_flag2_ram, b"\x00")
        uc.mem_write(0x20000085, b"\x01")
        uc.mem_write(nspec.g_sys_cfg + 7, b"\x00")
        for b in frame:
            _call_m(nspec.spi_rx_fn, r0=b)

    def _setup_groups(cfg_list: list[tuple[int, int]]) -> None:
        uc.mem_write(nspec.g_groups, b"\x00" * 160)
        for idx_g, (mode, flg) in enumerate(cfg_list):
            g_va = nspec.g_groups + idx_g * 10
            uc.mem_write(g_va, bytes([mode, 0x20, 0x1E, flg, 0, 0, 0, 0, 0, 0]))

    def _mk_ba(payload: list[int]) -> bytes:
        assert len(payload) == nspec.ba_frame_len - 2
        return bytes([0xBA] + payload + [(0xBB + sum(payload)) & 0xFF])

    try:
        # ---- 3a) 主控 0xD0 同步帧构建（TTL_PROTO=0 / 1 / 0xFF 清洗）与 0xA0 异步热推 ----
        _setup_groups([(1, 0xC0), (0, 0xC0), (1, 0xC0), (0, 0x00), (0, 0x00)])
        d0_res = {}
        for proto_v in (0, 1, 0xFF):
            uc.mem_write(TTL_PROTO_RAM, bytes([proto_v]))
            uc.mem_write(nspec.d0_buf_ram, b"\x00" * 24)
            _call_m(nspec.d0_build_fn)
            buf24 = bytes(uc.mem_read(nspec.d0_buf_ram, 24))
            csum_ok = (buf24[23] == ((0xD1 + sum(buf24[:23])) & 0xFF))
            d0_res[proto_v] = (buf24[7], buf24[8], csum_ok)
        ok_d0 = (d0_res[0] == (0, 0x81, True) and d0_res[1] == (1, 0x81, True) and d0_res[0xFF] == (0, 0x81, True))
        out.append((
            ok_d0,
            "主控 0xD0 同步帧钩子实证: mode=0->b7=%d, mode=1->b7=%d, 擦除0xFF->b7=%d (b8=0x81 & 0xD1校验和全通过)"
            % (d0_res[0][0], d0_res[1][0], d0_res[0xFF][0]),
        ))

        a0_tx_calls.clear()
        uc.mem_write(TTL_PROTO_RAM, b"\x01")
        _call_m(main_layout["hlp_push_a0_async"])
        ok_a0 = (
            len(a0_tx_calls) == 1
            and a0_tx_calls[0][1] == 24
            and a0_tx_calls[0][0][0] == 0xA0
            and a0_tx_calls[0][0][8] == 1
            and a0_tx_calls[0][0][9] == 0x81
        )
        out.append((
            ok_a0,
            "主控异步 0xA0 热推 hlp_push_a0_async 实证: len=%d hdr=0x%02X byte[8]=%d(->HS 0x%08X) byte[9]=0x%02X"
            % (a0_tx_calls[0][1] if a0_tx_calls else 0,
               a0_tx_calls[0][0][0] if a0_tx_calls else 0,
               a0_tx_calls[0][0][8] if a0_tx_calls else -1,
               hs.mode_ram,
               a0_tx_calls[0][0][9] if a0_tx_calls else 0),
        ))

        # ---- 4) 双 MCU 真实闭环：把 STM32F0 产出的真实 0xBA 直接喂入主控 SPI1 RX ----
        uc.mem_write(TTL_PROTO_RAM, b"\x01")
        uc.mem_write(nspec.glob_flags_ram, b"\x80")   # Gr mode bit7=1
        uc.mem_write(nspec.gr_pend_ram, b"\x00")
        uc.mem_write(nspec.tcm_buf_ram, struct.pack("<5H", 0x100, 0x100, 0x100, 0x100, 0x100))
        uc.mem_write(TTL_TELEM_RAM, b"\x00" * 32)
        if nspec.brand_key == "nikon":
            # Nikon 额外覆盖 D 组活跃 TTL（验证根除 OEM D/E 组强转 M 缺陷！）
            _setup_groups([(1, 0xC0), (0, 0xC0), (1, 0xC0), (1, 0xC0), (0, 0x00)])
        else:
            _setup_groups([(1, 0xC0), (0, 0xC0), (1, 0xC0), (0, 0x00), (0, 0x00)])
        rf_props.clear()
        spi_acks.clear()
        prearm_cnt[0] = 0
        _feed_spi_frame(ba_ref_frame)
        tcm_vals = struct.unpack("<5H", uc.mem_read(nspec.tcm_buf_ram, 10))
        telem = bytes(uc.mem_read(TTL_TELEM_RAM, 24))

        if nspec.brand_key == "canon":
            exp_gr_rf = [
                (0x50, 0xE0, 0x12), (0x50, 0xE1, 0x3D), (0x50, 0xB3, 0x00),
                (0x0A, 0xE2, 0x98), (0x0A, 0xE3, 0x70), (0x0A, 0xE4, 0x00), (0x0A, 0xE5, 0x78),
                (0x0C, 0xE2, 0xA4), (0x0C, 0xE3, 0x80), (0x0C, 0xE4, 0xF8), (0x0C, 0xE5, 0x84),
                (0x50, 0xB4, 0x02),
            ]
            ok_ba = (
                rf_props == exp_gr_rf and spi_acks == [b"\xba"]
                and tcm_vals[0] == 0x78 and tcm_vals[1] == 0x100 and tcm_vals[2] == 0x84
                and telem[0] == 0x12 and telem[1] == 0x3D and telem[2] == 0x05 and telem[3] == 0x00
                and telem[0x13] == 0x78 and telem[0x15] == 0x84
                and uc.mem_read(nspec.gr_pend_ram, 1)[0] == 1 and prearm_cnt[0] == 0
            )
        elif nspec.brand_key == "sony":
            exp_gr_rf = [
                (0x50, 0xE0, 0x22), (0x50, 0xE1, 0x3D), (0x50, 0xB3, 0x00),
                (0x0A, 0xE2, 0x33), (0x0A, 0xE3, 0x13), (0x0A, 0xE4, 0x00), (0x0A, 0xE5, 0x80),
                (0x0C, 0xE2, 0x33), (0x0C, 0xE3, 0x23), (0x0C, 0xE4, 0xFA), (0x0C, 0xE5, 0xA8),
                (0x50, 0xB4, 0x02),
            ]
            ok_ba = (
                rf_props == exp_gr_rf and spi_acks == [b"\xba"]
                and tcm_vals[0] == 0x80 and tcm_vals[1] == 0x100 and tcm_vals[2] == 0xA8
                and telem[0] == 0x22 and telem[2] == 0x05 and uc.mem_read(nspec.gr_pend_ram, 1)[0] == 1
            )
        elif nspec.brand_key == "nikon":
            exp_gr_rf = [
                (0x50, 0xE0, 0x32), (0x50, 0xE1, 0x3D), (0x50, 0xB3, 0x00),
                (0x0A, 0xE2, 0x1E), (0x0A, 0xE3, 0x36), (0x0A, 0xE4, 0x00), (0x0A, 0xE5, 0x80),
                (0x0C, 0xE2, 0x1E), (0x0C, 0xE3, 0x96), (0x0C, 0xE4, 0x00), (0x0C, 0xE5, 0xC0),
                (0x0D, 0xE2, 0x1E), (0x0D, 0xE3, 0x36), (0x0D, 0xE4, 0xFA), (0x0D, 0xE5, 0x88),
                (0x50, 0xB4, 0x02),
            ]
            ok_ba = (
                rf_props == exp_gr_rf and spi_acks == [b"\xba"]
                and tcm_vals[0] == 0x80 and tcm_vals[1] == 0x100 and tcm_vals[2] == 0xC0 and tcm_vals[3] == 0x88
                and telem[0] == 0x32 and telem[2] == 0x0D and uc.mem_read(nspec.gr_pend_ram, 1)[0] == 1
            )
        elif nspec.brand_key == "fuji":
            exp_gr_rf = [
                (0x50, 0xE0, 0x42), (0x50, 0xE1, 0x3D), (0x50, 0xB3, 0x00),
                (0x0A, 0xE2, 0x01), (0x0A, 0xE3, 0x28), (0x0A, 0xE4, 0x00), (0x0A, 0xE5, 0x80),
                (0x0C, 0xE2, 0x01), (0x0C, 0xE3, 0x40), (0x0C, 0xE4, 0xFA), (0x0C, 0xE5, 0xA8),
                (0x50, 0xB4, 0x02),
            ]
            ok_ba = (
                rf_props == exp_gr_rf and spi_acks == [b"\xba"]
                and tcm_vals[0] == 0x80 and tcm_vals[1] == 0x100 and tcm_vals[2] == 0xA8
                and telem[0] == 0x42 and telem[2] == 0x05 and uc.mem_read(nspec.gr_pend_ram, 1)[0] == 1
            )
        else:  # olympus
            exp_gr_rf = [
                (0x50, 0xE0, 0x52), (0x50, 0xE1, 0x3D), (0x50, 0xB3, 0x00),
                (0x0A, 0xE2, 0x6D), (0x0A, 0xE3, 0x0A), (0x0A, 0xE4, 0x00), (0x0A, 0xE5, 0x80),
                (0x0C, 0xE2, 0x6D), (0x0C, 0xE3, 0x4A), (0x0C, 0xE4, 0x00), (0x0C, 0xE5, 0xC0),
                (0x50, 0xB4, 0x02),
            ]
            ok_ba = (
                rf_props == exp_gr_rf and spi_acks == [b"\xba"]
                and tcm_vals[0] == 0x80 and tcm_vals[1] == 0x100 and tcm_vals[2] == 0xC0
                and telem[0] == 0x52 and telem[2] == 0x05 and uc.mem_read(nspec.gr_pend_ram, 1)[0] == 1
            )
        out.append((
            ok_ba,
            "双MCU端到端闭环 (M0->M33 SPI1 %dB 0xBA, Proto 0x%02X Gr混合): ACK=0xBA, %d帧0xE0..0xE5精确匹配, TCM=(A=0x%02X,B=未改,C=0x%02X), mask=0x%02X"
            % (nspec.ba_frame_len, nspec.proto_id << 4, len(rf_props), tcm_vals[0], tcm_vals[2], telem[2]),
        ))

        # ---- 5 & 6) 各品牌实证原版爆闪/溢出/断层 Bug 根除 + HSS 快门 + 防双重补偿 ----
        uc.mem_write(nspec.glob_flags_ram, b"\x00")
        if nspec.brand_key == "canon":
            _setup_groups([(1, 0xC0), (0, 0x00), (1, 0xC0), (0, 0x00), (0, 0x00)])
            ok_m0_sat, ba_sat_raw = _emu_hs_m0_frame(
                hs_patched, proto_mode=1, cam_id=0x21, cam_fec_applied=0,
                mode_sync=0x00, b4_state=0x1A, stale_179=0,
                hs_grp_mode=[1, 6, 1, 6, 6],
                fec_canon=[0x18, 0x00, 0xE8, 0x00, 0x00],
                raw_b0=[0x04, 0x00, 0xF8, 0x00, 0x00],
                pre_ref=[0xB0, 0xA0, 0x90, 0xA0, 0xA0],
            )
            uc.mem_write(nspec.prearm_flag_ram, b"\x28")
            uc.mem_write(nspec.rx_hss_ram, b"\x00")
            rf_props.clear(); prearm_cnt[0] = 0
            _feed_spi_frame(ba_sat_raw[:25])
            a_e5 = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            c_e5 = [v for g, k, v in rf_props if g == 0x0C and k == 0xE5]
            hdr_e0 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE0]
            b4_e1 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE1]
            ok_sat = (
                ok_m0_sat and a_e5 == [0x00] and c_e5 == [0xFF] and hdr_e0 == [0x11] and b4_e1 == [0x25]
                and uc.mem_read(nspec.rx_hss_ram, 1)[0] == 1 and uc.mem_read(nspec.prearm_flag_ram, 1)[0] == 0
                and prearm_cnt[0] == 0
            )
            out.append((
                ok_sat,
                "Canon 32-bit 饱和防爆闪/黑屏 + HSS 实证: 下溢(-36)->0x%02X 上溢(288)->0x%02X hdr=0x%02X b4=0x%02X prearm=0x%02X"
                % (a_e5[0] if a_e5 else -1, c_e5[0] if c_e5 else -1, hdr_e0[0] if hdr_e0 else -1,
                   b4_e1[0] if b4_e1 else -1, uc.mem_read(nspec.prearm_flag_ram, 1)[0]),
            ))
            ok_m0_cf, ba_cf_raw = _emu_hs_m0_frame(
                hs_patched, proto_mode=1, cam_id=0x09, cam_fec_applied=1,
                mode_sync=0x08, b4_state=0x2A, stale_179=0,
                hs_grp_mode=[1, 6, 6, 6, 6],
                fec_canon=[0xE8, 0, 0, 0, 0], raw_b0=[0x70, 0, 0, 0, 0], pre_ref=[0xA0] * 5,
            )
            _setup_groups([(1, 0xC0), (0, 0x00), (0, 0x00), (0, 0x00), (0, 0x00)])
            rf_props.clear()
            _feed_spi_frame(ba_cf_raw[:25])
            cf_e5 = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            cf_e0 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE0]
            cf_e1 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE1]
            out.append((
                ok_m0_cf and cf_e5 == [0x70] and cf_e0 == [0x1C] and cf_e1 == [0x2D],
                "Canon cam_fec=1 防双重补偿 + 后帘同步实证: eff=0x%02X hdr=0x%02X b4=0x%02X"
                % (cf_e5[0] if cf_e5 else -1, cf_e0[0] if cf_e0 else -1, cf_e1[0] if cf_e1 else -1),
            ))

        elif nspec.brand_key == "sony":
            # Bug #1: HSS 负 FEC 下溢 +3 EV 爆闪 (raw=0x0A, fec=+18(-3EV) -> 0x6F 而非原版 0x1E 爆闪!) + 极端上溢钳位 0xFF
            _setup_groups([(1, 0xC0), (0, 0x00), (1, 0xC0), (0, 0x00), (0, 0x00)])
            uc.mem_write(nspec.prearm_flag_ram, b"\x28")
            uc.mem_write(nspec.rx_hss_ram, b"\x00")
            rf_props.clear(); prearm_cnt[0] = 0
            # [sync=0x1A, grp0..4, fec0..4(A=+18/-3EV, C=-18/+3EV), raw0..4(A=0x0A, C=0xFF), hss_aux=0, cam_fec=1, aux70=0, mi_rx9=0x2A]
            ba_son_hss = _mk_ba([0x1A, 0, 6, 0, 6, 6, 0x12, 0, 0xEE, 0, 0, 0x0A, 0, 0xFF, 0, 0, 0, 1, 0, 0x2A])
            _feed_spi_frame(ba_son_hss)
            a_e5 = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            c_e5 = [v for g, k, v in rf_props if g == 0x0C and k == 0xE5]
            hdr_e0 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE0]
            b4_e1 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE1]
            ok_son_bug = (
                a_e5 == [0x6F] and c_e5 == [0xFF] and hdr_e0 == [0x21] and b4_e1 == [0x25]
                and uc.mem_read(nspec.rx_hss_ram, 1)[0] == 1 and uc.mem_read(nspec.prearm_flag_ram, 1)[0] == 0
                and prearm_cnt[0] == 0
            )
            out.append((
                ok_son_bug,
                "Sony 原版 HSS +3EV 爆闪缺陷根除 + 32-bit 钳位实证: raw=0x0A/fec=-3EV->0x%02X(零爆闪) raw=0xFF->0x%02X hdr=0x%02X prearm=0x%02X"
                % (a_e5[0] if a_e5 else -1, c_e5[0] if c_e5 else -1, hdr_e0[0] if hdr_e0 else -1,
                   uc.mem_read(nspec.prearm_flag_ram, 1)[0]),
            ))
            # Bug #2 & #3: cam_fec_flag==2 防双重补偿 (hdr=0x28) + 特殊 sync=0x08 HSS (hss_aux=1, aux_70=1 -> hdr=0x21)
            _setup_groups([(1, 0xC0), (0, 0x00), (0, 0x00), (0, 0x00), (0, 0x00)])
            rf_props.clear(); prearm_cnt[0] = 0
            ba_son_cf = _mk_ba([0x0A, 0, 6, 6, 6, 6, 0xEE, 0, 0, 0, 0, 0x13, 0, 0, 0, 0, 0, 2, 0, 0x33])
            _feed_spi_frame(ba_son_cf)
            cf_e5 = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            cf_e0 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE0]
            rf_props.clear(); prearm_cnt[0] = 0
            ba_son_s08 = _mk_ba([0x08, 0, 6, 6, 6, 6, 0x12, 0, 0, 0, 0, 0x00, 0, 0, 0, 0, 1, 1, 1, 0x20])
            _feed_spi_frame(ba_son_s08)
            s08_e5 = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            s08_e0 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE0]
            out.append((
                cf_e5 == [0x80] and cf_e0 == [0x28] and s08_e5 == [0x54] and s08_e0 == [0x21] and prearm_cnt[0] == 0,
                "Sony cam_fec=2 防双重补偿(eff=0x%02X hdr=0x%02X) + sync=0x08 特殊HSS(eff=0x%02X hdr=0x%02X) 实证"
                % (cf_e5[0] if cf_e5 else -1, cf_e0[0] if cf_e0 else -1,
                   s08_e5[0] if s08_e5 else -1, s08_e0[0] if s08_e0 else -1),
            ))

        elif nspec.brand_key == "nikon":
            # Bug #1 (ISO > 0x60 如 Z8/Z9 扩展高感 ISO 409600 = 0x6C 不归零/不锁 0xC0) + Bug #2 (HSS 8-bit uxtb 回绕根除!)
            _setup_groups([(1, 0xC0), (0, 0x00), (1, 0xC0), (0, 0x00), (0, 0x00)])
            uc.mem_write(nspec.prearm_flag_ram, b"\x28")
            uc.mem_write(nspec.rx_hss_ram, b"\x00")
            rf_props.clear(); prearm_cnt[0] = 0
            # [sync=0x1A, is_hss=1, iso=0x6C(>0x60!), cam_fec=0, grp0..4, fec0..4(C=-18/+3EV), rawA=0xFA, rawB=0, rawC=0xA0, cam_flags=0, eshutter=0]
            ba_nik_iso = _mk_ba([0x1A, 1, 0x6C, 0, 0, 6, 0, 6, 6, 0, 0, 0xEE, 0, 0, 0xFA, 0, 0xA0, 0, 0])
            _feed_spi_frame(ba_nik_iso)
            iso_a = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            iso_c = [v for g, k, v in rf_props if g == 0x0C and k == 0xE5]
            iso_e0 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE0]
            # HSS 高能 8-bit 回绕测试: iso=0x1E, rawA=0xA0 -> OEM uxtb(0x14C)=0x4C 回绕; 我们: 0xB3!
            rf_props.clear(); prearm_cnt[0] = 0
            ba_nik_wrap = _mk_ba([0x1A, 1, 0x1E, 0, 0, 6, 6, 6, 6, 0, 0, 0, 0, 0, 0xA0, 0, 0, 0, 0])
            _feed_spi_frame(ba_nik_wrap)
            wr_a = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            wr_e1 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE1]
            ok_nik_bug = (
                iso_a == [0x87] and iso_c == [0x63] and iso_e0 == [0x31]
                and wr_a == [0xB3] and wr_e1 == [0x25]
                and uc.mem_read(nspec.prearm_flag_ram, 1)[0] == 0 and prearm_cnt[0] == 0
            )
            out.append((
                ok_nik_bug,
                "Nikon 高ISO(>0x60)不归零(ISO=0x6C->A=0x%02X,C=0x%02X) + HSS无8-bit回绕(rawA=0xA0->0x%02X) + prearm实证"
                % (iso_a[0] if iso_a else -1, iso_c[0] if iso_c else -1, wr_a[0] if wr_a else -1),
            ))
            # eshutter_fp_flag (0x20000028) == 1 强制关闭 HSS + cam_fec 生效
            _setup_groups([(1, 0xC0), (0, 0x00), (0, 0x00), (0, 0x00), (0, 0x00)])
            rf_props.clear(); prearm_cnt[0] = 0
            # is_hss_raw=1 但 eshutter_fp=1 -> 退回 Normal! iso=0x1E, cam_fec=-6(+1EV), rawA=0x36 -> E12=294, diff=12 -> eff=0x88
            ba_nik_es = _mk_ba([0x0A, 1, 0x1E, 0xFA, 0, 6, 6, 6, 6, 0, 0, 0, 0, 0, 0x36, 0, 0, 0, 1])
            _feed_spi_frame(ba_nik_es)
            es_e5 = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            es_e0 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE0]
            es_e1 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE1]
            out.append((
                es_e5 == [0x88] and es_e0 == [0x38] and es_e1 == [0x3D] and prearm_cnt[0] == 0,
                "Nikon eshutter_fp(0x20000028)=1 清零HSS + cam_fec=+1EV 实证: eff=0x%02X hdr=0x%02X b4=0x%02X prearm=%d"
                % (es_e5[0] if es_e5 else -1, es_e0[0] if es_e0 else -1, es_e1[0] if es_e1 else -1, prearm_cnt[0]),
            ))

        elif nspec.brand_key == "fuji":
            # Bug #1: gen1 Normal raw=0x1C/0x1D/0x1E 平滑单调 (0x70/0x71/0x73)，彻底根除原版 raw=0x1D->0x1E +0.8 EV 断层跳变!
            _setup_groups([(1, 0xC0), (0, 0x00), (1, 0xC0), (1, 0xC0), (0, 0x00)])
            rf_props.clear(); prearm_cnt[0] = 0
            ba_fuj_smooth = _mk_ba([0x0A, 1, 0, 0, 0, 0, 6, 0, 0, 6, 0, 0, 0, 0, 0, 0x1C, 0, 0x1D, 0x1E, 0])
            _feed_spi_frame(ba_fuj_smooth)
            f_a = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            f_c = [v for g, k, v in rf_props if g == 0x0C and k == 0xE5]
            f_d = [v for g, k, v in rf_props if g == 0x0D and k == 0xE5]
            out.append((
                f_a == [0x70] and f_c == [0x71] and f_d == [0x73],
                "Fuji gen1 暗部断层跳变根除实证 (raw=0x1C/0x1D/0x1E): eff=(0x%02X,0x%02X,0x%02X) 平滑单调零断层"
                % (f_a[0] if f_a else -1, f_c[0] if f_c else -1, f_d[0] if f_d else -1),
            ))
            # gen0(8 u/EV) HSS + cam_mode=2 防双重补偿 + 32-bit 钳位 (破除 0x50/0x58 硬天花板)
            _setup_groups([(1, 0xC0), (0, 0x00), (1, 0xC0), (0, 0x00), (0, 0x00)])
            uc.mem_write(nspec.prearm_flag_ram, b"\x28")
            rf_props.clear(); prearm_cnt[0] = 0
            ba_fuj_g0 = _mk_ba([0x1A, 0, 2, 0, 0, 0, 6, 0, 6, 6, 0xEE, 0, 0, 0, 0, 0x1E, 0, 0xD0, 0, 0])
            _feed_spi_frame(ba_fuj_g0)
            g0_a = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            g0_c = [v for g, k, v in rf_props if g == 0x0C and k == 0xE5]
            g0_e0 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE0]
            g0_e1 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE1]
            out.append((
                g0_a == [0x80] and g0_c == [0xFF] and g0_e0 == [0x49] and g0_e1 == [0x25]
                and uc.mem_read(nspec.prearm_flag_ram, 1)[0] == 0 and prearm_cnt[0] == 0,
                "Fuji gen0(8u/EV) HSS + cam_mode=2 防双重补偿 + 32-bit 钳位实证: A=0x%02X C=0x%02X hdr=0x%02X prearm=0x%02X"
                % (g0_a[0] if g0_a else -1, g0_c[0] if g0_c else -1, g0_e0[0] if g0_e0 else -1,
                   uc.mem_read(nspec.prearm_flag_ram, 1)[0]),
            ))
            # Fuji sync=0x08 FP-HSS (fp_flag=1, fp_sub=1) + 机身代算 FEC 防重补 + 0x2A 后帘同步实证
            _setup_groups([(1, 0xC0), (0, 0x00), (0, 0x00), (0, 0x00), (0, 0x00)])
            uc.mem_write(nspec.prearm_flag_ram, b"\x28")
            rf_props.clear(); prearm_cnt[0] = 0
            ba_fuj_fp08 = _mk_ba([0x08, 1, 0, 1, 1, 0, 6, 6, 6, 6, 0x12, 0, 0, 0, 0, 0x28, 0, 0, 0, 0])
            _feed_spi_frame(ba_fuj_fp08)
            fp_a = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            fp_e0 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE0]
            fp_e1 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE1]
            rf_props.clear()
            ba_fuj_2nd = _mk_ba([0x2A, 1, 0, 0, 0, 0, 6, 6, 6, 6, 0, 0, 0, 0, 0, 0x28, 0, 0, 0, 0])
            _feed_spi_frame(ba_fuj_2nd)
            r2_e0 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE0]
            r2_e1 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE1]
            out.append((
                fp_a == [0x78] and fp_e0 == [0x49] and fp_e1 == [0x25] and prearm_cnt[0] == 0
                and r2_e0 == [0x44] and r2_e1 == [0x2D],
                "Fuji 卡口 sync=0x08 FP-HSS/机身代算防重补 + 0x2A 后帘同步实证: eff=0x%02X hdr=0x%02X rear=(0x%02X,0x%02X)"
                % (fp_a[0] if fp_a else -1, fp_e0[0] if fp_e0 else -1,
                   r2_e0[0] if r2_e0 else -1, r2_e1[0] if r2_e1 else -1),
            ))

        else:  # olympus
            # Bug #1 (HSS 负 FEC 下溢 +3 EV 爆闪) + Bug #2 (HSS 8-bit uxtb 上溢黑片: raw=0xCA + hss_param=0x6D -> 0xFF 非 0x0C!)
            _setup_groups([(1, 0xC0), (0, 0x00), (1, 0xC0), (0, 0x00), (0, 0x00)])
            uc.mem_write(nspec.prearm_flag_ram, b"\x28")
            uc.mem_write(nspec.rx_hss_ram, b"\x00")
            rf_props.clear(); prearm_cnt[0] = 0
            # pkt2_raw=0x85 (bit7=1 触发 HSS!), hss_param=0x6D (+44), rawA=0xCA (原版 uxtb 回绕 0x0C!), rawC=0x05/fecC=+18(-3EV)
            ba_om_ovf = _mk_ba([0x0A, 0x6D, 0x85, 0, 6, 0, 6, 6, 0, 0, 0x12, 0, 0, 0xCA, 0, 0x05, 0, 0])
            _feed_spi_frame(ba_om_ovf)
            ov_a = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            ov_c = [v for g, k, v in rf_props if g == 0x0C and k == 0xE5]
            ov_e0 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE0]
            ov_e1 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE1]
            ok_om_ovf = (
                ov_a == [0xFF] and ov_c == [0x80] and ov_e0 == [0x51] and ov_e1 == [0x25]
                and uc.mem_read(nspec.rx_hss_ram, 1)[0] == 1 and uc.mem_read(nspec.prearm_flag_ram, 1)[0] == 0
                and prearm_cnt[0] == 0
            )
            out.append((
                ok_om_ovf,
                "OM 原版 HSS 8-bit uxtb 上溢黑片根除 + pkt2 bit7 HSS 实证: raw=0xCA/param=0x6D->0x%02X(零黑片) C=0x%02X hdr=0x%02X prearm=0x%02X"
                % (ov_a[0] if ov_a else -1, ov_c[0] if ov_c else -1, ov_e0[0] if ov_e0 else -1,
                   uc.mem_read(nspec.prearm_flag_ram, 1)[0]),
            ))
            # HSS 下溢 +3 EV 爆闪实证: hss_param=0x15, rawA=0x05, fecA=+18(-3EV) -> 0x54 (严格低3EV, 绝不爆闪!) + sync!=0x0A 仍生效 FEC
            _setup_groups([(1, 0xC0), (0, 0x00), (0, 0x00), (0, 0x00), (0, 0x00)])
            rf_props.clear(); prearm_cnt[0] = 0
            ba_om_und = _mk_ba([0x1A, 0x15, 0x85, 0, 6, 6, 6, 6, 0x12, 0, 0, 0, 0, 0x05, 0, 0, 0, 0])
            _feed_spi_frame(ba_om_und)
            un_a = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            out.append((
                un_a == [0x54] and prearm_cnt[0] == 0,
                "OM 原版 HSS 负FEC下溢 +3EV 爆闪根除实证: hss_param=0x15/raw=0x05/fec=-3EV->0x%02X(严格降3EV零爆闪)"
                % (un_a[0] if un_a else -1),
            ))
            # Panasonic/OM sync=0x08 机身代算 FEC 防重补 + 0x2A 后帘同步实证
            _setup_groups([(1, 0xC0), (0, 0x00), (0, 0x00), (0, 0x00), (0, 0x00)])
            rf_props.clear(); prearm_cnt[0] = 0
            ba_om_08 = _mk_ba([0x08, 0x15, 0x20, 0, 6, 6, 6, 6, 0x12, 0, 0, 0, 0, 0x20, 0, 0, 0, 0])
            _feed_spi_frame(ba_om_08)
            o8_a = [v for g, k, v in rf_props if g == 0x0A and k == 0xE5]
            o8_e0 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE0]
            rf_props.clear()
            ba_om_2nd = _mk_ba([0x2A, 0x15, 0x20, 0, 6, 6, 6, 6, 0, 0, 0, 0, 0, 0x20, 0, 0, 0, 0])
            _feed_spi_frame(ba_om_2nd)
            r2_e0 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE0]
            r2_e1 = [v for g, k, v in rf_props if g == 0x50 and k == 0xE1]
            out.append((
                o8_a == [0x96] and o8_e0 == [0x58] and r2_e0 == [0x54] and r2_e1 == [0x2D],
                "Panasonic/OM 卡口 sync=0x08 机身代算防重补 + 0x2A 后帘同步实证: eff=0x%02X hdr=0x%02X rear=(0x%02X,0x%02X)"
                % (o8_a[0] if o8_a else -1, o8_e0[0] if o8_e0 else -1,
                   r2_e0[0] if r2_e0 else -1, r2_e1[0] if r2_e1 else -1),
            ))

        # ---- 7) 原版预闪实证（Canon/Nikon: 0xB1 顺序+HSS bit7；Sony/Fuji/OM: 0xB2 0xE0..0xE5 + 原版触发）----
        _setup_groups([(1, 0xC0), (1, 0xC0), (0, 0xC0), (0, 0x00), (1, 0xC0)])   # A(0), B(1), E(4) -> mask=0x13
        uc.mem_write(TTL_PROTO_RAM, b"\x01")
        uc.mem_write(nspec.glob_flags_ram, b"\x80")   # Gr bit7=1 -> E0 bit1=1
        proto_hi = (nspec.proto_id & 0x0F) << 4
        if nspec.preflash_cmd == 0xB1:
            rf_props.clear()
            _feed_spi_frame(bytes([0xB1, 0x0B, (0xB2 + 0x0B) & 0xFF]))
            exp_b1_b = [(0x50, 0xE0, proto_hi | 0x02), (0x50, 0xE1, 0x63), (0x50, 0xE5, 0x22), (0x0B, 0xB4, 0x03)]
            b1_b_ok = (rf_props == exp_b1_b and uc.mem_read(nspec.rx_b1_grp_ram, 1)[0] == 0x0B)
            rf_props.clear()
            _feed_spi_frame(bytes([0xB1, 0xD0, (0xB2 + 0xD0) & 0xFF]))   # 0x50 | 0x80 HSS bit7
            exp_b1_hss = [(0x50, 0xE0, proto_hi | 0x03), (0x50, 0xE1, 0x05), (0x50, 0xE5, 0x13), (0x50, 0xB4, 0x03)]
            b1_hss_ok = (rf_props == exp_b1_hss and uc.mem_read(nspec.rx_b1_grp_ram, 1)[0] == 0x50)
            out.append((
                b1_b_ok and b1_hss_ok,
                "Proto 0x%02X 0xB1 预闪零越界实证: 单组B(0x0B)->E1=0x63/E5=0x22=%s | HSS(0xD0)->E0=0x%02X/E1=0x05/E5=0x13=%s"
                % (proto_hi, b1_b_ok, proto_hi | 0x03, b1_hss_ok),
            ))
        else:
            # 0xB2 预闪（4B: [0xB2, grp, pre_pwr, csum], csum 初值 0xB3）
            uc.mem_write(nspec.tcm_brand_ram, bytes([nspec.proto_id + 1 if nspec.proto_id == 2 else nspec.proto_id]))
            rf_props.clear()
            pre_pwr = 0x3A
            _feed_spi_frame(bytes([0xB2, 0x50, pre_pwr, (0xB3 + 0x50 + pre_pwr) & 0xFF]))
            exp_b2_head = [(0x50, 0xE0, proto_hi | 0x02), (0x50, 0xE1, 0x23), (0x50, 0xE5, 0x13)]
            b2_head_ok = (rf_props[:3] == exp_b2_head)
            b2_tail_ok = (
                (0x50, 0xB9, pre_pwr) in rf_props and (0x50, 0xB4, 0x03) in rf_props
                and (0x0A, 0xB1, 0x00) in rf_props
            )
            out.append((
                b2_head_ok and b2_tail_ok,
                "Proto 0x%02X 0xB2 预闪实证: 0xE0(0x%02X)/0xE1(0x23)/0xE5(0x13)=%s + 原版0xB1/0xB9(0x%02X)/0xB4=3=%s"
                % (proto_hi, proto_hi | 0x02, b2_head_ok, pre_pwr, b2_tail_ok),
            ))

        # ---- 8) Godox 原版模式 (TTL_PROTO=0) 100% 向后兼容 ----
        uc.mem_write(TTL_PROTO_RAM, b"\x00")
        uc.mem_write(nspec.glob_flags_ram, b"\x00")
        _setup_groups([(1, 0xC0), (0, 0x00), (0, 0x00), (0, 0x00), (0, 0x00)])
        rf_props.clear()
        _feed_spi_frame(m0_godox_frame)
        has_native_cmd = any(0xE0 <= k <= 0xE5 for _g, k, _v in rf_props)
        has_stock_b9 = any(k == 0xB9 for _g, k, _v in rf_props)
        rf_props.clear()
        if nspec.preflash_cmd == 0xB1:
            _feed_spi_frame(bytes([0xB1, 0x50, (0xB2 + 0x50) & 0xFF]))
        else:
            _feed_spi_frame(bytes([0xB2, 0x50, 0x3A, (0xB3 + 0x50 + 0x3A) & 0xFF]))
        pre_stock_ok = (not any(0xE0 <= k <= 0xE5 for _g, k, _v in rf_props)) and any(k in (0xB1, 0xB4) for _g, k, _v in rf_props)
        out.append((
            (not has_native_cmd) and has_stock_b9 and pre_stock_ok,
            "Godox 原版模式 (mode=0) 100%%向后兼容实证: 0xB6->原版0xB9=%s 零0xE0..0xE5=%s | 0x%02X预闪走原版=%s"
            % (has_stock_b9, not has_native_cmd, nspec.preflash_cmd, pre_stock_ok),
        ))

        # ---- 9) 线性 TCM（1/1..1/8192 在 0.1 EV step=1 与 0.3 EV step=0 + 真实 caller + Godox回退）----
        uc.mem_write(TTL_PROTO_RAM, b"\x01")
        uc.mem_write(nspec.g_sys_cfg + 1, b"\x82")    # min_power = 1/8192 (0x82 = 130)
        uc.mem_write(nspec.g_sys_cfg + 2, b"\x01")    # X3Pro: 1 = 0.1 EV
        tcm_01 = {}
        for eff, exp in ((0xD0, 0x00), (0xC0, 0x00), (0xB8, 0x0A), (0x88, 0x46), (0x58, 0x82), (0x40, 0x82)):
            tcm_01[eff] = (_call_m(nspec.tcm_conv_fn, r0=eff) & 0xFF, exp)
        ok_tcm01 = all(g == e for g, e in tcm_01.values())
        uc.mem_write(nspec.g_sys_cfg + 2, b"\x00")    # X3Pro: 0 = 0.3 EV
        tcm_03 = {}
        for eff, exp in ((0xBD, 3), (0xBA, 7), (0xB8, 10), (0x58, 0x82)):
            tcm_03[eff] = (_call_m(nspec.tcm_conv_fn, r0=eff) & 0xFF, exp)
        ok_tcm03 = all(g == e for g, e in tcm_03.values())
        # 真实调用者 tcm_caller_fn: tcm_buf_ram[0]=0x58 -> g_groups[0].manual_power = 0x82 (1/8192)
        uc.mem_write(nspec.tcm_en_base_ram + 3, b"\x01")
        uc.mem_write(nspec.tcm_buf_ram, struct.pack("<H", 0x58))
        uc.mem_write(nspec.g_groups + 1, b"\x00")
        _call_m(nspec.tcm_caller_fn, r0=0)
        caller_pwr = uc.mem_read(nspec.g_groups + 1, 1)[0]
        # Godox 原版 TCM 回退验证 (TTL_PROTO=0，验证 r0/r1/r2 零破坏且不崩溃)
        uc.mem_write(TTL_PROTO_RAM, b"\x00")
        uc.mem_write(nspec.tcm_brand_ram, b"\x01")
        uc.mem_write(nspec.g_sys_cfg + 1, b"\x50")
        godox_tcm_v = _call_m(nspec.tcm_conv_fn, r0=0xA0, r1=0) & 0xFF
        ok_tcm_all = ok_tcm01 and ok_tcm03 and caller_pwr == 0x82 and godox_tcm_v <= 0x50
        out.append((
            ok_tcm_all,
            "线性 TCM 1/1..1/8192 实证: 0.1EV(0xC0->0,0xB8->10,0x88->70,0x58->130)=%s | 0.3EV(3/7/10/130)=%s | caller->0x%02X | Godox回退=0x%02X"
            % (ok_tcm01, ok_tcm03, caller_pwr, godox_tcm_v),
        ))
    finally:
        uc.hook_del(h_m)

    # ---- 9b) 联合链路实证：hook_rx_ba -> 真 send_prop -> 真 TX4(inj_tx4) -> CC2500 write_reg（自动继承 KEY^ID 与抗重放！）----
    cc_fifo_pkts: list[bytes] = []
    cc_syncs: list[int] = []

    def _hk_rf_chain(_u, addr, _sz, _ud):
        if addr == spec.write_reg:
            reg = _u.reg_read(UC_ARM_REG_R0) & 0xFF
            ptr = _u.reg_read(UC_ARM_REG_R1)
            ln = _u.reg_read(UC_ARM_REG_R2) & 0xFF
            raw = bytes(_u.mem_read(ptr, ln))
            if reg == 0x44 and ln == 2:
                cc_syncs.append((raw[0] << 8) | raw[1])
            elif reg == 0x7F:
                cc_fifo_pkts.append(raw)
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR) | 1)
        elif addr in (spec.strobe, spec.delay_us, spec.gpio_write, nspec.delay_us_tim_fn, nspec.hotshoe_prearm_fn):
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == spec.radio_wake:
            _u.mem_write(spec.busy_flag, b"\x01")
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == nspec.spi_slave_tx_fn:
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR) | 1)

    h_rf = uc.hook_add(UC_HOOK_CODE, _hk_rf_chain)
    try:
        from families import x3pro_family as xf
        flag_ram = xf._effective_flag_ram(spec, touch_ui)
        uc.mem_write(TTL_PROTO_RAM, b"\x01")
        uc.mem_write(nspec.rf_mute_ram, b"\x00")
        uc.mem_write(spec.busy_flag, b"\x00")
        uc.mem_write(spec.settings, bytes([1, 5, 1, 3]))
        uc.mem_write(flag_ram, b"\x01")               # KEY_ON = 1
        uc.mem_write(xf.AR_ON_FLAG_RAM, b"\x00")      # AR = 0 -> 4B KEY^ID 双发
        _setup_groups([(1, 0xC0), (0, 0x00), (0, 0x00), (0, 0x00), (0, 0x00)])
        cc_fifo_pkts.clear()
        cc_syncs.clear()
        _feed_spi_frame(ba_ref_frame)
        exp_a9_pkt = bytes([0xA9, 0x0A, 0xE5, exp_a_e5_ref])
        key_dual_ok = (
            len(cc_fifo_pkts) == 16
            and all(len(p) == 4 for p in cc_fifo_pkts)
            and exp_a9_pkt in cc_fifo_pkts
            and len(set(cc_syncs)) == 2
        )
        ar_en, _ar_tx = xf._detect_anti_replay(spec, patched)
        ar_chain_ok = True
        ar_n = 0
        if ar_en:
            uc.mem_write(xf.AR_ON_FLAG_RAM, b"\x01")
            uc.mem_write(xf.AR_EPOCH_RAM, struct.pack("<H", 1))
            uc.mem_write(xf.AR_SEQ_RAM, b"\x00")
            uc.mem_write(spec.busy_flag, b"\x00")
            cc_fifo_pkts.clear()
            _feed_spi_frame(ba_ref_frame)
            ar_n = len(cc_fifo_pkts)
            ar_chain_ok = (ar_n == 8 and all(len(p) == 12 for p in cc_fifo_pkts))
        out.append((
            key_dual_ok and ar_chain_ok,
            "三引擎联合实证 (0xBA->send_prop->TX4->CC2500): KEY^ID双发16包(含%s)=%s | AR=1纯单发12B SPECK(%d包)=%s"
            % (exp_a9_pkt.hex(" ").upper(), key_dual_ok, ar_n, ar_chain_ok),
        ))
    finally:
        uc.hook_del(h_rf)

    # ---- 10) 机内 TouchGFX 设置页独立第 16 项 + 旋钮 + 掉电持久化 + GUI tick 异步 0xA0 热推实证 ----
    if touch_ui and spec.extras is not None and spec.extras.sv_ctor_tail:
        out += _verify_x3pro_ttl_ui(spec, nspec, patched, main_layout)
    return out


def _emu_hs_m0_frame(hs_patched: bytes, proto_mode: int, cam_id: int,
                     cam_fec_applied: int, mode_sync: int, b4_state: int,
                     stale_179: int, hs_grp_mode: list[int],
                     fec_canon: list[int], raw_b0: list[int],
                     pre_ref: list[int]) -> tuple[bool, bytes]:
    """在 Unicorn Cortex-M0 中真实运行热靴内嵌二进制 0x08004BC0，采集发出的完整 SPI 序列（帧 + 末字节 ACK 读）。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR,
    )
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x08000000, 0x00010000)
    uc.mem_map(0x20000000, 0x00002000)
    uc.mem_map(0x48000000, 0x00010000)      # STM32F0 GPIOA/GPIOB
    uc.mem_write(x3c_canon_ttl.HS_MCU_BASE, hs_patched)

    uc.mem_write(x3c_canon_ttl.HS_MODE_RAM, bytes([proto_mode & 0xFF]))
    uc.mem_write(0x2000016F, bytes([cam_id & 0xFF]))
    uc.mem_write(0x2000015C, bytes([b4_state & 0xFF]))
    uc.mem_write(0x20000137, bytes([cam_fec_applied & 0xFF]))
    uc.mem_write(0x2000013D, bytes([mode_sync & 0xFF]))
    uc.mem_write(0x20000179, bytes([stale_179 & 0xFF]))
    uc.mem_write(0x2000013E, bytes(hs_grp_mode[:5]))
    uc.mem_write(0x2000014C, bytes(fec_canon[:5]))
    uc.mem_write(0x2000015D, bytes(raw_b0[:5]))
    uc.mem_write(0x20000162, bytes(pre_ref[:5]))

    sentinel = 0x20001F00
    uc.mem_write(sentinel, bytes.fromhex("fee7"))
    tx_bytes = bytearray()
    noop_stubs = {0x080026EE, 0x080026AC, 0x08002FCA, 0x08002F0C, x3c_canon_ttl.HS_DELAY_FN}

    def _hk(_u, addr, _sz, _ud):
        if addr == sentinel:
            _u.emu_stop()
            return
        if addr == x3c_canon_ttl.HS_SPI_TX_FN:
            b = _u.reg_read(UC_ARM_REG_R0) & 0xFF
            tx_bytes.append(b)
            _u.reg_write(UC_ARM_REG_R0, tx_bytes[0] if (b == 0xFF and tx_bytes) else 0)
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
        elif addr in noop_stubs:
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))

    h = uc.hook_add(UC_HOOK_CODE, _hk)
    try:
        uc.reg_write(UC_ARM_REG_SP, 0x200005E0)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(0x08004BC0 | 1, 0, count=200000)
        ok = (uc.reg_read(UC_ARM_REG_PC) & ~1) == sentinel and (uc.reg_read(UC_ARM_REG_R0) == 0)
    finally:
        uc.hook_del(h)
    return ok, bytes(tx_bytes)


def _verify_x3pro_ttl_ui(spec, nspec: X3ProNativeTtlSpec, patched: bytes,
                         main_layout: dict) -> list[tuple[bool, str]]:
    """Unicorn 真实执行 X3Pro 设置页独立第 16 项「TTL 发射 / TTL TX」、旋钮、点击切换、持久化与异步 0xA0 热推。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR,
    )
    from families import x3pro_family as xf

    ex = spec.extras
    assert ex is not None
    base = spec.base
    out: list[tuple[bool, str]] = []

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x08000000, 0x00200000)
    uc.mem_map(0x20000000, 0x00040000)
    uc.mem_map(0x20180000, 0x00010000)
    uc.mem_write(base, patched)
    sentinel = 0x2003E000
    stack_top = 0x2003FF00
    uc.mem_write(sentinel, bytes.fromhex("fee7"))

    def _read_u16(va: int) -> str:
        raw = bytes(uc.mem_read(va, 64))
        chars = []
        for i in range(0, len(raw), 2):
            v = raw[i] | (raw[i + 1] << 8)
            if v == 0:
                break
            chars.append(chr(v))
        return "".join(chars)

    sv_view = 0x20020000
    sv_calls: list[tuple] = []
    a0_pushed: list[tuple[bytes, int]] = []

    def _hk(_u, addr, _sz, _ud):
        if addr == ex.sv_item_ctor:
            sv_calls.append(("item_ctor", _u.reg_read(UC_ARM_REG_R0)))
        elif addr == ex.sv_scroll_add:
            sv_calls.append(("scroll_add", _u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
        elif addr == ex.sv_item_set_icon:
            sv_calls.append(("set_icon", _u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
        elif addr == ex.sv_item_set_cid:
            sv_calls.append(("set_cid", _u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
        elif addr == ex.sv_item_setsel:
            sv_calls.append(("setsel", _u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
        elif addr == ex.inv_fn:
            sv_calls.append(("inv", _u.reg_read(UC_ARM_REG_R0)))
        elif addr == ex.di_ctor_fn:
            sv_calls.append(("di_ctor", _u.reg_read(UC_ARM_REG_R0)))
        elif addr == ex.di_setid_fn:
            sv_calls.append(("di_setid", _u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
        elif addr == ex.di_setsel_fn:
            sv_calls.append(("di_setsel", _u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
        elif addr == spec.screen_click_fn:
            pass
        elif addr == (ex.dist_tick_orig & ~1):
            sv_calls.append(("dist_tick_orig", _u.reg_read(UC_ARM_REG_R0)))
        elif ex.s1_tick_orig and addr == (ex.s1_tick_orig & ~1):
            sv_calls.append(("s1_tick_orig", _u.reg_read(UC_ARM_REG_R0)))
        elif addr == nspec.hs_master_tx_fn:
            ptr = _u.reg_read(UC_ARM_REG_R0)
            ln = _u.reg_read(UC_ARM_REG_R1) & 0xFF
            a0_pushed.append((bytes(_u.mem_read(ptr, ln)), ln))
            _u.reg_write(UC_ARM_REG_R0, 0)
        else:
            return
        _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))

    h = uc.hook_add(UC_HOOK_CODE, _hk)
    try:
        # 1) SetView::ctor + setupScreen 独立第 16 项 (TTL_ITEM_RAM=0x20182400, y=1522, cid=18, icon=1)
        uc.mem_write(sv_view, b"\x00" * 0x5C00)
        uc.mem_write(TTL_ITEM_RAM, b"\x00" * 0x400)
        uc.mem_write(sv_view + 0x154, struct.pack("<I", 0x080BAA24))
        sp_init = stack_top - 8
        uc.mem_write(sp_init, struct.pack("<II", 0xCAFEBABE, sentinel | 1))
        uc.reg_write(UC_ARM_REG_SP, sp_init)
        uc.reg_write(UC_ARM_REG_R4, sv_view)
        uc.reg_write(UC_ARM_REG_R3, sv_view + 0x5000)
        uc.reg_write(UC_ARM_REG_R2, 0)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.sv_ctor_tail | 1, sentinel, count=20000)
        t_vt = struct.unpack("<I", uc.mem_read(TTL_ITEM_RAM, 4))[0]
        t_xy = struct.unpack("<I", uc.mem_read(TTL_ITEM_RAM + 4, 4))[0]
        t_touch = uc.mem_read(TTL_ITEM_RAM + 0x24, 1)[0]
        t_cb = struct.unpack("<I", uc.mem_read(TTL_ITEM_RAM + 0x3D4, 4))[0]
        ctor16_ok = (
            uc.reg_read(UC_ARM_REG_R0) == sv_view
            and t_vt == 0x080BAA24 and t_xy == 0x05F2000A and t_touch == 1
            and t_cb == sv_view + 0x5750
            and ("item_ctor", TTL_ITEM_RAM) in sv_calls
            and ("scroll_add", sv_view + 0x98, TTL_ITEM_RAM) in sv_calls
        )

        # 中/英双语标题校验
        sv_setup_pre = ex.sv_setup_tail - (0x24 if ex.sv_setup_r4_delta else 0x1A)
        lang_ok = True
        got_titles = {}
        for lv, exp_t in ((0, nspec.menu_cn), (1, nspec.menu_en)):
            sv_calls.clear()
            uc.mem_write(TTL_ITEM_RAM, b"\x00" * 0x400)
            uc.mem_write(ex.g_sys_cfg + 9, bytes([lv]))
            sp_s = stack_top - 0x24 - 36
            uc.mem_write(sp_s + 0x24 + 32, struct.pack("<I", sentinel | 1))
            uc.reg_write(UC_ARM_REG_SP, sp_s)
            uc.reg_write(UC_ARM_REG_R4, sv_view)
            uc.reg_write(UC_ARM_REG_R5, sv_view + 0x3000)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(sv_setup_pre | 1, sentinel, count=30000)
            txt = _read_u16(TTL_ITEM_RAM + (0x3AC if lv == 0 else 0x384))
            got_titles[lv] = txt
            if not (txt == exp_t and ("set_icon", TTL_ITEM_RAM, 1) in sv_calls and ("set_cid", TTL_ITEM_RAM, 18) in sv_calls):
                lang_ok = False
        sp_val = struct.unpack_from("<I", patched, ex.sv_spacer_lit - base)[0]
        out.append((
            ctor16_ok and lang_ok and sp_val == 0x064E0000,
            "SetView 独立第16项实证: item=0x%08X xy=(%d,%d) spacer=y%d cid=18 icon=1 CN=%r EN=%r"
            % (TTL_ITEM_RAM, t_xy & 0xFFFF, t_xy >> 16, sp_val >> 16, got_titles.get(0), got_titles.get(1)),
        ))

        # 2) SetView 点击 cid=18 与旋钮 idx=15 (上限 15 + 高亮滚动 + 按下确认 -> KEY_PAGE=2, page=7)
        uc.mem_write(xf.KEY_PAGE_FLAG_RAM, b"\x00")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_R3, 18)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.sv_sw_va | 1, ex.sv_click2_va & ~1, count=300)
        clk18_ok = (
            (uc.reg_read(UC_ARM_REG_PC) & ~1) == (ex.sv_click2_va & ~1)
            and uc.mem_read(xf.KEY_PAGE_FLAG_RAM, 1)[0] == 2
        )

        # Encoder_Inc page=1 上限 15
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_R3, 15)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.enc_inc_p1_cmp | 1, ex.enc_inc_p1_cmp + 6, count=20)
        inc15 = uc.reg_read(UC_ARM_REG_R3)
        uc.reg_write(UC_ARM_REG_R3, 16)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.enc_inc_p1_cmp | 1, ex.enc_inc_p1_cmp + 6, count=20)
        inc16 = uc.reg_read(UC_ARM_REG_R3)

        # SetView::vt+0x34 idx=15 高亮 TTL_ITEM_RAM 并带 r2=15 滚动
        sv_calls.clear()
        sp_hl = stack_top - 0x40
        uc.mem_write(sp_hl + 0x18, struct.pack("<II", 1, 15))
        uc.reg_write(UC_ARM_REG_SP, sp_hl)
        uc.reg_write(UC_ARM_REG_R0, sv_view + 0x2054)
        uc.reg_write(UC_ARM_REG_R1, 0)
        uc.reg_write(UC_ARM_REG_R5, sv_view)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.sv_hl_bl | 1, ex.sv_hl_bl + 0x2E, count=300)
        hl15_ok = (
            (uc.reg_read(UC_ARM_REG_PC) & ~1) == ex.sv_hl_bl + 0x2E
            and uc.reg_read(UC_ARM_REG_R2) == 15
            and ("setsel", TTL_ITEM_RAM, 1) in sv_calls
        )

        # Encoder_Click page=1 idx=15 -> KEY_PAGE=2, page=7
        p1_clk_fn = struct.unpack_from("<I", patched, ex.enc_clk_p1_slot - base)[0] & ~1
        page_ram = 0x20000087
        uc.mem_write(page_ram, b"\x01")
        uc.mem_write(ex.enc_state_ram, bytes([1, 15]))
        uc.mem_write(xf.KEY_PAGE_FLAG_RAM, b"\x00")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_R0, page_ram)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(p1_clk_fn | 1, ex.enc_clk_ret, count=300)
        ec15_ok = (uc.mem_read(page_ram, 1)[0] == 7 and uc.mem_read(xf.KEY_PAGE_FLAG_RAM, 1)[0] == 2)
        out.append((
            clk18_ok and inc15 == 15 and inc16 == 15 and hl15_ok and ec15_ok,
            "SetView 第16项触屏+旋钮全链路实证: click18=%s inc=(%d,%d) hl15=%s enc_clk15=%s"
            % (clk18_ok, inc15, inc16, hl15_ok, ec15_ok),
        ))

        # 3) SetView_DistanceView (KEY_PAGE=2): 中/英双语挂载 + 点击切换 0<->1 + 持久化 + GUI tick 异步 0xA0 热推 + 0xFF 开机清洗
        d_view = 0x20020000
        d_pres = 0x20010000
        d_model = 0x20010100
        d_evt = 0x20010400
        uc.mem_write(d_view, b"\x00" * 0x2C00)
        uc.mem_write(d_view + 0x3C, struct.pack("<I", d_pres))
        uc.mem_write(d_pres, struct.pack("<III", spec.ui_dist_presenter_vtbl, 0, d_model))
        uc.mem_write(d_view + 0x98, struct.pack("<I", 0x080B4BD0))
        uc.mem_write(d_view + ex.dist_ta_proto, struct.pack("<I", 0x080B7777))
        uc.mem_write(d_view + 0x678, struct.pack("<I", 0x080B8888))
        uc.mem_write(d_view + 0x655, b"\x01")
        uc.mem_write(d_view + 0x6C9, b"\x01")
        uc.mem_write(TTL_PROTO_RAM, b"\x00")
        uc.mem_write(TTL_A0_PUSH_REQ_RAM, b"\x00")
        uc.mem_write(xf.DEDICATED_KEY_ON_RAM, b"\x01")
        uc.mem_write(spec.settings, bytes([0, 5, 0, 3]))
        uc.mem_write(xf.KEY_PAGE_FLAG_RAM, b"\x02")
        uc.mem_write(xf.KEY_UI_READY_RAM, b"\x00")

        # 3a) 中文 setupScreen (KEY_PAGE=2)：Row 0 = "标准原版协议" (checked), Row 1 = "精准线性协议", 无 Row 2!
        sv_calls.clear()
        uc.mem_write(ex.g_sys_cfg + 9, b"\x00")
        sp_d = stack_top - 8
        uc.mem_write(sp_d, struct.pack("<II", 0xCAFEBABE, sentinel | 1))
        uc.reg_write(UC_ARM_REG_SP, sp_d)
        uc.reg_write(UC_ARM_REG_R4, d_view)
        uc.reg_write(UC_ARM_REG_R3, 0)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.dist_setup_tail | 1, sentinel, count=40000)
        cn_r0 = _read_u16(struct.unpack("<I", uc.mem_read(d_view + 0x2640 + 0x48, 4))[0])
        cn_r1 = _read_u16(struct.unpack("<I", uc.mem_read(d_view + 0x2690 + 0x48, 4))[0])
        no_row2 = not any(c[0] == "di_ctor" for c in sv_calls)
        chk0_m0 = uc.mem_read(d_view + 0x69D, 1)[0]
        chk1_m0 = uc.mem_read(d_view + 0x711, 1)[0]

        # 3b) 点击 Row 1 (cid=2 -> Canon Native TTL = 1) -> FORCE_SAVE=1, TTL_A0_PUSH_REQ=1, KEY_ON/SETTINGS[2] 未污染!
        uc.mem_write(d_evt, b"\x00\x00\x00\x00\x01\x00\x00\x00\x00\x00")
        uc.mem_write(d_view + 0x2621, bytes([2, 0]))
        uc.mem_write(FORCE_SAVE_RAM, b"\x00")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, d_view)
        uc.reg_write(UC_ARM_REG_R1, d_evt)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(spec.ui_dist_click_fn | 1, sentinel, count=40000)
        m_after_r1 = uc.mem_read(TTL_PROTO_RAM, 1)[0]
        fs_r1 = uc.mem_read(FORCE_SAVE_RAM, 1)[0]
        a0_req_r1 = uc.mem_read(TTL_A0_PUSH_REQ_RAM, 1)[0]
        chk0_m1 = uc.mem_read(d_view + 0x69D, 1)[0]
        chk1_m1 = uc.mem_read(d_view + 0x711, 1)[0]
        key_intact = (uc.mem_read(xf.DEDICATED_KEY_ON_RAM, 1)[0] == 1 and uc.mem_read(spec.settings + 2, 1)[0] == 0)

        # 3c) GUI tick (inj_dist_tick) 消费 TTL_A0_PUSH_REQ=1 -> 调用 hs_master_tx_fn 发送 24B 0xA0 (byte[8]=1)!
        a0_pushed.clear()
        dist_tick_fn = struct.unpack_from("<I", patched, ex.dist_tick_slot - base)[0] & ~1
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, d_view)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(dist_tick_fn | 1, sentinel, count=40000)
        a0_cleared = uc.mem_read(TTL_A0_PUSH_REQ_RAM, 1)[0] == 0
        a0_sent_ok = (len(a0_pushed) == 1 and a0_pushed[0][1] == 24 and a0_pushed[0][0][0] == 0xA0 and a0_pushed[0][0][8] == 1)

        # 3d) 英文 setupScreen 验证 + 开机 unpack_settings 擦除态 0xFF 清洗验证
        uc.mem_write(ex.g_sys_cfg + 9, b"\x01")
        uc.mem_write(sp_d, struct.pack("<II", 0xCAFEBABE, sentinel | 1))
        uc.reg_write(UC_ARM_REG_SP, sp_d)
        uc.reg_write(UC_ARM_REG_R4, d_view)
        uc.reg_write(UC_ARM_REG_R3, 0)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.dist_setup_tail | 1, sentinel, count=40000)
        en_r0 = _read_u16(struct.unpack("<I", uc.mem_read(d_view + 0x2640 + 0x48, 4))[0])
        en_r1 = _read_u16(struct.unpack("<I", uc.mem_read(d_view + 0x2690 + 0x48, 4))[0])

        uc.mem_write(TTL_PROTO_RAM, b"\xff")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.unpack_settings | 1, ex.unpack_settings + 4, count=500)
        san_ff = uc.mem_read(TTL_PROTO_RAM, 1)[0]
        uc.mem_write(TTL_PROTO_RAM, b"\x01")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(ex.unpack_settings | 1, ex.unpack_settings + 4, count=500)
        san_keep1 = uc.mem_read(TTL_PROTO_RAM, 1)[0]

        ok_page2 = (
            cn_r0 == nspec.stock_cn and cn_r1 == nspec.native_cn
            and en_r0 == nspec.stock_en and en_r1 == nspec.native_en
            and no_row2 and (chk0_m0, chk1_m0) == (1, 0)
            and m_after_r1 == 1 and fs_r1 == 1 and a0_req_r1 == 1
            and (chk0_m1, chk1_m1) == (0, 1) and key_intact
            and a0_cleared and a0_sent_ok
            and san_ff == 0 and san_keep1 == 1
        )
        out.append((
            ok_page2,
            "机内 TTL 协议切换页实证: CN=(%r/%r) EN=(%r/%r) 无Row2=%s 勾选=(1,0)->(0,1) 持久化+0xA0热推=%s 开机清洗(0xFF->%d,1->%d) KEY/Dist零污染=%s"
            % (cn_r0, cn_r1, en_r0, en_r1, no_row2, a0_sent_ok, san_ff, san_keep1, key_intact),
        ))

        # 4) KEY_PAGE=2 旋钮交互隔离（Encoder_Inc 保持原版上限 1；Encoder_Click Row 0 -> tick#1 切回Godox=0 -> tick#2 热推 0xA0；s1_tick 兜底热推）
        p7_inc_fn = struct.unpack_from("<I", patched, ex.enc_inc_p7_slot - base)[0] & ~1
        p7_clk_fn = struct.unpack_from("<I", patched, ex.enc_clk_p7_slot - base)[0] & ~1
        uc.mem_write(xf.KEY_PAGE_FLAG_RAM, b"\x02")
        uc.mem_write(xf.KEY_UI_READY_RAM, b"\x01")
        uc.mem_write(TTL_PROTO_RAM, b"\x01")
        uc.mem_write(TTL_A0_PUSH_REQ_RAM, b"\x00")
        # 4a) Encoder_Inc page=7 在 KEY_PAGE=2 下走原版 (上限 1，不进入 Row 2)
        ar_en, _ = xf._detect_anti_replay(spec, patched)
        enc_inc_iso = True
        if ar_en:
            uc.reg_write(UC_ARM_REG_SP, stack_top)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(p7_inc_fn | 1, ex.enc_inc_p7_orig & ~1, count=200)
            enc_inc_iso = ((uc.reg_read(UC_ARM_REG_PC) & ~1) == (ex.enc_inc_p7_orig & ~1))
        # 4b) Encoder_Click page=7 idx=0 (Godox原版) -> KEY_DIST_ENC_REQ=1 -> tick#1 切回 TTL_PROTO=0 -> tick#2 异步 0xA0 (byte[8]=0)
        uc.mem_write(ex.enc_state_ram, bytes([0, 0]))
        uc.mem_write(xf.KEY_DIST_ENC_REQ_RAM, b"\x00")
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(p7_clk_fn | 1, ex.enc_clk_ret, count=200)
        req_enc0 = uc.mem_read(xf.KEY_DIST_ENC_REQ_RAM, 1)[0]
        a0_pushed.clear()
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, d_view)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(dist_tick_fn | 1, sentinel, count=40000)
        m_enc0 = uc.mem_read(TTL_PROTO_RAM, 1)[0]
        # tick#2 消费 TTL_A0_PUSH_REQ=1
        uc.reg_write(UC_ARM_REG_SP, stack_top)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, d_view)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(dist_tick_fn | 1, sentinel, count=40000)
        enc_a0_0 = (len(a0_pushed) == 1 and a0_pushed[0][1] == 24 and a0_pushed[0][0][0] == 0xA0 and a0_pushed[0][0][8] == 0)
        # 4c) Screen1_1View::handleTickEvent (inj_s1_tick) 兜底消费 TTL_A0_PUSH_REQ=1
        s1_a0_ok = True
        if ex.s1_tick_slot:
            s1_tick_fn = struct.unpack_from("<I", patched, ex.s1_tick_slot - base)[0] & ~1
            a0_pushed.clear()
            uc.mem_write(TTL_PROTO_RAM, b"\x01")
            uc.mem_write(TTL_A0_PUSH_REQ_RAM, b"\x01")
            uc.mem_write(xf.DRAWER_PRESET_REQ_RAM, b"\x00")
            uc.reg_write(UC_ARM_REG_SP, stack_top)
            uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
            uc.reg_write(UC_ARM_REG_R0, sv_view)
            uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            uc.emu_start(s1_tick_fn | 1, sentinel, count=40000)
            s1_a0_ok = (
                uc.mem_read(TTL_A0_PUSH_REQ_RAM, 1)[0] == 0
                and len(a0_pushed) == 1 and a0_pushed[0][1] == 24 and a0_pushed[0][0][8] == 1
            )
        out.append((
            enc_inc_iso and req_enc0 == 1 and m_enc0 == 0 and enc_a0_0 and s1_a0_ok,
            "TTL 协议页旋钮闭环 + 主屏兜底热推实证: Inc上限1隔离=%s Click(0)->mode=%d+0xA0(b8=0)=%s s1_tick兜底0xA0=%s"
            % (enc_inc_iso, m_enc0, enc_a0_0, s1_a0_ok),
        ))
    finally:
        uc.hook_del(h)
    return out
