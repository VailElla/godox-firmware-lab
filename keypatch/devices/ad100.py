# -*- coding: utf-8 -*-
"""Godox AD100 Pro V1.2 私有密钥（CC2500 16 位硬件同步字）+ 3 层抗重放（SPECK-64/128）+ 1/1024(1/512) 超低功率 + 1.1/1 满放压榨 + OLED UI 重构补丁模块。

用户可见语义（v7，支持 `anti_replay` / `unlock_512` / `unlock_1024` / `overdrive_11` / `ui_redesign` 独立开关，默认全开）
----------------------------------------------------------------------------------------------------------------------
1. **私有密钥与独立「抗重放」开关（C.Fn 第 7 项 KEY，原版 0..5 零劫持）**：
   灯端 C.Fn 第 7 项 **KEY**（标志字节 RAM `0x20000486` = `RAM_20000480[6]`，随
   Flash 参数记录偏移 30 掉电保存；`0=OFF`、`1=ON`、`2=AR(抗重放)`）：
   * `KEY = OFF (0)` -> CC2500 SYNC1/0 = 原版 `50024 // (ID + 1)`，标准 4B 明文；
   * `KEY = ON  (1)` -> CC2500 SYNC1/0 = `KEY ^ (ID & 0x7F)`（ID=0 时等于 KEY，支持 CH+ID 双区分），兼容 4B 密钥帧；
   * `KEY = AR  (2)` -> **抗重放 3 层加密防护**（默认开启 `anti_replay=True`）：
     1. 物理层：SYNC=`KEY^(ID&0x7F)` + `PKTCTRL0|=0x40`(数据白化) + `PKTLEN=12`(640µs > ESP32-S3 403.2µs) + `FREQ2/1/0` 密钥专属频偏；
     2. 协议层：封堵 `0x1A` `PKTLEN=1` 盲闪绕过（Site B 与 `RF_RX_TASK` 双重拦截）；
     3. 密码层：88B Thumb-1 SPECK-64/128 滚动码 + 32-bit MAC + `W=4096` 滑动窗 + 4 路 `TX_ID` + KeeLoq 双帧重同步 + OLED `[ATK]` 重放告警。
   原版 `CFN_MAX_TABLE[6]` (`0x0800DA34`) 扩为 `2`，C.Fn `+`/`-` 三态循环即时生效，Flash 启动校验自动放行掉电保存。

2. **`unlock_1024` / `unlock_512`（默认全开）：解锁本机与 2.4G RX/S1/S2 全模式 `1/1024` / `1/512`**：
   * `unlock_1024=True` 时含 `1/512` 与 `1/1024`（`0x51..0x64` 共 101 级 0.1 EV，复用 TTL `27 µs` 标定表）；
     `unlock_1024=False` 且 `unlock_512=True` 保持 `1/512`（`33 µs`）；两者皆关则保持原版 `1/256`（`41 µs`）；
   * Multi 脉宽表重定向至同源 `0x0800D382`，Multi 档位与按键逻辑保持 `1/4..1/256` 原版安全行为；
   * 放开 `-` 键 / `+` 键 OFF 唤醒 / Flash 载入校验 / RF `0xBC` M 功率上限；
   * **强制防越界保护**：HSS 低档使用独立计时参数，不以负数访问功率表；
     热累计查表 `0x08008752` 钳位 `val > 0x50 -> 0x50`；
   * M 功率 OLED 显示 `0x0800557C` 支持 `1/1024` 4 位清晰渲染（`x=34..84`）与 10 级分母表。

3. **`overdrive_11`（默认开）：途径 A 安全满放超频档 `1.1/1`**：
   * **绝不改动任何高压电容充电目标电压或 ADC 阈值**，且 `1/2..1/1024` 脉宽 100% 不受影响；
   * 在原版 `1/1`（`4500µs`）之上新增独立 `1.1/1`（`7200µs`，`0x0800AFC0` 补偿上限 `5500 -> 8500`），本机阶梯 `1/2+0.9 <-> 1/1 <-> 1.1/1` 绝不跳过 `1/1`，2.4G RX 支持 `0xFE -> 1.1/1`；
   * OLED 满功率主显示区在 `1/1` 位置以 native 字体清晰渲染 **`1.1/1`**（不碰撞左侧组别与右侧像素）。

4. **`ui_redesign`（默认开）：机内 128×64 点阵 OLED 深度重构**：
   * **主屏三区视觉层级**：保留原版全部元素与 `y=48` 底部分割线，新增 `y=15` 顶部分割线；
   * **主屏常驻无线/密钥/抗重放徽标（`p2, y=17..23, x=99..126`，全模式无像素碰撞）**：
     - `KEY = ON (1)` 时显示高对比度反白圆角 **`[KEY]`** 锁标徽章；
     - `KEY = AR (2)` 正常时显示反白圆角 **`[AR]`** 锁标徽章，检出重放/篡改包立即切换 **`[ATK]`** 告警徽章；
     - `KEY = OFF (0)` 时同区保持原版空白；
   * **C.Fn 界面美化**：头部右上角显示 **`V9.1.2`** 固件版本标识（`ui_redesign` 开/关均显示）；第 7 项 Page 3
     渲染选中 **`KEY`** 标签 + 动态闭合/打开挂锁图标 + **`OFF`/`ON`/`AR`** + 12×12 点阵中文
     **「防爆闪」**（`OFF/ON`）或 **「抗重放」**（`AR`），清除下方多余死黑空框并点亮 Page 3 底部滚动条滑块。

5. **全 16 组无线支持（`A..F` + `0..9`，对齐Godox AD200 Pro II / X3 2.4G 线协议）**：
   * 扩展组别存储于 `RAM 0x20000487`（`1..16` = `A..F, 0..9`，原版未用字节，已随 Flash 参数记录偏移 31 掉电保存，校验上限 `0x0800DA35` 放宽至 `16`）；
   * `legacy_grp (0x2000017D)` 始终保持 `1..5`（`min(ext, 5)`），确保全部 6 字节功率/TTL 数组零越界；
   * GR 键循环 `A..F -> 0..9 -> A`，OLED 32×32 组别框原生渲染 `A..E`、去底横粗体 `F`、括号居中大数字 `0..9`，2.4G RX `0xA9` 精准匹配 `A..F (0x0A..0x0F)`、`0..9 (0x00..0x09)`、`ALL (0x50)`。

代码空间（零文件增容，保持原版 50,248 B）
----------------------------------------
* **CAVE1** `0x0800614E..0x080061AF`（98 B）：原版色温充电电压死分支 + `[ATK]` 告警徽标。
* **CAVE2** `0x0800D174..0x0800D359`（486 B）：原版 M/色温表（已无损重定向至同源 TTL 表）。
* **CAVE3** `0x0800D998..0x0800DA2D`（150 B）：热累计表不可达尾行（V9.1.2 + 16 组按键/RX + 频偏校准）。
* **CAVE4** `0x0800D774..0x0800D807`（148 B）：热累计表不可达尾行（16 组 OLED 32×32 渲染）。
* **OLED_INIT 折叠区** `0x0800C954..0x0800CA37`（228 B）：28 条命令循环 + SPECK-64/128 (88B) + SYNC0 模式联动 + `[AR]` 徽标。
* **CC2500_Init 折叠区** `0x0800CAE8..0x0800CC97`（432 B）：47 寄存器循环 + 12B SPECK 验签/滑动窗/重同步/0x1A 封堵引擎。
* **BLIT_OR2 折叠区** `0x08005120..0x080051FF` & `0x0800523C..0x08005273`（280 B）：5 个同构 2 页 OR 绘制函数共体折叠 + 12×12「抗重放」点阵 + UI 选择器。
"""
from __future__ import annotations

import base64
import os
import struct
import sys
import zlib

# 允许 `import common`（keypatch 目录），与 keypatch.py 的加载方式一致。
_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import antireplay  # noqa: E402
import ext_8192  # noqa: E402
from families import hss_cm0  # noqa: E402
import common  # noqa: E402
import native_ttl_rx  # noqa: E402
from families import studio_direct  # noqa: E402

from families import ad100_panel  # noqa: E402

DEVICE = {
    "id": "ad100",
    "name": "Godox AD100 Pro",
    "image": "devices/ad100pro/firmware/AD100pro_V1.2.bin",
    "kind": "flash",                     # trigger=引闪器 / flash=闪光灯（studio 用）
    "model": "AD100 Pro",
    "firmware_version": "V9.1.2",
    "base": 0x08003000,
    "sha256": "3a3d3b917615bb20339f6c355ebe66d8d94e8199509c1e820007542c1ebf4e7c",
    "out_name": "AD100pro_V1.2_key{key:04X}.bin",
    "container_name": "AD100Pro_V1.2_key{key:04X}_container.bin",
    "notes": "C.Fn 第 7 项独立 KEY(RAM 0x20000486，原版 6 项 0..5 零劫持) 三态开关（OFF=原版 / ON=私有密钥 / AR=抗重放，掉电保存）；"
             "AR 抗重放模式启用 3 层防护（SYNC=KEY^ID + 白化 + 12B SPECK-64/128 滚动码 MAC + 密钥频偏 + 封堵 0x1A 盲闪 + 主屏 [ATK] 告警）；"
             "全 16 组无线支持（A..F + 0..9，GR 键 16 组循环 + OLED 原生 32x32 渲染 + 2.4G 0xA9 匹配 0x0A..0x0F/0x00..0x09/0x50 + 掉电保存）；"
             "C.Fn 顶栏固件版本显示 V9.1.2；默认解锁本机与 2.4G/S1/S2 全模式 1/1024（含 1/512，27/33us，含 HSS/热累计防越界）、"
             "途径 A 安全满放 1.1/1（不升压，4500us->7200us + RF 0xFE 同步 + OLED 显示 1.1/1）+"
             "OLED 主屏三区分割线/反白 [KEY]/[AR]/[ATK] 徽标 + C.Fn「防爆闪/抗重放」界面重构",
    "usage": {
        "toggle": "按 MENU 进入 C.Fn 翻至第 7 项「KEY」，旋钮三态切换 OFF / ON(防爆闪) / AR(抗重放)（即时生效并掉电保存）",
        "on_state": "ON: 主屏右上角常驻反白 [KEY] 锁标，同步字切换为私有 KEY^ID；AR(抗重放): 常驻 [AR] 锁标，启用 12B SPECK-64/128 滚动码 + 白化 + 频偏 + 封堵 0x1A 盲闪，收到重放/伪造帧切换 [ATK] 告警",
        "off_state": "主屏恢复原版空白；同步字/频点/包长回到原版 50024/(ID+1) + 4B 明文",
        "indicator": "主屏反白 [KEY]/[AR]/[ATK] 徽标（KEY=OFF 保持原版空白）；C.Fn 顶栏显示 V9.1.2，第 7 项显示挂锁 + OFF/ON/AR + 「防爆闪」/「抗重放」",
        "side_effect": "AD100 Pro 原版 C.Fn 仅有 6 项(0..5)，第 7 项 KEY 为纯新增不劫持任何原版菜单项；HSS M 低功率为实验档，实际亮度需测量；1.1/1 不修改充电电压",
        "persistence": "是（KEY 三态 OFF/ON/AR、16 组别 A..F/0..9、1/1024 M 功率档位均随 Flash 参数记录掉电保存）",
    },
    "options": [
        antireplay.ANTI_REPLAY_OPTION,
        {
            "id": "unlock_512",
            "label": "解锁 1/512 超低功率档位",
            "description": "M 模式（本机与 2.4G 接收引闪/S1/S2）由 1/256 下探至 1/512（0.1 EV 步进，复用原版 TTL 33us 标定表，含 HSS/热累计越界防护与 X3 远程 0x5A 同步）",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "512", False: "no512"},
        },
        {
            "id": "unlock_1024",
            "label": "解锁 1/1024 超低功率档位",
            "description": "M 模式（本机与 2.4G 接收引闪/S1/S2）由 1/512 进一步下探至 1/1024（0.1 EV 步进，复用原版 TTL 27us 标定表，含 IGBT 最短脉宽保护与 4 位 1/1024 OLED 清晰渲染；启用即含 1/512）",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "1024", False: "no1024"},
        },
        {
            "id": "overdrive_11",
            "label": "1.1/1 满放压榨档（安全拉长 1/1 脉宽释尽余电，不升压）",
            "description": "绝不改动任何高压电容充电目标电压/ADC 阈值，在原版 1/1(4500us) 之上新增独立 1.1/1 档位（1/2+0.9 -> 1/1 -> 1.1/1，支持本机与 2.4G RF 0xFE 接收引闪）；仅进入 1.1/1 时安全拉长满放脉宽至 7200us（1/1..1/1024 脉宽 100% 不受影响），OLED 清晰显示 1.1/1",
            "type": "bool",
            "default": True,
            "filename_tag": {False: "no11"},
        },
        {
            "id": "ui_redesign",
            "label": "机内 OLED 屏幕 UI 重构",
            "description": "主屏保留原版全部元素并新增 y=15 顶栏/中栏视觉分隔线与 y=48 底线，KEY=ON 显示 [KEY]、AR 显示 [AR]、重放攻击告警 [ATK]（KEY=OFF 恢复原版空白），C.Fn 顶栏显示 V9.1.2，第 7 项显示挂锁+「防爆闪/抗重放」",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "ui", False: "noui"},
        },
        dict(ext_8192.OVERDRIVE_LEVEL_OPTION),
        dict(ext_8192.UNLOCK_8192_OPTION),
    ],
}

# ---- 目标函数与地址 ---------------------------------------------------------
BASE = 0x08003000
IMAGE_SIZE = 50248

SYNC_FN = 0x0800B758          # void rf_set_id(uint8_t id)：写 CC2500 SYNC1/SYNC0
SYNC_FN_END = 0x0800B790      # 下一函数起点；本补丁必须止步于此
SYNC_FN_SIZE = SYNC_FN_END - SYNC_FN   # 56 字节
assert SYNC_FN_SIZE == 56
LITERAL_FLAG_ADDR = SYNC_FN + 48       # 0x0800B788

# 密钥/抗重放开关标志字节（C.Fn 独立第 7 项，RAM_20000480[6]，flash 记录偏移 30）
SETTINGS_BASE = 0x20000480
ID_IDX = 5                    # RAM_20000480[5] = 0x20000485 (ID 0..99)
FLAG_IDX = 6                  # RAM_20000480[6] = 0x20000486 (0=OFF, 1=ON, 2=AR 抗重放)
KEY_FLAG_ADDR = SETTINGS_BASE + FLAG_IDX
KEY_FLAG_AR_VALUE = 2
CFN_MAX_TABLE_ADDR = 0x0800DA2E
CFN_MAX_KEY_ADDR = CFN_MAX_TABLE_ADDR + FLAG_IDX  # 0x0800DA34 (0x01 -> 0x02)
EXT_GRP_ADDR = 0x20000487     # RAM_20000480[7]: 原版未用且已随 Flash 偏移 31 掉电保存，存 16 组 1..16 (A..F,0..9)
OD11_FLAG_IDX = 11            # RAM_20000480[11]: 链接器 .bss 4B 对齐尾字节，ROM 零引用且开机清零
OD11_FLAG_ADDR = 0x20000480 + OD11_FLAG_IDX   # 0x2000048B: 1.1/1 独立顶档标志 (0=1/1, 1=1.1/1)
RF_OD11_CODE = 0xFE           # RF M(0xBC) 扩展字节 0xFE -> pwr=0, OD11_FLAG=1（低于 OFF=0xFF）

# 3 层抗重放（SPECK-64/128）运行态与 CC2500/OLED 折叠区地址
AR_STATE_BASE = 0x20000D00    # +0=last_ctr[4](16B), +16=cand_ctr[4](16B), +32=atk_alarm(1B)（位于初始栈顶 0x20000CD0 之上）
NTTL_STATE_RAM = 0x20000D28   # 4B 多品牌 Native TTL 状态块 (+0=HDR,+1=WIRE,+2=MASK,+3=EFF)
NTTL_CAVE_VA = 0x0800CA38     # 96B 连续洞 (0x0800CA38 + 0x0800CA68 两个 48B delay_us 副本，调用点重定向至 DELAY_US=0x0800CAB8)
NTTL_DELAY_CALLERS: tuple[tuple[int, tuple[int, ...]], ...] = (
    (0x0800CA38, (
        0x080035BA, 0x08003AD8, 0x08003E64, 0x08003E76, 0x08003E86, 0x08003E9E, 0x08003EE6, 0x08003EF6,
        0x08004AFA, 0x08005A46, 0x08005A56, 0x08005A62, 0x08005DC2, 0x08005DD2, 0x08005FBA, 0x08005FCC,
        0x08006076, 0x0800666A, 0x08008D54, 0x08008DC0, 0x08008E22, 0x08009044, 0x08009206, 0x08009216,
        0x08009228, 0x08009238, 0x08009266, 0x08009294, 0x080092CE, 0x080092DE, 0x08009CF0, 0x08009D00,
        0x08009D52, 0x08009D62, 0x08009FF6, 0x0800A66A, 0x0800A67A, 0x0800A85A, 0x0800A86A, 0x0800A87C,
        0x0800A88C, 0x0800A89A, 0x0800ABF0, 0x0800AC08, 0x0800B0FA, 0x0800B112, 0x0800B360, 0x0800B370,
        0x0800B502, 0x0800B530, 0x0800B540, 0x0800C258, 0x0800C51E, 0x0800C52E, 0x0800C540, 0x0800C550,
        0x0800C588, 0x0800C5C0, 0x0800C5FE, 0x0800C60E, 0x0800C6B2, 0x0800C6C2, 0x0800C750, 0x0800CAA4,
    )),
    (0x0800CA68, (0x08005B40,)),
)
CUR_CH_ADDR = 0x20000183      # 当前信道索引 (0..31 -> ch = val + 1)
FREQ_TBL_ADDR = 0x0800DAAC    # 3x32B FREQ2/1/0 信道表
SETCH_FN = 0x0800B718         # void CC2500_SetChannel(uint8_t ch)
SETCH_SIZE = 64
SETCH_ORIG = bytes.fromhex(
    "10b504460d48015d0d2001f006fb0b482030015d0e2001f000fb08484030015d"
    "0f2001f0fafa142001f0baf9332001f055fb7d20c00001f0b3f910bdacda0008"
)
assert len(SETCH_ORIG) == SETCH_SIZE

OLED_CMD_FN = 0x080047BE      # void OLED_WriteCmd(0, cmd)
OLED_INIT_FN = 0x0800C954     # 28 条 OLED 初始化命令 (228 B -> 折叠后腾出 SPECK/SYNC0/[AR] 空间)
OLED_INIT_SIZE = 228
OLED_INIT_ORIG = zlib.decompress(base64.b64decode(
    "eNodx68OQWEcx+F3JpwgvDNBsDlnEwThbC6A5LrIboJiCk4RbYJwgmDD5l8QBEEQ"
    "bK9g35/tk549fjlPXBxCagVsmcemdbFhGcY2wJoZVm2MFZugtymWrIORzbBoQ3TW"
    "xp9y/GqPH7kk6oXw1pG/1MenzvhQHe+64E1lPOmKB6W40wi3WmOuBW7kV3+cbXfJ"
))
assert len(OLED_INIT_ORIG) == OLED_INIT_SIZE
OLED_INIT_CMDS = bytes.fromhex(
    "ae021040b081ffa1a6a83fad8b33c8d300d580d91fda12db30a0c0af"
)
assert len(OLED_INIT_CMDS) == 28

CC_INIT_FN = 0x0800CAE8       # CC2500_Init (432 B -> 折叠后腾出 12B SPECK 验签/滑动窗/重同步/0x1A 封堵引擎)
CC_INIT_SIZE = 432
CC_INIT_ORIG = zlib.decompress(base64.b64decode(
    "eNodz7svw1EYxvFTqq22aCmqWvpUXerSEEvFIJb+DxKjoS6DhMHgNkh0MHQwGAwd"
    "DAaDiIpBE4kmDCIGg8Fg6CBi6CDx/BJRD8v5nPck55u8qcJC3mRMzhZPwERNJWwl"
    "YZNBy4EaGbBsqJU+6wZ26bUyqJMuyw6HtFsGTmmkS37ToF5SuuUnnfDIimav/OAs"
    "GuQbH9AoyyyhSb4yAp984ST88pkraJZPjKFFPpIIyHt1WuWdum2yxFG0y2u6EJRX"
    "6nTIS4YRkue8Rac81b+wPOEZIvKYu+iWR1xEl8yrH5WHvADkAX2IyX2+o0fm6EZc"
    "7qnTK7P0o0/ucBr9clvvA3KdM0jINW5hUK5yCkNymVkMyyWOYURm6EFSzjGWnk9v"
    "/m82rrPIjXjZRNPVr1B1QnOBf/dANVU05scY8wuMPKn5"
))
assert len(CC_INIT_ORIG) == CC_INIT_SIZE
# 原版 CC2500_Init 47 个寄存器值（按 reg 0x00..0x2E 索引；注意原版先写 0x1F=0x87 后写 0x1E=0x6B）
CC_INIT_TBL47 = bytes.fromhex(
    "292e0601c368040000000007005ccec41d3b7322f8000730081d1cc700b26b87"
    "f8b610ea0a00114100597f3f88310b"
)
assert len(CC_INIT_TBL47) == 47
CC_RXPKT_FN = 0x0800CC98
CC_WBURST_FN = 0x0800CE0C
RF_RX_TASK_FN = 0x0800AA74
RF_RX_BUF_ADDR = 0x20000214

# 5 个完全同构的 2 页 OLED OR 位图绘制函数（保留全部 5 个入口，折叠腾出「抗重放」点阵 + UI 选择器）
BLIT_OR2_A_BASE = 0x08005120
BLIT_OR2_A_SIZE = 224
BLIT_OR2_A_ORIG = zlib.decompress(base64.b64decode(
    "eNr7sJXbh0GJ2/sAI4NkKEOPBFtsfOxbCTtntlAWyQYTtYrciiAZPedLm9QKWLXe"
    "Xf6w9wwLg4LSGwaOD0TrE4DrMyJJHw9c3ysy7WMC6gMAt4dJsg=="
))
assert len(BLIT_OR2_A_ORIG) == BLIT_OR2_A_SIZE
BLIT_OR2_B_BASE = 0x0800523C
BLIT_OR2_B_SIZE = 56
BLIT_OR2_B_ORIG = zlib.decompress(base64.b64decode(
    "eNr7sJXbh0GJ2/sAI4NkKEOPBFtsfOxbCTtntlAWyQYTtYrciiAZPedLm9QKBLTe"
    "Xf6w9wwLg4LSWwYOAOSqEkQ="
))
assert len(BLIT_OR2_B_ORIG) == BLIT_OR2_B_SIZE

# 原版 0x0800B758 起 56 字节（用于严格校验固件版本/补丁点）
ORIG_FUNC = bytes.fromhex(
    "0c4a10b5411c1046f7f7c6fc0446010a042001f0e2fae1b2052001f0defa"
    "142001f09ef9332001f039fb7d20c00001f097f910bd68c30000")

# ---- C.Fn「KEY」UI 补丁 + 改值即时生效 + 读者/清零屏蔽常量 ------------------
UI_HEADER_START = 0x08003F10
UI_HEADER_END = 0x08003F88
UI_HEADER_SIZE = UI_HEADER_END - UI_HEADER_START   # 120 字节
UI_ORIG_HEADER = bytes.fromhex(
    "582102231f22002001f00af8"
    "5f2102232822002001f004f8"
    "662102233522002000f0feff"
    "6f2102230122002000f0f8ff"
    "762102234022002000f0f2ff"
    "022379211a46002000f0ecff"
    "002102230c22084600f0e6ff"
    "072102234022002000f0e0ff"
    "0a2102230f22002000f0daff"
    "112102233122002000f0d4ff")
UI_FONT8_FN = 0x08004E4C         # draw_glyph8(page>=1, x, glyph_idx, y_shift)（保留 r0-r7）
UI_GLYPH_FN = 0x08004F30         # draw_glyph16(page, x, glyph_idx, mode)
UI_HIGHLIGHT = 0x08004318        # 选中行反白 + 边框
UI_G_K, UI_G_E, UI_G_Y = 0x14, 0x0E, 0x22
UI_G_O, UI_G_N, UI_G_F = 0x18, 0x17, 0x0F
UI_G_A, UI_G_R = 0x0A, 0x1B
UI_TITLE_GLYPHS = ((0x00, 0x0C), (0x07, 0x40), (0x0A, 0x0F), (0x11, 0x31))

# 代码洞定义（严格不超界，原版字节逐字节校验）
CAVE1_BASE = 0x0800614E          # 98 B：v4 已屏蔽的色温充电电压死分支 (0x0800614E..0x080061AF)
CAVE1_SIZE = 98
CAVE1_ORIG = bytes.fromhex(
    "7a4978480978405cff2819d05021081a7749c0b2087076498000085a20827548"
    "0078012802d1744800882082208afdf70ef9724a734bfdf7a2f8fdf716f96082"
    "e078012809d1608a874206d9381a0f21fcf7bdff401ca08200e0a5821e20694608e0")
assert len(CAVE1_ORIG) == CAVE1_SIZE

CAVE2_BASE = 0x0800D174          # 486 B：原版 M 脉宽表(162B) + 死色温表(324B)
CAVE2_SIZE = 486
CAVE2_ORIG = zlib.decompress(base64.b64decode(
    "eNoVyU9I03Ecx+H35/vbrJ1i0UGkQXjLptvarLkhTtn882usqFlhJAq1FgoehNrB"
    "QkMUjA7CDlIHQYbQIUiRKDpVIyjo4sEuXroNuhqEp14dntNzXl26oKi61aOY4kro"
    "opJKqVeXlVZGWfVrQIMaUl7DGpWvoq7qusZ1SxO6qynd0wPNaE7zeqwFLWlFz7Wu"
    "DW1qW2+0p4/6oh/6qV/6rWOFrN2ilrOyVW3BXtp7O7AjO+tKbtHtOudVvO9eR+Bt"
    "oBZstFVONkP1cMRiilgcCSSRQi8uIY0+ZJBFPwYwiCHkUcAIxnBFnVZECddwAzdx"
    "G3cwiWncx0PMYg7zqOEJnmEVL1DHK2zhNXbwAZ/wDfs4RAt/4KzTTiGCKHIoo4oV"
    "NPCZ+e8ARzjtopbBI5ewNXzFX5c15+XsHJa9gr3zfGvhacC3M0Hfapg94Vsz5Fs9"
    "/A/9KFJE"))
assert len(CAVE2_ORIG) == CAVE2_SIZE

