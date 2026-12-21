# -*- coding: utf-8 -*-
"""Godox AD300 Pro V1.30 —— 独立 F9 私有密钥开关 + 完整恢复 F8 稳定色温 + 全 16 组(A..F,0..9) + 1/1024 + 1.1/1 + 版本 U-9.1 补丁模块（v7）。

用户可见语义（支持 `unlock_1024` / `overdrive_11` / `ui_redesign` 独立开关，默认全开；保留 `full=False` 诊断模式）
-----------------------------------------------------------------------------------------------------------
1. **独立 F9 私有密钥开关（绝不劫持原版 F1..F8，F8 稳定色温 100% 原版可用）**：
   * 扩展 C.Fn 菜单 `F1..F8 (0..7)` -> **`F1..F9 (0..8)`**：
     - 原版 `F1..F8`（含 `F8` 稳定色温 `COLOR`、`settings[7]=0x20000493` 及 3 硬件版本 `CT_162` 色温表）
       **100% 保持原版功能，零屏蔽、零劫持**；
     - 新增独立 **`F9`（`KEY`，`settings[8]=0x20000494`）**，页面点亮无线天线图标 `(SEG 31, COM 0)` +
       `On`/`OFF`，改值即时刷新 CC2500 同步字，随 Flash 参数记录未用字节 `+0x0F`（魔数 `0xA0..0xBF`）掉电保存：
       - `F9 = ON (1)`  -> CC2500 SYNC1/0 = `KEY ^ (ID & 0x7F)`（ID=0 时等于 KEY，支持 CH+ID 双区分）；
       - `F9 = OFF (0)` -> CC2500 SYNC1/0 = 原版 `50024 // (ID + 1)`。

2. **全 16 组无线支持（`A..F` + `0..9`，对齐Godox AD200 Pro II / X3 2.4G 线协议）**：
   * 扩展组别存储于 `settings[9]=0x20000495`（`1..16` = `A..F, 0..9`），与 `F9 KEY` 打包至 Flash 未用字节 `+0x0F` 掉电保存；
   * `legacy_grp (0x200001A9)` 恒保持 `1..5`（`min(ext, 5)`），全部 6 字节功率/TTL 数组零越界；
   * GR 键 16 组循环 `A..F -> 0..9 -> A`，10 段 VA 组别数码管原生查表 `0x0800CBAC` 清晰显示 `A..F, 0..9`，
     2.4G RX `0xA9` 精准匹配 `A..F (0x0A..0x0F)`、`0..9 (0x00..0x09)`、`ALL (0x50)`。

3. **固件版本标识 `U - 9 . 1`**：
   * 原版版本页（VA 底行仅 1 个小数点 `(SEG 7, COM 3)`）由 `U - 1 . 3` 更新为 **`U - 9 . 1`**。

4. **`unlock_1024`（默认开）+ `overdrive_11`（途径 A 满放 `1.1/1`，不升压）**：
   * 本机独立模式与 2.4G 接收引闪模式（含 S1/S2、全 16 组）均完整支持 `1/1024 .. 1/1 .. 1.1/1`：
     - 3 硬件版本全兼容 `TTL_101` 脉宽查表（`rev0/2: 73µs`, `rev1: 61µs`, `1/1 = 5400µs`），F8 稳定色温开启时
       `1/256..1/1` 自动走原版各版本 `CT_162` 表，`1/512..1/1024` 安全回落 `TTL_101`（零下溢越界）；
     - 途径 A `1.1/1` 独立顶档（`1/2+0.9 <-> 1/1 <-> 1.1/1`，支持 RF `0xFE` 接收），不改动高压充电电压，
       仅将满放脉宽安全拉长至 `8500µs`，段码屏显示 `1.1`（`1/1024` 显示 `0.0..0.9`）。

5. **`ui_redesign`（默认开）：主屏独立 `C.Fn` 图标常驻指示密钥开启**：
   * `F9 KEY = ON` 时在主屏非 C.Fn/非息屏态点亮原版主屏未占用的 **`C.Fn` 图标 `(SEG 0, COM 1)`**，
     与 `F8 COLOR (SEG 28, COM 1)` 及 HSS 零冲突。
"""
from __future__ import annotations

import base64
import hashlib
import os
import struct
import sys
import zlib

# 允许 `import common`（keypatch 目录），与 keypatch.py 的加载方式一致。
_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import hss_cm0  # noqa: E402
import common  # noqa: E402
import antireplay  # noqa: E402
import native_ttl_rx  # noqa: E402
from families import studio_direct  # noqa: E402

from families import strobe_segment  # noqa: E402

DEVICE = {
    "id": "ad300",
    "name": "Godox AD300 Pro",
    "kind": "flash",                     # trigger=引闪器 / flash=闪光灯（studio 用）
    "model": "AD300 Pro",
    "firmware_version": "V9.1.2",
    "image": "devices/ad300pro/firmware/AD300pro_V1.30.bin",
    "base": 0x08003000,
    "sha256": "e3be6a63581adb2b3d3225286706ee14d185f8a8ddd18c50ea50069a98765932",
    "out_name": "AD300pro_V1.30_key{key:04X}.bin",
    "container_name": "AD300Pro_V1.30_key{key:04X}_container.bin",
    "notes": "C.Fn 扩展 F1..F9 新增独立 F9 KEY 选框（0=OFF / 1=ON / 2=Ar 抗重放，settings[8]=0x20000494，原版 F8 稳定色温 COLOR 100% 保留完整可用，"
             "掉电保存，SYNC=KEY^ID 支持 CH+ID 双区分）；内置三层抗重放内核（F9=Ar 时自动切换 12B SPECK-64/128 滚动码 + 32 位 MAC + CC2500 白化 + 密钥频偏 + "
             "封堵 0x1A PKTLEN=1 盲闪绕过 + 4096 滑动窗/KeeLoq 双帧重同步 + 主屏 AtK 重放告警）；全 16 组无线支持(A..F + 0..9，GR 键 16 组循环 + 10 段 VA 屏原生显示 + "
             "2.4G 0xA9 匹配 0x0A..0x0F/0x00..0x09/0x50 + 掉电保存)；版本显示 U-9.1；默认解锁本机与 2.4G/S1/S2 全模式 3 硬件版 1/1024"
             "（TTL_101 61/73µs + IGBT 下限保护 + 段码 1/024 + t0.1 + HSS/Flash/RF）、途径 A 安全满放 1.1/1（不升压，5400µs->8500µs"
             " + RF 0xFE 同步 + 段码 1.1）+ 主屏独立 C.Fn 图标常驻指示密钥开启",
    "usage": {
        "toggle": "长按 MENU 进入 C.Fn 翻至新增第 9 项 F9（无线天线图标亮起），旋钮三态切换 OFF / On / Ar(抗重放)（即时生效，F8 稳定色温保持原版）",
        "on_state": "F9=On 为常规私钥锁定（SYNC=KEY^ID, 4B 帧）；F9=Ar 为三层抗重放（12B SPECK-64/128 + 白化 + 频偏 + 封堵 PKTLEN=1，检测到重放/篡改主屏报 AtK）",
        "off_state": "F9=OFF 主屏 C.Fn 图标熄灭并完全恢复原版显示风格、4B 帧、无白化与原版频点，同步字回到原版 50024/(ID+1)",
        "indicator": "主屏 C.Fn(0,1) 常亮=KEY/Ar 开启（与 F8 COLOR 零冲突）；重放拦截主屏底行显示 AtK + 无线图标；F9 页亮无线天线显示 OFF/On/Ar；版本显示 U-9.1",
        "side_effect": "不劫持任何原版 F1..F8 菜单项（F8 稳定色温 COLOR 100% 原版功能保留）；1/1024 显示 1/024(+0.1~+0.9)，1.1/1 显示 1.1 且不修改充电电压，Multi 保持 1/256",
        "persistence": "是（F9 三态开关 OFF/On/Ar、16 组别 A..F/0..9、F8 稳定色温与 1/1024 M 功率档位均随 Flash 参数记录掉电保存）",
    },
    "options": [
        {
            "id": "unlock_1024",
            "label": "解锁 1/1024 超低功率档位（含 1/512）",
            "description": "M 模式（本机与 2.4G 接收引闪/S1/S2）由 1/256 安全下探至 1/1024（兼容 3 硬件版本 TTL_101 标定 61/73µs + IGBT 下限保护；"
                           "段码屏 1/1024 直接点亮 1/ 显示 1/024（含 +0.1~+0.9），t0.1 同步更新，含 HSS/Flash/RF 与 F8 色温防越界）",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "1024", False: "no1024"},
        },
        {
            "id": "overdrive_11",
            "label": "1.1/1 满放压榨档（安全拉长 1/1 脉宽释尽余电，不升压）",
            "description": "绝不改动任何高压电容充电目标电压/ADC 阈值，在原版 1/1(5400µs) 之上新增独立 1.1/1 档位（1/2+0.9 -> 1/1 -> 1.1/1，支持本机与 2.4G RF 0xFE 接收引闪）；"
                           "仅进入 1.1/1 时将 3 硬件版本满放 IGBT 脉宽安全拉长至 8500µs（1/1..1/1024 脉宽 100% 不受影响）；"
                           "段码屏 1/1 显示 '1/1'，1.1/1 自动熄灭 '1/' 并点亮小数点清晰显示 '1.1'",
            "type": "bool",
            "default": True,
            "filename_tag": {False: "no11"},
        },
        {
            "id": "ui_redesign",
            "label": "机内段码屏 UI 状态指示重构",
            "description": "主屏全模式（含 TTL/Multi/HSS 与 F8 COLOR 共存）用独立 C.Fn(SEG 0, COM 1) 图标常驻醒目指示 F9 KEY/Ar 锁定状态，抗重放拦截时显示 AtK 告警",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "ui", False: "noui"},
        },
        antireplay.ANTI_REPLAY_OPTION,
    ],
}

# ---------------------------------------------------------------- 镜像与目标函数
BASE = 0x08003000                     # 镜像链接/加载基址（文件偏移 = 地址 - BASE）
ORIGINAL_SIZE = 44220                 # AD300pro_V1.30.bin 长度
IMAGE_END = BASE + ORIGINAL_SIZE      # 0x0800DCBC

SYNC_FUNC = 0x0800B548                # void rf_set_id(uint8_t id)：写 CC2500 SYNC1/SYNC0
SYNC_FUNC_SIZE = 56
SYNC_FUNC_END = 0x0800B580            # 下一函数起点（0x0800B580 起是另一函数；不可越过）
assert SYNC_FUNC + SYNC_FUNC_SIZE == SYNC_FUNC_END

LITERAL_KEY_ADDR = SYNC_FUNC + 0x2C   # 0x0800B574：私有密钥字面量
LITERAL_FLAG_ADDR = SYNC_FUNC + 0x30  # 0x0800B578：独立 F9 KEY 开关地址字面量
LITERAL_ORIG_ADDR = SYNC_FUNC + 0x34  # 0x0800B57C：50024（与原版同址同值）

# 原版 0x0800B548..0x0800B57F 的 56 字节（apply 前逐字节校验，防固件版本不对）
ORIGINAL_FUNC = bytes.fromhex(
    "0c4a10b5411c1046f7f7cefd0446010a042000f08effe1b2052000f08aff"
    "142000f04afe332000f0e5ff7d20c00000f043fe10bd68c30000")
assert len(ORIGINAL_FUNC) == SYNC_FUNC_SIZE

# ---------------------------------------------------------------- C.Fn 设置区 / 开关项
SETTINGS_BASE = 0x2000048C            # C.Fn 设置项数组基址（item 0..7=原版 F1..F8, 8=新增 F9 KEY, 9=EXT_GRP, 11=OD11）
SETTINGS_SIZE = 10                    # 覆盖 settings[0..7] + F9 KEY[8] + EXT_GRP[9]
FLAG_IDX = 8                          # item 8 = 新增独立 C.Fn 第 9 项 F9 (KEY)；原版 item 7 = F8 COLOR 100% 保留！
KEY_FLAG_ADDR = SETTINGS_BASE + FLAG_IDX   # 0x20000494
KEY_FLAG_ON_VALUE = 1                 # F9=ON（值 1）-> 密钥模式；0 -> 原版公式
EXT_GRP_IDX = 9                       # settings[9] = 0x20000495: 16 组别 1..16 (A..F, 0..9)
EXT_GRP_ADDR = SETTINGS_BASE + EXT_GRP_IDX
OD11_FLAG_IDX = 11                    # settings[11] = 0x20000497: 1.1/1 独立顶档标志 (0=1/1, 1=1.1/1)
OD11_FLAG_ADDR = SETTINGS_BASE + OD11_FLAG_IDX
RF_OD11_CODE = 0xFE                   # RF M 扩展字节 0xFE -> pwr=0, OD11_FLAG=1（低于 OFF=0xFF）
ID_IDX = 6                            # item 6 = 引闪 ID（原版既有，0..99）

# C.Fn 项最大值/回绕表（0x0800DA64；前 9 项 = 本机 C.Fn 项 0..8，byte[8] 原版已为 0x01！）
CFN_MAX_TABLE_ADDR = 0x0800DA64
CFN_MAX_TABLE = bytes.fromhex("010203960201630101")
CFN_ITEM_COUNT = 9
assert len(CFN_MAX_TABLE) == CFN_ITEM_COUNT
assert CFN_MAX_TABLE[ID_IDX] == 99 and CFN_MAX_TABLE[FLAG_IDX] == 1

# 辅助函数（verify 里替换为记录/跳过桩）
DIV_HELPER = 0x080030F0               # __aeabi_uidiv: r0 = r0 / r1
HELPER_REG_WRITE = 0x0800C47A         # CC2500_WriteReg(reg=r0, value=r1)
HELPER_STROBE = 0x0800C53C            # strobe(cmd=r0)（补丁版不再调用 SCAL）
HELPER_DELAY = 0x0800C200             # delay_us(n=r0)（补丁版不再调用）

ID_NUMERATOR = common.ID_NUMERATOR    # 50024
TEST_IDS = (0, 1, 5, 37, 99)

# ---------------------------------------------------------------- 改值即时生效 hook
# 原版 +/- handler 只在 item==ID(6) 才重设同步字（cmp rX,#6; bne return）。
# 把 bne 条件字节 0xd1 改成 blo 0xd3：item<6 才跳过，item 6(ID)/7(F8)/8(F9) 改值后立即重设。
ITEM_GATES = (
    (0x08004674, b"\x06\x2a\xe0\xd1", b"\x06\x2a\xe0\xd3",
     "C.Fn 递减 handler：cmp r2,#6; bne -> blo（item>=6 即 ID/F8/F9 改值后立即重设同步字）"),
    (0x08008422, b"\x06\x28\xde\xd1", b"\x06\x28\xde\xd3",
     "C.Fn 递增 handler：cmp r0,#6; bne -> blo（item>=6 即 ID/F8/F9 改值后立即重设同步字）"),
)

# ---------------------------------------------------------------- 代码洞与 rev0 无损表重定向
# 1) CAVE1: rev0 区域 0x0800CEE0..0x0800D115 (566 B = TTL_101 + MLT_162 + HSS_202) 与 rev2
#    (0x0800D718..0x0800D94D) 逐字节完全一致；
# 2) CAVE2: rev0 M_162 区域 0x0800CCFA..0x0800CD9B (162 B，4B 对齐起址 0x0800CCFC 共 160 B)
#    与 rev2 TTL_101[20..100] (0x0800D740) 逐字节完全一致；
# 绝不触碰全部 3 套硬件版本的 CT_162 稳定色温表（含 rev0 CT_162 @0x0800CD9C）！
CAVE_BASE = 0x0800CEE0
CAVE_MAX = 566
CAVE_ORIG = zlib.decompress(base64.b64decode(
    "eNrNz88rw3EYB/D38/1+N2RJ2pgfe77Msu/MZr5IorUkYWzE0kjSkmRCSpSSpNQO"
    "alEcRDk4EMrFgcsuLi4uc3FRkpSbo+Sz/QWOntfp/TyX99ODXgTRjxDCGMQQIhhB"
    "FGMYxwQmEcMUpjGDWcxhHotYwjJWsYZ1bGATW9hGAjtIYg8HOMQxTnCKM1ziGje4"
    "Qwr3eMAjnvCMF7zhE1/4hkImMpONnNRAAQpTlGI0R2uUoCO6oBSl6YN+qEjySSEp"
    "Lu1Kt9KrZJL98oJ8Lr/LfcqVYjasGAqMaWM8Zz83mTec/2pSCq0Ws27WLUKxUJJl"
    "zSoVyoRyoUKw6ayrGQ2CT61XvapHqFPdaq3gErRKrUqza9WaQ6vRnEJ2nCI4xNIu"
    "jpWCqrGL3exhL/tY50Zu4mZu4VZu43b2c4A7uJO7uJuDPMARHuVMw7/635/8AnTy"
    "anM="))
assert len(CAVE_ORIG) == CAVE_MAX

CAVE2_BASE = 0x0800CCFC
CAVE2_MAX = 160
CAVE2_ORIG = zlib.decompress(base64.b64decode(
    "eNoBoABf/28AcQBzAHYAeQB8AH8AgQCDAIUAiACLAI8AkgCVAJkAnQCgAKMApwCr"
    "AK8AswC4AL0AwgDHAMwA0QDXANwA4QDmAO0A9AD8AAQBDAEUAR0BJwExAUABTwFZ"
    "AWMBbQF8AYsBnwGuAcIB1gHqAf4BEgIwAk4CbAKUArwC5AIMAz4DcAOsA+gDTASw"
    "BBQFeAUOBtYGbAeYCJIJVAvkDAQQGBU8LCtK"))
assert len(CAVE2_ORIG) == CAVE2_MAX

HSS_ORIG = bytes.fromhex(
    "0a49094809785022405c0949101ac0b2087008494000496a074a085a0749c3b2"
    "1380000a08807047cc010020a9010020d8010020400100200a020020fa010020")
assert len(HSS_ORIG) == 64

CAVE3_BASE = 0x0800604C               # LEVEL_LOOKUP 0x08006044 重定向后原函数体+私有字面量池 (72 B)
CAVE3_MAX = 72
CAVE3_ORIG = bytes.fromhex(
    "5021081a0c49c0b208700c490978ca060b4903d40b4ad279012a03d089694000"
    "085a7047c96980004018408870470000cc010020a9010020d8010020a1010020"
    "400100208c040020")
assert len(CAVE3_ORIG) == CAVE3_MAX

# ---------------------------------------------------------------- 抗重放 (SPECK-64/128) 无损代码洞与驱动常量
AR_STATE_BASE = 0x20000940            # +0=last_ctr[4](16B), +16=cand_ctr[4](16B), +32=atk_alarm(1B)（初始 SP=0x200008F8 之上的安全 SRAM）
NTTL_STATE_RAM = 0x20000968           # 4B 多品牌 Native TTL 状态块 (+0=HDR,+1=WIRE,+2=MASK,+3=EFF)
NTTL_CAVE_VA = 0x0800C140             # 96B 连续洞 (0x0800C140 + 0x0800C170 两个 48B delay_us 副本，调用点重定向至 HELPER_DELAY=0x0800C200)
NTTL_DELAY_CALLERS: tuple[tuple[int, tuple[int, ...]], ...] = (
    (0x0800C140, (
        0x080035D6, 0x08003B70, 0x08003F0C, 0x08003F1E, 0x08003F2E, 0x08003F46, 0x08003F8E, 0x08003F9E,
        0x08004872, 0x0800520E, 0x0800521E, 0x0800522A, 0x08005588, 0x08005598, 0x080057C6, 0x080057D8,
        0x0800587A, 0x080058C8, 0x08005D9C, 0x08005F52, 0x080086A8, 0x08008714, 0x08008776, 0x08009316,
        0x08009328, 0x08009338, 0x08009364, 0x08009390, 0x080093CA, 0x080093DA, 0x08009C44, 0x08009C54,
        0x08009CA6, 0x08009CB6, 0x08009F62, 0x0800A3E8, 0x0800A3F8, 0x0800A5D2, 0x0800A5E2, 0x0800A5F4,
        0x0800A604, 0x0800A612, 0x0800A70C, 0x0800AA26, 0x0800AEFA, 0x0800AF14, 0x0800B168, 0x0800B178,
        0x0800B306, 0x0800B334, 0x0800B344, 0x0800BD6E, 0x0800BD80, 0x0800BD90, 0x0800BDC6, 0x0800BDFC,
        0x0800BE38, 0x0800BE48, 0x0800BEEA, 0x0800BEFA, 0x0800BF82, 0x0800BFD0, 0x0800C1EC,
    )),
    (0x0800C170, (0x08005308,)),
)
KEY_FLAG_AR_VALUE = 2                 # F9 = 2 (Ar 抗重放)
CC_INIT_FN = 0x0800C230               # CC2500_Init (432 B)：折叠 47 次 WriteReg 释放 310 B 容纳抗重放 RX 引擎
CC_INIT_SIZE = 432
CC_INIT_ORIG = zlib.decompress(base64.b64decode(
    "eNodz7svw1EYxvFTqq22aCmqWvpUXerSEEvFIJb+DxKjoS6DhMHgNkh0MHQwGAwd"
    "DAaDiIpBE4kmDCIGg8Fg6CBi6CDx/BJRD8v5nPck55u8qcJC3mRMzhZPwERNJWwl"
    "YZNBy4EaGbBsqJU+6wZ26bUyqJMuyw6HtFsGTmmkS37ToF5SuuUnnfDIimav/OAs"
    "GuQbH9AoyyyhSb4yAp984ST88pkraJZPjKFFPpIIyHt1WuWdum2yxFG0y2u6EJRX"
    "6nTIS4YRkue8Rac81b+wPOEZIvKYu+iWR1xEl8yrH5WHvADkAX2IyX2+o0fm6EZc"
    "7qnTK7P0o0/ucBr9clvvA3KdM0jINW5hUK5yCkNymVkMyyWOYURm6EFSzjGWnk9v"
    "/m82rrPIjXjZRNPVr1B1QnOBf/dANVU05scY8wuMPKn5"))
assert len(CC_INIT_ORIG) == CC_INIT_SIZE
CC_INIT_TBL47 = bytes.fromhex(
    "292e0601c368040000000007005ccec41d3b7322f8000730081d1cc700b26b87"
    "f8b610ea0a00114100597f3f88310b")
assert len(CC_INIT_TBL47) == 47

DIG_BLOCK_BASE = 0x08008C90           # dig1(108B)+dig2(108B)+dig3(108B) 折叠为共用循环释放 250 B（放 SPECK/频偏/UI）
DIG_BLOCK_SIZE = 324
DIG_BLOCK_ORIG = zlib.decompress(base64.b64decode(
    "eNor2MrndoBNwvMAH09MqcwDdgYN5gsvNzErMH9Y9ncBO/PVl5uYgOwFfxPAbEYg"
    "e9ZfBTCbAcie8ncBG/NVQzeQ+r6/CWA2SH3HXwUwG6S+6W/BXgaGntMMHAU47SpA"
    "sisLya4UJLvikOyKQLIrCMkuHyLsskKyywTJLj0kuzSgdoHUKEHtAqmRgdoFUiMG"
    "twsAKft7fw=="))
assert len(DIG_BLOCK_ORIG) == DIG_BLOCK_SIZE
SEG7_TBL_ADDR = 0x0800CB8C            # 32 字节 7 段码表（0x1F 原版为冗余 'E' 0xE9，改 0x60='r' 供 Ar 显示）

SETCH_FN = 0x0800B508                 # CC2500_SetChannel(ch=r0) (64 B，含字面量 FREQ_TBL_ADDR)
SETCH_SIZE = 64
SETCH_ORIG = bytes.fromhex(
    "10b504460d48015d0d2000f0b2ff0b482030015d0e2000f0acff08484030015d"
    "0f2000f0a6ff142000f066fe332001f001f87d20c00000f05ffe10bde6db0008")
assert len(SETCH_ORIG) == SETCH_SIZE
CC_RXPKT_FN = 0x0800C3E0              # CC2500_RxPacket(buf=r0, len=r1)
CC_WBURST_FN = 0x0800C554             # CC2500_WriteBurst(reg=r0, buf=r1, len=r2)
CUR_CH_ADDR = 0x200001AF              # 当前信道 (0..31 -> 显示 CH 01..32)
FREQ_TBL_ADDR = 0x0800DBE6            # 3×32B FREQ2/1/0 信道表
RF_RX_TASK_FN = 0x0800A898            # RF 接收主任务（0x1A 检查 + 读包 + 0xD5/0xA9 分发）
RF_RX_BUF_ADDR = 0x20000240           # 4B RF 接收缓冲
RF_RX_STATE_ADDR = 0x200001E3         # 0x1A 预备态标志
RF_RX_MODE_ADDR = 0x200001B1          # RF 工作模式（2/4/5/7 走 0x1A 检查）

REV0_RELOCS = (
    (0x0800C72C, bytes.fromhex("facc0008"),
     bytes.fromhex("40d70008"),
     "hw_rev0 指针池 M_162 重定向至同字节 rev2 TTL_101[20..100] 0x0800D740（释放 0x0800CCFC 160B 代码洞）"),
    (0x0800C734, bytes.fromhex("e0ce0008aacf00084cd00008"),
     bytes.fromhex("18d70008e2d7000884d80008"),
     "hw_rev0 指针池 TTL_101/MLT_162/HSS_202 重定向至同内容 rev2 副本（释放 0x0800CEE0 566B 代码洞，CT_162 不动）"),
    (0x0800DC79, bytes.fromhex("facc1408"),
     bytes.fromhex("40d71408"),
     "__scatterload .data 压缩流 rev0 M_162 指针同步重定向至 0x0800D740"),
    (0x0800DC81, bytes.fromhex("e0ce1408aacf14084cd0"),
     bytes.fromhex("18d71408e2d7140884d8"),
     "__scatterload .data 压缩流 rev0 指针同步重定向至 rev2 副本（CT_162 不动）"),
)

