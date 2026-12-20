# 在本机更新定制固件

可以把[短说明](../AI-HELP.md)交给能操作电脑的 AI。用自己的话说目标即可。

> 帮我更新这台 X3 Pro S 的定制固件。先查以前的记录，保留配对和其他设置。准备好以后，告诉我写哪台设备。我确认后帮我刷进去。

> 我的 AD200 Pro 是一代。标签分不清版本。先查电脑里有没有这台以前正常用过的版本。如果没有，跟我说明两版怎么试、有什么风险。

只想拿文件，可以说「只做一个压缩包，不操作设备」。想知道进度，可以说「把已经做完的事和下一步读给我听」。不需要给 AI 发密码、密钥或配置文件内容。

## 我要做什么

1. 告诉 AI 设备上的完整型号。引闪器还要说最后一个字母，例如 X2T-S 的 S。准备一根能传数据的 USB 线。请熟悉设备的成人负责刷机。
2. 要写入时，只连这一台，按照它的说明进入升级模式。写入中保持接线和供电。不要同时用两个工具操作设备。
3. 等传输结束，按设备说明退出升级模式。检查开机、显示、背光、按键和实际引闪。可以请人协助检查。把正常和异常的地方告诉 AI。

**写错版本可能导致设备无法开机，也可能无法恢复。** 有异常发热、异味或损坏迹象时，停止使用并按设备说明处理，联系维修。不能再进升级模式时，软件无法继续写入。无需为了操作这套工具拆开设备。

## AI 和命令行操作

命令在最新项目源码的根目录运行。Windows 把 `python3` 换成 `py -3`。安装 Python 3.10 或更高版本。首次联网运行 `python3 scripts/ai_studio.py setup --usb` 准备环境。macOS 和 Linux 使用 G1、G2 设备还需要系统安装 libusb，并允许当前账户访问设备。Windows 使用对应的 USB 驱动。

### 1. 查型号和已有记录

```sh
python3 scripts/ai_studio.py find "X2T-S"
python3 scripts/ai_studio.py history
python3 scripts/ai_studio.py options x3pros
```

- `history` 的 `jobs` 是本机更新任务。先确认哪条是同一台设备。只有 `working` 表示用户实测正常。复用时可以保留同款名称，例如 `update "AD200 Pro" --reuse 任务号 --latest`。如果上次确认的是 Ver.A，本次只准备 Ver.A。部分设备没有唯一序列号，工具不能区分两台相同的机器。
- `builds` 是当前项目和桌面版工坊默认目录里的生成记录。用 `saved` 编号选取。生成记录只能说明做过文件。若 `needs_profile` 为 true，清单缺少独立抗重放配置，请用完整的本机配置或原预设。便携版放在别处时，可用 `--profile` 指定本机清单。
- `probe` 在设备进入升级模式后检查 USB 协议和设备能报告的型号。`identify "文件路径"` 按内容检查基础文件。两份文件即使同名也能区分。文件校验不能证明主板版本。

### 2. 生成并检查定制文件

按情况选一条。把引号里的内容、编号和型号换成自己的。只有明确要重新配对时才用 `--new-pair`。

```sh
python3 scripts/ai_studio.py update --reuse 任务号 --latest
python3 scripts/ai_studio.py update x3pros --saved 记录号 --latest
python3 scripts/ai_studio.py update "X3 Pro S" --profile "我的配置.json" --latest --set min_power=8192
python3 scripts/ai_studio.py update x3pros --preset "常用配对" --latest
```

- `--latest` 从更新中心获取并验证签名内容包，使用里面的定制规则。它不会升级电脑或手机应用，也不会更新这个脚本。脚本随源码更新。省略时使用本机已启用的规则或源码自带规则。
- 缺少基础文件时会先检查桌面版工坊的默认缓存，仍缺少时尝试下载并校验。也能用 `--source "文件路径"` 指定本机文件。两版各写一次 `--source`，顺序不限。已装好依赖并备齐文件后，用 `--offline` 代替 `--latest`。
- `--profile` 支持工坊的 `manifest.json`，也支持已有 JSON 配置。配置里的 `key` 是四位十六进制字符串。`ar_secret` 和按设备 ID 分组的 `options` 可选。预设只提供配对资料。要保留上次的定制选项，优先复用成功任务或带选项的配置。
- 可多次用 `--set 选项=值`。先用 `options 设备ID` 核对。例如 X3 Pro S 的实验档用 `min_power=8192`，AD200 Pro 一代用 `unlock_8192=true`。这些是语法示例，正常更新无需开启实验档。
- `prepared` 表示文件准备完毕。记下 `job` 任务号。`zip` 是定制文件，`recovery` 是校验过的基础文件。它们都保存在本机 `work/ai-studio`。固件、配对文件和记录只供自己使用。后续复用需要保留任务和配置。

