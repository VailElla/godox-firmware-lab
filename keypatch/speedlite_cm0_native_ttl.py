# -*- coding: utf-8 -*-
"""Godox 单 MCU Cortex-M0 热靴闪光灯（V1×6 / V1Pro×5 / V860III×5，共 16 款）
机顶原版热靴 TTL 缺陷根治与 Master 原生 2.4G RF (0xE0..0xE5) 双兼容发射引擎。

核心设计（严格零碰撞、原位同长度、100% 可逆还原原版 SHA-256）：
1. 16 组接收与同步功率解码共用一段重复的显示传输尾部。先校验两份代码、GPIO 目标与向量复制，
   再复用第二份。主控换算复用 delay_us 副本，不改动保留的等待函数。
2. **全 6 品牌原版机顶热靴 TTL 缺陷根治**：
   - **Sony (`v1s/v1pros/v860iiis`, Proto `0x20`)**：根治 P0 负 FEC 下溢 `+3 EV` 爆闪（`bls pop -> bls movs r0,#0; pop`）
     与后帘同步 `(sync&0xF)!=0xA` / `sync==8` 误丢 FEC，同时严格保留 `cam_fec_flag==2` 防双重补偿；
   - **OM (`v1o/v1proo/v860iiio`, Proto `0x50`)**：根治 P0 负 FEC 下溢 `+3 EV` 爆闪 + 全部 3 处 8-bit `uxtb`
     （`+0x16`/`+0x0F`/HSS `+0x16`）亮场回绕黑片缺陷；
   - **Canon (`v1c/v1proc/v860iiic`, Proto `0x10`)**：绕过 `NORM_CAM_TBL` / `HSS_CAM_TBL` 机身 ID 偏置查表
     （同时根治既有 `canon_caves` 落在偏置表内导致 EOS R/5D4 等现代机身误读机器码的 P0 缺陷）与硬编码 `cam_id==9` `-0x10` 偏置，
     将 `oncam_preref_helper`、机顶 Normal/HSS FEC 及 Master `0xB9` 全部升级为 32-bit 有符号饱和运算（`sxtb` + `[0, 255]` 钳位）；
   - **Nikon (`v1n/v1pron/v860iiin`, Proto `0x30`)**：根治 Master Normal/HSS 与机顶本地 Normal/HSS 共 4 处 `ISO > 0x60`
     强归零缺陷与 HSS 32-bit 下溢 `uxth` 回绕爆闪；
   - **Fuji (`v1f/v1prof/v860iiif`, Proto `0x40`)**：根治 Gen1 暗部 `+0.67 EV` 断层阶跃跳变（`subs r2, #0x10 -> #0x0c`）
     与后帘误丢 FEC，同时保留 `cam_mode==2` 防双重补偿；
   - **Pentax (`v1p`, Proto `0x60`)**：根治 `(sync&0xF)!=0xA` / `mode==2` / `sync==8` 误丢 FEC 缺陷。
3. **Master 2.4G RF 双兼容发射（`0xB9` -> `0xE0` -> `0xE5`）**：
   - 先发修复后的原版 `(grp, 0xB9, b9_repaired)`，再发 `(0x50, 0xE0, proto_hi | is_hss)` 与 `(grp, 0xE5, eff_8u_ev)`；
   - **顺序关键**：未改机原版从灯接收 `0xB9` 并安静忽略 `0xE0`/`0xE5`；已改机 `0xE0..0xE5` 从灯随后被 `0xE5` 覆盖并切至
     统一 `brand_ram = 1` (8 u/EV)，彻底杜绝后发 `0xB9` 覆盖 8 u/EV 能量的跨端误曝；
   - 普通和高速同步使用同一 8 u/EV 标度。仅标准 B9 保留接收端卡口偏移。


导入约定：模块顶层仅依赖标准库与 `native_ttl_rx`；Unicorn 仅在 `verify_native_ttl()` 内部延迟导入。
"""
from __future__ import annotations

import hashlib
import struct

import native_ttl_rx as nttl_rx

BASE = 0x08003000
_NTTL_BASE_ADDR = 0x200000FA
_DELAY_US_PAT48 = nttl_rx.CM0_DELAY_US_ORIG48

NATIVE_TTL_OPTION = {
    "id": "native_ttl",
    "type": "bool",
    "default": True,
    "label": "机顶原版热靴 TTL 缺陷修复 + Master 原生 0xE0..0xE5 双兼容发射",
    "description": (
        "根治全 6 品牌机顶热靴原版 TTL 缺陷（Sony/OM 负 FEC +3 EV 爆闪与 OM 双重 uxtb 回绕、"
        "Canon 机身偏置表/cam_id==9 偏置与 pre_ref/FEC 32-bit 饱和防爆闪、Nikon ISO>0x60 归零与 HSS 回绕、"
        "Fuji Gen1 暗部 +0.67 EV 跳变、Pentax 同步模式误丢 FEC），"
        "并在主控 Master 模式发射修复后 0xB9 后追加原版级 0xE0(品牌头) + 0xE5(统一 8 u/EV 能量)，"
        "同时兼容未改机原版从灯与原生 0xE0..0xE5 从灯。关闭则恢复原版机顶与 Master 发射行为。"
        "本项是生成时总开关：机顶灯没有「TTL协议」热切换菜单，默认开启即常驻生效；"
        "需要回退请关闭本项重新生成。"
    ),
    "filename_tag": {False: "stockttl"},
}

_BRAND_CFG: dict[str, dict] = {
    "c": {"brand": "canon",  "proto_hi": 0x10, "stock_brand": 1},
    "s": {"brand": "sony",   "proto_hi": 0x20, "stock_brand": 3, "off_n": 23, "off_h": 5},
    "n": {"brand": "nikon",  "proto_hi": 0x30, "stock_brand": 2},
    "f": {"brand": "fuji",   "proto_hi": 0x40, "stock_brand": 5, "off_n": 10, "off_h": 0},
    "o": {"brand": "om",     "proto_hi": 0x50, "stock_brand": 4, "off_n": 7,  "off_h": 3},
    "p": {"brand": "pentax", "proto_hi": 0x60, "stock_brand": 6, "off_n": 17, "off_h": 6},
}


# ---------------------------------------------------------------------------
# Thumb-1 辅助编码/解码（纯标准库，零外部依赖）
# ---------------------------------------------------------------------------
def _off(va: int) -> int:
    return va - BASE


def _u16(v: int) -> bytes:
    return struct.pack("<H", v & 0xFFFF)


def _dec_bl(rom: bytes, addr: int) -> int | None:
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


def _dec_ldr_pc(rom: bytes, va: int) -> tuple[int, int] | None:
    o = _off(va)
    if o < 0 or o + 2 > len(rom):
        return None
    hw = struct.unpack_from("<H", rom, o)[0]
    if (hw & 0xF800) != 0x4800:
        return None
    lit = ((va + 4) & ~3) + ((hw & 0xFF) << 2)
    lo = _off(lit)
    if lo < 0 or lo + 4 > len(rom):
        return None
    return lit, struct.unpack_from("<I", rom, lo)[0]


def _check_cave_no_internal_refs(rom: bytes, cave_va: int, cave_sz: int) -> None:
    """严格校验拟复用代码洞内部零 BL 落点与零 PC-relative 字面量引用。"""
    n = len(rom)
    for o in range(0, n - 3, 2):
        va = BASE + o
        tgt = _dec_bl(rom, va)
        if tgt is not None and cave_va < tgt < cave_va + cave_sz:
            raise ValueError(f"代码洞 0x{cave_va:08X} 存在内部 BL 引用: 0x{va:08X} -> 0x{tgt:08X}")
        hw = struct.unpack_from("<H", rom, o)[0]
        if (hw & 0xF800) == 0x4800:
            lit = ((va + 4) & ~3) + ((hw & 0xFF) << 2)
            if cave_va <= lit < cave_va + cave_sz:
                raise ValueError(f"代码洞 0x{cave_va:08X} 存在内部字面量引用: 0x{va:08X} -> 0x{lit:08X}")


class _Asm:
    """紧凑 ARMv6-M (Thumb-1) 汇编器。"""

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
            self.buf += _u16(v)

    def pad4_zero(self) -> None:
        while self.pc % 4:
            self.buf += b"\x00"

    def u32(self, *vals: int) -> None:
        for v in vals:
            self.buf += struct.pack("<I", v & 0xFFFFFFFF)

    def b(self, target: str | int) -> None:
        self.fixups.append(("b", len(self.buf), 0, target))
        self.emit16(0xE000)

    def bcc(self, cond: int, target: str | int) -> None:
        self.fixups.append(("bcc", len(self.buf), cond, target))
        self.emit16(0xD000 | ((cond & 0xF) << 8))

    def bl(self, target: str | int) -> None:
        self.fixups.append(("bl", len(self.buf), 0, target))
        self.emit16(0xF000, 0xD000)

    def ldr_lit(self, rd: int, target: str | int) -> None:
        self.fixups.append(("ldr", len(self.buf), rd, target))
        self.emit16(0x4800 | ((rd & 7) << 8))

    def finish(self) -> bytes:
        for kind, pos, arg, target in self.fixups:
            addr = self.base + pos
            tgt = self.labels[target] if isinstance(target, str) else target
            if kind == "b":
                self.buf[pos : pos + 2] = nttl_rx.t16_b(addr, tgt)
            elif kind == "bcc":
                self.buf[pos : pos + 2] = nttl_rx.t16_bcond(addr, tgt, arg)
            elif kind == "bl":
                self.buf[pos : pos + 4] = nttl_rx.t16_bl(addr, tgt)
            elif kind == "ldr":
                self.buf[pos : pos + 2] = nttl_rx.t16_ldr_pc(arg, addr, tgt)
        return bytes(self.buf)


