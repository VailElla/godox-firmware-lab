# -*- coding: utf-8 -*-
"""Godox AD600BM (G3 主板) V1.3 —— 独立 C.Fn「KEY」项（OFF / ON / AR 三态抗重放）与 V9.1.2 补丁模块。

硬件与固件信息
--------------
* 原厂文件：``devices/ad600bm_g3/firmware/AD600BM_V1.3.bin``（53,100 B，STM32F0 Cortex-M0，
  基址 ``0x08003000``，sha256 ``f7c3927c439a1723...``）。
* 输出保持原位同长度（53,100 B），可直接通过 Godox G3（或 OpenFlash Studio 内置 G3 刷机台）刷入。

核心功能（零占用原厂 C.Fn 项）
------------------------------
1. **独立 C.Fn 第 12 项 `KEY`（索引 `11`，RAM `0x20000783 = settings[11]`）**：
   * 原厂 C.Fn 菜单共 11 项（`0..10`，Page 3 仅含 Row 0 `ID` 与 Row 1 `RESET`，Row 2 留空）；
   * 完整保留原厂全部 11 项 C.Fn 功能（含 `BEEP`、`LIGHT`、`DELAY`、`SLAVE`、`LCD`、`ID`、`RESET`）；
   * 在 Page 3 Row 2 新增独立 **KEY** 项，支持 `OFF (0)` / `ON (1)` / `AR (2, 抗重放)` 三态循环
     （关闭 `anti_replay` 时为 `OFF / ON` 二态），切值即时刷新 CC2500 同步字与抗重放物理层；
   * 独立持久化写入原厂 Flash 参数记录未用字节 `[+0x29]`（原位改造 `Flash_Pack @ 0x08004716`
     与 `Flash_Unpack @ 0x0800DF26`），开机由原厂 `0..11` 校验环自动合法性检查，
     C.Fn `RESET` 恢复出厂时自动清零 `KEY = OFF`。
2. **三层纵深抗重放（默认开启，C.Fn `KEY = AR` 激活）**：
   * 基于 `families.cm0_flash` 通用抗重放引擎：12B SPECK-64/128 滚动码 + 32-bit MAC +
     W=4096 滑动窗 + 4 机位独立计数槽 + KeeLoq 双帧重同步 + CC2500 硬件白化 + 8B 前导 +
     密钥频偏 + 封堵 `0x1A` / `PKTLEN=1` 盲闪通道。
3. **固件版本号标识 `V9.1.2`**：
   * C.Fn 顶栏原厂 `Ver 1.3` 原位更新为 `V9.1.2`。
"""
from __future__ import annotations

import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import common  # noqa: E402
from families import cm0_flash  # noqa: E402

DEVICE = {
    "id": "ad600bm_g3",
    "name": "Godox AD600BM (G3)",
    "kind": "flash",
    "model": "AD600BM (G3)",
    "firmware_version": "V9.1.2",
    "image": "devices/ad600bm_g3/firmware/AD600BM_V1.3.bin",
    "base": 0x08003000,
    "sha256": "f7c3927c439a17238a560b593dfff70f91ca80ef919a913de77a6f06e01ab5d7",
    "out_name": "AD600BM_V1.3_key{key:04X}.bin",
    "container_name": "AD600BM_V1.3_key{key:04X}_container.bin",
    "notes": (
        "AD600BM G3 主板（STM32F0 Cortex-M0，V1.3 -> V9.1.2）："
        "C.Fn 菜单扩容 11->12 项，Page 3 第 3 行新增独立 KEY 三态开关（RAM 0x20000783，Flash [+0x29] 掉电持久化："
        "OFF=原厂 50024/(ID+1) / ON=私有 KEY^(ID&0x7F) / AR=12B SPECK-64/128 抗重放），"
        "100% 保留原厂 LIGHT 背光、无线 ID (01..99) 及全部 11 项原厂 C.Fn；"
        "默认开启三层纵深抗重放（滚动码 + 32-bit MAC + 硬件白化 + 8B 前导 + 密钥频偏 + 封堵 0x1A/PKTLEN=1 盲闪）；"
        "C.Fn 顶栏版本更新为 V9.1.2，恢复出厂自动清零 KEY。"
    ),
    "usage": {
        "on": "默认进入 C.Fn 菜单翻至第 4 页第 3 行（RESET 下方）独立 KEY 项：设为 ON（私有密钥）或 AR（三层抗重放）",
        "tip": "如遇设置页或功率异常，可选保留原厂设置页，此时无 KEY 菜单，启用抗重放固定为 AR，关闭固定为 ON",
        "toggle": "按 MENU 进入 C.Fn 翻至第 4 页 KEY，旋钮切换 OFF / ON / AR（即时刷新同步字与抗重放物理层）",
        "on_state": "ON：CC2500 同步字切换为 KEY ^ (ID & 0x7F)；AR：同步启用 12B SPECK-64/128 滚动码 + 32-bit MAC + 白化 + 8B 前导 + 密钥频偏并封堵盲闪",
        "off_state": "恢复原厂公式 50024/(ID+1) 及 4B 原厂空口帧，完全兼容原厂引闪器",
        "indicator": "C.Fn 第 4 页独立 KEY 项显示 OFF / ON / AR，顶栏版本显示 V9.1.2",
        "side_effect": "保留原厂设置页时，机内不能切换 KEY，恢复公开通信需要重新刷写",
        "persistence": "是（独立保存于 Flash 参数记录字节 +0x29，开机自动校验，RESET 恢复出厂自动清零）",
    },
    "options": [
        *cm0_flash.stock_cfn_options(default=False),
    ],
}

