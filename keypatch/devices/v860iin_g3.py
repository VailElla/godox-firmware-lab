# -*- coding: utf-8 -*-
"""Godox V860II-N (G3 主板，Nikon) V2.0 —— 独立 C.Fn「KEY」项（OFF / ON / AR 双端抗重放）与 V9.1.2 补丁模块。

硬件与固件信息
--------------
* 原版文件：``devices/v860iin_g3/firmware/V860N2_V2.0.bin``（80,736 B，STM32F0 Cortex-M0，
  基址 ``0x08003000``，sha256 ``a77016486670a3c4...``）。
* 输出在原应用末尾追加独立菜单和收发控制，未进入参数页。适用于 G3 V2.0。

核心功能（零占用原版 C.Fn 项）
------------------------------
1. **独立 C.Fn 第 10 项 `KEY`（索引 `9`，RAM `0x20001039 = settings[9]`）**：
   * 原版 C.Fn 菜单共 9 项（`0..8`，Page 2 仅含 Row 0 项 8，Row 1 留空）；
   * 完整保留原版全部 9 项 C.Fn 功能（含 `m/ft`、`APO`、`AF`、`STBY`、`LIGHT`、`LCD`、`ID` 等）；
   * 在 Page 2 Row 1 新增独立 **KEY** 项，支持 `OFF (0)` / `ON (1)` / `AR (2, 抗重放)` 三态循环
     （关闭 `anti_replay` 时为 `OFF / ON` 二态），切值即时刷新 CC2500 同步字与抗重放物理层；
   * 原版 `Flash_Pack @ 0x08004EC4` 与 `Flash_Unpack @ 0x080146FC` 已原生读写 `settings[9]`，
     扩展开机合法性校验至 10 项并在两处恢复出厂路径（`0x08005824` / `0x0800CBCA`）同步清零 `KEY = OFF`；
   * 滚动条查表索引钳位至 `min(idx, 8)` 防止第 10 项越界读取。
2. **Master TX + Slave RX 双端三层纵深抗重放（默认开启，C.Fn `KEY = AR` 激活）**：
   * 基于 `families.cm0_flash` 通用抗重放引擎：12B SPECK-64/128 滚动码 + 32-bit MAC +
     W=4096 滑动窗 + 4 机位独立计数槽 (`tx_id` 0..3) + KeeLoq 双帧重同步 + CC2500 硬件白化 +
     8B 前导 + 密钥频偏 + 封堵 `0x1A` / `PKTLEN=1` 盲闪通道；
   * Master TX 端自动拦截 1 字节 `0xD5` 预装帧（`KEY=AR` 时交由 12B SPECK 认证发射路径）并
     将 STX 等待延时由 500/600us 扩至 1000us 以完整承载 12B 帧空口时长。
3. **固件版本号标识 `V9.1.2`**：
   * C.Fn 顶栏原版 `Ver 2.0` 原位更新为 `V9.1.2`。
"""
from __future__ import annotations

import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import antireplay  # noqa: E402
from families import cm0_flash, g3_panel, hss_g3, legacy_direct, shoot_g3  # noqa: E402