# ---------------------------------------------------------------------------
# 全 16 款机型机顶 TTL 缺陷与 Master 0xB9 站点自动发现（100% 字节级校验）
# ---------------------------------------------------------------------------
def discover_native_ttl_sites(orig_rom: bytes, spec: dict, dm: dict, ext: dict) -> dict:
    """从原始固件自动定位全品牌机顶 TTL 缺陷点、Master 0xB9 站点、send_prop 及安全代码洞。"""
    dev_id = str(spec["id"]).lower()
    suffix = dev_id[-1]
    if suffix not in _BRAND_CFG:
        raise ValueError(f"{dev_id}: 无法识别品牌后缀 {suffix!r}")
    bcfg = _BRAND_CFG[suffix]
    brand = bcfg["brand"]
    n = len(orig_rom)

    # 1) 48B delay_us 副本发现与内部零引用校验（严禁覆盖 spec["delay_us"]!）
    dly_hits: list[int] = []
    pos = orig_rom.find(_DELAY_US_PAT48)
    while pos != -1:
        dly_hits.append(BASE + pos)
        pos = orig_rom.find(_DELAY_US_PAT48, pos + 2)
    keep_dly = spec["delay_us"]
    if not dly_hits or dly_hits[-1] != keep_dly:
        raise ValueError(f"{dev_id}: spec['delay_us']=0x{keep_dly:08X} 不在 dly_hits 末尾 ({[hex(x) for x in dly_hits]})")
    need_caves = 4 if brand in ("canon", "nikon") else 3
    if len(dly_hits) < need_caves + 1:
        raise ValueError(f"{dev_id}: 可复用 48B delay_us 数量不足 ({len(dly_hits)} < {need_caves + 1})")
    used_caves = dly_hits[:need_caves]
    if used_caves[1] != used_caves[0] + 48 or (used_caves[0] & 3) != 0:
        raise ValueError(f"{dev_id}: dly_hits[0..1] 非 4B 对齐 96B 连续块 ({[hex(x) for x in used_caves]})")
    for cv in used_caves:
        assert cv != keep_dly
        _check_cave_no_internal_refs(orig_rom, cv, 48)
    cave_callers = [
        (BASE + o, tgt)
        for o in range(0, n - 3, 2)
        if (tgt := _dec_bl(orig_rom, BASE + o)) in used_caves
    ]

    # 2) 定位 send_prop(r0=grp_arg, r1=key, r2=val) 与其底层 rf_tx_4b
    sp_va = None
    p = orig_rom.find(b"\x10\xb5\xa9\x24")
    while p != -1:
        if orig_rom[p + 6 : p + 12] == bytes.fromhex("50281c7000d0") and orig_rom[p + 12 : p + 14] in (b"\x0a\x30", b"\x09\x30"):
            sp_va = BASE + p
            break
        p = orig_rom.find(b"\x10\xb5\xa9\x24", p + 2)
    if sp_va is None:
        raise ValueError(f"{dev_id}: 未找到 send_prop")
    rf_tx_4b = _dec_bl(orig_rom, sp_va + 0x14)
    tx_buf_info = _dec_ldr_pc(orig_rom, sp_va + 4)
    if rf_tx_4b is None or tx_buf_info is None:
        raise ValueError(f"{dev_id}: send_prop 内部解析失败 @0x{sp_va:08X}")
    tx_buf_ram = tx_buf_info[1]

    # 3) 定位 Master 0xB9 双站点（[0]=Normal, [1]=HSS）
    b9_sites: list[dict] = []
    p = orig_rom.find(b"\xb9\x21")
    while p != -1:
        mv = BASE + p
        if brand == "canon":
            if orig_rom[p + 2 : p + 4] == b"\x20\x46" and _dec_bl(orig_rom, mv + 4) == sp_va:
                b9_sites.append({"mov_va": mv, "bl_va": mv + 4})
        else:
            if (
                orig_rom[p - 6 : p] == bytes.fromhex("c2b2601cc0b2")
                and orig_rom[p + 2 : p + 4] == b"\x05\xe0"
                and _dec_bl(orig_rom, mv + 16) == sp_va
            ):
                b9_sites.append({"mov_va": mv, "bl_va": mv + 16})
        p = orig_rom.find(b"\xb9\x21", p + 2)
    if len(b9_sites) != 2:
        raise ValueError(f"{dev_id}: Master 0xB9 站点数异常 ({len(b9_sites)} != 2)")

    info: dict = {
        "brand": brand,
        "proto_hi": bcfg["proto_hi"],
        "stock_brand": bcfg["stock_brand"],
        "off_n": bcfg.get("off_n", 0),
        "off_h": bcfg.get("off_h", 0),
        "keep_dly": keep_dly,
        "used_caves": used_caves,
        "cave_callers": cave_callers,
        "send_prop": sp_va,
        "rf_tx_4b": rf_tx_4b,
        "tx_buf_ram": tx_buf_ram,
        "b9_sites": b9_sites,
    }

    # 4) 按品牌自动发现机顶/主控原版 TTL 缺陷点并严格校验原版字节
    if brand != "canon":
        nh = _dec_bl(orig_rom, b9_sites[0]["mov_va"] - 10)
        hh = _dec_bl(orig_rom, b9_sites[1]["mov_va"] - 10)
        if nh is None or hh is None:
            raise ValueError(f"{dev_id}: TTL Normal/HSS helper 定位失败")
        info["norm_helper"] = nh
        info["hss_helper"] = hh

    if brand == "sony":
        nh, hh = info["norm_helper"], info["hss_helper"]
        o_b3 = orig_rom.find(bytes.fromhex("1e29c6d91e39c8b210bd"), _off(nh), _off(hh))
        if o_b3 == -1:
            raise ValueError(f"{dev_id}: 未找到 Sony +3 EV 缺陷点")
        b3_va = BASE + o_b3
        # 校验原 bls (0xC6) 指向 pop {r4,pc}，修正为 0xC5 指向紧前 movs r0,#0; pop {r4,pc}
        bls_va = b3_va + 2
        orig_tgt = bls_va + 4 + ((0xC6 - 256) << 1)
        new_tgt = bls_va + 4 + ((0xC5 - 256) << 1)
        if orig_rom[_off(new_tgt) : _off(new_tgt) + 4] != bytes.fromhex("002010bd") or orig_tgt != new_tgt + 2:
            raise ValueError(f"{dev_id}: Sony +3 EV 跳转落点异常 @0x{new_tgt:08X}")
        o_sfd = orig_rom.find(bytes.fromhex("0a2a00d00024"), _off(nh), _off(hh))
        o_rfd = orig_rom.find(bytes.fromhex("082a04d040181e28"), _off(nh), _off(hh))
        if o_sfd == -1 or o_rfd == -1:
            raise ValueError(f"{dev_id}: 未找到 Sony 后帘丢 FEC 站点")
        sync_ram_lit = _dec_ldr_pc(orig_rom, nh + 4)
        cam_fec_lit = _dec_ldr_pc(orig_rom, BASE + o_rfd - 8)
        assert sync_ram_lit is not None and cam_fec_lit is not None
        info.update({
            "bug_3ev_bls": bls_va,
            "sync_fec_drop": BASE + o_sfd + 4,
            "rear_fec_drop": BASE + o_rfd + 2,
            "sync_ram": sync_ram_lit[1],
            "cam_fec_ram": cam_fec_lit[1],
        })

    elif brand == "om":
        nh, hh = info["norm_helper"], info["hss_helper"]
        o_b3 = orig_rom.find(bytes.fromhex("1e29c2d91e39c8b2bfe7"), _off(nh), _off(hh))
        if o_b3 == -1:
            raise ValueError(f"{dev_id}: 未找到 OM +3 EV 缺陷点")
        bls_va = BASE + o_b3 + 2
        new_tgt = bls_va + 4 + ((0xC5 - 256) << 1)
        if orig_rom[_off(new_tgt) : _off(new_tgt) + 4] != bytes.fromhex("0020fae7"):
            raise ValueError(f"{dev_id}: OM +3 EV 跳转落点异常 @0x{new_tgt:08X}")
        # 校验全部 3 处 uxtb 回绕点
        uxtb_sites = [
            (nh + 0x22, b"\xd2\xb2", b"\x00\xbf", "OM Normal(+0x16) uxtb r2,r2 -> nop"),
            (nh + 0x32, b"\xc2\xb2", b"\x02\x46", "OM Normal(+0x16+hp) uxtb r2,r0 -> mov r2,r0"),
            (nh + 0x42, b"\xc0\xb2", b"\x00\xbf", "OM Normal(+0x16) uxtb r0,r0 -> nop"),
            (nh + 0x74, b"\xd0\xb2", b"\x10\x46", "OM Normal(+0x0F) uxtb r0,r2 -> mov r0,r2"),
            (nh + 0x84, b"\xc0\xb2", b"\x00\xbf", "OM Normal(+0x0F) uxtb r0,r0 -> nop"),
            (hh + 0x02, b"\xc2\xb2", b"\x02\x46", "OM HSS(+0x16) uxtb r2,r0 -> mov r2,r0"),
            (hh + 0x18, b"\xc2\xb2", b"\x02\x46", "OM HSS(+0x16+hp) uxtb r2,r0 -> mov r2,r0"),
            (hh + 0x2A, b"\xc0\xb2", b"\x00\xbf", "OM HSS(+0x16) uxtb r0,r0 -> nop"),
        ]
        for va, exp_b, _nb, desc in uxtb_sites:
            if orig_rom[_off(va) : _off(va) + len(exp_b)] != exp_b:
                raise ValueError(f"{dev_id}: {desc} 原字节不符 @0x{va:08X}")
        # 提取 RAM 地址（用于 Unicorn 测试）
        mode_lit = _dec_ldr_pc(orig_rom, nh + 2)
        hp_lit = _dec_ldr_pc(orig_rom, hh + 6)
        assert mode_lit is not None and hp_lit is not None
        info.update({
            "bug_3ev_bls": bls_va,
            "om_uxtb_sites": uxtb_sites,
            "om_mode_ram": mode_lit[1],
            "om_hp_ram": hp_lit[1],
        })

    elif brand == "fuji":
        nh, hh = info["norm_helper"], info["hss_helper"]
        o_dj = orig_rom.find(bytes.fromhex("0246103a914235da401a0c38"), _off(nh), _off(hh))
        o_sfd = orig_rom.find(bytes.fromhex("0a2a00d00024"), _off(nh), _off(hh))
        o_rfd = orig_rom.find(bytes.fromhex("082a04d040181e28"), _off(nh), _off(hh))
        if o_dj == -1 or o_sfd == -1 or o_rfd == -1:
            raise ValueError(f"{dev_id}: Fuji TTL 缺陷站点定位失败")
        gen_lit = _dec_ldr_pc(orig_rom, nh + 0x1C)
        tbl_lit = _dec_ldr_pc(orig_rom, nh + 0x20)
        sync_lit = _dec_ldr_pc(orig_rom, nh + 0x4C)
        mode_lit = _dec_ldr_pc(orig_rom, BASE + o_rfd - 8)
        wide_lit = _dec_ldr_pc(orig_rom, nh + 4)
        zoom_lit = _dec_ldr_pc(orig_rom, nh + 0x0C)
        assert all(x is not None for x in (gen_lit, tbl_lit, sync_lit, mode_lit, wide_lit, zoom_lit))
        info.update({
            "dark_jump_va": BASE + o_dj + 2,
            "sync_fec_drop": BASE + o_sfd + 4,
            "rear_fec_drop": BASE + o_rfd + 2,
            "fuji_gen_ram": gen_lit[1],
            "fuji_tbl_va": tbl_lit[1],
            "fuji_sync_ram": sync_lit[1],
            "fuji_mode_ram": mode_lit[1],
            "fuji_wide_ram": wide_lit[1],
            "fuji_zoom_ram": zoom_lit[1],
        })

    elif brand == "pentax":
        nh, hh = info["norm_helper"], info["hss_helper"]
        o_sfd = orig_rom.find(bytes.fromhex("0a2a00d00021"), _off(nh), _off(hh))
        o_m2 = orig_rom.find(bytes.fromhex("022b06d0082a04d040181e28"), _off(nh), _off(hh))
        if o_sfd == -1 or o_m2 == -1:
            raise ValueError(f"{dev_id}: Pentax FEC 丢弃站点定位失败")
        sync_lit = _dec_ldr_pc(orig_rom, nh + 6)
        mode_lit = _dec_ldr_pc(orig_rom, BASE + o_m2 - 4)
        assert sync_lit is not None and mode_lit is not None
        info.update({
            "sync_fec_drop": BASE + o_sfd + 4,
            "mode2_fec_drop": BASE + o_m2 + 2,
            "rear_fec_drop": BASE + o_m2 + 6,
            "pentax_sync_ram": sync_lit[1],
            "pentax_mode_ram": mode_lit[1],
        })

    elif brand == "nikon":
        nh, hh = info["norm_helper"], info["hss_helper"]
        o_ni = orig_rom.find(bytes.fromhex("602910d86022511a4906090e0818"), _off(nh), _off(hh))
        o_hi = orig_rom.find(bytes.fromhex("ff218031602a0ad860239a1a5206120e1018"), _off(hh), _off(hh) + 0x50)
        o_on1 = orig_rom.find(bytes.fromhex("602916d86022511a4906090e0818"))
        o_on2 = orig_rom.find(bytes.fromhex("602e13d86027be1b7606360e3018"))
        if -1 in (o_ni, o_hi, o_on1, o_on2) or orig_rom[o_hi + 40 : o_hi + 44] != bytes.fromhex("c0b27047"):
            raise ValueError(f"{dev_id}: Nikon ISO>0x60 / HSS 回绕站点定位失败")
        cam_fec_lit = _dec_ldr_pc(orig_rom, nh)
        iso_lit = _dec_ldr_pc(orig_rom, nh + 0x18)
        assert cam_fec_lit is not None and iso_lit is not None
        info.update({
            "norm_iso_va": BASE + o_ni,
            "hss_iso_va": BASE + o_hi,
            "oncam_iso_1": BASE + o_on1,
            "oncam_iso_2": BASE + o_on2,
            "nikon_cam_fec_ram": cam_fec_lit[1],
            "nikon_iso_ram": iso_lit[1],
        })

    elif brand == "canon":
        o_norm = orig_rom.find(bytes.fromhex("c0b2002a02d00ee00021ece7032c"))
        if o_norm == -1:
            raise ValueError(f"{dev_id}: 未找到 Canon 机顶 Normal CAM_TBL 查表点")
        norm_tbl_va = BASE + o_norm - 4
        norm_cmp18_va = BASE + o_norm + 26
        norm_fec_va = BASE + o_norm + 34
        if (
            orig_rom[_off(norm_cmp18_va) : _off(norm_cmp18_va) + 4] != bytes.fromhex("182803d9")
            or orig_rom[_off(norm_fec_va) : _off(norm_fec_va) + 4] != bytes.fromhex("401ac0b2")
        ):
            raise ValueError(f"{dev_id}: Canon 机顶 Normal FEC 原字节校验失败")

        o_hss = orig_rom.find(bytes.fromhex("12e00022ece7032b"))
        if o_hss != -1:
            hss_reg = "r1_r2"
            hss_tbl_va = BASE + o_hss - 10
            hss_cmp18_va = BASE + o_hss + 28
            hss_fec_va = BASE + o_hss + 36
            if orig_rom[_off(hss_fec_va) : _off(hss_fec_va) + 4] != bytes.fromhex("891ac9b2"):
                raise ValueError(f"{dev_id}: Canon v1c 机顶 HSS FEC 原字节不符")
        else:
            o_hss = orig_rom.find(bytes.fromhex("12e00023ece7032d"))
            if o_hss == -1:
                raise ValueError(f"{dev_id}: 未找到 Canon 机顶 HSS CAM_TBL 查表点")
            hss_reg = "r0_r3"
            hss_tbl_va = BASE + o_hss - 10
            hss_cmp18_va = BASE + o_hss + 28
            hss_fec_va = BASE + o_hss + 36
            if orig_rom[_off(hss_fec_va) : _off(hss_fec_va) + 4] != bytes.fromhex("c01ac0b2"):
                raise ValueError(f"{dev_id}: Canon Pro/V860III 机顶 HSS FEC 原字节不符")
        if orig_rom[_off(hss_cmp18_va) : _off(hss_cmp18_va) + 4] not in (
            bytes.fromhex("182903d9"), bytes.fromhex("182803d9")
        ):
            raise ValueError(f"{dev_id}: Canon 机顶 HSS cmp #0x18 原字节不符")

        o_pr = orig_rom.find(bytes.fromhex("a02902d9401aa03004e0a02903d2a022511a0818c0b27047"))
        o_c9 = orig_rom.find(bytes.fromhex("092b09d1059b032b06d1089b0e2b03d0102901d91039c177"))
        if o_pr == -1 or o_c9 == -1:
            raise ValueError(f"{dev_id}: 未找到 Canon preref_helper 或 cam_id==9 检查点")

        mv0 = b9_sites[0]["mov_va"]
        mv1 = b9_sites[1]["mov_va"]
        if (
            orig_rom[_off(mv0 - 12) : _off(mv0 - 8)] != bytes.fromhex("395d411a")
            or orig_rom[_off(mv0 - 6) : _off(mv0 + 4)] != bytes.fromhex("0078081ac2b2b9212046")
            or orig_rom[_off(mv1 - 6) : _off(mv1 + 4)] != bytes.fromhex("395d401ac2b2b9212046")
        ):
            raise ValueError(f"{dev_id}: Canon Master 0xB9 上下文原字节校验失败")
        cam_fec_lit = _dec_ldr_pc(orig_rom, mv0 - 8)
        if cam_fec_lit is None:
            raise ValueError(f"{dev_id}: Canon Master cam_fec 字面量解析失败")
        norm_cam_lit = _dec_ldr_pc(orig_rom, norm_tbl_va - 4)
        hss_cam_lit = _dec_ldr_pc(orig_rom, hss_tbl_va - 4)
        norm_cid_lit = _dec_ldr_pc(orig_rom, norm_tbl_va - 8)
        hss_cid_lit = _dec_ldr_pc(orig_rom, hss_tbl_va - 8)
        norm_fec_lit = _dec_ldr_pc(orig_rom, norm_fec_va - 4)
        hss_fec_lit = _dec_ldr_pc(orig_rom, hss_fec_va - 4)
        assert all(x is not None for x in (norm_cam_lit, hss_cam_lit, norm_cid_lit, hss_cid_lit, norm_fec_lit, hss_fec_lit))
        info.update({
            "canon_norm_tbl_va": norm_tbl_va,
            "canon_norm_cmp18_va": norm_cmp18_va,
            "canon_norm_fec_va": norm_fec_va,
            "canon_hss_reg": hss_reg,
            "canon_hss_tbl_va": hss_tbl_va,
            "canon_hss_cmp18_va": hss_cmp18_va,
            "canon_hss_fec_va": hss_fec_va,
            "canon_preref_va": BASE + o_pr,
            "canon_cam9_va": BASE + o_c9,
            "canon_cam_fec_lit": cam_fec_lit[0],
            "canon_cam_fec_ram": cam_fec_lit[1],
            "canon_cam_id_ram": norm_cid_lit[1],
            "canon_oncam_fec_ram": norm_fec_lit[1],
            "canon_norm_tbl_rom": norm_cam_lit[1],
            "canon_hss_tbl_rom": hss_cam_lit[1],
        })

    return info