_ORIG_SYNC_FN = bytes.fromhex(
    "0c4a10b5411c1046f6f7e2fe0446010a042001f0b8fbe1b2052001f0b4fb"
    "142001f078fa332001f00ffc7d20c00001f071fa10bd68c30000"
)
assert len(_ORIG_SYNC_FN) == 56

_SETTINGS_BASE = 0x20000778
_KEY_FLAG_ADDR = _SETTINGS_BASE + 11  # 0x20000783 (settings[11])
_CFN_IDX_ADDR = 0x2000012F            # ui_base(0x2000011C) + 0x13
_AR_STATE_ADDR = 0x200000C0           # 向量表尾部 64B 未引用保留 SRAM (0x200000C0..0x200000FF)

_DRAW_CHAR2_FN = 0x08005238           # (page, x, glyph) 中排专用字形绘制
_DRAW_DIGIT_FN = 0x08005298           # (page, x, digit) 数字字形绘制
_DRAW_CHAR_FN = 0x080052E4            # (page, x, glyph) 标准字形绘制
_CFN_HL_FN = 0x08004440               # (row_idx 0..2) 右侧编辑反白框
_DELAY_KEEP = 0x0800D838              # 保留的 delay_us 主体

# 两个重复 delay_us 副本（重定向调用者至 _DELAY_KEEP 后各释放 48 B 连续代码洞）
_DELAY_CAVE1 = 0x0800D7BC
_DELAY_CAVE1_CALLERS: tuple[int, ...] = (
    0x080032F8, 0x0800394C, 0x08004BEE, 0x080060E0, 0x080060F0, 0x080060FC,
    0x08006708, 0x08006754, 0x08006DA2, 0x08006DD6, 0x08009D4A, 0x08009DB0,
    0x08009E1E, 0x0800A092, 0x0800A0A2, 0x0800A0B2, 0x0800A0CA, 0x0800A0F4,
    0x0800A13A, 0x0800A95A, 0x0800A96A, 0x0800A9D4, 0x0800B524, 0x0800B53A,
    0x0800C414, 0x0800C466, 0x0800D2B0, 0x0800D320, 0x0800D330, 0x0800D340,
    0x0800D362, 0x0800D396, 0x0800D3D4, 0x0800D48C, 0x0800D512, 0x0800D560,
    0x0800D81C,
)
_DELAY_CAVE2 = 0x0800DBE0
_DELAY_CAVE2_CALLERS: tuple[int, ...] = (
    0x0800DC38, 0x0800DC48, 0x0800DC76, 0x0800DCAE, 0x0800DCC4, 0x0800DCE2,
    0x0800DD16, 0x0800DD26, 0x0800DD4C, 0x0800DD5C, 0x0800DD6C, 0x0800DD92,
    0x0800DDB0, 0x0800DDC0,
)

