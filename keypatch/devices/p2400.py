# -*- coding: utf-8 -*-
"""Godox P2400 V2.7 —— 私有密钥 + 独立 C.Fn KEY 项 + V9.1.2 + 1/1024 + 1.1/1 + RF 0xFE 补丁模块。

功能清单（零文件增容，保持原版 86,340 B）
-----------------------------------------
1. 私有密钥（`KEY ^ (ID & 0x7F)`，向后兼容）与独立 C.Fn 第 21 项 `KEY`：
   * 100% 还原原版第 9 项（索引 8 `Inter` / 造型灯回电灭灯，移除原 `0x0800E99C` 屏蔽与改标）。
   * 扩容 C.Fn 菜单 `20 -> 21` 项（索引 `0..20`），在第 3 页第 5 行新增独立 `KEY` 项（中/英界面均绘制白色 `KEY`
     标签，右侧面板复用原版原生 `OFF/ON` 与 `关/开` 绘制函数 `0x0800F308`，完整支持导航灰点/编辑橙箭/滚动条）。
   * 开关存放于零碰撞闲置 RAM `0x20001A58`（严避开紧邻 `settings` 的 `0x20001840` ADC DMA 缓冲），
     经双格式 Flash（主 44B 环形记录字节 `0x14` + 兼容旧格式字节 `0x13`）含校验和持久化，恢复出厂清零。
   * `0x0801121C..0x08011253`（56 B）：原位改写 `SYNC_FN`（`*(0x20001A58)==1 -> KEY^ID`，`0 -> 50024/(ID+1)`）。
2. 固件版本号品牌化（`V2.7 -> V9.1.2`）：
   * 原位重构 `0x08015464..0x080154C0`（92 B），按原生小数字表 `0x08016C90` 渲染 5 字形 `9.1.2`
     （`x=28, 25, 17, 14, 6`，与 `Ver`/`版本` 无重叠零裁剪）。
3. 原生全 16 组（`A..F, 0..9`, `ALL=0x50`）实测校验：
   * ChA/ChB 分组循环、主屏 `0x0800682C`、C.Fn `0x0800F690`、Flash 存取与 RF `0xA9` `0x08010170` 完整对齐通用 16 组标准。
4. 1/1024 超低功率解锁（`unlock_1024`, 默认开启）与 1.1/1 Path A 满放压榨（`overdrive_11`, 默认开启）：
   * 绝不修改高压充电目标电压，严格遵循 `1/2+0.9 <-> 1/1 <-> 1.1/1`（不跳档），修复 ChA/ChB 显示与 t0.1 的 OD11 通道对齐。
   * RF `0xA9`（`cmd=0xBC`）双路 ChA/ChB 同步支持 `0x64`（`1/1024`）及 `0xFE`（`1.1/1`，置 `pwr=0, OD11=1` 并触发重绘），
     正常功率 `0x00..0x64` 自动清零 `OD11` 并走 2400 Ws 总预算校验。
5. 点阵主屏 UI 重构（`ui_redesign`, 默认开启）：
   * 主屏 `0x08014B1A` 实时读取 `0x20001A58`，顶部空区 (`x=188..242, y=10..28`) 开启时绘制金色 `[KEY]` 徽章、关闭时彻底擦除。
"""
from __future__ import annotations

import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import antireplay  # noqa: E402
import native_ttl_rx  # noqa: E402
from families import cm0_flash  # noqa: E402

DEVICE = {
    "id": "p2400",
    "name": "Godox P2400",
    "kind": "flash",
    "model": "P2400",
    "firmware_version": "V9.1.2",
    "image": "devices/p2400/firmware/P2400_GODOX_V2.7.bin",
    "base": 0x08003000,
    "sha256": "fab545092583fc6bcd3ac5f5cb7436c9baf94b5a84d4654073477d89d387f4b3",
    "out_name": "P2400_GODOX_V2.7_key{key:04X}.bin",
    "container_name": "P2400_GODOX_V2.7_key{key:04X}_container.bin",
    "notes": "C.Fn 菜单扩容至 21 项（第 3 页第 5 行新增独立 KEY 3 态开关，RAM 0x20001A58：OFF / ON / AR 抗重放），原版 Inter（造型灯回电灭灯）100% 保留；"
             "ON -> 私有 SYNC=KEY^ID，AR(抗重放) -> 12B SPECK-64/128 滚动码+白化+频偏+封堵盲闪，OFF -> 原版 50024/(ID+1)；"
             "版本号升级显示为 V9.1.2；完整支持 16 组（A..F, 0..9, ALL=0x50）；"
             "默认解锁双路 M 模式及 2.4G RF 接收 1/1024（2.3 Ws，F.NO 0.0）与 1.1/1 满放压榨（支持 RF 0xFE，不改高压、不跳 1/1）及主屏金色 [KEY] 徽章",
    "usage": {
        "on": "C.Fn 菜单第 3 页独立 KEY 项设为 ON（开启）或 AR（抗重放模式）",
        "tip": "设为 OFF 即切回原版 ID 通信，官方 CH/ID、Inter 造型灯功能与全 16 组完整保留；开启密钥/抗重放后主屏顶部亮起金色 [KEY] 徽章；版本号显示 V9.1.2；默认已解锁本机及 RF 接收 1/1024 与 1.1/1（含 RF 0xFE）",
        "toggle": "按 MENU 进入 C.Fn 翻至第 3 页末尾独立 KEY 项，按 SET 进入编辑并旋钮切换 OFF / ON / AR（抗重放）（即时生效）",
        "on_state": "ON 态：CC2500 同步字切换为私有 KEY^ID 并点亮主屏金色 [KEY] 徽章；AR 态（抗重放）：同步启用 12B SPECK-64/128 滚动码+32 位 MAC+硬件白化+密钥频偏并拦截盲闪",
        "off_state": "CC2500 同步字与物理层回到原版 50024/(ID+1) 4B 模式，主屏 [KEY] 徽章熄灭，完全兼容原版引闪器",
        "indicator": "主屏顶部金色 [KEY] 徽章实时指示 + C.Fn 第 3 页独立 KEY 项显示 OFF/ON/AR（中文 关/开/AR）+ 顶部版本 V9.1.2",
        "side_effect": "无（原版 Inter 等全部 20 项 C.Fn 功能 100% 保持原样）",
        "persistence": "是（双格式 Flash 参数记录含校验和掉电自动保存 0/1/2 状态，恢复出厂同步清零）",
    },
    "options": [
        antireplay.ANTI_REPLAY_OPTION,
        {
            "id": "unlock_1024",
            "label": "解锁 1/1024 超低功率档位",
            "description": "本机与 RF 接收 M 模式由原生 1/512 下探至 1/1024（2.3 Ws / F.NO 0.0，覆盖 M0..M3/CT1/CT2 全 12 组表安全外推 >=30µs 与 2400 Ws 总预算）",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "1024", False: "no1024"},
        },
        {
            "id": "unlock_512",
            "label": "兼容旧版 1/512 档位（关闭 1/1024 时保持原生 1/512）",
            "description": "向后兼容选项：P2400 原生已达 1/512，关闭 1/1024 时维持原版 1/512 上下限",
            "type": "bool",
            "default": False,
            "filename_tag": {True: "512", False: ""},
        },
        {
            "id": "overdrive_11",
            "label": "1.1/1 满放压榨档（安全拉长 1/1 脉宽释尽余电，不升压）",
            "description": "绝不改动高压充电电压且不跳过 1/1，仅在独立 1.1/1 档位将 IGBT 脉宽安全拉长 1.625x（如 2500->4062µs），本机与 2.4G RF 0xFE 均可触发",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "", False: "no11"},
        },
        {
            "id": "ui_redesign",
            "label": "点阵主屏 UI 重构与 [KEY] 状态指示",
            "description": "实时读取独立 KEY 开关并在 320x240 点阵主屏顶部绘制金色 [KEY] 徽章",
            "type": "bool",
            "default": True,
            "filename_tag": {True: "UI", False: "noUI"},
        },
    ],
}

_ORIG_SYNC_FN = bytes.fromhex(
    "10b501460b48491cf2f73af80446210a042002f09ffae1b2052002f09bfa"
    "142002f056f9332002f091fa7d20c00002f04ff910bd68c30000"
)
assert len(_ORIG_SYNC_FN) == 56

_FILL = 0x08012EDC
_BLIT = 0x08012F1C
_DIV_SPEC = 0x080032B0
_BSEARCH = 0x08008CE8
_DISP_WS_TBL = 0x08016BD2
_OFF_ON_PANEL = 0x0800F308  # 原生干净 OFF/ON (EN) & 关/开 (CN) 面板绘制函数
_SYNC_FN = 0x0801121C
_DRAW_KEY = 0x08003010
_SHAPES = bytes([62, 138, 16, 22, 80, 156, 5, 4, 0, 129, 12, 31, 0, 129, 22, 31])
_T_1024 = bytes([0, 218, 124, 2, 234, 110, 3, 212, 87, 3, 0, 64, 3, 189, 41, 3, 141, 18, 0xFF, 0x00])
_T_11 = bytes([0, 218, 118, 1, 237, 113, 0, 218, 97, 2, 234, 83, 3, 212, 60, 0xFF])
_DISP_TBL = bytes([5, 1, 2, 2, 5, 6, 1, 2, 8, 6, 4, 0, 3, 2, 0, 1, 6, 0, 8, 0, 0, 4, 0, 0, 2, 0, 0, 1, 0, 0])
_EXT_WS = (44, 41, 39, 37, 34, 32, 30, 27, 25, 23)
_OD11_BASE = 0x20001A38       # 32B zero-init unused heap RAM (ChA[0..15] + ChB[0..15])
_KEY_FLAG_ADDR = 0x20001A58   # 1B independent dedicated C.Fn item 20 (KEY) flag (avoids 0x20001840 ADC DMA!)
_NTTL_STATE_RAM = 0x20001A5C  # 4B 多品牌 Native TTL 状态块 (+0=HDR,+1=WIRE,+2=MASK,+3=EFF)
_NTTL_C1_VA = 0x08012FC0      # 48B delay_us 副本洞 #1 (7 callers -> 0x08012F90)
_NTTL_C2_VA = 0x08013010      # 48B delay_us 副本洞 #2 (1 caller  -> 0x08012F90，B.N 跨度 +80B)
_NTTL_DELAY_KEEP = 0x08012F90
_NTTL_DELAY_CALLERS: tuple[tuple[int, tuple[int, ...]], ...] = (
    (0x08012FC0, (0x08005CB8, 0x08005CDA, 0x0801255E, 0x08012566, 0x0801256E, 0x08012A2C, 0x08012A52)),
    (0x08013010, (0x0800447A,)),
)


def _off16(addr: int) -> int:
    d = addr - 0x08015AA0
    assert d % 2 == 0 and 0 <= d // 2 <= 0xFFFF
    return d // 2


_PULSE_TBL16 = (
    _off16(0x08015AA2), _off16(0x08015AA2 + 0xB6), _off16(0x080161BE + 0xB6), _off16(0x080161BE),
    _off16(0x08015EE6), _off16(0x08016052),        _off16(0x0801676E),        _off16(0x08016602),
    _off16(0x08015C0E), _off16(0x08015D7A),        _off16(0x08016496),        _off16(0x0801632A),
)


def _orig_slice(orig: bytes, addr: int, n: int) -> bytes:
    off = addr - cm0_flash.BASE
    return orig[off:off + n]


def _verify_item8_restored(patched: bytes, orig_data: bytes | None) -> list[tuple[bool, str]]:
    """Unicorn 实测原版 C.Fn 项 8 (Inter) 100% 还原：settings[8]=1 时镜像 0x2000022C 真实写 1。"""
    mu_p = cm0_flash.run_uc_call(
        patched,
        0x0800E99A,
        ram_init={0x20001834: b"\x01", 0x2000022C: b"\xFF"},
        stop_addr=0x0800E9A2,
    )
    mirror_p = mu_p.mem_read(0x2000022C, 1)[0]
    mu_p0 = cm0_flash.run_uc_call(
        patched,
        0x0800E99A,
        ram_init={0x20001834: b"\x00", 0x2000022C: b"\xFF"},
        stop_addr=0x0800E9A2,
    )
    mirror_p0 = mu_p0.mem_read(0x2000022C, 1)[0]
    ok = (mirror_p == 1 and mirror_p0 == 0)
    if orig_data is not None:
        mu_o = cm0_flash.run_uc_call(
            orig_data,
            0x0800E99A,
            ram_init={0x20001834: b"\x01", 0x2000022C: b"\xFF"},
            stop_addr=0x0800E9A2,
        )
        ok = ok and (mu_o.mem_read(0x2000022C, 1)[0] == 1)
    return [(ok, f"Unicorn 原版 Inter(项 8) 100% 还原 0x0800E99C：settings[8]=1->镜像={mirror_p}, 0->镜像={mirror_p0}")]


_AR_5X7_ROWS: tuple[tuple[int, ...], ...] = (
    (0b01110, 0b10001, 0b10001, 0b11111, 0b10001, 0b10001, 0b10001),  # A
    (0b11110, 0b10001, 0b10001, 0b11110, 0b10100, 0b10010, 0b10001),  # R
)
_AR_DRAW_CAVE = 0x0800E22C  # 64 B 尾洞（位于 MX_GPIO_Init 0x0800DFDC..0x0800E26C 末尾，零重叠）


