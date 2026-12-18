# 神牛 X3 Pro 五品牌蓝牙常亮灯控制 + 灯光编程 + 双轨桥接与 ESP32 协处理器工程 (`ble_bridge`)

本工程将逆向与实机验证的五品牌蓝牙常亮灯协议（**神牛 Godox BLE Mesh**、**智云 Zhiyun ZYBL**、**斯丹德 Sidande SIS / Nor_Photo**、**爱图仕 / Amaran Sidus Link Telink BLE SIG Mesh**、**影器 / INKEE Gold Crow 金乌系列无连接 BLE 广播 `0x004E`**）与 **神牛 X3 Pro STM32U5 扩展串口协议 (`0xF0 0xB0..0xBC`)** 整合为一套模块化、零幻觉、可直接落地的双轨工程体系。

> **X3 Pro S 与影器 GC150** · 外部桥接程序可以构造影器广播，原装蓝牙模块能否自行发送仍待验证。见[免拆实验、脱敏样本与桌面原型](../research/x3pro_gc150/README.md)。

---

## 一、工程目录结构

```text
ble_bridge/
├── README.md                              # 本说明文档
├── gateway.py                             # 轨道 A：免拆机 BLE/串口桥接网关 + 灯光编程 CLI + 离线仿真 (--simulate)
├── examples/
│   └── sample_timeline_16step.json        # 16 步三品牌灯光编程与快门同步示例配置
├── protocols/                             # 统一三品牌蓝牙协议库（纯 Python 标准库，零外部依赖）
│   ├── __init__.py
│   ├── crc_utils.py                       # CRC-8/MAXIM-DOW, CRC-16/XMODEM, CRC-16/MODBUS, XOR-8
│   ├── x3pro_uart.py                      # X3 Pro USART2 原厂 (0xA0/A1/C1/E1/E0) + 扩展 (0xB0..0xBA) 编解码与流式解析
│   ├── godox_mesh.py                      # 神牛 BLE Mesh (AES-128/CMAC/CCM, k1-k4, Proxy 0x1828, ADV 0x2A, V2/V3, F7单次闪光, 0x0E/0F/10编程) + 引闪器 0xFFF0/0xFEC0
│   ├── amaran_mesh.py                     # 爱图仕 / Amaran Telink BLE SIG Mesh (Pano 60c 等：0x1828/2ADD/2ADE + Telink 0x26 单包 CCT/G-M/HSI/OnOff/Brightness + 4B-MIC Proxy Config + amaran.db 一键密钥读取)
│   └── inkee_gc.py                        # 影器 / INKEE Gold Crow 金乌系列无连接 BLE 广播 (AD 0xFF, CompanyID 0x004E, 16B 载荷：配对 0x10/0x11、开关 0x41/0x42、0–150% 亮度 0x43、2700–6500K 色温 0x46、HSI 0x4A、FX 0xA0/0xB0、Turbo 0xA1)
│   ├── zhiyun_zybl.py                     # 智云 ZYBL (0xFEE9, 3套Profile, 0x1001..0x100B, 0x0A01/02, 19B脉冲闪光, 流式解析)
│   └── sidande_sis.py                     # 斯丹德 SIS (0xA002/C304/C305, 55 AA + Modbus-CRC16, 5B/13B, 修复 hue=256, 全9组FX, 1~24Hz频闪, MY/MIC/STA, 心跳0x30) + Nor_Photo (6B XOR)
├── esp32_coprocessor/                     # 轨道 B：ESP32-C3 / ESP32-S3 蓝牙协处理器工程 (ESP-IDF v5.x + NimBLE)
│   ├── CMakeLists.txt
│   ├── sdkconfig.defaults
│   ├── README.md                          # 4 线引脚接线图 (PA2/PA3/PC3/PA1)、供电规范、编译烧录与排错指南
│   └── main/
│       ├── CMakeLists.txt
│       ├── x3pro_bridge_proto.h / .c      # 纯 C99 校验算法与权威 0xF0 0xB0..0xBA 双向状态机 (RISC-V 2.18 KB / Xtensa 1.92 KB ROM)
│       ├── brand_ble_encoders.h / .c      # 纯 C99 三品牌编码 + 完整 AES-128/CMAC/CCM/SIG Mesh ADV 0x2A (RISC-V 5.15 KB / Xtensa 4.45 KB ROM)
│       └── app_main.c                     # NimBLE 双角色：Peripheral (0xFFF0/0xFEC0 原厂兼容) + Central/ADV Bearer
└── tests/
    └── test_e2e.py                        # 端到端全量测试套件（黄金向量 + 0xB0..0xBA + 离线仿真 + C99 DLL ctypes 逐字节对拍）
```

