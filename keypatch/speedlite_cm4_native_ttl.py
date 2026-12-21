# -*- coding: utf-8 -*-
"""双 MCU 现代热靴闪光灯（V100×5 / V480×5 / V1mid N / iT30Pro×6 / iT32 / iT32_WZ）
机顶原版热靴 TTL 缺陷根治 + Master 0xE0..0xE5 原生发射 + Unicorn 真机器码验证模块。

架构总览
--------
* **17 款双 MCU 专用热靴闪光灯**（Cortex-M4 主控 + 热靴从 MCU）：
  - **Sony (`v100s` / `v480s` / `it30pros`, Proto `0x20`)**：
    主控侧原位根治 P0 `+3 EV` 负 FEC 下溢爆闪 Bug（下溢清零返 `0`）+
    Master `0xB9` 发射点自动前置 `0xE0(0x20|hss)`、保留修复后 `0xB9`、单组后置 `0xE5(eff_b0)`；
  - **OM (`v100o` / `v480o` / `it30proo`, Proto `0x50`)**：
    主控侧原位根治 P0 `+3 EV` 负 FEC 下溢爆闪 Bug + 全部 8 处 `uxtb` (`+0x16`/`+0x0F`/HSS)
    亮部 8-bit 回绕黑片 Bug + Master `0xB9`（含 `v100o`/`it30proo` 合并 `0xB9/0xBC` 发射点
    `key==0xB9` 守卫）发射 `0xE0(0x50|hss)` + `0xB9` + `0xE5(eff_b0)`；
  - **Canon (`v100c` / `v480c` / `it30proc`, Proto `0x10`)**：
    主控侧全面旁路 `NORM_CAM_TBL` / `HSS_CAM_TBL` / `extra_norm` / `extra_hss` 与机顶
    `cam_id` / `cam_class` 硬编码偏置 switch + 全 3 路（Master `0xB9` / 机顶 Normal / 机顶 HSS）
    叶安全 `B.W` 32-bit 有符号饱和 FEC 减法（杜绝负 FEC 下溢 `0xF8` 爆闪与正 FEC 上溢黑片）+
    Master `0xE0(0x10|hss)` + `0xB9(eff)` + `0xE5(eff)`；
  - **Nikon (`v100n` / `v480n` / `v1midn` / `it30pron`, Proto `0x30`)**：
    主控侧 Master Normal/HSS 助手切换至代码洞 32-bit 有符号饱和公式（根治 `ISO > 0x60` 强制归零/
    钳底及 `uxtab` 回绕）+ 机顶本地 Normal/HSS 两处 `ISO > 0x60` 18 B 原位有符号饱和修复 +
    Master `0xE0(0x30|hss)` + `0xB9` + `0xE5(eff_b0)`（含 HSS `(b9+0x80)&0xFF` 精确换算）；
  - **Fuji (`v100f` / `v480f` / `it30prof`, Proto `0x40`)**：
    主控侧原位根治 Gen1 暗部 `+0.67 EV` 阶跃断层跳变（`subs #0x0c` -> `subs #0x10`）+
    Gen0 Normal/HSS 亮部 `uxtb` 回绕黑片修复 + Master `0xE0(0x40|hss)` + `0xB9` + `0xE5(eff_b0)`；
  - **Leica (`it30prol`, Proto `0x60`)**：
    嵌入式 STM32F0 热靴分区（`file_off=0x0A0000`, `hs_base=0x08002000`，主控开机全 32 KB 校验和自动刷入）
    彻底根治 5 处 P0 `+3 EV` 下溢爆闪 + 2 处 `uxtb` 8-bit 回绕 + 2 处 `0x6F - val` 16-bit 无符号下溢
    （22 B 饱和桩置于 `0x080067C4..0x080067D9` 纯 `0xFF` 余量，零碰 `cm4_proii` 尾段 `0x08006800+`）+
    主控侧 Master `0xE0(0x60|hss)` + `0xB9` + `0xE5(eff_b0)`。
* **iT32 / iT32_WZ（磁吸多品牌 X5 热靴体系，0 字节主控洞占用）**：
  同步修复内嵌 4 份共享 X5 热靴 Cortex-M0 子固件中的原版缺陷（Nikon X5N `ISO > 0x60` +
  Fuji X5F Gen1 阶跃/Gen0 回绕 + OM X5O P0 `+3 EV` 及 8 处 `uxtb` + Leica X5L 全 9 处缺陷）。

纯标准库顶层实现（Unicorn 仅在验证函数内惰性导入）。
"""
from __future__ import annotations

from dataclasses import dataclass
import struct

from families import compact_preferences as compact

# ==============================================================================
# 公共选项元数据（供 cm4_v100.py 与 cm4_proii.py 复用，无 Emoji）
# ==============================================================================

OPT_NATIVE_TTL: dict = {
    "id": "native_ttl",
    "label": "精准线性协议与测光修正",
    "type": "bool",
    "default": True,
    "filename_tag": {False: "nonttl"},
    "desc": (
        "修正机顶 TTL 测光，并支持主控发送精准线性协议。关闭后使用标准原版协议。"
        "iT30 Pro 同时开启本项和「主控 Gr 滑动选组」后，可在「TTL 发射」中切换协议。"
        "V480 和 V1 mid N 在设置中分别选择 TTL 发射和接收。默认标准发射、自动接收。"
    ),
}

# ==============================================================================
# 1. 纯标准库 Thumb-1 / Thumb-2 指令编码器与迷你两遍汇编器
# ==============================================================================

NOP_2 = b"\x00\xbf"


def t16_b(src_va: int, dst_va: int) -> bytes:
    """Thumb-1 无条件短跳 `b dst_va` (±2048 B)。"""
    off = dst_va - (src_va + 4)
    if (off & 1) or not (-2048 <= off <= 2046):
        raise ValueError("t16_b 越界: 0x%08X -> 0x%08X (off=%d)" % (src_va, dst_va, off))
    return struct.pack("<H", 0xE000 | ((off >> 1) & 0x7FF))


def t16_bcond(cond: int, src_va: int, dst_va: int) -> bytes:
    """Thumb-1 条件短跳 `b<cond> dst_va` (±256 B)。"""
    off = dst_va - (src_va + 4)
    if (off & 1) or not (-256 <= off <= 254):
        raise ValueError("t16_bcond 越界: 0x%08X -> 0x%08X (off=%d)" % (src_va, dst_va, off))
    return struct.pack("<H", 0xD000 | ((cond & 0xF) << 8) | ((off >> 1) & 0xFF))


def t32_bl(src_va: int, dst_va: int) -> bytes:
    """Thumb-2 / Thumb-1 32-bit `bl dst_va` (±16 MB)。"""
    off = dst_va - (src_va + 4)
    if (off & 1) or not (-16777216 <= off <= 16777214):
        raise ValueError("t32_bl 越界: 0x%08X -> 0x%08X (off=%d)" % (src_va, dst_va, off))
    s = (off >> 24) & 1
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0xD000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def t32_bw(src_va: int, dst_va: int) -> bytes:
    """Thumb-2 `b.w dst_va` (T4 编码，±16 MB)。"""
    off = dst_va - (src_va + 4)
    if (off & 1) or not (-16777216 <= off <= 16777214):
        raise ValueError("t32_bw 越界: 0x%08X -> 0x%08X (off=%d)" % (src_va, dst_va, off))
    s = (off >> 24) & 1
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0x9000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def t32_bcond_w(cond: int, src_va: int, dst_va: int) -> bytes:
    """Thumb-2 `b<cond>.w dst_va` (T3 编码，±1 MB)。"""
    off = dst_va - (src_va + 4)
    if (off & 1) or not (-1048576 <= off <= 1048574):
        raise ValueError("t32_bcond_w 越界: 0x%08X -> 0x%08X (off=%d)" % (src_va, dst_va, off))
    s = (off >> 20) & 1
    j2 = (off >> 19) & 1
    j1 = (off >> 18) & 1
    imm6 = (off >> 12) & 0x3F
    imm11 = (off >> 1) & 0x7FF
    hw1 = 0xF000 | (s << 10) | ((cond & 0xF) << 6) | imm6
    hw2 = 0x8000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def t32_movw(rd: int, imm16: int) -> bytes:
    """Thumb-2 `movw rd, #imm16` (T3)。"""
    imm16 &= 0xFFFF
    i = (imm16 >> 11) & 1
    imm4 = (imm16 >> 12) & 0xF
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    return struct.pack("<HH", 0xF240 | (i << 10) | imm4, (imm3 << 12) | (rd << 8) | imm8)


def t32_movt(rd: int, imm16: int) -> bytes:
    """Thumb-2 `movt rd, #imm16` (T1)。"""
    imm16 &= 0xFFFF
    i = (imm16 >> 11) & 1
    imm4 = (imm16 >> 12) & 0xF
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    return struct.pack("<HH", 0xF2C0 | (i << 10) | imm4, (imm3 << 12) | (rd << 8) | imm8)


def t32_mov32(rd: int, val: int) -> bytes:
    """加载任意 32-bit 立即数到 rd（`movw` + `movt`，8 B，零字面量池）。"""
    return t32_movw(rd, val & 0xFFFF) + t32_movt(rd, (val >> 16) & 0xFFFF)


def t32_rsb_imm8(rd: int, rn: int, imm8: int) -> bytes:
    """Thumb-2 `rsb.w rd, rn, #imm8` (T2, S=0)。"""
    return struct.pack("<HH", 0xF1C0 | (rn & 0xF), ((rd & 0xF) << 8) | (imm8 & 0xFF))


def t32_add_reg_lsl(rd: int, rn: int, rm: int, shift: int) -> bytes:
    """Thumb-2 `add.w rd, rn, rm, lsl #shift` (T3, S=0)。"""
    imm3 = (shift >> 2) & 0x7
    imm2 = shift & 0x3
    return struct.pack("<HH", 0xEB00 | (rn & 0xF), (imm3 << 12) | ((rd & 0xF) << 8) | (imm2 << 6) | (rm & 0xF))


def t32_orr_imm8(rd: int, rn: int, imm8: int) -> bytes:
    """Thumb-2 `orr.w rd, rn, #imm8` (T1, S=0)。"""
    return struct.pack("<HH", 0xF040 | (rn & 0xF), ((rd & 0xF) << 8) | (imm8 & 0xFF))


def t32_sdiv(rd: int, rn: int, rm: int) -> bytes:
    """Cortex-M4 硬件有符号除法 `sdiv rd, rn, rm` (T1)。"""
    return struct.pack("<HH", 0xFB90 | (rn & 0xF), 0xF0F0 | ((rd & 0xF) << 8) | (rm & 0xF))


def t32_cmp_imm8(rn: int, imm8: int) -> bytes:
    """Thumb-2 `cmp.w rn, #imm8` (T2)。"""
    return struct.pack("<HH", 0xF1B0 | (rn & 0xF), 0x0F00 | (imm8 & 0xFF))


def t16_it(firstcond: int, mask: int) -> bytes:
    """Thumb-2 `IT{x{y{z}}} cond` 16-bit 编码。"""
    return struct.pack("<H", 0xBF00 | ((firstcond & 0xF) << 4) | (mask & 0xF))


def t16_movs(rd: int, imm8: int) -> bytes:
    return struct.pack("<H", 0x2000 | ((rd & 7) << 8) | (imm8 & 0xFF))


def t16_cmp_imm(rn: int, imm8: int) -> bytes:
    return struct.pack("<H", 0x2800 | ((rn & 7) << 8) | (imm8 & 0xFF))


def t16_adds_imm8(rdn: int, imm8: int) -> bytes:
    return struct.pack("<H", 0x3000 | ((rdn & 7) << 8) | (imm8 & 0xFF))


def t16_subs_imm8(rdn: int, imm8: int) -> bytes:
    return struct.pack("<H", 0x3800 | ((rdn & 7) << 8) | (imm8 & 0xFF))


def t16_adds_reg(rd: int, rn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x1800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7))


def t16_subs_reg(rd: int, rn: int, rm: int) -> bytes:
    return struct.pack("<H", 0x1A00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7))


def t16_lsls(rd: int, rm: int, imm5: int) -> bytes:
    return struct.pack("<H", 0x0000 | ((imm5 & 0x1F) << 6) | ((rm & 7) << 3) | (rd & 7))


def t16_mov_reg(rd: int, rm: int) -> bytes:
    d = (rd >> 3) & 1
    return struct.pack("<H", 0x4600 | (d << 7) | ((rm & 0xF) << 3) | (rd & 7))


def t16_ldrb(rt: int, rn: int, imm5: int = 0) -> bytes:
    return struct.pack("<H", 0x7800 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7))


def t16_sxtb(rd: int, rm: int) -> bytes:
    return struct.pack("<H", 0xB240 | ((rm & 7) << 3) | (rd & 7))


def t16_sxth(rd: int, rm: int) -> bytes:
    return struct.pack("<H", 0xB200 | ((rm & 7) << 3) | (rd & 7))


def t16_uxtb(rd: int, rm: int) -> bytes:
    return struct.pack("<H", 0xB2C0 | ((rm & 7) << 3) | (rd & 7))


def t16_uxth(rd: int, rm: int) -> bytes:
    return struct.pack("<H", 0xB280 | ((rm & 7) << 3) | (rd & 7))


def t16_push(regs: list[int], lr: bool = False) -> bytes:
    mask = (1 << 8) if lr else 0
    for r in regs:
        mask |= 1 << r
    return struct.pack("<H", 0xB400 | mask)


def t16_pop(regs: list[int], pc: bool = False) -> bytes:
    mask = (1 << 8) if pc else 0
    for r in regs:
        mask |= 1 << r
    return struct.pack("<H", 0xBC00 | mask)


def t16_ldr_pc(rt: int, ins_va: int, lit_va: int) -> bytes:
    pc_al = (ins_va + 4) & ~3
    diff = lit_va - pc_al
    if (diff & 3) or not (0 <= diff <= 1020):
        raise ValueError("t16_ldr_pc 越界: 0x%08X -> 0x%08X (diff=%d)" % (ins_va, lit_va, diff))
    return struct.pack("<H", 0x4800 | ((rt & 7) << 8) | (diff >> 2))


# ARM 条件码常量
COND_EQ = 0x0
COND_NE = 0x1
COND_HS = 0x2
COND_LO = 0x3
COND_MI = 0x4
COND_PL = 0x5
COND_HI = 0x8
COND_LS = 0x9
COND_GE = 0xA
COND_LT = 0xB
COND_GT = 0xC
COND_LE = 0xD