def _build_always_on_patches(orig: bytes, *, anti_replay: bool = True) -> tuple[list[tuple[int, bytes, bytes, str]], dict[str, int]]:
    """构造常驻核心补丁（支持抗重放 3 态 OFF/ON/AR）：
    - 2x 5x7 KEY 点阵字模与绘制函数（闲置向量槽，供 C.Fn 第 3 页 KEY 与主屏徽章共用）
    - 版本号品牌化 V2.7 -> V9.1.2（0x08015464 原位 5 字形渲染）
    - C.Fn 菜单扩容 20 -> 21 项，独立第 21 项 KEY（中/英界面、原生 OFF/ON[/AR]、灰点、橙箭、滚动条、双格式 Flash、复位）
    - 压缩 C.Fn 网格横线 0x0800E750 腾出共享常驻洞（含复位清零 + 可选 RF 0xFE 槽）
    """
    key_max = 2 if anti_replay else 1
    patches: list[tuple[int, bytes, bytes, str]] = []
    addrs: dict[str, int] = {}

    def add_p(addr: int, new_b: bytes, desc: str) -> None:
        patches.append((addr, _orig_slice(orig, addr, len(new_b)), new_b, desc))

    if anti_replay:
        # 抗重放第 3 行白色 "AR" 渲染子程序（x_start=0x5F, y=0x9F，复用 0x08003080 2x 5x7 引擎）
        aar = cm0_flash.Asm(_AR_DRAW_CAVE)
        aar.label("draw_ar_row")
        aar.emit(cm0_flash.t_push(0xF0, lr=True)); aar.emit(cm0_flash.t_sub_sp(12))
        aar.emit(cm0_flash.t_movs_imm(4, 0x5F)); aar.emit(cm0_flash.t_movs_imm(7, 0x9F))
        aar.emit(cm0_flash.t_movs_imm(0, 0)); aar.emit(cm0_flash.t_mvns(0, 0))  # 0xFFFF white
        aar.emit(cm0_flash.t_str_sp(0, 4))
        aar.emit(cm0_flash.t_movs_imm(3, 2)); aar.emit(cm0_flash.t_str_sp(3, 0))
        aar.adr_pc(5, "ar_font"); aar.bl(0x08003080)
        aar.emit(cm0_flash.t_add_sp(12)); aar.emit(cm0_flash.t_pop(0xF0, pc=True))
        aar.align4()
        aar.label("ar_font")
        aar.emit(bytes([row for g, s in zip(_AR_5X7_ROWS, (0x80, 0xFF)) for row in (*g, s)]))
        rar = aar.finish()
        assert len(rar) <= 64, f"ar_draw {len(rar)} > 64"
        add_p(_AR_DRAW_CAVE, rar, "抗重放 UI：C.Fn 右侧第 3 行白色 AR 渲染例程 (0x0800E22C)")

    # 1. 常驻 2x 5x7 KEY 绘制内核（闲置向量表 vec[4..10], vec[16..21], vec[32..34], vec[36..47]）
    font_addr = 0x08003040
    font_bytes = bytes([row for g, s in zip(cm0_flash.KEY_5X7_ROWS, (0x80, 0x80, 0xFF)) for row in (*g, s)])
    add_p(font_addr, font_bytes, "常驻 5x7 KEY 点阵字模")

    a80 = cm0_flash.Asm(0x08003080)
    a80.emit(cm0_flash.t_mov(0, 14)); a80.emit(cm0_flash.t_str_sp(0, 8)); a80.emit(cm0_flash.t_b(a80.here(), 0x08003090))
    a80.label("ret"); a80.emit(cm0_flash.t_ldr_sp(0, 8)); a80.emit(struct.pack("<H", 0x4700))
    r80 = a80.finish()
    assert len(r80) <= 12
    ret80 = a80.labels["ret"]
    add_p(0x08003080, r80, "常驻 KEY 像素循环栈帧跳板")

    a90 = cm0_flash.Asm(0x08003090)
    a90.label("row"); a90.emit(cm0_flash.t_ldrb_imm(0, 5, 0)); a90.emit(cm0_flash.t_cmp_imm(0, 0x80))
    a90.branch("blo", "dr"); a90.branch("bne", ret80)
    a90.emit(cm0_flash.t_subs_imm8(4, 14)); a90.emit(cm0_flash.t_subs_imm8(7, 14))
    a90.emit(cm0_flash.t_adds_imm8(5, 1)); a90.branch("b", "row")
    a90.label("dr"); a90.emit(cm0_flash.t_movs_imm(6, 0x10)); a90.emit(cm0_flash.t_mov(2, 7))
    a90.label("col"); a90.emit(cm0_flash.t_ldrb_imm(0, 5, 0))
    a90.emit(struct.pack("<H", 0x4200 | (6 << 3) | 0)); a90.branch("beq", "sk")
    a90.emit(cm0_flash.t_mov(1, 4)); a90.emit(cm0_flash.t_movs_imm(0, 5)); a90.bl(_FILL)
    a90.label("sk"); a90.emit(cm0_flash.t_subs_imm8(4, 2)); a90.emit(cm0_flash.t_lsrs_imm(6, 6, 1))
    a90.branch("bne", "col")
    a90.emit(cm0_flash.t_adds_imm8(4, 10)); a90.emit(cm0_flash.t_adds_imm8(5, 1))
    a90.emit(cm0_flash.t_adds_imm8(7, 2)); a90.branch("b", "row")
    r90 = a90.finish()
    assert len(r90) <= 48
    add_p(0x08003090, r90, "常驻 2x KEY 点阵绘制主循环")

    ak = cm0_flash.Asm(_DRAW_KEY)
    ak.emit(cm0_flash.t_push(0xF0, lr=True)); ak.emit(cm0_flash.t_sub_sp(12))
    ak.emit(cm0_flash.t_mov(4, 0)); ak.emit(cm0_flash.t_mov(7, 1)); ak.emit(cm0_flash.t_str_sp(2, 4))
    ak.emit(cm0_flash.t_movs_imm(3, 2)); ak.emit(cm0_flash.t_str_sp(3, 0))
    ak.adr_pc(5, font_addr); ak.bl(0x08003080)
    ak.emit(cm0_flash.t_add_sp(12)); ak.emit(cm0_flash.t_pop(0xF0, pc=True))
    rk = ak.finish()
    assert len(rk) <= 28
    add_p(_DRAW_KEY, rk, "常驻 2x KEY 点阵字符入口")

    # 2. 版本号品牌化 V2.7 -> V9.1.2（原位重构 0x08015464..0x080154C0, 92 B）
    # 旋转屏 x 递减向右：'9'(28..34) '.'(25..26) '1'(17..23) '.'(14..15) '2'(6..12)
    av = cm0_flash.Asm(0x08015464)
    av.emit(cm0_flash.t_push(0xF0, lr=True)); av.emit(cm0_flash.t_sub_sp(0x14))
    av.ldr_pc(0, 0x080154C4)  # 0x20000110
    av.emit(cm0_flash.t_ldrb_imm(0, 0, 0)); av.emit(cm0_flash.t_cmp_imm(0, 0)); av.branch("beq", "vdone")
    av.ldr_pc(7, 0x080154C8)  # 0x08016C90 digit src_x table (stride 4)
    av.adr_pc(4, "vtbl")
    av.label("vlp")
    av.emit(cm0_flash.t_ldrb_imm(5, 4, 0)); av.emit(cm0_flash.t_cmp_imm(5, 0)); av.branch("beq", "vdone")
    av.emit(cm0_flash.t_ldrb_imm(0, 4, 1)); av.emit(cm0_flash.t_str_sp(0, 0)); av.emit(cm0_flash.t_adds_imm8(4, 2))
    av.emit(cm0_flash.t_cmp_imm(5, 0xFF)); av.branch("beq", "vdot")
    av.emit(cm0_flash.t_ldrh_reg(1, 7, 5)); av.emit(cm0_flash.t_movs_imm(2, 0x3D))
    av.emit(cm0_flash.t_movs_imm(0, 13)); av.emit(cm0_flash.t_movs_imm(6, 7)); av.emit(cm0_flash.t_movs_imm(5, 10))
    av.branch("b", "vblit")
    av.label("vdot")
    av.emit(cm0_flash.t_movs_imm(1, 0x11)); av.emit(cm0_flash.t_movs_imm(2, 0x2D))
    av.emit(cm0_flash.t_movs_imm(0, 21)); av.emit(cm0_flash.t_movs_imm(6, 2)); av.emit(cm0_flash.t_movs_imm(5, 2))
    av.label("vblit")
    av.emit(cm0_flash.t_str_sp(0, 4)); av.emit(cm0_flash.t_str_sp(6, 8)); av.emit(cm0_flash.t_str_sp(5, 12))
    av.emit(cm0_flash.t_movs_imm(3, 5)); av.emit(cm0_flash.t_movs_imm(0, 4)); av.bl(_BLIT); av.branch("b", "vlp")
    av.label("vdone")
    av.emit(cm0_flash.t_add_sp(0x14)); av.emit(cm0_flash.t_pop(0xF0, pc=True))
    av.align4()
    av.label("vtbl")
    av.emit(bytes([0x24, 28, 0xFF, 25, 0x04, 17, 0xFF, 14, 0x08, 6, 0x00, 0x00]))
    rv = av.finish()
    assert len(rv) <= 92, f"ver912 {len(rv)} > 92"
    add_p(0x08015464, rv, "版本号品牌化：V2.7 -> V9.1.2（完整 5 字形无重叠）")

    # 3. Cave A (0x0800D84C..0x0800D8DB, 144 B): 压缩 8 行箭头清屏 + C.Fn 项 20 核心读写/切换辅助
    ca = cm0_flash.Asm(0x0800D84C)
    ca.bl("clr_arrows")
    ca.emit(cm0_flash.t_b(ca.here(), 0x0800D8DC))
    # clr_arrows: 清屏 8 行光标箭头 (x=0x128, y=0x23..0xCB step 0x18, w=0x10, h=0x14, color=0)
    ca.label("clr_arrows")
    ca.emit(cm0_flash.t_push(0x30, lr=True)); ca.emit(cm0_flash.t_sub_sp(8))
    ca.emit(cm0_flash.t_movs_imm(4, 0x23))
    ca.emit(cm0_flash.t_movs_imm(0, 0x14)); ca.emit(cm0_flash.t_str_sp(0, 0))
    ca.emit(cm0_flash.t_movs_imm(0, 0)); ca.emit(cm0_flash.t_str_sp(0, 4))
    ca.label("ca_lp")
    ca.emit(cm0_flash.t_movs_imm(1, 0xFF)); ca.emit(cm0_flash.t_adds_imm8(1, 0x29))
    ca.emit(cm0_flash.t_mov(2, 4)); ca.emit(cm0_flash.t_movs_imm(3, 0x10)); ca.emit(cm0_flash.t_movs_imm(0, 5))
    ca.bl(_FILL)
    ca.emit(cm0_flash.t_adds_imm8(4, 0x18)); ca.emit(cm0_flash.t_cmp_imm(4, 0xCB)); ca.branch("bls", "ca_lp")
    ca.emit(cm0_flash.t_add_sp(8)); ca.emit(cm0_flash.t_pop(0x30, pc=True))
    # da_rd_r2: 0x0800DA52 读 settings[item] 或 KEY_FLAG -> r2, 顺带执行 ldrb r3,[r4,#6]
    ca.label("da_rd_r2")
    ca.emit(cm0_flash.t_cmp_imm(0, 0x14)); ca.branch("beq", "da_k2")
    ca.emit(cm0_flash.t_ldrb_reg(2, 7, 0)); ca.emit(cm0_flash.t_ldrb_imm(3, 4, 6)); ca.emit(cm0_flash.t_bx_lr())
    ca.label("da_k2")
    ca.ldr_pc(2, "lit_kf"); ca.emit(cm0_flash.t_ldrb_imm(2, 2, 0)); ca.emit(cm0_flash.t_ldrb_imm(3, 4, 6)); ca.emit(cm0_flash.t_bx_lr())
    # da_rd_r0: 0x0800DAFE 读 settings[item] 或 KEY_FLAG -> r0, movs r3,#0x22
    ca.label("da_rd_r0")
    ca.emit(cm0_flash.t_cmp_imm(0, 0x14)); ca.branch("beq", "da_k0")
    ca.emit(cm0_flash.t_ldrb_reg(0, 7, 0)); ca.emit(cm0_flash.t_movs_imm(3, 0x22)); ca.emit(cm0_flash.t_bx_lr())
    ca.label("da_k0")
    ca.ldr_pc(0, "lit_kf"); ca.emit(cm0_flash.t_ldrb_imm(0, 0, 0)); ca.emit(cm0_flash.t_movs_imm(3, 0x22)); ca.emit(cm0_flash.t_bx_lr())
    # db_rd_r2: 0x0800DB78 读 settings[item] 或 KEY_FLAG -> r2, ldrb r3,[r5,#4]
    ca.label("db_rd_r2")
    ca.emit(cm0_flash.t_cmp_imm(0, 0x14)); ca.branch("beq", "db_k2")
    ca.emit(cm0_flash.t_ldrb_reg(2, 4, 0)); ca.emit(cm0_flash.t_ldrb_imm(3, 5, 4)); ca.emit(cm0_flash.t_bx_lr())
    ca.label("db_k2")
    ca.ldr_pc(2, "lit_kf"); ca.emit(cm0_flash.t_ldrb_imm(2, 2, 0)); ca.emit(cm0_flash.t_ldrb_imm(3, 5, 4)); ca.emit(cm0_flash.t_bx_lr())
    # db_pre_sw: 0x0800DBA4 拦截 item==20 -> 调原版干净 OFF/ON (0x0800F308) 并直接返回 0x0800DB68
    ca.label("db_pre_sw")
    ca.emit(cm0_flash.t_cmp_imm(0, 0x14)); ca.branch("beq", "db_key")
    ca.emit(cm0_flash.t_ldrb_reg(1, 4, 0)); ca.emit(cm0_flash.t_strb_imm(1, 5, 4))
    ca.emit(cm0_flash.t_mov(3, 0)); ca.emit(cm0_flash.t_bx_lr())
    ca.label("db_key")
    ca.ldr_pc(1, "lit_kf"); ca.emit(cm0_flash.t_ldrb_imm(1, 1, 0)); ca.emit(cm0_flash.t_strb_imm(1, 5, 4))
    ca.bl(_OFF_ON_PANEL)
    if anti_replay:
        ca.bl(_AR_DRAW_CAVE)
    ca.emit(cm0_flash.t_pop(0x7C, pc=True))  # pop {r2, r3, r4, r5, r6, pc}
    ca.align4()
    ca.label("lit_kf"); ca.word(_KEY_FLAG_ADDR)
    r_ca = ca.finish()
    assert len(r_ca) <= 144, f"caveA {len(r_ca)} > 144"
    add_p(0x0800D84C, r_ca, "C.Fn 项 20 核心读写/面板常驻洞 A (0x0800D84C)")
    clr_arrows = ca.labels["clr_arrows"]

    # 3b. Cave D (0x0800E6D0..0x0800E74B, 124 B): 压缩 5 条 C.Fn 网格竖线 + dec/inc_chk_key & cfn_toggle_key
    cd = cm0_flash.Asm(0x0800E6D0)
    cd.adr_pc(7, "vtbl")
    cd.label("vlp")
    cd.emit(cm0_flash.t_ldrh_imm(0, 7, 0)); cd.emit(cm0_flash.t_cmp_imm(0, 0)); cd.branch("beq", "vdone")
    cd.emit(cm0_flash.t_movs_imm(4, 2)); cd.emit(cm0_flash.t_cmp_imm(0, 0x0C)); cd.branch("bne", "vw2")
    cd.emit(cm0_flash.t_movs_imm(4, 1))
    cd.label("vw2")
    cd.emit(cm0_flash.t_str_sp(0, 0)); cd.emit(cm0_flash.t_movs_imm(0, 0x22)); cd.emit(cm0_flash.t_str_sp(0, 4))
    cd.emit(cm0_flash.t_str_sp(4, 8)); cd.emit(cm0_flash.t_movs_imm(0, 0xBE)); cd.emit(cm0_flash.t_str_sp(0, 12))
    cd.emit(cm0_flash.t_movs_imm(3, 5)); cd.emit(cm0_flash.t_movs_imm(2, 0x31))
    cd.emit(cm0_flash.t_movs_imm(1, 0)); cd.emit(cm0_flash.t_movs_imm(0, 4))
    cd.bl(_BLIT); cd.emit(cm0_flash.t_adds_imm8(7, 2)); cd.branch("b", "vlp")
    cd.label("vdone")
    cd.emit(cm0_flash.t_movs_imm(6, 0x97)); cd.emit(cm0_flash.t_movs_imm(0, 0x39))
    cd.emit(cm0_flash.t_b(cd.here(), 0x0800E750))
    # dec_chk_key / inc_chk_key -> 2 态 (0<->1) 或抗重放 3 态 (0<->1<->2) 切换，共享 pop {r3..r7, pc} 帧!
    if anti_replay:
        cd.label("dec_chk_key")
        cd.emit(cm0_flash.t_cmp_imm(0, 0x14)); cd.branch("beq", "tk_dec")
        cd.emit(cm0_flash.t_movs_imm(3, 0)); cd.ldr_pc(1, "lit_set"); cd.emit(cm0_flash.t_bx_lr())
        cd.label("inc_chk_key")
        cd.emit(cm0_flash.t_ldrb_imm(0, 5, 0x1A)); cd.emit(cm0_flash.t_cmp_imm(0, 0x14)); cd.branch("beq", "tk_inc")
        cd.emit(cm0_flash.t_ldrb_reg(3, 1, 0)); cd.emit(cm0_flash.t_bx_lr())
        cd.label("tk_dec")
        cd.emit(cm0_flash.t_movs_imm(3, 2)); cd.branch("b", "tk_go")  # (val + 2) % 3 == dec!
        cd.label("tk_inc")
        cd.emit(cm0_flash.t_movs_imm(3, 1))                          # (val + 1) % 3 == inc!
        cd.label("tk_go")
        cd.ldr_pc(2, "lit_kf"); cd.emit(cm0_flash.t_ldrb_imm(0, 2, 0))
        cd.emit(cm0_flash.t_adds_reg(0, 0, 3)); cd.emit(cm0_flash.t_cmp_imm(0, 2)); cd.branch("bls", "tk_st")
        cd.emit(cm0_flash.t_subs_imm8(0, 3))
    else:
        cd.label("dec_chk_key")
        cd.emit(cm0_flash.t_cmp_imm(0, 0x14)); cd.branch("beq", "cfn_toggle_key")
        cd.emit(cm0_flash.t_movs_imm(3, 0)); cd.ldr_pc(1, "lit_set"); cd.emit(cm0_flash.t_bx_lr())
        cd.label("inc_chk_key")
        cd.emit(cm0_flash.t_ldrb_imm(0, 5, 0x1A)); cd.emit(cm0_flash.t_cmp_imm(0, 0x14)); cd.branch("beq", "cfn_toggle_key")
        cd.emit(cm0_flash.t_ldrb_reg(3, 1, 0)); cd.emit(cm0_flash.t_bx_lr())
        cd.label("cfn_toggle_key")
        cd.ldr_pc(2, "lit_kf"); cd.emit(cm0_flash.t_ldrb_imm(0, 2, 0))
        cd.emit(cm0_flash.t_cmp_imm(0, 0)); cd.branch("beq", "tk_on")
        cd.emit(cm0_flash.t_movs_imm(0, 0)); cd.branch("b", "tk_st")
        cd.label("tk_on"); cd.emit(cm0_flash.t_movs_imm(0, 1))
    cd.label("tk_st"); cd.emit(cm0_flash.t_strb_imm(0, 2, 0))
    cd.ldr_pc(1, "lit_set"); cd.emit(cm0_flash.t_ldrb_imm(0, 1, 4))
    cd.bl(_SYNC_FN)
    cd.emit(cm0_flash.t_pop(0xF8, pc=True))  # pop {r3, r4, r5, r6, r7, pc}
    cd.align4()
    cd.label("vtbl")
    for vx in (0x139, 0x05, 0x9E, 0xA0, 0x0C, 0):
        cd.emit(struct.pack("<H", vx))
    cd.align4()
    cd.label("lit_kf"); cd.word(_KEY_FLAG_ADDR)
    cd.label("lit_set"); cd.word(0x2000182C)
    r_cd = cd.finish()
    assert len(r_cd) <= 124, f"caveD {len(r_cd)} > 124"
    add_p(0x0800E6D0, r_cd, "压缩 C.Fn 网格竖线与项 20 即时切换洞 D (0x0800E6D0)")

    # 4. Cave B (0x0800D99E..0x0800DA21, 132 B): 复用箭头清屏 + 灰点/Page2绘制/双格式 Flash 存取
    cb = cm0_flash.Asm(0x0800D99E)
    cb.bl(clr_arrows)
    cb.emit(cm0_flash.t_b(cb.here(), 0x0800DA22))
    # dot_chk: 0x0800D964 拦截 item==20 绘灰点
    cb.label("dot_chk")
    cb.emit(cm0_flash.t_cmp_imm(0, 0x14)); cb.branch("bne", "dot_n20")
    cb.ldr_pc(1, "lit_kf"); cb.emit(cm0_flash.t_ldrb_imm(0, 1, 0))
    cb.emit(cm0_flash.t_b(cb.here(), 0x0800D974))
    cb.label("dot_n20")
    cb.emit(cm0_flash.t_cmp_imm(0, 2)); cb.branch("bne", "dot_sk")
    cb.emit(cm0_flash.t_b(cb.here(), 0x0800D968))
    cb.label("dot_sk")
    cb.emit(cm0_flash.t_b(cb.here(), 0x0800D996))
    # cfn_page2_key: 0x0800E87C 当 page==2 时在第 5 行 (x=280, y=135) 绘白色 KEY（中/英共用）
    cb.label("cfn_page2_key")
    cb.emit(cm0_flash.t_strb_imm(4, 7, 0))
    cb.emit(cm0_flash.t_cmp_imm(4, 2)); cb.branch("beq", "p2_draw")
    cb.emit(cm0_flash.t_ldrb_imm(0, 6, 0)); cb.emit(cm0_flash.t_bx_lr())
    cb.label("p2_draw")
    cb.emit(cm0_flash.t_push(0x0E, lr=True))  # push {r1, r2, r3, lr}
    cb.emit(cm0_flash.t_movs_imm(0, 140)); cb.emit(cm0_flash.t_lsls_imm(0, 0, 1))
    cb.emit(cm0_flash.t_movs_imm(1, 135)); cb.emit(cm0_flash.t_movs_imm(2, 0)); cb.emit(cm0_flash.t_mvns(2, 2))
    cb.bl(_DRAW_KEY)
    cb.emit(cm0_flash.t_ldrb_imm(0, 6, 0)); cb.emit(cm0_flash.t_pop(0x0E, pc=True))
    # flash_pack_key: 0x080056C2 将 KEY_FLAG 写入 44B 主记录 buf[0x14]
    cb.label("flash_pack_key")
    cb.emit(cm0_flash.t_movs_imm(5, 0)); cb.ldr_pc(2, "lit_kf"); cb.emit(cm0_flash.t_ldrb_imm(2, 2, 0))
    cb.emit(cm0_flash.t_strb_imm(2, 0, 0x14)); cb.emit(cm0_flash.t_bx_lr())
    # flash_load_key: 0x08013E72 从 44B 主记录 buf[0x14] 载入 KEY_FLAG (<=key_max)
    cb.label("flash_load_key")
    cb.emit(cm0_flash.t_ldrb_imm(0, 4, 0x14)); cb.emit(cm0_flash.t_cmp_imm(0, key_max)); cb.branch("bls", "fl_ok")
    cb.emit(cm0_flash.t_movs_imm(0, 0))
    cb.label("fl_ok"); cb.ldr_pc(1, "lit_kf"); cb.emit(cm0_flash.t_strb_imm(0, 1, 0))
    cb.emit(cm0_flash.t_ldrb_imm(0, 4, 0x15)); cb.emit(cm0_flash.t_strb_imm(0, 2, 0xA)); cb.emit(cm0_flash.t_bx_lr())
    # legacy_pack_key: 0x0801504E 将 KEY_FLAG 写入兼容记录 buf1880[0x13] 并计入校验和 r3
    cb.label("legacy_pack_key")
    cb.emit(cm0_flash.t_movs_imm(4, 0)); cb.ldr_pc(2, "lit_kf"); cb.emit(cm0_flash.t_ldrb_imm(2, 2, 0))
    cb.emit(cm0_flash.t_strb_imm(2, 0, 0x13)); cb.emit(cm0_flash.t_adds_reg(3, 2, 3)); cb.emit(cm0_flash.t_bx_lr())
    # legacy_load_key: 0x0800FC3C 从兼容记录 buf1880[0x13] 载入 KEY_FLAG (<=key_max)
    cb.label("legacy_load_key")
    cb.emit(cm0_flash.t_ldrb_imm(2, 3, 0x13)); cb.emit(cm0_flash.t_cmp_imm(2, key_max)); cb.branch("bls", "ll_ok")
    cb.emit(cm0_flash.t_movs_imm(2, 0))
    cb.label("ll_ok"); cb.ldr_pc(5, "lit_kf"); cb.emit(cm0_flash.t_strb_imm(2, 5, 0))
    cb.emit(cm0_flash.t_ldrb_imm(2, 3, 0x14)); cb.emit(cm0_flash.t_strb_imm(2, 6, 0xA)); cb.emit(cm0_flash.t_bx_lr())
    cb.align4()
    cb.label("lit_kf"); cb.word(_KEY_FLAG_ADDR)
    r_cb = cb.finish()
    assert len(r_cb) <= 132, f"caveB {len(r_cb)} > 132"
    add_p(0x0800D99E, r_cb, "C.Fn 项 20 灰点/第 3 页绘制/双格式 Flash 持久化洞 B (0x0800D99E)")

    # 5. Cave C (0x0800E750..0x0800E7E9, 152 B): 压缩 7 条 C.Fn 网格横线 + 恢复出厂清零 + 预留 84 B RF 0xFE 槽
    cc = cm0_flash.Asm(0x0800E750)
    cc.emit(cm0_flash.t_mov(7, 0))  # y = 0x39
    cc.label("hlp")
    cc.emit(cm0_flash.t_movs_imm(0, 0xA2)); cc.emit(cm0_flash.t_str_sp(0, 0))
    cc.emit(cm0_flash.t_str_sp(7, 4)); cc.emit(cm0_flash.t_str_sp(6, 8)); cc.emit(cm0_flash.t_str_sp(4, 12))
    cc.emit(cm0_flash.t_movs_imm(3, 5)); cc.emit(cm0_flash.t_movs_imm(2, 0xED))
    cc.emit(cm0_flash.t_movs_imm(1, 0xA9)); cc.emit(cm0_flash.t_movs_imm(0, 4))
    cc.bl(_BLIT)
    cc.emit(cm0_flash.t_adds_imm8(7, 0x18)); cc.emit(cm0_flash.t_cmp_imm(7, 0xC9)); cc.branch("bls", "hlp")
    cc.emit(cm0_flash.t_b(cc.here(), 0x0800E7EA))
    # factory_reset_key: 0x08005DD0 清零 32B OD11 + KEY_FLAG，再完成原 [0x200001D9]=r2
    cc.label("factory_reset_key")
    cc.ldr_pc(1, "lit_od"); cc.emit(cm0_flash.t_movs_imm(3, 32))
    cc.label("fr_lp")
    cc.emit(cm0_flash.t_strb_reg(0, 1, 3)); cc.emit(cm0_flash.t_subs_imm8(3, 1)); cc.branch("bpl", "fr_lp")
    cc.ldr_pc(0, "lit_1d9"); cc.emit(cm0_flash.t_strb_imm(2, 0, 0)); cc.emit(cm0_flash.t_bx_lr())
    cc.align4()
    cc.label("lit_od"); cc.word(_OD11_BASE)
    cc.label("lit_1d9"); cc.word(0x200001D9)
    r_cc = cc.finish()
    assert len(r_cc) <= 68, f"caveC_base {len(r_cc)} > 68"
    add_p(0x0800E750, r_cc, "压缩 C.Fn 网格横线与恢复出厂清零 KEY/OD11 洞 C (0x0800E750)")
    addrs["caveC_free"] = (0x0800E750 + len(r_cc) + 3) & ~3
    addrs["caveC_end"] = 0x0800E7EA

    # 6. 所有常驻钩子点
    add_p(0x08005944, b"\x14\x20", "C.Fn DEC 导航扩容 20 -> 21 (0 -> 20)")
    add_p(0x0800C980, b"\x14\x28", "C.Fn INC 导航扩容 20 -> 21 (19 -> 20 -> 0)")
    add_p(0x0800591C, cm0_flash.t_bl(0x0800591C, cd.labels["dec_chk_key"]), "C.Fn DEC 项 20 (KEY) 即时切换与 SYNC 刷新")
    add_p(0x0800C952, cm0_flash.t_bl(0x0800C952, cd.labels["inc_chk_key"]), "C.Fn INC 项 20 (KEY) 即时切换与 SYNC 刷新")
    add_p(0x0800D964, cm0_flash.t_b(0x0800D964, cb.labels["dot_chk"]) + b"\x00\xbf", "C.Fn 项 20 导航灰点渲染")
    add_p(0x0800DA52, cm0_flash.t_bl(0x0800DA52, ca.labels["da_rd_r2"]), "C.Fn 编辑箭头读取项 20 状态")
    add_p(0x0800DAFE, cm0_flash.t_bl(0x0800DAFE, ca.labels["da_rd_r0"]), "C.Fn 编辑箭头定位项 20 (OFF/ON)")
    add_p(0x0800DB78, cm0_flash.t_bl(0x0800DB78, ca.labels["db_rd_r2"]), "C.Fn 右侧面板缓存校验读取项 20")
    add_p(0x0800DBA4, cm0_flash.t_bl(0x0800DBA4, ca.labels["db_pre_sw"]) + b"\x00\xbf", "C.Fn 右侧面板项 20 绘制原生 OFF/ON (关/开)")
    add_p(0x0800E87C, cm0_flash.t_bl(0x0800E87C, cb.labels["cfn_page2_key"]), "C.Fn 第 3 页第 5 行绘制白色 KEY 标签")
    add_p(0x0800E886, b"\x14\x28", "C.Fn 滚动条底端索引 19 -> 20")
    add_p(0x0800E88A, b"\x02\x34", "C.Fn 滚动条项 20 精确触底 (+2 -> 0xB6, 零回绕)")
    add_p(0x080056C2, cm0_flash.t_bl(0x080056C2, cb.labels["flash_pack_key"]), "主 Flash 打包：将独立 KEY 写入 buf[0x14]")
    add_p(0x08013E72, cm0_flash.t_bl(0x08013E72, cb.labels["flash_load_key"]), "主 Flash 载入：从 buf[0x14] 恢复独立 KEY")
    add_p(0x0801504E, cm0_flash.t_bl(0x0801504E, cb.labels["legacy_pack_key"]), "兼容 Flash 打包：将独立 KEY 写入 buf[0x13]")
    add_p(0x0800FC3C, cm0_flash.t_bl(0x0800FC3C, cb.labels["legacy_load_key"]), "兼容 Flash 载入：从 buf[0x13] 恢复独立 KEY")
    add_p(0x08005DD0, cm0_flash.t_bl(0x08005DD0, cc.labels["factory_reset_key"]), "恢复出厂：清零独立 KEY 与双路 OD11")

    # 7. 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 纯手动双通道安全消费引擎
    nttl_c1, nttl_c2 = native_ttl_rx.build_cm0_nttl_p2400_split(_NTTL_C1_VA, _NTTL_C2_VA, _NTTL_STATE_RAM)
    patches.append((
        0x08010184, bytes.fromhex("04d0854202d0069a9542"),
        native_ttl_rx.build_cm0_rx_hook10(0x08010184, _NTTL_C1_VA),
        "2.4G RX 0xA9 多品牌 Native TTL (0xE0..0xE5) 纯手动双通道安全消费入口钩子",
    ))
    patches.append((
        _NTTL_C1_VA, native_ttl_rx.CM0_DELAY_US_ORIG48[:len(nttl_c1)], nttl_c1,
        f"多品牌 Native TTL RX 洞 #1 @0x{_NTTL_C1_VA:08X} ({len(nttl_c1)}/48 B)",
    ))
    patches.append((
        _NTTL_C2_VA, native_ttl_rx.CM0_DELAY_US_ORIG48[:len(nttl_c2)], nttl_c2,
        f"多品牌 Native TTL RX 洞 #2 @0x{_NTTL_C2_VA:08X} ({len(nttl_c2)}/48 B)",
    ))
    patches.extend(native_ttl_rx.cm0_dup_redirect_patches(_NTTL_DELAY_KEEP, _NTTL_DELAY_CALLERS))

    return patches, addrs


