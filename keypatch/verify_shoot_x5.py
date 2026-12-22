"""Replay the iT32 dock exchange and detached X5 radio preparation."""

from __future__ import annotations

import hashlib
from itertools import product
import unittest

import target_identity

import verify_hss as h
from families import it32_direct, shoot_x5
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R8,
    UC_ARM_REG_SP,
)

from devices import load

F = 0x08000000
R = 0x20000000
# D0 receiver and its UART, delay, timer reset and release functions.
# Execute the checksum, changed-byte detection and decoder themselves.
_RX = (
    (0x6F08, 0x6AA4, (0x716E, 0x6B24, 0x6BBA, 0x6B98, 0x689C, 0x71AC)),
    (0x71D8, 0x6E14, (0x7436, 0x6E94, 0x6F2A, 0x6F08, 0x6C18, 0x7474)),
    (0x67D8, 0x6414, (0x6A6A, 0x6494, 0x652A, 0x6508, 0x6204, 0x6AA8)),
    (0x78E0, 0x7440, (0x7B42, 0x74C0, 0x7556, 0x7534, 0x7244, 0x7B80)),
    (0x85EC, 0x80C8, (0x89D2, 0x8198, 0x827E, 0x8258, 0x7E64, 0x8A10)),
    (0x72B0, 0x6EF8, (0x750E, 0x6F78, 0x700E, 0x6FEC, 0x6C70, 0x754C)),
    (0x79DC, 0x753C, (0x7C3E, 0x75BC, 0x7652, 0x7630, 0x7368, 0x7C7C)),
)
_CHECKSUM = {"it32": 0x287F4, "it32r": 0x287AC, "it32_wz": 0x28888}


def _cpu(base, image):
    u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    u.mem_map(F, 0x100000)
    u.mem_map(R, 0x20000)
    u.mem_map(0x10000000, 0x10000)
    u.mem_write(base, image)
    return u


def _run(u, pc, stop=R + 0x10000):
    u.reg_write(UC_ARM_REG_SP, R + 0xF000)
    u.reg_write(UC_ARM_REG_LR, (R + 0x10000) | 1)
    u.emu_start(pc | 1, stop, count=10000)
    if u.reg_read(UC_ARM_REG_PC) != stop:
        raise AssertionError(f"stopped at {u.reg_read(UC_ARM_REG_PC):#x} from {pc:#x}")


def _dock(d, c, brand, active, role=1, multi=False):
    first = int(brand != 1)
    h._put(c, R + 0xBC, brand)
    h._put(c, R + 0x828, 3)
    if d == "it32_wz":
        h._put(c, R + 0x1FF94, int(active))
    else:
        h._put(c, 0x1000FF84, 0xA5 if active else 0)
    sp = R + 0xF000
    c.reg_write(UC_ARM_REG_R8, sp)
    params = bytearray([role << 4, 0, 2 if multi else 1, 0, 0x11, 0, 0x8A, 3, 0xE3, 0, 30, 5, 15])
    params.extend([1, 51] * first + [0, 0, 1, 52, 2, 53, 1, 54] + [2, 55] * (1 - first))
    c.mem_write(sp, bytes(params) + b"\0")
    c.reg_write(UC_ARM_REG_R0, 0xFF)
    at = load(d).SPEC.pogo_id_va + 0x70
    _run(c, at, at + 8)
    checksum = F + _CHECKSUM[d]
    _run(c, checksum, checksum + 30)
    return bytes(c.mem_read(sp, 24))


class _Shoe:
    def __init__(self, i, image, slot):
        self.u = u = _cpu(slot.sub_base, image[slot.file_off : slot.file_off + slot.sub_len])
        entry, uart, stubs = _RX[i]
        self.entry = F + entry
        self.frames = []
        self.uart = iter(())
        fifo = F + it32_direct._SLOTS[i][3] + 20

        def stub(c, pc, size, ctx):
            if pc == fifo:
                self.frames.append(bytes(c.mem_read(c.reg_read(UC_ARM_REG_R3), 4)))
                c.reg_write(UC_ARM_REG_PC, (pc + 4) | 1)
                return
            if pc == F + uart:
                c.reg_write(UC_ARM_REG_R0, next(self.uart))
            c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR) | 1)

        for pc in {F + x for x in (*stubs, uart)} | {slot.delay_va, fifo}:
            u.hook_add(UC_HOOK_CODE, stub, begin=pc, end=pc)

    def receive(self, data):
        self.uart = iter(data)
        _run(self.u, self.entry)
        return self.u.reg_read(UC_ARM_REG_R0)

    def shoot(self, pc, sync):
        self.frames.clear()
        u = self.u
        u.reg_write(UC_ARM_REG_R0, 0x50)
        u.reg_write(UC_ARM_REG_R1, 0xB3)
        u.reg_write(UC_ARM_REG_R2, sync)
        _run(u, F + pc, F + pc + 4)
        return self.frames


