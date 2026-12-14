# Godox V480 S (V1.03) Sony MI 原厂协议补齐、相机待机唤醒修复与机内色温开关

> 补丁模块：[`keypatch/v480s_sony_oem_patch.py`](../../../keypatch/v480s_sony_oem_patch.py)（已集成至 [`keypatch/devices/v480s.py`](../../../keypatch/devices/v480s.py) 的 `sony_oem_fix` 选项，默认开启，可用 `--opt sony_oem_fix=false` 关闭）  
> 目标固件：`devices/v480s/firmware/V480S_V1.03.bin`（G3 V2.0 容器，753,705 B；主控 STM32F4 `0x000000..0x0AFFFF` + 内置热靴子 MCU STM32F0 `0x0B0000..0x0B7FFF`）

---

## 一、背景与发现

V480 S 内部包含两颗 MCU：主控 STM32F405（链接基址 `0x08008000`）负责 UI、电容/IGBT 触发与 CC2500 2.4G；嵌入式热靴子 MCU STM32F0（链接基址 `0x08002000`，纯 ARMv6-M Thumb-1）负责 Sony MI 热靴 BF1.0 / BF2.0 协议通信。首次开机主控（`0x0802DFEC`）检测到热靴 32 KB 镜像 32 位字节和变化后，会在 1~2 秒内经内部串口自动更新 STM32F0 应用区（Bootloader `0x08000000..0x08001FFF` 受保护，刷回原厂固件即可完整恢复）。

对原厂热靴子固件及 Sony 机身 MI 协议双向分析后，定位到原厂 V480 S 直接复用 V100 S 热靴固件遗留的 6 项协议与稳定性缺陷：

| 层 | 选项 / 开关 | 位置 | 问题描述与修复方案 |
|---|---|---|---|
| **1** | `zoom_fix` | HS `0x080078DE..0x08007905`、`0x080082B8` | **双向变焦错档 + `IVNf/VNf` 闪光指数虚高**：原厂 B2F `cmd 0x1E` 将 24/28/35mm 错映射为 28mm、50/70/85mm 顺延低一档；F2B `0x4F` 将 1-based 焦段索引 `1..7` 直接送入 0-based 表导致 24~70mm 全程虚报高一档焦段与约 `+0.6 EV` `IVNf/VNf`。修复为精确 1:1 映射 `24..105mm <-> 0x11..0x17`（135/200mm 钳位 105mm），保留 Auto Zoom 与 14mm 广角散光片路径不变。 |
| **2** | `model_fix` | HS `0x0800901C` -> `Frame2` (`0x2000022E`) | **型号标识修正**：原厂上报 `"GODOX V100S"`，开机初始化修正为 `"GODOX V480S"` 并重算 Sony 线校验和 `((sum << 2) + 2) & 0xFF`。 |
| **3** | `caps_fix` | HS `0x0800901C` -> `Frame3` (`0x2000023D`) | **机身能力掩码对齐**：清除 `Frame3[0x21]` 的 bit5/bit6（`0x7F -> 0x1F`），使机身菜单可选变焦 `ExtFlZoomSel` 从 `0x03FF` 收敛为 `0x00FF`（Auto + 24~105mm），与物理灯头严格一致。 |
| **4** | `ct_fix` | HS `0x0800901C`、`0x08007F62`、`0x08008004` | **8-bit 闪光色温信息联动**：原厂 `Frame0[0x09]=0x00` 停留在旧 4-bit 模式且普通高/低功率填死同值。升级为 `0x01`（8-bit 线性插值模式），同步支持 `v480s`（按 V480 S 标称 `5300K ± 300K` + IGBT 功率斜率保守标定）与 `stock-8bit`（原厂照抄 F60RM 5600K 原值），Multi 模式保持中性 `0x80`。 |
| **5** | `wake_fix` | HS `0x080068C2`、`0x08007EB2`、`0x08005F6E`、`0x08005EA6`、`0x08002BFA` | **相机待机唤醒首张不闪修复（4 处根因）**：<br>· **5A (`0x080068C2`)**：相机待机 >1.275s 后主控置离线态拒闪；唤醒时原厂等待 200ms 且在 `0xD0` 同步变动时误吞 `0xB0` 导致主控永久停留在离线态。改为离线→在线 0ms 立即同步且禁止吞包，同时保留稳态下用户调参不回写冲突。<br>· **5B (`0x08007EB2` + `0x08005F6E`)**：原厂 BF2 唤醒 Phase 1 用静态 TTL/24mm `Frame1` 覆盖实时缓存，导致 M 档首张触发预闪而不闪。改为待机/BF1 持续刷新 `0x200003C0`，Phase 1 直接发回带变更标志 (`sb[0x24]=0x03`) 的实时帧。<br>· **5C (`0x08005EA6..0x08005EB7`)**：BF2 空闲态允许检测 `PA1` 2.0ms 唤醒复位脉冲并按协议拉动 `PA3` 应答（消除 1.275s 内短待机丢握手）。<br>· **5D (`0x08002BFA`)**：移除 STOP 态 `EXTI1` (`PA1`) 需连续 4 次上升沿且会被 RTC 中断清零的门限，保留 STOP 态与下拉保护，首脉冲即刻唤醒。 |
| **6** | `ct_menu` | Main `0x0800BEBC`、`0x0802FF58`、`0x0800C656`、`0x0804D07A`、`0x08044A30`、`0x0804D07E`、`0x0801BD5A`、`0x080193B4` + 尾部代码洞 | **机内「闪光 CT / Flash CT」实时开关**：在 V9.1.2 设置菜单末尾追加独立开关行（中文 `闪光 CT` / 英文 `Flash CT`，字库零豆腐块），点击实时切换金色 **`5300K`**（官方宣称曲线）与青色 **`5600K`**（原厂 F60RM 原值）；通过 `flash[0x4F]` bit 4 随原厂参数页自动断电保存（不干扰原厂 `0.1/0.3` 步进与 V9.1.2 `KEY/AR/No Optical`），经主控→热靴内部 SPI3 `0xD0` 空闲字节 `sp[6]` (`0x20000350[7]`) 约 0.2 秒实时生效。 |

