# -*- coding: utf-8 -*-
"""Godox AD200 Pro V1.60 —— 独立 F9 私有密钥开关 + 完整恢复 F8 稳定色温 + 全 16 组(A..F,0..9) + 1/1024 + 1.1/1 + 版本 U-9.1 补丁模块（v8）。

用户可见语义（v8，支持 `unlock_1024` / `unlock_512` / `overdrive_11` / `ui_redesign` 独立开关，默认全开）
--------------------------------------------------------------------------------
1. **独立 F9 私有密钥开关（绝不劫持原厂 F1..F8，F8 稳定色温 100% 原厂可用）**：
   * 扩展 C.Fn 菜单 `F1..F8 (0..7)` -> **`F1..F9 (0..8)`**：
     - 原厂 `F1..F8`（含 `F8` 稳定色温 `COLOR`、`settings[7]=0x2000041F` 及全部 4 灯头 CT 色温脉宽表
       `0x0800D412..0x0800D921`）**100% 保持原厂功能，零屏蔽、零劫持**；
     - 新增独立 **`F9`（`KEY`，`settings[8]=0x20000420`）**，页面点亮无线天线图标 `(SEG 31, COM 0)` +
       `On`/`OFF`，改值即时刷新 CC2500 同步字，随 Flash 参数记录未用字节 `+0x16` 掉电保存：
       - `F9 = ON`  -> CC2500 SYNC1/0 = `KEY ^ (ID & 0x7F)`（ID=0 时等于 KEY，支持 CH+ID 双区分）；
       - `F9 = OFF` -> CC2500 SYNC1/0 = 原厂 `50024 // (ID + 1)`。

2. **全 16 组无线支持（`A..F` + `0..9`，对齐神牛 AD200 Pro II / X3 2.4G 线协议）**：
   * 扩展组别存储于 `settings[9]=0x20000421`（`1..16` = `A..F, 0..9`），随 Flash 未用字节 `+0x17`（魔数 `0xA0|ext`）掉电保存；
   * `legacy_grp (0x20000166)` 恒保持 `1..5`（`min(ext, 5)`），全部 6 字节功率/TTL 数组零越界；
   * GR 键 16 组循环 `A..F -> 0..9 -> A`，10 段 VA 组别数码管原生查表 `0x0800D03C` 清晰显示 `A..F, 0..9`，
     2.4G RX `0xA9` 精准匹配 `A..F (0x0A..0x0F)`、`0..9 (0x00..0x09)`、`ALL (0x50)`。

3. **固件版本标识 `U - 9 . 1`**：
   * 原厂版本页（VA 底行仅 1 个小数点 `(SEG 7, COM 3)`）由 `U - 1 . 6` 更新为 **`U - 9 . 1`**。

4. **`unlock_1024` / `unlock_512`（默认全开）+ `overdrive_11`（途径 A 满放 `1.1/1`，不升压）**：
   * 本机独立模式与 2.4G 接收引闪模式（含 S1/S2、全 16 组）均完整支持 `1/1024 .. 1/1 .. 1.1/1`：
     - `1/1024..1/1` 复用 4 灯头原厂 TTL 标定表 `0x0800D922`（`42/50/143/122µs`），F8 稳定色温开启时
       `1/256..1/1` 自动走原厂 4 灯头 CT 表 `0x0800D412`，`1/512..1/1024` 安全回落 TTL 表（零下溢越界）；
     - 途径 A `1.1/1` 独立顶档（`1/2+0.9 <-> 1/1 <-> 1.1/1`，支持 RF `0xFE` 接收），不改动高压充电电压，
       仅将 4 灯头满放脉宽拉长至 `8500/8200/8700/8700µs`，段码屏显示 `1.1`（`1/1024` 显示 `0.0..0.9`）。

5. **`ui_redesign`（默认开）：主屏独立 `C.Fn` 图标常驻指示密钥开启**：
   * `F9 KEY = ON` 时在主屏点亮原厂主屏未占用的 **`C.Fn` 图标 `(SEG 0, COM 1)`**，与 `F8 COLOR (SEG 28, COM 1)` 及 HSS 零冲突。

代码空间（零文件增容，保持原厂 46,380 B，绝不触碰色温表与 `.data`）
--------------------------------------------------------------------------------
* **CAVE1** `0x0800D18C..0x0800D411`（646 B）：原厂 4 灯头 81 项 M/Multi 脉宽表（与 `TTL_101[20..100]`
  `0x0800D94A` 逐字节完全一致，已将 M / t0.1 / Multi 统一重定向至共用 4 灯头查表例程）。
* **CAVE2** `0x080062A0..0x080062FB`（92 B）：`0x08006296` 挂钩后原厂死分支（放 16 组按键/显示/RF 滤波）。
"""
from __future__ import annotations

import base64
import hashlib
import os
import struct
import sys
import zlib

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import common  # noqa: E402
import antireplay  # noqa: E402
import ext_8192  # noqa: E402
import native_ttl_rx  # noqa: E402

# ---------------------------------------------------------------- 设备描述
DEVICE = {
    "id": "ad200",
    "name": "Godox AD200 Pro",
    "image": "devices/ad200pro/firmware/AD200pro_V1.60.bin",
    "kind": "flash",                     # trigger=引闪器 / flash=闪光灯（studio 用）
    "model": "AD200 Pro",
    "firmware_version": "V9.1.2",
    "base": 0x08003000,
    "sha256": "fc0f77f1eb1c9f9d6f1f96d15daa5722ae33a57fceffe1da02739530dd798bd0",
    "out_name": "AD200pro_V1.60_key{key:04X}.bin",
    "container_name": "AD200Pro_V1.60_key{key:04X}_container.bin",
    "notes": "C.Fn 扩展 F1..F9 新增独立 F9 KEY 选框（0=OFF / 1=On / 2=Ar 抗重放，RAM 0x20000420，原厂 F8 稳定色温 COLOR 100% 保留完整可用，"
             "掉电保存，SYNC=KEY^ID 支持 CH+ID 双区分）；内置三层抗重放内核（F9=Ar 自动切换 12B SPECK-64/128 滚动码 + 32 位 MAC + CC2500 白化 + "
             "密钥频偏 + 封堵 0x1A PKTLEN=1 盲闪绕过 + 4096 滑动窗/KeeLoq 双帧重同步 + 主屏 AtK 重放告警）；全 16 组无线支持(A..F + 0..9，GR 键 16 组循环 + "
             "10 段 VA 屏原生显示 + 2.4G 0xA9 匹配 0x0A..0x0F/0x00..0x09/0x50 + 掉电保存)；版本显示 U-9.1；默认解锁本机与 2.4G/S1/S2 全模式 4 灯头 1/1024"
             "(含 1/512，42/50/143/122µs + 段码 1/024 + t0.1 + HSS/热累计/F8 色温防越界)、途径 A 安全满放 1.1/1(不升压，8500/8200/8700/8700µs"
             " + RF 0xFE 同步 + 段码 1.1) + 主屏独立 C.Fn 图标常驻指示密钥开启",
    "usage": {
        "toggle": "长按 MENU 进入 C.Fn 翻至新增第 9 项 F9（无线天线图标亮起），旋钮三态切换 OFF / On / Ar(抗重放)（即时生效，F8 稳定色温保持原厂）",
        "on_state": "F9=On 为常规私钥锁定（SYNC=KEY^ID, 4B 帧）；F9=Ar 为三层抗重放（12B SPECK-64/128 + 白化 + 频偏 + 封堵 PKTLEN=1，检测到重放/篡改主屏报 AtK）",
        "off_state": "F9=OFF 主屏 C.Fn 图标熄灭并完全恢复原厂 4B 帧、无白化与原厂频点，同步字回到原厂 50024/(ID+1)",
        "indicator": "主屏 C.Fn(0,1) 常亮=KEY/Ar 开启（与 F8 COLOR 零冲突）；重放拦截主屏底行显示 AtK + 无线图标；F9 页亮无线天线显示 OFF/On/Ar；版本显示 U-9.1",
        "side_effect": "不劫持任何原厂 F1..F8 菜单项（F8 稳定色温 COLOR 100% 原厂功能保留）；1/1024 显示 1/024(+0.1~+0.9)，1.1/1 显示 1.1 且不修改充电电压，HSS 自动钳位不越界",
        "persistence": "是（F9 三态开关 OFF/On/Ar、16 组别 A..F/0..9、F8 稳定色温与 1/1024 M 功率档位均随 Flash 参数记录掉电保存）",
    },
    "options": [
        {
            "id": "unlock_1024",
            "label": "解锁 1/1024 超低功率档位（含 1/512）",
            "description": "M 模式（本机与 2.4G 接收引闪/S1/S2）由 1/256 下探至 1/1024（4 灯头复用原厂 TTL 标定表 42/50/143/122µs + IGBT 脉宽下限保护；"
                           "段码屏 1/1024 直接点亮 1/ 显示 1/024（含 +0.1~+0.9），t0.1 显示 1/23800s，含 HSS/热累计/F8 色温防越界与 X3 远程 0x64 同步）",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "1024", False: "no1024"},
        },
        {
            "id": "unlock_512",
            "label": "解锁 1/512 超低功率档位",
            "description": "当关闭 1/1024 时单独保留 1/512 解锁（4 灯头 52/61/143/122µs，t0.1 显示 1/19230s，含 HSS/热累计防越界与 X3 远程 0x5A 同步；开启 1/1024 时自动包含）",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "512", False: "no512"},
        },
        {
            "id": "overdrive_11",
            "label": "1.1/1 满放压榨档（安全拉长 1/1 脉宽释尽余电，不升压）",
            "description": "绝不改动任何高压电容充电目标电压/ADC 阈值，在原厂 1/1 之上新增独立 1.1/1 档位（1/2+0.9 -> 1/1 -> 1.1/1，支持本机与 2.4G RF 0xFE 接收引闪）；"
                           "仅进入 1.1/1 时安全拉长 4 灯头满放脉宽（8500/8200/8700/8700µs，1/1..1/1024 脉宽 100% 不受影响）；"
                           "段码屏 1/1 显示 '1/1'，1.1/1 自动熄灭 '1/' 并点亮小数点清晰显示 '1.1'",
            "type": "bool",
            "default": True,
            "filename_tag": {False: "no11"},
        },
        {
            "id": "ui_redesign",
            "label": "机内段码屏 UI 状态指示重构",
            "description": "主屏全模式（含 TTL/Multi/HSS 与 F8 COLOR 共存）用独立 C.Fn 图标 (SEG 0, COM 1) 常驻指示 F9 KEY/Ar 锁定状态，抗重放拦截时显示 AtK 告警",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "ui", False: "noui"},
        },
        antireplay.ANTI_REPLAY_OPTION,
        dict(ext_8192.OVERDRIVE_LEVEL_OPTION),
        dict(ext_8192.UNLOCK_8192_OPTION),
    ],
}

BASE = 0x08003000                 # 镜像链接/加载基址（文件偏移 = 地址 - BASE）
ORIGINAL_SIZE = 46380             # AD200pro_V1.60.bin 长度

# 同步字设置函数（整段改写；0x0800B9AC + 56 = 0x0800B9E4 = 下一函数起点）
SYNC_FUNC = 0x0800B9AC
SYNC_FUNC_SIZE = 56
SYNC_FUNC_END = 0x0800B9E4        # 下一函数 FUNC_0800b9e4 起点（不可越过）
LITERAL_KEY_ADDR = SYNC_FUNC + 0x2C   # 0x0800B9D8：KEY 字面量
LITERAL_FLAG_ADDR = SYNC_FUNC + 0x30  # 0x0800B9DC：开关地址字面量
LITERAL_ORIG_ADDR = SYNC_FUNC + 0x34  # 0x0800B9E0：50024（与原厂同址同值）

# v8：独立 F9 KEY 开关 = settings[8] (RAM 0x20000420)，随 Flash +0x16 掉电保存；
# 原厂 F8 COLOR = settings[7] (RAM 0x2000041F) 100% 保持原厂！
KEY_FLAG_ADDR = 0x20000420        # settings[8]: F9 KEY 开关 (0=OFF, 1=ON)
EXT_GRP_ADDR = 0x20000421         # settings[9]: 16 组别 1..16 (A..F, 0..9)，随 Flash +0x17 掉电保存
OD11_FLAG_IDX = 11                # settings[11]: 1.1/1 独立顶档标志 (0=1/1, 1=1.1/1)，开机清零
OD11_FLAG_ADDR = 0x20000418 + OD11_FLAG_IDX   # 0x20000423
RF_OD11_CODE = 0xFE               # RF M(0xBC) 扩展字节 0xFE -> pwr=0, OD11_FLAG=1（低于 OFF=0xFF）

# 原厂 0x0800B9AC..0x0800B9E4 的 56 字节
ORIGINAL_FUNC = bytes.fromhex(
    "0c4a10b5411c1046f7f79cfb0446010a042001f070f8e1b2052001f06cf8"
    "142000f02cff332001f0c7f87d20c00000f025ff10bd68c30000")
assert len(ORIGINAL_FUNC) == SYNC_FUNC_SIZE

# 无损代码洞 CAVE1：原厂 4 灯头 81 项 M/Multi 脉宽表 0x0800D18A..0x0800D411（与 TTL_101[20..100]
# 0x0800D94A 逐字节 100% 等价），4 字节对齐起址 0x0800D18C（646 B）；
# 原厂 4 灯头色温表 0x0800D412..0x0800D921 与 .data 0x0800E404..0x0800E52B 100% 零触碰！
CAVE_BASE = 0x0800D18C
CAVE_MAX = 646
CAVE_ORIG = zlib.decompress(base64.b64decode(
    "eNpt0d9PzXEcx/Hn+/P9fs85JSf9MhdnWCNmZq7YXBkh+VES1kzOSJpfSybtSDJp"
    "jSy2IrLUnCUtlmkpv5YxYUO6kKWLw4U1NrqxlbXx9p0LF/6C12PP1zJSWcEq0ljN"
    "GtaRQRbZbCaHreQSZCe7KGAvBzjIYUo4ShknqOQM57lAA81c5yZ36OExLxhgiE98"
    "5Qe/iJFpMkcWSbrkSIGUyjkJy0P5IOMSMKmm2NSaB8ZYaVbI6rJGrLV2h73SGXaK"
    "PPu8+b6nUdmTpvh74zsT0/+qMtnARjaxxZVtYzs7yGM3e9hPIYdcW4hjlFNBFWdV"
    "V8clGgnTRgdd3Fffc94wSIQRRvmJLX4VJst8NS6VDMmVIqmUy9Itb+WL+EyKWa/K"
    "VjNkplpZVv0/xrCn3zvhmxtdHtMUW5VQo1u1XNS1Bt1r5hot3KCdW9ymk7vc4xFP"
    "dPuV1hlkmI981kKj2mhCDdESp4oZWmqB60iXbJUUyBG11GmxbumTd+oZV1HALHRN"
    "jeaZ+WZmqqrCbTfLDqos0Slx/J6wZ4m331uvBUfV994/FhdJClHKcX3tpP5WxWmq"
    "qXH71HOFq663TT/8o+35j/U7Y4g6EyQgs1W5WJWZEpRCKddPm6RDeqVfIiIm2Sw3"
    "eeaUaTF9ZsREWfOsMmvASrFD9ms72Sl2XjrTPUUen/ryfcGo6uhATPvkptje+EjS"
    "b2AOqvw="))
assert len(CAVE_ORIG) == CAVE_MAX

# 无损代码洞 CAVE2：0x08006296 重定向后原厂死分支 0x080062A0..0x080062FB（92 B，零外部跳转）
CAVE2_BASE = 0x080062A0
CAVE2_MAX = 92
CAVE2_ORIG = bytes.fromhex(
    "04291dd04000105a7047022906d0032904d0042905d08000184909e080001849"
    "06e0062b02d08000164901e016498000401840887047400080188030408c7047"
    "062b05d040008018ff3041308088704740008018ff30c130c08c7047")
assert len(CAVE2_ORIG) == CAVE2_MAX

# 无损代码洞 CAVE3：t0.1 0x08004B00 重定向后原厂死分支 0x08004BA4..0x08004BF3（80 B，零外部跳转）
CAVE3_BASE = 0x08004BA4
CAVE3_MAX = 80
CAVE3_ORIG = bytes.fromhex(
    "2e4909788900022807d0032805d0042805d02b4808184188aae72a48fae7062b"
    "01d02948f6e72948f4e7480080188030418c9de7062b05d048008018ff304130"
    "818895e748008018ff30c130c18c8fe7")
assert len(CAVE3_ORIG) == CAVE3_MAX

# 函数调用的辅助函数
DIV_HELPER = 0x080030F0           # __aeabi_uidiv: r0 = r0 / r1
HELPER_REG_WRITE = 0x0800CAA2     # rf_write_reg8(reg=r0, value=r1)
HELPER_STROBE = 0x0800CB64        # rf_write_cmd(strobe=r0)（v4 不再调用）
HELPER_DELAY = 0x0800C828         # delay_us(r0)（v4 不再调用）
SEG_SET_FN = 0x0800CCAC           # seg_set(com=r0, seg=r1)

# ---------------------------------------------------------------- 抗重放 (SPECK-64/128) 无损代码洞与驱动常量
AR_STATE_BASE = 0x20000900        # +0=last_ctr[4](16B), +16=cand_ctr[4](16B), +32=atk_alarm(1B)（初始 SP=0x200008B0 之上安全 SRAM）
NTTL_STATE_RAM = 0x20000928       # 4B 多品牌 Native TTL 状态块 (+0=HDR,+1=WIRE,+2=MASK,+3=EFF)
NTTL_CAVE_VA = 0x0800C768         # 96B 连续洞 (0x0800C768 + 0x0800C798 两个 48B delay_us 副本，调用点重定向至 HELPER_DELAY=0x0800C828)
NTTL_DELAY_CALLERS: tuple[tuple[int, tuple[int, ...]], ...] = (
    (0x0800C768, (
        0x080035AA, 0x08003B08, 0x08003F28, 0x08003F3A, 0x08003F4A, 0x08003F62, 0x08003FAA, 0x08003FBA,
        0x0800486A, 0x080053BE, 0x080053CE, 0x080053DA, 0x0800583C, 0x0800584C, 0x08005A8E, 0x08005AA0,
        0x08005B42, 0x08005B90, 0x0800886C, 0x080088D8, 0x0800894C, 0x080095A2, 0x080095B4, 0x080095C4,
        0x080095F0, 0x0800961C, 0x08009656, 0x08009666, 0x08009E50, 0x08009E60, 0x08009EB2, 0x08009EC2,
        0x0800A222, 0x0800A582, 0x0800A592, 0x0800A816, 0x0800A826, 0x0800A840, 0x0800A850, 0x0800A85E,
        0x0800A88C, 0x0800A89C, 0x0800AB12, 0x0800B282, 0x0800B29A, 0x0800B514, 0x0800B524, 0x0800B54C,
        0x0800B55C, 0x0800B57E, 0x0800B58E, 0x0800B786, 0x0800B7BC, 0x0800B7CC, 0x0800BAA0, 0x0800BAFA,
        0x0800C3A4, 0x0800C3B6, 0x0800C406, 0x0800C418, 0x0800C428, 0x0800C454, 0x0800C480, 0x0800C512,
        0x0800C522, 0x0800C5AA, 0x0800C5F8, 0x0800C814,
    )),
    (0x0800C798, (0x080054B8,)),
)
KEY_FLAG_ON_VALUE = 1
KEY_FLAG_AR_VALUE = 2             # F9 = 2 (Ar 抗重放)
FLAG_IDX = 8
ID_IDX = 6
CFN_MAX_TABLE_ADDR = 0x0800E314   # C.Fn 项最大值表（+8 = 0x0800E31C 原厂 0x01 -> 0x02）

CC_INIT_FN = 0x0800C858           # CC2500_Init (432 B)：折叠 47 次 WriteReg 释放 310 B 容纳抗重放 RX 引擎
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

DIG_BLOCK_BASE = 0x08008F34       # dig1(108B)+dig2(108B)+dig3(108B) 折叠释放 250 B（放 SPECK/频偏/SYNC0/UI）
DIG_BLOCK_SIZE = 324
DIG_BLOCK_ORIG = zlib.decompress(base64.b64decode(
    "eNor2MrndoBNwvMAH09MqcwDdgYN5gsvNzErMH9Y928BO/PVl5uYgOwV/xLAbEYg"
    "e9E/BTCbAcie828BG/NVQzeQ+mn/EsBskPoJ/xTAbJD6rn8FexkYZC4wcBTgtKsC"
    "ya4iJLtykOxKQ7IrAcmuKCS7QoiwywnJLhsku8yQ7DKA2gVSowW1C6RGBWoXSI0c"
    "3C4ADxl6+w=="))
assert len(DIG_BLOCK_ORIG) == DIG_BLOCK_SIZE
SEG7_TBL_ADDR = 0x0800D01C        # 32 字节 7 段码表（0x1F 原厂 0xE9 -> 0x60='r' 供 Ar 显示）

SETCH_FN = 0x0800B96C             # CC2500_SetChannel(ch=r0) (64 B)
SETCH_SIZE = 64
SETCH_ORIG = bytes.fromhex(
    "10b504460d48015d0d2001f094f80b482030015d0e2001f08ef808484030015d"
    "0f2001f088f8142000f048ff332001f0e3f87d20c00000f041ff10bd82e30008")
