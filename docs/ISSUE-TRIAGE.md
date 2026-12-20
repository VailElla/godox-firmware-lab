# 问题整理

盘点日期：2026-12-20。以 [开放 Issues](https://github.com/shengmojiaogexing/godox-firmware-lab/issues?q=is%3Aissue+is%3Aopen) 的最新回复为准。这里把相关问题放在一起追踪；相近的设备或现象不代表同一个问题。

## 已有相关修复，待对应设备确认

| 记录 | 现象 | 当前状态 |
| --- | --- | --- |
| [#54](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/54) | X3 Pro S + AD200 Pro II：高速同步低功率档位显示异常 | [PR #52](https://github.com/shengmojiaogexing/godox-firmware-lab/pull/52) 已合入，离线回放通过；原报告组合尚无实机确认。显示正确与实际出光应分别记录。 |
| [#32](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/32) | X3 + Sony A7M4：M 档高速同步时不引闪 | 维护者已在原帖说明修复，尚未看到报告者的复测结果；与 #54 的档位显示问题分开追踪。 |
| [#36](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/36) | X3 Pro N + AD200 Pro II：造型灯色温无法调节 | 原帖记录了修复和 N 版离线验证；S 版的实机结果不替代 N 版复测。 |

## 故障反馈，仍需区分现象

| 记录 | 保留的追踪范围 |
| --- | --- |
| [#35](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/35) | X3 Pro O：原版模式闪一次后重启，以及线性 TTL 过曝。原帖已解释后者的一种兼容性原因；重启仍需确认，不按同一根因结案。 |
| [#48](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/48) | V480S：工坊擦除超时。报告者用官方工具完成一次更新，不代表工坊超时已解决；后续提到的主控组别限制也应单独记录。 |
| [#49](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/49) | 影器常亮灯控制异常。与已完成的支持请求 [#23](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/23) 相关，但不是重复功能请求；先确认具体型号、控制端和失效的操作。 |
| [#31](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/31) | 只有图片，尚无可复现描述。与 #32 的关系未确认，不归并。 |

## 功能、机型和资料请求

| 类别 | 记录 |
| --- | --- |
| 功率档位 | [#51](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/51)：V860II-N (G3) 的 1/1024 与 1.1/1。历史 [#29](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/29) 修复了其他异常，并明确这两档没有实现；保留 #51 追踪。 |
| 相机与控制兼容性 | [#50](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/50)：Sony A9 III 全域快门适配；[#13](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/13)：X5 Sony 版的机身控制；[#7](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/7)：更多常亮灯型号。 |
| 机型支持 | [#12](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/12)：TT685II-O；[#30](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/30)：V1mid S。两者型号和需求不同，分别保留。 |
| 资料查找 | [#58](https://github.com/shengmojiaogexing/godox-firmware-lab/issues/58)：AD600BM G3 的原厂固件来源询问。不要把其他主板版本或附件当作兼容依据。 |

更新状态时，优先在原 Issue 留下对应型号、版本和复测结论。没有相同的复现条件和故障证据时，不按重复问题关闭。不要提交原厂固件文件或设备的私密信息。
