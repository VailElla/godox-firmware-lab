# 机型目录与设置

每个固件版本使用登记 ID 和输入文件 SHA-256。外观名称用于检索，同款不同板型各自生成。Studio、Android 和命令行读取相同的类别、选项说明、功率映射和菜单条件。机内能力与构建开关分别登记。

## 逐台预览

在 Studio 或 Android 选择设备，调整最低或最高功率。预览列出每台设备的结果。取消即保持所有设置。只改下限时，机位编号、上限、配对、灯光、协议和界面均保持原值。选项不能直接换算成实测光量。

| 预览 | 例子 | 结果 |
| --- | --- | --- |
| 精确匹配 | X2T-S 选择 1/256 | 使用对应枚举值 |
| 范围包含 | 只有 1/1024 扩展的设备选择 1/512 | 说明开放到 1/1024，范围内含请求档 |
| 无对应项 | X3 Pro 选择 1/256 作为下限 | 保持当前下限 |
| 原生范围 | 普通 X3 与 X2T 同时选择原生下限 | 分别映射到 1/512 和 1/256 |

命令行只读预览无需镜像或配对文件。用可重复的 `--opt` 指定已有设置。输出包含修改前后值、实际改变的字段以及机内入口的构建条件。

```sh
python keypatch/keypatch.py preview --device x2ts --opt tx_id=2 --minimum 256
python keypatch/keypatch.py preview --device x3pros --maximum stock
```

## 验证与回退

先运行 `python keypatch/verify_feature_contract.py -v`，再用 `python scripts/check_feature_builds.py <镜像根目录>` 比较 Studio、命令行和独立打包后的 Android Python 引擎。镜像根目录下应有与仓库相同的 `devices/` 结构。脚本在临时目录使用公开测试样例，核对登记摘要、解析后的选项、输出名称、长度和字节，不访问 USB。

手机端先运行 `python scripts/sync_android_python.py`。在 `android_trigger/` 下运行 `gradle testDebugUnitTest assembleDebug`，可用 `-PbuildPython=/path/to/python3.12` 指定解释器。界面改动随应用交付，仅更新机型内容包无法替换现有客户端的操作逻辑。回退时使用匹配版本的应用和内容包。

机内入口按目标和已启用的依赖判断。iT32、iT32R 的双列菜单独立设置发射和接收，WZ 单列。混用未修改的灯时核对频道、无线 ID、组别、KEY OFF 及抗重放关闭，并选用标准原版协议。
