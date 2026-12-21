"""Exercise the iT30Pro settings code entirely in Unicorn.

The new image packs its 80-byte settings in RAM. We place that record in
emulated Flash, clear RAM, and run the complete settings loader of both the
new image and the unmodified stock image. No USB or real Flash access.
"""

from __future__ import annotations

import hashlib
import struct
from importlib import import_module

from targets import hw
from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

STOCK_SHA256 = import_module("devices." + hw.device).SPEC.file_sha256
BASE = 0x0800C000
END = 0x080FF000
FACTORY = hw.factory
PACK = hw.pack
LOAD = hw.load
FLASH_PAGE = 0x0800B800
BUFFER = hw.record
RX_BUFFER = hw.rx_record
RADIO = hw.role
STATE = 0x2001FEA0
MODE = hw.mode
POWER = hw.power
FEC = hw.fec
ENABLED = hw.enabled
KEY_AND_OPT = 0x2001FF58
LOADED = STATE + 0x59
DEFAULT_MASK = hw.initial
AVAILABLE = 0x03BF  # A-F, 1-3 at their original group indices
RAM = bytes(0x20000)


def _check(condition, message):
    if not condition:
        raise AssertionError(message)


def _cpu(image):
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(0x08000000, 0x100000)
    u.mem_write(BASE, image[:688128])
    u.mem_map(0x20000000, len(RAM))
    u.mem_map(0x40023000, 0x1000)  # FLASH_SR is written during the record scan.
    return u


def _run(u, address, r0=0):
    sp = hw.stack
    u.reg_write(UC_ARM_REG_R0, r0)
    u.reg_write(UC_ARM_REG_LR, END | 1)
    u.reg_write(UC_ARM_REG_SP, sp)
    u.emu_start(address | 1, END, count=80000)
    pc = u.reg_read(UC_ARM_REG_PC)
    _check(
        pc == END and u.reg_read(UC_ARM_REG_SP) == sp,
        f"unbalanced return from {address:#010x} at {pc:#010x}",
    )


def _pack(u, dest=BUFFER):
    u.mem_write(dest, b"\xcc" * 80)
    live = bytes(u.mem_read(MODE, ENABLED + 5 - MODE))
    _run(u, PACK, dest)
    _check(u.mem_read(MODE, len(live)) == live, "packing altered live lamp settings")
    record = bytes(u.mem_read(dest, 80))
    _check(record[0] == 0x5A, "invalid settings header")
    return record


def _boot(u, record):
    u.mem_write(0x20000000, RAM)
    u.mem_write(FLASH_PAGE, b"\xff" * 0x800)
    u.mem_write(FLASH_PAGE, record)
    _run(u, LOAD)
    _check(u.mem_read(hw.read_record, 80) == record, "loader did not select the test record")


def _mask(u):
    return struct.unpack("<H", u.mem_read(STATE + 8, 2))[0]


def _seed(u, mask, page):
    """Give live slots different values from the shadow to detect stale saves."""
    u.mem_write(0x20000000, RAM)
    _run(u, FACTORY)
    u.mem_write(RADIO, b"\x03")
    u.mem_write(STATE, bytes((page, 1)))
    u.mem_write(STATE + 8, struct.pack("<H", mask))
    u.mem_write(LOADED, b"\x01")  # Page has been loaded into native Gr slots.
    groups = [i for i in range(16) if mask & (1 << i)]
    visible = groups[hw.slots * page : hw.slots * (page + 1)]
    u.mem_write(STATE + 0x5C, struct.pack("<H", sum(1 << i for i in visible)))
    # Removing a group explicitly switches it off and keeps its own levels.
    # C's stock loader accepts only its native thirds (0, 3, 5, 8, ...).
    fec_values = (0, 2, 4, 6, 8, 10, 12, 14) if hw.first else (0, 3, 5, 8, 11, 13, 16, 19)
    shadow = [(i % 2 if i in groups else 2, 20 + i, fec_values[i % 4]) for i in range(16)]
    for column, offset in enumerate((0x10, 0x20, 0x40)):
        u.mem_write(STATE + offset, bytes(row[column] for row in shadow))
    for slot in range(hw.first, 4):
        if slot - hw.first < len(visible):
            i = visible[slot - hw.first]
            shadow[i] = ((i + 1) % 2, 40 + i, fec_values[4 + i % 4])
            mode, power, fec = shadow[i]
        else:
            mode, power, fec = 2, 70, 0
        for addr, val in ((MODE, mode), (POWER, power), (FEC, fec), (ENABLED, int(mode != 2))):
            u.mem_write(addr + slot, bytes([val]))
    return shadow