DEVICE = {
    "id": "v860iin_g3",
    "name": "Godox V860II-N (G3)",
    "kind": "flash",
    "model": "V860II-N (G3)",
    "firmware_version": "V9.1.2",
    "image": "devices/v860iin_g3/firmware/V860N2_V2.0.bin",
    "base": 0x08003000,
    "out_size": 80736 + g3_panel.SIZE,
    "sha256": "a77016486670a3c49361c131dae2826c17406404445de2f3e0d009da9ea6ede7",
    "out_name": "V860N2_V2.0_key{key:04X}.bin",
    "container_name": "V860N2_V2.0_key{key:04X}_container.bin",
    "notes": (
        "V860II-N G3 主板（STM32F0 Cortex-M0，V2.0 -> V9.1.2）："
        "C.Fn 提供 TX（默认 STD）、RX（默认 AUT）与可选 LOW（默认 OFF）。第 3 页第 3 行 SHT 选择 ONE 单拍或 ALL 群拍，第 2 行新增独立 KEY 三态开关（RAM 0x20001039，原生 Flash 持久化："
        "OFF=原版 50024/(ID+1) / ON=私有 KEY^(ID&0x7F) / AR=12B SPECK-64/128 双端抗重放），"
        "100% 保留原版 LIGHT 背光、无线 ID (01..99) 及全部 9 项原版 C.Fn；"
        "默认开启 Master TX + Slave RX 双端三层抗重放（滚动码 + 32-bit MAC + 硬件白化 + 8B 前导 + 密钥频偏 + 封堵 0x1A/PKTLEN=1 盲闪）；"
        "C.Fn 顶栏版本更新为 V9.1.2，恢复出厂自动清零 KEY。"
    ),
    "usage": {
        "on": "进入 C.Fn 菜单翻至第 3 页第 2 行独立 KEY 项：设为 ON（私有密钥）或 AR（双端三层抗重放）",
        "tip": "设为 OFF 即无缝切回原版 50024/(ID+1) 通信；Master TX 与 Slave RX 均支持 AR 抗重放（支持 TX_ID 0..3 多机位）；原版 LIGHT 背光与全部 9 项 C.Fn 100% 完好",
        "toggle": "C.Fn 第 3 页 TX 切换 STD / LIN，第 4 页 RX 切换 AUT / STD。已编入低功率时，LOW 单独控制外灯组。SHT 选 ONE 单拍或 ALL 群拍。KEY，旋钮切换 OFF / ON / AR（即时刷新同步字与抗重放物理层）",
        "on_state": "ON：CC2500 同步字切换为 KEY ^ (ID & 0x7F)；AR：主控发射与从机接收同步启用 12B SPECK-64/128 滚动码 + 32-bit MAC + 白化 + 8B 前导 + 密钥频偏并封堵盲闪",
        "off_state": "恢复原版公式 50024/(ID+1) 及 4B 原版空口帧，完全兼容原版引闪器与闪光灯",
        "indicator": "C.Fn 第 3 页独立 KEY 项显示 OFF / ON / AR，顶栏版本显示 V9.1.2",
        "side_effect": "无（原版 9 项 C.Fn 功能 100% 保留）",
        "persistence": "是（原生随 Flash 参数记录掉电保存，开机自动校验，双键 CLEAR 与 C.Fn 复位自动清零）",
    },
    "options": [
        antireplay.ANTI_REPLAY_OPTION,
        {
            "id": "unlock_1024",
            "type": "bool",
            "default": True,
            "label": "扩展 M 至 1/1024（含高速同步）",
            "description": "机顶、无线主控和接收均按 1/3 EV 调节。外灯组在 C.Fn 的 LOW 另行开启，关闭时超出范围的组暂停，显示 HLD。低于 1/128 显示为负补偿，实际光量需测光验证。保留原有热保护。",
        },
        {
            "id": "tx_id",
            "type": "enum",
            "default": "0",
            "choices": [
                {"value": "0", "label": "TX_ID 0（默认主控机位 0）"},
                {"value": "1", "label": "TX_ID 1（多机位槽 1）"},
                {"value": "2", "label": "TX_ID 2（多机位槽 2）"},
                {"value": "3", "label": "TX_ID 3（多机位槽 3）"},
            ],
            "label": "Master TX 多机位编号 TX_ID（0..3，抗重放独立计数槽）",
            "description": "多台主控/引闪器共用同一套闪光灯开启「抗重放」时，分配不同 TX_ID（0..3）即可共用 4 独立滚动码窗口互不干扰",
            "filename_tag": {"1": "tx1", "2": "tx2", "3": "tx3"},
        },
    ],
}

_ORIG_SYNC_FN = bytes.fromhex(
    "0c4a10b5411c1046f1f790ff0446010a042003f028f9e1b2052003f024f9"
    "142002f0e8ff332003f085f97d20c00002f0e1ff10bd68c30000"
)
assert len(_ORIG_SYNC_FN) == 56

_SETTINGS_BASE = 0x20001030
_KEY_FLAG_ADDR = _SETTINGS_BASE + 9   # 0x20001039 (settings[9]，原生已纳入 Flash Pack/Unpack)
_CFN_IDX_ADDR = 0x20000430
_AR_STATE_ADDR = 0x200000C0           # 向量表尾部 64B 未引用保留 SRAM (0x200000C0..0x200000FF)

_DRAW_CHAR_FN = 0x080064C4            # (page, x, glyph) 160x96 点阵字符绘制
_DELAY_KEEP = 0x08013DA0              # 保留的 delay_us 主体
_PREARM_1B_FN = 0x08012204            # 原版 1B 0xD5 预装帧函数

# 两个相邻冗余 delay_us 副本（合并后提供 96 B 连续代码洞：0x08013DD0..0x08013E2F）
_DELAY_CAVE_A = 0x08013DD0
_DELAY_CAVE_B = 0x08013E00
_DELAY_CAVE_A_CALLERS: tuple[int, ...] = (0x0800F6C8, 0x0800F6EA, 0x0800F6FA, 0x0800F70A)
_DELAY_CAVE_B_CALLERS: tuple[int, ...] = (0x0800ECC8, 0x080100D8, 0x08010FAA)

# 保留向量槽与未启用 Default_Handler 槽
_VEC_HELPERS = 0x08003010     # vec[4..10]  (28 B 全零): fr1_wrap(16B) + sb_clamp(12B)
_VEC_FR2 = 0x08003030         # vec[12..13] (8 B 全零):  freset2(8B)
_VEC_PREARM = 0x08003090      # vec[36..41] (24 B Default_Handler): ar_prearm_guard (仅 AR 开启)