class _MiniAsm:
    """极简两遍 Thumb-2 符号汇编器（自动解析前向/后向标签分支）。"""

    def __init__(self, base_va: int) -> None:
        self.base_va = base_va
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self._fixups: list[tuple[int, str, str, int]] = []

    @property
    def pc(self) -> int:
        return self.base_va + len(self.buf)

    def label(self, name: str) -> None:
        self.labels[name] = self.pc

    def align4(self) -> None:
        if len(self.buf) & 2:
            self.buf.extend(NOP_2)

    def emit(self, raw: bytes) -> None:
        self.buf.extend(raw)

    def b_lbl(self, target: str) -> None:
        self._fixups.append((len(self.buf), "b16", target, 0))
        self.buf.extend(b"\x00\x00")

    def bcond_lbl(self, cond: int, target: str) -> None:
        self._fixups.append((len(self.buf), "bc16", target, cond))
        self.buf.extend(b"\x00\x00")

    def bl_abs(self, target_va: int) -> None:
        self.buf.extend(t32_bl(self.pc, target_va))

    def bw_abs(self, target_va: int) -> None:
        self.buf.extend(t32_bw(self.pc, target_va))

    def bcond_w_abs(self, cond: int, target_va: int) -> None:
        self.buf.extend(t32_bcond_w(cond, self.pc, target_va))

    def finish(self) -> tuple[bytes, dict[str, int]]:
        for off, kind, target, cond in self._fixups:
            src_va = self.base_va + off
            dst_va = self.labels[target]
            if kind == "b16":
                self.buf[off:off + 2] = t16_b(src_va, dst_va)
            elif kind == "bc16":
                self.buf[off:off + 2] = t16_bcond(cond, src_va, dst_va)
            else:
                raise ValueError(kind)
        self.align4()
        return bytes(self.buf), dict(self.labels)


# ==============================================================================
# 2. 全 17 款双 MCU 专用热靴闪光灯精确规格表（100% 磁盘 Capstone 核验）
# ==============================================================================

@dataclass(frozen=True)
class NikonOnCamIsoSite:
    va: int
    reg: int          # r1 / r2 / r3
    orig18_hex: str


@dataclass(frozen=True)
class CanonSpec:
    norm_tbl_ldrb_va: int
    norm_tbl_orig2: bytes
    norm_tbl_new2: bytes
    norm_fec_va: int
    norm_fec_orig4: bytes
    norm_fec_mode: str         # "r0_r1" or "r2_r0"
    hss_tbl_ldrb_va: int
    hss_tbl_orig2: bytes
    hss_tbl_new2: bytes
    hss_class_va: int
    hss_class_orig4: bytes
    hss_class_new4: bytes
    hss_fec_va: int
    hss_fec_orig4: bytes
    hss2_bias_va: int
    hss2_bias_orig2: bytes
    hss2_bias_new2: bytes
    master_hss_va: int
    master_hss_orig: bytes
    master_hss_new: bytes
    master_norm_va: int
    master_norm_orig: bytes
    master_norm_new: bytes
    master_fec_va: int
    master_fec_orig6: bytes
    # it30proc 机顶 Normal 额外 cam_class + cam_id 双 switch 旁路
    norm_extra_va: int = 0
    norm_extra_orig4: bytes = b""
    norm_extra_new4: bytes = b""
    # 验证测试用 RAM 地址
    cam_id_ram: int = 0
    fec_arr_ram: int = 0
    ttl_raw_ram: int = 0
    hss2_cam_cls_ram: int = 0


@dataclass(frozen=True)
class SpeedliteNativeTTLSpec:
    device_id: str
    brand: str                 # sony / om / canon / nikon / fuji / leica
    proto_hi: int              # 0x10..0x60
    base: int                  # 0x08008000 or 0x0800C000
    cave_va: int               # 主控空闲 0xFF 独立代码洞
    send_prop_va: int
    delay_us_va: int
    hss_ram: int
    hss_mode: str              # "eq_1a" or "nz"
    b9_sites: tuple[tuple[int, str], ...]   # ((va, orig4_hex), ...)
    # 品牌专属原位修复与辅助参数
    helper0_va: int = 0
    helper1_va: int = 0
    p0_3ev_va: int = 0
    p0_3ev_orig10_hex: str = ""
    uxtb_nop_vas: tuple[int, ...] = ()
    fuji_gen1_0c38_va: int = 0
    fuji_gen_ram: int = 0
    fuji_zoom_ram: int = 0
    fuji_sync_ram: int = 0
    nikon_cam_fec_ram: int = 0
    nikon_iso_ram: int = 0
    nikon_oncam_iso_sites: tuple[NikonOnCamIsoSite, ...] = ()
    om_hss_param_ram: int = 0
    sony_post_mode_ram: int = 0
    canon: CanonSpec | None = None
    # Leica 热靴 STM32F0 分区参数
    leica_hs_file_off: int = 0
    leica_hs_base: int = 0


# Sony/OM P0 +3EV 10 B 修复字节：
#   cmp r1,#0x1e; itte hi; subhi r1,#0x1e; uxtbhi r0,r1; movls r0,#0
_P0_3EV_FIX10 = bytes.fromhex("1e2986bf1e39c8b20020")

# Master B9 -> 0xE5 (8 u/EV) 品牌偏移表 (norm_off, hss_off)，单位 10 u/EV
_BRAND_10EV_OFFS: dict[str, tuple[int, int]] = {
    "sony":  (0x11, 0x11),
    "om":    (0x0A, 0x09),
    "fuji":  (0x0B, 0x02),
    "leica": (0x0A, 0x05),
}


def expected_eff_b0(brand: str, b9: int, is_hss: int) -> int:
    """黄金参考公式：由修复后 0xB9 与 is_hss 计算统一 8 u/EV `eff_b0` (0x70=1/1024, 0xC0=1/1)。"""
    b9 &= 0xFF
    if brand == "canon":
        return b9
    if brand == "nikon":
        if is_hss:
            x = ((b9 + 0x80) & 0xFF) - 0x4B
        else:
            x = b9 - 0x3B
        num = x * 2
        q = (num + 1) // 3 if num >= 0 else -((-num + 1) // 3)
        return max(0, min(0xFF, 0x70 + q))
    off_n, off_h = _BRAND_10EV_OFFS[brand]
    x = b9 - (off_h if is_hss else off_n)
    num = x * 4
    q = (num + 2) // 5 if num >= 0 else -((-num + 2) // 5)
    return max(0, min(0xFF, 0x70 + q))


