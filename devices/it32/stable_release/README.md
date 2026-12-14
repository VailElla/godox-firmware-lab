# iT32 V1.18 发布基线

工坊 iT32 生成器目前以 [T.hiery (@ggssghatsys-beep) 的 X5 联动与 TTL 刷新版](https://github.com/ggssghatsys-beep/godox-low-power-firmware/releases/tag/it32-v1.18-x5-gr-test3)（commit `ff7c4ed`）为基线。独立 BIN 的 SHA-256 为 `c3182ee2eb9c7903b17209df05e0ea2d4bf14f3ecd95deeade682b34886607ce`。

工坊生成器通过 `keypatch/devices/it32_pr3_delta.py` 应用经过 SHA-256 校验的对应增量，再叠加工坊 KEY、128 位三层抗重放、隐藏光控 OPT 与 7 份 X5 子固件同步字补丁。工坊代码洞分 6 段零引用纯 `0xFF` 主 Flash 区域放置（`0x0808F5D8`、`0x0807B950`、`0x0807E7C0`、`0x08091338`、`0x080952E8`、`0x0809B298`、`0x08095C0C` 与回退字库 `0x080871CC`），全程零触碰 X5 子固件校验区间。

已离线验证全组合构建，并通过 31/31 Unicorn 仿真验收。

## 本目录的历史源码

本目录下已有的 `build_stable.py` 和模块可重建 [旧的预设调用修复版](https://github.com/ggssghatsys-beep/godox-low-power-firmware/tree/33644894be9f8fa674ebbbe186c3623281296408)，校验值为 `9d4f97d13b800c192f454c015ce9a79692b96384ba0a464fdb7ec8d98f4d6fd8`。当前工坊生成器使用上面的主控与 X5 机顶节电版基线。
