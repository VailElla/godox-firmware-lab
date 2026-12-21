"""G2/G3 240 x 128 AD C.Fn boards. Addresses refer to the pinned inputs."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from functools import partial

from families import cm0_dfuse, cm0_flash
from families import studio_panel_code as asm
from families.panel_section import Section

F = 0x08000000
R = 0x20000000
BASE = F + 0x3000
LIMIT = F + 0x1E000
SIZE = 768
FLAGS = ("anti_replay", "unlock_512", "unlock_1024", "overdrive_11", "ui_redesign")


def pack(opts):
    return sum(1 << i for i, k in enumerate(FLAGS) if opts[k])


def detect(mask):
    return {k: bool(mask & (1 << i)) for i, k in enumerate(FLAGS)}


@dataclass(frozen=True)
class Board:
    index: int
    settings: int
    record: int
    render: int
    large: int
    small: int
    box: int
    resume: int
    dec: int
    inc: int
    down: int
    up: int
    save: int
    load: int
    reset: tuple[int, ...]
    receive: int
    policy: int
    profile: int
    energy: int
    telemetry: int
    shape: int

    @property
    def last(self):
        return 13 if self.shape == 2 else 14


BOARDS = {
    "ad400": Board(
        0x13A,
        0x13E8,
        0x414,
        0x4B76,
        0x5A10,
        0x59C0,
        0x4D48,
        0x4BEE,
        0x5040,
        0x9C62,
        0x505E,
        0x9C9A,
        0xC920,
        0xC03C,
        (0xBECC, 0xCA82),
        0xC136,
        0xE342,
        0x143,
        0x169,
        0x1404,
        0,
    ),
    "ad600pro": Board(
        0x146,
        0x1294,
        0x133C,
        0x4B30,
        0x591C,
        0x58CC,
        0x4C88,
        0,
        0x4F64,
        0x9A08,
        0x4F7E,
        0x9A3C,
        0xC8EC,
        0xBD30,
        (0x52E4,),
        0xC106,
        0xE256,
        0x150,
        0x179,
        0x1838,
        2,
    ),
    "ad1200": Board(
        0x171,
        0x13C8,
        0x12F4,
        0x4BB2,
        0x5B58,
        0x5B08,
        0x501C,
        0x4E6E,
        0x52D6,
        0x9FE0,
        0x52F4,
        0xA018,
        0xC994,
        0xC098,
        (0x55CC,),
        0xC17E,
        0xE598,
        0x17B,
        0x1C9,
        0x1444,
        1,
    ),
}


def build(board, rom, start, mask):
    b = board
    special = b.shape == 2
    code = bytearray(asm.CODE)
    ops = {}

    def old(pc):
        return rom[pc - 0x3000 : pc - 0x3000 + 4]

    def call(pc):
        prior = old(pc)
        target = cm0_dfuse._xpro_decode_bl(prior, F + pc)
        if not BASE <= target < start or cm0_flash.t_bl(F + pc, target) != prior:
            raise ValueError(f"Unexpected studio function at {pc:#x}")
        return target | 1

    def hook(pc, name):
        ops[F + pc] = cm0_flash.t_bl(F + pc, start + asm.OFFSETS[name])

    for name in ("render", "dec", "save", "load", "receive", "policy"):
        hook(getattr(b, name), name)
    hook(b.inc, "inc1200" if b.shape == 1 else "inc")
    for site in b.reset:
        if call(site) != call(b.reset[0]):
            raise ValueError("Different reset targets")
        hook(site, "reset")
    if special:
        if old(b.down) != bytes.fromhex("a576f8bd"):
            raise ValueError("AD600 Pro navigation changed")
        hook(b.down, "wrap")
    else:
        if old(b.down)[:2] != bytes.fromhex("0d20") or old(b.render)[
            1:
        ] != bytes.fromhex("480778"):
            raise ValueError("AD studio navigation changed")
        ops[F + b.down] = bytes([b.last])
        dec = int.from_bytes(old(b.dec)[:2], "little")
        inc = int.from_bytes(old(b.inc)[2:], "little")
        if (dec, inc) not in ((0x7EA1, 0x7EA0), (0x7E61, 0x7E61)):
            raise ValueError("Unknown C.Fn registers")
        struct.pack_into("<H", code, asm.OFFSETS["op_read_dec"], dec)
        struct.pack_into("<H", code, asm.OFFSETS["op_read_inc"], inc)
    if old(b.up)[:2] != bytes((b.last - 1, 0x28)):
        raise ValueError("Unexpected increment limit")
    ops[F + b.up] = bytes([b.last])
    floor = 100 if mask & 4 else 90 if mask & 2 else 80
    values = {
        "index": R + b.index,
        "item": R + b.index,
        "first": b.last,
        "last": b.last,
        "settings": R + b.settings,
        "shape": b.shape,
        "large": F + b.large + 1,
        "small": F + b.small + 1,
        "box": F + b.box + 1,
        "page": call(b.render) if special else 0,
        "continue": F + b.resume + 1 if b.resume else 0,
        "dec": call(b.dec) if special else 0,
        "inc": call(b.inc) if special else 0,
        "record": R + b.record + 0x6C,
        "save": call(b.save),
        "load": call(b.load),
        "reset": call(b.reset[0]),
        "receive": call(b.receive),
        "policy": call(b.policy),
        "profile": R + b.profile,
        "energy": R + b.energy,
        "telemetry": R + b.telemetry,
        "od": mask & 8,
        "limit": floor,
        "multi": floor if special else 80,
    }
    for name, value in values.items():
        struct.pack_into("<I", code, asm.OFFSETS["cfg_" + name], value)
    return bytes(code), ops


def section(did, spec):
    dfu = did == "ad600pro"
    source_size = spec.dfu_size if dfu else spec.image_size
    return Section(
        b"ARX1",
        source_size,
        SIZE,
        BASE,
        LIMIT,
        dfu,
        partial(build, BOARDS[did]),
        pack,
        detect,
    )