# ARMv6-M 保留向量槽与未启用 Default_Handler 槽
_VEC_OPTS_TBL = 0x08003010   # vec[4..10]  (28 B 全零): 右侧 OFF / ON [/ AR] 字形表
_VEC_FRESET = 0x08003030     # vec[12..13] (8 B 全零): Factory Reset 顺带清 settings[11]
_VEC_DRAW_LP = 0x08003090    # vec[36..47] (48 B Default_Handler): draw_tbl_loop + 左侧 KEY 标签表

_ORIG_VER_62 = bytes.fromhex(
    "28211f22072001f0befb222728223946072001f0b8fb35221d21072001f0b3fb"
    "01221421072001f088fb3f220e21072001f0a9fb03220c21072001f07efb"
)
_ORIG_FLASH_PACK_12 = bytes.fromhex("927a0a7000224a708a70ca70")
_ORIG_FLASH_UNPACK_8 = bytes.fromhex("896a016000789072")
_ORIG_FRESET_4 = bytes.fromhex("48728872")
_ORIG_P3_HOOK_4 = bytes.fromhex("00f0a7ff")
_DELAY48_ORIG = bytes.fromhex(
    "401e80b2002100bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf"
    "00bf491c89b20229edd30028e8d17047"
)


def _build_ver_patch() -> bytes:
    """原位替换 0x08003B5E..0x08003B9B (62 B)：Ver 1.3 -> V9.1.2（完整保留 r7=0x22）。"""
    a = cm0_flash.Asm(0x08003B5E)
    # 'V' @ x=0x26
    a.emit(cm0_flash.t_movs_imm(1, 0x26))
    a.emit(cm0_flash.t_movs_imm(2, 0x1F))
    a.emit(cm0_flash.t_movs_imm(0, 7))
    a.bl(_DRAW_CHAR_FN)
    # 必须保留原厂 r7 = 0x22（后续各页第 3 字符列复用 r7）+ '9' @ x=0x1F
    a.emit(cm0_flash.t_movs_imm(7, 0x22))
    a.emit(cm0_flash.t_movs_imm(2, 9))
    a.emit(cm0_flash.t_movs_imm(1, 0x1F))
    a.emit(cm0_flash.t_movs_imm(0, 7))
    a.bl(_DRAW_DIGIT_FN)
    # '.' @ x=0x18
    a.emit(cm0_flash.t_movs_imm(2, 0x3F))
    a.emit(cm0_flash.t_movs_imm(1, 0x18))
    a.emit(cm0_flash.t_movs_imm(0, 7))
    a.bl(_DRAW_CHAR_FN)
    # '1' @ x=0x15
    a.emit(cm0_flash.t_movs_imm(2, 1))
    a.emit(cm0_flash.t_movs_imm(1, 0x15))
    a.emit(cm0_flash.t_movs_imm(0, 7))
    a.bl(_DRAW_DIGIT_FN)
    # '.' @ x=0x0E
    a.emit(cm0_flash.t_movs_imm(2, 0x3F))
    a.emit(cm0_flash.t_movs_imm(1, 0x0E))
    a.emit(cm0_flash.t_movs_imm(0, 7))
    a.bl(_DRAW_CHAR_FN)
    # '2' @ x=0x0B
    a.emit(cm0_flash.t_movs_imm(2, 2))
    a.emit(cm0_flash.t_movs_imm(1, 0x0B))
    a.emit(cm0_flash.t_movs_imm(0, 7))
    a.bl(_DRAW_DIGIT_FN)
    blob = a.finish()
    assert len(blob) == len(_ORIG_VER_62) == 62, len(blob)
    return blob