SPEEDLITE_NATIVE_TTL_SPECS: dict[str, SpeedliteNativeTTLSpec] = {
    # ------------------------------------------------------------------
    # Sony (Proto 0x20): V100S / V480S / iT30Pro S
    # ------------------------------------------------------------------
    "v100s": SpeedliteNativeTTLSpec(
        device_id="v100s", brand="sony", proto_hi=0x20, base=0x08008000, cave_va=0x080D0000,
        send_prop_va=0x08014C50, delay_us_va=0x08025114,
        hss_ram=0x20000564, hss_mode="eq_1a",
        b9_sites=((0x08019962, "fbf775f9"), (0x08019AF2, "fbf7adf8")),
        helper0_va=0x08008790,
        p0_3ev_va=0x080088E6, p0_3ev_orig10_hex="1e2984bfa1f11e00c0b2",
        sony_post_mode_ram=0x20000441,
    ),
    "v480s": SpeedliteNativeTTLSpec(
        device_id="v480s", brand="sony", proto_hi=0x20, base=0x08008000, cave_va=0x080A0000,
        send_prop_va=0x08014BC4, delay_us_va=0x08025DC0,
        hss_ram=0x200005BC, hss_mode="eq_1a",
        b9_sites=((0x08019B96, "fbf715f8"), (0x08019D86, "faf71dff")),
        helper0_va=0x08008768,
        p0_3ev_va=0x080088BE, p0_3ev_orig10_hex="1e2984bfa1f11e00c0b2",
        sony_post_mode_ram=0x2000049D,
    ),
    "it30pros": SpeedliteNativeTTLSpec(
        device_id="it30pros", brand="sony", proto_hi=0x20, base=0x0800C000, cave_va=0x080A8000,
        send_prop_va=0x08018748, delay_us_va=0x08028048,
        hss_ram=0x200005D0, hss_mode="eq_1a",
        b9_sites=((0x0801D4BA, "fbf745f9"), (0x0801D6AA, "fbf74df8")),
        helper0_va=0x0800C788,
        p0_3ev_va=0x0800C8DE, p0_3ev_orig10_hex="1e2984bfa1f11e00c0b2",
        sony_post_mode_ram=0x200004D5,
    ),

    # ------------------------------------------------------------------
    # OM / Olympus / Panasonic (Proto 0x50): V100O / V480O / iT30Pro O
    # ------------------------------------------------------------------
    "v100o": SpeedliteNativeTTLSpec(
        device_id="v100o", brand="om", proto_hi=0x50, base=0x08008000, cave_va=0x080D0000,
        send_prop_va=0x08014434, delay_us_va=0x0802456C,
        hss_ram=0x2000055C, hss_mode="eq_1a",
        b9_sites=((0x08018C56, "fbf7edfb"), (0x08018E8E, "fbf7d1fa"), (0x0801C858, "f7f7ecfd")),
        helper0_va=0x08008790, helper1_va=0x08008970,
        p0_3ev_va=0x08008956, p0_3ev_orig10_hex="1e2988bfa1f11e00c2d8",
        uxtb_nop_vas=(
            0x080087B4, 0x080087C8, 0x080087DE,
            0x08008818, 0x0800882E,
            0x08008974, 0x08008986, 0x0800899E,
        ),
        om_hss_param_ram=0x20000564,
    ),
    "v480o": SpeedliteNativeTTLSpec(
        device_id="v480o", brand="om", proto_hi=0x50, base=0x08008000, cave_va=0x080A0000,
        send_prop_va=0x080143F0, delay_us_va=0x08024FF4,
        hss_ram=0x200005B4, hss_mode="eq_1a",
        b9_sites=((0x08018E62, "fbf7c5fa"), (0x08019094, "fbf7acf9")),
        helper0_va=0x08008768, helper1_va=0x08008948,
        p0_3ev_va=0x0800892E, p0_3ev_orig10_hex="1e2988bfa1f11e00c2d8",
        uxtb_nop_vas=(
            0x0800878C, 0x080087A0, 0x080087B6,
            0x080087F0, 0x08008806,
            0x0800894C, 0x0800895E, 0x08008976,
        ),
        om_hss_param_ram=0x200005BC,
    ),
    "it30proo": SpeedliteNativeTTLSpec(
        device_id="it30proo", brand="om", proto_hi=0x50, base=0x0800C000, cave_va=0x080A8000,
        send_prop_va=0x08018914, delay_us_va=0x08027C38,
        hss_ram=0x200005C6, hss_mode="eq_1a",
        b9_sites=((0x0801D00A, "fbf783fc"), (0x0801D240, "fbf768fb"), (0x080205A4, "f8f7b6f9")),
        helper0_va=0x0800C788, helper1_va=0x0800C968,
        p0_3ev_va=0x0800C94E, p0_3ev_orig10_hex="1e2988bfa1f11e00c2d8",
        uxtb_nop_vas=(
            0x0800C7AC, 0x0800C7C0, 0x0800C7D6,
            0x0800C810, 0x0800C826,
            0x0800C96C, 0x0800C97E, 0x0800C996,
        ),
        om_hss_param_ram=0x200005CE,
    ),

    # ------------------------------------------------------------------
    # Fuji (Proto 0x40): V100F / V480F / iT30Pro F
    # ------------------------------------------------------------------
    "v100f": SpeedliteNativeTTLSpec(
        device_id="v100f", brand="fuji", proto_hi=0x40, base=0x08008000, cave_va=0x080D0000,
        send_prop_va=0x08014ED8, delay_us_va=0x08025094,
        hss_ram=0x200011EF, hss_mode="nz",
        b9_sites=((0x080197AA, "fbf795fb"), (0x080199D4, "fbf780fa")),
        helper0_va=0x08008790, helper1_va=0x080088E4,
        fuji_gen1_0c38_va=0x080087D4,
        uxtb_nop_vas=(0x08008836, 0x08008978),
        fuji_gen_ram=0x20000421, fuji_zoom_ram=0x200004CE, fuji_sync_ram=0x20000512,
    ),
    "v480f": SpeedliteNativeTTLSpec(
        device_id="v480f", brand="fuji", proto_hi=0x40, base=0x08008000, cave_va=0x080A0000,
        send_prop_va=0x08014EA4, delay_us_va=0x08025BAC,
        hss_ram=0x20001267, hss_mode="nz",
        b9_sites=((0x080199CC, "fbf76afa"), (0x08019BF2, "fbf757f9")),
        helper0_va=0x08008768, helper1_va=0x080088BC,
        fuji_gen1_0c38_va=0x080087AC,
        uxtb_nop_vas=(0x0800880E, 0x08008950),
        fuji_gen_ram=0x2000047D, fuji_zoom_ram=0x20000526, fuji_sync_ram=0x2000056A,
    ),
    "it30prof": SpeedliteNativeTTLSpec(
        device_id="it30prof", brand="fuji", proto_hi=0x40, base=0x0800C000, cave_va=0x080A8000,
        send_prop_va=0x08018C04, delay_us_va=0x08027E84,
        hss_ram=0x20000DDD, hss_mode="nz",
        b9_sites=((0x0801D38A, "fbf73bfc"), (0x0801D5D8, "fbf714fb")),
        helper0_va=0x0800C788, helper1_va=0x0800C8DC,
        fuji_gen1_0c38_va=0x0800C7CC,
        uxtb_nop_vas=(0x0800C82E, 0x0800C970),
        fuji_gen_ram=0x200004BA, fuji_zoom_ram=0x2000053C, fuji_sync_ram=0x20000580,
    ),

    # ------------------------------------------------------------------
    # Nikon (Proto 0x30): V100N / V480N / V1mid N / iT30Pro N
    # ------------------------------------------------------------------
    "v100n": SpeedliteNativeTTLSpec(
        device_id="v100n", brand="nikon", proto_hi=0x30, base=0x08008000, cave_va=0x080D0000,
        send_prop_va=0x08014330, delay_us_va=0x08024760,
        hss_ram=0x200011FF, hss_mode="nz",
        b9_sites=((0x08018D00, "fbf716fb"),),
        helper0_va=0x08008790, helper1_va=0x080087E8,
        nikon_cam_fec_ram=0x2000052F, nikon_iso_ram=0x2000052B,
        nikon_oncam_iso_sites=(
            NikonOnCamIsoSite(0x08012CA8, 2, "602a88bf002017d8c2f16002520050fa82f0"),
            NikonOnCamIsoSite(0x08012E1A, 1, "602988bf00202ad8c1f16001490050fa81f0"),
        ),
    ),
    "v480n": SpeedliteNativeTTLSpec(
        device_id="v480n", brand="nikon", proto_hi=0x30, base=0x08008000, cave_va=0x080A0000,
        send_prop_va=0x08014360, delay_us_va=0x08025334,
        hss_ram=0x20001277, hss_mode="nz",
        b9_sites=((0x08018F8C, "fbf7e8f9"),),
        helper0_va=0x08008768, helper1_va=0x080087C0,
        nikon_cam_fec_ram=0x20000587, nikon_iso_ram=0x20000583,
        nikon_oncam_iso_sites=(
            NikonOnCamIsoSite(0x08012CC0, 2, "602a88bf002017d8c2f16002520050fa82f0"),
            NikonOnCamIsoSite(0x08012E32, 1, "602988bf00202ad8c1f16001490050fa81f0"),
        ),
    ),
    "v1midn": SpeedliteNativeTTLSpec(
        device_id="v1midn", brand="nikon", proto_hi=0x30, base=0x08008000, cave_va=0x080A0000,
        send_prop_va=0x0801417C, delay_us_va=0x08025028,
        hss_ram=0x20001277, hss_mode="nz",
        b9_sites=((0x08018CEC, "fbf746fa"),),
        helper0_va=0x08008768, helper1_va=0x080087C0,
        nikon_cam_fec_ram=0x20000587, nikon_iso_ram=0x20000583,
        nikon_oncam_iso_sites=(
            NikonOnCamIsoSite(0x08012ADC, 2, "602a88bf002017d8c2f16002520050fa82f0"),
            NikonOnCamIsoSite(0x08012C4E, 1, "602988bf00202ad8c1f16001490050fa81f0"),
        ),
    ),
    "it30pron": SpeedliteNativeTTLSpec(
        device_id="it30pron", brand="nikon", proto_hi=0x30, base=0x0800C000, cave_va=0x080A8000,
        send_prop_va=0x08018360, delay_us_va=0x08027654,
        hss_ram=0x20000DE9, hss_mode="nz",
        b9_sites=((0x0801CBE6, "fbf7bbfb"),),
        helper0_va=0x0800C788, helper1_va=0x0800C7E0,
        nikon_cam_fec_ram=0x20000595, nikon_iso_ram=0x20000591,
        nikon_oncam_iso_sites=(
            NikonOnCamIsoSite(0x080174A6, 3, "602b88bf002018d8c3f160035b0050fa83f0"),
            NikonOnCamIsoSite(0x08017626, 1, "602988bf00202dd8c1f16001490050fa81f0"),
        ),
    ),

    # ------------------------------------------------------------------
    # Canon (Proto 0x10): V100C / V480C / iT30Pro C
    # ------------------------------------------------------------------
    "v100c": SpeedliteNativeTTLSpec(
        device_id="v100c", brand="canon", proto_hi=0x10, base=0x08008000, cave_va=0x080D0000,
        send_prop_va=0x080140F4, delay_us_va=0x08024F3C,
        hss_ram=0x2000123B, hss_mode="nz",
        b9_sites=((0x0801986A, "faf743fc"),),
        canon=CanonSpec(
            norm_tbl_ldrb_va=0x08008FEE, norm_tbl_orig2=bytes.fromhex("125d"), norm_tbl_new2=bytes.fromhex("0022"),
            norm_fec_va=0x08009016, norm_fec_orig4=bytes.fromhex("401ac0b2"), norm_fec_mode="r0_r1",
            hss_tbl_ldrb_va=0x0800915C, hss_tbl_orig2=bytes.fromhex("895c"), hss_tbl_new2=bytes.fromhex("0021"),
            hss_class_va=0x08009164, hss_class_orig4=bytes.fromhex("05f078ff"),
            hss_class_new4=NOP_2 + t16_b(0x08009166, 0x0800918A),
            hss_fec_va=0x080091BE, hss_fec_orig4=bytes.fromhex("401ac0b2"),
            hss2_bias_va=0x080092E2, hss2_bias_orig2=bytes.fromhex("0978"), hss2_bias_new2=bytes.fromhex("0021"),
            master_hss_va=0x080197C6, master_hss_orig=bytes.fromhex("1d4a3178"),
            master_hss_new=t16_mov_reg(2, 0) + t16_b(0x080197C8, 0x080197D8),
            master_norm_va=0x080197E4, master_norm_orig=bytes.fromhex("164a3178"),
            master_norm_new=t16_mov_reg(2, 0) + t16_b(0x080197E6, 0x080197D8),
            master_fec_va=0x0801985E, master_fec_orig6=bytes.fromhex("a2eb0000c2b2"),
            cam_id_ram=0x2000056F, fec_arr_ram=0x2000053E, ttl_raw_ram=0x20000563, hss2_cam_cls_ram=0x200005E0,
        ),
    ),
    "v480c": SpeedliteNativeTTLSpec(
        device_id="v480c", brand="canon", proto_hi=0x10, base=0x08008000, cave_va=0x080A0000,
        send_prop_va=0x08014318, delay_us_va=0x08025DFC,
        hss_ram=0x200012B3, hss_mode="nz",
        b9_sites=((0x08019D72, "faf7d1fa"),),
        canon=CanonSpec(
            norm_tbl_ldrb_va=0x08008F8E, norm_tbl_orig2=bytes.fromhex("895c"), norm_tbl_new2=bytes.fromhex("0021"),
            norm_fec_va=0x08008FD0, norm_fec_orig4=bytes.fromhex("101ac2b2"), norm_fec_mode="r2_r0",
            hss_tbl_ldrb_va=0x08009120, hss_tbl_orig2=bytes.fromhex("895c"), hss_tbl_new2=bytes.fromhex("0021"),
            hss_class_va=0x08009128, hss_class_orig4=bytes.fromhex("05f094ff"),
            hss_class_new4=t16_mov_reg(0, 7) + t16_b(0x0800912A, 0x0800916A),
            hss_fec_va=0x080091A6, hss_fec_orig4=bytes.fromhex("401ac0b2"),
            hss2_bias_va=0x080092D8, hss2_bias_orig2=bytes.fromhex("0229"),
            hss2_bias_new2=t16_b(0x080092D8, 0x08009300),
            master_hss_va=0x08019CC8, master_hss_orig=bytes.fromhex("164a9af80010"),
            master_hss_new=t16_mov_reg(2, 0) + t16_b(0x08019CCA, 0x08019CDE) + NOP_2,
            master_norm_va=0x08019D34, master_norm_orig=bytes.fromhex("4f4a9af80010"),
            master_norm_new=t16_mov_reg(2, 0) + t16_b(0x08019D36, 0x08019D4A) + NOP_2,
            master_fec_va=0x08019D66, master_fec_orig6=bytes.fromhex("a2eb0000c2b2"),
            cam_id_ram=0x200005CB, fec_arr_ram=0x2000059A, ttl_raw_ram=0x200005BF, hss2_cam_cls_ram=0x2000063A,
        ),
    ),
    "it30proc": SpeedliteNativeTTLSpec(
        device_id="it30proc", brand="canon", proto_hi=0x10, base=0x0800C000, cave_va=0x080A8000,
        send_prop_va=0x08018918, delay_us_va=0x080280D8,
        hss_ram=0x20000E29, hss_mode="nz",
        b9_sites=((0x0801D6CE, "fbf723f9"),),
        canon=CanonSpec(
            norm_tbl_ldrb_va=0x0800CF3E, norm_tbl_orig2=bytes.fromhex("895c"), norm_tbl_new2=bytes.fromhex("0021"),
            norm_extra_va=0x0800CF46, norm_extra_orig4=bytes.fromhex("07f001f9"),
            norm_extra_new4=t16_mov_reg(0, 7) + t16_b(0x0800CF48, 0x0800CF8E),
            norm_fec_va=0x0800CFBE, norm_fec_orig4=bytes.fromhex("401ac0b2"), norm_fec_mode="r0_r1",
            hss_tbl_ldrb_va=0x0800D114, hss_tbl_orig2=bytes.fromhex("895c"), hss_tbl_new2=bytes.fromhex("0021"),
            hss_class_va=0x0800D11C, hss_class_orig4=bytes.fromhex("07f016f8"),
            hss_class_new4=t16_mov_reg(0, 7) + t16_b(0x0800D11E, 0x0800D14A),
            hss_fec_va=0x0800D172, hss_fec_orig4=bytes.fromhex("401ac0b2"),
            hss2_bias_va=0x0800D29E, hss2_bias_orig2=bytes.fromhex("0229"),
            hss2_bias_new2=t16_b(0x0800D29E, 0x0800D2C4),
            master_hss_va=0x0801D624, master_hss_orig=bytes.fromhex("164a9af80010"),
            master_hss_new=t16_mov_reg(2, 0) + t16_b(0x0801D626, 0x0801D63A) + NOP_2,
            master_norm_va=0x0801D690, master_norm_orig=bytes.fromhex("4f4a9af80010"),
            master_norm_new=t16_mov_reg(2, 0) + t16_b(0x0801D692, 0x0801D6A6) + NOP_2,
            master_fec_va=0x0801D6C2, master_fec_orig6=bytes.fromhex("a2eb0000c2b2"),
            cam_id_ram=0x200005DB, fec_arr_ram=0x200005AA, ttl_raw_ram=0x200005CF, hss2_cam_cls_ram=0x2000064C,
        ),
    ),

    # ------------------------------------------------------------------
    # Leica (Proto 0x60): iT30Pro L（主控 Master 0xE0/0xE5 + HS STM32F0 全 9 处缺陷根治）
    # ------------------------------------------------------------------
    "it30prol": SpeedliteNativeTTLSpec(
        device_id="it30prol", brand="leica", proto_hi=0x60, base=0x0800C000, cave_va=0x080A8000,
        send_prop_va=0x08018774, delay_us_va=0x080279FC,
        hss_ram=0x20000E2D, hss_mode="nz",
        b9_sites=((0x0801CF40, "fbf718fc"), (0x0801D15C, "fbf70afb")),
        helper0_va=0x0800C788, helper1_va=0x0800C830,
        leica_hs_file_off=0x0A0000, leica_hs_base=0x08002000,
    ),
}

IT32_DEVICES = ("it32", "it32_wz")


def is_supported(device_id: str) -> bool:
    """判断 device_id 是否受双 MCU 机顶原版 TTL 修复与 Master 0xE0..0xE5 发射支持。"""
    return device_id in SPEEDLITE_NATIVE_TTL_SPECS or device_id in IT32_DEVICES


# ==============================================================================
# 3. 机器码构建器（主控 CM4 代码洞 + 品牌原位补丁 + Leica HS / iT32 X5 CM0 补丁）
# ==============================================================================

def _emit_nikon_helper(a: _MiniAsm, cam_fec_ram: int, iso_ram: int, is_hss: bool) -> None:
    """在主控代码洞生成 Nikon 32-bit 有符号饱和 TTL 计算助手（Normal / HSS）。"""
    # 输入: r0 = raw_u8, r1 = grp_fec_u8
    # 输出: r0 = Normal clamp([0x00, 0xFF]) / HSS (clamp([0xC0, 0x17F]) & 0xFF)
    a.emit(t32_mov32(2, cam_fec_ram))
    a.emit(t16_ldrb(2, 2))
    a.emit(t16_sxtb(2, 2))
    a.emit(t32_rsb_imm8(2, 2, 0x1E))          # 0x1E - sxtb(cam_fec)
    a.emit(t32_add_reg_lsl(0, 0, 2, 1))       # r0 += (0x1E - cam_fec) << 1

    a.emit(t16_sxtb(1, 1))
    a.emit(t32_rsb_imm8(1, 1, 0x12))          # 0x12 - sxtb(grp_fec)
    a.emit(t32_add_reg_lsl(0, 0, 1, 1))       # r0 += (0x12 - grp_fec) << 1

    a.emit(t32_mov32(2, iso_ram))
    a.emit(t16_ldrb(2, 2))                    # unsigned iso_u8 (0..0xFF, 不在 >0x60 强制归零!)
    a.emit(t32_rsb_imm8(2, 2, 0x60))          # signed (0x60 - iso_u8)
    a.emit(t32_add_reg_lsl(0, 0, 2, 1))       # r0 += (0x60 - iso_u8) << 1

    if not is_hss:
        a.emit(t16_subs_imm8(0, 0xC8))        # signed s - 0xC8
        a.emit(t16_cmp_imm(0, 0))
        a.emit(t16_it(COND_LT, 0x8))
        a.emit(t16_movs(0, 0))
        a.emit(t16_cmp_imm(0, 0xFF))
        a.emit(t16_it(COND_GT, 0x8))
        a.emit(t16_movs(0, 0xFF))
        a.emit(t16_sxth(0, 0))
    else:
        a.emit(t16_subs_imm8(0, 0x38))        # signed s - 0x38
        a.emit(t16_cmp_imm(0, 0xC0))
        a.emit(t16_it(COND_LT, 0x8))
        a.emit(t16_movs(0, 0xC0))
        a.emit(t32_movw(1, 0x017F))
        a.emit(struct.pack("<H", 0x4288))     # cmp r0, r1
        a.emit(t16_it(COND_GT, 0x8))
        a.emit(t16_mov_reg(0, 1))
        a.emit(t16_uxtb(0, 0))
    a.emit(b"\x70\x47")                       # bx lr


def _build_nikon_oncam_iso_patch18(reg: int) -> bytes:
    """构造 18 B 原位替换：消除 Nikon 机顶本地 Normal/HSS `ISO > 0x60` 强制归零 Bug。"""
    # rsb.w rX, rX, #0x60 (4B)
    # add.w r0, r0, rX, lsl #1 (4B)
    # cmp r0, #0 (2B); it lt (2B); movlt r0, #0 (2B); nop (2B); nop (2B) = 18B
    out = (
        t32_rsb_imm8(reg, reg, 0x60)
        + t32_add_reg_lsl(0, 0, reg, 1)
        + t16_cmp_imm(0, 0)
        + t16_it(COND_LT, 0x8)
        + t16_movs(0, 0)
        + NOP_2
        + NOP_2
    )
    assert len(out) == 18
    return out


def _emit_canon_sat_sub(a: _MiniAsm, dst_reg: int, fec_reg: int, resume_va: int) -> None:
    """叶安全 `B.W` Canon FEC 32-bit 有符号饱和减法：`dst = clamp_i32(dst - sxtb(fec), 0, 0xFF)`。"""
    a.emit(t16_sxtb(fec_reg, fec_reg))
    a.emit(t16_subs_reg(dst_reg, dst_reg, fec_reg))
    a.emit(t16_cmp_imm(dst_reg, 0))
    a.emit(t16_it(COND_LT, 0x8))
    a.emit(t16_movs(dst_reg, 0))
    a.emit(t16_cmp_imm(dst_reg, 0xFF))
    a.emit(t16_it(COND_GT, 0x8))
    a.emit(t16_movs(dst_reg, 0xFF))
    a.bw_abs(resume_va)


# The low byte is the compatibility value. The high byte carries any
# negative compensation lost at the B9 floor to the E5 encoder only.
# The two V100 slots are also called by the Gr extension for D/E.
V100_GROUP_METER = 0x080CE100
V100_HSS_METER = 0x080CE180


