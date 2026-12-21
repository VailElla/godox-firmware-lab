"""Native XPro menu, settings, LCD and downstream A9 tests on all six variants."""

from __future__ import annotations

import hashlib
import unittest
from functools import lru_cache
from itertools import product
from pathlib import Path
from unittest.mock import patch

import cm0_dfuse_native_ttl as native
import verify_shoot_trigger as burst
from dfuse import unpack_dfu
from families import cm0_dfuse
from families import xpro_panel as panel
from unicorn.arm_const import UC_ARM_REG_XPSR
from verify_panel_ui import R0, R1, R2, R3, SP, F, R, _original, _Panel

from devices import load


@lru_cache(maxsize=24)
def build(did, linear=True):
    m = load(did)
    source = _original(did)
    output = m.apply(source, 0x6523, options={"native_ttl": linear})[0]
    if len(source) != len(output):
        raise AssertionError("container size changed")
    if did == "xprop":
        return source, output
    return unpack_dfu(source)["payload"], unpack_dfu(output)["payload"]


class Bench(_Panel):
    def __init__(self, did, linear=True, stock=False):
        self.d = did
        self.raw, image = build(did, linear)
        super().__init__(did, self.raw if stock else image)
        self.cfg = panel.MODELS[did]
        self.model = native._MODEL_SPECS[did]
        self.prop = self.model["send_prop"]
        self.entry = F + self.cfg.menu
        self.first = 13 if did == "xpros" else 12
        self.is_p = did == "xprop"
        mod = load(did)
        if self.is_p:
            self.sb = mod.SPEC.xpro_settings_base
            self.fb = mod.SPEC.xpro_fb_addr
            self.draw = mod.SPEC.xpro_cfn_chr_fn
            self.index = mod.SPEC.xpro_cfn_cur_addr
            self.down, self.up = 0x8004788, 0x80098F0
            self.save, self.read, self.factory, self.reset = (
                0x8004522,
                0x800D82C,
                0x8004AF4,
                0x8009E0A,
            )
        else:
            e = mod.XPRO_SPEC
            self.sb = mod.SPEC.settings_base
            self.fb = e.fb_addr
            self.draw = e.draw_char_va
            self.index = e.cur_item_addr
            self.down, self.up = e.kd_wrap_va, e.ku_wrap_va
            if did == "xpros":
                self.save, self.read, self.factory = 0x800B49E, 0x800AA50, 0x8004D00
            else:
                self.save = e.ee_save_loop_va + 16
                self.read = e.ee_load_loop_va - 14
                self.factory = e.fr_loop_va - 16
            self.reset = e.cfn_rst_tail_va - 4
        self.handlers = [
            panel.BASE
            + self.raw.rfind(b"\xf8\xb5", at - panel.BASE - 240, at - panel.BASE)
            for at in (self.down, self.up)
        ]
        start = (self.word(self.draw + 84) + 3) & ~3
        self.labels = {k: start + v for k, v in panel.payload.OFFSETS.items()}
        self.frames = []
        site = self.prop + 14
        target = cm0_dfuse._xpro_decode_bl(bytes(self.uc.mem_read(site, 4)), site)
        self.hook(target, self.radio)

    def radio(self, u, *_):
        self.frames.append(tuple(u.mem_read(self.word(self.prop + 20), 4)))
        self.skip(u)

    def byte(self, addr):
        return self.uc.mem_read(addr, 1)[0]

    def key(self, index, edit, direction):
        self.uc.mem_write(self.index - 2, bytes([1, edit, index]))
        self.call(self.handlers[direction])
        if self.uc.reg_read(SP) != self.stack:
            raise AssertionError("C.Fn stack changed")
        return self.byte(self.index)

    def record(self, cfn0, flags):
        self.set(panel.RAM, flags)
        self.set(self.sb, cfn0)
        if self.is_p:
            self.call(self.save, 0, R + 0x1800, self.sb, end=self.save + 4)
            return self.byte(R + 0x1802)
        self.uc.reg_write(R0 + 4, 0)
        self.call(self.save, 0, self.sb, 0x55, end=self.save + 4)
        return self.uc.reg_read(R1)

    def restore(self, value):
        self.set(panel.RAM, 0xFF)
        if self.is_p:
            self.set(R + 0x1802, value)
            self.call(self.read, R + 0x1800, self.sb, end=self.read + 4)
        else:
            self.uc.reg_write(R0 + 4, self.sb)
            self.uc.reg_write(R0 + 5, R + 0x1800)
            self.call(self.read, value, 0, 0, self.sb, end=self.read + 4)
        return self.byte(panel.RAM), self.byte(self.sb)

    def render(self, idx, edit):
        self.uc.mem_write(self.fb, b"\0" * 2592)
        self.uc.mem_write(self.index - 1, bytes([edit, idx]))
        self.call(self.entry, end=self.entry + 4)
        if self.uc.reg_read(SP) != self.stack:
            raise AssertionError("Drawing leaked stack")
        return bytes(self.uc.mem_read(self.fb, 2592))