def _build_cfn_key_blobs(ar_on: bool) -> dict[str, bytes | int]:
    """构建常驻 C.Fn 第 12 项 KEY 显示与 Factory Reset 辅助代码洞。"""
    # 1) _VEC_FRESET (0x08003030, 8 B): Factory Reset 清 settings[9..11]
    af = cm0_flash.Asm(_VEC_FRESET)
    af.emit(cm0_flash.t_strb_imm(0, 1, 9))
    af.emit(cm0_flash.t_strb_imm(0, 1, 10))
    af.emit(cm0_flash.t_strb_imm(0, 1, 11))
    af.emit(cm0_flash.t_bx_lr())
    freset_blob = af.finish()
    assert len(freset_blob) == 8

    # 2) _VEC_OPTS_TBL (0x08003010, 28 B): 右侧选项表 (page_flags, x, glyph), 0xFF 终止
    #    bit7=0 -> _DRAW_CHAR_FN, bit7=1 -> _DRAW_CHAR2_FN
    opts_rows = bytearray([
        0x01, 0x2D, 0x18,  # Row 0: 'O' (OFF)
        0x01, 0x27, 0x0F,  #        'F'
        0x01, 0x22, 0x0F,  #        'F'
        0x82, 0x2D, 0x18,  # Row 1: 'O' (ON, draw_char2)
        0x82, 0x27, 0x17,  #        'N'
    ])
    if ar_on:
        opts_rows += bytes([
            0x04, 0x2D, 0x0A,  # Row 2: 'A' (AR 抗重放)
            0x04, 0x27, 0x1B,  #        'R'
        ])
    opts_rows.append(0xFF)
    assert len(opts_rows) <= 28
    opts_tbl_blob = bytes(opts_rows) + b"\x00" * (28 - len(opts_rows))

    # 3) _VEC_DRAW_LP (0x08003090, 48 B): draw_tbl_loop(r4=tbl) + 左侧 'KEY' 标签表 (10 B)
    ad = cm0_flash.Asm(_VEC_DRAW_LP)
    ad.emit(cm0_flash.t_push(1 << 4, lr=True))
    ad.label("lp")
    ad.emit(cm0_flash.t_ldrb_imm(0, 4, 0))
    ad.emit(cm0_flash.t_cmp_imm(0, 0xFF))
    ad.branch("beq", "done")
    ad.emit(cm0_flash.t_ldrb_imm(1, 4, 1))
    ad.emit(cm0_flash.t_ldrb_imm(2, 4, 2))
    ad.emit(cm0_flash.t_adds_ri(4, 4, 3))
    ad.emit(cm0_flash.t_cmp_imm(0, 0x80))
    ad.branch("bhs", "c2")
    ad.bl(_DRAW_CHAR_FN)
    ad.branch("b", "lp")
    ad.label("c2")
    ad.emit(cm0_flash.t_subs_imm8(0, 0x80))
    ad.bl(_DRAW_CHAR2_FN)
    ad.branch("b", "lp")
    ad.label("done")
    ad.emit(cm0_flash.t_pop(1 << 4, pc=True))
    ad.label("key_lbl_tbl")
    ad.emit(bytes([
        0x01, 0x70, 0x14,  # Page 3 Row 2: 'K'
        0x01, 0x6A, 0x0E,  #               'E'
        0x01, 0x65, 0x22,  #               'Y'
        0xFF,
    ]))
    draw_lp_blob = ad.finish()
    assert len(draw_lp_blob) <= 48, len(draw_lp_blob)
    draw_lp_blob += b"\x00" * (48 - len(draw_lp_blob))
    key_lbl_va = ad.labels["key_lbl_tbl"]

    # 4) _DELAY_CAVE2 (0x0800DBE0, 48 B): p3_right_panel(r4 = settings_base 0x20000778)
    ar_p = cm0_flash.Asm(_DELAY_CAVE2)
    ar_p.emit(cm0_flash.t_push((1 << 4) | (1 << 5), lr=True))
    ar_p.emit(cm0_flash.t_ldrb_imm(5, 4, 11))            # r5 = settings[11] (0/1/2)
    ar_p.ldr_pc(4, "lit_opts")
    ar_p.bl(_VEC_DRAW_LP)
    ar_p.emit(cm0_flash.t_movs_imm(1, 0x32))             # x = 0x32
    ar_p.emit(cm0_flash.t_movs_imm(2, 0x51))             # '>' 指示箭头
    ar_p.emit(cm0_flash.t_movs_imm(0, 1))
    ar_p.emit(cm0_flash.t_cmp_imm(5, 1))
    ar_p.branch("blo", "c1")                             # 0 -> page 1 (draw_char)
    ar_p.branch("bhi", "v2")                             # 2 -> page 4 (draw_char)
    ar_p.emit(cm0_flash.t_movs_imm(0, 2))                # 1 -> page 2 (draw_char2)
    ar_p.bl(_DRAW_CHAR2_FN)
    ar_p.branch("b", "hl")
    ar_p.label("v2")
    ar_p.emit(cm0_flash.t_movs_imm(0, 4))
    ar_p.label("c1")
    ar_p.bl(_DRAW_CHAR_FN)
    ar_p.label("hl")
    ar_p.emit(cm0_flash.t_mov(0, 5))
    ar_p.bl(_CFN_HL_FN)
    ar_p.emit(cm0_flash.t_pop((1 << 4) | (1 << 5), pc=True))
    ar_p.align4()
    ar_p.label("lit_opts")
    ar_p.word(_VEC_OPTS_TBL)
    right_panel_blob = ar_p.finish()
    assert len(right_panel_blob) <= 48, len(right_panel_blob)
    right_panel_blob += b"\x00" * (48 - len(right_panel_blob))

    # 5) _DELAY_CAVE1 (0x0800D7BC, 48 B): cfn_p3_key_hook (替换 0x08004392 bl 0x080052E4)
    ah = cm0_flash.Asm(_DELAY_CAVE1)
    ah.emit(cm0_flash.t_push(1 << 4, lr=True))           # 保存 r4 = 0x20000778 到 [sp, #0]
    ah.bl(_DRAW_CHAR_FN)                                 # 完成原厂 RESET 末字母 'T'
    ah.ldr_pc(4, "lit_klbl")
    ah.bl(_VEC_DRAW_LP)                                  # Page 3 始终绘制左侧 Row 2 'KEY'
    ah.ldr_pc(0, "lit_idx")
    ah.emit(cm0_flash.t_ldrb_imm(0, 0, 0))
    ah.emit(cm0_flash.t_cmp_imm(0, 11))
    ah.branch("bne", "ret")
    ah.emit(cm0_flash.t_ldr_sp(4, 0))                    # 恢复 r4 = 0x20000778
    ah.bl(_DELAY_CAVE2)                                  # 绘制右侧 OFF/ON[/AR] + 箭头 + 反白
    ah.label("ret")
    ah.emit(cm0_flash.t_pop(1 << 4, pc=True))
    ah.align4()
    ah.label("lit_klbl")
    ah.word(key_lbl_va)
    ah.label("lit_idx")
    ah.word(_CFN_IDX_ADDR)
    p3_hook_blob = ah.finish()
    assert len(p3_hook_blob) <= 48, len(p3_hook_blob)
    p3_hook_blob += b"\x00" * (48 - len(p3_hook_blob))

    return {
        "freset": freset_blob,
        "opts_tbl": opts_tbl_blob,
        "draw_lp": draw_lp_blob,
        "right_panel": right_panel_blob,
        "p3_hook": p3_hook_blob,
    }


