# X3 Pro-N（Godox X3 Pro 引闪器 · Nikon 热靴）

Godox **X3 Pro-N**（Nikon 热靴版）无线引闪器固件逆向档案与「CH+ID 双区分私有密钥 + 主屏 KEY 徽标 + 功率 1/1024~1.1/1 + 常亮灯专业引擎」补丁说明。

> ⚠️ 原厂固件二进制不随仓库分发（`.gitignore` 已忽略 `*.bin`）；仅对本人合法拥有的设备进行互操作研究，详见根目录 `DISCLAIMER.md`。
> ⚠️ **状态**：静态反汇编 + TouchGFX 字形/渲染 + Unicorn 2.1.4 调用级验证通过（双密钥 `0xD798` / `0x6B21` 默认 `touch_ui=True, led_mgr=True, led_prog=True` `verify()` **146/146 PASS**，全变体 0 FAIL）；无实机刷写验证，刷机前请确认官方 G3 能识别设备并备份原厂固件。

## 1. 机型与固件信息

| 项目 | 值 |
|---|---|
| 设备 | Godox X3 Pro-N 无线引闪器（TTL，Nikon） |
| 固件文件 | `devices/x3pron/firmware/X3pro_N_v1.14_app.bin` |
| 版本 | V1.14 |
| 文件大小 | 1,939,048 字节（`0x1D9668`） |
| SHA-256 | `3ecbd50941f218c28969904ad587616ad99e7d0386b7b2feeb0c138be29ba0e5` |
| MCU / 基址 | Cortex-M4F（GPIOA=`0x42020000`，SP=`0x20270000`，Reset=`0x080312F5`），App 基址 `0x08020000` |
| BSS 区间 | `0x20000440..0x2001A230`（`Reset_Handler` `0x080312F4` 自动清零） |
| 热靴子镜像 | `0x081F4000` 起（文件偏移 `0x1D4000`，22,120 B Nikon 热靴子固件）；`0x081EC000..EOF` **0 字节改动** |
| 关键差异 | 本版 `KEYSCAN_FN` 位于 **`0x080290D0`**（与 C/F/O 的 `0x08027Exx` 不同），序言为 **`2d e9 f0 4f`**（`push.w {r4..r11,lr}`），蹦床精确重建该 4 字节 |
| 补丁模块 | [`keypatch/devices/x3pron.py`](../../keypatch/devices/x3pron.py) + [`keypatch/families/x3pro_family.py`](../../keypatch/families/x3pro_family.py) + 只读叠加 [`keypatch/x3pro_led_prog.py`](../../keypatch/x3pro_led_prog.py) |

## 2. 逆向定位结果（已静态 + Unicorn 实证）

