# -*- coding: utf-8 -*-
"""Godox TT350P V1.2 —— 独立 C.Fn「KEY(Ey)」「光控屏蔽(OP)」+ 16 组 + 全模式 1/1024~1.1/1 补丁模块。

用户可见语义
------------
完全恢复原版 C.Fn 第 3 项 **bL（背光，0=10sec / 1=OFF / 2=ON）** 100% 原版功能，
将 C.Fn 菜单从 4 项扩展为 **7 项**（`St / AF / bL / Id / Ey / OP / SH`，均随 Flash 掉电保存）：

1. **独立 C.Fn 第 5 项 `Ey`（KEY 私有密钥，索引 `4`，RAM `0x200004A0 = settings[4]`）**：
   - `Ey = OF (0)` -> CC2500 SYNC1/0 = 原版 `50024 // (ID + 1)`（官方 CH/ID 完整保留）
   - `Ey = On (1)` -> CC2500 SYNC1/0 = `KEY ^ (ID & 0x7F)`（拦截未配对原版引闪器，切值即时生效）
2. **独立 C.Fn 第 7 项 `OP`（屏蔽光控 S1/S2，索引 `5`，RAM `0x200004A1 = settings[5]`）**：
   - `OP = OF (0)` -> 保持原版 M 档 `SLAVE` 键循环 `OFF -> S1 -> S2 -> OFF`
   - `OP = On (1)` -> 屏蔽 S1/S2 光控模式（并立即退出 S1/S2），无线模式仅在机顶/2.4G TX/2.4G RX 间切换
3. **固件版本号显示**：主屏版本显示 `U1.2 -> U9.1`（`0x080094DC` / `0x080094E4`）。
4. **2.4G Slave RX 16 组全解锁（`A..F` 与 `0..9`，`ALL = 0x50`）**：
   - 严格对齐Godox通用 2.4G 16 组协议：`0..9 = 0x00..0x09`，`A..F = 0x0A..0x0F`，`ALL = 0x50`；
   - 压缩 `0x08009608..0x080096DA` 组别段码绘图为 17 项查表（`M, A..F, 0..9`），扩展组别存储于
     `0x20000FF5` 并持久化于 Flash word `+0x0C` 保留字节 3。
5. **`unlock_1024` + `overdrive_11`（默认开启，机顶 M / S1/S2 / 2.4G Slave RX / 2.4G Master TX 全模式覆盖）**：
   - 绝不改动高压电容充电电压，独立 4 槽 `OD11_FLAGS[0..3]` (`0x20000FF0..0x20000FF3`) 覆盖机顶、S1/S2、
     Master M/A/B/C 与 Slave RX；拨轮严格 `1/1024 <-> ... <-> 1/2+0.7 <-> 1/1 <-> 1.1` 绝不跳过 `1/1`；
   - 2.4G RF `0xA9` `cmd=0xBC` 接收与发射完整支持 `0x64 (1/1024) .. 0x00 (1/1)` 与 `0xFE (1.1/1)`；
   - 真实 IGBT 脉宽表 `21..3000us` + `4800us (1.1/1)` 在机顶 M、光控 S1/S2 与无线 Slave RX 全链路一致生效。
6. **`ui_redesign`（默认开启）**：
   - `vec[4..10]` (`0x08003010`, 28 B) 监测 `settings[4] (Ey) == 1` 时点亮主屏空闲 `C.Fn` 图标。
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
from families import segment_panel  # noqa: E402
from families import compact_direct as native_ttl_mod  # noqa: E402
from common import normalize_options  # noqa: E402
from families import cm0_flash, hss_speedlite, shoot_compact  # noqa: E402

DEVICE = {
    "id": "tt350p",
    "name": "Godox TT350P",
    "kind": "flash",
    "model": "TT350P",
    "firmware_version": "V9.1.2",
    "image": "devices/tt350p/firmware/TT350P_V1.2.bin",
    "base": 0x08003000,
    "sha256": "6bbab90f9808fd0cfb18b650c888459af46c94c25b0242eb9c5d871c84965658",
    "out_name": "TT350P_V9.1_key{key:04X}.bin",
    "container_name": "TT350P_V9.1_key{key:04X}_container.bin",
    "notes": "恢复原版 C.Fn bL(背光) 100% 功能；C.Fn 扩展为 7 项新增独立 Ey(KEY 私有密钥 3 态: OF/On/Ar 抗重放, 0x200004A0) 与 "
             "OP(屏蔽光控 S1/S2 开关, 0x200004A1)，均掉电保存；Ar 抗重放模式同时支持 Master TX 12B SPECK-64/128 封包发射与 "
             "Slave RX 滚动码验签+白化+频偏+封堵 0x1A/PKTLEN=1 盲闪；支持无线 ID 0..99 (OF/01..99)、"
             "固件版本显示 U9.1、2.4G Slave RX 16 组 (A..F, 0..9, ALL=0x50)，"
             "以及机顶 M / S1/S2 / 无线 Slave RX / Master TX 全模式 1/1024..1/1..1.1/1 与 RF 0xFE",
    "usage": {
        "on": "C.Fn 菜单选择独立 Ey 项设为 On（标准私有密钥）或 Ar（抗重放三层安全模式）",
        "tip": "Ey 设为 OF 即切回原版 ID 通信；设为 Ar 开启三层抗重放（Master TX/Slave RX 双端 12B SPECK-64/128 + 白化 + 频偏，抵御 ESP32-S3 重放）；原版 bL 背光 100% 保留；OP=On 可屏蔽光控 S1/S2",
        "toggle": "长按 SYNC 进入 C.Fn，旋钮切至 Ey 项按 SET 切 OF / On / Ar（即时刷新同步字与 CC2500 物理层）；OP 开关光控屏蔽，SH 选择 OF 单拍或 On 群拍",
        "on_state": "On: SYNC1/0=KEY^(ID&0x7F)；Ar(抗重放): 同步激活 12B SPECK-64/128 滚动码+MAC+白化+密钥频偏，Master TX 发射 12B 加密帧且 Slave RX 拦截重放与 0x1A 盲闪",
        "off_state": "Ey=OF 时 CC2500 同步字回到原版 50024/(ID+1)，自动还原原版 4B/无白化/原频点，完全兼容原版引闪器",
        "indicator": "C.Fn 菜单 Ey 项显示 OF / On / Ar，OP 项显示 OF / On，版本显示 U9.1；开启 ui_redesign 时 Ey=On/Ar 主屏 C.Fn 玻璃徽章常亮，SH=On 为群拍",
        "side_effect": "无原版功能牺牲（原版 St/AF/bL/Id 100% 完整保留）",
        "persistence": "是（Ey 3 态/OP/16 组别均随 Flash 参数记录掉电保存，恢复出厂自动重置）",
    },
    "options": [
        antireplay.ANTI_REPLAY_OPTION,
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
        {
            "id": "unlock_1024",
            "type": "bool",
            "default": True,
            "label": "解锁 1/1024 超低功率档（全模式 M / RX / TX + 21us 单调脉宽）",
            "description": "将机顶 M、S1/S2、2.4G Slave RX 与 Master TX 最低功率延伸至 1/1024（RF 0x64），HT1621B 显示 1/128 -0.3..-3.0，IGBT 脉宽单调降至 21us",
            "filename_tag": "1024",
        },
        {
            "id": "ui_redesign",
            "type": "bool",
            "default": True,
            "label": "段码屏 KEY 状态徽章指示（点亮主屏空闲 C.Fn 图标）",
            "description": "实时监测独立 C.Fn Ey(KEY) 开关，于 HT1621B 刷屏前自动点亮玻璃空闲 C.Fn 徽章 (seg 8,1)，关闭密钥时熄灭",
            "filename_tag": "ui",
        },
        {
            "id": "overdrive_11",
            "type": "bool",
            "default": True,
            "label": "1.1/1 满放压榨档（全模式 M / S1/S2 / RX / TX + RF 0xFE，不升压）",
            "description": "绝不改动电容充电高压，在 1/1 之上新增独立 1.1 档位（1/2+0.7 <-> 1/1 <-> 1.1 绝不跳过 1/1），机顶/S1/S2/无线接收均输出 4800us 满放脉宽并支持 2.4G RF 0xFE 收发",
            "filename_tag": {False: "no11"},
        },
        native_ttl_mod.NATIVE_TTL_OPTION,
    ],
}

# ---------------------------------------------------------------------------
# 逆向精确常量与原版字节切片（TT350P_V1.2.bin, 46,628 B @ 0x08003000）
# ---------------------------------------------------------------------------
_SETTINGS_BASE = 0x2000049C     # [0]=St, [1]=AF, [2]=bL, [3]=Id, [4]=Ey(KEY), [5]=OP(OpticalSkip)
_BL_FLAG_ADDR = 0x2000049E
_KEY_FLAG_ADDR = 0x200004A0
_OP_FLAG_ADDR = 0x200004A1

# 隔离扩展 RAM（STM32F0 4 KB SRAM 顶端 16 B，SP=0x200009A8，绝对安全）
_EXT_RAM_ADDR = 0x20000FF0      # +0..+3: OD11_FLAGS[0..3], +4: HW_EXT (0..30), +5: EXT_GRP (0..15)
_EXT_HW_OFF = 4
_EXT_GRP_OFF = 5
_EXT_GRP_ADDR = _EXT_RAM_ADDR + _EXT_GRP_OFF
_PULSE_OD11_US = 4800           # < 0x15AE (5550us 硬件定时器上限), 0 升压

_OEM_22_US = (
    48, 52, 54, 60, 66, 72, 80, 88, 96, 107, 122,
    139, 159, 182, 211, 250, 301, 371, 470, 670, 1116, 3000,
)
_MTBL31_US = (21, 24, 27, 30, 33, 36, 39, 42, 45) + _OEM_22_US

# 17 项组别段码表 (seg_buf[0] 低字节, seg_buf[1] 高字节): M, A..F, 0..9
# M/A/B/C 与原版 0x0800961E..0x080096D6 逐位完全一致
_GRP_SEG_MASKS = (
    0xB0B0,  # 0: M  (原版精确)
    0xE0E1,  # 1: A  (原版精确)
    0xE00F,  # 2: B  (原版精确)
    0x00A9,  # 3: C  (原版精确)
    0xA00F,  # 4: D  (14段内竖杠 D，与 0 清晰区分)
    0x40E9,  # 5: E
    0x40E1,  # 6: F
    0xA0A9,  # 7: 0
    0xA000,  # 8: 1
    0x60C9,  # 9: 2
    0xE049,  # 10: 3
    0xE060,  # 11: 4
    0xC069,  # 12: 5
    0xC0E9,  # 13: 6
    0xA001,  # 14: 7
    0xE0E9,  # 15: 8
    0xE069,  # 16: 9
)
assert len(_GRP_SEG_MASKS) == 17 and len(set(_GRP_SEG_MASKS)) == 17

_VEC_RESET_ADDR = 0x08003004
_ORIG_RESET_ADDR = 0x080030D5
_VEC_HOOK_ADDR = 0x08003010
_VEC_HOOK_SIZE = 28

_SEG_BUF_ADDR = 0x2000048C
_SEG_SET_ADDR = 0x0800DD8C
_DIGIT_DRAW_ADDR = 0x08009344
_HT_BL_ADDR = 0x080096F0
_HT_WR_ADDR = 0x08008A28
_SYNC_FN_ADDR = 0x0800BE78

_MODE_ADDR = 0x2000013E
_WMODE_ADDR = 0x2000014D
_CUR_GRP_ADDR = 0x2000014F
_S1S2_ADDR = 0x20000157
_UI_MP_ADDR = 0x20000168
_UI_BASE_ADDR = 0x2000016C
_MULTI_MP_ADDR = 0x20000170
_HW_MP_ADDR = 0x2000017E
_SLAVE_GRP_ADDR = 0x20000186
_RF_FLAG_ADDR = 0x20000187
_HV_ADC_ADDR = 0x2000018E
_PULSE_OUT_ADDR = 0x200001A0
_PREV_SENT_BASE = 0x200001EC    # +1=GrpA(0x1ED), +2=GrpB(0x1EE), +3=GrpC(0x1EF)
_RF_TX_BUF_ADDR = 0x200001F3
_FLASH_BUF_EXT_BYTE = 0x2000051F

# 代码洞穴与挂钩地址
_CAVE_E_START = 0x0800E584      # 112 B 全零尾洞 (0x0800E584..0x0800E5F3)
_CAVE_E_SIZE = 112
_CAVE_G1_START = 0x08009608     # 150 B (0x08009608..0x0800969D，保留 0x0800969E: b 0x080096e2)
_CAVE_G1_END = 0x0800969E
_CAVE_G2_START = 0x080096A0     # 58 B (0x080096A0..0x080096D9)
_CAVE_G2_END = 0x080096DA
_CAVE_KDL1_START = 0x0800485A   # 86 B 死区 (u1024/od11 开启时 0 活跳入)
_CAVE_KDL1_END = 0x080048B0
_CAVE_KDL2_START = 0x080048B6   # 46 B 死区 (u1024/od11 开启时 0 活跳入)
_CAVE_KDL2_END = 0x080048E4
_CAVE_KUL_START = 0x08008D54    # 56 B 死区 (u1024/od11 开启时 0 活跳入)
_CAVE_KUL_END = 0x08008D8C

_H22_START = 0x08005DEC
_H22_END = 0x08005E84
_FIRE1_START = 0x0800602A
_FIRE1_END = 0x08006040
_FIRE4_START = 0x0800CE3C
_FIRE4_END = 0x0800CE4C

_KD_M = 0x0800475E
_KD_L = 0x08004854
_KD_EXIT = 0x08004B66
_KU_M = 0x08008C12
_KU_L = 0x08008CF4
_KU_EXIT = 0x08008FFC

_MDISP_ENTRY = 0x080050B4
_MD_BASE_START = 0x080050E0
_MD_BASE_END = 0x0800514E
_MD_SLASH = 0x08005174
_MD_EV = 0x080051DE
_MD_EV_MID_SAFE = 0x080051F4    # 68 B (0x080051F4..0x08005238)
_MD_POP = 0x08005238

_EE_HOOK = 0x0800A992
_EE_NEXT = 0x0800A9FA

_RX_START = 0x0800AC44
_TX_START = 0x0800ACF4
_TX_END = 0x0800ADA4

_RF_A9_ENTRY = 0x0800ADA4
_RF_A9_GRP_HOOK = 0x0800ADAE
_RF_A9_BC_HOOK = 0x0800AEC2
_RF_TX_PKT_ENTRY = 0x0800A594
_RF_TX_SEND_BL = 0x0800A5A8
_RF_SEND_HW = 0x0800C7A4

_CFN_DISP_ENTRY = 0x08003A34
_CFN_DISP_HOOK = 0x08003A5C
_CFN_DEC_POST = 0x080046E8
_CFN_INC_POST = 0x08008B98
_GRP_BTN_ENTRY = 0x080062EC
_GRP_BTN_HOOK = 0x08006302
_S1S2_BTN_ENTRY = 0x0800BEF8
_S1S2_BTN_HOOK = 0x0800BF1E
_FLASH_SAVE_FN = 0x080043D0
_FLASH_SAVE_CALL1 = 0x08009D26
_FLASH_SAVE_CALL2 = 0x0800B982
_FLASH_LOAD_HOOK = 0x0800ABB2
_FLASH_LOAD_NEXT_FN = 0x08005958
_FACTORY_RST_ENTRY = 0x08004C3C
_FACTORY_RST_HOOK = 0x08004CAC

_ORIG_SYNC_FN = bytes.fromhex(
    "0c4a10b5411c1046f7f736f90446010a042001f07cfee1b2052001f078fe"
    "142001f042fd332001f0c9fe7d20c00001f03bfd10bd68c30000"
)
assert len(_ORIG_SYNC_FN) == 56

_ORIG_H22 = bytes.fromhex(
    "00b500222349030007f05bfb293e413c413a41384136413441324130412e"
    "412c412a41284126412441224120411e411c411a411841164100012026e0"
    "022024e0032022e0042020e005201ee006201ce007201ae0082018e00920"
    "16e00a2014e00b2012e00c2010e00d200ee00e200ce00f200ae0102008e0"
    "112006e0122004e0132002e0142000e01520087000bd0a7000bd00007e010020"
)
assert len(_ORIG_H22) == _H22_END - _H22_START

_ORIG_FIRE1 = bytes.fromhex("fff7dffe234801781529ecd80806c10d17482c38445a")
_ORIG_FIRE4 = bytes.fromhex("f8f7d6ff2078152817d820784000345a")
_ORIG_KD_M = bytes.fromhex("a1737e5c162e")
_ORIG_KD_L = bytes.fromhex("a173c9b27e5c")
_ORIG_KU_M = bytes.fromhex("a673af5d162f")
_ORIG_KU_L = bytes.fromhex("af5d162fc4d0")
_ORIG_MD_BASE = bytes.fromhex(
    "122224213b0008f0e2f92b30392e392e392e392c392c392c392a392a392a"
    "3928392839283926392639263931393139313924392439243900"
)
_ORIG_MD_SLASH = bytes.fromhex("0321012008f008fe")
_ORIG_MD_EV = bytes.fromhex("021d914207d10724")
_ORIG_MD_EV_TAIL = bytes.fromhex(
    "821c914205d103241321002008f0c4fd08e0821e914201d1032403e0001f"
    "814211d107241521002008f0b6fd1121002008f0b2fd1121002004f08af8"
    "0f21204604f086f8"
)
_ORIG_EE = bytes.fromhex(
    "0f5d3b0002f08afd2b1b191b191b191b191b191b191b191b191b191b191b"
    "191b191b191b191b191b191b191b191b191b191b191b19000270dfe70855"
    "1055135d182b11d008dc002b0ed0062b0cd00c2b0ad0122b06d107e01e2b"
    "05d0242b03d02a2b01d008551055"
)
_ORIG_RX = bytes.fromhex(
    "ff2802d0462801d32a207047432801d3282070473f2801d3262070473c28"
    "01d324207047392801d322207047352801d320207047322801d31e207047"
    "2f2801d31c2070472b2801d31a207047282801d318207047252801d31620"
    "7047212801d3142070471e2801d3122070471b2801d310207047172801d3"
    "0e207047142801d30c207047112801d30a2070470d2801d3082070470a28"
    "01d306207047072801d304207047032801d30220704700207047"
)
_ORIG_TX = bytes.fromhex(
    "00b516283cd00edc030002f0d6fb154f254d254b25492547254525432541"
    "253f253d253b250022281ed009dc1838030002f0c3fb092412221220121e"
    "121c120028280bd004dc24280cd0262804d107e02a2801d0ff2800d04620"
    "00bd432000bd3f2000bd3c2000bd392000bd352000bd322000bd2f2000bd"
    "2b2000bd282000bd252000bd212000bd1e2000bd1b2000bd172000bd1420"
    "00bd112000bd0d2000bd0a2000bd072000bd032000bd002000bd"
)

assert len(_ORIG_FIRE1) == _FIRE1_END - _FIRE1_START
assert len(_ORIG_FIRE4) == _FIRE4_END - _FIRE4_START
assert len(_ORIG_MD_BASE) == 56
assert len(_ORIG_MD_EV_TAIL) == _MD_POP - _MD_EV_MID_SAFE
assert len(_ORIG_EE) == _EE_NEXT - _EE_HOOK
assert len(_ORIG_RX) == _TX_START - _RX_START
assert len(_ORIG_TX) == _TX_END - _TX_START


# ---------------------------------------------------------------------------
# 机器码构建器
# ---------------------------------------------------------------------------
def _pad_nops(code: bytes, total: int) -> bytes:
    assert len(code) <= total and (total - len(code)) % 2 == 0, (len(code), total)
    return code + cm0_flash.t_nop() * ((total - len(code)) // 2)


def _slice_orig(orig_data: bytes, start: int, end: int) -> bytes:
    return orig_data[start - cm0_flash.BASE : end - cm0_flash.BASE]


def _build_key_badge_hook() -> bytes:
    """vec[4..10] (0x08003010, 28 B)：Ey(settings[4])>=1 (On/Ar) 时置位 seg_buf[4]|=0x40 (C.Fn 图标)。"""
    a = cm0_flash.Asm(_VEC_HOOK_ADDR)
    a.emit(cm0_flash.t_push(1 << 4, lr=True))
    a.ldr_pc(3, "lit_flag")
    a.emit(cm0_flash.t_ldrb_imm(3, 3, 0))
    a.emit(cm0_flash.t_cmp_imm(3, 1))
    a.branch("blo", "flush")
    a.emit(cm0_flash.t_ldrb_imm(3, 1, 4))
    a.emit(cm0_flash.t_movs_imm(4, 0x40))
    a.emit(cm0_flash.t_orrs(3, 4))
    a.emit(cm0_flash.t_strb_imm(3, 1, 4))
    a.label("flush")
    a.bl(_HT_WR_ADDR)
    a.emit(cm0_flash.t_pop(1 << 4, pc=True))
    a.align4()
    a.label("lit_flag")
    a.word(_KEY_FLAG_ADDR)
    blob = a.finish()
    assert len(blob) == _VEC_HOOK_SIZE, len(blob)
    return blob


_CFN_FRONT_SIZE = 72            # 0x08003A34..0x08003A7B (释放 0x08003A7C..0x08003B47 共 204 B 作 Master TX 洞!)


def _build_cfn_disp_front(cave_e_va: int) -> bytes:
    """C.Fn 显示入口前半段 (0x08003A34, 72 B)：画 C.Fn 图标与 7 项标签 (St/AF/bL/Id/Ey/OP)，调 Cave E 画值。"""
    a = cm0_flash.Asm(_CFN_DISP_ENTRY)
    a.emit(cm0_flash.t_push((1 << 4) | (1 << 5) | (1 << 6), lr=True))
    a.emit(cm0_flash.t_movs_imm(1, 8))
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.bl(_SEG_SET_ADDR)
    a.emit(cm0_flash.t_movs_imm(1, 0x0F))
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.bl(_SEG_SET_ADDR)
    a.ldr_pc(4, 0x08003B3C)                               # 0x2000014B (+0=edit, +1=item, -0x32=blink)
    a.emit(cm0_flash.t_ldrb_imm(5, 4, 1))                # r5 = item (0..6)
    a.emit(cm0_flash.t_cmp_imm(5, 6))
    a.branch("bhi", "cfn_done")
    a.adr_pc(6, "lbl_tbl")
    a.emit(cm0_flash.t_lsls_imm(0, 5, 1))
    a.emit(cm0_flash.t_adds_reg(6, 6, 0))
    a.emit(cm0_flash.t_ldrb_imm(0, 6, 0))
    a.emit(cm0_flash.t_movs_imm(1, 0x11))
    a.bl(_DIGIT_DRAW_ADDR)
    a.emit(cm0_flash.t_ldrb_imm(0, 6, 1))
    a.emit(cm0_flash.t_movs_imm(1, 0x0F))
    a.bl(_DIGIT_DRAW_ADDR)
    a.bl(cave_e_va)
    a.label("cfn_done")
    a.emit(cm0_flash.t_pop((1 << 4) | (1 << 5) | (1 << 6), pc=True))
    a.align4()
    a.label("lbl_tbl")
    # 0:St(14,15) 1:AF(18,0F) 2:bL(16,1B) 3:Id(01,0D) 4:Ey(0E,17) 5:OP(00,1D)
    a.emit(bytes([0x14, 0x15, 0x18, 0x0F, 0x16, 0x1B, 0x01, 0x0D, 0x0E, 0x17, 0x00, 0x1D, 0x14, 0x1C]))
    blob = a.finish()
    assert len(blob) <= _CFN_FRONT_SIZE, len(blob)
    return _pad_nops(blob, _CFN_FRONT_SIZE)


def _build_cave_e() -> tuple[bytes, int]:
    """Cave E (0x0800E584..0x0800E5F3, 112 B)：统一 7 项 C.Fn 值绘制 (St/AF/bL/Id/Ey[OF/On/Ar]/OP[OF/On])。"""
    a = cm0_flash.Asm(_CAVE_E_START)

    # cfn_disp_val(r4=0x2000014B, r5=item in 0..5) — 调用方已保存 r4..r6
    disp_va = a.here()
    a.emit(cm0_flash.t_push(0, lr=True))
    a.emit(cm0_flash.t_ldrb_imm(0, 4, 0))                # edit flag [0x2000014B]
    a.emit(cm0_flash.t_cmp_imm(0, 1))
    a.branch("bne", "show_val")
    a.emit(cm0_flash.t_subs_imm8(4, 0x32))               # 0x2000014B - 0x32 == 0x20000119 (blink)
    a.emit(cm0_flash.t_ldrb_imm(0, 4, 0))
    a.emit(cm0_flash.t_cmp_imm(0, 0))
    a.branch("beq", "ret")

    a.label("show_val")
    a.ldr_pc(4, "lit_set")
    a.emit(cm0_flash.t_ldrb_reg(4, 4, 5))                # r4 = settings[item]
    a.emit(cm0_flash.t_cmp_imm(5, 3))                    # item == 3 (Id)?
    a.branch("bne", "non_id")
    a.emit(cm0_flash.t_cmp_imm(4, 0))
    a.branch("beq", "draw_of")
    a.emit(cm0_flash.t_mov(0, 4))
    a.emit(cm0_flash.t_movs_imm(1, 10))
    a.bl(0x080030F0)                                     # div10 -> r0=tens, r1=ones
    a.emit(cm0_flash.t_mov(4, 1))
    a.emit(cm0_flash.t_movs_imm(1, 0x0D))
    a.bl(_DIGIT_DRAW_ADDR)
    a.emit(cm0_flash.t_mov(0, 4))
    a.branch("b", "draw_last")

    a.label("non_id")
    a.adr_pc(6, "val_pack")
    a.emit(cm0_flash.t_ldrb_reg(0, 6, 5))                # packed 2-bit pair idx per val (0..2)
    a.emit(cm0_flash.t_lsls_imm(4, 4, 1))                # val * 2
    a.emit(struct.pack("<H", 0x40C0 | (4 << 3) | 0))     # lsrs r0, r4
    a.emit(cm0_flash.t_lsls_imm(0, 0, 30))
    a.emit(cm0_flash.t_lsrs_imm(0, 0, 29))               # (pair_idx & 3) * 2
    a.branch("b", "draw_pair")

    a.label("draw_of")
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.label("draw_pair")
    a.adr_pc(6, "pair_tbl")
    a.emit(cm0_flash.t_adds_reg(6, 6, 0))
    a.emit(cm0_flash.t_ldrb_imm(0, 6, 0))
    a.emit(cm0_flash.t_movs_imm(1, 0x0D))
    a.bl(_DIGIT_DRAW_ADDR)
    a.emit(cm0_flash.t_ldrb_imm(0, 6, 1))
    a.label("draw_last")
    a.emit(cm0_flash.t_movs_imm(1, 0x0B))
    a.bl(_DIGIT_DRAW_ADDR)
    a.label("ret")
    a.emit(cm0_flash.t_pop(0, pc=True))

    a.align4()
    a.label("lit_set")
    a.word(_SETTINGS_BASE)
    a.label("val_pack")
    # 2-bit pair idx: 0=OF, 1=On, 2=10, 3=Ar -> St(0->On,1->OF)=0x01, AF=0x01, bL(0->10,1->OF,2->On)=0x12, Id=0, Ey(0->OF,1->On,2->Ar)=0x34, OP(0->OF,1->On)=0x04
    a.emit(bytes([0x01, 0x01, 0x12, 0x00, 0x34, 0x04, 0x04, 0x00]))
    a.label("pair_tbl")
    # 0:OF(00,0F) 1:On(00,1A) 2:10(01,00) 3:Ar(0A,1F)
    a.emit(bytes([0x00, 0x0F, 0x00, 0x1A, 0x01, 0x00, 0x0A, 0x1F]))

    blob = _pad_nops(a.finish(), _CAVE_E_SIZE)
    return blob, disp_va


def _build_cave_g1() -> tuple[bytes, int]:
    """Cave G1 (0x08009608..0x0800969D, 150 B)：16 组段码渲染 + grp_btn_ext。"""
    a = cm0_flash.Asm(_CAVE_G1_START)

    # 1. 内联组别段码渲染 (入口 0x08009608，r4=0x2000014D WMODE，结束跳 0x080096DA)
    a.emit(cm0_flash.t_ldrb_imm(0, 4, 0))                # r0 = WMODE
    a.emit(cm0_flash.t_cmp_imm(0, 4))                    # Slave RX?
    a.branch("bne", "g_master")
    a.ldr_pc(1, "lit_ext")
    a.emit(cm0_flash.t_ldrb_imm(0, 1, _EXT_GRP_OFF))     # EXT_GRP (0..15)
    a.emit(cm0_flash.t_cmp_imm(0, 15))
    a.branch("bls", "g_s_ok")
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.label("g_s_ok")
    a.emit(cm0_flash.t_adds_imm8(0, 1))                  # 1..16 ('A'..'F', '0'..'9')
    a.branch("b", "g_draw")

    a.label("g_master")
    a.emit(cm0_flash.t_ldrb_imm(0, 4, 2))                # [0x2000014F] (0..3)
    a.emit(cm0_flash.t_cmp_imm(0, 3))
    a.branch("bhi", _CAVE_G2_END)                        # >3 不绘制

    a.label("g_draw")
    a.adr_pc(1, "grp_tbl")
    a.emit(cm0_flash.t_lsls_imm(0, 0, 1))
    a.emit(cm0_flash.t_ldrh_reg(2, 1, 0))                # r2 = (seg1<<8) | seg0
    a.ldr_pc(1, "lit_seg")
    a.emit(cm0_flash.t_ldrb_imm(0, 1, 0))
    a.emit(cm0_flash.t_uxtb(3, 2))
    a.emit(cm0_flash.t_orrs(0, 3))
    a.emit(cm0_flash.t_strb_imm(0, 1, 0))                # seg_buf[0] |= low
    a.emit(cm0_flash.t_lsrs_imm(2, 2, 8))
    a.emit(cm0_flash.t_ldrb_imm(0, 1, 1))
    a.emit(cm0_flash.t_orrs(0, 2))
    a.emit(cm0_flash.t_strb_imm(0, 1, 1))                # seg_buf[1] |= high
    a.branch("b", _CAVE_G2_END)

    # 2. grp_btn_ext(r0=0x20000134, r1=0, r2=WMODE)
    btn_va = a.here()
    a.emit(cm0_flash.t_cmp_imm(2, 4))                    # Slave RX?
    a.branch("bne", "btn_master")
    a.ldr_pc(3, "lit_ext")
    a.emit(cm0_flash.t_ldrb_imm(2, 3, _EXT_GRP_OFF))
    a.emit(cm0_flash.t_adds_imm8(2, 1))
    a.emit(cm0_flash.t_cmp_imm(2, 15))
    a.branch("bls", "btn_s_st")
    a.emit(cm0_flash.t_movs_imm(2, 0))
    a.label("btn_s_st")
    a.emit(cm0_flash.t_strb_imm(2, 3, _EXT_GRP_OFF))
    a.emit(cm0_flash.t_movs_imm(2, 1))
    a.emit(cm0_flash.t_strb_imm(2, 0, 0x1B))             # CUR_GRP 恒保持安全槽 1
    a.emit(cm0_flash.t_strb_imm(1, 0, 0x10))             # focus = 0
    a.emit(cm0_flash.t_bx_lr())

    a.label("btn_master")
    a.emit(cm0_flash.t_ldrb_imm(3, 0, 0x1B))
    a.emit(cm0_flash.t_adds_imm8(3, 1))
    a.emit(cm0_flash.t_cmp_imm(3, 3))
    a.branch("bls", "btn_m_st")
    a.emit(cm0_flash.t_movs_imm(3, 0))
    a.label("btn_m_st")
    a.emit(cm0_flash.t_strb_imm(3, 0, 0x1B))
    a.emit(cm0_flash.t_strb_imm(1, 0, 0x10))
    a.emit(cm0_flash.t_bx_lr())

    a.align4()
    a.label("lit_ext")
    a.word(_EXT_RAM_ADDR)
    a.label("lit_seg")
    a.word(_SEG_BUF_ADDR)
    a.label("grp_tbl")
    a.emit(struct.pack("<%dH" % len(_GRP_SEG_MASKS), *_GRP_SEG_MASKS))

    blob = _pad_nops(a.finish(), _CAVE_G1_END - _CAVE_G1_START)
    return blob, btn_va


def _build_cave_g2() -> tuple[bytes, int, int]:
    """Cave G2 (0x080096A0..0x080096D9, 58 B)：SH 回绕 + s1s2_hook。"""
    a = cm0_flash.Asm(_CAVE_G2_START)

    # Keep the shared dial constant at 0x46ae untouched.
    wrap_va = a.here()
    a.emit(cm0_flash.t_movs_imm(2, 6))
    a.emit(cm0_flash.t_strb_imm(2, 4, 0x18))
    a.emit(cm0_flash.t_pop(0xf8, pc=True))

    # 2. s1s2_hook(r0=0x20000134, r1=0)：OP(settings[5])==1 时屏蔽 S1/S2，否则原版 0->1->2->0
    s1s2_va = a.here()
    a.ldr_pc(2, "lit_set")
    a.emit(cm0_flash.t_ldrb_imm(3, 2, 5))                # settings[5] = OP
    a.emit(cm0_flash.t_mov(2, 0))
    a.emit(cm0_flash.t_adds_imm8(2, 0x20))               # 0x20000154
    a.emit(cm0_flash.t_cmp_imm(3, 1))
    a.branch("beq", "s1_clr")
    a.emit(cm0_flash.t_ldrb_imm(3, 2, 3))                # [0x20000157] = S1/S2
    a.emit(cm0_flash.t_adds_imm8(3, 1))
    a.emit(cm0_flash.t_cmp_imm(3, 2))
    a.branch("bls", "s1_st")
    a.label("s1_clr")
    a.emit(cm0_flash.t_movs_imm(3, 0))
    a.label("s1_st")
    a.emit(cm0_flash.t_strb_imm(3, 2, 3))
    a.emit(cm0_flash.t_strb_imm(1, 0, 0x10))
    a.emit(cm0_flash.t_bx_lr())

    a.align4()
    a.label("lit_ext")
    a.word(_EXT_RAM_ADDR)
    a.label("lit_set")
    a.word(_SETTINGS_BASE)

    blob = _pad_nops(a.finish(), _CAVE_G2_END - _CAVE_G2_START)
    return blob, wrap_va, s1s2_va


def _build_h22_cave(u1024: bool) -> tuple[bytes, int, int, int]:
    """0x08005DEC..0x08005E84 (152 B)：Helper22_new + factory_rst_ext + rf_grp_match + _MTBL31_US。"""
    max_ui = 0x3C if u1024 else 0x2A
    a = cm0_flash.Asm(_H22_START)

    # 1. Helper22_new(r0 = ui_mp) -> 写 HW_EXT(0..30) & HW_MP(0..21)
    a.ldr_pc(1, "lit_hw")
    a.ldr_pc(2, "lit_ext")
    a.emit(cm0_flash.t_cmp_imm(0, max_ui))
    a.branch("bls", "ok")
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.emit(cm0_flash.t_strb_imm(0, 2, _EXT_HW_OFF))
    a.emit(cm0_flash.t_strb_imm(0, 1, 0))
    a.emit(cm0_flash.t_bx_lr())
    a.label("ok")
    a.emit(cm0_flash.t_lsrs_imm(0, 0, 1))
    a.emit(cm0_flash.t_movs_imm(3, 30))
    a.emit(cm0_flash.t_subs_reg(0, 3, 0))                # full_idx = 30 - (ui >> 1) (0..30)
    a.emit(cm0_flash.t_strb_imm(0, 2, _EXT_HW_OFF))      # HW_EXT = full_idx
    a.emit(cm0_flash.t_subs_imm8(0, 9))
    a.branch("bhs", "st_hw")
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.label("st_hw")
    a.emit(cm0_flash.t_strb_imm(0, 1, 0))
    a.emit(cm0_flash.t_bx_lr())

    # 2. factory_rst_ext(r1 = 0)：清 S1/S2、OD11_FLAGS[0..3]、EXT_GRP=0、HW_EXT=9
    frst_va = a.here()
    a.ldr_pc(0, "lit_hw")                                # 0x2000017E - 0x27 == 0x20000157 (_S1S2_ADDR)
    a.emit(cm0_flash.t_subs_imm8(0, _HW_MP_ADDR - _S1S2_ADDR))
    a.emit(cm0_flash.t_strb_imm(1, 0, 0))                # S1/S2 = 0
    a.ldr_pc(2, "lit_ext")
    a.emit(cm0_flash.t_str_imm(1, 2, 0))                 # OD11_FLAGS[0..3] = 0
    a.emit(cm0_flash.t_movs_imm(0, 9))
    a.emit(cm0_flash.t_strb_imm(0, 2, _EXT_HW_OFF))      # HW_EXT = 9 (1/128)
    a.emit(cm0_flash.t_strb_imm(1, 2, _EXT_GRP_OFF))     # EXT_GRP = 0 ('A')
    a.emit(cm0_flash.t_bx_lr())

    # 3. rf_grp_match(r0=wire_grp) -> r0=1 匹配 / 0 不匹配（保留 r1, r2, r6）
    rfm_va = a.here()
    a.ldr_pc(3, "lit_ext")
    a.emit(cm0_flash.t_ldrb_imm(3, 3, _EXT_GRP_OFF))
    a.emit(cm0_flash.t_cmp_imm(3, 6))
    a.branch("blo", "rg_af")
    a.emit(cm0_flash.t_subs_imm8(3, 6))
    a.branch("b", "rg_cmp")
    a.label("rg_af")
    a.emit(cm0_flash.t_adds_imm8(3, 0x0A))
    a.label("rg_cmp")
    a.emit(cm0_flash.t_cmp_reg(0, 3))
    a.branch("bne", "rg_no")
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.emit(cm0_flash.t_bx_lr())
    a.label("rg_no")
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.emit(cm0_flash.t_bx_lr())

    a.align4()
    a.label("lit_hw")
    a.word(_HW_MP_ADDR)
    a.label("lit_ext")
    a.word(_EXT_RAM_ADDR)
    a.label("mtbl31")
    mtbl_va = a.here()
    a.emit(struct.pack("<%dH" % len(_MTBL31_US), *_MTBL31_US))
    return _pad_nops(a.finish(), _H22_END - _H22_START), frst_va, rfm_va, mtbl_va


def _build_fire_pulse_cave(od11: bool, mtbl_va: int) -> tuple[bytes, int]:
    """Cave KD_L1 (0x0800485A..0x080048AF, 86 B)：全模式 fire_pulse_helper -> r4 (保留 r5..r7)。"""
    a = cm0_flash.Asm(_CAVE_KDL1_START)
    fire_va = a.here()
    a.ldr_pc(0, "lit_ext")
    a.emit(cm0_flash.t_ldrb_imm(1, 0, _EXT_HW_OFF))      # r1 = HW_EXT (0..30)
    if od11:
        a.emit(cm0_flash.t_cmp_imm(1, 30))
        a.branch("bne", "use_tbl")
        a.ldr_pc(3, "lit_mode")                          # 0x2000013E (+0=mode, +0x0F=WMODE, +0x11=CUR_GRP, +0x49=RF_FLAG)
        a.emit(cm0_flash.t_ldrb_imm(2, 3, 0))
        a.emit(cm0_flash.t_lsls_imm(2, 2, 30))
        a.emit(cm0_flash.t_lsrs_imm(2, 2, 30))
        a.emit(cm0_flash.t_cmp_imm(2, 2))                # Multi (mode&3 == 2) 不参与 1.1 压榨
        a.branch("beq", "use_tbl")
        a.emit(cm0_flash.t_movs_imm(2, 0))               # 默认 slot = 0 (机顶 M / S1/S2 / Master M)
        a.emit(cm0_flash.t_ldrb_imm(4, 3, 0x0F))         # WMODE
        a.emit(cm0_flash.t_cmp_imm(4, 4))                # Radio Slave RX?
        a.branch("beq", "get_grp")
        a.emit(cm0_flash.t_movs_imm(4, 0x49))
        a.emit(cm0_flash.t_ldrb_reg(4, 3, 4))            # [0x20000187] RF_FLAG
        a.emit(cm0_flash.t_cmp_imm(4, 0x0A))
        a.branch("bne", "chk_od")
        a.label("get_grp")
        a.emit(cm0_flash.t_ldrb_imm(2, 3, 0x11))         # CUR_GRP (1..3)
        a.emit(cm0_flash.t_lsls_imm(2, 2, 30))
        a.emit(cm0_flash.t_lsrs_imm(2, 2, 30))
        a.label("chk_od")
        a.emit(cm0_flash.t_ldrb_reg(0, 0, 2))            # OD11_FLAGS[slot]
        a.emit(cm0_flash.t_cmp_imm(0, 1))
        a.branch("bne", "use_tbl")
        a.emit(cm0_flash.t_movs_imm(4, 75))              # 75 << 6 = 4800 us
        a.emit(cm0_flash.t_lsls_imm(4, 4, 6))
        a.emit(cm0_flash.t_bx_lr())
        a.label("use_tbl")
    a.ldr_pc(0, "lit_mtbl")
    a.emit(cm0_flash.t_lsls_imm(1, 1, 1))
    a.emit(cm0_flash.t_ldrh_reg(4, 0, 1))
    a.emit(cm0_flash.t_bx_lr())

    a.align4()
    a.label("lit_ext")
    a.word(_EXT_RAM_ADDR)
    if od11:
        a.label("lit_mode")
        a.word(_MODE_ADDR)
    a.label("lit_mtbl")
    a.word(mtbl_va)
    return _pad_nops(a.finish(), _CAVE_KDL1_END - _CAVE_KDL1_START), fire_va


def _build_rf_rx_bc_cave() -> tuple[bytes, int]:
    """Cave KD_L2 (0x080048B6..0x080048E3, 46 B)：RF 0xA9 cmd=0xBC 接收 (含 0xFE -> 1.1/1)。"""
    a = cm0_flash.Asm(_CAVE_KDL2_START)
    va = a.here()
    a.emit(cm0_flash.t_push(1 << 4, lr=True))
    a.ldr_pc(4, "lit_ext")
    a.ldr_pc(2, "lit_ui")                                # 0x20000168 (+0x1E == 0x20000186 SLAVE_GRP)
    a.emit(cm0_flash.t_ldrb_imm(3, 2, 0x1E))             # slot = SLAVE_GRP
    a.emit(cm0_flash.t_lsls_imm(3, 3, 30))
    a.emit(cm0_flash.t_lsrs_imm(3, 3, 30))
    a.emit(cm0_flash.t_cmp_imm(0, 0xFE))
    a.branch("bne", "rx_norm")
    a.emit(cm0_flash.t_movs_imm(0, 0))                   # ui_mp = 0 (1/1)
    a.emit(cm0_flash.t_movs_imm(1, 1))                   # OD11 = 1
    a.branch("b", "rx_st")
    a.label("rx_norm")
    a.bl(_RX_START)                                      # RF_Rx_new (仅改 r0/r1, 保留 r2/r3/r4)
    a.emit(cm0_flash.t_movs_imm(1, 0))                   # OD11 = 0
    a.label("rx_st")
    a.emit(cm0_flash.t_strb_reg(1, 4, 3))                # OD11_FLAGS[slot] = r1
    a.emit(cm0_flash.t_strb_reg(0, 2, 3))                # ui_mp[slot] = r0
    a.emit(cm0_flash.t_pop(1 << 4, pc=True))
    a.align4()
    a.label("lit_ext")
    a.word(_EXT_RAM_ADDR)
    a.label("lit_ui")
    a.word(_UI_MP_ADDR)
    return _pad_nops(a.finish(), _CAVE_KDL2_END - _CAVE_KDL2_START), va


def _build_rf_tx_od11_cave() -> tuple[bytes, int]:
    """Cave KU_L (0x08008D54..0x08008D8B, 56 B)：Master TX 0xA9 cmd=0xBC 自动发 0xFE (1.1/1)。"""
    a = cm0_flash.Asm(_CAVE_KUL_START)
    va = a.here()
    a.emit(cm0_flash.t_push(0, lr=True))
    a.ldr_pc(3, "lit_buf")                               # 0x200001F3
    a.emit(cm0_flash.t_ldrb_imm(1, 3, 2))                # cmd
    a.emit(cm0_flash.t_cmp_imm(1, 0xBC))
    a.branch("bne", "tx_send")
    a.emit(cm0_flash.t_ldrb_imm(2, 3, 3))                # rf_val
    a.emit(cm0_flash.t_cmp_imm(2, 0))
    a.branch("bne", "tx_send")
    a.emit(cm0_flash.t_ldrb_imm(0, 3, 1))                # wire_grp (0x0A=A, 0x0B=B, 0x0C=C)
    a.emit(cm0_flash.t_subs_imm8(0, 9))                  # 0x0A->1, 0x0B->2, 0x0C->3
    a.emit(cm0_flash.t_cmp_imm(0, 3))
    a.branch("bhi", "tx_send")
    a.ldr_pc(1, "lit_ext")
    a.emit(cm0_flash.t_ldrb_reg(1, 1, 0))                # OD11_FLAGS[slot]
    a.emit(cm0_flash.t_cmp_imm(1, 1))
    a.branch("bne", "tx_send")
    a.emit(cm0_flash.t_movs_imm(2, 0xFE))
    a.emit(cm0_flash.t_strb_imm(2, 3, 3))                # [0x200001F6] = 0xFE
    a.label("tx_send")
    a.bl(_RF_SEND_HW)
    a.emit(cm0_flash.t_pop(0, pc=True))
    a.align4()
    a.label("lit_buf")
    a.word(_RF_TX_BUF_ADDR)
    a.label("lit_ext")
    a.word(_EXT_RAM_ADDR)
    return _pad_nops(a.finish(), _CAVE_KUL_END - _CAVE_KUL_START), va


def _build_md_base(u1024: bool) -> bytes:
    """0x080050E0..0x08005118 (56 B) 映射 ui_base 并跳至 0x0800514E；严格保留 r0=0x18。"""
    max_ui = 0x3C if u1024 else 0x2A
    a = cm0_flash.Asm(_MD_BASE_START)
    a.emit(cm0_flash.t_cmp_imm(7, max_ui))
    a.branch("bls", "ok")
    a.emit(cm0_flash.t_movs_imm(7, 0x2A))
    a.emit(cm0_flash.t_strb_reg(7, 6, 4))
    a.label("ok")
    a.emit(cm0_flash.t_adds_ri(2, 7, 4))
    a.emit(cm0_flash.t_movs_imm(3, 171))
    a.emit(cm0_flash.t_muls(2, 3))
    a.emit(cm0_flash.t_lsrs_imm(2, 2, 10))
    a.emit(cm0_flash.t_movs_imm(3, 6))
    a.emit(cm0_flash.t_muls(2, 3))
    a.emit(cm0_flash.t_cmp_imm(2, 0x2A))
    a.branch("bls", "st")
    a.emit(cm0_flash.t_movs_imm(2, 0x2A))
    a.label("st")
    a.emit(cm0_flash.t_strb_reg(2, 5, 4))
    a.branch("b", _MD_BASE_END)
    return _pad_nops(a.finish(), len(_ORIG_MD_BASE))


def _emit_mdev_body(a: cm0_flash.Asm) -> None:
    """发射 md_ev_fn：渲染 +0.3/+0.7 与 -0.3..-3.0 (1/128..1/1024)，全模式槽 0..3 通用。"""
    a.emit(cm0_flash.t_push((1 << 4) | (1 << 5), lr=True))
    a.emit(cm0_flash.t_ldrb_reg(0, 6, 4))                # mp = ui_mp[grp]
    a.emit(cm0_flash.t_ldrb_reg(1, 5, 4))                # base = ui_base[grp]
    a.emit(cm0_flash.t_cmp_reg(0, 1))
    a.branch("beq", "ev_done")
    a.branch("bhi", "ev_neg")

    # mp < base -> +0.3 / +0.7
    a.emit(cm0_flash.t_subs_reg(2, 1, 0))
    a.emit(cm0_flash.t_movs_imm(5, 0))
    a.emit(cm0_flash.t_movs_imm(4, 3))
    a.emit(cm0_flash.t_cmp_imm(2, 3))
    a.branch("blo", "ev_plus")
    a.emit(cm0_flash.t_movs_imm(4, 7))
    a.label("ev_plus")
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.emit(cm0_flash.t_movs_imm(1, 0x13))                # '+' 竖线
    a.bl(_SEG_SET_ADDR)
    a.branch("b", "ev_draw")

    # mp > base -> 负 EV (-0.3..-3.0)
    a.label("ev_neg")
    a.emit(cm0_flash.t_subs_reg(0, 0, 1))
    a.emit(cm0_flash.t_movs_imm(5, 0))
    a.label("ev_div6")
    a.emit(cm0_flash.t_cmp_imm(0, 6))
    a.branch("blo", "ev_rem")
    a.emit(cm0_flash.t_subs_imm8(0, 6))
    a.emit(cm0_flash.t_adds_imm8(5, 1))
    a.branch("b", "ev_div6")
    a.label("ev_rem")
    a.emit(cm0_flash.t_movs_imm(4, 0))
    a.emit(cm0_flash.t_cmp_imm(0, 0))
    a.branch("beq", "ev_draw")
    a.emit(cm0_flash.t_movs_imm(4, 3))
    a.emit(cm0_flash.t_cmp_imm(0, 2))
    a.branch("beq", "ev_draw")
    a.emit(cm0_flash.t_movs_imm(4, 7))

    a.label("ev_draw")
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.emit(cm0_flash.t_movs_imm(1, 0x15))                # '-' 横线
    a.bl(_SEG_SET_ADDR)
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.emit(cm0_flash.t_movs_imm(1, 0x11))                # '.' 小数点
    a.bl(_SEG_SET_ADDR)
    a.emit(cm0_flash.t_mov(0, 5))
    a.emit(cm0_flash.t_movs_imm(1, 0x11))
    a.bl(_DIGIT_DRAW_ADDR)
    a.emit(cm0_flash.t_mov(0, 4))
    a.emit(cm0_flash.t_movs_imm(1, 0x0F))
    a.bl(_DIGIT_DRAW_ADDR)

    a.label("ev_done")
    a.emit(cm0_flash.t_pop((1 << 4) | (1 << 5), pc=True))


def _emit_md11_body(a: cm0_flash.Asm, lit_ext_label: str) -> None:
    """发射 md_11_fn：对全槽 r4=0..3（机顶/S1/S2/Master/Slave RX）检查 ui_mp[r4]==0 && OD11_FLAGS[r4]==1 净显 1.1。"""
    a.emit(cm0_flash.t_push(1 << 4, lr=True))
    a.emit(cm0_flash.t_ldrb_reg(0, 6, 4))                # ui_mp[r4]
    a.emit(cm0_flash.t_cmp_imm(0, 0))
    a.branch("bne", "md11_norm")
    a.ldr_pc(0, lit_ext_label)
    a.emit(cm0_flash.t_ldrb_reg(0, 0, 4))                # OD11_FLAGS[r4]
    a.emit(cm0_flash.t_cmp_imm(0, 1))
    a.branch("bne", "md11_norm")
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.emit(cm0_flash.t_movs_imm(1, 0x11))
    a.bl(_DIGIT_DRAW_ADDR)
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.emit(cm0_flash.t_movs_imm(1, 0x11))
    a.bl(_SEG_SET_ADDR)
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.emit(cm0_flash.t_movs_imm(1, 0x0F))
    a.bl(_DIGIT_DRAW_ADDR)
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.emit(cm0_flash.t_pop(1 << 4, pc=True))

    a.label("md11_norm")
    a.emit(cm0_flash.t_movs_imm(1, 3))
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.bl(_SEG_SET_ADDR)
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.emit(cm0_flash.t_pop(1 << 4, pc=True))


def _build_md11_inline() -> bytes:
    """0x080051F4..0x08005238 (68 B，u1024+od11 时 md_ev 死区) 构建 md_11_fn。"""
    a = cm0_flash.Asm(_MD_EV_MID_SAFE)
    _emit_md11_body(a, "lit_ext")
    a.align4()
    a.label("lit_ext")
    a.word(_EXT_RAM_ADDR)
    return _pad_nops(a.finish(), len(_ORIG_MD_EV_TAIL))


def _build_block1(u1024: bool, od11: bool) -> tuple[bytes, int, int, int, int]:
    """Block 1 (0x0800AC44..0x0800ACF4, 176 B)：RF_Rx_new + reset_stub + cfn_post_hook + md_ev_fn/md_11_fn。"""
    max_rf = 0x64 if u1024 else 0x46
    a = cm0_flash.Asm(_RX_START)

    # 1. RF_Rx_new(r0 = rf_byte) -> r0 = ui_mp (严格保留 r2/r3/r4)
    a.emit(cm0_flash.t_cmp_imm(0, 0xFF))
    a.branch("beq", "rx_ret")
    a.emit(cm0_flash.t_cmp_imm(0, max_rf))
    a.branch("bls", "rx_ok")
    a.emit(cm0_flash.t_movs_imm(0, max_rf))
    a.label("rx_ok")
    a.emit(cm0_flash.t_movs_imm(1, 3))
    a.emit(cm0_flash.t_muls(0, 1))
    a.emit(cm0_flash.t_adds_imm8(0, 1))
    a.ldr_pc(1, "lit_cccd")
    a.emit(cm0_flash.t_muls(0, 1))
    a.emit(cm0_flash.t_lsrs_imm(0, 0, 19))                # idx = (min(r0, max_rf)*3 + 1) // 10
    a.emit(cm0_flash.t_lsls_imm(0, 0, 1))                 # ui = idx * 2
    a.label("rx_ret")
    a.emit(cm0_flash.t_bx_lr())

    # 2. reset_stub (常驻)：清零 OD11_FLAGS[0..3]、HW_EXT=30、EXT_GRP=0，跳原版 Reset
    rst_va = a.here()
    a.ldr_pc(0, "lit_ext")
    a.emit(cm0_flash.t_movs_imm(1, 0))
    a.emit(cm0_flash.t_str_imm(1, 0, 0))                  # OD11_FLAGS[0..3] = 0
    a.emit(cm0_flash.t_movs_imm(1, 30))                   # 0x001E: byte4=30(HW_EXT), byte5=0(EXT_GRP)
    a.emit(cm0_flash.t_strh_imm(1, 0, _EXT_HW_OFF))
    a.ldr_pc(0, "lit_rst")
    a.emit(struct.pack("<H", 0x4700))                     # bx r0

    # 3. cfn_post_hook(r0=item>=3, r1=0x2000049C, r4=0x20000134) (常驻)
    post_va = a.here()
    a.emit(cm0_flash.t_push(0, lr=True))
    a.emit(cm0_flash.t_cmp_imm(0, 5))
    a.branch("beq", "chk_op")
    a.emit(cm0_flash.t_ldrb_imm(0, 1, 3))                 # ID = settings[3]
    a.bl(_SYNC_FN_ADDR)
    a.branch("b", "post_done")
    a.label("chk_op")
    a.emit(cm0_flash.t_ldrb_imm(0, 1, 5))                 # OP = settings[5]
    a.emit(cm0_flash.t_subs_imm8(0, 1))                   # OP==1 -> r0=0, Z=1
    a.branch("bne", "post_done")
    a.emit(cm0_flash.t_mov(2, 4))
    a.emit(cm0_flash.t_adds_imm8(2, 0x23))                # 0x20000134 + 0x23 == 0x20000157 (S1/S2)
    a.emit(cm0_flash.t_strb_imm(0, 2, 0))                 # r0 == 0!
    a.label("post_done")
    a.emit(cm0_flash.t_pop(0, pc=True))

    md11_blk1_va = 0
    if od11 and (not u1024):
        md11_blk1_va = a.here()
        _emit_md11_body(a, "lit_ext")

    mdev_va = 0
    if u1024:
        mdev_va = a.here()
        _emit_mdev_body(a)

    a.align4()
    a.label("lit_cccd")
    a.word(0x0000CCCD)
    a.label("lit_ext")
    a.word(_EXT_RAM_ADDR)
    a.label("lit_rst")
    a.word(_ORIG_RESET_ADDR)

    blk1 = _pad_nops(a.finish(), len(_ORIG_RX))
    md11_va = _MD_EV_MID_SAFE if (od11 and u1024) else md11_blk1_va
    return blk1, rst_va, post_va, mdev_va, md11_va


def _build_block2(u1024: bool, od11: bool) -> tuple[bytes, int, int]:
    """Block 2 (0x0800ACF4..0x0800ADA4, 176 B)：RF_Tx_new + 全模式 4 槽 kd/ku 步进枢纽。"""
    max_ui = 0x3C if u1024 else 0x2A
    max_idx = 30 if u1024 else 21
    a = cm0_flash.Asm(_TX_START)

    # 1. RF_Tx_new(r0 = ui_mp) -> r0 = rf_byte
    a.emit(cm0_flash.t_cmp_imm(0, 0xFF))
    a.branch("beq", "tx_ret")
    a.emit(cm0_flash.t_cmp_imm(0, max_ui))
    a.branch("bls", "tx_ok")
    a.emit(cm0_flash.t_movs_imm(0, max_ui))
    a.label("tx_ok")
    a.emit(cm0_flash.t_lsrs_imm(0, 0, 1))
    a.emit(cm0_flash.t_movs_imm(1, 10))
    a.emit(cm0_flash.t_muls(0, 1))
    a.emit(cm0_flash.t_adds_imm8(0, 1))
    a.ldr_pc(1, "lit_aaab")
    a.emit(cm0_flash.t_muls(0, 1))
    a.emit(cm0_flash.t_lsrs_imm(0, 0, 17))                # (idx * 10 + 1) // 3
    a.label("tx_ret")
    a.emit(cm0_flash.t_bx_lr())

    kd_va = 0
    ku_va = 0
    if u1024 or od11:
        # 2. kd_helper(r1=grp, r7=ui_mp, r4=struct)
        kd_va = a.here()
        a.emit(cm0_flash.t_strb_imm(1, 4, 0x0E))
        a.emit(cm0_flash.t_mov(0, 7))
        a.emit(cm0_flash.t_movs_imm(2, 1))
        a.branch("b", "dial_common")

        # 3. ku_helper(r6=grp, r5=ui_mp, r4=struct) -> 直落 dial_common
        ku_va = a.here()
        a.emit(cm0_flash.t_strb_imm(6, 4, 0x0E))
        a.emit(cm0_flash.t_mov(0, 5))
        a.emit(cm0_flash.t_mov(1, 6))
        a.emit(cm0_flash.t_movs_imm(2, 0))

        # dial_step_common(r0=ui_mp, r1=grp(0..3), r2=is_down, r4=struct)
        a.label("dial_common")
        a.emit(cm0_flash.t_push((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), lr=True))
        a.emit(cm0_flash.t_ldrb_reg(3, 0, 1))             # cur_ui
        a.ldr_pc(5, "lit_ext")
        a.emit(cm0_flash.t_ldrb_reg(6, 5, 1))             # OD11_FLAGS[grp]

        # case 0xFF ('--'): kd 保持，ku -> max_ui
        a.emit(cm0_flash.t_cmp_imm(3, 0xFF))
        a.branch("bne", "not_ff")
        a.emit(cm0_flash.t_cmp_imm(2, 0))
        a.branch("bne", "ret_pop")
        a.emit(cm0_flash.t_movs_imm(3, max_ui))
        a.branch("b", "clear_wr")

        # case 0x00 ('1/1' or '1.1')
        a.label("not_ff")
        a.emit(cm0_flash.t_cmp_imm(3, 0))
        a.branch("bne", "step")
        a.emit(cm0_flash.t_cmp_imm(2, 0))
        a.branch("beq", "up_from_0")
        if od11:
            a.emit(cm0_flash.t_cmp_imm(6, 1))
            a.branch("bne", "to_step1")
            a.emit(cm0_flash.t_movs_imm(6, 0))
            a.emit(cm0_flash.t_strb_reg(6, 5, 1))         # 1.1 -> 1/1 (OD11[grp]=0, 绝不跳过 1/1!)
            a.branch("b", "inval_tx")
            a.label("to_step1")
        a.emit(cm0_flash.t_movs_imm(3, 2))                # 1/1 -> 1/2+0.7
        a.branch("b", "clear_wr")

        a.label("up_from_0")
        if od11:
            a.emit(cm0_flash.t_cmp_imm(6, 1))
            a.branch("beq", "ret_pop")
            a.emit(cm0_flash.t_movs_imm(6, 1))
            a.emit(cm0_flash.t_strb_reg(6, 5, 1))         # 1/1 -> 1.1 (OD11[grp]=1)
            a.label("inval_tx")
            # Master TX 组 (grp 1..3) 令 prev_sent_mp[grp-1] = 0xFE 触发即时重发
            a.emit(cm0_flash.t_cmp_imm(1, 0))
            a.branch("beq", "ret_pop")
            a.emit(cm0_flash.t_movs_imm(6, 0xFE))
            a.emit(cm0_flash.t_adds_imm8(0, 0x84))        # 0x20000168 + 0x84 == 0x200001EC
            a.emit(cm0_flash.t_strb_reg(6, 0, 1))
        a.branch("b", "ret_pop")

        # case 0 < cur <= max_ui
        a.label("step")
        a.emit(cm0_flash.t_cmp_imm(3, max_ui))
        a.branch("bls", "cur_ok")
        a.emit(cm0_flash.t_movs_imm(3, max_ui))
        a.label("cur_ok")
        a.emit(cm0_flash.t_lsrs_imm(3, 3, 1))
        a.emit(cm0_flash.t_cmp_imm(2, 0))
        a.branch("bne", "do_dec")
        a.emit(cm0_flash.t_subs_imm8(3, 1))
        a.branch("b", "from_idx")

        a.label("do_dec")
        a.emit(cm0_flash.t_cmp_imm(3, max_idx))
        a.branch("blo", "inc_ok")
        a.branch("b", "ret_pop")
        a.label("inc_ok")
        a.emit(cm0_flash.t_adds_imm8(3, 1))

        a.label("from_idx")
        a.emit(cm0_flash.t_lsls_imm(3, 3, 1))

        a.label("clear_wr")
        if od11:
            a.emit(cm0_flash.t_movs_imm(6, 0))
            a.emit(cm0_flash.t_strb_reg(6, 5, 1))         # 离开 1/1 清 OD11[grp]=0
        a.emit(cm0_flash.t_strb_reg(3, 0, 1))

        # 更新 ui_base[grp]
        a.emit(cm0_flash.t_adds_imm8(3, 4))
        a.emit(cm0_flash.t_movs_imm(6, 171))
        a.emit(cm0_flash.t_muls(3, 6))
        a.emit(cm0_flash.t_lsrs_imm(3, 3, 10))
        a.emit(cm0_flash.t_movs_imm(6, 6))
        a.emit(cm0_flash.t_muls(3, 6))
        a.emit(cm0_flash.t_cmp_imm(3, 0x2A))
        a.branch("bls", "sb_ok")
        a.emit(cm0_flash.t_movs_imm(3, 0x2A))
        a.label("sb_ok")
        a.emit(cm0_flash.t_adds_imm8(0, 4))
        a.emit(cm0_flash.t_strb_reg(3, 0, 1))

        a.label("ret_pop")
        a.emit(cm0_flash.t_pop((1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True))

    a.align4()
    a.label("lit_aaab")
    a.word(0x0000AAAB)
    if u1024 or od11:
        a.label("lit_ext")
        a.word(_EXT_RAM_ADDR)
    return _pad_nops(a.finish(), len(_ORIG_TX)), kd_va, ku_va


def _build_ee_cave(u1024: bool, restore: int) -> tuple[bytes, int]:
    """Cave EE (0x0800A992..0x0800A9FA, 104 B)：ui_mp 校验 + load_ext_grp_hook (常驻)。"""
    max_ui = 0x3C if u1024 else 0x2A
    a = cm0_flash.Asm(_EE_HOOK)

    # 1. 内联校验 0..max_ui 偶数（严格保留 r0=0x2A/r1=ui_mp/r2=ui_base/r4=grp/r6=0）
    a.emit(cm0_flash.t_ldrb_reg(7, 1, 4))
    a.emit(cm0_flash.t_cmp_imm(7, max_ui))
    a.branch("bhi", "bad")
    a.emit(cm0_flash.t_lsls_imm(3, 7, 31))
    a.branch("beq", "ok")
    a.label("bad")
    a.emit(cm0_flash.t_mov(7, 0))
    a.emit(cm0_flash.t_strb_reg(7, 1, 4))
    a.label("ok")
    a.emit(cm0_flash.t_adds_ri(3, 7, 4))
    a.emit(cm0_flash.t_movs_imm(7, 171))
    a.emit(cm0_flash.t_muls(3, 7))
    a.emit(cm0_flash.t_lsrs_imm(3, 3, 10))
    a.emit(cm0_flash.t_movs_imm(7, 6))
    a.emit(cm0_flash.t_muls(3, 7))
    a.emit(cm0_flash.t_cmp_reg(3, 0))
    a.branch("bls", "sb")
    a.emit(cm0_flash.t_mov(3, 0))
    a.label("sb")
    a.emit(cm0_flash.t_strb_reg(3, 2, 4))
    a.branch("b", _EE_NEXT)

    # 2. load_ext_grp_hook()：从 Flash 缓冲 [0x2000051F] 恢复 EXT_GRP，清零 OD11，调 0x08005958
    load_va = a.here()
    a.emit(cm0_flash.t_push(0, lr=True))
    a.ldr_pc(2, "lit_ext")
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.emit(cm0_flash.t_str_imm(0, 2, 0))                 # OD11_FLAGS[0..3] = 0
    a.ldr_pc(1, "lit_fbuf")                              # 0x2000051F
    a.bl(restore)  # r0: 0..15 or invalid legacy value, SH separately restored
    a.emit(cm0_flash.t_cmp_imm(0, 15))
    a.branch("bls", "leg_st")
    a.ldr_pc(1, "lit_wm")                                # 0x2000014D (+0=WMODE, +2=CUR_GRP)
    a.emit(cm0_flash.t_ldrb_imm(0, 1, 2))
    a.emit(cm0_flash.t_subs_imm8(0, 1))
    a.emit(cm0_flash.t_cmp_imm(0, 2))
    a.branch("bls", "leg_st")
    a.emit(cm0_flash.t_movs_imm(0, 0))
    a.label("leg_st")
    a.emit(cm0_flash.t_strb_imm(0, 2, _EXT_GRP_OFF))
    a.ldr_pc(1, "lit_wm")
    a.emit(cm0_flash.t_ldrb_imm(0, 1, 0))                # WMODE
    a.emit(cm0_flash.t_cmp_imm(0, 4))
    a.branch("bne", "leg_go")
    a.emit(cm0_flash.t_movs_imm(0, 1))
    a.emit(cm0_flash.t_strb_imm(0, 1, 2))                # Slave RX 保持 CUR_GRP = 1
    a.label("leg_go")
    a.bl(_FLASH_LOAD_NEXT_FN)
    a.emit(cm0_flash.t_pop(0, pc=True))

    a.align4()
    a.label("lit_ext")
    a.word(_EXT_RAM_ADDR)
    a.label("lit_fbuf")
    a.word(_FLASH_BUF_EXT_BYTE)
    a.label("lit_wm")
    a.word(_WMODE_ADDR)

    return _pad_nops(a.finish(), len(_ORIG_EE)), load_va


def _build_options_patches(orig_data: bytes, opts: dict) -> list[tuple[int, bytes, bytes, str]]:
    """生成 TT350P 全量补丁列表（常驻核心 + 可选增强）。"""
    u1024 = bool(opts.get("unlock_1024", True))
    ui = bool(opts.get("ui_redesign", True))
    od11 = bool(opts.get("overdrive_11", True))
    ar_on = bool(opts.get("anti_replay", True))
    patches: list[tuple[int, bytes, bytes, str]] = []

    # ---- 常驻核心补丁（独立 C.Fn Ey/OP、版本 U9.1、16 组、光控屏蔽、Flash/Reset 完整支持）----
    cave_e, cfn_disp_va = _build_cave_e()
    cfn_front = _build_cfn_disp_front(cfn_disp_va)
    cave_g1, grp_btn_va = _build_cave_g1()
    cave_g2, wrap_va, s1s2_va = _build_cave_g2()
    h22_blob, frst_va, rf_grp_va, mtbl_va = _build_h22_cave(u1024)
    save_patch, labels = shoot_compact.p_storage(orig_data)
    patches.append(save_patch)
    patches.extend(shoot_compact.calls("tt350p", labels["prep"]))
    ee_blob, load_ext_va = _build_ee_cave(u1024, labels["restore"])
    blk1, rst_va, cfn_post_va, mdev_va, md11_va = _build_block1(u1024, od11)
    blk2, kd_va, ku_va = _build_block2(u1024, od11)

    cfn_dec_post = (
        cm0_flash.t_cmp_imm(0, 3)
        + cm0_flash.t_b_cond(0x3, _CFN_DEC_POST + 2, 0x080046F2)
        + cm0_flash.t_bl(_CFN_DEC_POST + 4, cfn_post_va)
        + cm0_flash.t_b(_CFN_DEC_POST + 8, 0x080046F2)
    )
    cfn_inc_post = (
        cm0_flash.t_cmp_imm(0, 3)
        + cm0_flash.t_b_cond(0x3, _CFN_INC_POST + 2, 0x08008BA2)
        + cm0_flash.t_bl(_CFN_INC_POST + 4, cfn_post_va)
        + cm0_flash.t_b(_CFN_INC_POST + 8, 0x08008BA2)
    )
    grp_btn_call = _pad_nops(
        cm0_flash.t_push(0, lr=True)
        + cm0_flash.t_bl(_GRP_BTN_HOOK + 2, grp_btn_va)
        + cm0_flash.t_pop(0, pc=True),
        0x0800631E - _GRP_BTN_HOOK,
    )
    rf_grp_call = (
        cm0_flash.t_bl(_RF_A9_GRP_HOOK, rf_grp_va)
        + cm0_flash.t_cmp_imm(0, 0)
        + cm0_flash.t_b_cond(0x0, _RF_A9_GRP_HOOK + 6, 0x0800AE8C)
    )
    s1s2_call = _pad_nops(
        cm0_flash.t_push(0, lr=True)
        + cm0_flash.t_bl(_S1S2_BTN_HOOK + 2, s1s2_va)
        + cm0_flash.t_pop(0, pc=True),
        0x0800BF30 - _S1S2_BTN_HOOK,
    )

    patches.extend([
        # 版本号 U1.2 -> U9.1
        (0x080094DC, bytes.fromhex("0120"), bytes.fromhex("0920"), "版本号显示 U1.2 -> U9.1 (主版本 '1' -> '9')"),
        (0x080094E4, bytes.fromhex("0220"), bytes.fromhex("0120"), "版本号显示 U1.2 -> U9.1 (次版本 '2' -> '1')"),

        # C.Fn 4 项 -> 7 项 (新增 4=Ey KEY, 5=OP 光控屏蔽；原版 bL 背光 100% 保留)
        (0x0800E3FF, bytes.fromhex("03"), bytes.fromhex("01"), "C.Fn 项 5 (OP) 上限表 3 -> 1 (OF/On)"),
        (0x08004700, bytes.fromhex("2276f3e7"), cm0_flash.t_bl(0x08004700, wrap_va), "C.Fn DEC 回绕 0->6"),
        (0x08008BAC, bytes.fromhex("032a"), bytes.fromhex("062a"), "C.Fn INC 菜单回绕上限 3 -> 6 (7 项)"),
        (0x0800AB60, bytes.fromhex("0528"), bytes.fromhex("0628"), "Flash Load 校验循环 5 -> 7 项 (含 Ey/OP)"),
        (0x08004C90, bytes.fromhex("0528"), bytes.fromhex("0628"), "Factory Reset 清零循环 5 -> 7 项 (含 Ey/OP)"),
        (_CAVE_E_START, b"\x00" * _CAVE_E_SIZE, cave_e, "Cave E: 统一 7 项 C.Fn 值绘制 (St/AF/bL/Id/Ey[OF/On/Ar]/OP)"),
        (_CFN_DISP_ENTRY, _slice_orig(orig_data, _CFN_DISP_ENTRY, _CFN_DISP_ENTRY + _CFN_FRONT_SIZE), cfn_front,
         "C.Fn Display 前半段 (0x08003A34, 72B)：7 项标签绘制，释放 204B Master TX 抗重放洞"),
        (_CFN_DEC_POST, _slice_orig(orig_data, _CFN_DEC_POST, _CFN_DEC_POST + 10), cfn_dec_post,
         "C.Fn DEC 改值后挂钩 (Id/Ey 刷新 SYNC, OP=On 退 S1/S2)"),
        (_CFN_INC_POST, _slice_orig(orig_data, _CFN_INC_POST, _CFN_INC_POST + 10), cfn_inc_post,
         "C.Fn INC 改值后挂钩 (Id/Ey 刷新 SYNC, OP=On 退 S1/S2)"),

        # 16 组 (A..F, 0..9, ALL=0x50) + 光控屏蔽 + Flash/Reset 持久化
        (_CAVE_G1_START, _slice_orig(orig_data, _CAVE_G1_START, _CAVE_G1_END), cave_g1,
         "Cave G1: 17 项组别段码渲染 (M,A..F,0..9) + Slave RX 16 组按键 + RF 16 组匹配"),
        (_CAVE_G2_START, _slice_orig(orig_data, _CAVE_G2_START, _CAVE_G2_END), cave_g2,
         "Cave G2: C.Fn SH 菜单回绕 + S1/S2 光控屏蔽挂钩"),
        (_GRP_BTN_HOOK, _slice_orig(orig_data, _GRP_BTN_HOOK, 0x0800631E), grp_btn_call,
         "Slave RX 组别键挂钩 (16 组循环 A..F, 0..9)"),
        (_RF_A9_GRP_HOOK, _slice_orig(orig_data, _RF_A9_GRP_HOOK, _RF_A9_GRP_HOOK + 8), rf_grp_call,
         "RF 0xA9 组别匹配挂钩 (0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50)"),
        (_S1S2_BTN_HOOK, _slice_orig(orig_data, _S1S2_BTN_HOOK, 0x0800BF30), s1s2_call,
         "S1/S2 光控键挂钩 (OP=On 跳过光控, OP=OF 保持原版)"),
        (_FLASH_LOAD_HOOK, cm0_flash.t_bl(_FLASH_LOAD_HOOK, _FLASH_LOAD_NEXT_FN),
         cm0_flash.t_bl(_FLASH_LOAD_HOOK, load_ext_va), "Flash Load 恢复 EXT_GRP 并清零 OD11"),
        (_FACTORY_RST_HOOK, _slice_orig(orig_data, _FACTORY_RST_HOOK, _FACTORY_RST_HOOK + 4),
         cm0_flash.t_bl(_FACTORY_RST_HOOK, frst_va), "Factory Reset 清零 S1/S2、OD11 与 EXT_GRP"),

        # 常驻底座：Reset 桩 + Helper22_new + EE 校验 + RF_Rx/RF_Tx
        (_VEC_RESET_ADDR, struct.pack("<I", _ORIG_RESET_ADDR), struct.pack("<I", rst_va | 1),
         "vec[1] Reset 挂钩初始化 OD11_FLAGS/HW_EXT/EXT_GRP"),
        (_H22_START, _ORIG_H22, h22_blob, "Helper22_new + factory_rst_ext + 31 项 IGBT 脉宽表"),
        (_EE_HOOK, _ORIG_EE, ee_blob, "EEPROM_Load 档位校验 + load_ext_grp_hook"),
        (_RX_START, _ORIG_RX, blk1, "Block 1 (RF_Rx + reset_stub + md_ev_fn/md_11_fn)"),
        (_TX_START, _ORIG_TX, blk2, "Block 2 (RF_Tx + 全模式 4 槽 kd/ku 步进枢纽)"),
    ])

    if ar_on:
        patches.extend([
            (0x0800E3FE, bytes.fromhex("01"), bytes.fromhex("02"),
             "抗重放 UI：C.Fn Ey 项上限表 1 -> 2 (0=OF, 1=On, 2=Ar 抗重放，同步生效于 Flash Load)"),
            (0x0800E1A1, bytes.fromhex("e9"), bytes.fromhex("60"),
             "抗重放 UI：7 段字模表[0x1F] E9 -> 60 ('r'，用于 Ey Ar 抗重放显示)"),
        ])

    if ui:
        hook_blob = _build_key_badge_hook()
        patches.extend([
            (
                _VEC_HOOK_ADDR,
                b"\x00" * _VEC_HOOK_SIZE,
                hook_blob,
                "ui_redesign: 注入 HT1621B C.Fn KEY 徽章 hook (0x%08X, %d B)" % (_VEC_HOOK_ADDR, len(hook_blob)),
            ),
            (
                _HT_BL_ADDR,
                cm0_flash.t_bl(_HT_BL_ADDR, _HT_WR_ADDR),
                cm0_flash.t_bl(_HT_BL_ADDR, _VEC_HOOK_ADDR),
                "ui_redesign: HT1621B 主屏刷屏入口 @0x%08X 转接 KEY 徽章 hook" % _HT_BL_ADDR,
            ),
        ])

    if bool(opts.get("native_ttl", True)):
        patches.extend(native_ttl_mod.build_native_ttl_patches("tt350p", opts))

    if not (u1024 or od11):
        return patches

    # ---- 可选功率/压榨补丁（全模式机顶 M / S1/S2 / Slave RX / Master TX）----
    fire_cave, fire_va = _build_fire_pulse_cave(od11, mtbl_va)
    fire1_new = _pad_nops(
        cm0_flash.t_bl(_FIRE1_START, _H22_START) + cm0_flash.t_bl(_FIRE1_START + 4, fire_va),
        len(_ORIG_FIRE1),
    )
    fire4_new = _pad_nops(
        cm0_flash.t_bl(_FIRE4_START, _H22_START) + cm0_flash.t_bl(_FIRE4_START + 4, fire_va),
        len(_ORIG_FIRE4),
    )
    kd_m_new = cm0_flash.t_bl(_KD_M, kd_va) + cm0_flash.t_b(_KD_M + 4, _KD_EXIT)
    kd_l_new = cm0_flash.t_bl(_KD_L, kd_va) + cm0_flash.t_b(_KD_L + 4, _KD_EXIT)
    ku_m_new = cm0_flash.t_bl(_KU_M, ku_va) + cm0_flash.t_b(_KU_M + 4, _KU_EXIT)
    ku_l_new = cm0_flash.t_bl(_KU_L, ku_va) + cm0_flash.t_b(_KU_L + 4, _KU_EXIT)

    patches.extend([
        (_CAVE_KDL1_START, _slice_orig(orig_data, _CAVE_KDL1_START, _CAVE_KDL1_END), fire_cave,
         "Cave KD_L1: 全模式 fire_pulse_helper (机顶/S1/S2/Master/Slave RX)"),
        (_FIRE1_START, _ORIG_FIRE1, fire1_new, "常态起辉 Site 1 -> Helper22_new + fire_pulse_helper"),
        (_FIRE4_START, _ORIG_FIRE4, fire4_new, "常态起辉 Site 4 -> Helper22_new + fire_pulse_helper"),
        (_KD_M, _ORIG_KD_M, kd_m_new, "Master 降档拨轮 -> kd_helper"),
        (_KD_L, _ORIG_KD_L, kd_l_new, "Local/Slave RX 降档拨轮 -> kd_helper"),
        (_KU_M, _ORIG_KU_M, ku_m_new, "Master 升档拨轮 -> ku_helper"),
        (_KU_L, _ORIG_KU_L, ku_l_new, "Local/Slave RX 升档拨轮 -> ku_helper"),
    ])

    if u1024:
        md_ev_call = _pad_nops(
            cm0_flash.t_bl(_MD_EV, mdev_va)
            + cm0_flash.t_pop((1 << 3) | (1 << 4) | (1 << 5) | (1 << 6) | (1 << 7), pc=True),
            len(_ORIG_MD_EV),
        )
        patches.extend([
            (_MD_BASE_START, _ORIG_MD_BASE, _build_md_base(u1024), "M_disp ui_base 映射 (1/128..1/1024)"),
            (_MD_EV, _ORIG_MD_EV, md_ev_call, "M_disp EV 子档位调用 md_ev_fn (-0.3..-3.0)"),
        ])

    if od11:
        rx_bc_cave, rx_bc_va = _build_rf_rx_bc_cave()
        tx_od_cave, tx_od_va = _build_rf_tx_od11_cave()
        rf_bc_call = _pad_nops(
            bytes.fromhex("1046")                                # mov r0, r2
            + cm0_flash.t_bl(_RF_A9_BC_HOOK + 2, rx_bc_va)
            + cm0_flash.t_b(_RF_A9_BC_HOOK + 6, 0x0800AF04),
            14,
        )
        md_slash_new = (
            cm0_flash.t_bl(_MD_SLASH, md11_va)
            + cm0_flash.t_cmp_imm(0, 0)
            + cm0_flash.t_b_cond(0x0, _MD_SLASH + 6, _MD_POP)
        )
        patches.extend([
            (_CAVE_KDL2_START, _slice_orig(orig_data, _CAVE_KDL2_START, _CAVE_KDL2_END), rx_bc_cave,
             "overdrive_11: RF 0xA9 cmd=0xBC 接收挂钩 (支持 0xFE 1.1/1 并自动清零 OD11)"),
            (_RF_A9_BC_HOOK, _slice_orig(orig_data, _RF_A9_BC_HOOK, _RF_A9_BC_HOOK + 14), rf_bc_call,
             "overdrive_11: RF 0xA9 cmd=0xBC 挂接 rf_rx_bc_hook"),
            (_CAVE_KUL_START, _slice_orig(orig_data, _CAVE_KUL_START, _CAVE_KUL_END), tx_od_cave,
             "overdrive_11: Master TX 0xA9 发送挂钩 (OD11=1 自动发送 0xFE)"),
            (_RF_TX_SEND_BL, cm0_flash.t_bl(_RF_TX_SEND_BL, _RF_SEND_HW),
             cm0_flash.t_bl(_RF_TX_SEND_BL, tx_od_va),
             "overdrive_11: 0x0800A594 发送入口挂接 rf_tx_od11_hook"),
            (_MD_SLASH, _ORIG_MD_SLASH, md_slash_new,
             "overdrive_11: M_disp 全模式 1.1 状态无 '/' 净显 1.1"),
        ])
        if u1024:
            patches.append((
                _MD_EV_MID_SAFE, _ORIG_MD_EV_TAIL, _build_md11_inline(),
                "overdrive_11: md_ev 死区落位全槽 md_11_fn",
            ))

    patches.append(hss_speedlite.compact_display(DEVICE["id"], _MD_BASE_END))
    if u1024:
        hss_speedlite.compact(DEVICE["id"], patches)
    return patches


# ---------------------------------------------------------------------------
# Unicorn 真机实测（恢复 bL + 版本 U9.1 + 独立 C.Fn Ey/OP + 光控屏蔽 + 16 组 + 全模式 1/1024 & 1.1/1）
# ---------------------------------------------------------------------------
def _verify_bl_restored(patched: bytes, orig_data: bytes | None) -> list[tuple[bool, str]]:
    """Unicorn 实测原版背光任务 0x08003794：bL=0(10s)/1(OFF)/2(ON) 100% 恢复原版行为。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2  # type: ignore

    def _run_bl(img: bytes, bl_val: int) -> list[tuple[int, int, int]]:
        calls: list[tuple[int, int, int]] = []

        def _gpio_write(uc):
            calls.append((
                uc.reg_read(UC_ARM_REG_R0),
                uc.reg_read(UC_ARM_REG_R1),
                uc.reg_read(UC_ARM_REG_R2),
            ))

        cm0_flash.run_uc_call(
            img,
            0x08003794,
            ram_init={_BL_FLAG_ADDR: bytes([bl_val]), 0x200001DC: b"\x01"},
            stubs={0x08006E7A: _gpio_write},
        )
        return calls

    p_10 = _run_bl(patched, 0)
    p_off = _run_bl(patched, 1)
    p_on = _run_bl(patched, 2)
    # bL=2(ON) 写 HIGH(1), bL=1(OFF) 写 LOW(0) 两次, bL=0(10s, wake=1) 写 HIGH(1)
    ok = (p_on != p_off) and any(c[2] == 1 for c in p_on) and all(c[2] == 0 for c in p_off)
    if orig_data is not None:
        ok = ok and (p_10 == _run_bl(orig_data, 0)) and (p_off == _run_bl(orig_data, 1)) and (p_on == _run_bl(orig_data, 2))
    return [(ok, f"Unicorn 原版 bL 背光 100% 恢复 (0x08003794): bL=0/1/2 与原版完全一致 (ON={len(p_on)}, OFF={len(p_off)})")]


