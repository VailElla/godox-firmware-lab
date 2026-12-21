# Godox AD600/AD600B (V2.6) — G1 `.fri` 私有密钥补丁档案

## 1. 固件与容器身份

- **设备 ID**：`ad600`
- **设备类型**：`flash`（闪光灯）
- **官方固件文件**：`devices/ad600/firmware/AD600_V2.6.fri`
- **`.fri` 文件长度**：输入 152,154 字节，输出 154,854 字节
- **`.fri` SHA-256**：`2fc705b51231f3d3305272c7c5c4defefe2eebcf111c4a1afb015dd776571f47`
- **容器头型号 / 标志**：`AD600` / `arch_flag=1`（ATxmega64/32 系列（<=64 KiB Flash））
- **展开 AVR 镜像长度**：54,078 字节（输入），55,038 字节（输出），基址 `0x00000`
- **容器编解码**：整文件按 4 字节循环右移 `ROR8(plain[i], (2, 3, 4, 5)[i % 4])`，明文结构为 `15B 型号 + 1B arch_flag + 16B MD5(ihex) + 大写 CRLF Intel HEX`（见 `keypatch/fri.py`）。

## 2. 射频同步字函数定位

| 项目 | 地址 / 值 |
|---|---|
| `rf_set_id(uint8_t id)` | `0x09A18..0x09A4B`（52 B）|
| `__udivmodhi4`（ROM 除法） | `0x0C32A` |
| `CC2500_WriteReg(reg=r24, val=r22)` | `0x096E6` |
| `CC2500_WriteCmd(cmd=r24)` | `0x09668` |
| `delay_us(us=r25:r24)` | `0x094F2` |
| `ID` SRAM 地址 | `0x337E` |
| 现行 KEY 独立存储 | `0x340B` |

## 3. C.Fn 设置

本版使用独立 KEY 行。LIGHT 保持背光功能。第 4 页在 KEY 下方增加 TTL。AUT 为自动接收，按本组消息选择。STD 仅按标准读数工作。首次使用、旧记录或复位进入 AUT。单独的 RX 行保留原用途。 与无线频道及 ID 分开保存。请勿沿用旧说明中用背光状态切换的步骤。

## 4. 手动范围

原有手动范围为 1/1 至 1/256。选择已有低功率扩展的构建时，可用下限为 1/1024。收到更低的有效请求时在本机下限停住，关闭帧保持关闭。未新增灯头驱动表或改变保护。详见[接收限制、回退和验证](controls/README.md)。

## 5. 验证方式

运行 `python keypatch/verify_ad600_receive.py -v`。保留同版输入用于回退。升级器兼容性和实际灯头表现尚待实测。

模块 `verify()` 通过纯标准库 `fri.py` 容器校验 + 逐字节差异审计 + 内置 ATxmega AVR 指令级解释器 `AvrEmu` 真机码执行，验证 KEY-ON、KEY-OFF（走固件自身 ROM `__udivmodhi4`）、原版 5 步序列自证以及开关即时生效/读者屏蔽/EEPROM 持久化全链路。
