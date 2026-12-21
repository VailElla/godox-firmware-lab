# X3-C（Godox X3 C 引闪器）

> 本版的「独立常亮灯管理」默认关闭。需要管理独立灯具时勾选该项或用 `--opt led_mgr=true`。闪光灯自带的造型灯增强默认开启。下文涉及旧版本的选项组合、文件名和字节统计仅供历史对照。

Godox **X3-C** TTL 引闪器的固件逆向资料与 Unicorn 模拟机。
本目录是整个多设备 monorepo 中 X3-C 这一台设备的研究工作区。

> ⚠️ 内置固件二进制不随仓库分发（`.gitignore` 已忽略 `*.bin`），请从官方渠道获取后放到
> `devices/x3c/firmware/`。仅对本人合法拥有的设备做互操作研究，见根目录 `DISCLAIMER.md`。

## 机型与固件

| 项目 | 值 |
|---|---|
| 设备 | Godox X3-C 无线引闪器（TTL） |
| 固件文件 | `devices/x3c/firmware/X3_C_v1.38_app.bin` |
| 版本 | v1.38 |
| 文件大小 | 1,021,468 字节 |
| SHA-256 | `45FDD9522C432F4BE60A470741D3E5C12A7EE629EB2B277AED5187639F85EF62` |
| MCU | Artery **AT32F435/437**（Cortex-M4F，1 MB Flash / 384 KB SRAM，非 STM32） |
| App 链接基址 | `0x08004800`（`file_offset = vaddr - 0x08004800`） |
| 内嵌子镜像 | 主固件内 0x0F3800 起是热靴 MCU 固件（独立链接基址 `0x08002000`） |
| 射频 | TI CC2500 类 2.4 GHz GFSK 收发器，GPIOC 软件位操作 SPI |

固件版本、镜像基址与 sha256 的完整清单见根目录 `docs/设备清单.md`。

## 私有密钥补丁（CH+ID 双区分 + 触屏/长按双模 + 主屏 KEY 徽章 + 常亮灯 HYBRID + 全功率扩展）

* **补丁模块**：[`keypatch/devices/x3c.py`](../../keypatch/devices/x3c.py)（`apply(..., options=...)` / `verify(..., options=...)`）
* **CH + ID 双区分（`SYNC = KEY ^ eff_id`）**：
  * 取当前有效 ID：`eff_id = 0`（当 `ID_OFF_FLAG_RAM(0x20000143) != 0` 即 `ID=OFF` 时）否则 `RAM[0x20000055] & 0x7F`（0..99）；
  * 开启后双发第 1 帧、`[D5 00]` 提示音以及常亮灯控制帧均使用 **`SYNC = KEY ^ eff_id`**（同密钥不同 ID 互不串闪/串响），第 2 帧写原版 **`50024 // (eff_id + 1)`** 兼容普通灯；不占用官方 CH/ID，且改 ID 后自动按最新值计算；
