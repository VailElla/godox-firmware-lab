# OpenFlash 全能工作站（Android · v4.3.3）

纯原生 Kotlin Android 旗舰一体化应用（无 WebView / H5 依赖），完整整合 **125 款神牛设备定制固件生成 + G1/G2/G3 USB-C OTG 防变砖直刷 + 手机引闪拍摄悬浮窗 + 五品牌 BLE 常亮灯协同 + 16 步灯光编程 + AI 修图**：

- **全系 125 款神牛设备手机端离线固件生成 + USB-C OTG 一键直刷（`FlashStudioActivity`）**：
  - 内置全系 125 款开源补丁蓝图（零原厂版权字节），自动从神牛官网拉取对应原厂固件并 SHA-256 校验本地缓存（也支持手动导入本地原厂固件）；
  - 支持 16-bit 私有密钥（冲突校验 / 随机生成 / 口令派生）、128-bit AR 独立加密密钥（SPECK-64/128 滚动码 + CC2500 频偏；可随机生成、输入强口令，或点 AR 栏 **「文件派生」** 选择包含短口令的 txt，按文件原始字节 SHA-256 前 128 位自动填入，与 Studio / CLI 同一规则）、多组密钥预设持久化；
  - 毫秒级生成与 PC 端 `OpenFlashStudio.exe` 100% 逐字节一致的定制固件，支持直接导出保存或内存中一键直刷；
  - 完整原生 USB-C OTG 刷机台，覆盖 **G1 (`.fri` Atmel XMEGA DFU)**、**G2 (`.dfu` STM32 ST DfuSe + Bootloader 保护)**、**G3 V2.0 & Legacy (`.bin`/`.zip` USB HID IAP + 实时 `0xA0->0xA1` 握手防降级与严格主干防碰撞)**。
- **X3 / X2T / XProII 全系（共 22 款，Type-C USB OTG 直连引闪）** 与 **X3 Pro 全系 BLE 双向直连**。
- **五品牌原生 BLE 常亮灯中控**：神牛 Godox BLE Mesh、智云 Zhiyun ZYBL、斯丹德 Sidande SIS / Nor_Photo、爱图仕 Amaran Telink BLE SIG Mesh、**影器 INKEE 金乌无连接 BLE 广播 (`0x004E`)**，支持 Group A–F 绑定、HYBRID 快门爆闪同步与 16 步时间轴编程。
- **v4.3.3 同步 PR #52 / #56**：移动端 Python 核心已重新同步全卡口主控单组调节（X3 Pro / V100 / iT30Pro，共 16 款）、All-Shoot 单拍/群拍、HSS 快门与低功率修复、Direct EV TTL 扩展以及 iT32 / X3 Pro 显示修复。

> [!TIP]
> **从神牛密钥工坊（`studio`）一站式下载**：启动 `启动神牛密钥工坊.bat` 后，点击页面右上角 **「手机协同 App · X3 固件」** 即可一键下载最新版 APK（或从 [GitHub Releases](https://github.com/shengmojiaogexing/godox-firmware-lab/releases) 获取 `OpenFlashStudio-Android-v4.3.x.apk`）以及 X3 全系双向固件。

---

## 1. 为 X3 生成并刷入双向 USB HID 协同固件

方式一（推荐）：在 **神牛密钥工坊（`studio`）** 勾选你的 X3 型号（`usb_trigger` 默认启用），直接生成「私有密钥 + 抗重放 + 16 组 + Type-C 双向 USB 协同」合体固件，用神牛官方 **G3** 刷入。

方式二（纯原厂加双向 USB 协同）：在 `studio` 顶栏弹窗直接下载对应型号 `*_usb_trigger.bin`，或命令行执行：

```powershell
tools\python\python.exe keypatch\x3_usb_trigger.py --model all
tools\python\python.exe keypatch\verify_x3_usb_trigger.py
```

---

## 2. 离线编译 APK 与跑通单元测试

需要 **JDK 21** 与 **Android SDK 34**（`compileSdk = 34`）：

```powershell
# Windows 仓库位于中文路径下时，复制到纯英文临时目录再跑 Gradle：
./gradlew testDebugUnitTest assembleDebug
```