### 3. 预检、写入和确认

先运行 `python3 scripts/ai_studio.py flash 任务号`。看到 `preview` 后核对目标和接线，此时尚未写入。用户已同意本次写入时，在命令前缀 `python3 scripts/ai_studio.py` 后接返回的 `next`，即 `flash 任务号 --confirm 设备ID`。预检十分钟有效。设备变化或确认失败就重新预检。

写入时可在另一个终端运行 `python3 scripts/ai_studio.py progress 任务号`。看到 `awaiting_check` 时，G1 和 G2 已回读校验，G3 只做了逐块确认。两者都需要开机检查。

- 用户确认功能正常，执行 `python3 scripts/ai_studio.py feedback 任务号 ok`。结果为 `working`，以后可在这台设备上复用。
- 用户确认功能异常，执行 `python3 scripts/ai_studio.py feedback 任务号 abnormal`。看返回的状态决定下一步。
- `writing` 表示仍在写入或进程意外中断。先确认进程是否结束。断线、超时、传输失败都不能证明主板版本不对。

## 同款有两版，查不到时怎么办

有的设备只看标签、文件名或版本号，无法确定哪版能用。能查到这台之前正常使用的版本，就用那版。如果同款、卡口和升级协议都已核对，用户了解风险并同意试版，可以先写其中一版，开机检查后再决定是否换版。

| 设备 | 默认先试 | 同款另一版 |
| --- | --- | --- |
| AD200 Pro 一代 | 标准版 `ad200` | Ver.A `ad200a` |
| X2T-S | 标准版 `x2ts_v1` | Z01 `x2ts` |
| X2T-C | 标准版 `x2tc_v1` | Z01 `x2tc_z01` |
| X2T-N | 标准版 `x2tn` | Z01 `x2tn_z01` |

只在表内同一行的 **G3 Legacy** 设备上试。X2T-C Z02 使用 G3 V2.0，应单独选 `x2tc`。AD200、AD200 Pro II、其他卡口和不同协议不互换。

```sh
python3 scripts/ai_studio.py update "AD200 Pro" --trial --profile "我的配置.json" --latest
python3 scripts/ai_studio.py update "X2T-S Z01" --trial --profile "我的配置.json" --latest
```

第一行先试标准版，第二行先试 Z01。也可以用表里的 ID 指定先试哪一版。两版一起准备，每次只写一版。如果之前已经在别处试过一版，确认传输完整但开机异常，可以直接指定另一版的 ID 做一次普通更新，无需重刷已失败的版本。

1. 第一版正常就结束。若传输完成且实测异常，记下 `abnormal` 后会得到 `alternate_ready`。
2. 这时可以停下，也可以让同一台设备重新进入升级模式，沿用任务号，按第 3 步重新预检、写入另一版并检查。
3. 第二版也异常会进入 `needs_recovery`，不会循环试刷。若发生 `transfer_error`，先查数据线、驱动和连接。

## 需要恢复时

确认写入进程已结束、设备仍能进入升级模式后，用 `python3 scripts/ai_studio.py restore 任务号` 预检。核对显示的版本，用户同意恢复后按 `next` 执行。恢复使用最近一次实际尝试写入的版本对应的基础文件。只准备了第二版但还没写它时，恢复仍针对第一版。

**恢复文件来自项目校验过的基础固件，不包含设备原来的定制设置。** 工具没有读取设备旧固件。`restored` 只表示基础文件传输完成。请重新开机检查。若版本信息冲突、文件校验失败或仍无法正常使用，请保留记录并联系维修。