# ---------------------------------------------------------------------------
# Thumb-1 机器码生成与补丁构造
# ---------------------------------------------------------------------------
# Both display write routines on these boards have identical unrolled
# eight-bit transfers, ending in a call to the same GPIO routine and POP.
# Branch before the first data bit so the edges themselves do not change.
_TRANSFER = bytes.fromhex("28068021002801daa1")
_TRANSFER_HASH = "dd0c6ef035b5febe2a288fdf5c881caae1f84faaee362dd2712e89f8da717ed4"
# Reserved exception 13 is copied as zero to this SRAM word at every boot.
# Use bytes 0 and 1 for the lifetime of a directed E5. No active vector,
# application setting, flash record or telemetry byte is repurposed.
_PROFILE_CACHE = 0x20000034
_SCALE = bytes.fromhex("0a2170384843c117490f08184005")


def _profile_space(rom: bytes) -> tuple[int, int]:
    first = rom.index(_TRANSFER)
    second = rom.index(_TRANSFER, first + 2)
    if (second - first != 202 or second & 1
            or rom[first:first + 162] != rom[second:second + 162]
            or hashlib.sha256(rom[first:first + 162]).hexdigest() != _TRANSFER_HASH
            or rom[first + 166:first + 168] != rom[second + 166:second + 168]
            or rom[second + 166:second + 168] != b"\x70\xbd"):
        raise ValueError("unexpected display transfer layout")
    keep, clone = BASE + first, BASE + second
    tail = _dec_bl(rom, keep + 162)
    if tail is None or _dec_bl(rom, clone + 162) != tail:
        raise ValueError("different display GPIO calls")
    _check_cave_no_internal_refs(rom, clone, 168)
    main = struct.unpack_from("<I", rom, 0xCC)[0] & ~1
    boot = _off(main)
    src = _dec_ldr_pc(rom, main + 2)
    dst = _dec_ldr_pc(rom, main + 4)
    if (rom[0x34:0x38] != bytes(4) or src is None or src[1] != BASE
            or dst is None or dst[1] != 0x20000000
            or rom[boot + 6:boot + 22] != bytes.fromhex("002081008c1824685c50401c3028f8d3")
            or struct.pack("<I", _PROFILE_CACHE) in rom):
        raise ValueError("unexpected vector copy or occupied reserved word")
    return keep, clone


def _rx_program(base, profile):
    from trigger_native_ttl import _T1Asm

    a = _T1Asm(base)
    a.ldr_lit(4, _NTTL_BASE_ADDR)
    a.cmp_imm(0, nttl_rx.GRP_ALL)
    a.bcc("beq", "group")
    a.ldrb_imm(3, 4, 3)
    a.adds_imm8(3, 10)
    a.lsls(3, 3, 28)
    a.lsrs(3, 3, 28)
    a.cmp_reg(0, 3)
    a.bcc("bne", "exit")
    a.label("group")
    a.cmp_imm(1, nttl_rx.KEY_STOCK_TTL)
    a.bcc("beq", "release")
    a.cmp_imm(1, nttl_rx.KEY_STOCK_BRAND)
    a.bcc("beq", "config")
    a.mov(3, 1)
    a.subs_imm8(3, nttl_rx.KEY_MIN)
    a.cmp_imm(3, 5)
    a.bcc("bhi", "pass")
    a.bcc("beq", "eff")
    a.cmp_imm(3, 1)
    a.bcc("bhi", "exit")
    a.emit16(0x54E2)  # strb r2, [r4, r3] (header or sync wire)
    a.label("exit")
    a.movs(3, 1)
    a.bx_lr()

    a.label("eff")
    a.cmp_imm(0, nttl_rx.GRP_ALL)
    a.bcc("bne", "power")
    a.strb_imm(2, 4, 4)
    a.b("exit")
    a.label("power")
    a.strb_imm(2, 4, 5)
    a.ldr_lit(4, _PROFILE_CACHE)
    a.ldrb_imm(3, 4)
    a.cmp_imm(3, 0)
    a.bcc("bne", "borrowed")
    a.ldr_lit(3, profile)
    a.ldrb_imm(3, 3)
    a.strb_imm(3, 4, 1)
    a.label("borrowed")
    a.movs(3, 1)
    a.strb_imm(3, 4)
    a.ldr_lit(4, profile)
    a.strb_imm(3, 4)
    a.movs(1, nttl_rx.KEY_STOCK_TTL)
    a.b("pass")

    a.label("config")
    a.ldr_lit(4, _PROFILE_CACHE)
    a.strb_imm(2, 4, 1)
    a.cmp_imm(2, 1)  # X3 sends C0=1 immediately before the HSS shutter
    a.bcc("beq", "pass")
    a.b("clear")
    a.label("release")
    a.ldr_lit(4, _PROFILE_CACHE)
    a.ldrb_imm(3, 4)
    a.cmp_imm(3, 0)
    a.bcc("beq", "pass")
    a.ldrb_imm(3, 4, 1)
    a.ldr_lit(4, profile)
    a.strb_imm(3, 4)
    a.ldr_lit(4, _PROFILE_CACHE)
    a.label("clear")
    a.movs(3, 0)
    a.strb_imm(3, 4)
    a.label("pass")
    a.movs(3, 0)
    a.bx_lr()

    # The native B9 routines save LR and reload r1 before the table.
    # E5 has no HSS +27 or Pro normal -2 correction. Both modes join
    # the native saturation, and round the 8-to-10 conversion like TCM.
    for name, delta in (("hss", 27), ("normal", -2)):
        a.label(name)
        a.ldr_lit(1, _PROFILE_CACHE)
        a.ldrb_imm(1, 1)
        a.cmp_imm(1, 0)
        a.bcc("bne", "return")
        if delta > 0:
            a.adds_imm8(0, delta)
        else:
            a.subs_imm8(0, -delta)
        a.bx_lr()
    a.label("round")
    a.ldr_lit(1, _PROFILE_CACHE)
    a.ldrb_imm(1, 1)
    a.lsls(1, 1, 1)
    a.adds_reg(0, 0, 1)
    a.label("return")
    a.bx_lr()
    return a.finish()


def receiver_patches(rom, ext):
    keep, clone = _profile_space(rom)
    body, labels = _rx_program(clone + 2, ext["nttl_brand_ram"])
    if len(body) + 2 > 168:
        raise ValueError(f"receiver too large: {len(body)}")
    patch = nttl_rx.t16_b(clone, keep) + body
    yield clone, rom[_off(clone):_off(clone) + len(patch)], patch, "Shared transfer tail and Direct EV receiver"
    hook = ext["rx_a9"] + 2
    yield hook, rom[_off(hook):_off(hook) + 12], nttl_rx.t16_bl(hook, clone + 2) + b"\x00\xbf" * 3 + b"\x00\x2b", "A9 group filter"

    if rom.count(_SCALE) != 2:
        raise ValueError("unexpected number of 8-unit selectors")
    start = rom.index(_SCALE)
    normal = rom.index(_SCALE, start + 2)
    if rom[start - 18:start - 14] != bytes.fromhex("1b30c0b2"):
        raise ValueError("unexpected HSS correction")
    for index, label in ((start, "hss"), (normal, "normal")):
        pro = rom[index - 18:index - 14] == bytes.fromhex("801ec0b2")
        if label == "hss" or pro:
            site = BASE + index - 18
            yield site, rom[index - 18:index - 14], nttl_rx.t16_bl(site, labels[label]), "Apply native offsets only to B9"
        site = BASE + index + 6
        yield site, _SCALE[6:12], nttl_rx.t16_bl(site, labels["round"]) + b"\x00\xbf", "Round direct group power"