# 显示与 LCD 验证常量（HT1621B 32×4 段码缓冲）
LCD_BUF = 0x20000430                  # 16 字节 HT1621B 段码缓冲
SEG_SET_FN = 0x0800C7F8               # seg_set(com=r0, seg=r1)
LCD_FLUSH_FN = 0x0800826C             # lcd_flush(chip=r0, buf=r1, len=r2)
DISP_TASK_FN = 0x08008F84             # 主屏渲染入口
CFN_RENDER_FN = 0x08003FB4            # C.Fn 渲染入口
M_DISP_FN = 0x08004E38                # M 模式分母显示
T01_DISP_FN = 0x08004AE4              # t0.1 时长显示
HSS_LOOKUP_FN = 0x08006004            # HSS 查表
HW_REV_INIT_FN = 0x0800C680           # 硬件版本表初始化（r4=rev 结构，+2=rev）

# ---------------------------------------------------------------- Unicorn 内存布局
UC_FLASH = 0x08000000
UC_FLASH_SIZE = 0x20000               # 128 KiB flash
UC_RAM = 0x20000000
UC_RAM_SIZE = 0x4000                  # 16 KiB RAM（初始 SP=0x200008F8，够用）
UC_STACK = 0x20000E00                 # 栈顶（8 字节对齐）
UC_SENTINEL = 0x20000F00              # 函数返回落点，放 `b .`
MAX_HARNESS_INSNS = 40000

# Unicorn 调用级测试用：C.Fn handler / UI 状态 / 参数记录
UI_BASE = 0x20000190                  # C.Fn/按键 UI 状态结构（两个 +/- handler 的 r4）
UI_EDIT = UI_BASE + 0x15              # ==1：值编辑态
UI_CHANGE = UI_BASE + 0x16            # !=0：真正改值（==0 时 +/- 是切换 C.Fn 项）
UI_ITEM = UI_BASE + 0x17              # 当前 C.Fn 项 0..7
UI_MODE_FLAG = 0x20000105             # ==0 走 C.Fn 输入路径
CFN_DEC_HANDLER = 0x080045E8          # C.Fn/按键 递减 handler
CFN_INC_HANDLER = 0x08008388          # C.Fn/按键 递增 handler
RECORD_BUILDER = 0x08004410           # 参数记录 builder：settings[4..7] -> record+0x1C
RECORD_LOAD = 0x0800C814              # 参数加载：record(+0x18/+0x1C) -> settings
RECORD_BUF = 0x20000440               # 参数记录 RAM 缓冲（保存/加载共用）
RECORD_WORK = 0x20000460              # builder 输出的工作记录
LEVEL_LOOKUP = 0x08006044             # u16 level_lookup()：F8=1 时切备用标定表
UI_CLEAR_FN = 0x0800B670              # 退出/模式切换路径（原版会清 settings[7]）


# ---------------------------------------------------------------------------
# Thumb-1 指令编码（与 AD200 Pro / V1C 模块同一套已验证编码器）
# ---------------------------------------------------------------------------
def _h(v: int) -> bytes:
    return struct.pack("<H", v & 0xFFFF)


def _t_ldr_literal(rt: int, imm8: int) -> bytes:
    return _h(0x4800 | ((rt & 7) << 8) | (imm8 & 0xFF))


def _t_push_r4lr() -> bytes:
    return _h(0xB510)


def _t_pop_r4pc() -> bytes:
    return _h(0xBD10)


def _t_movs_imm(rd: int, imm8: int) -> bytes:
    return _h(0x2000 | ((rd & 7) << 8) | (imm8 & 0xFF))


def _t_mov(rd: int, rm: int) -> bytes:
    return _h(0x4600 | ((rm & 7) << 3) | (rd & 7))


def _t_lsrs(rd: int, rm: int, imm5: int) -> bytes:
    return _h(0x0800 | ((imm5 & 0x1F) << 6) | ((rm & 7) << 3) | (rd & 7))


def _t_uxtb(rd: int, rm: int) -> bytes:
    return _h(0xB2C0 | ((rm & 7) << 3) | (rd & 7))


def _t_eors(rdn: int, rm: int) -> bytes:
    return _h(0x4040 | ((rm & 7) << 3) | (rdn & 7))


