#!/usr/bin/env python3
"""
Godox X3 全系（C / S / N / F / O / L）Type-C USB HID 手机引闪固件补丁。

设计原则：
1. 100% 保留原版 USB HID IAP（G3 固件升级）功能：非魔术头帧原样透传。
2. 100% 与现有 keypatch（私有密钥 / 常亮灯 / 抗重放）0 字节冲突：
   - 独占安全空闲 Flash 区 0x080F5000..0x080F5FFF（4 KiB，全 6 型号均为 0xFF 擦除态）
   - 独占空白高区 RAM 0x2005FD80..0x2005FD8F（位于 PRESET_STATE_RAM 之后，全 6 型号 0 引用，与 LED_STATE_RAM 0x200010A0..0x200010F7 零重叠）
   - 主循环 Hook 选在 keyscan_fn 之后的下一个 BL，不碰 keyscan_fn 本身
   - 调用 send_short / send_prop 入口，因此叠加 keypatch 后自动穿透私有密钥双发！
3. ISR 安全：USB EP1 OUT 中断仅做魔术头 + XOR 校验并拷贝 8B 到 RAM + 置位 pending（< 0.5 us），
   实际 2.4GHz CC2500 发射由主循环轮询立即派发。

自定义 USB HID OUT 协议（64B Report，EP1 OUT = 0x01，VID=0x0483 PID=0x572B）：
  Byte 0: 0x5A (Magic 0)
  Byte 1: 0xA5 (Magic 1)
  Byte 2: CMD
          0x01 = FIRE（触发引闪：send_short(0x09)；ARG1>=2 时补发第 2 帧）
          0x02 = PROP（4B 属性帧：send_prop(grp=ARG1, key=ARG2, val=ARG3)）
          0x03 = SHORT（2B 短命令：send_short(subcmd=ARG1)）
          0x04 = CH_ID（切信道与 ID：set_channel(ARG1), sync_fn(ARG2)）
  Byte 3: ARG1
  Byte 4: ARG2
  Byte 5: ARG3
  Byte 6: XOR 校验 = Byte2 ^ Byte3 ^ Byte4 ^ Byte5
  Byte 7: SEQ（序号，便于调试）
  Byte 8..63: 0x00 填充
"""

from __future__ import annotations

import argparse
import hashlib
import pathlib
import struct
from dataclasses import dataclass

APP_BASE = 0x08004800
INJ_BASE = 0x080F5000
INJ_SIZE = 0x1000
USB_CMD_RAM = 0x2005FD80  # [0..7]=8B cmd buf, [8]=pending flag（避开 LED_STATE_RAM 0x200010A0..0x200010F7，位于 PRESET_STATE_RAM 之后）
ORIG_RX_FLAG_RAM = 0x2000002C
ORIG_HOOK_OUT_BYTES = bytes.fromhex("0d4801210170")  # ldr r0,[pc,#0x34]; movs r1,#1; strb r1,[r0]

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class X3UsbSpec:
    model: str
    fw_relpath: str
    out_handler: int
    hook_out: int
    rearm_va: int
    main_bl: int
    orig_main_fn: int
    send_short: int
    send_prop: int
    set_channel: int
    sync_fn: int