assert len(SETCH_ORIG) == SETCH_SIZE
CC_RXPKT_FN = 0x0800CA08          # CC2500_RxPacket(buf=r0, len=r1)
CC_WBURST_FN = 0x0800CB7C         # CC2500_WriteBurst(reg=r0, buf=r1, len=r2)
CUR_CH_ADDR = 0x2000016C          # 当前信道 (0..31 -> 显示 CH 01..32)
FREQ_TBL_ADDR = 0x0800E382        # 3×32B FREQ2/1/0 信道表
RF_RX_TASK_FN = 0x0800A954        # RF 接收主任务（0x1A 检查 + 读包 + 0xD5/0xA9 分发）
RF_RX_BUF_ADDR = 0x20000206       # 4B RF 接收缓冲（注意 2 字节对齐！必须逐字节 strb 写入）

ID_NUMERATOR = common.ID_NUMERATOR   # 50024
TEST_IDS = (0, 1, 37, 99)

# ---------------------------------------------------------------- 即时生效 hook
HOOK_ITEM_GATE = 0x080045EF         # dec 处理函数：bne->blo（item>=6 即 ID/F8/F9 均重设同步字）
HOOK_ITEM_GATE2 = 0x0800854F        # inc 处理函数：同上
HOOK_ORIG = b"\xd1"
HOOK_ORIG2 = b"\xd1"
HOOK_PATCH = b"\xd3"

# C.Fn / UI / LCD 验证地址常量
CFN_RENDER = 0x08003FD0
CFN_DEC_HANDLER = 0x080045AC
CFN_INC_HANDLER = 0x08008504
UI_BASE = 0x20000150
UI_CFN_OPEN = UI_BASE + 0x12        # 0x20000162
UI_EDIT = UI_BASE + 0x13            # 0x20000163
UI_ITEM = UI_BASE + 0x14            # 0x20000164
LCD_BUF = 0x20000408                # 16 字节 HT1621B 段码缓冲
SETTINGS_BASE = 0x20000418          # settings[0..7] = F1..F8, [8]=F9 KEY, [9]=EXT_GRP, [11]=OD11
SAVE_COUNTDOWN = 0x20000218
SAVE_REQUEST = 0x20000216
STUB_HELPERS = (0x080038F0, 0x0800BA40, 0x0800B810)


def _off(addr: int) -> int:
    return addr - BASE


def _hex(data: bytes) -> str:
    return data.hex(" ")


def _root() -> str:
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _resolve_image() -> str:
    return common.resolve_repo_path(DEVICE["image"], fallback_root=_root())


# ---------------------------------------------------------------- Thumb-1 汇编器
def _h(v: int) -> bytes:
    return struct.pack("<H", v & 0xFFFF)


def _t_ldr_pc(rt: int, imm8: int) -> bytes:
    assert 0 <= imm8 <= 0xFF
    return _h(0x4800 | ((rt & 7) << 8) | imm8)


def _t_ldrb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    return _h(0x7800 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7))


def _t_push_r4lr() -> bytes:
    return _h(0xB510)


def _t_pop_r4pc() -> bytes:
    return _h(0xBD10)


def _t_cmp_imm(rn: int, imm8: int) -> bytes:
    return _h(0x2800 | ((rn & 7) << 8) | (imm8 & 0xFF))


