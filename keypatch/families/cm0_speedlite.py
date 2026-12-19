# -*- coding: utf-8 -*-
"""Godox Cortex-M0 便携闪光灯家族（V1 / V1Pro / V860III，基址 0x08003000）共用补丁与验证引擎。

适用范围
--------
全部 16 款基于 STM32F0 / Cortex-M0（Thumb-1，镜像加载基址 0x08003000，无外层容器）的
Godox 168x96 点阵屏热靴机顶闪光灯：
- V1 系列：V1C / V1S / V1N / V1F / V1O / V1P
- V1 Pro 系列：V1Pro-C / V1Pro-N / V1Pro-S / V1Pro-F / V1Pro-O
- V860III 系列：V860III-C / V860III-S / V860III-N / V860III-F / V860III-O

核心设计（原位同长度，0 外部依赖）
----------------------------------
1. **绝不占用原版 LIGHT / CH / ID —— 独立新增两项 C.Fn 菜单项（N -> N+2）**：
   - 完整保留 C.Fn #8 原版 `LIGHT`（12sec / OFF / ON）全部背光控制与无线同步行为；
   - 新增独立 C.Fn 项 `KEY`（`settings[orig_cnt]`，0=OFF / 1=ON）：
     * `KEY = ON`（1） -> CC2500 同步字 = `KEY ^ (ID & 0x7F)`（ID=0 时等于 KEY，支持 CH+ID 双区分）；
     * `KEY = OFF`（0） -> CC2500 同步字 = `50024 // (ID + 1)`（原版公式）。
   - 新增独立 C.Fn 项 `NO-OPT`（`settings[orig_cnt + 1]`，0=OFF / 1=ON）：
     * `NO-OPT = ON`（1） -> 屏蔽并关闭光控引闪 S1/S2（按键不再切入 S1/S2、不显示 S1/S2、不响应光控触发）；
     * `NO-OPT = OFF`（0） -> 100% 保留原版 S1/S2 光控引闪行为。
     （注：V1 / V1Pro / V860III 原版无线按键仅循环机顶/2.4G TX/2.4G RX，已无光学 TX/RX，
       S1/S2 即本家族唯一光控模式。）
   - 两项设置均由原版 Flash 参数页 `settings[0..13]` 原生掉电保存/加载，上电自动校验越界，
     恢复出厂默认与双键 CLEAR 均自动复位为 `0`（OFF），改值即时刷新 CC2500 同步字，
     并在 C.Fn 菜单中完整渲染标签、选项、光标高亮框与防越界滚动条。
2. **固件版本号标识 `Ver 9.1.2`**：
   - 将 C.Fn 顶栏右侧版本号渲染替换为 `Ver 9.1.2`（居中对齐 168px 宽度内，无裁剪）。
3. **16 分组支持（A..F + 0..9，完全兼容 AD200 Pro II 2.4G 协议）**：
   - 从机 RX 分组按键与拨轮均支持 16 分组循环（`A..F` = 线缆字节 `0x0A..0x0F`，
     `0..9` = 线缆字节 `0x00..0x09`，`ALL` = `0x50`）；
   - 双变量防越界设计：真 16 分组索引存入保留 SRAM `0x200000FD` 并借用 Flash 参数记录
     空闲填充字节 `+0x0F` 掉电保存，原版 `sgr_ui` 始终夹紧在安全范围（Canon 0..4 / 非 Canon 1..5）
     绝不越界破坏原版 6 字节 RAM 数组；
   - 分组大框显示 `A..F` 走原版粗体字库（含 `F`），`0..9` 走 `draw_glyph16(style=1)` 对齐居中渲染。
4. **全模式 `1/1024 .. 1/1 .. 1.1/1`（机顶 M / 2.4G 从机 RX / 光控 S1-S2 / 主控 TX / ALL / RPT）**：
   - 修复大号功率显示 `+0.1..+0.9` 余数位清零缺陷，真像素完整绘制 `1/512 +0.x`、`1/1024 +0.x`、`1.1/1`；
   - 修复 2.4G `0xA9` 接收 `0xFE` 被误夹紧到 `1/1024` 的缺陷：`0xFE` 正确设为 `1.1/1 (pwr=0, OD11=1)`；
   - 修复主控 `step_all`（ALL 组联调）与 `rpt_step`（频闪）对 `0x50` 的硬截断，并支持主控 TX 发送 `0xFE`。

导入约定：模块顶层只依赖标准库 + `common`；Unicorn 仅在 `verify()` 内部延迟导入。
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import antireplay  # noqa: E402
import common  # noqa: E402
import native_ttl_rx as nttl_rx  # noqa: E402
import speedlite_cm0_native_ttl as speedlite_nttl  # noqa: E402
from families import hss_speedlite, shoot_speedlite  # noqa: E402

BASE = 0x08003000
SYNC_FN_SIZE = 56
ORIG_LITERAL_OFF = 0x34

ID_IDX = 6
LIGHT_IDX = 8
LCD_IDX = 9
KEY_FLAG_ON_VALUE = 1
KEY_FLAG_AR_VALUE = 2
OPT_FLAG_ON_VALUE = 1
CFN_MAX_TABLE_12 = bytes.fromhex("01010101011f630102060101")

# Unicorn 通用内存布局（全部 16 款初始 SP <= 0x200016A8，app 均 < 92 KiB）
UC_ROM = 0x08000000
UC_ROM_SIZE = 0x20000             # 128 KiB flash
UC_RAM = 0x20000000
UC_RAM_SIZE = 0x4000              # 16 KiB RAM
UC_STACK = 0x20002800             # 安全栈顶（远离各机型 RAM 变量区 0x20000100..0x20001700）
UC_SENTINEL = 0x20003000          # 函数返回落点（放 `b .`）
MAX_HARNESS_INSNS = 20000

# 8x16 字体索引 -> ASCII（已跨 16 机型逐字节自证）
GLYPH_TO_CHAR = {
    0x00: "0", 0x01: "1", 0x02: "2", 0x03: "3", 0x04: "4",
    0x05: "5", 0x06: "6", 0x07: "7", 0x08: "8", 0x09: "9",
    0x0A: "A", 0x0B: "B", 0x0C: "C", 0x0D: "D", 0x0E: "E",
    0x0F: "F", 0x10: "G", 0x11: "H", 0x12: "I", 0x13: "J",
    0x14: "K", 0x15: "L", 0x16: "M", 0x17: "N", 0x18: "O",
    0x19: "P", 0x1A: "Q", 0x1B: "R", 0x1C: "S", 0x1D: "T",
    0x1E: "U", 0x1F: "V", 0x20: "W", 0x21: "X", 0x22: "Y",
    0x23: "Z", 0x26: "c", 0x28: "e", 0x29: "f", 0x2C: "i",
    0x30: "m", 0x31: "n", 0x35: "r", 0x36: "s", 0x37: "t",
    0x40: ".", 0x41: "->", 0x42: "-", 0x43: "+", 0x44: "/",
}

_OVERDRIVE_PULSE_MAP = {
    5530: 8850,  # V1 全系: 1.6004x
    5000: 8000,  # V860III 全系: 1.6000x
    4500: 7200,  # V1 Pro 全系: 1.6000x
}

# 向量表尾部未引用保留 SRAM (0x200000C0..0x200000FF, 64 B; main 仅拷贝 0x30*4=0xC0 字节)
_AR_LAST_CTR = 0x200000C0      # 16 B: uint32_t last_ctr[4] (4 机位滑动窗高水位)
_AR_CAND_CTR = 0x200000D0      # 16 B: uint32_t cand_ctr[4] (KeeLoq 双帧重同步候选)
_AR_TX_CTR = 0x200000E0        #  4 B: uint32_t tx_ctr (主控 TX 单调计数器)
_AR_BUF12 = 0x200000E4         # 12 B: 12 字节安全帧收发缓冲 (4 字节对齐)
_AR_XY = 0x200000F0            #  8 B: SPECK-64/128 {x, y} 临时块 (_AR_BUF12 + 12)
_AR_ATK_FLAG = 0x200000F8      #  1 B: 重放/篡改 ATK 告警标志 (_AR_BUF12 + 20)
_AR_CH_CACHE = 0x200000F9      #  1 B: 当前 CC2500 信道缓存 (_AR_BUF12 + 21)
_OD11_FLAG_ADDR = 0x200000FC   # 向量表尾部未引用保留 SRAM 字节（开机 boot_tramp 清零）
_GR16_RAM_ADDR = 0x200000FD    # 紧邻 OD11 的未引用保留 SRAM 字节（16 分组索引 0..15，Flash +0x0F 持久化）
# 紧邻 OD11/GR16 两侧的 4 B 未引用保留 SRAM 槽（统一基址 0x200000FA）：
#   +0 (0xFA)=NTTL_HDR, +1 (0xFB)=NTTL_WIRE, [+2=OD11, +3=GR16 保留不动], +4 (0xFE)=NTTL_MASK, +5 (0xFF)=NTTL_EFF
_NTTL_BASE_ADDR = 0x200000FA
_DELAY_US_PAT48 = bytes.fromhex(
    "401e80b2002100bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf491c89b20229edd30028e8d17047"
)
_BOOT_TRAMP_ADDR = 0x08003010  # ARMv6-M 保留向量槽 [4..10] (28 B 全零)
_VEC12_ADDR = 0x08003030       # ARMv6-M 保留向量槽 [12..13] (8 B 全零)
_MAIN_PTR_ADDR = 0x080030CC    # __iar_program_start 末尾 main|1 指针字面量


# ---------------------------------------------------------------------------
# Thumb-1 编码辅助
# ---------------------------------------------------------------------------
def _t_ldr_literal(rt: int, imm8: int) -> bytes:
    return struct.pack("<H", 0x4800 | ((rt & 7) << 8) | (imm8 & 0xFF))


def _ldr_lit_here(rt: int, instr_addr: int, target: int) -> bytes:
    pc = (instr_addr + 4) & ~3
    imm8 = (target - pc) // 4
    assert (target - pc) % 4 == 0 and 0 <= imm8 <= 0xFF, (hex(target), hex(pc), imm8)
    return _t_ldr_literal(rt, imm8)


def _t_mov(rd: int, rm: int) -> bytes:
    return struct.pack("<H", 0x4600 | ((rm & 7) << 3) | (rd & 7))


def _t_movs_imm(rd: int, imm8: int) -> bytes:
    return struct.pack("<H", 0x2000 | ((rd & 7) << 8) | (imm8 & 0xFF))


def _t_lsrs(rd: int, rm: int, imm5: int) -> bytes:
    return struct.pack("<H", 0x0800 | ((imm5 & 0x1F) << 6) | ((rm & 7) << 3) | (rd & 7))


def _t_uxtb(rd: int, rm: int) -> bytes:
    return struct.pack("<H", 0xB2C0 | ((rm & 7) << 3) | (rd & 7))


def _t_bl(addr: int, target: int) -> bytes:
    off = target - (addr + 4)
    assert -0x400000 <= off <= 0x3FFFFE and off % 2 == 0, (hex(addr), hex(target), off)
    s = 1 if off < 0 else 0
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = i1 if s else ((~i1) & 1)
    j2 = i2 if s else ((~i2) & 1)
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    return struct.pack(
        "<HH",
        0xF000 | (s << 10) | imm10,
        0xD000 | (j1 << 13) | (j2 << 11) | imm11,
    )


def _t_b16(src: int, dst: int) -> bytes:
    """编码 Thumb-1 16 位无条件短跳转 B target。"""
    off = dst - (src + 4)
    assert -2048 <= off <= 2046 and (off & 1) == 0, (hex(src), hex(dst), off)
    return struct.pack("<H", 0xE000 | ((off >> 1) & 0x7FF))


def _off(addr: int) -> int:
    return addr - BASE


def _dec_bl(rom: bytes, addr: int) -> int | None:
    """解码 Thumb-1 32 位 BL 指令目标地址（偶数地址）；非 BL 返回 None。"""
    o = _off(addr)
    if o < 0 or o + 4 > len(rom):
        return None
    hw1, hw2 = struct.unpack_from("<HH", rom, o)
    if (hw1 & 0xF800) != 0xF000 or (hw2 & 0xD000) != 0xD000:
        return None
    s = (hw1 >> 10) & 1
    j1 = (hw2 >> 13) & 1
    j2 = (hw2 >> 11) & 1
    i1 = j1 if s else ((~j1) & 1)
    i2 = j2 if s else ((~j2) & 1)
    off = (s << 24) | (i1 << 23) | (i2 << 22) | ((hw1 & 0x3FF) << 12) | ((hw2 & 0x7FF) << 1)
    if s:
        off -= 1 << 25
    return (addr + 4 + off) & ~1


class _ThumbAsm:
    """轻量级 ARMv6-M / Thumb-1 汇编器，支持局部标签与 4 字节字面量池对齐。"""

    def __init__(self, base: int) -> None:
        self.base = base
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[str, int, int, str | int]] = []

    @property
    def pc(self) -> int:
        return self.base + len(self.buf)

    def label(self, name: str) -> None:
        self.labels[name] = self.pc

    def emit16(self, *vals: int) -> None:
        for v in vals:
            self.buf += struct.pack("<H", v & 0xFFFF)

    def pad2_zero(self) -> None:
        if self.pc % 2:
            self.buf += b"\x00"

    def pad4_zero(self) -> None:
        while self.pc % 4:
            self.buf += b"\x00"

    def b(self, target: str | int) -> None:
        self.fixups.append(("b", len(self.buf), 0, target))
        self.emit16(0xE000)

    def bcc(self, cond: int, target: str | int) -> None:
        self.fixups.append(("bcc", len(self.buf), cond, target))
        self.emit16(0xD000 | (cond << 8))

    def bl(self, target: str | int) -> None:
        self.fixups.append(("bl", len(self.buf), 0, target))
        self.emit16(0xF000, 0xD000)

    def adr(self, rd: int, target: str | int) -> None:
        self.fixups.append(("adr", len(self.buf), rd, target))
        self.emit16(0xA000 | (rd << 8))

    def ldr_lit(self, rd: int, target: str | int) -> None:
        self.fixups.append(("ldr", len(self.buf), rd, target))
        self.emit16(0x4800 | (rd << 8))

    def bytes_data(self, data: bytes) -> None:
        self.buf += data

    def u32(self, *vals: int) -> None:
        for v in vals:
            self.buf += struct.pack("<I", v & 0xFFFFFFFF)

    def finish(self) -> bytes:
        for kind, pos, arg, target in self.fixups:
            addr = self.base + pos
            tgt = self.labels[target] if isinstance(target, str) else target
            if kind == "b":
                off = (tgt - (addr + 4)) >> 1
                assert -1024 <= off <= 1023, (hex(addr), hex(tgt), off)
                struct.pack_into("<H", self.buf, pos, 0xE000 | (off & 0x7FF))
            elif kind == "bcc":
                off = (tgt - (addr + 4)) >> 1
                assert -128 <= off <= 127, (hex(addr), hex(tgt), off)
                struct.pack_into("<H", self.buf, pos, 0xD000 | (arg << 8) | (off & 0xFF))
            elif kind == "bl":
                self.buf[pos : pos + 4] = _t_bl(addr, tgt)
            elif kind in ("adr", "ldr"):
                pc4 = (addr + 4) & ~3
                diff = tgt - pc4
                assert 0 <= diff < 1024 and diff % 4 == 0, (kind, hex(addr), hex(tgt), diff)
                op = 0xA000 if kind == "adr" else 0x4800
                struct.pack_into("<H", self.buf, pos, op | (arg << 8) | (diff >> 2))
        return bytes(self.buf)


# ---------------------------------------------------------------------------
# DEVICE 元数据工厂（严格零 Unicode Emoji）
# ---------------------------------------------------------------------------
DOTMATRIX_UI_OPTION = {
    "id": "ui_redesign",
    "type": "bool",
    "default": True,
    "label": "主屏点阵 UI 增强（顶栏分隔线 + [KEY] 锁定徽章）",
    "description": (
        "保留原版全部功能元素（M/TTL/RPT、CH/ID/GR、ZOOM、电池、造型灯、HSS 等），"
        "当 C.Fn KEY=ON 时在 168x96 点阵屏顶部空白区自动绘制反白 [KEY] 徽章与顶栏分隔线；"
        "KEY=OFF 时保持 100% 原版主屏界面。"
    ),
    "filename_tag": {False: "noui"},
}

DOTMATRIX_1024_OPTION = {
    "id": "unlock_1024",
    "type": "bool",
    "default": True,
    "label": "全模式解锁 1/1024 超低功率（含机顶 M / 从机 RX / 主控 TX / ALL / RPT）",
    "description": (
        "安全拓展机顶 M、2.4G 从机 RX、光控 S1/S2、主控 TX、ALL 组联调及 RPT 频闪功率下限至 1/1024"
        "（0x00=1/1..0x50=1/256..0x5A=1/512..0x64=1/1024）：切换至出厂 101 档 IGBT 脉宽表，"
        "拓展本机拨轮 0.1/0.3/1.0 EV 步进与 RF 0xA9 / 热靴 / Flash 保存上限，"
        "并在主屏大号字模与分组小号字模中无重叠清晰渲染 1/512 与 1/1024（含 +0.1..+0.9）。"
    ),
    "filename_tag": {False: "p256"},
}

DOTMATRIX_OVERDRIVE_OPTION = {
    "id": "overdrive_11",
    "type": "bool",
    "default": True,
    "label": "全模式 1.1/1 满放压榨档（含 2.4G TX/RX 0xFE 互联，不升压）",
    "description": (
        "途径 A 安全满放超频档：绝不改动高压充电电压，且完整保留原版 1/1 档位（1/2+0.9 <-> 1/1 <-> 1.1/1）。"
        "仅在向上拨入 1.1/1 独立扩展档位（OD11_FLAG=1）或收到引闪器 0xFE 指令时将 IGBT 导通脉宽与低压补偿上限安全拓展至约 1.6x"
        "（V1 5530->8850us / V860III 5000->8000us / V1 Pro 4500->7200us），1/1..1/1024 脉宽与显示完全不变；"
        "主控 TX 同步发送 0xFE，主屏及分组字模显示 1.1/1。关闭则恢复原版无 1.1/1 档。"
    ),
    "filename_tag": {False: "no11"},
}


def make_device_info(spec: dict) -> dict:
    """按 keypatch/INTERFACE.md 构造标准 DEVICE 字典（严格 0 Emoji）。"""
    dev_id = spec["id"]
    model = spec["model"]
    ver = spec["firmware_version"]
    stem, ext = os.path.splitext(spec["fw_filename"])
    ext = ext or ".bin"
    orig_cnt = int(spec["cfn_item_count"])
    key_idx = orig_cnt
    opt_idx = orig_cnt + 1
    key_addr = spec["settings_base"] + key_idx
    opt_addr = spec["settings_base"] + opt_idx
    key_page = (key_idx // 4) + 1
    key_row = (key_idx % 4) + 1
    opt_page = (opt_idx // 4) + 1
    opt_row = (opt_idx % 4) + 1
    return {
        "id": dev_id,
        "name": f"Godox {model}",
        "kind": "flash",
        "model": model,
        "firmware_version": ver,
        "image": f"devices/{dev_id}/firmware/{spec['fw_filename']}",
        "base": BASE,
        "sha256": spec["sha256"],
        "out_name": f"{stem}_key{{key:04X}}{ext}",
        "container_name": f"{stem}_key{{key:04X}}_container{ext}",
        "notes": (
            f"独立新增 C.Fn 项 #{key_idx} KEY（第 {key_page} 页第 {key_row} 行, 0x{key_addr:08X}，三态 OFF / ON / ON+AR 抗重放）"
            f"与 #{opt_idx} NO-OPT 光控屏蔽开关（第 {opt_page} 页第 {opt_row} 行, 0x{opt_addr:08X}），"
            f"第 4 页第 {(orig_cnt+2)%4+1} 行 SHOOT 可在 ONE 单拍与 ALL 群拍间切换。原版 C.Fn #8 LIGHT 保留。"
            f"KEY=OFF(0) -> 原版 50024/(ID+1)；KEY=ON(1) -> 标准私有 KEY^(ID&0x7F)；"
            f"KEY=ON+AR(2, 抗重放) -> SPECK-64/128 12B 滚动码+32 位 MAC + CC2500 白化(WHITE_DATA=1) + PKTLEN=12 + 密钥频偏 + 封堵 0x1A 盲闪 + 顶栏 ATK 告警；"
            f"NO-OPT=ON(1) -> 屏蔽并关闭 S1/S2 光控引闪；"
            f"版本号显示 Ver 9.1.2；从机 RX 扩展 16 分组（A..F=0x0A..0x0F, 0..9=0x00..0x09, ALL=0x50，Flash 持久化）；"
            f"全模式支持 1/1024..1/1..1.1/1（含 2.4G 0xFE 互联与大屏 +0.x 精确渲染）；"
            f"默认开启机顶原版热靴 TTL 缺陷根治与 Master 0xB9/0xE0/0xE5 双兼容发射。"
        ),
        "usage": {
            "on": f"C.Fn 第 {key_page} 页第 {key_row} 行 KEY -> ON（值 1 标准私有）或 ON+AR（值 2 抗重放）",
            "tip": (
                f"原版 LIGHT 背光完全不受影响；KEY 选框内置三态 OFF(0) / ON(1) / ON+AR(2 抗重放)，改值即时刷新同步字/白化/包长/频偏并掉电保存；"
                f"开启抗重放（ON+AR）后收发均走 12B SPECK-64/128 滚动码验签，拦截重放/篡改时主屏顶栏显示反白 [ATK] 告警；"
                f"C.Fn 第 {opt_page} 页第 {opt_row} 行 NO-OPT 设为 ON(1) 可彻底屏蔽关闭 S1/S2 光控引闪模式；"
                f"机顶直插 TTL 精准线性缺陷修复与 Master 0xB9/0xE0/0xE5 双兼容发射在默认固件中自动生效，无需机内菜单开关；"
                f"从机 RX 模式按 GR 键或拨轮可循环 16 分组（A..F / 0..9）；双键 CLEAR 复位全部新增项为默认"
            ),
            "toggle": f"C.Fn 菜单独立项 KEY（第 {key_page} 页第 {key_row} 行）：OFF 原版 / ON 私有密钥 / ON+AR 抗重放（即时生效）",
            "on_state": "ON(1) 为标准私有 KEY^(ID&0x7F)；ON+AR(2 抗重放) 额外启用 12B SPECK-64/128 滚动码 + 白化 + 频偏 + 4096 滑动窗 + KeeLoq 双帧重同步 + ATK 告警",
            "off_state": "恢复原版公式 50024/(ID+1)、PKTLEN=4、WHITE_DATA=0 与原版频点，100% 兼容原版引闪器",
            "indicator": f"C.Fn 顶栏显示 Ver 9.1.2，KEY=ON/ON+AR 时主屏顶栏显示 [KEY] 徽章，抗重放拦截攻击时显示 [ATK] 告警徽章",
            "side_effect": "无（原版 LIGHT 背光、CH、ID、无线模式与出厂复位全部 100% 保留）",
            "persistence": "是（KEY 三态与 NO-OPT 随原版参数页自动掉电保存，16 分组随参数记录 +0x0F 掉电保存；出厂复位与双键 CLEAR 全部归零）",
        },
        "options": [
            dict(antireplay.ANTI_REPLAY_OPTION),
            dict(DOTMATRIX_UI_OPTION),
            dict(DOTMATRIX_1024_OPTION),
            dict(DOTMATRIX_OVERDRIVE_OPTION),
            dict(speedlite_nttl.NATIVE_TTL_OPTION),
        ],
    }


# ---------------------------------------------------------------------------
# 核心 56 B SYNC_FN 构造（读取独立 settings[key_idx]：0=OFF, 1=ON, 2=ON+AR 抗重放）
# ---------------------------------------------------------------------------
def build_sync_function(spec: dict, key: int, ar_sync_phy: int | None = None) -> bytes:
    """构造 56 字节 Cortex-M0 同步字设置函数体（保持 KEY / KEY_FLAG_ADDR / 50024 原位偏移）。"""
    key = common.validate_key(key)
    sync_fn = spec["sync_fn"]
    flag_addr = spec["settings_base"] + int(spec["cfn_item_count"])
    key_lit = sync_fn + 0x2C
    flag_lit = sync_fn + 0x30
    orig_lit = sync_fn + ORIG_LITERAL_OFF

    code = bytearray()
    if ar_sync_phy is not None:
        code += struct.pack("<H", 0xB510)                               # +00 push {r4, lr}
        code += _ldr_lit_here(3, sync_fn + len(code), flag_lit)         # +02 ldr  r3, =KEY_FLAG_ADDR
        code += struct.pack("<H", 0x781B)                               # +04 ldrb r3, [r3]
        code += struct.pack("<H", 0x461C)                               # +06 mov  r4, r3 (跨 div_fn 保存 key_mode)
        code += struct.pack("<H", 0x2B00)                               # +08 cmp  r3, #0
        code += struct.pack("<H", 0xD104)                               # +0A bne  key_branch (+0x16)
        code += struct.pack("<H", 0x1C41)                               # +0C adds r1, r0, #1
        code += _ldr_lit_here(0, sync_fn + len(code), orig_lit)         # +0E ldr  r0, =50024
        code += _t_bl(sync_fn + len(code), spec["div_fn"])              # +10 bl   __aeabi_uidiv
        code += struct.pack("<H", 0xE001)                               # +14 b    call_phy (+0x1A)
        code += _ldr_lit_here(2, sync_fn + len(code), key_lit)          # +16 key_branch: ldr r2, =KEY
        code += struct.pack("<H", 0x4050)                               # +18 eors r0, r2 (KEY ^ ID)
        code += struct.pack("<H", 0x4621)                               # +1A call_phy: mov r1, r4
        code += _t_bl(sync_fn + len(code), ar_sync_phy)                 # +1C bl   ar_sync_phy(sync16, key_mode)
        code += struct.pack("<H", 0xBD10)                               # +20 pop  {r4, pc}
        while len(code) < 44:
            code += struct.pack("<H", 0xBF00)
    else:
        code += struct.pack("<H", 0xB510)                               # +00 push {r4, lr}
        code += _ldr_lit_here(3, sync_fn + len(code), flag_lit)         # +02 ldr  r3, =KEY_FLAG_ADDR
        code += struct.pack("<H", 0x781B)                               # +04 ldrb r3, [r3]
        code += struct.pack("<H", 0x2B00 | KEY_FLAG_ON_VALUE)           # +06 cmp  r3, #1 (ON)
        code += struct.pack("<H", 0xD004)                               # +08 beq  key_branch (+0x14)
        code += struct.pack("<H", 0x1C41)                               # +0A adds r1, r0, #1
        code += _ldr_lit_here(0, sync_fn + len(code), orig_lit)         # +0C ldr  r0, =50024
        code += _t_bl(sync_fn + len(code), spec["div_fn"])              # +0E bl   __aeabi_uidiv
        code += struct.pack("<H", 0xE001)                               # +12 b    write_sync (+0x18)
        code += _ldr_lit_here(2, sync_fn + len(code), key_lit)          # +14 key_branch: ldr r2, =KEY
        code += struct.pack("<H", 0x4050)                               # +16 eors r0, r2 (KEY ^ ID)
        code += _t_mov(4, 0)                                            # +18 write_sync: mov r4, r0
        code += _t_lsrs(1, 0, 8)                                        # +1A lsrs r1, r0, #8
        code += _t_movs_imm(0, 4)                                       # +1C movs r0, #4
        code += _t_bl(sync_fn + len(code), spec["write_reg"])           # +1E bl   CC2500_WriteReg
        code += _t_uxtb(1, 4)                                           # +22 uxtb r1, r4
        code += _t_movs_imm(0, 5)                                       # +24 movs r0, #5
        code += _t_bl(sync_fn + len(code), spec["write_reg"])           # +26 bl   CC2500_WriteReg
        code += struct.pack("<H", 0xBD10)                               # +2A pop  {r4, pc}
    assert len(code) == 44, len(code)
    blob = bytes(code) + struct.pack("<III", key, flag_addr, common.ID_NUMERATOR)
    assert len(blob) == SYNC_FN_SIZE, len(blob)
    orig_func = bytes.fromhex(spec["orig_func"])
    assert blob[ORIG_LITERAL_OFF : ORIG_LITERAL_OFF + 4] == orig_func[ORIG_LITERAL_OFF : ORIG_LITERAL_OFF + 4]
    return blob


# ---------------------------------------------------------------------------
# 全 ROM 特征站点自动发现（点阵 UI / 功率表 / C.Fn 菜单 / 16 分组 / 光控 S1-S2 / 主从 RF / 抗重放）
# ---------------------------------------------------------------------------
_KEY_PILL_BITMAP = bytes([
    0x7C, 0xFE,
    0xFE ^ 0x38, 0xFE ^ 0x44, 0xFE ^ 0x38, 0xFE ^ 0x10, 0xFE ^ 0x18, 0xFE ^ 0x10, 0xFE ^ 0x18,
    0xFE, 0xFE,
    0xFE ^ 0x7C, 0xFE ^ 0x10, 0xFE ^ 0x28, 0xFE ^ 0x44, 0xFE,
    0xFE ^ 0x7C, 0xFE ^ 0x54, 0xFE ^ 0x54, 0xFE ^ 0x44, 0xFE,
    0xFE ^ 0x60, 0xFE ^ 0x10, 0xFE ^ 0x0C, 0xFE ^ 0x10, 0xFE ^ 0x60,
    0xFE, 0x7C,
])

_ATK_PILL_BITMAP = bytes([
    0x7C,
    0xFE ^ 0x3C, 0xFE ^ 0x50, 0xFE ^ 0x3C, 0xFE,
    0xFE ^ 0x40, 0xFE ^ 0x7C, 0xFE ^ 0x40, 0xFE,
    0xFE ^ 0x7C, 0xFE ^ 0x10, 0xFE ^ 0x28, 0xFE ^ 0x44,
    0x7C,
])


def _find_tx_hss46_sites(rom: bytes) -> list[tuple[int, int]]:
    """自动定位 Master TX 高速同步(HSS) 1/128 (0x46) 功率钳位点，返回 [(cmp_va, mov_va), ...]。

    仅匹配前 12 字节内紧邻 `lsls rY, rY, #0x1b; bpl`（HSS 位判定）的 `cmp rX, #0x46; bls ...; movs rX, #0x46`，
    精准覆盖 V860III 全 5 卡口 Master TX 引闪下限钳位，绝不误伤造型灯或子闪光灯。
    """
    out: list[tuple[int, int]] = []
    n = len(rom)
    for off in range(16, n - 10, 2):
        hw0 = struct.unpack_from("<H", rom, off)[0]
        if (hw0 & 0xF8FF) != 0x2846:
            continue
        r = (hw0 >> 8) & 7
        hw1, hw2 = struct.unpack_from("<HH", rom, off + 2)
        if (hw1 & 0xFF00) != 0xD900:
            continue
        mov46 = 0x2046 | (r << 8)
        cmpff = 0x28FF | (r << 8)
        mov_off = None
        if hw2 == mov46:
            mov_off = off + 4
        elif hw2 == cmpff:
            hw3, hw4 = struct.unpack_from("<HH", rom, off + 6)
            if (hw3 & 0xFF00) == 0xD000 and hw4 == mov46:
                mov_off = off + 8
        if mov_off is None:
            continue
        # 确认前 12 字节内存在 lsls rY, rY, #0x1b (0x06C0..0x06FF) + bpl (0xD5xx)
        has_hss = False
        for back in range(off - 12, off - 2, 2):
            hb0, hb1 = struct.unpack_from("<HH", rom, back)
            if (hb0 & 0xFFC0) == 0x06C0 and (hb1 & 0xFF00) == 0xD500:
                has_hss = True
                break
        if has_hss:
            out.append((BASE + off, BASE + mov_off))
    return out


def _find_t81_m50_sites(
    rom: bytes,
    t81: int,
    t81b: int,
    is_dual: bool = False,
) -> tuple[list[int], list[int]]:
    """定位全部引用 T81/T81b 的函数体内 `movs r?, #0x50` 及 V1C 双表步长 `0xA2`。"""
    n = len(rom)
    m50_addrs: set[int] = set()
    ma2_addrs: set[int] = set()
    for tbl in (t81, t81b):
        for lo in range(0, n - 4, 2):
            if rom[lo : lo + 4] != struct.pack("<I", tbl):
                continue
            lit = BASE + lo
            for uo in range(max(0, lo - 1024), lo, 2):
                hw = struct.unpack_from("<H", rom, uo)[0]
                if (hw & 0xF800) != 0x4800:
                    continue
                if (((BASE + uo + 4) & ~3) + ((hw & 0xFF) << 2)) != lit:
                    continue
                fn_s = max(0, uo - 0x280)
                for p in range(uo, max(0, uo - 0x280), -2):
                    if (struct.unpack_from("<H", rom, p)[0] & 0xFF00) == 0xB500:
                        fn_s = p
                        break
                for k in range(fn_s, lo, 2):
                    hw_k = struct.unpack_from("<H", rom, k)[0]
                    if (hw_k & 0xF8FF) == 0x2050:
                        if k >= 4:
                            p4, p2 = struct.unpack_from("<HH", rom, k - 4)
                            if (p4 & 0xF8FF) == 0x2850 and (p2 & 0xFF00) == 0xD900:
                                continue
                        m50_addrs.add(BASE + k)
                    if is_dual and (hw_k & 0xF8FF) == 0x20A2:
                        if uo - 0x28 <= k <= uo + 0x10:
                            ma2_addrs.add(BASE + k)
    return sorted(m50_addrs), sorted(ma2_addrs)


def _discover_dotmatrix_sites(rom: bytes) -> dict:
    """从原始固件镜像自动逆向定位点阵屏 UI 与 1/1024 / 1.1/1 功率改造全部特征站点。"""
    n = len(rom)

    # 1. clear_fb -> 帧缓冲区基址 fb_addr (168x96, 12 pages x 168 B = 2016 B)
    fb_addr = None
    for o in range(0, n - 8, 2):
        if rom[o : o + 2] == b"\xa8\x2a" and b"\x15\x24" in rom[max(0, o - 96) : o]:
            for b in range(o - 4, max(0, o - 120), -2):
                if rom[b : b + 2] == b"\xf0\xb5":
                    for k in range(b, b + 16, 2):
                        hw = struct.unpack_from("<H", rom, k)[0]
                        if (hw & 0xF800) == 0x4800:
                            lit = ((BASE + k + 4) & ~3) + ((hw & 0xFF) << 2)
                            val = struct.unpack_from("<I", rom, _off(lit))[0]
                            if 0x20000000 <= val < 0x20003000:
                                fb_addr = val
                                break
                    break
            break
    if fb_addr is None:
        raise ValueError("未找到点阵帧缓冲区地址 fb_addr")

    # 2. 主界面分发尾块 hc
    hcs = [
        BASE + o
        for o in range(0, n - 24, 2)
        if rom[o : o + 2] == b"\xa0\x21"
        and rom[o + 4 : o + 6] == b"\x00\x20"
        and (struct.unpack_from("<H", rom, o + 6)[0] & 0xF800) == 0xF000
        and (struct.unpack_from("<H", rom, o + 14)[0] & 0xF800) == 0xF000
        and (struct.unpack_from("<H", rom, o + 22)[0] & 0xF800) == 0xF000
    ]
    if len(hcs) != 1:
        raise ValueError(f"主屏状态尾块特征数量异常: {[hex(x) for x in hcs]}")
    hc = hcs[0]
    ui_hook_site = hc + 0x16
    draw_batt_orig = _dec_bl(rom, ui_hook_site)
    oncam_fn = _dec_bl(rom, hc - 0x12)
    assert draw_batt_orig is not None and oncam_fn is not None

    # 3. 功率 LUT: T101 / T81 与 T101_b / T81_b
    t101 = None
    for o in range(0x10000, n - 202, 2):
        vals101 = struct.unpack_from("<101H", rom, o)
        if (
            vals101[100] in (5530, 5000, 4500)
            and 25 <= vals101[0] <= 45
            and all(vals101[i] <= vals101[i + 1] for i in range(99))
        ):
            t101 = BASE + o
            break
    if t101 is None:
        raise ValueError("未找到 101 档 IGBT 主脉宽表 T101")

    idx81 = rom.find(rom[_off(t101) + 40 : _off(t101) + 202], 0x10000, _off(t101))
    if idx81 == -1:
        raise ValueError("未找到 81 档手动脉宽表 T81")
    t81 = BASE + idx81
    t81b = t101b = None
    for bo in range(_off(t101) + 202, n - 202, 2):
        sub = rom[bo + 40 : bo + 202]
        if any(sub):
            prev = rom.find(sub, idx81 + 162, bo)
            if (
                prev != -1
                and rom.count(struct.pack("<I", BASE + prev)) == 2
                and rom.count(struct.pack("<I", BASE + bo)) >= 1
            ):
                t81b, t101b = BASE + prev, BASE + bo
                break
    if t81b is None or t101b is None:
        raise ValueError("未找到次级脉宽表 T81b / T101b")

    r81 = [BASE + o for o in range(0, n - 4, 2) if rom[o : o + 4] == struct.pack("<I", t81)]
    r81b = [BASE + o for o in range(0, n - 4, 2) if rom[o : o + 4] == struct.pack("<I", t81b)]
    if len(r81) != 3 or len(r81b) != 2:
        raise ValueError(f"T81/T81b 字面量引用计数异常: {len(r81)}/{len(r81b)}")

    is_dual = (
        _off(t101) + 404 <= n
        and rom[_off(t101) + 242 : _off(t101) + 404] == rom[idx81 + 162 : idx81 + 324]
    )
    m50_sites, ma2_sites = _find_t81_m50_sites(rom, t81, t81b, is_dual=is_dual)

    # 4. Canon 大段零填充代码洞 (>= 180 B) —— 非 C 卡口为 []
    canon_caves: list[tuple[int, int]] = []
    run_s: int | None = None
    for o in range(max(0, n - 0x2000), n, 2):
        if rom[o : o + 2] == b"\x00\x00":
            if run_s is None:
                run_s = BASE + o
        else:
            if run_s is not None and (BASE + o) - run_s >= 180:
                canon_caves.append((run_s, (BASE + o) - run_s))
            run_s = None
    if run_s is not None and (BASE + n) - run_s >= 180:
        canon_caves.append((run_s, (BASE + n) - run_s))

    # 5. step_fn (362 B 孤立功率步进函数)
    steps = [
        BASE + o
        for o in range(0, n - 16, 2)
        if rom[o : o + 4] == b"\x00\xb5\x00\x28" and rom[o + 5 : o + 8] == b"\xd0\xff\x29"
    ]
    if len(steps) != 1:
        raise ValueError(f"step_fn 特征数量异常: {[hex(x) for x in steps]}")
    step_start = steps[0]
    end_o = rom.find(b"\x08\x46\x00\xbd", _off(step_start), _off(step_start) + 0x190)
    if end_o == -1:
        raise ValueError("未找到 step_fn 结束标记")
    step_size = (BASE + end_o + 4) - step_start

    # 6. fl / rf / cam
    fls = [
        BASE + o
        for o in range(0, n - 12, 2)
        if rom[o] == 0x14
        and (rom[o + 1] & 0xF8) == 0x38
        and rom[o + 2] == 0x3D
        and (rom[o + 3] & 0xF8) == 0x28
        and rom[o + 5] == 0xD3
    ]
    if len(fls) != 1:
        raise ValueError(f"fl_fn 特征数量异常: {[hex(x) for x in fls]}")
    fl0 = fls[0]
    fl_m50 = [
        BASE + o
        for o in range(_off(fl0) - 16, _off(fl0), 2)
        if (struct.unpack_from("<H", rom, o)[0] & 0xF0FF) == 0x2050
    ]
    if len(fl_m50) != 2:
        raise ValueError(f"fl_fn #0x50 数量异常: {[hex(x) for x in fl_m50]}")

    rfs = [
        BASE + o
        for o in range(0, n - 16, 2)
        if rom[o : o + 2] == b"\x50\x2a"
        and rom[o + 5] in (0xD8, 0xD9)
        and rom[o + 6 : o + 8] == b"\xff\x2a"
        and rom[o + 9] == 0xD0
        and rom[o + 10] == 0x50
        and rom[o + 11] in (0x21, 0x22)
    ]
    if len(rfs) != 2:
        raise ValueError(f"rf_fn 0xA9 功率边界数量异常: {[hex(x) for x in rfs]}")

    cams = [
        BASE + o
        for o in range(0, n - 12, 2)
        if rom[o : o + 6] == b"\x50\x28\x00\xd3\x50\x20"
    ]
    if len(cams) != 1:
        raise ValueError(f"cam_fn 热靴功率夹紧数量异常: {[hex(x) for x in cams]}")
    cam_site = cams[0]

    # 7. big_power x2 & sml_power
    big_raw = [
        BASE + o
        for o in range(0, n - 20, 2)
        if rom[o : o + 4] in (b"\x50\x21\x08\x1a", b"\x50\x20\x40\x1a")
        and rom[o + 6 : o + 8] in (b"\x0a\x20", b"\x0a\x21")
    ]
    if len(big_raw) != 2:
        raise ValueError(f"big_power 数量异常: {[hex(x) for x in big_raw]}")
    big_sites: list[tuple[int, bool, int, int]] = []
    for bp in big_raw:
        bo = _off(bp)
        is_r1 = rom[bo : bo + 4] == b"\x50\x20\x40\x1a"
        f24 = None
        for k in range(bo + 0x38, bo + 0x80, 2):
            if rom[k : k + 2] == b"\x01\x22":
                for j in range(k + 2, k + 10, 2):
                    t = _dec_bl(rom, BASE + j)
                    if t is not None:
                        f24 = t
                        break
                break
        idx_b = rom.find(b"\x01\x98\x00\x28", bo + 0x70, bo + 0xC8)
        if f24 is None or idx_b == -1 or rom[idx_b + 5] != 0xD0:
            raise ValueError(f"big_power 0x{bp:08X} font24/hret 解析失败")
        # Thumb-1 B<cc> 位于 BASE + idx_b + 4，PC = (BASE + idx_b + 4) + 4 = BASE + idx_b + 8！
        hret = BASE + idx_b + 8 + (rom[idx_b + 4] << 1)
        prev_hw = struct.unpack_from("<H", rom, _off(hret) - 2)[0]
        if (prev_hw & 0xF800) == 0xF000:
            raise ValueError(f"big_power 0x{bp:08X} hret=0x{hret:08X} 落入 BL 半字内部！")
        big_sites.append((bp, is_r1, hret, f24))

    smls = [
        BASE + o
        for o in range(0, n - 12, 2)
        if rom[o : o + 6] == b"\xf7\xb5\x50\x20\x80\x1a"
    ]
    if len(smls) != 1:
        raise ValueError(f"sml_power 数量异常: {[hex(x) for x in smls]}")
    sml0 = smls[0]
    so = _off(sml0)
    f16y = None
    for k in range(so + 0x48, so + 0x70, 2):
        if rom[k : k + 2] == b"\x47\x22":
            for j in range(k + 2, k + 10, 2):
                t = _dec_bl(rom, BASE + j)
                if t is not None:
                    f16y = t
                    break
            break
    if f16y is None:
        raise ValueError(f"sml_power 0x{sml0:08X} font16y 解析失败")

    # 8. vcomp 与 5500 字面量
    vc_call = rom.find(b"\xFF\x22\xF0\x32")
    if vc_call == -1:
        raise ValueError("未找到电容电压补偿调用特征")
    vcomp_fn = None
    for k in range(vc_call, min(n - 4, vc_call + 14), 2):
        t = _dec_bl(rom, BASE + k)
        if t is not None:
            vcomp_fn = t
            break
    if vcomp_fn is None:
        raise ValueError("vcomp 函数 BL 解码失败")
    vcomp_lit = None
    for k in range(_off(vcomp_fn), min(n - 2, _off(vcomp_fn) + 0x34), 2):
        hw = struct.unpack_from("<H", rom, k)[0]
        if (hw & 0xF800) == 0x4800:
            la = ((BASE + k + 4) & ~3) + ((hw & 0xFF) << 2)
            if struct.unpack_from("<I", rom, _off(la))[0] == 5500:
                vcomp_lit = la
                break
    if vcomp_lit is None or rom.count(struct.pack("<I", 5500)) != 1:
        raise ValueError("vcomp 5500 字面量定位或唯一性校验失败")
    vcomp_check = vcomp_lit - 0x1C
    vc_hw0, vc_hw1 = struct.unpack_from("<HH", rom, _off(vcomp_check))
    if vc_hw0 != 0x4291 or (vc_hw1 & 0xFF00) != 0xD200:
        raise ValueError(f"vcomp cmp r1,r2;bhs 校验失败 @0x{vcomp_check:08X}")

    # 9. 启动槽与独立 1.1/1 LUT/触发钩子位点
    if rom[0x10:0x2C] != b"\x00" * 28 or rom[0x30:0x38] != b"\x00" * 8:
        raise ValueError("ARMv6-M 保留向量槽 [4..10]/[12..13] 非全零")
    cc_refs = sum(
        1
        for k in range(0, n - 2, 2)
        if (struct.unpack_from("<H", rom, k)[0] & 0xF800) == 0x4800
        and (((BASE + k + 4) & ~3) + ((struct.unpack_from("<H", rom, k)[0] & 0xFF) << 2)) == _MAIN_PTR_ADDR
    )
    if cc_refs != 1:
        raise ValueError(f"0x{_MAIN_PTR_ADDR:08X} 引用数异常: {cc_refs}")
    main_fn = struct.unpack_from("<I", rom, _off(_MAIN_PTR_ADDR))[0]

    twin_hooks: list[tuple[str, int, int]] = []
    twin_fns: list[int] = []
    for k in range(0, n - 24, 2):
        if rom[k : k + 4] == b"\xc0\xb2\x08\x70" and rom[k + 5 : k + 12] == b"\x49\x40\x00\x08\x5a\x70\x47":
            twin_hooks.append(("std", BASE + k + 4, 8))
            twin_fns.append(BASE + k - 14)
        elif rom[k : k + 4] == b"\xc0\xb2\x08\x70" and rom[k + 14 : k + 22] == b"\x89\x18\x40\x00\x08\x5a\x70\x47":
            twin_hooks.append(("v1c", BASE + k + 12, 10))
            twin_fns.append(BASE + k - 14)
    if len(twin_hooks) != 2:
        raise ValueError(f"手动 LUT 双子函数数量异常: {twin_hooks}")

    vc_trig_callers: list[int] = []
    for k in range(0, n - 4, 2):
        if _dec_bl(rom, BASE + k) == vcomp_fn:
            is_twin = False
            for j in range(max(0, k - 0x18), k, 2):
                tgt = _dec_bl(rom, BASE + j)
                if tgt is not None and any(abs(tgt - tf) <= 4 for tf in twin_fns):
                    is_twin = True
                    break
            if not is_twin:
                vc_trig_callers.append(BASE + k)
    if len(vc_trig_callers) != 1:
        raise ValueError(f"FLASH_TRIG vcomp 主调用点数量异常: {[hex(x) for x in vc_trig_callers]}")
    tc = vc_trig_callers[0]
    tco = _off(tc)
    if rom[tco - 0x12 : tco - 0x0C] == b"\x02\x70\x50\x00\x08\x5a":
        trig_info: dict = {"kind": "canon", "addr": tc - 0x12}
    elif rom[tco - 0x10 : tco - 0x0C] == b"\x48\x00\x10\x5a":
        trig_info = {"kind": "nikon", "addr": tc - 0x10}
    else:
        m_hw0, m_hw1 = struct.unpack_from("<HH", rom, tco - 0x10)
        if (m_hw0 & 0xFF00) == 0x4800 and m_hw1 in (0x5B00, 0x5A80):
            m_info = ("m4", tc - 0x10, "r2" if m_hw1 == 0x5B00 else "r1")
        else:
            p_hw0, p_hw1, p_hw2 = struct.unpack_from("<HHH", rom, tco - 0x12)
            if not ((p_hw0 & 0xFF00) == 0x4800 and p_hw1 == 0x7039 and p_hw2 == 0x5B40):
                raise ValueError(f"SFOP FLASH_TRIG M 特征异常 @0x{tc:08X}")
            m_info = ("m6_v1p", tc - 0x12, "r1")
        rpt_info = None
        for o in range(tco + 0x14, tco + 0x38, 2):
            h0, h1, h2, h3 = struct.unpack_from("<HHHH", rom, o)
            if (h0 & 0xFF00) == 0x4800 and h1 == 0x0049 and h2 == 0x5A40 and (h3 & 0xF800) == 0xE000:
                rpt_info = (BASE + o, "r1")
                break
            if h0 == 0x0041 and (h1 & 0xFF00) == 0x4800 and h2 == 0x5A40 and (h3 & 0xF800) == 0xE000:
                rpt_info = (BASE + o, "r0")
                break
        if rpt_info is None:
            raise ValueError(f"SFOP FLASH_TRIG RPT 特征定位失败 @0x{tc:08X}")
        trig_info = {
            "kind": "sfop",
            "m_kind": m_info[0],
            "m_addr": m_info[1],
            "m_reg": m_info[2],
            "rpt_addr": rpt_info[0],
            "rpt_reg": rpt_info[1],
        }

    rf0, rf1 = rfs
    hw_str0 = struct.unpack_from("<H", rom, _off(rf0 + 2))[0]
    hw_str1 = struct.unpack_from("<H", rom, _off(rf1 + 2))[0]
    if hw_str0 != hw_str1:
        raise ValueError(f"RF 0xA9 存储寄存器不一致: {hw_str0:04X} != {hw_str1:04X}")
    rf_rn, rf_rm = (hw_str0 >> 3) & 7, (hw_str0 >> 6) & 7
    rf0_bls = struct.unpack_from("<H", rom, _off(rf0 + 4))[0] & 0xFF
    if rf0_bls >= 0x80:
        rf0_bls -= 256
    rf0_exit = rf0 + 4 + 4 + (rf0_bls << 1)

    oem_top = struct.unpack_from("<H", rom, _off(t101) + 200)[0]
    if oem_top not in _OVERDRIVE_PULSE_MAP or struct.unpack_from("<H", rom, _off(t81) + 160)[0] != oem_top:
        raise ValueError(f"满功率基线脉宽异常: T101[100]={oem_top}")

    return {
        "fb_addr": fb_addr,
        "fb_page2": fb_addr + 336,
        "hc": hc,
        "ui_hook_site": ui_hook_site,
        "draw_batt_orig": draw_batt_orig,
        "oncam_fn": oncam_fn,
        "t81": t81,
        "t101": t101,
        "r81": r81,
        "t81b": t81b,
        "t101b": t101b,
        "r81b": r81b,
        "is_dual": is_dual,
        "oem_top": oem_top,
        "overdrive_us": _OVERDRIVE_PULSE_MAP[oem_top],
        "vcomp_fn": vcomp_fn,
        "vcomp_lit": vcomp_lit,
        "vcomp_check": vcomp_check,
        "main_fn": main_fn,
        "twin_hooks": twin_hooks,
        "twin_fns": twin_fns,
        "trig_info": trig_info,
        "rf_rn": rf_rn,
        "rf_rm": rf_rm,
        "rf0_exit": rf0_exit,
        "m50_sites": m50_sites,
        "ma2_sites": ma2_sites,
        "canon_caves": canon_caves,
        "step_start": step_start,
        "step_size": step_size,
        "fl0": fl0,
        "fl_m50": fl_m50,
        "rf_sites": rfs,
        "cam_site": cam_site,
        "big_sites": big_sites,
        "sml_site": sml0,
        "font16y": f16y,
        "tx_hss46_sites": _find_tx_hss46_sites(rom),
    }


def _discover_extended_sites(rom: bytes, spec: dict, dm: dict) -> dict:
    """自动发现 C.Fn 菜单扩容 / Ver 9.1.2 / 16 分组 / 光控 NO-OPT / step_all / rpt_step / Master TX 站点。"""
    n = len(rom)
    sbase = spec["settings_base"]
    cfn_tbl = spec["cfn_max_table_addr"]
    sync_fn = spec["sync_fn"]
    dec_fn = spec["dec_fn"]
    inc_fn = spec["inc_fn"]
    dg16 = spec["draw_glyph16"]
    orig_cnt = int(spec["cfn_item_count"])
    is_canon = len(dm["canon_caves"]) >= 2
    is_olympus = spec["mount"].lower().startswith("olymp")

    # 1) C.Fn dec_wrap & inc_wrap (item count N -> N+2)
    dec_wrap = None
    for o in range(_off(dec_fn) + 0x50, _off(dec_fn) + 0xA0, 2):
        h0, h1 = struct.unpack_from("<HH", rom, o)
        if (h0 & 0xF8FF) == 0x2800 and (h1 & 0xFF00) == 0xD000:
            t = o + 6 + ((h1 & 0xFF) << 1)
            if t < _off(dec_fn) + 0xB0:
                ht = struct.unpack_from("<H", rom, t)[0]
                if (ht & 0xF800) == 0x2000 and (ht & 0xFF) == (orig_cnt - 1):
                    dec_wrap = BASE + t
                    break
    if dec_wrap is None:
        raise ValueError(f"{spec['id']}: 未找到 C.Fn dec_wrap (orig_cnt={orig_cnt})")

    inc_wrap = None
    for o in range(_off(inc_fn) + 0x50, _off(inc_fn) + 0xA8, 2):
        h0, h1 = struct.unpack_from("<HH", rom, o)
        if (h0 & 0xF8FF) == (0x2800 | (orig_cnt - 1)) and (h1 & 0xFF00) == 0xD900:
            inc_wrap = BASE + o
            break
    if inc_wrap is None:
        raise ValueError(f"{spec['id']}: 未找到 C.Fn inc_wrap (orig_cnt={orig_cnt})")

    # 2) Boot validator loop count (`cmp rX, #0x0c; blo`)
    cfn_tbl_b = struct.pack("<I", cfn_tbl)
    boot_cnt = None
    for o in range(0, n - 4, 2):
        if rom[o : o + 4] == cfn_tbl_b:
            lit = BASE + o
            for uo in range(max(0, o - 1024), o, 2):
                hw = struct.unpack_from("<H", rom, uo)[0]
                if (hw & 0xF800) == 0x4800 and (((BASE + uo + 4) & ~3) + ((hw & 0xFF) << 2)) == lit:
                    for k in range(uo, min(n - 4, uo + 48), 2):
                        hk, hk2 = struct.unpack_from("<HH", rom, k)
                        if (hk & 0xF8FF) == 0x280C and (hk2 & 0xFF00) == 0xD300:
                            boot_cnt = BASE + k
                            break
    if boot_cnt is None:
        raise ValueError(f"{spec['id']}: 未找到 C.Fn 上电校验循环上限 boot_cnt")

    # 3) cfn_draw header, Page 0, p1_tramp, p0_cave, hl_addr, hl_val_fn, sb_loop
    hdr_start = hdr_end = None
    for o in range(0, n - 32, 2):
        if rom[o : o + 2] == b"\x2a\x27":
            for j in range(o + 2, o + 16, 2):
                if _dec_bl(rom, BASE + j) == dg16 and b"\x1f\x22" in rom[max(0, o - 140) : o]:
                    hdr_end = BASE + j + 4
                    p_v = rom.rfind(b"\x1f\x22", max(0, o - 140), o)
                    for b in range(p_v - 4, max(0, p_v - 16), -2):
                        if rom[b : b + 2] == b"\x00\xd9":
                            hdr_start = BASE + b + 4
                            break
                    break
            if hdr_start is not None:
                break
    if hdr_start is None or hdr_end is None:
        raise ValueError(f"{spec['id']}: 未找到 cfn_draw 顶栏区间")

    cfn_entry = None
    for b in range(_off(hdr_start), max(0, _off(hdr_start) - 0x40), -2):
        if rom[b : b + 2] == b"\xf0\xb5":
            cfn_entry = BASE + b
            break
    if cfn_entry is None:
        raise ValueError(f"{spec['id']}: 未找到 cfn_draw 入口")

    p0_s = hdr_end + 0x1C
    hw_beq1 = struct.unpack_from("<H", rom, _off(hdr_end) + 0x14)[0]
    p1_tramp = hdr_end + 0x14 + 4 + ((hw_beq1 & 0xFF) << 1)
    hw_b1 = struct.unpack_from("<H", rom, _off(p1_tramp))[0]
    off_b1 = hw_b1 & 0x7FF
    if off_b1 & 0x400:
        off_b1 -= 0x800
    p1_s = p1_tramp + 4 + (off_b1 << 1)
    p0_cave = p1_tramp + 4
    p0_cave_sz = p1_s - p0_cave
    if p0_cave_sz < 360:
        raise ValueError(f"{spec['id']}: p0_cave 空间不足: {p0_cave_sz} B")

    hl_addr = sp_off = hl_val_fn = None
    for pat, spo in ((b"\xff\x21\x07\x98", 0x1C), (b"\xff\x21\x08\x98", 0x20)):
        hp = rom.find(pat, _off(hdr_end), _off(hdr_end) + 0x1000)
        if hp != -1:
            hl_addr = BASE + hp
            sp_off = spo
            hl_val_fn = _dec_bl(rom, hl_addr - 4)
            break
    if hl_addr is None or hl_val_fn is None or sp_off is None:
        raise ValueError(f"{spec['id']}: 未找到 cfn_draw hl_addr / hl_val_fn")

    sbo = rom.find(b"\x00\x78\x02\x21", _off(hl_addr), _off(hl_addr) + 0x160)
    if sbo == -1:
        raise ValueError(f"{spec['id']}: 未找到 cfn_draw 滚动条循环 sb_loop")
    sb_loop = BASE + sbo

    # 4) Factory Default (fdef) & 2-Button CLEAR (clr_sync)
    fdef_o = rom.find(b"\x14\x23\x43\x71")
    if fdef_o == -1:
        raise ValueError(f"{spec['id']}: 未找到 fdef")
    fdef_addr = BASE + fdef_o

    sync_callers = [BASE + o for o in range(0, n - 4, 2) if _dec_bl(rom, BASE + o) == sync_fn]
    clr_cands = [
        c for c in sync_callers
        if rom[_off(c) - 2 : _off(c)] == b"\xa0\x79"
        and (b"\x14\x20" in rom[_off(c) - 28 : _off(c)] or b"\x14\x21" in rom[_off(c) - 28 : _off(c)])
    ]
    if len(clr_cands) != 1:
        raise ValueError(f"{spec['id']}: CLEAR sync 调用点数量异常: {[hex(x) for x in clr_cands]}")
    clr_sync = clr_cands[0]

    # 5) step_all (114 B) & rpt_step (104 B)
    step_fn = dm["step_start"]
    step_all = None
    for o in range(0, n - 4, 2):
        if _dec_bl(rom, BASE + o) == step_fn and b"\x50\x29" in rom[max(0, o - 80) : o + 20]:
            for p in range(o, max(0, o - 120), -2):
                if (struct.unpack_from("<H", rom, p)[0] & 0xFF00) == 0xB500:
                    step_all = BASE + p
                    break
            break
    if step_all is None:
        raise ValueError(f"{spec['id']}: 未找到 step_all")
    sa_end_o = rom.find(b"\xf0\xbd", _off(step_all) + 90, _off(step_all) + 130)
    if sa_end_o == -1:
        raise ValueError(f"{spec['id']}: 未找到 step_all 结尾")
    sa_code_sz = (BASE + sa_end_o + 2) - step_all
    sa_lit0 = BASE + (((sa_end_o + 2) + 3) & ~3)
    sa_gmode, sa_gpwr = struct.unpack_from("<II", rom, _off(sa_lit0))
    sa_cmp50 = BASE + rom.find(b"\x50\x29", _off(step_all), sa_end_o)

    rpt_step = rpt_sz = None
    for o in range(0, n - 12, 2):
        if rom[o : o + 2] == b"\x46\x29" and rom[o + 4 : o + 6] == b"\x50\x29":
            for p in range(o, max(0, o - 100), -2):
                if rom[p : p + 4] == b"\x00\x28\x0b\xd0":
                    rpt_step = BASE + p
                    break
            for e in range(o + 8, o + 48, 2):
                if (struct.unpack_from("<H", rom, e)[0] & 0xFF00) == 0xB500:
                    rpt_sz = (BASE + e) - rpt_step
                    break
            break
    if rpt_step is None or rpt_sz != 104:
        raise ValueError(f"{spec['id']}: rpt_step 定位失败 ({rpt_step}, {rpt_sz})")

    # 6) 16 Groups: rx_a9, draw_gr, bold_gr_fn, sgr_ui, gr_btn, dial_gr_dec, dial_gr_inc
    rxa9_o = rom.find(b"\xf8\xb5\x50\x28\x04\xd0")
    if rxa9_o == -1:
        raise ValueError(f"{spec['id']}: 未找到 rx_a9")
    rx_a9 = BASE + rxa9_o

    # 6b) 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5): 解析 rx_a9 switch8 表 (case 0xB9/0xC0) 与 48B delay_us 去重洞
    def _dec_ldr_pc(va: int) -> int | None:
        hw = struct.unpack_from("<H", rom, _off(va))[0]
        if (hw & 0xF800) != 0x4800:
            return None
        lit_va = ((va + 4) & ~3) + ((hw & 0xFF) << 2)
        return struct.unpack_from("<I", rom, _off(lit_va))[0]

    def _follow_b16(va: int) -> int:
        hw = struct.unpack_from("<H", rom, _off(va))[0]
        if (hw & 0xF800) == 0xE000:
            imm = hw & 0x7FF
            if imm & 0x400:
                imm -= 0x800
            return va + 4 + (imm << 1)
        return va

    nttl_cur_g = _dec_ldr_pc(rx_a9 + 16)
    sw_bl = None
    for k in range(rx_a9 + 16, rx_a9 + 64, 2):
        if _dec_bl(rom, k) is not None:
            sw_bl = k
            break
    if nttl_cur_g is None or sw_bl is None:
        raise ValueError(f"{spec['id']}: rx_a9 switch8 解析失败")
    sw_tbl = sw_bl + 4
    b9_va = _follow_b16(sw_tbl + (rom[_off(sw_tbl) + 1 + 9] << 1))
    c0_va = _follow_b16(sw_tbl + (rom[_off(sw_tbl) + 1 + 16] << 1))
    nttl_ttl_ram = _dec_ldr_pc(b9_va)
    nttl_brand_ram = _dec_ldr_pc(c0_va)
    if nttl_ttl_ram is None or nttl_brand_ram is None:
        raise ValueError(f"{spec['id']}: case 0xB9/0xC0 目标 RAM 解析失败")

    dly_hits: list[int] = []
    pos_d = rom.find(_DELAY_US_PAT48)
    while pos_d != -1:
        dly_hits.append(BASE + pos_d)
        pos_d = rom.find(_DELAY_US_PAT48, pos_d + 2)
    if len(dly_hits) < 3:
        raise ValueError(f"{spec['id']}: 48B delay_us 副本不足 ({len(dly_hits)})")
    nttl_keep, nttl_c1, nttl_c2 = spec["delay_us"], dly_hits[1], dly_hits[2]
    nttl_callers = [
        BASE + o for o in range(0, n - 3, 2)
        if _dec_bl(rom, BASE + o) in (nttl_c1, nttl_c2)
    ]

    draw_gr = bold_gr_fn = draw_gr_bl = None
    dgo = rom.find(b"\xa8\x20\x44\x43")
    while dgo != -1:
        if b"\x2d\x1f\xeb\xb2" in rom[dgo : dgo + 12]:
            for p in range(dgo, dgo - 20, -2):
                if rom[p : p + 2] == b"\xf0\xb5":
                    draw_gr = BASE + p
                    draw_gr_bl = BASE + dgo - 4
                    bold_gr_fn = _dec_bl(rom, draw_gr_bl)
                    break
            break
        dgo = rom.find(b"\xa8\x20\x44\x43", dgo + 2)
    if draw_gr is None or bold_gr_fn is None or draw_gr_bl is None:
        raise ValueError(f"{spec['id']}: 未找到 draw_gr / bold_gr_fn")

    dg_callers = [BASE + k for k in range(0, n - 4, 2) if _dec_bl(rom, BASE + k) == draw_gr]
    sgr_ui = None
    for dc in dg_callers:
        for k in range(_off(dc) - 12, _off(dc), 2):
            hw = struct.unpack_from("<H", rom, k)[0]
            if (hw & 0xF800) == 0x4800:
                lit = ((BASE + k + 4) & ~3) + ((hw & 0xFF) << 2)
                val = struct.unpack_from("<I", rom, _off(lit))[0]
                if 0x20000000 <= val < 0x20003000:
                    sgr_ui = val
                    break
        if sgr_ui is not None:
            break
    if sgr_ui is None:
        raise ValueError(f"{spec['id']}: 未找到 sgr_ui")

    gr_btn = None
    b_ui = struct.pack("<I", sgr_ui)
    for k in range(0, n - 4, 2):
        if rom[k : k + 4] == b_ui:
            lit = BASE + k
            for uo in range(max(0, k - 1024), k, 2):
                hw = struct.unpack_from("<H", rom, uo)[0]
                if (hw & 0xF800) == 0x4800 and (((BASE + uo + 4) & ~3) + ((hw & 0xFF) << 2)) == lit:
                    if rom[uo + 16 : uo + 18] == b"\x18\x20":
                        gr_btn = BASE + uo
                        break
        if gr_btn is not None:
            break
    if gr_btn is None:
        raise ValueError(f"{spec['id']}: 未找到 gr_btn")

    sa_callers = [BASE + o for o in range(0, n - 4, 2) if _dec_bl(rom, BASE + o) == step_all]
    if len(sa_callers) != 4:
        raise ValueError(f"{spec['id']}: step_all 调用点数量异常: {len(sa_callers)}")
    dial_gr_dec = sa_callers[0] - (18 if is_canon else 20)
    dial_gr_dec_exit = sa_callers[0] + 4
    dial_gr_inc = sa_callers[1] - 20
    dial_gr_inc_exit = sa_callers[1] + 4

    # 7) Flash +0x0F (GR16 持久化空字节 — 注意 Flash Load 在全部 16 机型及 V1Pro Flash Save 均为叶函数 bx lr，
    #    严禁在叶函数内部插 BL 破坏 LR！统一改挂调用点 BL 包装器)
    fs0f_o = rom.find(b"\x8a\x70\xcb\x70\x0a\x68\xc2\x60")
    fs0f_kind = "v1"
    if fs0f_o == -1:
        fs0f_o = rom.find(b"\x8a\x70\x00\x22\xca\x70\x0a\x68\xc2\x60")
        fs0f_kind = "pro"
    fl0f_o = rom.find(b"\x82\x78\x1a\x70\x0a\x69")
    if fs0f_o == -1 or fl0f_o == -1:
        raise ValueError(f"{spec['id']}: Flash +0x0F 定位失败")
    fs0f_hook_site = BASE + fs0f_o + 2
    fl0f_hook_site = BASE + fl0f_o

    # 定位 Flash Load 叶函数入口 (ldr r0,[pc,..]; ldr r1,[pc,..])、RAM 源缓冲地址及调用点
    fl_entry = 0
    for k in range(fl0f_o - 0x60, max(0, fl0f_o - 0x80), -2):
        h0, h1 = struct.unpack_from("<HH", rom, k)
        if (h0 & 0xFF00) == 0x4800 and (h1 & 0xFF00) == 0x4900:
            fl_entry = BASE + k
            break
    if not fl_entry:
        raise ValueError(f"{spec['id']}: Flash Load 入口定位失败")
    fl_r1_hw = struct.unpack_from("<H", rom, _off(fl_entry + 2))[0]
    fl_src = struct.unpack_from("<I", rom, _off((((fl_entry + 2) + 4) & ~3) + (fl_r1_hw & 0xFF) * 4))[0]
    fl_callers = [BASE + o for o in range(0, n - 4, 2) if _dec_bl(rom, BASE + o) == fl_entry]
    if len(fl_callers) != 1:
        raise ValueError(f"{spec['id']}: Flash Load 调用点数量异常: {[hex(x) for x in fl_callers]}")
    fl_caller = fl_callers[0]

    # V1Pro Flash Save 也是叶函数 (ldr r1,[pc,..]; movs r2,#0x5c)，同样改挂调用点包装器
    fs_entry = 0
    fs_callers: list[int] = []
    if fs0f_kind == "pro":
        for k in range(fs0f_o - 0x50, max(0, fs0f_o - 0x90), -2):
            h0, h1 = struct.unpack_from("<HH", rom, k)
            if (h0 & 0xFF00) == 0x4900 and h1 == 0x225C:
                fs_entry = BASE + k
                break
        if not fs_entry:
            raise ValueError(f"{spec['id']}: V1Pro Flash Save 入口定位失败")
        fs_callers = [BASE + o for o in range(0, n - 4, 2) if _dec_bl(rom, BASE + o) == fs_entry]
        if not fs_callers:
            raise ValueError(f"{spec['id']}: V1Pro Flash Save 未找到调用点")

    # 8) Master TX rf_tx_a9 & tx_diff
    rf_tx_o = rom.find(b"\x10\xb5\xa9\x24")
    if rf_tx_o == -1 or rom[rf_tx_o + 0x10 : rf_tx_o + 0x14] != b"\x99\x70\xda\x70":
        raise ValueError(f"{spec['id']}: rf_tx_a9 定位失败")
    rf_tx_a9 = BASE + rf_tx_o
    txa9_callers = [BASE + o for o in range(0, n - 4, 2) if _dec_bl(rom, BASE + o) == rf_tx_a9]
    tx_diffs = [
        c for c in txa9_callers
        if b"\xbc\x21" in rom[_off(c) - 16 : _off(c)]
        and (b"\x8a\x42" in rom[_off(c) - 16 : _off(c)] or b"\x82\x42" in rom[_off(c) - 16 : _off(c)])
    ]
    if len(tx_diffs) != 1:
        raise ValueError(f"{spec['id']}: tx_diff 定位异常: {[hex(x) for x in tx_diffs]}")
    tx_diff = tx_diffs[0]
    tx_diff_cmp_site = tx_diff - (10 if is_canon else 12)
    tx_diff_st_site = tx_diff + 10
    tx_cache_off = rom[_off(tx_diff_st_site)]
    assert rom[_off(tx_diff_st_site) + 1 : _off(tx_diff_st_site) + 4] == b"\x30\x01\x55"

    # 9) S1/S2 光控引闪站点（NO-OPT 开关）
    o_ds12 = rom.find(b"\x97\x24\x01\x23\x1c\x22")
    if o_ds12 == -1:
        raise ValueError(f"{spec['id']}: 未找到 draw_s12")
    draw_s12 = BASE + o_ds12 - 6
    ds12_callers = [BASE + k for k in range(0, n - 4, 2) if _dec_bl(rom, BASE + k) == draw_s12]
    if len(ds12_callers) != 1:
        raise ValueError(f"{spec['id']}: draw_s12 调用点异常")
    s12_disp = ds12_callers[0]
    s12_ram = None
    for k in range(_off(s12_disp) - 16, _off(s12_disp) - 8, 2):
        hw = struct.unpack_from("<H", rom, k)[0]
        if (hw & 0xFF00) == 0x4800:
            s12_ram = struct.unpack_from("<I", rom, _off(((BASE + k + 4) & ~3) + ((hw & 0xFF) << 2)))[0]
            break
    if s12_ram is None:
        raise ValueError(f"{spec['id']}: 未找到 s12_ram")

    s12_b = struct.pack("<I", s12_ram)
    s12_btn = s12_btn_reg = s12_fire = None
    for k in range(0, n - 4, 2):
        if rom[k : k + 4] == s12_b:
            lit = BASE + k
            for uo in range(max(0, k - 1024), k, 2):
                hw = struct.unpack_from("<H", rom, uo)[0]
                if (hw & 0xF800) == 0x4800 and (((BASE + uo + 4) & ~3) + ((hw & 0xFF) << 2)) == lit:
                    w = rom[uo : uo + 16]
                    for r in range(8):
                        pat_inc = struct.pack("<HH", 0x1C40 | (r << 3) | r, 0xB2C0 | (r << 3) | r)
                        if pat_inc in w and struct.pack("<H", 0x2802 | (r << 8)) in w:
                            s12_btn = BASE + uo
                            s12_btn_reg = r
                            break
                    if b"\x00\x78\x01\x28\x02\xd0\x02\x28" in w:
                        s12_fire = BASE + uo
    if s12_btn is None or s12_btn_reg is None or s12_fire is None:
        raise ValueError(f"{spec['id']}: s12_btn/s12_fire 定位失败")

    # 10) 背光任务入口（用于 Unicorn 验证原版 LIGHT 未被劫持）
    sbase_b = struct.pack("<I", sbase)
    bl_task = None
    for k in range(0, n - 4, 2):
        if rom[k : k + 4] == sbase_b:
            lit = BASE + k
            for uo in range(max(0, k - 1024), k, 2):
                hw = struct.unpack_from("<H", rom, uo)[0]
                if (hw & 0xFF00) == 0x4800 and (((BASE + uo + 4) & ~3) + ((hw & 0xFF) << 2)) == lit:
                    if rom[uo + 4 : uo + 6] == b"\x00\x7a" and rom[uo - 2 : uo] == b"\xf8\xb5":
                        bl_task = BASE + uo - 2
                        break
        if bl_task is not None:
            break
    if bl_task is None:
        raise ValueError(f"{spec['id']}: 未找到背光任务入口 bl_task")

    return {
        "is_canon": is_canon,
        "is_olympus": is_olympus,
        "orig_cnt": orig_cnt,
        "key_idx": orig_cnt,
        "opt_idx": orig_cnt + 1,
        "key_flag_addr": sbase + orig_cnt,
        "opt_flag_addr": sbase + orig_cnt + 1,
        "dec_wrap": dec_wrap,
        "inc_wrap": inc_wrap,
        "boot_cnt": boot_cnt,
        "cfn_entry": cfn_entry,
        "hdr_start": hdr_start,
        "hdr_end": hdr_end,
        "p0_s": p0_s,
        "p1_tramp": p1_tramp,
        "p1_s": p1_s,
        "p0_cave": p0_cave,
        "p0_cave_sz": p0_cave_sz,
        "hl_addr": hl_addr,
        "sp_off": sp_off,
        "hl_val_fn": hl_val_fn,
        "sb_loop": sb_loop,
        "fdef_addr": fdef_addr,
        "clr_sync": clr_sync,
        "step_all": step_all,
        "sa_code_sz": sa_code_sz,
        "sa_lit0": sa_lit0,
        "sa_gmode": sa_gmode,
        "sa_gpwr": sa_gpwr,
        "sa_cmp50": sa_cmp50,
        "rpt_step": rpt_step,
        "rpt_sz": rpt_sz,
        "rx_a9": rx_a9,
        "nttl_cur_g": nttl_cur_g,
        "nttl_ttl_ram": nttl_ttl_ram,
        "nttl_brand_ram": nttl_brand_ram,
        "nttl_keep": nttl_keep,
        "nttl_c1": nttl_c1,
        "nttl_c2": nttl_c2,
        "nttl_callers": nttl_callers,
        "draw_gr": draw_gr,
        "draw_gr_bl": draw_gr_bl,
        "bold_gr_fn": bold_gr_fn,
        "sgr_ui": sgr_ui,
        "gr_btn": gr_btn,
        "dial_gr_dec": dial_gr_dec,
        "dial_gr_dec_exit": dial_gr_dec_exit,
        "dial_gr_inc": dial_gr_inc,
        "dial_gr_inc_exit": dial_gr_inc_exit,
        "fs0f_hook_site": fs0f_hook_site,
        "fs0f_kind": fs0f_kind,
        "fs_entry": fs_entry,
        "fs_callers": fs_callers,
        "fl0f_hook_site": fl0f_hook_site,
        "fl_entry": fl_entry,
        "fl_src": fl_src,
        "fl_caller": fl_caller,
        "rf_tx_a9": rf_tx_a9,
        "tx_diff": tx_diff,
        "tx_diff_cmp_site": tx_diff_cmp_site,
        "tx_diff_st_site": tx_diff_st_site,
        "tx_cache_off": tx_cache_off,
        "draw_s12": draw_s12,
        "s12_disp": s12_disp,
        "s12_ram": s12_ram,
        "s12_btn": s12_btn,
        "s12_btn_reg": s12_btn_reg,
        "s12_fire": s12_fire,
        "bl_task": bl_task,
    }


def _discover_antireplay_sites(rom: bytes, spec: dict, dm: dict, ext: dict) -> dict:
    """自动发现三层抗重放补丁站点（CC2500 init/set_channel/FIFO/write_reg/0x1A 与 C.Fn P1/P2 代码洞）。"""
    n = len(rom)
    wreg = spec["write_reg"]
    sf = spec["sync_fn"]

    # 1) cc2500_set_channel (sync_fn - 0x40) 与 32 信道 FREQ2/1/0 查表
    setch = sf - 0x40
    if rom[_off(setch) : _off(setch) + 4] != b"\x10\xb5\x04\x46":
        raise ValueError(f"{spec['id']}: cc2500_set_channel @0x{setch:08X} 前导字节不符")
    ftab = struct.unpack_from("<I", rom, _off(sf) - 4)[0]

    # 2) cc2500_read_fifo / cc2500_write_fifo 及底层 read_burst / write_burst
    rfifo = wfifo = None
    lo = max(0, _off(wreg) - 0x200)
    hi = min(n - 8, _off(wreg) + 0x200)
    for o in range(lo, hi, 2):
        if rom[o : o + 8] == b"\x0a\x46\x10\xb5\x01\x46\xff\x20":
            rfifo = BASE + o
        elif rom[o : o + 8] == b"\x0a\x46\x10\xb5\x01\x46\x7f\x20":
            wfifo = BASE + o
    if rfifo is None or wfifo is None:
        raise ValueError(f"{spec['id']}: 未找到 CC2500 rfifo/wfifo")
    rburst = _dec_bl(rom, rfifo + 8)
    wburst = _dec_bl(rom, wfifo + 8)
    if rburst is None or wburst is None:
        raise ValueError(f"{spec['id']}: 未解析到 read_burst/write_burst")

    # 3) 唯一 rfifo 调用点前的 0x1A 盲闪检查 + 4B TX 等待延迟 0x4B(600us)->0x78(960us)
    rf_callers = [BASE + o for o in range(0, n - 4, 2) if _dec_bl(rom, BASE + o) == rfifo]
    if len(rf_callers) != 1:
        raise ValueError(f"{spec['id']}: rfifo 调用点数量异常: {[hex(x) for x in rf_callers]}")
    rfc = rf_callers[0]
    if rom[_off(rfc) - 8 : _off(rfc) - 4] != b"\x1a\x28\x09\xd0":
        raise ValueError(f"{spec['id']}: rfifo 调用点前 0x1A 盲闪检查字节不符 @0x{rfc:08X}")
    chk1a_site = rfc - 10
    chk1a_ldrb = struct.unpack_from("<H", rom, _off(chk1a_site))[0]
    if chk1a_ldrb not in (0x7820, 0x7828):
        raise ValueError(f"{spec['id']}: chk1a ldrb 指令异常: 0x{chk1a_ldrb:04X}")

    wf_callers = [BASE + o for o in range(0, n - 4, 2) if _dec_bl(rom, BASE + o) == wfifo]
    if not wf_callers:
        raise ValueError(f"{spec['id']}: 未找到 wfifo 调用点")
    wfc0 = wf_callers[0]
    tx4b_site = None
    for o in range(_off(wfc0), min(n - 2, _off(wfc0) + 32), 2):
        hw = struct.unpack_from("<H", rom, o)[0]
        if hw in (0x204B, 0x214B):
            tx4b_site = BASE + o
            break
    if tx4b_site is None:
        raise ValueError(f"{spec['id']}: 未找到 TX 600us 等待常量 0x4B")

    # 4) cc2500_init 47 寄存器连续写序列 (376 B, 0x00..0x2E)
    init_s = init_e = None
    for o in range(4, n - 4, 2):
        if _dec_bl(rom, BASE + o) == wreg:
            h1, h2 = struct.unpack_from("<HH", rom, o - 2)[0], struct.unpack_from("<HH", rom, o - 4)[0]
            if h1 == 0x2000 and h2 == 0x2129:
                init_s = BASE + o - 4
            elif h1 == 0x202E and h2 == 0x210B:
                init_e = BASE + o + 4
    if init_s is None or init_e is None or (init_e - init_s) != 376:
        raise ValueError(f"{spec['id']}: cc2500_init 区间异常: {init_s}..{init_e}")
    reg_map: dict[int, int] = {}
    for a in range(init_s, init_e, 8):
        hv, hr = struct.unpack_from("<HH", rom, _off(a))
        assert (hv & 0xFF00) == 0x2100 and (hr & 0xFF00) == 0x2000 and _dec_bl(rom, a + 4) == wreg
        reg_map[hr & 0xFF] = hv & 0xFF
    assert len(reg_map) == 47 and set(reg_map.keys()) == set(range(47))
    init_reg_vals = bytes(reg_map[i] for i in range(47))

    # 5) C.Fn Page 1 (CH+ID+BEEP, 392..394 B) 与 Page 2 (LIGHT+LCD 标签, 256..260 B) 零外部引用代码洞
    he = ext["hdr_end"]
    hw2 = struct.unpack_from("<H", rom, _off(he) + 0x18)[0]
    p2_tramp = he + 0x18 + 4 + ((hw2 & 0xFF) << 1)
    hw_b2 = struct.unpack_from("<H", rom, _off(p2_tramp))[0]
    off2 = (hw_b2 & 0x7FF) - (0x800 if (hw_b2 & 0x400) else 0)
    p2_s = p2_tramp + 4 + (off2 << 1)

    c4_o = rom.find(b"\x04\x2d", _off(ext["p1_s"]), _off(p2_s))
    ch_o = rom.find(b"\x04\x20\x19\x21\x02\x23\x0c\x22", c4_o, _off(p2_s))
    bi_o = rom.find(b"\x46\x21\x02\x20", ch_o, _off(p2_s))
    beep_icon = _dec_bl(rom, BASE + bi_o + 4) if bi_o != -1 else None
    if c4_o == -1 or ch_o == -1 or beep_icon is None:
        raise ValueError(f"{spec['id']}: 未找到 C.Fn Page 1 CH/ID/BEEP 区间")
    ch_s = BASE + ch_o

    cmp9_o = rom.find(b"\x09\x28", _off(p2_s), _off(ext["hl_addr"]))
    lcd_chk_o = rom.rfind(b"\x5a\x20\x05\x90", _off(p2_s), cmp9_o)
    if cmp9_o == -1 or lcd_chk_o == -1:
        raise ValueError(f"{spec['id']}: 未找到 C.Fn Page 2 LIGHT->LCD 边界")
    lcd_chk = BASE + lcd_chk_o
    hw_bne9 = struct.unpack_from("<H", rom, cmp9_o + 2)[0]
    off_bne9 = (hw_bne9 & 0xFF) - (0x100 if (hw_bne9 & 0x80) else 0)
    after_lcd = BASE + cmp9_o + 6 + (off_bne9 << 1)
    p2_pool = p2_s + (0x190 if ext["is_canon"] else 0x16C)

    cmp6_o = rom.find(b"\x06\x28", cmp9_o, _off(ext["hl_addr"]))
    hw_b6 = struct.unpack_from("<H", rom, cmp6_o + 2)[0]
    if (hw_b6 & 0xF800) == 0xE000:
        off6 = (hw_b6 & 0x7FF) - (0x800 if (hw_b6 & 0x400) else 0)
        lcd_p3 = BASE + cmp6_o + 6 + (off6 << 1)
    else:
        lcd_p3 = BASE + cmp6_o + 2
    lcd_hl = None
    for o in range(_off(lcd_p3), _off(ext["hl_addr"]), 2):
        if _dec_bl(rom, BASE + o) == ext["hl_val_fn"]:
            lcd_hl = BASE + o
            break
    assert lcd_hl is not None

    return {
        "setch": setch,
        "ftab": ftab,
        "rfifo": rfifo,
        "wfifo": wfifo,
        "rburst": rburst,
        "wburst": wburst,
        "rfc": rfc,
        "chk1a_site": chk1a_site,
        "chk1a_ldrb": chk1a_ldrb,
        "tx4b_site": tx4b_site,
        "init_s": init_s,
        "init_e": init_e,
        "init_reg_vals": init_reg_vals,
        "ch_s": ch_s,
        "p2_s": p2_s,
        "beep_icon": beep_icon,
        "lcd_chk": lcd_chk,
        "after_lcd": after_lcd,
        "p2_pool": p2_pool,
        "lcd_p3": lcd_p3,
        "lcd_hl": lcd_hl,
    }


# ---------------------------------------------------------------------------
# Thumb-1 补丁代码构造器
# ---------------------------------------------------------------------------
def _build_vec_tramp_and_vcomp(
    main_fn: int,
    od_flag: int = _OD11_FLAG_ADDR,
    ar_boot_zero: int | None = None,
) -> bytes:
    """构造 28 B 向量保留槽代码 (0x08003010)：boot 清零保留 SRAM 并跳原 main + 14 B vcomp_pre (@+0x0A)。"""
    a = _ThumbAsm(_BOOT_TRAMP_ADDR)
    a.label("boot_tramp")
    if ar_boot_zero is not None:
        a.bl(ar_boot_zero)           # +00 清零 0x200000C0..0x200000FF (抗重放状态 + OD11 + GR16)
        a.ldr_lit(0, _VEC12_ADDR)    # +04 ldr r0, =orig_main|1
        a.emit16(0x4700, 0xBF00)     # +06 bx r0; +08 nop (保持 vcomp_pre 固定在 +0x0A!)
    else:
        a.emit16(0x2000)             # +00 movs r0, #0
        a.ldr_lit(1, "v_od")         # +02 ldr  r1, =0x200000FC
        a.emit16(0x6008)             # +04 str  r0, [r1] (清零 0x200000FC..0x200000FF: OD11/GR16/NTTL_MASK/NTTL_EFF)
        a.ldr_lit(0, _VEC12_ADDR)    # +06 ldr  r0, =orig_main|1
        a.emit16(0x4700)             # +08 bx   r0
    assert len(a.buf) == 10, len(a.buf)
    a.label("vcomp_pre")
    a.emit16(0x0A84, 0x2C06)         # lsrs r4, r0, #10; cmp r4, #6 (pulse >= 6144us => 1.1/1)
    a.bcc(2, "vc_early")             # bhs  vc_early
    a.emit16(0x4291)                 # cmp  r1, r2
    a.bcc(2, "vc_early")             # bhs  vc_early
    a.emit16(0x4770)                 # bx   lr
    a.label("vc_early")
    a.emit16(0xBD10)                 # pop  {r4, pc}
    assert len(a.buf) == 24
    a.label("v_od")
    a.u32(od_flag)
    blob = a.finish()
    assert len(blob) == 28, len(blob)
    return blob


def _build_nttl_caves(ext: dict) -> tuple[bytes, bytes]:
    """构造纯 Thumb-1 (ARMv6-M) 16 分组 + 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 双洞接收核 (各 <= 48 B)。"""
    # Cave 1 (@nttl_c1): 16 分组匹配 + 0xE0..0xE5 键范围判定（股票键 r3=0 直通，0xE0..0xE5 条件跳 Cave 2）
    a1 = _ThumbAsm(ext["nttl_c1"])
    a1.ldr_lit(4, "c_nttl")                  # r4 = 0x200000FA (+3=GR16, +0=HDR, +1=WIRE, +4=MASK, +5=EFF)
    a1.emit16(0x2800 | nttl_rx.GRP_ALL)      # cmp r0, #0x50
    a1.bcc(0, "grp_ok")                      # beq grp_ok
    a1.emit16(0x78E3, 0x330A, 0x071B, 0x0F1B)  # ldrb r3,[r4,#3]; adds r3,#0x0A; r3 &= 0x0F
    a1.emit16(0x4298)                        # cmp r0, r3
    a1.bcc(1, "ret_exit")                    # bne ret_exit
    a1.label("grp_ok")
    a1.emit16(0x000B, 0x3B00 | nttl_rx.KEY_MIN, 0x2B00 | (nttl_rx.KEY_MAX - nttl_rx.KEY_MIN))
    a1.bcc(9, ext["nttl_c2"])                # bls nttl_c2 (仅 0xE0..0xE5 进入 Cave 2; 间距 48..108 B <= 254 B)
    a1.emit16(0x2300, 0x4770)                # movs r3, #0; bx lr (原版键直通 rx_a9+16)
    a1.label("ret_exit")
    a1.emit16(0x2301, 0x4770)                # movs r3, #1; bx lr (走原版 bne 干净退出)
    a1.pad4_zero()
    a1.label("c_nttl")
    a1.u32(_NTTL_BASE_ADDR)
    b1 = a1.finish()
    assert len(b1) <= 48, ("nttl_c1 overflow", len(b1))

    # Cave 2 (@nttl_c2): 消费 0xE0..0xE4 / 0xE5(group=0x50 掩码)；0xE5(本灯组) 写 NTTL_EFF + brand=1 + 改写 r1=0xB9 直通原版 case 0xB9
    a2 = _ThumbAsm(ext["nttl_c2"])
    a2.emit16(0x2B01)                        # cmp r3, #1
    a2.bcc(9, "st_idx")                      # bls st_idx (0xE0->[+0], 0xE1->[+1])
    a2.emit16(0x2B00 | (nttl_rx.KEY_EFF - nttl_rx.KEY_MIN))  # cmp r3, #5
    a2.bcc(1, "c2_exit")                     # bne c2_exit (0xE2..0xE4 干净消费)
    a2.emit16(0x2800 | nttl_rx.GRP_ALL)      # cmp r0, #0x50
    a2.bcc(0, "e5_mask")                     # beq e5_mask
    a2.emit16(0x7162)                        # strb r2, [r4, #5] (0x200000FF = NTTL_EFF)
    a2.ldr_lit(4, "c_brand")                 # r4 = brand_ram
    a2.emit16(0x2300 | nttl_rx.STOCK_BRAND_8EV, 0x7023)  # movs r3, #1; strb r3, [r4]
    a2.emit16(0x2100 | nttl_rx.KEY_STOCK_TTL)            # movs r1, #0xB9 (直通原版 case 0xB9)
    a2.emit16(0x2300, 0x4770)                # movs r3, #0; bx lr
    a2.label("e5_mask")
    a2.emit16(0x7122)                        # strb r2, [r4, #4] (0x200000FE = NTTL_MASK)
    a2.b("c2_exit")
    a2.label("st_idx")
    a2.emit16(0x54E2)                        # strb r2, [r4, r3] (r3=0->HDR, r3=1->WIRE)
    a2.label("c2_exit")
    a2.emit16(0x2301, 0x4770)                # movs r3, #1; bx lr
    a2.pad4_zero()
    a2.label("c_brand")
    a2.u32(ext["nttl_brand_ram"])
    b2 = a2.finish()
    assert len(b2) <= 48, ("nttl_c2 overflow", len(b2))
    return b1, b2


def _build_cfn_hdr_code(hdr_start: int, hdr_end: int, dg16: int, orig_cnt: int) -> tuple[bytes, dict[str, int]]:
    """替换 cfn_draw 顶栏（122/124 B）：绘制 Ver 9.1.2 + C.Fn，内嵌 sb_clamp、draw_str_r 与 KEY/NO-OPT/OFF/ON/ON+AR 字表。"""
    a = _ThumbAsm(hdr_start)
    a.adr(4, "tbl_hdr")
    a.emit16(0x2500, 0x2602)         # movs r5,#0 (row 0); movs r6,#2 (style 2)
    a.bl("draw_str_r")
    a.emit16(0x272A)                 # movs r7, #0x2A (保留原版 r7 契约)
    a.b(hdr_end)

    a.label("sb_clamp")
    a.emit16(0x7800, 0x2800 | orig_cnt)  # ldrb r0,[r0]; cmp r0,#orig_cnt
    a.bcc(3, "sb_ok")                    # blo sb_ok
    a.emit16(0x2000 | (orig_cnt - 1))    # movs r0,#(orig_cnt-1)
    a.label("sb_ok")
    a.emit16(0x2102, 0x4770)             # movs r1,#2; bx lr

    a.label("draw_str_r")
    a.emit16(0xB500)                 # push {lr}
    a.label("ds_lp")
    a.emit16(0x7821, 0x3401, 0x29FF) # ldrb r1,[r4]; adds r4,#1; cmp r1,#0xFF
    a.bcc(0, "ds_q")
    a.emit16(0x7822, 0x3401, 0x4628, 0x4633)  # ldrb r2,[r4]; adds r4,#1; mov r0,r5; mov r3,r6
    a.bl(dg16)
    a.b("ds_lp")
    a.label("ds_q")
    a.emit16(0xBD00)                 # pop {pc}

    a.pad4_zero()
    a.label("tbl_hdr")
    # Ver 9.1.2 (x=0x76..0xA1, right edge <= 166 < 168) + C.Fn (原版 x=25,32,35,42)
    a.bytes_data(bytes([
        0x76, 0x1F, 0x7D, 0x28, 0x84, 0x35,
        0x8D, 0x09, 0x94, 0x40, 0x97, 0x01, 0x9E, 0x40, 0xA1, 0x02,
        25, 0x0C, 32, 0x40, 35, 0x0F, 42, 0x31, 0xFF,
    ]))
    a.label("tbl_ext_key")
    a.bytes_data(bytes([0x15, 0x14, 0x1C, 0x0E, 0x23, 0x22, 0xFF]))  # KEY (7B)
    a.label("tbl_ext_opt")
    a.bytes_data(bytes([0x0A, 0x17, 0x12, 0x18, 0x19, 0x42, 0x20, 0x18, 0x27, 0x19, 0x2E, 0x1D, 0xFF]))  # NO-OPT (13B)
    a.label("tbl_ext_off")
    a.bytes_data(bytes([0x5A, 0x18, 0x61, 0x0F, 0x68, 0x0F, 0xFF]))  # OFF (7B)
    a.label("tbl_ext_on")
    a.bytes_data(bytes([0x5A, 0x18, 0x61, 0x17, 0xFF]))              # ON (5B)
    a.label("tbl_ext_ar")
    a.bytes_data(bytes([0x5A, 0x18, 0x61, 0x17, 0x68, 0x43, 0x6F, 0x0A, 0x76, 0x1B, 0xFF]))  # ON+AR (11B)

    blob = a.finish()
    cap = hdr_end - hdr_start
    assert len(blob) <= cap, (len(blob), cap)
    return blob, a.labels


def _emit_atk_badge(a: _ThumbAsm, fb_page2: int) -> None:
    """发出 44..48 B 自包含顶栏反白 [ATK] 告警徽章函数（_AR_ATK_FLAG != 0 时绘制于 fb_page2+118..131）。"""
    a.label("ar_atk_badge")
    a.emit16(0x2020, 0x0600, 0x30F8) # r0 = 0x200000F8 (_AR_ATK_FLAG)
    a.emit16(0x7800, 0x2800)         # ldrb r0,[r0]; cmp r0,#0
    a.bcc(0, "atk_ret")              # beq atk_ret
    a.ldr_lit(0, "atk_fb2")          # r0 = fb_page2 + 118 (x=118..131, 紧邻 [KEY] 左侧)
    a.adr(2, "atk_pill")
    a.emit16(0x2100 | (len(_ATK_PILL_BITMAP) - 1))
    a.label("atk_lp")
    a.emit16(0x5C53, 0x5443, 0x3901) # ldrb r3,[r2,r1]; strb r3,[r0,r1]; subs r1,#1
    a.bcc(5, "atk_lp")               # bpl atk_lp (省 cmp 2B!)
    a.label("atk_ret")
    a.emit16(0x4770)                 # bx lr
    a.pad4_zero()
    a.label("atk_fb2")
    a.u32(fb_page2 + 118)
    a.label("atk_pill")
    a.bytes_data(_ATK_PILL_BITMAP)


def _build_cfn_p0_code(
    spec: dict,
    ext: dict,
    draw_str_r: int,
    dm: dict | None = None,
    anti_replay: bool = False,
    ar: dict | None = None,
    p1_lbl: dict[str, int] | None = None,
) -> tuple[bytes, dict[str, int]]:
    """将 cfn_draw Page 0（items 0..3）压缩为表驱动绘制，100% 像素一致；尾部顺带托管 [ATK] 告警胶囊。"""
    a = _ThumbAsm(ext["p0_s"])
    dg16 = spec["draw_glyph16"]
    a.adr(4, "p0_left")
    a.emit16(0x2502, 0x2602)         # movs r5,#2; movs r6,#2
    a.label("p0_ll")
    a.bl(draw_str_r)
    a.emit16(0x3502, 0x2D0A)         # adds r5,#2; cmp r5,#10
    a.bcc(3, "p0_ll")
    a.ldr_lit(0, "p0_l_idx")
    a.emit16(0x7807)                 # ldrb r7,[r0] (0..3)
    a.adr(0, "p0_roff")
    a.emit16(0x5DC0)                 # ldrb r0,[r0, r7]
    a.adr(4, "p0_right")
    a.emit16(0x1824, 0x2504, 0x2601) # adds r4,r4,r0; movs r5,#4; movs r6,#1
    a.bl(draw_str_r)                 # opt0 (row=4)
    a.emit16(0x2506)                 # movs r5,#6
    a.bl(draw_str_r)                 # opt1 (row=6)
    a.ldr_lit(0, "p0_l_sb")
    a.emit16(0x5DC5, 0x0068, 0x3004) # ldrb r5,[r0,r7]; lsls r0,r5,#1; adds r0,#4
    a.emit16(0x2150, 0x2241, 0x2300) # movs r1,#0x50; movs r2,#0x41; movs r3,#0
    a.bl(dg16)
    a.emit16(0x4628)                 # mov r0, r5
    a.bl(ext["hl_val_fn"])
    a.ldr_lit(0, "p0_l_hl")
    a.emit16(0x4700)                 # bx r0 (-> hl_addr|1)
    a.pad4_zero()
    a.label("p0_l_idx")
    a.u32(spec["cfn_idx_ram"])
    a.label("p0_l_sb")
    a.u32(spec["settings_base"])
    a.label("p0_l_hl")
    a.u32(ext["hl_addr"] | 1)

    r_mft = bytes([90, 48, 0xFF, 90, 41, 97, 55, 0xFF])  # m / ft (8B)
    r_onoff = bytes([90, 24, 97, 23, 0xFF, 90, 24, 97, 15, 104, 15, 0xFF])  # ON / OFF (12B)
    r_43_135 = bytes([90, 4, 97, 68, 104, 3, 0xFF, 90, 1, 97, 3, 104, 5, 0xFF])  # 4/3 / 135 (14B)
    r_rxstby = bytes([
        90, 6, 97, 0, 105, 48, 113, 44, 120, 49, 0xFF,
        90, 3, 97, 0, 105, 48, 113, 44, 120, 49, 0xFF,
    ])  # 60min / 30min (22B)

    if ext["is_olympus"]:
        right_blob = r_mft + r_43_135 + r_onoff + r_rxstby
        roffs = bytes([0, len(r_mft), len(r_mft) + len(r_43_135), len(r_mft) + len(r_43_135) + len(r_onoff)])
        l_item1 = bytes([18, 35, 25, 24, 32, 24, 39, 22, 0xFF])  # ZOOM
    else:
        right_blob = r_mft + r_onoff + r_rxstby
        roffs = bytes([0, len(r_mft), len(r_mft), len(r_mft) + len(r_onoff)])
        l_item1 = bytes([25, 10, 32, 15, 0xFF])  # AF

    a.label("p0_roff")
    a.bytes_data(roffs)
    a.pad4_zero()
    a.label("p0_left")
    a.bytes_data(
        bytes([18, 48, 26, 68, 33, 41, 39, 55, 0xFF])  # m/ft
        + l_item1
        + bytes([18, 28, 25, 29, 32, 11, 39, 34, 0xFF])  # STBY
        + bytes([7, 27, 14, 33, 25, 28, 32, 29, 39, 11, 46, 34, 0xFF])  # RXSTBY
    )
    a.pad4_zero()
    a.label("p0_right")
    a.bytes_data(right_blob)

    if anti_replay and dm is not None:
        a.pad2_zero()
        if ext["is_canon"]:
            # Canon (p0_s 尾部 80 B): 托管 ar_atk_batt_hook (10 B) + [ATK] 告警徽章 (46 B) = 56 B <= 80 B!
            a.label("ar_atk_batt_hook")
            a.emit16(0xB500)
            a.bl(dm["draw_batt_orig"])
            a.bl("ar_atk_badge")
            a.emit16(0xBD00)
            _emit_atk_badge(a, dm["fb_page2"])
        elif ar is not None and p1_lbl is not None:
            # 非 Canon (p0_s 尾部 64..80 B): 托管 54 B ar_rfifo_hook（释放 p2_cave 44 B!）
            key_idx = ext["key_idx"]
            a.label("ar_rfifo_hook")
            a.emit16(0xB530, 0x4604)         # push {r4, r5, lr}; r4=buf
            a.ldr_lit(3, "p0_rf_sb")
            a.emit16(0x781B | (key_idx << 6), 0x2B02)
            a.bcc(0, "p0_rf_ar")
            a.emit16(0x460A, 0x4621, 0x20FF)
            a.bl(ar["rburst"])
            a.emit16(0xBD30)
            a.label("p0_rf_ar")
            a.emit16(0x2520, 0x062D, 0x35E4) # r5 = 0x200000E4 (_AR_BUF12)
            a.emit16(0x20FF, 0x4629, 0x220C)
            a.bl(ar["rburst"])
            a.emit16(0x4628, 0x4621)         # r0=_AR_BUF12, r1=buf
            a.bl(p1_lbl["ar_unpack_verify"])
            a.emit16(0xBD30)
            a.pad4_zero()
            a.label("p0_rf_sb")
            a.u32(spec["settings_base"])

    if ext["fs0f_kind"] == "pro" and ext["p0_cave_sz"] < 398:
        # V1Pro-C (p0_cave=390 B 紧绷, p0_s 剩余 20 B): 零字面量 20 B 叶函数安全 Flash Save 包装器
        a.pad2_zero()
        a.label("fs0f_pro_wrap")
        a.emit16(0xB507)                 # push {r0, r1, r2, lr}
        a.bl(ext["fs_entry"])            # 调用原版叶函数 Flash Save
        a.emit16(0x9800)                 # ldr r0, [sp, #0] (恢复 dst_buf)
        a.emit16(0x2220, 0x0612, 0x32FD) # r2 = 0x200000FD (_GR16_RAM_ADDR)
        a.emit16(0x7812, 0x73C2, 0xBD07) # ldrb r2,[r2]; strb r2,[r0,#0x0f]; pop {r0,r1,r2,pc}

    blob = a.finish()
    cap = ext["p1_tramp"] - ext["p0_s"]
    assert len(blob) <= cap, (spec["id"], len(blob), cap)
    return blob, a.labels


def _build_p0_cave_code(
    spec: dict,
    dm: dict,
    ext: dict,
    hdr_lbl: dict[str, int],
    max_idx: int,
    overdrive_11: bool,
    anti_replay: bool = False,
) -> tuple[bytes, dict[str, int]]:
    """在 cfn_draw Page 0 腾出的连续代码洞 (390..432 B) 内安置全部核心辅助钩子。"""
    a = _ThumbAsm(ext["p0_cave"])
    dg16 = spec["draw_glyph16"]
    key_idx = ext["key_idx"]
    opt_idx = ext["opt_idx"]
    key_pg, key_row = key_idx >> 2, 2 + 2 * (key_idx & 3)
    opt_pg, opt_row = opt_idx >> 2, 2 + 2 * (opt_idx & 3)

    # 1) draw_cfn_ext_hook: 在 hl_addr 绘制 KEY / NO-OPT 左栏与右栏选项 (OFF/ON[/ON+AR]/->/hl_val_fn)
    a.label("draw_cfn_ext")
    a.emit16(0xB5F0)                 # push {r4, r5, r6, r7, lr}
    a.ldr_lit(0, "c_idx")
    a.emit16(0x7807)                 # ldrb r7, [r0] (cfn_idx)
    a.emit16(0x08B8)                 # lsrs r0, r7, #2 (page)
    a.emit16(0x2800 | key_pg)        # cmp r0, #key_pg
    a.bcc(1, "chk_opt_lbl")
    a.ldr_lit(4, "c_tbl")            # tbl_ext_key
    a.emit16(0x2500 | key_row, 0x2602)
    a.bl(hdr_lbl["draw_str_r"])
    a.label("chk_opt_lbl")
    a.emit16(0x08B8, 0x2800 | opt_pg)
    a.bcc(1, "chk_sel")
    a.ldr_lit(4, "c_tbl")
    a.emit16(0x3407)                 # +7 -> tbl_ext_opt
    a.emit16(0x2500 | opt_row, 0x2602)
    a.bl(hdr_lbl["draw_str_r"])
    a.label("chk_sel")
    a.emit16(0x2F00 | key_idx)       # cmp r7, #key_idx
    a.bcc(3, "ext_done")             # blo ext_done
    a.bl(ext["shoot_row"])          # SHOOT 标签与 ONE/ALL，其他项保持 OFF/ON
    a.emit16(0x2504, 0x2601)         # row=4, style=1
    a.bl(hdr_lbl["draw_str_r"])      # OFF (r4 -> ON)
    a.emit16(0x2506)                 # row=6
    a.bl(hdr_lbl["draw_str_r"])      # ON (r4 -> ON+AR!)
    if anti_replay:
        a.emit16(0x2F00 | key_idx)   # 仅 KEY 项绘制第 3 行 ON+AR(抗重放)，NO-OPT 维持两态 OFF/ON
        a.bcc(1, "skip_ar_opt")
        a.emit16(0x2508)             # row=8
        a.bl(hdr_lbl["draw_str_r"])  # ON+AR
        a.label("skip_ar_opt")
    a.ldr_lit(0, "c_sb")
    a.emit16(0x5DC5, 0x0068, 0x3004) # ldrb r5,[r0,r7]; lsls r0,r5,#1; adds r0,#4
    a.emit16(0x2150, 0x2241, 0x2300) # x=0x50, '->', style=0
    a.bl(dg16)
    a.emit16(0x4628)                 # mov r0, r5
    a.bl(ext["hl_val_fn"])
    a.label("ext_done")
    a.emit16(0xBCF0)                 # pop {r4, r5, r6, r7} (SP = orig_sp - 4)
    a.emit16(0x21FF)                 # movs r1, #0xFF
    a.emit16(0x9800 | ((ext["sp_off"] + 4) >> 2))  # ldr r0, [sp, #(sp_off+4)]
    a.emit16(0xBD00)                 # pop {pc}

    # 2) 16-Group 辅助: gr16_step(r0=delta: 1=inc, 15=dec) + gr16_sync_sgr + rx_a9_hook + draw_gr_hook + fs0f + fl0f
    a.label("gr16_step")
    a.emit16(0xB506)                 # push {r1, r2, lr}
    a.ldr_lit(1, "c_od")             # 0x200000FC (+1 = GR16)
    a.emit16(0x784A, 0x1812, 0x0712, 0x0F12, 0x704A)  # ldrb r2,[r1,#1]; adds r2,r2,r0; &0x0F; strb r2,[r1,#1]
    a.label("gr16_sync_sgr")
    a.emit16(0x2A05)                 # cmp r2, #5
    a.bcc(3, "gr_in5")               # blo gr_in5 (0..4)
    a.emit16(0x2200)                 # movs r2, #0
    a.label("gr_in5")
    if not ext["is_canon"]:
        a.emit16(0x3201)             # 非 Canon sgr_ui 为 1..5
    a.ldr_lit(1, "c_sgr")
    a.emit16(0x700A, 0xBD06)         # strb r2,[r1]; pop {r1, r2, pc}

    a.label("rx_a9_hook")
    a.ldr_lit(3, "c_od")
    a.emit16(0x785B, 0x330A, 0x071B, 0x0F1B, 0x4770)  # r3 = (GR16 + 0x0A) & 0x0F; bx lr

    a.label("draw_gr_hook")
    a.emit16(0xB500)                 # push {lr}
    a.ldr_lit(2, "c_od")
    a.emit16(0x7852, 0x2A05)         # ldrb r2,[r2,#1]; cmp r2,#5
    a.bcc(8, "gr_dig")               # bhi gr_dig (6..15 -> '0'..'9')
    a.emit16(0x3201)                 # 0..5 -> 1..6 ('A'..'F')
    a.bl(ext["bold_gr_fn"])
    a.emit16(0xBD00)
    a.label("gr_dig")
    a.emit16(0x3A06, 0x2301)         # subs r2,#6; movs r3,#1
    a.bl(dg16)
    a.emit16(0xBD00)

    if ext["fs0f_kind"] == "v1":
        a.label("fs0f_hook")
        a.ldr_lit(2, "c_od")
        a.emit16(0x7852, 0x70CA)         # ldrb r2,[r2,#1]; strb r2,[r1,#3]
        a.emit16(0x680A, 0x4770)         # ldr r2,[r1]; bx lr
    elif ext["p0_cave_sz"] >= 398:
        a.label("fs0f_pro_wrap")
        a.emit16(0xB507)                 # push {r0, r1, r2, lr}
        a.bl(ext["fs_entry"])            # 调用原版叶函数 Flash Save
        a.emit16(0x9800)                 # ldr r0, [sp, #0] (恢复 dst_buf)
        a.ldr_lit(2, "c_od")
        a.emit16(0x7852, 0x73C2, 0xBD07) # ldrb r2,[r2,#1]; strb r2,[r0,#0x0f]; pop {r0,r1,r2,pc}

    a.label("fl0f_hook")
    a.emit16(0xB506)                     # push {r1, r2, lr}
    a.bl(ext["fl_entry"])                # 调用原版叶函数 Flash Load (完整保护 LR!)
    a.ldr_lit(1, "c_fl_src")
    a.emit16(0x7BCA, 0x2A0F)             # ldrb r2,[r1,#0x0f]; cmp r2,#15
    a.bcc(9, "fl0f_ok")                  # bls fl0f_ok
    a.emit16(0x2200)
    a.label("fl0f_ok")
    a.ldr_lit(1, "c_od")
    a.emit16(0x704A)                     # strb r2,[r1,#1] (GR16)
    a.b("gr16_sync_sgr")

    # 3) NO-OPT 光控 S1/S2 屏蔽三钩子（按钮 / 屏幕显示 / 光控触发）
    rb = ext["s12_btn_reg"]
    a.label("s12_inc_hook")
    a.emit16(0xB408)                 # push {r3}
    a.ldr_lit(3, "c_sb")
    a.emit16(0x781B | (opt_idx << 6), 0x2B01)  # ldrb r3,[r3,#opt_idx]; cmp r3,#1
    a.bcc(0, "s12_blk")
    a.emit16(0x1C40 | (rb << 3) | rb, 0xB2C0 | (rb << 3) | rb, 0xBC08, 0x4770)
    a.label("s12_blk")
    a.emit16(0x2000 | (rb << 8), 0xBC08, 0x4770)

    a.label("s12_disp_hook")
    a.emit16(0xB502)                 # push {r1, lr}
    a.ldr_lit(1, "c_sb")
    a.emit16(0x7809 | (opt_idx << 6), 0x2901)
    a.bcc(1, "s12d_ok")
    a.ldr_lit(1, "c_s12")
    a.emit16(0x2000, 0x7008, 0xBD02) # *s12_ram=0; pop {r1, pc}
    a.label("s12d_ok")
    a.bl(ext["draw_s12"])
    a.emit16(0xBD02)

    a.label("s12_fire_hook")
    a.ldr_lit(0, "c_sb")
    a.emit16(0x7800 | (opt_idx << 6), 0x2801)
    a.bcc(1, "s12f_ok")
    a.emit16(0xB402)                 # push {r1}
    a.ldr_lit(0, "c_s12")
    a.emit16(0x2100, 0x7001, 0x2000, 0xBC02, 0x4770)  # *s12_ram=0; r0=0; pop {r1}; bx lr
    a.label("s12f_ok")
    a.ldr_lit(0, "c_s12")
    a.emit16(0x7800, 0x4770)

    # 4) 1.1/1 RF RX 0xFE 钩子 + Master TX diff-sync 0xFE 钩子（仅 overdrive_11=True 时发出）
    if overdrive_11:
        rn, rm = dm["rf_rn"], dm["rf_rm"]
        a.label("rf_hook")
        a.emit16(0xB418, 0x2AFE)     # push {r3, r4}; cmp r2, #0xFE
        a.bcc(1, "rf_nfe")
        a.emit16(0x2200, 0x2401)     # movs r2,#0; movs r4,#1 (1.1/1!)
        a.b("rf_wrod")
        a.label("rf_nfe")
        a.emit16(0x2A00 | max_idx)
        a.bcc(9, "rf_clr")           # bls rf_clr (0..max_idx)
        a.emit16(0x2AFF)
        a.bcc(0, "rf_st")            # beq rf_st (0xFF 保留组关闭且不改 OD)
        a.emit16(0x2200 | max_idx)
        a.label("rf_clr")
        a.emit16(0x2400)
        a.label("rf_wrod")
        a.ldr_lit(3, "c_od")
        a.emit16(0x701C)             # strb r4, [r3]
        a.label("rf_st")
        a.emit16(0x5400 | (rm << 6) | (rn << 3) | 2, 0xBC18, 0x4770)

        a.label("tx_diff_cmp")
        a.emit16(0x2A00)             # cmp r2, #0
        a.bcc(1, "tdc_go")
        a.emit16(0xB408)             # push {r3}
        a.ldr_lit(3, "c_od")
        a.emit16(0x781B, 0x2B01)
        a.bcc(1, "tdc_p")
        a.emit16(0x22FE)             # r2 = 0xFE
        a.label("tdc_p")
        a.emit16(0xBC08)
        a.label("tdc_go")
        if ext["is_canon"]:
            a.emit16(0x5D09, 0x428A, 0x4770)  # ldrb r1,[r1,r4]; cmp r2,r1; bx lr
        else:
            a.emit16(0x5D00, 0x4282, 0x4770)  # ldrb r0,[r0,r4]; cmp r2,r0; bx lr

        a.label("tx_diff_st")
        a.emit16(0x2900)             # cmp r1, #0
        a.bcc(1, "tds_go")
        a.emit16(0xB408)
        a.ldr_lit(3, "c_od")
        a.emit16(0x781B, 0x2B01)
        a.bcc(1, "tds_p")
        a.emit16(0x21FE)             # r1 = 0xFE
        a.label("tds_p")
        a.emit16(0xBC08)
        a.label("tds_go")
        a.emit16(0x3000 | ext["tx_cache_off"], 0x5501, 0x4770)  # adds r0,#off; strb r1,[r0,r4]; bx lr

    a.pad4_zero()
    a.label("c_idx")
    a.u32(spec["cfn_idx_ram"])
    a.label("c_sb")
    a.u32(spec["settings_base"])
    a.label("c_tbl")
    a.u32(hdr_lbl["tbl_ext_key"])
    a.label("c_od")
    a.u32(_OD11_FLAG_ADDR)
    a.label("c_sgr")
    a.u32(ext["sgr_ui"])
    a.label("c_s12")
    a.u32(ext["s12_ram"])
    a.label("c_fl_src")
    a.u32(ext["fl_src"])

    blob = a.finish()
    assert len(blob) <= ext["p0_cave_sz"], (spec["id"], len(blob), ext["p0_cave_sz"])
    return blob, a.labels


def _build_rpt_and_tail_code(
    spec: dict,
    ext: dict,
    max_idx: int,
    overdrive_11: bool,
) -> tuple[bytes, dict[str, int]]:
    """在 rpt_step (104 B) 内原位重构 RPT 1/4..1/1024 步进（40 B）+ fdef_hook + clr_sync_hook + tx_a9_hook。"""
    a = _ThumbAsm(ext["rpt_step"])
    key_idx = ext["key_idx"]
    opt_idx = ext["opt_idx"]

    # 1) rpt_step(r0=dir, r1=pwr) -> 40 B
    a.label("rpt_step")
    a.emit16(0x2800)                 # cmp r0, #0
    a.bcc(0, "rpt_up")
    a.emit16(0x29FF)                 # DOWN: cmp r1, #0xFF
    a.bcc(0, "rpt_ret")
    a.emit16(0x310A, 0x2900 | max_idx)
    a.bcc(9, "rpt_ret")
    a.label("rpt_max")
    a.emit16(0x2100 | max_idx)
    a.b("rpt_ret")
    a.label("rpt_up")
    a.emit16(0x29FF)                 # UP: cmp r1, #0xFF -> max_idx
    a.bcc(0, "rpt_max")
    a.label("rpt_u2")
    a.emit16(0x291E)                 # <= 0x1E -> 0x14
    a.bcc(9, "rpt_min")
    a.emit16(0x390A)
    a.b("rpt_ret")
    a.label("rpt_min")
    a.emit16(0x2114)
    a.label("rpt_ret")
    a.emit16(0x4608, 0x4770)         # mov r0, r1; bx lr

    # 2) fdef_hook (14 B): 保留 r0,r1,r2，清 KEY / NO-OPT / GR16，写 settings[5]=0x14
    a.label("fdef_hook")
    a.ldr_lit(3, "r_od")
    a.emit16(0x7059)                 # strb r1, [r3, #1] (GR16 = 0, r1 == 0)
    a.emit16(0x7001 | (key_idx << 6))  # strb r1, [r0, #key_idx]
    a.emit16(0x7001 | (opt_idx << 6))  # strb r1, [r0, #opt_idx]
    a.emit16(0x7001 | ((opt_idx+1) << 6))  # SHOOT=ONE
    a.emit16(0x2314, 0x7143, 0x4770)   # movs r3,#0x14; strb r3,[r0,#5]; bx lr

    # 3) clr_sync_hook (16 B): r4=settings_base, r0=ID, 清 KEY/NO-OPT/GR16 后调 sync_fn(r0)
    a.label("clr_sync_hook")
    a.emit16(0xB500, 0x2100)         # push {lr}; movs r1, #0
    a.emit16(0x7021 | (key_idx << 6))  # strb r1, [r4, #key_idx]
    a.emit16(0x7021 | (opt_idx << 6))  # strb r1, [r4, #opt_idx]
    a.emit16(0x7021 | ((opt_idx+1) << 6))  # SHOOT=ONE
    a.ldr_lit(2, "r_od")
    a.emit16(0x7051)                 # strb r1, [r2, #1] (GR16 = 0)
    a.bl(spec["sync_fn"])
    a.emit16(0xBD00)

    # 4) tx_a9_hook (26 B): rf_tx_a9 发 0xBC 功率且 val==0 && OD11==1 时改为 0xFE
    if overdrive_11:
        a.label("tx_a9_hook")
        a.emit16(0x7099, 0x29BC)     # strb r1,[r3,#2]; cmp r1,#0xBC
        a.bcc(1, "txa_st")
        a.emit16(0x2A00)             # cmp r2, #0
        a.bcc(1, "txa_st")
        a.emit16(0xB401)             # push {r0}
        a.ldr_lit(0, "r_od")
        a.emit16(0x7800, 0x2801)
        a.bcc(1, "txa_pop")
        a.emit16(0x22FE)             # r2 = 0xFE
        a.label("txa_pop")
        a.emit16(0xBC01)             # pop {r0}
        a.label("txa_st")
        a.emit16(0x70DA, 0x4770)     # strb r2,[r3,#3]; bx lr

    a.pad4_zero()
    a.label("r_od")
    a.u32(_OD11_FLAG_ADDR)

    blob = a.finish()
    assert len(blob) <= ext["rpt_sz"], (spec["id"], len(blob), ext["rpt_sz"])
    return blob, a.labels


def _build_step_all_code(ext: dict, step_fn: int, max_idx: int) -> bytes:
    """在 step_all (114..116 B) 原位重构 ALL 组联调（支持 1/1024 下限 + 保比例 1/1 <-> 1.1/1）。"""
    a = _ThumbAsm(ext["step_all"])
    a.emit16(0xB5F1)                 # push {r0, r4, r5, r6, r7, lr}
    a.ldr_lit(4, ext["sa_lit0"])     # ldr r4, =gr_mode_arr (复用原版尾部字面量)
    a.ldr_lit(6, ext["sa_lit0"] + 4) # ldr r6, =gr_pwr_arr
    a.emit16(0x460F, 0x2200, 0x2503) # mov r7,r1; r2=0(flags); r5=3
    a.label("sa_sc")
    a.emit16(0x5D61, 0x2901)         # ldrb r1,[r4,r5]; cmp r1,#1
    a.bcc(1, "sa_sn")
    a.emit16(0x5D71, 0x2900)         # ldrb r1,[r6,r5]; cmp r1,#0
    a.bcc(1, "sa_nz")
    a.emit16(0x2301, 0x431A)         # bit0: has0
    a.b("sa_sn")
    a.label("sa_nz")
    a.emit16(0x2302, 0x431A, 0x2900 | max_idx)  # bit1: has_gt0; cmp r1,#max_idx
    a.bcc(3, "sa_sn")                # blo sa_sn
    a.emit16(0x2304, 0x431A)         # bit2: has_max
    a.label("sa_sn")
    a.emit16(0x3D01)                 # subs r5, #1
    a.bcc(5, "sa_sc")                # bpl sa_sc

    # 内联构造 _OD11_FLAG_ADDR = 0x200000FC (6 B, 无需字面量/对齐)
    a.emit16(0x2320, 0x061B, 0x33FC) # r3 = (0x20 << 24) + 0xFC
    a.emit16(0x7819, 0x2800)         # ldrb r1,[r3]; cmp r0,#0 (UP?)
    a.bcc(1, "sa_dn")
    # UP (dir == 0):
    a.emit16(0x0855)                 # lsrs r5, r2, #1 -> C = has0
    a.bcc(3, "sa_do")                # bcc sa_do (无 1/1 组 -> 正常上步进)
    a.emit16(0x2A01)                 # cmp r2, #1 (全部活动 M 组均为 1/1?)
    a.bcc(1, "sa_ret")               # 混合比例 -> 停止保护比例
    a.emit16(0x2101)                 # movs r1, #1 (1/1 -> 1.1/1)
    a.b("sa_wrod")
    a.label("sa_dn")
    # DOWN (dir != 0):
    a.emit16(0x0849)                 # lsrs r1, r1, #1 -> C=OD11, 且 OD11==1 时 r1 恰好变为 0!
    a.bcc(3, "sa_dn2")               # bcc sa_dn2
    a.emit16(0x0855)                 # C = has0
    a.bcc(3, "sa_dn2")               # bcc sa_dn2
    a.b("sa_wrod")                   # 写 r1=0 (1.1/1 -> 1/1)
    a.label("sa_dn2")
    a.emit16(0x08D5)                 # lsrs r5, r2, #3 -> C = has_max
    a.bcc(2, "sa_ret")               # bcs sa_ret
    a.label("sa_do")
    a.emit16(0x2503)                 # movs r5, #3
    a.label("sa_lp")
    a.emit16(0x5D60, 0x2801)         # ldrb r0,[r4,r5]; cmp r0,#1
    a.bcc(1, "sa_ln")
    a.emit16(0x9800, 0x5D71, 0x463A) # ldr r0,[sp]; ldrb r1,[r6,r5]; mov r2,r7
    a.bl(step_fn)
    a.emit16(0x5570)                 # strb r0,[r6,r5]
    a.label("sa_ln")
    a.emit16(0x3D01)                 # subs r5, #1
    a.bcc(5, "sa_lp")                # bpl sa_lp
    a.label("sa_ret")
    a.emit16(0xBDF1)                 # pop {r0, r4, r5, r6, r7, pc}
    a.label("sa_wrod")
    a.emit16(0x7019, 0xBDF1)         # strb r1, [r3]; pop {r0, r4, r5, r6, r7, pc}
    blob = a.finish()
    assert len(blob) <= ext["sa_lit0"] - ext["step_all"], (len(blob), ext["sa_lit0"] - ext["step_all"])
    return blob


def _build_ui_hook_code(
    base: int,
    draw_batt_orig: int,
    flag_addr: int,
    fb_page2: int,
    atk_badge_addr: int | None = None,
) -> bytes:
    """构造 ~90 B 主屏 UI 增强钩子：KEY=OFF 保持原版；KEY=ON/ON+AR 绘制分隔线与 [KEY] 徽章；ATK 时绘制 [ATK]。"""
    a = _ThumbAsm(base)
    a.emit16(0xB500)                 # push {lr}
    a.bl(draw_batt_orig)             # bl draw_batt_orig (保留 r0)
    a.ldr_lit(0, "lit_flag")
    a.emit16(0x7800, 0x2800 | KEY_FLAG_ON_VALUE)  # ldrb r0,[r0]; cmp r0,#1 (KEY=ON 或 ON+AR)
    a.bcc(3, "exit")                 # blo exit (仅 0=OFF 跳过)
    a.ldr_lit(0, "lit_fb2")
    a.emit16(0x2102, 0x2310)         # movs r1,#2; movs r3,#0x10 (y=19 水平视觉分隔线)
    a.label("l1")
    a.emit16(0x5C42, 0x431A, 0x5442, 0x3101, 0x2989)
    a.bcc(3, "l1")
    a.emit16(0x2238, 0x7082, 0x3089) # 左侧菱形端点 + 指针推进至 col=137
    a.adr(2, "pill")
    a.emit16(0x2100)
    a.label("l2")
    a.emit16(0x5C53, 0x5443, 0x3101, 0x291C)
    a.bcc(3, "l2")
    a.label("exit")
    if atk_badge_addr is not None:
        a.bl(atk_badge_addr)         # 4 B: 若 _AR_ATK_FLAG != 0 在 x=114..132 绘制反白 [ATK]
    a.emit16(0xBD00)
    a.pad4_zero()
    a.label("lit_flag")
    a.u32(flag_addr)
    a.label("lit_fb2")
    a.u32(fb_page2)
    a.label("pill")
    a.bytes_data(_KEY_PILL_BITMAP)
    return a.finish()


def _build_init_ar_cave(
    spec: dict,
    ext: dict,
    ar: dict,
    key: int,
) -> tuple[bytes, dict[str, int]]:
    """在 cc2500_init (376 B) 内安置：表驱动 47 寄存器初始化 + SPECK-64/128 (88 B) + ar_speck_pair + ar_write_freq_and_cal + k128。"""
    a = _ThumbAsm(ar["init_s"])
    key_idx = ext["key_idx"]
    wreg = spec["write_reg"]
    wcmd = spec["write_cmd"]
    dly = spec["delay_us"]

    # 1) 压缩 cc2500_init: 依次写入 Reg 0x00..0x2E (47 B 值表), 保持 r4==1 完好跳回 init_e
    a.label("init_loop_entry")
    a.emit16(0x2500)                 # movs r5, #0 (reg 0..46, r5 被 prologue 保存且 write_reg 不改 r4/r5)
    a.label("ilp")
    a.adr(1, "init_tbl")
    a.emit16(0x5D49, 0x4628)         # ldrb r1,[r1,r5]; mov r0,r5
    a.bl(wreg)
    a.emit16(0x3501, 0x2D2F)         # adds r5,#1; cmp r5,#47
    a.bcc(3, "ilp")
    a.b(ar["init_e"])

    # 2) NSA 官方 SPECK-64/128 块加密机器码 (88 B, 100% 复用 antireplay.emit_speck64_128_thumb1)
    a.label("speck64_128_enc")
    a.bytes_data(antireplay.emit_speck64_128_thumb1())

    # 3) ar_speck_pair(r0=is_tx, r1=p_word, r2=buf12) -> (r0=tag, r1=plain4)
    #    严格匹配 antireplay._compute_ks_and_tag:
    #      x1 = ((ctr24<<8)|meta) == ROR32(buf12[4..7], 24)
    #      y1 = ((ch<<24)|(id<<16)|0xA55A), ch = settings[5]+1, id = settings[6]
    #      xy = buf12 + 12 (_AR_XY)
    a.label("ar_speck_pair")
    a.emit16(0xB5F0)                 # push {r4, r5, r6, r7, lr}
    a.emit16(0x4604, 0x460D, 0x4616) # mov r4,r0(is_tx); mov r5,r1(p_word); mov r6,r2(buf12)
    a.emit16(0x6870, 0x2718, 0x41F8) # ldr r0,[r6,#4]; movs r7,#24; rors r0,r7 -> r0 = x1
    a.ldr_lit(3, "i_sb")
    a.emit16(0x7959, 0x3101, 0x0609) # ldrb r1,[r3,#5]; adds r1,#1; lsls r1,#24 -> ch<<24
    a.emit16(0x799A, 0x0412, 0x4311) # ldrb r2,[r3,#6]; lsls r2,#16; orrs r1,r2 -> | (id<<16)
    a.ldr_lit(2, "i_a55a")
    a.emit16(0x4311, 0x4607)         # orrs r1,r2 -> y1; mov r7,r0 (保存 x1)
    a.emit16(0x60F0, 0x6131)         # str r0,[r6,#12]; str r1,[r6,#16] (_AR_XY)
    a.emit16(0x1F30)                 # subs? NO! adds r0, r6, #12 -> mov r0,r6; adds r0,#12
    # (替换上面 0x1F30: 修正为 4630 300C!)
    a.buf[-2:] = struct.pack("<HH", 0x4630, 0x300C)
    a.adr(1, "i_k128")
    a.bl("speck64_128_enc")
    a.emit16(0x68F0, 0x6931)         # ldr r0,[r6,#12](ks_hi); ldr r1,[r6,#16](ks_lo)
    a.emit16(0x2C00)                 # cmp r4, #0 (TX?)
    a.bcc(0, "sp_rx")                # beq sp_rx
    a.emit16(0x404D, 0x6035)         # eors r5,r1(c_word=p^ks_lo); str r5,[r6,#0]
    a.b("sp_b2")
    a.label("sp_rx")
    a.emit16(0x6835)                 # ldr r5,[r6,#0] (c_word)
    a.label("sp_b2")
    a.emit16(0x4068, 0x404D, 0x4079) # x2=ks_hi^c; plain4=c^ks_lo; y2=ks_lo^x1 (省 mov r2,r1!)
    a.emit16(0x60F0, 0x6131)         # str r0,[r6,#12]; str r1,[r6,#16]
    a.emit16(0x4630, 0x300C)         # r0 = buf12 + 12 (_AR_XY)
    a.adr(1, "i_k128")
    a.bl("speck64_128_enc")
    a.emit16(0x68F0, 0x6931, 0x4048) # tag = tag_hi ^ tag_lo
    a.emit16(0x4629, 0xBDF0)         # mov r1,r5(plain4); pop {r4-r7, pc}

    # 4) ar_write_freq_and_cal(r0=freq24): KEY==2 时加合法 ISM 密钥频偏，写 0x0D/0E/0F 并校准
    a.label("ar_write_freq_and_cal")
    a.emit16(0xB510, 0x4604)         # push {r4, lr}; mov r4, r0
    a.ldr_lit(0, "i_sb")
    a.emit16(0x7800 | (key_idx << 6), 0x2802)  # ldrb r0,[r0,#key_idx]; cmp r0,#2
    a.bcc(1, "wf_go")
    a.ldr_lit(1, "i_fdelta")
    a.emit16(0x1864)                 # adds r4, r4, r1 (24-bit 合法频偏)
    a.label("wf_go")
    a.emit16(0x0C21, 0x200D)         # lsrs r1,r4,#16 (24位频点 0x5C..0x5F 永不溢出 bit24); movs r0,#0x0D
    a.bl(wreg)
    a.emit16(0x0A21, 0xB2C9, 0x200E) # lsrs r1,r4,#8; uxtb r1,r1; movs r0,#0x0E
    a.bl(wreg)
    a.emit16(0xB2E1, 0x200F)         # uxtb r1,r4; movs r0,#0x0F
    a.bl(wreg)
    a.emit16(0x2014)                 # delay_us(20)
    a.bl(dly)
    a.emit16(0x2033)                 # Strobe SCAL (0x33)
    a.bl(wcmd)
    a.emit16(0x207D, 0x00C0)         # delay_us(1000)
    a.bl(dly)
    a.emit16(0xBD10)

    # 5) ar_wreg_guard (30 B): 挂在 write_reg+2, KEY==2 时硬锁定 PKTLEN=12 (Reg 6) 与 WHITE_DATA=1 (Reg 8)
    a.label("ar_wreg_guard")
    a.ldr_lit(3, "i_sb")
    a.emit16(0x781B | (key_idx << 6), 0x2B02)
    a.bcc(1, "wg_dn")
    a.emit16(0x2806)
    a.bcc(1, "wg_c8")
    a.emit16(0x210C)                 # PKTLEN = 12
    a.b("wg_st")
    a.label("wg_c8")
    a.emit16(0x2808)
    a.bcc(1, "wg_dn")
    a.emit16(0x2340, 0x4319)         # PKTCTRL0 |= 0x40 (WHITE_DATA=1)
    a.label("wg_st")
    a.emit16(0x9101)                 # str r1, [sp, #4]
    a.label("wg_dn")
    a.emit16(0x2201, 0xA901, 0x4770) # movs r2,#1; add r1,sp,#4; bx lr

    # 常量表与字面量池（u32 在前、47B init_tbl 置尾，免末尾对齐填充！）
    a.pad4_zero()
    a.label("i_k128")
    k0, k1, k2, k3 = antireplay.derive_master_key_128(key)
    a.u32(k0, k1, k2, k3)
    a.label("i_sb")
    a.u32(spec["settings_base"])
    a.label("i_a55a")
    a.u32(0x0000A55A)
    a.label("i_fdelta")
    a.u32(antireplay.derive_cc2500_freq_delta(key) & 0xFFFFFFFF)
    a.label("init_tbl")
    a.bytes_data(ar["init_reg_vals"])

    blob = a.finish()
    cap = ar["init_e"] - ar["init_s"]
    assert len(blob) <= cap, (spec["id"], "init_cave", len(blob), cap)
    return blob, a.labels


def _build_p1_ar_cave(
    spec: dict,
    ext: dict,
    ar: dict,
    hdr_lbl: dict[str, int],
    init_lbl: dict[str, int],
) -> tuple[bytes, dict[str, int]]:
    """在 C.Fn Page 1 (CH/ID/BEEP, 392..394 B) 内安置：100% 像素一致压缩 + ar_unpack_verify + ar_pack_tx + ar_sync_phy。"""
    a = _ThumbAsm(ar["ch_s"])
    dg16 = spec["draw_glyph16"]
    draw_str_r = hdr_lbl["draw_str_r"]
    wreg = spec["write_reg"]

    # 1) 压缩 CH / ID / BEEP (与原版像素 100% 一致，含 BEEP 喇叭图标)
    a.adr(4, "p1_lbls")
    a.emit16(0x2504, 0x2602)         # row=4(CH), 6(ID), 8(BEEP), style=2
    a.label("p1_ll")
    a.bl(draw_str_r)
    a.emit16(0x3502, 0x2D0A)
    a.bcc(3, "p1_ll")

    a.ldr_lit(0, "p1_idx")
    a.emit16(0x7807)                 # r7 = cfn_idx
    a.ldr_lit(6, "p1_sb")            # r6 = settings_base
    a.emit16(0x2F05)                 # item 5: CH
    a.bcc(1, "p1_c6")
    a.emit16(0x7970, 0x3001)         # r0 = settings[5] + 1 (01..32)
    a.b("p1_2dig")

    a.label("p1_c6")
    a.emit16(0x2F06)                 # item 6: ID
    a.bcc(1, "p1_c7")
    a.emit16(0x79B0, 0x2800)         # r0 = settings[6] (0..99)
    a.bcc(1, "p1_2dig")
    a.ldr_lit(4, "p1_off")           # ID==0 -> OFF
    a.emit16(0x2504, 0x2601)
    a.bl(draw_str_r)
    a.b("p1_arr0")

    a.label("p1_2dig")               # r0 = 1..99 -> 2 位十进制 @ row=4, x=0x5A / 0x61
    a.emit16(0x210A)
    a.bl(spec["div_fn"])             # r0 = tens, r1 = ones
    a.emit16(0x460D, 0x4602)         # r5 = ones; r2 = tens
    a.emit16(0x2004, 0x215A, 0x2301)
    a.bl(dg16)
    a.emit16(0x2004, 0x2161, 0x462A, 0x2301)
    a.bl(dg16)
    a.label("p1_arr0")
    a.emit16(0x2004, 0x2150, 0x2241, 0x2300)  # '->' @ row=4
    a.bl(dg16)
    a.emit16(0x2000)
    a.bl(ext["hl_val_fn"])
    a.b("p1_go_hl")

    a.label("p1_c7")
    a.emit16(0x2F07)                 # item 7: BEEP
    a.bcc(1, "p1_go_hl")
    a.emit16(0x2002, 0x2146)         # beep_icon(2, 0x46)
    a.bl(ar["beep_icon"])
    a.ldr_lit(4, "p1_off")
    a.emit16(0x2504, 0x2601)
    a.bl(draw_str_r)                 # OFF
    a.emit16(0x2506)
    a.bl(draw_str_r)                 # ON
    a.ldr_lit(0, "p1_sb")
    a.emit16(0x79C5, 0x0068, 0x3004) # r5 = settings[7]; r0 = 4 + 2*r5
    a.emit16(0x2150, 0x2241, 0x2300)
    a.bl(dg16)
    a.emit16(0x4628)
    a.bl(ext["hl_val_fn"])

    a.label("p1_go_hl")
    a.ldr_lit(0, "p1_hl")
    a.emit16(0x4700)                 # bx hl_addr|1

    # 2) ar_unpack_verify(r0=buf12, r1=out4): 验签 32b MAC + W=4096 滑动窗 + KeeLoq 双帧重同步 + ATK 告警
    a.label("ar_unpack_verify")
    a.emit16(0xB5F0)                 # push {r4, r5, r6, r7, lr}
    a.emit16(0x4604, 0x460D)         # r4=buf12 (_AR_BUF12), r5=out4
    a.emit16(0x2000, 0x4622)         # r0=0(RX), r2=buf12
    a.bl(init_lbl["ar_speck_pair"])  # -> r0=want_tag, r1=plain4
    a.emit16(0x68A2, 0x4290)         # ldr r2,[r4,#8](rx_tag); cmp r0,r2
    a.bcc(1, "uv_atk")               # bad_mac -> ATK!
    a.emit16(0x6860)                 # ldr r0,[r4,#4] (ctr_meta)
    a.emit16(0x0206, 0x0A36)         # lsls r6,r0,#8; lsrs r6,r6,#8 -> ctr24
    a.emit16(0x0E07, 0x2203, 0x4017, 0x00BF)  # lsrs r7,r0,#24; &3; lsls r7,#2 (slot*4)
    # 24-bit 顶格防永锁拦截 (ctr24 >= 0xFFFF00 -> ATK=1 + 丢弃)
    a.emit16(0x0A30, 0x3001, 0x0C00) # lsrs r0,r6,#8; adds r0,#1; lsrs r0,r0,#16
    a.bcc(1, "uv_atk")               # bne uv_atk
    a.emit16(0x4623, 0x3B24)         # r3 = buf12 - 36 == _AR_LAST_CTR (0x200000C0)
    a.emit16(0x59D8, 0x4286)         # ldr r0,[r3,r7](prev); cmp r6,r0
    a.bcc(9, "uv_atk")               # bls uv_atk (ctr24 <= prev -> REPLAY -> ATK!)
    a.emit16(0x1A30, 0x2201, 0x0312, 0x4290)  # subs r0,r6,r0; r2=4096; cmp diff,4096
    a.bcc(8, "uv_far")               # bhi uv_far (超出 4096 窗口 -> KeeLoq 双帧重同步)
    a.label("uv_acc")
    a.emit16(0x51DE)                 # str r6,[r3,r7] (last_ctr[slot] = ctr24)
    a.emit16(0x3310, 0x2000, 0x51D8) # cand_ctr[slot] = 0
    a.b("uv_wr")
    a.label("uv_far")
    a.emit16(0x461A, 0x3210, 0x59D0) # r2=&cand_ctr[0]; ldr r0,[r2,r7]
    a.emit16(0x2800)                 # cmp cand, #0
    a.bcc(0, "uv_arm")
    a.emit16(0x3001, 0x4286)         # adds r0,#1; cmp ctr24, cand+1
    a.bcc(0, "uv_acc")               # beq uv_acc (双帧重同步成功!)
    a.label("uv_arm")
    a.emit16(0x51D6, 0x2100)         # cand_ctr[slot] = ctr24; plain4 = 0 (不置 ATK)
    a.b("uv_wr")
    a.label("uv_atk")
    a.emit16(0x2001, 0x7520, 0x2100) # movs r0,#1; strb r0,[r4,#20](_AR_ATK_FLAG=1); plain4=0
    a.label("uv_wr")                 # 非对齐安全按字节写入 out4[0..3]
    a.emit16(0x7029, 0x0A09, 0x7069, 0x0A09, 0x70A9, 0x0A09, 0x70E9)
    a.emit16(0xBDF0)

    # 3) ar_pack_tx(r0=in4, r1=buf12): 非对齐读 4B + tx_ctr++ + 加密并写 12B 安全帧
    a.label("ar_pack_tx")
    a.emit16(0xB510, 0x460C)         # push {r4, lr}; r4 = buf12
    a.emit16(0x78C1, 0x0209, 0x7882, 0x4311)  # r1 = in4[3]<<8 | in4[2]
    a.emit16(0x0209, 0x7842, 0x4311)          # <<8 | in4[1]
    a.emit16(0x0209, 0x7802, 0x4311)          # <<8 | in4[0] (LE u32)
    a.emit16(0x4623, 0x3B04, 0x681A, 0x3201)  # r3=_AR_TX_CTR; r2=*r3 + 1
    a.emit16(0x0212, 0x0A12, 0x2A00)          # ctr24 = r2 & 0xFFFFFF; cmp #0
    a.bcc(1, "pt_ok")
    a.emit16(0x2201)
    a.label("pt_ok")
    a.emit16(0x601A, 0x6062)         # _AR_TX_CTR=ctr24; buf12[4..7]=ctr24 (tx_id=0, meta=0)
    a.emit16(0x2001, 0x4622)         # r0=1(TX), r2=buf12
    a.bl(init_lbl["ar_speck_pair"])  # 加密写入 buf12[0..3], 返回 r0=tag
    a.emit16(0x60A0, 0xBD10)         # buf12[8..11]=tag; pop {r4, pc}

    # 4) ar_chk_1a (14 B): 封堵 RX 状态机 0x1A 盲闪入口 (复用 p1_sb)
    a.label("ar_chk_1a")
    a.ldr_lit(0, "p1_sb")
    a.emit16(0x7800 | (ext["key_idx"] << 6), 0x2802)
    a.bcc(0, "c1a_cmp")
    a.emit16(ar["chk1a_ldrb"])
    a.label("c1a_cmp")
    a.emit16(0x281A, 0x4770)

    a.pad4_zero()
    a.label("p1_idx")
    a.u32(spec["cfn_idx_ram"])
    a.label("p1_sb")
    a.u32(spec["settings_base"])
    a.label("p1_off")
    a.u32(hdr_lbl["tbl_ext_off"])
    a.label("p1_hl")
    a.u32(ext["hl_addr"] | 1)
    a.label("p1_lbls")
    a.bytes_data(
        bytes([0x19, 0x0C, 0x20, 0x11, 0xFF])                    # CH (5B)
        + bytes([0x19, 0x12, 0x20, 0x0D, 0xFF])                  # ID (5B)
        + bytes([0x12, 0x0B, 0x19, 0x0E, 0x20, 0x0E, 0x27, 0x19, 0xFF])  # BEEP (9B)
    )

    blob = a.finish()
    cap = ar["p2_s"] - ar["ch_s"]
    assert len(blob) <= cap, (spec["id"], "p1_cave", len(blob), cap)
    return blob, a.labels


def _build_p2_ar_cave(
    spec: dict,
    dm: dict,
    ext: dict,
    ar: dict,
    hdr_lbl: dict[str, int],
    atk_badge_addr: int,
    p1_lbl: dict[str, int],
) -> tuple[bytes, dict[str, int]]:
    """在 C.Fn Page 2 (p2_s..p2_pool, 364/400 B, 零外部引用) 内安置：LIGHT+LCD 完整压缩 + sync_phy/wfifo/(Canon rfifo)/atk_batt。"""
    a = _ThumbAsm(ar["p2_s"])
    dg16 = spec["draw_glyph16"]
    draw_str_r = hdr_lbl["draw_str_r"]
    wreg = spec["write_reg"]
    key_idx = ext["key_idx"]

    # 1) 压缩 LIGHT (item 8) + 完整 LCD (item 9, -3..+3 三行窗口), 精确恢复 after_lcd 寄存器契约
    a.adr(4, "p2_str")
    a.emit16(0x2502, 0x2602)         # row=2, style=2: LIGHT
    a.bl(draw_str_r)                 # r4 -> 12sec
    a.ldr_lit(7, "p2_idx")
    a.emit16(0x783F, 0x2F08)         # r7 = cfn_idx; cmp #8
    a.bcc(1, "p2_lcd_lbl")
    a.emit16(0x2504, 0x2601)
    a.bl(draw_str_r)                 # 12sec
    a.ldr_lit(4, "p2_off")
    a.emit16(0x2506)
    a.bl(draw_str_r)                 # OFF
    a.emit16(0x2508)
    a.bl(draw_str_r)                 # ON
    a.ldr_lit(0, "p2_sb")
    a.emit16(0x7A05, 0x0068, 0x3004) # r5=settings[8]; row=4+2*r5
    a.emit16(0x2150, 0x2241, 0x2300)
    a.bl(dg16)
    a.emit16(0x4628)
    a.bl(ext["hl_val_fn"])

    a.label("p2_lcd_lbl")
    a.adr(4, "p2_str")
    a.emit16(0x3416, 0x2504, 0x2602) # p2_str + 22 -> LCD (省独立 pad4!), row=4, style=2
    a.bl(draw_str_r)
    a.emit16(0x2F09)                 # cfn_idx == 9 (LCD)?
    a.bcc(1, "p2_exit")
    a.ldr_lit(0, "p2_sb")
    a.emit16(0x7A45, 0x2700)         # r5 = settings[9] (0..6); r7 = k (0, 1, 2 -> row 4, 6, 8)
    a.label("p2_lcd_lp")
    a.emit16(0x1C68, 0x1BC0, 0x2806) # idx = r5 + 1 - r7; cmp idx, #6
    a.bcc(8, "p2_lcd_nx")            # bhi p2_lcd_nx
    a.emit16(0x007C, 0x3404, 0x0040) # r4 = 4 + 2*r7; idx * 2
    a.adr(1, "p2_str")
    a.emit16(0x311D, 0x180E, 0x7832, 0x2A00) # p2_str + 29 -> lcd_tbl; r6=&tbl[idx]; r2=sign; cmp #0
    a.bcc(0, "p2_lcd_dig")
    a.emit16(0x4620, 0x215A, 0x2301)
    a.bl(dg16)
    a.label("p2_lcd_dig")
    a.emit16(0x4620, 0x2161, 0x7872, 0x2301)
    a.bl(dg16)
    a.label("p2_lcd_nx")
    a.emit16(0x3701, 0x2F03)
    a.bcc(3, "p2_lcd_lp")
    a.emit16(0x2006, 0x2150, 0x2241, 0x2300)
    a.bl(dg16)
    a.emit16(0x2001)
    a.bl(ext["hl_val_fn"])

    a.label("p2_exit")
    if ext["orig_cnt"] == 12:
        a.emit16(0x2461, 0x2508, 0x275A)
        a.ldr_lit(6, "p2_idx")
    elif ext["orig_cnt"] == 11:
        a.emit16(0x2461, 0x2520, 0x265A, 0x272A)
    a.ldr_lit(0, "p2_after")
    a.emit16(0x4700)

    # 2) ar_sync_phy(r0=sync16, r1=key_mode): 写 SYNC1/0 + PKTCTRL0 + PKTLEN + 刷新频偏
    a.label("ar_sync_phy")
    a.emit16(0xB530, 0x4604, 0x460D)
    a.emit16(0x0A21, 0x2004)
    a.bl(wreg)
    a.emit16(0xB2E1, 0x2005)
    a.bl(wreg)
    a.emit16(0x2400, 0x2104, 0x2D02)
    a.bcc(1, "sp_clr")
    a.emit16(0x2440, 0x210C)
    a.b("sp_wr")
    a.label("sp_clr")
    a.ldr_lit(0, "p2_buf12")
    a.emit16(0x7504)                 # strb r4(=0), [buf12, #20] (_AR_ATK_FLAG = 0, 省 4 B!)
    a.label("sp_wr")
    a.emit16(0xB402, 0x4621, 0x2008)
    a.bl(wreg)
    a.emit16(0xBC02, 0x2006)
    a.bl(wreg)
    a.ldr_lit(0, "p2_sb")
    a.emit16(0x7940)
    a.bl(ar["setch"])
    a.emit16(0xBD30)

    # 3) Canon 400 B 洞直纳 ar_rfifo_hook（非 Canon 已托管于 p0_s 尾部！）
    if ext["is_canon"]:
        a.label("ar_rfifo_hook")
        a.emit16(0xB510, 0x4604)
        a.ldr_lit(3, "p2_sb")
        a.emit16(0x781B | (key_idx << 6), 0x2B02)
        a.bcc(0, "rf_ar")
        a.emit16(0x460A, 0x4621, 0x20FF)
        a.bl(ar["rburst"])
        a.emit16(0xBD10)
        a.label("rf_ar")
        a.emit16(0x20FF, 0x220C)
        a.ldr_lit(1, "p2_buf12")
        a.bl(ar["rburst"])
        a.ldr_lit(0, "p2_buf12")
        a.emit16(0x4621)
        a.bl(p1_lbl["ar_unpack_verify"])
        a.emit16(0xBD10)

    # 4) ar_wfifo_hook(r0=buf, r1=len): KEY==2 时将 4B 打包为 12B 加密帧（并封堵 len!=4 盲闪发送）
    a.label("ar_wfifo_hook")
    a.emit16(0xB510, 0x4604)
    a.ldr_lit(3, "p2_sb")
    a.emit16(0x781B | (key_idx << 6), 0x2B02)
    a.bcc(0, "wf_ar")
    a.emit16(0x460A, 0x4621, 0x207F)
    a.bl(ar["wburst"])
    a.emit16(0xBD10)
    a.label("wf_ar")
    a.emit16(0x2904)
    a.bcc(1, "wf_ret")
    a.emit16(0x4620)
    a.ldr_lit(1, "p2_buf12")
    a.bl(p1_lbl["ar_pack_tx"])
    a.emit16(0x207F, 0x220C)
    a.ldr_lit(1, "p2_buf12")
    a.bl(ar["wburst"])
    a.label("wf_ret")
    a.emit16(0xBD10)

    # 5) ar_atk_batt_hook (非 Canon 托管于 p2_cave; Canon 已托管于 p0_s 尾部!)
    if not ext["is_canon"]:
        a.label("ar_atk_batt_hook")
        a.emit16(0xB500)
        a.bl(dm["draw_batt_orig"])
        a.bl(atk_badge_addr)
        a.emit16(0xBD00)

    a.pad4_zero()
    a.label("p2_idx")
    a.u32(spec["cfn_idx_ram"])
    a.label("p2_sb")
    a.u32(spec["settings_base"])
    a.label("p2_off")
    a.u32(hdr_lbl["tbl_ext_off"])
    a.label("p2_buf12")
    a.u32(_AR_BUF12)
    a.label("p2_after")
    a.u32(ar["after_lcd"] | 1)
    a.label("p2_str")
    # 紧贴拼接: LIGHT(11B) + 12sec(11B) [+22] + LCD(7B) [+29] + lcd_tbl(14B) = 43 B 零填充!
    a.bytes_data(
        bytes([0x0E, 0x15, 0x15, 0x12, 0x1C, 0x10, 0x23, 0x11, 0x2A, 0x1D, 0xFF])
        + bytes([0x5A, 0x01, 0x61, 0x02, 0x69, 0x36, 0x70, 0x28, 0x77, 0x26, 0xFF])
        + bytes([0x15, 0x15, 0x1C, 0x0C, 0x23, 0x0D, 0xFF])
        + bytes.fromhex("4203420242010000430143024303")
    )

    blob = a.finish()
    cap = ar["p2_pool"] - ar["p2_s"]
    assert len(blob) <= cap, (spec["id"], "p2_cave", len(blob), cap)
    return blob, a.labels


def _build_setch_ar_code(ar: dict, init_lbl: dict[str, int]) -> tuple[bytes, dict[str, int]]:
    """在 cc2500_set_channel (60 B, sync_fn-0x40..sync_fn-4) 内重构信道频偏 + ar_boot_zero (18 B)。"""
    a = _ThumbAsm(ar["setch"])
    a.label("setch")
    a.emit16(0xB530)                 # push {r4, r5, lr}
    a.emit16(0x211F, 0x4008, 0x4604) # r4 = ch & 0x1F (0..31)
    a.emit16(0x2520, 0x062D, 0x35F9, 0x702C)  # _AR_CH_CACHE (0x200000F9) = r4
    a.ldr_lit(5, ar["setch"] + 60)   # 复用原版 ftab 字面量 (@sync_fn - 4)
    a.emit16(0x5D28, 0x0400)         # FREQ2 << 16
    a.emit16(0x3520, 0x5D29, 0x0209, 0x4308)  # | (FREQ1 << 8)
    a.emit16(0x3520, 0x5D29, 0x4308) # | FREQ0
    a.bl(init_lbl["ar_write_freq_and_cal"])
    a.emit16(0xBD30)

    # ar_boot_zero (18 B): 清零 0x200000C0..0x200000FF (64 B 保留 SRAM)
    a.label("ar_boot_zero")
    a.emit16(0x2000, 0x2120, 0x0609, 0x22C0)  # r0=0, r1=0x20000000, r2=0xC0
    a.label("bz_lp")
    a.emit16(0x5088, 0x3204, 0x0613) # str r0,[r1,r2]; adds r2,#4; lsls r3,r2,#24 (r2==0x100 -> Z=1!)
    a.bcc(1, "bz_lp")
    a.emit16(0x4770)

    blob = a.finish()
    assert len(blob) <= 60, ("setch", len(blob))
    return blob, a.labels


def _emit_lut_helpers(
    a: _ThumbAsm,
    sites: dict,
    max_idx: int,
    lut_addr: int,
    od_lit_lbl: str,
    emit_od_lit: bool = True,
    od_flag: int = _OD11_FLAG_ADDR,
) -> None:
    """在指定 _ThumbAsm 末尾追加 1.1/1 独立 LUT 钩子 (lut_r0/r1/r2 或 v1c_lut + ctrig)。"""
    trig = sites["trig_info"]
    kind = trig["kind"]
    is_v1c = sites["is_dual"]
    if not is_v1c:
        if kind == "sfop":
            used_regs = {trig["m_reg"], trig["rpt_reg"]}
            if "r2" in used_regs:
                a.label("lut_r2")
                a.emit16(0x4610)
                a.b("lut_r0")
            if "r1" in used_regs:
                a.label("lut_r1")
                a.emit16(0x4608)
        elif kind == "nikon":
            a.label("lut_r1")
            a.emit16(0x4608)
        a.label("lut_r0")
        a.emit16(0x2800 | max_idx)
        a.bcc(1, "use_lut")
        a.ldr_lit(1, od_lit_lbl)
        a.emit16(0x7809, 0x2901)
        a.bcc(1, "use_lut")
        a.ldr_lit(0, "u_odus")
        a.emit16(0x4770)
        a.label("use_lut")
        a.ldr_lit(1, "u_lut")
        a.emit16(0x0040, 0x5A08, 0x4770)
        if kind == "canon":
            a.label("ctrig")
            a.emit16(0x7002, 0x429A)
            a.bcc(1, "c_norm")
            a.ldr_lit(0, od_lit_lbl)
            a.emit16(0x7800, 0x2801)
            a.bcc(1, "c_norm")
            a.adr(1, "u_odus")
            a.emit16(0x2000, 0x4770)
            a.label("c_norm")
            a.emit16(0x0050, 0x4770)
        a.pad4_zero()
        if emit_od_lit:
            a.label(od_lit_lbl)
            a.u32(od_flag)
        a.label("u_lut")
        a.u32(lut_addr)
        a.label("u_odus")
        a.u32(sites["overdrive_us"])
    else:
        a.label("v1c_lut")
        a.emit16(0x2800 | max_idx)
        a.bcc(1, "v1c_tab")
        a.ldr_lit(2, od_lit_lbl)
        a.emit16(0x7812, 0x2A01)
        a.bcc(1, "v1c_tab")
        a.emit16(0x2900)
        a.bcc(1, "v1c_r1")
        a.ldr_lit(0, "u_odus0")
        a.emit16(0x4770)
        a.label("v1c_r1")
        a.ldr_lit(0, "u_odus1")
        a.emit16(0x4770)
        a.label("v1c_tab")
        a.ldr_lit(2, "u_lut")
        a.emit16(0x1889, 0x0040, 0x5A08, 0x4770)
        a.label("ctrig")
        a.emit16(0x7002, 0x429A)
        a.bcc(1, "c_norm")
        a.ldr_lit(0, od_lit_lbl)
        a.emit16(0x7800, 0x2801)
        a.bcc(1, "c_norm")
        a.ldr_lit(2, "u_lut")
        a.emit16(0x4291)
        a.bcc(1, "c_r1")
        a.adr(1, "u_odus0")
        a.emit16(0x2000, 0x4770)
        a.label("c_r1")
        a.adr(1, "u_odus1")
        a.emit16(0x2000, 0x4770)
        a.label("c_norm")
        a.emit16(0x0050, 0x4770)
        a.pad4_zero()
        if emit_od_lit:
            a.label(od_lit_lbl)
            a.u32(od_flag)
        a.label("u_lut")
        a.u32(lut_addr)
        a.label("u_odus0")
        a.u32(sites["overdrive_us"])
        a.label("u_odus1")
        a.u32(8000)


def _build_step_and_sml_code(
    base: int,
    font16y: int,
    unlock_1024: bool = True,
    overdrive_11: bool = True,
    font24: int = 0,
    od_flag: int = _OD11_FLAG_ADDR,
) -> tuple[bytes, dict[str, int]]:
    """构造步进函数 step_fn(含可选 1.1/1 独立扩展档位) + 共用点阵对渲染 dp / step_dp24 + 分组小字体 sml。"""
    a = _ThumbAsm(base)
    max_idx = 0x64 if unlock_1024 else 0x50

    if overdrive_11:
        a.emit16(0xB410, 0x29FF)     # push {r4}; cmp r1, #0xff
        a.bcc(0, "s_ret_pop")
        a.ldr_lit(4, "lit_od")
        a.emit16(0x2A01)
        a.bcc(0, "v_step")
        a.emit16(0x2A0A)
        a.bcc(0, "v_step")
        a.emit16(0x2A03)
        a.bcc(0, "v_step")
        a.emit16(0x2900)
        a.bcc(0, "s_ret_pop")
        a.emit16(0x2300, 0x7023)
        a.b("s_ret_pop")
        a.label("v_step")
        a.emit16(0x2900)
        a.bcc(1, "clr_go")
        a.emit16(0x2800)
        a.bcc(1, "p0_dn")
        a.emit16(0x2301, 0x7023)     # 1/1(0x00) UP -> 1.1/1(0x00, OD=1)
        a.b("s_ret_pop")
        a.label("p0_dn")
        a.emit16(0x7823, 0x2B01)
        a.bcc(1, "do_step")
        a.emit16(0x2300, 0x7023)     # 1.1/1(0x00, OD=1) DN -> 1/1(0x00, OD=0)
        a.b("s_ret_pop")
        a.label("clr_go")
        a.emit16(0x2300, 0x7023)
        a.label("do_step")
        a.emit16(0x2A03)
        a.bcc(1, "st_1_10")
    else:
        a.emit16(0x29FF)
        a.bcc(0, "s_ret")
        a.emit16(0x2A01)
        a.bcc(0, "st_1_10")
        a.emit16(0x2A0A)
        a.bcc(0, "st_1_10")
        a.emit16(0x2A03)
        a.bcc(1, "s_ret")

    # 0.3 EV 步进
    a.emit16(0x2300)
    a.label("div10")
    a.emit16(0x290A)
    a.bcc(3, "div_done")
    a.emit16(0x390A, 0x330A)
    a.b("div10")
    a.label("div_done")
    a.emit16(0x2800)
    a.bcc(1, "d_inc")
    a.emit16(0x2900)
    a.bcc(1, "up_nz")
    a.emit16(0x2B00)
    a.bcc(0, "ret_3")
    a.emit16(0x3B03)
    a.b("ret_3")
    a.label("up_nz")
    a.emit16(0x2903)
    a.bcc(9, "ret_3")
    a.emit16(0x2907)
    a.bcc(9, "add3")
    a.emit16(0x3307)
    a.b("ret_3")
    a.label("d_inc")
    a.emit16(0x2903)
    a.bcc(3, "add3")
    a.emit16(0x2907)
    a.bcc(3, "add7")
    a.emit16(0x330A)
    a.b("ret_3_c")
    a.label("add3")
    a.emit16(0x3303)
    a.b("ret_3_c")
    a.label("add7")
    a.emit16(0x3307)
    a.label("ret_3_c")
    a.emit16(0x4619)
    a.b("clamp_max")
    a.label("ret_3")
    a.emit16(0x4619)
    a.b("s_ret_pop" if overdrive_11 else "s_ret")

    # 0.1 EV / 1.0 EV 共用步进
    a.label("st_1_10")
    a.emit16(0x2800)
    a.bcc(1, "st_dn")
    a.emit16(0x4291)
    a.bcc(9, "ret_0")
    a.emit16(0x1A89)
    a.b("s_ret_pop" if overdrive_11 else "s_ret")
    a.label("ret_0")
    a.emit16(0x2100)
    a.b("s_ret_pop" if overdrive_11 else "s_ret")
    a.label("st_dn")
    a.emit16(0x1889)
    a.label("clamp_max")
    a.emit16(0x2900 | max_idx)
    a.bcc(9, "s_ret_pop" if overdrive_11 else "s_ret")
    a.emit16(0x2100 | max_idx)
    if overdrive_11:
        a.label("s_ret_pop")
        a.emit16(0x4608, 0xBC10, 0x4770)
    else:
        a.label("s_ret")
        a.emit16(0x4608, 0x4770)

    # 点阵字模对绘制辅助 dp(r0=tbl, r1=col_off, r2=font_fn, r5=rem_digit, r6=row, r7=x_base)
    a.label("dp")
    a.emit16(0xB516, 0x4604)
    a.label("dp_l")
    a.emit16(0x7821, 0x29FF)
    a.bcc(0, "dp_q")
    a.emit16(0x9800, 0x1809, 0x19C9, 0xB2C9, 0x7862, 0x9B01, 0x2A80)
    a.bcc(3, "dp_nb")
    a.emit16(0x3A80, 0x3350)
    a.label("dp_nb")
    a.emit16(0x2A7E)
    a.bcc(1, "dp_call")
    a.emit16(0x462A)
    a.label("dp_call")
    a.emit16(0x3301, 0x469C, 0x4630, 0x2301, 0x47E0, 0x3402)
    a.b("dp_l")
    a.label("dp_q")
    a.emit16(0xBD16)

    if overdrive_11:
        a.label("step_dp24")
        a.ldr_lit(2, "l_f24")
        a.b("dp")

    a.label("sml")
    if unlock_1024:
        if overdrive_11:
            a.emit16(0x2AFF)
            a.bcc(0, "sm_o")
            a.emit16(0x2A00)
            a.bcc(1, "sm_chk")
            a.ldr_lit(3, "lit_od")
            a.emit16(0x781B, 0x2B01)
            a.bcc(0, "sm_go_save")
            a.b("sm_o")
            a.label("sm_chk")
            a.emit16(0x2A50)
            a.bcc(8, "sm_go_save")
            a.label("sm_o")
            a.emit16(0x2050, 0x1A80, 0x4770)
            a.label("sm_go_save")
            a.emit16(0x4606, 0x460F)
            a.emit16(0x2A00)
            a.bcc(1, "sm_ext")
            a.emit16(0x2500)
            a.adr(0, "t_tbl")
            a.emit16(0x301D)         # t_s11 @+29
            a.b("sm_go")
        else:
            a.emit16(0x2AFF)
            a.bcc(0, "sm_o")
            a.emit16(0x2A50)
            a.bcc(8, "sm_ext_0")
            a.label("sm_o")
            a.emit16(0x2050, 0x1A80, 0x4770)
            a.label("sm_ext_0")
            a.emit16(0x4606, 0x460F)
        a.label("sm_ext")
        a.emit16(0x2564, 0x1AAD)
        a.adr(0, "t_tbl")
        a.emit16(0x2400, 0x2D0A)
        a.bcc(3, "sm_1024")
        a.emit16(0x3D0A)
        a.b("sm_go")
        a.label("sm_1024")
        a.emit16(0x3009, 0x2404)
        a.label("sm_go")
        a.emit16(0x2100)
        a.ldr_lit(2, "l_f16")
        a.bl("dp")
        a.emit16(0x2D00)
        a.bcc(0, "sm_done")
        a.adr(0, "t_tbl")
        a.emit16(0x3014)             # t_srem @+20
        a.emit16(0x4621)
        a.ldr_lit(2, "l_f16")
        a.bl("dp")
        a.label("sm_done")
        a.emit16(0xBDF7)
    else:
        assert overdrive_11
        a.emit16(0x2A00)
        a.bcc(1, "sm_o")
        a.ldr_lit(3, "lit_od")
        a.emit16(0x781B, 0x2B01)
        a.bcc(0, "sm_11")
        a.label("sm_o")
        a.emit16(0x2050, 0x1A80, 0x4770)
        a.label("sm_11")
        a.emit16(0x4606, 0x460F)
        a.adr(0, "t_s11")
        a.emit16(0x2100)
        a.ldr_lit(2, "l_f16")
        a.bl("dp")
        a.emit16(0xBDF7)

    a.pad4_zero()
    if overdrive_11:
        a.label("lit_od")
        a.u32(od_flag)
        a.label("l_f24")
        a.u32(font24)
    a.label("l_f16")
    a.u32(font16y)
    if unlock_1024:
        a.label("t_tbl")
        a.bytes_data(bytes([
            0, 0x47, 10, 5, 17, 1, 24, 2, 0xFF,          # 9 B: t_s512 (+0)
            0, 0x47, 8, 1, 14, 0, 21, 2, 28, 4, 0xFF,    # 11 B: t_s1024 (+9)
            32, 0x43, 40, 0, 47, 0x40, 50, 0x7E, 0xFF,   # 9 B: t_srem (+20)
        ] + ([0, 1, 6, 0x40, 8, 1, 14, 0x44, 20, 1, 0xFF] if overdrive_11 else [])))
    elif overdrive_11:
        a.label("t_s11")
        a.bytes_data(bytes([0, 1, 6, 0x40, 8, 1, 14, 0x44, 20, 1, 0xFF]))
    return a.finish(), a.labels


def _build_big_engine_code(
    base: int,
    is_r1_m: bool,
    is_r1_r: bool,
    hret_m: int,
    hret_r: int,
    font24: int,
    dp_addr: int,
    unlock_1024: bool = True,
    overdrive_11: bool = True,
    step_dp24: int = 0,
    sites: dict | None = None,
    lut_addr: int = 0,
    od_flag: int = _OD11_FLAG_ADDR,
) -> tuple[bytes, dict[str, int]]:
    """构造主屏 M 与 RPT/Slave 大号功率渲染引擎（已修复 +0.1..+0.9 余数显示缺陷）。"""
    a = _ThumbAsm(base)
    if unlock_1024:
        for tag, is_r1, l_h in (("bigM", is_r1_m, "l_hm"), ("bigR", is_r1_r, "l_hr")):
            a.label(tag)
            if is_r1:
                a.ldr_lit(2, l_h)
            else:
                a.emit16(0x4601)
                a.ldr_lit(2, l_h)
            if tag == "bigM":
                a.b("big_chk")
        a.label("big_chk")
        a.emit16(0x29FF)
        a.bcc(0, "b_oem")
        if overdrive_11:
            a.emit16(0x2900)
            a.bcc(0, "b_chk0")
        a.emit16(0x2950)
        a.bcc(8, "big_c")
        a.label("b_oem")
        a.emit16(0x2050, 0x1A40, 0x4770)
        if overdrive_11:
            a.label("b_chk0")
            a.ldr_lit(0, "l_od")
            a.emit16(0x7800, 0x2801)
            a.bcc(1, "b_oem")
        a.label("big_c")
        a.emit16(0x4627, 0x9200, 0x9E03, 0x2564, 0x1A6D)
        if overdrive_11:
            a.emit16(0x2D64)
            a.bcc(1, "b_not11")
            a.emit16(0x2500)
            a.adr(0, "t_btbl")
            a.emit16(0x3021, 0x2100)     # t_b11 @+33, r5=0 不绘后缀
            a.b("b_dp_go")
            a.label("b_not11")
        a.adr(0, "t_btbl")
        a.emit16(0x2100, 0x2D0A)
        a.bcc(3, "b_1024")
        a.emit16(0x3D0A)
        a.b("b_go")
        a.label("b_1024")
        # Move 1024 two columns toward the slash and its EV suffix
        # one column right. The 4 and plus sign used to share a column.
        a.emit16(0x300B, 0x2102)
        a.label("b_go")
        a.emit16(0x9101, 0x2100)
        a.label("b_dp_go")
        if overdrive_11:
            a.bl(step_dp24)
        else:
            a.ldr_lit(2, "l_f24")
            a.bl(dp_addr)
        a.emit16(0x2D00)
        a.bcc(0, "b_done")
        # 保留 r5 (1..9 余数数字) 直接绘制 t_brem 后落入 b_done！
        a.adr(0, "t_btbl")
        a.emit16(0x3018, 0x9901)         # t_brem @+24, r1=col_off
        if overdrive_11:
            a.bl(step_dp24)
        else:
            a.ldr_lit(2, "l_f24")
            a.bl(dp_addr)
        a.label("b_done")
        a.emit16(0x463C, 0x9B00, 0x4718)
        a.pad4_zero()
        a.label("l_hm")
        a.u32(hret_m | 1)
        a.label("l_hr")
        a.u32(hret_r | 1)
        if overdrive_11:
            a.label("l_od")
            a.u32(od_flag)
        else:
            a.label("l_f24")
            a.u32(font24)
        a.label("t_btbl")
        a.bytes_data(bytes([
            0, 1, 8, 0x13, 0x10, 0x85, 0x1B, 0x81, 0x26, 0x82, 0xFF,             # 11 B: t_b512 (+0)
            0, 1, 8, 0x13, 0x0D, 0x81, 0x15, 0x80, 0x1F, 0x82, 0x29, 0x84, 0xFF, # 13 B: t_b1024 (+11)
            0x32, 0x10, 0x3C, 0x00, 0x45, 0x12, 0x4A, 0x7E, 0xFF,                # 9 B: t_brem (+24)
        ] + ([0, 1, 7, 0x12, 10, 1, 17, 0x13, 22, 0x81, 0xFF] if overdrive_11 else [])))
    else:
        assert overdrive_11 and sites is not None
        for tag, is_r1, l_h in (("bigM", is_r1_m, "l_hm"), ("bigR", is_r1_r, "l_hr")):
            a.label(tag)
            if is_r1:
                a.ldr_lit(2, l_h)
            else:
                a.emit16(0x4601)
                a.ldr_lit(2, l_h)
            if tag == "bigM":
                a.b("big_chk")
        a.label("big_chk")
        a.emit16(0x2900)
        a.bcc(1, "b_oem")
        a.ldr_lit(0, "l_od")
        a.emit16(0x7800, 0x2801)
        a.bcc(0, "b_11")
        a.label("b_oem")
        a.emit16(0x2050, 0x1A40, 0x4770)
        a.label("b_11")
        a.emit16(0x4627, 0x9200, 0x9E03)
        a.adr(0, "t_b11")
        a.emit16(0x2100)
        a.bl(step_dp24)
        a.emit16(0x463C, 0x9B00, 0x4718)
        _emit_lut_helpers(a, sites, 0x50, lut_addr, "l_od", emit_od_lit=True)
        a.pad4_zero()
        a.label("l_hm")
        a.u32(hret_m | 1)
        a.label("l_hr")
        a.u32(hret_r | 1)
        a.label("t_b11")
        a.bytes_data(bytes([0, 1, 7, 0x12, 10, 1, 17, 0x13, 22, 0x81, 0xFF, 0x00]))
    return a.finish(), a.labels


def _append_od_lut_patches(
    patches: list[tuple[int, bytes, bytes, str]],
    rom: bytes,
    sites: dict,
    lut_lbls: dict[str, int],
) -> None:
    """将 twin manual LUT 双函数与 FLASH_TRIG 内联查表站点重定向至独立 1.1/1 lut_hook。"""
    is_v1c = sites["is_dual"]
    for idx, (kind_t, addr, size) in enumerate(sites["twin_hooks"]):
        if kind_t == "v1c":
            new_b = struct.pack("<H", 0xB500) + _t_bl(addr + 2, lut_lbls["v1c_lut"]) + struct.pack("<HH", 0xBD00, 0x46C0)
        else:
            new_b = struct.pack("<H", 0xB500) + _t_bl(addr + 2, lut_lbls["lut_r0"]) + struct.pack("<H", 0xBD00)
        assert len(new_b) == size
        patches.append((
            addr,
            rom[_off(addr) : _off(addr) + size],
            new_b,
            f"手动 LUT 函数#{idx} 1.1/1 独立钩子 @0x{addr:08X} -> 0x{lut_lbls['v1c_lut' if is_v1c else 'lut_r0']:08X}",
        ))

    trig = sites["trig_info"]
    tk = trig["kind"]
    if tk == "canon":
        ta = trig["addr"]
        patches.append((
            ta,
            rom[_off(ta) : _off(ta) + 4],
            _t_bl(ta, lut_lbls["ctrig"]),
            f"Canon FLASH_TRIG 1.1/1 钩子 @0x{ta:08X} -> 0x{lut_lbls['ctrig']:08X}",
        ))
    elif tk == "nikon":
        ta = trig["addr"]
        patches.append((
            ta,
            rom[_off(ta) : _off(ta) + 4],
            _t_bl(ta, lut_lbls["lut_r1"]),
            f"Nikon FLASH_TRIG 1.1/1 钩子 @0x{ta:08X} -> 0x{lut_lbls['lut_r1']:08X}",
        ))
    else:
        ma, mreg = trig["m_addr"], trig["m_reg"]
        if trig["m_kind"] == "m6_v1p":
            new_m = struct.pack("<H", 0x7039) + _t_bl(ma + 2, lut_lbls[f"lut_{mreg}"])
        else:
            new_m = _t_bl(ma, lut_lbls[f"lut_{mreg}"])
        patches.append((
            ma,
            rom[_off(ma) : _off(ma) + len(new_m)],
            new_m,
            f"FLASH_TRIG M 1.1/1 钩子 @0x{ma:08X} -> 0x{lut_lbls[f'lut_{mreg}']:08X}",
        ))
        ra, rreg = trig["rpt_addr"], trig["rpt_reg"]
        new_r = _t_bl(ra, lut_lbls[f"lut_{rreg}"]) + struct.pack("<H", 0x46C0)
        patches.append((
            ra,
            rom[_off(ra) : _off(ra) + 6],
            new_r,
            f"FLASH_TRIG RPT 1.1/1 钩子 @0x{ra:08X} -> 0x{lut_lbls[f'lut_{rreg}']:08X}",
        ))


# ---------------------------------------------------------------------------
# 全量补丁构造与写入（零重叠校验）
# ---------------------------------------------------------------------------
def build_all_patches(
    spec: dict,
    orig_rom: bytes,
    key: int,
    ui_redesign: bool,
    unlock_1024: bool,
    overdrive_11: bool,
    anti_replay: bool = True,
    native_ttl: bool = True,
) -> tuple[list[tuple[int, bytes, bytes, str]], dict, dict]:
    """构造全部原位补丁列表 (addr, orig_bytes, new_bytes, desc) 并返回 (patches, dm_sites, ext_sites)。"""
    dm = _discover_dotmatrix_sites(orig_rom)
    ext = _discover_extended_sites(orig_rom, spec, dm)
    ar = _discover_antireplay_sites(orig_rom, spec, dm, ext) if anti_replay else None
    patches: list[tuple[int, bytes, bytes, str]] = []
    max_idx = 0x64 if unlock_1024 else 0x50
    key_flag_addr = ext["key_flag_addr"]

    # 先构造 C.Fn 顶栏 (提前拿到 draw_str_r / tbl_ext_off 地址)
    hdr_blob, hdr_lbl = _build_cfn_hdr_code(ext["hdr_start"], ext["hdr_end"], spec["draw_glyph16"], ext["orig_cnt"])

    # 若开启三层抗重放，按依赖顺序构造 init_cave -> p1_cave -> p0/lcd_p3 -> p2_cave -> setch
    ar_sync_phy = None
    ar_boot_zero = None
    atk_badge_addr = None
    lcd_p3_blob = None
    if anti_replay and ar is not None:
        init_blob, init_lbl = _build_init_ar_cave(spec, ext, ar, key)
        p1_blob, p1_lbl = _build_p1_ar_cave(spec, ext, ar, hdr_lbl, init_lbl)
        p0_blob, p0_lbl = _build_cfn_p0_code(
            spec, ext, hdr_lbl["draw_str_r"], dm=dm, anti_replay=True, ar=ar, p1_lbl=p1_lbl,
        )
        if ext["is_canon"]:
            atk_badge_addr = p0_lbl["ar_atk_badge"]
        else:
            at = _ThumbAsm(ar["lcd_p3"])
            _emit_atk_badge(at, dm["fb_page2"])
            lcd_p3_blob = at.finish()
            assert len(lcd_p3_blob) <= ar["lcd_hl"] - ar["lcd_p3"], (spec["id"], "lcd_p3", len(lcd_p3_blob), ar["lcd_hl"] - ar["lcd_p3"])
            atk_badge_addr = at.labels["ar_atk_badge"]
        p2_blob, p2_lbl = _build_p2_ar_cave(spec, dm, ext, ar, hdr_lbl, atk_badge_addr, p1_lbl)
        setch_blob, setch_lbl = _build_setch_ar_code(ar, init_lbl)
        ar_sync_phy = p2_lbl["ar_sync_phy"]
        ar_boot_zero = setch_lbl["ar_boot_zero"]
        ar_rfifo_addr = p2_lbl["ar_rfifo_hook"] if ext["is_canon"] else p0_lbl["ar_rfifo_hook"]
    else:
        p0_blob, p0_lbl = _build_cfn_p0_code(spec, ext, hdr_lbl["draw_str_r"], dm=dm, anti_replay=False)

    # 1) SYNC_FN 56 B 整段改写
    sync_fn = spec["sync_fn"]
    orig_func = bytes.fromhex(spec["orig_func"])
    sync_blob = build_sync_function(spec, key, ar_sync_phy=ar_sync_phy)
    patches.append((
        sync_fn,
        orig_func,
        sync_blob,
        f"整段改写同步字函数 0x{sync_fn:08X} (56 B): 独立 C.Fn KEY(0x{key_flag_addr:08X}) 0=OFF/1=ON{'/2=ON+AR抗重放' if anti_replay else ''} -> KEY(0x{key:04X})^ID",
    ))

    # 2) 即时生效门（2B x 2）
    for addr, orig_hex, new_hex, desc in spec["instant_patches"]:
        patches.append((addr, bytes.fromhex(orig_hex), bytes.fromhex(new_hex), desc))

    # 3) C.Fn 项数扩容 N -> N+3 (KEY / NO-OPT / SHOOT) & 上电校验 12 -> 15 & KEY 三态上限 1 -> 2
    patches.extend(shoot_speedlite.build(orig_rom, spec, ext, hdr_lbl))
    new_max_item = ext["opt_idx"] + 1
    patches.append((
        ext["dec_wrap"],
        bytes([ext["orig_cnt"] - 1]),
        bytes([new_max_item]),
        f"C.Fn dec_fn 回绕上限 0x{ext['dec_wrap']:08X}: {ext['orig_cnt'] - 1} -> {new_max_item} (新增 KEY / NO-OPT / SHOOT)",
    ))
    patches.append((
        ext["inc_wrap"],
        bytes([ext["orig_cnt"] - 1]),
        bytes([new_max_item]),
        f"C.Fn inc_fn 回绕上限 0x{ext['inc_wrap']:08X}: {ext['orig_cnt'] - 1} -> {new_max_item} (新增 KEY / NO-OPT / SHOOT)",
    ))
    patches.append((
        ext["boot_cnt"],
        b"\x0c",
        b"\x0f",
        f"C.Fn 上电校验上限 0x{ext['boot_cnt']:08X}: 12 -> 15 (KEY / NO-OPT / SHOOT)",
    ))
    if anti_replay:
        key_max_addr = spec["cfn_max_table_addr"] + ext["key_idx"]
        patches.append((
            key_max_addr,
            b"\x01",
            b"\x02",
            f"C.Fn KEY 选项上限 @0x{key_max_addr:08X}: 1 -> 2 (0=OFF / 1=ON / 2=ON+AR 抗重放)",
        ))

    # 4) 向量保留槽 boot_tramp (常驻清零保留 SRAM) & vcomp_pre
    vec_blob = _build_vec_tramp_and_vcomp(dm["main_fn"], ar_boot_zero=ar_boot_zero)
    patches.append((
        _BOOT_TRAMP_ADDR,
        orig_rom[_off(_BOOT_TRAMP_ADDR) : _off(_BOOT_TRAMP_ADDR) + len(vec_blob)],
        vec_blob,
        f"向量保留槽 @0x{_BOOT_TRAMP_ADDR:08X} 注入开机保留 SRAM 清零跳板与 vcomp_pre (28 B)",
    ))
    patches.append((
        _VEC12_ADDR,
        orig_rom[_off(_VEC12_ADDR) : _off(_VEC12_ADDR) + 4],
        struct.pack("<I", dm["main_fn"]),
        f"保留向量槽 @0x{_VEC12_ADDR:08X} 备份原版 main 入口 0x{dm['main_fn']:08X}",
    ))
    patches.append((
        _MAIN_PTR_ADDR,
        struct.pack("<I", dm["main_fn"]),
        struct.pack("<I", _BOOT_TRAMP_ADDR | 1),
        f"启动入口指针 @0x{_MAIN_PTR_ADDR:08X} -> boot_tramp(0x{_BOOT_TRAMP_ADDR | 1:08X})",
    ))
    if overdrive_11:
        vc_chk = dm["vcomp_check"]
        patches.append((
            vc_chk,
            orig_rom[_off(vc_chk) : _off(vc_chk) + 4],
            _t_bl(vc_chk, _BOOT_TRAMP_ADDR + 10),
            f"低压补偿 @0x{vc_chk:08X} BL vcomp_pre (1/1 维持 5500us, 1.1/1 安全上限 {dm['overdrive_us']}us)",
        ))

    # 5) cfn_draw 顶栏 (Ver 9.1.2 + C.Fn + sb_clamp + draw_str_r + tbl_ext) & Page 0 压缩 & p0_cave
    patches.append((
        ext["hdr_start"],
        orig_rom[_off(ext["hdr_start"]) : _off(ext["hdr_start"]) + len(hdr_blob)],
        hdr_blob,
        f"cfn_draw 顶栏 @0x{ext['hdr_start']:08X} ({len(hdr_blob)}/{ext['hdr_end'] - ext['hdr_start']} B): Ver 9.1.2 + C.Fn + sb_clamp + 字表",
    ))
    patches.append((
        ext["sb_loop"],
        orig_rom[_off(ext["sb_loop"]) : _off(ext["sb_loop"]) + 4],
        _t_bl(ext["sb_loop"], hdr_lbl["sb_clamp"]),
        f"cfn_draw 滚动条防越界 @0x{ext['sb_loop']:08X} -> sb_clamp(0x{hdr_lbl['sb_clamp']:08X})",
    ))

    patches.append((
        ext["p0_s"],
        orig_rom[_off(ext["p0_s"]) : _off(ext["p0_s"]) + len(p0_blob)],
        p0_blob,
        f"cfn_draw Page 0 表驱动压缩 @0x{ext['p0_s']:08X} ({len(p0_blob)}/{ext['p1_tramp'] - ext['p0_s']} B, 像素 100% 等价{' + [ATK]告警' if anti_replay else ''})",
    ))

    p0c_blob, p0c_lbl = _build_p0_cave_code(spec, dm, ext, hdr_lbl, max_idx, overdrive_11, anti_replay=anti_replay)
    patches.append((
        ext["p0_cave"],
        orig_rom[_off(ext["p0_cave"]) : _off(ext["p0_cave"]) + len(p0c_blob)],
        p0c_blob,
        f"cfn_draw p0_cave @0x{ext['p0_cave']:08X} ({len(p0c_blob)}/{ext['p0_cave_sz']} B): KEY/NO-OPT 绘制 + 16 分组 + S1/S2 屏蔽 + RF/TX",
    ))
    patches.append((
        ext["hl_addr"],
        orig_rom[_off(ext["hl_addr"]) : _off(ext["hl_addr"]) + 4],
        _t_bl(ext["hl_addr"], p0c_lbl["draw_cfn_ext"]),
        f"cfn_draw 新增项渲染钩子 @0x{ext['hl_addr']:08X} -> draw_cfn_ext(0x{p0c_lbl['draw_cfn_ext']:08X})",
    ))

    # 5b) 三层抗重放补丁块（CC2500 init/setch/rfifo/wfifo/write_reg/0x1A/TX延时 + P1/P2 代码洞）
    if anti_replay and ar is not None:
        patches.append((
            ar["init_s"],
            orig_rom[_off(ar["init_s"]) : _off(ar["init_s"]) + len(init_blob)],
            init_blob,
            f"cc2500_init 抗重放内核 @0x{ar['init_s']:08X} ({len(init_blob)}/376 B): 47 Reg表 + SPECK-64/128(88B) + 频偏 + k128",
        ))
        patches.append((
            ar["ch_s"],
            orig_rom[_off(ar["ch_s"]) : _off(ar["ch_s"]) + len(p1_blob)],
            p1_blob,
            f"C.Fn P1 抗重放核 @0x{ar['ch_s']:08X} ({len(p1_blob)}/{ar['p2_s'] - ar['ch_s']} B): CH/ID/BEEP + unpack/pack + sync_phy",
        ))
        patches.append((
            ar["p2_s"],
            orig_rom[_off(ar["p2_s"]) : _off(ar["p2_s"]) + len(p2_blob)],
            p2_blob,
            f"C.Fn P2 抗重放钩子 @0x{ar['p2_s']:08X} ({len(p2_blob)}/{ar['p2_pool'] - ar['p2_s']} B): LIGHT/LCD + sync_phy/rfifo/wfifo/0x1A",
        ))
        patches.append((
            ar["setch"],
            orig_rom[_off(ar["setch"]) : _off(ar["setch"]) + len(setch_blob)],
            setch_blob,
            f"cc2500_set_channel 密钥频偏 + boot_zero @0x{ar['setch']:08X} ({len(setch_blob)}/60 B)",
        ))
        rf_stub = struct.pack("<H", 0xB510) + _t_bl(ar["rfifo"] + 2, ar_rfifo_addr) + struct.pack("<H", 0xBD10)
        patches.append((
            ar["rfifo"],
            orig_rom[_off(ar["rfifo"]) : _off(ar["rfifo"]) + 8],
            rf_stub,
            f"cc2500_read_fifo 抗重放 12B 验签入口 @0x{ar['rfifo']:08X}",
        ))
        wf_stub = struct.pack("<H", 0xB510) + _t_bl(ar["wfifo"] + 2, p2_lbl["ar_wfifo_hook"]) + struct.pack("<H", 0xBD10)
        patches.append((
            ar["wfifo"],
            orig_rom[_off(ar["wfifo"]) : _off(ar["wfifo"]) + 8],
            wf_stub,
            f"cc2500_write_fifo 抗重放 12B 加密入口 @0x{ar['wfifo']:08X}",
        ))
        patches.append((
            spec["write_reg"] + 2,
            orig_rom[_off(spec["write_reg"] + 2) : _off(spec["write_reg"] + 6)],
            _t_bl(spec["write_reg"] + 2, init_lbl["ar_wreg_guard"]),
            f"cc2500_write_reg PKTLEN=12/WHITE_DATA=1 强保护 @0x{spec['write_reg'] + 2:08X}",
        ))
        patches.append((
            ar["chk1a_site"],
            orig_rom[_off(ar["chk1a_site"]) : _off(ar["chk1a_site"]) + 4],
            _t_bl(ar["chk1a_site"], p1_lbl["ar_chk_1a"]),
            f"封堵 0x1A 1B 盲闪旁路 @0x{ar['chk1a_site']:08X} -> ar_chk_1a",
        ))
        if lcd_p3_blob is not None:
            patches.append((
                ar["lcd_p3"],
                orig_rom[_off(ar["lcd_p3"]) : _off(ar["lcd_p3"]) + len(lcd_p3_blob)],
                lcd_p3_blob,
                f"C.Fn P2 尾部托管顶栏 [ATK] 告警徽章 @0x{ar['lcd_p3']:08X} ({len(lcd_p3_blob)}/{ar['lcd_hl'] - ar['lcd_p3']} B)",
            ))
        patches.append((
            ar["tx4b_site"],
            b"\x4b",
            b"\x78",
            f"主控 TX 延时 @0x{ar['tx4b_site']:08X} 0x4B(600us) -> 0x78(960us, 完整容纳 12B 640us 空口帧)",
        ))

    # 6) 16 分组 + 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 统一接收钩子 + 机顶原版 TTL 修复与 Master 0xE0..0xE5 双兼容发射
    if native_ttl:
        nttl_patches, _nttl_info = speedlite_nttl.build_native_ttl_patches(orig_rom, spec, dm, ext)
        patches.extend(nttl_patches)
    else:
        nttl_b1, nttl_b2 = _build_nttl_caves(ext)
        for caller in ext["nttl_callers"]:
            patches.append((
                caller,
                orig_rom[_off(caller) : _off(caller) + 4],
                _t_bl(caller, ext["nttl_keep"]),
                f"48B delay_us 去重重定向 0x{caller:08X} -> 0x{ext['nttl_keep']:08X}",
            ))
        patches.append((
            ext["nttl_c1"],
            _DELAY_US_PAT48[: len(nttl_b1)],
            nttl_b1,
            f"Native TTL 2.4G RF v1 洞 #1 @0x{ext['nttl_c1']:08X} ({len(nttl_b1)}/48 B): 16分组匹配 + 0xE0..0xE5 判定",
        ))
        patches.append((
            ext["nttl_c2"],
            _DELAY_US_PAT48[: len(nttl_b2)],
            nttl_b2,
            f"Native TTL 2.4G RF v1 洞 #2 @0x{ext['nttl_c2']:08X} ({len(nttl_b2)}/48 B): 0xE0..0xE5 状态/brand=1/0xB9直通",
        ))
        patches.append((
            ext["rx_a9"] + 2,
            orig_rom[_off(ext["rx_a9"] + 2) : _off(ext["rx_a9"] + 14)],
            _t_bl(ext["rx_a9"] + 2, ext["nttl_c1"]) + b"\x00\xbf" * 3 + b"\x00\x2b",
            f"2.4G RX 0xA9 16分组 + 多品牌原版 TTL (0xE0..0xE5) 统一挂钩 @0x{ext['rx_a9'] + 2:08X}",
        ))
    patches.append((
        ext["draw_gr_bl"],
        orig_rom[_off(ext["draw_gr_bl"]) : _off(ext["draw_gr_bl"]) + 4],
        _t_bl(ext["draw_gr_bl"], p0c_lbl["draw_gr_hook"]),
        f"从机分组大框渲染 @0x{ext['draw_gr_bl']:08X} -> draw_gr_hook (A..F + 0..9)",
    ))
    gr_btn_code = struct.pack("<H", 0x2001) + _t_bl(ext["gr_btn"] + 2, p0c_lbl["gr16_step"]) + _t_b16(ext["gr_btn"] + 6, ext["gr_btn"] + 16)
    patches.append((
        ext["gr_btn"],
        orig_rom[_off(ext["gr_btn"]) : _off(ext["gr_btn"]) + len(gr_btn_code)],
        gr_btn_code,
        f"GR 按键 16 分组递增 @0x{ext['gr_btn']:08X} -> gr16_step(+1)",
    ))
    dgd = ext["dial_gr_dec"]
    dgd_code = struct.pack("<H", 0x200F) + _t_bl(dgd + 2, p0c_lbl["gr16_step"]) + _t_b16(dgd + 6, ext["dial_gr_dec_exit"])
    patches.append((
        dgd,
        orig_rom[_off(dgd) : _off(dgd) + len(dgd_code)],
        dgd_code,
        f"拨轮 16 分组递减 @0x{dgd:08X} -> gr16_step(-1)",
    ))
    dgi = ext["dial_gr_inc"]
    dgi_code = struct.pack("<H", 0x2001) + _t_bl(dgi + 2, p0c_lbl["gr16_step"]) + _t_b16(dgi + 6, ext["dial_gr_inc_exit"])
    patches.append((
        dgi,
        orig_rom[_off(dgi) : _off(dgi) + len(dgi_code)],
        dgi_code,
        f"拨轮 16 分组递增 @0x{dgi:08X} -> gr16_step(+1)",
    ))
    if ext["fs0f_kind"] == "v1":
        patches.append((
            ext["fs0f_hook_site"],
            orig_rom[_off(ext["fs0f_hook_site"]) : _off(ext["fs0f_hook_site"]) + 4],
            _t_bl(ext["fs0f_hook_site"], p0c_lbl["fs0f_hook"]),
            f"Flash Save +0x0F 保存 16 分组 @0x{ext['fs0f_hook_site']:08X}",
        ))
    else:
        fs_wrap = p0c_lbl["fs0f_pro_wrap"] if ext["p0_cave_sz"] >= 398 else p0_lbl["fs0f_pro_wrap"]
        for fc in ext["fs_callers"]:
            patches.append((
                fc,
                orig_rom[_off(fc) : _off(fc) + 4],
                _t_bl(fc, fs_wrap),
                f"Flash Save +0x0F 叶函数安全包装调用点 @0x{fc:08X} -> 0x{fs_wrap:08X}",
            ))
    patches.append((
        ext["fl_caller"],
        orig_rom[_off(ext["fl_caller"]) : _off(ext["fl_caller"]) + 4],
        _t_bl(ext["fl_caller"], p0c_lbl["fl0f_hook"]),
        f"Flash Load +0x0F 叶函数安全包装调用点 @0x{ext['fl_caller']:08X} -> 0x{p0c_lbl['fl0f_hook']:08X}",
    ))

    # 7) NO-OPT 光控 S1/S2 屏蔽三处钩子
    patches.append((
        ext["s12_btn"] + 4,
        orig_rom[_off(ext["s12_btn"] + 4) : _off(ext["s12_btn"] + 8)],
        _t_bl(ext["s12_btn"] + 4, p0c_lbl["s12_inc_hook"]),
        f"S1/S2 光控按键 NO-OPT 屏蔽钩子 @0x{ext['s12_btn'] + 4:08X}",
    ))
    patches.append((
        ext["s12_disp"],
        orig_rom[_off(ext["s12_disp"]) : _off(ext["s12_disp"]) + 4],
        _t_bl(ext["s12_disp"], p0c_lbl["s12_disp_hook"]),
        f"S1/S2 光控显示 NO-OPT 屏蔽钩子 @0x{ext['s12_disp']:08X}",
    ))
    patches.append((
        ext["s12_fire"],
        orig_rom[_off(ext["s12_fire"]) : _off(ext["s12_fire"]) + 4],
        _t_bl(ext["s12_fire"], p0c_lbl["s12_fire_hook"]),
        f"S1/S2 光控触发 NO-OPT 屏蔽钩子 @0x{ext['s12_fire']:08X}",
    ))

    # 8) rpt_step + fdef_hook + clr_sync_hook + (可选 tx_a9_hook)
    rpt_blob, rpt_lbl = _build_rpt_and_tail_code(spec, ext, max_idx, overdrive_11)
    patches.append((
        ext["rpt_step"],
        orig_rom[_off(ext["rpt_step"]) : _off(ext["rpt_step"]) + len(rpt_blob)],
        rpt_blob,
        f"rpt_step 原位重构 ({len(rpt_blob)}/{ext['rpt_sz']} B): RPT 1/4..{'1/1024' if unlock_1024 else '1/256'} + fdef/CLEAR/TX 钩子",
    ))
    patches.append((
        ext["fdef_addr"],
        orig_rom[_off(ext["fdef_addr"]) : _off(ext["fdef_addr"]) + 4],
        _t_bl(ext["fdef_addr"], rpt_lbl["fdef_hook"]),
        f"出厂默认 fdef 复位 KEY/NO-OPT/GR16 @0x{ext['fdef_addr']:08X}",
    ))
    patches.append((
        ext["clr_sync"],
        orig_rom[_off(ext["clr_sync"]) : _off(ext["clr_sync"]) + 4],
        _t_bl(ext["clr_sync"], rpt_lbl["clr_sync_hook"]),
        f"双键 CLEAR 复位 KEY/NO-OPT/GR16 并刷新 SYNC @0x{ext['clr_sync']:08X}",
    ))

    # 9) Master TX 0xFE 钩子 & step_all 更新
    if overdrive_11:
        patches.append((
            ext["rf_tx_a9"] + 0x10,
            orig_rom[_off(ext["rf_tx_a9"] + 0x10) : _off(ext["rf_tx_a9"] + 0x14)],
            _t_bl(ext["rf_tx_a9"] + 0x10, rpt_lbl["tx_a9_hook"]),
            f"Master TX 0xA9 发送 1.1/1(0xFE) 钩子 @0x{ext['rf_tx_a9'] + 0x10:08X}",
        ))
        patches.append((
            ext["tx_diff_cmp_site"],
            orig_rom[_off(ext["tx_diff_cmp_site"]) : _off(ext["tx_diff_cmp_site"]) + 4],
            _t_bl(ext["tx_diff_cmp_site"], p0c_lbl["tx_diff_cmp"]),
            f"Master TX diff-sync 比较 0xFE 钩子 @0x{ext['tx_diff_cmp_site']:08X}",
        ))
        patches.append((
            ext["tx_diff_st_site"],
            orig_rom[_off(ext["tx_diff_st_site"]) : _off(ext["tx_diff_st_site"]) + 4],
            _t_bl(ext["tx_diff_st_site"], p0c_lbl["tx_diff_st"]),
            f"Master TX diff-sync 缓存回写 0xFE 钩子 @0x{ext['tx_diff_st_site']:08X}",
        ))
        sa_blob = _build_step_all_code(ext, dm["step_start"], max_idx)
        patches.append((
            ext["step_all"],
            orig_rom[_off(ext["step_all"]) : _off(ext["step_all"]) + len(sa_blob)],
            sa_blob,
            f"step_all ALL 组联调重构 @0x{ext['step_all']:08X} ({len(sa_blob)} B): 1/{1024 if unlock_1024 else 256}..1.1/1",
        ))
    elif unlock_1024:
        patches.append((
            ext["sa_cmp50"],
            b"\x50",
            b"\x64",
            f"step_all ALL 组下限 @0x{ext['sa_cmp50']:08X} 0x50 -> 0x64 (1/1024)",
        ))

    # 10) 点阵 UI 增强 + [ATK] 顶栏告警 + 1/1024 + 1.1/1 主屏/分组渲染与 LUT 钩子
    if not ui_redesign and anti_replay:
        hook_site = dm["ui_hook_site"]
        atk_batt_addr = p0_lbl["ar_atk_batt_hook"] if ext["is_canon"] else p2_lbl["ar_atk_batt_hook"]
        patches.append((
            hook_site,
            orig_rom[_off(hook_site) : _off(hook_site) + 4],
            _t_bl(hook_site, atk_batt_addr),
            f"主屏渲染尾块 @0x{hook_site:08X} BL draw_batt -> BL ar_atk_batt_hook (仅 ATK 告警时显示 [ATK])",
        ))
    if not ui_redesign and not unlock_1024 and not overdrive_11:
        return patches, dm, ext

    caves = dm["canon_caves"]
    if len(caves) >= 2:
        ui_cave, ui_cave_sz = caves[0]
        big_cave, big_cave_sz = caves[1]
        non_canon = False
    else:
        ui_cave, ui_cave_sz = dm["t81"], 162
        big_cave, big_cave_sz = dm["t81b"], 162
        non_canon = True

    lut_addr = dm["t101"] if unlock_1024 else (
        dm["t101"] + 40 if (non_canon and ui_redesign) else dm["t81"]
    )
    if non_canon and ui_redesign and not unlock_1024:
        t101_sub = struct.pack("<I", dm["t101"] + 40)
        for la in dm["r81"]:
            patches.append((la, orig_rom[_off(la) : _off(la) + 4], t101_sub, f"字面量 @0x{la:08X} 复用 T101+40 释放 T81"))

    if ui_redesign or (unlock_1024 and overdrive_11):
        au = _ThumbAsm(ui_cave)
        if ui_redesign:
            au.buf += _build_ui_hook_code(
                ui_cave, dm["draw_batt_orig"], key_flag_addr, dm["fb_page2"],
                atk_badge_addr=atk_badge_addr,
            )
            hook_site = dm["ui_hook_site"]
            patches.append((
                hook_site,
                orig_rom[_off(hook_site) : _off(hook_site) + 4],
                _t_bl(hook_site, ui_cave),
                f"主屏渲染尾块 @0x{hook_site:08X} BL draw_batt -> BL ui_hook(0x{ui_cave:08X})",
            ))
        if unlock_1024 and overdrive_11:
            _emit_lut_helpers(au, dm, max_idx, lut_addr, "u_od", emit_od_lit=True)
            ui_code = au.finish()
            ui_lbl = au.labels
            assert len(ui_code) <= ui_cave_sz, (spec["id"], len(ui_code), ui_cave_sz)
            patches.append((
                ui_cave,
                orig_rom[_off(ui_cave) : _off(ui_cave) + len(ui_code)],
                ui_code,
                f"ui_cave @0x{ui_cave:08X} ({len(ui_code)}/{ui_cave_sz} B): UI + 1.1/1 LUT 钩子",
            ))
            _append_od_lut_patches(patches, orig_rom, dm, ui_lbl)
        else:
            ui_code = au.finish()
            assert len(ui_code) <= ui_cave_sz, (spec["id"], len(ui_code), ui_cave_sz)
            patches.append((
                ui_cave,
                orig_rom[_off(ui_cave) : _off(ui_cave) + len(ui_code)],
                ui_code,
                f"注入主屏 UI 增强钩子 @0x{ui_cave:08X} ({len(ui_code)} B): KEY=ON 顶栏分隔线 + [KEY] 徽章",
            ))

    (bm_a, bm_r1, bm_hr, bm_f24), (br_a, br_r1, br_hr, _br_f24) = dm["big_sites"]
    if unlock_1024 or overdrive_11:
        ss_code, ss_lbl = _build_step_and_sml_code(
            dm["step_start"], dm["font16y"],
            unlock_1024=unlock_1024, overdrive_11=overdrive_11, font24=bm_f24,
        )
        assert len(ss_code) <= dm["step_size"], (len(ss_code), dm["step_size"])
        patches.append((
            dm["step_start"],
            orig_rom[_off(dm["step_start"]) : _off(dm["step_start"]) + len(ss_code)],
            ss_code,
            f"原位重构功率步进/小字体引擎 @0x{dm['step_start']:08X} ({len(ss_code)}/{dm['step_size']} B)",
        ))

        if not unlock_1024 and non_canon:
            t101b_sub = struct.pack("<I", dm["t101b"] + 40)
            for la in dm["r81b"]:
                patches.append((la, orig_rom[_off(la) : _off(la) + 4], t101b_sub, f"字面量 @0x{la:08X} 复用 T101b+40 释放 T81b"))

        bg_code, bg_lbl = _build_big_engine_code(
            big_cave, bm_r1, br_r1, bm_hr, br_hr, bm_f24, ss_lbl["dp"],
            unlock_1024=unlock_1024, overdrive_11=overdrive_11,
            step_dp24=ss_lbl.get("step_dp24", 0), sites=dm, lut_addr=lut_addr,
        )
        assert len(bg_code) <= big_cave_sz, (spec["id"], len(bg_code), big_cave_sz)
        patches.append((
            big_cave,
            orig_rom[_off(big_cave) : _off(big_cave) + len(bg_code)],
            bg_code,
            f"注入主屏大号功率扩展渲染 @0x{big_cave:08X} ({len(bg_code)}/{big_cave_sz} B)",
        ))
        for addr, tgt_name, desc in (
            (bm_a, "bigM", "M/Master 大号功率显示钩子"),
            (br_a, "bigR", "RPT/Slave 大号功率显示钩子"),
            (dm["sml_site"] + 2, "sml", "分组小号功率显示钩子"),
        ):
            tgt_addr = ss_lbl["sml"] if tgt_name == "sml" else bg_lbl[tgt_name]
            patches.append((
                addr,
                orig_rom[_off(addr) : _off(addr) + 4],
                _t_bl(addr, tgt_addr),
                f"{desc} @0x{addr:08X} -> 0x{tgt_addr:08X}",
            ))

        if not unlock_1024 and overdrive_11:
            _append_od_lut_patches(patches, orig_rom, dm, bg_lbl)

        rf0, rf1 = dm["rf_sites"]
        if overdrive_11:
            rf_hook_addr = p0c_lbl["rf_hook"]
            patches.append((
                rf0,
                orig_rom[_off(rf0) : _off(rf0) + 6],
                _t_bl(rf0, rf_hook_addr) + _t_b16(rf0 + 4, dm["rf0_exit"]),
                f"RF 0xA9 主通道 @0x{rf0:08X} -> rf_hook(0x{rf_hook_addr:08X}, 支持 0xFE=1.1/1)",
            ))
            # rf1 (cmd=0xBD RPT/副通道) 无 1.1/1 档位，绝不能调用 rf_hook 清零 OD11！仅放宽 0x50->0x64 上限
            if unlock_1024 and orig_rom[_off(rf1)] == 0x50 and orig_rom[_off(rf1) + 10] == 0x50:
                patches.append((rf1, b"\x50", b"\x64", f"RF 0xA9 副通道上限 @0x{rf1:08X} 0x50 -> 0x64 (不触碰 OD11)"))
                patches.append((rf1 + 10, b"\x50", b"\x64", f"RF 0xA9 副通道夹紧 @0x{rf1 + 10:08X} 0x50 -> 0x64 (不触碰 OD11)"))

    if unlock_1024:
        patches.extend(hss_speedlite.dotmatrix(orig_rom, BASE, dm))
        t101_le = struct.pack("<I", dm["t101"])
        for la in dm["r81"]:
            patches.append((la, orig_rom[_off(la) : _off(la) + 4], t101_le, f"主脉宽表字面量 @0x{la:08X} T81 -> T101"))
        t101b_le = struct.pack("<I", dm["t101b"])
        for la in dm["r81b"]:
            patches.append((la, orig_rom[_off(la) : _off(la) + 4], t101b_le, f"次级脉宽表字面量 @0x{la:08X} T81b -> T101b"))
        for a50 in dm["m50_sites"]:
            assert orig_rom[_off(a50)] == 0x50
            patches.append((a50, b"\x50", b"\x64", f"脉宽查表下限 @0x{a50:08X} 0x50 -> 0x64 (1/1024)"))
        for aa2 in dm["ma2_sites"]:
            assert orig_rom[_off(aa2)] == 0xA2
            patches.append((aa2, b"\xa2", b"\xca", f"V1C 脉宽表步长 @0x{aa2:08X} 0xA2 -> 0xCA"))
        for a50 in dm["fl_m50"]:
            assert orig_rom[_off(a50)] == 0x50
            patches.append((a50, b"\x50", b"\x64", f"Flash 功率边界 @0x{a50:08X} 0x50 -> 0x64"))
        fl_cmp = dm["fl0"] + 2
        assert orig_rom[_off(fl_cmp)] == 0x3D
        patches.append((fl_cmp, b"\x3d", b"\x51", f"Flash 副通道边界 @0x{fl_cmp:08X} 0x3D -> 0x51"))
        if not overdrive_11:
            for rfa in dm["rf_sites"]:
                assert orig_rom[_off(rfa)] == 0x50 and orig_rom[_off(rfa + 10)] == 0x50
                patches.append((rfa, b"\x50", b"\x64", f"RF 0xA9 比较上限 @0x{rfa:08X} 0x50 -> 0x64"))
                patches.append((rfa + 10, b"\x50", b"\x64", f"RF 0xA9 夹紧上限 @0x{rfa + 10:08X} 0x50 -> 0x64"))
        cam_a = dm["cam_site"]
        assert orig_rom[_off(cam_a)] == 0x50 and orig_rom[_off(cam_a + 4)] == 0x50
        patches.append((cam_a, b"\x50", b"\x64", f"热靴相机同步比较上限 @0x{cam_a:08X} 0x50 -> 0x64"))
        patches.append((cam_a + 4, b"\x50", b"\x64", f"热靴相机同步夹紧上限 @0x{cam_a + 4:08X} 0x50 -> 0x64"))
        for c46, m46 in dm.get("tx_hss46_sites", ()):
            assert orig_rom[_off(c46)] == 0x46 and orig_rom[_off(m46)] == 0x46
            patches.append((c46, b"\x46", b"\x64", f"Master TX HSS 比较上限 @0x{c46:08X} 0x46(1/128) -> 0x64(1/1024)"))
            patches.append((m46, b"\x46", b"\x64", f"Master TX HSS 夹紧上限 @0x{m46:08X} 0x46(1/128) -> 0x64(1/1024)"))

    return patches, dm, ext


def apply_spec(
    spec: dict,
    device_info: dict,
    data: bytes,
    key: int,
    options: dict | None = None,
) -> tuple[bytes, list[dict]]:
    """原位打补丁，严格校验原版字节、镜像指纹与零重叠，返回 (patched_bytes, patch_log)。"""
    key = common.validate_key(key)
    if options:
        options = {k: v for k, v in options.items() if k not in ("rename_label", "menu_key_label")}
    norm_opts = common.normalize_options(device_info, options)

    expected_size = spec["image_size"]
    if len(data) != expected_size:
        raise ValueError(
            "Godox %s %s 固件长度应为 %d 字节，实际 %d 字节（版本不符，拒绝打补丁）"
            % (spec["model"], spec["firmware_version"], expected_size, len(data))
        )
    if data.count(struct.pack("<I", common.ID_NUMERATOR)) != 1:
        raise ValueError("全镜像 50024(0xC368) 字面量数量不为 1（版本不符，拒绝打补丁）")

    tab_off = _off(spec["cfn_max_table_addr"])
    got_tab = bytes(data[tab_off : tab_off + 12])
    if got_tab != CFN_MAX_TABLE_12:
        raise ValueError(
            "C.Fn 最大值表 0x%08X 字节不符：期望 %s 实际 %s"
            % (spec["cfn_max_table_addr"], CFN_MAX_TABLE_12.hex(" "), got_tab.hex(" "))
        )

    patches, _dm, _ext = build_all_patches(
        spec,
        data,
        key,
        ui_redesign=bool(norm_opts.get("ui_redesign", True)),
        unlock_1024=bool(norm_opts.get("unlock_1024", True)),
        overdrive_11=bool(norm_opts.get("overdrive_11", True)),
        anti_replay=bool(norm_opts.get("anti_replay", True)),
        native_ttl=bool(norm_opts.get("native_ttl", True)),
    )

    buf = bytearray(data)
    written: set[int] = set()
    log: list[dict] = []
    for addr, orig, new, desc in patches:
        assert len(orig) == len(new), (hex(addr), len(orig), len(new))
        o = _off(addr)
        got = bytes(buf[o : o + len(orig)])
        if got != orig:
            raise ValueError(
                "补丁点 0x%08X (%s) 原始字节不符：期望 %s 实际 %s"
                % (addr, desc, orig.hex(" "), got.hex(" "))
            )
        span = set(range(o, o + len(new)))
        overlap = written & span
        if overlap:
            raise AssertionError(f"补丁地址重叠 @0x{addr:08X} ({desc}): {sorted(hex(BASE + x) for x in overlap)[:8]}")
        written |= span
        buf[o : o + len(new)] = new
        log.append({
            "addr": addr,
            "offset": o,
            "before": orig.hex(" "),
            "after": new.hex(" "),
            "desc": desc,
        })

    patched = bytes(buf)
    assert len(patched) == len(data)
    return patched, log


def load_verified_orig(device_info: dict) -> bytes:
    """加载并校验原版固件字节（按 device_info['image'] 与 sha256 核对，兼容独立打包 GODOX_DATA_DIR）。"""
    img_path = Path(common.resolve_repo_path(device_info["image"], fallback_root=str(Path(_KEYPATCH_DIR).parent)))
    if not img_path.is_file():
        raise FileNotFoundError(f"找不到原版固件镜像用于差异验证: {img_path}")
    raw = img_path.read_bytes()
    got_sha = hashlib.sha256(raw).hexdigest().lower()
    want_sha = str(device_info["sha256"]).lower()
    if got_sha != want_sha:
        raise ValueError(f"原版镜像 SHA256 不匹配 {img_path}: {got_sha} != {want_sha}")
    return raw


def detect_dotmatrix_options(
    patched: bytes,
    orig_disk: bytes,
    spec: dict | None = None,
) -> tuple[bool, bool, bool, bool, dict]:
    """根据已打补丁镜像自动判定 ui_redesign、unlock_1024、overdrive_11 与 anti_replay 启用状态。"""
    sites = _discover_dotmatrix_sites(orig_disk)
    caves = sites["canon_caves"]
    ui_cave = caves[0][0] if len(caves) >= 2 else sites["t81"]
    ho = sites["ui_hook_site"]
    has_ui = _dec_bl(patched, ho) == ui_cave
    co = _off(sites["cam_site"])
    has_1024 = patched[co] == 0x64
    vco = _off(sites["vcomp_check"])
    has_od = bytes(patched[vco : vco + 4]) != bytes(orig_disk[vco : vco + 4])
    has_ar = False
    if spec is not None:
        key_max_o = _off(spec["cfn_max_table_addr"] + int(spec["cfn_item_count"]))
        has_ar = patched[key_max_o] == 0x02
    return has_ui, has_1024, has_od, has_ar, sites


# ---------------------------------------------------------------------------
# 全链路离线 Unicorn 2.1.4 验证套件
# ---------------------------------------------------------------------------
def _format_calls(calls: list[tuple]) -> str:
    parts = []
    for kind, a, b in calls:
        if kind == "wreg":
            parts.append("WriteReg(%d,0x%02X)" % (a, b))
        elif kind == "cmd":
            parts.append("WriteCmd(0x%02X)" % a)
        else:
            parts.append("delay(%d)" % a)
    return " -> ".join(parts)


def _uc_run_sync_fn(spec: dict, image: bytes, ident: int, flag: int) -> dict:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_HOOK_CODE, UC_PROT_ALL, UcError
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
    )

    sync_fn = spec["sync_fn"]
    flag_addr = spec["settings_base"] + int(spec["cfn_item_count"])
    write_reg = spec["write_reg"]
    write_cmd = spec["write_cmd"]
    delay_us = spec["delay_us"]

    uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
    uc.mem_map(UC_ROM, UC_ROM_SIZE, UC_PROT_ALL)
    uc.mem_map(UC_RAM, UC_RAM_SIZE, UC_PROT_ALL)
    uc.mem_write(BASE, image)
    uc.mem_write(flag_addr, bytes([flag & 0xFF]))
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
    for addr in (write_reg, write_cmd, delay_us):
        uc.mem_write(addr, bytes.fromhex("7047"))

    calls: list[tuple] = []
    state = {"error": None, "insn": 0, "returned": False}

    def hook_code(_uc, address, _size, _user):
        state["insn"] += 1
        if address == UC_SENTINEL:
            state["returned"] = True
            _uc.emu_stop()
            return
        if address == write_reg:
            calls.append(("wreg", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
        elif address == write_cmd:
            calls.append(("cmd", _uc.reg_read(UC_ARM_REG_R0), None))
        elif address == delay_us:
            calls.append(("delay", _uc.reg_read(UC_ARM_REG_R0), None))

    uc.hook_add(UC_HOOK_CODE, hook_code)
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    uc.reg_write(UC_ARM_REG_R0, ident & 0xFF)
    uc.reg_write(UC_ARM_REG_R1, 0x1234)
    uc.reg_write(UC_ARM_REG_R2, 0x5678)
    uc.reg_write(UC_ARM_REG_R3, 0x9ABC)

    try:
        uc.emu_start(sync_fn | 1, 0, 0, MAX_HARNESS_INSNS)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X)" % (exc, uc.reg_read(UC_ARM_REG_PC))
    if state["error"] is None and not state["returned"]:
        state["error"] = "未在 %d 条指令内返回" % MAX_HARNESS_INSNS
    return {"calls": calls, "error": state["error"], "insn": state["insn"]}


def sim_eval_sync(spec: dict, image: bytes, ident: int, key_on: bool) -> dict:
    """Studio Tier-2 通用同步字仿真入口（屏蔽新旧 flag_addr / on_value 差异）。"""
    flag = KEY_FLAG_ON_VALUE if key_on else 0
    return _uc_run_sync_fn(spec, image, ident, flag)


def _uc_run_cfn_handler(
    spec: dict,
    image: bytes,
    handler: int,
    item: int,
    value: int,
    val_edit: int = 1,
    ident: int = 50,
) -> dict:
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_HOOK_CODE, UC_PROT_ALL, UcError
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R3, UC_ARM_REG_R4,
        UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_SP,
        UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR,
    )

    settings_base = spec["settings_base"]
    sync_fn = spec["sync_fn"]

    settings = bytearray(16)
    if item != ID_IDX:
        settings[ID_IDX] = ident
    settings[item] = value & 0xFF

    uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
    uc.mem_map(UC_ROM, UC_ROM_SIZE, UC_PROT_ALL)
    uc.mem_map(UC_RAM, UC_RAM_SIZE, UC_PROT_ALL)
    uc.mem_write(BASE, image)
    uc.mem_write(settings_base, bytes(settings))
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
    for stub in spec["handler_stubs"]:
        uc.mem_write(stub, bytes.fromhex("7047"))
    uc.mem_write(sync_fn, bytes.fromhex("7047"))

    uc.mem_write(spec["cfn_open_ram"], b"\x01")
    uc.mem_write(spec["val_edit_ram"], bytes([val_edit & 1]))
    uc.mem_write(spec["cfn_idx_ram"], bytes([item & 0xFF]))
    uc.mem_write(spec["busy_ram"], b"\x00")
    uc.mem_write(spec["mode_ram"], b"\x00")
    tx_ram = spec.get("tx_copy_ram")
    if tx_ram:
        uc.mem_write(tx_ram, b"\xAA")

    sync_calls: list[int] = []
    state = {"returned": False, "error": None}

    def hook_code(_uc, address, _size, _user):
        if address == UC_SENTINEL:
            state["returned"] = True
            _uc.emu_stop()
        elif address == sync_fn:
            sync_calls.append(_uc.reg_read(UC_ARM_REG_R0))

    uc.hook_add(UC_HOOK_CODE, hook_code)
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    uc.reg_write(UC_ARM_REG_R0, settings_base)
    uc.reg_write(UC_ARM_REG_R1, item)
    uc.reg_write(UC_ARM_REG_R3, 0x1003)
    uc.reg_write(UC_ARM_REG_R4, 0x1004)
    uc.reg_write(UC_ARM_REG_R5, 0x1005)
    uc.reg_write(UC_ARM_REG_R6, 0x1006)
    uc.reg_write(UC_ARM_REG_R7, 0x1007)

    try:
        uc.emu_start(handler | 1, 0, 0, 2000)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X)" % (exc, uc.reg_read(UC_ARM_REG_PC))
    after = bytes(uc.mem_read(settings_base, 16))
    new_idx = uc.mem_read(spec["cfn_idx_ram"], 1)[0]
    tx_val = bytes(uc.mem_read(tx_ram, 1))[0] if tx_ram else None
    return {
        "sync": sync_calls,
        "returned": state["returned"],
        "error": state["error"],
        "settings": after,
        "new_idx": new_idx,
        "tx_val": tx_val,
        "sp": uc.reg_read(UC_ARM_REG_SP),
        "regs": (
            uc.reg_read(UC_ARM_REG_R3),
            uc.reg_read(UC_ARM_REG_R4),
            uc.reg_read(UC_ARM_REG_R5),
            uc.reg_read(UC_ARM_REG_R6),
            uc.reg_read(UC_ARM_REG_R7),
        ),
    }


def _uc_run_backlight_task(spec: dict, ext: dict, image: bytes, light_val: int) -> dict:
    """在 Unicorn 中执行原版背光任务，验证 C.Fn #8 LIGHT 完全恢复原版功能。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_HOOK_CODE, UC_PROT_ALL, UcError
    from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC

    task_entry = ext["bl_task"]
    stop_after = task_entry + 0x42

    uc = Uc(UC_ARCH_ARM, UC_MODE_MCLASS)
    uc.mem_map(UC_ROM, UC_ROM_SIZE, UC_PROT_ALL)
    uc.mem_map(UC_RAM, UC_RAM_SIZE, UC_PROT_ALL)
    uc.mem_write(BASE, image)
    uc.mem_write(spec["settings_base"] + LIGHT_IDX, bytes([light_val & 0xFF]))
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))

    for o in range(_off(task_entry), _off(task_entry) + 0x70, 2):
        tgt = _dec_bl(image, BASE + o)
        if tgt is not None and BASE <= tgt < BASE + len(image):
            uc.mem_write(tgt, bytes.fromhex("7047"))

    trace: list[int] = []
    state = {"error": None}

    def hook_code(_uc, address, _size, _user):
        trace.append(address)
        if address == UC_SENTINEL or address >= stop_after:
            _uc.emu_stop()

    uc.hook_add(UC_HOOK_CODE, hook_code)
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    try:
        uc.emu_start(task_entry | 1, 0, 0, 80)
    except UcError as exc:
        state["error"] = "%s (pc=0x%08X)" % (exc, uc.reg_read(UC_ARM_REG_PC))
    return {"trace": trace, "error": state["error"]}


