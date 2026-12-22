"""Exercise the actual V100 Thumb functions and render the TX Gr screens offline."""

from __future__ import annotations

import argparse
import sys
from itertools import product
from pathlib import Path
from unittest.mock import patch

from lvgl import BASE, Board, S
from targets import DEVICES, hw, select_device

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "keypatch"))

from families import cm4_v100 as cm
from families import v100s_gr
from gestures import verify_modes, verify_tracking
from lighting import verify_policy, verify_preferences, verify_protocol_boot, verify_scenes, verify_tcm
from metering import verify_metering, verify_standard
from settings import verify_languages, verify_switches

from devices import load

KEY = 0xD798  # Public fixture only
TILES = (0, 1, 2, 3, 4, 5, 7, 8, 9)
ALL = sum(1 << i for i in TILES)
OPTIONS = {"tx_gr_scroll": True}


def build(stock, options):
    image, _ = load(hw.device).apply(stock, KEY, options)
    checks = load(hw.device).verify(image, KEY, options)
    assert checks and all(ok for ok, _ in checks), [s for ok, s in checks if not ok]
    return image


def verify_overlay(stock):
    try:
        load(hw.device).apply(stock[:-1], KEY, OPTIONS)
    except ValueError:
        pass
    else:
        raise AssertionError("truncated OEM image accepted")
    baseline = build(stock, {"tx_gr_scroll": False})
    assert build(stock, {}) == build(stock, OPTIONS)
    # Gr also moves the top-bar controls to Settings in the shared assembler.
    # Isolate this layout so that all overlay instructions still have to match.
    with patch.object(v100s_gr, "patches", return_value=[]):
        menu_only, _ = load(hw.device).apply(stock, KEY, OPTIONS)
    assert menu_only != baseline
    expected = bytearray(menu_only)
    for address, before, after, note in v100s_gr.patches(hw.device):
        start = address - BASE
        assert expected[start : start + len(before)] == before, note
        expected[start : start + len(before)] = after
    image = build(stock, OPTIONS)
    assert image == expected
    print("Original SHA-256 guard, default-on output, hook sites and Thumb verification passed")
    return image, baseline


def mode(q, i):
    return q.rd(hw.mode + i if i < 5 else 0x1000FF88 + i - 5, 1)


def power(q, i):
    native = q.rd(hw.power + i if i < 5 else 0x1000FF98 + i - 5, 1)
    extended = q.rd(S + 44 + i * 6 + 3, 1)
    assert 0 <= native <= 100 and (not extended or (100 < extended <= 130 and native == 100))
    return extended or native