SPECS: dict[str, X3UsbSpec] = {
    "x3c": X3UsbSpec(
        model="x3c",
        fw_relpath="devices/x3c/firmware/X3_C_v1.38_app.bin",
        out_handler=0x0801AEA8,
        hook_out=0x0801AEC6,
        rearm_va=0x0801AEEA,
        main_bl=0x08034326,
        orig_main_fn=0x0801FFFC,
        send_short=0x080118B0,
        send_prop=0x0801184C,
        set_channel=0x08014814,
        sync_fn=0x08014864,
    ),
    "x3s": X3UsbSpec(
        model="x3s",
        fw_relpath="devices/x3s/firmware/X3_S_v1.25_app.bin",
        out_handler=0x0801AD90,
        hook_out=0x0801ADAE,
        rearm_va=0x0801ADD2,
        main_bl=0x08034206,
        orig_main_fn=0x0801FEE4,
        send_short=0x0801184C,
        send_prop=0x080117E8,
        set_channel=0x080146FC,
        sync_fn=0x0801474C,
    ),
    "x3n": X3UsbSpec(
        model="x3n",
        fw_relpath="devices/x3n/firmware/X3_N_v1.27_app.bin",
        out_handler=0x0801AD90,
        hook_out=0x0801ADAE,
        rearm_va=0x0801ADD2,
        main_bl=0x08034206,
        orig_main_fn=0x0801FEE4,
        send_short=0x0801184C,
        send_prop=0x080117E8,
        set_channel=0x080146FC,
        sync_fn=0x0801474C,
    ),
    "x3f": X3UsbSpec(
        model="x3f",
        fw_relpath="devices/x3f/firmware/X3_F_v1.21_app.bin",
        out_handler=0x0801AD90,
        hook_out=0x0801ADAE,
        rearm_va=0x0801ADD2,
        main_bl=0x08034206,
        orig_main_fn=0x0801FEE4,
        send_short=0x0801184C,
        send_prop=0x080117E8,
        set_channel=0x080146FC,
        sync_fn=0x0801474C,
    ),
    "x3o": X3UsbSpec(
        model="x3o",
        fw_relpath="devices/x3o/firmware/X3_O_v1.09_APP.bin",
        out_handler=0x0801AD4C,
        hook_out=0x0801AD6A,
        rearm_va=0x0801AD8E,
        main_bl=0x080341C2,
        orig_main_fn=0x0801FEA0,
        send_short=0x0801180C,
        send_prop=0x080117A8,
        set_channel=0x080146C4,
        sync_fn=0x08014714,
    ),
    "x3l": X3UsbSpec(
        model="x3l",
        fw_relpath="devices/x3l/firmware/X3_L_v1.12_app.bin",
        out_handler=0x0801ADE4,
        hook_out=0x0801AE02,
        rearm_va=0x0801AE26,
        main_bl=0x08034266,
        orig_main_fn=0x0801FF38,
        send_short=0x08011894,
        send_prop=0x08011830,
        set_channel=0x08014750,
        sync_fn=0x080147A0,
    ),
}


def encode_bl(src: int, dst: int) -> bytes:
    """Thumb-2 32-bit BL (T1)."""
    off = dst - (src + 4)
    if off < -(1 << 24) or off >= (1 << 24) or (off & 1):
        raise ValueError(f"BL out of range: 0x{src:08X} -> 0x{dst:08X}")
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


def encode_bw(src: int, dst: int) -> bytes:
    """Thumb-2 32-bit unconditional B.W (T4)."""
    off = dst - (src + 4)
    if off < -(1 << 24) or off >= (1 << 24) or (off & 1):
        raise ValueError(f"B.W out of range: 0x{src:08X} -> 0x{dst:08X}")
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