| 符号 | 地址 | 说明 |
|---|---|---|
| `SET_SYNC` | `0x0802F01C` | 同步字函数；`0x0802F022` 起 10 B 改写为 `B.W inj_sync + 3×NOP`（`KEY_ON` 时写 `KEY ^ (ID & 0x7F)`），resume `0x0802F02C` |
| `TX4` / `TX2` | `0x0802ED98` / `0x0802EE00` | 4B / 2B 发送入口（原 `10 b5 ff f7` -> `B.W`，`KEY_ON` 时 `KEY^ID` + 原厂 `50024/(ID+1)` 双发并恢复 `KEY^ID`） |
| `RF_PUMP` / `RF_ENQ` | `0x0802EE70` / `0x0802EF6C` | 常亮灯/HYBRID 异步 FIFO 发送队列（`[D5 89/88]`、`[A9 grp D3/D6/D1/D8]`）；钩子 `rf_pump_c0=0x0802EEF0` / `rf_pump_c3=0x0802EEDE`，`RF_FIFO=0x20001AAC` |
| `KEYSCAN_FN` | **`0x080290D0`** | 按键扫描入口（main `0x0802B26E` 调用；原 **`2d e9 f0 4f`** -> `B.W`，resume `0x080290D4`） |
| PA6 长按 compare A / B | **`0x08029548`** / **`0x08029766`** | 两处 `cmp r3,#0x21`（`21 2b` -> `ff 2b`），禁用原厂 PA6 长按动作 |
| `PA_POWER_FN` / 旁路 | `0x0802F078` / `0x0802F084` | `cbz r4 -> b.n`（`ac b1 -> 15 e0`），锁定 `PATABLE(0x3E)=0xFF`（100% 满功率） |
| `UI_DIST_SET_FN` / `CLICK` | `0x08088DA8` / `0x08088EE8` | `SetView_DistancePresenter::setSetting`（`Model::setSetting=0x0807E45C`）与界面点击入口 |
| TouchGFX 开关文本 / 菜单 | `tid=604/603`（`0x081AC26C/68`） | `0-30m -> KEY ON`、`1-100m -> KEY OFF`；菜单 `0x080B8294`（`锁频模式`）/ `0x080B8428`（`KEY Mode`） |
| **主屏 `KEY` 徽标** | `tid_ch=660`, `TopBar=0x08086B34` | `Texts::getText(0x08075F90)` + `TopBar inv_bw=0x08086D70` + `ModelListener 0x080B98A4 -> 0x0808278D`；`Font[4]`（`0x08039804/00/D4`）补 `E/K/Y` 零豆腐块 |
| **M 档功率 `1/1024~1.1/1`** | `PWR_ADJ=0x0802BD38`, `GC=0x0807841C` | `all_top=0x0802BFA8`、`codec=0x0802C294`、`sgp=0x0807E220`、`minp=0x0807ED5A`、`step_5a=0x0808D690`、`str_512=0x081ACA24`、`pm=0x08082D08`、`fmt=0x08083628`（`gc_shift=0x58`） |
| 常亮灯菜单 / 子页文本 | `0x080B8334` / `0x080B8494` | `闪光灯模式 -> 常亮灯管理` / `FlashLight Mode -> LED Lamp Mgr`；`tid=58/59/28/29` 改为 `LED常亮灯`/`闪光灯模式`、`LED Lamp`/`Flash Mode` |
| `Font[4/33/43]` 零拷贝扩展 | `0x08039804`, `0x0803A10C`, `0x0803A18C` | 32-bit `dataOffset` 零拷贝重构 `GlyphNode[]` 与 `glyphData[32]` 桶指针（`Font[4]` `3->6`、`Font[33]` `127->129`、`Font[43]` `121->125`），零豆腐块 |
| `WRITE_REG` / `STROBE` / `DELAY_US` | `0x0802E6F0` / `0x0802E860` / `0x0802B5AC` | CC2500 射频辅助函数；`RADIO_WAKE=0x0802EC38`、`GPIO_READ=0x08032A08` |
| `SETTINGS` / `TX_BUF` / `BUSY_FLAG` | `0x20001768` / `0x20001D14` / `0x20001D09` | 设置区（`[+1]=ID`、`[+2]=KEY_ON @ 0x2000176A` 掉电记忆）/ 发送缓冲 / 射频忙标志 |
| RAM 计数 / 队列 / 回退槽 | `0x2001A210..0x2001A215` | `PA6_KEY_ON=0x2001A210`、`BTN_CNT=0x2001A212`、`BTN_LATCH=0x2001A214`、`RF_DUAL_RAM=0x2001A215`（BSS 尾部安全槽） |
| **双洞防碰撞布局** | 密钥 `0x081C0000..0x081C6000` / 引擎 `0x081D0000` | 密钥洞实占 **8,952 / 24,576 B**（严格 `< 0x081D0000`）；`x3pro_led_prog` 占 `0x081D0000` 起 **3,124 B**（40 处补丁，0 字节重叠） |

## 3. 使用方式（CH + ID 双区分，完全不占 CH 与 ID）

