"""Exact pixel, C.Fn, RF and settings regression for compact monochrome masters."""

from __future__ import annotations

import hashlib
import unittest
from functools import lru_cache
from itertools import product
from pathlib import Path

import speedlite_cm0_native_ttl as engine
from families import cm0_speedlite as family
from families import speedlite_menu as menu
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR as LR
from unicorn.arm_const import UC_ARM_REG_PC as PC
from unicorn.arm_const import UC_ARM_REG_R0 as R0
from unicorn.arm_const import UC_ARM_REG_SP as SP
from verify_hss import _original

from devices import load

FLASH = 0x08000000
STACK = 0x20004000
MODELS = tuple(
    line + mount
    for line, letters in (("v1", "csnfop"), ("v1pro", "cnsfo"), ("v860iii", "csnfo"))
    for mount in letters
)


def cpu(image):
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.mem_map(FLASH, 0x20000)
    u.mem_map(0x20000000, 0x5000)
    u.mem_write(menu.BASE, image)
    return u


def call(u, addr, *args, end=FLASH):
    for i in range(4):
        u.reg_write(R0 + i, args[i] if i < len(args) else 0)
    u.reg_write(LR, FLASH | 1)
    u.reg_write(SP, STACK)
    u.emu_start(addr | 1, end, count=250000)
    if u.reg_read(PC) != end or u.reg_read(SP) != STACK:
        raise AssertionError(
            f"{addr:#x} stopped at {u.reg_read(PC):#x} SP {u.reg_read(SP):#x}"
        )
    return u.reg_read(R0)


@lru_cache(maxsize=16)
def board(did):
    m = load(did)
    raw = _original(did)
    spec = m.SPEC
    image = m.apply(raw, 0x3112)[0]
    dm = family._discover_dotmatrix_sites(raw)
    ext = family._discover_extended_sites(raw, spec, dm)
    start = (menu.word(raw, spec["draw_glyph16"] + 96) + 3) & ~3
    symbols = {name: start + off for name, off in menu.blob.OFFSETS.items()}
    return raw, image, spec, dm, ext, symbols


