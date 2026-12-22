"""End-to-end software checks for the three S transmitters and AD200 Pro II.

The two LVGL fixture families have conflicting module names; run each in a
separate process. The A9 packets are captured from the selected controller.
At the receiver boundary inject one logical D5 edge, never a physical flash.
"""
from __future__ import annotations

from itertools import product
from pathlib import Path
import struct
import subprocess
import sys
import unittest

import exposure
import verify_hss as h

ROOT = Path(__file__).resolve().parents[1]
MODELS = {"it30pros": "gr_scroll", "v100s": "gr_controls", "x3pros": "controls"}


def it30(image):
    import shoot as s

    c = s.Camera(image)
    c.u.mem_map(0xE000E000, 0x1000)

    def tick(cpu, _access, address, *_):
        cpu.mem_write(address, struct.pack("<I", 0x10001))

    c.u.hook_add(s.UC_HOOK_MEM_READ, tick, begin=0xE000E010, end=0xE000E010)
    c.select("A")
    c.drain()
    c.byte(s.hw.other_setting, 1)
    c.byte(s.hw.thirds, 0)

    def shoot(linear, high, fec):
        c.detail("A")
        if c.mode() == "M":
            c.key(s.VALUE)
        if c.mode() == "OFF":
            c.key(s.VALUE)
        assert c.mode() == "TTL"
        c.back()
        c.drain()
        c.byte(s.FLAGS, s.LOW | (s.LINEAR if linear else 0))
        c.preflash(32)
        c.edge()
        c.byte(s.hw.fec + s.hw.first, fec & 255)
        packets = c.prepare(high)
        c.edge()
        c.byte(s.SHOT, 0)
        c.detail("A")
        c.manual()
        c.back()
        levels = [f[3] for f in c.drain() if f[:3] == bytes.fromhex("a90abc")]
        assert levels and len(set(levels)) == 1
        return packets, levels[0]

    return shoot


def v100(image):
    import lighting as l
    import metering as m

    q = m.Board(image)
    m.setup(q)
    l.toggle(q, 0)
    l.toggle(q, 2)
    captured = []
    l.hook(q, m.hw.short_send, lambda a, b: captured.append(a))

    def shoot(linear, high, fec):
        m.configure(q, [m.TTL] + [m.OFF] * 4, [fec & 255, 0, 0, 0, 0])
        q.wr(m.DIRECT, 2 * linear)
        _, packets = m.shot(q, high)
        q.call(m.hw.short_cmd, 25)
        assert captured[-1] == 25
        q.wr(m.hw.flash_state, 0)
        q.open(0)
        q.tap(68, 142)
        assert q.rd(m.hw.mode, 1) == m.MANUAL
        level = q.rd(m.S + 47, 1) or q.rd(m.hw.power, 1)
        q.tap(16, 40)
        sent = q.sync(3)
        assert f"a90abc{level:02x}" in sent
        return packets, level

    return shoot


def x3pro(image):
    import verify_x3pro_panel as panel
    from verify_x3pro_sources import Transmitter

    shoe = Transmitter("x3pros", controls=True)

    def shoot(linear, high, fec):
        shoe.configure("T----", linear, [30 + fec] + [30] * 4)
        frame = shoe.camera_s(0x38, high)
        tx = h._Transmitter("x3pros", image, linear, 1)
        n, u = tx.native, tx.u
        panel.set_limits(tx, 1, 0)
        panel.group(tx, 0, 29, mode=1, fec=30 + fec)
        u.mem_write(n.tcm_en_base_ram, bytes([0, 0, 0, 1]))
        tx.fifo.clear()
        tx.feed(frame)
        packets = list(tx.fifo)
        tx.fire()
        assert h._byte(u, panel.STATE + 47) & 1
        value = next(f[3] for f in packets if f[:3] == bytes([169, 10, 229 if linear else 185]))
        h._put(u, n.tcm_en_base_ram, high)
        expected = panel.call(tx, n.tcm_conv_fn, value, 0)
        h._put(u, n.tcm_en_base_ram, 0)
        h._put(u, n.g_groups, 0)
        tx.call(n.tcm_caller_fn, 0)
        level = h._byte(u, n.g_groups + 1)
        assert level == expected
        return packets, level

    return shoot


def receiver(image, packets, high, level=None):
    rx = h._Receiver(image, ttl=int(level is None), brand_id=3)
    for packet in packets:
        if packet[:1] == b"\xa9":
            assert rx.feed(packet) is None
    assert not rx.calls
    before = rx.state()
    assert rx.feed(b"\xd5\x19"[:rx.length]) == ("HSS" if high else "REG"), before
    assert len(rx.calls) == 1
    if level is not None:
        assert h._byte(rx.u, h.ad.RAM_M_POWER) == level
    return before


def replay(did):
    if not __debug__:
        raise RuntimeError("Run without -O")
    sys.path.insert(0, str(ROOT / "devices" / did / MODELS[did]))
    image = h.load(did).apply(h._original(did), 0x5261)[0]
    light = h.ad.apply(h._original("ad200proii_mask"), 0x5261)[0]
    shoot = {"it30pros": it30, "v100s": v100, "x3pros": x3pro}[did](image)
    for linear, high in product((0, 1), repeat=2):
        levels = []
        manual = [bytes([169, 80, 0xC0, 3]), bytes([169, 80, 0xB3, high]),
                  bytes([169, 10, 0xB1, 1])]

        def next_shot(level):
            frames = manual + [bytes([169, 10, 188, level]), bytes.fromhex("a950b402")]
            receiver(light, frames, high, level)

        for ev in (-1, 0, 1):
            # The S Gr rows use a signed, reverse sixth-stop code. X3 Pro
            # uses tenths with 30 as its neutral byte.
            packets, level = shoot(linear, high, ev * (10 if did == "x3pros" else -6))
            chosen = exposure.choose_measurement(packets, address=10, standard_only=False)
            assert chosen and chosen[0] == (0xE5 if linear else 0xB9), (did, packets)
            if linear:
                assert level == exposure.Target.linear(chosen[1]).manual(), (did, level, chosen)
            elif did != "x3pros":
                reading = exposure.b9_ev_it30(chosen[1], "S", bool(high))
                assert level == exposure.Target.metered(reading, 0).manual()
            state = receiver(light, packets, high)
            assert state[4] == chosen[1], (did, chosen, state)
            next_shot(level)
            levels.append(level)
        assert levels[0] > levels[1] > levels[2], (did, linear, high, levels)
        for level in (70, 80, 90, 100):
            next_shot(level)
        print(did, "linear" if linear else "standard", "HSS" if high else "normal", levels)


class ShutterChain(unittest.TestCase):
    def test_controller_to_lamp(self):
        for did in (*MODELS, "ad200proii_mask"):
            h._original(did)
        for did in MODELS:
            with self.subTest(model=did):
                subprocess.run([sys.executable, "-B", __file__, "--model", did], check=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--model"]:
        replay(sys.argv[2])
    else:
        unittest.main()
