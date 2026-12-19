# G1 驱动随附文件说明

本目录用于让 OpenFlash Studio 在应用内一键安装 G1（V860II 等 `.fri` 设备）所需 USB 驱动。

## `g1_libusb/` — DUF GODOX（libusb-win32）驱动包

- 目标设备：`USB\VID_03EB&PID_2FED`（ATxmega128A1U，G1 升级模式；V860IIC/N/S/F/O 全系 `.fri` 均为此 PID）。
- 组成：`DUF_GODOX.inf`、`DUF_GODOX.cat`、libwdi 生成的 `installer_x64.exe` / `installer_x86.exe`、`amd64/`、`x86/` 驱动文件及 `license/libusb0/installer_license.txt`。
- 来源：由 libwdi（libusb-win32 驱动，LGPL）在 Windows 上生成；驱动二进制与许可文件来自 libwdi 自带的 libusb-win32 1.4.0.0 包。`installer_*.exe` 为 libwdi 生成的独立安装 helper，通过 `installer_x64.exe DUF_GODOX.inf` 安装证书与驱动。
- 用途：OpenFlash Studio 设置页「一键安装 G1 驱动」会以管理员权限（UAC）调用该 helper；支持在设备未连接时预装，插上 V860II 即可直接识别。

## `zadig-2.9.exe` — 其它 G1 型号（如 2FEA）的 WinUSB 兜底

- 来源：https://zadig.akeo.ie/ （https://github.com/pbatard/libwdi/releases/tag/v1.5.1），未修改。
- 许可：GNU GPL v3（Zadig）；libwdi 为 LGPL v3。源码与许可见 https://github.com/pbatard/libwdi 。
- 用途：G1 中还有 16 款 `.fri` 设备使用 `03EB:2FEA`（ATxmega128B1）；它们不在 `DUF_GODOX` 驱动包内。OpenFlash Studio 提供「打开 Zadig」按钮（自动带 `zadig.ini`：List All Devices + WinUSB 默认），选择对应设备安装 WinUSB 后即可在刷机台识别（传输层原生支持 WinUSB 与 libusb0）。

## 安全说明

- 驱动安装需要管理员权限，安装前会由 Windows UAC 明确询问；OpenFlash Studio 只允许安装随包内置的 `DUF_GODOX.inf`，不接受任意驱动路径。
- 若你不愿安装随附驱动，也可自行从神牛官方 G1 升级工具或 Zadig 安装 libusb-win32/WinUSB；应用会按设备实际驱动状态选择 libusb0/WinUSB 后端。
