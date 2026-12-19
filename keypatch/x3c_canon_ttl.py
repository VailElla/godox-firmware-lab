# -*- coding: utf-8 -*-
"""X3-C 精准线性 TTL 协议引擎（双 MCU：AT32F435 主控 + STM32F0 热靴协处理器）。

规范文档见 docs/CANON_NATIVE_TTL_PROTOCOL.md。

核心特性（机内「设置 -> TTL协议 / TTL Proto」可实时切换，掉电持久记忆）：
1. **双协议零侵入切换（标准原版协议 vs 精准线性协议）**：
   - 持久化状态字节：`save_shadow_ram + 0x6F` = ``0x20000DF3``（原版 0 引用，随 ``save_wrap()`` 写入原生 Flash ``0x080F7800``）；
   - ``0``（及未写态 ``0xFF``）= **标准原版协议**：热靴 MCU 与主控 100% 走默认 ``0xB6`` / ``0xB9`` / 默认 TCM，完全兼容未改机灯具；
   - ``1`` = **精准线性协议**：热靴与主控同步切换至 8 units/EV Direct EV TTL 引擎，并通过 ``0xD0``/``0xA0`` 空闲字节 8 实时同步至热靴 RAM ``0x2000011F``。
2. **热靴 MCU（STM32F0 Cortex-M0，内嵌于主固件 ``0x080F8000`` / 文件偏移 ``0x0F3800``）**：
   - 仅占热靴尾部 128 B 原生空白区 ``0x08007D9C..0x08007E1B``（文件总长 ``1,021,468 B`` 严格不变）；
   - 精准线性模式下绕过非必要机身 ID 经验偏置与 8-bit 下溢回绕缺陷，将完整 23 字节热靴通信物理量（``cam_fec_applied`` / ``mode_sync`` / 5 组模式 / 5 组 APEX-8 FEC / ``b4_state`` / 5 组原始 ``raw_b0`` / 5 组 ``pre_ref``）封装为 25 字节 SPI1 ``0xBA`` 遥测帧直推主控；
   - 主控开机自动校验 ``0x080F8000..0x080FFFFF`` 累加和并自动升级物理热靴 MCU，无需额外刷写工具。
3. **主控 MCU（AT32F435 Cortex-M4F，代码洞 ``0x080ED000..0x080EDFFF``，4 KiB 原生全 0xFF 0 引用）**：
   - **Direct EV 2.4G RF 扩展帧 v1（``0xE0..0xE5``）**：全部经 ``send_property`` 发送，天然继承 ``KEY ^ eff_id`` 双发与 12B SPECK 抗重放加密；
   - **32-bit 有符号饱和 APEX-8 线性方程**：``eff_b0 = clamp(raw_b0 + (0xA0 - pre_ref) - (cam_fec ? 0 : sx8(fec)), 0, 255)``，彻底消除低档负 FEC 下溢爆闪与高档正 FEC 上溢黑屏；
   - **修复 HSS 预闪 OOB 越界缺陷**：``0xB1`` 预闪处理先剥离 bit 7（HSS 标志）再判组号，支持全部 A..E 多组独立顺序预闪与 Gr 混合模式；
   - **精确线性 TCM 转换（``1/1..1/8192``）**：绕过经验灯头偏移表与 ``1/256`` 截断，按 8 units/EV -> 10 units/EV 精确换算并支持 0.1 EV / 0.3 EV 步进；
   - **机内 AMOLED 切换页（Page 17，「TTL协议 / TTL Proto」）**：内嵌 7 个 4bpp 抗锯齿缺失中文字形（准/协/原/性/标/精/议，fallback -> 原版 ``font_cn``），零豆腐块，点击即时保存并异步热推 ``0xA0`` 生效。
"""
from __future__ import annotations

import base64
import struct
import zlib

# ===========================================================================
# 常量与内存布局（经 100% 静态扫描与反汇编核实零冲突）
# ===========================================================================
MAIN_BASE = 0x08004800
CTTL_INJ_BASE = 0x080ED000
CTTL_INJ_SIZE = 0x1000              # 4 KiB 原生全 0xFF、0 引用代码洞
CTTL_FONT_BASE = 0x080F0780
CTTL_FONT_SIZE = 0x0880             # 2,176 B (0x080F0780..0x080F0FFF 原生全 0xFF 0 引用，紧随预设字库 0x080F0000..0x080F077F)

# 持久化开关字节：save_shadow_ram(0x20000D84) + 0x6F = 0x20000DF3
SAVE_SHADOW_CTTL_OFFSET = 0x6F
CTTL_PROTO_RAM = 0x20000DF3         # 0 = 标准原版协议 (默认), 1 = 精准线性协议 (Direct EV TTL)

# 易失 RAM 状态区（0x2005FC00..0x2005FC7F，128 B，位于 __scatterload ZI 与 lv_mem 堆 0x20047800..0x2005FBFF 之上，
# 严格低于 384 KB SRAM 边界 0x20060000，彻底避开 0x20001148..0x2000115B LVGL lv_indev_data_t 覆盖冲突）
CTTL_STATE_RAM = 0x2005FC00
# Layout inside CTTL_STATE_RAM (128 B):
#   +0x00: btn_back (u32)
#   +0x04: btn_godox (u32)
#   +0x08: btn_canon (u32)
#   +0x0C: lbl_status (u32)
#   +0x10: dot_godox (u32)
#   +0x14: dot_canon (u32)
#   +0x18: lbl_godox (u32)
#   +0x1C: lbl_canon (u32)
#   +0x20..+0x3F: 遥测快照 (hdr/b4/mask/hss/raw_b0/pre_ref/fec/eff_b0)

# Main MCU 钩子点（全部 4 字节，零重叠）
MAIN_D0_SYNC_HOOK = 0x08012B6A
MAIN_D0_SYNC_ORIG = bytes.fromhex("8df81340")       # strb.w r4, [sp, #0x13]
MAIN_A0_SYNC1_HOOK = 0x080144F0
MAIN_A0_SYNC1_ORIG = bytes.fromhex("d8711c72")      # strb r0, [r3, #7]; strb r4, [r3, #8]
MAIN_A0_SYNC2_HOOK = 0x080146B4
MAIN_A0_SYNC2_ORIG = bytes.fromhex("d8711d72")      # strb r0, [r3, #7]; strb r5, [r3, #8]
MAIN_A0_PUSH_FN = 0x08014634                        # 同步构建并推送 0xA0 同步帧给热靴 MCU
MAIN_A0_ASYNC_FLAG_RAM = 0x200000AB                 # 主循环异步 0xA0 推送标志（0x0803431A -> 0x0801445C -> 0x080144F0）

MAIN_SPI_HDR_HOOK = 0x08012E28
MAIN_SPI_HDR_ORIG = bytes.fromhex("c42859d1")       # cmp r0, #0xc4; bne 0x08012ee0
MAIN_SPI_HDR_C4 = 0x08012F1A
MAIN_SPI_HDR_UNK = 0x08012EE0
MAIN_SPI_RX_RET = 0x08012E48                        # pop.w {r3..fp, pc}

MAIN_SPI_DISP_HOOK = 0x08012FDE
MAIN_SPI_DISP_ORIG = bytes.fromhex("1a2a28d2")      # cmp r2, #0x1a; bhs 0x08013034
MAIN_SPI_TBB_RESUME = 0x08012FE2                    # 原版 tbb [pc, r2]
MAIN_SPI_OOB_EXIT = 0x08013034
MAIN_SPI_DONE_EXIT = 0x0801366A                     # strb.w r7(=0), [sl, #2]; b -> pop

MAIN_TCM_HOOK = 0x080166CC
MAIN_TCM_ORIG = bytes.fromhex("2de9f04f")           # push.w {r4..fp, lr}
MAIN_TCM_RESUME = 0x080166D0

MAIN_DELAY_US_FN = 0x0801C118                       # 原版 SPI1/RF 帧间延时（参数 0xC8）
MAIN_TCM_BUF_RAM = 0x200000BC                       # u16[5] TCM 能量缓冲（供长按 TCM 转换读取）
MAIN_GLOB_FLAGS_RAM = 0x20000034                    # bit7 = Gr 标志等
MAIN_GR_PEND_RAM = 0x20000110                       # 置 1 使 0xB7 补发 0x21

# Hotshoe MCU（STM32F0 Cortex-M0，内嵌于主固件 0x080F8000 = 文件偏移 0x0F3800）
HS_MAIN_VA_BASE = 0x080F8000                        # 映射至主固件 VA（file_off = 0x0F3800）
HS_MCU_BASE = 0x08002000                            # 热靴自身链接基址
HS_HOOK_VA = 0x08004C16                             # hotshoe_ttl_dispatch(0x08004BC0) 内部入口
HS_HOOK_ORIG = bytes.fromhex("5a485a49")            # ldr r0,[pc,#0x168]; ldr r1,[pc,#0x168]
HS_CAVE_VA = 0x08007D9C                             # 热靴尾部原生全 0x00 空白区
HS_CAVE_SIZE = 0x80                                 # 128 B (0x08007D9C..0x08007E1B)
HS_SPI_TX_FN = 0x08004878                           # spi1_xfer_byte(u8) -> u8
HS_DELAY_FN = 0x08004960                            # delay_short(u8)
HS_B6_EPILOG_VA = 0x08004D38                        # 释放 SPI1 CS 并 pop {r1..r7, pc}
HS_MODE_RAM = 0x2000011F                            # 由 0xD0/0xA0 字节 8 写入（原版 0 读）
HS_RAW_BASE_RAM = 0x20000137                        # 原始 Canon 状态块基址

# 23 字节相对于 0x20000137 的偏移表（覆盖 cam_fec / mode_sync / grp_mode[5] / fec[5] / b4 / raw_b0[5] / pre_ref[5]）
HS_RAW_OFFSETS = bytes([
    0x00,                                           # [1]  0x20000137 cam_fec_applied
    0x06,                                           # [2]  0x2000013D mode_sync
    0x07, 0x08, 0x09, 0x0A, 0x0B,                   # [3..7]   0x2000013E..0x20000142 hs_grp_mode[0..4]
    0x15, 0x16, 0x17, 0x18, 0x19,                   # [8..12]  0x2000014C..0x20000150 fec_canon[0..4]
    0x25,                                           # [13] 0x2000015C b4_state
    0x26, 0x27, 0x28, 0x29, 0x2A,                   # [14..18] 0x2000015D..0x20000161 raw_b0[0..4]
    0x2B, 0x2C, 0x2D, 0x2E, 0x2F,                   # [19..23] 0x20000162..0x20000166 pre_ref[0..4]
])

CTTL_HDR_MAGIC = b"CT\x01\xBA"

# UI 文本（所有字符均经 LVGL 真实字库 + 7 字 4bpp 扩展字库 100% 校验零缺字）
CTTL_STR_ICON = "TTL"
CTTL_STR_TILE_CN = "TTL协议"
CTTL_STR_TILE_EN = "TTL Proto"
CTTL_STR_GODOX_CN = "标准原版协议"
CTTL_STR_GODOX_EN = "Stock TTL"
CTTL_STR_CANON_CN = "精准线性协议"
CTTL_STR_CANON_EN = "Direct EV TTL"
CTTL_STR_STAT_GODOX = "RF: 0xB9 Stock"
CTTL_STR_STAT_CANON = "RF: 0xE0-E5 Direct"

# 7 个缺失的 4bpp 抗锯齿中文点阵（准/协/原/性/标/精/议，按码点升序，adv=26 oy=-2 对齐原版 font_cn lh=33 bl=8）
_CTTL_CN_GLYPHS_ZLIB_B64 = (
    "eNqVld+LG1UUx89MJpPJr3YeqoZgmzwpVGrmD6hsQB9UCjPSBxEWzKMvkiCFPLQw86S1ggmCSrrK5KEi"
    "BGl2KxRlwRR1BbGQReyDWWJ2K4JtYTNNNrvJ5Mf13HtnkqW/wPsw82Hu95w55557z/3ljWTiKWE2ATbO"
    "a4kyvsIGPjrp4wN86bcBpBFIMxW/oyzaA/gcvwudAuiEjT3Q+9D8tbIyqVQ+gchYJjmQhtSfsHZizgCN"
    "zpxDY5Pb4u+Eaya3zYG4AaavUYYLjvcWrK+CZ1uFhgG+rTiDuSY8XHCqt+BEFXxb5sr8vkLHp/rZZOJp"
    "YaYIkFrFz7bGYnwi19OP4gZ1PeX8ZZu027hgdUIczF0F5PONe2jQBGHMNae1DvIKt03vgujaaWRxhGLR"
    "XSojR3uiC4FRfBtZLwcPsBjKAPmMGtnDrMRbLIaj24BTPB6zDPI+Z4Goc45iysqAs42yUz3G4akaJ+QG"
    "Y2kNlPafWGj7rL8rMsQfA8jcW19f727h41vI0MS7PHHKkgseR7n8gPGIru8K5/t0PnjwsOYijksPaJaq"
    "C9bLC/3bFvr8Ysx85gvRqYYpUY2dhUZZGQR+pDtXDU0x1RDJgjgFvUfTzu9D+CBADMpBUshsv4jLEttD"
    "h/v1QtgKEYK/k6tJNJfaW6zQz+eSiWeE2THB23gpukgP8ZncgkuGx5NV+ItrlI3ZvsSjd2J/jHaTbq1+"
    "t1YrH7kyLJVucM3SuWGybnA2XxkGpp7/d48N4f3H/DfFfVqUkzXm03hinP+PI17Rx8hyjY+v5weZHuB3"
    "/CMDLiyGCyI3NCgL3FA7rCnh5KbHb12eVix/Qj7kJ3KIT7jqkl/+/OTOyVrtqlurXYHf3PoaltChm2Tg"
    "KuXTBuP4NtrauZhzsgCmhTHsqjEnswMfqy6EhqjH5vAcxoMtJeaItKu5kK9SP7ZFuaNRRgNwaURxByKY"
    "tSv9hHXahMAGyyXFGhfLF6I3v0Mn8MMFf7dAi86E2fY9xC+lW8HrXsNMFVrR28XihWGx+F50s5WyPI3c"
    "b5XSdV5Z8efWJXiTabIP+vTKM6LN7KsiG+de/XBy0ZiXx1XBZhoN4tN/wKZnrKHB8lbTsGm4pgbXW88O"
    "PI10vyVcsz9ANw0tXsV/eRpTo8w1l2kMnuZlWGhgznWf5fVv6MIyDhJyC65+NF8cOpZV9sJr5CbkyyD+"
    "C2I3B12I9yE4wvM+gGY6OIYQnmuZpPFoN7ORPhp8hkceXlfjzrztQIZtWDhCP5kWNlus1x69azRstg5r"
    "SwLeDGyfdFV6qXAuWXC053FqB0qrHiuuSDSPobvM9iFjnexwVnBF8VKj3O8Y2PL/ZgEQVz01e41N6LOs"
    "TH4Hc4ztMVaVmpiS1B3RXmlPs7SMhEZ4nPmAF6z/AOsSlRo="
)