def _check_sync_patched(
    spec: dict,
    image: bytes,
    key: int,
    ident: int,
    flag: int,
    ar_on: bool = False,
    ftab0: tuple[int, int, int] | None = None,
) -> tuple[bool, str]:
    res = _uc_run_sync_fn(spec, image, ident, flag)
    if res["error"]:
        return False, "ID=%d flag=%d 补丁版 Unicorn 执行失败: %s" % (ident, flag, res["error"])
    calls = res["calls"]
    key_mode = (flag != 0)
    ar_mode = (ar_on and flag == KEY_FLAG_AR_VALUE)
    expect = common.private_sync(key, ident) if key_mode else common.ID_NUMERATOR // (ident + 1)
    hi, lo = expect >> 8, expect & 0xFF
    if not ar_on:
        want = [("wreg", 4, hi), ("wreg", 5, lo)]
        ok = (calls == want)
    else:
        wregs = {r: v for k, r, v in calls if k == "wreg"}
        want_w8 = antireplay.CC2500_WHITE_DATA_BIT if ar_mode else 0x00
        want_w6 = antireplay.SECURE_PKTLEN if ar_mode else 4
        ok = (
            wregs.get(4) == hi
            and wregs.get(5) == lo
            and wregs.get(8) == want_w8
            and wregs.get(6) == want_w6
            and ("cmd", 0x33, None) in calls
        )
        if ftab0 is not None:
            want_f = antireplay.apply_cc2500_freq_offset(ftab0[0], ftab0[1], ftab0[2], key) if ar_mode else ftab0
            ok = ok and (wregs.get(13), wregs.get(14), wregs.get(15)) == want_f
    if key_mode:
        ok = ok and (expect != common.ID_NUMERATOR // (ident + 1))
    mode = "抗重放(ON+AR)" if ar_mode else ("密钥模式(ON)" if key_mode else "原版公式(OFF)")
    msg = "ID=%-2d flag=%d %s: sync=0x%04X -> SYNC1=0x%02X SYNC0=0x%02X | %s" % (
        ident, flag, mode, expect, hi, lo, _format_calls(calls)
    )
    return ok, msg


def _check_sync_original(spec: dict, image: bytes, ident: int) -> tuple[bool, str]:
    res = _uc_run_sync_fn(spec, image, ident, 0)
    if res["error"]:
        return False, "ID=%d 原版自证 Unicorn 执行失败: %s" % (ident, res["error"])
    calls = res["calls"]
    expect = common.ID_NUMERATOR // (ident + 1)
    want = [
        ("wreg", 4, expect >> 8), ("wreg", 5, expect & 0xFF),
        ("delay", 20, None), ("cmd", 0x33, None), ("delay", 1000, None),
    ]
    ok = (calls == want)
    msg = "ID=%-2d 原版(自证): sync=0x%04X -> SYNC1=0x%02X SYNC0=0x%02X | %s" % (
        ident, expect, expect >> 8, expect & 0xFF, _format_calls(calls)
    )
    return ok, msg


def _check_cfn_handler(
    spec: dict,
    image: bytes,
    handler: int,
    item: int,
    mode: str,
    value: int,
    expect_sync: int,
    expect_value: int | None,
) -> tuple[bool, str]:
    res = _uc_run_cfn_handler(spec, image, handler, item, value)
    if res["error"]:
        return False, "C.Fn handler %s item=%d Unicorn 失败: %s" % (mode, item, res["error"])
    ok = res["returned"] and res["sp"] == UC_STACK and res["regs"] == (0x1003, 0x1004, 0x1005, 0x1006, 0x1007)
    ok = ok and (len(res["sync"]) == expect_sync)
    if expect_sync == 1 and res["sync"]:
        ok = ok and (res["sync"][0] == res["settings"][ID_IDX])
    if expect_value is not None:
        ok = ok and (res["settings"][item] == expect_value)
    if spec.get("tx_copy_ram") and item == 11 and expect_value is not None:
        ok = ok and (res["tx_val"] == expect_value)
    return ok, "C.Fn %s item=%-2d val=%d->%s: sync=%s(期望%d次) ret=%s" % (
        mode, item, value,
        str(res["settings"][item]) if expect_value is not None else "?",
        res["sync"], expect_sync, "OK" if res["returned"] else "NO",
    )


def verify_dotmatrix_and_extended(
    spec: dict,
    patched: bytes,
    orig_disk: bytes,
    sites: dict,
    ext: dict,
    ui_on: bool,
    p1024_on: bool,
    od_on: bool,
    ar_on: bool = False,
    key: int = 0,
) -> list[tuple[bool, str]]:
    """Unicorn 2.1.4 全链路验证 C.Fn 新增页渲染 / 16 分组 / 光控 NO-OPT / UI / 全模式 1/1024 & 1.1/1 / 三层抗重放。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE  # noqa: PLC0415
    from unicorn.arm_const import (  # noqa: PLC0415
        UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC,
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_SP,
    )

    res: list[tuple[bool, str]] = []
    fb_addr = sites["fb_addr"]
    fb_page2 = sites["fb_page2"]
    max_idx = 0x64 if p1024_on else 0x50
    flag_addr = ext["key_flag_addr"]
    opt_addr = ext["opt_flag_addr"]
    key_idx = ext["key_idx"]
    opt_idx = ext["opt_idx"]
    dg16 = spec["draw_glyph16"]

    def _new_uc(img: bytes) -> Uc:
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.mem_map(UC_ROM, UC_ROM_SIZE)
        uc.mem_map(UC_RAM, 0x10000)
        uc.mem_map(0x40000000, 0x30000)
        uc.mem_map(0x48000000, 0x4000)
        uc.mem_write(BASE, img)
        uc.mem_write(_OD11_FLAG_ADDR, b"\x00\x00")
        return uc

    def _nonempty_cols(fb: bytes, row_page_start: int = 4) -> set[int]:
        return {
            c
            for p in range(row_page_start, row_page_start + 2)
            for c in range(168)
            if fb[p * 168 + c]
        }

    # --- Suite E: C.Fn Ver 9.1.2 + Page 0 像素一致性 + KEY / NO-OPT 全量渲染与滚动条防越界 ---
    def _run_cfn_draw(img: bytes, idx: int, val: int, val_edit: int = 1, capture_glyphs: bool = False) -> tuple[bytes, list, int]:
        uc = _new_uc(img)
        uc.mem_write(fb_addr, b"\x00" * 2016)
        uc.mem_write(spec["cfn_idx_ram"], bytes([idx]))
        uc.mem_write(spec["val_edit_ram"], bytes([val_edit]))
        sb = bytearray(16)
        sb[idx] = val
        uc.mem_write(spec["settings_base"], bytes(sb))
        glyphs: list[tuple[int, int, int, int]] = []
        sb_r0 = [-1]

        def hk(u, a, _s, _d):
            if capture_glyphs and a == dg16:
                glyphs.append((
                    u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1),
                    u.reg_read(UC_ARM_REG_R2), u.reg_read(UC_ARM_REG_R3),
                ))
            elif a == ext["sb_loop"] + 4:
                sb_r0[0] = u.reg_read(UC_ARM_REG_R0)

        uc.hook_add(UC_HOOK_CODE, hk)
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc.reg_write(UC_ARM_REG_LR, 0x08000001)
        uc.emu_start(ext["cfn_entry"] | 1, 0x08000000, count=250000)
        return bytes(uc.mem_read(fb_addr, 2016)), glyphs, sb_r0[0]

    # E1) Ver 9.1.2 + C.Fn 顶栏 & Page 0 像素等价 (跳过 page 0..1 顶栏比较 page 2..11!)
    fb_p0_pat, gl_p0, _ = _run_cfn_draw(patched, 0, 0, val_edit=1, capture_glyphs=True)
    fb_p0_org, _, _ = _run_cfn_draw(orig_disk, 0, 0, val_edit=1, capture_glyphs=False)
    fb_p1_pat, _, _ = _run_cfn_draw(patched, 1, 1, val_edit=1)
    fb_p1_org, _, _ = _run_cfn_draw(orig_disk, 1, 1, val_edit=1)
    fb_p3_pat, _, _ = _run_cfn_draw(patched, 3, 1, val_edit=1)
    fb_p3_org, _, _ = _run_cfn_draw(orig_disk, 3, 1, val_edit=1)
    hdr_gl = [(x, GLYPH_TO_CHAR.get(g, "?")) for r, x, g, _s in gl_p0 if r == 0]
    ver_str = "".join(c for x, c in sorted(hdr_gl) if x >= 0x70)
    cfn_str = "".join(c for x, c in sorted(hdr_gl) if x < 0x70)
    ver_xs = [x for x, _c in sorted(hdr_gl) if x >= 0x70]
    ver_ok = (ver_str == "Ver9.1.2") and (cfn_str == "C.Fn") and (max(ver_xs) <= 0xA1)
    p0_body_ok = (
        fb_p0_pat[336:] == fb_p0_org[336:]
        and fb_p1_pat[336:] == fb_p1_org[336:]
        and fb_p3_pat[336:] == fb_p3_org[336:]
    )
    p12_body_ok = True
    if ar_on:
        p12_cases = [(5, 0), (5, 19), (6, 0), (6, 37), (7, 0), (7, 1), (8, 0), (8, 1), (8, 2), (9, 0), (9, 3), (9, 6)]
        if ext["orig_cnt"] >= 11:
            p12_cases.append((10, 0))
        if ext["orig_cnt"] >= 12:
            p12_cases.append((11, 1))
        new_p2_row = 2 + 2 * (ext["orig_cnt"] - 8)
        for ci, cv in p12_cases:
            fp_c, _, _ = _run_cfn_draw(patched, ci, cv, val_edit=1)
            fo_c, _, _ = _run_cfn_draw(orig_disk, ci, cv, val_edit=1)
            if ci < 8 or ext["orig_cnt"] >= 12:
                if fp_c[336:] != fo_c[336:]:
                    p12_body_ok = False
                    break
            else:
                # 10/11 项机型 Page 2 左栏底部新增了 KEY/NO-OPT 标签，校验其余全部像素 100% 与原版一致
                for pg in range(2, 12):
                    for col in range(168):
                        if pg >= new_p2_row and col < 0x40:
                            continue
                        if fp_c[pg * 168 + col] != fo_c[pg * 168 + col]:
                            p12_body_ok = False
                            break
                    if not p12_body_ok:
                        break
            if not p12_body_ok:
                break
    res.append((
        ver_ok and p0_body_ok and p12_body_ok,
        f"Unicorn C.Fn 顶栏与原版页像素验证: {cfn_str} | {ver_str} (max_x={hex(max(ver_xs) if ver_xs else 0)}<=0xA1), "
        f"P0==原版({p0_body_ok}), P1/P2压缩==原版({p12_body_ok})",
    ))

    # E2) KEY 项(OFF/ON[/ON+AR])与 NO-OPT 项完整渲染 + 像素非空 + 光标箭头 + 滚动条防越界
    one, glyphs, _ = _run_cfn_draw(patched, opt_idx + 1, 0, capture_glyphs=True)
    all_shots, other, _ = _run_cfn_draw(patched, opt_idx + 1, 1, capture_glyphs=True)
    shoot_row = 2 + 2 * ((opt_idx + 1) & 3)
    drawn = all((shoot_row, 14 + 7*j, ord(c)-55, 2) in glyphs for j, c in enumerate("SHOOT"))
    res.append((drawn and one != all_shots and (4, 80, 65, 0) in glyphs and (6, 80, 65, 0) in other,
                "Unicorn C.Fn SHOOT 文字、ONE / ALL 箭头与选中行"))
    res.extend(shoot_speedlite.verify(orig_disk, patched, spec, ext))
    fb_k0, gl_k0, sb_k = _run_cfn_draw(patched, key_idx, 0, val_edit=1, capture_glyphs=True)
    fb_k1, gl_k1, _ = _run_cfn_draw(patched, key_idx, 1, val_edit=1, capture_glyphs=True)
    fb_k2, gl_k2, _ = _run_cfn_draw(patched, key_idx, 2, val_edit=1, capture_glyphs=True) if ar_on else (b"", [], -1)
    fb_o0, gl_o0, sb_o = _run_cfn_draw(patched, opt_idx, 0, val_edit=1, capture_glyphs=True)
    fb_o1, gl_o1, _ = _run_cfn_draw(patched, opt_idx, 1, val_edit=1, capture_glyphs=True)

    def _row_text(gl: list, row: int, x_lo: int, x_hi: int) -> str:
        return "".join(GLYPH_TO_CHAR.get(g, "?") for r, x, g, _ in gl if r == row and x_lo <= x <= x_hi)

    kr = 2 + 2 * (key_idx & 3)
    orow = 2 + 2 * (opt_idx & 3)
    key_lbl_ok = (
        _row_text(gl_k0, kr, 0, 0x45) == "KEY"
        and _row_text(gl_k0, 4, 0x55, 0x80) == "OFF"
        and _row_text(gl_k0, 6, 0x55, 0x80) == "ON"
        and (not ar_on or _row_text(gl_k0, 8, 0x55, 0x85) == "ON+AR")
    )
    key_arr_ok = (
        _row_text(gl_k0, 4, 0x48, 0x54) == "->"
        and _row_text(gl_k1, 6, 0x48, 0x54) == "->"
        and (not ar_on or _row_text(gl_k2, 8, 0x48, 0x54) == "->")
    )
    opt_lbl_ok = (
        _row_text(gl_o0, orow, 0, 0x45) == "NO-OPT"
        and _row_text(gl_o0, 4, 0x55, 0x80) == "OFF"
        and _row_text(gl_o0, 6, 0x55, 0x80) == "ON"
        and _row_text(gl_o0, 8, 0x55, 0x85) == ""
    )
    opt_arr_ok = (_row_text(gl_o0, 4, 0x48, 0x54) == "->") and (_row_text(gl_o1, 6, 0x48, 0x54) == "->")
    # 确认实际像素非空且 val=0/1(/2) 互异，滚动条夹紧在 orig_cnt - 1
    cfn_px_ok = (
        len(_nonempty_cols(fb_k0, kr)) >= 12
        and len(_nonempty_cols(fb_o0, orow)) >= 25
        and fb_k0 != fb_k1
        and (not ar_on or (fb_k2 != fb_k1 and fb_k2 != fb_k0 and len(_nonempty_cols(fb_k2, 8)) >= 25))
        and fb_o0 != fb_o1
        and sb_k == ext["orig_cnt"] - 1
        and sb_o == ext["orig_cnt"] - 1
    )
    res.append((
        key_lbl_ok and key_arr_ok and opt_lbl_ok and opt_arr_ok and cfn_px_ok,
        f"Unicorn C.Fn 新增项渲染验证: KEY({'OFF/ON/ON+AR' if ar_on else 'OFF/ON'}, row={kr}, lbl={key_lbl_ok}, arr={key_arr_ok}, sb={sb_k}), "
        f"NO-OPT(row={orow}, lbl={opt_lbl_ok}, arr={opt_arr_ok}, sb={sb_o}), px={cfn_px_ok}",
    ))

    # --- Suite F: 16 分组全链路 Unicorn 验证（按键/拨轮/rx_a9 线缆协议/大框像素/Flash 持久化） ---
    def _uc_gr_btn(cur_gr16: int) -> tuple[int, int]:
        uc = _new_uc(patched)
        uc.mem_write(_GR16_RAM_ADDR, bytes([cur_gr16]))
        uc.reg_write(UC_ARM_REG_R3, 0x20003300)
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc.emu_start(ext["gr_btn"] | 1, ext["gr_btn"] + 16, count=100)
        return uc.mem_read(_GR16_RAM_ADDR, 1)[0], uc.mem_read(ext["sgr_ui"], 1)[0]

    def _uc_dial_gr(addr: int, exit_addr: int, cur_gr16: int) -> tuple[int, int]:
        uc = _new_uc(patched)
        uc.mem_write(_GR16_RAM_ADDR, bytes([cur_gr16]))
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc.emu_start(addr | 1, exit_addr, count=100)
        return uc.mem_read(_GR16_RAM_ADDR, 1)[0], uc.mem_read(ext["sgr_ui"], 1)[0]

    gr_cycle_ok = True
    cur = 0
    for step_i in range(16):
        nxt, sgr = _uc_gr_btn(cur)
        want_sgr = (nxt if nxt < 5 else 0) if ext["is_canon"] else ((nxt + 1) if nxt < 5 else 1)
        if nxt != ((cur + 1) & 0x0F) or sgr != want_sgr:
            gr_cycle_ok = False
        cur = nxt
    gr_dial_ok = (
        _uc_dial_gr(ext["dial_gr_dec"], ext["dial_gr_dec_exit"], 0)[0] == 15
        and _uc_dial_gr(ext["dial_gr_dec"], ext["dial_gr_dec_exit"], 6)[0] == 5
        and _uc_dial_gr(ext["dial_gr_inc"], ext["dial_gr_inc_exit"], 15)[0] == 0
        and _uc_dial_gr(ext["dial_gr_inc"], ext["dial_gr_inc_exit"], 4)[0] == 5
    )

    # rx_a9 线缆字节匹配 (A=0x0A, E=0x0E, F=0x0F, 0=0x00, 5=0x05, 9=0x09, ALL=0x50)
    def _uc_rxa9_match(gr16_val: int, wire_byte: int) -> bool:
        uc = _new_uc(patched)
        uc.mem_write(_GR16_RAM_ADDR, bytes([gr16_val]))
        uc.reg_write(UC_ARM_REG_R0, wire_byte)
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        # 停在 rx_a9+16 (匹配进入 body) 或 bne 目标 (不匹配跳过)
        match_pc = ext["rx_a9"] + 16
        hw_bne = struct.unpack_from("<H", patched, _off(ext["rx_a9"] + 14))[0]
        miss_pc = ext["rx_a9"] + 14 + 4 + ((hw_bne & 0xFF) << 1)
        uc.hook_add(UC_HOOK_CODE, lambda u, a, _s, _d: u.emu_stop() if a in (match_pc, miss_pc) else None)
        uc.emu_start(ext["rx_a9"] | 1, 0, count=40)
        return uc.reg_read(UC_ARM_REG_PC) == match_pc

    rxa9_16_ok = all([
        _uc_rxa9_match(0, 0x0A), not _uc_rxa9_match(0, 0x0B),
        _uc_rxa9_match(4, 0x0E), _uc_rxa9_match(5, 0x0F), not _uc_rxa9_match(5, 0x0A),
        _uc_rxa9_match(6, 0x00), not _uc_rxa9_match(6, 0x06),
        _uc_rxa9_match(11, 0x05), _uc_rxa9_match(15, 0x09),
        _uc_rxa9_match(5, 0x50), _uc_rxa9_match(15, 0x50),
    ])

    # draw_gr 像素非空且 A/F/0/5/9 互异
    def _uc_draw_gr(gr16_val: int) -> bytes:
        uc = _new_uc(patched)
        uc.mem_write(_GR16_RAM_ADDR, bytes([gr16_val]))
        uc.mem_write(fb_addr, b"\x00" * 2016)
        uc.reg_write(UC_ARM_REG_R0, 4)
        uc.reg_write(UC_ARM_REG_R1, 0x6D)
        uc.reg_write(UC_ARM_REG_R2, 0)
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc.reg_write(UC_ARM_REG_LR, 0x08000001)
        uc.emu_start(ext["draw_gr"] | 1, 0x08000000, count=60000)
        return bytes(uc.mem_read(fb_addr, 2016))

    gr_fbs = {g: _uc_draw_gr(g) for g in (0, 4, 5, 6, 11, 15)}
    gr_px_ok = (
        len(set(gr_fbs.values())) == 6
        and all(len(_nonempty_cols(fb, 4)) >= 10 for fb in gr_fbs.values())
    )

    # Flash +0x0F 持久化往返 + 越界 0xFF 夹紧（全链路叶函数安全返回验证！）
    gr_fl_ok = True
    for gv in (0, 5, 6, 11, 15, 0xFF):
        uc = _new_uc(patched)
        uc.mem_write(_GR16_RAM_ADDR, bytes([gv]))
        if ext["fs0f_kind"] == "v1":
            uc.mem_write(0x20003400, b"\x11\x22\x01\x00")
            uc.reg_write(UC_ARM_REG_R1, 0x20003400)
            uc.reg_write(UC_ARM_REG_SP, 0x20004000)
            uc.emu_start(ext["fs0f_hook_site"] | 1, ext["fs0f_hook_site"] + 4, count=40)
            saved_b3 = uc.mem_read(0x20003403, 1)[0]
        else:
            # V1Pro: 端到端运行完整 Flash Save 叶函数并验证安全返回调用点！
            dst_buf = 0x20003400
            uc.mem_write(dst_buf, b"\x00" * 0x40)
            uc.reg_write(UC_ARM_REG_R0, dst_buf)
            uc.reg_write(UC_ARM_REG_SP, 0x20004000)
            fc = ext["fs_callers"][0]
            uc.emu_start(fc | 1, fc + 4, count=2000)
            saved_b3 = uc.mem_read(dst_buf + 0x0F, 1)[0]
        # 端到端运行完整 Flash Load 叶函数（通过 fl_caller -> fl0f_hook -> fl_entry -> bx lr -> fl_caller+4）！
        uc2 = _new_uc(patched)
        uc2.mem_write(_GR16_RAM_ADDR, b"\x55")
        buf64 = bytearray(0x40)
        buf64[0x0E] = 1
        buf64[0x0F] = saved_b3
        uc2.mem_write(ext["fl_src"], bytes(buf64))
        uc2.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc2.emu_start(ext["fl_caller"] | 1, ext["fl_caller"] + 4, count=2000)
        loaded_gr = uc2.mem_read(_GR16_RAM_ADDR, 1)[0]
        loaded_s12 = uc2.mem_read(ext["s12_ram"], 1)[0]
        want_gr = gv if gv <= 15 else 0
        if saved_b3 != gv or loaded_gr != want_gr or loaded_s12 != 1:
            gr_fl_ok = False
    res.append((
        gr_cycle_ok and gr_dial_ok and rxa9_16_ok and gr_px_ok and gr_fl_ok,
        f"Unicorn 16 分组全链路验证: btn={gr_cycle_ok}, dial={gr_dial_ok}, rx_a9(A..F/0..9/ALL)={rxa9_16_ok}, draw_gr={gr_px_ok}, flash={gr_fl_ok}",
    ))

    # --- Suite F2: 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) + 原版 0xB9 回归 Unicorn 验证 ---
    def _uc_nttl_rx(gr16_val: int, grp_wire: int, key_b: int, val_b: int, init_ttl: int = 0x77, init_brand: int = 2) -> tuple[int, int, bytes]:
        uc = _new_uc(patched)
        uc.mem_write(_NTTL_BASE_ADDR, bytes([0, 0, 0x5A, gr16_val, 0, 0]))  # OD11=0x5A 哨兵验证绝不误写!
        uc.mem_write(ext["nttl_cur_g"], b"\x00")
        uc.mem_write(ext["nttl_ttl_ram"], bytes([init_ttl]))
        uc.mem_write(ext["nttl_brand_ram"], bytes([init_brand]))
        uc.reg_write(UC_ARM_REG_R0, grp_wire)
        uc.reg_write(UC_ARM_REG_R1, key_b)
        uc.reg_write(UC_ARM_REG_R2, val_b)
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc.reg_write(UC_ARM_REG_LR, 0x08000001)
        uc.emu_start(ext["rx_a9"] | 1, 0x08000000, count=400)
        return (
            uc.mem_read(ext["nttl_ttl_ram"], 1)[0],
            uc.mem_read(ext["nttl_brand_ram"], 1)[0],
            bytes(uc.mem_read(_NTTL_BASE_ADDR, 6)),
        )

    nttl_ok = True
    for hdr in nttl_rx.TEST_BRAND_HDRS + nttl_rx.TEST_BRAND_HDRS_HSS:
        tv, bv, st = _uc_nttl_rx(0, nttl_rx.GRP_ALL, nttl_rx.KEY_HDR, hdr)
        if st[0] != hdr or st[2] != 0x5A or st[3] != 0 or tv != 0x77 or bv != 2:
            nttl_ok = False
    for g_b, k_b, v_b in nttl_rx.TEST_TELEMETRY_FRAMES:
        tv, bv, st = _uc_nttl_rx(0, g_b, k_b, v_b)
        if (k_b == nttl_rx.KEY_WIRE and st[1] != v_b) or st[2] != 0x5A or tv != 0x77 or bv != 2:
            nttl_ok = False
    tv, bv, st = _uc_nttl_rx(0, nttl_rx.GRP_ALL, nttl_rx.KEY_EFF, nttl_rx.TEST_PREFLASH_MASK)
    if st[4] != nttl_rx.TEST_PREFLASH_MASK or st[5] != 0 or st[2] != 0x5A or tv != 0x77 or bv != 2:
        nttl_ok = False
    tv, bv, st = _uc_nttl_rx(0, 0x0B, nttl_rx.KEY_EFF, 0xB8)
    if st[4] != 0 or st[5] != 0 or st[2] != 0x5A or tv != 0x77 or bv != 2:
        nttl_ok = False
    for gr_i, g_wire in ((0, 0x0A), (5, 0x0F), (6, 0x00)):
        for eff in nttl_rx.TEST_EFF_B0S:
            tv, bv, st = _uc_nttl_rx(gr_i, g_wire, nttl_rx.KEY_EFF, eff)
            if st[5] != eff or st[2] != 0x5A or st[3] != gr_i or tv != eff or bv != nttl_rx.STOCK_BRAND_8EV:
                nttl_ok = False
    for b9v in nttl_rx.TEST_STOCK_B9_VALS:
        tv, bv, st = _uc_nttl_rx(0, 0x0A, nttl_rx.KEY_STOCK_TTL, b9v, init_brand=2)
        if st[0] != 0 or st[1] != 0 or st[4] != 0 or st[5] != 0 or st[2] != 0x5A or tv != b9v or bv != 2:
            nttl_ok = False
    res.append((
        nttl_ok,
        "Unicorn 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5): 6品牌+HSS/遥测/掩码/16组0xE5(0xB8,0x98,0x58)/0xB9回归全通过",
    ))

    # --- Suite G: NO-OPT 光控 S1/S2 屏蔽全链路 Unicorn 验证 ---
    def _uc_s12_btn(opt_val: int, cur_s12: int) -> int:
        uc = _new_uc(patched)
        uc.mem_write(opt_addr, bytes([opt_val]))
        uc.mem_write(ext["s12_ram"], bytes([cur_s12]))
        uc.reg_write(UC_ARM_REG_R4, 0)
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc.emu_start(ext["s12_btn"] | 1, ext["s12_btn"] + 10, count=60)
        val = uc.mem_read(ext["s12_ram"], 1)[0]
        return 0 if val > 2 else val

    def _uc_s12_disp(opt_val: int, cur_s12: int) -> tuple[int, int]:
        uc = _new_uc(patched)
        uc.mem_write(opt_addr, bytes([opt_val]))
        uc.mem_write(ext["s12_ram"], bytes([cur_s12]))
        uc.mem_write(fb_addr, b"\x00" * 2016)
        uc.reg_write(UC_ARM_REG_R0, cur_s12)
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc.emu_start(ext["s12_disp"] | 1, ext["s12_disp"] + 4, count=80000)
        fb = bytes(uc.mem_read(fb_addr, 2016))
        return uc.mem_read(ext["s12_ram"], 1)[0], sum(1 for b in fb if b)

    def _uc_s12_fire(opt_val: int, cur_s12: int) -> tuple[int, int]:
        uc = _new_uc(patched)
        uc.mem_write(opt_addr, bytes([opt_val]))
        uc.mem_write(ext["s12_ram"], bytes([cur_s12]))
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc.emu_start(ext["s12_fire"] | 1, ext["s12_fire"] + 4, count=60)
        return uc.reg_read(UC_ARM_REG_R0), uc.mem_read(ext["s12_ram"], 1)[0]

    opt_ok = (
        _uc_s12_btn(0, 0) == 1
        and _uc_s12_btn(0, 1) == 2
        and _uc_s12_btn(0, 2) == 0
        and _uc_s12_btn(1, 0) == 0
        and _uc_s12_btn(1, 1) == 0
        and _uc_s12_disp(0, 1)[1] > 10
        and _uc_s12_disp(1, 1) == (0, 0)
        and _uc_s12_fire(0, 2) == (2, 2)
        and _uc_s12_fire(1, 2) == (0, 0)
    )
    res.append((
        opt_ok,
        f"Unicorn NO-OPT 光控 S1/S2 开关验证: OFF=正常 S1/S2 循环+显示+触发, ON=强制归零+隐藏+阻断光控触发 ({opt_ok})",
    ))

    # --- Suite H: Factory Default (fdef) + 2-Button CLEAR + Boot Validator ---
    uc_fd = _new_uc(patched)
    uc_fd.mem_write(spec["settings_base"], b"\x01" * 15)
    uc_fd.mem_write(_GR16_RAM_ADDR, b"\x0B")
    uc_fd.reg_write(UC_ARM_REG_R0, spec["settings_base"])
    uc_fd.reg_write(UC_ARM_REG_R1, 0)
    uc_fd.reg_write(UC_ARM_REG_R2, 1)
    uc_fd.reg_write(UC_ARM_REG_SP, 0x20004000)
    uc_fd.emu_start(ext["fdef_addr"] | 1, ext["fdef_addr"] + 4, count=40)
    fdef_ok = (
        uc_fd.mem_read(spec["settings_base"] + 5, 1)[0] == 0x14
        and uc_fd.mem_read(flag_addr, 1)[0] == 0
        and uc_fd.mem_read(opt_addr, 2) == bytes(2)
        and uc_fd.mem_read(_GR16_RAM_ADDR, 1)[0] == 0
        and uc_fd.reg_read(UC_ARM_REG_R2) == 1
    )

    uc_cl = _new_uc(patched)
    uc_cl.mem_write(spec["settings_base"], b"\x01" * 15)
    uc_cl.mem_write(_GR16_RAM_ADDR, b"\x0F")
    uc_cl.mem_write(spec["sync_fn"], b"\x70\x47")
    clr_sync_hit = [False]
    uc_cl.hook_add(UC_HOOK_CODE, lambda u, a, _s, _d: clr_sync_hit.__setitem__(0, True) if a == spec["sync_fn"] else None)
    uc_cl.reg_write(UC_ARM_REG_R4, spec["settings_base"])
    uc_cl.reg_write(UC_ARM_REG_R0, 0)
    uc_cl.reg_write(UC_ARM_REG_SP, 0x20004000)
    uc_cl.emu_start(ext["clr_sync"] | 1, ext["clr_sync"] + 4, count=60)
    clr_ok = (
        clr_sync_hit[0]
        and uc_cl.mem_read(flag_addr, 1)[0] == 0
        and uc_cl.mem_read(opt_addr, 2) == bytes(2)
        and uc_cl.mem_read(_GR16_RAM_ADDR, 1)[0] == 0
    )
    res.append((
        fdef_ok and clr_ok and patched[_off(ext["boot_cnt"])] == 0x0F,
        f"Unicorn 出厂默认/CLEAR 复位验证: fdef={fdef_ok}, CLEAR={clr_ok}, boot_cnt=15",
    ))

    # --- Helper functions for UI / 1/1024 / 1.1/1 ---
    def _uc_rf(site: int, stop_pc: int, val: int, init_od: int = 0) -> tuple[int, int]:
        uc = _new_uc(patched)
        uc.mem_write(_OD11_FLAG_ADDR, bytes([init_od]))
        hw_str = struct.unpack_from("<H", orig_disk, _off(site + 2))[0]
        rn = (hw_str >> 3) & 7
        rm = (hw_str >> 6) & 7
        uc.reg_write(UC_ARM_REG_R0 + rn, 0x20003100)
        uc.reg_write(UC_ARM_REG_R0 + rm, 0)
        uc.reg_write(UC_ARM_REG_R2, val)
        uc.mem_write(0x20003100, b"\xAA")
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc.reg_write(UC_ARM_REG_LR, 0x08000001)
        if not od_on:
            uc.hook_add(UC_HOOK_CODE, lambda u, a, _s, _d: None if site <= a < site + 14 else u.emu_stop())
        uc.emu_start(site | 1, stop_pc, count=80)
        return uc.mem_read(0x20003100, 1)[0], uc.mem_read(_OD11_FLAG_ADDR, 1)[0]

    def _uc_sml_chk(img: bytes, pwr: int, od_flag: int = 0) -> bytes:
        uc = _new_uc(img)
        uc.mem_write(_OD11_FLAG_ADDR, bytes([od_flag]))
        uc.mem_write(fb_addr, b"\x00" * 2016)
        uc.reg_write(UC_ARM_REG_R0, 4)
        uc.reg_write(UC_ARM_REG_R1, 0x30)
        uc.reg_write(UC_ARM_REG_R2, pwr)
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc.reg_write(UC_ARM_REG_LR, 0x08000001)
        uc.emu_start(sites["sml_site"] | 1, 0x08000000, count=80000)
        return bytes(uc.mem_read(fb_addr, 2016))

    def _uc_big_hook(img: bytes, hook_site: int, is_r1: bool, hret: int, pwr: int, od_flag: int = 0) -> tuple[bytes, int, int, int]:
        uc = _new_uc(img)
        uc.mem_write(_OD11_FLAG_ADDR, bytes([od_flag]))
        uc.mem_write(fb_addr, b"\x00" * 2016)
        sp = 0x20003FD0
        uc.mem_write(sp + 0x0C, struct.pack("<I", 4))
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_R4, 0x1E)
        uc.reg_write(UC_ARM_REG_R1 if is_r1 else UC_ARM_REG_R0, pwr)
        uc.reg_write(UC_ARM_REG_LR, 0x08000001)
        target = _dec_bl(img, hook_site)
        assert target is not None
        direct_render = (od_on and pwr == 0 and od_flag == 1) or (p1024_on and 0x50 < pwr < 0xFF)
        stop = hret if direct_render else 0x08000000
        uc.emu_start(target | 1, stop, count=120000)
        return (
            bytes(uc.mem_read(fb_addr, 2016)),
            uc.reg_read(UC_ARM_REG_PC),
            uc.reg_read(UC_ARM_REG_R0),
            uc.reg_read(UC_ARM_REG_R4),
        )

    # --- Suite I: UI Redesign (KEY=0 vs KEY=1 / KEY=2) & 主屏渲染器 ---
    hc = sites["hc"]
    stop_pc = hc + 0x1A
    extra_ram = {}
    for k in (hc - 2, hc + 0xA, hc + 0x12):
        hw = struct.unpack_from("<H", orig_disk, _off(k))[0]
        if (hw & 0xF800) == 0x4800:
            lit = ((k + 4) & ~3) + ((hw & 0xFF) << 2)
            va = struct.unpack_from("<I", orig_disk, _off(lit))[0]
            if 0x20000000 <= va < 0x20003000:
                extra_ram[va] = 1 if k == hc - 2 else 0

    def _render_ui(img: bytes, flag_val: int, atk_flag: int = 0) -> bytes:
        uc = _new_uc(img)
        uc.mem_write(fb_addr, b"\x00" * 2016)
        for va, bval in extra_ram.items():
            uc.mem_write(va, bytes([bval]))
        uc.mem_write(flag_addr, bytes([flag_val]))
        uc.mem_write(_AR_ATK_FLAG, bytes([atk_flag]))
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc.reg_write(UC_ARM_REG_LR, (hc - 2) | 1)
        uc.emu_start(sites["oncam_fn"] | 1, (hc - 2), count=150000)
        uc.reg_write(UC_ARM_REG_LR, stop_pc | 1)
        uc.emu_start((hc - 2) | 1, stop_pc, count=50000)
        return bytes(uc.mem_read(fb_addr, 2016))

    p2_off = fb_page2 - fb_addr
    if ui_on:
        fb_orig = _render_ui(orig_disk, 0)
        fb_off0 = _render_ui(patched, 0)
        fb_key1 = _render_ui(patched, KEY_FLAG_ON_VALUE)
        fb_key2 = _render_ui(patched, KEY_FLAG_AR_VALUE) if ar_on else fb_key1
        diff_pages = [p for p in range(12) if fb_off0[p * 168 : (p + 1) * 168] != fb_key1[p * 168 : (p + 1) * 168]]
        has_pill = fb_key1[p2_off + 137 : p2_off + 137 + len(_KEY_PILL_BITMAP)] == _KEY_PILL_BITMAP
        has_rule = (fb_key1[p2_off + 2] & 0x38) == 0x38 and all(
            (fb_key1[p2_off + x] & 0x10) == 0x10 for x in range(3, 137)
        )
        ui_ok = (fb_off0 == fb_orig) and (fb_key2 == fb_key1) and (diff_pages == [2]) and has_pill and has_rule
        res.append((
            ui_ok,
            f"Unicorn UI 增强像素验证: KEY=0 == 原版, KEY=1/2 仅改动 page={diff_pages}, 分隔线={has_rule}, [KEY]胶囊={has_pill}",
        ))
    else:
        hook_o = _off(sites["ui_hook_site"])
        if ar_on:
            fb_orig = _render_ui(orig_disk, 0, atk_flag=0)
            fb_noatk = _render_ui(patched, KEY_FLAG_AR_VALUE, atk_flag=0)
            res.append((fb_noatk == fb_orig, "ui_redesign=False + anti_replay=True: 无告警时主屏 100% 维持原版像素"))
        else:
            ui_untouched = bytes(patched[hook_o : hook_o + 4]) == bytes(orig_disk[hook_o : hook_o + 4])
            res.append((ui_untouched, "ui_redesign=False: 主屏 ui_hook_site 保持原版 BL 未改动"))

    # --- Suite J: 1/1024 全模式解锁 (On-Cam M / Slave RX / Master TX / ALL / RPT + 修复余数显示) ---
    if p1024_on:
        res.append(hss_speedlite.verify_dotmatrix(patched, orig_disk, BASE, sites, _new_uc))
        t101 = struct.unpack_from("<101H", patched, _off(sites["t101"]))
        dual_ok = True
        if sites["ma2_sites"]:
            t101_r1 = struct.unpack_from("<101H", patched, _off(sites["t101"]) + 202)
            dual_ok = (
                all(t101_r1[i] <= t101_r1[i + 1] for i in range(100))
                and t101_r1[0] >= 30
                and all(patched[_off(aa2)] == 0xCA for aa2 in sites["ma2_sites"])
            )
        lut_ok = (
            all(bytes(patched[_off(la) : _off(la) + 4]) == struct.pack("<I", sites["t101"]) for la in sites["r81"])
            and all(bytes(patched[_off(la) : _off(la) + 4]) == struct.pack("<I", sites["t101b"]) for la in sites["r81b"])
            and all(patched[_off(a50)] == 0x64 for a50 in sites["m50_sites"])
            and all(t101[i] <= t101[i + 1] for i in range(100))
            and t101[0] >= 30
            and t101[10] <= t101[20] < t101[100]
            and t101[100] == sites["oem_top"]
            and dual_ok
        )
        res.append((
            lut_ok,
            f"Unicorn/LUT 脉宽表校验: 1/1024={t101[0]}us <= 1/512={t101[10]}us <= 1/256={t101[20]}us < 1/1={t101[100]}us",
        ))

        def _uc_step(direction: int, pwr: int, step_sz: int, init_od: int = 0) -> tuple[int, int]:
            uc = _new_uc(patched)
            uc.mem_write(_OD11_FLAG_ADDR, bytes([init_od]))
            uc.reg_write(UC_ARM_REG_R0, direction)
            uc.reg_write(UC_ARM_REG_R1, pwr)
            uc.reg_write(UC_ARM_REG_R2, step_sz)
            uc.reg_write(UC_ARM_REG_SP, 0x20004000)
            uc.reg_write(UC_ARM_REG_LR, 0x08000001)
            uc.emu_start(sites["step_start"] | 1, 0x08000000, count=2000)
            return uc.reg_read(UC_ARM_REG_R0), uc.mem_read(_OD11_FLAG_ADDR, 1)[0]

        def _uc_rpt(direction: int, pwr: int) -> int:
            uc = _new_uc(patched)
            uc.reg_write(UC_ARM_REG_R0, direction)
            uc.reg_write(UC_ARM_REG_R1, pwr)
            uc.reg_write(UC_ARM_REG_SP, 0x20004000)
            uc.reg_write(UC_ARM_REG_LR, 0x08000001)
            uc.emu_start(ext["rpt_step"] | 1, 0x08000000, count=200)
            return uc.reg_read(UC_ARM_REG_R0)

        stops_1_3 = [0, 3, 7, 10, 13, 17, 20, 23, 27, 30, 33, 37, 40, 43, 47, 50,
                     53, 57, 60, 63, 67, 70, 73, 77, 80, 83, 87, 90, 93, 97, 100]
        seq_up = [0]
        cur_p = 0
        for _ in range(30):
            cur_p, _ = _uc_step(1, cur_p, 3)
            seq_up.append(cur_p)
        seq_dn = [cur_p]
        for _ in range(30):
            cur_p, _ = _uc_step(0, cur_p, 3)
            seq_dn.append(cur_p)
        rpt_ok = (
            _uc_rpt(1, 0x50) == 0x5A
            and _uc_rpt(1, 0x5A) == 0x64
            and _uc_rpt(1, 0x64) == 0x64
            and _uc_rpt(0, 0x64) == 0x5A
            and _uc_rpt(0, 0x5A) == 0x50
            and _uc_rpt(0, 0x14) == 0x14
            and _uc_rpt(1, 0xFF) == 0xFF
            and _uc_rpt(0, 0xFF) == 0x64
        )
        step_ok = (
            seq_up == stops_1_3
            and seq_dn == list(reversed(stops_1_3))
            and _uc_step(1, 0x64, 1)[0] == 0x64
            and _uc_step(0, 0x64, 10)[0] == 0x5A
            and _uc_step(1, 0xFF, 3)[0] == 0xFF
            and rpt_ok
        )
        res.append((
            step_ok,
            f"Unicorn step_fn / rpt_step 全档位验证: 0.3EV 31档往返 + 0.1/1.0EV + RPT 1/4..1/1024={rpt_ok}",
        ))

        rf0, rf1 = sites["rf_sites"]
        rf_pairs = ((rf0, sites["rf0_exit"] if od_on else rf0 + 14), (rf1, rf1 + 14))
        rf_ok = all(
            _uc_rf(s, stp, 0x5A)[0] == 0x5A
            and _uc_rf(s, stp, 0x64)[0] == 0x64
            and _uc_rf(s, stp, 0x65)[0] == 0x64
            and _uc_rf(s, stp, 0xFF)[0] == 0xFF
            for s, stp in rf_pairs
        )
        fl0 = sites["fl0"]
        fl_lits: list[int] = []
        for k in range(fl0 - 16, fl0, 2):
            hw = struct.unpack_from("<H", patched, _off(k))[0]
            if (hw & 0xF800) == 0x4800:
                va = struct.unpack_from("<I", patched, _off(((k + 4) & ~3) + ((hw & 0xFF) << 2)))[0]
                if 0x20000000 <= va < 0x20003000:
                    fl_lits.append(va)

        def _uc_fl(v1: int, v2: int) -> list[int]:
            uc = _new_uc(patched)
            for va, vv in zip(fl_lits, (v1, v2)):
                uc.mem_write(va, bytes([vv]))
            uc.reg_write(UC_ARM_REG_SP, 0x20004000)
            uc.emu_start((fl0 - 16) | 1, fl0 + 8, count=30)
            return [uc.mem_read(va, 1)[0] for va in fl_lits]

        fl_exec_ok = (
            len(fl_lits) == 2
            and _uc_fl(0x5A, 0x5A) == [0x5A, 0x5A]
            and _uc_fl(0x64, 0x64) == [0x64, 0x64]
            and _uc_fl(0x65, 0x65) == [0x64, 0x64]
        )
        uc_cam = _new_uc(patched)
        uc_cam.reg_write(UC_ARM_REG_R0, 0x65)
        uc_cam.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc_cam.emu_start(sites["cam_site"] | 1, sites["cam_site"] + 6, count=10)
        cam_ok = uc_cam.reg_read(UC_ARM_REG_R0) == 0x64 and fl_exec_ok
        res.append((
            rf_ok and cam_ok,
            f"Unicorn 2.4G Slave RX 0xA9 / Flash / 热靴 1/1024 边界校验: RF={rf_ok}, FL={fl_exec_ok}, CAM={cam_ok}",
        ))

        # 像素验证：重点断言 bigM & bigR (Slave RX) 1/512+0.3 与 1/1024+0.3 绝不再被清零为 +0.0!
        fb_s_50_p = _uc_sml_chk(patched, 0x50, 0)
        fb_s_50_o = _uc_sml_chk(orig_disk, 0x50, 0)
        fb_s_512 = _uc_sml_chk(patched, 0x5A, 0)
        fb_s_1024 = _uc_sml_chk(patched, 0x64, 0)
        fb_s_1024_3 = _uc_sml_chk(patched, 0x61, 0)
        fb_s_1024_7 = _uc_sml_chk(patched, 0x5D, 0)
        c_s512 = _nonempty_cols(fb_s_512)
        c_s1024 = _nonempty_cols(fb_s_1024)
        c_s1024_3 = _nonempty_cols(fb_s_1024_3)
        sml_ok = (
            fb_s_50_p == fb_s_50_o
            and (83 not in c_s1024_3)
            and len(c_s1024_3) > len(c_s1024) > len(c_s512) > 15
            and fb_s_1024_3 != fb_s_1024_7
        )

        big_ok = True
        rem_diff_ok = True
        for bm_a, bm_r1, bm_hr, _ in sites["big_sites"]:
            _fb_50, _pc_50, r0_50, _ = _uc_big_hook(patched, bm_a, bm_r1, bm_hr, 0x50, 0)
            fb_512, pc_512, _, _ = _uc_big_hook(patched, bm_a, bm_r1, bm_hr, 0x5A, 0)
            fb_512_3, _, _, _ = _uc_big_hook(patched, bm_a, bm_r1, bm_hr, 0x57, 0)
            fb_512_7, _, _, _ = _uc_big_hook(patched, bm_a, bm_r1, bm_hr, 0x53, 0)
            fb_1024, pc_1024, _, _ = _uc_big_hook(patched, bm_a, bm_r1, bm_hr, 0x64, 0)
            fb_1024_3, pc_1024_3, _, _ = _uc_big_hook(patched, bm_a, bm_r1, bm_hr, 0x61, 0)
            fb_1024_7, _, _, _ = _uc_big_hook(patched, bm_a, bm_r1, bm_hr, 0x5D, 0)
            cb_512 = _nonempty_cols(fb_512)
            cb_1024 = _nonempty_cols(fb_1024)
            cb_1024_3 = _nonempty_cols(fb_1024_3)
            if fb_512_3 == fb_512_7 or fb_1024_3 == fb_1024_7:
                rem_diff_ok = False
            if not (
                r0_50 == 0
                and pc_512 == bm_hr
                and pc_1024 == bm_hr
                and pc_1024_3 == bm_hr
                and len(cb_1024_3) > len(cb_1024) > len(cb_512) >= 25
                and all(x not in cb_1024_3 for x in (0x1E + 50, 0x1E + 51))
                and max(cb_1024_3) <= 0x1E + 84
            ):
                big_ok = False
        res.append((
            sml_ok and big_ok and rem_diff_ok,
            f"Unicorn 点阵功率渲染验证: sml={sml_ok}, bigM/Slave(bigR)={big_ok}, +0.3/+0.7余数互异={rem_diff_ok}",
        ))
    else:
        cam_untouched = patched[_off(sites["cam_site"])] == 0x50
        res.append((cam_untouched, "unlock_1024=False: 功率下限保持原版 1/256 (0x50)"))

    # --- Suite K: 1.1/1 全模式压榨档 + ALL 联调 + 2.4G TX/RX 0xFE 互联 ---
    def _uc_vcomp(img: bytes, pulse_us: int, cap_adc: int, nom_adc: int = 495) -> int:
        uc = _new_uc(img)
        uc.reg_write(UC_ARM_REG_R0, pulse_us)
        uc.reg_write(UC_ARM_REG_R1, cap_adc)
        uc.reg_write(UC_ARM_REG_R2, nom_adc)
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc.reg_write(UC_ARM_REG_LR, 0x08000001)
        uc.emu_start(sites["vcomp_fn"] | 1, 0x08000000, count=2000)
        return uc.reg_read(UC_ARM_REG_R0)

    def _uc_step_all(direction: int, step_sz: int, modes: list[int], pwrs: list[int], init_od: int = 0) -> tuple[list[int], int]:
        uc = _new_uc(patched)
        uc.mem_write(_OD11_FLAG_ADDR, bytes([init_od]))
        uc.mem_write(ext["sa_gmode"], bytes(modes))
        uc.mem_write(ext["sa_gpwr"], bytes(pwrs))
        uc.reg_write(UC_ARM_REG_R0, direction)
        uc.reg_write(UC_ARM_REG_R1, step_sz)
        uc.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc.reg_write(UC_ARM_REG_LR, 0x08000001)
        uc.emu_start(ext["step_all"] | 1, 0x08000000, count=4000)
        return list(uc.mem_read(ext["sa_gpwr"], 4)), uc.mem_read(_OD11_FLAG_ADDR, 1)[0]

    oem_top = sites["oem_top"]
    od_us = sites["overdrive_us"]
    t101_orig = struct.unpack_from("<101H", orig_disk, _off(sites["t101"]))
    t101_pat = struct.unpack_from("<101H", patched, _off(sites["t101"]))
    vcomp_val = struct.unpack_from("<I", patched, _off(sites["vcomp_lit"]))[0]

    # 开机 boot_tramp 清零保留 SRAM (OD11 & GR16; 启用抗重放时全清 64 B 0x200000C0..0x200000FF)
    uc_boot = _new_uc(patched)
    if ar_on:
        uc_boot.mem_write(_AR_LAST_CTR, b"\xAA" * 64)
    else:
        uc_boot.mem_write(_OD11_FLAG_ADDR, b"\xAA\xBB")
    uc_boot.reg_write(UC_ARM_REG_SP, 0x20004000)
    main_even = sites["main_fn"] & ~1
    uc_boot.emu_start(0x080030C8 | 1, main_even, count=300)
    if ar_on:
        boot_ok = (
            uc_boot.reg_read(UC_ARM_REG_PC) == main_even
            and bytes(uc_boot.mem_read(_AR_LAST_CTR, 64)) == b"\x00" * 64
        )
    else:
        boot_ok = (
            uc_boot.reg_read(UC_ARM_REG_PC) == main_even
            and bytes(uc_boot.mem_read(_OD11_FLAG_ADDR, 2)) == b"\x00\x00"
        )

    if od_on:
        ratio = od_us / oem_top
        # 1) step_fn 往返
        uc_st = _new_uc(patched)

        def _step_go(direction: int, pwr: int, step_sz: int) -> tuple[int, int]:
            uc_st.reg_write(UC_ARM_REG_R0, direction)
            uc_st.reg_write(UC_ARM_REG_R1, pwr)
            uc_st.reg_write(UC_ARM_REG_R2, step_sz)
            uc_st.reg_write(UC_ARM_REG_SP, 0x20004000)
            uc_st.reg_write(UC_ARM_REG_LR, 0x08000001)
            uc_st.emu_start(sites["step_start"] | 1, 0x08000000, count=2000)
            return uc_st.reg_read(UC_ARM_REG_R0), uc_st.mem_read(_OD11_FLAG_ADDR, 1)[0]

        rt_ok = True
        for start_p, step_s in ((0x01, 1), (0x03, 3), (0x0A, 10)):
            uc_st.mem_write(_OD11_FLAG_ADDR, b"\x00")
            s1 = _step_go(0, start_p, step_s)
            s2 = _step_go(0, s1[0], step_s)
            s3 = _step_go(0, s2[0], step_s)
            s4 = _step_go(1, s3[0], step_s)
            s5 = _step_go(1, s4[0], step_s)
            if not (s1 == (0, 0) and s2 == (0, 1) and s3 == (0, 1) and s4 == (0, 0) and s5 == (start_p, 0)):
                rt_ok = False

        # 2) step_all (ALL 组联调 1/1024 + 1/1 <-> 1.1/1 + 保比例)
        sa_ok = (
            _uc_step_all(0, 10, [1, 1, 0, 0], [0x0A, 0x0A, 0, 0], 0) == ([0, 0, 0, 0], 0)   # -> 1/1 (不跳过!)
            and _uc_step_all(0, 10, [1, 1, 0, 0], [0, 0, 0, 0], 0) == ([0, 0, 0, 0], 1)     # 1/1 -> 1.1/1!
            and _uc_step_all(1, 10, [1, 1, 0, 0], [0, 0, 0, 0], 1) == ([0, 0, 0, 0], 0)     # 1.1/1 -> 1/1!
            and _uc_step_all(0, 10, [1, 1, 0, 0], [0, 0x14, 0, 0], 0) == ([0, 0x14, 0, 0], 0)  # 混合比例停在 1/1!
            and _uc_step_all(1, 10, [1, 1, 0, 0], [0x50, 0x50, 0, 0], 0) == ([0x5A if p1024_on else 0x50, 0x5A if p1024_on else 0x50, 0, 0], 0)
            and _uc_step_all(1, 10, [1, 1, 0, 0], [max_idx, max_idx, 0, 0], 0) == ([max_idx, max_idx, 0, 0], 0)
        )

        # 3) RF 0xA9 Slave RX: 0xFE -> (0x00, OD=1) 1.1/1! 0x00..max_idx -> OD=0! 0xFF -> 保留 OD!
        rf0, rf1 = sites["rf_sites"]
        rf_fe_ok = (
            _uc_rf(rf0, sites["rf0_exit"], 0xFE, init_od=0) == (0x00, 1)
            and _uc_rf(rf0, sites["rf0_exit"], 0x00, init_od=1) == (0x00, 0)
            and _uc_rf(rf0, sites["rf0_exit"], 0x0A, init_od=1) == (0x0A, 0)
            and _uc_rf(rf0, sites["rf0_exit"], 0x64, init_od=1) == (max_idx, 0)
            and _uc_rf(rf0, sites["rf0_exit"], 0xFF, init_od=1) == (0xFF, 1)
            # rf1 (cmd=0xBD RPT/副通道) 收到普通功率时绝不能清零主通道 OD11!
            and _uc_rf(rf1, rf1 + 14, 0x28, init_od=1) == (0x28, 1)
            and _uc_rf(rf1, rf1 + 14, 0x64, init_od=1) == (max_idx, 1)
        )

        # 4) Master TX rf_tx_a9 + tx_diff: 1.1/1 发送 0xFE，1/1 发送 0x00，diff-sync 感知 1/1 <-> 1.1/1 切换!
        def _uc_tx_a9(cmd: int, val: int, od_f: int) -> int:
            uc = _new_uc(patched)
            uc.mem_write(_OD11_FLAG_ADDR, bytes([od_f]))
            uc.reg_write(UC_ARM_REG_R1, cmd)
            uc.reg_write(UC_ARM_REG_R2, val)
            uc.reg_write(UC_ARM_REG_R3, 0x20003500)
            uc.reg_write(UC_ARM_REG_SP, 0x20004000)
            uc.emu_start((ext["rf_tx_a9"] + 0x10) | 1, ext["rf_tx_a9"] + 0x14, count=60)
            return uc.mem_read(0x20003503, 1)[0]

        def _uc_tx_diff_st(val: int, od_f: int) -> int:
            uc = _new_uc(patched)
            uc.mem_write(_OD11_FLAG_ADDR, bytes([od_f]))
            uc.reg_write(UC_ARM_REG_R0, 0x20003500)
            uc.reg_write(UC_ARM_REG_R1, val)
            uc.reg_write(UC_ARM_REG_R4, 0)
            uc.reg_write(UC_ARM_REG_SP, 0x20004000)
            uc.emu_start(ext["tx_diff_st_site"] | 1, ext["tx_diff_st_site"] + 4, count=60)
            return uc.mem_read(0x20003500 + ext["tx_cache_off"], 1)[0]

        tx_fe_ok = (
            _uc_tx_a9(0xBC, 0x00, 1) == 0xFE
            and _uc_tx_a9(0xBC, 0x00, 0) == 0x00
            and _uc_tx_a9(0xBC, 0x64, 1) == 0x64
            and _uc_tx_a9(0xB9, 0x00, 1) == 0x00
            and _uc_tx_diff_st(0x00, 1) == 0xFE
            and _uc_tx_diff_st(0x00, 0) == 0x00
        )

        # 5) Twin LUT (Slave RX 0xD5 触发) + FLASH_TRIG (机顶/光控/主控触发) + vcomp + 显示
        lut_base = sites["t101"] if p1024_on else (
            sites["t101"] + 40 if (len(sites["canon_caves"]) < 2 and ui_on) else sites["t81"]
        )
        lut_hook_ok = True
        for kind_t, addr, _sz in sites["twin_hooks"]:
            for inv_i, od_f, want in (
                (max_idx, 0, oem_top),
                (max_idx, 1, od_us),
                (max_idx - 1, 1, t101_orig[99]),
                (0, 0, t101_orig[0] if p1024_on else t101_orig[20]),
            ):
                uc_l = _new_uc(patched)
                uc_l.mem_write(_OD11_FLAG_ADDR, bytes([od_f]))
                uc_l.reg_write(UC_ARM_REG_R0, inv_i)
                if kind_t == "v1c":
                    uc_l.reg_write(UC_ARM_REG_R1, 0)
                uc_l.reg_write(UC_ARM_REG_SP, 0x20004000)
                uc_l.reg_write(UC_ARM_REG_LR, 0x08000001)
                uc_l.emu_start(addr | 1, 0x08000000, count=80)
                if uc_l.reg_read(UC_ARM_REG_R0) != want:
                    lut_hook_ok = False

        trig = sites["trig_info"]
        tk = trig["kind"]
        if tk == "canon":
            ta = trig["addr"]
            for inv_i, od_f, want in ((max_idx, 0, oem_top), (max_idx, 1, od_us)):
                uc_t = _new_uc(patched)
                uc_t.mem_write(_OD11_FLAG_ADDR, bytes([od_f]))
                uc_t.reg_write(UC_ARM_REG_R0, 0x20003200)
                uc_t.reg_write(UC_ARM_REG_R1, lut_base)
                uc_t.reg_write(UC_ARM_REG_R2, inv_i)
                uc_t.reg_write(UC_ARM_REG_R3, max_idx)
                uc_t.reg_write(UC_ARM_REG_SP, 0x20004000)
                uc_t.emu_start(ta | 1, ta + 6, count=60)
                if uc_t.reg_read(UC_ARM_REG_R0) != want:
                    lut_hook_ok = False
        elif tk == "nikon":
            ta = trig["addr"]
            for inv_i, od_f, want in ((max_idx, 0, oem_top), (max_idx, 1, od_us)):
                uc_t = _new_uc(patched)
                uc_t.mem_write(_OD11_FLAG_ADDR, bytes([od_f]))
                uc_t.reg_write(UC_ARM_REG_R1, inv_i)
                uc_t.reg_write(UC_ARM_REG_R2, lut_base)
                uc_t.reg_write(UC_ARM_REG_SP, 0x20004000)
                uc_t.emu_start(ta | 1, ta + 4, count=60)
                if uc_t.reg_read(UC_ARM_REG_R0) != want:
                    lut_hook_ok = False
        else:
            ma, mreg, m_len = trig["m_addr"], trig["m_reg"], (6 if trig["m_kind"] == "m6_v1p" else 4)
            ra, rreg = trig["rpt_addr"], trig["rpt_reg"]
            for site_t, reg_n, end_off in ((ma, mreg, m_len), (ra, rreg, 4)):
                reg_id = {"r0": UC_ARM_REG_R0, "r1": UC_ARM_REG_R1, "r2": UC_ARM_REG_R2}[reg_n]
                for inv_i, od_f, want in ((max_idx, 0, oem_top), (max_idx, 1, od_us)):
                    uc_t = _new_uc(patched)
                    uc_t.mem_write(_OD11_FLAG_ADDR, bytes([od_f]))
                    uc_t.reg_write(reg_id, inv_i)
                    if m_len == 6 and site_t == ma:
                        uc_t.reg_write(UC_ARM_REG_R7, 0x20003200)
                    uc_t.reg_write(UC_ARM_REG_SP, 0x20004000)
                    uc_t.emu_start(site_t | 1, site_t + end_off, count=60)
                    if uc_t.reg_read(UC_ARM_REG_R0) != want:
                        lut_hook_ok = False

        hw_safe_ok = (vcomp_val == 5500 and t101_pat == t101_orig and 1.5 <= ratio <= 1.7)
        vcomp_ok = (
            _uc_vcomp(orig_disk, od_us, 420) == 5500
            and _uc_vcomp(patched, oem_top, 420) == 5500
            and _uc_vcomp(patched, od_us, 420) == od_us
            and _uc_vcomp(patched, od_us, 495) == od_us
        )
        fb_s0_oem = _uc_sml_chk(patched, 0x00, 0)
        fb_s0_orig = _uc_sml_chk(orig_disk, 0x00, 0)
        fb_s0_od = _uc_sml_chk(patched, 0x00, 1)
        od_sml_ok = (fb_s0_oem == fb_s0_orig) and (fb_s0_od != fb_s0_orig) and (len(_nonempty_cols(fb_s0_od)) == 19)
        od_big_ok = True
        for bm_a, bm_r1, bm_hr, _ in sites["big_sites"]:
            _, _, r0_o, _ = _uc_big_hook(patched, bm_a, bm_r1, bm_hr, 0x00, od_flag=0)
            fb_b0, pc_b0, _, r4_b0 = _uc_big_hook(patched, bm_a, bm_r1, bm_hr, 0x00, od_flag=1)
            if not (r0_o == 0x50 and pc_b0 == bm_hr and r4_b0 == 0x1E and len(_nonempty_cols(fb_b0)) == 22):
                od_big_ok = False

        res.append((
            hw_safe_ok and boot_ok and rt_ok and sa_ok and rf_fe_ok and tx_fe_ok and lut_hook_ok and vcomp_ok and od_sml_ok and od_big_ok,
            f"Unicorn 全模式 1.1/1 压榨档验证 ({oem_top}->{od_us}us, {ratio:.2f}x): "
            f"[boot={boot_ok}, rt={rt_ok}, all={sa_ok}, rf_0xFE={rf_fe_ok}, tx_0xFE={tx_fe_ok}, lut={lut_hook_ok}, vcomp={vcomp_ok}, sml={od_sml_ok}, big={od_big_ok}]",
        ))
    else:
        vcomp_untouched = bytes(patched[_off(sites["vcomp_check"]) : _off(sites["vcomp_check"]) + 4]) == bytes(
            orig_disk[_off(sites["vcomp_check"]) : _off(sites["vcomp_check"]) + 4]
        )
        t101_untouched = t101_pat == t101_orig and vcomp_val == 5500
        sa_ok_nood = True
        if p1024_on:
            sa_ok_nood = _uc_step_all(1, 10, [1, 1, 0, 0], [0x50, 0x50, 0, 0], 0)[0][:2] == [0x5A, 0x5A]
        res.append((
            boot_ok and vcomp_untouched and t101_untouched and sa_ok_nood,
            f"overdrive_11=False: 1/1 维持原版 {oem_top}us / vcomp=5500 / boot={boot_ok} / step_all={sa_ok_nood}",
        ))

    # --- Suite L: 三层抗重放全链路 Unicorn 验证 (cc2500_init/guard/0x1A/频偏/SPECK-64/128 12B RX+TX/ATK 徽章) ---
    if ar_on:
        ar = _discover_antireplay_sites(orig_disk, spec, sites, ext)
        ftab = ar["ftab"]
        wreg = spec["write_reg"]
        wcmd = spec["write_cmd"]
        dly = spec["delay_us"]

        # L1) cc2500_init 47 寄存器 + write_reg 硬件保护 + 0x1A 盲闪封堵 + TX 等待 0x78(960us)
        uc_i = _new_uc(patched)
        uc_i.mem_write(wreg, b"\x70\x47")
        init_rec: list[tuple[int, int]] = []
        uc_i.hook_add(
            UC_HOOK_CODE,
            lambda u, a, _s, _d: init_rec.append((u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1))) if a == wreg else None,
        )
        uc_i.reg_write(UC_ARM_REG_R4, 1)
        uc_i.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc_i.emu_start(ar["init_s"] | 1, ar["init_e"], count=20000)
        init47_ok = (
            init_rec == [(i, ar["init_reg_vals"][i]) for i in range(47)]
            and uc_i.reg_read(UC_ARM_REG_R4) == 1
        )

        def _uc_wreg_guard(key_mode: int, reg: int, val: int) -> tuple[int, int, int]:
            uc_g = _new_uc(patched)
            uc_g.mem_write(flag_addr, bytes([key_mode]))
            uc_g.mem_write(ar["wburst"], b"\x70\x47")
            rec: list[tuple[int, int, int]] = []

            def _hk(u, a, _s, _d):
                if a == ar["wburst"]:
                    r1_ptr = u.reg_read(UC_ARM_REG_R1)
                    rec.append((u.reg_read(UC_ARM_REG_R0), u.mem_read(r1_ptr, 1)[0], u.reg_read(UC_ARM_REG_R2)))

            uc_g.hook_add(UC_HOOK_CODE, _hk)
            uc_g.reg_write(UC_ARM_REG_R0, reg)
            uc_g.reg_write(UC_ARM_REG_R1, val)
            uc_g.reg_write(UC_ARM_REG_SP, 0x20004000)
            uc_g.reg_write(UC_ARM_REG_LR, 0x08000001)
            uc_g.emu_start(wreg | 1, 0x08000000, count=200)
            return rec[0] if rec else (-1, -1, -1)

        guard_ok = (
            _uc_wreg_guard(2, 6, 1) == (6, 12, 1)
            and _uc_wreg_guard(2, 6, 4) == (6, 12, 1)
            and _uc_wreg_guard(2, 8, 0x00) == (8, 0x40, 1)
            and _uc_wreg_guard(2, 8, 0x05) == (8, 0x45, 1)
            and _uc_wreg_guard(2, 4, 0xAB) == (4, 0xAB, 1)
            and _uc_wreg_guard(1, 6, 4) == (6, 4, 1)
            and _uc_wreg_guard(1, 8, 0x00) == (8, 0x00, 1)
            and _uc_wreg_guard(0, 6, 1) == (6, 1, 1)
        )

        def _uc_chk1a(key_mode: int, pkt_b0: int) -> int:
            uc_c = _new_uc(patched)
            uc_c.mem_write(flag_addr, bytes([key_mode]))
            uc_c.mem_write(0x20003380, bytes([pkt_b0]))
            base_reg = UC_ARM_REG_R5 if ar["chk1a_ldrb"] == 0x7828 else UC_ARM_REG_R4
            uc_c.reg_write(base_reg, 0x20003380)
            uc_c.reg_write(UC_ARM_REG_SP, 0x20004000)
            uc_c.emu_start(ar["chk1a_site"] | 1, ar["chk1a_site"] + 4, count=60)
            return (uc_c.reg_read(UC_ARM_REG_CPSR) >> 30) & 1

        chk1a_ok = (
            _uc_chk1a(0, 0x1A) == 1
            and _uc_chk1a(1, 0x1A) == 1
            and _uc_chk1a(2, 0x1A) == 0
            and _uc_chk1a(0, 0xD5) == 0
        )
        tx78_ok = patched[_off(ar["tx4b_site"])] == 0x78
        res.append((
            init47_ok and guard_ok and chk1a_ok and tx78_ok,
            f"Unicorn 抗重放 CC2500 物理层防线校验: init47={init47_ok}, wreg_guard(PKTLEN=12/WHITE=1)={guard_ok}, "
            f"0x1A封堵={chk1a_ok}, TX_960us={tx78_ok}",
        ))

        # L2) cc2500_set_channel 密钥频偏验证 (CH 1 / 7 / 32)
        def _uc_setch(key_mode: int, ch_idx: int) -> tuple[tuple[int, int, int], bool, int]:
            uc_s = _new_uc(patched)
            uc_s.mem_write(flag_addr, bytes([key_mode]))
            for stub in (wreg, wcmd, dly):
                uc_s.mem_write(stub, b"\x70\x47")
            wregs_s: dict[int, int] = {}
            scal_hit = [False]

            def _hks(u, a, _s, _d):
                if a == wreg:
                    wregs_s[u.reg_read(UC_ARM_REG_R0)] = u.reg_read(UC_ARM_REG_R1) & 0xFF
                elif a == wcmd and u.reg_read(UC_ARM_REG_R0) == 0x33:
                    scal_hit[0] = True

            uc_s.hook_add(UC_HOOK_CODE, _hks)
            uc_s.reg_write(UC_ARM_REG_R0, ch_idx)
            uc_s.reg_write(UC_ARM_REG_SP, 0x20004000)
            uc_s.reg_write(UC_ARM_REG_LR, 0x08000001)
            uc_s.emu_start(ar["setch"] | 1, 0x08000000, count=500)
            return (
                (wregs_s.get(13, -1), wregs_s.get(14, -1), wregs_s.get(15, -1)),
                scal_hit[0],
                uc_s.mem_read(_AR_CH_CACHE, 1)[0],
            )

        setch_ok = True
        for ci in (0, 6, 31):
            f2 = orig_disk[_off(ftab) + ci]
            f1 = orig_disk[_off(ftab) + 32 + ci]
            f0 = orig_disk[_off(ftab) + 64 + ci]
            want_off = antireplay.apply_cc2500_freq_offset(f2, f1, f0, key)
            r0 = _uc_setch(0, ci)
            r1 = _uc_setch(1, ci)
            r2 = _uc_setch(2, ci)
            if not (
                r0 == ((f2, f1, f0), True, ci)
                and r1 == ((f2, f1, f0), True, ci)
                and r2 == (want_off, True, ci)
                and want_off != (f2, f1, f0)
            ):
                setch_ok = False
        res.append((
            setch_ok,
            f"Unicorn 抗重放密钥频偏校验 (delta={antireplay.derive_cc2500_freq_delta(key)} LSB): CH1/CH7/CH32 OFF/ON=原版, ON+AR=合法微偏移 ({setch_ok})",
        ))

        # L3) 真实 SPECK-64/128 12B 空口帧 RX/TX 与 antireplay.py 跨端互通 + 重放/篡改/丢包/KeeLoq/多机位/盲闪拦截
        uc_ar = _new_uc(patched)
        uc_ar.mem_write(_AR_LAST_CTR, b"\x00" * 64)
        uc_ar.mem_write(spec["settings_base"] + 5, bytes([6, 5]))  # CH=7 (idx=6), ID=5
        uc_ar.mem_write(flag_addr, bytes([KEY_FLAG_AR_VALUE]))
        uc_ar.mem_write(ar["rburst"], b"\x70\x47")
        uc_ar.mem_write(ar["wburst"], b"\x70\x47")
        wire_state: dict[str, object] = {"rx_data": b"", "rx_calls": [], "tx_calls": []}

        def _hk_burst(u, a, _s, _d):
            if a == ar["rburst"]:
                r0, r1, r2 = u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_R2)
                raw_rx: bytes = wire_state["rx_data"]  # type: ignore[assignment]
                u.mem_write(r1, raw_rx[:r2])
                wire_state["rx_calls"].append((r0, r2))  # type: ignore[union-attr]
            elif a == ar["wburst"]:
                r0, r1, r2 = u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1), u.reg_read(UC_ARM_REG_R2)
                wire_state["tx_calls"].append((r0, bytes(u.mem_read(r1, r2))))  # type: ignore[union-attr]

        uc_ar.hook_add(UC_HOOK_CODE, _hk_burst)

        def _ar_rx(frame: bytes, key_mode: int = 2, dst: int = 0x20003301) -> tuple[bytes, int, list]:
            uc_ar.mem_write(flag_addr, bytes([key_mode]))
            uc_ar.mem_write(dst, b"\xAA\xBB\xCC\xDD")
            wire_state["rx_data"] = frame
            wire_state["rx_calls"] = []
            uc_ar.reg_write(UC_ARM_REG_R0, dst)
            uc_ar.reg_write(UC_ARM_REG_R1, 4)
            uc_ar.reg_write(UC_ARM_REG_SP, 0x20004000)
            uc_ar.reg_write(UC_ARM_REG_LR, 0x08000001)
            uc_ar.emu_start(ar["rfifo"] | 1, 0x08000000, count=50000)
            return bytes(uc_ar.mem_read(dst, 4)), uc_ar.mem_read(_AR_ATK_FLAG, 1)[0], list(wire_state["rx_calls"])  # type: ignore[arg-type]

        def _ar_tx(payload: bytes, key_mode: int = 2, src: int = 0x20003303) -> list:
            uc_ar.mem_write(flag_addr, bytes([key_mode]))
            uc_ar.mem_write(src, payload)
            wire_state["tx_calls"] = []
            uc_ar.reg_write(UC_ARM_REG_R0, src)
            uc_ar.reg_write(UC_ARM_REG_R1, len(payload))
            uc_ar.reg_write(UC_ARM_REG_SP, 0x20004000)
            uc_ar.reg_write(UC_ARM_REG_LR, 0x08000001)
            uc_ar.emu_start(ar["wfifo"] | 1, 0x08000000, count=50000)
            return list(wire_state["tx_calls"])  # type: ignore[arg-type]

        # 3a) 正常 12B 接收（非对齐目标地址 0x20003301）
        f_ok = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", ctr=10, tx_id=0, channel=7, rf_id=5)
        rx_ok_b, rx_ok_atk, rx_ok_c = _ar_rx(f_ok, key_mode=2)
        ar_rx_valid = (rx_ok_b == b"\xD5\x09\x00\x00" and rx_ok_atk == 0 and rx_ok_c == [(0xFF, 12)])
        # 3b) 原样重放 -> 全零丢弃 + ATK=1
        rx_rep_b, rx_rep_atk, _ = _ar_rx(f_ok, key_mode=2)
        ar_rx_replay = (rx_rep_b == b"\x00\x00\x00\x00" and rx_rep_atk == 1)
        # 3c) 1-bit 篡改 + 跨信道伪造 -> 全零丢弃 + ATK=1
        uc_ar.mem_write(_AR_ATK_FLAG, b"\x00")
        f_tamper = bytearray(antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", ctr=11, tx_id=0, channel=7, rf_id=5))
        f_tamper[0] ^= 0x01
        rx_tmp_b, rx_tmp_atk, _ = _ar_rx(bytes(f_tamper), key_mode=2)
        uc_ar.mem_write(_AR_ATK_FLAG, b"\x00")
        f_wch = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", ctr=12, tx_id=0, channel=8, rf_id=5)
        rx_wch_b, rx_wch_atk, _ = _ar_rx(f_wch, key_mode=2)
        ar_rx_tamper = (rx_tmp_b == b"\x00\x00\x00\x00" and rx_tmp_atk == 1 and rx_wch_b == b"\x00\x00\x00\x00" and rx_wch_atk == 1)
        # 3d) 丢包 2000 帧 (W=4096 内) -> 正常接受
        uc_ar.mem_write(_AR_ATK_FLAG, b"\x00")
        f_gap = antireplay.pack_secure_frame(key, b"\xA9\x0A\xD1\x64", ctr=2010, tx_id=0, channel=7, rf_id=5)
        rx_gap_b, rx_gap_atk, _ = _ar_rx(f_gap, key_mode=2)
        ar_rx_gap = (rx_gap_b == b"\xA9\x0A\xD1\x64" and rx_gap_atk == 0)
        # 3e) KeeLoq 双帧重同步 (超出 W=4096: 第 1 帧暂存不报 ATK, 紧邻第 2 帧立刻重同步接受)
        f_rs1 = antireplay.pack_secure_frame(key, b"\xD5\x09\x00\x00", ctr=9000, tx_id=0, channel=7, rf_id=5)
        f_rs2 = antireplay.pack_secure_frame(key, b"\xD5\x0A\x00\x00", ctr=9001, tx_id=0, channel=7, rf_id=5)
        rs1_b, rs1_atk, _ = _ar_rx(f_rs1, key_mode=2)
        cand0 = struct.unpack_from("<I", bytes(uc_ar.mem_read(_AR_CAND_CTR, 4)))[0]
        rs2_b, rs2_atk, _ = _ar_rx(f_rs2, key_mode=2)
        last0 = struct.unpack_from("<I", bytes(uc_ar.mem_read(_AR_LAST_CTR, 4)))[0]
        cand0_after = struct.unpack_from("<I", bytes(uc_ar.mem_read(_AR_CAND_CTR, 4)))[0]
        ar_rx_resync = (
            rs1_b == b"\x00\x00\x00\x00" and rs1_atk == 0 and cand0 == 9000
            and rs2_b == b"\xD5\x0A\x00\x00" and rs2_atk == 0 and last0 == 9001 and cand0_after == 0
        )
        # 3f) 多机位独立槽 tx_id=1
        f_tx1 = antireplay.pack_secure_frame(key, b"\xD5\x0B\x00\x00", ctr=1, tx_id=1, channel=7, rf_id=5)
        tx1_b, tx1_atk, _ = _ar_rx(f_tx1, key_mode=2)
        last1 = struct.unpack_from("<I", bytes(uc_ar.mem_read(_AR_LAST_CTR + 4, 4)))[0]
        ar_rx_multitx = (tx1_b == b"\xD5\x0B\x00\x00" and tx1_atk == 0 and last1 == 1)
        # 3g) Master TX 4B -> 12B 加密帧互通 + 连续递增 + 2B 盲闪阻断
        tx_c1 = _ar_tx(b"\xA9\x0A\xBC\xFE", key_mode=2)
        tx_c2 = _ar_tx(b"\xA9\x0A\xBC\xFE", key_mode=2)
        tx_blind = _ar_tx(b"\x1A\x00", key_mode=2)
        u1 = antireplay.unpack_secure_frame(key, tx_c1[0][1], channel=7, rf_id=5) if (len(tx_c1) == 1 and len(tx_c1[0][1]) == 12) else {"ok": False}
        u2 = antireplay.unpack_secure_frame(key, tx_c2[0][1], channel=7, rf_id=5) if (len(tx_c2) == 1 and len(tx_c2[0][1]) == 12) else {"ok": False}
        ar_tx_ok = (
            len(tx_c1) == 1 and tx_c1[0][0] == 0x7F and u1["ok"] and u1["payload4"] == b"\xA9\x0A\xBC\xFE" and u1["ctr"] == 1
            and len(tx_c2) == 1 and tx_c2[0][0] == 0x7F and u2["ok"] and u2["payload4"] == b"\xA9\x0A\xBC\xFE" and u2["ctr"] == 2
            and tx_c1[0][1] != tx_c2[0][1]
            and len(tx_blind) == 0
        )
        # 3h) KEY=0/1 原版 4B 透传互不干扰
        fb_r0, _, rc0 = _ar_rx(b"\xD5\x01\x02\x03", key_mode=0)
        fb_r1, _, rc1 = _ar_rx(b"\xD5\x04\x05\x06", key_mode=1)
        fb_t0 = _ar_tx(b"\xA9\x0A\x00\x50", key_mode=0)
        fb_t1 = _ar_tx(b"\xA9\x0A\x00\x64", key_mode=1)
        ar_pass_ok = (
            fb_r0 == b"\xD5\x01\x02\x03" and rc0 == [(0xFF, 4)]
            and fb_r1 == b"\xD5\x04\x05\x06" and rc1 == [(0xFF, 4)]
            and fb_t0 == [(0x7F, b"\xA9\x0A\x00\x50")]
            and fb_t1 == [(0x7F, b"\xA9\x0A\x00\x64")]
        )
        res.append((
            ar_rx_valid and ar_rx_replay and ar_rx_tamper and ar_rx_gap and ar_rx_resync and ar_rx_multitx and ar_tx_ok and ar_pass_ok,
            f"Unicorn SPECK-64/128 12B 抗重放互通校验: rx_ok={ar_rx_valid}, replay={ar_rx_replay}, tamper={ar_rx_tamper}, "
            f"gap2000={ar_rx_gap}, keeloq={ar_rx_resync}, tx_id1={ar_rx_multitx}, tx12={ar_tx_ok}, passthrough={ar_pass_ok}",
        ))

        # L4) 主屏顶栏 [ATK] 反白告警徽章像素校验 (兼容 ui_redesign=True 与 False) + SYNC_FN 切出抗重放自动清零 ATK
        fb_atk0 = _render_ui(patched, KEY_FLAG_AR_VALUE, atk_flag=0)
        fb_atk1 = _render_ui(patched, KEY_FLAG_AR_VALUE, atk_flag=1)
        atk_has_pill = fb_atk1[p2_off + 118 : p2_off + 118 + len(_ATK_PILL_BITMAP)] == _ATK_PILL_BITMAP
        atk_no_pill = fb_atk0[p2_off + 118 : p2_off + 118 + len(_ATK_PILL_BITMAP)] != _ATK_PILL_BITMAP
        atk_key_intact = (not ui_on) or (fb_atk1[p2_off + 137 : p2_off + 137 + len(_KEY_PILL_BITMAP)] == _KEY_PILL_BITMAP)
        uc_clr = _new_uc(patched)
        uc_clr.mem_write(_AR_ATK_FLAG, b"\x01")
        uc_clr.mem_write(flag_addr, b"\x01")
        for stub in (wreg, wcmd, dly):
            uc_clr.mem_write(stub, b"\x70\x47")
        uc_clr.reg_write(UC_ARM_REG_R0, 5)
        uc_clr.reg_write(UC_ARM_REG_SP, 0x20004000)
        uc_clr.reg_write(UC_ARM_REG_LR, 0x08000001)
        uc_clr.emu_start(spec["sync_fn"] | 1, 0x08000000, count=2000)
        atk_auto_clr = uc_clr.mem_read(_AR_ATK_FLAG, 1)[0] == 0
        res.append((
            atk_has_pill and atk_no_pill and atk_key_intact and atk_auto_clr,
            f"Unicorn 顶栏 [ATK] 告警徽章像素校验: atk=1绘制={atk_has_pill}, atk=0静默={atk_no_pill}, [KEY]无遮挡={atk_key_intact}, 切出清零={atk_auto_clr}",
        ))
    else:
        key_max_val = patched[_off(spec["cfn_max_table_addr"] + key_idx)]
        res.append((key_max_val == 1, f"anti_replay=False: KEY 维持二态 OFF/ON (max={key_max_val})"))

    return res


def verify_spec(
    spec: dict,
    device_info: dict,
    patched: bytes,
    key: int,
    options: dict | None = None,
) -> list[tuple[bool, str]]:
    """离线全量验证：静态字节/边界/差异 + Unicorn 全链路执行校验。"""
    key = common.validate_key(key)
    if options:
        options = {k: v for k, v in options.items() if k not in ("rename_label", "menu_key_label")}
    norm_opts = common.normalize_options(device_info, options)
    orig = load_verified_orig(device_info)
    if options is None:
        ui_on, p1024_on, od_on, ar_on, dm_sites = detect_dotmatrix_options(patched, orig, spec)
        ext = _discover_extended_sites(orig, spec, dm_sites)
        nttl_on = speedlite_nttl.detect_native_ttl_option(patched, orig, spec, dm_sites, ext)
        norm_opts = {
            **norm_opts,
            "ui_redesign": ui_on,
            "unlock_1024": p1024_on,
            "overdrive_11": od_on,
            "anti_replay": ar_on,
            "native_ttl": nttl_on,
        }
    else:
        ui_on = bool(norm_opts.get("ui_redesign", True))
        p1024_on = bool(norm_opts.get("unlock_1024", True))
        od_on = bool(norm_opts.get("overdrive_11", True))
        ar_on = bool(norm_opts.get("anti_replay", True))
        nttl_on = bool(norm_opts.get("native_ttl", True))
        dm_sites = _discover_dotmatrix_sites(orig)
        ext = _discover_extended_sites(orig, spec, dm_sites)
    results: list[tuple[bool, str]] = []

    expected_size = spec["image_size"]
    sync_fn = spec["sync_fn"]
    flag_addr = ext["key_flag_addr"]
    key_idx = ext["key_idx"]
    opt_idx = ext["opt_idx"]

    # 1) 长度不变
    results.append((
        len(patched) == expected_size,
        "固件长度 %d 字节（应为 %d，原位同长度补丁）" % (len(patched), expected_size),
    ))

    # 2) C.Fn 最大值表完整保留 (开启抗重放时 KEY 槽 1 -> 2, LIGHT 仍为 2, NO-OPT 为 1)
    tab_off = _off(spec["cfn_max_table_addr"])
    want_tab = bytearray(CFN_MAX_TABLE_12)
    if ar_on and key_idx < 12:
        want_tab[key_idx] = 2
    got_tab = bytes(patched[tab_off : tab_off + 12])
    key_max_got = patched[tab_off + key_idx]
    opt_max_got = patched[tab_off + opt_idx]
    results.append((
        got_tab == bytes(want_tab) and key_max_got == (2 if ar_on else 1) and opt_max_got == 1,
        "C.Fn 最大值表 0x%08X = %s (LIGHT max=2, KEY[#%d] max=%d, NO-OPT[#%d] max=%d)"
        % (spec["cfn_max_table_addr"], got_tab.hex(" "), key_idx, key_max_got, opt_idx, opt_max_got),
    ))

    # 3) SYNC_FN 56B & 字面量
    ar_sync_phy = _dec_bl(patched, sync_fn + 0x1C) if ar_on else None
    blob = build_sync_function(spec, key, ar_sync_phy=ar_sync_phy) if (not ar_on or ar_sync_phy is not None) else b""
    off = _off(sync_fn)
    got = bytes(patched[off : off + SYNC_FN_SIZE])
    lits = (
        int.from_bytes(got[0x2C:0x30], "little"),
        int.from_bytes(got[0x30:0x34], "little"),
        int.from_bytes(got[0x34:0x38], "little"),
    )
    results.append((
        got == blob and lits == (key, flag_addr, common.ID_NUMERATOR),
        "SYNC_FN 0x%08X 56B 与字面量校验 (KEY=0x%04X, FLAG=0x%08X[item#%d], 50024)"
        % (sync_fn, lits[0], lits[1], key_idx),
    ))

    # 4) 全镜像精确差异校验（差异之外 0 处变化）
    rebuilt, rebuilt_log = apply_spec(spec, device_info, orig, key, options=norm_opts)
    diffs = [i for i in range(len(patched)) if patched[i] != orig[i]]
    expected = {i for i in range(len(rebuilt)) if rebuilt[i] != orig[i]}
    outside = [i for i in diffs if i not in expected]
    results.append((
        patched == rebuilt and set(diffs) == expected and not outside,
        "全镜像重算与差异集合精确匹配（差异 %d 字节，差异之外变化 %d 处）" % (len(diffs), len(outside)),
    ))

    # 5) Unicorn 延迟导入
    try:
        import unicorn
        has_uc = True
    except Exception:  # noqa: BLE001
        has_uc = False
    if not has_uc:
        results.append((True, "警告: unicorn 不可用，跳过 Unicorn 执行验证"))
        return results

    results.append((
        True,
        "Unicorn %s 全链路验证: SYNC=0x%08X, KEY=item#%d(0x%08X), NO-OPT=item#%d(0x%08X), AR=%s"
        % (getattr(unicorn, "__version__", "?"), sync_fn | 1, key_idx, flag_addr, opt_idx, ext["opt_flag_addr"], ar_on),
    ))

    ftab0 = None
    if ar_on:
        ftab_addr = struct.unpack_from("<I", orig, _off(sync_fn - 4))[0]
        ftab0 = (orig[_off(ftab_addr)], orig[_off(ftab_addr) + 32], orig[_off(ftab_addr) + 64])

    # Suite A: SYNC_FN KEY=1 (ON), KEY=0 (OFF) & (ar_on) KEY=2 (ON+AR 抗重放)
    on_syncs: dict[int, int] = {}
    for ident in (0, 1, 5, 37, 99):
        ok_i, msg_i = _check_sync_patched(spec, patched, key, ident, flag=KEY_FLAG_ON_VALUE, ar_on=ar_on, ftab0=ftab0)
        results.append((ok_i, msg_i))
        if ok_i:
            on_syncs[ident] = common.private_sync(key, ident)
    distinct_ok = (len(on_syncs) == 5 and len(set(on_syncs.values())) == 5 and on_syncs[0] == key)
    results.append((
        distinct_ok,
        "KEY=ON 不同 ID 互异同步字: ID=0->0x%04X, ID=5->0x%04X, ID=37->0x%04X"
        % (on_syncs.get(0, 0), on_syncs.get(5, 0), on_syncs.get(37, 0)),
    ))
    for ident in (0, 1, 5, 37, 99):
        results.append(_check_sync_patched(spec, patched, key, ident, flag=0, ar_on=ar_on, ftab0=ftab0))
    if ar_on:
        for ident in (0, 5, 37, 99):
            results.append(_check_sync_patched(spec, patched, key, ident, flag=KEY_FLAG_AR_VALUE, ar_on=True, ftab0=ftab0))

    # Suite B: 原版 SYNC_FN 自证
    for ident in (0, 37, 99):
        results.append(_check_sync_original(spec, orig, ident))

    # Suite C: C.Fn dec/inc handler (光标回绕 0 <-> opt_idx + KEY 三态/二态 / NO-OPT / ID / LIGHT / LCD / TX 值编辑)
    dec_fn, inc_fn = spec["dec_fn"], spec["inc_fn"]
    nav_dec0 = _uc_run_cfn_handler(spec, patched, dec_fn, 0, 0, val_edit=0)
    shoot_idx = opt_idx + 1
    nav_inc_last = _uc_run_cfn_handler(spec, patched, inc_fn, shoot_idx, 0, val_edit=0)
    nav_inc_key = _uc_run_cfn_handler(spec, patched, inc_fn, key_idx, 0, val_edit=0)
    nav_ok = (
        nav_dec0["returned"] and nav_dec0["new_idx"] == shoot_idx
        and nav_inc_last["returned"] and nav_inc_last["new_idx"] == 0
        and nav_inc_key["returned"] and nav_inc_key["new_idx"] == opt_idx
    )
    results.append((
        nav_ok,
        f"Unicorn C.Fn 光标翻页回绕校验: 0-dec->{nav_dec0['new_idx']}(期望{shoot_idx}), "
        f"{key_idx}-inc->{nav_inc_key['new_idx']}, {shoot_idx}-inc->{nav_inc_last['new_idx']}(期望0)",
    ))
    key_cases = (
        ((key_idx, 0, 2, 2, 0), (key_idx, 2, 1, 1, 2), (key_idx, 1, 0, 0, 1))
        if ar_on else
        ((key_idx, 0, 1, 1, 0), (key_idx, 1, 0, 0, 1))
    )
    for item, val_dec, exp_dec, val_inc, exp_inc in (
        *key_cases,
        (opt_idx, 0, 1, 0, 1),
        (shoot_idx, 0, 1, 0, 1),
        (shoot_idx, 1, 0, 1, 0),
        (ID_IDX, 0, 99, 99, 0),
        (LIGHT_IDX, 0, 2, 0, 1),
    ):
        results.append(_check_cfn_handler(spec, patched, dec_fn, item, "dec", val_dec, 1, exp_dec))
        results.append(_check_cfn_handler(spec, patched, inc_fn, item, "inc", val_inc, 1, exp_inc))
    results.append(_check_cfn_handler(spec, patched, dec_fn, LCD_IDX, "dec", 3, 0, None))
    results.append(_check_cfn_handler(spec, patched, inc_fn, LCD_IDX, "inc", 3, 0, None))
    if spec.get("tx_copy_ram"):
        results.append(_check_cfn_handler(spec, patched, dec_fn, 11, "dec", 0, 0, 1))
        results.append(_check_cfn_handler(spec, patched, inc_fn, 11, "inc", 0, 0, 1))

    # Suite D: 原版 C.Fn #8 LIGHT 100% 恢复原版行为（未被屏蔽）
    tr_p0 = _uc_run_backlight_task(spec, ext, patched, light_val=0)
    tr_p2 = _uc_run_backlight_task(spec, ext, patched, light_val=2)
    tr_o0 = _uc_run_backlight_task(spec, ext, orig, light_val=0)
    tr_o2 = _uc_run_backlight_task(spec, ext, orig, light_val=2)
    light_ok = (
        tr_p0["error"] is None and tr_p2["error"] is None
        and tr_p0["trace"] == tr_o0["trace"]
        and tr_p2["trace"] == tr_o2["trace"]
        and tr_p0["trace"] != tr_p2["trace"]
    )
    results.append((
        light_ok,
        "Unicorn 原版 LIGHT(item#8) 100%% 保留校验: patched(0)==orig(0), patched(2)==orig(2), 且 0!=2 (%s)"
        % ("PASS" if light_ok else "FAIL"),
    ))

    # Suite E..L: C.Fn 渲染 / 16 分组 / 光控 NO-OPT / CLEAR / UI / 全模式 1/1024 & 1.1/1 / 三层抗重放
    results.extend(verify_dotmatrix_and_extended(spec, patched, orig, dm_sites, ext, ui_on, p1024_on, od_on, ar_on=ar_on, key=key))

    # Suite M: 机顶原版热靴 TTL 缺陷修复 + Master 0xB9/0xE0/0xE5 双兼容发射 + 从灯环回 + 可逆 SHA-256 还原
    results.extend(speedlite_nttl.verify_native_ttl(spec, patched, orig, dm_sites, ext, nttl_on, patch_log=rebuilt_log))

    return results
