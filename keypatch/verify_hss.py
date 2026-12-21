"""Exercise the emitted BA handlers on Cortex-M, without vendor images.

The optional end-to-end cases also run the hot shoe, SPI parser, shutter
interrupt, RF wrappers and the AD200 Pro II receiver when images are present.
"""

from __future__ import annotations

import hashlib
import struct
import unittest
from dataclasses import replace
from pathlib import Path

import x3_brand_ttl as brand
import x3c_canon_ttl as canon
import x3pro_native_ttl as native
from families import shoot_x3, x3_shutter
from families import x3pro_family as pro
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
    UC_ARM_REG_SP,
)

from devices import ad200proii_mask as ad
from devices import load

PRO = {
    # Stock brand and actual hot-shoe interrupt entry for these firmware versions.
    "x3pros": (3, 0x08025340),
    "x3pro": (1, 0x0802539C),
    "x3pron": (2, 0x08025350),
    "x3prof": (5, 0x08025338),
    "x3proo": (4, 0x08025358),
}
# Actual group broadcast routine, where the M setting becomes A9 BC.
GROUP_SEND = {
    "x3pros": 0x0802D930,
    "x3pro": 0x0802D8B0,
    "x3pron": 0x0802D868,
    "x3prof": 0x0802D8CC,
    "x3proo": 0x0802D874,
}
MODELS = (*PRO, "x3s", "x3c", "x3n", "x3f", "x3o", "x3l")


def _byte(cpu, addr):
    return cpu.mem_read(addr, 1)[0]


def _put(cpu, addr, value):
    cpu.mem_write(addr, bytes([value]))


def _args(cpu):
    return tuple(cpu.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2))


def _ba(device, sync, aux=(0, 0, 0), mixed=True):
    """Execute the exact generated main MCU code down to the SPI epilogue."""
    m = load(device)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.mem_map(0x08000000, 0x200000)
    cpu.mem_map(0x20000000, 0x60000)
    cpu.mem_map(0x20180000, 0x10000)
    buf, state = 0x20020000, 0x20021000
    sp = 0x2003F000
    data = bytearray(25)
    data[0] = 0xBA
    if device in ("x3c", "x3pro"):
        data[13] = sync
        data[14:19] = bytes([0x80] * 5)
        data[19:24] = bytes([0x98] * 5)
    else:
        data[1] = sync
        if device in ("x3s", "x3pros"):
            data[17], data[19], data[20] = aux
        if device in ("x3n", "x3pron"):
            data[2] = int(sync == 0x1A)

    if device in PRO:
        spec = native.get_spec(device)
        code, syms = native.build_main_native_ttl_injection(spec)
        cpu.mem_write(native.NTTL_INJ_BASE, code)
        start, stop = syms["hook_rx_ba"], spec.spi_rx_done_exit
        send, delay = spec.send_prop_fn, spec.delay_us_tim_fn
        hss, groups, stride = spec.rx_hss_ram, spec.g_groups, 10
        _put(cpu, native.TTL_PROTO_RAM, 1)
        buf = spec.rx_buf_ram
        cpu.reg_write(UC_ARM_REG_R4, spec.rx_idx_ram)
        cpu.reg_write(UC_ARM_REG_R5, buf)
    else:
        spec = m.UI_SPEC if device in ("x3c", "x3s") else m.SPEC
        send, groups, stride = spec.send_prop, spec.grp_ram, 6
        cpu.reg_write(UC_ARM_REG_R10, state)
        cpu.reg_write(UC_ARM_REG_R11, buf)
        if device == "x3c":
            code, syms = canon.build_main_canon_ttl_injection(spec)
            cpu.mem_write(canon.CTTL_INJ_BASE, code)
            start, stop = syms["canon_rx_ba"], canon.MAIN_SPI_DONE_EXIT
            delay, hss = canon.MAIN_DELAY_US_FN, state + 15
        else:
            mc = brand.X3_BRAND_SPECS[device]["main"]
            code, syms = brand.build_main_brand_ttl_injection(spec)
            cpu.mem_write(brand.BTTL_INJ_BASE, code)
            for va, _, after, _ in x3_shutter._patches(spec):
                cpu.mem_write(va, after)
            start, stop = syms["brand_rx_ba"], mc["spi_done_exit"]
            delay, hss = mc["delay_us_fn"], state + mc["sl_hss"]

    for va, _, blob, _ in shoot_x3.regions(spec):
        cpu.mem_write(va, blob)
    cpu.mem_write(buf, bytes(data))
    # A and E use TTL, B is manual, C is disabled, D has no active flags.
    for i, mode in enumerate((1, 0, 0, 1, 1)):
        _put(cpu, groups + stride * i, mode if mixed else 0)
        _put(cpu, groups + stride * i + 3, 0xC0 if i != 3 else 0)
    _put(cpu, spec.prearm_flag_ram, 0x28)
    _put(cpu, hss, 0xFF)
    props = []

    def record(u, pc, size, ctx):
        if pc == send:
            props.append(_args(u))
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)

    for pc in (send, delay):
        cpu.hook_add(UC_HOOK_CODE, record, begin=pc, end=pc)
    cpu.reg_write(UC_ARM_REG_SP, sp)
    cpu.emu_start(start | 1, stop, count=10000)
    if cpu.reg_read(UC_ARM_REG_PC) != stop or cpu.reg_read(UC_ARM_REG_SP) != sp:
        raise AssertionError(f"{device} BA handler failed to return cleanly")
    return props, _byte(cpu, hss), _byte(cpu, spec.prearm_flag_ram)