# X3-C 专属 Studio / CLI 选项定义
CANON_TTL_OPTION = {
    "id": "canon_ttl",
    "label": "精准线性 TTL 引擎 · Direct EV TTL（机内双协议热切）",
    "description": (
        "默认启用：基于热靴通信实测与通用 APEX-8 线性曝光模型，为 X3-C（Canon卡口）双 MCU 增强 TTL 引擎，"
        "在设置菜单独立新增「TTL协议 / TTL Proto」切换页（支持「标准原版协议 / Stock TTL」与「精准线性协议 / Direct EV TTL」掉电记忆实时热切）。"
        "切至精准线性协议时：消除机身经验偏置与 8-bit 下溢爆闪缺陷，采用 32-bit 饱和运算、多组顺序预闪、Gr 混合、HSS 标定与 1/1..1/8192 无损线性 TCM，"
        "并通过统一 2.4G 扩展帧（0xE0..0xE5）向兼容闪光灯透传线性功率；切回标准原版协议则 100% 保持默认行为"
    ),
    "type": "bool",
    "default": True,
    "filename_tag": {False: "nocttl"},
}


def _hs_va_to_main_va(hs_va: int) -> int:
    return HS_MAIN_VA_BASE + (hs_va - HS_MCU_BASE)


def _decode_cttl_cn_glyphs() -> list[tuple[int, int, int, int, int, int, bytes]]:
    blob = zlib.decompress(base64.b64decode(_CTTL_CN_GLYPHS_ZLIB_B64))
    out: list[tuple[int, int, int, int, int, int, bytes]] = []
    pos = 0
    while pos < len(blob):
        cp, adv, bw, bh, ox, oy, n = struct.unpack_from("<HBBBbbH", blob, pos)
        pos += 9
        raw = blob[pos:pos + n]
        pos += n
        out.append((cp, adv, bw, bh, ox, oy, raw))
    return out


