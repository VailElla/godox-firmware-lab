# X3 Pro S 能免拆直控影器 GC150 吗？

**本次未实现直控。** Sony 版 X3 Pro S 的增强主控能接收指令，也能把正确的亮度、色温回传给 Mac。两轮实验中，GC150 都没有观察到变化。最值得继续查的是**原装蓝牙模块是否有允许主控指定广播内容的 UART 接口**，以及灯具能否接受该发送端的身份。

> **English summary** · Godox X3 Pro S → INKEE Gold Crow GC150, without opening the trigger. The host returned valid UART events over GATT. The lamp showed no observed response. macOS retained the BLE connection during the delayed test, so standalone operation remains unverified. Includes redacted iOS GCSync samples, offline tests and a mock-tested BG22 prototype. No flashable firmware.

实验目标是拍摄时只带引闪器和灯，尽量只改主控，保留原装蓝牙模块。Mac 用来观察、发送测试请求和读回状态，iPhone 上已配对的 GCSync 用来提供对照。未拆机，未把 X3 Pro S 作为新控制器配入 GC150，未安装本目录的原型。

```text
已配对的 iPhone / GCSync ──► 观察到亮度、色温对应的短 UUID 广播

Mac ── FEC7 写入 ──► 原装 BLE 模块 ◄── USART2 ──► X3 Pro S 主控
Mac ◄─ FEC8 通知 ──┘       │                       B1 → BA
                           └── ? 自定义广播 ──► ? GC150 接受并执行
```

## 先跑一次离线复核

在完整仓库根目录执行。前两条命令不需要固件、蓝牙、网络或第三方 Python 包。建议使用 Python 3.10 以上，保留默认断言。

```sh
python3 -B research/x3pro_gc150/verify.py
python3 -B research/x3pro_gc150/verify_c.py  # 另需支持 C11 的 cc
```

| 想核对什么 | 材料 | 验证到哪里 |
| --- | --- | --- |
| iPhone 滑条与广播字段 | [解析器](ios_gc150.py) · [11 条脱敏样本与测试](verify.py) | 7 条亮度、4 条色温，另遍历色温字段的 256 种输入 |
| 主控实际回了什么 | [实测摘录](observations.json) · [详细实验记录](EXPERIMENTS.md) | 核对请求、应答头、BA 已记录字段与延迟序号差 |
| 原版主控怎样使用 UART | [五版对照](audit.py) · [深度核对](audit_uart_deep.py) · [临时时间轴](delay_plan.py) | 需自备匹配的原版镜像，运行方法见下文 |
| 如果能改模块应用，还差哪些环节 | [C 原型与边界](prototype/README.md) · [桌面测试](verify_c.py) | 模拟 API 记录调用，无射频、无真实复位 |
| 如何对照自己的 GCSync | [可选观察脚本](observe.py) | 只显示识别到的设定值，不连接、不配对、不写入 |

## 研究经过

### 1. 先用已配对的 iPhone 找到对照信号

最开始只找 [仓库已有的 INKEE 编码](../../ble_bridge/protocols/inkee_gc.py)，容易漏掉 iPhone 的表现形式。该编码使用类型 `0xFF` 的厂商数据，含 `0x004E` 和以 `7F 6D 3F 65` 开头的载荷。这轮 iPhone GCSync 操作期间，Mac 收到的是 **9 个 16 位服务 UUID**，前两个是 `004E` 和 `807F`。这两种表示不能直接互换。

拖动实时滑条很难精确停在预设位置。我们改成每次只动一个变量，松手后记录界面最终读数，再回看重复出现的尾部字段。亮度最终为 **5%**，色温先后为 **6500 K、4600 K**。重复回调帮助判断稳定值，不能当成独立实验次数。这些读数来自 App，未用照度计或色温计测量光输出。

### 2. 区分主控升级和蓝牙模块升级

实测主控为 Sony 增强版 V9.1.2-r3，基于原版 V1.11。检查的五版 X3 Pro 官方升级包里均未找到独立的蓝牙应用 GBL。正常模式可见 FEC0 通道和 OTA 入口，设备能进入 AppLoader 并恢复正常服务。没有上传模块镜像或请求擦除。

