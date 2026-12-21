"""AD100 Pro V1.2. Keep C.Fn, stored address and radio policy independent."""

from __future__ import annotations

import struct

from families import ad100_panel_code as asm
from families import cm0_dfuse, cm0_flash
from families.panel_section import Section

F = 0x08000000
BASE = F + 0x3000
LIMIT = F + 0x1F000
SIZE = 768
PREF = 0x20000036
LEVELS = ("off", "1.1", "1.3")
BITS = (
    "anti_replay",
    "ui_redesign",
    "unlock_512",
    "unlock_1024",
    "overdrive_11",
    "unlock_8192",
)
HOOKS = {
    0x3F12: ("render", "02200223"),
    0x43D2: ("scrollbar", "12782a4c"),
    0x48E2: ("inc", "6e49e07d"),
    0x8AB4: ("dec", "6d48e17d"),
    0x8ADA: ("wrap", "e17570bd"),
    0x980C: ("save", "faf740ff"),
    0xB58E: ("save", "f9f77ff8"),
    0xAD80: ("load", "02f074f8"),
    0x4BA4: ("reset", "0b704870"),
    0xAFCA: ("receive", "01f035fd"),
    0xCA7C: ("policy", "f8f713fa"),
}


def pack(opts):
    return (
        sum(1 << i for i, k in enumerate(BITS) if opts[k])
        | LEVELS.index(opts["overdrive_level"]) << 6
    )


def detect(mask):
    return {k: bool(mask & 1 << i) for i, k in enumerate(BITS)} | {
        "overdrive_level": LEVELS[mask >> 6]
    }


def floor(mask):
    return 130 if mask & 32 else 100 if mask & 8 else 90 if mask & 4 else 80


def build(rom, start, mask):
    def read(off):
        return rom[off - 0x3000 : off - 0x3000 + 4]

    ops = {}
    for pc, (target, guard) in HOOKS.items():
        if read(pc) != bytes.fromhex(guard):
            raise ValueError(f"Unexpected AD100 C.Fn instruction at {pc:#x}")
        ops[F + pc] = cm0_flash.t_bl(F + pc, start + asm.OFFSETS[target])
    if read(0x490C)[:2] != b"\x06\x28":
        raise ValueError("AD100 item count changed")
    ops[F + 0x490C] = b"\x07"
    if mask & 2:
        # The preceding build changes the OLED artwork address with
        # the available power and radio options. Preserve its lock.
        target = cm0_dfuse._xpro_decode_bl(read(0x440C), F + 0x440C) - BASE
        if not 0xD174 - 0x3000 <= target < 0xD35A - 0x3000:
            raise ValueError("Unknown AD100 OLED tail")
        ends = [
            i
            for i in range(target, target + 120, 2)
            if rom[i : i + 4] == b"\x07\xb0\xf0\xbd"
        ]
        if len(ends) != 1:
            raise ValueError("Unexpected AD100 epilogue")
        at = BASE + ends[0]
        ops[at] = cm0_flash.t_bl(at, start + asm.OFFSETS["finish"])
    code = bytearray(asm.CODE)
    values = {
        "art": mask & 2,
        "profile": 0x20000185,
        "energy": 0x200001BE,
        "telemetry": 0x20000D28,
        "receive": F + 0xCA39,
        "policy": F + 0x4EA7,
        "od": int(bool(mask & 16) and mask >> 6 != 0),
        "limit": floor(mask),
        "multi": 80,
    }
    for key, value in values.items():
        struct.pack_into("<I", code, asm.OFFSETS["cfg_" + key], value)
    return bytes(code), ops


SECTION = Section(b"A1RX", 50248, SIZE, BASE, LIMIT, False, build, pack, detect)