class MainFlash(unittest.TestCase):
    def check_main(self, device, sync, expect, aux=(0, 0, 0), mixed=True):
        props, hss, prearm = _ba(device, sync, aux, mixed)
        self.assertEqual((hss, prearm), (int(expect), 0))
        self.assertEqual(props[0][:2], (0x50, 0xE0))
        self.assertEqual(props[0][2] & 1, int(expect))
        self.assertEqual(props[1], (0x50, 0xE1, 0x25 if expect else 0x2D if sync == 0x2A else 0x3D))
        self.assertEqual(props[2], (0x50, 0xB3, int(expect)))
        self.assertEqual([g for g, k, v in props if k == 0xE5], [10, 14] if mixed else [])
        self.assertEqual(
            [p for p in props if p[1] in (0xC0, 0xB4)],
            ([(0x50, 0xC0, 1)] if expect else []) + [(0x50, 0xB4, 2)],
        )
        self.assertEqual(props[-1], (0x50, 0xB4, 2))

    def test_mixed_and_manual_groups(self):
        for dev in MODELS:
            for sync in (0x0A, 0x1A, 0x2A):
                for mixed in (True, False):
                    with self.subTest(device=dev, sync=sync, mixed=mixed):
                        self.check_main(dev, sync, sync == 0x1A, mixed=mixed)

    def test_mi_auxiliary_bits(self):
        for dev in ("x3s", "x3pros"):
            for aux, want in (
                ((1, 0, 0), True),
                ((1, 1, 0x3C), True),
                ((1, 0, 0x3C), False),
                ((1, 2, 0), False),
                ((0, 1, 0), False),
            ):
                with self.subTest(device=dev, aux=aux):
                    self.check_main(dev, 8, want, aux)


def _shoe(model, im, proto, hss, ttl):
    s = load(model).SPEC
    spec = native.get_spec(model)
    hs = spec.hs_spec
    loc = hs.hs_main_va_base - s.base
    hsdata = im[loc : loc + hs.hs_img_size]
    sync = 0x1A if hss else 10
    gr = 0 if ttl else 1
    if model == "x3pro":
        ok, tx = native._emu_hs_m0_frame(
            hsdata,
            proto,
            cam_id=0x09,
            cam_fec_applied=0,
            mode_sync=16 * hss + gr,
            b4_state=sync,
            stale_179=0,
            hs_grp_mode=[gr, 6, 6, 6, 6],
            fec_canon=[0] * 5,
            raw_b0=[0x90] * 5,
            pre_ref=[0x98] * 5,
        )
    else:
        ram = {
            "x3pros": {
                0x56: sync,
                0x44: gr,
                0x45: 6,
                0x46: 6,
                0x47: 6,
                0x48: 6,
                0x57: 0x16,
                0x61: int(hss),
                0x6E: 1,
                0x70: 0,
                0x9B: 0x33,
            },
            "x3pron": {
                0x7C: gr,
                0x7D: 6,
                0x7E: 6,
                0x7F: 6,
                0x80: 6,
                0x9F: sync,
                0xA0: 0x90,
                0xAD: 0x1E,
                0xE3: int(hss),
            },
            "x3prof": {
                0x56: sync,
                0x75: 1,
                0x6E: 0,
                0x61: 0,
                0x70: 0,
                0x43: gr,
                0x44: 6,
                0x45: 6,
                0x46: 6,
                0x47: 6,
                0x57: 0x30,
            },
            "x3proo": {
                0x4C: sync,
                0x53: 0x26,
                0x79: sync,
                0x39: gr,
                0x3A: 6,
                0x3B: 6,
                0x3C: 6,
                0x3D: 6,
                0x4D: 0x30,
            },
        }[model]
        if hashlib.sha256(hsdata).hexdigest() == hs.hs_sha256:
            # A pristine hot shoe has not redirected the first SPI and
            # delay routines. Stub the unmodified peripheral entries only.
            assert proto == 0
            hs = replace(hs, spi1_va=hs.spi0_va, dly1_va=hs.dly0_va)
        ok, tx = native._emu_hs_dual_cave_b6_full(
            hsdata, hs, proto, {0x20000000 + p: v for p, v in ram.items()}
        )
    assert ok and tx[-1] == 255, tx.hex()
    return tx[:-1]