def _build_caves_and_master_tx(info: dict, ext: dict) -> tuple[list[tuple[int, bytes, str]], dict[str, int]]:
    """构建各品牌代码洞机器码块 [(cave_va, blob, desc), ...] 与符号表 labels。"""
    brand = info["brand"]
    proto_hi = info["proto_hi"]
    send_prop = info["send_prop"]
    c0, _c1, c2 = info["used_caves"][0], info["used_caves"][1], info["used_caves"][2]
    blocks: list[tuple[int, bytes, str]] = []
    labels: dict[str, int] = {}

    if brand in ("sony", "fuji", "om", "pentax"):
        e5_mul_va = c2 + 0x22
        a01 = _Asm(c0)
        a01.label("calc_eff_part1")
        # Both modes use an 8-unit wire scale. The +27 correction belongs
        # only to a native B9 receiver. Keep the low tail for other lights.
        a01.emit16(0x2358, 0x0872, 0x1AAA, 0x321E)  # r2 = B9 - offset + 30
        a01.emit16(0x2A82)
        a01.bcc(9, "eff_mul")
        a01.emit16(0x2282)
        a01.label("eff_mul")
        # round(4*n/5) exactly on 0..130
        a01.emit16(0x20CD, 0x4342, 0x3273)
        a01.b(e5_mul_va)
        b01 = a01.finish()
        assert len(b01) <= 48

        a2 = _Asm(c2)
        a2.label("master_nttl_tx")                   # +00 (34 B)
        a2.emit16(0xB570)                            # push {r4, r5, r6, lr}
        a2.emit16(0xB2C5)                            # uxtb r5, r0 (b9_val)
        a2.emit16(0x460E)                            # mov  r6, r1 ((off<<1) | is_hss)
        a2.emit16(0x1C64)                            # adds r4, r4, #1 (grp_arg 1..3)
        a2.emit16(0x4620, 0x21B9, 0x462A)            # mov r0,r4; movs r1,#0xB9; mov r2,r5
        a2.bl(send_prop)                             # emit (grp, 0xB9, b9_val) FIRST
        a2.emit16(0x2201, 0x4032, 0x3200 | proto_hi) # r2 = (r6 & 1) + proto_hi
        a2.emit16(0x2100 | nttl_rx.KEY_HDR, 0x2000 | nttl_rx.GRP_ALL)  # r1=0xE0, r0=0x50
        a2.bl(send_prop)                             # emit (0x50, 0xE0, proto_hi|is_hss) SECOND
        a2.b(a01.labels["calc_eff_part1"])           # +20 b calc_eff_part1
        a2.label("e5_mul_tail")
        assert a2.pc == e5_mul_va, (hex(a2.pc), hex(e5_mul_va))
        a2.emit16(0x0A12, 0x18D2)                    # lsrs r2,r2,#8; adds r2,r2,r3 (eff 8u/EV)
        a2.emit16(0x4620, 0x2100 | nttl_rx.KEY_EFF)  # mov r0,r4; movs r1,#0xE5
        a2.bl(send_prop)                             # emit (grp, 0xE5, eff) THIRD
        a2.emit16(0xBD70)                            # pop {r4, r5, r6, pc}
        b2 = a2.finish()
        assert len(b2) == 48, (brand, len(b2))

        blocks.append((c0, b01, f"Direct EV 10->8 u/EV @0x{c0:08X} ({len(b01)}/48 B)"))
        blocks.append((c2, b2, f"Master {brand.upper()} 双兼容 0xB9/0xE0(0x{proto_hi:02X})/0xE5 发射核 @0x{c2:08X} (48/48 B)"))
        labels.update(a01.labels)
        labels.update(a2.labels)

    elif brand == "nikon":
        c3 = info["used_caves"][3]
        # dly_hits[3] (48 B): nikon_calc_eff_helper (42 B)
        a3 = _Asm(c3)
        a3.label("nikon_calc_eff")
        a3.emit16(0x462A, 0x2358, 0x2E00)            # mov r2,r5; movs r3,#0x58; cmp r6,#0
        a3.bcc(0, "nk_norm")                         # beq nk_norm
        a3.emit16(0x3280, 0xB2D2, 0x3A20)            # biased HSS - 68 + 36
        a3.b("nk_clamp")
        a3.label("nk_norm")
        a3.emit16(0x3A16)                            # normal - 58 + 36
        a3.label("nk_clamp")
        a3.emit16(0x2A00)                            # cmp r2, #0
        a3.bcc(10, "nk_ge0")                         # bge nk_ge0
        a3.emit16(0x2200)                            # movs r2, #0
        a3.label("nk_ge0")
        a3.emit16(0x2A9C)
        a3.bcc(9, "nk_mul")
        a3.emit16(0x229C)
        a3.label("nk_mul")
        # round(2*n/3) exactly on 0..156
        a3.emit16(0x20AB, 0x4342, 0x3266, 0x0A12, 0x18D2, 0x4770)
        b3 = a3.finish()
        assert len(b3) == 42, len(b3)

        # dly_hits[2] (48 B): master_nttl_tx (44 B)
        a2 = _Asm(c2)
        a2.label("master_nttl_tx")
        a2.emit16(0xB570, 0xB2C5, 0x460E, 0x1C64)    # push {r4..r6,lr}; uxtb r5,r0; mov r6,r1; adds r4,#1
        a2.emit16(0x4620, 0x21B9, 0x462A)
        a2.bl(send_prop)                             # emit (grp, 0xB9, b9_val) FIRST
        a2.emit16(0x2200 | proto_hi, 0x4332)         # movs r2,#0x30; orrs r2,r6
        a2.emit16(0x2100 | nttl_rx.KEY_HDR, 0x2000 | nttl_rx.GRP_ALL)
        a2.bl(send_prop)                             # emit (0x50, 0xE0, 0x30|is_hss) SECOND
        a2.bl(a3.labels["nikon_calc_eff"])           # r2 = eff (8u/EV)
        a2.emit16(0x4620, 0x2100 | nttl_rx.KEY_EFF)
        a2.bl(send_prop)                             # emit (grp, 0xE5, eff) THIRD
        a2.emit16(0xBD70)
        b2 = a2.finish()
        assert len(b2) == 44, len(b2)

        blocks.append((c2, b2, f"Master NIKON 双兼容 0xB9/0xE0(0x30)/0xE5 发射核 @0x{c2:08X} ({len(b2)}/48 B)"))
        blocks.append((c3, b3, f"Master NIKON 12->8u/EV 换算核 @0x{c3:08X} ({len(b3)}/48 B)"))
        labels.update(a2.labels)
        labels.update(a3.labels)

    elif brand == "canon":
        c3 = info["used_caves"][3]
        # Shared signed FEC helper for both sync modes.
        a01 = _Asm(c0)
        a01.label("canon_sub_sx8_r0_r1")             # r0 = clamp(r0 - sx8(r1), 0, 255)
        a01.emit16(0x2200)                           # movs r2, #0 (falls into canon_sub2_clamp)
        a01.label("canon_sub2_clamp")
        a01.emit16(0xB249, 0x1A40)                   # sxtb r1, r1; subs r0, r0, r1
        a01.emit16(0xB252, 0x1A80)                   # sxtb r2, r2; subs r0, r0, r2
        a01.bcc(10, "cn_ge0")                        # bge  cn_ge0
        a01.emit16(0x2000, 0x4770)                   # movs r0, #0; bx lr
        a01.label("cn_ge0")
        a01.emit16(0x28FF)                           # cmp  r0, #0xFF
        a01.bcc(9, "cn_ok")                          # bls  cn_ok
        a01.emit16(0x20FF)                           # movs r0, #0xFF
        a01.label("cn_ok")
        a01.emit16(0x4770)                           # bx   lr
        b01 = a01.finish()
        assert len(b01) <= 48

        # dly_hits[2] (48 B): canon_master_nttl_tx (44 B)
        a2 = _Asm(c2)
        a2.label("canon_master_nttl_tx")
        a2.emit16(0xB560, 0x461E)                    # push {r5, r6, lr}; mov r6, r3 (is_hss)
        a2.bl(a01.labels["canon_sub2_clamp"])        # r0 = clamp(raw - sx8(grp_fec) - sx8(cam_fec), 0, 255)
        a2.emit16(0x4605)                            # mov  r5, r0 (eff == b9_repaired)
        a2.emit16(0x4620, 0x21B9, 0x462A)            # mov r0,r4; movs r1,#0xB9; mov r2,r5
        a2.bl(send_prop)                             # emit (grp, 0xB9, eff) FIRST
        a2.emit16(0x2000 | nttl_rx.GRP_ALL, 0x2100 | nttl_rx.KEY_HDR)
        a2.emit16(0x2200 | proto_hi, 0x4332)         # movs r2,#0x10; orrs r2,r6
        a2.bl(send_prop)                             # emit (0x50, 0xE0, 0x10|is_hss) SECOND
        a2.emit16(0x4620, 0x2100 | nttl_rx.KEY_EFF, 0x462A)
        a2.bl(send_prop)                             # emit (grp, 0xE5, eff) THIRD
        a2.emit16(0xBD60)                            # pop {r5, r6, pc}
        b2 = a2.finish()
        assert len(b2) == 44, len(b2)

        # dly_hits[3] (48 B): 机顶 HSS 专用 32-bit 有符号饱和 FEC helper（严格只破坏原指令同寄存器组）
        a3 = _Asm(c3)
        a3.label("canon_oncam_hss_fec")
        if info["canon_hss_reg"] == "r1_r2":
            # v1c: r1 = clamp(r1 - sx8(r2), 0, 255)，仅修改 r1, r2
            a3.emit16(0xB252, 0x1A89)                # sxtb r2, r2; subs r1, r1, r2
            a3.bcc(10, "ch_ge0")
            a3.emit16(0x2100, 0x4770)                # movs r1, #0; bx lr
            a3.label("ch_ge0")
            a3.emit16(0x29FF)                        # cmp  r1, #0xFF
            a3.bcc(9, "ch_ok")
            a3.emit16(0x21FF)                        # movs r1, #0xFF
            a3.label("ch_ok")
            a3.emit16(0x4770)
        else:
            # v1proc / v860iiic: r0 = clamp(r0 - sx8(r3), 0, 255)，仅修改 r0, r3
            a3.emit16(0xB25B, 0x1AC0)                # sxtb r3, r3; subs r0, r0, r3
            a3.bcc(10, "ch_ge0")
            a3.emit16(0x2000, 0x4770)                # movs r0, #0; bx lr
            a3.label("ch_ge0")
            a3.emit16(0x28FF)                        # cmp  r0, #0xFF
            a3.bcc(9, "ch_ok")
            a3.emit16(0x20FF)                        # movs r0, #0xFF
            a3.label("ch_ok")
            a3.emit16(0x4770)
        b3 = a3.finish()
        assert len(b3) == 18, len(b3)

        blocks.append((c0, b01, f"Canon 32-bit 饱和 FEC @0x{c0:08X} ({len(b01)}/48 B)"))
        blocks.append((c2, b2, f"Master CANON 双兼容 0xB9/0xE0(0x10)/0xE5 发射核 @0x{c2:08X} ({len(b2)}/48 B)"))
        blocks.append((c3, b3, f"Canon 机顶 HSS 32-bit 饱和 FEC 核({info['canon_hss_reg']}) @0x{c3:08X} ({len(b3)}/48 B)"))
        labels.update(a01.labels)
        labels.update(a2.labels)
        labels.update(a3.labels)

    return blocks, labels