# Screen renderer entry and component selector, relative to the pinned main image.
# Stop before drawing or performing I/O. The screen and selector read *different*
# fields, so exercise mismatches too. A display string is not an image key.
_HOST_PATHS = {
    "it32": (0x8031A40, 0x803E714),
    "it32r": (0x8031A00, 0x803E6D0),
    "it32_wz": (0x8031C04, 0x803E8D8),
}


class Detach(unittest.TestCase):
    def test_component_selection_and_display(self):
        for did, (screen, select) in _HOST_PATHS.items():
            m = load(did)
            original = h._original(did)
            base = m.DEVICE["base"]
            identity = target_identity.identify(m.DEVICE)
            for image in (original, m.apply(original, 0x5261)[0]):
                u = _cpu(base, image)
                h._put(u, R + 0xA53, 1)
                for i, (mount, *_) in enumerate(it32_direct._SLOTS):
                    sub = m.SPEC.x5_subs[i]
                    digest = hashlib.sha256(original[sub.file_off:sub.file_off + sub.sub_len]).hexdigest()
                    h._put(u, R + 0xBC, mount)
                    h._put(u, R + 0xA2F, int(i == 6))
                    for variant, generation in product((0, 1), repeat=2):
                        with self.subTest(host=did, slot=i, variant=variant, generation=generation):
                            h._put(u, R + 0x11E, generation)
                            h._put(u, R + 0xA31, variant)
                            _run(u, screen, screen + 0x7A)
                            ptr = u.reg_read(UC_ARM_REG_R1)
                            label = bytes(u.mem_read(ptr, 32)).split(b"\0")[0].decode()
                            expected = "-CNSOF-L"[mount] + ("m" if variant and mount == 1 else "")
                            self.assertTrue(label.endswith(("X5II " if generation else "X5 ") + expected))
                            _run(u, select, select + 0x84)
                            address = int.from_bytes(u.mem_read(R + 0xA58, 4), "little")
                            self.assertEqual(address, base + sub.file_off)
                            self.assertEqual(target_identity.resolve_component(identity, digest)["id"], f"X5-{i}")
            self.assertIsNone(target_identity.resolve_component(identity, "C"))
            self.assertIsNone(target_identity.resolve_component(identity, "X5 Cm"))
            self.assertIsNone(target_identity.resolve_component(identity, "0" * 64))

    def test_dock(self):
        for d in _CHECKSUM:
            m = load(d)
            with self.subTest(model=d):
                image = m.apply(h._original(d), 0x5261)[0]
                c = _cpu(m.DEVICE["base"], image)
                for i, slot in enumerate(m.SPEC.x5_subs):
                    with self.subTest(slot=i):
                        a = _Shoe(i, image, slot)
                        brand = it32_direct._SLOTS[i][0]
                        for active in (False, True, False):
                            data = _dock(d, c, brand, active)
                            self.assertEqual(data[6:10], bytes([0x8A, 3, 0xE3 + 0x10 * active, 31]))
                            self.assertEqual((sum(data[:-1]) + 0xD1) & 255, data[-1])
                            self.assertEqual(a.receive(data), 0)
                            bad = bytearray(data)
                            bad[8] ^= 16
                            self.assertEqual(a.receive(bad), 1)
                            for pc in shoot_x5.SHOES[i].prep:
                                for sync in (0, 1):
                                    want = [bytes([0xA9, 80, 0xB3, sync])]
                                    if active:
                                        want += list(
                                            map(
                                                bytes.fromhex,
                                                (
                                                    "a90ab100",
                                                    "a90bb101",
                                                    "a90bbc34",
                                                    "a90cb101",
                                                    "a90cbcff",
                                                ),
                                            )
                                        )
                                        if d != "it32_wz" or brand == 1:
                                            want += list(
                                                map(bytes.fromhex, ("a90db101", "a90dbc36"))
                                            )
                                    self.assertEqual(a.shoot(pc, sync), want)
                        for role, multi in ((2, False), (1, True)):
                            self.assertEqual(a.receive(_dock(d, c, brand, True, role, multi)), 0)
                            self.assertEqual(
                                a.shoot(shoot_x5.SHOES[i].prep[0], 1), [bytes.fromhex("a950b301")]
                            )


if __name__ == "__main__":
    unittest.main()
