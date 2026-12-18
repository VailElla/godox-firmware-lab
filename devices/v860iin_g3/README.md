# Godox V860II-N (G3 主板，Nikon，V2.0) 固件补丁档案

Godox V860II-N（G3 改版主板，STM32F0 Cortex-M0）2.4 GHz 无线链路使用 TI CC2500 兼容收发芯片，支持 Master TX 主控与 Slave RX 从机双模式；原厂固件将引闪 ID 换算为 16 位硬件同步字（`sync = 50024 / (ID + 1)`）。

本目录对应 **V860N2_V2.0.bin**（80,736 B，sha256 `a77016486670a3c4...`）的私有密钥与 **Master TX + Slave RX 双端三层纵深抗重放**原位补丁规格；实现位于 [`keypatch/devices/v860iin_g3.py`](../../keypatch/devices/v860iin_g3.py)（基于共享引擎 [`keypatch/families/cm0_flash.py`](../../keypatch/families/cm0_flash.py)）。

> ⚠️ 请先阅读仓库根目录 [`DISCLAIMER.md`](../../DISCLAIMER.md)。本仓库不分发任何原厂固件；刷机前请保留同版本原厂 `.bin` 以便随时回滚。
> **🔴 主板版本严格区分**：本模块 **仅适用于 G3 主板（USB HID `0483:572B` / Godox G3 识别，固件为 `.bin`）**；老款 G1 主板（AVR / `.fri` / Godox G1 识别）请使用 [`v860iin`](../v860iin/README.md)，切勿跨代混刷！

## 默认保留机内 KEY 切换

在工坊中选择 **Godox V860II-N (G3)**，使用原厂 V2.0 重新生成，保持「保留原厂设置页和参数表」未勾选。命令行对应 `--opt stock_cfn=false`。原厂文件与已打补丁的文件不能混用。旧版与本次修复版的顶栏均为 V9.1.2，不能仅凭版本号区分。

| 生成选项 | 机内显示 | 无线模式 |
|---|---|---|
| 默认 | V9.1.2，第 3 页 Sv LED 下方增加 KEY | 旋钮切换 OFF / ON / AR |
| 关闭抗重放 | V9.1.2，第 3 页保留 KEY | 旋钮切换 OFF / ON |
| 勾选保留原厂设置页 | Ver 2.0，原厂九项，无 KEY | 固定 AR，关闭抗重放时固定 ON |

OFF 使用原厂公开通信。ON 使用私有密钥，AR 另启用抗重放。主控和从机须匹配频道、ID、密钥及无线模式。默认版沿用参数记录 `+0x37` 保存 KEY，恢复出厂时清为 OFF。固定模式需要重新刷写才能恢复公开通信。

## 修复依据

- [上游 #29 的实机照片](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/29#issuecomment-7828069269)显示首页 APO 行文字重叠。旧版在多页共用的末字符调用 `0x080043AA` 绘制 KEY，仿真还复现了第二页 LIGHT 重叠。现在仅在第三页绘制 Sv LED 标签的 D 时（`0x0800438E`）增加下一行 KEY。
- 旧版把 `0x08005130` 的 `r1 = 8` 改成 9。普通 M 档旋钮在 `0x0800538A` 也会写入这个寄存器，导致功率码从 6 走到 9，跳过原厂的 8。新补丁只在 C.Fn 首项向前回绕时（`0x08005196`）跳到第十项，功率档位保持原厂序列。
- 原厂九项上限表位于 `0x0801665E`。为避免改写相邻字节，扩展版使用独立十项表，仅重定向递减、递增、开机校验三处指针。第三页滚动条沿用第九项的位置。

## 验证与复测

- `python keypatch/verify_stock_cfn.py -v` 覆盖两款 G3 的菜单、固定模式及旋钮。放入匹配的镜像后，Unicorn 逐档对照原厂 M 档双向旋钮处理器，包括两端限位。尼康版共 22 个位置，AD600BM G3 共 25 个。缺少镜像时对应整包测试会标为跳过。
- `python keypatch/selftest.py --test-options` 对已放置原厂文件的机型验证完整构建。请确认 `v860iin_g3` 和 `ad600bm_g3` 两节均未跳过。尼康版前两页的菜单区域与原厂逐字节对比，第三页分别检查 Sv LED 和 KEY 两行随各自设置变化。
- 这些是离线验证。实机复测时先关闭无线和高速同步，核对三页、切换 KEY 并重启。按[神牛 V860IIN 说明书](https://godox.com.cn/static/upload/file/20230621/1687341107562700.pdf)，普通 M 档应从 1/1 经 1/2、1/4 至 1/128，每次 1/3 档。分别检查旋转中、按 SET 后和重启后的显示，另测实际输出及无线主控、从机。