class TimerStart(unittest.TestCase):
    def test_only_extended_manual_or_direct_uses_start_anchor(self):
        from families.proii_direct import DIRECT_ACTIVE

        # Exercise the emitted trampoline without any external image.
        u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        u.mem_map(ad.BASE, 0x60000)
        u.mem_map(0x20000000, 0x20000)
        for addr, data, _ in ad._direct_ev_patches(130)[0]:
            u.mem_write(addr, data)
        for flags, head, sub, colour, direct, eligible in (
            (0x11, 1, 6, 0, 0, True), (1, 2, 2, 0, 0, True), (1, 3, 7, 0, 0, True),
            (0x10, 1, 6, 0, 0, False), (0x12, 1, 6, 0, 1, False), (0x13, 1, 6, 0, 1, False),
            (0x11, 4, 6, 0, 0, False), (0x11, 1, 5, 0, 0, False), (0x11, 2, 2, 1, 0, False),
            (0x10, 1, 6, 0, 1, True), (0, 2, 2, 0, 1, True), (0, 3, 7, 0, 1, True),
            (0x10, 4, 6, 0, 1, False), (0x10, 1, 5, 0, 1, False), (0x10, 2, 2, 1, 1, False),
        ):
            _put(u, ad.RAM_NTTL_STATE + DIRECT_ACTIVE, direct)
            for addr, val in ((ad.RAM_MODE_FLAGS, flags), (ad.RAM_HEAD_TYPE, head),
                              (ad.RAM_HEAD_SUB, sub), (ad.SETTINGS_ADDR + 1, colour)):
                _put(u, addr, val)
            for compare in (0, 12, 15, 31, *range(32, 43), 315):
                u.reg_write(UC_ARM_REG_SP, 0x20010000)
                u.reg_write(UC_ARM_REG_LR, 0x08019E1D)
                u.reg_write(UC_ARM_REG_R0, 840)
                u.reg_write(UC_ARM_REG_R1, compare)
                u.reg_write(UC_ARM_REG_R2, 0x2000096C)
                u.emu_start(0x08016727, 0x0801672A, count=64)
                self.assertEqual(u.reg_read(UC_ARM_REG_PC), 0x0801672A)
                expected = 42 if eligible and 32 <= compare < 42 else compare
                self.assertEqual(_args(u), (840, expected, 0x2000096C))
                self.assertEqual(u.reg_read(UC_ARM_REG_SP), 0x2000FFF8)
                self.assertEqual(u.mem_read(0x2000FFFC, 4), struct.pack("<I", 0x08019E1D))