class SpeedlightMenu(unittest.TestCase):
    def test_labels_and_source(self):
        self.assertEqual(len(MODELS), 16)
        src = Path(__file__).resolve().parents[1] / "devices/v1s/controls/panel.S"
        self.assertEqual(
            hashlib.sha256(src.read_bytes()).hexdigest(), menu.blob.SOURCE_SHA256
        )
        self.assertEqual(hashlib.sha256(menu.blob.CODE).hexdigest(), menu.blob.SHA256)
        self.assertEqual(menu.FLAG, family.PROTOCOL_FLAGS_OFFSET)
        for mask in range(16):
            rows = list(menu.rows(mask))
            self.assertEqual(sum(r[0] for r in rows), mask)
            self.assertTrue(all(len(r) == 16 for r in rows))

    def test_each_native_glyph_and_shift(self):
        for did in MODELS:
            with self.subTest(device=did):
                raw, image, spec, dm, ext, _ = board(did)
                before, after = cpu(raw), cpu(image)
                fb = dm["fb_addr"]
                area = bytes((i * 13 + 7) & 255 for i in range(336 + 12))
                for site, _, count, _ in menu.draw_sites(spec, ext):
                    for g in range(count):
                        for shift in range(8) if site == spec["draw_glyph16"] else (0,):
                            for u in (before, after):
                                u.mem_write(fb - 6, area)
                                call(u, site, 0, 70, g, shift)
                            self.assertEqual(
                                after.mem_read(fb - 6, len(area)),
                                before.mem_read(fb - 6, len(area)),
                                (did, site, g, shift),
                            )

    def test_native_records_and_legacy(self):
        for did in MODELS:
            _raw, image, spec, _, ext, _ = board(did)
            u = cpu(image)
            sb = spec["settings_base"]
            save = ext["fs0f_hook_site"] + (8 if ext["fs0f_kind"] == "pro" else 6)
            read = ext["fl_entry"] + 0x74
            record = 0x20003000
            original = bytes((i * 11 + 4) % 251 for i in range(80))
            k = ext["key_idx"]
            for flags, shoot, skip in product(range(16), (0, 1), (0, 1)):
                with self.subTest(device=did, flags=flags, shoot=shoot, skip=skip):
                    old = bytearray(16)
                    old[k : k + 3] = bytes([2, skip, shoot])
                    old[15] = flags
                    u.mem_write(sb, bytes(old))
                    u.mem_write(record, original)
                    call(u, save, record, record + 80, end=save + 234)
                    data = bytes(u.mem_read(record, 80))
                    self.assertEqual(
                        (data[:16], data[60:]), (original[:16], original[60:])
                    )
                    idx = 46 + k + 1
                    if not flags:
                        self.assertEqual(
                            data[idx], skip + (0xA4 if shoot and k == 12 else 0)
                        )
                    u.mem_write(sb, b"\0" * 15 + b"\xff")
                    call(u, read, record + 80, record, end=read + 230)
                    self.assertEqual(u.mem_read(sb, 16), old)
                    for bit in range(8):
                        u.mem_write(record + idx, bytes([data[idx] ^ (1 << bit)]))
                        call(u, read, record + 80, record, end=read + 230)
                        self.assertEqual(u.mem_read(sb + 15, 1), b"\0")

    def test_highlight_follows_edit_and_hold(self):
        for did in MODELS:
            with self.subTest(device=did):
                _, image, spec, dm, ext, _ = board(did)
                u = cpu(image)
                fb = dm["fb_addr"]
                selection = spec["cfn_idx_ram"]
                flags = spec["settings_base"] + menu.FLAG
                u.mem_write(selection + 1, b"\3")
                u.mem_write(ext["sa_gmode"], b"\1" * 4)
                u.mem_write(ext["sa_gpwr"], bytes([60, 60, 100, 60]))
                for i in range(4):
                    u.mem_write(selection, bytes([ext["opt_idx"] + 2 + i]))
                    for edit in (0, 1):
                        u.mem_write(spec["val_edit_ram"], bytes([edit]))
                        for mask in (0, 15):
                            u.mem_write(flags, bytes([mask]))
                            u.mem_write(fb, b"\0" * 2016)
                            call(u, ext["cfn_entry"])
                            area = bytes(u.mem_read(fb, 2016))
                            self.assertTrue(any(area[:336]))
                            self.assertEqual(any(area[1680:]), mask == 0)
                            for row in range(4):
                                offset = (row + 1) * 336
                                for col in range(2):
                                    x = offset + col * 84 + 4
                                    self.assertEqual(
                                        area[x],
                                        255 if (row == i and col == edit) else 0,
                                    )
                                    self.assertTrue(any(area[x : x + 70]))

    def test_hold_excludes_local_head(self):
        for did in MODELS:
            _, image, spec, dm, ext, _ = board(did)
            with self.subTest(device=did):
                u = cpu(image)
                u.mem_write(spec["cfn_idx_ram"], bytes([ext["opt_idx"] + 2, 3]))
                u.mem_write(ext["sa_gmode"], bytes([1, 2, 2, 2]))
                u.mem_write(ext["sa_gpwr"], bytes([100, 30, 30, 30]))
                call(u, ext["cfn_entry"])
                self.assertEqual(
                    any(u.mem_read(dm["fb_addr"] + 1680, 336)), bool(ext["is_canon"])
                )

    def test_output_limits_master_and_local(self):
        for did in MODELS:
            with self.subTest(device=did):
                raw, image, spec, dm, ext, sites = board(did)
                u = cpu(image)
                flags = spec["settings_base"] + menu.FLAG
                role = spec["cfn_idx_ram"] + 1
                for master, full in product((False, True), repeat=2):
                    u.mem_write(role, bytes([3 if master else 0]))
                    u.mem_write(flags, bytes([12 if full else 0]))
                    u.mem_write(0x200000FC, b"\0")
                    allow = not master or full
                    self.assertEqual(
                        call(u, sites["step"], 1, 80, 1), 81 if allow else 80
                    )
                    self.assertEqual(
                        call(u, sites["step"], 1, 77, 10), 87 if allow else 80
                    )
                    self.assertEqual(call(u, sites["step"], 0, 1, 1), 0)
                    self.assertEqual(u.mem_read(0x200000FC, 1), b"\0")
                    self.assertEqual(call(u, sites["step"], 0, 0, 1), 0)
                    self.assertEqual(u.mem_read(0x200000FC, 1)[0], int(allow))
                    self.assertEqual(call(u, sites["step"], 1, 0, 1), 0 if allow else 1)
                    u.mem_write(ext["sa_gmode"], b"\1" * 4)
                    u.mem_write(ext["sa_gpwr"], bytes([78, 75, 80, 70]))
                    call(u, sites["together"], 1, 1)
                    want = [79, 76, 81, 71] if allow else [78, 75, 80, 70]
                    self.assertEqual(u.mem_read(ext["sa_gpwr"], 4), bytes(want))
                info = engine.discover_native_ttl_sites(raw, spec, dm, ext)
                frames = []

                def fifo(uc, *_, frames=frames, info=info):
                    frames.append(tuple(uc.mem_read(info["tx_buf_ram"], 4)))
                    uc.reg_write(PC, uc.reg_read(LR))

                u.hook_add(
                    UC_HOOK_CODE, fifo, begin=info["rf_tx_4b"], end=info["rf_tx_4b"]
                )
                for mask in range(16):
                    u.mem_write(flags, bytes([mask]))
                    for cmd, value, latch in [
                        (188, 0, 0),
                        (188, 0, 1),
                        (188, 80, 0),
                        (188, 100, 0),
                        (188, 101, 0),
                        (188, 255, 1),
                        (185, 60, 1),
                        (224, 33, 0),
                        (229, 31, 0),
                    ]:
                        frames.clear()
                        u.mem_write(0x200000FC, bytes([latch]))
                        call(u, ext["rf_tx_a9"], int(not ext["is_canon"]), cmd, value)
                        if cmd in (224, 229) and not mask & menu.TX:
                            self.assertFalse(frames)
                            continue
                        if cmd == 188:
                            if latch and value == 0:
                                value = 254 if mask & menu.OD else 255
                            elif value > 100 or (value > 80 and not mask & menu.LOW):
                                value = 255
                        self.assertEqual(frames, [(169, 10, cmd, value)])

    def test_all_valid_remote_levels(self):
        for did, low, od in product(MODELS, (False, True), (False, True)):
            with self.subTest(device=did, low=low, od=od):
                raw, _, _, dm, ext, _ = board(did)
                image = load(did).apply(
                    raw, 0x3112, options={"unlock_1024": low, "overdrive_11": od}
                )[0]
                u = cpu(image)
                for val in range(256):
                    call(u, ext["rx_a9"], 10, 188, val)
                    want = (
                        min(val, 100 if low else 80)
                        if val <= 130
                        else (0 if val == 254 else 255)
                    )
                    self.assertEqual(u.mem_read(ext["sa_gpwr"], 1)[0], want, val)

                # Follow an actual M row through FE, OFF and a normal update.
                # A latched OD bit is not proof that the driver fired.
                u.mem_write(ext["sa_gmode"], b"\x01" * 5)
                for code, value, flag in ((0, 0, 0), (254, 0, od), (255, 255, od),
                                          (17, 17, 0), (131, 255, 0)):
                    call(u, ext["rx_a9"], 10, 188, code)
                    self.assertEqual(u.mem_read(ext["sa_gpwr"], 1)[0], value)
                    self.assertEqual(u.mem_read(family._OD11_FLAG_ADDR, 1)[0], flag)
                    self.assertEqual(u.mem_read(ext["sa_gmode"], 1)[0], 1)
                    if value == 0:
                        # Exercise both local pulse lookups with the actual RX
                        # flag still in RAM. OFF is not a valid lookup index.
                        expected = dm["overdrive_us"] if flag else dm["oem_top"]
                        for _, address, _ in dm["twin_hooks"]:
                            self.assertEqual(call(u, address, 100 if low else 80, 0), expected)

    def test_rx_preference_and_group_filter(self):
        for did in MODELS:
            with self.subTest(device=did):
                _, image, spec, _, ext, _ = board(did)
                flags = spec["settings_base"] + menu.FLAG
                u = cpu(image)
                for mode in range(16):
                    u.mem_write(flags, bytes([mode]))
                    u.mem_write(0x200000FA, b"\0" * 6)
                    u.mem_write(ext["nttl_ttl_ram"], b"\x78")
                    rx = ext["rx_a9"]
                    call(u, rx, 11, 0xE5, 10)
                    self.assertEqual(u.mem_read(ext["nttl_ttl_ram"], 1)[0], 120)
                    call(u, rx, 10, 0xB9, 33)
                    call(u, rx, 80, 0xE0, 0x20)
                    call(u, rx, 10, 0xE5, 50)
                    self.assertEqual(
                        u.mem_read(ext["nttl_ttl_ram"], 1)[0],
                        33 if mode & menu.RX else 50,
                    )
                    self.assertEqual(
                        u.mem_read(0x200000FA, 1)[0], 0 if mode & menu.RX else 32
                    )
                    call(u, rx, 10, 0xB9, 22)
                    self.assertEqual(u.mem_read(ext["nttl_ttl_ram"], 1)[0], 22)
                    for value in (
                        0,
                        80,
                        100,
                        101,
                        120,
                        129,
                        130,
                        131,
                        178,
                        253,
                        254,
                        255,
                    ):
                        u.mem_write(ext["sa_gpwr"], b"\x11" * 5)
                        call(u, rx, 11, 0xBC, value)
                        self.assertEqual(u.mem_read(ext["sa_gpwr"], 5), b"\x11" * 5)
                        call(u, rx, 10, 0xBC, value)
                        expected = (
                            min(value, 100)
                            if value <= 130
                            else (0 if value == 254 else 255)
                        )
                        self.assertEqual(u.mem_read(ext["sa_gpwr"], 1)[0], expected)


if __name__ == "__main__":
    unittest.main()