def _build_options_patches(orig_data: bytes, opts: dict) -> list[tuple[int, bytes, bytes, str]]:
    ar_on = bool(opts.get("anti_replay", True))
    blobs = _build_cfn_key_blobs(ar_on)
    patches: list[tuple[int, bytes, bytes, str]] = []

    if ar_on:
        patches.append((
            0x0800F691,
            b"\x01",
            b"\x02",
            "CFN_MAX_TABLE[11] (KEY): 0x01 -> 0x02（开启三态 OFF / ON / AR 抗重放）",
        ))

    # 重定向两个冗余 delay_us 副本调用者到 _DELAY_KEEP
    for caller in _DELAY_CAVE1_CALLERS:
        patches.append((
            caller,
            cm0_flash.t_bl(caller, _DELAY_CAVE1),
            cm0_flash.t_bl(caller, _DELAY_KEEP),
            f"合并冗余 delay_us 副本 #1 调用 @0x{caller:08X} -> 0x{_DELAY_KEEP:08X}",
        ))
    for caller in _DELAY_CAVE2_CALLERS:
        patches.append((
            caller,
            cm0_flash.t_bl(caller, _DELAY_CAVE2),
            cm0_flash.t_bl(caller, _DELAY_KEEP),
            f"合并冗余 delay_us 副本 #2 调用 @0x{caller:08X} -> 0x{_DELAY_KEEP:08X}",
        ))

    patches.extend([
        (
            _VEC_FRESET,
            b"\x00" * 8,
            blobs["freset"],
            "Factory Reset 扩展：清零 settings[9..11]（复位独立 KEY 开关）",
        ),
        (
            0x08004CAE,
            _ORIG_FRESET_4,
            cm0_flash.t_bl(0x08004CAE, _VEC_FRESET),
            "Factory Reset 0x08004C68 挂钩清零 settings[11] (KEY=0)",
        ),
        (
            _VEC_OPTS_TBL,
            b"\x00" * 28,
            blobs["opts_tbl"],
            "C.Fn 第 12 项 KEY 右侧选项字形表 (OFF / ON" + (" / AR)" if ar_on else ")"),
        ),
        (
            _VEC_DRAW_LP,
            struct.pack("<I", 0x080030EB) * 12,
            blobs["draw_lp"],
            "C.Fn 通用表驱动字形渲染循环 + Page 3 左侧 KEY 标签表",
        ),
        (
            _DELAY_CAVE2,
            _DELAY48_ORIG,
            blobs["right_panel"],
            "C.Fn Page 3 Row 2 KEY 右侧面板、箭头与编辑反白渲染",
        ),
        (
            _DELAY_CAVE1,
            _DELAY48_ORIG,
            blobs["p3_hook"],
            "C.Fn Page 3 独立 KEY 项渲染入口钩子",
        ),
        (
            0x08004392,
            _ORIG_P3_HOOK_4,
            cm0_flash.t_bl(0x08004392, _DELAY_CAVE1),
            "C.Fn Page 3 RESET 末字母处挂接独立 KEY 渲染钩子",
        ),
    ])
    return patches