class _Transmitter:
    """Run the SPI parser and the shutter ISR. Stub the RF bus and clock only."""

    def __init__(self, model, im, proto=0, ttl=0, mode=0, ident=5, ch=6):
        self.id = model
        self.s = s = load(model).SPEC
        self.native = t = native.get_spec(model)
        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        for a, l in (
            (0x8000000, 0x200000),
            (0x20000000, 0x40000),
            (0x20180000, 0x10000),
            (0x42020000, 0x2000),
            (0x46002000, 0x1000),
        ):
            u.mem_map(a, l)
        u.mem_write(s.base, im)
        u.mem_write(s.settings, bytes([ch, ident, 0, 3]))
        _put(u, pro.DEDICATED_KEY_ON_RAM, int(mode > 0))
        _put(u, pro.AR_ON_FLAG_RAM, int(mode == 2))
        u.mem_write(pro.AR_EPOCH_RAM, struct.pack("<H", 1))
        _put(u, t.tcm_brand_ram, PRO[model][0])
        _put(u, native.TTL_PROTO_RAM, proto)
        _put(u, 0x20000085, 1)
        u.mem_write(t.g_groups, bytes([ttl, 0x20, 0x1E, 0xC0, 0, 0, 0, 0, 0, 0]))
        self.pending = None
        self.fifo = []
        self.acks = []

        def hook(u, pc, sz, _):
            r0, r1, r2 = _args(u)
            if pc == s.write_reg:
                b = bytes(u.mem_read(r1, r2))
                if r0 == 0x7F:
                    self.pending = b

            if pc == s.strobe:
                if r0 == 0x35:
                    self.fifo.append(self.pending)
                    self.pending = None
                if r0 == 0x3B:
                    self.pending = None

            if pc == s.gpio_write and (r0, r1, r2) == (0x42021000, 16, 0):
                self.fifo.append(self.pending)
                self.pending = None
            if pc == s.radio_wake:
                _put(u, s.busy_flag, 1)
            if pc == t.spi_slave_tx_fn:
                self.acks.extend(u.mem_read(r0, r1))

            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)

        for pc in {
            s.write_reg,
            s.strobe,
            s.gpio_write,
            s.radio_wake,
            t.delay_us_tim_fn,
            s.delay_us,
            t.spi_slave_tx_fn,
        }:
            u.hook_add(UC_HOOK_CODE, hook, begin=pc, end=pc)

    def call(self, fn, r0=0):
        u = self.u
        sp = 0x2003FE00
        end = 0x2003FF00
        u.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        u.reg_write(UC_ARM_REG_SP, sp)
        u.reg_write(UC_ARM_REG_LR, end | 1)
        u.reg_write(UC_ARM_REG_R0, r0)
        try:
            u.emu_start(fn | 1, end, count=1000000)
        except Exception as err:
            raise RuntimeError(
                (
                    self.id,
                    hex(fn),
                    hex(u.reg_read(UC_ARM_REG_PC)),
                )
            ) from err
        assert u.reg_read(UC_ARM_REG_PC) == end and u.reg_read(UC_ARM_REG_SP) == sp, (
            hex(u.reg_read(UC_ARM_REG_PC)),
            hex(fn),
        )

    def feed(self, b):
        for by in b:
            self.call(self.native.spi_rx_fn, by)

    def fire(self):
        self.call(PRO[self.id][1])

    def allow_low(self):
        from families.x3pro_panel import ENTRIES
        self.call(ENTRIES["panel_toggle"], 1)

    def state(self):
        return (_byte(self.u, self.native.rx_hss_ram), _byte(self.u, self.native.prearm_flag_ram))