def build_native_ttl_patches(
    orig_rom: bytes,
    spec: dict,
    dm: dict,
    ext: dict,
) -> tuple[list[tuple[int, bytes, bytes, str]], dict]:
    """构建完整机顶原版 TTL 修复 + 统一 Slave RX + Master 0xB9/0xE0/0xE5 发射补丁列表。"""
    info = discover_native_ttl_sites(orig_rom, spec, dm, ext)
    brand = info["brand"]
    keep_dly = info["keep_dly"]
    patches: list[tuple[int, bytes, bytes, str]] = []

    # Redirect only the delay copies actually used for TX.
    blocks, labels = _build_caves_and_master_tx(info, ext)
    used = {va for va, _, _ in blocks}
    for caller_va, old_tgt in info["cave_callers"]:
        if old_tgt not in used:
            continue
        patches.append((
            caller_va,
            nttl_rx.t16_bl(caller_va, old_tgt),
            nttl_rx.t16_bl(caller_va, keep_dly),
            f"48B delay_us 去重重定向 0x{caller_va:08X} -> spec['delay_us'](0x{keep_dly:08X})",
        ))

    # 2) 主控发射及补偿换算
    for va, blob, desc in blocks:
        patches.append((va, orig_rom[_off(va) : _off(va) + len(blob)], blob, desc))

    # 3) 按品牌写入机顶/主控原版 TTL 缺陷原位修复补丁
    if brand == "sony":
        patches.append((
            info["bug_3ev_bls"],
            b"\xc6\xd9",
            b"\xc5\xd9",
            f"Sony 根治 P0 负 FEC 下溢 +3 EV 爆闪 @0x{info['bug_3ev_bls']:08X}: bls pop -> bls (movs r0,#0; pop)",
        ))
        patches.append((
            info["sync_fec_drop"],
            b"\x00\x24",
            b"\x00\xbf",
            f"Sony 根治 (sync&0xF)!=0xA 误丢组别 FEC @0x{info['sync_fec_drop']:08X} (movs r4,#0 -> nop)",
        ))
        patches.append((
            info["rear_fec_drop"],
            b"\x04\xd0",
            b"\x00\xbf",
            f"Sony 根治后帘 sync==8 误丢 FEC @0x{info['rear_fec_drop']:08X} (保留 cam_fec==2 防双重补偿)",
        ))

    elif brand == "om":
        patches.append((
            info["bug_3ev_bls"],
            b"\xc2\xd9",
            b"\xc5\xd9",
            f"OM 根治 P0 负 FEC 下溢 +3 EV 爆闪 @0x{info['bug_3ev_bls']:08X}: bls pop -> bls (movs r0,#0; b pop)",
        ))
        for va, orig_b, new_b, desc in info["om_uxtb_sites"]:
            patches.append((va, orig_b, new_b, desc))

    elif brand == "fuji":
        patches.append((
            info["dark_jump_va"],
            b"\x10\x3a",
            b"\x0c\x3a",
            f"Fuji 根治 Gen1 暗部 +0.67 EV 断层跳变 @0x{info['dark_jump_va']:08X}: subs r2,#0x10 -> #0x0c",
        ))
        patches.append((
            info["sync_fec_drop"],
            b"\x00\x24",
            b"\x00\xbf",
            f"Fuji 根治 (sync&0xF)!=0xA 误丢组别 FEC @0x{info['sync_fec_drop']:08X}",
        ))
        patches.append((
            info["rear_fec_drop"],
            b"\x04\xd0",
            b"\x00\xbf",
            f"Fuji 根治后帘 sync==8 误丢 FEC @0x{info['rear_fec_drop']:08X} (保留 cam_mode==2 防双重补偿)",
        ))

    elif brand == "pentax":
        patches.append((
            info["sync_fec_drop"],
            b"\x00\x21",
            b"\x00\xbf",
            f"Pentax 根治 (sync&0xF)!=0xA 误丢 FEC @0x{info['sync_fec_drop']:08X}",
        ))
        patches.append((
            info["mode2_fec_drop"],
            b"\x06\xd0",
            b"\x00\xbf",
            f"Pentax 根治 mode==2 误丢 FEC @0x{info['mode2_fec_drop']:08X}",
        ))
        patches.append((
            info["rear_fec_drop"],
            b"\x04\xd0",
            b"\x00\xbf",
            f"Pentax 根治后帘 sync==8 误丢 FEC @0x{info['rear_fec_drop']:08X}",
        ))

    elif brand == "nikon":
        # 1) Master Normal ISO>0x60 (14 B): 真 32-bit 有符号 r0 + 2*(0x60 - r1)
        nk_norm_new = bytes.fromhex("6022511a4900081800bf00bf00bf")
        patches.append((
            info["norm_iso_va"],
            orig_rom[_off(info["norm_iso_va"]) : _off(info["norm_iso_va"]) + 14],
            nk_norm_new,
            f"Nikon 根治 Master Normal ISO>0x60 强制归零 @0x{info['norm_iso_va']:08X}",
        ))
        # 2) Master HSS ISO>0x60 + 32-bit 有符号 [0xC0..0x17F] 饱和防回绕 (44 B 原位重构)
        ah = _Asm(info["hss_iso_va"])
        ah.emit16(0x2360, 0x1A9A, 0x0052, 0x1810)    # E12 = r0 + 2*(0x60 - iso) (signed 32-bit)
        ah.emit16(0x3838, 0x21C0, 0x4288)            # r0 = E12 - 0x38; cmp r0, #0xC0
        ah.bcc(10, "nh_chk_hi")                      # bge nh_chk_hi (signed!)
        ah.emit16(0x4608)                            # mov r0, r1 (=0xC0 MIN)
        ah.b("nh_done")
        ah.label("nh_chk_hi")
        ah.emit16(0x21FF, 0x3180, 0x4288)            # r1 = 0x17F; cmp r0, r1
        ah.bcc(13, "nh_done")                        # ble nh_done (signed!)
        ah.emit16(0x4608)                            # mov r0, r1 (=0x17F MAX)
        ah.label("nh_done")
        ah.emit16(0xB2C0, 0x4770)                    # uxtb r0, r0; bx lr
        while ah.pc - info["hss_iso_va"] < 44:
            ah.emit16(0xBF00)
        nk_hss_new = ah.finish()
        assert len(nk_hss_new) == 44, len(nk_hss_new)
        patches.append((
            info["hss_iso_va"],
            orig_rom[_off(info["hss_iso_va"]) : _off(info["hss_iso_va"]) + 44],
            nk_hss_new,
            f"Nikon 根治 Master HSS ISO>0x60 夹死与有符号下溢回绕 @0x{info['hss_iso_va']:08X} (44 B)",
        ))
        # 3) 机顶本地 Normal & HSS ISO>0x60 (各 14 B)
        patches.append((
            info["oncam_iso_1"],
            orig_rom[_off(info["oncam_iso_1"]) : _off(info["oncam_iso_1"]) + 14],
            bytes.fromhex("6022511a4900081800bf00bf00bf"),
            f"Nikon 根治机顶本地 Normal ISO>0x60 强制归零 @0x{info['oncam_iso_1']:08X}",
        ))
        patches.append((
            info["oncam_iso_2"],
            orig_rom[_off(info["oncam_iso_2"]) : _off(info["oncam_iso_2"]) + 14],
            bytes.fromhex("6027be1b7600301800bf00bf00bf"),
            f"Nikon 根治机顶本地 HSS ISO>0x60 强制归零 @0x{info['oncam_iso_2']:08X}",
        ))

    elif brand == "canon":
        # 1) P0 绕过机顶 NORM_CAM_TBL & HSS_CAM_TBL 查表（彻底消除现代机身读 canon_caves 机器码！）
        patches.append((
            info["canon_norm_tbl_va"],
            orig_rom[_off(info["canon_norm_tbl_va"]) : _off(info["canon_norm_tbl_va"]) + 4],
            b"\x00\xbf\x00\xbf",
            f"Canon P0 绕过机顶 NORM_CAM_TBL 机身偏置查表 @0x{info['canon_norm_tbl_va']:08X}",
        ))
        patches.append((
            info["canon_hss_tbl_va"],
            orig_rom[_off(info["canon_hss_tbl_va"]) : _off(info["canon_hss_tbl_va"]) + 4],
            b"\x00\xbf\x00\xbf",
            f"Canon P0 绕过机顶 HSS_CAM_TBL 机身偏置查表 @0x{info['canon_hss_tbl_va']:08X}",
        ))
        # 2) 绕过硬编码 cam_id==9 -0x10 偏置
        patches.append((
            info["canon_cam9_va"] + 2,
            b"\x09\xd1",
            b"\x09\xe0",
            f"Canon 绕过硬编码 cam_id==9 (-0x10) 机身偏置 @0x{info['canon_cam9_va'] + 2:08X}",
        ))
        # 3) 机顶 oncam_preref_helper 24 B 原位升级为 32-bit 饱和 clamp(r0 + (0xA0 - r1), 0, 255)
        ap = _Asm(info["canon_preref_va"])
        ap.emit16(0x22A0, 0x1A51, 0x1840)            # movs r2,#0xA0; subs r1,r2,r1; adds r0,r0,r1
        ap.bcc(10, "pr_ge0")                         # bge pr_ge0
        ap.emit16(0x2000, 0x4770)                    # movs r0,#0; bx lr
        ap.label("pr_ge0")
        ap.emit16(0x28FF)                            # cmp r0,#0xFF
        ap.bcc(9, "pr_ok")                           # bls pr_ok
        ap.emit16(0x20FF)                            # movs r0,#0xFF
        ap.label("pr_ok")
        ap.emit16(0x4770, 0xBF00, 0xBF00)            # bx lr; nop; nop (24 B)
        pr_blob = ap.finish()
        assert len(pr_blob) == 24, len(pr_blob)
        patches.append((
            info["canon_preref_va"],
            orig_rom[_off(info["canon_preref_va"]) : _off(info["canon_preref_va"]) + 24],
            pr_blob,
            f"Canon 机顶 pre_ref 32-bit 饱和重构 @0x{info['canon_preref_va']:08X} (防下溢爆闪/上溢黑片)",
        ))
        # 4) 机顶 Normal & HSS FEC 32-bit 有符号饱和（解除 r0<=0x18 跳过限制 + BL sxtb 饱和核）
        patches.append((
            info["canon_norm_cmp18_va"],
            orig_rom[_off(info["canon_norm_cmp18_va"]) : _off(info["canon_norm_cmp18_va"]) + 4],
            b"\x00\xbf\x00\xbf",
            f"Canon 机顶 Normal 解除 r0<=0x18 跳过 FEC 限制 @0x{info['canon_norm_cmp18_va']:08X}",
        ))
        patches.append((
            info["canon_norm_fec_va"],
            orig_rom[_off(info["canon_norm_fec_va"]) : _off(info["canon_norm_fec_va"]) + 4],
            nttl_rx.t16_bl(info["canon_norm_fec_va"], labels["canon_sub_sx8_r0_r1"]),
            f"Canon 机顶 Normal FEC 32-bit 有符号饱和 @0x{info['canon_norm_fec_va']:08X}",
        ))
        patches.append((
            info["canon_hss_cmp18_va"],
            orig_rom[_off(info["canon_hss_cmp18_va"]) : _off(info["canon_hss_cmp18_va"]) + 4],
            b"\x00\xbf\x00\xbf",
            f"Canon 机顶 HSS 解除 r<=0x18 跳过 FEC 限制 @0x{info['canon_hss_cmp18_va']:08X}",
        ))
        patches.append((
            info["canon_hss_fec_va"],
            orig_rom[_off(info["canon_hss_fec_va"]) : _off(info["canon_hss_fec_va"]) + 4],
            nttl_rx.t16_bl(info["canon_hss_fec_va"], labels["canon_oncam_hss_fec"]),
            f"Canon 机顶 HSS FEC 32-bit 有符号饱和 @0x{info['canon_hss_fec_va']:08X}",
        ))

    # 4) 挂接 Master 0xB9 双站点（Normal [0] & HSS [1]）至双兼容 0xB9/0xE0/0xE5 发射核
    if brand == "canon":
        # Site 0 (Normal, 20 B @ mv0-12..mv0+7): ldrb r1,[r7,r4]; ldr r2,=cam_fec; ldrb r2,[r2]; movs r3,#0; bl tx; 4x nop
        mv0 = info["b9_sites"][0]["mov_va"]
        s0_va = mv0 - 12
        s0_new = (
            b"\x39\x5d"
            + nttl_rx.t16_ldr_pc(2, s0_va + 2, info["canon_cam_fec_lit"])
            + b"\x12\x78\x00\x23"
            + nttl_rx.t16_bl(s0_va + 8, labels["canon_master_nttl_tx"])
            + b"\x00\xbf" * 4
        )
        assert len(s0_new) == 20
        patches.append((
            s0_va,
            orig_rom[_off(s0_va) : _off(s0_va) + 20],
            s0_new,
            f"Canon Master Normal 0xB9/0xE0(0x10)/0xE5 + 32-bit 饱和挂钩 @0x{s0_va:08X}",
        ))
        # Site 1 (HSS, 14 B @ mv1-6..mv1+7): ldrb r1,[r7,r4]; movs r2,#0; movs r3,#1; bl tx; 2x nop
        mv1 = info["b9_sites"][1]["mov_va"]
        s1_va = mv1 - 6
        s1_new = (
            b"\x39\x5d\x00\x22\x01\x23"
            + nttl_rx.t16_bl(s1_va + 6, labels["canon_master_nttl_tx"])
            + b"\x00\xbf" * 2
        )
        assert len(s1_new) == 14
        patches.append((
            s1_va,
            orig_rom[_off(s1_va) : _off(s1_va) + 14],
            s1_new,
            f"Canon Master HSS 0xB9/0xE0(0x11)/0xE5 + 32-bit 饱和挂钩 @0x{s1_va:08X}",
        ))
    else:
        for is_hss, bs in enumerate(info["b9_sites"]):
            mv = bs["mov_va"]
            bl_va = bs["bl_va"]
            s_va = mv - 6
            if brand == "nikon":
                arg_r1 = is_hss
            else:
                off_v = info["off_h"] if is_hss else info["off_n"]
                arg_r1 = (off_v << 1) | is_hss
            s_new = (
                _u16(0x2100 | (arg_r1 & 0xFF))
                + nttl_rx.t16_bl(s_va + 2, labels["master_nttl_tx"])
                + nttl_rx.t16_b(s_va + 6, bl_va + 4)
                + b"\x00\xbf"
            )
            assert len(s_new) == 10
            mode_s = "HSS" if is_hss else "Normal"
            patches.append((
                s_va,
                orig_rom[_off(s_va) : _off(s_va) + 10],
                s_new,
                f"{brand.upper()} Master {mode_s} 0xB9/0xE0(0x{info['proto_hi'] | is_hss:02X})/0xE5 挂钩 @0x{s_va:08X}",
            ))

    info["labels"] = labels
    info["cave_bytes_used"] = sum(len(b) for _, b, _ in blocks)
    info["cave_bytes_cap"] = len(info["used_caves"]) * 48
    return patches, info