class XProControls(unittest.TestCase):
    def test_radio_slot_independence(self):
        for did in panel.MODELS:
            with self.subTest(device=did):
                device = load(did)
                source = _original(did)
                for enabled, count in ((False, 1), (True, 4)):
                    outputs = {
                        device.apply(
                            source,
                            0x6523,
                            options={"anti_replay": enabled, "tx_id": str(slot)},
                        )[0]
                        for slot in range(4)
                    }
                    self.assertEqual(len(outputs), count)

    def test_authored_payload(self):
        path = Path(__file__).resolve().parents[1] / "devices/xproc/controls/panel.S"
        self.assertEqual(
            hashlib.sha256(path.read_bytes()).hexdigest(), panel.payload.SOURCE_SHA256
        )
        self.assertEqual(
            hashlib.sha256(panel.payload.CODE).hexdigest(), panel.payload.SHA256
        )
        self.assertLessEqual(len(panel.payload.CODE) + 1660 + 3, panel.BANK)
        for mask in range(8):
            self.assertEqual(sum(r[0] for r in panel.rows(mask)), mask)

    def test_implicit_options(self):
        for d in panel.MODELS:
            with self.subTest(device=d):
                m = load(d)
                opts = {"native_ttl": False, "anti_replay": False, "tx_id": "3"}
                if d != "xprop":
                    opts.update(overdrive_11=True, unlock_1024=False)
                image = m.apply(_original(d), 0x6523, options=opts)[0]
                with patch(
                    "families.trigger_cm0_m4._find_orig_file", return_value=None
                ):
                    failed = [why for ok, why in m.verify(image, 0x6523) if not ok]
                    self.assertFalse(failed, failed[:2])
                if d != "xprop":
                    from dfuse import repack_dfu

                    body = bytearray(unpack_dfu(image)["payload"])
                    body[F + panel.STEPPERS[d] + 138 - panel.BASE] ^= 1
                    damaged = repack_dfu(image, bytes(body))
                    self.assertTrue(any(not ok for ok, _ in m.verify(damaged, 0x6523)))

    def test_all_drawers_nonempty_background(self):
        bg = bytes((i * 17 + 75) & 255 for i in range(432))
        for d in panel.MODELS:
            with self.subTest(device=d):
                before, after = Bench(d, stock=True), Bench(d)
                self.assertLess(after.stack, panel.RAM)
                for off, _, n, style in panel.DRAW:
                    for g in range(n):
                        for shift in range(8) if style is None else (0,):
                            for p in (before, after):
                                p.uc.mem_write(p.fb + 2 * 144, bg)
                                p.call(p.draw + off, 4, 12, g, shift)
                            self.assertEqual(
                                after.uc.mem_read(after.fb + 2 * 144, 432),
                                before.uc.mem_read(before.fb + 2 * 144, 432),
                                (d, off, g, shift),
                            )

    def test_menu_and_held_group(self):
        for d, compiled in product(panel.MODELS, (False, True)):
            with self.subTest(device=d, compiled=compiled):
                p = Bench(d, compiled)
                items = (1, 2, 4) if compiled else (2, 4)
                last = p.first + len(items) - 1
                self.assertEqual(p.key(0, 0, 0), last)
                self.assertEqual(p.key(last, 0, 1), 0)
                self.assertEqual(p.key(p.first - 1, 0, 1), p.first)
                self.assertEqual(p.key(p.first, 0, 0), p.first - 1)
                p.set(p.sb - 64, 1)
                p.set(p.sb - 48, 100)
                original = bytes(p.uc.mem_read(p.sb - 64, 76))
                for i, bit in enumerate(items):
                    idx = p.first + i
                    self.assertEqual(p.key(idx, 1, 1), idx)
                    self.assertEqual(p.byte(panel.RAM), bit)
                    active = p.render(idx, 1)
                    self.assertNotEqual(p.render(idx, 0), active)
                    self.assertEqual(any(active[:288]), bit != panel.LOW)
                    self.assertEqual(p.key(idx, 1, 0), idx)
                    self.assertEqual(p.byte(panel.RAM), 0)
                    self.assertNotEqual(p.render(idx, 1), active)
                    self.assertEqual(p.uc.mem_read(p.sb - 64, 76), original)

    def test_both_settings_paths(self):
        for d in panel.MODELS:
            p = Bench(d)
            for cfn, flags in product((0, 1), range(8)):
                with self.subTest(device=d, flags=flags, cfn=cfn):
                    value = p.record(cfn, flags)
                    self.assertEqual(p.restore(value), (flags, cfn))
                    if not flags:
                        self.assertEqual(value, cfn)
                    for bit in range(1, 8):
                        self.assertEqual(p.restore(value ^ (1 << bit))[0], 0)
                    self.assertEqual(p.restore(255)[0], 0)
                    p.set(panel.RAM, flags)
                    p.uc.reg_write(R0 + 4, p.sb)
                    p.call(p.reset, 0, end=p.reset + 4)
                    self.assertEqual(p.byte(panel.RAM), 0)
                    p.set(panel.RAM, flags)
                    p.call(p.factory, 0, 0, 0, p.sb, end=p.factory + 4)
                    self.assertEqual(p.byte(panel.RAM), 0)

    def test_final_radio_frames(self):
        def end_of_exposure(u, *_):
            if (u.reg_read(R0), u.reg_read(R1), u.reg_read(R2)) == (80, 180, 2):
                u.emu_stop()

        for d in panel.MODELS:
            p = Bench(d)
            p.hook(p.prop, end_of_exposure)
            sync = {"xprop": 0x15E, "xprof": 0x67, "xproo": 0x5F}.get(d)
            raw = p.sb + {"xproc": 76, "xpros": 94}.get(d, 54)
            sample = {"xproc": 148, "xpros": 16}.get(d, 48)
            count = 3 if d == "xprop" else 5

            def shoot(high, changed=-1, p=p, d=d, sync=sync, raw=raw, sample=sample):
                p.uc.mem_write(p.sb - 64, bytes([2] * 10 + [0] * 5 + [2] + [70] * 16))
                if sync:
                    p.set(R + sync, 26 if high else 10)
                p.uc.mem_write(raw, bytes([sample] * 5))
                p.uc.mem_write(
                    p.sb - 6, bytes(250 if j == changed else 0 for j in range(5))
                )
                p.frames.clear()
                burst._shoot(p.uc, d, p.sb, high, 5)
                return [f for f in p.frames if f[2] in (185, 224, 229)]

            for high in (False, True):
                p.set(panel.RAM, 0)
                baseline = shoot(high)
                self.assertEqual(
                    [(a, g, k) for a, g, k, v in baseline],
                    [(169, i + 10, 185) for i in range(count)],
                )
                for flags in range(8):
                    with self.subTest(device=d, flags=flags, high=high):
                        p.set(panel.RAM, flags)
                        frames = shoot(high)
                        self.assertEqual([f for f in frames if f[2] == 185], baseline)
                        if flags & panel.TX:
                            self.assertEqual(len(frames), count * 3)
                            self.assertEqual(
                                frames[::3],
                                [(169, 80, 224, p.model["proto_norm"] | int(high))]
                                * count,
                            )
                            self.assertEqual(
                                [f[:3] for f in frames[2::3]],
                                [(169, i + 10, 229) for i in range(count)],
                            )
                        else:
                            self.assertEqual(frames, baseline)
                        for i in range(5):
                            adjusted = shoot(high, i)
                            self.assertEqual(
                                {f[1] for f, g in zip(frames, adjusted) if f != g},
                                {10 + i} if i < count else set(),
                            )

            for flags in range(8):
                with self.subTest(device=d, flags=flags):
                    p.set(panel.RAM, flags)
                    for step in range(6):
                        p.set(p.sb + 2, step)
                        limit = 100 if flags & panel.LOW else (80 if step % 2 else 70)
                        for power in (0, 70, 80, 100, 101, 254, 255):
                            p.frames.clear()
                            p.call(p.prop, 10, 188, power)
                            expected = (
                                power
                                if power <= limit or (power == 254 and flags & panel.OD)
                                else 255
                            )
                            self.assertEqual(p.frames, [(169, 10, 188, expected)])
                        p.uc.reg_write(R3, 123)
                        self.assertEqual(
                            p.call(p.labels["step"], 1, limit, 0, 123), limit
                        )
                        self.assertEqual(p.uc.reg_read(R3), 123)
                        self.assertEqual(
                            p.call(p.labels["step"], 0, 0),
                            254 if flags & panel.OD else 0,
                        )
                        self.assertEqual(p.call(p.labels["step"], 1, 254), 0)

    def test_single_shot_transmits_changed_permissions(self):
        polls = {
            "xproc": 0xB3F8,
            "xpron": 0xAED2,
            "xpros": 0xAE66,
            "xprof": 0xACC4,
            "xproo": 0xB026,
            "xprop": 0xB0E8,
        }
        for d, send in polls.items():
            with self.subTest(device=d):
                p = Bench(d)
                cache = p.sb + {"xproc": 0x62, "xpros": 0x94}.get(d, 0x6C)
                p.uc.mem_write(p.sb - 64 + 10, bytes([1, 0, 2, 1]))
                p.uc.mem_write(p.sb - 48 + 10, bytes([100, 100, 100, 50]))
                p.uc.mem_write(cache + 10, bytes([100, 100, 100, 50]))
                p.set(panel.RAM, 2)
                for desired in (255, 100):
                    self.assertEqual(p.key(p.first + 1, 1, 1), p.first + 1)
                    self.assertEqual(
                        p.uc.mem_read(cache + 10, 4), bytes([253, 100, 100, 50])
                    )
                    p.frames.clear()
                    p.uc.reg_write(R0 + (5 if d in ("xproc", "xpron") else 6), 10)
                    p.call(F + send - 18, end=F + send + 14)
                    self.assertEqual(p.frames, [(169, 10, 188, desired)])
                    self.assertEqual(p.byte(cache + 10), 100)

    def test_ratio_preflight(self):
        for d in panel.MODELS:
            p = Bench(d)
            base = R + 0x1750
            for mask in range(8):
                p.set(panel.RAM, mask)
                p.set(p.sb + 2, 1)
                for direction, value in product(
                    ("lower", "raise"), (0, 50, 80, 100, 254)
                ):
                    with self.subTest(
                        device=d, mask=mask, direction=direction, value=value
                    ):
                        p.set(base, value)
                        p.uc.reg_write(R0 + 4, base)
                        p.uc.reg_write(R0 + 6, base)
                        p.call(p.labels[direction], base, 0, 0)
                        z = bool(p.uc.reg_read(UC_ARM_REG_XPSR) & 0x40000000)
                        maximum = 100 if mask & panel.LOW else 80
                        if direction == "lower":
                            self.assertEqual(z, value >= maximum and value != 254)
                        else:
                            self.assertEqual(
                                z,
                                value > maximum or (value == 0 and not mask & panel.OD),
                            )


if __name__ == "__main__":
    unittest.main()
