# -*- coding: utf-8 -*-
"""Godox G1 传统 `.fri` 家族（ATxmega AVR 平台，20 款机型）共用补丁与验证引擎。

适用范围（20 款全覆盖）
-----------------------
1. **10 款便携热靴闪光灯（LIGHT 出厂默认 0=12sec，KEY-ON=LIGHT=ON[2]）**：
   - `TT685C` / `TT685N` / `TT685S` / `TT685F` / `TT685O`
   - `V860IIC` / `V860IIN` / `V860IIS` / `V860IIF` / `V860IIO`
2. **4 款外拍灯（LIGHT 出厂默认 2=ON，KEY-ON=LIGHT=OFF[1]）**：
   - `AD360II-C` / `AD360II-N`
   - `AD600/AD600B` / `AD600M/AD600BM`
3. **3 款 X1T 引闪器（BEEP 出厂默认 0=OFF，KEY-ON=BEEP=ON[1]）**：
   - `X1T-C` (C.Fn-07) / `X1T-N` (C.Fn-08) / `X1T-S` (C.Fn-07)
4. **3 款 X1R 接收器（无 C.Fn 菜单，运行期同时按 CH+GR 切换并写入 EEPROM[6]）**：
   - `X1R-C (G1)` / `X1R-N (G1)` / `X1R-S (G1)`

设计原则
--------
1. **绝不占用 CH 与 ID**：
   - 14 款闪光灯全部复用 `C.Fn LIGHT`（背光模式），屏蔽背光任务读者使背光维持出厂默认行为，
     Canon 卡口额外 NOP 掉热靴相机同步解包对 `LIGHT` 字节的覆盖，确保插机顶不被静默清零；
   - 3 款 X1T 引闪器复用 `C.Fn BEEP`（遥控闪光灯蜂鸣器指令项），屏蔽远端蜂鸣器发送读者；
   - 3 款 X1R 接收器利用两段完全等价的出厂 EEPROM 复位函数去重腾出的 64..74 B 原位代码洞，
     在空闲 `EEPROM[6]` 与 `__do_clear_bss` 清零的空闲 SRAM 字节持久化 `KEY_FLAG`，运行期同时按
     `CH+GR` 即时切换（开机按住 `CH+GR` 仍完整保留官方 ID 设定模式！）。
2. **原位同长度 `.fri` 容器重打包**：
   - 依赖纯标准库 `keypatch/fri.py` 解包 ROR8(2,3,4,5) + MD5 + Intel HEX；
   - 全部 20 款的 `rf_set_id`（50..62 B）均可 100% 原位替换（48..54 B），重打包后的 `.fri`
     与原厂文件字节长度完全一致、MD5 与每行 Intel HEX 校验和全部重算。
3. **14 台 G1 闪光灯增强特性（`unlock_1024` / `overdrive_11` / `ui_redesign`，均默认开启且可独立开关）**：
   - `unlock_1024`：以等价纯算术替换原厂 200B+ `p2i` 查表分支释放低 64KB 代码洞，将 Standalone/Slave 挡位与
     EEPROM/2.4G 编解码扩展至 `1/1024`（安全单调递增微秒脉宽），点阵屏清晰绘制 `1/256`/`1/512`/`1/1024`；
   - `overdrive_11`（途径 A 安全满放，**绝不升压**，330V 目标阈值 `0x014A` 原封不动）：引入 `.bss` 清零的独立
     `OD11_FLAG` 与 `LAST_M_PWR` 标记，严格维持 `1/2+0.7 ↔ 1/1 (原厂脉宽与 "1/1") ↔ 1.1/1 (8500µs 与 "1.1/1")`，
     绝不跳过 `1/1` 且与 TTL 通道完全隔离；
   - `ui_redesign`：主拍摄界面空白区域在 KEY ON 时绘制 23×8 反白圆角 `[KEY]` 指示标，KEY OFF 与菜单界面 100% 原厂。
4. **离线真机码验证（纯标准库 AVR CPU 解释器 `AvrEmu`）**：
   - 由于 Unicorn 2.1.4 不含 AVR 架构后端，本引擎内置精确的 ATxmega AVR 机器码解释器，直接执行
     固件自身的补丁后机器码与 ROM `__udivmodhi4` 除法例程（仅桩化 SPI `WriteReg`/`WriteCmd`/`delay_us`
     及 X1R 的 `eep_read`/`eep_write`/`bl_on`），覆盖 KEY-ON / KEY-OFF / 原厂自证 / 读者屏蔽 /
     即时生效门 / X1R 组合键与掉电持久化全链路。
"""
from __future__ import annotations

import hashlib
import os
import struct
import sys
from typing import Any

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import antireplay  # noqa: E402
import common  # noqa: E402
import fri  # noqa: E402


# ---------------------------------------------------------------------------
# AVR 指令编码器（小端 16/32 位）
# ---------------------------------------------------------------------------
def _u16(w: int) -> bytes:
    return struct.pack("<H", w & 0xFFFF)


def _avr_nop() -> bytes:
    return _u16(0x0000)


def _avr_ret() -> bytes:
    return _u16(0x9508)


def _avr_push(r: int) -> bytes:
    assert 0 <= r <= 31
    return _u16(0x920F | (r << 4))


def _avr_pop(r: int) -> bytes:
    assert 0 <= r <= 31
    return _u16(0x900F | (r << 4))


def _avr_ldi(rd: int, k: int) -> bytes:
    assert 16 <= rd <= 31 and 0 <= k <= 0xFF
    return _u16(0xE000 | ((k & 0xF0) << 4) | ((rd - 16) << 4) | (k & 0x0F))


def _avr_cpi(rd: int, k: int) -> bytes:
    assert 16 <= rd <= 31 and 0 <= k <= 0xFF
    return _u16(0x3000 | ((k & 0xF0) << 4) | ((rd - 16) << 4) | (k & 0x0F))


def _avr_subi(rd: int, k: int) -> bytes:
    assert 16 <= rd <= 31 and 0 <= k <= 0xFF
    return _u16(0x5000 | ((k & 0xF0) << 4) | ((rd - 16) << 4) | (k & 0x0F))


def _avr_sbci(rd: int, k: int) -> bytes:
    assert 16 <= rd <= 31 and 0 <= k <= 0xFF
    return _u16(0x4000 | ((k & 0xF0) << 4) | ((rd - 16) << 4) | (k & 0x0F))


def _avr_mov(rd: int, rr: int) -> bytes:
    assert 0 <= rd <= 31 and 0 <= rr <= 31
    return _u16(0x2C00 | ((rr & 0x10) << 5) | (rd << 4) | (rr & 0x0F))


def _avr_eor(rd: int, rr: int) -> bytes:
    assert 0 <= rd <= 31 and 0 <= rr <= 31
    return _u16(0x2400 | ((rr & 0x10) << 5) | (rd << 4) | (rr & 0x0F))


def _avr_lds(rd: int, addr: int) -> bytes:
    assert 0 <= rd <= 31 and 0 <= addr <= 0xFFFF
    return struct.pack("<HH", 0x9000 | (rd << 4), addr)


def _avr_sts(addr: int, rr: int) -> bytes:
    assert 0 <= rr <= 31 and 0 <= addr <= 0xFFFF
    return struct.pack("<HH", 0x9200 | (rr << 4), addr)


def _avr_brne(pc: int, target: int) -> bytes:
    k = (target - (pc + 2)) // 2
    assert (target - (pc + 2)) % 2 == 0 and -64 <= k <= 63, (hex(pc), hex(target), k)
    return _u16(0xF401 | ((k & 0x7F) << 3))


def _avr_breq(pc: int, target: int) -> bytes:
    k = (target - (pc + 2)) // 2
    assert (target - (pc + 2)) % 2 == 0 and -64 <= k <= 63, (hex(pc), hex(target), k)
    return _u16(0xF001 | ((k & 0x7F) << 3))


def _avr_rjmp(pc: int, target: int) -> bytes:
    k = (target - (pc + 2)) // 2
    assert (target - (pc + 2)) % 2 == 0 and -2048 <= k <= 2047, (hex(pc), hex(target), k)
    return _u16(0xC000 | (k & 0xFFF))


def _avr_rcall(pc: int, target: int) -> bytes:
    k = (target - (pc + 2)) // 2
    assert (target - (pc + 2)) % 2 == 0 and -2048 <= k <= 2047, (hex(pc), hex(target), k)
    return _u16(0xD000 | (k & 0xFFF))


def _avr_call(target: int) -> bytes:
    assert target % 2 == 0
    waddr = target // 2
    w0 = 0x940E | (((waddr >> 17) & 0x1F) << 4) | ((waddr >> 16) & 1)
    w1 = waddr & 0xFFFF
    return struct.pack("<HH", w0, w1)


def _avr_call_auto(pc: int, target: int) -> bytes:
    """目标在 ±4 KiB 内编码 2B `rcall`，否则编码 4B `call`。"""
    k = (target - (pc + 2)) // 2
    if -2048 <= k <= 2047:
        return _avr_rcall(pc, target)
    return _avr_call(target)


def _avr_jmp(target: int) -> bytes:
    assert target % 2 == 0
    waddr = target // 2
    w0 = 0x940C | (((waddr >> 17) & 0x1F) << 4) | ((waddr >> 16) & 1)
    w1 = waddr & 0xFFFF
    return struct.pack("<HH", w0, w1)


def _avr_andi(rd: int, k: int) -> bytes:
    assert 16 <= rd <= 31 and 0 <= k <= 0xFF
    return _u16(0x7000 | ((k & 0xF0) << 4) | ((rd - 16) << 4) | (k & 0x0F))


def _avr_ori(rd: int, k: int) -> bytes:
    assert 16 <= rd <= 31 and 0 <= k <= 0xFF
    return _u16(0x6000 | ((k & 0xF0) << 4) | ((rd - 16) << 4) | (k & 0x0F))


def _avr_add(rd: int, rr: int) -> bytes:
    assert 0 <= rd <= 31 and 0 <= rr <= 31
    return _u16(0x0C00 | ((rr & 0x10) << 5) | (rd << 4) | (rr & 0x0F))


def _avr_adc(rd: int, rr: int) -> bytes:
    assert 0 <= rd <= 31 and 0 <= rr <= 31
    return _u16(0x1C00 | ((rr & 0x10) << 5) | (rd << 4) | (rr & 0x0F))


def _avr_sub(rd: int, rr: int) -> bytes:
    assert 0 <= rd <= 31 and 0 <= rr <= 31
    return _u16(0x1800 | ((rr & 0x10) << 5) | (rd << 4) | (rr & 0x0F))


def _avr_sbc(rd: int, rr: int) -> bytes:
    assert 0 <= rd <= 31 and 0 <= rr <= 31
    return _u16(0x0800 | ((rr & 0x10) << 5) | (rd << 4) | (rr & 0x0F))


def _avr_and(rd: int, rr: int) -> bytes:
    assert 0 <= rd <= 31 and 0 <= rr <= 31
    return _u16(0x2000 | ((rr & 0x10) << 5) | (rd << 4) | (rr & 0x0F))


def _avr_cp(rd: int, rr: int) -> bytes:
    assert 0 <= rd <= 31 and 0 <= rr <= 31
    return _u16(0x1400 | ((rr & 0x10) << 5) | (rd << 4) | (rr & 0x0F))


def _avr_cpc(rd: int, rr: int) -> bytes:
    assert 0 <= rd <= 31 and 0 <= rr <= 31
    return _u16(0x0400 | ((rr & 0x10) << 5) | (rd << 4) | (rr & 0x0F))


def _avr_movw(rd: int, rr: int) -> bytes:
    assert 0 <= rd <= 30 and rd % 2 == 0 and 0 <= rr <= 30 and rr % 2 == 0
    return _u16(0x0100 | ((rd // 2) << 4) | (rr // 2))


def _avr_inc(rd: int) -> bytes:
    assert 0 <= rd <= 31
    return _u16(0x9403 | (rd << 4))


def _avr_dec(rd: int) -> bytes:
    assert 0 <= rd <= 31
    return _u16(0x940A | (rd << 4))


def _avr_lsr(rd: int) -> bytes:
    assert 0 <= rd <= 31
    return _u16(0x9406 | (rd << 4))


def _avr_lsl(rd: int) -> bytes:
    return _avr_add(rd, rd)


def _avr_rol(rd: int) -> bytes:
    return _avr_adc(rd, rd)


def _avr_sbiw(rd: int, k: int) -> bytes:
    assert rd in (24, 26, 28, 30) and 0 <= k <= 63
    d = (rd - 24) // 2
    return _u16(0x9700 | ((k & 0x30) << 2) | (d << 4) | (k & 0x0F))


def _avr_adiw(rd: int, k: int) -> bytes:
    assert rd in (24, 26, 28, 30) and 0 <= k <= 63
    d = (rd - 24) // 2
    return _u16(0x9600 | ((k & 0x30) << 2) | (d << 4) | (k & 0x0F))


def _avr_ld_x(rd: int) -> bytes:
    assert 0 <= rd <= 31
    return _u16(0x900C | (rd << 4))


def _avr_ld_x_inc(rd: int) -> bytes:
    assert 0 <= rd <= 31
    return _u16(0x900D | (rd << 4))


def _avr_st_x(rr: int) -> bytes:
    assert 0 <= rr <= 31
    return _u16(0x920C | (rr << 4))


def _avr_st_x_inc(rr: int) -> bytes:
    assert 0 <= rr <= 31
    return _u16(0x920D | (rr << 4))


def _avr_st_y(rr: int) -> bytes:
    assert 0 <= rr <= 31
    return _u16(0x8208 | (rr << 4))


def _avr_ld_z_inc(rd: int) -> bytes:
    assert 0 <= rd <= 31
    return _u16(0x9001 | (rd << 4))


def _avr_st_z(rr: int) -> bytes:
    assert 0 <= rr <= 31
    return _u16(0x8200 | (rr << 4))


def _avr_ldd_z(rd: int, q: int = 0) -> bytes:
    assert 0 <= rd <= 31 and 0 <= q <= 63
    return _u16(0x8000 | ((q & 0x20) << 8) | ((q & 0x18) << 7) | (rd << 4) | (q & 7))


def _avr_std_z(rr: int, q: int = 0) -> bytes:
    assert 0 <= rr <= 31 and 0 <= q <= 63
    return _u16(0x8200 | ((q & 0x20) << 8) | ((q & 0x18) << 7) | (rr << 4) | (q & 7))


def _avr_ldd_y(rd: int, q: int = 0) -> bytes:
    assert 0 <= rd <= 31 and 0 <= q <= 63
    return _u16(0x8008 | ((q & 0x20) << 8) | ((q & 0x18) << 7) | (rd << 4) | (q & 7))


def _avr_std_y(rr: int, q: int = 0) -> bytes:
    assert 0 <= rr <= 31 and 0 <= q <= 63
    return _u16(0x8208 | ((q & 0x20) << 8) | ((q & 0x18) << 7) | (rr << 4) | (q & 7))


def _avr_or(rd: int, rr: int) -> bytes:
    assert 0 <= rd <= 31 and 0 <= rr <= 31
    return _u16(0x2800 | ((rr & 0x10) << 5) | (rd << 4) | (rr & 0x0F))


def _avr_com(rd: int) -> bytes:
    assert 0 <= rd <= 31
    return _u16(0x9400 | (rd << 4))


def _avr_in(rd: int, a: int) -> bytes:
    assert 0 <= rd <= 31 and 0 <= a <= 63
    return _u16(0xB000 | ((a & 0x30) << 5) | (rd << 4) | (a & 0x0F))


def _avr_out(a: int, rr: int) -> bytes:
    assert 0 <= rr <= 31 and 0 <= a <= 63
    return _u16(0xB800 | ((a & 0x30) << 5) | (rr << 4) | (a & 0x0F))


def _avr_lpm_z_inc(rd: int) -> bytes:
    assert 0 <= rd <= 31
    return _u16(0x9005 | (rd << 4))


def _avr_lpm_z(rd: int) -> bytes:
    assert 0 <= rd <= 31
    return _u16(0x9004 | (rd << 4))


def _avr_sbrc(rr: int, b: int) -> bytes:
    assert 0 <= rr <= 31 and 0 <= b <= 7
    return _u16(0xFC00 | (rr << 4) | b)


def _avr_sbrs(rr: int, b: int) -> bytes:
    assert 0 <= rr <= 31 and 0 <= b <= 7
    return _u16(0xFE00 | (rr << 4) | b)


def _avr_brcc(pc: int, target: int) -> bytes:
    k = (target - (pc + 2)) // 2
    assert (target - (pc + 2)) % 2 == 0 and -64 <= k <= 63, (hex(pc), hex(target), k)
    return _u16(0xF400 | ((k & 0x7F) << 3))


def _avr_brcs(pc: int, target: int) -> bytes:
    k = (target - (pc + 2)) // 2
    assert (target - (pc + 2)) % 2 == 0 and -64 <= k <= 63, (hex(pc), hex(target), k)
    return _u16(0xF000 | ((k & 0x7F) << 3))


class _AvrAsm:
    """轻量两趟 AVR 相对标签汇编器（保证所有分支与常量表地址 0 手工偏移错误）。"""

    def __init__(self, base_pc: int):
        self.base_pc = base_pc
        self.ops: list[tuple] = []
        self.labels: dict[str, int] = {}
        self.pc = base_pc

    def label(self, name: str) -> None:
        assert name not in self.labels, f"duplicate label {name}"
        self.labels[name] = self.pc

    def emit(self, raw: bytes) -> None:
        assert len(raw) % 2 == 0
        self.ops.append(("raw", self.pc, raw))
        self.pc += len(raw)

    def _br(self, kind: str, target: str | int) -> None:
        self.ops.append((kind, self.pc, target))
        self.pc += 2

    def breq(self, t: str | int) -> None: self._br("breq", t)
    def brne(self, t: str | int) -> None: self._br("brne", t)
    def brcs(self, t: str | int) -> None: self._br("brcs", t)
    def brcc(self, t: str | int) -> None: self._br("brcc", t)
    def rjmp(self, t: str | int) -> None: self._br("rjmp", t)
    def rcall(self, t: str | int) -> None: self._br("rcall", t)

    def link(self) -> bytes:
        out = bytearray()
        for op in self.ops:
            kind = op[0]
            if kind == "raw":
                out += op[2]
            else:
                pc, t = op[1], op[2]
                tgt = self.labels[t] if isinstance(t, str) else t
                fn = {
                    "breq": _avr_breq,
                    "brne": _avr_brne,
                    "brcs": _avr_brcs,
                    "brcc": _avr_brcc,
                    "rjmp": _avr_rjmp,
                    "rcall": _avr_rcall,
                }[kind]
                out += fn(pc, tgt)
        assert len(out) == self.pc - self.base_pc
        return bytes(out)


# ---------------------------------------------------------------------------
# DEVICE 元数据工厂
# ---------------------------------------------------------------------------
def make_device_info(spec: dict) -> dict:
    """按 keypatch/INTERFACE.md 构造标准 DEVICE 字典（container_builtin=True，保留 `.fri`）。"""
    dev_id = spec["id"]
    model = spec["model"]
    ver = spec["firmware_version"]
    fname = spec["filename"]
    stem, ext = os.path.splitext(fname)
    ext = ext or ".fri"
    safe_stem = stem.replace(" ", "_")

    mode = spec["mode"]
    flag_addr = spec["flag_addr"]
    if mode == "cfn":
        sw = spec["switch_label"]
        on_val = spec["key_on_val"]
        if spec["kind"] == "flash":
            fe = spec.get("flash_ext")
            if fe:
                n_orig = fe["cfn_count_orig"]
                has_opt = bool(fe.get("opt_ram"))
                n_new = n_orig + (2 if has_opt else 1)
                opt_tip = (
                    "；新增独立 C.Fn OPT 项（OFF/ON），开启后切换无线模式自动跳过光控发射与光控接收，直接循环 普通/2.4G TX/2.4G RX"
                    if has_opt else ""
                )
                txrx_txt = "MASTER->TX / SLAVE->RX" if not spec["power_spec"]["is_ad600"] else "SLAVE->RX"
                ar_tip = (
                    "；KEY 选框内置独立抗重放档 (OFF/ON/AR)：开启 AR 后激活 12B SPECK-64/128 滚动码 + 32-bit MAC + 4096 滑动窗 + KeeLoq 双帧重同步 + CC2500 硬件白化 + 8B 前导 + 密钥频偏 + PKTLEN=12 防盲闪，检测到重放显示 [ATK] 告警"
                    if spec.get("ar_ext") else ""
                )
                usage = {
                    "on": "C.Fn 菜单新增独立 KEY 项设为 ON（私有密钥）或 AR（抗重放保护）",
                    "tip": (
                        f"原厂 C.Fn LIGHT 100% 完整保留不劫持；C.Fn 扩展为 {n_new} 项，"
                        f"新增独立 KEY 项（OFF/ON/AR，改值即时重设 SYNC 并写入 EEPROM Page 1[0]）{opt_tip}{ar_tip}；"
                        f"无线 ID (OFF, 01..99) 完整保留；2.4G 群组扩展至 16 组 (A..F, 0..9)；"
                        f"全发火路径（机顶 M + 2.4G RX + S1/S2）支持 1/1024..1/1..1.1/1 及 RF 0xFE；"
                        f"版本显示 Ver 9.1.2，{txrx_txt}"
                    ),
                    "toggle": "C.Fn 菜单 KEY 在 OFF(原厂) / ON(私有密钥) / AR(抗重放) 之间循环切换并即时生效",
                    "on_state": "ON: SYNC=KEY^(ID&0x7F) 4B 兼容帧，主屏显示 [KEY]；AR: 12B SPECK-64/128 滚动码 + 硬件白化 + 8B 前导 + 密钥频偏，主屏显示 [AR]（重放触发 [ATK]）",
                    "off_state": "恢复原厂公式 50024/(ID+1) 及原厂射频参数，原厂 LIGHT / CH / ID 完整保留",
                    "indicator": "C.Fn 菜单独立 KEY=OFF/ON/AR；主屏 [KEY]/[AR]/[ATK] 反白徽标；版本显示 Ver 9.1.2",
                    "side_effect": "无（原厂 LIGHT 等全部出厂 C.Fn 项 100% 保留，新增设置独立持久化于 EEPROM Page 1）",
                    "persistence": "是（独立 EEPROM Page 1 持久化 KEY/16组" + ("/OPT" if has_opt else "") + "，断电保持，恢复出厂同步复位）",
                }
                notes = (
                    f"G1 .fri 容器原位补丁（ATxmega AVR）：100% 保留原厂 LIGHT，C.Fn 扩展为 {n_new} 项"
                    f"（独立 KEY[OFF/ON/AR] SRAM 0x{flag_addr:04X}"
                    + (f" + 独立 OPT 光控跳过开关 SRAM 0x{fe['opt_ram']:04X}" if has_opt else "")
                    + f"）+ 16 组扩展 (A..F=0x0A..0x0F, 0..9=0x00..0x09, ALL=0x50)"
                    + f" + 全发火路径 1/1024 & 途径A 1.1/1 (含 RF 0xFE，绝不改 330V 充电电压)"
                    + (f" + 三层纵深抗重放 (AVR SPECK-64/128 12B 滚动码+MAC+白化+8B前导+频偏)" if spec.get("ar_ext") else "")
                    + f" + Ver 9.1.2 + {txrx_txt}；输出保持原厂 .fri 格式。"
                )
            elif on_val == 2:
                usage = {
                    "on": "C.Fn LIGHT -> ON（值 2）",
                    "tip": "12sec / OFF（值 0/1）为原厂普通模式，改值即时生效并写入 EEPROM 掉电保存；CH/ID 完全保留原厂含义",
                    "toggle": "C.Fn 菜单 LIGHT 设为 ON 开启，设为 12sec/OFF 关闭（改值即时生效）",
                    "on_state": "CC2500 同步字切换为私有 KEY，仅响应同密钥引闪器",
                    "off_state": "恢复原厂公式 50024/(ID+1)",
                    "indicator": "C.Fn 菜单 LIGHT=ON",
                    "side_effect": "LCD 背光固定走原厂 12sec 自动息屏档",
                    "persistence": "是（随原厂 EEPROM 参数自动保存）",
                }
                notes = (
                    f"G1 .fri 容器原位补丁（ATxmega AVR）：复用 C.Fn LIGHT（SRAM 0x{flag_addr:04X}，"
                    f"{sw}[{on_val}] -> SYNC=私有 KEY，其余 -> 50024/(ID+1)）+ 2 处即时生效门 + 背光读者屏蔽"
                    + (" + 佳能热靴同步保护" if any(m["kind"] == "protect" for m in spec["masks"]) else "")
                    + "；输出保持原厂 .fri 容器格式（长度不变、MD5/IHEX 重算）。"
                )
            else:
                usage = {
                    "on": "C.Fn LIGHT -> OFF（值 1）",
                    "tip": "ON（出厂默认，值 2）/ 12sec（值 0）均为原厂普通模式，改值即时生效并写入 EEPROM；CH/ID 完全保留原厂含义",
                    "toggle": "C.Fn 菜单 LIGHT 设为 OFF 开启，设为 ON/12sec 关闭（改值即时生效）",
                    "on_state": "CC2500 同步字切换为私有 KEY，仅响应同密钥引闪器",
                    "off_state": "恢复原厂公式 50024/(ID+1)",
                    "indicator": "C.Fn 菜单 LIGHT=OFF",
                    "side_effect": "LCD 背光固定维持原厂常亮 ON 档",
                    "persistence": "是（随原厂 EEPROM 参数自动保存）",
                }
                notes = (
                    f"G1 .fri 容器原位补丁（ATxmega AVR）：复用 C.Fn LIGHT（SRAM 0x{flag_addr:04X}，"
                    f"{sw}[{on_val}] -> SYNC=私有 KEY，其余 -> 50024/(ID+1)）+ 2 处即时生效门 + 背光读者屏蔽"
                    + (" + 佳能热靴同步保护" if any(m["kind"] == "protect" for m in spec["masks"]) else "")
                    + "；输出保持原厂 .fri 容器格式（长度不变、MD5/IHEX 重算）。"
                )
        else:  # X1T trigger
            xe = spec.get("x1t_ext")
            if xe:
                n_orig = xe["cfn_count_orig"]
                k_idx = n_orig
                g_idx = n_orig + 1
                has_ar = bool(spec.get("ar_ext"))
                ar_key_txt = "--/On/Ar (OFF/ON/抗重放)" if has_ar else "--/On"
                usage = {
                    "on": f"C.Fn-{k_idx:02d} (KEY) 设为 On（值 1，普通私有密钥）或 Ar（值 2，抗重放模式）" if has_ar else f"C.Fn-{k_idx:02d} (KEY) 设为 On（值 1）",
                    "tip": (
                        f"原厂 C.Fn BEEP 100% 完整保留；新增独立 C.Fn-{k_idx:02d} (KEY: {ar_key_txt}) 开关私有密钥并即时生效，"
                        f"新增独立 C.Fn-{g_idx:02d} (GR: -A..-F/-0..-9) 扩展 16 组发射（ALL=0x50 不变）；"
                        f"功率挡位与 2.4G 发射全面解锁至 1/1024(0x64)..1/512(0x5A)..1/1(0x00)..1.1/1(0xFE)（屏幕显示 1/51、1/10、1/11）；"
                        f"无线 ID (C.Fn-{spec['id_idx']:02d}, 00..99) 完整保留；版本显示 9.1"
                    ),
                    "toggle": (
                        f"C.Fn-{k_idx:02d} 设为 -- 恢复原厂 50024/(ID+1)，设为 On 开启私有 KEY，设为 Ar 开启三层抗重放（改值即时生效）"
                        if has_ar else
                        f"C.Fn-{k_idx:02d} 设为 On 开启私有 KEY，设为 -- 恢复原厂 50024/(ID+1)（改值即时生效）"
                    ),
                    "on_state": (
                        "ON(1): CC2500 同步字切换为私有 KEY^(ID&0x7F)；AR(2): 在私有 SYNC 基础上启用 CC2500 数据白化 + 8B 前导(512us>403.2us) + 密钥 ISM 频偏 + 12B SPECK-64/128 滚动码与 32-bit MAC 认证帧"
                        if has_ar else
                        "CC2500 同步字切换为私有 KEY^(ID&0x7F)，仅触发同密钥闪光灯"
                    ),
                    "off_state": "恢复原厂公式 50024/(ID+1)，原厂 BEEP / CH / ID 完整保留",
                    "indicator": f"C.Fn-{k_idx:02d} 显示 --/On/Ar；C.Fn-{g_idx:02d} 显示起始组 -A..-F/-0..-9；版本显示 9.1" if has_ar else f"C.Fn-{k_idx:02d} 显示 On/--；C.Fn-{g_idx:02d} 显示起始组 -A..-F/-0..-9；版本显示 9.1",
                    "side_effect": "无（原厂 BEEP 等全部出厂 C.Fn 项 100% 保留，KEY 与 GR 独立存放在 EEPROM Page 1）",
                    "persistence": "是（自动持久化于独立 EEPROM Page 1 槽位 [0]/[1]，断电重启保持，恢复出厂同步清零）",
                }
                notes = (
                    f"G1 .fri 容器原位补丁（ATxmega AVR）：保留原厂 BEEP，C.Fn 扩展为 {n_orig + 2} 项 —— "
                    f"独立 C.Fn-{k_idx:02d} (KEY: {ar_key_txt}, SRAM 0x{xe['key_ram']:04X}, EEPROM Page1[0]) + "
                    f"独立 C.Fn-{g_idx:02d} (16 组起始偏移 A..F/0..9, SRAM 0x{xe['gr_ram']:04X}, EEPROM Page1[1], "
                    f"2.4G 0xA9 线协议 0x0A..0x0F / 0x00..0x09 / ALL 0x50) + "
                    f"功率全解锁 1/1024(0x64)..1/1(0x00)..1.1/1(0xFE)（单组与 ALL 同步支持 + 段码屏 1/51, 1/10, 1/11）"
                    + (" + 三层纵深抗重放 (AVR SPECK-64/128 12B 滚动码+MAC+白化+8B前导+频偏+SFTX 600us PA保护)" if has_ar else "")
                    + " + 版本显示 9.1；输出保持原厂 .fri 格式。"
                )
            else:
                usage = {
                    "on": f"{sw}（值 1）",
                    "tip": f"{sw.split('=')[0]}=OFF（出厂默认，值 0）为原厂普通模式，改值即时生效并写入 EEPROM；CH/ID 完全保留原厂含义",
                    "toggle": f"C.Fn 菜单 {sw} 开启私有密钥，设为 OFF 恢复原厂普通模式（改值即时生效）",
                    "on_state": "CC2500 同步字切换为私有 KEY，仅触发同密钥闪光灯",
                    "off_state": "恢复原厂公式 50024/(ID+1)",
                    "indicator": f"C.Fn 菜单 {sw}",
                    "side_effect": "屏蔽该项向远端灯发送蜂鸣器开关指令（蜂鸣器状态保持原样）",
                    "persistence": "是（随原厂 EEPROM 参数自动保存）",
                }
                notes = (
                    f"G1 .fri 容器原位补丁（ATxmega AVR）：复用 {sw}（SRAM 0x{flag_addr:04X}，"
                    f"ON[1] -> SYNC=私有 KEY，OFF[0] -> 50024/(ID+1)）+ 即时生效门 + 远端蜂鸣器读者屏蔽；"
                    f"输出保持原厂 .fri 容器格式（长度不变、MD5/IHEX 重算）。"
                )
    else:  # x1r_combo
        has_ar = bool(spec.get("ar_ext"))
        usage = {
            "on": (
                "开机运行后同时按 CH + GR 组合键循环切换三态：OFF(0, 原厂) -> ON(1, 私有密钥) -> AR(2, 物理层抗重放) -> OFF（背光点亮确认）"
                if has_ar else
                "开机运行后同时按 CH + GR 组合键切换私有密钥开/关（背光点亮确认）"
            ),
            "tip": (
                "开机按住 CH+GR 进入无线 ID(00..99) 设定（按 TEST 即时保存并生效或重启生效）；"
                "运行期同时按 CH+GR 循环切换 OFF(0)/ON(1)/AR(2 抗重放) 并自动写入 EEPROM[6]；"
                "因 X1R 仅 14KB Flash，AR(2) 采用物理层抗重放档位（CC2500 数据白化 + 8B 前导 512us>403.2us + 密钥 ISM 频偏）；"
                "GR 键支持全部 16 组 (A..F, 0..9)；版本显示 U91 (9.1)"
                if has_ar else
                "开机按住 CH+GR 进入无线 ID(00..99) 设定（按 TEST 即时保存并生效或重启生效）；运行期同时按 CH+GR 切换私有密钥并自动写入 EEPROM[6]；GR 键支持全部 16 组 (A..F, 0..9)；版本显示 U91 (9.1)"
            ),
            "toggle": (
                "运行期同时按 CH + GR 在 OFF(0) -> ON(1) -> AR(2, 抗重放) -> OFF(0) 之间循环切换并即时生效"
                if has_ar else
                "运行期同时按 CH + GR 在私有 KEY 与原厂 50024/(ID+1) 之间切换并即时生效"
            ),
            "on_state": (
                "ON(1): CC2500 同步字切换为私有 KEY^(ID&0x7F)；AR(2, 物理层抗重放): 在私有 SYNC 基础上启用 CC2500 数据白化(PKTCTRL0=0x40) + 8B 前导(MDMCFG1=0x42, >403.2us) + 密钥 ISM 频偏"
                if has_ar else
                "CC2500 同步字切换为私有 KEY^(ID&0x7F)，仅接收同密钥引闪器信号"
            ),
            "off_state": "恢复原厂公式 50024/(ID+1) 与原厂 CC2500 物理层参数，CH/GR(16组)/ID(00..99) 完整保留",
            "indicator": "切换时背光点亮提示，状态持久化于 EEPROM[6] (0=OFF, 1=ON, 2=AR)；按住 GR 开机显示版本 U91 (9.1)" if has_ar else "切换时背光点亮提示，状态持久化于 EEPROM[6]；按住 GR 开机显示版本 U91 (9.1)",
            "side_effect": "无（不占用 CH / GR / ID 任何挡位；受 14KB Flash 限制，AR 档为物理层抗重放，不含 12B SPECK 滚动码）" if has_ar else "无（不占用 CH / GR / ID 任何挡位）",
            "persistence": "是（自动写入独立 EEPROM 槽位 [6]，断电重启保持）",
        }
        notes = (
            f"G1 .fri 容器原位补丁（ATxmega AVR）：运行期 CH+GR 组合键三态密钥开关 OFF(0)/ON(1)/AR(2)（SRAM 0x{flag_addr:04X} + EEPROM[6] 持久化）"
            + (" + 物理层抗重放档位（CC2500 白化 + 8B 前导 512us>403.2us + 密钥 ISM 频偏，因 14KB Flash 限制不含 12B SPECK 滚动码）" if has_ar else "")
            + f" + 16 组扩展（A..F / 0..9，线协议 0x0A..0x0F / 0x00..0x09 / ALL 0x50）"
            + f" + 无线 ID (00..99, 按 TEST 即时保存生效) + 版本显示 9.1 (U91)；输出保持原厂 .fri 容器格式。"
        )

    info = {
        "id": dev_id,
        "name": spec["name"],
        "kind": spec["kind"],
        "model": model,
        "firmware_version": ver,
        "image": f"devices/{dev_id}/firmware/{fname}",
        "base": 0x00000000,
        "sha256": spec["fri_sha256"],
        "out_name": f"{safe_stem}_key{{key:04X}}{ext}",
        "container_builtin": True,
        "notes": notes,
        "usage": usage,
    }
    if dev_id == "ad600m":
        warn = (
            "高危变砖警告：2021 年后改版主板的 AD600BM / AD600M 已改用 Godox G3（STM32F0，.bin 固件）刷写。"
            "若 Godox G1 无法识别你的设备（仅 G3 显示「设备已连接」），切勿刷入本 G1 (.fri) 固件！"
            "请改选本工坊的「Godox AD600BM (G3)」(ad600bm_g3 / AD600BM_V1.3.bin) 专用补丁，并通过内置 G3 刷机台刷入。"
            "本 .fri 补丁仅限 Godox G1 可正常识别的老主板。"
        )
        info["danger_warning"] = warn
        info["notes"] = "【高危警告：仅限 G1 老主板，G3 新主板请改选 AD600BM (G3)】" + notes
    elif dev_id == "v860iin":
        info["danger_warning"] = (
            "主板版本提示：本 .fri 补丁仅适用于 Godox G1 老主板（ATxmega）。"
            "若你的 V860II-N 为 G3 新主板（STM32F0 / V2.0 .bin 固件），请改选「Godox V860II-N (G3)」(v860iin_g3)，切勿跨代混刷。"
        )
    elif dev_id == "ad600":
        info["danger_warning"] = (
            "刷写前请务必确认 Godox G1 能正常识别设备；若 G1 无法识别（仅 G3 连接），请勿强行刷写。"
        )
    if spec["kind"] == "flash":
        info["options"] = [
            {
                "id": "unlock_1024",
                "label": "解锁 1/1024 超低功率",
                "type": "bool",
                "default": True,
                "filename_tag": {False: "no1024"},
                "desc": "扩展 M/Slave/Master 挡位至 1/1024（对齐原厂 TTL 实验室微秒脉宽），点阵屏清晰显示 1/1024 与 1/512，同步扩展 2.4G/EEPROM 映射",
            },
            {
                "id": "overdrive_11",
                "label": "途径A 安全满放 1.1/1",
                "type": "bool",
                "default": True,
                "filename_tag": {False: "no11"},
                "desc": "绝不修改 330V 电容充电目标电压；通过独立 OD11_FLAG 严格维持 1/2+0.7 <-> 1/1(原厂脉宽) <-> 1.1/1(8500us 安全满放)",
            },
            {
                "id": "ui_redesign",
                "label": "主屏 [KEY]/[AR]/[ATK] 指示标",
                "type": "bool",
                "default": True,
                "filename_tag": {False: "noui"},
                "desc": "KEY ON/AR/重放告警时在主界面空白区域绘制反白圆角 [KEY]/[AR]/[ATK] 指示；KEY OFF 与菜单界面完全保持原厂显示",
            },
            dict(antireplay.ANTI_REPLAY_OPTION),
        ]
    elif spec.get("x1t_ext"):
        tx_opt = {
            "id": antireplay.TX_ID_OPTION["id"],
            "type": "enum",
            "choices": ["0", "1", "2", "3"],
            "default": "0",
            "label": antireplay.TX_ID_OPTION["label"],
            "description": antireplay.TX_ID_OPTION["description"],
        }
        info["options"] = [
            dict(antireplay.ANTI_REPLAY_OPTION),
            tx_opt,
        ]
    else:
        info["options"] = [
            dict(antireplay.ANTI_REPLAY_OPTION),
        ]
    return info


# ---------------------------------------------------------------------------
# 补丁体构造：AVR rf_set_id(uint8_t id) 与 X1R 组合键代码洞
# ---------------------------------------------------------------------------
def build_sync_function(spec: dict, key: int) -> bytes:
    """原位构造 ATxmega AVR 同步字函数体，严格填充至 [sync_fn .. sync_end)。

    布局::

        push r28                     ; 2B
        lds  r25, FLAG_ADDR          ; 4B (r25 本函数原厂已覆盖，零额外破坏)
        cpi  r25, KEY_ON_VAL         ; 2B
        brne normal                  ; 2B
        ldi  r22, key & 0xFF         ; 2B (SYNC0 基值)
        eor  r22, r24                ; 2B (SYNC0 = lo(KEY) ^ ID，r24=0..99)
        ldi  r23, key >> 8           ; 2B (SYNC1 = hi(KEY))
        rjmp write_sync              ; 2B
    normal:
        mov  r22, r24                ; 2B
        ldi  r23, 0x00               ; 2B
        subi r22, 0xFF               ; 2B (id + 1)
        sbci r23, 0xFF               ; 2B
        ldi  r24, 0x68               ; 2B (50024 lo)
        ldi  r25, 0xC3               ; 2B (50024 hi)
        rcall/call __udivmodhi4      ; 2B/4B -> quotient in r23:r22
    write_sync:
        mov  r28, r22                ; 2B save SYNC0
        mov  r22, r23                ; 2B SYNC1 -> r22
        ldi  r24, 0x04               ; 2B reg 4 (SYNC1)
        rcall/call CC2500_WriteReg   ; 2B/4B
        mov  r22, r28                ; 2B SYNC0 -> r22
        ldi  r24, 0x05               ; 2B reg 5 (SYNC0)
        rcall/call CC2500_WriteReg   ; 2B/4B
        pop  r28                     ; 2B
        ret                          ; 2B
        [nop padding to sync_end]
    """
    key = common.validate_key(key)
    sync_fn = spec["sync_fn"]
    sync_end = spec["sync_end"]
    max_len = sync_end - sync_fn
    flag_addr = spec["flag_addr"]
    key_on_val = spec["key_on_val"]

    # 先算 normal 块长度以精确定位 write_sync 标签
    # 头部：push(2) + lds(4) + cpi(2) + brne(2) + ldi(2) + eor(2) + ldi(2) + rjmp(2) = 18 B
    normal_addr = sync_fn + 18
    div_call_addr = normal_addr + 12  # mov+ldi+subi+sbci+ldi+ldi = 12 B
    div_insn = _avr_call_auto(div_call_addr, spec["div_fn"])
    write_sync_addr = div_call_addr + len(div_insn)

    code = bytearray()
    code += _avr_push(28)
    code += _avr_lds(25, flag_addr)
    code += _avr_cpi(25, key_on_val)
    code += _avr_brne(sync_fn + len(code), normal_addr)
    code += _avr_ldi(22, key & 0xFF)
    code += _avr_eor(22, 24)
    code += _avr_ldi(23, (key >> 8) & 0xFF)
    code += _avr_rjmp(sync_fn + len(code), write_sync_addr)
    assert sync_fn + len(code) == normal_addr

    code += _avr_mov(22, 24)
    code += _avr_ldi(23, 0x00)
    code += _avr_subi(22, 0xFF)
    code += _avr_sbci(23, 0xFF)
    code += _avr_ldi(24, common.ID_NUMERATOR & 0xFF)
    code += _avr_ldi(25, (common.ID_NUMERATOR >> 8) & 0xFF)
    code += div_insn
    assert sync_fn + len(code) == write_sync_addr

    code += _avr_mov(28, 22)
    code += _avr_mov(22, 23)
    code += _avr_ldi(24, 0x04)
    code += _avr_call_auto(sync_fn + len(code), spec["write_reg_fn"])
    code += _avr_mov(22, 28)
    code += _avr_ldi(24, 0x05)
    code += _avr_call_auto(sync_fn + len(code), spec["write_reg_fn"])
    code += _avr_pop(28)
    code += _avr_ret()

    assert len(code) <= max_len, (spec["id"], len(code), max_len)
    while len(code) < max_len:
        code += _avr_nop()
    return bytes(code)


def build_x1r_cave(spec: dict, use_ar: bool = False) -> tuple[bytes, int, int]:
    """构造 X1R 原位代码洞（复用 dup_reset 空间），返回 (blob, boot_load_addr, btn_combo_addr)。"""
    dup_reset = spec["dup_reset"]
    dup_len = spec["dup_reset_len"]
    orig_reset = spec["orig_reset"]
    flag_addr = spec["flag_addr"]
    id_addr = spec["id_addr"]
    slot = spec["eep_slot"]

    code = bytearray()
    # +00: dup_reset 原入口直接跳转至等价的 orig_reset（完全保持原厂行为）
    code += _avr_rjmp(dup_reset, orig_reset)

    # Entry 1: cave_boot_load —— 读取 EEPROM[6] 到 RAM[flag_addr]（AR 模式放行 0/1/2，否则放行 0/1）
    boot_load_addr = dup_reset + len(code)
    code += _avr_ldi(22, slot)
    code += _avr_ldi(24, 0x00)
    code += _avr_call_auto(dup_reset + len(code), spec["eep_read_fn"])
    if use_ar:
        code += _avr_cpi(24, 0x03)
        brcs_pc = dup_reset + len(code)
        code += _avr_brcs(brcs_pc, brcs_pc + 4)
    else:
        code += _avr_cpi(24, 0x01)
        breq_pc = dup_reset + len(code)
        code += _avr_breq(breq_pc, breq_pc + 4)
    code += _avr_ldi(24, 0x00)
    code += _avr_sts(flag_addr, 24)
    code += _avr_ret()

    # Entry 2: cave_btn_combo —— 运行期同时按 CH+GR (r28 == 0x0C) 切换密钥并持久化
    btn_combo_addr = dup_reset + len(code)
    # 先构造 body（cpi 2 + brne 2 + body + rjmp_exit 2），确定 done_exit 偏移
    body = bytearray()
    body_start = btn_combo_addr + 4
    body += _avr_lds(20, flag_addr)
    if use_ar:
        body += _avr_inc(20)
        body += _avr_cpi(20, 0x03)
        brcs_pc2 = body_start + len(body)
        body += _avr_brcs(brcs_pc2, brcs_pc2 + 4)
        body += _avr_ldi(20, 0x00)
    else:
        body += _avr_ldi(24, 0x01)
        body += _avr_eor(20, 24)
    body += _avr_sts(flag_addr, 20)
    body += _avr_ldi(22, slot)
    body += _avr_ldi(24, 0x00)
    body += _avr_call_auto(body_start + len(body), spec["eep_write_fn"])
    body += _avr_lds(24, id_addr)
    body += _avr_call_auto(body_start + len(body), spec["sync_fn"])
    body += _avr_call_auto(body_start + len(body), spec["bl_on_fn"])
    body += _avr_ldi(24, 0x01)
    body += _avr_sts(spec["bl_flag_addr"], 24)

    done_exit_addr = body_start + len(body)
    code += _avr_cpi(28, 0x0C)
    code += _avr_brne(btn_combo_addr + 2, done_exit_addr)
    code += body
    assert dup_reset + len(code) == done_exit_addr
    code += _avr_rjmp(done_exit_addr, spec["btn_exit"])

    assert len(code) <= dup_len, (spec["id"], len(code), dup_len)
    while len(code) < dup_len:
        code += _avr_nop()
    return bytes(code), boot_load_addr, btn_combo_addr


# 反白圆角 [KEY] / [AR] / [ATK] 徽标点阵（23 列 × 8 行，按高 X -> 低 X 即内存正序排列，+1B 偶对齐）
_KEY_BADGE_RTL = bytes([
    0x7E, 0xFF, 0xFF, 0x9F, 0xEF, 0xF1, 0xEF, 0x9F,
    0xFF, 0xFF, 0xBD, 0xAD, 0xAD, 0x81, 0xFF, 0xFF,
    0xBD, 0xDB, 0xE7, 0x81, 0xFF, 0xFF, 0x7E, 0x00,
])
_AR_BADGE_RTL = bytes([
    0x7E, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xCD, 0xBB,
    0xB7, 0x81, 0xFF, 0xFF, 0xFF, 0xC1, 0xB7, 0xB7,
    0xC1, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x7E, 0x00,
])
_ATK_BADGE_RTL = bytes([
    0x7E, 0xFF, 0xFF, 0xBD, 0xDB, 0xE7, 0x81, 0xFF,
    0xFF, 0xBF, 0xBF, 0x81, 0xBF, 0xBF, 0xFF, 0xFF,
    0xC1, 0xB7, 0xB7, 0xC1, 0xFF, 0xFF, 0x7E, 0x00,
])


def _avr_st_z_inc(rr: int) -> bytes:
    assert 0 <= rr <= 31
    return _u16(0x9201 | (rr << 4))


def _avr_mul(rd: int, rr: int) -> bytes:
    assert 0 <= rd <= 31 and 0 <= rr <= 31
    return _u16(0x9C00 | ((rr & 0x10) << 5) | (rd << 4) | (rr & 0x0F))


def _avr_lo8(val: int) -> int:
    return val & 0xFF


def _avr_hi8(val: int) -> int:
    return (val >> 8) & 0xFF


def _avr_neg16(addr: int) -> tuple[int, int]:
    neg = (0x10000 - (addr & 0xFFFF)) & 0xFFFF
    return neg & 0xFF, (neg >> 8) & 0xFF


class _CavePool:
    """多代码洞非重叠分配器：基于已替换的死函数区间按序切块，精确保留 orig 切片用于逆还原与校验。

    入口型代码洞（p2i/dial_up/dial_dn/enc_eep/dec_eep/spd/fec_up/fec_dn）初始为 locked=True，
    禁止普通 alloc_fixed/alloc_code 在 alloc_at 植入入口替换代码之前侵占其头部！
    """

    def __init__(self, spec: dict, use_dial: bool, use_eep: bool):
        ps = spec.get("power_spec")
        # regions: list of [start, cur, end, full_orig_bytes, tag, locked]
        self.regions: list[list] = []
        if ps:
            p2i_s, p2i_e = ps["p2i_addr"], ps["p2i_end"]
            p2i_orig = bytes.fromhex(ps["p2i_orig_hex"])
            assert len(p2i_orig) == p2i_e - p2i_s
            self.regions.append([p2i_s, p2i_s, p2i_e, p2i_orig, "p2i", True])
            if use_dial:
                for tag in ("dial_up", "dial_dn"):
                    d_inf = ps[tag]
                    orig = bytes.fromhex(d_inf["orig_hex"])
                    assert len(orig) == d_inf["end"] - d_inf["start"]
                    self.regions.append([d_inf["start"], d_inf["start"], d_inf["end"], orig, tag, True])
            if use_eep:
                if ps.get("enc_eep"):
                    ei = ps["enc_eep"]
                    orig = bytes.fromhex(ei["orig_hex"])
                    assert len(orig) == ei["end"] - ei["start"]
                    self.regions.append([ei["start"], ei["start"], ei["end"], orig, "enc_eep", True])
                di = ps["dec_eep"]
                orig = bytes.fromhex(di["orig_hex"])
                assert len(orig) == di["end"] - di["start"]
                self.regions.append([di["start"], di["start"], di["end"], orig, "dec_eep", True])
        fe = spec.get("flash_ext")
        if fe and use_dial and fe.get("sw_cave"):
            sc = fe["sw_cave"]
            orig = bytes.fromhex(sc["orig_hex"])
            assert len(orig) == sc["end"] - sc["start"]
            self.regions.append([sc["start"], sc["start"], sc["end"], orig, "sw_cave", False])
        if fe and fe.get("extra_caves"):
            for idx_ec, ec in enumerate(fe["extra_caves"]):
                orig = bytes.fromhex(ec["orig_hex"])
                assert len(orig) == ec["end"] - ec["start"]
                self.regions.append([ec["start"], ec["start"], ec["end"], orig, f"ec_{idx_ec}", False])
        if fe and fe.get("spd_body_start"):
            sb_s, sb_e = fe["spd_body_start"], fe["spd_done"]
            sb_orig = bytes.fromhex(fe["spd_body_orig"])
            assert len(sb_orig) == sb_e - sb_s
            self.regions.append([sb_s, sb_s, sb_e, sb_orig, "spd", True])
        if fe and fe.get("fec_up_cave"):
            fu = fe["fec_up_cave"]
            fu_orig = bytes.fromhex(fu["orig_hex"])
            assert len(fu_orig) == fu["end"] - fu["start"]
            self.regions.append([fu["start"], fu["start"], fu["end"], fu_orig, "fec_up", True])
        if fe and fe.get("fec_dn_cave"):
            fd = fe["fec_dn_cave"]
            fd_orig = bytes.fromhex(fd["orig_hex"])
            assert len(fd_orig) == fd["end"] - fd["start"]
            self.regions.append([fd["start"], fd["start"], fd["end"], fd_orig, "fec_dn", True])
        if fe:
            for ctag in ("multi_up_cave", "multi_dn_cave", "fec_ram_up_cave", "fec_ram_dn_cave",
                         "cc_init_cave", "idx2pwr_cave"):
                if fe.get(ctag):
                    ci = fe[ctag]
                    ci_orig = bytes.fromhex(ci["orig_hex"])
                    assert len(ci_orig) == ci["end"] - ci["start"], (ctag, len(ci_orig), ci["end"] - ci["start"])
                    self.regions.append([ci["start"], ci["start"], ci["end"], ci_orig, ctag, True])
        ar = spec.get("ar_ext")
        if ar and ar.get("caves"):
            for idx_ac, ac in enumerate(ar["caves"]):
                orig = bytes.fromhex(ac["orig_hex"])
                assert len(orig) == ac["end"] - ac["start"]
                self.regions.append([ac["start"], ac["start"], ac["end"], orig, f"ar_{idx_ac}", False])
        if ar and ar.get("cc_init_cave"):
            ci = ar["cc_init_cave"]
            ci_orig = bytes.fromhex(ci["orig_hex"])
            assert len(ci_orig) == ci["end"] - ci["start"], (len(ci_orig), ci["end"] - ci["start"])
            self.regions.append([ci["start"], ci["start"], ci["end"], ci_orig, "cc_init_cave", True])
        self.allocs: list[tuple[int, bytes, bytes, str]] = []

    def alloc_at(self, tag: str, builder_fn, desc: str) -> int:
        """在指定死区头部写入代码并推进该区游标（支持两趟按真实基址汇编），随后解锁尾部供常规分配。"""
        for r in self.regions:
            if r[4] == tag:
                addr = r[1]
                blob = builder_fn(addr)
                assert len(blob) % 2 == 0
                assert addr + len(blob) <= r[2], (tag, hex(addr), len(blob), hex(r[2]))
                off = addr - r[0]
                self.allocs.append((addr, r[3][off:off + len(blob)], blob, desc))
                r[1] = addr + len(blob)
                r[5] = False
                return addr
        raise RuntimeError(f"Cave tag not active: {tag}")

    def alloc_fixed(self, data: bytes, desc: str, max_end: int = 0x10000, prefer: str | None = None) -> int:
        assert len(data) % 2 == 0
        ordered = [r for r in self.regions if not r[5]]
        if prefer:
            ordered = sorted(ordered, key=lambda x: (0 if x[4] == prefer else 1))
        for r in ordered:
            addr = r[1]
            if addr + len(data) <= min(r[2], max_end):
                off = addr - r[0]
                self.allocs.append((addr, r[3][off:off + len(data)], data, desc))
                r[1] = addr + len(data)
                return addr
        raise RuntimeError(f"No cave space (<0x{max_end:X}) for {desc} ({len(data)}B)")

    def alloc_code(self, builder_fn, desc: str, max_end: int = 0xFFFF0) -> int:
        # 先探测尺寸再使用 Best-Fit 选区按精确基址重新汇编，最小化碎片并确保所有相对标签零误差
        probe = builder_fn(0x04000)
        size = len(probe)
        assert size % 2 == 0
        cands = [r for r in self.regions if (not r[5]) and (r[1] + size <= min(r[2], max_end))]
        if not cands:
            raise RuntimeError(f"No code cave (<0x{max_end:X}) for {desc} ({size}B)")
        r = min(cands, key=lambda x: min(x[2], max_end) - x[1])
        addr = r[1]
        blob = builder_fn(addr)
        assert len(blob) == size
        off = addr - r[0]
        self.allocs.append((addr, r[3][off:off + size], blob, desc))
        r[1] = addr + size
        return addr


def _emit_pwr_to_idx(a: _AvrAsm, is_8ev: bool, pwr_reg: int, idx_reg: int, tmp_reg: int,
                     bad_lbl: str) -> None:
    """将 pwr_reg (0..0x50) 无损转为 step_idx (0..30) 存入 idx_reg（不修改 pwr_reg/r1）。"""
    if is_8ev:
        a.emit(_avr_cpi(pwr_reg, 0x51))
        a.brcc(bad_lbl)
        a.emit(_avr_mov(idx_reg, pwr_reg))
        a.emit(_avr_add(idx_reg, idx_reg))
        a.emit(_avr_add(idx_reg, pwr_reg))
        a.emit(_avr_subi(idx_reg, 0xFE))        # 3*pwr + 2
        a.emit(_avr_mov(tmp_reg, idx_reg))
        a.emit(_avr_andi(tmp_reg, 0x07))
        a.emit(_avr_cpi(tmp_reg, 0x03))
        a.brcc(bad_lbl)
        a.emit(_avr_lsr(idx_reg))
        a.emit(_avr_lsr(idx_reg))
        a.emit(_avr_lsr(idx_reg))
    else:
        a.emit(_avr_cpi(pwr_reg, 0x3D))
        a.brcc(bad_lbl)
        a.emit(_avr_sbrc(pwr_reg, 0))
        a.rjmp(bad_lbl)
        a.emit(_avr_mov(idx_reg, pwr_reg))
        a.emit(_avr_lsr(idx_reg))


def _build_p2i_oem(ps: dict, base_pc: int) -> bytes:
    """用等价 0..255 纯算术替换原厂 200B+ p2i 查表分支（释放 ~170B 低 64KB 代码洞）。"""
    a = _AvrAsm(base_pc)
    oem_max = ps["oem_max_pwr"]
    oem_idx = ps["oem_max_idx"]
    idx_ram = ps["idx_ram"]
    if ps["is_8ev"]:
        a.emit(_avr_cpi(24, oem_max + 1))
        a.brcc("zero")
        a.emit(_avr_mov(30, 24))
        a.emit(_avr_add(30, 30))
        a.emit(_avr_add(30, 24))
        a.emit(_avr_subi(30, 0xFE))
        a.emit(_avr_mov(31, 30))
        a.emit(_avr_andi(31, 0x07))
        a.emit(_avr_cpi(31, 0x03))
        a.brcc("zero")
        a.emit(_avr_lsr(30))
        a.emit(_avr_lsr(30))
        a.emit(_avr_lsr(30))
    else:
        a.emit(_avr_cpi(24, oem_max + 1))
        a.brcc("zero")
        a.emit(_avr_sbrc(24, 0))
        a.rjmp("zero")
        a.emit(_avr_mov(30, 24))
        a.emit(_avr_lsr(30))
    a.emit(_avr_ldi(24, oem_idx))
    a.emit(_avr_sub(24, 30))
    a.emit(_avr_sts(idx_ram, 24))
    a.emit(_avr_ret())
    a.label("zero")
    a.emit(_avr_sts(idx_ram, 1))
    a.emit(_avr_ldi(24, 0))
    a.emit(_avr_ret())
    return a.link()


def _build_fec_step(is_8ev: bool, is_dn: bool, exit_pc: int, base_pc: int) -> bytes:
    """用 0..255 位精确等价纯算术替换原厂 ~370B 组 FEC 拨盘 UP/DN 分支（释放 ~660B 低 64KB 洞）。"""
    a = _AvrAsm(base_pc)
    a.emit(_avr_mov(24, 18))
    if is_8ev:
        a.emit(_avr_subi(24, 0xE8))
        a.emit(_avr_cpi(24, 0x31))
        a.brcc("invalid")
        a.emit(_avr_mov(25, 24))
        a.emit(_avr_andi(25, 0x07))
        a.breq("step3")
        if not is_dn:
            a.emit(_avr_cpi(25, 0x03))
            a.breq("step3")
            a.emit(_avr_cpi(25, 0x05))
            a.brne("invalid")
            a.emit(_avr_subi(18, 0x02))
            a.rjmp("store")
            a.label("step3")
            a.emit(_avr_cpi(24, 0x00))
            a.breq("store")
            a.emit(_avr_subi(18, 0x03))
            a.rjmp("store")
        else:
            a.emit(_avr_cpi(25, 0x05))
            a.breq("step3")
            a.emit(_avr_cpi(25, 0x03))
            a.brne("invalid")
            a.emit(_avr_subi(18, 0xFE))
            a.rjmp("store")
            a.label("step3")
            a.emit(_avr_cpi(24, 0x30))
            a.breq("store")
            a.emit(_avr_subi(18, 0xFD))
            a.rjmp("store")
    else:
        a.emit(_avr_subi(24, 0xEE))
        a.emit(_avr_cpi(24, 0x25))
        a.brcc("invalid")
        a.emit(_avr_sbrc(24, 0))
        a.rjmp("invalid")
        if not is_dn:
            a.emit(_avr_cpi(24, 0x00))
            a.breq("store")
            a.emit(_avr_subi(18, 0x02))
            a.rjmp("store")
        else:
            a.emit(_avr_cpi(24, 0x24))
            a.breq("store")
            a.emit(_avr_subi(18, 0xFE))
            a.rjmp("store")
    a.label("invalid")
    a.emit(_avr_mov(18, 1))
    a.label("store")
    a.emit(_avr_st_z(18))
    a.rjmp(exit_pc)
    return a.link()


def _build_multi_step(is_dn: bool, exit_pc: int, base_pc: int) -> bytes:
    """用 0..255 等价算术替换 AD600/M 130B Multi 功率拨盘 UP/DN 分支（释放 ~100B 洞）。"""
    a = _AvrAsm(base_pc)
    a.emit(_avr_mov(24, 18))
    a.emit(_avr_subi(24, 0x10))
    a.emit(_avr_cpi(24, 0x31))
    a.brcc("invalid")
    a.emit(_avr_mov(25, 24))
    a.emit(_avr_andi(25, 0x07))
    a.brne("invalid")
    if not is_dn:
        a.emit(_avr_cpi(24, 0x00))
        a.breq("store")
        a.emit(_avr_subi(18, 0x08))
        a.rjmp("store")
        a.label("invalid")
        a.emit(_avr_ldi(18, 0x38))
    else:
        a.emit(_avr_cpi(24, 0x30))
        a.breq("store")
        a.emit(_avr_subi(18, 0xF8))
        a.rjmp("store")
        a.label("invalid")
        a.emit(_avr_ldi(18, 0x40))
    a.label("store")
    a.emit(_avr_st_z(18))
    a.rjmp(exit_pc)
    return a.link()


def _build_fec_ram_step(is_dn: bool, fec_ram: int, exit_pc: int, base_pc: int) -> bytes:
    """用 0..255 等价算术替换 AD600/M 290B 非组 FEC 拨盘 UP/DN 分支（释放 ~242B 洞）。"""
    a = _AvrAsm(base_pc)
    a.emit(_avr_mov(18, 24))
    a.emit(_avr_subi(24, 0xE8))
    a.emit(_avr_cpi(24, 0x31))
    a.brcc("invalid")
    a.emit(_avr_mov(25, 24))
    a.emit(_avr_andi(25, 0x07))
    a.breq("step3")
    if not is_dn:
        a.emit(_avr_cpi(25, 0x03))
        a.breq("step3")
        a.emit(_avr_cpi(25, 0x05))
        a.brne("invalid")
        a.emit(_avr_subi(18, 0x02))
        a.rjmp("store")
        a.label("step3")
        a.emit(_avr_cpi(24, 0x00))
        a.breq("store")
        a.emit(_avr_subi(18, 0x03))
        a.rjmp("store")
    else:
        a.emit(_avr_cpi(25, 0x05))
        a.breq("step3")
        a.emit(_avr_cpi(25, 0x03))
        a.brne("invalid")
        a.emit(_avr_subi(18, 0xFE))
        a.rjmp("store")
        a.label("step3")
        a.emit(_avr_cpi(24, 0x30))
        a.breq("store")
        a.emit(_avr_subi(18, 0xFD))
        a.rjmp("store")
    a.label("invalid")
    a.emit(_avr_mov(18, 1))
    a.label("store")
    a.emit(_avr_sts(fec_ram, 18))
    a.rjmp(exit_pc)
    return a.link()


def _build_cc_init_loop(wreg_fn: int, tbl_addr: int, count: int, cont_pc: int, base_pc: int) -> bytes:
    """用 LPM 循环替换 AD600/M 47 次展开的 CC2500 寄存器初始化（严格按 0..29,31,30,32..46 顺序写入）。"""
    t_lo, t_hi = _avr_neg16(tbl_addr)
    a = _AvrAsm(base_pc)
    a.emit(_avr_push(16))
    a.emit(_avr_ldi(16, 0))
    a.label("lp")
    a.emit(_avr_mov(30, 16))
    a.emit(_avr_ldi(31, 0))
    a.emit(_avr_subi(30, t_lo))
    a.emit(_avr_sbci(31, t_hi))
    a.emit(_avr_lpm_z(22))
    a.emit(_avr_mov(24, 16))
    a.emit(_avr_mov(25, 24))
    a.emit(_avr_andi(25, 0xFE))
    a.emit(_avr_cpi(25, 0x1E))
    a.brne("no_swap")
    a.emit(_avr_ldi(25, 1))
    a.emit(_avr_eor(24, 25))
    a.label("no_swap")
    a.emit(_avr_call(wreg_fn))
    a.emit(_avr_inc(16))
    a.emit(_avr_cpi(16, count))
    a.brne("lp")
    a.emit(_avr_pop(16))
    a.rjmp(cont_pc)
    return a.link()


def _build_idx2pwr_tbl(tbl_addr: int, dst_ram: int, exit_pc: int, base_pc: int) -> bytes:
    """用 pwr_tbl[21 - r30] & 0x7F 替换 AD600/M 22 项跳表分支（释放 160B 洞 + 44B sw_cave）。"""
    t_lo, t_hi = _avr_neg16(tbl_addr)
    a = _AvrAsm(base_pc)
    a.emit(_avr_ldi(24, 0x15))
    a.emit(_avr_sub(24, 30))
    a.emit(_avr_mov(30, 24))
    a.emit(_avr_ldi(31, 0))
    a.emit(_avr_subi(30, t_lo))
    a.emit(_avr_sbci(31, t_hi))
    a.emit(_avr_lpm_z(24))
    a.emit(_avr_andi(24, 0x7F))
    a.emit(_avr_sts(dst_ram, 24))
    a.rjmp(exit_pc)
    return a.link()


def _build_dial_handler(is_down: bool, ps: dict, base_pc: int, tbl_addr: int,
                        unlock_1024: bool, overdrive_11: bool) -> bytes:
    """构建 Standalone/Slave 拨盘调节分支（保持 r28/r29/r2..r17/r1 不变）。"""
    d_inf = ps["dial_dn" if is_down else "dial_up"]
    exit_pc = d_inf["exit"]
    gr_ram = d_inf["gr_ram"]
    pwr_arr = ps["pwr_arr"]
    disp_arr = ps["disp_arr"]
    od11_flag = ps["od11_flag"]
    max_idx = 30 if unlock_1024 else ps["oem_max_idx"]
    p_lo, p_hi = _avr_neg16(pwr_arr)
    d_lo, d_hi = _avr_neg16(disp_arr)
    t_lo, t_hi = _avr_neg16(tbl_addr)

    a = _AvrAsm(base_pc)
    a.emit(_avr_lds(24, gr_ram))
    a.emit(_avr_ldi(25, 0))
    a.emit(_avr_movw(26, 24))
    a.emit(_avr_subi(26, p_lo))
    a.emit(_avr_sbci(27, p_hi))
    a.emit(_avr_ld_x(18))  # r18 = pwr_arr[gr]

    if not is_down:
        a.emit(_avr_and(18, 18))
        a.brne("not_zero")
        if overdrive_11:
            a.emit(_avr_ldi(19, 1))
            a.emit(_avr_sts(od11_flag, 19))
        a.emit(_avr_movw(30, 24))
        a.emit(_avr_subi(30, d_lo))
        a.emit(_avr_sbci(31, d_hi))
        a.emit(_avr_st_z(1))
        a.emit(_avr_jmp(exit_pc))
        a.label("not_zero")
        if overdrive_11:
            a.emit(_avr_sts(od11_flag, 1))
    else:
        if overdrive_11:
            a.emit(_avr_and(18, 18))
            a.brne("dn_step")
            a.emit(_avr_lds(19, od11_flag))
            a.emit(_avr_and(19, 19))
            a.breq("dn_step")
            a.emit(_avr_sts(od11_flag, 1))
            a.emit(_avr_st_x(1))
            a.emit(_avr_ldi(18, 0))
            a.rjmp("store_disp")
        a.label("dn_step")
        if overdrive_11:
            a.emit(_avr_sts(od11_flag, 1))

    # pwr -> step_idx (r30), 越界或不规整值安全钳位至 max_idx
    if ps["is_8ev"]:
        a.emit(_avr_cpi(18, 0x51))
        a.brcc("clamp_max")
        a.emit(_avr_mov(30, 18))
        a.emit(_avr_add(30, 30))
        a.emit(_avr_add(30, 18))
        a.emit(_avr_subi(30, 0xFE))
        a.emit(_avr_lsr(30))
        a.emit(_avr_lsr(30))
        a.emit(_avr_lsr(30))
    else:
        a.emit(_avr_cpi(18, 0x3D))
        a.brcc("clamp_max")
        a.emit(_avr_mov(30, 18))
        a.emit(_avr_lsr(30))

    if not is_down:
        a.emit(_avr_cpi(30, max_idx + 1))
        a.brcc("clamp_max")
        a.emit(_avr_and(30, 30))
        a.breq("lookup")
        a.emit(_avr_dec(30))
        a.rjmp("lookup")
    else:
        a.emit(_avr_cpi(30, max_idx))
        a.brcc("clamp_max")
        a.emit(_avr_inc(30))
        a.rjmp("lookup")

    a.label("clamp_max")
    a.emit(_avr_ldi(30, max_idx))
    a.label("lookup")
    a.emit(_avr_ldi(31, 0))
    a.emit(_avr_subi(30, t_lo))
    a.emit(_avr_sbci(31, t_hi))
    if is_down:
        # 下调跨档（如 1/512->1/1024+0.7/+0.3, 1/1->1/2+0.7）必须同步将 disp_arr[gr] 推进到向上取整整档
        a.emit(_avr_lpm_z_inc(18))
        a.emit(_avr_mov(19, 18))
        a.emit(_avr_andi(19, 0x7F))
        a.emit(_avr_st_x(19))
        a.rjmp("chk_disp")
        a.label("next_disp")
        a.emit(_avr_lpm_z_inc(18))
        a.label("chk_disp")
        a.emit(_avr_sbrs(18, 7))
        a.rjmp("next_disp")
        a.emit(_avr_andi(18, 0x7F))
        a.label("store_disp")
        a.emit(_avr_movw(30, 24))
        a.emit(_avr_subi(30, d_lo))
        a.emit(_avr_sbci(31, d_hi))
        a.emit(_avr_st_z(18))
        a.emit(_avr_jmp(exit_pc))
    else:
        a.emit(_avr_lpm_z(18))
        a.emit(_avr_mov(19, 18))
        a.emit(_avr_andi(19, 0x7F))
        a.emit(_avr_st_x(19))
        a.emit(_avr_sbrs(18, 7))
        a.emit(_avr_jmp(exit_pc))
        a.emit(_avr_movw(30, 24))
        a.emit(_avr_subi(30, d_lo))
        a.emit(_avr_sbci(31, d_hi))
        a.emit(_avr_st_z(19))
        a.emit(_avr_jmp(exit_pc))
    return a.link()


def _build_dec_eep(ps: dict, base_pc: int, tbl_addr: int,
                   use_1024: bool = True, use_11: bool = True) -> bytes:
    """EEPROM/RF 解码：0..100 (0x64) -> pwr (0..0x50/0x3C)，0xFE -> 1.1/1(pwr=0,OD11=1)，0xFF 保留原厂返回值。"""
    t_lo, t_hi = _avr_neg16(tbl_addr)
    oem_idx = ps["oem_max_idx"]
    od11_flag = ps["od11_flag"]
    a = _AvrAsm(base_pc)
    a.emit(_avr_cpi(24, 0xFF))
    a.brne("not_ff")
    a.emit(_avr_ret())
    a.label("not_ff")
    if use_11:
        a.emit(_avr_cpi(24, 0xFE))
        a.brne("not_fe")
        a.emit(_avr_ldi(24, 0x01))
        a.emit(_avr_sts(od11_flag, 24))
        a.emit(_avr_ldi(24, 0x00))
        a.emit(_avr_ret())
        a.label("not_fe")
        a.emit(_avr_sts(od11_flag, 1))
    a.emit(_avr_push(25))
    a.emit(_avr_push(30))
    a.emit(_avr_push(31))
    a.emit(_avr_cpi(24, 0x65))
    a.brcs("in_range")
    a.emit(_avr_ldi(24, 0x64))
    a.label("in_range")
    a.emit(_avr_ldi(25, 3))
    a.emit(_avr_mul(24, 25))
    a.emit(_avr_movw(24, 0))
    a.emit(_avr_eor(1, 1))
    a.emit(_avr_adiw(24, 1))
    a.emit(_avr_ldi(30, 0))
    a.label("div10")
    a.emit(_avr_cpi(24, 10))
    a.emit(_avr_cpc(25, 1))
    a.brcs("done10")
    a.emit(_avr_sbiw(24, 10))
    a.emit(_avr_inc(30))
    a.rjmp("div10")
    a.label("done10")
    if not use_1024:
        a.emit(_avr_cpi(30, oem_idx + 1))
        a.brcs("idx_ok")
        a.emit(_avr_ldi(30, oem_idx))
        a.label("idx_ok")
    a.emit(_avr_ldi(31, 0))
    a.emit(_avr_subi(30, t_lo))
    a.emit(_avr_sbci(31, t_hi))
    a.emit(_avr_lpm_z(24))
    a.emit(_avr_andi(24, 0x7F))
    a.emit(_avr_pop(31))
    a.emit(_avr_pop(30))
    a.emit(_avr_pop(25))
    a.emit(_avr_ret())
    return a.link()


def _build_enc_eep(ps: dict, base_pc: int, eep_tbl_addr: int, inv_ret: int,
                   use_1024: bool = True, use_11: bool = True) -> bytes:
    """EEPROM/RF 编码：pwr (0..0x50/0x3C) -> 0..100 (0x64)，1.1/1(pwr=0,OD11=1) -> 0xFE。"""
    e_lo, e_hi = _avr_neg16(eep_tbl_addr)
    oem_idx = ps["oem_max_idx"]
    od11_flag = ps["od11_flag"]
    a = _AvrAsm(base_pc)
    if use_11:
        a.emit(_avr_and(24, 24))
        a.brne("not_od11")
        a.emit(_avr_lds(25, od11_flag))
        a.emit(_avr_cpi(25, 0x01))
        a.brne("not_od11")
        a.emit(_avr_ldi(24, 0xFE))
        a.emit(_avr_ret())
        a.label("not_od11")
    a.emit(_avr_push(30))
    a.emit(_avr_push(31))
    _emit_pwr_to_idx(a, ps["is_8ev"], 24, 30, 31, "invalid")
    if not use_1024:
        a.emit(_avr_cpi(30, oem_idx + 1))
        a.brcc("invalid")
    a.emit(_avr_ldi(31, 0))
    a.emit(_avr_subi(30, e_lo))
    a.emit(_avr_sbci(31, e_hi))
    a.emit(_avr_lpm_z(24))
    a.emit(_avr_pop(31))
    a.emit(_avr_pop(30))
    a.emit(_avr_ret())
    a.label("invalid")
    a.emit(_avr_ldi(24, inv_ret))
    a.emit(_avr_pop(31))
    a.emit(_avr_pop(30))
    a.emit(_avr_ret())
    return a.link()


def _build_hook_vcap(ps: dict, base_pc: int, low_tbl1: int, low_tbl2: int | None,
                     unlock_1024: bool, overdrive_11: bool) -> bytes:
    """Vcap 读入钩子：仅当 LAST_M_PWR 携带 bit7=1 时在正常 M 支路上调脉宽（绝不干扰 TTL 目标高压 330V）。"""
    last_ram = ps["last_pwr_ram"]
    od11_flag = ps["od11_flag"]
    vcap_addr = ps["vcap_addr"]
    tbl2_ram = ps["tbl2_ram"]
    oem_idx = ps["oem_max_idx"]
    t1_lo, t1_hi = _avr_neg16(low_tbl1)

    a = _AvrAsm(base_pc)
    a.emit(_avr_lds(24, last_ram))
    a.emit(_avr_sts(last_ram, 1))
    a.emit(_avr_sbrs(24, 7))
    a.rjmp("load_vcap")
    a.emit(_avr_andi(24, 0x7F))

    if overdrive_11:
        a.emit(_avr_and(24, 24))
        a.brne("chk_low")
        a.emit(_avr_lds(25, od11_flag))
        a.emit(_avr_cpi(25, 0x01))
        a.brne("load_vcap")
        a.emit(_avr_ldi(28, 0x34))  # 8500 = 0x2134
        a.emit(_avr_ldi(29, 0x21))
        a.emit(_avr_lds(30, vcap_addr))
        a.emit(_avr_lds(31, vcap_addr + 1))
        a.emit(_avr_cpi(30, 0x4A))  # 330V = 0x014A
        a.emit(_avr_ldi(24, 0x01))
        a.emit(_avr_cpc(31, 24))
        a.brcc("done_vcap")
        a.emit(_avr_sts(last_ram, 24))  # 仅在 Vcap < 330V 且确认为 M 1.1/1 时向 clamp 传递 0x01
        a.label("done_vcap")
        a.emit(_avr_ret())

    a.label("chk_low")
    if unlock_1024:
        _emit_pwr_to_idx(a, ps["is_8ev"], 24, 30, 25, "load_vcap")
        a.emit(_avr_cpi(30, oem_idx + 1))
        a.brcs("load_vcap")
        a.emit(_avr_subi(30, oem_idx + 1))
        a.emit(_avr_lsl(30))
        a.emit(_avr_ldi(31, 0))
        if low_tbl2 is not None and tbl2_ram is not None:
            t2_lo, t2_hi = _avr_neg16(low_tbl2)
            a.emit(_avr_lds(25, tbl2_ram))
            a.emit(_avr_cpi(25, 0x01))
            a.breq("use_t1")
            a.emit(_avr_subi(30, t2_lo))
            a.emit(_avr_sbci(31, t2_hi))
            a.rjmp("rd_low")
            a.label("use_t1")
        a.emit(_avr_subi(30, t1_lo))
        a.emit(_avr_sbci(31, t1_hi))
        a.label("rd_low")
        a.emit(_avr_lpm_z_inc(28))
        a.emit(_avr_lpm_z(29))

    a.label("load_vcap")
    a.emit(_avr_lds(30, vcap_addr))
    a.emit(_avr_lds(31, vcap_addr + 1))
    a.emit(_avr_ret())
    return a.link()


def _build_hook_clamp(ps: dict, base_pc: int) -> bytes:
    """Vcap<330V 脉宽限幅钩子：普通档保持 5550µs 原厂钳位；M 1.1/1 安全上放至 9200µs。"""
    last_ram = ps["last_pwr_ram"]
    a = _AvrAsm(base_pc)
    a.emit(_avr_lds(24, last_ram))
    a.emit(_avr_sts(last_ram, 1))
    a.emit(_avr_cpi(24, 0x01))
    a.breq("od11_clamp")
    # 原厂钳位（>= 5550 -> 保持原 r29:r28）
    a.emit(_avr_cpi(18, 0xAE))
    a.emit(_avr_ldi(24, 0x15))
    a.emit(_avr_cpc(19, 24))
    a.emit(_avr_cpc(20, 1))
    a.emit(_avr_cpc(21, 1))
    a.brcc("done")
    a.emit(_avr_movw(28, 18))
    a.emit(_avr_ret())
    # 1.1/1 安全钳位 9200µs (0x23F0)
    a.label("od11_clamp")
    a.emit(_avr_cpi(18, 0xF0))
    a.emit(_avr_ldi(24, 0x23))
    a.emit(_avr_cpc(19, 24))
    a.emit(_avr_cpc(20, 1))
    a.emit(_avr_cpc(21, 1))
    a.brcs("take_scaled")
    a.emit(_avr_ldi(28, 0xF0))
    a.emit(_avr_ldi(29, 0x23))
    a.emit(_avr_ret())
    a.label("take_scaled")
    a.emit(_avr_movw(28, 18))
    a.label("done")
    a.emit(_avr_ret())
    return a.link()


def _build_hook_t01(ps: dict, base_pc: int, low_tbl1: int,
                    unlock_1024: bool, overdrive_11: bool) -> bytes:
    """t0.1 闪烁时间表读取钩子（1/512、1/1024 与 1.1/1 = 8500µs）。"""
    last_ram = ps["last_pwr_ram"]
    od11_flag = ps["od11_flag"]
    oem_idx = ps["oem_max_idx"]
    t1_lo, t1_hi = _avr_neg16(low_tbl1)

    a = _AvrAsm(base_pc)
    a.emit(_avr_ldd_z(18, 0))
    a.emit(_avr_ldd_z(19, 1))
    a.emit(_avr_lds(24, last_ram))
    a.emit(_avr_sts(last_ram, 1))
    a.emit(_avr_sbrs(24, 7))
    a.rjmp("done")
    a.emit(_avr_andi(24, 0x7F))
    if overdrive_11:
        a.emit(_avr_and(24, 24))
        a.brne("chk_low")
        a.emit(_avr_lds(25, od11_flag))
        a.emit(_avr_cpi(25, 0x01))
        a.brne("done")
        a.emit(_avr_ldi(18, 0x34))
        a.emit(_avr_ldi(19, 0x21))
        a.emit(_avr_ret())
    a.label("chk_low")
    if unlock_1024:
        _emit_pwr_to_idx(a, ps["is_8ev"], 24, 30, 25, "done")
        a.emit(_avr_cpi(30, oem_idx + 1))
        a.brcs("done")
        a.emit(_avr_subi(30, oem_idx + 1))
        a.emit(_avr_lsl(30))
        a.emit(_avr_ldi(31, 0))
        a.emit(_avr_subi(30, t1_lo))
        a.emit(_avr_sbci(31, t1_hi))
        a.emit(_avr_lpm_z_inc(18))
        a.emit(_avr_lpm_z(19))
    a.label("done")
    a.emit(_avr_ret())
    return a.link()


def _emit_clear_pwr_box(a: _AvrAsm, ps: dict, lbl: str) -> None:
    """清除主功率数值区已预绘的 '1/'（仅擦除 2 页中间列，绝不碰分割线与 +0.x）。"""
    W = 128 if ps["is_ad600"] else 160
    pg = ps["disp_page"]
    x0, cnt = (48, 49) if ps["is_ad600"] else (84, 52)
    p_hi = ps["fb_addr"] + pg * W + x0
    p_lo = ps["fb_addr"] + (pg - 1) * W + x0
    a.emit(_avr_ldi(30, _avr_lo8(p_hi)))
    a.emit(_avr_ldi(31, _avr_hi8(p_hi)))
    a.emit(_avr_ldi(26, _avr_lo8(p_lo)))
    a.emit(_avr_ldi(27, _avr_hi8(p_lo)))
    a.emit(_avr_ldi(24, cnt))
    a.label(lbl)
    a.emit(_avr_st_z_inc(1))
    a.emit(_avr_st_x_inc(1))
    a.emit(_avr_dec(24))
    a.brne(lbl)


def _emit_draw_glyphs(a: _AvrAsm, page: int, seq: list[tuple[int, int, int]]) -> None:
    for fn, x, glyph in seq:
        a.emit(_avr_ldi(20, glyph))
        a.emit(_avr_ldi(22, x))
        a.emit(_avr_ldi(24, page))
        a.emit(_avr_call(fn))


def _build_hook_disp_def(ps: dict, base_pc: int) -> bytes:
    """M_disp default 分支：清晰绘制 1/256（若非 AD600 原生支持）、1/512 与 1/1024。"""
    pg = ps["disp_page"]
    big_fn = ps["big_digit_fn"]
    slash_fn = ps["slash_fn"]
    after_dig = ps["after_dig"]
    val_256 = 0x40 if ps["is_8ev"] else 0x30
    val_512 = 0x48 if ps["is_8ev"] else 0x36
    val_1024 = 0x50 if ps["is_8ev"] else 0x3C
    xs3 = (74, 64, 54) if ps["is_ad600"] else (114, 104, 94)
    xs6 = (95, 88, 82, 73, 64, 55) if ps["is_ad600"] else (133, 126, 120, 111, 102, 93)
    fn6 = slash_fn if ps["is_ad360"] else big_fn

    a = _AvrAsm(base_pc)
    if not ps["is_ad600"]:
        a.emit(_avr_cpi(24, val_256))
        a.breq("draw_256")
    a.emit(_avr_cpi(24, val_512))
    a.breq("draw_512")
    a.emit(_avr_cpi(24, val_1024))
    a.breq("draw_1024")
    # 兜底未知越界值 -> 安全钳位为 1/1024 并同步更新 SRAM
    p_lo, p_hi = _avr_neg16(ps["pwr_arr"])
    d_lo, d_hi = _avr_neg16(ps["disp_arr"])
    a.emit(_avr_ldi(24, val_1024))
    a.emit(_avr_movw(30, 28))
    a.emit(_avr_subi(30, d_lo))
    a.emit(_avr_sbci(31, d_hi))
    a.emit(_avr_st_z(24))
    a.emit(_avr_movw(30, 28))
    a.emit(_avr_subi(30, p_lo))
    a.emit(_avr_sbci(31, p_hi))
    a.emit(_avr_st_z(24))
    a.rjmp("draw_1024")

    if not ps["is_ad600"]:
        a.label("draw_256")
        _emit_draw_glyphs(a, pg, [(big_fn, xs3[0], 2), (big_fn, xs3[1], 5), (big_fn, xs3[2], 6)])
        a.emit(_avr_jmp(after_dig))

    a.label("draw_512")
    _emit_draw_glyphs(a, pg, [(big_fn, xs3[0], 5), (big_fn, xs3[1], 1), (big_fn, xs3[2], 2)])
    a.emit(_avr_jmp(after_dig))

    a.label("draw_1024")
    _emit_clear_pwr_box(a, ps, "clr1024")
    _emit_draw_glyphs(a, pg, [
        (fn6, xs6[0], 1), (fn6, xs6[1], 0x40), (fn6, xs6[2], 1),
        (fn6, xs6[3], 0), (fn6, xs6[4], 2), (fn6, xs6[5], 4),
    ])
    a.emit(_avr_jmp(after_dig))
    return a.link()


def _build_hook_case_0(ps: dict, base_pc: int) -> bytes:
    """M_disp case 0x00 钩子：OD11_FLAG==1 且 pwr==0 时重绘 '1.1/1'，否则原厂 '1/1'。

    注意：原厂 m_disp_fn 仅用于 M 档功率渲染（Multi 档最大 1/4 不会进入 case 0x00）；
    ps['multi_ram'] 实为拨盘编辑反白光标状态（转盘调功率时 ==2，按 SET 确认后归 0），
    不可用其屏蔽 1.1/1，否则转盘调至 1.1/1 时会误显示 1/1 直到按确认键才刷新。
    """
    pg = ps["disp_page"]
    big_fn = ps["big_digit_fn"]
    slash_fn = ps["slash_fn"]
    after_dig = ps["after_dig"]
    c0_addr = ps["case_0"]["addr"]
    c0_orig = bytes.fromhex(ps["case_0"]["orig_hex"])
    p_lo, p_hi = _avr_neg16(ps["pwr_arr"])
    xs5 = (92, 83, 80, 71, 64) if ps["is_ad600"] else (130, 121, 118, 109, 102)
    fn5 = slash_fn if ps["is_ad360"] else big_fn

    a = _AvrAsm(base_pc)
    a.emit(_avr_lds(24, ps["od11_flag"]))
    a.emit(_avr_cpi(24, 0x01))
    a.brne("oem_1_1")
    a.emit(_avr_movw(30, 28))
    a.emit(_avr_subi(30, p_lo))
    a.emit(_avr_sbci(31, p_hi))
    a.emit(_avr_ldd_z(24, 0))
    a.emit(_avr_and(24, 24))
    a.brne("oem_1_1")
    _emit_clear_pwr_box(a, ps, "clr11")
    _emit_draw_glyphs(a, pg, [
        (fn5, xs5[0], 1), (fn5, xs5[1], 0x3F), (fn5, xs5[2], 1),
        (fn5, xs5[3], 0x40), (fn5, xs5[4], 1),
    ])
    a.emit(_avr_jmp(after_dig))
    a.label("oem_1_1")
    a.emit(c0_orig)
    a.emit(_avr_jmp(c0_addr + len(c0_orig)))
    return a.link()


def _build_ui_hook(
    spec: dict,
    ps: dict,
    base_pc: int,
    bmp_addr: int,
    ar_bmp_addr: int = 0,
    atk_bmp_addr: int = 0,
    atk_ram: int = 0,
) -> bytes:
    """主屏 UI 指示钩子：ATK!=0 显示 [ATK]，KEY==2 显示 [AR]，KEY==ON 显示 [KEY]，KEY==OFF/子屏/C.Fn 菜单不绘制。"""
    uh = ps["ui_hook"]
    is_ad600 = ps["is_ad600"]
    # 非 AD600 机顶灯将徽标移至 page 8 x=35..57，彻底避让 HSS/后帘同步图标 (page 8..9 x=16..27) 与中间主体 (x>=65)
    dst = ps["fb_addr"] + ((69) if is_ad600 else (8 * 160 + 35))
    a = _AvrAsm(base_pc)
    if not is_ad600 and uh["sub_ram"] is not None:
        a.emit(_avr_lds(24, uh["sub_ram"]))
        a.emit(_avr_and(24, 24))
        a.brne("tail")
    if not is_ad600 and uh.get("cfn_open_ram") is not None:
        a.emit(_avr_lds(24, uh["cfn_open_ram"]))
        a.emit(_avr_and(24, 24))
        a.brne("tail")
    if atk_ram and atk_bmp_addr:
        a.emit(_avr_lds(24, atk_ram))
        a.emit(_avr_and(24, 24))
        a.breq("chk_key")
        a.emit(_avr_ldi(30, _avr_lo8(atk_bmp_addr)))
        a.emit(_avr_ldi(31, _avr_hi8(atk_bmp_addr)))
        a.rjmp("do_blit")
    a.label("chk_key")
    a.emit(_avr_lds(24, spec["flag_addr"]))
    if ar_bmp_addr:
        a.emit(_avr_cpi(24, 0x02))
        a.brne("chk_on")
        a.emit(_avr_ldi(30, _avr_lo8(ar_bmp_addr)))
        a.emit(_avr_ldi(31, _avr_hi8(ar_bmp_addr)))
        a.rjmp("do_blit")
    a.label("chk_on")
    a.emit(_avr_cpi(24, spec["key_on_val"]))
    a.brne("tail")
    a.emit(_avr_ldi(30, _avr_lo8(bmp_addr)))
    a.emit(_avr_ldi(31, _avr_hi8(bmp_addr)))
    a.label("do_blit")
    a.emit(_avr_ldi(26, _avr_lo8(dst)))
    a.emit(_avr_ldi(27, _avr_hi8(dst)))
    a.emit(_avr_ldi(25, 23))
    a.label("blit")
    a.emit(_avr_lpm_z_inc(24))
    a.emit(_avr_st_x_inc(24))
    a.emit(_avr_dec(25))
    a.brne("blit")
    a.label("tail")
    if is_ad600:
        a.emit(_avr_ldi(24, 0x00))
    a.emit(_avr_jmp(uh["resume_pc"]))
    return a.link()


def _emit_ad600_flash_ext(
    spec: dict,
    pool: _CavePool,
    patches: list[tuple[int, bytes, bytes, str]],
    use_ar: bool = False,
) -> None:
    """AD600 / AD600M 全扩展补丁（独立 C.Fn KEY(OFF/ON/AR) + 16 组 + Ver 9.1.2 + SLAVE->RX + EEPROM Page1）。"""
    fe = spec["flash_ext"]
    ps = spec["power_spec"]
    n_orig = fe["cfn_count_orig"]
    cfn_sel = fe["cfn_sel_ram"]
    key_ram = fe["key_ram"]
    ext_gr = fe["ext_gr_ram"]
    gr_ram = ps["dial_up"]["gr_ram"]
    draw_ch1 = fe["draw_char_fn"]
    draw_ch2 = fe["draw_char2_fn"]
    small_dig = fe["small_digit_fn"]
    sel_box = fe["sel_box_fn"]
    ee_rd = fe["ee_rd_fn"]
    ee_wr = fe["ee_wr_fn"]
    key_max = 3 if use_ar else 2

    # 1) 低 64KB 常量表：Ver 9.1.2 (16B) 与 C.Fn KEY + ON/OFF(/AR) (24B/30B)
    ver_tbl = bytes([
        0x2E, 0x1F,  # 'V' @x=46
        0x28, 0x28,  # 'e' @x=40
        0x23, 0x35,  # 'r' @x=35
        0x1A, 0x89,  # '9' @x=26 (small_digit)
        0x14, 0x3F,  # '.' @x=20
        0x11, 0x81,  # '1' @x=17 (small_digit)
        0x0B, 0x3F,  # '.' @x=11
        0x08, 0x82,  # '2' @x=8  (small_digit)
    ])
    ver_tbl_addr = pool.alloc_fixed(ver_tbl, "Ver 9.1.2 字符坐标表", prefer="p2i")

    key_pg = 5 if fe["cfn_disp_mode"] == "page4" else 1
    cfn_key_rows = [
        key_pg, 0x72, 0x14,  # 'K'
        key_pg, 0x6C, 0x0E,  # 'E'
        key_pg, 0x66, 0x22,  # 'Y'
        1, 0x2D, 0x18,       # 'O' (ON)
        1, 0x27, 0x17,       # 'N' (ON)
        2, 0x2D, 0x98,       # 'O' (OFF, draw_char2)
        2, 0x27, 0x8F,       # 'F' (OFF, draw_char2)
        2, 0x22, 0x8F,       # 'F' (OFF, draw_char2)
    ]
    if use_ar:
        cfn_key_rows.extend([
            4, 0x2D, 0x0A,   # 'A' (AR, draw_char1, sel_box=2)
            4, 0x27, 0x1B,   # 'R' (AR, draw_char1, sel_box=2)
        ])
    cfn_key_tbl = bytes(cfn_key_rows)
    cfn_tbl_addr = pool.alloc_fixed(cfn_key_tbl, "C.Fn KEY + ON/OFF/AR 字符坐标表", prefer="p2i")

    # 2) Ver 9.1.2 原位绘制循环（36B <= 48B）
    ver_orig = bytes.fromhex(fe["ver_orig"])
    av = _AvrAsm(fe["ver_addr"])
    av.emit(_avr_ldi(28, _avr_lo8(ver_tbl_addr)))
    av.emit(_avr_ldi(29, _avr_hi8(ver_tbl_addr)))
    av.emit(_avr_ldi(16, 8))
    av.label("v_lp")
    av.emit(_avr_movw(30, 28))
    av.emit(_avr_lpm_z_inc(22))
    av.emit(_avr_lpm_z_inc(20))
    av.emit(_avr_movw(28, 30))
    av.emit(_avr_ldi(24, 7))
    av.emit(_avr_sbrs(20, 7))
    av.rjmp("v_ch")
    av.emit(_avr_andi(20, 0x7F))
    av.emit(_avr_call(small_dig))
    av.rjmp("v_nx")
    av.label("v_ch")
    av.emit(_avr_call(draw_ch1))
    av.label("v_nx")
    av.emit(_avr_dec(16))
    av.brne("v_lp")
    ver_b = av.link()
    assert len(ver_b) <= len(ver_orig)
    ver_b += _avr_nop() * ((len(ver_orig) - len(ver_b)) // 2)
    patches.append((fe["ver_addr"], ver_orig, ver_b, "C.Fn 头部版本显示 -> Ver 9.1.2"))

    # 3) C.Fn 'SLAVE' -> 'RX'（原位 20B + 30B NOP，零残留像素）
    sl_orig = bytes.fromhex(fe["slave_txt_orig"])
    asl = _AvrAsm(fe["slave_txt_addr"])
    asl.emit(_avr_ldi(20, 0x1B)); asl.emit(_avr_ldi(22, 0x72)); asl.emit(_avr_ldi(24, 3)); asl.emit(_avr_call(draw_ch1))
    asl.emit(_avr_ldi(20, 0x21)); asl.emit(_avr_ldi(22, 0x6B)); asl.emit(_avr_ldi(24, 3)); asl.emit(_avr_call(draw_ch1))
    sl_b = asl.link()
    assert len(sl_b) <= len(sl_orig)
    sl_b += _avr_nop() * ((len(sl_orig) - len(sl_b)) // 2)
    patches.append((fe["slave_txt_addr"], sl_orig, sl_b, "C.Fn 菜单项 SLAVE -> RX"))

    # 4) C.Fn 项数 N -> N+1
    patches.append((
        fe["cfn_up_wrap"], _avr_cpi(24, n_orig), _avr_cpi(24, n_orig + 1),
        f"C.Fn UP 菜单上限 {n_orig} -> {n_orig + 1}（新增独立 KEY 项）",
    ))
    patches.append((
        fe["cfn_dn_wrap"], _avr_ldi(24, n_orig - 1), _avr_ldi(24, n_orig),
        f"C.Fn DN 回绕项 {n_orig - 1} -> {n_orig}（独立 KEY 项）",
    ))

    # 5) C.Fn 改值钩子（UP/DN 共享：支持 0<->1 或 0->1->2->0 抗重放三态 + 立即重设 SYNC）
    def _mk_cfn_val(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_lds(18, cfn_sel))
        a.emit(_avr_cpi(18, n_orig))
        a.breq("do_key")
        a.emit(_avr_and(25, 25))
        a.brne("orig_dn")
        a.emit(_avr_mov(24, 18))
        a.emit(_avr_jmp(fe["cfn_val_up"] + 6))
        a.label("orig_dn")
        a.emit(_avr_cpi(18, 0x07))
        a.emit(_avr_jmp(fe["cfn_val_dn"] + 6))
        a.label("do_key")
        a.emit(_avr_lds(24, key_ram))
        if use_ar:
            a.emit(_avr_and(25, 25))
            a.brne("k_dn")
            a.emit(_avr_inc(24))
            a.emit(_avr_cpi(24, 3))
            a.brcs("k_st")
            a.emit(_avr_ldi(24, 0))
            a.rjmp("k_st")
            a.label("k_dn")
            a.emit(_avr_and(24, 24))
            a.brne("k_dec")
            a.emit(_avr_ldi(24, 2))
            a.rjmp("k_st")
            a.label("k_dec")
            a.emit(_avr_dec(24))
            a.label("k_st")
        else:
            a.emit(_avr_ldi(19, 0x01))
            a.emit(_avr_eor(24, 19))
        a.emit(_avr_sts(key_ram, 24))
        a.emit(_avr_push(25))
        a.emit(_avr_lds(24, spec["id_addr"]))
        a.emit(_avr_call(spec["sync_fn"]))
        a.emit(_avr_pop(25))
        a.emit(_avr_and(25, 25))
        a.brne("exit_dn")
        a.emit(_avr_jmp(fe["cfn_val_up_exit"]))
        a.label("exit_dn")
        a.emit(_avr_jmp(fe["cfn_val_dn_exit"]))
        return a.link()

    cfn_val_addr = pool.alloc_code(_mk_cfn_val, "C.Fn 独立 KEY 改值与即时 SYNC 钩子")
    patches.append((
        fe["cfn_val_up"], bytes.fromhex(fe["cfn_val_up_orig"]),
        _avr_ldi(25, 0) + _avr_jmp(cfn_val_addr),
        f"C.Fn UP 改值钩子 -> 0x{cfn_val_addr:05X}",
    ))
    patches.append((
        fe["cfn_val_dn"], bytes.fromhex(fe["cfn_val_dn_orig"]),
        _avr_ldi(25, 1) + _avr_jmp(cfn_val_addr),
        f"C.Fn DN 改值钩子 -> 0x{cfn_val_addr:05X}",
    ))

    # 6) C.Fn 滚动条限幅（防止 cfn_sel==n_orig 越出轨道）
    def _mk_cfn_sb(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_lds(18, cfn_sel))
        a.emit(_avr_cpi(18, n_orig))
        a.brcs("sb_ok")
        a.emit(_avr_ldi(18, n_orig - 1))
        a.label("sb_ok")
        a.emit(_avr_ldi(19, 0))
        a.emit(_avr_jmp(fe["cfn_sb_hook"] + 6))
        return a.link()

    cfn_sb_addr = pool.alloc_code(_mk_cfn_sb, "C.Fn 滚动条坐标上限保护钩子")
    patches.append((
        fe["cfn_sb_hook"], bytes.fromhex(fe["cfn_sb_orig"]),
        _avr_jmp(cfn_sb_addr) + _avr_nop(),
        f"C.Fn 滚动条限幅 -> 0x{cfn_sb_addr:05X}",
    ))

    # 7) C.Fn 独立 KEY 显示钩子（AD600: 第 4 页第 0 行；AD600M: 第 3 页第 2 行；支持 ON/OFF/AR 三选框）
    opt_cnt = 7 if use_ar else 5
    def _mk_cfn_disp(addr: int) -> bytes:
        a = _AvrAsm(addr)
        if fe["cfn_disp_mode"] == "page4":
            a.emit(_avr_cpi(25, 3))
            a.brne("chk4")
            a.emit(_avr_jmp(fe["cfn_disp_p3"]))
            a.label("chk4")
            a.emit(_avr_cpi(25, 4))
            a.breq("draw_all")
            a.emit(_avr_jmp(fe["cfn_disp_done"]))
            a.label("draw_all")
            a.emit(_avr_ldi(30, _avr_lo8(cfn_tbl_addr)))
            a.emit(_avr_ldi(31, _avr_hi8(cfn_tbl_addr)))
            a.emit(_avr_ldi(25, 3 + opt_cnt))
            a.rcall("draw_list")
        else:  # p3_row2 (AD600M)
            a.emit(_avr_ldi(30, _avr_lo8(cfn_tbl_addr)))
            a.emit(_avr_ldi(31, _avr_hi8(cfn_tbl_addr)))
            a.emit(_avr_ldi(25, 3))
            a.rcall("draw_list")
            a.emit(_avr_lds(24, cfn_sel))
            a.emit(_avr_cpi(24, n_orig - 1))
            a.brne("chk_key")
            a.emit(_avr_jmp(fe["cfn_disp_p3_reset"]))
            a.label("chk_key")
            a.emit(_avr_cpi(24, n_orig))
            a.breq("draw_opts")
            a.emit(_avr_jmp(fe["cfn_disp_done"]))
            a.label("draw_opts")
            a.emit(_avr_ldi(30, _avr_lo8(cfn_tbl_addr + 9)))
            a.emit(_avr_ldi(31, _avr_hi8(cfn_tbl_addr + 9)))
            a.emit(_avr_ldi(25, opt_cnt))
            a.rcall("draw_list")
        # 选中点与高亮框（KEY_RAM==0 -> OFF(sel1)；1 -> ON(sel0)；2 -> AR(sel2, page4)）
        a.emit(_avr_lds(24, key_ram))
        a.emit(_avr_and(24, 24))
        a.brne("key_nz")
        a.emit(_avr_ldi(20, 0x51))
        a.emit(_avr_ldi(22, 0x32))
        a.emit(_avr_ldi(24, 2))
        a.emit(_avr_call(draw_ch2))
        a.emit(_avr_ldi(24, 1))
        a.rjmp("do_sel")
        a.label("key_nz")
        if use_ar:
            a.emit(_avr_cpi(24, 2))
            a.brne("key_is_on")
            a.emit(_avr_ldi(20, 0x51))
            a.emit(_avr_ldi(22, 0x32))
            a.emit(_avr_ldi(24, 4))
            a.emit(_avr_call(draw_ch1))
            a.emit(_avr_ldi(24, 2))
            a.rjmp("do_sel")
        a.label("key_is_on")
        a.emit(_avr_ldi(20, 0x51))
        a.emit(_avr_ldi(22, 0x32))
        a.emit(_avr_ldi(24, 1))
        a.emit(_avr_call(draw_ch1))
        a.emit(_avr_ldi(24, 0))
        a.label("do_sel")
        a.emit(_avr_call(sel_box))
        a.emit(_avr_jmp(fe["cfn_disp_done"]))

        a.label("draw_list")
        a.emit(_avr_push(16))
        a.emit(_avr_push(28))
        a.emit(_avr_push(29))
        a.emit(_avr_movw(28, 30))
        a.emit(_avr_mov(16, 25))
        a.label("dl_lp")
        a.emit(_avr_movw(30, 28))
        a.emit(_avr_lpm_z_inc(24))
        a.emit(_avr_lpm_z_inc(22))
        a.emit(_avr_lpm_z_inc(20))
        a.emit(_avr_movw(28, 30))
        a.emit(_avr_sbrs(20, 7))
        a.rjmp("dl_c1")
        a.emit(_avr_andi(20, 0x7F))
        a.emit(_avr_call(draw_ch2))
        a.rjmp("dl_nx")
        a.label("dl_c1")
        a.emit(_avr_call(draw_ch1))
        a.label("dl_nx")
        a.emit(_avr_dec(16))
        a.brne("dl_lp")
        a.emit(_avr_pop(29))
        a.emit(_avr_pop(28))
        a.emit(_avr_pop(16))
        a.emit(_avr_ret())
        return a.link()

    cfn_disp_addr = pool.alloc_code(_mk_cfn_disp, "C.Fn 独立 KEY 菜单项与 ON/OFF/AR 绘制钩子")
    patches.append((
        fe["cfn_disp_hook"], bytes.fromhex(fe["cfn_disp_hook_orig"]),
        _avr_jmp(cfn_disp_addr) + _avr_nop(),
        f"C.Fn 显示扩展钩子 -> 0x{cfn_disp_addr:05X}",
    ))

    # 8) EEPROM Page 1[0]=KEY_RAM, Page 1[1]=EXT_GR 开机加载 / 保存 / 复位闭环
    def _mk_ee_load(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_ldi(22, 0))
        a.emit(_avr_ldi(24, 1))
        a.emit(_avr_call(ee_rd))
        a.emit(_avr_cpi(24, key_max))
        a.brcs("k_ok")
        a.emit(_avr_ldi(24, 0))
        a.label("k_ok")
        a.emit(_avr_sts(key_ram, 24))
        a.emit(_avr_ldi(22, 1))
        a.emit(_avr_ldi(24, 1))
        a.emit(_avr_call(ee_rd))
        a.emit(_avr_mov(25, 24))
        a.emit(_avr_dec(25))
        a.emit(_avr_cpi(25, 16))
        a.brcc("use_oem")
        a.emit(_avr_sts(ext_gr, 24))
        a.emit(_avr_cpi(24, 6))
        a.brcs("set_gr")
        a.emit(_avr_ldi(24, 1))
        a.label("set_gr")
        a.emit(_avr_sts(gr_ram, 24))
        a.rjmp("done")
        a.label("use_oem")
        a.emit(_avr_lds(24, gr_ram))
        a.emit(_avr_and(24, 24))
        a.brne("ok_o")
        a.emit(_avr_ldi(24, 1))
        a.label("ok_o")
        a.emit(_avr_sts(ext_gr, 24))
        a.label("done")
        a.emit(_avr_pop(29))
        a.emit(_avr_pop(28))
        a.emit(_avr_jmp(fe["ee_load_end"] + 4))
        return a.link()

    ee_load_addr = pool.alloc_code(_mk_ee_load, "EEPROM Page1 开机加载钩子 (KEY + EXT_GR)")

    def _mk_ee_sync1(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_mov(22, 28))
        a.emit(_avr_ldi(24, 1))
        a.emit(_avr_call(ee_rd))
        a.emit(_avr_cp(24, 29))
        a.breq("s_ret")
        a.emit(_avr_mov(20, 29))
        a.emit(_avr_mov(22, 28))
        a.emit(_avr_ldi(24, 1))
        a.emit(_avr_jmp(ee_wr))
        a.label("s_ret")
        a.emit(_avr_ret())
        return a.link()

    ee_sync1_addr = pool.alloc_code(_mk_ee_sync1, "EEPROM Page1 单字节差异写辅助")

    def _mk_ee_save(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_ldi(28, 0))
        a.emit(_avr_lds(29, key_ram))
        a.emit(_avr_call(ee_sync1_addr))
        a.emit(_avr_ldi(28, 1))
        a.emit(_avr_lds(29, ext_gr))
        a.emit(_avr_call(ee_sync1_addr))
        a.emit(_avr_pop(29))
        a.emit(_avr_pop(28))
        a.emit(_avr_jmp(fe["ee_save_end"] + 4))
        return a.link()

    def _mk_ee_reset(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_sts(key_ram, 1))
        a.emit(_avr_ldi(29, 1))
        a.emit(_avr_sts(ext_gr, 29))
        a.emit(_avr_ldi(28, 1))
        a.emit(_avr_call(ee_sync1_addr))
        a.emit(_avr_ldi(28, 0))
        a.emit(_avr_ldi(29, 0))
        a.emit(_avr_call(ee_sync1_addr))
        a.emit(_avr_pop(29))
        a.emit(_avr_pop(28))
        a.emit(_avr_jmp(fe["ee_reset_end"] + 4))
        return a.link()

    ee_save_addr = pool.alloc_code(_mk_ee_save, "EEPROM Page1 保存钩子 (KEY + EXT_GR)")
    ee_reset_addr = pool.alloc_code(_mk_ee_reset, "EEPROM Page1 出厂复位钩子 (KEY + EXT_GR)")
    pop_orig = _avr_pop(29) + _avr_pop(28)
    patches.append((fe["ee_load_end"], pop_orig, _avr_jmp(ee_load_addr),
                    f"EEPROM 开机加载钩子 -> 0x{ee_load_addr:05X}"))
    patches.append((fe["ee_save_end"], pop_orig, _avr_jmp(ee_save_addr),
                    f"EEPROM 保存钩子 -> 0x{ee_save_addr:05X}"))
    patches.append((fe["ee_reset_end"], pop_orig, _avr_jmp(ee_reset_addr),
                    f"EEPROM 复位钩子 -> 0x{ee_reset_addr:05X}"))

    # 9) 16 组扩展：GR 按键循环 1..16（无线 44B 原位落入 gr_btn_addr<=46B + 光控 16B 独立分支）
    def _mk_gr_opt(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_lds(25, gr_ram))
        a.emit(_avr_inc(25))
        a.emit(_avr_cpi(25, 4))
        a.brcs("go_st")
        a.emit(_avr_ldi(25, 1))
        a.label("go_st")
        a.emit(_avr_sts(gr_ram, 25))
        a.emit(_avr_ret())
        return a.link()

    gr_opt_cave = pool.alloc_code(_mk_gr_opt, "GR 按键光控 1..3 保持原厂分支")
    gr_btn_orig = bytes.fromhex(fe["gr_btn_orig"])
    agb = _AvrAsm(fe["gr_btn_addr"])
    agb.emit(_avr_lds(24, fe["wireless_ram"]))
    agb.emit(_avr_and(24, 24))
    agb.breq("ret_l")
    agb.emit(_avr_cpi(24, 2))
    agb.brne("do_rf")
    agb.emit(_avr_jmp(gr_opt_cave))
    agb.label("do_rf")
    agb.emit(_avr_lds(25, ext_gr))
    agb.emit(_avr_inc(25))
    agb.emit(_avr_cpi(25, 17))
    agb.brcs("eg_ok")
    agb.emit(_avr_ldi(25, 1))
    agb.label("eg_ok")
    agb.emit(_avr_sts(ext_gr, 25))
    agb.emit(_avr_cpi(25, 6))
    agb.brcs("gr_st")
    agb.emit(_avr_ldi(25, 1))
    agb.label("gr_st")
    agb.emit(_avr_sts(gr_ram, 25))
    agb.label("ret_l")
    agb.emit(_avr_ret())
    gr_btn_new = agb.link()
    assert len(gr_btn_new) <= len(gr_btn_orig), (len(gr_btn_new), len(gr_btn_orig))
    gr_btn_new += _avr_nop() * ((len(gr_btn_orig) - len(gr_btn_new)) // 2)
    patches.append((fe["gr_btn_addr"], gr_btn_orig, gr_btn_new,
                    f"GR 按键 16 组扩展 (原位无线 1..16 + 光控 -> 0x{gr_opt_cave:05X})"))

    # draw_gr_sw 原位 28B <= 54B（1..6->A..F，7..16->0..9）
    dgs_orig = bytes.fromhex(fe["draw_gr_sw_orig"])
    adg = _AvrAsm(fe["draw_gr_sw"])
    adg.emit(_avr_cpi(20, 7))
    adg.brcc("do_dig")
    adg.emit(_avr_subi(20, 1))
    adg.rcall(fe["draw_gr_let_fn"])
    adg.rjmp(fe["draw_gr_after"])
    adg.label("do_dig")
    adg.emit(_avr_subi(20, 7))
    adg.emit(_avr_cpi(20, 10))
    adg.brcs("dig_ok")
    adg.emit(_avr_ldi(20, 0))
    adg.label("dig_ok")
    adg.emit(_avr_mov(22, 28))
    adg.emit(_avr_mov(24, 29))
    adg.rcall(fe.get("draw_mid_fn", small_dig))
    adg.rjmp(fe["draw_gr_after"])
    dgs_new = adg.link()
    assert len(dgs_new) <= len(dgs_orig)
    dgs_new += _avr_nop() * ((len(dgs_orig) - len(dgs_new)) // 2)
    patches.append((fe["draw_gr_sw"], dgs_orig, dgs_new,
                    "组框绘制扩展支持 16 组 (A..F 字母 + 0..9 数字居中)"))

    patches.append((
        fe["main_gr_lds"], bytes.fromhex(fe["main_gr_lds_orig"]),
        _avr_lds(20, ext_gr),
        f"主屏无线组显示读取 EXT_GR(0x{ext_gr:04X})",
    ))

    rf_new = _avr_lds(18, ext_gr) + _avr_ldi(19, 0) + _avr_subi(18, 0xF7) + _avr_andi(18, 0x0F)
    patches.append((
        fe["rf_match"], bytes.fromhex(fe["rf_match_orig"]), rf_new,
        "2.4G 0xA9 16 组匹配 (A..F=0x0A..0x0F, 0..9=0x00..0x09, ALL=0x50)",
    ))


# ---------------------------------------------------------------------------
# 通用 ATxmega AVR 三层纵深抗重放引擎（SPECK-64/128 12B 滚动码 + CC2500 物理层反制）
# ---------------------------------------------------------------------------
def _build_avr_speck64_128(base_pc: int) -> bytes:
    """纯 AVR 机器码 NSA 标准 27 轮 SPECK-64/128 块加密（266 B，零查表，100% 匹配 antireplay.py）。

    ABI::
        X (r27:r26) = &xy[8] in SRAM (小端: xy[0..3]=x 高32位, xy[4..7]=y 低32位, 原地写回)
        Z (r31:r30) = &k128[16] in 低 64KB Flash (k0..k3 小端)
    保护: r2..r17, r26..r29, r1(=0) 全程完好恢复；使用 12B 栈帧保存 lbuf[0..2]。
    """
    a = _AvrAsm(base_pc)
    saved = (8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 26, 27, 28, 29)
    for r in saved:
        a.emit(_avr_push(r))
    a.emit(_avr_in(28, 0x3D))
    a.emit(_avr_in(29, 0x3E))
    a.emit(_avr_sbiw(28, 12))
    a.emit(_avr_out(0x3D, 28))
    a.emit(_avr_out(0x3E, 29))

    for r in (16, 17, 18, 19):
        a.emit(_avr_lpm_z_inc(r))
    a.emit(_avr_movw(26, 28))
    a.emit(_avr_adiw(26, 1))
    a.emit(_avr_ldi(20, 12))
    a.label("cp_k")
    a.emit(_avr_lpm_z_inc(24))
    a.emit(_avr_st_x_inc(24))
    a.emit(_avr_dec(20))
    a.brne("cp_k")

    a.emit(_avr_movw(30, 28))
    a.emit(_avr_ldd_z(27, 15))
    a.emit(_avr_ldd_z(26, 16))
    for r in (8, 9, 10, 11, 12, 13, 14, 15):
        a.emit(_avr_ld_x_inc(r))

    a.emit(_avr_ldi(20, 0))
    a.emit(_avr_ldi(21, 0))

    a.label("rnd")
    a.emit(_avr_mov(0, 8))
    a.emit(_avr_mov(8, 9))
    a.emit(_avr_mov(9, 10))
    a.emit(_avr_mov(10, 11))
    a.emit(_avr_mov(11, 0))
    a.emit(_avr_add(8, 12))
    a.emit(_avr_adc(9, 13))
    a.emit(_avr_adc(10, 14))
    a.emit(_avr_adc(11, 15))
    a.emit(_avr_eor(8, 16))
    a.emit(_avr_eor(9, 17))
    a.emit(_avr_eor(10, 18))
    a.emit(_avr_eor(11, 19))

    a.emit(_avr_ldi(22, 3))
    a.label("rol_y")
    a.emit(_avr_lsl(12))
    a.emit(_avr_rol(13))
    a.emit(_avr_rol(14))
    a.emit(_avr_rol(15))
    a.emit(_avr_adc(12, 1))
    a.emit(_avr_dec(22))
    a.brne("rol_y")
    a.emit(_avr_eor(12, 8))
    a.emit(_avr_eor(13, 9))
    a.emit(_avr_eor(14, 10))
    a.emit(_avr_eor(15, 11))

    a.emit(_avr_cpi(20, 26))
    a.breq("done")

    a.emit(_avr_movw(30, 28))
    a.emit(_avr_add(30, 21))
    a.emit(_avr_adc(31, 1))
    a.emit(_avr_ldd_z(25, 1))
    a.emit(_avr_ldd_z(22, 2))
    a.emit(_avr_ldd_z(23, 3))
    a.emit(_avr_ldd_z(24, 4))
    a.emit(_avr_add(22, 16))
    a.emit(_avr_adc(23, 17))
    a.emit(_avr_adc(24, 18))
    a.emit(_avr_adc(25, 19))
    a.emit(_avr_eor(22, 20))
    a.emit(_avr_std_z(22, 1))
    a.emit(_avr_std_z(23, 2))
    a.emit(_avr_std_z(24, 3))
    a.emit(_avr_std_z(25, 4))

    a.emit(_avr_ldi(30, 3))
    a.label("rol_k")
    a.emit(_avr_lsl(16))
    a.emit(_avr_rol(17))
    a.emit(_avr_rol(18))
    a.emit(_avr_rol(19))
    a.emit(_avr_adc(16, 1))
    a.emit(_avr_dec(30))
    a.brne("rol_k")
    a.emit(_avr_eor(16, 22))
    a.emit(_avr_eor(17, 23))
    a.emit(_avr_eor(18, 24))
    a.emit(_avr_eor(19, 25))

    a.emit(_avr_subi(21, 0xFC))
    a.emit(_avr_cpi(21, 12))
    a.brne("idx_ok")
    a.emit(_avr_ldi(21, 0))
    a.label("idx_ok")
    a.emit(_avr_inc(20))
    a.rjmp("rnd")

    a.label("done")
    a.emit(_avr_movw(30, 28))
    a.emit(_avr_ldd_z(27, 15))
    a.emit(_avr_ldd_z(26, 16))
    for r in (8, 9, 10, 11, 12, 13, 14, 15):
        a.emit(_avr_st_x_inc(r))
    a.emit(_avr_adiw(28, 12))
    a.emit(_avr_out(0x3D, 28))
    a.emit(_avr_out(0x3E, 29))
    for r in reversed(saved):
        a.emit(_avr_pop(r))
    a.emit(_avr_ret())
    return a.link()


def _emit_avr_anti_replay(
    spec: dict,
    key: int,
    opts: dict,
    pool: _CavePool,
    patches: list[tuple[int, bytes, bytes, str]],
) -> int:
    """在大 Flash ATxmega AVR 机型上发射完整三层纵深抗重放引擎，返回 ar_sync_hook 地址。"""
    ar = spec["ar_ext"]
    flag_addr = spec["flag_addr"]
    id_addr = spec["id_addr"]
    wreg_fn = spec["write_reg_fn"]
    div_fn = spec["div_fn"]
    ch_ram = ar["ch_ram"]
    set_ch_addr = ar["set_ch_addr"]
    full_12b = (ar["tier"] == "full_speck12")
    tx_id = int(opts.get("tx_id", 0)) & 0x03

    # SRAM 布局（全部位于 __do_clear_bss 清零区；phy_only 档位零 SRAM 占用）
    sb = ar.get("sram_base", 0)
    atk_ram = sb + 0         # 1B
    tx_ctr_ram = sb + 1      # 3B
    last_ctr_ram = sb + 4    # 12B (4 slots x 3B)
    cand_ctr_ram = sb + 16   # 12B (4 slots x 3B)
    cand_val_ram = sb + 28   # 1B bitmask
    ar_buf = sb + 29         # 12B
    ar_xy = sb + 41          # 8B

    # 1) 三态同步字 + CC2500 物理层反制钩子 (KEY=0 OEM / KEY=1 ON / KEY=2 AR)
    def _mk_ar_sync(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_push(16))
        a.emit(_avr_push(17))
        a.emit(_avr_push(28))
        a.emit(_avr_mov(17, 24))
        a.emit(_avr_lds(16, flag_addr))
        a.emit(_avr_cpi(16, 1))
        a.brcs("do_oem")
        a.emit(_avr_ldi(22, key & 0xFF))
        a.emit(_avr_eor(22, 17))
        a.emit(_avr_ldi(23, (key >> 8) & 0xFF))
        a.rjmp("wr_sync")
        a.label("do_oem")
        a.emit(_avr_mov(22, 17))
        a.emit(_avr_ldi(23, 0))
        a.emit(_avr_subi(22, 0xFF))
        a.emit(_avr_sbci(23, 0xFF))
        a.emit(_avr_ldi(24, common.ID_NUMERATOR & 0xFF))
        a.emit(_avr_ldi(25, (common.ID_NUMERATOR >> 8) & 0xFF))
        a.emit(_avr_call(div_fn))
        a.label("wr_sync")
        a.emit(_avr_mov(28, 22))
        a.emit(_avr_mov(22, 23))
        a.emit(_avr_ldi(24, 0x04))
        a.emit(_avr_call(wreg_fn))
        a.emit(_avr_mov(22, 28))
        a.emit(_avr_ldi(24, 0x05))
        a.emit(_avr_call(wreg_fn))
        a.emit(_avr_cpi(16, 0x02))
        a.breq("ar_phy")
        a.emit(_avr_ldi(22, 0x00)); a.emit(_avr_ldi(24, 0x08)); a.emit(_avr_call(wreg_fn))
        a.emit(_avr_ldi(22, 0x22)); a.emit(_avr_ldi(24, 0x13)); a.emit(_avr_call(wreg_fn))
        if full_12b:
            a.emit(_avr_ldi(22, 0x04)); a.emit(_avr_ldi(24, 0x06)); a.emit(_avr_call(wreg_fn))
        a.rjmp("sync_ch")
        a.label("ar_phy")
        a.emit(_avr_ldi(22, antireplay.CC2500_WHITE_DATA_BIT)); a.emit(_avr_ldi(24, 0x08)); a.emit(_avr_call(wreg_fn))
        a.emit(_avr_ldi(22, 0x42)); a.emit(_avr_ldi(24, 0x13)); a.emit(_avr_call(wreg_fn))
        if full_12b:
            a.emit(_avr_ldi(22, antireplay.SECURE_PKTLEN)); a.emit(_avr_ldi(24, 0x06)); a.emit(_avr_call(wreg_fn))
        a.label("sync_ch")
        a.emit(_avr_lds(24, ch_ram))
        a.emit(_avr_call(set_ch_addr))
        a.emit(_avr_pop(28))
        a.emit(_avr_pop(17))
        a.emit(_avr_pop(16))
        a.emit(_avr_ret())
        return a.link()

    ar_sync_addr = pool.alloc_code(_mk_ar_sync, "抗重放三态 SYNC + CC2500 白化/8B前导/PKTLEN/频偏刷新")

    # 3) set_ch 密钥合法 ISM 频偏钩子 (FREQ2:FREQ1:FREQ0 += derive_cc2500_freq_delta(key))
    delta24 = antireplay.derive_cc2500_freq_delta(key)
    neg_d = (-delta24) & 0xFFFFFF
    nd0, nd1, nd2 = neg_d & 0xFF, (neg_d >> 8) & 0xFF, (neg_d >> 16) & 0xFF
    f2_lo, f2_hi = _avr_neg16(ar["f2_tbl"])
    f1_lo, f1_hi = _avr_neg16(ar["f1_tbl"])
    f0_lo, f0_hi = _avr_neg16(ar["f0_tbl"])

    def _mk_ar_set_ch(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_push(16))
        a.emit(_avr_push(17))
        # Load f2 -> r17, f1 -> r16, f0 -> r28 (after using r29:r28 = ch)
        a.emit(_avr_movw(30, 28)); a.emit(_avr_subi(30, f2_lo)); a.emit(_avr_sbci(31, f2_hi)); a.emit(_avr_ldd_z(17, 0))
        a.emit(_avr_movw(30, 28)); a.emit(_avr_subi(30, f1_lo)); a.emit(_avr_sbci(31, f1_hi)); a.emit(_avr_ldd_z(16, 0))
        a.emit(_avr_movw(30, 28)); a.emit(_avr_subi(30, f0_lo)); a.emit(_avr_sbci(31, f0_hi)); a.emit(_avr_ldd_z(28, 0))
        a.emit(_avr_lds(24, flag_addr))
        a.emit(_avr_cpi(24, 0x02))
        a.brne("wr_f")
        # 24-bit add delta24 == subtract neg_d
        a.emit(_avr_subi(28, nd0))
        a.emit(_avr_sbci(16, nd1))
        a.emit(_avr_sbci(17, nd2))
        a.label("wr_f")
        a.emit(_avr_mov(22, 17)); a.emit(_avr_ldi(24, 0x0D)); a.emit(_avr_call(wreg_fn))
        a.emit(_avr_mov(22, 16)); a.emit(_avr_ldi(24, 0x0E)); a.emit(_avr_call(wreg_fn))
        a.emit(_avr_mov(22, 28)); a.emit(_avr_ldi(24, 0x0F)); a.emit(_avr_call(wreg_fn))
        a.emit(_avr_pop(17))
        a.emit(_avr_pop(16))
        a.emit(_avr_ret())
        return a.link()

    ar_set_ch_addr = pool.alloc_code(_mk_ar_set_ch, "CC2500 set_ch 密钥频偏钩子 (KEY==2 叠加 ISM 频偏)")
    sc_orig = bytes.fromhex(ar["set_ch_body_orig"])
    sc_new = _avr_call(ar_set_ch_addr) + _avr_nop() * ((len(sc_orig) - 4) // 2)
    patches.append((ar["set_ch_body_start"], sc_orig, sc_new,
                    f"set_ch 频率写入挂钩 @0x{ar['set_ch_body_start']:05X} -> 0x{ar_set_ch_addr:05X}"))

    if not full_12b:
        return ar_sync_addr

    # 3b) 128-bit SPECK 主密钥放低 64KB Flash (16B)
    k128 = antireplay.derive_master_key_128(key)
    k128_blob = struct.pack("<4I", *k128)
    k128_addr = pool.alloc_fixed(k128_blob, "SPECK-64/128 派生主密钥 K128 (16B)", prefer="spd")

    # 4) CC2500_WriteReg 入口锁 PKTLEN=12（当 KEY==2 时封堵一切 PKTLEN=1/2/4 盲闪绕过！）
    wreg_orig = bytes.fromhex(ar["wreg_hdr_orig"])
    def _mk_wreg_lock(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_cpi(24, 0x06))
        a.brne("w_orig")
        a.emit(_avr_lds(25, flag_addr))
        a.emit(_avr_cpi(25, 0x02))
        a.brne("w_orig")
        a.emit(_avr_ldi(22, antireplay.SECURE_PKTLEN))
        a.label("w_orig")
        a.emit(wreg_orig)
        a.emit(_avr_jmp(wreg_fn + len(wreg_orig)))
        return a.link()

    wreg_lock_addr = pool.alloc_code(_mk_wreg_lock, "CC2500 WriteReg PKTLEN=12 锁（封堵 1B 盲闪绕过）")
    wreg_new = _avr_jmp(wreg_lock_addr) + _avr_nop() * ((len(wreg_orig) - 4) // 2)
    patches.append((wreg_fn, wreg_orig, wreg_new,
                    f"CC2500_WriteReg 入口 PKTLEN=12 锁 -> 0x{wreg_lock_addr:05X}"))

    # 4b) TX 设备 WriteCmd(0x3B=SFTX) +600µs PA 保护：防止 26B 抗重放帧 (832µs) 空中未发完即关 PA！
    if ar.get("tx_fifo_addr"):
        wcmd_fn = spec["write_cmd_fn"]
        wcmd_orig = bytes.fromhex(ar.get("wcmd_hdr_orig", "f5cf0895"))
        wcmd_body = wcmd_fn - 20
        def _mk_wcmd_pa_guard(addr: int) -> bytes:
            a = _AvrAsm(addr)
            a.emit(_avr_cpi(24, 0x3B))
            a.brne("wc_go")
            a.emit(_avr_lds(25, flag_addr))
            a.emit(_avr_cpi(25, 0x02))
            a.brne("wc_go")
            a.emit(_avr_push(24))
            a.emit(_avr_ldi(24, 0x58))
            a.emit(_avr_ldi(25, 0x02))
            a.emit(_avr_call(spec["delay_fn"]))
            a.emit(_avr_pop(24))
            a.label("wc_go")
            a.emit(_avr_jmp(wcmd_body))
            return a.link()

        wcmd_guard_addr = pool.alloc_code(_mk_wcmd_pa_guard, "CC2500 WriteCmd(SFTX) +600µs 抗重放 PA 发送完整保护")
        patches.append((wcmd_fn, wcmd_orig, _avr_jmp(wcmd_guard_addr),
                        f"CC2500_WriteCmd SFTX PA 保护 @0x{wcmd_fn:05X} -> 0x{wcmd_guard_addr:05X}"))

    # 5) 纯 AVR SPECK-64/128 加密核 (266B) + 共享 KS / MAC 子程序
    speck_addr = pool.alloc_code(_build_avr_speck64_128, "AVR SPECK-64/128 27 轮加密核 (NSA 标准)")

    def _mk_ks_fn(addr: int) -> bytes:
        """由 AR_BUF[4..7](ctr0..2,meta) + ch + id 计算 Block 1 -> AR_XY[0..3]=ks_hi, [4..7]=ks_lo。"""
        a = _AvrAsm(addr)
        a.emit(_avr_lds(24, ar_buf + 7)); a.emit(_avr_sts(ar_xy + 0, 24))
        a.emit(_avr_lds(24, ar_buf + 4)); a.emit(_avr_sts(ar_xy + 1, 24))
        a.emit(_avr_lds(24, ar_buf + 5)); a.emit(_avr_sts(ar_xy + 2, 24))
        a.emit(_avr_lds(24, ar_buf + 6)); a.emit(_avr_sts(ar_xy + 3, 24))
        a.emit(_avr_ldi(24, 0x5A)); a.emit(_avr_sts(ar_xy + 4, 24))
        a.emit(_avr_ldi(24, 0xA5)); a.emit(_avr_sts(ar_xy + 5, 24))
        a.emit(_avr_lds(24, id_addr)); a.emit(_avr_sts(ar_xy + 6, 24))
        a.emit(_avr_lds(24, ch_ram)); a.emit(_avr_inc(24)); a.emit(_avr_sts(ar_xy + 7, 24))
        a.emit(_avr_ldi(26, _avr_lo8(ar_xy))); a.emit(_avr_ldi(27, _avr_hi8(ar_xy)))
        a.emit(_avr_ldi(30, _avr_lo8(k128_addr))); a.emit(_avr_ldi(31, _avr_hi8(k128_addr)))
        a.emit(_avr_jmp(speck_addr))
        return a.link()

    def _mk_tag_fn(addr: int) -> bytes:
        """在 AR_XY 持有 (ks_hi, ks_lo) 且 AR_BUF[0..3]=cipher4 时计算 32-bit MAC -> AR_XY[0..3]。"""
        a = _AvrAsm(addr)
        # x2 = ks_hi ^ cipher4 (AR_XY[0..3] ^= AR_BUF[0..3])
        for i in range(4):
            a.emit(_avr_lds(24, ar_xy + i))
            a.emit(_avr_lds(25, ar_buf + i))
            a.emit(_avr_eor(24, 25))
            a.emit(_avr_sts(ar_xy + i, 24))
        # y2 = ks_lo ^ x1 (x1 bytes = AR_BUF[7], AR_BUF[4], AR_BUF[5], AR_BUF[6])
        for i, src in enumerate((7, 4, 5, 6)):
            a.emit(_avr_lds(24, ar_xy + 4 + i))
            a.emit(_avr_lds(25, ar_buf + src))
            a.emit(_avr_eor(24, 25))
            a.emit(_avr_sts(ar_xy + 4 + i, 24))
        a.emit(_avr_ldi(26, _avr_lo8(ar_xy))); a.emit(_avr_ldi(27, _avr_hi8(ar_xy)))
        a.emit(_avr_ldi(30, _avr_lo8(k128_addr))); a.emit(_avr_ldi(31, _avr_hi8(k128_addr)))
        a.emit(_avr_call(speck_addr))
        # TAG = tag_lo ^ tag_hi -> store into AR_XY[0..3]
        for i in range(4):
            a.emit(_avr_lds(24, ar_xy + i))
            a.emit(_avr_lds(25, ar_xy + 4 + i))
            a.emit(_avr_eor(24, 25))
            a.emit(_avr_sts(ar_xy + i, 24))
        a.emit(_avr_ret())
        return a.link()

    ar_ks_fn = pool.alloc_code(_mk_ks_fn, "抗重放 SPECK Block1 流密钥 KS 生成子程序")
    ar_tag_fn = pool.alloc_code(_mk_tag_fn, "抗重放 SPECK Block2 32-bit MAC TAG 生成子程序")

    # 6) TX 12B 安全帧打包钩子 (拦截 WriteTXFIFO(buf=r25:r24, len=r22))
    if ar.get("tx_fifo_addr"):
        wb_fn = ar["write_burst_fn"]
        def _mk_ar_tx(addr: int) -> bytes:
            a = _AvrAsm(addr)
            a.emit(_avr_lds(20, flag_addr))
            a.emit(_avr_cpi(20, 0x02))
            a.breq("tx_ar")
            a.emit(_avr_mov(20, 22))
            a.emit(_avr_movw(22, 24))
            a.emit(_avr_ldi(24, 0x7F))
            a.emit(_avr_jmp(wb_fn))
            a.label("tx_ar")
            a.emit(_avr_push(16))
            a.emit(_avr_push(28))
            a.emit(_avr_push(29))
            # Clear AR_BUF[0..3] then copy min(len, 4) bytes from buf (r25:r24)
            a.emit(_avr_sts(ar_buf + 0, 1))
            a.emit(_avr_sts(ar_buf + 1, 1))
            a.emit(_avr_sts(ar_buf + 2, 1))
            a.emit(_avr_sts(ar_buf + 3, 1))
            a.emit(_avr_mov(16, 22))     # save orig len
            a.emit(_avr_cpi(22, 5))
            a.brcs("len_ok")
            a.emit(_avr_ldi(22, 4))
            a.label("len_ok")
            a.emit(_avr_and(22, 22))
            a.breq("cp_done")
            a.emit(_avr_movw(30, 24))
            a.emit(_avr_ldi(26, _avr_lo8(ar_buf)))
            a.emit(_avr_ldi(27, _avr_hi8(ar_buf)))
            a.label("cp_lp")
            a.emit(_avr_ld_z_inc(24))
            a.emit(_avr_st_x_inc(24))
            a.emit(_avr_dec(22))
            a.brne("cp_lp")
            a.label("cp_done")
            # Increment 24-bit TX_CTR (never 0) -> AR_BUF[4..6]
            a.emit(_avr_lds(20, tx_ctr_ram + 0))
            a.emit(_avr_lds(21, tx_ctr_ram + 1))
            a.emit(_avr_lds(22, tx_ctr_ram + 2))
            a.emit(_avr_subi(20, 0xFF))
            a.emit(_avr_sbci(21, 0xFF))
            a.emit(_avr_sbci(22, 0xFF))
            a.emit(_avr_mov(24, 20)); a.emit(_avr_or(24, 21)); a.emit(_avr_or(24, 22))
            a.brne("ctr_nz")
            a.emit(_avr_ldi(20, 1))
            a.label("ctr_nz")
            a.emit(_avr_sts(tx_ctr_ram + 0, 20)); a.emit(_avr_sts(ar_buf + 4, 20))
            a.emit(_avr_sts(tx_ctr_ram + 1, 21)); a.emit(_avr_sts(ar_buf + 5, 21))
            a.emit(_avr_sts(tx_ctr_ram + 2, 22)); a.emit(_avr_sts(ar_buf + 6, 22))
            # meta = (flags << 2) | tx_id; flags=0 when orig_len==4 (100% compatible with antireplay.py!)
            a.emit(_avr_ldi(24, tx_id))
            a.emit(_avr_cpi(16, 4))
            a.breq("meta_ok")
            a.emit(_avr_mov(25, 16))
            a.emit(_avr_lsl(25)); a.emit(_avr_lsl(25))
            a.emit(_avr_or(24, 25))
            a.label("meta_ok")
            a.emit(_avr_sts(ar_buf + 7, 24))
            # Block 1 -> KS -> AR_BUF[0..3] ^= AR_XY[4..7]
            a.emit(_avr_call(ar_ks_fn))
            for i in range(4):
                a.emit(_avr_lds(24, ar_buf + i))
                a.emit(_avr_lds(25, ar_xy + 4 + i))
                a.emit(_avr_eor(24, 25))
                a.emit(_avr_sts(ar_buf + i, 24))
            # Block 2 -> TAG -> AR_BUF[8..11]
            a.emit(_avr_call(ar_tag_fn))
            for i in range(4):
                a.emit(_avr_lds(24, ar_xy + i))
                a.emit(_avr_sts(ar_buf + 8 + i, 24))
            # Send 12B via write_burst_fn(0x7F, &AR_BUF, 12)
            a.emit(_avr_ldi(20, antireplay.SECURE_PKTLEN))
            a.emit(_avr_ldi(22, _avr_lo8(ar_buf)))
            a.emit(_avr_ldi(23, _avr_hi8(ar_buf)))
            a.emit(_avr_ldi(24, 0x7F))
            a.emit(_avr_call(wb_fn))
            a.emit(_avr_pop(29))
            a.emit(_avr_pop(28))
            a.emit(_avr_pop(16))
            a.emit(_avr_ret())
            return a.link()

        ar_tx_addr = pool.alloc_code(_mk_ar_tx, "抗重放 TX 12B SPECK-64/128 打包钩子")
        tx_orig = bytes.fromhex(ar["tx_fifo_orig"])
        tx_new = _avr_jmp(ar_tx_addr) + _avr_nop() * ((len(tx_orig) - 4) // 2)
        patches.append((ar["tx_fifo_addr"], tx_orig, tx_new,
                        f"CC2500 WriteTXFIFO 抗重放 12B 加密打包 -> 0x{ar_tx_addr:05X}"))

    # 7) RX 12B 安全帧验签 + 4 机位 4096 滑动窗 + KeeLoq 双帧重同步 + ATK 告警钩子（模块化拆分 <=230B/块）
    if ar.get("rx_fifo_addr"):
        rb_fn = ar["read_burst_fn"]
        lc_lo, lc_hi = _avr_neg16(last_ctr_ram)
        cc_lo, cc_hi = _avr_neg16(cand_ctr_ram)

        def _mk_ar_rx_win(addr: int) -> bytes:
            """子程序：检查 AR_BUF[4..7] 4 机位 4096 滑动窗 + KeeLoq 双帧重同步；返回 r24=1(接受)/0(拒收)，保 r12..r16,Y。"""
            a = _AvrAsm(addr)
            # slot = meta & 3 -> r17 = slot*3, r19 = 1<<slot
            a.emit(_avr_lds(24, ar_buf + 7))
            a.emit(_avr_andi(24, 0x03))
            a.emit(_avr_mov(17, 24))
            a.emit(_avr_add(17, 24))
            a.emit(_avr_add(17, 24))
            a.emit(_avr_ldi(19, 1))
            a.emit(_avr_and(24, 24))
            a.breq("bit_ok")
            a.label("bit_lp")
            a.emit(_avr_lsl(19))
            a.emit(_avr_dec(24))
            a.brne("bit_lp")
            a.label("bit_ok")
            # rx_ctr -> (r20, r21, r22); Z = &LAST_CTR[slot]
            a.emit(_avr_lds(20, ar_buf + 4))
            a.emit(_avr_lds(21, ar_buf + 5))
            a.emit(_avr_lds(22, ar_buf + 6))
            # 24-bit 顶格防永锁拦截 (rx_ctr >= 0xFFFF00 <=> r21==0xFF && r22==0xFF)
            a.emit(_avr_mov(26, 21))
            a.emit(_avr_and(26, 22))
            a.emit(_avr_cpi(26, 0xFF))
            a.breq("do_replay")
            a.emit(_avr_mov(30, 17)); a.emit(_avr_ldi(31, 0))
            a.emit(_avr_subi(30, lc_lo)); a.emit(_avr_sbci(31, lc_hi))
            # diff = rx_ctr - prev into (r23, r24, r25) using r26 as temp
            a.emit(_avr_mov(23, 20)); a.emit(_avr_ldd_z(26, 0)); a.emit(_avr_sub(23, 26))
            a.emit(_avr_mov(24, 21)); a.emit(_avr_ldd_z(26, 1)); a.emit(_avr_sbc(24, 26))
            a.emit(_avr_mov(25, 22)); a.emit(_avr_ldd_z(26, 2)); a.emit(_avr_sbc(25, 26))
            a.brcs("do_replay")          # rx_ctr < prev -> REPLAY!
            a.emit(_avr_mov(26, 23)); a.emit(_avr_or(26, 24)); a.emit(_avr_or(26, 25))
            a.breq("do_replay")          # rx_ctr == prev -> REPLAY!
            # Check diff <= 4096 (0x001000): diff < 0x001001?
            a.emit(_avr_cpi(23, 0x01))
            a.emit(_avr_ldi(26, 0x10))
            a.emit(_avr_cpc(24, 26))
            a.emit(_avr_cpc(25, 1))
            a.brcs("do_accept")          # 1 <= diff <= 4096 -> ACCEPT!

            # diff > 4096 -> KeeLoq 2-frame resync! Z = &CAND_CTR[slot]
            a.emit(_avr_mov(30, 17)); a.emit(_avr_ldi(31, 0))
            a.emit(_avr_subi(30, cc_lo)); a.emit(_avr_sbci(31, cc_hi))
            a.emit(_avr_lds(26, cand_val_ram))
            a.emit(_avr_and(26, 19))
            a.breq("arm_cand")
            a.emit(_avr_ldd_z(23, 0)); a.emit(_avr_ldd_z(24, 1)); a.emit(_avr_ldd_z(25, 2))
            a.emit(_avr_subi(23, 0xFF)); a.emit(_avr_sbci(24, 0xFF)); a.emit(_avr_sbci(25, 0xFF))
            a.emit(_avr_cp(20, 23)); a.brne("arm_cand")
            a.emit(_avr_cp(21, 24)); a.brne("arm_cand")
            a.emit(_avr_cp(22, 25)); a.breq("do_accept")

            a.label("arm_cand")
            a.emit(_avr_std_z(20, 0)); a.emit(_avr_std_z(21, 1)); a.emit(_avr_std_z(22, 2))
            a.emit(_avr_lds(26, cand_val_ram))
            a.emit(_avr_or(26, 19))
            a.emit(_avr_sts(cand_val_ram, 26))
            a.emit(_avr_ldi(24, 0))
            a.emit(_avr_ret())

            a.label("do_replay")
            a.emit(_avr_com(19))
            a.emit(_avr_lds(26, cand_val_ram))
            a.emit(_avr_and(26, 19))
            a.emit(_avr_sts(cand_val_ram, 26))
            a.emit(_avr_ldi(24, 1))
            a.emit(_avr_sts(atk_ram, 24))
            a.emit(_avr_ldi(24, 0))
            a.emit(_avr_ret())

            a.label("do_accept")
            a.emit(_avr_mov(30, 17)); a.emit(_avr_ldi(31, 0))
            a.emit(_avr_subi(30, lc_lo)); a.emit(_avr_sbci(31, lc_hi))
            a.emit(_avr_std_z(20, 0)); a.emit(_avr_std_z(21, 1)); a.emit(_avr_std_z(22, 2))
            a.emit(_avr_com(19))
            a.emit(_avr_lds(26, cand_val_ram))
            a.emit(_avr_and(26, 19))
            a.emit(_avr_sts(cand_val_ram, 26))
            a.emit(_avr_sts(atk_ram, 1))
            a.emit(_avr_ldi(24, 1))
            a.emit(_avr_ret())
            return a.link()

        ar_rx_win_fn = pool.alloc_code(_mk_ar_rx_win, "抗重放 RX 4096 滑动窗 + KeeLoq 重同步子程序")

        def _mk_ar_rx_clean(addr: int) -> bytes:
            a = _AvrAsm(addr)
            a.emit(_avr_lds(20, flag_addr))
            a.emit(_avr_cpi(20, 0x02))
            a.breq("rx_ar")
            a.emit(_avr_mov(20, 22))
            a.emit(_avr_movw(22, 24))
            a.emit(_avr_ldi(24, 0xFF))
            a.emit(_avr_jmp(rb_fn))
            a.label("rx_ar")
            saved_rx = (12, 13, 14, 15, 16, 17, 28, 29)
            for r in saved_rx:
                a.emit(_avr_push(r))
            a.emit(_avr_movw(28, 24))    # Y = caller buf
            a.emit(_avr_mov(16, 22))     # r16 = caller len
            a.emit(_avr_ldi(20, antireplay.SECURE_PKTLEN))
            a.emit(_avr_ldi(22, _avr_lo8(ar_buf)))
            a.emit(_avr_ldi(23, _avr_hi8(ar_buf)))
            a.emit(_avr_ldi(24, 0xFF))
            a.emit(_avr_call(rb_fn))
            # Block 1 -> save ks_lo (AR_XY[4..7]) in r12..r15
            a.emit(_avr_call(ar_ks_fn))
            a.emit(_avr_lds(12, ar_xy + 4))
            a.emit(_avr_lds(13, ar_xy + 5))
            a.emit(_avr_lds(14, ar_xy + 6))
            a.emit(_avr_lds(15, ar_xy + 7))
            # Block 2 -> TAG in AR_XY[0..3]; constant-time compare with AR_BUF[8..11]
            a.emit(_avr_call(ar_tag_fn))
            a.emit(_avr_ldi(17, 0))
            for i in range(4):
                a.emit(_avr_lds(24, ar_xy + i))
                a.emit(_avr_lds(25, ar_buf + 8 + i))
                a.emit(_avr_eor(24, 25))
                a.emit(_avr_or(17, 24))
            a.emit(_avr_and(17, 17))
            a.breq("mac_ok")
            a.emit(_avr_ldi(24, 1))
            a.emit(_avr_sts(atk_ram, 24))
            a.rjmp("zero_out")

            a.label("mac_ok")
            a.emit(_avr_call(ar_rx_win_fn))
            a.emit(_avr_and(24, 24))
            a.brne("do_dec")

            a.label("zero_out")
            a.emit(_avr_and(16, 16))
            a.breq("rx_ret")
            a.emit(_avr_movw(30, 28))
            a.label("z_lp")
            a.emit(_avr_st_z_inc(1))
            a.emit(_avr_dec(16))
            a.brne("z_lp")
            a.rjmp("rx_ret")

            a.label("do_dec")
            for i, kr in enumerate((12, 13, 14, 15)):
                a.emit(_avr_lds(24, ar_buf + i))
                a.emit(_avr_eor(24, kr))
                a.emit(_avr_sts(ar_buf + i, 24))
            a.emit(_avr_cpi(16, 5))
            a.brcs("rlen_ok")
            a.emit(_avr_ldi(16, 4))
            a.label("rlen_ok")
            a.emit(_avr_and(16, 16))
            a.breq("rx_ret")
            a.emit(_avr_ldi(26, _avr_lo8(ar_buf)))
            a.emit(_avr_ldi(27, _avr_hi8(ar_buf)))
            a.emit(_avr_movw(30, 28))
            a.label("out_lp")
            a.emit(_avr_ld_x_inc(24))
            a.emit(_avr_st_z_inc(24))
            a.emit(_avr_dec(16))
            a.brne("out_lp")

            a.label("rx_ret")
            for r in reversed(saved_rx):
                a.emit(_avr_pop(r))
            a.emit(_avr_ret())
            return a.link()

        ar_rx_addr = pool.alloc_code(_mk_ar_rx_clean, "抗重放 RX 12B 验签与解密主钩子")
        rx_orig = bytes.fromhex(ar["rx_fifo_orig"])
        rx_new = _avr_jmp(ar_rx_addr) + _avr_nop() * ((len(rx_orig) - 4) // 2)
        patches.append((ar["rx_fifo_addr"], rx_orig, rx_new,
                        f"CC2500 ReadRXFIFO 抗重放 12B 验签/解密 -> 0x{ar_rx_addr:05X}"))

    return ar_sync_addr


# ---------------------------------------------------------------------------
# Family B (12 款热靴灯 + AD360II C/N) 全扩展补丁发射器
# ---------------------------------------------------------------------------
def _emit_famb_flash_ext(
    spec: dict,
    pool: _CavePool,
    patches: list[tuple[int, bytes, bytes, str]],
    use_1024: bool,
    use_11: bool,
    use_ar: bool,
) -> None:
    """Family B 12 型号全扩展：独立 C.Fn KEY(OFF/ON/AR) + 独立 C.Fn OPT + 16 组 + Ver 9.1.2
    + MASTER->TX / SLAVE->RX + EEPROM Page1 + Master TX 拨盘 + small_pwr_disp + RF 6-step 取整修复。"""
    fe = spec["flash_ext"]
    ps = spec["power_spec"]
    n_orig = fe["cfn_count_orig"]
    cfn_sel = fe["cfn_sel_ram"]
    key_ram = fe["key_ram"]
    ext_gr = fe["ext_gr_ram"]
    opt_ram = fe.get("opt_ram")
    has_opt = opt_ram is not None
    w_ram = fe["wireless_ram"]
    gr_ram = fe["gr_ram"]
    gr_1b = fe["gr_1based"]
    draw_ch = fe["draw_char_fn"]
    draw_sym = fe["draw_sym_fn"]
    draw_sm = fe["draw_sm_fn"]
    draw_mid = fe["draw_mid_fn"]
    draw_bgr = fe["draw_big_gr_fn"]
    ee_rd = fe["ee_rd_fn"]
    ee_wr = fe["ee_wr_fn"]
    key_max = 3 if (use_ar and spec.get("ar_ext")) else 2  # 3 态 (0=OFF,1=ON,2=AR) 或 2 态 (0=OFF,1=ON)

    # 1) 紧凑重写 small_pwr_disp（原位占据 spd 洞前 ~230B，剩余 ~350B 自动供给低 64KB 常量表！）
    spd_dig_tbl = bytes([
        1, 0xFF, 0xFF,   # 1/1
        2, 0xFF, 0xFF,   # 1/2
        4, 0xFF, 0xFF,   # 1/4
        8, 0xFF, 0xFF,   # 1/8
        1, 6, 0xFF,      # 1/16
        3, 2, 0xFF,      # 1/32
        6, 4, 0xFF,      # 1/64
        1, 2, 8,         # 1/128
        2, 5, 6,         # 1/256
        5, 1, 2,         # 1/512
    ])
    spd_tbl_addr = pool.alloc_fixed(spd_dig_tbl, "small_pwr_disp 分母数字表 (1/1..1/512)", prefer="p2i")
    st_lo, st_hi = _avr_neg16(spd_tbl_addr)

    def _mk_spd(addr: int) -> bytes:
        # 入口约定: r17 = page, r28 = x, r20 = pwr_val; 出口: jmp spd_done
        a = _AvrAsm(addr)
        a.emit(_avr_mov(29, 17))
        a.emit(_avr_dec(29))  # r29 = page - 1 (分子/符号页)
        a.emit(_avr_cpi(20, 0xFF))
        a.brne("not_off")
        # Draw "OFF" @ x-10, x-17, x-24
        for dx, gl in ((10, 0x18), (17, 0x0F), (24, 0x0F)):
            a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, dx))
            a.emit(_avr_ldi(20, gl)); a.emit(_avr_mov(24, 17)); a.emit(_avr_call(draw_mid))
        a.emit(_avr_jmp(fe["spd_done"]))

        a.label("not_off")
        if use_11:
            a.emit(_avr_and(20, 20))
            a.brne("not_11")
            a.emit(_avr_lds(24, ps["od11_flag"]))
            a.emit(_avr_cpi(24, 0x01))
            a.brne("not_11")
            a.emit(_avr_lds(24, ps["multi_ram"]))
            a.emit(_avr_cpi(24, 0x02))
            a.breq("not_11")
            # Draw "1.1/1" cleanly (width 26px, zero clipping)
            a.emit(_avr_ldi(20, 1)); a.emit(_avr_mov(22, 28)); a.emit(_avr_mov(24, 29)); a.emit(_avr_call(draw_sm))
            a.emit(_avr_ldi(20, 0x3F)); a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, 5)); a.emit(_avr_mov(24, 29)); a.emit(_avr_call(draw_sym))
            a.emit(_avr_ldi(20, 1)); a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, 8)); a.emit(_avr_mov(24, 29)); a.emit(_avr_call(draw_sm))
            a.emit(_avr_ldi(20, 0x3E)); a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, 13)); a.emit(_avr_mov(24, 29)); a.emit(_avr_call(draw_sym))
            a.emit(_avr_ldi(20, 1)); a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, 18)); a.emit(_avr_mov(24, 17)); a.emit(_avr_call(draw_mid))
            a.emit(_avr_jmp(fe["spd_done"]))

        a.label("not_11")
        # pwr (r20) -> step_idx (r16) in 0..30 (fallback 30)
        _emit_pwr_to_idx(a, ps["is_8ev"], 20, 16, 25, "bad_pwr")
        a.rjmp("idx_ok")
        a.label("bad_pwr")
        a.emit(_avr_ldi(16, 30 if use_1024 else ps["oem_max_idx"]))
        a.label("idx_ok")
        # Draw "1/" prefix: '1' @x, '/' @x-5 on page r29
        a.emit(_avr_ldi(20, 1)); a.emit(_avr_mov(22, 28)); a.emit(_avr_mov(24, 29)); a.emit(_avr_call(draw_sm))
        a.emit(_avr_ldi(20, 0x3E)); a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, 5)); a.emit(_avr_mov(24, 29)); a.emit(_avr_call(draw_sym))
        # Compute ev (r14) in 0..10 and frac (r15) in {0, 3, 7} from step_idx (r16)
        a.emit(_avr_eor(14, 14))
        a.emit(_avr_eor(15, 15))
        a.emit(_avr_and(16, 16))
        a.breq("ev_ready")
        a.emit(_avr_subi(16, 0xFE))  # r16 = step_idx + 2 (3..32)
        a.label("div3")
        a.emit(_avr_cpi(16, 3))
        a.brcs("div3_end")
        a.emit(_avr_subi(16, 3))
        a.emit(_avr_inc(14))
        a.rjmp("div3")
        a.label("div3_end")
        # rem in r16: 0->frac=7, 1->frac=3, 2->frac=0
        a.emit(_avr_cpi(16, 2))
        a.breq("ev_ready")
        a.emit(_avr_ldi(24, 7))
        a.emit(_avr_and(16, 16))
        a.breq("set_fr")
        a.emit(_avr_ldi(24, 3))
        a.label("set_fr")
        a.emit(_avr_mov(15, 24))

        a.label("ev_ready")
        a.emit(_avr_ldi(24, 10))
        a.emit(_avr_cp(14, 24))
        a.brne("ev_lt10")
        # 1/1024: 4 mid digits '1','0','2','4' @ x-10, x-17, x-24, x-31; 右移 +0.x 起点 7px 防与 '4' 重叠!
        for dx, dg in ((10, 1), (17, 0), (24, 2), (31, 4)):
            a.emit(_avr_ldi(20, dg)); a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, dx))
            a.emit(_avr_mov(24, 17)); a.emit(_avr_call(draw_mid))
        a.emit(_avr_subi(28, 7))
        a.rjmp("chk_fr")

        a.label("ev_lt10")
        # Z = spd_tbl_addr + ev * 3 -> read 3 digits into r13, r14, r16
        a.emit(_avr_mov(30, 14)); a.emit(_avr_add(30, 14)); a.emit(_avr_add(30, 14))
        a.emit(_avr_ldi(31, 0)); a.emit(_avr_subi(30, st_lo)); a.emit(_avr_sbci(31, st_hi))
        a.emit(_avr_lpm_z_inc(13))
        a.emit(_avr_lpm_z_inc(14))
        a.emit(_avr_lpm_z(16))
        # Draw d0 @ x-10, d1 @ x-17 (if != 0xFF), d2 @ x-24 (if != 0xFF)
        a.emit(_avr_mov(20, 13)); a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, 10)); a.emit(_avr_mov(24, 17)); a.emit(_avr_call(draw_mid))
        a.emit(_avr_mov(20, 14)); a.emit(_avr_cpi(20, 0xFF)); a.breq("chk_d2")
        a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, 17)); a.emit(_avr_mov(24, 17)); a.emit(_avr_call(draw_mid))
        a.label("chk_d2")
        a.emit(_avr_mov(20, 16)); a.emit(_avr_cpi(20, 0xFF)); a.breq("chk_fr")
        a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, 24)); a.emit(_avr_mov(24, 17)); a.emit(_avr_call(draw_mid))
        a.label("chk_fr")
        a.emit(_avr_and(15, 15))
        a.breq("spd_out")
        # Draw "+0.<frac>" on page r29 @ x-32, x-38, x-44, x-46
        a.emit(_avr_ldi(20, 0x41)); a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, 32)); a.emit(_avr_mov(24, 29)); a.emit(_avr_call(draw_sym))
        a.emit(_avr_ldi(20, 0x00)); a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, 38)); a.emit(_avr_mov(24, 29)); a.emit(_avr_call(draw_sm))
        a.emit(_avr_ldi(20, 0x3F)); a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, 44)); a.emit(_avr_mov(24, 29)); a.emit(_avr_call(draw_sym))
        a.emit(_avr_mov(20, 15)); a.emit(_avr_mov(22, 28)); a.emit(_avr_subi(22, 46)); a.emit(_avr_mov(24, 29)); a.emit(_avr_call(draw_sm))
        a.label("spd_out")
        a.emit(_avr_jmp(fe["spd_done"]))
        return a.link()

    pool.alloc_at("spd", _mk_spd, "small_pwr_disp 紧凑重写 (支持 1/256, 1/512, 1/1024, 1.1/1 并释放低 64KB 洞)")

    # 1b) RX 接收模式小字功率水平居中微调（X=0x3F(63) -> 0x45(69)，避免 1/1024+0.7 偏右贴边并与组框 [A] 对齐）
    _RX_SPD_X_SITES = {
        "tt685c":  (0x0605A,),
        "tt685n":  (0x05480, 0x055CE),
        "tt685s":  (0x05950, 0x05982),
        "tt685f":  (0x05BAC, 0x05BDE),
        "tt685o":  (0x058C8, 0x058FA),
        "v860iic": (0x060D6,),
        "v860iin": (0x054FC, 0x0564A),
        "v860iis": (0x05A02, 0x05A34),
        "v860iif": (0x05C5E, 0x05C90),
        "v860iio": (0x0597C, 0x059AE),
    }
    for rx_x_addr in _RX_SPD_X_SITES.get(spec["id"], ()):
        patches.append((
            rx_x_addr,
            _avr_ldi(22, 0x3F),
            _avr_ldi(22, 0x45),
            f"RX 接收模式功率居中微调 @0x{rx_x_addr:05X} (x=63 -> 69)",
        ))

    # 2) Master TX 拨盘 UP/DN 复用到 dial_up / dial_dn（剩余 ~1050B 已由 extra_caves 纳入洞池！）
    mdu = fe["master_dial_up"]
    mdn = fe["master_dial_dn"]
    patches.append((mdu["addr"], bytes.fromhex(mdu["orig_hex"]),
                    _avr_rjmp(mdu["addr"], ps["dial_up"]["start"]),
                    "Master TX 拨盘 UP 复用扩展 dial_up (1/1024..1/1..1.1/1)"))
    patches.append((mdn["addr"], bytes.fromhex(mdn["orig_hex"]),
                    _avr_rjmp(mdn["addr"], ps["dial_dn"]["start"]),
                    "Master TX 拨盘 DN 复用扩展 dial_dn (1/1024..1/1..1.1/1)"))

    # 3) Ver 9.1.2（原位 60B 替换为紧凑循环 + 16B 低 64KB 坐标表，Family B '.' = 0x40！）
    ver_tbl = bytes([
        0x2E, 0x1F,  # 'V'
        0x27, 0x28,  # 'e'
        0x20, 0x35,  # 'r'
        0x17, 0x09,  # '9'
        0x11, 0x40,  # '.'
        0x0E, 0x01,  # '1'
        0x08, 0x40,  # '.'
        0x05, 0x02,  # '2'
    ])
    ver_tbl_addr = pool.alloc_fixed(ver_tbl, "Family B Ver 9.1.2 字符坐标表", prefer="spd")
    ver_orig = bytes.fromhex(fe["ver_orig"])
    av = _AvrAsm(fe["ver_addr"])
    av.emit(_avr_ldi(28, _avr_lo8(ver_tbl_addr)))
    av.emit(_avr_ldi(29, _avr_hi8(ver_tbl_addr)))
    av.emit(_avr_ldi(16, 8))
    av.label("v_lp")
    av.emit(_avr_movw(30, 28))
    av.emit(_avr_lpm_z_inc(22))
    av.emit(_avr_lpm_z_inc(20))
    av.emit(_avr_movw(28, 30))
    av.emit(_avr_ldi(24, 0x0B))
    av.emit(_avr_call(draw_ch))
    av.emit(_avr_dec(16))
    av.brne("v_lp")
    ver_b = av.link()
    assert len(ver_b) <= len(ver_orig)
    ver_b += _avr_nop() * ((len(ver_orig) - len(ver_b)) // 2)
    patches.append((fe["ver_addr"], ver_orig, ver_b, "C.Fn 头部版本显示 -> Ver 9.1.2"))

    # 4) MASTER -> TX 与 SLAVE -> RX（零残留像素，居中对齐原药丸框）
    for idx_m, ms in enumerate(fe["master_tx_sites"]):
        orig_m = bytes.fromhex(ms["orig_hex"])
        pg_m = ms["page"]
        x_mid = (ms["xs"][0] + ms["xs"][-1]) // 2 + 4
        am = _AvrAsm(ms["addr"])
        am.emit(_avr_ldi(20, 0x1D)); am.emit(_avr_ldi(22, x_mid)); am.emit(_avr_ldi(24, pg_m)); am.emit(_avr_call(ms["fn"]))
        am.emit(_avr_ldi(20, 0x21)); am.emit(_avr_ldi(22, x_mid - 7)); am.emit(_avr_ldi(24, pg_m)); am.emit(_avr_call(ms["fn"]))
        mb = am.link()
        assert len(mb) <= len(orig_m)
        mb += _avr_nop() * ((len(orig_m) - len(mb)) // 2)
        patches.append((ms["addr"], orig_m, mb, f"主屏 MASTER 徽标 #{idx_m+1} -> TX (零残留)"))
    for idx_s, ss in enumerate(fe["slave_rx_sites"]):
        orig_s = bytes.fromhex(ss["orig_hex"])
        pg_s = ss["page"]
        x_mid = (ss["xs"][0] + ss["xs"][-1]) // 2 + 4
        as_ = _AvrAsm(ss["addr"])
        as_.emit(_avr_ldi(20, 0x1B)); as_.emit(_avr_ldi(22, x_mid)); as_.emit(_avr_ldi(24, pg_s)); as_.emit(_avr_call(ss["fn"]))
        as_.emit(_avr_ldi(20, 0x21)); as_.emit(_avr_ldi(22, x_mid - 7)); as_.emit(_avr_ldi(24, pg_s)); as_.emit(_avr_call(ss["fn"]))
        sb_ = as_.link()
        assert len(sb_) <= len(orig_s)
        sb_ += _avr_nop() * ((len(orig_s) - len(sb_)) // 2)
        patches.append((ss["addr"], orig_s, sb_, f"主屏 SLAVE 徽标 #{idx_s+1} -> RX (零残留)"))

    # 5) C.Fn 项数扩展 N -> N+2 (含 OPT) 或 N+1 (仅 KEY) + 滚动条钳位 + 菜单渲染 + 改值钩子
    n_new = n_orig + (2 if has_opt else 1)
    key_idx = n_orig
    opt_idx = n_orig + 1
    patches.append((
        fe["cfn_up_wrap"], _avr_cpi(24, n_orig), _avr_cpi(24, n_new),
        f"C.Fn UP 菜单上限 {n_orig} -> {n_new}（新增独立 KEY" + (" + OPT" if has_opt else "") + "）",
    ))
    patches.append((
        fe["cfn_dn_wrap"], _avr_ldi(24, n_orig - 1), _avr_ldi(24, n_new - 1),
        f"C.Fn DN 回绕项 {n_orig - 1} -> {n_new - 1}",
    ))

    # 5a) 滚动条索引钳位 (r_sb >= n_orig -> n_orig - 1，绝不越界读滚动条表)
    sb_reg = fe["cfn_sb_reg"]
    def _mk_sb_clamp(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_lds(sb_reg, cfn_sel))
        a.emit(_avr_cpi(sb_reg, n_orig))
        a.brcs("sb_ok")
        a.emit(_avr_ldi(sb_reg, n_orig - 1))
        a.label("sb_ok")
        a.emit(_avr_ret())
        return a.link()

    sb_hook = pool.alloc_code(_mk_sb_clamp, "C.Fn 滚动条索引钳位防越界钩子")
    patches.append((fe["cfn_sb_lds"], bytes.fromhex(fe["cfn_sb_orig"]),
                    _avr_call(sb_hook), f"C.Fn 滚动条钳位 -> 0x{sb_hook:05X}"))

    # 5b) C.Fn KEY / OPT 渲染通用子程序（画左侧 3 字标签 + 右侧 OFF/ON/AR）
    # 入参: r24 = lcd_page (9,7,5,3), r22 = value (0=OFF,1=ON,2=AR), r20 = is_opt (0=KEY, 1=OPT)
    def _mk_draw_cfn_row(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_push(16))
        a.emit(_avr_push(17))
        a.emit(_avr_mov(16, 24))  # lcd_page
        a.emit(_avr_mov(17, 22))  # val (0=OFF, 1=ON, 2=AR)
        a.emit(_avr_and(20, 20))
        a.brne("lbl_opt")
        # "KEY" @ x=0x88, 0x81, 0x7A
        for x, g in ((0x88, 0x14), (0x81, 0x0E), (0x7A, 0x22)):
            a.emit(_avr_ldi(20, g)); a.emit(_avr_ldi(22, x)); a.emit(_avr_mov(24, 16)); a.emit(_avr_call(draw_ch))
        a.rjmp("draw_val")
        a.label("lbl_opt")
        # "OPT" @ x=0x88, 0x81, 0x7A
        for x, g in ((0x88, 0x18), (0x81, 0x19), (0x7A, 0x1D)):
            a.emit(_avr_ldi(20, g)); a.emit(_avr_ldi(22, x)); a.emit(_avr_mov(24, 16)); a.emit(_avr_call(draw_ch))
        a.label("draw_val")
        a.emit(_avr_cpi(17, 0x02))
        a.breq("val_ar")
        a.emit(_avr_cpi(17, 0x01))
        a.breq("val_on")
        # "OFF" @ x=0x3D, 0x36, 0x2F
        for x, g in ((0x3D, 0x18), (0x36, 0x0F), (0x2F, 0x0F)):
            a.emit(_avr_ldi(20, g)); a.emit(_avr_ldi(22, x)); a.emit(_avr_mov(24, 16)); a.emit(_avr_call(draw_ch))
        a.rjmp("row_end")
        a.label("val_on")
        # "ON" @ x=0x39, 0x32
        for x, g in ((0x39, 0x18), (0x32, 0x17)):
            a.emit(_avr_ldi(20, g)); a.emit(_avr_ldi(22, x)); a.emit(_avr_mov(24, 16)); a.emit(_avr_call(draw_ch))
        a.rjmp("row_end")
        a.label("val_ar")
        # "AR" @ x=0x39, 0x32
        for x, g in ((0x39, 0x0A), (0x32, 0x1B)):
            a.emit(_avr_ldi(20, g)); a.emit(_avr_ldi(22, x)); a.emit(_avr_mov(24, 16)); a.emit(_avr_call(draw_ch))
        a.label("row_end")
        a.emit(_avr_pop(17))
        a.emit(_avr_pop(16))
        a.emit(_avr_ret())
        return a.link()

    draw_cfn_row_fn = pool.alloc_code(_mk_draw_cfn_row, "C.Fn 通用行绘制子程序 (KEY/OPT + OFF/ON/AR)")

    last_oem_page = (n_orig - 1) // 4
    key_page, key_row = key_idx // 4, key_idx % 4
    opt_page, opt_row = opt_idx // 4, opt_idx % 4
    cfn_hl = fe["cfn_hl"]
    cfn_hl_orig = bytes.fromhex(fe["cfn_hl_orig"])
    pg_reg = fe["cfn_page_reg"]

    # 统一在 cfn_hl (4B jmp, 零 ±4KB 距离限制！) 绘制落在本页的 KEY / OPT，然后原样执行行反白与网格线！
    def _mk_cfn_hl_hook(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_lds(25, cfn_sel))
        a.emit(_avr_lsr(25))
        a.emit(_avr_lsr(25))
        a.emit(_avr_cpi(25, key_page))
        a.brne("chk_opt_pg")
        a.emit(_avr_push(25))
        a.emit(_avr_ldi(24, 9 - 2 * key_row))
        a.emit(_avr_lds(22, key_ram))
        a.emit(_avr_ldi(20, 0))
        a.emit(_avr_call(draw_cfn_row_fn))
        a.emit(_avr_pop(25))
        a.label("chk_opt_pg")
        if has_opt:
            a.emit(_avr_cpi(25, opt_page))
            a.brne("hl_orig")
            a.emit(_avr_ldi(24, 9 - 2 * opt_row))
            a.emit(_avr_lds(22, opt_ram))
            a.emit(_avr_ldi(20, 1))
            a.emit(_avr_call(draw_cfn_row_fn))
        a.label("hl_orig")
        a.emit(cfn_hl_orig)
        a.emit(_avr_jmp(cfn_hl + 4))
        return a.link()

    cfn_hl_hook = pool.alloc_code(_mk_cfn_hl_hook, "C.Fn 统一末行追加绘制 KEY/OPT + 行反白钩子")
    patches.append((cfn_hl, cfn_hl_orig, _avr_jmp(cfn_hl_hook),
                    f"C.Fn cfn_hl 入口挂钩 @0x{cfn_hl:05X} -> 绘制 KEY/OPT @0x{cfn_hl_hook:05X}"))

    # 若新增项开启了 Page 3 (如 N=11 时 OPT=12 在 Page 3)，挂钩 p1_chk (6B -> 4B jmp + 2B nop) 防止 Page 3 落入 Page 2！
    if last_oem_page == 2 and ((key_page > 2) or (has_opt and opt_page > 2)):
        p1_chk = fe["cfn_p1_chk"]
        p1_orig = bytes.fromhex(fe["cfn_p1_orig"])
        def _mk_cfn_p1_disp(addr: int) -> bytes:
            a = _AvrAsm(addr)
            a.emit(_avr_cpi(pg_reg, 1))
            a.brne("not_p1")
            a.emit(_avr_jmp(p1_chk + 6))
            a.label("not_p1")
            a.emit(_avr_cpi(pg_reg, 2))
            a.brne("is_p3")
            a.emit(_avr_jmp(fe["cfn_p2_target"]))
            a.label("is_p3")
            a.emit(_avr_jmp(cfn_hl_hook))
            return a.link()
        p1_disp_addr = pool.alloc_code(_mk_cfn_p1_disp, "C.Fn 4 页分派钩子 (Page 3 直达新页绘制)")
        patches.append((p1_chk, p1_orig, _avr_jmp(p1_disp_addr) + _avr_nop(),
                        f"C.Fn Page1/2/3 分派挂钩 @0x{p1_chk:05X} -> 0x{p1_disp_addr:05X}"))

    # 5c) C.Fn UP / DN 改值钩子（KEY: 0<->1<->2 即时刷新 SYNC；OPT: 0<->1 并在开启时退出光控 1/2）
    def _mk_cfn_val(is_dn: bool):
        orig_pc = fe["cfn_val_dn"] if is_dn else fe["cfn_val_up"]
        exit_pc = fe["cfn_val_dn_exit"] if is_dn else fe["cfn_val_up_exit"]
        def _builder(addr: int) -> bytes:
            a = _AvrAsm(addr)
            a.emit(_avr_lds(24, cfn_sel))
            a.emit(_avr_cpi(24, key_idx))
            a.breq("do_key")
            if has_opt:
                a.emit(_avr_cpi(24, opt_idx))
                a.breq("do_opt")
            a.emit(_avr_jmp(orig_pc + 4))
            a.label("do_key")
            a.emit(_avr_lds(24, key_ram))
            if not is_dn:
                a.emit(_avr_inc(24))
                a.emit(_avr_cpi(24, key_max))
                a.brcs("k_st")
                a.emit(_avr_ldi(24, 0))
            else:
                a.emit(_avr_and(24, 24))
                a.brne("k_dec")
                a.emit(_avr_ldi(24, key_max - 1))
                a.rjmp("k_st")
                a.label("k_dec")
                a.emit(_avr_dec(24))
            a.label("k_st")
            a.emit(_avr_sts(key_ram, 24))
            a.emit(_avr_lds(24, spec["id_addr"]))
            a.emit(_avr_call(spec["sync_fn"]))
            a.emit(_avr_jmp(exit_pc))
            if has_opt:
                a.label("do_opt")
                a.emit(_avr_lds(24, opt_ram))
                a.emit(_avr_ldi(25, 1))
                a.emit(_avr_eor(24, 25))
                a.emit(_avr_sts(opt_ram, 24))
                a.emit(_avr_and(24, 24))
                a.breq("opt_done")
                # 若打开光控跳过时正处于光控 TX(1) 或光控 RX(2)，自动切回 Normal(0)
                a.emit(_avr_lds(24, w_ram))
                a.emit(_avr_cpi(24, 1))
                a.breq("clr_w")
                a.emit(_avr_cpi(24, 2))
                a.brne("opt_done")
                a.label("clr_w")
                a.emit(_avr_sts(w_ram, 1))
                a.label("opt_done")
                a.emit(_avr_jmp(exit_pc))
            return a.link()
        return _builder

    c_up = pool.alloc_code(_mk_cfn_val(False), "C.Fn UP 改值钩子 (KEY 0/1/2 + OPT)")
    c_dn = pool.alloc_code(_mk_cfn_val(True), "C.Fn DN 改值钩子 (KEY 0/1/2 + OPT)")
    patches.append((fe["cfn_val_up"], bytes.fromhex(fe["cfn_val_up_orig"]), _avr_jmp(c_up),
                    f"C.Fn UP 改值钩子 -> 0x{c_up:05X}"))
    patches.append((fe["cfn_val_dn"], bytes.fromhex(fe["cfn_val_dn_orig"]), _avr_jmp(c_dn),
                    f"C.Fn DN 改值钩子 -> 0x{c_dn:05X}"))

    # 6) OPT 光控跳过钩子（8 款带光控模式的热靴灯）
    if has_opt and fe.get("opt_btn"):
        ob = fe["opt_btn"]
        ob_orig = bytes.fromhex(ob["orig_hex"])
        if ob["kind"] == "cn":
            def _mk_opt_cn(addr: int) -> bytes:
                a = _AvrAsm(addr)
                a.emit(_avr_lds(24, w_ram))
                a.emit(_avr_inc(24))
                a.emit(_avr_lds(25, opt_ram))
                a.emit(_avr_and(25, 25))
                a.breq("chk5")
                a.emit(_avr_cpi(24, 1))
                a.breq("skip_opt")
                a.emit(_avr_cpi(24, 2))
                a.brne("chk5")
                a.label("skip_opt")
                a.emit(_avr_ldi(24, 3))
                a.label("chk5")
                a.emit(_avr_cpi(24, 5))
                a.brcs("w_st")
                a.emit(_avr_ldi(24, 0))
                a.label("w_st")
                a.emit(_avr_sts(w_ram, 24))
                a.emit(_avr_ret())
                return a.link()
            opt_fn = pool.alloc_code(_mk_opt_cn, "无线模式按键 OPT 光控跳过钩子 (Canon/Nikon)")
        else:  # sony: 返回递增后的 r24 (1..5), 紧跟原厂 cpi r24, 5; brcs ...
            def _mk_opt_sony(addr: int) -> bytes:
                a = _AvrAsm(addr)
                a.emit(_avr_lds(24, w_ram))
                a.emit(_avr_inc(24))
                a.emit(_avr_lds(25, opt_ram))
                a.emit(_avr_and(25, 25))
                a.breq("s_st")
                a.emit(_avr_cpi(24, 1))
                a.breq("s_skip")
                a.emit(_avr_cpi(24, 2))
                a.brne("s_st")
                a.label("s_skip")
                a.emit(_avr_ldi(24, 3))
                a.label("s_st")
                a.emit(_avr_sts(w_ram, 24))
                a.emit(_avr_ret())
                return a.link()
            opt_fn = pool.alloc_code(_mk_opt_sony, "无线模式按键 OPT 光控跳过钩子 (Sony)")
        ob_new = _avr_call(opt_fn) + _avr_nop() * ((len(ob_orig) - 4) // 2)
        patches.append((ob["addr"], ob_orig, ob_new,
                        f"无线模式切换 OPT 光控跳过挂钩 @0x{ob['addr']:05X} -> 0x{opt_fn:05X}"))

    # 7) EEPROM Page 1 持久化 ([0]=KEY 0/1/2, [1]=EXT_GR 0..15, [2]=OPT 0/1)
    def _mk_ee_load(addr: int) -> bytes:
        a = _AvrAsm(addr)
        # [0] KEY_RAM
        a.emit(_avr_ldi(22, 0)); a.emit(_avr_ldi(24, 1)); a.emit(_avr_call(ee_rd))
        a.emit(_avr_cpi(24, key_max)); a.brcs("k_ok")
        a.emit(_avr_ldi(24, 0))
        a.label("k_ok")
        a.emit(_avr_sts(key_ram, 24))
        # [1] EXT_GR (0..15); 空白时继承原厂 gr_ram (转换到 0-based)
        a.emit(_avr_ldi(22, 1)); a.emit(_avr_ldi(24, 1)); a.emit(_avr_call(ee_rd))
        a.emit(_avr_cpi(24, 16)); a.brcs("g_ok")
        a.emit(_avr_lds(24, gr_ram))
        if gr_1b:
            a.emit(_avr_and(24, 24)); a.breq("g_ok"); a.emit(_avr_dec(24))
        a.label("g_ok")
        a.emit(_avr_sts(ext_gr, 24))
        # 同步钳位 gr_ram 防越界 (0..4 或 1..5)
        a.emit(_avr_cpi(24, 5)); a.brcs("gr_in")
        a.emit(_avr_ldi(24, 0))
        a.label("gr_in")
        if gr_1b:
            a.emit(_avr_inc(24))
        a.emit(_avr_sts(gr_ram, 24))
        if has_opt:
            a.emit(_avr_ldi(22, 2)); a.emit(_avr_ldi(24, 1)); a.emit(_avr_call(ee_rd))
            a.emit(_avr_cpi(24, 2)); a.brcs("o_ok")
            a.emit(_avr_ldi(24, 0))
            a.label("o_ok")
            a.emit(_avr_sts(opt_ram, 24))
            a.emit(_avr_and(24, 24)); a.breq("ee_l_end")
            a.emit(_avr_lds(24, w_ram))
            a.emit(_avr_cpi(24, 1)); a.breq("l_clrw")
            a.emit(_avr_cpi(24, 2)); a.brne("ee_l_end")
            a.label("l_clrw")
            a.emit(_avr_sts(w_ram, 1))
        a.label("ee_l_end")
        a.emit(bytes.fromhex(fe["ee_load_orig"]))
        a.emit(_avr_jmp(fe["ee_load_end"] + 4))
        return a.link()

    def _mk_ee_save(addr: int) -> bytes:
        a = _AvrAsm(addr)
        slots = [(0, key_ram), (1, ext_gr)] + ([(2, opt_ram)] if has_opt else [])
        for off, ram in slots:
            a.emit(_avr_ldi(22, off)); a.emit(_avr_ldi(24, 1)); a.emit(_avr_call(ee_rd))
            a.emit(_avr_lds(20, ram))
            a.emit(_avr_cp(24, 20)); a.breq(f"sk_{off}")
            a.emit(_avr_ldi(22, off)); a.emit(_avr_ldi(24, 1)); a.emit(_avr_call(ee_wr))
            a.label(f"sk_{off}")
        a.emit(bytes.fromhex(fe["ee_save_orig"]))
        a.emit(_avr_jmp(fe["ee_save_end"] + 4))
        return a.link()

    def _mk_ee_reset(addr: int) -> bytes:
        a = _AvrAsm(addr)
        slots = [(0, key_ram), (1, ext_gr)] + ([(2, opt_ram)] if has_opt else [])
        for off, ram in slots:
            a.emit(_avr_sts(ram, 1))
            a.emit(_avr_ldi(20, 0)); a.emit(_avr_ldi(22, off)); a.emit(_avr_ldi(24, 1)); a.emit(_avr_call(ee_wr))
        a.emit(bytes.fromhex(fe["ee_reset_orig"]))
        a.emit(_avr_jmp(fe["ee_reset_end"] + 4))
        return a.link()

    ee_l_addr = pool.alloc_code(_mk_ee_load, "EEPROM Page1 开机加载 (KEY/EXT_GR/OPT)")
    ee_s_addr = pool.alloc_code(_mk_ee_save, "EEPROM Page1 差异保存 (KEY/EXT_GR/OPT)")
    ee_r_addr = pool.alloc_code(_mk_ee_reset, "EEPROM Page1 出厂复位清零 (KEY/EXT_GR/OPT)")
    patches.append((fe["ee_load_end"], bytes.fromhex(fe["ee_load_orig"]), _avr_jmp(ee_l_addr),
                    f"EEPROM 开机加载钩子 -> 0x{ee_l_addr:05X}"))
    patches.append((fe["ee_save_end"], bytes.fromhex(fe["ee_save_orig"]), _avr_jmp(ee_s_addr),
                    f"EEPROM 保存钩子 -> 0x{ee_s_addr:05X}"))
    patches.append((fe["ee_reset_end"], bytes.fromhex(fe["ee_reset_orig"]), _avr_jmp(ee_r_addr),
                    f"EEPROM 复位钩子 -> 0x{ee_r_addr:05X}"))

    # 8) 16 组扩展 (A..F, 0..9): GR 按键 (覆盖 TTL/M/Multi 全模式!) + draw_group_box + 从灯显示 + 2.4G 0xA9 匹配
    gb_list = fe.get("gr_btns") or [fe["gr_btn"]]
    gr_safe_lim = 3 if gr_1b else 5

    def _emit_gr_inc(a: _AvrAsm, shared_opt: bool, ret_mode: bool, end_pc: int) -> None:
        if shared_opt:
            # Nikon TTL/M 模式与光控从灯 (w_ram==2) 共用入口：非 2.4G RX 时保持原厂 1..3 循环
            a.emit(_avr_lds(24, w_ram))
            a.emit(_avr_cpi(24, 4))
            a.breq("is_rf_rx")
            a.emit(_avr_lds(24, gr_ram))
            a.emit(_avr_inc(24))
            a.emit(_avr_cpi(24, 4))
            a.brcs("opt_st")
            a.emit(_avr_ldi(24, 1))
            a.label("opt_st")
            a.emit(_avr_sts(gr_ram, 24))
            a.emit(_avr_ret())
            a.label("is_rf_rx")
        a.emit(_avr_lds(24, ext_gr))
        a.emit(_avr_inc(24))
        a.emit(_avr_andi(24, 0x0F))
        a.emit(_avr_sts(ext_gr, 24))
        a.emit(_avr_cpi(24, gr_safe_lim))
        a.brcs("g_in")
        a.emit(_avr_ldi(24, 0))
        a.label("g_in")
        if gr_1b:
            a.emit(_avr_inc(24))
        a.emit(_avr_sts(gr_ram, 24))
        if ret_mode:
            a.emit(_avr_ret())
        else:
            a.emit(_avr_jmp(end_pc))

    # 共享 ret=True 的纯 2.4G 钩子，节省代码洞空间
    shared_ret_cache: dict[bool, int] = {}
    for idx_gb, gb in enumerate(gb_list):
        gb_orig = bytes.fromhex(gb["orig_hex"])
        sh_opt = bool(gb.get("shared_opt", False))
        if gb["ret"]:
            if sh_opt not in shared_ret_cache:
                shared_ret_cache[sh_opt] = pool.alloc_code(
                    lambda addr, _sh=sh_opt: (lambda a: (_emit_gr_inc(a, _sh, True, 0), a.link())[1])(_AvrAsm(addr)),
                    f"无线从灯 GR 按键 16 组循环钩子 ({'2.4G/光控分流' if sh_opt else '2.4G RX 0..15'})",
                )
            gb_addr = shared_ret_cache[sh_opt]
        else:
            gb_addr = pool.alloc_code(
                lambda addr, _sh=sh_opt, _end=gb["end"]: (
                    lambda a: (_emit_gr_inc(a, _sh, False, _end), a.link())[1]
                )(_AvrAsm(addr)),
                f"无线从灯 GR 按键 16 组循环钩子 (Multi -> 0x{gb['end']:05X})",
            )
        gb_new = _avr_jmp(gb_addr) + _avr_nop() * ((len(gb_orig) - 4) // 2)
        patches.append((gb["addr"], gb_orig, gb_new,
                        f"无线从灯 GR 按键 16 组扩展 #{idx_gb+1} -> 0x{gb_addr:05X}"))

    # draw_group_box switch 原位替换 (56..64B 充裕空间)
    # 注：V860II / TT685 实机帧缓冲显示 draw_mid('0'..'9') 底部紧贴下框(上空2px下空0px)，
    # 用轻量 helper draw_gr_num_up1 在 draw_mid 后将 6 列数字像素上移 1px（保留上下边框），实现精确上下各留 1px 居中！
    _FAMB_GR_FB_BASE = {
        "v860iic": 0x32CB, "v860iin": 0x3052, "v860iis": 0x2EFA, "v860iif": 0x2FD4, "v860iio": 0x2F06,
        "tt685c":  0x32CC, "tt685n":  0x3053, "tt685s":  0x2CF8, "tt685f":  0x2DD2, "tt685o":  0x2D04,
    }
    gr_fb_base = _FAMB_GR_FB_BASE.get(spec["id"])
    if gr_fb_base is not None:
        def _mk_draw_gr_num_up1(addr: int) -> bytes:
            a = _AvrAsm(addr)
            a.emit(_avr_push(24))
            a.emit(_avr_push(22))
            a.emit(_avr_call(draw_mid))
            a.emit(_avr_pop(22))
            a.emit(_avr_pop(24))
            a.emit(_avr_ldi(26, gr_fb_base & 0xFF))
            a.emit(_avr_ldi(27, (gr_fb_base >> 8) & 0xFF))
            a.emit(_avr_add(26, 22))
            a.emit(_avr_adc(27, 1))
            a.emit(_avr_and(24, 24))
            a.breq("pg_done")
            a.label("pg_lp")
            a.emit(_avr_subi(26, 0x60))   # +160 (0x00A0 = -0xFF60)
            a.emit(_avr_sbci(27, 0xFF))
            a.emit(_avr_dec(24))
            a.brne("pg_lp")
            a.label("pg_done")
            a.emit(_avr_movw(30, 26))
            a.emit(_avr_subi(30, 0x60))
            a.emit(_avr_sbci(31, 0xFF))
            a.emit(_avr_ldi(25, 6))
            a.label("col_lp")
            a.emit(_avr_ld_x(18))
            a.emit(_avr_mov(19, 18))
            a.emit(_avr_andi(19, 0x01))   # 保留底边框 bit0
            a.emit(_avr_andi(18, 0xFE))
            a.emit(_avr_lsl(18))          # 数字低页像素上移 1px，bit7->C
            a.emit(_avr_ldi(21, 0))
            a.emit(_avr_rol(21))          # r21 = C (跨页位)
            a.emit(_avr_add(18, 19))      # 合回底边框
            a.emit(_avr_st_x_inc(18))
            a.emit(_avr_ldd_z(18, 0))
            a.emit(_avr_mov(19, 18))
            a.emit(_avr_andi(19, 0xF0))   # 保留顶边框 bit4..7
            a.emit(_avr_andi(18, 0x0F))
            a.emit(_avr_lsl(18))
            a.emit(_avr_andi(18, 0x0F))
            a.emit(_avr_add(18, 21))
            a.emit(_avr_add(18, 19))
            a.emit(_avr_st_z(18))
            a.emit(_avr_adiw(30, 1))
            a.emit(_avr_dec(25))
            a.brne("col_lp")
            a.emit(_avr_ret())
            return a.link()
        draw_gr_num_fn = pool.alloc_code(_mk_draw_gr_num_up1, "组框 0..9 数字上移 1px 居中绘制")
    else:
        draw_gr_num_fn = draw_mid

    dgs_orig = bytes.fromhex(fe["draw_gr_sw_orig"])
    adg = _AvrAsm(fe["draw_gr_sw"])
    if not gr_1b:
        # Canon (0-based): 0..5 -> A..F (draw_big_gr_fn); 6..15 -> '0'..'9' (draw_gr_num_fn)
        adg.emit(_avr_cpi(20, 6))
        adg.brcc("dg_num")
        adg.emit(_avr_call(draw_bgr))
        adg.rjmp(fe["draw_gr_sw_end"])
        adg.label("dg_num")
        adg.emit(_avr_subi(20, 6))
        adg.emit(_avr_cpi(20, 10))
        adg.brcs("dg_ok")
        adg.emit(_avr_ldi(20, 0))
        adg.label("dg_ok")
        adg.emit(_avr_call(draw_gr_num_fn))
        adg.rjmp(fe["draw_gr_sw_end"])
    else:
        # Nikon/Sony/Fuji/Oly (1-based): 0 -> 'M'(8); 1..6 -> A..F(0..5); 7..16 -> '0'..'9'(0..9)
        adg.emit(_avr_and(20, 20))
        adg.brne("dg_notm")
        adg.emit(_avr_ldi(20, 8))
        adg.emit(_avr_call(draw_bgr))
        adg.rjmp(fe["draw_gr_sw_end"])
        adg.label("dg_notm")
        adg.emit(_avr_cpi(20, 7))
        adg.brcc("dg_num")
        adg.emit(_avr_dec(20))
        adg.emit(_avr_call(draw_bgr))
        adg.rjmp(fe["draw_gr_sw_end"])
        adg.label("dg_num")
        adg.emit(_avr_subi(20, 7))
        adg.emit(_avr_cpi(20, 10))
        adg.brcs("dg_ok")
        adg.emit(_avr_ldi(20, 0))
        adg.label("dg_ok")
        adg.emit(_avr_call(draw_gr_num_fn))
        adg.rjmp(fe["draw_gr_sw_end"])
    dgs_new = adg.link()
    assert len(dgs_new) <= len(dgs_orig), (spec["id"], len(dgs_new), len(dgs_orig))
    dgs_new += _avr_nop() * ((len(dgs_orig) - len(dgs_new)) // 2)
    patches.append((fe["draw_gr_sw"], dgs_orig, dgs_new,
                    "draw_group_box 扩展支持全部 16 组 (A..F + 0..9，保留主灯 M)"))

    # 从灯组框显示调用点：wireless==4 时返回 EXT_GR(+1 if 1-based)，光控模式保持原厂 gr_ram
    def _mk_ld_slave_gr(addr: int) -> bytes:
        a = _AvrAsm(addr)
        a.emit(_avr_lds(20, w_ram))
        a.emit(_avr_cpi(20, 4))
        a.brne("use_oem_gr")
        a.emit(_avr_lds(20, ext_gr))
        if gr_1b:
            a.emit(_avr_inc(20))
        a.emit(_avr_ret())
        a.label("use_oem_gr")
        a.emit(_avr_lds(20, gr_ram))
        a.emit(_avr_ret())
        return a.link()

    ld_sgr_fn = pool.alloc_code(_mk_ld_slave_gr, "从灯组框读取 EXT_GR (2.4G RX 16组 / 光控原厂)")
    for idx_sg, sg in enumerate(fe["slave_gr_lds"]):
        patches.append((sg["addr"], bytes.fromhex(sg["orig_hex"]),
                        _avr_call(ld_sgr_fn),
                        f"从灯组框读取点 #{idx_sg+1} -> ld_slave_gr @0x{ld_sgr_fn:05X}"))

    # 2.4G 0xA9 16 组线协议匹配 (A..F=0x0A..0x0F, 0..9=0x00..0x09, ALL=0x50)
    r_rf = fe["rf_reg"]
    rf_new = _avr_lds(r_rf, ext_gr) + _avr_ldi(r_rf + 1, 0) + _avr_subi(r_rf, 0xF6) + _avr_andi(r_rf, 0x0F)
    patches.append((fe["rf_match"], bytes.fromhex(fe["rf_match_orig"]), rf_new,
                    "2.4G 0xA9 16 组匹配 (A..F=0x0A..0x0F, 0..9=0x00..0x09, ALL=0x50)"))

    # 9) 9 款非佳能机型 (is_8ev=False) 修复 2.4G RF disp_arr 原厂 8-step 取整 BUG -> 精确 6-step 向上取整！
    if fe.get("rf_disp_round"):
        ri = fe["rf_disp_round"]
        ri_orig = bytes.fromhex(ri["orig_hex"])
        d_lo, d_hi = _avr_neg16(ps["disp_arr"])
        arnd = _AvrAsm(ri["addr"])
        arnd.emit(_avr_ldi(25, 0))
        arnd.label("r6_lp")
        arnd.emit(_avr_cp(25, 24))
        arnd.brcc("r6_done")
        arnd.emit(_avr_subi(25, 0xFA))  # r25 += 6
        arnd.rjmp("r6_lp")
        arnd.label("r6_done")
        if ri["use_y"]:
            arnd.emit(_avr_subi(28, d_lo))
            arnd.emit(_avr_sbci(29, d_hi))
            arnd.emit(_avr_st_y(25))
        else:
            arnd.emit(_avr_movw(30, ri["idx_reg"]))
            arnd.emit(_avr_subi(30, d_lo))
            arnd.emit(_avr_sbci(31, d_hi))
            arnd.emit(_avr_st_z(25))
        arnd.rjmp(ri["exit"])
        ri_new = arnd.link()
        assert len(ri_new) <= len(ri_orig), (spec["id"], len(ri_new), len(ri_orig))
        ri_new += _avr_nop() * ((len(ri_orig) - len(ri_new)) // 2)
        patches.append((ri["addr"], ri_orig, ri_new,
                        "修复 2.4G RF disp_arr 6-step 向上取整 (消除 1/512, 1/1024 错位 BUG)"))


def _collect_flash_power_patches(
    spec: dict,
    key: int,
    opts: dict,
) -> tuple[list[tuple[int, bytes, bytes, str]], int]:
    """构造 14 台 G1 闪光灯的可选固件增强补丁（unlock_1024 / overdrive_11 / ui_redesign / flash_ext / anti_replay）。"""
    ps = spec.get("power_spec")
    if not ps:
        return [], 0
    fe = spec.get("flash_ext")
    ar = spec.get("ar_ext")
    has_ext = bool(fe)
    use_1024 = bool(opts.get("unlock_1024"))
    use_11 = bool(opts.get("overdrive_11"))
    use_ui = bool(opts.get("ui_redesign"))
    use_ar = bool(opts.get("anti_replay", True)) and bool(ar)
    use_pwr = use_1024 or use_11
    if not (use_pwr or use_ui or has_ext or use_ar):
        return [], 0

    patches: list[tuple[int, bytes, bytes, str]] = []
    need_dial = use_pwr or has_ext or use_ar
    need_eep = use_1024 or use_11 or has_ext or use_ar
    pool = _CavePool(spec, use_dial=need_dial, use_eep=need_eep)

    # 1) 在 [p2i_addr .. p2i_end) 头部植入 0..255 等价纯算术 OEM p2i（< 64KB，且在 M_pulse rcall 范围内）
    pool.alloc_at("p2i", lambda addr: _build_p2i_oem(ps, addr),
                  "0..255 等价算术 p2i（释放低 64KB 代码洞）")
    if fe and fe.get("fec_up_cave"):
        pool.alloc_at(
            "fec_up",
            lambda addr: _build_fec_step(ps["is_8ev"], False, fe["fec_up_cave"]["exit"], addr),
            "0..255 等价算术组 FEC UP（释放 ~335B 低 64KB 洞）",
        )
    if fe and fe.get("fec_dn_cave"):
        pool.alloc_at(
            "fec_dn",
            lambda addr: _build_fec_step(ps["is_8ev"], True, fe["fec_dn_cave"]["exit"], addr),
            "0..255 等价算术组 FEC DN（释放 ~325B 低 64KB 洞）",
        )
    if fe and fe.get("multi_up_cave"):
        pool.alloc_at(
            "multi_up_cave",
            lambda addr: _build_multi_step(False, fe["multi_up_cave"]["exit"], addr),
            "0..255 等价算术 Multi UP（释放 ~100B 低 64KB 洞）",
        )
    if fe and fe.get("multi_dn_cave"):
        pool.alloc_at(
            "multi_dn_cave",
            lambda addr: _build_multi_step(True, fe["multi_dn_cave"]["exit"], addr),
            "0..255 等价算术 Multi DN（释放 ~100B 低 64KB 洞）",
        )
    if fe and fe.get("fec_ram_up_cave"):
        fi = fe["fec_ram_up_cave"]
        pool.alloc_at(
            "fec_ram_up_cave",
            lambda addr: _build_fec_ram_step(False, fi["ram"], fi["exit"], addr),
            "0..255 等价算术 FEC UP（释放 ~242B 低 64KB 洞）",
        )
    if fe and fe.get("fec_ram_dn_cave"):
        fi = fe["fec_ram_dn_cave"]
        pool.alloc_at(
            "fec_ram_dn_cave",
            lambda addr: _build_fec_ram_step(True, fi["ram"], fi["exit"], addr),
            "0..255 等价算术 FEC DN（释放 ~240B 低 64KB 洞）",
        )
    if fe and fe.get("cc_init_cave"):
        ci = fe["cc_init_cave"]
        cc_vals = bytes.fromhex(ci["vals_hex"])
        cc_tbl_addr = pool.alloc_fixed(
            cc_vals + (b"\x00" if len(cc_vals) % 2 else b""),
            "CC2500 47 寄存器初始化常量表",
            prefer="fec_ram_up_cave",
        )
        pool.alloc_at(
            "cc_init_cave",
            lambda addr: _build_cc_init_loop(spec["write_reg_fn"], cc_tbl_addr, len(cc_vals), ci["end"], addr),
            "CC2500 47 寄存器 LPM 循环初始化（释放 ~236B 低 64KB 洞）",
        )

    # 2) 低 64KB 常量表与 p2i_from_m 跳板（全部放入低 64KB 洞内，lpm 零需 RAMPZ）
    bmp_addr = 0
    ar_bmp_addr = 0
    atk_bmp_addr = 0
    atk_ram = (ar["sram_base"] + 0) if (use_ar and ar and ar["tier"] == "full_speck12") else 0
    if use_ui:
        bmp_addr = pool.alloc_fixed(_KEY_BADGE_RTL, "[KEY] 23×8 反白点阵徽标表", prefer="p2i")
        if use_ar:
            ar_bmp_addr = pool.alloc_fixed(_AR_BADGE_RTL, "[AR] 23×8 反白点阵徽标表", prefer="fec_up" if (fe and fe.get("fec_up_cave")) else "p2i")
            if atk_ram:
                atk_bmp_addr = pool.alloc_fixed(_ATK_BADGE_RTL, "[ATK] 23×8 反白告警点阵徽标表", prefer="fec_up" if (fe and fe.get("fec_up_cave")) else "p2i")

    p2i_m_addr = 0
    tbl_addr = 0
    low1_addr = 0
    low2_addr = None
    eep_tbl_addr = 0

    if use_pwr:
        def _mk_p2i_m(addr: int) -> bytes:
            a = _AvrAsm(addr)
            a.emit(_avr_push(24))
            a.emit(_avr_ori(24, 0x80))
            a.emit(_avr_sts(ps["last_pwr_ram"], 24))
            a.emit(_avr_pop(24))
            a.rjmp(ps["p2i_addr"])
            return a.link()

        p2i_m_addr = pool.alloc_fixed(
            _mk_p2i_m(pool.regions[0][1]),
            f"Normal-M 独占 p2i 标记跳板 -> 0x{ps['p2i_addr']:05X}",
            prefer="p2i",
        )
        assert pool.allocs[-1][2] == _mk_p2i_m(p2i_m_addr)

    if need_dial or need_eep:
        pwr_tbl = bytes(
            ((((i * 8) // 3) if ps["is_8ev"] else (i * 2)) | (0x80 if i % 3 == 0 else 0))
            for i in range(31)
        ) + b"\x00"
        tbl_addr = pool.alloc_fixed(pwr_tbl, "31 档功率与整档标志查找表", prefer="p2i")
        if fe and fe.get("idx2pwr_cave"):
            ix = fe["idx2pwr_cave"]
            pool.alloc_at(
                "idx2pwr_cave",
                lambda addr: _build_idx2pwr_tbl(tbl_addr, ix["ram"], ix["exit"], addr),
                "22 档索引查表替换（释放 160B 低 64KB 洞 + 44B sw_cave）",
            )

    if need_eep and ps.get("enc_eep"):
        eep_tbl = bytes(((i * 10 + 1) // 3) for i in range(31)) + b"\x00"
        eep_tbl_addr = pool.alloc_fixed(eep_tbl, "31 档 0..100 EEPROM/2.4G 编码表", prefer="p2i")

    if use_1024:
        low1_blob = b"".join(_u16(u) for u in ps["low_us"])
        low1_addr = pool.alloc_fixed(low1_blob, "1/256..1/1024 单调低脉宽表 #1", prefer="p2i")
        if ps.get("low_us2"):
            low2_blob = b"".join(_u16(u) for u in ps["low_us2"])
            low2_addr = pool.alloc_fixed(low2_blob, "1/256..1/1024 单调低脉宽表 #2", prefer="p2i")

    # 3) .bss 零初始化扩展（支持跨 256B 页同步更新 bss_hi）
    if use_pwr or has_ext or use_ar:
        if use_ar and ar and ar.get("bss_total_ext"):
            bss_ext = ar["bss_total_ext"]
        else:
            bss_ext = (5 if (has_ext and fe.get("opt_ram")) else (4 if has_ext else 2))
        bc = ps["bss_cpi"]
        orig_bc = bytes.fromhex(bc["orig_hex"])
        w_bc = struct.unpack("<H", orig_bc)[0]
        k_bc = ((w_bc >> 4) & 0xF0) | (w_bc & 0xF)
        assert (w_bc & 0xF0F0) == 0x30A0
        new_sum = k_bc + bss_ext
        patches.append((
            bc["addr"], orig_bc, _avr_cpi(26, new_sum & 0xFF),
            f"__do_clear_bss 扩展 +{bss_ext}B 清零扩展状态字节 (0x{ps['od11_flag']:04X}..0x{ps['od11_flag']+bss_ext-1:04X})",
        ))
        if new_sum > 0xFF:
            bh = ps["bss_hi"]
            patches.append((
                bh["addr"], bytes.fromhex(bh["orig_hex"]),
                _avr_ldi(bh["reg"], bh["orig_val"] + (new_sum >> 8)),
                f"__do_clear_bss 跨页高字节进位 0x{bh['orig_val']:02X} -> 0x{bh['orig_val'] + (new_sum >> 8):02X}",
            ))

    # 4) Standalone/Slave/Master Dial UP / DN
    if need_dial:
        pool.alloc_at("dial_up", lambda addr: _build_dial_handler(False, ps, addr, tbl_addr, use_1024, use_11),
                      "Dial UP 分支（1/1024 + OD11_FLAG 满放切换）")
        pool.alloc_at("dial_dn", lambda addr: _build_dial_handler(True, ps, addr, tbl_addr, use_1024, use_11),
                      "Dial DN 分支（1.1/1->1/1 独立退回 + 1/1024 下探）")

    # 5) EEPROM / 2.4G 编解码拓展至 10.0 EV (1/1024) + RF 0xFE (1.1/1)
    if need_eep:
        pool.alloc_at("dec_eep", lambda addr: _build_dec_eep(ps, addr, tbl_addr, use_1024, use_11),
                      "dec_eep 拓展支持 0..100 (1/1024) 与 RF 0xFE (1.1/1)")
        if ps.get("enc_eep"):
            ei = ps["enc_eep"]
            pool.alloc_at("enc_eep", lambda addr: _build_enc_eep(ps, addr, eep_tbl_addr, ei["inv_ret"], use_1024, use_11),
                          "enc_eep 拓展支持 1/1024 (0x64) 与 1.1/1 (0xFE)")

    # 5b) 先分配大块抗重放引擎（SPECK 266B + RX 240B/228B），避免小块先行切碎代码洞！
    ar_sync_addr = 0
    if use_ar:
        ar_sync_addr = _emit_avr_anti_replay(spec, key, opts, pool, patches)

    if use_pwr:
        # 6) M_pulse_calc 全发火路径钩子 + Vcap<330V 限幅钩子（330V 目标电压 0x014A 零修改）
        for site in ps["normal_m_p2i_sites"]:
            orig_s = bytes.fromhex(site["orig_hex"])
            call_b = _avr_rcall(site["addr"], p2i_m_addr) if len(orig_s) == 2 else _avr_call(p2i_m_addr)
            patches.append((
                site["addr"], orig_s, call_b,
                f"M/Slave p2i 调用 @0x{site['addr']:05X} -> p2i_from_m @0x{p2i_m_addr:05X}",
            ))
        hook_vcap_addr = pool.alloc_code(
            lambda addr: _build_hook_vcap(ps, addr, low1_addr, low2_addr, use_1024, use_11),
            "M_pulse_calc 全路径脉宽读取钩子 (low_us / 8500µs)",
        )
        vl = ps["vcap_load"]
        vl_orig = bytes.fromhex(vl["orig_hex"])
        patches.append((
            vl["addr"], vl_orig,
            _avr_call(hook_vcap_addr) + _avr_nop() * 2,
            f"hook_vcap @0x{vl['addr']:05X} -> 0x{hook_vcap_addr:05X}（不改 330V 阈值）",
        ))
        for ev in ps.get("extra_vcap_clamps", []):
            patches.append((
                ev["vcap"], vl_orig,
                _avr_call(hook_vcap_addr) + _avr_nop() * 2,
                f"extra hook_vcap @0x{ev['vcap']:05X} -> 0x{hook_vcap_addr:05X}（全协议对齐）",
            ))
        if use_11:
            hook_clamp_addr = pool.alloc_code(
                lambda addr: _build_hook_clamp(ps, addr),
                "M_pulse_calc Vcap<330V 限幅钩子 (OD=0 维持 5550µs；OD=1 安全上限 9200µs)",
            )
            cl = ps["clamp"]
            cl_orig = bytes.fromhex(cl["orig_hex"])
            patches.append((
                cl["addr"], cl_orig,
                _avr_call(hook_clamp_addr) + _avr_jmp(cl["addr"] + 14) + _avr_nop() * 3,
                f"hook_clamp @0x{cl['addr']:05X} -> 0x{hook_clamp_addr:05X}",
            ))
            for ev in ps.get("extra_vcap_clamps", []):
                patches.append((
                    ev["clamp"], cl_orig,
                    _avr_call(hook_clamp_addr) + _avr_jmp(ev["clamp"] + 14) + _avr_nop() * 3,
                    f"extra hook_clamp @0x{ev['clamp']:05X} -> 0x{hook_clamp_addr:05X}",
                ))

        # 7) t0.1 闪烁时间显示钩子（AD600/M 与 AD360IIC/N）
        if ps.get("t01_hook"):
            th = ps["t01_hook"]
            hook_t01_addr = pool.alloc_code(
                lambda addr: _build_hook_t01(ps, addr, low1_addr, use_1024, use_11),
                "t0.1 脉宽查询钩子 (1/512..1/1024 与 1.1/1=8500µs)",
            )
            patches.append((
                th["p2i_call_addr"], bytes.fromhex(th["p2i_call_orig"]),
                _avr_call(p2i_m_addr),
                f"t0.1 p2i 调用 @0x{th['p2i_call_addr']:05X} -> p2i_from_m @0x{p2i_m_addr:05X}",
            ))
            patches.append((
                th["tbl_read_addr"], bytes.fromhex(th["tbl_read_orig"]),
                _avr_call(hook_t01_addr),
                f"t0.1 脉宽表读取 @0x{th['tbl_read_addr']:05X} -> hook_t01 @0x{hook_t01_addr:05X}",
            ))

        # 8) M_disp 屏幕显示钩子（1/256、1/512、1/1024 与 1.1/1）
        if use_1024:
            hook_dd_addr = pool.alloc_code(
                lambda addr: _build_hook_disp_def(ps, addr),
                "M_disp 1/256, 1/512 与 1/1024 清晰重绘钩子",
            )
            dd = ps["disp_def"]
            patches.append((
                dd["addr"], bytes.fromhex(dd["orig_hex"]),
                _avr_jmp(hook_dd_addr),
                f"M_disp disp_def @0x{dd['addr']:05X} -> 0x{hook_dd_addr:05X}",
            ))
        if use_11:
            hook_c0_addr = pool.alloc_code(
                lambda addr: _build_hook_case_0(ps, addr),
                "M_disp case 0x00 '1/1' vs '1.1/1' 显示钩子",
            )
            c0 = ps["case_0"]
            patches.append((
                c0["addr"], bytes.fromhex(c0["orig_hex"]),
                _avr_jmp(hook_c0_addr),
                f"M_disp case_0 @0x{c0['addr']:05X} -> 0x{hook_c0_addr:05X}",
            ))

    # 9) UI_redesign 主屏 [KEY] / [AR] / [ATK] 指示钩子
    if use_ui:
        ui_fn_addr = pool.alloc_code(
            lambda addr: _build_ui_hook(spec, ps, addr, bmp_addr, ar_bmp_addr, atk_bmp_addr, atk_ram),
            "主射频界面 [KEY]/[AR]/[ATK] 状态指示钩子",
        )
        uh = ps["ui_hook"]
        ui_hook_insn = _avr_jmp(ui_fn_addr) if ps["is_ad600"] else _avr_call(ui_fn_addr)
        patches.append((
            uh["addr"], bytes.fromhex(uh["orig_hex"]),
            ui_hook_insn,
            f"主屏 UI 钩子 @0x{uh['addr']:05X} -> 0x{ui_fn_addr:05X}",
        ))

    # 10) flash_ext 独立 C.Fn KEY / OPT / 16 组 / Ver 9.1.2 / TX-RX 扩展
    if has_ext:
        if fe["kind"] == "ad600":
            _emit_ad600_flash_ext(spec, pool, patches, use_ar)
        elif fe["kind"] == "famb":
            _emit_famb_flash_ext(spec, pool, patches, use_1024, use_11, use_ar)

    patches = pool.allocs + patches
    patches.sort(key=lambda item: item[0])
    for i in range(len(patches) - 1):
        a0, o0, n0, _ = patches[i]
        a1, _o1, _n1, _ = patches[i + 1]
        assert len(o0) == len(n0) and a0 + len(n0) <= a1, (spec["id"], hex(a0), len(n0), hex(a1))
    return patches, ar_sync_addr


def _collect_x1t_ext_patches(
    spec: dict,
    key: int,
    opts: dict | None = None,
) -> tuple[list[tuple[int, bytes, bytes, str]], int]:
    """构造 X1T-C / X1T-N / X1T-S 扩展补丁（独立 C.Fn KEY(OFF/ON/AR) + 16 组 GR + 版本 9.1 + 1/1024..1.1/1 + 抗重放）。"""
    xe = spec["x1t_ext"]
    ar = spec.get("ar_ext")
    opts = opts if opts is not None else {"anti_replay": True, "tx_id": 0}
    use_ar = bool(opts.get("anti_replay", True)) and bool(ar)
    kind = xe["kind"]
    n_orig = xe["cfn_count_orig"]
    key_idx = n_orig
    gr_idx = n_orig + 1
    key_ram = xe["key_ram"]
    gr_ram = xe["gr_ram"]
    cfn_sel = xe["cfn_sel_ram"]
    ee_rd = xe["ee_rd_fn"]
    ee_wr = xe["ee_wr_fn"]
    draw7_v2 = xe["draw7_v2_fn"]

    patches: list[tuple[int, bytes, bytes, str]] = []
    ar_sync_addr = 0
    ar_pool: _CavePool | None = None
    ar_key_step_fn = 0
    ar_disp_v2_fn = 0
    ar_disp_v1_fn = 0

    if use_ar:
        ar_pool = _CavePool(spec, use_dial=False, use_eep=False)
        ar_sync_addr = _emit_avr_anti_replay(spec, key, opts, ar_pool, patches)

        # 7-seg index 0x1F (.data 末尾冗余 'E' 0xE9 -> 0x60 'r', g+e) 用于 X1T C.Fn 显示 "Ar"
        patches.append((
            xe["seg_r_flash_addr"], b"\xe9", b"\x60",
            "X1T 7 段数码管字库槽 0x1F (0xE9->0x60 'r') 供 C.Fn KEY 抗重放显示 'Ar'",
        ))

        def _mk_x1t_key_ar(addr: int) -> bytes:
            a = _AvrAsm(addr)
            a.emit(_avr_lds(24, key_ram))
            a.emit(_avr_and(25, 25))
            a.brne("xk_dn")
            a.emit(_avr_inc(24))
            a.emit(_avr_cpi(24, 3))
            a.brcs("xk_st")
            a.emit(_avr_ldi(24, 0))
            a.rjmp("xk_st")
            a.label("xk_dn")
            a.emit(_avr_and(24, 24))
            a.brne("xk_dec")
            a.emit(_avr_ldi(24, 2))
            a.rjmp("xk_st")
            a.label("xk_dec")
            a.emit(_avr_dec(24))
            a.label("xk_st")
            a.emit(_avr_sts(key_ram, 24))
            a.emit(_avr_push(25))
            a.emit(_avr_lds(24, spec["id_addr"]))
            a.emit(_avr_call(spec["sync_fn"]))
            a.emit(_avr_pop(25))
            a.emit(_avr_ret())
            return a.link()

        def _mk_x1t_dv2_ar(addr: int) -> bytes:
            a = _AvrAsm(addr)
            a.emit(_avr_lds(24, key_ram))
            a.emit(_avr_cpi(24, 2))
            a.breq("dv2_ar")
            a.emit(_avr_jmp(xe["cfn_disp_v2_bool"]))
            a.label("dv2_ar")
            a.emit(_avr_ldi(22, 0x08)); a.emit(_avr_ldi(24, 0x0A)); a.emit(_avr_call(draw7_v2))
            a.emit(_avr_ldi(22, 0x0A)); a.emit(_avr_ldi(24, 0x1F)); a.emit(_avr_call(draw7_v2))
            a.emit(_avr_jmp(xe["cfn_disp_v2_done"]))
            return a.link()

        ar_key_step_fn = ar_pool.alloc_code(_mk_x1t_key_ar, "X1T C.Fn KEY 三态 (0=--,1=On,2=Ar) 切换与即时 SYNC")
        ar_disp_v2_fn = ar_pool.alloc_code(_mk_x1t_dv2_ar, "X1T V2 LCD C.Fn KEY 显示 (--/On/Ar)")
        if "cfn_disp_v1" in xe:
            def _mk_x1t_dv1_ar(addr: int) -> bytes:
                a = _AvrAsm(addr)
                a.emit(_avr_lds(24, key_ram))
                a.emit(_avr_cpi(24, 2))
                a.breq("dv1_ar")
                a.emit(_avr_jmp(xe["cfn_disp_v1_bool"]))
                a.label("dv1_ar")
                a.emit(_avr_ldi(28, 0x0A))
                a.emit(_avr_ldi(29, 0x1F))
                a.emit(_avr_jmp(xe["cfn_disp_v1_draw"]))
                return a.link()
            ar_disp_v1_fn = ar_pool.alloc_code(_mk_x1t_dv1_ar, "X1T V1 LCD C.Fn KEY 显示 (--/On/Ar)")

    # 1) __do_clear_bss 扩展（覆盖 KEY_RAM, GR_RAM 与 49B 抗重放 SRAM）
    bss_ext = ar["bss_total_ext"] if (use_ar and ar and ar.get("bss_total_ext")) else 2
    assert (xe["bss_end_lo"] + bss_ext) <= 0xFF
    patches.append((
        xe["bss_cpi_addr"],
        bytes.fromhex(xe["bss_cpi_orig"]),
        _avr_cpi(26, (xe["bss_end_lo"] + bss_ext) & 0xFF),
        f"__do_clear_bss 扩展 +{bss_ext}B 清零 KEY_RAM(0x{key_ram:04X}), GR_RAM(0x{gr_ram:04X})"
        + (" 与抗重放状态区" if use_ar else ""),
    ))

    # 2) 版本显示 -> 9.1（V1/V2 均使用完整 7 段数码管，绝不使用 1/2/3 专用 CH 十位）
    if "ver_v1_addr" in xe:
        av1 = _AvrAsm(xe["ver_v1_addr"])
        av1.emit(_avr_ldi(22, 0x17)); av1.emit(_avr_ldi(24, 0x14)); av1.emit(_avr_call(xe["draw7_v1_fn"]))
        av1.emit(_avr_ldi(22, 0x16)); av1.emit(_avr_ldi(24, 0x00)); av1.emit(_avr_call(xe["set_seg_fn"]))
        av1.emit(_avr_ldi(22, 0x14)); av1.emit(_avr_ldi(24, 0x09)); av1.emit(_avr_call(xe["draw7_v1_fn"]))
        av1.emit(_avr_ldi(22, 0x12)); av1.emit(_avr_ldi(24, 0x01)); av1.emit(_avr_call(xe["draw7_v1_fn"]))
        v1_b = av1.link()
        v1_orig = bytes.fromhex(xe["ver_v1_orig"])
        assert len(v1_b) == len(v1_orig)
        patches.append((xe["ver_v1_addr"], v1_orig, v1_b, "X1T V1 LCD 版本显示 -> U 9.1"))

    v2_orig = bytes.fromhex(xe["ver_v2_orig"])
    av2 = _AvrAsm(xe["ver_v2_addr"])
    av2.emit(_avr_ldi(22, 0x14)); av2.emit(_avr_ldi(24, 0x14)); av2.emit(_avr_call(draw7_v2))
    av2.emit(_avr_ldi(22, 0x16)); av2.emit(_avr_ldi(24, 0x12)); av2.emit(_avr_call(draw7_v2))
    av2.emit(_avr_ldi(22, 0x0E)); av2.emit(_avr_ldi(24, 0x09)); av2.emit(_avr_call(draw7_v2))
    av2.emit(_avr_ldi(22, 0x10)); av2.emit(_avr_ldi(24, 0x01)); av2.emit(_avr_call(draw7_v2))
    v2_b = av2.link()
    assert len(v2_b) <= len(v2_orig)
    v2_b += _avr_nop() * ((len(v2_orig) - len(v2_b)) // 2)
    patches.append((xe["ver_v2_addr"], v2_orig, v2_b, "X1T V2 LCD 版本显示 -> U- 9.1（完整 7 段数码管）"))

    # 3) C.Fn 项数 N -> N+2（新增 KEY 与 GR 两项）
    patches.append((
        xe["cfn_up_wrap"], _avr_cpi(24, n_orig), _avr_cpi(24, n_orig + 2),
        f"C.Fn UP 菜单上限 {n_orig} -> {n_orig + 2}（新增 KEY={key_idx}, GR={gr_idx}）",
    ))
    patches.append((
        xe["cfn_dn_wrap"], _avr_ldi(24, n_orig - 1), _avr_ldi(24, n_orig + 1),
        f"C.Fn DN 回绕项 {n_orig - 1} -> {n_orig + 1}（GR={gr_idx}）",
    ))

    # 4) 在压缩后的行组标绘制区构造代码洞 + 全部钩子
    def _emit_send_a9_hook(a: _AvrAsm) -> None:
        a.label("hook_send_a9")
        a.emit(_avr_cpi(24, 0x50))
        a.breq("a9_done")
        a.emit(_avr_lds(25, gr_ram))
        a.emit(_avr_add(24, 25))
        a.emit(_avr_subi(24, 0xF6))
        a.emit(_avr_andi(24, 0x0F))
        a.label("a9_done")
        a.emit(_avr_jmp(xe["send_a9_gr"] + 6))

    def _emit_hooks_core(a: _AvrAsm, include_ee_save_reset: bool, include_send_a9: bool = True) -> None:
        # 4a) hook_val_edit: r25=0(UP) / 1(DN)
        a.label("hook_val_edit")
        a.emit(_avr_lds(24, cfn_sel))
        a.emit(_avr_cpi(24, key_idx))
        a.breq("val_do_key")
        a.emit(_avr_cpi(24, gr_idx))
        a.breq("val_do_gr")
        if xe["val_uses_r18"]:
            a.emit(_avr_mov(18, 24))
            a.emit(_avr_and(25, 25))
            a.brne("val_orig_dn")
            a.emit(_avr_jmp(xe["cfn_val_up"] + 6))
            a.label("val_orig_dn")
            a.emit(_avr_jmp(xe["cfn_val_dn"] + 6))
        else:
            a.emit(_avr_and(25, 25))
            a.emit(_avr_ldi(25, 0))  # ldi 不影响 Z 标志
            a.brne("val_orig_dn")
            a.emit(_avr_jmp(xe["cfn_val_up"] + 6))
            a.label("val_orig_dn")
            a.emit(_avr_jmp(xe["cfn_val_dn"] + 6))

        a.label("val_do_key")
        if use_ar:
            a.emit(_avr_call(ar_key_step_fn))
        else:
            a.emit(_avr_ldi(24, 1))
            a.emit(_avr_sub(24, 25))  # UP(0)->1(On), DN(1)->0(--)
            a.emit(_avr_sts(key_ram, 24))
            a.emit(_avr_push(25))
            a.emit(_avr_lds(24, spec["id_addr"]))
            a.emit(_avr_call(spec["sync_fn"]))
            a.emit(_avr_pop(25))
        a.rjmp("val_done")

        a.label("val_do_gr")
        a.emit(_avr_lds(24, gr_ram))
        a.emit(_avr_and(25, 25))
        a.brne("gr_dec")
        a.emit(_avr_subi(24, 0xFE))  # +2，下面 dec 得 +1
        a.label("gr_dec")
        a.emit(_avr_dec(24))
        a.emit(_avr_andi(24, 0x0F))
        a.emit(_avr_sts(gr_ram, 24))

        a.label("val_done")
        a.emit(_avr_and(25, 25))
        a.brne("val_exit_dn")
        a.emit(_avr_jmp(xe["cfn_val_up_exit"]))
        a.label("val_exit_dn")
        a.emit(_avr_jmp(xe["cfn_val_dn_exit"]))

        # 4b) hook_disp_v2
        a.label("hook_disp_v2")
        a.emit(_avr_cpi(30, key_idx))
        a.brne("dv2_chk_gr")
        if use_ar:
            a.emit(_avr_jmp(ar_disp_v2_fn))
        else:
            a.emit(_avr_lds(24, key_ram))
            a.emit(_avr_jmp(xe["cfn_disp_v2_bool"]))
        a.label("dv2_chk_gr")
        a.emit(_avr_cpi(30, gr_idx))
        a.brne("dv2_orig")
        a.emit(_avr_ldi(22, 0x08))
        a.emit(_avr_ldi(24, 0x12))  # '-'
        a.emit(_avr_call(draw7_v2))
        a.emit(_avr_lds(24, gr_ram))
        a.emit(_avr_subi(24, 0xF6))  # +10
        a.emit(_avr_andi(24, 0x0F))  # 0..5 -> 0x0A..0x0F (A..F), 6..15 -> 0x00..0x09 (0..9)
        a.emit(_avr_ldi(22, 0x0A))
        a.emit(_avr_call(draw7_v2))
        a.emit(_avr_jmp(xe["cfn_disp_v2_done"]))
        a.label("dv2_orig")
        a.emit(bytes.fromhex(xe["cfn_disp_v2_orig"]))
        a.emit(_avr_jmp(xe["cfn_disp_v2"] + 6))

        # 4c) hook_disp_v1（仅 X1T-C / X1T-N 双屏机型）
        if "cfn_disp_v1" in xe:
            a.label("hook_disp_v1")
            a.emit(_avr_cpi(30, key_idx))
            a.brne("dv1_chk_gr")
            if use_ar:
                a.emit(_avr_jmp(ar_disp_v1_fn))
            else:
                a.emit(_avr_lds(24, key_ram))
                a.emit(_avr_jmp(xe["cfn_disp_v1_bool"]))
            a.label("dv1_chk_gr")
            a.emit(_avr_cpi(30, gr_idx))
            a.brne("dv1_orig")
            a.emit(_avr_ldi(28, 0x12))  # '-'
            a.emit(_avr_lds(29, gr_ram))
            a.emit(_avr_subi(29, 0xF6))
            a.emit(_avr_andi(29, 0x0F))
            a.emit(_avr_jmp(xe["cfn_disp_v1_draw"]))
            a.label("dv1_orig")
            a.emit(bytes.fromhex(xe["cfn_disp_v1_orig"]))
            a.emit(_avr_jmp(xe["cfn_disp_v1"] + 6))

        # 4d) hook_send_a9: ALL=0x50 保持不变，其余 (gr + GR_RAM + 10) & 0x0F
        if include_send_a9:
            _emit_send_a9_hook(a)

        # 4e) hook_ee_load: 读 EEPROM Page1[0]->KEY (<=2/1) 与 Page1[1]->GR (<=15)
        a.label("hook_ee_load")
        a.emit(_avr_ldi(22, 0x00))
        a.emit(_avr_ldi(24, 0x01))
        a.emit(_avr_call(ee_rd))
        a.emit(_avr_cpi(24, 0x03 if use_ar else 0x02))
        a.brcs("eel_k_ok")
        a.emit(_avr_ldi(24, 0x00))
        a.label("eel_k_ok")
        a.emit(_avr_sts(key_ram, 24))
        a.emit(_avr_ldi(22, 0x01))
        a.emit(_avr_ldi(24, 0x01))
        a.emit(_avr_call(ee_rd))
        a.emit(_avr_cpi(24, 0x10))
        a.brcs("eel_g_ok")
        a.emit(_avr_ldi(24, 0x00))
        a.label("eel_g_ok")
        a.emit(_avr_sts(gr_ram, 24))
        a.emit(_avr_pop(29))
        a.emit(_avr_pop(28))
        a.emit(_avr_jmp(xe["ee_load_end"] + 4))

        if include_ee_save_reset:
            _emit_ee_save_reset(a)

    def _emit_ee_save_reset(a: _AvrAsm) -> None:
        # r28/r29 已由外层函数压栈，可安全用作 callee-saved 暂存
        a.label("hook_ee_save")
        a.emit(_avr_ldi(28, 0x00))
        a.emit(_avr_lds(29, key_ram))
        a.rcall("ee_sync1")
        a.emit(_avr_ldi(28, 0x01))
        a.emit(_avr_lds(29, gr_ram))
        a.rcall("ee_sync1")
        a.emit(_avr_pop(29))
        a.emit(_avr_pop(28))
        a.emit(_avr_jmp(xe["ee_save_end"] + 4))

        a.label("hook_ee_reset")
        a.emit(_avr_sts(key_ram, 1))
        a.emit(_avr_sts(gr_ram, 1))
        a.emit(_avr_ldi(28, 0x00))
        a.emit(_avr_ldi(29, 0x00))
        a.rcall("ee_sync1")
        a.emit(_avr_ldi(28, 0x01))
        a.rcall("ee_sync1")
        a.emit(_avr_pop(29))
        a.emit(_avr_pop(28))
        a.emit(_avr_jmp(xe["ee_reset_end"] + 4))

        a.label("ee_sync1")
        a.emit(_avr_mov(22, 28))
        a.emit(_avr_ldi(24, 0x01))
        a.emit(_avr_call(ee_rd))
        a.emit(_avr_cp(24, 29))
        a.breq("ee_sync1_ret")
        a.emit(_avr_mov(20, 29))
        a.emit(_avr_mov(22, 28))
        a.emit(_avr_ldi(24, 0x01))
        a.emit(_avr_jmp(ee_wr))
        a.label("ee_sync1_ret")
        a.emit(_avr_ret())

    cave1_orig = bytes.fromhex(xe["cave1_orig"])
    a1 = _AvrAsm(xe["cave1_addr"])
    labels: dict[str, int] = {}

    if kind == "x1tc":
        # 压缩 0x02E20..0x02F5E (318B)：r24=1..3, scroll=[0x231C]<3, V1/V2=[0x23D8]
        a1.emit(_avr_lds(25, xe["scroll_ram"]))
        a1.emit(_avr_cpi(25, 0x03))
        a1.brcc("c1_exit")
        a1.emit(_avr_lds(25, xe["v2_flag_ram"]))
        a1.emit(_avr_and(25, 25))
        a1.brne("c1_v2")
        # V1: r24=1 -> 0x01D38(0x0A); r24=2 -> 0x01C44(0x0B,1); r24=3 -> 0x01C44(0x0C,0)
        a1.emit(_avr_cpi(24, 1))
        a1.brne("v1_r2")
        a1.emit(_avr_ldi(24, 0x0A))
        a1.emit(_avr_call(xe["v1_r1_fn"]))
        a1.rjmp("c1_exit")
        a1.label("v1_r2")
        a1.emit(_avr_cpi(24, 2))
        a1.brne("v1_r3")
        a1.emit(_avr_ldi(22, 1))
        a1.emit(_avr_ldi(24, 0x0B))
        a1.rjmp("v1_c23")
        a1.label("v1_r3")
        a1.emit(_avr_cpi(24, 3))
        a1.brne("c1_exit")
        a1.emit(_avr_ldi(22, 0))
        a1.emit(_avr_ldi(24, 0x0C))
        a1.label("v1_c23")
        a1.emit(_avr_call(xe["v1_r23_fn"]))
        a1.rjmp("c1_exit")
        # V2: r24=1 -> 0x01B74(0x0A,0); r24=2 -> 0x01BDC(0x0B,0); r24=3 -> 0x01BDC(0x0C,3)
        a1.label("c1_v2")
        a1.emit(_avr_ldi(22, 0))
        a1.emit(_avr_cpi(24, 1))
        a1.brne("v2_r2")
        a1.emit(_avr_ldi(24, 0x0A))
        a1.emit(_avr_call(xe["v2_r1_fn"]))
        a1.rjmp("c1_exit")
        a1.label("v2_r2")
        a1.emit(_avr_cpi(24, 2))
        a1.brne("v2_r3")
        a1.emit(_avr_ldi(24, 0x0B))
        a1.rjmp("v2_c23")
        a1.label("v2_r3")
        a1.emit(_avr_cpi(24, 3))
        a1.brne("c1_exit")
        a1.emit(_avr_ldi(22, 3))
        a1.emit(_avr_ldi(24, 0x0C))
        a1.label("v2_c23")
        a1.emit(_avr_call(xe["v2_r23_fn"]))
        a1.label("c1_exit")
        a1.rjmp(xe["cave1_exit"])

        _emit_hooks_core(a1, include_ee_save_reset=False, include_send_a9=False)
        c1_b = a1.link()
        assert len(c1_b) <= len(cave1_orig), (kind, len(c1_b), len(cave1_orig))
        c1_b += _avr_nop() * ((len(cave1_orig) - len(c1_b)) // 2)
        patches.append((xe["cave1_addr"], cave1_orig, c1_b, "X1T-C 代码洞 #1（压缩 V1/V2 组标 + C.Fn KEY/GR/ee_load）"))
        labels.update(a1.labels)

        # Cave #2 (0x02D62..0x02DF6, 148B): 压缩 3x3 滚动表 + ee_save/ee_reset + send_a9
        cave2_orig = bytes.fromhex(xe["cave2_orig"])
        a2 = _AvrAsm(xe["cave2_addr"])
        a2.emit(_avr_mov(25, 24))
        a2.emit(_avr_subi(25, 1))
        a2.emit(_avr_cpi(25, 3))
        a2.brcc("c2_exit")
        a2.emit(_avr_lds(24, xe["scroll_ram"]))
        a2.emit(_avr_cpi(24, 3))
        a2.brcc("c2_exit")
        a2.emit(_avr_add(24, 25))
        a2.emit(_avr_subi(24, 0xFE))  # +2 == (scroll + r24 + 1)
        a2.label("c2_mod")
        a2.emit(_avr_cpi(24, 3))
        a2.brcs("c2_mod_ok")
        a2.emit(_avr_subi(24, 3))
        a2.rjmp("c2_mod")
        a2.label("c2_mod_ok")
        a2.emit(_avr_subi(24, 0xF6))  # +0x0A -> 0x0A/0x0B/0x0C
        a2.emit(_avr_ldi(22, 0))
        a2.emit(_avr_and(25, 25))
        a2.brne("c2_r23")
        a2.emit(_avr_call(xe["v2_r1_fn"]))
        a2.rjmp("c2_exit")
        a2.label("c2_r23")
        a2.emit(_avr_cpi(25, 2))
        a2.brne("c2_call23")
        a2.emit(_avr_ldi(22, 3))
        a2.label("c2_call23")
        a2.emit(_avr_call(xe["v2_r23_fn"]))
        a2.label("c2_exit")
        a2.rjmp(xe["cave2_exit"])
        _emit_ee_save_reset(a2)
        _emit_send_a9_hook(a2)
        c2_b = a2.link()
        assert len(c2_b) <= len(cave2_orig), (kind, "cave2", len(c2_b), len(cave2_orig))
        c2_b += _avr_nop() * ((len(cave2_orig) - len(c2_b)) // 2)
        patches.append((xe["cave2_addr"], cave2_orig, c2_b, "X1T-C 代码洞 #2（压缩 3x3 组标 + ee_save/ee_reset）"))
        labels.update(a2.labels)

    elif kind == "x1tn":
        # 压缩 0x02974..0x02BE0 (620B)：V1/V2 均查 6 字节循环表 [0E,10,0A,0B,0C,0D]
        a1.emit(_avr_mov(25, 24))
        a1.emit(_avr_subi(25, 1))
        a1.emit(_avr_cpi(25, 3))
        a1.brcc("n_oob")
        a1.emit(_avr_lds(31, xe["scroll_ram"] + 1))
        a1.emit(_avr_and(31, 31))
        a1.brne("n_oob")
        a1.emit(_avr_lds(30, xe["scroll_ram"]))
        a1.emit(_avr_cpi(30, 6))
        a1.brcc("n_oob")
        a1.emit(_avr_add(30, 25))
        a1.emit(_avr_cpi(30, 6))
        a1.brcs("n_mod_ok")
        a1.emit(_avr_subi(30, 6))
        a1.label("n_mod_ok")
        # 6B 常量表偏移将在第二趟解析；先放前面跳过或尾部放表（用已知标签定位！）
        a1.rjmp("n_lookup")
        a1.label("n_tbl6")
        a1.emit(bytes([0x0E, 0x10, 0x0A, 0x0B, 0x0C, 0x0D]))
        a1.label("n_lookup")
        tbl6_addr = a1.labels["n_tbl6"]
        t_lo, t_hi = _avr_neg16(tbl6_addr)
        a1.emit(_avr_ldi(31, 0))
        a1.emit(_avr_subi(30, t_lo))
        a1.emit(_avr_sbci(31, t_hi))
        a1.emit(_avr_lpm_z(24))
        a1.emit(_avr_lds(30, xe["v2_flag_ram"]))
        a1.emit(_avr_and(30, 30))
        a1.brne("n_v2")
        # V1: r25=0 -> v1_r1; r25=1 -> v1_r23(r22=1); r25=2 -> v1_r23(r22=0)
        a1.emit(_avr_and(25, 25))
        a1.brne("nv1_23")
        a1.emit(_avr_call(xe["v1_r1_fn"]))
        a1.rjmp("n_exit")
        a1.label("nv1_23")
        a1.emit(_avr_ldi(22, 1))
        a1.emit(_avr_cpi(25, 1))
        a1.breq("nv1_c23")
        a1.emit(_avr_ldi(22, 0))
        a1.label("nv1_c23")
        a1.emit(_avr_call(xe["v1_r23_fn"]))
        a1.rjmp("n_exit")
        # V2: r25=0 -> v2_r1(r22=0); r25=1 -> v2_r23(r22=0); r25=2 -> v2_r23(r22=3)
        a1.label("n_v2")
        a1.emit(_avr_ldi(22, 0))
        a1.emit(_avr_and(25, 25))
        a1.brne("nv2_23")
        a1.emit(_avr_call(xe["v2_r1_fn"]))
        a1.rjmp("n_exit")
        a1.label("nv2_23")
        a1.emit(_avr_cpi(25, 2))
        a1.brne("nv2_c23")
        a1.emit(_avr_ldi(22, 3))
        a1.label("nv2_c23")
        a1.emit(_avr_call(xe["v2_r23_fn"]))
        a1.label("n_exit")
        a1.rjmp(xe["cave1_exit"])
        a1.label("n_oob")
        a1.emit(_avr_lds(30, xe["v2_flag_ram"]))
        a1.emit(_avr_and(30, 30))
        a1.brne("n_exit")
        a1.emit(_avr_jmp(xe["cave1_oob"]))

        _emit_hooks_core(a1, include_ee_save_reset=True)
        c1_b = a1.link()
        assert len(c1_b) <= len(cave1_orig), (kind, len(c1_b), len(cave1_orig))
        c1_b += _avr_nop() * ((len(cave1_orig) - len(c1_b)) // 2)
        patches.append((xe["cave1_addr"], cave1_orig, c1_b, "X1T-N 代码洞（压缩 V1/V2 组标 + C.Fn KEY/GR/send_a9/EEPROM 全链路）"))
        labels.update(a1.labels)

    else:  # x1ts
        # 压缩 0x01944..0x01AF6 (434B)：5 组查 6B 表，否则查 4B 表
        a1.emit(_avr_mov(25, 24))
        a1.emit(_avr_subi(25, 1))
        a1.emit(_avr_cpi(25, 3))
        a1.brcc("s_oob")
        a1.emit(_avr_lds(31, xe["scroll_ram"] + 1))
        a1.emit(_avr_and(31, 31))
        a1.brne("s_oob")
        a1.emit(_avr_lds(30, xe["scroll_ram"]))
        a1.rjmp("s_chk5")
        a1.label("s_tbl6")
        a1.emit(bytes([0x0E, 0x10, 0x0A, 0x0B, 0x0C, 0x0D]))
        a1.label("s_tbl4")
        a1.emit(bytes([0x0C, 0x10, 0x0A, 0x0B]))
        a1.label("s_chk5")
        a1.emit(_avr_lds(24, xe["gr_cnt_ram"]))
        a1.emit(_avr_cpi(24, 5))
        a1.brne("s_mode4")
        a1.emit(_avr_cpi(30, 6))
        a1.brcc("s_oob")
        a1.emit(_avr_add(30, 25))
        a1.emit(_avr_cpi(30, 6))
        a1.brcs("s_t6_ok")
        a1.emit(_avr_subi(30, 6))
        a1.label("s_t6_ok")
        t6_lo, t6_hi = _avr_neg16(a1.labels["s_tbl6"])
        a1.emit(_avr_ldi(31, 0))
        a1.emit(_avr_subi(30, t6_lo))
        a1.emit(_avr_sbci(31, t6_hi))
        a1.rjmp("s_draw")
        a1.label("s_mode4")
        a1.emit(_avr_cpi(30, 4))
        a1.brcc("s_oob")
        a1.emit(_avr_add(30, 25))
        a1.emit(_avr_cpi(30, 4))
        a1.brcs("s_t4_ok")
        a1.emit(_avr_subi(30, 4))
        a1.label("s_t4_ok")
        t4_lo, t4_hi = _avr_neg16(a1.labels["s_tbl4"])
        a1.emit(_avr_ldi(31, 0))
        a1.emit(_avr_subi(30, t4_lo))
        a1.emit(_avr_sbci(31, t4_hi))
        a1.label("s_draw")
        a1.emit(_avr_lpm_z(24))
        a1.emit(_avr_ldi(22, 0))
        a1.emit(_avr_and(25, 25))
        a1.brne("s_r23")
        a1.rjmp(xe["v2_r1_fn"])
        a1.label("s_r23")
        a1.emit(_avr_cpi(25, 2))
        a1.brne("s_j23")
        a1.emit(_avr_ldi(22, 3))
        a1.label("s_j23")
        a1.rjmp(xe["v2_r23_fn"])
        a1.label("s_oob")
        a1.rjmp(xe["cave1_exit"])

        _emit_hooks_core(a1, include_ee_save_reset=True)
        c1_b = a1.link()
        assert len(c1_b) <= len(cave1_orig), (kind, len(c1_b), len(cave1_orig))
        c1_b += _avr_nop() * ((len(cave1_orig) - len(c1_b)) // 2)
        patches.append((xe["cave1_addr"], cave1_orig, c1_b, "X1T-S 代码洞（压缩 5/3 组标 + C.Fn KEY/GR/send_a9/EEPROM 全链路）"))
        labels.update(a1.labels)

    # 5) 挂载全部 6/7 处跳转钩子
    patches.append((
        xe["cfn_val_up"], bytes.fromhex(xe["cfn_val_up_orig"]),
        _avr_ldi(25, 0) + _avr_jmp(labels["hook_val_edit"]),
        f"C.Fn UP 改值钩子 -> 0x{labels['hook_val_edit']:05X}（独立 KEY + 16 组 GR）",
    ))
    patches.append((
        xe["cfn_val_dn"], bytes.fromhex(xe["cfn_val_dn_orig"]),
        _avr_ldi(25, 1) + _avr_jmp(labels["hook_val_edit"]),
        f"C.Fn DN 改值钩子 -> 0x{labels['hook_val_edit']:05X}（独立 KEY + 16 组 GR）",
    ))
    patches.append((
        xe["cfn_disp_v2"], bytes.fromhex(xe["cfn_disp_v2_orig"]),
        _avr_jmp(labels["hook_disp_v2"]) + _avr_nop(),
        f"C.Fn V2 显示钩子 -> 0x{labels['hook_disp_v2']:05X}（KEY=--/On, GR=-A..-F/-0..-9）",
    ))
    if "cfn_disp_v1" in xe:
        patches.append((
            xe["cfn_disp_v1"], bytes.fromhex(xe["cfn_disp_v1_orig"]),
            _avr_jmp(labels["hook_disp_v1"]) + _avr_nop(),
            f"C.Fn V1 显示钩子 -> 0x{labels['hook_disp_v1']:05X}（KEY=--/On, GR=-A..-F/-0..-9）",
        ))
    patches.append((
        xe["send_a9_gr"], bytes.fromhex(xe["send_a9_gr_orig"]),
        _avr_jmp(labels["hook_send_a9"]) + _avr_nop(),
        f"2.4G send_a9 16 组映射钩子 -> 0x{labels['hook_send_a9']:05X}（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）",
    ))
    pop_orig = _avr_pop(29) + _avr_pop(28)
    patches.append((
        xe["ee_load_end"], pop_orig, _avr_jmp(labels["hook_ee_load"]),
        f"EEPROM 开机加载钩子 -> 0x{labels['hook_ee_load']:05X}（Page1[0]=KEY, Page1[1]=GR）",
    ))
    patches.append((
        xe["ee_save_end"], pop_orig, _avr_jmp(labels["hook_ee_save"]),
        f"EEPROM 保存钩子 -> 0x{labels['hook_ee_save']:05X}（Page1[0]=KEY, Page1[1]=GR）",
    ))
    patches.append((
        xe["ee_reset_end"], pop_orig, _avr_jmp(labels["hook_ee_reset"]),
        f"EEPROM 恢复出厂钩子 -> 0x{labels['hook_ee_reset']:05X}（清零 KEY 与 GR）",
    ))

    # 6) 功率全解锁 1/1024(0x64) .. 1/512(0x5A) .. 1/1(0x00) .. 1.1/1(0xFE)
    pe = xe.get("pwr_ext")
    if pe:
        is_8ev = pe["is_8ev"]
        max_pwr = 0x50 if is_8ev else 0x3C
        oem_lim = 0x41 if is_8ev else 0x31
        cur_pwr = pe["cur_pwr"]
        cur_disp = pe["cur_disp"]
        pwr_vals = [((i * 8) // 3) if is_8ev else (i * 2) for i in range(31)]
        pwr_tbl_b = bytes(pwr_vals) + b"\x00"
        disp_tbl_b = bytes(pwr_vals[((i + 2) // 3) * 3] for i in range(31)) + b"\x00"
        eep_tbl_b = bytes(((i * 10 + 1) // 3) for i in range(31)) + b"\x00"
        disp_ext_b = bytes([
            0xFE, 1, 1, 0,          # 1.1/1 -> 1/11
            pwr_vals[25], 5, 1, 7,  # 1/512+0.7 -> 1/51 +0.7
            pwr_vals[26], 5, 1, 3,  # 1/512+0.3 -> 1/51 +0.3
            pwr_vals[27], 5, 1, 0,  # 1/512     -> 1/51
            pwr_vals[28], 1, 0, 7,  # 1/1024+0.7 -> 1/10 +0.7
            pwr_vals[29], 1, 0, 3,  # 1/1024+0.3 -> 1/10 +0.3
            pwr_vals[30], 1, 0, 0,  # 1/1024     -> 1/10
            0x00, 0x00,
        ])

        sc = pe["enc_sw_cave"]
        sc_orig = bytes.fromhex(sc["orig_hex"])
        asw = _AvrAsm(sc["start"])
        asw.label("pwr_tbl");  asw.emit(pwr_tbl_b)
        asw.label("disp_tbl"); asw.emit(disp_tbl_b)
        asw.label("eep_tbl");  asw.emit(eep_tbl_b)
        asw.label("disp_ext"); asw.emit(disp_ext_b)
        pt_lo, pt_hi = _avr_neg16(asw.labels["pwr_tbl"])
        dt_lo, dt_hi = _avr_neg16(asw.labels["disp_tbl"])
        et_lo, et_hi = _avr_neg16(asw.labels["eep_tbl"])
        dx_addr = asw.labels["disp_ext"]

        # x1t_step_val(r30=old_pwr, r25=0(UP)/1(DN)) -> r24=new_pwr, r25=new_disp
        asw.label("step_val")
        asw.emit(_avr_and(25, 25))
        asw.brne("sv_dn")
        # UP: 0xFE or 0x00 -> 0xFE (1.1/1)
        asw.emit(_avr_cpi(30, 0xFE))
        asw.breq("ret_od")
        asw.emit(_avr_and(30, 30))
        asw.brne("sv_up_calc")
        asw.label("ret_od")
        asw.emit(_avr_ldi(24, 0xFE))
        asw.emit(_avr_ldi(25, 0xFE))
        asw.emit(_avr_ret())
        asw.label("sv_up_calc")
        _emit_pwr_to_idx(asw, is_8ev, 30, 24, 31, "sv_clamp30")
        asw.emit(_avr_and(24, 24))
        asw.breq("sv_lut")
        asw.emit(_avr_dec(24))
        asw.rjmp("sv_lut")
        # DN: 0xFE -> 0x00 (1/1, 绝不跳过 1/1!)
        asw.label("sv_dn")
        asw.emit(_avr_cpi(30, 0xFE))
        asw.brne("sv_dn_calc")
        asw.emit(_avr_ldi(24, 0x00))
        asw.emit(_avr_ldi(25, 0x00))
        asw.emit(_avr_ret())
        asw.label("sv_dn_calc")
        _emit_pwr_to_idx(asw, is_8ev, 30, 24, 31, "sv_clamp30")
        asw.emit(_avr_cpi(24, 30))
        asw.brcc("sv_clamp30")
        asw.emit(_avr_inc(24))
        asw.rjmp("sv_lut")
        asw.label("sv_clamp30")
        asw.emit(_avr_ldi(24, 30))
        asw.label("sv_lut")
        asw.emit(_avr_mov(25, 24))
        asw.emit(_avr_mov(30, 24))
        asw.emit(_avr_ldi(31, 0))
        asw.emit(_avr_subi(30, pt_lo))
        asw.emit(_avr_sbci(31, pt_hi))
        asw.emit(_avr_lpm_z(24))
        asw.emit(_avr_mov(30, 25))
        asw.emit(_avr_ldi(31, 0))
        asw.emit(_avr_subi(30, dt_lo))
        asw.emit(_avr_sbci(31, dt_hi))
        asw.emit(_avr_lpm_z(25))
        asw.emit(_avr_ret())

        # x1t_dial_step(r30=cur_pwr, r25=0/1) -> sts cur_pwr/cur_disp
        asw.label("dial_step")
        asw.rcall("step_val")
        asw.emit(_avr_sts(cur_pwr, 24))
        asw.emit(_avr_sts(cur_disp, 25))
        asw.emit(_avr_ret())

        # hook_all_up / hook_all_dn (r24=gr, r22:23=pwr_arr, r20:21=disp_arr)
        asw.label("all_up")
        asw.emit(_avr_ldi(25, 0))
        asw.rjmp("all_common")
        asw.label("all_dn")
        asw.emit(_avr_ldi(25, 1))
        asw.label("all_common")
        asw.emit(_avr_movw(26, 22))
        asw.emit(_avr_add(26, 24))
        asw.emit(_avr_adc(27, 1))
        asw.emit(_avr_add(20, 24))
        asw.emit(_avr_adc(21, 1))
        asw.emit(_avr_ld_x(30))
        asw.rcall("step_val")
        asw.emit(_avr_st_x(24))
        asw.emit(_avr_movw(30, 20))
        asw.emit(_avr_st_z(25))
        asw.emit(_avr_ret())

        # disp_lookup(r30=pwr) -> Z=1 & r24=d1, r25=d2, r31=frac if matched, else Z=0
        asw.label("disp_lkp")
        asw.emit(_avr_mov(24, 30))
        asw.emit(_avr_ldi(30, _avr_lo8(dx_addr)))
        asw.emit(_avr_ldi(31, _avr_hi8(dx_addr)))
        asw.label("dl_lp")
        asw.emit(_avr_lpm_z_inc(25))
        asw.emit(_avr_and(25, 25))
        asw.breq("dl_miss")
        asw.emit(_avr_cp(25, 24))
        asw.breq("dl_hit")
        asw.emit(_avr_adiw(30, 3))
        asw.rjmp("dl_lp")
        asw.label("dl_hit")
        asw.emit(_avr_lpm_z_inc(24))
        asw.emit(_avr_lpm_z_inc(25))
        asw.emit(_avr_lpm_z(31))
        asw.emit(_avr_cp(1, 1))  # Z=1
        asw.emit(_avr_ret())
        asw.label("dl_miss")
        asw.emit(_avr_ldi(25, 1))
        asw.emit(_avr_and(25, 25))  # Z=0
        asw.emit(_avr_ret())

        for idx_dh, dh in enumerate(pe["disp_hooks"]):
            asw.label(f"disp_h{idx_dh}")
            asw.emit(_avr_cpi(30, oem_lim))
            asw.brcc(f"dh_ext_{idx_dh}")
            asw.emit(_avr_ldi(31, 0))
            asw.emit(_avr_jmp(dh["addr"] + 8))
            asw.label(f"dh_ext_{idx_dh}")
            asw.rcall("disp_lkp")
            asw.brne(f"dh_def_{idx_dh}")
            asw.emit(_avr_mov(dh["rd1"], 24))
            asw.emit(_avr_mov(dh["rd2"], 25))
            asw.emit(_avr_mov(dh["rfr"], 31))
            asw.emit(_avr_jmp(dh["merge"]))
            asw.label(f"dh_def_{idx_dh}")
            asw.emit(_avr_jmp(dh["def"]))

        sc_b = asw.link()
        assert len(sc_b) <= len(sc_orig), (kind, "enc_sw_cave", len(sc_b), len(sc_orig))
        sc_b += _avr_nop() * ((len(sc_orig) - len(sc_b)) // 2)
        patches.append((sc["start"], sc_orig, sc_b,
                        "X1T 复用 enc_pwr 512B 死跳转表：1/1024..1/1..1.1/1 步进/段码显示/ALL 同步代码洞"))

        # enc_pwr 原位替换（0x00..max_pwr -> 0x00..0x64, 0xFE -> 0xFE, 0xFF -> 0xFF, else 0x46）
        ep = pe["enc_pwr"]
        ep_orig = bytes.fromhex(ep["orig_hex"])
        aep = _AvrAsm(ep["start"])
        aep.emit(_avr_cpi(24, 0xFF))
        aep.breq("ep_ret")
        aep.emit(_avr_cpi(24, 0xFE))
        aep.breq("ep_ret")
        _emit_pwr_to_idx(aep, is_8ev, 24, 30, 31, "ep_inv")
        aep.emit(_avr_ldi(31, 0))
        aep.emit(_avr_subi(30, et_lo))
        aep.emit(_avr_sbci(31, et_hi))
        aep.emit(_avr_lpm_z(24))
        aep.label("ep_ret")
        aep.emit(_avr_ret())
        aep.label("ep_inv")
        aep.emit(_avr_ldi(24, 0x46))
        aep.emit(_avr_ret())
        ep_b = aep.link()
        assert len(ep_b) <= len(ep_orig), (kind, "enc_pwr", len(ep_b), len(ep_orig))
        ep_b += _avr_nop() * ((len(ep_orig) - len(ep_b)) // 2)
        patches.append((ep["start"], ep_orig, ep_b,
                        "X1T enc_pwr 拓展支持 1/1024(0x64)..1/512(0x5A)..1/1(0x00) 与 1.1/1(0xFE)"))

        # 挂载 ALL 组步进、单组 4 处拨盘 UP/DN、2 处 LCD 显示钩子、EEPROM 功率/显示校验
        patches.append((pe["all_up"]["start"], bytes.fromhex(pe["all_up"]["orig_hex"]),
                        _avr_jmp(asw.labels["all_up"]), "X1T ALL-组 UP 步进 -> 1/1024..1.1/1"))
        patches.append((pe["all_dn"]["start"], bytes.fromhex(pe["all_dn"]["orig_hex"]),
                        _avr_jmp(asw.labels["all_dn"]), "X1T ALL-组 DN 步进 -> 1.1/1..1/1024"))
        for idx_u, du in enumerate(pe["dial_ups"]):
            du_orig = bytes.fromhex(du["orig_hex"])
            du_new = _avr_ldi(25, 0) + _avr_call(asw.labels["dial_step"]) + _avr_jmp(du["exit"])
            du_new += _avr_nop() * ((len(du_orig) - len(du_new)) // 2)
            patches.append((du["addr"], du_orig, du_new, f"X1T 拨盘 UP #{idx_u+1} -> 1/1024..1/1..1.1/1"))
        for idx_d, dd in enumerate(pe["dial_dns"]):
            dd_orig = bytes.fromhex(dd["orig_hex"])
            dd_new = _avr_ldi(25, 1) + _avr_call(asw.labels["dial_step"]) + _avr_jmp(dd["exit"])
            dd_new += _avr_nop() * ((len(dd_orig) - len(dd_new)) // 2)
            patches.append((dd["addr"], dd_orig, dd_new, f"X1T 拨盘 DN #{idx_d+1} -> 1.1/1..1/1..1/1024"))
        for idx_dh, dh in enumerate(pe["disp_hooks"]):
            dh_orig = bytes.fromhex(dh["orig_hex"])
            dh_new = _avr_jmp(asw.labels[f"disp_h{idx_dh}"]) + _avr_nop() * ((len(dh_orig) - 4) // 2)
            patches.append((dh["addr"], dh_orig, dh_new, f"X1T 段码显示 #{idx_dh+1} 支持 1/51, 1/10, 1/11"))
        for idx_ep, eep in enumerate(pe["ee_pwrs"] + pe["ee_disps"]):
            ee_orig = bytes.fromhex(eep["orig_hex"])
            ae = _AvrAsm(eep["addr"])
            ae.emit(_avr_cpi(24, 0xFE))
            ae.breq(eep["ok"])
            ae.emit(_avr_cpi(24, max_pwr + 1))
            ae.brcs(eep["ok"])
            ae.rjmp(eep["bad"])
            ee_new = ae.link()
            assert len(ee_new) <= len(ee_orig)
            ee_new += _avr_nop() * ((len(ee_orig) - len(ee_new)) // 2)
            patches.append((eep["addr"], ee_orig, ee_new, f"X1T EEPROM 功率校验 #{idx_ep+1} 放行 1/1024..1.1/1(0xFE)"))
    if ar_pool is not None:
        patches = ar_pool.allocs + patches
    patches.sort(key=lambda item: item[0])
    for i in range(len(patches) - 1):
        a0, o0, n0, _ = patches[i]
        a1, _o1, _n1, _ = patches[i + 1]
        assert len(o0) == len(n0) and a0 + len(n0) <= a1, (spec["id"], hex(a0), len(n0), hex(a1))
    return patches, ar_sync_addr


def _collect_payload_patches(
    spec: dict,
    key: int,
    options: dict | None = None,
) -> list[tuple[int, bytes, bytes, str]]:
    """汇总全部平坦镜像原位补丁点：(addr, orig_bytes, new_bytes, desc)。"""
    patches: list[tuple[int, bytes, bytes, str]] = []
    ar_sync_addr = 0

    if spec["mode"] == "cfn":
        # 2) C.Fn 即时生效门
        for idx, g in enumerate(spec["gates"]):
            patches.append((
                g["addr"],
                bytes.fromhex(g["orig_hex"]),
                bytes.fromhex(g["new_hex"]),
                f"C.Fn 即时生效门 #{idx + 1} @ 0x{g['addr']:05X}：修改密钥开关项/ID 均立即重设同步字",
            ))
        # 3) 读者屏蔽 / 佳能热靴保护
        for m in spec["masks"]:
            patches.append((
                m["addr"],
                bytes.fromhex(m["orig_hex"]),
                bytes.fromhex(m["new_hex"]),
                m["desc"],
            ))
        # 4) 14 台 G1 闪光灯增强特性（1/1024 + 1.1/1 途径A + 主屏 [KEY]/[AR]/[ATK] + 独立 C.Fn + 抗重放）
        if spec.get("power_spec"):
            opts = options if options is not None else {
                "unlock_1024": True, "overdrive_11": True, "ui_redesign": True, "anti_replay": True,
            }
            fl_patches, ar_sync_addr = _collect_flash_power_patches(spec, key, opts)
            patches.extend(fl_patches)
        # 5) 3 台 X1T 引闪器扩展（独立 KEY/GR C.Fn + 16 组 + 9.1 + 1/1024..1.1/1 + 抗重放）
        if spec.get("x1t_ext"):
            opts = options if options is not None else {"anti_replay": True, "tx_id": 0}
            xt_patches, ar_sync_addr = _collect_x1t_ext_patches(spec, key, opts)
            patches.extend(xt_patches)
    else:
        # X1R: __do_clear_bss 扩展 1 字节 + 去重代码洞 + EEPROM 加载 hook + 组合键 hook + 可选物理层抗重放
        opts = options if options is not None else {"anti_replay": True}
        use_ar = bool(opts.get("anti_replay", True)) and bool(spec.get("ar_ext"))
        patches.append((
            spec["bss_cpi_addr"],
            bytes.fromhex(spec["bss_cpi_orig_hex"]),
            bytes.fromhex(spec["bss_cpi_new_hex"]),
            f"__do_clear_bss 扩展 1 字节覆盖 KEY_FLAG(0x{spec['flag_addr']:04X})，确保空白 EEPROM 启动默认普通模式",
        ))
        cave_blob, boot_load_addr, btn_combo_addr = build_x1r_cave(spec, use_ar=use_ar)
        patches.append((
            spec["dup_reset"],
            bytes.fromhex(spec["dup_reset_orig_hex"]),
            cave_blob,
            f"复用重复 EEPROM 复位函数 0x{spec['dup_reset']:05X}（{len(cave_blob)} B）："
            f"rjmp 0x{spec['orig_reset']:05X} + EEPROM[6] 加载 @0x{boot_load_addr:05X} + "
            f"CH+GR {'三态(OFF/ON/AR)' if use_ar else '双态(OFF/ON)'}切换 @0x{btn_combo_addr:05X}",
        ))
        for tag, ret_addr in (("ret1", spec["eep_load_ret1"]), ("ret2", spec["eep_load_ret2"])):
            patches.append((
                ret_addr,
                b"\x08\x95",
                _avr_rjmp(ret_addr, boot_load_addr),
                f"EEPROM 加载尾跳转 ({tag}) @ 0x{ret_addr:05X} -> 0x{boot_load_addr:05X}（加载 EEPROM[6] 密钥标志）",
            ))
        patches.append((
            spec["btn_rjmp_addr"],
            bytes.fromhex(spec["btn_rjmp_orig_hex"]),
            _avr_rjmp(spec["btn_rjmp_addr"], btn_combo_addr),
            f"按键分发默认分支 @ 0x{spec['btn_rjmp_addr']:05X} -> 0x{btn_combo_addr:05X}（拦截运行期 CH+GR 组合键）",
        ))
        if use_ar:
            ar = spec["ar_ext"]
            ar_pool = _CavePool(spec, use_dial=False, use_eep=False)
            ci = ar["cc_init_cave"]
            cc_vals_raw = bytes.fromhex(ci["vals_hex"])
            cc_vals_pad = cc_vals_raw + (b"\x00" if len(cc_vals_raw) % 2 else b"")
            def _mk_x1r_cc_init(a: int) -> bytes:
                lp_len = len(_build_cc_init_loop(spec["write_reg_fn"], 0x0100, len(cc_vals_raw), ci["end"], a))
                return _build_cc_init_loop(spec["write_reg_fn"], a + lp_len, len(cc_vals_raw), ci["end"], a) + cc_vals_pad
            ar_pool.alloc_at("cc_init_cave", _mk_x1r_cc_init, "CC2500 47 寄存器初始化循环压缩 (+192B 抗重放洞)")
            ar_sync_addr = _emit_avr_anti_replay(spec, key, opts, ar_pool, patches)
            patches.extend(ar_pool.allocs)
        xe = spec.get("x1r_ext")
        if xe:
            # 版本显示 U91 (9.1)
            patches.append((
                xe["ver_tens"], bytes.fromhex(xe["ver_tens_orig"]), _avr_ldi(24, 9),
                f"X1R 版本显示十位 @ 0x{xe['ver_tens']:05X} -> 9 (9.1)",
            ))
            patches.append((
                xe["ver_ones"], bytes.fromhex(xe["ver_ones_orig"]), _avr_ldi(24, 1),
                f"X1R 版本显示个位 @ 0x{xe['ver_ones']:05X} -> 1 (9.1)",
            ))
            # 16 组 (A..F, 0..9) 显示 + 腾出 34B 代码洞放 ID 模式按 TEST 即时保存生效
            dg_addr = xe["draw_gr_addr"]
            dg_end = xe["draw_gr_end"]
            dg_orig = bytes.fromhex(xe["draw_gr_orig_hex"])
            assert len(dg_orig) == dg_end - dg_addr
            dg_code = bytearray()
            dg_code += _avr_subi(24, 0xF6)               # +10
            dg_code += _avr_andi(24, 0x0F)               # & 0x0F -> 0x0A..0x0F (A..F), 0x00..0x09 (0..9)
            dg_code += _avr_rjmp(dg_addr + len(dg_code), xe["draw14_fn"])
            id_exit_addr = dg_addr + len(dg_code)
            dg_code += _avr_sts(xe["mode_addr"], 1)      # mode = 0 (exit ID mode)
            dg_code += _avr_lds(20, spec["id_addr"])     # val = ID
            dg_code += _avr_ldi(22, 0x05)                # EEPROM[5]
            dg_code += _avr_ldi(24, 0x00)
            dg_code += _avr_call(spec["eep_write_fn"])
            dg_code += _avr_lds(24, spec["id_addr"])
            dg_code += _avr_jmp(spec["sync_fn"])
            assert len(dg_code) <= len(dg_orig), (spec["id"], len(dg_code), len(dg_orig))
            while len(dg_code) < len(dg_orig):
                dg_code += _avr_nop()
            patches.append((
                dg_addr, dg_orig, bytes(dg_code),
                f"X1R 16 组 14 段显示 (A..F,0..9) + TEST 退出 ID 即时保存生效 @ 0x{id_exit_addr:05X}",
            ))
            patches.append((
                xe["eep_gr_cpi"], _avr_cpi(24, 0x05), _avr_cpi(24, 0x10),
                f"X1R EEPROM[4] 组号范围 0..4 -> 0..15 @ 0x{xe['eep_gr_cpi']:05X}",
            ))
            patches.append((
                xe["gr_up_cpi"], _avr_cpi(24, 0x05), _avr_cpi(24, 0x10),
                f"X1R GR 递增循环 0..15 (A..F,0..9) @ 0x{xe['gr_up_cpi']:05X}",
            ))
            patches.append((
                xe["gr_dn_ldi"], _avr_ldi(24, 0x04), _avr_ldi(24, 0x0F),
                f"X1R GR 递减回绕 0->15 ('9') @ 0x{xe['gr_dn_ldi']:05X}",
            ))
            patches.append((
                xe["rf_sbci"], _avr_sbci(19, 0xFF), _avr_andi(18, 0x0F),
                f"X1R 2.4G 0xA9 组号匹配 (gr+10)&0x0F (0x0A..0x0F, 0x00..0x09, ALL 0x50) @ 0x{xe['rf_sbci']:05X}",
            ))
            patches.append((
                xe["test_id_rjmp"], bytes.fromhex(xe["test_id_orig_hex"]),
                _avr_rjmp(xe["test_id_rjmp"], id_exit_addr),
                f"X1R ID 模式按 TEST 即时写 EEPROM[5] 并重设 SYNC @ 0x{xe['test_id_rjmp']:05X}",
            ))

    # 1) rf_set_id 整函数改写（若启用抗重放引擎则跳转至三态 SYNC+白化+8B前导+频偏钩子）
    sync_fn = spec["sync_fn"]
    orig_sync = bytes.fromhex(spec["orig_sync_hex"])
    if ar_sync_addr:
        is_full_ar = (spec.get("ar_ext", {}).get("tier") == "full_speck12")
        new_sync = _avr_jmp(ar_sync_addr) + _avr_nop() * ((len(orig_sync) - 4) // 2)
        sync_desc = (
            f"同步字函数 0x{sync_fn:05X} -> 抗重放三态钩子 0x{ar_sync_addr:05X}："
            f"OFF(0)=50024/(ID+1), ON(1)=KEY^ID, AR(2)=KEY^ID+白化+8B前导"
            + ("+PKTLEN=12+频偏" if is_full_ar else "+频偏(物理层抗重放)")
        )
    else:
        new_sync = build_sync_function(spec, key)
        sync_desc = (
            f"整段改写同步字函数 0x{sync_fn:05X}..0x{spec['sync_end']-1:05X}（{len(new_sync)} B）："
            f"RAM[0x{spec['flag_addr']:04X}]=={spec['key_on_val']} -> SYNC=KEY 0x{key:04X}^(ID&0x7F)；"
            f"否则 50024/(ID+1)；只写 SYNC1/0（无 SCAL/延时）"
        )
    assert len(new_sync) == len(orig_sync)
    patches.insert(0, (sync_fn, orig_sync, new_sync, sync_desc))
    return patches


# ---------------------------------------------------------------------------
# 核心 apply()
# ---------------------------------------------------------------------------
def apply_spec(
    spec: dict,
    device_info: dict,
    data: bytes,
    key: int,
    options: dict | None = None,
) -> tuple[bytes, list[dict]]:
    """解包原厂 `.fri` -> 校验指纹与原厂字节 -> 原位打补丁 -> 无损重打包 `.fri`。"""
    key = common.validate_key(key)
    opts = common.normalize_options(device_info, options)

    if len(data) != spec["fri_size"]:
        raise ValueError(
            "Godox %s %s .fri 文件长度应为 %d 字节，实际 %d 字节（版本不符，拒绝打补丁）"
            % (spec["model"], spec["firmware_version"], spec["fri_size"], len(data))
        )
    if hashlib.sha256(data).hexdigest() != spec["fri_sha256"]:
        raise ValueError(
            "Godox %s %s .fri SHA256 与声明不符（文件或版本不对，拒绝打补丁）"
            % (spec["model"], spec["firmware_version"])
        )

    u = fri.unpack_fri(data)
    if u["model"] != spec["fri_model"]:
        raise ValueError(".fri 头部型号应为 %r，实际 %r" % (spec["fri_model"], u["model"]))
    payload = bytearray(u["payload"])
    if len(payload) != spec["payload_size"]:
        raise ValueError("展开镜像长度应为 %d，实际 %d" % (spec["payload_size"], len(payload)))

    log: list[dict] = []
    for addr, orig_b, new_b, desc in _collect_payload_patches(spec, key, opts):
        got = bytes(payload[addr:addr + len(orig_b)])
        if got != orig_b:
            raise ValueError(
                "补丁点 0x%05X 原始字节与预期不符（固件版本不符，拒绝打补丁）\n"
                "  期望 %s\n  实际 %s"
                % (addr, orig_b.hex(" "), got.hex(" "))
            )
        payload[addr:addr + len(new_b)] = new_b
        log.append({
            "addr": addr,
            "offset": addr,
            "before": orig_b.hex(" "),
            "after": new_b.hex(" "),
            "desc": desc,
        })

    patched_fri = fri.repack_fri(data, bytes(payload))
    assert len(patched_fri) == len(data)
    new_u = fri.unpack_fri(patched_fri)
    log.append({
        "addr": 0x10,
        "offset": 0x10,
        "before": u["md5"],
        "after": new_u["md5"],
        "desc": "G1 .fri 容器 MD5 与受影响 Intel HEX 行校验和同步重算（长度/头部型号/架构标志不变）",
    })
    return patched_fri, log


# ---------------------------------------------------------------------------
# 轻量精确 ATxmega AVR 机器码解释器（纯标准库，verify 离线执行真机码）
# ---------------------------------------------------------------------------
class AvrEmu:
    """面向 ATxmega AVR 固件片段验证的指令级 CPU 解释器。

    完整实现全部算术/逻辑/进位/分支/栈/读写指令，可直接执行固件自身 ROM 内的
    `__udivmodhi4` 与补丁代码，仅在用户指定的 stub 地址拦截硬件外设调用。
    """

    def __init__(self, flash: bytes, stubs: dict[int, Any] | None = None, sram_size: int = 0x4000):
        self.flash = flash
        self.sram = bytearray(sram_size)
        self.regs = [0] * 32
        self.pc = 0
        self.sp = sram_size - 1
        # SREG bits: C=0, Z=1, N=2, V=3, S=4, H=5, T=6, I=7
        self.c = 0
        self.z = 0
        self.n = 0
        self.v = 0
        self.h = 0
        self.t = 0
        self.rampz = 0
        self.eind = 0
        self.io = bytearray(64)
        self.stubs = dict(stubs or {})
        self.call_stack: list[int] = []
        self.insns = 0
        self.stopped = False
        self.stop_reason = ""

    def load_data_section(self, df: int) -> None:
        """将镜像尾部 `.data` 初值段载入 SRAM[0x2000..]（与 GCC __do_copy_data 等价）。"""
        data = self.flash[df:]
        self.sram[0x2000:0x2000 + len(data)] = data

    def _s7(self, x: int) -> int:
        return x - 128 if x >= 64 else x

    def _s12(self, x: int) -> int:
        return x - 4096 if x >= 2048 else x

    def _push8(self, val: int) -> None:
        self.sram[self.sp] = val & 0xFF
        self.sp = (self.sp - 1) & 0xFFFF

    def _pop8(self) -> int:
        self.sp = (self.sp + 1) & 0xFFFF
        return self.sram[self.sp]

    def _get16(self, r: int) -> int:
        return self.regs[r] | (self.regs[r + 1] << 8)

    def _set16(self, r: int, v: int) -> None:
        self.regs[r] = v & 0xFF
        self.regs[r + 1] = (v >> 8) & 0xFF

    def _sreg(self) -> int:
        return (
            self.c | (self.z << 1) | (self.n << 2) | (self.v << 3)
            | (self._s_flag() << 4) | (self.h << 5) | (self.t << 6)
        )

    def _set_sreg(self, val: int) -> None:
        self.c = val & 1
        self.z = (val >> 1) & 1
        self.n = (val >> 2) & 1
        self.v = (val >> 3) & 1
        self.h = (val >> 5) & 1
        self.t = (val >> 6) & 1

    def _set_sub_flags(self, a: int, b: int, r: int, carry_in: int = 0, propagate_z: bool = False) -> None:
        r8 = r & 0xFF
        self.c = 1 if (a < b + carry_in) else 0
        self.z = (self.z and (r8 == 0)) if propagate_z else (1 if r8 == 0 else 0)
        self.n = (r8 >> 7) & 1
        self.v = (((a & ~b & ~r8) | (~a & b & r8)) >> 7) & 1

    def _set_add_flags(self, a: int, b: int, r: int) -> None:
        r8 = r & 0xFF
        self.c = 1 if r > 0xFF else 0
        self.z = 1 if r8 == 0 else 0
        self.n = (r8 >> 7) & 1
        self.v = (((a & b & ~r8) | (~a & ~b & r8)) >> 7) & 1

    def _set_logic_flags(self, r8: int) -> None:
        self.z = 1 if r8 == 0 else 0
        self.n = (r8 >> 7) & 1
        self.v = 0

    def _s_flag(self) -> int:
        return self.n ^ self.v

    @staticmethod
    def _is_32bit_word(w: int) -> bool:
        return (w & 0xFE0E) in (0x940C, 0x940E) or (w & 0xFE0F) in (0x9000, 0x9200)

    def run(self, start_pc: int, max_insns: int = 50000, sentinel: int = 0xFFFFFE) -> bool:
        self.pc = start_pc
        self.call_stack = [sentinel]
        self.stopped = False
        self.stop_reason = ""
        self.insns = 0
        flash = self.flash
        regs = self.regs

        while self.insns < max_insns and not self.stopped:
            if self.pc == sentinel:
                self.stopped = True
                self.stop_reason = "returned"
                return True
            if self.pc in self.stubs:
                ret_action = self.stubs[self.pc](self)
                if ret_action == "stop":
                    self.stopped = True
                    self.stop_reason = "stub_stop"
                    return True
                self.pc = self.call_stack.pop()
                continue
            if self.pc < 0 or self.pc + 2 > len(flash):
                self.stop_reason = "pc_oob:0x%05X" % self.pc
                return False

            w = struct.unpack_from("<H", flash, self.pc)[0]
            self.insns += 1
            next_pc = self.pc + 2

            if w == 0x0000:  # nop
                pass
            elif w in (0x9508, 0x9518):  # ret / reti
                self.pc = self.call_stack.pop()
                continue
            elif w == 0x95C8:  # lpm
                regs[0] = flash[self._get16(30)]
            elif w == 0x95D8:  # elpm
                regs[0] = flash[(self.rampz << 16) | self._get16(30)]
            elif (w & 0xFF00) == 0x0100:  # movw Rd, Rr
                d = ((w >> 4) & 0xF) * 2
                r = (w & 0xF) * 2
                regs[d] = regs[r]
                regs[d + 1] = regs[r + 1]
            elif (w & 0xFF00) == 0x0200:  # muls Rd, Rr
                d = 16 + ((w >> 4) & 0xF)
                r = 16 + (w & 0xF)
                sd = regs[d] - 256 if regs[d] >= 128 else regs[d]
                sr = regs[r] - 256 if regs[r] >= 128 else regs[r]
                prod = (sd * sr) & 0xFFFF
                regs[0], regs[1] = prod & 0xFF, prod >> 8
                self.c = (prod >> 15) & 1
                self.z = 1 if prod == 0 else 0
            elif (w & 0xFC00) == 0x0400:  # cpc Rd, Rr
                d = (w >> 4) & 0x1F
                r = ((w >> 5) & 0x10) | (w & 0xF)
                self._set_sub_flags(regs[d], regs[r], regs[d] - regs[r] - self.c, self.c, propagate_z=True)
            elif (w & 0xFC00) == 0x0800:  # sbc Rd, Rr
                d = (w >> 4) & 0x1F
                r = ((w >> 5) & 0x10) | (w & 0xF)
                res = regs[d] - regs[r] - self.c
                self._set_sub_flags(regs[d], regs[r], res, self.c, propagate_z=True)
                regs[d] = res & 0xFF
            elif (w & 0xFC00) == 0x0C00:  # add Rd, Rr
                d = (w >> 4) & 0x1F
                r = ((w >> 5) & 0x10) | (w & 0xF)
                res = regs[d] + regs[r]
                self._set_add_flags(regs[d], regs[r], res)
                regs[d] = res & 0xFF
            elif (w & 0xFC00) == 0x1000:  # cpse Rd, Rr
                d = (w >> 4) & 0x1F
                r = ((w >> 5) & 0x10) | (w & 0xF)
                if regs[d] == regs[r]:
                    nw = struct.unpack_from("<H", flash, next_pc)[0]
                    next_pc += 4 if self._is_32bit_word(nw) else 2
            elif (w & 0xFC00) == 0x1400:  # cp Rd, Rr
                d = (w >> 4) & 0x1F
                r = ((w >> 5) & 0x10) | (w & 0xF)
                self._set_sub_flags(regs[d], regs[r], regs[d] - regs[r])
            elif (w & 0xFC00) == 0x1800:  # sub Rd, Rr
                d = (w >> 4) & 0x1F
                r = ((w >> 5) & 0x10) | (w & 0xF)
                res = regs[d] - regs[r]
                self._set_sub_flags(regs[d], regs[r], res)
                regs[d] = res & 0xFF
            elif (w & 0xFC00) == 0x1C00:  # adc Rd, Rr
                d = (w >> 4) & 0x1F
                r = ((w >> 5) & 0x10) | (w & 0xF)
                res = regs[d] + regs[r] + self.c
                self._set_add_flags(regs[d], regs[r], res)
                regs[d] = res & 0xFF
            elif (w & 0xFC00) == 0x2000:  # and Rd, Rr
                d = (w >> 4) & 0x1F
                r = ((w >> 5) & 0x10) | (w & 0xF)
                regs[d] &= regs[r]
                self._set_logic_flags(regs[d])
            elif (w & 0xFC00) == 0x2400:  # eor Rd, Rr
                d = (w >> 4) & 0x1F
                r = ((w >> 5) & 0x10) | (w & 0xF)
                regs[d] ^= regs[r]
                self._set_logic_flags(regs[d])
            elif (w & 0xFC00) == 0x2800:  # or Rd, Rr
                d = (w >> 4) & 0x1F
                r = ((w >> 5) & 0x10) | (w & 0xF)
                regs[d] |= regs[r]
                self._set_logic_flags(regs[d])
            elif (w & 0xFC00) == 0x2C00:  # mov Rd, Rr
                d = (w >> 4) & 0x1F
                r = ((w >> 5) & 0x10) | (w & 0xF)
                regs[d] = regs[r]
            elif (w & 0xF000) == 0x3000:  # cpi Rd, K
                d = 16 + ((w >> 4) & 0xF)
                k = ((w >> 4) & 0xF0) | (w & 0xF)
                self._set_sub_flags(regs[d], k, regs[d] - k)
            elif (w & 0xF000) == 0x4000:  # sbci Rd, K
                d = 16 + ((w >> 4) & 0xF)
                k = ((w >> 4) & 0xF0) | (w & 0xF)
                res = regs[d] - k - self.c
                self._set_sub_flags(regs[d], k, res, self.c, propagate_z=True)
                regs[d] = res & 0xFF
            elif (w & 0xF000) == 0x5000:  # subi Rd, K
                d = 16 + ((w >> 4) & 0xF)
                k = ((w >> 4) & 0xF0) | (w & 0xF)
                res = regs[d] - k
                self._set_sub_flags(regs[d], k, res)
                regs[d] = res & 0xFF
            elif (w & 0xF000) == 0x6000:  # ori Rd, K
                d = 16 + ((w >> 4) & 0xF)
                k = ((w >> 4) & 0xF0) | (w & 0xF)
                regs[d] |= k
                self._set_logic_flags(regs[d])
            elif (w & 0xF000) == 0x7000:  # andi Rd, K
                d = 16 + ((w >> 4) & 0xF)
                k = ((w >> 4) & 0xF0) | (w & 0xF)
                regs[d] &= k
                self._set_logic_flags(regs[d])
            elif (w & 0xD000) == 0x8000:  # ldd/std Z+q / Y+q
                q = ((w & 0x2000) >> 8) | ((w & 0x0C00) >> 7) | (w & 7)
                d = (w >> 4) & 0x1F
                ptr = 28 if (w & 8) else 30
                addr = (self._get16(ptr) + q) & 0xFFFF
                if w & 0x0200:
                    self.sram[addr] = regs[d]
                else:
                    regs[d] = self.sram[addr]
            elif (w & 0xFE0F) == 0x9000:  # lds Rd, k16
                d = (w >> 4) & 0x1F
                addr = struct.unpack_from("<H", flash, self.pc + 2)[0]
                regs[d] = self.sram[addr]
                next_pc = self.pc + 4
            elif (w & 0xFE0F) == 0x9200:  # sts k16, Rr
                r = (w >> 4) & 0x1F
                addr = struct.unpack_from("<H", flash, self.pc + 2)[0]
                self.sram[addr] = regs[r]
                next_pc = self.pc + 4
            elif (w & 0xFE0F) == 0x9001:  # ld Rd, Z+
                d = (w >> 4) & 0x1F
                z = self._get16(30)
                regs[d] = self.sram[z]
                self._set16(30, (z + 1) & 0xFFFF)
            elif (w & 0xFE0F) == 0x9002:  # ld Rd, -Z
                d = (w >> 4) & 0x1F
                z = (self._get16(30) - 1) & 0xFFFF
                self._set16(30, z)
                regs[d] = self.sram[z]
            elif (w & 0xFE0F) == 0x9004:  # lpm Rd, Z
                d = (w >> 4) & 0x1F
                regs[d] = flash[self._get16(30)]
            elif (w & 0xFE0F) == 0x9005:  # lpm Rd, Z+
                d = (w >> 4) & 0x1F
                z = self._get16(30)
                regs[d] = flash[z]
                self._set16(30, (z + 1) & 0xFFFF)
            elif (w & 0xFE0F) == 0x9006:  # elpm Rd, Z
                d = (w >> 4) & 0x1F
                regs[d] = flash[(self.rampz << 16) | self._get16(30)]
            elif (w & 0xFE0F) == 0x9007:  # elpm Rd, Z+
                d = (w >> 4) & 0x1F
                z = (self.rampz << 16) | self._get16(30)
                regs[d] = flash[z]
                nz = (z + 1) & 0xFFFFFF
                self.rampz = nz >> 16
                self._set16(30, nz & 0xFFFF)
            elif (w & 0xFE0F) == 0x9009:  # ld Rd, Y+
                d = (w >> 4) & 0x1F
                y = self._get16(28)
                regs[d] = self.sram[y]
                self._set16(28, (y + 1) & 0xFFFF)
            elif (w & 0xFE0F) == 0x900A:  # ld Rd, -Y
                d = (w >> 4) & 0x1F
                y = (self._get16(28) - 1) & 0xFFFF
                self._set16(28, y)
                regs[d] = self.sram[y]
            elif (w & 0xFE0F) == 0x900C:  # ld Rd, X
                d = (w >> 4) & 0x1F
                regs[d] = self.sram[self._get16(26)]
            elif (w & 0xFE0F) == 0x900D:  # ld Rd, X+
                d = (w >> 4) & 0x1F
                x = self._get16(26)
                regs[d] = self.sram[x]
                self._set16(26, (x + 1) & 0xFFFF)
            elif (w & 0xFE0F) == 0x900E:  # ld Rd, -X
                d = (w >> 4) & 0x1F
                x = (self._get16(26) - 1) & 0xFFFF
                self._set16(26, x)
                regs[d] = self.sram[x]
            elif (w & 0xFE0F) == 0x900F:  # pop Rd
                d = (w >> 4) & 0x1F
                regs[d] = self._pop8()
            elif (w & 0xFE0F) == 0x9201:  # st Z+, Rr
                r = (w >> 4) & 0x1F
                z = self._get16(30)
                self.sram[z] = regs[r]
                self._set16(30, (z + 1) & 0xFFFF)
            elif (w & 0xFE0F) == 0x9202:  # st -Z, Rr
                r = (w >> 4) & 0x1F
                z = (self._get16(30) - 1) & 0xFFFF
                self._set16(30, z)
                self.sram[z] = regs[r]
            elif (w & 0xFE0F) == 0x9209:  # st Y+, Rr
                r = (w >> 4) & 0x1F
                y = self._get16(28)
                self.sram[y] = regs[r]
                self._set16(28, (y + 1) & 0xFFFF)
            elif (w & 0xFE0F) == 0x920A:  # st -Y, Rr
                r = (w >> 4) & 0x1F
                y = (self._get16(28) - 1) & 0xFFFF
                self._set16(28, y)
                self.sram[y] = regs[r]
            elif (w & 0xFE0F) == 0x920C:  # st X, Rr
                r = (w >> 4) & 0x1F
                self.sram[self._get16(26)] = regs[r]
            elif (w & 0xFE0F) == 0x920D:  # st X+, Rr
                r = (w >> 4) & 0x1F
                x = self._get16(26)
                self.sram[x] = regs[r]
                self._set16(26, (x + 1) & 0xFFFF)
            elif (w & 0xFE0F) == 0x920E:  # st -X, Rr
                r = (w >> 4) & 0x1F
                x = (self._get16(26) - 1) & 0xFFFF
                self._set16(26, x)
                self.sram[x] = regs[r]
            elif (w & 0xFE0F) == 0x920F:  # push Rr
                r = (w >> 4) & 0x1F
                self._push8(regs[r])
            elif w == 0x9409:  # ijmp
                next_pc = self._get16(30) * 2
            elif w == 0x9509:  # icall
                self.call_stack.append(self.pc + 2)
                next_pc = self._get16(30) * 2
            elif w == 0x9419:  # eijmp
                next_pc = ((self.eind << 16) | self._get16(30)) * 2
            elif w == 0x9519:  # eicall
                self.call_stack.append(self.pc + 2)
                next_pc = ((self.eind << 16) | self._get16(30)) * 2
            elif (w & 0xFE0E) == 0x940C:  # jmp k22
                w2 = struct.unpack_from("<H", flash, self.pc + 2)[0]
                k = (((w >> 4) & 0x1F) << 17) | ((w & 1) << 16) | w2
                next_pc = k * 2
            elif (w & 0xFE0E) == 0x940E:  # call k22
                w2 = struct.unpack_from("<H", flash, self.pc + 2)[0]
                k = (((w >> 4) & 0x1F) << 17) | ((w & 1) << 16) | w2
                self.call_stack.append(self.pc + 4)
                next_pc = k * 2
            elif (w & 0xFF0F) == 0x9408:  # bset / bclr
                b = (w >> 4) & 7
                val = 0 if (w & 0x80) else 1
                if b == 0: self.c = val
                elif b == 1: self.z = val
                elif b == 2: self.n = val
                elif b == 3: self.v = val
                elif b == 5: self.h = val
                elif b == 6: self.t = val
            elif (w & 0xFE0F) == 0x9400:  # com Rd
                d = (w >> 4) & 0x1F
                regs[d] = (~regs[d]) & 0xFF
                self.c = 1
                self._set_logic_flags(regs[d])
            elif (w & 0xFE0F) == 0x9401:  # neg Rd
                d = (w >> 4) & 0x1F
                a = regs[d]
                res = (0 - a) & 0xFF
                self.c = 1 if res != 0 else 0
                self.z = 1 if res == 0 else 0
                self.n = (res >> 7) & 1
                self.v = 1 if res == 0x80 else 0
                regs[d] = res
            elif (w & 0xFE0F) == 0x9402:  # swap Rd
                d = (w >> 4) & 0x1F
                regs[d] = ((regs[d] & 0xF) << 4) | (regs[d] >> 4)
            elif (w & 0xFE0F) == 0x9403:  # inc Rd (C unchanged!)
                d = (w >> 4) & 0x1F
                res = (regs[d] + 1) & 0xFF
                self.v = 1 if res == 0x80 else 0
                self.n = (res >> 7) & 1
                self.z = 1 if res == 0 else 0
                regs[d] = res
            elif (w & 0xFE0F) == 0x9405:  # asr Rd
                d = (w >> 4) & 0x1F
                a = regs[d]
                self.c = a & 1
                res = ((a >> 1) | (a & 0x80)) & 0xFF
                self.z = 1 if res == 0 else 0
                self.n = (res >> 7) & 1
                self.v = self.n ^ self.c
                regs[d] = res
            elif (w & 0xFE0F) == 0x9406:  # lsr Rd
                d = (w >> 4) & 0x1F
                a = regs[d]
                self.c = a & 1
                res = (a >> 1) & 0xFF
                self.z = 1 if res == 0 else 0
                self.n = 0
                self.v = self.n ^ self.c
                regs[d] = res
            elif (w & 0xFE0F) == 0x9407:  # ror Rd
                d = (w >> 4) & 0x1F
                a = regs[d]
                oc = self.c
                self.c = a & 1
                res = ((a >> 1) | (oc << 7)) & 0xFF
                self.z = 1 if res == 0 else 0
                self.n = (res >> 7) & 1
                self.v = self.n ^ self.c
                regs[d] = res
            elif (w & 0xFE0F) == 0x940A:  # dec Rd (C unchanged!)
                d = (w >> 4) & 0x1F
                res = (regs[d] - 1) & 0xFF
                self.v = 1 if regs[d] == 0x80 else 0
                self.n = (res >> 7) & 1
                self.z = 1 if res == 0 else 0
                regs[d] = res
            elif (w & 0xFF00) == 0x9600:  # adiw Rd, K
                d = 24 + ((w >> 4) & 3) * 2
                k = ((w >> 2) & 0x30) | (w & 0xF)
                a = self._get16(d)
                r = a + k
                r16 = r & 0xFFFF
                self.c = 1 if r > 0xFFFF else 0
                self.z = 1 if r16 == 0 else 0
                self.n = (r16 >> 15) & 1
                self.v = 1 if ((~a & r16) >> 15) & 1 else 0
                self._set16(d, r16)
            elif (w & 0xFF00) == 0x9700:  # sbiw Rd, K
                d = 24 + ((w >> 4) & 3) * 2
                k = ((w >> 2) & 0x30) | (w & 0xF)
                a = self._get16(d)
                r = a - k
                r16 = r & 0xFFFF
                self.c = 1 if r < 0 else 0
                self.z = 1 if r16 == 0 else 0
                self.n = (r16 >> 15) & 1
                self.v = 1 if ((a & ~r16) >> 15) & 1 else 0
                self._set16(d, r16)
            elif (w & 0xFF00) in (0x9800, 0x9A00):  # cbi / sbi
                a_io = (w >> 3) & 0x1F
                b = w & 7
                if (w & 0xFF00) == 0x9A00:
                    self.io[a_io] |= (1 << b)
                else:
                    self.io[a_io] &= ~(1 << b)
            elif (w & 0xFF00) in (0x9900, 0x9B00):  # sbic / sbis
                a_io = (w >> 3) & 0x1F
                b = w & 7
                bit = (self.io[a_io] >> b) & 1
                want = 1 if (w & 0xFF00) == 0x9B00 else 0
                if bit == want:
                    nw = struct.unpack_from("<H", flash, next_pc)[0]
                    next_pc += 4 if self._is_32bit_word(nw) else 2
            elif (w & 0xFC00) == 0x9C00:  # mul Rd, Rr
                d = (w >> 4) & 0x1F
                r = ((w >> 5) & 0x10) | (w & 0xF)
                prod = regs[d] * regs[r]
                regs[0], regs[1] = prod & 0xFF, prod >> 8
                self.c = (prod >> 15) & 1
                self.z = 1 if prod == 0 else 0
            elif (w & 0xF000) == 0xB000:  # in / out
                a_io = ((w >> 5) & 0x30) | (w & 0xF)
                r = (w >> 4) & 0x1F
                if w & 0x0800:  # out
                    if a_io == 0x3F: self._set_sreg(regs[r])
                    elif a_io == 0x3B: self.rampz = regs[r]
                    elif a_io == 0x3C: self.eind = regs[r]
                    elif a_io == 0x3D: self.sp = (self.sp & 0xFF00) | regs[r]
                    elif a_io == 0x3E: self.sp = (self.sp & 0x00FF) | (regs[r] << 8)
                    else: self.io[a_io] = regs[r]
                else:  # in
                    if a_io == 0x3F: regs[r] = self._sreg()
                    elif a_io == 0x3B: regs[r] = self.rampz
                    elif a_io == 0x3C: regs[r] = self.eind
                    elif a_io == 0x3D: regs[r] = self.sp & 0xFF
                    elif a_io == 0x3E: regs[r] = self.sp >> 8
                    else: regs[r] = self.io[a_io]
            elif (w & 0xF000) == 0xC000:  # rjmp k12
                next_pc = self.pc + 2 + self._s12(w & 0xFFF) * 2
            elif (w & 0xF000) == 0xD000:  # rcall k12
                self.call_stack.append(self.pc + 2)
                next_pc = self.pc + 2 + self._s12(w & 0xFFF) * 2
            elif (w & 0xF000) == 0xE000:  # ldi Rd, K
                d = 16 + ((w >> 4) & 0xF)
                k = ((w >> 4) & 0xF0) | (w & 0xF)
                regs[d] = k
            elif (w & 0xF800) == 0xF000:  # BRBS / BRBC
                s = w & 7
                k = self._s7((w >> 3) & 0x7F)
                bit = (self.c, self.z, self.n, self.v, self._s_flag(), self.h, self.t, 0)[s]
                cond = (bit == 0) if (w & 0x0400) else (bit == 1)
                if cond:
                    next_pc = self.pc + 2 + k * 2
            elif (w & 0xFE08) == 0xF800:  # bld Rd, b
                r, b = (w >> 4) & 0x1F, w & 7
                if self.t:
                    regs[r] |= (1 << b)
                else:
                    regs[r] &= ~(1 << b)
            elif (w & 0xFE08) == 0xFA00:  # bst Rr, b
                r, b = (w >> 4) & 0x1F, w & 7
                self.t = (regs[r] >> b) & 1
            elif (w & 0xFE08) in (0xFC00, 0xFE00):  # sbrc / sbrs
                r, b = (w >> 4) & 0x1F, w & 7
                bit = (regs[r] >> b) & 1
                want = 1 if (w & 0xFE08) == 0xFE00 else 0
                if bit == want:
                    nw = struct.unpack_from("<H", flash, next_pc)[0]
                    next_pc += 4 if self._is_32bit_word(nw) else 2
            else:
                self.stop_reason = "unimpl_opcode:0x%04X@0x%05X" % (w, self.pc)
                return False

            self.pc = next_pc

        if not self.stopped:
            self.stop_reason = "max_insns_exceeded"
            return False
        return True


# ---------------------------------------------------------------------------
# 离线验证（静态 + 差异审计 + AvrEmu 真机码执行）
# ---------------------------------------------------------------------------
def _unpatch_payload(
    spec: dict,
    patched_payload: bytes,
    key: int,
    options: dict | None = None,
) -> bytes:
    """将补丁区逐字节还原为原厂字节（用于原厂自证与差异集合校验）。"""
    buf = bytearray(patched_payload)
    for addr, orig_b, _new_b, _desc in _collect_payload_patches(spec, key, options):
        buf[addr:addr + len(orig_b)] = orig_b
    return bytes(buf)


def _expected_diff_offsets(spec: dict, key: int, options: dict | None = None) -> set[int]:
    diffs: set[int] = set()
    for addr, orig_b, new_b, _desc in _collect_payload_patches(spec, key, options):
        for i in range(len(orig_b)):
            if orig_b[i] != new_b[i]:
                diffs.add(addr + i)
    return diffs


def _emu_run_sync(spec: dict, payload: bytes, ident: int, flag: int) -> dict:
    calls: list[tuple] = []

    def stub_wreg(emu: AvrEmu):
        calls.append(("wreg", emu.regs[24], emu.regs[22]))

    def stub_wcmd(emu: AvrEmu):
        calls.append(("cmd", emu.regs[24], None))

    def stub_delay(emu: AvrEmu):
        us = emu.regs[24] | (emu.regs[25] << 8)
        calls.append(("delay", us, None))

    emu = AvrEmu(payload, stubs={
        spec["write_reg_fn"]: stub_wreg,
        spec["write_cmd_fn"]: stub_wcmd,
        spec["delay_fn"]: stub_delay,
    })
    emu.sram[spec["flag_addr"]] = flag & 0xFF
    emu.regs[1] = 0
    emu.regs[24] = ident & 0xFF
    emu.regs[28] = 0x5A  # 验证 callee-saved r28 完好恢复
    ok = emu.run(spec["sync_fn"])
    return {
        "ok": ok and emu.regs[28] == 0x5A and emu.regs[1] == 0,
        "calls": calls,
        "r28": emu.regs[28],
        "reason": emu.stop_reason,
        "insns": emu.insns,
    }


def _fmt_calls(calls: list[tuple]) -> str:
    parts = []
    for kind, a, b in calls:
        if kind == "wreg":
            parts.append("WriteReg(%d,0x%02X)" % (a, b))
        elif kind == "cmd":
            parts.append("WriteCmd(0x%02X)" % a)
        else:
            parts.append("delay(%d)" % a)
    return " -> ".join(parts)


def _verify_x1t_ext(
    spec: dict,
    payload: bytes,
    orig_payload: bytes,
    key: int,
    opts: dict,
    results: list[tuple[bool, str]],
) -> None:
    """用 AvrEmu 真机码验证 X1T 独立 C.Fn KEY(OFF/ON/AR)/GR、16 组、9.1、EEPROM 及压缩代码洞 100% 等价。"""
    xe = spec["x1t_ext"]
    ar = spec.get("ar_ext")
    use_ar = bool(opts.get("anti_replay", True)) and bool(ar)
    kind = xe["kind"]
    n_orig = xe["cfn_count_orig"]
    key_idx = n_orig
    gr_idx = n_orig + 1
    key_ram = xe["key_ram"]
    gr_ram = xe["gr_ram"]
    cfn_sel = xe["cfn_sel_ram"]
    lcd_buf = xe["lcd_buf"]
    df = xe["df"]

    # 1) __do_clear_bss 清零 KEY_RAM, GR_RAM 与抗重放状态区
    bss_ext = ar["bss_total_ext"] if (use_ar and ar and ar.get("bss_total_ext")) else 2
    eb = AvrEmu(payload)
    for a in range(key_ram, key_ram + bss_ext):
        eb.sram[a] = 0xA5
    eb.regs[1] = 0
    eb.regs[18] = (key_ram >> 8) & 0xFF
    eb.regs[26] = key_ram & 0xFF
    eb.regs[27] = (key_ram >> 8) & 0xFF
    eb.stubs[xe["bss_cpi_addr"] + 6] = lambda e: "stop"
    ok_b = eb.run(xe["bss_cpi_addr"] - 2, max_insns=bss_ext * 6 + 20)
    ok_bss = ok_b and all(eb.sram[a] == 0 for a in range(key_ram, key_ram + bss_ext))
    results.append((
        ok_bss,
        "X1T __do_clear_bss +%dB 清零 KEY(0x%04X), GR(0x%04X)%s"
        % (bss_ext, key_ram, gr_ram, " 与 49B 抗重放区" if use_ar else ""),
    ))

    # 2) 压缩代码洞与原厂 100% 等价验证（遍历全部行号/滚动/V1-V2/组数组合）
    def _run_cave(fw: bytes, entry: int, exit_addrs: list[int], call_fns: list[int],
                  r24_val: int, sram_init: dict[int, int]) -> tuple[str, list[tuple[int, int, int]]]:
        log: list[tuple[int, int, int]] = []
        end_tag = ["none"]
        stubs = {}
        for fn in call_fns:
            stubs[fn] = (lambda f: lambda e: log.append((f, e.regs[24], e.regs[22])))(fn)
        for ex in exit_addrs:
            stubs[ex] = (lambda a: lambda e: (end_tag.__setitem__(0, hex(a)), "stop")[1])(ex)
        emu = AvrEmu(fw, stubs=stubs)
        for k, v in sram_init.items():
            emu.sram[k] = v
        emu.regs[24] = r24_val
        emu.run(entry, max_insns=200)
        return end_tag[0], log

    ok_eq = True
    if kind == "x1tc":
        fns = [xe["v1_r1_fn"], xe["v1_r23_fn"], xe["v2_r1_fn"], xe["v2_r23_fn"]]
        for v2 in (0, 1):
            for sc in range(4):
                for row in range(5):
                    init = {xe["v2_flag_ram"]: v2, xe["scroll_ram"]: sc}
                    r_o = _run_cave(orig_payload, xe["cave1_addr"], [xe["cave1_exit"]], fns, row, init)
                    r_p = _run_cave(payload, xe["cave1_addr"], [xe["cave1_exit"]], fns, row, init)
                    if r_o != r_p:
                        ok_eq = False
        for sc in range(4):
            for row in range(5):
                init = {xe["scroll_ram"]: sc}
                r_o = _run_cave(orig_payload, xe["cave2_addr"], [xe["cave2_exit"]], fns, row, init)
                r_p = _run_cave(payload, xe["cave2_addr"], [xe["cave2_exit"]], fns, row, init)
                if r_o != r_p:
                    ok_eq = False
    elif kind == "x1tn":
        fns = [xe["v1_r1_fn"], xe["v1_r23_fn"], xe["v2_r1_fn"], xe["v2_r23_fn"]]
        exits = [xe["cave1_exit"], xe["cave1_oob"]]
        for v2 in (0, 1):
            for sc in range(7):
                for row in range(5):
                    init = {xe["v2_flag_ram"]: v2, xe["scroll_ram"]: sc, xe["scroll_ram"] + 1: 0}
                    r_o = _run_cave(orig_payload, xe["cave1_addr"], exits, fns, row, init)
                    r_p = _run_cave(payload, xe["cave1_addr"], exits, fns, row, init)
                    if r_o != r_p:
                        ok_eq = False
    else:  # x1ts
        fns = [xe["v2_r1_fn"], xe["v2_r23_fn"]]
        exits = [xe["cave1_exit"], xe["v2_r1_fn"], xe["v2_r23_fn"]]
        for gc in (3, 5):
            for sc in range(7):
                for row in range(5):
                    init = {xe["gr_cnt_ram"]: gc, xe["scroll_ram"]: sc, xe["scroll_ram"] + 1: 0}
                    # x1ts 尾跳 rjmp v2_r1_fn / v2_r23_fn，在函数入口停下比较 (exit, r24, r22)
                    def _run_s(fw: bytes):
                        res = []
                        st = {
                            xe["cave1_exit"]: lambda e: (res.append(("exit", 0, 0)), "stop")[1],
                            xe["v2_r1_fn"]: lambda e: (res.append(("r1", e.regs[24], e.regs[22])), "stop")[1],
                            xe["v2_r23_fn"]: lambda e: (res.append(("r23", e.regs[24], e.regs[22])), "stop")[1],
                        }
                        em = AvrEmu(fw, stubs=st)
                        for k, v in init.items():
                            em.sram[k] = v
                        em.regs[24] = row
                        em.run(xe["cave1_addr"], max_insns=200)
                        return res
                    if _run_s(orig_payload) != _run_s(payload):
                        ok_eq = False
    results.append((ok_eq, "X1T 压缩代码洞与原厂行组标逻辑全穷举 100% 等价"))

    # 3) 版本显示 9.1（V2 完整 7 段 + V1 完整 7 段）
    ver_v2_calls: list[tuple[int, int]] = []
    ev2 = AvrEmu(payload, stubs={
        xe["draw7_v2_fn"]: lambda e: ver_v2_calls.append((e.regs[22], e.regs[24])),
        xe["ver_v2_addr"] + len(bytes.fromhex(xe["ver_v2_orig"])): lambda e: "stop",
    })
    ev2.run(xe["ver_v2_addr"], max_insns=100)
    ok_ver = ver_v2_calls == [(0x14, 0x14), (0x16, 0x12), (0x0E, 9), (0x10, 1)]
    if "ver_v1_addr" in xe:
        ver_v1_calls: list[tuple[str, int, int]] = []
        ev1 = AvrEmu(payload, stubs={
            xe["draw7_v1_fn"]: lambda e: ver_v1_calls.append(("7", e.regs[22], e.regs[24])),
            xe["set_seg_fn"]: lambda e: ver_v1_calls.append(("s", e.regs[22], e.regs[24])),
            xe["ver_v1_addr"] + 32: lambda e: "stop",
        })
        ev1.run(xe["ver_v1_addr"], max_insns=100)
        ok_ver = ok_ver and ver_v1_calls == [("7", 0x17, 0x14), ("s", 0x16, 0), ("7", 0x14, 9), ("7", 0x12, 1)]
    # 实跑 V2 版本段缓冲（加载 .data 段，非零断言）
    ev2b = AvrEmu(payload, stubs={
        xe["ver_v2_addr"] + len(bytes.fromhex(xe["ver_v2_orig"])): lambda e: "stop",
    })
    ev2b.load_data_section(df)
    ev2b.run(xe["ver_v2_addr"], max_insns=2000)
    ok_ver = ok_ver and any(ev2b.sram[lcd_buf:lcd_buf + 20])
    results.append((ok_ver, "X1T 版本显示 9.1 (V1/V2 完整 7 段数码管真实段缓冲渲染)"))

    # 4) C.Fn KEY (OFF/ON[/AR] 即时 SYNC) 与 GR (UP/DN 0..15 循环) + ID 门保留
    sync_hits: list[tuple[int, int]] = []
    ek = AvrEmu(payload, stubs={
        spec["sync_fn"]: lambda e: sync_hits.append((e.sram[key_ram], e.regs[24])),
        xe["cfn_val_up_exit"]: lambda e: "stop",
        xe["cfn_val_dn_exit"]: lambda e: "stop",
    })
    ek.sram[cfn_sel] = key_idx
    ek.sram[spec["id_addr"]] = 37
    ek.sram[key_ram] = 0
    if use_ar:
        seq_u = []
        for _ in range(3):
            ek.run(xe["cfn_val_up"], max_insns=200)
            seq_u.append(ek.sram[key_ram])
        ok_key = (seq_u == [1, 2, 0] and sync_hits == [(1, 37), (2, 37), (0, 37)])
        sync_hits.clear()
        seq_d = []
        for _ in range(3):
            ek.run(xe["cfn_val_dn"], max_insns=200)
            seq_d.append(ek.sram[key_ram])
        ok_key = ok_key and (seq_d == [2, 1, 0] and sync_hits == [(2, 37), (1, 37), (0, 37)])
    else:
        ek.run(xe["cfn_val_up"], max_insns=200)
        ok_key = (ek.sram[key_ram] == 1 and sync_hits == [(1, 37)])
        sync_hits.clear()
        ek.run(xe["cfn_val_dn"], max_insns=200)
        ok_key = ok_key and (ek.sram[key_ram] == 0 and sync_hits == [(0, 37)])
    # GR 16 组循环 UP (0->1..15->0) 与 DN (0->15..0)
    ok_gr_cyc = True
    cur = 0
    for step in range(16):
        eg = AvrEmu(payload, stubs={xe["cfn_val_up_exit"]: lambda e: "stop"})
        eg.sram[cfn_sel] = gr_idx
        eg.sram[gr_ram] = cur
        eg.run(xe["cfn_val_up"], max_insns=100)
        cur = eg.sram[gr_ram]
        if cur != (step + 1) % 16:
            ok_gr_cyc = False
            break
    for step in range(16):
        eg = AvrEmu(payload, stubs={xe["cfn_val_dn_exit"]: lambda e: "stop"})
        eg.sram[cfn_sel] = gr_idx
        eg.sram[gr_ram] = cur
        eg.run(xe["cfn_val_dn"], max_insns=100)
        cur = eg.sram[gr_ram]
        if cur != (15 - step) % 16:
            ok_gr_cyc = False
            break
    # 原厂无线 ID 门仍有效
    id_hit: list[int] = []
    eid = AvrEmu(payload, stubs={
        spec["sync_fn"]: lambda e: (id_hit.append(e.regs[24]), "stop")[1],
        xe["id_gate_ret"]: lambda e: "stop",
    })
    eid.sram[spec["id_addr"]] = 37
    eid.regs[18 if xe["val_uses_r18"] else 24] = spec["id_idx"]
    eid.run(xe["id_gate_start"], max_insns=30)
    ok_id_gate = id_hit == [37]
    results.append((
        ok_key and ok_gr_cyc and ok_id_gate,
        "X1T 独立 C.Fn-%02d(KEY %s) 即时生效 + C.Fn-%02d(GR 0..15循环) + 无线ID(00..99)门完整保留"
        % (key_idx, "--/On/Ar" if use_ar else "--/On", gr_idx),
    ))

    # 5) C.Fn LCD 真实段缓冲渲染：KEY (-- vs On [vs Ar] 互异非零) 与 GR (-A..-F, -0..-9 全部 16 个互异非零段码)
    def _render_cfn_v2(item_idx: int, k_val: int, g_val: int) -> bytes:
        er = AvrEmu(payload, stubs={xe["cfn_disp_v2_done"]: lambda e: "stop"})
        er.load_data_section(df)
        er.sram[key_ram] = k_val
        er.sram[gr_ram] = g_val
        er.regs[30] = item_idx
        er.run(xe["cfn_disp_v2"], max_insns=2000)
        return bytes(er.sram[lcd_buf:lcd_buf + 20])

    pat_off = _render_cfn_v2(key_idx, 0, 0)
    pat_on = _render_cfn_v2(key_idx, 1, 0)
    ok_disp = any(pat_off) and any(pat_on) and pat_off != pat_on
    if use_ar:
        pat_ar = _render_cfn_v2(key_idx, 2, 0)
        ok_disp = ok_disp and any(pat_ar) and pat_ar != pat_off and pat_ar != pat_on
        if "cfn_disp_v1" in xe:
            ev1a = AvrEmu(payload, stubs={xe["cfn_disp_v1_draw"]: lambda e: "stop"})
            ev1a.sram[key_ram] = 2; ev1a.regs[30] = key_idx
            ev1a.run(xe["cfn_disp_v1"], max_insns=100)
            ok_disp = ok_disp and (ev1a.regs[28] == 0x0A and ev1a.regs[29] == 0x1F)
    gr_pats = [_render_cfn_v2(gr_idx, 0, g) for g in range(16)]
    ok_disp = ok_disp and all(any(p) for p in gr_pats) and len(set(gr_pats)) == 16
    results.append((
        ok_disp,
        "X1T C.Fn LCD 真机段缓冲渲染: KEY(%s 互异) + GR(A..F,0..9 全部 16 个互异非零段码)"
        % ("--/On/Ar" if use_ar else "--/On"),
    ))

    # 6) EEPROM Page 1[0]/[1] 开机加载 / 保存 / 恢复出厂全闭环
    ee_store = {(1, 0): 0xFF, (1, 1): 0xFF}
    def _ee_rd(e: AvrEmu):
        e.regs[24] = ee_store.get((e.regs[24], e.regs[22]), 0xFF)
    def _ee_wr(e: AvrEmu):
        ee_store[(e.regs[24], e.regs[22])] = e.regs[20]
    save_k = 2 if use_ar else 1
    # 空白 EEPROM(0xFF) -> 加载清零为 0, 0
    el1 = AvrEmu(payload, stubs={xe["ee_rd_fn"]: _ee_rd, xe["ee_load_end"] + 4: lambda e: "stop"})
    el1.sram[key_ram] = 1; el1.sram[gr_ram] = 9
    el1._push8(0x11); el1._push8(0x22)
    el1.run(xe["ee_load_end"], max_insns=200)
    ok_ee = (el1.sram[key_ram] == 0 and el1.sram[gr_ram] == 0 and el1.regs[29] == 0x22 and el1.regs[28] == 0x11)
    # 保存 KEY=save_k, GR=11 ('5') -> 写入 EEPROM(1,0)=save_k, (1,1)=11
    es1 = AvrEmu(payload, stubs={xe["ee_rd_fn"]: _ee_rd, xe["ee_wr_fn"]: _ee_wr, xe["ee_save_end"] + 4: lambda e: "stop"})
    es1.sram[key_ram] = save_k; es1.sram[gr_ram] = 11
    es1._push8(0x33); es1._push8(0x44)
    es1.run(xe["ee_save_end"], max_insns=300)
    ok_ee = ok_ee and (ee_store[(1, 0)] == save_k and ee_store[(1, 1)] == 11 and es1.regs[29] == 0x44 and es1.regs[28] == 0x33)
    # 再次开机加载 -> 恢复 KEY=save_k, GR=11
    el2 = AvrEmu(payload, stubs={xe["ee_rd_fn"]: _ee_rd, xe["ee_load_end"] + 4: lambda e: "stop"})
    el2._push8(0x55); el2._push8(0x66)
    el2.run(xe["ee_load_end"], max_insns=200)
    ok_ee = ok_ee and (el2.sram[key_ram] == save_k and el2.sram[gr_ram] == 11)
    # 恢复出厂 -> RAM 与 EEPROM 均归零
    er1 = AvrEmu(payload, stubs={xe["ee_rd_fn"]: _ee_rd, xe["ee_wr_fn"]: _ee_wr, xe["ee_reset_end"] + 4: lambda e: "stop"})
    er1.sram[key_ram] = save_k; er1.sram[gr_ram] = 11
    er1._push8(0x77); er1._push8(0x88)
    er1.run(xe["ee_reset_end"], max_insns=300)
    ok_ee = ok_ee and (er1.sram[key_ram] == 0 and er1.sram[gr_ram] == 0 and ee_store[(1, 0)] == 0 and ee_store[(1, 1)] == 0)
    results.append((ok_ee, "X1T EEPROM Page1[0]/[1] 空白保护/保存/断电恢复/出厂复位全闭环"))

    # 7) 2.4G send_a9 16 组线协议（0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50）
    ok_a9 = True
    for gr_off in range(16):
        for local_gr in (0, 1, 2, 3, 4, 0x50):
            ea = AvrEmu(payload, stubs={xe["send_a9_tx"]: lambda e: "stop"})
            ea.sram[gr_ram] = gr_off
            ea.regs[24] = local_gr
            ea.regs[22] = 0xBC
            ea.regs[20] = 0x00
            ea.run(xe["send_a9_fn"], max_insns=80)
            want_wire = 0x50 if local_gr == 0x50 else ((local_gr + gr_off + 10) & 0x0F)
            if ea.sram[xe["send_a9_buf"]] != want_wire:
                ok_a9 = False
                break
        if not ok_a9:
            break
    results.append((
        ok_a9,
        "X1T 2.4G send_a9 16 组线协议全穷举 (A..F=0x0A..0x0F, 0..9=0x00..0x09, ALL=0x50)",
    ))

    # 8) X1T 功率全解锁真机码验证：1/1024(0x64)..1/512(0x5A)..1/1(0x00)..1.1/1(0xFE)
    pe = xe.get("pwr_ext")
    if pe:
        is_8ev = pe["is_8ev"]
        pwr_vals = [((i * 8) // 3) if is_8ev else (i * 2) for i in range(31)]
        p512, p1024 = pwr_vals[27], pwr_vals[30]
        cur_pwr, cur_disp = pe["cur_pwr"], pe["cur_disp"]

        # 8a) enc_pwr 31 档全量 + 0xFE(1.1/1) + 0xFF(OFF) + 非法值(0x46)
        ok_enc = True
        for i in range(31):
            ee = AvrEmu(payload)
            ee.regs[24] = pwr_vals[i]
            if not ee.run(pe["enc_pwr"]["start"], max_insns=100) or ee.regs[24] != ((i * 10 + 1) // 3):
                ok_enc = False
                break
        for v_in, v_out in ((0xFE, 0xFE), (0xFF, 0xFF), (0x51, 0x46)):
            ee = AvrEmu(payload)
            ee.regs[24] = v_in
            if not ee.run(pe["enc_pwr"]["start"], max_insns=100) or ee.regs[24] != v_out:
                ok_enc = False
        results.append((ok_enc, "X1T enc_pwr 2.4G 0xA9 功率编码 (1/1=0x00..1/512=0x5A..1/1024=0x64, 1.1/1=0xFE, OFF=0xFF)"))

        # 8b) 单组 4 处拨盘 UP/DN 严格不跳过 1/1：1/2+0.7 -> 1/1 -> 1.1/1 -> 1/1 -> ... -> 1/512 -> 1/1024
        ok_dial = True
        for du in pe["dial_ups"]:
            seq = []
            cur = 0x02
            for _ in range(3):  # 0x02 -> 0x00 (1/1) -> 0xFE (1.1/1) -> 0xFE
                ed = AvrEmu(payload, stubs={du["exit"]: lambda e: "stop"})
                ed.regs[30] = cur
                ed.run(du["addr"], max_insns=200)
                cur = ed.sram[cur_pwr]
                seq.append(cur)
            if seq != [0x00, 0xFE, 0xFE]:
                ok_dial = False
        for dd in pe["dial_dns"]:
            seq = []
            cur = 0xFE
            for _ in range(3):  # 0xFE -> 0x00 (1/1!) -> 0x02 -> step2
                ed = AvrEmu(payload, stubs={dd["exit"]: lambda e: "stop"})
                ed.regs[30] = cur
                ed.run(dd["addr"], max_insns=200)
                cur = ed.sram[cur_pwr]
                seq.append(cur)
            if seq != [0x00, 0x02, pwr_vals[2]]:
                ok_dial = False
            # 从 1/256 (step 24) 连续 DN 7 步必到 1/512 再到 1/1024 并钳位
            cur = pwr_vals[24]
            for st in range(1, 8):
                ed = AvrEmu(payload, stubs={dd["exit"]: lambda e: "stop"})
                ed.regs[30] = cur
                ed.run(dd["addr"], max_insns=200)
                cur = ed.sram[cur_pwr]
                want = pwr_vals[min(24 + st, 30)]
                if cur != want:
                    ok_dial = False
        # ALL-组 UP / DN 闭环
        ea = AvrEmu(payload)
        ea.sram[0x2300] = 0x02; ea.sram[0x2310] = pwr_vals[3]
        for fn_a, want_p in ((pe["all_up"]["start"], 0x00), (pe["all_up"]["start"], 0xFE),
                             (pe["all_dn"]["start"], 0x00), (pe["all_dn"]["start"], 0x02)):
            ea.regs[24] = 0; ea.regs[22] = 0x00; ea.regs[23] = 0x23; ea.regs[20] = 0x10; ea.regs[21] = 0x23
            if not ea.run(fn_a, max_insns=200) or ea.sram[0x2300] != want_p:
                ok_dial = False
        results.append((ok_dial, "X1T 单组与 ALL 拨盘步进: 1/1024<->1/512<->1/256<->1/1<->1.1/1 (绝不跳过 1/1)"))

        # 8c) V1/V2 LCD 功率显示钩子：1.1/1->(1,1,0), 1/512->(5,1,0), 1/1024->(1,0,0), 1/1->原厂(1,0x10,0)
        ok_ld = True
        for dh in pe["disp_hooks"]:
            for p_in, want_t in (
                (0xFE, (1, 1, 0)),
                (p512, (5, 1, 0)),
                (pwr_vals[25], (5, 1, 7)),
                (p1024, (1, 0, 0)),
                (pwr_vals[29], (1, 0, 3)),
                (0x00, (1, 0x10, 0)),
            ):
                ed = AvrEmu(payload, stubs={dh["merge"]: lambda e: "stop"})
                ed.regs[30] = p_in
                ed.regs[31] = 0
                ed.run(dh["addr"], max_insns=200)
                got = (ed.regs[dh["rd1"]], ed.regs[dh["rd2"]], ed.regs[dh["rfr"]])
                if got != want_t:
                    ok_ld = False
        results.append((ok_ld, "X1T LCD V1/V2 功率段码显示: 1/1(1), 1.1/1(11), 1/512(51+0.x), 1/1024(10+0.x)"))

        # 8d) EEPROM 功率与显示校验放行 1/512, 1/1024, 1.1/1(0xFE) 且拦截非法值 0x77
        ok_eep = True
        for eep in pe["ee_pwrs"] + pe["ee_disps"]:
            for v_in, expect_ok in ((0x00, True), (p512, True), (p1024, True), (0xFE, True), (0x77, False)):
                hit: list[str] = []
                ev = AvrEmu(payload, stubs={
                    eep["ok"]: lambda e: (hit.append("ok"), "stop")[1],
                    eep["bad"]: lambda e: (hit.append("bad"), "stop")[1],
                })
                ev.regs[24] = v_in
                ev.run(eep["addr"], max_insns=20)
                if hit != (["ok"] if expect_ok else ["bad"]):
                    ok_eep = False
        results.append((ok_eep, "X1T EEPROM 开机功率校验放行 1/512, 1/1024, 1.1/1(0xFE) 并拦截非法值"))


def _verify_flash_power_and_ui(
    spec: dict,
    payload: bytes,
    orig_payload: bytes,
    opts: dict,
    results: list[tuple[bool, str]],
) -> None:
    """用 AvrEmu 真机码实测 14 台 G1 闪光灯的 1/1024、1.1/1、t0.1 与 [KEY] 显示闭环。"""
    ps = spec.get("power_spec")
    if not ps:
        return
    use_1024 = bool(opts.get("unlock_1024"))
    use_11 = bool(opts.get("overdrive_11"))
    use_ui = bool(opts.get("ui_redesign"))
    use_pwr = use_1024 or use_11
    df = ps["df"]
    oem_max = ps["oem_max_pwr"]
    oem_idx = ps["oem_max_idx"]
    max_idx = 30 if use_1024 else oem_idx
    max_pwr = ((0x50 if ps["is_8ev"] else 0x3C) if use_1024 else oem_max)

    # 1) 硬不变量：绝不修改 330V (0x014A) 高压充电目标阈值（含全部 extra_vcap_clamps 路径）
    vl_addr = ps["vcap_load"]["addr"]
    hv_addrs = [vl_addr] + [ev["vcap"] for ev in ps.get("extra_vcap_clamps", [])]
    hv_ok = True
    for ha in hv_addrs:
        hv_o = orig_payload[ha + 8:ha + 14]
        hv_n = payload[ha + 8:ha + 14]
        if not (hv_o == hv_n and hv_n[0:2] == b"\xea\x34" and (hv_n[2] & 0x0F) == 0x01 and hv_n[3] == 0xE0):
            hv_ok = False
    hv_now = payload[vl_addr + 8:vl_addr + 14]
    results.append((
        hv_ok,
        "高压目标保护 (%d 条发火路径): 330V(0x014A) 比较指令原封不动 (%s)"
        % (len(hv_addrs), hv_now.hex(" ")),
    ))

    # 2) p2i 0..0x5F 全区间真机码与原厂 idx_ram 100% 等价校验（void p2i(uint8_t)，全部调用点只读 idx_ram）
    p2i_ok = True
    for v in range(0x60):
        e_p = AvrEmu(payload)
        e_o = AvrEmu(orig_payload)
        e_p.regs[24] = v
        e_o.regs[24] = v
        if not (e_p.run(ps["p2i_addr"], max_insns=100) and e_o.run(ps["p2i_addr"], max_insns=100)):
            p2i_ok = False
            break
        if e_p.sram[ps["idx_ram"]] != e_o.sram[ps["idx_ram"]]:
            p2i_ok = False
            break
    results.append((p2i_ok, "p2i 功率->索引 (0..0x5F) 真机码与原厂 idx_ram 完全一致"))

    if use_pwr:
        # 3) __do_clear_bss 清零 OD11_FLAG 与 LAST_M_PWR（兼容 +54B 抗重放跨页扩展）
        bc = ps["bss_cpi"]["addr"]
        od_flag = ps["od11_flag"]
        lp_ram = ps["last_pwr_ram"]
        eb = AvrEmu(payload)
        eb.sram[od_flag] = 0xA5
        eb.sram[lp_ram] = 0x5A
        eb.regs[1] = 0
        if ps.get("bss_hi"):
            eb.run(ps["bss_hi"]["addr"], max_insns=1)
        else:
            eb.regs[18] = (od_flag >> 8) & 0xFF
        eb.regs[26] = od_flag & 0xFF
        eb.regs[27] = (od_flag >> 8) & 0xFF
        eb.stubs[bc + 6] = lambda e: "stop"
        ok_b = eb.run(bc - 2, max_insns=400)
        ok_bss = ok_b and eb.sram[od_flag] == 0 and eb.sram[lp_ram] == 0
        results.append((
            ok_bss,
            "__do_clear_bss 清零 OD11_FLAG(0x%04X)=0x%02X 与 LAST_M_PWR(0x%04X)=0x%02X"
            % (od_flag, eb.sram[od_flag], lp_ram, eb.sram[lp_ram]),
        ))

        # 4) Dial UP / DN 状态机：1/2+0.x <-> 1/1(OD=0) <-> 1.1/1(OD=1) 与 1/1024 <-> 1/512
        def _dial(is_dn: bool, pwr: int, disp: int, od: int, gr: int = 0) -> tuple[int, int, int, bool]:
            di = ps["dial_dn" if is_dn else "dial_up"]
            ed = AvrEmu(payload, stubs={di["exit"]: lambda e: "stop"})
            ed.sram[di["gr_ram"]] = gr
            ed.sram[ps["pwr_arr"] + gr] = pwr
            ed.sram[ps["disp_arr"] + gr] = disp
            ed.sram[od_flag] = od
            ed.regs[28] = 0xA5
            ok_r = ed.run(di["start"], max_insns=400)
            return (
                ed.sram[ps["pwr_arr"] + gr],
                ed.sram[ps["disp_arr"] + gr],
                ed.sram[od_flag],
                ok_r and ed.regs[28] == 0xA5 and ed.regs[1] == 0,
            )

        sub_p = 0x02
        sub_d = 0x08 if ps["is_8ev"] else 0x06
        p1, d1, od1, ok1 = _dial(False, sub_p, sub_d, 0)         # 1/2+0.7 -> 1/1 (OD=0)
        p2, d2, od2, ok2 = _dial(False, p1, d1, od1)             # 1/1 -> 1.1/1 (OD=1 if use_11) else 1/1 (OD=0)
        p3, d3, od3, ok3 = _dial(True, p2, d2, od2)              # 1.1/1 -> 1/1 (OD=0) if use_11 else 1/1 -> 0x02
        p4, d4, od4, ok4 = _dial(True, p3, d3, od3)              # 1/1 -> 0x02 if use_11 else 0x02 -> 0x05/0x04
        if use_11:
            ok_od_loop = (
                ok1 and ok2 and ok3 and ok4
                and (p1, d1, od1) == (0, 0, 0)
                and (p2, d2, od2) == (0, 0, 1)
                and (p3, d3, od3) == (0, 0, 0)
                and (p4, d4, od4) == (0x02, sub_d, 0)
            )
            msg_od = "拨盘状态机 1/2+0.7->1/1(OD=%d)->1.1/1(OD=%d)->1/1(OD=%d)->1/2+0.7(0x%02X/0x%02X)" % (
                od1, od2, od3, p4, d4,
            )
        else:
            step2_p = 0x05 if ps["is_8ev"] else 0x04
            ok_od_loop = (
                ok1 and ok2 and ok3 and ok4
                and (p1, d1, od1) == (0, 0, 0)
                and (p2, d2, od2) == (0, 0, 0)
                and (p3, d3, od3) == (0x02, sub_d, 0)
                and (p4, d4, od4) == (step2_p, sub_d, 0)
            )
            msg_od = "拨盘状态机(no11) 1/2+0.7->1/1(OD=%d)->UP(1/1 OD=%d)->DN(0x%02X/0x%02X)->DN(0x%02X/0x%02X)" % (
                od1, od2, p3, d3, p4, d4,
            )
        results.append((ok_od_loop, msg_od))

        # 从 oem_max 连续 DN 15 步再 UP 回 1/512，并重点核验 1/512 -> 1/1024+0.7 -> 1/1024+0.3 -> 1/1024 整档同步
        cp, cd, cod = oem_max, oem_max, 0
        dial_ok = True
        for _ in range(15):
            cp, cd, cod, ok_step = _dial(True, cp, cd, cod, gr=1)
            dial_ok = dial_ok and ok_step
        want_512 = 0x48 if ps["is_8ev"] else 0x36
        # 从 max_pwr 连续 UP 3 步必达 1/512（当 use_1024），再 DN 3 步必经 +0.7/+0.3 且 disp==max_pwr
        up3 = (cp, cd)
        dn_1024_ok = True
        if use_1024:
            u_p, u_d, u_od = cp, cd, cod
            for _ in range(3):
                u_p, u_d, u_od, ok_step = _dial(False, u_p, u_d, u_od, gr=1)
                dial_ok = dial_ok and ok_step
            up3 = (u_p, u_d)
            exp_dn = [(0x4A, 0x50), (0x4D, 0x50), (0x50, 0x50)] if ps["is_8ev"] else [(0x38, 0x3C), (0x3A, 0x3C), (0x3C, 0x3C)]
            dp, dd, dod = want_512, want_512, 0
            for ep, ed_want in exp_dn:
                dp, dd, dod, ok_step = _dial(True, dp, dd, dod, gr=1)
                dn_1024_ok = dn_1024_ok and ok_step and (dp, dd) == (ep, ed_want)
        ok_bot = dial_ok and dn_1024_ok and (cp, cd, cod) == (max_pwr, max_pwr, 0) and (
            (not use_1024) or up3 == (want_512, want_512)
        )
        results.append((
            ok_bot,
            "Slave GrB 下探极限 pwr=0x%02X disp=0x%02X（期望 0x%02X），1/512->+0.7/+0.3->1/1024=%s，UP×3=%s"
            % (cp, cd, max_pwr, "OK" if dn_1024_ok else "FAIL", "0x%02X/0x%02X" % up3 if use_1024 else "OEM"),
        ))

        # 5) EEPROM / 2.4G 编解码闭环（unlock_1024 + RF 0xFE 1.1/1）
        if use_1024 or use_11:
            eep_ok = True
            if use_1024:
                for step_i in range(31):
                    ev = (step_i * 10 + 1) // 3
                    want_p = ((step_i * 8) // 3) if ps["is_8ev"] else (step_i * 2)
                    ed_e = AvrEmu(payload)
                    ed_e.sram[od_flag] = 1
                    ed_e.regs[24] = ev
                    if not ed_e.run(ps["dec_eep"]["start"], max_insns=400) or ed_e.regs[24] != want_p:
                        eep_ok = False
                        break
                    if use_11 and ed_e.sram[od_flag] != 0:
                        eep_ok = False
                        break
                    if ps.get("enc_eep"):
                        ee_e = AvrEmu(payload)
                        ee_e.regs[24] = want_p
                        if not ee_e.run(ps["enc_eep"]["start"], max_insns=200) or ee_e.regs[24] != ev:
                            eep_ok = False
                            break
            if use_11:
                efe = AvrEmu(payload)
                efe.sram[od_flag] = 0
                efe.regs[24] = 0xFE
                eep_ok = eep_ok and efe.run(ps["dec_eep"]["start"], max_insns=60) and efe.regs[24] == 0x00 and efe.sram[od_flag] == 1
                enorm = AvrEmu(payload)
                enorm.sram[od_flag] = 1
                enorm.regs[24] = 0x00
                eep_ok = eep_ok and enorm.run(ps["dec_eep"]["start"], max_insns=400) and enorm.regs[24] == 0x00 and enorm.sram[od_flag] == 0
            ef_e = AvrEmu(payload)
            ef_e.regs[24] = 0xFF
            eep_ok = eep_ok and ef_e.run(ps["dec_eep"]["start"], max_insns=50) and ef_e.regs[24] == 0xFF
            results.append((eep_ok, "EEPROM/2.4G 解码闭环 (%s%s0xFF)" % (
                "1/1=0x00..1/1024=0x64, " if use_1024 else "",
                "RF 0xFE->1.1/1(OD=1) & 正常清OD=0, " if use_11 else "",
            )))

        # 6) M_pulse_calc 真机码实测：原厂 1/1 / 1.1/1 (330V & <330V 限幅) / 1/1024..1/256 / TTL 零污染 / 全部 Slave RX 路径
        def _run_pulse(pwr: int, od: int, vcap: int = 330, tbl2: int = 1,
                       entry_pc: int | None = None, stop_pc: int | None = None) -> int:
            ep = AvrEmu(payload, stubs={(stop_pc or (ps["clamp"]["addr"] + 22)): lambda e: "stop"})
            ep.load_data_section(df)
            ep.sram[ps["pwr_arr"]] = pwr
            ep.sram[od_flag] = od
            ep.sram[ps["vcap_addr"]] = vcap & 0xFF
            ep.sram[ps["vcap_addr"] + 1] = vcap >> 8
            if ps.get("tbl2_ram") is not None:
                ep.sram[ps["tbl2_ram"]] = tbl2
            ep.regs[30] = 0
            assert ep.run(entry_pc or ps["normal_m_entry"], max_insns=5000), ep.stop_reason
            return ep.sram[ps["pulse_out_lo"]] | (ep.sram[ps["pulse_out_lo"] + 1] << 8)

        us_oem11 = _run_pulse(0x00, 0, 330)
        us_oem11_lowv = _run_pulse(0x00, 0, 300)
        us_128 = _run_pulse(0x38 if ps["is_8ev"] else 0x2A, 0, 330)
        ok_p = (us_oem11 == ps["full_us"] and us_oem11_lowv == ps["full_us"])
        msg_p = "1/1(OD=0)=%dµs(Vcap=300V:%dµs)" % (us_oem11, us_oem11_lowv)
        if use_11:
            us_od11 = _run_pulse(0x00, 1, 330)
            us_od11_320 = _run_pulse(0x00, 1, 320)
            us_od11_260 = _run_pulse(0x00, 1, 260)
            ok_p = ok_p and (us_od11 == 8500 and 8500 < us_od11_320 <= 9200 and us_od11_260 == 9200)
            msg_p += " | 1.1/1(OD=1)=%dµs(320V:%dµs,260V:%dµs)" % (us_od11, us_od11_320, us_od11_260)
        if use_1024:
            p256 = 0x40 if ps["is_8ev"] else 0x30
            p512 = 0x48 if ps["is_8ev"] else 0x36
            p1024 = 0x50 if ps["is_8ev"] else 0x3C
            us_256 = _run_pulse(p256, 0, 330, tbl2=1)
            us_512 = _run_pulse(p512, 0, 330, tbl2=1)
            us_1024 = _run_pulse(p1024, 0, 330, tbl2=1)
            ok_p = ok_p and (
                us_1024 == ps["low_us"][-1]
                and us_1024 < us_512 < us_256 < us_128
            )
            msg_p += " | 1/256=%d,1/512=%d,1/1024=%dµs" % (us_256, us_512, us_1024)
            if ps.get("low_us2"):
                us_1024_t2 = _run_pulse(p1024, 0, 330, tbl2=0)
                ok_p = ok_p and (us_1024_t2 == ps["low_us2"][-1])
                msg_p += "(tbl2:%dµs)" % us_1024_t2
        # 全额外发火路径（Radio Slave RX 全品牌协议 + 机顶/光控）逐条验证
        extra_ok = True
        for ev in ps.get("extra_vcap_clamps", []):
            en, st = ev["entry"], ev["clamp"] + 22
            if _run_pulse(0x00, 0, 330, 1, en, st) != ps["full_us"]:
                extra_ok = False
            if use_11:
                if _run_pulse(0x00, 1, 330, 1, en, st) != 8500 or _run_pulse(0x00, 1, 260, 1, en, st) != 9200:
                    extra_ok = False
            if use_1024:
                p1024 = 0x50 if ps["is_8ev"] else 0x3C
                if _run_pulse(p1024, 0, 330, 1, en, st) != ps["low_us"][-1]:
                    extra_ok = False
        if ps.get("extra_vcap_clamps"):
            msg_p += " | 全%d条RX路径=%s" % (len(ps["extra_vcap_clamps"]), "OK" if extra_ok else "FAIL")
        # TTL 隔离：在未经过 p2i_from_m 时直接进 vcap_load，即使 OD11_FLAG==1 也不得篡改 TTL 3000µs
        et = AvrEmu(payload, stubs={vl_addr + 8: lambda e: "stop"})
        et.load_data_section(df)
        et.sram[od_flag] = 1
        et.sram[lp_ram] = 0x00
        et.sram[ps["vcap_addr"]] = 0x4A
        et.sram[ps["vcap_addr"] + 1] = 0x01
        et._set16(28, 3000)
        ok_ttl = et.run(vl_addr, max_insns=200) and et._get16(28) == 3000
        results.append((ok_p and extra_ok and ok_ttl, "M_pulse_calc 实测: %s | TTL隔离=%s" % (msg_p, "OK" if ok_ttl else "FAIL")))

        # 7) t0.1 显示表钩子验证
        if ps.get("t01_hook"):
            th = ps["t01_hook"]
            def _run_t01(pwr: int, od: int) -> int:
                eo = AvrEmu(payload, stubs={th["tbl_read_addr"] + 4: lambda e: "stop"})
                eo.load_data_section(df)
                eo.sram[od_flag] = od
                eo.regs[24] = pwr
                assert eo.run(th["p2i_call_addr"], max_insns=400), eo.stop_reason
                return eo.regs[18] | (eo.regs[19] << 8)
            t1_oem = _run_t01(0x00, 0)
            ok_t1 = t1_oem == ps["full_us"]
            if use_11:
                ok_t1 = ok_t1 and (_run_t01(0x00, 1) == 8500)
            if use_1024:
                p1024 = 0x50 if ps["is_8ev"] else 0x3C
                ok_t1 = ok_t1 and (_run_t01(p1024, 0) == ps["low_us"][-1])
            results.append((ok_t1, "t0.1 脉宽显示钩子: 1/1=%dµs%s%s" % (
                t1_oem,
                ", 1.1/1=8500µs" if use_11 else "",
                ", 1/1024=%dµs" % ps["low_us"][-1] if use_1024 else "",
            )))

        # 8) M_disp 点阵渲染验证
        W = 128 if ps["is_ad600"] else 160
        H = 64 if ps["is_ad600"] else 96
        fb_sz = W * H // 8
        gr_ram = ps["dial_up"]["gr_ram"]
        def _render_md(img: bytes, pwr: int, disp: int, od: int, edit_st: int = 0) -> bytes:
            em = AvrEmu(img)
            em.load_data_section(df)
            em.sram[gr_ram] = 0
            em.sram[ps["multi_ram"]] = edit_st
            em.sram[ps["pwr_arr"]] = pwr
            em.sram[ps["disp_arr"]] = disp
            em.sram[od_flag] = od
            assert em.run(ps["m_disp_fn"], max_insns=30000), em.stop_reason
            return bytes(em.sram[ps["fb_addr"]:ps["fb_addr"] + fb_sz])

        fb_orig_1_1 = _render_md(orig_payload, 0, 0, 0, 0)
        fb_pat_1_1 = _render_md(payload, 0, 0, 0, 0)
        ok_md = (fb_pat_1_1 == fb_orig_1_1)
        pg = ps["disp_page"]
        if use_11:
            fb_11 = _render_md(payload, 0, 0, 1, 0)
            fb_11_edit = _render_md(payload, 0, 0, 1, 2)
            fb_1_1_edit = _render_md(payload, 0, 0, 0, 2)
            dot_x = 83 if ps["is_ad600"] else 121
            has_dot = any(
                fb_11[pg * W + x] != 0 or fb_11[(pg - 1) * W + x] != 0
                for x in range(dot_x - 2, dot_x + 1)
            )
            ok_md = ok_md and (fb_11 != fb_pat_1_1) and has_dot and (fb_11_edit != fb_1_1_edit)
        if use_1024:
            p512 = 0x48 if ps["is_8ev"] else 0x36
            p1024 = 0x50 if ps["is_8ev"] else 0x3C
            fb_512 = _render_md(payload, p512, p512, 0)
            fb_1024 = _render_md(payload, p1024, p1024, 0)
            # 检查 '1/1024' 在功率显示列区间有清晰像素，且不越界污染 +0.x 或左侧边界
            x_min_ok = 48 if ps["is_ad600"] else 84
            x_max_ok = 96 if ps["is_ad600"] else 135
            nz_512 = any(fb_512[pg * W + x] for x in range(50 if ps["is_ad600"] else 90, 76 if ps["is_ad600"] else 116))
            nz_1024 = any(fb_1024[pg * W + x] for x in range(x_min_ok, x_min_ok + 12))
            leak_right = any(fb_1024[p * W + x] for p in (pg, pg - 1) for x in range(0, x_min_ok))
            leak_left = any(fb_1024[p * W + x] for p in (pg, pg - 1) for x in range(x_max_ok + 1, W))
            ok_md = ok_md and nz_512 and nz_1024 and (fb_512 != fb_1024) and not leak_right and not leak_left
        results.append((ok_md, "M_disp 帧缓冲渲染校验 (1/1原厂一致%s%s)" % (
            " + 1.1/1" if use_11 else "", " + 1/512 & 1/1024 无越界" if use_1024 else ""
        )))

    # 9) UI_redesign [KEY] 徽标实测：KEY ON / KEY OFF / 菜单界面屏蔽
    uh = ps["ui_hook"]
    W = 128 if ps["is_ad600"] else 160
    H = 64 if ps["is_ad600"] else 96
    fb_sz = W * H // 8
    badge_page = 0 if ps["is_ad600"] else 8
    badge_x0 = 69 if ps["is_ad600"] else 35
    off_flag = next(v for v in range(spec.get("flag_max", 2) + 1) if v != spec["key_on_val"])

    def _run_ui(img: bytes, flag_val: int, sub_val: int = 0, cfn_val: int = 0) -> tuple[bytes, bool, int]:
        eu = AvrEmu(img, stubs={uh["resume_pc"]: lambda e: "stop"})
        eu.load_data_section(df)
        eu.sram[spec["flag_addr"]] = flag_val
        if not ps["is_ad600"] and uh["sub_ram"] is not None:
            eu.sram[uh["sub_ram"]] = sub_val
        if not ps["is_ad600"] and uh.get("cfn_open_ram") is not None:
            eu.sram[uh["cfn_open_ram"]] = cfn_val
        eu.regs[24] = 0x55
        ok_u = eu.run(uh["addr"], max_insns=500)
        return bytes(eu.sram[ps["fb_addr"]:ps["fb_addr"] + fb_sz]), ok_u, eu.regs[24]

    fb_u_orig_on, _, _ = _run_ui(orig_payload, spec["key_on_val"], 0, 0)
    fb_u_pat_on, ok_on, r24_on = _run_ui(payload, spec["key_on_val"], 0, 0)
    fb_u_pat_off, ok_off, r24_off = _run_ui(payload, off_flag, 0, 0)
    base_off = ps["fb_addr"] + badge_page * W + badge_x0 - ps["fb_addr"]
    if use_ui:
        got_badge = fb_u_pat_on[base_off:base_off + 23]
        ok_ui = (
            ok_on and ok_off
            and got_badge == _KEY_BADGE_RTL[:23]
            and fb_u_pat_off == fb_u_orig_on
            and ((not ps["is_ad600"]) or (r24_on == 0 and r24_off == 0))
        )
        if not ps["is_ad600"] and uh["sub_ram"] is not None:
            fb_u_menu, ok_m, _ = _run_ui(payload, spec["key_on_val"], 1, 0)
            ok_ui = ok_ui and ok_m and (fb_u_menu == fb_u_orig_on)
        if not ps["is_ad600"] and uh.get("cfn_open_ram") is not None:
            fb_u_cfn, ok_c, _ = _run_ui(payload, spec["key_on_val"], 0, 1)
            ok_ui = ok_ui and ok_c and (fb_u_cfn == fb_u_orig_on)
        results.append((
            ok_ui,
            "UI [KEY] p%d x=%d..%d: KEY-ON=23B圆角反白 | KEY-OFF=原厂帧 | %s"
            % (badge_page, badge_x0 + 22, badge_x0, "子屏/C.Fn隐藏+避让HSS=OK" if not ps["is_ad600"] else "r24=0"),
        ))
    else:
        ok_ui = ok_on and ok_off and (fb_u_pat_on == fb_u_orig_on) and (fb_u_pat_off == fb_u_orig_on)
        results.append((ok_ui, "UI_redesign=False: KEY-ON/OFF 帧缓冲与原厂 100% 一致"))


def _verify_avr_anti_replay(
    spec: dict,
    payload: bytes,
    key: int,
    opts: dict,
    results: list[tuple[bool, str]],
) -> None:
    """用 AvrEmu 真机码端到端验证 ATxmega AVR 三层纵深抗重放引擎（与 antireplay.py 100% 比特互通）。"""
    ar = spec.get("ar_ext")
    if not ar or not bool(opts.get("anti_replay", True)):
        return
    flag_addr = spec["flag_addr"]
    id_addr = spec["id_addr"]
    ch_ram = ar["ch_ram"]
    df = (
        spec["power_spec"]["df"] if spec.get("power_spec")
        else (spec["x1t_ext"]["df"] if spec.get("x1t_ext") else spec["x1r_ext"]["df"])
    )
    sb = ar.get("sram_base", 0)
    atk_ram = sb + 0
    tx_ctr_ram = sb + 1
    last_ctr_ram = sb + 4
    cand_val_ram = sb + 28
    tx_id = int(opts.get("tx_id", 0)) & 0x03
    full_12b = (ar["tier"] == "full_speck12")

    # 1) KEY=0/1/2 同步字 + CC2500 物理层寄存器 (PKTCTRL0=0x40 白化 / MDMCFG1=0x42 8B前导 / PKTLEN=12 / FREQ 频偏)
    ch_test = 7
    id_test = 37
    # 读取原厂第 ch_test 信道的基准 (f2, f1, f0)
    etbl = AvrEmu(payload)
    etbl.load_data_section(df)
    f2_0 = etbl.sram[ar["f2_tbl"] + ch_test]
    f1_0 = etbl.sram[ar["f1_tbl"] + ch_test]
    f0_0 = etbl.sram[ar["f0_tbl"] + ch_test]
    f2_ar, f1_ar, f0_ar = antireplay.apply_cc2500_freq_offset(f2_0, f1_0, f0_0, key)

    ok_phy = True
    for kv, exp_sync, exp_p0, exp_m1, exp_pl, exp_f in (
        (0, common.ID_NUMERATOR // (id_test + 1), 0x00, 0x22, 0x04, (f2_0, f1_0, f0_0)),
        (1, common.private_sync(key, id_test), 0x00, 0x22, 0x04, (f2_0, f1_0, f0_0)),
        (2, common.private_sync(key, id_test), 0x40, 0x42, 0x0C, (f2_ar, f1_ar, f0_ar)),
    ):
        wlog: list[tuple[int, int]] = []
        ep = AvrEmu(payload, stubs={
            spec["write_reg_fn"]: lambda e: wlog.append((e.regs[24], e.regs[22])),
            spec["write_cmd_fn"]: lambda e: None,
            spec["delay_fn"]: lambda e: None,
        })
        ep.load_data_section(df)
        ep.sram[flag_addr] = kv
        ep.sram[ch_ram] = ch_test
        ep.regs[24] = id_test
        ok_r = ep.run(spec["sync_fn"], max_insns=3000)
        want = [
            (0x04, exp_sync >> 8), (0x05, exp_sync & 0xFF),
            (0x08, exp_p0), (0x13, exp_m1),
        ]
        if full_12b:
            want.append((0x06, exp_pl))
        want.extend([(0x0D, exp_f[0]), (0x0E, exp_f[1]), (0x0F, exp_f[2])])
        if not ok_r or wlog != want:
            ok_phy = False
            break
    results.append((
        ok_phy,
        "抗重放 CC2500 物理层三态 (OFF/ON/AR): 白化=0x40 + 8B前导=0x42%s + ISM频偏 delta=%+d"
        % (" + PKTLEN=12" if full_12b else " (物理层档)", antireplay.derive_cc2500_freq_delta(key)),
    ))

    if not full_12b:
        return

    # 2) WriteReg PKTLEN=12 锁（KEY=2 拦截一切 PKTLEN=1/2/4 盲闪绕过；KEY!=2 放行）
    wreg_fn = spec["write_reg_fn"]
    wreg_hdr_len = len(bytes.fromhex(ar["wreg_hdr_orig"]))
    ok_lock = True
    for kv, in_reg, in_val, exp_val in (
        (2, 0x06, 0x01, 0x0C), (2, 0x06, 0x02, 0x0C), (2, 0x06, 0x04, 0x0C),
        (2, 0x08, 0x40, 0x40), (1, 0x06, 0x01, 0x01), (0, 0x06, 0x04, 0x04),
    ):
        el = AvrEmu(payload, stubs={wreg_fn + wreg_hdr_len: lambda e: "stop"})
        el.sram[flag_addr] = kv
        el.regs[24] = in_reg
        el.regs[22] = in_val
        if not el.run(wreg_fn, max_insns=50) or el.regs[22] != exp_val:
            ok_lock = False
            break
    results.append((ok_lock, "抗重放 WriteReg PKTLEN=12 锁 (KEY=AR 封堵 1B/2B 盲闪绕过; ON/OFF 保持原样)"))

    # 3) TX 12B SPECK-64/128 打包真机码与 antireplay.py 100% 比特级一致 + KEY!=2 直通
    if ar.get("tx_fifo_addr"):
        sent_frames: list[tuple[int, bytes]] = []
        def _wb_stub(e: AvrEmu):
            ptr = e.regs[22] | (e.regs[23] << 8)
            ln = e.regs[20]
            sent_frames.append((e.regs[24], bytes(e.sram[ptr:ptr + ln])))

        etx = AvrEmu(payload, stubs={ar["write_burst_fn"]: _wb_stub})
        etx.sram[flag_addr] = 2
        etx.sram[ch_ram] = ch_test
        etx.sram[id_addr] = id_test
        # 预置 TX_CTR = 0x000122 -> 下一次发送应递增为 0x000123
        etx.sram[tx_ctr_ram:tx_ctr_ram + 3] = bytes([0x22, 0x01, 0x00])
        p4 = bytes([0xA9, 0x0A, 0xBC, 0x64])
        etx.sram[0x2100:0x2104] = p4
        etx.regs[24] = 0x00; etx.regs[25] = 0x21; etx.regs[22] = 4
        ok_tx1 = etx.run(ar["tx_fifo_addr"], max_insns=20000)
        want_f = antireplay.pack_secure_frame(key, p4, 0x000123, tx_id=tx_id, channel=ch_test + 1, rf_id=id_test)
        ok_tx = ok_tx1 and len(sent_frames) == 1 and sent_frames[0] == (0x7F, want_f)
        # KEY=1 直通 4B
        sent_frames.clear()
        etx.sram[flag_addr] = 1
        etx.regs[24] = 0x00; etx.regs[25] = 0x21; etx.regs[22] = 4
        ok_tx2 = etx.run(ar["tx_fifo_addr"], max_insns=500)
        ok_tx = ok_tx and ok_tx2 and sent_frames == [(0x7F, p4)]
        # 验证 WriteCmd(0x3B=SFTX) PA 延迟保护：KEY=2 且 cmd=0x3B 追加 delay(600µs)，其余零延迟
        wcmd_fn = spec["write_cmd_fn"]
        ok_pa = True
        for kv, cmd_b, want_d in ((2, 0x3B, [600]), (2, 0x35, []), (1, 0x3B, []), (0, 0x3B, [])):
            dlog: list[int] = []
            hit_b: list[int] = []
            ep2 = AvrEmu(payload, stubs={
                spec["delay_fn"]: lambda e: dlog.append(e.regs[24] | (e.regs[25] << 8)),
                wcmd_fn - 20: lambda e: (hit_b.append(e.regs[24]), "stop")[1],
            })
            ep2.sram[flag_addr] = kv
            ep2.regs[24] = cmd_b
            if not ep2.run(wcmd_fn, max_insns=60) or dlog != want_d or hit_b != [cmd_b]:
                ok_pa = False
                break
        results.append((
            ok_tx and ok_pa,
            "抗重放 TX WriteTXFIFO: KEY=AR 生成 12B SPECK-64/128 帧与 antireplay.py 100%% 比特一致 + SFTX +600µs PA保护 + KEY=ON 直通 4B",
        ))

    # 4) RX 12B 验签 + 重放拦截 ATK + 篡改拦截 + 2000 丢包 + >4096 KeeLoq 双帧重同步 + 4 机位并发
    if ar.get("rx_fifo_addr"):
        rx_in_frame = [b""]
        def _rb_stub(e: AvrEmu):
            ptr = e.regs[22] | (e.regs[23] << 8)
            ln = e.regs[20]
            data_f = rx_in_frame[0]
            e.sram[ptr:ptr + ln] = data_f[:ln]

        erx = AvrEmu(payload, stubs={ar["read_burst_fn"]: _rb_stub})
        erx.sram[flag_addr] = 2
        erx.sram[ch_ram] = ch_test
        erx.sram[id_addr] = id_test

        def _feed_rx(frame: bytes, out_len: int = 4) -> tuple[bytes, int]:
            rx_in_frame[0] = frame
            erx.sram[0x2120:0x2124] = b"\xEE\xEE\xEE\xEE"
            erx.regs[24] = 0x20; erx.regs[25] = 0x21; erx.regs[22] = out_len
            assert erx.run(ar["rx_fifo_addr"], max_insns=20000), erx.stop_reason
            return bytes(erx.sram[0x2120:0x2120 + out_len]), erx.sram[atk_ram]

        p_trig = bytes([0xD5, 0x09, 0x00, 0x01])
        f_c1 = antireplay.pack_secure_frame(key, p_trig, 100, tx_id=0, channel=ch_test + 1, rf_id=id_test)
        out1, atk1 = _feed_rx(f_c1)
        ok_rx = (out1 == p_trig and atk1 == 0)

        # 重放同一帧 -> 必须全清零不闪光并触发 ATK=1!
        out_rep, atk_rep = _feed_rx(f_c1)
        ok_rx = ok_rx and (out_rep == b"\x00\x00\x00\x00" and atk_rep == 1)

        # 篡改 1 bit -> 必须拦截清零并触发 ATK=1!
        erx.sram[atk_ram] = 0
        f_bad = bytearray(antireplay.pack_secure_frame(key, p_trig, 101, tx_id=0, channel=ch_test + 1, rf_id=id_test))
        f_bad[0] ^= 0x01
        out_bad, atk_bad = _feed_rx(bytes(f_bad))
        ok_rx = ok_rx and (out_bad == b"\x00\x00\x00\x00" and atk_bad == 1)

        # 丢 2000 包 (ctr=2100, diff=2000 <= 4096) -> 正常解密并清除 ATK=0!
        p_pwr = bytes([0xA9, 0x0A, 0xBC, 0x64])
        f_gap = antireplay.pack_secure_frame(key, p_pwr, 2100, tx_id=0, channel=ch_test + 1, rf_id=id_test)
        out_gap, atk_gap = _feed_rx(f_gap)
        ok_rx = ok_rx and (out_gap == p_pwr and atk_gap == 0)

        # 丢 5000 包 (ctr=7100, diff=5000 > 4096) -> KeeLoq 第 1 帧挂起不闪光不置 ATK, 第 2 帧 7101 立刻重同步!
        f_far1 = antireplay.pack_secure_frame(key, p_trig, 7100, tx_id=0, channel=ch_test + 1, rf_id=id_test)
        f_far2 = antireplay.pack_secure_frame(key, p_trig, 7101, tx_id=0, channel=ch_test + 1, rf_id=id_test)
        out_f1, atk_f1 = _feed_rx(f_far1)
        ok_rx = ok_rx and (out_f1 == b"\x00\x00\x00\x00" and atk_f1 == 0 and (erx.sram[cand_val_ram] & 1) == 1)
        out_f2, atk_f2 = _feed_rx(f_far2)
        ok_rx = ok_rx and (out_f2 == p_trig and atk_f2 == 0 and (erx.sram[cand_val_ram] & 1) == 0)

        # 多机位 TX_ID=2 独立计数槽 (ctr=50 互不干扰 slot0=7101!)
        f_cam2 = antireplay.pack_secure_frame(key, p_pwr, 50, tx_id=2, channel=ch_test + 1, rf_id=id_test)
        out_c2, atk_c2 = _feed_rx(f_cam2)
        ok_rx = ok_rx and (out_c2 == p_pwr and atk_c2 == 0)

        # KEY=1 直通 4B
        erx.sram[flag_addr] = 1
        out_k1, _ = _feed_rx(p_trig)
        ok_rx = ok_rx and (out_k1 == p_trig)

        results.append((
            ok_rx,
            "抗重放 RX ReadRXFIFO: 12B 验签解密 / 重放拦截+ATK / 篡改拦截 / 2000丢包 / KeeLoq双帧重同步 / 4机位全闭环",
        ))

    # 5) 主屏 [AR] 与 [ATK] 反白徽标验证（若启用 ui_redesign）
    ps = spec.get("power_spec")
    if ps and bool(opts.get("ui_redesign", True)):
        uh = ps["ui_hook"]
        W = 128 if ps["is_ad600"] else 160
        badge_page = 0 if ps["is_ad600"] else 8
        badge_x0 = 69 if ps["is_ad600"] else 35
        base_off = badge_page * W + badge_x0
        def _run_badge(kv: int, atk_v: int) -> bytes:
            eu = AvrEmu(payload, stubs={uh["resume_pc"]: lambda e: "stop"})
            eu.load_data_section(df)
            eu.sram[flag_addr] = kv
            eu.sram[atk_ram] = atk_v
            if not ps["is_ad600"] and uh["sub_ram"] is not None:
                eu.sram[uh["sub_ram"]] = 0
            if not ps["is_ad600"] and uh.get("cfn_open_ram") is not None:
                eu.sram[uh["cfn_open_ram"]] = 0
            assert eu.run(uh["addr"], max_insns=500)
            return bytes(eu.sram[ps["fb_addr"] + base_off:ps["fb_addr"] + base_off + 23])
        b_ar = _run_badge(2, 0)
        b_atk = _run_badge(2, 1)
        ok_b = (b_ar == _AR_BADGE_RTL[:23] and b_atk == _ATK_BADGE_RTL[:23])
        results.append((ok_b, "主屏抗重放反白徽标: KEY=AR -> [AR], 重放告警 -> [ATK] 精确匹配"))


def _verify_famb_ext(
    spec: dict,
    payload: bytes,
    orig_payload: bytes,
    key: int,
    opts: dict,
    results: list[tuple[bool, str]],
) -> None:
    """用 AvrEmu 真机码验证 Family B 12 型号全扩展：C.Fn KEY/OPT + 16组 + Ver 9.1.2 + TX/RX + small_pwr_disp + RF取整。"""
    fe = spec["flash_ext"]
    ps = spec["power_spec"]
    ar = spec.get("ar_ext")
    use_ar = bool(opts.get("anti_replay", True)) and bool(ar)
    use_1024 = bool(opts.get("unlock_1024", True))
    use_11 = bool(opts.get("overdrive_11", True))
    df = ps["df"]
    W, H = 160, 96
    fb_addr = ps["fb_addr"]
    fb_sz = W * H // 8
    n_orig = fe["cfn_count_orig"]
    cfn_sel = fe["cfn_sel_ram"]
    key_ram = fe["key_ram"]
    ext_gr = fe["ext_gr_ram"]
    opt_ram = fe.get("opt_ram")
    has_opt = opt_ram is not None
    w_ram = fe["wireless_ram"]
    gr_ram = fe["gr_ram"]
    gr_1b = fe["gr_1based"]
    key_max = 3 if use_ar else 2

    # 1) __do_clear_bss 清零全部扩展字节（含跨页 bss_hi！）
    od_flag = ps["od11_flag"]
    bss_ext = ar["bss_total_ext"] if (use_ar and ar) else (5 if has_opt else 4)
    bc = ps["bss_cpi"]["addr"]
    bh = ps["bss_hi"]["addr"]
    eb = AvrEmu(payload)
    for a in range(od_flag, od_flag + bss_ext):
        eb.sram[a] = 0xA5
    eb.regs[1] = 0
    eb.regs[26] = od_flag & 0xFF
    eb.regs[27] = (od_flag >> 8) & 0xFF
    eb.stubs[bc + 6] = lambda e: "stop"
    # 执行 bss_hi 加载 (r18) 后跳过中间原厂段，直接跑到 bc-2 清零扩展区！
    eb.run(bh, max_insns=1)
    eb.regs[26] = od_flag & 0xFF
    eb.regs[27] = (od_flag >> 8) & 0xFF
    ok_b = eb.run(bc - 2, max_insns=bss_ext * 6 + 20)
    ok_bss = ok_b and all(eb.sram[a] == 0 for a in range(od_flag, od_flag + bss_ext))
    results.append((
        ok_bss,
        "Family B __do_clear_bss +%dB 全清零 (0x%04X..0x%04X，含跨页高字节校验)"
        % (bss_ext, od_flag, od_flag + bss_ext - 1),
    ))

    # 2) Ver 9.1.2 + C.Fn KEY(OFF/ON/AR) + C.Fn OPT(OFF/ON) + 滚动条钳位 真机帧缓冲渲染
    def _render_cfn(img: bytes, sel: int, kval: int, oval: int = 0) -> bytes:
        ec = AvrEmu(img)
        ec.load_data_section(df)
        ec.sram[cfn_sel] = sel
        ec.sram[key_ram] = kval
        if has_opt:
            ec.sram[opt_ram] = oval
        assert ec.run(fe["cfn_disp_entry"], max_insns=120000), ec.stop_reason
        return bytes(ec.sram[fb_addr:fb_addr + fb_sz])

    fb_p0_orig = _render_cfn(orig_payload, 0, 0)
    fb_p0_pat = _render_cfn(payload, 0, 0)
    ver_pat = fb_p0_pat[0x0B * W + 4:0x0B * W + 48]
    ver_orig = fb_p0_orig[0x0B * W + 4:0x0B * W + 48]
    ok_ver = any(ver_pat) and ver_pat != ver_orig and any(fb_p0_pat[0x0B * W + 3:0x0B * W + 9])
    results.append((ok_ver, "Family B C.Fn 头部版本真机帧缓冲渲染: Ver 9.1.2 无裁切且与原厂互异"))

    fb_k0 = _render_cfn(payload, n_orig, 0)
    fb_k1 = _render_cfn(payload, n_orig, 1)
    k_pg = 9 - 2 * (n_orig % 4)
    ok_cfn = any(fb_k0[k_pg * W + 0x74:k_pg * W + 0x8A]) and (fb_k0 != fb_k1)
    if use_ar:
        fb_k2 = _render_cfn(payload, n_orig, 2)
        ok_cfn = ok_cfn and (fb_k2 != fb_k0) and (fb_k2 != fb_k1)
    if has_opt:
        fb_o0 = _render_cfn(payload, n_orig + 1, 0, 0)
        fb_o1 = _render_cfn(payload, n_orig + 1, 0, 1)
        o_pg = 9 - 2 * ((n_orig + 1) % 4)
        ok_cfn = ok_cfn and any(fb_o0[o_pg * W + 0x74:o_pg * W + 0x8A]) and (fb_o0 != fb_o1)
    results.append((
        ok_cfn,
        "Family B C.Fn 新增 KEY(idx=%d, %s)%s 真机帧缓冲渲染与高亮反白"
        % (n_orig, "OFF/ON/AR" if use_ar else "OFF/ON",
           f" + OPT(idx={n_orig+1}, OFF/ON)" if has_opt else ""),
    ))

    # 3) MASTER -> TX & SLAVE -> RX 徽标零残留真机帧缓冲渲染
    ok_txrx = True
    for sites, lbl in ((fe["master_tx_sites"], "TX"), (fe["slave_rx_sites"], "RX")):
        for s in sites:
            et = AvrEmu(payload)
            et.load_data_section(df)
            et.stubs[s["end"]] = lambda e: "stop"
            if not et.run(s["addr"], max_insns=5000):
                ok_txrx = False; break
            pg = s["page"]
            x_hi = s["xs"][0] + 4
            x_lo = s["xs"][-1] - 4
            x_mid = (s["xs"][0] + s["xs"][-1]) // 2 + 4
            # 中间新字区 (x_mid-11 .. x_mid) 非零；左右旧字符外缘零残留
            fg = et.sram[fb_addr + pg * W + (x_mid - 11):fb_addr + pg * W + (x_mid + 1)]
            left_pad = et.sram[fb_addr + pg * W + (x_mid + 2):fb_addr + pg * W + x_hi]
            right_pad = et.sram[fb_addr + pg * W + max(0, x_lo):fb_addr + pg * W + (x_mid - 13)]
            if not any(fg) or any(left_pad) or any(right_pad):
                ok_txrx = False; break
    results.append((
        ok_txrx,
        "Family B MASTER->TX (%d处) & SLAVE->RX (%d处) 真机帧缓冲渲染 (居中清晰、旧字母 0 残留)"
        % (len(fe["master_tx_sites"]), len(fe["slave_rx_sites"])),
    ))

    # 4) C.Fn KEY 改值 (0->1->2->0 / 0->2->1->0) 即时 SYNC + OPT 改值自动退出光控 + 原厂 ID 门保留
    sync_hits: list[tuple[int, int]] = []
    ek = AvrEmu(payload, stubs={
        spec["sync_fn"]: lambda e: sync_hits.append((e.sram[key_ram], e.regs[24])),
        fe["cfn_val_up_exit"]: lambda e: "stop",
        fe["cfn_val_dn_exit"]: lambda e: "stop",
    })
    ek.sram[cfn_sel] = n_orig
    ek.sram[spec["id_addr"]] = 37
    ek.sram[key_ram] = 0
    seq_up = []
    for _ in range(key_max):
        ek.run(fe["cfn_val_up"], max_insns=200)
        seq_up.append(ek.sram[key_ram])
    want_up = list(range(1, key_max)) + [0]
    ok_kval = (seq_up == want_up and sync_hits == [(v, 37) for v in want_up])
    if has_opt:
        ek.sram[cfn_sel] = n_orig + 1
        ek.sram[opt_ram] = 0
        ek.sram[w_ram] = 2  # 正停在光控 RX
        ek.run(fe["cfn_val_up"], max_insns=200)
        ok_kval = ok_kval and (ek.sram[opt_ram] == 1 and ek.sram[w_ram] == 0)
        ek.run(fe["cfn_val_dn"], max_insns=200)
        ok_kval = ok_kval and (ek.sram[opt_ram] == 0)
    # 原厂无线 ID 门完整保留
    id_hit: list[int] = []
    eid = AvrEmu(payload, stubs={
        spec["sync_fn"]: lambda e: (id_hit.append(e.regs[24]), "stop")[1],
        fe["id_gate_ret"]: lambda e: "stop",
    })
    eid.sram[spec["id_addr"]] = 37
    eid.regs[24] = spec["id_idx"]
    eid.run(fe["id_gate_start"], max_insns=30)
    ok_kval = ok_kval and (id_hit == [37])
    results.append((ok_kval, "Family B C.Fn KEY 改值即时 SYNC + OPT 自动退出光控 + 原厂无线 ID 门完整保留"))

    # 5) OPT 无线模式切换测试（8 款带光控热靴灯：OPT=ON 跳过 1/2，OPT=OFF 保持 0->1->2->3->4->0）
    if has_opt and fe.get("opt_btn"):
        ob = fe["opt_btn"]
        def _step_mode(cur_w: int, opt_v: int) -> int:
            eo = AvrEmu(payload, stubs={ob["addr"] + len(bytes.fromhex(ob["orig_hex"])): lambda e: "stop"})
            eo.sram[w_ram] = cur_w
            eo.sram[opt_ram] = opt_v
            assert eo.run(ob["addr"], max_insns=80)
            if ob["kind"] == "sony":
                # sony 原厂紧接 cpi r24, 5 -> 5 回绕 0
                return 0 if eo.regs[24] >= 5 else eo.sram[w_ram]
            return eo.sram[w_ram]
        # OPT=ON: 0 -> 3 -> 4 -> 0 (完全跳过光控 TX=1 与光控 RX=2!)
        m_on = []
        w_cur = 0
        for _ in range(3):
            w_cur = _step_mode(w_cur, 1)
            m_on.append(w_cur)
        # OPT=OFF: 0 -> 1 -> 2 -> 3 -> 4 -> 0
        m_off = []
        w_cur = 0
        for _ in range(5):
            w_cur = _step_mode(w_cur, 0)
            m_off.append(w_cur)
        ok_opt = (m_on == [3, 4, 0] and m_off == [1, 2, 3, 4, 0])
        results.append((ok_opt, "Family B C.Fn OPT 光控跳过: OPT=ON -> 0->3->4->0 (跳过光控TX/RX); OPT=OFF -> 原厂 5 模式"))

    # 6) EEPROM Page 1 ([0]=KEY, [1]=EXT_GR, [2]=OPT) 空白保护/保存/恢复/复位全闭环
    ee_store = {(1, 0): 0xFF, (1, 1): 0xFF, (1, 2): 0xFF}
    def _ee_rd(e: AvrEmu): e.regs[24] = ee_store.get((e.regs[24], e.regs[22]), 0xFF)
    def _ee_wr(e: AvrEmu): ee_store[(e.regs[24], e.regs[22])] = e.regs[20]
    el1 = AvrEmu(payload, stubs={fe["ee_rd_fn"]: _ee_rd, fe["ee_load_end"] + 4: lambda e: "stop"})
    el1.sram[gr_ram] = 3 if gr_1b else 2; el1.sram[key_ram] = 2
    el1._push8(0x11); el1._push8(0x22)
    el1.run(fe["ee_load_end"], max_insns=300)
    ok_ee = (el1.sram[key_ram] == 0 and el1.sram[ext_gr] == 2)
    es1 = AvrEmu(payload, stubs={fe["ee_rd_fn"]: _ee_rd, fe["ee_wr_fn"]: _ee_wr, fe["ee_save_end"] + 4: lambda e: "stop"})
    save_k = 2 if use_ar else 1
    es1.sram[key_ram] = save_k; es1.sram[ext_gr] = 13
    if has_opt: es1.sram[opt_ram] = 1
    es1._push8(0x33); es1._push8(0x44)
    es1.run(fe["ee_save_end"], max_insns=400)
    ok_ee = ok_ee and (ee_store[(1, 0)] == save_k and ee_store[(1, 1)] == 13 and ((not has_opt) or ee_store[(1, 2)] == 1))
    el2 = AvrEmu(payload, stubs={fe["ee_rd_fn"]: _ee_rd, fe["ee_load_end"] + 4: lambda e: "stop"})
    el2.sram[w_ram] = 1
    el2._push8(0x55); el2._push8(0x66)
    el2.run(fe["ee_load_end"], max_insns=300)
    ok_ee = ok_ee and (el2.sram[key_ram] == save_k and el2.sram[ext_gr] == 13 and el2.sram[gr_ram] == (1 if gr_1b else 0))
    if has_opt:
        ok_ee = ok_ee and (el2.sram[opt_ram] == 1 and el2.sram[w_ram] == 0)
    er1 = AvrEmu(payload, stubs={fe["ee_rd_fn"]: _ee_rd, fe["ee_wr_fn"]: _ee_wr, fe["ee_reset_end"] + 4: lambda e: "stop"})
    er1.sram[key_ram] = save_k; er1.sram[ext_gr] = 13
    if has_opt: er1.sram[opt_ram] = 1
    er1._push8(0x77); er1._push8(0x88)
    er1.run(fe["ee_reset_end"], max_insns=400)
    ok_ee = ok_ee and (er1.sram[key_ram] == 0 and er1.sram[ext_gr] == 0 and ee_store[(1, 0)] == 0 and ee_store[(1, 1)] == 0)
    results.append((ok_ee, "Family B EEPROM Page1[0..2] (KEY/EXT_GR/OPT) 空白保护/保存/恢复(gr_ram钳位)/复位全闭环"))

    # 7) 16 组扩展: GR 按键全模式(TTL/M/Multi)循环 + 16 组框真机渲染 + 从灯组框调用点 + 2.4G 0xA9 全穷举
    gb_list = fe.get("gr_btns") or [fe["gr_btn"]]
    gr_safe_lim = 3 if gr_1b else 5
    ok_gr = True
    for gb in gb_list:
        cur_eg = 0
        for step in range(16):
            eg = AvrEmu(payload, stubs={gb["end"]: lambda e: "stop"})
            eg.sram[w_ram] = 4
            eg.sram[ext_gr] = cur_eg
            if not eg.run(gb["addr"], max_insns=80):
                ok_gr = False; break
            cur_eg = eg.sram[ext_gr]
            want_eg = (step + 1) & 0x0F
            want_gr = (want_eg if want_eg < gr_safe_lim else 0) + (1 if gr_1b else 0)
            if cur_eg != want_eg or eg.sram[gr_ram] != want_gr:
                ok_gr = False; break
        if not ok_gr:
            break
        if gb.get("shared_opt"):
            # 光控从灯 (w_ram==2) 必须保持原厂 1..3 循环不触碰 ext_gr
            eo = AvrEmu(payload, stubs={gb["end"]: lambda e: "stop"})
            eo.sram[w_ram] = 2; eo.sram[gr_ram] = 3; eo.sram[ext_gr] = 9
            if not eo.run(gb["addr"], max_insns=80) or eo.sram[gr_ram] != 1 or eo.sram[ext_gr] != 9:
                ok_gr = False; break
    # 全部 16 组框互异非零渲染
    gr_fbs: list[bytes] = []
    for g_idx in range(16):
        ed = AvrEmu(payload)
        ed.load_data_section(df)
        ed.regs[24] = 7; ed.regs[22] = 0x32; ed.regs[20] = g_idx + (1 if gr_1b else 0)
        if not ed.run(fe["draw_gr_fn"], max_insns=8000):
            ok_gr = False; break
        box = bytes(ed.sram[fb_addr + 6 * W + 20:fb_addr + 6 * W + 64]) + bytes(ed.sram[fb_addr + 7 * W + 20:fb_addr + 7 * W + 64])
        if not any(box):
            ok_gr = False; break
        gr_fbs.append(box)
    ok_gr = ok_gr and (len(set(gr_fbs)) == 16)
    # 1-based 机型额外确认主灯 M (r20=0) 仍正常渲染且不同于 A..F/0..9
    if gr_1b:
        edm = AvrEmu(payload); edm.load_data_section(df)
        edm.regs[24] = 7; edm.regs[22] = 0x32; edm.regs[20] = 0
        edm.run(fe["draw_gr_fn"], max_insns=8000)
        box_m = bytes(edm.sram[fb_addr + 6 * W + 20:fb_addr + 6 * W + 64]) + bytes(edm.sram[fb_addr + 7 * W + 20:fb_addr + 7 * W + 64])
        ok_gr = ok_gr and any(box_m) and (box_m not in gr_fbs)
    # 2.4G 0xA9 16 组线协议全穷举
    for g_idx in range(16):
        want_w = (g_idx + 10) & 0x0F
        for tw, exp_ok in ((want_w, True), (0x50, True), ((want_w + 1) & 0x0F, False)):
            hit_rf: list[str] = []
            erf = AvrEmu(payload, stubs={
                fe["rf_ok"]: lambda e: (hit_rf.append("ok"), "stop")[1],
                fe["rf_rej"]: lambda e: (hit_rf.append("rej"), "stop")[1],
            })
            erf.sram[ext_gr] = g_idx
            # 识别比较寄存器（rf_match 后 cp rX, rf_reg）
            erf.regs[24] = tw; erf.regs[25] = 0; erf.regs[20] = tw; erf.regs[22] = tw
            erf.run(fe["rf_entry"], max_insns=60)
            if hit_rf != (["ok"] if exp_ok else ["rej"]):
                ok_gr = False; break
        if not ok_gr: break
    results.append((ok_gr, "Family B 16 组全闭环: GR按键(0..15/安全钳位) + 16组框渲染(含M) + 2.4G 0xA9 线协议全穷举"))

    # 8) small_pwr_disp 真机帧缓冲渲染 (Slave RX & Master TX 小字: OFF, 1/1, 1.1/1, 1/256, 1/512, 1/1024)
    p256 = 0x40 if ps["is_8ev"] else 0x30
    p512 = 0x48 if ps["is_8ev"] else 0x36
    p1024 = 0x50 if ps["is_8ev"] else 0x3C
    def _render_spd(pval: int, od: int = 0) -> bytes:
        es = AvrEmu(payload)
        es.load_data_section(df)
        es.sram[ps["od11_flag"]] = od
        es.sram[ps["multi_ram"]] = 1
        es.regs[24] = 5; es.regs[22] = 0x8F; es.regs[20] = pval
        assert es.run(fe["spd_fn"], max_insns=20000), es.stop_reason
        return bytes(es.sram[fb_addr + 4 * W + 80:fb_addr + 4 * W + 152]) + bytes(es.sram[fb_addr + 5 * W + 80:fb_addr + 5 * W + 152])

    s_fbs = [_render_spd(0xFF), _render_spd(0x00, 0), _render_spd(p256), _render_spd(p512), _render_spd(p1024)]
    if use_11:
        s_fbs.append(_render_spd(0x00, 1))
    ok_spd = all(any(b) for b in s_fbs) and len(set(s_fbs)) == len(s_fbs)
    results.append((ok_spd, "Family B small_pwr_disp (主/副灯小字) 真机渲染: OFF / 1/1 / 1.1/1 / 1/256 / 1/512 / 1/1024 全互异无裁切"))

    # 9) Master TX 拨盘 UP/DN + enc_eep(1.1/1 -> 0xFE) + 9 款 is_8ev=False 的 RF 6-step 取整修复
    ok_mtx = True
    gr_dial = ps["dial_up"]["gr_ram"]
    # Master UP: 0x00 (OD=0) -> 0x00 (OD=1)
    if use_11:
        em1 = AvrEmu(payload, stubs={ps["dial_up"]["exit"]: lambda e: "stop"})
        em1.sram[gr_dial] = 1; em1.sram[ps["pwr_arr"] + 1] = 0; em1.sram[ps["od11_flag"]] = 0
        em1.run(fe["master_dial_up"]["addr"], max_insns=200)
        ok_mtx = ok_mtx and (em1.sram[ps["pwr_arr"] + 1] == 0 and em1.sram[ps["od11_flag"]] == 1)
        # enc_eep(0x00, OD=1) -> 0xFE
        ee1 = AvrEmu(payload); ee1.sram[ps["od11_flag"]] = 1; ee1.regs[24] = 0
        ok_mtx = ok_mtx and ee1.run(ps["enc_eep"]["start"], max_insns=100) and ee1.regs[24] == 0xFE
    if use_1024:
        # Master DN from oem_max -> p1024
        em2 = AvrEmu(payload, stubs={ps["dial_dn"]["exit"]: lambda e: "stop"})
        em2.sram[gr_dial] = 1; em2.sram[ps["pwr_arr"] + 1] = p512
        for _ in range(3):
            em2.run(fe["master_dial_dn"]["addr"], max_insns=200)
        ok_mtx = ok_mtx and (em2.sram[ps["pwr_arr"] + 1] == p1024)
    # 9 款 is_8ev=False 2.4G RF disp_arr 6-step 向上取整修复验证
    if fe.get("rf_disp_round"):
        ri = fe["rf_disp_round"]
        for p_in, want_d in ((0x00, 0x00), (0x02, 0x06), (0x06, 0x06), (0x30, 0x30), (0x32, 0x36), (0x36, 0x36), (0x3C, 0x3C)):
            er = AvrEmu(payload, stubs={ri["exit"]: lambda e: "stop"})
            er.regs[24] = p_in
            er._set16(ri["idx_reg"], 1)
            if not er.run(ri["addr"], max_insns=100) or er.sram[ps["disp_arr"] + 1] != want_d:
                ok_mtx = False; break
    results.append((ok_mtx, "Family B Master TX 拨盘 + enc_eep(1.1/1=0xFE) + 2.4G RF disp_arr 6-step 精确取整"))

    # 10) 组 FEC 拨盘 UP/DN 算术压缩 0..255 全输入与原厂 100% 位精确等价
    if fe.get("fec_up_cave") and fe.get("fec_dn_cave"):
        ok_fec = True
        for fc in (fe["fec_up_cave"], fe["fec_dn_cave"]):
            s0, ex = fc["start"], fc["exit"]
            w_subi = struct.unpack_from("<H", orig_payload, s0 - 6)[0]
            w_sbci = struct.unpack_from("<H", orig_payload, s0 - 4)[0]
            k0 = ((w_subi & 0x0F00) >> 4) | (w_subi & 0x0F)
            k1 = ((w_sbci & 0x0F00) >> 4) | (w_sbci & 0x0F)
            z_addr = ((0x10000 - ((k1 << 8) | k0)) + 1) & 0xFFFF
            ep = AvrEmu(payload)
            eo = AvrEmu(orig_payload)
            for v in range(256):
                for em in (ep, eo):
                    em.regs[:] = [0] * 32
                    em.regs[24] = 1
                    em.regs[30] = z_addr & 0xFF
                    em.regs[31] = (z_addr >> 8) & 0xFF
                    em.regs[18] = v
                    em.sram[z_addr] = 0xAA
                if not (ep.run(s0, max_insns=120, sentinel=ex) and eo.run(s0, max_insns=120, sentinel=ex)):
                    ok_fec = False; break
                if ep.sram[z_addr] != eo.sram[z_addr]:
                    ok_fec = False; break
            if not ok_fec:
                break
        results.append((ok_fec, "Family B 组 FEC 拨盘 UP/DN (512/512 输入) 与原厂 100% 位精确等价"))


def _verify_flash_ext(
    spec: dict,
    payload: bytes,
    orig_payload: bytes,
    key: int,
    opts: dict,
    results: list[tuple[bool, str]],
) -> None:
    """用 AvrEmu 真机码验证闪光灯 flash_ext（AD600/M 与 Family B 12 型号全扩展）。"""
    fe = spec.get("flash_ext")
    if not fe:
        return
    if fe["kind"] == "famb":
        _verify_famb_ext(spec, payload, orig_payload, key, opts, results)
        return
    if fe["kind"] != "ad600":
        return
    ps = spec["power_spec"]
    ar = spec.get("ar_ext")
    use_ar = bool(opts.get("anti_replay", True)) and bool(ar)
    df = ps["df"]
    W, H = 128, 64
    fb_addr = ps["fb_addr"]
    fb_sz = W * H // 8
    n_orig = fe["cfn_count_orig"]
    cfn_sel = fe["cfn_sel_ram"]
    key_ram = fe["key_ram"]
    ext_gr = fe["ext_gr_ram"]
    gr_ram = ps["dial_up"]["gr_ram"]

    # 1) __do_clear_bss 清零全部扩展字节（OD11, LAST_M_PWR, KEY_RAM, EXT_GR + 抗重放 SRAM）
    bc = ps["bss_cpi"]["addr"]
    od_flag = ps["od11_flag"]
    bss_ext = ar["bss_total_ext"] if (use_ar and ar and ar.get("bss_total_ext")) else 4
    eb = AvrEmu(payload)
    for a in range(od_flag, od_flag + bss_ext):
        eb.sram[a] = 0xA5
    eb.regs[1] = 0
    eb.regs[18] = ((od_flag + bss_ext) >> 8) & 0xFF
    eb.regs[26] = od_flag & 0xFF
    eb.regs[27] = (od_flag >> 8) & 0xFF
    eb.stubs[bc + 6] = lambda e: "stop"
    ok_b = eb.run(bc - 2, max_insns=bss_ext * 6 + 20)
    ok_bss4 = ok_b and all(eb.sram[a] == 0 for a in range(od_flag, od_flag + bss_ext))
    results.append((
        ok_bss4,
        "AD600 __do_clear_bss +%dB 清零 OD11/LAST/KEY(0x%04X)/EXT_GR(0x%04X)%s"
        % (bss_ext, key_ram, ext_gr, "/AR_SRAM" if use_ar else ""),
    ))

    # 2) Ver 9.1.2 与 C.Fn SLAVE->RX 与独立 KEY 菜单真实帧缓冲渲染
    def _render_cfn(img: bytes, sel: int, kval: int) -> bytes:
        ec = AvrEmu(img)
        ec.load_data_section(df)
        ec.sram[cfn_sel] = sel
        ec.sram[key_ram] = kval
        assert ec.run(fe["cfn_disp_entry"], max_insns=60000), ec.stop_reason
        return bytes(ec.sram[fb_addr:fb_addr + fb_sz])

    fb_p0_orig = _render_cfn(orig_payload, 1, 0)
    fb_p0_pat = _render_cfn(payload, 1, 0)
    # 头部 page 7: Ver 9.1.2 区域 x=6..46 非零且与原厂 Ver 2.6/1.9 互异
    ver_pat = fb_p0_pat[7 * W + 6:7 * W + 48]
    ver_orig = fb_p0_orig[7 * W + 6:7 * W + 48]
    ok_ver = any(ver_pat) and ver_pat != ver_orig and any(fb_p0_pat[7 * W + 6:7 * W + 12])
    results.append((ok_ver, "AD600 C.Fn 头部版本真机帧缓冲渲染: Ver 9.1.2 无裁切且与原厂互异"))

    # SLAVE -> RX: page 3 'R'占 0x72..0x6E, 'X'占 0x6B..0x67 (X 递减), 旧 'AVE' 区间 0x5A..0x66 必须 0 残留
    fb_sel0_pat = _render_cfn(payload, 0, 0)
    rx_fg = fb_sel0_pat[3 * W + 0x67:3 * W + 0x73]
    slave_tail = fb_sel0_pat[3 * W + 0x5A:3 * W + 0x67]
    ok_rx = any(rx_fg) and not any(slave_tail) and (fb_p0_pat != fb_p0_orig)
    results.append((ok_rx, "AD600 C.Fn SLAVE -> RX 真机帧缓冲渲染 (RX 非零，旧 'AVE' 列 0 残留)"))

    # C.Fn 独立 KEY 项渲染：OFF vs ON (vs AR) 非零互异，左侧 KEY 标签非零
    fb_k_off = _render_cfn(payload, n_orig, 0)
    fb_k_on = _render_cfn(payload, n_orig, 1)
    key_pg = 5 if fe["cfn_disp_mode"] == "page4" else 1
    ok_kdisp = any(fb_k_off[key_pg * W + 0x66:key_pg * W + 0x77]) and (fb_k_off != fb_k_on)
    if use_ar:
        fb_k_ar = _render_cfn(payload, n_orig, 2)
        ok_kdisp = ok_kdisp and (fb_k_ar != fb_k_off) and (fb_k_ar != fb_k_on)
    if fe["cfn_disp_mode"] == "p3_row2":
        fb_rst = _render_cfn(payload, n_orig - 1, 0)
        ok_kdisp = ok_kdisp and any(fb_rst[1 * W + 0x66:1 * W + 0x77]) and (fb_rst != fb_k_off)
    results.append((
        ok_kdisp,
        "AD600 C.Fn 新增独立 KEY 项 (idx=%d) 真机帧缓冲渲染: KEY 标签 + %s 互异"
        % (n_orig, "OFF/ON/AR" if use_ar else "OFF/ON"),
    ))

    # 3) C.Fn KEY UP/DN 切换 + 即时重设 SYNC + 原厂无线 ID 门完整保留
    sync_calls: list[tuple[int, int]] = []
    ek = AvrEmu(payload, stubs={
        spec["sync_fn"]: lambda e: sync_calls.append((e.sram[key_ram], e.regs[24])),
        fe["cfn_val_up_exit"]: lambda e: "stop",
        fe["cfn_val_dn_exit"]: lambda e: "stop",
    })
    ek.sram[cfn_sel] = n_orig
    ek.sram[spec["id_addr"]] = 37
    ek.sram[key_ram] = 0
    if use_ar:
        seq_u = []
        for _ in range(3):
            ek.run(fe["cfn_val_up"], max_insns=200)
            seq_u.append(ek.sram[key_ram])
        ok_kval = (seq_u == [1, 2, 0] and sync_calls == [(1, 37), (2, 37), (0, 37)])
        sync_calls.clear()
        seq_d = []
        for _ in range(3):
            ek.run(fe["cfn_val_dn"], max_insns=200)
            seq_d.append(ek.sram[key_ram])
        ok_kval = ok_kval and (seq_d == [2, 1, 0] and sync_calls == [(2, 37), (1, 37), (0, 37)])
    else:
        ek.run(fe["cfn_val_up"], max_insns=200)
        ok_kval = (ek.sram[key_ram] == 1 and sync_calls == [(1, 37)])
        sync_calls.clear()
        ek.run(fe["cfn_val_dn"], max_insns=200)
        ok_kval = ok_kval and (ek.sram[key_ram] == 0 and sync_calls == [(0, 37)])
    # 原厂无线 ID 门仍有效
    id_hit: list[int] = []
    eid = AvrEmu(payload, stubs={
        spec["sync_fn"]: lambda e: (id_hit.append(e.regs[24]), "stop")[1],
        fe["id_gate_ret"]: lambda e: "stop",
    })
    eid.sram[spec["id_addr"]] = 37
    eid.regs[24] = spec["id_idx"]
    eid.run(fe["id_gate_start"], max_insns=30)
    ok_kval = ok_kval and (id_hit == [37])
    results.append((
        ok_kval,
        "AD600 C.Fn KEY 改值即时 SYNC(%s) + 原厂无线 ID(00..99)门完整保留"
        % ("OFF/ON/AR" if use_ar else "OFF/ON"),
    ))

    # 4) EEPROM Page 1[0]=KEY, Page 1[1]=EXT_GR 开机加载 / 保存 / 断电恢复 / 出厂复位全闭环
    ee_store = {(1, 0): 0xFF, (1, 1): 0xFF}
    def _ee_rd(e: AvrEmu):
        e.regs[24] = ee_store.get((e.regs[24], e.regs[22]), 0xFF)
    def _ee_wr(e: AvrEmu):
        ee_store[(e.regs[24], e.regs[22])] = e.regs[20]
    save_k = 2 if use_ar else 1
    # 空白 EEPROM -> KEY=0, EXT_GR 继承原厂 gr_ram(3)
    el1 = AvrEmu(payload, stubs={fe["ee_rd_fn"]: _ee_rd, fe["ee_load_end"] + 4: lambda e: "stop"})
    el1.sram[gr_ram] = 3; el1.sram[key_ram] = 1
    el1._push8(0x11); el1._push8(0x22)
    el1.run(fe["ee_load_end"], max_insns=200)
    ok_ee = (el1.sram[key_ram] == 0 and el1.sram[ext_gr] == 3 and el1.regs[29] == 0x22 and el1.regs[28] == 0x11)
    # 保存 KEY=save_k, EXT_GR=14 ('7')
    es1 = AvrEmu(payload, stubs={fe["ee_rd_fn"]: _ee_rd, fe["ee_wr_fn"]: _ee_wr, fe["ee_save_end"] + 4: lambda e: "stop"})
    es1.sram[key_ram] = save_k; es1.sram[ext_gr] = 14
    es1._push8(0x33); es1._push8(0x44)
    es1.run(fe["ee_save_end"], max_insns=300)
    ok_ee = ok_ee and (ee_store[(1, 0)] == save_k and ee_store[(1, 1)] == 14 and es1.regs[29] == 0x44 and es1.regs[28] == 0x33)
    # 断电重启加载 -> KEY=save_k, EXT_GR=14, gr_ram 安全钳位为 1 (<=5)
    el2 = AvrEmu(payload, stubs={fe["ee_rd_fn"]: _ee_rd, fe["ee_load_end"] + 4: lambda e: "stop"})
    el2.sram[gr_ram] = 5
    el2._push8(0x55); el2._push8(0x66)
    el2.run(fe["ee_load_end"], max_insns=200)
    ok_ee = ok_ee and (el2.sram[key_ram] == save_k and el2.sram[ext_gr] == 14 and el2.sram[gr_ram] == 1)
    # 出厂复位 -> KEY=0, EXT_GR=1, EEPROM=(0, 1)
    er1 = AvrEmu(payload, stubs={fe["ee_rd_fn"]: _ee_rd, fe["ee_wr_fn"]: _ee_wr, fe["ee_reset_end"] + 4: lambda e: "stop"})
    er1.sram[key_ram] = save_k; er1.sram[ext_gr] = 14
    er1._push8(0x77); er1._push8(0x88)
    er1.run(fe["ee_reset_end"], max_insns=300)
    ok_ee = ok_ee and (er1.sram[key_ram] == 0 and er1.sram[ext_gr] == 1 and ee_store[(1, 0)] == 0 and ee_store[(1, 1)] == 1)
    results.append((ok_ee, "AD600 EEPROM Page1[0]=KEY/[1]=EXT_GR 空白保护/保存/恢复(gr_ram<=5)/复位全闭环"))

    # 5) GR 按键 16 组循环（无线 1..16->1 且 gr_ram 全程 <=5；光控保持 1..3）
    ok_grbtn = True
    cur_eg = 1
    for step in range(16):
        eg = AvrEmu(payload)
        eg.sram[fe["wireless_ram"]] = 1
        eg.sram[ext_gr] = cur_eg
        eg.sram[gr_ram] = cur_eg if cur_eg <= 5 else 1
        if not eg.run(fe["gr_btn_addr"], max_insns=80):
            ok_grbtn = False
            break
        cur_eg = eg.sram[ext_gr]
        want_eg = (step + 1) % 16 + 1
        want_gr = want_eg if want_eg <= 5 else 1
        if cur_eg != want_eg or eg.sram[gr_ram] != want_gr:
            ok_grbtn = False
            break
    # 光控模式 (wireless_ram=2): 1->2->3->1
    cur_og = 1
    for want_og in (2, 3, 1):
        eg = AvrEmu(payload)
        eg.sram[fe["wireless_ram"]] = 2
        eg.sram[gr_ram] = cur_og
        if not eg.run(fe["gr_btn_addr"], max_insns=80) or eg.sram[gr_ram] != want_og:
            ok_grbtn = False
            break
        cur_og = eg.sram[gr_ram]
    results.append((ok_grbtn, "AD600 GR 按键 16 组循环 (无线 1..16 且 gr_ram<=5 零越界 + 光控 1..3 原厂不变)"))

    # 6) 全部 16 组组框 (A..F, 0..9) 真机帧缓冲渲染（16 个互异非零点阵）
    gr_fbs: list[bytes] = []
    ok_grdisp = True
    for g in range(1, 17):
        ed = AvrEmu(payload)
        ed.load_data_section(df)
        ed.regs[24] = 5
        ed.regs[22] = 0x7A
        ed.regs[20] = g
        if not ed.run(fe["draw_gr_fn"], max_insns=5000):
            ok_grdisp = False
            break
        box = bytes(ed.sram[fb_addr + 4 * W + 110:fb_addr + 4 * W + 128]) + bytes(ed.sram[fb_addr + 5 * W + 110:fb_addr + 5 * W + 128])
        if not any(box):
            ok_grdisp = False
            break
        gr_fbs.append(box)
    ok_grdisp = ok_grdisp and len(set(gr_fbs)) == 16
    results.append((ok_grdisp, "AD600 16 组组框 (A..F, 0..9) 真机帧缓冲渲染: 全部 16 个互异非零图案"))

    # 7) 2.4G 0xA9 16 组线协议匹配 (A..F=0x0A..0x0F, 0..9=0x00..0x09, ALL=0x50)
    ok_rf = True
    for g in range(1, 17):
        want_wire = (g + 9) & 0x0F
        for test_wire, expect_ok in ((want_wire, True), (0x50, True), ((want_wire + 1) & 0x0F, False)):
            hit_rf: list[str] = []
            erf = AvrEmu(payload, stubs={
                fe["rf_ok"]: lambda e: (hit_rf.append("ok"), "stop")[1],
                fe["rf_rej"]: lambda e: (hit_rf.append("rej"), "stop")[1],
            })
            erf.sram[ext_gr] = g
            erf.regs[24] = test_wire
            erf.run(fe["rf_entry"], max_insns=60)
            if hit_rf != (["ok"] if expect_ok else ["rej"]):
                ok_rf = False
                break
        if not ok_rf:
            break
    results.append((ok_rf, "AD600 2.4G 0xA9 16 组线协议全穷举 (A..F=0x0A..0x0F, 0..9=0x00..0x09, ALL=0x50)"))

    # 8) AD600 算术压缩洞 (Multi UP/DN + FEC UP/DN + CC2500 47 寄存器初始化 + 22 档查表) 全输入与原厂 100% 位精确等价
    if fe.get("cc_init_cave") and fe.get("idx2pwr_cave"):
        ok_cc = True
        # Multi UP/DN (512 cases)
        for mc in (fe["multi_up_cave"], fe["multi_dn_cave"]):
            s0, ex = mc["start"], mc["exit"]
            w_subi = struct.unpack_from("<H", orig_payload, s0 - 6)[0]
            w_sbci = struct.unpack_from("<H", orig_payload, s0 - 4)[0]
            k0 = ((w_subi & 0x0F00) >> 4) | (w_subi & 0x0F)
            k1 = ((w_sbci & 0x0F00) >> 4) | (w_sbci & 0x0F)
            z_addr = ((0x10000 - ((k1 << 8) | k0)) + 1) & 0xFFFF
            ep = AvrEmu(payload); eo = AvrEmu(orig_payload)
            for v in range(256):
                for em in (ep, eo):
                    em.regs[:] = [0] * 32; em.regs[24] = 1
                    em.regs[30] = z_addr & 0xFF; em.regs[31] = (z_addr >> 8) & 0xFF
                    em.regs[18] = v; em.sram[z_addr] = 0xAA
                if not (ep.run(s0, max_insns=100, sentinel=ex) and eo.run(s0, max_insns=100, sentinel=ex)) or ep.sram[z_addr] != eo.sram[z_addr]:
                    ok_cc = False; break
        # FEC RAM UP/DN (512 cases)
        for fc in (fe["fec_ram_up_cave"], fe["fec_ram_dn_cave"]):
            s0, ex, ram = fc["start"], fc["exit"], fc["ram"]
            ep = AvrEmu(payload); eo = AvrEmu(orig_payload)
            for v in range(256):
                for em in (ep, eo):
                    em.regs[:] = [0] * 32; em.regs[24] = v; em.sram[ram] = 0xAA
                if not (ep.run(s0, max_insns=100, sentinel=ex) and eo.run(s0, max_insns=100, sentinel=ex)) or ep.sram[ram] != eo.sram[ram]:
                    ok_cc = False; break
        # CC2500 47-reg init order & values exact match
        ci = fe["cc_init_cave"]
        log_p: list[tuple[int, int]] = []
        log_o: list[tuple[int, int]] = []
        ep = AvrEmu(payload, stubs={spec["write_reg_fn"]: lambda e: log_p.append((e.regs[24], e.regs[22]))})
        eo = AvrEmu(orig_payload, stubs={spec["write_reg_fn"]: lambda e: log_o.append((e.regs[24], e.regs[22]))})
        if not (ep.run(ci["start"], max_insns=3000, sentinel=ci["end"]) and eo.run(ci["start"], max_insns=3000, sentinel=ci["end"])) or log_p != log_o or len(log_p) != 47:
            ok_cc = False
        # idx2pwr 22 entries exact match
        ix = fe["idx2pwr_cave"]
        ep = AvrEmu(payload); eo = AvrEmu(orig_payload)
        for idx in range(22):
            for em in (ep, eo):
                em.regs[:] = [0] * 32; em.regs[30] = idx; em.sram[ix["ram"]] = 0xAA
            if not (ep.run(ix["start"], max_insns=60, sentinel=ix["exit"]) and eo.run(ix["start"], max_insns=60, sentinel=ix["exit"])) or ep.sram[ix["ram"]] != eo.sram[ix["ram"]]:
                ok_cc = False; break
        results.append((ok_cc, "AD600 压缩洞全等价验证: Multi(512)+FEC(512)+CC2500初始化(47寄存器)+22档查表 100% 位精确"))


def verify_spec(
    spec: dict,
    device_info: dict,
    patched: bytes,
    key: int,
    options: dict | None = None,
) -> list[tuple[bool, str]]:
    """全链路离线验证：.fri 容器 + 静态字节/差异审计 + AvrEmu 真机码执行。"""
    key = common.validate_key(key)
    opts = common.normalize_options(device_info, options)
    results: list[tuple[bool, str]] = []

    # 1) .fri 容器长度、合法性、MD5、型号与架构标志
    results.append((
        len(patched) == spec["fri_size"],
        ".fri 容器长度 %d 字节（应为 %d，原位同长）" % (len(patched), spec["fri_size"]),
    ))
    finfo = fri.verify_fri(patched)
    results.append((
        finfo["ok"] and finfo["model"] == spec["fri_model"] and finfo["arch_flag"] == spec["arch_flag"],
        ".fri 容器合法：model=%r arch_flag=%d payload=%d B MD5=%s%s"
        % (finfo["model"], finfo["arch_flag"], finfo["payload_size"], finfo["md5"],
           "" if finfo["ok"] else " error=%s" % finfo["error"]),
    ))
    if not finfo["ok"]:
        return results

    payload = fri.unpack_fri(patched)["payload"]
    results.append((
        len(payload) == spec["payload_size"],
        "展开 AVR 镜像长度 %d 字节（应为 %d）" % (len(payload), spec["payload_size"]),
    ))
    if len(payload) != spec["payload_size"]:
        return results

    # 2) 全部补丁点字节精确核对
    patches = _collect_payload_patches(spec, key, opts)
    all_match = True
    for addr, _orig_b, new_b, desc in patches:
        got = bytes(payload[addr:addr + len(new_b)])
        ok = (got == new_b)
        all_match = all_match and ok
        if not ok:
            results.append((False, "补丁点 0x%05X 不符（%s）：期望 %s 实际 %s"
                            % (addr, desc, new_b.hex(" "), got.hex(" "))))
    results.append((
        all_match,
        "全部 %d 处原位补丁点字节与期望完全一致（sync_fn 0x%05X..0x%05X 不越界）"
        % (len(patches), spec["sync_fn"], spec["sync_end"] - 1),
    ))

    # 3) 与原厂差异集合严格受控（补丁点之外 0 字节改动）
    orig_payload = _unpatch_payload(spec, payload, key, opts)
    actual_diffs = {i for i in range(len(payload)) if payload[i] != orig_payload[i]}
    expect_diffs = _expected_diff_offsets(spec, key, opts)
    outside = actual_diffs - expect_diffs
    results.append((
        actual_diffs == expect_diffs and not outside,
        "镜像差异审计：共改 %d 字节（期望 %d 字节，越界 %d 字节）"
        % (len(actual_diffs), len(expect_diffs), len(outside)),
    ))

    # 4) AvrEmu 真机码执行 —— 补丁版 KEY-ON / KEY-OFF
    key_on = spec["key_on_val"]
    use_ar_sync = bool(spec.get("ar_ext")) and bool(opts.get("anti_replay", True))
    results.append((
        True,
        "AvrEmu ATxmega AVR 真机码测试：SYNC_FN=0x%05X，FLAG=0x%04X (ON=%d%s)，ROM __udivmodhi4=0x%05X"
        % (spec["sync_fn"], spec["flag_addr"], key_on, ", AR=2" if use_ar_sync else "", spec["div_fn"]),
    ))

    def _run_sync_check(img: bytes, ident: int, flag: int) -> dict:
        if not use_ar_sync or img is orig_payload:
            return _emu_run_sync(spec, img, ident, flag)
        # ar_sync_hook 会顺序写 SYNC1(4), SYNC0(5), PKTCTRL0(8), MDMCFG1(0x13), [PKTLEN(6)], 再调 set_ch
        calls: list[tuple] = []
        emu = AvrEmu(img, stubs={
            spec["write_reg_fn"]: lambda e: calls.append(("wreg", e.regs[24], e.regs[22])),
            spec["ar_ext"]["set_ch_addr"]: lambda e: None,
        })
        emu.sram[spec["flag_addr"]] = flag & 0xFF
        emu.regs[1] = 0
        emu.regs[24] = ident & 0xFF
        emu.regs[28] = 0x5A
        ok = emu.run(spec["sync_fn"], max_insns=2000)
        return {"ok": ok and emu.regs[28] == 0x5A and emu.regs[1] == 0, "calls": calls[:2], "reason": emu.stop_reason}

    # 4a) KEY-ON：ID∈(0,1,5,37,99) 分别派生 KEY ^ (ID & 0x7F) 且互不相同
    test_ids = (0, 1, 5, 37, 99)
    on_syncs: list[int] = []
    for ident in test_ids:
        r = _run_sync_check(payload, ident, key_on)
        want_sync = common.private_sync(key, ident)
        on_syncs.append(want_sync)
        want = [("wreg", 4, want_sync >> 8), ("wreg", 5, want_sync & 0xFF)]
        ok = r["ok"] and r["calls"] == want and want_sync != common.ID_NUMERATOR // (ident + 1)
        results.append((
            ok,
            "KEY-ON (flag=%d ID=%-2d): SYNC=0x%04X (KEY^ID) | %s%s"
            % (key_on, ident, want_sync, _fmt_calls(r["calls"]),
               "" if ok else " [FAIL reason=%s want=%s]" % (r["reason"], _fmt_calls(want))),
        ))
    results.append((
        len(set(on_syncs)) == len(test_ids),
        "KEY-ON ID∈%r 派生同步字两两互异: %s"
        % (test_ids, ", ".join("0x%04X" % x for x in on_syncs)),
    ))

    # 4b) KEY-OFF：非 key_on_val (且排除 AR=2) 均走真实 ROM __udivmodhi4 得到 50024 // (ID + 1)
    off_vals = [v for v in range(spec.get("flag_max", 1) + 1) if v != key_on and not (use_ar_sync and v == 2)]
    for flag in off_vals:
        for ident in (0, 1, 5, 37, 99):
            r = _run_sync_check(payload, ident, flag)
            exp = common.ID_NUMERATOR // (ident + 1)
            want = [("wreg", 4, exp >> 8), ("wreg", 5, exp & 0xFF)]
            ok = r["ok"] and r["calls"] == want
            results.append((
                ok,
                "KEY-OFF (flag=%d ID=%-2d): SYNC=0x%04X | %s%s"
                % (flag, ident, exp, _fmt_calls(r["calls"]),
                   "" if ok else " [FAIL reason=%s want=%s]" % (r["reason"], _fmt_calls(want))),
            ))

    # 4c) 原厂自证：还原后执行原厂 rf_set_id + ROM __udivmodhi4
    for ident in (0, 1, 37, 99):
        r = _emu_run_sync(spec, orig_payload, ident, 0)
        exp = common.ID_NUMERATOR // (ident + 1)
        want = [
            ("wreg", 4, exp >> 8), ("wreg", 5, exp & 0xFF),
            ("delay", 20, None), ("cmd", 0x33, None), ("delay", 1000, None),
        ]
        ok = r["ok"] and r["calls"] == want
        results.append((
            ok,
            "原厂自证 (ID=%-2d): SYNC=0x%04X | %s%s"
            % (ident, exp, _fmt_calls(r["calls"]),
               "" if ok else " [FAIL reason=%s]" % r["reason"]),
        ))

    # 5) 开关附加链路执行测试（C.Fn 门与读者屏蔽 / X1R 代码洞全流程）
    if spec["mode"] == "cfn":
        # 5a) 读者屏蔽执行验证
        for m in spec["masks"]:
            if m["kind"] == "reader":
                emu = AvrEmu(payload)
                emu.sram[spec["flag_addr"]] = key_on
                emu.regs[24] = 0xAA
                # 只执行这 4 字节（2 条指令：ldi r24, mask_val; nop）
                ok = emu.run(m["addr"], max_insns=2)
                # max_insns=2 stops normally after 2 insns -> check regs[24]
                ok = emu.insns == 2 and emu.regs[24] == spec["mask_val"]
                results.append((
                    ok,
                    "读者屏蔽执行 @0x%05X (RAM[FLAG]=%d -> r24=%d，期望 %d)"
                    % (m["addr"], key_on, emu.regs[24], spec["mask_val"]),
                ))
        # 5b) C.Fn 即时生效门执行验证
        for idx, g in enumerate(spec["gates"]):
            reg = g.get("reg", 24)
            test_items = [spec["flag_idx"], spec["id_idx"]]
            if "alt_item" in g:
                test_items.append(g["alt_item"])
            for item in test_items:
                hit: list[str] = []
                stubs = {spec["sync_fn"]: lambda e: (hit.append("sync:%d" % e.regs[24]), "stop")[1]}
                if "alt_target" in g:
                    stubs[g["alt_target"]] = lambda e: (hit.append("alt"), "stop")[1]
                if "ret_target" in g:
                    stubs[g["ret_target"]] = lambda e: (hit.append("ret"), "stop")[1]
                emu = AvrEmu(payload, stubs=stubs)
                emu.sram[spec["id_addr"]] = 37
                emu.regs[reg] = item
                emu.run(g["check_start"], max_insns=20)
                expect_hit = ["alt"] if ("alt_item" in g and item == g["alt_item"]) else ["sync:37"]
                ok = hit == expect_hit
                results.append((
                    ok,
                    "C.Fn 即时生效门 #%d @0x%05X: item=%d -> %s（期望 %s）"
                    % (idx + 1, g["check_start"], item, hit, expect_hit),
                ))
        # 5c) 14 台 G1 闪光灯增强特性（1/1024 + 1.1/1 途径A + 主屏 [KEY]/[AR]/[ATK] + flash_ext + anti_replay）
        if spec.get("power_spec"):
            _verify_flash_power_and_ui(spec, payload, orig_payload, opts, results)
        if spec.get("flash_ext"):
            _verify_flash_ext(spec, payload, orig_payload, key, opts, results)
        if spec.get("ar_ext"):
            _verify_avr_anti_replay(spec, payload, key, opts, results)
        # 5d) 3 台 X1T 引闪器扩展（独立 C.Fn KEY/GR + 16 组 + 版本 9.1 + EEPROM + 压缩洞等价）AvrEmu 全链路验证
        if spec.get("x1t_ext"):
            _verify_x1t_ext(spec, payload, orig_payload, key, opts, results)
    else:
        # X1R 全链路验证：__do_clear_bss / boot EEPROM[6] / CH+GR 组合键切换 / dup_reset 去重 / 物理层抗重放
        use_ar_x1r = bool(spec.get("ar_ext")) and bool(opts.get("anti_replay", True))
        _cave_blob, boot_load_addr, btn_combo_addr = build_x1r_cave(spec, use_ar=use_ar_x1r)

        # 5a) __do_clear_bss 覆盖 KEY_FLAG_ADDR（验证从 flag_addr-2 起跑循环清零）
        emu_bss = AvrEmu(payload)
        emu_bss.sram[spec["flag_addr"]] = 0xA5
        emu_bss.regs[1] = 0
        emu_bss.regs[18] = spec["flag_addr"] >> 8
        emu_bss.regs[26] = spec["flag_addr"] & 0xFF
        emu_bss.regs[27] = spec["flag_addr"] >> 8
        # 从 st X+, r1 (bss_cpi_addr - 2) 起跑，在 bss_cpi_addr + 6 处停
        emu_bss.stubs[spec["bss_cpi_addr"] + 6] = lambda e: "stop"
        emu_bss.run(spec["bss_cpi_addr"] - 2, max_insns=30)
        ok_bss = emu_bss.sram[spec["flag_addr"]] == 0
        results.append((
            ok_bss,
            "X1R __do_clear_bss 清零 KEY_FLAG(0x%04X)：0xA5 -> 0x%02X（期望 0x00）"
            % (spec["flag_addr"], emu_bss.sram[spec["flag_addr"]]),
        ))

        # 5b) 开机 EEPROM[6] 加载（AR 模式放行 0/1/2；普通模式放行 0/1）
        boot_cases = ((0xFF, 0), (0x00, 0), (0x01, 1), (0x02, 2), (0x03, 0)) if use_ar_x1r else ((0xFF, 0), (0x00, 0), (0x01, 1))
        for eep_val, exp_flag in boot_cases:
            reads: list[tuple[int, int]] = []
            def _mk_rd(v):
                def _rd(e: AvrEmu):
                    reads.append((e.regs[24], e.regs[22]))
                    e.regs[24] = v
                return _rd
            emu_b = AvrEmu(payload, stubs={spec["eep_read_fn"]: _mk_rd(eep_val)})
            emu_b.sram[spec["flag_addr"]] = 0x55
            ok_run = emu_b.run(spec["eep_load_ret1"], max_insns=50)
            ok = ok_run and reads == [(0, 6)] and emu_b.sram[spec["flag_addr"]] == exp_flag
            results.append((
                ok,
                "X1R 开机加载 EEPROM[6]=0x%02X -> RAM[KEY_FLAG]=%d（期望 %d）"
                % (eep_val, emu_b.sram[spec["flag_addr"]], exp_flag),
            ))

        # 5c) 运行期按键分发：CH+GR(0x0C) 切换（AR 三态 0->1->2->0；普通双态 0->1->0）+ 非目标组合键(0x0A)忽略
        btn_cases = (
            (
                (0, 0x0C, 1, common.private_sync(key, 37)),
                (1, 0x0C, 2, common.private_sync(key, 37)),
                (2, 0x0C, 0, common.ID_NUMERATOR // 38),
                (0, 0x0A, 0, None),
            )
            if use_ar_x1r else
            (
                (0, 0x0C, 1, common.private_sync(key, 37)),
                (1, 0x0C, 0, common.ID_NUMERATOR // 38),
                (0, 0x0A, 0, None),
            )
        )
        for init_flag, btn, exp_flag, exp_sync in btn_cases:
            ev: dict[str, Any] = {"eep_wr": [], "wreg": [], "bl": 0, "set_ch": 0}
            def _wr(e: AvrEmu):
                ev["eep_wr"].append((e.regs[24], e.regs[22], e.regs[20]))
            def _wreg(e: AvrEmu):
                ev["wreg"].append((e.regs[24], e.regs[22]))
            def _bl(e: AvrEmu):
                ev["bl"] += 1
            stubs_k = {
                spec["eep_write_fn"]: _wr,
                spec["write_reg_fn"]: _wreg,
                spec["bl_on_fn"]: _bl,
            }
            if use_ar_x1r:
                def _sc(e: AvrEmu):
                    ev["set_ch"] += 1
                stubs_k[spec["ar_ext"]["set_ch_addr"]] = _sc
            emu_k = AvrEmu(payload, stubs=stubs_k)
            emu_k.sram[spec["flag_addr"]] = init_flag
            emu_k.sram[spec["id_addr"]] = 37
            emu_k.regs[1] = 0
            emu_k.regs[28] = btn
            emu_k._push8(0x77)  # 模拟按钮函数入口的 push r28（btn_exit 执行 pop r28; ret）
            ok_run = emu_k.run(spec["btn_disp"], max_insns=2000)
            if exp_sync is None:
                ok = (ok_run and emu_k.sram[spec["flag_addr"]] == exp_flag
                      and not ev["eep_wr"] and not ev["wreg"] and ev["bl"] == 0
                      and emu_k.sram[spec["bl_flag_addr"]] == 0
                      and emu_k.regs[28] == 0x77)
            else:
                want_wreg = [(4, exp_sync >> 8), (5, exp_sync & 0xFF)]
                if use_ar_x1r:
                    want_wreg += [(8, 0x40 if exp_flag == 2 else 0x00), (0x13, 0x42 if exp_flag == 2 else 0x22)]
                ok = (ok_run and emu_k.sram[spec["flag_addr"]] == exp_flag
                      and ev["eep_wr"] == [(0, 6, exp_flag)]
                      and ev["wreg"] == want_wreg
                      and (not use_ar_x1r or ev["set_ch"] == 1)
                      and ev["bl"] == 1
                      and emu_k.sram[spec["bl_flag_addr"]] == 1
                      and emu_k.regs[28] == 0x77)
            results.append((
                ok,
                "X1R 按键分发 btn=0x%02X (flag %d->%d): eep_wr=%s wreg=%s bl=%d bl_flag=%d"
                % (btn, init_flag, emu_k.sram[spec["flag_addr"]], ev["eep_wr"], ev["wreg"],
                   ev["bl"], emu_k.sram[spec["bl_flag_addr"]]),
            ))

        # 5d) 去重后的 dup_reset 正确跳至 orig_reset
        hit_orig: list[bool] = []
        emu_d = AvrEmu(payload, stubs={spec["orig_reset"]: lambda e: (hit_orig.append(True), "stop")[1]})
        emu_d.run(spec["dup_reset"], max_insns=5)
        results.append((
            hit_orig == [True],
            "X1R dup_reset @0x%05X -> rjmp orig_reset @0x%05X（原厂重置逻辑保持不变）"
            % (spec["dup_reset"], spec["orig_reset"]),
        ))

        # 5e) X1R 扩展验证：版本 U91 (9.1) / 16 组 (A..F,0..9) 显示+循环+EEPROM+RF / ID(00..99) + TEST 即时生效
        xe = spec.get("x1r_ext")
        if xe:
            # 版本显示 U91
            ver_calls: list[tuple[str, int, int]] = []
            ev_v = AvrEmu(payload, stubs={
                xe["draw14_fn"]: lambda e: ver_calls.append(("14", e.regs[24], 0)),
                xe["draw7_fn"]: lambda e: ver_calls.append(("7", e.regs[24], e.regs[22])),
                xe["ver_entry"] + 24: lambda e: "stop",
            })
            ev_v.sram[xe["ver_flag"]] = 1
            ev_v.run(xe["ver_entry"], max_insns=60)
            ok_ver = ver_calls == [("14", 0x10, 0), ("7", 9, 0), ("7", 1, 2)]
            results.append((
                ok_ver,
                "X1R 版本显示 U91 (9.1): calls=%s" % (ver_calls,),
            ))

            # 16 组按键 UP (0..15->0) 与 DN (0->15..0)
            ok_cyc = True
            cur_g = 0
            for step in range(16):
                eg = AvrEmu(payload)
                eg.sram[xe["gr_addr"]] = cur_g
                eg.regs[24] = 1
                if not eg.run(xe["gr_up_entry"], max_insns=40):
                    ok_cyc = False
                    break
                cur_g = eg.sram[xe["gr_addr"]]
                if cur_g != (step + 1) % 16:
                    ok_cyc = False
                    break
            for step in range(16):
                eg = AvrEmu(payload)
                eg.sram[xe["gr_addr"]] = cur_g
                eg.regs[24] = 1
                if not eg.run(xe["gr_dn_entry"], max_insns=40):
                    ok_cyc = False
                    break
                cur_g = eg.sram[xe["gr_addr"]]
                if cur_g != (15 - step) % 16:
                    ok_cyc = False
                    break
            results.append((ok_cyc, "X1R 16 组循环 UP(0->1..15->0) & DN(0->15..0) 闭环"))

            # 16 组 14 段 LCD 真实段缓冲渲染（A..F, 0..9 共 16 个互异非零图案）
            seg_pats: list[bytes] = []
            ok_seg = True
            for g in range(16):
                es = AvrEmu(payload)
                es.load_data_section(xe["df"])
                es.sram[xe["gr_addr"]] = g
                if not es.run(xe["draw_gr_fn"], max_insns=2000):
                    ok_seg = False
                    break
                pat = bytes(es.sram[xe["lcd_buf"]:xe["lcd_buf"] + 20])
                if not any(pat):
                    ok_seg = False
                    break
                seg_pats.append(pat)
            ok_seg = ok_seg and len(set(seg_pats)) == 16
            results.append((ok_seg, "X1R 16 组 14 段 LCD 渲染 (A..F,0..9 全部 16 个互异非零段码)"))

            # 16 组 RF 0xA9 组号匹配（0x0A..0x0F, 0x00..0x09, ALL=0x50）
            ok_rf = True
            for g in range(16):
                want_wire = (g + 10) & 0x0F
                for test_wire, expect_ok in ((want_wire, True), (0x50, True), ((want_wire + 1) & 0x0F, False)):
                    hit_rf: list[str] = []
                    er = AvrEmu(payload, stubs={
                        xe["rf_ok"]: lambda e: (hit_rf.append("ok"), "stop")[1],
                        xe["rf_rej"]: lambda e: (hit_rf.append("rej"), "stop")[1],
                    })
                    er.sram[xe["gr_addr"]] = g
                    er.regs[24] = test_wire
                    er.run(xe["rf_entry"], max_insns=60)
                    if hit_rf != (["ok"] if expect_ok else ["rej"]):
                        ok_rf = False
                        break
                if not ok_rf:
                    break
            results.append((ok_rf, "X1R 2.4G 0xA9 16 组匹配 (A..F=0x0A..0x0F, 0..9=0x00..0x09, ALL=0x50)"))

            # Wireless ID 00..99 调节 + TEST 即时保存 EEPROM[5] 并重设 SYNC
            ok_id = True
            for init_id, fn_a, exp_id in (
                (0, xe["id_up_entry"], 1), (99, xe["id_up_entry"], 0),
                (0, xe["id_dn_entry"], 99), (37, xe["id_dn_entry"], 36),
            ):
                ei = AvrEmu(payload)
                ei.sram[spec["id_addr"]] = init_id
                ei.regs[24] = 2
                if not ei.run(fn_a, max_insns=40) or ei.sram[spec["id_addr"]] != exp_id:
                    ok_id = False
                    break
            # TEST 退出 ID 模式即时写 EEPROM[5] 并调用 sync_fn(37)
            ev_t: dict[str, Any] = {"eep": [], "wreg": []}
            stubs_t = {
                spec["eep_write_fn"]: lambda e: ev_t["eep"].append((e.regs[24], e.regs[22], e.regs[20])),
                spec["write_reg_fn"]: lambda e: ev_t["wreg"].append((e.regs[24], e.regs[22])),
            }
            if use_ar_x1r:
                stubs_t[spec["ar_ext"]["set_ch_addr"]] = lambda e: None
            et = AvrEmu(payload, stubs=stubs_t)
            et.sram[xe["mode_addr"]] = 0x13
            et.sram[spec["id_addr"]] = 37
            et.sram[spec["flag_addr"]] = 1
            et.regs[1] = 0
            ok_t = et.run(xe["test_entry"], max_insns=500)
            want_sync = common.private_sync(key, 37)
            ok_id = (
                ok_id and ok_t and et.sram[xe["mode_addr"]] == 0
                and ev_t["eep"] == [(0, 5, 37)]
                and ev_t["wreg"][:2] == [(4, want_sync >> 8), (5, want_sync & 0xFF)]
            )
            results.append((
                ok_id,
                "X1R 无线 ID (00..99) 调节 + TEST 即时写 EEPROM[5]=37 & SYNC=0x%04X" % want_sync,
            ))

        # 5f) X1R CC2500 初始化循环压缩等价 + 物理层抗重放三态 (OFF/ON/AR) 实测
        if use_ar_x1r:
            ci = spec["ar_ext"]["cc_init_cave"]
            log_p: list[tuple[int, int]] = []
            log_o: list[tuple[int, int]] = []
            ep = AvrEmu(payload, stubs={spec["write_reg_fn"]: lambda e: log_p.append((e.regs[24], e.regs[22]))})
            eo = AvrEmu(orig_payload, stubs={spec["write_reg_fn"]: lambda e: log_o.append((e.regs[24], e.regs[22]))})
            ep.regs[28], ep.regs[29] = 0x34, 0x25
            eo.regs[28], eo.regs[29] = 0x34, 0x25
            ok_ci = (
                ep.run(ci["start"], max_insns=3000, sentinel=ci["end"])
                and eo.run(ci["start"], max_insns=3000, sentinel=ci["end"])
                and log_p == log_o and len(log_p) == 47
                and ep.regs[28] == 0x34 and ep.regs[29] == 0x25
            )
            results.append((ok_ci, "X1R CC2500 47 寄存器初始化循环压缩 100% 与原厂等价 (顺序/数值/Y寄存器完全一致)"))
            _verify_avr_anti_replay(spec, payload, key, opts, results)

    return results
