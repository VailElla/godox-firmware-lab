# keypatch — 固件原位补丁与验证引擎（V9.1.2-r6）

> 本引擎为**非官方、非商业的个人开源互操作研究工具**，不收录、不分发任何原版固件。刷写第三方修改固件存在变砖、硬件损坏（尤其是高风险 `1.3/1` 娱乐超频档）及失去官方保修的风险，所有后果均由使用者自行承担。动手前请完整阅读 [`../DISCLAIMER.md`](../DISCLAIMER.md) 与 [`../LEGAL.md`](../LEGAL.md)。

`keypatch` 为全系 **125 款** Godox 闪光灯与引闪器/接收器提供**等长原位字节补丁**与**离线机器码验证**：
- **不改变原版固件长度**，自动处理裸 `.bin`、G3 V2.0 容器（MD5 重签）、ST DfuSe `.dfu`（CRC-32 重算）与 G1 `.fri`（Intel HEX/MD5 封装）；
- **核心能力**：独立菜单 `KEY (OFF / ON / AR)`、三层纵深抗重放（`12B SPECK-64/128` + 硬件白化 + 密钥频偏）、全系 16 分组（`A–F / 0–9`）、`1/1024..1/1..1.1/1` 功率扩展（10 款主力可选实验 `1/8192`，11 款主力可选高风险 `1.3/1` 娱乐超频）、X3 Type-C 手机直连触发、X3 Pro 常亮灯编程等；
- **原版固件只读不改**，妥善备份原版固件即可随时刷回。

---

## 一、目录与 9 大架构家族

| 目录 / 文件 | 职责 |
|---|---|
| `keypatch.py` | 命令行入口：`list` / `info` / `keygen` / `patch` / `patch-all` / `verify` |
| `devices/__init__.py` | 125 款设备注册表与统一元数据导出（CLI 与 Studio 共用） |
| `devices/<id>.py` | 各机型补丁规格与验证模块（接口规范见 [`INTERFACE.md`](INTERFACE.md)） |
| `families/` | 9 大硬件家族共享引擎：`x3_family`、`x3pro_family`、`cm4_proii`、`cm4_v100`、`cm0_flash`、`cm0_speedlite`、`cm0_dfuse`、`trigger_cm0_m4`、`g1_fri` |
| `antireplay.py` | 三层抗重放核心（NSA SPECK-64/128 + Thumb-1 88B 生成器 + 独立自检） |
| `ext_8192.py` | 10 款主力 `1/8192` 实验超低功率 & 11 款主力 `1.3/1` 娱乐超频扩展引擎 |
| `container.py` / `dfuse.py` / `fri.py` | G3 V2.0 容器、ST DfuSe `.dfu` 与 G1 `.fri` 容器编解码 |
| `selftest.py` | 全注册表或指定机型的多选项变体严格回归自检 |
| [`verify_x3pro_scan.py`](verify_x3pro_scan.py) | X3 Pro 五个版本的[频道扫描回归与复现方法](../docs/X3Pro频道扫描.md) |
| [群拍、高速同步与 Direct EV TTL](../docs/SHOOT.md) | 98 个发射端的菜单入口、X5 同步、低功率边界和离线验证命令 |

---

## 二、命令行速查

