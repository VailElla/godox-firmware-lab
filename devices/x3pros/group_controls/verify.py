"""Offline checks for the single-group controls. Run from the repository root."""

from __future__ import annotations

import argparse
import hashlib
from collections import Counter
from itertools import pairwise, product
from pathlib import Path

from board import BOARDS, PAGE, ROOT, Board
from families import x3pros_group as layer
from families import x3pros_group_code as code

from devices import load
from families.x3pro_layout import LAYOUTS
from families.x3pro_panel_code import ENTRIES as PANEL

DEVICE = "x3pros"

KEY = 0xD798  # public test setting
HERE = Path(__file__).resolve().parent
ZOOM = (0, 24, 28, 35, 50, 70, 80, 105, 135, 200)
DEFAULT = (0, 90, 30, 0xC0, 40, 0, 50, 1, 42, 56)


def board(image, **kwargs):
    return Board(image, device=DEVICE, **kwargs)


def static(lighting=False):
    files = (HERE / "controls.c", ROOT / "keypatch/families/x3pro_layout.py")
    source = b"".join(p.read_text(encoding="utf-8").encode("utf-8") for p in files)
    assert hashlib.sha256(source).hexdigest() == code.SOURCE_SHA256
    parts = sorted(layer.patches(DEVICE, lighting=lighting))
    for (a, before, after, _), (b, *_) in pairwise(parts):
        assert layer.BASE <= a < a + len(before) <= b and len(before) == len(after)
    assert parts[-1][0] + len(parts[-1][2]) <= layer.END
    assert layer.OPTION["default"]
    print(f"{len(parts)-1} entry points, {len(parts[-1][2])} bytes, source and code hashes OK")


def verify_image(raw, options):
    dev = load(DEVICE)
    off = {**options, "group_controls": False}
    old, _ = dev.apply(raw, KEY, off)
    on = {**options, "group_controls": True}
    new, _ = dev.apply(raw, KEY, on)
    assert len(new) == len(old) == dev.SPEC.image_size and new == layer.apply(old, [], DEVICE)
    restored, checks = layer.verify_and_restore(new, True, DEVICE)
    assert all(ok for ok, _ in checks) and restored == old
    assert new[layer.END-layer.BASE:] == old[layer.END-layer.BASE:]
    checks = dev.verify(new, KEY, on)
    assert all(ok for ok, _ in checks), [msg for ok, msg in checks if not ok]
    if options == {"min_power": "8192"}:
        for img, opt in ((old, None), (new, None), (old, {**options, "group_controls": False})):
            assert all(ok for ok, _ in dev.verify(img, KEY, opt))
        assert new == dev.apply(raw, KEY, options)[0]
        for img, opt in ((new, off), (old, on), (new[:-1], on)):
            assert not all(ok for ok, _ in dev.verify(img, KEY, opt))
        for a, before, _, _ in layer.patches(DEVICE, lighting=options.get("led_mgr", False)):
            for idx in {a-layer.BASE, a-layer.BASE+len(before)-1}:
                damaged = bytearray(new)
                damaged[idx] ^= 1
                assert not all(ok for ok, _ in dev.verify(bytes(damaged), KEY, on))
                conflict = bytearray(old)
                conflict[idx] ^= 1
                try:
                    layer.apply(bytes(conflict), [], DEVICE)
                except ValueError:
                    pass
                else:
                    raise AssertionError(f"Collision accepted at {idx:#x}")
        print(f"{len(checks)} checks, explicit/auto detection, conflicts and damaged images OK")
    return old, new


def matrix(raw):
    count = 0
    for touch, ar, manager, ttl in product((False, True), repeat=4):
        options = {"touch_ui": touch, "anti_replay": ar, "led_mgr": manager,
                   "native_ttl": ttl, "min_power": "8192"}
        _, image = verify_image(raw, options)
        limits(image, 18, 100)
        count += 1
    for manager in (False, True) if DEVICE == "x3pros" else ():
        _, image = verify_image(raw, {"mode": "id99", "led_mgr": manager})
        limits(image, 18, 100)
        count += 1
    print(f"{count} option combinations verified")


