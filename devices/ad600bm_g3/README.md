# Godox AD600BM (G3 主板，V1.3) 固件补丁档案

Godox AD600BM（2021 年后 G3 新主板，STM32F0 Cortex-M0）2.4 GHz 无线链路使用 TI CC2500 兼容收发芯片，原厂固件将引闪 ID 换算为 16 位硬件同步字（`sync = 50024 / (ID + 1)`）。

本目录对应 **AD600BM_V1.3.bin**（53,100 B，sha256 `f7c3927c439a1723...`）的私有密钥与三层纵深抗重放原位补丁规格；实现位于 [`keypatch/devices/ad600bm_g3.py`](../../keypatch/devices/ad600bm_g3.py)（基于共享引擎 [`keypatch/families/cm0_flash.py`](../../keypatch/families/cm0_flash.py)）。

> ⚠️ 请先阅读仓库根目录 [`DISCLAIMER.md`](../../DISCLAIMER.md)。本仓库不分发任何原厂固件；刷机前请保留同版本原厂 `.bin` 以便随时回滚。
> **🔴 主板版本严格区分**：本模块 **仅适用于 G3 主板（USB HID `0483:572B` / Godox G3 识别，固件为 `.bin`）**；老款 G1 主板（AVR / `.fri` / Godox G1 识别）请使用 [`ad600m`](../ad600m/README.md)，切勿跨代混刷！
> **兼容选项**。本机默认仍使用下文的扩展菜单。如出现设置页或功率异常，可勾选「保留原厂设置页和参数表」或传入 `--opt stock_cfn=true`。此时机内仍显示 Ver 1.3，没有 KEY 菜单。开启抗重放固定为 AR，关闭固定为普通私有 ON。恢复公开通信需重新刷写。该选项经过模拟测试，尚无此型号同症状的实机证据。
>
> **旋钮修复**。旧补丁把 `0x08004860` 的共享常量从 10 改为 11，导致 `0x080049E8` 写入错误的 M 档功率码，并影响 `0x08004B86` 的计时下限。现仅在菜单专用分支 `0x080048BA` 从首项回绕到 KEY。V1.3 原厂镜像的 25 个功率位置已在 Unicorn 中双向逐档对照，实机输出待测。

> **扩展菜单离线验证状态**：静态逐字节校验 + 原厂 diff 边界校验 + Unicorn Cortex-M0 机器码实测（默认抗重放版 **21/21 PASS**，纯密钥版 **15/15 PASS**，含 C.Fn Page 3 LCD 帧缓冲仿真验证）。

---

## 1. 固件 / 硬件速查

| 项目 | 值 |
|---|---|
| 固件文件 | `AD600BM_V1.3.bin`，53,100 B，sha256 `f7c3927c439a17238a560b593dfff70f91ca80ef919a913de77a6f06e01ab5d7` |
| 镜像基址 | `0x08003000`（app 区间 `0x08003000–0x0800FF6B`） |
| MCU 架构 | ARM Cortex-M0 / Thumb-1（STM32F0，G3 Legacy HID 刷写） |
| C.Fn 设置区 | `settings` 基址 `0x20000778`（原厂 `0..10` 共 11 项；新增第 12 项 `KEY` = `settings[11]` @ `0x20000783`；`ID` = `settings[9]` @ `0x20000781`） |
| 射频同步字 | `SYNC_FN = 0x0800C324`（56 B）；`__aeabi_uidiv = 0x080030F4`、`CC2500_WriteReg = 0x0800DAAA`、`WriteStrobe = 0x0800DB6C`、`delay_us = 0x0800D838` |
| 输出命名 | `AD600BM_V1.3_key{key:04X}.bin`（原位同长度 53,100 B，支持本软件内置 G3 刷机台直刷） |

---

## 2. 独立 C.Fn 第 12 项 `KEY`（零占用原厂功能）

原厂 C.Fn 菜单共 11 项（`0..10`，Page 3 仅含 `ID` 与 `RESET`，第 3 行留空）。本补丁将 C.Fn 菜单无缝扩展至 12 项（`0..11`），在 Page 3 第 3 行新增独立 **`KEY`** 菜单项，**100% 完整保留原厂 `LIGHT` 背光、`BEEP`、`DELAY`、`SLAVE`、`LCD`、`ID`、`RESET` 全部 11 项功能**：

| C.Fn `KEY` 值 | 硬件同步字（CC2500 SYNC1/0） | 通信行为 |
|---|---|---|
| **`OFF` (`0`)** | `50024 / (ID + 1)` | 原厂公开模式与 4B 明文空口帧，完全兼容任意原厂引闪器 |
| **`ON` (`1`)** | `KEY ^ (ID & 0x7F)` | 私有密钥模式，保留 CH + ID (01..99) 双维隔离，防止现场陌生引闪器串闪 |
| **`AR` (`2`，默认开启)** | `KEY ^ (ID & 0x7F)` + 12B SPECK 帧 | 三层纵深抗重放：12B SPECK-64/128 滚动码 + 32-bit MAC + `W=4096` 滑动窗 + 4 机位槽 + KeeLoq 双帧重同步 + CC2500 硬件白化 + 8B 前导 + 密钥频偏 + 封堵 `0x1A` / `PKTLEN=1` 盲闪 |

### 持久化与复位机制

- **独立掉电保存**：原位改造 `Flash_Pack @ 0x08004716`（12 B）与 `Flash_Unpack @ 0x0800DF26`（8 B），将 `settings[11]` 保存至原厂参数记录未用字节 `[+0x29]`；开机校验循环自动校验 `0..11`。
- **出厂复位同步清零**：`Factory Reset @ 0x08004C68` 同步清零 `settings[11]`（`KEY = OFF`）。
- **版本标识**：C.Fn 顶栏版本号由 `Ver 1.3` 原位更新为 `V9.1.2`。

---

## 3. 离线验证结果

| 模式 | 验证项 | 结果 |
|---|---:|---|
| 默认（`anti_replay=true`） | 21 项（静态字节 + diff 边界 + Unicorn SYNC/C.Fn/ID/Flash Pack-Unpack/Factory Reset/12 项环绕/Page 3 LCD 帧缓冲 + 12B SPECK 抗重放全链路与盲闪封堵） | **21/21 PASS** |
| 纯密钥（`anti_replay=false`） | 15 项（静态 + diff + Unicorn SYNC/C.Fn/Flash/Reset/LCD 渲染） | **15/15 PASS** |