def _build_power_patches(
    orig: bytes, is_1024: bool, is_od11: bool, cave_c_free: int, cave_c_end: int
) -> tuple[list[tuple[int, bytes, bytes, str]], dict[str, int]]:
    """构造 1/1024 解锁与 1.1/1 Path A 满放压榨补丁列表（含 RF 0xA9 0xFE 与 ChA/ChB 显示/t0.1 对齐修复）。"""
    if not is_1024 and not is_od11:
        return [], {}

    patches: list[tuple[int, bytes, bytes, str]] = []
    addrs: dict[str, int] = {}

    def add_p(addr: int, new_b: bytes, desc: str) -> None:
        patches.append((addr, _orig_slice(orig, addr, len(new_b)), new_b, desc))

    # 1. 合并 ChA/ChB cap_pre (0x0801327C + 0x0801332C)，腾出 0x08013330..0x080133A7 (120 B)
    af = cm0_flash.Asm(0x0801332C)
    af.emit(cm0_flash.t_movs_imm(0, 1))
    af.emit(cm0_flash.t_b(af.here(), 0x0801327E))
    add_p(0x0801332C, af.finish(), "cap_pre ChB 跳转统一入口")

    ac = cm0_flash.Asm(0x0801327C)
    ac.emit(cm0_flash.t_movs_imm(0, 0))
    ac.emit(cm0_flash.t_cmp_imm(0, 0))
    ac.branch("bne", "chb")
    ac.ldr_pc(2, "lit_200001D4"); ac.ldr_pc(1, "lit_2000180C")
    ac.branch("b", "got_p")
    ac.label("chb")
    ac.ldr_pc(2, "lit_2000010B"); ac.ldr_pc(1, "lit_20000464")
    ac.label("got_p")
    ac.emit(cm0_flash.t_ldrb_imm(2, 2, 0))
    ac.emit(cm0_flash.t_ldrb_reg(1, 1, 2))
    ac.emit(cm0_flash.t_cmp_imm(1, 0xFF))
    ac.branch("bne", "not_off")
    ac.emit(cm0_flash.t_movs_imm(0, 0))
    ac.emit(cm0_flash.t_bx_lr())
    ac.label("not_off")
    ac.emit(cm0_flash.t_movs_imm(2, 0x5A))
    ac.emit(cm0_flash.t_cmp_reg(1, 2))
    ac.branch("bls", "p_ok")
    ac.emit(cm0_flash.t_mov(1, 2))
    ac.label("p_ok")
    ac.emit(cm0_flash.t_subs_reg(1, 2, 1))
    ac.ldr_pc(2, "lit_2000020A")
    ac.emit(cm0_flash.t_strb_imm(1, 2, 0))
    ac.ldr_pc(2, "lit_2000024E")
    ac.emit(cm0_flash.t_ldrb_reg(2, 2, 0))
    ac.emit(cm0_flash.t_movs_imm(0, 0))
    for bv, bi in ((1, 1), (3, 2), (7, 3)):
        ac.emit(cm0_flash.t_cmp_imm(2, bv))
        ac.branch("bne", f"nb{bv}")
        ac.emit(cm0_flash.t_movs_imm(0, bi))
        ac.branch("b", "bgot")
        ac.label(f"nb{bv}")
    ac.label("bgot")
    ac.ldr_pc(2, "lit_2000182C")
    ac.emit(cm0_flash.t_ldrb_imm(2, 2, 0))
    ac.emit(cm0_flash.t_cmp_imm(2, 1))
    ac.branch("bne", "ct2")
    ac.emit(cm0_flash.t_adds_imm8(0, 4))
    ac.branch("b", "rd_c")
    ac.label("ct2")
    ac.emit(cm0_flash.t_adds_imm8(0, 8))
    ac.label("rd_c")
    ac.emit(cm0_flash.t_lsls_imm(0, 0, 1))
    ac.adr_pc(2, "ptbl")
    ac.emit(cm0_flash.t_ldrh_reg(2, 2, 0))
    ac.emit(cm0_flash.t_lsls_imm(2, 2, 1))
    ac.ldr_pc(0, "lit_08015AA0")
    ac.emit(cm0_flash.t_adds_reg(0, 0, 2))
    ac.emit(cm0_flash.t_lsls_imm(1, 1, 2))
    ac.emit(cm0_flash.t_ldrh_reg(0, 0, 1))
    ac.emit(cm0_flash.t_bx_lr())
    ac.align4()
    for lbl, val in (
        ("200001D4", 0x200001D4), ("2000180C", 0x2000180C), ("2000010B", 0x2000010B),
        ("20000464", 0x20000464), ("2000020A", 0x2000020A), ("2000024E", 0x2000024E),
        ("2000182C", 0x2000182C), ("08015AA0", 0x08015AA0),
    ):
        ac.label("lit_" + lbl); ac.word(val)
    ac.label("ptbl")
    for w in _PULSE_TBL16:
        ac.emit(struct.pack("<H", w))
    if is_od11:
        ac.label("set_od_dirty")
        ac.emit(cm0_flash.t_strb_reg(2, 3, 1))
        ac.emit(cm0_flash.t_movs_imm(2, 1))
        ac.ldr_pc(3, "lit_20000110")
        ac.emit(cm0_flash.t_strb_imm(2, 3, 0))
        ac.emit(cm0_flash.t_pop(0x30, pc=True))
        ac.align4()
        ac.label("lit_20000110"); ac.word(0x20000110)
    r_ac = ac.finish()
    assert len(r_ac) <= 176
    add_p(0x0801327C, r_ac, "统一 cap_pre 查找/1/1024 下限及 OD11 重绘标记")
    ptbl_addr = ac.labels["ptbl"]
    set_od_dirty_addr = ac.labels["set_od_dirty"] if is_od11 else 0

    # 2. 0x08013330 (120 B): ws_lkp + ext_ws + BTE 渲染坐标表
    a330 = cm0_flash.Asm(0x08013330)
    a330.label("ws_lkp")
    a330.emit(cm0_flash.t_cmp_imm(0, 0x5A))
    a330.branch("bhi", "ws_ext")
    a330.emit(cm0_flash.t_movs_imm(3, 0x5A))
    a330.emit(cm0_flash.t_subs_reg(0, 3, 0))
    a330.emit(cm0_flash.t_lsls_imm(0, 0, 1))
    a330.ldr_pc(3, "lit_disp")
    a330.emit(cm0_flash.t_ldrh_reg(0, 3, 0))
    a330.emit(cm0_flash.t_bx_lr())
    a330.label("ws_ext")
    a330.emit(cm0_flash.t_cmp_imm(0, 0x64))
    a330.branch("bls", "ws_ex2")
    a330.emit(cm0_flash.t_movs_imm(0, 0x64))
    a330.label("ws_ex2")
    a330.emit(cm0_flash.t_subs_imm8(0, 0x5B))
    a330.emit(cm0_flash.t_lsls_imm(0, 0, 1))
    a330.adr_pc(3, "ext_ws")
    a330.emit(cm0_flash.t_ldrh_reg(0, 3, 0))
    a330.emit(cm0_flash.t_bx_lr())
    a330.align4()
    a330.label("lit_disp"); a330.word(_DISP_WS_TBL)
    a330.label("ext_ws")
    for w in _EXT_WS:
        a330.emit(struct.pack("<H", w))
    a330.label("shapes")
    a330.emit(_SHAPES)
    a330.emit(_T_1024)
    a330.emit(_T_11)
    r330 = a330.finish()
    assert len(r330) <= 120
    add_p(0x08013330, r330, "2.3..4.4 Ws 扩展功率表与 1/1024 + 1.1/1 渲染表")
    ws_lkp = a330.labels["ws_lkp"]
    ext_ws_addr = a330.labels["ext_ws"]
    shapes_addr = a330.labels["shapes"]
    addrs["ws_lkp"] = ws_lkp

    # 3. 0x08008680 (80 B): 回电显示安全钳位 + 标准分数显示参数表 + scale11 (1.1/1 缩放)
    a680 = cm0_flash.Asm(0x08008680)
    a680.label("ws_sub5a_r0")
    a680.emit(cm0_flash.t_movs_imm(1, 0x5A)); a680.emit(cm0_flash.t_cmp_reg(0, 1))
    a680.branch("bls", "ok1"); a680.emit(cm0_flash.t_mov(0, 1))
    a680.label("ok1")
    a680.emit(cm0_flash.t_subs_reg(0, 1, 0)); a680.emit(cm0_flash.t_movs_imm(1, 10))
    a680.label("ok1_ret"); a680.emit(cm0_flash.t_bx_lr())
    if not is_od11:
        a680.label("ws_sub5a_div")
        a680.emit(cm0_flash.t_push(0, lr=True)); a680.bl("ws_sub5a_r0"); a680.bl(_DIV_SPEC); a680.emit(cm0_flash.t_pop(0, pc=True))
    a680.label("disp_tbl"); a680.emit(_DISP_TBL)
    scale11_addr = a680.here()

    # 4. 0x0800A530..0x0800A60F (224 B): 统一脉宽主查表（含 1/1024 外推 + OD11 校验/清零辅助）
    am = cm0_flash.Asm(0x0800A530)
    am.emit(cm0_flash.t_cmp_imm(0, 0xFF))
    am.branch("bne", "active")
    am.emit(cm0_flash.t_movs_imm(0, 0))
    am.emit(cm0_flash.t_bx_lr())
    am.label("active")
    am.emit(cm0_flash.t_push(0xF0 if is_od11 else 0x70, lr=True))
    am.emit(cm0_flash.t_mov(4, 0))
    if is_od11:
        am.emit(cm0_flash.t_mov(7, 1))
    am.emit(cm0_flash.t_movs_imm(2, 0x5A))
    am.emit(cm0_flash.t_subs_reg(3, 2, 4))
    am.emit(cm0_flash.t_cmp_reg(4, 2))
    am.branch("bls", "dbg_ok")
    am.emit(cm0_flash.t_movs_imm(3, 0))
    am.label("dbg_ok")
    am.ldr_pc(2, "lit_2000020A"); am.emit(cm0_flash.t_strb_imm(3, 2, 0))
    am.ldr_pc(2, "lit_2000024E"); am.emit(cm0_flash.t_ldrb_reg(2, 2, 1))
    am.emit(cm0_flash.t_movs_imm(5, 0))
    for bv, bi in ((1, 1), (3, 2), (7, 3)):
        am.emit(cm0_flash.t_cmp_imm(2, bv))
        am.branch("bne", f"mb{bv}")
        am.emit(cm0_flash.t_movs_imm(5, bi))
        am.branch("b", "mbgot")
        am.label(f"mb{bv}")
    am.label("mbgot")
    am.ldr_pc(2, "lit_2000182C"); am.emit(cm0_flash.t_ldrb_imm(6, 2, 0))
    am.emit(cm0_flash.t_cmp_imm(6, 2))
    am.branch("bls", "ctok")
    am.emit(cm0_flash.t_movs_imm(6, 0))
    am.label("ctok")
    am.emit(cm0_flash.t_lsls_imm(1, 6, 2)); am.emit(cm0_flash.t_adds_reg(1, 1, 5)); am.emit(cm0_flash.t_lsls_imm(1, 1, 1))
    am.ldr_pc(2, "lit_ptbl"); am.emit(cm0_flash.t_ldrh_reg(2, 2, 1)); am.emit(cm0_flash.t_lsls_imm(2, 2, 1))
    am.ldr_pc(5, "lit_08015AA0"); am.emit(cm0_flash.t_adds_reg(5, 5, 2))
    am.emit(cm0_flash.t_cmp_imm(4, 0x5A))
    am.branch("bls", "in_range")
    if is_1024:
        am.emit(cm0_flash.t_cmp_imm(6, 0)); am.branch("beq", "ext_m")
        am.emit(cm0_flash.t_ldrh_imm(0, 5, 2)); am.emit(cm0_flash.t_ldrh_imm(1, 5, 42)); am.branch("b", "do_ext")
        am.label("ext_m"); am.emit(cm0_flash.t_ldrh_imm(0, 5, 0)); am.emit(cm0_flash.t_ldrh_imm(1, 5, 20))
        am.label("do_ext")
        am.emit(cm0_flash.t_subs_reg(1, 1, 0)); am.emit(cm0_flash.t_subs_imm8(4, 0x5A))
        am.emit(cm0_flash.t_cmp_imm(4, 10)); am.branch("bls", "s_ok"); am.emit(cm0_flash.t_movs_imm(4, 10))
        am.label("s_ok")
        am.emit(cm0_flash.t_muls(1, 4)); am.emit(cm0_flash.t_lsrs_imm(1, 1, 4)); am.emit(cm0_flash.t_subs_reg(0, 0, 1))
        am.emit(cm0_flash.t_cmp_imm(0, 30)); am.branch("bhs", "ret_m"); am.emit(cm0_flash.t_movs_imm(0, 30))
        am.label("ret_m"); am.emit(cm0_flash.t_pop(0xF0 if is_od11 else 0x70, pc=True))
    else:
        am.emit(cm0_flash.t_movs_imm(4, 0x5A))
    am.label("in_range")
    am.emit(cm0_flash.t_movs_imm(1, 0x5A)); am.emit(cm0_flash.t_subs_reg(1, 1, 4)); am.emit(cm0_flash.t_lsls_imm(1, 1, 1))
    am.emit(cm0_flash.t_cmp_imm(6, 0)); am.branch("beq", "rd_m")
    am.emit(cm0_flash.t_lsls_imm(1, 1, 1)); am.emit(cm0_flash.t_adds_imm8(1, 2))
    am.label("rd_m")
    am.emit(cm0_flash.t_ldrh_reg(0, 5, 1))
    if is_od11:
        am.bl(scale11_addr)
    am.emit(cm0_flash.t_pop(0xF0 if is_od11 else 0x70, pc=True))
    if is_od11:
        am.label("od_chk")
        am.ldr_pc(2, "lit_od"); am.emit(cm0_flash.t_cmp_imm(0, 0)); am.branch("beq", "od_a")
        am.emit(cm0_flash.t_adds_imm8(2, 16)); am.ldr_pc(1, "lit_grpb"); am.branch("b", "od_r")
        am.label("od_a"); am.ldr_pc(1, "lit_grpa")
        am.label("od_r"); am.emit(cm0_flash.t_ldrb_imm(1, 1, 0)); am.emit(cm0_flash.t_ldrb_reg(0, 2, 1)); am.emit(cm0_flash.t_bx_lr())
        am.label("od_clr_both")
        am.emit(cm0_flash.t_movs_imm(3, 0)); am.ldr_pc(2, "lit_od")
        am.ldr_pc(0, "lit_grpa"); am.emit(cm0_flash.t_ldrb_imm(0, 0, 0)); am.emit(cm0_flash.t_strb_reg(3, 2, 0))
        am.emit(cm0_flash.t_adds_imm8(2, 16))
        am.ldr_pc(0, "lit_grpb"); am.emit(cm0_flash.t_ldrb_imm(0, 0, 0)); am.emit(cm0_flash.t_strb_reg(3, 2, 0))
        am.emit(cm0_flash.t_bx_lr())
    am.align4()
    am.label("lit_2000020A"); am.word(0x2000020A); am.label("lit_2000024E"); am.word(0x2000024E)
    am.label("lit_2000182C"); am.word(0x2000182C); am.label("lit_ptbl"); am.word(ptbl_addr); am.label("lit_08015AA0"); am.word(0x08015AA0)
    if is_od11:
        am.label("lit_od"); am.word(_OD11_BASE)
        am.label("lit_grpa"); am.word(0x200001D4)
        am.label("lit_grpb"); am.word(0x2000010B)
    r_am = am.finish()
    assert len(r_am) <= (224 if is_od11 else 172)
    add_p(0x0800A530, r_am, "重构脉宽表函数 0x0800A530（1/1024 安全外推与 OD11 独立满放档）")
    od_chk_addr = am.labels["od_chk"] if is_od11 else 0
    od_clr_addr = am.labels["od_clr_both"] if is_od11 else 0

    if is_od11:
        # r0=pulse, r4=pwr, r7=is_chb (0=ChA, 1=ChB) -> r0 (仅 pwr==0 且 OD11==1 时放大 13/8)
        a680.emit(cm0_flash.t_cmp_imm(4, 0)); a680.branch("bne", "ok1_ret")
        a680.emit(cm0_flash.t_push(0x01, lr=True)); a680.emit(cm0_flash.t_mov(0, 7))
        a680.bl(od_chk_addr); a680.emit(cm0_flash.t_cmp_imm(0, 0))
        a680.emit(cm0_flash.t_pop(0x01, pc=False)); a680.branch("beq", "s11_pop")
        a680.emit(cm0_flash.t_movs_imm(1, 13)); a680.emit(cm0_flash.t_muls(0, 1)); a680.emit(cm0_flash.t_lsrs_imm(0, 0, 3))
        a680.label("s11_pop"); a680.emit(cm0_flash.t_pop(0x00, pc=True))
    r680 = a680.finish()
    assert len(r680) <= 80
    add_p(0x08008680, r680, "0x08008680 回电钳位/显示参数表与 scale11")
    ws_sub5a_r0 = a680.labels["ws_sub5a_r0"]
    disp_tbl_addr = a680.labels["disp_tbl"]
    if not is_od11:
        addrs["ws_sub5a_div"] = a680.labels["ws_sub5a_div"]

    # 5. 0x0801210C..0x08012135: pulse_lkp 对接 0x0800A530
    ap = cm0_flash.Asm(0x0801210C)
    ap.emit(cm0_flash.t_push(0x10, lr=True))
    ap.emit(cm0_flash.t_cmp_imm(2, 0xFF)); ap.branch("bne", "go")
    ap.emit(cm0_flash.t_movs_imm(0, 0)); ap.emit(cm0_flash.t_pop(0x10, pc=True))
    ap.label("go")
    ap.emit(cm0_flash.t_mov(4, 1)); ap.emit(cm0_flash.t_mov(0, 2)); ap.emit(cm0_flash.t_mov(1, 3))
    ap.bl(0x0800A530)
    ap.emit(cm0_flash.t_mov(1, 4)); ap.ldr_pc(4, "lit_24e"); ap.emit(cm0_flash.t_b(ap.here(), 0x08012136))
    ap.align4(); ap.label("lit_24e"); ap.word(0x2000024E)
    r_ap = ap.finish()
    assert len(r_ap) <= 42
    add_p(0x0801210C, r_ap, "电压补偿脉宽 0x0801210C 对接 0x0800A530")

    # 6. 0x080081EA (80 B): 公共查表读取内核 tbl_read (+ ws_sub5a_div when is_od11)
    a1ea = cm0_flash.Asm(0x080081EA)
    a1ea.emit(cm0_flash.t_cmp_imm(4, 0x5A)); a1ea.branch("bls", "in_r")
    if is_1024:
        a1ea.emit(cm0_flash.t_cmp_imm(6, 0)); a1ea.branch("beq", "tx_m")
        a1ea.emit(cm0_flash.t_ldrh_imm(0, 5, 2)); a1ea.emit(cm0_flash.t_ldrh_imm(1, 5, 42)); a1ea.branch("b", "tx_c")
        a1ea.label("tx_m"); a1ea.emit(cm0_flash.t_ldrh_imm(0, 5, 0)); a1ea.emit(cm0_flash.t_ldrh_imm(1, 5, 20))
        a1ea.label("tx_c"); a1ea.emit(cm0_flash.t_subs_reg(1, 1, 0)); a1ea.emit(cm0_flash.t_subs_imm8(4, 0x5A))
        a1ea.emit(cm0_flash.t_cmp_imm(4, 10)); a1ea.branch("bls", "ts_ok"); a1ea.emit(cm0_flash.t_movs_imm(4, 10))
        a1ea.label("ts_ok"); a1ea.emit(cm0_flash.t_muls(1, 4)); a1ea.emit(cm0_flash.t_lsrs_imm(1, 1, 4)); a1ea.emit(cm0_flash.t_subs_reg(0, 0, 1))
        a1ea.emit(cm0_flash.t_cmp_imm(0, 30)); a1ea.branch("bhs", "tr1"); a1ea.emit(cm0_flash.t_movs_imm(0, 30))
        a1ea.label("tr1"); a1ea.emit(cm0_flash.t_bx_lr())
    else:
        a1ea.emit(cm0_flash.t_movs_imm(4, 0x5A))
    a1ea.label("in_r")
    a1ea.emit(cm0_flash.t_movs_imm(1, 0x5A)); a1ea.emit(cm0_flash.t_subs_reg(1, 1, 4)); a1ea.emit(cm0_flash.t_lsls_imm(1, 1, 1))
    a1ea.emit(cm0_flash.t_cmp_imm(6, 0)); a1ea.branch("beq", "trd"); a1ea.emit(cm0_flash.t_lsls_imm(1, 1, 1)); a1ea.emit(cm0_flash.t_adds_imm8(1, 2))
    a1ea.label("trd"); a1ea.emit(cm0_flash.t_ldrh_reg(0, 5, 1))
    if is_od11:
        a1ea.emit(cm0_flash.t_b(a1ea.here(), scale11_addr))
        a1ea.label("ws_sub5a_div")
        a1ea.emit(cm0_flash.t_push(0, lr=True)); a1ea.bl(ws_sub5a_r0); a1ea.bl(_DIV_SPEC); a1ea.emit(cm0_flash.t_pop(0, pc=True))
    else:
        a1ea.emit(cm0_flash.t_bx_lr())
    r1ea = a1ea.finish()
    assert len(r1ea) <= 80
    if is_od11:
        addrs["ws_sub5a_div"] = a1ea.labels["ws_sub5a_div"]
    ws_sub5a_div = addrs["ws_sub5a_div"]
    add_p(0x080081EA, r1ea, "0x080081EA 公共脉冲表外推/OD11 缩放读取")

    # 7. 0x080060AA (166 B): ChB t0.1 (原 0x08005FC4, r1=1 -> ChB) + ext_fit (修复 ChA/ChB OD11 通道对齐!)
    at = cm0_flash.Asm(0x080060AA)
    at.emit(cm0_flash.t_mov(0, 4)); at.emit(cm0_flash.t_movs_imm(1, 1)); at.bl("t01_fn")
    at.emit(cm0_flash.t_mov(5, 0)); at.emit(cm0_flash.t_b(at.here(), 0x08006150))
    at.label("t01_fn"); at.emit(cm0_flash.t_push(0xF0 if is_od11 else 0x70, lr=True))
    at.emit(cm0_flash.t_mov(4, 0)); at.emit(cm0_flash.t_mov(7 if is_od11 else 5, 1))
    at.emit(cm0_flash.t_movs_imm(2, 0x5A)); at.emit(cm0_flash.t_subs_reg(3, 2, 4)); at.emit(cm0_flash.t_cmp_reg(4, 2))
    at.branch("bls", "d_ok"); at.emit(cm0_flash.t_movs_imm(3, 0))
    at.label("d_ok"); at.ldr_pc(2, "lit_20A"); at.emit(cm0_flash.t_strb_imm(3, 2, 0))
    at.ldr_pc(0, "lit_1E5"); at.emit(cm0_flash.t_ldrb_imm(0, 0, 0)); at.emit(cm0_flash.t_movs_imm(3, 3)); at.emit(cm0_flash.t_ands(0, 3))
    at.emit(cm0_flash.t_movs_imm(6, 0)); at.emit(cm0_flash.t_cmp_imm(0, 1)); at.branch("bne", "got_ct")
    at.ldr_pc(0, "lit_182C"); at.emit(cm0_flash.t_ldrb_imm(6, 0, 0)); at.emit(cm0_flash.t_cmp_imm(6, 2))
    at.branch("bls", "got_ct"); at.emit(cm0_flash.t_movs_imm(6, 0))
    at.label("got_ct"); at.ldr_pc(2, "lit_24E"); at.emit(cm0_flash.t_ldrb_reg(2, 2, 7 if is_od11 else 5)); at.emit(cm0_flash.t_movs_imm(5, 0))
    for bv, bi in ((1, 1), (3, 2), (7, 3)):
        at.emit(cm0_flash.t_cmp_imm(2, bv)); at.branch("bne", f"tb{bv}")
        at.emit(cm0_flash.t_movs_imm(5, bi)); at.branch("b", "tb_ok"); at.label(f"tb{bv}")
    at.label("tb_ok")
    at.emit(cm0_flash.t_lsls_imm(1, 6, 2)); at.emit(cm0_flash.t_adds_reg(1, 1, 5)); at.emit(cm0_flash.t_lsls_imm(1, 1, 1))
    at.ldr_pc(2, "lit_ptbl"); at.emit(cm0_flash.t_ldrh_reg(2, 2, 1)); at.emit(cm0_flash.t_lsls_imm(2, 2, 1))
    at.ldr_pc(5, "lit_5AA0"); at.emit(cm0_flash.t_adds_reg(5, 5, 2))
    at.bl(0x080081EA); at.emit(cm0_flash.t_pop(0xF0 if is_od11 else 0x70, pc=True))
    at.label("ext_fit")
    at.emit(cm0_flash.t_mov(2, 0)); at.ldr_pc(1, "lit_ext"); at.emit(cm0_flash.t_movs_imm(0, 0x5B))
    at.label("ef_lp"); at.emit(cm0_flash.t_ldrh_imm(3, 1, 0)); at.emit(cm0_flash.t_cmp_reg(3, 2)); at.branch("bls", "ef_ret")
    at.emit(cm0_flash.t_adds_imm8(1, 2)); at.emit(cm0_flash.t_adds_imm8(0, 1))
    at.emit(cm0_flash.t_cmp_imm(0, 0x64)); at.branch("bls", "ef_lp")
    at.emit(cm0_flash.t_movs_imm(0, 0xFF)); at.label("ef_ret"); at.emit(cm0_flash.t_bx_lr())
    at.align4()
    for lbl, val in (
        ("20A", 0x2000020A), ("1E5", 0x200001E5), ("182C", 0x2000182C),
        ("24E", 0x2000024E), ("ptbl", ptbl_addr), ("5AA0", 0x08015AA0), ("ext", ext_ws_addr),
    ):
        at.label("lit_" + lbl); at.word(val)
    r_at = at.finish()
    assert len(r_at) <= 166
    add_p(0x080060AA, r_at, "ChB t0.1 与 2.3..4.4 Ws 扩展二分辅助（对齐 OD11 通道）")
    t01_fn = at.labels["t01_fn"]
    ext_fit = at.labels["ext_fit"]
    addrs["t01_fn"] = t01_fn

    # 8. 0x080064E4 (166 B): ChA t0.1 (原 0x080063F4, r1=0 -> ChA) + draw_spec_frac + disp_sw_helper
    # 注意旋转屏坐标：0x08007EF4 = ChB(右半屏 x_shift=0, od_ch=1), 0x0800838C = ChA(左半屏 x_shift=172, od_ch=0)
    atb = cm0_flash.Asm(0x080064E4)
    atb.emit(cm0_flash.t_mov(0, 4)); atb.emit(cm0_flash.t_movs_imm(1, 0)); atb.bl(t01_fn)
    atb.emit(cm0_flash.t_mov(5, 0)); atb.emit(cm0_flash.t_b(atb.here(), 0x0800658A))
    atb.align4(); atb.label("draw_spec_frac")
    atb.emit(cm0_flash.t_push(0xF0, lr=True)); atb.emit(cm0_flash.t_sub_sp(16)); atb.emit(cm0_flash.t_mov(5, 0))
    atb.ldr_pc(4, "lit_shp"); atb.emit(cm0_flash.t_movs_imm(0, 16)); atb.emit(cm0_flash.t_cmp_imm(1, 0))
    atb.branch("beq", "go_s"); atb.emit(cm0_flash.t_movs_imm(0, 36))
    atb.label("go_s"); atb.emit(cm0_flash.t_adds_reg(4, 4, 0))
    atb.label("glp"); atb.emit(cm0_flash.t_ldrb_imm(6, 4, 0)); atb.emit(cm0_flash.t_cmp_imm(6, 0xFF)); atb.branch("beq", "gdone")
    atb.emit(cm0_flash.t_ldrb_imm(1, 4, 1)); atb.emit(cm0_flash.t_adds_imm8(1, 60)); atb.emit(cm0_flash.t_ldrb_imm(7, 4, 2))
    atb.emit(cm0_flash.t_cmp_imm(5, 0)); atb.branch("beq", "dxa"); atb.emit(cm0_flash.t_adds_imm8(7, 172))
    atb.label("dxa"); atb.emit(cm0_flash.t_str_sp(7, 0)); atb.emit(cm0_flash.t_adds_imm8(4, 3)); atb.ldr_pc(0, "lit_shp")
    atb.emit(cm0_flash.t_lsls_imm(6, 6, 2)); atb.emit(cm0_flash.t_adds_reg(6, 0, 6)); atb.emit(cm0_flash.t_ldrb_imm(2, 6, 0))
    atb.emit(cm0_flash.t_cmp_imm(5, 0)); atb.branch("beq", "sya"); atb.emit(cm0_flash.t_cmp_imm(2, 0))
    atb.branch("bne", "s22"); atb.emit(cm0_flash.t_adds_imm8(2, 9))
    atb.label("s22"); atb.emit(cm0_flash.t_adds_imm8(2, 22))
    atb.label("sya")
    atb.emit(cm0_flash.t_ldrb_imm(0, 6, 1)); atb.emit(cm0_flash.t_str_sp(0, 4))
    atb.emit(cm0_flash.t_ldrb_imm(0, 6, 2)); atb.emit(cm0_flash.t_str_sp(0, 8))
    atb.emit(cm0_flash.t_ldrb_imm(0, 6, 3)); atb.emit(cm0_flash.t_str_sp(0, 12))
    atb.emit(cm0_flash.t_movs_imm(3, 5)); atb.emit(cm0_flash.t_movs_imm(0, 6)); atb.bl(_BLIT); atb.branch("b", "glp")
    atb.label("gdone"); atb.emit(cm0_flash.t_add_sp(16)); atb.emit(cm0_flash.t_pop(0xF0, pc=True))
    atb.label("disp_sw_helper")
    atb.emit(cm0_flash.t_push(0x10, lr=True))
    if is_od11:
        atb.emit(cm0_flash.t_mov(4, 0))
    atb.emit(cm0_flash.t_uxtb(1, 1))
    if is_1024:
        atb.emit(cm0_flash.t_cmp_imm(1, 0)); atb.branch("bne", "n1024")
        atb.bl("draw_spec_frac")
        atb.emit(cm0_flash.t_movs_imm(0, 0)); atb.emit(cm0_flash.t_pop(0x10, pc=True))
        atb.label("n1024")
    max_q = 10 if is_1024 else 9
    atb.emit(cm0_flash.t_cmp_imm(1, max_q)); atb.branch("bne", "tbl")
    if is_od11:
        atb.emit(cm0_flash.t_uxtb(2, 2)); atb.emit(cm0_flash.t_cmp_imm(2, 0)); atb.branch("bne", "tbl")
        # r4=0 (0x08007EF4=ChB 右半屏) -> od_chk(1); r4=1 (0x0800838C=ChA 左半屏) -> od_chk(0)!
        atb.emit(cm0_flash.t_movs_imm(0, 1)); atb.emit(cm0_flash.t_eors(0, 4)); atb.bl(od_chk_addr)
        atb.emit(cm0_flash.t_cmp_imm(0, 0)); atb.branch("bne", "do_11")
        atb.emit(cm0_flash.t_movs_imm(0, 11)); atb.emit(cm0_flash.t_pop(0x10, pc=True))
        atb.label("do_11")
        atb.emit(cm0_flash.t_mov(0, 4)); atb.emit(cm0_flash.t_movs_imm(1, 1)); atb.bl("draw_spec_frac")
        atb.emit(cm0_flash.t_movs_imm(0, 1)); atb.emit(cm0_flash.t_pop(0x10, pc=True))
    atb.label("tbl"); atb.emit(cm0_flash.t_mov(0, 1))
    if not is_1024:
        atb.emit(cm0_flash.t_adds_imm8(0, 1))
    atb.emit(cm0_flash.t_adds_imm8(0, 1)); atb.emit(cm0_flash.t_pop(0x10, pc=True))
    atb.align4(); atb.label("lit_shp"); atb.word(shapes_addr)
    r_atb = atb.finish()
    assert len(r_atb) <= 166, f"atb {len(r_atb)} > 166"
    add_p(0x080064E4, r_atb, "ChA t0.1 与 1/1024 + 1.1/1 分数渲染器（修复 ChA/ChB OD11 对齐）")
    disp_sw_helper = atb.labels["disp_sw_helper"]

    # 9. dispB (0x08007EF4 -> 0x0800802C, x_shift=0) & dispA (0x0800838C -> 0x080084BE, x_shift=172)
    for sw_addr, x_side, rem_off, b_rem, b_exit, b_mid, lit_slot in (
        (0x0800802C, 0, 0x1C, 0x080082A2, 0x08008360, 0x0800805C, 0x0800811C),
        (0x080084BE, 1, 0x18, 0x08008744, 0x08008800, 0x080084EE, 0x080085B0),
    ):
        add_p(lit_slot, struct.pack("<I", disp_tbl_addr), f"Ch{'A' if x_side else 'B'} disp_tbl 字面量")
        asw = cm0_flash.Asm(sw_addr)
        asw.emit(cm0_flash.t_movs_imm(0, x_side)); asw.emit(cm0_flash.t_mov(1, 5)); asw.emit(cm0_flash.t_ldr_sp(2, rem_off))
        asw.bl(disp_sw_helper)
        asw.emit(cm0_flash.t_cmp_imm(0, 0)); asw.branch("bne", "chk1"); asw.emit(cm0_flash.t_b(asw.here(), b_rem))
        asw.label("chk1"); asw.emit(cm0_flash.t_cmp_imm(0, 1)); asw.branch("bne", "do_tbl"); asw.emit(cm0_flash.t_b(asw.here(), b_exit))
        asw.label("do_tbl"); asw.emit(cm0_flash.t_subs_imm8(0, 2)); asw.emit(cm0_flash.t_lsls_imm(1, 0, 1)); asw.emit(cm0_flash.t_adds_reg(0, 0, 1))
        asw.ldr_pc(3, lit_slot)
        asw.emit(cm0_flash.t_ldrb_reg(5, 3, 0)); asw.emit(cm0_flash.t_adds_imm8(0, 1))
        asw.emit(cm0_flash.t_ldrb_reg(4, 3, 0)); asw.emit(cm0_flash.t_adds_imm8(0, 1))
        asw.emit(cm0_flash.t_ldrb_reg(6, 3, 0)); asw.emit(cm0_flash.t_b(asw.here(), b_mid))
        r_sw = asw.finish()
        assert len(r_sw) <= 48
        add_p(sw_addr, r_sw, f"Ch{'A' if x_side else 'B'} Fraction 档位渲染开关")

    # 10. 1.1/1 独立额外步进 (0x0800E428 增 / 0x0800E4B4 减) + Preset 同步清 OD11 + RF 0xA9 (cmd=0xBC) 0xFE
    if is_od11:
        max_p = 0x64 if is_1024 else 0x5A
        aeb = cm0_flash.Asm(0x0800E4B4)
        aeb.emit(cm0_flash.t_movs_imm(2, 1))
        aeb.label("step"); aeb.emit(cm0_flash.t_push(0x30, lr=True))
        aeb.ldr_pc(3, "lit_1d0"); aeb.emit(cm0_flash.t_ldrb_imm(4, 3, 0x15))
        aeb.emit(cm0_flash.t_lsls_imm(4, 4, 30)); aeb.emit(cm0_flash.t_lsrs_imm(4, 4, 30))
        aeb.emit(cm0_flash.t_cmp_imm(4, 1)); aeb.branch("bne", "ret")
        aeb.emit(cm0_flash.t_ldrb_reg(4, 0, 1)); aeb.emit(cm0_flash.t_cmp_imm(4, 0xFF)); aeb.branch("beq", "ret")
        aeb.emit(cm0_flash.t_ldrh_imm(3, 3, 0x26))
        aeb.emit(cm0_flash.t_movs_imm(5, 1)); aeb.emit(cm0_flash.t_cmp_imm(3, 0x80)); aeb.branch("bne", "s_ok"); aeb.emit(cm0_flash.t_movs_imm(5, 10))
        aeb.label("s_ok")
        aeb.emit(cm0_flash.t_lsls_imm(3, 0, 19)); aeb.ldr_pc(3, "lit_od"); aeb.branch("bmi", "to_do"); aeb.emit(cm0_flash.t_adds_imm8(3, 16))
        aeb.label("to_do"); aeb.emit(cm0_flash.t_b(aeb.here(), 0x0800E42C))
        aeb.label("st_ret"); aeb.emit(cm0_flash.t_strb_reg(4, 0, 1))
        aeb.label("ret"); aeb.emit(cm0_flash.t_pop(0x30, pc=True))
        aeb.align4(); aeb.label("lit_1d0"); aeb.word(0x200001D0); aeb.label("lit_od"); aeb.word(_OD11_BASE)
        r_aeb = aeb.finish()
        assert len(r_aeb) <= 56

        ae2 = cm0_flash.Asm(0x0800E428)
        ae2.emit(cm0_flash.t_movs_imm(2, 0)); ae2.emit(cm0_flash.t_b(ae2.here(), aeb.labels["step"]))
        ae2.emit(cm0_flash.t_cmp_imm(4, 0)); ae2.branch("bne", "nz")
        ae2.emit(cm0_flash.t_cmp_imm(2, 0)); ae2.branch("bne", "z_dec")
        ae2.emit(cm0_flash.t_movs_imm(2, 1))
        ae2.label("od_ret"); ae2.bl(set_od_dirty_addr)
        ae2.label("z_dec")
        ae2.emit(cm0_flash.t_ldrb_reg(4, 3, 1)); ae2.emit(cm0_flash.t_cmp_imm(4, 0)); ae2.branch("beq", "add_s")
        ae2.emit(cm0_flash.t_movs_imm(2, 0)); ae2.branch("b", "od_ret")
        ae2.label("nz"); ae2.emit(cm0_flash.t_cmp_imm(2, 0)); ae2.branch("beq", "do_inc")
        ae2.emit(cm0_flash.t_movs_imm(2, 0)); ae2.emit(cm0_flash.t_strb_reg(2, 3, 1))
        ae2.label("add_s"); ae2.emit(cm0_flash.t_adds_reg(4, 4, 5)); ae2.emit(cm0_flash.t_cmp_imm(4, max_p)); ae2.branch("bls", "st"); ae2.emit(cm0_flash.t_movs_imm(4, max_p)); ae2.branch("b", "st")
        ae2.label("do_inc"); ae2.emit(cm0_flash.t_strb_reg(2, 3, 1))
        ae2.emit(cm0_flash.t_subs_reg(4, 4, 5)); ae2.branch("bpl", "st"); ae2.emit(cm0_flash.t_movs_imm(4, 0))
        ae2.label("st"); ae2.emit(cm0_flash.t_b(ae2.here(), aeb.labels["st_ret"]))
        r_ae2 = ae2.finish()
        assert len(r_ae2) <= 56
        add_p(0x0800E4B4, r_aeb, "功率步进减/退出 1.1/1 状态机 (0x0800E4B4)")
        add_p(0x0800E428, r_ae2, "功率步进增/进入 1.1/1 状态机 (0x0800E428)")

        # 闲置向量表 vec[26..30] (0x08003068, 20 B): Flash 载入同步清 OD11 后调预算
        arf = cm0_flash.Asm(0x08003068)
        arf.emit(cm0_flash.t_push(0x30, lr=True)); arf.emit(cm0_flash.t_mov(4, 0)); arf.emit(cm0_flash.t_mov(5, 1))
        arf.bl(od_clr_addr); arf.emit(cm0_flash.t_mov(0, 4)); arf.emit(cm0_flash.t_mov(1, 5))
        arf.bl(0x0800E460); arf.emit(cm0_flash.t_pop(0x30, pc=True))
        r_arf = arf.finish()
        assert len(r_arf) <= 20
        add_p(0x08003068, r_arf, "Flash 载入同步清 OD11 并调 2400 Ws 预算")
        add_p(0x0800FCEE, cm0_flash.t_bl(0x0800FCEE, 0x08003068), "兼容 Flash 载入清除当前组 OD11")
        add_p(0x08013D76, cm0_flash.t_bl(0x08013D76, 0x08003068), "主 Flash 载入清除当前组 OD11")

        # RF 0xA9 (cmd=0xBC) 双路 ChA/ChB 接收 0xFE (1.1/1) 与正常功率清零 OD11 (置于 Cave C 尾槽)
        ac_rf = cm0_flash.Asm(cave_c_free)
        ac_rf.label("rf_od_cha"); ac_rf.emit(cm0_flash.t_movs_imm(2, 0)); ac_rf.branch("b", "rf_od_go")
        ac_rf.label("rf_od_chb"); ac_rf.emit(cm0_flash.t_movs_imm(2, 1))
        ac_rf.label("rf_od_go")
        ac_rf.emit(cm0_flash.t_push(0x30, lr=True))
        ac_rf.emit(cm0_flash.t_mov(4, 2)); ac_rf.emit(cm0_flash.t_movs_imm(5, 0))
        ac_rf.emit(cm0_flash.t_cmp_imm(0, 0xFE)); ac_rf.branch("bne", "rf_norm")
        ac_rf.emit(cm0_flash.t_movs_imm(0, 0)); ac_rf.emit(cm0_flash.t_movs_imm(5, 1)); ac_rf.branch("b", "rf_bud")
        ac_rf.label("rf_norm")
        ac_rf.emit(cm0_flash.t_cmp_imm(0, max_p)); ac_rf.branch("bls", "rf_bud")
        ac_rf.emit(cm0_flash.t_movs_imm(0, max_p))
        ac_rf.label("rf_bud")
        ac_rf.bl(0x0800E460)
        ac_rf.emit(cm0_flash.t_cmp_imm(0, 0)); ac_rf.branch("beq", "rf_st")
        ac_rf.emit(cm0_flash.t_movs_imm(5, 0))
        ac_rf.label("rf_st")
        ac_rf.ldr_pc(2, "lit_od"); ac_rf.emit(cm0_flash.t_cmp_imm(4, 0)); ac_rf.branch("beq", "rf_ga")
        ac_rf.emit(cm0_flash.t_adds_imm8(2, 16)); ac_rf.ldr_pc(1, "lit_grpb"); ac_rf.branch("b", "rf_w")
        ac_rf.label("rf_ga"); ac_rf.ldr_pc(1, "lit_grpa")
        ac_rf.label("rf_w")
        ac_rf.emit(cm0_flash.t_ldrb_imm(1, 1, 0)); ac_rf.emit(cm0_flash.t_ldrb_reg(3, 2, 1))
        ac_rf.emit(cm0_flash.t_strb_reg(5, 2, 1)); ac_rf.emit(cm0_flash.t_cmp_reg(3, 5)); ac_rf.branch("beq", "rf_ret")
        ac_rf.emit(cm0_flash.t_movs_imm(3, 1)); ac_rf.ldr_pc(2, "lit_110"); ac_rf.emit(cm0_flash.t_strb_imm(3, 2, 0))
        ac_rf.label("rf_ret"); ac_rf.emit(cm0_flash.t_pop(0x30, pc=True))
        ac_rf.align4()
        ac_rf.label("lit_od"); ac_rf.word(_OD11_BASE)
        ac_rf.label("lit_grpa"); ac_rf.word(0x200001D4)
        ac_rf.label("lit_grpb"); ac_rf.word(0x2000010B)
        ac_rf.label("lit_110"); ac_rf.word(0x20000110)
        r_rf = ac_rf.finish()
        assert cave_c_free + len(r_rf) <= cave_c_end, f"rf_od_ch {len(r_rf)} > {cave_c_end - cave_c_free}"
        add_p(cave_c_free, r_rf, "RF 0xA9 (cmd=0xBC) 双路 0xFE (1.1/1) 与 OD11 清零/重绘洞")
        add_p(0x08010526, cm0_flash.t_bl(0x08010526, ac_rf.labels["rf_od_cha"]), "RF 0xA9 ChA 接收 0xFE (1.1/1) 与 OD11 同步")
        add_p(0x08010552, cm0_flash.t_bl(0x08010552, ac_rf.labels["rf_od_chb"]), "RF 0xA9 ChB 接收 0xFE (1.1/1) 与 OD11 同步")

    # 11. 1/1024 上限、F.NO 0.0、Ws 预算与回电钳位
    if is_1024:
        adm = cm0_flash.Asm(0x0800E460)
        adm.emit(cm0_flash.t_push(0x30, lr=True)); adm.emit(cm0_flash.t_mov(4, 0))
        adm.emit(cm0_flash.t_cmp_imm(1, 0xFF)); adm.branch("beq", "dm_ret")
        adm.emit(cm0_flash.t_cmp_imm(4, 0xFF)); adm.branch("beq", "dm_ret")
        adm.emit(cm0_flash.t_mov(0, 1)); adm.bl(ws_lkp)
        adm.ldr_pc(2, "lit_24000"); adm.emit(cm0_flash.t_subs_reg(5, 2, 0))
        adm.emit(cm0_flash.t_mov(0, 4)); adm.bl(ws_lkp)
        adm.emit(cm0_flash.t_cmp_reg(0, 5)); adm.branch("bls", "dm_ret")
        adm.emit(cm0_flash.t_cmp_imm(5, 47)); adm.branch("bhs", "dm_std")
        adm.emit(cm0_flash.t_mov(0, 5)); adm.bl(ext_fit); adm.emit(cm0_flash.t_mov(4, 0)); adm.branch("b", "dm_ret")
        adm.label("dm_std"); adm.ldr_pc(0, "lit_disp"); adm.emit(cm0_flash.t_movs_imm(1, 0x5B)); adm.emit(cm0_flash.t_mov(2, 5))
        adm.bl(_BSEARCH); adm.emit(cm0_flash.t_movs_imm(1, 0x5A)); adm.emit(cm0_flash.t_subs_reg(4, 1, 0))
        adm.label("dm_ret"); adm.emit(cm0_flash.t_mov(0, 4)); adm.emit(cm0_flash.t_pop(0x30, pc=True))
        adm.align4(); adm.label("lit_24000"); adm.word(24000); adm.label("lit_disp"); adm.word(_DISP_WS_TBL)
        r_dm = adm.finish()
        assert len(r_dm) <= 74
        add_p(0x0800E460, r_dm, "2400 Ws 总功率预算步进函数 0x0800E460（支持 1/1024）")

        for addr, desc in (
            (0x08007F64, "dispB 夹紧上限 0x5A -> 0x64"),
            (0x08007F6C, "dispB 夹紧回写 0x5A -> 0x64"),
            (0x08008002, "dispB F.NO/Frac 基准 0x5A -> 0x64"),
            (0x080083F6, "dispA 夹紧上限 0x5A -> 0x64"),
            (0x080083FE, "dispA 夹紧回写 0x5A -> 0x64"),
            (0x08008494, "dispA F.NO/Frac 基准 0x5A -> 0x64"),
            (0x08005A70, "按键减ChA 0x5A -> 0x64"),
            (0x08005A7A, "按键减ChB 0x5A -> 0x64"),
            *((
                (0x0800E4CC, "旋钮减限 0x5A -> 0x64"),
                (0x0800E4D6, "旋钮回写限 0x5A -> 0x64"),
                (0x0800E4DA, "旋钮钳位值 0x5A -> 0x64"),
            ) if not is_od11 else ()),
            (0x0800FCC4, "兼容Flash载入ChA M夹紧值 0x5A -> 0x64"),
            (0x0800FCC6, "兼容Flash载入ChA M比较限 0x5A -> 0x64"),
            (0x0800FCDA, "兼容Flash载入ChB M比较限 0x5A -> 0x64"),
            (0x08013D50, "主Flash载入M钳位值 0x5A -> 0x64"),
            (0x08013D52, "主Flash载入ChA M比较限 0x5A -> 0x64"),
            (0x08013D68, "主Flash载入ChB M比较限 0x5A -> 0x64"),
        ):
            add_p(addr, b"\x64", desc)

        add_p(0x0800800E, b"\x00\xbf", "dispB F.NO q=0..10 (adds r0,#1 -> nop)")
        add_p(0x080084A0, b"\x00\xbf", "dispA F.NO q=0..10 (adds r0,#1 -> nop)")
        add_p(0x080050B4, b"\x00\xbf" + cm0_flash.t_bl(0x080050B6, ws_sub5a_div), "ws_disp ChB EV1 钳位")
        add_p(0x080050CE, cm0_flash.t_bl(0x080050CE, ws_sub5a_r0) + b"\x07\x90", "ws_disp ChA EV1 钳位")
        add_p(0x0800517A, cm0_flash.t_bl(0x0800517A, ws_sub5a_div), "ws_disp ChA EV2 钳位")
        add_p(0x08005192, cm0_flash.t_bl(0x08005192, ws_sub5a_r0), "ws_disp ChB EV2 钳位")
        add_p(0x08012322, cm0_flash.t_bl(0x08012322, ws_lkp) + struct.pack("<HHH", 0x4602, 0xBF00, 0xBF00), "总预算 ChA Ws 查表")
        add_p(0x0801233E, cm0_flash.t_bl(0x0801233E, ws_lkp) + struct.pack("<HHH", 0x4601, 0xBF00, 0xBF00), "总预算 ChB Ws 查表")

    return patches, addrs


