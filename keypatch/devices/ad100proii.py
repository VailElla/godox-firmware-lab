# -*- coding: utf-8 -*-
"""Godox AD100Pro II（原版 ``AD100ProII_RF433V1_07``）—— 私有密钥（CC2500 16 位同步字）
补丁 + 第 14 项菜单注入（候选 A，见 ``devices/ad100proii/docs/05_ui_recon.md`` §3）。

== 私有密钥 ==

原理（与 AD200Pro II、AD300Pro II 同构）：原版同步字函数是

```c
sync = 50024 / (id + 1);
CC2500_WriteReg(4, sync >> 8);   // SYNC1
CC2500_WriteReg(5, sync & 0xFF); // SYNC0
```

本模块把「装载 50024 + 除以 (id+1)」替换成「装载 KEY + 与 (id & 0x7F) 异或」，即

```c
sync = KEY ^ (id & 0x7F);
```

两处补丁都在原函数体内、等长替换，不新增代码洞。

| 位置 | 原版 | 补丁后 | 长度 |
|---|---|---|---|
| `0x08016BB8` | `movw r4, #0xC368`（50024） | `movw r4, #KEY` | 4 B |
| `0x08016BD2` | `adds r6, #1` + `udiv r4, r4, r6` | `ubfx r6, r6, #0, #7` + `eors r4, r6` | 6 B |

== 第 14 项菜单（v2：点击循环切换 + 值标签，不进子页面）==

真机结论（v1）：第 14 行显示/DOWN 选中均正常，但**点击无反应**。根因：菜单点击分发器
（0x080169F2，菜单页分支 0x08016A4E）对选中行只有三个硬编码出口——行 0→funnel(4)、
行 11→funnel(7)、行 12→funnel(5)，**其余行（1..10 与 13）落到 0x08016A82 只翻转
val_mode 标志**，从不调用激活漏斗 → v1 的 P4 陷阱（idx==13）永远不触发。

v2 方案（原版 Type 项同款"值循环"思路，每点击一次循环切换）：

| 点 | VA | 原版字节 | 补丁后 |
|---|---|---|---|
| P1 | `0x0800DC14` | `0C 2D`（`cmp r5,#0xC`） | `0D 2D`（DOWN 键钳位 12→13） |
| P1b | `0x08016A58` | `0C 28`（`cmp r0,#0xC`） | `0D 28`（点击分发器行 13 改道 row-12 的 funnel(5) 路径） |
| P2 | `0x0802F998` | `E3 F7 FC FA`（`bl 0x08012F94`） | `bl tail_menu14_build` |
| P3 | `0x08012F94` | `F8 B5 04 46`（push+mov r4,r0） | `b.w tail_refresh14` |
| P4 | `0x0800F104` | `70 B5 04 46`（push+mov r4,r0） | `b.w tail_activate14` |
| S1 | `0x08016BD2` | `76 1C B4 FB F6 F4`（adds r6,#1 / udiv） | `b.w tail_sync_dispatch` + nop |

- tail_activate14（P4）：funnel(5) 且 cur_page==2 且 sel_row==13 → 调 tail_click14
  （状态字节 0x200005A0 循环 关0→开1→抗重放2→关，清 val_mode，刷新值标签文本）
  后直接返回（不销毁菜单页）；其余全部透明转发（行 12 的 funnel(5) 照常建设备信息页）。
- tail_menu14_build（P2）：追加第 14 行 **四件套**（行/图标/标题/值标签），值标签
  x=0xEE、y=623、63×25，挂 ASCII 字体 0x0803B1D4，文本按状态字节取 "OFF"/"ON"/"AR"。
- tail_refresh14（P3）：idx==13 时对行 14 施加高亮并同步值标签文本/字体。
- tail_sync_dispatch（S1）：按状态字节分支——0（关）→ adds/udiv 走原版算法
  50024/(ID+1)；1/2（开/抗重放）→ KEY^(ID&0x7F)（KEY 存尾部数据区 word，apply 时写入）。
  开机 RAM 清零 → 状态默认 0 = 原版算法，与 EEPROM 无关保持一致。
  **阶段划分：抗重放（状态 2）本阶段行为 = 开（同 KEY 算法），值标签显示 AR；
  完整 SPECK-64/128 双发为下一轮**（可移植 AD200 的 antireplay.emit_speck64_128_thumb1）。

== KEY 三态掉电持久化（12_persistence.md §8，修复「重启回关」）==

三态值 0/1/2 存 EEPROM 影子块 +0x1D（RAM 0x20000A01，pack 不写/boot 不读/diff 不比/
全镜像零字面量引用的唯一自由字节），两个触点：

| 点 | VA | 原版字节 | 补丁后 |
|---|---|---|---|
| K1 | `tail_click14` 内部追加 | （不改原版指令） | `strb state,[0x20000A01]` + `bl 0x0801676C`(pack_fill) + `bl 0x08016738`(commit) |
| K2 | `0x08015C22` | `9c f8 1a 00`（`ldrb.w r0,[ip,#0x1a]`） | `b.w tail_restore_key` |

- K1 照原版 UI 立即保存范式（0x08011968/0x0801491A 同款调用对）：pack_fill 重建影子块
  32B 但唯独不写 +0x1D（刚写的状态保留），commit 走页环写 Flash（自带临界区+读回校验）。
- K2 尾钩（0x08015C22 是 4B 槽、指令边界、无分支入点，已扫描确认）：读 0x20000A01 →
  钳 ≤2（>2 归 0，覆盖首刷垃圾值）→ 写 0x200005A0 → 重放 `ldrb.w r0,[ip,#0x1a]` →
  `b.w 0x08015C26` 回原流（ip=r12 与 r2=0x20000034 均不受影响；下一条 strb 不依赖标志位）。
  时序：K2 在 boot 解包 0x08015BC0 内联校验段生效，早于 APPLY_A（0x0802C11E）与首次 sync。
- 首刷/无有效页：boot 走 0x08015ED2 路径跳过解包（K2 不执行），状态回落 0（关），
  与未打补丁默认一致；该次立即保存把 0 写进 +0x1D，之后恢复正常。

尾部代码镜像在 ``0x08065000..0x08066000``（原镜像 0x0806328C 处结束，其余补 0xFF 延长；
延长镜像可刷、尾部代码可执行两项机制均已真机验证，本版为第四次延长：OD11 尾部段落位
0x08065B00..0x08065F28，``TAIL_END`` 0x08065C00 -> 0x08066000）。

== 1.1/1 安全满放档 OD11（14_overdrive_11.md §6 八站点方案，实施版）==

运行字节 ``OD11_FLAG = 0x200005AA``（0x20000500..0x20000600 池全镜像零字面量引用已复验）。
**8 个**新钩子站点（第六轮撤除 P9 "+"-锚点 cave 后回归八站点）+ 尾部代码 ~500B：

| 站点 | VA | 原字节 | 钩子 |
|---|---|---|---|
| P1 | 0x08015FEC | ldr r3,[pc,#0x2C]+ldrb（0b4b 1b7b） | b.w od11_scale：能量函数入口；OD11 且 mode&3!=1 时 d×8/5 + cap 5500→9000（movw #0x2328），否则复刻前 4B 回 0x08015FF0（原 44B 区+池逐字节不变） |
| P2 | 0x0800DA58 | F_A push.w（2de9 f05f） | b.w od11_dec：OD11 且 val==0 → 清 OD11+重绘+bx lr（减弱一步=回 1/1）；val!=0 → 归一化清 OD11 回原版 |
| P3 | 0x080112E8 | F_F push.w | b.w od11_inc：val==0 且 !OD11 → 置 OD11+重绘+bx lr；val==0 且 OD11 → 维持；val!=0 → 清 OD11 回原版 |
| P4..P7 | 0x08014C92/CBA/16314/16340 | cmp+beq / cmp+strb 对 | b.w rf_od11_g1/g2/j1/j2：r2==0xFE 且非 HSS → 变量=0 + OD11=1（g2 直写绕过 [117] 0x14 下限）；其余码（含 0xFF TTL 与 HSS 0xFE）清 OD11 后逐指令复刻原版对（F_J 阈值用 1/1024 新饱和值 0x64，承接原 A10/A12） |
| P8 | 0x08013990 | cmp r0,#0+beq（0028 7ed0） | b.w od11_disp：r0==0（整档）且 r5==100（val=0）且 OD11 → **"1.1/1"**：分子（+0x90）set_text "1.1"（尾部数据区 STR_OD11_NUM11_VA）+ 换字库 0x0804C990（'1' bh21 = 与原版分子同高，且含 '.'；本就用 "1024"，零改动纯引用）+ set_pos(0x4B,0x40)，**显式 hide "+"**（+0xA0；本分支绕过原版 0x08013A92 的 "+"-hide），slash(+0x98) 0x78/0x40、分母(+0x94) 0x8C/0x3F，子标签(+0x9C) 置空，b.w 0x08013AA6；退出路径 bl od11_num_restore 复原（分子文本/字库/位置 + slash/分母坐标）；其余逐指令复刻 |

第六轮真机反馈修订（15_fix_history.md）：**P9 "+"-锚点 cave 连同第四~五轮为 "+" 建立的
全部机制（plus_anchor 分流段、独立单字形 '+' 字体 lv_font_t/fmt/cmap/gdsc/位图、PLUS_* 常量与
断言）整体撤除**，0x08013ACA 的 18B 恢复原版字节、填充带 0x0806328C..0x08065000 回归全 0xFF；
原版 align_to（0x08013ADC）恢复每次都执行（其对象 "+" 在我们分支已被显式 hide，视觉无影响）。


持久化位域扩展：EEPROM 影子块 +0x1D = ``KEY三态&3 | OD11<<2``（合法 0..6；>6 垃圾双双归 0），
K1 写侧 ``tail_click14`` 读 OD11_FLAG orr 位 2，K2 ``tail_restore_key`` 解码同步（bit2 → OD11_FLAG）。
显示 **"1.1/1"**（第六轮 15 号修复历史 R6修订，取代第二~五轮的 "1.1/1" → "1+/1" 系列）：
分子 label（显示结构 +0x90 槽）**文本改成 "1.1"**（尾部数据区 4B 追加，STR_OD11_NUM11_VA
@0x08065458；原数据区 24B → 28B）+ ATTR774 换字库 **0x0804C990**（该字库本是 W-D 用于
"1024" 的小字库：`'1'` bh21 与原版分子 0x0804B0AC 同高、含 `.`，"1.1" 宽 39.7px —— 零改动、
纯引用）+ set_pos(0x4B,0x40)；**显式 LVG_HIDE([r4+0xA0])**（本分支 b.w 0x08013AA6 会绕过
原版 0x08013A92 的 "+"-hide，不 hide 则从分档位（工厂显示 "+0.x"）切到 1.1/1 后 "+" 残留）；
slash（+0x98）0x78/0x40、分母（+0x94）0x8C/0x3F，子标签（+0x9C）置空串 0x08013D44，
b.w 0x08013AA6 继续原版 band 定尺寸。布局：分子 75..114.7、slash 120..137.6、
分母 140..176.6 < 320 ✓。退出 od11_num_restore：分子 set_text 回原版 "1"（0x0802EC40）
+ 字库 0x0804B0AC + (0x4B,0x40)，slash (0x5C,0x40)、分母 (0x6D,0x3F)（原版位）；
**"+" 全程零改动**（字库/坐标都不碰，原版每次自行 align，"其他档位保持原版样式"由此天然成立）。
Type=0 十进制路径 v1 不动（OD11 时显示 "10.0"）。HSS/Multi 排除：scale 洞 mode&3==1 整体早退
+ F_A/F_F 入口归一化。

== 功率下限解锁 1/1024（14 号 §10 合流增量终值 + 11 号 §8/§10/§11）==

在 1/512（§8 v2）基础上按 14 号 §10 定稿合流（对原版镜像直接取 0x64 终值）：
钳位/门禁/TTL 退出默认 0x64（F_J 两处 cmp 阈值 0x08016314/0x08016340 由 P6/P7 洞内
复刻指令承接）、**W-A** F_I [117] 白名单 40B 原位重写为算术判据（合法集 {0x14+10k |
k=0..8} 含 0x5A/0x64，0x08015C7E..83 死代码区经全镜像扫描证实可覆盖）、**W-B** S3 取串
0x08013AF4 `add.w lsl#2` → `ldr.w r2,[r1,r0,lsl#2]`（编码按原镜像同构实例 0x0800C5D4
`54f82020` 实证，doc §10.2 hex f8b1 0000 解码非法已勘误）+ **W-C** 尾部 12×4B 分母
指针表（idx0="1024"…idx10="1"+守卫空串 @0x08065460/0x08065490）+ **W-D** 分母字库切换
站点 0x08013AA6 4B 洞（"1024" 146.5px 溢出 band1 箱宽 136px → 1024 档换子标签字库
0x0804C990，0x200005AB 缓存去抖，cave 复刻 B17 cmp r5,#0x27+bhi）。
val=0x64 → R[0]=28 → 1/1024，t0.1 = 1/28571；val=0x5B..0x63 → 分母 "1024" + 子标签
0.9..0.1（2^ceil(val/10) 原版公式自然延伸，与 X3 系 0x5B..0x63 格式约定一致）；
0xFE/0xFF 特殊码：0xFF TTL 原版放行语义不变（RF 洞逐指令复刻），0xFE 由 OD11 RF 钩子
在进钳位前截获转 1.1/1，不落 val 域；0x5B..0x64 经 B14 新门禁放行为合法功率码。

== 主屏顶部 KEY 色块徽标（13_topbar_badge.md §6 样式定稿）==

单 label 胶囊（TOP_MID(0,6)，radius16/PAD_H8/PAD_V5/BG_OPA255，ASCII 字体 0x0803B1D4），
状态读三态运行字节 0x200005A0：0=隐藏、1="KEY"+金 0x00FD9F0A 黑字、2="AR"+青 0x0000E5FF 黑字
（>2 钳 0）。两个补丁点共 14 B 原版改写：

| 点 | VA | 原版字节 | 补丁后 |
|---|---|---|---|
| C1 | `0x0802EECA` | `60 68 bd e8 f8 43 fb f7 ea bc`（10B 构建尾） | `b.w badge_create` + 3×nop（原 10B 移入 badge_create 尾重植） |
| T1 | `0x0802C1D2` | `e8 f7 e7 fa`（bl 0x080147A4） | `bl badge_poll`（poll 尾 b.w 补回分发器） |

徽标 4 码段 + 1 保留槽 @0x08065600..0x08065A91（create/style/apply/poll，槽位定址）：
create 建句柄入 0x200005A4 + 状态缓存预置 0xFF + 首帧 apply；apply 读状态 + 0x200005A8
缓存去抖（同态零 LVGL 写）；poll 守卫 cur_page==1 且句柄非 0。
**第五轮（15 号修复历史 R5 §1）：按用户要求取消色块闪烁并删除全部呼吸代码** —— 原
该段（帧计数器三角波 + uptime 停止阈值 + 不透明度缓存）连同其常量/调用/
断言一并删除，0x08065900 槽清为 NOP 保留；BG_OPA=255 由 badge_style 一次性下发、
apply 不再写任何不透明度 → 状态 1/2 常亮、状态 0 隐藏。
PAD_BOTTOM/RIGHT（prop 0x11/0x13）无薄包装，直调公共实现 0x0802A45E(obj,prop,value,
selector=0)（反汇编实证 r3=style selector 透传）。

== 功率下限解锁（11_power_unlock_512.md v2 §8 + §10/§11 显示勘误，已并入上方 1/1024 合流终值）==

能量链路：查表值 = R[0x64-val]，厂家已在 flash 放好 101 项全量能量表 R @0x08032AAE
（R[20..100] ≡ 现行 81 项表 table1 逐字节相等，R[0..19] 为厂家弱端延伸）。
方案（合流后终值见上节）：钳位 0x50→0x64 + 显示层（B14/B15/B15b 补偿 NOP + §11 无线分数字屏
B16/B18 + W-D 洞承接 B17）+ 索引基 rsb 0x50→0x64（2 处）
+ 表基址 literal 改指 R（3 处）+ F_D2 主路径 ldr imm（1 处）
+ F_D2 备用曲线分支 14 B 等长重写（settings[+1]==1 时 subs/bcc 补偿，弱端回主表 R）
+ F_F 退出 TTL 默认 0x5A（可选 #28）——**表数据零字节改动、零代码洞**。
val=0x5A → R[10]=32 = 厂家标定 1.0（1/512）；HSS M 同步扩展，出厂默认值不变。
与三态菜单/K2 持久化零交叠（F_I 两处 0x08015C58/5C 距 K2 返回点 0x08015C26 独立；
0x0800F100 literal 与 P4 改写区 0x0800F104 相邻不重叠），Unicorn boot 全流程共存验证。

第 14 行标题/图标均为固定单语：标题 "KEY"（ASCII），图标字符复制原图标表首项
4 B UTF-8（``EE A4 8C 00``），图标颜色复制原颜色表首项 0x00009DFF——零字库风险。
状态字节 0x200005A0 与句柄池 0x2000059C（值标签）同池选址：0x20000500..0x20000600
全镜像零字面量引用（比 v1 的 0x20000590 池更强的静态证据）+ Unicorn 限域写观察。

输出镜像长度从 357004 B 延长到 ``IMAGE_OUT_SIZE``（0x5A000 = 368640 B，第四次延长），
``DEVICE["out_size"]`` 声明给 selftest / CLI 使用。

== 文件结构导航（按行序）==

| 区间 | 内容 |
|---|---|
| 183-575 | 常量：菜单 14 项 / 三态持久化 / 徽标样式 / 1-1024 / OD11 / 补丁点表 |
| 394 / 468 / 552 | `OD11_PATCH_SITES`（8 站点）/ `POWER_PATCH_SITES`（27 处）/ `PATCH_SITES`（同步字 2 处） |
| 576-616 | `DEVICE` 字典（selftest / CLI 入口） |
| 617-800 | Thumb-2 机器码编码原语 |
| 801-1840 | 尾部汇编器 `_Fn` 与各段生成器（menu14 / sync / restore_key / OD11 七段 / badge 四段） |
| 1857-2072 | `_build_tail`：尾部布局、填充带、数据区 |
| 2168-2283 | `apply`：定长补丁 + 尾部落盘（纯函数，<1 ms） |
| 2284-4546 | 断言：静态回读 → Unicorn 行为级（menu14 / boot 持久化 / 功率 / 显示 / OD11 / 徽标） |
| 4547- | `verify`：断言汇总（75 项，约 7.2 s，热点是 `boot_unpack`） |

> 与上游实现的差异、缺陷与提交准备见 `docs/UPSTREAM-ALIGN.md`；
> 各轮修复规格见 `devices/ad100proii/docs/04..18`。
"""
from __future__ import annotations

import hashlib
import os
import struct

BASE = 0x0800C000
IMAGE_SIZE = 357004
IMAGE_SHA256 = "5dd2dd434e0ca531a57fd5ad397a9de1cf4e8acf2374aa6bfc5d7fed17c135dc"

# ---------------------------------------------------------------- 第 14 项菜单常量

TAIL_BASE = 0x08065000        # 尾部代码/数据镜像起点（0xFF 延长区内）
TAIL_END = 0x08066000         # 镜像延长终点（OD11 实施：0x08065C00 -> 0x08066000，第四次延长）
IMAGE_OUT_SIZE = TAIL_END - BASE          # 0x5A000 = 368640 B
TAIL_DATA_VA = 0x08065440     # 尾部数据区（字符串），代码段必须结束于此之前（K1 位域扩展后菜单段增长，0x08065400 -> 0x08065440）
STR_ICON14_VA = TAIL_DATA_VA            # 图标字符 EE A4 8C 00
STR_TITLE14_VA = TAIL_DATA_VA + 4       # "KEY"
STR_OFF_VA = TAIL_DATA_VA + 8           # "OFF"
STR_ON_VA = TAIL_DATA_VA + 12           # "ON"
STR_AR_VA = TAIL_DATA_VA + 16           # "AR"
KEY_WORD_VA = TAIL_DATA_VA + 20         # .word KEY（apply 时按密钥写入）
STR_OD11_NUM11_VA = TAIL_DATA_VA + 24   # 第六轮："1.1"（4B：31 2E 31 00；数据区 24B -> 28B）
STR_OD11_NUM11 = b"1.1\x00"

POOL_ROW14 = 0x20000590       # 尾部句柄池：行14 / 图标14 / 标题14 / 值标签14（+0/+4/+8/+12）
POOL_ICON14 = 0x20000594
POOL_TITLE14 = 0x20000598
POOL_VAL14 = 0x2000059C
STATE_BYTE = 0x200005A0       # 第 14 项三态字节：0=关 1=开 2=抗重放（RAM 默认 0=关）

# ---- KEY 三态持久化常量（12_persistence.md §8） ----
SHADOW_BASE = 0x200009E4      # EEPROM 影子块基址（32B，Flash 页镜像）
SHADOW_FREE_OFF = 0x1D        # 唯一自由字节偏移（pack 不写/boot 不读/diff 不比）
KEY_PERSIST_ADDR = 0x20000A01  # = SHADOW_BASE + SHADOW_FREE_OFF，三态值落盘位
PACK_FILL_FN = 0x0801676C     # pack_fill：live → 重建影子块 32B（不写 +0x1D）
COMMIT_FN = 0x08016738        # commit：页环写 Flash（临界区+读回校验，原版立即保存范式）
K2_HOOK_SITE = 0x08015C22     # boot 解包内联校验段 4B 槽（指令边界，无分支入点）
K2_RESUME = 0x08015C26        # K2 重放后回原流的汇合点（strb r0,[r2=0x20000034]）
K2_ORIG_BYTES = bytes.fromhex("9cf81a00")  # ldrb.w r0,[ip,#0x1a]（影子块 +0x1A 读出）
FLASH_ERASE_FN = 0x0800E444   # Flash 整区擦除（Unicorn 桩）
FLASH_PROG_FN = 0x0800E67C    # Flash 页编程（Unicorn 桩）
FLASH_DELAY_FN = 0x0801AAEC   # 首刷路径延时（Unicorn 桩）
PAGE_STRUCT = 0x200003E8      # 页面结构体基址（所有页面构建函数的 r0 实参）
RAM_CUR_PAGE = 0x200002EC     # 当前页面 id（byte）
RAM_PREV_PAGE = 0x200002ED
RAM_SEL_ROW = 0x200002EE      # 菜单选中行索引
RAM_VAL_MODE = 0x200002F0     # 值调节模式标志
RAM_REDRAW = 0x2000011B       # 重绘请求标志

P1_DOWN_CLAMP = 0x0800DC14    # DOWN 键钳位 cmp r5,#0xC
P1B_MENU_DISPATCH = 0x08016A58  # 菜单点击分发器 cmp r0,#0xC（行12 出口 → 行13 改道）
P2_BUILD_TAIL_BL = 0x0802F998  # 构建尾部 bl 0x08012F94
P3_REFRESH_ENTRY = 0x08012F94  # 刷新总控入口
P4_FUNNEL_ENTRY = 0x0800F104   # 激活漏斗入口
S1_SYNC_DIV = 0x08016BD2       # sync_writer adds r6,#1 / udiv（→ 尾部三态 dispatch）
# RF1 = Sub / 外部模块同步字（0x0800CEAC），与 RF2(sync_writer) 逻辑同构、寄存器角色镜像对称：
# 原版 `movw r6,#0xC368 / adds r4,#1 / udiv r4,r6,r4`（被除数 r6、id r4）。全镜像仅两处
# movw#0xC368，另一处即 0x08016BB8。2026-12-06 补覆盖（上游 cm4_proii 同时覆盖 sync1/sync2）。
# ★ 实扫调用面：该函数有 3 个活跃调用点 0x0800D79E / 0x0800D7E2 / 0x0800E89A
#   （均 `ldrb r0,[rX,#0x12]` 取 RF 配置块 id 后直调），0x0800D7C6..D7E2 正是 433 通道
#   「地址/ID 变化 → 重写同步字」的配置循环 → RF1 路径真机是活的。
#   ★ 本镜像基址是 0x0800C000（不是 0），按 0 做全镜像扫描会漏掉全部调用点。
#   关 KEY 后 RF1 停在私有同步字 → 见 docs/20_keyoff_resync.md。
S2_SYNC_MOVW = 0x0800CEB0      # RF1 `movw r6,#0xC368`（保持原版：关态直接用它跑原版算法）
S2_SYNC_DIV = 0x0800CECA       # RF1 `adds r4,#1 / udiv r4,r6,r4`（6B → b.w sync1_dispatch + nop）
SYNC1_RESUME = 0x0800CED0      # RF1 udiv 之后第一条指令（两条路径汇合点）
RF1_SYNC_FN = 0x0800CEAC       # void sync1(uint8_t id)：RF1 同步字全流程（SIDLE→写 SYNC1/0→SCAL→SRX）
RF_ID_ADDR = 0x200009BE        # 0x200009AC+0x12：原版 RF 配置块的通道 ID 字节（4 处 RF2 调用点
                               # 与 0x0800E89A 的 RF1 调用点同源：均 ldrb r0,[rX,#0x12] 后直调）
RESYNC_VA = 0x08065930         # 同步字即时重下发段（接 sync1_dispatch(0x..900..92C) 之后）
REFRESH_BODY = 0x08012F98      # 刷新函数 prologue 之后
FUNNEL_BODY = 0x0800F108       # 漏斗销毁序列起点
SYNC_RESUME = 0x08016BD8       # udiv 之后第一条指令（两条路径的共同汇合点）
MENU_BUILD_FN = 0x0802EEFD     # 菜单页构建函数（page 2）
REFRESH_FN = 0x08012F94
CLICK_DISPATCH_INNER = 0x08016A4E  # 菜单点击分发器 sel_row 分支段（根因证据，见 08 v2）

# ---- 主屏顶部 KEY 色块徽标（13_topbar_badge.md §6 样式定稿；单 label + 按状态切 bg/文本） ----
C1_BADGE_SITE = 0x0802EECA     # 主屏构建尾钩：10B（ldr r0,[r4,#4]+pop.w{r3..r8,sb,lr}+b.w invalidate）
C1_BADGE_ORIG = bytes.fromhex("6068bde8f843fbf7eabc")
T1_BADGE_SITE = 0x0802C1D2     # 主循环每 tick UI 入口：bl 0x080147A4（原版字节 e8 f7 e7 fa）
T1_BADGE_ORIG = bytes.fromhex("e8f7e7fa")
MAIN_BUILD_FN = 0x0802E34C     # 主屏构建函数（page 1，r0 = 0x200003E8）
REDRAW_DISPATCH = 0x080147A4   # 每 tick 重绘分发器（poll 尾补回调用）
LVG_INVALIDATE = 0x0802A8A8    # lv_obj_invalidate（C1 原 tail 跳转目标，badge_create 尾重植）
MAIN_REFRESH_FN = 0x08012BEC   # 主屏刷新函数（构建尾 bl； Unicorn 验证打桩）

BADGE_CREATE_VA = 0x08065600   # 徽标槽位（13 号文档 §5.1 定稿布局）
BADGE_STYLE_VA = 0x08065700
BADGE_APPLY_VA = 0x08065800
BADGE_RESERVED_VA = 0x08065900  # 256 B 槽：0x..900..930 = sync1_dispatch（RF1 三态分发，
                                # 由 0x0800CECA 的 b.w 跳入）；0x..930..950 = resync_rf
                                # （click14 bl 调用，状态切换即时重下发两路同步字）。
                                # 其余仍为段间 NOP；BADGE_POLL_VA 是本槽上界。
BADGE_POLL_VA = 0x08065A00
BADGE_EMPTY_STR_VA = 0x08065A80  # 00（隐藏态空串占位，本实现走 add_flag 隐藏、无引用）

RAM_BADGE_LBL = 0x200005A4     # 徽标 label 句柄（word）
RAM_BADGE_APPLIED = 0x200005A8  # 已下发状态缓存（byte，0xFF=未初始化）

LVG_ALIGN = 0x08027160         # lv_obj_align(obj, align, x_ofs, y_ofs)（本体实测）
LVG_SET_TEXT = 0x08026B3C      # lv_label_set_text(obj, str)（= 既有 LVG_STYLE_DEF 别名）
LVG_HIDE = 0x08027040          # lv_obj_add_flag(obj, 1) 隐藏
LVG_SHOW = 0x08027816          # lv_obj_clear_flag(obj, 1) 显示
LVG_COLOR_MAKE = 0x08021882    # lv_color_make(rgb24) -> lv_color（本体实测）
LVG_TEXT_OPA = 0x0802A792      # 薄包装 prop 0x56 TEXT_OPA
LVG_PAD_LEFT = 0x0802A72A      # 薄包装 prop 0x12 PAD_LEFT
LVG_PAD_TOP = 0x0802A734       # 薄包装 prop 0x10 PAD_TOP（= 既有 LVG_ATTR734 别名）
LVG_STYLE_COMMON = 0x0802A45E  # lv_obj_set_local_style_prop(obj, prop, value, selector)
                               #（0x0802A45E 反汇编：r4=prop r5=value r7=r3=selector，
                               #  r3 作 style selector 透传三处子调用 —— PAD_BOTTOM/RIGHT
                               #  prop 0x11/0x13 无薄包装，直调 + r3=0（LV_PART_MAIN））
BADGE_ALIGN_TOP_MID = 2        # LV_ALIGN_TOP_MID（v8.3 编号，Unicorn 断言 align(2,0,6)）
BADGE_X_OFS, BADGE_Y_OFS = 0, 6
BADGE_RADIUS = 16              # §6 样式定稿（= AD200）
BADGE_PAD_H = 8
BADGE_PAD_V = 5
BADGE_COLOR_KEY = 0x00FD9F0A   # KEY 金 = 16621322
BADGE_COLOR_AR = 0x0000E5FF    # AR 青 = 58879
BADGE_TEXT_COLOR = 0x00000000  # 黑字（金/青块上均黑字）
PROP_PAD_BOTTOM = 0x11         # 无薄包装属性（经 LVG_STYLE_COMMON 直调）
PROP_PAD_RIGHT = 0x13

# LVGL 包装函数（capstone 逆向核对，见 05_ui_recon.md §1.3）
LVG_CREATE = 0x08026268        # f26268(parent) -> child
LVG_STYLE_DEF = 0x08026B3C     # f26B3C(obj, style)
LVG_LABEL = 0x08026BAA         # f26BAA(obj, style, text)
LVG_SET_POS = 0x0802A486       # f2A486(obj, x, y)
LVG_SET_SIZE = 0x0802A4C4      # f2A4C4(obj, w, h)
LVG_ATTR702 = 0x0802A702       # attr 0x32（圆角）
LVG_ATTR734 = 0x0802A734       # attr（图标，循环2 尾）
LVG_ATTR73E = 0x0802A73E       # attr 0x0B
LVG_COLOR = 0x080218A4         # f218A4(rgb565) -> lv_color
LVG_ATTR6AA = 0x0802A6AA       # attr 0x20（描边色）
LVG_ATTR6CC = 0x0802A6CC       # attr 0x21（不透明度）
LVG_BG_COLOR = 0x0802A6AA      # prop 0x20 BG_COLOR（反汇编确认：0x0802A6D6 是 prop 0x30 BORDER_COLOR）
LVG_ATTR6D6 = 0x0802A6D6       # prop 0x30 BORDER_COLOR（勿用于徽标底色）
LVG_ATTR6EE = 0x0802A6EE       # 高亮循环用的样式入口
LVG_ATTR752 = 0x0802A752       # attr 0x5B
LVG_ATTR75C = 0x0802A75C       # attr 0x55
LVG_ATTR774 = 0x0802A774       # attr 0x57（字体/样式指针）
LVG_OBJ_NEW = 0x08027934       # 新建顶层对象
LVG_SCROLL_Y = 0x0802A3B4      # scroll_to_y
LVG_ROW_MARK = 0x0802A332      # 选中行标记
DESTROY_A = 0x0802AFD2         # 漏斗销毁序列 1/3
DESTROY_B = 0x080277E0         # 漏斗销毁序列 2/3
DESTROY_C = 0x0802794C         # 漏斗销毁序列 3/3
FOCUS_FN = 0x08021EE8          # 焦点/有效性检查（page13 路径跳过）

# 原版构建函数里各循环用到的常量（adr/字面量，capstone 核对）
STYLE_ROW = 0x0802F384         # 循环1 f26B3C 的样式指针（adr r1,#0x3fc）
STYLE_TXT = 0x0802F394         # 循环2/3 f26BAA 的样式指针（adr r1）
ROW_STYLE_GLYPH = 0x08042CD8   # 循环1 attr 0x57 常量
ICON_STYLE_GLYPH = 0x0804E910  # 循环2 attr 0x57 常量
FONT_ASCII = 0x0803B1D4        # ASCII 全 95 字符字体（第 14 行标题固定挂它）
ROW14_COLOR = 0x00FD6D08       # 行底色（橙，同循环1）
ICON_COLOR = 0x00009DFF        # 图标颜色（原颜色表 0x08034BD4 首项）
WHITE = 0x00FFFFFF             # mvn 0xFF000000（循环2/3 的 f218A4 实参）
ROW14_Y = 47 * 13              # 611（47*i，i=13）
ICON14_X, ICON14_Y = 0x0E, 47 * 13 + 7    # 14, 618（capstone：movs r1,#0xE）
TITLE14_X, TITLE14_Y = 0x34, 47 * 13 + 10  # 0x34, 621
VAL14_X, VAL14_Y = 0xEE, 47 * 13 + 12     # 238, 623（原版值标签 y=12+47*i，行0 实测 0xEE/0xC）
VAL14_W, VAL14_H = 0x3F, 0x19             # 63×25（原版行 0 值标签 set_size）
ICON14_TEXT = b"\xee\xa4\x8c\x00"          # 原图标表首项 4 B UTF-8
TITLE14_TEXT = b"KEY\x00"

# 第 14 项菜单 5 补丁点：(VA, 原版字节, 说明) —— 原版锚点，apply 时强校验
MENU14_PATCH_SITES = (
    (P1_DOWN_CLAMP, bytes.fromhex("0c2d"), "P1 DOWN 键钳位 cmp r5,#12 -> #13"),
    (P1B_MENU_DISPATCH, bytes.fromhex("0c28"), "P1b 点击分发器 cmp r0,#12 -> #13（行13 改道 funnel(5)）"),
    (P2_BUILD_TAIL_BL, bytes.fromhex("e3f7fcfa"), "P2 构建尾部 bl 0x08012F94 -> bl tail_menu14_build"),
    (P3_REFRESH_ENTRY, bytes.fromhex("f8b50446"), "P3 刷新入口 push+mov r4,r0 -> b.w tail_refresh14"),
    (P4_FUNNEL_ENTRY, bytes.fromhex("70b50446"), "P4 激活漏斗 push+mov r4,r0 -> b.w tail_activate14"),
)

# K2 持久化触点：(VA, 原版字节, 说明)——boot 解包内联校验段唯一被改写的 4B 槽
PERSIST_PATCH_SITES = (
    (K2_HOOK_SITE, K2_ORIG_BYTES, "K2 boot 解包 ldrb.w r0,[ip,#0x1a] -> b.w tail_restore_key"),
)

# ---- 功率下限解锁 1/512（11_power_unlock_512.md v2 §8 + §10/§11 勘误，共 27 处，全部定长字节替换） ----
# 能量链路：查表值 = R[0x64-val]（厂家 101 项全量能量表，R[20..100]≡table1 逐字节相等）。
# 只改钳位/索引基/literal，**能量表数据零字节改动、零代码洞**。
R_TABLE_VA = 0x08032AAE       # 厂家 101 项全量能量表（0x08032AAE..0x08032B77，只读引用）
TABLE1_VA = 0x080328C8        # 现行 81 项表 = R[20..100] 截取拷贝（零改动，完整性守卫用）
ALT_TABLE_VA = 0x0803296A     # settings[+1]==1 备用曲线表（仍按旧索引 0x50-val 编制）
POWER_SAT_512 = 0x5A          # 1/512 饱和值：val=0x5A → R[10]=32 → 1.0 = 1/512
POWER_SAT_1024 = 0x64         # 1/1024 饱和值：val=0x64 → R[0]=28 → 0.0 = 1/1024
POWER_SAT = POWER_SAT_1024    # 兼容别名（历史调用点；新代码请用 _sat(opts)）
POWER_SAT_ORIG = 0x50         # 原版饱和值 / 显示索引基
DISPLAY_BASE = 0x64           # 显示层统一基址（r5 = 0x64 - val，覆盖 val 0..0x64 全域）

# 最低功率档：单一下拉（enum），值与 x3 系列 min_power 命名保持一致
MIN_POWER_DEFAULT = "1024"
MIN_POWER_SAT = {             # 档位 -> 钳位饱和值
    "256": POWER_SAT_ORIG,    # 原版范围，钳位层不装载
    "512": POWER_SAT_512,
    "1024": POWER_SAT_1024,
}


def _min_power(opts: dict) -> str:
    """读取最低功率档（enum 字符串）。未来若新增更低的实验档，在这里收敛到 1024 语义。"""
    mp = str(opts.get("min_power", MIN_POWER_DEFAULT))
    return mp if mp in MIN_POWER_SAT else MIN_POWER_DEFAULT


def _sat(opts: dict) -> int:
    """按最低功率档返回钳位饱和值：1/1024 → 0x64；1/512 → 0x5A；1/256 → 0x50（原版）。"""
    return MIN_POWER_SAT[_min_power(opts)]


def _use_power(opts: dict) -> bool:
    """是否装载功率层（Layer C）：选 1/512 或 1/1024 时为真，原版 1/256 时为假。"""
    return _sat(opts) != POWER_SAT_ORIG


def _use_display(opts: dict) -> bool:
    """是否装载显示/索引层（Layer D）。

    三档共用：只要选 1/512、1/1024（val 可低于 0x50 → 原版 0x50 基址会变负），
    或 1.1/1 开（OD11 的 val=0，分数字屏需统一基址才落对 idx0），都必须装。
    """
    return _use_power(opts) or bool(opts.get("overdrive_11"))


# 显示层基址恒为 DISPLAY_BASE(0x64)，与功率饱和值**无关**——val 全域 0..0x64 都能被
# r5=0x64-val 覆盖，故 B14/B15/C16/C17 的基址替换与 B15b/B17/B18 的 +0x14 配对补偿
# 全部为常量（0x14），不随 min_power 档位变化。只有钳位层（Layer C）与 F_J 阈值
# 需要按 _sat(opts) 取值。

# ---- 1.1/1 安全满放档 OD11（14_overdrive_11.md §6 八站点方案）----
OD11_FLAG = 0x200005AA        # OD11 运行字节（0x20000500..0x20000600 池全镜像零字面量引用）
OD11_SCALE_VA = 0x08065B00    # 尾部 od11_scale（P1 能量函数洞目标）
OD11_INC_VA = 0x08065BC0      # od11_inc（P3 F_F 洞目标）
OD11_DEC_VA = 0x08065C80      # od11_dec（P2 F_A 洞目标）
OD11_RF_G1_VA = 0x08065D00    # rf_od11_g1（P4 G[116] 洞目标）
OD11_RF_G2_VA = 0x08065D80    # rf_od11_g2（P5 G[117] 洞目标）
OD11_RF_J1_VA = 0x08065E00    # rf_od11_j1（P6 F_J[116] 洞目标）
OD11_RF_J2_VA = 0x08065E80    # rf_od11_j2（P7 F_J[117] 洞目标）
OD11_DISP_VA = 0x08065500     # od11_disp（P8 分数字屏洞目标；1.1/1 分子重排主洞）
OD11_NUM_RESTORE_VA = 0x08065F00  # 退出 OD11 时复原分子/斜杠/分母句柄与字库
DENOM_FONT_VA = 0x08065F80    # denom_font_hook（W-D 分母字库切换洞目标）
WL_HOOK_VA = 0x08065FE0       # wl_hook（W-A F_I [117] 白名单拦截洞目标）
DENOM_FONT_CACHE = 0x200005AB  # 分母字体态缓存（0=大字库 0x0804AF04 / 1=中字库 0x08049010）
TTL_PROFILE = 0x200005AC     # active, saved profile in the same free pool
OD11_EMPTY_STR_VA = 0x08013D44  # 原版空串（val=0 整档置空子标签用；od11_disp 洞内字面量）
FONT_DENOM_BIG = 0x0804AF04   # 分母大字字库（36.6px/字，`./0-9`）
FONT_DENOM_SMALL = 0x08049010 # 数字字库（23.875px/字，bh30；"1024"=95.5px 仍零溢出，较原子标签字库大 50%）
FONT_NUM_FACTORY = 0x0804B0AC # 原版分子 "1" label 字库（line_height 21 / base_line 2 / bh21 / adv 11.5）
FONT_NUM_11 = 0x0804C990      # 第六轮分子 "1.1" 字库（**W-D 用于 "1024" 的既有小字库，零改动纯引用**：
                              # line_height 21 / base_line 0；cmap 0x2E..0x39（含 '.'）；'1' bh21、adv 15.94
                              # —— 与原版分子同高；'.' adv 7.81 → "1.1" 宽 39.7px）
STR_OD11_NUM1_VA = 0x0802EC40 # 原版分子串 "1"（实测 31 00；主屏构建函数字串池，restore 复原用）
# 1.1/1 档坐标（第六轮 15 号修复历史 R6 A/B：分子文本 "1.1" 宽 39.7px 后重排整行）
OD11_NUM_X = 0x4B             # 分子 "1.1" x（75；右缘 75+39.7=114.7）
OD11_NUM_Y = 0x40             # 分子 y（与原版分子同基线 0x40）
OD11_SLASH_X = 0x78           # "/" x（120；右缘 120+17.6=137.6）
OD11_Y_SLASH = 0x40           # "/" y（原版斜杠比数字低 1px）
OD11_DENOM_X = 0x8C           # 分母 x（140；右缘 140+36.6=176.6 < 320 ✓）
OD11_DENOM_Y = 0x3F           # 分母 y（原版分母基线）
OD11_NUM_RESTORE_X = 0x4B     # 工厂分子 x（restore 回原版样式）
OD11_NUM_RESTORE_Y = 0x40     # 工厂分子 y（原版小字库基线 0x40）
OD11_SLASH_RESTORE_X = 0x5C   # 工厂 slash x
OD11_DENOM_RESTORE_X = 0x6D   # 工厂分母 x
# 第六轮：填充带（原版文件止于 0x0806328C、TAIL_BASE=0x08065000）撤除 "+" 字体后必须全 0xFF。
FILL_BAND_LO = 0x0806328C
FILL_BAND_HI = TAIL_BASE
# 该带内自建段清单（第六轮回退后为空：plus 字体 gdsc/位图/cmap/fmt/font 与 plus_anchor 全删）



# OD11 八站点：(VA, 原版字节, 说明)——原版字节即 apply 前锚点（capstone 逐条复核）
P1_SCALE_SITE = 0x08015FEC
P2_DEC_SITE = 0x0800DA58
P3_INC_SITE = 0x080112E8
P4_RF_G1_SITE = 0x08014C92
P5_RF_G2_SITE = 0x08014CBA
P6_RF_J1_SITE = 0x08016314
P7_RF_J2_SITE = 0x08016340
P8_DISP_SITE = 0x08013990
OD11_PATCH_SITES = (
    (P1_SCALE_SITE, bytes.fromhex("0b4b1b7b"), "P1 能量函数 ldr r3,[pc,#0x2C]+ldrb -> b.w od11_scale"),
    (P2_DEC_SITE, bytes.fromhex("2de9f05f"), "P2 F_A 入口 push.w -> b.w od11_dec"),
    (P3_INC_SITE, bytes.fromhex("2de9f05f"), "P3 F_F 入口 push.w -> b.w od11_inc"),
    (P4_RF_G1_SITE, bytes.fromhex("ff2a09d0"), "P4 G[116] cmp#FF+beq -> b.w rf_od11_g1"),
    (P5_RF_G2_SITE, bytes.fromhex("ff2a03d0"), "P5 G[117] cmp#FF+beq -> b.w rf_od11_g2"),
    (P6_RF_J1_SITE, bytes.fromhex("502a1a70"), "P6 F_J[116] cmp#50+strb -> b.w rf_od11_j1"),
    (P7_RF_J2_SITE, bytes.fromhex("502a0a70"), "P7 F_J[117] cmp#50+strb -> b.w rf_od11_j2"),
    (P8_DISP_SITE, bytes.fromhex("00287ed0"), "P8 分数字屏 cmp r0,#0+beq -> b.w od11_disp"),
)
# OD11 自身八个站点的 VA 集合（区别于 W-A 0x08015C6A / W-D 0x08013AA6——那两处虽由
# build_od11_patches 一并构建，但属于功率层，功率档全关时不在镜像里）
_OD11_SITE_VAS = frozenset((P1_SCALE_SITE, P2_DEC_SITE, P3_INC_SITE, P4_RF_G1_SITE,
                            P5_RF_G2_SITE, P6_RF_J1_SITE, P7_RF_J2_SITE, P8_DISP_SITE))
# 第六轮（15 号修复历史 R6 C1）：P9 "+"-锚点 18B 原位洞已撤除 —— 0x08013ACA..0x08013ADB 恢复为
# 上面这条 ORIG 常量所记的原版字节（每字节 == 原版，等价于"该处零改动"）：
P9_CAVE_SITE = 0x08013ACA       # 仅作"必须 == 原版"的核对锚点（不再有任何补丁/分流段）
P9_CAVE_ORIG = bytes.fromhex("0096d4f89410d4f8a0006ff00f0314227034")  # 18B 原版指令（capstone 复核）
P9_ALIGN_TO_BL_SITE = 0x08013ADC  # 原版 bl align_to（原位、每档执行；对象 "+" 已被我们 hide）
# 能量函数保护区：0x08015FEC 除 P1 前 4B 外逐字节不变（含 bx lr + pool 0x20000028/0x200009AC）
SCALE_PROTECT_LO = 0x08015FF0
SCALE_PROTECT_HI = 0x08016024   # 下一函数 0x08016024 起（pool 0x08016020=0x200009AC 属本函数）
EN_CAP_ORIG_MOVW = bytes.fromhex("41f27c50")   # movw r0,#0x157C（cap 5500，全镜像唯一）

# §11 真机勘误二（无线分数字屏）：主屏功率显示有两条渲染路径，由 settings[+6]（=0x200009B2）
# 选择——==0 走十进制 "%d.%d" 大字（本地屏）；≠0 走分数字屏（"1/" 前缀 + 分母大字 + "0.%d" 子标签）。
# 分数字屏分母 label（UI 结构 +0x94）由唯一一个 "%s" 站点 0x08013AFA 渲染，字符串取自
# RAM 表 0x2000017C（.data 初始化 char[9][4]="256","128","64","32","16","8","4","2","1"，
# 原版索引 = uxtb(0x50−val)/10 ∈ 0..8）。B15 改 rsb 基址 0x64 后该路径索引 = (0x64−val)/10
# = 原索引+2 → 1/512 显示 "1/128"、val=0（1/1）索引 10 越界读到 0x200001A0 空变量 → "1/" 空白。
# 修复：B16 把 "%s" 表基址 literal 重定向到尾部延长区的 11 槽 flash 表（idx0 空串占位 +
# "512","256",…,"1"），B17/B18 把该屏唯一的 r5 分档阈值 cmp #0x13/#0x31 补偿 +0x14
# （r5 基 0x64−val 与原版 0x50−val 的索引/补偿配对，两站点均在 0x08013B2A 分组段之前的
# 分数字屏专用区——全镜像唯一入点已扫描确认）。RAM 表 0x2000017C 的 .data 初始化原样保留。
# "1/" 前缀与分子 "1"、斜杠 "/" 是主屏构建函数（0x0802E34C，字串池 0x0802EC38 "..""/"、
# 0x0802EC40 "1"、0x0802EC48 "256"）的静态 label，显示函数从不 set_text，仅被十进制路径
# 成组隐藏（0x08013A5C..0x08013A80）——原样保留。
FRACTION_TABLE_VA = 0x08065460    # 尾部延长区分母**指针表**（12×4B，W-B/W-C；B16 literal 指向此）
FRACTION_STR_VA = 0x08065490      # 字符串块（"1024\0"…"1\0"+守卫空串，35B）
RAM_DENOM_TBL = 0x2000017C        # 原版 RAM 分母表（.data 初始化，零改动——补丁版不再读取）
# §10 W-B/W-C（1/1024 定稿方案）：S3 取串 0x08013AF4 `add.w r2,r1,r0,lsl#2` 原位换
# `ldr.w r2,[r1,r0,lsl#2]`（51f8 2020；capstone 原镜像同构实例 0x0800C5D4 实证编码，
# doc §10.2 W-B 行给的 hex `f8b1 0000` 解码非法——勘误记录于 14 号 §10 实施状态），
# 0x08065460 放 12×4B 串指针表（idx0="1024"、idx1="512"、…、idx10="1"、idx11 守卫空串），
# 字符串块放表后。B16 的 literal 不改值（仍指 0x08065460，只是表内容形态由 flat 变指针）。
FRACTION_STRS = (b"1024\x00", b"512\x00", b"256\x00", b"128\x00", b"64\x00", b"32\x00",
                 b"16\x00", b"8\x00", b"4\x00", b"2\x00", b"1\x00", b"\x00")
_str_vas, _cur = [], FRACTION_STR_VA
for _s in FRACTION_STRS:
    _str_vas.append(_cur)
    _cur += len(_s)
FRACTION_STR_VAS = tuple(_str_vas)
FRACTION_PTR_TABLE = b"".join(struct.pack("<I", va) for va in FRACTION_STR_VAS)
FRACTION_STR_BLOCK = b"".join(FRACTION_STRS)
assert len(FRACTION_PTR_TABLE) == 48 and len(FRACTION_STR_BLOCK) == 35
assert _cur == FRACTION_STR_VA + 35
assert TAIL_DATA_VA + 24 <= FRACTION_TABLE_VA \
    and _cur <= BADGE_CREATE_VA, "分母表越出尾部空隙"

F_D2_FN = 0x0800F098          # F_D2 入口（[116] 普通模式查表，返回 u16 于 r0）
F_D3_FN = 0x0800F0E0          # F_D3 入口（[117] 查表，返回 u16 于 r0）
F_A_FN = 0x0800DA58           # F_A 旋轮减弱方向（RAM 全上下文，无寄存器实参）
F_F_FN = 0x080112E8           # F_F 旋轮增强方向
GPIO_IDR = 0x40020810         # 粗步/细步选择 GPIO 输入（bit3：1=细步 0=粗步）
RAM_MODE34 = 0x20000034       # 模式字节（&3==1 → 本地旋轮功率路径）
RAM_WHEEL_ACT = 0x2000012D    # 旋轮活动标志（0 → 走 GPIO 粗/细步）
RAM_VAL116 = 0x20000116       # 本地功率码
RAM_VAL117 = 0x20000117       # 无线功率码
RAM_IDX7E = 0x2000007E        # 功率索引（基址−val，写侧取址）
RAM_SETTINGS = 0x200009AC    # 设置结构（+1 备用曲线开关 / +3 HSS / +4/+6 EEPROM 回存源）
RAM_CUR_PAGE_A = 0x200002EC   # 当前页面（F_A/F_F 需 ==1 走本地功率路径）

# §8 全部 24 处 + §11 无线分数字屏 3 处 + §0.5 1/1024 增量（B19）= 27 处定长字节替换：
# (VA, 原版字节, 新字节, 说明)。原版字节即 apply 前锚点。1/1024 增量：钳位/门禁/TTL 默认
# 0x5A→0x64（§8-A 原 13 处中 F_J 两处 cmp 阈值 0x08016314/0x08016340 被 14 号 P6/P7 洞
# 覆盖——阈值 0x64 改由 RF 钩子洞内复刻指令承接，字节表相应 13→11 处）；B19 分母表步进
# lsl#2→lsl#3 配合 16 槽 ×8B 新表。与三态 5 补丁点（0x0800DC14/0x08016A58/0x0802F998/
# 0x08012F94/0x0800F104）、S1（0x08016BD2）、K2（0x08015C22..25）、OD11 八站点零交叠。
POWER_PATCH_SITES = (  # 兼容别名：等价于「1/1024 + 显示层」全开（历史调用点与旧断言用）
    # 见 _power_layer_c() / _power_layer_d() 两个真源生成器
)


def _power_layer_c(sat: int) -> list[tuple[int, str, str, str]]:
    """Layer C · 钳位核心（随饱和值变化）。

    sat = 0x64（1/1024）或 0x5A（仅 1/512）。全部为 `cmp/movs rX,#sat` 的 imm8 位，
    因此只换立即数字节，长度恒为 2 或 4 B——等长替换，无分支距离变化。
    """
    s = "%02x" % sat
    lo = "%02x" % (sat - 0x0A)      # A2 粗步阈值恒 = 饱和值 - 0xA
    return [
        # -- §8-A 钳位（原 13 处，F_J 两处 cmp 由 P6/P7 洞或 A10/A12 承接）
        (0x0800DABE, "5027", s + "27", "A1 F_A 粗步饱和值/TTL 退出默认 0x50->0x%02X" % sat),
        (0x0800DAFE, "4628", lo + "28", "A2 F_A 粗步阈值（=饱和-0xA）0x46->0x%02X" % (sat - 0x0A)),
        (0x0800DB32, "5028", s + "28", "A3 F_A 细步阈值 0x50->0x%02X" % sat),
        (0x08015C58, "5023", s + "23", "A4 F_I apply 饱和值（兼 [117] 白名单默认）0x50->0x%02X" % sat),
        (0x08015C5C, "5029", s + "29", "A5 F_I apply 阈值 0x50->0x%02X" % sat),
        (0x08014C9E, "502a", s + "2a", "A6 G 收包 [116] 阈值 0x50->0x%02X" % sat),
        (0x08014CA4, "5021", s + "21", "A7 G 收包 [116] 饱和值 0x50->0x%02X" % sat),
        (0x08014CBE, "502a", s + "2a", "A8 G 收包 [117] 阈值 0x50->0x%02X" % sat),
        (0x08014CC2, "5021", s + "21", "A9 G 收包 [117] 饱和值 0x50->0x%02X" % sat),
        # A10/A12（0x08016314/0x08016340）**不在此表**：OD11 开时被 P6/P7 洞覆盖、
        # 阈值由洞内 cmp 承接；OD11 关时由 _power_layer_fj() 补回（见该函数）。
        (0x0801631E, "5021", s + "21", "A11 F_J [116] 饱和值 0x50->0x%02X" % sat),
        (0x0801634A, "5022", s + "22", "A13 F_J [117] 饱和值 0x50->0x%02X" % sat),
        # -- 可选 #28 TTL 退出默认一致性（F_F 退出 TTL 落新饱和值语义）
        (0x0801135C, "4ff05003", "4ff0" + s + "03", "#28 F_F 退出 TTL 默认值 0x50->0x%02X" % sat),
        # -- §10.2 W-A：F_I [117] 白名单链头（4B 洞，合法值集由洞内 cmp 承接）
        (0x08015C6A, "322911d0", "50f0b9b9",
         "W-A F_I [117] 白名单链头 cmp r1,#0x32+beq -> b.w wl_hook（拦截 0x5A/0x%02X 放行，"
         "其余复刻 cmp#0x32 回原版链）" % sat),
    ]


def _power_layer_fj(sat: int) -> list[tuple[int, str, str, str]]:
    """Layer FJ · F_J 收包阈值（仅在 OD11 关闭时使用）。

    OD11 开时 P6/P7（0x08016314/0x08016340）被 b.w 洞覆盖，cmp 阈值在洞内复刻；
    OD11 关时洞不接线，必须把这两处原文的 `cmp r2,#0x50` 直接改成新饱和值，
    否则 F_J 收码路径仍钳在 0x50（这就是旧文档所说「只关 OD11 → 1/512 退化」的根因）。
    """
    s = "%02x" % sat
    return [
        (0x08016314, "502a1a70", s + "2a1a70",
         "A10 F_J[116] cmp r2,#0x50 -> #0x%02X（OD11 关闭时补回，原被 P6 洞承接）" % sat),
        (0x08016340, "502a0a70", s + "2a0a70",
         "A12 F_J[117] cmp r2,#0x50 -> #0x%02X（OD11 关闭时补回，原被 P7 洞承接）" % sat),
    ]


def _power_layer_d() -> list[tuple[int, str, str, str]]:
    """Layer D · 显示与索引（**常量**，与饱和值无关）。

    显示基址恒为 0x64（r5 = 0x64 − val 覆盖 val 0..0x64 全域），故：
    - B14/B15/C16/C17 的基址替换恒为 0x50→0x64；
    - B15b/B17/B18 的配对补偿恒为 +0x14（= 0x64 − 0x50），与 sat 无关。

    只要任一超低功率档或 1.1/1 开启就必须装载（见 _use_display）。
    """
    return [
        # -- §8-B 显示层 3 处
        (0x08013942, "502d", "642d", "B14 主屏放行门槛 val<=0x64（超低功率放行；0x5B..0x63 为合法功率码）"),
        (0x08013946, "c5f15000", "c5f16400", "B15 显示 rsb 索引基 0x50->0x64（配 D18 表基址）"),
        # B15b（真机显示偏移勘误，见 11 号文档 §10）：0x08013A3C 原版 `adds r5,#0x14` 是
        # 旧基址 0x50 的"0x50−val+0x14=100−val"补偿；B15 改基址 0x64 后补偿双重计数，
        # 主屏 Type=0 十进制功率标签整体 +2.0 偏移（0x5A 显示 3.0 而非 1.0、0x50 显示 4.0
        # 而非 2.0）。NOP 后 N=uxtb(0x64−val)=100−val 恢复原版语义；t0.1（R 表）与
        # "0.%d"（r5%10，+0x14≡0 mod 10）不受影响。唯一入点 0x08013986 beq（已全镜像扫描）。
        (0x08013A3C, "1435", "00bf",
         "B15b 显示 Type=0 分量遗留 +0x14 补偿 NOP（旧 0x50 基址补偿与 B15 新基址双重计数 → 主屏十进制档 +2.0 偏移）"),
        # -- §11 无线分数字屏 3 处（真机勘误二：1/512 显示 1/128、1/1 分母空白）
        #    分数字屏 "%s" 分母站点 0x08013AFA 是该路径唯一文本站点（0x08013B2A 分组段之前，
        #    十进制路径 0x08013A8E 直接 b 过）；B16 表基址重定向 + B17/B18 阈值补偿成对恢复
        #    「索引基 0x64−val ↔ 原版 0x50−val」配对语义。r5=uxtb(0x64−val)∈0..100 全域可达，
        #    B17/B18 阈值（0x27/0x45）语义不变（val=0x64→r5=0 落第一分区）。
        (0x08013D58, "7c010020", struct.pack("<I", FRACTION_TABLE_VA).hex(),
         "B16 无线分数字屏分母表基址 literal 0x2000017C -> 尾部延长区 %08X（W-C 12×4B 指针表含 1024/512/1；老档位文本逐槽与原版 RAM 表相同）"
         % FRACTION_TABLE_VA),
        # B17 由 W-D 洞承接（0x08013AA6 4B b.w denom_font_hook，cave 内复刻 cmp r5,#0x27+bhi）。
        (0x08013AB8, "312d", "452d",
         "B18 无线分数字屏分档阈值 cmp #0x31 -> #0x45（r5 基 0x64-val 与原版 0x50-val 的 +0x14 配对补偿，保证老档位分区分档逐值一致）"),
        # -- §8-C 输出查表索引基 2 处
        (0x0800F09E, "c0f15000", "c0f16400", "C16 F_D2 rsb 索引基 0x50->0x64"),
        (0x0800F0E6, "c0f15000", "c0f16400", "C17 F_D3 rsb 索引基 0x50->0x64"),
        # -- §8-D 表基址 literal 3 处 + 1 处 ldr imm
        (0x08013D24, "c8280308", "ae2a0308", "D18 显示表基址 literal -> R(0x08032AAE)"),
        (0x0800F100, "c8280308", "ae2a0308", "D19 F_D3/F_D2 主路径表基址 literal -> R"),
        (0x0800F0B6, "0949", "1249", "D20 F_D2 主路径 ldr r1,[pc,#0x24]->#0x48（改指 lit 0x0800F100）"),
        (0x0800F0DC, "c8280308", "1c290308",
         "D21 原 F_D2 公用 lit -> 0x0803291C（=alt 基址 0x0803296A+2-0x50，重定位基址，供 §8-E stub）"),
        # W-B：S3 取串步进 add.w r2,r1,r0,lsl#2 → ldr.w r2,[r1,r0,lsl#2]（指针表，W-C 配对；
        # 编码按原镜像同构实例 0x0800C5D4 `54f82020`，doc §10.2 给的 f8b1 0000 解码非法已勘误）
        (0x08013AF4, "01eb8002", "51f82020",
         "W-B S3 取串 add.w lsl#2 -> ldr.w r2,[r1,r0,lsl#2]（分母指针表取串，idx0 指向 \"1024\"）"),
        # -- §8-E F_D2 备用曲线分支 14 B 等长重写（cmp/bcc 补偿，弱端回主表 R）
        #    对 11 号文档 v2 §8-E 字节表的三处勘误（语义与文档意图逐字一致）：
        #    a) 文档 "06 4a" 是 ldr r2，后续 add.w 用 r1 —— 应为 ldr r1 = "06 49"；
        #    b) 文档 "subs r0,#0x14 + bcc 回主表" 有副作用 bug——借位路径 r0 残留
        #       0xFFFFFFF6 直接进主路径 ldrh.w 变址（野地址）。改为 "cmp r0,#0x14 + bcc"
        #       （cmp 不破坏 r0，bcc 落主路径时 r0=新索引原值，主表 R 查表正确）；
        #    c) alt 旧索引 = 新索引-0x14 的换算不占指令：D21 lit 重定位为
        #       alt基址+2-0x50（0x0803291C），配合 ldrh.w [r1,r0,lsl#2] 直接以新索引取
        #       alt[新索引-0x14].b，14 B 内装下 cmp/bcc/ldr/ldrh.w/bx + 2B pad。
        (0x0800F0BE, "0749a23101eb8000408870470000",
         "1428f9d3064931f8200070470000",
         "E22 F_D2 alt 分支 14B 重写：cmp r0,#0x14 / bcc 回主表 R / ldr r1=重定位 alt 基址 / ldrh.w alt 查表 / bx lr"),
        # -- §10.2 W-D：分母字库切换站点（0x08013AA6 分档判定 4B 洞；"1024" 146.5px 溢出
        #    band1 箱宽 136px（字宽实测 adv_w 12.4 定点 = 36.6px/字），val≥0x5B 档切换
        #    子标签字库 0x0804C990（"1024"=63.8px 零溢出），其余档 0x0804AF04；0x200005AB
        #    缓存去抖仿 13 号 badge_apply；cave 内复刻 B17 cmp r5,#0x27+bhi）
        (0x08013AA6, "132d04d8", "52f06bba",
         "W-D 分数字屏分档判定 cmp r5,#0x13+beq -> b.w denom_font_hook（1024 档换小字库 0x0804C990，"
         "cave 复刻 cmp r5,#0x27+bhi 承接 B17）"),
    ]


def _power_sites(opts: dict) -> list[tuple[int, str, str, str]]:
    """按选项拼装功率相关补丁点：Layer D（显示，条件）+ Layer C（钳位）+ Layer FJ（条件）。"""
    sat = _sat(opts)
    sites: list[tuple[int, str, str, str]] = []
    if _use_display(opts):
        sites += _power_layer_d()
    if _use_power(opts):
        sites += _power_layer_c(sat)
        if not opts.get("overdrive_11"):
            sites += _power_layer_fj(sat)
    return sites

# sync_writer 两处：(VA, 原版字节, 说明)——S1 是唯一被改写的点（movw 50024 保持原版，
# 作为"关"状态的算法输入），两处都做 apply 前原版锚点校验
PATCH_SITES = (
    (0x08016BB8, bytes.fromhex("4cf26834"), "RF2 movw r4,#0xC368(50024)（保持原版，锚点校验）"),
    (S1_SYNC_DIV, bytes.fromhex("761cb4fbf6f4"), "RF2 adds r6,#1 / udiv r4,r4,r6 -> b.w tail_sync_dispatch + nop"),
    (S2_SYNC_MOVW, bytes.fromhex("4cf26836"), "RF1 movw r6,#0xC368(50024)（保持原版，锚点校验）"),
    (S2_SYNC_DIV, bytes.fromhex("641cb6fbf4f4"), "RF1 adds r4,#1 / udiv r4,r6,r4 -> b.w sync1_dispatch + nop"),
)

SYNC_FN = 0x08016BB4          # void sync_writer(uint8_t id)
SYNC_FN_END = 0x08016C0A      # 下一个函数起点 0x08016C0C（中间 2 B 对齐填充）
CC_WRITE_REG = 0x0801FD7E     # write_reg(reg, val)
CC_BURST = 0x0801FE74         # burst(reg|0x40, buf, len)
CC_STROBE = 0x0801FE5C        # strobe(cmd)
CC_BYTE = 0x0801FDCC          # spi_tx_byte(b)
CC_DELAY = 0x0801FAD4         # delay_100us(n)

# sync_writer 的 4 个调用点（全镜像仅此 4 处，见 devices/ad100proii/docs/04_sync_recon.md）
SYNC_CALL_SITES = (
    (0x0800DF22, 0x0800DEB8, "APPLY_A：EEPROM 加载后应用一次"),
    (0x08015AF2, 0x08015AA8, "APPLY_B：无条件全量重载（FREQ+SYNC），4 处调用"),
    (0x08016568, 0x080164B8, "APPLY_C：变化检测，改 ID/频道后重载 —— 主循环每 tick 执行"),
    (0x08016E62, 0x08016E5A, "无线复位：硬编码 ID=0 → 工厂同步字 0xC368"),
)

SETTINGS_ADDR = 0x200009AC     # 设置结构：+0x0F 无线总开关 / +0x11 频道 / +0x12 无线 ID
RUNTIME_ADDR = 0x200000B8      # 运行镜像：+0x09 强制刷新 / +0x0A 频道 / +0x0B ID

DEVICE = {
    "id": "ad100proii",
    "name": "Godox AD100Pro II",
    "kind": "flash",
    "model": "AD100Pro II",
    "firmware_version": "V9.1.2",
    "contributor": "Eiranya",
    "image": "devices/ad100proii/firmware/AD100ProII_RF433V1_07.bin",
    "base": BASE,
    "sha256": "5dd2dd434e0ca531a57fd5ad397a9de1cf4e8acf2374aa6bfc5d7fed17c135dc",
    "out_size": IMAGE_OUT_SIZE,
    # 镜像尾部按 0xFF 延长到 0x08066000（357,004 -> 368,640 B）：三态菜单 / 徽标 / 功率扩展 /
    # 同步字重下发等自建段需要 ~11.6 KB 连续代码空间，原版镜像内没有足够代码洞。
    # 延长区已多次真机刷入验证（G3 官方工具与第三方刷写均通过），可回刷原版固件。
    # CLI / studio / selftest 的长度校验均以本声明为准（未声明的设备仍强制等长）。
    "out_name": "AD100ProII_RF433V1_07_key{key:04X}.bin",
    "options": [
        {
            "id": "key_menu14",
            "label": "第 14 项 KEY 三态菜单",
            "default": True,
            "filename_tag": {False: "nomenu"},
            "desc": "菜单里加第 14 项，OFF / ON / AR 三态，点一下立即生效并掉电保存，重启后保持。"
                    "AR 目前与 ON 相同，抗重放尚未启用。关掉则不加菜单，私有同步字照常生效。",
        },
        {
            "id": "badge",
            "label": "主屏 KEY / AR 徽标",
            "default": True,
            "filename_tag": {False: "noui"},
            "desc": "主屏顶部常驻色块，KEY 金色、AR 青色，关闭状态时隐藏。关掉则主屏与原版一致。",
        },
        {
            "id": "min_power",
            "type": "enum",
            "label": "最低功率档",
            "default": "1024",
            "choices": [
                {"value": "256", "label": "1/256（原版范围）"},
                {"value": "512", "label": "1/512"},
                {"value": "1024", "label": "1/1024（默认）"},
            ],
            "filename_tag": {"256": "min256", "512": "min512"},
            "desc": "最低档放到 1/512 或 1/1024。选 1/256 为原版范围。1/1024 已包含 1/512。M 高速同步使用相同档位，低于 1/128 的输出未经测光标定。",
        },
        {
            "id": "overdrive_11",
            "label": "1.1/1 满放档",
            "default": True,
            "filename_tag": {False: "no11"},
            "desc": "在 1/1 之上加一档 1.1/1，屏上显示 1.1/1。与最低功率档互不影响。",
        },
    ],
    "notes": (
        "同步字改为 KEY^(ID&0x7F)，菜单加第 14 项 KEY 开关，三态（OFF/ON/AR）掉电保存。"
        "最低功率可到 1/512 或 1/1024，另加 1.1/1 满放档，主屏显示对应档位。"
        "刷入后只有打过同样密钥的引闪器能引闪本灯。"
    ),
    "usage": {
        "on": "进入菜单第 14 项「KEY」切到 ON（私有同步字生效）或 AR（抗重放）",
        "tip": "点击任一状态立即重写两路 CC2500 同步字并掉电保存；切回 OFF 免重启即可被原版引闪器引闪",
        "toggle": "菜单第 14 项：OFF = 原版模式；ON / AR = 私有密钥模式（本版 AR 与 ON 同值，滚动码待接入）",
        "on_state": "双通道同步字 = KEY^(ID&0x7F)，主屏显示金色 KEY / 青色 AR 徽标",
        "off_state": "立即恢复原版同步字公式 50024/(ID+1)，徽标隐藏",
        "indicator": "菜单第 14 项当前值（OFF/ON/AR）与主屏顶部徽标",
        "side_effect": "不占用任何原版菜单；切态瞬间 CC2500 短暂回到 IDLE（约 2 ms），与原版改通道行为一致",
        "persistence": "是（EEPROM 影子块 +0x1D 位域 KEY&3 | OD11<<2，恢复出厂自动复位为 OFF）",
    },
}

# DEVICE 的 sha256 是显式字面量（grep/评审友好，与仓库其余设备写法一致）；
# 内部断言仍用 IMAGE_SHA256 —— 二者必须同值，换固件时这两处一起改。
assert DEVICE["sha256"] == IMAGE_SHA256, "DEVICE sha256 与 IMAGE_SHA256 漂移"


# ---------------------------------------------------------------- 机器码编码


def _movw(rd: int, imm16: int) -> bytes:
    """movw rd, #imm16（T3 编码）。"""
    assert 0 <= rd <= 15 and 0 <= imm16 <= 0xFFFF
    hw1 = 0xF240 | (((imm16 >> 11) & 1) << 10) | ((imm16 >> 12) & 0xF)
    hw2 = (((imm16 >> 8) & 7) << 12) | (rd << 8) | (imm16 & 0xFF)
    return struct.pack("<HH", hw1, hw2)


def _movt(rd: int, imm16: int) -> bytes:
    """movt rd, #imm16（T3 编码）。"""
    assert 0 <= rd <= 15 and 0 <= imm16 <= 0xFFFF
    hw1 = 0xF2C0 | (((imm16 >> 11) & 1) << 10) | ((imm16 >> 12) & 0xF)
    hw2 = (((imm16 >> 8) & 7) << 12) | (rd << 8) | (imm16 & 0xFF)
    return struct.pack("<HH", hw1, hw2)


def _ubfx(rd: int, rn: int, lsb: int, width: int) -> bytes:
    """ubfx rd, rn, #lsb, #width（T1 编码）。"""
    assert 0 <= lsb <= 31 and 1 <= width <= 32 - lsb
    hw1 = 0xF3C0 | (rn & 0xF)
    hw2 = ((lsb >> 2) << 12) | (rd << 8) | ((lsb & 3) << 6) | ((width - 1) & 0x1F)
    return struct.pack("<HH", hw1, hw2)


def _nop() -> bytes:
    return struct.pack("<H", 0xBF00)


def _adds3(rd: int, rn: int, imm3: int) -> bytes:
    """adds rd, rn, #imm3（T1 编码）。"""
    assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= imm3 <= 7
    return struct.pack("<H", 0x1C00 | (imm3 << 6) | (rn << 3) | rd)


def _udiv(rd: int, rn: int, rm: int) -> bytes:
    """udiv rd, rn, rm（32 位 T1 编码；hw1=1111 1011 1011 Rn，hw2=Rd 1111 Rm 上半 1111）。

    原版 udiv r4,r4,r6 = b4 fb f6 f4 → hw1=0xFBB4 / hw2=0xF4F6，按此反推位域。
    """
    assert 0 <= rd <= 15 and 0 <= rn <= 15 and 0 <= rm <= 15
    return struct.pack("<HH", 0xFBB0 | rn, 0xF000 | (rd << 8) | 0xF0 | rm)


def _eors(rd: int, rm: int) -> bytes:
    """eors rd, rm（T1 编码，rd 同时作为源寄存器）。"""
    return struct.pack("<H", 0x4040 | ((rm & 7) << 3) | (rd & 7))


def _push_t1(regs, lr: bool = False) -> bytes:
    m = 0
    for r in regs:
        assert 0 <= r <= 7
        m |= 1 << r
    return struct.pack("<H", 0xB400 | (0x100 if lr else 0) | m)


def _pop_t1(regs, pc: bool = False) -> bytes:
    m = 0
    for r in regs:
        assert 0 <= r <= 7
        m |= 1 << r
    return struct.pack("<H", 0xBC00 | (0x100 if pc else 0) | m)


def _pop_w(regs, lr: bool = False, pc: bool = False) -> bytes:
    m = 0
    for r in regs:
        m |= 1 << r
    if lr:
        m |= 1 << 14
    if pc:
        m |= 1 << 15
    return struct.pack("<HH", 0xE8BD, m)


def _movs(rd: int, imm8: int) -> bytes:
    assert 0 <= rd <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x2000 | (rd << 8) | imm8)


def _mov_rd_rm(rd: int, rm: int) -> bytes:
    """mov rd, rm（T1 编码，高低寄存器均可）。"""
    return struct.pack("<H", 0x4600 | ((rd & 8) << 4) | ((rm & 0xF) << 3) | (rd & 7))


def _cmp_imm(rn: int, imm8: int) -> bytes:
    assert 0 <= rn <= 7 and 0 <= imm8 <= 0xFF
    return struct.pack("<H", 0x2800 | (rn << 8) | imm8)


def _ldrst_imm5(rt: int, rn: int, imm: int, load: bool) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm <= 124 and imm % 4 == 0
    return struct.pack("<H", (0x6800 if load else 0x6000) | ((imm >> 2) << 6) | (rn << 3) | rt)


def _ldrb_strb(rt: int, rn: int, imm: int, load: bool) -> bytes:
    assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm <= 31
    return struct.pack("<H", (0x7800 if load else 0x7000) | (imm << 6) | (rn << 3) | rt)


def _ldr_w(rt: int, rn: int, imm12: int) -> bytes:
    """ldr.w rt, [rn, #imm12]。"""
    assert 0 <= rt <= 15 and 0 <= rn <= 15 and 0 <= imm12 < 0x1000
    return struct.pack("<HH", 0xF8D0 | rn, ((rt & 0xF) << 12) | imm12)


def _ldrb_w(rt: int, rn: int, imm12: int) -> bytes:
    """ldrb.w rt, [rn, #imm12]。"""
    assert 0 <= rt <= 15 and 0 <= rn <= 15 and 0 <= imm12 < 0x1000
    return struct.pack("<HH", 0xF890 | rn, ((rt & 0xF) << 12) | imm12)


def _strb_w(rt: int, rn: int, imm12: int) -> bytes:
    """strb.w rt, [rn, #imm12]。"""
    assert 0 <= rt <= 15 and 0 <= rn <= 15 and 0 <= imm12 < 0x1000
    return struct.pack("<HH", 0xF880 | rn, ((rt & 0xF) << 12) | imm12)


def _branch(va: int, target: int, link: bool) -> bytes:
    """Thumb-2 BL（link=True）/ B.W（link=False）编码。"""
    off = target - (va + 4)
    assert -0x1000000 <= off <= 0xFFFFFE and off % 2 == 0, (hex(va), hex(target))
    s = 1 if off < 0 else 0
    u = off & 0x1FFFFFF
    imm10 = (u >> 12) & 0x3FF
    imm11 = (u >> 1) & 0x7FF
    i1 = (u >> 23) & 1
    i2 = (u >> 22) & 1
    j1 = (~i1 ^ s) & 1          # 与 _bl_target 的 I1=~(J1^S) 互逆
    j2 = (~i2 ^ s) & 1
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = (0xD000 if link else 0x9000) | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def _b_t1(va: int, target: int) -> bytes:
    """B（T1，16 位，±2 KB）。"""
    off = target - (va + 4)
    assert -2048 <= off <= 2046 and off % 2 == 0
    return struct.pack("<H", 0xE000 | ((off >> 1) & 0x7FF))


_COND_EQ, _COND_NE, _COND_LO, _COND_LS = 0, 1, 3, 9
_COND_HS, _COND_HI = 2, 8


def _bcond_t1(va: int, target: int, cond: int) -> bytes:
    """B<cond>（T1，16 位，±256 B）。"""
    off = target - (va + 4)
    assert -256 <= off <= 254 and off % 2 == 0, (hex(va), hex(target))
    return struct.pack("<H", 0xD000 | ((cond & 0xF) << 8) | ((off >> 1) & 0xFF))


def _bl_target(va: int, raw: bytes) -> int | None:
    """解析 Thumb-2 BL 的目标地址；不是 BL 编码则返回 None。

    编码：hw1 = 11110 S imm10，hw2 = 11 J1 1 J2 imm11；
    offset = SignExtend(S:J1~S:J2~S:imm11:0, 25)，target = va + 4 + offset。
    """
    if len(raw) < 4:
        return None
    hw1 = raw[0] | (raw[1] << 8)
    hw2 = raw[2] | (raw[3] << 8)
    if (hw1 & 0xF800) != 0xF000:
        return None
    s = (hw1 >> 10) & 1
    imm10 = hw1 & 0x3FF
    j1 = (hw2 >> 13) & 1
    j2 = (hw2 >> 11) & 1
    i1 = (~(j1 ^ s)) & 1
    i2 = (~(j2 ^ s)) & 1
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | (imm10 << 12) | ((hw2 & 0x7FF) << 1)
    if s:
        imm -= 1 << 25
    return va + 4 + imm


def _off(va: int) -> int:
    return va - BASE


# ---------------------------------------------------------------- 尾部代码汇编器


class _Fn:
    """线性 Thumb 汇编器（只覆盖尾部代码用到的指令子集），支持前向标号。"""

    def __init__(self, va: int):
        self.va0 = va
        self.va = va
        self.buf = bytearray()
        self._labels: dict[str, int] = {}
        self._fixups: list[tuple[str, int, str, int]] = []

    def _emit(self, b: bytes) -> None:
        self.buf += b
        self.va += len(b)

    def label(self, name: str) -> None:
        self._labels[name] = self.va

    # -- 数据移动
    def movs(self, rd: int, imm8: int) -> None:
        self._emit(_movs(rd, imm8))

    def mov(self, rd: int, rm: int) -> None:
        self._emit(_mov_rd_rm(rd, rm))

    def load32(self, rd: int, val: int) -> None:
        self._emit(_movw(rd, val & 0xFFFF))
        self._emit(_movt(rd, (val >> 16) & 0xFFFF))

    def load16(self, rd: int, val: int) -> None:
        self._emit(_movw(rd, val & 0xFFFF))

    # -- 比较 / 分支
    def cmp(self, rn: int, imm8: int) -> None:
        self._emit(_cmp_imm(rn, imm8))

    def bcond(self, cond: int, target) -> None:
        if isinstance(target, str):
            self._fixups.append(("bc", len(self.buf), target, cond))
            self._emit(b"\x00\x00")
        else:
            self._emit(_bcond_t1(self.va, target, cond))

    def b(self, target) -> None:
        if isinstance(target, str):
            self._fixups.append(("b", len(self.buf), target, 0))
            self._emit(b"\x00\x00")
        else:
            self._emit(_b_t1(self.va, target))

    def bl(self, target: int) -> None:
        self._emit(_branch(self.va, target, link=True))

    def bw(self, target: int) -> None:
        self._emit(_branch(self.va, target, link=False))

    def nop(self) -> None:
        self._emit(_nop())

    def adds3(self, rd: int, rn: int, imm3: int) -> None:
        self._emit(_adds3(rd, rn, imm3))

    def udiv(self, rd: int, rn: int, rm: int) -> None:
        self._emit(_udiv(rd, rn, rm))

    def ubfx(self, rd: int, rn: int, lsb: int, width: int) -> None:
        self._emit(_ubfx(rd, rn, lsb, width))

    def eors(self, rd: int, rm: int) -> None:
        self._emit(_eors(rd, rm))

    def raw(self, blob: bytes) -> None:
        """原样发射字节（C1 重植等，长度必须为偶数且 2 字节对齐）。"""
        assert len(blob) % 2 == 0
        self._emit(blob)

    def adds_i(self, rd: int, imm8: int) -> None:
        """adds rd, #imm8（T1 编码）。"""
        assert 0 <= rd <= 7 and 0 <= imm8 <= 255
        self._emit(struct.pack("<H", 0x3000 | (rd << 8) | imm8))

    def cmp_r(self, rn: int, rm: int) -> None:
        """cmp rn, rm（T1 编码，低寄存器）。"""
        assert 0 <= rn <= 7 and 0 <= rm <= 7
        self._emit(struct.pack("<H", 0x4280 | (rm << 3) | rn))

    def muls(self, rd: int, rm: int) -> None:
        """muls rd, rd, rm（T1 编码）。"""
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self._emit(struct.pack("<H", 0x4340 | (rm << 3) | rd))

    def lsrs_i(self, rd: int, rm: int, imm5: int) -> None:
        """lsrs rd, rm, #imm5（T1 编码，imm5=0 表示 32）。"""
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 1 <= imm5 <= 31
        self._emit(struct.pack("<H", 0x0800 | (imm5 << 6) | (rm << 3) | rd))

    def lsls_i(self, rd: int, rm: int, imm5: int) -> None:
        """lsls rd, rm, #imm5（T1 编码）。"""
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 1 <= imm5 <= 31
        self._emit(struct.pack("<H", 0x0000 | (imm5 << 6) | (rm << 3) | rd))

    def orrs(self, rd: int, rm: int) -> None:
        """orrs rd, rd, rm（T1 编码，置标志）。"""
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self._emit(struct.pack("<H", 0x4300 | (rm << 3) | rd))

    def uxth(self, rd: int, rm: int) -> None:
        """uxth rd, rm（T1 编码）。"""
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self._emit(struct.pack("<H", 0xB280 | (rm << 3) | rd))

    def bx_lr(self) -> None:
        self._emit(struct.pack("<H", 0x4770))

    def and_i(self, rd: int, rn: int, imm8: int) -> None:
        """and.w rd, rn, #imm8（T2 编码，不置标志）。"""
        assert 0 <= rd <= 15 and 0 <= rn <= 15 and 0 <= imm8 <= 255
        self._emit(struct.pack("<HH", 0xF000 | rn, (rd << 8) | imm8))

    def rsb_i(self, rd: int, rn: int, imm8: int) -> None:
        """rsb.w rd, rn, #imm8（T2 编码，不置标志）。"""
        assert 0 <= rd <= 15 and 0 <= rn <= 15 and 0 <= imm8 <= 255
        self._emit(struct.pack("<HH", 0xF1C0 | rn, (rd << 8) | imm8))

    # -- 栈 / 访存
    def push(self, regs, lr: bool = False) -> None:
        self._emit(_push_t1(regs, lr))

    def pop(self, regs, pc: bool = False, lr: bool = False) -> None:
        assert not (pc and lr)
        if lr:
            self._emit(_pop_w(regs, lr=True))     # 16 位 POP 无 LR 位（bit8=PC），需 pop.w
        else:
            self._emit(_pop_t1(regs, pc=pc))

    def pop_w(self, regs, lr: bool = False) -> None:
        self._emit(_pop_w(regs, lr))

    def ldr(self, rt: int, rn: int, imm: int) -> None:
        self._emit(_ldrst_imm5(rt, rn, imm, load=True))

    def str_(self, rt: int, rn: int, imm: int) -> None:
        self._emit(_ldrst_imm5(rt, rn, imm, load=False))

    def ldrb(self, rt: int, rn: int, imm: int) -> None:
        self._emit(_ldrb_strb(rt, rn, imm, load=True))

    def strb(self, rt: int, rn: int, imm: int) -> None:
        self._emit(_ldrb_strb(rt, rn, imm, load=False))

    def ldr_w(self, rt: int, rn: int, imm12: int) -> None:
        self._emit(_ldr_w(rt, rn, imm12))

    def ldrb_w(self, rt: int, rn: int, imm12: int) -> None:
        self._emit(_ldrb_w(rt, rn, imm12))

    def strb_w(self, rt: int, rn: int, imm12: int) -> None:
        self._emit(_strb_w(rt, rn, imm12))

    def finalize(self) -> bytes:
        for kind, pos, name, cond in self._fixups:
            tgt = self._labels[name]
            va = self.va0 + pos
            b = _bcond_t1(va, tgt, cond) if kind == "bc" else _b_t1(va, tgt)
            assert len(b) == 2
            self.buf[pos:pos + 2] = b
        return bytes(self.buf)


def _asm_menu14_build(f: _Fn, rx_row: int = 0) -> None:
    """tail_menu14_build：r4 = 0x200003E8（页面结构体基址）。

    以 i=13 复刻原版循环 1/2/3 的创建序列（调用顺序与实参逐条一致，
    见 05_ui_recon.md §1.3），句柄写尾部 RAM 池而非原版槽位；
    末尾补回被 P2 替换的 bl 0x08012F94。AAPCS：只写回 r0-r3/r12，r4-r7 原样保存恢复。
    """
    f.push([4, 5, 6, 7], lr=True)
    # ---- 行 14（循环 1 序列）
    f.ldr_w(0, 4, 0xF4)                       # r0 = [r4+0xF4] 滚动列表容器
    f.bl(LVG_CREATE)
    f.load32(5, _RX_POOL if rx_row else POOL_ROW14)
    f.str_(0, 5, 0)
    f.load32(1, STYLE_ROW)
    f.bl(LVG_STYLE_DEF)
    f.ldr(0, 5, 0)
    f.movs(1, 5)
    f.load16(2, ROW14_Y + (47 if rx_row == 14 else 0))
    f.bl(LVG_SET_POS)
    f.ldr(0, 5, 0)
    f.load16(1, 0x136)
    f.movs(2, 0x2C)
    f.bl(LVG_SET_SIZE)
    f.ldr(0, 5, 0)
    f.movs(1, 2)
    f.movs(2, 0)
    f.bl(LVG_ATTR702)
    f.load32(0, ROW14_COLOR)
    f.bl(LVG_COLOR)
    f.mov(1, 0)
    f.ldr(0, 5, 0)
    f.movs(2, 0)
    f.bl(LVG_ATTR6D6)
    f.ldr(0, 5, 0)
    f.movs(1, 8)
    f.movs(2, 0)
    f.bl(LVG_ATTR73E)
    f.movs(0, 0)
    f.bl(LVG_COLOR)
    f.mov(1, 0)
    f.ldr(0, 5, 0)
    f.movs(2, 0)
    f.bl(LVG_ATTR75C)
    f.ldr(0, 5, 0)
    f.load32(1, ROW_STYLE_GLYPH)
    f.movs(2, 0)
    f.bl(LVG_ATTR774)
    f.ldr(0, 5, 0)
    f.movs(1, 2)
    f.movs(2, 0)
    f.bl(LVG_ATTR752)
    f.ldr(0, 5, 0)
    f.movs(1, 0xFF)
    f.movs(2, 0)
    f.bl(LVG_ATTR6CC)
    f.load32(0, 0x00292929)
    f.bl(LVG_COLOR)
    f.mov(1, 0)
    f.ldr(0, 5, 0)
    f.movs(2, 0)
    f.bl(LVG_ATTR6AA)
    # ---- 图标 14（循环 2 序列）
    f.ldr_w(0, 4, 0xF4)
    f.bl(LVG_CREATE)
    f.str_(0, 5, 4)
    f.load32(1, STYLE_TXT)
    f.load32(2, 0)                            # ICON14_STR_VA，finalize 时回填
    f.bl(LVG_LABEL)
    f.ldr(0, 5, 4)
    f.movs(1, ICON14_X)
    f.load16(2, ICON14_Y + (47 if rx_row == 14 else 0))
    f.bl(LVG_SET_POS)
    f.ldr(0, 5, 4)
    f.movs(1, 0x1E)
    f.movs(2, 0x1E)
    f.bl(LVG_SET_SIZE)
    f.ldr(0, 5, 4)
    f.movs(1, 6)
    f.movs(2, 0)
    f.bl(LVG_ATTR73E)
    f.load32(0, WHITE)
    f.bl(LVG_COLOR)
    f.mov(1, 0)
    f.ldr(0, 5, 4)
    f.movs(2, 0)
    f.bl(LVG_ATTR75C)
    f.ldr(0, 5, 4)
    f.movs(1, 0xFF)
    f.movs(2, 0)
    f.bl(LVG_ATTR6CC)
    f.load32(0, ICON_COLOR)
    f.bl(LVG_COLOR)
    f.mov(1, 0)
    f.ldr(0, 5, 4)
    f.movs(2, 0)
    f.bl(LVG_ATTR6AA)
    f.ldr(0, 5, 4)
    f.load32(1, ICON_STYLE_GLYPH)
    f.movs(2, 0)
    f.bl(LVG_ATTR774)
    f.ldr(0, 5, 4)
    f.movs(1, 4)
    f.movs(2, 0)
    f.bl(LVG_ATTR734)
    # ---- 标题 14（循环 3 序列；固定挂 ASCII 字体，单语 "KEY"）
    f.ldr_w(0, 4, 0xF4)
    f.bl(LVG_CREATE)
    f.str_(0, 5, 8)
    f.ldr(0, 5, 8)
    f.load32(1, FONT_ASCII)
    f.movs(2, 0)
    f.bl(LVG_ATTR774)
    f.ldr(0, 5, 8)                            # 重读句柄（上一调用破坏 r0；原版循环 3 也经 [r6,#0xF8] 重读）
    f.load32(1, STYLE_TXT)
    f.load32(2, 0)                            # TITLE14_STR_VA，回填
    f.bl(LVG_LABEL)
    f.ldr(0, 5, 8)
    f.movs(1, TITLE14_X)
    f.load16(2, TITLE14_Y + (47 if rx_row == 14 else 0))
    f.bl(LVG_SET_POS)
    f.ldr(0, 5, 8)
    f.load16(1, 0xA5)
    f.movs(2, 0x19)
    f.bl(LVG_SET_SIZE)
    f.load32(0, WHITE)
    f.bl(LVG_COLOR)
    f.mov(1, 0)
    f.ldr(0, 5, 8)
    f.movs(2, 0)
    f.bl(LVG_ATTR75C)
    f.ldr(0, 5, 8)
    f.movs(1, 1)
    f.movs(2, 0)
    f.bl(LVG_ATTR752)
    f.ldr(0, 5, 8)
    f.movs(1, 0)
    f.movs(2, 0)
    f.bl(LVG_ATTR6CC)
    # ---- 值标签 14（复刻原版行 0 值标签创建序列：0x0802F1DA..0x0802F242，
    #      x=0xEE / y=12+47*i / 63×25，文本按状态字节 OFF/ON/AR，固定 ASCII 字体）
    f.ldr_w(0, 4, 0xF4)
    f.bl(LVG_CREATE)
    f.str_(0, 5, 12)                          # [POOL_VAL14] = 句柄
    f.ldr(0, 5, 12)
    f.load32(6, _RX_PREF if rx_row else STATE_BYTE)
    f.ldrb(6, 6, 0)
    if rx_row:
        _rx_value(f, 6)
    else:
        _asm_val_str_select(f, 6)
    f.movs(2, 0)
    f.bl(LVG_STYLE_DEF)                       # f26B3C(h, text)：设置值标签文本
    f.ldr(0, 5, 12)
    f.load32(1, FONT_ASCII)
    f.movs(2, 0)
    f.bl(LVG_ATTR774)
    f.ldr(0, 5, 12)
    f.movs(1, VAL14_X)
    f.load16(2, VAL14_Y + (47 if rx_row == 14 else 0))
    f.bl(LVG_SET_POS)
    f.ldr(0, 5, 12)
    f.movs(1, VAL14_W)
    f.movs(2, VAL14_H)
    f.bl(LVG_SET_SIZE)
    f.load32(0, WHITE)
    f.bl(LVG_COLOR)
    f.mov(1, 0)
    f.ldr(0, 5, 12)
    f.movs(2, 0)
    f.bl(LVG_ATTR75C)
    f.ldr(0, 5, 12)
    f.movs(1, 3)
    f.movs(2, 0)
    f.bl(LVG_ATTR752)
    f.ldr(0, 5, 12)
    f.movs(1, 0)
    f.movs(2, 0)
    f.bl(LVG_ATTR6CC)
    # ---- 补回被 P2 替换的刷新调用
    f.mov(0, 4)
    f.bl(TAIL_MENU14_BUILD if rx_row == 14 else REFRESH_FN)
    f.pop([4, 5, 6, 7], pc=True)


def _asm_val_str_select(f: _Fn, state_reg: int) -> None:
    """按状态寄存器取值标签字符串指针到 r1（OFF/ON/AR）。"""
    f.cmp(state_reg, 1)
    f.bcond(_COND_EQ, "v_on")
    f.cmp(state_reg, 2)
    f.bcond(_COND_EQ, "v_ar")
    f.load32(1, STR_OFF_VA)
    f.b("v_set")
    f.label("v_on")
    f.load32(1, STR_ON_VA)
    f.b("v_set")
    f.label("v_ar")
    f.load32(1, STR_AR_VA)
    f.label("v_set")


def _asm_refresh14(f: _Fn) -> None:
    """tail_refresh14：r0 = 页面结构体基址（原刷新函数实参，透传）。

    [0x200002EE]==13 时对第 14 行施加选中样式（复刻 0x08012FCE..0x0801300C），
    随后重执行原版 prologue 并 b.w 0x08012F98（行 0..12 高亮仍走原版循环）。
    """
    f.push([0, 3, 4, 5, 6, 7], lr=True)
    f.load32(5, RAM_SEL_ROW)
    f.ldrb(4, 5, 0)
    f.cmp(4, 13)
    f.bcond(_COND_NE, "skip")
    f.load32(5, POOL_ROW14)
    f.ldr(0, 5, 0)
    f.movs(1, 0xFF)
    f.movs(2, 0)
    f.bl(LVG_ATTR6EE)
    f.load32(6, RAM_VAL_MODE)
    f.ldrb(6, 6, 0)
    f.ldr(0, 5, 0)
    f.cmp(6, 0)
    f.bcond(_COND_EQ, "white")
    f.movs(1, 0)
    f.bl(LVG_ATTR6CC)
    f.load32(0, ROW14_COLOR)
    f.b("color")
    f.label("white")
    f.movs(1, 0xFF)
    f.bl(LVG_ATTR6CC)
    f.load32(0, WHITE)
    f.label("color")
    f.bl(LVG_COLOR)
    f.mov(1, 0)
    f.ldr(0, 5, 0)
    f.movs(2, 0)
    f.bl(LVG_ATTR6D6)
    # ---- 值标签 14 文本/字体同步（r5 = POOL_ROW14 基址，val14 = [r5+12]；r6 已空闲）
    f.ldr(0, 5, 12)
    f.load32(6, STATE_BYTE)
    f.ldrb(6, 6, 0)
    _asm_val_str_select(f, 6)
    f.movs(2, 0)
    f.bl(LVG_STYLE_DEF)
    f.ldr(0, 5, 12)
    f.load32(1, FONT_ASCII)
    f.movs(2, 0)
    f.bl(LVG_ATTR774)
    f.label("skip")
    f.pop_w([0, 3, 4, 5, 6, 7], lr=True)
    f.push([3, 4, 5, 6, 7], lr=True)          # 重执行原版 prologue（F8 B5）
    f.mov(4, 0)                               # mov r4,r0（04 46）
    f.bw(REFRESH_BODY)


def _asm_click14(f: _Fn) -> None:
    """tail_click14：第 14 项点击循环（AAPCS：只写 r0-r3/r12 + 自存恢复）。

    状态字节 0x200005A0：关(0)→开(1)→抗重放(2)→关(0)；K1 持久化（写影子块 +0x1D +
    pack_fill + commit）；清 val_mode；值标签文本按新状态刷新（f26B3C 置文本 +
    f2A774 挂 ASCII 字体）。
    """
    f.push([4, 5, 6], lr=True)
    f.load32(5, STATE_BYTE)
    f.ldrb(4, 5, 0)
    f.adds3(4, 4, 1)
    f.cmp(4, 3)
    f.bcond(_COND_LO, "keep")                 # 0→1→2 循环，3 归零
    f.movs(4, 0)
    f.label("keep")
    f.strb(4, 5, 0)
    # ---- K1 持久化：+0x1D = KEY三态&3 | OD11<<2（14 号 §5 位域扩展）→ pack_fill → commit
    #      （原版 UI 立即保存同款调用对；pack_fill 重建影子块 32B 但唯独不写 +0x1D，
    #      刚写的编码值原样保留进 Flash 页；r4 保持纯三态值 0..2，值标签选择仍用 r4）
    f.load32(5, OD11_FLAG)
    f.ldrb(6, 5, 0)
    f.and_i(6, 6, 1)
    f.lsls_i(6, 6, 2)                         # OD11<<2
    f.orrs(6, 4)                              # | KEY 三态
    f.load32(5, KEY_PERSIST_ADDR)
    f.strb(6, 5, 0)
    f.bl(PACK_FILL_FN)
    f.bl(COMMIT_FN)
    # ---- 状态已切换：立即按新状态把同步字写回 CC2500（RF2 + RF1），
    #      修复「关 KEY 后需重启才能被原版协议引闪」（docs/20_keyoff_resync.md）。
    #      点击 14 项必然改变状态（0→1→2→0），故无条件重下发，无需变化判断。
    f.bl(RESYNC_VA)
    # 清值调节模式（行 13 不进 val_mode；若残留自其它行的调节态则一并复位）
    f.load32(5, RAM_VAL_MODE)
    f.movs(0, 0)
    f.strb(0, 5, 0)
    # 值标签文本刷新
    f.load32(6, POOL_VAL14)
    f.ldr(0, 6, 0)
    _asm_val_str_select(f, 4)
    f.movs(2, 0)
    f.bl(LVG_STYLE_DEF)
    f.ldr(0, 6, 0)
    f.load32(1, FONT_ASCII)
    f.movs(2, 0)
    f.bl(LVG_ATTR774)
    f.pop([4, 5, 6], pc=True)


def _asm_activate14(f: _Fn, click_va: int) -> None:
    """tail_activate14：r0 = 目标 page id（激活漏斗入口陷阱）。

    菜单点击分发器（0x08016A4E，见 08 v2 §根因）把行 12/13 都送 funnel(5)
    （P1b：cmp #0xC → #0xD）。此处以 cur_page==2 && sel_row==13 识别第 14 项点击：
    调 tail_click14 循环切换后直接返回（不销毁菜单页）；其余透明转发——
    行 12 照常进入设备信息页，所有原版路径不受影响。
    """
    f.cmp(0, 5)
    f.bcond(_COND_NE, "fwd")
    f.load32(1, RAM_CUR_PAGE)
    f.ldrb(1, 1, 0)
    f.cmp(1, 2)
    f.bcond(_COND_NE, "fwd")
    f.load32(1, RAM_SEL_ROW)
    f.ldrb(1, 1, 0)
    f.cmp(1, 13)
    f.bcond(_COND_NE, "fwd")
    # ---- 第 14 项点击：循环切换后直接返回调用点（0x08016AE0 处重绘标志=1）
    f.push([4, 5, 6], lr=True)
    f.bl(click_va)
    f.pop([4, 5, 6], pc=True)
    # ---- 其余：重执行原版 prologue 并透明转发
    f.label("fwd")
    f.push([4, 5, 6], lr=True)                # 70 B5
    f.mov(4, 0)                               # 04 46
    f.bw(FUNNEL_BODY)


def _asm_sync_dispatch(f: _Fn) -> None:
    """tail_sync_dispatch：sync_writer 三态分发（S1 陷阱，位于原 adds/udiv 处）。

    进入时 r4=50024（原版 movw 未改）、r6=id、r5 未定义；两条路径均汇合到
    0x08016BD8（写 SYNC1/SYNC0）。状态 0（关）→ adds/udiv 原版算法；
    1/2（开/抗重放）→ KEY^(ID&0x7F)，KEY 从尾部数据区 word 装载。
    开机 RAM 清零 → 默认状态 0 = 原版算法（与 4 个调用点全兼容）。
    """
    f.load32(0, STATE_BYTE)
    f.ldrb(0, 0, 0)
    f.cmp(0, 0)
    f.bcond(_COND_EQ, "fact")
    f.load32(1, KEY_WORD_VA)
    f.ldr(4, 1, 0)
    f.ubfx(6, 6, 0, 7)
    f.eors(4, 6)
    f.bw(SYNC_RESUME)
    f.label("fact")
    f.adds3(6, 6, 1)
    f.udiv(4, 4, 6)
    f.bw(SYNC_RESUME)


def _asm_sync1_dispatch(f: _Fn) -> None:
    """sync1_dispatch：RF1（Sub / 外部模块）三态分发（S2 陷阱，0x0800CECA）。

    与 `_asm_sync_dispatch` 逻辑等价，**寄存器角色镜像对称**：进入时 r6=50024
    （原版 movw 未改）、r4=id；两条路径均汇合到 0x0800CED0。
    - 状态 0（关）：`adds r4,#1` + `udiv r4,r6,r4` → 原版 50024/(id+1)（结果在 r4，
      与后续 `lsrs r1,r4,#8` 一致）；
    - 状态 1/2（开/抗重放）：`r4 = KEY ^ (id & 0x7F)`，KEY 从尾部数据区字装载，
      不进入代码字节（与 S1 同款设计：apply 的补丁表不含密钥）。
    槽位复用第五轮释放的 256 B 保留槽（BADGE_RESERVED_VA = 0x08065900）。
    """
    f.load32(0, STATE_BYTE)
    f.ldrb(0, 0, 0)
    f.cmp(0, 0)
    f.bcond(_COND_EQ, "fact")
    f.load32(1, KEY_WORD_VA)
    f.ldr(1, 1, 0)
    f.ubfx(4, 4, 0, 7)
    f.eors(4, 1)
    f.bw(SYNC1_RESUME)
    f.label("fact")
    f.adds3(4, 4, 1)
    f.udiv(4, 6, 4)
    f.bw(SYNC1_RESUME)


def _asm_resync(f: _Fn) -> None:
    """resync_rf：按**当前**三态字节 + 全局 RF id 立即把两路同步字写回芯片。

    修复「关闭 KEY 后必须重启才能被原版协议引闪」：状态字节只影响 *下一次*
    sync_writer 调用，CC2500 里已写入的 SYNC1/SYNC0 不会自己变；而从 KEY/AR
    点回「关」时，主循环的变化检测只比对 ID/频道（`0x080164B8`），状态位变化
    不在其视野内 → 芯片一直停在私有同步字，原版引闪器对不上。

    本段由 click14 在「状态写入 + 落盘」之后调用：
      - RF2（内置 2.4G）：`sync_writer(id)` = 0x08016BB4，自带 SIDLE→写 SYNC1/0
        →SCAL→SRX 全流程，读到状态 0 就走原版 50024/(id+1)；
      - RF1（Sub/433）：`sync1(id)` = 0x0800CEAC，同构流程（GPIO 位脉冲 SPI，
        固定 8 拍、无死等，模块不在也只会盲写）。
    id 取原版 RF 配置块 `0x200009AC+0x12`（4 处 RF2 调用点 + 0x0800E89A RF1
    调用点同源），因此不新增任何 RAM 变量，也不与 KEY 数据字耦合。
    """
    f.push([4], lr=True)
    f.load32(0, RF_ID_ADDR)
    f.ldrb(0, 0, 0)
    f.bl(SYNC_FN)
    f.load32(0, RF_ID_ADDR)
    f.ldrb(0, 0, 0)
    f.bl(RF1_SYNC_FN)
    f.pop([4], pc=True)


def _asm_restore_key(f: _Fn) -> None:
    """tail_restore_key：K2 boot 恢复尾钩（0x08015C22 的 b.w 目标，12_persistence.md §8
    + 14 号 §5 位域扩展）。

    进入时 r2=0x20000034（0x08015C20 刚装好）、ip=r12=影子块基址（未受影响）。
    读影子块 +0x1D = KEY三态&3 | OD11<<2（合法 0..6）→ 解码：v>6（首刷垃圾/0xFF）双 0；
    key=v&3（>2 归 0，覆盖 v==3）、od=(v>>2)&1 → 写 0x200005A0 / OD11_FLAG 0x200005AA →
    pop 恢复 r0-r2 → 重放被替换指令 ldrb.w r0,[ip,#0x1a] → b.w 0x08015C26 回原流。
    不触碰 ip/r2/r3-r12；返回点下一条 strb 不依赖标志位（lsrs/cmp 破坏 NZCV 无碍）。
    """
    f.push([0, 1, 2])
    f.load32(0, KEY_PERSIST_ADDR)
    f.ldrb(1, 0, 0)                           # v = +0x1D
    f.movs(2, 0)                              # od 默认 0
    f.cmp(1, 6)
    f.bcond(_COND_LS, "ok")
    f.movs(1, 0)                              # >6（首刷垃圾/0xFF）→ key 0
    f.b("store")
    f.label("ok")
    f.lsrs_i(2, 1, 2)                         # od = v>>2
    f.and_i(2, 2, 1)
    f.and_i(1, 1, 3)                          # key 位
    f.cmp(1, 2)
    f.bcond(_COND_LS, "store")
    f.movs(1, 0)                              # key 位 >2（v==3）→ 0
    f.label("store")
    f.load32(0, STATE_BYTE)
    f.strb(1, 0, 0)
    f.load32(0, OD11_FLAG)
    f.strb(2, 0, 0)
    f.movs(1, 0)
    f.strb(1, 0, TTL_PROFILE - OD11_FLAG)
    f.pop([0, 1, 2])
    f.ldrb_w(0, 12, 0x1A)                     # 重放 ldrb.w r0,[ip,#0x1a]（9c f8 1a 00）
    f.bw(K2_RESUME)


# ---- 1.1/1 安全满放档 OD11（14_overdrive_11.md §6 八站点，实施版）----


def _od11_redraw(f: _Fn) -> None:
    """置重绘请求标志 0x2000011B=1（ip 作指针，r0 作值——两寄存器均为死值/scratch）。"""
    f.load32(12, RAM_REDRAW)
    f.movs(0, 1)
    f.strb_w(0, 12, 0)


def _od11_flag_set(f: _Fn, val: int) -> None:
    """OD11_FLAG = val。push/pop {r3,r5} 保护——RF 站点现场寄存器活性不可证，一律入栈。"""
    f.push([3, 5])
    f.load32(3, OD11_FLAG)
    f.movs(5, val)
    f.strb_w(5, 3, 0)
    f.pop([3, 5])


def _asm_od11_scale(f: _Fn) -> None:
    """od11_scale：P1 洞目标（能量函数 0x08015FEC 入口，r0=d、r1=V、r2=495）。

    OD11 且 mode&3!=1（HSS 整体排除）→ d×8/5 + cap 9000 复刻原版 muls/udiv 流；
    否则复刻被替换前 4B（ldr r3,[pc,#0x2C] 池值 0x20000028 直载 + ldrb r3,[r3,#0xC]）
    后 b.w 0x08015FF0 回原流——原 44B 区（含 0x0801601C 池 0x20000028 与 0x08016020
    池 0x200009AC）逐字节不变。ip/r3 为 AAPCS scratch；push {r0} 保持 SP 4 对齐。
    """
    f.push([0])                               # 备份 d
    f.load32(12, RAM_MODE34)
    f.ldrb_w(0, 12, 0)
    f.and_i(0, 0, 3)
    f.cmp(0, 1)
    f.bcond(_COND_EQ, "notod")                # HSS（mode&3==1）整体排除
    f.load32(12, OD11_FLAG)
    f.ldrb_w(0, 12, 0)
    f.cmp(0, 0)
    f.bcond(_COND_EQ, "notod")
    f.pop([0])                                # d
    f.movs(3, 5)
    f.lsls_i(0, 0, 3)                         # d*8
    f.udiv(0, 0, 3)                           # d*8/5（4500 -> 7200）
    f.cmp_r(1, 2)                             # V >= 495 → 返回缩放后 d
    f.bcond(_COND_HS, "ret")
    f.muls(2, 2)                              # 495^2
    f.muls(2, 0)                              # d'×495^2
    f.muls(1, 1)                              # V^2
    f.udiv(1, 2, 1)                           # d'×(495/V)^2
    f.load16(0, 0x2328)                       # cap 9000（原版 movw #0x157C=5500 保持原版）
    f.cmp_r(1, 0)
    f.bcond(_COND_HS, "ret")
    f.uxth(0, 1)
    f.label("ret")
    f.bx_lr()
    f.label("notod")
    f.pop([0])
    f.load32(12, 0x20000028)                  # 复刻 ldr r3,[pc,#0x2C]（pool 0x0801601C）
    f.ldrb_w(3, 12, 0xC)                        # 复刻 ldrb r3,[r3,#0xC]
    f.bw(0x08015FF0)


def _asm_od11_inc(f: _Fn) -> None:
    """od11_inc：P3 洞目标（F_F 增强入口 0x080112E8，RAM 全上下文无寄存器实参）。

    mode&3==2 → val=[117]，否则 [116]；val==0 且 !OD11 → 置 OD11+重绘+bx lr（进入 1.1/1）；
    val==0 且 OD11 → bx lr 维持；val!=0 → 归一化清 OD11 后复刻 push.w 回原版流程。
    """
    f.load32(12, RAM_MODE34)
    f.ldrb_w(0, 12, 0)
    f.and_i(0, 0, 3)
    f.cmp(0, 2)
    f.bcond(_COND_NE, "loc116")
    f.load32(12, RAM_VAL117)
    f.b("chk")
    f.label("loc116")
    f.load32(12, RAM_VAL116)
    f.label("chk")
    f.ldrb_w(0, 12, 0)
    f.cmp(0, 0)
    f.bcond(_COND_NE, "norm")
    f.load32(12, OD11_FLAG)
    f.ldrb_w(0, 12, 0)
    f.cmp(0, 0)
    f.bcond(_COND_NE, "hold")
    f.movs(0, 1)
    f.strb_w(0, 12, 0)                          # OD11=1（9.9→10.0 之外的增强一步）
    _od11_redraw(f)
    f.bx_lr()
    f.label("hold")
    f.bx_lr()                                 # 已在 1.1/1：维持
    f.label("norm")
    f.load32(12, OD11_FLAG)
    f.movs(0, 0)
    f.strb_w(0, 12, 0)                          # 归一化：val!=0 一律清 OD11
    f.raw(bytes.fromhex("2de9f05f"))          # 复刻 F_F 首指令 push.w {r4..ip,lr}
    f.bw(0x080112EC)


def _asm_od11_dec(f: _Fn) -> None:
    """od11_dec：P2 洞目标（F_A 减弱入口 0x0800DA58）。

    OD11 且 [116]==0 → 清 OD11+重绘+bx lr（减弱一步 = 回 1/1，val 不动）；OD11 且
    [116]!=0 → 归一化清 OD11 回原版（TTL 退出/HSS 切换/模式变更自然归位）；!OD11 → 原版。
    """
    f.load32(12, OD11_FLAG)
    f.ldrb_w(0, 12, 0)
    f.cmp(0, 0)
    f.bcond(_COND_EQ, "fwd")
    f.load32(12, RAM_VAL116)
    f.ldrb_w(0, 12, 0)
    f.cmp(0, 0)
    f.bcond(_COND_NE, "norm")
    f.movs(0, 0)
    f.load32(12, OD11_FLAG)
    f.strb_w(0, 12, 0)                          # OD11=0（回 1/1）
    _od11_redraw(f)
    f.bx_lr()
    f.label("norm")
    f.load32(12, OD11_FLAG)
    f.movs(0, 0)
    f.strb_w(0, 12, 0)
    f.label("fwd")
    f.raw(bytes.fromhex("2de9f05f"))          # 复刻 F_A 首指令 push.w
    f.bw(0x0800DA5C)


def _asm_od11_rf(f: _Fn, kind: str, beq_tgt: int | None, resume: int,
                 strb_reg: int, direct_store_reg: int | None = None,
                 exit_va: int | None = None, full_sat: int = POWER_SAT_1024) -> None:
    """rf_od11_<site>：P4..P7 洞目标（每站一体，逐指令复刻原版对）。

    r2==0xFE 且非 HSS（G:r7 / F_J:sb==1 放行原版钳位）→ 变量=0 + OD11=1 + 跳本站出口：
    [116] 类无下限走 r2=0 复刻自然落位；g2 的 [117] 有 0x14 下限（0x08014CCA）必须
    直写绕过（r0=&117 现场寄存器）。其余码（普通功率码 / 0xFF TTL / HSS 0xFE）清 OD11
    （TTL 退出/普通码覆盖/HSS 退出均自然归位）后复刻原版对：
    G 站 = cmp r2,#0xFF + 条件 b.w beq_tgt（远跳等值路径，标志位语义不变）+ b.w resume；
    F_J 站 = cmp r2,#0x64（1/1024 新阈值，承接原 A10/A12）+ strb r2,[rX] + b.w resume。
    """
    f.cmp(2, 0xFE)
    f.bcond(_COND_NE, "clear")
    if kind == "g":
        f.cmp(7, 1)
    else:
        f.raw(bytes.fromhex("b9f1010f"))      # cmp.w sb,#1（F_J HSS 标志）
    f.bcond(_COND_EQ, "clear")
    f.movs(2, 0)                              # 0xFE -> 满放档 val=0
    if direct_store_reg is not None:
        f.strb(2, direct_store_reg, 0)        # g2：直写 [117]=0（绕过 0x14 下限）
    _od11_flag_set(f, 1)
    if kind == "j":
        # The second radio resumes after the displaced store and compare.
        f.strb(2, strb_reg, 0)
        f.cmp(2, full_sat)
    f.bw(exit_va if exit_va is not None else resume)
    f.label("clear")
    _od11_flag_set(f, 0)
    f.label("repl")
    if kind == "g":
        f.cmp(2, 0xFF)                        # 复刻 cmp r2,#0xFF（标志位）
        f.bcond(_COND_NE, "fwd")
        f.bw(beq_tgt)                         # TTL 等值路径（bcond 16 位不够远，b.w 替代）
        f.label("fwd")
    else:
        f.cmp(2, full_sat)                    # 复刻 cmp r2,#<full_sat>（原 A10/A12 阈值；1/1024=0x64）
        f.strb(2, strb_reg, 0)                # 复刻 strb r2,[rX]
    f.bw(resume)


def _asm_od11_disp(f: _Fn) -> None:
    """od11_disp：P8 洞目标（0x08013990，r0=r5%10、r5=100−val、r4=显示结构）。

    2026-12-06 第六轮真机反馈修订（15 号修复历史 R6 A）：**"1+/1" 改回 "1.1/1"，分子字体大小
    与原版分子保持一致**。第四~五轮为 "+" 建立的机制（P9 cave/plus_anchor/独立 '+' 字体）
    整体撤除，本段只动分子/斜杠/分母三个原版 label 与子标签：
      - 分子（[r4+0x90]）：set_text "1.1"（尾部数据区 STR_OD11_NUM11_VA）+ set_font
        0x0804C990（'1' bh21 与原版分子 0x0804B0AC 同高、含 '.'；_line_height 21 —— 本就
        是 W-D 给 "1024" 用的小字库，**零改动纯引用**）+ set_pos(0x4B,0x40)（原版 y）；
      - "+"（[r4+0xA0]）：**显式 LVG_HIDE** —— 本分支 b.w 0x08013AA6 会绕过原版
        0x08013A92 的 "+"-hide（0x08013A9C..A4），不 hide 则从分档位（工厂显示 "+0.x"）
        切到 1.1/1 后 "+" 残留；坐标/字库一概不碰（原版 0x08013ACA 的 align_to 每次照跑，
        对象已隐藏，视觉无影响）；
      - slash：set_pos(0x78, 0x40)；分母：set_pos(0x8C, 0x3F)。
      布局核算（adv：分子 "1.1" 39.7、slash 17.6、分母 36.6）：
      分子 75..114.7、slash 120..137.6、分母 140..176.6 < 320 ✓。
    子标签（[r4+0x9C]）置原版空串 0x08013D44，然后 b.w 0x08013AA6 继续原版 band 定尺寸。
    每次执行不做缓存快路径（抗页面重建）。其余路径先调 od11_num_restore 复原
    （分子文本/字库/位置 + slash/分母坐标），再复刻原版分支。
    """
    f.cmp(0, 0)
    f.bcond(_COND_NE, "repl")
    f.cmp(5, 0x64)                            # r5==100 ⇔ val==0
    f.bcond(_COND_NE, "empty")
    f.load32(12, OD11_FLAG)
    f.ldrb_w(0, 12, 0)
    f.cmp(0, 0)
    f.bcond(_COND_EQ, "empty")
    # ---- OD11 & val==0：1.1/1（分子文本 "1.1" + 原版同高字库；每次执行，抗页面重建）
    f.ldr_w(0, 4, 0x90)                         # 分子 label
    f.load32(1, STR_OD11_NUM11_VA)              # "1.1"（尾部数据区 4B）
    f.movs(2, 0)
    f.bl(LVG_SET_TEXT)                          # 分子文本 → "1.1"
    f.ldr_w(0, 4, 0x90)                         # 分子 label
    f.load32(1, FONT_NUM_11)                    # 0x0804C990：'1' bh21 == 原版分子同高 + 含 '.'
    f.movs(2, 0)
    f.bl(LVG_ATTR774)                           # 分子字号 = 原版分子字号
    f.ldr_w(0, 4, 0x90)
    f.movs(1, OD11_NUM_X)
    f.movs(2, OD11_NUM_Y)
    f.bl(LVG_SET_POS)                           # 分子 (0x4B,0x40)：原版分子基线
    f.ldr_w(0, 4, 0xA0)                         # "+" label
    f.movs(1, 1)
    f.bl(LVG_HIDE)                              # 必须显式隐藏：b.w 0x08013AA6 绕过原版 hide
    f.ldr_w(0, 4, 0x98)                         # "/" 静态
    f.movs(1, OD11_SLASH_X)
    f.movs(2, OD11_Y_SLASH)
    f.bl(LVG_SET_POS)                           # slash (0x78,0x40)
    f.ldr_w(0, 4, 0x94)                         # 分母
    f.movs(1, OD11_DENOM_X)
    f.movs(2, OD11_DENOM_Y)
    f.bl(LVG_SET_POS)                           # 分母 (0x8C,0x3F)
    f.ldr_w(0, 4, 0x9C)                         # 子标签
    f.load32(1, OD11_EMPTY_STR_VA)              # 原版空串 0x08013D44
    f.movs(2, 0)
    f.bl(LVG_SET_TEXT)
    f.bw(0x08013AA6)                          # 继续原版 band 定尺寸（"+" 已隐藏，无需跳过 hide）
    f.label("repl")
    f.bl(OD11_NUM_RESTORE_VA)
    f.bw(0x08013994)
    f.label("empty")
    f.bl(OD11_NUM_RESTORE_VA)
    f.bw(0x08013A92)


def _asm_od11_num_restore(f: _Fn) -> None:
    """退出 1.1/1 态：分子文本/字库/位置 + slash/分母坐标复原（15 号修复历史 R6 B；r4=显示结构）。

    2026-12-06 第六轮：**"+" 相关复原全部删除**（不再改 "+" 的字库/坐标 —— 原版
    0x08013ACA 的 align_to 每档自行对位，其字库始终是原版 0x0804C374）。段内 5 连调用，
    无缓存守卫、每次执行（幂等、便宜），r5 不参与（任何档位同一结果）：
    1. set_text([r4+0x90], 0x0802EC40) —— 原版分子串 "1"（实测 31 00）；
    2. set_font([r4+0x90], 0x0804B0AC) —— 原版分子字库（line_height 21 / base_line 2）；
    3. set_pos([r4+0x90], 0x4B, 0x40) —— 原版分子位；
    4. set_pos([r4+0x98], 0x5C, 0x40) —— slash 原版位；
    5. set_pos([r4+0x94], 0x6D, 0x3F) —— 分母原版位。
    其他档位（含十进制）由此保持原版样式逐字节一致。不隐藏/显示 "+"（repl 路径随后原版
    会 show 它；empty 路径原版 0x08013A92 会 hide）。r4 由 push/pop 保存恢复。
    """
    f.push([4], lr=True)
    f.ldr_w(0, 4, 0x90)                       # 分子 label
    f.load32(1, STR_OD11_NUM1_VA)             # 原版分子串 "1"
    f.movs(2, 0)
    f.bl(LVG_SET_TEXT)                        # ① 文本复原
    f.ldr_w(0, 4, 0x90)
    f.load32(1, FONT_NUM_FACTORY)             # 原版分子字库 0x0804B0AC
    f.movs(2, 0)
    f.bl(LVG_ATTR774)                         # ② 字库复原
    f.ldr_w(0, 4, 0x90)
    f.movs(1, OD11_NUM_RESTORE_X)
    f.movs(2, OD11_NUM_RESTORE_Y)
    f.bl(LVG_SET_POS)                         # ③ 分子回工厂位（0x4B,0x40）
    f.ldr_w(0, 4, 0x98)                       # slash 工厂位
    f.movs(1, OD11_SLASH_RESTORE_X)
    f.movs(2, OD11_Y_SLASH)
    f.bl(LVG_SET_POS)                         # ④ slash 回工厂位（0x5C,0x40）
    f.ldr_w(0, 4, 0x94)                       # 分母工厂位
    f.movs(1, OD11_DENOM_RESTORE_X)
    f.movs(2, OD11_DENOM_Y)
    f.bl(LVG_SET_POS)                         # ⑤ 分母回工厂位（0x6D,0x3F）
    f.pop([4], pc=True)


def _asm_od11_denom_font(f: _Fn) -> None:
    """denom_font_hook：W-D 洞目标（0x08013AA6 分档判定，r5=100−val、r4=显示结构）。

    §10.1.B 字宽实测："1024" 146.5px 溢出 band1 固定箱宽 136px —— val≥0x5B（r5≤9，
    分母恰为 "1024"）时分母 label（[r4+0x94]）换子标签字库 0x0804C990（63.8px 零溢出），
    其余档换回 0x0804AF04；0x200005AB 缓存去抖（同态零 LVGL 写，仿 13 号 badge_apply），
    512↔1024 档往返自愈。尾部复刻 B17 cmp r5,#0x27 + bhi 0x08013AB4（bcond 16 位不够远，
    以 bls 近跳 cave 内 trampoline + 双 b.w 等价承接）。r0-r2 为上游 label 调用死值，
    r4 只读不动；b.w 进出不动栈，lr 供 cave 内 bl LVG_ATTR774 使用。
    """
    f.load32(12, DENOM_FONT_CACHE)
    f.ldrb_w(0, 12, 0)
    f.cmp(5, 9)                               # r5≤9 ⇔ 分母恰为 "1024"
    f.bcond(_COND_LS, "small")
    f.cmp(0, 0)                               # 非 1024 档：缓存 0 → 已是正常字体
    f.bcond(_COND_EQ, "repl")
    f.movs(0, 0)
    f.strb_w(0, 12, 0)
    f.ldr_w(0, 4, 0x94)                       # 分母 label
    f.load32(1, FONT_DENOM_BIG)
    f.movs(2, 0)
    f.bl(LVG_ATTR774)
    f.b("repl")
    f.label("small")
    f.cmp(0, 1)                               # 1024 档：缓存 1 → 已是小字库
    f.bcond(_COND_EQ, "repl")
    f.movs(0, 1)
    f.strb_w(0, 12, 0)
    f.ldr_w(0, 4, 0x94)
    f.load32(1, FONT_DENOM_SMALL)
    f.movs(2, 0)
    f.bl(LVG_ATTR774)
    f.label("repl")
    f.cmp(5, 0x27)                            # 复刻 B17（r5 基 0x64−val 的 +0x14 配对）
    f.bcond(_COND_LS, "band1")
    f.bw(0x08013AB4)                          # r5>0x27 → band2 检查（原版流）
    f.label("band1")
    f.bw(0x08013AAA)                          # r5≤0x27 → band1 体（原版流）


def _asm_od11_wl(f: _Fn, sat: int = POWER_SAT_1024) -> None:
    """wl_hook：W-A 洞目标（0x08015C6A 链头，r1=settings[+6] 原值、r3=默认饱和值、
    r6=&117、[117] 已由 0x08015C68 strb 落位）。

    拦截新增合法值与链头语义值：0x5A（1/512 档，恒拦）、sat（=0x64 时为 1/1024 档；
    sat=0x5A 时与上一条重合，跳过避免重复比较）、0x32（被替换首槽 cmp r1,#0x32 的 beq
    原语义）直接 b.w 0x08015C92（保留原值）；其余值复刻链头 cmp r1,#0x32（供 0x08015C6E
    bgt 消费标志）后 b.w 回原版 cmp 链——原版其余 6 槽合法值、默认回写、
    0x08015C7E 活代码全部原样。flags 语义与原版逐位一致。
    """
    f.cmp(1, POWER_SAT_512)                   # 1/512 档恒为合法值
    f.bcond(_COND_EQ, "ok")
    if sat != POWER_SAT_512:                  # sat=0x5A 时与上一条重合，去重
        f.cmp(1, sat)
        f.bcond(_COND_EQ, "ok")
    f.cmp(1, 0x32)
    f.bcond(_COND_EQ, "ok")                   # 复刻被替换首槽的 beq 0x08015C92
    f.cmp(1, 0x32)                            # 复刻链头比较（C6E bgt 的标志源）
    f.bw(0x08015C6E)
    f.label("ok")
    f.bw(0x08015C92)


# ---- 主屏顶部 KEY 徽标（13_topbar_badge.md §6 样式定稿） ----


def _asm_badge_create(f: _Fn) -> None:
    """badge_create：C1 尾钩目标（b.w 进入，r4 = 0x200003E8 页面结构体基址）。

    创建单 label 徽标（父 = 主容器 [r4+4]）+ 挂 ASCII 字体 + TOP_MID(0,6) 对齐 +
    badge_style + badge_apply（首帧按状态落显隐，缓存预置 0xFF 强制首刷）；
    尾部重植 C1 原 10B（ldr r0,[r4,#4] + pop.w {r3-r8,sb,lr} + b.w invalidate）。
    该点 r5/r6 已死（原 pop.w 会重写）、r4 存活——用 r5 备份 r4、r6 作指针，
    全程不压栈（由重植 pop.w 恢复调用方现场），AAPCS 只写 r0-r3/r12 + r5/r6（死值）。
    第五轮（15 号修复历史 R5 §1）：色块改为常亮，不再有不透明度缓存/呼吸段 → create 只预置
    **状态缓存** 0xFF（BG_OPA=255 由 badge_style 一次性下发，此后无人再写 opa）。
    """
    f.mov(5, 4)                               # 备份页面结构体基址（r4 只读不动）
    f.ldr(0, 4, 4)                            # r0 = 主容器 [0x200003E8+4]
    f.bl(LVG_CREATE)
    f.load32(6, RAM_BADGE_LBL)
    f.str_(0, 6, 0)                           # [0x200005A4] = label 句柄（r6 保持指句柄槽）
    f.load32(0, RAM_BADGE_APPLIED)
    f.movs(1, 0xFF)
    f.strb(1, 0, 0)                           # 状态缓存 = 0xFF（强制首帧 apply 落显隐）
    f.ldr(0, 6, 0)                            # 重读句柄（r6 = RAM_BADGE_LBL）
    f.load32(1, FONT_ASCII)
    f.movs(2, 0)
    f.bl(LVG_ATTR774)                         # 固定 ASCII 字体 0x0803B1D4
    f.ldr(0, 6, 0)
    f.movs(1, BADGE_ALIGN_TOP_MID)            # lv_obj_align(label, TOP_MID, 0, 6)
    f.movs(2, BADGE_X_OFS)
    f.movs(3, BADGE_Y_OFS)
    f.bl(LVG_ALIGN)
    f.ldr(0, 6, 0)
    f.bl(BADGE_STYLE_VA)                      # radius/pad/bg_opa 胶囊样式（一次性）
    f.ldr(0, 6, 0)
    f.bl(BADGE_APPLY_VA)                      # 首帧按状态字节落显隐/文本/配色
    f.mov(4, 5)                               # 恢复 r4（重植指令要用）
    # 重植 C1 原 10B：ldr r0,[r4,#4] 与 pop.w {r3-r9,lr} 与位置无关，原字节照搬；
    # 末条 b.w 0x0802A8A8 是 PC 相对编码——必须按新地址重编码（照搬字节会指错目标，
    # Unicorn 实证：原字节直植后跳到 0x08061024 野地址）。
    f.raw(C1_BADGE_ORIG[:6])                  # ldr r0,[r4,#4] + pop.w {r3-r9,lr}（与位置无关）
    f.bw(LVG_INVALIDATE)                      # b.w 0x0802A8A8（新地址重编码）


def _asm_badge_style(f: _Fn) -> None:
    """badge_style：r0 = 徽标 label。radius16 / PAD_H8 / PAD_V5 / BG_OPA255（§6 定稿）。

    PAD_BOTTOM(0x11)/PAD_RIGHT(0x13) 无薄包装——直调公共实现 0x0802A45E
    （obj, prop, value, selector=0）。
    """
    f.push([4], lr=True)
    f.mov(4, 0)
    f.mov(0, 4)
    f.movs(1, BADGE_RADIUS)
    f.movs(2, 0)
    f.bl(LVG_ATTR73E)                         # prop 0x0B RADIUS
    f.mov(0, 4)
    f.movs(1, 255)
    f.movs(2, 0)
    f.bl(LVG_ATTR6CC)                         # prop 0x21 BG_OPA
    f.mov(0, 4)
    f.movs(1, BADGE_PAD_H)
    f.movs(2, 0)
    f.bl(LVG_PAD_LEFT)                        # prop 0x12 PAD_LEFT
    f.mov(0, 4)
    f.movs(1, BADGE_PAD_V)
    f.movs(2, 0)
    f.bl(LVG_PAD_TOP)                         # prop 0x10 PAD_TOP
    f.mov(0, 4)
    f.movs(1, PROP_PAD_RIGHT)
    f.movs(2, BADGE_PAD_H)
    f.movs(3, 0)
    f.bl(LVG_STYLE_COMMON)                    # prop 0x13 PAD_RIGHT（selector=0）
    f.mov(0, 4)
    f.movs(1, PROP_PAD_BOTTOM)
    f.movs(2, BADGE_PAD_V)
    f.movs(3, 0)
    f.bl(LVG_STYLE_COMMON)                    # prop 0x11 PAD_BOTTOM（selector=0）
    f.pop([4], pc=True)


def _asm_badge_apply(f: _Fn) -> None:
    """badge_apply：读三态字节 0x200005A0（>2 钳 0）→ 缓存去抖 → 显隐/文本/配色。

    状态 0 = 隐藏（add_flag 1）；1 = "KEY"+金块黑字；2 = "AR"+青块黑字。
    复用尾部数据区字符串 "KEY"@0x08065404 / "AR"@0x08065410。
    """
    f.push([4, 5, 6], lr=True)
    f.load32(5, STATE_BYTE)
    f.ldrb(4, 5, 0)
    f.cmp(4, 2)
    f.bcond(_COND_LS, "ok")
    f.movs(4, 0)                              # >2 钳 0（垃圾值兜底）
    f.label("ok")
    f.load32(5, RAM_BADGE_APPLIED)
    f.ldrb(0, 5, 0)
    f.cmp_r(0, 4)
    f.bcond(_COND_EQ, "ret")                  # 状态未变 → 零 LVGL 写
    f.strb(4, 5, 0)                           # 落缓存
    f.load32(6, RAM_BADGE_LBL)
    f.ldr(6, 6, 0)                            # r6 = label 句柄
    f.cmp(4, 0)
    f.bcond(_COND_NE, "st1")
    f.mov(0, 6)
    f.movs(1, 1)
    f.bl(LVG_HIDE)                            # 状态 0：隐藏
    f.b("ret")
    f.label("st1")
    f.cmp(4, 1)
    f.bcond(_COND_NE, "st2")
    f.mov(0, 6)
    f.movs(1, 1)
    f.bl(LVG_SHOW)
    f.mov(0, 6)
    f.load32(1, STR_TITLE14_VA)               # "KEY"
    f.movs(2, 0)
    f.bl(LVG_SET_TEXT)
    f.load32(0, BADGE_COLOR_KEY)              # 金 0x00FD9F0A
    f.bl(LVG_COLOR_MAKE)
    f.mov(1, 0)
    f.mov(0, 6)
    f.movs(2, 0)
    f.bl(LVG_BG_COLOR)                        # 块色 = 金（prop 0x20 BG_COLOR）
    f.movs(0, BADGE_TEXT_COLOR)               # 黑字
    f.bl(LVG_COLOR_MAKE)
    f.mov(1, 0)
    f.mov(0, 6)
    f.movs(2, 0)
    f.bl(LVG_ATTR75C)                         # 字色 = 黑
    f.b("ret")
    f.label("st2")
    f.mov(0, 6)
    f.movs(1, 1)
    f.bl(LVG_SHOW)
    f.mov(0, 6)
    f.load32(1, STR_AR_VA)                    # "AR"
    f.movs(2, 0)
    f.bl(LVG_SET_TEXT)
    f.load32(0, BADGE_COLOR_AR)               # 青 0x0000E5FF
    f.bl(LVG_COLOR_MAKE)
    f.mov(1, 0)
    f.mov(0, 6)
    f.movs(2, 0)
    f.bl(LVG_BG_COLOR)                        # 块色 = 青（prop 0x20 BG_COLOR）
    f.movs(0, BADGE_TEXT_COLOR)
    f.bl(LVG_COLOR_MAKE)
    f.mov(1, 0)
    f.mov(0, 6)
    f.movs(2, 0)
    f.bl(LVG_ATTR75C)
    f.label("ret")
    f.pop([4, 5, 6], pc=True)


def _asm_badge_poll(f: _Fn) -> None:
    """badge_poll：T1 每 tick 入口（bl 进入，lr = 0x0802C1D6）。

    守卫：句柄 [0x200005A4] 非 0 且 cur_page(0x200002EC)==1 → badge_apply
    （第五轮 15 号修复历史 R5 §1：用户要求取消闪烁 → 呼吸段与调用一并删除，此后再无任何
    不透明度写入，色块常亮；状态 0 仍隐藏）。无论守卫与否，尾部补回被替换的 bl ——
    pop {r4,lr} 后 b.w 0x080147A4（lr 未破坏，分发器返回 0x0802C1D6）。
    """
    f.push([4], lr=True)
    f.load32(4, RAM_BADGE_LBL)
    f.ldr(0, 4, 0)
    f.cmp(0, 0)
    f.bcond(_COND_EQ, "skip")
    f.load32(0, RAM_CUR_PAGE)
    f.ldrb(0, 0, 0)
    f.cmp(0, 1)
    f.bcond(_COND_NE, "skip")
    f.bl(BADGE_APPLY_VA)
    f.label("skip")
    f.pop([4], lr=True)
    f.bw(REDRAW_DISPATCH)


def _build_tail(key: int = 0, sat: int = POWER_SAT_1024) -> dict:
    """生成尾部镜像（TAIL_BASE..TAIL_END，0xFF 填充）与各段地址。

    key：KEY 数据字（KEY_WORD_VA）的值——只影响 4 B 数据，不影响任何代码地址；
    布局/地址常量用默认 key=0 生成，apply/verify 用真实 key 重建比对。
    sat：功率饱和值（0x64 / 0x5A）——影响 RF 洞内 cmp 立即数与白名单洞合法值；
    地址不变，仅指令立即数/洞体长度可能微差（槽位有足够余量）。
    """
    data = (ICON14_TEXT + TITLE14_TEXT + b"OFF\x00" + b"ON\x00\x00" + b"AR\x00\x00"
            + struct.pack("<I", key & 0xFFFF) + STR_OD11_NUM11)
    # 第六轮：尾部数据区 24B -> 28B（追加 "1.1\0" @STR_OD11_NUM11_VA = TAIL_DATA_VA+24）
    assert len(data) == 28, len(data)
    assert data[24:28] == b"1.1\x00" and TAIL_DATA_VA + 24 == STR_OD11_NUM11_VA
    assert TAIL_DATA_VA + len(data) <= FRACTION_TABLE_VA, "尾部数据区越过分母指针表"
    assert TAIL_DATA_VA + len(data) <= TAIL_END

    f_menu = _Fn(TAIL_BASE)
    _asm_menu14_build(f_menu)
    _patch_str_refs(f_menu, {2: [STR_ICON14_VA, STR_TITLE14_VA]})
    menu14 = f_menu.finalize()

    f_refresh = _Fn(_align4(f_menu.va))
    _asm_refresh14(f_refresh)
    refresh14 = f_refresh.finalize()

    click_va = _align4(f_refresh.va)
    f_click = _Fn(click_va)
    _asm_click14(f_click)
    click14 = f_click.finalize()

    act_va = _align4(f_click.va)
    f_act = _Fn(act_va)
    _asm_activate14(f_act, click_va)
    activate14 = f_act.finalize()

    sync_va = _align4(f_act.va)
    f_sync = _Fn(sync_va)
    _asm_sync_dispatch(f_sync)
    sync_dispatch = f_sync.finalize()

    rst_va = _align4(f_sync.va)
    f_rst = _Fn(rst_va)
    _asm_restore_key(f_rst)
    restore_key = f_rst.finalize()

    code_end = rst_va + len(restore_key)
    assert code_end <= TAIL_DATA_VA, "尾部代码超出数据区"

    # ---- 徽标段（13 号文档 §5.1 定稿槽位；每段必须装进自己的槽）
    # 0x08065900 槽承载 sync1_dispatch + resync_rf（见下），由段间 NOP 补齐其余空间。
    f_bc = _Fn(BADGE_CREATE_VA)
    _asm_badge_create(f_bc)
    badge_create = f_bc.finalize()
    f_bs = _Fn(BADGE_STYLE_VA)
    _asm_badge_style(f_bs)
    badge_style = f_bs.finalize()
    f_ba = _Fn(BADGE_APPLY_VA)
    _asm_badge_apply(f_ba)
    badge_apply = f_ba.finalize()
    f_bp = _Fn(BADGE_POLL_VA)
    _asm_badge_poll(f_bp)
    badge_poll = f_bp.finalize()
    assert BADGE_CREATE_VA + len(badge_create) <= BADGE_STYLE_VA, "badge_create 超槽"
    assert BADGE_STYLE_VA + len(badge_style) <= BADGE_APPLY_VA, "badge_style 超槽"
    assert BADGE_APPLY_VA + len(badge_apply) <= BADGE_RESERVED_VA, "badge_apply 超槽"
    assert BADGE_POLL_VA + len(badge_poll) <= BADGE_EMPTY_STR_VA, "badge_poll 超槽"
    badge_code_end = BADGE_POLL_VA + len(badge_poll)

    # ---- RF1（Sub/外部模块）同步字三态 dispatch：放进 0x08065900 槽的前 48 B
    # 不延长镜像（容器/刷写大小完全不变）。
    f_s1 = _Fn(BADGE_RESERVED_VA)
    _asm_sync1_dispatch(f_s1)
    sync1_dispatch = f_s1.finalize()
    assert BADGE_RESERVED_VA + len(sync1_dispatch) <= BADGE_POLL_VA, "sync1_dispatch 超槽"

    # ---- 同步字即时重下发段 resync_rf（修「关 KEY 需重启才可原版引闪」）
    #      同一槽剩余空间 0x08065930..0x08065950（32 B），不延长镜像。
    f_rs = _Fn(RESYNC_VA)
    _asm_resync(f_rs)
    resync = f_rs.finalize()
    assert BADGE_RESERVED_VA + len(sync1_dispatch) <= RESYNC_VA, "resync 与 sync1_dispatch 重叠"
    assert RESYNC_VA + len(resync) <= BADGE_POLL_VA, "resync 超槽"

    # ---- OD11 六段 + RF 四站（14 号 §6 尾部代码段；槽位定址，段间缝隙补 NOP）
    od11: dict[str, tuple[int, bytes]] = {}
    for name, va, asm in (
        ("od11_scale", OD11_SCALE_VA, _asm_od11_scale),
        ("od11_inc", OD11_INC_VA, _asm_od11_inc),
        ("od11_dec", OD11_DEC_VA, _asm_od11_dec),
        ("od11_rf_g1", OD11_RF_G1_VA,
         lambda f: _asm_od11_rf(f, "g", 0x08014CAA, 0x08014C96, None, full_sat=sat)),
        ("od11_rf_g2", OD11_RF_G2_VA,
         lambda f: _asm_od11_rf(f, "g", 0x08014CC6, 0x08014CBE, None,
                                direct_store_reg=0, exit_va=0x08014CD2, full_sat=sat)),
        ("od11_rf_j1", OD11_RF_J1_VA,
         lambda f: _asm_od11_rf(f, "j", None, 0x08016318, 3, full_sat=sat)),
        ("od11_rf_j2", OD11_RF_J2_VA,
         lambda f: _asm_od11_rf(f, "j", None, 0x08016344, 1, full_sat=sat)),
        ("od11_disp", OD11_DISP_VA, _asm_od11_disp),
        ("od11_num_restore", OD11_NUM_RESTORE_VA, _asm_od11_num_restore),
        ("od11_denom_font", DENOM_FONT_VA, _asm_od11_denom_font),
        ("od11_wl", WL_HOOK_VA, lambda f: _asm_od11_wl(f, sat)),
    ):
        ff = _Fn(va)
        asm(ff)
        blob = ff.finalize()
        od11[name] = (va, blob)
        assert va + len(blob) <= TAIL_END, "%s 超槽" % name
    assert OD11_DISP_VA + len(od11["od11_disp"][1]) <= BADGE_CREATE_VA, "od11_disp 超槽"
    assert OD11_NUM_RESTORE_VA + len(od11["od11_num_restore"][1]) <= DENOM_FONT_VA, \
        "od11_num_restore 超槽"

    image = bytearray(b"\xff" * (TAIL_END - TAIL_BASE))
    # 段间对齐缝隙补 NOP（0xBF00），保证 capstone 对整个代码区线性回读无死字节
    cursor = TAIL_BASE
    for va, blob in ((TAIL_BASE, menu14), (_align4(f_menu.va), refresh14),
                     (click_va, click14), (act_va, activate14), (sync_va, sync_dispatch),
                     (rst_va, restore_key)):
        while cursor < va:
            image[cursor - TAIL_BASE:cursor - TAIL_BASE + 2] = b"\x00\xbf"
            cursor += 2
        image[va - TAIL_BASE:va - TAIL_BASE + len(blob)] = blob
        cursor = va + len(blob)
    image[TAIL_DATA_VA - TAIL_BASE:TAIL_DATA_VA - TAIL_BASE + len(data)] = data
    # §11 无线分数字屏分母字符串表（11×char[4]，B16 literal 重定向目标；位于数据区与
    # badge 槽之间的 0xFF 空隙，不参与任何代码段回读）
    # §10 W-C 分母指针表 + 字符串块（12×4B 指针 @0x08065460 + 35B 串 @0x08065490，
    # B16 literal 重定向目标；位于数据区与 badge 槽之间的 0xFF 空隙，不参与代码段回读）
    fto = FRACTION_TABLE_VA - TAIL_BASE
    assert image[fto:fto + len(FRACTION_PTR_TABLE)] == b"\xff" * len(FRACTION_PTR_TABLE)
    image[fto:fto + len(FRACTION_PTR_TABLE)] = FRACTION_PTR_TABLE
    sto = FRACTION_STR_VA - TAIL_BASE
    assert image[sto:sto + len(FRACTION_STR_BLOCK)] == b"\xff" * len(FRACTION_STR_BLOCK)
    image[sto:sto + len(FRACTION_STR_BLOCK)] = FRACTION_STR_BLOCK
    # 徽标各段（槽位定址，段间缝隙补 NOP）+ RF1 sync1_dispatch（复用 0x08065900 保留槽）
    cursor = BADGE_CREATE_VA
    for va, blob in ((BADGE_CREATE_VA, badge_create), (BADGE_STYLE_VA, badge_style),
                     (BADGE_APPLY_VA, badge_apply), (BADGE_RESERVED_VA, sync1_dispatch),
                     (RESYNC_VA, resync), (BADGE_POLL_VA, badge_poll)):
        while cursor < va:
            image[cursor - TAIL_BASE:cursor - TAIL_BASE + 2] = b"\x00\xbf"
            cursor += 2
        image[va - TAIL_BASE:va - TAIL_BASE + len(blob)] = blob
        cursor = va + len(blob)
    image[BADGE_EMPTY_STR_VA - TAIL_BASE] = 0x00
    # OD11 段（0x08065B00..，段间缝隙补 NOP；badge 末尾到 OD11 首槽之间保持 0xFF）
    cursor = OD11_SCALE_VA
    for name in ("od11_scale", "od11_inc", "od11_dec", "od11_rf_g1", "od11_rf_g2",
                 "od11_rf_j1", "od11_rf_j2", "od11_disp", "od11_num_restore",
                 "od11_denom_font", "od11_wl"):
        va, blob = od11[name]
        # od11_disp/od11_num_restore 位于徽标槽之前/缝隙（< OD11_SCALE_VA），
        # 跨越式 NOP 填充会抹掉已写好的徽标各段——只在 OD11 主区内补 NOP。
        while cursor < va and cursor >= OD11_SCALE_VA:
            image[cursor - TAIL_BASE:cursor - TAIL_BASE + 2] = b"\x00\xbf"
            cursor += 2
        image[va - TAIL_BASE:va - TAIL_BASE + len(blob)] = blob
        cursor = va + len(blob)
    od11_code_end = cursor
    return {
        "image": bytes(image),
        "menu14_build": TAIL_BASE,
        "refresh14": _align4(f_menu.va),
        "click14": click_va,
        "activate14": act_va,
        "sync_dispatch": sync_va,
        "restore_key": rst_va,
        "code_end": code_end,
        "badge_create": BADGE_CREATE_VA,
        "badge_style": BADGE_STYLE_VA,
        "badge_apply": BADGE_APPLY_VA,
        "badge_reserved": BADGE_RESERVED_VA,
        "sync1_dispatch": BADGE_RESERVED_VA,   # RF1 三态 dispatch（复用保留槽）
        "resync": RESYNC_VA,                   # 同步字即时重下发（同槽剩余 30 B）
        "resync_end": RESYNC_VA + len(resync),
        "badge_poll": BADGE_POLL_VA,
        "badge_code_end": badge_code_end,
        "od11": od11,
        "od11_code_end": od11_code_end,
    }


# Both RF front ends call their A9 handlers with (group, property, value).
# These sites are reached only after the active group / broadcast filter.
_DIRECT_RX = (
    (0x080149C0, "f948dff8e8b3", 0x08063300, 0x08014A34),
    (0x08016044, "f44cf54b", 0x08063350, 0x080161B4),
)
_PROFILE_CHANGE = 0x08063480
_HSS_M = 0x080633A0
_HSS_LOW = 0x08063400
_M_INDEX = ((0x0800F0A2, 0x08063440), (0x0800F0EA, 0x08063460))


def _rf_power_sites(opts):
    from families import speedlite_direct

    for site, old, new, text in speedlite_direct.patches("ad100proii", TTL_PROFILE):
        if site < FILL_BAND_LO:
            yield site, old, new, text
    sat = _sat(opts)
    for site, raw, dest, _ in _DIRECT_RX:
        yield site, bytes.fromhex(raw), _branch(site, dest, False) + bytes.fromhex("00bf") * (
            len(raw) // 4 - 2), "Direct EV 分组接收"
    for site, dest in _M_INDEX:
        yield site, bytes.fromhex("c0b20870"), _branch(site, dest, False), "M 表索引保护"
    yield (0x0800F06A, bytes.fromhex("c0f14600"), _branch(0x0800F06A, _HSS_M, False),
           "M HSS 独立低档表")
    # Dial, sync transitions and both radio paths. Do not change the Multi
    # whitelist, TTL sentinel, charge limit or the thermal cutout.
    for va, old in (
        (0x0800DA7A, "4ff0460c"), (0x0800DB08, "3c28"), (0x0800DB3C, "4628"),
        (0x0800DC4E, "4628"), (0x08011308, "4ff04609"), (0x080114CE, "4628"),
        (0x08014ACC, "4628"), (0x08014AD0, "4620"), (0x08014CB0, "462a"),
        (0x08014CB4, "4621"), (0x08016148, "4628"), (0x0801614C, "4620"),
        (0x0801632C, "4629"), (0x08016338, "4621"),
    ):
        src = bytes.fromhex(old)
        buf = bytearray(src)
        buf[-2] = sat - 10 if va == 0x0800DB08 else sat
        yield va, src, bytes(buf), f"M HSS 范围与普通同步一致，最低 1/{1 << (sat // 10)}"


def _rf_segments(opts):
    from families import speedlite_direct

    for site, _, new, _ in speedlite_direct.patches("ad100proii", TTL_PROFILE):
        if site >= FILL_BAND_LO:
            yield site, new
    # Both radios reach this helper only for an already matched group.
    # Save once across repeated E5s. A C0 or B9 returns to stock dispatch.
    f = _Fn(_PROFILE_CHANGE)
    f.cmp(1, 0xE5)
    f.bcond(_COND_EQ, "change")
    f.cmp(1, 0xB9)
    f.bcond(_COND_EQ, "change")
    f.cmp(1, 0xC0)
    f.bcond(_COND_NE, "done")
    f.label("change")
    f.load32(3, TTL_PROFILE)
    f.load32(4, 0x20000021)
    f.ldrb(0, 3, 0)
    f.cmp(1, 0xE5)
    f.bcond(_COND_NE, "release")
    f.cmp(0, 0)
    f.bcond(_COND_NE, "borrow")
    f.ldrb(0, 4, 0)
    f.strb(0, 3, 1)
    f.label("borrow")
    f.movs(0, 1)
    f.strb(0, 3, 0)
    f.strb(0, 4, 0)
    f.movs(1, 0xB9)
    f.b("done")
    f.label("release")
    f.cmp(0, 0)
    f.bcond(_COND_EQ, "done")
    f.cmp(1, 0xC0)
    f.bcond(_COND_NE, "restore")
    f.cmp(2, 1)
    f.bcond(_COND_NE, "restore")
    f.strb(2, 3, 1)
    f.b("done")
    f.label("restore")
    f.ldrb(0, 3, 1)
    f.strb(0, 4, 0)
    f.movs(0, 0)
    f.strb(0, 3, 0)
    f.label("done")
    f.bx_lr()
    yield _PROFILE_CHANGE, f.finalize()

    for site, raw, dest, exit_va in _DIRECT_RX:
        f = _Fn(dest)
        f.cmp(1, 0xE0)
        f.bcond(_COND_LO, "stock")
        f.cmp(1, 0xE5)
        f.bcond(_COND_HI, "stock")
        f.bcond(_COND_NE, "consume")  # telemetry only
        f.cmp(0, 0x50)
        f.bcond(_COND_EQ, "consume")  # E5 broadcast is a preflash mask
        f.label("stock")
        f.push([0, 3, 4], lr=True)
        f.bl(_PROFILE_CHANGE)
        f.pop([0, 3, 4], lr=True)
        if site == 0x080149C0:
            f.load32(0, 0x20000091)
            f.load32(11, RAM_MODE34)
        else:
            f.load32(4, 0x20000091)
            f.load32(3, RAM_MODE34)
        f.bw(site + len(raw) // 2)
        f.label("consume")
        f.bw(exit_va)
        yield dest, f.finalize()

    # 70..0 retains the original table. Use a separate table for 71..sat
    # and rejoin at the existing PWM unpacker. Never subtract an unbounded
    # byte from the base, even during a mode switch with a stale TTL value.
    sat = _sat(opts)
    f = _Fn(_HSS_M)
    f.cmp(0, 70)
    f.bcond(_COND_LS, "stock")
    f.cmp(0, sat)
    f.bcond(_COND_LS, "low")
    f.movs(0, 70)
    f.label("stock")
    f.rsb_i(0, 0, 70)
    f.bw(0x0800F06E)
    f.label("low")
    f.movs(2, 0)
    f.strb(2, 1, 0)                   # valid index for other consumers
    f.raw(bytes.fromhex("4738"))       # subs r0, #71
    f.load32(1, _HSS_LOW)
    f.bw(0x0800F074)
    yield _HSS_M, f.finalize()

    # Extrapolate the 125 -> 102 compare ratio over the extra stops,
    # preserving period 30. These are experimental, uncalibrated levels.
    levels = (102, 83, 68, 55)
    curve = bytearray()
    for i in range(sat - 70):
        stop, part = divmod(i, 10)
        tick = (levels[stop] * (9 - part) + levels[stop + 1] * (part + 1) + 5) // 10
        curve += struct.pack("<H", (30 << 10) | tick)
    yield _HSS_LOW, bytes(curve)

    for site, dest in _M_INDEX:
        f = _Fn(dest)
        f.cmp(0, 100 if _use_display(opts) else 80)
        f.bcond(_COND_LS, "valid")
        f.movs(0, 0)                 # stale FF must not select table[101]
        f.label("valid")
        f.strb(0, 1, 0)
        f.bw(site + 4)
        yield dest, f.finalize()


def _fill_band_image(opts) -> bytes:
    """Only the registered RF and HSS segments may occupy the gap."""
    image = bytearray(b"\xff" * (FILL_BAND_HI - FILL_BAND_LO))
    for va, blob in _rf_segments(opts):
        o = va - FILL_BAND_LO
        assert 0 <= o and o + len(blob) <= len(image), "填充带段越界 @0x%08X" % va
        assert image[o:o + len(blob)] == b"\xff" * len(blob), "填充带段重叠 @0x%08X" % va
        image[o:o + len(blob)] = blob
    return bytes(image)


def _patch_str_refs(f: _Fn, reg_slots: dict) -> None:
    """把 load32(2, 0) 占位回填为真实字符串地址（占位序列按出现顺序消费）。

    占位必须是 8 B 的 ``movw r2,#0 + movt r2,#0`` 对，回填为等长的
    ``movw r2,#lo + movt r2,#hi``——**等长替换**保证后续指令的真实地址与
    汇编时编码基准一致（BL/BW 偏移不漂移），也避免残留 ``movt r2,#0``
    把已装载的高 16 位清零。
    """
    buf = bytes(f.buf)
    out = bytearray(buf)
    pos = 0
    pat = _movw(2, 0) + _movt(2, 0)
    for _reg, vas in reg_slots.items():
        for va in vas:
            idx = buf.find(pat, pos)
            assert idx >= 0 and idx % 2 == 0, "字符串占位不足或未对齐"
            out[idx:idx + 8] = _movw(2, va & 0xFFFF) + _movt(2, (va >> 16) & 0xFFFF)
            pos = idx + 8
    assert len(out) == len(buf), "占位回填必须等长（否则 BL/BW 目标整体漂移）"
    f.buf[:] = out


def _align4(x: int) -> int:
    return (x + 3) & ~3


_TAIL_CACHE: dict[tuple[int, int], dict] = {}


def _tail_for(key: int, sat: int = POWER_SAT_1024) -> dict:
    """按 (KEY, sat) 缓存的尾部镜像。

    地址常量与两者都无关（槽位定址），但 **RF 洞内的 cmp 立即数** 与 **白名单洞的合法值**
    随 sat 变化（sat=0x5A 时为 1/512 钳位），故 sat 必须进缓存键。
    """
    ck = (key & 0xFFFF, sat)
    if ck not in _TAIL_CACHE:
        _TAIL_CACHE[ck] = _build_tail(key, sat)
    return _TAIL_CACHE[ck]


_TAIL = _build_tail()                 # key=0：仅用于模块级地址常量
TAIL_MENU14_BUILD = _TAIL["menu14_build"]
TAIL_REFRESH14 = _TAIL["refresh14"]
TAIL_CLICK14 = _TAIL["click14"]
TAIL_ACTIVATE14 = _TAIL["activate14"]
TAIL_SYNC_DISPATCH = _TAIL["sync_dispatch"]
TAIL_SYNC1_DISPATCH = _TAIL["sync1_dispatch"]   # RF1（Sub/外部模块）三态 dispatch（0x08065900）
TAIL_RESTORE_KEY = _TAIL["restore_key"]


def build_sync_patch(key: int) -> list[tuple[int, bytes, str]]:
    """返回 [(va, 新字节, 说明)]；两处等长 6 B 替换（各 b.w dispatch + nop）：

    - S1 `0x08016BD2`（RF2 / 内置 CC2500，被除数 r4、id r6）；
    - S2 `0x0800CECA`（RF1 / Sub·外部模块，被除数 r6、id r4）。

    两处 `movw #0xC368` 均保持原版——"关"状态直接用它跑原版算法（KEY 不进代码字节，
    只在尾部数据区）。2026-12-06 补 S2（见 `docs/UPSTREAM-ALIGN.md` §3.1）。
    """
    return [
        (S1_SYNC_DIV, _branch(S1_SYNC_DIV, TAIL_SYNC_DISPATCH, link=False) + _nop(),
         "RF2 adds/udiv -> b.w tail_sync_dispatch(0x%08X)+nop（按状态字节走 原版/KEY 算法）"
         % TAIL_SYNC_DISPATCH),
        (S2_SYNC_DIV, _branch(S2_SYNC_DIV, TAIL_SYNC1_DISPATCH, link=False) + _nop(),
         "RF1 adds/udiv -> b.w sync1_dispatch(0x%08X)+nop（同一状态字节，寄存器角色镜像对称）"
         % TAIL_SYNC1_DISPATCH),
    ]


def build_menu14_patches() -> list[tuple[int, bytes, str]]:
    """第 14 项菜单 5 补丁点：[(va, 新字节, 说明)]。"""
    return [
        (P1_DOWN_CLAMP, bytes.fromhex("0d2d"), "P1 DOWN 键钳位 cmp r5,#12 -> #13"),
        (P1B_MENU_DISPATCH, bytes.fromhex("0d28"), "P1b 点击分发器 cmp r0,#12 -> #13（行13 改道 funnel(5)）"),
        (P2_BUILD_TAIL_BL, _branch(P2_BUILD_TAIL_BL, TAIL_MENU14_BUILD, link=True),
         "P2 构建尾部 bl 0x08012F94 -> bl tail_menu14_build(0x%08X)" % TAIL_MENU14_BUILD),
        (P3_REFRESH_ENTRY, _branch(P3_REFRESH_ENTRY, TAIL_REFRESH14, link=False),
         "P3 刷新入口 -> b.w tail_refresh14(0x%08X)" % TAIL_REFRESH14),
        (P4_FUNNEL_ENTRY, _branch(P4_FUNNEL_ENTRY, TAIL_ACTIVATE14, link=False),
         "P4 激活漏斗 -> b.w tail_activate14(0x%08X)" % TAIL_ACTIVATE14),
    ]


def build_persist_patches() -> list[tuple[int, bytes, str]]:
    """K2 持久化补丁：[(va, 新字节, 说明)]——0x08015C22 4B 槽 b.w tail_restore_key。"""
    return [
        (K2_HOOK_SITE, _branch(K2_HOOK_SITE, TAIL_RESTORE_KEY, link=False),
         "K2 boot 解包 ldrb.w r0,[ip,#0x1a] -> b.w tail_restore_key(0x%08X)"
         % TAIL_RESTORE_KEY),
    ]


def build_badge_patches() -> list[tuple[int, bytes, str]]:
    """主屏 KEY 徽标 2 补丁点（13 号文档 §3）：[(va, 新字节, 说明)]。

    C1 = 构建尾 10B 整体替换（b.w badge_create + 3×nop，原 10B 移入 badge_create 尾重植）；
    T1 = 主循环 bl badge_poll（poll 尾 b.w 补回 0x080147A4）。
    """
    return [
        (C1_BADGE_SITE, _branch(C1_BADGE_SITE, BADGE_CREATE_VA, link=False) + _nop() * 3,
         "C1 主屏构建尾 10B（ldr+pop.w+b.w invalidate）-> b.w badge_create(0x%08X)+3×nop"
         % BADGE_CREATE_VA),
        (T1_BADGE_SITE, _branch(T1_BADGE_SITE, BADGE_POLL_VA, link=True),
         "T1 主循环每 tick bl 0x080147A4 -> bl badge_poll(0x%08X)（poll 尾补回分发器）"
         % BADGE_POLL_VA),
    ]


BADGE_PATCH_SITES = (
    (C1_BADGE_SITE, C1_BADGE_ORIG, "C1 主屏构建尾（badge_create 重植源）"),
    (T1_BADGE_SITE, T1_BADGE_ORIG, "T1 主循环 UI 入口 bl"),
)


def build_power_patches() -> list[tuple[int, bytes, str]]:
    """功率解锁 1/1024（11 号文档 §8 + §10/§11 勘误 + §0.5 增量）27 处：[(va, 新字节, 说明)]——全部定长替换。"""
    return [(va, bytes.fromhex(new), desc) for va, _orig, new, desc in POWER_PATCH_SITES]


def build_od11_patches(sat: int = POWER_SAT_1024) -> list[tuple[int, bytes, str]]:
    """1.1/1 满放档 OD11（14 号文档 §6）八站点：[(va, 新字节, 说明)]——全部 4B 定长替换
    （b.w 尾部洞目标，capstone 回读 + Unicorn 行为级验证见 verify）。"""
    return [
        (P1_SCALE_SITE, _branch(P1_SCALE_SITE, OD11_SCALE_VA, link=False),
         "P1 能量函数入口 0x08015FEC 前 4B -> b.w od11_scale(0x%08X)（原 44B 区+池逐字节不变）" % OD11_SCALE_VA),
        (P2_DEC_SITE, _branch(P2_DEC_SITE, OD11_DEC_VA, link=False),
         "P2 F_A 入口 push.w -> b.w od11_dec(0x%08X)（减弱一步=回 1/1 / 归一化）" % OD11_DEC_VA),
        (P3_INC_SITE, _branch(P3_INC_SITE, OD11_INC_VA, link=False),
         "P3 F_F 入口 push.w -> b.w od11_inc(0x%08X)（增强越界进入 1.1/1）" % OD11_INC_VA),
        (P4_RF_G1_SITE, _branch(P4_RF_G1_SITE, OD11_RF_G1_VA, link=False),
         "P4 G[116] cmp#FF+beq -> b.w rf_od11_g1(0x%08X)（0xFE 转 1.1/1；TTL/HSS 原版复刻）" % OD11_RF_G1_VA),
        (P5_RF_G2_SITE, _branch(P5_RF_G2_SITE, OD11_RF_G2_VA, link=False),
         "P5 G[117] cmp#FF+beq -> b.w rf_od11_g2(0x%08X)（直写绕过 0x14 下限）" % OD11_RF_G2_VA),
        (P6_RF_J1_SITE, _branch(P6_RF_J1_SITE, OD11_RF_J1_VA, link=False),
         "P6 F_J[116] cmp#50+strb -> b.w rf_od11_j1(0x%08X)（洞内复刻 cmp#0x64 承接 A10）" % OD11_RF_J1_VA),
        (P7_RF_J2_SITE, _branch(P7_RF_J2_SITE, OD11_RF_J2_VA, link=False),
         "P7 F_J[117] cmp#50+strb -> b.w rf_od11_j2(0x%08X)（洞内复刻 cmp#0x64 承接 A12）" % OD11_RF_J2_VA),
        (P8_DISP_SITE, _branch(P8_DISP_SITE, OD11_DISP_VA, link=False),
         "P8 分数字屏整档判定 -> b.w od11_disp(0x%08X)（\"1.1/1\"：分子 set_text \"1.1\" + "
         "字库 0x0804C990 + \"+\"-hide + slash/分母右侧重排）" % OD11_DISP_VA),
    ]


# ---------------------------------------------------------------- 打补丁


# AD100Pro II V1.07. The optional KEY row keeps its native slot and state.
# The fourth low-power display table ends below 0x08063600. Budget each
# function separately so new code cannot grow into another segment.
_RX_BUILD = 0x08063600
_RX_REFRESH = 0x08063900
_RX_FOCUS = 0x08063A00
_RX_CLICK = 0x08063A80
_RX_RESTORE = 0x08063B80
_RX_PACK = 0x08063C00
_RX_RESET = 0x08063C80
_RX_RELEASE = 0x08063D00
_RX_RADIO = 0x08063E00
_RX_TEXT = 0x08064000
_RX_PREF = TTL_PROFILE + 2
_RX_POOL = 0x200005B0
_RX_BACKUP = 0x200005C0
_RX_ENERGY = 0x20000060
_RX_INDEX = 0x20000091
_RX_SLOT_COUNT = 6  # the next RAM structure starts at 0x20000066
_RX_TAG = 0xA0


def _rx_value(f, state):
    f.cmp(state, 1)
    f.bcond(_COND_EQ, "std")
    f.load32(1, _RX_TEXT + 8)
    f.b("str")
    f.label("std")
    f.load32(1, _RX_TEXT + 12)
    f.label("str")


def _rx_refresh(f, row):
    f.push([0, 3, 4, 5, 6, 7], lr=True)
    f.load32(4, RAM_SEL_ROW)
    f.ldrb(4, 4, 0)
    # Native highlight/clear loop stops after row 12. Clear both extra
    # rows when leaving them, including a move back to the info row.
    for index, pool in [(row, _RX_POOL)] + ([(13, POOL_ROW14)] if row == 14 else []):
        f.load32(5, pool)
        f.ldr(0, 5, 0)
        f.cmp(0, 0)
        f.bcond(_COND_EQ, f"skip{index}")
        f.cmp(4, index)
        f.bcond(_COND_EQ, f"skip{index}")
        f.movs(1, 0)
        f.movs(2, 0)
        f.bl(LVG_ATTR6EE)
        f.label(f"skip{index}")
    f.cmp(4, row)
    f.bcond(_COND_NE, "end")
    f.load32(5, _RX_POOL)
    f.ldr(0, 5, 0)
    f.movs(1, 255)
    f.movs(2, 0)
    f.bl(LVG_ATTR6EE)
    f.load32(0, WHITE)
    f.bl(LVG_COLOR)
    f.mov(1, 0)
    f.ldr(0, 5, 0)
    f.movs(2, 0)
    f.bl(LVG_ATTR6D6)
    _rx_set_label(f)
    f.label("end")
    f.pop_w([0, 3, 4, 5, 6, 7], lr=True)
    if row == 14:
        f.bw(TAIL_REFRESH14)
    else:
        f.push([3, 4, 5, 6, 7], lr=True)
        f.mov(4, 0)
        f.bw(REFRESH_BODY)


def _rx_set_label(f):
    f.load32(5, _RX_POOL)
    f.ldr(0, 5, 12)
    f.load32(6, _RX_PREF)
    f.ldrb(6, 6, 0)
    _rx_value(f, 6)
    f.movs(2, 0)
    f.bl(LVG_STYLE_DEF)
    f.ldr(0, 5, 12)
    f.load32(1, FONT_ASCII)
    f.movs(2, 0)
    f.bl(LVG_ATTR774)


def _rx_focus(f, row):
    # The stock row table ends at +0xf0. The next word is the container.
    f.cmp(0, 13)
    f.bcond(_COND_LO, "stock")
    if row == 14:
        f.bcond(_COND_NE, "ttl")
        f.load32(0, POOL_ROW14)
        f.b("read")
        f.label("ttl")
    f.load32(0, _RX_POOL)
    f.label("read")
    f.ldr(0, 0, 0)
    f.bw(0x08012FC0)
    f.label("stock")
    f.raw(bytes.fromhex("06eb8000"))  # add.w r0,r6,r0,lsl #2
    f.bw(0x08012FBC)


def _rx_click(f, row):
    f.cmp(0, row)
    f.bcond(_COND_EQ, "ttl")
    f.cmp(0, 12)
    f.bcond(_COND_LO, "other")
    f.bw(0x08016A68)  # Info and optional KEY still use funnel(5).
    f.label("other")
    f.bw(0x08016A5C)
    f.label("ttl")
    f.push([4, 5, 6], lr=True)
    f.load32(5, _RX_PREF)
    f.ldrb(4, 5, 0)
    f.movs(6, 1)
    f.eors(4, 6)
    f.strb(4, 5, 0)
    f.bl(_RX_RELEASE)
    f.bl(PACK_FILL_FN)
    f.bl(COMMIT_FN)
    f.load32(5, RAM_VAL_MODE)
    f.movs(0, 0)
    f.strb(0, 5, 0)
    _rx_set_label(f)
    f.pop_w([4, 5, 6], lr=True)
    f.bw(0x08016AE0)


def _rx_restore(f, row):
    # +1a contains five mode bits. The stock reader masks them to 0x1f.
    # Only a valid tagged mode implies STD. Legacy and erased data use AUT.
    f.push([0, 1, 2], lr=True)
    f.ldrb_w(0, 12, 0x1A)
    f.movs(1, 0)
    f.and_i(2, 0, 3)
    f.cmp(2, 3)
    f.bcond(_COND_EQ, "done")
    f.and_i(2, 0, 0xE0)
    f.cmp(2, _RX_TAG)
    f.bcond(_COND_NE, "done")
    f.movs(1, 1)
    f.label("done")
    f.load32(0, TTL_PROFILE)
    f.strb(1, 0, 2)
    f.movs(1, 0)
    f.strb(1, 0, 0)
    f.bl(_RX_RELEASE)
    f.pop_w([0, 1, 2], lr=True)
    if row == 14:
        f.bw(TAIL_RESTORE_KEY)
    else:
        f.ldrb_w(0, 12, 0x1A)
        f.bw(K2_RESUME)


def _rx_pack(f):
    f.ldrb(1, 1, 0)
    f.and_i(1, 1, 31)
    f.load32(3, _RX_PREF)
    f.ldrb(3, 3, 0)
    f.cmp(3, 1)
    f.bcond(_COND_NE, "done")
    f.movs(3, _RX_TAG)
    f.orrs(1, 3)
    f.label("done")
    f.strb(1, 0, 0x1A)
    f.bw(0x0801678A)


def _rx_reset(f):
    f.push([4], lr=True)
    f.movs(0, 0)
    f.load32(1, _RX_PREF)
    f.strb(0, 1, 0)
    f.bl(_RX_RELEASE)
    f.load32(0, RAM_MODE34)
    f.bw(0x0800DF40)


def _rx_release(f):
    f.load32(0, TTL_PROFILE)
    f.ldrb(1, 0, 0)
    f.cmp(1, 1)
    f.bcond(_COND_NE, "clear")
    f.ldrb(1, 0, 1)
    f.load32(2, 0x20000021)
    f.strb(1, 2, 0)
    f.load32(3, _RX_BACKUP)
    f.load32(2, _RX_ENERGY)
    for i in range(_RX_SLOT_COUNT):
        f.ldrb(1, 3, i + _RX_SLOT_COUNT)
        f.cmp(1, 1)
        f.bcond(_COND_NE, f"next{i}")
        f.ldrb(1, 3, i)
        f.strb(1, 2, i)
        f.label(f"next{i}")
    f.label("clear")
    f.movs(1, 0)
    f.strb(1, 0, 0)
    f.strb(1, 0, 1)
    f.load32(3, _RX_BACKUP)
    for off in range(0, 2 * _RX_SLOT_COUNT, 4):
        f.str_(1, 3, off)
    f.bx_lr()


def _rx_radio(f, dest, leave, opts):
    # Both sites are below native group filtering. r0=address, r1=op,
    # r2=value. Radio 1 keeps RAM_SETTINGS in LR across the entire parser.
    f.push([3, 4, 5], lr=True)
    f.cmp(1, 0xBC)
    f.bcond(_COND_EQ, "manual")
    f.cmp(1, 0xBD)
    f.bcond(_COND_NE, "protocol")
    f.label("manual")
    f.cmp(2, 130)
    f.bcond(_COND_LS, "bound")
    f.cmp(2, 254)
    f.bcond(_COND_NE, "off")
    if opts["overdrive_11"]:
        f.load32(3, RAM_SETTINGS)
        f.ldrb(3, 3, 3)
        f.cmp(3, 1)
        f.bcond(_COND_NE, "forward")
    f.movs(2, 0)
    f.b("forward")
    f.label("off")
    f.movs(2, 255)
    f.b("forward")
    f.label("bound")
    f.cmp(2, _sat(opts))
    f.bcond(_COND_LS, "forward")
    f.movs(2, _sat(opts))
    f.b("forward")
    f.label("protocol")
    f.cmp(1, 0xB9)
    f.bcond(_COND_EQ, "release")
    f.cmp(1, 0xC0)
    f.bcond(_COND_NE, "ext")
    f.cmp(2, 1)
    f.bcond(_COND_EQ, "forward")
    f.label("release")
    f.push([0, 1, 2, 3])
    f.bl(_RX_RELEASE)
    f.pop([0, 1, 2, 3])
    f.b("forward")
    f.label("ext")
    f.cmp(1, 0xE0)
    f.bcond(_COND_LO, "forward")
    f.cmp(1, 0xE6)
    f.bcond(_COND_HI, "forward")
    f.load32(3, _RX_PREF)
    f.ldrb(3, 3, 0)
    f.cmp(3, 1)
    f.bcond(_COND_EQ, "ignore")
    f.cmp(1, 0xE5)
    f.bcond(_COND_NE, "forward")
    f.cmp(0, 0x50)
    f.bcond(_COND_EQ, "ignore")
    # Save a slot only on the first E5 in a burst, even if the other
    # radio has already borrowed the same profile.
    f.load32(3, _RX_INDEX)
    f.ldrb(3, 3, 0)
    f.cmp(3, _RX_SLOT_COUNT)
    f.bcond(_COND_HS, "ignore")
    f.load32(4, _RX_BACKUP)
    f.raw(bytes.fromhex("e518"))  # adds r5,r4,r3
    f.ldrb(4, 5, _RX_SLOT_COUNT)
    f.cmp(4, 1)
    f.bcond(_COND_EQ, "forward")
    f.load32(4, _RX_ENERGY)
    f.raw(bytes.fromhex("e45c"))  # ldrb r4,[r4,r3]
    f.strb(4, 5, 0)
    f.movs(4, 1)
    f.strb(4, 5, _RX_SLOT_COUNT)
    f.label("forward")
    f.pop_w([3, 4, 5], lr=True)
    f.bw(dest)
    f.label("ignore")
    f.pop_w([3, 4, 5], lr=True)
    f.bw(leave)


def _rx_edits(opts):
    key_row = bool(opts["key_menu14"])
    row = 13 + int(key_row)
    menu = {a: b for a, b, _ in build_menu14_patches()} if key_row else {}
    if key_row:
        menu.update({a: b for a, b, _ in build_persist_patches()})
    # Expect the precise intermediate image (both menu configurations).
    for site, stock, target in (
        (P2_BUILD_TAIL_BL, "e3f7fcfa", _RX_BUILD),
        (P3_REFRESH_ENTRY, "f8b50446", _RX_REFRESH),
        (0x08012FB8, "06eb8000", _RX_FOCUS),
        (K2_HOOK_SITE, "9cf81a00", _RX_RESTORE),
        (0x08016786, "09788176", _RX_PACK),
        (0x0800DF3C, "174810b5", _RX_RESET),
    ):
        yield site, menu.get(site, bytes.fromhex(stock)), _branch(site, target, site == P2_BUILD_TAIL_BL)
    yield P1_DOWN_CLAMP, bytes([row - 1, 0x2D]), bytes([row, 0x2D])
    yield P1B_MENU_DISPATCH, bytes([row - 1, 0x28, 5, 0xD0]), _branch(P1B_MENU_DISPATCH, _RX_CLICK, False)
    for i, (site, _, dest, leave) in enumerate(_DIRECT_RX):
        target = _RX_RADIO + 256 * i
        yield site, _branch(site, dest, False), _branch(site, target, False)
        f = _Fn(target)
        _rx_radio(f, dest, leave, opts)
        code = f.finalize()
        assert len(code) <= 256
        yield target, b"\xff" * len(code), code
    for site, end, emit in (
        (_RX_BUILD, _RX_REFRESH, lambda f: _asm_menu14_build(f, row)),
        (_RX_REFRESH, _RX_FOCUS, lambda f: _rx_refresh(f, row)),
        (_RX_FOCUS, _RX_CLICK, lambda f: _rx_focus(f, row)),
        (_RX_CLICK, _RX_RESTORE, lambda f: _rx_click(f, row)),
        (_RX_RESTORE, _RX_PACK, lambda f: _rx_restore(f, row)),
        (_RX_PACK, _RX_RESET, _rx_pack),
        (_RX_RESET, _RX_RELEASE, _rx_reset),
        (_RX_RELEASE, _RX_RADIO, _rx_release),
    ):
        f = _Fn(site)
        emit(f)
        if site == _RX_BUILD:
            _patch_str_refs(f, {2: [_RX_TEXT + 16, _RX_TEXT]})
        code = f.finalize()
        assert len(code) <= end - site, (hex(site), len(code))
        yield site, b"\xff" * len(code), code
    strings = b"TTL RX\0\0AUT\0STD\0" + ICON14_TEXT
    yield _RX_TEXT, b"\xff" * len(strings), strings


def _rx_base(image, opts):
    buf = bytearray(image)
    for site, old, new in _rx_edits(opts):
        off = _off(site)
        if buf[off:off + len(new)] != new:
            raise ValueError(f"AD100Pro II RX 字节不符 @0x{site:08X}")
        buf[off:off + len(old)] = old
    return bytes(buf)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    try:
        from keypatch import common  # type: ignore
    except Exception:  # pragma: no cover - 直接以 keypatch 目录为 sys.path 时
        import common  # type: ignore

    key = common.validate_key(key)
    opts = common.normalize_options(DEVICE, options)
    if len(data) != IMAGE_SIZE:
        raise ValueError("AD100Pro II V1.07 固件长度应为 %d 字节，实际 %d 字节（版本不符，拒绝打补丁）"
                         % (IMAGE_SIZE, len(data)))
    digest = hashlib.sha256(data).hexdigest()
    if digest != IMAGE_SHA256:
        raise ValueError("AD100Pro II 原版固件 sha256 不匹配（%s），拒绝打补丁" % digest)

    buf = bytearray(data)
    log: list[dict] = []
    # 密钥补丁：先对两处 sync_writer 位点做原版锚点校验（版本漂移提前失败），
    # S1（adds/udiv）改写为尾部三态 dispatch；movw 50024 保持原版不动。
    site_orig = {va: orig for va, orig, _d in PATCH_SITES}
    for va, orig, desc in PATCH_SITES:
        cur = bytes(buf[_off(va):_off(va) + len(orig)])
        if cur != orig:
            raise ValueError(
                "补丁点 0x%08X 原版字节不符（固件版本不符，拒绝打补丁）\n  期望 %s\n  实际 %s"
                % (va, orig.hex(" "), cur.hex(" ")))
    for va, new, desc in build_sync_patch(key):
        _apply_one(buf, log, va, site_orig[va], new, desc)
    for va, orig, desc in (MENU14_PATCH_SITES if opts["key_menu14"] else ()):
        new = {p[0]: p[1] for p in build_menu14_patches()}[va]
        assert len(new) == len(orig), (hex(va), len(new), len(orig))
        _apply_one(buf, log, va, orig, new, desc)
    for va, orig, desc in (PERSIST_PATCH_SITES if opts["key_menu14"] else ()):
        new = {p[0]: p[1] for p in build_persist_patches()}[va]
        assert len(new) == len(orig), (hex(va), len(new), len(orig))
        _apply_one(buf, log, va, orig, new, desc)
    # 主屏 KEY 徽标（13 号文档）：C1 构建尾 10B + T1 每 tick 4B，原版字节即锚点；
    # 与菜单 5 点（最近 0x0802F998 距 C1 0x0802EECA 有 0xAC B）零交叠。
    for va, orig, desc in (BADGE_PATCH_SITES if opts["badge"] else ()):
        new = {p[0]: p[1] for p in build_badge_patches()}[va]
        assert len(new) == len(orig), (hex(va), len(new), len(orig))
        _apply_one(buf, log, va, orig, new, desc)
    # 功率层（1/1024 / 1/512 / 1.1/1 三项独立）：由 _power_sites(opts) 按需拼装，
    # 分三层——Layer D 显示/索引（常量，任一档开即装）、Layer C 钳位（随饱和值）、
    # Layer FJ F_J 收码阈值（仅 OD11 关闭时补回，OD11 开时由 P6/P7 洞内 cmp 承接）。
    # 原版字节即锚点（版本漂移提前失败）；与 K2（0x08015C22）零交叠——F_I 两处
    # （0x08015C58/0x08015C5C）在 K2 恢复尾钩之后的独立 4B 槽，K2 的 b.w/返回点指令流
    # 不受影响（Unicorn boot 全流程共存验证）。
    for va, orig, new, desc in _power_sites(opts):
        _apply_one(buf, log, va, bytes.fromhex(orig), bytes.fromhex(new), desc)
    # 1.1/1 满放档 OD11（14 号 §6；第六轮回归八站点）：八处 4B 定长替换，原版字节即锚点；
    # P6/P7（0x08016314/0x08016340）与 A10/A12 互斥——OD11 开时由洞内 cmp 承接阈值，
    # OD11 关时由 _power_layer_fj() 直接改这两处原文，两条路径永不叠加（见 _power_sites）。
    # P9（0x08013ACA..0x08013ADB 的 "+"-锚点 18B）第六轮已撤除 → 该处与 0x08013ADC 原版
    # bl align_to 一样**逐字节保持原版**（下面显式核对，防回归）。
    if opts["overdrive_11"]:
        od11_new = {p[0]: p[1] for p in build_od11_patches(sat=_sat(opts))}
        for va, orig, desc in OD11_PATCH_SITES:
            new = od11_new[va]
            assert len(new) == len(orig), (hex(va), len(new), len(orig))
            _apply_one(buf, log, va, orig, new, desc)
    cave_cur = bytes(buf[_off(P9_CAVE_SITE):_off(P9_CAVE_SITE) + len(P9_CAVE_ORIG)])
    assert cave_cur == P9_CAVE_ORIG, (
        "P9 \"+\"-锚点 18B（0x%08X）必须 == 原版字节（第六轮撤除 cave 后该处零改动），实际 %s"
        % (P9_CAVE_SITE, cave_cur.hex(" ")))
    # 第五轮改道 + 第六轮：**不碰原大字库 0x0804AF04 与分子字库 0x0804C990 的任何字节**。
    # 第三轮曾改写大字库 fmt（+0x04 gdsc / +0x08 cmaps / +0x12 packed 1→2）插 gid12 '+'，
    # 第四~五轮又加独立 '+' 字体——第六轮全部撤除，两个字库都只作只读引用。
    # 尾部代码/数据：先把镜像按 0xFF 延长到 IMAGE_OUT_SIZE，再写入 0x08065000..0x08066000
    buf.extend(b"\xff" * (IMAGE_OUT_SIZE - len(buf)))
    tail = _tail_for(key, _sat(opts))["image"]
    off = _off(TAIL_BASE)
    cur = bytes(buf[off:off + len(tail)])
    assert cur == b"\xff" * len(tail) or cur == tail, "尾部镜像区非空白且与期望不符"
    buf[off:off + len(tail)] = tail
    log.append({
        "addr": TAIL_BASE,
        "offset": off,
        "before": "(0xFF 空白)",
        "after": "menu14 build/refresh/click/activate + sync dispatch(RF2) + sync1_dispatch(RF1, 0x08065900 复用槽) + restore_key + 数据(含 \"1.1\" @0x%08X) + 分母表(12×4B 指针+串块) + 徽标各段 + OD11 各段 (%d B)" % (STR_OD11_NUM11_VA, len(tail)),
        "desc": "尾部镜像 0x08065000..0x08066000（第 14 项菜单 + 主屏 KEY 徽标 + OD11，自建代码，真机已验证尾部可执行/延长可刷）",
    })
    for va, orig, new, desc in _rf_power_sites(opts):
        _apply_one(buf, log, va, orig, new, desc)
    band_img = _fill_band_image(opts)
    boff = _off(FILL_BAND_LO)
    cur = bytes(buf[boff:boff + len(band_img)])
    assert cur == b"\xff" * len(band_img) or cur == band_img, "镜像填充带非空白且与期望不符"
    if band_img != b"\xff" * len(band_img):
        buf[boff:boff + len(band_img)] = band_img
        log.append({
            "addr": FILL_BAND_LO,
            "offset": boff,
            "before": "(0xFF 空白)",
            "after": "填充带自建段 %d 段" % len(list(_rf_segments(opts))),
            "desc": "镜像填充带 0x%08X..0x%08X" % (FILL_BAND_LO, FILL_BAND_HI),
        })
    for site, old, new in _rx_edits(opts):
        _apply_one(buf, log, site, old, new, "TTL RX · AUT / STD")
    patched = bytes(buf)
    assert len(patched) == IMAGE_OUT_SIZE
    return patched, log


def _apply_one(buf: bytearray, log: list[dict], va: int, orig: bytes, new: bytes, desc: str) -> None:
    off = _off(va)
    cur = bytes(buf[off:off + len(orig)])
    if cur != orig:
        raise ValueError(
            "补丁点 0x%08X 原版字节不符（固件版本不符，拒绝打补丁）\n  期望 %s\n  实际 %s"
            % (va, orig.hex(" "), cur.hex(" ")))
    buf[off:off + len(orig)] = new
    log.append({
        "addr": va,
        "offset": off,
        "before": orig.hex(" "),
        "after": new.hex(" "),
        "desc": desc,
    })


# ---------------------------------------------------------------- 验证

def _image_path() -> str:
    """原版固件绝对路径（兼容独立打包 GODOX_DATA_DIR 与源码仓库根）。"""
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        from keypatch import common as _common  # type: ignore
    except ImportError:
        import common as _common  # type: ignore
    return _common.resolve_repo_path(DEVICE["image"], fallback_root=repo)


def _verify_disabled(patched: bytes, pairs, label: str) -> list[tuple[bool, str]]:
    """功能关闭时的断言：对应的补丁点必须逐字节保持原版（证明选项真的没打）。"""
    bad = [hex(va) for va, orig in pairs
           if patched[_off(va):_off(va) + len(orig)] != orig]
    return [(not bad, "%s：已关闭（%d 处保持原版字节）%s"
             % (label, len(pairs), "" if not bad else "，异常: " + ", ".join(bad)))]


def _make_uc(image: bytes):
    """建一台最小 Unicorn：ROM 填 0xFF、RAM 全 0、CC2500 辅助函数打成桩。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB
    from unicorn.arm_const import (
        UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP,
    )

    sp = struct.unpack("<I", image[:4])[0]
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x08000000, 0x100000)
    uc.mem_write(0x08000000, b"\xff" * 0x100000)   # 未编程 Flash = 0xFF（填 0 会让 RLE 跑飞）
    uc.mem_write(BASE, image)
    uc.mem_map(0x20000000, 0x100000)
    trap = 0x200FFF00
    uc.mem_write(trap, b"\xfe\xe7")                # b .  作为返回哨兵

    captured: dict[int, int] = {}

    def on_stub(u, addr, _size, _user):
        if addr == CC_WRITE_REG:
            captured[u.reg_read(UC_ARM_REG_R0)] = u.reg_read(UC_ARM_REG_R1)
        u.reg_write(UC_ARM_REG_R0, 0)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    for addr in (CC_WRITE_REG, CC_BURST, CC_STROBE, CC_BYTE, CC_DELAY):
        uc.hook_add(UC_HOOK_CODE, on_stub, begin=addr, end=addr)

    return uc, sp, trap, captured


def _call_sync(uc, sp: int, trap: int, captured: dict[int, int], ident: int) -> int:
    """跑一次同步字函数，返回它写进 SYNC1/SYNC0 的 16 位值。"""
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_SP

    captured.clear()
    uc.reg_write(UC_ARM_REG_SP, sp)
    uc.reg_write(UC_ARM_REG_R0, ident)
    uc.reg_write(UC_ARM_REG_LR, trap | 1)
    uc.emu_start(SYNC_FN | 1, 0, count=200_000)
    return ((captured.get(4, -1) << 8) | captured.get(5, -2)) & 0xFFFF


# ---- 第 14 项菜单：尾部汇编回读（capstone） ----


def _verify_tail_disasm(patched: bytes, key: int, opts: dict) -> list[tuple[bool, str]]:
    """尾部 5 个代码段用 capstone 线性回读：必须全可解码、关键跳转目标正确。"""
    try:
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    except Exception as e:  # noqa: BLE001
        return [(False, "capstone 不可用: %s" % e)]
    key &= 0xFFFF
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    md.skipdata = False
    tail = patched[_off(TAIL_BASE):_off(TAIL_END)]
    if tail != _tail_for(key, _sat(opts))["image"]:
        return [(False, "尾部镜像与构建器输出不一致（跳过汇编回读）")]
    import re
    sections = [
        ("tail_menu14_build", TAIL_MENU14_BUILD, TAIL_REFRESH14),
        ("tail_refresh14", TAIL_REFRESH14, TAIL_CLICK14),
        ("tail_click14", TAIL_CLICK14, TAIL_ACTIVATE14),
        ("tail_activate14", TAIL_ACTIVATE14, TAIL_SYNC_DISPATCH),
        ("tail_sync_dispatch", TAIL_SYNC_DISPATCH, TAIL_RESTORE_KEY),
        ("tail_restore_key", TAIL_RESTORE_KEY, _TAIL["code_end"]),
    ]
    results: list[tuple[bool, str]] = []
    all_ok = True
    detail = []
    for name, va0, va1 in sections:
        blob = tail[va0 - TAIL_BASE:va1 - TAIL_BASE]
        insns = list(md.disasm(blob, va0))
        covered = sum(i.size for i in insns)
        ok = covered == len(blob) and insns[-1].address + insns[-1].size == va1
        if not ok:
            all_ok = False
            detail.append("%s:解码不全(%d/%d)" % (name, covered, len(blob)))
        # 收集 bl/b.w 目标
        tgts = []
        for i in insns:
            if i.mnemonic in ("bl", "b.w", "blx"):
                m = re.search(r"#(0x[0-9a-f]+)", i.op_str)
                if m:
                    tgts.append(int(m.group(1), 16))
        if name == "tail_menu14_build":
            ok = ok and tgts.count(REFRESH_FN) == 1 and tgts.count(LVG_CREATE) == 4 \
                and all(t in (REFRESH_FN, LVG_CREATE, LVG_STYLE_DEF, LVG_LABEL, LVG_SET_POS,
                              LVG_SET_SIZE, LVG_ATTR702, LVG_ATTR734, LVG_ATTR73E, LVG_COLOR,
                              LVG_ATTR6AA, LVG_ATTR6CC, LVG_ATTR6D6, LVG_ATTR752, LVG_ATTR75C,
                              LVG_ATTR774) for t in tgts)
        elif name == "tail_refresh14":
            ok = ok and tgts[-1] == REFRESH_BODY \
                and set(tgts) <= {REFRESH_BODY, LVG_ATTR6EE, LVG_ATTR6CC, LVG_COLOR,
                                  LVG_ATTR6D6, LVG_STYLE_DEF, LVG_ATTR774}
        elif name == "tail_click14":
            ok = ok and set(tgts) <= {LVG_STYLE_DEF, LVG_ATTR774,
                                      PACK_FILL_FN, COMMIT_FN, RESYNC_VA}   # K1：pack+commit 立即保存
            ok = ok and tgts.count(RESYNC_VA) == 1                 # 状态切换后必重下发同步字
        elif name == "tail_activate14":
            ok = ok and tgts[-1] == FUNNEL_BODY and TAIL_CLICK14 in tgts \
                and set(tgts) <= {FUNNEL_BODY, TAIL_CLICK14}
        elif name == "tail_sync_dispatch":
            ok = ok and set(tgts) == {SYNC_RESUME}
        elif name == "tail_restore_key":
            ok = ok and tgts[-1] == K2_RESUME and set(tgts) == {K2_RESUME} \
                and _ldrb_w(0, 12, 0x1A) in blob    # 重放 ldrb.w r0,[ip,#0x1a]
        if not ok:
            all_ok = False
            detail.append("%s:目标异常" % name)
    results.append((all_ok, "尾部代码 capstone 回读：6 段全可解码且 bl/b.w 目标正确"
                    "（restore_key 重放 ldrb.w 并回 0x08015C26）%s"
                    % ("" if all_ok else "（" + "; ".join(detail) + "）")))
    # OD11 八段（14 号 §6）：全可解码 + b.w/bl 目标白名单
    # 注：od11_wl 段的 cmp 立即数随 _sat(opts) 变化，故这里必须用同 sat 构建的尾部，
    # 不能用模块级 _TAIL（key=0/sat=0x64 的快照），否则 1/512 组合会被误判为"目标异常"。
    od_ok, od_detail = True, []
    for name, (va0, blob) in _tail_for(key, _sat(opts))["od11"].items():
        insns = list(md.disasm(blob, va0))
        covered = sum(i.size for i in insns)
        tgts = []
        for i in insns:
            if i.mnemonic in ("bl", "b.w", "blx"):
                m = re.search(r"#(0x[0-9a-f]+)", i.op_str)
                if m:
                    tgts.append(int(m.group(1), 16))
        ok = covered == len(blob) and tgts and set(tgts) <= _OD11_TARGETS[name]
        if not ok:
            od_ok = False
            od_detail.append("%s(%d/%d,%s)" % (name, covered, len(blob),
                                               [hex(t) for t in tgts if t not in _OD11_TARGETS[name]]))
    results.append((od_ok, "OD11 十一段 capstone 回读：全可解码且 b.w 目标白名单正确"
                    "（scale 复刻回 0x08015FF0、inc/dec 复刻 push.w 回原版、RF 四站复刻原版对、"
                    "disp \"1.1/1\" 回 0x08013AA6 band 定尺寸/置空点、num_restore 文本+字体+三坐标复原、"
                    "denom_font 复刻 cmp#0x27 分档）%s"
                    % ("" if od_ok else "（" + "; ".join(od_detail) + "）")))
    # 字符串/字体常量回读
    blob_menu = patched[_off(TAIL_MENU14_BUILD):_off(TAIL_REFRESH14)]
    has_font = _movw(1, FONT_ASCII & 0xFFFF) in blob_menu and \
        _movt(1, (FONT_ASCII >> 16) & 0xFFFF) in blob_menu
    has_key = _movw(2, STR_TITLE14_VA & 0xFFFF) in blob_menu
    results.append((has_font and has_key,
                    "第 14 行标题挂 ASCII 字体 0x0803B1D4 且文本指向尾部 \"KEY\"（0x%08X）"
                    % STR_TITLE14_VA))
    # KEY 数据字与密钥一致（sync dispatch 的 KEY 路径数据源）
    kw = struct.unpack("<I", patched[_off(KEY_WORD_VA):_off(KEY_WORD_VA) + 4])[0]
    results.append((kw == key, "尾部 KEY 数据字（0x%08X）= 0x%04X" % (KEY_WORD_VA, kw)))
    # P1b：确认分发器字节已改（点击链路生效的直接证据）；关闭菜单时必须仍是原版 cmp #12
    if opts["key_menu14"]:
        results.append((patched[_off(P1B_MENU_DISPATCH):_off(P1B_MENU_DISPATCH) + 2] == b"\x0d\x28",
                        "P1b 点击分发器 0x08016A58 cmp r0,#13（行13 点击 → funnel(5) → 尾部循环切换）"))
    else:
        results.append((patched[_off(P1B_MENU_DISPATCH):_off(P1B_MENU_DISPATCH) + 2] == b"\x0c\x28",
                        "P1b 点击分发器：菜单已关闭，cmp r0,#12 保持原版"))
    return results


# ---- 第 14 项菜单：Unicorn 调用级验证 ----

_MENU_STUBS = (
    LVG_CREATE, LVG_STYLE_DEF, LVG_LABEL, LVG_SET_POS, LVG_SET_SIZE,
    LVG_ATTR702, LVG_ATTR734, LVG_ATTR73E, LVG_ATTR75C, LVG_ATTR752,
    LVG_ATTR774, LVG_ATTR6CC, LVG_ATTR6AA, LVG_ATTR6D6, LVG_ATTR6EE,
    LVG_COLOR, LVG_OBJ_NEW, LVG_SCROLL_Y, LVG_ROW_MARK,
    DESTROY_A, DESTROY_B, DESTROY_C, FOCUS_FN,
    COMMIT_FN,            # K1 的 commit 打桩（Flash 控制器寄存器不在仿真范围）；
                          # pack_fill 0x0801676C 真实执行（纯 RAM 语义）
)
_UC_SP = 0x2000F000
_UC_COUNT = 2_000_000


def _make_menu_uc(image: bytes):
    """菜单验证专用 Unicorn：LVGL 包装函数打桩（限域 begin/end 钩子，不用全局钩子）。"""
    from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE,
                         UC_MODE_MCLASS, UC_MODE_THUMB)
    from unicorn.arm_const import (
        UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
        UC_ARM_REG_SP,
    )

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x08000000, 0x100000)
    uc.mem_write(0x08000000, b"\xff" * 0x100000)
    uc.mem_write(BASE, image)
    uc.mem_map(0x20000000, 0x100000)
    trap = 0x200FFF00
    uc.mem_write(trap, b"\xfe\xe7")

    calls: list[tuple[int, int, int, int]] = []
    pool_writes: list[tuple[int, int, int]] = []
    ctr = [0x1000]

    def on_stub(u, addr, _size, _user):
        calls.append((addr, u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1),
                      u.reg_read(UC_ARM_REG_R2)))
        if addr in (LVG_CREATE, LVG_OBJ_NEW):
            ctr[0] += 2
            u.reg_write(UC_ARM_REG_R0, ctr[0])
        else:
            u.reg_write(UC_ARM_REG_R0, 0)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    for addr in _MENU_STUBS:
        uc.hook_add(UC_HOOK_CODE, on_stub, begin=addr, end=addr)

    # resync_rf（click14 尾部调用，docs/20_keyoff_resync.md）会真实下发两路同步字：
    #   RF2 → 内部走 CC2500 辅助（_MENU_STUBS 原本不含，此处静默补桩，不污染 calls）；
    #   RF1 → GPIO 位脉冲 SPI（外设寄存器不在仿真映射，整体跳过）。
    # 写入值本身由 _verify_resync_uc 直调对拍；点击流程只验证「不崩、不误写」。
    def on_rf(u, _addr, _s, _ud):
        u.reg_write(UC_ARM_REG_R0, 0)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    for addr in (CC_WRITE_REG, CC_STROBE, CC_BYTE, CC_DELAY, RF1_SYNC_FN):
        uc.hook_add(UC_HOOK_CODE, on_rf, begin=addr, end=addr)

    # 句柄池+状态字节写观察：钩子严格限定 0x20000590..0x200005A3（勿用全局钩子，会破坏 IT+STM）
    uc.hook_add(UC_HOOK_MEM_WRITE,
                lambda u, _acc, addr, size, val, _u: pool_writes.append((addr, size, val)),
                begin=POOL_ROW14, end=STATE_BYTE + 3)

    def stop_at(addr: int) -> None:
        uc.hook_add(UC_HOOK_CODE, lambda u, _a, _s, _u: u.emu_stop(), begin=addr, end=addr)

    def call(entry: int, r0: int = 0, r4: int | None = None) -> None:
        from unicorn.arm_const import UC_ARM_REG_R4
        uc.reg_write(UC_ARM_REG_SP, _UC_SP)
        uc.reg_write(UC_ARM_REG_R0, r0)
        if r4 is not None:
            uc.reg_write(UC_ARM_REG_R4, r4)
        uc.reg_write(UC_ARM_REG_LR, trap | 1)
        uc.emu_start(entry | 1, 0, count=_UC_COUNT)

    return uc, trap, calls, pool_writes, stop_at, call


def _verify_menu14_uc(patched: bytes) -> list[tuple[bool, str]]:
    """Unicorn 调用级：menu14_build / 刷新陷阱 / 点击循环 / 漏斗转发 / 句柄池+状态字节限域写观察。"""
    out: list[tuple[bool, str]] = []

    # ---- T1：调用级 menu14_build（r4=页面结构体，[+0xF4]=假容器句柄）
    try:
        uc, _trap, calls, pool_writes, stop_at, call = _make_menu_uc(patched)
        stop_at(REFRESH_BODY)
        uc.mem_write(PAGE_STRUCT + 0xF4, struct.pack("<I", 0xA11CE))
        call(TAIL_MENU14_BUILD, r4=PAGE_STRUCT)
        creates = [c for c in calls if c[0] == LVG_CREATE]
        pool = struct.unpack("<IIII", uc.mem_read(POOL_ROW14, 16))
        ok = len(creates) == 4 and all(c[1] == 0xA11CE for c in creates)
        ok = ok and pool == (0x1002, 0x1004, 0x1006, 0x1008) and len(set(pool)) == 4
        pos = [c for c in calls if c[0] == LVG_SET_POS]
        ok = ok and [(c[1], c[2], c[3]) for c in pos] == [
            (pool[0], 5, ROW14_Y), (pool[1], ICON14_X, ICON14_Y),
            (pool[2], TITLE14_X, TITLE14_Y), (pool[3], VAL14_X, VAL14_Y)]
        labels = [c for c in calls if c[0] == LVG_LABEL]
        ok = ok and [(c[1], c[3]) for c in labels] == [
            (pool[1], STR_ICON14_VA), (pool[2], STR_TITLE14_VA)]
        sdefs = [c for c in calls if c[0] == LVG_STYLE_DEF and c[1] == pool[3]]
        ok = ok and sdefs and sdefs[0][2] == STR_OFF_VA        # 状态 0 → "OFF"
        fonts = [c for c in calls if c[0] == LVG_ATTR774 and c[1] == pool[2]]
        ok = ok and any(c[2] == FONT_ASCII for c in fonts)
        ok = ok and len(pool_writes) == 4 and \
            {w[0] for w in pool_writes} == {POOL_ROW14, POOL_ICON14, POOL_TITLE14, POOL_VAL14}
        out.append((ok, "Unicorn 调用级 menu14_build：行/图标/标题/值标签 14 句柄入池 "
                    "0x20000590..0x2000059F，y=611/618/621/623，值标签 x=0xEE 63×25，"
                    "状态0 文本 \"OFF\"，标题挂 0x0803B1D4 字体 \"KEY\"，"
                    "补回 bl 0x08012F94（至 0x08012F98 停机）"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn menu14_build 异常: %s" % e))

    # ---- T2：刷新陷阱 idx==13 高亮 + 值标签同步 / idx!=13 透明转发
    try:
        uc, _trap, calls, pool_writes, stop_at, call = _make_menu_uc(patched)
        stop_at(REFRESH_BODY)
        uc.mem_write(POOL_ROW14, struct.pack("<I", 0xBEEF))
        uc.mem_write(POOL_VAL14, struct.pack("<I", 0xFEED))
        uc.mem_write(RAM_SEL_ROW, b"\x0d")
        uc.mem_write(RAM_VAL_MODE, b"\x00")
        call(P3_REFRESH_ENTRY, r0=PAGE_STRUCT)
        ees = [c for c in calls if c[0] == LVG_ATTR6EE]
        ccs = [c for c in calls if c[0] == LVG_ATTR6CC]
        sdefs = [c for c in calls if c[0] == LVG_STYLE_DEF]
        ok = [(c[1], c[2], c[3]) for c in ees] == [(0xBEEF, 0xFF, 0)]
        ok = ok and [(c[1], c[2]) for c in ccs] == [(0xBEEF, 0xFF)] and len(pool_writes) == 0
        ok = ok and sdefs and sdefs[0][1] == 0xFEED and sdefs[0][2] == STR_OFF_VA
        out.append((ok, "Unicorn 刷新陷阱：idx==13 时第 14 行走选中样式分支（句柄取自句柄池）"
                    "并同步值标签文本 \"OFF\"，随后转发至 0x08012F98，句柄池/状态字节零写入"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 刷新陷阱(idx=13) 异常: %s" % e))
    try:
        from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R4
        uc, _trap, calls, _pw, stop_at, call = _make_menu_uc(patched)
        stop_at(REFRESH_BODY)
        uc.mem_write(POOL_ROW14, struct.pack("<I", 0xBEEF))
        uc.mem_write(RAM_SEL_ROW, b"\x05")
        call(P3_REFRESH_ENTRY, r0=PAGE_STRUCT)
        ok = all(c[0] != LVG_ATTR6EE for c in calls) and \
            uc.reg_read(UC_ARM_REG_R4) == PAGE_STRUCT
        out.append((ok, "Unicorn 刷新陷阱：idx!=13 时第 14 行样式代码不执行，r4 透传（透明转发）"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 刷新陷阱(idx=5) 异常: %s" % e))

    # ---- T3：点击循环（funnel(5) + cur_page==2 + sel_row==13）0→1→2→0
    try:
        uc, trap, calls, pool_writes, stop_at, call = _make_menu_uc(patched)
        stop_at(trap)
        uc.mem_write(RAM_CUR_PAGE, b"\x02")
        uc.mem_write(RAM_SEL_ROW, b"\x0d")
        uc.mem_write(RAM_VAL_MODE, b"\x01")            # 残留 val_mode 应被清
        uc.mem_write(POOL_VAL14, struct.pack("<I", 0xFEED))
        seq = []
        texts = []
        for _ in range(3):
            calls.clear()
            pool_writes.clear()
            call(P4_FUNNEL_ENTRY, r0=5)
            sdefs = [c for c in calls if c[0] == LVG_STYLE_DEF]
            texts.append(sdefs[0][2] if sdefs else None)
            seq.append(uc.mem_read(STATE_BYTE, 1)[0])
        ok = seq == [1, 2, 0]
        ok = ok and texts == [STR_ON_VA, STR_AR_VA, STR_OFF_VA]
        ok = ok and uc.mem_read(RAM_VAL_MODE, 1) == b"\x00"
        ok = ok and all(c[0] not in (DESTROY_A, DESTROY_B, DESTROY_C) for c in calls)
        ok = ok and [w[0] for w in pool_writes] == [STATE_BYTE]   # 仅状态字节 1 B 写入
        out.append((ok, "Unicorn 点击循环：funnel(5)+菜单页+行13 → 状态字节 0→1→2→0，"
                    "值标签文本 ON→AR→OFF，val_mode 清零，不销毁菜单页（无 destroy 调用），"
                    "写入仅状态字节自身"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 点击循环异常: %s" % e))

    # ---- T4：漏斗透明转发（行 12 funnel(5) 建页 / 其它 funnel 调用不受影响）
    try:
        from unicorn.arm_const import UC_ARM_REG_R4, UC_ARM_REG_SP
        uc, _trap, calls, pool_writes, stop_at, call = _make_menu_uc(patched)
        stop_at(FUNNEL_BODY)
        uc.mem_write(RAM_CUR_PAGE, b"\x02")
        uc.mem_write(RAM_SEL_ROW, b"\x0c")             # 行 12 → 设备信息页
        sp0 = _UC_SP
        call(P4_FUNNEL_ENTRY, r0=5)
        ok = uc.mem_read(STATE_BYTE, 1) == b"\x00" \
            and uc.reg_read(UC_ARM_REG_R4) == 5 \
            and uc.reg_read(UC_ARM_REG_SP) == sp0 - 16 \
            and len(pool_writes) == 0
        out.append((ok, "Unicorn 漏斗转发：行 12 点击（funnel(5)+sel_row=12）不受影响，"
                    "重执行 push{r4-r6,lr};mov r4,r0 后转发 0x0800F108，状态字节不变"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 漏斗转发异常: %s" % e))

    # ---- T5：完整菜单构建流程（真菜单构建函数 → P2 钩子 → 尾部）限域写观察
    try:
        uc, _trap, calls, pool_writes, stop_at, call = _make_menu_uc(patched)
        stop_at(REFRESH_BODY)
        call(MENU_BUILD_FN, r0=PAGE_STRUCT)
        rows = struct.unpack("<13I", uc.mem_read(PAGE_STRUCT + 0xC0, 52))
        container = struct.unpack("<I", uc.mem_read(PAGE_STRUCT + 0xF4, 4))[0]
        ok = len(pool_writes) == 4 and \
            {w[0] for w in pool_writes} == {POOL_ROW14, POOL_ICON14, POOL_TITLE14, POOL_VAL14}
        ok = ok and container != 0 and all(h != 0 for h in rows)
        out.append((ok, "Unicorn 限域仿真：完整菜单构建流程（原版 13 行循环 → P2 尾部钩子）"
                    "对 0x20000590..0x200005A3 的写入恰为尾部 4 次（句柄池），"
                    "状态字节 0x200005A0 零运行时写者，原版 13 行/容器句柄照常落结构体"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 菜单构建流程异常: %s" % e))
    # ---- T6：K1 点击持久化——切态写影子块 +0x1D + pack_fill 真跑（+0x1D 存活）+ commit 调用发生
    try:
        from unicorn import UC_HOOK_MEM_WRITE
        uc, trap, calls, _pw, stop_at, call = _make_menu_uc(patched)
        persist_writes: list[tuple[int, int, int]] = []
        uc.hook_add(UC_HOOK_MEM_WRITE,
                    lambda u, _acc, addr, size, val, _u: persist_writes.append((addr, size, val)),
                    begin=KEY_PERSIST_ADDR, end=KEY_PERSIST_ADDR)
        stop_at(trap)
        uc.mem_write(RAM_CUR_PAGE, b"\x02")
        uc.mem_write(RAM_SEL_ROW, b"\x0d")
        uc.mem_write(POOL_VAL14, struct.pack("<I", 0xFEED))
        seq, saved, commits = [], [], []
        for _ in range(3):
            calls.clear()
            call(P4_FUNNEL_ENTRY, r0=5)
            seq.append(uc.mem_read(STATE_BYTE, 1)[0])
            saved.append(uc.mem_read(KEY_PERSIST_ADDR, 1)[0])
            commits.append(sum(1 for c in calls if c[0] == COMMIT_FN))
        ok = seq == [1, 2, 0] and saved == [1, 2, 0] and commits == [1, 1, 1]
        ok = ok and uc.mem_read(SHADOW_BASE, 4) == bytes([0x1D, 0x2C, 0x3B, 0x4A])
        ok = ok and uc.mem_read(KEY_PERSIST_ADDR, 1)[0] == 0        # 末次切回 0
        ok = ok and all(w[0] == KEY_PERSIST_ADDR and w[1] == 1 for w in persist_writes)
        out.append((ok, "Unicorn K1 点击持久化：3 次点击 切态 0→1→2→0 且影子块 +0x1D "
                    "(0x20000A01) 同步 1→2→0，每击恰好 1 次 bl commit(0x08016738)（打桩记录），"
                    "pack_fill(0x0801676C) 真实执行重建影子块（魔数 1D 2C 3B 4A）且不覆盖 +0x1D，"
                    "持久化写入仅 0x20000A01 单字节"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn K1 点击持久化异常: %s" % e))
    return out


_BOOT_STUBS = (
    FLASH_ERASE_FN, FLASH_PROG_FN, FLASH_DELAY_FN,      # Flash 控制器/延时打桩
    CC_WRITE_REG, CC_BURST, CC_STROBE, CC_BYTE, CC_DELAY,  # sync 验证用 CC2500 桩
)
_BOOT_SP = 0x2000F000
_BOOT_COUNT = 8_000_000


def _make_boot_uc(image: bytes):
    """boot 解包验证专用 Unicorn：Flash 擦除/编程/延时 + CC2500 打桩（限域钩子）。

    pack_fill 0x0801676C、boot 页扫描/装载 0x0800E5DC/0x0800E5E8 及内联校验全真实执行
    （纯 RAM/Flash 读语义），保证 K2 尾钩走的是完整 boot 解包流程而非孤立单测。
    """
    from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE,
                         UC_MODE_MCLASS, UC_MODE_THUMB)
    from unicorn.arm_const import (
        UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
        UC_ARM_REG_R5, UC_ARM_REG_SP,
    )

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x08000000, 0x100000)
    uc.mem_write(0x08000000, b"\xff" * 0x100000)   # 全 0xFF = 无有效 EEPROM 页
    uc.mem_write(BASE, image)
    uc.mem_map(0x20000000, 0x100000)
    trap = 0x200FFF00
    uc.mem_write(trap, b"\xfe\xe7")

    calls: list[tuple[int, int, int, int]] = []

    def on_stub(u, addr, _size, _user):
        calls.append((addr, u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1),
                      u.reg_read(UC_ARM_REG_R2)))
        u.reg_write(UC_ARM_REG_R0, 0)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    for addr in _BOOT_STUBS:
        uc.hook_add(UC_HOOK_CODE, on_stub, begin=addr, end=addr)

    # 三态运行字节写观察（限域）：K2 尾钩应恰好写 1 次
    state_writes: list[tuple[int, int, int]] = []
    uc.hook_add(UC_HOOK_MEM_WRITE,
                lambda u, _acc, addr, size, val, _u: state_writes.append((addr, size, val)),
                begin=STATE_BYTE, end=STATE_BYTE)

    def preset_page(page: int, val: int) -> None:
        pbase = 0x08008000 + page * 32
        blob = bytearray(b"\xff" * 32)
        blob[0:4] = bytes([0x1D, 0x2C, 0x3B, 0x4A])   # 页魔数 0x4A3B2C1D
        blob[0x1D] = val                              # 影子块 +0x1D（KEY 三态位）
        uc.mem_write(pbase, bytes(blob))

    def boot_unpack() -> None:
        uc.reg_write(UC_ARM_REG_SP, _BOOT_SP)
        uc.reg_write(UC_ARM_REG_LR, trap | 1)
        uc.emu_start(0x08015BC0 | 1, 0, count=_BOOT_COUNT)   # 完整跑出（pop.w {...,pc}->trap）

    def call_fn(entry: int, r0: int = 0) -> None:
        uc.reg_write(UC_ARM_REG_SP, _BOOT_SP)
        uc.reg_write(UC_ARM_REG_R0, r0)
        uc.reg_write(UC_ARM_REG_LR, trap | 1)
        uc.emu_start(entry | 1, 0, count=_BOOT_COUNT)

    return uc, trap, calls, state_writes, preset_page, boot_unpack, call_fn


def _verify_persist_uc(patched: bytes, key: int, opts: dict) -> list[tuple[bool, str]]:
    """Unicorn 调用级·K2 开机恢复（12_persistence.md §9.4/§9.5/§9.6）。"""
    key &= 0xFFFF
    out: list[tuple[bool, str]] = []

    # ---- P1：完整 boot 解包流程走尾钩——有效页 +0x1D=2 → 0x200005A0==2
    try:
        uc, _trap, calls, sw, preset, boot_unpack, _cf = _make_boot_uc(patched)
        preset(100, 2)
        boot_unpack()
        ok = uc.mem_read(STATE_BYTE, 1) == b"\x02"
        ok = ok and uc.mem_read(KEY_PERSIST_ADDR, 1) == b"\x02"   # 影子块已装载
        ok = ok and [(w[0], w[2]) for w in sw] == [(STATE_BYTE, 2)]  # 恰 1 次写=恢复值
        out.append((ok, "Unicorn K2 开机恢复：完整 boot 解包（页扫描→装载→内联校验）经 "
                    "0x08015C22 尾钩，有效页 +0x1D=2 → 0x200005A0==2，"
                    "运行字节恰被写 1 次（恢复值 2），影子块 0x20000A01==2"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn K2 开机恢复(=2) 异常: %s" % e))

    # ---- P2：+0x1D 位域编码（KEY&3 | OD11<<2）：1→(1,0)；4/5/6 → OD11=1；垃圾 7/0xFF → 双 0
    try:
        ok, detail = True, []
        for val, want_key, want_od in ((1, 1, 0), (4, 0, 1), (5, 1, 1), (6, 2, 1),
                                       (3, 0, 0), (7, 0, 0), (0xFF, 0, 0)):
            uc, _trap, _calls, sw, preset, boot_unpack, _cf = _make_boot_uc(patched)
            preset(100, val)
            boot_unpack()
            got_key = uc.mem_read(STATE_BYTE, 1)[0]
            got_od = uc.mem_read(OD11_FLAG, 1)[0]
            detail.append("+0x1D=0x%02X→(key=%d,od=%d)" % (val, got_key, got_od))
            ok = ok and got_key == want_key and got_od == want_od and len(sw) <= 1
        out.append((ok, "Unicorn K2 位域解码：+0x1D = KEY&3 | OD11<<2（合法 0..6），"
                    "key 位 >2 归 0、od=(v>>2)&1，垃圾 7/0xFF 双双归 0（首刷 EEPROM 页垃圾场景）[%s]"
                    % ", ".join(detail)))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn K2 钳位路径异常: %s" % e))

    # ---- P3：空区（全 0xFF，首刷）→ 不走解包/K2，状态回落 0，走打包+擦+写首刷路径
    try:
        uc, _trap, calls, _sw, _preset, boot_unpack, _cf = _make_boot_uc(patched)
        boot_unpack()
        called = [c[0] for c in calls]
        ok = uc.mem_read(STATE_BYTE, 1) == b"\x00"
        ok = ok and FLASH_ERASE_FN in called and FLASH_PROG_FN in called
        out.append((ok, "Unicorn 首刷兼容：EEPROM 全空 → boot 走 0x08015ED2 打包+擦+写路径"
                    "（擦/编程桩被调用），K2 尾钩不执行，状态回落 0（关）= 未打补丁默认"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 首刷兼容异常: %s" % e))

    # ---- P4：恢复时序——boot 恢复后 APPLY_A 的 sync（0x0800DF22 同款调用）用恢复后档位
    try:
        uc, _trap, calls, _sw, preset, boot_unpack, call_fn = _make_boot_uc(patched)
        preset(100, 2)
        boot_unpack()
        calls.clear()
        call_fn(SYNC_FN, r0=5)
        sync_regs = [(c[1], c[2]) for c in calls if c[0] == CC_WRITE_REG and c[1] in (4, 5)]
        want = key ^ (5 & 0x7F)
        got = (sync_regs[0][1] << 8) | sync_regs[1][1] if len(sync_regs) == 2 else -1
        ok = got == want and sync_regs[0][0] == 4 and sync_regs[1][0] == 5
        out.append((ok, "Unicorn 恢复时序：boot 解包恢复 0x200005A0=2 后立即 sync(id=5)，"
                    "SYNC1/SYNC0=0x%04X=KEY^(ID&0x7F)（用恢复后档位，早于任何 RF 动作）" % want))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 恢复时序异常: %s" % e))

    # ---- P5：原版语义回归——同一 boot 场景下，原版镜像与补丁镜像解包后常驻 RAM
    #          （0x20000000..0x20001000）仅差 4 字节：0x200005A0（K2 唯一新增副作用）
    #          + 0x20000116/0x20000117（功率 §8-A.4/5 的有意副作用：测试页 settings
    #          字节为 0xFF → F_I 钳位由原版 0x50 变为 0x64）+ 0x200005AA（K2 位域解码
    #          写 OD11_FLAG，测试页 +0x1D=2 → od=0 与原版零值同值，放行集内防御性收录）。
    #          0x08015C22 尾钩原流（r0/ip/r2/0x20000034）与标志位行为逐位一致。SP 以下的
    #          钩子瞬时 push/pop 残渣 0x2000EFD4..0x2000EFDF 不在比较范围——弹出后永不被读
    try:
        with open(_image_path(), "rb") as f:
            orig = f.read()
        if hashlib.sha256(orig).hexdigest() != IMAGE_SHA256:
            out.append((True, "原版语义回归跳过：本地固件 sha256 不匹配（不记为失败）"))
        else:
            snap = []
            for img in (orig, patched):
                uc, _trap, _calls, _sw, preset, boot_unpack, _cf = _make_boot_uc(img)
                preset(100, 2)
                boot_unpack()
                snap.append(bytes(uc.mem_read(0x20000000, 0x1000)))
            diffs = [0x20000000 + i for i, (a, b) in enumerate(zip(*snap)) if a != b]
            use_pwr = _use_power(opts)
            want_pwr = _sat(opts) if use_pwr else POWER_SAT_ORIG
            allowed = {STATE_BYTE, OD11_FLAG} | ({RAM_VAL116, RAM_VAL117} if use_pwr else set())
            required = {STATE_BYTE} | ({RAM_VAL116, RAM_VAL117} if use_pwr else set())
            ok = set(diffs) <= allowed \
                and required <= set(diffs) \
                and snap[1][STATE_BYTE - 0x20000000] == 2 \
                and snap[1][RAM_VAL116 - 0x20000000] == want_pwr \
                and snap[1][RAM_VAL117 - 0x20000000] == want_pwr \
                and snap[0][RAM_VAL116 - 0x20000000] == 0x50 \
                and snap[0][RAM_VAL117 - 0x20000000] == 0x50 \
                and snap[1][OD11_FLAG - 0x20000000] == 0
            out.append((ok, "Unicorn 原版语义回归：原版 vs 补丁镜像同场景完整 boot 解包，"
                        "常驻 RAM 0x20000000..0x20001000 差异 ⊆ {0x200005A0(=2), "
                        "0x20000116/17(0x50→0x%02X, §8-A.4/5 有意钳位), 0x200005AA(od=0 与原版同值不产生差异)}"
                        "且前三者必现，0x08015C20..0x08015C2A 原流（含 0x20000034）与标志位行为逐位一致"
                        "（实际差异: %s）" % (want_pwr, ", ".join(hex(d) for d in diffs))))
    except FileNotFoundError:
        out.append((True, "原版语义回归跳过：本地无原版固件"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 原版语义回归异常: %s" % e))
    return out


def _verify_sync1_uc(patched: bytes, key: int) -> list[tuple[bool, str]]:
    """Unicorn 调用级·RF1（Sub/外部模块）同步字三态覆盖（2026-12-06 补 S2）。

    直调**原版真实函数** `0x0800CEAC`（非打桩）：其 `adds r4,#1 / udiv r4,r6,r4` 6 B 已被
    `b.w sync1_dispatch` 截获。RF1 的 SPI 辅助函数与 RF2 不同（`0x08015520` strobe /
    `0x08015536` write_reg / `0x0801516C` delay），单独打桩；其余复用 `_make_uc`。
    断言：状态 0 → 原版 `50024/(id+1)`；状态 1/2 → `KEY^(id&0x7F)`；写 SYNC1/SYNC0 值逐组对拍。
    """
    try:
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import (
            UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP,
        )
    except Exception as e:  # noqa: BLE001
        return [(False, "unicorn 不可用: %s" % e)]

    RF1_FN = 0x0800CEAC
    STROBE1, WRITE1, DELAY1 = 0x08015520, 0x08015536, 0x0801516C
    key &= 0xFFFF
    out: list[tuple[bool, str]] = []

    try:
        uc, sp, trap, _cap = _make_uc(patched)
        captured: dict[int, int] = {}

        def on_wr(u, _addr, _s, _ud):
            captured[u.reg_read(UC_ARM_REG_R0)] = u.reg_read(UC_ARM_REG_R1)
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

        def on_void(u, _addr, _s, _ud):
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

        uc.hook_add(UC_HOOK_CODE, on_wr, begin=WRITE1, end=WRITE1)
        for a in (STROBE1, DELAY1):
            uc.hook_add(UC_HOOK_CODE, on_void, begin=a, end=a)

        ok = True
        detail: list[str] = []
        bases: dict[int, int] = {}       # 记录 id=0 的原版值，验证"关态未被污染"
        for state, tag in ((0, "关"), (1, "开"), (2, "AR")):
            for ident in (0, 1, 5, 0x7F, 0xFF):
                uc.mem_write(STATE_BYTE, bytes([state]))
                captured.clear()
                uc.reg_write(UC_ARM_REG_SP, sp)
                uc.reg_write(UC_ARM_REG_R0, ident)
                uc.reg_write(UC_ARM_REG_LR, trap | 1)
                uc.emu_start(RF1_FN | 1, 0, count=200_000)
                got = ((captured.get(4, -1) << 8) | captured.get(5, -2)) & 0xFFFF
                want = ((50024 // (ident + 1)) if state == 0
                        else (key ^ (ident & 0x7F))) & 0xFFFF
                if state == 0:
                    bases[ident] = got
                if got != want:
                    ok = False
                    detail.append("%s/id=%d: %04X!=%04X" % (tag, ident, got, want))
        out.append((ok,
                    "Unicorn RF1 同步字·三态覆盖（补 S2：0x%08X 6B → b.w sync1_dispatch(0x%08X)）："
                    "关态 → 原版 50024/(id+1)（id=0/1/5/0x7F/0xFF → %s）、开/AR → KEY^(id&0x7F)"
                    "（KEY=0x%04X，id=0 → 0x%04X）；15 组写 SYNC1/SYNC0 全对%s"
                    % (S2_SYNC_DIV, TAIL_SYNC1_DISPATCH,
                       "/".join(str(bases.get(v, "?")) for v in (0, 1, 5, 0x7F, 0xFF)),
                       key, key, "" if ok else "（" + "; ".join(detail) + "）")))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn RF1 同步字·三态覆盖异常: %s" % e))
    return out


def _run_resync(uc, sp: int, trap: int, cap2: dict, cap1: dict,
                state: int, ident: int) -> tuple[int, int]:
    """在给定三态/id 下执行一次 resync_rf，返回 (RF2 写入值, RF1 写入值)。"""
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP

    uc.mem_write(STATE_BYTE, bytes([state]))
    uc.mem_write(RF_ID_ADDR, bytes([ident]))
    cap2.clear()
    cap1.clear()
    uc.reg_write(UC_ARM_REG_SP, sp)
    uc.reg_write(UC_ARM_REG_LR, trap | 1)
    uc.emu_start(RESYNC_VA | 1, 0, count=400_000)
    v2 = ((cap2.get(4, -1) << 8) | cap2.get(5, -2)) & 0xFFFF
    v1 = ((cap1.get(4, -1) << 8) | cap1.get(5, -2)) & 0xFFFF
    return v2, v1


def _verify_resync_uc(patched: bytes, key: int) -> list[tuple[bool, str]]:
    """Unicorn 调用级·同步字即时重下发（docs/20_keyoff_resync.md）。

    这是「关闭 KEY 后必须重启才能被原版协议引闪」的回归断言：状态字节只决定
    *下一次* sync_writer 写什么，芯片里的 SYNC1/SYNC0 不会自己变。resync_rf 在
    click14 落盘后被调用，必须把**当前**状态对应的同步字立刻写回两路芯片。

    直调补丁段 0x08065930（不经过菜单 UI）：
      - 状态 0 → 原版 50024/(id+1)；
      - 状态 1/2 → KEY^(id&0x7F)；
      - RF2（0x08016BB4）与 RF1（0x0800CEAC）**逐值一致**；
      - 专项：芯片停在 KEY 值 → 点回关 → 两路立即变成原版值且 != KEY 值。
    """
    try:
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import (
            UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
        )
    except Exception as e:  # noqa: BLE001
        return [(False, "unicorn 不可用: %s" % e)]

    W1, S1, D1 = 0x08015536, 0x08015520, 0x0801516C   # RF1 write_reg / strobe / delay
    key &= 0xFFFF
    out: list[tuple[bool, str]] = []

    try:
        uc, sp, trap, cap2 = _make_uc(patched)
        cap1: dict[int, int] = {}

        def on_wr1(u, _a, _s, _ud):
            cap1[u.reg_read(UC_ARM_REG_R0)] = u.reg_read(UC_ARM_REG_R1)
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

        def on_void(u, _a, _s, _ud):
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

        uc.hook_add(UC_HOOK_CODE, on_wr1, begin=W1, end=W1)
        for a in (S1, D1):
            uc.hook_add(UC_HOOK_CODE, on_void, begin=a, end=a)
        # resync 尾 pop{pc} 回到哨兵 → 立即停机（哨兵是 `b .`，否则白跑 count）
        uc.hook_add(UC_HOOK_CODE, lambda u, _a, _s, _ud: u.emu_stop(),
                    begin=trap, end=trap)

        ok, detail, shown = True, [], []
        for state, tag in ((0, "关"), (1, "开"), (2, "AR")):
            for ident in (0, 1, 5, 0x7F, 0xFF):
                v2, v1 = _run_resync(uc, sp, trap, cap2, cap1, state, ident)
                want = ((50024 // (ident + 1)) if state == 0
                        else (key ^ (ident & 0x7F))) & 0xFFFF
                if state == 0 and ident in (0, 5):
                    shown.append("关/id=%d:%04X" % (ident, v2))
                if state == 1 and ident == 0:
                    shown.append("开/id=0:%04X" % v2)
                if v2 != want or v1 != want:
                    ok = False
                    detail.append("%s/id=%d RF2=%04X RF1=%04X want=%04X"
                                  % (tag, ident, v2, v1, want))
        out.append((ok, "Unicorn 同步字即时重下发·三态 × 5 id（直调 resync_rf @0x%08X）："
                    "状态 0 → 原版 50024/(id+1)、1/2 → KEY^(id&0x7F)，RF2 与 RF1 逐值一致"
                    "（15 组双通道全对）[%s]%s"
                    % (RESYNC_VA, ", ".join(shown),
                       "" if ok else "（" + "; ".join(detail) + "）")))

        # ---- 用户场景回归：芯片停在 KEY 同步字，点回关 → 无需重启即恢复原版
        v2_key, v1_key = _run_resync(uc, sp, trap, cap2, cap1, 1, 5)
        v2_off, v1_off = _run_resync(uc, sp, trap, cap2, cap1, 0, 5)
        want_key = (key ^ 5) & 0xFFFF
        want_off = 50024 // 6
        ok2 = (v2_key, v1_key) == (want_key, want_key) \
            and (v2_off, v1_off) == (want_off, want_off) and v2_off != v2_key
        out.append((ok2, "Unicorn 回归·关 KEY 免重启：id=5 时芯片先落 KEY 同步字 "
                    "0x%04X（两路）→ 状态点回 0 后 resync 立即改写为原版 0x%04X"
                    "（50024/6）且不等于 KEY 值 → 原版协议引闪恢复，无需重启%s"
                    % (v2_key, v2_off,
                       "" if ok2 else "（实际 RF2 %04X→%04X / RF1 %04X→%04X）"
                       % (v2_key, v2_off, v1_key, v1_off))))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 同步字即时重下发异常: %s" % e))
    return out


# ---- 功率解锁 1/512（11 号文档 v2 §8-F）：静态 + Unicorn ----

# R 表弱端延伸区快照（101 项厂家全量表 R[0..19]，补丁零改动守卫）
_R_WEAK_SNAPSHOT = (28, 28, 29, 29, 30, 30, 31, 31, 31, 32, 32, 33, 33, 34, 34, 35, 35, 36, 37, 38)
# Boot defaults remain intact.
_POWER_INVARIANTS = (
    (0x08015C4C, "4629", "F_I 瞬态 0x46 钳位保留"),
    (0x0800DF46, "5020", "F_B 出厂复位默认 0x50 保留"),
)


def _verify_power_static(patched: bytes, opts: dict) -> list[tuple[bool, str]]:
    """§8-F 静态断言：改后字节 / 原版指纹守卫 / R 表完整性 / HSS+出厂不变量 / literal 解码。

    按 opts 取 `_power_sites(opts)` 作为断言对象——三项独立开关任意组合都能自洽比对。
    """
    results: list[tuple[bool, str]] = []
    sites = _power_sites(opts)
    sat = _sat(opts)
    # 1) 改后字节逐字节相等
    pbad = [d.split(" ")[0] for va, _o, new, d in sites
            if patched[_off(va):_off(va) + len(new) // 2] != bytes.fromhex(new)]
    results.append((not pbad,
                    "功率层共 %d 处改后字节逐字节相等（sat=0x%02X；Layer C 钳位 + Layer D 显示/索引%s）%s"
                    % (len(sites), sat,
                       " + Layer FJ F_J 收码阈值（OD11 关）" if not opts.get("overdrive_11") else "",
                       "" if not pbad else "，异常: " + ", ".join(pbad))))
    # 2) 原版固件指纹守卫（防错位写入：原版字节必须与本模块记录一致）
    try:
        with open(_image_path(), "rb") as f:
            orig = f.read()
        if hashlib.sha256(orig).hexdigest() != IMAGE_SHA256:
            results.append((True, "功率补丁点原版指纹守卫跳过：本地固件 sha256 不匹配"))
        else:
            obad = [d.split(" ")[0] for va, o, _n, d in sites
                    if orig[_off(va):_off(va) + len(o) // 2] != bytes.fromhex(o)]
            ibad = [d for va, o, d in _POWER_INVARIANTS
                    if patched[_off(va):_off(va) + len(o) // 2] == bytes.fromhex(o)
                    and orig[_off(va):_off(va) + len(o) // 2] != bytes.fromhex(o)]
            results.append((not obad,
                            "功率 %d 处原版字节指纹守卫（改前锚点全部命中，无错位写入）%s"
                            % (len(sites), "" if not obad else "，异常: " + ", ".join(obad))))
    except FileNotFoundError:
        results.append((True, "功率补丁点原版指纹守卫跳过：本地无原版固件"))
    # 3) R 表完整性：R 区零改动（弱端快照逐字节）+ R[20..100]==table1 逐字节（patched 侧双读）
    r_vals = list(struct.unpack("<101H", patched[_off(R_TABLE_VA):_off(R_TABLE_VA) + 202]))
    t1_vals = list(struct.unpack("<81H", patched[_off(TABLE1_VA):_off(TABLE1_VA) + 162]))
    ok = r_vals[:20] == list(_R_WEAK_SNAPSHOT) and r_vals[20:] == t1_vals \
        and r_vals[20] == 39 and r_vals[10] == 32
    results.append((ok,
                    "R 表完整性：101 项全量能量表 0x08032AAE 零改动（弱端快照逐字节 + "
                    "R[20..100]≡table1），val=0x50→R[20]=39、val=0x5A→R[10]=32（1/512）、"
                    "val=0x64→R[0]=28（1/1024 厂家标定值）"))
    # 4) HSS / 出厂默认不变量
    ibad = [d for va, o, d in _POWER_INVARIANTS
            if patched[_off(va):_off(va) + len(o) // 2] != bytes.fromhex(o)]
    results.append((not ibad,
                    "启动与复位默认值保持不变%s"
                    % ("" if not ibad else "，异常: " + "; ".join(ibad))))
    # 5) D20/D21 解码守卫：F_D2 主路径 ldr r1,[pc,#0x48] 必须恰指 lit 0x0800F100（=R 基址词）；
    #    §8-E stub 的 ldr r1,[pc,#0x18] @0x0800F0C2 必须恰指 lit 0x0800F0DC（=重定位 alt 基址）
    lit_main = ((0x0800F0B6 + 4) & ~3) + 0x48
    lit_alt = ((0x0800F0C2 + 4) & ~3) + 0x18
    ok = lit_main == 0x0800F100 and lit_alt == 0x0800F0DC and \
        struct.unpack("<I", patched[_off(0x0800F100):_off(0x0800F100) + 4])[0] == R_TABLE_VA and \
        struct.unpack("<I", patched[_off(0x0800F0DC):_off(0x0800F0DC) + 4])[0] == \
        ALT_TABLE_VA + 2 - 0x50
    results.append((ok,
                    "literal 解码守卫：F_D2 主路径 ldr r1,[pc,#0x48] -> 0x0800F100(=R 基址)，"
                    "§8-E stub ldr r1,[pc,#0x18] -> 0x0800F0DC(=重定位 alt 基址 0x0803291C)"
                    "（pool 字面量池内原位改词，无距离漂移）"))
    # 6) E22 重写块 capstone 线性回读：0x0800F098..0x0800F0F6（F_D2+池+F_D3）全可解码
    try:
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
        md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
        blob = patched[_off(0x0800F098):_off(0x0800F0F6)]
        insns = list(md.disasm(blob, 0x0800F098))
        covered = sum(i.size for i in insns)
        ok = covered == len(blob)
        results.append((ok,
                        "§8-E 重写区 capstone 线性回读：F_D2 入口..F_D3（0x0800F098..0x0800F0F6）"
                        "全可解码无死字节（cmp/bcc/ldr/ldrh.w/bx 重写块）%s"
                        % ("" if ok else "（%d/%d B）" % (covered, len(blob)))))
    except Exception as e:  # noqa: BLE001
        results.append((False, "§8-E capstone 回读异常: %s" % e))
    # 7) §11/§10 分数字屏：B16 pool 解码守卫（0x08013AF2 ldr r1,[pc,#0x264] 必须恰指
    #    lit 0x08013D58 = B16 词 = 尾部指针表基址）+ W-B 取串守卫（0x08013AF4
    #    ldr.w r2,[r1,r0,lsl#2] = 51f82020）+ W-C 指针表 12 槽/字符串块内容守卫
    #    （idx0 → "1024\0" 5B 逐字节，idx11 守卫空串，无残留旧 flat 表）+ W-A 段
    #    capstone 线性回读全可解码 + RAM 表 0x2000017C 零引用。
    try:
        lit = ((0x08013AF2 + 4) & ~3) + 0x264
        pool_word = struct.unpack("<I", patched[_off(0x08013D58):_off(0x08013D58) + 4])[0]
        wb_ok = patched[_off(0x08013AF4):_off(0x08013AF4) + 4] == bytes.fromhex("51f82020")
        pt = patched[_off(FRACTION_TABLE_VA):_off(FRACTION_TABLE_VA) + 48]
        sb = patched[_off(FRACTION_STR_VA):_off(FRACTION_STR_VA) + 35]
        ptrs = struct.unpack("<12I", pt)
        str_ok = (ptrs == FRACTION_STR_VAS and sb == FRACTION_STR_BLOCK
                  and patched[_off(FRACTION_STR_VA):_off(FRACTION_STR_VA) + 5] == b"1024\x00"
                  and patched.count(b"1024\x00\x00\x00\x00") == 0)  # 旧 flat ×8B 表残留守卫
        ram_refs = struct.pack("<I", RAM_DENOM_TBL)
        ok = (lit == 0x08013D58 and pool_word == FRACTION_TABLE_VA and wb_ok and str_ok
              and patched.count(ram_refs) == 0)
        results.append((ok,
                        "§10/§11 分数字屏守卫：0x08013AF2 ldr r1,[pc,#0x264] -> 0x08013D58(=%08X 指针表基址)，"
                        "W-B 取串 ldr.w r2,[r1,r0,lsl#2]（51f82020），指针表 12 槽 → 1024/512/256/128/64/"
                        "32/16/8/4/2/1/守卫空串逐槽一致且无旧 flat 表残留，全镜像 0x2000017C 字面量引用计数==0 %s"
                        % (FRACTION_TABLE_VA,
                           "" if ok else "（解码/取串/表内容/落位异常）")))
    except Exception as e:  # noqa: BLE001
        results.append((False, "§11 分数字屏静态守卫异常: %s" % e))
    # 8) W-A 洞 + wl cave capstone 线性回读（0x08015C6A 4B 洞 + 尾部 od11_wl 段；
    #    原版链区 0x08015C6E..0x08015C91 含活代码 0x08015C7E 原样保留，由保护区断言覆盖）
    try:
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
        md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
        hole = patched[_off(0x08015C6A):_off(0x08015C6A) + 4]
        # wl cave 的 cmp 立即数 = sat：必须用同 sat 构建的尾部，模块级 _TAIL 是 sat=0x64 快照
        _, wlblob = _tail_for(0, sat)["od11"]["od11_wl"]
        blob = patched[_off(WL_HOOK_VA):_off(WL_HOOK_VA) + len(wlblob)]
        ok = hole == bytes.fromhex("50f0b9b9")
        insns = list(md.disasm(blob, WL_HOOK_VA))
        covered = sum(i.size for i in insns)
        ok = ok and covered == len(blob)
        results.append((ok,
                        "W-A 白名单拦截洞 capstone 回读（饱和值 0x%02X）：0x08015C6A b.w 0x%08X（50f0b9b9），"
                        "wl cave（cmp 0x5A / 0x%02X beq 放行 + 复刻 cmp#0x32 回 0x08015C6E + b.w 0x08015C92）"
                        "全可解码无死字节；原版链区含活代码 0x08015C7E（bpl 0x08015C42 引用）原样保留 %s"
                        % (sat, WL_HOOK_VA, sat, "" if ok else "（%d/%d B）" % (covered, len(blob)))))
    except Exception as e:  # noqa: BLE001
        results.append((False, "W-A capstone 回读异常: %s" % e))
    return results


_POWER_SP = 0x2000F000
_POWER_COUNT = 400_000

# OD11 尾部段 capstone 目标白名单（_verify_tail_disasm 用）
_OD11_TARGETS = {
    "od11_scale": {0x08015FF0},
    "od11_inc": {0x080112EC},
    "od11_dec": {0x0800DA5C},
    "od11_rf_g1": {0x08014CAA, 0x08014C96},
    "od11_rf_g2": {0x08014CC6, 0x08014CBE, 0x08014CD2},
    "od11_rf_j1": {0x08016318},
    "od11_rf_j2": {0x08016344},
    "od11_disp": {0x08013994, 0x08013AA6, 0x08013A92, OD11_NUM_RESTORE_VA,
                  LVG_HIDE, LVG_SET_POS, LVG_SET_TEXT, LVG_ATTR774},
    "od11_num_restore": {LVG_SET_POS, LVG_ATTR774, LVG_SET_TEXT},
    "od11_denom_font": {0x08013AB4, 0x08013AAA, LVG_ATTR774},
    "od11_wl": {0x08015C6E, 0x08015C92},
}


def _verify_od11_static(patched: bytes, opts: dict | None = None) -> list[tuple[bool, str]]:
    """14 号文档 §7 静态断言：八站点字节+目标 / 能量函数保护区 / 0x157C cap / RAM 零引用 / 快照。

    `opts` 只用于取 sat（1/512 时 od11_rf 洞内 cmp 阈值与 W-A、W-D 的模块级快照不同），
    缺省按历史默认 sat=0x64 处理。W-A / W-D 两处洞属功率层（Layer C / Layer D），
    功率档全关时不在镜像里，故按 `_power_sites(opts)` 的实际在位情况决定是否断言。
    """
    opts = opts or {}
    results: list[tuple[bool, str]] = []
    try:
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    except Exception as e:  # noqa: BLE001
        return [(False, "capstone 不可用: %s" % e)]
    import re as _re
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    sat = _sat(opts)
    live = {va for va, _o, _n, _d in _power_sites(opts)}
    # 1) 八处改写（八站点 4B）：改后 b.w 目标 capstone 解析 == 洞地址
    expected = dict((va, new) for va, new, _ in build_od11_patches(sat=sat))
    site2target = {P1_SCALE_SITE: OD11_SCALE_VA, P2_DEC_SITE: OD11_DEC_VA,
                   P3_INC_SITE: OD11_INC_VA, P4_RF_G1_SITE: OD11_RF_G1_VA,
                   P5_RF_G2_SITE: OD11_RF_G2_VA, P6_RF_J1_SITE: OD11_RF_J1_VA,
                   P7_RF_J2_SITE: OD11_RF_J2_VA, P8_DISP_SITE: OD11_DISP_VA,
                   0x08013AA6: DENOM_FONT_VA,  # W-D（POWER 表内，目标为 od11 尾部段）
                   0x08015C6A: WL_HOOK_VA}     # W-A 同上
    expected = {va: new for va, new in expected.items()
                if va in site2target
                and (va in _OD11_SITE_VAS or va in live)}
    bad = []
    for va, want in expected.items():
        got = patched[_off(va):_off(va) + len(want)]
        if got != want:
            bad.append(hex(va) + ":字节")
            continue
        ins = next(iter(md.disasm(got, va)), None)
        if ins is None or not ins.op_str.endswith(hex(site2target[va])):
            bad.append(hex(va) + ":目标")
    results.append((not bad,
                    "OD11 %d 处改写字节与 b.w 目标逐条一致（P1 能量函数/P2 F_A/P3 F_F/P4..P7 RF 四站/"
                    "P8 分数字屏，全部 b.w 尾部洞；第六轮已撤除 P9，故不在此列%s）%s"
                    % (len(expected),
                       "；W-A/W-D 归一在此（属功率层，功率档全关时不在镜像）" if len(expected) == 8 else "",
                       "" if not bad else "，异常: " + ", ".join(bad))))
    # 1b) 第六轮撤除 P9 专项：0x08013ACA 的 18B "+"-锚点必须逐字节 == 原版，其后原版
    #     bl align_to（0x08013ADC→0x0802717C）原位保留（此前被 b.w plus_anchor + nop 覆盖）
    ins = next(iter(md.disasm(patched[_off(P9_ALIGN_TO_BL_SITE):_off(P9_ALIGN_TO_BL_SITE) + 4],
                              P9_ALIGN_TO_BL_SITE)), None)
    bl_ok = (ins is not None and ins.mnemonic == "bl" and ins.op_str.endswith("0x802717c"))
    cave = patched[_off(P9_CAVE_SITE):_off(P9_CAVE_SITE) + len(P9_CAVE_ORIG)]
    cave_ok = cave == P9_CAVE_ORIG
    #     W-D 洞（0x08013AA6 4B b.w）不在该 18B 区间内，零交叠，只允许 RF/HSS 代码占用空白区
    band_ok = patched[_off(FILL_BAND_LO):_off(FILL_BAND_HI)] == _fill_band_image(opts)
    results.append((bl_ok and cave_ok and band_ok,
                    "P9 撤除专项（第六轮）：0x%08X 的 18B \"+\"-锚点逐字节 == 原版"
                    "（`str r6,[sp]/ldr.w r1,[r4+0x94]/ldr.w r0,[r4+0xA0]/mvn r3,#0xF/movs r2,#0x14/"
                    "adds r4,#0x70`；旧的 b.w plus_anchor + 14×nop 已全部回退）、原版 bl align_to"
                    "（0x%08X→0x0802717C）每档照常执行、镜像填充带 0x%08X..0x%08X 仅含登记段"
                    "（'+' 字体 gdsc/位图/cmap/fmt/lv_font_t 与 plus_anchor 段全删）%s"
                    % (P9_CAVE_SITE, P9_ALIGN_TO_BL_SITE, FILL_BAND_LO, FILL_BAND_HI,
                       "" if (bl_ok and cave_ok and band_ok)
                       else "（cave=%s bl=%s band=%s）"
                            % (cave.hex(" "), bl_ok, band_ok))))
    # 2) 能量函数保护区：0x08015FF0..0x08016023 逐字节不变（bx lr + pool 0x20000028/0x200009AC）
    #    + 全镜像 movw #0x157C（cap 5500）引用计数不变（9000 cap 只在 od11_scale 洞内）
    try:
        with open(_image_path(), "rb") as f:
            orig = f.read()
        if hashlib.sha256(orig).hexdigest() != IMAGE_SHA256:
            results.append((True, "OD11 保护区/cap 计数守卫跳过：本地固件 sha256 不匹配"))
        else:
            prot_ok = patched[_off(SCALE_PROTECT_LO):_off(SCALE_PROTECT_HI)] == \
                orig[_off(SCALE_PROTECT_LO):_off(SCALE_PROTECT_HI)]
            cap_ok = patched.count(EN_CAP_ORIG_MOVW) == orig.count(EN_CAP_ORIG_MOVW)
            lit_ok = (orig.count(struct.pack("<I", OD11_FLAG)) == 0
                      and orig.count(struct.pack("<I", OD11_FLAG + 1)) == 0)
            snap_ok = (patched[_off(R_TABLE_VA):_off(R_TABLE_VA) + 202]
                       == orig[_off(R_TABLE_VA):_off(R_TABLE_VA) + 202]
                       and patched[_off(0x0802EC30):_off(0x0802EC60)]
                       == orig[_off(0x0802EC30):_off(0x0802EC60)])
            # 第六轮：两个**被引用**的字库必须逐字节 == 原版（"零改动、纯引用"的直接证据）：
            # 分母大字库 0x0804AF04（含紧邻 fmt）+ 分子 "1.1" 字库 0x0804C990（含紧邻 fmt）
            font_ok = (patched[_off(0x0804AE6C):_off(0x0804AE6C) + 180]
                       == orig[_off(0x0804AE6C):_off(0x0804AE6C) + 180]
                       and patched[_off(0x0804C8F8):_off(0x0804C8F8) + 180]
                       == orig[_off(0x0804C8F8):_off(0x0804C8F8) + 180]
                       and patched[_off(0x0804C374):_off(0x0804C374) + 16]
                       == orig[_off(0x0804C374):_off(0x0804C374) + 16])
            # 分子文本 "1.1" 确实落在尾部数据区（4B，其后 0xFF / 不与他人重叠）
            num11 = patched[_off(STR_OD11_NUM11_VA):_off(STR_OD11_NUM11_VA) + 4]
            str_ok = num11 == b"1.1\x00" and orig.count(b"1.1\x00") == 0
            results.append((prot_ok and cap_ok and lit_ok and snap_ok and font_ok and str_ok,
                            "OD11 静态守卫：能量函数 0x08015FF0..0x08016023 保护区逐字节不变（含 pool "
                            "0x20000028/0x200009AC）；movw #0x157C(5500) 全镜像计数不变（9000 cap 仅在 od11_scale 洞内）；"
                            "0x200005AA/AB 原版零字面量引用；R 表 + 字串池 0x0802EC30..0x0802EC60 快照不变；"
                            "**两字库零改动**：分母大字库 0x0804AE6C..（gdsc/cmap/fmt/lv_font_t）与分子 \"1.1\" "
                            "字库 0x0804C8F8.. 逐字节 == 原版、原版 \"+\" 小字库 0x0804C374 快照不变（第六轮不再引用）；"
                            "分子串 \"1.1\" @0x%08X = %s%s"
                            % (STR_OD11_NUM11_VA, num11.hex(" "),
                               "" if (prot_ok and cap_ok and lit_ok and snap_ok and font_ok and str_ok)
                               else "（prot=%s cap=%s lit=%s snap=%s font=%s str=%s）"
                               % (prot_ok, cap_ok, lit_ok, snap_ok, font_ok, str_ok))))
    except FileNotFoundError:
        results.append((True, "OD11 保护区守卫跳过：本地无原版固件"))
    return results


def _make_power_uc(image: bytes):
    """功率验证专用 Unicorn：ROM/RAM/GPIO(0x40020810) 映射 + 指定地址停机钩子。

    run(entry, regs=[(reg_id, val)...], stops=[...], gpio=0)：gpio 字 bit3
    （F_A/F_F 读 0x40020810 后 lsls #0x1C 测 bit3）1=细步 0=粗步。
    """
    from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x08000000, 0x100000)
    uc.mem_write(0x08000000, b"\xff" * 0x100000)
    uc.mem_write(BASE, image)
    uc.mem_map(0x20000000, 0x100000)
    uc.mem_map(0x40020000, 0x1000)
    trap = 0x200FFF00
    uc.mem_write(trap, b"\xfe\xe7")

    def run(entry: int, regs=(), stops=(), gpio: int = 0) -> None:
        uc.mem_write(GPIO_IDR, struct.pack("<I", gpio))
        for rid, val in regs:
            uc.reg_write(rid, val)
        hooks = [uc.hook_add(UC_HOOK_CODE, lambda u, _a, _s, _d: u.emu_stop(),
                             begin=s, end=s) for s in stops]
        uc.reg_write(UC_ARM_REG_SP, _POWER_SP)
        uc.reg_write(UC_ARM_REG_LR, trap | 1)
        uc.emu_start(entry | 1, 0, count=_POWER_COUNT)
        for h in hooks:
            uc.hook_del(h)

    return uc, trap, run


def _verify_direct_hss(patched, opts):
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_PC, UC_ARM_REG_SP,
    )

    out = []
    uc, end, run = _make_power_uc(patched)
    sat = _sat(opts)
    for entry in (0x080149A0, 0x08016024):
        def receive(group, key, value):
            run(entry, regs=[(UC_ARM_REG_R0, group), (UC_ARM_REG_R1, key), (UC_ARM_REG_R2, value)],
                stops=(end,))
            return (uc.reg_read(UC_ARM_REG_PC) == end and uc.reg_read(UC_ARM_REG_SP) == _POWER_SP)

        ok = True
        for slot in (0, 4):
            uc.mem_write(0x20000091, bytes([slot]))
            for index in (0, 5, 6, 15):
                uc.mem_write(RAM_SETTINGS + 16, bytes([index]))
                group = (index + 10) % 16
                ok &= receive(0x50, 0xC0, 3) and receive(group, 0xB9, 0xAA)
                for k in range(0xE0, 0xE6):
                    ok &= receive(0x50, k, 0x17)
                ok &= receive((group + 1) % 16, 0xE5, 0xB0)
                ok &= uc.mem_read(0x20000060 + slot, 1)[0] == 0xAA
                ok &= uc.mem_read(0x20000021, 1)[0] == 3
                uc.mem_write(_RX_PREF, b"\x01")
                for k in range(0xE0, 0xE7):
                    ok &= receive(group, k, 0x82)
                ok &= uc.mem_read(0x20000060 + slot, 1)[0] == 0xAA
                ok &= uc.mem_read(TTL_PROFILE, 1)[0] == 0
                uc.mem_write(_RX_PREF, b"\x00")
                for value in (0, 0x58, 0x70, 0xA0, 0xC0, 0xFF):
                    ok &= receive(group, 0xE5, value)
                    ok &= uc.mem_read(0x20000060 + slot, 1)[0] == value
                    ok &= uc.mem_read(0x20000021, 1)[0] == 1
        uc.mem_write(RAM_SETTINGS + 16, b"\x00")
        uc.mem_write(RAM_MODE34, b"\x11")
        uc.mem_write(RAM_SETTINGS + 3, b"\x01")
        for code in (70, 71, 80, sat, sat + 1, 255):
            ok &= receive(10, 0xBC, code)
            ok &= uc.mem_read(RAM_VAL116, 1)[0] == (255 if code == 255 else min(sat, code))
        out.append((ok, f"Direct EV @0x{entry:08X} AUT / STD、两个槽位、掩码、分组过滤、切回 B9 与 HSS M"))

    ok = True
    stops = []
    for code in (*range(sat + 1), sat + 1, 254, 255):
        uc.mem_write(RAM_VAL116, bytes([code]))
        run(0x0800F064, stops=(end,))
        cmp = int.from_bytes(uc.mem_read(0x20000056, 2), "little")
        period = int.from_bytes(uc.mem_read(0x2000005A, 2), "little")
        ok &= period == 30
        if code <= 70:
            word = struct.unpack_from("<H", patched, _off(0x08032B78) + 2 * (70 - code))[0]
            ok &= (period << 10) | cmp == word
        if 70 <= code <= sat:
            stops.append(cmp)
        if code > sat:
            ok &= cmp == 102
    ok &= stops == sorted(stops, reverse=True)
    ok &= stops[::10] == [102, 83, 68, 55][:1 + (sat - 70) // 10]
    for fn, power in ((F_D2_FN, RAM_VAL116), (F_D3_FN, RAM_VAL117)):
        uc.mem_write(power, b"\xff")
        run(fn, stops=(end,))
        ok &= uc.mem_read(RAM_IDX7E, 1)[0] == 0
    out.append((ok, f"HSS M 保留 0..70，低档比较值 {stops[::10]}，非法索引保护"))
    return out


def _verify_power_uc(patched: bytes, opts: dict) -> list[tuple[bool, str]]:
    """§8-F Unicorn 8 条（行为不变/解锁/钳位/增强/alt/收包/F_I+K2 共存/HSS）。

    钳位相关断言（U3/U6/U7）按 `_sat(opts)` 取值：1/1024 → 0x64、仅 1/512 → 0x5A。
    纯查表断言（U1/U2/U5）与显示基址无关，恒用 0x64 索引基。
    """
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R7, UC_ARM_REG_R9,
    )
    out: list[tuple[bool, str]] = []
    idx_reg = UC_ARM_REG_R2          # G/F_J 收包码 / F_A 实参均经 r2/r0
    SB = UC_ARM_REG_R9               # F_J HSS 标志寄存器 sb
    sat = _sat(opts)
    tag = "0x%02X（1/1024）" % sat if sat == POWER_SAT_1024 else "0x%02X（1/512）" % sat

    # ---- U1 行为不变：val=0x50 → F_D2/F_D3 返回 39（R[20]≡table1[0]）
    try:
        uc, _t, run = _make_power_uc(patched)
        uc.mem_write(RAM_VAL116, b"\x50")
        uc.mem_write(RAM_VAL117, b"\x50")
        run(F_D2_FN, stops=(0x0800F0BC, 0x0800F0CA))
        d2 = uc.reg_read(UC_ARM_REG_R0)
        run(F_D3_FN, stops=(0x0800F0F4,))
        d3 = uc.reg_read(UC_ARM_REG_R0)
        ok = d2 == 39 and d3 == 39 and uc.mem_read(RAM_IDX7E, 1) == b"\x14"
        out.append((ok, "Unicorn 功率·行为不变：val=0x50 → F_D2=39、F_D3=39、索引 0x2000007E=0x14"
                    "（R[20]≡table1[0]，老档位逐字节不变）"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 功率·行为不变异常: %s" % e))

    # ---- U2 解锁命中厂家延伸区：val=0x5A → 32（R[10]，1/512）；val=0x64 → 28（R[0]，1/1024）
    try:
        ok, detail = True, []
        for val, want in ((0x5A, 32), (0x64, 28)):
            uc, _t, run = _make_power_uc(patched)
            uc.mem_write(RAM_VAL116, bytes([val]))
            uc.mem_write(RAM_VAL117, bytes([val]))
            run(F_D2_FN, stops=(0x0800F0BC, 0x0800F0CA))
            d2 = uc.reg_read(UC_ARM_REG_R0)
            run(F_D3_FN, stops=(0x0800F0F4,))
            d3 = uc.reg_read(UC_ARM_REG_R0)
            detail.append("val=0x%02X→%d/%d" % (val, d2, d3))
            ok = ok and d2 == want and d3 == want and uc.mem_read(RAM_IDX7E, 1) == bytes([0x64 - val])
        out.append((ok, "Unicorn 功率·解锁厂家延伸区：val=0x5A → F_D2/F_D3=32（R[10] 1/512）、"
                    "val=0x64 → 28（R[0] 1/1024）、索引=0x64−val [%s]" % ", ".join(detail)))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 功率·解锁异常: %s" % e))

    # ---- U3 F_A 减弱钳位：粗步 0x50→sat（+0xA 步进）、再按停在 sat；细步 0x55 连按封顶 sat
    try:
        ok, detail = True, []
        for gpio, init, want, label in ((0, 0x50, sat, "粗步"), (0, sat, sat, "粗步再按"),
                                        (8, 0x55, sat, "细步连按")):
            uc, _t, run = _make_power_uc(patched)
            uc.mem_write(RAM_VAL116, bytes([init]))
            uc.mem_write(RAM_CUR_PAGE_A, b"\x01")
            uc.mem_write(RAM_MODE34, b"\x01")
            uc.mem_write(RAM_WHEEL_ACT, b"\x00")
            uc.mem_write(RAM_SETTINGS + 3, b"\x00")     # 非 HSS
            for _ in range(20):                          # 连按至封顶
                v0 = uc.mem_read(RAM_VAL116, 1)[0]
                run(F_A_FN, gpio=gpio)
                v1 = uc.mem_read(RAM_VAL116, 1)[0]
                if v1 == v0:
                    break
            got = uc.mem_read(RAM_VAL116, 1)[0]
            detail.append("%s 0x%02X→0x%02X" % (label, init, got))
            ok = ok and got == want
        out.append((ok, "Unicorn 功率·F_A 减弱钳位（饱和值 %s）：%s（A1/A2/A3 三处新阈值生效，"
                    "HSS 路径未触碰）" % (tag, "、".join(detail))))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 功率·F_A 异常: %s" % e))

    # ---- U4 F_F 增强不变：val=0x5A 细步 → 0x59（#28 TTL 退出默认改 0x5A 不影响增量路径）
    try:
        uc, _t, run = _make_power_uc(patched)
        uc.mem_write(RAM_VAL116, b"\x5a")
        uc.mem_write(RAM_CUR_PAGE_A, b"\x01")
        uc.mem_write(RAM_MODE34, b"\x01")
        uc.mem_write(RAM_WHEEL_ACT, b"\x00")
        uc.mem_write(RAM_SETTINGS + 3, b"\x00")
        run(F_F_FN, gpio=8)
        got = uc.mem_read(RAM_VAL116, 1)[0]
        out.append((got == 0x59, "Unicorn 功率·F_F 增强不变：val=0x5A 细步 → 0x59（0.9，"
                    "增强方向无下限钳位，#28 仅改 TTL 退出默认值）"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 功率·F_F 异常: %s" % e))

    # ---- U5 settings[+1]==1 备用曲线：val=0x50 → alt[0].b=47；val=0x5A → bcc 回主表 R=32
    try:
        ok, detail = True, []
        for val, want in ((0x50, 47), (0x5A, 32)):
            uc, _t, run = _make_power_uc(patched)
            uc.mem_write(RAM_VAL116, bytes([val]))
            uc.mem_write(RAM_SETTINGS + 1, b"\x01")     # 备用曲线开关
            run(F_D2_FN, stops=(0x0800F0BC, 0x0800F0CA))
            got = uc.reg_read(UC_ARM_REG_R0)
            detail.append("val=0x%02X→%d" % (val, got))
            ok = ok and got == want
        out.append((ok, "Unicorn 功率·alt 曲线补偿（§8-E 14B 重写）：settings[+1]==1 时 "
                    "val=0x50 走 alt 旧语义=47（alt[0].b 厂家原值）；val=0x5A 新索引<0x14 "
                    "借位 bcc 回主表 R 弱端=32 [%s]" % ", ".join(detail)))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 功率·alt 曲线异常: %s" % e))

    # ---- U6 收包 apply（G/F_J 钳位块）：收 sat 放行、0x5A 在 sat=0x64 下也放行、0x32 下界保留
    #         注意：功率层全关时本站洞内 cmp 阈值回原版 0x50，故 0x5A/0x64 都被钳回 0x50。
    try:
        ok, detail = True, []
        # 每个块的合法停机点（钳位写入完成后、汇合/跳出大函数之前）
        block_stops = {
            0x08014C92: (0x08014A5C, 0x08014CA8),   # G[116]：keep 路径 / 饱和路径
            0x08014CB8: (0x08014CA8, 0x08014CD6),   # G[117]：TTL 路径 / strb 后（bl 刷新前）
            0x08016312: (0x08016322,),              # F_J[116]：sb 比较前
            0x0801633E: (0x0801634E,),              # F_J[117]：strb r5,[r0] 前
        }
        # 合法收码集合：原版下界 0x32 + 本次饱和值（0x64 时 0x5A 亦为合法子区间）
        if not _use_power(opts):
            codes = ((0x32, 0x32), (0x50, 0x50), (0x5A, 0x50), (0x64, 0x50))
        elif sat == POWER_SAT_1024:
            codes = ((0x5A, 0x5A), (0x64, 0x64), (0x32, 0x32))
        else:
            codes = ((0x5A, 0x5A), (0x64, 0x5A), (0x32, 0x32))
        for entry, ram, label in ((0x08014C92, RAM_VAL116, "G[116]"),
                                  (0x08014CB8, RAM_VAL117, "G[117]"),
                                  (0x08016312, RAM_VAL116, "F_J[116]"),
                                  (0x0801633E, RAM_VAL117, "F_J[117]")):
            for code, want in codes:
                uc, _t, run = _make_power_uc(patched)
                regs = [(idx_reg, code)]
                if label == "G[116]":
                    regs.append((UC_ARM_REG_R7, 0))
                elif label == "F_J[116]":
                    regs.append((SB, 0))
                run(entry, regs=regs, stops=block_stops[entry])
                got = uc.mem_read(ram, 1)[0]
                detail.append("%s 0x%02X→0x%02X" % (label, code, got))
                ok = ok and got == want
        out.append((ok, "Unicorn 功率·收包 apply 四钳位块（G/F_J × [116]/[117]）（饱和值 %s）：收码逐值放行、"
                    "0x32 原样%s [%s]" % (tag,
                                          "、0x5A 与 0x64 均为合法功率码" if sat == POWER_SAT_1024
                                          else ("、0x64 被钳回 0x5A" if _use_power(opts)
                                                else "、功率层全关时 0x5A/0x64 均钳回原版 0x50"),
                                          ", ".join(detail))))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 功率·收包 apply 异常: %s" % e))

    # ---- U7 F_I apply + K2 共存：完整 boot 解包（0x08015BC0）内 settings[+4]/[+6] 落位，
    #         同时 K2 尾钩恢复三态——两套改动同函数共存互不干扰
    try:
        ok, detail = True, []
        # 场景按 sat 生成：F_I 的 [116] 钳位上限 = sat；[117] 白名单只放行 0x32 / 0x5A / sat，
        # 其余落默认值 sat（B19 编码默认值 = sat，A4 亦为 sat）。
        cases = [
            (0x5A, sat, min(0x5A, sat), sat),        # [116] cap=0x5A；[117] sat 合法
            (sat, 0x50, sat, 0x50),                  # 双合法
            (0x50, 0x5A, 0x50, 0x5A),                # [117] 0x5A 经 W-A 放行（1/512 断电恢复）
            (0x50, 0x3F, 0x50, sat),                 # 白名单外 → 默认 sat
            (0x50, 0x13, 0x50, sat),                 # <0x14 下溢 → 默认 sat
        ]
        if not _use_power(opts):
            # 功率层全关：W-A 洞不在镜像里，F_I 走原版白名单 + A4 原版钳 0x50
            cases = [(0x5A, 0x50, 0x50, 0x50), (0x50, 0x5A, 0x50, 0x50),
                     (0x50, 0x3F, 0x50, 0x50), (0x50, 0x13, 0x50, 0x50)]
        for b4, b6, want116, want117 in cases:
            uc, _t, _c, _sw, preset, boot_unpack, _cf = _make_boot_uc(patched)
            preset(100, 2)                                # 影子块 +0x1D=2（K2 共存前提）
            pbase = 0x08008000 + 100 * 32
            uc.mem_write(pbase + 4, bytes([b4]))          # shadow+4 = settings[+4]
            uc.mem_write(pbase + 6, bytes([b6]))          # shadow+6 = settings[+6]
            boot_unpack()
            v116 = uc.mem_read(RAM_VAL116, 1)[0]
            v117 = uc.mem_read(RAM_VAL117, 1)[0]
            state = uc.mem_read(STATE_BYTE, 1)[0]
            detail.append("+4=0x%02X/+6=0x%02X→116=0x%02X,117=0x%02X" % (b4, b6, v116, v117))
            want_state = 2 if opts["key_menu14"] else 0
            ok = ok and v116 == want116 and v117 == want117 and state == want_state
        out.append((ok, "Unicorn 功率·F_I apply 与 K2 持久化共存（完整 boot 解包 0x08015BC0，饱和值 %s）："
                    "settings[+4] 经 A4/A5 钳 ≤0x%02X；settings[+6] 经 W-A 算术判据放行 0x5A/0x%02X"
                    "（0x14+10k，1/512 断电恢复不再被默认回写）、白名单外/下溢落默认 0x%02X；"
                    "且 0x200005A0==2（K2 恢复不受 F_I 改动影响）[%s]"
                    % (tag, sat, sat, sat, ", ".join(detail))))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 功率·F_I/K2 共存异常: %s" % e))

    # ---- U8 HSS G
    try:
        uc, _t, run = _make_power_uc(patched)
        run(0x08014C92, regs=[(idx_reg, 0x50), (UC_ARM_REG_R7, 1)],
            stops=(0x08014A5C, 0x08014CA8))
        got = uc.mem_read(RAM_VAL116, 1)[0]
        out.append((got == 0x50, "Unicorn HSS G 组接收 1/256"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 功率·HSS 异常: %s" % e))
    return out


# ---- 显示链路（11 号文档 §10 勘误）：主屏功率/持续时间标签 Unicorn 行为级断言 ----

_DSP_FN = 0x08013918         # 主屏功率/持续时间 label 更新（唯一入口，r1=功率码）
_DSP_G_BL = 0x08013958       # 显示内 bl 浮点链首指令（denom = int((1e6//d)*0.8) 整数等价，钳 220）
_LV_FMT_FN = 0x08026BAA      # lv_label_set_text_fmt(label, fmt, ...)
_LV_TEXT_FN = 0x08026B3C     # lv_label_set_text(label, text)
_DSP_GROUP_CUT = 0x08013B2A  # 功率显示块下界（十进制/分数两路径在此汇入分组标签段，截断不计）
_RAM_DENOM_ORIG = (b"256\x00128\x0064\x00\x0032\x00\x0016\x00\x00"
                   + b"8\x00\x00\x004\x00\x00\x00"
                   + b"2\x00\x00\x001\x00\x00\x00")     # 原版 RAM 分母表 .data 内容（0x2000017C，char[9][4]=36 B）


def _display_labels(image: bytes, val: int, mode: int, vtype: int = 0, od11: int = 0,
                    font_cap: list | None = None, font_cache0: int = 0,
                    num_text_cap: list | None = None,
                    num_font_cap: list | None = None) -> list[str]:
    """Unicorn 行为级跑主屏显示函数，返回**实际渲染到 label 的文本**列表（按调用顺序）。

    显示函数内全部 bl（LVGL 样式/隐藏辅助 + 浮点链）在停机点跳过——函数级全链路模拟：
    除浮点 denom（整数等价替换，floor((1e6//d)*4/5)==int((1e6//d)*0.8) 恒成立）外，
    所有格式化实参与 fmt 串均为真机执行路径的原值；文本 = 读自仿真内存的 fmt % 实参，
    即 lv_label_set_text_fmt 内部 vsnprintf 的输出内容。捕获范围 = 功率显示块全部
    set_text/set_text_fmt 站点（t0.1 / 十进制大字 / "0.%d" 子标签 / "%s" 分母大字），
    至 0x08013B2A 分组段截断（停机钩子与截断判断引用同一常量 _DSP_GROUP_CUT，结构性
    保证不会漏钩流入分组段——分组段的样式辅助函数会以句柄 0 解引用，历史上曾因
    「截断判断在而钩子未注册」的中间态产生 READ_UNMAPPED 假 FAIL）。RAM 0x2000017C
    预填原版 .data 分母表（负对照原版镜像需要；补丁版经 B16 不再读 RAM 表——若重定向
    失效会被逐值断言捕获）。

    **分子专用捕获（第六轮）**：od11_disp 洞内会 set_text 分子 "1.1"，那不是"功率渲染项"
    （沿用 round-2 的过滤思路：功率渲染项 = t0.1/子标签/分母大字），故按 r0==[r4+0x90]
    分流进 num_text_cap（文本）与 num_font_cap（ATTR774 字库），不计入返回值——否则
    分数字屏 3 项不变量会被打破。同理 ATTR774 按句柄分流：font_cap=分母(+0x94)、
    num_font_cap=分子(+0x90)。

    **返回结构不变量（确定性保证）**：被门禁拦截（val>放行上限）→ 返回 []；
    十进制路径（vtype==0）→ 恰 2 项 [t0.1, 十进制大字]；分数字屏（vtype≠0）→
    恰 3 项 [t0.1, 子标签(""), 分母大字]。任何越界访存立即抛 RuntimeError
    （带访问类型与地址），绝不静默返回短列表。
    """
    import re as _re
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    from unicorn import (Uc, UcError, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB,
                         UC_HOOK_MEM_READ_UNMAPPED, UC_HOOK_MEM_WRITE_UNMAPPED,
                         UC_HOOK_MEM_FETCH_UNMAPPED)
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4,
        UC_ARM_REG_SP, UC_ARM_REG_LR,
    )
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    sites = {}
    for i in md.disasm(image[_off(_DSP_FN):_off(0x08013D50)], _DSP_FN):
        if i.mnemonic == "bl":
            m = _re.match(r"#(0x[0-9a-f]+)", i.op_str)
            if m:
                sites[i.address] = int(m.group(1), 16)
    # 尾部各洞内 bl 也注册为停机点（od11_disp/od11_num_restore 的分子改字/复位，
    # od11_denom_font 的分母字体切换）；不注册会让仿真直接执行 LVGL 真体而崩溃。
    for _key in ("od11_disp", "od11_num_restore", "od11_denom_font"):
        try:
            dv, dblob = _TAIL["od11"][_key]
            for i in md.disasm(dblob, dv):
                if i.mnemonic == "bl":
                    m = _re.match(r"#(0x[0-9a-f]+)", i.op_str)
                    if m:
                        sites[i.address] = int(m.group(1), 16)
        except Exception:  # noqa: BLE001
            pass
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x08000000, 0x100000)
    uc.mem_write(0x08000000, b"\xff" * 0x100000)
    uc.mem_write(BASE, image)
    uc.mem_map(0x20000000, 0x100000)
    uc.mem_map(0x40020000, 0x1000)
    uc.mem_write(RAM_MODE34, bytes([mode & 3]))
    uc.mem_write(0x20000090, bytes([mode]))
    uc.mem_write(RAM_SETTINGS + 6, bytes([vtype]))
    uc.mem_write(OD11_FLAG, bytes([od11]))           # OD11 运行字节（P8 显示钩子读取）
    uc.mem_write(DENOM_FONT_CACHE, bytes([font_cache0]))  # W-D 分母字体态缓存预置
    uc.mem_write(RAM_DENOM_TBL, _RAM_DENOM_ORIG)     # 原版 .data 分母表（负对照/等价对照用）
    trap = 0x200FFF00
    uc.mem_write(trap, b"\xfe\xe7")
    stop = {"a": None}

    def onstop(u, a, _s, _d):
        stop["a"] = a
        u.emu_stop()

    def onfault(u, access, address, size, value, _d):
        # 任何越界访存：记录并停机（本 unicorn 版本钩子内抛异常会被转成裸 UcError，
        # 因此记录现场，由 emu_start 外层转译为带定位的 RuntimeError）
        stop["fault"] = (access, address, size)
        u.emu_stop()

    uc.hook_add(UC_HOOK_MEM_READ_UNMAPPED | UC_HOOK_MEM_WRITE_UNMAPPED
                | UC_HOOK_MEM_FETCH_UNMAPPED, onfault)
    stop_addrs = list(sites) + [_DSP_G_BL, _DSP_GROUP_CUT]
    assert _DSP_GROUP_CUT in stop_addrs and _DSP_G_BL in stop_addrs, \
        "显示函数截断/浮点链停机点必须在钩子集合内（防中间态漏钩）"
    for a in stop_addrs:
        uc.hook_add(UC_HOOK_CODE, onstop, begin=a, end=a)
    uc.reg_write(UC_ARM_REG_SP, _POWER_SP)
    uc.reg_write(UC_ARM_REG_LR, trap | 1)
    uc.reg_write(UC_ARM_REG_R0, 0x20001000)      # 主屏控件结构（句柄为占位假值，见下）
    # 预置分母/加号/分子 label 假句柄（全零结构无法区分 ATTR774/SET_TEXT 的落点；LVGL 调用
    # 全部打桩，句柄只是死值）——font_cap 按 r0==[r4+0x94]、num_font_cap 按 r0==[r4+0x90]
    uc.mem_write(0x20001000 + 0x90, struct.pack("<I", 0x3333))
    uc.mem_write(0x20001000 + 0x94, struct.pack("<I", 0x1111))
    uc.mem_write(0x20001000 + 0xA0, struct.pack("<I", 0x2222))
    uc.reg_write(UC_ARM_REG_R1, val)
    cap: list[str] = []
    cur = _DSP_FN
    for _ in range(200):
        stop["a"] = None
        try:
            uc.emu_start(cur | 1, trap, count=_POWER_COUNT)
        except UcError as e:
            if stop["fault"] is not None:
                kind, addr, size = stop["fault"]
                raise RuntimeError("显示函数仿真越界访存: access=%d addr=0x%08X size=%d "
                                   "(val=0x%02X mode=%d vtype=%d)"
                                   % (kind, addr, size, val, mode, vtype)) from e
            raise
        a = stop["a"]
        if a is None:
            break
        if a == _DSP_GROUP_CUT:
            break
        if a == _DSP_G_BL:
            d = uc.reg_read(UC_ARM_REG_R0)       # udiv 结果 = 1e6//d（r5 未破坏）
            uc.reg_write(UC_ARM_REG_R0, max(220, (d * 4) // 5))
            cur = 0x0801396C
        elif a in sites:
            tgt = sites[a]

            def _cstr(addr, n):
                # C 字符串安全读取：越界指针（表基址漂移/未重定向等）立即带定位失败
                try:
                    return bytes(uc.mem_read(addr, n)).split(b"\x00")[0].decode()
                except UcError as e:
                    raise RuntimeError("显示函数渲染读取越界指针: 0x%08X 站点 0x%08X tgt=0x%08X "
                                       "(val=0x%02X mode=%d vtype=%d)"
                                       % (addr, a, tgt, val, mode, vtype)) from e

            if tgt == _LV_FMT_FN:
                fmt = _cstr(uc.reg_read(UC_ARM_REG_R1), 24)
                if "%s" in fmt:
                    cap.append(_cstr(uc.reg_read(UC_ARM_REG_R2), 16))   # "%s" 实参 = 分母表槽指针
                else:
                    nargs = fmt.count("%")
                    args = (uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))[:nargs]
                    cap.append(fmt % args)
            elif tgt == _LV_TEXT_FN:
                # 15 号第二轮：od11_disp 洞内的 set_text 有两个落点 —— 分子（第六轮 "1.1"，
                # 按 round-2 约定不计入功率渲染项，分流进 num_text_cap）与子标签空串
                #（0x08013D44，与 od11=0 原版置空语义逐字一致 → 正常计入 cap）
                r4v = uc.reg_read(UC_ARM_REG_R4)
                r0v = uc.reg_read(UC_ARM_REG_R0)
                num = struct.unpack("<I", uc.mem_read(r4v + 0x90, 4))[0]
                if r0v == num and num_text_cap is not None:
                    num_text_cap.append(_cstr(uc.reg_read(UC_ARM_REG_R1), 16))
                else:
                    cap.append(_cstr(uc.reg_read(UC_ARM_REG_R1), 16))
            elif tgt == LVG_ATTR774 and (font_cap is not None or num_font_cap is not None):
                # 字体切换捕获：font_cap = 分母（r0==[r4+0x94]，W-D 洞）；
                # num_font_cap = 分子（r0==[r4+0x90]，od11_disp 洞，第六轮 0x0804C990）
                r4v = uc.reg_read(UC_ARM_REG_R4)
                denom = struct.unpack("<I", uc.mem_read(r4v + 0x94, 4))[0]
                num = struct.unpack("<I", uc.mem_read(r4v + 0x90, 4))[0]
                r0v = uc.reg_read(UC_ARM_REG_R0)
                if r0v == denom:
                    if font_cap is not None:
                        font_cap.append(uc.reg_read(UC_ARM_REG_R1))
                elif r0v == num:
                    if num_font_cap is not None:
                        num_font_cap.append(uc.reg_read(UC_ARM_REG_R1))
            cur = a + 4
        else:
            raise RuntimeError("显示函数仿真停在未知地址 0x%08X（不在站点/截断/浮点链集合）" % a)
    if cap:
        # 返回结构不变量：十进制路径恰 2 项、分数字屏恰 3 项——长度漂移在此显式失败
        want_n = 2 if vtype == 0 else 3
        if len(cap) != want_n:
            raise RuntimeError("显示函数渲染项数 %d != 路径不变量 %d (vtype=%d): %s"
                               % (len(cap), want_n, vtype, cap))
    return cap


def _verify_display_uc(patched: bytes, opts: dict | None = None) -> list[tuple[bool, str]]:
    """§10 勘误行为级断言：收包/旋轮全链路 → 真显示函数 → **渲染文本**（非字节/索引）。

    D1/D3 含真实钳位链路，期望值按 `_use_power(opts)` 分支：
    - 至少一档超低功率开（sat=0x64 或 0x5A）→ 收 0x5A / 旋到 0x5A 均落 0x5A，渲染 "1.0"；
    - 两档全关（钳位回原版 0x50）→ 同链路被钳回 0x50，渲染 "2.0"（此时显示层仍装，
      只为 overdrive_11 的 val=0 与分数字屏服务）。
    D2/D4/D5/D6/D7 是纯渲染/纯查表断言，与 sat 无关。
    """
    opts = opts or {}
    use_pwr = _use_power(opts)
    from unicorn.arm_const import UC_ARM_REG_R2
    out: list[tuple[bool, str]] = []

    # D1 无线收包全链路：真 G[117] 收包块收 0x5A → [117]=0x5A → 真显示函数（mode&3==2, Type=0）
    #    → 渲染文本 "t0.1 1/25000" + "1.0"（1/512 语义；修复前偏移版渲染 "3.0"=1/128）
    #    功率层全关时收包钳位仍是原版 0x50 → 落 0x50、渲染 "2.0"（显示层只由 1.1/1 驱动）
    d1_want = 0x5A if use_pwr else 0x50
    d1_text = ["t0.1 1/25000", "1.0"] if use_pwr else ["t0.1 1/20512", "2.0"]
    try:
        uc, _t, run = _make_power_uc(patched)
        run(0x08014CB8, regs=[(UC_ARM_REG_R2, 0x5A)], stops=(0x08014CD6,))   # G[117] 收包钳位块
        v117 = uc.mem_read(RAM_VAL117, 1)[0]
        texts = _display_labels(patched, v117, 2)
        ok = v117 == d1_want and texts == d1_text
        out.append((ok, "Unicorn 显示·无线收包全链路（真 G[117] 收包块 → 真显示函数 → 渲染文本）："
                    "收 0x5A → [117]=0x%02X → Type=0 主屏渲染 %s（%s；"
                    "修复前偏移版同场景渲染 '3.0'=1/128）%s"
                    % (d1_want, texts,
                       "1/512 ↔ 显示 1.0，R[10]=32 厂家标定" if use_pwr
                       else "功率层全关，钳位回原版 0x50=1/256",
                       "" if ok else "，实际 %s" % texts)))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 显示·无线收包全链路异常: %s" % e))

    # D2 对照场景：同链路收 0x50（1/256 ↔ 显示 2.0）渲染不变
    try:
        uc, _t, run = _make_power_uc(patched)
        run(0x08014CB8, regs=[(UC_ARM_REG_R2, 0x50)], stops=(0x08014CD6,))
        v117 = uc.mem_read(RAM_VAL117, 1)[0]
        texts = _display_labels(patched, v117, 2)
        ok = v117 == 0x50 and texts == ["t0.1 1/20512", "2.0"]
        out.append((ok, "Unicorn 显示·对照场景（同无线链路收 0x50=1/256）：渲染 %s"
                    "（与原版出厂行为逐值一致，老档位显示不变）%s"
                    % (texts, "" if ok else "，实际 %s" % texts)))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 显示·对照场景异常: %s" % e))

    # D3 本地旋轮链路：真 F_A 减弱调节 0x50 →（粗步 +0xA）0x5A → 渲染 "1.0"；真 F_F 增强调节
    #    0x5A → 0x59 → 渲染 "1.1"；老档位显示回归 val=0x32 → "5.0"（与原版逐值一致）
    #    功率层全关时 F_A 钳回原版 0x50，同一场景原地不动。
    #    注意粗步是 +0xA 增量：sat=0x64 时 0x50→0x5A（未到顶），sat=0x5A 时同样 0x50→0x5A（正好到顶）。
    fa_want = 0x5A if use_pwr else 0x50
    fa_text = "1.0" if use_pwr else "2.0"
    try:
        ok, detail = True, []
        for fn, gpio, init, want_val, want_text in ((F_A_FN, 0, 0x50, fa_want, fa_text),
                                                    (F_F_FN, 8, 0x5A, 0x59, "1.1")):
            uc, _t, run = _make_power_uc(patched)
            uc.mem_write(RAM_VAL116, bytes([init]))
            uc.mem_write(RAM_CUR_PAGE_A, b"\x01")
            uc.mem_write(RAM_MODE34, b"\x01")
            uc.mem_write(RAM_WHEEL_ACT, b"\x00")
            uc.mem_write(RAM_SETTINGS + 3, b"\x00")     # 非 HSS
            run(fn, gpio=gpio)                          # 单次旋轮步进（一档）
            got = uc.mem_read(RAM_VAL116, 1)[0]
            texts = _display_labels(patched, got, 1)
            hit = got == want_val and texts[-1] == want_text
            detail.append("%s 0x%02X→0x%02X→%r" % ("F_A" if fn == F_A_FN else "F_F", init, got, texts[-1]))
            ok = ok and hit
        texts32 = _display_labels(patched, 0x32, 1)
        ok = ok and texts32 == ["t0.1 1/8695", "5.0"]
        detail.append("0x32→%r" % texts32[-1])
        out.append((ok, "Unicorn 显示·本地旋轮链路（真 F_A/F_F 调节 → 真显示函数 → 渲染文本）：%s"
                    "（%s；F_F 增强一档 '1.1'（1/512→1.1，增强方向语义正确）；"
                    "0x32 显示 '5.0' 与原版逐值一致）%s"
                    % ("、".join(detail),
                       "F_A 旋到 1/512 显示 '1.0'" if use_pwr else "功率层全关，F_A 钳回原版 0x50 显示 '2.0'",
                       "" if ok else "（期望 %s/1.1/5.0）" % fa_text)))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 显示·本地旋轮链路异常: %s" % e))

    # D4 Type≠0 分数字屏（settings[+6]≠0，"1/" 前缀 + 分母大字 + "0.%d" 子标签）：
    #    val=0x59 → "0.1"；r5%10==0 整档边界（val=0x5A、与原版 val=0x50 同构）→ 原版语义为
    #    **置空子标签**（0x08013A92 adr→0x08013D44 空串，"TTL" 静态串 0x08013D48 属其它站点）；
    #    r5%10 与旧 0x50 基址逐档一致（+0x14≡0 mod 10）；分母大字（"%s" 站点）含 §11 修复：
    #    0x5A→"512"、0x50→"256"（老档位与原版 RAM 表逐槽同文本）
    try:
        t_5a = _display_labels(patched, 0x5A, 1, vtype=1)
        t_59 = _display_labels(patched, 0x59, 1, vtype=1)
        t_50 = _display_labels(patched, 0x50, 1, vtype=1)
        ok = t_5a == ["t0.1 1/25000", "", "512"] and t_59 == ["t0.1 1/24242", "0.1", "512"] \
            and t_50 == ["t0.1 1/20512", "", "256"]
        out.append((ok, "Unicorn 显示·Type≠0 分数字屏（'0.%%d' 子标签 + '%%s' 分母大字）：val=0x5A 渲染 %s、"
                    "val=0x59 渲染 %s、对照 val=0x50 渲染 %s（整档边界（r5%%10==0）置空子标签为原版出厂语义——0x5A 与 0x50 同构；"
                    "0.1 步进位与 0x50 旧基址逐档一致；分母 '512'/'256' 为 §11 B16 重定向表逐槽同文本）%s"
                    % (t_5a, t_59, t_50, "" if ok else "（期望 25000/''/'512'、24242/'0.1'/'512'、20512/''/'256'）")))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 显示·Type≠0 分数字屏异常: %s" % e))

    # D7 全站点·无线分数字屏渲染文本断言（§11 真机勘误二）：每个档位 × 全部功率 label
    #    文本（t0.1 + 子标签 + 分母大字）断言，含「1/」前缀静态 label 不动点：
    #    A) val=0（1/1）→ 分母 "1" 完整渲染（修复前越界读 0x200001A0 → "1/" 空白）；
    #       val=0x5A（1/512）→ "512"（修复前 B15 索引 +2 → "128"）；val=0x50/0 → 与原版逐值一致；
    #    B) 负对照：原版镜像 val=0x5A 被门禁拦截不渲染任何 label；val=0x50/0 渲染与补丁版逐值一致；
    #    C) 老档位 0x00..0x50 全档（分数字屏 vtype=0x50）补丁版 vs 原版渲染文本逐值一致；
    #    D) 解锁段 0x51..0x59 按原版公式延伸：分母恒 "512"（2^ceil(val/10)），子标签
    #       (100−val)%10，t0.1=R[0x64−val] 公式值；
    #    E) 静态不动点：主屏构建函数字串池 "1"/"/"（"1/" 前缀静态 label）与默认分母 "256"
    #       原样（显示函数从不 set_text 前缀/分子，仅十进制路径成组隐藏）。
    try:
        with open(_image_path(), "rb") as f:
            orig = f.read()

        def t01_want(img, val):
            d = struct.unpack("<H", img[_off(R_TABLE_VA) + 2 * (0x64 - val):
                                       _off(R_TABLE_VA) + 2 * (0x64 - val) + 2])[0]
            return max(220, (1000000 // d) * 4 // 5)

        t0_p = _display_labels(patched, 0x00, 1, vtype=0x50)
        t50_p = _display_labels(patched, 0x50, 1, vtype=0x50)
        t5a_p = _display_labels(patched, 0x5A, 1, vtype=0x50)
        t59_p = _display_labels(patched, 0x59, 1, vtype=0x50)
        t0_o = _display_labels(orig, 0x00, 1, vtype=0x50)
        t50_o = _display_labels(orig, 0x50, 1, vtype=0x50)
        t5a_o = _display_labels(orig, 0x5A, 1, vtype=0x50)
        ok = (t0_p == ["t0.1 1/220", "", "1"] and t0_p == t0_o
              and t50_p == ["t0.1 1/20512", "", "256"] and t50_p == t50_o
              and t5a_p == ["t0.1 1/25000", "", "512"] and t5a_o == []
              and t59_p == ["t0.1 1/24242", "0.1", "512"])
        det = "val=0:%s(原版%s) val=0x50:%s(原版%s) val=0x5A:%s(原版%s) val=0x59:%s" \
            % (t0_p, t0_o, t50_p, t50_o, t5a_p, t5a_o, t59_p)
        bad = ["0x%02X" % v for v in range(0x00, 0x51)
               if _display_labels(patched, v, 1, vtype=0x50) != _display_labels(orig, v, 1, vtype=0x50)]
        bad_u = []
        for v in range(0x51, 0x65):          # 解锁段 0x51..0x64（1/1024 增量：0x5B..0x64 → "1024"）
            n = 100 - v
            want = ["t0.1 1/%d" % t01_want(patched, v),
                    "" if n % 10 == 0 else "0.%d" % (n % 10),
                    "1024" if v >= 0x5B else "512"]
            got = _display_labels(patched, v, 1, vtype=0x50)
            if got != want:
                bad_u.append("0x%02X→%s(期望%s)" % (v, got, want))
        pre = patched[_off(0x0802EC30):_off(0x0802EC50)]
        pre_o = orig[_off(0x0802EC30):_off(0x0802EC50)]
        ok_pre = pre == pre_o and pre[8:12] == b"/\x00\x00\x00" \
            and pre[16:20] == b"1\x00\x00\x00" and pre[24:28] == b"256\x00"
        ok = ok and not bad and not bad_u and ok_pre
        out.append((ok,
                    "Unicorn 显示·全站点分数字屏（§11：t0.1+子标签+分母大字+「1/」前缀不动点）：%s；"
                    "老档位 0x00..0x50 全档渲染==原版%s；解锁段 0x51..0x64 公式延伸（分母 512/1024 = "
                    "2^ceil(val/10)，0x5B..0x64 显示 1024 与 X3 系格式约定一致）%s；"
                    "前缀静态串 '/' '1' '256' 原样%s"
                    % (det, "" if not bad else "，异常: " + ", ".join(bad[:8]),
                       "" if not bad_u else "，异常: " + ", ".join(bad_u[:8]),
                       "" if ok_pre else "，前缀串被改动")))
    except FileNotFoundError:
        out.append((True, "Unicorn 显示·全站点分数字屏跳过：本地无原版固件"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 显示·全站点分数字屏异常: %s" % e))

    # D5 输出链能量单调性（行为级）：真 F_D2/F_D3 查表 → 真下游能量函数 0x08015FEC
    #    out=min(d×(495/V)²,5500)（纯整数实现，逐指令仿真）。val 降序扫描，输出必须严格递增
    #    （即 val 越大能量越小）；重点：val=0x5A(1/512) 输出 < val=0x50(1/256) 输出。
    #    V 为真机运行时母线电压实测量（0x2000008E），任意合法 V 下 out∝d（未触及 5500 cap），
    #    单调性对任意 V 成立；表中 V=400 为示例工作点。
    try:
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1
        vals = (0x64, 0x5A, 0x50, 0x32, 0x00)
        tier = {0x64: "1/1024", 0x5A: "1/512", 0x50: "1/256", 0x32: "1/32", 0x00: "10.0"}
        d2s, d3s, es = [], [], []
        uc, _t, run = _make_power_uc(patched)
        uc.mem_write(RAM_SETTINGS + 1, b"\x00")      # 主曲线
        uc.mem_write(RAM_MODE34, b"\x00")            # 非 HSS（0x08015FEC 模式门）
        for val in vals:
            uc.mem_write(RAM_VAL116, bytes([val]))
            uc.mem_write(RAM_VAL117, bytes([val]))
            run(F_D2_FN, stops=(0x0800F0BC, 0x0800F0CA))
            d2 = uc.reg_read(UC_ARM_REG_R0)
            run(F_D3_FN, stops=(0x0800F0F4,))
            d3 = uc.reg_read(UC_ARM_REG_R0)
            run(0x08015FEC, regs=[(UC_ARM_REG_R0, d2), (UC_ARM_REG_R1, 400), (UC_ARM_REG_R2, 495)])
            es.append(uc.reg_read(UC_ARM_REG_R0))
            d2s.append(d2)
            d3s.append(d3)
        mono = (all(a < b for a, b in zip(d2s, d2s[1:]))
                and all(a < b for a, b in zip(d3s, d3s[1:]))
                and all(a < b for a, b in zip(es, es[1:])))
        ok = mono and d2s[1] < d2s[2] and d3s[1] < d3s[2] and es[1] < es[2]
        tbl = "、".join("0x%02X(%s):d=%d/%d,E=%d" % (v, tier[v], d2, d3, e)
                        for v, d2, d3, e in zip(vals, d2s, d3s, es))
        out.append((ok, "Unicorn 输出链·能量单调性（F_D2/F_D3 查表 + 真 0x08015FEC 能量函数，"
                    "V=400 示例工作点，含 1/1024 增量端点）：%s——val 降序时输出控制值/能量目标严格递增，"
                    "1/1024(d=28,E=42) < 1/512(d=32,E=49) < 1/256(d=39,E=59)：厂家 R 表标定的真实能量差，"
                    "非显示重映射%s"
                    % (tbl, "" if ok else "（违反单调）")))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 输出链·能量单调性异常: %s" % e))

    # D6 t0.1 全档回归：A) 解锁段 0x50..0x5A（B14 门禁放行上限）渲染值 == R 表公式值
    #    max(220, int((1e6//d)*0.8)), d=R[0x64−val]；十进制档 == 100−val；
    #    B) 0x5B..0x63 被 B14 门禁拦截 → 不渲染（无越界读，优雅返回）；
    #    C) 老档位 0x00..0x50 补丁版 vs 原版镜像同场景渲染逐值一致（81 档）。
    try:
        import struct as _struct
        with open(_image_path(), "rb") as f:
            orig = f.read()

        def t01_formula(img, table_va, idx):
            d = _struct.unpack("<H", img[_off(table_va) + 2 * idx: _off(table_va) + 2 * idx + 2])[0]
            return max(220, (1000000 // d) * 4 // 5)

        bad, n_a, n_c = [], 0, 0
        for val in range(0x50, 0x65):                     # 区间 A：解锁段（0x50..0x64，1/1024 放行）
            texts = _display_labels(patched, val, 1)
            want = t01_formula(patched, R_TABLE_VA, 0x64 - val)
            n = 100 - val
            if texts != ["t0.1 1/%d" % want, "%d.%d" % (n // 10, n % 10)]:
                bad.append("0x%02X→%s" % (val, texts))
            n_a += 1
        for val in range(0x65, 0x68):                     # 区间 B：门禁拦截
            if _display_labels(patched, val, 1):
                bad.append("0x%02X 门禁未拦截" % val)
        for val in range(0x00, 0x51):                     # 区间 C：老档位 vs 原版
            if _display_labels(patched, val, 1) != _display_labels(orig, val, 1):
                bad.append("0x%02X 与原版不一致" % val)
            n_c += 1
        out.append((not bad,
                    "Unicorn 显示·t0.1 全档回归（%d+%d+%d=105 档）：A) 解锁段 0x50..0x64 渲染值与 R 表公式"
                    "逐值一致（0x50→1/20512 … 0x5A→1/25000 … 0x64→1/28571，端点厂家标定，1/1024 增量）；"
                    "B) 0x65..0x67 被 B14 门禁拦截不渲染（与钳位 0x64 一致，无越界读）；C) 老档位 0x00..0x50 "
                    "补丁版 vs 原版镜像同场景渲染逐值一致（t0.1+十进制档，R[20..100]≡table1 行为级再证）%s"
                    % (n_a, 3, n_c,
                       "" if not bad else "，异常: " + ", ".join(bad[:8]))))
    except FileNotFoundError:
        out.append((True, "Unicorn 显示·t0.1 全档回归跳过：本地无原版固件"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 显示·t0.1 全档回归异常: %s" % e))
    return out


# ---- 1.1/1 满放档 OD11（14 号文档 §7）：能量核心 / 阶梯 / RF 四站 / 显示 / 持久化 ----

_RF_CASES = (
    # (站点入口, 变量 RAM, HSS 标志寄存器, 复刻路径停机点集)
    (0x08014C92, RAM_VAL116, "r7", (0x08014A5C, 0x08014CA8, 0x08014A60)),
    (0x08014CB8, RAM_VAL117, "r7", (0x08014CD2, 0x08014CD6, 0x08014A60)),
    (0x08016312, RAM_VAL116, "sb", (0x080160D4, 0x080160E0)),
    (0x0801633E, RAM_VAL117, "sb", (0x0801634E, 0x08016366)),
)


def _verify_od11_uc(patched: bytes, opts: dict | None = None) -> list[tuple[bool, str]]:
    """14 号文档 §7 Unicorn 断言 6..11：能量回归/OD11 缩放/调节阶梯/RF 四站/显示/持久化。

    `opts` 用于取 sat：RF 四站洞内复刻的 `cmp r2,#<sat>` / `strb` 落值随 1/512 档变为 0x5A，
    断言按该值生成（1/1024 时与原断言逐值等价）。
    """
    opts = opts or {}
    sat = _sat(opts)
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R7, UC_ARM_REG_R9,
    )
    out: list[tuple[bool, str]] = []
    SB = UC_ARM_REG_R9

    def energy(d, v, od11=0, hss_mode=0):
        uc, _t, run = _make_power_uc(patched)
        uc.mem_write(RAM_MODE34, bytes([hss_mode & 3]))
        uc.mem_write(RAM_SETTINGS + 1, b"\x00")       # 主曲线（settings[+1]!=1）
        uc.mem_write(OD11_FLAG, bytes([od11]))
        run(0x08015FEC, regs=[(UC_ARM_REG_R0, d), (UC_ARM_REG_R1, v), (UC_ARM_REG_R2, 495)])
        return uc.reg_read(UC_ARM_REG_R0)

    # ---- O1 能量原版回归（非 OD11 逐值一致）+ HSS 整体排除
    try:
        cases = [(4500, 495, 4500), (4500, 400, 5500), (39, 495, 39), (39, 400, 59)]
        ok, detail = True, []
        for d, v, want in cases:
            got = energy(d, v)
            detail.append("d=%d,V=%d→%d" % (d, v, got))
            ok = ok and got == want
        hss_cases = [(4500, 495, 4500), (4500, 400, 5500), (39, 400, 59)]
        for d, v, want in hss_cases:                  # OD11=1 但 mode&3==1 → 原样
            got = energy(d, v, od11=1, hss_mode=1)
            detail.append("HSS d=%d,V=%d→%d" % (d, v, got))
            ok = ok and got == want
        out.append((ok, "Unicorn OD11·能量原版回归（0x08015FEC 真执行）：4500/495→4500、"
                    "4500/400→5500（电压补偿钳位）、39→39、39/400→59；HSS（mode&3==1）即使 "
                    "OD11=1 也逐值一致（整体排除，双保险）[%s]" % ", ".join(detail)))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn OD11·能量回归异常: %s" % e))

    # ---- O2 OD11 缩放：d×8/5 + cap 9000 + val=0（1/1024）OD11 能量数值差
    try:
        ok, detail = True, []
        for d, v, want in ((4500, 495, 7200), (4500, 400, 9000), (39, 495, 62)):
            got = energy(d, v, od11=1)
            detail.append("d=%d,V=%d→%d" % (d, v, got))
            ok = ok and got == want
        # OD11 有效性（能量数值差，非显示重映射）：val=0 → d=R[0]=28；OD11=1 → 28×8/5=44
        e0 = energy(28, 495, od11=0)
        e1 = energy(28, 495, od11=1)
        detail.append("val=0(1/1024):E%d→E%d(od11=1)" % (e0, e1))
        ok = ok and e0 == 28 and e1 == 44 and e1 > e0
        out.append((ok, "Unicorn OD11·缩放（真 od11_scale 洞）：OD11=1 非 HSS 时 d×8/5 "
                    "（4500→7200）+ cap 9000（4500/400→min(11026,9000)=9000，弱档 39→62 仅结构验证）；"
                    "OD11 能量链数值差：val=0（1/1024，d=R[0]=28）时 OD11=0→E=28、OD11=1→E=44"
                    "（×8/5 = +57%%，真实能量提升，证明 1.1/1 档有效而非仅显示）"
                    "[%s]" % ", ".join(detail)))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn OD11·缩放异常: %s" % e))

    # ---- O3 调节阶梯：9.9 ↔ 10.0 ↔ 1.1/1（F_F 入口 / F_A 入口真执行）
    try:
        ok, detail = True, []

        def wheel(fn, gpio, val116, od11):
            uc, _t, run = _make_power_uc(patched)
            uc.mem_write(RAM_VAL116, bytes([val116]))
            uc.mem_write(RAM_CUR_PAGE_A, b"\x01")
            uc.mem_write(RAM_MODE34, b"\x01")
            uc.mem_write(RAM_WHEEL_ACT, b"\x00")
            uc.mem_write(RAM_SETTINGS + 3, b"\x00")   # 非 HSS
            uc.mem_write(OD11_FLAG, bytes([od11]))
            run(fn, gpio=gpio)
            return uc.mem_read(RAM_VAL116, 1)[0], uc.mem_read(OD11_FLAG, 1)[0]

        s = wheel(F_F_FN, 8, 0x01, 0)                 # 细步 val 1→0：落位不置 OD11
        ok = ok and s == (0x00, 0)
        detail.append("F_F 0x01→0x00 od=%d" % s[1])
        s = wheel(F_F_FN, 8, 0x00, 0)                 # 再增强 → 进入 1.1/1
        ok = ok and s == (0x00, 1)
        detail.append("F_F 0x00→0x00 od=%d" % s[1])
        s = wheel(F_F_FN, 8, 0x00, 1)                 # 重复增强 → 维持
        ok = ok and s == (0x00, 1)
        detail.append("F_F 0x00 维持 od=%d" % s[1])
        s = wheel(F_A_FN, 0, 0x00, 1)                 # 减弱一步 → 回 1/1（val 不动）
        ok = ok and s == (0x00, 0)
        detail.append("F_A 0x00→0x00 od=%d" % s[1])
        s = wheel(F_A_FN, 0, 0x00, 0)                 # 再减弱 → 原版流 val=0x0A
        ok = ok and s == (0x0A, 0)
        detail.append("F_A 0x00→0x0A od=%d" % s[1])
        s = wheel(F_A_FN, 0, 0x32, 1)                 # val!=0 → 归一化清 OD11
        ok = ok and s == (0x3C, 0)
        detail.append("F_A 0x32→0x3C od=%d" % s[1])
        out.append((ok, "Unicorn OD11·调节阶梯（真 F_F/F_A 入口钩子）：9.9(val=1)→10.0(val=0) "
                    "落位不置 OD11；10.0 再增强 → OD11=1 且 val 保持 0（1.1/1）；重复增强维持；"
                    "减弱一步 → OD11=0 回 1/1；再减弱 → 原版流 0x0A；val!=0 调节 → 归一化清 OD11"
                    "（TTL 退出/HSS 切换/模式变更同路径自然归位）[%s]" % ", ".join(detail)))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn OD11·调节阶梯异常: %s" % e))

    # ---- O4 RF 四站：0xFE → 变量=0 + OD11=1；普通码 → OD11 清 0 且变量原样；
    #      0xFF TTL → 原版流 + OD11 清 0；HSS 0xFE 按当前最低档限幅
    #      收码 0x64 的落值 = 本站饱和值（1/1024→0x64、1/512→0x5A：洞内 cmp 阈值即 sat，
    #      超出即被本站钳回；0x5A 在两档下都是合法值）
    try:
        ok, detail = True, []
        for entry, ram, hss, stops in _RF_CASES:
            hss_reg = UC_ARM_REG_R7 if hss == "r7" else SB
            hss_fe = sat
            if _use_power(opts):
                cases = ((0xFE, 0, 0, 0x00, 1, "0xFE→OD11"),
                         (0x50, 0, 1, 0x50, 0, "0x50 清OD11"),
                         (0x5A, 0, 0, 0x5A, 0, "0x5A 放行"),
                         (0x64, 0, 0, sat, 0, "0x64 钳至sat"),
                         (0xFF, 0, 1, None, 0, "0xFF TTL"),
                         (0xFE, 1, 1, hss_fe, 0, "HSS 0xFE"))
            else:
                # 功率层全关：洞内 cmp 阈值回原版 0x50，超限码被钳回 0x50；
                # 但 0xFE（1.1/1 触发码）路径完全不依赖钳位阈值，仍正常进档。
                cases = ((0xFE, 0, 0, 0x00, 1, "0xFE→OD11"),
                         (0x50, 0, 1, 0x50, 0, "0x50 清OD11"),
                         (0x5A, 0, 0, 0x50, 0, "0x5A 钳回"),
                         (0x64, 0, 0, 0x50, 0, "0x64 钳回"),
                         (0xFF, 0, 1, None, 0, "0xFF TTL"),
                         (0xFE, 1, 1, hss_fe, 0, "HSS 0xFE"))
            for code, hss_val, od_pre, want_var, want_od, tag2 in cases:
                uc, _t, run = _make_power_uc(patched)
                uc.mem_write(OD11_FLAG, bytes([od_pre]))
                uc.mem_write(ram, b"\x25")
                regs = [(UC_ARM_REG_R2, code), (hss_reg, hss_val)]
                run(entry, regs=regs, stops=stops)
                got_var = uc.mem_read(ram, 1)[0]
                got_od = uc.mem_read(OD11_FLAG, 1)[0]
                var_ok = want_var is None or got_var == want_var
                detail.append("%s %s:var=0x%02X,od=%d" % (entry & 0xFFFF, tag2, got_var, got_od))
                ok = ok and var_ok and got_od == want_od
        _rf_desc = ("收 0x5A → 放行（1/512）；收 0x64 → 本站钳至 0x%02X" % sat) if _use_power(opts) \
            else "功率层全关：收 0x5A/0x64 均钳回原版 0x50（钳位阈值未改）"
        out.append((ok, "Unicorn OD11·RF 四站（真 P4..P7 洞，G/F_J × [116]/[117]，饱和值 0x%02X）：收 0xFE 非 HSS → "
                    "变量=0 且 OD11=1（g2 直写绕过 [117] 0x14 下限；**此路径与钳位阈值无关，故 1.1/1 可独立开启**）；"
                    "收 0x50 → OD11 清 0 且变量=0x50；%s；收 0xFF → TTL 原版流且 OD11 清 0；HSS 收 0xFE → "
                    "[116]/[117] 均按本站饱和值 0x%02X 限幅[%s]"
                    % (sat, _rf_desc, sat, ", ".join(detail))))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn OD11·RF 四站异常: %s" % e))

    # ---- O5 显示：val=0+OD11 → 1.1/1（分子 "1.1" + 字库 0x0804C990 + "+"-hide，
    #      功率渲染文本与 od11=0 逐字一致）；val=0 无 OD11 → 原版置空；陈旧 OD11（val=0x32）
    #      原版回归不变；静态字节守卫；十进制路径（vtype=0, od11=1）不受影响
    #      （disp/restore 的字体与坐标级断言见 O8d/O8c —— _display_labels 对 bl 尾部洞停机
    #      跳过，洞内调用由帧矩阵的 num_text_cap/num_font_cap 捕获）
    try:
        nt_on, nf_on, nf_off = [], [], []
        t_on = _display_labels(patched, 0x00, 1, vtype=0x50, od11=1,
                               num_text_cap=nt_on, num_font_cap=nf_on)
        t_off = _display_labels(patched, 0x00, 1, vtype=0x50, od11=0, num_font_cap=nf_off)
        t_stale = _display_labels(patched, 0x32, 1, vtype=0x50, od11=1)
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
        import re as _re_od
        md2 = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
        blob = patched[_off(OD11_DISP_VA):_off(OD11_DISP_VA)
                       + len(_TAIL["od11"]["od11_disp"][1])]
        tgts = set()
        for i in md2.disasm(blob, OD11_DISP_VA):
            if i.mnemonic in ("bl", "b.w"):
                m = _re_od.search(r"#(0x[0-9a-f]+)", i.op_str)
                if m:
                    tgts.add(int(m.group(1), 16))
        ok_static = (LVG_HIDE in tgts and LVG_SET_POS in tgts and LVG_SET_TEXT in tgts
                     and LVG_ATTR774 in tgts and 0x08013AA6 in tgts
                     and _movw(1, OD11_EMPTY_STR_VA & 0xFFFF) in blob
                     and _movt(1, (OD11_EMPTY_STR_VA >> 16) & 0xFFFF) in blob
                     and _movw(1, STR_OD11_NUM11_VA & 0xFFFF) in blob
                     and _movt(1, (STR_OD11_NUM11_VA >> 16) & 0xFFFF) in blob
                     and _movw(1, FONT_NUM_11 & 0xFFFF) in blob
                     and _movt(1, (FONT_NUM_11 >> 16) & 0xFFFF) in blob
                     and _movs(1, OD11_NUM_X) in blob
                     and _movs(1, OD11_SLASH_X) in blob and _movs(1, OD11_DENOM_X) in blob
                     and _movs(2, OD11_NUM_Y) in blob and _movs(2, OD11_Y_SLASH) in blob
                     and _movs(2, OD11_DENOM_Y) in blob)
        t_dec = _display_labels(patched, 0x00, 1, vtype=0, od11=1)
        ok = (t_on == ["t0.1 1/220", "", "1"] and t_off == ["t0.1 1/220", "", "1"]
              and t_on == t_off \
              and t_stale == ["t0.1 1/8695", "", "32"] and ok_static
              # 显式断言（15 号修复历史 R6 D）：ours 路径确实下发 "1.1" 文本 + 0x0804C990 字库
              and nt_on == ["1.1"] and nf_on == [FONT_NUM_11] and nf_off == []
              and t_dec == ["t0.1 1/220", "10.0"])
        out.append((ok, "Unicorn OD11·显示（真 P8 洞 → 真显示函数渲染文本，15 号修复历史 R6 A/D）："
                    "val=0+OD11 → **1.1/1**（分子 set_text \"1.1\" + ATTR774 换字库 0x%08X"
                    "（'1' bh21 == 原版分子同高、含 '.'）+ set_pos(0x%02X,0x%02X)，**\"+\" 显式 hide**，"
                    "slash 0x%02X、分母 0x%02X/0x%02X，子标签置空 0x08013D44，b.w 0x08013AA6；"
                    "功率渲染项文本 %s 与 od11=0 %s 逐字一致 —— 分子改文本按 round-2 约定不计入"
                    "功率渲染项，另以专项捕获断言：文本捕获 %s / 字库捕获 %s / od11=0 零捕获 %s）；"
                    "陈旧 OD11（val=0x32 整档但 r5!=100）不误触发 → %s 与原版逐值一致；"
                    "十进制路径（vtype=0, od11=1）在 0x08013A8E 提前出块 → %s 不受影响；静态字节：洞内 "
                    "LVG_HIDE/SET_POS/SET_TEXT/ATTR774 bl + 0x08013AA6 + 空串/\"1.1\"/0x0804C990 字面量 "
                    "+ 三组坐标（0x%02X/0x%02X、0x%02X 与 0x%02X/0x%02X）"
                    % (FONT_NUM_11, OD11_NUM_X, OD11_NUM_Y, OD11_SLASH_X, OD11_DENOM_X,
                       OD11_DENOM_Y, t_on, t_off, nt_on, nf_on, nf_off, t_stale, t_dec,
                       OD11_NUM_X, OD11_SLASH_X, OD11_DENOM_X,
                       OD11_Y_SLASH, OD11_DENOM_Y)))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn OD11·显示异常: %s" % e))

    # ---- O8c od11_num_restore 行为级（15 号修复历史 R6 B）：直接调用（_display_labels 对 bl 尾部洞
    #      停机跳过，restore 内部调用在此直测）—— 恰好 5 连调用：分子 set_text 回原版 "1"
    #      (0x0802EC40) + 字库回 0x0804B0AC + set_pos(0x4B,0x40)，slash(0x5C,0x40)、分母(0x6D,0x3F)
    #      回工厂位；**无任何 "+" 动作**（字库/坐标都不碰）；r5 不参与 → 任意档位同一结果
    try:
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import (
            UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R4, UC_ARM_REG_R5,
        )
        R_STRUCT = 0x20001000
        uc, _t, run = _make_power_uc(patched)
        nr_calls: list[tuple[int, int, int, int]] = []

        def _on_stub(u, addr, _size, _user):
            nr_calls.append((addr, u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1),
                             u.reg_read(UC_ARM_REG_R2)))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

        for _addr in (LVG_SET_TEXT, LVG_ATTR774, LVG_SET_POS):
            uc.hook_add(UC_HOOK_CODE, _on_stub, begin=_addr, end=_addr)

        def nr_case(r5v: int) -> list:
            uc.mem_write(R_STRUCT + 0x90, struct.pack("<I", 0x3333))   # 分子 label
            uc.mem_write(R_STRUCT + 0x94, struct.pack("<I", 0xBEEF))   # 分母 label
            uc.mem_write(R_STRUCT + 0x98, struct.pack("<I", 0x5555))   # slash label
            uc.mem_write(R_STRUCT + 0xA0, struct.pack("<I", 0xFEED))   # "+" label（必须零调用）
            nr_calls.clear()
            run(OD11_NUM_RESTORE_VA, regs=[(UC_ARM_REG_R4, R_STRUCT), (UC_ARM_REG_R5, r5v)])
            return list(nr_calls)

        want_nr = [
            (LVG_SET_TEXT, 0x3333, STR_OD11_NUM1_VA),              # ① 分子文本回原版 "1"
            (LVG_ATTR774, 0x3333, FONT_NUM_FACTORY),               # ② 分子字库回 0x0804B0AC
            (LVG_SET_POS, 0x3333, OD11_NUM_RESTORE_X, OD11_NUM_RESTORE_Y),   # ③ 分子位
            (LVG_SET_POS, 0x5555, OD11_SLASH_RESTORE_X, OD11_Y_SLASH),        # ④ slash 工厂位
            (LVG_SET_POS, 0xBEEF, OD11_DENOM_RESTORE_X, OD11_DENOM_Y),        # ⑤ 分母工厂位
        ]

        def _nr_norm(lst: list) -> list:
            # SET_POS 比 (obj,x,y)；SET_TEXT/ATTR774 的 r2 是死值，只比 (obj,r1)
            return [(a, o, p, q) if a == LVG_SET_POS else (a, o, p) for a, o, p, q in lst]

        got_hi = _nr_norm(nr_case(0x10))
        got_lo = _nr_norm(nr_case(0x64))
        ok = got_hi == want_nr and got_lo == want_nr \
            and not any(o == 0xFEED for _a, o, *_rest in got_hi + got_lo)
        out.append((ok, "Unicorn OD11·num_restore 行为级（直调，15 号修复历史 R6 B）：**5 连调用**逐项一致 —— "
                    "① set_text(0x%08X, 原版 \"1\") ② set_font(0x%08X, 原版分子字库) "
                    "③ set_pos(0x%02X,0x%02X) ④ slash set_pos(0x%02X,0x%02X) ⑤ 分母 set_pos(0x%02X,0x%02X)；"
                    "r5=0x10 与 r5=0x64 结果完全相同（r5 不参与 → 任何档位统一复原），"
                    "且全程**零 \"+\"（0xFEED）调用**（第六轮撤除 plus 机制）→ 其他档位保持原版样式%s"
                    % (STR_OD11_NUM1_VA, FONT_NUM_FACTORY, OD11_NUM_RESTORE_X, OD11_NUM_RESTORE_Y,
                       OD11_SLASH_RESTORE_X, OD11_Y_SLASH, OD11_DENOM_RESTORE_X, OD11_DENOM_Y,
                       "" if ok else "（hi=%s lo=%s）" % (got_hi, got_lo))))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn OD11·num_restore 行为级异常: %s" % e))

    # ---- O8d od11_disp 行为级（15 号修复历史 R6 A/D）：直调 P8 洞（r0=0/r5=0x64/r4=显示结构），
    #      捕获 LVG_SET_TEXT/ATTR774/SET_POS/HIDE —— 断言 ours 分支的 8 连调用序列
    #      （7 次 LVGL 调用 + 尾跳 0x08013AA6）：分子 set_text "1.1" → 分子 set_font 0x0804C990
    #      → 分子 set_pos(0x4B,0x40) → "+" hide → slash(0x78,0x40) → 分母(0x8C,0x3F) →
    #      子标签置空 0x08013D44；OD11=0 时零 ours 动作（只走 num_restore 复原 5 连）。
    try:
        from unicorn import UC_HOOK_CODE
        from unicorn.arm_const import (
            UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R4,
            UC_ARM_REG_R5,
        )
        R_STRUCT = 0x20001000
        NUM, DENOM, SLASH, PLUS_LBL, SUB = (0x1111, 0xBEEF, 0x5555, 0xFEED, 0x9A9A)

        def _disp_case(od11: int, r5v: int) -> tuple[list, int | None]:
            uc, _t, run = _make_power_uc(patched)
            calls: list[tuple[int, int, int, int]] = []

            def _on_stub(u, addr, _size, _user):
                calls.append((addr, u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1),
                              u.reg_read(UC_ARM_REG_R2)))
                u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

            for _a in (LVG_ATTR774, LVG_SET_POS, LVG_SET_TEXT, LVG_HIDE):
                uc.hook_add(UC_HOOK_CODE, _on_stub, begin=_a, end=_a)
            for off, h in ((0x90, NUM), (0x94, DENOM), (0x98, SLASH), (0xA0, PLUS_LBL), (0x9C, SUB)):
                uc.mem_write(R_STRUCT + off, struct.pack("<I", h))
            uc.mem_write(OD11_FLAG, bytes([od11]))
            run(OD11_DISP_VA, regs=[(UC_ARM_REG_R0, 0), (UC_ARM_REG_R4, R_STRUCT),
                                    (UC_ARM_REG_R5, r5v)],
                stops=(0x08013AA6, 0x08013A92))
            pc = uc.reg_read(UC_ARM_REG_PC)
            return calls, pc

        ours, pc_ours = _disp_case(1, 0x64)
        # OD11=0 且 r5==0x64 → "empty" 路径：仅 num_restore（工厂位复原），零 ours 动作
        off_case, pc_off = _disp_case(0, 0x64)

        def _norm(lst: list) -> list:
            # 调用形态分层：SET_POS 比 (obj,x,y)；SET_TEXT/HIDE/ATTR774 的 r2/r3 是死值，只比 obj/r1
            return [(a, o, p, q) if a == LVG_SET_POS else (a, o, p) for a, o, p, q in lst]

        want_disp = [
            (LVG_SET_TEXT, NUM, STR_OD11_NUM11_VA),                 # ① 分子文本 "1.1"
            (LVG_ATTR774, NUM, FONT_NUM_11),                         # ② 分子字库 0x0804C990
            (LVG_SET_POS, NUM, OD11_NUM_X, OD11_NUM_Y),              # ③ 分子位 (0x4B,0x40)
            (LVG_HIDE, PLUS_LBL, 1),                                     # ④ "+" 隐藏（绕过原版 hide 的补偿）
            (LVG_SET_POS, SLASH, OD11_SLASH_X, OD11_Y_SLASH),        # ⑤ slash (0x78,0x40)
            (LVG_SET_POS, DENOM, OD11_DENOM_X, OD11_DENOM_Y),        # ⑥ 分母 (0x8C,0x3F)
            (LVG_SET_TEXT, SUB, OD11_EMPTY_STR_VA),                  # ⑦ 子标签置空
        ]
        # od11=0 路径（"empty" 分支 → 仅 num_restore）：必须恰好是 5 连工厂复原，且
        # 与 ours 的差异只在分子文本/字库（坐标里 0x4B/0x40 本来就是工厂分子位，不参与排除）
        want_off = [
            (LVG_SET_TEXT, NUM, STR_OD11_NUM1_VA),
            (LVG_ATTR774, NUM, FONT_NUM_FACTORY),
            (LVG_SET_POS, NUM, OD11_NUM_RESTORE_X, OD11_NUM_RESTORE_Y),
            (LVG_SET_POS, SLASH, OD11_SLASH_RESTORE_X, OD11_Y_SLASH),
            (LVG_SET_POS, DENOM, OD11_DENOM_RESTORE_X, OD11_DENOM_Y),
        ]
        ok = (_norm(ours) == want_disp
              and pc_ours == 0x08013AA6                              # ⑧ 尾跳（第 8 环）
              and pc_off == 0x08013A92                               # od11=0 → 原版 empty 路径
              and _norm(off_case) == want_off                        # 零 ours 动作、零 "+" 调用
              and not any(o == PLUS_LBL for _a, o, *_r in _norm(off_case)))
        out.append((ok, "Unicorn OD11·od11_disp 行为级（直调 P8 洞，15 号修复历史 R6 A/D）：OD11=1 且 val=0 → "
                    "**8 连调用序列**逐项一致（7 次 LVGL 调用 + 尾跳 0x08013AA6）："
                    "① 分子 set_text \"1.1\"（0x%08X）② 分子 set_font 0x%08X（'1' bh21 == 原版分子同高）"
                    "③ 分子 set_pos(0x%02X,0x%02X) ④ \"+\" hide ⑤ slash set_pos(0x%02X,0x%02X)"
                    "⑥ 分母 set_pos(0x%02X,0x%02X) ⑦ 子标签置空 0x%08X ⑧ b.w 0x08013AA6；"
                    "OD11=0 → 原版 empty 路径（停 0x08013A92），**恰好 5 连工厂复原、零 hide、"
                    "零 \"+\" 调用**（分子 set_text 原版 \"1\"(0x%08X)+set_font 0x%08X）%s"
                    % (STR_OD11_NUM11_VA, FONT_NUM_11, OD11_NUM_X, OD11_NUM_Y,
                       OD11_SLASH_X, OD11_Y_SLASH, OD11_DENOM_X, OD11_DENOM_Y, OD11_EMPTY_STR_VA,
                       STR_OD11_NUM1_VA, FONT_NUM_FACTORY,
                       "" if ok else "（ours=%s pc=0x%08X off=%s pc=0x%08X）"
                       % (_norm(ours), pc_ours, _norm(off_case), pc_off))))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn OD11·od11_disp 行为级异常: %s" % e))

    # ---- O8b 显示帧矩阵：8 组分数 + 8 组十进制 od11=0/1 渲染逐字一致（只动坐标/字体/分子文本，
    #      零功率渲染项副作用）；分子 "1.1" 与字库 0x0804C990 由专项捕获另行断言
    try:
        frac_vals = (0x00, 0x0A, 0x14, 0x32, 0x50, 0x59, 0x5A, 0x5B)
        dec_vals = (0x00, 0x32, 0x50, 0x5A, 0x5B, 0x5F, 0x64, 0x66)
        bad = []
        num_frames = []
        for v in frac_vals:
            nt, nf = [], []
            a = _display_labels(patched, v, 1, vtype=0x50, od11=0)
            b = _display_labels(patched, v, 1, vtype=0x50, od11=1,
                                num_text_cap=nt, num_font_cap=nf)
            if a != b:
                bad.append("分数 0x%02X:%s≠%s" % (v, a, b))
            # 分子专项：只有 val=0 整档（r5==0x64）才下发 "1.1" + 0x0804C990，其余档零下发
            if v == 0x00:
                if nt != ["1.1"] or nf != [FONT_NUM_11]:
                    bad.append("分子 0x00:%s/%s" % (nt, nf))
                num_frames.append("val=0→%s/%s" % (nt, [hex(x) for x in nf]))
            elif nt or nf:
                bad.append("分子 0x%02X 误下发:%s/%s" % (v, nt, nf))
        for v in dec_vals:
            a = _display_labels(patched, v, 1, vtype=0, od11=0)
            b = _display_labels(patched, v, 1, vtype=0, od11=1)
            if a != b:
                bad.append("十进制 0x%02X:%s≠%s" % (v, a, b))
        out.append((not bad,
                    "Unicorn OD11·显示帧矩阵不变量（16 组）：分数（val=0/0x0A/0x14/0x32/0x50/0x59/0x5A/0x5B，"
                    "3 项）与十进制（val=0/0x32/0x50/0x5A/0x5B/0x5F/0x64/0x66，2 项）od11=0/1 渲染文本逐字一致"
                    "（P8/restore 只动分子文本/字库/坐标，零功率渲染项副作用）；分子专项：仅 val=0 整档下发 "
                    "%s（其余 7 个分数档零下发）、十进制档零下发%s"
                    % ("".join(num_frames) or "—",
                       "" if not bad else "，异常: " + ", ".join(bad[:6]))))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn OD11·显示帧矩阵异常: %s" % e))

    # ---- O6 持久化：K2 位域落位（boot 解包）+ K1 写侧 orr（含 OD11 位）
    try:
        ok, detail = True, []
        for v, want_key, want_od in ((5, 1, 1), (4, 0, 1), (0xFF, 0, 0)):
            uc, _trap, _calls, _sw, preset, boot_unpack, _cf = _make_boot_uc(patched)
            preset(100, v)
            boot_unpack()
            detail.append("+0x1D=0x%02X→(0x200005A0=%d,0x200005AA=%d)"
                          % (v, uc.mem_read(STATE_BYTE, 1)[0], uc.mem_read(OD11_FLAG, 1)[0]))
            ok = ok and uc.mem_read(STATE_BYTE, 1)[0] == want_key \
                and uc.mem_read(OD11_FLAG, 1)[0] == want_od
        # K1 写侧：OD11=1 时点击循环 → 落盘 = 三态|4
        uc, trap, calls, _pw, stop_at, call = _make_menu_uc(patched)
        stop_at(trap)
        uc.mem_write(RAM_CUR_PAGE, b"\x02")
        uc.mem_write(RAM_SEL_ROW, b"\x0d")
        uc.mem_write(POOL_VAL14, struct.pack("<I", 0xFEED))
        uc.mem_write(OD11_FLAG, b"\x01")
        saved = []
        for _ in range(3):
            call(P4_FUNNEL_ENTRY, r0=5)
            saved.append(uc.mem_read(KEY_PERSIST_ADDR, 1)[0])
        ok = ok and saved == [1 | 4, 2 | 4, 0 | 4]
        detail.append("K1 落盘 %s（OD11 位随写）" % saved)
        out.append((ok, "Unicorn OD11·持久化位域（+0x1D = KEY&3 | OD11<<2）：K2 boot 解包 "
                    "5→(1,1)/4→(0,1)/0xFF→(0,0) 双字节落位；K1 点击循环 OD11=1 时落盘 5/6/4"
                    "（orr bit2 同步，pack_fill 不覆盖 +0x1D）[%s]" % ", ".join(detail)))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn OD11·持久化异常: %s" % e))

    # ---- O7 §10.3 断言 14/15：W-A 白名单算术判据全档 + W-D 分母字体切换
    #      默认回写值 = 本站饱和值：1/1024 时 0x64，仅 1/512 时 0x5A。
    #      合法集判据与 sat 无关（{0x14+10k}），故 0x64 在两档下都"算术合法"，
    #      但 1/512 档再经 A4/A5 钳到 0x5A —— 与真机 F_I 链路一致。
    try:
        ok, detail = True, []
        if _use_power(opts):
            o7_cases = ((0x14, 0x14), (0x1E, 0x1E), (0x32, 0x32), (0x50, 0x50),
                        (0x5A, 0x5A), (0x64, sat), (0x3F, sat), (0x55, sat),
                        (0x13, sat), (0x6E, sat))
        else:
            # 功率层全关：F_I 无 A4/A5 新阈值、W-A 洞亦不在镜像，全部落原版钳位 0x50
            o7_cases = ((0x14, 0x14), (0x1E, 0x1E), (0x32, 0x32), (0x50, 0x50),
                        (0x5A, 0x50), (0x64, 0x50), (0x3F, 0x50), (0x55, 0x50),
                        (0x13, 0x50), (0x6E, 0x50))
        for b6, want in o7_cases:
            uc, _t, _c, _sw, preset, boot_unpack, _cf = _make_boot_uc(patched)
            preset(100, 2)
            uc.mem_write(0x08008000 + 100 * 32 + 6, bytes([b6]))
            boot_unpack()
            got = uc.mem_read(RAM_VAL117, 1)[0]
            detail.append("0x%02X→0x%02X" % (b6, got))
            ok = ok and got == want
        out.append((ok, "Unicorn W-A·F_I [117] 白名单算术判据（完整 boot 解包，settings[+6]，饱和值 0x%02X）："
                    "%s [%s]"
                    % (sat,
                       "合法集 {0x14+10k | k=0..8} 全放行（含 0x5A；0x64 算术合法但 1/512 档经 A4/A5 钳至 0x%02X）、"
                       "0x3F/0x55（余数≠0）、0x13（下溢）、0x6E（>0x64）→ 默认 0x%02X" % (sat, sat)
                       if _use_power(opts) else
                       "功率层全关：W-A 洞与原版白名单一致，0x5A/0x64/0x3F/0x55/0x13/0x6E 全部落原版钳位 0x50",
                       ", ".join(detail))))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn W-A 白名单异常: %s" % e))
    try:
        fc1, fc2, fc3, fc4 = [], [], [], []
        t1 = _display_labels(patched, 0x64, 1, vtype=0x50, font_cap=fc1, font_cache0=0)
        t2 = _display_labels(patched, 0x59, 1, vtype=0x50, font_cap=fc2, font_cache0=1)
        t3 = _display_labels(patched, 0x5B, 1, vtype=0x50, font_cap=fc3, font_cache0=1)
        t4 = _display_labels(patched, 0x50, 1, vtype=0x50, font_cap=fc4, font_cache0=0)
        ok = (t1 == ["t0.1 1/28571", "", "1024"] and fc1 == [FONT_DENOM_SMALL]
              and t2 == ["t0.1 1/24242", "0.1", "512"] and fc2 == [FONT_DENOM_BIG]
              and t3 == ["t0.1 1/25000", "0.9", "1024"] and fc3 == []   # 已是小字库 → 去抖零写
              and t4 == ["t0.1 1/20512", "", "256"] and fc4 == [])      # 已是正常字体 → 去抖零写
        out.append((ok, "Unicorn W-D·分母字库切换（真 denom_font 洞 → 真显示函数渲染）："
                    "val=0x64 渲染 %s 字体切 0x08049010（1024=95.5px、bh30 零溢出，较旧 15.9px 字库大 50%%）；val=0x59 渲染 %s "
                    "字体切回 0x0804AF04（512↔1024 往返自愈）；缓存去抖（同态零 LVGL 写）两方向验证 %s/%s"
                    % (t1, t2, fc3, fc4)))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn W-D 字体切换异常: %s" % e))
    return out


# ---- 主屏 KEY 徽标（13 号文档）：静态 + Unicorn ----

_BADGE_SECTIONS = (
    ("badge_create", BADGE_CREATE_VA, BADGE_STYLE_VA),
    ("badge_style", BADGE_STYLE_VA, BADGE_APPLY_VA),
    ("badge_apply", BADGE_APPLY_VA, BADGE_RESERVED_VA),
    ("badge_reserved", BADGE_RESERVED_VA, _TAIL["resync"]),
    ("badge_resync", _TAIL["resync"], _TAIL["resync_end"]),
    ("badge_poll", BADGE_POLL_VA, _TAIL["badge_code_end"]),
)


def _verify_badge_static(patched: bytes) -> list[tuple[bool, str]]:
    """徽标静态断言：C1/T1 字节与目标 / capstone 回读 / 配色常量 / 重植字节。"""
    try:
        from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    except Exception as e:  # noqa: BLE001
        return [(False, "capstone 不可用: %s" % e)]
    import re as _re
    results: list[tuple[bool, str]] = []
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)

    # 1) C1/T1 补丁字节与期望一致 + capstone 解析跳转目标
    b_expected = dict((va, new) for va, new, _ in build_badge_patches())
    b_bad = [hex(va) for va, want in b_expected.items()
             if patched[_off(va):_off(va) + len(want)] != want]
    c1_tgt = _bl_target(C1_BADGE_SITE, patched[_off(C1_BADGE_SITE):_off(C1_BADGE_SITE) + 4]) \
        if (patched[_off(C1_BADGE_SITE) + 3] & 0x40) else None   # b.w 非 bl：手工判
    # b.w 编码与 bl 同构（bit12 区分），_bl_target 只认 bl——b.w 目标用 capstone 解析
    ins = next(iter(md.disasm(patched[_off(C1_BADGE_SITE):_off(C1_BADGE_SITE) + 4],
                              C1_BADGE_SITE)), None)
    ok_c1 = ins is not None and ins.mnemonic == "b.w" and ins.op_str.endswith(hex(BADGE_CREATE_VA))
    ins = next(iter(md.disasm(patched[_off(T1_BADGE_SITE):_off(T1_BADGE_SITE) + 4],
                              T1_BADGE_SITE)), None)
    ok_t1 = ins is not None and ins.mnemonic == "bl" and ins.op_str.endswith(hex(BADGE_POLL_VA))
    results.append((not b_bad and ok_c1 and ok_t1,
                    "徽标 C1（0x0802EECA 10B）b.w badge_create + 3×nop / T1（0x0802C1D2）"
                    "bl badge_poll，跳转目标 capstone 解析一致%s"
                    % ("" if (not b_bad and ok_c1 and ok_t1) else "，异常: " + ", ".join(b_bad))))

    # 2) 徽标各段 capstone 线性回读 + bl/b.w 目标白名单 + 关键字节
    all_ok, detail = True, []
    for name, va0, va1 in _BADGE_SECTIONS:
        blob = patched[_off(va0):_off(va1)]
        insns = list(md.disasm(blob, va0))
        covered = sum(i.size for i in insns)
        ok = covered == len(blob)
        if not ok:
            all_ok = False
            detail.append("%s:解码不全(%d/%d)" % (name, covered, len(blob)))
        tgts = []
        for i in insns:
            if i.mnemonic in ("bl", "b.w", "blx"):
                m = _re.search(r"#(0x[0-9a-f]+)", i.op_str)
                if m:
                    tgts.append(int(m.group(1), 16))
        if name == "badge_create":
            ok = ok and C1_BADGE_ORIG[:6] in blob \
                and set(tgts) <= {LVG_CREATE, LVG_ATTR774, LVG_ALIGN,
                                  BADGE_STYLE_VA, BADGE_APPLY_VA, LVG_INVALIDATE} \
                and LVG_INVALIDATE in tgts
        elif name == "badge_style":
            ok = ok and set(tgts) <= {LVG_ATTR73E, LVG_ATTR6CC, LVG_PAD_LEFT,
                                      LVG_PAD_TOP, LVG_STYLE_COMMON}
            # PAD_BOTTOM/RIGHT 必须经公共实现直调且 r3=0（movs r1,#0x11/0x13 + movs r3,#0）
            ok = ok and _movs(1, PROP_PAD_RIGHT) in blob and _movs(1, PROP_PAD_BOTTOM) in blob
        elif name == "badge_apply":
            ok = ok and set(tgts) <= {LVG_HIDE, LVG_SHOW, LVG_SET_TEXT, LVG_COLOR_MAKE,
                                      LVG_BG_COLOR, LVG_ATTR75C}
        elif name == "badge_reserved":
            # 槽前半 = RF1 三态 dispatch（S2 覆盖，见 docs/UPSTREAM-ALIGN.md §3.1）：
            # 两条路径唯一汇合点 SYNC1_RESUME。
            ok = ok and set(tgts) == {SYNC1_RESUME} and tgts[-1] == SYNC1_RESUME
        elif name == "badge_resync":
            # 同步字即时重下发（docs/20_keyoff_resync.md）：恰好两次直调，
            # 顺序固定 RF2 sync_writer → RF1 sync1，无任何分支/额外目标。
            ok = ok and tgts == [SYNC_FN, RF1_SYNC_FN] and len(blob) == 32
        elif name == "badge_poll":
            ok = ok and tgts[-1] == REDRAW_DISPATCH \
                and set(tgts) == {REDRAW_DISPATCH, BADGE_APPLY_VA}
        if not ok:
            all_ok = False
            detail.append("%s:目标异常" % name)
    results.append((all_ok, "徽标各段 capstone 线性回读：全可解码、bl/b.w 目标白名单正确"
                    "（create 重植 10B 原版尾；poll 尾 b.w 0x080147A4 补回分发器；"
                    "style 含 prop 0x11/0x13 直调公共实现；0x08065900 槽前半为 RF1 "
                    "sync1_dispatch（唯一分支目标 0x%08X），后半 0x%08X 为 resync_rf"
                    "（RF2 0x%08X + RF1 0x%08X 即时重下发））%s"
                    % (SYNC1_RESUME, RESYNC_VA, SYNC_FN, RF1_SYNC_FN,
                       "" if all_ok else "（" + "; ".join(detail) + "）")))

    # 2b) 第五轮（15 号修复历史 R5 §1）常亮静态断言：闪烁机制彻底移除
    #     - badge_style 恰一处 BG_OPA=255（prop 0x21）下发，此后无人再写不透明度；
    #     - badge_apply / badge_poll / 保留槽内零 `bl LVG_ATTR6CC`（0x0802A6CC）；
    #     - 徽标全段零 LVG_TEXT_OPA（黑字恒不透明）。
    blob_style = patched[_off(BADGE_STYLE_VA):_off(BADGE_APPLY_VA)]
    blob_apply = patched[_off(BADGE_APPLY_VA):_off(BADGE_RESERVED_VA)]
    blob_poll = patched[_off(BADGE_POLL_VA):_off(_TAIL["badge_code_end"])]   # 精确段长（42 B）
    blob_resv = patched[_off(BADGE_RESERVED_VA):_off(BADGE_POLL_VA)]

    def _calls(blob: bytes, base_va: int, tgt: int) -> list[int]:
        """返回 blob 内 bl 目标 == tgt 的站点地址列表（capstone 解码）。"""
        hits = []
        for i in md.disasm(blob, base_va):
            if i.mnemonic != "bl":
                continue
            m = _re.search(r"#(0x[0-9a-f]+)", i.op_str)
            if m and int(m.group(1), 16) == tgt:
                hits.append(i.address)
        return hits

    style_bgopa = _calls(blob_style, BADGE_STYLE_VA, LVG_ATTR6CC) \
        and _movs(1, 255) in blob_style
    ok_const = (bool(style_bgopa)
                and not _calls(blob_apply, BADGE_APPLY_VA, LVG_ATTR6CC)
                and not _calls(blob_poll, BADGE_POLL_VA, LVG_ATTR6CC)
                and not _calls(blob_resv, BADGE_RESERVED_VA, LVG_ATTR6CC)
                and not _calls(blob_poll, BADGE_POLL_VA, LVG_TEXT_OPA)
                and not _calls(blob_apply, BADGE_APPLY_VA, LVG_TEXT_OPA))
    results.append((ok_const,
                    "徽标常亮静态断言（15 号修复历史 R5 §1：取消闪烁、呼吸代码已删除）：badge_style 下发 "
                    "BG_OPA=255（prop 0x21 + movs r1,255）且为徽标唯一不透明度写入点；"
                    "badge_apply / badge_poll / 0x08065900 保留槽内 **零** bl 0x%08X（LVG_ATTR6CC）、"
                    "零 LVG_TEXT_OPA → 状态 1/2 常亮、状态 0 隐藏，无任何逐帧样式写入%s"
                    % (LVG_ATTR6CC, "" if ok_const else "（不透明度写入点异常）")))

    # 3) 配色常量（金=16621322 / 青=58879）与字体常量逐字节存在
    blob_apply = patched[_off(BADGE_APPLY_VA):_off(BADGE_RESERVED_VA)]
    gold_ok = (_movw(0, BADGE_COLOR_KEY & 0xFFFF) in blob_apply
               and _movt(0, (BADGE_COLOR_KEY >> 16) & 0xFFFF) in blob_apply)
    cyan_ok = (_movw(0, BADGE_COLOR_AR & 0xFFFF) in blob_apply
               and _movt(0, (BADGE_COLOR_AR >> 16) & 0xFFFF) in blob_apply)
    blob_create = patched[_off(BADGE_CREATE_VA):_off(BADGE_STYLE_VA)]
    font_ok = _movw(1, FONT_ASCII & 0xFFFF) in blob_create \
        and _movt(1, (FONT_ASCII >> 16) & 0xFFFF) in blob_create
    results.append((gold_ok and cyan_ok and font_ok,
                    "徽标配色/字体常量：金 0x%08X(%d) + 青 0x%08X(%d)（badge_apply 双 movw/movt），"
                    "ASCII 字体 0x0803B1D4（badge_create）"
                    % (BADGE_COLOR_KEY, BADGE_COLOR_KEY, BADGE_COLOR_AR, BADGE_COLOR_AR)))

    # 4) 原版锚点（版本漂移提前失败）+ RAM 选址零冲突静态证据
    try:
        with open(_image_path(), "rb") as f:
            orig = f.read()
        if hashlib.sha256(orig).hexdigest() != IMAGE_SHA256:
            results.append((True, "徽标补丁点原版锚点核对跳过：本地固件 sha256 不匹配"))
        else:
            a_bad = [hex(va) for va, orig_b, _ in BADGE_PATCH_SITES
                     if orig[_off(va):_off(va) + len(orig_b)] != orig_b]
            results.append((not a_bad, "徽标 C1/T1 原版锚点字节核对（10B+4B）%s"
                            % ("" if not a_bad else "，异常: " + ", ".join(a_bad))))
        lit = struct.pack("<I", RAM_BADGE_LBL)
        cnt = orig.count(lit) + orig.count(struct.pack("<I", RAM_BADGE_APPLIED))
        results.append((cnt == 0,
                        "徽标 RAM 选址 0x200005A4/0x200005A8：原版全镜像字面量引用计数 == 0"
                        "（05 号文档 0x20000500..0x20000600 零字面量结论复验，实际 %d；"
                        "第五轮删掉呼吸后 0x200005A9/AD/AE/AF 不再使用，选址面收窄）" % cnt))
    except FileNotFoundError:
        results.append((True, "徽标原版锚点核对跳过：本地无原版固件"))
    return results


_BADGE_UC_SP = 0x2000F000


def _make_badge_uc(image: bytes):
    """徽标验证专用 Unicorn：主屏构建全 bl 目标 + 徽标 LVGL 接口打桩（限域钩子）。"""
    from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE,
                         UC_MODE_MCLASS, UC_MODE_THUMB)
    from unicorn.arm_const import (
        UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
        UC_ARM_REG_R3, UC_ARM_REG_SP,
    )
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

    # 主屏构建函数 0x0802E34C..0x0802EED0 内全部 bl/b.w 目标（capstone 动态扫描）
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    stubs = {REDRAW_DISPATCH, LVG_INVALIDATE, MAIN_REFRESH_FN}
    for i in md.disasm(image[_off(MAIN_BUILD_FN):_off(0x0802EED0)], MAIN_BUILD_FN):
        if i.mnemonic in ("bl", "b.w", "blx"):
            import re as _re
            m = _re.search(r"#(0x[0-9a-f]+)", i.op_str)
            if m:
                stubs.add(int(m.group(1), 16))
    stubs |= {LVG_CREATE, LVG_SET_TEXT, LVG_ALIGN, LVG_HIDE, LVG_SHOW, LVG_COLOR_MAKE,
              LVG_TEXT_OPA, LVG_PAD_LEFT, LVG_STYLE_COMMON,
              LVG_ATTR73E, LVG_PAD_TOP, LVG_ATTR6CC, LVG_BG_COLOR, LVG_ATTR75C, LVG_ATTR774}

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x08000000, 0x100000)
    uc.mem_write(0x08000000, b"\xff" * 0x100000)
    uc.mem_write(BASE, image)
    uc.mem_map(0x20000000, 0x100000)
    trap = 0x200FFF00
    uc.mem_write(trap, b"\xfe\xe7")

    calls: list[tuple[int, int, int, int, int]] = []
    ctr = [0x1000]

    def on_stub(u, addr, _size, _user):
        r0, r1, r2, r3 = (u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1),
                          u.reg_read(UC_ARM_REG_R2), u.reg_read(UC_ARM_REG_R3))
        calls.append((addr, r0, r1, r2, r3))
        if addr == LVG_CREATE:
            ctr[0] += 2
            u.reg_write(UC_ARM_REG_R0, ctr[0])
        elif addr == LVG_COLOR_MAKE:
            u.reg_write(UC_ARM_REG_R0, r0 & 0xFFFF)   # 回声（色值直达 r1 断言）
        else:
            u.reg_write(UC_ARM_REG_R0, 0)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    for addr in sorted(stubs):
        uc.hook_add(UC_HOOK_CODE, on_stub, begin=addr, end=addr)

    # 句柄/状态缓存限域写观察（0x20000590..0x200005A8；第五轮删掉呼吸后 A9 及以上不再使用）
    pool_writes: list[tuple[int, int, int]] = []
    uc.hook_add(UC_HOOK_MEM_WRITE,
                lambda u, _acc, addr, size, val, _u: pool_writes.append((addr, size, val)),
                begin=POOL_ROW14, end=RAM_BADGE_APPLIED)

    def stop_at(addr: int) -> None:
        uc.hook_add(UC_HOOK_CODE, lambda u, _a, _s, _u: u.emu_stop(), begin=addr, end=addr)

    def call(entry: int, r0: int = 0, r4: int | None = None) -> None:
        from unicorn.arm_const import UC_ARM_REG_R4
        uc.reg_write(UC_ARM_REG_SP, _BADGE_UC_SP)
        uc.reg_write(UC_ARM_REG_R0, r0)
        if r4 is not None:
            uc.reg_write(UC_ARM_REG_R4, r4)
        uc.reg_write(UC_ARM_REG_LR, trap | 1)
        uc.emu_start(entry | 1, 0, count=2_000_000)

    return uc, trap, calls, pool_writes, stop_at, call


def _verify_badge_uc(patched: bytes) -> list[tuple[bool, str]]:
    """Unicorn 调用级·徽标（13 号文档 §8 风险项转断言）。

    B1 完整主屏构建流程经 C1 钩子（TOP_MID/字体/样式/首帧隐藏/RAM 限域写）；
    B2 poll 三态分支（显隐/文本/颜色/缓存去抖/守卫）；B3' 色块常亮（100 拍零不透明度写）；
    B4 T1 补丁点在主循环原位的链路（分发器每 tick 必达）。
    """
    out: list[tuple[bool, str]] = []

    # ---- B1：完整主屏构建（原版 0x0802E34C → C1 尾钩 → badge_create 全序列）
    try:
        uc, _trap, calls, pw, stop_at, call = _make_badge_uc(patched)
        stop_at(LVG_INVALIDATE)                   # 重植尾 b.w invalidate 打桩停机
        call(MAIN_BUILD_FN, r0=PAGE_STRUCT)
        lbl = struct.unpack("<I", uc.mem_read(RAM_BADGE_LBL, 4))[0]
        aligns = [c for c in calls if c[0] == LVG_ALIGN]
        fonts = [c for c in calls if c[0] == LVG_ATTR774]
        hides = [c for c in calls if c[0] == LVG_HIDE]
        style_r = [c for c in calls if c[0] == LVG_ATTR73E and c[1] == lbl]
        bgopa = [c for c in calls if c[0] == LVG_ATTR6CC and c[1] == lbl and c[2] == 255]
        pads = [c for c in calls if c[0] == LVG_PAD_LEFT and c[1] == lbl and c[2] == BADGE_PAD_H]
        pads_t = [c for c in calls if c[0] == LVG_PAD_TOP and c[1] == lbl and c[2] == BADGE_PAD_V]
        pads_r = [c for c in calls if c[0] == LVG_STYLE_COMMON and c[1] == lbl
                  and c[2] == PROP_PAD_RIGHT and c[3] == BADGE_PAD_H and c[4] == 0]
        pads_b = [c for c in calls if c[0] == LVG_STYLE_COMMON and c[1] == lbl
                  and c[2] == PROP_PAD_BOTTOM and c[3] == BADGE_PAD_V and c[4] == 0]
        ok = lbl != 0
        ok = ok and (lbl, BADGE_ALIGN_TOP_MID, BADGE_X_OFS, BADGE_Y_OFS) in \
            [(c[1], c[2], c[3], c[4]) for c in aligns]
        ok = ok and (lbl, FONT_ASCII) in [(c[1], c[2]) for c in fonts]
        ok = ok and style_r and style_r[0][2] == BADGE_RADIUS and bgopa and pads \
            and pads_t and pads_r and pads_b
        badge_hides = [c for c in hides if c[1] == lbl]
        ok = ok and badge_hides and badge_hides[0][2] == 1   # 状态 0 → 首帧隐藏
        ok = ok and uc.mem_read(RAM_BADGE_APPLIED, 1) == b"\x00"
        # 第五轮（15 号修复历史 R5 §1）：徽标 label 只被下发一次 BG_OPA=255（badge_style），
        # 且从不写 TEXT_OPA（主屏其它控件自身的 BG_OPA 调用属原版行为，与此无关）
        ok = ok and len(bgopa) == 1 \
            and not [c for c in calls if c[0] == LVG_TEXT_OPA and c[1] == lbl]
        wad = {w[0] for w in pw}
        ok = ok and wad <= {RAM_BADGE_LBL, RAM_BADGE_APPLIED} \
            and not any(POOL_ROW14 <= w[0] <= STATE_BYTE + 3 for w in pw)
        out.append((ok, "Unicorn 徽标·完整主屏构建经 C1 钩子（0x0802E34C 全流程）："
                    "badge_create 建 label 句柄入 0x200005A4，align(TOP_MID=2,0,6)，"
                    "ASCII 字体 0x0803B1D4，radius16/PAD 8,8,5,5（0x11/0x13 经公共实现 r3=0），"
                    "BG_OPA 恰 1 次 255（此后零不透明度写 → 常亮），首帧状态 0 → add_flag 隐藏；"
                    "限域写观察 0x20000590..0x200005A8 仅徽标 2 个 RAM 槽有写"
                    "（菜单句柄池/状态字节零运行时写者）"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 徽标·主屏构建异常: %s" % e))

    # ---- B2：poll 三态分支（显隐/文本/颜色/缓存去抖/守卫）
    try:
        uc, trap, calls, _pw, stop_at, call = _make_badge_uc(patched)
        stop_at(trap)
        uc.mem_write(RAM_BADGE_LBL, struct.pack("<I", 0xC0FFEE))
        uc.mem_write(RAM_CUR_PAGE, b"\x01")
        uc.mem_write(RAM_BADGE_APPLIED, b"\xff")
        seq, texts, colors, shows, dispatch = [], [], [], 0, 0
        for state in (1, 1, 2, 0):
            uc.mem_write(STATE_BYTE, bytes([state]))
            calls.clear()
            call(BADGE_POLL_VA)
            st = [c for c in calls if c[0] == LVG_SET_TEXT]
            cm = [c for c in calls if c[0] == LVG_COLOR_MAKE]
            shows += sum(1 for c in calls if c[0] == LVG_SHOW)
            dispatch += sum(1 for c in calls if c[0] == REDRAW_DISPATCH)
            seq.append(uc.mem_read(RAM_BADGE_APPLIED, 1)[0])
            texts.append(st[0][2] if st else None)
            colors.append(cm[0][1] if cm else None)
        ok = seq == [1, 1, 2, 0] \
            and texts == [STR_TITLE14_VA, None, STR_AR_VA, None] \
            and colors == [BADGE_COLOR_KEY, None, BADGE_COLOR_AR, None] \
            and shows == 2 and dispatch == 4
        hid = uc.mem_read(RAM_BADGE_APPLIED, 1) == b"\x00"
        out.append((ok and hid, "Unicorn 徽标·poll 三态分支：状态 1→文本 KEY(0x08065404)+"
                    "金 0x%08X，2→AR(0x08065410)+青 0x%08X，0→隐藏（add_flag），"
                    "同态重入零 LVGL 写（缓存去抖），每次 poll 尾必达分发器 0x080147A4（4 次）"
                    % (BADGE_COLOR_KEY, BADGE_COLOR_AR)))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 徽标·poll 分支异常: %s" % e))
    try:
        uc, trap, calls, _pw, stop_at, call = _make_badge_uc(patched)
        stop_at(trap)
        uc.mem_write(RAM_CUR_PAGE, b"\x02")       # 菜单页：守卫拦截
        calls.clear()
        call(BADGE_POLL_VA)
        ok = all(c[0] not in (LVG_SHOW, LVG_HIDE, LVG_SET_TEXT, LVG_COLOR_MAKE)
                 for c in calls) and sum(1 for c in calls if c[0] == REDRAW_DISPATCH) == 1
        uc2, _t2, calls2, _pw2, stop_at2, call2 = _make_badge_uc(patched)
        stop_at2(_trap2 := 0x200FFF00)
        uc2.mem_write(RAM_BADGE_LBL, struct.pack("<I", 0))
        calls2.clear()
        call2(BADGE_POLL_VA)
        ok = ok and all(c[0] not in (LVG_SHOW, LVG_HIDE, LVG_SET_TEXT)
                        for c in calls2) \
            and sum(1 for c in calls2 if c[0] == REDRAW_DISPATCH) == 1
        out.append((ok, "Unicorn 徽标·poll 守卫：cur_page!=1 或句柄==0 时徽标代码不执行，"
                    "分发器 0x080147A4 仍每 tick 必达（主循环零阻塞）"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 徽标·poll 守卫异常: %s" % e))

    # ---- B3'：色块常亮（第五轮 15 号修复历史 R5 §1：用户要求取消闪烁 → 全部呼吸机制已删除）。
    #      全链路 100 拍 badge_poll：**零 BG_OPA(LVG_ATTR6CC) 调用、零 LVG_TEXT_OPA**，
    #      同时每拍显隐/换色/换文本仍正确（同态重入零 LVGL 写，分发器每拍必达）。
    #      旧 B3（三角波端点 / 帧计数器推进 / 256-poll 采样 / 5s 转常亮 / opa 去抖）随
    #      呼吸段删除整体作废——本轮以"零不透明度写"这一更强的不变量替代。
    try:
        uc, trap, calls, pw, stop_at, call = _make_badge_uc(patched)
        stop_at(trap)
        uc.mem_write(RAM_BADGE_LBL, struct.pack("<I", 0xC0FFEE))
        uc.mem_write(RAM_CUR_PAGE, b"\x01")
        uc.mem_write(RAM_BADGE_APPLIED, b"\xff")     # 未初始化 → 首拍必写
        pw.clear()
        states = ([1, 1, 2, 2, 0, 0] * 17)[:100]        # 100 拍：切换/同态交替
        prev = 0xFF
        t12 = t0 = same_polls = 0
        texts, colors, shows, hides, opa, top = [], [], 0, 0, [], []
        dispatch = 0
        for st in states:
            uc.mem_write(STATE_BYTE, bytes([st]))
            calls.clear()
            call(BADGE_POLL_VA)
            dispatch += sum(1 for c in calls if c[0] == REDRAW_DISPATCH)
            opa += [c for c in calls if c[0] == LVG_ATTR6CC]
            top += [c for c in calls if c[0] == LVG_TEXT_OPA]
            st_calls = [c for c in calls if c[0] == LVG_SET_TEXT]
            cm = [c for c in calls if c[0] == LVG_COLOR_MAKE]
            if st == prev:
                # 同态重入：除尾部分发器外必须零 LVGL 写（缓存去抖保留）
                same_polls += 1
                if st_calls or cm or [c for c in calls if c[0] in (LVG_SHOW, LVG_HIDE)]:
                    raise AssertionError("同态第 %d 拍出现 LVGL 写（st=%d）" % (len(texts), st))
            else:
                if st == 0:
                    t0 += 1
                else:
                    t12 += 1
                    texts.append(st_calls[0][2] if st_calls else None)
                    colors.append(cm[0][1] if cm else None)
            shows += sum(1 for c in calls if c[0] == LVG_SHOW)
            hides += sum(1 for c in calls if c[0] == LVG_HIDE)
            prev = st
        pool_touched = {w[0] for w in pw}
        want_texts, want_colors, prev2 = [], [], 0xFF
        for st in states:                        # 期望序列 = 真实切换序列（同态不写）
            if st != prev2 and st != 0:
                want_texts.append(STR_TITLE14_VA if st == 1 else STR_AR_VA)
                want_colors.append(BADGE_COLOR_KEY if st == 1 else BADGE_COLOR_AR)
            prev2 = st
        ok = (not opa and not top and dispatch == 100
              and shows == t12 and hides == t0
              and texts == want_texts and colors == want_colors
              and same_polls == 100 - t12 - t0
              and pool_touched <= {RAM_BADGE_APPLIED}
              and len(pw) == t12 + t0
              and uc.mem_read(RAM_BADGE_APPLIED, 1) == bytes([states[-1]]))
        out.append((ok, "Unicorn 徽标·色块常亮全链路 100 拍（15 号修复历史 R5 §1：闪烁机制已删除）："
                    "badge_poll → badge_apply 全链路 **零 BG_OPA(0x%08X) 调用、零 LVG_TEXT_OPA**，"
                    "BG_OPA 恒为 badge_style 下发的 255 → 状态 1/2 常亮、状态 0 隐藏；"
                    "100 拍内状态切换 %d 次（1/2 → SHOW+文本+颜色 %d 次，0 → HIDE %d 次）"
                    "全部正确，%d 次同态重入零 LVGL 写（状态缓存去抖仍生效），"
                    "分发器 0x080147A4 每拍必达（100/100），限域写仅 0x200005A8（%d 次）"
                    "（opa 缓存 0x200005A9 / phase 0x200005AD / uptime 0x200005AE 已随呼吸段删除）"
                    % (LVG_ATTR6CC, t12 + t0, t12, t0, same_polls, len(pw))))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 徽标·常亮全链路异常: %s" % e))

    # ---- B4：T1 补丁点原位链路（主循环 bl 处启动 → poll → 分发器；断言进入分发器时
    #          lr 已恢复为 0x0802C1D6 —— 即真机上分发器将返回主循环下一条指令）
    try:
        from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR
        uc, _trap, calls, _pw, stop_at, _call = _make_badge_uc(patched)
        stop_at(REDRAW_DISPATCH)                  # 分发器入口停机（stub 亦挂此处，双钩子都触发）
        uc.mem_write(RAM_BADGE_LBL, struct.pack("<I", 0xC0FFEE))
        uc.mem_write(RAM_CUR_PAGE, b"\x01")
        uc.mem_write(STATE_BYTE, b"\x01")         # 状态 1 → poll 首帧 apply 落 KEY 显示
        uc.mem_write(RAM_BADGE_APPLIED, b"\xff")
        uc.reg_write(UC_ARM_REG_SP, _BADGE_UC_SP)
        uc.reg_write(UC_ARM_REG_LR, 0x200FFF00 | 1)
        uc.emu_start(T1_BADGE_SITE | 1, 0, count=2_000_000)
        ok = uc.reg_read(UC_ARM_REG_LR) == 0x0802C1D7 \
            and sum(1 for c in calls if c[0] == REDRAW_DISPATCH) == 1 \
            and any(c[0] == LVG_SET_TEXT for c in calls)
        out.append((ok, "Unicorn 徽标·T1 原位链路：从 0x0802C1D2（补丁后的 bl badge_poll）"
                    "启动，poll 执行后分发器恰调 1 次并返回 0x0802C1D6（主循环时序零扰动）"))
    except Exception as e:  # noqa: BLE001
        out.append((False, "Unicorn 徽标·T1 链路异常: %s" % e))
    return out


def verify(patched: bytes, key: int, full: bool = True, options: dict | None = None):
    """多层验证：静态差异 / 尾部汇编回读 / Unicorn 调用级 / 原版自证。"""
    results: list[tuple[bool, str]] = []
    key &= 0xFFFF
    try:
        from keypatch import common  # type: ignore
    except Exception:  # pragma: no cover
        import common  # type: ignore
    opts = common.normalize_options(DEVICE, options)

    actual = patched
    try:
        patched = _rx_base(actual, opts)
    except ValueError as ex:
        return [(False, str(ex))]
    results.append((True, "TTL RX 菜单、保存与双路接收逐字节验证"))
    if full:
        results += _verify_direct_hss(actual, opts)
    results.append((patched[_off(FILL_BAND_LO):_off(FILL_BAND_HI)] == _fill_band_image(opts)
                    and all(patched[_off(va):_off(va) + len(new)] == new
                            for va, _, new, _ in _rf_power_sites(opts)),
                    "双路 Direct EV 和 HSS 档位及代码逐字节校验"))
    # ---- 1) 静态：长度、密钥补丁（S1）+ 原版 movw 锚点、5 个菜单补丁点、尾部镜像
    results.append((len(patched) == IMAGE_OUT_SIZE,
                    "输出长度 %d B（原版 %d B + 镜像 0xFF 延长至 0x%08X，机制已真机验证）"
                    % (len(patched), IMAGE_SIZE, TAIL_END)))
    expected = {va: new for va, new, _ in build_sync_patch(key)}
    same = all(patched[_off(va):_off(va) + len(want)] == want for va, want in expected.items())
    movw_ok = patched[_off(0x08016BB8):_off(0x08016BB8) + 4] == bytes.fromhex("4cf26834")
    results.append((same and movw_ok,
                    "S1 adds/udiv -> b.w 尾部三态 dispatch + nop，且 movw #50024 保持原版（关态算法输入）"))

    # 调用点锚点：4 处 bl sync_writer 必须仍在原位（上游换版本时提前失败，而不是静默错位）
    anchor_ok, anchor_bad = True, []
    for site, _owner, desc in SYNC_CALL_SITES:
        raw = patched[_off(site):_off(site) + 4]
        tgt = _bl_target(site, raw)
        if tgt != SYNC_FN:
            anchor_ok = False
            anchor_bad.append("%s(0x%08X)->0x%s" % (desc.split("：")[0], site, format(tgt or 0, "08X")))
    results.append((anchor_ok, "4 个 sync 调用点锚点仍指向 sync_writer%s"
                    % ("" if anchor_ok else "，异常: " + ", ".join(anchor_bad))))

    if opts["key_menu14"]:
        m_expected = {va: new for va, new, _ in build_menu14_patches()}
        m_bad = [hex(va) for va, want in m_expected.items()
                 if patched[_off(va):_off(va) + len(want)] != want]
        results.append((not m_bad, "第 14 项菜单 5 补丁点字节与期望一致（P1/P1b cmp#13 / P2 bl 尾部构建 / "
                        "P3 b.w 刷新陷阱 / P4 b.w 漏斗陷阱）%s"
                        % ("" if not m_bad else "，异常: " + ", ".join(m_bad))))
    else:
        results += _verify_disabled(patched, [(va, o) for va, o, _d in MENU14_PATCH_SITES],
                                    "第 14 项菜单")

    # K2 持久化触点：b.w tail_restore_key 等长替换（4B 槽，指令边界，无分支入点已扫描确认）
    if opts["key_menu14"]:
        k2_expected = {va: new for va, new, _ in build_persist_patches()}
        k2_bad = [hex(va) for va, want in k2_expected.items()
                  if patched[_off(va):_off(va) + len(want)] != want]
        results.append((not k2_bad, "K2 boot 解包 0x08015C22（原 ldrb.w r0,[ip,#0x1a] = 9c f8 1a 00）"
                        "-> b.w tail_restore_key(0x%08X) 等长 4B 替换%s"
                        % (TAIL_RESTORE_KEY, "" if not k2_bad else "，异常: " + ", ".join(k2_bad))))
    else:
        results += _verify_disabled(patched, [(va, o) for va, o, _d in PERSIST_PATCH_SITES],
                                    "K2 三态持久化")

    # 功率层（1/1024 / 1/512）：静态断言按 _power_sites(opts) 实际装载集合比对。
    # 注意：1.1/1 单开时 _use_display 为真但 _use_power 为假，此时只装 Layer D（显示），
    # 因此这里分三种情况断言，避免把 OD11 占用的 P6/P7（属 Layer FJ）误判成"应保持原版"。
    od11_on = bool(opts["overdrive_11"])
    if _use_power(opts):
        results += _verify_power_static(patched, opts)
    elif od11_on:
        # 1.1/1 单开：Layer D 必须在位（val=0 与分数字屏需 0x64 基址），C 必须全原版；
        # FJ 的 P6/P7 不在影像里（被 OD11 的 P6/P7 洞占用），故排除。
        d_on = _power_layer_d()
        d_bad = [d.split(" ")[0] for va, _o, new, d in d_on
                 if patched[_off(va):_off(va) + len(new) // 2] != bytes.fromhex(new)]
        results.append((not d_bad,
                        "仅 1.1/1 · 显示层（Layer D）%d 处改后字节逐字节相等（基址 0x64 恒装，"
                        "val=0 与分数字屏落对 idx）%s"
                        % (len(d_on), "" if not d_bad else "，异常: " + ", ".join(d_bad))))
        c_off = [(va, bytes.fromhex(o)) for va, o, _n, _d in _power_layer_c(POWER_SAT_1024)]
        results += _verify_disabled(patched, c_off, "仅 1.1/1 · 钳位层（Layer C）")
    else:
        # 三项全关：所有功率站点必须保持原版（C + D + FJ，含 P6/P7 原文）
        results += _verify_disabled(
            patched,
            [(va, bytes.fromhex(o)) for va, o, _n, _d in _power_layer_c(POWER_SAT_1024)]
            + [(va, bytes.fromhex(o)) for va, o, _n, _d in _power_layer_d()]
            + [(va, bytes.fromhex(o)) for va, o, _n, _d in _power_layer_fj(POWER_SAT_1024)],
            "功率扩展（1/1024 + 1/512 + 显示 + FJ）")

    # 1.1/1 满放档 OD11（14 号文档 §6/§7；第六轮撤除 P9 cave 与 "+" 字体机制）：
    # 八处改写 + 保护区/字库零改动静态断言
    if opts["overdrive_11"]:
        results += _verify_od11_static(patched, opts)
    else:
        # 1.1/1 关闭时：OD11 自身八站点必须保持原版。注意 P6/P7（0x08016314/0x08016340）
        # 在功率层开启时会由 _power_layer_fj() 改写成新饱和值，属 Layer FJ 的合法改动，
        # 不能列入"必须原版"清单——故按 _power_sites(opts) 剔除已被功率层占用的站点。
        pwr_vas = {va for va, _o, _n, _d in _power_sites(opts)}
        results += _verify_disabled(
            patched,
            [(va, o) for va, o, _d in OD11_PATCH_SITES if va not in pwr_vas],
            "1.1/1 满放档")

    # 静态·+0x1D 自由字节（§9.1）：原版全镜像 0x20000A01 字面量引用计数必须为 0
    try:
        with open(_image_path(), "rb") as f:
            orig_lit = f.read()
        lit_cnt = orig_lit.count(struct.pack("<I", KEY_PERSIST_ADDR))
        results.append((lit_cnt == 0,
                        "静态·+0x1D 自由字节：原版全镜像字面量 0x20000A01 引用计数 == 0"
                        "（pack 不写/boot 不读/diff 不比，实际 %d）" % lit_cnt))
    except FileNotFoundError:
        results.append((True, "静态·+0x1D 自由字节核对跳过：本地无原版固件"))
    results.append((patched[_off(TAIL_BASE):_off(TAIL_END)] == _tail_for(key, _sat(opts))["image"],
                    "尾部镜像 0x08065000..0x08066000 与构建器输出逐字节一致（menu14/refresh14/"
                    "click14/activate14/sync_dispatch @0x%08X/0x%08X/0x%08X/0x%08X/0x%08X + 数据区 "
                    "+ 分母指针表 12×4B + 串块 @0x%08X + 徽标各段 @0x%08X.. + OD11 各段 @0x%08X..）"
                    % (TAIL_MENU14_BUILD, TAIL_REFRESH14, TAIL_CLICK14, TAIL_ACTIVATE14,
                       TAIL_SYNC_DISPATCH, FRACTION_TABLE_VA, BADGE_CREATE_VA, OD11_SCALE_VA)))

    # 原版锚点：5 个菜单补丁点 + 2 个 sync 位点 + 2 个徽标位点 + 8 个 OD11 站点在原版固件中的
    # 字节必须与本模块记录一致（版本漂移提前失败）
    try:
        with open(_image_path(), "rb") as f:
            orig = f.read()
        if hashlib.sha256(orig).hexdigest() != IMAGE_SHA256:
            results.append((True, "菜单补丁点原版锚点核对跳过：本地固件 sha256 不匹配（不记为失败）"))
        else:
            a_bad = [hex(va) for va, orig_b, _ in
                     list(MENU14_PATCH_SITES) + list(PATCH_SITES) + list(PERSIST_PATCH_SITES)
                     + list(BADGE_PATCH_SITES) + list(OD11_PATCH_SITES)
                     if orig[_off(va):_off(va) + len(orig_b)] != orig_b]
            results.append((not a_bad, "菜单/sync/K2/徽标/OD11 补丁点原版锚点字节核对"
                            "（18 处；第六轮撤除 P9 后 OD11 只剩 8 个站点）%s"
                            % ("" if not a_bad else "，异常: " + ", ".join(a_bad))))
    except FileNotFoundError:
        results.append((True, "菜单补丁点原版锚点核对跳过：本地无原版固件"))

    results += _verify_tail_disasm(patched, key, opts)

    # 徽标静态断言（13 号文档：配色/C1/T1 字节锚点/capstone 回读/RAM 零冲突）
    if opts["badge"]:
        results += _verify_badge_static(patched)
    else:
        results += _verify_disabled(patched, [(va, o) for va, o, _d in BADGE_PATCH_SITES],
                                    "主屏徽标")

    if not full:
        return results

    # ---- 2) Unicorn 调用级：第 14 项菜单
    if opts["key_menu14"]:
        results += _verify_menu14_uc(patched)

    # ---- 2b) Unicorn 调用级：KEY 三态持久化（K1 点击落盘 / K2 开机恢复）
    if opts["key_menu14"]:
        results += _verify_persist_uc(patched, key, opts)

    # ---- 2b-b) Unicorn 调用级：RF1（Sub/外部模块）同步字三态覆盖（2026-12-06 补 S2）
    results += _verify_sync1_uc(patched, key)

    # ---- 2b-c) Unicorn 调用级：同步字即时重下发（关 KEY 免重启恢复原版引闪）
    results += _verify_resync_uc(patched, key)

    # ---- 2c) Unicorn 调用级：功率解锁（§8-F 行为 8 条）
    if _use_power(opts):
        results += _verify_power_uc(patched, opts)

    # ---- 2d) Unicorn 调用级：主屏显示链路（11 号文档 §10 显示偏移勘误）
    # 显示层是共享的：1.1/1 单开时（无超低功率档）也需要验证基址重定向落位正确。
    if _use_display(opts):
        results += _verify_display_uc(patched, opts)

    # ---- 2d-b) Unicorn 调用级：1.1/1 满放档 OD11（14 号文档 §7；第六轮 1.1/1 终态）
    # OD11 行为级验证需经 K2 boot 尾钩恢复 +0x1D 位域（位域由三态点击写入）——
    # 关闭菜单时状态字节恒 0，UC 场景构造不出"档位启用"前提，故有意与 key_menu14
    # 联动跳过；静态 _verify_od11_static 不受影响（该组合仍会跑）。
    if opts["overdrive_11"] and opts["key_menu14"]:
        results += _verify_od11_uc(patched, opts)

    # ---- 2e) Unicorn 调用级：主屏 KEY 徽标（13 号文档 §8 风险项）
    if opts["badge"]:
        results += _verify_badge_uc(patched)

    # ---- 3) Unicorn 调用级：sync 三态（关=原版 50024/(ID+1)，开/抗重放=KEY^(ID&0x7F)）
    try:
        uc, sp, trap, captured = _make_uc(patched)
        ok, detail = True, []
        for ident in (0, 5, 37):
            got = _call_sync(uc, sp, trap, captured, ident)
            want = 50024 // (ident + 1)                     # RAM 全零 → 状态 0（关）
            detail.append("关 id=%d:0x%04X" % (ident, got))
            ok = ok and got == want
        uc.mem_write(STATE_BYTE, b"\x01")
        for ident in (0, 5, 37):
            got = _call_sync(uc, sp, trap, captured, ident)
            want = key ^ (ident & 0x7F)
            detail.append("开 id=%d:0x%04X" % (ident, got))
            ok = ok and got == want
        uc.mem_write(STATE_BYTE, b"\x02")
        for ident in (0, 5, 37):
            got = _call_sync(uc, sp, trap, captured, ident)
            want = key ^ (ident & 0x7F)                     # 抗重放阶段 1：行为=开
            detail.append("AR id=%d:0x%04X" % (ident, got))
            ok = ok and got == want
        results.append((ok, "Unicorn 调用级 sync 三态分支（关=原版自证 50024/(ID+1)，"
                        "开/抗重放=KEY^(ID&0x7F)）[%s]" % ", ".join(detail)))
    except Exception as e:  # noqa: BLE001
        results.append((False, "Unicorn 调用级验证异常: %s" % e))

    # ---- 4) 原版自证：同一 harness 跑原版镜像应得 50024/(id+1)
    try:
        with open(_image_path(), "rb") as f:
            orig = f.read()
        if hashlib.sha256(orig).hexdigest() != IMAGE_SHA256:
            results.append((True, "原版自证跳过：本地固件 sha256 不匹配（不记为失败）"))
        else:
            uc, sp, trap, captured = _make_uc(orig)
            ok, detail = True, []
            for ident in (0, 5, 37):
                got = _call_sync(uc, sp, trap, captured, ident)
                want = 50024 // (ident + 1)
                detail.append("id=%d:0x%04X" % (ident, got))
                ok = ok and got == want
            results.append((ok, "原版自证：50024/(ID+1) [%s]" % ", ".join(detail)))
    except FileNotFoundError:
        results.append((True, "原版自证跳过：本地无原版固件（%s）" % DEVICE["image"]))

    return results
