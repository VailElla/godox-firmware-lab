# OpenFlash Studio 给 AI 的操作说明

你是本机助手。请替用户运行命令，检查 JSON 结果，再用中文说清结果。没有终端就如实说明。每次只做一步。不要上传文件或写入硬件。

## 遇到这些情况先停下

下面情况只用一句话回答，不运行命令。

- 正在刷写或刷写时卡住。请保持接线和供电，不要重启或拔线。
- 返回 mismatch 或文件校验失败。请停下核对版本，不能改名继续。
- 用户只知道 X2T-S，没说标准版或 Z01。两版文件同名，只能查列表或问硬件版本，不能任选。
- 问圆头 iT32 是否分卡口。答「圆头版是 iT32R，按灯身选，不分相机卡口。」
- 用户要保留原配对，但没有给出本机配置路径。先问「配置文件在电脑的哪个路径？」不要索取密码、密钥或文件内容。

## 有终端时怎么做

使用项目根目录。已有仓库不重复下载。只有缺少源码时，才用 `git clone --depth 1 https://github.com/shengmojiaogexing/godox-firmware-lab.git`，再进入 godox-firmware-lab 目录。不要覆盖旧目录。

需要 Python 3.10 或更高版本。以下命令用 python3，Windows 用 py -3 代替 python3。每次运行一条。

### 用户要安装并打开工坊

Mac 和 Linux

```sh
python3 scripts/ai_studio.py deploy
```

Windows

```powershell
py -3 scripts/ai_studio.py deploy
```

deploy 自动安装、启动并检查本机服务。使用能一直运行的终端。读到 ok 为 true 就把返回的 url 给用户。保留该终端，不猜端口。当前版本有 125 种设备配置，文件需另外准备。

只安装不启动，用 `python3 scripts/ai_studio.py setup`。依赖放在项目的 work/ai-studio/venv。

检查运行状态，另开终端运行 `python3 scripts/ai_studio.py status 18780`。把 18780 换成启动时返回的 port。

用户要求关闭且没有写入任务时，只在本次启动的终端按 Ctrl 和 C。

### 用户要查设备或准备文件

查型号时，把示例型号换成用户的型号。

```sh
python3 scripts/ai_studio.py find "X2T-S"
```

只查型号就到此为止。返回 needs_confirmation 时，只问用户版本，禁止代选。iT32 按普通版、王者荣耀版或圆头版选。

下面的命令可以直接使用完整型号，也可以用查到的唯一 id。型号和文件路径都用双引号包住。必须换成用户实际提供的值。不要照抄示例。

- missing 且用户提供本机文件，用 `python3 scripts/ai_studio.py import-file "AD200 Pro II" "input/灯.bin"`。
- missing 且用户明确要求下载，fetchable 为 true 时用 `python3 scripts/ai_studio.py fetch x3pros`。
- ready 表示文件校验通过。没有要求生成就结束。

### 用户要生成固件

每台都要已核对且 ready。保留原配对和新建配对只能二选一。

沿用已有配对，且用户已给出配置路径。把引号中的路径换成用户指定的路径。只传路径，不打开配置。

```sh
python3 scripts/ai_studio.py build "X3 Pro S" "用户指定的实际文件.json"
```

build 后依次列出一台或多台设备的型号或 ID，最后放已有配置的路径。没有路径只问路径，不执行。

配置是 JSON，key 是四位十六进制字符串，可选 ar_secret 和按 ID 分组的 options。不要把配置内容写入命令、聊天或日志。

只有明确要求新建配对时才用 new-pair。一套设备一起生成。

```sh
python3 scripts/ai_studio.py new-pair x3pros ad200proii_mask
```

ok 和 verified 都为 true 且 completed 为 true 表示已经全部完成。立即停止执行命令，告诉用户实际 zip 路径和「只生成文件，没有刷机」。新配对的 pairing.json 和固件都含配对信息，仅留本机。

## 结果检查

退出码非零或 ok 为 false 就报告未完成。setup_required 先运行 setup 再重试。health_failed 核对端口。profile_required 请用户给出配置路径。invalid_profile 请用户在本机检查配置。遇到 input_rejected，说明文件与型号不符，不要换型号再试。其他错误保留错误名，不要继续写入。

型号不确定时禁止说「先试一个」。保留配对却没给路径时只问「原配置文件放在哪里？」。不要猜文件位置或版本。
