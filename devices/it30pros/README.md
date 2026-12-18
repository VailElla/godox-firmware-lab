# Godox iT30Pro S（`it30pros`）—— 私有同步字密钥补丁

| 项目 | 值 |
|---|---|
| 设备类型 | 迷你闪光灯 / 无线主控引闪器（flash / Master+Receiver） |
| 型号 / 版本 | iT30Pro S / V1.07 |
| 原厂固件 | `iT30ProS_V1.07.bin`（688,182 B，**G3 V2.0 容器**，内嵌名 `iT30ProSiT30SV480S_V1.07.bin`） |
| 原厂 SHA256 | `f54deb64665cadb4927bfdf74553402cd33b6f392c3e74a5129bc2377fd16f55` |
| 真实 Flash 基址 | `0x0800C000`（Cortex-M4F Thumb-2，payload 688,128 B） |
| 补丁模块 | `keypatch/devices/it30pros.py`（共用引擎 `keypatch/families/cm4_proii.py`） |
| 密钥开关 | 设置菜单 **Trigger Dist（引闪距离）**（`settings[0]` = `0x20000F18`），**不占 CH / ID** |
| 生效方式 | **改值毫秒级即时生效（Master TX 与 Receiver RX 双模式）**，自动持久化至 Flash |
| 功率下限核查 | 原厂 Manual 脉宽表底端 5 项及 TTL 101 项表底端 25 项均已锁平在硬件 IGBT 下限 `25` 刻度，已达物理最低脉宽，不强行解锁。 |

> 原厂固件不随仓库分发，请从神牛官网获取并放置到 `devices/it30pros/firmware/iT30ProS_V1.07.bin`。

## 可选的主控 Gr 滑动选组

在 Studio 勾选「主控 Gr 滑动选组（实验）」或传入 `--opt tx_gr_scroll=true`。进入 TX → Gr 后上滑到底，点 **☰ ±** 从 A–F、1–3 中选组。轻点组名或功率进入单组页，调整造型灯、色温和焦距。保留 1/1024 增强选项时，兼容外灯的手动功率可调至 1/8192。本机闪光功率范围保持不变。此选项默认关闭。详见[操作图示、兼容性与离线验证](gr_scroll/README.md)。

## 1. 开关用法

- **开启私有密钥模式**：设置菜单 → **引闪距离（Trigger Dist）** 设为 `0-30m` → 立即切换为私有 `KEY`（发射/接收双模式均生效）。
- **关闭（恢复原厂）**：设置菜单 → **引闪距离（Trigger Dist）** 设回 `1-100m` → 立即恢复原厂 `50024 // (ID + 1)`。
- **射频功率保护**：已旁路 `set_pa_power`（`0x0801B6A0`）的 `0-30m` 功率衰减分支，开启密钥模式后**仍保持 `1-100m` 满功率射频输出**。

## 2. 补丁点清单（真实基址 `0x0800C000`）

| 地址 | 长度 | 改动 | 说明 |
|---|---:|---|---|
| `0x080B3600` | 代码洞 | 写入空闲 `0xFF` 洞 | S1/S2 密钥判定 + TX/RX 轮询 |
| `0x08018804` | 10 B | `b.w cave_h1` + NOP×3 | S1 无线同步/恢复（`0x080187F4`） |
| `0x080213E6` | 10 B | `b.w cave_h2` + NOP×3 | S2 常规同步字（`0x080213E4`） |
| `0x0801C05E` | 4 B | `bl cave_poll` | Master (TX) 主循环轮询即时生效 |
| `0x0801C09A` | 4 B | `bl cave_poll` | Receiver (RX) 主循环轮询即时生效 |
| `0x0801B6C6` | 2 B | `cbz → b` | 旁路 `0-30m` 射频功率衰减，保持满功率 |

## 刷机与回滚

- 本模块声明 `container_builtin=True`，`apply()` 自动拆封 G3 V2.0 容器、原位改写 payload、重算 MD5 并保持原内嵌文件名 `iT30ProSiT30SV480S_V1.07.bin` 等长封回，可直接用官方 G3 刷入。
- 软回滚：菜单把 **引闪距离** 设回 `1-100m`；硬回滚：用 G3 刷回原厂 `iT30ProS_V1.07.bin`。
