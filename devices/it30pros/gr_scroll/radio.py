"""Offline Gr TX → RX checks for iT30Pro-derived images.

Use verify_radio(image) for the built-in matrix or pass pages=[[10, 13, 15],
[0, 9]], retired=[11]. The inputs are radio addresses (A=10), not mask bits.
We emulate the firmware up to the radio FIFO and after packet reception.
No USB access, UI simulation, over-the-air timing, exposure or TTL validation.
"""

from __future__ import annotations

import struct
from pathlib import Path

from targets import hw
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_SP,
)

BASE = 0x0800C000
END = 0x080FF000
STATE = 0x2001FEA0
RADIO = hw.role
BUF = hw.buf
MODE = hw.shoe_mode
POWER = hw.power
GR = hw.rx_slot
ORDER = tuple(range(10, 16)) + tuple(range(10))
POWER_BY_WIRE = {wire: 25 + i for i, wire in enumerate(ORDER)}
CLEAR_RAM = bytes(0x20000)


def _check(ok, msg):
    if not ok:
        raise AssertionError(msg)


def _emulator(payload, hooks):
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(0x08000000, 0x100000)
    u.mem_write(BASE, payload)
    u.mem_map(0x20000000, len(CLEAR_RAM))

    def intercept(cpu, pc, _size, _data):
        hooks[pc](cpu)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for addr in hooks:
        u.hook_add(UC_HOOK_CODE, intercept, begin=addr, end=addr)
    return u


def _run(u, addr, end=END):
    u.reg_write(UC_ARM_REG_SP, hw.stack)
    u.reg_write(UC_ARM_REG_LR, END | 1)
    u.emu_start(addr | 1, end, count=80000)
    pc = u.reg_read(UC_ARM_REG_PC)
    _check(pc == end, f"0x{addr:08x} stopped at 0x{pc:08x}, expected 0x{end:08x}")


def _mask(wires):
    return sum(1 << ORDER.index(wire) for wire in wires)


def _layout(pages, retired):
    rows = [list(row) for row in pages]
    if not rows or any(len(row) > hw.slots for row in rows):
        raise ValueError("Too many radio addresses per page")
    selected = [wire for row in rows for wire in row if wire is not None]
    if selected != [w for w in ORDER if w in selected]:
        raise ValueError("Use unique radio addresses in ABCDEF0123456789 order")
    padded = [row + [None] * (hw.slots - len(row)) for row in rows]
    if sum(padded, []) != selected + [None] * ((-len(selected)) % hw.slots if selected else hw.slots):
        raise ValueError("Only the last page may have empty trailing slots")
    if retired is None:
        retired = [w for w in (10, 13, 15, 0, 9) if w not in selected]
    retired = list(retired)
    if not set(retired) <= set(ORDER).difference(selected) or len(set(retired)) != len(retired):
        raise ValueError("Retired addresses must be unique and disjoint from the selection")
    return padded, selected, retired


def _emit(tx, frames, selected, retired, bank, slots, test):
    tx.mem_write(0x20000000, CLEAR_RAM)
    tx.mem_write(0x20000078, b"\x04")
    tx.mem_write(RADIO, b"\x03")
    tx.mem_write(hw.camera_id, bytes([hw.camera, 50]))  # zoom 50
    tx.mem_write(MODE, b"\x01")
    tx.mem_write(STATE, bytes((bank, 1, 0)))
    tx.mem_write(STATE + 8, struct.pack("<HH", _mask(selected), _mask(retired)))
    # In the scroll edition the active RF slots are independent
    # of the visible row offset. Test both the first and alternate subsets.
    tx.mem_write(STATE + 0x5C, struct.pack("<H", _mask([w for w in slots if w is not None])))
    # Stale active entries force the sender to consult the mask, not only mode.
    tx.mem_write(STATE + 0x10, b"\x01" * 16)
    tx.mem_write(STATE + 0x20, bytes(POWER_BY_WIRE[w] for w in ORDER))
    for i, wire in enumerate(slots, hw.first):
        tx.mem_write(MODE + 1 + i, b"\x01")
        tx.mem_write(POWER + i, bytes([POWER_BY_WIRE.get(wire, 62)]))
        if wire is not None:
            # Live edits may be newer than the saved copy of this page.
            tx.mem_write(STATE + 0x20 + ORDER.index(wire), b"\x31")
    frames.clear()
    if test:
        _run(tx, hw.test, hw.test_end)  # TEST through the actual D5 09 call
    else:
        _run(tx, hw.full_sync)  # Gr hot-shoe group sync ending with B2 (zoom)
    _check(tx.mem_read(STATE + 2, 1)[0] == 0, "TX lock not released")


def _check_frames(frames, expected, test, context):
    end = b"\xd5\x09" if test else b"\xa9\x50\xb2\x32"
    _check(frames and frames[-1] == end, f"{context}: missing final {end.hex()}")
    # L resets sync mode immediately before the native TEST trigger.
    if hw.device == "it30prol" and test:
        _check(frames.count(b"\xa9\x50\xb3\x00") == 1, "L TEST sync mode")
        frames = [frame for frame in frames if frame != b"\xa9\x50\xb3\x00"]
    actual = set()
    for frame in frames[:-1]:
        if frame == bytes((0xA9, 0x50, 0xC0, hw.camera)):
            continue
        _check(len(frame) == 4 and frame[0] == 0xA9, f"{context}: unexpected frame {frame.hex()}")
        actual.add(tuple(frame[1:]))
    wanted = {(w, key, value) for w, p in expected.items() for key, value in ((0xB1, 1), (0xBC, p))}
    _check(
        actual == wanted,
        f"{context}: missing {sorted(wanted - actual)}, extra {sorted(actual - wanted)}",
    )