def locked_to(q, idx):
    assert q.read(PAGE) == 0 and q.read(q.FOCUS) == idx + 1 and not q.read(q.FOCUS - 4, 2)
    assert not q.read(q.VIEW + 0x7394, 4) and q.read(q.VIEW + LAYOUTS[DEVICE].drawer, 2) == 0xFD80


def hit_regions(image):
    # Include the first and last pixels on each side of the gaps, and
    # points inside the previous three circular shortcut buttons.
    xs = sorted({*range(0, 480, 19), 11, 12, 13, 90, 91, 92, 93, 98, 99, 100,
                 177, 178, 179, 180, 185, 186, 187, 382, 383, 384, 385,
                 390, 391, 392, 393, 470, 471, 472, 473, 479})
    ys = sorted({*range(330, 601, 13), 331, 337, 338, 339, 340, 397, 398, 399,
                 405, 406, 407, 420, 421, 422, 427, 428, 429, 464, 465, 466,
                 472, 473, 474, 509, 510, 511, 516, 517, 518, 531, 532, 533,
                 539, 540, 541, 596, 597, 598, 599, 600, 601})
    n = 0
    for extra, enabled, master in product((False, True), repeat=3):
        q = board(image, extra=extra, master=master)
        q.tick(16)
        if not enabled:
            q.tap(244, 257)
            q.tick(10)
        assert bool(q.group()[3] & 0x40) == enabled
        before = [q.group(i) for i in range(16)]
        q.write(0x2000113A + LAYOUTS[DEVICE].ram_shift, 1, 1)  # touch lock
        for y in (374, 435, 469, 502, 555, 572):
            q.tap(240, y, 5)
            q.swipe(275, y, 120)
            q.tap(430, y, 5)
            assert q.group() == before[1] and q.read(q.MASTER) == master
        q.write(0x2000113A + LAYOUTS[DEVICE].ram_shift, 0, 1)
        for x, y in product(xs, ys):
            q.tap(x, y)
            n += 1
            locked_to(q, 1)
            if not enabled:
                assert q.group() == before[1]
            if not master and q.read(q.MASTER):
                q.write(q.MASTER, 0, 1)
            if n % 64 == 0:
                q.tick()
                q.damage()
        assert all(q.group(i) == before[i] for i in range(16) if i != 1)
    print(f"Touch lock and {n} taps including button edges and gaps, no page or group change")


def limits(image, lo, hi):
    q = board(image)
    for y, a, b, index in ((555, lo, hi, 8), (466, 10, 100, 4)):
        for start, end in ((a, b), (b, a)):
            data = list(DEFAULT)
            data[4] |= 128
            data[index] = start | (128 if index == 4 else 0)
            q.set_group(1, data)
            sign = 1 if start < end else -1
            q.swipe(117 if sign > 0 else 367, y, sign * 250)
            assert q.group()[index] & 127 == end
            q.tap(430 if sign > 0 else 45, y)
            assert q.group()[index] & 127 == end
            locked_to(q, 1)