def _build_ui_patches(orig: bytes) -> list[tuple[int, bytes, bytes, str]]:
    """构造 320x240 点阵主屏顶部金色 [KEY] 徽章（实时读取独立开关 0x20001A58，不动原版 Inter）。"""
    patches: list[tuple[int, bytes, bytes, str]] = []

    def add_p(addr: int, new_b: bytes, desc: str) -> None:
        patches.append((addr, _orig_slice(orig, addr, len(new_b)), new_b, desc))

    # 循环化 C.Fn 清屏 0x080054C8..0x080054E5，释放 0x080054E8..0x0800554F (104 B)
    aclr = cm0_flash.Asm(0x080054C8)
    aclr.emit(cm0_flash.t_push(0x7C, lr=True))
    aclr.emit(cm0_flash.t_movs_imm(5, 0)); aclr.emit(cm0_flash.t_movs_imm(4, 0x16)); aclr.emit(cm0_flash.t_movs_imm(2, 0x22))
    aclr.emit(cm0_flash.t_str_sp(5, 4)); aclr.emit(cm0_flash.t_str_sp(4, 0))
    aclr.emit(cm0_flash.t_movs_imm(3, 0x82)); aclr.emit(cm0_flash.t_movs_imm(1, 0xA2))
    aclr.label("lp"); aclr.emit(cm0_flash.t_movs_imm(0, 5)); aclr.bl(_FILL)
    aclr.emit(cm0_flash.t_adds_imm8(2, 0x18)); aclr.emit(cm0_flash.t_cmp_imm(2, 0xCA)); aclr.branch("bls", "lp")
    aclr.emit(cm0_flash.t_pop(0x7C, pc=True))
    r_clr = aclr.finish()
    assert len(r_clr) <= 32
    add_p(0x080054C8, r_clr, "循环化 C.Fn 清屏释放 104 B 主屏 UI 洞")

    ui_cave = 0x080054E8
    au = cm0_flash.Asm(ui_cave)
    au.emit(cm0_flash.t_strb_imm(5, 0, 0)); au.emit(cm0_flash.t_strb_imm(5, 6, 0))
    au.emit(cm0_flash.t_push(0x10, lr=True)); au.emit(cm0_flash.t_sub_sp(8))
    au.ldr_pc(0, "lit_flag"); au.emit(cm0_flash.t_ldrb_imm(4, 0, 0))
    au.emit(cm0_flash.t_movs_imm(0, 18)); au.emit(cm0_flash.t_str_sp(0, 0))
    au.emit(cm0_flash.t_movs_imm(0, 0)); au.emit(cm0_flash.t_cmp_imm(4, 1)); au.branch("blo", "box_col")
    au.emit(cm0_flash.t_movs_imm(0, 0xFE)); au.emit(cm0_flash.t_lsls_imm(0, 0, 8)); au.emit(cm0_flash.t_adds_imm8(0, 0xA0))
    au.label("box_col")
    au.emit(cm0_flash.t_str_sp(0, 4))
    au.emit(cm0_flash.t_movs_imm(3, 54)); au.emit(cm0_flash.t_movs_imm(2, 10))
    au.emit(cm0_flash.t_movs_imm(1, 188)); au.emit(cm0_flash.t_movs_imm(0, 5)); au.bl(_FILL)
    au.emit(cm0_flash.t_cmp_imm(4, 1)); au.branch("blo", "m_ret")
    au.emit(cm0_flash.t_movs_imm(0, 232)); au.emit(cm0_flash.t_movs_imm(1, 12)); au.emit(cm0_flash.t_movs_imm(2, 0))
    au.bl(_DRAW_KEY)
    au.label("m_ret"); au.emit(cm0_flash.t_add_sp(8)); au.emit(cm0_flash.t_pop(0x10, pc=True))
    au.align4(); au.label("lit_flag"); au.word(_KEY_FLAG_ADDR)
    ru = au.finish()
    assert len(ru) <= 104
    add_p(ui_cave, ru, "主屏顶部金色 [KEY] 徽章实时绘制（读取独立开关 0x20001A58）")
    add_p(0x08014B1A, cm0_flash.t_bl(0x08014B1A, ui_cave), "挂接主屏刷新末尾绘制 [KEY] 徽章")

    return patches