---

## 二、用法

### 1. 通过统一 CLI / Studio 使用（推荐）

```bash
# 默认已开启 sony_oem_fix（含全部 6 层修复与机内「闪光 CT」开关）
python keypatch/keypatch.py patch --device v480s --key 0x1F2B --verify

# 若需关闭 Sony MI 补丁仅保留基础 V9.1.2（输出带 _nosony 后缀）
python keypatch/keypatch.py patch --device v480s --key 0x1F2B --opt sony_oem_fix=false --verify
```

### 2. 独立工具模式（支持自定义色温曲线或对原厂裸包仅打热靴 5 层）

```bash
# 对 V9.1.2 固件打全部 6 层并运行双核 Unicorn 自检
python keypatch/v480s_sony_oem_patch.py \
  --in keypatch/out/V480S_V1.03_key1F2B.bin \
  --verify

# 对官方原厂 V480S_V1.03.bin 仅打热靴 5 层（主控 STM32F4 0 字节改动）
python keypatch/v480s_sony_oem_patch.py \
  --in devices/v480s/firmware/V480S_V1.03.bin \
  --no-ct-menu \
  --verify
```

---

## 三、验证与回滚

- **离线双核仿真**：`v480s.verify()` 与 `v480s_sony_oem_patch.py --verify` 覆盖：
  1. 6 层补丁可逆还原回 V9.1.2 后经 `cm4_v100.verify_spec` 全套校验与原厂 `payload_sha256` 闭环自证；
  2. STM32F0 (ARMv6-M 纯 Thumb-1) 启动 `Frame0..3` Sony 线校验和、B2F `cmd 0x1E`、实时 `0x4F`、`5A/5B/5C/5D` 唤醒路径；
  3. STM32F4 主控 `flash[0x4F]` 全组合持久化、空白 Flash、恢复出厂、中英文菜单切换、点击翻转及 `sp[6] -> 0x20000350[7]` 双核实时切表；
  4. `python keypatch/selftest.py --key 1F2B --test-options` 覆盖所有选项组合。
- **实机验证**：已在 Godox V480 S + Sony A7M5 实机刷写通过（首次开机约 1~2 秒自动刷新内部热靴芯片，期间勿断电）。
- **一键回滚**：通过官方 G3 或 `python -m flasher flash` 刷回官方原版 `V480S_V1.03.bin`，开机后主控会自动将 STM32F0 热靴芯片还原为原厂固件。
