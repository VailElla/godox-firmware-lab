<div class="md" lang="zh-CN">

# 用 OpenFlash Studio 查型号和更新设备

OpenFlash Studio 也叫工坊。它可以帮你查闪光灯和引闪器的型号，还能为它们制作固件。

**固件**是设备里控制它工作的程序。把新程序写进设备，叫作**刷机**。

**只想查型号或看更新？不用接线，也不用刷机。** 刷错固件可能损坏设备。小朋友请和熟悉设备的大人一起看，刷机交给大人操作。

- [我想查自己的设备](#find-device)
- [我想看这次修了什么](#whats-new)
- [我想更新电脑或手机上的工坊](#update-app)
- [我想把修复用到灯或引闪器上](#before-flashing)
- [我遇到了问题](#get-help)
- [我想让 AI 帮我安装或使用工坊](#ask-ai)
- [我想查以前的更新日志](#changelog)

## <a id="find-device" name="find-device" style="scroll-margin-top:12rem"></a>怎么查自己的设备

**闪光灯**负责发光。**引闪器**负责告诉灯什么时候闪。有些闪光灯也能指挥别的灯。

1. 找到设备上的完整型号。保留末尾的字母和数字。
2. 在工坊里选择「设备清单」。没有安装工坊也可以[查看支持的设备](#devices)。
3. 搜索型号。用电脑浏览器查本页，可以同时按 Ctrl 和 F。Mac 上同时按 Command 和 F。
4. 核对所有字母、数字和版本。型号或卡口拿不准时先核对。只有同款的主板版本分不清时，见[同款两版的说明](docs/AI-UPDATE.md)。

比如，设备上写着「X3 Pro S」，中间的 Pro 和末尾的 S 都要对得上。S 表示卡口，也就是和相机连接的版本。

**找不到带卡口字母的 iT32？** 先分清 iT32 普通版、iT32 王者荣耀版和圆头的 iT32R。它们按灯身版本选。配套的 X5 热靴负责连接相机，相关程序已包含在对应的灯身固件里。不要把这三种灯的文件互换。

## <a id="whats-new" name="whats-new" style="scroll-margin-top:12rem"></a>这次修了什么

**AI 可以帮你更新定制固件。** 在最新源码中，AI 能查本机记录，保留配对，生成文件，经你同意后写进设备。你检查设备能不能正常使用，再告诉 AI 结果。[看怎么说](#ask-ai)

2026 年 12 月 20 日更新了**固件内容包**。它是工坊用来制作固件的一组规则。

- **XPro II 的 S 版和 F 版**开启 USB 引闪后，进入菜单时不会再跳错页。
- **X2T、XPro 和 XPro II** 的 STEP 菜单能显示完整的最低功率。比如支持 1/8192 的 X2T，能看全 8192 这四个数字。
- **AD1200 Pro** 的部分版本打开高速同步后，刷新画面不会再把选好的低功率改回 1/64。
- **iT32R** 的「引闪 KEY」现在写明开和关。以前选的值会保留。
- **V480 和 V1 mid** 修复了退出设置再进入时可能卡住的问题。
- **安卓手机**现在可以用已下载的文件为 XPro 的 C、N、S、F、O 版和 X1T 的 F、O 版生成固件。

其他机型的显示修复和测试结果见[本次更新日志](#changelog)。

## <a id="update-app" name="update-app" style="scroll-margin-top:12rem"></a>怎么更新工坊

**更新工坊不会改动灯和引闪器。** 如果你只想更新应用里的制作规则，完成下面的步骤就可以了。正在刷机时，请等刷写结束再更新或重启。

### Windows 电脑

第一次用，可以[下载 Windows 安装包](https://github.com/shengmojiaogexing/godox-firmware-lab/releases/download/v9.1.2-r7/OpenFlashStudio-Setup-9.1.2-r7-build2.exe)。还在用 r6 的电脑，请先手动安装一次 r7。

1. 打开 OpenFlash Studio。
2. 选择「更新」。
3. 查看「固件内容包」。如果已经提示安装完成，直接看第 5 步。如果显示「已是最新」，可以结束。
4. 如果显示「安装内容包」，选择它并等待安装。
5. 提示「内容包已安装」后，选择「立即重启应用」。
6. 重新打开「更新」，确认「固件内容包」显示「已是最新」。

### 安卓手机

还没安装应用，可以[下载安卓安装包](https://github.com/shengmojiaogexing/godox-firmware-lab/releases/download/v9.1.2-r7/OpenFlashStudio-Android-v4.4.0.apk)。

1. 联网后打开 OpenFlash Studio。应用会自动检查更新。
2. 如果收到「重启 App 后生效」的提示，请完全退出应用。
3. 重新打开应用。上次生成失败的，可以用原来的设置再生成一次。

## <a id="before-flashing" name="before-flashing" style="scroll-margin-top:12rem"></a>怎么让设备用上修复

**已经刷进设备的固件不会自己变。** 想让灯或引闪器的菜单发生变化，需要用更新后的工坊重新生成对应的固件，再把它写入设备。以前导出的文件也不会自动更新。

### 动手前先检查

1. 确认设备属于你。先阅读[刷机风险说明](DISCLAIMER.md)。
2. 确认官方升级工具能识别这台设备。
3. 保存一份与设备版本相同的官方固件，供出错时恢复。
4. 记下频道、无线 ID、组别、亮度和原来的配对设置。不要把配对密钥发给别人。
5. [核对型号、卡口和硬件版本](#find-device)。比如 X2T-S 标准版和 X2T-S Z01 需要不同的文件。

**分不清同款的两版怎么办？** AD200 Pro 一代和 X2T-S、X2T-C、X2T-N 的部分版本，单看标签或文件名可能分不清。先查这台设备用过的版本。仍无法确定时，可以了解[同款两版的试用和恢复步骤](docs/AI-UPDATE.md)。试错有无法开机或恢复的风险。只在同款、同卡口、同为 G3 Legacy 且你同意时试。X2T-C Z02 使用另一种协议，不参加试版。

如果还有一项没确认，先不要刷机。准备好后，请按[制作固件和写入设备的步骤](#make-firmware)操作。

**特别注意 AD600BM 和 V860II-N。** 同一个型号有两代主板。官方工具识别为 G1 时，用 G1 的 `.fri` 文件。识别为 G3 时，用 G3 的 `.bin` 文件。无法确定就停下，不要挨个试。

**刷写时不要拔线、断电或重启。** 即使页面暂时失去连接，也请先等工坊重新显示任务进度。

## <a id="get-help" name="get-help" style="scroll-margin-top:12rem"></a>遇到问题怎么办

- **提示「检查失败」**。先确认能上网，再选择「重试」。
- **提示型号或文件不匹配**。停止操作，重新核对设备和文件。不要改文件名来尝试刷入。
- **更新后菜单还是老样子**。先检查是否只更新了工坊。设备还需要用新规则制作的固件。
- **按试闪键能亮，按快门却不亮**。试闪键和相机快门走的步骤不同。先看[高速同步和功率排查](#hss-help)。
- **刷完后黑屏、按键无反应或异常发热**。停止使用，不要反复开机。请让熟悉这台设备的成人按说明安全断电，联系维修人员。

还没解决时，可以查[常见问题](#faq)，也可以[提交问题](https://github.com/shengmojiaogexing/godox-firmware-lab/issues)。用文字写清楚就可以。下面是一个例子。

> 我用的是 X3 Pro S 和 AD200 Pro II。普通速度拍照时灯会亮。打开高速同步后，按相机快门灯不亮，按试闪键灯会亮。

请补充版本号和出现问题时的设置。如果方便，可以附上遮住个人信息和密钥的照片或视频。

## <a id="ask-ai" name="ask-ai" style="scroll-margin-top:12rem"></a>怎么让 AI 帮我安装和使用工坊

能在你电脑上运行命令的 AI，可以帮你安装、打开工坊、制作文件，或在你同意后更新设备。只能聊天的 AI 可以解释步骤。

1. 打开[给 AI 的操作说明](AI-HELP.md)。也可以用[方便复制的纯文字版](https://raw.githubusercontent.com/shengmojiaogexing/godox-firmware-lab/main/AI-HELP.md)。
2. 把这份短说明发给 AI。它读不了链接时，复制里面的文字就可以。
3. 用自己的话告诉它要做什么。可以打字，也可以用语音。下面每次选一个例子就行。

**想打开工坊**

> 帮我把工坊装在这台电脑上。打开以后，请检查网页能不能用，把网址给我。不要操作我的灯。

**只想查设备**

> 设备上写着 X2T-S。帮我查查有哪几种。先别下载，也别刷机。

**只想做一个文件**

> 我想用原来的配对设置给 X3 Pro S 做一个文件。先帮我核对型号和文件。需要路径就问我。做好后告诉我文件放在哪里，不要写进设备。

**想更新设备上的定制固件**

> 帮我更新这台 X3 Pro S 的定制固件。保留原来的配对和设置。准备好后告诉我选了哪台，等我确认再写入。

> 我这台 AD200 Pro 一代看不出版本。先查以前的记录。没有记录就讲讲试版风险。第一版写完等我开机检查，确认异常后再换另一版。

AI 会先准备文件，再检查连接。写入完成后，请检查屏幕、背光、按键和实际引闪。可以请人协助。告诉 AI 哪些正常、哪些有问题，它会记下结果。只想拿文件时就说「只做文件，不刷机」。

[查看完整步骤和恢复方式](docs/AI-UPDATE.md)。如果 AI 提示缺少配置，只告诉它本机文件在哪里或预设叫什么。**不要发送密码、密钥、配对文件或私人照片。** 如果它让你跳过校验、试别的型号，先停下并核对[刷机前的检查](#before-flashing)。

## <a id="terms" name="terms" style="scroll-margin-top:12rem"></a>菜单上的词是什么意思

- **M 是手动调光。** 你自己选亮度。比如 1/32 比 1/16 更暗。
- **TTL 是自动调光。** 相机根据测光结果调节亮度。使用精准线性 TTL 时，引闪器和接收的灯都要支持。只支持手动调光的灯仍用 M 档。
- **HSS 是高速同步。** 当快门速度比普通闪光同步速度更快时，用它来配合快门。相机当前的快门模式也要允许闪光。
- **ONE 是单拍，ALL 是群拍。** 两个人轮流用同一套灯时，可以各自选群拍。每次拍照前，当前的引闪器会重新发出自己的亮度设置。群拍不会让相机自动连拍。
- **KEY 是配对开关。** 使用私有配对时，灯和引闪器要用同一把密钥。ON 表示开，OFF 表示关。支持 AR 的设备还可以阻止旧的引闪信号被重复使用。

[查每款设备的群拍开关](docs/SHOOT.md) · [查其他屏幕符号](#indicators) · [查看完整目录](#contents)

## <a id="precautions" name="precautions" style="scroll-margin-top:12rem"></a>刷机风险和使用范围

这是个人维护的非官方、非商业开源项目，与 Godox 及文中提及的其他品牌没有隶属或授权关系。项目不提供或分发厂商固件。请只在自己合法拥有的设备上做研究。禁止跨卡口改装倒卖、商业代刷或付费分发。

**刷机可能造成设备永久损坏，失去保修。** 选错版本、使用实验性低功率或超出额定功率的档位，都可能损坏灯管、开关元件或主板。请勿把实验档当作日常设置。尤其要注意 1/4096、1/8192 和 1.3/1 等档位。

刷写和使用的风险由使用者承担。作者和贡献者不承担由此造成的设备损坏、拍摄损失或其他直接、间接后果。操作前请读完[完整风险说明](DISCLAIMER.md)。

## <a id="support" name="support" style="scroll-margin-top:12rem"></a>项目维护和问题反馈

本说明以[项目发布版](https://github.com/shengmojiaogexing/godox-firmware-lab/releases/tag/v9.1.2-r7)为准。分支源码和旧版的菜单可能不同。AI 操作脚本随项目源码提供。

Godox Firmware Lab 本次检查了 125 种设备配置。同一型号的不同卡口和主板版本会分开计算。各机型能用的功能不同，请查[设备功能清单](docs/设备清单.md)。

在厂商发布新版固件之前，项目以修复问题为主，暂不增加新功能。维护者利用业余时间免费维护，无法提供一对一操作教学。请先查阅使用说明和[项目百科](https://github.com/shengmojiaogexing/godox-firmware-lab/wiki)。发现程序故障，请按[反馈示例](#get-help)提交。

## <a id="make-firmware" name="make-firmware" style="scroll-margin-top:12rem"></a>制作固件和写入设备是两步

下面以 Windows 电脑为例。请先做完[刷机前的检查](#before-flashing)。只想准备文件，完成第一步就可以停下。

### 第一步，在电脑上制作文件

1. 先不连接设备。打开工坊里的「固件定制」。
2. 在「选择设备」中搜索完整型号。
3. 只勾选与手中设备完全一致的那一项。如果提示缺少文件，选择「拉取官方固件」，等待校验通过。
4. 选择「下一步」。
5. 如果已经配好一套灯，沿用之前的「私有密钥」和配对设置。第一次使用时，请让一起工作的灯和引闪器使用同一把密钥。
6. 核对要使用的功能。不确定时不要开启实验档。
7. 选择「生成固件」。这一步只会制作文件。
8. 保存生成的单个文件。请把它和备份的官方文件分开放。

没有生成文件或者校验失败，就停在这里。不要下载相似型号的文件来代替。

### 第二步，把文件写入一台设备

1. 打开「G1-G3 刷机」。这是工坊中写入文件的页面。
2. 确认「仅 V2.0 硬件直认自动开刷」没有勾选。
3. 选择「本地文件」。
4. 选择「点击或拖入」区域，打开刚才保存的单个文件。可以直接选择文件，无需拖动。
5. 按设备说明进入升级模式。
6. 用能传输数据的 USB 线连接设备的升级口。一次只接一台。
7. 对照手中的设备，再次核对型号、卡口、硬件版本和文件。若只显示 G1、G2 或 G3，这些代号无法单独确定型号。
8. 确认各项相符后，选择「核对并刷入」开头的按钮。按页面提示完成确认。
9. 等到提示「刷写完成」，再按设备说明断开连接。

**如果中途失去连接**，先保持接线，等工坊重新查询进度。看到「刷写失败」时，记下完整提示。不要按已写入的字节数自行续刷。

需要恢复时，请查[恢复步骤和各型号注意事项](keypatch/README.md)。使用手机请查[安卓使用说明](android_trigger/README.md)。使用 Mac 请查[macOS 使用说明](docs/MACOS.md)。

### 已经熟悉工坊，想直接写入

「免导出 · 一键直刷」会在内存中制作固件并准备写入设备。多台设备可加入「自动队列」。开启自动开刷前，请先确认每一台的配置。

只有能准确报告唯一型号的 G3 V2.0 设备可以自动开刷。G1、G2 和较早的 G3 设备仍需手动核对。任务失败或取消后，工坊会暂停自动连刷。

> **知识产权权利人 / Rights Holders**
> 本项目为**个人、非官方、非商业**的互操作研究项目，与 Godox **无任何隶属或授权关系**。
> 若您认为本项目侵犯了您的权益，请见 **[LEGAL.md](LEGAL.md)**，或通过 [GitHub Issues](https://github.com/shengmojiaogexing/godox-firmware-lab/issues) / `54169606+shengmojiaogexing@users.noreply.github.com` 联络。
> 我们承诺在 **72 小时内**配合删除或修改，**无需律师函或正式法律文书**。
> If you believe this project infringes your rights, please open a [GitHub Issue](https://github.com/shengmojiaogexing/godox-firmware-lab/issues) or reach out via [LEGAL.md](LEGAL.md) —
> we will remove or modify the content within **72 hours**, no formal legal notice required.

## <a id="community" name="community" style="scroll-margin-top:12rem"></a>社区友情链接和免费工具

<table>
  <tr>
    <td align="center" width="120">
      <a href="https://scrm.s9vc.cn" target="_blank" rel="noopener noreferrer">
        <img alt="绘星所-免费二摄工具箱" src="docs/images/sponsor_huixingsuo.jpg" width="92" style="border-radius:10px;">
      </a>
    </td>
    <td>
      <a href="https://scrm.s9vc.cn" target="_blank" rel="noopener noreferrer"><b>绘星所 - 免费二摄工具箱</b></a><br>
      个人主页托管 · 一键生成接单图 · 面向二次元摄影师的免费实用工具箱<br>
      🔗 访问地址：<a href="https://scrm.s9vc.cn" target="_blank" rel="noopener noreferrer">https://scrm.s9vc.cn</a>
    </td>
  </tr>
</table>

## <a id="contents" name="contents" style="scroll-margin-top:12rem"></a>完整目录

### 使用工坊

- [查自己的型号和卡口](#find-device)
- [本次更新内容](#whats-new)
- [更新电脑或手机上的工坊](#update-app)
- [刷机前要检查什么](#before-flashing)
- [制作固件和写入设备](#make-firmware)
- [出错时怎么办](#get-help)
- [请 AI 安装和使用工坊](#ask-ai)
- [常用词的意思](#terms)
- [刷机风险和使用范围](#precautions)
- [维护和反馈](#support)
- [更新日志](#changelog)
- [支持的设备](#devices)
- [设备屏幕上的图标和文字](#indicators)
- [常见问题](#faq)
- [工坊界面示例](#screens)

### 详细功能、开发和项目资料

- [主要功能](#features)
- [设备之间怎样通信](#background)
- [功能与版本对照](#comparison)
- [工作原理和抗重放机制](#protocol)
- [从源码启动工坊及其他安装方式](#install)
- [命令行用法](#cli)
- [项目文件说明](#layout)
- [研究资料](#research)
- [如何添加新设备](#add-device)
- [开发者测试方法](#tests)
- [社区友情链接和免费工具](#community)
- [交流群](#discussion)
- [参与项目](#contribute)
- [许可与致谢](#credits)
- [法律声明和权利人联系办法](#legal)

## <a id="features" name="features" style="scroll-margin-top:12rem"></a>主要功能

1. **📱 手机 Type-C OTG 直连引闪专业闪光灯（X3 / X2T / XProII 全系 22 款）**：支持手机通过 **Type-C OTG 数据线直连 X3（6 款）、X2T（10 款）或 XProII（6 款）引闪器**（统一 `VID 0x0483 / PID 0x572B` 片上 USB 2.0 FS HID 协议栈，**亚毫秒级无感低延迟触发**），配合悬浮窗 / 联动手机原生相机快门即可直接引闪全系闪光灯，并实时调节 `A–F / 0–9` 功率、开关造型灯与切换 CH/ID（X3 更支持 EP1 IN 机身旋钮/快门双向反向联动常亮灯）；关机仍 100% 保留官方 G3 固件升级。
2. **🎛️ 全系列打通 `A–F + 0–9` 16 分组**：全系 125 款闪光灯与引闪器统一对齐 AD200 Pro II 线协议（`0..9 / A..F / ALL`），让多代新老灯具在复杂多组布光中无缝互通。
3. **⚡ 全系列扩展 `1/1024 – 1.1/1` 全功率段（主力引闪器与外拍灯支持 `1/8192` 与 `1.3/1` 自选）**：向下支持大光圈近距补光所需的 `1/512`、`1/1024` 超微功率，**X3 / X3 Pro / X2T / XProII 全系 27 款主力引闪器 + AD100 Pro / AD200 Pro / VerA / AD200 Pro II（普通 M 与 M HSS 实验档） / AD200 一代** 更支持自选下探至 **`1/2048`、`1/4096`、`1/8192`**；向上采用 **途径 A（不改动高压电容充电目标电压、绝不跳过 `1/1`）** 提供 `1.1/1` 默认满放档，上述主力机型还支持自选高风险 **`1.3/1` 娱乐超频档**（仅作个人娱乐测试，严禁高频连闪，烧机自负）。
4. **🛡️ 防扫频爆闪**：独立新增 `KEY` 菜单支持 16 位私有同步字（`KEY ^ ID`，保留 CH + ID 00–99 双维度隔离）+ 密钥派生合法 ISM 频点偏移 + CC2500 硬件白化，让遍历原版 100 个同步字的扫频爆闪干扰器彻底“变瞎”，远离漫展/活动现场乱闪。
5. **🔐 防重放爆闪（支持独立 128-bit AR 密钥）**：内置独立 **`AR`（抗重放）** 开关，采用 **`12B SPECK-64/128` 滚动码 + 32-bit MAC**（支持 Studio / CLI 配置独立 128-bit AR 安全密钥抗离线穷举；支持随机 128-bit、强口令 PBKDF2，以及把短口令写入 txt 后按「文件原始字节 SHA-256 前 128 位」自动派生并填入 AR 密钥，Studio / Android / CLI 同一规则）并封堵原版 `0x1A` 1 字节盲闪旁路——**同一条无线信号第二次出现立即作废并触发 `ATK` 攻击告警**，彻底阻断录制重放爆闪攻击。
6. **🧱 硬反制市面恶意引闪器（无法复制本固件信号）**：针对市面流行的低成本 ESP32-S3（`esp-sdr`）等恶意抓包/复制引闪器做了精准物理层反制——开启 `AR` 后空口帧长提升至 **`640–768µs`**，直接击穿 ESP32-S3 片上 IQ 发射缓冲硬上限（`403.2µs`），配合硬件白化与频偏，**让恶意引闪器从硬件层面装不下、录不全、无法复制本固件发出的信号**。
7. **💡 X3 Pro / Studio / 手机端统控智云 / Godox / 斯丹德 / 爱图仕 Amaran / 影器 INKEE 五品牌常亮灯 + 开启闪光模式**：X3 Pro 全 5 卡口内置常亮灯编程与多品牌 BLE 联控引擎，打通 **智云（Zhiyun）、Godox、斯丹德（Sidande）、爱图仕 / Amaran（Sidus Link Telink BLE SIG Mesh，支持 Pano 60c / 120c / 150c / T2c / Ace 等，原生 2300–10000K / G-M / HSI 全彩，支持从本机 Amaran Desktop `amaran.db` 一键读取 Mesh 密钥）、影器 / INKEE（Gold Crow 金乌无连接 BLE 广播 `0x004E`，覆盖 GC30 / GC60 / GC150 / GCA12 / GCA20U / GCA30C / CC700，支持开机 10 秒配对、开关、0–150% 超频亮度、2700–6500K、HSI、FX 与 Turbo）** 五大品牌常亮灯，还可**一键开启常亮灯闪光模式（HYBRID 闪光同步：平时自动压至 0% 不晃眼省电，按下快门瞬间恢复目标亮度同步曝光，拍完即归 0%）**！
   - **GC150 实测边界** · [X3 Pro S 免拆直控实验与复现文件](research/x3pro_gc150/README.md)记录了主控回传、iPhone 广播和两轮实灯测试。原装机内蓝牙直接控灯尚未验证成功。
8. **🔌 G1 / G2 / G3 三代合一免导出自动直刷（告别三套官方升级软件）**：自研兼容 G1（`.fri` ATxmega DFU）、G2（`.dfu` ST DfuSe）与 G3（Legacy / V2.0 USB HID）的全协议刷机引擎，支持统一设定密钥、抗重放、`TX_ID` 与**最低/最高功率自选**，加入待刷队列后插线自动识别对应设备并在内存中直接刷写（同代多机严格防误刷拦截，支持一键恢复原版；提供 Windows `.exe` 与 macOS `.app`/`.dmg` 一键打包脚本）。
9. **🎯 全系 98 发射端 / 83 接收端精准线性 TTL 协议引擎（Direct EV TTL · `0xE0..0xE5`）**：基于各主流卡口热靴测光物理规律重写精准线性 TTL 计算与无线发射/接收管线，覆盖 **98 个发射端（38 款专用引闪器 + 60 款可作主控的灯）与 83 个接收端（75 款 TTL 灯 + 8 款接收器；60 款灯兼收发）**——采用 32-bit 有符号饱和运算彻底消除负 FEC `+3 EV` 下溢爆闪、8-bit 回绕黑片、高 ISO 强制归零与 HSS 预闪超界等原版固件测光缺陷，并支持 `1/1–1/8192` 全段线性 TCM。**X3（6 款）/ X3 Pro（5 款）引闪器**在机内设置页提供「标准原版协议 / 精准线性协议」掉电持久热切换：精准线性模式空口发 `0xE0..0xE5` 给已刷配套灯端固件的灯具；**未改机/未刷精准灯端固件的老灯（如 V860II 等）请切回「标准原版协议」**。机顶灯主控/部分接收端同时发/收修复版 `0xB9` 与 `0xE0..0xE5`，实现原版从灯与改机从灯双兼容；V480 / V100 / V1mid 与机顶灯**没有独立的 TTL 协议热切换菜单**，由工坊生成选项 `native_ttl`（默认开启）决定。**98 个主控**均支持机内单拍（ONE）/ 群拍（ALL）切换，完整入口与复测步骤见 [`docs/SHOOT.md`](docs/SHOOT.md)。
10. **🚀 主力引闪器全能力大满贯（`1/8192–1.3/1` + 机内多槽位预设 + `A–F & 0–9` 16 分组 + Type-C 手机直连）**：**X3（6 款）、X3 Pro（5 款）、X2T（10 款）、XProII（6 款）** 全部齐平支持 **`1/8192–1.3/1`** 宽功率调节（上下限完全自选）、**机内多槽位掉电原子预设**（X3/X3 Pro 8 槽 P1–P8 快捷入口、X2T 独立 2 KB Flash 页 5 槽 SAVE/LOAD、XProII 原生 5 槽 PRE SETTING 加固防回滚）以及完整的 **`A–F + 0–9` 16 分组**；同时 **X3（6 款）、X2T（10 款）、XProII（6 款）共 22 款引闪器全线支持 Type-C OTG 线直连手机引闪与实时调参**（零外接硬件、片上全速 USB HID 协议栈、零文件长度变化；注：一代 `.dfu` XPro 与 AVR X1T 受 64 KB/14 KB 芯片 Flash 物理空间限制，保留 `1/1024–1.1/1` + 16 组 + 精准线性 TTL）。**PR #52 新增**：**98 个主控**支持机内 **All-Shoot 单拍（ONE）/ 群拍（ALL）** 切换，**X3 Pro / V100 / iT30Pro 共 16 款**支持全卡口主控单组调节（默认关闭），并修复 HSS 快门/低功率与 X3 Pro 显示问题；详见 [`docs/SHOOT.md`](docs/SHOOT.md)。

---

## <a id="background" name="background" style="scroll-margin-top:12rem"></a>设备之间怎样通信

Godox 闪光灯与引闪器之间通过 TI CC2500 兼容芯片在 2.4 GHz 频段通信。原版固件会把「无线 ID」换算成一个 16 位硬件同步字，且空口载荷为 4 字节静态明文（无加密、无计数器、无认证）：

```text
原版公式：sync = 50024 / (ID + 1)        # ID = 0..99，全人类共享这 100 个公开值
```

这带来了两个实战痛点：
1. **漫展 / 活动现场极易串闪误触**：任何一台同信道同 ID 的原版引闪器都能触发你的灯；
2. **极易被廉价 SDR 录制重放**：即便改了静态私有同步字，攻击者只需用 50 元左右的 ESP32-S3（`esp-sdr`）或 HackRF 录制你按一次快门的原始 RF 波形，就能无限次重放闪光。

本项目（**V9.1.2-r7**）在**不改动任何硬件**的前提下，通过纯软件原位固件补丁，为全系 **125 款设备** 同时提供**两级安全防护**与**全套拍摄互操作增强**：

```text
KEY = OFF  →  50024 / (ID + 1)                           # 随时一键切回原版，与未刷机设备无缝混用
KEY = ON   →  KEY ^ (ID & 0x7F)                          # 私有同步字，保留 CH + ID(00–99) 双维度隔离，防正常原版误触
KEY = AR   →  KEY ^ ID + 12B SPECK-64/128 滚动码 + MAC    # 三层纵深抗重放：同一信号第二次出现立即作废并报 ATK，
              + 硬件白化 + 密钥频偏 + >403.2us 空口长度     # 同时从物理层直接击穿 ESP32-S3 发射缓冲上限
```

---

## <a id="comparison" name="comparison" style="scroll-margin-top:12rem"></a>功能与版本对照

| 维度 | 核心能力 | 相比原版 / 旧版改版的优势 |
|---|---|---|
| 📱 **125 款全系互通** | 覆盖 **79 款闪光灯 + 46 款引闪器/接收器**（含 **AD600BM G3 / V860II-N G3 / AD100 Pro II V1.07 / iT32R**，横跨 ARM Cortex-M0/M4、ST DfuSe `.dfu`、G3 V2.0 容器、ATxmega AVR `.fri`） | 从 14 款跃升至全系 125 款，跨代新老灯具与引闪器用同一把密钥无缝互联 |
| 📲 **手机 Type-C 直连引闪** | **X3（6 款）+ X2T（10 款）+ XProII（6 款）共 22 款**内置统一 Type-C USB 2.0 FS HID 引擎（`0x0483:0x572B`），手机 OTG 直连悬浮窗/系统相机即可亚毫秒引闪 | 无需外接桥接盒，开机插线即可实时引闪、调 `A–F/0–9` 功率、控造型灯与切 CH/ID，关机 100% 保留官方 G3 刷机 |
| 🎯 **精准线性 TTL（Direct EV TTL）** | 覆盖 98 个发射端与 83 个接收端（60 款灯兼收发），32-bit 饱和防下溢/上溢 + `0xE0..0xE5` 线性协议（`8 units/EV`）；机顶灯主控/接收端同时支持修复版 `0xB9` | 根治负 FEC `+3 EV` 爆闪、高 ISO 归零与 HSS 越界等测光缺陷；已改机灯用线性帧、未改机灯切回「标准原版协议」或机顶灯 `0xB9` 兼容取电，支持 `1/1–1/8192` 线性 TCM |
| 🎬 **All-Shoot 群拍 + 全卡口主控单组调节** | **98 个主控**支持机内单拍（ONE）/ 群拍（ALL）切换；X3 Pro / V100 / iT30Pro 共 **16 款**支持主控单组调节（默认关闭），新增 **53 个**机内菜单入口 | 两位摄影师共用一套灯时可各自保留 A–F/0–9 组参数，切回本机重新下发；入口、分组范围与复测见 [`docs/SHOOT.md`](docs/SHOOT.md) |
| 🔄 **安装版 / 自动更新 / 更新中心** | Windows Inno Setup 按用户安装（无需管理员）；EXE / APK 启动自动检查更新公告、下载并验签固件内容包（免重打 EXE/APK）；Core 更新可下载安装并重启 | 服务器 `studio.zero-ai.cloud/openflash` 提供管理员/更新者后台、公告、内容包与 Core 发布、回滚、审计及 GitHub main 自动同步；详见 [`docs/UPDATE_CENTER.md`](https://github.com/shengmojiaogexing/godox-firmware-lab/blob/main/docs/UPDATE_CENTER.md) |
| 📖 **使用说明自动更新** | EXE 顶栏新增「使用说明」入口（`/readme`）：打开即自动从更新中心拉取 GitHub `main` 最新 `README.md` 并渲染，带目录、来源 commit/更新时间、刷新与离线内置回退 | 文档更新无需重装 EXE；README 中的相对图片/链接自动改写为 GitHub 地址；详见 [`docs/UPDATE_CENTER.md`](https://github.com/shengmojiaogexing/godox-firmware-lab/blob/main/docs/UPDATE_CENTER.md) |
| 🔌 **G1 驱动一键安装（V860II 兼容）** | 刷机台新增 G1 驱动面板：V860II 等 `03EB:2FED` 设备可一键安装随包 libusb-win32 驱动（UAC，可离线预装）；2FEA 等其它 G1 型号内置 Zadig 兜底；扫描支持 libusb0 符号链接/WinUSB 接口兜底 | 解决 V860II G1 刷机需手动用 Zadig/官方工具装驱动、驱动不识别的问题；驱动来源与许可见 [`flasher/drivers/README.md`](https://github.com/shengmojiaogexing/godox-firmware-lab/blob/main/flasher/drivers/README.md) |
| **KEY 配对菜单** | 不同设备提供的选项不同。部分型号复用已有设置。 | iT32R 的「引闪 KEY」只有开和关。请查[各机型的菜单和限制](docs/设备清单.md)。 |
| 🛡️ **三层纵深抗重放（AR）** | `SPECK-64/128` 12B 滚动码 + 32-bit MAC + 封堵 `0x1A` 盲闪 + `WHITE_DATA=1` + 密钥频偏 + `W=4096` / KeeLoq 双帧重同步 + 4 机位 `TX_ID (0..3)` + `ATK` 告警 | 不仅防陌生人误触，更抵御 SDR 录制重放；`640–768µs` 空口帧长直接突破 ESP32-S3 片上 `403.2µs` IQ 缓冲硬上限 |
| 🎛️ **16 分组全系互通** | 全系支持 `A–F` + `0–9` 共 16 分组 | 统一对齐 AD200 Pro II 线协议（`0..9=0x00..0x09`、`A..F=0x0A..0x0F`、`ALL=0x50`），多灯复杂布光彻底打通 |
| ⚡ **1/1024 .. 1/1 .. 1.1/1（可选 1/8192 & 1.3/1）** | 支持 `1/512`、`1/1024` 超微功率（10 款主力实验支持至 `1/8192`），以及 `1.1/1` 满放档与可选高风险 `1.3/1` 娱乐超频档；M 高速同步沿用所选的功率范围 | 采用**途径 A（不改动高压电容目标电压）**，严格单调阶梯绝不跳过 `1/1`，彩屏/触屏动态缩字防溢屏；`1.3/1` 明确标注娱乐自负；低功率实验档在硬件下限附近可能无差别或不稳定 |
| ⏱️ **HSS 快门与低功率修复（PR #52）** | X3 Pro / AD200 Pro II 的 Direct EV + HSS 保留 B3 同步标志并发送完整 `D5 19` 快门；B6 仅在协议要求时预装快速触发；M HSS 的显示回写、拨轮、拖动、接收与计时器查表修正 | 修复 HSS 下只发 `D5`、灯端等待完整快门指令的问题；M HSS 沿用所选功率范围（AD200 Pro II 默认可选 1/1024、实验可选 1/8192；iT30 Pro 手动调节可拖过 1/16）；档位仅表示控制指令，未经实灯测光标定 |
| 🚫 **独立关闭光控（NO-OPT）** | 热靴机顶闪专属 C.Fn `NO-OPT / 关闭光控` 开关 | 模式切换一键跳过/隐藏 S1/S2 光敏与光学主从，防止现场他人闪光误触发 |
| 🔤 **术语与版本现代化** | 全系点阵/彩屏 `MASTER → TX`、`SLAVE → RX`，统一显示版本号 `V9.1.2`（段码 `9.1`） | 界面直观现代，刷入后开机/菜单一眼确认改版状态 |
| 💡 **智云 / Godox / 斯丹德 / 爱图仕 Amaran / 影器 INKEE 五品牌常亮灯联控 + 闪光模式** | X3 Pro / Studio / Android 统控五品牌常亮灯（含 **Amaran Pano 60c** Telink BLE SIG Mesh 2300–10000K / G-M / HSI & `amaran.db` 密钥一键导入，以及 **INKEE 金乌 GC30–GC150 / GCA / CC700** 无连接 BLE 广播）与 HYBRID 闪光同步；AD Pro II / V100 等支持造型灯闪光模式 | 一台 X3 Pro 或电脑/手机同时控闪光灯与**智云 / Godox / 斯丹德 / 爱图仕 Amaran / 影器 INKEE** 常亮灯，开启闪光模式后空闲自动压至 0% 不晃眼省电、快门瞬间恢复目标亮度同步曝光 |
| 🖥️ **Aurora 极光版四工作区一体化中控** | 集成 **「固件定制」「G1-G3 刷机」「协同中控」「设备清单」** 四大工作区，支持统一配置最低/最高功率、USB 自动侦测与免导出内存连刷；提供独立打包的 `OpenFlashStudio.exe` / macOS `.app` | 告别安装官方 G1/G2/G3 三套升级软件及手动导出文件，125 款设备秒级响应，跨代协议防误刷拦截 + 同代多机确认防变砖 |
| **离线检查** | 使用 Unicorn 2.1.4 模拟设备程序，检查跳转、菜单、文件大小和校验值。有些测试需要对应设备的官方文件。 | 本轮备齐文件后，125 种配置和 925 组选项均通过严格检查。模拟结果还需实机验证。 |

### 增强固件与官方固件对照

| 功能维度 | 官方固件 | 本项目 V9.1.2 增强固件 |
|---|---|---|
| **无线隔离与防串闪** | 仅 `ID 00–99`（全球共用 100 个公开同步字），漫展/多机位易串闪 | 独立 `KEY` 菜单支持自定义 16 位私有密钥（`KEY ^ ID` 双维隔离）+ 频偏 + 硬件白化，一键切 `OFF` 随时兼容原版 |
| **防录制重放爆闪** | 4B 静态明文无加密，易被低成本 ESP32-S3 / SDR 录制重放 | 独立 `AR` 开关：`12B SPECK-64/128` 滚动码 + 32-bit MAC + 封堵 `0x1A` 盲闪，空口 `640–768µs` 硬反制 ESP32-S3 抓包重放 |
| **最低 / 最高功率与机内预设** | 多数仅 `1/128` 或 `1/256` 起步，最高 `1/1`；X3 / X2T 无机内分组预设 | 刷机自选最低（原版 / `1/512` / `1/1024` / 主力引闪器与外拍灯实验 `1/8192`）与最高（`1/1` / `1.1/1` / `1.3/1`）；X3 / X3 Pro / X2T / XProII 全面支持多槽位掉电预设 |
| **多灯分组协议** | 新老代际分组数不统一，混用受限 | 全系 125 款统一对齐 AD200 Pro II 线协议，打通 `A–F + 0–9` 共 **16 分组** |
| **TTL 测光与无线协议** | 原版多卡口存在负 FEC 下溢爆闪、8-bit 回绕黑片、高 ISO 归零及阶梯非线性误差 | **98 个发射端 / 83 个接收端**升级 **Direct EV TTL（`0xE0..0xE5`；机顶灯主控/接收端另兼容修复版 `0xB9`）**，32-bit 饱和防爆闪/黑片；引闪器精准模式需配套灯端固件，未改机灯切回标准原版协议即可；支持 All-Shoot 单拍/群拍与 HSS 功率修复 |
| **手机直连专业闪光灯** | 无原生 USB 直连触发方案 | **X3 / X2T / XProII 全系 22 款**内置 Type-C USB HID 亚毫秒触发（X3 Pro 等亦支持 BLE），手机原相机/悬浮窗直闪全系闪光灯 |
| **跨品牌常亮灯与造型灯** | 仅单品牌基础控制，造型灯无同步闪光 | X3 Pro 统控**Godox / 智云 / 斯丹德 / 爱图仕 Amaran / 影器 INKEE** 五品牌常亮灯 + 16 步编程；支持常亮灯/造型灯 **HYBRID 闪光同步模式**（空闲 0%，快门瞬亮） |
| **机顶闪防光敏误触 & UI** | 切换模式需反复经过 S1/S2 光控；老款称 `MASTER/SLAVE` | 热靴闪专属独立 **屏蔽光控（NO-OPT）**；全系术语统一现代化为 `TX / RX`，版本显示 `V9.1.2` |
| **刷机升级方式** | 需按代际分别安装官方 G1 / G2 / G3 三套软件并手动选包 | 自研 **G1 / G2 / G3 三代合一免导出直刷台**，统一配好密钥与功率后插线自动识别连刷，支持一键恢复原版 |

---

## <a id="screens" name="screens" style="scroll-margin-top:12rem"></a>工坊界面示例

<div align="center">
  <img alt="Aurora Godox Studio — G1-G3 统一免导出刷机台" src="docs/images/studio_flasher.png" width="880">
  <br>
  <sub>Aurora 极光版 · G1-G3 统一免导出刷机台：顶部统一配置密钥、最低/最高功率与特性开关，左卡 USB 自动识别与防误刷确认，右卡待刷队列实时透视各机型生效档位</sub>
</div>

<br>

| 125 款固件定制与筛选 | 密钥设定与设备增强开关 | 手机直闪与五品牌协同中控 |
|---|---|---|
| <img alt="125 款设备固件定制" src="docs/images/studio_ui.png" width="280"> | <img alt="密钥与增强选项" src="docs/images/studio_key_step.png" width="280"> | <img alt="五品牌协同中控" src="docs/images/studio_synergy.png" width="280"> |

> 没有原版固件也能先体验界面：<http://127.0.0.1:18780/?mock=1>（内置示例数据，不生成真实文件）

---

## <a id="protocol" name="protocol" style="scroll-margin-top:12rem"></a>工作原理和抗重放机制

### 1. 原位补丁与离线验证管线

```text
┌─────────────┐      ┌──────────────┐      ┌──────────────┐      ┌─────────────┐
│  原版固件    │ ───▶ │  keypatch    │ ───▶ │  Unicorn     │ ───▶ │  打补丁固件  │
│  .bin/.dfu  │      │  原位代码洞   │      │  2.1.4 仿真  │      │  等长可直刷  │
│  /.fri      │      │  + 容器重签   │      │  + 叶BL审计   │      │  V9.1.2     │
└─────────────┘      └──────────────┘      └──────────────┘      └─────────────┘
                            │                      │                     │
                     独立 KEY/AR 菜单       执行真实 ARM/AVR        官方 G3 / DFU
                     16组 + 功率 + 抗重放    校验每项功能 PASS       工具直接刷写
```

每台设备在 `keypatch/devices/<id>.py` 中实现统一接口：
- `apply(data, key, options=...) -> (patched, patch_log)` —— 原位打补丁，**不改变文件长度**，自动处理 G3 V2.0 容器 MD5、ST DfuSe CRC32 与 G1 `.fri` Intel HEX 封装；
- `verify(patched, key, options=...) -> [(ok, msg), ...]` —— 静态字节 + Unicorn 机器码逐项断言。

### 2. 三层纵深抗重放（AR 模式）帧结构

```text
原版 4B 明文帧 (384 us @ 250kbps):
  [ 4x0xAA | SYNC(2B) | P0 P1 P2 P3 ]

V9.1.2 AR 安全 12B 帧 (640~768 us > 403.2 us ESP32-S3 IQ 缓冲硬上限):
  [ 4~8B 前导 | KEY^ID(2B) | C0 C1 C2 C3 | CTR(24-bit) | META/TX_ID(8-bit) | TAG(32-bit MAC) ]
                              └─ SPECK-64/128 加密 ─┘   └─ 单调防重放 ─┘   └─ 覆盖 CH/ID/CTR 认证 ─┘
                              + CC2500 硬件白化 (PKTCTRL0.WHITE_DATA=1) + 密钥派生 ISM 频偏
```

| 机内模式 | 同步字 | 射频与安全机制 | 适用场景 |
|---|---|---|---|
| **`OFF`** | `50024 / (ID + 1)` | 原版 4B 帧与原版频点 | 与未刷机的原版设备混用 |
| **`ON`** | `KEY ^ (ID & 0x7F)` | 私有同步字 + CH/ID 双维度隔离（X3/X3 Pro 支持双发兼容） | 漫展/棚拍日常防陌生引闪器误触 |
| **`AR`** | `KEY ^ (ID & 0x7F)` | 12B SPECK-64/128 滚动码 + 32-bit MAC + 硬件白化 + 密钥频偏 + 封堵 `0x1A` 盲闪 + 纯单发 | 高安全对抗场景，彻底拦截 ESP32-S3 / HackRF 录制重放 |

> 极小代码洞（14 KB Flash）的 G1 老芯片接收器（如 `x1r*_g1`）在 AR 模式下启用第二层物理抗重放（`WHITE_DATA=1` + 8 字节前导 `> 403.2µs` + 密钥频偏），依然可直接阻断裸 ESP32-S3 重放。

---

## <a id="devices" name="devices" style="scroll-margin-top:12rem"></a>支持的设备

工坊列出 125 种设备配置，其中有 79 种闪光灯、38 种引闪器、8 种接收器。同一设备的不同卡口或主板可能用不同文件。可以搜索型号，在工坊的「设备清单」中核对。

[查闪光灯](#flashes) · [查引闪器和接收器](#triggers) · [返回型号核对步骤](#find-device)

### <a id="flashes" name="flashes" style="scroll-margin-top:12rem"></a>闪光灯

| 类别 | 系列 | 具体型号与卡口 | 数量 | 说明 |
|---|---|---|:---:|---|
| **热靴机顶闪** | **V100 系列** | `V100 C`、`V100 N`、`V100 S`、`V100 F`、`V100 O` | 5 | 融合 **T.hiery** RC9 五卡口增强基线（`T.hiery 开发`）· 全卡口主控单组调节（`tx_gr_scroll`，默认关闭）+ All-Shoot |
| **热靴机顶闪** | **V480 系列** | `V480 C`、`V480 N`、`V480 S`、`V480 F`、`V480 O` | 5 | V480-S 含 Sony MI 6 层原版协议与 5300K/5600K 色温开关 |
| **热靴机顶闪** | **V1 Pro 系列** | `V1Pro-C`、`V1Pro-N`、`V1Pro-S`、`V1Pro-F`、`V1Pro-O` | 5 | 支持 |
| **热靴机顶闪** | **V1 系列** | `V1C`、`V1N`、`V1S`、`V1F`、`V1O`、`V1P` | 6 | 支持 |
| **热靴机顶闪** | **V1mid / LuxMaster** | `V1mid N`、`Lux Master` | 2 | 支持（V1mid 官网目前仅发布 Nikon 版固件） |
| **热靴机顶闪** | **iT30Pro / iT32 / iT32R** | `iT30Pro C/N/S/F/O/L`（6 款）、`iT32`（普通版）、`iT32 王者荣耀版`、`iT32R`（圆头版） | 9 | `iT32` 与 `iT32R` 融合 **T.hiery** 最新基线（`T.hiery 开发`）· iT30Pro 全卡口主控单组调节（`tx_gr_scroll`，默认关闭）+ All-Shoot |
| **热靴机顶闪** | **V860III 系列** | `V860III-C`、`V860III-N`、`V860III-S`、`V860III-F`、`V860III-O` | 5 | 支持 |
| **热靴机顶闪** | **V860II 系列** | `V860IIC`、`V860IIN`（G1）、`V860II-N`（G3 新板）、`V860IIS`、`V860IIF`、`V860IIO` | 6 | 注意区分 V860II-N G1(`.fri`) 与 G3(`.bin`) 主板 |
| **热靴机顶闪** | **TT685 系列** | `TT685C`、`TT685N`、`TT685S`、`TT685F`、`TT685O` | 5 | 支持（一代 G1 `.fri`） |
| **热靴机顶闪** | **TT350 系列** | `TT350C`、`TT350N`、`TT350S`、`TT350F`、`TT350O`、`TT350P` | 6 | 支持（C/N/S/F/O 为 `.dfu`，P 为 `.bin`） |
| **热靴机顶闪** | **V350 系列** | `V350C`、`V350N`、`V350S`、`V350F`、`V350O` | 5 | 支持（`.dfu`） |
| **外拍 / 影室灯** | **AD100 系列** | `AD100 Pro`、`AD100Pro II` | 2 | AD100Pro II 由 **Eiranya** 贡献 |
| **外拍 / 影室灯** | **AD200 系列** | `AD200`（一代 `.dfu`）、`AD200 Pro`、`AD200 Pro (VerA)`、`AD200 Pro II` | 4 | AD200 Pro II 底层架构由 **Priestess** 逆向 |
| **外拍 / 影室灯** | **AD300 / AD400 系列** | `AD300 Pro`、`AD300Pro II`、`AD400 Pro`、`AD400Pro II` | 4 | 支持 |
| **外拍 / 影室灯** | **AD600 系列** | `AD600/AD600B`（G1）、`AD600M/AD600BM`（G1）、`AD600BM (G3 新板)`、`AD600Pro`（`.dfu`）、`AD600Pro II`、`AD600BM II` | 6 | 注意区分 AD600BM G1(`.fri`) 与 G3(`.bin`) 主板 |
| **外拍 / 影室灯** | **AD360II / 大功率影室灯** | `AD360II-C`、`AD360II-N`、`AD1200 Pro`、`P2400` | 4 | 支持 |

### <a id="triggers" name="triggers" style="scroll-margin-top:12rem"></a>引闪器和接收器

| 类别 | 系列 | 具体型号与卡口 | 数量 | 说明 |
|---|---|---|:---:|---|
| **无线引闪器** | **X3 系列** | `X3-C`、`X3-N`、`X3-S`、`X3-F`、`X3-O`、`X3-L` | 6 | Type-C 手机引闪 + 8 槽预设 + `1/8192–1.3/1` + 精准线性 TTL + All-Shoot |
| **无线引闪器** | **X3 Pro 系列** | `X3 Pro-C`、`X3 Pro-N`、`X3 Pro S`、`X3 Pro-F`、`X3 Pro-O` | 5 | 五品牌常亮灯联控 + 8 槽预设 + `1/8192–1.3/1` + 精准线性 TTL + 全卡口单组调节（`group_controls`，默认关闭）+ All-Shoot |
| **无线引闪器** | **XProII 系列** | `XProII-C`、`XProII-N`、`XProII-S`、`XProII-F`、`XProII-O`、`XProII-L` | 6 | Type-C 手机引闪 + 5 槽预设 + `1/8192–1.3/1` + 精准线性 TTL + All-Shoot |
| **无线引闪器** | **XPro 一代** | `XPro-C`、`XPro-N`、`XPro-S`、`XPro-F`、`XPro-O`、`XPro-P` | 6 | 支持（C/N/S/F/O 为 `.dfu`，P 为 `.bin`） |
| **无线引闪器** | **X2T 系列** | `X2T-C Z02`、`X2T-C Z01`、`X2T-C`、`X2T-N Z01`、`X2T-N`、`X2T-S Z01`、`X2T-S`、`X2T-F`、`X2T-O`、`X2T-P` | 10 | 全系 Type-C 手机引闪 + 5 槽预设 + `1/8192–1.3/1` + 精准线性 TTL + All-Shoot |
| **无线引闪器** | **X1T 系列** | `X1T-C`、`X1T-N`、`X1T-S`（G1 `.fri`）、`X1T-F`、`X1T-O`（G2 `.dfu`） | 5 | All-Shoot 单拍/群拍（C/S/O 为 C.Fn-08，N/F 为 C.Fn-09） |
| **无线接收器** | **X1R / XR 系列** | `X1R-C/N/S`（G3 `.bin` 3 款）、`X1R-C/N/S`（G1 `.fri` 3 款）、`XR`、`XRS` | 8 | 支持 |

### 机内开关和各系列功能

[查看每款设备的功能和限制](docs/设备清单.md)。你也可以在工坊的「设备清单」中按型号查找。

| 设备家族 | 数量 | 代表机型 | 架构 / 格式 | 机内 KEY 开关 | 核心增强能力 |
|---|:---:|---|---|---|---|
| **X3 / X3 Pro 系列** | 11 | X3-C/S/N/F/O/L、X3 Pro-C/S/N/F/O | Cortex-M4 (`.bin`) | 触屏独立「KEY模式」`OFF / ON / 抗重放`（掉电记忆） | Type-C / BLE 手机引闪 + 8 槽预设 + 精准线性 TTL + 三层 AR + 16 组 + `1/8192..1.3/1` + X3 Pro 五品牌常亮灯编程 + X3 顶栏重排/电量行 + All-Shoot + X3 Pro 全卡口单组调节 |
| **XProII / X2T / XR 系列** | 22 | XProII 全系（6）、X2T 全系（10）、XR/XRS | Cortex-M0/M4 (`.bin` / G3) | C.Fn 末尾独立 `KEY` 项（原版 LIGHT/BEEP 100% 保留） | **X2T×10 & XProII×6 全线支持 Type-C OTG 手机直连引闪（USB HID）** + 5 槽预设 + 精准线性 TTL + 三层 AR + 16 组 + `1/8192..1.3/1` + All-Shoot + V9.1.2 |
| **AD100 / AD200 / AD300 Pro** | 3 | AD100 Pro、AD200 Pro、AD300 Pro | Cortex-M0 (`.bin`) | C.Fn 独立 `KEY` / `F9`（即时生效，掉电保存） | 三层 AR + 16 组 + 1/1024..1.1/1（AD100/200 可选 1/8192 & 1.3/1）+ TX/RX |
| **AD100/200/300/400/600 ProII & iT 系列** | 15 | AD100ProII、AD200ProII³、AD300/400/600ProII、AD600BMII、iT30Pro 全系、iT32⁴、iT32R⁴ | Cortex-M4 (`.bin` / G3) | 主菜单末尾独立 `KEY` 项（AD100ProII 复用 Delay / iT32R 的「引闪 KEY」只有开和关，不支持 AR） | 部分型号支持 AR + 16 组 + 1/1024..1.1/1（AD200ProII 普通 M 与 M HSS 可选 1/8192 实验档，最高可选 1.3/1；iT30Pro 支持全卡口单组调节）+ All-Shoot + 造型灯闪光模式 + 动态缩字 |
| **V100 / V480 / LuxMaster / V1mid** | 12 | V100 全系、V480 全系、V1midN、LuxMaster | Cortex-M4 (`.bin` / G3) | 独立菜单 `KEY` + 独立 `关闭光控` 开关 | 三层 AR + 16 组 + 1/1024..1.1/1 + NO-OPT + 造型灯闪光模式 |
| **V1 / V1Pro / V860III 系列** | 16 | V1 全系、V1Pro 全系、V860III 全系 | Cortex-M0 (`.bin`) | C.Fn 末尾独立 `KEY` + 独立 `NO-OPT`（原版 LIGHT 保留） | 三层 AR + 16 组 + 1/1024..1.1/1 + NO-OPT + TX/RX |
| **AD400/1200/P2400/AD200A/TT350P/G3 新板** | 7 | AD200 Pro VerA、AD400 Pro、AD1200 Pro、P2400、TT350P、**AD600BM (G3)**、**V860II-N (G3)** | Cortex-M0 (`.bin`) | C.Fn 末尾独立 `KEY`（原版 STBY/LIGHT 100% 保留） | 三层 AR（V860II-N G3 支持 Master TX+Slave RX 双端）+ 16 组 + 1/1024..1.1/1（AD200A 可选 1/8192 & 1.3/1）+ TX/RX；**AD600BM (G3) / V860II-N (G3) 仅提供 KEY/AR/版本与菜单旋钮修复，保持原版 M 档功率序列（不含 1/1024 与 1.1/1 扩档）** |
| **ST DfuSe 系列** | 19 | AD200(v1)、AD600Pro、TT350×5、V350×5、XPro×5、X1T-F/O | Cortex-M0 (`.dfu`) | C.Fn 末尾独立 `KEY` + 机顶闪独立 `oP` 关光控 | 三层 AR + 16 组（X1T 为 A–F+ALL）+ 1/1024..1.1/1（AD200 v1 可选 1/8192 & 1.3/1）+ DFU CRC32 |
| **G1 老芯片 AVR 系列** | 20 | AD600/M、AD360II、V860II×5、TT685×5、X1T×3、X1R×3 | ATxmega (`.fri`) | C.Fn 独立 `KEY` 项（原版项完整保留） | SPECK/物理层 AR + 16 组 + 1/1024..1.1/1 + Intel HEX/MD5 |

<sub>¹ `X2TC_Z02_V1.01.bin`、`iT30Pro S V1.07` 等自带 **G3 V2.0 容器**的机型，工具会在容器内原位修改 payload 并自动重算 MD5，直接输出可刷写容器，无需二次勾选容器选项。`V100S V1.06` 使用 G3 裸镜像。</sub>
<br>
<sub>² 请注意区分 **`x2ts`（X2T-S Z01 / CM4，58,628 B）** 与 **`x2ts_v1`（X2T-S 标准版 / 非 Z01 · CM0，62,576 B）**。文件大小只能帮助核对文件。硬件版本未知时，请先看[同款两版的说明](docs/AI-UPDATE.md)。</sub>
<br>
<sub>³ `AD200ProII_V1.05.bin` 底层同步字代码洞架构（`ad200proii_mask`）由社区作者 **Priestess（[@PriestessVFTS](https://github.com/PriestessVFTS)）** 独立逆向与验证，V9.1.2 在保留原作者架构与署名的基础上升级为独立菜单 KEY 项与全功能增强，详见 [`devices/ad200proii/README.md`](devices/ad200proii/README.md)。</sub>
<br>
<sub>⁴ `iT32 V1.18`（X5 联动与 TTL 刷新版 `it32-v1.18-x5-gr-test3`）、圆头版 **`iT32R V1.02`**（`it32r-v1.02-test5`）以及 **`V100 C/N/S/F/O` 全五卡口 RC9 休眠计时修正增强基线**（`v100-rc9-rtc-standby-test1`）均由社区开发者 **T.hiery（[@ggssghatsys-beep](https://github.com/ggssghatsys-beep)）**（[`godox-low-power-firmware`](https://github.com/ggssghatsys-beep/godox-low-power-firmware)）开发并融合进 Studio，工坊界面已为这 7 款机型特化标注 **`T.hiery 开发`** 徽章。</sub>

> **All-Shoot 群拍与全卡口主控单组调节（PR #52）**：**98 个主控**均可在机内切换单拍（ONE）/ 群拍（ALL），**X3 Pro / V100 / iT30Pro 共 16 款**支持主控单组调节（默认关闭，生成时开启 `group_controls=true` 或 `tx_gr_scroll=true`）。各系列机内入口、分组范围、X5 磁吸同步与复测步骤见 [`docs/SHOOT.md`](docs/SHOOT.md)。

> **原版固件不随仓库分发。** 你可在 Studio 界面点击 **「拉取官方固件」** 自动从 Godox 官网下载并校验 SHA-256，或手动放入 `devices/<设备>/firmware/` 目录 / 网页拖拽上传。

---

## <a id="indicators" name="indicators" style="scroll-margin-top:12rem"></a>设备屏幕上的图标和文字

- **iT32R** 的「引闪 KEY」控制私有配对。旧版的 0-30m 对应 KEY ON，1-80m 对应 KEY OFF。这里不能调节距离。
- **iT30Pro、iT32、iT32 王者荣耀版** 的新增菜单跟随系统语言。中文显示「KEY模式」和「隐藏光控」，英文显示 `KEY` 和 `Hide Opt`。开启「隐藏光控」会关闭 S1/S2 并隐藏光控入口。
- **V100、V480、V1 mid N** 的中文菜单显示「抗重放」「关闭光控」和「开／关」。英文菜单保留 `Anti-Replay`、`No Optical` 和 `ON/OFF`。顶栏继续使用 `KEY`、`AR`、`ATK`。
- **X3 六个卡口、X3 Pro 五个卡口** 首次初始化或恢复出厂设置时默认中文。开机时若读到有效的语言设置，仍沿用用户选择。载入 P1–P8 拍摄预设时保留当前语言和屏幕亮度。
- G3 刷写前建议拍照记录频道、ID、分组、功率等设置。当前工具不提供跨刷机自动备份和恢复功能。

| 机内图标 / 标识 | 含义 | 说明 |
|---|---|---|
| **`KEY`**（金色 / 翠绿徽章或 `[KEY]`） | **私有同步字已激活** | 使用自定义 16 位密钥 `KEY ^ ID` 通信，隔离陌生原版引闪器误触；切回 `OFF` 立即兼容未刷机原版设备 |
| **`AR`**（青色徽章或 `[AR]`） | **三层抗重放已开启** | 启用 12B `SPECK-64/128` 滚动码 + 32-bit MAC + 硬件白化 + 密钥频偏，同一信号第二次出现立即丢弃 |
| **`ATK`**（鲜红告警徽章或 `[ATK]`） | **重放攻击拦截告警** | 接收端检测到非法重放信号并已成功拦截（未误闪）；全彩触屏机点击徽章即可消警，单色机切换界面自动清除 |
| **`STD`** / 白色 **`CH`** | **原版标准通信状态** | 当前关闭私有密钥（`KEY OFF`），使用 Godox 原版公开同步字 |
| **`TX`** / **`RX`** | **发射主控 / 接收从属** | 现代无线术语，分别替代老款原版的 `MASTER`（主控）与 `SLAVE`（从属） |
| **喇叭 / 灯泡 / 锁**（X3 下拉栏） | **蜂鸣音 / 造型灯 / 锁屏** | 原版下拉快捷控制开关（100% 完整保留） |
| **`⚡H` / `HSS`** | **高速同步** | 突破相机闪光同步速度限制（最高 1/8000s，需引闪器与灯具均开启） |
| **`S1` / `S2`** | **光敏引闪模式** | `S1` 见光即闪（适配手动主灯）；`S2` 忽略 TTL 预闪后同步引闪 |
| **`NO-OPT` / `oP` / `关闭光控` / `隐藏光控`** | **屏蔽光敏误触开关** | 开启后跳过或隐藏 `S1/S2` 与光学主从模式，避免漫展/棚拍现场被他人闪光误触发 |
| **`TTL协议` / `TTL Protocol`**（X3 / X3 Pro 设置页） | **标准原版 / 精准线性协议热切换** | 仅 X3（6 款）与 X3 Pro（5 款）引闪器机内有此菜单（掉电记忆）；闪光灯、V480 / V100 / V1mid 与 X2T / XProII 无此机内项，由工坊生成选项 `native_ttl` 决定（默认开启） |
| **`FL` / `Flash`**（造型灯状态） | **造型灯闪光同步** | 造型灯/常亮灯空闲压暗至 0% 省电不晃眼，按快门瞬间点亮同步曝光，拍完归零 |
| **`1/512` ~ `1/8192`** | **扩展超微功率档** | 大光圈近距补光微输出档位（`1/2048–1/8192` 属高风险实验档，见顶部风险提示） |
| **`1.1/1` / `1.3/1`** | **满放 / 娱乐超频档** | `1.1/1` 为默认安全满放档（不升压）；`1.3/1` 为高风险娱乐超频档，严禁高频连闪 |
| **`A–F` + `0–9`**（含 `A-D / E-1 / 2-5 / 6-9`） | **16 分组通道** | 全系对齐 AD200 Pro II 线协议的 16 独立分组（`ALL` 为全组联动） |
| **`V9.1.2`**（段码屏 `9.1`） | **改版固件版本** | 开机或版本信息页显示，用于一眼区分原版固件与本项目增强固件 |

---

## <a id="install" name="install" style="scroll-margin-top:12rem"></a>从源码启动工坊及其他安装方式

想让 AI 在本机安装和使用工坊，可将[部署与操作说明](AI-HELP.md)交给有终端权限的助手。也可以在项目根目录运行 `python3 scripts/ai_studio.py deploy`。Windows 用 `py -3 scripts/ai_studio.py deploy`。首次启动会在项目内准备独立的运行环境。请访问命令实际返回的本机网址，并保留该终端。

下面是手动安装和启动的方法。

### 1. 准备环境

- **Windows 推荐（零配置）**：仓库内置便携运行时脚本；若尚未初始化可先运行一次：
  ```powershell
  powershell -NoProfile -ExecutionPolicy Bypass -File tools\setup.ps1
  ```
- **通用方式（Windows / Linux / macOS · Python 3.10+）**：
  ```bash
  git clone https://github.com/shengmojiaogexing/godox-firmware-lab.git
  cd godox-firmware-lab
  pip install -r requirements.txt
  ```

### 2. 在电脑上启动工坊

- Windows 用户可以先[下载并安装 Windows 版](https://github.com/shengmojiaogexing/godox-firmware-lab/releases/tag/v9.1.2-r7)，再从开始菜单打开工坊。
- 使用源码时，在项目根目录找到文件名以「启动」开头的启动器。Windows 选以 `.bat` 结尾的文件，macOS 选以 `.command` 结尾的文件。详见 [macOS 使用指南](docs/MACOS.md)。
- **自行打包独立桌面版（Windows `.exe` / macOS `.app` & `.dmg`）**：
  ```bash
  python3 scripts/build_flasher_exe.py
  ```
- **命令行启动**：
  ```bash
  python studio/server.py --port 18780 --open
  ```

### 3. 连接设备前的准备

初次使用请按[制作固件和写入设备的步骤](#make-firmware)操作。设备未识别时，先确认已进入升级模式并连接固件升级口。只有在尚未开始刷写时，才可以尝试翻转 USB-C 插头或更换数据线。

使用私有配对时，灯和引闪器要用相同的密钥。使用抗重放时，两端都要支持并选择 AR，使用相同的配对参数。

[查看各型号的刷写与恢复指南](keypatch/README.md) · [查看安卓使用说明](android_trigger/README.md)
> **📱 Android 手机悬浮引闪器 & 幻梦 AI 修图 App**：预编译 APK 请从 [GitHub Releases](https://github.com/shengmojiaogexing/godox-firmware-lab/releases) 下载（当前 `OpenFlashStudio-Android-v4.4.0.apk`），使用与编译说明见 [`android_trigger/README.md`](android_trigger/README.md)。

### 4. All-Shoot 群拍、全卡口单组调节与 HSS / 低功率

- **All-Shoot 单拍/群拍**：**98 个主控**均可在机内切换 `ONE`（单拍）/ `ALL`（群拍）；各系列的机内入口（设置页、C.Fn、SHT 快捷等）与分组范围见 [`docs/SHOOT.md`](docs/SHOOT.md)。两位摄影师共用一套灯时，群拍会在每次拍摄准备阶段重发本机组参数；关闭组、独立测光与 APP 控制仍保留。
- **X3 Pro / V100 / iT30Pro 主控单组调节**：扩展到全卡口共 **16 款**，生成选项默认关闭：
  - X3 Pro 五卡口：`--opt group_controls=true`（C 版设备 ID 为 `x3pro`，其余为 `x3pros / x3pron / x3prof / x3proo`）；
  - V100 五卡口：`--opt tx_gr_scroll=true`（`v100c / v100n / v100s / v100f / v100o`）；
  - iT30Pro 六卡口：`--opt tx_gr_scroll=true`（`it30proc / it30pron / it30pros / it30prof / it30proo / it30prol`）。
- **HSS 快门与低功率**：X3 Pro / AD200 Pro II 的 Direct EV + HSS 使用完整 `D5 19` 快门并保留 B3 同步标志；B6 仅在协议要求时预装快速触发；M HSS 沿用所选功率范围。低功率扩展属于实验档，未经实灯测光标定，相邻档位在硬件下限附近可能无差别或不稳定。

### 5. 安装版、自动更新、更新中心与 G1 驱动（r7）

- **Windows 安装版**：下载 `OpenFlashStudio-Setup-9.1.2-r7-build2.exe`（官网下载区 / GitHub Releases），按用户安装到 `%LOCALAPPDATA%\Programs\OpenFlashStudio`，无需管理员权限，自带开始菜单/桌面快捷方式与卸载入口；默认数据与内容包在 `%LOCALAPPDATA%\OpenFlashStudio`。对外仅分发安装版（便携构建仅留作开发/应急）。
- **自动更新**：启动 Studio 后右下角「更新」会自动检查 `https://studio.zero-ai.cloud/openflash`：自动下载并验证固件内容包（下次启动生效，可一键重启）、弹出未读更新公告、提示 Core 新版本（下载安装版并静默升级、自动重启）；Android v4.4.0 同样在启动时检查公告与内容包，并引导下载 APK 覆盖安装。
- **更新中心**：`https://studio.zero-ai.cloud/openflash/admin`（中控台侧栏「OpenFlash 更新中心」；误输入 `https://zero-ai.cloud/openflash/admin` 也会自动跳转到这里）。管理员 = 中控台 `ADMIN_USER`（管理更新者账号、Core 发布/回滚、全部发布权限）；更新者账号由管理员创建，可直接发布公告与固件内容包、触发同步。
- **固件内容包**：`keypatch/` 运行模块（设备规格/补丁家族/规则）以 RSA-2048 签名发布，客户端验签 + SHA-256 + 文件清单校验后原子安装；日常固件规则更新 **无需重打 EXE/APK**。Core/UI/Kotlin 改动仍需发新 Core，由客户端自更新。
- **GitHub 自动同步**：服务器每 10 分钟拉取 `main`，通过 GitHub Actions 全绿 + 本地 `compileall`/设备注册表校验后自动生成签名内容包、发布并生成公告；支持后台手动同步与版本回滚。完整部署、接口、签名格式与风险边界见 [`docs/UPDATE_CENTER.md`](https://github.com/shengmojiaogexing/godox-firmware-lab/blob/main/docs/UPDATE_CENTER.md)。
- **使用说明页（自动拉取 README）**：Studio 顶栏「使用说明」打开 `/readme` 页面；页面自动请求更新中心 `/openflash/api/v1/readme`（服务器取自动同步仓库的 `main` README），支持刷新、目录、来源 commit/更新时间、相对图片/链接改写；断网或更新中心不可用时回退到内置/安装目录 README。
- **G1 驱动一键安装（V860II 等）**：进入「G1-G3 刷机」后，设备卡上方会显示 G1 驱动状态。`03EB:2FED`（V860II 全系 `.fri` 等 24 款）可点「一键安装 G1 驱动」：应用复制随包 libusb-win32 驱动包并弹出 UAC，以管理员权限运行 libwdi installer helper；安装后可离线预装、插线自动绑定。`03EB:2FEA`（16 款其它 G1）点「打开 Zadig」，按提示为设备安装 WinUSB 即可。扫描层在服务名未识别时还会尝试 libusb0 符号链接与 WinUSB 接口兜底。
- **r7 启动/重启修复**：修复「立即重启」或 Core 更新后新实例继承 PyInstaller `_MEI` 临时目录环境、旧实例清理后导致 `base_library.zip` 缺失的启动异常；新实例启动前清理 `_PYI_*`/`_MEI*` 并设置 `PYINSTALLER_RESET_ENVIRONMENT=1`，静默升级 cmd 脚本同样处理。**仍在使用 r6 的机器请手动安装一次 r7 安装包**（数据、内容包与设置保留），之后重启/自更新即可正常工作。

---

## <a id="cli" name="cli" style="scroll-margin-top:12rem"></a>命令行用法

不依赖浏览器界面时可直接使用 CLI：

```bash
python keypatch/keypatch.py list                                                      # 列出全系 125 款设备与固件就绪状态
python keypatch/keypatch.py info --device x3c                                         # 查看单台设备详情与可选开关
python keypatch/keypatch.py keygen                                                    # 随机生成合法 16 位密钥
python keypatch/keypatch.py keygen --passphrase "我的专属口令"                          # 由口令确定性派生密钥
python keypatch/keypatch.py patch --device x3c --key 0xD798 --verify                  # 单台生成并执行 Unicorn 验证
python keypatch/keypatch.py patch --device x3c --key 0xD798 --ar-secret <32位HEX或强口令> --verify  # 启用独立 128-bit 高熵 AR 密钥（防离线穷举）
python keypatch/keypatch.py patch --device ad200 --key 0xD798 --opt unlock_8192=true --verify   # 实验 1/8192 超低功率
python keypatch/keypatch.py patch --device ad200 --key 0xD798 --opt overdrive_level=1.3 --verify # 娱乐 1.3/1（烧机自负）
python keypatch/keypatch.py patch --device x3pro --key 0xD798 --opt group_controls=true --verify # X3 Pro 全卡口单组调节（默认关闭；C 版 ID 为 x3pro）
python keypatch/keypatch.py patch --device v100n --key 0xD798 --opt tx_gr_scroll=true --verify  # V100 主控 Gr 选组与单组调节（默认关闭）
python keypatch/keypatch.py patch --device it30prol --key 0xD798 --opt tx_gr_scroll=true --verify # iT30Pro 主控 Gr 九宫格/预设/单组遥控（默认关闭）
python keypatch/keypatch.py patch-all --key 0xD798 --verify                           # 全系批量生成同一把密钥
python keypatch/antireplay.py                                                         # 独立运行 SPECK-64/128 + Thumb-1 防重放内核自检
python keypatch/selftest.py --key 0xD798 --test-options --strict                      # 全系 125 款+ 多选项变体严格总自检
```

产物默认输出到 `keypatch/out/`（已 gitignore）。设备模块开发接口见 [`keypatch/INTERFACE.md`](keypatch/INTERFACE.md)。

---

## <a id="layout" name="layout" style="scroll-margin-top:12rem"></a>项目文件说明

```text
godox-firmware-lab/
├── 启动…密钥工坊.bat        # Windows 启动器，省略号表示文件名中间的文字
├── godox_flash.bat           # ★ G1/G2/G3 统一命令行刷机快捷入口
├── flasher/                  # ★ 自研 G1 / G2 / G3 全三代统一刷机引擎（零依赖 Win32 / macOS hidapi+pyusb）
│   ├── proto_g1.py · proto_g2.py · proto_g3.py  # G1 ATxmega DFU / G2 ST DfuSe / G3 HID IAP 协议栈
│   ├── usb_transport.py      #   Win32 原生 HID/STTub30/libusb0/WinUSB 与 macOS/Linux 传输层
│   ├── auto_match.py         #   统一配置（功率/特性）跨机型映射与防误刷硬件自动匹配引擎
│   ├── desktop_launcher.py   #   独立单文件桌面应用入口（Windows .exe / macOS .app）
│   └── tests/test_flasher.py #   三代虚拟 Bootloader 硬件仿真与 HTTP 接口测试套件（45 项）
├── scripts/build_flasher_exe.py  # 跨平台一键打包脚本（Windows .exe / macOS .app + .dmg）
├── scripts/control_build.py      # 全卡口主控单组补丁构建助手（压缩共享参考代码）
├── scripts/sync_android_python.py  # 同步最新 keypatch/flasher/更新客户端到 Android Chaquopy 目录
├── openflash_update.py           # 桌面/Android 共用更新客户端（manifest/签名验证/内容包安装/Core 下载）
├── openflash_server/             # 服务器更新中心（FastAPI）：角色/公告/内容包/Core/GitHub 同步
│   ├── app.py · store.py · github_sync.py · admin.html
│   └── deploy/                   # systemd unit/timer 与 Nginx 反代模板
├── installer/OpenFlashStudio.iss # Windows Inno Setup 按用户安装版脚本
├── studio/                   # ★ Aurora 极光版四工作区一体化中控（纯标准库后端 + 零构建前端）
│   ├── server.py             #   本地 HTTP API（含 stat 缓存 + 结构化功能影响聚合）
│   ├── fw_fetcher.py         #   官方固件自动拉取与 SHA-256 校验器
│   ├── static/               #   极简前端（固件定制 3 步向导 + 简洁/详情选项切换 + 125 款功能清单）
│   └── tests/                #   API 与单元测试套件
├── keypatch/                 # 原位补丁与验证引擎（125 款设备 + 9 大架构家族）
│   ├── antireplay.py         #   三层防重放核心（SPECK-64/128 + Thumb-1 88B 生成器）
│   ├── ext_8192.py           #   1/8192 实验超低功率 & 1.3/1 娱乐超频共享扩展引擎
│   ├── keypatch.py           #   CLI 入口（list / info / keygen / patch / verify）
│   ├── families/             #   9 大硬件家族共享引擎 + HSS / Direct EV / All-Shoot / 单组调节子模块
│   ├── devices/              #   125 个设备补丁规格与验证模块
│   ├── container.py · dfuse.py · fri.py  # G3 V2.0 / ST DfuSe / G1 .fri 容器编解码
│   ├── x3pro_led_prog.py     #   X3 Pro 全 5 版常亮灯编程 + 闪光同步四合一引擎
│   ├── verify_hss.py · verify_direct_ev.py · verify_touch_power.py · verify_shoot*.py  # HSS / Direct EV / 群拍 / 单组回放
│   ├── verify_x3pro_display.py · verify_it32_ui.py  # X3 Pro / iT32 真实固件 UI 回放
│   └── selftest.py           #   125 款机型 + 多选项变体严格回归自检
├── ble_bridge/               # X3 Pro 五品牌 BLE 常亮灯协议网关与 ESP32 协处理器代码
├── android_trigger/          # ★ Android 悬浮引闪器 & 幻梦 AI 修图 App（Kotlin 原生，含预编译 APK）
├── devices/                  # 各机型逆向档案、协议文档与独立模拟器资料
├── docs/                     # 总览、125 款设备清单、All-Shoot/HSS 文档（SHOOT.md）、新增设备指南、截图
├── tools/                    # 便携运行时安装脚本（大体积二进制已 gitignore）
└── .github/workflows/        # CI：语法检查、设备注册、HSS/Direct EV/群拍/显示回放、API/模拟器与前端回归
```

---

## <a id="research" name="research" style="scroll-margin-top:12rem"></a>研究资料

| 文档 | 内容 |
|---|---|
| [`docs/设备清单.md`](docs/设备清单.md) | **全系 125 款设备**新增功能、作用、原始功能影响与机内开关总表（自动同步） |
| [`docs/SHOOT.md`](docs/SHOOT.md) | 群拍 All-Shoot、HSS 快门与低功率、Direct EV TTL 两端、98 个主控菜单入口与离线复测 |
| [`docs/UPDATE_CENTER.md`](https://github.com/shengmojiaogexing/godox-firmware-lab/blob/main/docs/UPDATE_CENTER.md) | 更新中心架构、管理员/更新者、内容包签名格式、GitHub 自动同步、安装版与客户端自更新、部署与风险边界 |
| [`docs/X3Pro频道扫描.md`](docs/X3Pro频道扫描.md) | X3 Pro 频道扫描 RSSI 截尾均值采样顺序修复说明与验证方法 |
| [`docs/逆向总览.md`](docs/逆向总览.md) | X3-C 固件逆向总报告：机型判定、启动链、显示/射频、模拟器 |
| [`docs/新增设备指南.md`](docs/新增设备指南.md) | 接入新设备的完整步骤、代码洞规范与叶函数 `BL` 防踩坑清单 |
| [`keypatch/INTERFACE.md`](keypatch/INTERFACE.md) | 设备模块标准接口与 `options` 协议规范 |

---

## <a id="add-device" name="add-device" style="scroll-margin-top:12rem"></a>如何添加新设备

整体流程只有 5 步，脚手架与 9 大共享家族引擎已就绪：

1. 从官方渠道获取原版固件，记录 SHA-256 与容器格式（`.bin` / G3 / `.dfu` / `.fri`）
2. 复制 `devices/_template/` → `devices/<新设备>/`，放入原版固件（仅本地，勿提交）
3. 逆向定位同步字写入函数、C.Fn/菜单持久化区、功率表与 CC2500 收发入口（注意严禁在 `bx lr` 叶函数内直接插 `BL`）
4. 在 `keypatch/devices/<id>.py` 复用对应 `families/` 引擎或实现 `apply()` / `verify()`
5. 在 `keypatch/devices/__init__.py` 注册设备 ID —— Studio 定制页与「功能与影响清单」会自动识别并展示

完整步骤、检查清单与常见坑见 **[`docs/新增设备指南.md`](docs/新增设备指南.md)**。

---

## <a id="tests" name="tests" style="scroll-margin-top:12rem"></a>开发者测试方法

严格自检需要在本地准备对应版本的文件，包含 AD100 Pro II 的 V1.07。缺少文件时，部分模拟测试会跳过相关用例。请核对测试结尾的通过和跳过数量。

```bash
# 1. 三层防重放内核独立自检（NSA SPECK-64/128 + Thumb-1 Unicorn）
python keypatch/antireplay.py

# 2. 全系 125 款已注册机型+ 选项变体严格回归（Unicorn 2.1.4 真实机器码）
python keypatch/selftest.py --key 0xD798 --test-options --strict

# 3. X3 Pro 全 5 版四合一常亮灯引擎 + keypatch 零冲突叠加验证（173/173）
python keypatch/verify_x3pro_led_prog.py

# 4. Studio 本地 API 与模拟器后端回归
python studio/tests/test_api.py -v
python studio/tests/test_sim_api.py -v

# 5. 五品牌 BLE 常亮灯网关与 ESP32 C99 交叉验证（17/17）
python ble_bridge/tests/test_e2e.py -v

# 6. G1 / G2 / G3 统一刷机协议仿真、自动匹配与防误刷回归（45/45）
python flasher/tests/test_flasher.py -v

# 7. V100 五卡口 M 档滑动回归。有原版镜像时还会对比修复前后的完整事件回调。
python keypatch/verify_v100_slider.py -v

# 8. PR #52 新增回放：HSS 快门、Direct EV TTL、触屏功率、群拍与单组、X3 Pro 显示、iT32 设置页
python keypatch/verify_hss.py -v
python keypatch/verify_direct_ev.py -v
python keypatch/verify_touch_power.py -v
python keypatch/verify_shoot.py -v
python keypatch/verify_shoot_trigger.py -v
python keypatch/verify_shoot_x5.py -v
python keypatch/verify_x3pro_display.py -v
python keypatch/verify_it32_ui.py -v
#    以上回放在缺少对应原版镜像时会自动跳过真实固件用例；放入本地镜像后可覆盖像素、触摸、射频与接收端分支。

# 9. 前端语法、最低功率文案、AR 文件派生与刷机台可靠性探针（需 Node.js）
node --check studio/static/app.js
node --check studio/static/openflash-update.js
node studio/tests/probe_min_power_ui.mjs
node studio/tests/probe_ar_file.mjs
node studio/tests/probe_usb_reliability.mjs

# 10. 检查更新中心的公开版本，需要联网
python openflash_update.py --platform windows --core 9.1.2-r7 --check
python openflash_update.py --platform android --core 4.4.0 --check

# 11. 检查菜单、功率和触控，以及 DFU 文件读取
python keypatch/verify_panel_ui.py -v
python keypatch/verify_dfuse_input.py -v

# 12. 检查更新中心保留手动版本的逻辑，使用临时目录（Linux 或 macOS）
python openflash_server/test_github_sync.py -v

# 13. 检查本机部署、设备查找、配对配置和导出保护
python studio/tests/test_ai_studio.py -v
python studio/tests/test_ai_update.py -v

```

自动检查项目见[测试配置](.github/workflows/ci.yml)。带设备文件的完整回放需要在本地运行。

---

## <a id="faq" name="faq" style="scroll-margin-top:12rem"></a>常见问题

选择问题标题就能展开答案。用键盘时，按 Tab 键选中问题，再按回车键。

### <a id="hss-help" name="hss-help" style="scroll-margin-top:12rem"></a>试闪能亮，按快门却不亮怎么办

1. 先确认相机当前的快门模式允许闪光。
2. 核对灯和引闪器的频道、无线 ID、组别和配对设置。
3. 用普通同步速度按一次相机快门。请记录灯有没有亮。
4. 打开高速同步，也就是 HSS。选择相机支持闪光的较快速度，再按一次快门。
5. 如果只有第二次不亮，请在[问题记录](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/54)中写出两个速度、设备版本、M 或 TTL 档和两次结果。

X3 Pro 和 AD200 Pro II 已修复高速同步时快门指令不完整的问题。试闪键可以单独让灯闪光，所以试闪成功还需要用相机快门复查。

### 为什么亮度调不到更低

在工坊中查看引闪器和灯各自的最低功率设置。两端都要支持你想选的档位。例如 1/256 比 1/128 更暗。AD200 Pro II 开启手动高速同步后，刷新画面应保留你选的值。iT30 Pro 的亮度条也应能拖到已经开启的最低档，松手后不应跳回 1/16。

实验档的数字是控制指令。实际亮度可能不变，也可能不稳定。不要把这些数字当作测光结果。详见[高速同步和低功率说明](docs/SHOOT.md)。

### 其他常见问题

<details>
<summary><b>V100 在主控 Gr 页面滑动 M 档功率时死机</b></summary>

V100C、S、F、O 使用旧版 RC9 增强固件时，主控 Gr 页的 M 档滑条在 0.3 EV 步进下可能触发死机。例如从 1/1 调暗一格到 1/2 + 0.7 EV 时，旧代码会跳进一条 32 位指令的后半段。更新前可先切换到 0.1 EV 步进。V100N 的主控跳转原本正确。

请用更新后的工坊从对应卡口的原版文件重新生成固件，沿用原有配对参数。五个卡口的机顶和从灯滑条也会遵守设定的最低功率。机内版本仍显示 V9.1.2，可在生成记录中查找 `V100 RC9` 滑动修复项。离线回放已覆盖双向拖动、跨档和下限，实机表现待复测。

</details>

<details>
<summary><b>All-Shoot 群拍怎么开？哪些设备支持？</b></summary>

**98 个主控**都支持机内切换单拍（ONE / 单拍）与群拍（ALL），包括 X3 / X3 Pro、X2T / XPro / XProII、X1T、TT350 / V350、TT685 / V860II / AD360II、V860III / V1 / V1Pro、V480 / V1mid N、V100、iT30Pro、iT32 / iT32R 与 G3 新板等。各系列的机内入口不同（X3 / X3 Pro 在设置里的拍摄模式；X2T / XPro / XProII 在 C.Fn 的 SHOOT；X1T 为 C.Fn-08/09；机顶闪多为 C.Fn 的 SHT/SHOOT；V100 为 All-Shoot 开关；iT30Pro 为 SHT 或 Gr 页的「拍摄模式」；iT32 / iT32R 在主控快捷菜单），完整对照表见 [`docs/SHOOT.md`](docs/SHOOT.md)。

群拍时每次拍摄准备阶段会重发当前主控的组参数，两台主控可各自保留不同的 A–F / 0–9 组设置；关闭组、独立测光与 APP 控制仍保留。它不会启动相机连拍，也不保证两台主控同时发射时绝不冲突。iT30Pro 开启单触点后会退出群拍；需要群拍/TTL/HSS 时请先关闭单触点。iT32 系列与 X5 合体时通过磁吸数据包同步拍摄模式选择，两端都需使用含此功能的固件。

</details>

<details>
<summary><b>X3 Pro / V100 / iT30Pro 的主控单组调节怎么开启？</b></summary>

单组调节在 PR #52 中从 S 版扩展到全卡口，共 **16 款**，三个系列的选项**默认关闭**：

- **X3 Pro 五卡口**：生成时加 `--opt group_controls=true`（C 版设备 ID 是 `x3pro`，其余为 `x3pros / x3pron / x3prof / x3proo`）；
- **V100 五卡口**：加 `--opt tx_gr_scroll=true`（`v100c / v100n / v100s / v100f / v100o`）；
- **iT30Pro 六卡口**：加 `--opt tx_gr_scroll=true`（`it30proc / it30pron / it30pros / it30prof / it30proo / it30prol`）。

在 Studio「设备增强选项」中也可以直接勾选对应开关。不同卡口的触摸/拨轮入口、可调焦距/造型灯亮度与色温、保存与恢复行为按机型实现，详见 [`docs/SHOOT.md`](docs/SHOOT.md) 与各机型 README。

</details>

<details>
<summary><b>想了解 X3 Pro 和 AD200 Pro II 的高速同步修复细节？</b></summary>

在精准线性 TTL 与 HSS 一起使用时，修复后的准备流程保留 B3 同步标志，并在快门触发时发送完整的 `D5 19` 指令。只有协议要求时才为 B6 预装快速触发。手动高速同步使用已选择的功率范围。相关修复见 [PR 52](https://github.com/shengmojiaogexing/godox-firmware-lab/pull/52)。

如果两端仍在用旧版，请核对原来的配对设置，使用[更新后的工坊](#update-app)为各自的型号重新生成固件。

</details>

<details>
<summary><b>iT32 设置页 KEY / OPT 是白块、中文标题不显示？</b></summary>

iT32 普通版和王者荣耀版已修复设置页的白块和缺字。圆头的 iT32R 用另一种设置页。请先[核对灯身版本](#find-device)，再用更新后的工坊生成对应文件。

技术说明见 [PR 56](https://github.com/shengmojiaogexing/godox-firmware-lab/pull/56)。有对应设备文件时，可用 `python keypatch/verify_it32_ui.py -v` 回放设置页、触摸和屏幕显示。

</details>

<details>
<summary><b>X3 Pro 最低功率滚轮 1.1/1、1.3/1 字距/进度条错位？</b></summary>

X3 Pro 的五种卡口都修正了功率数字的间距和进度条。只需要为自己的卡口生成文件。显示调整不会改变你设置的功率。有对应设备文件时，可用 `python keypatch/verify_x3pro_display.py -v` 检查列表、组卡和最低功率滚轮。

</details>

<details>
<summary><b>为什么 V480N / V100 / 机顶闪光灯找不到「TTL协议」开关？</b></summary>

只有 **X3（6 款）与 X3 Pro（5 款）引闪器**在机内设置页提供「TTL协议 / TTL Protocol」热切换（标准原版协议 / 精准线性协议，掉电记忆）。**闪光灯（V480N、V100、V1midN、机顶闪等）与 X2T / XProII** 没有这个机内菜单：精准线性 TTL 的发送/接收修复由生成固件时的 `native_ttl` 生成选项决定，默认开启即常驻生效；需要回退原版行为时，在 Studio「设备增强选项」关闭 `native_ttl` 后重新生成即可。V480N 机内新增的是 `KEY`、`Anti-Replay` 与 `No Optical`（下拉磁贴），并非 TTL 协议菜单。

</details>

<details>
<summary><b>X3 Pro N 控制 AD200 Pro II 造型灯色温没反应？</b></summary>

AD200 Pro II V1.05 原版两路无线处理会忽略 X3 Pro 发出的 `A9 <组> D8 <百K>` 调温指令；本版灯端已补上 D8 接收并映射到 2800–6000 K。X3 Pro 全 5 卡口（C/S/N/F/O）的造型灯拨轮都会发送该指令，本轮仅 S 版滑条做了跟手性优化并完成实机配对验证，N/C/F/O 为离线链路验证、待实机复测。请同时更新 **AD200 Pro II** 与 **X3 Pro** 到 V9.1.2-r5（或最新 main）构建，确保同一 CH/ID/组与 KEY，造型灯设为 FREE 固定亮度，再依次试 2800 / 4200 / 6000 K。若仍无效，请附 X3 Pro 与灯端固件版本、灯头型号（H200 II / H200J II 等）与操作视频。

</details>

<details>
<summary><b>V860II-N (G3) / AD600BM (G3) 为什么没有 1/1024 或 1.1/1？M 档为什么只能到 1/2？</b></summary>

旧增强版把 `0x08005130` 的 `r1=8` 改成 9，这个寄存器同时被 M 档功率码使用，导致功率码从 6 跳到 9、跳过原有的 8，表现为 M 档在 1/2 以下卡住；同时 KEY 行画在多页共用出口，造成 C.Fn 首页 APO / 第二页 LIGHT 文字重叠。本版已改为仅在 C.Fn 首项回绕时跳转、KEY 行只在第三页绘制，M 档逐档恢复原版序列。

V860II-N (G3) / AD600BM (G3) 保持原版 M 档功率序列，**不另加 1/1024 / 1.1/1 扩展档**（根 README 此前误把它们列入 1/1024..1.1/1，已更正）。若需要新增扩展功率档，请单独反馈，我们评估逆向与实机安全后再排期。请务必使用原版 V2.0 / V1.3 重新生成，旧增强版与新版顶栏都显示 V9.1.2，需查看生成记录确认。

</details>

<details>
<summary><b>不想输入长口令？如何用 txt 文件派生 128-bit AR 密钥？</b></summary>

把口令（如 `123456`）按原样写入一个 txt 文件，然后：

- **Studio**：在「AR 独立加密密钥」右侧点 **「从文件派生」**，选择该 txt，自动填入 32 位 HEX AR 密钥；
- **Android**：在 AR 密钥栏点 **「文件派生」**，选择该 txt，自动填入并显示安全摘要；
- **CLI**：`python keypatch/keypatch.py ar-from-file pass.txt` 查看派生结果，或 `patch/patch-all --ar-secret-file pass.txt` 直接生成固件（`verify` 也支持 `--ar-secret-file` 保持一致）。

规则统一为：**SHA-256(文件原始字节) 取前 128 位 → 32 位大写 HEX**。同一份文件在 Studio / Android / CLI 得到同一个 AR 密钥；同一套引闪器与闪光灯使用同一文件即可互通。注意按磁盘**原始字节**计算：不要把 CRLF 改成 LF、增删换行或添加 BOM，否则派生结果会变化；文件请离线妥善保管，不要公开发布。

</details>

<details>
<summary><b>X3 + Sony 机身精准线性 TTL 在 HSS 快门 &gt; 1/320 不引闪？</b></summary>

本版修复了 X3-S 精准线性 TTL 在 Sony `sync=0x08` 回退握手时漏判 HSS 的问题（与 X3 Pro-S 同源逻辑）：M 档 + HSS 现在会正确置 HSS 标志并预装热靴高速同步触发。临时验证可先把 X3 切到「标准原版协议」。升级后若仍不引闪，请提供机身/灯型/固件版本、灯组为 TTL 还是 M、KEY 与抗重放是否关闭，以及 HSS 图标状态。

</details>

<details>
<summary><b>工坊提示缺少官方固件，怎么办？</b></summary>

在「固件定制」的「选择设备」中选择「拉取官方固件」。等工坊校验通过后再继续。也可以选择与设备版本对应的官方文件，或将它放入 `devices/<id>/firmware/`。

</details>

<details>
<summary><b>上传报 SHA-256 不匹配 / X2T-S 区分</b></summary>

这条提示表示文件和工坊需要的版本不一致。先核对硬件版本，再核对下载的文件。X2T-S 的 Z01 版对应 `x2ts`，文件为 58,628 字节。标准版对应 `x2ts_v1`，文件为 62,576 字节。文件大小只能帮助核对，不能单独确定设备版本。请先查这台设备以前正常用过的版本，或看[同款试版说明](docs/AI-UPDATE.md)。

</details>

<details>
<summary><b>刷入后无法引闪 / 开启 AR 抗重放后不同步</b></summary>

1. 确认灯与引闪器刷的是**同一把 16 位密钥**；
2. 确认两端处于相同的 `KEY` 模式：普通防误触两端均开 **`ON`**，抗重放两端均开 **`AR`**；
3. 开启 `AR` 后若某盏灯换电池/丢包超过 `W=4096` 窗口，连续按 2 次测试闪光（KeeLoq 双帧重同步）即可自动恢复；
4. 多台引闪器同时控制同一套开启 `AR` 的灯时，请在 Studio 定制时为各台引闪器分配不同的 `TX_ID`（`0 / 1 / 2 / 3`），避免计数器互相抢占。

</details>

<details>
<summary><b>1.1/1 满放档与 1.3/1 娱乐超频档是否会损伤闪光灯？</b></summary>

技术上两者均采用 **途径 A（不修改主电容高压充电目标电压，仅延长 IGBT 放动脉宽）**，且功率步进严格保留 `1/1`。但**任何延长 IGBT 导通脉宽的操作都会增加 IGBT 与灯管的热负荷，仍存在硬件老化加速、过热保护或烧毁损坏的风险**。尤其是可选的 **`1.3/1` 档仅作个人娱乐测试**，严禁高频连闪，所有硬件损耗与烧机风险均由使用者完全自担，作者概不负责。

</details>

<details>
<summary><b>端口被占用 / 双击启动器没打开浏览器</b></summary>

项目根目录里文件名以「启动」开头的 `.bat` 启动器会查找可用端口（18780 至 18799）并打开浏览器。手动启动时可指定 `--port 18781`。请使用程序给出的网址，不要直接打开 `index.html`。

</details>

---

## <a id="discussion" name="discussion" style="scroll-margin-top:12rem"></a>交流群

刷写遇到问题、交流逆向经验或反馈实机体验，欢迎加入 QQ 交流群：

<div align="center">

**📱 QQ 群号：[546820728](https://qm.qq.com/q/546820728)**

<img alt="Godox 固件研究工坊 QQ 交流群二维码" src="docs/images/qq_group_crop.jpg" width="280">

<sub>手机可长按图片识别二维码，或直接搜索群号 <b>546820728</b> 加入</sub>

</div>

[查看故障反馈示例](#get-help)。可以用文字描述问题，附图前记得遮住密钥和个人信息。


---

## <a id="contribute" name="contribute" style="scroll-margin-top:12rem"></a>参与项目

交流与提问可加入上方的 QQ 群（[546820728](https://qm.qq.com/q/546820728)）；缺陷与功能建议请走 Issue。
提交 Pull Request 前请：

1. 确保 `python keypatch/selftest.py --test-options --strict`、`python studio/tests/test_api.py` 及改动涉及的新增回放（如 `verify_hss.py` / `verify_shoot*.py` / `verify_direct_ev.py` / `verify_x3pro_display.py`）通过
2. 新设备请附带逆向档案、`verify()` 验证项并确认 **0 叶函数 `BL` 缺陷**
3. **不要**提交任何厂商固件（`*.bin` / `*.dfu` / `*.fri`）、升级工具或授权文件
4. 涉及协议结论的改动，请说明复现方式与验证依据

---

## <a id="credits" name="credits" style="scroll-margin-top:12rem"></a>许可与致谢

- 本项目原创代码与文档：**[GPL-3.0-or-later](LICENSE)**。厂商固件与第三方组件不在许可范围内，详见 LICENSE 末尾的「许可范围说明」。
- **社区贡献署名**：
  - **Godox AD200 Pro II（`ad200proii_mask`，V1.05 底层同步字代码洞架构）**：由 **Priestess（[@PriestessVFTS](https://github.com/PriestessVFTS)）** 独立逆向、编写补丁模块并完成实机验证（许可：GPL-3.0-or-later，详见 [`devices/ad200proii/README.md`](devices/ad200proii/README.md)）。
  - **Godox iT32 V1.18（`it32-v1.18-x5-gr-test3`）、圆头版 iT32R V1.02（`it32r-v1.02-test5`）& Godox V100 全五卡口 C/N/S/F/O（`v100-rc9-rtc-standby-test1`）**：由 **T.hiery（[@ggssghatsys-beep](https://github.com/ggssghatsys-beep)）**（[`godox-low-power-firmware`](https://github.com/ggssghatsys-beep/godox-low-power-firmware)）开发并融合进 Studio，工坊界面已为 `iT32`、`iT32R` 与 `V100 C/N/S/F/O` 全 7 款机型特化标注 **`T.hiery 开发`** 专属徽章。
  - **Godox AD100 Pro II 完整支持（V1.07 独立 KEY 菜单项 #14、1/1024、1.1/1 满放与主屏徽章）& macOS 原生启动层 / HID 刷写器（`.command` 启动器 / `scripts/*.sh` / `tools/macflash` / `docs/MACOS.md`）**：由 **[@Eiranya](https://github.com/Eiranya)**（PR #5 / PR #6）开发并合并进主线。
  - **Godox AD100 Pro II 样本与实机二分反馈**：感谢 Issue #2 社区贡献者提供的原版固件样本与真机排查报告。
  - **全卡口主控单组调节、All-Shoot 群拍、HSS / 低功率与 Direct EV 扩展、X3 Pro 显示及 iT32 设置页修复（PR #47 / #52 / #56）**：由 **[@VailElla](https://github.com/VailElla)** 开发并合并进主线；新增 `docs/SHOOT.md` 与 `verify_hss.py` / `verify_direct_ev.py` / `verify_shoot*.py` / `verify_x3pro_display.py` 等离线回放。
- 相关独立项目：[**Godox-S3-Trigger**](https://github.com/YuchanHu/Godox-S3-Trigger) —— ESP32-S3 引闪器固件（GPL-3.0-or-later），本项目的协议结论与抗重放物理层实测与其净室实现互为交叉验证。
- 技术栈：[Unicorn](https://www.unicorn-engine.org/) · [Capstone](https://www.capstone-engine.org/) · [Ghidra](https://ghidra-sre.org/)

> 本项目与 Godox 官方无关，未获其授权或背书。所有商标归其各自所有者。

---

## <a id="legal" name="legal" style="scroll-margin-top:12rem"></a>法律声明和权利人联系办法

本项目为**个人、非商业、非官方**的互操作性研究项目：

- 与 Godox 及其关联公司**无任何隶属、合作、授权、赞助或背书关系**
- **不收录、不分发**任何厂商固件、升级工具、官方文档或商标资产
- 逆向分析产物为**片段式研究笔记**，无法还原为可运行固件
- 作者的目的是支持用户为**自己拥有的设备**做兼容性与无线安全调整

**若您是权利人并认为本项目侵犯了您的权益：**

| 项目 | 说明 |
|---|---|
| 📧 **联络通道** | **[GitHub Issues](https://github.com/shengmojiaogexing/godox-firmware-lab/issues)** · `54169606+shengmojiaogexing@users.noreply.github.com` |
| ⏱ **下架承诺** | 收到通知后 **72 小时内**删除或修改 |
| 📄 **所需材料** | 一封说明情况的普通邮件即可，**无需律师函或 DMCA 正式通知** |
| 🤝 **态度** | 愿意以对话方式解决，不争辩、优先配合 |

完整的项目性质说明、内容边界、已采取的合规措施与处理流程，见 **[LEGAL.md](LEGAL.md)**。

---

## <a id="changelog" name="changelog" style="scroll-margin-top:12rem"></a>更新日志

### 2026 年 12 月 20 日 · 用 AI 更新定制固件

- **保留原来的设置。** 电脑上的 AI 可以查工坊生成记录，复用本机配置、配对预设或这台设备上次确认正常的任务。可以只改指定选项。下次同时说出同款名称和成功任务号，就会沿用实测正常的版本，无需再试两版。
- **中文输入。** 从聊天里复制命令时，型号和文件路径两边的中文引号也能识别。只查型号时，AI 可以直接列出候选版本。
- **从准备到开机检查。** 新脚本能更新签名规则、核对基础文件、生成并校验定制固件。经你同意，AI 可以预检 USB、写入、查进度并记录实际使用结果。只要文件仍可单独导出。
- **同款两版。** AD200 Pro 一代及 X2T-S、C、N 的 G3 Legacy 版本可按顺序试。第一版写完并确认功能异常才换另一版。断线不会触发换版。恢复用的是对应基础文件，不包含设备原来的定制设置。

本次更新随[项目源码](https://github.com/shengmojiaogexing/godox-firmware-lab)提供。只更新应用内的内容包不会装上新脚本。测试使用模拟 USB，实际效果请在自己的设备上检查。[给 AI 的短说明](AI-HELP.md) · [详细步骤](docs/AI-UPDATE.md)

### 2026 年 12 月 20 日 · 设备菜单、亮度显示和安卓固件生成

[查看这次修了什么](#whats-new) · [查看更新步骤](#update-app)

本轮修复已收录在内容包 `2026.12.19-98fe21b` 中，后续内容包沿用这些修复。Windows 程序仍为 9.1.2-r7，安卓程序仍为 4.4.0。

- **使用说明。** 新增按任务查找的简明步骤、[给 AI 的操作说明](AI-HELP.md)和文字反馈示例。修正工坊内的目录跳转和窄屏排版。
- **本机自动操作。** 源码新增 `scripts/ai_studio.py`。能使用终端的 AI 可以安装并启动工坊、检查网址、查找型号、核对输入文件和生成经过校验的压缩包。当时的版本只制作文件。新版支持[定制更新和恢复](docs/AI-UPDATE.md)。
- **引闪器菜单。** XPro II 的 S、F 版修正 USB 引闪开启时的菜单跳转。六种卡口都调整了背光和 KEY 标题位置。X2T、XPro II 和 XPro 修正 STEP 菜单中的功率数字、间距和小数下限。原来的步长和选择保留。[查看界面修复记录](https://github.com/shengmojiaogexing/godox-firmware-lab/pull/59)
- **闪光灯设置。** V480 和 V1 mid 修复了从设置返回主控页、重复进入设置的问题。iT32R 的旧选项「0-30m」现在显示 KEY ON，「1-80m」显示 KEY OFF。它们只控制是否使用私有密钥，不改变引闪距离。
- **功率和状态显示。** AD1200 Pro 的第二套硬件配置在高速同步时保留所选功率。AD600BM II 刷新时会跳过尚未创建的图标。AD200、AD300、AD400、AD600 的 Pro II 版和 Lux Master 调整了状态栏和读数位置。V1、V1 Pro 和 V860 III 在 1/1024 档的补偿符号不再和数字挤在一起。
- **安卓固件生成。** XPro 的 C、N、S、F、O 版和 X1T 的 F、O 版可以直接使用已校验的 DFU 文件。修复手机已有文件却仍然报缺少文件的问题。[查看安卓修复记录](https://github.com/shengmojiaogexing/godox-firmware-lab/pull/61)
- **内容包文字。** 统一卡口名称和提示文字。相同选项生成的固件内容保持一致。[查看文字调整记录](https://github.com/shengmojiaogexing/godox-firmware-lab/pull/62)
- **更新中心。** 同步程序增加了保护。部署新版同步程序后，如果上游没有新提交，定时检查会保留管理员手动选择的版本。上游有新提交时仍会检查并发布。[查看同步修复和部署说明](https://github.com/shengmojiaogexing/godox-firmware-lab/pull/60)

本轮用 125 种设备配置和另外 925 组选项做了离线检查。电脑端和安卓端的生成结果都与对应的参考文件一致。11 项设备界面测试通过。以上结果来自程序检查和模拟操作，未逐台验证实际拍摄和亮度。

### v9.1.2-r7（2026-12-20 · 重启启动异常修复 / README 自动拉取页 / G1 驱动一键安装与 V860II 兼容）

- **重启/自更新启动异常修复**：修复应用内「立即重启」或 Core 更新自动重启时，新实例继承 PyInstaller onefile 的 `_PYI_*` / `_MEI` 环境变量、复用旧实例临时目录；旧实例退出清理后新实例因缺少 `base_library.zip` 报「启动异常」并残留 `Failed to remove temporary directory`。启动新实例前清理环境并设置 `PYINSTALLER_RESET_ENVIRONMENT=1`；静默升级 cmd 脚本先清环境再安装/重启；无头模式保留 `--no-open`。**r6 用户请手动安装一次 r7 安装包（数据/内容保留）**，之后重启与自更新正常。
- **README 自动拉取页**：更新中心新增 `GET /openflash/api/v1/readme`（优先 GitHub `main` 最新 raw，回退同步仓库）；EXE 新增 `/readme` 页面与顶栏「使用说明」入口，自动拉取并渲染 Markdown（marked，MIT），带目录、来源/commit/更新时间、刷新、相对图片/链接改写为 GitHub 地址与离线内置回退。
- **G1 驱动一键安装（V860II 等）**：随包内置 libusb-win32 驱动包（`DUF GODOX`，`03EB:2FED`，覆盖 V860II 全系 `.fri` 等 24 款）及 libwdi installer helper；刷机台新增驱动面板，一键安装（UAC，可离线预装）；`03EB:2FEA` 等其它 G1 型号内置 Zadig 2.9 手动 WinUSB 兜底；驱动来源与许可见 [`flasher/drivers/README.md`](https://github.com/shengmojiaogexing/godox-firmware-lab/blob/main/flasher/drivers/README.md)。
- **G1 刷机兼容加固**：Windows 扫描在驱动服务名未识别时，额外尝试 libusb0 符号链接（`\\.\libusb0-*`）与 WinUSB 接口直连兜底；驱动状态面板同时展示 PID/当前驱动/建议；修复 V860II G1 刷机前需手动装驱动或驱动已装但识别不到的问题。
- **构建与发布**：Windows 安装版 `OpenFlashStudio-Setup-9.1.2-r7.exe`（大小与 SHA-256 以 Release / `OpenFlashStudio-SHA256SUMS.txt` 为准；内含内置驱动包）；Android 保持 `v4.4.0`（versionCode 19，`32,026,660 B`，SHA-256 `420565B1FBFCED4A85981A1A025178E5BC34FE94DC368B381569E949ABA84AE3`）；便携版继续不对外分发。
- **验证**：r7 安装版静默安装/启动/卸载、`/api/health` = `9.1.2-r7`、连续两次 `/api/update/restart` 正常、无新增启动错误日志；`/readme` 页面与 `/api/readme` 自动拉取更新中心 README 正常；`/api/flasher/drivers` 在冻结 EXE 中识别内置驱动包/已安装驱动/Zadig；G1 本地自更新（检查→下载→cmd 静默安装→新实例重启）链路通过；`flasher` 45 项单测与前端 JS 语法检查通过；APK 未改动（沿用 v4.4.0 构建）。

### v9.1.2-r6（2026-12-20 · 更新中心 / Content Pack / 安装版与客户端自更新）

- **OpenFlash 更新中心**：在 `studio.zero-ai.cloud` 中控台新增「OpenFlash 更新中心」（`/openflash/admin`），支持管理员 / 更新者两种角色、更新公告发布、固件内容包管理（上传/发布/回滚/审计）、Core 安装包发布与回滚；公开接口提供 manifest、公告与签名下载。
- **固件内容包（免重打包更新）**：设备补丁与规则（`keypatch/` 运行模块）作为 RSA-2048 签名的内容包发布；EXE/APK 启动时自动检查、下载、验签并原子安装，下次启动生效；日常固件更新无需重新打包客户端。
- **EXE 安装版与自更新**：新增 Inno Setup 按用户安装版（无需管理员权限，支持开始菜单/桌面快捷方式与卸载），应用内「更新」面板自动检查公告/内容包/Core，并支持下载安装新版核心程序后自动重启。
- **Android v4.4.0**：新增更新公告弹窗、内容包自动检查与安装、APK 新版本下载与系统安装器引导；沿用既有签名以支持覆盖升级。
- **GitHub 自动同步**：服务器定时拉取 `main`，通过 CI 状态检查与本地编译/设备注册校验后自动生成签名内容包、发布并生成更新公告；支持手动触发与版本回滚。
- **安全边界**：内容包签名私钥仅保存在服务器；客户端内置公钥并校验签名、SHA-256 与文件清单；上传与同步均需通过设备注册表校验；低功率实验档等硬件风险提示保持不变。
- **本轮构建**：Windows 仅提供安装版 `OpenFlashStudio-Setup-9.1.2-r6.exe`（18,135,867 B，SHA-256 `45994B8FD3FADDBADC4C8F76517B643AC5A11821A5AFEE0AD7662A1419DF7735`，便携版已从官网/Release 下架）；Android `OpenFlashStudio-Android-v4.4.0.apk`（versionCode=19 / versionName=4.4.0，32,026,660 B，SHA-256 `420565B1FBFCED4A85981A1A025178E5BC34FE94DC368B381569E949ABA84AE3`）。已同步 GitHub Release、官网下载区与 `studio.zero-ai.cloud/openflash` 更新中心。
- **本轮验证**：Inno Setup 静默安装/启动/卸载通过；安装版 EXE `/api/health` 返回 `9.1.2-r6`，`/api/update/check` 成功并自动安装内容包；APK `testDebugUnitTest` + `assembleDebug` 通过、`aapt2` 确认 `versionCode=19 / versionName=4.4.0`；更新中心管理员/更新者权限、公告/内容包/Core 上传发布、内容包与 Core 签名校验、GitHub main 自动同步、公网下载 SHA 校验均通过；低功率/HSS 实机验证边界不变。

### v9.1.2-r5（2026-12-20 · PR #52/#56 全卡口主控、All-Shoot 群拍与 HSS / Direct EV 修复 + EXE/APK 重建）

- **社区协作合入**：合并 [PR #52](https://github.com/shengmojiaogexing/godox-firmware-lab/pull/52)（[@VailElla](https://github.com/VailElla)，含 [PR #56](https://github.com/shengmojiaogexing/godox-firmware-lab/pull/56) / issue #55 的 iT32 设置页修复）：全卡口主控单组调节、All-Shoot 单拍/群拍、HSS 快门与低功率修复、Direct EV TTL 扩展及 X3 Pro 显示修复。
- **全卡口单组与 All-Shoot**：X3 Pro / V100 / iT30Pro 的单组调节由 S 版扩展至全部 16 款（`group_controls` / `tx_gr_scroll`，默认关闭）；98 个主控可在设备上切换单拍（ONE）/ 群拍（ALL），新增 53 个机内菜单入口；群拍在拍摄准备阶段重发本机组参数，保留独立测光、关闭组与 APP 控制。iT32 系列通过磁吸数据包同步 X5 的拍摄模式选择。各系列入口、分组范围与复测步骤见 [`docs/SHOOT.md`](docs/SHOOT.md)。
- **HSS / 低功率 / Direct EV**：修正 X3 Pro S 与 AD200 Pro II 在 Direct EV + HSS 下 BA 准备阶段只发 `D5`、灯端等待完整快门指令的问题（保留 B3 同步标志并使用 `D5 19`；B6 仅在协议要求时预装快速触发）；M 高速同步沿用所选功率范围，修正显示回写、拨轮、拖动、重绘、无线接收与计时器查表；AD200 Pro II 默认可选 1/1024、实验选项可到 1/8192，iT30 Pro 手动调节可拖过 1/16；低功率扩展档位未经实灯测光标定，相邻档位在硬件下限附近可能无差别或不稳定。
- **显示修复**：iT32 / iT32WZ 修正 KEY、OPT 设置磁贴 RGB565 颜色与 16 B 大字形记录（`LV_FONT_FMT_TXT_LARGE`），恢复中文标题与状态栏配色（PR #56，已关闭 issue #55）；X3 Pro 五卡口修正最低功率滚轮 `1.1/1` / `1.3/1` 的字距、进度条与四组显示条边界。
- **验证与边界**：新增 `verify_hss` / `verify_direct_ev` / `verify_touch_power` / `verify_shoot*` / `verify_x3pro_display` 等离线回放并接入 CI；本地就绪镜像严格自检 124 台通过（AD100 Pro II 需自备 V1.07 镜像），PR 作者分叉环境含该镜像时 125 台通过；CI 与本机新增回放均通过。本版仅含源码、测试与文档，未做实机刷写或测光，快门帘覆盖、无线时序与极低功率出光仍需硬件验证。
- **桌面端与 Android 重建**：`OpenFlashStudio.exe`（v9.1.2-r5，16,222,259 B / 15.47 MB，SHA-256 `AD98D75BCB99AB7B65606C8825ECDBCE55331A308C946EDC70A590504547745F`）与 `OpenFlashStudio-Android-v4.3.3.apk`（`versionCode=18 / versionName=4.3.3`，31,993,318 B / 30.51 MB，SHA-256 `96CDD118370EE9668F5CC756037EC4FF1C7B0C8F3A6AC42F2942051D3754AA3F`）已重新打包，包含 PR #52/#56 全部代码与最新设备/选项；已同步更新 GitHub Releases 与官网下载区。
- **构建验证**：EXE 无头启动 `/api/health` 返回 `9.1.2-r5`、125 款设备，`x3pro` 含 `group_controls`、`v100n` 含 `tx_gr_scroll`；APK `testDebugUnitTest` + `assembleDebug` 通过，`aapt2` 确认包名 `io.github.shengmojiaogexing.openflashtrigger`、`versionCode=18 / versionName=4.3.3`，`app.imy` 内含 `shoot_*` / `hss_*` / `compact_direct` 等新增模块。
- **文档同步**：README 更新 Direct EV 覆盖为 98 发射端 / 83 接收端，新增 All-Shoot/全卡口单组与 HSS 特性说明、群拍/单组/HSS/iT32 显示 FAQ、`docs/SHOOT.md` 链接、项目结构与测试命令，并补充社区贡献署名。

### v9.1.2-r4（2026-12-18 · AR 文件派生 + Android 重编）

- **AR 密钥「从文件派生」**：把短口令写入 txt 后，按 **SHA-256(文件原始字节) 前 128 位 → 32 位大写 HEX** 自动派生并填入 AR 密钥。Studio「AR 独立加密密钥」右侧新增 **「从文件派生」** 按钮；Android AR 密钥栏新增 **「文件派生」**；CLI 新增 `python keypatch/keypatch.py ar-from-file <文件>`、`patch/patch-all/verify --ar-secret-file <文件>`。三端同一规则，同一文件得到同一密钥；空文件拒绝，换行/字节变化会改变结果（不做换行规范化）。
- **Android v4.3.2 重新编译**：`OpenFlashStudio-Android-v4.3.2.apk` 重新打包，包含 PR #47 的移动端 Python 更新（125 款设备、V100 生成器独立加载、USB 短写/中断保护等）、AR 文件派生入口及 #27 悬浮快门修复；`versionCode=17 / versionName=4.3.2`。
- **桌面 EXE 重新打包**：`OpenFlashStudio.exe` 同步包含 AR 文件派生（Studio 前端 + Python 核心）与 r3 全部内容。
- **文档与测试**：README / keypatch README / Android README 补充文件派生说明；新增 Node 探针 `studio/tests/probe_ar_file.mjs`（5 项）并接入 CI；`antireplay.py` 与 Android 单元测试增加 `123456` → `8D969EEF6ECAD3C29A3A629280E686CF` 黄金向量。

### v9.1.2-r3（2026-12-18 · 社区协作与工具修订）

- **社区协作合入**：合并 [PR #47](https://github.com/shengmojiaogexing/godox-firmware-lab/pull/47)（[@VailElla](https://github.com/VailElla)：USB 刷写与固件校验、iT30Pro S 四槽预设、V100/V100S 设置与滑动修复、X3 Pro S 单组调节）与 [PR #28](https://github.com/shengmojiaogexing/godox-firmware-lab/pull/28)（[@Eiranya](https://github.com/Eiranya)：X3 全 6 卡口顶栏等间隙重排、设备信息页 `Battery: NN%` 电量行、POSIX 只读固件上传修复）。
- **X3 全系界面增强**：顶栏按相邻 ink 边缘等间隙 8 px 重排（电池图标冻结原位；隐藏图标按可见集合补位，5 图标瞬时态回退原版）；设备信息页新增实时 `Battery: NN%` 行（复用原版 permille 链、整数百分比去抖）；`--opt devinfo_batt=false` 可关闭并逐字节还原。
- **iT30Pro S / V100S 主控 Gr 与单组调节（实验，默认关闭）**：iT30Pro S 新增 P1–P4 四槽布光预设、主控 Gr 滑动选组、拍摄/单触点/常亮灯/TTL 收发菜单与单组遥控；V100S 支持主控 Gr 滑动选组、A–E TTL、状态栏恢复与设置重入死机修复；均支持 0.1 / 0.3 EV 步进与最低功率联动。
- **X3 Pro S 单组同屏调节（实验，默认关闭）**：单组页直接调 ZOOM、造型灯亮度与色温；保留组开关、上下切组与拨轮；`--opt group_controls=true` 开启。
- **造型灯调温与 X3 Pro**：AD200 Pro II 两路无线接收新增 `A9 <组> D8 <百K>` 调温（2800–6000 K），X3 Pro 全 5 卡口拨轮均可发送；X3 Pro S 色温滑条改为按手指位移换算并保留取整余量；修复频道扫描 RSSI 截尾均值受采样顺序影响；X3/X3 Pro 首次初始化/恢复出厂默认中文，载入预设保留当前语言与亮度。
- **V860II-N (G3) / AD600BM (G3) 菜单与旋钮修复（#29）**：KEY 行移至第三页独立绘制，消除首页 APO / 第二页 LIGHT 文字重叠；C.Fn 回绕不再改写 M 档共享寄存器，M 档恢复原版逐档序列。两款保持原版 M 档功率序列，不含 1/1024 / 1.1/1 扩展档。
- **X3-S 精准线性 TTL Sony HSS 修复（#32）**：补上 Sony `sync=0x08` 回退 HSS 判定（`hss_aux` / `aux_70` / `mi_rx9`），M 档 + HSS 正确置 HSS 标志并预装热靴高速同步触发，修复快门 >1/320 不引闪。
- **刷机、USB 与导出加固**：G3 开刷前实时 A0 复检、空型号 ID 拒绝、短写即停、G2 擦除不重发、扫描/刷写互斥；X3 USB 首次下载/缓存与中断保护；G1–G3 型号识别、X2T-S / V100S / V860III-S / iT30Pro S 识别与 X3 Pro 向量表基址；多镜像 ZIP 必须解压选择单文件；G3 V2.0 容器保留内嵌名并校验 MD5，校验失败停止导出。
- **V100 / V480 / V1mid N 与模拟器**：中文菜单显示「抗重放」「关闭光控」；V100S / RC9 滑动与设置重入修复；模拟器按热靴灯无线模式与 TX ID 发送试闪帧；Android 端 V100 生成器独立加载修复。
- **AD200 Pro**：标准版统一脉宽生成并修复 1/8192 按键覆盖与 HSS 返回异常；标准版 / Ver.A 校验密钥与镜像，Pro II 先检查输入长度；AD200 Pro II 普通 M 可选实验下限 1/8192。
- **测试与 CI**：新增 X3 Pro S 单组、iT30Pro S / V100S 界面、V100 滑动、G3 旋钮、AD200 Pro II 调温、X3 USB 可靠性与 Studio 模拟器测试；CI 增加 Node 语法检查、最低功率 / 刷机台探针与模拟器 API 测试；修复 Windows 下 G2 超时单测的时序偶发误报，并让 G1 接受 `dfuDNLOAD-SYNC` 过渡态。
- **复现与版本**：用 `python keypatch/keypatch.py --version` 或 Studio 构建清单查看工具修订号；机内显示沿用 `V9.1.2` 或段码 `9.1`。可用 [按机型自检](keypatch/README.md#二命令行速查) 验证已有原版镜像。

### v9.1.2（2026-12-08 ~ 2026-12-09）

- **全系 124 款机型统一 `V9.1.2`（新增 G3 新主板 AD600BM & V860II-N）**：统一全部 124 款固件与 Studio 版本号显示至 `V9.1.2`，新增 **AD600BM (G3 / V1.3)** 与 **V860II-N (G3 / V2.0)** 两款 STM32F0 G3 主板专用模块（独立 C.Fn `KEY` 项零占用原版、Flash 持久化、出厂复位清零、三层 SPECK-64/128 抗重放，其中 V860II-N G3 支持 Master TX + Slave RX 双端抗重放），升级 X2T 开机启动画面，优化 XPro II 代码洞空间并修复仿真器单测。
- **防砖刷机台底层重写（`OpenFlashStudio.exe`）**：针对识别冲突刷砖问题重写防砖联锁 —— 严格校验设备 ID 阻断子串碰撞、擦除前实时复检拦截降级或换机误刷、硬件上报 ID 永不回退队列兜底、拦截 G2 布局越界与只读 Bootloader 扇区；修复 G2 `STTub30` 的 `IOCTL_GET_CONFIG_DESC` / 字符串语言序 / 超时问题。
- **预设系统跨系列下放与快捷入口**：
  - **X3 Pro（全 5 款）**：下拉快捷菜单新增一键「预设 / Preset」直达入口。
  - **X3（全 6 款）**：移植 8 槽位 A/B 双扇区掉电原子预设（P1..P8 + 下拉快捷胶囊），新增预设页 **12 按钮滚轮编码器焦点组**（支持滚轮旋转切换、原生焦点框与点按确认，Save/Del 重绘后自动重建焦点组）。
  - **X2T（全 10 款）& XPro II（全 6 款）**：完整移植分组预设保存/读取功能（X2T 独立 2 KB Flash 页 5 槽 SAVE/LOAD、XProII 原生 5 槽加固保键防回滚），打通 `1/8192–1.3/1` 宽功率扩展，并新增片上 **Type-C USB 2.0 FS HID 手机直连引闪引擎（`keypatch/trigger_usb_hid.py`）**——横跨 STM32F072（12 款）、STM32G0B1（X2T-C Z02）与 Nations N32G45x（3 款），采用 10 微模块精确多洞装箱保持零文件长度变化，与 X3 手机端 100% 同协议（`VID 0x0483 / PID 0x572B`、`5A A5` 帧 + `0x85 PONG v2`），通过 16 款 × 5 组合共 80 轮 Unicorn 虚拟 USB 主机全链路验证，同步更新 Android App 与 Studio 识别支持。
- **多品牌 BLE 常亮灯协同**：在 Python / Studio / ESP32-C3 协处理器 / Android 全链路新增 **Amaran Pano 60c（Telink SIG Mesh）** 控制，并将 `ble_bridge` 打包进独立 EXE。
- **深度融合 T.hiery（[@ggssghatsys-beep](https://github.com/ggssghatsys-beep)）开发的 iT32、iT32R & V100 全五卡口最新基线**：
  - **iT32 V1.18（`it32-v1.18-x5-gr-test3` · `ff7c4ed`）**：升级至 T.hiery 最新 X5 联动与 TTL 刷新版（X5 联动、TTL 模式定向刷新、E6 补偿从灯数值与橙条同步、快慢拖动微调、主控/X5/从属浅睡节电、USB 充电熄屏保护、P1–P8 预设、造型灯手势待机、下拉「联调」、五卡口群拍、16 组逐组变焦与 `1/1024`），工坊采用 6 段纯 `0xFF` 主 Flash 洞穴零冲突装箱并叠加私有 KEY + 三层抗重放 + 7 份 X5 同步字。
  - **新增圆头版 iT32R V1.02（`it32r-v1.02-test5` · `05b370c`，设备 #125）**：基于 T.hiery 开发的 iT32R Test5 全功能基线，在主 Flash 末尾 180 B 纯 `0xFF` 空洞中无损叠加私有密钥（复用 Trigger Dist 并旁路 PA 衰减保满功率）与 7 份 X5 子固件同步字，支持 Studio 一键拉取与 **`T.hiery 开发`** 徽章。
  - **V100 C / N / S / F / O 全五卡口（`v100-rc9-rtc-standby-test1` · `496027f`）**：通过零版权字节增量模块 `v100_thiery_delta.py` 完整融合 T.hiery 开发的 V100 RC9 基线，实现与 T.hiery `unpack` 桩零冲突串联与独立 EEPROM 槽位持久化。
- **修复 X3 全 6 卡口 ALL 组总功率滑块方向反转 Bug**：根除原版 `calc_all_headroom` 使用有符号 8 位 `sxtb`/`ldrsb` 在 `1.1/1 (0xFE)` 或 `1/4096..1/8192 (>=0x80)` 下产出负余量（`-2`/`-126`），导致 ALL 组滑块向 `-` 滑动功率增加、向 `+` 滑动功率减少的缺陷，改为全无符号计算并钳位 `0..127`。
- **全系 94 款引闪器与闪光灯升级精准线性 TTL（Direct EV TTL · `0xE0..0xE5`）**：覆盖 X3×6、X3 Pro×5、XPro2×6、X2T×10、XPro×6、V100×5、V480×5、V1midN、iT30Pro×6、iT32×2、V1×6、V1Pro×5、V860III×5、TT350×6、V350×5 及 15 款外拍/影室灯，彻底修复负 FEC `+3 EV` 下溢爆闪、8-bit `uxtb` 回绕黑片、Nikon 高 ISO 归零与 Fujifilm 暗部阶跃等缺陷，机内触屏新增「标准原版协议 / 精准线性协议」掉电持久热切换；并修复 X3-C Page 17 按钮因 RAM 与 `lv_indev_data_t` 冲突导致的无法点击问题（迁至 `0x2005FC00` + 异步 `0xA0`）。
- **X3 全系下拉预设与四页深色设置界面重做**：下拉快捷菜单重排为对称 2×2 `108×108` 大圆钮网格（锁屏 + 预设）；重构 `LED灯` / `KEY模式` / `预设` / `TTL协议` 四个深色设置页视觉与全页滚轮焦点组，并修复退出自定义页回设置网格时的 Case 0 越界隐患。
- **合规治理与历史清洗**：清除历史反编译产物、官方上位机 QML 与预编译 APK，统一清理反编译器符号与商标越界命名，完成 Git 历史残留清洗。
- **社区 PR 正式合入主线**：合并 PR #5（Eiranya，AD100Pro II 完整菜单项 #14 / `1/1024` / `1.1/1` / 顶栏徽章）与 PR #6（Eiranya，macOS 原生启动层 / 脚本 / HID 刷写器）。
- **真机问题集中修复**：
  - **iT30Pro（全 6 款）& iT32 / iT32_WZ**：修复 `lv_obj_add_flag_va` 与 `lv_obj_clear_flag_va` 地址颠倒导致的 16 分组 `A-C`/`A-D` 不可点及隐藏光控反向（附机器码静态守卫）；接入 `lv_obj_is_valid` 并拆分 `cave_sbar_wrap` / `cave_sbar_wrap_tx` 彻底消除切换本地闪光时的悬空指针 UAF 死机；TX 分组卡片升级 24px 全十六进制字库并调用 `lv_obj_align_to` 重新居中，顶栏 `A-C`/`A-D` 升级深青绿圆角胶囊按钮并扩大点击热区；新增 16 组全量无线功率同步（`0x50/0xB1/2`）、`1/1024` IGBT 安全下限钳位（`rsb #0x50`）与下拉菜单胶囊前景 Z 轴置顶修复。
  - **X3 Pro（全 5 款）**：修复 `X3 Pro S` 点击 MENU 关机（补偿 `SetView::setupScreen` `r4+=0x3000` 并对齐 `Encoder_Click` 寄存器）；修复 `SetView_Step::setupScreen` 重新进入步进设置页时的 `1/1024` / `1/8192` 选项持久化回显；修复冷启动默认 `flash_sync_mode` 为 OFF，避免关 A 开 B 闪光时 A 组常亮灯误亮。
  - **X3（全 6 款）**：挂钩热靴单字节 `0xD5` 预触发旁路并全系加入 `PRIMASK` SPI 临界区保护；修复预设界面滚轮编码器按下确认键 `LV_EVENT_CLICKED (7)` 响应，并为 12 枚交互按钮加固 `LV_STATE_FOCUS_KEY` 3px 白色滚轮焦点框与 Case 0 退出钳位校验。
  - **AD200 一代与统一 `1/512` 刷机映射**：为 **AD200 一代（`ad200_v1`）** 新增独立 `unlock_512` 真 `1/512` 档位（本地 M/Multi `0x00..0x48` 28 档、`2.7..1.0` 清晰显示、2.4G RF `0x5A` 同步与原版低脉宽标定）；修复 `flasher/auto_match.py` 与 Studio 前端选择统一 `1/512` 时将无独立 `unlock_512` 机型静默回退至原版最低档（`1/128`/`1/256`）的映射缺陷（原生 `1/512` Pro II/BM II 机型保持不强开 `1/1024`，其余 `unlock_1024` 机型自动包含 `1/512`）。
  - **Panasonic Lumix（M4/3 + L 卡口 S 系列 / `-O`）与 Fujifilm（X / GFX / `-F`）精准线性 TTL 兼容完善**：在 X3-O / X3Pro-O 与 X3-F / X3Pro-F 精准线性 TTL 引擎中补齐机身代算 FEC 防双重补偿（`(sync & 0x0F) != 0x0A` 如 `0x08/0x18` 抑制重复叠加并置 `0xE0 bit3`）、Fujifilm `sync=0x08` 场景下 FP-HSS 握手识别（`fp_flag=1 && fp_sub=1`），以及 X3Pro 全非 Canon 卡口 `sync=0x2A` 后帘同步（`0xE0 bit2` + `0xE1=0x2D`）。
  - **Sony MI 热靴（iT30Pro-S / iT32 / iT32_WZ）**：SPI3 TX 发包钳位至 `<= 1/256 (0x50)` 防机身重启，RX 回波保护保留本机 `1/512..1/1024`。
  - **V100 / V480 / V1midN（全 11 款）**：扩展 ALL 组减号禁用阈值与 `0.1EV` 滑块右边界 `0x50 -> 0x64`，并同步修复 `0.3EV` 模式下触控滑块与进度条边界。
  - **V860III-S 等多机连续导出验证**：压缩 Unicorn 外设内存映射（`0x40000000/0x30000` + `0x48000000/0x4000`），彻底修复多台设备同时导出时的 256 MB 虚拟地址 OOM 失败。
- **仓库清理与署名更新**：清理忽略的逆向中间产物与无用截图、加固 CI 覆盖，并统一贡献者署名为 `Priestess (@PriestessVFTS)`。

### v9.1.x 大版本重构与演进（2026-12-05 ~ 2026-12-07）

- **121 -> 122 款全系覆盖与抗重放上线（`04e9892` ~ `1854025`）**：
  - 一次性扩展至 121 款（随后新增 **AD100Pro II V1.07** 达 122 款）Godox 引闪器/闪光灯支持，统一引入独立 KEY 设置菜单、16 组扩展、抗扫描/抗重放（SPECK-64/128 滚动码 + 白化 + 频偏）。
  - 升级 **128-bit 独立密钥 + PBKDF2 + 频偏解耦** 抗重放体系；加固接收端防计数器饱和永锁与热重启重放攻击，支持超时双帧重同步；修复跨平台 AR 信道号 `off-by-one` 偏差；Studio 新增 CSRF / DNS Rebinding 防护。
- **G1–G3 统一免导出刷机台 & Aurora 极光版 Studio（`3b503df` ~ `d432a01`）**：
  - Studio 重构为 **Aurora 极光版三工作区一体化中控**（固件工坊 / 无线仿真 / G1–G3 统一刷机台），支持免导出直刷、USB 自动识别队列连刷与紧凑型选项面板。
  - 初步引入 **macOS 原生启动层与 HID 刷写器** 适配。
- **功率上下限完全自选（`919f719` ~ `f72d1a1`）**：
  - 开放自定义最低功率（`1/256` ~ `1/1024` 及实验性 `1/2048` / `1/4096` / `1/8192`）与最高功率（关闭超频 `1/1` / 稳妥 `1.1/1` / 实验性 `1.3/1`）。
  - 新增 **AD200 V1** 实验性 `1/2048 ~ 1/8192`（`-1.0/-2.0/-3.0` LCD 显示）；修复 **AD200A / AD100Pro** `1/8192` 代码洞与 AR 启动区重叠。
- **iT32 / iT30Pro / 多机型专项增强与修复**：
  - 融合 **iT32 V1.18**（PR #3 / #4）`1/1024` 基线、7x X5 子固件同步、八槽预设与 16 组逐组变焦，豁免 6 组周期循环 `0xFE (1.1/1)`。
  - 解锁 **iT30Pro** 全 6 卡口 TX 16 组翻页、触屏功率滑块下探至 `1/1024` 与引闪前全 16 组状态同步。
  - 修复 **AD200 Pro II** 按 MENU 死机重启（BL 中间跳转缺陷）与图标重叠；修复 **X3 Pro** 第 15 项 KEY 点击 / 4 行 `1.1/1` 显示 / 顶栏裁切；修复 **X3** `1/1024 +0.x` 格式显示；解除 **V860III** 主控 HSS `1/128` 钳位至 `1/1024`；修复 **V860II / TT685** `1/1024 +0.3/+0.7` 重叠、RX 功率居中、`0-9` 组数字居中与 `[AR]/[ATK]` 倒字；**AD600** 改用 9px 中号数字字库居中组号，并对 2021 年后 G3-PCB 版 AD600BM/M 增加防砖红色警告。
- **X3 Type-C 手机悬浮引闪 & Android 协同 App（v1.0.1 -> v3.0.0）**：
  - 集成 X3 Type-C USB HID 亚毫秒触发协议与 Android 悬浮引闪 APK；迭代修复 Android 14 USB PendingIntent/FGS 崩溃，新增横竖屏双快门坐标、双阶段闪光同步延迟自动校准，并在 v2.0~v3.0 升级为 100% 原生 Kotlin UI，集成触发器管理与 Dream AI 修图工作流。
- **安全与法律文档补强**：强化非官方声明、`1.3/1` 烧机与高压安全提示及反倒卖声明。

### v1.0.0 初始版本与早期演进（2026-11-07 ~ 2026-11-26）

- **2026-11-07（`2a10c1f`）**：项目初始提交 —— Godox 固件研究工坊上线（可视化密钥工坊、基础多设备固件逆向与模拟环境）。
- **2026-11-11 ~ 2026-11-12（`3ad26b9` ~ `97767df`）**：新增 7 台设备支持（覆盖首批 13 台设备），Studio 首页重构为分步向导并加入交互动效、固件卡片缩略与 Nginx HTTPS 部署运维文档。
- **2026-11-18（`dc1d858` ~ `8dffb09`）**：发布 **`v1.0.0`**；许可证由 MIT 变更为 **GPL-3.0-or-later**，重建开源规范 README，新增法律声明与权利人 72 小时响应下架通道（`LEGAL.md`），清理自动反编译产物与临时目录并修正 GitHub Linguist 统计规则。
- **2026-11-25 ~ 2026-11-26（`04cd71f` ~ `6d2c8e5`）**：AD100 补齐 C.Fn KEY 菜单、X3-C 长按开密钥响一声、合并 AD200 Pro II 补丁架构（作者：`Priestess (@PriestessVFTS)`），并在 README 新增 QQ 交流群与二维码。

<div align="center">
<sub>如果这个项目对你有帮助，欢迎点个 ⭐ Star</sub>
</div>

[返回完整目录](#contents) · [返回本次更新](#whats-new)

</div>
