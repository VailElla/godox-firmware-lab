# iT30Pro S 主控 Gr 滑动选组

仅适用于 Sony 版 iT30Pro S 的 V1.07 原厂输入。此实验选项默认关闭。开启后，主控 Gr 的列表只显示本机 M 和选中的外灯组。上下滑动即可浏览，增删入口始终在列表末尾。

| 滑到最后一行 | 点开选组，勾选 A–F |
| --- | --- |
| ![F 组下方的整行选组按钮](tx-footer.png) | ![A 至 F 为绿色，已选 6 组](tx-select.png) |

两图均由离线模拟器运行固件的 LVGL 绘制流程生成。

## 操作

1. 在 **TX → Gr** 中向上滑到底，点整行 **☰ ±**。也可以转动拨轮移到该行，短按 SET。
2. 点选 A–F、0–9 中的任意组合。绿色表示已选，灰色表示未选，下方彩条用于辨认组别。白框表示拨轮焦点。右侧显示已选组数。
3. 点 **OK** 应用，点 **X** 放弃。新增组会进入视野，初始为 **OFF**。例如只选 A、D、F，就能连续滑过 M、A、D、F 和选组入口。清空外灯组后仍保留 M 和入口。
4. 长按组内数值约 0.6 秒或将拨轮移到该组后长按 SET，按 OFF → TTL → M 循环。最多同时使用 **3 个外灯 TTL 组**，第 4 个请求会转为手动 M。滑出画面的组保持原状态，确认移除才会向该组发送关闭指令。

## 使用边界

- 选组清单随设置保存。A、B、C 沿用已有保存位置。D–F 和数字组的模式与功率只在本次开机期间有效，重启后保留选组并回到 OFF。恢复出厂、读取旧设置或校验失败时回到 A、B、C。
- 列表只替换 TX Gr 的交互，Multi 保留原有操作。选组清单无法隔离同频道、同 ID 下能收到公共触发广播的接收器。拍摄前请先用手动低功率逐组试闪，关闭不使用的接收器。
- 离线检查验证界面、组号、数据帧和设置读写。实机多灯联动、测光、HSS、连拍时序和断电恢复仍需分别验证。刷写前请阅读[风险说明](../../../DISCLAIMER.md)并保留原厂固件。

## 生成和验证

将自行取得的原厂文件放在 [设备说明](../README.md) 指定的位置。在 Studio 中选 iT30Pro S，勾选 **主控 Gr 滑动选组（实验）**。命令行也可从仓库根目录执行以下命令。示例使用项目公开测试值，实际使用时请替换。

```sh
python -m pip install -r requirements.txt
python keypatch/keypatch.py patch --device it30pros --key 0xD798 --opt tx_gr_scroll=true --verify
python devices/it30pros/gr_scroll/verify.py --matrix --screens work/it30pros-gr
```

输出文件名含 `_grscroll`，保留单层 G3 V2 容器。省略该选项或设为 `false` 即使用原有生成路径。验证脚本不访问 USB。省略 `--matrix` 可跳过增强选项和 TX ID 的组合检查，省略 `--screens` 则不写出预览图。

## 实现与复现

- [groups.c](groups.c) 复用原有三张外灯卡片显示滚动窗口。可见行和发射槽分开管理，滚动不会重新分配 TTL 组或触发发射。触摸回调只更新状态，原有发射循环负责发送。
- 80 字节设置记录保持原长度。五个启用标志保留最低位，在原厂加载时会忽略的高位中保存 16 位选组掩码、格式标记和 CRC-8。
- [补丁模块](../../../keypatch/families/it30pros_gr.py) 在生成时校验版本、指令、代码空间和四个共享函数的地址。随仓库提供的 [Python 模块](../../../keypatch/families/it30pros_gr_code.py) 仅包含本目录 C 源码生成的代码和位置表。普通生成无需安装交叉编译器。
- 修改 C 源码时，使用 xPack Arm GNU Toolchain 14.2.1，确保 `arm-none-eabi-gcc`、`arm-none-eabi-nm` 和 `arm-none-eabi-objcopy` 在 PATH 内。运行 `python devices/it30pros/gr_scroll/rebuild.py` 比对生成结果。需要更新模块时加 `--write`，再执行上述验证。重建模块无需原厂文件和密钥。