def verify_display(image, screens):
    if screens:
        screens.mkdir(exist_ok=True, parents=True)
    q = Board(image)

    def render(name):
        q.render(screens / (name + ".png") if screens else None)

    q.enable_low()
    q.sync(4)
    q.bottom()
    render("tx-footer")
    q.tap(245, q.y)
    assert q.rd(S + 7, 1) == 1
    render("tx-select")
    q.tap(60, 300)
    q.tap(420, 180)
    q.tap(420, 60)
    assert q.rd(S, 2) == 0x3F and not q.rd(S + 5, 1)

    # From the native power row, edit D through touch and let the native sync
    # loop reach the CC2500 boundary. No synthetic commands are injected.
    q.open(3)
    q.drag(300, 30, 160, 30)
    q.drag(310, 225, 179, 225)
    q.tap(431, 315)
    for _ in range(7):
        q.tap(442, 145)
    render("tx-detail")
    assert power(q, 3) == 130
    frames = set(q.sync(6))
    assert {"a90dbc82", "a90db269", "a90dd301", "a90dd600", "a90dd123", "a90dd82a"} <= frames, frames
    assert all(f.startswith("a90d") for f in frames), frames
    q.tap(17, 49)
    render("tx-8192")
    y = q.rect(q.row(3))[1] + 40
    q.tap(430, y)
    assert power(q, 3) == 127
    q.tap(90, y)
    assert power(q, 3) == 130

    for n in (6, 9):
        q.pick()
        for j in range(n):
            q.tap(60 + 120 * (j % 3), 60 + 120 * (j // 3))
        if n == 9:
            q.tap(420, 180)
        q.tap(420, 300)
        if n == 6:
            assert q.rd(S, 2) == 63 and mode(q, 3) == 1
            q.tap(420, 300)
        assert q.rd(S, 2) == (0 if n == 6 else ALL)
        assert all(mode(q, i) == 2 for i in TILES)
        assert len(q.children(q.rd(hw.list_view))) == 17 + hw.first_row
        if n == 6:
            assert "a90dd300" in q.sync(20)
            assert all(q.rect(q.row(i))[3] < 42 for i in range(16))
    assert q.rd(S + 5, 1) == 1
    # Restoring hidden rows must not re-enable flash output.
    assert sum(q.rect(q.row(i))[1] >= q.rect(q.child(q.rd(hw.list_view), 0))[1] for i in range(16)) == 9
    q.tap(75, 331)
    assert q.rd(q.screen + 16) == 0x5A000000
    q.tap(75, 331)
    assert q.rd(q.screen + 16) == 0
    q.open(7)
    q.tap(72, 143)
    assert mode(q, 7) == 1 and all(mode(q, i) == 2 for i in TILES if i != 7)
    assert "a901b101" in q.sync(4)
    q.wr(0x1000FE82, 1)  # Physical back/SET event
    q.poll()
    assert not q.rd(S + 7, 1)
    print("LVGL render, touch, cancel, hide/remove/restore, group 1 addressing and ZOOM passed")


def verify_power_drag(image):
    """Run real touch timers through LONG/REPEAT, including a delayed first move."""
    q = Board(image)
    q.enable_low()
    q.sync(4)

    def pause(x, y):
        for delay in (q.long + 10, 145, 145):
            q.input(x, y, 1, delay)

    # Local row: a drag followed by a pause must not turn the flash off.
    if hw.first_row:
        y = q.rect(q.row(-1))[1] + 40
        q.input(240, y, 1)
        q.input(260, y, 1)
        pause(310, y)
        q.input(310, y, 0)
        assert q.rd(hw.mode_first, 1) == 1
        q.input(250, y, 1)
        pause(250, y)
        assert q.rd(hw.mode_first, 1) == 1
        q.input(250, y, 0)
        assert q.rd(hw.mode_first, 1) == 2

    # Native and compact rows, including a full round trip in one gesture.
    for i in (0, 1, 2, 3, 4, 5):
        radio = f"a9{i + 10:02x}bc"
        for step in (0, 1):
            q.open(i)
            if mode(q, i) == 2:
                q.tap(70, 145)
            q.wr(0x2000005A, step)
            q.input(280, 45, 1)
            pause(280, 45)
            assert mode(q, i) == 1
            q.input(221, 45, 1)
            q.input(221, 45, 0)
            assert mode(q, i) == 1 and power(q, i) == 97
            q.tap(23, 52)
            y = q.rect(q.row(i))[1] + 40
            q.sync(5)
            q.input(370, y, 1)
            pause(370, y)
            assert mode(q, i) == 1 and power(q, i) == 97
            grid = [v for v in range(97, 131) if not step or v % 10 in (0, 3, 7)]
            ticks = 39 if step else 130
            for n, value in enumerate(grid[1:], 1):
                x = 370 - max(4, round(n * 430 / ticks))
                q.input(x, y, 1)
                if value == 100:
                    pause(x, y)
                assert (mode(q, i), power(q, i)) == (1, value), (i, step, value, power(q, i))
                frames = [f for f in q.sync(3) if f.startswith(radio)]
                assert set(frames) == {radio + f"{value:02x}"}, (i, value, frames)
            q.input(180, y, 1)  # Beyond minimum. Reverse without dead travel.
            for n, value in enumerate(reversed(grid[:-1]), 1):
                x = 180 + round(n * 430 / ticks)
                q.input(x, y, 1)
                assert (mode(q, i), power(q, i)) == (1, value), (i, step, value)
            pause(x, y)
            q.input(x, y, 0)
            assert not q.rd(S + 7, 1) and mode(q, i) == 1 and power(q, i) == 97
            assert radio + "ff" not in q.sync(3)
            # Returning to touch-down never re-arms a long press.
            q.input(240, y, 1)
            q.input(280, y, 1)
            pause(240, y)
            q.input(240, y, 0)
            assert mode(q, i) == 1 and power(q, i) == 97 and not q.rd(S + 7, 1)
    print("Local and A-F: paused drags, repeats, all 1/1024 to 1/8192 steps and reverse passed")


def verify_sender_flash(image):
    """Exercise both C local mode readers, stopping before any firing primitive."""
    if hw.first_row:
        return
    q = Board(image)
    q.enable_low()
    q.sync(4)
    q.open(0)
    q.drag(315, 44, 153, 44)
    assert power(q, 0) == 130 and "a90abc82" in q.sync(3)
    sender = 0x20000547
    q.wr(sender, 1)
    for expected in (2, 1):
        q.call(0x0800AC42, 0, 0, sender, hw.power,
               end=0x0800AC84 if expected == 2 else 0x0800AC7E, count=100)
        end = 0x0800E548 if expected == 2 else 0x0800E542
        assert q.call(0x0800E536, end=end, count=100) == expected
        assert q.rd(sender, 1) == 1 and mode(q, 0) == 1
        if expected == 2:
            q.drag(175, 44, 318, 44)
            assert power(q, 0) <= 100
    print("C: remote A under 1/1024 cannot arm a brighter local pulse")


def verify_steps(image):
    q = Board(image)
    q.enable_low()
    q.sync(4)
    for i in (0, 4, 5):
        for step in (1, 0):
            q.wr(0x2000005A, step)
            q.open(i)
            if mode(q, i) == 2:
                q.tap(69, 143)
            q.drag(310, 44, 158, 44)
            assert power(q, i) == 130
            q.wheel(1)
            q.wheel(0, True)
            q.wheel(0, False)
            q.wheel(1)
            assert power(q, i) == (127 if step else 129)
            q.wheel(-1)
            assert power(q, i) == 130
            q.tap(23, 52)
            y = q.rect(q.row(i))[1] + 39
            grid = [k for k in range(94, 131) if not step or k % 10 in (0, 3, 7)]
            for x, sequence in [(433, reversed(grid[:-1])), (80, grid[1:])]:
                for value in sequence:
                    q.tap(x, y)
                    assert power(q, i) == value, (i, step, value, power(q, i))
                    assert not q.rd(S + 7, 1)
            for x1, x2 in [(200, 60), (230, 280), (275, 165), (150, 390)]:
                previous = power(q, i)
                q.drag(x1, y, x2, y)
                value = power(q, i)
                assert not q.rd(S + 7, 1)
                assert value <= previous if x2 > x1 else value >= previous
    print("A, E, F: full and compact rows, encoder, 0.1/0.3 EV, +/- and drag across 1/1024 passed")


def verify_menu(image, stock, screens):
    ext = load(hw.device).SPEC.ext_sl
    ram = ext.ext_sram
    q = Board(image)
    # Original status strip, with no leftover touch targets or badge pixels.
    top = (0, 0, 480, 42)
    assert q.render().crop(top).tobytes() == Board(stock).render().crop(top).tobytes()
    for x in (95, 152, 198):
        q.tap(x, 16)
    assert q.rd(ram + 0x10, 1) == q.rd(ram + 1, 1) == 0 and q.rd(ext.mode_byte_ram, 1) == 1
    for n, mode in enumerate((2, 0, 1)):
        q.wr(hw.language, n % 2)
        q.settle(3, 33)
        q.call(hw.scene_select, 5, 1)  # Native shortcuts screen
        q.settle()
        q.tap(75, 62)
        q.settle()
        assert q.rd(hw.scene, 1) == 3
        container = q.rd(ext.menu_ui_struct + ext.menu_cont_off)
        key, local, led = (q.rd(ram + off) for off in (0x14, 4, 0x34))
        assert all(row in q.children(container) for row in (key, local, led))
        q.call(hw.scroll, container, 3200, 0)
        q.layout()
        assert q.rect(local) == (10, 184, 469, 261) and q.rect(led) == (10, 272, 469, 349)
        if screens and not n:
            q.render(screens / "tx-settings.png")
        q.tap(96, 305)
        assert q.rd(ram + 1, 1) == 1
        q.tap(425, 305)
        assert q.rd(ram + 1, 1) == 0
        q.tap(239, 222)
        assert q.rd(ext.mode_byte_ram, 1) == mode
        q.call(hw.scroll, container, 0, 0)
        q.layout()
        q.call(hw.scroll, container, q.rect(key)[1] - 8, 0)
        q.layout()
        for value in (1, 0):
            q.tap(236, q.rect(key)[1] + 36)
            assert q.rd(ram + 0x10, 1) == value
        if n == 1:
            q.wr(0x1000FE82, 1)  # Physical HOME
            q.poll()
        else:
            q.call(hw.scene_select, 1, 1)  # Direct scene change, without the HOME cleanup
        q.settle()
        assert q.rd(hw.scene, 1) == 1 and q.rd(ext.mode_byte_ram, 1) == mode
        if mode != 2:
            assert len(q.children(q.rd(hw.list_view))) == 17 + hw.first_row
            q.open(4)
            q.tap(19, 42)
    print("OEM status pixels, settings rows, LED, KEY, M/RPT/TTL, HOME and direct return passed")


def save_record(q):
    q.call(hw.save_record, hw.record)
    return bytes(q.u.mem_read(hw.record, 80))


def load_record(q, record):
    q.wr(0x081FF800 + 24 * 80, record)
    q.call(hw.load_record)
    return bytes(q.u.mem_read(hw.flag_first, 5))


def verify_old_groups(image):
    """A live old row survives scroll and edit. Retire only explicitly chosen rows."""
    for mask in (0x40, 0xFC00, 0xFC5F, 0):
        q = Board(image)
        q.sync(4)
        for i in range(16):
            addr = hw.mode + i if i < 5 else 0x1000FF88 + i - 5
            q.wr(addr, 1 if mask & (1 << i) else 2)
            q.wr(addr + (12 if i < 5 else 16), 35 + i)
        q.wr(S, mask, 2)
        q.poll()
        for confirm in (False, True):
            q.pick()  # Scroll to the bottom and open the regular picker.
            q.tap(60, 295)  # Add group 1.
            q.tap(420, 295 if confirm else 60)
            assert q.rd(S, 2) == (mask | 128 if confirm else mask)
        hidden = mask & ~ALL
        if not hidden:
            continue
        first = hidden & -hidden
        for confirm in (False, True):
            q.options()
            q.tap(80, 260)  # OLD
            q.tap(60, 60)
            q.tap(420, 295)
            assert q.rd(S, 2) == mask | 128
            q.tap(420, 295 if confirm else 60)
            kept = (mask | 128) & ~(first if confirm else 0)
            assert q.rd(S, 2) == kept
            for i in range(16):
                if hidden & (1 << i):
                    assert mode(q, i) == (1 if kept & (1 << i) else 2)
                    assert power(q, i) == 35 + i
    print("Legacy-only, mixed and empty lists, scroll, cancel and single removal passed")


def verify_settings(image, baseline, stock):
    """Use the real record encoders and the three different boot readers."""
    writer, current, previous, original = [
        Board(raw, start_ui=False) for raw in (image, image, baseline, stock)
    ]
    writer.call(hw.reset)
    ext = load(hw.device).SPEC.ext_sl.ext_sram
    preserved = (
        ext + 0x10,
        ext + 0x11,
        ext + cm.AR_OFF_FLAG,
        hw.step_cache,
        0x2000005A,
        hw.local_mode,
        hw.role,
    )
    damaged = 0
    for i in range(0x800):
        if i & 0x40:  # No group 0 tile
            continue
        mask, mono = i & ALL, i >> 10
        flags = bytes((i >> b) & 1 for b in range(5))
        writer.wr(hw.flag_first, flags)
        writer.wr(hw.role, 3)
        writer.wr(hw.local_mode, b"\1" * 6)
        writer.wr(hw.power_first, bytes([30, 40, 50, 60, 70, 80]))
        writer.wr(ext + 0x10, bytes([i & 1, (i >> 1) & 1, 0, cm.PERSIST_MAGIC]))
        writer.wr(ext + cm.AR_OFF_FLAG, (i >> 2) & 1)
        writer.wr(hw.step_cache, 0x80 | ((i >> 2) & 0x3F))
        writer.wr(0x2000005A, (i >> 3) & 1)
        writer.wr(S + 4, 0)
        control = save_record(writer)
        writer.wr(S + 4, 1)
        writer.wr(S, mask, 2)
        writer.wr(S + 5, mono)
        tagged = save_record(writer)
        assert tagged[:41] == control[:41] and tagged[46:] == control[46:]
        assert bytes(n & 1 for n in tagged[41:46]) == flags
        for board in (current, previous, original):
            assert load_record(board, tagged) == flags
            assert list(board.u.mem_read(hw.power_first, 5)) == [30, 40, 50, 60, 70]
        assert current.rd(S, 2) == mask and current.rd(S + 5, 1) == mono
        assert current.rd(S + 4, 1) == 1
        assert all(current.rd(addr, 1) == previous.rd(addr, 1) for addr in preserved)
        if i % 17 == 0:
            for j in range(28):
                bad = bytearray(tagged)
                bad[41 + j // 7] ^= 1 << ((j % 7) + 1)
                load_record(current, bad)
                assert current.rd(S, 2) == 63 and not current.rd(S + 5, 1)
                damaged += 1
        load_record(current, control)
        assert current.rd(S, 2) == 63 and not current.rd(S + 5, 1)

    # No restore of remote-only output at the brighter OEM limit.
    for i in range(hw.native_count):
        writer.wr(S + 47 + 6 * i, 130)
        writer.wr(S + 49 + 6 * i, 100)
        writer.wr(hw.power + i, 100)
        writer.wr(hw.mode + i, 1)
    record = save_record(writer)
    for i in range(hw.first_row, 5):
        assert record[31 + i] == 2 and not record[41 + i] & 1
    writer.call(hw.reset)
    assert writer.u.mem_read(S, 256) == bytes(256)
    print(f"1024 selections, 3 boot readers, {damaged} damaged records, reset and low output passed")


def verify_lights(stock, plain, extended):
    for image, expected in ((plain, "a90bd82b"), (extended, "a90bc338")):
        q = Board(image)
        q.sync(8)
        q.open(1)
        q.sync(5)
        q.tap(435, 315)
        assert set(q.sync(3)) == {"a90bd82a"}
        q.tap(220, 315)
        assert not q.sync(3)
        q.tap(435, 315)
        assert set(q.sync(3)) == {expected}
    for built_in in (True, False):
        image = build(stock, {"led_mgr": True, "led_flash_mode": built_in, "tx_gr_scroll": False})
        q = Board(image)
        q.sync(8)
        q.scroll(1800)
        strip = q.rd(S + 8)
        assert q.rect(strip) == (0, 214, 479, 295)
        assert q.render().size == (480, 360)
        for addr in (10, 11, 12, 13, 14, 15, 1, 2, 3):
            for command, value in ((0xD3, 1), (0xD1, 51), (0xD8, 43), (0xC3, 57)):
                q.tap(441, 250)
                assert not q.sync(3)
                q.tap(325, 250)
                frames = q.sync(4)
                assert set(frames) == {f"a9{addr:02x}{command:02x}{value:02x}"}, frames
                q.tap(132, 250)
            q.tap(38, 250)
        q.tap(325, 250)
        q.tap(38, 250)
        assert not q.sync(3)
        q.tap(325, 250)
        q.wr(hw.role + 3, 0x37)
        assert not any(frame[4:6] == "d3" for frame in q.sync(3))
    print("Modelling colour, opt-in pulse colour and independent native-list lamp strip OK")


def verify_options(stock):
    keys = [o["id"] for o in load(hw.device).DEVICE["options"] if o["id"] not in ("tx_gr_scroll", "tx_id")]
    for values in product((False, True), repeat=len(keys)):
        image = build(stock, {**dict(zip(keys, values)), **OPTIONS})
        q = Board(image)
        q.enable_low()
        q.pick()
        q.tap(60, 295)
        q.tap(414, 300)
        q.open(7)
        q.tap(73, 138)
        q.drag(315, 44, 153, 44)
        q.tap(443, 145)
        q.tap(66, 225)
        q.tap(443, 312)
        assert "a901bc82" in q.sync(3), values
        q.tap(21, 42)
        q.tap(61, 329)
        assert q.rd(q.screen + 16) == 0x5A000000, values
    print(f"Picker, group 1 at 1/8192 and ZOOM passed with {2 ** len(keys)} option combinations")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=DEVICES, default="v100s")
    parser.add_argument("--stock", type=Path, help="V100 raw OEM image")
    parser.add_argument("--matrix", action="store_true", help="Test all feature combinations")
    parser.add_argument("--x3", type=Path, help="Compare colors and radio fields with X3 Pro S V1.11")
    parser.add_argument("--screens", type=Path, help="Save the firmware's RGB565 display as PNGs")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Assertions must be enabled")
    select_device(args.device)
    args.stock = args.stock or (ROOT / load(hw.device).DEVICE["image"])
    if not args.stock.is_file():
        parser.error(f"Missing V100 OEM firmware {args.stock}")
    stock = args.stock.read_bytes()
    image, baseline = verify_overlay(stock)
    extended = build(stock, {**OPTIONS, "led_mgr": True})
    verify_lights(stock, image, extended)
    verify_display(image, args.screens)
    verify_tracking(extended, args.screens)
    verify_modes(image, TILES, args.screens)
    verify_menu(image, stock, args.screens)
    verify_switches(baseline, gr=False)
    verify_switches(image, gr=True, screens=args.screens)
    verify_languages(image, args.screens)
    verify_standard(image, stock)
    verify_metering(image, baseline)
    verify_power_drag(image)
    verify_steps(image)
    verify_sender_flash(image)
    verify_settings(image, baseline, stock)
    verify_old_groups(image)
    verify_policy(image, args.screens)
    verify_preferences(image)
    verify_protocol_boot(image)
    verify_scenes(extended, args.screens)
    verify_tcm(image)
    if args.matrix:
        verify_options(stock)
    if args.x3:
        from reference import compare

        compare(args.x3.read_bytes(), image, TILES)


if __name__ == "__main__":
    main()