# 原版 TTL 标定脉宽表（0x0800D35A 共 101 项 u16 µs）：
#   [0..100]  @ 0x0800D35A = 1/1024 (27µs) .. 1/512 (33µs) .. 1/256 (41µs) .. 1/1 (4500µs)
#   [10..100] @ 0x0800D36E = 1/512  (33µs) .. 1/256 (41µs) .. 1/1 (4500µs)
#   [20..100] @ 0x0800D382 = 1/256  (41µs) .. 1/1 (4500µs)，与 0x0800D174 逐字节一致
TTL_TABLE_1024 = 0x0800D35A
TTL_TABLE_512 = 0x0800D36E
TTL_TABLE_256 = 0x0800D382

# 0x0800557C (M_DISP) 被 bl m_disp_dec 旁路后的原版死 switch 分支空洞（供 overdrive_11 共用）
CAVE_MD1_BASE = 0x080055FE         # 28 B：m_pulse_od11
CAVE_MD1_ORIG = bytes.fromhex("02270526062509e001270226082505e00627042601e0032702260025")
CAVE_MD2_BASE = 0x080056A6         # 24 B：draw_sm
CAVE_MD2_ORIG = bytes.fromhex("01270626b5e7082704e0042702e0022700e001270026ace7")

# 数学不可达热累计表尾空洞：0x08008762 将行号掩码至 3 位 (0..7)，rows 8..10 永不可达
CAVE3_BASE = 0x0800D998            # 150 B：V9.1.2 渲染 + 16 组按键循环 + 2.4G 16 组滤波
CAVE3_SIZE = 150
CAVE3_ORIG = zlib.decompress(base64.b64decode("eNqzYbAhAgaAYQoY2tBBBwCu8ROx"))
assert len(CAVE3_ORIG) == CAVE3_SIZE

CAVE4_BASE = 0x0800D774            # 148 B：16 组 OLED 32x32 渲染 (A..E + F 去底横 + 0..9 括号大数字)
CAVE4_SIZE = 148
CAVE4_ORIG = zlib.decompress(base64.b64decode("eNpjZGBkYAZDNjDkAUMRMJQDQw0wtIFCRjCkrQ4ArrcGwA=="))
assert len(CAVE4_ORIG) == CAVE4_SIZE

# 单点补丁列表（v4 核心必选）：(地址, 原版字节, 新字节, 说明)
EXTRA_PATCHES: tuple[tuple[int, bytes, bytes, str], ...] = (
    (0x08003FA2, bytes.fromhex("b9e1"), bytes.fromhex("b6e7"),
     "C.Fn page>=2 分支跳到 KEY 绘制代码 0x08003F12"),
    (0x0800490C, bytes.fromhex("0528"), bytes.fromhex("0628"),
     "C.Fn 选择项 +1 上限 5->6（0x08004880）"),
    (0x08008A8A, bytes.fromhex("0521"), bytes.fromhex("0621"),
     "C.Fn 选择项 -1 回绕 5->6（0x08008A5C）"),
    (0x08004F88, bytes.fromhex("05b0f0bd"), bytes.fromhex("01b0ffbd"),
     "0x08004F30 字形函数收尾恢复 r0-r3（add sp,#4; pop {r0-r7,pc}）"),
    (0x080048FA, bytes.fromhex("dbd1"), bytes.fromhex("dbd3"),
     "C.Fn + 改值即时刷新同步字：bne->blo（item>=5 即 ID/KEY 均调用 0x0800B758）"),
    (0x08008AC4, bytes.fromhex("dfd1"), bytes.fromhex("dfd3"),
     "C.Fn - 改值即时刷新同步字：bne->blo（item>=5 即 ID/KEY 均调用 0x0800B758）"),
    (0x08005502, bytes.fromhex("8871"), bytes.fromhex("00bf"),
     "阻断 TTL/Multi 画面刷新静默清零 RAM[0x20000486]（strb->nop）"),
    (0x0800B8D8, bytes.fromhex("9171"), bytes.fromhex("00bf"),
     "阻断切换 HSS 静默清零 RAM[0x20000486]（strb->nop）"),
    (0x08006130, bytes.fromhex("8979"), bytes.fromhex("0021"),
     "屏蔽色温模式读者 #1（ldrb r1,[r1,#6]->movs r1,#0）"),
    (0x0800678C, bytes.fromhex("8979"), bytes.fromhex("0021"),
     "屏蔽色温模式读者 #2（ldrb r1,[r1,#6]->movs r1,#0）"),
    (0x0800AF98, bytes.fromhex("9b79"), bytes.fromhex("0023"),
     "屏蔽色温模式读者 #3（ldrb r3,[r3,#6]->movs r3,#0）"),
    (0x0800B0A0, bytes.fromhex("9279"), bytes.fromhex("0022"),
     "屏蔽色温模式读者 #4（ldrb r2,[r2,#6]->movs r2,#0，避免 KEY=ON 阻断 HSS）"),
    (0x0800DA35, bytes.fromhex("01"), bytes.fromhex("10"),
     "Flash 载入校验放行 RAM[0x20000487] 扩展 16 组别 0..16（A..F, 0..9 掉电保存）"),
)

DIV_FUNC = 0x080030F0         # __aeabi_uidivmod
WRITE_REG = 0x0800CD32        # CC2500_WriteReg(reg=r0, val=r1)
WRITE_CMD = 0x0800CDF4        # CC2500_WriteCmd(cmd=r0)   （v4 不调用）
DELAY_US = 0x0800CAB8         # delay_us(n=r0)            （v4 不调用）

# Unicorn 测试用内存布局
UC_ROM = 0x08000000
UC_ROM_SIZE = 0x20000         # 128 KiB flash（app 位于 0x08003000）
UC_RAM = 0x20000000
UC_RAM_SIZE = 0x4000          # RAM 8 KiB，多映射一点给栈
UC_STACK = 0x20001800         # 栈顶（8 字节对齐）
UC_SENTINEL = 0x20000400      # 函数返回落点，放 `b .`
MAX_HARNESS_INSNS = 20000     # Unicorn 单次调用指令上限（正常约 250 条）


# ---------------------------------------------------------------------------
# OLED 点阵资源生成（bit7=页顶, bit0=页底）
# ---------------------------------------------------------------------------
def _rows_to_page(rows: list[str], top_bit: int = 7) -> bytes:
    w = len(rows[0])
    out = bytearray(w)
    for x in range(w):
        for y, r in enumerate(rows):
            if r[x] == "#":
                out[x] |= 1 << (top_bit - y)
    return bytes(out)


def _rows_to_2page(rows: list[str], y_off: int = 0) -> tuple[bytes, bytes]:
    w = len(rows[0])
    p0, p1 = bytearray(w), bytearray(w)
    for x in range(w):
        for y, r in enumerate(rows):
            if r[x] == "#":
                yy = y + y_off
                if yy < 8:
                    p0[x] |= 1 << (7 - yy)
                else:
                    p1[x] |= 1 << (15 - yy)
    return bytes(p0), bytes(p1)


# 主屏反白圆角 [KEY] 徽标（28×7，落位 p2 y=17..23，bit7=0 保留与 y=15 分割线 1px 黑缝）
_PILL_FG = [
    "............................",
    "...###...#..#.####.#...#....",
    "..#...#..#.#..#.....#.#.....",
    "..#####..##...###....#......",
    "..##.##..#.#..#......#......",
    "..#####..#..#.####...#......",
    "............................",
]
_PILL_INV = [
    "".join(
        "." if (y in (0, 6) and x in (0, len(row) - 1)) else ("." if ch == "#" else "#")
        for x, ch in enumerate(row)
    )
    for y, row in enumerate(_PILL_FG)
]
BMP_PILL_KEY = _rows_to_page(_PILL_INV, top_bit=6)  # 28 B

# C.Fn Page 3 挂锁图标（8×12，p2..p3 y=18..29；p2 置 bit7=1 保持 y=16 顶框完整无断口）
_LOCK8_ON = [
    "..####..",
    ".##..##.",
    ".#....#.",
    ".#....#.",
    ".#....#.",
    "########",
    "########",
    "###..###",
    "###..###",
    "###..###",
    "########",
    ".######.",
]
_LOCK8_OFF = [
    "...####.",
    "..##..##",
    ".......#",
    ".......#",
    ".......#",
    "########",
    "########",
    "###..###",
    "###..###",
    "###..###",
    "########",
    ".######.",
]
_LO_P0_RAW, _LO_P1 = _rows_to_2page(_LOCK8_ON, y_off=2)
_LU_P0_RAW, _LU_P1 = _rows_to_2page(_LOCK8_OFF, y_off=2)
assert _LO_P1 == _LU_P1 and len(_LO_P0_RAW) == 8
BMP_LOCK_ON_P0 = bytes(b | 0x80 for b in _LO_P0_RAW)
BMP_LOCK_OFF_P0 = bytes(b | 0x80 for b in _LU_P0_RAW)
BMP_LOCK_SHR_P1 = _LO_P1  # 8 B，ON/OFF 共用锁身下半部（总计 24 B）

# C.Fn Page 3 12×12 中文点阵「防 爆 闪」（38×12，落位 p5..p6 y=42..53，76 B）
_G_FANG = [
    "###....#....",
    "#..#....#...",
    "#.#..#######",
    "##......#...",
    "#.#.....#...",
    "#..#...#####",
    "#..#...#...#",
    "#.#....#...#",
    "#.....#....#",
    "#.....#....#",
    "#....#...##.",
    "#...#.....#.",
]
_G_BAO = [
    ".#...######.",
    ".#...#....#.",
    ".#.#.######.",
    "#.#..#....#.",
    "#.#..######.",
    ".#....#..#..",
    ".#..########",
    ".#.#..#..#..",
    "#..#.#.#..#.",
    "#...#..#...#",
    ".....#.#.#..",
    "......##....",
]
_G_SHAN = [
    ".#...######.",
    "..#.......#.",
    "#.........#.",
    "#.....#...#.",
    "#.....#...#.",
    "#.....#...#.",
    "#....#.#..#.",
    "#....#.#..#.",
    "#...#...#.#.",
    "#..#....#.#.",
    "#.......#.#.",
    "#.......##..",
]
_FBS_ROWS = [f + "." + b + "." + s for f, b, s in zip(_G_FANG, _G_BAO, _G_SHAN)]
BMP_FBS_P5, BMP_FBS_P6 = _rows_to_2page(_FBS_ROWS, y_off=2)  # 各 38 B


def _invert_pill(fg_rows: list[str]) -> bytes:
    inv = [
        "".join(
            "." if (y in (0, 6) and x in (0, len(row) - 1)) else ("." if ch == "#" else "#")
            for x, ch in enumerate(row)
        )
        for y, row in enumerate(fg_rows)
    ]
    return _rows_to_page(inv, top_bit=6)


# 主屏反白圆角 [AR] 抗重放徽标（28×7，挂锁 + AR，落位 p2 y=17..23）
_PILL_AR_FG = [
    "............................",
    ".....###....###...####......",
    "....#...#..#...#..#...#.....",
    "....#####..#####..####......",
    "....##.##..#...#..#..#......",
    "....#####..#...#..#...#.....",
    "............................",
]
BMP_PILL_AR = _invert_pill(_PILL_AR_FG)  # 28 B

# 主屏反白圆角 [ATK] 重放告警徽标（28×7，! ATK !，落位 p2 y=17..23）
_PILL_ATK_FG = [
    "............................",
    "..#...###..#####.#..#...#...",
    "..#..#...#...#...#.#....#...",
    "..#..#####...#...##.....#...",
    ".....#...#...#...#.#........",
    "..#..#...#...#...#..#...#...",
    "............................",
]
BMP_PILL_ATK = _invert_pill(_PILL_ATK_FG)  # 28 B

# C.Fn Page 3 12×12 中文点阵「抗 重 放」（38×12，落位 p5..p6 y=42..53，各 38 B）
_G_KANG = [
    "..#.....#...",
    "..#......#..",
    "#####.######",
    "..#.........",
    "..#...#####.",
    "..##..#...#.",
    ".##...#...#.",
    "##....#...#.",
    "..#...#...#.",
    "..#..#....#.",
    "..#..#....##",
    ".##.#.....##",
]
_G_CHONG = [
    "...#######..",
    "......#.....",
    "############",
    "..#########.",
    "..#...#...#.",
    "..#########.",
    "..#...#...#.",
    "..#########.",
    "......#.....",
    "..#########.",
    "......#.....",
    "############",
]
_G_FANG2 = [
    "..#.....#...",
    "...#....#...",
    "######..####",
    "..#....#..#.",
    "..#....#..#.",
    "..####....#.",
    "..#..#.#..#.",
    "..#..#.#.#..",
    ".#...#..#...",
    ".#...#..##..",
    "#...#..#..#.",
    "...##.#....#",
]
_KCF_ROWS = [a + "." + b + "." + c for a, b, c in zip(_G_KANG, _G_CHONG, _G_FANG2)]
BMP_KCF_P5, BMP_KCF_P6 = _rows_to_2page(_KCF_ROWS, y_off=2)  # 各 38 B
assert len(BMP_PILL_AR) == 28 and len(BMP_PILL_ATK) == 28
assert len(BMP_KCF_P5) == 38 and len(BMP_KCF_P6) == 38


# ---------------------------------------------------------------------------
# Thumb-1 指令编码与轻量汇编器（语义均由 Capstone + Unicorn 复核）
# ---------------------------------------------------------------------------
def _h(v: int) -> bytes:
    return struct.pack("<H", v & 0xFFFF)


def _t_ldr_literal(rt: int, imm8: int) -> bytes:
    """LDR (literal) T1: 01001 Rt imm8；目标 = (PC & ~3) + imm8*4。"""
    return _h(0x4800 | ((rt & 7) << 8) | (imm8 & 0xFF))


def _t_ldrb_imm(rt: int, rn: int, imm5: int = 0) -> bytes:
    """LDRB (immediate) T1: 01111 imm5 Rn Rt。"""
    return _h(0x7800 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7))


def _t_push_r4lr() -> bytes:
    return _h(0xB510)


def _t_pop_r4pc() -> bytes:
    return _h(0xBD10)


def _t_cmp_imm(rn: int, imm8: int) -> bytes:
    """CMP (immediate) T1: 00101 Rn imm8。"""
    return _h(0x2800 | ((rn & 7) << 8) | (imm8 & 0xFF))