---

## 二、核心协议对齐与关键技术实证

### 2.1 X3 Pro `USART2` (`0xF0`) 与 STM32U5 100% 字节对齐说明
- **物理接口**：`USART2 (PA2 TX / PA3 RX, 115200 8N1)`、`PC3 (BLE_EN)`、`PA1 (EXTI1 上升沿引闪)`。
- **帧格式**：`[0xF0] [CMD] [LEN] [PAYLOAD: LEN B] [CRC8]`；2 字节确认帧：`[0xF0] [CMD]`。
- **校验算法实证勘误**：直接反汇编原厂 `X3pro_C_v1.22_app.bin @ 0x08022094` 并提取 Flash `0x080B2074` 处 256 字节查找表证实，原厂 STM32U5 串口协议使用标准 **CRC-8/MAXIM-DOW**（poly `0x31` / 反射 `0x8C`, init `0x00`, xorout `0x00`，与神牛 BLE Mesh 应用层和 `0xFEC0` 完全共用同一算法！该项已由 `tests/test_e2e.py` 与原厂 `.bin` 逐字节断言核验，纠正了 `DECISION.md` §4.5A 中的一处 SUM8 文字笔误）。
- **红雷 #4 安全硬限**：原厂 `rx_buf[]` (`0x200005B9..0x200005CE`) 仅 22 字节且无长度校验。本工程 Python SDK 与 ESP32 C99 代码均强制执行 **`0xB0..0xBF` 扩展命令 `LEN <= 16`（总帧长 `<= 20B < 22B`）**，零修改原厂 `BLE_RxByte` 即绝对杜绝踩踏 `BLE_Connected` 等连接态变量！
- **权威扩展命令表（与 `keypatch/x3pro_led_prog.py` 全 5 版 STM32U5 固件机器码 100% 逐字节一致，小端序）**：

| CMD | 方向 | `LEN` | 载荷布局 | 功能说明 |
|---|---|---|---|---|
| `0xB0` | Host → U5 | `2..4` | `[enable:1][brand_mask:1]([sync_mode:1]([fl_mode:1]))` | 全局使能 (`bit0`=时间轴, `bit1`=闪光同步, `bit2`=UART推送, `bit3`=LED_ONLY静音氙气) 与目标品牌掩码 |
| `0xB1` | Host → U5 | `6` | `[brand_mask:1][ch_grp:1][power_on:1][dim:1][cct:1][mode:1]` | 实时常亮灯控制（`bit0` 走原生 2.4G，`enable&4` 同步吐出 `0xBA step=0xFF`） |
| `0xB2` | Host → U5 | `6` | `[hue:u16le][sat:1][fx_grp:1][fx_sub:1][single_flash_trig:1]` | 实时 HSI/FX 参数更新，或 `single_flash_trig!=0` 立即软件触发单次闪光同步 (`0xB8`) |
| `0xB3` | Host → U5 | `12..14` | `[step_idx:1][brand_mask:1][gid:1][mode:1][dim:1][cct:1][hue:u16le][sat:1][dur_ticks:u16le][flags:1]([fx_grp:1]([fx_sub:1]))` | 写 16 步时间轴条目（`dur_ticks = ms / 5`，`flags: bit0=fade, bit1=wait_trig`） |
| `0xB4` | Host → U5 | `1..4` | `[op:1]([preset_id:1]([loop_cnt:1]([total_steps:1])))` | 时间轴控制：`0=STOP, 1=PLAY, 2=PAUSE, 3=LOAD_PRESET_STOP, 4=LOAD_PRESET_PLAY` |
| `0xB5` | Host → U5 | `7..8` | `[pulse_ticks:u16le][peak_dim:1][peak_cct:1][base_dim:1][base_cct:1][flags:1]([sync_gid:1])` | 闪光同步参数配置（`pulse_ticks = ms / 5`） |
| `0xB6` | Host → U5 | `0..1` | `([query_type:1])` | 查询状态 → 触发 STM32U5 回报 `0xF0 0xB9` 遥测帧 |
| `0xB8` | U5 → Host | `9` | `[fire_cmd:1][phase:1][brand_mask:1][gid:1][dim:1][cct:1][pulse_ticks:u16le][mode:1]` | 快门同步脉冲异步推送（`phase=1` 峰值上升沿，`phase=0` 脉宽到期基线回暗） |
| `0xB9` | U5 → Host | `12` | `[ver_code:1][enable:1][brand_mask:1][sync_mode:1][tl_state:1][preset_id:1][cur_step:1][total_steps:1][fl_mode:1][focus_grp:1][fire_count:1][tx_seq:1]` | STM32U5 扩展引擎遥测状态回复 |
| `0xBA` | U5 → Host | `12` | `[step_idx:1][brand_mask:1][gid:1][mode:1][dim:1][cct:1][hue:u16le][sat:1][fx_grp:1][fx_sub:1][flags:1]` | 时间轴步进 (`step_idx=0..15`) 或实时控灯 (`step_idx=0xFF`) 三品牌广播帧 |