* **操作方式与主屏徽章**：
  * **触摸屏 KEY 开关**：进入 **设置 → `KEY模式`（英文 `KEY Mode`，原「引闪距离 / Trigger Dist」）→ 点击 `KEY ON` / `KEY OFF`**，即可随时开启或关闭密钥模式并立即写入 Flash `0x080F7800` **掉电永久记忆**；
  * **物理按键同步**：长按拨轮 / M / C（PA9）`≈1.5s` 联动翻转同一个持久化状态变量 `RAM_DIST (0x20000056)`（`1=KEY ON`，`0=KEY OFF` 默认普通模式），并置位主循环保存标志 `0x20000134`，`100ms` UI 定时器自动刷新屏幕勾选状态；按住 `≈20s` 保持原版强制关机；
  * **主屏顶部状态栏 `KEY` 金色徽章**：Hook `home_topbar_create` 尾部 `0x0800E2DA` 与 `topbar_update` 出口 `0x080385A8`，在顶部栏 `x=103, y=0` 空隙原生挂载 `36×22` `#FD9F0A` 圆角胶囊 + `font_16 (0x080489A0)` `"KEY"`（`KEY_BADGE_RAM=0x2000109C`），`KEY ON` 时实时点亮、`KEY OFF` 时自动隐藏（内置 `lv_obj_is_valid` 失效句柄防护）；
  * **常亮灯灯具管理与 HYBRID 闪光模式（`led_mgr=True`，可选）**：在设置网格第 14 格（Slot 13，紧邻「设备信息 / Device Info」，原版 13 项功能与闪光灯造型灯 100% 完好）挂载 **`LED灯 / LED Lamp`**（Page 14）：
    * 钩子：`page_switch(0x08006F0C) B.W -> 0x080EF000`、`set_menu_build(0x08014A98) BL -> hook_set_menu_tile`、`set_menu_cb(0x08015A8C) cmp r0,#14`，状态块 `LED_STATE_RAM=0x200010A0`；
    * 支持触控切换组别（`ALL / A / B / C / D / E` → `0x50` / `10..14`）、开关（`[D5 89/88]` + `[A9 grp D3 0/1]` + `[A9 grp D6 0]`）、亮度 DIM（`0..100%` 步进 10%，发 `[A9 grp D1 level]`）与色温 CCT（`2800K..6500K`，发 `[A9 grp D8 cct_val]`）；KEY 开启时全部常亮灯短/属性帧自动双发（`KEY ^ eff_id` + 原版同步字）；
    * **HYBRID 闪光联动按钮（Row 5：`闪灯:开/关` / `Flash:ON/OFF`）**：开启后立即发 `[A9 grp D6 00]` + `[A9 grp D1 00]` 使常亮灯空闲 `0%` 并同步保存目标亮度 `saved_dim`（`+0x06`），调整 `DIM +/-` 仅更新示数与 `saved_dim`；当 `send_short` 捕获真实引闪命令（`0x09/0x19/0x1A/0x21`）时，在发完 2.4G 闪光帧后紧接着自动发 `[A9 grp D1 saved_dim]` 恢复常亮灯亮度（HYBRID 不阻断闪光灯！），关闭按钮则立即还原 `saved_dim`；
  * **完整 `1/1024 ~ 1/1 ~ 1.1/1`（`0.0 ~ 10.1`）功率扩展**：
    * 注入 `0x080F1000`（1,361 B / 4 KiB），`0x64 = 1/1024 (0.0)`、`0x00 = 1/1 (10.0)`、**`0xFE = 1.1/1 (10.1)`**（遵循Godox `0xBC` 协议编码，绝不与 `0xFF=OFF` 冲突）；
    * 完整覆盖 `power_step(0x0801A38C)`（`0.1 EV` 102 档 / `0.3 EV` 32 档双向严密保留 `1/1 (0x00)` 绝不跳档）、`bar_max(0x0800AE28)`/`bar_pos(0x0800AE50)`/`slider_val2pwr(0x0800AD00)`、`format_power(0x0800776C)`/`multi_fmt(0x0800FF7C)`、`Min.Power` 8 项滚轮（`0x08015D70`/`0x08015FBE`/`0x08016034`）、`step_cb(0x080160B8)`、`boot_clamp(0x08026430`/`0x0802653C)`（重启保留 `0xFE`）及 ALL 组上下限（`0x0801B6CE`/`0x0801B796`/`0x0800A4FE`/`0x0800A736`）；
  * **满功率锁定**：旁路 `0x08012904` CC2500 PA 降功率分支（`0x46 → 0xFF`），无论 `KEY ON` 还是 `KEY OFF` 均锁定 1-100m 满功率 `PATABLE[0x3E]=0xFF`；
  * **字库适配说明**：经 LVGL 字库 `0x08067C18`（CN 183 码点）/ `0x0804ED50`（EN 95）/ `0x0805C9F4`（Big45 95）/ `0x080489A0`（Font16 157）静态验证，全部新增与扩展文案（含 `KEY`、`闪灯:开/关`、`Flash:ON/OFF`、`1/1024`、`1.1/1`、`10.1`、`0.0`）100% 零缺字、零豆腐块；
  * **选项组合**（2026-12-18 合并后实测）：默认（含顶栏重排 + 电量行）逐字节差异 **19,063 B**，**`123/123 PASS`**；`devinfo_batt=false` **18,738 B**（**108/108 PASS**）；`led_mgr=False`（`_noled`）**16,518 B**（**113/113 PASS**）；`touch_ui=False`（`_notouch`）**16,615 B**（**110/110 PASS**）；全关（三项均 false）**13,836 B**（**84/84 PASS**）；总长 **1,021,468 B** 不变；`devices/x3c/emu/run.py` 8,000,000 指令整机启动回归 **`HFSR=0x00000000 CFSR=0x00000000` 0 Fault PASS**。

## 顶栏图标等 ink 间隙重排（`topbar_reflow`，默认启用）

原版顶栏 5 个图标坐标固定，与 KEY 徽章 ink 重叠 12 px；各图标 `box_w` / `ofs_x` 互不相同，
按 x 坐标 pitch 收紧必然导致 ink 间隙发散。本功能在 `topbar_update` 出口按 **相邻可见图标 ink
边缘等间隙 8 px** 运行时重排，**电池图标冻结在原版 `x=299`**，KEY 徽章位置不变。
运行期按对象 `flags` 读取真实可见性；隐藏的 `ic267 / ic239 / ic138` 不占位，其余图标继续从 `batt` 起按 8 px 补位。
`topbar_reflow` 为机型 spec 级开关（默认开启），当前版本未暴露为 Studio/CLI 选项。