_FRESET1_FN = 0x08005824      # 原版叶函数 (bx lr)，不可在函数体内插入 BL，须在调用点外包
_FRESET1_CALLERS: tuple[int, ...] = (0x0800CB46, 0x0800E996)

_ORIG_VER_60 = bytes.fromhex(
    "28211f220b2002f063fa282221210b2002f05efa35221a210b2002f059fa"
    "022211210b2002f054fa40220a210b2002f04ffa002207210b2002f04afa"
)
_ORIG_FRESET2_4 = bytes.fromhex("e5712572")
_ORIG_SB_4 = bytes.fromhex("12780221")
# 0x43AA 也是其它页末字符的共用出口。只拦截第三页 Sv LED 标签的 D。
_P2_HOOK = 0x0800438E
_ORIG_P2_HOOK_4 = bytes.fromhex("02f099f8")
_ORIG_PREARM_BL_4 = bytes.fromhex("01f0b0fa")
_DELAY48_ORIG = bytes.fromhex(
    "401e80b2002100bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf"
    "00bf491c89b20229edd30028e8d17047"
)


_VER = 0x08003FF4
_CFN_MAX = 0x0801665E
_PRIVATE_MAX = _VER + 48
# V2.0 实测三条 PC 相对 LDR 分别在 0x519A、0xBD3C、0xEB54。
# 仅重定向对应的字面量，不在镜像中搜索替换，也不占用紧邻的 0x08016667。
_LIMIT_POINTERS = (("DEC", 0x08005510), ("INC", 0x0800C0D0), ("开机校验", 0x0800EC60))
_STOCK_LIMITS = bytes.fromhex("01 01 01 01 01 02 09 63 01")


def _build_ver_patch(limits: bytes) -> bytes:
    """将顶栏的六次绘字改为循环，在跳过的数据区放独立上限表。"""
    if len(limits) != 10:
        raise ValueError("C.Fn 上限表长度错误")
    a = cm0_flash.Asm(_VER)
    a.emit(cm0_flash.t_push(0x30))  # 保存 r4/r5，保持调用栈对齐
    a.adr_pc(4, "version")
    a.emit(cm0_flash.t_movs_imm(5, 6))
    a.label("loop")
    a.emit(cm0_flash.t_ldrb_imm(1, 4))
    a.emit(cm0_flash.t_ldrb_imm(2, 4, 1))
    a.emit(cm0_flash.t_movs_imm(0, 11))
    a.bl(_DRAW_CHAR_FN)
    a.emit(cm0_flash.t_adds_imm8(4, 2))
    a.emit(cm0_flash.t_subs_imm8(5, 1))
    a.branch("bne", "loop")
    a.emit(cm0_flash.t_pop(0x30))
    a.branch("b", _VER + len(_ORIG_VER_60))
    a.align4()
    a.label("version")
    a.emit(bytes.fromhex("261f 1e09 1740 1401 0d40 0a02"))  # V9.1.2
    if a.here() > _PRIVATE_MAX:
        raise ValueError("C.Fn 顶栏超出预留空间")
    a.emit(bytes(_PRIVATE_MAX - a.here()))
    a.emit(limits)
    return a.finish().ljust(len(_ORIG_VER_60), b"\x00")


def _menu_limits(image: bytes, ar_on: bool) -> list[tuple[int, bytes, bytes, str]]:
    off = _CFN_MAX - DEVICE["base"]
    if image and image[off:off + 9] != _STOCK_LIMITS:
        raise ValueError("原版 C.Fn 上限表与 V860N2 V2.0 不符")
    limits = _STOCK_LIMITS + bytes([2 if ar_on else 1])
    patches = [(_VER, _ORIG_VER_60, _build_ver_patch(limits), "C.Fn 顶栏与独立十项上限表")]
    for name, pool in _LIMIT_POINTERS:
        patches.append((pool, struct.pack("<I", _CFN_MAX), struct.pack("<I", _PRIVATE_MAX),
                        f"C.Fn {name} 单独引用十项上限表"))
    return patches