class _Receiver:
    """Run the RF ISR. Optionally follow HSS through timer shutdown."""

    def __init__(
        self,
        im,
        ttl=0,
        mode=0,
        brand_id=3,
        power=30,
        sub=6,
        head=1,
        group=10,
        ident=5,
        ch=6,
        ready=1,
        trace_hss=False,
    ):
        self.u, uend = ad._make_uc(im)
        u = self.u
        self.end = uend
        self.frame = b""
        self.calls = []
        self.branches = []
        self.length = 12 if mode == 2 else 4
        for a, value in [
            (ad.RAM_RF_GROUP, group),
            (ad.RAM_RF_CH, ch),
            (ad.RAM_RF_ID, ident),
            (ad.KEY_FLAG_ADDR, mode),
            (ad.RAM_BRAND, brand_id),
            (0x20000042, 0),
            (ad.RAM_RF_UNKNOWN, 0),
            (ad.RAM_LAMP_SW + 1, 0),
            (ad.RAM_MODE_FLAGS, 1 - ttl),
            (ad.RAM_HEAD_TYPE, head),
            (ad.RAM_HEAD_SUB, sub),
            (ad.RAM_M_POWER, power),
            (ad.SETTINGS_ADDR + 1, 0),
            (ad.SETTINGS_ADDR + 0x14, 0),
            (ad.SETTINGS_ADDR + 10, 0),
            (0x20000048, ready),
            (0x2000004E, 0x24),
            (0x20000149, 0),
            (ad.RAM_SLAVE_HSS, 0),
            (ad.RAM_LED_MODE, 0),
        ]:
            _put(u, a, value)
        u.mem_write(0x20000198, b"\0\0")
        # Nominal reading for the stock pulse calculation. The ready bit
        # alone does not populate the voltage measurement in emulation.
        u.mem_write(0x20000046, struct.pack("<H", 0x1EF))

        if trace_hss:
            # Run the real V1.05 timer setup. Record register writes, not
            # the lookup result: the first and later compares are distinct.
            ad._call(u, uend, 0x080143D0)
            assert u.reg_read(UC_ARM_REG_PC) == uend
            self.periods, self.compares, self.enabled = [], [], []

            def timer(cpu, access, addr, size, value, data):
                if addr == 0x4000202C:
                    self.periods.append(value + 1)
                elif addr == 0x40002034:
                    self.compares.append(value + 1)
                elif addr == 0x40002000:
                    self.enabled.append(value & 1)

            u.hook_add(UC_HOOK_MEM_WRITE, timer, begin=0x40002000, end=0x40002034)

        def hook(u, a, s, _):
            if a == ad.FN_CC2500_READ_RX:
                count = u.reg_read(UC_ARM_REG_R1)
                u.mem_write(u.reg_read(UC_ARM_REG_R0), self.frame.ljust(count, b"\0"))
            if a == ad.HELPER_REG_WRITE + 4:
                reg = u.reg_read(UC_ARM_REG_R0)
                v = u.reg_read(UC_ARM_REG_R1)

                if reg == 6:
                    self.length = v
                u.reg_write(UC_ARM_REG_SP, u.reg_read(UC_ARM_REG_SP) + 16)
            if a == 0x801A028:
                self.calls.append((_byte(u, 0x20000042), _byte(u, ad.RAM_MODE_FLAGS)))
                return
            if a in (0x8019BD2, 0x8019A88, 0x8019A80):
                self.branches.append({0x8019BD2: "HSS", 0x8019A88: "REG", 0x8019A80: "SPECIAL"}[a])
                if trace_hss and a == 0x8019BD2:
                    return
                # All three paths share the same saved register frame.
                # Return via its POP and run the real command/PKTLEN cleanup
                # before allowing the next preparation on this receiver.
                u.reg_write(UC_ARM_REG_PC, 0x8019BCE | 1)
                return
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR) | 1)

        for a in (
            0x800FC00,  # GPIO / interrupt reconfiguration
            ad.FN_CC2500_READ_RX,
            ad.HELPER_STROBE,
            ad.HELPER_DELAY,
            0x801D924,  # busy wait, no clock in emulation
            0x801A028,
            ad.HELPER_REG_WRITE + 4,
            0x8019BD2,
            0x8019A88,
            0x8019A80,
        ):
            u.hook_add(UC_HOOK_CODE, hook, begin=a, end=a)

    def state(self):
        return tuple(
            _byte(self.u, addr)
            for addr in (
                ad.RAM_BRAND,
                ad.RAM_MODE_FLAGS,
                0x20000042,
                ad.RAM_ATK_ALARM,
                ad.RAM_TTL_PWR,
            )
        ) + (self.length,)

    def feed(self, frame):
        self.frame = frame
        before = len(self.branches)
        try:
            ad._call(self.u, self.end, 0x8017474)
        except Exception as err:
            raise RuntimeError(
                (hex(self.u.reg_read(UC_ARM_REG_PC)), self.state(), self.calls)
            ) from err
        assert (
            self.u.reg_read(UC_ARM_REG_PC) == self.end
            and self.u.reg_read(UC_ARM_REG_SP) == 0x1000E000
        ), (
            hex(self.u.reg_read(UC_ARM_REG_PC)),
            hex(self.u.reg_read(UC_ARM_REG_SP)),
            self.state(),
            self.calls,
        )
        if len(self.branches) > before:
            return self.branches[-1]