# ===========================================================================
# 极简 ARMv6-M (Cortex-M0 Thumb-1) 汇编器 —— 专用于热靴协处理器子固件
# ===========================================================================
def _encode_thumb_bl(pc_addr: int, target: int) -> bytes:
    """Thumb-1 / Thumb-2 标准 32-bit BL（ARMv6-M 合法，范围 ±4MB/±16MB）。"""
    disp = target - (pc_addr + 4)
    if disp % 2 or not (-(1 << 24) <= disp < (1 << 24)):
        raise ValueError("BL 目标越界: 0x%08X -> 0x%08X" % (pc_addr, target))
    s = (disp >> 24) & 1
    i1 = (disp >> 23) & 1
    i2 = (disp >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    imm10 = (disp >> 12) & 0x3FF
    imm11 = (disp >> 1) & 0x7FF
    h1 = 0xF000 | (s << 10) | imm10
    h2 = 0xD000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", h1, h2)


class _AsmM0:
    """纯 Cortex-M0 (ARMv6-M) 两遍式 Thumb-1 汇编器（严禁输出任何 Thumb-2 专属指令）。"""

    _COND = {"beq": 0xD000, "bne": 0xD100, "bcs": 0xD200, "bcc": 0xD300,
             "blo": 0xD300, "bhs": 0xD200, "bhi": 0xD800, "bls": 0xD900}

    def __init__(self, base: int):
        self.base = base
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self.fix: list[tuple[str, int, object]] = []

    def here(self) -> int:
        return self.base + len(self.buf)

    def label(self, name: str) -> None:
        if name in self.labels:
            raise ValueError("M0 重复标签 %s" % name)
        self.labels[name] = self.here()

    def emit(self, b: bytes) -> None:
        self.buf += b

    def align(self, n: int = 4) -> None:
        while self.here() % n:
            self.emit(b"\x00")

    def movs(self, rd: int, imm: int) -> None:
        self.emit(struct.pack("<H", 0x2000 | ((rd & 7) << 8) | (imm & 0xFF)))

    def mov(self, rd: int, rm: int) -> None:
        self.emit(struct.pack("<H", 0x4600 | ((rd & 8) << 4) | ((rm & 0xF) << 3) | (rd & 7)))

    def cmp_imm(self, rn: int, imm: int) -> None:
        self.emit(struct.pack("<H", 0x2800 | ((rn & 7) << 8) | (imm & 0xFF)))

    def ldrb(self, rt: int, rn: int, imm5: int = 0) -> None:
        self.emit(struct.pack("<H", 0x7800 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldrb_reg(self, rt: int, rn: int, rm: int) -> None:
        self.emit(struct.pack("<H", 0x5C00 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def str_sp(self, rt: int, byte_off: int = 0) -> None:
        self.emit(struct.pack("<H", 0x9000 | ((rt & 7) << 8) | ((byte_off // 4) & 0xFF)))

    def adds_reg(self, rd: int, rn: int, rm: int) -> None:
        self.emit(struct.pack("<H", 0x1800 | ((rm & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def adds_imm3(self, rd: int, rn: int, imm3: int) -> None:
        self.emit(struct.pack("<H", 0x1C00 | ((imm3 & 7) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def adds_imm8(self, rd: int, imm8: int) -> None:
        self.emit(struct.pack("<H", 0x3000 | ((rd & 7) << 8) | (imm8 & 0xFF)))

    def uxtb(self, rd: int, rm: int) -> None:
        self.emit(struct.pack("<H", 0xB2C0 | ((rm & 7) << 3) | (rd & 7)))

    def bx(self, rm: int) -> None:
        self.emit(struct.pack("<H", 0x4700 | ((rm & 0xF) << 3)))

    def ldr_lit(self, rt: int, target_label: str) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("ldr_lit", off, (rt, target_label)))

    def adr(self, rd: int, target_label: str) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("adr", off, (rd, target_label)))

    def bcc(self, cond: str, target_label: str) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append(("cond", off, (cond, target_label)))

    def bl(self, target: int) -> None:
        pc = self.here()
        self.emit(_encode_thumb_bl(pc, target))

    def word(self, val: int) -> None:
        self.emit(struct.pack("<I", val & 0xFFFFFFFF))

    def build(self) -> bytes:
        for kind, off, arg in self.fix:
            pc = self.base + off
            if kind in ("ldr_lit", "adr"):
                reg, lbl = arg
                tgt = self.labels[lbl]
                if tgt % 4 != 0:
                    raise ValueError("M0 %s 目标 %s(0x%08X) 未 4 字节对齐" % (kind, lbl, tgt))
                base_pc = (pc + 4) & ~3
                delta = tgt - base_pc
                if delta < 0 or delta % 4 or delta // 4 > 0xFF:
                    raise ValueError("M0 %s 偏移越界: %s delta=%d" % (kind, lbl, delta))
                op = (0x4800 if kind == "ldr_lit" else 0xA000) | ((reg & 7) << 8) | (delta // 4)
                struct.pack_into("<H", self.buf, off, op)
            elif kind == "cond":
                cond, lbl = arg
                tgt = self.labels[lbl]
                delta = (tgt - (pc + 4)) >> 1
                if not (-128 <= delta <= 127):
                    raise ValueError("M0 %s 偏移越界: %s delta=%d" % (cond, lbl, delta))
                struct.pack_into("<H", self.buf, off, self._COND[cond] | (delta & 0xFF))
        return bytes(self.buf)


# ===========================================================================
# 1) 热靴 MCU (STM32F0 Cortex-M0) 注入构建
# ===========================================================================
def build_hs_canon_ttl_injection() -> tuple[bytes, dict]:
    """构建热靴 MCU (0x08007D9C, <=128 B) Canon Native 模式分流 + 25B 0xBA 直推流发送器。"""
    a = _AsmM0(HS_CAVE_VA)
    a.label("hook_hs_canon_ttl")
    # 单一基址 r1 = 0x2000011F（由主控 0xD0 / 0xA0 字节 8 实时同步）
    a.ldr_lit(1, "lit_mode")
    a.ldrb(0, 1, 0)
    a.cmp_imm(0, 1)
    a.bcc("beq", "hs_canon_tx")

    # Godox 原版模式 (0)：从 0x2000011F 导出原版 r0=0x2000016F (+0x50), r1=0x2000013D (+0x1E) 并返回
    a.mov(0, 1)
    a.adds_imm8(0, 0x50)                  # r0 = 0x2000016F
    a.adds_imm8(1, 0x1E)                  # r1 = 0x2000013D
    a.bx(14)                              # bx lr -> 100% 原版路径

    # Canon 原版模式 (1)：直接流式发送 25B 0xBA 原始 Canon 遥测帧，彻底绕过所有机身 ID 魔改与下溢漏洞
    a.label("hs_canon_tx")
    a.mov(6, 1)
    a.adds_imm8(6, 0x18)                  # r6 = 0x20000137 (HS_RAW_BASE_RAM)
    a.movs(5, 0xBB)                       # r5 = checksum init = 0xBA + 1
    a.movs(0, 0xBA)                       # 帧头 0xBA
    a.bl(HS_SPI_TX_FN)
    a.movs(0, 0x14)
    a.bl(HS_DELAY_FN)
    a.adr(4, "hs_off_tbl")                # r4 = &hs_off_tbl[0]
    a.movs(7, 0)                          # r7 = idx 0..22
    a.label("hs_loop")
    a.ldrb_reg(0, 4, 7)                   # r0 = hs_off_tbl[idx]
    a.ldrb_reg(0, 6, 0)                   # r0 = *(0x20000137 + off)
    a.adds_reg(5, 5, 0)
    a.uxtb(5, 5)
    a.bl(HS_SPI_TX_FN)
    a.movs(0, 0x14)
    a.bl(HS_DELAY_FN)
    a.adds_imm3(7, 7, 1)
    a.cmp_imm(7, len(HS_RAW_OFFSETS))
    a.bcc("blo", "hs_loop")

    # 发送校验字节 r5
    a.mov(0, 5)
    a.bl(HS_SPI_TX_FN)
    a.movs(0, 0x14)
    a.bl(HS_DELAY_FN)

    # 读取主控 SPI1 ACK（期望 0xBA；若不符则设 [sp]=1 供调用方重试）
    a.movs(0, 0xFF)
    a.bl(HS_SPI_TX_FN)
    a.cmp_imm(0, 0xBA)
    a.bcc("beq", "hs_ack_ok")
    a.movs(0, 1)
    a.str_sp(0, 0)
    a.label("hs_ack_ok")
    a.ldr_lit(0, "lit_epilog")            # 0x08004D39 (Thumb)
    a.bx(0)

    a.align(4)
    a.label("lit_mode");   a.word(HS_MODE_RAM)
    a.label("lit_epilog"); a.word(HS_B6_EPILOG_VA | 1)
    a.label("hs_off_tbl")
    a.emit(HS_RAW_OFFSETS)
    a.align(4)

    code = a.build()
    if len(code) > HS_CAVE_SIZE:
        raise ValueError("热靴 MCU Canon TTL 注入 %d B 超出 128 B 尾部空白区" % len(code))
    return code, {
        "hook_hs_canon_ttl": a.labels["hook_hs_canon_ttl"],
        "hs_canon_tx": a.labels["hs_canon_tx"],
        "hs_off_tbl": a.labels["hs_off_tbl"],
        "size": len(code),
    }


# ===========================================================================
# 2) 主控 MCU (AT32F435 Cortex-M4F, 0x080ED000..0x080EDFFF) 注入构建
# ===========================================================================
def _sxtb(a, rd: int, rm: int) -> None:
    """Thumb-1 SXTB Rd, Rm（有符号字节扩展 int8 -> int32）。"""
    a.emit(struct.pack("<H", 0xB240 | ((rm & 7) << 3) | (rd & 7)))


def _strb_w_sp(a, rt: int, imm12: int) -> None:
    """Thumb-2 STRB.W Rt, [sp, #imm12]。"""
    a.emit(struct.pack("<HH", 0xF88D, ((rt & 0xF) << 12) | (imm12 & 0xFFF)))


def _strb_w_reg(a, rt: int, rn: int, imm12: int) -> None:
    """Thumb-2 STRB.W Rt, [Rn, #imm12]（支持高寄存器 sl/fp）。"""
    a.emit(struct.pack("<HH", 0xF880 | (rn & 0xF), ((rt & 0xF) << 12) | (imm12 & 0xFFF)))


def _ldrb_w_hi(a, rt: int, rn: int, imm12: int) -> None:
    """Thumb-2 LDRB.W Rt, [Rn, #imm12]（支持高寄存器 sl/fp）。"""
    a.emit(struct.pack("<HH", 0xF890 | (rn & 0xF), ((rt & 0xF) << 12) | (imm12 & 0xFFF)))


def _ldrb_w_idx(a, rt: int, rn: int, rm: int) -> None:
    """Thumb-2 LDRB.W Rt, [Rn, Rm]（支持高寄存器 rn=fp）。"""
    a.emit(struct.pack("<HH", 0xF810 | (rn & 0xF), ((rt & 0xF) << 12) | (rm & 0xF)))


def _mov_w_imm(a, rd: int, imm8: int) -> None:
    """Thumb-2 MOV.W Rd, #imm8（不改标志，支持任意寄存器）。"""
    a.emit(struct.pack("<HH", 0xF04F, ((rd & 0xF) << 8) | (imm8 & 0xFF)))


def _lsls_reg_m4(a, rd: int, rm: int) -> None:
    """Thumb-1 LSLS Rd, Rm (Rd <<= Rm)。"""
    a.emit(struct.pack("<H", 0x4080 | ((rm & 7) << 3) | (rd & 7)))


def _cmp_imm_signed_neg_check(a, rn: int, neg_label: str) -> None:
    """若 (int32_t)Rn < 0 跳转 neg_label。"""
    a.cmp_imm(rn, 0)
    a.blt(neg_label)


def build_main_canon_ttl_injection(spec) -> tuple[bytes, dict]:
    """在 0x080ED000..0x080EDFFF（4 KiB）构建主控 Direct EV TTL 引擎 + TCM + Page 17 AMOLED UI。"""
    from families import x3_family
    _Asm = x3_family._Asm
    _emit_addr = x3_family._emit_addr

    a = _Asm(CTTL_INJ_BASE)
    a.emit(CTTL_HDR_MAGIC)

    # -------------------------------------------------------------------------
    # 1) Main -> Hotshoe 模式同步钩子（0xD0 字节 +7、0xA0 #1/#2 字节 +8 -> HS 0x2000011F）
    # -------------------------------------------------------------------------
    # 1a) hook_sync_d0_mode（在 0x08012B6A 处 BL 调入；仅改 r0，0x08012B6E 立刻重装 r0）
    a.label("hook_sync_d0_mode")
    _emit_addr(a, 0, CTTL_PROTO_RAM)
    a.ldrb(0, 0, 0)
    a.cmp_imm(0, 1)
    a.beq("sd0_store")
    a.movs(0, 0)
    a.label("sd0_store")
    _strb_w_sp(a, 0, 0x13)               # caller [sp, #0x13] = 0 or 1
    a.bx_lr()

    # 1b) hook_sync_a0_mode（在 0x080144F0 与 0x080146B4 处 BL 调入；r0=glob_mod, r3=0x20000C8D）
    a.label("hook_sync_a0_mode")
    a.strb_imm(0, 3, 7)                   # 还原原版 strb r0, [r3, #7]
    _emit_addr(a, 0, CTTL_PROTO_RAM)
    a.ldrb(0, 0, 0)
    a.cmp_imm(0, 1)
    a.beq("sa0_store")
    a.movs(0, 0)
    a.label("sa0_store")
    a.strb_imm(0, 3, 8)                   # [r3, #8] = 0 or 1 -> HS RAM 0x2000011F
    a.bx_lr()

    # -------------------------------------------------------------------------
    # 2) SPI1 RX 帧头识别钩子（0x08012E28：识别 0xBA，长度 25B，校验初值 0xBB）
    # -------------------------------------------------------------------------
    a.label("hook_spi_rx_hdr")
    a.cmp_imm(0, 0xC4)
    a.beq("hdr_is_c4")
    a.cmp_imm(0, 0xBA)
    a.bne("hdr_is_unk")
    # cmd == 0xBA: sl[3] = 25 (0x19), sl[0x15] = 0xBB, 更新时间戳同 0xB6
    a.movs(0, 25)
    _strb_w_reg(a, 0, 10, 3)              # [sl, #3] = 25
    a.movs(0, 0xBB)
    _strb_w_reg(a, 0, 10, 0x15)           # [sl, #0x15] = 0xBB
    a.str(1, 4, 0)                        # [0x2000004C] = r1
    a.ldr(0, 2, 0)
    a.str(0, 3, 0)                        # [0x20000044] = [0x20000050]
    a.b_w(MAIN_SPI_RX_RET)
    a.label("hdr_is_c4")
    a.b_w(MAIN_SPI_HDR_C4)
    a.label("hdr_is_unk")
    a.b_w(MAIN_SPI_HDR_UNK)

    # -------------------------------------------------------------------------
    # 3) SPI1 RX 分发钩子（0x08012FDE：拦截 0xBA 及 Canon 模式下的 0xB1，其余 100% 回原版 TBB）
    #    入口寄存器：r2 = cmd - 0xB0, r4=0, r5=1, r6=3, r7=0, r8=grp_ram, sl=0x200000A0, fp=0x20000C72
    # -------------------------------------------------------------------------
    a.label("hook_spi_rx_dispatch")
    a.cmp_imm(2, 0x0A)                    # cmd == 0xBA ?
    a.beq_far("canon_rx_ba")
    a.cmp_imm(2, 0x01)                    # cmd == 0xB1 ?
    a.bne("disp_stock")
    _emit_addr(a, 4, CTTL_PROTO_RAM)
    a.ldrb(4, 4, 0)
    a.cmp_imm(4, 1)
    a.beq("canon_rx_b1")
    a.movs(4, 0)                          # 严格还原 r4 = 0 再走原版 TBB
    a.label("disp_stock")
    a.cmp_imm(2, 0x1A)
    a.bhs("disp_oob")
    a.b_w(MAIN_SPI_TBB_RESUME)
    a.label("disp_oob")
    a.b_w(MAIN_SPI_OOB_EXIT)

    # -------------------------------------------------------------------------
    # 4) canon_rx_b1：Canon原版模式预闪分发（修复原版 HSS bit7 越界缺陷，发射 0xE0/0xE1/0xE5 + 0xB4=3）
    # -------------------------------------------------------------------------
    a.label("canon_rx_b1")
    # 保存状态位 [sl+8] = 1
    a.movs(0, 1)
    _strb_w_reg(a, 0, 10, 8)
    # 读 fp[1]：剥离 bit7 (is_hss_pre) 与 grp = fp[1] & 0x7F
    _ldrb_w_hi(a, 4, 11, 1)               # r4 = raw fp[1]
    a.lsrs_imm(5, 4, 7)                   # r5 = is_hss_pre (0/1)
    a.movs(0, 0x7F)
    a.ands(4, 0)                          # r4 = grp (0x50 或 0x0A..0x0E)

    # 扫描主控 grp_ram[0..4]，统计活跃 TTL 组掩码 r6 (bits 0..4)
    _emit_addr(a, 1, spec.grp_ram)
    a.movs(6, 0)                          # r6 = active_ttl_mask
    a.movs(2, 0)                          # r2 = g (0..4)
    a.label("b1_scan")
    a.movs(3, 6); a.muls(3, 2); a.adds_reg(3, 1, 3)  # r3 = &grp_ram[g*6]
    a.ldrb(0, 3, 0)                       # mode: 1 = TTL
    a.cmp_imm(0, 1); a.bne("b1_scan_nx")
    a.ldrb(0, 3, 3)                       # flags: (flags >> 6) == 3 表示组开启
    a.lsrs_imm(0, 0, 6)
    a.cmp_imm(0, 3); a.bne("b1_scan_nx")
    a.movs(0, 1); _lsls_reg_m4(a, 0, 2); a.orrs(6, 0)
    a.label("b1_scan_nx")
    a.adds_imm(2, 2, 1); a.cmp_imm(2, 5); a.blo("b1_scan")

    # 校验目标组是否有效并生成 b4_pre (r7) 与 pre_mask (r6)
    a.cmp_imm(4, 0x50); a.beq("b1_is_all")
    a.cmp_imm(4, 0x0A); a.blo_far("b1_done")
    a.cmp_imm(4, 0x0E); a.bhi_far("b1_done")
    # 单组顺序预闪：g = grp - 0x0A
    a.subs_imm(2, 4, 7); a.subs_imm(2, 2, 3)  # r2 = g (0..4)
    a.movs(0, 1); _lsls_reg_m4(a, 0, 2)
    a.ands(0, 6)
    a.cmp_imm(0, 0); a.beq_far("b1_done") # 该组非活跃 TTL -> 不发预闪
    a.movs(6, 0x20); a.orrs(6, 0)         # pre_mask = 0x20 | (1 << g)
    # 映射单组 Canon 0xB4 预闪码：查表 [0x23, 0x63, 0xA3, 0xE3, 0xE3]
    a.cmp_imm(5, 0); a.bne("b1_code_hss")
    a.addr_label(0, "b1_code_tbl"); a.ldrb_reg(7, 0, 2); a.b_w("b1_emit")
    a.label("b1_is_all")
    a.cmp_imm(6, 0); a.beq_far("b1_done") # 没有任何活跃 TTL 组 -> 不发预闪
    a.cmp_imm(5, 0); a.bne("b1_code_hss")
    a.movs(7, 0x23); a.b_w("b1_emit")
    a.label("b1_code_hss")
    a.movs(7, 0x05)

    a.label("b1_emit")
    # 1) 0xE0 会话头：0x10 | (is_gr << 1) | is_hss_pre
    _emit_addr(a, 0, MAIN_GLOB_FLAGS_RAM)
    a.ldrb(0, 0, 0); a.lsrs_imm(0, 0, 7); a.lsls_imm(0, 0, 1)
    a.movs(2, 0x10); a.orrs(2, 0); a.orrs(2, 5)
    a.movs(0, 0x50); a.movs(1, 0xE0); a.bl("hlp_tx_delay")
    # 2) 0xE1 Canon 0xB4 预闪码
    a.movs(0, 0x50); a.movs(1, 0xE1); a.mov(2, 7); a.bl("hlp_tx_delay")
    # 3) 0xE5 活跃预闪组掩码
    a.movs(0, 0x50); a.movs(1, 0xE5); a.mov(2, 6); a.bl("hlp_tx_delay")
    # 4) 0xB4 = 3 触发预闪同步臂
    a.mov(0, 4); a.movs(1, 0xB4); a.movs(2, 3); a.bl(spec.send_prop)
    _strb_w_reg(a, 4, 10, 0x0A)           # [sl, #0xA] = grp

    a.label("b1_done")
    a.movs(7, 0)                          # 严格还原 r7 = 0 供 0x0801366A 清 rx_idx
    a.b_w(MAIN_SPI_DONE_EXIT)

    # 共用发射+延时 helper: hlp_tx_delay(r0=grp, r1=key, r2=val)
    a.label("hlp_tx_delay")
    a.push(0x08, lr=True)                 # push {r3, lr} (8B对齐)
    a.bl(spec.send_prop)
    a.movs(0, 0xC8); a.bl(MAIN_DELAY_US_FN)
    a.pop(0x08, pc=True)

    # -------------------------------------------------------------------------
    # 5) canon_rx_ba：Canon原版模式主闪（接收 25B 0xBA，零魔改 32-bit 饱和计算，发射 0xE0..0xE5 + 更新 TCM）
    #    fp = 0x20000C72:
    #      [1]=cam_fec_applied, [2]=mode_sync, [3..7]=hs_grp_mode[0..4],
    #      [8..12]=fec_canon[0..4], [13]=b4_state, [14..18]=raw_b0[0..4], [19..23]=pre_ref[0..4]
    # -------------------------------------------------------------------------
    a.label("canon_rx_ba")
    # 维护原版主控 SPI1 状态字节（同 0xB6 入口）
    a.movs(0, 1)
    _strb_w_reg(a, 0, 10, 0x10)           # [sl, #0x10] = 1
    a.movs(0, 0)
    _strb_w_reg(a, 0, 10, 8)              # [sl, #8] = 0
    _emit_addr(a, 0, MAIN_GLOB_FLAGS_RAM)
    a.ldrb(0, 0, 0); a.lsrs_imm(0, 0, 7)
    a.cmp_imm(0, 0); a.beq("ba_no_gr_pend")
    _emit_addr(a, 1, MAIN_GR_PEND_RAM)
    a.movs(0, 1); a.strb_imm(0, 1, 0)
    a.label("ba_no_gr_pend")

    # 构造 hdr (r4), b4_wire (r5), is_hss (r6), cam_fec_applied (r7)
    _ldrb_w_hi(a, 7, 11, 1)               # r7 = cam_fec_applied
    _ldrb_w_hi(a, 2, 11, 2)               # r2 = mode_sync
    _ldrb_w_hi(a, 3, 11, 13)              # r3 = b4_state
    a.movs(6, 0)                          # is_hss = 0
    a.cmp_imm(3, 0x1A); a.bne("ba_chk_2nd")
    a.movs(6, 1)
    a.movs(5, 0x25)                       # HSS main wire code
    a.movs(4, 0x11)                       # proto v1 (0x10) | HSS (0x01)
    a.b_w("ba_chk_gr")
    a.label("ba_chk_2nd")
    a.movs(4, 0x10)                       # proto v1
    a.movs(5, 0x3D)                       # Normal 1st-curtain main wire code
    a.cmp_imm(3, 0x2A); a.beq("ba_is_2nd")
    a.movs(0, 0x18); a.ands(0, 2)
    a.cmp_imm(0, 0x08); a.bne("ba_chk_gr")
    a.label("ba_is_2nd")
    a.movs(0, 0x04); a.orrs(4, 0)         # bit2 = 2nd_curtain
    a.movs(5, 0x2D)                       # 2nd-curtain / FEL main wire code
    a.label("ba_chk_gr")
    a.movs(0, 0x03); a.ands(0, 2)
    a.cmp_imm(0, 2); a.bne("ba_chk_cfec")
    a.movs(0, 0x02); a.orrs(4, 0)         # bit1 = Gr mode
    a.label("ba_chk_cfec")
    a.cmp_imm(7, 0); a.beq("ba_hdr_done")
    a.movs(0, 0x08); a.orrs(4, 0)         # bit3 = cam_fec_applied
    a.label("ba_hdr_done")

    # 记录遥测快照头到 CTTL_STATE_RAM+0x20..0x23 (避开 +0x00..+0x1F UI 指针区)
    _emit_addr(a, 0, CTTL_STATE_RAM + 0x20)
    a.strb_imm(4, 0, 0x00)                # last_hdr
    a.strb_imm(5, 0, 0x01)                # last_b4
    a.strb_imm(6, 0, 0x03)                # last_hss

    # 发射全局 Canon Native 会话头：0xE0, 0xE1, 0xB3 (HSS)
    a.movs(0, 0x50); a.movs(1, 0xE0); a.mov(2, 4); a.bl("hlp_tx_delay")
    a.movs(0, 0x50); a.movs(1, 0xE1); a.mov(2, 5); a.bl("hlp_tx_delay")
    a.movs(0, 0x50); a.movs(1, 0xB3); a.mov(2, 6); a.bl("hlp_tx_delay")
    _strb_w_reg(a, 6, 10, 0x0F)           # [sl, #0x0F] = is_hss

    from families import shoot_x3
    a.bl(shoot_x3.X3)  # BA replaces the normal B6 final preparation.

    # 循环 g = 0..4 (Groups A..E)：32-bit 饱和计算 eff_b0，写入快照 + TCM 缓冲 + 发射 0xE2..0xE5
    a.sub_sp(24)                          # [0]=g, [4]=raw_b0, [8]=pre_ref, [12]=fec, [16]=ttl_mask (8B 对齐)
    a.movs(0, 0); a.str_sp(0, 0); a.str_sp(0, 16)
    a.label("ba_grp_loop")
    a.ldr_sp(4, 0)                        # r4 = g (0..4)
    # 读 raw_b0 = fp[14+g], pre_ref = fp[19+g], fec = fp[8+g]
    a.adds_imm(0, 4, 7); a.adds_imm(0, 0, 7)
    _ldrb_w_idx(a, 1, 11, 0); a.str_sp(1, 4)
    a.adds_imm(0, 0, 5)
    _ldrb_w_idx(a, 2, 11, 0); a.str_sp(2, 8)
    a.adds_imm(0, 4, 4); a.adds_imm(0, 0, 4)
    _ldrb_w_idx(a, 3, 11, 0); a.str_sp(3, 12)

    # 32-bit 有符号饱和运算：eff = raw_b0 + (0xA0 - pre_ref) - (cam_fec==0 ? sx8(fec) : 0)
    a.movs(0, 0xA0)
    a.subs_reg(0, 0, 2)                   # 0xA0 - pre_ref (signed i32)
    a.adds_reg(0, 1, 0)                   # raw_b0 + (0xA0 - pre_ref)
    a.cmp_imm(7, 0); a.bne("ba_no_fec")
    _sxtb(a, 3, 3)                        # sx8(fec_canon): +3EV=-24, -3EV=+24
    a.subs_reg(0, 0, 3)                   # eff -= sx8(fec)
    a.label("ba_no_fec")
    _cmp_imm_signed_neg_check(a, 0, "ba_clamp_lo")
    a.cmp_imm(0, 0xFF); a.bls("ba_clamp_ok")
    a.movs(0, 0xFF); a.b_w("ba_clamp_ok")
    a.label("ba_clamp_lo")
    a.movs(0, 0)
    a.label("ba_clamp_ok")
    a.mov(5, 0)                           # r5 = eff_b0 (0..255)

    # 写入遥测快照 CTTL_STATE_RAM+0x20
    _emit_addr(a, 3, CTTL_STATE_RAM + 0x20)
    a.adds_reg(3, 3, 4)                   # CTTL_STATE_RAM + 0x20 + g
    a.strb_imm(1, 3, 0x04)                # last_raw_b0[g]
    a.strb_imm(2, 3, 0x09)                # last_pre_ref[g]
    a.ldr_sp(1, 12); a.strb_imm(1, 3, 0x0E)  # last_fec[g]
    a.strb_imm(5, 3, 0x13)                   # last_eff_b0[g]

    # 检查主控 grp_ram[g] 是否为活跃 TTL 组（mode==1 且 flags>>6 == 3）
    _emit_addr(a, 1, spec.grp_ram)
    a.movs(2, 6); a.muls(2, 4); a.adds_reg(1, 1, 2)
    a.ldrb(0, 1, 0); a.cmp_imm(0, 1); a.bne_far("ba_grp_next")
    a.ldrb(0, 1, 3); a.lsrs_imm(0, 0, 6); a.cmp_imm(0, 3); a.bne_far("ba_grp_next")

    # 置位 ttl_mask |= (1 << g)
    a.ldr_sp(1, 16)
    a.movs(0, 1); _lsls_reg_m4(a, 0, 4); a.orrs(1, 0)
    a.str_sp(1, 16)

    # 更新 TCM 能量缓冲 MAIN_TCM_BUF_RAM[g] = (u16)eff_b0
    _emit_addr(a, 1, MAIN_TCM_BUF_RAM)
    a.lsls_imm(2, 4, 1); a.adds_reg(1, 1, 2)
    a.strh(5, 1, 0)

    # 按组发射 0xE2 (pre_ref), 0xE3 (raw_b0), 0xE4 (fec_canon), 0xE5 (eff_b0)
    a.adds_imm(4, 4, 7); a.adds_imm(4, 4, 3)  # r4 = grp_wire = 0x0A + g
    a.mov(0, 4); a.movs(1, 0xE2); a.ldr_sp(2, 8); a.bl("hlp_tx_delay")
    a.mov(0, 4); a.movs(1, 0xE3); a.ldr_sp(2, 4); a.bl("hlp_tx_delay")
    a.mov(0, 4); a.movs(1, 0xE4); a.ldr_sp(2, 12); a.bl("hlp_tx_delay")
    a.mov(0, 4); a.movs(1, 0xE5); a.mov(2, 5); a.bl("hlp_tx_delay")

    a.label("ba_grp_next")
    a.ldr_sp(4, 0)
    a.adds_imm(4, 4, 1); a.str_sp(4, 0)
    a.cmp_imm(4, 5); a.blo_far("ba_grp_loop")
    a.ldr_sp(1, 16)
    _emit_addr(a, 3, CTTL_STATE_RAM + 0x20)
    a.strb_imm(1, 3, 0x02)                # last_ttl_mask
    a.add_sp(24)

    # A BA frame has no one-byte preload bit. Keep the HSS timing flag,
    # clear stale preloads and select the full D5 19 receiver profile for
    # manual groups as well as groups which already received E5.
    _emit_addr(a, 1, spec.prearm_flag_ram)
    a.movs(0, 0)
    a.strb_imm(0, 1)
    a.cmp_imm(6, 1)
    a.bne("ba_arm")
    a.movs(0, 0x50)
    a.movs(1, 0xC0)
    a.movs(2, 1)
    a.bl("hlp_tx_delay")
    a.label("ba_arm")
    a.movs(0, 0x50)
    a.movs(1, 0xB4)
    a.movs(2, 2)
    a.bl("hlp_tx_delay")

    a.label("ba_exit")
    a.movs(7, 0)                          # 严格还原 r7 = 0 供 0x0801366A 清 rx_idx
    a.b_w(MAIN_SPI_DONE_EXIT)

    # -------------------------------------------------------------------------
    # 6) hook_canon_tcm（0x080166CC）：Canon模式精确线性 TCM (1/1..1/8192, 0.1/0.3 EV)，Godox模式 100% 原版
    #    入口 r0 = eff_b0 (u8), 返回 r0 = manual_code (0x00=1/1 .. min_power_max)
    # -------------------------------------------------------------------------
    a.label("hook_canon_tcm")
    _emit_addr(a, 1, CTTL_PROTO_RAM)
    a.ldrb(1, 1, 0)
    a.cmp_imm(1, 1)
    a.beq("tcm_canon")
    # Godox 模式：执行原版序言 push.w {r4..fp, lr} 并跳回 0x080166D0
    a.emit(MAIN_TCM_ORIG)
    a.b_w(MAIN_TCM_RESUME)

    a.label("tcm_canon")
    # r0 = eff_b0 (0..255); 计算 diff = 0xC0 - r0
    a.movs(1, 0xC0)
    a.subs_reg(1, 1, 0)                   # r1 = 0xC0 - eff_b0 (signed)
    _cmp_imm_signed_neg_check(a, 1, "tcm_full")
    a.cmp_imm(1, 0); a.beq("tcm_full")
    # m_01 = ((diff * 10) + 4) >> 3
    a.movs(2, 10); a.muls(1, 2)
    a.adds_imm(1, 1, 4)
    a.lsrs_imm(0, 1, 3)
    # 钳位至 [0, min_power_max]（支持 1/128..1/8192 全部扩展档位）
    _emit_addr(a, 2, spec.min_power_ram)
    a.ldrb(2, 2, 0)                       # r2 = min_power_max (0x46..0x82)
    a.cmp_reg(0, 2); a.bls("tcm_chk_step")
    a.mov(0, 2)
    a.label("tcm_chk_step")
    # 若 step_mode == 1 (0.3 EV)，按原版 10*q + {0, 3, 7} 网格四舍五入贴齐
    _emit_addr(a, 3, spec.step_mode_ram)
    a.ldrb(3, 3, 0)
    a.cmp_imm(3, 1); a.bne("tcm_ret")
    a.movs(3, 10)
    a.udiv(1, 0, 3)                       # r1 = q = m_01 // 10
    a.mov(3, 1); a.movs(1, 10); a.muls(1, 3)  # r1 = q*10
    a.subs_reg(0, 0, 1)                   # r0 = rem (0..9)
    a.addr_label(3, "tcm_rem_tbl")
    a.ldrb_reg(0, 3, 0)
    a.adds_reg(0, 1, 0)
    a.cmp_reg(0, 2); a.bls("tcm_ret")
    a.mov(0, 2)
    a.b_w("tcm_ret")
    a.label("tcm_full")
    a.movs(0, 0)
    a.label("tcm_ret")
    a.bx_lr()

    # -------------------------------------------------------------------------
    # 7) Page 17 机内 AMOLED「TTL协议 / TTL Proto」高质感单选卡片页（紧凑编码，<=4KB）
    # -------------------------------------------------------------------------
    # hlp_cttl_pal(r0=pal_idx) -> r0 = lv_color_rgb(tbl[idx]) (尾调用节省指令)
    a.label("hlp_cttl_pal")
    a.addr_label(3, "cttl_pal_tbl")
    a.lsls_imm(1, 0, 1); a.adds_reg(1, 1, 0); a.adds_reg(3, 3, 1)
    a.ldrb(0, 3, 0); a.ldrb(1, 3, 1); a.ldrb(2, 3, 2)
    a.b_w(spec.lv_color_rgb)

    # hlp_cttl_style(r0=obj, r1=bg_col, r2=bdr_col, r3=bdr_w)
    a.label("hlp_cttl_style")
    a.push(0xF8, lr=True)
    a.mov(4, 0); a.mov(5, 1); a.mov(6, 2); a.mov(7, 3)
    a.cmp_imm(4, 0); a.beq("cs_ret")
    a.mov(0, 4); a.mov(1, 5); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
    a.mov(0, 4); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)
    a.mov(0, 4); a.mov(1, 7); a.movs(2, 0); a.bl(spec.lv_obj_set_border_width)
    a.mov(0, 4); a.mov(1, 6); a.movs(2, 0); a.bl(spec.lv_obj_set_border_color)
    a.mov(0, 4); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_border_opa)
    a.label("cs_ret")
    a.pop(0xF8, pc=True)

    # items: (x, y, w, h, st_off, flags, en_lbl, cn_lbl)
    # flags: bit0=attach_cb, bit1=save_lbl_only
    ui_items = [
        (14,  12,  46,  46, 0x00, 0x01, "s_cttl_back",   "s_cttl_back"),   # 0: 圆形返回
        (72,  12, 224,  46, 0xFF, 0x00, "s_cttl_en",     "s_cttl_cn"),     # 1: 悬浮无底框标题
        (14,  84, 340, 118, 0x04, 0x01, "s_godox_en",    "s_godox_cn"),    # 2: Godox原版单选卡
        (14, 218, 340, 118, 0x08, 0x01, "s_canon_en",    "s_canon_cn"),    # 3: Canon原版单选卡
        (14, 354, 340,  64, 0x0C, 0x02, "s_stat_godox",  "s_stat_godox"),  # 4: 底部技术状态条
    ]

    a.label("build_canon_ttl_page")
    a.push(0xF8, lr=True)                 # push {r3..r7, lr} (24B)
    a.sub_sp(16)                          # total 40B, 8B 对齐
    a.mov(4, 0)                           # r4 = win
    _emit_addr(a, 5, CTTL_STATE_RAM)
    _emit_addr(a, 0, CTTL_PROTO_RAM)
    a.ldrb(1, 0, 0); a.cmp_imm(1, 1); a.bls("bcp_norm_ok")
    a.movs(1, 0); a.strb_imm(1, 0, 0)
    a.label("bcp_norm_ok")

    # 顶部细分割线 (20, 66, 328, 1)
    a.movw(0, 328); a.str_sp(0, 0); a.movs(0, 1); a.str_sp(0, 4)
    a.mov(0, 4); a.movs(1, 1); a.movs(2, 20); a.movs(3, 66)
    a.bl(spec.obj_rect_fn); a.str_sp(0, 12)
    a.movs(1, 2); a.bl(spec.lv_obj_clear_flag)
    a.movs(0, 6); a.bl("hlp_cttl_pal")    # #26262C
    a.mov(1, 0); a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
    a.ldr_sp(0, 12); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)

    a.movs(6, 0)
    a.label("bcp_loop")
    a.addr_label(0, "cttl_ui_table")
    a.movs(1, 20); a.mov(7, 6); a.muls(7, 1); a.adds_reg(7, 7, 0)
    a.ldrh(0, 7, 4); a.str_sp(0, 0)
    a.ldrh(0, 7, 6); a.str_sp(0, 4)
    a.ldrh(2, 7, 0); a.ldrh(3, 7, 2)
    a.mov(0, 4); a.movs(1, 1); a.bl(spec.obj_card_fn); a.str_sp(0, 12)

    # 圆角表: [23, 0, 20, 20, 16]
    a.addr_label(2, "cttl_rad_tbl"); a.ldrb_reg(1, 2, 6)
    a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)

    # 静态项样式（idx=0 返回圆钮 #1C1C1E, idx=4 底状态条 #111113, 均带 1px #2E2E34 细边框）
    a.cmp_imm(6, 0); a.beq("bcp_st0")
    a.cmp_imm(6, 4); a.bne("bcp_f_sel")
    a.movs(0, 8); a.b_w("bcp_st_go")
    a.label("bcp_st0")
    a.movs(0, 7)
    a.label("bcp_st_go")
    a.bl("hlp_cttl_pal"); a.str_sp(0, 8)
    a.movs(0, 9); a.bl("hlp_cttl_pal"); a.mov(2, 0)
    a.ldr_sp(0, 12); a.ldr_sp(1, 8); a.movs(3, 1); a.bl("hlp_cttl_style")

    # 字体与中英文文本（idx=4: font_16, idx=0: font_en, idx=1/2/3: CN->font_cttl_cn / EN->font_en）
    a.label("bcp_f_sel")
    a.cmp_imm(6, 4); a.bne("bcp_f_c0")
    _emit_addr(a, 0, spec.font_16_addr); a.str_sp(0, 0)
    a.ldr(0, 7, 12); a.str_sp(0, 8); a.b_w("bcp_f_mk")
    a.label("bcp_f_c0")
    a.cmp_imm(6, 0); a.beq("bcp_f_en")
    _emit_addr(a, 0, spec.ui_busy_ram); a.ldrb(0, 0, 3); a.cmp_imm(0, 0); a.bne("bcp_f_en")
    _emit_addr(a, 0, CTTL_FONT_BASE); a.str_sp(0, 0)
    a.ldr(0, 7, 16); a.str_sp(0, 8); a.b_w("bcp_f_mk")
    a.label("bcp_f_en")
    _emit_addr(a, 0, spec.font_en_addr); a.str_sp(0, 0)
    a.ldr(0, 7, 12); a.str_sp(0, 8)
    a.label("bcp_f_mk")
    a.bl(spec.lv_color_white); a.str_sp(0, 4)
    a.ldr_sp(0, 12)
    a.cmp_imm(6, 2); a.beq("bcp_tl")
    a.cmp_imm(6, 3); a.beq("bcp_tl")
    a.movs(1, 9); a.movs(2, 0); a.movs(3, 0); a.b_w("bcp_mk_l")
    a.label("bcp_tl")
    a.movs(1, 1); a.movs(2, 22); a.movs(3, 22)
    a.label("bcp_mk_l")
    a.bl(spec.lbl_create_fn)

    # 单选卡 idx=2/3：保存 lbl、副标题 (font_16 #8E8E93) 与右侧 26×26 圆形指示灯
    a.cmp_imm(6, 2); a.beq("bcp_radio")
    a.cmp_imm(6, 3); a.bne("bcp_st_obj")
    a.label("bcp_radio")
    a.subs_imm(3, 6, 2); a.lsls_imm(3, 3, 2); a.adds_reg(3, 5, 3)
    a.str(0, 3, 0x18)                     # lbl_godox(+0x18) / lbl_canon(+0x1C)
    a.cmp_imm(6, 2); a.bne("bcp_r_c")
    a.addr_label(1, "s_sub_godox"); a.b_w("bcp_r_sub")
    a.label("bcp_r_c")
    a.addr_label(1, "s_sub_canon")
    a.label("bcp_r_sub")
    a.str_sp(1, 8)
    a.movs(0, 10); a.bl("hlp_cttl_pal"); a.str_sp(0, 4)  # #8E8E93
    _emit_addr(a, 0, spec.font_16_addr); a.str_sp(0, 0)
    a.ldr_sp(0, 12); a.movs(1, 1); a.movs(2, 22); a.movs(3, 74); a.bl(spec.lbl_create_fn)
    a.movs(0, 26); a.str_sp(0, 0); a.str_sp(0, 4)
    a.ldr_sp(0, 12); a.movs(1, 1); a.movw(2, 292); a.movs(3, 46)
    a.bl(spec.obj_rect_fn); a.str_sp(0, 8)
    a.movs(1, 2); a.bl(spec.lv_obj_clear_flag)
    a.ldr_sp(0, 8); a.movs(1, 13); a.movs(2, 0); a.bl(spec.lv_obj_set_radius)
    a.subs_imm(3, 6, 2); a.lsls_imm(3, 3, 2); a.adds_reg(3, 5, 3)
    a.ldr_sp(0, 8); a.str(0, 3, 0x10)     # dot_godox(+0x10) / dot_canon(+0x14)

    a.label("bcp_st_obj")
    a.ldrb(1, 7, 8); a.cmp_imm(1, 0xFF); a.beq("bcp_chk_cb")
    a.ldrb(2, 7, 9); a.movs(3, 2); a.ands(2, 3); a.cmp_imm(2, 0); a.bne("bcp_store")
    a.ldr_sp(0, 12)
    a.label("bcp_store")
    a.str_reg(0, 5, 1)

    a.label("bcp_chk_cb")
    a.ldrb(2, 7, 9); a.movs(3, 1); a.ands(2, 3); a.cmp_imm(2, 0); a.beq("bcp_next")
    a.ldr_sp(0, 12); a.addr_label(1, "cttl_page_cb", add=1); a.movs(2, 0); a.movs(3, 0)
    a.bl(spec.lv_obj_add_event_cb)

    a.label("bcp_next")
    a.adds_imm(6, 6, 1); a.cmp_imm(6, len(ui_items)); a.blo_far("bcp_loop")

    # 左侧原生白色滑动退出提示条（0, 0xB2, 4, 0x5C）
    a.movs(0, 4); a.str_sp(0, 0); a.movs(0, 0x5C); a.str_sp(0, 4)
    a.mov(0, 4); a.movs(1, 1); a.movs(2, 0); a.movs(3, 0xB2); a.bl(spec.obj_rect_fn)
    a.str_sp(0, 12)
    a.bl(spec.lv_color_white); a.mov(1, 0); a.ldr_sp(0, 12); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_color)
    a.ldr_sp(0, 12); a.movs(1, 0xFF); a.movs(2, 0); a.bl(spec.lv_obj_set_bg_opa)

    a.bl("hlp_refresh_cttl_ui")
    a.add_sp(16)
    a.pop(0xF8, pc=True)

    # 紧凑循环刷新两张单选卡（i=0: Godox, i=1: Canon）+ 底部状态条
    a.label("hlp_refresh_cttl_ui")
    a.push(0xF8, lr=True)
    a.sub_sp(24)                          # [0]=amber, [4]=act_bg, [8]=inact_bg, [12]=bdr, [16]=ring, [20]=white
    _emit_addr(a, 5, CTTL_STATE_RAM)
    _emit_addr(a, 0, CTTL_PROTO_RAM); a.ldrb(4, 0, 0)
    a.cmp_imm(4, 1); a.beq("rf_m_ok")
    a.movs(4, 0)
    a.label("rf_m_ok")
    a.movs(6, 0)
    a.label("rf_pal_lp")
    a.mov(0, 6); a.bl("hlp_cttl_pal")
    a.lsls_imm(1, 6, 2); a.mov(2, 13); a.str_reg(0, 2, 1)
    a.adds_imm(6, 6, 1); a.cmp_imm(6, 6); a.blo("rf_pal_lp")

    a.movs(6, 0)                          # r6 = 0 (Godox), 1 (Canon)
    a.label("rf_card_lp")
    a.lsls_imm(7, 6, 2); a.adds_reg(7, 5, 7)
    a.ldr(0, 7, 4)
    a.cmp_reg(6, 4); a.bne("rf_inact")
    a.ldr_sp(1, 4); a.ldr_sp(2, 0); a.movs(3, 2); a.bl("hlp_cttl_style")
    a.ldr(0, 7, 0x10); a.ldr_sp(1, 0); a.ldr_sp(2, 0); a.movs(3, 2); a.bl("hlp_cttl_style")
    a.ldr(0, 7, 0x18); a.ldr_sp(1, 0); a.b_w("rf_txtc")
    a.label("rf_inact")
    a.ldr_sp(1, 8); a.ldr_sp(2, 12); a.movs(3, 1); a.bl("hlp_cttl_style")
    a.ldr(0, 7, 0x10); a.ldr_sp(1, 8); a.ldr_sp(2, 16); a.movs(3, 2); a.bl("hlp_cttl_style")
    a.ldr(0, 7, 0x18); a.ldr_sp(1, 20)
    a.label("rf_txtc")
    a.cmp_imm(0, 0); a.beq("rf_card_nx")
    a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
    a.label("rf_card_nx")
    a.adds_imm(6, 6, 1); a.cmp_imm(6, 2); a.blo("rf_card_lp")

    a.ldr(6, 5, 0x0C); a.cmp_imm(6, 0); a.beq("rf_cttl_done")
    a.cmp_imm(4, 1); a.beq("rf_s_canon")
    a.ldr_sp(1, 16); a.addr_label(7, "s_stat_godox"); a.b_w("rf_s_set")
    a.label("rf_s_canon")
    a.ldr_sp(1, 0); a.addr_label(7, "s_stat_canon")
    a.label("rf_s_set")
    a.mov(0, 6); a.movs(2, 0); a.bl(spec.lv_obj_set_text_color)
    a.mov(0, 6); a.mov(1, 7); a.bl(spec.lv_label_set_text)
    a.label("rf_cttl_done")
    a.add_sp(24)
    a.pop(0xF8, pc=True)

    # 触摸回调 cttl_page_cb(lv_event_t *e)
    a.label("cttl_page_cb")
    a.push(0xF8, lr=True)
    a.ldrb(1, 0, 8); a.cmp_imm(1, 4); a.bne("ccb_ret")  # LV_EVENT_SHORT_CLICKED == 4
    _emit_addr(a, 1, spec.ui_busy_ram); a.ldrb(1, 1, 0xB); a.cmp_imm(1, 0); a.bne("ccb_ret")
    a.ldr(4, 0, 4); a.cmp_imm(4, 0); a.beq("ccb_ret")
    _emit_addr(a, 5, CTTL_STATE_RAM)

    # < 返回设置页
    a.ldr(0, 5, 0); a.cmp_reg(4, 0); a.bne("ccb_chk_godox")
    _emit_addr(a, 1, spec.ui_busy_ram)
    a.movs(0, 0); a.strb_imm(0, 1, 0)
    a.movs(0, 1); a.strb_imm(0, 1, 0xA)
    a.b_w("ccb_ret")

    a.label("ccb_chk_godox")
    a.ldr(0, 5, 4); a.cmp_reg(4, 0); a.bne("ccb_chk_canon")
    a.movs(6, 0); a.b_w("ccb_apply")

    a.label("ccb_chk_canon")
    a.ldr(0, 5, 8); a.cmp_reg(4, 0); a.bne("ccb_ret")
    a.movs(6, 1)

    a.label("ccb_apply")
    _emit_addr(a, 1, CTTL_PROTO_RAM)
    a.ldrb(7, 1, 0)
    a.strb_imm(6, 1, 0)
    a.bl("hlp_refresh_cttl_ui")
    a.cmp_reg(7, 6); a.beq("ccb_ret")
    a.bl(spec.save_wrap)                  # 掉电持久化写入原生设置 Flash 0x080F7800
    _emit_addr(a, 1, MAIN_A0_ASYNC_FLAG_RAM)
    a.movs(0, 1); a.strb_imm(0, 1, 0)     # 异步触发主循环 0xA0 热推热靴，绝不阻塞触摸回调

    a.label("ccb_ret")
    a.pop(0xF8, pc=True)

    # -------------------------------------------------------------------------
    # 8) 字符串表 + UI 控件表 + 7 字 4bpp 抗锯齿中文 fallback 字库
    # -------------------------------------------------------------------------
    a.label("b1_code_tbl")
    a.emit(bytes([0x23, 0x63, 0xA3, 0xE3, 0xE3]))
    a.label("tcm_rem_tbl")
    a.emit(bytes([0, 0, 3, 3, 3, 7, 7, 7, 7, 10]))
    a.label("cttl_rad_tbl")
    a.emit(bytes([23, 0, 20, 20, 16]))
    a.label("cttl_pal_tbl")
    # 0:amber, 1:act_bg, 2:inact_bg, 3:bdr, 4:ring, 5:white, 6:div, 7:back_bg, 8:stat_bg, 9:stat_bdr, 10:muted
    a.emit(bytes([
        0xFD, 0x9F, 0x0A, 0x28, 0x1D, 0x0A, 0x16, 0x16, 0x18,
        0x2C, 0x2C, 0x32, 0x58, 0x58, 0x60, 0xFF, 0xFF, 0xFF,
        0x26, 0x26, 0x2C, 0x1C, 0x1C, 0x1E, 0x11, 0x11, 0x13,
        0x2E, 0x2E, 0x34, 0x8E, 0x8E, 0x93,
    ]))
    a.cstr("s_cttl_back", "<")
    a.cstr("s_cttl_cn", CTTL_STR_TILE_CN)
    a.cstr("s_cttl_en", CTTL_STR_TILE_EN)
    a.cstr("s_godox_cn", CTTL_STR_GODOX_CN)
    a.cstr("s_godox_en", CTTL_STR_GODOX_EN)
    a.cstr("s_canon_cn", CTTL_STR_CANON_CN)
    a.cstr("s_canon_en", CTTL_STR_CANON_EN)
    a.cstr("s_sub_godox", "RF 0xB9 Stock")
    a.cstr("s_sub_canon", "RF 0xE0-E5 Canon E-TTL II")
    a.cstr("s_stat_godox", CTTL_STR_STAT_GODOX)
    a.cstr("s_stat_canon", CTTL_STR_STAT_CANON)

    a.align(4)
    a.label("cttl_ui_table")
    for x, y, w, h, st_off, flags, en_lbl, cn_lbl in ui_items:
        a.emit(struct.pack("<HHHHBBH", x, y, w, h, st_off, flags, 0))
        a.word_label(en_lbl)
        a.word_label(cn_lbl)
    a.align(4)

    code = a.build()
    if len(code) > CTTL_INJ_SIZE:
        raise ValueError("主控 Canon TTL 注入 %d B 超出 4 KiB 预留区 %d B" % (len(code), CTTL_INJ_SIZE))
    return code, {
        "hook_sync_d0_mode": a.labels["hook_sync_d0_mode"],
        "hook_sync_a0_mode": a.labels["hook_sync_a0_mode"],
        "hook_spi_rx_hdr": a.labels["hook_spi_rx_hdr"],
        "hook_spi_rx_dispatch": a.labels["hook_spi_rx_dispatch"],
        "canon_rx_b1": a.labels["canon_rx_b1"],
        "canon_rx_ba": a.labels["canon_rx_ba"],
        "hook_canon_tcm": a.labels["hook_canon_tcm"],
        "build_canon_ttl_page": a.labels["build_canon_ttl_page"],
        "hlp_refresh_cttl_ui": a.labels["hlp_refresh_cttl_ui"],
        "cttl_page_cb": a.labels["cttl_page_cb"],
        "font_cttl_cn": CTTL_FONT_BASE,
        "size": len(code),
    }


def build_cttl_font_blob(spec) -> bytes:
    """构建独立放置于 0x080F0780 的 LVGL v8 7 字 4bpp 抗锯齿中文 fallback 字库（佳/协/原/牛/神/能/议）。"""
    from families import x3_family
    a = x3_family._Asm(CTTL_FONT_BASE)
    glyphs = _decode_cttl_cn_glyphs()
    r_start = glyphs[0][0]
    r_end = glyphs[-1][0]
    r_len = (r_end - r_start) + 1
    deltas = [g[0] - r_start for g in glyphs]

    a.label("font_cttl_cn")
    a.emit(struct.pack("<IIIII",
                       spec.lv_font_get_dsc_fn,
                       spec.lv_font_get_bmp_fn,
                       33, 8, 0x0001FD00))
    a.word_label("cttl_font_dsc")
    a.emit(struct.pack("<II", spec.font_cn_addr, 0))

    a.label("cttl_font_dsc")
    a.word_label("cttl_glyph_bmp")
    a.word_label("cttl_glyph_dsc")
    a.word_label("cttl_cmap")
    a.emit(struct.pack("<IHHI", 0, 0x0010, 0x0801, 0))

    a.label("cttl_cmap")
    a.emit(struct.pack("<IHH", r_start, r_len, 1))
    a.word_label("cttl_cmap_ulist")
    a.emit(struct.pack("<IHBB", 0, len(glyphs), 3, 0))

    a.label("cttl_cmap_ulist")
    for d in deltas:
        a.emit(struct.pack("<H", d))
    a.align(4)

    a.label("cttl_glyph_dsc")
    a.emit(b"\x00" * 8)
    bmp_blob = bytearray()
    for _cp, adv, bw, bh, ox, oy, raw in glyphs:
        bidx = len(bmp_blob)
        w0 = ((adv * 16) << 20) | (bidx & 0xFFFFF)
        a.emit(struct.pack("<IBBbb", w0, bw, bh, ox, oy))
        bmp_blob.extend(raw)
    a.label("cttl_glyph_bmp")
    a.emit(bytes(bmp_blob))
    a.align(4)
    blob = a.build()
    if len(blob) > CTTL_FONT_SIZE:
        raise ValueError("Canon TTL 字库 %d B 超出 0x080F0780 预留区 %d B" % (len(blob), CTTL_FONT_SIZE))
    return blob


# ===========================================================================
# 3) 统一补丁清单与检测（同时覆盖主控 MCU + 内嵌热靴子固件）
# ===========================================================================
def canon_ttl_patched_regions(spec) -> list[tuple[int, bytes, bytes, str]]:
    """返回 X3-C 双 MCU Direct EV TTL 全部补丁区（主控 VA 统一寻址）。"""
    from families import x3_family
    _Asm = x3_family._Asm

    main_code, mlo = build_main_canon_ttl_injection(spec)
    font_blob = build_cttl_font_blob(spec)
    hs_code, hlo = build_hs_canon_ttl_injection()

    def _bl(src: int, dst: int) -> bytes:
        b = _Asm(src); b.bl(dst); return b.build()

    def _bw(src: int, dst: int) -> bytes:
        b = _Asm(src); b.b_w(dst); return b.build()

    hs_bl = _encode_thumb_bl(HS_HOOK_VA, hlo["hook_hs_canon_ttl"])

    return [
        # 主控代码洞 0x080ED000 (4 KiB)
        (CTTL_INJ_BASE, b"\xff" * len(main_code), main_code,
         "主控 Direct EV TTL 引擎 + TCM + Page 17 AMOLED UI (%d B)" % len(main_code)),
        # 扩展字库 0x080F0780 (2176 B)
        (CTTL_FONT_BASE, b"\xff" * len(font_blob), font_blob,
         "主控 0x080F0780 7字4bpp抗锯齿中文字库 font_cttl_cn (%d/%d B)" % (len(font_blob), CTTL_FONT_SIZE)),
        # 主控 -> 热靴协议模式同步 (0xD0 / 0xA0#1 / 0xA0#2)
        (MAIN_D0_SYNC_HOOK, MAIN_D0_SYNC_ORIG, _bl(MAIN_D0_SYNC_HOOK, mlo["hook_sync_d0_mode"]),
         "0xD0 同步帧字节+7: BL -> 注入 TTL_PROTO_MODE(0x20000DF3) 至热靴 0x2000011F"),
        (MAIN_A0_SYNC1_HOOK, MAIN_A0_SYNC1_ORIG, _bl(MAIN_A0_SYNC1_HOOK, mlo["hook_sync_a0_mode"]),
         "0xA0#1 同步帧字节+8: BL -> 注入 TTL_PROTO_MODE 至热靴 0x2000011F"),
        (MAIN_A0_SYNC2_HOOK, MAIN_A0_SYNC2_ORIG, _bl(MAIN_A0_SYNC2_HOOK, mlo["hook_sync_a0_mode"]),
         "0xA0#2 同步帧字节+8: BL -> 注入 TTL_PROTO_MODE 至热靴 0x2000011F"),
        # 主控 SPI1 RX 接收 0xBA (25B) 与 Canon 模式 0xB1 预闪
        (MAIN_SPI_HDR_HOOK, MAIN_SPI_HDR_ORIG, _bw(MAIN_SPI_HDR_HOOK, mlo["hook_spi_rx_hdr"]),
         "SPI1 RX 帧头识别: B.W -> 扩展 0xBA(25B, csum=0xBB) Canon原始遥测帧"),
        (MAIN_SPI_DISP_HOOK, MAIN_SPI_DISP_ORIG, _bw(MAIN_SPI_DISP_HOOK, mlo["hook_spi_rx_dispatch"]),
         "SPI1 RX 分发: B.W -> Canon 0xBA/0xB1 私有协议 0xE0..0xE5（Godox模式回原版 TBB）"),
        # 主控 TCM 精确线性转换
        (MAIN_TCM_HOOK, MAIN_TCM_ORIG, _bw(MAIN_TCM_HOOK, mlo["hook_canon_tcm"]),
         "TCM tcm_convert_fn(0x080166CC): B.W -> 8->10 units/EV 线性无损 TCM（支持 1/1..1/8192）"),
        # 热靴 MCU 钩子与尾部 128B 代码洞（通过主固件 VA 0x080F8000+ 自动落位，开机自动升级热靴 MCU）
        (_hs_va_to_main_va(HS_HOOK_VA), HS_HOOK_ORIG, hs_bl,
         "热靴 MCU hotshoe_ttl_dispatch(0x08004C16): BL -> Direct EV / Stock 模式分流"),
        (_hs_va_to_main_va(HS_CAVE_VA), b"\x00" * len(hs_code), hs_code,
         "热靴 MCU 尾部空白区(0x08007D9C): 25B 0xBA 热靴原始物理量流式发送器 (%d B)" % len(hs_code)),
    ]


def detect_canon_ttl_from_image(spec, patched: bytes) -> bool:
    """从已打补丁的 X3-C 镜像探测是否启用了 Direct EV TTL 引擎。"""
    off = CTTL_INJ_BASE - spec.base
    if off < 0 or off + len(CTTL_HDR_MAGIC) > len(patched):
        return False
    return patched[off:off + len(CTTL_HDR_MAGIC)] == CTTL_HDR_MAGIC


# ===========================================================================
# 4) 双 MCU Unicorn 完整实证验证套件（Cortex-M0 热靴 + Cortex-M4 主控）
# ===========================================================================
def verify_canon_ttl_suite(spec, orig: bytes, patched: bytes, key: int,
                           canon_ttl_page_id: int = 17) -> list[tuple[bool, str]]:
    """端到端仿真验证：热靴 Cortex-M0 + 主控 Cortex-M4 + RF 0xE0..0xE5 + TCM + Page 17 UI + 字库。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE, UcError
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
        UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR,
    )

    results: list[tuple[bool, str]] = []
    main_code, mlo = build_main_canon_ttl_injection(spec)
    hs_code, hlo = build_hs_canon_ttl_injection()

    # 静态块一致性 + 余量未越界检查
    o_m = CTTL_INJ_BASE - spec.base
    got_m = patched[o_m:o_m + len(main_code)]
    rest_m = patched[o_m + len(main_code):o_m + CTTL_INJ_SIZE]
    results.append((got_m == main_code and rest_m == b"\xff" * len(rest_m),
                    "Canon TTL 主控注入区 0x%08X（%d/%d B）内容一致且余量全 0xFF"
                    % (CTTL_INJ_BASE, len(main_code), CTTL_INJ_SIZE)))
    o_h = _hs_va_to_main_va(HS_CAVE_VA) - spec.base
    got_h = patched[o_h:o_h + len(hs_code)]
    rest_h = patched[o_h + len(hs_code):o_h + HS_CAVE_SIZE]
    results.append((got_h == hs_code and rest_h == b"\x00" * len(rest_h),
                    "Canon TTL 热靴 MCU 注入区 0x%08X（%d/%d B）内容一致且尾部保持 0x00"
                    % (HS_CAVE_VA, len(hs_code), HS_CAVE_SIZE)))

    # -----------------------------------------------------------------------
    # A) 热靴 MCU (STM32F0 Cortex-M0) Unicorn 仿真测试
    # -----------------------------------------------------------------------
    hs_bin = patched[_hs_va_to_main_va(HS_MCU_BASE) - spec.base:]

    def run_hs_4bc0(mode_flag: int, cam_id: int, b4_state: int, cam_fec: int,
                    mode_sync: int, grp_modes: list[int], raw_b0: list[int],
                    pre_ref: list[int], fec_canon: list[int],
                    stale_179: int = 0) -> tuple[int, list[int]]:
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(0x08000000, 0x10000)
        uc.mem_map(0x20000000, 0x2000)
        uc.mem_map(0x48000000, 0x10000)   # STM32F0 GPIOA/GPIOB
        uc.mem_write(HS_MCU_BASE, hs_bin)
        sentinel = 0x20001F00
        uc.mem_write(sentinel, bytes.fromhex("fee7"))

        uc.mem_write(HS_MODE_RAM, bytes([mode_flag & 0xFF]))
        uc.mem_write(0x2000016F, bytes([cam_id & 0xFF]))
        uc.mem_write(0x2000015C, bytes([b4_state & 0xFF]))
        uc.mem_write(0x20000137, bytes([cam_fec & 0xFF]))
        uc.mem_write(0x2000013D, bytes([mode_sync & 0xFF]))
        uc.mem_write(0x20000179, bytes([stale_179 & 0xFF]))
        uc.mem_write(0x2000013E, bytes(grp_modes))
        uc.mem_write(0x2000015D, bytes(raw_b0))
        uc.mem_write(0x20000162, bytes(pre_ref))
        uc.mem_write(0x2000014C, bytes(fec_canon))

        spi_tx: list[int] = []
        noop_stubs = {0x080026EE, 0x080026AC, 0x08002FCA, 0x08002F0C, HS_DELAY_FN}

        def hs_hook(_u, addr, _sz, _ud):
            if addr == sentinel:
                _u.emu_stop()
                return
            if addr == HS_SPI_TX_FN:
                b = _u.reg_read(UC_ARM_REG_R0) & 0xFF
                spi_tx.append(b)
                # 末字节读取 ACK (0xFF) 时按帧头回 ACK
                if b == 0xFF and spi_tx:
                    _u.reg_write(UC_ARM_REG_R0, spi_tx[0])
                else:
                    _u.reg_write(UC_ARM_REG_R0, 0)
                _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))
            elif addr in noop_stubs:
                _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))

        uc.hook_add(UC_HOOK_CODE, hs_hook)
        uc.reg_write(UC_ARM_REG_SP, 0x200005E0)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.emu_start(0x08004BC0 | 1, 0, count=200000)
        return uc.reg_read(UC_ARM_REG_R0), spi_tx

    # A1) Godox 模式 (0)：发送 9B 0xB6 + 0xFF ACK 读（共 10 字节），保持原版机身偏置
    ret_g, tx_g = run_hs_4bc0(
        mode_flag=0, cam_id=0x1B, b4_state=0x0A, cam_fec=1, mode_sync=0x00,
        grp_modes=[0, 0, 6, 6, 6], raw_b0=[0xA8, 0xA0, 0x80, 0x80, 0x80],
        pre_ref=[0xA0] * 5, fec_canon=[0] * 5,
    )
    ok_hs_godox = (ret_g == 0 and len(tx_g) == 10 and tx_g[0] == 0xB6
                   and tx_g[3] == 0xA0 and tx_g[4] == 0x98)  # cam 0x1B 原版 -8 偏置保留
    results.append((ok_hs_godox,
                    "[热靴 M0] Godox 原版模式(0): ret=%d len=%d hdr=0x%02X grpA=0x%02X(原版0x1B-8) grpB=0x%02X"
                    % (ret_g, len(tx_g), tx_g[0] if tx_g else 0,
                       tx_g[3] if len(tx_g) > 3 else 0, tx_g[4] if len(tx_g) > 4 else 0)))

    # A2) Canon 模式 (1)：6 款不同Canon机身 ID + stale_179=1 全部输出完全一致的零偏置 25B 0xBA！
    canon_frames = []
    for cid, b4s in ((0x09, 0x0A), (0x11, 0x0A), (0x1B, 0x0A), (0x21, 0x0A), (0x39, 0x0A), (0x27, 0x0A)):
        r_c, tx_c = run_hs_4bc0(
            mode_flag=1, cam_id=cid, b4_state=b4s, cam_fec=0, mode_sync=0x02,
            grp_modes=[0, 0, 1, 6, 0], raw_b0=[0xB0, 0x98, 0x00, 0x00, 0x70],
            pre_ref=[0xA0, 0x98, 0xA0, 0xA0, 0xA0], fec_canon=[0xF8, 0x08, 0x00, 0x00, 0x18],
            stale_179=1,
        )
        csum_want = (0xBB + sum(tx_c[1:24])) & 0xFF
        ok_one = (r_c == 0 and len(tx_c) == 26 and tx_c[0] == 0xBA
                  and tx_c[24] == csum_want and tx_c[25] == 0xFF
                  and tx_c[14:19] == [0xB0, 0x98, 0x00, 0x00, 0x70])
        canon_frames.append((ok_one, bytes(tx_c[:25])))
    ok_hs_canon = all(x[0] for x in canon_frames) and len({x[1] for x in canon_frames}) == 1
    sample_ba_frame = canon_frames[0][1]
    results.append((ok_hs_canon,
                    "[热靴 M0] Canon 原版模式(1): 6款机身ID(0x09/11/1B/21/39/27)+stale179 零偏置输出 100%% 逐字节一致 (25B 0xBA, csum OK)"))

    # -----------------------------------------------------------------------
    # B) 主控 MCU (AT32F435 Cortex-M4F) Unicorn 仿真环境
    # -----------------------------------------------------------------------
    UC_FLASH = 0x08004000
    UC_RAM = 0x20000000
    UC_STACK = 0x20047000
    UC_SENTINEL = 0x20040000

    def make_main_uc():
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(UC_FLASH, 0x100000)
        uc.mem_map(UC_RAM, 0x80000)
        uc.mem_map(0x40000000, 0x100000)
        uc.mem_write(spec.base, patched)
        uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
        rec = {
            "send_prop": [], "send_short": [], "spi_ack": [],
            "prearm": 0, "save": 0, "a0_push": 0,
            "lv_bg": [], "lv_txt": [], "lv_cards": [],
        }
        next_obj = [0x20030000]
        skip_stubs = {
            MAIN_DELAY_US_FN, 0x08038400, 0x08038128, 0x080382C8, 0x08038224,
            0x08038216, 0x080380C4, 0x08035C78, 0x080138DC, 0x08013688,
            0x0800BDDC, 0x0800C0CC, 0x08031696, 0x08031594, 0x0802D97A,
            spec.lv_obj_set_border_color, spec.lv_obj_set_border_opa,
            spec.lv_obj_set_border_width, spec.lv_obj_set_text_color,
            spec.lv_obj_add_flag, spec.lv_obj_clear_flag,
        }

        def m_hook(_u, addr, _sz, _ud):
            if addr == UC_SENTINEL:
                _u.emu_stop()
                return
            if addr == spec.send_prop:
                rec["send_prop"].append((
                    _u.reg_read(UC_ARM_REG_R0) & 0xFF,
                    _u.reg_read(UC_ARM_REG_R1) & 0xFF,
                    _u.reg_read(UC_ARM_REG_R2) & 0xFF,
                ))
            elif addr == spec.send_short:
                rec["send_short"].append(_u.reg_read(UC_ARM_REG_R0) & 0xFF)
            elif addr == 0x080381D6:  # spi_send_byte(SPI1, val)
                rec["spi_ack"].append(_u.reg_read(UC_ARM_REG_R1) & 0xFF)
            elif addr == spec.hotshoe_prearm:
                rec["prearm"] += 1
            elif addr == spec.save_wrap:
                rec["save"] += 1
            elif addr == MAIN_A0_PUSH_FN:
                rec["a0_push"] += 1
            elif addr in (spec.obj_card_fn, spec.obj_rect_fn, spec.lbl_create_fn):
                ptr = next_obj[0]; next_obj[0] += 0x20
                rec["lv_cards"].append((addr, ptr))
                _u.reg_write(UC_ARM_REG_R0, ptr)
            elif addr == spec.lv_color_rgb:
                c = ((_u.reg_read(UC_ARM_REG_R0) & 0xFF) << 16
                     | (_u.reg_read(UC_ARM_REG_R1) & 0xFF) << 8
                     | (_u.reg_read(UC_ARM_REG_R2) & 0xFF))
                _u.reg_write(UC_ARM_REG_R0, c)
            elif addr == spec.lv_color_white:
                _u.reg_write(UC_ARM_REG_R0, 0xFFFFFF)
            elif addr == spec.lv_obj_set_bg_color:
                rec["lv_bg"].append((_u.reg_read(UC_ARM_REG_R0), _u.reg_read(UC_ARM_REG_R1)))
            elif addr == spec.lv_label_set_text:
                p = _u.reg_read(UC_ARM_REG_R1)
                raw = bytes(_u.mem_read(p, 32)).split(b"\x00", 1)[0]
                rec["lv_txt"].append((_u.reg_read(UC_ARM_REG_R0), raw.decode("utf-8", "replace")))
            elif addr in skip_stubs:
                if addr == 0x08038216:
                    _u.reg_write(UC_ARM_REG_R0, 1)
            else:
                return
            _u.reg_write(UC_ARM_REG_PC, _u.reg_read(UC_ARM_REG_LR))

        uc.hook_add(UC_HOOK_CODE, m_hook)
        return uc, rec

    def call_main(uc, entry: int, r0: int = 0, r1: int = 0, r2: int = 0, r3: int = 0) -> int:
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        uc.reg_write(UC_ARM_REG_R0, r0)
        uc.reg_write(UC_ARM_REG_R1, r1)
        uc.reg_write(UC_ARM_REG_R2, r2)
        uc.reg_write(UC_ARM_REG_R3, r3)
        uc.emu_start(entry | 1, 0, count=500000)
        return uc.reg_read(UC_ARM_REG_R0)

    # B1) 主控 -> 热靴模式同步（0xD0 & 0xA0#1/#2: 0x20000DF3 = 0 / 1 / 0xFF -> byte 8 = 0 / 1 / 0）
    uc, rec = make_main_uc()
    sync_ok = True
    for raw_val, want_b in ((0, 0), (1, 1), (0xFF, 0)):
        uc.mem_write(CTTL_PROTO_RAM, bytes([raw_val]))
        # 测 hook_sync_a0_mode
        uc.mem_write(0x20000C8D, b"\x00" * 16)
        call_main(uc, mlo["hook_sync_a0_mode"], r0=0x55, r3=0x20000C8D)
        got7, got8 = uc.mem_read(0x20000C8D + 7, 2)
        # 测 hook_sync_d0_mode
        uc.mem_write(UC_STACK + 0x13, b"\xAA")
        call_main(uc, mlo["hook_sync_d0_mode"])
        got_d0 = uc.mem_read(UC_STACK + 0x13, 1)[0]
        sync_ok &= (got7 == 0x55 and got8 == want_b and got_d0 == want_b)
    results.append((sync_ok,
                    "[主控 M4] 0xD0 / 0xA0 模式同步钩子: 0x20000DF3(0/1/0xFF) -> 热靴字节+8(0/1/0) 全部精确"))

    # B2) 主控 SPI1 RX 0xBA（含 Gr 混合 TTL+M+OFF、pre_ref 偏置、下溢防爆闪、上溢防黑屏、HSS）
    def feed_spi1_frame(uc, frame: bytes):
        uc.mem_write(0x200000A0 + 2, b"\x00")   # rx_idx = 0
        uc.mem_write(0x200000A0 + 4, b"\x00")   # not in special mode
        for b in frame:
            call_main(uc, 0x08012D8C, r0=b)

    uc, rec = make_main_uc()
    uc.mem_write(CTTL_PROTO_RAM, b"\x01")
    # 配置 5 组：A=TTL(ON), B=TTL(ON), C=M(ON), D=OFF, E=TTL(ON)
    grp_init = bytearray(30)
    for g, (m, flg) in enumerate([(1, 0xC0), (1, 0xC0), (0, 0xC0), (1, 0x00), (1, 0xC0)]):
        grp_init[g * 6 + 0] = m
        grp_init[g * 6 + 3] = flg
    uc.mem_write(spec.grp_ram, bytes(grp_init))
    # 喂入来自热靴 M0 实际产出的 25B 0xBA 帧！
    # A: raw=0xB0, pre=0xA0, fec=0xF8(-8 -> +1EV), cam_fec=0 -> eff = 0xB8
    # B: raw=0x98, pre=0x98(+8), fec=0x08(+8 -> -1EV), cam_fec=0 -> eff = 0x98+8-8 = 0x98
    # C: M 模式 (跳过 0xE2..0xE5)
    # D: OFF (跳过 0xE2..0xE5)
    # E: raw=0x70, pre=0xA0, fec=0x18(+24 -> -3EV), cam_fec=0 -> eff = 0x58 (1/8192!)
    feed_spi1_frame(uc, sample_ba_frame)
    want_rf_ba = [
        (0x50, 0xE0, 0x12),      # proto=1, Gr=1, cam_fec=0, HSS=0
        (0x50, 0xE1, 0x3D),      # Normal main
        (0x50, 0xB3, 0x00),      # HSS=0
        (0x0A, 0xE2, 0xA0), (0x0A, 0xE3, 0xB0), (0x0A, 0xE4, 0xF8), (0x0A, 0xE5, 0xB8),
        (0x0B, 0xE2, 0x98), (0x0B, 0xE3, 0x98), (0x0B, 0xE4, 0x08), (0x0B, 0xE5, 0x98),
        (0x0E, 0xE2, 0xA0), (0x0E, 0xE3, 0x70), (0x0E, 0xE4, 0x18), (0x0E, 0xE5, 0x58),
        (0x50, 0xB4, 0x02),
    ]
    tcm_a = struct.unpack_from("<H", uc.mem_read(MAIN_TCM_BUF_RAM, 2), 0)[0]
    tcm_b = struct.unpack_from("<H", uc.mem_read(MAIN_TCM_BUF_RAM + 2, 2), 0)[0]
    tcm_e = struct.unpack_from("<H", uc.mem_read(MAIN_TCM_BUF_RAM + 8, 2), 0)[0]
    ok_ba = (rec["send_prop"] == want_rf_ba and rec["spi_ack"] == [0xBA]
             and (tcm_a, tcm_b, tcm_e) == (0xB8, 0x98, 0x58))
    results.append((ok_ba,
                    "[主控 M4] SPI1 0xBA -> 2.4G 0xE0..0xE5 (Gr 混合 TTL+M+OFF): ack=%s frames=%d/%d TCM=(0x%02X,0x%02X,0x%02X)"
                    % (rec["spi_ack"], len(rec["send_prop"]), len(want_rf_ba), tcm_a, tcm_b, tcm_e)))

    # B3) 极端饱和防爆闪/防黑屏 + 现代机身 cam_fec=1 无双倍补偿 + HSS 完整快门指令
    _, tx_sat = run_hs_4bc0(
        mode_flag=1, cam_id=0x36, b4_state=0x1A, cam_fec=0, mode_sync=0x10,
        grp_modes=[0, 0, 6, 6, 0],
        raw_b0=[0x04, 0xF4, 0x00, 0x00, 0xA0],        # A下溢测试, B上溢测试, E基准测试
        pre_ref=[0xA0, 0xA0, 0xA0, 0xA0, 0x90],       # E: +0x10
        fec_canon=[0x18, 0xE8, 0x00, 0x00, 0x00],     # A:-3EV(+24)->-20=>0x00, B:+3EV(-24)->268=>0xFF
    )
    uc, rec = make_main_uc()
    uc.mem_write(CTTL_PROTO_RAM, b"\x01")
    uc.mem_write(spec.grp_ram, bytes(grp_init))
    uc.mem_write(spec.prearm_flag_ram, b"\x28")
    feed_spi1_frame(uc, bytes(tx_sat[:25]))
    eff_map = {g: v for (g, k, v) in rec["send_prop"] if k == 0xE5}
    hdr_val = [v for (g, k, v) in rec["send_prop"] if k == 0xE0]
    b4_val = [v for (g, k, v) in rec["send_prop"] if k == 0xE1]
    prearm_flag = uc.mem_read(spec.prearm_flag_ram, 1)[0]
    ok_sat = (eff_map == {0x0A: 0x00, 0x0B: 0xFF, 0x0E: 0xB0}
              and hdr_val == [0x11] and b4_val == [0x25]
              and rec["prearm"] == 0 and prearm_flag == 0
              and rec["send_prop"][-2:] == [(0x50, 0xC0, 1), (0x50, 0xB4, 2)])
    results.append((ok_sat,
                    "[主控 M4] 32-bit 饱和防爆闪/防黑屏 + HSS: A=0x%02X(应00) B=0x%02X(应FF) E=0x%02X(应B0) HSS_prearm=%d"
                    % (eff_map.get(0x0A, -1), eff_map.get(0x0B, -1), eff_map.get(0x0E, -1), rec["prearm"])))

    # B4) 现代机身 cam_fec_applied=1 不重复叠加 FEC
    _, tx_cf1 = run_hs_4bc0(
        mode_flag=1, cam_id=0x27, b4_state=0x0A, cam_fec=1, mode_sync=0x00,
        grp_modes=[0, 6, 6, 6, 6], raw_b0=[0xA0, 0, 0, 0, 0],
        pre_ref=[0xA0] * 5, fec_canon=[0xE8, 0, 0, 0, 0],
    )
    uc, rec = make_main_uc()
    uc.mem_write(CTTL_PROTO_RAM, b"\x01")
    uc.mem_write(spec.grp_ram, bytes(grp_init))
    feed_spi1_frame(uc, bytes(tx_cf1[:25]))
    eff_cf1 = {g: v for (g, k, v) in rec["send_prop"] if k == 0xE5}
    hdr_cf1 = [v for (g, k, v) in rec["send_prop"] if k == 0xE0]
    results.append((eff_cf1.get(0x0A) == 0xA0 and hdr_cf1 == [0x18],
                    "[主控 M4] 现代机身 cam_fec=1 防双重补偿: hdr=0x%02X effA=0x%02X(应A0，不叠0xE8)"
                    % (hdr_cf1[0] if hdr_cf1 else 0, eff_cf1.get(0x0A, -1))))

    # B5) Canon 模式 0xB1 预闪：顺序单组 (0x0B) + HSS bit7 置位 (0xD0 = 0x50|0x80) 零越界
    uc, rec = make_main_uc()
    uc.mem_write(CTTL_PROTO_RAM, b"\x01")
    uc.mem_write(spec.grp_ram, bytes(grp_init))
    # 顺序 Group B 预闪: [0xB1, 0x0B, (0xB2+0x0B)&0xFF]
    feed_spi1_frame(uc, bytes([0xB1, 0x0B, (0xB2 + 0x0B) & 0xFF]))
    pre_b = list(rec["send_prop"])
    rec["send_prop"].clear()
    # HSS ALL 预闪 (含 bit7=0x80 曾触发原版越界!): [0xB1, 0xD0, (0xB2+0xD0)&0xFF]
    feed_spi1_frame(uc, bytes([0xB1, 0xD0, (0xB2 + 0xD0) & 0xFF]))
    pre_hss = list(rec["send_prop"])
    ok_pre = (pre_b == [(0x50, 0xE0, 0x10), (0x50, 0xE1, 0x63), (0x50, 0xE5, 0x22), (0x0B, 0xB4, 0x03)]
              and pre_hss == [(0x50, 0xE0, 0x11), (0x50, 0xE1, 0x05), (0x50, 0xE5, 0x13), (0x50, 0xB4, 0x03)])
    results.append((ok_pre,
                    "[主控 M4] Canon 0xB1 顺序单组(B->0x63/mask0x22) + HSS bit7(0xD0->0x05/mask0x13) 零越界"))

    # B6) Godox 模式 (0)：0xB6 完全走原版 0xB9，零 0xE0..0xE5 泄漏
    uc, rec = make_main_uc()
    uc.mem_write(CTTL_PROTO_RAM, b"\x00")
    uc.mem_write(0x20000033, b"\x01")      # brand = Canon
    uc.mem_write(spec.grp_ram, bytes(grp_init))
    feed_spi1_frame(uc, bytes(tx_g[:9]))
    keys_g = [k for (_g, k, _v) in rec["send_prop"]]
    ok_g_back = (0xB9 in keys_g and not any(0xE0 <= k <= 0xE5 for k in keys_g))
    results.append((ok_g_back,
                    "[主控 M4] Godox 模式(0) 100%% 向下兼容原版: 仅发 0xB9 无 0xE0..0xE5 泄漏"))

    # B7) 精确线性 TCM 验证（1/1..1/8192, 0.1 EV & 0.3 EV + Godox 原版回归）
    uc, _ = make_main_uc()
    uc.mem_write(CTTL_PROTO_RAM, b"\x01")
    uc.mem_write(spec.min_power_ram, bytes([0x82]))   # 1/8192
    uc.mem_write(spec.step_mode_ram, b"\x00")         # 0.1 EV
    tcm_01_cases = [(0xD0, 0x00), (0xC0, 0x00), (0xB8, 0x0A), (0xB5, 0x0E),
                    (0xA0, 0x28), (0x88, 0x46), (0x80, 0x50), (0x78, 0x5A),
                    (0x70, 0x64), (0x58, 0x82), (0x20, 0x82)]
    tcm_01_ok = all(call_main(uc, MAIN_TCM_HOOK, r0=b0) == want for b0, want in tcm_01_cases)
    uc.mem_write(spec.step_mode_ram, b"\x01")         # 0.3 EV
    tcm_03_cases = [(0xC0, 0x00), (0xB8, 0x0A), (0xB5, 0x0D), (0xB3, 0x11),
                    (0xA0, 0x28), (0x80, 0x50), (0x70, 0x64), (0x58, 0x82)]
    tcm_03_ok = all(call_main(uc, MAIN_TCM_HOOK, r0=b0) == want for b0, want in tcm_03_cases)
    # 切回 Godox 模式 (0)：验证原版 TCM 仍走 0x80..0xC0 查表
    uc.mem_write(CTTL_PROTO_RAM, b"\x00")
    uc.mem_write(0x20000033, b"\x01")
    uc.mem_write(0x2000006B, b"\x01")
    uc.mem_write(spec.min_power_ram, bytes([0x50]))
    uc.mem_write(spec.step_mode_ram, b"\x00")
    godox_tcm_v = call_main(uc, MAIN_TCM_HOOK, r0=0xA0)
    results.append((tcm_01_ok and tcm_03_ok and godox_tcm_v <= 0x50,
                    "[主控 M4] Canon 线性 TCM (0.1EV=%s, 0.3EV=%s, 覆盖 1/1..1/8192) + Godox 原版 TCM=0x%02X"
                    % (tcm_01_ok, tcm_03_ok, godox_tcm_v)))

    # B8) Page 17 UI 构建 + 抗 lv_indev_data_t(0x20001148..0x2000115B) 覆写回归 + 触摸切换 + 异步 0xA0 标志
    uc, rec = make_main_uc()
    uc.mem_write(CTTL_PROTO_RAM, b"\xFF")  # 模拟首次刷机擦除态
    uc.mem_write(spec.ui_busy_ram, b"\x00" * 16)
    uc.mem_write(MAIN_A0_ASYNC_FLAG_RAM, b"\x00")
    call_main(uc, mlo["build_canon_ttl_page"], r0=0x2002F000)
    norm_v = uc.mem_read(CTTL_PROTO_RAM, 1)[0]
    btn_back, btn_g, btn_c, lbl_s = struct.unpack("<IIII", uc.mem_read(CTTL_STATE_RAM, 16))
    # 关键真机回归测试：模拟 lv_indev_read_timer 每 10ms 覆写 0x20001148..0x2000115B，验证 CTTL_STATE_RAM(0x2005FC00) 零受损！
    uc.mem_write(0x20001148, b"\x55" * 20)
    # 模拟点击「精准线性协议」卡片
    ev_ptr = 0x20035000
    uc.mem_write(ev_ptr, struct.pack("<IIBB", 0, btn_c, 4, 0))
    call_main(uc, mlo["cttl_page_cb"], r0=ev_ptr)
    v_canon = uc.mem_read(CTTL_PROTO_RAM, 1)[0]
    sv1, a0_1 = rec["save"], uc.mem_read(MAIN_A0_ASYNC_FLAG_RAM, 1)[0]
    txt_canon = rec["lv_txt"][-1][1] if rec["lv_txt"] else ""
    uc.mem_write(MAIN_A0_ASYNC_FLAG_RAM, b"\x00")
    # 模拟点击「标准原版协议」卡片
    uc.mem_write(ev_ptr, struct.pack("<IIBB", 0, btn_g, 4, 0))
    call_main(uc, mlo["cttl_page_cb"], r0=ev_ptr)
    v_godox = uc.mem_read(CTTL_PROTO_RAM, 1)[0]
    sv2, a0_2 = rec["save"], uc.mem_read(MAIN_A0_ASYNC_FLAG_RAM, 1)[0]
    txt_godox = rec["lv_txt"][-1][1] if rec["lv_txt"] else ""
    ok_ui = (norm_v == 0 and btn_back != 0 and btn_g != 0 and btn_c != 0 and lbl_s != 0
             and v_canon == 1 and sv1 == 1 and a0_1 == 1 and txt_canon == CTTL_STR_STAT_CANON
             and v_godox == 0 and sv2 == 2 and a0_2 == 1 and txt_godox == CTTL_STR_STAT_GODOX)
    results.append((ok_ui,
                    "[主控 M4] Page %d「TTL协议」AMOLED 切换(0x2005FC00 零冲突): 0xFF->0->Canon(save=%d,A0_flg=%d,%s)->Godox(save=%d,A0_flg=%d,%s)"
                    % (canon_ttl_page_id, sv1, a0_1, txt_canon, sv2, a0_2, txt_godox)))

    # B9) LVGL 真实字库函数调用校验：验证全部中/英文字形 0 缺字
    uc_f, _ = make_main_uc()
    dsc_buf = 0x20036000
    all_cn = CTTL_STR_TILE_CN + CTTL_STR_GODOX_CN + CTTL_STR_CANON_CN
    miss_cn = []
    for ch in sorted(set(all_cn)):
        uc_f.mem_write(dsc_buf, b"\x00" * 32)
        ok_g = call_main(uc_f, spec.lv_font_get_glyph_dsc_api,
                         r0=mlo["font_cttl_cn"], r1=dsc_buf, r2=ord(ch), r3=0)
        if not ok_g:
            miss_cn.append(ch)
    results.append((len(miss_cn) == 0,
                    "[主控 M4] font_cttl_cn 真实 LVGL 查字零豆腐块（%d 字全命中，缺字=%r）"
                    % (len(set(all_cn)), miss_cn)))

    return results