def release_and_guard(image):
    for extra, y_led, y_zoom, y_temp in ((False, 468, 380, 558), (True, 502, 435, 569)):
        q = board(image, master=False, extra=extra)
        q.tick(16)
        data = bytes(q.cpu.mem_read(q.GROUPS, 160))
        q.tap(430, y_led)
        q.tap(100, y_temp)
        q.swipe(125, y_led, 240)
        q.tap(230, y_led)
        assert q.read(q.MASTER) == 1 and data == q.cpu.mem_read(q.GROUPS, 160)
        locked_to(q, 1)
        q.tap(240, y_led)
        assert q.group()[4] == 168
        q.tap(240, y_led, 68)
        assert q.group()[4:6] == bytes([168, 1])
        q.tap(50, y_zoom)
        q.tick(3)
        assert q.group()[0] == 1 and q.group()[5] == 0
        q.tap(240, y_led, 55)
        assert q.group()[4:6] == bytes([168, 0])
        q.tap(50, y_zoom)
        assert q.group()[0] == 0
        q.tap(430, y_temp, 46)
        assert q.group()[8] == 57  # at ticks 32, 39 and 46, no extra release
        q.tap(230, y_temp)
        assert q.group()[8] == 57
        q.tap(240, 268)
        q.tick(4)
        assert q.group()[3] == 0x80
        data = q.group()
        for y in (y_zoom, y_led, y_temp):
            q.tap(230, y)
            q.tap(430, y)
            q.swipe(230, y, 140)
        assert q.group() == data
        q.tap(240, 268)
        q.tick(3)
        assert q.group()[3] == 0xC0
        data = q.group()
        q.down(230, y_led)
        q.click(230, y_led, 2)
        q.down(285, y_zoom)
        q.move(285, y_zoom + 18)
        q.up()
        q.down(231, y_temp)
        q.move(234, y_temp)
        q.up()
        assert q.group() == data and not q.read(q.VIEW+48, 4)
        q.tap(232, y_led)
        assert not q.group()[4] & 128
        q.tap(232, y_led)
        assert q.group() == data
        locked_to(q, 1)
    print("Master switch, PROP, TTL, repeats, cancellation, jitter and disabled groups OK")


def radio_cycle(q):
    """Four main-loop ticks run the native incremental group encoder once."""
    q.cpu.mem_write(q.spec.rf_head_ram - 3, bytes(6))
    q.write(q.spec.rf_dual_ram, 0, 1)
    for _ in range(4):
        q.call(q.hw.radio)
    return [bytes(q.cpu.mem_read(q.spec.rf_fifo + n*4, 4))
            for n in range(q.read(q.spec.rf_head_ram))]


def settle_radio(q):
    q.write(0x200000A2, 0, 1)  # channel change countdown expired
    q.write(0x200000A1, q.read(q.spec.settings), 1)
    q.write(0x200000A0, q.read(q.spec.settings + 1), 1)
    q.cpu.mem_write(q.hw.shadow, bytes(q.cpu.mem_read(q.GROUPS, 160)))
    for _ in range(3):
        radio_cycle(q)
    assert not radio_cycle(q)


def groups(image, lighting=True):
    counts = Counter()
    for i, extra in product(range(16), (False, True)):
        q = board(image, focus=i+1, extra=extra)
        extra = extra and lighting
        q.tick(5)
        original = [q.group(n) for n in range(16)]
        y_zoom, y_lamp, y_temp = (435, 502, 569) if extra else (380, 469, 558)
        settle_radio(q)

        def check(expected, q=q, i=i):
            frames = radio_cycle(q)
            assert all(f[0] == 0xA9 and f[1] == (i+10) % 16 for f in frames), (i, frames)
            assert {tuple(f[2:]) for f in frames} == set(expected), (i, frames, expected)
            counts["frames"] += len(frames)
            locked_to(q, i)

        q.tap(288, y_zoom)
        assert q.group()[6:8] == bytes([50, 0])
        q.tap(288, y_zoom)
        assert q.group()[7] == 1
        check([])
        for n in ZOOM[1:]:
            q.tap(430, y_zoom)
            assert q.group()[6:8] == bytes([n, 0])
            check([(0xB2, n)])
            counts["focal"] += 1
        q.tap(430, y_zoom)
        assert q.group()[6] == 200
        check([])
        q.tap(281, y_zoom)
        assert q.group()[7] == 1
        q.write(q.GROUPS + i*10 + 6, 35, 1)  # a lens update in auto
        q.tap(281, y_zoom)
        assert q.group()[6:8] == bytes([200, 0])
        q.tap(430, y_temp)  # stage temperature with lamp off
        assert q.group()[8] == 43 and q.group()[4] == 40
        check([])
        q.tap(210, y_lamp)
        check([(0xD3, 1), (0xD6, 0), (0xD1, 40), (0xD8, 43)])
        radio_cycle(q)  # allow any pending temperature update to drain
        q.tap(430, y_lamp)
        check([(0xD3, 1), (0xD6, 0), (0xD1, 41)])
        q.tap(45, y_temp)
        check([(0xD8, 42)])
        q.tap(230, y_lamp, 35)
        check([(0xD3, 1), (0xD6, 1)])
        q.tap(230, y_lamp)
        check([(0xD3, 0)])
        if extra:
            q.tap(430, 368)
            check([(0xC3, 57)])
            assert q.group()[8] == 42
        else:
            assert q.group()[9] == DEFAULT[9]
        q.tap(52, y_zoom)
        assert q.group()[0] == (i < (3 if DEVICE == "x3pron" else 5))
        assert q.group()[1:4] == bytes(DEFAULT[1:4])
        assert all(q.group(n) == original[n] for n in range(16) if n != i)
        locked_to(q, i)
    print(f"16 groups × 2 layouts, {counts['focal']} manual zoom steps and {counts['frames']} RF queue entries OK")