### 2.2 五品牌常亮灯与快门闪光同步机制一览

| 品牌协议 | 传输通道 | 校验与加密 | 快门同步脉冲 (`0xF0 0xB8`) 策略 | 灯光编程 (`0xF0 0xBA`) 特色能力 |
|---|---|---|---|---|
| **神牛 Godox** | SIG Mesh Proxy (`0x1828/2ADD`) + **ADV Bearer (`AD Type 0x2A`)** | AES-128 CCM/CMAC + `CRC-8/MAXIM-DOW` | **V3 `0xF7` 硬件单次闪光触发 (`trigger=0x01` 待命 / `0x02` 开火)** + V2 `0xF0` 单包极速广播 | 完整支持 `FE/F0/F1/F2/F3/F4/F5/F7/F8/F9/FA/FC/FD` + 原生色块编程 `0x0E`/`0x0F`/`0x10` |
| **智云 Zhiyun** | ZYBL 明文 GATT (`0xFEE9`, `d44bc439-...00/01`) | 无加密 + `CRC-16/XMODEM` (小端，仅算 Body) | 暗态预置 CCT (`0x1002`) + 触发瞬间单发 **19B `0x1001` 亮度脉冲** | 完整覆盖 3 套 Profile (`PL103`/`X100&M20C`/`Mesh SDK`) + `0x1001..0x100B` + `0x0A01/02` |
| **斯丹德 Sidande** | 新协议 SIS (`0xA002/C304/C305`)；旧协议 Nor_Photo (`6E400001/02`) | SIS: `CRC-16/MODBUS` (LE, 不含 `55 AA`)；Nor: 6B XOR | `55 AA` `Cmd 0x01` 5B/13B 瞬态亮度脉冲与基线恢复 | 修复官方 JS **`hue=256` 编码 Bug** (`01 00`)；全 9 组 FX；`FS/LCP` 彩虹/流光自定义 **1~24Hz 高频频闪**；MY/MIC/STA |
| **爱图仕 / Amaran** (`BrandMask=0x20`) | SIG Mesh Proxy (`0x1828/2ADD/2ADE`) + **ADV Bearer (`0x2A`)** | AES-128 CCM/CMAC + Telink 4B-MIC Proxy Config + 10B Sum8 | 暗态预置 CCT (`0x82`) + 触发瞬间单发 11B 非分片 **`0x8F` 纯亮度脉冲** (0.1% 精度) | 原生支持 **Pano 60c** 等 RGBWW 全彩 (`2300–10000K` + G/M `-10..+10` + HSI `0..360°`)，Beacon 自动同步 IV Index，支持从 Amaran Desktop `amaran.db` 只读一键导入 NetKey/AppKey |
| **影器 / INKEE 金乌** (`BrandMask=0x40`) | **无连接 BLE 广播 (`AD 0xFF`, CompanyID `0x004E`)** | 固定头 `7F 6D 3F 65` + `seq` + `05` + `uuid[3]` + `grp` + `cmd` + `data[5]` (20B AD PDU) | 零 GATT 建连开销：上升沿直发 **`0x46` CCT + `0x43` 亮度峰值**，下降沿单包 **`0x43=0`** 极速回暗 | 原生覆盖 **GC30 / GC60 / GC150 / GCA12 / GCA20U / GCA30C / CC700**，开机 10 秒内 `0x10` 配对绑定，支持 `0–150%` 超频亮度、`2700–6500K` (`(K-2700)//38`)、HSI `0..360°`、FX 与 Turbo 模式 |

---

## 三、快速上手