def _verify_options(patched: bytes, orig_data: bytes | None, opts: dict) -> list[tuple[bool, str]]:
    """Unicorn 实测 Flash 持久化、Factory Reset 清零、C.Fn 环绕与 Page 3 KEY 渲染。"""
    from unicorn.arm_const import UC_ARM_REG_R0  # type: ignore

    ar_on = bool(opts.get("anti_replay", True))
    max_key = 2 if ar_on else 1
    res: list[tuple[bool, str]] = []

    # 1) Flash Pack (0x08004630) + Flash Unpack (0x0800DE40) 往返验证 settings[11]
    ok_flash = True
    for kv in range(max_key + 1):
        buf_pack = 0x20000820
        mu_p = cm0_flash.run_uc_call(
            patched,
            0x08004630,
            regs={UC_ARM_REG_R0: buf_pack},
            ram_init={_SETTINGS_BASE + 10: b"\x01", _KEY_FLAG_ADDR: bytes([kv])},
        )
        packed = bytes(mu_p.mem_read(buf_pack, 0x2C))
        mu_u = cm0_flash.run_uc_call(
            patched,
            0x0800DE40,
            ram_init={buf_pack: packed, _SETTINGS_BASE + 10: b"\x00", _KEY_FLAG_ADDR: b"\x77"},
        )
        got10 = mu_u.mem_read(_SETTINGS_BASE + 10, 1)[0]
        got11 = mu_u.mem_read(_KEY_FLAG_ADDR, 1)[0]
        if packed[0x28] != 1 or packed[0x29] != kv or got10 != 1 or got11 != kv:
            ok_flash = False
            break
    res.append((
        ok_flash,
        f"Unicorn Flash Pack/Unpack 往返持久化：settings[11] (KEY=0..{max_key}) 精确保存于 +0x29 且不干扰 RESET",
    ))

    # 2) Factory Reset (0x08004C68) 自动清零 settings[11]
    mu_fr = cm0_flash.run_uc_call(
        patched,
        0x08004C68,
        ram_init={_KEY_FLAG_ADDR: bytes([max_key]), _SETTINGS_BASE + 9: b"\x25"},
    )
    fr_key = mu_fr.mem_read(_KEY_FLAG_ADDR, 1)[0]
    fr_id = mu_fr.mem_read(_SETTINGS_BASE + 9, 1)[0]
    res.append((
        fr_key == 0 and fr_id == 0,
        f"Unicorn Factory Reset (0x08004C68) 自动清零 KEY={fr_key} / ID={fr_id}",
    ))

    # 3) C.Fn 菜单索引环绕 (DEC 0->11, INC 11->0)
    h = SPEC.cfn_handlers
    stubs = {st: (lambda uc: None) for st in h.stubs}
    stubs[SPEC.write_reg] = lambda uc: None
    stubs[SPEC.write_cmd] = lambda uc: None
    stubs[SPEC.delay_us] = lambda uc: None
    mu_dw = cm0_flash.run_uc_call(
        patched, h.dec_entry,
        ram_init={h.ui_base + h.off_open: b"\x01", h.ui_base + h.off_edit: b"\x00", _CFN_IDX_ADDR: b"\x00"},
        stubs=stubs,
    )
    mu_iw = cm0_flash.run_uc_call(
        patched, h.inc_entry,
        ram_init={h.ui_base + h.off_open: b"\x01", h.ui_base + h.off_edit: b"\x00", _CFN_IDX_ADDR: b"\x0b"},
        stubs=stubs,
    )
    dw_idx = mu_dw.mem_read(_CFN_IDX_ADDR, 1)[0]
    iw_idx = mu_iw.mem_read(_CFN_IDX_ADDR, 1)[0]
    res.append((
        dw_idx == 11 and iw_idx == 0,
        f"Unicorn C.Fn 12 项菜单环绕：DEC 0->{dw_idx}, INC 11->{iw_idx}",
    ))

    # 4) C.Fn Page 3 真机渲染 (cfn_idx=11, val=0..max_key) 像素差异验证 + V9.1.2 顶栏
    fbs: list[bytes] = []
    for kv in range(max_key + 1):
        mu_ui = cm0_flash.run_uc_call(
            patched,
            0x08003B5C,
            ram_init={
                _CFN_IDX_ADDR: b"\x0b",
                0x2000012E: b"\x01",  # edit mode active
                _KEY_FLAG_ADDR: bytes([kv]),
                0x20000378: b"\x00" * 1024,
            },
        )
        fbs.append(bytes(mu_ui.mem_read(0x20000378, 1024)))
    ok_ui = (
        all(any(b != 0 for b in fb) for fb in fbs)
        and len(set(fbs)) == len(fbs)
    )
    res.append((
        ok_ui,
        f"Unicorn C.Fn Page 3 渲染 (0x08003B5C)：V9.1.2 + KEY 标签 + OFF/ON{'/AR' if ar_on else ''} {len(fbs)} 态帧缓冲均有效且互异",
    ))

    return res