def _render_golden_digits(img: bytes, ops: list[tuple[int, int, int]]) -> bytes:
    """用原版 digit_draw/seg_set 计算黄金 HT1621B 显存对照。"""
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP  # type: ignore

    mu = cm0_flash.create_uc(img)
    mu.mem_write(_SEG_BUF_ADDR, b"\x00" * 16)
    for fn, r0, r1 in ops:
        mu.reg_write(UC_ARM_REG_SP, cm0_flash.UC_STACK)
        mu.reg_write(UC_ARM_REG_LR, cm0_flash.UC_SENTINEL | 1)
        mu.reg_write(UC_ARM_REG_R0, r0)
        mu.reg_write(UC_ARM_REG_R1, r1)
        mu.emu_start(fn | 1, cm0_flash.UC_SENTINEL, count=5000)
    return bytes(mu.mem_read(_SEG_BUF_ADDR, 16))


def _verify_options(patched: bytes, orig_data: bytes | None, opts: dict) -> list[tuple[bool, str]]:
    """Unicorn 端到端真机实测 TT350P 全部核心与可选增强。"""
    from unicorn.arm_const import (  # type: ignore
        UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
    )

    norm = normalize_options(DEVICE, opts)
    u1024 = bool(norm.get("unlock_1024", True))
    ui = bool(norm.get("ui_redesign", True))
    od11 = bool(norm.get("overdrive_11", True))
    ar_on = bool(norm.get("anti_replay", True))
    max_idx = 30 if u1024 else 21
    max_ui = 0x3C if u1024 else 0x2A
    results: list[tuple[bool, str]] = []

    # 1. 版本号 U9.1 实测（0x080094C2..0x080094EA）
    mu_ver = cm0_flash.run_uc_call(
        patched,
        0x080094C2,
        ram_init={_SEG_BUF_ADDR: b"\x00" * 16},
        stop_addr=0x080094EA,
    )
    seg_ver = bytes(mu_ver.mem_read(_SEG_BUF_ADDR, 16))
    golden_u91 = _render_golden_digits(patched, [
        (_DIGIT_DRAW_ADDR, 0x13, 0x13),
        (_SEG_SET_ADDR, 0, 0x15),
        (_SEG_SET_ADDR, 0, 0x11),
        (_DIGIT_DRAW_ADDR, 9, 0x11),
        (_DIGIT_DRAW_ADDR, 1, 0x0F),
    ])
    results.append((
        seg_ver == golden_u91,
        f"Unicorn 版本号显示 U9.1 (0x080094C2): seg_buf 与黄金对照 100% 吻合 ({seg_ver[7:11].hex()})",
    ))

    # 2. C.Fn 7 项菜单循环 (0..6) + 全 7 项 (St/AF/bL/Id/Ey[OF/On/Ar]/OP) 显存绘制 + 编辑闪烁 + OP=On 立即清 S1/S2
    def _run_cfn_disp(img: bytes, item: int, val: int, edit: int = 0, blink: int = 1) -> bytes:
        s = bytearray([0, 0, 0, 25, 0, 0, 0])
        if 0 <= item < 7:
            s[item] = val
        ram = {
            _SEG_BUF_ADDR: b"\x00" * 16,
            0x2000014C: bytes([item]),
            0x2000014B: bytes([edit]),
            0x20000118: bytes([0, blink]),
            _SETTINGS_BASE: bytes(s),
        }
        mu = cm0_flash.run_uc_call(img, _CFN_DISP_ENTRY, ram_init=ram)
        return bytes(mu.mem_read(_SEG_BUF_ADDR, 16))

    cfn_base_ops = [(_SEG_SET_ADDR, 1, 8), (_SEG_SET_ADDR, 0, 0x0F)]
    seg_ey_of = _run_cfn_disp(patched, 4, 0)
    seg_ey_on = _run_cfn_disp(patched, 4, 1)
    seg_ey_ar = _run_cfn_disp(patched, 4, 2)
    seg_ey_blk = _run_cfn_disp(patched, 4, 1, edit=1, blink=0)
    seg_op_of = _run_cfn_disp(patched, 5, 0)
    seg_op_on = _run_cfn_disp(patched, 5, 1)
    gold_ey_of = _render_golden_digits(patched, cfn_base_ops + [
        (_DIGIT_DRAW_ADDR, 0x0E, 0x11), (_DIGIT_DRAW_ADDR, 0x17, 0x0F),
        (_DIGIT_DRAW_ADDR, 0x00, 0x0D), (_DIGIT_DRAW_ADDR, 0x0F, 0x0B),
    ])
    gold_ey_on = _render_golden_digits(patched, cfn_base_ops + [
        (_DIGIT_DRAW_ADDR, 0x0E, 0x11), (_DIGIT_DRAW_ADDR, 0x17, 0x0F),
        (_DIGIT_DRAW_ADDR, 0x00, 0x0D), (_DIGIT_DRAW_ADDR, 0x1A, 0x0B),
    ])
    gold_ey_ar = _render_golden_digits(patched, cfn_base_ops + [
        (_DIGIT_DRAW_ADDR, 0x0E, 0x11), (_DIGIT_DRAW_ADDR, 0x17, 0x0F),
        (_DIGIT_DRAW_ADDR, 0x0A, 0x0D), (_DIGIT_DRAW_ADDR, 0x1F, 0x0B),
    ])
    gold_ey_blk = _render_golden_digits(patched, cfn_base_ops + [
        (_DIGIT_DRAW_ADDR, 0x0E, 0x11), (_DIGIT_DRAW_ADDR, 0x17, 0x0F),
    ])
    gold_op_of = _render_golden_digits(patched, cfn_base_ops + [
        (_DIGIT_DRAW_ADDR, 0x00, 0x11), (_DIGIT_DRAW_ADDR, 0x1D, 0x0F),
        (_DIGIT_DRAW_ADDR, 0x00, 0x0D), (_DIGIT_DRAW_ADDR, 0x0F, 0x0B),
    ])
    gold_op_on = _render_golden_digits(patched, cfn_base_ops + [
        (_DIGIT_DRAW_ADDR, 0x00, 0x11), (_DIGIT_DRAW_ADDR, 0x1D, 0x0F),
        (_DIGIT_DRAW_ADDR, 0x00, 0x0D), (_DIGIT_DRAW_ADDR, 0x1A, 0x0B),
    ])
    # 菜单项回绕 (0 -DEC-> 6, 6 -INC-> 0) & 编辑 OP=On 自动清 S1/S2
    ui_base = 0x20000134
    mu_dec0 = cm0_flash.run_uc_call(
        patched, 0x08004690,
        ram_init={ui_base + 0x16: b"\x01\x00\x00"},
        stubs={0x08003800: lambda uc: None, 0x0800BF38: lambda uc: None},
    )
    mu_inc6 = cm0_flash.run_uc_call(
        patched, 0x08008B3C,
        ram_init={ui_base + 0x16: b"\x01\x00\x06"},
        stubs={0x08003800: lambda uc: None, 0x0800BF38: lambda uc: None},
    )
    mu_op_on = cm0_flash.run_uc_call(
        patched, 0x08008B3C,
        ram_init={ui_base + 0x16: b"\x01\x01\x05", _OP_FLAG_ADDR: b"\x00", _S1S2_ADDR: b"\x02"},
        stubs={0x08003800: lambda uc: None, 0x0800BF38: lambda uc: None},
    )
    for enabled in (0, 1):
        last = 0x1A if enabled else 0x0F
        reference = _render_golden_digits(patched, cfn_base_ops + [
            (_DIGIT_DRAW_ADDR, 0x14, 0x11), (_DIGIT_DRAW_ADDR, 0x1C, 0x0F),
            (_DIGIT_DRAW_ADDR, 0, 0x0D), (_DIGIT_DRAW_ADDR, last, 0x0B)])
        results.append((_run_cfn_disp(patched, 6, enabled) == reference,
                        f"C.Fn SH: {enabled} (OF 单拍 / On 群拍)"))
    cfn_ok = (
        seg_ey_of == gold_ey_of and seg_ey_on == gold_ey_on and seg_ey_blk == gold_ey_blk
        and (not ar_on or (seg_ey_ar == gold_ey_ar and seg_ey_ar != seg_ey_on and seg_ey_ar != seg_ey_of))
        and seg_op_of == gold_op_of and seg_op_on == gold_op_on
        and mu_dec0.mem_read(ui_base + 0x18, 1)[0] == 6
        and mu_inc6.mem_read(ui_base + 0x18, 1)[0] == 0
        and mu_op_on.mem_read(_OP_FLAG_ADDR, 1)[0] == 1
        and mu_op_on.mem_read(_S1S2_ADDR, 1)[0] == 0
    )
    oem_cfn_ok = True
    if orig_data is not None:
        # 逐项逐状态验证重构后的 0x08003A34+Cave E 与原版 St/AF/bL/Id(含编辑闪烁) 100% 逐位一致!
        for it, vals in [(0, (0, 1)), (1, (0, 1)), (2, (0, 1, 2)), (3, (0, 1, 25, 99))]:
            for v in vals:
                if _run_cfn_disp(patched, it, v) != _run_cfn_disp(orig_data, it, v):
                    oem_cfn_ok = False
            if _run_cfn_disp(patched, it, vals[0], edit=1, blink=0) != _run_cfn_disp(orig_data, it, vals[0], edit=1, blink=0):
                oem_cfn_ok = False
        cfn_ok = cfn_ok and oem_cfn_ok
    results.append((
        cfn_ok,
        f"Unicorn C.Fn 7 项 (St/AF/bL/Id原版一致={oem_cfn_ok}): Ey OF/On{'/Ar' if ar_on else ''}/闪烁 & OP OF/On 显存吻合, 回绕 0<->6, OP=On 清 S1/S2: ok={cfn_ok}",
    ))

    # 3. 光控屏蔽开关 (OP) 实测：OP=OF 保持 0->1->2->0；OP=On 彻底屏蔽 S1/S2
    def _press_s1s2(op_val: int, cur_s1s2: int) -> int:
        mu = cm0_flash.run_uc_call(
            patched, _S1S2_BTN_ENTRY,
            ram_init={
                ui_base + 0x0A: b"\x01",        # M mode
                ui_base + 0x16: b"\x00",        # not C.Fn
                ui_base + 0x10: b"\x00",        # focus=0
                _WMODE_ADDR: b"\x00",           # On-Camera
                _S1S2_ADDR: bytes([cur_s1s2]),
                _OP_FLAG_ADDR: bytes([op_val]),
            },
        )
        return mu.mem_read(_S1S2_ADDR, 1)[0]

    seq_off = [_press_s1s2(0, s) for s in (0, 1, 2)]
    seq_on = [_press_s1s2(1, s) for s in (0, 1, 2)]
    op_ok = (seq_off == [1, 2, 0]) and (seq_on == [0, 0, 0])
    results.append((
        op_ok,
        f"Unicorn 光控屏蔽 C.Fn OP (0x0800BEF8): OP=OF 循环 {seq_off} (原版), OP=On 屏蔽 {seq_on}",
    ))

    # 4. 2.4G Slave RX 16 组 (A..F, 0..9, ALL=0x50)：按键循环 + 17 项段码渲染 + RF 匹配 + Flash 持久化
    # 4a. 16 次按键循环 (A->B->...->9->A)，且 Master TX 保持 0->1->2->3->0
    grp_seq = []
    cur_ext = 0
    grp_slot_ok = True
    for _ in range(16):
        mu_g = cm0_flash.run_uc_call(
            patched, _GRP_BTN_ENTRY,
            ram_init={ui_base + 0x16: b"\x00", ui_base + 0x10: b"\x00", _WMODE_ADDR: b"\x04",
                      _CUR_GRP_ADDR: b"\x01", _EXT_GRP_ADDR: bytes([cur_ext])},
        )
        cur_ext = mu_g.mem_read(_EXT_GRP_ADDR, 1)[0]
        grp_seq.append(cur_ext)
        if mu_g.mem_read(_CUR_GRP_ADDR, 1)[0] != 1:
            grp_slot_ok = False
    m_seq = []
    cur_m = 0
    for _ in range(4):
        mu_m = cm0_flash.run_uc_call(
            patched, _GRP_BTN_ENTRY,
            ram_init={ui_base + 0x16: b"\x00", ui_base + 0x10: b"\x00", _WMODE_ADDR: b"\x03",
                      _CUR_GRP_ADDR: bytes([cur_m])},
        )
        cur_m = mu_m.mem_read(_CUR_GRP_ADDR, 1)[0]
        m_seq.append(cur_m)
    btn16_ok = (grp_seq == list(range(1, 16)) + [0]) and grp_slot_ok and (m_seq == [1, 2, 3, 0])

    # 4b. 17 项组别段码显存（M, A..F, 0..9），且 M/A/B/C 与原版逐字节一致
    disp16_masks = []
    oem_grp_ok = True
    for idx in range(17):
        wmode = 3 if idx == 0 else 4
        cgrp = 0 if idx == 0 else 1
        egrp = 0 if idx == 0 else (idx - 1)
        mu_d = cm0_flash.run_uc_call(
            patched, _CAVE_G1_START,
            regs={UC_ARM_REG_R4: _WMODE_ADDR},
            ram_init={_SEG_BUF_ADDR: b"\x00" * 16, _WMODE_ADDR: bytes([wmode]),
                      _CUR_GRP_ADDR: bytes([cgrp]), _EXT_GRP_ADDR: bytes([egrp])},
            stop_addr=_CAVE_G2_END,
        )
        sb = bytes(mu_d.mem_read(_SEG_BUF_ADDR, 2))
        mask = sb[0] | (sb[1] << 8)
        disp16_masks.append(mask)
        if orig_data is not None and idx <= 3:
            mu_o = cm0_flash.run_uc_call(
                orig_data, _CAVE_G1_START,
                ram_init={_SEG_BUF_ADDR: b"\x00" * 16, _CUR_GRP_ADDR: bytes([idx])},
                stop_addr=_CAVE_G2_END,
            )
            if bytes(mu_o.mem_read(_SEG_BUF_ADDR, 2)) != sb:
                oem_grp_ok = False
    disp16_ok = (tuple(disp16_masks) == _GRP_SEG_MASKS) and oem_grp_ok

    # 4c. RF 0xA9 16 组匹配 (A=0x0A, F=0x0F, 0=0x00, 9=0x09, ALL=0x50 & 拒收误组)
    rf16_ok = True
    for egrp, good_wire, bad_wire in [(0, 0x0A, 0x0B), (5, 0x0F, 0x0A), (6, 0x00, 0x01), (15, 0x09, 0x0F)]:
        for wire, want_hit in [(good_wire, True), (0x50, True), (bad_wire, False)]:
            mu_r = cm0_flash.run_uc_call(
                patched, _RF_A9_ENTRY,
                regs={UC_ARM_REG_R0: wire, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0x14},
                ram_init={_SLAVE_GRP_ADDR: b"\x01", _EXT_GRP_ADDR: bytes([egrp]),
                          _UI_MP_ADDR + 1: b"\x2A", _MODE_ADDR: b"\x01", _RF_FLAG_ADDR: b"\x00"},
            )
            got_ui = mu_r.mem_read(_UI_MP_ADDR + 1, 1)[0]
            if want_hit and got_ui != 0x0C:
                rf16_ok = False
            if (not want_hit) and got_ui != 0x2A:
                rf16_ok = False

    # 4d. Flash Save/Load 往返 + Factory Reset 清零 EXT_GRP/OD11/settings[0..5]
    results.append(shoot_compact.verify("tt350p", patched, _SETTINGS_BASE, 6))
    save_buf = 0x20000510
    roundtrip = True
    for raw in (0, 1, 2, 16, 17, 32, 33, 39, 48, 49, 255):
        cpu = cm0_flash.run_uc_call(
            patched, _FLASH_LOAD_HOOK, ram_init={_FLASH_BUF_EXT_BYTE: bytes([raw]), _CUR_GRP_ADDR: b"\x01"},
            stubs={_FLASH_LOAD_NEXT_FN: lambda uc: None}, stop_addr=_FLASH_LOAD_HOOK + 4)
        is_all = 33 <= raw <= 48
        want = raw - 33 if is_all else raw - 1 if 1 <= raw <= 16 else 0
        roundtrip &= cpu.mem_read(_SETTINGS_BASE + 6, 1)[0] == int(is_all)
        roundtrip &= cpu.mem_read(_EXT_GRP_ADDR, 1)[0] == want
    for slot in (0, 5, 15):
        cpu = cm0_flash.run_uc_call(
            patched, _FLASH_SAVE_CALL1, regs={UC_ARM_REG_R0: save_buf},
            ram_init={_SETTINGS_BASE + 6: b"\x01", _EXT_GRP_ADDR: bytes([slot])},
            stop_addr=_FLASH_SAVE_CALL1 + 4)
        roundtrip &= cpu.mem_read(save_buf + 15, 1)[0] == slot + 33
    results.append((roundtrip, "SH and group persistence, legacy and invalid records"))
    mu_sv = cm0_flash.run_uc_call(
        patched, _FLASH_SAVE_CALL1,
        regs={UC_ARM_REG_R0: save_buf},
        ram_init={_EXT_GRP_ADDR: bytes([15]), _SETTINGS_BASE: bytes([0, 0, 2, 77, 1, 1])},
        stop_addr=_FLASH_SAVE_CALL1 + 4,
    )
    saved_bytes = bytes(mu_sv.mem_read(save_buf, 0x34))
    mu_ld = cm0_flash.run_uc_call(
        patched, _FLASH_LOAD_HOOK,
        ram_init={_FLASH_BUF_EXT_BYTE: bytes([saved_bytes[0x0F]]), _WMODE_ADDR: b"\x04",
                  _CUR_GRP_ADDR: b"\x03", _EXT_RAM_ADDR: b"\x01\x01\x01\x01\x1e\x00"},
        stubs={_FLASH_LOAD_NEXT_FN: lambda uc: None},
        stop_addr=_FLASH_LOAD_HOOK + 4,
    )
    mu_fr = cm0_flash.run_uc_call(
        patched, _FACTORY_RST_ENTRY,
        ram_init={_SETTINGS_BASE: b"\x01\x01\x02\x33\x01\x01", _S1S2_ADDR: b"\x02",
                  _EXT_RAM_ADDR: b"\x01\x01\x01\x01\x1e\x0f"},
    )
    fl16_ok = (
        saved_bytes[0x0F] == 16
        and saved_bytes[0x32] == 1 and saved_bytes[0x33] == 1
        and mu_ld.mem_read(_EXT_GRP_ADDR, 1)[0] == 15
        and mu_ld.mem_read(_CUR_GRP_ADDR, 1)[0] == 1
        and bytes(mu_ld.mem_read(_EXT_RAM_ADDR, 4)) == b"\x00\x00\x00\x00"
        and bytes(mu_fr.mem_read(_SETTINGS_BASE, 6)) == b"\x00" * 6
        and bytes(mu_fr.mem_read(_EXT_RAM_ADDR, 6)) == b"\x00\x00\x00\x00\x09\x00"
    )
    results.append((
        btn16_ok and disp16_ok and rf16_ok and fl16_ok,
        f"Unicorn 16 组 (A..F,0..9,ALL=0x50): 按键循环={btn16_ok}, 17段码(M/A/B/C原版一致)={disp16_ok}, "
        f"RF匹配={rf16_ok}, Flash/Reset={fl16_ok}",
    ))

    # 5. HT1621B ui_redesign 徽章实测（监测独立 Ey=0x200004A0，不误读 bL=0x2000049E）
    def _run_ht_flush(key_val: int, bl_val: int = 2) -> tuple[bool, int, tuple[int, int, int]]:
        captured: list[tuple[int, int, int, int]] = []

        def _on_ht_wr(uc):
            sb = bytes(uc.mem_read(_SEG_BUF_ADDR, 16))
            captured.append((
                uc.reg_read(UC_ARM_REG_R0),
                uc.reg_read(UC_ARM_REG_R1),
                uc.reg_read(UC_ARM_REG_R2),
                sb[4],
            ))

        mu = cm0_flash.run_uc_call(
            patched, 0x080096EA,
            regs={UC_ARM_REG_R4: 0x12345678},
            ram_init={_KEY_FLAG_ADDR: bytes([key_val]), _BL_FLAG_ADDR: bytes([bl_val]), _SEG_BUF_ADDR: b"\x00" * 16},
            stubs={_HT_WR_ADDR: _on_ht_wr},
            stop_addr=0x080096F4,
        )
        r4_ok = (mu.reg_read(UC_ARM_REG_R4) == 0x12345678)
        if not captured:
            return False, -1, (-1, -1, -1)
        r0, r1, r2, s4 = captured[0]
        return r4_ok, s4, (r0, r1, r2)

    ok_on, s4_on, args_on = _run_ht_flush(1, bl_val=0)
    ok_ar, s4_ar, _ = _run_ht_flush(2, bl_val=0)
    ok_off, s4_off, _ = _run_ht_flush(0, bl_val=2)
    want_on = 0x40 if ui else 0x00
    ui_ok = ok_on and ok_ar and ok_off and (s4_on == want_on) and (s4_ar == want_on) and (s4_off == 0x00) and (args_on == (0, _SEG_BUF_ADDR, 0x10))
    results.append((
        ui_ok,
        f"Unicorn HT1621B ui_redesign (ui={ui}): Ey=1/2 seg[4]=0x{s4_on:02X}/0x{s4_ar:02X}(want 0x{want_on:02X}), "
        f"Ey=0/bL=2 seg[4]=0x{s4_off:02X}, args={args_on}",
    ))

    # 6. Reset 桩清零 OD11_FLAGS[0..3]、HW_EXT=30、EXT_GRP=0 验证
    rst_vec = struct.unpack_from("<I", patched, _VEC_RESET_ADDR - cm0_flash.BASE)[0]
    mu_rst = cm0_flash.run_uc_call(
        patched, rst_vec & ~1,
        ram_init={_EXT_RAM_ADDR: b"\x01\x01\x01\x01\x05\x0f"},
        stop_addr=_ORIG_RESET_ADDR & ~1,
    )
    ext_after = bytes(mu_rst.mem_read(_EXT_RAM_ADDR, 6))
    rst_ok = (ext_after == b"\x00\x00\x00\x00\x1e\x00") and ((mu_rst.reg_read(UC_ARM_REG_PC) & ~1) == (_ORIG_RESET_ADDR & ~1))
    results.append((
        rst_ok,
        f"Unicorn Reset 桩 (vec[1]=0x{rst_vec:08X}): 启动清零 OD11[0..3]=0, HW_EXT=30, EXT_GRP=0 ({ext_after.hex()})",
    ))

    if not (u1024 or od11):
        return results

    # 7. Helper22/Site1/Site4 全模式真实 IGBT 脉宽实测（机顶 M + S1/S2 + 2.4G Slave RX + Multi 免疫）
    def _run_site1(ui_val: int, od_flags: bytes = b"\x00\x00\x00\x00", mode: int = 1, wmode: int = 0, grp: int = 0) -> tuple[int, int]:
        ram = {
            _UI_MP_ADDR + grp: bytes([ui_val]),
            _HV_ADC_ADDR: struct.pack("<H", 500),
            _MODE_ADDR: bytes([mode]),
            _WMODE_ADDR: bytes([wmode]),
            _CUR_GRP_ADDR: bytes([grp]),
            _RF_FLAG_ADDR: bytes([0x0A if wmode == 4 else 0]),
            _EXT_RAM_ADDR: od_flags + b"\x00\x00",
        }
        mu = cm0_flash.run_uc_call(
            patched, 0x08005FF4,
            regs={UC_ARM_REG_R0: ui_val, UC_ARM_REG_R2: wmode, UC_ARM_REG_R5: _UI_MP_ADDR, UC_ARM_REG_R7: mode & 3},
            ram_init=ram,
            stop_addr=0x08006064,
        )
        return struct.unpack_from("<H", mu.mem_read(_PULSE_OUT_ADDR, 2))[0], mu.mem_read(_HW_MP_ADDR, 1)[0]

    def _run_site4(ui_val: int, od_flags: bytes = b"\x00\x00\x00\x00", mode: int = 1, wmode: int = 0, grp: int = 0) -> tuple[int, int]:
        ram = {
            _MODE_ADDR: bytes([mode]),
            _WMODE_ADDR: bytes([wmode]),
            _CUR_GRP_ADDR: bytes([grp]),
            _RF_FLAG_ADDR: b"\x00",
            _HV_ADC_ADDR: struct.pack("<H", 500),
            _EXT_RAM_ADDR: od_flags + b"\x00\x00",
        }
        if (mode & 3) == 2:
            ram[_MULTI_MP_ADDR + grp] = bytes([ui_val])
        else:
            ram[_UI_MP_ADDR + grp] = bytes([ui_val])
        mu = cm0_flash.run_uc_call(patched, 0x0800CDD0, ram_init=ram, stop_addr=0x0800CE70)
        return struct.unpack_from("<H", mu.mem_read(_PULSE_OUT_ADDR, 2))[0], mu.mem_read(_HW_MP_ADDR, 1)[0]

    pulses_s1: list[int] = []
    hw_ok = True
    start_full = 0 if u1024 else 9
    for idx in range(start_full, 31):
        ui_v = (30 - idx) * 2
        p1, hw1 = _run_site1(ui_v)
        p4, hw4 = _run_site4(ui_v)
        p4_rx, hw4_rx = _run_site4(ui_v, wmode=4, grp=1)
        want_us = _MTBL31_US[idx]
        want_hw = max(0, idx - 9)
        if p1 != want_us or p4 != want_us or p4_rx != want_us or hw1 != want_hw or hw4 != want_hw or hw4_rx != want_hw:
            hw_ok = False
        pulses_s1.append(p1)
    mono_ok = all(pulses_s1[i] < pulses_s1[i + 1] for i in range(len(pulses_s1) - 1))
    od_ok = True
    p1_loc = p4_loc = p1_rx = p4_rx = p4_multi = 0
    if od11:
        p1_std, _ = _run_site1(0, b"\x00\x00\x00\x00", wmode=0, grp=0)
        p1_loc, _ = _run_site1(0, b"\x01\x00\x00\x00", wmode=0, grp=0)
        p4_loc, _ = _run_site4(0, b"\x01\x00\x00\x00", wmode=0, grp=0)
        p1_rx_std, _ = _run_site1(0, b"\x01\x00\x00\x00", wmode=4, grp=1)
        p1_rx, _ = _run_site1(0, b"\x00\x01\x00\x00", wmode=4, grp=1)
        p4_rx, _ = _run_site4(0, b"\x00\x01\x00\x00", wmode=4, grp=1)
        p1_half, _ = _run_site1(2, b"\x01\x01\x00\x00", wmode=4, grp=1)
        p4_multi, _ = _run_site4(0, b"\x01\x01\x00\x00", mode=2, wmode=0, grp=0)
        od_ok = (
            p1_std == 3000 and p1_loc == _PULSE_OD11_US and p4_loc == _PULSE_OD11_US
            and p1_rx_std == 3000 and p1_rx == _PULSE_OD11_US and p4_rx == _PULSE_OD11_US
            and p1_half == 1116 and p4_multi == 3000
        )
    results.append((
        hw_ok and mono_ok and od_ok,
        f"Unicorn 全模式起辉 Site1/Site4 ({len(pulses_s1)} 档 {pulses_s1[0]}..{pulses_s1[-1]}us): "
        f"机顶1.1={p1_loc}/{p4_loc}us, SlaveRX1.1={p1_rx}/{p4_rx}us, Multi免疫={p4_multi}us",
    ))

    # 8. HSS (Site 2/5) 与热保护 (Site 3) 越界钳位实测
    hss_ok = True
    for ui_v in range(0, max_ui + 1, 2):
        want_hw = max(0, 21 - ui_v // 2)
        want_pair = struct.unpack_from("<H", patched, 0x0800E2AC + want_hw * 2 - cm0_flash.BASE)[0]
        if u1024 and ui_v > 24:
            want_pair = 0x2814 - (ui_v // 2 - 11) // 2
        for entry, stop in [(0x0800624A, 0x08006266), (0x0800CF16, 0x0800CF32)]:
            mu = cm0_flash.run_uc_call(
                patched, entry,
                regs={UC_ARM_REG_R0: _UI_MP_ADDR if entry == 0x0800624A else 0, UC_ARM_REG_R1: _UI_MP_ADDR},
                ram_init={_UI_MP_ADDR: bytes([ui_v]), _EXT_RAM_ADDR: b"\x01\x01\x00\x00\x00\x00"},
                stop_addr=stop,
            )
            if mu.mem_read(_HW_MP_ADDR, 1)[0] != want_hw or (mu.reg_read(UC_ARM_REG_R0) & 0xFFFF) != want_pair:
                hss_ok = False
        mu_th = cm0_flash.run_uc_call(
            patched, 0x0800881E,
            regs={UC_ARM_REG_R2: _UI_MP_ADDR},
            ram_init={_UI_MP_ADDR: bytes([ui_v])},
            stop_addr=0x08008824,
        )
        if mu_th.mem_read(_HW_MP_ADDR, 1)[0] != want_hw:
            hss_ok = False
    results.append((hss_ok, f"Unicorn HSS Site2/5 + Thermal Site3 全档 HSS 输出与独立热保护索引 0..21: ok={hss_ok}"))

    # 9. kd / ku 拨轮单步往返实测（机顶 slot0 + Slave RX slot1 + Master TX GrpA slot1 触发 prev_sent 失效）
    def _step_dial(is_ku: bool, is_master: bool, grp: int, cur_ui: int, cur_base: int, od_flag: int) -> tuple[int, int, int, int]:
        od_arr = bytearray(4)
        od_arr[grp] = od_flag
        ram = {
            _UI_MP_ADDR + grp: bytes([cur_ui]),
            _UI_BASE_ADDR + grp: bytes([cur_base]),
            _EXT_RAM_ADDR: bytes(od_arr) + b"\x1e\x00",
            _PREV_SENT_BASE + grp: b"\x00",
        }
        if is_ku:
            entry = _KU_M if is_master else _KU_L
            regs = {UC_ARM_REG_R4: ui_base, UC_ARM_REG_R5: _UI_MP_ADDR, UC_ARM_REG_R6: grp}
            stop = _KU_EXIT
        else:
            entry = _KD_M if is_master else _KD_L
            regs = {UC_ARM_REG_R4: ui_base, UC_ARM_REG_R7: _UI_MP_ADDR, UC_ARM_REG_R1: grp}
            stop = _KD_EXIT
        mu = cm0_flash.run_uc_call(patched, entry, regs=regs, ram_init=ram, stop_addr=stop)
        return (
            mu.mem_read(_UI_MP_ADDR + grp, 1)[0],
            mu.mem_read(_UI_BASE_ADDR + grp, 1)[0],
            mu.mem_read(_EXT_RAM_ADDR + grp, 1)[0],
            mu.mem_read(_PREV_SENT_BASE + grp, 1)[0],
        )

    dial_ok = True
    for is_m, grp in [(False, 0), (False, 1), (True, 1)]:
        # 1/2+0.7 -> 1/1 -> 1.1 -> 1/1 -> 1/2+0.7 (绝不跳过 1/1)
        u, _, o, _ = _step_dial(True, is_m, grp, 2, 6, 0)
        dial_ok = dial_ok and (u == 0 and o == 0)
        u, _, o, prev = _step_dial(True, is_m, grp, 0, 0, 0)
        dial_ok = dial_ok and (u == 0 and o == (1 if od11 else 0))
        if od11 and grp != 0:
            dial_ok = dial_ok and (prev == 0xFE)
        if od11:
            u2, _, o2, _ = _step_dial(True, is_m, grp, 0, 0, 1)
            dial_ok = dial_ok and (u2 == 0 and o2 == 1)
            u, _, o, prev2 = _step_dial(False, is_m, grp, 0, 0, 1)
            dial_ok = dial_ok and (u == 0 and o == 0)
            if grp != 0:
                dial_ok = dial_ok and (prev2 == 0xFE)
        u, _, o, _ = _step_dial(False, is_m, grp, 0, 0, 0)
        dial_ok = dial_ok and (u == 2 and o == 0)
        m_u, m_b, _, _ = _step_dial(False, is_m, grp, max_ui, 0x2A, 0)
        dial_ok = dial_ok and (m_u == max_ui and m_b <= 0x2A)
    f_u, f_b, _, _ = _step_dial(True, True, 1, 0xFF, 0x2A, 0)
    dial_ok = dial_ok and (f_u == max_ui and f_b <= 0x2A)
    results.append((
        dial_ok,
        f"Unicorn 全模式 kd/ku 拨轮 (机顶/SlaveRX/MasterTX 1/2+0.7<->1/1<->1.1 不跳档, min=0x{max_ui:02X}): ok={dial_ok}",
    ))

    # 10. M_disp HT1621B 全显存实测（机顶 M + Slave RX + Master TX 全支持 1.1 与 1/128 -0.3..-3.0）
    def _run_mdisp(img: bytes, ui_val: int, base_val: int, od_flag: int, wmode: int = 0, grp: int = 0, hss: bool = False) -> bytes:
        od_arr = bytearray(4)
        od_arr[grp] = od_flag
        mu = cm0_flash.run_uc_call(
            img, _MDISP_ENTRY,
            ram_init={
                _SEG_BUF_ADDR: b"\x00" * 16,
                0x20000144: b"\x00",
                _CUR_GRP_ADDR: bytes([grp]),
                _WMODE_ADDR: bytes([wmode]),
                _UI_MP_ADDR + grp: bytes([ui_val]),
                _UI_BASE_ADDR + grp: bytes([base_val]),
                _MODE_ADDR: bytes([0x11 if hss else 1]),
                _EXT_RAM_ADDR: bytes(od_arr) + b"\x1e\x00",
            },
        )
        if mu.mem_read(_UI_MP_ADDR + grp, 1)[0] != ui_val:
            return b""
        return bytes(mu.mem_read(_SEG_BUF_ADDR, 16))

    disp_ok = True
    for wm, g in ((0, 0), (4, 1)):
        disp_ok &= _run_mdisp(patched, max_ui, 0x2A, 0, wm, g, True) == _run_mdisp(patched, max_ui, 0x2A, 0, wm, g) != b""
    seg_1_1 = _run_mdisp(patched, 0, 0, 0, wmode=0, grp=0)
    if orig_data is not None:
        disp_ok = disp_ok and (seg_1_1 == _run_mdisp(orig_data, 0, 0, 0, wmode=0, grp=0))
        disp_ok = disp_ok and (_run_mdisp(patched, 0x2A, 0x2A, 0, wmode=4, grp=1) == _run_mdisp(orig_data, 0x2A, 0x2A, 0, wmode=4, grp=1))
    if od11:
        golden_11 = _render_golden_digits(patched, [
            (_DIGIT_DRAW_ADDR, 1, 0x11), (_SEG_SET_ADDR, 0, 0x11), (_DIGIT_DRAW_ADDR, 1, 0x0F),
        ])
        for wm, g in [(0, 0), (4, 1), (3, 1)]:
            seg_od = _run_mdisp(patched, 0, 0, 1, wmode=wm, grp=g)
            disp_ok = disp_ok and (seg_od == golden_11) and (seg_od != seg_1_1)
    if u1024:
        for wm, g in [(0, 0), (4, 1), (3, 1)]:
            segs_low = [_run_mdisp(patched, u, 0x2A, 0, wmode=wm, grp=g) for u in (0x2A, 0x2C, 0x30, 0x36, 0x3C)]
            disp_ok = disp_ok and (len(set(segs_low)) == 5)
    results.append((
        disp_ok,
        f"Unicorn M_disp 全模式 HT1621B 显存 (机顶/SlaveRX/MasterTX 1.1 黄金比对 & 1/128..1/1024): ok={disp_ok}",
    ))

    # 11. RF_Tx/RF_Rx 往返 + RF 0xA9 接收 0x64/0x00/0xFE + Master TX 发射 0x64/0x00/0xFE
    rf_ok = True
    for idx in range(max_idx + 1):
        ui_v = idx * 2
        tx_b = cm0_flash.run_uc_call(patched, _TX_START, regs={UC_ARM_REG_R0: ui_v}).reg_read(UC_ARM_REG_R0)
        rx_u = cm0_flash.run_uc_call(patched, _RX_START, regs={UC_ARM_REG_R0: tx_b}).reg_read(UC_ARM_REG_R0)
        if rx_u != ui_v:
            rf_ok = False
    rf_ok = rf_ok and (
        cm0_flash.run_uc_call(patched, _TX_START, regs={UC_ARM_REG_R0: 0xFF}).reg_read(UC_ARM_REG_R0) == 0xFF
        and cm0_flash.run_uc_call(patched, _RX_START, regs={UC_ARM_REG_R0: 0xFF}).reg_read(UC_ARM_REG_R0) == 0xFF
    )
    if od11:
        # Slave RX 接收 0xFE -> ui_mp[1]=0, OD11[1]=1；再收 0x64(or 0x14) -> 清 OD11[1]=0
        mu_fe = cm0_flash.run_uc_call(
            patched, _RF_A9_ENTRY,
            regs={UC_ARM_REG_R0: 0x0A, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0xFE},
            ram_init={_SLAVE_GRP_ADDR: b"\x01", _EXT_GRP_ADDR: b"\x00", _UI_MP_ADDR + 1: b"\x2A",
                      _EXT_RAM_ADDR: b"\x00\x00\x00\x00\x1e\x00", _MODE_ADDR: b"\x01", _RF_FLAG_ADDR: b"\x00"},
        )
        mu_clr = cm0_flash.run_uc_call(
            patched, _RF_A9_ENTRY,
            regs={UC_ARM_REG_R0: 0x0A, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0x64 if u1024 else 0x14},
            ram_init={_SLAVE_GRP_ADDR: b"\x01", _EXT_GRP_ADDR: b"\x00", _UI_MP_ADDR + 1: b"\x00",
                      _EXT_RAM_ADDR: b"\x00\x01\x00\x00\x1e\x00", _MODE_ADDR: b"\x01", _RF_FLAG_ADDR: b"\x00"},
        )
        rf_ok = rf_ok and (
            mu_fe.mem_read(_UI_MP_ADDR + 1, 1)[0] == 0
            and mu_fe.mem_read(_EXT_RAM_ADDR + 1, 1)[0] == 1
            and mu_clr.mem_read(_UI_MP_ADDR + 1, 1)[0] == (0x3C if u1024 else 0x0C)
            and mu_clr.mem_read(_EXT_RAM_ADDR + 1, 1)[0] == 0
        )
        # Master TX 0x0800A594(grp=0->A, cmd=0xBC, val=0): OD11[1]=1 发 0xFE, OD11[1]=0 发 0x00
        tx_pkts: list[bytes] = []

        def _cap_tx(uc):
            tx_pkts.append(bytes(uc.mem_read(_RF_TX_BUF_ADDR, 4)))

        for od_v in (1, 0):
            cm0_flash.run_uc_call(
                patched, _RF_TX_PKT_ENTRY,
                regs={UC_ARM_REG_R0: 0, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0x00},
                ram_init={_EXT_RAM_ADDR: bytes([0, od_v, 0, 0, 30, 0])},
                stubs={_RF_SEND_HW: _cap_tx},
            )
        rf_ok = rf_ok and (len(tx_pkts) == 2 and tx_pkts[0] == b"\xa9\x0a\xbc\xfe" and tx_pkts[1] == b"\xa9\x0a\xbc\x00")
    results.append((
        rf_ok,
        f"Unicorn RF 全协议校验 (TX/RX 0..0x{max_ui:02X}, Slave RX 0xFE/清零, Master TX 0xFE/0x00): ok={rf_ok}",
    ))

    # 12. EEPROM_Load 校验
    ee_cases = [(0, max_ui, max_ui, 0x2A), (1, 0x2A, 0x2A, 0x2A), (2, 0x03, 0x2A, 0x2A), (3, 0x42, 0x2A, 0x2A)]
    ee_ok = True
    got_vals = []
    for grp, raw_v, want_u, want_b in ee_cases:
        mu_ee = cm0_flash.run_uc_call(
            patched, 0x0800A98C,
            regs={UC_ARM_REG_R4: grp, UC_ARM_REG_R5: 0x2000021C, UC_ARM_REG_R6: 0},
            ram_init={_UI_MP_ADDR + grp: bytes([raw_v]), _UI_BASE_ADDR + grp: b"\x00"},
            stop_addr=_EE_NEXT,
        )
        gu = mu_ee.mem_read(_UI_MP_ADDR + grp, 1)[0]
        gb = mu_ee.mem_read(_UI_BASE_ADDR + grp, 1)[0]
        inv_ok = (
            mu_ee.reg_read(UC_ARM_REG_R0) == 0x2A
            and mu_ee.reg_read(UC_ARM_REG_R1) == _UI_MP_ADDR
            and mu_ee.reg_read(UC_ARM_REG_R2) == _UI_BASE_ADDR
            and mu_ee.reg_read(UC_ARM_REG_R4) == grp
            and mu_ee.reg_read(UC_ARM_REG_R6) == 0
        )
        got_vals.append(gu)
        if gu != want_u or gb != want_b or not inv_ok:
            ee_ok = False
    results.append((
        ee_ok,
        f"Unicorn EEPROM_Load 校验 (max=0x{max_ui:02X}, 非法退回 0x2A): ({bytes(got_vals).hex()}) ok={ee_ok}",
    ))

    # 13. 原版品牌 TTL 协议升级（Pentax FEC 丢弃根治 + Slave RX 0xE0..0xE5 + Master TX 0xE0/0xE5/0xB9）
    ref_orig = orig_data
    if ref_orig is None:
        tmp = bytearray(patched)
        for va, before, _after, _desc in native_ttl_mod.build_native_ttl_patches("tt350p", {"native_ttl": True}):
            off = va - cm0_flash.BASE
            tmp[off:off + len(before)] = before
        ref_orig = bytes(tmp)
    results.extend(native_ttl_mod.verify_native_ttl("tt350p", patched, ref_orig, norm))

    return results


SPEC = cm0_flash.Cm0FlashSpec(
    device=DEVICE,
    image_size=46628,
    sync_fn=_SYNC_FN_ADDR,
    orig_sync_fn=_ORIG_SYNC_FN,
    div_helper=0x080030F0,
    write_reg=0x0800DB86,
    write_cmd=0x0800DC34,
    delay_us=0x0800D920,
    key_flag_addr=_KEY_FLAG_ADDR,
    key_on_value=1,
    key_off_values=(0,),
    settings_base=_SETTINGS_BASE,
    cfn_switch_idx=4,
    cfn_id_idx=3,
    extra_patches=(),
    cfn_handlers=cm0_flash.CfnHandlerSpec(
        dec_entry=0x08004690,
        inc_entry=0x08008B3C,
        ui_base=0x20000134,
        off_open=0x16,
        off_edit=0x17,
        off_item=0x18,
        stubs=(0x08003800, 0x0800BF38),
    ),
    reader_verify=_verify_bl_restored,
    options_builder=_build_options_patches,
    options_verifier=_verify_options,
    anti_replay=cm0_flash.AntiReplaySpec(
        cc_init_fn=0x0800D93C,
        read_fifo_fn=0x0800DAEC,
        spi_read_byte_fn=0x0800DB94,
        spi_xfer_byte_fn=0x0800DBC4,
        set_ch_fn=0x0800BE38,
        freq_tbl_addr=0x0800E482,
        ch_addr=0x20000156,
        id_addr=0x2000049F,
        state_addr=0x20000FC0,
        rx_fifo_bl_addr=0x0800A5CE,
        rx_1a_addr=0x0800A5C0,
        rx_1a_orig=bytes.fromhex("20780026"),
        rx_1a_reg=4,
        rx_1a_sets_r6_zero=True,
        pktlen_write_sites=(0x0800A5F2, 0x0800AC32, 0x0800AEA6),
        aux_cave_addr=0,
        aux_cave_size=0,
        init_regs_47=bytes.fromhex(
            "292e0601c368040000000007005ccec41d3b7322f8000730"
            "081d1cc700b2876bf8b610ea0a00114100597f3f88310b"
        ),
        mx_gpio_compact=cm0_flash.MxGpioCompactSpec(
            fn_addr=0x08009930,
            fn_size=396,
            ahbenr_mask=0x004E0000,
            write_pin_fn=0x08006E7A,
            gpio_init_fn=0x08006D18,
            nvic_set_prio_fn=0x080070C4,
            nvic_enable_fn=0x080070B0,
            write_pins=(
                (2, 0x7C20, 0), (5, 0x0002, 0), (0, 0x000F, 1),
                (1, 0x3C04, 0), (2, 0x0240, 1), (1, 0x0200, 1),
            ),
            gpio_inits=(
                (2, 0x7E60, 1, 0, 0), (5, 0x0002, 1, 0, 0), (2, 0x0003, 2, 1, 0), (2, 0x019C, 0, 1, 0),
                (0, 0x000F, 1, 0, 1), (0, 0x0010, 0, 2, 1), (1, 0x3E04, 1, 0, 0), (1, 0xC100, 0, 0, 0),
                (0, 0x0700, 0, 1, 0), (1, 0x0028, 2, 1, 0),
            ),
            nvic_irqs=(5, 6, 7),
        ),
        write_fifo_fn=0x0800DB78,
        tx_send4_bl_addr=0x0800C7AA,
        tx_send2_bl_addr=0x0800C7CE,
        tx_send4_delay_addr=0x0800C7B4,
        tx_send2_delay_addr=0x0800C7D8,
        tx_cave_addr=0x08003A7C,
        tx_cave_size=204,
    ),
)


def _base_apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return cm0_flash.apply(SPEC, data, key, options=options)


def _base_verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    opts = dict(options) if options is not None else {}
    if "native_ttl" not in opts and len(patched) == SPEC.image_size:
        opts["native_ttl"] = native_ttl_mod.detect_native_ttl("tt350p", patched)
    return cm0_flash.verify(SPEC, patched, key, options=opts)


_PANEL = segment_panel.Panel(SPEC, sys.modules[__name__])
DEVICE["out_size"] = _PANEL.size + segment_panel.SIZE
DEVICE["notes"] += " C.Fn 主控 tL 默认标准，接收 rL 默认自动，外灯 Lo / od 默认关。长度增加 800 字节，待实机验证。"


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _PANEL.apply(_base_apply, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _PANEL.verify(_base_verify, patched, key, options)