def _meter_code(spec: SpeedliteNativeTTLSpec, at: int, helper: int, rc9: bool):
    """Wrap only the per-group FEC call. Leave local and preflash calls alone."""
    a = _MiniAsm(at)
    linear = spec.brand in ("sony", "leica")
    if linear:
        # A high input plus FEC can exceed the final UXTB. Evaluate 64
        # units lower in the linear region and saturate after adding back.
        a.emit(t16_cmp_imm(0, 215 if spec.brand == "sony" else 225))
        a.bcond_lbl(COND_HI, "high")
    if rc9:
        # The RC9 standard-only branch needs only the low byte.
        a.emit(t32_mov32(2, 0x1000FE88))
        a.emit(t16_ldrb(2, 2))
        a.emit(t16_lsls(2, 2, 30))
        a.bcond_lbl(COND_PL, "ordinary")
    if linear:
        a.emit(t16_cmp_imm(0, 30))
        a.bcond_lbl(COND_HS, "ordinary")
    a.emit(t16_cmp_imm(1, 0))
    a.bcond_lbl(COND_EQ, "ordinary")
    a.emit(t16_cmp_imm(1, 18))  # positive FEC is encoded as a negative byte
    a.bcond_lbl(COND_HI, "ordinary")
    a.emit(t16_push([4, 5, 6], lr=True))
    a.emit(t16_mov_reg(4, 0))
    a.emit(t16_mov_reg(5, 1))
    a.bl_abs(helper)
    if linear:
        # The ROM helper is pure. Evaluate 30 units higher (30..59),
        # outside the clipped range. Preserve the native camera control
        # flag and both sync biases without a second copy of the tables.
        a.emit(t16_mov_reg(6, 0))
        a.emit(t16_mov_reg(0, 4))
        a.emit(t16_adds_imm8(0, 30))
        a.emit(t16_mov_reg(1, 5))
        a.bl_abs(helper)
        a.emit(t16_subs_imm8(0, 30))
        a.emit(t16_subs_reg(0, 6, 0))
    else:
        # F/O use a nonlinear gain curve, followed by symmetric FEC.
        # Only the zero result needs recovery. Keep gain fixed and use
        # the native neutral and opposite detents, including any camera
        # suppression of group compensation. Loss = opposite - 2*neutral.
        a.emit(t16_cmp_imm(0, 0))
        a.bcond_lbl(COND_NE, "done")
        a.emit(t16_mov_reg(0, 4))
        a.emit(t16_movs(1, 0))
        a.bl_abs(helper)
        a.emit(t16_lsls(6, 0, 1))
        a.emit(t16_mov_reg(0, 4))
        a.emit(t32_rsb_imm8(1, 5, 0))
        a.emit(t16_uxtb(1, 1))
        a.bl_abs(helper)
        a.emit(t16_subs_reg(0, 0, 6))
        a.emit(t16_movs(6, 0))
    a.emit(t16_cmp_imm(0, 30))
    a.emit(t16_it(COND_HI, 8))
    a.emit(t16_movs(0, 0))  # no correction outside the valid 0..30 interval
    a.emit(t16_lsls(0, 0, 8))
    a.emit(t16_adds_reg(0, 6, 0))
    a.label("done")
    a.emit(t16_pop([4, 5, 6], pc=True))
    a.label("ordinary")
    a.bw_abs(helper)
    if linear:
        a.label("high")
        a.emit(t16_push([4], lr=True))
        a.emit(t16_subs_imm8(0, 64))
        a.bl_abs(helper)
        a.emit(t16_adds_imm8(0, 64))
        a.emit(t16_cmp_imm(0, 255))
        a.emit(t16_it(COND_HI, 8))
        a.emit(t16_movs(0, 255))
        a.emit(t16_pop([4], pc=True))
    return a.finish()[0]


def _decode_meter(a: _MiniAsm):
    # r5 = original compatibility byte, r7 = signed meter for E5.
    a.emit(bytes.fromhex("2f0a"))  # lsrs r7,r5,#8
    a.emit(t16_uxtb(5, 5))
    a.emit(t16_subs_reg(7, 5, 7))


def _meter_hooks(spec: SpeedliteNativeTTLSpec, normal: int, high: int):
    # The first B9 caller is the broadcast preflash. In the group loop
    # the two sync arms share a single UXTB, except S (one helper).
    at = spec.b9_sites[1][0]
    wide = spec.device_id in ("v100f", "v480f", "it30prol")
    call = at - (14 if wide else 12)
    helper = spec.helper1_va or spec.helper0_va
    yield (call, t32_bl(call, helper) + t16_uxtb(2, 0),
           t32_bl(call, high) + t16_mov_reg(2, 0), "Preserve group FEC through the linear conversion")
    if spec.helper1_va:
        site = at + (14 if spec.device_id == "it30prof" else 12)
        yield (site, t32_bl(site, spec.helper0_va), t32_bl(site, normal), "Normal group compensation")
    if len(spec.b9_sites) == 3:
        # O uses a separate normal-only B9 / BC branch. BC skips the call.
        site = spec.b9_sites[2][0] - 26
        yield (site, t32_bl(site, spec.helper0_va) + t16_uxtb(2, 0),
               t32_bl(site, normal) + t16_mov_reg(2, 0), "Group compensation in the mixed mode loop")


def v100_meter_patches(device):
    spec = SPEEDLITE_NATIVE_TTL_SPECS[device]
    for at, helper in ((V100_GROUP_METER, spec.helper0_va), (V100_HSS_METER, spec.helper1_va)):
        if not helper:
            continue
        blob = _meter_code(spec, at, helper, True)
        if len(blob) > V100_HSS_METER - V100_GROUP_METER:
            raise ValueError(f"{device} meter helper overflow")
        yield at, b"\xff" * len(blob), blob, "Signed group compensation"
    yield from _meter_hooks(spec, V100_GROUP_METER, V100_HSS_METER if spec.helper1_va else V100_GROUP_METER)
    a = _MiniAsm(V100_HSS_METER + 128)
    if device == "v100s":
        # RC9 S computes E5 before sending B9.
        _decode_meter(a)
        a.emit(t16_cmp_imm(6, 0))  # displaced flags for the following ITE
        site, original = 0x080BCD08, "2f46002e"
    else:
        # F/O send B9 first. Keep the full pair in r5 until E5.
        site = 0x080BCD36 if device == "v100f" else 0x080BCD4C
        yield site - 10, t16_mov_reg(2, 5), t16_uxtb(2, 5), "Send the compatibility byte only"
        a.emit(bytes.fromhex("2b0a"))  # lsrs r3,r5,#8
        a.emit(t16_uxtb(2, 5))
        a.emit(t16_subs_reg(2, 2, 3))
        a.emit(t16_subs_reg(2, 2, 6))
        a.emit(t16_lsls(2, 2, 2))  # displaced sign for the following ITE
        original = "aa1b9200"
    a.emit(bytes.fromhex("7047"))
    blob, _ = a.finish()
    yield a.base_va, b"\xff" * len(blob), blob, "RC9 signed group meter"
    yield site, bytes.fromhex(original), t32_bl(site, a.base_va), "RC9 group meter entry"


def _emit_master_tx_b9_hook(a: _MiniAsm, spec: SpeedliteNativeTTLSpec, *, gr: bool) -> None:
    """在主控代码洞生成 Master `0xE0` + `0xB9` + `0xE5` 双兼容发射钩子。

    调用约定（完全匹配原版 `BL send_prop(r0=grp, r1=key, r2=val)`）：
    1. 若 `r1 != 0xB9`（覆盖 OM 合并 `0xB9/0xBC` 调用点），直接尾跳回原版 `send_prop`；
    2. `TX 1`: `send_prop(0x50, 0xE0, proto_hi | is_hss)` + `delay_us(20)`；
    3. `TX 2`: `send_prop(grp, 0xB9, fixed_b9)`（原版未打补丁从灯 100% 兼容）；
    4. 若 `grp != 0x50`（规避 `(0x50, 0xE5)` 预闪掩码语义冲突）：
       `delay_us(20)` + 精确换算 8 u/EV `eff_b0` + `TX 3`: `send_prop(grp, 0xE5, eff_b0)`。
    """
    a.label("master_tx_b9")
    a.emit(t16_cmp_imm(1, 0xB9))
    a.bcond_w_abs(COND_NE, spec.send_prop_va)

    if gr:
        # iT30 Pro: read the explicit choice before preparing extension
        # headers or waits. Preserve signed meter metadata for linear TX.
        a.emit(t32_mov32(3, 0x2001FF94))
        a.emit(t16_ldrb(3, 3))
        a.emit(t16_lsls(3, 3, 28))
        a.bcond_lbl(COND_MI, "gr_linear")
        a.emit(t16_uxtb(2, 2))
        a.bw_abs(spec.send_prop_va)
        a.label("gr_linear")

    a.emit(t16_push([4, 5, 6, 7], lr=True))
    a.emit(t16_mov_reg(4, 0))                 # r4 = grp
    a.emit(t16_mov_reg(5, 2))                 # r5 = b9_val (0..0xFF)

    if spec.brand in _BRAND_10EV_OFFS:
        _decode_meter(a)

    if spec.device_id in compact.LAYOUT:
        # Keep the hot-shoe correction and low B9 byte in either mode.
        # An uninitialised or invalid byte must never select the extension.
        a.emit(t32_mov32(3, compact.LAYOUT[spec.device_id][0] + compact.TX))
        a.emit(t16_ldrb(3, 3))
        a.emit(t16_cmp_imm(3, 1))
        a.bcond_lbl(COND_EQ, "mtx_linear")
        a.emit(t16_mov_reg(2, 5))
        a.bl_abs(spec.send_prop_va)
        a.emit(t16_pop([4, 5, 6, 7], pc=True))
        a.label("mtx_linear")

    # 读取 is_hss -> r6 (0 或 1)
    a.emit(t32_mov32(0, spec.hss_ram))
    a.emit(t16_ldrb(0, 0))
    if spec.hss_mode == "eq_1a":
        a.emit(t16_cmp_imm(0, 0x1A))
        a.emit(t16_it(COND_EQ, 0xC))          # ite eq
        a.emit(t16_movs(6, 1))                # moveq r6, #1
        a.emit(t16_movs(6, 0))                # movne r6, #0
    else:
        a.emit(t16_cmp_imm(0, 0))
        a.emit(t16_it(COND_NE, 0x4))          # ite ne (cond=NE, lowbit=1 -> mask 0x4 = T,E!)
        a.emit(t16_movs(6, 1))                # movne r6, #1
        a.emit(t16_movs(6, 0))                # moveq r6, #0

    # TX 1: send_prop(0x50, 0xE0, proto_hi | is_hss)
    a.emit(t16_movs(0, 0x50))
    a.emit(t16_movs(1, 0xE0))
    a.emit(t32_orr_imm8(2, 6, spec.proto_hi))
    a.bl_abs(spec.send_prop_va)
    a.emit(t16_movs(0, 20))
    a.bl_abs(spec.delay_us_va)

    # TX 2: send_prop(grp, 0xB9, b9_val)
    a.emit(t16_mov_reg(0, 4))
    a.emit(t16_movs(1, 0xB9))
    a.emit(t16_mov_reg(2, 5))
    a.bl_abs(spec.send_prop_va)

    # grp == 0x50 不发 0xE5（避免与预闪活动掩码 (0x50, 0xE5) 冲突）
    a.emit(t16_cmp_imm(4, 0x50))
    a.bcond_lbl(COND_EQ, "mtx_done")

    a.emit(t16_movs(0, 20))
    a.bl_abs(spec.delay_us_va)

    # 计算统一 8 u/EV eff_b0 -> r2
    if spec.brand == "canon":
        a.emit(t16_mov_reg(2, 5))
    elif spec.brand == "nikon":
        # Normal: x = r5 - 0x3B; HSS: x = ((r5 + 0x80) & 0xFF) - 0x4B
        a.emit(t16_cmp_imm(6, 0))
        a.bcond_lbl(COND_NE, "mtx_nk_hss")
        a.emit(t16_mov_reg(0, 5))
        a.emit(t16_subs_imm8(0, 0x3B))
        a.b_lbl("mtx_nk_div")
        a.label("mtx_nk_hss")
        a.emit(t16_mov_reg(0, 5))
        a.emit(t16_adds_imm8(0, 0x80))
        a.emit(t16_uxtb(0, 0))
        a.emit(t16_subs_imm8(0, 0x4B))
        a.label("mtx_nk_div")
        a.emit(t16_lsls(0, 0, 1))             # num = x * 2 (sets N)
        a.emit(t16_it(COND_MI, 0xC))          # ite mi (仅测 N 标志，零依赖 V!)
        a.emit(t16_subs_imm8(0, 1))           # submi r0, #1
        a.emit(t16_adds_imm8(0, 1))           # addpl r0, #1
        a.emit(t16_movs(1, 3))
        a.emit(t32_sdiv(0, 0, 1))             # q = round(x * 2 / 3)
        a.emit(t16_adds_imm8(0, 0x70))
        a.emit(t16_cmp_imm(0, 0))
        a.emit(t16_it(COND_LT, 0x8))
        a.emit(t16_movs(0, 0))
        a.emit(t16_cmp_imm(0, 0xFF))
        a.emit(t16_it(COND_GT, 0x8))
        a.emit(t16_movs(0, 0xFF))
        a.emit(t16_mov_reg(2, 0))
    else:
        off_n, off_h = _BRAND_10EV_OFFS[spec.brand]
        if off_n == off_h:
            a.emit(t16_mov_reg(0, 7))
            a.emit(t16_subs_imm8(0, off_n))
        else:
            a.emit(t16_cmp_imm(6, 0))
            a.emit(t16_it(COND_EQ, 0xC))      # ite eq
            a.emit(t16_movs(1, off_n))        # moveq r1, #off_n
            a.emit(t16_movs(1, off_h))        # movne r1, #off_h
            a.emit(t16_subs_reg(0, 7, 1))     # signed group reading less sync bias
        a.emit(t16_lsls(0, 0, 2))             # num = x * 4 (sets N)
        a.emit(t16_it(COND_MI, 0xC))          # ite mi (仅测 N 标志，零依赖 V!)
        a.emit(t16_subs_imm8(0, 2))           # submi r0, #2
        a.emit(t16_adds_imm8(0, 2))           # addpl r0, #2
        a.emit(t16_movs(1, 5))
        a.emit(t32_sdiv(0, 0, 1))             # q = round(x * 4 / 5)
        a.emit(t16_adds_imm8(0, 0x70))
        a.emit(t16_cmp_imm(0, 0))
        a.emit(t16_it(COND_LT, 0x8))
        a.emit(t16_movs(0, 0))
        a.emit(t16_cmp_imm(0, 0xFF))
        a.emit(t16_it(COND_GT, 0x8))
        a.emit(t16_movs(0, 0xFF))
        a.emit(t16_mov_reg(2, 0))

    # TX 3: send_prop(grp, 0xE5, eff_b0)
    a.emit(t16_mov_reg(0, 4))
    a.emit(t16_movs(1, 0xE5))
    a.bl_abs(spec.send_prop_va)

    a.label("mtx_done")
    a.emit(t16_pop([4, 5, 6, 7], pc=True))