def _build_options_patches(orig: bytes, options: dict) -> list[tuple[int, bytes, bytes, str]]:
    is_1024 = bool(options.get("unlock_1024", True))
    is_od11 = bool(options.get("overdrive_11", True))
    is_ui = bool(options.get("ui_redesign", True))
    is_ar = bool(options.get("anti_replay", True))
    patches, a_addrs = _build_always_on_patches(orig, anti_replay=is_ar)
    pwr_patches, _ = _build_power_patches(
        orig, is_1024=is_1024, is_od11=is_od11,
        cave_c_free=a_addrs["caveC_free"], cave_c_end=a_addrs["caveC_end"],
    )
    patches.extend(pwr_patches)
    if is_ui:
        patches.extend(_build_ui_patches(orig))
    return patches


def _trace_tft_calls(
    img: bytes,
    entry: int,
    regs: dict | None = None,
    ram_init: dict | None = None,
    skip_ver: bool = True,
) -> tuple[list[tuple], list[tuple]]:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE  # type: ignore
    from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_PC  # type: ignore

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(cm0_flash.UC_ROM, cm0_flash.UC_ROM_SIZE)
    uc.mem_write(cm0_flash.BASE, img)
    uc.mem_map(cm0_flash.UC_RAM, cm0_flash.UC_RAM_SIZE + 0x2000)
    uc.reg_write(UC_ARM_REG_SP, 0x20004000)
    uc.reg_write(UC_ARM_REG_LR, cm0_flash.UC_SENTINEL | 1)
    uc.mem_write(cm0_flash.UC_SENTINEL, b"\xFE\xE7")
    if regs:
        for r, v in regs.items():
            uc.reg_write(r, v)
    if ram_init:
        for a, d in ram_init.items():
            uc.mem_write(a, d)

    fills: list[tuple] = []
    blits: list[tuple] = []

    def _hk(u, addr, sz, _):
        sp_v = u.reg_read(UC_ARM_REG_SP)
        a0, a1, a2, a3 = [u.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)]
        s = [struct.unpack("<I", u.mem_read(sp_v + 4 * i, 4))[0] for i in range(4)]
        if addr == _FILL:
            fills.append((a0, a1, a2, a3, s[0], s[1] & 0xFFFF))
        elif addr == _BLIT:
            blits.append((a0, a1, a2, a3, s[0], s[1], s[2], s[3]))
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)

    stubs = [_FILL, _BLIT, 0x0800D608, 0x08007B60, 0x08007D28]
    if skip_ver and entry != 0x08015464:
        stubs.append(0x08015464)
    for tgt in stubs:
        uc.hook_add(UC_HOOK_CODE, _hk, begin=tgt, end=tgt + 2)
    uc.emu_start(entry | 1, cm0_flash.UC_SENTINEL, count=120000)
    return fills, blits