SPEC = cm0_flash.Cm0FlashSpec(
    device=DEVICE,
    image_size=53100,
    sync_fn=0x0800C324,
    orig_sync_fn=_ORIG_SYNC_FN,
    div_helper=0x080030F4,
    write_reg=0x0800DAAA,
    write_cmd=0x0800DB6C,
    delay_us=_DELAY_KEEP,
    key_flag_addr=_KEY_FLAG_ADDR,
    key_on_value=1,
    key_off_values=(0,),
    settings_base=_SETTINGS_BASE,
    cfn_switch_idx=11,
    cfn_id_idx=9,
    extra_patches=(
        # 1) C.Fn 菜单项数 11 -> 12 (0..10 -> 0..11)
        # 0x4860 的 r5=10 也供 0x49E8 写功率、0x4B86 写计时下限，必须保留。
        (0x080048BA, bytes.fromhex("e574 f8bd"),
         cm0_flash.t_movs_imm(1, 11) + cm0_flash.t_b(0x080048BC, 0x080048A6),
         "C.Fn 专用回绕 0 -> 11，保留 M 档功率码和计时下限 10"),
        (0x080096A0, b"\x0a\x29", b"\x0b\x29", "C.Fn 递增菜单环绕上限 10 -> 11 (新增独立项 #12 KEY)"),
        # 2) C.Fn 改值即时刷新 CC2500 同步字（保留 LCD 项 #8 独立分支）
        (0x080048B0, b"\x02\xd1", b"\x00\xbf", "C.Fn 递减处理：非 LCD 项改值即时调用 SYNC_FN 刷新同步字与 AR PHY"),
        (0x0800968E, b"\x02\xd1", b"\x00\xbf", "C.Fn 递增处理：非 LCD 项改值即时调用 SYNC_FN 刷新同步字与 AR PHY"),
        # 3) 原位 Flash Pack/Unpack 持久化 settings[11] 到记录未用字节 +0x29
        (
            0x08004716,
            _ORIG_FLASH_PACK_12,
            bytes.fromhex("937a0b70d37a4b7000224a80"),
            "Flash_Pack 0x08004630 原位将 settings[11] (KEY) 写入参数记录 +0x29",
        ),
        (
            0x0800DF26,
            _ORIG_FLASH_UNPACK_8,
            bytes.fromhex("896a9172090ad172"),
            "Flash_Unpack 0x0800DE40 原位从参数记录 +0x29 恢复 settings[11] (KEY)",
        ),
        # 4) C.Fn 顶栏版本号 Ver 1.3 -> V9.1.2
        (0x08003B5E, _ORIG_VER_62, _build_ver_patch(), "C.Fn 顶栏版本号 Ver 1.3 -> V9.1.2"),
    ),
    cfn_handlers=cm0_flash.CfnHandlerSpec(
        dec_entry=0x08004844,
        inc_entry=0x08009624,
        ui_base=0x2000011C,
        off_open=0x11,
        off_edit=0x12,
        off_item=0x13,
        stubs=(0x0800366C, 0x0800C3CC, 0x0800C0AC, 0x0800D6C4),
    ),
    options_builder=_build_options_patches,
    options_verifier=_verify_options,
    anti_replay=cm0_flash.AntiReplaySpec(
        cc_init_fn=0x0800D868,
        read_fifo_fn=0x0800DA18,
        spi_read_byte_fn=0x0800DAB8,
        spi_xfer_byte_fn=0x0800DAF4,
        set_ch_fn=0x0800C2E4,
        freq_tbl_addr=0x0800FDBA,
        ch_addr=0x2000013A,
        id_addr=_SETTINGS_BASE + 9,
        state_addr=_AR_STATE_ADDR,
        rx_fifo_bl_addr=0x0800B3AE,
        rx_1a_addr=0x0800B3A4,
        rx_1a_orig=bytes.fromhex("28781a28"),
        rx_1a_reg=5,
        pktlen_write_sites=(0x0800B3D4, 0x0800BD9E, 0x0800D678),
        aux_cave_addr=0,
        aux_cave_size=0,
        mx_gpio_compact=cm0_flash.MxGpioCompactSpec(
            fn_addr=0x0800A268,
            fn_size=0x248,
            ahbenr_mask=0x7E0000,
            write_pin_fn=0x08007E8E,
            gpio_init_fn=0x08007D2C,
            nvic_set_prio_fn=0x080080D8,
            nvic_enable_fn=0x080080C4,
            write_pins=(
                (4, 0x000C, 0), (5, 0x0200, 0), (5, 0x0400, 1),
                (2, 0x0012, 0), (0, 0x0690, 0), (4, 0x0780, 1),
                (1, 0x8020, 0), (3, 0x0304, 1), (3, 0x0063, 0),
            ),
            gpio_inits=(
                (0, 0x2000, 3, 1, 3), (0, 0x4000, 3, 1, 3),
                (4, 0x078C, 1, 0, 0), (4, 0x0020, 0, 1, 0),
                (5, 0x0600, 1, 0, 0), (2, 0x8C01, 0, 1, 0),
                (2, 0x0112, 1, 0, 0), (0, 0x0690, 1, 0, 0),
                (1, 0x9020, 1, 0, 0), (3, 0x0377, 1, 0, 0),
                (3, 0x0400, 0, 1, 0), (2, 0x00C0, 2, 1, 0),
                (0, 0x0100, 0, 1, 0), (2, 0x1000, 0, 0, 0),
                (3, 0x0018, 0, 0, 0), (1, 0x00C0, 0, 0, 0),
                (1, 0x0300, 0, 1, 0),
            ),
            nvic_irqs=(7,),
        ),
    ),
)


def _build_spec(options: dict | None):
    opts = common.normalize_options(DEVICE, options)
    return cm0_flash.with_stock_cfn(SPEC, opts), opts


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    spec, opts = _build_spec(options)
    return cm0_flash.apply(spec, data, key, options=opts)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    spec, opts = _build_spec(options)
    return cm0_flash.verify(spec, patched, key, options=opts)