### 3.1 轨道 A：离线全流程仿真（零硬件、零第三方依赖）
```powershell
e:\01-项目库\神牛\tools\python\python.exe e:\01-项目库\神牛\ble_bridge\gateway.py --simulate
```
该命令将依次演示：
1. 读取 `examples/sample_timeline_16step.json` 并编译为 22 条标准 X3 Pro `0xF0 0xB0/B5/B4/B3/B2/B6` 下发帧（全部通过 MCU 流式解析器与 `LEN<=16` 检查）；
2. 模拟 X3 Pro 触发快门发出 `0xF0 0xB8` 上升沿/下降沿脉冲，并发生成神牛 Mesh Proxy/ADV `0x2A`（含加密与反向解密核验）、智云 19B ZYBL 闪光帧、斯丹德 `55 AA` SIS 与 Nor_Photo 脉冲帧；
3. 模拟 X3 Pro 16 步时间轴调度器依次回放 16 条 `0xF0 0xBA` 帧并实时扇出三品牌 BLE 报文。

### 3.2 编译自定义灯光编程 JSON 为 X3 Pro 下发指令序列
```powershell
e:\01-项目库\神牛\tools\python\python.exe e:\01-项目库\神牛\ble_bridge\gateway.py compile e:\01-项目库\神牛\ble_bridge\examples\sample_timeline_16step.json --out frames.hex
```

### 3.3 轨道 A：实机 BLE / 串口网关模式
需先安装可选依赖：
```powershell
e:\01-项目库\神牛\tools\python\python.exe -m pip install bleak pyserial
```
然后扫描并启动实机网关（未安装依赖时脚本会给出友好提示而不会崩溃）：
```powershell
# 扫描周围神牛 / 智云 / 斯丹德常亮灯与 X3 Pro
e:\01-项目库\神牛\tools\python\python.exe e:\01-项目库\神牛\ble_bridge\gateway.py scan --timeout 6

# 启动串口或 BLE 实时网关并下发 16 步灯光编程脚本
e:\01-项目库\神牛\tools\python\python.exe e:\01-项目库\神牛\ble_bridge\gateway.py run --serial COM3 --program e:\01-项目库\神牛\ble_bridge\examples\sample_timeline_16step.json
```

### 3.4 轨道 B：ESP32-C3 / ESP32-S3 蓝牙协处理器
详见 [esp32_coprocessor/README.md](file:///e:/01-项目库/神牛/ble_bridge/esp32_coprocessor/README.md) 获取完整 4 线接线图、LDO 供电规范、ESP-IDF v5.x 编译烧录步骤与实机排错清单。

---

## 四、运行端到端全量测试套件

```powershell
e:\01-项目库\神牛\tools\python\python.exe e:\01-项目库\神牛\ble_bridge\tests\test_e2e.py -v
```

测试套件完整覆盖：
- `CRC-8/MAXIM-DOW` 与原厂 `X3pro_C_v1.22_app.bin @ 0x080B2074` 256B 查找表逐字节复核；
- X3 Pro 原厂命令 (`0xA0/A1/C1/E1`) + 全部扩展命令 (`0xB0..0xBA`) + `LEN<=16` 红雷 #4 拦截 + 流式粘包/拆包/坏 CRC/2B ACK 压测；
- 神牛 7/7 加密 Mesh 抓包 PDU + `0xF7` 单次闪光 + `0x0E/0x0F/0x10` 原生序列编程 + ADV `0x2A`；
- 智云 8/8 实机 MOLUS G60 抓包帧 + 3 套 Profile + 流式分片恢复；
- 斯丹德全 9 组黄金向量（含 `hue=256` 修复、1~24Hz 自定义频闪、MY/MIC/STA、心跳 `0x30`、Nor_Photo）；
- 完整离线网关仿真与 CLI 编译；
- **ESP32 C99 源码真编译交叉验证**：主机 MSVC `cl.exe` 编译 DLL 通过 `ctypes` 逐字节对拍所有黄金向量（含纯 C99 AES-CCM 7/7 神牛加密 Mesh PDU！）+ `riscv32-esp-elf-gcc` / `xtensa-esp32s3-elf-gcc` `-std=c99 -Wall -Wextra -Werror` 严格零警告交叉编译验证；
- **终极三端真字节流闭环联调 (`test_unicorn_stm32_to_gateway_and_c99_loopback`)**：使用 Unicorn 直接加载实机补丁固件 `keypatch/out/led_prog/X3pro_C_v1.22_app_ledprog.bin`，将 `x3pro_uart` 生成的 `0xB0..0xB6` 真实串口字节流灌入 STM32U5 `BLE_Task` 并调用 `RF_Send2B(0x09)` 触发快门，截获 STM32U5 机器码真实吐出的全部 `0xB8/0xB9/0xBA` 原始字节流，原封不动同时喂给 Python `gateway.py` 与 MSVC 编译的 ESP32 C99 DLL，断言三品牌输出帧全部反向解密通过且 Python 与 C99 逐字节 100% 一致！