def _verify_options(patched: bytes, orig_data: bytes | None, options: dict) -> list[tuple[bool, str]]:
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3  # type: ignore

    is_1024 = bool(options.get("unlock_1024", True))
    is_od11 = bool(options.get("overdrive_11", True))
    is_ui = bool(options.get("ui_redesign", True))
    results: list[tuple[bool, str]] = []

    # 0a. 验证常驻 V9.1.2 版本号渲染 (0x08015464)
    _, b_ver = _trace_tft_calls(patched, 0x08015464, ram_init={0x20000110: b"\x01"}, skip_ver=False)
    # 5 字形: '9'(src_x=0xFA, dst_x=28), '.'(0x11, 25), '1'(0x138, 17), '.'(0x11, 14), '2'(0x131, 6)
    got_ver = [(b[1], b[4], b[5], b[6], b[7]) for b in b_ver]
    want_ver = [
        (0xFA, 28, 13, 7, 10),
        (0x11, 25, 21, 2, 2),
        (0x138, 17, 13, 7, 10),
        (0x11, 14, 21, 2, 2),
        (0x131, 6, 13, 7, 10),
    ]
    ok_ver = (got_ver == want_ver)
    results.append((ok_ver, f"Unicorn 版本号 V9.1.2 渲染：5 字形精确坐标={got_ver}"))

    # 0b. 验证常驻 C.Fn 21 项导航、原版 Inter 不改标、第 3 页 KEY 渲染、原生 OFF/ON、灰点/橙箭/滚动条、ADC 0x20001840 零污染
    stubs_cfn = {0x08010C90: lambda u: None, 0x08011AB8: lambda u: None}
    nav_ram = {0x200001E8: b"\x01", 0x200001E9: b"\x00", 0x200001EA: b"\x13", 0x20001840: b"\xA5"}
    mu_n1 = cm0_flash.run_uc_call(patched, 0x0800C910, ram_init=nav_ram, stubs=stubs_cfn)
    it_19_20 = mu_n1.mem_read(0x200001EA, 1)[0]
    mu_n2 = cm0_flash.run_uc_call(patched, 0x0800C910, ram_init={**nav_ram, 0x200001EA: b"\x14"}, stubs=stubs_cfn)
    it_20_0 = mu_n2.mem_read(0x200001EA, 1)[0]
    mu_n3 = cm0_flash.run_uc_call(patched, 0x080058E0, ram_init={**nav_ram, 0x200001EA: b"\x00"}, stubs=stubs_cfn)
    it_0_20 = mu_n3.mem_read(0x200001EA, 1)[0]
    # 确认切换 item 20 绝不写 ADC 缓冲区 0x20001840
    mu_adc = cm0_flash.run_uc_call(
        patched, 0x0800C910,
        ram_init={0x200001E8: b"\x01", 0x200001E9: b"\x01", 0x200001EA: b"\x14", _KEY_FLAG_ADDR: b"\x00", 0x20001840: b"\xA5"},
        stubs={**stubs_cfn, 0x08013770: lambda u: None, 0x08013768: lambda u: None, 0x080134EC: lambda u: None},
    )
    adc_safe = (mu_adc.mem_read(0x20001840, 1)[0] == 0xA5 and mu_adc.mem_read(_KEY_FLAG_ADDR, 1)[0] == 1)

    # C.Fn Page 1 (item 8 Inter) 零 KEY 像素；Page 2 (item 20 KEY) EN/CN 均绘制 42 像素白色 KEY + 原生 OFF/ON + 灰点/橙箭/滚动条触底
    f_p1, _ = _trace_tft_calls(patched, 0x0800E62C, ram_init={0x20000110: b"\x01", 0x200001EA: b"\x08", 0x2000182C + 0x11: b"\x00"})
    f_p2_en, b_p2_en = _trace_tft_calls(
        patched, 0x0800E62C,
        ram_init={0x20000110: b"\x01", 0x200001EA: b"\x14", 0x200001E9: b"\x00", 0x2000182C + 0x11: b"\x00", _KEY_FLAG_ADDR: b"\x01"},
    )
    f_p2_cn, b_p2_cn = _trace_tft_calls(
        patched, 0x0800E62C,
        ram_init={0x20000110: b"\x01", 0x200001EA: b"\x14", 0x200001E9: b"\x01", 0x2000182C + 0x11: b"\x01", _KEY_FLAG_ADDR: b"\x01"},
    )
    kpx_p1 = sum(1 for x in f_p1 if x[3] == 2 and x[4] == 2)
    kpx_p2_en = sum(1 for x in f_p2_en if x[3] == 2 and x[4] == 2 and x[5] == 0xFFFF and 244 <= x[1] <= 281 and 135 <= x[2] <= 148)
    kpx_p2_cn = sum(1 for x in f_p2_cn if x[3] == 2 and x[4] == 2 and x[5] == 0xFFFF and 244 <= x[1] <= 281 and 135 <= x[2] <= 148)
    # 核对右侧面板原生 OFF/ON (EN: src_x=0x111/0xE8, CN: src_x=0x111/0x12A)
    en_off_on = any(b[0] == 7 and b[1] == 0x111 and b[2] == 0x40 and b[5] == 0x59 for b in b_p2_en) and any(b[0] == 7 and b[1] == 0xE8 and b[2] == 0x40 and b[5] == 0x7B for b in b_p2_en)
    cn_off_on = any(b[0] == 7 and b[1] == 0x111 and b[2] == 1 and b[5] == 0x59 for b in b_p2_cn) and any(b[0] == 7 and b[1] == 0x12A and b[2] == 2 and b[5] == 0x7B for b in b_p2_cn)
    # 核对灰点 (edit=0, KEY=1 -> y=0x7C), 编辑橙箭 (edit=1, KEY=1 -> y=0x77), 滚动条 (dst_x=7, dst_y=0xD8, w=5, h=9)
    dim_dot_on = any(b[0] == 3 and b[4] == 0x8B and b[5] == 0x7C and b[6] == 8 and b[7] == 8 for b in b_p2_en)
    edit_arr_on = any(b[0] == 4 and b[4] == 0x86 and b[5] == 0x77 and b[6] == 0xA and b[7] == 0x11 for b in b_p2_cn)
    scroll_bot = any(b[0] == 1 and b[4] == 7 and b[5] == 0xD8 and b[6] == 5 and b[7] == 9 for b in b_p2_en)
    ok_cfn21 = (
        it_19_20 == 20 and it_20_0 == 0 and it_0_20 == 20 and adc_safe
        and kpx_p1 == 0 and kpx_p2_en == 42 and kpx_p2_cn == 42
        and en_off_on and cn_off_on and dim_dot_on and edit_arr_on and scroll_bot
    )
    results.append((
        ok_cfn21,
        f"Unicorn C.Fn 21 项独立 KEY 菜单与像素审计：导航=(19->{it_19_20}->{it_20_0},0->{it_0_20}), ADC安全={adc_safe}, "
        f"P1_Inter零改标={kpx_p1 == 0}, P2_KEY(EN/CN)={kpx_p2_en}/{kpx_p2_cn}px, OFF/ON(EN/CN)={en_off_on}/{cn_off_on}, "
        f"灰点={dim_dot_on}, 橙箭={edit_arr_on}, 滚动条触底={scroll_bot}",
    ))

    # 0c. 验证双格式 Flash 持久化 (含校验和) 与恢复出厂清零 KEY + OD11
    mu_fp = cm0_flash.run_uc_call(
        patched, 0x08005630, regs={UC_ARM_REG_R0: 0x200018A0},
        ram_init={_KEY_FLAG_ADDR: b"\x01", 0x2000182C + 4: b"\x25"},
    )
    rec44 = bytes(mu_fp.mem_read(0x200018A0, 44))
    ck44_ok = (rec44[0] == 0x5A and rec44[0x14] == 1 and (sum(rec44[:0x2B]) & 0xFF) == rec44[0x2B])
    mu_fl = cm0_flash.run_uc_call(
        patched, 0x08013D14, ram_init={0x200018A0: rec44, _KEY_FLAG_ADDR: b"\x00"},
    )
    fl_ok = (mu_fl.mem_read(_KEY_FLAG_ADDR, 1)[0] == 1)
    # 兼容格式 0x08014F94 / 0x0800FBBC
    mu_lp = cm0_flash.run_uc_call(
        patched, 0x08014F94, ram_init={_KEY_FLAG_ADDR: b"\x01", 0x2000182C + 4: b"\x25"},
    )
    rec32 = bytes(mu_lp.mem_read(0x20001880, 32))
    ck32_ok = (rec32[0x13] == 1 and rec32[0x1E] == 0xAA and (sum(rec32[:0x1E]) & 0xFF) == rec32[0x1F])
    mu_ll = cm0_flash.run_uc_call(
        patched, 0x0800FBBC, ram_init={0x20001880: rec32, _KEY_FLAG_ADDR: b"\x00"},
    )
    ll_ok = (mu_ll.mem_read(_KEY_FLAG_ADDR, 1)[0] == 1)
    # 恢复出厂 0x08005D10 清零 KEY + 32B OD11
    mu_fr = cm0_flash.run_uc_call(
        patched, 0x08005D10,
        ram_init={_KEY_FLAG_ADDR: b"\x01", _OD11_BASE: b"\x01" * 32},
    )
    fr_ok = (mu_fr.mem_read(_KEY_FLAG_ADDR, 1)[0] == 0 and all(b == 0 for b in mu_fr.mem_read(_OD11_BASE, 32)))
    results.append((
        ck44_ok and fl_ok and ck32_ok and ll_ok and fr_ok,
        f"Unicorn 双格式 Flash 持久化与出厂复位：44B(ck={ck44_ok},load={fl_ok}), 32B(ck={ck32_ok},load={ll_ok}), reset={fr_ok}",
    ))

    # 0d. 验证全 16 组 (A..F, 0..9, ALL=0x50) 主屏/C.Fn 渲染与 RF 0xA9 匹配
    main_g_blits = set()
    cfn_g_blits = set()
    for g in range(16):
        _, bm = _trace_tft_calls(patched, 0x0800682C, regs={UC_ARM_REG_R0: g, UC_ARM_REG_R1: (g + 1) & 0xF}, ram_init={0x20000110: b"\x01"})
        _, bc = _trace_tft_calls(patched, 0x0800F690, regs={UC_ARM_REG_R0: g})
        if len(bm) >= 2:
            main_g_blits.add((bm[0][1], bm[0][2], bm[0][6]))
        if len(bc) >= 1:
            cfn_g_blits.add((bc[0][1], bc[0][2], bc[0][6]))
    rf_g_ok = True
    for g_set, wire, expect_hit in ((0x0A, 0x0A, True), (0x0F, 0x0F, True), (0x00, 0x00, True), (0x09, 0x09, True), (0x0F, 0x50, True), (0x0F, 0x0E, False)):
        mu_g = cm0_flash.run_uc_call(
            patched, 0x08010170,
            regs={UC_ARM_REG_R0: wire, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0x10},
            ram_init={0x200001D4: bytes([g_set]), 0x2000010B: b"\x05", 0x2000024E: b"\x01\x01", 0x2000180C + g_set: b"\x30", 0x20000464 + 5: b"\xFF"},
        )
        got_p = mu_g.mem_read(0x2000180C + g_set, 1)[0]
        if (got_p == 0x10) != expect_hit:
            rf_g_ok = False
    ok_g16 = (len(main_g_blits) == 16 and len(cfn_g_blits) == 16 and rf_g_ok)
    results.append((ok_g16, f"Unicorn 全 16 组 (A..F, 0..9, ALL=0x50)：主屏={len(main_g_blits)}/16, C.Fn={len(cfn_g_blits)}/16, RF 0xA9 匹配={rf_g_ok}"))

    # 1. 验证脉宽曲线 (1/1024 与独立额外 1.1/1 档位)
    if is_1024 or is_od11:
        ok_p = True
        for br in (0, 1, 3, 7):
            for ct in (0, 1, 2):
                p_vals_off = []
                for p in (0x00, 0x01, 0x5A, 0x5B, 0x60, 0x64):
                    mu = cm0_flash.run_uc_call(
                        patched, 0x0800A530, regs={UC_ARM_REG_R0: p, UC_ARM_REG_R1: 0},
                        ram_init={0x2000024E: bytes([br]), 0x2000182C: bytes([ct]), 0x200001D4: b"\x00", _OD11_BASE: b"\x00"},
                    )
                    p_vals_off.append(mu.reg_read(UC_ARM_REG_R0))
                if is_1024 and not (p_vals_off[2] >= p_vals_off[3] >= p_vals_off[4] >= p_vals_off[5] >= 30):
                    ok_p = False
                if is_od11:
                    p11_on = cm0_flash.run_uc_call(
                        patched, 0x0800A530, regs={UC_ARM_REG_R0: 0x00, UC_ARM_REG_R1: 0},
                        ram_init={0x2000024E: bytes([br]), 0x2000182C: bytes([ct]), 0x200001D4: b"\x00", _OD11_BASE: b"\x01"},
                    ).reg_read(UC_ARM_REG_R0)
                    p01_on = cm0_flash.run_uc_call(
                        patched, 0x0800A530, regs={UC_ARM_REG_R0: 0x01, UC_ARM_REG_R1: 0},
                        ram_init={0x2000024E: bytes([br]), 0x2000182C: bytes([ct]), 0x200001D4: b"\x00", _OD11_BASE: b"\x01"},
                    ).reg_read(UC_ARM_REG_R0)
                    if p01_on != p_vals_off[1] or p11_on != ((p_vals_off[0] * 13) >> 3):
                        ok_p = False
        mu_lkp0 = cm0_flash.run_uc_call(
            patched, 0x0801210C, regs={UC_ARM_REG_R0: 100, UC_ARM_REG_R1: 500, UC_ARM_REG_R2: 0x00, UC_ARM_REG_R3: 0},
            ram_init={0x2000024E: b"\x00\x00", 0x2000182C: b"\x00", 0x200001D4: b"\x00", _OD11_BASE: b"\x00"},
        )
        mu_lkp1 = cm0_flash.run_uc_call(
            patched, 0x0801210C, regs={UC_ARM_REG_R0: 100, UC_ARM_REG_R1: 500, UC_ARM_REG_R2: 0x00, UC_ARM_REG_R3: 0},
            ram_init={0x2000024E: b"\x00\x00", 0x2000182C: b"\x00", 0x200001D4: b"\x00", _OD11_BASE: b"\x01"},
        )
        v0, v1 = mu_lkp0.reg_read(UC_ARM_REG_R0), mu_lkp1.reg_read(UC_ARM_REG_R0)
        if is_od11:
            ok_p = ok_p and (v0 == 2500 and v1 == 4062)
        else:
            ok_p = ok_p and (v0 == 2500)
        if is_1024:
            mu_lo = cm0_flash.run_uc_call(
                patched, 0x0801210C, regs={UC_ARM_REG_R0: 100, UC_ARM_REG_R1: 500, UC_ARM_REG_R2: 0x64, UC_ARM_REG_R3: 0},
                ram_init={0x2000024E: b"\x00\x00", 0x2000182C: b"\x00"},
            )
            ok_p = ok_p and (mu_lo.reg_read(UC_ARM_REG_R0) > 0)
        results.append((ok_p, f"Unicorn 12 表脉宽与电压补偿校验（1/1={v0}µs, 1.1/1={v1}µs）"))

        mu_ca = cm0_flash.run_uc_call(patched, 0x0801327C, ram_init={0x200001D4: b"\x00", 0x2000180C: b"\x64"})
        mu_cb = cm0_flash.run_uc_call(patched, 0x0801332C, ram_init={0x2000010B: b"\x00", 0x20000464: b"\x64"})
        ok_cap = (mu_ca.reg_read(UC_ARM_REG_R0) == 265 and mu_cb.reg_read(UC_ARM_REG_R0) == 265)
        results.append((ok_cap, f"Unicorn cap_pre 钳位校验：ChA={mu_ca.reg_read(UC_ARM_REG_R0)}, ChB={mu_cb.reg_read(UC_ARM_REG_R0)}"))

    if is_1024:
        # 2. 验证 2400 Ws 预算步进 0x0800E460
        dm_1024 = cm0_flash.run_uc_call(patched, 0x0800E460, regs={UC_ARM_REG_R0: 0x64, UC_ARM_REG_R1: 0x01}).reg_read(UC_ARM_REG_R0)
        dm_max = cm0_flash.run_uc_call(patched, 0x0800E460, regs={UC_ARM_REG_R0: 0x00, UC_ARM_REG_R1: 0x00}).reg_read(UC_ARM_REG_R0)
        dm_low = cm0_flash.run_uc_call(patched, 0x0800E460, regs={UC_ARM_REG_R0: 0x64, UC_ARM_REG_R1: 0x5A}).reg_read(UC_ARM_REG_R0)
        ok_dm = (dm_1024 == 0x64 and dm_low == 0x64 and dm_max == 0xFF)
        results.append((ok_dm, f"Unicorn 2400 Ws 预算：1/1024+1/1-0.1->{dm_1024:#x}, 双1/1->{dm_max:#x}, 1/1024+1/512->{dm_low:#x}"))

        # 3. 验证 ChB (0x08007EF4) & ChA (0x0800838C) Fraction 1/1024 & F.NO 0.0
        _, b_b1024 = _trace_tft_calls(patched, 0x08007EF4, regs={UC_ARM_REG_R0: 0x64}, ram_init={0x2000182E + 0xC: b"\x01", 0x20000110: b"\x01"})
        _, b_a1024 = _trace_tft_calls(patched, 0x0800838C, regs={UC_ARM_REG_R0: 0x64}, ram_init={0x2000182E + 0xC: b"\x01", 0x20000110: b"\x01"})
        _, b_bfno = _trace_tft_calls(patched, 0x08007EF4, regs={UC_ARM_REG_R0: 0x64}, ram_init={0x2000182E + 0xC: b"\x00", 0x20000110: b"\x01"})
        ok_1024d = (
            len(b_b1024) == 6 and b_b1024[3][1] == 60 and b_b1024[5][1] == 201
            and len(b_a1024) == 6 and b_a1024[3][1] == 60
            and len(b_bfno) == 3 and b_bfno[0][1] == 0 and b_bfno[2][1] == 0
        )
        results.append((ok_1024d, "Unicorn 功率渲染：ChA/ChB 完整显示 6 字形 1/1024 及 F.NO 0.0"))

    if is_od11:
        # 4. 显式验证 ChA (0x0800838C) 与 ChB (0x08007EF4) 独立往返、屏幕显示对齐（无交叉串扰！）与 RF 0xA9 0xFE
        ok_rt = True
        for is_chb, arr_addr, grp_addr, grp_idx, disp_fn, other_disp_fn in (
            (0, 0x2000180C, 0x200001D4, 0x0A, 0x0800838C, 0x08007EF4),
            (1, 0x20000464, 0x2000010B, 0x0F, 0x08007EF4, 0x0800838C),
        ):
            od_addr = _OD11_BASE + (is_chb << 4) + grp_idx
            st_ram = {
                0x200001E5: b"\x01",
                0x200001F6: b"\x00\x00",
                0x200001D4: bytes([0x0A]),
                0x2000010B: bytes([0x0F]),
                arr_addr + grp_idx: b"\x01",
                _OD11_BASE: b"\x00" * 32,
            }
            m1 = cm0_flash.run_uc_call(patched, 0x0800E428, regs={UC_ARM_REG_R0: arr_addr, UC_ARM_REG_R1: grp_idx}, ram_init=st_ram)
            p1, o1 = m1.mem_read(arr_addr + grp_idx, 1)[0], m1.mem_read(od_addr, 1)[0]
            st2 = {**st_ram, arr_addr + grp_idx: bytes([p1]), od_addr: bytes([o1])}
            m2 = cm0_flash.run_uc_call(patched, 0x0800E428, regs={UC_ARM_REG_R0: arr_addr, UC_ARM_REG_R1: grp_idx}, ram_init=st2)
            p2, o2, d2 = m2.mem_read(arr_addr + grp_idx, 1)[0], m2.mem_read(od_addr, 1)[0], m2.mem_read(0x20000110, 1)[0]
            st3 = {**st_ram, arr_addr + grp_idx: bytes([p2]), od_addr: bytes([o2])}
            m3 = cm0_flash.run_uc_call(patched, 0x0800E4B4, regs={UC_ARM_REG_R0: arr_addr, UC_ARM_REG_R1: grp_idx}, ram_init=st3)
            p3, o3, d3 = m3.mem_read(arr_addr + grp_idx, 1)[0], m3.mem_read(od_addr, 1)[0], m3.mem_read(0x20000110, 1)[0]
            st4 = {**st_ram, arr_addr + grp_idx: bytes([p3]), od_addr: bytes([o3])}
            m4 = cm0_flash.run_uc_call(patched, 0x0800E4B4, regs={UC_ARM_REG_R0: arr_addr, UC_ARM_REG_R1: grp_idx}, ram_init=st4)
            p4, o4 = m4.mem_read(arr_addr + grp_idx, 1)[0], m4.mem_read(od_addr, 1)[0]
            st_fast = {**st_ram, 0x200001F6: b"\x80\x00", arr_addr + grp_idx: b"\x0A", od_addr: b"\x00"}
            mf = cm0_flash.run_uc_call(patched, 0x0800E428, regs={UC_ARM_REG_R0: arr_addr, UC_ARM_REG_R1: grp_idx}, ram_init=st_fast)
            pf, of = mf.mem_read(arr_addr + grp_idx, 1)[0], mf.mem_read(od_addr, 1)[0]

            # 通道独立显示校验：仅当前通道 OD=1 时，当前通道显 1.1/1 而另一通道仍显 1/1！
            disp_ram_on = {0x2000182E + 0xC: b"\x01", 0x20000110: b"\x01", 0x200001D4: b"\x0A", 0x2000010B: b"\x0F", _OD11_BASE: b"\x00" * 32, od_addr: b"\x01"}
            disp_ram_off = {**disp_ram_on, od_addr: b"\x00"}
            _, b_std = _trace_tft_calls(patched, disp_fn, regs={UC_ARM_REG_R0: 0x00}, ram_init=disp_ram_off)
            _, b_11 = _trace_tft_calls(patched, disp_fn, regs={UC_ARM_REG_R0: 0x00}, ram_init=disp_ram_on)
            _, b_other = _trace_tft_calls(patched, other_disp_fn, regs={UC_ARM_REG_R0: 0x00}, ram_init=disp_ram_on)
            if not (
                (p1, o1) == (0, 0) and (p2, o2, d2) == (0, 1, 1) and (p3, o3, d3) == (0, 0, 1) and (p4, o4) == (1, 0)
                and (pf, of) == (0, 0)
                and [x[1] for x in b_std] == [278, 294, 272]
                and [x[1] for x in b_11] == [278, 297, 278, 294, 272]
                and [x[1] for x in b_other] == [278, 294, 272]
            ):
                ok_rt = False

        # RF 0xA9 (cmd=0xBC) 双路 0xFE (1.1/1) 与正常功率清零 OD11 实测
        rf_base = {
            0x200001D4: b"\x0F",       # ChA = Group F
            0x2000010B: b"\x09",       # ChB = Group 9
            0x2000024E: b"\x01\x01",   # ChA/ChB 均接灯头
            0x2000180C + 0x0F: b"\x20",
            0x20000464 + 0x09: b"\xFF",
            _OD11_BASE: b"\x00" * 32,
            0x20000110: b"\x00",
        }
        # ChA 组 F 收 0xFE -> pwr=0, OD11[0][F]=1, dirty=1
        m_rfa_fe = cm0_flash.run_uc_call(patched, 0x08010170, regs={UC_ARM_REG_R0: 0x0F, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0xFE}, ram_init=rf_base)
        rfa_fe = (m_rfa_fe.mem_read(0x2000180C + 0x0F, 1)[0], m_rfa_fe.mem_read(_OD11_BASE + 0x0F, 1)[0], m_rfa_fe.mem_read(0x20000110, 1)[0])
        # ChA 组 F 收 0x64 (1/1024 或 0x5A) -> pwr=max_p, OD11[0][F]=0, dirty=1
        want_lo = 0x64 if is_1024 else 0x5A
        m_rfa_lo = cm0_flash.run_uc_call(
            patched, 0x08010170, regs={UC_ARM_REG_R0: 0x0F, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0x64},
            ram_init={**rf_base, 0x2000180C + 0x0F: b"\x00", _OD11_BASE + 0x0F: b"\x01"},
        )
        rfa_lo = (m_rfa_lo.mem_read(0x2000180C + 0x0F, 1)[0], m_rfa_lo.mem_read(_OD11_BASE + 0x0F, 1)[0], m_rfa_lo.mem_read(0x20000110, 1)[0])
        # ChB 组 9 收 0xFE (ChA 处于 0xFF 关闭态) -> pwr=0, OD11[1][9]=1
        m_rfb_fe = cm0_flash.run_uc_call(
            patched, 0x08010170, regs={UC_ARM_REG_R0: 0x09, UC_ARM_REG_R1: 0xBC, UC_ARM_REG_R2: 0xFE},
            ram_init={**rf_base, 0x2000180C + 0x0F: b"\xFF"},
        )
        rfb_fe = (m_rfb_fe.mem_read(0x20000464 + 0x09, 1)[0], m_rfb_fe.mem_read(_OD11_BASE + 16 + 0x09, 1)[0])
        # Flash 载入清零包装 0x08003068
        mu_rf = cm0_flash.run_uc_call(
            patched, 0x08003068, regs={UC_ARM_REG_R0: 0x10, UC_ARM_REG_R1: 0xFF},
            ram_init={0x200001D4: b"\x00", 0x2000010B: b"\x02", _OD11_BASE: b"\x01", _OD11_BASE + 18: b"\x01"},
        )
        ok_rf_clr = (mu_rf.mem_read(_OD11_BASE, 1)[0] == 0 and mu_rf.mem_read(_OD11_BASE + 18, 1)[0] == 0 and mu_rf.reg_read(UC_ARM_REG_R0) == 0x10)
        ok_rf_fe = (rfa_fe == (0, 1, 1) and rfa_lo == (want_lo, 0, 1) and rfb_fe == (0, 1) and ok_rf_clr)
        results.append((
            ok_rt and ok_rf_fe,
            f"Unicorn 1.1/1 独立往返/通道对齐与 RF 0xFE：ChA/B对齐={ok_rt}, RF_ChA_FE={rfa_fe}, RF_ChA_lo={rfa_lo}, RF_ChB_FE={rfb_fe}",
        ))

    if options.get("anti_replay"):
        # 验证 C.Fn 第 3 页 KEY 右侧第 3 行 AR (x=0x45..0x61, y=0x9F..0xAC)、灰点(y=0x9E)、橙箭(y=0x99) 与双格式 Flash 载入 KEY=2
        f_ar_d, b_ar_d = _trace_tft_calls(
            patched, 0x0800E62C,
            ram_init={0x20000110: b"\x01", 0x200001EA: b"\x14", 0x200001E9: b"\x00", 0x2000182C + 0x11: b"\x00", _KEY_FLAG_ADDR: b"\x02"},
        )
        f_ar_e, b_ar_e = _trace_tft_calls(
            patched, 0x0800E62C,
            ram_init={0x20000110: b"\x01", 0x200001EA: b"\x14", 0x200001E9: b"\x01", 0x2000182C + 0x11: b"\x01", _KEY_FLAG_ADDR: b"\x02"},
        )
        ar_px = sum(1 for x in f_ar_d if x[3] == 2 and x[4] == 2 and x[5] == 0xFFFF and 0x45 <= x[1] <= 0x62 and 0x9F <= x[2] <= 0xAD)
        dot_ar = any(b[0] == 3 and b[4] == 0x8B and b[5] == 0x9E and b[6] == 8 and b[7] == 8 for b in b_ar_d)
        arr_ar = any(b[0] == 4 and b[4] == 0x86 and b[5] == 0x99 and b[6] == 0xA and b[7] == 0x11 for b in b_ar_e)
        # 44B / 32B Flash 载入 KEY=2
        rec44_2 = bytearray(rec44); rec44_2[0x14] = 2; rec44_2[0x2B] = sum(rec44_2[:0x2B]) & 0xFF
        fl2 = cm0_flash.run_uc_call(patched, 0x08013D14, ram_init={0x200018A0: bytes(rec44_2), _KEY_FLAG_ADDR: b"\x00"}).mem_read(_KEY_FLAG_ADDR, 1)[0]
        rec32_2 = bytearray(rec32); rec32_2[0x13] = 2; rec32_2[0x1F] = sum(rec32_2[:0x1E]) & 0xFF
        ll2 = cm0_flash.run_uc_call(patched, 0x0800FBBC, ram_init={0x20001880: bytes(rec32_2), _KEY_FLAG_ADDR: b"\x00"}).mem_read(_KEY_FLAG_ADDR, 1)[0]
        ok_ar_ui = (ar_px == 36 and dot_ar and arr_ar and fl2 == 2 and ll2 == 2)
        results.append((
            ok_ar_ui,
            f"Unicorn C.Fn 独立 KEY 3 态 TFT 渲染与持久化：AR像素={ar_px}px, 灰点y=0x9E={dot_ar}, 橙箭y=0x99={arr_ar}, Flash(44B/32B)={fl2}/{ll2}",
        ))

    if is_ui:
        # 5. 验证主屏顶部 [KEY] 金色徽章 ON/AR/OFF 读取独立开关 0x20001A58 (不受 Inter 0x20001834 影响)
        f_on, _ = _trace_tft_calls(patched, 0x08014634, ram_init={0x20000110: b"\x01", 0x200001E8: b"\x00", _KEY_FLAG_ADDR: b"\x01", 0x20001834: b"\x00"})
        f_ar_b, _ = _trace_tft_calls(patched, 0x08014634, ram_init={0x20000110: b"\x01", 0x200001E8: b"\x00", _KEY_FLAG_ADDR: b"\x02", 0x20001834: b"\x00"})
        f_off, _ = _trace_tft_calls(patched, 0x08014634, ram_init={0x20000110: b"\x01", 0x200001E8: b"\x00", _KEY_FLAG_ADDR: b"\x00", 0x20001834: b"\x01"})
        pill_on = [x for x in f_on if x[3] == 54 and x[4] == 18 and x[5] == 0xFEA0]
        pill_ar = [x for x in f_ar_b if x[3] == 54 and x[4] == 18 and x[5] == 0xFEA0]
        pill_off = [x for x in f_off if x[3] == 54 and x[4] == 18 and x[5] == 0]
        kpx_on = sum(1 for x in f_on if x[3] == 2 and x[4] == 2)
        kpx_ar = sum(1 for x in f_ar_b if x[3] == 2 and x[4] == 2)
        kpx_off = sum(1 for x in f_off if x[3] == 2 and x[4] == 2)
        ok_ui = (len(pill_on) == 1 and kpx_on == 42 and len(pill_ar) == 1 and kpx_ar == 42 and len(pill_off) == 1 and kpx_off == 0)
        results.append((ok_ui, f"Unicorn 点阵主屏 [KEY] 徽章（独立 0x20001A58）：ON={kpx_on}px / AR={kpx_ar}px / OFF={kpx_off}px"))

    # 6. 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 纯手动双通道安全消费 + 原版 0xBC/0xC0 回归 Unicorn 实证
    def _rx_nttl_p2400(wire: int, key_b: int, val_b: int):
        mu = cm0_flash.run_uc_call(
            patched, 0x08010170,
            regs={UC_ARM_REG_R0: wire, UC_ARM_REG_R1: key_b, UC_ARM_REG_R2: val_b},
            ram_init={
                0x200001D4: b"\x0A",           # ChB = Group A (0x0A)
                0x2000010B: b"\x0F",           # ChA = Group F (0x0F)
                0x2000024E: b"\x01\x01",
                0x2000180C + 0x0A: b"\x22",    # ChB M 功率哨兵
                0x20000464 + 0x0F: b"\x33",    # ChA M 功率哨兵
                0x20000264 + 3: b"\x00",       # 未知键错误标志必须保持 0
                0x200001EE: b"\x05",           # 原版 brand 哨兵
                _NTTL_STATE_RAM: bytes(4),
            },
        )
        return (
            mu.mem_read(0x20000264 + 3, 1)[0],
            mu.mem_read(0x2000180C + 0x0A, 1)[0],
            mu.mem_read(0x20000464 + 0x0F, 1)[0],
            mu.mem_read(0x200001EE, 1)[0],
            bytes(mu.mem_read(_NTTL_STATE_RAM, 4)),
        )

    nttl_hdr_ok = all(
        _rx_nttl_p2400(0x50, native_ttl_rx.KEY_HDR, h) == (0, 0x22, 0x33, 5, bytes([h, 0, 0, 0]))
        for h in native_ttl_rx.TEST_BRAND_HDRS + native_ttl_rx.TEST_BRAND_HDRS_HSS
    )
    nttl_tel_ok = all(
        (r := _rx_nttl_p2400(g, k, v))[:4] == (0, 0x22, 0x33, 5)
        and (k != native_ttl_rx.KEY_WIRE or r[4][1] == v)
        for g, k, v in native_ttl_rx.TEST_TELEMETRY_FRAMES
    )
    r_msk = _rx_nttl_p2400(0x50, native_ttl_rx.KEY_EFF, native_ttl_rx.TEST_PREFLASH_MASK)
    r_mis = _rx_nttl_p2400(0x0B, native_ttl_rx.KEY_EFF, 0x58)
    nttl_e5_ok = (
        r_msk == (0, 0x22, 0x33, 5, bytes([0, 0, native_ttl_rx.TEST_PREFLASH_MASK, 0]))
        and r_mis == (0, 0x22, 0x33, 5, bytes(4))
        and all(
            _rx_nttl_p2400(0x0A, native_ttl_rx.KEY_EFF, eff) == (0, 0x22, 0x33, 5, bytes([0, 0, 0, eff]))
            and _rx_nttl_p2400(0x0F, native_ttl_rx.KEY_EFF, eff) == (0, 0x22, 0x33, 5, bytes([0, 0, 0, eff]))
            for eff in native_ttl_rx.TEST_EFF_B0S
        )
    )
    # 回归测试：原版 0xC0 品牌键 & 0xBC 手动功率键 100% 正常，且 0xB9 仍走原版未知键路径
    r_c0 = _rx_nttl_p2400(0x0A, native_ttl_rx.KEY_STOCK_BRAND, 2)
    r_b9 = _rx_nttl_p2400(0x0A, native_ttl_rx.KEY_STOCK_TTL, 0xA0)
    nttl_reg_ok = (r_c0 == (0, 0x22, 0x33, 2, bytes(4)) and r_b9[0] == 1 and r_b9[4] == bytes(4))
    results.append((
        nttl_hdr_ok and nttl_tel_ok and nttl_e5_ok and nttl_reg_ok,
        f"多品牌 Native TTL RX (0xE0..0xE5 纯手动双通道安全消费 + 原版回归) Unicorn 实证: "
        f"6品牌0xE0={nttl_hdr_ok}, 遥测0xE1..0xE4={nttl_tel_ok}, 0xE5掩码/拒收/ChA&ChB记录且零误置错={nttl_e5_ok}, 原版0xC0/0xB9回归={nttl_reg_ok}",
    ))

    return results


