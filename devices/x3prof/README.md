# X3 Pro-F（Godox X3 Pro 引闪器 · Fujifilm 热靴）

> 本版的「独立常亮灯管理」默认关闭。需要管理独立灯具时勾选该项或用 `--opt led_mgr=true`。闪光灯自带的造型灯增强默认开启。下文涉及旧版本的选项组合、文件名和字节统计仅供历史对照。

Godox **X3 Pro-F**（Fujifilm 热靴版）无线引闪器固件逆向档案与「CH+ID 双区分私有密钥 + 主屏 KEY 徽标 + 功率 1/1024~1.1/1 + 常亮灯专业引擎」补丁说明。

> ⚠️ 原版固件二进制不随仓库分发（`.gitignore` 已忽略 `*.bin`）；仅对本人合法拥有的设备进行互操作研究，详见根目录 `DISCLAIMER.md`。
> ⚠️ **状态**：静态反汇编 + TouchGFX 字形/渲染 + Unicorn 2.1.4 调用级验证通过（双密钥 `0xD798` / `0x6B21` 开启独立灯具时 `touch_ui=True, led_mgr=True` `verify()` **146/146 PASS**，全变体 0 FAIL）；无实机刷写验证，刷机前请确认官方 G3 能识别设备并备份原版固件。

## 1. 机型与固件信息

| 项目 | 值 |
|---|---|
| 设备 | Godox X3 Pro-F 无线引闪器（TTL，Fujifilm） |
| 固件文件 | `devices/x3prof/firmware/X3pro_F_v1.08_app.bin` |
| 版本 | V1.08 |
| 文件大小 | 1,935,892 字节（`0x1D8A14`） |
| SHA-256 | `182ddff907ed7554492b477da10beb97616ec4d319b4ffe3d0b2de6a5d7cafa8` |
| MCU / 基址 | Cortex-M4F（GPIOA=`0x42020000`，SP=`0x20270000`，Reset=`0x08031325`），App 基址 `0x08020000` |
| BSS 区间 | `0x20000440..0x2001A1B0`（`Reset_Handler` `0x08031324` 自动清零） |
| 热靴子镜像 | `0x081F4000` 起（文件偏移 `0x1D4000`，18,964 B Fuji 热靴子固件）；`0x081EC000..EOF` **0 字节改动** |
| 关键差异 | 本版 **`TX_BUF=0x20001D0C`、`BUSY_FLAG=0x20001D01`**（相对 C/N 版 `-8` 字节），**`RF_FIFO=0x20001AA4`、`RF_HEAD_RAM=0x20001CFF`**；数据延展至 `0x081C545F`，密钥注入区置于 **`0x081C6000..0x081CC000`**（严格 `< 0x081D0000`） |
| 补丁模块 | [`keypatch/devices/x3prof.py`](../../keypatch/devices/x3prof.py) + [`keypatch/families/x3pro_family.py`](../../keypatch/families/x3pro_family.py) + 只读叠加 [`keypatch/x3pro_led_prog.py`](../../keypatch/x3pro_led_prog.py) |

## 2. 逆向定位结果（已静态 + Unicorn 实证）

| 符号 | 地址 | 说明 |
|---|---|---|
| `SET_SYNC` | `0x0802F05C` | 同步字函数；`0x0802F062` 起 10 B 改写为 `B.W inj_sync + 3×NOP`（`KEY_ON` 时写 `KEY ^ (ID & 0x7F)`），resume `0x0802F06C` |
| `TX4` / `TX2` | `0x0802EDE0` / `0x0802EE48` | 4B / 2B 发送入口（原 `10 b5 ff f7` -> `B.W`，`KEY_ON` 时 `KEY^ID` + 原版 `50024/(ID+1)` 双发并恢复 `KEY^ID`） |
| `RF_PUMP` / `RF_ENQ` | `0x0802EEB8` / `0x0802EFAC` | 常亮灯/HYBRID 异步 FIFO 发送队列（`[D5 89/88]`、`[A9 grp D3/D6/D1/D8]`）；钩子 `rf_pump_c0=0x0802EF4A` / `rf_pump_c3=0x0802EF20`，`RF_FIFO=0x20001AA4` |
| `KEYSCAN_FN` | `0x08027E9C` | 按键扫描入口（main `0x0802B316` 调用；原 `2d e9 f8 4f` -> `B.W`，resume `0x08027EA0`） |
| PA6 长按 compare A / B | `0x08028362` / `0x0802854A` | 两处 `cmp r3,#0x21`（`21 2b` -> `ff 2b`），禁用原版 PA6 长按动作 |
| `PA_POWER_FN` / 旁路 | `0x0802F0B8` / `0x0802F0C4` | `cbz r4 -> b.n`（`ac b1 -> 15 e0`），锁定 `PATABLE(0x3E)=0xFF`（100% 满功率） |
| `UI_DIST_SET_FN` / `CLICK` | `0x08088940` / `0x08088A80` | `SetView_DistancePresenter::setSetting`（`Model::setSetting=0x0807E17C`）与界面点击入口 |
| TouchGFX 开关文本 / 菜单 | `tid=582/581`（`0x081C3D14/10`） | `0-30m -> KEY ON`、`1-100m -> KEY OFF`；菜单 `0x080B7D68`（`锁频模式`）/ `0x080B7EFC`（`KEY Mode`） |
| **主屏 `KEY` 徽标** | `tid_ch=638`, `TopBar=0x08086674` | `Texts::getText(0x08075F00)` + `TopBar inv_bw=0x080868B0` + `ModelListener 0x080B9338 -> 0x0808235D`；`Font[4]`（`0x08039814/10/E4`）补 `E/K/Y` 零豆腐块 |
| **M 档功率 `1/1024~1.1/1`** | `PWR_ADJ=0x0802BDA0`, `GC=0x08078128` | `all_top=0x0802C010`、`codec=0x0802C2FC`、`sgp=0x0807DF40`、`minp=0x0807EA7A`、`step_5a=0x0808D21E`、`str_512=0x081C44CC`、`pm=0x080828D8`、`fmt=0x080831F8`（`gc_shift=0x58`） |
| 常亮灯菜单 / 子页文本 | `0x080B7E08` / `0x080B7F68` | `闪光灯模式 -> 常亮灯管理` / `FlashLight Mode -> LED Lamp Mgr`；`tid=32/30/31/33` 改为 `LED常亮灯`/`闪光灯模式`、`LED Lamp`/`Flash Mode` |
| `Font[4/33/43]` 零拷贝扩展 | `0x08039814`, `0x0803A11C`, `0x0803A19C` | 32-bit `dataOffset` 零拷贝重构 `GlyphNode[]` 与 `glyphData[32]` 桶指针（`Font[4]` `3->6`、`Font[33]` `127->129`、`Font[43]` `121->125`），零豆腐块 |
| `WRITE_REG` / `STROBE` / `DELAY_US` | `0x0802E738` / `0x0802E8A8` / `0x0802B654` | CC2500 射频辅助函数；`RADIO_WAKE=0x0802EC80`、`GPIO_READ=0x08032A38` |
| `SETTINGS` / `TX_BUF` / `BUSY_FLAG` | `0x20001768` / **`0x20001D0C`** / **`0x20001D01`** | 设置区（`[+1]=ID`、`[+2]=KEY_ON @ 0x2000176A` 掉电记忆）/ 发送缓冲 / 射频忙标志 |
| RAM 计数 / 队列 / 回退槽 | `0x2001A190..0x2001A195` | `PA6_KEY_ON=0x2001A190`、`BTN_CNT=0x2001A192`、`BTN_LATCH=0x2001A194`、`RF_DUAL_RAM=0x2001A195`（BSS 尾部安全槽） |
| **双洞防碰撞布局** | 密钥 `0x081C6000..0x081CC000` / 引擎 `0x081D0000` | 密钥洞实占 **8,952 / 24,576 B**（严格 `< 0x081D0000`）；`x3pro_led_prog` 占 `0x081D0000` 起 **3,124 B**（40 处补丁，0 字节重叠） |