def _build_vec_helpers() -> tuple[bytes, bytes, int, int, int]:
    """在 0x08003010 (28 B) 与 0x08003030 (8 B) 放置叶安全 Factory Reset 包装与滚动条索引钳位。"""
    a = cm0_flash.Asm(_VEC_HELPERS)
    # 1) fr1_wrap (16 B): 外包原版叶函数 0x08005824（返回时 r0==0），顺带清零 settings[9]
    #    注意：0x08005824 无 push {lr}（末尾 bx lr），绝不可在函数体内打 BL，否则 LR 被覆写导致开机死循环！
    a.label("fr1")
    a.emit(cm0_flash.t_push(0, lr=True))
    a.bl(shoot_g3.menu().labels["reset"])
    a.ldr_pc(1, "lit_kf")
    a.emit(cm0_flash.t_strb_imm(0, 1, 0))
    a.emit(cm0_flash.t_pop(0, pc=True))
    a.align4()
    a.label("lit_kf")
    a.word(_KEY_FLAG_ADDR)
    # 2) sb_clamp (12 B): 替换 0x08004504 (ldrb r2,[r2]; movs r1,#2) -> 钳位 r2 <= 8
    a.label("sb")
    a.emit(cm0_flash.t_ldrb_imm(2, 2, 0))
    a.emit(cm0_flash.t_cmp_imm(2, 8))
    a.branch("bls", "sb_ok")
    a.emit(cm0_flash.t_movs_imm(2, 8))
    a.label("sb_ok")
    a.emit(cm0_flash.t_movs_imm(1, 2))
    a.emit(cm0_flash.t_bx_lr())
    blob1 = a.finish()
    assert len(blob1) == 28, len(blob1)

    # 3) fr2 (8 B @ 0x08003030): 替换 0x0800CBDA (非叶函数内 strb r5,[r4,#7..8]) -> 顺带清 [r4,#9]
    a2 = cm0_flash.Asm(_VEC_FR2)
    a2.label("fr2")
    a2.emit(cm0_flash.t_strb_imm(5, 4, 7))
    a2.emit(cm0_flash.t_strb_imm(5, 4, 8))
    a2.emit(cm0_flash.t_strb_imm(5, 4, 9))
    a2.emit(cm0_flash.t_bx_lr())
    blob2 = a2.finish()
    assert len(blob2) == 8, len(blob2)
    return blob1, blob2, a.labels["fr1"], a2.labels["fr2"], a.labels["sb"]


def _build_p2_key_hook() -> bytes:
    """在 0x08013DD0..0x08013E2F (96 B) 绘制 Page 2 Row 1 独立 KEY 项 (OFF / ON / AR)。"""
    a = cm0_flash.Asm(_DELAY_CAVE_A)
    a.emit(cm0_flash.t_push(0x70, lr=True))
    a.emit(cm0_flash.t_movs_imm(6, 7))
    a.bl(_DRAW_CHAR_FN)                                  # 完成原版 Sv LED 末字形 D
    # 1) 绘制左侧标签 'KEY' (page=7, x=0x8A/0x83/0x7C)
    a.adr_pc(4, "tbl_key")
    a.bl("draw_seq")
    # 此调用点只在第三页执行。KEY 值始终在第二行，随后由原版绘制第一行 Sv LED 值。
    a.ldr_pc(0, "lit_kflag")
    a.emit(cm0_flash.t_ldrb_imm(0, 0))
    a.emit(cm0_flash.t_cmp_imm(0, 2))
    a.branch("bls", "valid")
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.label("valid")
    a.emit(cm0_flash.t_lsls_imm(0, 0, 2))  # OFF / ON / AR 三段各 4 B
    a.adr_pc(4, "tbl_off")
    a.emit(cm0_flash.t_adds_reg(4, 4, 0))
    a.bl("draw_seq")
    a.emit(cm0_flash.t_pop(0x70, pc=True))

    # 每行 4 B：起始 x 和最多三个字形。r4、r5 跨绘字调用保存。
    assert a.here() == shoot_g3.DRAW
    a.label("draw_seq")
    a.emit(cm0_flash.t_push(1 << 5, lr=True))
    a.emit(cm0_flash.t_ldr_imm(4, 4))
    a.emit(cm0_flash.t_uxtb(5, 4))
    a.label("ds_lp")
    a.emit(cm0_flash.t_lsrs_imm(4, 4, 8))
    a.branch("beq", "ds_ret")
    a.emit(cm0_flash.t_uxtb(2, 4))
    a.emit(cm0_flash.t_mov(1, 5))
    a.emit(cm0_flash.t_subs_imm8(5, 7))
    a.emit(cm0_flash.t_mov(0, 6))
    a.bl(_DRAW_CHAR_FN)
    a.branch("b", "ds_lp")
    a.label("ds_ret")
    a.emit(cm0_flash.t_pop(1 << 5, pc=True))

    a.align4()
    a.label("lit_kflag"); a.word(_KEY_FLAG_ADDR)
    a.label("tbl_key");   a.emit(bytes([0x8A, 0x14, 0x0E, 0x22]))
    a.label("tbl_off");   a.emit(bytes([0x3D, 0x18, 0x0F, 0x0F]))
    a.emit(bytes([0x39, 0x18, 0x17, 0]))  # ON
    a.emit(bytes([0x39, 0x0A, 0x1B, 0]))  # AR
    blob = a.finish()
    assert len(blob) <= 96, len(blob)
    return blob + b"\x00" * (96 - len(blob))