def _build_leica_hs_patches(
    base: int,
    hs_file_off: int,
    hs_base: int,
    cave_hs_va: int,
    p0_sites: tuple[tuple[int, int], ...],   # ((hs_va, dest_reg_1_or_2), ...)
    uxtb_conv2_va: int,
    uxtb_conv6_va: int,
    sub_conv2_va: int,
    sub_conv3_va: int,
    sub_conv3_reg: int,                      # 1 on it30prol, 2 on it32 Sub#5
    sub_conv3_mov_orig2: bytes,              # 2046 (mov r0,r4) or 2846 (mov r0,r5)
    tag: str,
) -> list[tuple[int, bytes, bytes, str]]:
    """生成 Leica STM32F0 热靴（iT30Pro L / iT32 X5L）全 9 处 TTL 缺陷修复补丁。"""
    def to_main_va(hs_va: int) -> int:
        return base + hs_file_off + (hs_va - hs_base)

    out: list[tuple[int, bytes, bytes, str]] = []

    # 1) 5× P0 +3 EV 负 FEC 下溢爆闪（每处精确 8 B 原位修复）
    for hs_va, reg in p0_sites:
        if reg == 2:
            orig8 = bytes.fromhex("1e2801d91e3882b2")
            new8 = bytes.fromhex("00221e3800d982b2")   # movs r2,#0; subs r0,#0x1e; bls +0; uxth r2,r0
        else:
            orig8 = bytes.fromhex("1e2801d91e3881b2")
            new8 = bytes.fromhex("00211e3800d981b2")   # movs r1,#0; subs r0,#0x1e; bls +0; uxth r1,r0
        out.append((
            to_main_va(hs_va), orig8, new8,
            "%s HS P0 +3EV 下溢修复 @ 0x%08X (r%d<=0x1E 归零)" % (tag, hs_va, reg),
        ))

    # 2) 2× 8-bit uxtb 回绕修复（每处 2 B 原位修复）
    out.append((
        to_main_va(uxtb_conv2_va), bytes.fromhex("c1b2"), bytes.fromhex("0100"),
        "%s HS Conv2 8-bit uxtb 回绕修复 @ 0x%08X (uxtb r1,r0 -> movs r1,r0)" % (tag, uxtb_conv2_va),
    ))
    out.append((
        to_main_va(uxtb_conv6_va), bytes.fromhex("c0b2"), NOP_2,
        "%s HS Conv6 8-bit uxtb 回绕修复 @ 0x%08X (uxtb r0,r0 -> nop)" % (tag, uxtb_conv6_va),
    ))

    # 3) 2× 16-bit (0x6F - val) 无符号下溢修复（22 B Thumb-1 饱和桩写入纯 0xFF 洞）
    stub_conv2_va = cave_hs_va
    # subs r0, r2, r0 (101a); subs r0, r0, r1 (401a); bpl +0 (00d5); movs r0, #0 (0020); uxth r1, r0 (81b2); bx lr (7047)
    stub_conv2 = bytes.fromhex("101a401a00d5002081b27047")
    stub_conv3_va = cave_hs_va + len(stub_conv2)
    # subs r0, r1, r0 (081a); bpl +0 (00d5); movs r0, #0 (0020); uxth r{1|2}, r0; bx lr (7047)
    uxth_c3 = t16_uxth(sub_conv3_reg, 0)
    stub_conv3 = bytes.fromhex("081a00d50020") + uxth_c3 + b"\x70\x47"
    cave_blob = stub_conv2 + stub_conv3
    assert len(cave_blob) == 22

    out.append((
        to_main_va(cave_hs_va), b"\xff" * len(cave_blob), cave_blob,
        "%s HS 16-bit 0x6F-val 饱和减法代码洞 22 B @ HS 0x%08X" % (tag, cave_hs_va),
    ))
    out.append((
        to_main_va(sub_conv2_va), bytes.fromhex("101a401a81b2"),
        t32_bl(sub_conv2_va, stub_conv2_va) + NOP_2,
        "%s HS Conv2 0x6F-val 下溢修复 @ 0x%08X -> BL 0x%08X" % (tag, sub_conv2_va, stub_conv2_va),
    ))
    orig_c3 = bytes.fromhex("081a") + uxth_c3 + sub_conv3_mov_orig2
    out.append((
        to_main_va(sub_conv3_va), orig_c3,
        t32_bl(sub_conv3_va, stub_conv3_va) + sub_conv3_mov_orig2,
        "%s HS Conv3 0x6F-val 下溢修复 @ 0x%08X -> BL 0x%08X" % (tag, sub_conv3_va, stub_conv3_va),
    ))
    return out


def _build_it32_x5_nikon_helper(fn_va: int, lit_cam_fec: int, lit_iso: int, is_hss: bool) -> bytes:
    """构造 72 B 原位替换的 Cortex-M0 Thumb-1 Nikon X5N 32-bit 有符号饱和助手。"""
    b = bytearray()

    def emit(raw: bytes) -> None:
        b.extend(raw)

    emit(t16_ldr_pc(2, fn_va + len(b), lit_cam_fec))
    emit(t16_ldrb(2, 2))
    emit(t16_sxtb(2, 2))
    emit(t16_movs(3, 0x1E))
    emit(t16_subs_reg(2, 3, 2))
    emit(t16_lsls(2, 2, 1))
    emit(t16_adds_reg(0, 0, 2))

    emit(t16_sxtb(1, 1))
    emit(t16_movs(2, 0x12))
    emit(t16_subs_reg(1, 2, 1))
    emit(t16_lsls(1, 1, 1))
    emit(t16_adds_reg(0, 0, 1))

    emit(t16_ldr_pc(2, fn_va + len(b), lit_iso))
    emit(t16_ldrb(2, 2))
    emit(t16_movs(3, 0x60))
    emit(t16_subs_reg(2, 3, 2))
    emit(t16_lsls(2, 2, 1))
    emit(t16_adds_reg(0, 0, 2))

    if not is_hss:
        emit(t16_subs_imm8(0, 0xC8))
        emit(struct.pack("<H", 0xD500))       # bpl +0 (skip movs r0, #0)
        emit(t16_movs(0, 0))
        emit(t16_cmp_imm(0, 0xFF))
        emit(struct.pack("<H", 0xD900))       # bls +0 (skip movs r0, #0xFF)
        emit(t16_movs(0, 0xFF))
        emit(t16_sxth(0, 0))
        emit(b"\x70\x47")                     # bx lr
    else:
        emit(t16_subs_imm8(0, 0x38))
        emit(t16_cmp_imm(0, 0xC0))
        emit(struct.pack("<H", 0xDA00))       # bge +0 (skip movs r0, #0xC0)
        emit(t16_movs(0, 0xC0))
        emit(t16_movs(1, 0xFF))
        emit(t16_adds_imm8(1, 0x80))          # r1 = 0x17F
        emit(struct.pack("<H", 0x4288))       # cmp r0, r1
        emit(struct.pack("<H", 0xDD00))       # ble +0 (skip mov r0, r1)
        emit(t16_mov_reg(0, 1))
        emit(t16_uxtb(0, 0))
        emit(b"\x70\x47")                     # bx lr

    assert len(b) <= 72, "Nikon X5N helper 超过 72 B: %d" % len(b)
    while len(b) < 72:
        b.extend(NOP_2)
    return bytes(b)


def _plan_it32_x5_patches(base: int) -> tuple[list[tuple[int, bytes, bytes, str]], dict[str, int]]:
    """为 iT32 / iT32_WZ 共享的 4 份嵌入式 X5 热靴固件生成全量原版 TTL 修复补丁（0 主控洞占用）。"""
    patches: list[tuple[int, bytes, bytes, str]] = []
    hs_base = 0x08002000

    def mva(slot_off: int, hs_va: int) -> int:
        return base + slot_off + (hs_va - hs_base)

    # 1) Sub#0 (0x0A0000, Nikon X5N): 原位修复 Normal + HSS ISO>0x60 强制归零与回绕
    n_norm_orig = bytes.fromhex(
        "114a1e2312789a1a5206120e10181222511a4906090e08180c490978602910d8"
        "6022511a4906090e0818c82802d30849884200d9c820c83880b2ff2802d9ff20"
        "00e0002000b27047"
    )
    n_hss_orig = bytes.fromhex(
        "114a1e2312789a1a5206120e10181222511a4906090e08180c490a78ff218031"
        "602a0ad860239a1a5206120e1018382803d3383880b2c02801d2c02002e08842"
        "00d90846c0b27047"
    )
    patches.append((
        mva(0x0A0000, 0x080028F8), n_norm_orig,
        _build_it32_x5_nikon_helper(0x080028F8, 0x08002940, 0x08002944, is_hss=False),
        "X5N(Nikon) Normal 32-bit 饱和重写 @ 0x080028F8 (消除 ISO>0x60 归零与回绕)",
    ))
    patches.append((
        mva(0x0A0000, 0x0800294C), n_hss_orig,
        _build_it32_x5_nikon_helper(0x0800294C, 0x08002994, 0x08002998, is_hss=True),
        "X5N(Nikon) HSS 32-bit 饱和重写 @ 0x0800294C (消除 ISO>0x60 钳底与回绕)",
    ))

    # 2) Sub#1 (0x0A8000, Fuji X5F): Gen1 暗部 +0.67EV 阶跃 + Gen0 亮部 uxtb 回绕
    patches.append((
        mva(0x0A8000, 0x080028D8), bytes.fromhex("0c38"), bytes.fromhex("1038"),
        "X5F(Fuji) Gen1 暗部 +0.67EV 阶跃断层修复 @ 0x080028D8 (subs #0x0c -> #0x10)",
    ))
    patches.append((
        mva(0x0A8000, 0x0800292E), bytes.fromhex("c0b2"), NOP_2,
        "X5F(Fuji) Gen0 Normal 亮部 uxtb 回绕修复 @ 0x0800292E",
    ))
    patches.append((
        mva(0x0A8000, 0x08002A5E), bytes.fromhex("c0b2"), NOP_2,
        "X5F(Fuji) Gen0 HSS 亮部 uxtb 回绕修复 @ 0x08002A5E",
    ))

    # 3) Sub#2 (0x0B0000, OM X5O): P0 +3EV 下溢 + 8× uxtb 亮部黑片
    patches.append((
        mva(0x0B0000, 0x08002A18), bytes.fromhex("1e29c2d91e39c8b2"), bytes.fromhex("00201e3900d9c8b2"),
        "X5O(OM) P0 +3EV 负 FEC 下溢爆闪修复 @ 0x08002A18 (<=0x1E 归零)",
    ))
    for hs_va, orig_h, new_h in (
        (0x0800288A, "d2b2", "00bf"),   # uxtb r2, r2 -> nop
        (0x0800289A, "c2b2", "0200"),   # uxtb r2, r0 -> movs r2, r0
        (0x080028AA, "c0b2", "00bf"),   # uxtb r0, r0 -> nop
        (0x080028DC, "d0b2", "1000"),   # uxtb r0, r2 -> movs r0, r2
        (0x080028EC, "c0b2", "00bf"),   # uxtb r0, r0 -> nop
        (0x08002A32, "c2b2", "0200"),   # uxtb r2, r0 -> movs r2, r0
        (0x08002A48, "c2b2", "0200"),   # uxtb r2, r0 -> movs r2, r0
        (0x08002A5A, "c0b2", "00bf"),   # uxtb r0, r0 -> nop
    ):
        patches.append((
            mva(0x0B0000, hs_va), bytes.fromhex(orig_h), bytes.fromhex(new_h),
            "X5O(OM) 亮部 8-bit uxtb 回绕黑片修复 @ 0x%08X" % hs_va,
        ))

    # 4) Sub#5 (0x0CB000, Leica X5L): 全 9 处缺陷修复（22 B 饱和桩置 0x08009300）
    patches.extend(_build_leica_hs_patches(
        base=base,
        hs_file_off=0x0CB000,
        hs_base=hs_base,
        cave_hs_va=0x08009300,
        p0_sites=(
            (0x080028D2, 2),
            (0x08002978, 2),
            (0x080029BA, 2),
            (0x080029F6, 1),
            (0x08002A38, 2),
        ),
        uxtb_conv2_va=0x080028FA,
        uxtb_conv6_va=0x08002A0E,
        sub_conv2_va=0x0800291E,
        sub_conv3_va=0x0800296C,
        sub_conv3_reg=2,
        sub_conv3_mov_orig2=bytes.fromhex("2846"),
        tag="X5L(Leica)",
    ))
    return patches, {"x5l_cave_va": 0x08009300}