def detect_native_ttl_option(patched: bytes, orig_rom: bytes, spec: dict, dm: dict, ext: dict) -> bool:
    """根据 Master 0xB9 站点字节自动判定 native_ttl 选项开关状态。"""
    info = discover_native_ttl_sites(orig_rom, spec, dm, ext)
    mv0 = info["b9_sites"][0]["mov_va"]
    return patched[_off(mv0) : _off(mv0) + 2] != b"\xb9\x21"


# ---------------------------------------------------------------------------
# 全 16 款真实 ARMv6-M Unicorn 机器码验证套件（仅在 verify 内部延迟导入 unicorn）
# ---------------------------------------------------------------------------
def _slave_stock_idx(brand: str, is_hss: int, b9: int) -> int:
    """原版从灯对应品牌解码路径（10 u/EV IGBT LUT 索引 0..100，用于与 0xE5 交叉比对）。"""
    if brand == "canon":
        r = b9
        if is_hss:
            if r > 0xE0:
                r = 0xC0
            elif r <= 0xC0:
                r = (r + 0x1B) & 0xFF
        else:
            if r > 0xE0:
                r = 0xC0
        r = max(0x70, min(0xC0, r))
        return ((r - 0x70) * 10) >> 3
    if brand == "nikon":
        if is_hss:
            v12 = max(0, min(0x78, ((b9 + 0x80) & 0xFF) - 0x44))
        else:
            v12 = max(0, min(0x78, b9 - 0x3A))
        return (v12 * 10) // 12
    off_map = {
        "sony": (23, 5),
        "om": (7, 3),
        "fuji": (10, 0),
        "pentax": (17, 6),
    }
    off_v = off_map[brand][is_hss]
    return max(0, min(100, b9 - off_v))