SPEC = cm0_flash.Cm0FlashSpec(
    device=DEVICE,
    image_size=86340,
    sync_fn=_SYNC_FN,
    orig_sync_fn=_ORIG_SYNC_FN,
    div_helper=0x0800329C,
    write_reg=0x08013770,
    write_cmd=0x08013768,
    delay_us=0x080134EC,
    key_flag_addr=_KEY_FLAG_ADDR,
    key_on_value=1,
    key_off_values=(0,),
    settings_base=0x2000182C,
    cfn_switch_idx=20,
    cfn_id_idx=4,
    extra_patches=(),
    cfn_handlers=cm0_flash.CfnHandlerSpec(
        dec_entry=0x080058E0,
        inc_entry=0x0800C910,
        ui_base=0x200001D0,
        off_open=0x18,
        off_edit=0x19,
        off_item=0x1A,
        stubs=(0x08010C90, 0x08011AB8),
    ),
    reader_verify=_verify_item8_restored,
    options_builder=_build_options_patches,
    options_verifier=_verify_options,
    anti_replay=cm0_flash.AntiReplaySpec(
        cc_init_fn=0x0801351C,
        read_fifo_fn=0x080136CC,
        spi_read_byte_fn=0x0801377C,
        spi_xfer_byte_fn=0x080137B8,
        set_ch_fn=0x080111B8,
        freq_tbl_addr=0x08016B71,
        ch_addr=0x200001D3,
        id_addr=0x20001830,
        state_addr=0x20001A60,
        rx_fifo_bl_addr=0x0800F806,
        rx_1a_addr=0x0800F7FC,
        rx_1a_orig=bytes.fromhex("30781a28"),
        rx_1a_reg=6,
        pktlen_write_sites=(0x0800F834, 0x08010302, 0x08010322, 0x08010364, 0x080103A8, 0x080103EA, 0x0801040A, 0x08012098),
        aux_cave_addr=0,
        aux_cave_size=0,
        p2400_ch20_freq=True,
        mx_gpio_compact=cm0_flash.MxGpioCompactSpec(
            fn_addr=0x0800DFDC,
            fn_size=592,  # 0x0800DFDC..0x0800E22B (保留 0x0800E22C..0x0800E26B 共 64 B 绘 C.Fn AR 行!)
            ahbenr_mask=0x007E0000,
            write_pin_fn=0x0800B282,
            gpio_init_fn=0x0800B11C,
            nvic_set_prio_fn=0x0800B4B8,
            nvic_enable_fn=0x0800B4A4,
            write_pins=(
                (1, 0x0800, 0), (4, 0x0204, 0), (4, 0x0008, 1), (0, 0x0040, 0),
                (2, 0x0010, 0), (2, 0x0020, 0), (4, 0x0100, 0), (0, 0x0030, 1),
                (1, 0x0403, 0), (3, 0x0104, 1), (3, 0x6063, 0),
            ),
            gpio_inits=(
                (4, 0x0346, 1, 0, 0), (4, 0x0038, 0, 1, 0), (1, 0x0002, 0, 1, 0), (1, 0x0001, 1, 0, 0),
                (0, 0x0040, 1, 0, 0), (1, 0x00C0, 0, 1, 3), (3, 0x6000, 1, 0, 0), (2, 0x0038, 1, 0, 0),
                (2, 0x0300, 1, 0, 3), (1, 0x0400, 1, 0, 3), (4, 0x0080, 0, 2, 3), (5, 0x0008, 1, 0, 3),
                (1, 0x0800, 1, 0, 3), (3, 0x0167, 1, 0, 0), (2, 0x00C0, 2, 1, 0), (0, 0x0180, 0, 1, 0),
                (2, 0x0007, 0, 0, 0), (3, 0x0018, 0, 0, 0), (1, 0x0300, 0, 1, 0),
            ),
            nvic_irqs=(7,),
        ),
    ),
)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    return cm0_flash.apply(SPEC, data, key, options=options)


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    return cm0_flash.verify(SPEC, patched, key, options=options)