## 3. 使用方式（CH + ID 双区分，完全不占 CH 与 ID）

- **CH + ID 双区分（`SYNC = KEY ^ (ID & 0x7F)`）**：`ID=0` 时等于原始 `KEY`（向后兼容），`ID=1..99` 时每个 ID 均对应独立同步字；
- **触摸屏开关 + 主屏金黄 `KEY` 徽标（默认 `touch_ui=True`，掉电记忆）**：设置 → **「锁频模式 / KEY Mode」**，点击 **`KEY ON`** 主屏左上角实时切为金黄色 **`KEY 1..32`** 并提示音 `[D5 00]`、全链路双发与满功率锁定；点击 **`KEY OFF`** 静默关闭并还原白色 **`CH 1..32`**；
- **M 档功率 `1/1024 ~ 1/1 ~ 1.1/1`**：保留标准 `1/1`（`0x00`）不跳档，上下限放开 `1/1024`（`0x64`，Min.Power 第 3 档升级为 `1024`）与 `1.1/1`（`0xFE`）；
- **常亮灯管理 + 四合一 `led_prog` 引擎（可选，随独立常亮灯管理启用）**：设置末项改名 **「常亮灯管理 / LED Lamp Mgr」** 并无冲突集成 `x3pro_led_prog`（HYBRID 闪光同步空闲 0%↔拍摄自动恢复、1800K–10000K 全色温、16 步灯光编程与 `0xF0 0xB0..0xBA` 蓝牙协议），所有 2.4G 帧自动按 `KEY^ID` 双发；
- **物理按键长按同步**：**长按 PA6 ≈1.5s** 与触摸屏共享同一 `SETTINGS[2]`（`0x2000176A`）并实时刷新主屏徽标；电源键（GPIOB0）长按关机不受影响。

## 4. 验证记录

- 静态 + TouchGFX 字形 + Unicorn `verify()`（双密钥 `0xD798` / `0x6B21`，`selftest --test-options --strict` 全通过）：
  - 开启独立灯具时 `touch_ui=True, led_mgr=True`：**146/146 PASS**（总差异 **11,467 B**，密钥洞 **8,952 / 24,576 B** + `led_prog` 3,124 B）；
  - `touch_ui=False`（`_notouch`）：**113/113 PASS**（总差异 **10,680 B**）；
  - `led_mgr=False`（`_noled`）：**114/114 PASS**（总差异 **1,974 B**）；
  - `led_prog=False`（`_nolp`）：**138/138 PASS**（总差异 **8,328 B**）；输出长度 1,935,892 B 均不变且自动选项检测 100% PASS；
- 实测项覆盖：`ID=0/1/5/37/99` `KEY^ID` 双发、`RF_PUMP` 常亮灯队列、主屏 `Texts::getText(638)`/`TopBar`/`ModelListener` 金黄 `KEY` 徽标、功率 `1/1024~1/1~1.1/1` 旋钮/触屏 `+/-`/`setGroupParam`/`Min.Power`/`GroupCard`/`fmtPower`、`x3pro_led_prog` 预闪屏蔽 + HYBRID 脉冲入队 + `RF_PUMP` `KEY^ID` 双发 + `0xF0 0xB8` CRC8 + `0x081EC000..EOF` 零改动、`Font[4/8/27/30/33/42/43/44]` 零豆腐块。