def _verify_record(u, stock, mask, page):
    ctx = f"mask={mask:04x} page={page}"
    expected = _seed(u, mask, page)
    raw = _pack(u, RX_BUFFER)
    record = _pack(u)
    _check(record[0x2D] >> 1 == 0x20, f"{ctx} missing settings marker")
    encoded = sum(((record[0x29 + i] >> 1) & 15) << (4 * i) for i in range(4))
    _check(encoded == mask, f"{ctx} encoded {encoded:04x}")
    crc = 0x63
    for byte in mask.to_bytes(2, "little") + bytes([0x80]):
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8C if crc & 1 else 0)
    stored = sum(((record[0x29 + i] >> 5) & 3) << (2 * i) for i in range(4))
    _check(crc == stored, f"{ctx} bad mask CRC {stored:02x}, expected {crc:02x}")
    protected = set(range(0x29, 0x2E)) | {
        base + i for base in (0x10, 0x1F, 0x24) for i in range(hw.first, 4)
    }
    _check(
        all(a == b for i, (a, b) in enumerate(zip(raw, record)) if i not in protected),
        f"{ctx} unrelated settings modified",
    )
    _check(all(b in (0, 1) for b in raw[0x29:0x2E]), f"{ctx} RX snapshot polluted")
    for i in ((0, 4) if hw.first else (4,)):
        _check(record[0x29 + i] & 1 == raw[0x29 + i], f"{ctx} changed native flag {i}")
    for i in range(hw.slots):
        mode, power, fec = expected[i]
        selected = bool(mask & (1 << i))
        actual = (record[0x1F + hw.first + i], record[0x10 + hw.first + i], record[0x24 + hw.first + i])
        if selected:
            _check(actual == expected[i], f"{ctx} saved {chr(65 + i)} {actual} != {expected[i]}")
        else:
            _check(
                actual[0] == 2 and actual[1] in (70, power) and actual[2] in (0, fec),
                f"{ctx} values leaked into disabled {chr(65 + i)} {actual}",
            )
        _check(
            record[0x29 + hw.first + i] & 1 == int(selected and mode != 2),
            f"{ctx} bad enable bit for {chr(65 + i)}",
        )

    # Stock must see only its native groups and each flag's least significant bit.
    _boot(stock, record)
    for addr, offset in ((MODE, 0x1F), (POWER, 0x10), (FEC, 0x24)):
        _check(
            stock.mem_read(addr + hw.first, hw.slots) == record[offset + hw.first : offset + 4],
            f"{ctx} stock rollback changed groups at {addr:#x}",
        )
    _check(
        stock.mem_read(ENABLED, 5) == bytes(x & 1 for x in record[0x29:0x2E]),
        f"{ctx} stock loader did not strip metadata",
    )

    _boot(u, record)
    active = mask & AVAILABLE
    _check(_mask(u) == active, f"{ctx} boot restored {_mask(u):04x}")
    _check(
        u.mem_read(STATE + 1, 1)[0] and u.mem_read(LOADED, 1)[0],
        f"{ctx} failed to initialize active Gr slots on startup",
    )
    _check(u.mem_read(STATE, 1)[0] == 0, f"{ctx} stale page after boot")
    _check(all(x in (0, 1) for x in u.mem_read(ENABLED, 5)), f"{ctx} unsanitized flags")
    groups = [i for i in range(16) if active & (1 << i)]
    for slot, i in enumerate(groups[:hw.slots], hw.first):
        actual = tuple(u.mem_read(addr + slot, 1)[0] for addr in (MODE, POWER, FEC))
        if i < hw.slots:
            _check(actual == expected[i], f"{ctx} reboot {chr(65 + i)} {actual} != {expected[i]}")
        else:
            _check(actual[0] == 2, f"{ctx} extra group {i} active after restart")
    _check(
        u.mem_read(STATE + 0x10 + hw.slots, 16 - hw.slots) == b"\x02" * (16 - hw.slots),
        f"{ctx} extra group shadow active after restart",
    )
    if active != mask:
        # A valid record written by the former 16-key version must be
        # checked with its original CRC before filtering unused groups.
        new_record = _pack(u)
        archived = sum(((new_record[0x29 + i] >> 1) & 15) << (4 * i) for i in range(4))
        _check(archived == mask, f"{ctx} invisible groups silently erased")
        _boot(u, new_record)
        _check(_mask(u) == active, f"{ctx} obsolete groups revived on second boot")
        record = new_record
    _check(_pack(u) == record, f"{ctx} settings drifted after a cold boot")
    return record