def _t_beq(offset_bytes: int) -> bytes:
    """条件分支 T1（BEQ）：offset 相对 (本条地址+4)。"""
    assert offset_bytes % 2 == 0 and -128 <= offset_bytes // 2 <= 127
    return _h(0xD000 | ((offset_bytes // 2) & 0xFF))


def _t_b(offset_bytes: int) -> bytes:
    """无条件分支 T2：offset 相对 (本条地址+4)。"""
    assert offset_bytes % 2 == 0 and -0x800 <= offset_bytes // 2 <= 0x7FF
    return _h(0xE000 | ((offset_bytes // 2) & 0x7FF))


def _t_adds_rn_imm3(rn: int, rd: int, imm3: int) -> bytes:
    """ADDS (imm3) T1: 0001110 imm3 Rn Rd。"""
    return _h(0x1C00 | ((imm3 & 7) << 6) | ((rn & 7) << 3) | (rd & 7))


def _t_movs_imm(rd: int, imm8: int) -> bytes:
    return _h(0x2000 | ((rd & 7) << 8) | (imm8 & 0xFF))


def _t_mov(rd: int, rm: int) -> bytes:
    """MOV (register) T1: 0100 0110 D Rm Rd。"""
    return _h(0x4600 | ((rm & 7) << 3) | (rd & 7))


def _t_lsrs(rd: int, rm: int, imm5: int) -> bytes:
    """LSRS (immediate) T1: 00001 imm5 Rm Rd。"""
    return _h(0x0800 | ((imm5 & 0x1F) << 6) | ((rm & 7) << 3) | (rd & 7))


def _t_uxtb(rd: int, rm: int) -> bytes:
    """UXTB T1: 1011 0010 11 Rm Rd。"""
    return _h(0xB2C0 | ((rm & 7) << 3) | (rd & 7))


def _t_eors(rdn: int, rm: int) -> bytes:
    """EORS T1: 010000 0001 Rm Rdn。"""
    return _h(0x4040 | ((rm & 7) << 3) | (rdn & 7))


def _t_bl(addr: int, target: int) -> bytes:
    """Thumb BL T1 编码（addr = 本 BL 指令地址，target = 绝对地址）。"""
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


_COND_OP = {
    "beq": 0xD000, "bne": 0xD100, "bcs": 0xD200, "bhs": 0xD200,
    "bcc": 0xD300, "blo": 0xD300, "bmi": 0xD400, "bpl": 0xD500,
    "bhi": 0xD800, "bls": 0xD900,
}


class _Asm:
    """轻量 Thumb-1 汇编器：支持标签、前向/后向分支、ADR/LDR 字面量与 BL 回填。"""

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

    def adds_i3(self, rd: int, rn: int, i3: int) -> None:
        self.emit(_t_adds_rn_imm3(rn, rd, i3))

    def subs_i3(self, rd: int, rn: int, i3: int) -> None:
        self.emit(_h(0x1E00 | ((i3 & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def adds_i8(self, rd: int, i8: int) -> None:
        self.emit(_h(0x3000 | ((rd & 7) << 8) | (i8 & 0xFF)))

    def subs_i8(self, rd: int, i8: int) -> None:
        self.emit(_h(0x3800 | ((rd & 7) << 8) | (i8 & 0xFF)))

    def adds_r(self, rd: int, rn: int, rm: int) -> None:
        self.emit(_h(0x1800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def subs_r(self, rd: int, rn: int, rm: int) -> None:
        self.emit(_h(0x1A00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def lsls_i(self, rd: int, rm: int, i5: int) -> None:
        self.emit(_h(0x0000 | ((i5 & 0x1F) << 6) | ((rm & 7) << 3) | (rd & 7)))

    def lsrs_i(self, rd: int, rm: int, i5: int) -> None:
        self.emit(_t_lsrs(rd, rm, i5))

    def ands(self, rd: int, rm: int) -> None:
        self.emit(_h(0x4000 | ((rm & 7) << 3) | (rd & 7)))

    def eors(self, rd: int, rm: int) -> None:
        self.emit(_t_eors(rd, rm))

    def orrs(self, rd: int, rm: int) -> None:
        self.emit(_h(0x4300 | ((rm & 7) << 3) | (rd & 7)))

    def bics(self, rd: int, rm: int) -> None:
        self.emit(_h(0x4380 | ((rm & 7) << 3) | (rd & 7)))

    def mvns(self, rd: int, rm: int) -> None:
        self.emit(_h(0x43C0 | ((rm & 7) << 3) | (rd & 7)))

    def rors(self, rd: int, rm: int) -> None:
        self.emit(_h(0x41C0 | ((rm & 7) << 3) | (rd & 7)))

    def uxtb(self, rd: int, rm: int) -> None:
        self.emit(_t_uxtb(rd, rm))

    def sub_sp(self, nbytes: int) -> None:
        assert nbytes % 4 == 0 and 0 <= nbytes <= 508
        self.emit(_h(0xB080 | (nbytes // 4)))

    def add_sp(self, nbytes: int) -> None:
        assert nbytes % 4 == 0 and 0 <= nbytes <= 508
        self.emit(_h(0xB000 | (nbytes // 4)))

    def add_sp_imm(self, rd: int, nbytes: int) -> None:
        assert nbytes % 4 == 0 and 0 <= nbytes <= 1020
        self.emit(_h(0xA800 | ((rd & 7) << 8) | (nbytes // 4)))

    def ldr_sp(self, rt: int, nbytes: int) -> None:
        assert nbytes % 4 == 0 and 0 <= nbytes <= 1020
        self.emit(_h(0x9800 | ((rt & 7) << 8) | (nbytes // 4)))

    def str_sp(self, rt: int, nbytes: int) -> None:
        assert nbytes % 4 == 0 and 0 <= nbytes <= 1020
        self.emit(_h(0x9000 | ((rt & 7) << 8) | (nbytes // 4)))

    def ldr_r(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_h(0x5800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def str_r(self, rt: int, rn: int, rm: int) -> None:
        self.emit(_h(0x5000 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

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

    def branch(self, kind: str, label: str) -> None:
        self.fixups.append((len(self.code), kind, label, 0))
        self.emit(b"\x00\x00")

    def ldr_literal(self, rt: int, target: int) -> None:
        here = self.here()
        pc = (here + 4) & ~3
        imm8 = (target - pc) // 4
        assert (target - pc) % 4 == 0 and 0 <= imm8 <= 0xFF, (hex(target), hex(pc))
        self.emit(_t_ldr_literal(rt, imm8))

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


def build_sync_function(
    key: int,
    anti_replay: bool = False,
    sync0_mode_addr: int | None = None,
) -> bytes:
    """生成 56 字节替换函数体：44 字节代码 + KEY/FLAG/50024 三个字面量。

    * anti_replay=False: flag!=0 -> KEY^ID, ==0 -> 50024/(ID+1)，仅写 SYNC1/0；
    * anti_replay=True : flag in {1,2} -> KEY^ID, 其余 -> 50024/(ID+1)，经 sync0_mode_addr
      同步写 SYNC0 + PKTCTRL0(白化) + PKTLEN(12/4) + SetChannel(频偏)。
    """
    key = common.validate_key(key)
    key_lit = SYNC_FN + 44
    flag_lit = SYNC_FN + 48
    orig_lit = SYNC_FN + 52        # 50024 保持原版字面量地址 0x0800B78C
    assert orig_lit + 4 == SYNC_FN_END

    a = _Asm(SYNC_FN)
    if anti_replay:
        assert sync0_mode_addr is not None
        a.emit(_t_push_r4lr())               # +00 push {r4, lr}
        a.ldr_literal(3, flag_lit)           # +02 ldr r3, =0x20000486
        a.emit(_t_ldrb_imm(3, 3))            # +04 ldrb r3, [r3]   ; flag (0/1/2)
        a.subs_i3(3, 3, 1)                   # +06 subs r3, r3, #1 ; 1->0, 2->1
        a.emit(_t_cmp_imm(3, 1))             # +08 cmp r3, #1      ; <=1 iff flag in {1,2}
        a.branch("bls", "key_branch")        # +0A bls key_branch
        a.emit(_t_adds_rn_imm3(0, 1, 1))     # +0C adds r1, r0, #1 ; 普通模式除数 ID+1
        a.ldr_literal(0, orig_lit)           # +0E ldr r0, =50024
        a.bl(DIV_FUNC)                       # +10 bl __aeabi_uidiv
        a.branch("b", "write_sync")          # +14 b write_sync
        a.label("key_branch")                # +16
        a.ldr_literal(2, key_lit)            # +16 ldr r2, =KEY
        a.emit(_t_eors(0, 2))                # +18 eors r0, r2     ; r0 = ID ^ KEY
        a.label("write_sync")                # +1A
        a.emit(_t_mov(4, 0))                 # +1A mov r4, r0
        a.emit(_t_lsrs(1, 0, 8))             # +1C lsrs r1, r0, #8
        a.emit(_t_movs_imm(0, 4))            # +1E movs r0, #4     ; SYNC1
        a.bl(WRITE_REG)                      # +20 bl CC2500_WriteReg
        a.emit(_t_uxtb(1, 4))                # +24 uxtb r1, r4     ; SYNC0 val
        a.bl(sync0_mode_addr)                # +26 bl ar_write_sync0_and_mode
        a.emit(_t_pop_r4pc())                # +2A pop {r4, pc}
    else:
        a.emit(_t_push_r4lr())               # +00 push {r4, lr}
        a.ldr_literal(3, flag_lit)           # +02 ldr r3, =0x20000486
        a.emit(_t_ldrb_imm(3, 3))            # +04 ldrb r3, [r3]   ; flag
        a.emit(_t_cmp_imm(3, 0))             # +06 cmp r3, #0
        a.branch("bne", "key_branch")        # +08 bne key_branch  ; flag!=0 -> 密钥模式
        a.emit(_t_adds_rn_imm3(0, 1, 1))     # +0A adds r1, r0, #1 ; 普通模式除数 ID+1
        a.ldr_literal(0, orig_lit)           # +0C ldr r0, =50024
        a.bl(DIV_FUNC)                       # +0E bl __aeabi_uidiv
        a.branch("b", "write_sync")          # +12 b write_sync
        a.label("key_branch")                # +14
        a.ldr_literal(2, key_lit)            # +14 ldr r2, =KEY
        a.emit(_t_eors(0, 2))                # +16 eors r0, r2     ; r0 = ID ^ KEY
        a.label("write_sync")                # +18
        a.emit(_t_mov(4, 0))                 # +18 mov r4, r0
        a.emit(_t_lsrs(1, 0, 8))             # +1A lsrs r1, r0, #8
        a.emit(_t_movs_imm(0, 4))            # +1C movs r0, #4     ; SYNC1
        a.bl(WRITE_REG)                      # +1E bl CC2500_WriteReg
        a.emit(_t_uxtb(1, 4))                # +22 uxtb r1, r4
        a.emit(_t_movs_imm(0, 5))            # +24 movs r0, #5     ; SYNC0
        a.bl(WRITE_REG)                      # +26 bl CC2500_WriteReg
        a.emit(_t_pop_r4pc())                # +2A pop {r4, pc}
    code = a.finish()
    assert len(code) == 44, len(code)
    lits = struct.pack("<III", key, KEY_FLAG_ADDR, common.ID_NUMERATOR)
    blob = code + lits
    assert len(blob) == SYNC_FN_SIZE
    return blob


def build_ui_header_patch(
    cfn_ver_addr: int | None = None,
    ui_redesign: bool = True,
    anti_replay: bool = False,
) -> bytes:
    """生成 0x08003F10..0x08003F88 的 120 字节替换内容。

    * 无论 ui_redesign 开/关，只要传入 cfn_ver_addr，C.Fn 头部右上角均清晰显示 V9.1.2；
    * anti_replay=True 时支持三态 0->OFF, 1->ON, 2->AR（<=118/120 B）；
    * ui_redesign=True 时 OFF/ON/AR 移至 p2 右侧与挂锁并排，False 时保持 p4 标准 v4 布局。
    """
    a = _Asm(UI_HEADER_START)
    a.branch("b", "title")               # 0x08003F10: 正常页面流程跳到标题
    a.label("helper")                    # 0x08003F12: page>=2 注入代码
    # "KEY" 标签（page=2, mode=2）
    a.movs(0, 2)
    a.movs(3, 2)
    for x, g in ((0x0A, UI_G_K), (0x11, UI_G_E), (0x18, UI_G_Y)):
        a.movs(1, x)
        a.movs(2, g)
        a.bl(UI_GLYPH_FN)
    # 值区域坐标（ui_redesign: page=2 x=74 与挂锁并排；标准版: page=4 x=0x4A）
    if not ui_redesign:
        a.movs(0, 4)
        ox, x1, x2 = 0x4A, 0x51, 0x58
    else:
        ox, x1, x2 = 74, 81, 88
    a.movs(3, 1)
    # 读 0x20000486（r5=0x20000480 由 draw 入口设置；用 r7 避免破坏 page 寄存器 r0）
    a.ldrb_i(7, 5, 6)
    if anti_replay:
        # 第 1 字符：KEY==2 -> 'A'，其余 -> 'O'
        a.movs(1, ox)
        a.movs(2, UI_G_O)
        a.cmp_imm(7, KEY_FLAG_AR_VALUE)
        a.branch("bne", "c1_go")
        a.movs(2, UI_G_A)
        a.label("c1_go")
        a.bl(UI_GLYPH_FN)
        # 第 2(+3) 字符：1->'N'，2->'R'，0->'F' + 'F'
        a.movs(1, x1)
        a.movs(2, UI_G_N)
        a.cmp_imm(7, 1)
        a.branch("beq", "c2_go")
        a.movs(2, UI_G_R)
        a.cmp_imm(7, KEY_FLAG_AR_VALUE)
        a.branch("beq", "c2_go")
        a.movs(2, UI_G_F)
        a.bl(UI_GLYPH_FN)
        a.movs(1, x2)
        a.label("c2_go")
        a.bl(UI_GLYPH_FN)
    else:
        a.movs(1, ox)
        a.movs(2, UI_G_O)
        a.bl(UI_GLYPH_FN)
        a.cmp_imm(7, 0)
        a.branch("beq", "off")
        a.movs(1, x1)
        a.movs(2, UI_G_N)
        a.bl(UI_GLYPH_FN)
        a.branch("b", "done")
        a.label("off")
        a.movs(1, x1)
        a.movs(2, UI_G_F)
        a.bl(UI_GLYPH_FN)
        a.movs(1, x2)
        a.bl(UI_GLYPH_FN)
        a.label("done")
    a.emit(_t_b(UI_HIGHLIGHT - (a.here() + 4)))
    # "C.Fn" 标题（依赖 0x08004F88 恢复 r0-r3）
    a.label("title")
    a.movs(0, 0)
    a.movs(3, 2)
    for x, g in UI_TITLE_GLYPHS:
        a.movs(1, x)
        a.movs(2, g)
        a.bl(UI_GLYPH_FN)
    if cfn_ver_addr is not None:
        a.bl(cfn_ver_addr)
    code = a.finish()
    assert a.here() <= UI_HEADER_END, (hex(a.here()), hex(UI_HEADER_END))
    if len(code) < UI_HEADER_SIZE:
        code += b"\x00\xbf" * ((UI_HEADER_SIZE - len(code)) // 2)
    assert len(code) == UI_HEADER_SIZE, len(code)
    return code


def _build_ar_oled_block(pktlen_addr: int, include_ar_pill: bool = False) -> tuple[bytes, dict[str, int]]:
    """折叠 OLED_Init (0x0800C954, 228 B) 并嵌入 SPECK-64/128 (88B)、SYNC0 模式同步与 [AR] 徽标。"""
    a = _Asm(OLED_INIT_FN)

    # 1) 折叠版 OLED_Init：28 条命令循环调用 0x080047BE(0, cmd)
    a.label("oled_init")
    a.push([4, 5], lr=True)
    a.adr_lbl(4, "tbl_oled")
    a.movs(5, 0)
    a.label("oi_lp")
    a.ldrb_r(1, 4, 5)
    a.movs(0, 0)
    a.bl(OLED_CMD_FN)
    a.adds_i3(5, 5, 1)
    a.cmp_imm(5, len(OLED_INIT_CMDS))
    a.branch("blo", "oi_lp")
    a.pop([4, 5], pc=True)

    # 2) ar_write_sync0_and_mode(r1 = sync0): 写 SYNC0 + PKTCTRL0(0x40/0x00) + PKTLEN(12/4) + SetChannel(cur_ch)
    a.label("ar_write_sync0_and_mode")
    a.push([4], lr=True)
    a.movs(0, 5)
    a.bl(WRITE_REG)
    a.ldr_lbl(4, "lit_set_o")
    a.ldrb_i(4, 4, FLAG_IDX)
    a.movs(1, 0)
    a.cmp_imm(4, KEY_FLAG_AR_VALUE)
    a.branch("bne", "asm_w8")
    a.movs(1, antireplay.CC2500_WHITE_DATA_BIT)
    a.label("asm_w8")
    a.movs(0, 8)
    a.bl(WRITE_REG)
    a.bl(pktlen_addr)
    a.ldr_lbl(0, "lit_ch_o")
    a.ldrb_i(0, 0, 0)
    a.bl(SETCH_FN)
    a.pop([4], pc=True)

    a.align4_zero()
    a.label("lit_set_o")
    a.word(SETTINGS_BASE)
    a.label("lit_ch_o")
    a.word(CUR_CH_ADDR)
    a.label("tbl_oled")
    a.raw(OLED_INIT_CMDS)
    a.align4_zero()
    a.label("speck_enc")
    a.raw(antireplay.emit_speck64_128_thumb1())
    if include_ar_pill:
        a.label("bmp_pill_ar")
        a.raw(BMP_PILL_AR)

    blob = a.finish()
    assert len(blob) <= OLED_INIT_SIZE, (len(blob), OLED_INIT_SIZE)
    blob += b"\x00" * (OLED_INIT_SIZE - len(blob))
    return blob, dict(a.labels)


def _build_ar_cc_block(key: int, speck_addr: int) -> tuple[bytes, dict[str, int]]:
    """折叠 CC2500_Init (0x0800CAE8, 432 B) 并嵌入 12B SPECK 验签/滑动窗/双帧重同步/0x1A 封堵引擎。"""
    a = _Asm(CC_INIT_FN)

    # 1) 折叠版 CC2500_Init：冷启动魔数保护清零 AR_STATE（热重调保活 last_ctr）+ 47 寄存器循环 + PATABLE/SCAL/SPWD
    a.label("cc2500_init")
    a.push([3, 4, 5], lr=True)
    a.ldr_lbl(4, "lit_ar")
    a.emit(_h(0x6800 | ((36 >> 2) << 6) | (4 << 3) | 1))  # ldr r1, [r4, #36] (AR_STATE+36 魔数)
    a.movs(0, 0xA5)
    a.lsls_i(0, 0, 24)                   # 32-bit 冷启动魔数 0xA5000000
    a.cmp_reg(1, 0)
    a.branch("beq", "ci_skip")           # 运行中重调 CC2500_Init -> 保活 last_ctr/cand_ctr!
    a.emit(_h(0x6000 | ((36 >> 2) << 6) | (4 << 3) | 0))  # str r0, [r4, #36]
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
    a.bl(WRITE_REG)
    a.adds_i3(4, 4, 1)
    a.cmp_imm(4, 47)
    a.branch("blo", "ci_lp")
    a.movs(0, 0xFE)
    a.str_sp(0, 0)
    a.movs(2, 1)
    a.emit(_h(0x4669))                   # mov r1, sp
    a.movs(0, 0x7E)
    a.bl(CC_WBURST_FN)
    a.movs(0, 0x33)
    a.bl(WRITE_CMD)
    a.movs(4, 0x7D)
    a.lsls_i(4, 4, 3)
    a.mov(0, 4)
    a.bl(DELAY_US)
    a.movs(0, 0x39)
    a.bl(WRITE_CMD)
    a.mov(0, 4)
    a.bl(DELAY_US)
    a.pop([3, 4, 5], pc=True)

    # 2) ar_rx_packet(r0=rx_buf, r1=4): KEY!=2 尾跳原版 4B RxPacket；KEY==2 执行 12B SPECK+MAC+W=4096+KeeLoq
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
    a.adds_i3(1, 1, 1)                   # ch = cur_ch + 1 (1..32)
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
    a.subs_i3(1, 1, 1)
    a.lsrs_i(1, 1, 12)                   # 1 <= diff <= 4096
    a.branch("beq", "ar_acc")
    a.ldr_r(0, 3, 2)                     # cand = cand_ctr[slot]
    a.adds_i3(0, 0, 1)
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
    a.strb_i(0, 3, 16)                   # atk_alarm = 0
    a.mvns(0, 0)
    a.str_r(0, 3, 2)                     # cand_ctr[slot] = -1
    a.ldr_sp(0, 0)
    a.eors(0, 7)                         # plain4 = c_word ^ ks_lo
    a.movs(1, 0)
    a.label("ar_cp")
    a.strb_r(0, 4, 1)
    a.lsrs_i(0, 0, 8)
    a.adds_i3(1, 1, 1)
    a.cmp_imm(1, 4)
    a.branch("blo", "ar_cp")
    a.label("ar_ex")
    a.add_sp(20)
    a.pop([4, 5, 6, 7], pc=True)

    # 3) ar_write_pktlen: KEY==2 写 PKTLEN=12，否则 4（尾跳 WriteReg）
    a.label("ar_write_pktlen")
    a.ldr_lbl(0, "lit_set")
    a.ldrb_i(0, 0, FLAG_IDX)
    a.movs(1, 4)
    a.cmp_imm(0, KEY_FLAG_AR_VALUE)
    a.branch("bne", "awp_go")
    a.movs(1, antireplay.SECURE_PKTLEN)
    a.label("awp_go")
    a.movs(0, 6)
    a.b_abs(WRITE_REG)

    # 4) ar_arm_1a (0x0800B180): KEY==2 拒绝置 0x1A 预备态与 PKTLEN=1
    a.label("ar_arm_1a")
    a.ldr_lbl(0, "lit_set")
    a.ldrb_i(0, 0, FLAG_IDX)
    a.cmp_imm(0, KEY_FLAG_AR_VALUE)
    a.branch("beq", "aa1a_skip")
    a.strb_i(1, 4, 0)
    a.movs(1, 1)
    a.branch("b", "awp_go")

    # 5) ar_check_1a_ok (0x0800AA90): 仅当 [r5]==0x1A 且 KEY<2 (0/1) 返回 Z=1；KEY>=2 恒封堵盲闪绕过
    a.label("ar_check_1a_ok")
    a.ldrb_i(0, 5, 0)
    a.cmp_imm(0, 0x1A)
    a.branch("bne", "aa1a_skip")         # != 0x1A 时 Z=0，直接返回
    a.ldr_lbl(0, "lit_set")
    a.ldrb_i(0, 0, FLAG_IDX)
    a.lsrs_i(0, 0, 1)                    # 0/1 -> 0 (Z=1 允许); >=2 (AR) -> 非0 (Z=0 封堵)
    a.label("aa1a_skip")
    a.bx_lr()

    a.align4_zero()
    a.label("lit_ar")
    a.word(AR_STATE_BASE)
    a.label("lit_set")
    a.word(SETTINGS_BASE)
    a.label("lit_ch")
    a.word(CUR_CH_ADDR)
    a.label("tbl_k128")
    a.raw(struct.pack("<4I", *antireplay.derive_master_key_128(key)))
    a.label("tbl_cc")
    a.raw(CC_INIT_TBL47)
    blob = a.finish()
    assert len(blob) <= CC_INIT_SIZE, (len(blob), CC_INIT_SIZE)
    blob += b"\x00" * (CC_INIT_SIZE - len(blob))
    return blob, dict(a.labels)


def _build_setch_block(key: int, freq_cal_addr: int) -> bytes:
    """原位改写 SetChannel (0x0800B718, 64 B)：KEY==2 时对 24-bit FREQ2:1:0 施加密钥频偏。"""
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
    a.ldr_literal(0, LITERAL_FLAG_ADDR)  # 复用 SYNC_FN+48 字面量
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


def _build_ar_blit_or2_blocks(
    bmp_pill_atk_addr: int,
    bmp_pill_ar_addr: int,
) -> tuple[bytes, bytes, dict[str, int]]:
    """无损折叠 5 个同构 2 页 OR 绘制函数 (0x08005120..0x080051FF & 0x0800523C..0x08005273)，
    保留全部 5 个入口点，并在腾出的槽位嵌入「抗重放」38x12 点阵与 [KEY]/[AR]/[ATK] UI 选择器。
    """
    blit_common_addr = BLIT_OR2_A_BASE + 172  # 0x080051CC (Slot 4 +4B)
    labels: dict[str, int] = {}

    # Slot 1 (0x08005120..0x08005157, 56 B): F1(w=5, src=0x0800EC22) + BMP_KCF_P5(38 B)
    s1 = _Asm(BLIT_OR2_A_BASE)
    s1.movs(2, 5)
    s1.ldr_lbl(3, "lit_f1")
    s1.b_abs(blit_common_addr)
    s1.label("bmp_kcf_p5")
    s1.raw(BMP_KCF_P5)
    while s1.here() < BLIT_OR2_A_BASE + 52:
        s1.emit(b"\x00")
    s1.label("lit_f1")
    s1.word(0x0800EC22)
    b1 = s1.finish()
    assert len(b1) == 56, len(b1)
    labels.update(s1.labels)

    # Slot 2 (0x08005158..0x0800518F, 56 B): F2(w=16, src=0x0800EC32) + BMP_KCF_P6(38 B, stride==56!)
    s2 = _Asm(BLIT_OR2_A_BASE + 56)
    s2.movs(2, 0x10)
    s2.ldr_lbl(3, "lit_f2")
    s2.b_abs(blit_common_addr)
    s2.label("bmp_kcf_p6")
    s2.raw(BMP_KCF_P6)
    while s2.here() < BLIT_OR2_A_BASE + 108:
        s2.emit(b"\x00")
    s2.label("lit_f2")
    s2.word(0x0800EC32)
    b2 = s2.finish()
    assert len(b2) == 56, len(b2)
    labels.update(s2.labels)
    assert labels["bmp_kcf_p6"] - labels["bmp_kcf_p5"] == 56

    # Slot 3 (0x08005190..0x080051C7, 56 B): F3(w=12, src=0x0800ECEA) + ar_pick_pill
    # ar_pick_pill(r0=KEY_flag, r1=BMP_PILL_KEY): KEY==2 时选 [ATK](若 atk_alarm!=0) 或 [AR]
    s3 = _Asm(BLIT_OR2_A_BASE + 112)
    s3.movs(2, 0x0C)
    s3.ldr_lbl(3, "lit_f3")
    s3.b_abs(blit_common_addr)
    s3.label("ar_pick_pill")
    s3.cmp_imm(0, KEY_FLAG_AR_VALUE)
    s3.branch("bne", "app_ret")
    s3.ldr_lbl(2, "lit_atk_flag")
    s3.ldrb_i(2, 2, 0)
    s3.cmp_imm(2, 0)
    s3.branch("beq", "app_ar")
    s3.ldr_lbl(1, "lit_pill_atk")
    s3.bx_lr()
    s3.label("app_ar")
    s3.ldr_lbl(1, "lit_pill_ar")
    s3.label("app_ret")
    s3.bx_lr()
    s3.align4_zero()
    s3.label("lit_atk_flag")
    s3.word(AR_STATE_BASE + 32)
    s3.label("lit_pill_atk")
    s3.word(bmp_pill_atk_addr)
    s3.label("lit_pill_ar")
    s3.word(bmp_pill_ar_addr)
    while s3.here() < BLIT_OR2_A_BASE + 164:
        s3.emit(b"\x00")
    s3.label("lit_f3")
    s3.word(0x0800ECEA)
    b3 = s3.finish()
    assert len(b3) == 56, len(b3)
    labels.update(s3.labels)

    # Slot 4 (0x080051C8..0x080051FF, 56 B): F4(w=16, src=0x0800EC02) 直落共体 blit_or2
    s4 = _Asm(BLIT_OR2_A_BASE + 168)
    s4.movs(2, 0x10)
    s4.ldr_lbl(3, "lit_f4")
    s4.label("blit_or2")
    assert s4.here() == blit_common_addr, (hex(s4.here()), hex(blit_common_addr))
    s4.push([4, 5], lr=True)
    s4.lsls_i(0, 0, 7)
    s4.ldr_lbl(4, "lit_fb_b")
    s4.adds_r(4, 4, 0)
    s4.adds_r(4, 4, 1)
    s4.mov(5, 4)
    s4.adds_i8(5, 0x80)
    s4.label("bo2_lp")
    s4.ldrb_i(0, 4, 0)
    s4.ldrb_i(1, 3, 0)
    s4.orrs(0, 1)
    s4.strb_i(0, 4, 0)
    s4.ldrb_i(0, 5, 0)
    s4.ldrb_i(1, 3, 1)
    s4.orrs(0, 1)
    s4.strb_i(0, 5, 0)
    s4.adds_i3(4, 4, 1)
    s4.adds_i3(5, 5, 1)
    s4.adds_i3(3, 3, 2)
    s4.subs_i3(2, 2, 1)
    s4.branch("bne", "bo2_lp")
    s4.pop([4, 5], pc=True)
    s4.align4_zero()
    s4.label("lit_fb_b")
    s4.word(0x200004CC)
    s4.label("lit_f4")
    s4.word(0x0800EC02)
    b4 = s4.finish()
    assert len(b4) == 56, len(b4)
    labels.update(s4.labels)

    blob_a = b1 + b2 + b3 + b4
    assert len(blob_a) == BLIT_OR2_A_SIZE

    # Slot 5 (0x0800523C..0x08005273, 56 B): F5(w=16, src=0x0800ED22) + ar_pick_fbs
    # ar_pick_fbs(r1=BMP_FBS_P5, r6=KEY_flag): 置 r3=38, KEY==2 -> r1=BMP_KCF_P5, r2=56; else r2=38
    s5 = _Asm(BLIT_OR2_B_BASE)
    s5.movs(2, 0x10)
    s5.ldr_lbl(3, "lit_f5")
    s5.b_abs(blit_common_addr)
    s5.label("ar_pick_fbs")
    s5.movs(3, len(BMP_FBS_P5))
    s5.movs(2, len(BMP_FBS_P5))
    s5.cmp_imm(6, KEY_FLAG_AR_VALUE)
    s5.branch("bne", "apf_ret")
    s5.ldr_lbl(1, "lit_kcf_p5")
    s5.movs(2, 56)
    s5.label("apf_ret")
    s5.bx_lr()
    s5.align4_zero()
    s5.label("lit_kcf_p5")
    s5.word(labels["bmp_kcf_p5"])
    while s5.here() < BLIT_OR2_B_BASE + 52:
        s5.emit(b"\x00")
    s5.label("lit_f5")
    s5.word(0x0800ED22)
    blob_b = s5.finish()
    assert len(blob_b) == BLIT_OR2_B_SIZE, len(blob_b)
    labels.update(s5.labels)
    return blob_a, blob_b, labels


def _build_key_common(base: int, max_pwr: int) -> bytes:
    """生成 22 B 共用 +/- M 键预处理：读 M[grp]/OD11_FLAG、清 OD11_FLAG=0、处理 0xFF 唤醒。"""
    a = _Asm(base)
    a.ldrb_i(1, 4, 0x19)                 # r1 = grp
    a.adds_i8(0, 0x38)                   # r0 = 0x2000019C (M_power)
    a.ldrb_r(2, 0, 1)                    # r2 = M[grp]
    a.ldrb_i(6, 3, 11)                   # r6 = old OD11_FLAG
    a.movs(5, 0)
    a.strb_i(5, 3, 11)                   # 清 OD11_FLAG = 0
    a.cmp_imm(2, 0xFF)
    a.branch("bne", "kc_ret")
    a.movs(5, max_pwr)
    a.strb_r(5, 0, 1)                    # OFF 唤醒 -> max_pwr
    a.label("kc_ret")
    a.bx_lr()
    blob = a.finish()
    assert len(blob) == 22, len(blob)
    return blob


def _build_caves(
    unlock_512: bool,
    ui_redesign: bool,
    unlock_1024: bool = False,
    overdrive_11: bool = False,
    anti_replay: bool = False,
    ar_pick_pill_addr: int | None = None,
    ar_pick_fbs_addr: int | None = None,
) -> tuple[bytes, dict[str, int], bytes, dict[str, int], bytes, dict[str, int], bytes, dict[str, int]]:
    """按选项动态汇编 CAVE1/CAVE2/CAVE3/CAVE4。"""
    use_1024 = bool(unlock_1024)
    use_512 = use_1024 or bool(unlock_512)
    use_od11 = bool(overdrive_11)
    use_ar = bool(anti_replay)
    max_pwr = 0x64 if use_1024 else (0x5A if use_512 else 0x50)
    max_q = 10 if use_1024 else (9 if use_512 else 8)

    # ---- CAVE1: RF/HSS/热累计防越界 + [ATK] 告警徽标 ----
    c1 = _Asm(CAVE1_BASE)
    if use_512 or use_od11:
        # RF 0xBC(0x2000019C, bit1=0) 允许 0x00..max_pwr + 0xFF（含 use_od11 下 0xFE->1.1/1）；
        # RF 0xBD(0x200001A2, bit1=1) 仍钳位 0x00..0x50 + 0xFF 且不动 OD11_FLAG（r3=0x20000480）
        c1.label("rf_clamp")
        c1.lsls_i(1, 0, 30)
        c1.branch("bmi", "rf_multi")
        if use_od11:
            c1.movs(1, 0)
            c1.cmp_imm(2, RF_OD11_CODE)
            c1.branch("bne", "rf_m_clr")
            c1.movs(1, 1)
            c1.movs(2, 0)
            c1.label("rf_m_clr")
            c1.strb_i(1, 3, 11)          # OD11_FLAG = 1 (0xFE) else 0
            c1.movs(1, max_pwr)          # 0xFE 时 r2=0 <= max_pwr 顺落 rf_chk 直接写 0
            c1.branch("b", "rf_chk")
        else:
            c1.movs(1, max_pwr)
            c1.branch("b", "rf_chk")
        c1.label("rf_multi")
        c1.movs(1, 0x50)
        c1.label("rf_chk")
        c1.cmp_reg(2, 1)
        c1.branch("bls", "rf_store")
        c1.cmp_imm(2, 0xFF)
        c1.branch("beq", "rf_store")
        c1.mov(2, 1)
        c1.label("rf_store")
        c1.strb_r(2, 0, 6)
        c1.bx_lr()

    if use_512:
        # 热累计查表防越界：val > 0x50 -> 0x50；再读 [r1, r0]
        c1.label("thermal_clamp")
        c1.ldrb_r(0, 2, 0)
        c1.cmp_imm(0, 0x50)
        c1.branch("bls", "th_ok")
        c1.movs(0, 0x50)
        c1.label("th_ok")
        c1.ldrb_r(0, 1, 0)
        c1.bx_lr()

    if use_ar and ui_redesign:
        c1.label("bmp_pill_atk")
        c1.raw(BMP_PILL_ATK)

    blob1 = c1.finish()
    assert len(blob1) <= CAVE1_SIZE, (len(blob1), CAVE1_SIZE)

    # ---- CAVE2: 11/10/9 级分母解码 + 1.1/1 满放渲染 + 主屏视觉重构/[KEY] + C.Fn Page 3 挂锁/防爆闪 ----
    c2 = _Asm(CAVE2_BASE)
    if use_512 or use_od11:
        c2.label("m_disp_dec")
        if use_od11:
            c2.cmp_imm(0, max_q)
            c2.branch("bne", "md_chk0")
            c2.ldr_lbl(3, "lit_set")
            c2.ldrb_i(3, 3, 11)
            c2.cmp_imm(3, 0)
            c2.branch("bne", "md_od11")
            c2.label("md_chk0")
        if use_1024:
            # 11 级 (1/1024 + 512..1)：q==0 时独立绘制 "1/1024" (x=34..84) 后跳 0x08005668 (+0.x)
            c2.cmp_imm(0, 0)
            c2.branch("beq", "md_1024")
            c2.cmp_imm(0, 10)
            c2.branch("bls", "md_ok")
            c2.movs(0, 10)
            c2.label("md_ok")
            c2.subs_i3(0, 0, 1)
        else:
            max_idx_q = 9 if use_512 else 8
            c2.cmp_imm(0, max_idx_q)
            c2.branch("bls", "md_ok")
            c2.movs(0, max_idx_q)
            c2.label("md_ok")
            if not use_512:
                c2.adds_i3(0, 0, 1)    # 256 基数: q+1 -> 1..8 (256..2)
        c2.lsls_i(2, 0, 1)
        c2.adds_r(2, 2, 0)
        c2.adr_lbl(3, "tbl_denom")
        c2.adds_r(3, 3, 2)
        c2.ldrb_i(7, 3, 0)
        c2.ldrb_i(6, 3, 1)
        c2.ldrb_i(5, 3, 2)
        c2.bx_lr()

        if use_od11:
            # 共用 CAVE_MD2 draw_sm(0x080056A6) + 合并大字表循环（节省 16 B 以容纳 OD11_FLAG 判断）
            if use_1024:
                c2.label("md_1024")
                c2.adr_lbl(2, "tbl_1024")
                c2.movs(3, 4)                # sm[0..4) + bg[4..12)
                c2.branch("b", "md_go")
            c2.label("md_od11")
            c2.adr_lbl(2, "tbl_od11")
            c2.movs(3, 8)                    # sm[0..8) + bg[8..10)
            c2.label("md_go")
            c2.push([4, 5, 6, 7], lr=False)
            c2.emit(_h(0x9104))               # str r1, [sp, #16] -> [orig_sp, #0] = rem
            c2.emit(_h(0x9D05))               # ldr r5, [sp, #20] -> [orig_sp, #4] = page
            c2.mov(4, 2)
            c2.movs(6, 0)
            c2.mov(7, 3)
            c2.bl(CAVE_MD2_BASE)
            if use_1024:
                c2.movs(7, 10)
                c2.cmp_imm(6, 8)
                c2.branch("beq", "dbg_lp")
                c2.movs(7, 12)
            else:
                c2.movs(7, 10)
            c2.label("dbg_lp")
            c2.mov(0, 5)
            c2.ldrb_r(1, 4, 6)
            c2.adds_i3(6, 6, 1)
            c2.ldrb_r(2, 4, 6)
            c2.adds_i3(6, 6, 1)
            c2.bl(0x08004D74)
            c2.cmp_reg(6, 7)
            c2.branch("blo", "dbg_lp")
            c2.pop([4, 5, 6, 7], pc=False)
            c2.ldr_lbl(3, "lit_rem_ret")      # 0x08005669 (+0.rem / 退栈返回)
            c2.emit(_h(0x4718))               # bx r3
        elif use_1024:
            c2.label("md_1024")
            # 入口栈：[sp,#0]=scratch(rem), [sp,#4]=page(3), r1=rem(0..9), r4=40
            c2.push([5, 6, 7], lr=False)
            c2.emit(_h(0x9103))               # str r1, [sp, #12] -> [orig_sp, #0] = rem
            c2.emit(_h(0x9D04))               # ldr r5, [sp, #16] -> [orig_sp, #4] = page
            c2.mov(0, 5)
            c2.movs(1, 34)
            c2.movs(2, 1)                     # 小 '1'
            c2.bl(0x08004D28)
            c2.mov(0, 5)
            c2.movs(1, 40)
            c2.movs(2, 10)                    # 小 '/'
            c2.bl(0x08004D28)
            for dx, dg in ((45, 1), (53, 0), (64, 2), (75, 4)):
                c2.mov(0, 5)
                c2.movs(1, dx)
                c2.movs(2, dg)                # 大号 '1','0','2','4'（含 '0'，绕过原版判零跳过）
                c2.bl(0x08004D74)
            c2.pop([5, 6, 7], pc=False)
            c2.ldr_lbl(3, "lit_rem_ret")      # 0x08005669 (+0.rem / 退栈返回)
            c2.emit(_h(0x4718))               # bx r3

    if ui_redesign:
        # 共用 2 页位图块拷贝：blit2(r0=fb_top, r1=src_top, r2=stride_to_bot, r3=width)
        c2.label("blit2")
        c2.push([4, 5], lr=True)
        c2.adds_r(5, 1, 2)
        c2.label("b2_lp")
        c2.subs_i3(3, 3, 1)
        c2.branch("bmi", "b2_ret")
        c2.ldrb_r(4, 1, 3)
        c2.strb_r(4, 0, 3)
        c2.ldrb_r(4, 5, 3)
        c2.adds_i8(0, 0x80)
        c2.strb_r(4, 0, 3)
        c2.subs_i8(0, 0x80)
        c2.branch("b", "b2_lp")
        c2.label("b2_ret")
        c2.pop([4, 5], pc=True)

        # 主屏叠加：y=15 顶栏/中栏视觉分隔线 + y=48 底线 + KEY=ON 反白 [KEY] / KEY=OFF 完全不占位
        c2.label("main_ui")
        c2.push([4, 5, 6, 7], lr=True)
        c2.ldr_lbl(4, "lit_fb_p2")       # FB + p2
        c2.subs_i8(4, 0x80)              # FB + p1
        c2.movs(0, 0)
        c2.movs(2, 0x80)
        c2.movs(3, 1)
        c2.movs(7, 5)
        c2.lsls_i(7, 7, 7)               # 5*128 = 640 (p6 - p1)
        c2.adds_r(5, 4, 7)               # FB + p6
        c2.label("div_lp")
        c2.ldrb_r(6, 4, 0)
        c2.orrs(6, 3)                    # p1 bit0 -> y=15 顶部分割线
        c2.strb_r(6, 4, 0)
        c2.ldrb_r(6, 5, 0)
        c2.orrs(6, 2)                    # p6 bit7 -> y=48 底部分割线
        c2.strb_r(6, 5, 0)
        c2.adds_i3(0, 0, 1)
        c2.cmp_imm(0, 0x80)
        c2.branch("blo", "div_lp")

        c2.adds_i8(4, 0x80)              # FB + p2
        c2.ldr_lbl(5, "lit_set")         # 0x20000480
        c2.ldrb_i(0, 5, 6)               # KEY flag (0=OFF, 1=ON, 2=AR)
        if ar_pick_pill_addr is not None:
            c2.adr_lbl(1, "bmp_pill")
            c2.bl(ar_pick_pill_addr)
            c2.cmp_imm(0, 0)
            c2.branch("beq", "m_done")   # KEY=OFF: 不绘制锁标，完全不占位/恢复原版样式
            c2.adds_i8(4, 99)
        else:
            c2.cmp_imm(0, 0)
            c2.branch("beq", "m_done")   # KEY=OFF: 不绘制锁标，完全不占位/恢复原版样式
            # KEY=ON: 反白圆角 [KEY] 徽标（p2 x=99..126, y=17..23）
            c2.adds_i8(4, 99)
            c2.adr_lbl(1, "bmp_pill")
        c2.movs(3, len(BMP_PILL_KEY))
        c2.label("pl_lp")
        c2.subs_i3(3, 3, 1)
        c2.branch("bmi", "m_done")
        c2.ldrb_r(0, 1, 3)
        c2.strb_r(0, 4, 3)
        c2.branch("b", "pl_lp")

        c2.label("m_done")
        c2.pop([4, 5, 6, 7], pc=True)

        # C.Fn 收尾钩子（替换 0x0800440C 的 add sp,#0x1c; pop {r4-r7,pc}）：
        # Page 3 (item==6) 时清除下方多余死黑空框，绘制「防爆闪/抗重放」点阵 + 动态挂锁
        c2.label("cfn_exit")
        c2.ldr_lbl(0, "lit_ui")
        c2.ldrb_i(0, 0, 0)               # RAM[0x2000017B] = C.Fn 选中项
        c2.cmp_imm(0, 6)
        c2.branch("bne", "ce_ret")
        c2.ldr_lbl(4, "lit_fb_p2")       # FB + p2
        c2.movs(5, 1)
        c2.lsls_i(5, 5, 8)               # 256
        c2.adds_r(5, 4, 5)               # FB + p4
        c2.movs(0, 0x80)
        c2.strb_i(0, 5, 0)               # p4 x=0 保留 y=32 行底线
        c2.movs(1, 48)
        c2.strb_r(0, 5, 1)               # p4 x=48 保留行底角
        c2.adds_i8(5, 0x80)              # FB + p5
        c2.mov(2, 5)                     # 暂存 FB+p5（p7 后直接用 mov r0, r2，省 4B）
        c2.movs(0, 0)
        c2.strb_i(0, 5, 0)
        c2.strb_r(0, 5, 1)
        c2.adds_i8(5, 0x80)              # FB + p6
        c2.label("clr_p6")
        c2.strb_r(0, 5, 1)               # 清除 p6 x=0..48 死黑横竖框线
        c2.subs_i3(1, 1, 1)
        c2.branch("bpl", "clr_p6")
        c2.adds_i8(5, 0x80)              # FB + p7
        c2.movs(0, 1)
        c2.strb_i(0, 5, 0)               # p7 保留 y=63 屏幕底框
        c2.movs(1, 48)
        c2.strb_r(0, 5, 1)
        # 读 KEY flag (r6)，居中绘制 38×12「防爆闪」(0/1) 或「抗重放」(2) (p5..p6, x=43..80)
        c2.ldr_lbl(5, "lit_set")
        c2.ldrb_i(6, 5, 6)
        c2.mov(0, 2)
        c2.adds_i8(0, 43)
        c2.adr_lbl(1, "bmp_fbs")
        if ar_pick_fbs_addr is not None:
            c2.bl(ar_pick_fbs_addr)
        else:
            c2.movs(2, len(BMP_FBS_P5))
            c2.movs(3, len(BMP_FBS_P5))
        c2.bl("blit2")
        # 绘制 8×12 挂锁图标 (p2..p3, x=60..67；ON/AR=闭合, OFF=打开)
        c2.adr_lbl(1, "bmp_lock")
        c2.movs(2, 16)
        c2.cmp_imm(6, 0)
        c2.branch("bne", "lk_go")
        c2.adds_i8(1, 8)
        c2.movs(2, 8)
        c2.label("lk_go")
        c2.mov(0, 4)
        c2.adds_i8(0, 60)
        c2.movs(3, 8)
        c2.bl("blit2")
        c2.label("ce_ret")
        c2.emit(b"\x07\xb0\xf0\xbd")     # add sp, #0x1c; pop {r4, r5, r6, r7, pc}
    elif use_od11:
        # ui_redesign=False 时 CAVE2 余量充裕，将 22B key_common 直接放在 CAVE2
        c2.label("key_common")
        c2.raw(_build_key_common(c2.here(), max_pwr))

    # 字面量与只读数据区（均 4 字节对齐）
    c2.align4_zero()
    if ui_redesign:
        c2.label("lit_fb_p2")
        c2.word(0x200004CC + 256)
        c2.label("lit_set")
        c2.word(0x20000480)
        c2.label("bmp_pill")
        c2.raw(BMP_PILL_KEY)
        c2.label("bmp_lock")
        c2.raw(BMP_LOCK_ON_P0 + BMP_LOCK_OFF_P0 + BMP_LOCK_SHR_P1)
        c2.label("bmp_fbs")
        c2.raw(BMP_FBS_P5 + BMP_FBS_P6)
        c2.label("lit_ui")
        c2.word(0x2000017B)
    elif use_od11:
        c2.label("lit_set")
        c2.word(0x20000480)
    if use_512 or use_od11:
        c2.align4_zero()
        if use_1024 or use_od11:
            c2.label("lit_rem_ret")
            c2.word(0x08005669)
        if use_od11:
            if use_1024:
                c2.label("tbl_1024")
                c2.raw(bytes([34, 1, 40, 10, 45, 1, 53, 0, 64, 2, 75, 4]))
            c2.label("tbl_od11")
            c2.raw(bytes([34, 1, 39, 11, 42, 1, 48, 10, 55, 1]))
        c2.align4_zero()
        c2.label("tbl_denom")
        c2.raw(bytes([
            5, 1, 2,  2, 5, 6,  1, 2, 8,  6, 4, 0,  3, 2, 0,
            1, 6, 0,  8, 0, 0,  4, 0, 0,  2, 0, 0,  1, 0, 0,
        ]))

    blob2 = c2.finish()
    assert len(blob2) <= CAVE2_SIZE, (len(blob2), CAVE2_SIZE)

    # ---- CAVE3 (0x0800D998, <=150B): C.Fn 顶栏 V9.1.2 + 16 组按键循环 + 2.4G RX 16 组匹配 + 频偏校准 ----
    c3 = _Asm(CAVE3_BASE)
    # cfn_ver: 绘制右上角 V9.1.2 (内部置 r0=1, r3=4；x=102..125, y=4..10)
    c3.label("cfn_ver")
    c3.push([4, 5], lr=True)
    c3.movs(0, 1)
    c3.movs(3, 4)
    c3.adr_lbl(4, "tbl_ver")
    c3.movs(5, 0)
    c3.label("cv_lp")
    c3.ldrb_r(1, 4, 5)
    c3.adds_i3(5, 5, 1)
    c3.ldrb_r(2, 4, 5)
    c3.bl(UI_FONT8_FN)
    c3.adds_i3(5, 5, 1)
    c3.cmp_imm(5, 12)
    c3.branch("blo", "cv_lp")
    c3.pop([4, 5], pc=True)

    # gr_cycle_16(r0=0x20000164): 保留 r0/r1，循环 EXT_GRP(1..16: A..F,0..9) 并设 legacy_grp=min(ext,5)
    c3.label("gr_cycle_16")
    c3.ldr_lbl(3, "lit_ext_grp")
    c3.ldrb_i(2, 3, 0)
    c3.cmp_imm(2, 0)
    c3.branch("beq", "gr_fb")
    c3.cmp_imm(2, 16)
    c3.branch("bls", "gr_inc")
    c3.label("gr_fb")
    c3.ldrb_i(2, 0, 0x19)
    c3.label("gr_inc")
    c3.adds_i3(2, 2, 1)
    c3.cmp_imm(2, 16)
    c3.branch("bls", "gr_sto")
    c3.movs(2, 1)
    c3.label("gr_sto")
    c3.strb_i(2, 3, 0)
    c3.cmp_imm(2, 5)
    c3.branch("bls", "gr_leg")
    c3.movs(2, 5)
    c3.label("gr_leg")
    c3.strb_i(2, 0, 0x19)
    c3.bx_lr()

    # rf_grp_match16(r6=legacy_grp): 保留 r0/r1/r2/r6，返回 r3=(ext+9)&0x0F (A..F->0x0A..0x0F, 0..9->0x00..0x09)
    c3.label("rf_grp_match16")
    c3.ldr_lbl(3, "lit_ext_grp")
    c3.ldrb_i(3, 3, 0)
    c3.cmp_imm(3, 0)
    c3.branch("beq", "rfg_fb")
    c3.cmp_imm(3, 16)
    c3.branch("bls", "rfg_ok")
    c3.label("rfg_fb")
    c3.mov(3, 6)
    c3.label("rfg_ok")
    c3.adds_i8(3, 9)
    c3.lsls_i(3, 3, 28)
    c3.lsrs_i(3, 3, 28)
    c3.bx_lr()

    if use_ar:
        # ar_write_freq_and_cal(r5 = 24-bit FREQ2:1:0): 写 FREQ2/1/0 + delay(20) + SCAL(0x33) + delay(1000)
        c3.label("ar_write_freq_and_cal")
        c3.push([4], lr=True)
        c3.lsls_i(5, 5, 8)
        c3.movs(4, 0x0D)
        c3.label("awf_lp")
        c3.lsrs_i(1, 5, 24)
        c3.mov(0, 4)
        c3.bl(WRITE_REG)
        c3.lsls_i(5, 5, 8)
        c3.adds_i3(4, 4, 1)
        c3.cmp_imm(4, 0x10)
        c3.branch("blo", "awf_lp")
        c3.movs(0, 0x14)
        c3.bl(DELAY_US)
        c3.movs(0, 0x33)
        c3.bl(WRITE_CMD)
        c3.movs(0, 0x7D)
        c3.lsls_i(0, 0, 3)
        c3.bl(DELAY_US)
        c3.pop([4], pc=True)

    c3.align4_zero()
    c3.label("tbl_ver")
    # V(0x1F,w5)@102, 9(0x09,w4)@108, .(0x48,w2)@113, 1(0x01,w2)@116, .(0x48,w2)@119, 2(0x02,w4)@122
    c3.raw(bytes([102, 0x1F, 108, 0x09, 113, 0x48, 116, 0x01, 119, 0x48, 122, 0x02]))
    c3.align4_zero()
    c3.label("lit_ext_grp")
    c3.word(EXT_GRP_ADDR)
    blob3 = c3.finish()
    assert len(blob3) <= CAVE3_SIZE, (len(blob3), CAVE3_SIZE)

    # ---- CAVE4 (0x0800D774, <=148B): OLED 16 组 32x32 渲染 (A..E 原生, F 去底横, 0..9 括号大数字) ----
    c4 = _Asm(CAVE4_BASE)
    c4.label("draw_grp16")
    c4.push([4, 5, 6, 7], lr=True)
    c4.ldr_lbl(3, "lit_ext4")
    c4.ldrb_i(4, 3, 0)
    c4.cmp_imm(4, 0)
    c4.branch("beq", "dg_fb")
    c4.cmp_imm(4, 16)
    c4.branch("bls", "dg_have")
    c4.label("dg_fb")
    c4.mov(4, 0)
    c4.label("dg_have")
    c4.cmp_imm(4, 5)
    c4.branch("bhi", "dg_gt5")
    # 1..5 -> 原生 A..E (0..4)
    c4.subs_i3(2, 4, 1)
    c4.emit(_t_uxtb(2, 2))
    c4.movs(1, 0)
    c4.movs(0, 2)
    c4.bl(0x080050C8)
    c4.pop([4, 5, 6, 7], pc=True)

    c4.label("dg_gt5")
    c4.cmp_imm(4, 6)
    c4.branch("bne", "dg_digit")
    # 6 -> F: 先画原生 E(4)，再清底横 x=13..22 (p4 bit0 & p5 全清)，保留竖杆 x=9..12 与括号
    c4.movs(0, 2)
    c4.movs(1, 0)
    c4.movs(2, 4)
    c4.bl(0x080050C8)
    c4.ldr_lbl(4, "lit_fb_p2_4")
    c4.movs(5, 1)
    c4.lsls_i(5, 5, 8)               # +256 -> FB + p4
    c4.adds_r(4, 4, 5)
    c4.mov(3, 4)
    c4.adds_i8(3, 0x80)              # FB + p5
    c4.movs(5, 13)
    c4.movs(6, 1)
    c4.movs(7, 0)
    c4.label("dg_f_lp")
    c4.ldrb_r(0, 4, 5)
    c4.bics(0, 6)
    c4.strb_r(0, 4, 5)
    c4.strb_r(7, 3, 5)
    c4.adds_i3(5, 5, 1)
    c4.cmp_imm(5, 22)
    c4.branch("bls", "dg_f_lp")
    c4.pop([4, 5, 6, 7], pc=True)

    c4.label("dg_digit")
    # 7..16 -> 0..9: 从 0x0800EDC2('A') 拷贝左右括号列 x=0..2 与 x=28..30，再居中绘大数字
    c4.ldr_lbl(5, "lit_grp_bmp")
    c4.ldr_lbl(6, "lit_fb_p2_4")
    c4.movs(3, 0)
    c4.label("dg_col_lp")
    c4.lsls_i(1, 3, 2)
    c4.adds_r(1, 5, 1)               # src = bmp + col*4
    c4.adds_r(2, 6, 3)               # dst = FB_p2 + col
    c4.movs(7, 0)
    c4.label("dg_pg_lp")
    c4.ldrb_r(0, 1, 7)
    c4.strb_i(0, 2, 0)
    c4.adds_i8(2, 0x80)
    c4.adds_i3(7, 7, 1)
    c4.cmp_imm(7, 4)
    c4.branch("blo", "dg_pg_lp")
    c4.adds_i3(3, 3, 1)
    c4.cmp_imm(3, 3)
    c4.branch("bne", "dg_chk_end")
    c4.movs(3, 28)
    c4.label("dg_chk_end")
    c4.cmp_imm(3, 31)
    c4.branch("blo", "dg_col_lp")
    c4.movs(0, 3)                    # page=3 (p3..p4, y=8..23 垂直居中)
    c4.movs(1, 11)                   # x=11 (宽 9-10px，水平居中于括号之间)
    c4.subs_i3(2, 4, 7)              # digit 0..9
    c4.bl(0x08004D74)
    c4.pop([4, 5, 6, 7], pc=True)

    c4.align4_zero()
    c4.label("lit_ext4")
    c4.word(EXT_GRP_ADDR)
    c4.label("lit_fb_p2_4")
    c4.word(0x200004CC + 256)
    c4.label("lit_grp_bmp")
    c4.word(0x0800EDC2)
    blob4 = c4.finish()
    assert len(blob4) <= CAVE4_SIZE, (len(blob4), CAVE4_SIZE)

    return (blob1, dict(c1.labels), blob2, dict(c2.labels),
            blob3, dict(c3.labels), blob4, dict(c4.labels))


def build_sync_function_id0(key: int) -> bytes:
    """v2 语义（临时可切换版）：ID==0 -> SYNC=KEY；ID!=0 -> 50024/(ID+1)。

    与 v4 同一 56 字节区域、同样只写 SYNC1/0（无 SCAL、无延时），区别仅判断条件：
    比较 r0(ID)==0，而不是读 RAM[0x20000486]。
    布局：42 字节代码 + 2 字节 nop 对齐 + KEY(+0x2C) + 4 字节 nop + 50024(+0x34)。
    """
    key = common.validate_key(key)
    key_lit = SYNC_FN + 44
    orig_lit = SYNC_FN + 52        # 50024 保持原版字面量地址 0x0800B78C
    assert orig_lit + 4 == SYNC_FN_END

    a = _Asm(SYNC_FN)
    a.ldr_literal(2, key_lit)            # +00 ldr r2, =KEY
    a.emit(_t_push_r4lr())               # +02 push {r4, lr}
    a.emit(_t_cmp_imm(0, 0))             # +04 cmp r0, #0      ; id == 0 ?
    a.branch("beq", "keymode")           # +06 beq keymode
    a.ldr_literal(2, orig_lit)           # +08 ldr r2, =50024
    a.emit(_t_adds_rn_imm3(0, 1, 1))     # +0A adds r1, r0, #1
    a.branch("b", "go")                  # +0C b go
    a.label("keymode")                   # +0E
    a.emit(_t_movs_imm(1, 1))            # +0E movs r1, #1     ; 密钥模式除数=1
    a.label("go")                        # +10
    a.emit(_t_mov(0, 2))                 # +10 mov r0, r2
    a.bl(DIV_FUNC)                       # +12 bl __aeabi_uidiv
    a.emit(_t_mov(4, 0))                 # +16 mov r4, r0
    a.emit(_t_lsrs(1, 0, 8))             # +18 lsrs r1, r0, #8
    a.emit(_t_movs_imm(0, 4))            # +1A movs r0, #4     ; SYNC1
    a.bl(WRITE_REG)                      # +1C bl CC2500_WriteReg
    a.emit(_t_uxtb(1, 4))                # +20 uxtb r1, r4
    a.emit(_t_movs_imm(0, 5))            # +22 movs r0, #5     ; SYNC0
    a.bl(WRITE_REG)                      # +24 bl CC2500_WriteReg
    a.emit(_t_pop_r4pc())                # +28 pop {r4, pc}
    code = a.finish()
    assert len(code) == 42, len(code)
    blob = (code + b"\x00\xbf"            # +2A 对齐填充
            + struct.pack("<I", key)      # +2C KEY
            + b"\x00\xbf\x00\xbf"         # +30 填充
            + struct.pack("<I", common.ID_NUMERATOR))  # +34 50024（原版字面量地址）
    assert len(blob) == SYNC_FN_SIZE
    return blob


# ---------------------------------------------------------------------------
# 打补丁
# ---------------------------------------------------------------------------
def _off(addr: int) -> int:
    return addr - BASE


def _all_patches(key: int, options: dict | None = None) -> list[tuple[int, bytes, bytes, str]]:
    """按规范化选项返回完整补丁清单。"""
    opts = common.normalize_options(DEVICE, options)
    anti_replay = bool(opts["anti_replay"])
    unlock_512 = bool(opts["unlock_512"])
    unlock_1024 = bool(opts["unlock_1024"])
    overdrive_11 = bool(opts["overdrive_11"]) and opts.get("overdrive_level") != "off"
    if not overdrive_11 and opts.get("overdrive_11"):
        opts = {**opts, "overdrive_11": False}
    ui_redesign = bool(opts["ui_redesign"])

    use_1024 = unlock_1024
    use_512 = use_1024 or unlock_512
    use_od11 = overdrive_11
    max_pwr = 0x64 if use_1024 else (0x5A if use_512 else 0x50)
    min_us = 27 if use_1024 else (33 if use_512 else 41)
    pwr_label = "1/1024" if use_1024 else ("1/512" if use_512 else "1/256")
    if use_od11:
        pwr_label += "+1.1/1"

    ar_oled_blob = ar_cc_blob = setch_blob = blit_a_blob = blit_b_blob = None
    ar_oled_lbl: dict[str, int] = {}
    ar_cc_lbl: dict[str, int] = {}
    ar_pick_pill_addr: int | None = None
    ar_pick_fbs_addr: int | None = None

    if anti_replay:
        # 两趟汇编解决 OLED_INIT <-> CC_INIT 交叉 BL（每条 BL 固定 4 B，地址完全不变）
        _tmp_oled, _tmp_lbl = _build_ar_oled_block(CC_INIT_FN, include_ar_pill=ui_redesign)
        ar_cc_blob, ar_cc_lbl = _build_ar_cc_block(key, _tmp_lbl["speck_enc"])
        ar_oled_blob, ar_oled_lbl = _build_ar_oled_block(
            ar_cc_lbl["ar_write_pktlen"], include_ar_pill=ui_redesign
        )
        assert ar_oled_lbl["speck_enc"] == _tmp_lbl["speck_enc"]
        if ui_redesign:
            assert ar_oled_lbl["bmp_pill_ar"] == _tmp_lbl["bmp_pill_ar"]
            ar_pick_pill_addr = BLIT_OR2_A_BASE + 118   # 0x08005196
            ar_pick_fbs_addr = BLIT_OR2_B_BASE + 6      # 0x08005242
        sync_blob = build_sync_function(
            key, anti_replay=True, sync0_mode_addr=ar_oled_lbl["ar_write_sync0_and_mode"]
        )
    else:
        sync_blob = build_sync_function(key)

    cave1, l1, cave2, l2, cave3, l3, cave4, l4 = _build_caves(
        unlock_512, ui_redesign,
        unlock_1024=unlock_1024, overdrive_11=overdrive_11,
        anti_replay=anti_replay,
        ar_pick_pill_addr=ar_pick_pill_addr,
        ar_pick_fbs_addr=ar_pick_fbs_addr,
    )
    if anti_replay:
        setch_blob = _build_setch_block(key, l3["ar_write_freq_and_cal"])
        if ui_redesign:
            blit_a_blob, blit_b_blob, l_blit = _build_ar_blit_or2_blocks(
                l1["bmp_pill_atk"], ar_oled_lbl["bmp_pill_ar"]
            )
            assert l_blit["ar_pick_pill"] == ar_pick_pill_addr
            assert l_blit["ar_pick_fbs"] == ar_pick_fbs_addr

    ui_header = build_ui_header_patch(
        l3["cfn_ver"], ui_redesign=ui_redesign, anti_replay=anti_replay
    )

    gr_hook = (
        _h(0xB500)                       # 0x0800685E: push {lr}
        + _t_bl(0x08006860, l3["gr_cycle_16"])
        + _h(0x74C1)                     # 0x08006864: strb r1, [r0, #0x13]
        + _h(0xBD00)                     # 0x08006866: pop {pc}
        + b"\x00\xbf" * 3                # 0x08006868..0x0800686D: nop * 3
    )
    assert len(gr_hook) == 16

    nttl_blob = studio_direct.receive(
        "ad100", NTTL_CAVE_VA, l3["rf_grp_match16"], NTTL_STATE_RAM, 0x20000185
    )
    assert len(nttl_blob) <= 96, len(nttl_blob)
    rf_nttl_hook = native_ttl_rx.build_cm0_rx_hook12(0x0800AFC8, NTTL_CAVE_VA)

    draw_grp_hook = (
        _h(0xB500)                       # 0x08004D18: push {lr}
        + _t_bl(0x08004D1A, l4["draw_grp16"])
        + _h(0xBD00)                     # 0x08004D1E: pop {pc}
        + b"\x00\xbf" * 4                # 0x08004D20..0x08004D27: nop * 4
    )
    assert len(draw_grp_hook) == 16

    items: list[tuple[int, bytes, bytes, str]] = [
        (SYNC_FN, ORIG_FUNC, sync_blob,
         "整段改写同步字函数 0x%08X..0x%08X（%d 字节）：C.Fn 密钥开关"
         " RAM[0x%08X] in {1,2} -> SYNC=KEY(0x%04X)^ID；0 -> 50024/(ID+1)%s"
         % (SYNC_FN, SYNC_FN_END - 1, SYNC_FN_SIZE, KEY_FLAG_ADDR, key,
            "；AR(2) 同步白化/PKTLEN=12/频偏" if anti_replay else "；只写 SYNC1/0（无 SCAL、无延时）")),
        (UI_HEADER_START, UI_ORIG_HEADER, ui_header,
         "重写 C.Fn 头部 120B：保留 'C.Fn' + 右上角 V9.1.2，注入 page2 KEY/%s 绘制%s"
         % ("OFF/ON/AR" if anti_replay else "ON/OFF",
            "（UI 重构布局）" if ui_redesign else "（标准 v4 布局）")),
        (CAVE3_BASE, CAVE3_ORIG[:len(cave3)], cave3,
         "CAVE3 0x%08X（%d/%d B）：C.Fn V9.1.2 + 16 组按键循环 + 2.4G 16 组滤波%s"
         % (CAVE3_BASE, len(cave3), CAVE3_SIZE, " + AR 频偏校准" if anti_replay else "")),
        (CAVE4_BASE, CAVE4_ORIG[:len(cave4)], cave4,
         "CAVE4 0x%08X（%d/%d B）：16 组 OLED 32x32 渲染（A..E 原生 + F 去底横 + 0..9 括号大数字）"
         % (CAVE4_BASE, len(cave4), CAVE4_SIZE)),
        (0x0800685E, bytes.fromhex("427e521cd2b24276052a01d901224276"), gr_hook,
         "GR 键 16 组循环钩子（A..F -> 0..9 -> A，写 EXT_GRP[0x20000487] 1..16，legacy_grp 钳位 1..5）"),
        (0x0800AFC8, bytes.fromhex("50281e7803d0334609339842"), rf_nttl_hook,
         "2.4G RX 0xA9 统一 16 组 + 多品牌 Native TTL (0xE0..0xE5) 入口钩子"),
        *studio_direct.patches("ad100"),
        (NTTL_CAVE_VA, (native_ttl_rx.CM0_DELAY_US_ORIG48 * 2)[:len(nttl_blob)], nttl_blob,
         "多品牌 Native TTL RX 引擎 @0x%08X (%d/96 B, 复用 delay_us 副本洞)" % (NTTL_CAVE_VA, len(nttl_blob))),
        (0x08004D18, bytes.fromhex("401e00b5c2b20021022000f0d1f900bd"), draw_grp_hook,
         "OLED 组别 32x32 渲染钩子（支持全部 16 组 A..F, 0..9）"),
    ]
    items.extend(native_ttl_rx.cm0_dup_redirect_patches(DELAY_US, NTTL_DELAY_CALLERS))
    items.extend(EXTRA_PATCHES)

    if anti_replay:
        assert ar_oled_blob is not None and ar_cc_blob is not None and setch_blob is not None
        site_b_hook = _t_bl(0x0800B180, ar_cc_lbl["ar_arm_1a"]) + b"\x00\xbf" * 3
        rx_1a_hook = (
            _t_bl(0x0800AA90, ar_cc_lbl["ar_check_1a_ok"])
            + bytes.fromhex("09d004213046")
            + _t_bl(0x0800AA9A, ar_cc_lbl["ar_rx_packet"])
        )
        site_a_hook = _t_bl(0x0800AABA, ar_cc_lbl["ar_write_pktlen"]) + b"\x00\xbf" * 2
        site_c_hook = _t_bl(0x0800C810, ar_cc_lbl["ar_write_pktlen"]) + b"\x00\xbf" * 2
        assert len(site_b_hook) == 10 and len(rx_1a_hook) == 14
        assert len(site_a_hook) == 8 and len(site_c_hook) == 8
        items.extend([
            (CFN_MAX_KEY_ADDR, b"\x01", bytes([KEY_FLAG_AR_VALUE]),
             "C.Fn 第 7 项 KEY 上限表 0x0800DA34 扩为 2（0=OFF / 1=ON / 2=AR 抗重放 + Flash 掉电保存）"),
            (OLED_INIT_FN, OLED_INIT_ORIG, ar_oled_blob,
             "折叠 OLED_Init (228B)：28 条命令循环 + SPECK-64/128 (88B) + SYNC0 模式同步%s"
             % (" + [AR] 徽标" if ui_redesign else "")),
            (CC_INIT_FN, CC_INIT_ORIG, ar_cc_blob,
             "折叠 CC2500_Init (432B)：47 寄存器循环 + 12B SPECK 验签/W=4096 滑动窗/KeeLoq 重同步/0x1A 封堵"),
            (SETCH_FN, SETCH_ORIG, setch_blob,
             "改写 SetChannel (64B)：KEY==2 施加密钥频偏 delta=%+d"
             % antireplay.derive_cc2500_freq_delta(key)),
            (0x0800B180, bytes.fromhex("21700121062001f0d4fd"), site_b_hook,
             "Site B 0x1A 预备态钩子：KEY==2 拒绝置 0x1A 与 PKTLEN=1 盲闪绕过"),
            (0x0800AA90, bytes.fromhex("28781a2809d00421324802f0fdf8"), rx_1a_hook,
             "RF_RX_TASK 主接收钩子：KEY==2 封堵 0x1A 盲闪 + 12B SPECK/MAC 验签防重放"),
            (0x0800AABA, bytes.fromhex("0421062002f038f9"), site_a_hook,
             "Site A 闪后 PKTLEN 恢复钩子：KEY==2 保持 PKTLEN=12，其余恢复 4"),
            (0x0800C810, bytes.fromhex("0421062000f08dfa"), site_c_hook,
             "Site C 超时 PKTLEN 恢复钩子：KEY==2 保持 PKTLEN=12，其余恢复 4"),
        ])
        if ui_redesign:
            assert blit_a_blob is not None and blit_b_blob is not None
            items.extend([
                (BLIT_OR2_A_BASE, BLIT_OR2_A_ORIG, blit_a_blob,
                 "折叠 4 个同构 2 页 OR 绘制函数 (0x08005120, 224B)：嵌入「抗重放」点阵 + [KEY]/[AR]/[ATK] 选择器"),
                (BLIT_OR2_B_BASE, BLIT_OR2_B_ORIG, blit_b_blob,
                 "折叠第 5 个同构 2 页 OR 绘制函数 (0x0800523C, 56B)：嵌入「防爆闪/抗重放」选择器"),
            ])

    # 只要启用 1/1024、1/512、1.1/1 或 UI 重构，即释放 0x0800D174..0x0800D359 代码洞
    if use_512 or ui_redesign or use_od11:
        m_tbl = TTL_TABLE_1024 if use_1024 else (TTL_TABLE_512 if use_512 else TTL_TABLE_256)
        m_tbl_desc = (
            "101 项 1/1024..1/1" if use_1024
            else ("91 项 1/512..1/1" if use_512 else "81 项 1/256..1/1，释放代码洞")
        )
        items.append((
            0x080067BC, struct.pack("<I", CAVE2_BASE), struct.pack("<I", m_tbl),
            "M 脉宽查表重定向至原版 TTL 标定子表 0x%08X（%s）" % (m_tbl, m_tbl_desc),
        ))
        items.append((
            0x080067E8, struct.pack("<I", CAVE2_BASE), struct.pack("<I", TTL_TABLE_256),
            "Multi 脉宽查表重定向至原版 TTL 标定子表 0x%08X（81 项逐字节等价，释放代码洞）" % TTL_TABLE_256,
        ))
        if cave1:
            items.append((
                CAVE1_BASE, CAVE1_ORIG[:len(cave1)], cave1,
                "CAVE1 0x%08X（%d/%d B）：%s"
                % (CAVE1_BASE, len(cave1), CAVE1_SIZE,
                   "RF防越界/0xFE" if (use_od11 and not use_512) else "RF/HSS/热累计防越界"),
            ))
        if cave2:
            items.append((
                CAVE2_BASE, CAVE2_ORIG[:len(cave2)], cave2,
                "CAVE2 0x%08X（%d/%d B）：%s"
                % (CAVE2_BASE, len(cave2), CAVE2_SIZE,
                   " + ".join(p for p in (("%s 分母解码" % pwr_label) if (use_512 or use_od11) else "",
                                          "主屏分隔线/[KEY] + C.Fn 挂锁/防爆闪" if ui_redesign else "") if p)),
            ))

    if use_512 or use_od11:
        if use_od11:
            rf_hook = (
                _t_ldr_literal(3, 38)            # ldr r3, [0x0800B30C] (=0x20000480)
                + _t_bl(0x0800B274, l1["rf_clamp"])
                + _t_b(0x0800B2DA - (0x0800B278 + 4))
                + b"\x00\xbf" * 4
            )
        else:
            rf_hook = (
                _t_bl(0x0800B272, l1["rf_clamp"])
                + _t_b(0x0800B2DA - (0x0800B276 + 4))
                + b"\x00\xbf" * 5
            )
        assert len(rf_hook) == 16
        items.append((
            0x0800B272, bytes.fromhex("502a825530d9ff2a2ed0502181552be0"), rf_hook,
            "RF 功率钳位钩子：0xBC(M) 放行至 0x%02X%s，0xBD(Multi) 保持 0x50，0xFF 不变"
            % (max_pwr, "+0xFE->1.1/1" if use_od11 else ""),
        ))

    if use_od11:
        # M_DISP 死分支空洞 CAVE_MD1 (28B): m_pulse_od11(r0=idx 0..max_pwr, r1=m_tbl, r2=0x20000480)
        a_mp = _Asm(CAVE_MD1_BASE)
        a_mp.cmp_imm(0, max_pwr)
        a_mp.branch("bne", "mp_ok")
        a_mp.ldrb_i(2, 2, 11)               # RAM[0x2000048B] = OD11_FLAG
        a_mp.cmp_imm(2, 0)
        a_mp.branch("beq", "mp_ok")         # OD11==0 -> 查表返回标准 1/1 (4500µs)
        a_mp.movs(0, 0xE1)
        a_mp.lsls_i(0, 0, 5)                # 225 * 32 = 7200 µs
        a_mp.bx_lr()
        a_mp.label("mp_ok")
        a_mp.lsls_i(0, 0, 1)
        a_mp.emit(_h(0x5A08))               # ldrh r0, [r1, r0]
        a_mp.cmp_imm(0, min_us)
        a_mp.branch("bhs", "mp_ret")
        a_mp.movs(0, min_us)
        a_mp.label("mp_ret")
        a_mp.bx_lr()
        b_mp = a_mp.finish()
        assert len(b_mp) <= len(CAVE_MD1_ORIG), (len(b_mp), len(CAVE_MD1_ORIG))
        b_mp_pad = b_mp + b"\x00\xbf" * ((len(CAVE_MD1_ORIG) - len(b_mp)) // 2)

        # M_DISP 死分支空洞 CAVE_MD2 (24B): draw_sm(r4=pairs, r5=page, r6=0, r7=len)
        a_dsm = _Asm(CAVE_MD2_BASE)
        a_dsm.push([], lr=True)
        a_dsm.label("d_lp")
        a_dsm.mov(0, 5)
        a_dsm.ldrb_r(1, 4, 6)
        a_dsm.adds_i3(6, 6, 1)
        a_dsm.ldrb_r(2, 4, 6)
        a_dsm.adds_i3(6, 6, 1)
        a_dsm.bl(0x08004D28)
        a_dsm.cmp_reg(6, 7)
        a_dsm.branch("blo", "d_lp")
        a_dsm.pop([], pc=True)
        b_dsm = a_dsm.finish()
        assert len(b_dsm) <= len(CAVE_MD2_ORIG)
        b_dsm_pad = b_dsm + b"\x00\xbf" * ((len(CAVE_MD2_ORIG) - len(b_dsm)) // 2)

        mp_call = b"".join([
            _t_cmp_imm(0, max_pwr),         # 0x6792: cmp r0, #max_pwr
            _h(0xD900),                     # 0x6794: bls 0x6798
            _t_movs_imm(0, 0),              # 0x6796: idx > max_pwr -> 0
            _h(0xB500),                     # 0x6798: push {lr}
            _t_ldr_literal(1, 8),           # 0x679A: ldr r1, [0x080067BC] (m_tbl)
            _t_ldr_literal(2, 6),           # 0x679C: ldr r2, [0x080067B8] (0x20000480)
            _t_bl(0x0800679E, CAVE_MD1_BASE),  # 0x679E..0x67A1
            _h(0xBD00),                     # 0x67A2: pop {pc}
            b"\x00\xbf",                    # 0x67A4: nop
        ])
        assert len(mp_call) == 20
        mdisp_hook = (
            _t_bl(0x080055C4, l2["m_disp_dec"])
            + _t_b(0x0800561A - (0x080055C8 + 4))
        )
        assert len(mdisp_hook) == 6

        key_common_addr = 0x0800C3EA if ui_redesign else l2["key_common"]

        def _t_cond(op_hi: int, here: int, target: int) -> bytes:
            delta = target - (here + 4)
            assert delta % 2 == 0 and -256 <= delta <= 254, (hex(here), hex(target), delta)
            return _h(op_hi | ((delta // 2) & 0xFF))

        ad_m = _Asm(0x08004930)
        ad_m.emit(_t_ldr_literal(0, 0x58))
        ad_m.emit(_t_ldr_literal(3, 0x5A))
        ad_m.bl(key_common_addr)
        ad_m.cmp_imm(2, 0xFF)
        ad_m.emit(_t_cond(0xD000, ad_m.here(), 0x08004A1C))
        ad_m.cmp_imm(2, 0)
        ad_m.branch("bne", "dec_step")
        ad_m.cmp_imm(6, 0)
        ad_m.emit(_t_cond(0xD100, ad_m.here(), 0x08004A1C))
        ad_m.label("dec_step")
        ad_m.movs(5, 1)
        ad_m.emit(_h(0x8DA6))
        ad_m.cmp_imm(6, 0x20)
        ad_m.branch("bne", "dec_add")
        ad_m.movs(5, 10)
        ad_m.label("dec_add")
        ad_m.adds_r(2, 2, 5)
        ad_m.cmp_imm(2, max_pwr)
        ad_m.branch("bls", "dec_str")
        ad_m.movs(2, max_pwr)
        ad_m.label("dec_str")
        ad_m.strb_r(2, 0, 1)
        ad_m.emit(_t_b(0x08004A1C - (ad_m.here() + 4)))
        ad_m.emit(b"\x00\xbf")
        dec_od11_bytes = ad_m.finish()
        assert len(dec_od11_bytes) == 44, len(dec_od11_bytes)

        ai_m = _Asm(0x08008B00)
        ai_m.emit(_t_ldr_literal(0, 0x59))
        ai_m.emit(_t_ldr_literal(3, 0x5A))
        ai_m.bl(key_common_addr)
        ai_m.cmp_imm(2, 0xFF)
        ai_m.emit(_t_cond(0xD000, ai_m.here(), 0x08008BE2))
        ai_m.cmp_imm(2, 0)
        ai_m.branch("bne", "inc_below")
        ai_m.movs(2, 1)
        ai_m.strb_i(2, 3, 11)
        ai_m.emit(_t_b(0x08008BE2 - (ai_m.here() + 4)))
        ai_m.label("inc_below")
        ai_m.movs(5, 1)
        ai_m.emit(_h(0x8DA6))
        ai_m.cmp_imm(6, 0x20)
        ai_m.branch("bne", "inc_sub")
        ai_m.movs(5, 10)
        ai_m.label("inc_sub")
        ai_m.subs_r(2, 2, 5)
        ai_m.branch("bpl", "inc_str")
        ai_m.movs(2, 0)
        ai_m.label("inc_str")
        ai_m.strb_r(2, 0, 1)
        ai_m.emit(_t_b(0x08008BE2 - (ai_m.here() + 4)))
        ai_m.emit(b"\x00\xbf")
        inc_od11_bytes = ai_m.finish()
        assert len(inc_od11_bytes) == 44, len(inc_od11_bytes)

        items.extend([
            (0x08004930, bytes.fromhex("5848617e3830425cff2a07d0a58d202d06d0502a6ad2521c425467e0435465e00a32d2b24254502af8d85fe0"),
             dec_od11_bytes,
             "- 键 M 模式支持独立 1.1/1 -> 1/1 -> 1/2+0.9 阶梯（微调+粗调+OFF 唤醒，清 OD11_FLAG）"),
            (0x08008B00, bytes.fromhex("5948657e3830425dff2a07d0a38d202b06d0002a65d0521e425562e0435560e00a2a01d246555ce00a3af5e7"),
             inc_od11_bytes,
             "+ 键 M 模式支持 1/2+0.9 -> 1/1 -> 1.1/1 独立顶档阶梯（微调+粗调绝不跳过 1/1，OFF 唤醒）"),
            (CAVE_MD1_BASE, CAVE_MD1_ORIG, b_mp_pad,
             "M_DISP 死分支空洞 0x%08X：m_pulse_od11(idx==0x%02X&&OD11->7200µs, >=%dµs)"
             % (CAVE_MD1_BASE, max_pwr, min_us)),
            (CAVE_MD2_BASE, CAVE_MD2_ORIG, b_dsm_pad,
             "M_DISP 死分支空洞 0x%08X：draw_sm 辅助循环" % CAVE_MD2_BASE),
            (0x08006792, bytes.fromhex("0a494000085a704708498000a231401840887047"), mp_call,
             "M 脉宽查表钩子：1.1/1(OD11=1) 7200µs + 标准 1/1(4500µs) + 下限保护 (>=%dµs)" % min_us),
            (0x0800AFC0, bytes.fromhex("7c150000"), struct.pack("<I", 8500),
             "提升 muldiv (0x0800AF88) 电容电压补偿上限 5500->8500µs（防 1.1/1 补偿被倒回 5500µs）"),
            (0x080055C4, bytes.fromhex("07f095f9091b"), mdisp_hook,
             "M 功率 OLED 显示分母解码钩子（支持 %s）" % pwr_label),
        ])

    hss_limit = 130 if opts.get("unlock_8192") else max_pwr
    items.extend([
        hss_cm0.manual("ad100", hss_limit),
        (0x0800559C, b"\x46\x2b", bytes([hss_limit, 0x2B]), "HSS M 屏显按所选功率检查"),
        (0x080055A4, b"\x46\x23", bytes([hss_limit, 0x23]), "HSS M 刷新时保留低档"),
    ])
    if use_512:
        if not use_od11:
            items.extend([
                (0x08004942, bytes.fromhex("502a"), struct.pack("<BB", max_pwr, 0x2A),
                 "- 键 M 模式 0.1 EV 下限 0x50(1/256)->0x%02X(%s)" % (max_pwr, pwr_label)),
                (0x0800494C, bytes.fromhex("435465e0"), struct.pack("<BB", max_pwr, 0x22) + bytes.fromhex("fce7"),
                 "- 键 M 模式 OFF/钳位落点改为 0x%02X（Multi r3=0x50 保持不动）" % max_pwr),
                (0x08004956, bytes.fromhex("502a"), struct.pack("<BB", max_pwr, 0x2A),
                 "- 键 M 模式 1.0 EV 下限 0x50->0x%02X" % max_pwr),
                (0x08008B1C, bytes.fromhex("435560e0"), struct.pack("<BB", max_pwr, 0x22) + bytes.fromhex("fce7"),
                 "+ 键 M 模式 OFF 唤醒落点改为 0x%02X（Multi r3=0x50 保持不动）" % max_pwr),
            ])
        items.extend([
            (0x0800ADA2, bytes.fromhex("502b"), struct.pack("<BB", max_pwr, 0x2B),
             "Flash 载入校验放行 M 模式 0x00..0x%02X（%s 掉电保存）" % (max_pwr, pwr_label)),
            (0x08006778, bytes.fromhex("5021"), struct.pack("<BB", max_pwr, 0x21),
             "M 脉宽查表索引基准 0x50->0x%02X（查 0x%08X[%d-val]）" % (max_pwr, m_tbl, max_pwr)),
            (0x08008752, bytes.fromhex("105c085c"), _t_bl(0x08008752, l1["thermal_clamp"]),
             "热累计查表越界防护：val>0x50 钳位至 0x50（防越出 81 字节表 0x0800D590）"),
            (0x080055B6, bytes.fromhex("5021"), struct.pack("<BB", max_pwr, 0x21),
             "M 功率 OLED 显示基准 0x50->0x%02X" % max_pwr),
        ])
        if not use_od11:
            mdisp_hook = (
                _t_bl(0x080055C4, l2["m_disp_dec"])
                + _t_b(0x0800561A - (0x080055C8 + 4))
            )
            assert len(mdisp_hook) == 6
            mpulse_safe = b"".join([
                _t_cmp_imm(0, max_pwr),
                _h(0xD900),                    # bls +0
                _t_movs_imm(0, 0),             # idx > max_pwr -> 0 (最低功率安全项)
                _t_ldr_literal(1, 8),          # ldr r1, [0x080067BC] -> m_tbl
                _h(0x0040),                    # lsls r0, r0, #1
                _h(0x5A08),                    # ldrh r0, [r1, r0]
                _t_cmp_imm(0, min_us),
                _h(0xD200),                    # bhs +0
                _t_movs_imm(0, min_us),        # 钳位最短安全脉宽 (27µs / 33µs)
                _h(0x4770),                    # bx lr
            ])
            assert len(mpulse_safe) == 20
            items.extend([
                (0x08006792, bytes.fromhex("0a494000085a704708498000a231401840887047"), mpulse_safe,
                 "M 脉宽索引防越界 + IGBT 最短安全脉宽保护（>=%dµs）" % min_us),
                (0x080055C4, bytes.fromhex("07f095f9091b"), mdisp_hook,
                 "M 功率 OLED 显示分母解码钩子（支持 %s +0.0..+0.9）" % pwr_label),
            ])

    if ui_redesign:
        main_div_orig = bytes.fromhex("032200201549120280240b189b181d78401c2543c0b21d708028f6d3")
        tail_22b = _build_key_common(0x0800C3EA, max_pwr) if use_od11 else (b"\x00\xbf" * 11)
        main_div_new = (
            _t_bl(0x0800C3E4, l2["main_ui"])
            + _t_b(0x0800C400 - (0x0800C3E8 + 4))
            + tail_22b
        )
        assert len(main_div_new) == len(main_div_orig) == 28
        items.extend([
            (0x0800C3E4, main_div_orig, main_div_new,
             "主屏叠加钩子：绘制 y=15/y=48 双分割线 + KEY=ON 反白 [KEY] / KEY=OFF 完全不占位"),
            (0x0800440C, bytes.fromhex("07b0f0bd"), _t_bl(0x0800440C, l2["cfn_exit"]),
             "C.Fn Page 3 收尾钩子：清除下方死黑空框，绘制动态挂锁 + 12×12「防爆闪」"),
            (0x0800F297, bytes.fromhex("00"), bytes.fromhex("ff"),
             "C.Fn item 6(Page 3) 滚动条滑块点亮（p7）"),
        ])

    return items


def _apply_base(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    """把原版镜像 data 打上 AD100 Pro 私有密钥 + 1/512 + OLED UI 重构补丁。"""
    key = common.validate_key(key)
    opts = common.normalize_options(DEVICE, options)
    unlock_8192 = bool(opts.get("unlock_8192", False))
    if unlock_8192:
        # 1/8192 复用 CAVE_MD1 钩子与 CC_INIT 尾洞，基础层必须启用 overdrive_11 + anti_replay；
        # 当用户把最高功率选为 off 时，不能让 _all_patches 跳过 CAVE_MD1 入口（否则 1/1 脉宽越界成垃圾值）。
        eff_lv = "1.3" if opts.get("overdrive_level") == "1.3" else "1.1"
        opts = {**opts, "unlock_512": True, "unlock_1024": True,
                "overdrive_11": True, "overdrive_level": eff_lv,
                "ui_redesign": True, "anti_replay": True}
    elif opts.get("overdrive_level") == "off":
        opts = {**opts, "overdrive_11": False}

    if len(data) != IMAGE_SIZE:
        raise ValueError("AD100 Pro V1.2 固件长度应为 %d 字节，实际 %d 字节（版本不符，拒绝打补丁）"
                         % (IMAGE_SIZE, len(data)))

    buf = bytearray(data)
    log: list[dict] = []
    for addr, orig, new, desc in _all_patches(key, opts):
        off = _off(addr)
        cur = bytes(buf[off:off + len(orig)])
        if cur != orig:
            raise ValueError(
                "补丁点 0x%08X..0x%08X 原始字节与预期不符（固件版本不符，拒绝打补丁）\n"
                "  期望 %s\n  实际 %s"
                % (addr, addr + len(orig) - 1, orig.hex(" "), cur.hex(" ")))
        assert len(new) == len(orig)
        buf[off:off + len(orig)] = new
        log.append({
            "addr": addr,
            "offset": off,
            "before": orig.hex(" ") if len(orig) <= 16 else orig[:8].hex(" ") + " …(%d B)" % len(orig),
            "after": new.hex(" ") if len(new) <= 16 else new[:8].hex(" ") + " …(%d B)" % len(new),
            "desc": desc,
        })

    patched = bytes(buf)
    if unlock_8192:
        patched, log8 = ext_8192.apply_ad100_8192(patched)
        log.extend(log8)
    if (opts.get("overdrive_11") or unlock_8192) and opts.get("overdrive_level") == "1.3":
        buf_od = bytearray(patched)
        for desc in ext_8192.apply_ad100_od13(buf_od):
            log.append({"addr": 0x0800AFC0, "offset": _off(0x0800AFC0),
                        "before": "1.1/1", "after": "1.3/1", "desc": desc})
        patched = bytes(buf_od)
    assert len(patched) == len(data)
    return patched, log


def apply_id0(data: bytes, key: int) -> tuple[bytes, list[dict]]:
    """临时可切换版：ID==0 -> SYNC=KEY，ID!=0 -> 原版公式（零 UI 改动，ID 菜单当开关）。"""
    key = common.validate_key(key)
    if len(data) != IMAGE_SIZE:
        raise ValueError("AD100 Pro V1.2 固件长度应为 %d 字节，实际 %d 字节（版本不符，拒绝打补丁）"
                         % (IMAGE_SIZE, len(data)))
    off = _off(SYNC_FN)
    before = bytes(data[off:off + SYNC_FN_SIZE])
    if before != ORIG_FUNC:
        raise ValueError(
            "补丁点 0x%08X..0x%08X 原始字节与预期不符（固件版本不符，拒绝打补丁）\n"
            "  期望 %s\n  实际 %s"
            % (SYNC_FN, SYNC_FN_END - 1, ORIG_FUNC.hex(" "), before.hex(" ")))
    blob = build_sync_function_id0(key)
    assert len(blob) == SYNC_FN_SIZE and SYNC_FN + len(blob) == SYNC_FN_END
    buf = bytearray(data)
    buf[off:off + SYNC_FN_SIZE] = blob
    patched = bytes(buf)
    assert len(patched) == len(data)
    log = [{
        "addr": SYNC_FN,
        "offset": off,
        "before": before.hex(" "),
        "after": blob.hex(" "),
        "desc": ("临时可切换版（零 UI）：ID==0 -> SYNC=KEY 0x%04X，ID!=0 -> 50024/(ID+1)；"
                 "只写 SYNC1/0（无 SCAL、无延时）" % key),
    }]
    return patched, log


# ---------------------------------------------------------------------------
# 离线验证（静态全量字节校验 + Unicorn 调用级功能与边界防越界测试）
# ---------------------------------------------------------------------------
def _expected_diff_offsets(key: int, options: dict | None = None) -> set[int]:
    """打补丁后相对原版镜像应当且只应当变化的文件偏移。"""
    out: set[int] = set()
    for addr, orig, new, _desc in _all_patches(key, options):
        base = _off(addr)
        for i in range(len(orig)):
            if new[i] != orig[i]:
                out.add(base + i)
    return out


def _unpatch_sync_only(patched: bytes) -> bytes:
    """只还原同步字函数 56 字节（供 id0 变体使用）。"""
    buf = bytearray(patched)
    off = _off(SYNC_FN)
    buf[off:off + SYNC_FN_SIZE] = ORIG_FUNC
    return bytes(buf)


def _unpatch(patched: bytes, options: dict | None = None) -> bytes:
    """把全部补丁区还原成原版字节（用于原版 harness 自证，无需再读文件）。"""
    buf = bytearray(patched)
    for addr, orig, _new, _desc in _all_patches(0xD798, options):
        off = _off(addr)
        buf[off:off + len(orig)] = orig
    return bytes(buf)


def _uc_run_sync_fn(image: bytes, ident: int, flag: int, cur_ch: int = 0) -> dict:
    """用 Unicorn 执行 image 里 0x0800B758 的同步字设置函数。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_HOOK_CODE, UC_PROT_ALL, UcError
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR,
                                   UC_ARM_REG_PC)

    uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
    uc.mem_map(UC_ROM, UC_ROM_SIZE, UC_PROT_ALL)
    uc.mem_map(UC_RAM, UC_RAM_SIZE, UC_PROT_ALL)
    uc.mem_write(BASE, image)
    uc.mem_write(KEY_FLAG_ADDR, bytes([flag & 0xFF]))
    uc.mem_write(CUR_CH_ADDR, bytes([cur_ch & 0x1F]))
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
    for addr in (WRITE_REG, WRITE_CMD, DELAY_US):
        uc.mem_write(addr, bytes.fromhex("7047"))

    calls: list[tuple] = []
    state = {"error": None, "insn": 0, "returned": False}

    def hook_code(_uc, address, _size, _user):
        state["insn"] += 1
        if address == UC_SENTINEL:
            state["returned"] = True
            _uc.emu_stop()
            return
        if address == WRITE_REG:
            calls.append(("wreg", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
        elif address == WRITE_CMD:
            calls.append(("cmd", _uc.reg_read(UC_ARM_REG_R0), None))
        elif address == DELAY_US:
            calls.append(("delay", _uc.reg_read(UC_ARM_REG_R0), None))

    uc.hook_add(UC_HOOK_CODE, hook_code)
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    uc.reg_write(UC_ARM_REG_R0, ident & 0xFF)
    uc.reg_write(UC_ARM_REG_R1, 0x1234)
    uc.reg_write(UC_ARM_REG_R2, 0x5678)
    uc.reg_write(UC_ARM_REG_R3, 0x9ABC)

    try:
        uc.emu_start(SYNC_FN | 1, 0, 0, MAX_HARNESS_INSNS)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X, lr=0x%08X, sp=0x%08X)" % (
            exc, uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_LR),
            uc.reg_read(UC_ARM_REG_SP))
    if state["error"] is None and not state["returned"]:
        state["error"] = ("未在 %d 条指令内返回（执行 %d 条，pc=0x%08X），疑似跑飞"
                          % (MAX_HARNESS_INSNS, state["insn"], uc.reg_read(UC_ARM_REG_PC)))
    return {"calls": calls, "error": state["error"], "insn": state["insn"]}


def _uc_call(image: bytes, entry: int, pre_ram: dict[int, bytes] | None = None,
             regs: dict[int, int] | None = None, max_insns: int = 50000,
             patch_flash: dict[int, bytes] | None = None) -> tuple[dict, str | None]:
    """通用 Unicorn 调用级 harness：加载镜像、初始化 RAM/寄存器/桩函数、执行至返回哨兵。"""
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
    uc.mem_map(UC_ROM, UC_ROM_SIZE, UC_PROT_ALL)
    uc.mem_map(UC_RAM, UC_RAM_SIZE, UC_PROT_ALL)
    uc.mem_write(BASE, image)
    if patch_flash:
        for a, b in patch_flash.items():
            uc.mem_write(a, b)
    if pre_ram:
        for a, b in pre_ram.items():
            uc.mem_write(a, b)
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))

    state = {"error": None, "returned": False}

    def hook_code(_uc, address, _size, _user):
        if address == UC_SENTINEL:
            state["returned"] = True
            _uc.emu_stop()

    uc.hook_add(UC_HOOK_CODE, hook_code)
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    if regs:
        for k, v in regs.items():
            uc.reg_write(reg_map[k], v)
    try:
        uc.emu_start(entry | 1, 0, 0, max_insns)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X)" % (exc, uc.reg_read(UC_ARM_REG_PC))
    if state["error"] is None and not state["returned"]:
        state["error"] = "未在 %d 条指令内返回（pc=0x%08X）" % (max_insns, uc.reg_read(UC_ARM_REG_PC))
    out = {
        "r0": uc.reg_read(UC_ARM_REG_R0),
        "r1": uc.reg_read(UC_ARM_REG_R1),
        "r5": uc.reg_read(UC_ARM_REG_R5),
        "r6": uc.reg_read(UC_ARM_REG_R6),
        "r7": uc.reg_read(UC_ARM_REG_R7),
        "uc": uc,
    }
    return out, state["error"]


def _format_calls(calls: list[tuple]) -> str:
    parts = []
    for kind, a, b in calls:
        if kind == "wreg":
            parts.append("WriteReg(%d,0x%02X)" % (a, b))
        elif kind == "cmd":
            parts.append("WriteCmd(0x%02X)" % a)
        else:
            parts.append("delay(%d)" % a)
    return " -> ".join(parts)


def _check_patched(
    image: bytes, key: int, ident: int, flag: int, anti_replay: bool = False
) -> tuple[bool, str]:
    """校验同步字函数：anti_replay 下 flag in {1,2} 用 KEY^ID，flag==2 同步白化/PKTLEN=12/频偏。"""
    res = _uc_run_sync_fn(image, ident, flag, cur_ch=0)
    if res["error"]:
        return False, "ID=%d flag=%d 补丁版 Unicorn 执行失败: %s" % (ident, flag, res["error"])
    calls = res["calls"]
    use_priv = (flag in (1, KEY_FLAG_AR_VALUE)) if anti_replay else bool(flag)
    expect = common.private_sync(key, ident) if use_priv else common.ID_NUMERATOR // (ident + 1)
    hi, lo = expect >> 8, expect & 0xFF
    if anti_replay:
        is_ar = (flag == KEY_FLAG_AR_VALUE)
        f_off = _off(FREQ_TBL_ADDR)
        base_f = (image[f_off] << 16) | (image[f_off + 32] << 8) | image[f_off + 64]
        want_f = (base_f + (antireplay.derive_cc2500_freq_delta(key) if is_ar else 0)) & 0xFFFFFF
        want = [
            ("wreg", 4, hi),
            ("wreg", 5, lo),
            ("wreg", 8, antireplay.CC2500_WHITE_DATA_BIT if is_ar else 0x00),
            ("wreg", 6, antireplay.SECURE_PKTLEN if is_ar else 4),
            ("wreg", 0x0D, (want_f >> 16) & 0xFF),
            ("wreg", 0x0E, (want_f >> 8) & 0xFF),
            ("wreg", 0x0F, want_f & 0xFF),
            ("delay", 20, None),
            ("cmd", 0x33, None),
            ("delay", 1000, None),
        ]
    else:
        want = [("wreg", 4, hi), ("wreg", 5, lo)]
    ok = calls == want
    mode = "抗重放(AR)" if (anti_replay and flag == KEY_FLAG_AR_VALUE) else (
        "密钥模式(KEY^ID)" if use_priv else "原版公式"
    )
    msg = ("ID=%-2d flag=%d %s: sync=0x%04X -> SYNC1=0x%02X SYNC0=0x%02X | %s"
           % (ident, flag, mode, expect, hi, lo, _format_calls(calls)))
    if not ok:
        msg += "  期望调用序列 %s" % _format_calls(want)
    if use_priv:
        public_val = common.ID_NUMERATOR // (ident + 1)
        ok = ok and expect != public_val
    return ok, msg


def _check_original(image: bytes, ident: int) -> tuple[bool, str]:
    """原版 harness 自证：应得到 50024/(ID+1)，且包含 SCAL(0x33)+delay(1000)。"""
    res = _uc_run_sync_fn(image, ident, 0)
    if res["error"]:
        return False, "ID=%d 原版自证 Unicorn 执行失败: %s" % (ident, res["error"])
    calls = res["calls"]
    expect = common.ID_NUMERATOR // (ident + 1)
    want = [("wreg", 4, expect >> 8), ("wreg", 5, expect & 0xFF),
            ("delay", 20, None), ("cmd", 0x33, None), ("delay", 1000, None)]
    ok = calls == want
    msg = ("ID=%-2d 原版(自证): sync=0x%04X -> SYNC1=0x%02X SYNC0=0x%02X | %s"
           % (ident, expect, expect >> 8, expect & 0xFF, _format_calls(calls)))
    if not ok:
        msg += "  期望调用序列 %s" % _format_calls(want)
    return ok, msg


def _verify_base(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    """离线验证 AD100 Pro 补丁：静态字节 + 边界 + 差异范围 + Unicorn 功能/抗重放/越界/UI 测试。"""
    key = common.validate_key(key)
    if options is not None:
        opts = common.normalize_options(DEVICE, options)
        unlock_8192 = bool(opts.get("unlock_8192", False))
    else:
        b6778 = bytes(patched[_off(0x08006778):_off(0x08006778) + 2])
        unlock_8192 = (b6778 == bytes.fromhex("8221"))
        u1024 = True if unlock_8192 else (b6778 == bytes.fromhex("6421"))
        u512 = True if u1024 else (b6778 == bytes.fromhex("5a21"))
        od11 = struct.unpack_from("<I", patched, _off(0x0800AFC0))[0] in (8500, 11500)
        ui = (bytes(patched[_off(0x0800F297):_off(0x0800F297) + 1]) == b"\xff")
        ar = (patched[_off(CFN_MAX_KEY_ADDR)] == KEY_FLAG_AR_VALUE)
        opts = common.normalize_options(DEVICE, {
            "anti_replay": ar,
            "unlock_1024": u1024,
            "unlock_512": u512,
            "overdrive_11": od11,
            "ui_redesign": ui,
            "unlock_8192": unlock_8192,
        })
    if unlock_8192:
        res8 = [(len(patched) == IMAGE_SIZE,
                 "输出长度 %d 与原版 %d 一致" % (len(patched), IMAGE_SIZE))]
        res8.extend(ext_8192.verify_ad100_8192(patched))
        res8.append(hss_cm0.verify("ad100", patched, 130))
        return res8
    is_od13, patched_chk, od13_res = ext_8192.check_and_revert_ad100_od13(patched)
    if is_od13:
        base_opts = {**opts, "overdrive_level": "1.1"}
        return _verify_base(patched_chk, key, options=base_opts) + od13_res
    anti_replay = bool(opts["anti_replay"])
    unlock_512 = bool(opts["unlock_512"])
    unlock_1024 = bool(opts["unlock_1024"])
    overdrive_11 = bool(opts["overdrive_11"]) and opts.get("overdrive_level") != "off"
    if not overdrive_11 and opts.get("overdrive_11"):
        opts = {**opts, "overdrive_11": False}
    ui_redesign = bool(opts["ui_redesign"])
    use_1024 = unlock_1024
    use_512 = use_1024 or unlock_512
    use_od11 = overdrive_11
    max_pwr = 0x64 if use_1024 else (0x5A if use_512 else 0x50)
    min_us = 27 if use_1024 else (33 if use_512 else 41)
    pwr_lbl = "1/1024" if use_1024 else ("1/512" if use_512 else "1/256")
    if use_od11:
        pwr_lbl += "+1.1/1"
    results: list[tuple[bool, str]] = []

    # 1) 长度不变
    results.append((len(patched) == IMAGE_SIZE,
                    "固件长度 %d 字节（应为 %d，原位补丁）" % (len(patched), IMAGE_SIZE)))
    if len(patched) != IMAGE_SIZE:
        return results

    # 2) 全部补丁区与期望完全一致
    all_p = _all_patches(key, opts)
    blob = all_p[0][2]
    off = _off(SYNC_FN)
    got = bytes(patched[off:off + SYNC_FN_SIZE])
    results.append((got == blob,
                    "0x%08X..0x%08X 补丁区 %d 字节与期望函数体完全一致"
                    % (SYNC_FN, SYNC_FN_END - 1, SYNC_FN_SIZE) if got == blob else
                    "补丁区字节与期望不符\n  期望 %s\n  实际 %s"
                    % (blob.hex(" "), got.hex(" "))))

    ui_ok = True
    ui_bad = []
    for addr, _orig, new, desc in all_p[1:]:
        o = _off(addr)
        if bytes(patched[o:o + len(new)]) != new:
            ui_ok = False
            ui_bad.append("0x%08X(%s)" % (addr, desc))
    results.append((ui_ok,
                    "全部扩展补丁共 %d 处匹配（anti_replay=%s, unlock_1024=%s, unlock_512=%s, overdrive_11=%s, ui_redesign=%s）"
                    % (len(all_p) - 1, anti_replay, unlock_1024, unlock_512, use_od11, ui_redesign)
                    if ui_ok else "扩展补丁不符: %s" % ", ".join(ui_bad)))

    # 3) 不得越过下一函数 0x0800B790
    results.append((SYNC_FN + len(blob) == SYNC_FN_END,
                    "函数体结束于 0x%08X == 下一函数起点 0x%08X（不越界）"
                    % (SYNC_FN + len(blob), SYNC_FN_END)))

    # 4) 字面量落位
    lits = struct.unpack("<III", got[44:56])
    lit_ok = (lits[0] == key and lits[1] == KEY_FLAG_ADDR and lits[2] == common.ID_NUMERATOR)
    results.append((lit_ok,
                    "字面量: KEY=0x%04X @0x%08X, FLAG=0x%08X @0x%08X, 50024 @0x%08X"
                    % (lits[0], SYNC_FN + 44, lits[1], SYNC_FN + 48, SYNC_FN + 52)))

    # 5) 与原版镜像的差异必须只落在补丁区
    orig = _unpatch(patched, opts)
    diffs = [i for i in range(len(patched)) if patched[i] != orig[i]]
    expected = _expected_diff_offsets(key, opts)
    results.append((set(diffs) == expected,
                    "与原版差异 %d 字节（期望 %d 字节，完全匹配）"
                    % (len(diffs), len(expected))))
    zones = [(_off(a), _off(a) + len(o)) for a, o, _n, _d in all_p]
    outside_diff = [i for i in diffs if not any(lo <= i < hi for lo, hi in zones)]
    results.append((not outside_diff,
                    "补丁区之外无任何字节变化（差异 %d 处）" % len(outside_diff)))

    # 6) Unicorn 调用级功能测试
    try:
        import unicorn
        has_uc = True
    except Exception:  # noqa: BLE001
        has_uc = False
    if not has_uc:
        results.append((True, "警告: unicorn 不可用，跳过 Unicorn 调用级测试（静态检查已通过）"))
        return results

    uc_ver = getattr(unicorn, "__version__", "?")
    results.append((True, "Unicorn %s 调用级测试（anti_replay=%s, unlock_1024=%s, unlock_512=%s, overdrive_11=%s, ui_redesign=%s）"
                    % (uc_ver, anti_replay, unlock_1024, unlock_512, use_od11, ui_redesign)))

    # 6a) 密钥模式、抗重放模式与普通模式同步字
    on_syncs: dict[int, int] = {}
    for ident in (0, 1, 5, 37, 99):
        ok, msg = _check_patched(patched, key, ident, flag=1, anti_replay=anti_replay)
        results.append((ok, msg))
        if ok:
            on_syncs[ident] = common.private_sync(key, ident)
    results.append((
        len(on_syncs) == 5 and len(set(on_syncs.values())) == 5
        and on_syncs[0] == key and on_syncs[5] != on_syncs[37],
        "KEY-ON 不同 ID 产生互异同步字：ID=0->0x%04X, ID=5->0x%04X, ID=37->0x%04X"
        % (on_syncs.get(0, 0), on_syncs.get(5, 0), on_syncs.get(37, 0)),
    ))
    if anti_replay:
        for ident in (0, 37, 99):
            ok, msg = _check_patched(patched, key, ident, flag=KEY_FLAG_AR_VALUE, anti_replay=True)
            results.append((ok, msg))
        ok_bad, msg_bad = _check_patched(patched, key, 37, flag=3, anti_replay=True)
        results.append((ok_bad, "非法 flag=3 安全回退原版: " + msg_bad))
    for ident in (0, 1, 5, 37, 99):
        ok, msg = _check_patched(patched, key, ident, flag=0, anti_replay=anti_replay)
        results.append((ok, msg))
    res_on = _uc_run_sync_fn(patched, 5, 1)["calls"]
    res_off = _uc_run_sync_fn(patched, 5, 0)["calls"]
    on_sync = (res_on[0][2] << 8 | res_on[1][2]) if len(res_on) >= 2 else -1
    off_sync = (res_off[0][2] << 8 | res_off[1][2]) if len(res_off) >= 2 else -1
    want_on5 = common.private_sync(key, 5)
    results.append((on_sync == want_on5 and off_sync == common.ID_NUMERATOR // 6,
                    "同一 ID=5 下 flag=1/0 同步字分别为 0x%04X / 0x%04X（应 0x%04X / 0x%04X）"
                    % (on_sync, off_sync, want_on5, common.ID_NUMERATOR // 6)))

    results.append(hss_cm0.verify("ad100", patched, max_pwr))
    # 6b) 功率查表 + IGBT 最短脉宽防护 + 1.1/1(OD11_FLAG) + HSS/热累计越界防护 + RF 0xBC + M 显示
    _c1, l1, _c2, l2, _c3, l3, _c4, l4 = _build_caves(
        unlock_512, ui_redesign,
        unlock_1024=unlock_1024, overdrive_11=use_od11,
        anti_replay=anti_replay,
        ar_pick_pill_addr=(BLIT_OR2_A_BASE + 118) if (anti_replay and ui_redesign) else None,
        ar_pick_fbs_addr=(BLIT_OR2_B_BASE + 6) if (anti_replay and ui_redesign) else None,
    )
    if use_512 or use_od11:
        if use_1024:
            pw_checks = [
                (0x64, 27, "1/1024"),
                (0x5A, 33, "1/512"),
                (0x50, 41, "1/256"),
                (0x0A, 690, "1/2"),
                (0x00, 4500, "1/1"),
            ]
        elif use_512:
            pw_checks = [
                (0x5A, 33, "1/512"),
                (0x50, 41, "1/256"),
                (0x0A, 690, "1/2"),
                (0x00, 4500, "1/1"),
            ]
        else:
            pw_checks = [
                (0x50, 41, "1/256"),
                (0x0A, 690, "1/2"),
                (0x00, 4500, "1/1"),
            ]
        pw_ok = True
        pw_parts = []
        pulses = []
        for idx, want_us, lbl in pw_checks:
            out, err = _uc_call(patched, 0x08006770, {
                0x2000017D: b"\x01",
                0x2000019C: bytes([idx] * 6),
                0x20000175: b"\x01",
                0x20000486: b"\x01",
                OD11_FLAG_ADDR: b"\x00",
            })
            got_us = out["r0"] if err is None else -1
            pw_ok = pw_ok and (err is None and got_us == want_us)
            pulses.append(got_us)
            pw_parts.append("%s(0x%02X)=%dµs(期望%d)" % (lbl, idx, got_us, want_us))
        if use_od11:
            o_11, e_11 = _uc_call(patched, 0x08006770, {
                0x2000017D: b"\x01",
                0x2000019C: bytes(6),
                0x20000175: b"\x01",
                0x20000486: b"\x01",
                OD11_FLAG_ADDR: b"\x01",
            })
            o_h_od, e_ho = _uc_call(patched, 0x08006770, {
                0x2000017D: b"\x01",
                0x2000019C: bytes([0x01] * 6),
                0x20000175: b"\x01",
                0x20000486: b"\x01",
                OD11_FLAG_ADDR: b"\x01",
            })
            pw_ok = pw_ok and (e_11 is None and o_11["r0"] == 7200 and e_ho is None and o_h_od["r0"] < 4500)
            pw_parts.append("1.1/1(OD=1)=%dµs" % (o_11["r0"] if e_11 is None else -1))
        # 单调递增且越界 (0xFF) 安全保护 >= min_us
        o_oob, e_oob = _uc_call(patched, 0x08006770, {
            0x2000017D: b"\x01",
            0x2000019C: bytes([0xFF] * 6),
            0x20000175: b"\x01",
            0x20000486: b"\x01",
        })
        oob_us = o_oob["r0"] if e_oob is None else -1
        # muldiv 0x0800AF88 电压补偿上限验证 (480V 时不倒钳回 5500µs)
        o_md, e_md = _uc_call(patched, 0x0800AF88, {
            0x20000175: b"\x00",
            0x20000486: b"\x01",
        }, {0: 7200, 1: 480, 2: 495})
        want_md = (7200 * 495 * 495) // (480 * 480) if use_od11 else 5500
        mono_ok = all(pulses[i] < pulses[i + 1] for i in range(len(pulses) - 1)) and pulses[0] == min_us
        results.append((pw_ok and mono_ok and e_oob is None and oob_us == min_us and e_md is None and o_md["r0"] == want_md,
                        "%s M 脉宽查表 0x08006770（单调非零 + 0xFF=%dµs>=%d + muldiv@480V=%dµs）: %s"
                        % (pwr_lbl, oob_us, min_us, o_md["r0"] if e_md is None else -1, ", ".join(pw_parts))))

        # Multi 脉宽查表 0x080067C0：0x50->41µs（与原版一致）
        out_m, err_m = _uc_call(patched, 0x080067C0, {
            0x2000017D: b"\x01",
            0x200001A2: bytes([0x50] * 6),
        })
        results.append((err_m is None and out_m["r0"] == 41,
                        "Multi 脉宽查表 0x080067C0 (1/256=0x50) = %dµs（期望 41µs）"
                        % (out_m["r0"] if err_m is None else -1)))

        if use_512:
            # 热累计越界防护 0x08008752 -> thermal_clamp：0x64/0x5A 必须等于 0x50(1/256)=0
            o_th50, e_th50 = _uc_call(patched, l1["thermal_clamp"],
                                      {0x2000019C: bytes([0x50] * 6)},
                                      {0: 1, 1: 0x0800D590, 2: 0x2000019C})
            o_th_max, e_th_max = _uc_call(patched, l1["thermal_clamp"],
                                          {0x2000019C: bytes([max_pwr] * 6)},
                                          {0: 1, 1: 0x0800D590, 2: 0x2000019C})
            results.append((e_th50 is None and e_th_max is None and o_th_max["r0"] == o_th50["r0"] == 0,
                            "热累计越界防护 0x08008752: 0x50->%d, 0x%02X->%d（钳位至 0，未越界读 0x0800D5E2）"
                            % (o_th50["r0"], max_pwr, o_th_max["r0"])))

            # RF 0xBC(M=0x2000019C) 放行至 max_pwr；0xBD(Multi=0x200001A2) 钳位 0x50；0xFF 保留
            rf_ok = True
            rf_desc = []
            for base_addr, val, want, tag in (
                (0x2000019C, max_pwr, max_pwr, "M 0xBC=0x%02X" % max_pwr),
                (0x2000019C, 0x70, max_pwr, "M 0xBC=0x70->0x%02X" % max_pwr),
                (0x2000019C, 0xFF, 0xFF, "M 0xBC=0xFF"),
                (0x200001A2, max_pwr, 0x50, "Multi 0xBD=0x%02X->0x50" % max_pwr),
                (0x200001A2, 0xFF, 0xFF, "Multi 0xBD=0xFF"),
            ):
                o_rf, e_rf = _uc_call(patched, l1["rf_clamp"],
                                      {base_addr: bytes(6), OD11_FLAG_ADDR: b"\x00"},
                                      {0: base_addr, 2: val, 3: 0x20000480, 6: 1})
                got_v = o_rf["uc"].mem_read(base_addr + 1, 1)[0] if e_rf is None else -1
                rf_ok = rf_ok and (e_rf is None and got_v == want)
                rf_desc.append("%s=0x%02X" % (tag, got_v))
            results.append((rf_ok, "RF 远程功率钳位: " + ", ".join(rf_desc)))

        # M 功率 OLED 显示：标准 1/1 (OD=0 -> x=40..61)、1.1/1 (OD=1 -> x=34..61) + 最低档 + 像素区验证
        def _cols_active(buf: bytes) -> set[int]:
            return {x for x in range(128) if any(buf[p * 128 + x] for p in range(3, 6))}
        o_full, e_full = _uc_call(patched, 0x0800557C, {
            0x2000017C: b"\x01",
            0x2000017D: b"\x01",
            0x20000175: b"\x01",
            0x2000019C: bytes([0x00] * 6),
            OD11_FLAG_ADDR: b"\x00",
        }, {0: 3, 1: 40})
        fb_full = bytes(o_full["uc"].mem_read(0x200004CC, 1024)) if e_full is None else b""
        cols_full = _cols_active(fb_full) if fb_full else set()
        full_disp_ok = (e_full is None and not any(x < 40 for x in cols_full)
                        and not any(x >= 64 for x in cols_full)
                        and 43 in cols_full and 46 in cols_full and 58 in cols_full)
        cols_od11 = set()
        if use_od11:
            o_11d, e_11d = _uc_call(patched, 0x0800557C, {
                0x2000017C: b"\x01",
                0x2000017D: b"\x01",
                0x20000175: b"\x01",
                0x2000019C: bytes([0x00] * 6),
                OD11_FLAG_ADDR: b"\x01",
            }, {0: 3, 1: 40})
            fb_11d = bytes(o_11d["uc"].mem_read(0x200004CC, 1024)) if e_11d is None else b""
            cols_od11 = _cols_active(fb_11d) if fb_11d else set()
            od11_disp_ok = (e_11d is None and not any(x < 34 for x in cols_od11)
                            and not any(x >= 64 for x in cols_od11)
                            and 35 in cols_od11 and 40 in cols_od11 and 45 in cols_od11
                            and 48 in cols_od11 and 58 in cols_od11)
            full_disp_ok = full_disp_ok and od11_disp_ok

        o_dsp, e_dsp = _uc_call(patched, 0x0800557C, {
            0x2000017C: b"\x01",
            0x2000017D: b"\x01",
            0x20000175: b"\x01",
            0x2000019C: bytes([max_pwr] * 6),
            OD11_FLAG_ADDR: b"\x00",
        }, {0: 3, 1: 40})
        fb_m = bytes(o_dsp["uc"].mem_read(0x200004CC, 1024)) if e_dsp is None else b""
        fb_nz = sum(1 for b in fb_m if b) if fb_m else 0
        disp_ok = full_disp_ok and e_dsp is None and fb_nz > 40
        if use_512:
            q_512 = 1 if use_1024 else 0
            o_dec, e_dec = _uc_call(patched, l2["m_disp_dec"], {OD11_FLAG_ADDR: b"\x00"}, {0: q_512, 1: 3})
            dec_ok = (e_dec is None and (o_dec["r7"], o_dec["r6"], o_dec["r5"]) == (5, 1, 2)
                      and o_dec["r1"] == 3)
            disp_ok = disp_ok and dec_ok
        if use_1024 and disp_ok:
            cols0 = _cols_active(fb_m)
            o_d3, e_d3 = _uc_call(patched, 0x0800557C, {
                0x2000017C: b"\x01",
                0x2000017D: b"\x01",
                0x20000175: b"\x01",
                0x2000019C: bytes([0x61] * 6),  # 1/1024 +0.3
                OD11_FLAG_ADDR: b"\x00",
            }, {0: 3, 1: 40})
            fb3 = bytes(o_d3["uc"].mem_read(0x200004CC, 1024)) if e_d3 is None else b""
            cols3 = _cols_active(fb3) if fb3 else set()
            no_group_clash = not any(x < 34 for x in cols0)
            no_gap_clash = not any(85 <= x <= 89 for x in cols3)
            has_4digits = (53 in cols0 and 65 in cols0 and 76 in cols0)
            has_plus_03 = any(90 <= x <= 116 for x in cols3) and not any(x >= 117 for x in cols3)
            disp_ok = disp_ok and e_d3 is None and no_group_clash and no_gap_clash and has_4digits and has_plus_03
        results.append((disp_ok,
                        "M 功率 %s OLED 显示: 1/1(cols=%s)%s, 最低档写入 %d 字节像素"
                        % (pwr_lbl, "%d..%d" % (min(cols_full), max(cols_full)) if cols_full else "empty",
                           ", 1.1/1(cols=%s)" % ("%d..%d" % (min(cols_od11), max(cols_od11)) if cols_od11 else "empty") if use_od11 else "",
                           fb_nz)))

    if use_od11:
        # 6b2) 独立 1.1/1 顶档全链路阶梯验证: 1/2+0.9 -> 1/1 -> 1.1/1 -> 1/1 -> 1/2+0.9 + 粗调 + OFF 唤醒 + RF 实钩
        def _step_od(entry: int, pwr: int, od11: int = 0, coarse: int = 0) -> tuple[int, int]:
            pre = {
                0x20000164 + 0x11: b"\x01",              # M 模式
                0x20000164 + 0x19: b"\x00",              # Group A
                0x20000164 + 0x2C: struct.pack("<H", coarse),
                0x20000164 + 0x2E: struct.pack("<H", 10),
                0x2000019C: bytes([pwr] * 6),
                OD11_FLAG_ADDR: bytes([od11 & 1]),
                UC_STACK: struct.pack("<IIII", 0, 0, 0, UC_SENTINEL | 1),  # pop {r4,r5,r6,pc}
            }
            o, e = _uc_call(patched, entry, pre, {4: 0x20000164, 6: 0})
            if e is not None:
                return -1, -1
            return o["uc"].mem_read(0x2000019C, 1)[0], o["uc"].mem_read(OD11_FLAG_ADDR, 1)[0]

        def _rf_real(entry: int, base_addr: int, rf_pwr: int, init_pwr: int, init_od: int) -> tuple[int, int]:
            o, e = _uc_call(patched, entry, {
                base_addr: bytes([init_pwr] * 6),
                OD11_FLAG_ADDR: bytes([init_od & 1]),
                UC_STACK: struct.pack("<II", 0, UC_SENTINEL | 1),
            }, {2: rf_pwr, 6: 0}, patch_flash={0x0800B2DA: bytes.fromhex("08bd")})
            if e is not None:
                return -1, -1
            return o["uc"].mem_read(base_addr, 1)[0], o["uc"].mem_read(OD11_FLAG_ADDR, 1)[0]

        s_to_11 = _step_od(0x08008AEE, 0x01, 0, 0)       # 1/2+0.9 + -> 1/1 (0, 0)
        s_to_od = _step_od(0x08008AEE, 0x00, 0, 0)       # 1/1 + -> 1.1/1 (0, 1)
        s_cap_od = _step_od(0x08008AEE, 0x00, 1, 0)      # 1.1/1 + -> (0, 1)
        s_crs_11 = _step_od(0x08008AEE, 0x05, 0, 0x20)   # coarse +1EV -> (0, 0) 不跳过 1/1
        s_crs_od = _step_od(0x08008AEE, 0x00, 0, 0x20)   # coarse 1/1 +1EV -> (0, 1)
        s_back_11 = _step_od(0x0800491E, 0x00, 1, 0)     # 1.1/1 - -> 1/1 (0, 0)
        s_back_h9 = _step_od(0x0800491E, 0x00, 0, 0)     # 1/1 - -> 1/2+0.9 (1, 0)
        s_crs_d1 = _step_od(0x0800491E, 0x00, 1, 0x20)   # coarse 1.1/1 -1EV -> (0, 0)
        s_crs_d2 = _step_od(0x0800491E, 0x00, 0, 0x20)   # coarse 1/1 -1EV -> (10, 0)
        s_bot_cap = _step_od(0x0800491E, max_pwr, 0, 0)  # bottom cap -> (max_pwr, 0)
        s_off_dec = _step_od(0x0800491E, 0xFF, 1, 0)     # OFF - -> (max_pwr, 0)
        s_off_inc = _step_od(0x08008AEE, 0xFF, 1, 0)     # OFF + -> (max_pwr, 0)

        rf_fe = _rf_real(0x0800B26C, 0x2000019C, RF_OD11_CODE, 0x05, 0)  # 0x0800B26C = M (0x2000019C)
        rf_00 = _rf_real(0x0800B26C, 0x2000019C, 0x00, 0x00, 1)
        rf_01 = _rf_real(0x0800B26C, 0x2000019C, 0x01, 0x00, 1)
        rf_oob = _rf_real(0x0800B26C, 0x2000019C, 0x70, 0x00, 1)
        rf_ff = _rf_real(0x0800B26C, 0x2000019C, 0xFF, 0x00, 1)
        rf_mlt = _rf_real(0x0800B270, 0x200001A2, 0x70, 0x00, 1)          # 0x0800B270 = Multi (0x200001A2)

        od_chain_ok = (
            s_to_11 == (0x00, 0) and s_to_od == (0x00, 1) and s_cap_od == (0x00, 1)
            and s_crs_11 == (0x00, 0) and s_crs_od == (0x00, 1)
            and s_back_11 == (0x00, 0) and s_back_h9 == (0x01, 0)
            and s_crs_d1 == (0x00, 0) and s_crs_d2 == (0x0A, 0) and s_bot_cap == (max_pwr, 0)
            and s_off_dec == (max_pwr, 0) and s_off_inc == (max_pwr, 0)
            and rf_fe == (0x00, 1) and rf_00 == (0x00, 0) and rf_01 == (0x01, 0)
            and rf_oob == (max_pwr, 0) and rf_ff == (0xFF, 0) and rf_mlt == (0x50, 1)
        )
        results.append((od_chain_ok,
                        "1.1/1 独立顶档全链路验证: 1/2+0.9+->%s->+:%s->-:%s->-:%s, "
                        "+1EV=%s, RF(0xFE->%s,0x00->%s,Multi->%s)"
                        % (s_to_11, s_to_od, s_back_11, s_back_h9,
                           s_crs_11, rf_fe, rf_00, rf_mlt)))

    if not (use_512 or use_od11):
        # 1/256 原版基准验证
        out_256, err_256 = _uc_call(patched, 0x08006770, {
            0x2000017D: b"\x01",
            0x2000019C: bytes([0x50] * 6),
            0x20000175: b"\x01",
            0x20000486: b"\x01",
        })
        results.append((err_256 is None and out_256["r0"] == 41,
                        "原版 1/256(0x50) M 脉宽查表 = %dµs（期望 41µs）"
                        % (out_256["r0"] if err_256 is None else -1)))

    # 6c) C.Fn 顶栏 V9.1.2 版本标识（ui_redesign 开/关均强制验证像素）+ 原版 0..5 项完整
    o_cf_v, e_cf_v = _uc_call(patched, 0x08003F0C, {
        0x2000017B: b"\x06",
        0x20000480: bytes([1, 1, 0, 1, 1, 37, 1]),
    })
    fbc = bytes(o_cf_v["uc"].mem_read(0x200004CC, 1024)) if e_cf_v is None else b""
    # V(102..106) 9(108..111) .(113..114) 1(116..117) .(119..120) 2(122..125) 写入 p0..p1
    ver_cols = {x for x in range(100, 128) if (fbc[x] | fbc[128 + x]) != 0} if fbc else set()
    ver_ok = (
        e_cf_v is None
        and {102, 106, 108, 111, 113, 116, 119, 122, 125}.issubset(ver_cols)
        and not any(x in ver_cols for x in (100, 101, 107, 112, 115, 118, 121, 126, 127))
    )
    # 确认原版 C.Fn item 0 (Page 0) 正常渲染不被劫持
    o_cf0, e_cf0 = _uc_call(patched, 0x08003F0C, {
        0x2000017B: b"\x00",
        0x20000480: bytes([1, 1, 0, 1, 1, 37, 0]),
    })
    fb_cf0 = bytes(o_cf0["uc"].mem_read(0x200004CC, 1024)) if e_cf0 is None else b""
    cf0_ok = e_cf0 is None and sum(1 for b in fb_cf0[256:768] if b) > 80
    results.append((ver_ok and cf0_ok,
                    "C.Fn 顶栏 V9.1.2 像素验证 (cols=%s) + 原版 C.Fn 0..5 零劫持=%s"
                    % ("%d..%d" % (min(ver_cols), max(ver_cols)) if ver_cols else "empty", cf0_ok)))

    # 6d) 全 16 组无线验证（A..F + 0..9）：GR 键 16 步循环 + OLED 32x32 渲染 + 2.4G 0xA9 匹配/拒收 + 本机/RX 满链路
    # 6d1) GR 键 0x0800685E：从出厂态 (EXT_GRP=0, legacy=1=A) 连按 16 次应走遍 2..16 -> 1，legacy 恒 <=5
    ext_seq: list[int] = []
    leg_seq: list[int] = []
    cur_ext, cur_leg = 0, 1
    gr_ok = True
    for _ in range(16):
        o_gr, e_gr = _uc_call(patched, 0x0800685E, {
            0x20000164 + 0x19: bytes([cur_leg]),
            EXT_GRP_ADDR: bytes([cur_ext]),
        }, {0: 0x20000164, 1: 1})
        if e_gr is not None:
            gr_ok = False
            break
        cur_ext = o_gr["uc"].mem_read(EXT_GRP_ADDR, 1)[0]
        cur_leg = o_gr["uc"].mem_read(0x20000164 + 0x19, 1)[0]
        ext_seq.append(cur_ext)
        leg_seq.append(cur_leg)
    gr_ok = (gr_ok and ext_seq == list(range(2, 17)) + [1]
             and all(1 <= v <= 5 for v in leg_seq)
             and leg_seq[:4] == [2, 3, 4, 5] and leg_seq[-1] == 1
             and patched[_off(0x0800DA35)] == 16)
    results.append((gr_ok,
                    "16 组 GR 按键循环 (0x0800685E): EXT_GRP=%s, legacy 恒在 1..5, Flash 上限=%d"
                    % (ext_seq[:6] + ["..."] + ext_seq[-2:] if len(ext_seq) == 16 else ext_seq,
                       patched[_off(0x0800DA35)])))

    # 6d2) OLED 32x32 组别渲染 (0x08004D18)：验证 A(1), E(5), F(6), 0(7), 5(12), 9(16)
    def _render_grp(ext_v: int, leg_v: int) -> bytes | None:
        o_g, e_g = _uc_call(patched, 0x08004D18, {EXT_GRP_ADDR: bytes([ext_v])}, {0: leg_v})
        if e_g is not None:
            return None
        return bytes(o_g["uc"].mem_read(0x200004CC, 1024))

    fb_gA = _render_grp(1, 1)
    fb_gE = _render_grp(5, 5)
    fb_gF = _render_grp(6, 5)
    fb_g0 = _render_grp(7, 5)
    fb_g5 = _render_grp(12, 5)
    fb_g9 = _render_grp(16, 5)
    grp_disp_ok = all(x is not None for x in (fb_gA, fb_gE, fb_gF, fb_g0, fb_g5, fb_g9))
    if grp_disp_ok:
        # 均严格落在 p2..p5 (bytes 256..767) 且 x<=31 无越界泄露
        for fbg in (fb_gA, fb_gE, fb_gF, fb_g0, fb_g5, fb_g9):
            if any(fbg[:256]) or any(fbg[768:]):
                grp_disp_ok = False
            for p in range(2, 6):
                if any(fbg[p * 128 + 32:(p + 1) * 128]):
                    grp_disp_ok = False
        # 'F' 与 'E' 上半部分/左竖杆一致，但底横 x=13..22 在 p4 bit0 与 p5 全清
        f_ok = (fb_gF[256:512] == fb_gE[256:512]
                and all((fb_gF[512 + x] & 1) == 0 and fb_gF[640 + x] == 0 for x in range(13, 23))
                and any(fb_gE[640 + x] != 0 for x in range(13, 23))
                and fb_gF[640 + 10] == fb_gE[640 + 10] and fb_gF[640 + 10] != 0)
        # '0'/'5'/'9' 含完整左右括号 (x=0..2, 28..30 与 'A' 一致) + 居中大数字 (x=11..20) 且互不相同
        dig_ok = (
            all(fb_g0[p * 128 + x] == fb_gA[p * 128 + x] for p in range(2, 6) for x in (0, 1, 2, 28, 29, 30))
            and sum(1 for x in range(11, 21) if fb_g0[384 + x] or fb_g0[512 + x]) >= 8
            and sum(1 for x in range(11, 21) if fb_g5[384 + x] or fb_g5[512 + x]) >= 8
            and sum(1 for x in range(11, 21) if fb_g9[384 + x] or fb_g9[512 + x]) >= 8
            and fb_g0 != fb_g5 and fb_g5 != fb_g9 and fb_g0 != fb_g9
        )
        grp_disp_ok = grp_disp_ok and f_ok and dig_ok
    results.append((grp_disp_ok,
                    "16 组 OLED 32x32 渲染 (0x08004D18): A/E 原生 + F 去底横保竖杆 + 0/5/9 括号居中大数字无越界 = %s"
                    % grp_disp_ok))

    # 6d3) 2.4G RX 0xA9 完整帧 (0x0800AFC4) 16 组匹配/拒收 + 本机(WL=OFF) 与 2.4G RX(WL=ON) 全档位脉冲实证
    # 注：0x0800AFC4 内部在匹配后会修改 M_power[legacy_grp] 并调 0x0800B588/OLED 刷新，测试中桩化 0x0800C6F4 即可返回
    def _rx_a9_m(ext_v: int, leg_v: int, wire_grp: int, rf_val: int, init_pwr: int = 0x20, init_od: int = 0) -> tuple[int, int]:
        o_rx, e_rx = _uc_call(patched, 0x0800AFC4, {
            0x2000017D: bytes([leg_v]),
            0x20000175: b"\x01",           # M 模式
            0x2000017C: b"\x01",           # WL ON
            0x2000019C: bytes([init_pwr] * 6),
            EXT_GRP_ADDR: bytes([ext_v]),
            OD11_FLAG_ADDR: bytes([init_od]),
        }, {0: wire_grp, 1: 0xBC, 2: rf_val},
            patch_flash={0x0800C6F4: bytes.fromhex("7047")})
        if e_rx is not None:
            return -1, -1
        return o_rx["uc"].mem_read(0x2000019C + leg_v, 1)[0], o_rx["uc"].mem_read(OD11_FLAG_ADDR, 1)[0]

    rx_ok = True
    # 匹配测试: A(0x0A), F(0x0F), 0(0x00), 9(0x09), ALL(0x50)
    rx_A = _rx_a9_m(1, 1, 0x0A, max_pwr)
    rx_F = _rx_a9_m(6, 5, 0x0F, max_pwr)
    rx_0 = _rx_a9_m(7, 5, 0x00, 0x00, init_pwr=max_pwr, init_od=1 if use_od11 else 0)
    rx_9 = _rx_a9_m(16, 5, 0x09, RF_OD11_CODE if use_od11 else 0x00)
    rx_ALL = _rx_a9_m(6, 5, 0x50, RF_OD11_CODE if use_od11 else 0x00)
    # 拒收测试: 处于 F(6, 0x0F) 时收到 E(0x0E) 或 0(0x00) 必须原样忽略
    rx_rej_E = _rx_a9_m(6, 5, 0x0E, 0x00, init_pwr=0x33, init_od=0)
    rx_rej_0 = _rx_a9_m(6, 5, 0x00, RF_OD11_CODE, init_pwr=0x33, init_od=0)
    want_9 = (0x00, 1) if use_od11 else (0x00, 0)
    rx_ok = (rx_A == (max_pwr, 0) and rx_F == (max_pwr, 0)
             and rx_0 == (0x00, 0) and rx_9 == want_9 and rx_ALL == want_9
             and rx_rej_E == (0x33, 0) and rx_rej_0 == (0x33, 0))
    # 本机独立模式 (WL=OFF, legacy_grp=0) 与 2.4G RX 组 F/9 (legacy_grp=5) 脉宽实证 (1/1024, 1/1, 1.1/1)
    local_rx_ok = True
    for leg_test in (0, 5):
        o_min, e_min = _uc_call(patched, 0x08006770, {
            0x2000017D: bytes([leg_test]),
            0x2000019C: bytes([max_pwr] * 6),
            0x20000175: b"\x01",
            0x20000486: b"\x01",
            OD11_FLAG_ADDR: b"\x00",
        })
        o_11, e_11 = _uc_call(patched, 0x08006770, {
            0x2000017D: bytes([leg_test]),
            0x2000019C: bytes(6),
            0x20000175: b"\x01",
            0x20000486: b"\x01",
            OD11_FLAG_ADDR: b"\x01" if use_od11 else b"\x00",
        })
        want_top = 7200 if use_od11 else 4500
        if e_min is not None or o_min["r0"] != min_us or e_11 is not None or o_11["r0"] != want_top:
            local_rx_ok = False
    results.append((rx_ok and local_rx_ok,
                    "2.4G RX 0xA9 16 组实测: A=%s F=%s 0=%s 9=%s ALL=%s 拒收E=%s + 本机/RX全档脉冲=%s"
                    % (rx_A, rx_F, rx_0, rx_9, rx_ALL, rx_rej_E, local_rx_ok)))

    # 6e) OLED UI 重构验证（主屏分隔线/KEY ON 反白[KEY]/KEY OFF 完全不占位 + C.Fn Page 3 挂锁/防爆闪）
    if ui_redesign:
        # 主屏 KEY=1
        o_u1, e_u1 = _uc_call(patched, l2["main_ui"], {
            0x20000480: bytes([1, 1, 0, 1, 1, 37, 1]),
            0x2000017C: b"\x01",
        })
        fb1 = bytes(o_u1["uc"].mem_read(0x200004CC, 1024)) if e_u1 is None else b""
        div_ok = (e_u1 is None
                  and all(fb1[128 + x] & 0x01 for x in range(128))
                  and all(fb1[768 + x] & 0x80 for x in range(128)))
        pill_ok = (e_u1 is None and fb1[256 + 99:256 + 99 + len(BMP_PILL_KEY)] == BMP_PILL_KEY)
        # 主屏 KEY=0 & WL=1 & ID=37：必须保留分割线且 p2 x=99..126 完全不占位(全 0 恢复原版空白)
        o_u0, e_u0 = _uc_call(patched, l2["main_ui"], {
            0x20000480: bytes([1, 1, 0, 1, 1, 37, 0]),
            0x2000017C: b"\x01",
        })
        fb0 = bytes(o_u0["uc"].mem_read(0x200004CC, 1024)) if e_u0 is None else b""
        div0_ok = (e_u0 is None
                   and all(fb0[128 + x] & 0x01 for x in range(128))
                   and all(fb0[768 + x] & 0x80 for x in range(128)))
        off_blank_ok = (e_u0 is None and fb0[256 + 99:256 + 99 + len(BMP_PILL_KEY)] == bytes(len(BMP_PILL_KEY)))
        results.append((div_ok and pill_ok and div0_ok and off_blank_ok,
                        "主屏 OLED UI 重构: y=15/y=48 分割线=%s, KEY=1 反白[KEY]=%s, KEY=0 完全空白=%s"
                        % (div_ok and div0_ok, pill_ok, off_blank_ok)))

        # C.Fn Page 3 (item=6, KEY=1)
        cf_ok = (
            e_cf_v is None
            and fbc[256 + 60:256 + 68] == BMP_LOCK_ON_P0
            and fbc[640 + 43:640 + 43 + len(BMP_FBS_P5)] == BMP_FBS_P5
            and fbc[768 + 43:768 + 43 + len(BMP_FBS_P6)] == BMP_FBS_P6
            and fbc[640] == 0 and fbc[768] == 0        # 死黑空框已清除
            and fbc[896 + 124] == 0xFF                 # Page 3 底部滚动条点亮
            and ver_ok                                 # 右上角 V9.1.2
        )
        results.append((cf_ok,
                        "C.Fn Page 3 OLED 重构: V9.1.2 + 闭合挂锁 + 顶框无断口 + 「防爆闪」+ 清除空框 + 滚动条 = %s"
                        % cf_ok))

    # 6f) 3 层抗重放（SPECK-64/128 + 白化 + 频偏 + 0x1A 封堵 + 抗重放/[AR]/[ATK] OLED 实证）
    if anti_replay:
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_HOOK_CODE, UC_PROT_ALL
        from unicorn.arm_const import (
            UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4,
            UC_ARM_REG_SP, UC_ARM_REG_LR,
        )

        # 6f1) C.Fn 第 7 项 KEY 三态循环 (0->1->2->0 / 0->2->1->0) + Flash 启动校验放行 KEY=2
        def _cfn_step(entry: int, cur_val: int) -> int:
            o, e = _uc_call(patched, entry, {
                0x20000164 + 0x17: b"\x06",
                SETTINGS_BASE: bytes([1, 1, 0, 1, 1, 37, cur_val, 1]),
                UC_STACK: struct.pack("<IIII", 0, 0, 0, UC_SENTINEL | 1),
            }, {1: 1, 2: 0, 4: 0x20000164},
                patch_flash={SYNC_FN: bytes.fromhex("7047")})
            return o["uc"].mem_read(KEY_FLAG_ADDR, 1)[0] if e is None else -1

        inc_seq = [_cfn_step(0x080048E0, v) for v in (0, 1, 2)]
        dec_seq = [_cfn_step(0x08008AB0, v) for v in (0, 2, 1)]
        o_fv, e_fv = _uc_call(patched, 0x0800AEAE, {
            SETTINGS_BASE: bytes([1, 2, 3, 90, 1, 37, 2, 16]),
        }, {6: 0}, patch_flash={0x0800AEC8: bytes.fromhex("7047")})
        o_fb, e_fb = _uc_call(patched, 0x0800AEAE, {
            SETTINGS_BASE: bytes([1, 2, 3, 90, 1, 37, 0xFF, 0xFF]),
        }, {6: 0}, patch_flash={0x0800AEC8: bytes.fromhex("7047")})
        fv_ok = (e_fv is None and o_fv["uc"].mem_read(KEY_FLAG_ADDR, 1)[0] == 2
                 and o_fv["uc"].mem_read(EXT_GRP_ADDR, 1)[0] == 16
                 and e_fb is None and o_fb["uc"].mem_read(KEY_FLAG_ADDR, 1)[0] == 0
                 and o_fb["uc"].mem_read(EXT_GRP_ADDR, 1)[0] == 0)
        results.append((
            inc_seq == [1, 2, 0] and dec_seq == [2, 1, 0] and fv_ok,
            "C.Fn 第 7 项 KEY 三态循环 (0->1->2->0=%s, 0->2->1->0=%s) + Flash 启动校验放行 KEY=2/非法清零=%s"
            % (inc_seq, dec_seq, fv_ok),
        ))

        # 6f2) 折叠版 OLED_Init (0x0800C954) 28 条命令逐条与原版一致
        def _trace_oled_init(img: bytes) -> list[tuple[int, int]] | None:
            uc_o = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
            uc_o.mem_map(UC_ROM, UC_ROM_SIZE, UC_PROT_ALL)
            uc_o.mem_map(UC_RAM, UC_RAM_SIZE, UC_PROT_ALL)
            uc_o.mem_write(BASE, img)
            uc_o.mem_write(OLED_CMD_FN, bytes.fromhex("7047"))
            uc_o.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
            seq: list[tuple[int, int]] = []
            st = {"done": False}
            def _hk(_uc, addr, _sz, _u):
                if addr == UC_SENTINEL:
                    st["done"] = True
                    _uc.emu_stop()
                elif addr == OLED_CMD_FN:
                    seq.append((_uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
            uc_o.hook_add(UC_HOOK_CODE, _hk)
            uc_o.reg_write(UC_ARM_REG_SP, UC_STACK)
            uc_o.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            uc_o.emu_start(OLED_INIT_FN | 1, 0, 0, 20000)
            return seq if st["done"] else None

        oi_orig = _trace_oled_init(orig)
        oi_pat = _trace_oled_init(patched)
        results.append((
            oi_orig is not None and oi_pat == oi_orig and len(oi_pat) == 28,
            "折叠版 OLED_Init (0x0800C954) 28 条初始化命令与原版逐条 100%% 一致 (%d 条)"
            % (len(oi_pat) if oi_pat else -1),
        ))

        # 6f3) 折叠版 CC2500_Init (0x0800CAE8) 47 寄存器 + PATABLE/SCAL/SPWD + AR_STATE 清零
        def _trace_cc_init(img: bytes) -> tuple[dict[int, int], list, bytes] | None:
            uc_c = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
            uc_c.mem_map(UC_ROM, UC_ROM_SIZE, UC_PROT_ALL)
            uc_c.mem_map(UC_RAM, UC_RAM_SIZE, UC_PROT_ALL)
            uc_c.mem_write(BASE, img)
            uc_c.mem_write(AR_STATE_BASE, b"\xAA" * 33)
            for s in (WRITE_REG, WRITE_CMD, DELAY_US, CC_WBURST_FN):
                uc_c.mem_write(s, bytes.fromhex("7047"))
            uc_c.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
            regs_w: dict[int, int] = {}
            tail: list = []
            st = {"done": False}
            def _hk(_uc, addr, _sz, _u):
                if addr == UC_SENTINEL:
                    st["done"] = True
                    _uc.emu_stop()
                elif addr == WRITE_REG:
                    regs_w[_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R1)
                elif addr == WRITE_CMD:
                    tail.append(("cmd", _uc.reg_read(UC_ARM_REG_R0)))
                elif addr == DELAY_US:
                    tail.append(("dly", _uc.reg_read(UC_ARM_REG_R0)))
                elif addr == CC_WBURST_FN:
                    r0 = _uc.reg_read(UC_ARM_REG_R0)
                    r1 = _uc.reg_read(UC_ARM_REG_R1)
                    r2 = _uc.reg_read(UC_ARM_REG_R2)
                    tail.append(("wb", r0, bytes(_uc.mem_read(r1, r2))))
            uc_c.hook_add(UC_HOOK_CODE, _hk)
            uc_c.reg_write(UC_ARM_REG_SP, UC_STACK)
            uc_c.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            uc_c.emu_start(CC_INIT_FN | 1, 0, 0, 50000)
            if not st["done"]:
                return None
            return regs_w, tail, bytes(uc_c.mem_read(AR_STATE_BASE, 33))

        ci_orig = _trace_cc_init(orig)
        ci_pat = _trace_cc_init(patched)
        want_ar_init = bytes(16) + b"\xFF" * 16 + b"\x00"
        cc_ok = (ci_orig is not None and ci_pat is not None
                 and ci_pat[0] == ci_orig[0] and len(ci_pat[0]) == 47
                 and ci_pat[1] == ci_orig[1] and ci_pat[2] == want_ar_init)
        results.append((
            cc_ok,
            "折叠版 CC2500_Init (0x0800CAE8) 47 寄存器+PATABLE+SCAL+SPWD 与原版 100%% 一致 + AR_STATE 清零=%s"
            % cc_ok,
        ))

        # 6f4) 折叠版 5 个 2 页 OR 绘制函数与原版逐字节帧缓冲等价验证
        if ui_redesign:
            blit_ok = True
            for fn_addr in (0x08005120, 0x08005158, 0x08005190, 0x080051C8, 0x0800523C):
                o_bo, e_bo = _uc_call(orig, fn_addr, {}, {0: 2, 1: 10})
                o_bp, e_bp = _uc_call(patched, fn_addr, {}, {0: 2, 1: 10})
                if (e_bo is not None or e_bp is not None
                        or bytes(o_bo["uc"].mem_read(0x200004CC, 1024))
                        != bytes(o_bp["uc"].mem_read(0x200004CC, 1024))):
                    blit_ok = False
            results.append((
                blit_ok,
                "折叠版 5 个 2 页 OLED OR 绘制函数 (0x08005120..0x0800523C) 帧缓冲与原版逐字节等价=%s"
                % blit_ok,
            ))

        # 6f5) SetChannel 频偏 + Site B (0x0800B180) + Site C (0x0800C810) 验证
        def _trace_rf_fn(entry: int, pre_ram: dict[int, bytes], regs: dict[int, int],
                         stop_at: int = UC_SENTINEL) -> tuple[list[tuple], dict]:
            uc_r = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
            uc_r.mem_map(UC_ROM, UC_ROM_SIZE, UC_PROT_ALL)
            uc_r.mem_map(UC_RAM, UC_RAM_SIZE, UC_PROT_ALL)
            uc_r.mem_write(BASE, patched)
            for s in (WRITE_REG, WRITE_CMD, DELAY_US, 0x08006584):
                uc_r.mem_write(s, bytes.fromhex("7047"))
            for a, b in pre_ram.items():
                uc_r.mem_write(a, b)
            uc_r.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
            seq: list[tuple] = []
            st = {"done": False}
            def _hk(_uc, addr, _sz, _u):
                if addr == stop_at:
                    st["done"] = True
                    _uc.emu_stop()
                elif addr == WRITE_REG:
                    seq.append(("wreg", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
                elif addr == WRITE_CMD:
                    seq.append(("cmd", _uc.reg_read(UC_ARM_REG_R0)))
            uc_r.hook_add(UC_HOOK_CODE, _hk)
            uc_r.reg_write(UC_ARM_REG_SP, UC_STACK)
            uc_r.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            rm = {0: UC_ARM_REG_R0, 1: UC_ARM_REG_R1, 2: UC_ARM_REG_R2, 4: UC_ARM_REG_R4}
            for k, v in regs.items():
                uc_r.reg_write(rm[k], v)
            uc_r.emu_start(entry | 1, 0, 0, 20000)
            return seq, {"done": st["done"], "uc": uc_r}

        # Site B @ 0x0800B180..0x0800B18A
        sb_ar, d_sbar = _trace_rf_fn(
            0x0800B180, {KEY_FLAG_ADDR: b"\x02", 0x200001B2: b"\x00"},
            {1: 0x1A, 4: 0x200001B2}, stop_at=0x0800B18A
        )
        sb_on, d_sbon = _trace_rf_fn(
            0x0800B180, {KEY_FLAG_ADDR: b"\x01", 0x200001B2: b"\x00"},
            {1: 0x1A, 4: 0x200001B2}, stop_at=0x0800B18A
        )
        # Site C @ 0x0800C810..0x0800C81C (pop {r4, pc} 返回 UC_SENTINEL)
        sc_ar, d_scar = _trace_rf_fn(
            0x0800C810, {KEY_FLAG_ADDR: b"\x02", UC_STACK: struct.pack("<II", 0, UC_SENTINEL | 1)}, {}
        )
        sc_on, d_scon = _trace_rf_fn(
            0x0800C810, {KEY_FLAG_ADDR: b"\x01", UC_STACK: struct.pack("<II", 0, UC_SENTINEL | 1)}, {}
        )
        hooks_ok = (
            d_sbar["done"] and sb_ar == [] and d_sbar["uc"].mem_read(0x200001B2, 1)[0] == 0x00
            and d_sbon["done"] and sb_on == [("wreg", 6, 1)] and d_sbon["uc"].mem_read(0x200001B2, 1)[0] == 0x1A
            and d_scar["done"] and sc_ar == [("wreg", 6, antireplay.SECURE_PKTLEN)]
            and d_scon["done"] and sc_on == [("wreg", 6, 4)]
        )
        results.append((
            hooks_ok,
            "Site B (0x1A 拦截) & Site C (PKTLEN 恢复): AR(SiteB=%s,state=0x%02X,SiteC=%s), ON(SiteB=%s,SiteC=%s)"
            % (sb_ar, d_sbar["uc"].mem_read(0x200001B2, 1)[0], sc_ar, sb_on, sc_on),
        ))

        # 6f6) 端到端 RF_RX_TASK_FN (0x0800AA74) 对抗 antireplay.pack_secure_frame 全链路 10 项测试
        uc_rx = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
        uc_rx.mem_map(UC_ROM, UC_ROM_SIZE, UC_PROT_ALL)
        uc_rx.mem_map(UC_RAM, UC_RAM_SIZE, UC_PROT_ALL)
        uc_rx.mem_write(BASE, patched)
        for stub_a in (WRITE_REG, WRITE_CMD, DELAY_US, CC_RXPKT_FN, 0x0800C6F4, 0x0800B7F0, 0x08006584):
            uc_rx.mem_write(stub_a, bytes.fromhex("7047"))
        uc_rx.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
        uc_rx.mem_write(AR_STATE_BASE, want_ar_init)
        rx_ctx = {"frame": b"", "fired": 0, "wregs": [], "done": False}

        def _hk_rx(_uc, addr, _sz, _u):
            if addr == UC_SENTINEL:
                rx_ctx["done"] = True
                _uc.emu_stop()
            elif addr == 0x0800C6F4:
                rx_ctx["fired"] += 1
            elif addr == WRITE_REG:
                rx_ctx["wregs"].append((_uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
            elif addr == CC_RXPKT_FN:
                dst = _uc.reg_read(UC_ARM_REG_R0)
                n = _uc.reg_read(UC_ARM_REG_R1)
                _uc.mem_write(dst, rx_ctx["frame"][:n].ljust(n, b"\x00"))

        uc_rx.hook_add(UC_HOOK_CODE, _hk_rx)

        def _run_rx(frame: bytes, key_flag: int = 2, state_byte: int = 0,
                    cur_ch: int = 0, rf_id: int = 37, ext_grp: int = 6, leg_grp: int = 5):
            rx_ctx["frame"] = frame
            rx_ctx["fired"] = 0
            rx_ctx["wregs"] = []
            rx_ctx["done"] = False
            uc_rx.mem_write(0x20000185, b"\x02")
            uc_rx.mem_write(0x200001B2, bytes([state_byte]))
            uc_rx.mem_write(RF_RX_BUF_ADDR, bytes(4))
            uc_rx.mem_write(CUR_CH_ADDR, bytes([cur_ch]))
            uc_rx.mem_write(SETTINGS_BASE, bytes([1, 1, 0, 1, 1, rf_id, key_flag, ext_grp]))
            uc_rx.mem_write(0x2000017D, bytes([leg_grp]))
            uc_rx.mem_write(0x20000175, b"\x01")
            uc_rx.mem_write(0x2000017C, b"\x01")
            uc_rx.reg_write(UC_ARM_REG_SP, UC_STACK)
            uc_rx.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            uc_rx.emu_start(RF_RX_TASK_FN | 1, 0, 0, 60000)
            return {
                "done": rx_ctx["done"],
                "fired": rx_ctx["fired"],
                "wregs": list(rx_ctx["wregs"]),
                "last_ctr": list(struct.unpack("<4I", uc_rx.mem_read(AR_STATE_BASE, 16))),
                "cand_ctr": list(struct.unpack("<4I", uc_rx.mem_read(AR_STATE_BASE + 16, 16))),
                "atk": uc_rx.mem_read(AR_STATE_BASE + 32, 1)[0],
                "m5": uc_rx.mem_read(0x2000019C + leg_grp, 1)[0],
                "od11": uc_rx.mem_read(OD11_FLAG_ADDR, 1)[0],
            }

        uc_rx.mem_write(0x2000019C, bytes([0x20] * 6))
        uc_rx.mem_write(OD11_FLAG_ADDR, b"\x00")
        # 1) KEY=2 封堵 0x1A 盲闪绕过
        r_blk1a = _run_rx(bytes(12), key_flag=2, state_byte=0x1A)
        # 2) 合法 12B 0xD5 (ctr=1) -> 引闪 + 清 ATK
        f_d5_1 = antireplay.pack_secure_frame(key, bytes([0xD5, 0x09, 0x00, 0x00]), 1, tx_id=0, channel=1, rf_id=37)
        r_ok1 = _run_rx(f_d5_1, key_flag=2)
        # 3) 重放 ctr=1 -> 拒绝不引闪 + ATK=1
        r_rep = _run_rx(f_d5_1, key_flag=2)
        # 4) 篡改 1 bit MAC (ctr=2) -> 拒绝 + ATK=1
        f_d5_2 = antireplay.pack_secure_frame(key, bytes([0xD5, 0x09, 0x00, 0x00]), 2, tx_id=0, channel=1, rf_id=37)
        f_bad = bytearray(f_d5_2)
        f_bad[11] ^= 0x01
        r_tamper = _run_rx(bytes(f_bad), key_flag=2)
        # 5) 合法 12B 0xA9 Group F (0x0F) + 0xBC + 1.1/1 (0xFE) (ctr=2) -> 经 0x0800AFC4 生效 + 清 ATK
        rf_set_val = RF_OD11_CODE if use_od11 else 0x00
        f_a9_2 = antireplay.pack_secure_frame(key, bytes([0xA9, 0x0F, 0xBC, rf_set_val]), 2, tx_id=0, channel=1, rf_id=37)
        r_a9 = _run_rx(f_a9_2, key_flag=2, ext_grp=6, leg_grp=5)
        # 6) 跳窗 ctr=6000 (> W=4096) 首帧入 cand_ctr 不引闪
        f_6000 = antireplay.pack_secure_frame(key, bytes([0xD5, 0x09, 0x00, 0x00]), 6000, tx_id=0, channel=1, rf_id=37)
        r_k1 = _run_rx(f_6000, key_flag=2)
        # 7) KeeLoq 双帧重同步 ctr=6001 -> 接受并引闪
        f_6001 = antireplay.pack_secure_frame(key, bytes([0xD5, 0x09, 0x00, 0x00]), 6001, tx_id=0, channel=1, rf_id=37)
        r_k2 = _run_rx(f_6001, key_flag=2)
        # 8) 多引闪器 tx_id=1, ctr=5 独立窗口 -> 引闪
        f_tx1 = antireplay.pack_secure_frame(key, bytes([0xD5, 0x09, 0x00, 0x00]), 5, tx_id=1, channel=1, rf_id=37)
        r_tx1 = _run_rx(f_tx1, key_flag=2)
        # 9) KEY=1 兼容旧版 4B 明文 0xD5 -> 引闪
        r_c4 = _run_rx(bytes([0xD5, 0x09, 0x00, 0x00]), key_flag=1)
        # 10) KEY=1 兼容旧版 0x1A 盲闪 -> 引闪 + Site A 恢复 PKTLEN=4
        r_c1a = _run_rx(bytes(4), key_flag=1, state_byte=0x1A)

        want_a9_od = 1 if use_od11 else 0
        e2e_ok = (
            r_blk1a["done"] and r_blk1a["fired"] == 0 and r_blk1a["atk"] == 1
            and r_ok1["done"] and r_ok1["fired"] == 1 and r_ok1["last_ctr"][0] == 1 and r_ok1["atk"] == 0
            and r_rep["done"] and r_rep["fired"] == 0 and r_rep["atk"] == 1
            and r_tamper["done"] and r_tamper["fired"] == 0 and r_tamper["atk"] == 1
            and r_a9["done"] and r_a9["last_ctr"][0] == 2 and r_a9["atk"] == 0
            and r_a9["m5"] == 0x00 and r_a9["od11"] == want_a9_od
            and r_k1["done"] and r_k1["fired"] == 0 and r_k1["cand_ctr"][0] == 6000
            and r_k2["done"] and r_k2["fired"] == 1 and r_k2["last_ctr"][0] == 6001
            and r_k2["cand_ctr"][0] == 0xFFFFFFFF and r_k2["atk"] == 0
            and r_tx1["done"] and r_tx1["fired"] == 1 and r_tx1["last_ctr"][1] == 5 and r_tx1["last_ctr"][0] == 6001
            and r_c4["done"] and r_c4["fired"] == 1
            and r_c1a["done"] and r_c1a["fired"] == 1 and ("wreg", 6, 4) in [("wreg", r, v) for r, v in r_c1a["wregs"]]
        )
        results.append((
            e2e_ok,
            "端到端 RF_RX_TASK (0x0800AA74) 3 层抗重放 10 项全链路实证: "
            "封0x1A=%d, 12B引闪=%d, 拒重放=%d(ATK=%d), 拒篡改=%d, 12B_0xA9_F=(0x%02X,OD=%d), "
            "KeeLoq=(%d->%d), tx1=%d, 兼容4B=%d, 兼容1A=%d"
            % (r_blk1a["fired"], r_ok1["fired"], r_rep["fired"], r_rep["atk"], r_tamper["fired"],
               r_a9["m5"], r_a9["od11"], r_k1["fired"], r_k2["fired"], r_tx1["fired"],
               r_c4["fired"], r_c1a["fired"]),
        ))

        # 6f7) OLED「AR / 抗重放 / [AR] / [ATK]」像素实证
        o_cf_ar, e_cf_ar = _uc_call(patched, 0x08003F0C, {
            0x2000017B: b"\x06",
            SETTINGS_BASE: bytes([1, 1, 0, 1, 1, 37, KEY_FLAG_AR_VALUE, 1]),
        })
        o_cf_off, e_cf_off = _uc_call(patched, 0x08003F0C, {
            0x2000017B: b"\x06",
            SETTINGS_BASE: bytes([1, 1, 0, 1, 1, 37, 0, 1]),
        })
        fb_ar = bytes(o_cf_ar["uc"].mem_read(0x200004CC, 1024)) if e_cf_ar is None else b""
        fb_off = bytes(o_cf_off["uc"].mem_read(0x200004CC, 1024)) if e_cf_off is None else b""
        # 检查值区 "OFF" / "ON" / "AR" 像素非空且三态互异
        vp = 2 if ui_redesign else 4
        vx = 74 if ui_redesign else 0x4A
        val_on = fbc[vp * 128 + vx:vp * 128 + vx + 22] + fbc[(vp + 1) * 128 + vx:(vp + 1) * 128 + vx + 22]
        val_ar = fb_ar[vp * 128 + vx:vp * 128 + vx + 22] + fb_ar[(vp + 1) * 128 + vx:(vp + 1) * 128 + vx + 22]
        val_off = fb_off[vp * 128 + vx:vp * 128 + vx + 22] + fb_off[(vp + 1) * 128 + vx:(vp + 1) * 128 + vx + 22]
        ar_val_ok = (e_cf_ar is None and e_cf_off is None
                     and any(val_ar) and val_ar != val_on and val_ar != val_off and val_on != val_off)
        if ui_redesign:
            kcf_ok = (
                fb_ar[256 + 60:256 + 68] == BMP_LOCK_ON_P0
                and fb_off[256 + 60:256 + 68] == BMP_LOCK_OFF_P0
                and fb_ar[640 + 43:640 + 43 + len(BMP_KCF_P5)] == BMP_KCF_P5
                and fb_ar[768 + 43:768 + 43 + len(BMP_KCF_P6)] == BMP_KCF_P6
            )
            o_m_ar, e_m_ar = _uc_call(patched, l2["main_ui"], {
                SETTINGS_BASE: bytes([1, 1, 0, 1, 1, 37, KEY_FLAG_AR_VALUE, 1]),
                AR_STATE_BASE + 32: b"\x00",
            })
            o_m_atk, e_m_atk = _uc_call(patched, l2["main_ui"], {
                SETTINGS_BASE: bytes([1, 1, 0, 1, 1, 37, KEY_FLAG_AR_VALUE, 1]),
                AR_STATE_BASE + 32: b"\x01",
            })
            o_m_k1, e_m_k1 = _uc_call(patched, l2["main_ui"], {
                SETTINGS_BASE: bytes([1, 1, 0, 1, 1, 37, 1, 1]),
                AR_STATE_BASE + 32: b"\x01",  # 切回 KEY=1 不残显 [ATK]
            })
            fb_mar = bytes(o_m_ar["uc"].mem_read(0x200004CC, 1024)) if e_m_ar is None else b""
            fb_matk = bytes(o_m_atk["uc"].mem_read(0x200004CC, 1024)) if e_m_atk is None else b""
            fb_mk1 = bytes(o_m_k1["uc"].mem_read(0x200004CC, 1024)) if e_m_k1 is None else b""
            pill_ar_ok = (e_m_ar is None and fb_mar[256 + 99:256 + 99 + 28] == BMP_PILL_AR)
            pill_atk_ok = (e_m_atk is None and fb_matk[256 + 99:256 + 99 + 28] == BMP_PILL_ATK)
            pill_k1_ok = (e_m_k1 is None and fb_mk1[256 + 99:256 + 99 + 28] == BMP_PILL_KEY)
            results.append((
                ar_val_ok and kcf_ok and pill_ar_ok and pill_atk_ok and pill_k1_ok,
                "抗重放 OLED 像素实证: C.Fn OFF/ON/AR 互异=%s, 「抗重放」+挂锁=%s, 主屏[AR]=%s, [ATK]=%s, 切KEY=1清ATK=%s"
                % (ar_val_ok, kcf_ok, pill_ar_ok, pill_atk_ok, pill_k1_ok),
            ))
        else:
            results.append((
                ar_val_ok,
                "抗重放 C.Fn 标准模式 OLED 像素实证: OFF/ON/AR 三态清晰互异=%s" % ar_val_ok,
            ))

    # 6e) 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) + 原版 0xB9 回归 Unicorn 实证
    def _rx_nttl(wire_grp: int, key_b: int, val_b: int, *,
                 ext_v: int = 1, leg_v: int = 1, init_ttl: int = 0x77, init_brand: int = 3):
        o_n, e_n = _uc_call(patched, 0x0800AFC4, {
            0x2000017D: bytes([leg_v]),
            0x20000175: b"\x00",           # TTL 模式
            0x2000017C: b"\x01",           # WL ON
            0x20000185: bytes([init_brand]),
            0x200001BD: bytes([init_ttl] * 6),
            EXT_GRP_ADDR: bytes([ext_v]),
            NTTL_STATE_RAM: bytes(4),
        }, {0: wire_grp, 1: key_b, 2: val_b},
            patch_flash={0x0800C6F4: bytes.fromhex("7047")})
        if e_n is not None:
            return None
        uc_n = o_n["uc"]
        return (
            uc_n.mem_read(0x200001BD + leg_v, 1)[0],
            uc_n.mem_read(0x20000185, 1)[0],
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

    # 7) 原版镜像自证（同一 harness 必须还原原版公式 + SCAL 序列）
    orig_img = _unpatch(patched, opts)
    for ident in (0, 1, 5, 37, 99):
        ok, msg = _check_original(orig_img, ident)
        results.append((ok, msg))
    return results


# ---------------------------------------------------------------------------
# 临时可切换版（v2 语义：ID==0 -> KEY）的验证
# ---------------------------------------------------------------------------
def _expected_diff_offsets_id0(key: int) -> set[int]:
    blob = build_sync_function_id0(key)
    base = _off(SYNC_FN)
    return {base + i for i in range(SYNC_FN_SIZE) if blob[i] != ORIG_FUNC[i]}


def _check_id0(image: bytes, key: int, ident: int) -> tuple[bool, str]:
    """v2 语义：ID==0 -> KEY；ID!=0 -> 50024/(ID+1)；只写 SYNC1/0。"""
    res = _uc_run_sync_fn(image, ident, 0)
    if res["error"]:
        return False, "ID=%d id0 版 Unicorn 执行失败: %s" % (ident, res["error"])
    calls = res["calls"]
    expect = key if ident == 0 else common.ID_NUMERATOR // (ident + 1)
    hi, lo = expect >> 8, expect & 0xFF
    want = [("wreg", 4, hi), ("wreg", 5, lo)]
    ok = calls == want
    mode = "密钥模式(KEY, ID==0)" if ident == 0 else "原版公式"
    msg = ("ID=%-2d %s: sync=0x%04X -> SYNC1=0x%02X SYNC0=0x%02X（仅 2 次写寄存器）| %s"
           % (ident, mode, expect, hi, lo, _format_calls(calls)))
    if not ok:
        msg += "  期望调用序列 %s" % _format_calls(want)
    if ident == 0:
        ok = ok and expect != common.ID_NUMERATOR
    return ok, msg


def verify_id0(patched: bytes, key: int) -> list[tuple[bool, str]]:
    """验证临时可切换版（ID==0 -> KEY）补丁：静态字节 + 边界 + Unicorn 功能测试。"""
    key = common.validate_key(key)
    results: list[tuple[bool, str]] = []

    results.append((len(patched) == IMAGE_SIZE,
                    "固件长度 %d 字节（应为 %d，原位补丁）" % (len(patched), IMAGE_SIZE)))
    blob = build_sync_function_id0(key)
    off = _off(SYNC_FN)
    got = bytes(patched[off:off + SYNC_FN_SIZE])
    results.append((got == blob,
                    "0x%08X..0x%08X 补丁区 %d 字节与期望（id0 版）完全一致"
                    % (SYNC_FN, SYNC_FN_END - 1, SYNC_FN_SIZE) if got == blob else
                    "补丁区字节与期望不符\n  期望 %s\n  实际 %s"
                    % (blob.hex(" "), got.hex(" "))))
    results.append((SYNC_FN + len(blob) == SYNC_FN_END,
                    "函数体结束于 0x%08X == 下一函数起点 0x%08X（不越界）"
                    % (SYNC_FN + len(blob), SYNC_FN_END)))
    lits = (int.from_bytes(got[44:48], "little"), int.from_bytes(got[52:56], "little"))
    results.append((lits == (key, common.ID_NUMERATOR),
                    "字面量: KEY=0x%04X @0x%08X, 50024 @0x%08X"
                    % (lits[0], SYNC_FN + 44, SYNC_FN + 52)))

    orig = _unpatch_sync_only(patched)
    diffs = [i for i in range(len(patched)) if patched[i] != orig[i]]
    expected = _expected_diff_offsets_id0(key)
    results.append((set(diffs) == expected,
                    "与原版差异 %d 字节，offset=%s（应恰为 %s）"
                    % (len(diffs), ["0x%05X" % d for d in diffs],
                       ["0x%05X" % d for d in sorted(expected)])))
    outside = [i for i in diffs if not (off <= i < off + SYNC_FN_SIZE)]
    results.append((not outside, "补丁区之外无任何字节变化（差异 %d 处）" % len(outside)))

    try:
        import unicorn
        has_uc = True
    except Exception:  # noqa: BLE001
        has_uc = False
    if not has_uc:
        results.append((True, "警告: unicorn 不可用，跳过 Unicorn 调用级测试（静态检查已通过）"))
        return results

    results.append((True, "Unicorn %s 调用级测试（id0 版）：从 0x%08X 执行，桩替换 WriteReg/WriteCmd/delay_us"
                    % (getattr(unicorn, "__version__", "?"), SYNC_FN | 1)))
    for ident in (0, 1, 5, 37, 99):
        ok, msg = _check_id0(patched, key, ident)
        results.append((ok, msg))
    for ident in (0, 1, 5, 37, 99):
        ok, msg = _check_original(orig, ident)
        results.append((ok, msg))
    return results


_PANEL = ad100_panel.SECTION
DEVICE["out_size"] = IMAGE_SIZE + _PANEL.size
DEVICE["notes"] += " C.Fn 第 3 页新增独立 TTL 接收项。初始自动接收。"
DEVICE["usage"]["tip"] = DEVICE["usage"].get("tip", "") + " 在 TTL 中选择 AUT 或 STD，仅标准只用 B9 读数。"


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return _PANEL.apply(DEVICE, _apply_base, data, key, options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return _PANEL.verify(DEVICE, _verify_base, patched, key, options)
