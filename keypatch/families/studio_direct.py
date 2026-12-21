"""Group metering on the small AD boards. All addresses are for pinned images."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from native_ttl_rx import t16_b, t16_bcond, t16_bl, t16_ldr_pc
from trigger_native_ttl import _T1Asm

_FLASH = 0x08000000


@dataclass(frozen=True)
class Board:
    # Entry of duplicate and retained display code, then the common GPIO
    # or segment operation. The first generation has a larger RX area.
    duplicate: int
    keep: int
    write: int
    # The M0 boot code copies zero to reserved exception slot 13.
    # The other two boards use padding in the existing zero-init area.
    cache: int = 0x20000034


_BOARDS = {
    "ad100": Board(0x4EA4, 0x4E58, 0),
    "ad200": Board(0x9150, 0x90E4, 0xCCAC),
    "ad200a": Board(0x8E2C, 0x8DC0, 0xCACC, 0x20000371),
    "ad200_v1": Board(0, 0, 0, 0x20000336),
    "ad300": Board(0x8EAC, 0x8E40, 0xC7F8),
    "ad400": Board(0xC850, 0xC7F4, 0x8A72),
    "ad600pro": Board(0xC81C, 0xC7C0, 0x881E),
    "ad1200": Board(0xC8B0, 0xC854, 0x8DCA),
}


def _display(device, start):
    """Reconstruct the expected code, including each relative call."""
    board = _BOARDS[device]
    if device == "ad100":
        # The distinct glyph table is loaded before this shared OR loop.
        return bytes.fromhex(
            "0023ce5d15e07818c018427803980b4c82406046c5012c197046c518605d1043"
            "60556419803c2578120a15435b1c2570dbb2b342e7d3ffbd")
    if device in ("ad200", "ad200a", "ad300"):
        # The seven segment writes use the same table and segment mapping
        # in each pair. Only the BL displacements differ.
        b = bytearray.fromhex("70b50e46c0061849c00e0c5c751c")
        order = (7, 6, 5, 4, 3, 2, 1) if device == "ad200a" else (4, 1, 3, 7, 5, 2, 6)
        for i, digit in enumerate(order):
            b.extend(bytes.fromhex(("e007", "a007", "6007", "2007", "a006", "6006", "2006")[i]))
            b.extend(bytes.fromhex("002803d0" if i == 0 else "03d5"))
            b.extend(bytes.fromhex("e9b2" if digit >= 4 else "3146"))
            b.extend(bytes([digit % 4, 0x20]))
            b.extend(t16_bl(start + len(b), _FLASH + board.write))
        return bytes(b) + b"\x70\xbd"
    # Two LCD command/data tails. The caller sets r2 before entry.
    b = bytearray()
    for part in ("04213046", "104d002280212846", "002201213046",
                 "6969ff22120291430a482202114341606961012211463046", "012280212846"):
        b.extend(bytes.fromhex(part))
        b.extend(t16_bl(start + len(b), _FLASH + board.write))
    return bytes(b) + b"\x70\xbd"


def _policy(base, split=False):
    # r3 = native profile pointer, r4 = two-byte scratch, r0 saved by caller.
    a = _T1Asm(base)
    a.cmp_imm(1, 0xE5)
    a.bcc("bne", "standard")
    a.ldrb_imm(0, 4)
    a.cmp_imm(0, 0)
    a.bcc("bne", "borrowed")
    a.ldrb_imm(0, 3)
    a.strb_imm(0, 4, 1)
    a.label("borrowed")
    a.movs(0, 1)
    a.strb_imm(0, 4)
    a.strb_imm(0, 3)
    a.movs(1, 0xB9)
    if split:
        a.b("done")
    else:
        a.bx_lr()
    a.label("standard")
    a.cmp_imm(1, 0xC0)
    a.bcc("bne", "release")
    a.strb_imm(2, 4, 1)
    a.cmp_imm(2, 1)
    a.bcc("bne", "clear")
    a.label("release")
    a.cmp_imm(1, 0xB9)
    a.bcc("bne", "done")
    a.ldrb_imm(0, 4)
    a.cmp_imm(0, 0)
    a.bcc("beq", "done")
    a.ldrb_imm(0, 4, 1)
    a.strb_imm(0, 3)
    a.label("clear")
    a.movs(0, 0)
    a.strb_imm(0, 4)
    a.label("done")
    if split:
        a.movs(3, 0)
    a.bx_lr()
    size = len(a.buf)
    return a.finish()[0][:size]  # no literal pool, halfword alignment suffices


# Per selector: cap before native correction, lower bound test, scale.
# Both paths enter with one raw byte and a saved LR. The native clamp,
# head-specific table and voltage/timer paths are retained.
_SELECTORS = {
    "ad100": ((0x3CB6, 0x3CA2, 0x3CCE), (0x3D74, 0x3D60, 0x3D92)),
    "ad200": ((0x3D0A, 0x3CF6, 0x3D22), (0x3E0C, 0x3DF8, 0x3E2A)),
    "ad200a": ((0x3D7A, 0x3D66, 0x3D92), (0x3E7C, 0x3E68, 0x3E9A)),
    "ad200_v1": ((0x3AB4, 0x3AA4, 0x3ACC), (0x3BE6, 0x3BD6, 0x3C04)),
    "ad300": ((0x3D60, 0x3D4C, 0x3D7C), (0x3E20, 0x3E0C, 0x3E42)),
    "ad400": ((0x3F2A, 0x3F3E, 0x3F52), (0x4004, 0x401E, 0x4032)),
    "ad600pro": ((0x3F0E, 0x3F22, 0x3F36), (0x3FE8, 0x4002, 0x4016)),
    "ad1200": ((0x3F06, 0x3F24, 0x3F40), (0x3FDA, 0x3FF0, 0x4004)),
}
# These boards use different register pairs for normal and HSS.
_SPLIT = {"ad400": 0x0800E330, "ad600pro": 0x0800E244}
_FIRST_PROBE = 0x08008354 + 150


def _probe(base, cache, value, tmp, literal=None):
    # Replay the displaced 0xCF limit. Return NE only for directed E5.
    a = _T1Asm(base)
    a.cmp_imm(value, 0xCF)
    a.bcc("bls", "test")
    a.movs(value, 0xCF)
    a.label("test")
    if literal is not None:
        a.raw(t16_ldr_pc(tmp, a.pc(), literal))
        a.ldrb_imm(tmp, tmp)
        a.cmp_imm(tmp, 0)
    elif cache == 0x20000034:
        a.movs(tmp, 0x20)
        a.lsls(tmp, tmp, 24)
        a.ldr_imm(tmp, tmp, 0x34 // 4)
        a.lsls(tmp, tmp, 31)  # active bit only, exclude the saved profile
    else:
        a.ldr_lit(tmp, cache)
        a.ldrb_imm(tmp, tmp)
        a.cmp_imm(tmp, 0)
    a.bx_lr()
    size = len(a.buf)
    code = a.finish()[0]
    return code[:size] if literal is not None or cache == 0x20000034 else code


def _scale(base, value, tmp):
    # Input is bounded to 112..192. The old sign extension and second
    # upper cap are redundant. Preserve the original truncation for B9.
    a = _T1Asm(base)
    a.subs_imm8(value, 112)
    a.movs(tmp, 10)
    a.muls(value, tmp)
    a.lsrs(value, value, 3)
    a.bx_lr()
    return bytes(a.buf)


def _selectors(device, board):
    split = device in _SPLIT
    normal, high = _SELECTORS[device]
    literal = (_FLASH + high[2] + 19) & ~3
    for hs, (off, clamp, scale) in enumerate((normal, high)):
        value, tmp = (2, 5) if hs and split else (0, 3 if split else 2 if device == "ad300" else 1)
        site, gate, dest = _FLASH + off, _FLASH + clamp, _FLASH + scale
        probe = _FLASH + (scale if split else normal[2]) + 6
        if device == "ad200_v1":
            probe = _FIRST_PROBE
        cap = bytes.fromhex("cf2a00d9cf22" if value else "cf2800d9cf20")
        yield site, cap, t16_bl(site, probe) + t16_bcond(site + 4, gate, 1), "Skip camera correction on direct TTL"
        if device == "ad200_v1":
            continue
        old = bytes.fromhex({
            1: "0a2170384843c117490f08184003000c642800d96420",
            2: "0a2270385043c217520f10184003000c642800d96420",
            3: "0a2370385843c3175b0f18184003000c642800d96420",
            5: "0a25703a6a43d5176d0faa185203120c642a00d96422",
        }[tmp])
        if split:
            calc = _SPLIT[device] + 36 if hs else _FLASH + board.duplicate + 58
        else:
            calc = _FLASH + high[2] + 6
        code = t16_bl(dest, calc) + t16_b(dest + 4, dest + len(old))
        if hs and not split:
            code += _scale(calc, value, tmp)
            code = code.ljust(literal - dest, b"\x00") + struct.pack("<I", board.cache)
        else:
            code += _probe(probe, board.cache, value, tmp, None if split else literal)
        if len(code) > len(old):
            raise ValueError("selector exceeds stock shift sequence")
        yield dest, old, code.ljust(len(old), b"\x00"), "Bounded native TTL scale and group selector"


_AD300_CCT = _FLASH + _BOARDS["ad300"].duplicate + 56


def _ad300_cct():
    """AD300 Pro displays 30..60. Its PWM lookup is (value - 30) / 5."""
    a = _T1Asm(_AD300_CCT)
    a.cmp_imm(1, 0xD8)
    a.bcc("bne", "continue")
    a.cmp_imm(2, 18)
    a.bcc("blo", "ignore")
    a.cmp_imm(2, 100)
    a.bcc("bhi", "ignore")
    # Nearest native stop, maximum six increments. Keep the switch at
    # 0x20000196 and ten-step brightness at 0x20000195 untouched.
    a.movs(0, 30)
    a.label("next")
    a.cmp_imm(2, 33)
    a.bcc("blo", "store")
    a.adds_imm8(0, 5)
    a.subs_imm8(2, 5)
    a.cmp_imm(0, 60)
    a.bcc("blo", "next")
    a.label("store")
    a.ldr_lit(3, 0x20000197)
    a.strb_imm(0, 3)
    a.label("ignore")
    a.movs(3, 1)
    a.movs(0, 0)
    a.emit16(0x4728)  # bx r5, caller's mismatched-group return
    a.label("continue")
    a.bx_lr()
    return a.finish()[0]


def patches(device):
    board = _BOARDS[device]
    if board.duplicate:
        start = _FLASH + board.duplicate
        old = _display(device, start)
        body = t16_b(start, _FLASH + board.keep) + _policy(start + 2, device in _SPLIT)
        if device in _SPLIT:
            assert len(body) == 58
            body += _scale(start + len(body), 0, 3)
        if device == "ad300":
            if start + len(body) != _AD300_CCT:
                raise ValueError("Unexpected AD300 display tail")
            body += _ad300_cct()
        if len(body) > len(old):
            raise ValueError(f"{device} profile handler exceeds the shared display tail")
        yield start, old[:len(body)], body, "Share display tail and restore native TTL profile"
    yield from _selectors(device, board)


def receive(device, start, group, telemetry, profile, *, second=None):
    """Keep the original group ABI. The two 48-byte blocks may be disjoint."""
    board = _BOARDS[device]
    ram = device in ("ad400", "ad600pro")
    ad300 = device == "ad300"
    tail = second or start + 48
    policy = _FLASH + board.duplicate + 2 if board.duplicate else start + 96
    a = _T1Asm(start)
    if not ram:
        a.mov(5, 14)
    if ad300:
        # This filter uses the current group at [sp] and accepts broadcast.
        a.bl(group)
        a.cmp_reg(0, 3)
        a.bcc("bne", "return")
    else:
        a.cmp_imm(0, 80)
        a.bcc("beq", "accept")
        if ram:
            a.ldr_lit(3, group)
            a.ldrb_imm(3, 3)
        else:
            a.bl(group)
        a.cmp_reg(0, 3)
        a.bcc("bne", "exit")
    a.label("accept")
    a.mov(3, 1)
    a.subs_imm8(3, 0xE0)
    a.cmp_imm(3, 5)
    a.bcc("bhi", "stock")
    a.bcc("beq", "eff")
    a.cmp_imm(3, 1)
    a.bcc("bhi", "exit")
    a.label("store")
    a.ldr_lit(4, telemetry)
    a.emit16(0x54E2)  # strb r2, [r4, r3] (header, wire, mask)
    a.label("exit")
    a.movs(3, 1)
    if ad300:
        a.movs(0, 0)
    a.label("return")
    a.emit16(0x4770 if ram else 0x4728)  # bx lr / bx r5

    b = _T1Asm(tail)
    b.cmp_imm(0, 80)
    b.bcc("bne", "group")
    b.movs(3, 2)
    b.raw(t16_b(b.pc(), a.labels["store"]))
    b.label("group")
    b.ldr_lit(4, telemetry)
    b.strb_imm(2, 4, 3)
    b.label("dispatch")
    if not ram:
        b.mov(14, 5)
    b.push(0x101)
    b.ldr_lit(4, board.cache)
    b.ldr_lit(3, profile)
    b.bl(policy)
    if not ram:
        b.movs(3, 0)
    if ad300:
        b.pop(1)
        b.movs(0, 0)  # caller compares r3 with r0
        b.pop(0x100)
    else:
        b.pop(0x101)
    a.label("stock")
    if ad300:
        a.bl(_AD300_CCT)
    a.raw(t16_b(a.pc(), b.labels["dispatch"]))
    a.label("eff")
    a.raw(t16_b(a.pc(), tail))
    first, last = a.finish()[0], b.finish()[0]
    if max(len(first), len(last)) > 48:
        raise ValueError(f"{device} RX block exceeds 48 bytes")
    if ram:
        assert second == _SPLIT[device] and len(last) == 36
        last += _scale(second + len(last), 2, 5)
    if second:
        return first, last
    code = first.ljust(48, b"\x00") + last
    if not board.duplicate:
        code = code.ljust(96, b"\x00") + _policy(policy)
        assert start + len(code) == _FIRST_PROBE
        code += _probe(_FIRST_PROBE, board.cache, 0, 1)
    return code
