# X3 Pro 单组同屏调节

在 Studio 选择对应机型，勾选 **单组同屏调节（实验）**，或在命令行加入 `--opt group_controls=true`。五个版本均默认关闭。下图以 S 版为例。

| 卡口 | S | C | N | F | O |
| --- | --- | --- | --- | --- | --- |
| 设备 ID | `x3pros` | `x3pro` | `x3pron` | `x3prof` | `x3proo` |
| 输入版本 | V1.11 | V1.22 | V1.14 | V1.08 | V1.08 |

C 版设备 ID 是 `x3pro`。各版本保留自己的模式限制，例如 N 版仅 A–C 组可切换 M / TTL。闪光灯的造型灯色温和滑条修复默认开启，无需启用单组同屏调节。独立常亮灯管理默认关闭。启用后才加载独立灯具的闪光色温、联动和编程增强，覆盖支持的所有品牌。

进入任意一个组，屏幕上方仍显示状态、功率和组开关。下方参照 V100S 主控的单组布局，直接显示焦距、造型灯和色温。点按、横滑和转动拨轮都留在这一页。

| B 组，自动变焦，造型灯关闭 | 切换到 50 mm，亮度 40%，色温 5300 K |
| --- | --- |
| ![自动变焦与关闭的造型灯](screens/group.png) | ![焦距、亮度和色温同时可见](screens/adjust.png) |

## 操作

| 区域 | 点按 | 横滑与微调 |
| --- | --- | --- |
| M / TTL | 切换当前组支持的模式 | 保留原有的模式限制与组开关 |
| ZOOM | 在自动和手动之间切换 | 横滑或点加减选择自动、24、28、35、50、70、80、105、135、200 mm |
| LED | 开关当前组造型灯。M 档长按切换 PROP 跟随与独立亮度 | 横滑或点加减设为独立亮度，范围 10%–100%。点按每次 1%，长按每次 5% |
| CCT | 轻点数值保持当前色温 | 横滑调色温。点加减每次 100 K，长按每次 500 K |
| FLASH | 构建含独立常亮灯管理且机内开启 LED 闪光功能时显示 | 单独调整闪光色温，不改变造型灯色温 |

- 横滑从数值区域开始。手指经过别的行或按键时继续调原来的参数。向上或向下滑动仍能换组。拨轮按下进入编辑，再按一次结束。
- 在本次页面会话中，各组分别记住上次手动焦距。自动期间镜头上报的新焦距不会覆盖这个记忆。没有手动记录时优先采用已有的有效焦距。
- 总造型灯关闭时，轻点 **打开总造型灯** 恢复总开关，各组沿用各自的开关状态。总开关打开、当前组造型灯关闭时，可以先调 CCT，再点 LED 点亮。关闭整个组会禁用下方控件。
- 色温档位跟随固件配置。扩展范围为 1800–10000 K，常规范围为 2800–6000 K。接收端支持的范围因设备而异。
- 四位数功率分母与 `1/` 对齐。功率、步进、组列表和无线编码沿用现有逻辑。

| 总造型灯关闭 | 独立 LED 闪光已启用 |
| --- | --- |
| ![在本页打开总造型灯](screens/master.png) | ![FLASH 和 CCT 各有一行](screens/flash.png) |

上述画面来自固件仿真的 480 × 640 LCD 帧。组别、频道、电量等初始数据由测试设定。实机触摸手感、显示时序和无线响应仍需在设备上复测。

## 构建与复核

在仓库根目录运行。准备项目 Python 依赖、Pillow、Unicorn、Capstone 和该卡口的原版镜像。以下用 C 版和公开测试参数演示离线验证。切换机型时，两条命令的 `--device` 使用同一设备 ID。

```sh
python keypatch/keypatch.py patch --device x3pro --key D798 --opt min_power=8192 --opt group_controls=true --verify --out work/x3-group
python devices/x3pros/group_controls/verify.py --device x3pro --matrix --screens work/x3-group/screens
```

- [安装与校验](../../../keypatch/families/x3pros_group.py) 按[各版本布局](../../../keypatch/families/x3pro_layout.py)在基础构建完成后检查 8 个入口的原始字节和代码空间。模块位于 `0x081E0000` 起的空白区，上限为 `0x081E8000`，保留后面的 TTL 模块和热靴镜像。校验时逐字节核对模块和入口，再还原基础镜像交给既有校验器。关闭选项时与基础构建逐字节一致。
- [界面源码](controls.c) 复用两个滑动容器和现有字体，独占 `0x20183000` 起的 256 字节运行区。触摸通过现有 Presenter 写入，拨轮沿用现有组数据模型，不新增持久化字段。
- [仿真器](board.py) 运行固件的 TouchGFX 页面、手势、拨轮和 LCD 绘制。硬件寄存器与 DMA2D 线段操作在本地模拟。[测试](verify.py) 覆盖 16 个组、两种布局、菜单返回、局部刷新、四位功率显示、无线命令队列及不同构建选项。只校验模块可运行 `python devices/x3pros/group_controls/verify.py --device x3pro --static`。
- `python keypatch/verify_x3pro_cct.py` 覆盖原有调温页面。准备 AD200 Pro II 镜像后，可用 `python keypatch/verify_ad200proii_cct.py` 核对各版本的造型灯色温指令和接收端处理。
- 日常构建使用[预编译模块](../../../keypatch/families/x3pros_group_code.py)。修改 C 文件后，使用 Arm GNU Toolchain 14.2.1，将 `arm-none-eabi-gcc`、`arm-none-eabi-objcopy` 和 `arm-none-eabi-nm` 加入 PATH。以下命令生成模块并重新编译比对，无需设备镜像或配对参数。

```sh
python devices/x3pros/group_controls/rebuild.py --write
python devices/x3pros/group_controls/rebuild.py
```