def _t_b(offset_bytes: int) -> bytes:
    assert offset_bytes % 2 == 0 and -0x800 <= offset_bytes // 2 <= 0x7FF
    return _h(0xE000 | ((offset_bytes // 2) & 0x7FF))


def _t_bl(addr: int, target: int) -> bytes:
    """Thumb BL T1 编码（addr = 本 BL 指令地址，target = 绝对地址）。"""
    off = target - (addr + 4)
    assert -0x400000 <= off <= 0x3FFFFE and off % 2 == 0, (hex(addr), hex(target), off)
    s = 1 if off < 0 else 0
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    # I1 = NOT(J1 XOR S)  ->  J1 = NOT(I1) XOR S
    j1 = (i1 if s else ((~i1) & 1))
    j2 = (i2 if s else ((~i2) & 1))
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    return struct.pack("<HH", 0xF000 | (s << 10) | imm10,
                       0xD000 | (j1 << 13) | (j2 << 11) | imm11)


def _ldr_lit_here(rt: int, instr_addr: int, target: int) -> bytes:
    """按当前指令地址直接编码 LDR(literal)，避免依赖汇编器状态。"""
    pc = (instr_addr + 4) & ~3
    imm8 = (target - pc) // 4
    assert (target - pc) % 4 == 0 and 0 <= imm8 <= 0xFF, (hex(target), hex(pc), imm8)
    return _t_ldr_literal(rt, imm8)


_COND_OP = {
    "beq": 0xD000, "bne": 0xD100, "bcs": 0xD200, "bhs": 0xD200,
    "bcc": 0xD300, "blo": 0xD300, "bmi": 0xD400, "bpl": 0xD500,
    "bhi": 0xD800, "bls": 0xD900,
}


class _Asm:
    """轻量 Thumb-1 汇编器（用于 0x0800CEE0 代码洞）。"""

    def __init__(self, base: int):
        self.base = base
        self.code = bytearray()
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, str, str, int]] = []

    def here(self) -> int:
        return self.base + len(self.code)

    def label(self, name: str) -> None:
        self.labels[name] = self.here()

    def emit(self, b: bytes) -> None:
        self.code += b

    def raw(self, b: bytes) -> None:
        self.code += b

    def align4_zero(self) -> None:
        while self.here() & 3:
            self.emit(b"\x00")

    def word(self, val: int) -> None:
        self.emit(struct.pack("<I", val & 0xFFFFFFFF))

    def bx_lr(self) -> None:
        self.emit(b"\x70\x47")

    def bx(self, rm: int) -> None:
        self.emit(_h(0x4700 | ((rm & 0xF) << 3)))

    def push(self, regs: list[int], lr: bool = False) -> None:
        self.emit(_h(0xB400 | sum(1 << r for r in regs) | (0x100 if lr else 0)))

    def pop(self, regs: list[int], pc: bool = False) -> None:
        self.emit(_h(0xBC00 | sum(1 << r for r in regs) | (0x100 if pc else 0)))

    def movs(self, rd: int, imm8: int) -> None:
        self.emit(_t_movs_imm(rd, imm8))

    def mov(self, rd: int, rm: int) -> None:
        self.emit(_t_mov(rd, rm))

    def cmp_imm(self, rn: int, imm8: int) -> None:
        self.emit(_h(0x2800 | ((rn & 7) << 8) | (imm8 & 0xFF)))

    def cmp_reg(self, rn: int, rm: int) -> None:
        self.emit(_h(0x4280 | ((rm & 7) << 3) | (rn & 7)))

    def ands(self, rdn: int, rm: int) -> None:
        self.emit(_h(0x4000 | ((rm & 7) << 3) | (rdn & 7)))

    def eors(self, rdn: int, rm: int) -> None:
        self.emit(_h(0x4040 | ((rm & 7) << 3) | (rdn & 7)))

    def rors(self, rdn: int, rm: int) -> None:
        self.emit(_h(0x41C0 | ((rm & 7) << 3) | (rdn & 7)))

    def mvns(self, rd: int, rm: int) -> None:
        self.emit(_h(0x43C0 | ((rm & 7) << 3) | (rd & 7)))

    def str_sp(self, rt: int, offset_bytes: int = 0) -> None:
        assert offset_bytes % 4 == 0 and 0 <= offset_bytes // 4 <= 0xFF
        self.emit(_h(0x9000 | ((rt & 7) << 8) | (offset_bytes // 4)))

    def add_sp_imm(self, rd: int, offset_bytes: int = 0) -> None:
        assert offset_bytes % 4 == 0 and 0 <= offset_bytes // 4 <= 0xFF
        self.emit(_h(0xA800 | ((rd & 7) << 8) | (offset_bytes // 4)))

    def sub_sp(self, n: int) -> None:
        assert n % 4 == 0 and 0 <= n // 4 <= 0x7F
        self.emit(_h(0xB080 | (n // 4)))

    def add_sp(self, n: int) -> None:
        assert n % 4 == 0 and 0 <= n // 4 <= 0x7F
        self.emit(_h(0xB000 | (n // 4)))

    def ldr_r(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_h(0x5800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def str_r(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_h(0x5000 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def b_abs(self, target: int) -> None:
        self.emit(_t_b(target - (self.here() + 4)))

    def adds_r(self, rd: int, rn: int, rm: int) -> None:
        self.emit(_h(0x1800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def adds_i(self, rd: int, rn: int, imm3: int) -> None:
        assert 0 <= imm3 <= 7
        self.emit(_h(0x1C00 | ((imm3 & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def adds_i8(self, rd: int, imm8: int) -> None:
        self.emit(_h(0x3000 | ((rd & 7) << 8) | (imm8 & 0xFF)))

    def subs_r(self, rd: int, rn: int, rm: int) -> None:
        self.emit(_h(0x1A00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def subs_i(self, rd: int, rn: int, imm3: int) -> None:
        assert 0 <= imm3 <= 7
        self.emit(_h(0x1E00 | ((imm3 & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def subs_i8(self, rd: int, imm8: int) -> None:
        self.emit(_h(0x3800 | ((rd & 7) << 8) | (imm8 & 0xFF)))

    def lsls_i(self, rd: int, rm: int, i5: int) -> None:
        self.emit(_h(0x0000 | ((i5 & 0x1F) << 6) | ((rm & 7) << 3) | (rd & 7)))

    def lsrs_i(self, rd: int, rm: int, i5: int) -> None:
        self.emit(_t_lsrs(rd, rm, i5))

    def uxtb(self, rd: int, rm: int) -> None:
        self.emit(_t_uxtb(rd, rm))

    def ldr_i(self, rt: int, rn: int, offset_bytes: int = 0) -> None:
        assert offset_bytes % 4 == 0 and 0 <= offset_bytes // 4 <= 0x1F
        self.emit(_h(0x6800 | ((offset_bytes // 4) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def str_i(self, rt: int, rn: int, offset_bytes: int = 0) -> None:
        assert offset_bytes % 4 == 0 and 0 <= offset_bytes // 4 <= 0x1F
        self.emit(_h(0x6000 | ((offset_bytes // 4) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldr_sp(self, rt: int, offset_bytes: int = 0) -> None:
        assert offset_bytes % 4 == 0 and 0 <= offset_bytes // 4 <= 0xFF
        self.emit(_h(0x9800 | ((rt & 7) << 8) | (offset_bytes // 4)))

    def orrs(self, rdn: int, rm: int) -> None:
        self.emit(_h(0x4300 | ((rm & 7) << 3) | (rdn & 7)))

    def ldrb_i(self, rt: int, rn: int, i5: int = 0) -> None:
        assert 0 <= i5 <= 31, i5
        self.emit(_h(0x7800 | ((i5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def strb_i(self, rt: int, rn: int, i5: int = 0) -> None:
        assert 0 <= i5 <= 31, i5
        self.emit(_h(0x7000 | ((i5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def strh_i(self, rt: int, rn: int, offset_bytes: int = 0) -> None:
        assert offset_bytes % 2 == 0 and 0 <= offset_bytes // 2 <= 0x1F
        self.emit(_h(0x8000 | ((offset_bytes // 2) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldrb_r(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_h(0x5C00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def strb_r(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_h(0x5400 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldrh_r(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_h(0x5A00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldrh_i(self, rt: int, rn: int, offset_bytes: int = 0) -> None:
        assert offset_bytes % 2 == 0 and 0 <= offset_bytes // 2 <= 0x1F
        self.emit(_h(0x8800 | ((offset_bytes // 2) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def branch(self, kind: str, label: str) -> None:
        self.fixups.append((len(self.code), kind, label, 0))
        self.emit(b"\x00\x00")

    def ldr_lbl(self, rt: int, label: str) -> None:
        self.fixups.append((len(self.code), "ldr", label, rt))
        self.emit(b"\x00\x00")

    def adr_lbl(self, rd: int, label: str) -> None:
        self.fixups.append((len(self.code), "adr", label, rd))
        self.emit(b"\x00\x00")

    def bl(self, target: int | str) -> None:
        if isinstance(target, str):
            self.fixups.append((len(self.code), "bl", target, 0))
            self.emit(b"\x00\x00\x00\x00")
        else:
            self.emit(_t_bl(self.here(), target))

    def finish(self) -> bytes:
        out = bytearray(self.code)
        for off, kind, label, reg in self.fixups:
            addr = self.base + off
            target = self.labels[label]
            if kind == "bl":
                out[off:off + 4] = _t_bl(addr, target)
            elif kind == "ldr":
                pc = (addr + 4) & ~3
                assert (target - pc) % 4 == 0 and 0 <= (target - pc) // 4 <= 0xFF, (label, hex(addr), hex(target))
                out[off:off + 2] = _t_ldr_literal(reg, (target - pc) // 4)
            elif kind == "adr":
                pc = (addr + 4) & ~3
                assert (target - pc) % 4 == 0 and 0 <= (target - pc) // 4 <= 0xFF, (label, hex(addr), hex(target))
                out[off:off + 2] = _h(0xA000 | ((reg & 7) << 8) | ((target - pc) // 4))
            elif kind == "b":
                out[off:off + 2] = _t_b(target - (addr + 4))
            elif kind in _COND_OP:
                delta = target - (addr + 4)
                assert delta % 2 == 0 and -128 <= delta // 2 <= 127, (kind, label, delta)
                out[off:off + 2] = _h(_COND_OP[kind] | ((delta // 2) & 0xFF))
            else:
                raise AssertionError("unsupported branch kind %r" % kind)
        return bytes(out)


# ---------------------------------------------------------------------------
# 补丁体构造
# ---------------------------------------------------------------------------
def build_sync_function(key: int, anti_replay: bool = False,
                        sync0_mode_addr: int | None = None) -> bytes:
    """生成 56 字节替换函数体：44 B 代码 + KEY/FLAG/50024 三个字面量。

    * anti_replay=False：F9==1 -> KEY^ID，否则 50024/(ID+1)；仅写 SYNC1/0。
    * anti_replay=True：F9 in {1, 2} -> KEY^ID，否则 50024/(ID+1)；写 SYNC1 后调用
      `sync0_mode_addr` 同步写入 SYNC0、PKTCTRL0(0x40/0x00)、PKTLEN(12/4) 并切频。
    """
    key = common.validate_key(key)
    orig_lit = SYNC_FUNC + 0x34
    assert orig_lit + 4 == SYNC_FUNC_END

    code = bytearray()
    if anti_replay and sync0_mode_addr is not None:
        code += _t_push_r4lr()                                            # +00 push {r4, lr}
        code += _ldr_lit_here(3, SYNC_FUNC + len(code), LITERAL_FLAG_ADDR)  # +02 ldr r3,=FLAG
        code += struct.pack("<H", 0x781B)                                 # +04 ldrb r3,[r3]
        code += struct.pack("<H", 0x3B01)                                 # +06 subs r3,#1 (1->0, 2->1, 0/3+ -> >1)
        code += struct.pack("<H", 0x2B01)                                 # +08 cmp r3,#1
        code += struct.pack("<H", 0xD904)                                 # +0A bls key_branch(+0x16)
        code += struct.pack("<H", 0x1C41)                                 # +0C adds r1,r0,#1
        code += _ldr_lit_here(0, SYNC_FUNC + len(code), LITERAL_ORIG_ADDR)  # +0E ldr r0,=50024
        code += _t_bl(SYNC_FUNC + len(code), DIV_HELPER)                  # +10 bl __aeabi_uidiv
        code += struct.pack("<H", 0xE001)                                 # +14 b write_sync(+0x1A)
        code += _ldr_lit_here(2, SYNC_FUNC + len(code), LITERAL_KEY_ADDR)  # +16 ldr r2,=KEY
        code += _t_eors(0, 2)                                             # +18 eors r0,r2
        code += _t_mov(4, 0)                                              # +1A mov r4,r0
        code += _t_lsrs(1, 0, 8)                                          # +1C lsrs r1,r0,#8
        code += _t_movs_imm(0, 4)                                         # +1E movs r0,#4 (SYNC1)
        code += _t_bl(SYNC_FUNC + len(code), HELPER_REG_WRITE)            # +20 bl WriteReg
        code += _t_uxtb(1, 4)                                             # +24 uxtb r1,r4 (SYNC0 val)
        code += _t_bl(SYNC_FUNC + len(code), sync0_mode_addr)             # +26 bl ar_write_sync0_and_mode
        code += _t_pop_r4pc()                                             # +2A pop {r4, pc}
    else:
        code += _t_push_r4lr()                                            # +00
        code += _ldr_lit_here(3, SYNC_FUNC + len(code), LITERAL_FLAG_ADDR)  # +02
        code += struct.pack("<H", 0x781B)                                 # +04 ldrb r3,[r3]
        code += struct.pack("<H", 0x2B01)                                 # +06 cmp r3,#1（严格 ==1）
        code += struct.pack("<H", 0xD004)                                 # +08 beq key_branch(+0x14)
        code += struct.pack("<H", 0x1C41)                                 # +0A adds r1,r0,#1
        code += _ldr_lit_here(0, SYNC_FUNC + len(code), LITERAL_ORIG_ADDR)  # +0C
        code += _t_bl(SYNC_FUNC + len(code), DIV_HELPER)                  # +0E
        code += struct.pack("<H", 0xE001)                                 # +12 b write_sync(+0x18)
        code += _ldr_lit_here(2, SYNC_FUNC + len(code), LITERAL_KEY_ADDR)  # +14
        code += _t_eors(0, 2)                                             # +16 eors r0,r2 (KEY ^ ID)
        code += _t_mov(4, 0)                                              # +18 mov r4,r0
        code += _t_lsrs(1, 0, 8)                                          # +1A
        code += _t_movs_imm(0, 4)                                         # +1C
        code += _t_bl(SYNC_FUNC + len(code), HELPER_REG_WRITE)            # +1E
        code += _t_uxtb(1, 4)                                             # +22
        code += _t_movs_imm(0, 5)                                         # +24
        code += _t_bl(SYNC_FUNC + len(code), HELPER_REG_WRITE)            # +26
        code += _t_pop_r4pc()                                             # +2A
    assert len(code) == 0x2C, len(code)
    blob = bytes(code) + struct.pack("<III", key, KEY_FLAG_ADDR, ID_NUMERATOR)
    assert len(blob) == SYNC_FUNC_SIZE, len(blob)
    assert blob[0x34:0x38] == ORIGINAL_FUNC[0x34:0x38]                    # 50024 同址同值
    return blob


# ---------------------------------------------------------------------------
# 打补丁
# ---------------------------------------------------------------------------
def _off(addr: int) -> int:
    return addr - BASE


def _hex(data: bytes) -> str:
    return data.hex(" ")


def _root() -> str:
    """工作区根目录（由本文件位置推导，不写死盘符）。"""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _resolve_image() -> str:
    return common.resolve_repo_path(DEVICE["image"], fallback_root=_root())


def _build_cave(unlock_1024: bool, ui_redesign: bool,
                overdrive_11: bool = False,
                ar_atk_ui_addr: int | None = None) -> tuple[bytes, dict[str, int]]:
    """在 rev0 复用代码洞 CAVE1 0x0800CEE0 (<=566 B) 生成 Flash 扩展 + 1/1024 + 1.1/1 + F8 CT + UI 机器码。"""
    use_1024 = bool(unlock_1024)
    use_od11 = bool(overdrive_11)
    max_pwr = 0x64 if use_1024 else 0x50
    max_q = 10 if use_1024 else 8
    min_us = 61 if use_1024 else 91
    a = _Asm(CAVE_BASE)

    # 0a) Flash 保存扩展 (0x080044C4 尾钩子): 保留 F8 COLOR->+0x1F，
    #     将 2-bit F9 KEY(0/1/2) 与 16 组 EXT_GRP(1..16) 打包至未用字节 record[+0x0F] = 0x80|((KEY&3)<<4)|(ext-1)
    a.label("flash_save_ext")
    a.ldrb_i(3, 2, 7)                    # orig: settings[7] = F8 COLOR
    a.strb_i(3, 1, 3)                    # orig: staging[3]
    a.ldr_i(1, 1, 0)                     # orig: word settings[4..7]
    a.str_i(1, 0, 0x1C)                  # orig: record[+0x1C]
    a.ldrb_i(1, 2, 8)                    # F9 KEY (0/1/2)
    a.lsls_i(1, 1, 30)
    a.lsrs_i(1, 1, 26)                   # (KEY & 3) << 4
    a.adds_i8(1, 0x80)                   # 0x80 | ((KEY & 3) << 4)
    a.ldrb_i(3, 2, 9)                    # EXT_GRP (1..16 or 0)
    a.cmp_imm(3, 0)
    a.branch("beq", "fse_fb")
    a.cmp_imm(3, 16)
    a.branch("bls", "fse_ok")
    a.label("fse_fb")
    a.ldr_lbl(3, "lit_mode_grp")         # 0x200001A1 (+8 = legacy_grp 0x200001A9)
    a.ldrb_i(3, 3, 8)
    a.cmp_imm(3, 0)
    a.branch("beq", "fse_one")
    a.cmp_imm(3, 5)
    a.branch("bls", "fse_ok")
    a.label("fse_one")
    a.movs(3, 1)
    a.label("fse_ok")
    a.subs_i(3, 3, 1)                    # 0..15
    a.orrs(1, 3)
    a.strb_i(1, 0, 0x0F)                 # record[+0x0F]
    a.bx_lr()

    # 0b) Flash 载入扩展 (0x0800C8CA 尾钩子): 恢复 ID/F8 COLOR + 解析 +0x0F (0x80..0xAF) 恢复 F9 KEY(0/1/2) 与 EXT_GRP
    a.label("flash_load_ext")
    a.ldrb_i(1, 0, 2)                    # orig: settings[6] = ID
    a.strb_i(1, 2, 6)
    a.ldrb_i(0, 0, 3)                    # orig: settings[7] = F8 COLOR
    a.strb_i(0, 2, 7)
    a.ldr_lbl(0, "lit_rec0f")            # 0x2000044F (RECORD_BUF + 0x0F)
    a.ldrb_i(0, 0, 0)
    a.lsrs_i(1, 0, 6)                    # 魔数 top2 == 0b10 (0x80..0xBF)
    a.cmp_imm(1, 2)
    a.branch("bne", "fle_def")
    a.lsrs_i(1, 0, 4)
    a.lsls_i(1, 1, 30)
    a.lsrs_i(1, 1, 30)                   # (b >> 4) & 3 -> F9 KEY (0..2)
    a.cmp_imm(1, 2)
    a.branch("bhi", "fle_def")
    a.strb_i(1, 2, 8)
    a.lsls_i(0, 0, 28)
    a.lsrs_i(0, 0, 28)                   # b & 0x0F
    a.adds_i(0, 0, 1)                    # 1..16 -> EXT_GRP
    a.strb_i(0, 2, 9)
    a.bx_lr()
    a.label("fle_def")
    a.movs(0, 0)
    a.strb_i(0, 2, 8)
    a.strb_i(0, 2, 9)
    a.bx_lr()

    if use_1024 and not use_od11:
        # 1) - 键 M 粗调 (+0x0A) 钳位至 0x64 (0x080046D6)，不干扰 Multi r2=0x50
        a.label("dec_coarse_clamp")
        a.cmp_imm(1, 0x64)
        a.branch("bls", "dcc_ok")
        a.movs(1, 0x64)
        a.label("dcc_ok")
        a.strb_r(1, 0, 3)
        a.bx_lr()

    if use_1024 or use_od11:
        # 2) M 脉宽查表 (0x08006044)：3 硬件版本共用，完整支持原版 F8 COLOR (CT_162) + TTL_101 + 1.1/1(8500µs)
        a.label("m_pulse_101")
        a.ldr_lbl(1, "lit_mode_grp")     # 0x200001A1 (+8 = legacy_grp)
        a.ldrb_i(1, 1, 8)
        a.ldr_lbl(0, "lit_mpwr")         # 0x200001CC
        a.ldrb_r(0, 0, 1)                # M_power[grp]
        a.cmp_imm(0, max_pwr)
        a.branch("bls", "mp_ok")
        a.movs(0, max_pwr)
        a.label("mp_ok")
        a.movs(1, max_pwr)
        a.subs_r(0, 1, 0)                # idx = max_pwr - pwr (0..max_pwr)
        a.ldr_lbl(1, "lit_diag")         # 0x200001D8
        a.strb_i(0, 1, 0)
        a.label("mp_od11_chk")
        a.ldr_lbl(2, "lit_settings")     # 0x2000048C
        if use_od11:
            a.cmp_imm(0, max_pwr)
            a.branch("bne", "mp_ct_chk")
            a.ldrb_i(1, 2, OD11_FLAG_IDX)
            a.cmp_imm(1, 0)
            a.branch("beq", "mp_ct_chk")
            a.movs(0, 0x21)
            a.lsls_i(0, 0, 8)
            a.adds_i8(0, 0x34)           # (0x21 << 8) + 0x34 = 8500 µs
            a.bx_lr()
            a.label("mp_ct_chk")
        # 完整保留原版 F8 稳定色温 (settings[7]==1 且 !HSS): 1/256..1/1 查各版本原版 CT_162，1/512..1/1024 安全回落 TTL_101
        a.ldrb_i(1, 2, 7)                # settings[7] = F8 COLOR
        a.cmp_imm(1, 1)
        a.branch("bne", "mp_tbl")
        a.ldr_lbl(1, "lit_mode_grp")     # 0x200001A1 (g_mode, bit4=HSS)
        a.ldrb_i(1, 1, 0)
        a.lsls_i(1, 1, 27)
        a.branch("bmi", "mp_tbl")
        if use_1024:
            a.cmp_imm(0, 20)
            a.branch("blo", "mp_tbl")
            a.subs_i8(0, 20)
        a.ldr_lbl(1, "lit_tbl_ptrs")     # 0x2000015C (+0 = CT_162)
        a.ldr_i(1, 1, 0)
        a.lsls_i(0, 0, 2)
        a.adds_r(0, 0, 1)
        a.ldrh_i(0, 0, 2)
        a.bx_lr()
        a.label("mp_tbl")
        if not use_1024:
            a.adds_i8(0, 20)             # 256 基数对应 TTL_101[20+idx]
        a.ldr_lbl(1, "lit_tbl_ptrs")     # 0x2000015C (+4 = TTL_101)
        a.ldr_i(1, 1, 4)
        a.lsls_i(0, 0, 1)
        a.ldrh_r(0, 1, 0)
        a.cmp_imm(0, min_us)             # IGBT 最短脉宽下限保护 (>= 61 / 91 µs)
        a.branch("bhs", "mp_ret")
        a.movs(0, min_us)
        a.label("mp_ret")
        a.bx_lr()

        # 2b) t0.1 脉宽查表 (0x08004B0E)：复用 mp_od11_chk（原版 F8 CT + TTL_101 + 1.1/1）
        a.label("t01_pulse_101")
        a.cmp_imm(0, max_pwr)
        a.branch("bls", "mp_od11_chk")
        a.movs(0, 0)
        a.branch("b", "mp_od11_chk")

        # 3) M 功率分母解码 (0x08004E6E)
        a.label("m_disp_dec")
        a.push([4], lr=True)
        if use_od11:
            a.cmp_imm(0, max_q)
            a.branch("bne", "md_slash")
            a.ldr_lbl(3, "lit_settings")
            a.ldrb_i(3, 3, OD11_FLAG_IDX)
            a.cmp_imm(3, 0)
            a.branch("bne", "md_od11")
        a.branch("b", "md_slash")
        if use_od11:
            a.label("md_od11")
            a.movs(0, 1)
            a.movs(1, 0x12)
            a.bl(0x08008EAC)             # digMain1 = '1'
            a.movs(0, 0)
            a.movs(1, 0x11)
            a.bl(SEG_SET_FN)             # 小数点 (SEG 17, COM 0)
            a.movs(0, 1)
            a.movs(1, 0x10)
            a.bl(0x08008F18)             # digMain2 = '1'
            a.pop([4, 5], pc=False)
            a.ldr_lbl(3, "lit_done_4eba")
            a.bx(3)
        a.label("md_slash")
        if not use_1024:
            a.adds_i(0, 0, 2)            # 256 基数 -> 2..10
        a.cmp_imm(0, 10)
        a.branch("bls", "md_ok")
        a.movs(0, 10)
        a.label("md_ok")
        a.mov(4, 0)
        a.movs(0, 3)
        a.movs(1, 0x16)
        a.bl(SEG_SET_FN)                 # 点亮 "1/" (SEG 22, COM 3)
        a.lsls_i(2, 4, 1)
        a.adds_r(2, 2, 4)
        a.adr_lbl(3, "tbl_denom")
        a.adds_r(3, 3, 2)
        a.ldrb_i(0, 3, 0)
        a.ldrb_i(7, 3, 1)
        a.ldrb_i(5, 3, 2)
        a.pop([4], pc=True)

    if use_od11:
        # 5b) - 键 M 模式 (0x080046B8): 1.1/1 -> 1/1 -> 1/2+0.9...
        a.label("m_key_dec_od11")
        a.ldr_lbl(2, "lit_settings")
        a.ldrb_r(1, 0, 3)                # pwr = M[grp]
        a.cmp_imm(1, 0xFF)
        a.branch("bne", "mkd_not_off")
        a.movs(1, max_pwr)               # OFF -> max_pwr, OD11=0
        a.branch("b", "mkd_store_clr")
        a.label("mkd_not_off")
        a.cmp_imm(1, 0)
        a.branch("bne", "mkd_step")
        a.ldrb_i(1, 2, OD11_FLAG_IDX)    # pwr == 0: 若 OD11!=0 则仅清 OD11=0 回到标准 1/1
        a.cmp_imm(1, 0)
        a.branch("beq", "mkd_one_zero")
        a.movs(1, 0)
        a.strb_i(1, 2, OD11_FLAG_IDX)
        a.bx_lr()
        a.label("mkd_one_zero")
        a.movs(1, 0)
        a.label("mkd_step")
        a.ldrh_i(2, 4, 0x2E)
        a.cmp_imm(2, 0x20)               # 粗调 (-1EV)
        a.branch("beq", "mkd_coarse")
        a.cmp_imm(1, max_pwr)
        a.branch("bhs", "mkd_cap")
        a.adds_i(1, 1, 1)
        a.branch("b", "mkd_store_clr")
        a.label("mkd_coarse")
        a.adds_i8(1, 10)
        a.uxtb(1, 1)
        a.cmp_imm(1, max_pwr)
        a.branch("bls", "mkd_store_clr")
        a.label("mkd_cap")
        a.movs(1, max_pwr)
        a.label("mkd_store_clr")
        a.strb_r(1, 0, 3)
        a.ldr_lbl(2, "lit_settings")
        a.movs(1, 0)
        a.strb_i(1, 2, OD11_FLAG_IDX)
        a.bx_lr()

        # 5c) + 键 M 模式 (0x08008460): 1/2+0.9 -> 1/1 -> 1.1/1
        a.label("m_key_inc_od11")
        a.ldrb_r(1, 0, 5)                # pwr = M[grp]
        a.ldr_lbl(2, "lit_settings")
        a.cmp_imm(1, 0xFF)
        a.branch("bne", "mki_not_off")
        a.movs(1, max_pwr)               # OFF -> max_pwr, OD11=0
        a.strb_r(1, 0, 5)
        a.movs(1, 0)
        a.strb_i(1, 2, OD11_FLAG_IDX)
        a.bx_lr()
        a.label("mki_not_off")
        a.cmp_imm(1, 0)
        a.branch("bne", "mki_below")
        a.movs(1, 1)                     # pwr==0 (1/1 或 1.1/1) 按 + 置/留 OD11_FLAG=1
        a.strb_i(1, 2, OD11_FLAG_IDX)
        a.bx_lr()
        a.label("mki_below")
        a.movs(3, 0)
        a.strb_i(3, 2, OD11_FLAG_IDX)    # 所有 pwr>0 均清 OD11_FLAG=0，绝不跳过 1/1
        a.cmp_imm(1, max_pwr)
        a.branch("bls", "mki_clamped")
        a.movs(1, max_pwr)
        a.label("mki_clamped")
        a.ldrh_i(3, 4, 0x2E)
        a.cmp_imm(3, 0x20)
        a.branch("beq", "mki_coarse")
        a.subs_i(1, 1, 1)
        a.strb_r(1, 0, 5)
        a.bx_lr()
        a.label("mki_coarse")
        a.cmp_imm(1, 10)
        a.branch("bhs", "mki_c10")
        a.movs(1, 0)                     # 1..9 粗调钳位到标准 1/1 (pwr=0, OD11=0)
        a.strb_r(1, 0, 5)
        a.bx_lr()
        a.label("mki_c10")
        a.subs_i8(1, 10)
        a.strb_r(1, 0, 5)
        a.bx_lr()

    if ui_redesign:
        # 6) display_task 尾部刷屏钩子 (0x08009266)：F9 KEY/Ar(1/2) 点亮独立 C.Fn(0,1)；抗重放告警时绘制 AtK
        a.label("ui_key_indicator")
        a.push([], lr=True)
        a.ldr_lbl(0, "lit_mode_grp")     # 0x200001A1 (+6 = cfn_act 0x200001A7)
        a.ldrb_i(0, 0, 6)
        a.cmp_imm(0, 0)
        a.branch("bne", "uki_flush")
        a.ldr_lbl(0, "lit_stdby")        # 0x2000023F
        a.ldrb_i(0, 0, 0)
        a.cmp_imm(0, 1)
        a.branch("beq", "uki_flush")
        a.ldr_lbl(0, "lit_settings")     # 0x2000048C (+8 = F9 KEY 0x20000494)
        a.ldrb_i(0, 0, 8)
        a.cmp_imm(0, 0)
        a.branch("beq", "uki_atk")
        a.movs(0, 1)                     # COM 1
        a.movs(1, 0)                     # SEG 0 = 独立 C.Fn 图标（与 F8 COLOR 28,1 零冲突）
        a.bl(SEG_SET_FN)
        a.label("uki_atk")
        if ar_atk_ui_addr is not None:
            a.ldr_lbl(0, "lit_lcd_buf")
            a.bl(ar_atk_ui_addr)
        a.label("uki_flush")
        a.movs(0, 0)
        a.ldr_lbl(1, "lit_lcd_buf")      # 0x20000430
        a.movs(2, 0x10)
        a.bl(LCD_FLUSH_FN)
        a.pop([], pc=True)

    a.align4_zero()
    a.label("lit_settings")
    a.word(SETTINGS_BASE)                # 0x2000048C ([+7]=F8, [+8]=F9 KEY, [+9]=EXT_GRP, [+11]=OD11)
    a.label("lit_mode_grp")
    a.word(0x200001A1)                   # +0=g_mode, +6=cfn_act, +8=legacy_grp
    a.label("lit_rec0f")
    a.word(RECORD_BUF + 0x0F)            # 0x2000044F
    if use_1024 or use_od11:
        a.label("lit_mpwr")
        a.word(0x200001CC)
        a.label("lit_diag")
        a.word(0x200001D8)
        a.label("lit_tbl_ptrs")
        a.word(0x2000015C)               # +0=CT_162, +4=TTL_101
        a.label("lit_done_4eba")
        a.word(0x08004EBA | 1)
        a.label("tbl_denom")
        a.raw(bytes([
            0, 2, 4,  5, 1, 2,  2, 5, 6,  1, 2, 8,  6, 4, 0,  3, 2, 0,
            1, 6, 0,  8, 0, 0,  4, 0, 0,  2, 0, 0,  1, 0, 0,
        ]))
        a.align4_zero()
    if ui_redesign:
        a.label("lit_stdby")
        a.word(0x2000023F)
        a.label("lit_lcd_buf")
        a.word(LCD_BUF)

    blob = a.finish()
    assert len(blob) <= CAVE_MAX, (len(blob), CAVE_MAX)
    return blob, dict(a.labels)


def _build_hss_inplace() -> bytes:
    """原位改写 0x08006004..0x08006043 (<=64 B)：101 项 HSS_202 查表 + 越界钳位（无栈开销）。"""
    a = _Asm(HSS_LOOKUP_FN)
    a.ldr_lbl(1, "lit_grp")              # 0x200001A9
    a.ldrb_i(1, 1, 0)
    a.ldr_lbl(2, "lit_mpwr")             # 0x200001CC (+12 = 0x200001D8 diag)
    a.ldrb_r(0, 2, 1)
    a.cmp_imm(0, 0x64)
    a.branch("bls", "hs_ok")
    a.movs(0, 0x64)
    a.label("hs_ok")
    a.movs(1, 0x64)
    a.subs_r(0, 1, 0)
    a.strb_i(0, 2, 12)                   # 0x200001D8 = idx
    a.ldr_lbl(1, "lit_hss_ptr")          # 0x20000168 (HSS_202)
    a.ldr_i(1, 1, 0)
    a.lsls_i(0, 0, 1)
    a.ldrh_r(0, 1, 0)
    a.ldr_lbl(2, "lit_hss_hi")           # 0x200001FA (+16 = 0x2000020A lo)
    a.uxtb(3, 0)
    a.strh_i(3, 2, 16)                   # *(u16*)0x2000020A = lo
    a.lsrs_i(0, 0, 8)
    a.strh_i(0, 2, 0)                    # *(u16*)0x200001FA = hi
    a.bx_lr()
    a.align4_zero()
    a.label("lit_grp")
    a.word(0x200001A9)
    a.label("lit_mpwr")
    a.word(0x200001CC)
    a.label("lit_hss_ptr")
    a.word(0x20000168)
    a.label("lit_hss_hi")
    a.word(0x200001FA)
    blob = a.finish()
    assert len(blob) <= len(HSS_ORIG), (len(blob), len(HSS_ORIG))
    return blob


def _build_cave3(unlock_1024: bool, overdrive_11: bool) -> tuple[bytes, dict[str, int]]:
    """在 LEVEL_LOOKUP 重定向后的死区 CAVE3 0x0800604C (<=72 B) 生成 flash_clamp_m + rf_clamp_od11。"""
    use_1024 = bool(unlock_1024)
    use_od11 = bool(overdrive_11)
    max_pwr = 0x64 if use_1024 else 0x50
    a = _Asm(CAVE3_BASE)

    if use_1024:
        # Flash 载入 M 功率钳位至 0x64 (0x0800ABCA)，保留 r2=0x50 给 Multi 校验
        a.label("flash_clamp_m")
        a.cmp_imm(3, 0x64)
        a.branch("bls", "fcm_ok")
        a.movs(3, 0x64)
        a.strb_r(3, 1, 4)
        a.label("fcm_ok")
        a.bx_lr()

        # F8 COLOR HV 电压查表索引防下溢 (0x080059AA): pwr>0x50 钳位至 0x50 -> CT[0] 安全电压
        a.label("ct_idx_clamp")
        a.cmp_imm(0, 0x50)
        a.branch("bls", "cic_ok")
        a.movs(0, 0x50)
        a.label("cic_ok")
        a.movs(1, 0x50)
        a.subs_r(0, 1, 0)
        a.bx_lr()

    if use_od11:
        # RF 远程 M 功率 (0x0800B074): 0xFE->(0,OD11=1), 0..max/0xFF->(r2,OD11=0)
        a.label("rf_clamp_od11")
        a.ldr_lbl(1, "lit_mpwr3")        # 0x200001CC
        a.ldr_lbl(3, "lit_od11_3")       # 0x20000497
        a.cmp_imm(2, RF_OD11_CODE)
        a.branch("bne", "rfo_norm")
        a.movs(2, 0)
        a.strb_r(2, 1, 0)
        a.movs(2, 1)
        a.strb_i(2, 3, 0)
        a.bx_lr()
        a.label("rfo_norm")
        a.cmp_imm(2, max_pwr)
        a.branch("bls", "rfo_store")
        a.cmp_imm(2, 0xFF)
        a.branch("bne", "rfo_ret")
        a.label("rfo_store")
        a.strb_r(2, 1, 0)
        a.movs(2, 0)
        a.strb_i(2, 3, 0)
        a.label("rfo_ret")
        a.bx_lr()

        a.align4_zero()
        a.label("lit_mpwr3")
        a.word(0x200001CC)
        a.label("lit_od11_3")
        a.word(OD11_FLAG_ADDR)

    blob = a.finish()
    assert len(blob) <= CAVE3_MAX, (len(blob), CAVE3_MAX)
    return blob, dict(a.labels)


def _build_cave2(f9_ar_draw_addr: int | None = None) -> tuple[bytes, dict[str, int]]:
    """在 rev0 M_162 无损代码洞 CAVE2 0x0800CCFC (<=160 B) 生成 16 组 + C.Fn F9(OFF/On/Ar) 分发 + F8 CT HV 防下溢。"""
    a = _Asm(CAVE2_BASE)

    # 1) gr_cycle_16(r0=0x20000190): 保留 r0/r1，循环 EXT_GRP(1..16: A..F,0..9)，钳位 legacy_grp([r0,#0x19])<=5
    a.label("gr_cycle_16")
    a.ldr_lbl(3, "lit_ext2")
    a.ldrb_i(2, 3, 0)
    a.cmp_imm(2, 0)
    a.branch("beq", "gr_fb")
    a.cmp_imm(2, 16)
    a.branch("bls", "gr_inc")
    a.label("gr_fb")
    a.ldrb_i(2, 0, 0x19)
    a.label("gr_inc")
    a.adds_i(2, 2, 1)
    a.cmp_imm(2, 16)
    a.branch("bls", "gr_sto")
    a.movs(2, 1)
    a.label("gr_sto")
    a.strb_i(2, 3, 0)
    a.cmp_imm(2, 5)
    a.branch("bls", "gr_leg")
    a.movs(2, 5)
    a.label("gr_leg")
    a.strb_i(2, 0, 0x19)
    a.bx_lr()

    # 2) grp_disp_16(r4=legacy_grp): 返回 r0=(ext+9)&0x0F 供 0x08008AB4 原生 10 段表渲染 A..F, 0..9
    a.label("grp_disp_16")
    a.ldr_lbl(0, "lit_ext2")
    a.ldrb_i(0, 0, 0)
    a.cmp_imm(0, 0)
    a.branch("beq", "gd_fb")
    a.cmp_imm(0, 16)
    a.branch("bls", "gd_ok")
    a.label("gd_fb")
    a.mov(0, 4)
    a.label("gd_ok")
    a.adds_i8(0, 9)
    a.lsls_i(0, 0, 28)
    a.lsrs_i(0, 0, 28)
    a.bx_lr()

    # 3) rf_grp_match16(r3=pkt_grp, [sp]=legacy_grp): 保留 r1/r2/r3，返回 r0=0x50 或 (ext+9)&0x0F
    a.label("rf_grp_match16")
    a.cmp_imm(3, 0x50)
    a.branch("bne", "rfg_chk")
    a.movs(0, 0x50)
    a.bx_lr()
    a.label("rfg_chk")
    a.ldr_lbl(0, "lit_ext2")
    a.ldrb_i(0, 0, 0)
    a.cmp_imm(0, 0)
    a.branch("beq", "rfg_fb")
    a.cmp_imm(0, 16)
    a.branch("bls", "gd_ok")
    a.label("rfg_fb")
    a.ldr_sp(0, 0)
    a.branch("b", "gd_ok")

    # 4) cfn_f9_dispatch (0x0800400A): item==7 保持原版 F8 COLOR；item==8 渲染 F9(无线图标+OFF/On/Ar)
    a.label("cfn_f9_dispatch")
    a.cmp_imm(0, 7)
    a.branch("bne", "cf9_chk8")
    a.bx_lr()
    a.label("cf9_chk8")
    a.cmp_imm(0, 8)
    a.branch("bne", "cf9_exit")
    a.movs(0, 0)                         # COM 0
    a.movs(1, 0x1F)                      # SEG 31 = 无线天线图标
    a.bl(SEG_SET_FN)
    a.ldrb_i(0, 5, 0)                    # [r5] = UI_CHANGE
    a.cmp_imm(0, 1)
    a.branch("bne", "cf9_val")
    a.ldrb_i(0, 6, 5)                    # 编辑闪烁相位 ([r6, #5])
    a.cmp_imm(0, 0)
    a.branch("beq", "cf9_exit")
    a.label("cf9_val")
    a.ldrb_i(0, 4, 8)                    # settings[8] = F9 KEY (0=OFF, 1=On, 2=Ar)
    a.cmp_imm(0, 0)
    a.branch("beq", "cf9_off")
    if f9_ar_draw_addr is not None:
        a.cmp_imm(0, 2)
        a.branch("bne", "cf9_on")
        a.bl(f9_ar_draw_addr)            # 渲染 'A'+'r' 并 pop {r3-r7, pc}
        a.label("cf9_on")
    a.ldr_lbl(3, "lit_cfn_on")
    a.bx(3)
    a.label("cf9_off")
    a.ldr_lbl(3, "lit_cfn_off")
    a.bx(3)
    a.label("cf9_exit")
    a.ldr_lbl(3, "lit_cfn_exit")
    a.bx(3)

    a.align4_zero()
    a.label("lit_ext2")
    a.word(EXT_GRP_ADDR)
    a.label("lit_cfn_on")
    a.word(0x08004222 | 1)
    a.label("lit_cfn_off")
    a.word(0x08004230 | 1)
    a.label("lit_cfn_exit")
    a.word(0x0800406C | 1)

    blob = a.finish()
    assert len(blob) <= CAVE2_MAX, (len(blob), CAVE2_MAX)
    return blob, dict(a.labels)


def _build_ar_dig_block(pktlen_addr: int) -> tuple[bytes, dict[str, int]]:
    """折叠 dig1/dig2/dig3 (0x08008C90..0x08008DD3, 324 B) 并嵌入 SPECK-64/128、频偏收尾、SYNC0 模式同步与 Ar/AtK UI。"""
    labels: dict[str, int] = {}

    # Sub-block 1 (0x08008C90..0x08008CFB, 108 B): dig1 + dig_common + ar_write_sync0_and_mode
    s1 = _Asm(DIG_BLOCK_BASE)
    s1.label("dig1")
    s1.adr_lbl(2, "tbl_12")
    s1.branch("b", "dig_common")
    s1.label("dig_common")
    s1.push([4, 5, 6, 7], lr=True)
    s1.mov(6, 1)                         # seg
    s1.mov(7, 2)                         # bit->(com<<1)|add_seg table
    s1.lsls_i(0, 0, 27)
    s1.lsrs_i(0, 0, 27)                  # ch & 31
    s1.ldr_lbl(1, "lit_7seg")
    s1.ldrb_r(4, 1, 0)                   # bitmap
    s1.movs(5, 0)
    s1.label("dc_lp")
    s1.lsrs_i(4, 4, 1)                   # C = bit i
    s1.branch("bcc", "dc_nx")
    s1.ldrb_r(0, 7, 5)
    s1.movs(1, 1)
    s1.ands(1, 0)
    s1.adds_r(1, 1, 6)
    s1.uxtb(1, 1)
    s1.lsrs_i(0, 0, 1)
    s1.bl(SEG_SET_FN)
    s1.label("dc_nx")
    s1.adds_i(5, 5, 1)
    s1.cmp_imm(5, 8)
    s1.branch("blo", "dc_lp")
    s1.pop([4, 5, 6, 7], pc=True)

    # ar_write_sync0_and_mode(r1 = sync0): 写 SYNC0 + PKTCTRL0(0x40/0x00) + PKTLEN(12/4) + SetChannel(cur_ch)
    s1.label("ar_write_sync0_and_mode")
    s1.push([4], lr=True)
    s1.movs(0, 5)
    s1.bl(HELPER_REG_WRITE)
    s1.ldr_lbl(4, "lit_set1")
    s1.ldrb_i(4, 4, FLAG_IDX)
    s1.movs(1, 0)
    s1.cmp_imm(4, KEY_FLAG_AR_VALUE)
    s1.branch("bne", "asm_w8")
    s1.movs(1, antireplay.CC2500_WHITE_DATA_BIT)
    s1.label("asm_w8")
    s1.movs(0, 8)
    s1.bl(HELPER_REG_WRITE)
    s1.bl(pktlen_addr)
    s1.ldr_lbl(0, "lit_ch1")
    s1.ldrb_i(0, 0, 0)
    s1.bl(SETCH_FN)
    s1.pop([4], pc=True)

    s1.align4_zero()
    s1.label("tbl_12")
    s1.raw(bytes([7, 5, 3, 1, 0, 6, 4, 2]))
    s1.label("lit_7seg")
    s1.word(SEG7_TBL_ADDR)
    s1.label("lit_set1")
    s1.word(SETTINGS_BASE)
    s1.label("lit_ch1")
    s1.word(CUR_CH_ADDR)
    b1 = s1.finish()
    assert len(b1) <= 108, len(b1)
    b1 += b"\x00" * (108 - len(b1))
    labels.update(s1.labels)

    # Sub-block 2 (0x08008CFC..0x08008D67, 108 B): dig2 + speck64_128_enc(88B) + ar_f9_draw_ar(18B)
    s2 = _Asm(DIG_BLOCK_BASE + 108)
    s2.label("dig2")
    s2.b_abs(DIG_BLOCK_BASE)             # b dig1
    s2.label("speck_enc")
    s2.raw(antireplay.emit_speck64_128_thumb1())
    s2.label("ar_f9_draw_ar")
    s2.movs(1, 3)
    s2.movs(0, 0x0A)                     # 'A'
    s2.bl(DIG_BLOCK_BASE)
    s2.movs(1, 5)
    s2.movs(0, 0x1F)                     # 'r' (SEG7_TBL[0x1F]=0x60)
    s2.bl(DIG_BLOCK_BASE)
    s2.pop([3, 4, 5, 6, 7], pc=True)     # 与 CFN_RENDER 尾栈帧一致
    b2 = s2.finish()
    assert len(b2) <= 108, len(b2)
    b2 += b"\x00" * (108 - len(b2))
    labels.update(s2.labels)

    # Sub-block 3 (0x08008D68..0x08008DD3, 108 B): dig3 + ar_write_freq_and_cal + ar_main_atk_ui
    s3 = _Asm(DIG_BLOCK_BASE + 216)
    s3.label("dig3")
    s3.adr_lbl(2, "tbl_3")
    s3.b_abs(labels["dig_common"])

    # ar_write_freq_and_cal(r5 = 24-bit FREQ2:1:0): 写 0x0D/0x0E/0x0F + delay(20) + SCAL(0x33) + delay(1000)
    s3.label("ar_write_freq_and_cal")
    s3.push([4], lr=True)
    s3.lsls_i(5, 5, 8)
    s3.movs(4, 0x0D)
    s3.label("awf_lp")
    s3.lsrs_i(1, 5, 24)
    s3.mov(0, 4)
    s3.bl(HELPER_REG_WRITE)
    s3.lsls_i(5, 5, 8)
    s3.adds_i(4, 4, 1)
    s3.cmp_imm(4, 0x10)
    s3.branch("blo", "awf_lp")
    s3.movs(0, 0x14)
    s3.bl(HELPER_DELAY)
    s3.movs(0, 0x33)
    s3.bl(HELPER_STROBE)
    s3.movs(0, 0x7D)
    s3.lsls_i(0, 0, 3)
    s3.bl(HELPER_DELAY)
    s3.pop([4], pc=True)

    # ar_main_atk_ui(r0 = LCD_BUF): 若 AR_STATE.atk_alarm!=0，清底行 3 位并写入验证过的 "AtK"(07 e7 1e 60) + 无线天线(0x08@+15)
    s3.label("ar_main_atk_ui")
    s3.ldr_lbl(1, "lit_ar3")
    s3.ldrb_i(1, 1, 0)                   # atk_alarm (AR_STATE_BASE + 32)
    s3.cmp_imm(1, 0)
    s3.branch("beq", "ama_ret")
    s3.ldrb_i(1, 0, 1); s3.lsrs_i(1, 1, 4); s3.lsls_i(1, 1, 4); s3.adds_i(1, 1, 0x07); s3.strb_i(1, 0, 1)
    s3.movs(1, 0xE7); s3.strb_i(1, 0, 2)
    s3.movs(1, 0x1E); s3.strb_i(1, 0, 3)
    s3.ldrb_i(1, 0, 4); s3.lsls_i(1, 1, 28); s3.lsrs_i(1, 1, 28); s3.adds_i8(1, 0x60); s3.strb_i(1, 0, 4)
    s3.ldrb_i(1, 0, 15); s3.movs(2, 0x08); s3.orrs(1, 2); s3.strb_i(1, 0, 15)
    s3.label("ama_ret")
    s3.bx_lr()

    s3.align4_zero()
    s3.label("tbl_3")
    s3.raw(bytes([7, 5, 3, 1, 0, 4, 2, 0]))
    s3.label("lit_ar3")
    s3.word(AR_STATE_BASE + 32)
    b3 = s3.finish()
    assert len(b3) <= 108, len(b3)
    b3 += b"\x00" * (108 - len(b3))
    labels.update(s3.labels)

    blob = b1 + b2 + b3
    assert len(blob) == DIG_BLOCK_SIZE
    return blob, labels


def _build_ar_cc_block(key: int, speck_addr: int) -> tuple[bytes, dict[str, int]]:
    """折叠 CC2500_Init (0x0800C230, 432 B) 并嵌入 12B SPECK 验签/滑动窗/双帧重同步/0x1A 封堵引擎。"""
    a = _Asm(CC_INIT_FN)

    # 1) 折叠版 CC2500_Init：冷启动魔数保护清零 AR_STATE（热重调保活 last_ctr）+ 47 寄存器循环 + PATABLE/SCAL/SPWD
    a.label("cc2500_init")
    a.push([3, 4, 5], lr=True)
    a.ldr_lbl(4, "lit_ar")
    a.ldr_i(1, 4, 36)                    # 读取冷启动魔数 AR_STATE+36
    a.movs(0, 0xA5)
    a.lsls_i(0, 0, 24)
    a.adds_i8(0, 0x5A)                   # 32-bit 冷启动魔数 0xA500005A
    a.cmp_reg(1, 0)
    a.branch("beq", "ci_skip")           # 运行中重调 CC2500_Init -> 保活 last_ctr/cand_ctr!
    a.str_i(0, 4, 36)
    a.mov(3, 4)
    a.adds_i8(3, 16)
    a.movs(0, 0)
    a.mvns(1, 0)
    a.movs(5, 16)
    a.label("ci_clr")
    a.subs_i8(5, 4)
    a.str_r(0, 4, 5)
    a.str_r(1, 3, 5)
    a.branch("bne", "ci_clr")
    a.strb_i(0, 3, 16)                   # atk_alarm = 0
    a.label("ci_skip")
    a.adr_lbl(5, "tbl_cc")
    a.movs(4, 0)
    a.label("ci_lp")
    a.ldrb_r(1, 5, 4)
    a.mov(0, 4)
    a.bl(HELPER_REG_WRITE)
    a.adds_i(4, 4, 1)
    a.cmp_imm(4, 47)
    a.branch("blo", "ci_lp")
    a.movs(0, 0xFE)
    a.str_sp(0, 0)
    a.movs(2, 1)
    a.emit(_h(0x4669))                   # mov r1, sp
    a.movs(0, 0x7E)
    a.bl(CC_WBURST_FN)
    a.movs(0, 0x33)
    a.bl(HELPER_STROBE)
    a.movs(4, 0x7D)
    a.lsls_i(4, 4, 3)
    a.mov(0, 4)
    a.bl(HELPER_DELAY)
    a.movs(0, 0x39)
    a.bl(HELPER_STROBE)
    a.mov(0, 4)
    a.bl(HELPER_DELAY)
    a.pop([3, 4, 5], pc=True)

    # 2) ar_rx_packet(r0=rx_buf, r1=4): F9!=2 尾跳原版 4B RxPacket；F9==2 执行 12B SPECK+MAC+W=4096+KeeLoq
    a.label("ar_rx_packet")
    a.ldr_lbl(2, "lit_set")
    a.ldrb_i(2, 2, FLAG_IDX)
    a.cmp_imm(2, KEY_FLAG_AR_VALUE)
    a.branch("beq", "ar_do")
    a.b_abs(CC_RXPKT_FN)
    a.label("ar_do")
    a.push([4, 5, 6, 7], lr=True)
    a.mov(4, 0)
    a.sub_sp(20)
    a.emit(_h(0x4668))                   # mov r0, sp
    a.movs(1, antireplay.SECURE_PKTLEN)
    a.bl(CC_RXPKT_FN)
    a.ldr_sp(6, 4)                       # w1 = (meta<<24) | ctr24
    a.movs(1, 24)
    a.rors(6, 1)                         # r6 = x1 = (ctr24<<8) | meta
    a.str_sp(6, 12)
    a.ldr_lbl(1, "lit_ch")
    a.ldrb_i(1, 1, 0)
    a.adds_i(1, 1, 1)                    # ch = cur_ch + 1 (1..32)
    a.lsls_i(1, 1, 8)
    a.ldr_lbl(2, "lit_set")
    a.ldrb_i(2, 2, ID_IDX)               # rf_id (0..99)
    a.orrs(1, 2)
    a.lsls_i(1, 1, 8)
    a.adds_i8(1, 0xA5)
    a.lsls_i(1, 1, 8)
    a.adds_i8(1, 0x5A)                   # y1 = (ch<<24)|(rf_id<<16)|0xA55A
    a.str_sp(1, 16)
    a.add_sp_imm(0, 12)
    a.adr_lbl(1, "tbl_k128")
    a.bl(speck_addr)
    a.ldr_sp(2, 12)                      # ks_hi
    a.ldr_sp(7, 16)                      # ks_lo (KS4)
    a.ldr_sp(3, 0)                       # c_word
    a.eors(2, 3)                         # x2 = ks_hi ^ c_word
    a.mov(3, 7)
    a.eors(3, 6)                         # y2 = ks_lo ^ x1
    a.str_sp(2, 12)
    a.str_sp(3, 16)
    a.add_sp_imm(0, 12)
    a.adr_lbl(1, "tbl_k128")
    a.bl(speck_addr)
    a.ldr_sp(0, 12)
    a.ldr_sp(1, 16)
    a.eors(0, 1)                         # want_tag = tag_hi ^ tag_lo
    a.ldr_sp(1, 8)                       # rx_tag
    a.lsrs_i(5, 6, 8)                    # rx_ctr (24-bit)
    a.lsls_i(2, 6, 30)
    a.lsrs_i(2, 2, 28)                   # slot_off = (tx_id & 3) * 4
    a.ldr_lbl(6, "lit_ar")
    a.mov(3, 6)
    a.adds_i8(3, 16)                     # r3 = &cand_ctr[0]
    a.cmp_reg(0, 1)
    a.branch("bne", "ar_atk")
    # 24-bit 顶格防永锁拦截 (rx_ctr >= 0xFFFF00 -> 清 cand + 置 ATK 拒收)
    a.lsrs_i(0, 5, 8)
    a.adds_i8(0, 1)
    a.lsrs_i(0, 0, 16)
    a.branch("bne", "ar_rep")
    a.ldr_r(0, 6, 2)                     # prev = last_ctr[slot]
    a.cmp_reg(5, 0)
    a.branch("bls", "ar_rep")
    a.subs_r(1, 5, 0)
    a.subs_i(1, 1, 1)
    a.lsrs_i(1, 1, 12)                   # 1 <= diff <= 4096
    a.branch("beq", "ar_acc")
    a.ldr_r(0, 3, 2)                     # cand = cand_ctr[slot]
    a.adds_i(0, 0, 1)                    # cand + 1 (0xFFFFFFFF -> 0, 永不等于 rx_ctr>=1)
    a.cmp_reg(5, 0)
    a.branch("beq", "ar_acc")
    a.str_r(5, 3, 2)                     # cand_ctr[slot] = rx_ctr (KeeLoq 第 1 帧挂起)
    a.branch("b", "ar_drop")
    a.label("ar_rep")
    a.movs(0, 0)
    a.mvns(0, 0)
    a.str_r(0, 3, 2)
    a.label("ar_atk")
    a.movs(0, 1)
    a.strb_i(0, 3, 16)                   # atk_alarm = 1
    a.label("ar_drop")
    a.movs(0, 0)
    a.strb_i(0, 4, 0)                    # rx_buf[0] = 0 -> 丢弃不引闪
    a.branch("b", "ar_ex")
    a.label("ar_acc")
    a.str_r(5, 6, 2)                     # last_ctr[slot] = rx_ctr
    a.movs(0, 0)
    a.mvns(0, 0)
    a.str_r(0, 3, 2)                     # cand_ctr[slot] = -1
    a.movs(0, 0)
    a.strb_i(0, 3, 16)                   # atk_alarm = 0
    a.ldr_sp(0, 0)
    a.eors(0, 7)                         # plain4 = c_word ^ ks_lo
    a.movs(1, 0)
    a.label("ar_cp")
    a.strb_r(0, 4, 1)
    a.lsrs_i(0, 0, 8)
    a.adds_i(1, 1, 1)
    a.cmp_imm(1, 4)
    a.branch("blo", "ar_cp")
    a.label("ar_ex")
    a.add_sp(20)
    a.pop([4, 5, 6, 7], pc=True)

    # 3) ar_write_pktlen: F9==2 写 PKTLEN=12，否则 4（尾跳 WriteReg）
    a.label("ar_write_pktlen")
    a.ldr_lbl(0, "lit_set")
    a.ldrb_i(0, 0, FLAG_IDX)
    a.movs(1, 4)
    a.cmp_imm(0, KEY_FLAG_AR_VALUE)
    a.branch("bne", "awp_go")
    a.movs(1, antireplay.SECURE_PKTLEN)
    a.label("awp_go")
    a.movs(0, 6)
    a.b_abs(HELPER_REG_WRITE)

    # 4) ar_arm_1a (0x0800AF82): F9==2 拒绝置 0x1A 预备态与 PKTLEN=1
    a.label("ar_arm_1a")
    a.ldr_lbl(0, "lit_set")
    a.ldrb_i(0, 0, FLAG_IDX)
    a.cmp_imm(0, KEY_FLAG_AR_VALUE)
    a.branch("beq", "aa1a_skip")
    a.strb_i(1, 4, 0)
    a.movs(1, 1)
    a.movs(0, 6)
    a.b_abs(HELPER_REG_WRITE)
    a.label("aa1a_skip")
    a.bx_lr()

    # 5) ar_check_1a_ok (0x0800A8B4): 仅当 [r5]==0x1A 且 F9!=2 返回 Z=1；F9==2 恒封堵盲闪绕过
    a.label("ar_check_1a_ok")
    a.ldrb_i(0, 5, 0)
    a.cmp_imm(0, 0x1A)
    a.branch("bne", "ac1a_no")
    a.ldr_lbl(0, "lit_set")
    a.ldrb_i(0, 0, FLAG_IDX)
    a.cmp_imm(0, KEY_FLAG_AR_VALUE)
    a.branch("beq", "ac1a_no")
    a.cmp_reg(0, 0)                      # Z=1
    a.bx_lr()
    a.label("ac1a_no")
    a.movs(0, 1)                         # Z=0
    a.bx_lr()

    a.align4_zero()
    a.label("tbl_k128")
    a.raw(struct.pack("<4I", *antireplay.derive_master_key_128(key)))
    a.label("tbl_cc")
    a.raw(CC_INIT_TBL47)
    a.align4_zero()
    a.label("lit_ar")
    a.word(AR_STATE_BASE)
    a.label("lit_set")
    a.word(SETTINGS_BASE)
    a.label("lit_ch")
    a.word(CUR_CH_ADDR)
    blob = a.finish()
    assert len(blob) <= CC_INIT_SIZE, (len(blob), CC_INIT_SIZE)
    blob += b"\x00" * (CC_INIT_SIZE - len(blob))
    return blob, dict(a.labels)


def _build_setch_block(key: int, freq_cal_addr: int) -> bytes:
    """原位改写 SetChannel (0x0800B508, 64 B)：F9==2 时对 24-bit FREQ2:1:0 施加密钥频偏。"""
    a = _Asm(SETCH_FN)
    a.push([4, 5], lr=True)
    a.lsls_i(4, 0, 27)
    a.lsrs_i(4, 4, 27)                   # ch &= 0x1F (0..31)
    a.ldr_lbl(3, "lit_freq_tbl")
    a.ldrb_r(5, 3, 4)                    # FREQ2
    a.adds_i8(3, 0x20)
    a.ldrb_r(0, 3, 4)                    # FREQ1
    a.lsls_i(5, 5, 8)
    a.orrs(5, 0)
    a.adds_i8(3, 0x20)
    a.ldrb_r(0, 3, 4)                    # FREQ0
    a.lsls_i(5, 5, 8)
    a.orrs(5, 0)                         # r5 = 24-bit FREQ2:1:0
    a.emit(_ldr_lit_here(0, a.here(), LITERAL_FLAG_ADDR))  # 直接复用 SYNC_FUNC+0x30 的 FLAG 字面量！
    a.ldrb_i(0, 0, 0)
    a.cmp_imm(0, KEY_FLAG_AR_VALUE)
    a.branch("bne", "sc_go")
    a.ldr_lbl(0, "lit_fdelta")
    a.adds_r(5, 5, 0)
    a.label("sc_go")
    a.bl(freq_cal_addr)
    a.pop([4, 5], pc=True)
    a.align4_zero()
    a.label("lit_freq_tbl")
    a.word(FREQ_TBL_ADDR)
    a.label("lit_fdelta")
    a.word(antireplay.derive_cc2500_freq_delta(key) & 0xFFFFFFFF)
    blob = a.finish()
    assert len(blob) <= SETCH_SIZE, (len(blob), SETCH_SIZE)
    blob += b"\x00" * (SETCH_SIZE - len(blob))
    return blob


def _resolve_flags(full: bool, options: dict | None) -> tuple[bool, bool, bool, bool]:
    """解析 (unlock_1024, ui_redesign, overdrive_11, anti_replay)；full=False (_core 诊断变体) 时均关闭。"""
    if not full:
        return False, False, False, False
    opts = common.normalize_options(DEVICE, options)
    return (
        bool(opts["unlock_1024"]),
        bool(opts["ui_redesign"]),
        bool(opts["overdrive_11"]),
        bool(opts["anti_replay"]),
    )


def _extra_patch_list(key: int, full: bool, unlock_1024: bool, ui_redesign: bool,
                      overdrive_11: bool = False,
                      anti_replay: bool = False) -> tuple[list[tuple[int, bytes, bytes, str]], int | None]:
    """构造除 SYNC_FUNC 与 ITEM_GATES 之外的全部补丁项，返回 (patches, sync0_mode_addr)。"""
    if not full:
        return [], None
    use_1024 = bool(unlock_1024)
    use_od11 = bool(overdrive_11)
    use_ar = bool(anti_replay)

    ar_cc_blob = b""
    ar_cc_lbl: dict[str, int] = {}
    ar_dig_blob = b""
    ar_dig_lbl: dict[str, int] = {}
    setch_blob = b""
    sync0_mode_addr: int | None = None
    ar_atk_ui_addr: int | None = None
    f9_ar_draw_addr: int | None = None

    if use_ar:
        speck_addr = DIG_BLOCK_BASE + 110  # dig2(2B) 后紧接 88B SPECK-64/128
        ar_cc_blob, ar_cc_lbl = _build_ar_cc_block(key, speck_addr)
        ar_dig_blob, ar_dig_lbl = _build_ar_dig_block(ar_cc_lbl["ar_write_pktlen"])
        assert ar_dig_lbl["speck_enc"] == speck_addr, (hex(ar_dig_lbl["speck_enc"]), hex(speck_addr))
        setch_blob = _build_setch_block(key, ar_dig_lbl["ar_write_freq_and_cal"])
        sync0_mode_addr = ar_dig_lbl["ar_write_sync0_and_mode"]
        ar_atk_ui_addr = ar_dig_lbl["ar_main_atk_ui"]
        f9_ar_draw_addr = ar_dig_lbl["ar_f9_draw_ar"]

    cave_blob, lbl = _build_cave(
        use_1024, ui_redesign, overdrive_11=use_od11, ar_atk_ui_addr=ar_atk_ui_addr
    )
    cave2_blob, lbl2 = _build_cave2(f9_ar_draw_addr=f9_ar_draw_addr)

    flash_save_hook = (
        _h(0xB500)
        + _t_bl(0x080044C6, lbl["flash_save_ext"])
        + _h(0xBD00)
        + b"\x00\xbf"
    )
    assert len(flash_save_hook) == 10

    flash_load_hook = (
        _h(0xB500)
        + _t_bl(0x0800C8CC, lbl["flash_load_ext"])
        + _h(0xBD00)
        + b"\x00\xbf"
    )
    assert len(flash_load_hook) == 10

    gr_hook = (
        _h(0xB500)
        + _t_bl(0x08006134, lbl2["gr_cycle_16"])
        + _h(0x74C1)                     # strb r1, [r0, #0x13]
        + _h(0xBD00)
        + b"\x00\xbf" * 3
    )
    assert len(gr_hook) == 16

    nttl_blob = studio_direct.receive(
        "ad300", NTTL_CAVE_VA, lbl2["rf_grp_match16"], NTTL_STATE_RAM, 0x200001B1
    )
    assert len(nttl_blob) <= 96, len(nttl_blob)
    rf_grp_hook = (
        _t_bl(0x0800ADF4, NTTL_CAVE_VA)
        + _h(0x4283)                     # cmp r3, r0
    )
    assert len(rf_grp_hook) == 6

    patches: list[tuple[int, bytes, bytes, str]] = list(REV0_RELOCS)
    patches.extend([
        (CAVE_BASE, CAVE_ORIG[:len(cave_blob)], cave_blob,
         "无损代码洞 CAVE1 0x%08X（%d/%d B，3 版本 CT_162 色温表 100%% 零触碰）：Flash 扩展 + F8 CT + %s%s"
         % (CAVE_BASE, len(cave_blob), CAVE_MAX,
            "1/1024" if use_1024 else "1/256",
            "+1.1/1" if use_od11 else "")),
        (CAVE2_BASE, CAVE2_ORIG[:len(cave2_blob)], cave2_blob,
         "无损代码洞 CAVE2 0x%08X（%d/%d B）：16 组 GR/VA/2.4G + C.Fn F9 分发 + F8 CT HV 防下溢"
         % (CAVE2_BASE, len(cave2_blob), CAVE2_MAX)),
        # C.Fn F1..F8 -> F1..F9 (原版 F8 COLOR 100% 保留，新增独立 F9 KEY)
        (0x0800468C, bytes.fromhex("0720"), bytes.fromhex("0820"),
         "C.Fn 项选择 - 回绕上限 7->8（扩展 F1..F8 至 F1..F9，保留原版 F8 COLOR）"),
        (0x08008436, bytes.fromhex("0728"), bytes.fromhex("0828"),
         "C.Fn 项选择 + 比较上限 7->8（扩展 F1..F8 至 F1..F9，新增独立 F9 KEY）"),
        (0x0800400A, bytes.fromhex("07282ed1"), _t_bl(0x0800400A, lbl2["cfn_f9_dispatch"]),
         "C.Fn 渲染分发钩子：F8 保留原版 COLOR，F9 亮无线天线 (31,0) + 独立 settings[8] %s"
         % ("OFF/On/Ar" if use_ar else "OFF/On")),
        # Flash 持久化 (record 未用字节 +0x0F = 0x80 | ((KEY&3)<<4) | (ext-1))
        (0x080044C4, bytes.fromhex("d279ca700968c1617047"), flash_save_hook,
         "Flash 保存尾钩子：保留 F8 COLOR(+0x1F)，打包 F9 KEY(0/1/2) 与 16 组 EXT_GRP 至未用字节 +0x0F"),
        (0x0800C8CA, bytes.fromhex("81789171c078d0717047"), flash_load_hook,
         "Flash 载入尾钩子：恢复 ID/F8 COLOR + 解析 +0x0F 恢复 F9 KEY(0/1/2) 与 16 组 EXT_GRP（兼容出厂记录）"),
        # 16 组无线支持 (A..F, 0..9)
        (0x08006132, bytes.fromhex("427e521cd2b24276052a01d901224276"), gr_hook,
         "GR 键 16 组循环钩子（A..F -> 0..9 -> A，写 EXT_GRP 1..16，legacy_grp 钳位 1..5）"),
        (0x08004C34, bytes.fromhex("0934e0b2"), _t_bl(0x08004C34, lbl2["grp_disp_16"]),
         "10 段 VA 组别显示映射钩子（原生查表 0x0800CBAC 显示 A..F 与 0..9）"),
        (0x0800ADF4, bytes.fromhex("02d009308342"), rf_grp_hook,
         "2.4G RX 0xA9 统一 16 组 + 多品牌 Native TTL (0xE0..0xE5) 入口钩子"),
        *studio_direct.patches("ad300"),
        (NTTL_CAVE_VA, (native_ttl_rx.CM0_DELAY_US_ORIG48 * 2)[:len(nttl_blob)], nttl_blob,
         "多品牌 Native TTL RX 引擎 @0x%08X (%d/96 B, 复用 delay_us 副本洞)" % (NTTL_CAVE_VA, len(nttl_blob))),
        # 固件版本号 U - 1 . 3 -> U - 9 . 1
        (0x080090D4, bytes.fromhex("0120"), bytes.fromhex("0920"),
         "版本显示主版本号 '1' -> '9'（U - 9 . 1）"),
        (0x080090DC, bytes.fromhex("0320"), bytes.fromhex("0120"),
         "版本显示次版本号 '3' -> '1'（U - 9 . 1）"),
    ])
    patches.extend(native_ttl_rx.cm0_dup_redirect_patches(HELPER_DELAY, NTTL_DELAY_CALLERS))

    if use_ar:
        arm1a_hook = _t_bl(0x0800AF82, ar_cc_lbl["ar_arm_1a"]) + b"\x00\xbf" * 3
        rx1a_hook = (
            _t_bl(0x0800A8B4, ar_cc_lbl["ar_check_1a_ok"])
            + bytes.fromhex("09d004213046")
            + _t_bl(0x0800A8BE, ar_cc_lbl["ar_rx_packet"])
        )
        pktlen_a = _t_bl(0x0800A8DE, ar_cc_lbl["ar_write_pktlen"]) + b"\x00\xbf" * 2
        pktlen_c = _t_bl(0x0800C094, ar_cc_lbl["ar_write_pktlen"]) + b"\x00\xbf" * 2
        assert len(arm1a_hook) == 10 and len(rx1a_hook) == 14 and len(pktlen_a) == 8 and len(pktlen_c) == 8
        patches.extend([
            (DIG_BLOCK_BASE, DIG_BLOCK_ORIG, ar_dig_blob,
             "折叠 dig1/2/3 (0x%08X, 324 B)：共用段码循环 + SPECK-64/128(88 B) + 频偏校准 + SYNC0/模式 + Ar/AtK UI"
             % DIG_BLOCK_BASE),
            (CC_INIT_FN, CC_INIT_ORIG, ar_cc_blob,
             "折叠 CC2500_Init (0x%08X, 432 B)：47 寄存器循环 + 12B SPECK 验签/滑动窗/KeeLoq/0x1A 封堵引擎"
             % CC_INIT_FN),
            (SETCH_FN, SETCH_ORIG, setch_blob,
             "原位改写 SetChannel (0x%08X, 64 B)：F9==2(Ar) 施加密钥确定性频偏 (delta=%+d)"
             % (SETCH_FN, antireplay.derive_cc2500_freq_delta(key))),
            (CFN_MAX_TABLE_ADDR + FLAG_IDX, b"\x01", b"\x02",
             "C.Fn F9 KEY 最大值 1->2（扩展三态选框 0=OFF / 1=On / 2=Ar 抗重放）"),
            (SEG7_TBL_ADDR + 0x1F, b"\xe9", b"\x60",
             "7 段码表冗余项 0x1F (0xE9->0x60='r')，供 F9 'Ar' 抗重放清晰渲染"),
            (0x0800AF82, bytes.fromhex("21700121062001f077fa"), arm1a_hook,
             "Site B 0x1A 预备态钩子：F9==2(Ar) 禁止置 0x1A 与 PKTLEN=1 盲闪通道"),
            (0x0800A8B4, bytes.fromhex("28781a2809d00421324801f08ffd"), rx1a_hook,
             "RF_RX_TASK 钩子：F9==2(Ar) 封堵 0x1A 盲闪绕过并路由全部收包至 12B SPECK 验签引擎"),
            (0x0800A8DE, bytes.fromhex("0421062001f0cafd"), pktlen_a,
             "Site A 后置 PKTLEN 恢复钩子：F9==2 保持 PKTLEN=12，其余 4"),
            (0x0800C094, bytes.fromhex("0421062000f0eff9"), pktlen_c,
             "Site C 超时 PKTLEN 恢复钩子：F9==2 保持 PKTLEN=12，其余 4"),
        ])

    lbl3: dict[str, int] = {}
    if use_1024 or use_od11:
        cave3_blob, lbl3 = _build_cave3(use_1024, use_od11)
        if cave3_blob:
            patches.append((
                CAVE3_BASE, CAVE3_ORIG[:len(cave3_blob)], cave3_blob,
                "死区代码洞 CAVE3 0x%08X（%d/%d B）：Flash M 功率钳位 + RF 0xFE 1.1/1 接收"
                % (CAVE3_BASE, len(cave3_blob), CAVE3_MAX),
            ))
        t01_hook = (
            _t_bl(0x08004B0E, lbl["t01_pulse_101"])
            + _t_b(0x08004B16 - (0x08004B12 + 4))
            + b"\x00\xbf"
        )
        mdisp_hook = (
            _t_bl(0x08004E6E, lbl["m_disp_dec"])
            + _h(0x2F00)
            + _h(0xD000 | (((0x08004F34 - (0x08004E74 + 4)) // 2) & 0xFF))
            + _t_b(0x08004ED0 - (0x08004E76 + 4))
        )
        mpulse_hook = _h(0xB500) + _t_bl(0x08006046, lbl["m_pulse_101"]) + _h(0xBD00)
        patches.extend([
            (0x08004B0C, bytes.fromhex("51d0"), b"\x00\xbf",
             "t0.1 F8=1 落入 t01_pulse_101 统一安全查 CT_162（防 1/1024 越界 + 支持 1.1/1）"),
            (0x08004B0E, bytes.fromhex("414940000968085a"), t01_hook,
             "t0.1 查表重定向至 3 版本统一查表（原版 F8 CT + TTL_101 + 下限保护" + (" + 1.1/1" if use_od11 else "") + "）"),
            (0x08004E4E, bytes.fromhex("1621032007f0d1fc"), b"\x00\xbf" * 4,
             "NOP 原先固定点亮 '1/'(22,3) 移入 m_disp_dec（0.0~0.9 与 1.1 熄灭 '1/'，其余含 1/1 点亮）"),
            (0x08004E6E, bytes.fromhex("10d0012823d0022825d0"), mdisp_hook,
             "M 功率段码分母解码钩子（支持 %s%s）"
             % ("1/1024(0.0~0.9)+1/512..1/2" if use_1024 else "1/256..1/2",
                "+1.1/1" if use_od11 else "")),
            (0x08006044, bytes.fromhex("0e490d480978405c"), mpulse_hook,
             "M 脉宽查表入口重定向至 3 版本统一查表（原版 F8 CT + TTL_101 + IGBT 下限" + (" + 1.1/1(8500µs)" if use_od11 else "") + "）"),
        ])

    if use_od11:
        dec_od11_hook = (
            _t_bl(0x080046B8, lbl["m_key_dec_od11"])
            + _t_b(0x0800479A - (0x080046BC + 4))
            + b"\x00\xbf" * 16
        )
        inc_od11_hook = (
            _t_bl(0x08008460, lbl["m_key_inc_od11"])
            + _t_b(0x08008540 - (0x08008464 + 4))
            + b"\x00\xbf" * 16
        )
        rf_od11_hook = (
            _h(0x9800)
            + _t_bl(0x0800B076, lbl3["rf_clamp_od11"])
            + _t_b(0x0800B0EA - (0x0800B07A + 4))
            + b"\x00\xbf" * 2
        )
        patches.extend([
            (0x080046B8, bytes.fromhex("c15cff2907d0e58d202d06d0502968d2491cc15465e0c25463e00a31c9b2c1545029f8d85de0"),
             dec_od11_hook,
             "- 键 M 模式支持独立 1.1/1 -> 1/1 -> 1/2+0.9 阶梯（微调+粗调+OFF 唤醒，清 OD11_FLAG）"),
            (0x08008460, bytes.fromhex("415dff2907d0e38d202b06d0002967d0491e415564e0435562e00a2901d242555ee00a39f5e7"),
             inc_od11_hook,
             "+ 键 M 模式支持 1/2+0.9 -> 1/1 -> 1.1/1 独立顶档阶梯（微调+粗调绝不跳过 1/1）"),
            (0x0800B074, bytes.fromhex("502a01d9ff2a36d12a4904e0"), rf_od11_hook,
             "RF 远程 M 功率支持 0xFE->1.1/1(OD11=1) 与普通帧自动清 OD11_FLAG=0（Multi 保持 0x50）"),
            (0x0800ADE4, bytes.fromhex("7c150000"), struct.pack("<I", 9000),
             "提升 muldiv (0x0800ADAC) 电容电压补偿上限 5500->9000µs（防 1.1/1 补偿被倒回 5500µs）"),
        ])

    if use_1024:
        patches.extend(hss_cm0.studio_banks(DEVICE["id"]))
        hss_blob = _build_hss_inplace()
        if not use_od11:
            dec_coarse_hook = (
                bytes.fromhex("0a31c9b2")
                + _t_bl(0x080046D6, lbl["dec_coarse_clamp"])
                + _t_b(0x0800479A - (0x080046DA + 4))
                + b"\x00\xbf"
            )
            patches.extend([
                (0x080046C4, bytes.fromhex("5029"), bytes.fromhex("6429"),
                 "- 键 M 模式微调下限 0x50(1/256)->0x64(1/1024)（Multi 保持 0x50）"),
                (0x080046D2, bytes.fromhex("0a31c9b2c1545029f8d85de0"), dec_coarse_hook,
                 "- 键 M 模式粗调 (+0x0A) 放行至 0x64(1/1024) 并安全钳位（不改 r2）"),
                (0x0800B074, bytes.fromhex("502a"), bytes.fromhex("642a"),
                 "RF 远程 M 功率放行至 0x64(1/1024)（Multi 0x0800B080 保持 0x50）"),
            ])
        patches.extend([
            (0x0800ABCA, bytes.fromhex("502b00d90a55"),
             _t_bl(0x0800ABCA, lbl3["flash_clamp_m"]) + b"\x00\xbf",
             "Flash 载入校验放行 M 模式 0x00..0x64（1/1024 掉电保存，Multi 保持 0x50）"),
            (0x08004AFA, bytes.fromhex("5023"), bytes.fromhex("6423"),
             "t0.1 闪光时长索引基准 0x50->0x64"),
            (0x08004E58, bytes.fromhex("50265028"), bytes.fromhex("64266428"),
             "M 功率段码显示上限 0x50->0x64"),
            (HSS_LOOKUP_FN, HSS_ORIG[:len(hss_blob)], hss_blob,
             "HSS 查表原位改写 56B：101 项 HSS_202 + 越界钳位（无栈开销）"),
            (0x080059AA, bytes.fromhex("5021081a"), _t_bl(0x080059AA, lbl3["ct_idx_clamp"]),
             "F8 稳定色温 HV 电压查表防下溢：1/512..1/1024(pwr>0x50) 钳位至 CT[0] 原版安全电压"),
        ])

    if ui_redesign:
        patches.append((
            0x08009266, bytes.fromhex("fff701f8"), _t_bl(0x08009266, lbl["ui_key_indicator"]),
            "display_task 尾部刷屏钩子：F9 KEY/Ar(1/2) 主屏常亮独立 C.Fn(0,1) 图标，抗重放拦截显示 AtK",
        ))

    return patches, sync0_mode_addr


def _apply_base(data: bytes, key: int, full: bool = True,
          options: dict | None = None) -> tuple[bytes, list[dict]]:
    """把原版镜像打上独立 F9 KEY(OFF/On/Ar) + 三层抗重放 + 16 组 + U-9.1 + 1/1024 + 1.1/1 + 段码 UI 补丁。"""
    key = common.validate_key(key)
    unlock_1024, ui_redesign, overdrive_11, anti_replay = _resolve_flags(full, options)
    if len(data) != ORIGINAL_SIZE:
        raise ValueError("原版固件长度应为 %d 字节，实际 %d（固件版本不对？）"
                         % (ORIGINAL_SIZE, len(data)))
    got_sha = hashlib.sha256(data).hexdigest()
    if got_sha != DEVICE["sha256"]:
        raise ValueError("原版固件 sha256 不匹配，拒绝打补丁\n  期望 %s\n  实际 %s"
                         % (DEVICE["sha256"], got_sha))

    extra_patches, sync0_mode_addr = _extra_patch_list(
        key, full, unlock_1024, ui_redesign,
        overdrive_11=overdrive_11, anti_replay=anti_replay,
    )

    off = _off(SYNC_FUNC)
    before = data[off:off + SYNC_FUNC_SIZE]
    if before != ORIGINAL_FUNC:
        raise ValueError("同步字函数 0x%08X..0x%08X 原始字节不匹配（固件版本不对？）\n"
                         "  期望 %s\n  实际 %s"
                         % (SYNC_FUNC, SYNC_FUNC_END - 1,
                            _hex(ORIGINAL_FUNC), _hex(before)))
    blob = build_sync_function(key=key, anti_replay=anti_replay, sync0_mode_addr=sync0_mode_addr)
    out = bytearray(data)
    out[off:off + SYNC_FUNC_SIZE] = blob

    log: list[dict] = [{
        "addr": SYNC_FUNC, "offset": off,
        "before": _hex(before[:0x2C]),
        "after": _hex(blob[:0x2C]),
        "desc": ("整段改写同步字函数 44B：独立 C.Fn F9 KEY 开关 RAM[0x%08X] in {1,2} -> SYNC=KEY(0x%04X)^ID，"
                 "0 -> 50024/(ID+1)；同步配置 PKTCTRL0(WHITE_DATA)/PKTLEN(12/4)/频偏切频"
                 if anti_replay else
                 "整段改写同步字函数 44B：独立 C.Fn F9 KEY 开关 RAM[0x%08X]==1 -> SYNC=KEY(0x%04X)^ID，"
                 "==0 -> 50024/(ID+1)；只写 SYNC1/0（无 SCAL、无延时）")
                % (KEY_FLAG_ADDR, key),
    }, {
        "addr": LITERAL_KEY_ADDR, "offset": off + 0x2C,
        "before": _hex(before[0x2C:0x30]),
        "after": _hex(blob[0x2C:0x30]),
        "desc": "字面量池：私有密钥 0x%04X（小端）" % key,
    }, {
        "addr": LITERAL_FLAG_ADDR, "offset": off + 0x30,
        "before": _hex(before[0x30:0x34]),
        "after": _hex(blob[0x30:0x34]),
        "desc": "字面量池：独立 F9 KEY 开关地址 0x%08X（settings[8]）" % KEY_FLAG_ADDR,
    }, {
        "addr": LITERAL_ORIG_ADDR, "offset": off + 0x34,
        "before": _hex(before[0x34:0x38]),
        "after": _hex(blob[0x34:0x38]),
        "desc": "字面量池：50024（与原版同址同值，普通模式公式用）",
    }]

    # ---- 改值即时生效 hook ----
    for addr, want, patched_bytes, desc in ITEM_GATES:
        o = _off(addr)
        got = bytes(out[o:o + len(want)])
        if got != want:
            raise ValueError("即时生效补丁点 0x%08X 原始字节不符（固件版本不对？）\n"
                             "  期望 %s\n  实际 %s" % (addr, _hex(want), _hex(got)))
        out[o:o + len(patched_bytes)] = patched_bytes
        log.append({"addr": addr, "offset": o,
                    "before": _hex(want), "after": _hex(patched_bytes),
                    "desc": desc})

    # ---- full：独立 F9 KEY + 抗重放 + 16 组 + U-9.1 + 1/1024 + 1.1/1 + UI 重构 ----
    for addr, want, patched_bytes, desc in extra_patches:
        o = _off(addr)
        got = bytes(out[o:o + len(want)])
        if got != want:
            raise ValueError("扩展补丁点 0x%08X 原始字节不符（固件版本不对？）\n"
                             "  期望 %s\n  实际 %s" % (addr, _hex(want), _hex(got)))
        assert len(patched_bytes) == len(want)
        out[o:o + len(patched_bytes)] = patched_bytes
        log.append({
            "addr": addr, "offset": o,
            "before": _hex(want) if len(want) <= 16 else _hex(want[:8]) + " …(%d B)" % len(want),
            "after": _hex(patched_bytes) if len(patched_bytes) <= 16 else _hex(patched_bytes[:8]) + " …(%d B)" % len(patched_bytes),
            "desc": desc,
        })

    patched = bytes(out)
    assert len(patched) == len(data)
    return patched, log


# ---------------------------------------------------------------------------
# 静态差异范围
# ---------------------------------------------------------------------------
def _expected_diff_offsets(key: int, full: bool = True,
                           unlock_1024: bool = False, ui_redesign: bool = False,
                           overdrive_11: bool = False,
                           anti_replay: bool = False) -> set:
    """打补丁后相对原版镜像应当且只应当变化的文件偏移。"""
    diffs = set()
    extra_patches, sync0_mode_addr = _extra_patch_list(
        key, full, unlock_1024, ui_redesign,
        overdrive_11=overdrive_11, anti_replay=anti_replay,
    )
    blob = build_sync_function(key, anti_replay=anti_replay, sync0_mode_addr=sync0_mode_addr)
    base = _off(SYNC_FUNC)
    for i in range(SYNC_FUNC_SIZE):
        if blob[i] != ORIGINAL_FUNC[i]:
            diffs.add(base + i)
    for addr, want, new, _desc in ITEM_GATES:
        base = _off(addr)
        for i in range(len(want)):
            if new[i] != want[i]:
                diffs.add(base + i)
    for addr, want, new, _desc in extra_patches:
        base = _off(addr)
        for i in range(len(want)):
            if new[i] != want[i]:
                diffs.add(base + i)
    return diffs


def _unpatch(patched: bytes, key: int = 0x6B21, full: bool = True,
             unlock_1024: bool = False, ui_redesign: bool = False,
             overdrive_11: bool = False,
             anti_replay: bool = False) -> bytes:
    """把补丁区还原成原版字节（用于原版 harness 自证）。"""
    buf = bytearray(patched)
    off = _off(SYNC_FUNC)
    buf[off:off + SYNC_FUNC_SIZE] = ORIGINAL_FUNC
    for addr, want, _new, _desc in ITEM_GATES:
        o = _off(addr)
        buf[o:o + len(want)] = want
    extra_patches, _s0 = _extra_patch_list(
        key, full, unlock_1024, ui_redesign,
        overdrive_11=overdrive_11, anti_replay=anti_replay,
    )
    for addr, want, _new, _desc in extra_patches:
        o = _off(addr)
        buf[o:o + len(want)] = want
    return bytes(buf)


# ---------------------------------------------------------------------------
# Unicorn 调用级 harness
# ---------------------------------------------------------------------------
def _uc_new(image: bytes, pre_ram: dict | None = None, patch_flash: dict | None = None):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_PROT_ALL

    if len(image) > UC_FLASH_SIZE - (BASE - UC_FLASH):
        raise ValueError("镜像过大，无法加载")
    uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)      # Thumb 由入口 bit0 决定
    uc.mem_map(UC_FLASH, UC_FLASH_SIZE, UC_PROT_ALL)
    uc.mem_map(UC_RAM, UC_RAM_SIZE, UC_PROT_ALL)
    uc.mem_write(BASE, image)
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))       # b .
    for addr in (HELPER_REG_WRITE, HELPER_STROBE, HELPER_DELAY):
        uc.mem_write(addr, bytes.fromhex("7047"))          # bx lr（记录调用参数）
    for addr, blob in (patch_flash or {}).items():
        uc.mem_write(addr, blob)
    for addr, blob in (pre_ram or {}).items():
        uc.mem_write(addr, blob)
    return uc


def _uc_run(uc, entry: int, calls: list, regs: dict | None = None,
            max_insn: int = MAX_HARNESS_INSNS) -> dict:
    """从 entry（Thumb 地址，可带 bit0）执行到返回 sentinel；返回执行状态。"""
    from unicorn import UC_HOOK_CODE, UcError
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP,
                                   UC_ARM_REG_LR, UC_ARM_REG_PC)

    state = {"returned": False, "error": None, "insn": 0}

    def hook_code(_uc, address, _size, _user):
        state["insn"] += 1
        if address == UC_SENTINEL:
            state["returned"] = True
            _uc.emu_stop()
            return
        if address == HELPER_REG_WRITE:
            calls.append(("wreg", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
        elif address == HELPER_STROBE:
            calls.append(("cmd", _uc.reg_read(UC_ARM_REG_R0), None))
        elif address == HELPER_DELAY:
            calls.append(("delay", _uc.reg_read(UC_ARM_REG_R0), None))

    uc.hook_add(UC_HOOK_CODE, hook_code)
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    for reg, value in (regs or {}).items():
        uc.reg_write(reg, value)
    try:
        uc.emu_start(entry | 1, 0, 0, max_insn)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X, lr=0x%08X, sp=0x%08X)" % (
            exc, uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_LR),
            uc.reg_read(UC_ARM_REG_SP))
    if state["error"] is None and not state["returned"]:
        state["error"] = ("未在 %d 条指令内返回（执行 %d 条，pc=0x%08X），疑似跑飞"
                          % (max_insn, state["insn"], uc.reg_read(UC_ARM_REG_PC)))
    return state


def _uc_run_sync_fn(image: bytes, ident: int, flag: int, ch: int = 0) -> dict:
    """用 Unicorn 执行同步字设置函数（RAM[KEY_FLAG_ADDR]=flag, RAM[CUR_CH_ADDR]=ch）。"""
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_R3)
    pre = {
        KEY_FLAG_ADDR: bytes([flag & 0xFF]),
        CUR_CH_ADDR: bytes([ch & 0x1F]),
    }
    uc = _uc_new(image, pre_ram=pre)
    calls: list[tuple] = []
    state = _uc_run(uc, SYNC_FUNC, calls, regs={UC_ARM_REG_R0: ident & 0xFF,
                                                UC_ARM_REG_R1: 0x1234,
                                                UC_ARM_REG_R2: 0x5678,
                                                UC_ARM_REG_R3: 0x9ABC})
    return {"calls": calls, "error": state["error"], "insn": state["insn"]}


def _uc_run_cfn_handler(image: bytes, handler: int, item: int, value: int,
                        ident: int, edit: int = 1, ch: int = 0) -> dict:
    """执行一次 C.Fn +/- handler，返回 {"settings": bytes(10), "item": int, "calls": [...], "error"}。

    现场（与真实 handler 入口一致）：
    * UI_BASE+0x15 = 1（C.Fn 态）、+0x16 = edit（1=改值，0=切换 F1..F9 项）、+0x17 = 当前项；
    * UI_MODE_FLAG = 0（走 C.Fn 输入路径）；
    * settings[6] = ID，settings[item] = value，CUR_CH_ADDR = ch。
    """
    settings = bytearray(SETTINGS_SIZE)
    settings[ID_IDX] = ident & 0xFF
    if 0 <= item < SETTINGS_SIZE:
        settings[item] = value & 0xFF
    pre = {
        UI_MODE_FLAG: b"\x00",
        UI_EDIT: b"\x01",
        UI_CHANGE: bytes([edit & 0xFF]),
        UI_ITEM: bytes([item & 0xFF]),
        CUR_CH_ADDR: bytes([ch & 0x1F]),
        SETTINGS_BASE: bytes(settings),
    }
    uc = _uc_new(image, pre_ram=pre)
    calls: list[tuple] = []
    state = _uc_run(uc, handler, calls)
    try:
        new_settings = bytes(uc.mem_read(SETTINGS_BASE, SETTINGS_SIZE))
        new_item = uc.mem_read(UI_ITEM, 1)[0]
    except Exception:  # noqa: BLE001
        new_settings = b""
        new_item = -1
    return {"settings": new_settings, "item": new_item, "calls": calls, "error": state["error"]}


def _format_calls(calls: list[tuple]) -> str:
    parts = []
    for kind, a, b in calls:
        if kind == "wreg":
            parts.append("WriteReg(%d,0x%02X)" % (a, b))
        elif kind == "cmd":
            parts.append("WriteCmd(0x%02X)" % a)
        else:
            parts.append("delay(%d)" % a)
    return " -> ".join(parts) if parts else "(无)"


def _expected_freq24(image: bytes, ch: int, key: int, ar_mode: bool) -> tuple[int, int, int]:
    ch &= 0x1F
    foff = _off(FREQ_TBL_ADDR)
    f24 = (image[foff + ch] << 16) | (image[foff + 0x20 + ch] << 8) | image[foff + 0x40 + ch]
    if ar_mode:
        f24 = (f24 + antireplay.derive_cc2500_freq_delta(key)) & 0xFFFFFF
    return (f24 >> 16) & 0xFF, (f24 >> 8) & 0xFF, f24 & 0xFF


def _expected_calls(sync: int, image: bytes | None = None, key: int = 0,
                    flag: int = 0, ch: int = 0, anti_replay: bool = False) -> list[tuple]:
    base = [("wreg", 4, (sync >> 8) & 0xFF), ("wreg", 5, sync & 0xFF)]
    if not anti_replay:
        return base
    assert image is not None
    ar_mode = (flag == KEY_FLAG_AR_VALUE)
    f2, f1, f0 = _expected_freq24(image, ch, key, ar_mode)
    return base + [
        ("wreg", 8, antireplay.CC2500_WHITE_DATA_BIT if ar_mode else 0x00),
        ("wreg", 6, antireplay.SECURE_PKTLEN if ar_mode else 4),
        ("wreg", 0x0D, f2),
        ("wreg", 0x0E, f1),
        ("wreg", 0x0F, f0),
        ("delay", 20, None),
        ("cmd", 0x33, None),
        ("delay", 1000, None),
    ]


def _check_sync_fn(image: bytes, key: int, ident: int, flag: int,
                   anti_replay: bool = False, ch: int = 0) -> tuple[bool, str]:
    """补丁版同步字函数：anti_replay=True 时 F9 in {1,2} -> KEY^ID（F9=2 同步写白化/12B/频偏）；其余回原版。"""
    res = _uc_run_sync_fn(image, ident, flag, ch=ch)
    if res["error"]:
        return False, "ID=%d flag=%d 补丁版 Unicorn 执行失败: %s" % (
            ident, flag, res["error"])
    key_mode = (flag in (KEY_FLAG_ON_VALUE, KEY_FLAG_AR_VALUE)) if anti_replay else (flag == KEY_FLAG_ON_VALUE)
    expect = common.private_sync(key, ident) if key_mode else ID_NUMERATOR // (ident + 1)
    want = _expected_calls(expect, image=image, key=key, flag=flag, ch=ch, anti_replay=anti_replay)
    ok = res["calls"] == want
    mode_name = "抗重放模式" if (anti_replay and flag == KEY_FLAG_AR_VALUE) else ("密钥模式" if key_mode else "原版公式")
    msg = ("ID=%-2d F9=%d %s: sync=0x%04X -> %s"
           % (ident, flag, mode_name, expect, _format_calls(res["calls"])))
    if not ok:
        msg += " | 期望 %s" % _format_calls(want)
    if key_mode:
        ok = ok and expect != ID_NUMERATOR // (ident + 1)
    return ok, msg


def _check_original_sync(image: bytes, ident: int) -> tuple[bool, str]:
    """原版 harness 自证：50024/(ID+1) + delay(20)+SCAL(0x33)+delay(1000)。"""
    res = _uc_run_sync_fn(image, ident, 0)
    if res["error"]:
        return False, "ID=%d 原版自证 Unicorn 执行失败: %s" % (ident, res["error"])
    expect = ID_NUMERATOR // (ident + 1)
    want = _expected_calls(expect) + [("delay", 20, None), ("cmd", 0x33, None),
                                      ("delay", 1000, None)]
    ok = res["calls"] == want
    msg = ("ID=%-2d 原版(自证): sync=0x%04X | %s"
           % (ident, expect, _format_calls(res["calls"])))
    if not ok:
        msg += "  期望 %s" % _format_calls(want)
    return ok, msg


def _check_cfn_toggle(image: bytes, key: int, handler: int, item: int, value: int,
                      ident: int, label: str, want_newv: int | None = None,
                      anti_replay: bool = False) -> tuple[bool, str]:
    """执行一次 C.Fn 改值，断言 settings[item] 变化 + 立即重设同步字（抗重放开启时含白化/PKTLEN/频偏）。"""
    res = _uc_run_cfn_handler(image, handler, item, value, ident)
    if res["error"]:
        return False, "%s: handler 执行失败: %s" % (label, res["error"])
    if len(res["settings"]) != SETTINGS_SIZE:
        return False, "%s: 读不到 settings" % label
    newv = res["settings"][item]
    key_mode = (newv in (KEY_FLAG_ON_VALUE, KEY_FLAG_AR_VALUE)) if anti_replay else (newv == KEY_FLAG_ON_VALUE)
    sync = common.private_sync(key, ident) if key_mode else ID_NUMERATOR // (ident + 1)
    want = _expected_calls(sync, image=image, key=key, flag=newv, ch=0, anti_replay=anti_replay)
    ok = res["calls"] == want and (want_newv is None or newv == want_newv)
    msg = ("%s: settings[%d] %d -> %d，立即写 CC2500 (%d 步)"
           % (label, item, value, newv, len(res["calls"])))
    if not ok:
        msg += " 实际=%s 期望=%s(val=%s)" % (_format_calls(res["calls"]), _format_calls(want), want_newv)
    return ok, msg


def _uc_call_ex(image: bytes, addr: int, pre_ram: dict[int, bytes] | None = None,
                regs: dict[int, int] | None = None,
                patch_flash: dict[int, bytes] | None = None) -> tuple[dict, str | None]:
    """通用 Unicorn 调用级 harness：预置 RAM/寄存器/桩函数，返回 r0/r1 与 Uc 实例。"""
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5,
                                   UC_ARM_REG_R6, UC_ARM_REG_R7)
    reg_map = {
        0: UC_ARM_REG_R0, 1: UC_ARM_REG_R1, 2: UC_ARM_REG_R2, 3: UC_ARM_REG_R3,
        4: UC_ARM_REG_R4, 5: UC_ARM_REG_R5, 6: UC_ARM_REG_R6, 7: UC_ARM_REG_R7,
    }
    uc = _uc_new(image, pre_ram=pre_ram, patch_flash=patch_flash)
    calls: list[tuple] = []
    uc_regs = {reg_map[k]: v for k, v in (regs or {}).items()}
    state = _uc_run(uc, addr, calls, regs=uc_regs)
    return {"r0": uc.reg_read(UC_ARM_REG_R0), "r1": uc.reg_read(UC_ARM_REG_R1),
            "uc": uc, "calls": calls}, state["error"]


def _seg_is_lit(lcd_buf: bytes, seg: int, com: int) -> bool:
    """检查 16B HT1621B 缓冲中 (seg, com) 对应玻璃段是否点亮。"""
    bit = (0x80 >> com) >> ((seg & 1) << 2)
    return bool(lcd_buf[seg >> 1] & bit)


def _uc_level_lookup(image: bytes, color_flag: int, key_flag: int = 1,
                     pwr: int = 0x50, od11: int = 0,
                     ct_addr: int = 0x0800CD9C, ttl_addr: int = 0x0800D718,
                     m_addr: int = 0x0800D740) -> int:
    """调用 level_lookup(0x08006044)：验证原版 F8 COLOR(settings[7]) 独立工作且不受 F9 KEY 干扰。"""
    from unicorn.arm_const import UC_ARM_REG_R0
    pre = {
        SETTINGS_BASE + 7: bytes([color_flag & 1]),
        KEY_FLAG_ADDR: bytes([key_flag & 1]),
        OD11_FLAG_ADDR: bytes([od11 & 1]),
        0x200001A1: b"\x01",
        0x200001A9: b"\x00",
        0x200001CC: bytes([pwr]),
        0x20000158: struct.pack("<I", m_addr),       # M_162 表
        0x2000015C: struct.pack("<I", ct_addr),      # 原版 rev0 CT_162 色温表 (0x0800CD9C)
        0x20000160: struct.pack("<I", ttl_addr),     # TTL_101 表 (0x0800D718)
    }
    uc = _uc_new(image, pre_ram=pre)
    calls: list[tuple] = []
    state = _uc_run(uc, LEVEL_LOOKUP, calls)
    if state["error"]:
        raise RuntimeError("level_lookup 执行失败: %s" % state["error"])
    return uc.reg_read(UC_ARM_REG_R0)


def _uc_ui_clear(image: bytes) -> tuple[int, int]:
    """调用退出/模式切换路径 0x0800B670：原版行为清 settings[7](F8 COLOR)，但绝不影响独立 settings[8](F9 KEY)。"""
    pre = {
        SETTINGS_BASE + 7: b"\x01",      # F8 COLOR=1
        KEY_FLAG_ADDR: b"\x01",          # F9 KEY=1
        UI_BASE: bytes(0x40),
        UI_BASE + 0x15: b"\x00",
        UI_BASE + 0x11: b"\x00",
    }
    uc = _uc_new(image, pre_ram=pre)
    calls: list[tuple] = []
    state = _uc_run(uc, UI_CLEAR_FN, calls)
    if state["error"]:
        raise RuntimeError("UI 退出路径执行失败: %s" % state["error"])
    return uc.mem_read(SETTINGS_BASE + 7, 1)[0], uc.mem_read(KEY_FLAG_ADDR, 1)[0]


def _uc_record_builder(image: bytes, f8: int = 1, f9: int = 1, ext_grp: int = 6) -> bytes:
    """调用参数记录 builder 0x08004410，返回 0x20 字节记录（+0x1F=F8, +0x0F=0x80|((F9&3)<<4)|(ext-1)）。"""
    from unicorn.arm_const import UC_ARM_REG_R0
    pre = {
        SETTINGS_BASE: bytes([1, 0, 2, 0, 0, 0, 37, f8 & 1, f9 & 3, ext_grp & 0xFF]),
        0x200001A9: bytes([min(max(ext_grp, 1), 5)]),
        0x20000300: bytes(0x20),
    }
    uc = _uc_new(image, pre_ram=pre)
    calls: list[tuple] = []
    state = _uc_run(uc, RECORD_BUILDER, calls, regs={UC_ARM_REG_R0: 0x20000300})
    if state["error"]:
        raise RuntimeError("参数记录 builder 执行失败: %s" % state["error"])
    return bytes(uc.mem_read(0x20000300, 0x20))


def _uc_record_load(image: bytes, rec: bytes) -> bytes:
    """调用参数加载 0x0800C814，返回回填后的 settings[0..9]。"""
    pre = {
        RECORD_BUF: rec,
        SETTINGS_BASE: bytes(SETTINGS_SIZE),
    }
    uc = _uc_new(image, pre_ram=pre)
    calls: list[tuple] = []
    state = _uc_run(uc, RECORD_LOAD, calls)
    if state["error"]:
        raise RuntimeError("参数加载执行失败: %s" % state["error"])
    return bytes(uc.mem_read(SETTINGS_BASE, SETTINGS_SIZE))


# ---------------------------------------------------------------------------
# 离线验证
# ---------------------------------------------------------------------------
def _verify_base(patched: bytes, key: int, full: bool = True,
           options: dict | None = None) -> list[tuple[bool, str]]:
    """离线验证 AD300 Pro 补丁：静态字节/零触碰 CT 表/差异范围 + Unicorn 同步字/F9 KEY(OFF/On/Ar)/抗重放/F8 COLOR/16 组/U-9.1/1-1024/1.1-1/UI 全量验证。"""
    key = common.validate_key(key)
    if not full:
        is_full, unlock_1024, ui_redesign, overdrive_11, anti_replay = False, False, False, False, False
    elif options is not None:
        is_full = True
        unlock_1024, ui_redesign, overdrive_11, anti_replay = _resolve_flags(True, options)
    else:
        # 兼容旧 2 参 verify(patched, key)：自动识别 full 与功能开关
        is_full = (bytes(patched[_off(0x0800468C):_off(0x0800468C) + 2]) == bytes.fromhex("0820"))
        if is_full:
            ui_redesign = (bytes(patched[_off(0x08009266):_off(0x08009266) + 4]) != bytes.fromhex("fff701f8"))
            unlock_1024 = (bytes(patched[_off(0x08004AFA):_off(0x08004AFA) + 2]) == bytes.fromhex("6423"))
            overdrive_11 = (bytes(patched[_off(0x0800ADE4):_off(0x0800ADE4) + 4]) == struct.pack("<I", 9000))
            anti_replay = (patched[_off(CFN_MAX_TABLE_ADDR + FLAG_IDX)] == KEY_FLAG_AR_VALUE)
        else:
            unlock_1024, ui_redesign, overdrive_11, anti_replay = False, False, False, False

    results: list[tuple[bool, str]] = []

    # 1) 长度不变
    results.append((len(patched) == ORIGINAL_SIZE,
                    "固件长度 %d 字节（应为 %d，原位补丁）"
                    % (len(patched), ORIGINAL_SIZE)))

    # 2) 同步字函数 56 字节与期望完全一致
    extra_patches, sync0_mode_addr = _extra_patch_list(
        key, is_full, unlock_1024, ui_redesign,
        overdrive_11=overdrive_11, anti_replay=anti_replay,
    )
    blob = build_sync_function(key, anti_replay=anti_replay, sync0_mode_addr=sync0_mode_addr)
    off = _off(SYNC_FUNC)
    got = bytes(patched[off:off + SYNC_FUNC_SIZE])
    results.append((got == blob,
                    "0x%08X..0x%08X 补丁区 %d 字节与期望函数体完全一致"
                    % (SYNC_FUNC, SYNC_FUNC_END - 1, SYNC_FUNC_SIZE) if got == blob else
                    "补丁区字节与期望不符\n  期望 %s\n  实际 %s"
                    % (blob.hex(" "), got.hex(" "))))

    # 3) 不越过下一函数
    results.append((SYNC_FUNC + len(blob) == SYNC_FUNC_END,
                    "函数体结束于 0x%08X == 下一函数起点 0x%08X（不越界）"
                    % (SYNC_FUNC + len(blob), SYNC_FUNC_END)))

    # 4) 字面量：+0x2C=KEY、+0x30=FLAG、+0x34=50024（原版同址同值）
    lits = (int.from_bytes(got[0x2C:0x30], "little"),
            int.from_bytes(got[0x30:0x34], "little"),
            int.from_bytes(got[0x34:0x38], "little"))
    results.append((lits == (key, KEY_FLAG_ADDR, ID_NUMERATOR),
                    "字面量: KEY=0x%04X @0x%08X, FLAG=0x%08X @0x%08X, 50024 @0x%08X"
                    % (lits[0], SYNC_FUNC + 0x2C, lits[1], SYNC_FUNC + 0x30,
                       SYNC_FUNC + 0x34)))

    # 5) 改值即时生效 hook
    for addr, want, patched_bytes, desc in ITEM_GATES:
        o = _off(addr)
        gotg = bytes(patched[o:o + len(want)])
        results.append((gotg == patched_bytes,
                        "0x%08X = %s（%s）" % (addr, gotg.hex(" "), desc)))

    # 6) 扩展补丁静态字节 + 原版 3 版本 CT_162 色温表 100% 零触碰验证
    ext_bad = []
    for addr, _want, new_bytes, desc in extra_patches:
        o = _off(addr)
        if bytes(patched[o:o + len(new_bytes)]) != new_bytes:
            ext_bad.append("0x%08X(%s)" % (addr, desc))
    if extra_patches:
        results.append((not ext_bad,
                        "扩展补丁共 %d 处全部匹配（F9 KEY + 16 组 + U-9.1, unlock_1024=%s, overdrive_11=%s, ui_redesign=%s, anti_replay=%s）"
                        % (len(extra_patches), unlock_1024, overdrive_11, ui_redesign, anti_replay)
                        if not ext_bad else "扩展补丁不符: %s" % ", ".join(ext_bad)))

    # 7) 与原版差异必须恰好只落在补丁点集合内 + CT_162 零修改确认
    orig = _unpatch(patched, key=key, full=is_full, unlock_1024=unlock_1024,
                    ui_redesign=ui_redesign, overdrive_11=overdrive_11, anti_replay=anti_replay)
    diffs = [i for i in range(len(patched)) if patched[i] != orig[i]]
    expected = _expected_diff_offsets(key, full=is_full, unlock_1024=unlock_1024,
                                      ui_redesign=ui_redesign, overdrive_11=overdrive_11,
                                      anti_replay=anti_replay)
    results.append((set(diffs) == expected,
                    "与原版差异 %d 字节，全部落在补丁点集合（期望 %d B）"
                    % (len(diffs), len(expected))))
    outside = [i for i in diffs if i not in expected]
    results.append((not outside, "差异之外无任何字节变化（%d 处）" % len(outside)))
    ct_untouched = (
        patched[_off(0x0800CD9C):_off(0x0800CEE0)] == orig[_off(0x0800CD9C):_off(0x0800CEE0)]
        and patched[_off(0x0800D1B8):_off(0x0800D2FC)] == orig[_off(0x0800D1B8):_off(0x0800D2FC)]
        and patched[_off(0x0800D5D4):_off(0x0800D718)] == orig[_off(0x0800D5D4):_off(0x0800D718)]
    )
    results.append((ct_untouched, "原版 3 硬件版本 CT_162 稳定色温表 (rev0/1/2) 100% 零触碰"))

    # 8) Unicorn 调用级
    try:
        import unicorn  # noqa: F401
        has_uc = True
    except Exception:  # noqa: BLE001
        has_uc = False
    if not has_uc:
        results.append((True, "警告: unicorn 不可用，跳过 Unicorn 调用级测试（静态检查已通过）"))
        return results

    results.append((True, "Unicorn 调用级测试（unlock_1024=%s, overdrive_11=%s, ui_redesign=%s, anti_replay=%s）："
                          "同步字 0x%08X，RAM[0x%08X]=F9 KEY，C.Fn handler 0x%08X/0x%08X，参数记录 0x%08X/0x%08X"
                    % (unlock_1024, overdrive_11, ui_redesign, anti_replay, SYNC_FUNC | 1, KEY_FLAG_ADDR,
                       CFN_DEC_HANDLER, CFN_INC_HANDLER, RECORD_BUILDER, RECORD_LOAD)))

    # 8a) 同步字函数：F9 KEY 全态 + 越界值回落原版公式
    on_syncs: dict[int, int] = {}
    sync_flags = (KEY_FLAG_ON_VALUE, KEY_FLAG_AR_VALUE, 0, 3) if anti_replay else (KEY_FLAG_ON_VALUE, 0, 2)
    for flag in sync_flags:
        for ident in (0, 1, 5, 37, 99):
            ok_i, msg_i = _check_sync_fn(patched, key, ident, flag, anti_replay=anti_replay)
            results.append((ok_i, msg_i))
            if flag == KEY_FLAG_ON_VALUE and ok_i:
                on_syncs[ident] = common.private_sync(key, ident)
    results.append((
        len(on_syncs) == 5 and len(set(on_syncs.values())) == 5
        and on_syncs[0] == key and on_syncs[5] != on_syncs[37],
        "F9=ON/Ar 不同 ID 产生互异同步字：ID=0->0x%04X, ID=5->0x%04X, ID=37->0x%04X"
        % (on_syncs.get(0, 0), on_syncs.get(5, 0), on_syncs.get(37, 0)),
    ))

    # 8b) 原版镜像自证：原函数应有 delay(20)+SCAL(0x33)+delay(1000)
    for ident in (0, 1, 5, 37, 99):
        results.append(_check_original_sync(orig, ident))

    # 8c) 独立 C.Fn F9 KEY 改值即时生效
    if anti_replay:
        results.append(_check_cfn_toggle(patched, key, CFN_INC_HANDLER, FLAG_IDX, 0,
                                         ident=37, label="F9 KEY + (0=OFF->1=On)", want_newv=1, anti_replay=True))
        results.append(_check_cfn_toggle(patched, key, CFN_INC_HANDLER, FLAG_IDX, 1,
                                         ident=37, label="F9 KEY + (1=On->2=Ar)", want_newv=2, anti_replay=True))
        results.append(_check_cfn_toggle(patched, key, CFN_INC_HANDLER, FLAG_IDX, 2,
                                         ident=37, label="F9 KEY + (2=Ar->0=OFF回绕)", want_newv=0, anti_replay=True))
        results.append(_check_cfn_toggle(patched, key, CFN_DEC_HANDLER, FLAG_IDX, 0,
                                         ident=37, label="F9 KEY - (0=OFF->2=Ar回绕)", want_newv=2, anti_replay=True))
        results.append(_check_cfn_toggle(patched, key, CFN_DEC_HANDLER, FLAG_IDX, 2,
                                         ident=37, label="F9 KEY - (2=Ar->1=On)", want_newv=1, anti_replay=True))
    else:
        results.append(_check_cfn_toggle(patched, key, CFN_INC_HANDLER, FLAG_IDX, 0,
                                         ident=37, label="F9 KEY + (OFF->ON)", want_newv=1))
        results.append(_check_cfn_toggle(patched, key, CFN_DEC_HANDLER, FLAG_IDX, 1,
                                         ident=37, label="F9 KEY - (ON->OFF)", want_newv=0))
        results.append(_check_cfn_toggle(patched, key, CFN_DEC_HANDLER, FLAG_IDX, 0,
                                         ident=37, label="F9 KEY - (OFF->ON，回绕到最大值 1)", want_newv=1))
        results.append(_check_cfn_toggle(patched, key, CFN_INC_HANDLER, FLAG_IDX, 1,
                                         ident=37, label="F9 KEY + (ON->OFF，回绕到 0)", want_newv=0))

    # 8d) ID 改值仍立即重设同步字
    res = _uc_run_cfn_handler(patched, CFN_INC_HANDLER, ID_IDX, 5, ident=5)
    if res["error"]:
        results.append((False, "ID 改值 handler 执行失败: %s" % res["error"]))
    else:
        new_id = res["settings"][ID_IDX]
        sync = ID_NUMERATOR // (new_id + 1) if new_id < 100 else None
        want = _expected_calls(sync, image=patched, key=key, flag=0, ch=0, anti_replay=anti_replay) if sync is not None else []
        results.append((new_id == 6 and res["calls"] == want,
                        "C.Fn ID(F7) 改值：settings[6] 5 -> %d，立即写 CC2500 (%d 步)"
                        % (new_id, len(res["calls"]))))

    # 8e) item<6 的 C.Fn 改值不应触发重设
    res = _uc_run_cfn_handler(patched, CFN_INC_HANDLER, 5, 0, ident=37)
    results.append((res["error"] is None and res["calls"] == [],
                    "C.Fn F6(item5) 改值：不触发同步字重设（calls=%s，原版行为）"
                    % _format_calls(res["calls"])))

    # 8f) 原版镜像：F8 改值不会重设同步字（自证 hook 确实新增了立即生效）
    res = _uc_run_cfn_handler(orig, CFN_INC_HANDLER, 7, 0, ident=37)
    results.append((res["error"] is None and len(res["settings"]) == SETTINGS_SIZE
                    and res["settings"][7] == 1 and res["calls"] == [],
                    "原版(自证)：F8 + 改值 settings[7] 0 -> %s 且不重设同步字（calls=%s）"
                    % (res["settings"][7] if len(res["settings"]) > 7 else "?",
                       _format_calls(res["calls"]))))

    if not is_full:
        results.append((True, "core 变体(full=False)：跳过 F1..F9/16 组/U-9.1/1-1024/UI 验证"))
        return results

    ar_dig_lbl: dict[str, int] = {}
    ar_cc_lbl: dict[str, int] = {}
    if anti_replay:
        speck_addr = DIG_BLOCK_BASE + 110
        _, ar_cc_lbl = _build_ar_cc_block(key, speck_addr)
        _, ar_dig_lbl = _build_ar_dig_block(ar_cc_lbl["ar_write_pktlen"])
    _cave_blob, lbl = _build_cave(
        unlock_1024, ui_redesign, overdrive_11=overdrive_11,
        ar_atk_ui_addr=ar_dig_lbl.get("ar_main_atk_ui"),
    )
    _cave2_blob, lbl2 = _build_cave2(f9_ar_draw_addr=ar_dig_lbl.get("ar_f9_draw_ar"))
    _cave3_blob, lbl3 = _build_cave3(unlock_1024, overdrive_11) if (unlock_1024 or overdrive_11) else (b"", {})

    # 8g) C.Fn F1..F9 导航 + 原版 F8 COLOR 100% 恢复验证 + F8/F9 段码隔离 + F8 CT HV 防下溢
    nav_7_8 = _uc_run_cfn_handler(patched, CFN_INC_HANDLER, 7, 0, 5, edit=0)
    nav_8_0 = _uc_run_cfn_handler(patched, CFN_INC_HANDLER, 8, 0, 5, edit=0)
    nav_0_8 = _uc_run_cfn_handler(patched, CFN_DEC_HANDLER, 0, 0, 5, edit=0)
    nav_ok = (nav_7_8["error"] is None and nav_7_8["item"] == 8
              and nav_8_0["error"] is None and nav_8_0["item"] == 0
              and nav_0_8["error"] is None and nav_0_8["item"] == 8)

    v_ct_on = _uc_level_lookup(patched, color_flag=1, key_flag=1, pwr=0x50)
    v_ct_off = _uc_level_lookup(patched, color_flag=0, key_flag=1, pwr=0x50)
    v_orig_ct = _uc_level_lookup(orig, color_flag=1, key_flag=0, pwr=0x50, m_addr=0x0800CCFA)
    v_ct_min = _uc_level_lookup(patched, color_flag=1, key_flag=1, pwr=0x64 if unlock_1024 else 0x50)
    want_ct_min = 73 if unlock_1024 else v_orig_ct
    v_ct_od = _uc_level_lookup(patched, color_flag=1, key_flag=1, pwr=0x00, od11=1 if overdrive_11 else 0)
    want_ct_od = 8500 if overdrive_11 else 5400
    clr_f8, clr_f9 = _uc_ui_clear(patched)
    if unlock_1024:
        o_c0, e_c0 = _uc_call_ex(patched, lbl3["ct_idx_clamp"], {}, {0: 0x00})
        o_c5, e_c5 = _uc_call_ex(patched, lbl3["ct_idx_clamp"], {}, {0: 0x50})
        o_c6, e_c6 = _uc_call_ex(patched, lbl3["ct_idx_clamp"], {}, {0: 0x64})
        ct_hv_ok = (e_c0 is None and o_c0["r0"] == 0x50
                    and e_c5 is None and o_c5["r0"] == 0x00
                    and e_c6 is None and o_c6["r0"] == 0x00)
    else:
        ct_hv_ok = True
    f8_restored_ok = (
        nav_ok and v_ct_on == v_orig_ct and v_ct_off != v_ct_on
        and v_ct_min == want_ct_min and v_ct_od == want_ct_od
        and clr_f8 == 0 and clr_f9 == 1 and ct_hv_ok
    )
    results.append((f8_restored_ok,
                    "C.Fn F1..F9 导航(%s) + 原版 F8 COLOR 100%% 恢复: CT=%dµs(原版%d)/普通=%dµs, "
                    "CT+最低档=%dµs, CT+顶档=%dµs, ui_clear(F8=%d,F9=%d), ct_hv=%s"
                    % (nav_ok, v_ct_on, v_orig_ct, v_ct_off, v_ct_min, v_ct_od, clr_f8, clr_f9, ct_hv_ok)))

    # C.Fn F8(COLOR) 与 F9(KEY: OFF/On/Ar) 页段码隔离验证
    o_f8, e_f8 = _uc_call_ex(patched, CFN_RENDER_FN, {
        0x200001A7: b"\x07", 0x200001A6: b"\x00",
        SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 0, 0, 1, 0]), LCD_BUF: bytes(16),
    })
    o_f9_1, e_f9_1 = _uc_call_ex(patched, CFN_RENDER_FN, {
        0x200001A7: b"\x08", 0x200001A6: b"\x00",
        SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 0, 0, 0, 1]), LCD_BUF: bytes(16),
    })
    o_f9_0, e_f9_0 = _uc_call_ex(patched, CFN_RENDER_FN, {
        0x200001A7: b"\x08", 0x200001A6: b"\x00",
        SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 0, 0, 0, 0]), LCD_BUF: bytes(16),
    })
    bf8 = bytes(o_f8["uc"].mem_read(LCD_BUF, 16)) if e_f8 is None else bytes(16)
    bf9_1 = bytes(o_f9_1["uc"].mem_read(LCD_BUF, 16)) if e_f9_1 is None else bytes(16)
    bf9_0 = bytes(o_f9_0["uc"].mem_read(LCD_BUF, 16)) if e_f9_0 is None else bytes(16)
    ar_f9_ok = True
    bf9_2 = bytes(16)
    if anti_replay:
        o_f9_2, e_f9_2 = _uc_call_ex(patched, CFN_RENDER_FN, {
            0x200001A7: b"\x08", 0x200001A6: b"\x00",
            SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 0, 0, 0, 2]), LCD_BUF: bytes(16),
        })
        bf9_2 = bytes(o_f9_2["uc"].mem_read(LCD_BUF, 16)) if e_f9_2 is None else bytes(16)
        ar_f9_ok = (e_f9_2 is None and _seg_is_lit(bf9_2, 31, 0) and not _seg_is_lit(bf9_2, 28, 1)
                    and bf9_2 != bf9_1 and bf9_2 != bf9_0 and bf9_2[1:4] != bytes(3))
    cfn_lcd_ok = (
        e_f8 is None and e_f9_1 is None and e_f9_0 is None
        and _seg_is_lit(bf8, 28, 1) and not _seg_is_lit(bf8, 31, 0)
        and _seg_is_lit(bf9_1, 31, 0) and not _seg_is_lit(bf9_1, 28, 1)
        and _seg_is_lit(bf9_0, 31, 0) and bf9_1 != bf9_0
        and bf9_1[8] != bf8[8] and ar_f9_ok
    )
    results.append((cfn_lcd_ok,
                    "C.Fn F8/F9 段码隔离验证: F8(COLOR=%s,WL=%s) vs F9(COLOR=%s,WL=%s,On!=OFF=%s,Ar=%s[%s])"
                    % (_seg_is_lit(bf8, 28, 1), _seg_is_lit(bf8, 31, 0),
                       _seg_is_lit(bf9_1, 28, 1), _seg_is_lit(bf9_1, 31, 0), bf9_1 != bf9_0,
                       ar_f9_ok, bf9_2[1:4].hex(" ") if anti_replay else "n/a")))

    # 8h) Flash 持久化回环 (F8 COLOR + 独立 F9 KEY(0/1/2) + 16 组 EXT_GRP @+0x0F) + 擦除/旧记录兼容
    try:
        rec1 = _uc_record_builder(patched, f8=1, f9=1, ext_grp=6)
        ld1 = _uc_record_load(patched, rec1)
        rec2 = _uc_record_builder(patched, f8=1, f9=2, ext_grp=16)
        ld2 = _uc_record_load(patched, rec2)
        legacy_rec = bytearray(rec1)
        legacy_rec[0x0F] = 0xFF
        lg_loaded = _uc_record_load(patched, bytes(legacy_rec))
        ok_fl = (len(rec1) == 0x20 and rec1[0x1F] == 1 and rec1[0x1E] == 37
                 and rec1[0x0F] == (0x80 | (1 << 4) | 5)
                 and ld1[ID_IDX] == 37 and ld1[7] == 1 and ld1[8] == 1 and ld1[9] == 6
                 and rec2[0x0F] == (0x80 | (2 << 4) | 15)
                 and ld2[ID_IDX] == 37 and ld2[7] == 1 and ld2[8] == 2 and ld2[9] == 16
                 and lg_loaded[7] == 1 and lg_loaded[8] == 0 and lg_loaded[9] == 0)
        results.append((ok_fl,
                        "Flash 持久化回环: On(0x%02X->F9=%d,GRP=%d), Ar(0x%02X->F9=%d,GRP=%d), 擦除回落=(%d,%d)"
                        % (rec1[0x0F], ld1[8], ld1[9], rec2[0x0F], ld2[8], ld2[9],
                           lg_loaded[8], lg_loaded[9])))
    except Exception as exc:  # noqa: BLE001
        results.append((False, "Flash 持久化回环验证失败: %s" % exc))

    # 8i) 固件版本号 U - 9 . 1 段码屏验证 (0x080090BA..0x080090E8)
    ver_stack = struct.pack("<IIIIII", 0, 0, 0, 0, 0, UC_SENTINEL | 1)
    o_vp, e_vp = _uc_call_ex(patched, 0x080090BA, {LCD_BUF: bytes(16), UC_STACK: ver_stack},
                             patch_flash={0x080090E8: bytes.fromhex("f8bd")})
    o_vo, e_vo = _uc_call_ex(orig, 0x080090BA, {LCD_BUF: bytes(16), UC_STACK: ver_stack},
                             patch_flash={0x080090E8: bytes.fromhex("f8bd")})
    bv_p = bytes(o_vp["uc"].mem_read(LCD_BUF, 16)) if e_vp is None else bytes(16)
    bv_o = bytes(o_vo["uc"].mem_read(LCD_BUF, 16)) if e_vo is None else bytes(16)
    ver_ok = (e_vp is None and e_vo is None and bv_p != bv_o
              and _seg_is_lit(bv_p, 3, 2) and _seg_is_lit(bv_p, 7, 3)
              and bv_p[2:5] != bv_o[2:5])
    results.append((ver_ok,
                    "版本显示 VA 段码验证 (U-9.1 vs 原版 U-1.3): '-'=%s, '.'=%s, buf=[%s]"
                    % (_seg_is_lit(bv_p, 3, 2), _seg_is_lit(bv_p, 7, 3), bv_p[:6].hex(" "))))

    # 8i2) 全 16 组 (A..F, 0..9) 全链路验证: GR 循环 + 10 段 VA 显示 + 2.4G RX 0xA9 匹配/拒收 + 本机/RX 脉冲
    ext_seq: list[int] = []
    leg_seq: list[int] = []
    cur_ext, cur_leg = 0, 1
    gr_ok = True
    for _ in range(16):
        o_gr, e_gr = _uc_call_ex(patched, 0x08006132, {
            UI_BASE + 0x19: bytes([cur_leg]),
            EXT_GRP_ADDR: bytes([cur_ext]),
        }, {0: UI_BASE, 1: 1})
        if e_gr is not None:
            gr_ok = False
            break
        cur_ext = o_gr["uc"].mem_read(EXT_GRP_ADDR, 1)[0]
        cur_leg = o_gr["uc"].mem_read(UI_BASE + 0x19, 1)[0]
        ext_seq.append(cur_ext)
        leg_seq.append(cur_leg)
    gr_ok = (gr_ok and ext_seq == list(range(2, 17)) + [1]
             and all(1 <= v <= 5 for v in leg_seq) and leg_seq[:4] == [2, 3, 4, 5] and leg_seq[-1] == 1)

    g_bufs: dict[str, bytes] = {}
    gdisp_ok = True
    for nm, ext_v, leg_v in (("A", 1, 1), ("E", 5, 5), ("F", 6, 5), ("0", 7, 5), ("5", 12, 5), ("9", 16, 5)):
        o_gd, e_gd = _uc_call_ex(patched, 0x08004C28, {
            EXT_GRP_ADDR: bytes([ext_v]), LCD_BUF: bytes(16),
        }, {0: leg_v})
        if e_gd is not None:
            gdisp_ok = False
            break
        bg = bytes(o_gd["uc"].mem_read(LCD_BUF, 16))
        g_bufs[nm] = bg
        if not _seg_is_lit(bg, 23, 0) or sum(bg) == 0:
            gdisp_ok = False
    gdisp_ok = gdisp_ok and len(set(g_bufs.values())) == 6

    max_pwr_t = 0x64 if unlock_1024 else 0x50
    def _rx_a9(ext_v: int, leg_v: int, wire_g: int, val: int, init_p: int = 0x20, init_od: int = 0) -> tuple[int, int]:
        o_rx, e_rx = _uc_call_ex(patched, 0x0800ADE8, {
            0x200001A9: bytes([leg_v]),
            0x200001A1: b"\x01",
            0x200001E3: b"\x01",
            0x200001CC: bytes([init_p] * 6),
            EXT_GRP_ADDR: bytes([ext_v]),
            OD11_FLAG_ADDR: bytes([init_od]),
        }, {0: wire_g, 1: 0xBC, 2: val})
        if e_rx is not None:
            return -1, -1
        return o_rx["uc"].mem_read(0x200001CC + leg_v, 1)[0], o_rx["uc"].mem_read(OD11_FLAG_ADDR, 1)[0]

    rx_a = _rx_a9(1, 1, 0x0A, max_pwr_t)
    rx_f = _rx_a9(6, 5, 0x0F, max_pwr_t)
    rx_0 = _rx_a9(7, 5, 0x00, 0x00, init_p=0x30, init_od=1 if overdrive_11 else 0)
    rx_9 = _rx_a9(16, 5, 0x09, RF_OD11_CODE if overdrive_11 else 0x00)
    rx_all = _rx_a9(16, 5, 0x50, RF_OD11_CODE if overdrive_11 else max_pwr_t)
    rx_rej = _rx_a9(6, 5, 0x0E, 0x00, init_p=0x33)
    want_od_rx = (0x00, 1) if overdrive_11 else (0x00, 0)
    want_all_rx = (0x00, 1) if overdrive_11 else (max_pwr_t, 0)
    rx_grp_ok = (rx_a == (max_pwr_t, 0) and rx_f == (max_pwr_t, 0)
                 and rx_0 == (0x00, 0) and rx_9 == want_od_rx
                 and rx_all == want_all_rx and rx_rej == (0x33, 0))

    mode_pulse_ok = True
    if unlock_1024 or overdrive_11:
        for grp_i in (0, 5):
            o_p1, e_p1 = _uc_call_ex(patched, LEVEL_LOOKUP, {
                0x200001A9: bytes([grp_i]),
                0x200001CC: bytes([max_pwr_t] * 6),
                0x20000160: struct.pack("<I", 0x0800D718),
                OD11_FLAG_ADDR: b"\x00",
            })
            o_p2, e_p2 = _uc_call_ex(patched, LEVEL_LOOKUP, {
                0x200001A9: bytes([grp_i]),
                0x200001CC: bytes([0x00] * 6),
                0x20000160: struct.pack("<I", 0x0800D718),
                OD11_FLAG_ADDR: bytes([1 if overdrive_11 else 0]),
            })
            want_min = 73 if unlock_1024 else 109
            want_top = 8500 if overdrive_11 else 5400
            if e_p1 is not None or o_p1["r0"] != want_min or e_p2 is not None or o_p2["r0"] != want_top:
                mode_pulse_ok = False
    results.append((gr_ok and gdisp_ok and rx_grp_ok and mode_pulse_ok,
                    "16 组全链路: GR循环=%s, 10段VA互异(A/E/F/0/5/9)=%s, "
                    "RX(A=%s,F=%s,0=%s,9=%s,ALL=%s,拒E=%s), 本机/RX脉冲=%s"
                    % (gr_ok, gdisp_ok, rx_a, rx_f, rx_0, rx_9, rx_all, rx_rej, mode_pulse_ok)))

    # 8i2) 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) + 原版 0xB9 回归 Unicorn 实证
    def _rx_nttl(wire_g: int, key_b: int, val_b: int, *,
                 ext_v: int = 1, leg_v: int = 1, init_ttl: int = 0x77, init_brand: int = 3):
        o_n, e_n = _uc_call_ex(patched, 0x0800ADE8, {
            0x200001A9: bytes([leg_v]),
            0x200001A1: b"\x00",       # TTL 模式
            0x200001B1: bytes([init_brand]),
            0x200001E3: b"\x01",
            0x200001EF: bytes([init_ttl] * 6),
            EXT_GRP_ADDR: bytes([ext_v]),
            NTTL_STATE_RAM: bytes(4),
        }, {0: wire_g, 1: key_b, 2: val_b})
        if e_n is not None:
            return None
        uc_n = o_n["uc"]
        return (
            uc_n.mem_read(0x200001EF + leg_v, 1)[0],
            uc_n.mem_read(0x200001B1, 1)[0],
            bytes(uc_n.mem_read(NTTL_STATE_RAM, 4)),
        )

    for group, value, expected in ((11, 45, 55), (10, 23, 30), (10, 43, 45),
                                   (10, 47, 45), (10, 48, 50), (10, 72, 60), (10, 0xFF, 55)):
        call, error = _uc_call_ex(patched, 0x0800ADE8, {
            0x200001A9: bytes([1]), EXT_GRP_ADDR: bytes([1]),
            0x20000195: bytes([7, 0, 55]),
        }, {0: group, 1: 0xD8, 2: value})
        good = error is None and call["uc"].mem_read(0x20000195, 3) == bytes([7, 0, expected])
        results.append((good, f"AD300 modeling CCT group={group} D8={value} target={expected}"))

    nttl_hdr_ok = all(
        (r := _rx_nttl(0x50, native_ttl_rx.KEY_HDR, h)) is not None
        and r[0] == 0x77 and r[1] == 3 and r[2][0] == h
        for h in native_ttl_rx.TEST_BRAND_HDRS + native_ttl_rx.TEST_BRAND_HDRS_HSS
    )
    nttl_tel_ok = all(
        (r := _rx_nttl(g, k, v)) is not None and r[0] == 0x77 and r[1] == 3
        and (k != native_ttl_rx.KEY_WIRE or r[2][1] == v)
        for g, k, v in native_ttl_rx.TEST_TELEMETRY_FRAMES
    )
    r_msk = _rx_nttl(0x50, native_ttl_rx.KEY_EFF, native_ttl_rx.TEST_PREFLASH_MASK)
    r_mis = _rx_nttl(0x0B, native_ttl_rx.KEY_EFF, 0x58, ext_v=1, leg_v=1)
    nttl_e5_ok = (
        r_msk is not None and r_msk[0] == 0x77 and r_msk[1] == 3 and r_msk[2][2] == native_ttl_rx.TEST_PREFLASH_MASK
        and r_mis is not None and r_mis[0] == 0x77 and r_mis[1] == 3 and r_mis[2] == bytes(4)
        and all(
            (r := _rx_nttl(0x0A, native_ttl_rx.KEY_EFF, eff, ext_v=1, leg_v=1)) is not None
            and r[0] == eff and r[1] == native_ttl_rx.STOCK_BRAND_8EV and r[2][3] == eff
            for eff in native_ttl_rx.TEST_EFF_B0S
        )
        and (rf := _rx_nttl(0x0F, native_ttl_rx.KEY_EFF, 0x58, ext_v=6, leg_v=5)) is not None
        and rf[0] == 0x58 and rf[1] == native_ttl_rx.STOCK_BRAND_8EV and rf[2][3] == 0x58
    )
    nttl_b9_ok = all(
        (r := _rx_nttl(0x0A, native_ttl_rx.KEY_STOCK_TTL, v, init_brand=3)) is not None
        and r[0] == v and r[1] == 3 and r[2] == bytes(4)
        for v in native_ttl_rx.TEST_STOCK_B9_VALS
    )
    results.append((
        nttl_hdr_ok and nttl_tel_ok and nttl_e5_ok and nttl_b9_ok,
        "多品牌 Native TTL RX (0xE0..0xE5 + 0xB9回归) Unicorn 实证: "
        "6品牌0xE0=%s, 遥测0xE1..0xE4=%s, 0xE5掩码/拒收/16组全范围至1/8192=%s, 0xB9回归=%s"
        % (nttl_hdr_ok, nttl_tel_ok, nttl_e5_ok, nttl_b9_ok),
    ))

    # 8j) __scatterload / 3 硬件版本表初始化与 rev0 无损重定向验证
    from unicorn import UcError, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_SP, UC_ARM_REG_R0, UC_ARM_REG_R1,
                                   UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4,
                                   UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7)
    uc_sc = _uc_new(patched)
    uc_sc.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop() if a == 0x08003560 else None)
    uc_sc.reg_write(UC_ARM_REG_SP, UC_STACK)
    sc_ok = False
    try:
        uc_sc.emu_start(0x08003549, 0, 0, 50000)
        ptrs_sc = struct.unpack("<5I", bytes(uc_sc.mem_read(0x20000158, 20)))
        sc_ok = ptrs_sc == (0x0800D740, 0x0800CD9C, 0x0800D718, 0x0800D7E2, 0x0800D884)
    except UcError:
        sc_ok = False

    rev_ok = sc_ok
    rev_info = ["scatter=%s" % sc_ok]
    for rev, entry, want_m, want_ct, want_ttl, want_hss in (
        (0, HW_REV_INIT_FN, 0x0800D740, 0x0800CD9C, 0x0800D718, 0x0800D884),
        (1, HW_REV_INIT_FN, 0x0800D116, 0x0800D1B8, 0x0800D2FC, 0x0800D468),
        (2, 0x0800C69C,     0x0800D532, 0x0800D5D4, 0x0800D718, 0x0800D884),
    ):
        uc_r = _uc_new(patched, pre_ram={0x20000300: bytes([0, 0, rev, 0])})
        uc_r.reg_write(UC_ARM_REG_R0, rev)
        uc_r.reg_write(UC_ARM_REG_R1, 0x20000158)
        uc_r.reg_write(UC_ARM_REG_R2, 0x2000015C)
        uc_r.reg_write(UC_ARM_REG_R3, 0x20000160)
        uc_r.reg_write(UC_ARM_REG_R7, 0x20000164)
        uc_r.reg_write(UC_ARM_REG_R4, 0x20000300)
        uc_r.reg_write(UC_ARM_REG_R5, 0)
        uc_r.reg_write(UC_ARM_REG_R6, 2)
        uc_r.mem_write(UC_STACK - 0x28, b"\x00" * 0x24 + struct.pack("<I", UC_SENTINEL | 1))
        uc_r.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop() if a == UC_SENTINEL else None)
        uc_r.reg_write(UC_ARM_REG_SP, UC_STACK - 0x28)
        try:
            uc_r.emu_start(entry | 1, 0, 0, 5000)
            ptrs = struct.unpack("<5I", bytes(uc_r.mem_read(0x20000158, 20)))
            ok_r = (ptrs[0] == want_m and ptrs[1] == want_ct
                    and ptrs[2] == want_ttl and ptrs[4] == want_hss)
            rev_ok = rev_ok and ok_r
            rev_info.append("rev%d(M=0x%08X,TTL=0x%08X)" % (rev, ptrs[0], ptrs[2]))
        except UcError:
            rev_ok = False
            rev_info.append("rev%d(ERR)" % rev)
    results.append((rev_ok, "3 硬件版本表初始化 & rev0 无损重定向验证: " + ", ".join(rev_info)))

    if unlock_1024 or overdrive_11:
        # 1) M 脉宽查表 (rev0/2 & rev1) + 1/2 对照 + 标准 1/1(5400µs) + 1.1/1(OD11=1 -> 8500µs) + muldiv@485V
        pulse_ok = True
        pulse_parts = []
        for rev_name, ttl_addr, w1024, w512, w256, w2 in (
            ("rev0/2", 0x0800D718, 73, 89, 109, 1300),
            ("rev1",   0x0800D2FC, 61, 74, 91,  1250),
        ):
            vals = {}
            pwr_tags = (("1024", 0x64), ("512", 0x5A), ("256", 0x50), ("2", 0x0A), ("1", 0x00), ("oob", 0xFF))
            for tag, pwr in pwr_tags:
                o, e = _uc_call_ex(patched, LEVEL_LOOKUP, {
                    0x200001A9: b"\x00",
                    0x200001CC: bytes([pwr]),
                    0x20000160: struct.pack("<I", ttl_addr),
                    OD11_FLAG_ADDR: b"\x00",
                })
                vals[tag] = o["r0"] if e is None else -1
            if overdrive_11:
                o_od, e_od = _uc_call_ex(patched, LEVEL_LOOKUP, {
                    0x200001A9: b"\x00",
                    0x200001CC: b"\x00",
                    0x20000160: struct.pack("<I", ttl_addr),
                    OD11_FLAG_ADDR: b"\x01",
                })
                w11 = o_od["r0"] if e_od is None else -1
                # 非 1/1 档即使 OD11=1 误置也不能输出 8500
                o_half_od, e_ho = _uc_call_ex(patched, LEVEL_LOOKUP, {
                    0x200001A9: b"\x00",
                    0x200001CC: b"\x01",
                    0x20000160: struct.pack("<I", ttl_addr),
                    OD11_FLAG_ADDR: b"\x01",
                })
                w_half_od = o_half_od["r0"] if e_ho is None else -1
            else:
                w11, w_half_od = 5400, 0
            if unlock_1024:
                ok_v = (vals["1024"] == w1024 and vals["512"] == w512 and vals["256"] == w256
                        and vals["2"] == w2 and vals["1"] == 5400 and vals["oob"] == w1024
                        and 61 <= vals["1024"] < vals["512"] < vals["256"] < vals["2"] < vals["1"]
                        and (not overdrive_11 or (w11 == 8500 and w_half_od < 5400)))
                pulse_parts.append("%s:%d/%d/%d/%d/%d%sµs(oob=%d)" % (
                    rev_name, vals["1024"], vals["512"], vals["256"], vals["2"], vals["1"],
                    "/%d" % w11 if overdrive_11 else "", vals["oob"]))
            else:
                ok_v = (vals["256"] == w256 and vals["2"] == w2 and vals["1"] == 5400 and vals["oob"] == w256
                        and 91 <= vals["256"] < vals["2"] < vals["1"]
                        and (not overdrive_11 or (w11 == 8500 and w_half_od < 5400)))
                pulse_parts.append("%s:%d/%d/%d%sµs(oob=%d)" % (
                    rev_name, vals["256"], vals["2"], vals["1"],
                    "/%d" % w11 if overdrive_11 else "", vals["oob"]))
            pulse_ok = pulse_ok and ok_v
        o_md, e_md = _uc_call_ex(patched, 0x0800ADAC, {
            0x200001A1: b"\x00",
            0x20000493: b"\x00",
        }, {0: 8500, 1: 485, 2: 495})
        want_md = (8500 * 495 * 495) // (485 * 485) if overdrive_11 else 5500
        pulse_ok = pulse_ok and (e_md is None and o_md["r0"] == want_md)
        results.append((pulse_ok,
                        "%s 脉宽查表与下限保护(muldiv@485V=%dµs): %s"
                        % (("1/1024" if unlock_1024 else "1/256") + ("+1.1/1" if overdrive_11 else ""),
                           o_md["r0"] if e_md is None else -1, ", ".join(pulse_parts))))

        # 2) M 功率 VA 段码缓冲 0x20000430 渲染验证（标准 1/1 显示 "1/1"，OD11=1 显示 "1.1"，1/2 及 1/1024 0.0/0.5）
        def _m_disp(pval: int, od11: int = 0) -> tuple[bytes, str | None]:
            o, e = _uc_call_ex(patched, M_DISP_FN, {
                0x200001A8: b"\x01",
                0x200001A9: b"\x00",
                0x200001CC: bytes([pval] * 6),
                OD11_FLAG_ADDR: bytes([od11 & 1]),
                LCD_BUF: bytes(16),
            })
            return (bytes(o["uc"].mem_read(LCD_BUF, 16)) if e is None else bytes(16)), e
        mb_full, e_full = _m_disp(0x00, 0)
        mb_half, e_half = _m_disp(0x0A, 0)
        half_ok = (e_half is None and _seg_is_lit(mb_half, 22, 3) and not _seg_is_lit(mb_half, 17, 0)
                   and (mb_half[10] & 0x7F) == 0x3D and (mb_half[9] & 0x7F) == 0 and (mb_half[8] & 0x77) == 0)
        full_ok = (e_full is None and _seg_is_lit(mb_full, 22, 3) and not _seg_is_lit(mb_full, 17, 0)
                   and (mb_full[10] & 0x7F) == 0x50 and (mb_full[9] & 0x7F) == 0 and (mb_full[8] & 0x77) == 0)
        m_parts = [
            "1/1(OD=0->1/=%s,dot=%s,b10=0x%02X)"
            % (_seg_is_lit(mb_full, 22, 3), _seg_is_lit(mb_full, 17, 0), mb_full[10])
        ]
        if overdrive_11:
            mb_11, e_11 = _m_disp(0x00, 1)
            od_disp_ok = (e_11 is None and not _seg_is_lit(mb_11, 22, 3) and _seg_is_lit(mb_11, 17, 0)
                          and (mb_11[10] & 0x7F) == 0 and (mb_11[9] & 0x7F) == 0x50
                          and (mb_11[8] & 0x77) == 0x50 and (mb_11[6] & 0x37) == 0)
            full_ok = full_ok and od_disp_ok
            m_parts.append("1.1/1(OD=1->1/=%s,dot=%s,b9=0x%02X,b8=0x%02X)"
                           % (_seg_is_lit(mb_11, 22, 3), _seg_is_lit(mb_11, 17, 0), mb_11[9], mb_11[8]))
        m_disp_ok = half_ok and full_ok
        if unlock_1024:
            mb00, e00 = _m_disp(0x64, 0)
            mb05, e05 = _m_disp(0x5F, 0)
            mb512, e512 = _m_disp(0x57, 0)
            m1024_ok = (e00 is None and e05 is None and e512 is None
                        and _seg_is_lit(mb00, 22, 3) and not _seg_is_lit(mb00, 17, 0)
                        and (mb00[10] & 0x7F) == 0x5F and (mb00[9] & 0x7F) == 0x3D
                        and (mb00[8] & 0x77) == 0x72 and (mb00[6] & 0x37) == 0
                        and _seg_is_lit(mb05, 22, 3) and not _seg_is_lit(mb05, 17, 0)
                        and (mb05[10] & 0x7F) == 0x5F and (mb05[9] & 0x7F) == 0x3D
                        and (mb05[8] & 0x77) == 0x72 and (mb05[6] & 0x37) == 0x27
                        and _seg_is_lit(mb512, 22, 3) and not _seg_is_lit(mb512, 17, 0)
                        and (mb512[10] & 0x7F) == 0x6B and (mb512[6] & 0x37) == 0x37)
            m_disp_ok = m_disp_ok and m1024_ok
            m_parts.append("1/024(1/=%s,b10=0x%02X,b9=0x%02X,b8=0x%02X), +0.5(b6=0x%02X), 1/512+0.3(b6=0x%02X)"
                           % (_seg_is_lit(mb00, 22, 3), mb00[10], mb00[9], mb00[8], mb05[6], mb512[6]))
        results.append((m_disp_ok, "M 功率段码验证: " + ", ".join(m_parts)))

    if overdrive_11:
        # 2b) 独立 1.1/1 顶档全链路阶梯验证: 1/2+0.9 -> 1/1 -> 1.1/1 -> 1/1 -> 1/2+0.9 + 粗调 + RF + t0.1
        def _step_od(handler: int, pwr: int, od11: int = 0, coarse: int = 0) -> tuple[int, int]:
            o, e = _uc_call_ex(patched, handler, {
                UI_MODE_FLAG: b"\x00",
                UI_BASE + 0x08: b"\x00",
                UI_BASE + 0x15: b"\x00",
                UI_BASE + 0x13: b"\x00",
                UI_BASE + 0x11: b"\x01",
                UI_BASE + 0x19: b"\x00",
                UI_BASE + 0x2E: struct.pack("<H", coarse),
                0x200001CC: bytes([pwr] * 6),
                SETTINGS_BASE: bytes(SETTINGS_SIZE),
                OD11_FLAG_ADDR: bytes([od11 & 1]),
            })
            if e is not None:
                return -1, -1
            return o["uc"].mem_read(0x200001CC, 1)[0], o["uc"].mem_read(OD11_FLAG_ADDR, 1)[0]

        def _rf_m(rf_pwr: int, init_pwr: int = 0x00, init_od: int = 1) -> tuple[int, int]:
            from unicorn.arm_const import UC_ARM_REG_R2
            uc_rf = _uc_new(patched, pre_ram={
                0x200001CC: bytes([init_pwr] * 6),
                OD11_FLAG_ADDR: bytes([init_od & 1]),
                UC_STACK: struct.pack("<II", 0, UC_SENTINEL | 1),  # [sp]=grp 0, [sp+4]=sentinel
            }, patch_flash={0x0800B0EA: bytes.fromhex("08bd")})   # pop {r3, pc}
            calls_rf: list[tuple] = []
            st_rf = _uc_run(uc_rf, 0x0800B074, calls_rf, regs={UC_ARM_REG_R2: rf_pwr})
            if st_rf["error"]:
                return -1, -1
            return uc_rf.mem_read(0x200001CC, 1)[0], uc_rf.mem_read(OD11_FLAG_ADDR, 1)[0]

        max_p = 0x64 if unlock_1024 else 0x50
        s_to_11 = _step_od(CFN_INC_HANDLER, 0x01, 0, 0)       # 1/2+0.9 -> 1/1 (0, 0)
        s_to_od = _step_od(CFN_INC_HANDLER, 0x00, 0, 0)       # 1/1 -> 1.1/1 (0, 1)
        s_cap_od = _step_od(CFN_INC_HANDLER, 0x00, 1, 0)      # 1.1/1 + -> (0, 1)
        s_crs_to_11 = _step_od(CFN_INC_HANDLER, 0x05, 0, 0x20)  # coarse 1/2+0.5 +1EV -> (0, 0) 不跳过 1/1
        s_crs_to_od = _step_od(CFN_INC_HANDLER, 0x00, 0, 0x20)  # coarse 1/1 +1EV -> (0, 1)
        s_back_11 = _step_od(CFN_DEC_HANDLER, 0x00, 1, 0)     # 1.1/1 - -> 1/1 (0, 0)
        s_back_half9 = _step_od(CFN_DEC_HANDLER, 0x00, 0, 0)  # 1/1 - -> 1/2+0.9 (1, 0)
        s_crs_dec1 = _step_od(CFN_DEC_HANDLER, 0x00, 1, 0x20) # coarse 1.1/1 -1EV -> (0, 0)
        s_crs_dec2 = _step_od(CFN_DEC_HANDLER, 0x00, 0, 0x20) # coarse 1/1 -1EV -> (0x0A, 0)
        s_off_dec = _step_od(CFN_DEC_HANDLER, 0xFF, 1, 0)     # OFF - -> (max_p, 0)
        s_off_inc = _step_od(CFN_INC_HANDLER, 0xFF, 1, 0)     # OFF + -> (max_p, 0)

        rf_fe = _rf_m(RF_OD11_CODE, 0x05, 0)                  # RF 0xFE -> (0, 1)
        rf_00 = _rf_m(0x00, 0x00, 1)                          # RF 0x00 -> (0, 0)
        rf_01 = _rf_m(0x01, 0x00, 1)                          # RF 0x01 -> (1, 0)
        rf_max = _rf_m(max_p, 0x00, 1)                        # RF max -> (max_p, 0)
        rf_ff = _rf_m(0xFF, 0x00, 1)                          # RF OFF -> (0xFF, 0)

        # t01_pulse_101 在 1/1 (OD=0 -> 5400µs) vs 1.1/1 (OD=1 -> 8500µs)，且 T01_DISP_FN 正常钳位渲染 1/220s 无崩溃
        o_tp1, e_tp1 = _uc_call_ex(patched, lbl["t01_pulse_101"], {
            0x20000160: struct.pack("<I", 0x0800D718),
            OD11_FLAG_ADDR: b"\x00",
        }, {0: max_p})
        o_tp11, e_tp11 = _uc_call_ex(patched, lbl["t01_pulse_101"], {
            0x20000160: struct.pack("<I", 0x0800D718),
            OD11_FLAG_ADDR: b"\x01",
        }, {0: max_p})
        o_t11, e_t11 = _uc_call_ex(patched, T01_DISP_FN, {
            SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 1, 0, 0, 1]),
            0x200001A1: b"\x01",
            0x20000160: struct.pack("<I", 0x0800D718),
            OD11_FLAG_ADDR: b"\x01",
            LCD_BUF: bytes(16),
        }, {0: 0x00})
        tb_11 = bytes(o_t11["uc"].mem_read(LCD_BUF, 16)) if e_t11 is None else b""

        od_chain_ok = (
            s_to_11 == (0x00, 0) and s_to_od == (0x00, 1) and s_cap_od == (0x00, 1)
            and s_crs_to_11 == (0x00, 0) and s_crs_to_od == (0x00, 1)
            and s_back_11 == (0x00, 0) and s_back_half9 == (0x01, 0)
            and s_crs_dec1 == (0x00, 0) and s_crs_dec2 == (0x0A, 0)
            and s_off_dec == (max_p, 0) and s_off_inc == (max_p, 0)
            and rf_fe == (0x00, 1) and rf_00 == (0x00, 0) and rf_01 == (0x01, 0)
            and rf_max == (max_p, 0) and rf_ff == (0xFF, 0)
            and e_tp1 is None and o_tp1["r0"] == 5400
            and e_tp11 is None and o_tp11["r0"] == 8500
            and e_t11 is None and tb_11 != bytes(16) and _seg_is_lit(tb_11, 3, 0)
        )
        results.append((od_chain_ok,
                        "1.1/1 独立顶档全链路验证: 1/2+0.9+->%s->+:%s->-:%s->-:%s, "
                        "+1EV=%s, RF(0xFE->%s,0x00->%s,0x%02X->%s)"
                        % (s_to_11, s_to_od, s_back_11, s_back_half9,
                           s_crs_to_11, rf_fe, rf_00, max_p, rf_max)))

    if unlock_1024:
        # 3) HSS 101 项查表与越界钳位 (0x08006004)
        results.append(hss_cm0.verify_studio(DEVICE["id"], patched, 0x08003000))
        hss_vals = {}
        for tag, pwr in (("1024", 0x64), ("256", 0x50), ("1", 0x00), ("oob", 0xFF)):
            o, e = _uc_call_ex(patched, HSS_LOOKUP_FN, {
                0x200001A9: b"\x00",
                0x200001CC: bytes([pwr]),
                0x20000168: struct.pack("<I", 0x0800D884),
            })
            if e is None:
                lo = struct.unpack("<H", o["uc"].mem_read(0x2000020A, 2))[0]
                hi = struct.unpack("<H", o["uc"].mem_read(0x200001FA, 2))[0]
                hss_vals[tag] = (hi << 8) | lo
            else:
                hss_vals[tag] = -1
        hss_ok = (hss_vals["1024"] == 0x320C and hss_vals["256"] == 12820
                  and hss_vals["1"] == 7770 and hss_vals["oob"] == 0x320C)
        results.append((hss_ok, "HSS 101 项查表(1/1024|1/256|1/1|OOB): %s" % hss_vals))

        # 4) t0.1 显示 0x08004AE4 (F8=0 常规 TTL_101 + F8=1 色温防越界安全回落)
        def _t01(ttl_addr: int, pwr: int, f8: int = 0) -> tuple[bytes, str | None]:
            o, e = _uc_call_ex(patched, T01_DISP_FN, {
                SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 1, 0, f8 & 1, 1]),
                0x200001A1: b"\x01",
                0x2000015C: struct.pack("<I", 0x0800CD9C),
                0x20000160: struct.pack("<I", ttl_addr),
                LCD_BUF: bytes(16),
            }, {0: pwr})
            return (bytes(o["uc"].mem_read(LCD_BUF, 16)) if e is None else bytes(16)), e
        t0_k, e_tk = _t01(0x0800D718, 0x64, f8=0)
        t0_k_ct, e_tkc = _t01(0x0800D718, 0x64, f8=1)
        t0_256, e_t2 = _t01(0x0800D718, 0x50, f8=0)
        t1_k, e_t1k = _t01(0x0800D2FC, 0x64, f8=0)
        t01_ok = (e_tk is None and e_tkc is None and e_t2 is None and e_t1k is None
                  and t0_k != bytes(16) and t0_k == t0_k_ct and t0_k != t0_256 and t0_k != t1_k
                  and _seg_is_lit(t0_k, 3, 0) and _seg_is_lit(t1_k, 3, 0))
        results.append((t01_ok,
                        "t0.1 1/1024 显示: rev0/2=[%s], rev1=[%s], 1/256=[%s], F8色温安全回落一致=%s"
                        % (t0_k[1:6].hex(" "), t1_k[1:6].hex(" "), t0_256[1:6].hex(" "), t0_k == t0_k_ct)))

        # 5) - / + 按键 + Flash 1/1024 边界控制验证
        def _step_pwr(handler: int, pwr: int, coarse: int = 0) -> int:
            o, e = _uc_call_ex(patched, handler, {
                UI_MODE_FLAG: b"\x00",
                UI_BASE + 0x08: b"\x00",
                UI_BASE + 0x15: b"\x00",
                UI_BASE + 0x13: b"\x00",
                UI_BASE + 0x11: b"\x01",
                UI_BASE + 0x19: b"\x00",
                UI_BASE + 0x2E: struct.pack("<H", coarse),
                0x200001CC: bytes([pwr] * 6),
                SETTINGS_BASE: bytes(SETTINGS_SIZE),
            })
            return o["uc"].mem_read(0x200001CC, 1)[0] if e is None else -1

        p_dec1 = _step_pwr(CFN_DEC_HANDLER, 0x63, 0)
        p_dec_cap = _step_pwr(CFN_DEC_HANDLER, 0x64, 0)
        p_dec10 = _step_pwr(CFN_DEC_HANDLER, 0x5A, 0x20)
        p_dec10_cap = _step_pwr(CFN_DEC_HANDLER, 0x60, 0x20)
        p_inc1 = _step_pwr(CFN_INC_HANDLER, 0x64, 0)
        p_inc10 = _step_pwr(CFN_INC_HANDLER, 0x64, 0x20)
        o_fc64, e_fc64 = _uc_call_ex(patched, lbl3["flash_clamp_m"],
                                     {0x200001CC: bytes([0x64])},
                                     {1: 0x200001CC, 3: 0x64, 4: 0})
        o_fc70, e_fc70 = _uc_call_ex(patched, lbl3["flash_clamp_m"],
                                     {0x200001CC: bytes([0x70])},
                                     {1: 0x200001CC, 3: 0x70, 4: 0})
        fc64 = o_fc64["uc"].mem_read(0x200001CC, 1)[0] if e_fc64 is None else -1
        fc70 = o_fc70["uc"].mem_read(0x200001CC, 1)[0] if e_fc70 is None else -1
        ctrl_ok = (p_dec1 == 0x64 and p_dec_cap == 0x64 and p_dec10 == 0x64
                   and p_dec10_cap == 0x64 and p_inc1 == 0x63 and p_inc10 == 0x5A
                   and fc64 == 0x64 and fc70 == 0x64)
        results.append((ctrl_ok,
                        "按键/Flash 1/1024 控制: -(0x63->0x%02X, cap=0x%02X, -1EV=0x%02X/0x%02X), "
                        "+(0x64->0x%02X, +1EV=0x%02X), Flash(0x64->0x%02X, 0x70->0x%02X)"
                        % (p_dec1, p_dec_cap, p_dec10, p_dec10_cap, p_inc1, p_inc10, fc64, fc70)))

    # 8k) 主屏独立 C.Fn(0,1) 密钥指示灯与 F8 COLOR(28,1) 零冲突 + 抗重放 AtK 告警验证 (display_task 0x08008F84)
    if ui_redesign:
        def _run_disp_task(mode_byte: int, f8_color: int, f9_key: int,
                           mpwr: int = 0x50, atk_alarm: int = 0) -> tuple[bytes, int, str | None]:
            pre = {
                0x2000023F: b"\x00",
                0x20000203: b"\x7b",
                0x20000122: bytes([0, 9, 0, 0, 0, 0, 0]),
                0x200001C2: b"\x00\x00",
                0x200001A1: bytes([mode_byte]),
                0x200001A7: b"\x00",
                0x200001A8: b"\x01",
                0x200001A9: b"\x00",
                0x200001AF: b"\x01",
                0x200001CC: bytes([mpwr] * 6),
                0x200001D2: bytes([0x50] * 6),
                SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 0, 5, f8_color & 1, f9_key & 3]),
                AR_STATE_BASE + 32: bytes([atk_alarm & 1]),
                LCD_BUF: bytes(16),
            }
            o, e = _uc_call_ex(patched, DISP_TASK_FN, pre,
                               patch_flash={LCD_FLUSH_FN: bytes.fromhex("7047")})
            buf = bytes(o["uc"].mem_read(LCD_BUF, 16)) if e is None else bytes(16)
            gmode = o["uc"].mem_read(0x200001A1, 1)[0] if e is None else 0
            return buf, gmode, e

        bk1_m, gm1, em1 = _run_disp_task(0x11, 0, 1, 0x64 if unlock_1024 else 0x50)
        bk0_m, gm0, em0 = _run_disp_task(0x11, 0, 0, 0x64 if unlock_1024 else 0x50)
        bk_both, _gb, eb = _run_disp_task(0x01, 1, 1, 0x50)
        bk1_t, _gt, et1 = _run_disp_task(0x00, 0, 1)
        bk0_t, _gt0, et0 = _run_disp_task(0x00, 0, 0)
        ar_ui_ok = True
        atk_hex = "n/a"
        if anti_replay:
            bk2_ok, _g2, e2 = _run_disp_task(0x01, 0, 2, 0x50, atk_alarm=0)
            bk2_atk, _g2a, e2a = _run_disp_task(0x01, 0, 2, 0x50, atk_alarm=1)
            atk_hex = bk2_atk[1:5].hex(" ")
            ar_ui_ok = (e2 is None and e2a is None
                        and _seg_is_lit(bk2_ok, 0, 1)
                        and _seg_is_lit(bk2_atk, 0, 1) and _seg_is_lit(bk2_atk, 31, 0)
                        and bk2_atk[1:5] != bk2_ok[1:5] and bk2_atk[2:4] != b"\x00\x00")
        ui_ok = (em1 is None and em0 is None and eb is None and et1 is None and et0 is None
                 and _seg_is_lit(bk1_m, 0, 1) and not _seg_is_lit(bk1_m, 28, 1)
                 and not _seg_is_lit(bk0_m, 0, 1) and not _seg_is_lit(bk0_m, 28, 1)
                 and _seg_is_lit(bk_both, 0, 1) and _seg_is_lit(bk_both, 28, 1)
                 and _seg_is_lit(bk1_t, 0, 1) and not _seg_is_lit(bk0_t, 0, 1)
                 and bool(gm1 & 0x10) and bool(gm0 & 0x10)
                 and (not unlock_1024 or (_seg_is_lit(bk1_m, 22, 3) and not _seg_is_lit(bk1_m, 17, 0)))
                 and ar_ui_ok)
        results.append((ui_ok,
                        "display_task 0x08008F84 主屏独立 C.Fn(0,1) 密钥灯验证: M+HSS KEY=ON(C.Fn=%s,COLOR=%s,HSS=0x%02X), "
                        "F8+F9共存(C.Fn=%s,COLOR=%s), TTL(ON=%s/OFF=%s), AtK告警=%s[%s]"
                        % (_seg_is_lit(bk1_m, 0, 1), _seg_is_lit(bk1_m, 28, 1), gm1,
                           _seg_is_lit(bk_both, 0, 1), _seg_is_lit(bk_both, 28, 1),
                           _seg_is_lit(bk1_t, 0, 1), _seg_is_lit(bk0_t, 0, 1), ar_ui_ok, atk_hex)))

    # 8l) 三层抗重放 (SPECK-64/128 + 白化 + 频偏 + 封堵 0x1A PKTLEN=1 + W=4096 + KeeLoq + ATK) 全链路 Unicorn 验证
    if anti_replay:
        # 1) 折叠 CC2500_Init(0x0800C230): 47 寄存器逐项匹配 + AR_STATE 初始化
        o_ci, e_ci = _uc_call_ex(patched, CC_INIT_FN, {
            AR_STATE_BASE: b"\xAA" * 36,
        }, patch_flash={CC_WBURST_FN: bytes.fromhex("7047")})
        wregs_ci = [(a, b) for k, a, b in o_ci["calls"] if k == "wreg"]
        ar_init_mem = bytes(o_ci["uc"].mem_read(AR_STATE_BASE, 33)) if e_ci is None else b""
        want_ci_regs = list(enumerate(CC_INIT_TBL47))
        want_ar_mem = struct.pack("<4I4IB", 0, 0, 0, 0, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0)
        ci_ok = (e_ci is None and wregs_ci == want_ci_regs and ar_init_mem == want_ar_mem
                 and ("cmd", 0x33, None) in o_ci["calls"] and ("cmd", 0x39, None) in o_ci["calls"])
        results.append((ci_ok, "抗重放 CC2500_Init 折叠验证: 47/47 寄存器一致=%s, AR_STATE 清零=%s"
                        % (wregs_ci == want_ci_regs, ar_init_mem == want_ar_mem)))

        # 2) 折叠 dig1/dig2/dig3 与原版逐位一致性验证
        dig_ok = True
        for fn_addr, seg_pos, chars in (
            (DIG_BLOCK_BASE, 3, (0, 1, 5, 9, 0x0A, 0x0F)),
            (DIG_BLOCK_BASE + 108, 5, (0, 2, 8, 0x0A)),
            (DIG_BLOCK_BASE + 216, 7, (0, 3, 7, 9)),
        ):
            for ch_v in chars:
                op, ep = _uc_call_ex(patched, fn_addr, {LCD_BUF: bytes(16)}, {0: ch_v, 1: seg_pos})
                oo, eo = _uc_call_ex(orig, fn_addr, {LCD_BUF: bytes(16)}, {0: ch_v, 1: seg_pos})
                if ep is not None or eo is not None:
                    dig_ok = False
                elif bytes(op["uc"].mem_read(LCD_BUF, 16)) != bytes(oo["uc"].mem_read(LCD_BUF, 16)):
                    dig_ok = False
        results.append((dig_ok, "折叠 dig1/dig2/dig3 与原版 7 段 VA 输出 100% 逐位一致"))

        # 3) SetChannel 频偏 + Site A/C PKTLEN + Site B 0x1A 封堵
        o_sc0, e_sc0 = _uc_call_ex(patched, SETCH_FN, {KEY_FLAG_ADDR: b"\x01"}, {0: 5})
        o_sc2, e_sc2 = _uc_call_ex(patched, SETCH_FN, {KEY_FLAG_ADDR: b"\x02"}, {0: 5})
        want_f0 = list(zip((0x0D, 0x0E, 0x0F), _expected_freq24(patched, 5, key, False)))
        want_f2 = list(zip((0x0D, 0x0E, 0x0F), _expected_freq24(patched, 5, key, True)))
        got_f0 = [(a, b) for k, a, b in o_sc0["calls"] if k == "wreg"]
        got_f2 = [(a, b) for k, a, b in o_sc2["calls"] if k == "wreg"]

        o_pk1, e_pk1 = _uc_call_ex(patched, ar_cc_lbl["ar_write_pktlen"], {KEY_FLAG_ADDR: b"\x01"})
        o_pk2, e_pk2 = _uc_call_ex(patched, ar_cc_lbl["ar_write_pktlen"], {KEY_FLAG_ADDR: b"\x02"})
        o_a1, e_a1 = _uc_call_ex(patched, ar_cc_lbl["ar_arm_1a"],
                                 {KEY_FLAG_ADDR: b"\x01", 0x200001E3: b"\x00"}, {1: 0x1A, 4: 0x200001E3})
        o_a2, e_a2 = _uc_call_ex(patched, ar_cc_lbl["ar_arm_1a"],
                                 {KEY_FLAG_ADDR: b"\x02", 0x200001E3: b"\x00"}, {1: 0x1A, 4: 0x200001E3})
        phy_ok = (e_sc0 is None and e_sc2 is None and got_f0 == want_f0 and got_f2 == want_f2 and got_f0 != got_f2
                  and e_pk1 is None and o_pk1["calls"] == [("wreg", 6, 4)]
                  and e_pk2 is None and o_pk2["calls"] == [("wreg", 6, antireplay.SECURE_PKTLEN)]
                  and e_a1 is None and o_a1["uc"].mem_read(0x200001E3, 1)[0] == 0x1A and o_a1["calls"] == [("wreg", 6, 1)]
                  and e_a2 is None and o_a2["uc"].mem_read(0x200001E3, 1)[0] == 0x00 and o_a2["calls"] == [])
        results.append((phy_ok,
                        "抗重放物理层: 频偏(%s!=%s), PKTLEN(On=%d/Ar=%d), Site B 0x1A 封堵(On=arm/Ar=block)=%s"
                        % (got_f2, got_f0, 4, antireplay.SECURE_PKTLEN, phy_ok)))

        # 4) 端到端 RF_RX_TASK_FN (0x0800A898) 真实 pack_secure_frame 验签/重放/篡改/KeeLoq/多机位/0x1A绕过/兼容验证
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR, UC_ARM_REG_PC

        ar_ram = bytearray(want_ar_mem)
        mpwr_ram = bytearray([0x20] * 6)
        od11_ram = bytearray([0])

        def _run_rx_frame(wire: bytes, key_mode: int, mode_b: int = 2, state_b: int = 0,
                          ch_idx: int = 5, rf_id: int = 37, ext_grp: int = 6) -> dict:
            pre = {
                0x200001B1: bytes([mode_b]),
                0x200001E3: bytes([state_b]),
                RF_RX_BUF_ADDR: bytes(4),
                CUR_CH_ADDR: bytes([ch_idx]),
                SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 0, rf_id, 0, key_mode, ext_grp, 0, od11_ram[0]]),
                0x200001A1: b"\x01",
                0x200001A9: bytes([min(max(ext_grp, 1), 5)]),
                0x200001CC: bytes(mpwr_ram),
                AR_STATE_BASE: bytes(ar_ram),
            }
            uc = _uc_new(patched, pre_ram=pre, patch_flash={
                0x0800BF2C: bytes.fromhex("7047"),  # fire_flash stub
                0x0800B5E0: bytes.fromhex("7047"),  # post_rx stub
                0x08005E6C: bytes.fromhex("7047"),  # tim_stop stub (post-1A)
                CC_RXPKT_FN: bytes.fromhex("7047"), # RxPacket stub
            })
            ev = {"fired": 0, "rx_len": -1}

            def _rx_hook(_u, addr, _sz, _ud):
                if addr == CC_RXPKT_FN:
                    buf_p = _u.reg_read(UC_ARM_REG_R0)
                    ln = _u.reg_read(UC_ARM_REG_R1)
                    ev["rx_len"] = ln
                    _u.mem_write(buf_p, wire[:ln].ljust(ln, b"\x00"))
                elif addr == 0x0800BF2C:
                    ev["fired"] += 1

            uc.hook_add(UC_HOOK_CODE, _rx_hook)
            calls_r: list[tuple] = []
            st = _uc_run(uc, RF_RX_TASK_FN, calls_r)
            ar_ram[:] = uc.mem_read(AR_STATE_BASE, 33)
            mpwr_ram[:] = uc.mem_read(0x200001CC, 6)
            od11_ram[:] = uc.mem_read(OD11_FLAG_ADDR, 1)
            return {
                "err": st["error"],
                "fired": ev["fired"],
                "rx_len": ev["rx_len"],
                "atk": ar_ram[32],
                "last": struct.unpack("<4I", ar_ram[0:16]),
                "cand": struct.unpack("<4I", ar_ram[16:32]),
                "mpwr5": mpwr_ram[5],
                "od11": od11_ram[0],
            }

        # A: 强置 state=0x1A 时 F9=2 封堵 1B 盲闪，强制走 12B 验签 -> 假包拒闪 + ATK=1
        r_blk = _run_rx_frame(b"\x00" * 12, key_mode=2, state_b=0x1A)
        # B: 合法 12B 0xD5 0x09 触发帧 (ctr=1, tx_id=0, ch=6, id=37) -> 引闪成功 + ATK=0
        f_fire1 = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 1, tx_id=0, channel=6, rf_id=37)
        r_ok1 = _run_rx_frame(f_fire1, key_mode=2)
        # C: 重放 ctr=1 -> 拦截不闪 + ATK=1
        r_rep = _run_rx_frame(f_fire1, key_mode=2)
        # D: 1-bit 篡改 ctr=2 MAC -> 拦截不闪 + ATK=1
        f_bad = bytearray(antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 2, tx_id=0, channel=6, rf_id=37))
        f_bad[11] ^= 0x01
        r_tamper = _run_rx_frame(bytes(f_bad), key_mode=2)
        # E: 合法 12B 0xA9 调光帧 (Group F=0x0F, 1.1/1=0xFE 或 max_p, ctr=100) -> 更新功率 + 清 ATK=0
        p_code = RF_OD11_CODE if overdrive_11 else (0x64 if unlock_1024 else 0x50)
        f_a9 = antireplay.pack_secure_frame(key, bytes([0xA9, 0x0F, 0xBC, p_code]), 100, tx_id=0, channel=6, rf_id=37)
        r_a9 = _run_rx_frame(f_a9, key_mode=2)
        # F: KeeLoq 双帧重同步 (ctr=6000 落后 >4096 挂起不闪 -> ctr=6001 立刻重同步引闪)
        f_k1 = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 6000, tx_id=0, channel=6, rf_id=37)
        f_k2 = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 6001, tx_id=0, channel=6, rf_id=37)
        r_k1 = _run_rx_frame(f_k1, key_mode=2)
        r_k2 = _run_rx_frame(f_k2, key_mode=2)
        # G: 独立第 2 机位 TX_ID=1 (ctr=5) -> 独立通过引闪且不干扰 TX_ID=0
        f_tx1 = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 5, tx_id=1, channel=6, rf_id=37)
        r_tx1 = _run_rx_frame(f_tx1, key_mode=2)
        # H: F9=1/0 原版 4B 兼容模式 + 0x1A 盲闪仍正常可用
        r_compat4 = _run_rx_frame(b"\xD5\x09\x00\x00", key_mode=1)
        r_compat1a = _run_rx_frame(b"\x00", key_mode=1, state_b=0x1A)

        want_mp5 = 0 if overdrive_11 else p_code
        want_od = 1 if overdrive_11 else 0
        ar_rx_ok = (
            all(r["err"] is None for r in (r_blk, r_ok1, r_rep, r_tamper, r_a9, r_k1, r_k2, r_tx1, r_compat4, r_compat1a))
            and r_blk["fired"] == 0 and r_blk["rx_len"] == 12 and r_blk["atk"] == 1
            and r_ok1["fired"] == 1 and r_ok1["rx_len"] == 12 and r_ok1["atk"] == 0 and r_ok1["last"][0] == 1
            and r_rep["fired"] == 0 and r_rep["atk"] == 1
            and r_tamper["fired"] == 0 and r_tamper["atk"] == 1
            and r_a9["fired"] == 0 and r_a9["atk"] == 0 and r_a9["last"][0] == 100
            and r_a9["mpwr5"] == want_mp5 and r_a9["od11"] == want_od
            and r_k1["fired"] == 0 and r_k1["cand"][0] == 6000 and r_k1["last"][0] == 100
            and r_k2["fired"] == 1 and r_k2["last"][0] == 6001 and r_k2["cand"][0] == 0xFFFFFFFF
            and r_tx1["fired"] == 1 and r_tx1["last"][1] == 5 and r_tx1["last"][0] == 6001
            and r_compat4["fired"] == 1 and r_compat4["rx_len"] == 4
            and r_compat1a["fired"] == 1 and r_compat1a["rx_len"] == -1
        )
        results.append((ar_rx_ok,
                        "抗重放 RF_RX 端到端: 封0x1A(%d/len=%d/ATK=%d), 合法12B(%d/ctr=%d), 重放拦(%d/ATK=%d), "
                        "篡改拦(%d/ATK=%d), 12B_0xA9(F=%d,OD=%d), KeeLoq(%d->%d), TX1(%d/ctr=%d), On4B(%d/len=%d)"
                        % (r_blk["fired"], r_blk["rx_len"], r_blk["atk"],
                           r_ok1["fired"], r_ok1["last"][0], r_rep["fired"], r_rep["atk"],
                           r_tamper["fired"], r_tamper["atk"], r_a9["mpwr5"], r_a9["od11"],
                           r_k1["fired"], r_k2["fired"], r_tx1["fired"], r_tx1["last"][1],
                           r_compat4["fired"], r_compat4["rx_len"])))

    return results


_PANEL = strobe_segment.section(DEVICE["id"], 44220)
DEVICE["out_size"] = _PANEL.source_size + _PANEL.size
DEVICE["notes"] += " 末项 F0 单独控制 TTL 接收。AU 自动，St 仅标准。"
DEVICE["usage"]["tip"] = "F0 选择 TTL 接收方式，首次和复位默认为 AU。"


def apply(data: bytes, key: int, full: bool = True, options: dict | None = None) -> tuple[bytes, list[dict]]:
    if not full:
        return _apply_base(data, key, full=False, options=options)
    return _PANEL.apply(DEVICE, _apply_base, data, key, options)


def verify(patched: bytes, key: int, full: bool = True, options: dict | None = None) -> list[tuple[bool, str]]:
    if not full:
        return _verify_base(patched, key, full=False, options=options)
    return _PANEL.verify(DEVICE, _verify_base, patched, key, options)