def _build_ar_prearm_guard() -> bytes:
    """在 0x08003090 (24 B) 拦截 KEY==2 时的 1 字节 0xD5 预装帧，使快门触发走 12B SPECK 路径。"""
    a = cm0_flash.Asm(_VEC_PREARM)
    a.emit(cm0_flash.t_push(0, lr=True))
    a.ldr_pc(0, "lit_kf")
    a.emit(cm0_flash.t_ldrb_imm(0, 0, 0))
    a.emit(cm0_flash.t_cmp_imm(0, 2))
    a.branch("beq", "skip")
    a.bl(_PREARM_1B_FN)
    a.label("skip")
    a.emit(cm0_flash.t_pop(0, pc=True))
    a.align4()
    a.label("lit_kf")
    a.word(_KEY_FLAG_ADDR)
    blob = a.finish()
    assert len(blob) <= 24, len(blob)
    return blob + b"\x00" * (24 - len(blob))


_VEC_HELPERS_BLOB, _VEC_FR2_BLOB, _FR1_VA, _FR2_VA, _SB_VA = _build_vec_helpers()
_P2_KEY_HOOK_BLOB = _build_p2_key_hook()


def _build_options_patches(orig_data: bytes, opts: dict) -> list[tuple[int, bytes, bytes, str]]:
    ar_on = bool(opts.get("anti_replay", True))
    patches = _menu_limits(orig_data, ar_on)
    patches.extend(legacy_direct.receiver_patches("v860iin_g3"))
    patches.extend(legacy_direct.g3_master_patches(orig_data))
    patches.extend(hss_g3.patches(orig_data, opts.get("unlock_1024", True)))
    patches.extend(shoot_g3.patches())
    if ar_on:
        patches.extend([
            (
                _VEC_PREARM,
                struct.pack("<I", 0x080030E7) * 6,
                _build_ar_prearm_guard(),
                "抗重放 Master TX 守卫：KEY=2 跳过 1B 0xD5 预装帧，强制快门走 12B SPECK 认证发射",
            ),
            (
                0x08010CA0,
                _ORIG_PREARM_BL_4,
                cm0_flash.t_bl(0x08010CA0, _VEC_PREARM),
                "Master TX 0x08010CA0 挂接 1B 0xD5 预装守卫",
            ),
        ])
    return patches