| 项 | 值 |
|---|---|
| 句柄表 | `0x200422FC`（8 槽 × 32 位；**比 X3-S 的 `0x200422F8` 大 4**） |
| 槽位偏移 | `ic204=0x08` / `ic138=0x0C` / `ic172=0x10` / `ic239=0x14` / `ic267=0x18` |
| 对齐函数 | `0x0802DB44`（`lv_obj_align`） |
| 脏检测快照 | `0x20012B40`（1 B，创建期写 `0xFF` 哨兵；全镜像零字面量引用） |
| 单档间隙 | `g = 8`（唯一档位） |
| 回退条件 | 5 图标全显时回退原版布局、不重排；X3-C 稳态最多 4 图标，5 图标态仅其它 X3 机型/瞬时状态可达 |

原版顶栏创建函数的坐标立即数（43/78/204/172/138/239/267/299）与 X3-S **逐条一致**，
仅整体偏移 `+0x60`，故几何常量可复用。

## 设备信息页电池电量行（`Battery: NN%`）

在原生「设置 → 设备信息」页 `Model:` / `Firmware:` 两行下方新增一行实时电量。

| 项 | 值 |
|---|---|
| 数据来源 | 原版 permille 链 `0x08005E90`（`permille = ch0*1000/ch1`），**不新增采样** |
| 换算 | `pct = clamp((permille - 630) * 100 / 190, 0, 100)` |
| 刷新 | 每帧检查，**仅整数百分比变化**才 `lv_label_set_text`；`0xFF` 哨兵保证首帧必刷新 |
| 位置 | `x=20, y=144`，`font_en`（`0x0804ED50`，29 px） |
| 注入 | 314 B 段 `0x080F5A00` + 3 个 4 B `B.W` 挂载点，全等长替换，文件长度不变 |
| 开关 | 默认开启；`--opt devinfo_batt=false` 产物名带 `_nobatt`，与「该功能从未存在」逐字节一致 |

**挂载点**

| 用途 | 地址 | 被替换的原版指令 |
|---|---|---|
| 建标收尾 | `0x0800731E` | `add sp,#0x10` + `mov r0,r4`，续跑 `0x08007322`（`pop.w {r4,r5,r6,r7,r8,lr}`） |
| 每帧刷新 | `0x08015384` | `ldrb r0,[r6,#7]` + `cmp r0,#0`；非零续跑 `0x0801538C`，零走 `0x08014C22` |
| permille 落盘 | `0x08005E90` | `ldr r1,[pc,#0x10c]` + `ldrb r2,[r1]`，续跑 `0x08005E94` |

> ★★★ **parent 寄存器是 `r6`，不是 X3-S 的 `r7`**：构建函数 `0x08006FD4` 在 `0x08006FD8`
> 执行 `mov r6,r0`，这是全函数**唯一**写 `r6` 的指令，到挂载点从未被改写，故 `r6` 就是页面
> 根容器。套用 `r7` 会取到无关值，使新建 label 挂错父容器层级，重演
> 「三行都在、升级按钮空白」的跨层缺陷。

验证：`verify_devinfo_batt_suite` 共 19 条断言（含 parent 来源隔离守卫、每帧段 `r6` 现场保护、
端到端「升级按钮未被挤出」行为级守卫）；关闭态跑 4 条洁净性断言。

## 快速开始

所有命令都以**仓库根目录**为当前目录执行（脚本内部用 `__file__` / `$PSScriptRoot` 推导仓库根，
因此在别的目录下用绝对路径调用也能正确找到固件与依赖）。

### 1. 准备 Python

```powershell
# 项目随附的便携运行时（windows，已含 capstone 5.0.7 / unicorn 2.1.4 / Pillow）
tools\python\python.exe --version

# 或者使用系统 Python 3.10+ 并安装依赖
pip install -r requirements.txt
```

### 2. 放入原版固件

```text
devices/x3c/firmware/X3_C_v1.38_app.bin
```

### 3. 跑无头模拟机（boot log / 统计）

```powershell
tools\python\python.exe devices\x3c\emu\run.py --max-insn 200000
```

输出：执行指令数、停止原因、最终 PC/SP/LR、热点与未知 MMIO 表、寄存器快照、机器摘要；
完整日志写到 `devices/x3c/emu/logs/boot_<时间戳>.log`。

更长的启动（软件延时很长，可只跑前段细粒度、再用快进模式）：

```powershell
tools\python\python.exe devices\x3c\emu\run.py --max-insn 8000000
tools\python\python.exe devices\x3c\emu\run.py --max-insn 50000000 --quiet
tools\python\python.exe devices\x3c\emu\run.py --max-insn 200000000 --scan-fb
```

### 4. 还原开机画面的 PNG（选做）