def _receive(rx, flashes, frames, expected, test, context):
    for wire in ORDER:
        rx.mem_write(0x20000000, CLEAR_RAM)
        rx.mem_write(RADIO, bytes((4, 0, (wire - 1) % 16)))
        _run(rx, hw.group_inc, hw.group_ret)  # Actual RX dial → radio group and bounded slot
        slot = rx.mem_read(GR, 1)[0]
        _check(hw.first <= slot <= 4 and rx.mem_read(RADIO + 2, 1)[0] == wire, "RX dial selection failed")
        rx.mem_write(hw.ready, b"\x01")  # Flash ready
        rx.mem_write(0x20000078, b"\x04")
        rx.mem_write(MODE, b"\x01")
        rx.mem_write(POWER + slot, b"\x38")  # Previously on, even for retired groups
        flashes.clear()
        # The hot-shoe path under test only prepares groups. Inject a firing
        # command separately as a probe of the RX gate. TEST supplies its own.
        for frame in frames if test else [*frames, b"\xd5\x19"]:
            rx.reg_write(UC_ARM_REG_R4, RADIO)
            rx.reg_write(UC_ARM_REG_R5, 0)
            rx.reg_write(UC_ARM_REG_R6, BUF)
            rx.reg_write(UC_ARM_REG_R7, hw.rx_mode)
            rx.reg_write(UC_ARM_REG_R8, 0x20000078)
            rx.mem_write(BUF, frame.ljust(4, b"\0"))
            _run(rx, hw.rx_cmd, hw.rx_end if frame[0] == 0xA9 else hw.rx_start)
        p = expected.get(wire, 0x38)
        got = (rx.mem_read(MODE, 1)[0] & 3, rx.mem_read(POWER + slot, 1)[0], flashes)
        # Never-selected addresses receive no settings. A pre-armed receiver
        # on such an address is still subject to the shared D5 broadcast.
        want = (1, p, [] if p == 0xFF else ["M"])
        _check(got == want, f"{context} RX {wire:X}: {got!r} != {want!r}")


def verify_radio(image, pages=None, *, retired=None, test_button=False):
    """Raise on any mismatch. Return the number of checked paths and receivers."""
    data = Path(image).read_bytes() if isinstance(image, (str, Path)) else bytes(image)
    if len(data) not in (688128, hw.file_size) or data[:8] != struct.pack("<II", hw.stack, 0x0800C279):
        raise ValueError("Expected an iT30Pro-derived payload or G3 image")
    payload = data[:688128]
    frames, flashes = [], []
    tx = _emulator(
        payload,
        {
            hw.fifo: lambda u: frames.append(bytes(u.mem_read(BUF, 4))),
            hw.trigger_fifo: lambda u: frames.append(bytes(u.mem_read(BUF, 2))),
            hw.delay: lambda _: None,  # delay
        },
    )
    rx = _emulator(
        payload,
        {
            hw.radio_rx: lambda _: None,
            hw.radio_rx_end: lambda _: None,  # GPIO
            hw.manual: lambda _: flashes.append("M"),
            hw.repeat: lambda _: flashes.append("Multi"),
        },
    )
    if pages is not None:
        cases = [(pages, retired)]
    else:
        if retired is not None:
            raise ValueError("Specify pages when overriding retired addresses")
        cases = [
            ([[]], []),
            ([[]], ORDER),
            ([[10]], []),
            ([[15]], [10, 11, 12]),
            ([[9]], None),
            ([[13, 14, 15]], []),
            ([[10, 11, 12], [13, 14, 15]], None),
            ([[10, 15, 0], [9, None, None]], [11, 12, 13, 14]),
            ([[11, 13, 1], [4, 8]], None),
            ([[10, 11, 8], [9]], []),
            ([ORDER[i : i + 3] for i in range(0, 16, 3)], []),
        ]
        if hw.first == 0:
            # C has four external slots, including slot 0.
            cases = [([wires[i:i + 4] for i in range(0, len(wires), 4)] or [[]], removed)
                     for rows, removed in cases
                     for wires in [[w for row in rows for w in row if w is not None]]]
    paths = frame_count = retired_checks = 0
    for page_list, removed in cases:
        rows, selected, removed = _layout(page_list, removed)
        expected = {w: POWER_BY_WIRE[w] for w in selected}
        expected.update({w: 0xFF for w in removed})
        for bank, slots in enumerate(rows):
            for test in [False, True] if test_button else [False]:
                ctx = f"{'TEST' if test else 'Gr'} mask={_mask(selected):04x} retired={_mask(removed):04x} page={bank}"
                _emit(tx, frames, selected, removed, bank, slots, test)
                _check_frames(frames, expected, test, ctx)
                _receive(rx, flashes, frames, expected, test, ctx)
                paths += 1
                frame_count += len(frames)
                retired_checks += len(removed)
    return dict(
        layouts=len(cases),
        tx_paths=paths,
        frames=frame_count,
        rx_checks=paths * 16,
        retired_mute_checks=retired_checks,
    )
