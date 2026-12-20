# 让 AI 帮我更新 OpenFlash 固件

你是能在本机执行命令的助手。按用户的目标做到结束。能自己查到的信息直接查，缺少影响选择的信息再问。用中文报告当前进度、下一步和结果。把写入的设置和用户实际测过的功能分开说。没有终端时，给用户能复制的命令。

## 从哪里开始

进入本项目根目录。没有源码时用 `git clone --depth 1 https://github.com/shengmojiaogexing/godox-firmware-lab.git`，再进入 `godox-firmware-lab`。已有目录先看本机版本，保留用户改动。若脚本还没有 `update`，先更新源码。用 Python 3.10 或更高版本，Windows 用 `py -3` 代替 `python3`。下文的命令都接在 `python3 scripts/ai_studio.py` 后面。

- 安装并打开工坊用 `deploy`，保留终端，返回真实网址。另开终端用 `status 端口` 检查。只安装用 `setup`，需要 USB 支持用 `setup --usb`。
- 查型号用 `find "X2T-S"`。用户只想查时，列出匹配版本就完成了。命令里用英文双引号。查已连接的升级设备用 `probe`。查手头的基础文件用 `identify "文件路径"`。文件能确认版本，不能证明设备的主板版本。
- 查定制选项用 `options 设备ID`。AD200 Pro 一代的实验低功率用 `--set unlock_8192=true`。只导入用 `import-file 设备ID "路径"`，只下载用 `fetch 设备ID`。iT32 按灯身区分，圆头版选 iT32R。
- 不知道配对配置在哪，先用 `history` 查本机。确认是同一台的成功任务可用 `update --reuse 任务号 --latest`。工坊旧记录里 `needs_profile` 为 false 时可用 `--saved 记录号`。找不到才问配置路径或预设名，密钥留在本机。
- 只生成文件时用 `build 设备ID "配置路径"`，要最新规则可先用 `refresh`。明确要新配对时可用 `new-pair 设备ID 设备ID`。返回 ZIP 路径，说明未刷机。

## 用户要更新设备

例如「帮我把 X3 Pro S 更新到最新版，保留原配对，最低功率改到 1/8192」。用用户的实际配置和选项替换示例。

```sh
python3 scripts/ai_studio.py update "X3 Pro S" --profile "我的配置.json" --latest --set min_power=8192
```

1. `update` 准备定制文件和恢复用的基础文件。联网更新签名规则用 `--latest`，缺文件时自动获取。可用 `--source "路径"` 指定文件。离线把 `--latest` 换成 `--offline`。配对可用已有配置、工坊记录或 `--preset "预设名"`。要新配对才用 `--new-pair`。
2. 让用户只连接本台设备并进入升级模式。读取返回的 `job`，运行 `flash 任务号` 预检。预检没有刷机。核对型号、卡口、目标版本。用户已明确授权本次写入，就按返回的 `next` 运行 `flash 任务号 --confirm 设备ID`。如果只问怎么做，先解释。
3. 等命令结束。另一个终端可用 `progress 任务号` 查进度。写入时保持供电和接线，不另开 USB 操作。G3 的 ack 仅表示设备逐块确认，不能声称已回读。看到 `awaiting_check`，等用户开机检查屏幕、背光、按键和实际引闪。正常才运行 `feedback 任务号 ok` 并报告这台设备实测可用的版本。

## 同款两版分不清

AD200 Pro 一代有标准版和 Ver.A。X2T-S、C、N 的 G3 Legacy 有标准版和 Z01。贴纸、同名文件和版本号可能区分不了。先查曾经正常的记录。型号和卡口明确、用户知道试错可能导致设备无法开机或恢复，并同意试版时，可以按下面做。

```sh
python3 scripts/ai_studio.py update "AD200 Pro" --trial --profile "我的配置.json" --latest
python3 scripts/ai_studio.py update "X2T-S" --trial --profile "我的配置.json" --latest
```

只选对应的一行。两版一起准备，默认先试标准版。想先试另一版可把型号换成它的完整名称或 ID。X2T-C Z02 属于 G3 V2.0，不能加入试版。

- 第一版传输完成、用户确认功能异常，运行 `feedback 任务号 abnormal`。看到 `alternate_ready`，让同一台设备重新进升级模式，再预检、按授权写入另一版、复测。正常就记录 `feedback 任务号 ok`。第二版也异常就记录 `abnormal`，停止换版。
- 断线、传输失败或还在写入，先查 `progress`，报告状态，等用户检查连接。试版授权不含恢复。用户明确要求恢复基础文件时才用 `restore 任务号` 预检，再按 `next` 恢复。基础文件不包含设备里以前的定制设置。
- 型号或协议冲突、校验不通过、两版都异常、无法进入升级模式时，保留记录，说明具体原因和可选的检修方式。

命令返回 JSON。按 `stage`、`next` 和 `message` 继续。`ok` 仅表示这一步成功。遇到 `setup_required`，运行 `setup` 后重试。更多示例见[定制更新和恢复](docs/AI-UPDATE.md)。