```powershell
tools\python\python.exe devices\x3c\emu\demo_x3.py --max-insn 3000000
```

会解码 XMC 8080 总线上的 LCD 字节流并在 `devices/x3c/emu/lcd_out/` 生成 PNG 快照和总线日志。

### 5. 网页调试界面（浏览器）

```powershell
# 推荐：直接双击 scripts\start_x3_sim.bat
# 或者：
powershell -NoProfile -ExecutionPolicy Bypass -File devices\x3c\emu\start_x3_sim.ps1
```

浏览器打开 <http://127.0.0.1:18765/>：左侧是还原的 368x448 屏幕，右侧可看寄存器、反汇编
（支持断点）、内存、外设状态，并可 运行/暂停/单步/复位。

停止：双击 `scripts\stop_x3_sim.bat`，或

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File devices\x3c\emu\stop_x3_sim.ps1
```

> 两个 ps1 都只按端口/记录 PID 精确关闭本项目的 `web_server.py`，不会动其它浏览器进程。
> 交互式命令行调试器（无需浏览器）：`tools\python\python.exe devices\x3c\emu\debug.py`。

## 目录说明

| 目录 | 内容 |
|---|---|
| `firmware/` | 原版固件（`*.bin` 被 gitignore，仅本地存在） |
| `re/` | 逆向报告：`HARDWARE.md`（MCU/启动链/内存/中断/LCD/射频/USB 识别）、`PROTOCOL.md`（2.4 GHz 协议证据）、`GHIDRA_REPORT.md`、`UI_STRINGS.md`、`CONTEXT.md`；`ghidra_exports/` 是 Ghidra 全量导出（函数表、反编译 C、字符串、交叉引用、调用图、向量表校验），`hwscan_strings.tsv` 为原始字符串转储 |
| `emu/` | Unicorn Cortex-M4 模拟机 + 命令行调试器 + 网页调试器（见 [`emu/README.md`](emu/README.md)） |
| `analysis/` | 早期静态分析产物（`functions.json` / `disasm.txt` / `mmio.json` / `literals.json` / `summary.txt`） |
| `lead/` | 项目早期 Lead 的启动/追踪试验脚本（历史材料，保留供参考） |
| `recon/` | 更早的散装逆向脚本（`*.py`）与证据文本（`strings.txt`、`t4.out` 等）；脚本按新布局读取 `devices/<设备>/firmware/` 下的固件，请在仓库根目录运行 |
| `tools/` | Ghidra 驱动、`hwscan_*` 硬件扫描脚本、Capstone 回退导出器；用法见 [`tools/GHIDRA_USAGE.md`](tools/GHIDRA_USAGE.md) |
| `py/` | 便携 Python 运行时（gitignore，仅本地；日常请优先用仓库根的 `tools/python`） |

## 关键文档

- [`re/HARDWARE.md`](re/HARDWARE.md) —— 硬件识别与地址地图（MCU、启动链、内存、IRQ、LCD、射频、USB）
- [`re/PROTOCOL.md`](re/PROTOCOL.md) —— 2.4 GHz 链路（CC2500 同步字/频点表/包格式）证据
- [`re/GHIDRA_REPORT.md`](re/GHIDRA_REPORT.md) —— Ghidra 分析记录与导出数据说明
- [`re/UI_STRINGS.md`](re/UI_STRINGS.md) —— UI 字符串清单与 ADR 引用分析
- [`re/CONTEXT.md`](re/CONTEXT.md) —— 早期任务上下文与工作划分
- [`emu/README.md`](emu/README.md) —— 模拟机架构、命令行用法、Python API、外设模型行为
- [`emu/FINDINGS.md`](emu/FINDINGS.md) —— 模拟机调试发现日志（append-only）
- [`tools/GHIDRA_USAGE.md`](tools/GHIDRA_USAGE.md) —— Ghidra 安装/反编译/重新导入导出流程

## 与仓库其它部分的关系

- 补丁引擎：`keypatch/devices/x3c.py`（原位替换固件中的「ID → CC2500 同步字」函数，设备模块
  读取的镜像路径为 `devices/x3c/firmware/X3_C_v1.38_app.bin`）。
- 可视化密钥工坊：`studio/`（浏览器里勾选 X3-C、生成并导出定制固件）。
- 整体介绍、快速开始与许可声明见仓库根目录 `README.md`。

## 备注

- 历史脚本（`recon/`、`lead/`、`analysis/`、`re/ghidra_exports/`）中的地址与日志是只读证据，
  可能保留了整理前的旧路径写法；**使用说明与可执行脚本**已全部更新为当前冻结布局。
- `devices/x3c/py/`、`devices/x3c/firmware/*.bin`、`**/lcd_out/`、`**/emu/logs/` 均被 `.gitignore`
  忽略，不会进入版本库。