def _verify_options(patched: bytes, orig_data: bytes | None, opts: dict) -> list[tuple[bool, str]]:
    """Unicorn 实测 Flash 持久化、Factory Reset 清零、C.Fn 环绕、Page 2 渲染与 Master TX 守卫。"""
    from unicorn.arm_const import UC_ARM_REG_R0  # type: ignore

    ar_on = bool(opts.get("anti_replay", True))
    max_key = 2 if ar_on else 1
    res: list[tuple[bool, str]] = []

    # 1) Flash Pack (0x08004D90) + Flash Unpack (0x080146D0 前入口 0x080145D4? 直接由 0x080146EA 验证解包槽)
    #    原版 0x08004EC4 与 0x080146FC 已读写 settings[9]，此处用 Unicorn 实测 Pack 输出字节 +0x37
    ok_pack = True
    for kv in range(max_key + 1):
        buf_pack = 0x20000FAC
        mu_p = cm0_flash.run_uc_call(
            patched,
            0x08004D90,
            regs={UC_ARM_REG_R0: buf_pack},
            ram_init={_SETTINGS_BASE + 8: b"\x01", _KEY_FLAG_ADDR: bytes([kv])},
        )
        packed = bytes(mu_p.mem_read(buf_pack, 0x40))
        if packed[0x36] != 1 or packed[0x37] != kv:
            ok_pack = False
            break
    res.append((
        ok_pack,
        f"Unicorn Flash Pack (0x08004D90)：settings[9] (KEY=0..{max_key}) 原生持久化于记录字节 +0x37",
    ))

    # 2) Factory Reset 包装 (_FR1_VA -> 0x08005824) 叶安全返回且自动清零 settings[9]（回归防开机死循环）
    from unicorn.arm_const import UC_ARM_REG_PC  # type: ignore

    mu_fr = cm0_flash.run_uc_call(
        patched,
        _FR1_VA,
        ram_init={_KEY_FLAG_ADDR: bytes([max_key]), _SETTINGS_BASE + 7: b"\x25"},
    )
    fr_pc = mu_fr.reg_read(UC_ARM_REG_PC) & ~1
    fr_key = mu_fr.mem_read(_KEY_FLAG_ADDR, 1)[0]
    fr_id = mu_fr.mem_read(_SETTINGS_BASE + 7, 1)[0]
    mu_fr_orig = cm0_flash.run_uc_call(
        patched,
        _FRESET1_FN,
        ram_init={_SETTINGS_BASE + 7: b"\x25"},
    )
    fr_orig_pc = mu_fr_orig.reg_read(UC_ARM_REG_PC) & ~1
    res.append((
        fr_pc == cm0_flash.UC_SENTINEL and fr_orig_pc == cm0_flash.UC_SENTINEL and fr_key == 0 and fr_id == 0,
        f"Unicorn Factory Reset 包装 (0x{_FR1_VA:08X} -> 0x{_FRESET1_FN:08X}) 正常返回哨兵 (PC=0x{fr_pc:08X}) 且清零 KEY={fr_key} / ID={fr_id}",
    ))

    # 3) C.Fn 菜单索引环绕 (DEC 0->10, INC 10->0)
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
        ram_init={h.ui_base + h.off_open: b"\x01", h.ui_base + h.off_edit: b"\x00", _CFN_IDX_ADDR: b"\x0a"},
        stubs=stubs,
    )
    dw_idx = mu_dw.mem_read(_CFN_IDX_ADDR, 1)[0]
    iw_idx = mu_iw.mem_read(_CFN_IDX_ADDR, 1)[0]
    res.append((
        dw_idx == 10 and iw_idx == 0,
        f"Unicorn C.Fn 11 项菜单环绕：DEC 0->{dw_idx}, INC 10->{iw_idx}",
    ))

    # 分别验证原版选项与 KEY 的两个环绕边界，不能只测 0->1 和 1->0。
    if orig_data is not None:
        start = _CFN_MAX - SPEC.base
        limits = orig_data[start:start + 9]
        same_table = patched[start:start + 10] == orig_data[start:start + 10]
        private = _PRIVATE_MAX - SPEC.base
        same_table &= patched[private:private+10] == limits + bytes([max_key])
        res.append((same_table, "原版九项上限及紧邻字节未改，KEY 上限使用独立副本"))
        failures = []
        for item, limit in enumerate((*limits, max_key)):
            for entry, before, expected in ((h.inc_entry, limit, 0), (h.dec_entry, 0, limit)):
                # 原版选项可能有单独的环绕逻辑，以同一入口的实际原版结果为准。
                init = bytearray([0, 0, 0, 0, 0, 0, 0, 37, 1, max_key])
                init[item] = before
                ram = {h.ui_base + h.off_open: b"\x01", h.ui_base + h.off_edit: b"\x01",
                       _CFN_IDX_ADDR: bytes([item]), _SETTINGS_BASE: bytes(init)}
                if item < 9:
                    ref = cm0_flash.run_uc_call(orig_data, entry, ram_init=ram, stubs=stubs)
                    wanted = bytes(ref.mem_read(_SETTINGS_BASE, 9)) + bytes([max_key])
                else:
                    wanted = bytes(init[:9]) + bytes([expected])
                trial = cm0_flash.run_uc_call(patched, entry, ram_init=ram, stubs=stubs)
                if trial.reg_read(UC_ARM_REG_PC) != cm0_flash.UC_SENTINEL or bytes(trial.mem_read(_SETTINGS_BASE, 10)) != wanted:
                    failures.append((item, hex(entry)))
        res.append((not failures, f"Unicorn C.Fn 原版九项与 KEY 增减边界互不改写，异常项 {failures}"))

    # 4) 对比实际绘制的 160x96 LCD 缓冲区。每两条 160 B 页带为一行。
    def frame(image: bytes, item: int, edit: int, key_mode: int, led: int = 0) -> bytes:
        mu = cm0_flash.run_uc_call(
            image, 0x08003FF0,
            ram_init={_CFN_IDX_ADDR: bytes([item]), h.ui_base + h.off_edit: bytes([edit]),
                      _SETTINGS_BASE + 8: bytes([led, key_mode])},
            stubs={0x08006278: lambda uc: None, 0x08006984: lambda uc: None},
        )
        if mu.reg_read(UC_ARM_REG_PC) != cm0_flash.UC_SENTINEL:
            return b""
        return bytes(mu.mem_read(0x200007E4, 1920))

    for edit in (0, 1):
        if orig_data is not None:
            # 排除 V9.1.2 顶栏，包含首两页的全部菜单文字、反白和滚动条。
            ok = True
            for item in range(8):
                ref = frame(orig_data, item, edit, 0)
                trial = frame(patched, item, edit, max_key)
                ok &= any(ref) and ref[:1600] == trial[:1600]
            res.append((ok, f"Unicorn C.Fn 前两页 edit={edit}：八项菜单像素与原版一致"))
        ok_ui = True
        for item in (8, 9):
            rows = [[frame(patched, item, edit, k, led) for k in range(max_key + 1)] for led in (0, 1)]
            for row in rows:
                ok_ui &= all(any(fb) for fb in row) and len({fb[960:1280] for fb in row}) == len(row)
                ok_ui &= len({fb[:960] + fb[1280:] for fb in row}) == 1
            for a, b in zip(*rows):
                ok_ui &= a[1280:1600] != b[1280:1600] and a[:1280] == b[:1280]
        res.append((ok_ui, f"Unicorn C.Fn 第三页 edit={edit}：Sv LED 与 KEY 独立显示"))

    # 5) 抗重放 Master TX 1B 0xD5 预装守卫验证
    if ar_on:
        called = [0]

        def _on_prearm(uc):
            called[0] += 1

        cm0_flash.run_uc_call(
            patched, _VEC_PREARM,
            ram_init={_KEY_FLAG_ADDR: b"\x02"},
            stubs={_PREARM_1B_FN: _on_prearm},
        )
        c_ar = called[0]
        cm0_flash.run_uc_call(
            patched, _VEC_PREARM,
            ram_init={_KEY_FLAG_ADDR: b"\x01"},
            stubs={_PREARM_1B_FN: _on_prearm},
        )
        c_on = called[0]
        ok_guard = (c_ar == 0 and c_on == 1)
        res.append((
            ok_guard,
            f"Unicorn Master TX 1B 预装守卫：KEY=2 跳过 1B 0xD5 (calls={c_ar})，KEY=1 保留原版 (calls={c_on})",
        ))

    res.append(legacy_direct.verify_receiver("v860iin_g3", 0x08003000, patched))
    res.append(legacy_direct.verify_master("v860iin_g3", patched))
    res.extend(hss_g3.verify(patched, opts.get("unlock_1024", True)))
    res.append(shoot_g3.verify(patched, h))
    return res