def plan_patches(device_id: str, base: int, *, gr: bool = False) -> tuple[list[tuple[int, bytes, bytes, str]], dict[str, int]]:
    """为指定设备规划全部机顶原版 TTL 补丁项 `[(va, orig, new, desc), ...]` 与标签表。"""
    if device_id in IT32_DEVICES:
        return _plan_it32_x5_patches(base)

    spec = SPEEDLITE_NATIVE_TTL_SPECS[device_id]
    assert spec.base == base, "%s base 不匹配: 0x%08X != 0x%08X" % (device_id, spec.base, base)

    patches: list[tuple[int, bytes, bytes, str]] = []
    asm = _MiniAsm(spec.cave_va)

    # 1) 主控代码洞：Master 0xE0 + 0xB9 + 0xE5 双兼容发射钩子
    _emit_master_tx_b9_hook(asm, spec, gr=gr)

    # 2) 按品牌生成代码洞助手及原位补丁
    if spec.brand in _BRAND_10EV_OFFS:
        asm.align4()
        normal = high = asm.pc
        asm.emit(_meter_code(spec, normal, spec.helper0_va, False))
        if spec.helper1_va:
            high = asm.pc
            asm.emit(_meter_code(spec, high, spec.helper1_va, False))
        patches.extend(_meter_hooks(spec, normal, high))
    if spec.brand == "sony":
        patches.append((
            spec.p0_3ev_va, bytes.fromhex(spec.p0_3ev_orig10_hex), _P0_3EV_FIX10,
            "Sony P0 +3EV 负 FEC 下溢爆闪修复 @ 0x%08X (<=0x1E 归零)" % spec.p0_3ev_va,
        ))

    elif spec.brand == "om":
        patches.append((
            spec.p0_3ev_va, bytes.fromhex(spec.p0_3ev_orig10_hex), _P0_3EV_FIX10,
            "OM P0 +3EV 负 FEC 下溢爆闪修复 @ 0x%08X (<=0x1E 归零)" % spec.p0_3ev_va,
        ))
        for va in spec.uxtb_nop_vas:
            patches.append((
                va, bytes.fromhex("c0b2"), NOP_2,
                "OM 亮部 8-bit uxtb 回绕黑片修复 @ 0x%08X (uxtb r0,r0 -> nop)" % va,
            ))

    elif spec.brand == "fuji":
        patches.append((
            spec.fuji_gen1_0c38_va, bytes.fromhex("0c38"), bytes.fromhex("1038"),
            "Fuji Gen1 暗部 +0.67EV 阶跃断层修复 @ 0x%08X (subs #0x0c -> #0x10)" % spec.fuji_gen1_0c38_va,
        ))
        for va in spec.uxtb_nop_vas:
            patches.append((
                va, bytes.fromhex("c0b2"), NOP_2,
                "Fuji Gen0 亮部 8-bit uxtb 回绕修复 @ 0x%08X (uxtb r0,r0 -> nop)" % va,
            ))

    elif spec.brand == "nikon":
        asm.label("nikon_norm_fix")
        _emit_nikon_helper(asm, spec.nikon_cam_fec_ram, spec.nikon_iso_ram, is_hss=False)
        asm.label("nikon_hss_fix")
        _emit_nikon_helper(asm, spec.nikon_cam_fec_ram, spec.nikon_iso_ram, is_hss=True)
        for site in spec.nikon_oncam_iso_sites:
            patches.append((
                site.va, bytes.fromhex(site.orig18_hex), _build_nikon_oncam_iso_patch18(site.reg),
                "Nikon 机顶本地 ISO>0x60 强制归零修复 @ 0x%08X (32-bit 有符号饱和)" % site.va,
            ))

    elif spec.brand == "canon":
        c = spec.canon
        assert c is not None
        asm.label("canon_sat_m_fec")
        _emit_canon_sat_sub(asm, dst_reg=2, fec_reg=0, resume_va=c.master_fec_va + 6)
        asm.label("canon_sat_norm_fec")
        if c.norm_fec_mode == "r0_r1":
            _emit_canon_sat_sub(asm, dst_reg=0, fec_reg=1, resume_va=c.norm_fec_va + 4)
        else:
            _emit_canon_sat_sub(asm, dst_reg=2, fec_reg=0, resume_va=c.norm_fec_va + 4)
        asm.label("canon_sat_hss_fec")
        _emit_canon_sat_sub(asm, dst_reg=0, fec_reg=1, resume_va=c.hss_fec_va + 4)

        patches.append((
            c.norm_tbl_ldrb_va, c.norm_tbl_orig2, c.norm_tbl_new2,
            "Canon 机顶 Normal 旁路 NORM_CAM_TBL 机身偏置 @ 0x%08X" % c.norm_tbl_ldrb_va,
        ))
        if c.norm_extra_va:
            patches.append((
                c.norm_extra_va, c.norm_extra_orig4, c.norm_extra_new4,
                "Canon 机顶 Normal 旁路硬编码 cam_class/cam_id 偏置 switch @ 0x%08X" % c.norm_extra_va,
            ))
        patches.append((
            c.hss_tbl_ldrb_va, c.hss_tbl_orig2, c.hss_tbl_new2,
            "Canon 机顶 HSS 旁路 HSS_CAM_TBL 机身偏置 @ 0x%08X" % c.hss_tbl_ldrb_va,
        ))
        patches.append((
            c.hss_class_va, c.hss_class_orig4, c.hss_class_new4,
            "Canon 机顶 HSS 旁路硬编码 cam_class 偏置 switch @ 0x%08X" % c.hss_class_va,
        ))
        patches.append((
            c.hss2_bias_va, c.hss2_bias_orig2, c.hss2_bias_new2,
            "Canon 机顶第二 HSS 路径旁路硬编码 cam_id/cam_class 偏置 @ 0x%08X" % c.hss2_bias_va,
        ))
        patches.append((
            c.master_hss_va, c.master_hss_orig, c.master_hss_new,
            "Canon Master HSS 旁路 HSS_CAM_TBL 与 extra_hss 偏置 @ 0x%08X" % c.master_hss_va,
        ))
        patches.append((
            c.master_norm_va, c.master_norm_orig, c.master_norm_new,
            "Canon Master Normal 旁路 NORM_CAM_TBL 与 extra_norm 偏置 @ 0x%08X" % c.master_norm_va,
        ))

    elif spec.brand == "leica":
        patches.extend(_build_leica_hs_patches(
            base=base,
            hs_file_off=spec.leica_hs_file_off,
            hs_base=spec.leica_hs_base,
            cave_hs_va=0x080067C4,
            p0_sites=(
                (0x080025A2, 2),
                (0x08002648, 1),
                (0x0800268A, 2),
                (0x080026C6, 2),
                (0x08002708, 2),
            ),
            uxtb_conv2_va=0x080025CA,
            uxtb_conv6_va=0x080026DE,
            sub_conv2_va=0x080025EE,
            sub_conv3_va=0x0800263C,
            sub_conv3_reg=1,
            sub_conv3_mov_orig2=bytes.fromhex("2046"),
            tag="Leica(iT30ProL)",
        ))

    cave_blob, labels = asm.finish()
    labels["cave_va"] = spec.cave_va
    labels["cave_size"] = len(cave_blob)

    # 3) 需要引用代码洞标签的跳转钩子（全部为叶安全 B.W 或替换既有 BL send_prop）
    if spec.brand == "nikon":
        patches.append((
            spec.helper0_va, bytes.fromhex("134a1278"), t32_bw(spec.helper0_va, labels["nikon_norm_fix"]),
            "Nikon Master Normal 助手 -> B.W 0x%08X (32-bit 饱和，消除 ISO>0x60 归零)" % labels["nikon_norm_fix"],
        ))
        patches.append((
            spec.helper1_va, bytes.fromhex("134a1278"), t32_bw(spec.helper1_va, labels["nikon_hss_fix"]),
            "Nikon Master HSS 助手 -> B.W 0x%08X (32-bit 饱和，消除 ISO>0x60 钳底与回绕)" % labels["nikon_hss_fix"],
        ))
    elif spec.brand == "canon":
        c = spec.canon
        assert c is not None
        patches.append((
            c.master_fec_va, c.master_fec_orig6,
            t32_bw(c.master_fec_va, labels["canon_sat_m_fec"]) + NOP_2,
            "Canon Master FEC 32-bit 饱和减法 -> B.W 0x%08X" % labels["canon_sat_m_fec"],
        ))
        patches.append((
            c.norm_fec_va, c.norm_fec_orig4,
            t32_bw(c.norm_fec_va, labels["canon_sat_norm_fec"]),
            "Canon 机顶 Normal FEC 32-bit 饱和减法 -> B.W 0x%08X" % labels["canon_sat_norm_fec"],
        ))
        patches.append((
            c.hss_fec_va, c.hss_fec_orig4,
            t32_bw(c.hss_fec_va, labels["canon_sat_hss_fec"]),
            "Canon 机顶 HSS FEC 32-bit 饱和减法 -> B.W 0x%08X" % labels["canon_sat_hss_fec"],
        ))

    for b9_va, orig4_hex in spec.b9_sites:
        patches.append((
            b9_va, bytes.fromhex(orig4_hex), t32_bl(b9_va, labels["master_tx_b9"]),
            "Master 0xB9 发射点 @ 0x%08X -> BL 0x%08X (0xE0[0x%02X|hss] + 0xB9 + 0xE5)"
            % (b9_va, labels["master_tx_b9"], spec.proto_hi),
        ))

    # 4) 写入独立主控代码洞（纯 0xFF 断言）
    patches.append((
        spec.cave_va, b"\xff" * len(cave_blob), cave_blob,
        "机顶原版 TTL 与 Master 0xE0/0xE5 代码洞 %d B @ 0x%08X" % (len(cave_blob), spec.cave_va),
    ))
    return patches, labels


# ==============================================================================
# 4. Unicorn 真机器码全路径验证套件（Cortex-M4 主控 + Cortex-M0 热靴）
# ==============================================================================

