# iT32 V1.18 发布基线

工坊 iT32 生成器目前以 [T.hiery (@ggssghatsys-beep) 的主控与 X5 机顶节电版](https://github.com/ggssghatsys-beep/godox-low-power-firmware/releases/tag/it32-v1.18-mounted-idle)（commit `55187af`）为基线。它包括无光控主控调度与拨轮定时中断优化、已挂接 X5 机顶监听降耗与尼康/索尼回电浅睡、无线从属浅睡、USB 充电自动熄屏与防误关机、P1–P8 自定义预设（可分别勾选储存功率、焦距与造型灯）、群拍开关冷启动记忆、远控造型灯手势与待机修复、下拉快捷菜单「联调」（整体/选定组调光及数值页上滑返回记忆）、五卡口群拍、循环拨轮、16 组逐组变焦、24 mm 首格修正、`1/1024`、低功率热靴保护与 Direct EV TTL (`0xE0..0xE5`)。独立 BIN 的 SHA-256 为 `97927a1d7dcffc2397424aa8a5855473ff88023262bd9841a874459215e1d2bb`。

[这一版的完整构建源码和步骤](https://github.com/ggssghatsys-beep/godox-low-power-firmware/tree/55187af/iT32/source/mounted-idle)可从上一公开基线重建相同的 BIN。工坊生成器通过 `keypatch/devices/it32_pr3_delta.py` 应用经过 SHA-256 校验的对应增量，再叠加工坊 KEY、128 位三层抗重放、隐藏光控 OPT 与 7 份 X5 子固件同步字补丁。工坊代码洞分 4 段零引用纯 `0xFF` 主 Flash 区域放置（`0x08093DD0`、`0x0807B950`、`0x0807E7C0`、`0x0808D850`、`0x080871CC` 与回退字库 `0x08092840`），全程零触碰 X5 子固件校验区间。

已离线验证全组合构建，并通过 31/31 Unicorn 仿真验收。

## 本目录的历史源码

本目录下已有的 `build_stable.py` 和模块可重建 [旧的预设调用修复版](https://github.com/ggssghatsys-beep/godox-low-power-firmware/tree/33644894be9f8fa674ebbbe186c3623281296408)，校验值为 `9d4f97d13b800c192f454c015ce9a79692b96384ba0a464fdb7ec8d98f4d6fd8`。当前工坊生成器使用上面的主控与 X5 机顶节电版基线。
