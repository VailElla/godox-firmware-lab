"""Receive-only Fn page on four small AD boards. Addresses are version specific."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from functools import partial

from families import cm0_dfuse, cm0_flash
from families import strobe_segment_code as asm
from families.panel_section import Section

F = 0x08000000
R = 0x20000000
BASE = F + 0x3000
SIZE = 768
LEVELS = ("off", "1.1", "1.3")
FLAGS = (
    "anti_replay",
    "ui_redesign",
    "unlock_1024",
    "overdrive_11",
    "unlock_512",
    "unlock_8192",
)


@dataclass(frozen=True)
class Board:
    title: int
    index: int
    blink: int
    value: int
    settings: int
    dec: int
    inc: int
    down: int
    up: int
    save: int
    load: int
    reset: int
    receive: int
    policy: int
    cache: int
    state: int
    telemetry: int
    energy: int
    profile: int
    eeprom: int = 0

    @property
    def last(self):
        return 8 if self.eeprom else 9


BOARDS = {
    "ad200": Board(
        0x3FEC,
        0x164,
        0x11F,
        0x8F34,
        0x418,
        0x45DE,
        0x8536,
        0x4604,
        0x8560,
        0x446C,
        0xCD46,
        0x4912,
        0xB176,
        0xC7AC,
        0x34,
        0x36,
        0x928,
        0x1AC,
        0x16E,
    ),
    "ad200a": Board(
        0x405C,
        0x48,
        5,
        0x8DC0,
        0x344,
        0x4562,
        0x83C2,
        0x4588,
        0x83EC,
        0xB7C8,
        0xAC88,
        0x48E4,
        0xB04A,
        0xD454,
        0x371,
        0x366,
        0x374,
        0x90,
        0x52,
        0x53C8,
    ),
    "ad300": Board(
        0x3FD0,
        0x1A7,
        0x125,
        0x8C90,
        0x48C,
        0x4666,
        0x840C,
        0x468C,
        0x8436,
        0x44C6,
        0xABA8,
        0x491C,
        0xADF4,
        0xC184,
        0x34,
        0x36,
        0x968,
        0x1F0,
        0x1B1,
    ),
    "ad200_v1": Board(
        0x3DF4,
        0x47,
        5,
        0x85E0,
        0x32C,
        0x42C2,
        0x7C92,
        0x42E8,
        0x7CBC,
        0xAF90,
        0xA378,
        0x4710,
        0xA802,
        0x8398,
        0x336,
        0xFE4,
        0xFE0,
        0x88,
        0x51,
        0x500C,
    ),
}


def pack(opts):
    mask = sum(1 << i for i, k in enumerate(FLAGS) if opts.get(k))
    if "overdrive_level" in opts:
        mask |= LEVELS.index(opts["overdrive_level"]) << 6
    return mask


def detect(did, mask):
    count = 4 if did == "ad300" else 6
    opts = {k: bool(mask & (1 << i)) for i, k in enumerate(FLAGS[:count])}
    if count == 6:
        opts["overdrive_level"] = LEVELS[mask >> 6]
    return opts


def floor(did, mask):
    if mask & 32:
        return 130
    if mask & 4:
        return 100
    if mask & 16:
        return 90
    return 70 if did == "ad200_v1" else 80


def build(did, rom, start, mask):
    b = BOARDS[did]
    first = did == "ad200_v1"
    small = did == "ad300"
    code = bytearray(asm.CODE)
    ops = {}

    def old(pc):
        return rom[pc - 0x3000 : pc - 0x3000 + 4]

    def call(pc):
        raw = old(pc)
        target = cm0_dfuse._xpro_decode_bl(raw, F + pc)
        if not BASE <= target < start or cm0_flash.t_bl(F + pc, target) != raw:
            raise ValueError(f"Invalid Fn call at {pc:#x}")
        return target | 1

    def hook(pc, name):
        ops[F + pc] = cm0_flash.t_bl(F + pc, start + asm.OFFSETS[name])

    if old(b.down)[:2] != bytes((b.last - 1, 0x20)) or old(b.up)[:2] != bytes(
        (b.last - 1, 0x28)
    ):
        raise ValueError("Unexpected Fn bounds")
    ops[F + b.down] = ops[F + b.up] = bytes((b.last,))
    hook(b.title, "render")
    hook(b.dec, "dec300" if small else "dec")
    hook(b.inc, "inc")
    for pc, name in ((b.inc, "inc_index"), (b.dec, "dec_index")):
        data = old(pc)
        literal = ((F + pc + 4) & ~3) + data[0] * 4
        if (
            data[1] != (0x49 if pc == b.inc or small else 0x48)
            or struct.unpack_from("<I", rom, literal - BASE)[0] != R + b.settings
            or data[3] & 0xF8 != 0x78
        ):
            raise ValueError("Unexpected Fn selector")
        pos = asm.OFFSETS["op_" + name]
        code[pos : pos + 2] = data[2:]
    if b.eeprom:
        if (
            call(b.load) != call(b.save)
            or call(b.save) != F + b.eeprom + 1
            or call(b.reset) != F + b.eeprom + 13
        ):
            raise ValueError("EEPROM helper changed")
        for key in ("load", "save", "reset"):
            hook(getattr(b, key), "ee_" + key)
    else:
        if old(b.reset) != bytes.fromhex("0b704870" if small else "08704870"):
            raise ValueError("Unexpected C.Fn reset")
        hook(b.load, "load300" if small else "load200")
        hook(b.save, "save300" if small else "save200")
        hook(b.reset, "reset_flash")
        pos = asm.OFFSETS["op_reset0"]
        code[pos : pos + 4] = old(b.reset)
    hook(b.receive, "receive")
    hook(b.policy, "policy")
    values = {
        "index": R + b.index,
        "edit": R + b.index - 1,
        "blink": R + b.blink,
        "digit": call(b.title),
        "title": b.last + 1,
        "settings": R + b.settings,
        "position": 7 if first else 3,
        "value": F + b.value + 1,
        "long": int(first),
        "state": R + b.state,
        "pref": R + b.state,
        "store": R + b.state,
        "cache": R + b.cache,
        "marker": R + b.cache,
        "load": call(b.load),
        "save": call(b.save),
        "read": F + b.eeprom + 1 if b.eeprom else 0,
        "write": F + b.eeprom + 13 if b.eeprom else 0,
        "profile": R + b.profile,
        "energy": R + b.energy,
        "telemetry": R + b.telemetry,
        "receive": call(b.receive),
        "policy": call(b.policy),
        "od": int(bool(mask & 8) and (small or bool(mask >> 6))),
        "limit": floor(did, mask),
    }
    for name, value in values.items():
        struct.pack_into("<I", code, asm.OFFSETS["cfg_" + name], value)
    return bytes(code), ops


def section(did, size):
    return Section(
        b"SRX1",
        size,
        SIZE,
        BASE,
        F + 0xF000,
        did == "ad200_v1",
        partial(build, did),
        pack,
        partial(detect, did),
    )