```bash
# 1. 查看已注册设备与原版固件就绪状态
python keypatch/keypatch.py list

# 2. 查看单台设备详情、原版 SHA-256、机内开关与可选参数
python keypatch/keypatch.py info --device x3c
python keypatch/keypatch.py info --device ad100proii

# 3. 生成合法 16 位私有密钥（自动避开 100 个原版同步字与保留字）
python keypatch/keypatch.py keygen
python keypatch/keypatch.py keygen --passphrase "你的专属口令"

# 4. 单台打补丁并执行离线验证（默认输出到 keypatch/out/）
python keypatch/keypatch.py patch --device x3c --key 0xD798 --verify
python keypatch/keypatch.py patch --device ad200 --key 0xD798 --verify

# 5. 开启可选高级参数示例
#    - 三个系列的单组操作均默认关闭。将 --device 换成对应卡口的设备 ID。
#    - X3 Pro 单组同屏调节（x3pros / x3pro / x3pron / x3prof / x3proo，C 版为 x3pro）
python keypatch/keypatch.py patch --device x3pro --key 0xD798 --opt group_controls=true --verify
#    - V100 主控 Gr 选组与单组调节（v100s / v100c / v100n / v100f / v100o）
python keypatch/keypatch.py patch --device v100n --key 0xD798 --opt tx_gr_scroll=true --verify
#    - iT30Pro 主控 Gr 九宫格、四槽预设和单组遥控（it30pros / it30proc / it30pron / it30prof / it30proo / it30prol）
python keypatch/keypatch.py patch --device it30prol --key 0xD798 --opt tx_gr_scroll=true --verify
#    - 独立 128-bit AR 安全密钥（推荐开启抗重放时全套设备共用，彻底杜绝 16-bit 密钥离线穷举）
python keypatch/keypatch.py patch --device x3c --key 0xD798 --ar-secret "你的独立口令或32位HEX" --verify
#    - 从 txt 文件派生 AR 密钥（SHA-256 文件原始字节前 128 位；也可把短口令写进 txt 后自动填入）
python keypatch/keypatch.py ar-from-file "口令.txt"
python keypatch/keypatch.py patch --device x3c --key 0xD798 --ar-secret-file "口令.txt" --verify
#    - 自定义最低 / 最高功率范围（如回原厂下限 1/512 或选实验档，最高止步原厂 1/1 关闭超频）
#      X3 / X3 Pro 原版最低 1/512 对应 stock。X2T / XPro II 的 1/512 对应 512。
#      min_power 可选：stock(1/512 原厂) / 1024(默认) / 2048 / 4096 / 8192(实验·高风险)
python keypatch/keypatch.py patch --device x3c --key 0xD798 --opt min_power=stock --opt overdrive_level=off --verify
#    - 8 槽位预设 P1-P8（X3 系列默认开；不想要预设页/快捷栏时关掉，设置菜单回到原厂布局）
python keypatch/keypatch.py patch --device x3s --key 0xD798 --opt preset=false --verify
#    - 实验性 1/8192 超低功率（高风险：支持 X3×6 / AD100Pro / AD200Pro / AD200A / AD200ProII 普通 M / AD200 v1；遇黑屏发热立即拔电池断电）
python keypatch/keypatch.py patch --device ad200 --key 0xD798 --opt unlock_8192=true --verify
#    - 娱乐超频 1.3/1（高风险：仅作娱乐测试，严禁高频连闪，烧机自负；支持上述机型）
python keypatch/keypatch.py patch --device ad200 --key 0xD798 --opt overdrive_level=1.3 --verify
#    - 多机位开启 AR 抗重放时，为副引闪器分配独立 TX_ID (1..3)
python keypatch/keypatch.py patch --device x3s --key 0xD798 --opt tx_id=1 --verify
#    - 关闭 X3-S 设备信息页电量行（Battery: NN%）；默认开启，关闭后产物名带 _nobatt 后缀，
#      且与「该功能从未存在」逐字节一致（注入区全 0xFF、三个挂载点还原原厂字节）
python keypatch/keypatch.py patch --device x3s --key 0xD798 --opt devinfo_batt=false --verify

# 6. 为同一把密钥批量生成全部已就绪设备的固件
python keypatch/keypatch.py patch-all --key 0xD798 --verify

# 7. 运行内核与全系回归自检
python keypatch/antireplay.py
python keypatch/selftest.py --key 0xD798 --test-options --strict

# 8. 只对指定硬件版本执行严格自检，可重复传入 --device
python keypatch/selftest.py --strict --test-options --device ad200 --device ad200a --device ad200proii_mask --device v100s --device v860iiis --device it30pros --device x3pros --device x2ts --device x2ts_v1
```

> **离线验证环境说明**：若当前 Python 环境安装了 `unicorn`（推荐，Windows 下可通过 `tools\setup.ps1` 自动配置便携环境），`--verify` 会执行真实 ARM/AVR 机器码仿真验证；若在未安装 `unicorn` 的系统 Python 环境下运行，验证器会自动降级为静态字节/容器校验并给出提示，不会异常崩溃。

---

## 三、刷写与救砖注意事项

1. **核对硬件版本与工具**：
   - `.bin` / G3 容器使用官方 **Godox G3**；`.dfu` 使用官方 **Godox G2**（或 ST DfuSe）；`.fri` 使用官方 **Godox G1**。
   - 严禁跨卡口或跨硬件版本混刷（特别注意区分 `x2ts` Z01 与 `x2ts_v1` 标准版、`ad200` 与 `ad200a`、`ad200_v1`）。
   - **AD600M / AD600BM 一代红线**：仅支持 **Godox G1 可识别的老主板**；若仅 G3 识别（2021 后新主板且官方未公开固件），**严禁刷入任何固件**，否则无法回滚救砖。
2. **成套同密钥**：参与联动的引闪器与闪光灯必须刷入**同一把 16 位密钥**；开启 `AR` 抗重放时两端需同时切至 `AR` 档。
3. **通用回滚与救砖**：
   - 刷机前务必妥善保存官方原版固件备份；
   - 常规 Bootloader 救砖：关机后按住机身组合键（如旋转拨轮键 / `MENU` / `MODE` 视机型而定）插 USB 连电脑，待官方升级工具识别 Bootloader 后刷回原版固件即可。各机型具体细节见对应 `devices/<id>/README.md`。