def _uc_map_cm4(payload: bytes, base: int):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
    from unicorn.arm_const import UC_ARM_REG_SP

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    flash_sz = ((len(payload) + 0xFFFF) // 0x10000) * 0x10000
    uc.mem_map(base, flash_sz)
    uc.mem_write(base, payload)
    uc.mem_map(0x20000000, 0x20000)
    uc.mem_map(0x08FF0000, 0x10000)           # Sentinel 返回页
    uc.reg_write(UC_ARM_REG_SP, 0x2001E000)
    return uc


def _uc_map_cm0(hs_blob: bytes, hs_base: int = 0x08002000):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
    from unicorn.arm_const import UC_ARM_REG_SP

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(hs_base, 0x10000)
    uc.mem_write(hs_base, hs_blob)
    uc.mem_map(0x20000000, 0x4000)
    uc.mem_map(0x08FF0000, 0x10000)
    uc.reg_write(UC_ARM_REG_SP, 0x20003800)
    return uc


def _uc_run_master_tx_hook(
    spec: SpeedliteNativeTTLSpec,
    payload: bytes,
    base: int,
    hook_va: int,
    grp: int,
    key_b: int,
    val: int,
    hss_raw_val: int,
    *, linear=1, rx=0,
) -> tuple[list[tuple[int, int, int]], list[int]]:
    """真机器码运行 `master_tx_b9` 钩子，拦截 `send_prop` 与 `delay_us` 并记录完整调用序列。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_LR, UC_ARM_REG_PC,
    )

    sentinel = 0x08FF0100
    uc = _uc_map_cm4(payload, base)
    if spec.device_id.startswith("it30pro"):
        uc.mem_write(0x2001FF94, bytes([8]))  # explicit linear mode for the dual-frame vectors
    uc.mem_write(spec.hss_ram, bytes([hss_raw_val & 0xFF]))
    if spec.device_id in compact.LAYOUT:
        address = compact.LAYOUT[spec.device_id][0] + compact.TX
        uc.mem_map(address & ~4095, 4096)
        uc.mem_write(address, bytes([linear, rx]))

    sent: list[tuple[int, int, int]] = []
    delays: list[int] = []

    def on_code(u, addr, _sz, _ud):
        if addr == spec.send_prop_va:
            r0 = u.reg_read(UC_ARM_REG_R0) & 0xFF
            r1 = u.reg_read(UC_ARM_REG_R1) & 0xFF
            r2 = u.reg_read(UC_ARM_REG_R2) & 0xFF
            sent.append((r0, r1, r2))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)
        elif addr == spec.delay_us_va:
            delays.append(u.reg_read(UC_ARM_REG_R0))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)

    uc.hook_add(UC_HOOK_CODE, on_code, begin=spec.send_prop_va, end=spec.send_prop_va)
    uc.hook_add(UC_HOOK_CODE, on_code, begin=spec.delay_us_va, end=spec.delay_us_va)
    uc.reg_write(UC_ARM_REG_R0, grp & 0xFF)
    uc.reg_write(UC_ARM_REG_R1, key_b & 0xFF)
    uc.reg_write(UC_ARM_REG_R2, val & 0xFF)
    uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
    uc.emu_start(hook_va | 1, sentinel, 0, 5000)
    return sent, delays


def _verify_leica_cm0_converters(
    hs_blob: bytes,
    hs_base: int,
    conv_vas: tuple[int, int, int, int, int, int],
    base_ram: int,
    check,
    tag: str,
) -> None:
    """Unicorn Cortex-M0 实测 Leica 热靴 6 路转换器：5× +3EV 下溢 + 2× uxtb 回绕 + 2× 0x6F-val 下溢。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR, UC_ARM_REG_SP

    sentinel = 0x08FF0100
    uc = _uc_map_cm0(hs_blob, hs_base)

    def run_conv(fn_va: int, raw: int, fec: int, ram_base: int = 0xA1) -> int:
        uc.mem_write(base_ram, bytes([ram_base & 0xFF]))
        uc.reg_write(UC_ARM_REG_SP, 0x20003800)
        uc.reg_write(UC_ARM_REG_R0, raw & 0xFF)
        uc.reg_write(UC_ARM_REG_R1, fec & 0xFF)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.emu_start(fn_va | 1, sentinel, 0, 4000)
        return uc.reg_read(UC_ARM_REG_R0) & 0xFFFF

    c1, c2, c3, c4, c5, c6 = conv_vas

    # 1) P0 +3EV 负 FEC (fec=0x12 -> 0 -> -3EV) 下溢实测（原版返回未扣 0x1E 的大值，修复后归 0）
    #    - Conv3: ram_base=0xB0, raw=0x16 -> (0xB0+0x16-0xA1)=0x25 -> 0x25*10/3=123 > 0x6F -> 0x6F-123 下溢!
    #    - Conv3 (纯 +3EV): ram_base=0xA1, raw=0x1B -> 27*10/3=90 -> 0x6F-90=21 (<=0x1E) + fec(0x12)=0 -> 归 0!
    #    - Conv5: raw=0xF0 -> base=0x65-0x50-0x0A=0x0B + fec(0x12)=0 -> <=0x1E -> 归 0（原版返 0x0B）!
    #    - Conv6: ram_base=0, raw=0x33 -> base=(0x39-0x33)*10/3=20 (0x14) + fec(0x12)=0 -> <=0x1E -> 归 0（原版返 0x14）!
    #    - Conv1 & Conv4 正常边界验证（raw=0x6E, fec=0x12 -> Conv1 clamp 0x1E, Conv4 0x28-0x1E=0x0A）
    r_c1 = run_conv(c1, 0x6E, 0x12)
    r_c3_3ev = run_conv(c3, 0x1B, 0x12, ram_base=0xA1)
    r_c4 = run_conv(c4, 0x6E, 0x12)
    r_c5_3ev = run_conv(c5, 0xF0, 0x12)
    r_c6_3ev = run_conv(c6, 0x33, 0x12, ram_base=0x00)
    # 2) 2× 16-bit (0x6F - val) 无符号下溢实测（原版返回 0xFFxx 爆闪，修复后饱和 0）
    r_c2_under = run_conv(c2, 0x30, 0x00, ram_base=0xB0)  # (0x30+0xB0-0xA1)=0x3F -> q=21 -> 0x6F-210 < 0 -> 0
    r_c3_under = run_conv(c3, 0x30, 0x00, ram_base=0xB0)  # (0x30+0xB0-0xA1)=0x3F -> 630/3=210 -> 0x6F-210 < 0 -> 0
    # 3) 2× 8-bit uxtb 回绕实测（raw + base >= 0x100，原版回绕成小值反推成全光爆闪，修复后保持暗部 0）
    r_c2_wrap = run_conv(c2, 0x70, 0x00, ram_base=0xB0)   # 0x70+0xB0=0x120 -> 原版 uxtb=0x20 -> clamp 0xA1 -> 0x6F(爆闪!)
    r_c6_wrap = run_conv(c6, 0x90, 0x00, ram_base=0x80)   # 0x90+0x80=0x110 -> 原版 uxtb=0x10 -> clamp 0x21 -> 80(爆闪!)

    ok = (
        r_c1 == 0x1E
        and r_c3_3ev == 0
        and r_c4 == 0x0A
        and r_c5_3ev == 0
        and r_c6_3ev == 0
        and r_c2_under == 0
        and r_c3_under == 0
        and r_c2_wrap == 0
        and r_c6_wrap == 0
    )
    check(
        ok,
        "Unicorn CM0 %s HS 全 9 处 TTL 修复: +3EV(c3=%d,c5=%d,c6=%d,c1=0x%X,c4=0x%X), "
        "0x6F下溢(c2=%d,c3=%d), uxtb回绕(c2=%d,c6=%d)"
        % (tag, r_c3_3ev, r_c5_3ev, r_c6_3ev, r_c1, r_c4, r_c2_under, r_c3_under, r_c2_wrap, r_c6_wrap),
    )


def _verify_it32_x5_unicorn(payload: bytes, base: int, check) -> None:
    """Unicorn Cortex-M0 实测 iT32 / iT32_WZ 内嵌 4 份 X5 热靴（Nikon/Fuji/OM/Leica）真机器码修复。"""
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR, UC_ARM_REG_SP

    hs_base = 0x08002000
    sentinel = 0x08FF0100

    # 1) X5N (Sub#0, 0x0A0000): ISO=0x6C (>0x60) Normal & HSS 不归零不钳底
    uc_n = _uc_map_cm0(payload[0x0A0000:0x0A8000], hs_base)
    uc_n.mem_write(0x20000136, b"\x00")       # cam_fec = 0
    uc_n.mem_write(0x20000172, b"\x6C")       # iso = 0x6C (>0x60)
    uc_n.reg_write(UC_ARM_REG_R0, 0xA0)
    uc_n.reg_write(UC_ARM_REG_R1, 0x00)
    uc_n.reg_write(UC_ARM_REG_LR, sentinel | 1)
    uc_n.emu_start(0x080028F8 | 1, sentinel, 0, 2000)
    rn_norm = uc_n.reg_read(UC_ARM_REG_R0) & 0xFFFF
    # 预期: 0xA0 + 0x3C + 0x24 + (-24) - 0xC8 = 0x20 (原版强制返回 0!)
    uc_n.reg_write(UC_ARM_REG_SP, 0x20003800)
    uc_n.reg_write(UC_ARM_REG_R0, 0xA0)
    uc_n.reg_write(UC_ARM_REG_R1, 0x00)
    uc_n.reg_write(UC_ARM_REG_LR, sentinel | 1)
    uc_n.emu_start(0x0800294C | 1, sentinel, 0, 2000)
    rn_hss = uc_n.reg_read(UC_ARM_REG_R0) & 0xFF
    # 预期: 0xA0 + 0x3C + 0x24 - 24 - 0x38 = 0xB0 -> clamp 0xC0; 改试 raw=0xD0 -> 0xE0 (原版强制 0xC0!)
    uc_n.reg_write(UC_ARM_REG_SP, 0x20003800)
    uc_n.reg_write(UC_ARM_REG_R0, 0xD0)
    uc_n.reg_write(UC_ARM_REG_R1, 0x00)
    uc_n.reg_write(UC_ARM_REG_LR, sentinel | 1)
    uc_n.emu_start(0x0800294C | 1, sentinel, 0, 2000)
    rn_hss_hi = uc_n.reg_read(UC_ARM_REG_R0) & 0xFF
    check(
        rn_norm == 0x20 and rn_hss == 0xC0 and rn_hss_hi == 0xE0,
        "Unicorn CM0 X5N(Nikon): ISO=0x6C(>0x60) Normal=0x%02X(期望0x20), HSS=0x%02X(期望0xE0, 非钳底0xC0)"
        % (rn_norm, rn_hss_hi),
    )

    # 2) X5F (Sub#1, 0x0A8000): Gen1 暗部无 +0.67EV 跳变 + Gen0 亮部无 uxtb 黑片
    c1 = payload[0x0A8000:0x0B0000]
    uc_f = _uc_map_cm0(c1, hs_base)
    # 查出 X5F helper0 literal pool: 0x080029C8=zoom_ram, 0x080029CC=zoom2_ram, 0x080029D0=gen_ram, 0x080029D4=tbl_va, 0x080029D8=sync_ram
    zoom_ram, _, gen_ram, tbl_va, sync_ram = struct.unpack_from("<5I", c1, 0x080029C8 - hs_base)
    tbl_g1_0 = c1[tbl_va + 11 - hs_base]
    uc_f.mem_write(zoom_ram, b"\x01")
    uc_f.mem_write(gen_ram, b"\x01")
    uc_f.mem_write(sync_ram, b"\x0A")

    def run_x5f(fn_va: int, raw: int, fec: int) -> int:
        uc_f.reg_write(UC_ARM_REG_SP, 0x20003800)
        uc_f.reg_write(UC_ARM_REG_R0, raw)
        uc_f.reg_write(UC_ARM_REG_R1, fec)
        uc_f.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc_f.emu_start(fn_va | 1, sentinel, 0, 3000)
        return uc_f.reg_read(UC_ARM_REG_R0) & 0xFF

    # X5F helper0 入口在 0x080028A0 (push {r4, r5, r6, lr})
    f_lo = run_x5f(0x080028A0, tbl_g1_0 + 0x10, 0x00)
    f_hi = run_x5f(0x080028A0, tbl_g1_0 + 0x11, 0x00)
    # Gen0 亮部回绕测试: raw=0xFC -> 0xFC - tbl[0] + 0x0A >= 0x100 -> 修复后饱和 0x58*10/8=0x6E
    uc_f.mem_write(gen_ram, b"\x00")
    f_bright = run_x5f(0x080028A0, 0xFC, 0x00)
    check(
        f_lo == 0 and f_hi == 1 and f_bright == 0x6E,
        "Unicorn CM0 X5F(Fuji): Gen1暗部连续 %d->%d(无+0.67EV跳变), Gen0亮部0xFC->0x%02X(无黑片)"
        % (f_lo, f_hi, f_bright),
    )

    # 3) X5O (Sub#2, 0x0B0000): P0 +3EV 下溢归 0 + 亮部 uxtb 饱和不黑片
    c2 = payload[0x0B0000:0x0B8000]
    uc_o = _uc_map_cm0(c2, hs_base)
    om_sync_ram, _, om_hss_ram = struct.unpack_from("<3I", c2, 0x08002A24 - hs_base)
    # X5O helper0 入口 0x08002868 (push {r4, r5, lr}), helper1 入口 0x08002A30
    def run_x5o(fn_va: int, raw: int, fec: int, sync_v: int, hss_p: int = 0x25) -> int:
        uc_o.mem_write(om_sync_ram, bytes([sync_v]))
        uc_o.mem_write(om_hss_ram, bytes([hss_p]))
        uc_o.reg_write(UC_ARM_REG_SP, 0x20003800)
        uc_o.reg_write(UC_ARM_REG_R0, raw)
        uc_o.reg_write(UC_ARM_REG_R1, fec)
        uc_o.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc_o.emu_start(fn_va | 1, sentinel, 0, 3000)
        return uc_o.reg_read(UC_ARM_REG_R0) & 0xFF

    o_3ev = run_x5o(0x08002868, 0x00, 0x12, sync_v=0x1A, hss_p=0x15)
    o_norm_bright = run_x5o(0x08002868, 0xF5, 0x00, sync_v=0x0A)
    o_hss_bright = run_x5o(0x08002A30, 0xF0, 0x00, sync_v=0x1A, hss_p=0x25)
    check(
        o_3ev == 0 and o_norm_bright == 0x6E and o_hss_bright == 0x64,
        "Unicorn CM0 X5O(OM): P0 +3EV归0(raw=0,-3EV->%d, 非原版26爆闪), Normal亮部0xF5->0x%02X, HSS亮部0xF0->0x%02X"
        % (o_3ev, o_norm_bright, o_hss_bright),
    )

    # 4) X5L (Sub#5, 0x0CB000): 全 9 处 Leica 缺陷修复
    _verify_leica_cm0_converters(
        hs_blob=payload[0x0CB000:0x0D3000],
        hs_base=hs_base,
        conv_vas=(0x080028A0, 0x080028EC, 0x08002948, 0x08002988, 0x080029C6, 0x08002A04),
        base_ram=0x20000258,
        check=check,
        tag="X5L(Leica)",
    )


def verify_unicorn(
    device_id: str,
    payload: bytes,
    base: int,
    check,
    enabled: bool = True,
    *, gr: bool = False,
) -> None:
    """对指定设备的机顶原版 TTL 补丁与 Master 0xE0/0xE5 发射执行 Unicorn 真机器码全路径验证。"""
    if not is_supported(device_id):
        return

    patches, labels = plan_patches(device_id, base, gr=gr)
    if not enabled:
        # 选项关闭时断言所有机顶 TTL 补丁点均 100% 保留原版字节
        restored_ok = all(
            payload[va - base : va - base + len(orig)] == orig
            for va, orig, _new, _desc in patches
        )
        check(restored_ok, "机顶原版 TTL 补丁已关闭(nonttl)：全部 %d 处钩子保持 100%% 原版字节" % len(patches))
        return

    if device_id in IT32_DEVICES:
        _verify_it32_x5_unicorn(payload, base, check)
        return

    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_R8, UC_ARM_REG_SB, UC_ARM_REG_SL, UC_ARM_REG_FP,
        UC_ARM_REG_IP, UC_ARM_REG_LR, UC_ARM_REG_SP,
    )

    spec = SPEEDLITE_NATIVE_TTL_SPECS[device_id]
    sentinel = 0x08FF0100

    # ------------------------------------------------------------------
    # (A) 逐品牌机顶原版 TTL 缺陷输入 -> 修复后精确安全输出 Unicorn 实测
    # ------------------------------------------------------------------
    if spec.brand == "sony":
        uc = _uc_map_cm4(payload, base)
        uc.mem_write(spec.hss_ram, b"\x1A")
        uc.mem_write(spec.sony_post_mode_ram, b"\x00")
        # 缺陷输入: raw=0x10, fec=0x12 (-3EV -> add 0 -> sum=0x10 <= 0x1E) -> 修复后归 0（原版返 0x10 爆闪!）
        uc.reg_write(UC_ARM_REG_R0, 0x10)
        uc.reg_write(UC_ARM_REG_R1, 0x12)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.emu_start(spec.helper0_va | 1, sentinel, 0, 3000)
        r_under = uc.reg_read(UC_ARM_REG_R0) & 0xFF
        # 正常输入: raw=0x30, fec=0x00 (+0EV -> add 0x1E -> 0x4E - 0x1E = 0x30)
        uc.reg_write(UC_ARM_REG_SP, 0x2001E000)
        uc.reg_write(UC_ARM_REG_R0, 0x30)
        uc.reg_write(UC_ARM_REG_R1, 0x00)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.emu_start(spec.helper0_va | 1, sentinel, 0, 3000)
        r_norm = uc.reg_read(UC_ARM_REG_R0) & 0xFF
        check(
            r_under == 0 and r_norm == 0x30,
            "Unicorn Sony 机顶 TTL 修复: P0 +3EV负FEC下溢(0x10,-3EV)->%d(期望0, 非0x10爆闪), 正常0EV->0x%02X"
            % (r_under, r_norm),
        )

    elif spec.brand == "om":
        uc = _uc_map_cm4(payload, base)

        def run_om(fn_va: int, raw: int, fec: int, sync_v: int, hss_p: int = 0x25) -> int:
            uc.mem_write(spec.hss_ram, bytes([sync_v]))
            uc.mem_write(spec.om_hss_param_ram, bytes([hss_p]))
            uc.reg_write(UC_ARM_REG_SP, 0x2001E000)
            uc.reg_write(UC_ARM_REG_R0, raw)
            uc.reg_write(UC_ARM_REG_R1, fec)
            uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
            uc.emu_start(fn_va | 1, sentinel, 0, 4000)
            return uc.reg_read(UC_ARM_REG_R0) & 0xFF

        # raw=0, hss_p=0x15 -> r0_pre=(0+0x16-7+6)=21 -> 21*10/8=26(0x1A<=0x1E); fec=0x12(-3EV) -> 归0（原版返26爆闪!）
        r_3ev = run_om(spec.helper0_va, 0x00, 0x12, sync_v=0x1A, hss_p=0x15)
        r_norm_br = run_om(spec.helper0_va, 0xF5, 0x00, sync_v=0x0A)
        r_hss0_br = run_om(spec.helper0_va, 0xF0, 0x00, sync_v=0x1A, hss_p=0x25)
        r_hss1_br = run_om(spec.helper1_va, 0xF0, 0x00, sync_v=0x1A, hss_p=0x25)
        want_norm_cap = (payload[(spec.uxtb_nop_vas[4] + 2) - base] * 10) // 8
        want_hss0_cap = (payload[(spec.uxtb_nop_vas[2] + 2) - base] * 10) // 8
        want_hss1_cap = (payload[(spec.uxtb_nop_vas[7] + 2) - base] * 10) // 8
        check(
            r_3ev == 0 and r_norm_br == want_norm_cap and r_hss0_br == want_hss0_cap and r_hss1_br == want_hss1_cap,
            "Unicorn OM 机顶 TTL 修复: P0 +3EV归0(raw=0,-3EV->%d, 非原版26爆闪), "
            "亮部uxtb饱和 Normal=0x%02X / HSS0=0x%02X / HSS1=0x%02X(无黑片)"
            % (r_3ev, r_norm_br, r_hss0_br, r_hss1_br),
        )

    elif spec.brand == "fuji":
        uc = _uc_map_cm4(payload, base)
        # 读出 Fuji 标定表地址（在 helper0 的 ldr.w ip, [pc, #0x124] -> literal @ helper0+0x148）
        tbl_va = struct.unpack_from("<I", payload, (spec.helper0_va + 0x148) - base)[0]
        tbl_g1_0 = payload[(tbl_va + 11) - base]

        def run_fuji(fn_va: int, raw: int, fec: int, gen: int) -> int:
            uc.mem_write(spec.fuji_zoom_ram, b"\x01")
            uc.mem_write(spec.fuji_gen_ram, bytes([gen]))
            uc.mem_write(spec.fuji_sync_ram, b"\x0A")
            uc.reg_write(UC_ARM_REG_SP, 0x2001E000)
            uc.reg_write(UC_ARM_REG_R0, raw)
            uc.reg_write(UC_ARM_REG_R1, fec)
            uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
            uc.emu_start(fn_va | 1, sentinel, 0, 4000)
            return uc.reg_read(UC_ARM_REG_R0) & 0xFF

        f_lo = run_fuji(spec.helper0_va, tbl_g1_0 + 0x10, 0x00, gen=1)
        f_hi = run_fuji(spec.helper0_va, tbl_g1_0 + 0x11, 0x00, gen=1)
        f_g0_n = run_fuji(spec.helper0_va, 0xFC, 0x00, gen=0)
        f_g0_h = run_fuji(spec.helper1_va, 0xFF, 0x00, gen=0)
        want_n_cap = (payload[(spec.uxtb_nop_vas[0] + 2) - base] * 10) // 8
        want_h_cap = (payload[(spec.uxtb_nop_vas[1] + 2) - base] * 10) // 8
        check(
            f_lo == 0 and f_hi == 1 and f_g0_n == want_n_cap and f_g0_h == want_h_cap,
            "Unicorn Fuji 机顶 TTL 修复: Gen1暗部连续 %d->%d(消除+0.67EV跳变), Gen0亮部 Norm=0x%02X / HSS=0x%02X"
            % (f_lo, f_hi, f_g0_n, f_g0_h),
        )

    elif spec.brand == "nikon":
        uc = _uc_map_cm4(payload, base)

        def run_nk(fn_va: int, raw: int, grp_fec: int, cam_fec: int, iso: int) -> int:
            uc.mem_write(spec.nikon_cam_fec_ram, bytes([cam_fec & 0xFF]))
            uc.mem_write(spec.nikon_iso_ram, bytes([iso & 0xFF]))
            uc.reg_write(UC_ARM_REG_SP, 0x2001E000)
            uc.reg_write(UC_ARM_REG_R0, raw & 0xFF)
            uc.reg_write(UC_ARM_REG_R1, grp_fec & 0xFF)
            uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
            uc.emu_start(fn_va | 1, sentinel, 0, 2000)
            return uc.reg_read(UC_ARM_REG_R0) & 0xFFFF

        # ISO=0x6C (>0x60) Normal: 0xA0 + 0x3C + 0x24 - 24 - 0xC8 = 0x20（原版返回 0！）
        r_hi_n = run_nk(spec.helper0_va, 0xA0, 0x00, 0x00, 0x6C)
        # ISO=0x30 (回归): 0xA0 + 0x3C + 0x24 + 0x60 - 0xC8 = 0x98（与原版 100% 一致）
        r_reg_n = run_nk(spec.helper0_va, 0xA0, 0x00, 0x00, 0x30)
        # 极端负 FEC + 高 ISO 饱和不回绕: raw=0x10, grp_fec=+18(0x12), cam_fec=+30(0x1E), iso=0x78 -> 0
        r_sat_n = run_nk(spec.helper0_va, 0x10, 0x12, 0x1E, 0x78)
        # ISO=0x6C (>0x60) HSS: raw=0xD0 -> 0xD0 + 0x3C + 0x24 - 24 - 0x38 = 0xE0（原版钳死 0xC0！）
        r_hi_h = run_nk(spec.helper1_va, 0xD0, 0x00, 0x00, 0x6C) & 0xFF
        # HSS 上限饱和 0x17F -> 0x7F（不回绕到 0x80+）
        r_max_h = run_nk(spec.helper1_va, 0xFF, 0xEE, 0xE2, 0x00) & 0xFF

        # 同步实测机顶本地两处 18 B ISO>0x60 片段（r0=0x130, rX=0x6C -> 0x118; r0=0x10, rX=0x78 -> 0）
        oncam_ok = True
        reg_map = {1: UC_ARM_REG_R1, 2: UC_ARM_REG_R2, 3: UC_ARM_REG_R3}
        for site in spec.nikon_oncam_iso_sites:
            uc.reg_write(UC_ARM_REG_R0, 0x130)
            uc.reg_write(reg_map[site.reg], 0x6C)
            uc.emu_start(site.va | 1, site.va + 18, 0, 200)
            if uc.reg_read(UC_ARM_REG_R0) != 0x118:
                oncam_ok = False
            uc.reg_write(UC_ARM_REG_R0, 0x10)
            uc.reg_write(reg_map[site.reg], 0x78)
            uc.emu_start(site.va | 1, site.va + 18, 0, 200)
            if uc.reg_read(UC_ARM_REG_R0) != 0:
                oncam_ok = False

        check(
            r_hi_n == 0x20 and r_reg_n == 0x98 and r_sat_n == 0
            and r_hi_h == 0xE0 and r_max_h == 0x7F and oncam_ok,
            "Unicorn Nikon 机顶/主控 TTL 修复: ISO=0x6C Norm=0x%02X(期望0x20) / HSS=0x%02X(期望0xE0), "
            "ISO=0x30回归=0x%02X, 饱和(%d/0x%02X), 机顶本地2处ISO>0x60=%s"
            % (r_hi_n, r_hi_h, r_reg_n, r_sat_n, r_max_h, "PASS" if oncam_ok else "FAIL"),
        )

    elif spec.brand == "canon":
        c = spec.canon
        assert c is not None
        uc = _uc_map_cm4(payload, base)

        # (1) Master HSS/Norm 旁路偏置验证：raw=0x88, cam_id=0x3F (原版有非零表/extra 偏置) -> 保持 r2=0x88
        uc.mem_write(c.cam_id_ram, b"\x3F")
        uc.reg_write(UC_ARM_REG_R0, 0x88)
        uc.reg_write(UC_ARM_REG_R2, 0x00)
        uc.reg_write(UC_ARM_REG_R6, c.cam_id_ram)
        uc.reg_write(UC_ARM_REG_SL, c.cam_id_ram)
        m_hss_end = 0x080197D8 if device_id == "v100c" else (0x08019CDE if device_id == "v480c" else 0x0801D63A)
        m_nrm_end = 0x080197D8 if device_id == "v100c" else (0x08019D4A if device_id == "v480c" else 0x0801D6A6)
        uc.emu_start(c.master_hss_va | 1, m_hss_end, 0, 100)
        m_hss_r2 = uc.reg_read(UC_ARM_REG_R2) & 0xFF
        uc.reg_write(UC_ARM_REG_R0, 0x92)
        uc.reg_write(UC_ARM_REG_R2, 0x00)
        uc.emu_start(c.master_norm_va | 1, m_nrm_end, 0, 100)
        m_nrm_r2 = uc.reg_read(UC_ARM_REG_R2) & 0xFF

        # (2) Master FEC 32-bit 有符号饱和验证：
        #     下溢 (0x10 - (+0x18) = -8 -> 0x00, 原版 0xF8 爆闪!),
        #     上溢 (0xF0 - (-0x18 = 0xE8) = 0x108 -> 0xFF, 原版 0x08 黑片!)
        uc.reg_write(UC_ARM_REG_R2, 0x10)
        uc.reg_write(UC_ARM_REG_R0, 0x18)
        uc.emu_start(c.master_fec_va | 1, c.master_fec_va + 6, 0, 100)
        fec_under = uc.reg_read(UC_ARM_REG_R2) & 0xFF
        uc.reg_write(UC_ARM_REG_R2, 0xF0)
        uc.reg_write(UC_ARM_REG_R0, 0xE8)
        uc.emu_start(c.master_fec_va | 1, c.master_fec_va + 6, 0, 100)
        fec_over = uc.reg_read(UC_ARM_REG_R2) & 0xFF

        # (3) 机顶 Normal & HSS FEC 32-bit 饱和 + 机顶第二 HSS cam_class switch 旁路验证
        if c.norm_fec_mode == "r0_r1":
            uc.reg_write(UC_ARM_REG_R0, 0x10)
            uc.reg_write(UC_ARM_REG_R1, 0x18)
            uc.emu_start(c.norm_fec_va | 1, c.norm_fec_va + 4, 0, 100)
            nfec_under = uc.reg_read(UC_ARM_REG_R0) & 0xFF
        else:
            uc.reg_write(UC_ARM_REG_R2, 0x10)
            uc.reg_write(UC_ARM_REG_R0, 0x18)
            uc.emu_start(c.norm_fec_va | 1, c.norm_fec_va + 4, 0, 100)
            nfec_under = uc.reg_read(UC_ARM_REG_R2) & 0xFF
        uc.reg_write(UC_ARM_REG_R0, 0xF0)
        uc.reg_write(UC_ARM_REG_R1, 0xE8)
        uc.emu_start(c.hss_fec_va | 1, c.hss_fec_va + 4, 0, 100)
        hfec_over = uc.reg_read(UC_ARM_REG_R0) & 0xFF

        # 机顶第二 HSS cam_class=5 (原版加 -5/-6/0xFA) -> 旁路后 r0 保持 0
        if device_id == "v100c":
            uc.mem_write(c.hss2_cam_cls_ram, b"\xF6")
            uc.reg_write(UC_ARM_REG_R0, 0x80)
            uc.reg_write(UC_ARM_REG_R1, c.hss2_cam_cls_ram)
            uc.emu_start(0x080092E2 | 1, 0x080092E6, 0, 50)
            hss2_r0 = uc.reg_read(UC_ARM_REG_R0) & 0xFF
            hss2_ok = (hss2_r0 == 0x80)
        else:
            uc.reg_write(UC_ARM_REG_R0, 0x00)
            uc.reg_write(UC_ARM_REG_R1, 5)        # cam_class = 5 (原版返回 0xFB / 0xFA!)
            uc.reg_write(UC_ARM_REG_R2, 0x80)
            uc.reg_write(UC_ARM_REG_R3, c.hss2_cam_cls_ram)
            end2 = 0x08009306 if device_id == "v480c" else 0x0800D2CA
            uc.emu_start(c.hss2_bias_va | 1, end2, 0, 100)
            hss2_r0 = uc.reg_read(UC_ARM_REG_R0) & 0xFF
            hss2_ok = (hss2_r0 == 0x80)

        check(
            m_hss_r2 == 0x88 and m_nrm_r2 == 0x92
            and fec_under == 0x00 and fec_over == 0xFF
            and nfec_under == 0x00 and hfec_over == 0xFF and hss2_ok,
            "Unicorn Canon 机顶/主控 TTL 修复: 零偏置(HSS=0x%02X/Norm=0x%02X/HSS2=0x%02X), "
            "32-bit饱和(Master下溢=%d/上溢=0x%02X, 机顶Norm下溢=%d/HSS上溢=0x%02X)"
            % (m_hss_r2, m_nrm_r2, hss2_r0, fec_under, fec_over, nfec_under, hfec_over),
        )

    elif spec.brand == "leica":
        hs_blob = payload[spec.leica_hs_file_off : spec.leica_hs_file_off + 0x8000]
        _verify_leica_cm0_converters(
            hs_blob=hs_blob,
            hs_base=spec.leica_hs_base,
            conv_vas=(0x08002570, 0x080025BC, 0x08002618, 0x08002658, 0x08002696, 0x080026D4),
            base_ram=0x20000227,
            check=check,
            tag="iT30ProL",
        )

    # ------------------------------------------------------------------
    # (B) Master 0xE0 + 0xB9 + 0xE5 双兼容发射全路径 Unicorn 实测
    # ------------------------------------------------------------------
    hook_va = labels["master_tx_b9"]
    hss_off_raw = 0x0A if spec.hss_mode == "eq_1a" else 0x00
    hss_on_raw = 0x1A if spec.hss_mode == "eq_1a" else 0x01

    # 选两组有代表性的 b9 值覆盖 Normal 与 HSS
    test_b9_norm = 0xA0 if spec.brand == "canon" else (0x83 if spec.brand == "nikon" else 0x45)
    test_b9_hss = 0x98 if spec.brand == "canon" else (0x13 if spec.brand == "nikon" else 0x3D)

    if device_id in compact.LAYOUT:
        for hs, b9 in ((hss_off_raw, test_b9_norm), (hss_on_raw, test_b9_hss)):
            for rx in (0, 1):
                for tx in (0, 0xFF):
                    sent, delays = _uc_run_master_tx_hook(
                        spec, payload, base, hook_va, 2, 0xB9, b9, hs, linear=tx, rx=rx)
                    check(sent == [(2, 0xB9, b9)] and not delays,
                          f"标准发射仅 B9，TX={tx} RX={rx} HSS={hs}")

    sent_n, dly_n = _uc_run_master_tx_hook(spec, payload, base, hook_va, grp=1, key_b=0xB9, val=test_b9_norm, hss_raw_val=hss_off_raw)
    want_eff_n = expected_eff_b0(spec.brand, test_b9_norm, is_hss=0)
    want_n = [(0x50, 0xE0, spec.proto_hi), (1, 0xB9, test_b9_norm), (1, 0xE5, want_eff_n)]

    sent_h, dly_h = _uc_run_master_tx_hook(spec, payload, base, hook_va, grp=2, key_b=0xB9, val=test_b9_hss, hss_raw_val=hss_on_raw)
    want_eff_h = expected_eff_b0(spec.brand, test_b9_hss, is_hss=1)
    want_h = [(0x50, 0xE0, spec.proto_hi | 1), (2, 0xB9, test_b9_hss), (2, 0xE5, want_eff_h)]

    # grp=0x50 (ALL) 仅发 0xE0 + 0xB9，严禁误发 (0x50, 0xE5) 预闪掩码！
    sent_all, _ = _uc_run_master_tx_hook(spec, payload, base, hook_va, grp=0x50, key_b=0xB9, val=test_b9_norm, hss_raw_val=hss_off_raw)
    want_all = [(0x50, 0xE0, spec.proto_hi), (0x50, 0xB9, test_b9_norm)]

    # 非 0xB9（如 OM 合并调用点的 0xBC Manual 功率）直接直通原版 send_prop，零额外发帧！
    sent_bc, dly_bc = _uc_run_master_tx_hook(spec, payload, base, hook_va, grp=1, key_b=0xBC, val=0x32, hss_raw_val=hss_off_raw)
    want_bc = [(1, 0xBC, 0x32)]

    tx_ok = (
        sent_n == want_n and dly_n == [20, 20]
        and sent_h == want_h and dly_h == [20, 20]
        and sent_all == want_all
        and sent_bc == want_bc and dly_bc == []
    )
    check(
        tx_ok,
        "Unicorn Master 0xE0/0xB9/0xE5 双兼容发射 (%s, cave=0x%08X, %d B): "
        "Norm(0xE0=0x%02X,0xB9=0x%02X,0xE5=0x%02X), HSS(0xE0=0x%02X,0xB9=0x%02X,0xE5=0x%02X), "
        "ALL(0x50不发0xE5), 非0xB9(0xBC)直通"
        % (
            spec.brand.upper(), labels["cave_va"], labels["cave_size"],
            spec.proto_hi, test_b9_norm, want_eff_n,
            spec.proto_hi | 1, test_b9_hss, want_eff_h,
        ),
    )
