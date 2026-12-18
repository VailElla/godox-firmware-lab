# 轨道 B：神牛 X3 Pro ESP32-C3 / ESP32-S3 蓝牙协处理器工程

本工程基于 **ESP-IDF v5.x + NimBLE 双角色协议栈**，用于替代 X3 Pro 原装纯从机（Peripheral-only）蓝牙子模组，实现**脱离手机/电脑的完全独立机身三品牌常亮灯直控、快门同步闪光与 16 步灯光编程**。

---

## 一、架构与模块清单

| 文件 | 职责说明 |
|---|---|
| `CMakeLists.txt` / `main/CMakeLists.txt` | ESP-IDF v5.x 工程与组件配置 |
| `sdkconfig.defaults` | 启用 NimBLE 双角色（Peripheral + Central + Broadcaster + Observer）、5 路并发连接、1000Hz FreeRTOS 节拍 |
| `main/x3pro_bridge_proto.h/.c` | 纯 C99 零平台依赖：CRC-8/MAXIM-DOW（与 STM32U5 Flash `0x080B2074` 一致）、CRC-16/XMODEM、CRC-16/MODBUS、XOR、权威 `0xF0 0xB0..0xBA` 双向流式解析与 `LEN<=16` 硬限保护（100% 逐字节对齐 `keypatch/x3pro_led_prog.py`） |
| `main/brand_ble_encoders.h/.c` | 纯 C99 零平台依赖：神牛 V2/V3 & `0xF7` 单次闪光 + **完整 FIPS-197 AES-128 / CMAC / CCM / SIG Mesh `k2/k4` / ADV Bearer `0x2A`**、智云 ZYBL (`0xFEE9`)、斯丹德 SIS (`55 AA` 5B/13B 修复 `hue=256`) 与 Nor_Photo (`6B XOR`) |
| `main/app_main.c` | NimBLE 双角色调度：Peripheral 暴露 `0xFFF0`/`0xFEC0` 100% 兼容原厂 Godox Flash App；Central 缓存最多 4 路常亮灯写句柄 + 神牛 `AD Type 0x2A` 广播直发，实时响应 STM32U5 `0xB8` 快门脉冲 / `0xB9` 遥测 / `0xBA` 时间轴步进 |

### 权威扩展串口协议对齐速查（`keypatch/x3pro_led_prog.py`，小端序）
- **下行（ESP32/Host → STM32U5，均满足 `LEN <= 16`）**：
  - `0xB0 (LEN=2..4)`：`[enable][brand_mask]([sync_mode]([fl_mode]))`
  - `0xB1 (LEN=6)`：`[brand_mask][ch_grp][power_on][dim][cct][mode]`
  - `0xB2 (LEN=6)`：`[hue:u16le][sat][fx_grp][fx_sub][single_flash_trig]`
  - `0xB3 (LEN=12..14)`：`[step_idx][brand_mask][gid][mode][dim][cct][hue:u16le][sat][dur_ticks:u16le][flags]([fx_grp]([fx_sub]))`
  - `0xB4 (LEN=1..4)`：`[op]([preset_id]([loop_cnt]([total_steps])))`
  - `0xB5 (LEN=7..8)`：`[pulse_ticks:u16le][peak_dim][peak_cct][base_dim][base_cct][flags]([sync_gid])`
  - `0xB6 (LEN=0..1)`：`([query_type])` → 触发 STM32U5 回报 `0xF0 0xB9`
- **上行（STM32U5 → ESP32/Host）**：
  - `0xB8 (LEN=9)`：`[fire_cmd][phase][brand_mask][gid][dim][cct][pulse_ticks:u16le][mode]`
  - `0xB9 (LEN=12)`：`[ver_code][enable][brand_mask][sync_mode][tl_state][preset_id][cur_step][total_steps][fl_mode][focus_grp][fire_count][tx_seq]`
  - `0xBA (LEN=12)`：`[step_idx][brand_mask][gid][mode][dim][cct][hue:u16le][sat][fx_grp][fx_sub][flags]`

---

## 二、X3 Pro 4 线硬件接线图（实证源自 STM32U5 反汇编）

> **电压提醒**：X3 Pro STM32U5 I/O 与 ESP32-C3/S3 均为 **3.3V CMOS 电平**，严禁接入 5V 串口！