def gestures(image):
    count = 0
    for extra in (False, True):
        q = board(image, extra=extra)
        q.tick(12)
        tests = [(6, 435 if extra else 380, 204, 163, 0, 9),
                 (4, 502 if extra else 469, 117, 250, 10, 100),
                 (8, 569 if extra else 558, 117, 250, 18, 100)]
        if extra:
            tests.append((9, 368, 117, 250, 18, 100))
        for field, y, x, length, lo, hi in tests:
            for sign, step in product((-1, 1), (1, 3, 7, 19, 48, length)):
                data = list(DEFAULT)
                data[4] |= 128
                start = lo if sign == 1 else hi
                if field == 6:
                    data[6:8] = (ZOOM[start], int(not start))
                else:
                    data[field] = start | (128 if field == 4 else 0)
                q.set_group(1, data)
                origin = x if sign > 0 else x + length
                q.down(origin, y)
                for dx in [*range(step, length, step), length]:
                    # Go through adjacent rows/keys after acquiring the drag.
                    q.move(origin + sign * dx, y if dx < 4 + step else (80 if dx % 2 else 618))
                    n = 0 if dx < 4 else (dx * (hi-lo) + length // 2) // length
                    current = start + sign * n
                    if field == 6:
                        if current:
                            data[6] = ZOOM[current]
                        data[7] = int(not current)
                    else:
                        data[field] = current | (128 if field == 4 else 0)
                    assert q.group() == bytes(data), (field, dx, step, sign, q.group(), data)
                    count += 1
                before = q.group()
                q.up()
                assert q.group() == before
                locked_to(q, 1)
        q.set_group(1, DEFAULT)
        y = 569 if extra else 558
        q.down(190, y)
        for dx, expected in ((3, 42), (4, 43), (4, 43), (0, 42), (236, 100), (230, 98)):
            q.move(190+dx, y)
            assert q.group()[8] == expected
        q.up()
        q.set_group(1, DEFAULT)
        q.down(250, y)
        q.move(280, y)
        q.write(q.FOCUS, 3, 1)
        other = q.group()
        q.move(360, y)
        q.up()
        assert q.group() == other
    print(f"{count} drag samples, endpoints, fractional steps, overshoot, reversal and focus change OK")


def wheel(image):
    for i, extra in product(range(16), (False, True)):
        q = board(image, focus=i+1, extra=extra)
        q.tick(4)
        q.wheel(1)
        q.wheel(0)
        q.wheel(1)
        assert q.group()[1] == 90  # LOW starts off
        q.call(PANEL["panel_toggle"], 1)
        q.wheel(1)
        assert q.group()[1] > 90  # lower power
        q.wheel(0)
        q.wheel(1)
        assert q.read(q.spec.extras.enc_state_ram+1) == 2
        if extra:
            q.wheel(1)
            q.wheel(0)
            q.wheel(-1)
            q.wheel(0)
            assert q.group()[9] == 57
        if i < (3 if DEVICE == "x3pron" else 5):
            q.wheel(1)
            q.wheel(0)
            assert q.group()[0] == 1
            q.wheel(0)
        q.wheel(1)
        assert q.read(q.spec.extras.enc_state_ram+1) == 4 + extra
        for field, expected in ((6, 24), (4, 168), (8, 43)):
            if field != 6:
                q.wheel(1)
            q.tick()
            q.wheel(0)
            assert q.read(q.spec.extras.enc_state_ram) == 1
            q.wheel(-1)
            q.wheel(0)
            assert q.group()[field] == expected, (i, extra, field, q.group())
            assert not q.read(q.spec.extras.enc_state_ram)
            locked_to(q, i)
        q.wheel(-1)  # temperature -> brightness
        q.wheel(0)
        q.wheel(1)
        q.wheel(0)
        assert q.group()[4] == 167 and q.group()[8] == 43
        q.wheel(-1)
        q.wheel(-1)
        assert q.read(q.spec.extras.enc_state_ram+1) == (3 if i < (3 if DEVICE == "x3pron" else 5) else 2) + extra
    print("16 groups × 2 dial layouts, including fixed-M groups and separate flash temperature OK")


def lifecycle(image, before):
    for extra in (False, True):
        q = board(image, focus=0, extra=extra)
        old = board(before, focus=0, extra=extra)
        for b in (q, old):
            b.tick(16)
        assert q.frame().tobytes() == old.frame().tobytes()
        for _ in range(3):
            q.tap(225, 227, 12)
            q.tick(16)
            locked_to(q, 1)
            q.tap(230, 502 if extra else 469)
            original = q.group()
            q.swipe(230, 550, 5, -410, ticks=True)
            q.tick(25)
            locked_to(q, 2)
            q.tap(430, 435 if extra else 380)
            assert q.group(1) == original
            q.swipe(222, 132, 12, 400, ticks=True)
            q.tick(25)
            locked_to(q, 1)
            assert q.group() == original
            # Returning to the list retains its group cursor. Navigate
            # back to the exit stop when the next entry starts on power.
            if q.read(q.spec.extras.enc_state_ram+1) == 1:
                q.wheel(-1)
            assert not q.read(q.spec.extras.enc_state_ram, 2)
            q.wheel(0)
            q.tick(25)
            assert q.read(q.FOCUS) == 0 and q.read(q.VIEW+0x7394, 2) == 480
        q.tap(225, 227, 10)
        q.tick(18)
        q.swipe(220, 10, 10, 410, ticks=True)
        q.tick(28)
        assert q.read(q.FOCUS) == 18 and q.read(q.VIEW + LAYOUTS[DEVICE].drawer, 2) == 0
    print("List pixel identity, native entry, vertical transitions, group isolation, return and quick menu OK")


def power(image, before):
    layout = LAYOUTS[DEVICE]
    shift = 0x58 if layout.compact_power else 0
    q, old = board(image), board(before)
    for b in (q, old):
        b.tick(12)
    for fmt, alternate in product((0, 1), repeat=2):
        for b in (q, old):
            b.write(q.spec.extras.g_sys_cfg, fmt, 1)
        for n in (*range(131), 254, 90):
            for b in (q, old):
                data = list(DEFAULT)
                data[1] = n
                b.set_group(1, data)
                b.view_call(0x80, alternate, 1)
            panel = q.VIEW + layout.power[alternate] - shift
            original = old.read(panel + 0x284, 2)
            extended = fmt == 0 and 90 < n <= 130
            assert q.read(panel + 0x284, 2) == (layout.large_tid if extended else original)
            # The formatted denominator, fractional digits and power bytes
            # must be identical regardless of the display font.
            assert q.cpu.mem_read(panel + 0x5EC, 40) == old.cpu.mem_read(panel + 0x5EC, 40)
            assert q.group() == old.group()
    q.write(q.spec.extras.g_sys_cfg, 0, 1)
    q.tap(60, 253)
    q.tick(3)
    assert q.group()[1] == 90
    q.call(PANEL["panel_toggle"], 1)
    for x, expected in ((60, 93), (60, 97), (60, 100), (405, 97), (405, 93), (405, 90)):
        q.tap(x, 253)
        q.tick(3)
        assert q.group()[1] == expected
        assert q.read(q.VIEW + layout.power[0] + 0x284 - shift, 2) == (
            layout.large_tid if expected > 90 else q.spec.extras.gc_orig_tid
        )
    print("Power values, tenths, decimal layout, both animation panels and 1/512 boundary OK")


def screens(image, before, directory=None):
    def save(board, name):
        frame = board.frame()
        if directory:
            frame.save(directory / f"{name}.png")
        return frame

    if directory:
        directory.mkdir(parents=True, exist_ok=True)
    old = board(before)
    q = board(image)
    old.tick(16)
    q.tick(16)
    original = save(old, "before")
    first = save(q, "group")
    for bounds in ((0, 0, 480, 339), (0, 599, 480, 640)):
        assert original.crop(bounds).tobytes() == first.crop(bounds).tobytes()
    assert first.crop((10, 459, 470, 599)).tobytes() != original.crop((10, 459, 470, 599)).tobytes()
    q.damage()

    def compare(name):
        q.tick()
        damage = q.damage()
        assert damage
        for rect in damage:
            q.draw(rect)
        partial = q.pixels()
        save(q, name)
        assert q.pixels() == partial, f"Stale pixels after {name}"

    q.tap(278, 380)
    q.tap(244, 469)
    q.swipe(190, 558, 33)
    compare("adjust")
    q.tap(237, 469, 36)
    compare("prop")
    q.tap(52, 380)
    compare("ttl")
    q.tap(250, 261)
    compare("off")
    for n, extra in enumerate((False, True)):
        b = board(image, extra=extra)
        b.tick(10)
        b.set_group(1, [0, 130, 30, 192, 228, 0, 200, 0, 100, 100])
        b.view_call(0x80, 0, 1)
        save(b, "flash" if n else "limits")
        b = board(image, extra=extra, master=False, english=bool(n))
        b.tick(16)
        save(b, "master-en" if n else "master")
    q = board(image)
    q.tick(10)
    q.tap(240, 469)
    q.tick(3)
    q.frame()
    for rect in ((22, 358, 115, 74), (190, 408, 100, 146), (277, 515, 140, 72),
                 (15, 470, 410, 1), (360, 540, 3, 64)):
        x, y, w, h = rect
        clean = q.pixels()
        for j in range(y, y+h):
            q.cpu.mem_write(q.FB + (480*j+x)*2, b"\x01\xff"*w)
        q.draw(rect)
        assert q.pixels() == clean, f"Damage not repaired at {rect}"
    print("LCD before/after, original status and power, changes and clipped repaints OK")


def main():
    global DEVICE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=BOARDS, default=DEVICE)
    parser.add_argument("--matrix", action="store_true")
    parser.add_argument("--screens", type=Path)
    parser.add_argument("--static", action="store_true", help="No device image required")
    args = parser.parse_args()
    DEVICE = args.device
    static()
    static(True)
    if args.static:
        return
    raw = (ROOT / load(DEVICE).SPEC.image).read_bytes()
    _, plain = verify_image(raw, {"min_power": "8192"})
    limits(plain, 18, 100)
    groups(plain, lighting=False)
    before, image = verify_image(raw, {"min_power": "8192", "led_mgr": True})
    limits(image, 18, 100)
    release_and_guard(image)
    groups(image)
    gestures(image)
    wheel(image)
    lifecycle(image, before)
    power(image, before)
    screens(image, before, args.screens)
    if args.matrix:
        hit_regions(image)
        matrix(raw)


if __name__ == "__main__":
    main()