def verify_native_ttl(
    spec: dict,
    patched: bytes,
    orig_rom: bytes,
    dm: dict,
    ext: dict,
    nttl_on: bool,
    patch_log: list[dict] | None = None,
) -> list[tuple[bool, str]]:
    """对单款 cm0_speedlite 机型执行全链路 Unicorn 原版 TTL 缺陷修复 + Master 0xB9/0xE0/0xE5 + 环回与可逆还原校验。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE  # noqa: PLC0415
    from unicorn.arm_const import (  # noqa: PLC0415
        UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
        UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6,
        UC_ARM_REG_R7, UC_ARM_REG_SP,
    )

    info = discover_native_ttl_sites(orig_rom, spec, dm, ext)
    brand = info["brand"]
    proto_hi = info["proto_hi"]
    stock_brand = info["stock_brand"]
    res: list[tuple[bool, str]] = []

    if not nttl_on:
        mv0 = info["b9_sites"][0]["mov_va"]
        mv1 = info["b9_sites"][1]["mov_va"]
        intact = (
            patched[_off(mv0) : _off(mv0) + 2] == b"\xb9\x21"
            and patched[_off(mv1) : _off(mv1) + 2] == b"\xb9\x21"
        )
        res.append((intact, f"native_ttl=False: Master 0xB9 与机顶 TTL 保持原版 ({intact})"))
        return res

    UC_SENT = 0x20003800

    def _mk_uc(img: bytes) -> Uc:
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.mem_map(0x08000000, 0x20000)
        uc.mem_map(0x20000000, 0x10000)
        uc.mem_map(0x40000000, 0x30000)
        uc.mem_map(0x48000000, 0x4000)
        uc.mem_write(BASE, img)
        uc.mem_write(UC_SENT, b"\xfe\xe7")
        return uc

    def _call_fn(img: bytes, fn_va: int, regs: dict[int, int], mem: dict[int, bytes] | None = None) -> int:
        uc = _mk_uc(img)
        if mem:
            for a, b in mem.items():
                uc.mem_write(a, b)
        for r, v in regs.items():
            uc.reg_write(r, v)
        uc.reg_write(UC_ARM_REG_SP, 0x20003000)
        uc.reg_write(UC_ARM_REG_LR, UC_SENT | 1)
        uc.emu_start(fn_va | 1, UC_SENT, count=8000)
        return uc.reg_read(UC_ARM_REG_R0) & 0xFFFFFFFF

    # =====================================================================
    # 1) 逐品牌机顶/主控原版 TTL 缺陷复现（orig 触发缺陷 -> patched 彻底修复）
    # =====================================================================
    if brand == "sony":
        nh = info["norm_helper"]
        # P0 +3 EV 负 FEC 下溢爆闪：sync=0x1A, raw=10 (base=30=0x1E), grp_fec=0x12 (-3 EV -> r1=0)
        # orig 在 0x0800387C 跳 pop 未清零 r0 -> 返回 0x1E (+3 EV 爆闪!)；patched 返回 0!
        m_bug = {info["sync_ram"]: b"\x1a", info["cam_fec_ram"]: b"\x00"}
        o_blast = _call_fn(orig_rom, nh, {UC_ARM_REG_R0: 10, UC_ARM_REG_R1: 0x12}, m_bug)
        p_blast = _call_fn(patched, nh, {UC_ARM_REG_R0: 10, UC_ARM_REG_R1: 0x12}, m_bug)
        # 后帘同步 sync=0x08 + 正 FEC (+2 EV: grp_fec=0xF4): orig 误丢 FEC，patched 正确叠加！
        m_rear = {info["sync_ram"]: b"\x08", info["cam_fec_ram"]: b"\x00"}
        o_rear0 = _call_fn(orig_rom, nh, {UC_ARM_REG_R0: 16, UC_ARM_REG_R1: 0x00}, m_rear)
        o_rear_p = _call_fn(orig_rom, nh, {UC_ARM_REG_R0: 16, UC_ARM_REG_R1: 0xF4}, m_rear)
        p_rear_p = _call_fn(patched, nh, {UC_ARM_REG_R0: 16, UC_ARM_REG_R1: 0xF4}, m_rear)
        # cam_fec_flag==2 防双重补偿必须保持不变
        m_cf2 = {info["sync_ram"]: b"\x0a", info["cam_fec_ram"]: b"\x02"}
        p_cf2_0 = _call_fn(patched, nh, {UC_ARM_REG_R0: 16, UC_ARM_REG_R1: 0x00}, m_cf2)
        p_cf2_p = _call_fn(patched, nh, {UC_ARM_REG_R0: 16, UC_ARM_REG_R1: 0xF4}, m_cf2)
        ok_bug = (o_blast == 0x1E and p_blast == 0 and o_rear_p == o_rear0 and p_rear_p > o_rear0 and p_cf2_p == p_cf2_0)
        res.append((
            ok_bug,
            f"Unicorn Sony 机顶 TTL 修复实证: +3EV爆闪 orig=0x{o_blast:02X}->patched=0x{p_blast:02X}, "
            f"后帘FEC orig={o_rear_p}(丢)->patched={p_rear_p}(base={o_rear0}), cam_fec==2防重补={p_cf2_p == p_cf2_0}",
        ))

    elif brand == "om":
        nh, hh = info["norm_helper"], info["hss_helper"]
        # P0 +3 EV 负 FEC 下溢爆闪（OM sync=0x1A 走 +0x16 分支 + 0x08003810 缺陷; fec=0x12 -> orig 残留爆闪, patched=0）
        m_om0 = {info["om_mode_ram"]: b"\x0a", info["om_hp_ram"]: b"\x15"}
        m_om1 = {info["om_mode_ram"]: b"\x1a", info["om_hp_ram"]: b"\x15"}
        o_b3 = p_b3 = -1
        for raw_try in range(0x01, 0x38):
            ov = _call_fn(orig_rom, nh, {UC_ARM_REG_R0: raw_try, UC_ARM_REG_R1: 0x12}, m_om1)
            pv = _call_fn(patched, nh, {UC_ARM_REG_R0: raw_try, UC_ARM_REG_R1: 0x12}, m_om1)
            if ov >= 0x10 and pv == 0:
                o_b3, p_b3 = ov, pv
                break
        # 双重 uxtb 亮场上溢黑片：raw=0xFA (sync=0x0A 走 +0x0F, sync=0x1A 走 +0x16, HSS 走 +0x16)
        o_ov0 = _call_fn(orig_rom, nh, {UC_ARM_REG_R0: 0xFA, UC_ARM_REG_R1: 0x00}, m_om0)
        p_ov0 = _call_fn(patched, nh, {UC_ARM_REG_R0: 0xFA, UC_ARM_REG_R1: 0x00}, m_om0)
        m_om1h = {info["om_mode_ram"]: b"\x1a", info["om_hp_ram"]: b"\x20"}
        o_ov1 = _call_fn(orig_rom, nh, {UC_ARM_REG_R0: 0xFA, UC_ARM_REG_R1: 0x00}, m_om1h)
        p_ov1 = _call_fn(patched, nh, {UC_ARM_REG_R0: 0xFA, UC_ARM_REG_R1: 0x00}, m_om1h)
        o_ovh = _call_fn(orig_rom, hh, {UC_ARM_REG_R0: 0xFA, UC_ARM_REG_R1: 0x00}, m_om1h)
        p_ovh = _call_fn(patched, hh, {UC_ARM_REG_R0: 0xFA, UC_ARM_REG_R1: 0x00}, m_om1h)
        ok_bug = (o_b3 >= 0x10 and p_b3 == 0 and o_ov0 < 0x30 and p_ov0 >= 0x60 and o_ov1 < 0x30 and p_ov1 >= 0x60 and o_ovh < 0x30 and p_ovh >= 0x60)
        res.append((
            ok_bug,
            f"Unicorn OM 机顶 TTL 修复实证: +3EV爆闪 orig=0x{o_b3:02X}->patched=0x{p_b3:02X}, "
            f"uxtb回绕(+0F:{o_ov0}->{p_ov0}, +16:{o_ov1}->{p_ov1}, HSS:{o_ovh}->{p_ovh})",
        ))

    elif brand == "fuji":
        nh = info["norm_helper"]
        # Gen1 暗部 +0.67 EV 跳变：gen=1, wide=0, zoom=0 (idx=1 -> bias=tbl[11+1])
        bias = orig_rom[_off(info["fuji_tbl_va"]) + 11 + 1]
        m_fj = {
            info["fuji_gen_ram"]: b"\x01",
            info["fuji_wide_ram"]: b"\x00",
            info["fuji_zoom_ram"]: b"\x00",
            info["fuji_sync_ram"]: b"\x0a",
            info["fuji_mode_ram"]: b"\x00",
        }
        orig_seq = [_call_fn(orig_rom, nh, {UC_ARM_REG_R0: bias + d, UC_ARM_REG_R1: 0x00}, m_fj) for d in range(0x0C, 0x13)]
        pat_seq = [_call_fn(patched, nh, {UC_ARM_REG_R0: bias + d, UC_ARM_REG_R1: 0x00}, m_fj) for d in range(0x0C, 0x13)]
        # 原版在 d=0x10->0x11 从 0 断崖跳 8；补丁单调平滑最大相邻差 <= 2
        orig_cliff = max(orig_seq[i + 1] - orig_seq[i] for i in range(len(orig_seq) - 1))
        pat_max_step = max(pat_seq[i + 1] - pat_seq[i] for i in range(len(pat_seq) - 1))
        pat_mono = all(pat_seq[i] <= pat_seq[i + 1] for i in range(len(pat_seq) - 1))
        # 后帘 sync=0x08 叠加 FEC & cam_mode==2 防重补
        m_rear = {**m_fj, info["fuji_sync_ram"]: b"\x08"}
        o_r0 = _call_fn(orig_rom, nh, {UC_ARM_REG_R0: bias + 0x20, UC_ARM_REG_R1: 0x00}, m_rear)
        o_rp = _call_fn(orig_rom, nh, {UC_ARM_REG_R0: bias + 0x20, UC_ARM_REG_R1: 0xF4}, m_rear)
        p_rp = _call_fn(patched, nh, {UC_ARM_REG_R0: bias + 0x20, UC_ARM_REG_R1: 0xF4}, m_rear)
        m_cm2 = {**m_fj, info["fuji_mode_ram"]: b"\x02"}
        p_m2_0 = _call_fn(patched, nh, {UC_ARM_REG_R0: bias + 0x20, UC_ARM_REG_R1: 0x00}, m_cm2)
        p_m2_p = _call_fn(patched, nh, {UC_ARM_REG_R0: bias + 0x20, UC_ARM_REG_R1: 0xF4}, m_cm2)
        ok_bug = (orig_cliff >= 6 and pat_mono and pat_max_step <= 2 and pat_seq[-1] == orig_seq[-1] and o_rp == o_r0 and p_rp > o_r0 and p_m2_p == p_m2_0)
        res.append((
            ok_bug,
            f"Unicorn Fuji Gen1 暗部跳变修复实证: orig={orig_seq}(跳变+{orig_cliff}) -> patched={pat_seq}(最大步进+{pat_max_step}), "
            f"后帘FEC {o_rp}->{p_rp}, mode==2防重补={p_m2_p == p_m2_0}",
        ))

    elif brand == "pentax":
        nh = info["norm_helper"]
        m_non0a = {info["pentax_sync_ram"]: b"\x08", info["pentax_mode_ram"]: b"\x00"}
        o_b0 = _call_fn(orig_rom, nh, {UC_ARM_REG_R0: 0x40, UC_ARM_REG_R1: 0x00}, m_non0a)
        o_nf = _call_fn(orig_rom, nh, {UC_ARM_REG_R0: 0x40, UC_ARM_REG_R1: 0xF4}, m_non0a)
        p_nf = _call_fn(patched, nh, {UC_ARM_REG_R0: 0x40, UC_ARM_REG_R1: 0xF4}, m_non0a)
        m_m2 = {info["pentax_sync_ram"]: b"\x0a", info["pentax_mode_ram"]: b"\x02"}
        o_m2 = _call_fn(orig_rom, nh, {UC_ARM_REG_R0: 0x40, UC_ARM_REG_R1: 0xF4}, m_m2)
        p_m2 = _call_fn(patched, nh, {UC_ARM_REG_R0: 0x40, UC_ARM_REG_R1: 0xF4}, m_m2)
        ok_bug = (o_nf == o_b0 and p_nf > o_b0 and o_m2 == o_b0 and p_m2 == p_nf)
        res.append((
            ok_bug,
            f"Unicorn Pentax 丢 FEC 修复实证: sync=0x08 orig={o_nf}->patched={p_nf}(base={o_b0}), "
            f"mode==2 orig={o_m2}->patched={p_m2}",
        ))

    elif brand == "nikon":
        nh, hh = info["norm_helper"], info["hss_helper"]
        # 1) Master Normal ISO=0x6C (>0x60) 不归零 + ISO=0xFF 下溢不回绕
        m_hi = {info["nikon_cam_fec_ram"]: b"\x00", info["nikon_iso_ram"]: b"\x6c"}
        o_n_hi = _call_fn(orig_rom, nh, {UC_ARM_REG_R0: 0xE0, UC_ARM_REG_R1: 0x00}, m_hi)
        p_n_hi = _call_fn(patched, nh, {UC_ARM_REG_R0: 0xE0, UC_ARM_REG_R1: 0x00}, m_hi)
        m_ex = {info["nikon_cam_fec_ram"]: b"\x00", info["nikon_iso_ram"]: b"\xff"}
        p_n_ex = _call_fn(patched, nh, {UC_ARM_REG_R0: 0x10, UC_ARM_REG_R1: 0x00}, m_ex)
        # 2) Master HSS ISO=0x6C (>0x60) 不夹死 0xC0 + 极低光有符号下溢安全夹 0xC0
        o_h_hi = _call_fn(orig_rom, hh, {UC_ARM_REG_R0: 0xE8, UC_ARM_REG_R1: 0x00}, m_hi)
        p_h_hi = _call_fn(patched, hh, {UC_ARM_REG_R0: 0xE8, UC_ARM_REG_R1: 0x00}, m_hi)
        p_h_ex = _call_fn(patched, hh, {UC_ARM_REG_R0: 0x10, UC_ARM_REG_R1: 0x00}, m_ex)
        # 3) 机顶本地 Normal & HSS ISO=0x6C 单段执行实证（原版直接 bhi -> movs r0,#0，补丁算出连续正值）
        def _run_oncam_iso(img: bytes, va: int, iso_reg: int, end_off: int, raw_e12: int, iso_val: int) -> int:
            uc = _mk_uc(img)
            uc.reg_write(UC_ARM_REG_R0, raw_e12)
            uc.reg_write(UC_ARM_REG_R1, 0x20003500)
            uc.reg_write(UC_ARM_REG_R3, 0x20003504)
            uc.reg_write(iso_reg, iso_val)
            uc.reg_write(UC_ARM_REG_SP, 0x20003000)
            uc.emu_start(va | 1, va + end_off, count=80)
            return uc.reg_read(UC_ARM_REG_R0)

        o_oc1 = _run_oncam_iso(orig_rom, info["oncam_iso_1"], UC_ARM_REG_R1, 0x34, 0x150, 0x6C)
        p_oc1 = _run_oncam_iso(patched, info["oncam_iso_1"], UC_ARM_REG_R1, 0x34, 0x150, 0x6C)
        o_oc2 = _run_oncam_iso(orig_rom, info["oncam_iso_2"], UC_ARM_REG_R6, 0x42, 0x150, 0x6C)
        p_oc2 = _run_oncam_iso(patched, info["oncam_iso_2"], UC_ARM_REG_R6, 0x42, 0x150, 0x6C)
        ok_bug = (
            o_n_hi == 0 and p_n_hi == 0x60 and p_n_ex == 0
            and o_h_hi == 0xC0 and p_h_hi == 0xF8 and p_h_ex == 0xC0
            and o_oc1 == 0 and p_oc1 == (0x150 - 0x18 - 0x10C)
            and o_oc2 == 0 and p_oc2 == (0x150 - 0x18 - 0xFD)
        )
        res.append((
            ok_bug,
            f"Unicorn Nikon ISO>0x60 修复实证: Master Norm orig={o_n_hi}->0x{p_n_hi:02X}(下溢={p_n_ex}), "
            f"HSS orig=0x{o_h_hi:02X}->0x{p_h_hi:02X}(下溢=0x{p_h_ex:02X}), 机顶本地({o_oc1}->{p_oc1}, {o_oc2}->{p_oc2})",
        ))

    elif brand == "canon":
        # 1) P0 机顶 NORM_CAM_TBL & HSS_CAM_TBL 绕过（测试 cam_id=0x25 落入 canon_caves 机器码区 + cam_id=0x07 原版+3偏置）
        def _run_slice(img: bytes, start_va: int, end_va: int, regs: dict[int, int], mem: dict[int, bytes] | None = None) -> dict[int, int]:
            uc = _mk_uc(img)
            if mem:
                for a, b in mem.items():
                    uc.mem_write(a, b)
            for r, v in regs.items():
                uc.reg_write(r, v)
            uc.reg_write(UC_ARM_REG_SP, 0x20003000)
            uc.reg_write(UC_ARM_REG_LR, UC_SENT | 1)
            uc.emu_start(start_va | 1, end_va, count=200)
            return {r: uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)}

        nt_va = info["canon_norm_tbl_va"]
        ht_va = info["canon_hss_tbl_va"]
        # 执行 ldr r_tbl; ldrb cam_id; [ldrb+adds]; uxtb (nt_va-4 .. nt_va+6)
        cid_mem_25 = {info["canon_cam_id_ram"]: b"\x25"}
        cid_mem_07 = {info["canon_cam_id_ram"]: b"\x07"}
        # 原版(已打 canon_caves 补丁前读 0x07=+3)，打补丁后无论 cam_id=0x07 或 0x25(指向 canon_caves 机器码!) 均零偏置!
        p_nt25 = _run_slice(patched, nt_va - 8, nt_va + 6, {UC_ARM_REG_R0: 0x90, UC_ARM_REG_R1: 0}, cid_mem_25)[UC_ARM_REG_R0]
        o_nt07 = _run_slice(orig_rom, nt_va - 8, nt_va + 6, {UC_ARM_REG_R0: 0x90, UC_ARM_REG_R1: 0}, cid_mem_07)[UC_ARM_REG_R0]
        p_nt07 = _run_slice(patched, nt_va - 8, nt_va + 6, {UC_ARM_REG_R0: 0x90, UC_ARM_REG_R1: 0}, cid_mem_07)[UC_ARM_REG_R0]
        h_out_reg = UC_ARM_REG_R1 if info["canon_hss_reg"] == "r1_r2" else UC_ARM_REG_R0
        h_init = {UC_ARM_REG_R1: 0x90, UC_ARM_REG_R2: 0} if h_out_reg == UC_ARM_REG_R1 else {UC_ARM_REG_R0: 0x90, UC_ARM_REG_R3: 0}
        p_ht25 = _run_slice(patched, ht_va - 8, ht_va + 6, h_init, cid_mem_25)[h_out_reg]
        o_ht07 = _run_slice(orig_rom, ht_va - 8, ht_va + 6, h_init, cid_mem_07)[h_out_reg]
        p_ht07 = _run_slice(patched, ht_va - 8, ht_va + 6, h_init, cid_mem_07)[h_out_reg]
        # 2) cam_id==9 (-0x10) 绕过
        c9_va = info["canon_cam9_va"]
        st_mem = {0x20003000 + 0x14: struct.pack("<I", 3), 0x20003000 + 0x20: struct.pack("<I", 0), 0x20003000 + 0x28: struct.pack("<I", 9), 0x20003400: b"\x00" * 0x24}
        o_c9 = _run_slice(orig_rom, c9_va, c9_va + 0x18, {UC_ARM_REG_R0: 0x20003400, UC_ARM_REG_R1: 0x90, UC_ARM_REG_R3: 9}, st_mem)[UC_ARM_REG_R1]
        p_c9 = _run_slice(patched, c9_va, c9_va + 0x18, {UC_ARM_REG_R0: 0x20003400, UC_ARM_REG_R1: 0x90, UC_ARM_REG_R3: 9}, st_mem)[UC_ARM_REG_R1]
        # 3) oncam_preref_helper 32-bit 饱和防下溢爆闪 & 上溢黑片
        pr_va = info["canon_preref_va"]
        o_pr_lo = _call_fn(orig_rom, pr_va, {UC_ARM_REG_R0: 0x20, UC_ARM_REG_R1: 0xD0})
        p_pr_lo = _call_fn(patched, pr_va, {UC_ARM_REG_R0: 0x20, UC_ARM_REG_R1: 0xD0})
        o_pr_hi = _call_fn(orig_rom, pr_va, {UC_ARM_REG_R0: 0xE0, UC_ARM_REG_R1: 0x70})
        p_pr_hi = _call_fn(patched, pr_va, {UC_ARM_REG_R0: 0xE0, UC_ARM_REG_R1: 0x70})
        # 4) 机顶 Normal & HSS 32-bit 有符号饱和 FEC
        nf_va = info["canon_norm_fec_va"]
        hf_va = info["canon_hss_fec_va"]
        o_nf_u = _run_slice(orig_rom, nf_va, nf_va + 4, {UC_ARM_REG_R0: 0x10, UC_ARM_REG_R1: 0x18})[UC_ARM_REG_R0]
        p_nf_u = _run_slice(patched, nf_va, nf_va + 4, {UC_ARM_REG_R0: 0x10, UC_ARM_REG_R1: 0x18})[UC_ARM_REG_R0]
        p_nf_o = _run_slice(patched, nf_va, nf_va + 4, {UC_ARM_REG_R0: 0xF0, UC_ARM_REG_R1: 0xE8})[UC_ARM_REG_R0]
        if info["canon_hss_reg"] == "r1_r2":
            p_hf_u = _run_slice(patched, hf_va, hf_va + 4, {UC_ARM_REG_R1: 0x10, UC_ARM_REG_R2: 0x18})[UC_ARM_REG_R1]
            p_hf_o = _run_slice(patched, hf_va, hf_va + 4, {UC_ARM_REG_R1: 0xF0, UC_ARM_REG_R2: 0xE8})[UC_ARM_REG_R1]
        else:
            p_hf_u = _run_slice(patched, hf_va, hf_va + 4, {UC_ARM_REG_R0: 0x10, UC_ARM_REG_R3: 0x18})[UC_ARM_REG_R0]
            p_hf_o = _run_slice(patched, hf_va, hf_va + 4, {UC_ARM_REG_R0: 0xF0, UC_ARM_REG_R3: 0xE8})[UC_ARM_REG_R0]
        want_orig_nt07 = (0x90 + orig_rom[_off(info["canon_norm_tbl_rom"]) + 7]) & 0xFF
        want_orig_ht07 = (0x90 + orig_rom[_off(info["canon_hss_tbl_rom"]) + 7]) & 0xFF
        ok_bug = (
            o_nt07 == want_orig_nt07 and p_nt07 == 0x90 and p_nt25 == 0x90
            and o_ht07 == want_orig_ht07 and p_ht07 == 0x90 and p_ht25 == 0x90
            and o_c9 == 0x80 and p_c9 == 0x90
            and o_pr_lo == 0xF0 and p_pr_lo == 0x00 and o_pr_hi == 0x10 and p_pr_hi == 0xFF
            and o_nf_u == 0xF8 and p_nf_u == 0x00 and p_nf_o == 0xFF and p_hf_u == 0x00 and p_hf_o == 0xFF
        )
        res.append((
            ok_bug,
            f"Unicorn Canon 机顶 TTL 修复实证: CAM_TBL(0x07:{o_nt07:02X}->{p_nt07:02X}, 0x25洞区=0x{p_nt25:02X}/0x{p_ht25:02X}), "
            f"cam9(0x{o_c9:02X}->0x{p_c9:02X}), pre_ref(0x{o_pr_lo:02X}->0, 0x{o_pr_hi:02X}->0xFF), FEC饱和(0x{o_nf_u:02X}->0, 上溢->0xFF)",
        ))

    # =====================================================================
    # 2) Master b9_site[0] (Normal) & b9_site[1] (HSS) 真实线帧发射 + 手动 0xBC 零回归
    # =====================================================================
    def _run_master_b9_wire(is_hss: int, grp_idx: int, raw_or_b9: int, grp_fec: int = 0, cam_fec: int = 0) -> tuple[list[bytes], int]:
        """从真实 Master b9_site 执行经 patched send_prop 到 rf_tx_4b，抓取完整 4B 线帧！"""
        uc = _mk_uc(patched)
        rf_tx = info["rf_tx_4b"]
        tx_buf = info["tx_buf_ram"]
        uc.mem_write(rf_tx, b"\x70\x47")
        frames: list[bytes] = []

        def _hk(_u, addr, _sz, _d):
            if addr == rf_tx:
                frames.append(bytes(_u.mem_read(tx_buf, 4)))

        uc.hook_add(UC_HOOK_CODE, _hk)
        bs = info["b9_sites"][is_hss]
        mv, bl_va = bs["mov_va"], bs["bl_va"]
        uc.reg_write(UC_ARM_REG_SP, 0x20003000)
        uc.reg_write(UC_ARM_REG_LR, UC_SENT | 1)
        uc.reg_write(UC_ARM_REG_R4, grp_idx)
        uc.reg_write(UC_ARM_REG_R5, 0x11111111)
        uc.reg_write(UC_ARM_REG_R6, 0x22222222)
        if brand == "canon":
            fec_tbl = 0x20003500
            uc.mem_write(fec_tbl + grp_idx, bytes([grp_fec & 0xFF]))
            uc.mem_write(info["canon_cam_fec_ram"], bytes([cam_fec & 0xFF]))
            uc.reg_write(UC_ARM_REG_R7, fec_tbl)
            uc.reg_write(UC_ARM_REG_R0, raw_or_b9 & 0xFF)
            start_va = mv - (12 if is_hss == 0 else 6)
            stop_va = bl_va + 4
        else:
            uc.reg_write(UC_ARM_REG_R0, raw_or_b9 & 0xFF)
            start_va = mv - 6
            stop_va = bl_va + 4
        uc.emu_start(start_va | 1, stop_va, count=5000)
        r4_after = uc.reg_read(UC_ARM_REG_R4)
        return frames, r4_after

    # 选取每个品牌正常区间测试向量（Normal 与 HSS 各测一组）
    test_vals = {
        "canon":  [(0, 0x80, 0xF8, 0x00, 0x88), (1, 0x90, 0x08, 0x00, 0x88), (0, 0x30, 0x18, 0x20, 0x00), (0, 0xD8, 0xE8, 0xE8, 0xFF)],
        "sony":   [(0, 63, 0, 0, 63), (1, 45, 0, 0, 45)],
        "nikon":  [(0, 0x76, 0, 0, 0x76), (1, 0x00, 0, 0, 0x00)],
        "fuji":   [(0, 50, 0, 0, 50), (1, 40, 0, 0, 40)],
        "om":     [(0, 57, 0, 0, 57), (1, 53, 0, 0, 53)],
        "pentax": [(0, 67, 0, 0, 67), (1, 56, 0, 0, 56)],
    }[brand]

    master_ok = True
    loopback_ok = True
    sample_desc = ""

    def _run_slave_rx_seq(img: bytes, gr_idx: int, wire_frames: list[bytes], init_brand: int) -> tuple[int, int, bytes]:
        uc = _mk_uc(img)
        uc.mem_write(ext["nttl_cur_g"], b"\x00")
        uc.mem_write(ext["nttl_ttl_ram"], b"\x77")
        uc.mem_write(ext["nttl_brand_ram"], bytes([init_brand]))
        uc.mem_write(_NTTL_BASE_ADDR, bytes([0, 0, 0x5A, gr_idx, 0, 0]))
        for f4 in wire_frames:
            uc.reg_write(UC_ARM_REG_R0, f4[1])
            uc.reg_write(UC_ARM_REG_R1, f4[2])
            uc.reg_write(UC_ARM_REG_R2, f4[3])
            uc.reg_write(UC_ARM_REG_SP, 0x20003000)
            uc.reg_write(UC_ARM_REG_LR, UC_SENT | 1)
            uc.emu_start(ext["rx_a9"] | 1, UC_SENT, count=2000)
        return (
            uc.mem_read(ext["nttl_ttl_ram"], 1)[0],
            uc.mem_read(ext["nttl_brand_ram"], 1)[0],
            bytes(uc.mem_read(_NTTL_BASE_ADDR, 6)),
        )

    for idx_case, (is_hss, raw_v, gf, cf, want_b9) in enumerate(test_vals):
        grp_i = 1  # Group B -> wire 0x0B
        frames, r4_end = _run_master_b9_wire(is_hss, grp_i, raw_v, gf, cf)
        if len(frames) != 3 or r4_end != grp_i:
            master_ok = False
            continue
        f_b9, f_e0, f_e5 = frames
        want_grp_w = 0x0A + grp_i
        if not (
            f_b9 == bytes([0xA9, want_grp_w, 0xB9, want_b9])
            and f_e0 == bytes([0xA9, 0x50, 0xE0, proto_hi | is_hss])
            and f_e5[:3] == bytes([0xA9, want_grp_w, 0xE5])
        ):
            master_ok = False
            continue
        eff = f_e5[3]
        if brand == "canon" and eff != want_b9:
            master_ok = False
        # 端到端环回：1) 喂给 patched 自身从灯 rx_a9；2) 喂给未改机 orig_rom 从灯 rx_a9；3) 比对解码档位误差 <= 1/100!
        p_ttl, p_br, p_st = _run_slave_rx_seq(patched, grp_i, frames, init_brand=stock_brand)
        # 未改机 orig_rom 用原版 rx_a9+6 组匹配缓存（Canon 0..4 / 非Canon 1..5）与 nttl_cur_g=0
        o_uc = _mk_uc(orig_rom)
        orig_grp_cmp = _dec_ldr_pc(orig_rom, ext["rx_a9"] + 6)
        assert orig_grp_cmp is not None
        o_uc.mem_write(orig_grp_cmp[1], bytes([grp_i if brand == "canon" else grp_i + 1]))
        o_uc.mem_write(ext["nttl_cur_g"], b"\x00")
        o_uc.mem_write(ext["nttl_ttl_ram"], b"\x77")
        o_uc.mem_write(ext["nttl_brand_ram"], bytes([stock_brand]))
        for f4 in frames:
            o_uc.reg_write(UC_ARM_REG_R0, f4[1])
            o_uc.reg_write(UC_ARM_REG_R1, f4[2])
            o_uc.reg_write(UC_ARM_REG_R2, f4[3])
            o_uc.reg_write(UC_ARM_REG_SP, 0x20003000)
            o_uc.reg_write(UC_ARM_REG_LR, UC_SENT | 1)
            o_uc.emu_start(ext["rx_a9"] | 1, UC_SENT, count=2000)
        o_ttl = o_uc.mem_read(ext["nttl_ttl_ram"], 1)[0]
        o_br = o_uc.mem_read(ext["nttl_brand_ram"], 1)[0]

        idx_stock = _slave_stock_idx(brand, is_hss, want_b9)
        idx_patched = max(0, min(100, (5 * (eff - 112) + 1) // 4))
        # Canon already sends 8-unit B9 values. Its legacy HSS-specific
        # correction must not leak into the linear packet.
        reference = _slave_stock_idx("canon", 0, want_b9) if brand == "canon" else idx_stock
        if not (
            p_ttl == eff and p_br == 1 and p_st[0] == (proto_hi | is_hss) and p_st[5] == eff and p_st[2] == 0x5A
            and o_ttl == want_b9 and o_br == stock_brand
            and abs(idx_patched - reference) <= 1
        ):
            loopback_ok = False
        if idx_case < 2:
            tag = "HSS" if is_hss else "Norm"
            sample_desc += f"{tag}(B9=0x{want_b9:02X},E0=0x{f_e0[3]:02X},E5=0x{eff:02X},idx={idx_stock}/{idx_patched}) "

    # 手动 M 模式 0xBC 零回归实证（非 Canon 共享 BL send_prop）
    bc_ok = True
    if brand != "canon":
        bs0 = info["b9_sites"][0]
        mv0, bl0 = bs0["mov_va"], bs0["bl_va"]
        uc_m = _mk_uc(patched)
        uc_m.mem_write(info["rf_tx_4b"], b"\x70\x47")
        m_frames: list[bytes] = []

        def _hkm(_u, addr, _sz, _d):
            if addr == info["rf_tx_4b"]:
                m_frames.append(bytes(_u.mem_read(info["tx_buf_ram"], 4)))

        uc_m.hook_add(UC_HOOK_CODE, _hkm)
        m_pwr_lit = _dec_ldr_pc(orig_rom, mv0 + 4)
        assert m_pwr_lit is not None
        uc_m.mem_write(m_pwr_lit[1] + 2, b"\x32")  # grp_idx=1 -> [ptr + 1 + 1] = 0x32
        uc_m.reg_write(UC_ARM_REG_R4, 1)
        uc_m.reg_write(UC_ARM_REG_SP, 0x20003000)
        uc_m.reg_write(UC_ARM_REG_LR, UC_SENT | 1)
        uc_m.emu_start((mv0 + 4) | 1, bl0 + 4, count=1000)
        bc_ok = (m_frames == [bytes([0xA9, 0x0B, 0xBC, 0x32])])

    cave_blocks, _ = _build_caves_and_master_tx(info, ext)
    cave_used = sum(len(b) for _, b, _ in cave_blocks)
    cave_cap = len(info["used_caves"]) * 48
    res.append((
        master_ok and loopback_ok and bc_ok,
        f"Unicorn Master 0xB9->0xE0->0xE5 双兼容发射与从灯环回: {sample_desc.strip()} | "
        f"tx={master_ok}, loopback(patched+stock)={loopback_ok}, M_0xBC零回归={bc_ok} "
        f"[洞占用 {cave_used}/{cave_cap} B]",
    ))

    # =====================================================================
    # 3) 可逆还原原版 SHA-256 自证（当提供 patch_log 时验证逆向回滚 100% 比特一致）
    # =====================================================================
    if patch_log is not None:
        restored = bytearray(patched)
        for it in reversed(patch_log):
            o = it["offset"]
            before_b = bytes.fromhex(it["before"])
            after_b = bytes.fromhex(it["after"])
            if bytes(restored[o : o + len(after_b)]) != after_b:
                restored = bytearray()
                break
            restored[o : o + len(before_b)] = before_b
        got_sha = hashlib.sha256(bytes(restored)).hexdigest().lower()
        want_sha = str(spec["sha256"]).lower()
        rev_ok = (len(restored) == len(orig_rom) and got_sha == want_sha)
        res.append((
            rev_ok,
            f"补丁可逆还原自证 (unpatch -> SHA256={got_sha[:12]}.. == 原版): {'PASS' if rev_ok else 'FAIL'}",
        ))

    return res