```text
  X3 Pro 主板 (STM32U599/5A9)                ESP32-C3 (SuperMini)      ESP32-S3 (DevKit)
  =============================              =====================     =====================
  PA2 (USART2_TX, 115200 8N1)  ----------->  GPIO5 (UART1_RX)          GPIO18 (UART1_RX)
  PA3 (USART2_RX, 115200 8N1)  <-----------  GPIO4 (UART1_TX)          GPIO17 (UART1_TX)
  PC3 (BLE_PWR_EN, 高有效)     ----------->  LDO EN / GPIO7 (监测)     LDO EN / GPIO20 (监测)
  PA1 (EXTI1 上升沿硬件引闪)    <-----------  GPIO6 (TRIG_OUT, 2ms脉冲) GPIO19 (TRIG_OUT, 2ms脉冲)
  GND                          <==========>  GND                       GND
  3.3V (独立低噪 LDO >=500mA)  <==========>  3V3                       3V3
```

### 供电特别注意事项
- 原厂 `PC3` 引脚驱动能力仅适配微安/十几毫安级原厂 BLE 子模组，而 **ESP32-C3/S3 在蓝牙发射瞬间峰值电流可达 250–350 mA**！
- **绝对禁止直接用 `PC3` GPIO 脚给 ESP32 供电！** 请将 `PC3` 接入一颗外部 3.3V/500mA 低压差 LDO（如 AP2112K-3.3 / ME6211-3.3）的 `EN` 使能脚，并由 X3 Pro 锂电池母线（VBAT）为该 LDO 输入供电，并在 ESP32 `3V3` 端并联 `22uF + 100nF` 退耦电容。

---

## 三、编译与烧录步骤（ESP-IDF v5.x）

在已激活 ESP-IDF v5.x 环境的终端中执行：

```powershell
cd ble_bridge\esp32_coprocessor

# 方式 A：面向 ESP32-C3（超小体积推荐，适合塞入 X3 Pro 机身）
idf.py set-target esp32c3
idf.py build
idf.py -p COMx flash monitor

# 方式 B：面向 ESP32-S3（适合桌面开发板原型验证）
idf.py set-target esp32s3
idf.py build
idf.py -p COMx flash monitor
```

### 神牛 BLE Mesh 密钥替换说明
`main/app_main.c` 中的 `k_default_net_key` / `k_default_app_key` 为公开实测回归向量密钥。控制您自己的已配网神牛常亮灯前，请从 `Godox Light` 导出您的 `NetKey`（16B）、`AppKey`（16B）与目标组播/单播地址，替换 `app_main.c` 中的默认密钥或通过 NVS 写入，并保持 `src_addr = 0x00F0`（切勿与手机 App 的 `0x0001` 重叠，避免触发 SIG Mesh 序列号重放丢包）。

---

## 四、安全免责与实机排错指南

1. **安全与免责声明**：拆机焊接存在损坏主板、丧失官方保修与锂电池短路风险。拆机前务必先拔下机身电池排线，使用防静电烙铁，并优先使用轨道 A（免拆机 `ble_bridge/gateway.py`）完成协议与灯具联调后再进行硬件改装。
2. **开机无法显示 `"GDBH-XXXX"` 蓝牙名**：
   - 检查 `PA2 ↔ UART1_RX` 与 `PA3 ↔ UART1_TX` 是否反接；
   - X3 Pro 开机每 25ms 发送 `F0 E1 01 06 04`，查看 `idf.py monitor` 是否收到并回复了 `0xC1` 帧。
3. **手机 Godox Flash App 测试引闪无反应**：
   - 测量 `TRIG_OUT`（`GPIO6` / `GPIO19`）在点击 App 测试按钮时是否产生 2ms 的 3.3V 高电平脉冲；
   - 确认 X3 Pro 的 `BLE_Connected` 已置位（需先至少收发过 1 条合法 `0xF0` 帧，如开机 `0xC1` 名称帧，原厂 `EXTI1_IRQHandler` 会检查 `BLE_Connected != 0`！）。
4. **神牛灯具未响应广播指令**：
   - 确认 `NetKey`/`AppKey`/`IVIndex` 与灯具当前网络一致，且 `s_godox_seq` 高于该 `src_addr` 曾用过的最大序列号（若之前曾刷机归零，请调大 `s_godox_seq` 初值或更换 `src_addr`）。
5. **智云灯具 G60 响应变慢**：
   - 智云 `0xFEE9` 写入需使用 `Write With Response`（本代码已默认启用 `with_rsp = true`），且实机单事务延迟 ~30ms；快门脉冲前已自动缓存色温避免触发瞬间双写。