OTA 入口只证明能进入引导程序。缺少模组原版应用、板级串口定义、应用布局和签名要求，无法判断自制应用能否安装、启动并保留原功能。我们停在版本核对和桌面验证阶段。[详细版本与参考资料](EXPERIMENTS.md#ota)

### 3. 转向只改主控的路线

我们把五版 X3 Pro 放在一起对照，检查 UART 发送函数的调用点、命令选择器、接收回执和串口初始化，再查 XPro II、X2T 共 16 份镜像的相似代码。

五版主控在所查路径都使用 USART2、115200、8N1。直接调用中看到的是固定管理命令和短应答。**尚未定位能把任意广播载荷交给原装模块的调用。** 检查范围限于主控镜像中的已知模式，模块内部程序、未被主控调用的命令和间接跳转仍有未知之处。

### 4. 两轮实机测试

| 测试 | 主控侧证据 | Mac 侧和灯具侧证据 |
| --- | --- | --- |
| 保持连接，A 组 5% 下依次请求 4600 K、6500 K | 两次均收到短 ACK 和 CRC 正确、字段匹配的 BA | 229 次扫描回调中未识别到影器控制广播。灯光和显示值都没变 |
| 主控临时时间轴先等待，再切换相同两档 | 扣除查询后计数符合三步，最终自动停止 | 前 25 秒有 327 次回调，未识别到目标广播。七次系统检查都仍显示连接。观察者反馈无变化，未连续观察全程 |

第二轮原本要排除“模块只在断开时广播”的可能。客户端退出后 macOS 仍保持连接，扫描窗口也短于实际运行时间。因此，**真正断开连接后的行为仍待验证**。扫描回调受系统过滤、合并和上报时机影响，无法替代空口抓包。灯具接受控制器的条件同样没有单独验证。

## 可选复现

### 观察自己的 iPhone

只在有权测试的设备和环境中操作。在单独的 Python 环境安装 `bleak`，允许系统蓝牙访问。运行后用已配对的 GCSync 只改变一个参数，记录松手时读数。停止可按 Ctrl+C。

```sh
python3 -B research/x3pro_gc150/observe.py --seconds 60
```

脚本依赖广播名称和系统上报的 UUID 顺序，不输出地址、名称或原始广播。多台设备的结果可能混在一起，连续相同值会合并。名称缺失、UUID 重排、应用切到后台等都可能使结果为空。

### 复核原版主控和模拟增强引擎

在独立环境准备 `unicorn==2.1.4` 和 `capstone==5.0.7`。按 [官方源清单](../../studio/official_sources.json) 将自行取得的原版文件放到 `devices/<设备目录>/firmware/<expected_filename>`。可用环境变量 `LIGHT_FIRMWARE_ROOT` 指向含此目录结构的其他根目录。脚本按 SHA-256 核对输入，不自动下载、不生成可刷写文件。

```sh
# 仅需 X3 Pro S V1.11。重建测试镜像，在 UART 入口截获输出
python3 -B research/x3pro_gc150/audit_uart_deep.py --sony-only
# 需五版 X3 Pro 原版镜像。检查 7 个选择号和 3 种合成输入
python3 -B research/x3pro_gc150/audit.py
# 再加 XPro II 与 X2T 共 16 份。去掉 --related 可只查五版 X3 Pro
python3 -B research/x3pro_gc150/audit_uart_deep.py --related
```

公开复现使用仓库的 [Sony 补丁](../../keypatch/devices/x3pros.py) 和 [常亮灯引擎](../../keypatch/x3pro_led_prog.py) 在内存中构建测试镜像。它用于比较引擎行为和已记录字段，不要求与实机私人配置逐字节相同。仿真替代了唤醒、外设及射频硬件调用，无法验证真实模块行为。

## 给接手者的三条线索

1. **优先找原装 UART 的正向证据。** 如果有公开的模组协议或同系列官方功能曾改变广播内容，请给出机型、固件版本、调用位置、可变字段和对应的空口变化。这比再找到一个固定命令更有用。
2. **单独验证完全离线的条件。** 在同一环境先确认能看见已配对控制器的对照信号，用独立接收端覆盖时间轴开始前至停止后，并独立确认没有中心设备保持连接。分别记录发包、灯具显示和实际光变化。
3. **区分“发得出”和“灯接受”。** 即使捕获目标格式，也需要核对组号、已授权的控制器身份和兼容版本。欢迎分享脱敏字段、相对时间、失败样本与可复现脚本。请勿公开设备地址、配对资料、密钥、完整私有日志或厂商镜像。

本目录沿用[仓库许可](../../LICENSE)与[项目声明](../../LEGAL.md)。仅提供互操作研究记录和源码，不提供可刷写固件。