class MiniThumbAsm:
    """极简确定性 Thumb/Thumb-2 汇编器，支持局部标签与文字池。"""

    def __init__(self, base: int):
        self.base = base
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, str, str]] = []
        self.lit_fixups: list[tuple[int, int, int]] = []  # (pos, rd, val)

    @property
    def pc(self) -> int:
        return self.base + len(self.buf)

    def label(self, name: str) -> None:
        self.labels[name] = self.pc

    def emit16(self, hw: int) -> None:
        self.buf += struct.pack("<H", hw & 0xFFFF)

    def emit32(self, raw: bytes) -> None:
        assert len(raw) == 4
        self.buf += raw

    def nop(self) -> None:
        self.emit16(0xBF00)

    def movs_imm(self, rd: int, imm8: int) -> None:
        self.emit16(0x2000 | (rd << 8) | (imm8 & 0xFF))

    def cmp_imm(self, rn: int, imm8: int) -> None:
        self.emit16(0x2800 | (rn << 8) | (imm8 & 0xFF))

    def cmp_reg(self, rn: int, rm: int) -> None:
        self.emit16(0x4280 | (rm << 3) | rn)

    def eors_reg(self, rd: int, rm: int) -> None:
        self.emit16(0x4040 | (rm << 3) | rd)

    def ldrb_imm(self, rt: int, rn: int, imm5: int) -> None:
        self.emit16(0x7800 | ((imm5 & 0x1F) << 6) | (rn << 3) | rt)

    def strb_imm(self, rt: int, rn: int, imm5: int) -> None:
        self.emit16(0x7000 | ((imm5 & 0x1F) << 6) | (rn << 3) | rt)

    def ldr_imm(self, rt: int, rn: int, imm_bytes: int) -> None:
        assert imm_bytes % 4 == 0
        self.emit16(0x6800 | (((imm_bytes // 4) & 0x1F) << 6) | (rn << 3) | rt)

    def str_imm(self, rt: int, rn: int, imm_bytes: int) -> None:
        assert imm_bytes % 4 == 0
        self.emit16(0x6000 | (((imm_bytes // 4) & 0x1F) << 6) | (rn << 3) | rt)

    def push(self, regs: list[int], lr: bool = False) -> None:
        mask = sum(1 << r for r in regs)
        self.emit16(0xB400 | (0x0100 if lr else 0) | mask)

    def pop(self, regs: list[int], pc: bool = False) -> None:
        mask = sum(1 << r for r in regs)
        self.emit16(0xBC00 | (0x0100 if pc else 0) | mask)

    def bcc(self, cond: int, target: str) -> None:
        self.fixups.append((len(self.buf), f"bcc:{cond}", target))
        self.emit16(0xD000 | (cond << 8))

    def beq(self, target: str) -> None:
        self.bcc(0x0, target)

    def bne(self, target: str) -> None:
        self.bcc(0x1, target)

    def blo(self, target: str) -> None:
        self.bcc(0x3, target)

    def b_short(self, target: str) -> None:
        self.fixups.append((len(self.buf), "b11", target))
        self.emit16(0xE000)

    def cbz(self, rn: int, target: str) -> None:
        self.fixups.append((len(self.buf), f"cbz:{rn}", target))
        self.emit16(0xB100 | rn)

    def bl_abs(self, target_va: int) -> None:
        self.emit32(encode_bl(self.pc, target_va))

    def bw_abs(self, target_va: int) -> None:
        self.emit32(encode_bw(self.pc, target_va))

    def ldr_lit(self, rd: int, val: int) -> None:
        self.lit_fixups.append((len(self.buf), rd, val & 0xFFFFFFFF))
        self.emit16(0x4800 | (rd << 8))

    def finalize(self) -> tuple[bytes, dict[str, int]]:
        # Align literal pool to 4 bytes
        while len(self.buf) % 4 != 0:
            self.nop()
        pool_map: dict[int, int] = {}
        for pos, rd, val in self.lit_fixups:
            if val not in pool_map:
                pool_map[val] = self.pc
                self.buf += struct.pack("<I", val)
            lit_va = pool_map[val]
            ins_va = self.base + pos
            aligned_pc = (ins_va + 4) & ~3
            delta = lit_va - aligned_pc
            if delta < 0 or delta % 4 != 0 or (delta // 4) > 255:
                raise ValueError(f"Literal out of range at 0x{ins_va:08X}")
            hw = 0x4800 | (rd << 8) | (delta // 4)
            struct.pack_into("<H", self.buf, pos, hw)

        for pos, kind, target in self.fixups:
            ins_va = self.base + pos
            tgt_va = self.labels[target]
            delta = tgt_va - (ins_va + 4)
            if kind.startswith("bcc:"):
                cond = int(kind.split(":")[1])
                if delta < -256 or delta > 254 or (delta & 1):
                    raise ValueError(f"Bcc out of range: {delta}")
                hw = 0xD000 | (cond << 8) | ((delta >> 1) & 0xFF)
                struct.pack_into("<H", self.buf, pos, hw)
            elif kind == "b11":
                if delta < -2048 or delta > 2046 or (delta & 1):
                    raise ValueError(f"B out of range: {delta}")
                hw = 0xE000 | ((delta >> 1) & 0x7FF)
                struct.pack_into("<H", self.buf, pos, hw)
            elif kind.startswith("cbz:"):
                rn = int(kind.split(":")[1])
                if delta < 0 or delta > 126 or (delta & 1):
                    raise ValueError(f"CBZ out of range: {delta}")
                i = (delta >> 6) & 1
                imm5 = (delta >> 1) & 0x1F
                hw = 0xB100 | (i << 9) | (imm5 << 3) | rn
                struct.pack_into("<H", self.buf, pos, hw)
        return bytes(self.buf), dict(self.labels)


def build_injection(spec: X3UsbSpec) -> tuple[bytes, dict[str, int]]:
    a = MiniThumbAsm(INJ_BASE)

    # ------------------------------------------------------------------
    # 1. inj_usb_out: Hooked at out_handler + 0x1E (ISR context, <0.5us)
    #    r4 = rx_buf, r6 = udev, r7 = rx_len
    # ------------------------------------------------------------------
    a.label("inj_usb_out")
    a.cmp_imm(7, 7)
    a.blo("orig_out")

    a.ldrb_imm(0, 4, 0)
    a.cmp_imm(0, 0x5A)
    a.bne("orig_out")

    a.ldrb_imm(0, 4, 1)
    a.cmp_imm(0, 0xA5)
    a.bne("orig_out")

    # XOR checksum: r4[2] ^ r4[3] ^ r4[4] ^ r4[5] == r4[6]
    a.ldrb_imm(0, 4, 2)
    a.ldrb_imm(1, 4, 3)
    a.eors_reg(0, 1)
    a.ldrb_imm(1, 4, 4)
    a.eors_reg(0, 1)
    a.ldrb_imm(1, 4, 5)
    a.eors_reg(0, 1)
    a.ldrb_imm(1, 4, 6)
    a.cmp_reg(0, 1)
    a.bne("orig_out")

    # Copy 8B command packet to USB_CMD_RAM and set pending=1
    a.ldr_lit(0, USB_CMD_RAM)
    a.ldr_imm(1, 4, 0)
    a.str_imm(1, 0, 0)
    a.ldr_imm(1, 4, 4)
    a.str_imm(1, 0, 4)
    a.movs_imm(1, 1)
    a.strb_imm(1, 0, 8)
    # Skip original IAP rx_flag/copy, jump directly to EP1 OUT re-arm
    a.bw_abs(spec.rearm_va)

    a.label("orig_out")
    # Replay original 6 bytes: ldr r0,=0x2000002C; movs r1,#1; strb r1,[r0]
    a.ldr_lit(0, ORIG_RX_FLAG_RAM)
    a.movs_imm(1, 1)
    a.strb_imm(1, 0, 0)
    a.bw_abs(spec.hook_out + 6)

    # ------------------------------------------------------------------
    # 2. inj_usb_poll: Hooked at main_bl (Main loop context, safe for RF)
    # ------------------------------------------------------------------
    while len(a.buf) % 4 != 0:
        a.nop()
    a.label("inj_usb_poll")
    a.push([4, 5], lr=True)
    a.bl_abs(spec.orig_main_fn)

    a.ldr_lit(4, USB_CMD_RAM)
    a.ldrb_imm(0, 4, 8)
    a.cbz(0, "poll_done")
    a.movs_imm(1, 0)
    a.strb_imm(1, 4, 8)
    # 校验魔数头 0x5A 0xA5 且 pending==1，防止高区 SRAM 冷启动未清零随机值误触发
    a.cmp_imm(0, 1)
    a.bne("poll_done")
    a.ldrb_imm(0, 4, 0)
    a.cmp_imm(0, 0x5A)
    a.bne("poll_done")
    a.ldrb_imm(0, 4, 1)
    a.cmp_imm(0, 0xA5)
    a.bne("poll_done")
    a.strb_imm(1, 4, 0)  # 消费后清零魔数字节

    a.ldrb_imm(5, 4, 2)  # CMD

    # CMD 0x01: FIRE (send_short(0x09), optionally twice if ARG1 >= 2)
    a.cmp_imm(5, 1)
    a.bne("chk_prop")
    a.movs_imm(0, 0x09)
    a.bl_abs(spec.send_short)
    a.ldrb_imm(0, 4, 3)  # ARG1 = repeat
    a.cmp_imm(0, 2)
    a.blo("poll_done")
    a.movs_imm(0, 0x09)
    a.bl_abs(spec.send_short)
    a.b_short("poll_done")

    # CMD 0x02: PROP (send_prop(grp=ARG1, key=ARG2, val=ARG3))
    a.label("chk_prop")
    a.cmp_imm(5, 2)
    a.bne("chk_short")
    a.ldrb_imm(0, 4, 3)
    a.ldrb_imm(1, 4, 4)
    a.ldrb_imm(2, 4, 5)
    a.bl_abs(spec.send_prop)
    a.b_short("poll_done")

    # CMD 0x03: SHORT (send_short(subcmd=ARG1))
    a.label("chk_short")
    a.cmp_imm(5, 3)
    a.bne("chk_chid")
    a.ldrb_imm(0, 4, 3)
    a.bl_abs(spec.send_short)
    a.b_short("poll_done")

    # CMD 0x04: CH_ID (set_channel(ARG1), sync_fn(ARG2))
    a.label("chk_chid")
    a.cmp_imm(5, 4)
    a.bne("poll_done")
    a.ldrb_imm(0, 4, 3)
    a.bl_abs(spec.set_channel)
    a.ldrb_imm(0, 4, 4)
    a.bl_abs(spec.sync_fn)

    a.label("poll_done")
    a.pop([4, 5], pc=True)

    code, labels = a.finalize()
    if len(code) > INJ_SIZE:
        raise ValueError(f"Injection too large: {len(code)} > {INJ_SIZE}")
    return code, labels


def _usb_edits(spec: X3UsbSpec):
    """生成和校验缓存共用同一组等长修改。"""
    code, labels = build_injection(spec)
    edits = (
        ("hook_out", spec.hook_out, ORIG_HOOK_OUT_BYTES,
         encode_bw(spec.hook_out, labels["inj_usb_out"]) + b"\x00\xbf"),
        ("main_bl", spec.main_bl, encode_bl(spec.main_bl, spec.orig_main_fn),
         encode_bl(spec.main_bl, labels["inj_usb_poll"])),
        ("Flash cave", INJ_BASE, b"\xff" * len(code), code),
    )
    return edits, labels, len(code)


def valid_usb_image(data: bytes, model: str, stock_sha256: str) -> bool:
    """逐处核对补丁，再恢复初始字节校验完整镜像，无需另存原版文件。"""
    edits, _, _ = _usb_edits(SPECS[model])
    stock = bytearray(data)
    for _, addr, original, patched in edits:
        off = addr - APP_BASE
        if data[off:off + len(patched)] != patched:
            return False
        stock[off:off + len(original)] = original
    return hashlib.sha256(stock).hexdigest() == stock_sha256


def apply_patch(data: bytes, model: str) -> tuple[bytes, dict]:
    if model not in SPECS:
        raise ValueError(f"Unsupported model: {model} (choices: {list(SPECS)})")
    edits, labels, inj_len = _usb_edits(SPECS[model])
    buf = bytearray(data)
    for name, addr, original, patched in edits:
        off = addr - APP_BASE
        if data[off:off + len(original)] != original:
            raise ValueError(f"[{model}] {name} @0x{addr:08X} mismatch")
        buf[off:off + len(patched)] = patched

    out = bytes(buf)
    diff_count = sum(1 for a, b in zip(data, out) if a != b)
    info = {
        "model": model,
        "size": len(out),
        "diff_bytes": diff_count,
        "inj_base": INJ_BASE,
        "inj_len": inj_len,
        "labels": labels,
        "sha256": hashlib.sha256(out).hexdigest(),
    }
    return out, info


def build_usb_packet(cmd: int, arg1: int = 0, arg2: int = 0, arg3: int = 0, seq: int = 0) -> bytes:
    """构造 64 字节 USB HID OUT 手机引闪报告。"""
    c = cmd & 0xFF
    a1 = arg1 & 0xFF
    a2 = arg2 & 0xFF
    a3 = arg3 & 0xFF
    xor = c ^ a1 ^ a2 ^ a3
    hdr = bytes([0x5A, 0xA5, c, a1, a2, a3, xor, seq & 0xFF])
    return hdr + b"\x00" * (64 - len(hdr))


def main() -> int:
    ap = argparse.ArgumentParser(description="Godox X3 全系 Type-C USB HID 引闪固件补丁工具")
    ap.add_argument("--model", choices=list(SPECS) + ["all"], default="all")
    ap.add_argument("--input", type=pathlib.Path, help="可选：指定输入固件（例如已打 keypatch 的固件做叠加）")
    ap.add_argument("--out-dir", type=pathlib.Path, default=REPO_ROOT / "keypatch" / "out" / "usb_trigger")
    args = ap.parse_args()

    targets = list(SPECS) if args.model == "all" else [args.model]
    if args.input and len(targets) != 1:
        raise SystemExit("--input 只能与单个 --model 搭配使用")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for m in targets:
        spec = SPECS[m]
        src = args.input or (REPO_ROOT / spec.fw_relpath)
        if not src.exists():
            print(f"[SKIP] {m}: 找不到固件 {src}")
            continue
        raw = src.read_bytes()
        patched, info = apply_patch(raw, m)
        stem = src.stem
        out_path = args.out_dir / f"{stem}_usb_trigger.bin"
        out_path.write_bytes(patched)
        print(
            f"[OK] {m:4s}: {out_path.name}  len={info['size']}  "
            f"diff={info['diff_bytes']} B  inj={info['inj_len']} B @0x{INJ_BASE:08X}  "
            f"sha256={info['sha256'][:16]}..."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