def _original(device):
    info = load(device).DEVICE
    path = Path(__file__).resolve().parents[1] / info["image"]
    if not path.is_file():
        raise unittest.SkipTest(f"no local firmware for {device}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != info["sha256"]:
        raise ValueError(f"{device} image mismatch")
    return data


class ShutterToFlash(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.light = ad.apply(_original("ad200proii_mask"), 0x5261)[0]

    def test_shutter_to_receiver(self):
        for dev, (profile, _) in PRO.items():
            with self.subTest(device=dev):
                data = load(dev).apply(_original(dev), 0x5261)[0]
                for protocol in (0, 1):
                    for ttl in (0, 1):
                        for mode in (0, 1, 2):
                            for hss in (0, 1):
                                with self.subTest(proto=protocol, ttl=ttl, mode=mode, hss=hss):
                                    self.shoot(dev, data, profile, protocol, ttl, mode, hss)

    def test_standard_to_stock_light(self):
        """Compare complete group setup, main command and edge with the stock TX."""
        light = _original("ad200proii_mask")
        for model, (profile, _) in PRO.items():
            original = _original(model)
            patched = load(model).apply(original, 0x5261)[0]
            for ttl in (0, 1):
                for hs in (0, 1):
                    with self.subTest(model=model, ttl=ttl, hss=hs):
                        self.check_standard_pair(model, original, patched, light, profile, ttl, hs)

    def check_standard_pair(self, model, original, patched, light, profile, ttl, hs):
        def capture(image):
            tx = _Transmitter(model, image, proto=0, ttl=ttl, mode=0)
            _put(tx.u, tx.native.rx_hss_ram, hs)
            _put(tx.u, tx.native.g_groups + 1, 60)  # M 1/64 in the common range
            tx.call(GROUP_SEND[model])
            shoe = _shoe(model, image, 0, hs, ttl)
            tx.feed(shoe)
            start = len(tx.fifo)
            tx.fire()
            return shoe, tx.fifo[:start], tx.fifo[start:]

        reference = capture(original)
        shoe, props, shots = capture(patched)
        self.assertEqual((shoe, props, shots), reference)
        self.assertTrue(shots)
        self.assertEqual(shoe[0], 0xB6)
        self.assertFalse(any(0xE0 <= p[2] <= 0xE5 for p in props))
        rx = _Receiver(light, ttl=ttl, brand_id=profile, trace_hss=True)
        for frame in props:
            self.assertIsNone(rx.feed(frame))
        if ttl:
            value, = [p[3] for p in props if p[1:3] == bytes((10, 0xB9))]
            self.assertEqual(_byte(rx.u, ad.RAM_TTL_PWR), value)
        else:
            self.assertIn(bytes((0xA9, 10, 0xBC, 60)), props)
            self.assertEqual(_byte(rx.u, ad.RAM_M_POWER), 60)
        if not hs:
            # Stock firmware computes the normal pulse in its background task.
            ad._call(rx.u, rx.end, 0x0800FD80)
            self.assertGreater(int.from_bytes(rx.u.mem_read(0x2000004E, 2), "little"), 0)
        self.assertEqual(rx.feed(shots[0]), "HSS" if hs else "REG")
        if hs:
            self.assertEqual(rx.enabled, [1, 0])
            self.assertTrue(rx.compares)

    def test_extended_hss_power(self):
        light = ad.apply(_original("ad200proii_mask"), 0x5261, options={"unlock_8192": True})[0]
        for dev, (profile, _) in PRO.items():
            with self.subTest(device=dev):
                data = load(dev).apply(_original(dev), 0x5261, options={"min_power": "8192"})[0]
                for protocol in (0, 1):
                    for mode in (0, 1, 2):
                        with self.subTest(proto=protocol, mode=mode):
                            self.shoot(dev, data, profile, protocol, 0, mode, 1, light, 130)

    def shoot(self, dev, data, profile, protocol, ttl, mode, hss, light=None, power=None):
        tx = _Transmitter(dev, data, protocol, ttl, mode)
        if power is not None:
            tx.allow_low()
            _put(tx.u, tx.native.g_groups + 1, power)
            _put(tx.u, tx.native.g_sys_cfg + 1, power)
            _put(tx.u, tx.native.rx_hss_ram, hss)
            tx.call(GROUP_SEND[dev])
            if not mode:
                self.assertIn(bytes([0xA9, 10, 0xBC, power]), tx.fifo)
        frame = _shoe(dev, data, protocol, hss, ttl)
        tx.feed(frame)
        fast = bool(hss and not protocol and frame[2] == 1 and not mode)
        sync, prearm = tx.state()
        self.assertEqual(sync, hss)
        self.assertEqual(bool(prearm), fast)
        setup_count = len(tx.fifo)
        tx.fire()
        shots = tx.fifo[setup_count:]
        self.assertTrue(shots)
        self.assertNotIn(None, tx.fifo)
        if mode == 2:
            self.assertTrue(all(len(pkt) == 12 for pkt in tx.fifo))
        else:
            self.assertTrue(all(pkt == (b"\xd5" if fast else b"\xd5\x19") for pkt in shots))
        if hss:
            self.assertEqual(len(shots), 2 if mode == 1 else 1)

        # The first copy of each KEY pair is for this receiver. Feed only
        # one copy of the shutter command, as a real interrupt would do.
        rx = _Receiver(light if light is not None else self.light, ttl, mode, profile)
        for pkt in tx.fifo[: setup_count : 2 if mode == 1 else 1]:
            self.assertIsNone(rx.feed(pkt))
        if protocol and hss:
            self.assertEqual(_byte(rx.u, ad.RAM_BRAND), 1)
            self.assertNotEqual(rx.length, 1)
        if fast:
            self.assertEqual(rx.length, 1)
        self.assertEqual(rx.feed(shots[0]), "HSS" if hss else "REG")
        self.assertEqual(len(rx.calls), 1)
        if power is not None:
            self.assertEqual(_byte(rx.u, ad.RAM_M_POWER), power)
        self.assertEqual(_byte(rx.u, ad.RAM_ATK_ALARM), 0)

    def test_hss_timer(self):
        dev = "x3pros"
        data = load(dev).apply(_original(dev), 0x5261,
                               options={"min_power": "8192", "group_controls": True})[0]
        extended = ad.apply(_original("ad200proii_mask"), 0x5261, options={"unlock_8192": True})[0]
        self.check_hss_timer(data, extended)

    def check_hss_timer(self, data, extended):
        # Both a stale TTL receiver and a fresh manual one must accept the
        # actual snapshot before B6/BA. Do not pre-seed the requested power.
        dev = "x3pros"
        for level, steady in ((70, 42), (80, 40), (90, 39), (100, 37), (101, 37),
                              (110, 35), (120, 34), (127, 32), (128, 32), (129, 32), (130, 32)):
            for proto in (0, 1):
                for mode in (0, 1, 2):
                    with self.subTest(level=level, proto=proto, mode=mode):
                        tx = _Transmitter(dev, data, proto, 0, mode)
                        tx.allow_low()
                        _put(tx.u, tx.native.g_groups + 1, level)
                        _put(tx.u, tx.native.g_sys_cfg + 1, 130)
                        tx.call(GROUP_SEND[dev])
                        tx.feed(_shoe(dev, data, proto, 1, 0))
                        before = len(tx.fifo)
                        tx.fire()
                        rx = _Receiver(extended, ttl=proto, mode=mode, trace_hss=True)
                        for packet in tx.fifo[:before:2 if mode == 1 else 1]:
                            self.assertIsNone(rx.feed(packet))
                        self.assertEqual(rx.feed(tx.fifo[before][:rx.length]), "HSS")
                        self.assertEqual(_byte(rx.u, ad.RAM_M_POWER), level)
                        self.assertEqual(rx.enabled, [1, 0])
                        self.assertEqual(rx.periods, [840] * 101)
                        self.assertEqual(rx.compares, [42] + [steady] * 100)
                        self.assertEqual(_byte(rx.u, 0x20000042), 0)
                        self.assertEqual(_byte(rx.u, ad.RAM_ATK_ALARM), 0)

    def test_hss_timer_gates(self):
        light = ad.apply(_original("ad200proii_mask"), 0x5261, options={"unlock_8192": True})[0]
        for ready, level in ((0, 130), (1, 255)):
            with self.subTest(ready=ready, level=level):
                rx = _Receiver(light, ready=ready, trace_hss=True)
                for group, key, value in ((10, 0xB1, 1), (10, 0xBC, level),
                                          (80, 0xB3, 1), (80, 0xB4, 2)):
                    rx.feed(bytes((0xA9, group, key, value)))
                rx.feed(b"\xd5\x19")
                self.assertEqual(rx.compares, [])
                self.assertEqual(rx.enabled, [])

    def test_incomplete_command_is_not_a_shutter(self):
        rx = _Receiver(self.light)
        for prop, arg in ((0xE0, 0x21), (0xB3, 1), (0xB4, 2)):
            rx.feed(bytes([0xA9, 0x50, prop, arg]))
        self.assertNotEqual(rx.length, 1)
        self.assertIsNone(rx.feed(b"\xd5"))
        self.assertEqual(rx.calls, [])


if __name__ == "__main__":
    unittest.main()
