# OpenFlash 手机刷机台（Android USB-C OTG · G1 / G2 / G3 三代合一）

纯原生 Kotlin Android 刷机应用，支持直接用安卓手机通过 **USB-C OTG 数据线** 给神牛全系闪光灯与引闪器刷写官方或定制固件（无需电脑、免驱动）。

## 支持协议与格式

| 世代 | 协议与 USB VID:PID | 支持固件格式 | 防变砖保护 |
| --- | --- | --- | --- |
| **G3 V2.0 / Legacy** | USB HID IAP (`0x0483:0x572B` / `0x10C4:0x82CD`) | `.bin`（V2.0 容器与裸镜像）、`.zip` | 开刷前实时 `0xA0 -> 0xA1` 握手复核、严格主干匹配阻断子串碰撞、拒绝 V2.0 降级、45–82s 动态擦除超时 |
| **G2** | STM32 ST DfuSe v1.1a (`0x0483:0xDF11`) | `.dfu`、`.zip` | 反转 IEEE CRC32 校验、自动读取 `@Internal Flash` 扇区表并阻断只读 Bootloader 误擦、支持回读 Verify |
| **G1** | Atmel XMEGA DFU (`0x03EB:0x2FEA` / `0x2FED`) | `.fri`、`.zip` | ROL8 解混淆 + MD5 + Intel HEX 校验、PID 芯片架构匹配 (`atxmega128b1` vs `128a1u`)、支持回读 Verify |

## 使用步骤

1. 在手机「设置」中确认 **OTG 反向供电** 已开启（OPPO / vivo / 小米等部分机型需手动开启 OTG）。
2. 将闪光灯/引闪器按对应机型要求**关机并拆下电池**（部分内置电池机型如 X3 / X3 Pro / iT30Pro 直接关机接入），用 **支持数据传输的 USB-C OTG 线** 连接手机。
3. 打开 **OpenFlash 刷机台**，在弹窗中允许 USB 访问权限，确认已识别设备（G3 V2.0 会直接显示硬件上报型号）。
4. 点击 **选择固件文件**，导入 `.bin` / `.dfu` / `.fri` 或 `.zip` 固件包；确认防变砖校验通过后点击 **开始刷入固件**（刷写期间屏幕常亮并持 WakeLock，切勿拔线）。

## 本地编译 APK 与运行单元测试

需要 **JDK 17/21**、**Android SDK 34**（`D:\android_sdk`）与 **Gradle 8.9**：

```powershell
# Windows 仓库位于中文路径时，复制到纯英文临时目录编译：
gradle testDebugUnitTest assembleDebug
```