SPEC = cm0_flash.Cm0FlashSpec(
    device=DEVICE,
    image_size=80736,
    sync_fn=0x080111C4,
    orig_sync_fn=_ORIG_SYNC_FN,
    div_helper=0x080030F0,
    write_reg=0x0801442A,
    write_cmd=0x080144F8,
    delay_us=0x080141B8,
    key_flag_addr=_KEY_FLAG_ADDR,
    key_on_value=1,
    key_off_values=(0,),
    settings_base=_SETTINGS_BASE,
    cfn_switch_idx=9,
    cfn_id_idx=7,
    extra_patches=(
        # 1) C.Fn 菜单 11 项，独立 SHT 不占用 settings[10]，开机校验前 10 项
        # 0x5130 的 r1=8 在 M 档 0x538A 也要写入功率。仅在菜单从 0 回绕时赋值。
        (0x08005196, bytes.fromhex("0170 f8bd"),
         cm0_flash.t_movs_imm(3, 10) + cm0_flash.t_b(0x08005198, 0x08005192),
         "C.Fn 专用回绕 0 -> 10，保留 M 档功率码 8"),
        (0x0800BD68, b"\x08\x29", b"\x0a\x29", "C.Fn 递增菜单环绕上限 8 -> 10 (KEY 与 SHT)"),
        (0x0800EB72, b"\x09\x28", b"\x0a\x28", "Flash 开机校验循环 9 -> 10 项（同步校验 settings[9] KEY）"),
        # 2) C.Fn 改值即时刷新 CC2500 同步字（保留 LCD 项 #6 独立分支）
        (0x08005180, b"\x02\xd1", b"\x00\xbf", "C.Fn 递减处理：非 LCD 项改值即时调用 SYNC_FN 刷新同步字与 AR PHY"),
        (0x0800BD56, b"\x02\xd1", b"\x00\xbf", "C.Fn 递增处理：非 LCD 项改值即时调用 SYNC_FN 刷新同步字与 AR PHY"),
        # 3) 保留向量槽辅助（叶安全 Factory Reset 包装 + Factory Reset #2 + 滚动条钳位）
        (_VEC_HELPERS, b"\x00" * 28, _VEC_HELPERS_BLOB, "保留向量槽 0x08003010：叶安全 Factory Reset 包装 (fr1_wrap) 与滚动条索引钳位"),
        (_VEC_FR2, b"\x00" * 8, _VEC_FR2_BLOB, "保留向量槽 0x08003030：Factory Reset #2 清 KEY 辅助"),
        *tuple(
            (c, cm0_flash.t_bl(c, _FRESET1_FN), cm0_flash.t_bl(c, _FR1_VA),
             f"Factory Reset #1 调用点 @0x{c:08X} 外包叶安全清零 settings[9] (KEY=0)")
            for c in _FRESET1_CALLERS
        ),
        (0x0800CBDA, _ORIG_FRESET2_4, cm0_flash.t_bl(0x0800CBDA, shoot_g3.menu().labels["clear"]), "Factory Reset #2 (0x0800CBCA) 清零 settings[9] (KEY=0)"),
        (0x08004504, _ORIG_SB_4, cm0_flash.t_bl(0x08004504, _SB_VA), "C.Fn 滚动条查表钳位 min(idx, 8) 防第 10 项越界"),
        # 4) 合并冗余 delay_us 副本 A/B 腾出 96 B 洞渲染 Page 2 Row 1 KEY
        *tuple(
            (c, cm0_flash.t_bl(c, _DELAY_CAVE_A), cm0_flash.t_bl(c, _DELAY_KEEP), f"合并冗余 delay_us A @0x{c:08X}")
            for c in _DELAY_CAVE_A_CALLERS
        ),
        *tuple(
            (c, cm0_flash.t_bl(c, _DELAY_CAVE_B), cm0_flash.t_bl(c, _DELAY_KEEP), f"合并冗余 delay_us B @0x{c:08X}")
            for c in _DELAY_CAVE_B_CALLERS
        ),
        (_DELAY_CAVE_A, _DELAY48_ORIG + _DELAY48_ORIG, _P2_KEY_HOOK_BLOB, "C.Fn Page 2 Row 1 独立 KEY 项渲染例程 (OFF / ON / AR)"),
        (_P2_HOOK, _ORIG_P2_HOOK_4, cm0_flash.t_bl(_P2_HOOK, shoot_g3.menu().labels["row"]), "在第三页绘制独立 KEY 和 SHT"),
    ),
    cfn_handlers=cm0_flash.CfnHandlerSpec(
        dec_entry=0x080050F8,
        inc_entry=0x0800BCC4,
        ui_base=0x2000042E,
        off_open=0x00,
        off_edit=0x01,
        off_item=0x02,
        stubs=(0x08003860, 0x08011434, 0x080102D0, 0x080131E0),
    ),
    options_builder=_build_options_patches,
    options_verifier=_verify_options,
    anti_replay=cm0_flash.AntiReplaySpec(
        cc_init_fn=0x080141E8,
        read_fifo_fn=0x08014398,
        spi_read_byte_fn=0x08014438,
        spi_xfer_byte_fn=0x08014478,
        set_ch_fn=0x08011184,
        freq_tbl_addr=0x08016704,
        ch_addr=0x2000048E,
        id_addr=_SETTINGS_BASE + 7,
        state_addr=_AR_STATE_ADDR,
        rx_fifo_bl_addr=0x0800E5FA,
        rx_1a_addr=0x0800E5F0,
        rx_1a_orig=bytes.fromhex("20781a28"),
        rx_1a_reg=4,
        pktlen_write_sites=(
            0x0800E61E, 0x0800F59A, 0x080121EE,
            0x0801220E, 0x0801289E, 0x080128D0,
        ),
        aux_cave_addr=0,
        aux_cave_size=0,
        mx_gpio_compact=cm0_flash.MxGpioCompactSpec(
            fn_addr=0x0800CEC4,
            fn_size=0x258,
            ahbenr_mask=0x7E0000,
            write_pin_fn=0x0800A096,
            gpio_init_fn=0x08009F34,
            nvic_set_prio_fn=0x0800A2E0,
            nvic_enable_fn=0x0800A2CC,
            write_pins=(
                (4, 0x0004, 0), (4, 0x0010, 1), (2, 0x2080, 1),
                (2, 0xC304, 0), (5, 0x004C, 0), (0, 0x0238, 0),
                (0, 0x04C0, 1), (3, 0x0120, 1), (3, 0x2EC4, 0),
                (1, 0x0008, 1), (1, 0x0030, 0),
            ),
            gpio_inits=(
                (4, 0x0014, 1, 0, 0), (4, 0x0008, 0, 1, 0),
                (4, 0x0060, 0, 0, 0), (2, 0xE384, 1, 0, 0),
                (5, 0x0600, 0, 1, 0), (2, 0x0001, 2, 1, 0),
                (2, 0x1C0A, 0, 1, 0), (5, 0x004C, 1, 0, 0),
                (0, 0x06F8, 1, 0, 0), (1, 0x0400, 2, 1, 0),
                (1, 0xF080, 0, 1, 0), (3, 0x2FE4, 1, 0, 0),
                (3, 0x1000, 0, 0, 0), (3, 0x4000, 0, 1, 0),
                (3, 0x8000, 2, 1, 0), (0, 0x8000, 0, 1, 0),
                (1, 0x0038, 1, 0, 0), (1, 0x0100, 2, 2, 0),
            ),
            nvic_irqs=(5, 7),
        ),
        write_fifo_fn=0x0801441C,
        tx_send4_bl_addr=0x080121AE,
        tx_send2_bl_addr=0x08012242,
        tx_send4_delay_addr=0x080121B8,
        tx_send2_delay_addr=0x0801224C,
        tx_buf_addr=0x20000501,
        tx_send4_entry=0x080121A4,
        tx_send2_entry=0x08012238,
        tx_extra_stubs=(0x0800E358, 0x0800E33C),
    ),
)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return g3_panel.apply(SPEC, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return g3_panel.verify(SPEC, patched, key, options)