- **CH + ID 双区分（`SYNC = KEY ^ (ID & 0x7F)`）**：`ID=0` 时等于原始 `KEY`（向后兼容），`ID=1..99` 时每个 ID 均对应唯一同步字；
- **触摸屏开关 + 主屏金黄 `KEY` 徽标（默认 `touch_ui=True`，掉电记忆）**：设置 → **「锁频模式 / KEY Mode」**，点击 **`KEY ON`** 主屏左上角实时切为金黄色 **`KEY 1..32`** 并提示音 `[D5 00]`、全链路双发与满功率锁定；点击 **`KEY OFF`** 静默关闭并还原白色 **`CH 1..32`**；
- **M 档功率 `1/1024 ~ 1/1 ~ 1.1/1`**：保留标准 `1/1`（`0x00`）不跳档，上下限放开 `1/1024`（`0x64`，Min.Power 第 3 档升级为 `1024`）与 `1.1/1`（`0xFE`）；
- **常亮灯管理 + 四合一 `led_prog` 引擎（默认 `led_mgr=True, led_prog=True`，可选 `--opt led_prog=false` 输出 `_nolp` / `--opt led_mgr=false` 输出 `_noled`）**：设置末项改名 **「常亮灯管理 / LED Lamp Mgr」** 并无冲突集成 `x3pro_led_prog`（HYBRID 闪光同步空闲 0%↔拍摄自动恢复、1800K–10000K 全色温、16 步灯光编程与 `0xF0 0xB0..0xBA` 蓝牙协议），所有 2.4G 帧自动按 `KEY^ID` 双发；
- **造型灯色温遥控（issue #36）**：造型灯拨轮/触摸会向所选组发送 `A9 <组> D8 <百K>`；配套更新到 V9.1.2-r3 的 AD200 Pro II 灯端固件后，即可在 X3 Pro-N 上遥控 2800–6000 K 造型灯色温。本轮仅 X3 Pro S 完成实机配对验证，N/C/F/O 为离线链路验证；S 版专属的滑条跟手性重映射与单组同屏页暂未移植到 N；
- **物理按键长按同步**：**长按 PA6 ≈1.5s** 与触摸屏共享同一 `SETTINGS[2]`（`0x2000176A`）并实时刷新主屏徽标；电源键（GPIOB0）长按关机不受影响。

## 4. 验证记录

- 静态 + TouchGFX 字形 + Unicorn `verify()`（双密钥 `0xD798` / `0x6B21`，`selftest --test-options --strict` 全通过）：
  - 默认 `touch_ui=True, led_mgr=True, led_prog=True`：**146/146 PASS**（总差异 **11,461 B**，密钥洞 **8,952 / 24,576 B** + `led_prog` 3,124 B）；
  - `touch_ui=False`（`_notouch`）：**113/113 PASS**（总差异 **10,678 B**）；
  - `led_mgr=False`（`_noled`）：**114/114 PASS**（总差异 **1,976 B**）；
  - `led_prog=False`（`_nolp`）：**138/138 PASS**（总差异 **8,322 B**）；输出长度 1,939,048 B 均不变且自动选项检测 100% PASS；
- 实测项覆盖：`ID=0/1/5/37/99` `KEY^ID` 双发、`RF_PUMP` 常亮灯队列、主屏 `Texts::getText(660)`/`TopBar`/`ModelListener` 金黄 `KEY` 徽标、功率 `1/1024~1/1~1.1/1` 旋钮/触屏 `+/-`/`setGroupParam`/`Min.Power`/`GroupCard`/`fmtPower`、`x3pro_led_prog` 预闪屏蔽 + HYBRID 脉冲入队 + `RF_PUMP` `KEY^ID` 双发 + `0xF0 0xB8` CRC8 + `0x081EC000..EOF` 零改动、`Font[4/8/27/30/33/42/43/44]` 零豆腐块。