def _verify_modes(u):
    """A saved selector may also be loaded with the lamp in local, RX, or Multi."""
    cases = ((0, 0), (4, 1), (3, 2))
    for radio, mode in cases:
        _seed(u, 0x3F, 1)
        u.mem_write(RADIO, bytes([radio]))
        u.mem_write(MODE - 1, bytes([mode]))
        u.mem_write(KEY_AND_OPT, b"\x02\x01")
        # Multi's independent group enables must not be derived from Gr modes.
        flags = b"\x00\x01\x00\x01\x01"
        u.mem_write(ENABLED, flags)
        record = _pack(u)
        _boot(u, record)
        ctx = f"radio={radio} mode={mode}"
        _check(_mask(u) == 0x3F and not u.mem_read(LOADED, 1)[0], f"{ctx} premature Gr load")
        _check(u.mem_read(ENABLED, 5) == flags, f"{ctx} independent flags overwritten")
        _check(u.mem_read(KEY_AND_OPT, 2) == b"\x02\x01", f"{ctx} enhancement options lost")
        _check(_pack(u) == record, f"{ctx} non-Gr record drifted on boot")
    return len(cases)


def verify_settings(original: bytes, image: bytes) -> dict:
    """Raise on any settings mismatch. Return verification counts."""
    if len(image) not in (688128, hw.file_size) or image[:8] != struct.pack("<II", hw.stack, 0x0800C279):
        raise ValueError("Expected an iT30Pro-derived payload or G3 image")
    _check(hashlib.sha256(original).hexdigest() == STOCK_SHA256, "wrong stock rollback image")
    stock, u = _cpu(original), _cpu(image)
    _run(stock, FACTORY)
    _boot(u, _pack(stock))
    _check(_mask(u) == DEFAULT_MASK, "unmarked stock record did not restore the native groups")
    inactive = _verify_modes(u)
    cases = (
        DEFAULT_MASK,
        0,
        1,
        2,
        4,
        0x20,
        0x8000,
        0x38,
        0x3F,
        0x2A,
        0xC023,
        0xAA55,
        0xFFFF,
        0x40,
        0x80,
        0x100,
        0x200,
        0x380,
        0xFC40,
        0x2A1,
        AVAILABLE,
    )
    count = 0
    for mask in cases:
        for page in range(max(1, (mask.bit_count() + hw.slots - 1) // hw.slots)):
            record = _verify_record(u, stock, mask, page)
            count += 1

    # Invalidate each saved selection bit, each check bit, and the marker.
    corrupt = [(0x29 + i, bit) for i in range(4) for bit in range(1, 7)] + [(0x2D, 1)]
    for offset, bit in corrupt:
        bad = bytearray(record)
        bad[offset] ^= 1 << bit
        _boot(u, bytes(bad))
        _check(_mask(u) == DEFAULT_MASK, f"bad data accepted at offset {offset:#x}, bit {bit}")
    _seed(u, 0xFFFF, 5)
    _run(u, FACTORY)
    _check(_mask(u) == DEFAULT_MASK and u.mem_read(STATE, 1)[0] == 0, "factory reset kept old groups")
    fresh = _pack(u)
    _check(fresh[0x29:0x2E] == b"\x01\x00\x00\x00\x00", "factory flags have stale metadata")
    _boot(u, fresh)
    _check(_mask(u) == DEFAULT_MASK, "factory reset did not survive restart")
    return dict(
        masks=len(cases),
        records=count,
        stock_rollbacks=count,
        corrupt_fallbacks=len(corrupt),
        inactive_modes=inactive,
        stock_import=True,
        factory_reset=True,
    )