def _t_b(offset_bytes: int) -> bytes:
    assert offset_bytes % 2 == 0 and -0x800 <= offset_bytes // 2 <= 0x7FF
    return _h(0xE000 | ((offset_bytes // 2) & 0x7FF))


def _t_adds_ri(rn: int, rd: int, imm3: int) -> bytes:
    return _h(0x1C00 | ((imm3 & 7) << 6) | ((rn & 7) << 3) | (rd & 7))


def _t_movs_imm(rd: int, imm8: int) -> bytes:
    return _h(0x2000 | ((rd & 7) << 8) | (imm8 & 0xFF))


def _t_mov(rd: int, rm: int) -> bytes:
    return _h(0x4600 | ((rm & 7) << 3) | (rd & 7))


def _t_bl(addr: int, target: int) -> bytes:
    off = target - (addr + 4)
    assert -0x400000 <= off <= 0x3FFFFE and off % 2 == 0, (hex(addr), hex(target), off)
    s = 1 if off < 0 else 0
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = (i1 if s else ((~i1) & 1))
    j2 = (i2 if s else ((~i2) & 1))
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0xD000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def _t_lsrs(rd: int, rm: int, imm5: int) -> bytes:
    return _h(0x0800 | ((imm5 & 0x1F) << 6) | ((rm & 7) << 3) | (rd & 7))


def _t_uxtb(rd: int, rm: int) -> bytes:
    return _h(0xB2C0 | ((rm & 7) << 3) | (rd & 7))


def _t_eors(rdn: int, rm: int) -> bytes:
    return _h(0x4040 | ((rm & 7) << 3) | (rdn & 7))


_COND_OP = {
    "beq": 0xD000, "bne": 0xD100, "bcs": 0xD200, "bhs": 0xD200,
    "bcc": 0xD300, "blo": 0xD300, "bmi": 0xD400, "bpl": 0xD500,
    "bhi": 0xD800, "bls": 0xD900,
}


class _Asm:
    """轻量 Thumb-1 汇编器（用于同步字函数与 0x0800D414 代码洞）。"""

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

    def b_abs(self, target: int) -> None:
        self.emit(_t_b(target - (self.here() + 4)))

    def push(self, regs: list[int], lr: bool = False) -> None:
        m = sum(1 << r for r in regs) | (0x100 if lr else 0)
        self.emit(_h(0xB400 | m))

    def pop(self, regs: list[int], pc: bool = False) -> None:
        m = sum(1 << r for r in regs) | (0x100 if pc else 0)
        self.emit(_h(0xBC00 | m))

    def movs(self, rd: int, imm8: int) -> None:
        self.emit(_t_movs_imm(rd, imm8))

    def mov(self, rd: int, rm: int) -> None:
        self.emit(_t_mov(rd, rm))

    def cmp_imm(self, rn: int, imm8: int) -> None:
        self.emit(_t_cmp_imm(rn, imm8))

    def cmp_reg(self, rn: int, rm: int) -> None:
        self.emit(_h(0x4280 | ((rm & 7) << 3) | (rn & 7)))

    def adds_r(self, rd: int, rn: int, rm: int) -> None:
        self.emit(_h(0x1800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def adds_i(self, rd: int, rn: int, imm3: int) -> None:
        assert 0 <= imm3 <= 7
        self.emit(_h(0x1C00 | ((imm3 & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def subs_r(self, rd: int, rn: int, rm: int) -> None:
        self.emit(_h(0x1A00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def subs_i(self, rd: int, rn: int, imm3: int) -> None:
        assert 0 <= imm3 <= 7
        self.emit(_h(0x1E00 | ((imm3 & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def bx(self, rm: int) -> None:
        self.emit(_h(0x4700 | ((rm & 0xF) << 3)))

    def muls(self, rdm: int, rn: int) -> None:
        """MULS T1: 010000 1101 Rn Rdm -> Rdm = Rn * Rdm."""
        self.emit(_h(0x4340 | ((rn & 7) << 3) | (rdm & 7)))

    def lsls_i(self, rd: int, rm: int, i5: int) -> None:
        self.emit(_h(0x0000 | ((i5 & 0x1F) << 6) | ((rm & 7) << 3) | (rd & 7)))

    def lsrs_i(self, rd: int, rm: int, i5: int) -> None:
        self.emit(_t_lsrs(rd, rm, i5))

    def uxtb(self, rd: int, rm: int) -> None:
        self.emit(_t_uxtb(rd, rm))

    def adds_i8(self, rd: int, i8: int) -> None:
        self.emit(_h(0x3000 | ((rd & 7) << 8) | (i8 & 0xFF)))

    def subs_i8(self, rd: int, i8: int) -> None:
        self.emit(_h(0x3800 | ((rd & 7) << 8) | (i8 & 0xFF)))

    def orrs(self, rd: int, rm: int) -> None:
        self.emit(_h(0x4300 | ((rm & 7) << 3) | (rd & 7)))

    def ands(self, rd: int, rm: int) -> None:
        self.emit(_h(0x4000 | ((rm & 7) << 3) | (rd & 7)))

    def eors(self, rd: int, rm: int) -> None:
        self.emit(_h(0x4040 | ((rm & 7) << 3) | (rd & 7)))

    def mvns(self, rd: int, rm: int) -> None:
        self.emit(_h(0x43C0 | ((rm & 7) << 3) | (rd & 7)))

    def rors(self, rd: int, rm: int) -> None:
        self.emit(_h(0x41C0 | ((rm & 7) << 3) | (rd & 7)))

    def sub_sp(self, imm_bytes: int) -> None:
        assert imm_bytes % 4 == 0 and 0 <= imm_bytes // 4 <= 0x7F
        self.emit(_h(0xB080 | (imm_bytes // 4)))

    def add_sp(self, imm_bytes: int) -> None:
        assert imm_bytes % 4 == 0 and 0 <= imm_bytes // 4 <= 0x7F
        self.emit(_h(0xB000 | (imm_bytes // 4)))

    def add_sp_imm(self, rd: int, imm_bytes: int) -> None:
        assert imm_bytes % 4 == 0 and 0 <= imm_bytes // 4 <= 0xFF
        self.emit(_h(0xA800 | ((rd & 7) << 8) | (imm_bytes // 4)))

    def ldr_sp(self, rt: int, off_bytes: int = 0) -> None:
        assert off_bytes % 4 == 0 and 0 <= off_bytes // 4 <= 0xFF
        self.emit(_h(0x9800 | ((rt & 7) << 8) | (off_bytes // 4)))

    def str_sp(self, rt: int, off_bytes: int = 0) -> None:
        assert off_bytes % 4 == 0 and 0 <= off_bytes // 4 <= 0xFF
        self.emit(_h(0x9000 | ((rt & 7) << 8) | (off_bytes // 4)))

    def ldr_r(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_h(0x5800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def str_r(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_h(0x5000 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldr_i(self, rt: int, rn: int, off_bytes: int = 0) -> None:
        assert off_bytes % 4 == 0 and 0 <= off_bytes // 4 <= 31
        self.emit(_h(0x6800 | ((off_bytes // 4) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def str_i(self, rt: int, rn: int, off_bytes: int = 0) -> None:
        assert off_bytes % 4 == 0 and 0 <= off_bytes // 4 <= 31
        self.emit(_h(0x6000 | ((off_bytes // 4) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldrh_i(self, rt: int, rn: int, off_bytes: int = 0) -> None:
        assert off_bytes % 2 == 0 and 0 <= off_bytes // 2 <= 31
        self.emit(_h(0x8800 | ((off_bytes // 2) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldrb_i(self, rt: int, rn: int, i5: int = 0) -> None:
        assert 0 <= i5 <= 31, i5
        self.emit(_t_ldrb_imm(rt, rn, i5))

    def strb_i(self, rt: int, rn: int, i5: int = 0) -> None:
        assert 0 <= i5 <= 31, i5
        self.emit(_h(0x7000 | ((i5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldrb_r(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_h(0x5C00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def strb_r(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_h(0x5400 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldrh_r(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_h(0x5A00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def branch(self, kind: str, label: str) -> None:
        self.fixups.append((len(self.code), kind, label, 0))
        self.emit(b"\x00\x00")

    def ldr_pc(self, rt: int, target: int) -> None:
        pc = (self.here() + 4) & ~3
        imm8 = (target - pc) // 4
        assert (target - pc) % 4 == 0 and 0 <= imm8 <= 0xFF, (hex(target), hex(pc))
        self.emit(_t_ldr_pc(rt, imm8))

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
                out[off:off + 2] = _t_ldr_pc(reg, (target - pc) // 4)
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


def build_sync_function(key: int, anti_replay: bool = False,
                        sync0_mode_addr: int | None = None) -> bytes:
    """生成 56 字节替换函数体：44 字节代码 + KEY/FLAG/50024 三个字面量。"""
    key = common.validate_key(key)
    key_lit = SYNC_FUNC + 0x2C
    flag_lit = SYNC_FUNC + 0x30
    orig_lit = SYNC_FUNC + 0x34        # 50024 保持原厂字面量地址 0x0800B9E0
    assert orig_lit + 4 == SYNC_FUNC_END

    a = _Asm(SYNC_FUNC)
    if anti_replay:
        assert sync0_mode_addr is not None
        a.emit(_t_push_r4lr())               # +00 push {r4, lr}
        a.ldr_pc(3, flag_lit)                # +02 ldr r3, =KEY_FLAG_ADDR
        a.emit(_t_ldrb_imm(3, 3))            # +04 ldrb r3, [r3]
        a.subs_i8(3, 1)                      # +06 subs r3, #1 (1->0, 2->1, 0/3+ -> >1)
        a.emit(_t_cmp_imm(3, 1))             # +08 cmp r3, #1
        a.branch("bls", "key_branch")        # +0A bls key_branch
        a.emit(_t_adds_ri(0, 1, 1))          # +0C adds r1, r0, #1
        a.ldr_pc(0, orig_lit)                # +0E ldr r0, =50024
        a.bl(DIV_HELPER)                     # +10 bl __aeabi_uidiv
        a.branch("b", "write_sync")          # +14 b write_sync
        a.label("key_branch")                # +16
        a.ldr_pc(2, key_lit)                 # +16 ldr r2, =KEY
        a.emit(_t_eors(0, 2))                # +18 eors r0, r2
        a.label("write_sync")                # +1A
        a.emit(_t_mov(4, 0))                 # +1A mov r4, r0
        a.emit(_t_lsrs(1, 0, 8))             # +1C lsrs r1, r0, #8
        a.emit(_t_movs_imm(0, 4))            # +1E movs r0, #4 (SYNC1)
        a.bl(HELPER_REG_WRITE)               # +20 bl WriteReg
        a.emit(_t_uxtb(1, 4))                # +24 uxtb r1, r4 (SYNC0)
        a.bl(sync0_mode_addr)                # +26 bl ar_write_sync0_and_mode
        a.emit(_t_pop_r4pc())                # +2A pop {r4, pc}
    else:
        a.emit(_t_push_r4lr())               # +00 push {r4, lr}
        a.ldr_pc(3, flag_lit)                # +02 ldr r3, =KEY_FLAG_ADDR
        a.emit(_t_ldrb_imm(3, 3))            # +04 ldrb r3, [r3]
        a.emit(_t_cmp_imm(3, 0))             # +06 cmp r3, #0
        a.branch("bne", "key_branch")        # +08 bne key_branch
        a.emit(_t_adds_ri(0, 1, 1))          # +0A adds r1, r0, #1
        a.ldr_pc(0, orig_lit)                # +0C ldr r0, =50024
        a.bl(DIV_HELPER)                     # +0E bl __aeabi_uidiv
        a.branch("b", "write_sync")          # +12 b write_sync
        a.label("key_branch")                # +14
        a.ldr_pc(2, key_lit)                 # +14 ldr r2, =KEY
        a.emit(_t_eors(0, 2))                # +16 eors r0, r2
        a.label("write_sync")                # +18
        a.emit(_t_mov(4, 0))                 # +18 mov r4, r0
        a.emit(_t_lsrs(1, 0, 8))             # +1A lsrs r1, r0, #8
        a.emit(_t_movs_imm(0, 4))            # +1C movs r0, #4
        a.bl(HELPER_REG_WRITE)               # +1E bl rf_write_reg8
        a.emit(_t_uxtb(1, 4))                # +22 uxtb r1, r4
        a.emit(_t_movs_imm(0, 5))            # +24 movs r0, #5
        a.bl(HELPER_REG_WRITE)               # +26 bl rf_write_reg8
        a.emit(_t_pop_r4pc())                # +2A pop {r4, pc}
    code = a.finish()
    assert len(code) == 0x2C, len(code)
    lits = struct.pack("<III", key, KEY_FLAG_ADDR, ID_NUMERATOR)
    blob = code + lits
    assert len(blob) == SYNC_FUNC_SIZE == SYNC_FUNC_END - SYNC_FUNC
    return blob


def _power_limit(use_512: bool, use_1024: bool, use_8192: bool) -> int:
    if use_8192:
        return ext_8192.PWR_MIN_8192
    return 0x64 if use_1024 else (0x5A if use_512 else 0x50)


def _build_cave(unlock_512: bool, ui_redesign: bool,
                unlock_1024: bool = False,
                overdrive_11: bool = False,
                ar_atk_ui_addr: int | None = None,
                unlock_8192: bool = False) -> tuple[bytes, dict[str, int]]:
    """在同一段 646 B 空间内生成四灯头查表、功率、F9 和显示逻辑。"""
    use_1024 = unlock_8192 or bool(unlock_1024)
    use_512 = use_1024 or bool(unlock_512)
    use_od11 = bool(overdrive_11)
    max_pwr = _power_limit(use_512, use_1024, unlock_8192)
    min_us = 42 if use_1024 else (52 if use_512 else 65)
    max_q = max_pwr // 10
    ttl_addr = 0x0800D922 if use_1024 else (0x0800D936 if use_512 else 0x0800D94A)

    a = _Asm(CAVE_BASE)

    # 1a) Multi 脉宽查表入口 (0x0800634E): r0 = 0x50 - Multi_power[grp] (0..80)
    #     映射至 TTL_101[idx + (max_pwr - 0x50)]，与原厂 0x0800D18A 四灯头逐字节等价
    a.label("lookup_multi_256")
    a.emit(_t_uxtb(0, 0))
    a.cmp_imm(0, 0x50)
    a.branch("bls", "lm_ok")
    a.movs(0, 0x50)
    a.label("lm_ok")
    if max_pwr > 0x50:
        a.adds_i8(0, max_pwr - 0x50)
    a.movs(1, 1)                         # r1=1 -> Multi (不走 OD11/F8 CT)
    a.branch("b", "lp_entry")

    # 1b) 共用 4 灯头 M / t0.1 脉宽查表 (0x08006296 / 0x08004B02): r0 = idx (0..max_pwr)
    #     - OD11=1 且 idx==max_pwr -> 安全满放脉宽 (8500/8200/8700/8700µs)
    #     - F8 COLOR=1 且 非 HSS 且 idx>=max_pwr-0x50 -> 查原厂 4 灯头 CT 表 0x0800D412 (步长 0x144)
    #     - 其余 (F8=0 / HSS / 1/512..1/1024) -> 查原厂 TTL_101 子表 + 最短脉宽下限保护
    a.label("lookup_head_pulse")
    a.cmp_imm(0, max_pwr)
    a.branch("bls", "lp_cl")
    a.movs(0, max_pwr)
    a.label("lp_cl")
    a.movs(1, 0)                         # r1=0 -> M/t0.1
    a.label("lp_entry")
    a.push([4], lr=False)
    a.mov(4, 1)
    a.ldr_lbl(1, "lit_head")             # 0x200001D0 ([+0]=h1, [+2]=h2)
    a.ldrb_i(2, 1, 0)
    a.movs(3, 0)                         # head = 0 (H200)
    a.cmp_imm(2, 2)
    a.branch("beq", "lp_h1")
    a.cmp_imm(2, 3)
    a.branch("beq", "lp_h1")
    a.cmp_imm(2, 4)
    a.branch("bne", "lp_calc")
    a.ldrb_i(2, 1, 2)                    # h2 = RAM[0x200001D2]
    a.movs(3, 2)                         # head = 2 (H200R)
    a.cmp_imm(2, 6)
    a.branch("bne", "lp_calc")
    a.movs(3, 3)                         # head = 3 (变体灯头)
    a.branch("b", "lp_calc")
    a.label("lp_h1")
    a.movs(3, 1)                         # head = 1 (H200J)
    a.label("lp_calc")
    a.cmp_imm(4, 0)
    a.branch("bne", "lp_ttl")            # Multi 直接走 TTL_101[20..100]
    if use_od11:
        a.cmp_imm(0, max_pwr)
        a.branch("bne", "lp_ct")
        a.ldr_lbl(1, "lit_settings")
        a.ldrb_i(1, 1, OD11_FLAG_IDX)
        a.cmp_imm(1, 0)
        a.branch("beq", "lp_ct")
        a.lsls_i(0, 3, 1)
        a.adr_lbl(1, "tbl_od11")
        a.ldrh_r(0, 1, 0)
        a.pop([4], pc=False)
        a.bx_lr()
    a.label("lp_ct")
    a.ldr_lbl(1, "lit_settings")         # 0x20000418
    a.ldrb_i(2, 1, 7)                    # settings[7] = 原厂 F8 COLOR
    a.cmp_imm(2, 1)
    a.branch("bne", "lp_ttl")
    a.ldr_lbl(1, "lit_mode")             # 0x2000015D
    a.ldrb_i(2, 1, 0)
    a.lsls_i(2, 2, 27)                   # bit4 = HSS
    a.branch("bmi", "lp_ttl")            # HSS 下不走色温表
    if max_pwr > 0x50:
        a.cmp_imm(0, max_pwr - 0x50)
        a.branch("blo", "lp_ttl")        # 1/512..1/1024 安全回落 TTL 表（防 81 项 CT 表下溢）
        a.subs_i8(0, max_pwr - 0x50)
    a.movs(2, 0x51)
    a.lsls_i(2, 2, 2)                    # 81 * 4 = 0x144 (每灯头 CT 表步长)
    a.muls(3, 2)
    a.ldr_lbl(1, "lit_ct_tbl")           # 0x0800D412 (原厂 4 灯头色温表，100% 未动)
    a.adds_r(1, 1, 3)
    a.lsls_i(0, 0, 2)                    # ct_idx * 4
    a.adds_r(0, 1, 0)
    a.ldrh_i(0, 0, 2)                    # [entry + 2] = 脉宽 µs
    a.pop([4], pc=False)
    a.bx_lr()
    a.label("lp_ttl")
    a.movs(2, 0xCA)
    a.muls(3, 2)                         # r3 = head * 202
    a.ldr_lbl(1, "lit_ttl_tbl")          # 0x0800D922 / 0x0800D936 / 0x0800D94A
    a.adds_r(1, 1, 3)
    if unlock_8192:
        # 最高索引从 100 移到 130。原表仍有 101 项，前三档沿用扩展版插值。
        a.cmp_imm(0, 30)
        a.branch("bhs", "lp_table")
        a.ldrh_i(2, 1, 0)
        a.lsls_i(0, 0, 1)
        a.adds_i8(0, 68)
        a.muls(0, 2)
        a.lsrs_i(0, 0, 7)
        a.pop([4], pc=False)
        a.bx_lr()
        a.label("lp_table")
        a.subs_i8(0, 30)
    a.lsls_i(0, 0, 1)
    a.ldrh_r(0, 1, 0)
    a.cmp_imm(0, min_us)                 # IGBT 最短脉宽下限保护 (42/52/65µs)
    a.branch("bhs", "lp_ret")
    a.movs(0, min_us)
    a.label("lp_ret")
    a.pop([4], pc=False)
    a.bx_lr()

    # 2) Flash 持久化扩展保存 (0x0800446C): 保留 r0/r1，写 KEY->+0x16([r1,#2])，0xA0|EXT_GRP->+0x17([r1,#3])
    a.label("flash_save_ext")
    a.ldr_lbl(3, "lit_settings")
    a.ldrb_i(2, 3, 8)                    # settings[8] = KEY
    a.strb_i(2, 1, 2)
    a.ldrb_i(2, 3, 9)                    # settings[9] = EXT_GRP (0..16)
    a.cmp_imm(2, 0)
    a.branch("beq", "fse_st")
    a.cmp_imm(2, 16)
    a.branch("bhi", "fse_z")
    a.movs(3, 0xA0)
    a.orrs(2, 3)
    a.branch("b", "fse_st")
    a.label("fse_z")
    a.movs(2, 0)
    a.label("fse_st")
    a.strb_i(2, 1, 3)
    a.bx_lr()

    # 4) Flash 持久化扩展载入 (0x0800CD44): 保留 r0/r1/r2，完成原厂拷贝并恢复 KEY(settings[8]) 与 EXT_GRP(settings[9])
    a.label("flash_load_ext")
    a.push([4], lr=False)
    a.ldr_i(3, 1, 0x14)
    a.str_i(3, 0, 0)
    a.ldrb_i(3, 0, 0)
    a.strb_i(3, 2, 4)
    a.ldrb_i(3, 0, 1)
    a.strb_i(3, 2, 5)
    a.ldr_lbl(4, "lit_settings")
    a.ldrb_i(3, 0, 2)                    # record[+0x16] = KEY (0=OFF, 1=On, 2=Ar)
    a.cmp_imm(3, 2)
    a.branch("bls", "fle_k")
    a.movs(3, 0)
    a.label("fle_k")
    a.strb_i(3, 4, 8)
    a.ldrb_i(3, 0, 3)                    # record[+0x17] = 0xA0 | EXT_GRP
    a.lsrs_i(4, 3, 5)
    a.cmp_imm(4, 5)                      # 顶 3 位 == 0b101 (0xA0..0xBF)?
    a.branch("bne", "fle_gz")
    a.lsls_i(3, 3, 27)
    a.lsrs_i(3, 3, 27)                   # 低 5 位 (0..31)
    a.cmp_imm(3, 16)
    a.branch("bls", "fle_gs")
    a.label("fle_gz")
    a.movs(3, 0)
    a.label("fle_gs")
    a.ldr_lbl(4, "lit_settings")
    a.strb_i(3, 4, 9)
    a.pop([4], pc=False)
    a.bx_lr()

    if use_512 or use_od11:
        # 5) M 功率分母解码 (0x080050DC)
        a.label("m_disp_dec")
        if use_1024 or use_od11:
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
                a.bl(0x08009150)         # digMain1 = '1'
                a.movs(0, 0)
                a.movs(1, 0x16)
                a.bl(SEG_SET_FN)         # 小数点 (SEG 22, COM 0)
                a.movs(0, 1)
                a.movs(1, 0x10)
                a.bl(0x080091BC)         # digMain2 = '1'
                a.pop([4, 5], pc=False)
                a.ldr_lbl(3, "lit_done_50ba")
                a.bx(3)
            a.label("md_slash")
            if not use_1024:
                a.adds_i(0, 0, 1 if use_512 else 2)  # 512 基数->1..10; 256 基数->2..10
            last_digit = 13 if unlock_8192 else 10
            a.cmp_imm(0, last_digit)
            a.branch("bls", "md_ok")
            a.movs(0, last_digit)
            a.label("md_ok")
            a.mov(4, 0)
            a.movs(0, 3)
            a.movs(1, 0x16)
            a.bl(SEG_SET_FN)             # 点亮 "1/" (SEG 22, COM 3)
            a.lsls_i(2, 4, 1)
            a.adds_r(2, 2, 4)
            a.adr_lbl(3, "tbl_denom")
            a.adds_r(3, 3, 2)
            a.ldrb_i(0, 3, 0)
            a.ldrb_i(7, 3, 1)
            a.ldrb_i(5, 3, 2)
            a.pop([4], pc=True)
        else:
            a.adds_i(0, 0, 1)            # 512 基数 -> 1..10
            a.cmp_imm(0, 10)
            a.branch("bls", "md_ok")
            a.movs(0, 10)
            a.label("md_ok")
            a.lsls_i(2, 0, 1)
            a.adds_r(2, 2, 0)
            a.adr_lbl(3, "tbl_denom")
            a.adds_r(3, 3, 2)
            a.ldrb_i(0, 3, 0)
            a.ldrb_i(7, 3, 1)
            a.ldrb_i(5, 3, 2)
            a.bx_lr()

        # 6) RF 远程功率钳位 (0x0800B406): 0xBC(M) 放行至 max_pwr + 0xFE->1.1/1；0xBD(Multi) 保持 0x50
        a.label("rf_clamp")
        a.lsls_i(1, 0, 30)
        a.branch("bmi", "rf_multi")
        if use_od11:
            a.ldr_lbl(3, "lit_settings")
            a.cmp_imm(2, RF_OD11_CODE)
            a.branch("bne", "rf_m_norm")
            a.movs(2, 0)
            a.strb_r(2, 0, 6)
            a.movs(2, 1)
            a.strb_i(2, 3, OD11_FLAG_IDX)
            a.bx_lr()
            a.label("rf_m_norm")
            a.movs(1, 0)
            a.strb_i(1, 3, OD11_FLAG_IDX)
        a.movs(1, max_pwr)
        a.branch("b", "rf_chk")
        a.label("rf_multi")
        a.movs(1, 0x50)
        a.label("rf_chk")
        a.strb_r(2, 0, 6)
        a.cmp_reg(2, 1)
        a.branch("bls", "rf_ret")
        a.cmp_imm(2, 0xFF)
        a.branch("beq", "rf_ret")
        a.strb_r(1, 0, 6)
        a.label("rf_ret")
        a.bx_lr()

    if use_od11:
        # 7a) - 键 M 模式 (0x0800465A): 1.1/1 -> 1/1 -> 1/2+0.9...
        a.label("m_key_dec_od11")
        a.ldrb_r(0, 3, 1)
        a.ldr_lbl(2, "lit_settings")
        a.cmp_imm(0, 0)
        a.branch("bne", "mkd_step")
        a.ldrb_i(0, 2, OD11_FLAG_IDX)
        a.cmp_imm(0, 0)
        a.branch("bne", "mkd_clr")
        a.label("mkd_step")
        a.cmp_imm(0, max_pwr)
        a.branch("bhs", "mkd_clr")
        a.adds_i(0, 0, 1)
        a.strb_r(0, 3, 1)
        a.label("mkd_clr")
        a.movs(0, 0)
        a.strb_i(0, 2, OD11_FLAG_IDX)
        a.movs(2, 0)
        a.bx_lr()

        # 7b) + 键 M 模式 (0x080085B0): 1/2+0.9 -> 1/1 -> 1.1/1
        a.label("m_key_inc_od11")
        a.ldrb_r(1, 0, 3)
        a.ldr_lbl(2, "lit_settings")
        a.cmp_imm(1, 0)
        a.branch("bne", "mki_below")
        a.movs(1, 1)
        a.strb_i(1, 2, OD11_FLAG_IDX)
        a.movs(2, 0)
        a.bx_lr()
        a.label("mki_below")
        a.cmp_imm(1, 0xFF)
        a.branch("beq", "mki_clr")
        a.cmp_imm(1, max_pwr)
        a.branch("bls", "mki_sub")
        a.movs(1, max_pwr)
        a.label("mki_sub")
        a.subs_i(1, 1, 1)
        a.strb_r(1, 0, 3)
        a.label("mki_clr")
        a.movs(1, 0)
        a.strb_i(1, 2, OD11_FLAG_IDX)
        a.movs(2, 0)
        a.bx_lr()

    if use_512:
        # 8) HSS 查表防越界 (0x080061F8)
        a.label("hss_clamp")
        a.ldr_lbl(0, "lit_grp")
        a.ldrb_i(1, 0, 0)
        a.ldr_lbl(0, "lit_mpwr")
        a.ldrb_r(0, 0, 1)
        a.ldr_lbl(2, "lit_head")
        a.ldrb_i(3, 2, 0)
        a.movs(1, 0x50)
        a.cmp_imm(3, 4)
        a.branch("bne", "hc_cmp")
        a.movs(1, 0x32)
        a.label("hc_cmp")
        a.cmp_reg(0, 1)
        a.branch("bls", "hc_ok")
        a.mov(0, 1)
        a.label("hc_ok")
        a.movs(1, 0x50)
        a.subs_r(0, 1, 0)
        a.ldr_lbl(2, "lit_diag")
        a.strb_i(0, 2, 0)
        a.lsls_i(1, 0, 1)
        a.ldr_lbl(2, "lit_hss_tbl")
        a.bx_lr()

        # 9) 热累计查表防越界 (0x08008224)
        a.label("thermal_clamp")
        a.ldrb_r(0, 3, 0)
        a.cmp_imm(0, 0x50)
        a.branch("bls", "th_ok")
        a.movs(0, 0x50)
        a.label("th_ok")
        a.ldrb_r(0, 1, 0)
        a.bx_lr()

    if ui_redesign:
        # 10) display_task 尾部钩子 (0x08009480): F9 KEY/Ar(1/2) 点亮主屏独立 C.Fn(0,1)；抗重放拦截绘制 AtK
        a.label("ui_key_indicator")
        a.push([], lr=True)
        a.bl(SEG_SET_FN)
        a.ldr_lbl(0, "lit_settings")
        a.ldrb_i(0, 0, 8)
        a.cmp_imm(0, 0)
        a.branch("beq", "uki_atk")
        a.movs(0, 1)
        a.movs(1, 0)
        a.bl(SEG_SET_FN)
        a.label("uki_atk")
        if ar_atk_ui_addr is not None:
            a.ldr_lbl(0, "lit_lcd_buf")
            a.bl(ar_atk_ui_addr)
        a.pop([], pc=True)

    # 字面量与只读表区（4 字节对齐）
    a.align4_zero()
    a.label("lit_head")
    a.word(0x200001D0)
    a.label("lit_settings")
    a.word(SETTINGS_BASE)                # 0x20000418 ([+7]=F8 COLOR, [+8]=F9 KEY, [+9]=EXT_GRP, [+11]=OD11)
    a.label("lit_mode")
    a.word(0x2000015D)
    a.label("lit_ct_tbl")
    a.word(0x0800D412)
    a.label("lit_ttl_tbl")
    a.word(ttl_addr)
    if ui_redesign and ar_atk_ui_addr is not None:
        a.label("lit_lcd_buf")
        a.word(LCD_BUF)
    if use_512 or use_od11:
        if use_1024 or use_od11:
            a.label("lit_done_50ba")
            a.word(0x080050BA | 1)
        if use_od11:
            a.label("tbl_od11")
            for v in (8500, 8200, 8700, 8700):
                a.emit(struct.pack("<H", v))
        a.label("tbl_denom")
        if unlock_8192:
            a.raw(bytes([1, 9, 2,  0, 9, 6,  0, 4, 8]))  # 三位段码：192、096、048
        a.raw(bytes([
            0, 2, 4,  5, 1, 2,  2, 5, 6,  1, 2, 8,  6, 4, 0,  3, 2, 0,
            1, 6, 0,  8, 0, 0,  4, 0, 0,  2, 0, 0,  1, 0, 0,
        ]))
        a.align4_zero()
    if use_512:
        a.label("lit_grp")
        a.word(0x20000166)
        a.label("lit_mpwr")
        a.word(0x20000184)
        a.label("lit_diag")
        a.word(0x20000196)
        a.label("lit_hss_tbl")
        a.word(0x0800DC4A)

    blob = a.finish()
    assert len(blob) <= CAVE_MAX, (len(blob), CAVE_MAX)
    return blob, dict(a.labels)


def _build_cave3(f9_ar_draw_addr: int | None = None) -> tuple[bytes, dict[str, int]]:
    """在 0x08004BA4 (<=80B) 汇编 C.Fn F9 KEY(OFF/On/Ar) 渲染分发 + F8 CT HV 电压防下溢。"""
    a = _Asm(CAVE3_BASE)

    # C.Fn F9 KEY 渲染分发 (0x0800401E): item==7 保持原厂 F8 COLOR；item==8 渲染 F9(无线图标+OFF/On/Ar)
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
    a.ldrb_i(0, 5, 0)                    # [r5] = UI_EDIT
    a.cmp_imm(0, 1)
    a.branch("bne", "cf9_val")
    a.ldrb_i(0, 6, 3)                    # 编辑闪烁相位
    a.cmp_imm(0, 0)
    a.branch("beq", "cf9_exit")
    a.label("cf9_val")
    a.ldrb_i(0, 4, 8)                    # settings[8] = F9 KEY (0=OFF, 1=On, 2=Ar)
    a.cmp_imm(0, 0)
    a.branch("beq", "cf9_off")
    if f9_ar_draw_addr is not None:
        a.cmp_imm(0, 2)
        a.branch("bne", "cf9_on")
        a.bl(f9_ar_draw_addr)
        a.label("cf9_on")
    a.ldr_lbl(3, "lit_cfn_on")
    a.bx(3)
    a.label("cf9_off")
    a.ldr_lbl(3, "lit_cfn_off")
    a.bx(3)
    a.label("cf9_exit")
    a.ldr_lbl(3, "lit_cfn_exit")
    a.bx(3)

    # F8 COLOR 充电目标电压查表索引防下溢 (0x08005C7E): pwr>0x50(1/512..1/1024) 钳位至 0x50 -> idx=0(安全原厂最低色温电压)
    a.label("ct_idx_clamp")
    a.cmp_imm(0, 0x50)
    a.branch("bls", "cic_ok")
    a.movs(0, 0x50)
    a.label("cic_ok")
    a.movs(1, 0x50)
    a.subs_r(0, 1, 0)
    a.bx_lr()

    a.align4_zero()
    a.label("lit_cfn_on")
    a.word(0x08004236 | 1)
    a.label("lit_cfn_off")
    a.word(0x08004244 | 1)
    a.label("lit_cfn_exit")
    a.word(0x08004080 | 1)

    blob = a.finish()
    assert len(blob) <= CAVE3_MAX, (len(blob), CAVE3_MAX)
    return blob, dict(a.labels)


def _build_ar_dig_block(pktlen_addr: int) -> tuple[bytes, dict[str, int]]:
    """折叠 dig1/dig2/dig3 (0x08008F34..0x08009077, 324 B) 并嵌入 SPECK-64/128、频偏收尾、SYNC0 模式同步与 Ar/AtK UI。"""
    labels: dict[str, int] = {}

    # Sub-block 1 (0x08008F34..0x08008F9F, 108 B): dig1 + dig_common + ar_write_sync0_and_mode
    s1 = _Asm(DIG_BLOCK_BASE)
    s1.label("dig1")
    s1.adr_lbl(2, "tbl_12")
    s1.branch("b", "dig_common")
    s1.label("dig_common")
    s1.push([4, 5, 6, 7], lr=True)
    s1.mov(6, 1)
    s1.mov(7, 2)
    s1.lsls_i(0, 0, 27)
    s1.lsrs_i(0, 0, 27)
    s1.ldr_lbl(1, "lit_7seg")
    s1.ldrb_r(4, 1, 0)
    s1.movs(5, 0)
    s1.label("dc_lp")
    s1.lsrs_i(4, 4, 1)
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

    # Sub-block 2 (0x08008FA0..0x0800900B, 108 B): dig2 + speck64_128_enc(88B) + ar_f9_draw_ar(18B)
    s2 = _Asm(DIG_BLOCK_BASE + 108)
    s2.label("dig2")
    s2.b_abs(DIG_BLOCK_BASE)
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

    # Sub-block 3 (0x0800900C..0x08009077, 108 B): dig3 + ar_write_freq_and_cal + ar_main_atk_ui
    s3 = _Asm(DIG_BLOCK_BASE + 216)
    s3.label("dig3")
    s3.adr_lbl(2, "tbl_3")
    s3.b_abs(labels["dig_common"])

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

    # ar_main_atk_ui(r0 = LCD_BUF): 若 AR_STATE.atk_alarm!=0，清底行 3 位写入 "AtK"(07 e7 1e 60) + 无线天线(0x08@+15)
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
    """折叠 CC2500_Init (0x0800C858, 432 B) 并嵌入 12B SPECK 验签/滑动窗/双帧重同步/0x1A 封堵引擎。"""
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

    # 2) ar_rx_packet(r0=rx_buf, r1=4): F9!=2 尾跳原厂 4B RxPacket；F9==2 执行 12B SPECK+MAC+W=4096+KeeLoq
    #    注意 AD200 RF_RX_BUF_ADDR=0x20000206 仅 2 字节对齐，解密写回必须逐字节 strb（零 HardFault）！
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
    a.adds_i(0, 0, 1)
    a.cmp_reg(5, 0)
    a.branch("beq", "ar_acc")
    a.str_r(5, 3, 2)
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
    a.strb_r(0, 4, 1)                    # 逐字节写回，安全兼容 2B 对齐 0x20000206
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

    # 4) ar_arm_1a (0x0800B308): F9==2 拒绝置 0x1A 预备态与 PKTLEN=1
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

    # 5) ar_check_1a_ok (0x0800A970): 仅当 [r5]==0x1A 且 F9!=2 返回 Z=1；F9==2 恒封堵盲闪绕过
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
    """原位改写 SetChannel (0x0800B96C, 64 B)：F9==2 时对 24-bit FREQ2:1:0 施加密钥频偏。"""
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
    a.ldr_pc(0, LITERAL_FLAG_ADDR)       # 直接复用 SYNC_FUNC+0x30 的 FLAG 字面量！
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


def _build_cave2() -> tuple[bytes, dict[str, int]]:
    """在 0x080062A0 (<=92B) 汇编 16 组按键循环 + VA 10 段组别映射 + 2.4G RX 16 组匹配。"""
    a = _Asm(CAVE2_BASE)

    # gr_cycle_16(r0=0x20000150): 保留 r0/r1，循环 EXT_GRP(1..16: A..F,0..9) 并钳位 legacy_grp([r0,#0x16])<=5
    a.label("gr_cycle_16")
    a.ldr_lbl(3, "lit_ext2")
    a.ldrb_i(2, 3, 0)
    a.cmp_imm(2, 0)
    a.branch("beq", "gr_fb")
    a.cmp_imm(2, 16)
    a.branch("bls", "gr_inc")
    a.label("gr_fb")
    a.ldrb_i(2, 0, 0x16)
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
    a.strb_i(2, 0, 0x16)
    a.bx_lr()

    # grp_disp_16(r4=legacy_grp): 返回 r0=(ext+9)&0x0F (0..9->0x00..0x09, A..F->0x0A..0x0F) 供 0x08008D58 查表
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

    # rf_grp_match16(r6=legacy_grp): 保留 r0/r1/r2/r6，返回 r3=(ext+9)&0x0F
    a.label("rf_grp_match16")
    a.ldr_lbl(3, "lit_ext2")
    a.ldrb_i(3, 3, 0)
    a.cmp_imm(3, 0)
    a.branch("beq", "rfg_fb")
    a.cmp_imm(3, 16)
    a.branch("bls", "rfg_ok")
    a.label("rfg_fb")
    a.mov(3, 6)
    a.label("rfg_ok")
    a.adds_i8(3, 9)
    a.lsls_i(3, 3, 28)
    a.lsrs_i(3, 3, 28)
    a.bx_lr()

    a.align4_zero()
    a.label("lit_ext2")
    a.word(EXT_GRP_ADDR)
    blob = a.finish()
    assert len(blob) <= CAVE2_MAX, (len(blob), CAVE2_MAX)
    return blob, dict(a.labels)


def _resolve_flags(full: bool, options: dict | None) -> tuple[bool, bool, bool, bool, bool, bool]:
    """1/8192 包含 1/512 与 1/1024，最高功率、界面和抗重放仍分别由用户选择。"""
    if not full:
        return False, False, False, False, False, False
    opts = common.normalize_options(DEVICE, options)
    low = opts["unlock_8192"]
    return (
        low or opts["unlock_512"],
        low or opts["unlock_1024"],
        bool(opts["ui_redesign"]),
        bool(opts["overdrive_11"]) and opts.get("overdrive_level") != "off",
        bool(opts["anti_replay"]),
        low,
    )


def _extra_patch_list(key: int, full: bool, unlock_512: bool, ui_redesign: bool,
                      unlock_1024: bool = False,
                      overdrive_11: bool = False,
                      anti_replay: bool = False,
                      unlock_8192: bool = False) -> tuple[list[tuple[int, bytes, bytes, str]], int | None]:
    """构造除 SYNC_FUNC 与即时生效 hook 之外的全部补丁项，返回 (patches, sync0_mode_addr)。"""
    if not full:
        return [], None
    use_1024 = unlock_8192 or bool(unlock_1024)
    use_512 = use_1024 or bool(unlock_512)
    use_od11 = bool(overdrive_11)
    use_ar = bool(anti_replay)
    max_pwr = _power_limit(use_512, use_1024, unlock_8192)
    ttl_addr = 0x0800D922 if use_1024 else (0x0800D936 if use_512 else 0x0800D94A)
    tag = "1/%d" % (1 << (max_pwr // 10))

    ar_cc_blob = b""
    ar_cc_lbl: dict[str, int] = {}
    ar_dig_blob = b""
    ar_dig_lbl: dict[str, int] = {}
    setch_blob = b""
    sync0_mode_addr: int | None = None
    ar_atk_ui_addr: int | None = None
    f9_ar_draw_addr: int | None = None

    if use_ar:
        speck_addr = DIG_BLOCK_BASE + 110
        ar_cc_blob, ar_cc_lbl = _build_ar_cc_block(key, speck_addr)
        ar_dig_blob, ar_dig_lbl = _build_ar_dig_block(ar_cc_lbl["ar_write_pktlen"])
        assert ar_dig_lbl["speck_enc"] == speck_addr, (hex(ar_dig_lbl["speck_enc"]), hex(speck_addr))
        setch_blob = _build_setch_block(key, ar_dig_lbl["ar_write_freq_and_cal"])
        sync0_mode_addr = ar_dig_lbl["ar_write_sync0_and_mode"]
        ar_atk_ui_addr = ar_dig_lbl["ar_main_atk_ui"]
        f9_ar_draw_addr = ar_dig_lbl["ar_f9_draw_ar"]

    cave_blob, lbl = _build_cave(
        unlock_512, ui_redesign, unlock_1024=unlock_1024, overdrive_11=use_od11,
        ar_atk_ui_addr=ar_atk_ui_addr, unlock_8192=unlock_8192,
    )
    cave2_blob, lbl2 = _build_cave2()
    cave3_blob, lbl3 = _build_cave3(f9_ar_draw_addr=f9_ar_draw_addr)

    # M / t0.1 / Multi 统一重定向（释放 0x0800D18C 代码洞且 100% 完整保留原厂 4 灯头 F8 色温表 0x0800D412）
    m_pulse_hook = (
        b"\x00\xbf"                      # 0x08006294: nop (F8=1 落入 lookup_head_pulse 统一防越界查 CT)
        + _h(0xB500)                     # 0x08006296: push {lr}
        + _t_bl(0x08006298, lbl["lookup_head_pulse"])
        + _h(0xBD00)                     # 0x0800629C: pop {pc}
    )
    assert len(m_pulse_hook) == 10

    multi_hook = (
        _h(0xB500)                       # 0x0800634E: push {lr}
        + _t_bl(0x08006350, lbl["lookup_multi_256"])
        + _h(0xBD00)                     # 0x08006354: pop {pc}
    )
    assert len(multi_hook) == 8

    t01_hook = (
        b"\x00\xbf"                      # 0x08004B00: nop (F8=1 落入 lookup_head_pulse 统一防越界查 CT)
        + _t_mov(0, 1)                   # 0x08004B02: mov r0, r1
        + _t_bl(0x08004B04, lbl["lookup_head_pulse"])
        + _t_mov(1, 0)                   # 0x08004B08: mov r1, r0
        + _t_b(0x08004B14 - (0x08004B0A + 4))
    )
    assert len(t01_hook) == 12

    flash_load_hook = (
        _h(0xB500)                       # 0x0800CD44: push {lr}
        + _t_bl(0x0800CD46, lbl["flash_load_ext"])
        + _h(0xBC08)                     # 0x0800CD4A: pop {r3}
        + _h(0x469E)                     # 0x0800CD4C: mov lr, r3 (恢复叶函数返回地址)
        + b"\x00\xbf"                    # 0x0800CD4E: nop
    )
    assert len(flash_load_hook) == 12

    gr_hook = (
        _h(0xB500)                       # 0x08006404: push {lr}
        + _t_bl(0x08006406, lbl2["gr_cycle_16"])
        + _h(0x73C1)                     # 0x0800640A: strb r1, [r0, #0x0f]
        + _h(0xBD00)                     # 0x0800640C: pop {pc}
        + b"\x00\xbf" * 3                # 0x0800640E..0x08006413: nop * 3
    )
    assert len(gr_hook) == 16

    nttl_blob = native_ttl_rx.build_cm0_nttl_gr16_single(
        NTTL_CAVE_VA, lbl2["rf_grp_match16"], NTTL_STATE_RAM, 0x2000016E
    )
    assert len(nttl_blob) <= 96, len(nttl_blob)
    rf_nttl_hook = native_ttl_rx.build_cm0_rx_hook12(0x0800B174, NTTL_CAVE_VA)

    patches: list[tuple[int, bytes, bytes, str]] = [
        (CAVE_BASE, CAVE_ORIG[:len(cave_blob)], cave_blob,
         "无损代码洞 CAVE1 0x%08X（%d/%d B，原厂 4 灯头色温表与 .data 100%% 零触碰）：4 灯头查表/F8 CT + F9 KEY + Flash + %s%s"
         % (CAVE_BASE, len(cave_blob), CAVE_MAX, tag, "/1.1-1" if use_od11 else "")),
        (CAVE2_BASE, CAVE2_ORIG[:len(cave2_blob)], cave2_blob,
         "无损代码洞 CAVE2 0x%08X（%d/%d B）：16 组 GR 按键循环 + 10 段 VA 组别映射 + 2.4G 16 组匹配"
         % (CAVE2_BASE, len(cave2_blob), CAVE2_MAX)),
        (CAVE3_BASE, CAVE3_ORIG[:len(cave3_blob)], cave3_blob,
         "无损代码洞 CAVE3 0x%08X（%d/%d B）：C.Fn F9 渲染分发 + F8 CT HV 防下溢"
         % (CAVE3_BASE, len(cave3_blob), CAVE3_MAX)),
        (0x08006294, bytes.fromhex("09d0204a02291cd00329"), m_pulse_hook,
         "M 脉宽查表重定向至 4 灯头统一查表（原厂 F8 CT + TTL %s 0x%08X%s）"
         % (tag, ttl_addr, " + 1.1/1" if use_od11 else "")),
        (0x0800634E, bytes.fromhex("0006c00d022a05d0"), multi_hook,
         "Multi 脉宽查表重定向至 TTL_101[20..100]（与原厂 4 灯头 0x0800D18A 逐字节等价）"),
        (0x08004B00, bytes.fromhex("50d0544a022862d0032860d0"), t01_hook,
         "t0.1 查表重定向至 4 灯头统一查表（支持原厂 F8 CT 防越界 + %s%s）"
         % (tag, "+1.1/1" if use_od11 else "")),
        # C.Fn F1..F8 -> F1..F9 (原厂 F8 COLOR 100% 保留，新增独立 F9 KEY)
        (0x08004604, bytes.fromhex("0720"), bytes.fromhex("0820"),
         "C.Fn 项选择 - 回绕上限 7->8（扩展 F1..F8 至 F1..F9，保留原厂 F8 COLOR）"),
        (0x08008560, bytes.fromhex("0728"), bytes.fromhex("0828"),
         "C.Fn 项选择 + 比较上限 7->8（扩展 F1..F8 至 F1..F9，新增独立 F9 KEY）"),
        (0x0800401E, bytes.fromhex("07282ed1"), _t_bl(0x0800401E, lbl3["cfn_f9_dispatch"]),
         "C.Fn 渲染分发钩子：F8 保留原厂 COLOR，F9 亮无线天线 (31,0) + 独立 settings[8] %s"
         % ("OFF/On/Ar" if use_ar else "OFF/On")),
        # Flash 持久化 (record +0x16=KEY(0/1/2), +0x17=0xA0|EXT_GRP)
        (0x0800446C, bytes.fromhex("8b70cb70"), _t_bl(0x0800446C, lbl["flash_save_ext"]),
         "Flash 保存扩展钩子：将 F9 KEY(0/1/2) 存入 +0x16，16 组 EXT_GRP(0xA0|ext) 存入 +0x17"),
        (0x0800CD44, bytes.fromhex("4b6903600378137143785371"), flash_load_hook,
         "Flash 载入扩展钩子：恢复 F9 KEY(0/1/2) 与 16 组 EXT_GRP(settings[9])，兼容出厂记录"),
        # 16 组无线支持 (A..F, 0..9)
        (0x08006404, bytes.fromhex("827d521cd2b28275052a01d901228275"), gr_hook,
         "GR 键 16 组循环钩子（A..F -> 0..9 -> A，写 EXT_GRP 1..16，legacy_grp 钳位 1..5）"),
        (0x08004C80, bytes.fromhex("0934e0b2"), _t_bl(0x08004C80, lbl2["grp_disp_16"]),
         "10 段 VA 组别显示映射钩子（原生查表 0x0800D03C 显示 A..F 与 0..9）"),
        (0x0800B174, bytes.fromhex("50281e7803d0334609339842"), rf_nttl_hook,
         "2.4G RX 0xA9 统一 16 组 + 多品牌 Native TTL (0xE0..0xE5) 入口钩子"),
        (NTTL_CAVE_VA, (native_ttl_rx.CM0_DELAY_US_ORIG48 * 2)[:len(nttl_blob)], nttl_blob,
         "多品牌 Native TTL RX 引擎 @0x%08X (%d/96 B, 复用 delay_us 副本洞)" % (NTTL_CAVE_VA, len(nttl_blob))),
        # 固件版本号 U - 1 . 6 -> U - 9 . 1
        (0x08009334, bytes.fromhex("0120"), bytes.fromhex("0920"),
         "版本显示主版本号 '1' -> '9'（U - 9 . 1）"),
        (0x0800933C, bytes.fromhex("0620"), bytes.fromhex("0120"),
         "版本显示次版本号 '6' -> '1'（U - 9 . 1）"),
    ]
    patches.extend(native_ttl_rx.cm0_dup_redirect_patches(HELPER_DELAY, NTTL_DELAY_CALLERS))

    if use_ar:
        arm1a_hook = _t_bl(0x0800B308, ar_cc_lbl["ar_arm_1a"]) + b"\x00\xbf" * 3
        rx1a_hook = (
            _t_bl(0x0800A970, ar_cc_lbl["ar_check_1a_ok"])
            + bytes.fromhex("0ad004213046")
            + _t_bl(0x0800A97A, ar_cc_lbl["ar_rx_packet"])
        )
        pktlen_a = _t_bl(0x0800A99C, ar_cc_lbl["ar_write_pktlen"]) + b"\x00\xbf" * 2
        pktlen_c = _t_bl(0x0800C6BC, ar_cc_lbl["ar_write_pktlen"]) + b"\x00\xbf" * 2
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
            (0x0800B308, bytes.fromhex("21700121062001f0c8fb"), arm1a_hook,
             "Site B 0x1A 预备态钩子：F9==2(Ar) 禁止置 0x1A 与 PKTLEN=1 盲闪通道"),
            (0x0800A970, bytes.fromhex("28781a280ad004213b4802f045f8"), rx1a_hook,
             "RF_RX_TASK 钩子：F9==2(Ar) 封堵 0x1A 盲闪绕过并路由全部收包至 12B SPECK 验签引擎"),
            (0x0800A99C, bytes.fromhex("0421062002f07ff8"), pktlen_a,
             "Site A 后置 PKTLEN 恢复钩子：F9==2 保持 PKTLEN=12，其余 4"),
            (0x0800C6BC, bytes.fromhex("0421062000f0eff9"), pktlen_c,
             "Site C 超时 PKTLEN 恢复钩子：F9==2 保持 PKTLEN=12，其余 4"),
        ])

    if use_512 or use_od11:
        mdisp_hook = (
            _t_bl(0x080050DC, lbl["m_disp_dec"])
            + _t_cmp_imm(7, 0)
            + _h(0xD000 | (((0x08005180 - (0x080050E2 + 4)) // 2) & 0xFF))
            + _t_b(0x0800511C - (0x080050E4 + 4))
        )
        if use_1024 or use_od11:
            patches.append((
                0x0800507E, bytes.fromhex("1621032007f013fe"), b"\x00\xbf" * 4,
                "NOP 原先固定点亮 '1/'(22,3) 移入 m_disp_dec（0.0~0.9 与 1.1 熄灭 '1/'，其余点亮）",
            ))
        patches.append((
            0x080050DC, bytes.fromhex("10d0012812d0022814d0"), mdisp_hook,
            "M 功率段码分母解码钩子（支持 %s%s）"
            % (f"{tag}..1/2",
               " + 1.1 满放" if use_od11 else ""),
        ))
        rf_hook = (
            _t_bl(0x0800B406, lbl["rf_clamp"])
            + _t_b(0x0800B482 - (0x0800B40A + 4))
            + b"\x00\xbf" * 5
        )
        patches.append((
            0x0800B406, bytes.fromhex("502a82553ad9ff2a38d05021815535e0"), rf_hook,
            "RF 功率钳位钩子：0xBC(M) 放行至 0x%02X(%s)%s，0xBD(Multi) 保持 0x50，0xFF 不变"
            % (max_pwr, tag, "+0xFE->1.1/1" if use_od11 else ""),
        ))

    if use_od11:
        dec_od11_hook = (
            _t_bl(0x0800465A, lbl["m_key_dec_od11"])
            + _t_b(0x0800468A - (0x0800465E + 4))
            + b"\x00\xbf" * 3
        )
        inc_od11_hook = (
            _t_bl(0x080085B0, lbl["m_key_inc_od11"])
            + _t_b(0x080085FE - (0x080085B4 + 4))
            + b"\x00\xbf" * 3
        )
        patches.extend([
            (0x0800465A, bytes.fromhex("585c502814d2401c585411e0"), dec_od11_hook,
             "- 键 M 模式支持独立 1.1/1 -> 1/1 -> 1/2+0.9 阶梯（清 OD11_FLAG，保持 r2=0）"),
            (0x080085B0, bytes.fromhex("c15c002923d0491ec15420e0"), inc_od11_hook,
             "+ 键 M 模式支持 1/2+0.9 -> 1/1 -> 1.1/1 独立顶档阶梯（绝不跳过 1/1，保持 r2=0）"),
            (0x0800B16C, bytes.fromhex("7c150000"), struct.pack("<I", 9000),
             "提升 muldiv (0x0800B134) 电容电压补偿上限 5500->9000µs（防 1.1/1 补偿被倒回 5500µs）"),
        ])

    if use_512:
        hss_hook = (
            _h(0xB500)
            + _t_bl(0x080061FA, lbl["hss_clamp"])
            + _t_b(0x0800621E - (0x080061FE + 4))
        )
        if not use_od11:
            patches.append((
                0x0800465C, bytes.fromhex("5028"), _h(0x2800 | max_pwr),
                "- 键 M 模式功率下限 0x50(1/256)->0x%02X(%s)（Multi 保持 0x50）" % (max_pwr, tag),
            ))
        patches.extend([
            (0x0800ACB6, bytes.fromhex("502b"), _h(0x2B00 | max_pwr),
             "Flash 载入校验放行 M 模式 0x00..0x%02X（%s 掉电保存）" % (max_pwr, tag)),
            (0x08006274, bytes.fromhex("5021"), _h(0x2100 | max_pwr),
             "M 脉宽查表索引基准 0x50->0x%02X(%s)" % (max_pwr, tag)),
            (0x08004AE6, bytes.fromhex("5021"), _h(0x2100 | max_pwr),
             "t0.1 闪光时长索引基准 0x50->0x%02X(%s)" % (max_pwr, tag)),
            (0x08005088, bytes.fromhex("50265028"), _h(0x2600 | max_pwr) + _h(0x2800 | max_pwr),
             "M 功率段码显示上限 0x50->0x%02X(%s)" % (max_pwr, tag)),
            (0x080061F8, bytes.fromhex("1649154809785022"), hss_hook,
             "HSS 查表越界防护入口（Head4 钳位 <=0x32，其余 <=0x50）"),
            (0x0800623A, bytes.fromhex("7047"), bytes.fromhex("00bd"),
             "HSS 查表越界防护收尾：bx lr -> pop {pc}"),
            (0x08008224, bytes.fromhex("185c085c"), _t_bl(0x08008224, lbl["thermal_clamp"]),
             "热累计查表越界防护：val>0x50 钳位至 0x50（防越出 81 字节表 0x0800E1FA）"),
            (0x08005C7E, bytes.fromhex("5021081a"), _t_bl(0x08005C7E, lbl3["ct_idx_clamp"]),
             "F8 稳定色温 HV 电压查表防下溢：pwr>0x50 钳位至 CT[0] 原版安全电压"),
        ])

    if ui_redesign:
        patches.append((
            0x08009480, bytes.fromhex("03f014fc"), _t_bl(0x08009480, lbl["ui_key_indicator"]),
            "display_task 尾部钩子：主屏全模式按 F9 KEY/Ar(1/2) 常亮 C.Fn(0,1)，抗重放拦截显示 AtK",
        ))

    return patches, sync0_mode_addr


# ---------------------------------------------------------------- apply
def apply(data: bytes, key: int, full: bool = True,
          options: dict | None = None) -> tuple[bytes, list[dict]]:
    """按所选的密钥、抗重放、功率范围和段码屏选项生成 AD200 Pro 补丁。"""
    key = common.validate_key(key)
    unlock_512, unlock_1024, ui_redesign, overdrive_11, anti_replay, unlock_8192 = _resolve_flags(full, options)

    if len(data) != ORIGINAL_SIZE:
        raise ValueError("原厂固件长度应为 %d 字节，实际 %d（固件版本不对？）"
                         % (ORIGINAL_SIZE, len(data)))
    got_sha = hashlib.sha256(data).hexdigest()
    if got_sha != DEVICE["sha256"]:
        raise ValueError("原厂固件 sha256 不匹配，拒绝打补丁\n  期望 %s\n  实际 %s"
                         % (DEVICE["sha256"], got_sha))

    extra_patches, sync0_mode_addr = _extra_patch_list(
        key, full, unlock_512, ui_redesign,
        unlock_1024=unlock_1024, overdrive_11=overdrive_11, anti_replay=anti_replay,
        unlock_8192=unlock_8192,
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

    for addr, want, patched_bytes in ((HOOK_ITEM_GATE, HOOK_ORIG, HOOK_PATCH),
                                      (HOOK_ITEM_GATE2, HOOK_ORIG2, HOOK_PATCH)):
        hoff = _off(addr)
        got = bytes(out[hoff:hoff + len(want)])
        if got != want:
            raise ValueError("即时生效补丁点 0x%08X 原始字节不符（固件版本不对？）\n"
                             "  期望 %s\n  实际 %s"
                             % (addr, _hex(want), _hex(got)))
        out[hoff:hoff + len(patched_bytes)] = patched_bytes

    for addr, want, patched_bytes, _desc in extra_patches:
        hoff = _off(addr)
        got = bytes(out[hoff:hoff + len(want)])
        if got != want:
            raise ValueError("扩展补丁点 0x%08X 原始字节不符（固件版本不对？）\n"
                             "  期望 %s\n  实际 %s"
                             % (addr, _hex(want), _hex(got)))
        assert len(patched_bytes) == len(want)
        out[hoff:hoff + len(patched_bytes)] = patched_bytes

    log = [
        {"addr": SYNC_FUNC, "offset": off,
         "before": _hex(before[:0x2C]),
         "after": _hex(blob[:0x2C]),
         "desc": ("整段改写同步字函数 44B：独立 C.Fn F9 KEY 开关 RAM[0x%08X] in {1,2} -> SYNC=KEY^ID，"
                  "0 -> 50024/(ID+1)；同步配置 PKTCTRL0(WHITE_DATA)/PKTLEN(12/4)/频偏切频"
                  if anti_replay else
                  "整段改写同步字函数 44B：独立 C.Fn F9 KEY 开关 RAM[0x%08X]==1 -> SYNC=KEY^ID，"
                  "==0 -> 50024/(ID+1)；只写 SYNC1/0（无 SCAL、无延时）")
                 % KEY_FLAG_ADDR},
        {"addr": LITERAL_KEY_ADDR, "offset": off + 0x2C,
         "before": _hex(before[0x2C:0x30]),
         "after": _hex(blob[0x2C:0x30]),
         "desc": "字面量池：私有密钥 0x%04X（小端）" % key},
        {"addr": LITERAL_FLAG_ADDR, "offset": off + 0x30,
         "before": _hex(before[0x30:0x34]),
         "after": _hex(blob[0x30:0x34]),
         "desc": "字面量池：独立 F9 KEY 开关地址 0x%08X（settings[8]）" % KEY_FLAG_ADDR},
        {"addr": LITERAL_ORIG_ADDR, "offset": off + 0x34,
         "before": _hex(before[0x34:0x38]),
         "after": _hex(blob[0x34:0x38]),
         "desc": "字面量池：50024（与原厂同址同值，普通模式公式用）"},
        {"addr": HOOK_ITEM_GATE, "offset": _off(HOOK_ITEM_GATE),
         "before": _hex(HOOK_ORIG), "after": _hex(HOOK_PATCH),
         "desc": "C.Fn dec 处理函数：bne->blo，item>=6（ID/F8/F9）改值后立即重设同步字"},
        {"addr": HOOK_ITEM_GATE2, "offset": _off(HOOK_ITEM_GATE2),
         "before": _hex(HOOK_ORIG2), "after": _hex(HOOK_PATCH),
         "desc": "C.Fn inc 处理函数：bne->blo，item>=6（ID/F8/F9）改值后立即重设同步字"},
    ]
    for addr, want, patched_bytes, desc in extra_patches:
        log.append({
            "addr": addr,
            "offset": _off(addr),
            "before": _hex(want) if len(want) <= 16 else _hex(want[:8]) + " …(%d B)" % len(want),
            "after": _hex(patched_bytes) if len(patched_bytes) <= 16 else _hex(patched_bytes[:8]) + " …(%d B)" % len(patched_bytes),
            "desc": desc,
        })
    patched = bytes(out)
    norm_od = common.normalize_options(DEVICE, options) if full else {}
    if full and overdrive_11 and norm_od.get("overdrive_level") == "1.3":
        buf_od = bytearray(patched)
        for desc in ext_8192.apply_ad200_od13(buf_od):
            log.append({"addr": 0x0800B16C, "offset": _off(0x0800B16C),
                        "before": "1.1/1", "after": "1.3/1", "desc": desc})
        patched = bytes(buf_od)
    return patched, log


# ---------------------------------------------------------------- Unicorn 调用级 harness
def _uc_run_sync_fn(image: bytes, ident: int, flag: int, ch: int = 0) -> dict:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_HOOK_CODE, UC_PROT_ALL, UcError
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR,
                                   UC_ARM_REG_PC)

    FLASH_BASE, FLASH_SIZE = 0x08000000, 0x20000
    RAM_BASE, RAM_SIZE = 0x20000000, 0x4000
    STACK_TOP = RAM_BASE + 0x1800
    SENTINEL = RAM_BASE + 0x0400

    uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
    uc.mem_map(FLASH_BASE, FLASH_SIZE, UC_PROT_ALL)
    uc.mem_map(RAM_BASE, RAM_SIZE, UC_PROT_ALL)
    uc.mem_write(BASE, image)
    uc.mem_write(KEY_FLAG_ADDR, bytes([flag & 0xFF]))
    uc.mem_write(CUR_CH_ADDR, bytes([ch & 0x1F]))
    uc.mem_write(SENTINEL, bytes.fromhex("fee7"))
    for addr in (HELPER_REG_WRITE, HELPER_STROBE, HELPER_DELAY):
        uc.mem_write(addr, bytes.fromhex("7047"))

    calls: list[tuple] = []
    state = {"error": None, "insn": 0, "returned": False}

    def hook_code(_uc, address, _size, _user):
        state["insn"] += 1
        if address == SENTINEL:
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
    uc.reg_write(UC_ARM_REG_SP, STACK_TOP)
    uc.reg_write(UC_ARM_REG_LR, SENTINEL | 1)
    uc.reg_write(UC_ARM_REG_R0, ident & 0xFF)
    uc.reg_write(UC_ARM_REG_R1, 0x1234)
    uc.reg_write(UC_ARM_REG_R2, 0x5678)
    uc.reg_write(UC_ARM_REG_R3, 0x9ABC)

    try:
        uc.emu_start(SYNC_FUNC | 1, 0, 0, 20000)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X, lr=0x%08X, sp=0x%08X)" % (
            exc, uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_LR),
            uc.reg_read(UC_ARM_REG_SP))
    if state["error"] is None and not state["returned"]:
        state["error"] = ("未在 20000 条指令内返回（执行 %d 条，pc=0x%08X），疑似跑飞"
                          % (state["insn"], uc.reg_read(UC_ARM_REG_PC)))
    return {"calls": calls, "error": state["error"], "insn": state["insn"]}


def _format_calls(calls) -> str:
    parts = []
    for kind, a, b in calls:
        if kind == "wreg":
            parts.append("WriteReg(%d,0x%02X)" % (a, b))
        elif kind == "cmd":
            parts.append("WriteCmd(0x%02X)" % a)
        else:
            parts.append("delay(%d)" % a)
    return " -> ".join(parts)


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


def _check_patched(image: bytes, key: int, ident: int, flag: int,
                   anti_replay: bool = False, ch: int = 0) -> tuple[bool, str]:
    res = _uc_run_sync_fn(image, ident, flag, ch=ch)
    if res["error"]:
        return False, "ID=%d flag=%d 补丁版 Unicorn 执行失败: %s" % (ident, flag, res["error"])
    calls = res["calls"]
    key_mode = (flag in (KEY_FLAG_ON_VALUE, KEY_FLAG_AR_VALUE)) if anti_replay else bool(flag)
    expect = common.private_sync(key, ident) if key_mode else ID_NUMERATOR // (ident + 1)
    hi, lo = expect >> 8, expect & 0xFF
    want = _expected_calls(expect, image=image, key=key, flag=flag, ch=ch, anti_replay=anti_replay)
    ok = calls == want
    mode = "抗重放(F9=Ar)" if (anti_replay and flag == KEY_FLAG_AR_VALUE) else ("密钥模式(F9=ON)" if key_mode else "原厂公式(F9=OFF)")
    msg = ("ID=%-2d flag=%d %s: sync=0x%04X -> SYNC1=0x%02X SYNC0=0x%02X | %s"
           % (ident, flag, mode, expect, hi, lo, _format_calls(calls)))
    if not ok:
        msg += "  期望调用序列 %s" % _format_calls(want)
    if key_mode:
        ok = ok and expect != (ID_NUMERATOR // (ident + 1))
    return ok, msg


def _check_original(image: bytes, ident: int) -> tuple[bool, str]:
    res = _uc_run_sync_fn(image, ident, 0)
    if res["error"]:
        return False, "ID=%d 原厂自证 Unicorn 执行失败: %s" % (ident, res["error"])
    calls = res["calls"]
    expect = ID_NUMERATOR // (ident + 1)
    want = [("wreg", 4, expect >> 8), ("wreg", 5, expect & 0xFF),
            ("delay", 20, None), ("cmd", 0x33, None), ("delay", 1000, None)]
    ok = calls == want
    msg = ("ID=%-2d 原厂(自证): sync=0x%04X -> SYNC1=0x%02X SYNC0=0x%02X | %s"
           % (ident, expect, expect >> 8, expect & 0xFF, _format_calls(calls)))
    if not ok:
        msg += "  期望调用序列 %s" % _format_calls(want)
    return ok, msg


# ---------------------------------------------------------------- C.Fn 值修改 harness
def _uc_run_cfn_handler(image: bytes, handler: int, item: int, value: int,
                        ident: int, edit: int = 1, ch: int = 0) -> dict:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_HOOK_CODE, UC_PROT_ALL, UcError
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR,
                                   UC_ARM_REG_PC)

    FLASH_BASE, FLASH_SIZE = 0x08000000, 0x20000
    RAM_BASE, RAM_SIZE = 0x20000000, 0x4000
    STACK_TOP = RAM_BASE + 0x1800
    SENTINEL = RAM_BASE + 0x0400

    uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
    uc.mem_map(FLASH_BASE, FLASH_SIZE, UC_PROT_ALL)
    uc.mem_map(RAM_BASE, RAM_SIZE, UC_PROT_ALL)
    uc.mem_write(BASE, image)
    uc.mem_write(UI_CFN_OPEN, b"\x01")
    uc.mem_write(UI_EDIT, bytes([edit & 0xFF]))
    uc.mem_write(UI_ITEM, bytes([item & 0xFF]))
    uc.mem_write(CUR_CH_ADDR, bytes([ch & 0x1F]))
    uc.mem_write(SETTINGS_BASE, bytes(12))
    uc.mem_write(SETTINGS_BASE + 6, bytes([ident & 0xFF]))
    uc.mem_write(SETTINGS_BASE + (item & 0xFF), bytes([value & 0xFF]))
    uc.mem_write(SENTINEL, bytes.fromhex("fee7"))
    for addr in STUB_HELPERS + (HELPER_REG_WRITE, HELPER_STROBE, HELPER_DELAY):
        uc.mem_write(addr, bytes.fromhex("7047"))

    calls: list[tuple] = []
    stubs = set(STUB_HELPERS)
    state = {"error": None, "returned": False}

    def hook_code(_uc, address, _size, _user):
        if address == SENTINEL:
            state["returned"] = True
            _uc.emu_stop()
            return
        if address == HELPER_REG_WRITE:
            calls.append(("wreg", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))
        elif address == HELPER_STROBE:
            calls.append(("cmd", _uc.reg_read(UC_ARM_REG_R0), None))
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))
        elif address == HELPER_DELAY:
            calls.append(("delay", _uc.reg_read(UC_ARM_REG_R0), None))
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))
        elif address in stubs:
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook_code)
    uc.reg_write(UC_ARM_REG_SP, STACK_TOP)
    uc.reg_write(UC_ARM_REG_LR, SENTINEL | 1)
    for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3):
        uc.reg_write(reg, 0)

    try:
        uc.emu_start(handler | 1, 0, 0, 30000)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X, lr=0x%08X)" % (
            exc, uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_LR))
    if state["error"] is None and not state["returned"]:
        state["error"] = "处理函数未在 30000 条指令内返回（pc=0x%08X）" % uc.reg_read(UC_ARM_REG_PC)
    try:
        settings = bytes(uc.mem_read(SETTINGS_BASE, 10))
        new_item = uc.mem_read(UI_ITEM, 1)[0]
    except Exception:  # noqa: BLE001
        settings = b""
        new_item = -1
    return {"settings": settings, "item": new_item, "calls": calls, "error": state["error"]}


def _expected_sync(flag: int, ident: int, key: int) -> tuple[int, int]:
    sync = common.private_sync(key, ident) if flag else ID_NUMERATOR // (ident + 1)
    return sync >> 8, sync & 0xFF


def _check_cfn_toggle(image: bytes, key: int, handler: int, item: int, value: int,
                      ident: int, label: str, want_newv: int | None = None,
                      anti_replay: bool = False) -> tuple[bool, str]:
    res = _uc_run_cfn_handler(image, handler, item, value, ident)
    if res["error"]:
        return False, "%s 执行失败: %s" % (label, res["error"])
    newv = res["settings"][item] if len(res["settings"]) > item else -1
    key_mode = (newv in (KEY_FLAG_ON_VALUE, KEY_FLAG_AR_VALUE)) if anti_replay else bool(newv)
    sync = common.private_sync(key, ident) if key_mode else ID_NUMERATOR // (ident + 1)
    want = _expected_calls(sync, image=image, key=key, flag=newv, ch=0, anti_replay=anti_replay)
    exp_v = (1 if value == 0 else 0) if want_newv is None else want_newv
    ok = (newv == exp_v) and res["calls"] == want
    msg = ("%s: settings[%d] %d -> %d，立即写 CC2500 (%d 步)"
           % (label, item, value, newv, len(res["calls"])))
    if not ok:
        msg += " 实际=%s 期望=%s(val=%d)" % (_format_calls(res["calls"]), _format_calls(want), exp_v)
    return ok, msg


def _unpatch_all(patched: bytes, key: int = 0x6B21, full: bool = True,
                 options: dict | None = None) -> bytes:
    """把补丁镜像逐字节还原成原厂镜像（用于静态差异及原厂 harness 自证）。"""
    unlock_512, unlock_1024, ui_redesign, overdrive_11, anti_replay, unlock_8192 = _resolve_flags(full, options)
    buf = bytearray(patched)
    buf[_off(SYNC_FUNC):_off(SYNC_FUNC) + SYNC_FUNC_SIZE] = ORIGINAL_FUNC
    buf[_off(HOOK_ITEM_GATE):_off(HOOK_ITEM_GATE) + len(HOOK_ORIG)] = HOOK_ORIG
    buf[_off(HOOK_ITEM_GATE2):_off(HOOK_ITEM_GATE2) + len(HOOK_ORIG2)] = HOOK_ORIG2
    extra_patches, _s0 = _extra_patch_list(
        key, full, unlock_512, ui_redesign,
        unlock_1024=unlock_1024, overdrive_11=overdrive_11, anti_replay=anti_replay,
        unlock_8192=unlock_8192,
    )
    for addr, want, _pat, _desc in extra_patches:
        buf[_off(addr):_off(addr) + len(want)] = want
    return bytes(buf)


def _uc_call_ex(image: bytes, addr: int, pre_ram: dict[int, bytes] | None = None,
                regs: dict[int, int] | None = None,
                max_insns: int = 30000,
                patch_flash: dict[int, bytes] | None = None,
                stub_cc: bool = False) -> tuple[dict, str | None]:
    """通用 Unicorn 调用级 harness：支持预置 RAM/寄存器/桩函数，返回寄存器/calls/Uc 实例。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_HOOK_CODE, UC_PROT_ALL, UcError
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5,
                                   UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_SP,
                                   UC_ARM_REG_LR, UC_ARM_REG_PC)

    reg_map = {
        0: UC_ARM_REG_R0, 1: UC_ARM_REG_R1, 2: UC_ARM_REG_R2, 3: UC_ARM_REG_R3,
        4: UC_ARM_REG_R4, 5: UC_ARM_REG_R5, 6: UC_ARM_REG_R6, 7: UC_ARM_REG_R7,
    }
    uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
    uc.mem_map(0x08000000, 0x20000, UC_PROT_ALL)
    uc.mem_map(0x20000000, 0x4000, UC_PROT_ALL)
    uc.mem_write(BASE, image)
    if stub_cc:
        for a in (HELPER_REG_WRITE, HELPER_STROBE, HELPER_DELAY):
            uc.mem_write(a, bytes.fromhex("7047"))
    if patch_flash:
        for a, b in patch_flash.items():
            uc.mem_write(a, b)
    if pre_ram:
        for a, b in pre_ram.items():
            uc.mem_write(a, b)
    ret_sent = 0x20000500
    uc.mem_write(ret_sent, bytes.fromhex("fee7"))
    calls: list[tuple] = []
    state = {"error": None, "returned": False}

    def hook(_uc, address, _size, _user):
        if address == ret_sent:
            state["returned"] = True
            _uc.emu_stop()
            return
        if stub_cc:
            if address == HELPER_REG_WRITE:
                calls.append(("wreg", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
            elif address == HELPER_STROBE:
                calls.append(("cmd", _uc.reg_read(UC_ARM_REG_R0), None))
            elif address == HELPER_DELAY:
                calls.append(("delay", _uc.reg_read(UC_ARM_REG_R0), None))

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM_REG_SP, 0x20001800)
    uc.reg_write(UC_ARM_REG_LR, ret_sent | 1)
    if regs:
        for k, v in regs.items():
            uc.reg_write(reg_map[k], v)
    try:
        uc.emu_start(addr | 1, 0, 0, max_insns)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X)" % (exc, uc.reg_read(UC_ARM_REG_PC))
    if state["error"] is None and not state["returned"]:
        state["error"] = "未在 %d 条指令内返回（pc=0x%08X）" % (max_insns, uc.reg_read(UC_ARM_REG_PC))
    return {"r0": uc.reg_read(UC_ARM_REG_R0), "r1": uc.reg_read(UC_ARM_REG_R1),
            "uc": uc, "calls": calls}, state["error"]


def _uc_call(image: bytes, addr: int, pre_ram: dict[int, bytes] | None = None,
             args=()) -> tuple[int, str | None]:
    regs = {i: v for i, v in enumerate(args)}
    out, err = _uc_call_ex(image, addr, pre_ram, regs)
    return out["r0"], err


def _uc_level_lookup(image: bytes, color_flag: int = 0, pwr: int = 0x28,
                     h1: int = 0, h2: int = 0, od11: int = 0,
                     key_flag: int = 1, grp: int = 0, mode: int = 0x01) -> int:
    pre = {
        SETTINGS_BASE: bytes(7) + bytes([color_flag & 0xFF, key_flag & 0xFF]),
        0x20000166: bytes([grp & 0xFF]),
        0x20000184: bytes([pwr & 0xFF] * 6),
        0x2000015D: bytes([mode & 0xFF]),
        0x200001D0: bytes([h1 & 0xFF, 0, h2 & 0xFF]),
        OD11_FLAG_ADDR: bytes([od11 & 1]),
    }
    r0, err = _uc_call(image, 0x0800626C, pre)
    return r0 if err is None else -1


def _uc_ui_key80(image: bytes) -> tuple[int, int]:
    out, err = _uc_call_ex(image, 0x0800BC34, {
        SETTINGS_BASE + 7: b"\x01",
        SETTINGS_BASE + 8: b"\x01",
        UI_BASE: bytes(0x30),
    })
    if err is not None:
        return -1, -1
    return out["uc"].mem_read(SETTINGS_BASE + 7, 1)[0], out["uc"].mem_read(SETTINGS_BASE + 8, 1)[0]


def _seg_is_lit(lcd_buf: bytes, seg: int, com: int) -> bool:
    """检查 16B HT1621B 缓冲中 (seg, com) 对应玻璃段是否点亮。"""
    bit = (0x80 >> com) >> ((seg & 1) << 2)
    return bool(lcd_buf[seg >> 1] & bit)


def verify(patched: bytes, key: int, full: bool = True,
           options: dict | None = None) -> list[tuple[bool, str]]:
    """离线验证 AD200 Pro 补丁：静态字节 + 色温表/.data保护 + Unicorn 全量功能/F8恢复/F9(OFF/On/Ar)/抗重放/16组/版本/越界/段码测试。"""
    key = common.validate_key(key)
    if len(patched) != ORIGINAL_SIZE:
        return [(False, "固件长度 %d 字节（应为 %d，原位补丁）" % (len(patched), ORIGINAL_SIZE))]
    if not full:
        eff_full = False
        unlock_512, unlock_1024, ui_redesign, overdrive_11, anti_replay, unlock_8192 = False, False, False, False, False, False
    elif options is not None:
        eff_full = True
        unlock_512, unlock_1024, ui_redesign, overdrive_11, anti_replay, unlock_8192 = _resolve_flags(True, options)
    else:
        eff_full = (bytes(patched[_off(0x08004604):_off(0x08004604) + 2]) == bytes.fromhex("0820"))
        if eff_full:
            b_ae6 = bytes(patched[_off(0x08004AE6):_off(0x08004AE6) + 2])
            unlock_8192 = (b_ae6 == bytes.fromhex("8221"))
            unlock_1024 = True if unlock_8192 else (b_ae6 == bytes.fromhex("6421"))
            unlock_512 = True if unlock_1024 else (b_ae6 == bytes.fromhex("5a21"))
            ui_redesign = (bytes(patched[_off(0x08009480):_off(0x08009480) + 4]) != bytes.fromhex("03f014fc"))
            overdrive_11 = struct.unpack_from("<I", patched, _off(0x0800B16C))[0] in (9000, 12500)
            anti_replay = (patched[_off(CFN_MAX_TABLE_ADDR + FLAG_IDX)] == KEY_FLAG_AR_VALUE)
        else:
            unlock_512, unlock_1024, ui_redesign, overdrive_11, anti_replay, unlock_8192 = False, False, False, False, False, False
    if eff_full:
        is_od13, patched_chk, od13_res = ext_8192.check_and_revert_ad200_od13(patched)
        if options is not None:
            want_od13 = overdrive_11 and common.normalize_options(DEVICE, options)["overdrive_level"] == "1.3"
            if is_od13 != want_od13:
                return [(False, "最高功率档与选项不一致")]
        if is_od13:
            if not all(ok for ok, _ in od13_res):
                return od13_res
            base_opts = {
                "unlock_512": unlock_512,
                "unlock_1024": unlock_1024,
                "unlock_8192": unlock_8192,
                "ui_redesign": ui_redesign,
                "overdrive_11": True,
                "anti_replay": anti_replay,
                "overdrive_level": "1.1",
            }
            results = verify(patched_chk, key, full=True, options=base_opts) + od13_res
            if unlock_8192 and all(ok for ok, _ in results):
                results.extend(ext_8192.verify_ad200_8192(patched, overdrive_11=True))
            return results
    use_1024 = unlock_1024
    use_512 = use_1024 or unlock_512
    use_od11 = overdrive_11
    max_pwr = _power_limit(use_512, use_1024, unlock_8192)
    min_us = {0x50: 65, 0x5A: 52, 0x64: 42, 0x82: 22}[max_pwr]
    eff_opts = {
        "unlock_512": unlock_512,
        "unlock_1024": unlock_1024,
        "unlock_8192": unlock_8192,
        "ui_redesign": ui_redesign,
        "overdrive_11": overdrive_11,
        "anti_replay": anti_replay,
    }
    results: list[tuple[bool, str]] = []

    # 1) 长度不变
    results.append((len(patched) == ORIGINAL_SIZE,
                    "固件长度 %d 字节（应为 %d，原位补丁）" % (len(patched), ORIGINAL_SIZE)))

    off = _off(SYNC_FUNC)

    # 2) 补丁区 56 字节与期望完全一致
    extra_patches, sync0_mode_addr = _extra_patch_list(
        key, eff_full, unlock_512, ui_redesign,
        unlock_1024=unlock_1024, overdrive_11=overdrive_11, anti_replay=anti_replay,
        unlock_8192=unlock_8192,
    )
    blob = build_sync_function(key, anti_replay=anti_replay, sync0_mode_addr=sync0_mode_addr)
    got = patched[off:off + SYNC_FUNC_SIZE]
    results.append((got == blob,
                    "0x%08X..0x%08X 补丁区 %d 字节与期望函数体完全一致"
                    % (SYNC_FUNC, SYNC_FUNC_END - 1, SYNC_FUNC_SIZE) if got == blob else
                    "补丁区字节与期望不符\n  期望 %s\n  实际 %s"
                    % (blob.hex(" "), got.hex(" "))))

    # 3) 不越过下一函数
    results.append((SYNC_FUNC + len(blob) == SYNC_FUNC_END,
                    "函数体结束于 0x%08X == 下一函数起点 0x%08X（不越界）"
                    % (SYNC_FUNC + len(blob), SYNC_FUNC_END)))

    # 4) 字面量落位
    lits = struct.unpack("<III", got[0x2C:0x38])
    lit_ok = (lits[0] == key and lits[1] == KEY_FLAG_ADDR and lits[2] == ID_NUMERATOR)
    results.append((lit_ok,
                    "字面量: KEY=0x%04X @0x%08X, FLAG=0x%08X(F9) @0x%08X, 50024 @0x%08X"
                    % (lits[0], SYNC_FUNC + 0x2C, lits[1], SYNC_FUNC + 0x30,
                       SYNC_FUNC + 0x34)))

    # 5) 即时生效 hook + 扩展补丁静态字节
    allowed = set(range(off, off + SYNC_FUNC_SIZE))
    for addr, want, pat in ((HOOK_ITEM_GATE, HOOK_ORIG, HOOK_PATCH),
                            (HOOK_ITEM_GATE2, HOOK_ORIG2, HOOK_PATCH)):
        hoff = _off(addr)
        got_h = bytes(patched[hoff:hoff + len(pat)])
        results.append((got_h == pat,
                        "即时生效 hook 0x%08X = %s（期望 %s：bne->blo，item>=6 才重设）"
                        % (addr, _hex(got_h), _hex(pat))))
        allowed |= set(range(hoff, hoff + len(pat)))

    ext_ok = True
    ext_bad = []
    for addr, _want, patched_bytes, desc in extra_patches:
        hoff = _off(addr)
        if bytes(patched[hoff:hoff + len(patched_bytes)]) != patched_bytes:
            ext_ok = False
            ext_bad.append("0x%08X(%s)" % (addr, desc))
        allowed |= set(range(hoff, hoff + len(patched_bytes)))
    if extra_patches:
        results.append((ext_ok,
                        "扩展补丁共 %d 处全部匹配（unlock_1024=%s, unlock_512=%s, overdrive_11=%s, ui_redesign=%s, anti_replay=%s）"
                        % (len(extra_patches), unlock_1024, unlock_512, use_od11, ui_redesign, anti_replay)
                        if ext_ok else "扩展补丁不符: %s" % ", ".join(ext_bad)))

    # 5b) 绝不触碰原厂 4 灯头色温表 0x0800D412..0x0800D921 与 .data 初值区 0x0800E404..0x0800E52B
    ct_lo, ct_hi = _off(0x0800D412), _off(0x0800D922)
    data_lo, data_hi = _off(0x0800E404), _off(0x0800E52C)
    ct_touched = any(ct_lo <= i < ct_hi for i in allowed)
    data_touched = any(data_lo <= i < data_hi for i in allowed)
    results.append((not ct_touched and not data_touched,
                    "原厂 4 灯头色温表 0x0800D412..0x0800D921 与 .data 0x0800E404..0x0800E52B 保持零改动（安全）"))

    # 6) 与原厂差异只落在补丁区
    orig = _unpatch_all(patched, key=key, full=eff_full, options=eff_opts)
    results.append((hashlib.sha256(orig).hexdigest() == DEVICE["sha256"], "还原全部补丁后匹配原版 SHA-256"))
    diffs = [i for i in range(len(patched)) if patched[i] != orig[i]]
    outside = [i for i in diffs if i not in allowed]
    results.append((not outside,
                    "与原厂差异 %d 字节，全部落在补丁区（区外 %d 处）"
                    % (len(diffs), len(outside))))
    if not all(ok for ok, _ in results):
        return results
    if unlock_8192:
        results.extend(ext_8192.verify_ad200_8192(patched, overdrive_11=overdrive_11))

    # 7) Unicorn 调用级功能测试
    try:
        import unicorn  # noqa: F401
        has_uc = True
    except Exception:  # noqa: BLE001
        has_uc = False
    if not has_uc:
        results.append((True, "警告: unicorn 不可用，跳过 Unicorn 调用级测试（静态检查已通过）"))
        return results

    results.append((True, "Unicorn 调用级测试（unlock_1024=%s, unlock_512=%s, overdrive_11=%s, ui_redesign=%s, anti_replay=%s）"
                    % (unlock_1024, unlock_512, use_od11, ui_redesign, anti_replay)))

    # 7a) 密钥模式 / 抗重放模式 / 普通模式同步字 (独立 F9 KEY @ 0x20000420)
    on_syncs: dict[int, int] = {}
    sync_flags = (1, 2, 0, 3) if anti_replay else (1, 0)
    for flag_v in sync_flags:
        for ident in (0, 1, 5, 37, 99):
            ok, msg = _check_patched(patched, key, ident, flag=flag_v, anti_replay=anti_replay)
            results.append((ok, msg))
            if flag_v == 1 and ok:
                on_syncs[ident] = common.private_sync(key, ident)
    results.append((
        len(on_syncs) == 5 and len(set(on_syncs.values())) == 5
        and on_syncs[0] == key and on_syncs[5] != on_syncs[37],
        "F9=ON/Ar 不同 ID 产生互异同步字：ID=0->0x%04X, ID=5->0x%04X, ID=37->0x%04X"
        % (on_syncs.get(0, 0), on_syncs.get(5, 0), on_syncs.get(37, 0)),
    ))
    res_on = _uc_run_sync_fn(patched, 5, 1)["calls"]
    res_off = _uc_run_sync_fn(patched, 5, 0)["calls"]
    on_sync = (res_on[0][2] << 8 | res_on[1][2]) if len(res_on) >= 2 else -1
    off_sync = (res_off[0][2] << 8 | res_off[1][2]) if len(res_off) >= 2 else -1
    want_on5 = common.private_sync(key, 5)
    results.append((on_sync == want_on5 and off_sync == ID_NUMERATOR // 6,
                    "同一 ID=5 下 F9 flag=1/0 同步字分别为 0x%04X / 0x%04X（应 0x%04X / 0x%04X）"
                    % (on_sync, off_sync, want_on5, ID_NUMERATOR // 6)))

    # 8) C.Fn F9(item=8) 独立改值 -> 立即重设同步字 + 菜单 F1..F9 导航 + F7(ID) 不受破坏
    if anti_replay:
        cfn_cases = (
            (CFN_INC_HANDLER, "F9 KEY + (0=OFF->1=On)", 0, 5, 1),
            (CFN_INC_HANDLER, "F9 KEY + (1=On->2=Ar)", 1, 5, 2),
            (CFN_INC_HANDLER, "F9 KEY + (2=Ar->0=OFF回绕)", 2, 5, 0),
            (CFN_DEC_HANDLER, "F9 KEY - (0=OFF->2=Ar回绕)", 0, 37, 2),
            (CFN_DEC_HANDLER, "F9 KEY - (2=Ar->1=On)", 2, 37, 1),
        )
    else:
        cfn_cases = (
            (CFN_INC_HANDLER, "F9 KEY + (OFF->ON)", 0, 5, 1),
            (CFN_INC_HANDLER, "F9 KEY + (ON->OFF, 回绕)", 1, 5, 0),
            (CFN_DEC_HANDLER, "F9 KEY - (ON->OFF)", 1, 5, 0),
            (CFN_DEC_HANDLER, "F9 KEY - (OFF->ON, 回绕)", 0, 37, 1),
        )
    for handler, label, value, ident, wnv in cfn_cases:
        ok, msg = _check_cfn_toggle(patched, key, handler, 8, value, ident, label,
                                    want_newv=wnv, anti_replay=anti_replay)
        results.append((ok, msg))

    res = _uc_run_cfn_handler(patched, CFN_INC_HANDLER, 6, 5, 5)
    id_ok = False
    msg = "F7(ID) + 改值：%s" % (res["error"] or "ok")
    if not res["error"]:
        new_id = res["settings"][6]
        want_id = _expected_calls(ID_NUMERATOR // (new_id + 1), image=patched, key=key,
                                  flag=0, ch=0, anti_replay=anti_replay)
        id_ok = (new_id == 6 and res["calls"] == want_id)
        msg = ("F7(ID) + 改值：settings[6] 5 -> %d，立即写 CC2500 (%d 步)"
               % (new_id, len(res["calls"])))
    results.append((id_ok, msg))

    ar_cc_lbl: dict[str, int] = {}
    ar_dig_lbl: dict[str, int] = {}
    if eff_full and anti_replay:
        speck_addr = DIG_BLOCK_BASE + 110
        _, ar_cc_lbl = _build_ar_cc_block(key, speck_addr)
        _, ar_dig_lbl = _build_ar_dig_block(ar_cc_lbl["ar_write_pktlen"])

    if eff_full:
        # 8b) 菜单 F1..F9 导航验证 + 原厂 F8 COLOR 100% 恢复验证 + F9 KEY 页段码验证
        nav_7_8 = _uc_run_cfn_handler(patched, CFN_INC_HANDLER, 7, 0, 0, edit=0)["item"]
        nav_8_0 = _uc_run_cfn_handler(patched, CFN_INC_HANDLER, 8, 0, 0, edit=0)["item"]
        nav_0_8 = _uc_run_cfn_handler(patched, CFN_DEC_HANDLER, 0, 0, 0, edit=0)["item"]
        nav_8_7 = _uc_run_cfn_handler(patched, CFN_DEC_HANDLER, 8, 0, 0, edit=0)["item"]
        nav_ok = (nav_7_8 == 8 and nav_8_0 == 0 and nav_0_8 == 8 and nav_8_7 == 7)

        # 原厂 F8 COLOR (settings[7]=1) 必须 100% 走真实 CT 色温表 (与原厂 360µs 一致)，且 F9 KEY=1 不干扰！
        v_ct_on = _uc_level_lookup(patched, color_flag=1, pwr=0x28, key_flag=1)
        v_ct_off = _uc_level_lookup(patched, color_flag=0, pwr=0x28, key_flag=1)
        v_orig_ct = _uc_level_lookup(orig, color_flag=1, pwr=0x28, key_flag=0)
        # F8 COLOR=ON 下，超出原版色温表的档位走 TTL 或扩展插值。
        v_ct_min = _uc_level_lookup(patched, color_flag=1, pwr=max_pwr, key_flag=1)
        want_ct_min = min_us if use_512 else _uc_level_lookup(orig, color_flag=1, pwr=0x50, key_flag=0)
        v_ct_od = _uc_level_lookup(patched, color_flag=1, pwr=0x00, od11=(1 if use_od11 else 0), key_flag=1)
        want_ct_od = 8500 if use_od11 else _uc_level_lookup(orig, color_flag=1, pwr=0x00, key_flag=0)
        # ui_key_80 模式切换保留原厂清 F8 COLOR，但绝不误清独立 F9 KEY(settings[8])
        k80_f8, k80_f9 = _uc_ui_key80(patched)
        if use_512:
            # 0x08005C7E 已通过静态补丁校验为 bl ct_idx_clamp；Unicorn 验证 1/1(0x00)->80, 1/256(0x50)->0, 1/1024(0x64)->0
            _c3b, lbl3_v = _build_cave3(f9_ar_draw_addr=ar_dig_lbl.get("ar_f9_draw_ar"))
            o_c0, e_c0 = _uc_call_ex(patched, lbl3_v["ct_idx_clamp"], {}, {0: 0x00})
            o_c5, e_c5 = _uc_call_ex(patched, lbl3_v["ct_idx_clamp"], {}, {0: 0x50})
            o_c6, e_c6 = _uc_call_ex(patched, lbl3_v["ct_idx_clamp"], {}, {0: max_pwr})
            ct_hv_ok = (e_c0 is None and o_c0["r0"] == 0x50
                        and e_c5 is None and o_c5["r0"] == 0x00
                        and e_c6 is None and o_c6["r0"] == 0x00)
        else:
            ct_hv_ok = True
        f8_restored_ok = (
            nav_ok and v_ct_on == v_orig_ct and v_ct_off != v_ct_on
            and v_ct_min == want_ct_min and v_ct_od == want_ct_od
            and k80_f8 == 0 and k80_f9 == 1 and ct_hv_ok
        )
        results.append((f8_restored_ok,
                        "C.Fn F1..F9 导航(%s) + 原厂 F8 COLOR 100%% 恢复: CT=%dµs(原厂%d)/普通=%dµs, "
                        "CT+最低档=%dµs, CT+顶档=%dµs, ui_key_80(F8=%d,F9=%d)"
                        % (nav_ok, v_ct_on, v_orig_ct, v_ct_off, v_ct_min, v_ct_od, k80_f8, k80_f9)))

        # C.Fn F8(COLOR) 与 F9(KEY: OFF/On/Ar) 页段码验证
        o_f8, e_f8 = _uc_call_ex(patched, CFN_RENDER, {
            UI_ITEM: b"\x07", UI_EDIT: b"\x00",
            SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 0, 0, 1, 0]), LCD_BUF: bytes(16),
        })
        o_f9_1, e_f9_1 = _uc_call_ex(patched, CFN_RENDER, {
            UI_ITEM: b"\x08", UI_EDIT: b"\x00",
            SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 0, 0, 0, 1]), LCD_BUF: bytes(16),
        })
        o_f9_0, e_f9_0 = _uc_call_ex(patched, CFN_RENDER, {
            UI_ITEM: b"\x08", UI_EDIT: b"\x00",
            SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 0, 0, 0, 0]), LCD_BUF: bytes(16),
        })
        b_f8 = bytes(o_f8["uc"].mem_read(LCD_BUF, 16)) if e_f8 is None else bytes(16)
        b_f9_1 = bytes(o_f9_1["uc"].mem_read(LCD_BUF, 16)) if e_f9_1 is None else bytes(16)
        b_f9_0 = bytes(o_f9_0["uc"].mem_read(LCD_BUF, 16)) if e_f9_0 is None else bytes(16)
        ar_f9_ok = True
        b_f9_2 = bytes(16)
        if anti_replay:
            o_f9_2, e_f9_2 = _uc_call_ex(patched, CFN_RENDER, {
                UI_ITEM: b"\x08", UI_EDIT: b"\x00",
                SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 0, 0, 0, 2]), LCD_BUF: bytes(16),
            })
            b_f9_2 = bytes(o_f9_2["uc"].mem_read(LCD_BUF, 16)) if e_f9_2 is None else bytes(16)
            ar_f9_ok = (e_f9_2 is None and _seg_is_lit(b_f9_2, 31, 0) and not _seg_is_lit(b_f9_2, 28, 1)
                        and b_f9_2 != b_f9_1 and b_f9_2 != b_f9_0 and b_f9_2[1:4] != bytes(3))
        cfn_lcd_ok = (
            e_f8 is None and e_f9_1 is None and e_f9_0 is None
            and _seg_is_lit(b_f8, 28, 1) and not _seg_is_lit(b_f8, 31, 0)
            and _seg_is_lit(b_f9_1, 31, 0) and not _seg_is_lit(b_f9_1, 28, 1)
            and _seg_is_lit(b_f9_0, 31, 0) and b_f9_1 != b_f9_0
            and b_f9_1[8] != b_f8[8] and ar_f9_ok
        )
        results.append((cfn_lcd_ok,
                        "C.Fn F8/F9 段码隔离验证: F8(COLOR=%s,WL=%s) vs F9(COLOR=%s,WL=%s,On!=OFF=%s,Ar=%s[%s])"
                        % (_seg_is_lit(b_f8, 28, 1), _seg_is_lit(b_f8, 31, 0),
                           _seg_is_lit(b_f9_1, 28, 1), _seg_is_lit(b_f9_1, 31, 0), b_f9_1 != b_f9_0,
                           ar_f9_ok, b_f9_2[1:4].hex(" ") if anti_replay else "n/a")))

        # 8c) Multi 脉宽查表 0x0800632C 四灯头与原厂逐字节等价验证
        mlt_ok = True
        for h1, h2 in ((0, 0), (2, 0), (4, 0), (4, 6)):
            for p_m in (0x50, 0x28, 0x00):
                pre_m = {
                    0x20000166: b"\x01",
                    0x2000018A: bytes([p_m] * 6),
                    0x200001D0: bytes([h1, 0, h2]),
                }
                rp, ep = _uc_call(patched, 0x0800632C, pre_m)
                ro, eo = _uc_call(orig, 0x0800632C, pre_m)
                if ep is not None or eo is not None or rp != ro:
                    mlt_ok = False
        results.append((mlt_ok, "Multi 脉宽查表 0x0800632C 四灯头 (1/256, 1/16, 1/1) 与原厂 100%% 逐字节等价 = %s" % mlt_ok))

        # 8d) Flash 保存 (0x080043E4) + 载入 (0x0800CCC8) 持久化验证 (F9 KEY(0/1/2) + 16 组 EXT_GRP + 兼容出厂记录)
        o_sv, e_sv = _uc_call_ex(patched, 0x080043E4, {
            SETTINGS_BASE: bytes([1, 0, 2, 10, 0, 1, 37, 1, 2 if anti_replay else 1, 6]),
            0x20000166: b"\x05",
            0x20000464: bytes(32),
        }, {0: 0x20000464})
        rec_bytes = bytes(o_sv["uc"].mem_read(0x20000464, 32)) if e_sv is None else bytes(32)
        o_ld, e_ld = _uc_call_ex(patched, 0x0800CCC8, {
            0x20000464: rec_bytes,
            SETTINGS_BASE: bytes(12),
        })
        ld_set = bytes(o_ld["uc"].mem_read(SETTINGS_BASE, 10)) if e_ld is None else bytes(10)
        # 兼容出厂全 0 记录与擦除全 FF 记录
        legacy_rec = bytearray(rec_bytes)
        legacy_rec[0x16] = 0xFF
        legacy_rec[0x17] = 0xFF
        o_lg, e_lg = _uc_call_ex(patched, 0x0800CCC8, {
            0x20000464: bytes(legacy_rec),
            SETTINGS_BASE: bytes([0] * 8 + [2, 9]),
        })
        lg_set = bytes(o_lg["uc"].mem_read(SETTINGS_BASE, 10)) if e_lg is None else bytes(10)
        want_f9 = 2 if anti_replay else 1
        fl_ok = (e_sv is None and e_ld is None and e_lg is None
                 and rec_bytes[0x16] == want_f9 and rec_bytes[0x17] == 0xA6
                 and ld_set[7] == 1 and ld_set[8] == want_f9 and ld_set[9] == 6
                 and lg_set[8] == 0 and lg_set[9] == 0)
        results.append((fl_ok,
                        "Flash 持久化回环: rec[+16]=0x%02X rec[+17]=0x%02X -> 恢复(F8=%d,F9=%d,GRP=%d), 擦除态回落=(%d,%d)"
                        % (rec_bytes[0x16], rec_bytes[0x17], ld_set[7], ld_set[8], ld_set[9], lg_set[8], lg_set[9])))

        # 8d2) 固件版本号 U - 9 . 1 段码屏验证 (0x0800931A..0x08009346)
        ver_stack = struct.pack("<IIIIII", 0, 0, 0, 0, 0, 0x20000501)
        o_vp, e_vp = _uc_call_ex(patched, 0x0800931A, {LCD_BUF: bytes(16), 0x20001800: ver_stack},
                                 patch_flash={0x08009346: bytes.fromhex("f8bd")})
        o_vo, e_vo = _uc_call_ex(orig, 0x0800931A, {LCD_BUF: bytes(16), 0x20001800: ver_stack},
                                 patch_flash={0x08009346: bytes.fromhex("f8bd")})
        bv_p = bytes(o_vp["uc"].mem_read(LCD_BUF, 16)) if e_vp is None else bytes(16)
        bv_o = bytes(o_vo["uc"].mem_read(LCD_BUF, 16)) if e_vo is None else bytes(16)
        ver_ok = (e_vp is None and e_vo is None and bv_p != bv_o
                  and _seg_is_lit(bv_p, 3, 2) and _seg_is_lit(bv_p, 7, 3)  # '-' 与 '.'
                  and bv_p[2:5] != bv_o[2:5])
        results.append((ver_ok,
                        "版本显示 VA 段码验证 (U-9.1 vs 原厂 U-1.6): '-'=%s, '.'=%s, buf=[%s]"
                        % (_seg_is_lit(bv_p, 3, 2), _seg_is_lit(bv_p, 7, 3), bv_p[:6].hex(" "))))

        # 8d3) 全 16 组 (A..F, 0..9) 验证: GR 循环 + 10 段 VA 显示 + 2.4G RX 0xA9 匹配/拒收 + 本机/RX 脉冲
        ext_seq: list[int] = []
        leg_seq: list[int] = []
        cur_ext, cur_leg = 0, 1
        gr_ok = True
        for _ in range(16):
            o_gr, e_gr = _uc_call_ex(patched, 0x08006404, {
                UI_BASE + 0x16: bytes([cur_leg]),
                EXT_GRP_ADDR: bytes([cur_ext]),
            }, {0: UI_BASE, 1: 1})
            if e_gr is not None:
                gr_ok = False
                break
            cur_ext = o_gr["uc"].mem_read(EXT_GRP_ADDR, 1)[0]
            cur_leg = o_gr["uc"].mem_read(UI_BASE + 0x16, 1)[0]
            ext_seq.append(cur_ext)
            leg_seq.append(cur_leg)
        gr_ok = (gr_ok and ext_seq == list(range(2, 17)) + [1]
                 and all(1 <= v <= 5 for v in leg_seq) and leg_seq[:4] == [2, 3, 4, 5] and leg_seq[-1] == 1)

        # 10 段 VA 组别渲染 (0x08004C74) 验证 A(1), E(5), F(6), 0(7), 5(12), 9(16)
        g_bufs: dict[str, bytes] = {}
        gdisp_ok = True
        for nm, ext_v, leg_v in (("A", 1, 1), ("E", 5, 5), ("F", 6, 5), ("0", 7, 5), ("5", 12, 5), ("9", 16, 5)):
            o_gd, e_gd = _uc_call_ex(patched, 0x08004C74, {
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

        # 2.4G RX 0xA9 (0x0800B170) 全 16 组匹配/拒收 + 本机(grp=0)/RX(grp=5) 1/1024 & 1.1/1(0xFE)
        def _rx_a9(ext_v: int, leg_v: int, wire_g: int, val: int, init_p: int = 0x20, init_od: int = 0) -> tuple[int, int]:
            o_rx, e_rx = _uc_call_ex(patched, 0x0800B170, {
                0x20000166: bytes([leg_v]),
                0x2000015D: b"\x01",
                0x20000165: b"\x01",
                0x20000184: bytes([init_p] * 6),
                0x20000216: b"\x01",     # 触发直接返回路径 0x0800B488
                EXT_GRP_ADDR: bytes([ext_v]),
                OD11_FLAG_ADDR: bytes([init_od]),
            }, {0: wire_g, 1: 0xBC, 2: val})
            if e_rx is not None:
                return -1, -1
            return o_rx["uc"].mem_read(0x20000184 + leg_v, 1)[0], o_rx["uc"].mem_read(OD11_FLAG_ADDR, 1)[0]

        rx_A = _rx_a9(1, 1, 0x0A, max_pwr)
        rx_F = _rx_a9(6, 5, 0x0F, max_pwr)
        rx_0 = _rx_a9(7, 5, 0x00, 0x00, init_p=max_pwr, init_od=(1 if use_od11 else 0))
        rx_9 = _rx_a9(16, 5, 0x09, RF_OD11_CODE if use_od11 else 0x00)
        rx_ALL = _rx_a9(6, 5, 0x50, RF_OD11_CODE if use_od11 else 0x00)
        rx_rej = _rx_a9(6, 5, 0x0E, 0x00, init_p=0x33, init_od=0)
        want_top_rx = (0x00, 1) if use_od11 else (0x00, 0)
        rx16_ok = (rx_A == (max_pwr, 0) and rx_F == (max_pwr, 0) and rx_0 == (0x00, 0)
                   and rx_9 == want_top_rx and rx_ALL == want_top_rx and rx_rej == (0x33, 0))
        # 本机 (grp=0) 与 2.4G RX 组 F/9 (grp=5) 均精确输出最低档与顶档脉宽
        top_us_t = 8500 if use_od11 else 5300
        lrx_ok = all(
            _uc_level_lookup(patched, color_flag=0, pwr=max_pwr, od11=0, grp=g) == min_us
            and _uc_level_lookup(patched, color_flag=0, pwr=0x00, od11=(1 if use_od11 else 0), grp=g) == top_us_t
            for g in (0, 5)
        )
        results.append((gr_ok and gdisp_ok and rx16_ok and lrx_ok,
                        "16 组全链路: GR循环=%s, 10段VA互异(A/E/F/0/5/9)=%s, "
                        "RX(A=%s,F=%s,0=%s,9=%s,ALL=%s,拒E=%s), 本机/RX脉冲=%s"
                        % (gr_ok, gdisp_ok, rx_A, rx_F, rx_0, rx_9, rx_ALL, rx_rej, lrx_ok)))

        # 8d2) 多品牌原厂 TTL 2.4G RF v1 (0xE0..0xE5) + 原厂 0xB9 回归 Unicorn 实证
        def _rx_nttl(wire_g: int, key_b: int, val_b: int, *,
                     ext_v: int = 1, leg_v: int = 1, init_ttl: int = 0x77, init_brand: int = 3):
            o_n, e_n = _uc_call_ex(patched, 0x0800B170, {
                0x20000166: bytes([leg_v]),
                0x2000015D: b"\x00",       # TTL 模式
                0x20000165: b"\x01",
                0x2000016E: bytes([init_brand]),
                0x200001AB: bytes([init_ttl] * 6),
                0x20000216: b"\x01",
                EXT_GRP_ADDR: bytes([ext_v]),
                NTTL_STATE_RAM: bytes(4),
            }, {0: wire_g, 1: key_b, 2: val_b})
            if e_n is not None:
                return None
            uc_n = o_n["uc"]
            return (
                uc_n.mem_read(0x200001AB + leg_v, 1)[0],
                uc_n.mem_read(0x2000016E, 1)[0],
                bytes(uc_n.mem_read(NTTL_STATE_RAM, 4)),
            )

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

    # 8e) 1/1024(1/512) + 1.1/1 4 灯头查表 + t0.1 + 段码渲染 + HSS/热累计/RF 防越界
    _cave_blob, lbl = _build_cave(
        unlock_512, ui_redesign, unlock_1024=unlock_1024, overdrive_11=use_od11,
        ar_atk_ui_addr=ar_dig_lbl.get("ar_main_atk_ui"), unlock_8192=unlock_8192,
    )
    if eff_full and (use_512 or use_od11):
        # 4 灯头 1/1024(如有) + 1/512(如有) + 1/256 + 1/2 + 标准 1/1(OD=0) + 1.1/1(OD=1) 脉宽精准查表 (F8 COLOR=0, F9 KEY=1)
        head_cases = [
            ("H0(H200)",  0, 0, 0x64, 42,   0x5A, 52,   0x50, 65,  0x0A, 1200, 5300, 8500),
            ("H1(H200J)", 2, 0, 0x64, 50,   0x5A, 61,   0x50, 74,  0x0A, 1100, 5000, 8200),
            ("H2(H200R)", 4, 0, 0x64, 143,  0x5A, 143,  0x50, 143, 0x0A, 1550, 5600, 8700),
            ("H3(Var)",   4, 6, 0x64, 122,  0x5A, 122,  0x50, 122, 0x0A, 1650, 5600, 8700),
        ]
        hd_ok = True
        hd_parts = []
        for name, h1, h2, p1024, w1024, p512, w512, p256, w256, p2, w2, w1_std, w1_od in head_cases:
            g2 = _uc_level_lookup(patched, 0, p2, h1, h2, od11=0)
            g256 = _uc_level_lookup(patched, 0, p256, h1, h2, od11=0)
            g1 = _uc_level_lookup(patched, 0, 0x00, h1, h2, od11=0)
            g_oob = _uc_level_lookup(patched, 0, max_pwr + 1, h1, h2, od11=0)
            if use_od11:
                g11 = _uc_level_lookup(patched, 0, 0x00, h1, h2, od11=1)
                g_half_od = _uc_level_lookup(patched, 0, 0x01, h1, h2, od11=1)
            else:
                g11, g_half_od = w1_std, 0
            if use_1024:
                g1024 = _uc_level_lookup(patched, 0, p1024, h1, h2, od11=0)
                g512 = _uc_level_lookup(patched, 0, p512, h1, h2, od11=0)
                hd_ok = hd_ok and (
                    g1024 == w1024 and g512 == w512 and g256 == w256 and g2 == w2 and g1 == w1_std
                    and 42 <= g1024 <= g512 <= g256 < g2 < g1 and g_oob == w1_std
                    and (not use_od11 or (g11 == w1_od and g_half_od < w1_std))
                )
                hd_parts.append("%s:%d/%d/%d/%d/%d%sµs" % (
                    name, g1024, g512, g256, g2, g1, "/%d" % g11 if use_od11 else ""))
            elif use_512:
                g512 = _uc_level_lookup(patched, 0, p512, h1, h2, od11=0)
                hd_ok = hd_ok and (
                    52 <= g512 <= g256 < g2 < g1
                    and g512 == w512 and g256 == w256 and g2 == w2 and g1 == w1_std and g_oob == w1_std
                    and (not use_od11 or (g11 == w1_od and g_half_od < w1_std))
                )
                hd_parts.append("%s:%d/%d/%d/%d%sµs" % (
                    name, g512, g256, g2, g1, "/%d" % g11 if use_od11 else ""))
            else:
                hd_ok = hd_ok and (
                    65 <= g256 < g2 < g1 and g256 == w256 and g2 == w2 and g1 == w1_std and g_oob == w1_std
                    and (not use_od11 or (g11 == w1_od and g_half_od < w1_std))
                )
                hd_parts.append("%s:%d/%d/%d%sµs" % (
                    name, g256, g2, g1, "/%d" % g11 if use_od11 else ""))
        # 验证 muldiv 电压补偿上限在 overdrive_11=True 时不会将 8500µs 倒钳回 5500µs (F8 COLOR=0, F9 KEY=1)
        o_md, e_md = _uc_call_ex(patched, 0x0800B134, {
            0x2000015D: b"\x01",
            0x2000041F: b"\x00",
            0x20000420: b"\x01",
        }, {0: 8500, 1: 485, 2: 495})
        want_md = (8500 * 495 * 495) // (485 * 485) if use_od11 else 5500
        md_ok = (e_md is None and o_md["r0"] == want_md)
        hd_ok = hd_ok and md_ok
        pwr_hdr = "1/%d" % (1 << (max_pwr // 10))
        if use_od11:
            pwr_hdr += "+1.1/1"
        results.append((hd_ok,
                        "%s 四灯头脉宽查表(含1/2对照, muldiv@485V=%dµs): %s"
                        % (pwr_hdr, o_md["r0"] if e_md is None else -1, ", ".join(hd_parts))))

        # M 功率段码 0x08005060 渲染验证（标准 1/1 显示 "1/1"，OD11=1 显示 "1.1"，1/2、1/512+0.3、1/1024 0.0~0.9）
        def _m_disp(pval: int, od11: int = 0) -> tuple[bytes, str | None]:
            o, e = _uc_call_ex(patched, 0x08005060, {
                0x20000165: b"\x01",
                0x20000166: b"\x01",
                0x200001FB: b"\x00",
                0x20000184: bytes([pval] * 6),
                0x200001D0: b"\x00",
                OD11_FLAG_ADDR: bytes([od11 & 1]),
                LCD_BUF: bytes(16),
            })
            return (bytes(o["uc"].mem_read(LCD_BUF, 16)) if e is None else bytes(16)), e

        mb_full, e_full = _m_disp(0x00, 0)
        mb_half, e_half = _m_disp(0x0A, 0)
        half_ok = (e_half is None and _seg_is_lit(mb_half, 22, 3) and not _seg_is_lit(mb_half, 22, 0)
                   and (mb_half[10] & 0x7F) == 0x3D and (mb_half[9] & 0x7F) == 0 and (mb_half[8] & 0x77) == 0)
        full_ok = (e_full is None and _seg_is_lit(mb_full, 22, 3) and not _seg_is_lit(mb_full, 22, 0)
                   and (mb_full[10] & 0x7F) == 0x50 and (mb_full[9] & 0x7F) == 0 and (mb_full[8] & 0x77) == 0)
        disp_msgs = [
            "1/1(OD=0->1/=%s,dot=%s,b10=0x%02X)"
            % (_seg_is_lit(mb_full, 22, 3), _seg_is_lit(mb_full, 22, 0), mb_full[10])
        ]
        if use_od11:
            mb_11, e_11 = _m_disp(0x00, 1)
            od_disp_ok = (e_11 is None and not _seg_is_lit(mb_11, 22, 3) and _seg_is_lit(mb_11, 22, 0)
                          and (mb_11[10] & 0x7F) == 0 and (mb_11[9] & 0x7F) == 0x50
                          and (mb_11[8] & 0x77) != 0 and (mb_11[6] & 0x37) == 0)
            full_ok = full_ok and od_disp_ok
            disp_msgs.append("1.1/1(OD=1->1/=%s,dot=%s,b9=0x%02X,b8=0x%02X)"
                             % (_seg_is_lit(mb_11, 22, 3), _seg_is_lit(mb_11, 22, 0), mb_11[9], mb_11[8]))

        disp_ok = half_ok and full_ok
        if use_512:
            mb, e_m = _m_disp(0x57, 0)  # 1/512 +0.3
            m512_ok = (e_m is None and (mb[10] & 0x7F) == 0x6B and (mb[9] & 0x7F) == 0x50
                       and (mb[8] & 0x77) == 0x35 and bool(mb[6] & 0x40) and (mb[6] & 0x37) == 0x37
                       and (not (use_1024 or use_od11) or (_seg_is_lit(mb, 22, 3) and not _seg_is_lit(mb, 22, 0))))
            disp_ok = disp_ok and m512_ok
            disp_msgs.append("1/512+0.3(1/=%s,b6=0x%02X)" % (_seg_is_lit(mb, 22, 3), mb[6]))
        if use_1024:
            mb00, e00 = _m_disp(0x64, 0)  # 1/1024 -> 1/024
            mb05, e05 = _m_disp(0x5F, 0)  # 1/1024 +0.5 -> 1/024 +0.5
            mb09, e09 = _m_disp(0x5B, 0)  # 1/1024 +0.9 -> 1/024 +0.9
            m00_ok = (e00 is None and _seg_is_lit(mb00, 22, 3) and not _seg_is_lit(mb00, 22, 0)
                      and (mb00[10] & 0x7F) == 0x5F and (mb00[9] & 0x7F) == 0x3D
                      and (mb00[8] & 0x77) == 0x72 and (mb00[6] & 0x37) == 0)
            m05_ok = (e05 is None and _seg_is_lit(mb05, 22, 3) and not _seg_is_lit(mb05, 22, 0)
                      and (mb05[10] & 0x7F) == 0x5F and (mb05[9] & 0x7F) == 0x3D
                      and (mb05[8] & 0x77) == 0x72 and (mb05[6] & 0x37) == 0x27)
            m09_ok = (e09 is None and _seg_is_lit(mb09, 22, 3) and not _seg_is_lit(mb09, 22, 0)
                      and (mb09[10] & 0x7F) == 0x5F and (mb09[9] & 0x7F) == 0x3D
                      and (mb09[8] & 0x77) == 0x72 and (mb09[6] & 0x37) == 0x37)
            disp_ok = disp_ok and m00_ok and m05_ok and m09_ok
            disp_msgs.append("1/024(1/=%s,b10=0x%02X,b9=0x%02X,b8=0x%02X)/+0.5(b6=0x%02X)"
                             % (_seg_is_lit(mb00, 22, 3), mb00[10], mb00[9], mb00[8], mb05[6]))
        if unlock_8192:
            for power, digits, expected in (
                (0x6E, "048", (0x5F, 0x72, 0x77)),
                (0x78, "096", (0x5F, 0x7B, 0x67)),
                (0x82, "192", (0x50, 0x7B, 0x35)),
            ):
                buf, err = _m_disp(power)
                actual = (buf[10] & 0x7F, buf[9] & 0x7F, buf[8] & 0x77)
                disp_ok = disp_ok and err is None and _seg_is_lit(buf, 22, 3) and actual == expected
                disp_msgs.append("1/%s=%s" % (digits, bytes(actual).hex(" ")))
        results.append((disp_ok, "M 功率段码验证: " + ", ".join(disp_msgs)))

    if eff_full and use_od11:
        # 独立 1.1/1 顶档全链路阶梯验证: 1/2+0.9 -> 1/1 -> 1.1/1 -> 1/1 -> 1/2+0.9 + r2=0 不变式 + RF + t0.1
        stub_patch = {a: bytes.fromhex("7047") for a in STUB_HELPERS}

        def _step_od(handler: int, pwr: int, od11: int = 0) -> tuple[int, int, int]:
            o, e = _uc_call_ex(patched, handler, {
                UI_CFN_OPEN: b"\x00",
                UI_BASE + 0x0F: b"\x00",
                UI_BASE + 0x0D: b"\x01",
                UI_BASE + 0x16: b"\x00",
                0x20000184: bytes([pwr] * 6),
                0x200001FB: b"\xAA",     # 哨兵值：验证返回经 0x0800468A/0x080085FE 后被清成 0(r2=0)
                OD11_FLAG_ADDR: bytes([od11 & 1]),
                SETTINGS_BASE: bytes(10),
            }, patch_flash=stub_patch)
            if e is not None:
                return -1, -1, -1
            return (
                o["uc"].mem_read(0x20000184, 1)[0],
                o["uc"].mem_read(OD11_FLAG_ADDR, 1)[0],
                o["uc"].mem_read(0x200001FB, 1)[0],
            )

        s_to_11 = _step_od(CFN_INC_HANDLER, 0x01, 0)       # 1/2+0.9 + -> 1/1 (0, 0, r2=0)
        s_to_od = _step_od(CFN_INC_HANDLER, 0x00, 0)       # 1/1 + -> 1.1/1 (0, 1, r2=0)
        s_cap_od = _step_od(CFN_INC_HANDLER, 0x00, 1)      # 1.1/1 + -> (0, 1, r2=0)
        s_back_11 = _step_od(CFN_DEC_HANDLER, 0x00, 1)     # 1.1/1 - -> 1/1 (0, 0, r2=0)
        s_back_h9 = _step_od(CFN_DEC_HANDLER, 0x00, 0)     # 1/1 - -> 1/2+0.9 (1, 0, r2=0)
        s_bot_cap = _step_od(CFN_DEC_HANDLER, max_pwr, 0)  # bottom - -> (max_pwr, 0, r2=0)

        def _rf_real(base_addr: int, rf_val: int, init_pwr: int, init_od: int) -> tuple[int, int]:
            o_r, e_r = _uc_call_ex(patched, lbl["rf_clamp"], {
                base_addr: bytes([init_pwr] * 6),
                OD11_FLAG_ADDR: bytes([init_od & 1]),
            }, {0: base_addr, 2: rf_val, 6: 0})
            if e_r is not None:
                return -1, -1
            return o_r["uc"].mem_read(base_addr, 1)[0], o_r["uc"].mem_read(OD11_FLAG_ADDR, 1)[0]

        rf_fe = _rf_real(0x20000184, RF_OD11_CODE, 0x05, 0)
        rf_00 = _rf_real(0x20000184, 0x00, 0x00, 1)
        rf_01 = _rf_real(0x20000184, 0x01, 0x00, 1)
        rf_oob = _rf_real(0x20000184, max_pwr + 8, 0x00, 1)
        rf_ff = _rf_real(0x20000184, 0xFF, 0x00, 1)
        rf_mlt = _rf_real(0x2000018A, max_pwr, 0x00, 1)

        p_t1, _e_pt1 = _uc_call_ex(patched, lbl["lookup_head_pulse"], {
            0x200001D0: b"\x00\x00\x00",
            SETTINGS_BASE: bytes(10),
            OD11_FLAG_ADDR: b"\x00",
        }, {0: max_pwr})
        p_t11, _e_pt11 = _uc_call_ex(patched, lbl["lookup_head_pulse"], {
            0x200001D0: b"\x00\x00\x00",
            SETTINGS_BASE: bytes(10),
            OD11_FLAG_ADDR: b"\x01",
        }, {0: max_pwr})
        o_tf, e_tf = _uc_call_ex(patched, 0x08004AC8, {
            SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 1, 0, 0, 1]),
            0x2000015D: b"\x01",
            0x200001FB: b"\x00",
            0x200001D0: b"\x00\x00\x00",
            OD11_FLAG_ADDR: b"\x01",
            LCD_BUF: bytes(16),
        }, {0: 0x00})

        od_chain_ok = (
            s_to_11 == (0x00, 0, 0) and s_to_od == (0x00, 1, 0) and s_cap_od == (0x00, 1, 0)
            and s_back_11 == (0x00, 0, 0) and s_back_h9 == (0x01, 0, 0) and s_bot_cap == (max_pwr, 0, 0)
            and rf_fe == (0x00, 1) and rf_00 == (0x00, 0) and rf_01 == (0x01, 0)
            and rf_oob == (max_pwr, 0) and rf_ff == (0xFF, 0) and rf_mlt == (0x50, 1)
            and p_t1["r0"] == 5300 and p_t11["r0"] == 8500 and e_tf is None
        )
        results.append((od_chain_ok,
                        "1.1/1 独立顶档全链路验证: 1/2+0.9+->%s->+:%s->-:%s->-:%s, "
                        "RF(0xFE->%s,0x00->%s,Multi->%s), t0.1(5300->%d,8500->%d)"
                        % (s_to_11[:2], s_to_od[:2], s_back_11[:2], s_back_h9[:2],
                           rf_fe, rf_00, rf_mlt, p_t1["r0"], p_t11["r0"])))

    if eff_full and use_512:
        # t0.1 显示 1/1024 (23800/20000) + 1/512 (19230/16390) (F8 COLOR=0, F9 KEY=1)
        def _t01_buf(h1: int, pval: int) -> tuple[bytes, str | None]:
            o, e = _uc_call_ex(patched, 0x08004AC8, {
                SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 1, 0, 0, 1]),  # t0.1=ON, F8=OFF, F9=ON
                0x2000015D: b"\x01",
                0x200001FB: b"\x00",
                0x200001D0: bytes([h1, 0, 0]),
                LCD_BUF: bytes(16),
            }, {0: pval})
            return (bytes(o["uc"].mem_read(LCD_BUF, 16)) if e is None else bytes(16)), e
        tb0, et0 = _t01_buf(0, 0x5A)
        tb1, et1 = _t01_buf(2, 0x5A)
        t0_ok = (et0 is None and (tb0[1] & 0x66) == 0x66 and (tb0[2] & 0xF3) == 0xF3
                 and (tb0[3] & 0xD4) == 0xD4 and tb0[4] == 0xFF and (tb0[5] & 0xA0) == 0xA0)
        t1_ok = (et1 is None and (tb1[1] & 0x60) == 0x60 and tb1[5] & 0xA0 == 0xA0 and tb1 != tb0)
        if use_1024:
            tb0_k, et0k = _t01_buf(0, 0x64)
            tb1_k, et1k = _t01_buf(2, 0x64)
            t1024_ok = (et0k is None and et1k is None and tb0_k != tb0 and tb1_k != tb1
                        and tb0_k != tb1_k and (tb0_k[5] & 0xA0) == 0xA0 and (tb1_k[5] & 0xA0) == 0xA0)
            results.append((t0_ok and t1_ok and t1024_ok,
                            "t0.1 1/1024 & 1/512 显示: H0(23800s)=[%s], H1(20000s)=[%s], H0(19230s)=[%s]"
                            % (tb0_k[1:6].hex(" "), tb1_k[1:6].hex(" "), tb0[1:6].hex(" "))))
        else:
            results.append((t0_ok and t1_ok,
                            "t0.1 1/512 显示: H0(19230s)=%s [%s], H1(16390s)=%s [%s]"
                            % (t0_ok, tb0[1:6].hex(" "), t1_ok, tb1[1:6].hex(" "))))

        # HSS 越界防护 0x080061F8
        def _run_hss(head: int, pval: int):
            o, e = _uc_call_ex(patched, 0x080061F8, {
                0x20000166: b"\x01",
                0x20000184: bytes([pval] * 6),
                0x200001D0: bytes([head]),
            })
            if e:
                return None
            uc = o["uc"]
            return (
                uc.mem_read(0x20000196, 1)[0],
                struct.unpack("<H", uc.mem_read(0x200001C6, 2))[0],
                struct.unpack("<H", uc.mem_read(0x200001B6, 2))[0],
            )
        h0_50, h0_min, h0_ff = _run_hss(0, 0x50), _run_hss(0, max_pwr), _run_hss(0, 0xFF)
        h4_32, h4_min, h4_ff = _run_hss(4, 0x32), _run_hss(4, max_pwr), _run_hss(4, 0xFF)
        hss_ok = (h0_50 is not None and h0_min == h0_50 and h0_ff == h0_50
                  and h4_32 is not None and h4_min == h4_32 and h4_ff == h4_32)
        results.append((hss_ok,
                        "HSS 越界防护 0x080061F8: H0(0x50/0x%02X/0xFF)=%s/%s/%s, H4(0x32/0x%02X/0xFF)=%s/%s/%s"
                        % (max_pwr, h0_50, h0_min, h0_ff, max_pwr, h4_32, h4_min, h4_ff)))

        # 热累计越界防护 0x08008224 -> thermal_clamp
        o_t50, e_t50 = _uc_call_ex(patched, lbl["thermal_clamp"],
                                   {0x20000184: bytes([0x50] * 6)},
                                   {0: 1, 1: 0x0800E1FA, 3: 0x20000184})
        o_tmin, e_tmin = _uc_call_ex(patched, lbl["thermal_clamp"],
                                     {0x20000184: bytes([max_pwr] * 6)},
                                     {0: 1, 1: 0x0800E1FA, 3: 0x20000184})
        results.append((e_t50 is None and e_tmin is None and o_tmin["r0"] == o_t50["r0"] == 0,
                        "热累计越界防护 0x08008224: 0x50->%d, 0x%02X->%d（钳位至 0，未越界读 0x0800E24B）"
                        % (o_t50["r0"], max_pwr, o_tmin["r0"])))

        # RF 0xBC=max_pwr (M) vs 0xBD=max_pwr (Multi)
        rf_ok = True
        rf_parts = []
        for base_addr, val, want, tag in (
            (0x20000184, max_pwr, max_pwr, "M 0xBC=0x%02X" % max_pwr),
            (0x20000184, max_pwr + 8, max_pwr, "M 0xBC=0x%02X->0x%02X" % (max_pwr + 8, max_pwr)),
            (0x20000184, 0xFF, 0xFF, "M 0xBC=0xFF"),
            (0x2000018A, max_pwr, 0x50, "Multi 0xBD=0x%02X->0x50" % max_pwr),
            (0x2000018A, 0xFF, 0xFF, "Multi 0xBD=0xFF"),
        ):
            o_r, e_r = _uc_call_ex(patched, lbl["rf_clamp"],
                                   {base_addr: bytes(6)},
                                   {0: base_addr, 2: val, 6: 1})
            gv = o_r["uc"].mem_read(base_addr + 1, 1)[0] if e_r is None else -1
            rf_ok = rf_ok and (e_r is None and gv == want)
            rf_parts.append("%s=0x%02X" % (tag, gv))
        results.append((rf_ok, "RF 远程功率钳位: " + ", ".join(rf_parts)))

    # 8f) 主屏段码 UI 状态指示重构验证（独立 C.Fn(0,1) 密钥灯，与 F8 COLOR(28,1) 零冲突 + AtK 重放告警）
    if ui_redesign:
        o_k1, e_k1 = _uc_call_ex(patched, lbl["ui_key_indicator"],
                                 {KEY_FLAG_ADDR: b"\x01", AR_STATE_BASE + 32: b"\x00", LCD_BUF: bytes(16)}, {0: 3, 1: 0x0A})
        o_k0, e_k0 = _uc_call_ex(patched, lbl["ui_key_indicator"],
                                 {KEY_FLAG_ADDR: b"\x00", AR_STATE_BASE + 32: b"\x00", LCD_BUF: bytes(16)}, {0: 3, 1: 0x0A})
        b_k1 = bytes(o_k1["uc"].mem_read(LCD_BUF, 16)) if e_k1 is None else bytes(16)
        b_k0 = bytes(o_k0["uc"].mem_read(LCD_BUF, 16)) if e_k0 is None else bytes(16)
        ar_ui_ok = True
        atk_hex = "n/a"
        if anti_replay:
            o_k2, e_k2 = _uc_call_ex(patched, lbl["ui_key_indicator"],
                                     {KEY_FLAG_ADDR: b"\x02", AR_STATE_BASE + 32: b"\x01", LCD_BUF: bytes(16)}, {0: 3, 1: 0x0A})
            b_k2 = bytes(o_k2["uc"].mem_read(LCD_BUF, 16)) if e_k2 is None else bytes(16)
            atk_hex = b_k2[1:5].hex(" ")
            ar_ui_ok = (e_k2 is None and _seg_is_lit(b_k2, 0, 1) and _seg_is_lit(b_k2, 31, 0)
                        and b_k2[1:5] == bytes.fromhex("07e71e60"))
        ind_ok = (e_k1 is None and e_k0 is None
                  and _seg_is_lit(b_k1, 0, 1) and not _seg_is_lit(b_k0, 0, 1)
                  and not _seg_is_lit(b_k1, 28, 1)  # 绝不误亮 F8 COLOR
                  and _seg_is_lit(b_k1, 10, 3) and _seg_is_lit(b_k0, 10, 3)
                  and ar_ui_ok)
        results.append((ind_ok,
                        "主屏独立 C.Fn(0,1) 密钥指示灯: F9=ON 亮=%s, F9=OFF 灭=%s, F8 COLOR(28,1) 零冲突=%s, AtK告警=%s[%s]"
                        % (_seg_is_lit(b_k1, 0, 1), not _seg_is_lit(b_k0, 0, 1), not _seg_is_lit(b_k1, 28, 1),
                           ar_ui_ok, atk_hex)))

    # 8g) 三层抗重放 (SPECK-64/128 + 白化 + 频偏 + 封堵 0x1A PKTLEN=1 + W=4096 + KeeLoq + ATK) 全链路 Unicorn 验证
    if eff_full and anti_replay:
        # 1) 折叠 CC2500_Init(0x0800C858): 47 寄存器逐项匹配 + AR_STATE 初始化
        o_ci, e_ci = _uc_call_ex(patched, CC_INIT_FN, {
            AR_STATE_BASE: b"\xAA" * 36,
        }, patch_flash={CC_WBURST_FN: bytes.fromhex("7047")}, stub_cc=True)
        wregs_ci = [(a, b) for k, a, b in o_ci["calls"] if k == "wreg"]
        ar_init_mem = bytes(o_ci["uc"].mem_read(AR_STATE_BASE, 33)) if e_ci is None else b""
        want_ci_regs = list(enumerate(CC_INIT_TBL47))
        want_ar_mem = struct.pack("<4I4IB", 0, 0, 0, 0, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0)
        ci_ok = (e_ci is None and wregs_ci == want_ci_regs and ar_init_mem == want_ar_mem
                 and ("cmd", 0x33, None) in o_ci["calls"] and ("cmd", 0x39, None) in o_ci["calls"])
        results.append((ci_ok, "抗重放 CC2500_Init 折叠验证: 47/47 寄存器一致=%s, AR_STATE 清零=%s"
                        % (wregs_ci == want_ci_regs, ar_init_mem == want_ar_mem)))

        # 2) 折叠 dig1/dig2/dig3 与原厂逐位一致性验证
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
        results.append((dig_ok, "折叠 dig1/dig2/dig3 与原厂 7 段 VA 输出 100% 逐位一致"))

        # 3) SetChannel 频偏 + Site A/C PKTLEN + Site B 0x1A 封堵
        o_sc0, e_sc0 = _uc_call_ex(patched, SETCH_FN, {KEY_FLAG_ADDR: b"\x01"}, {0: 5}, stub_cc=True)
        o_sc2, e_sc2 = _uc_call_ex(patched, SETCH_FN, {KEY_FLAG_ADDR: b"\x02"}, {0: 5}, stub_cc=True)
        want_f0 = list(zip((0x0D, 0x0E, 0x0F), _expected_freq24(patched, 5, key, False)))
        want_f2 = list(zip((0x0D, 0x0E, 0x0F), _expected_freq24(patched, 5, key, True)))
        got_f0 = [(a, b) for k, a, b in o_sc0["calls"] if k == "wreg"]
        got_f2 = [(a, b) for k, a, b in o_sc2["calls"] if k == "wreg"]

        o_pk1, e_pk1 = _uc_call_ex(patched, ar_cc_lbl["ar_write_pktlen"], {KEY_FLAG_ADDR: b"\x01"}, stub_cc=True)
        o_pk2, e_pk2 = _uc_call_ex(patched, ar_cc_lbl["ar_write_pktlen"], {KEY_FLAG_ADDR: b"\x02"}, stub_cc=True)
        o_a1, e_a1 = _uc_call_ex(patched, ar_cc_lbl["ar_arm_1a"],
                                 {KEY_FLAG_ADDR: b"\x01", 0x200001A0: b"\x00"}, {1: 0x1A, 4: 0x200001A0}, stub_cc=True)
        o_a2, e_a2 = _uc_call_ex(patched, ar_cc_lbl["ar_arm_1a"],
                                 {KEY_FLAG_ADDR: b"\x02", 0x200001A0: b"\x00"}, {1: 0x1A, 4: 0x200001A0}, stub_cc=True)
        phy_ok = (e_sc0 is None and e_sc2 is None and got_f0 == want_f0 and got_f2 == want_f2 and got_f0 != got_f2
                  and e_pk1 is None and o_pk1["calls"] == [("wreg", 6, 4)]
                  and e_pk2 is None and o_pk2["calls"] == [("wreg", 6, antireplay.SECURE_PKTLEN)]
                  and e_a1 is None and o_a1["uc"].mem_read(0x200001A0, 1)[0] == 0x1A and o_a1["calls"] == [("wreg", 6, 1)]
                  and e_a2 is None and o_a2["uc"].mem_read(0x200001A0, 1)[0] == 0x00 and o_a2["calls"] == [])
        results.append((phy_ok,
                        "抗重放物理层: 频偏(%s!=%s), PKTLEN(On=%d/Ar=%d), Site B 0x1A 封堵(On=arm/Ar=block)=%s"
                        % (got_f2, got_f0, 4, antireplay.SECURE_PKTLEN, phy_ok)))

        # 4) 端到端 RF_RX_TASK_FN (0x0800A954, 2B 对齐 rx_buf=0x20000206) 真实 pack_secure_frame 全套攻防验证
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_HOOK_CODE, UC_PROT_ALL, UcError
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

        ar_ram = bytearray(want_ar_mem)
        mpwr_ram = bytearray([0x20] * 6)
        od11_ram = bytearray([0])

        def _run_rx_frame(wire: bytes, key_mode: int, mode_b: int = 2, state_b: int = 0,
                          ch_idx: int = 5, rf_id: int = 37, ext_grp: int = 6) -> dict:
            uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
            uc.mem_map(0x08000000, 0x20000, UC_PROT_ALL)
            uc.mem_map(0x20000000, 0x4000, UC_PROT_ALL)
            uc.mem_write(BASE, patched)
            for a in (HELPER_REG_WRITE, HELPER_STROBE, HELPER_DELAY,
                      0x0800C554, 0x0800BA40, 0x08006064, CC_RXPKT_FN):
                uc.mem_write(a, bytes.fromhex("7047"))
            pre = {
                0x2000016E: bytes([mode_b]),
                0x200001A0: bytes([state_b]),
                RF_RX_BUF_ADDR: bytes(4),
                CUR_CH_ADDR: bytes([ch_idx]),
                SETTINGS_BASE: bytes([0, 0, 0, 0, 0, 0, rf_id, 0, key_mode, ext_grp, 0, od11_ram[0]]),
                0x2000015D: b"\x01",
                0x20000165: b"\x01",
                0x20000166: bytes([min(max(ext_grp, 1), 5)]),
                0x20000184: bytes(mpwr_ram),
                0x20000216: b"\x01",
                AR_STATE_BASE: bytes(ar_ram),
            }
            for a, b in pre.items():
                uc.mem_write(a, b)
            sent = 0x20000500
            uc.mem_write(sent, bytes.fromhex("fee7"))
            ev = {"fired": 0, "rx_len": -1, "ret": False, "err": None}

            def _rx_hook(_u, addr, _sz, _ud):
                if addr == sent:
                    ev["ret"] = True
                    _u.emu_stop()
                    return
                if addr == CC_RXPKT_FN:
                    buf_p = _u.reg_read(UC_ARM_REG_R0)
                    ln = _u.reg_read(UC_ARM_REG_R1)
                    ev["rx_len"] = ln
                    _u.mem_write(buf_p, wire[:ln].ljust(ln, b"\x00"))
                elif addr == 0x0800C554:
                    ev["fired"] += 1

            uc.hook_add(UC_HOOK_CODE, _rx_hook)
            uc.reg_write(UC_ARM_REG_SP, 0x20001800)
            uc.reg_write(UC_ARM_REG_LR, sent | 1)
            try:
                uc.emu_start(RF_RX_TASK_FN | 1, 0, 0, 30000)
            except UcError as exc:
                ev["err"] = "%s (pc=0x%08X)" % (exc, uc.reg_read(UC_ARM_REG_PC))
            if ev["err"] is None and not ev["ret"]:
                ev["err"] = "timeout"
            ar_ram[:] = uc.mem_read(AR_STATE_BASE, 33)
            mpwr_ram[:] = uc.mem_read(0x20000184, 6)
            od11_ram[:] = uc.mem_read(OD11_FLAG_ADDR, 1)
            return {
                "err": ev["err"],
                "fired": ev["fired"],
                "rx_len": ev["rx_len"],
                "atk": ar_ram[32],
                "last": struct.unpack("<4I", ar_ram[0:16]),
                "cand": struct.unpack("<4I", ar_ram[16:32]),
                "mpwr5": mpwr_ram[5],
                "od11": od11_ram[0],
            }

        r_blk = _run_rx_frame(b"\x00" * 12, key_mode=2, state_b=0x1A)
        f_fire1 = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 1, tx_id=0, channel=6, rf_id=37)
        r_ok1 = _run_rx_frame(f_fire1, key_mode=2)
        r_rep = _run_rx_frame(f_fire1, key_mode=2)
        f_bad = bytearray(antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 2, tx_id=0, channel=6, rf_id=37))
        f_bad[11] ^= 0x01
        r_tamper = _run_rx_frame(bytes(f_bad), key_mode=2)
        p_code = RF_OD11_CODE if use_od11 else max_pwr
        f_a9 = antireplay.pack_secure_frame(key, bytes([0xA9, 0x0F, 0xBC, p_code]), 100, tx_id=0, channel=6, rf_id=37)
        r_a9 = _run_rx_frame(f_a9, key_mode=2)
        f_k1 = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 6000, tx_id=0, channel=6, rf_id=37)
        f_k2 = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 6001, tx_id=0, channel=6, rf_id=37)
        r_k1 = _run_rx_frame(f_k1, key_mode=2)
        r_k2 = _run_rx_frame(f_k2, key_mode=2)
        f_tx1 = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", 5, tx_id=1, channel=6, rf_id=37)
        r_tx1 = _run_rx_frame(f_tx1, key_mode=2)
        r_compat4 = _run_rx_frame(b"\xD5\x09\x00\x00", key_mode=1)
        r_compat1a = _run_rx_frame(b"\x00", key_mode=1, state_b=0x1A)

        want_mp5 = 0 if use_od11 else p_code
        want_od = 1 if use_od11 else 0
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
                        "抗重放 RF_RX 端到端(2B对齐0x20000206): 封0x1A(%d/len=%d/ATK=%d), 合法12B(%d/ctr=%d), 重放拦(%d/ATK=%d), "
                        "篡改拦(%d/ATK=%d), 12B_0xA9(F=%d,OD=%d), KeeLoq(%d->%d), TX1(%d/ctr=%d), On4B(%d/len=%d)"
                        % (r_blk["fired"], r_blk["rx_len"], r_blk["atk"],
                           r_ok1["fired"], r_ok1["last"][0], r_rep["fired"], r_rep["atk"],
                           r_tamper["fired"], r_tamper["atk"], r_a9["mpwr5"], r_a9["od11"],
                           r_k1["fired"], r_k2["fired"], r_tx1["fired"], r_tx1["last"][1],
                           r_compat4["fired"], r_compat4["rx_len"])))

    # 9) 原厂镜像自证（同一 harness 必须还原原厂公式 + SCAL 序列 + 无 F8 hook）
    for ident in (0, 1, 5, 37, 99):
        ok, msg = _check_original(orig, ident)
        results.append((ok, msg))

    res = _uc_run_cfn_handler(orig, CFN_INC_HANDLER, 7, 0, 5)
    no_hook_ok = (not res["error"]) and res["settings"][7] == 1 and res["calls"] == []
    results.append((no_hook_ok,
                    "原厂(自证)：F8 + 改值 settings[7] 0 -> %s 且不重设同步字（calls=%s）"
                    % (res["settings"][7] if len(res["settings"]) > 7 else "?",
                       _format_calls(res["calls"]))))
    return results
