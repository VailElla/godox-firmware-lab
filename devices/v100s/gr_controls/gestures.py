"""Regression paths using LVGL touch samples, not direct calls into the overlay."""

from lvgl import Board, S
from metering import E_FEC, MANUAL, OFF, TTL
from targets import hw


def fec(count):
    return (round(count * 8 / 3) if hw.device == "v100c" else 2 * count) & 255


def hold(q, x, y):
    q.input(x, y, 1)
    q.input(x, y, 1, q.long + 10)
    for _ in range(3):
        q.input(x, y, 1, 115)
    q.input(x, y, 0)


def verify_tracking(image, screens):
    q = Board(image)
    q.enable_low()
    q.sync(4)
    q.open(1)
    q.wr(0x2000005A, 0)  # 0.1 EV
    remote = S + 44 + 6
    initial = bytes(q.u.mem_read(remote + 6, 6 * 14))

    def values():
        return (
            q.rd(remote + 3, 1) or q.rd(hw.power + 1, 1),
            q.call(0x080BCDA4, 1),
            q.rd(remote + 1, 1),
            q.rd(remote + 2, 1),
        )

    # Cross diagonally into several other controls, then return. Start by
    # drifting vertically beyond the original hit rectangle in every case.
    paths = (
        (52, 161, 394, 130, 130, -1),
        (145, 186, 378, 9, 0, 1),
        (227, 102, 378, 90, 10, 1),
        (320, 102, 378, 32, 28, 1),
    )
    for row, (y, left, right, steps, start, sign) in enumerate(paths):
        expected = list(values())
        q.input(264, y, 1)
        q.input(263, (y + 90) % 360, 1)
        assert values() == tuple(expected)
        for tick in (*range(steps + 1), *range(steps - 1, -1, -1)):
            x = left + round(tick * (right - left) / steps)
            q.input(x, (y + tick * 17) % 360, 1)
            expected[row] = start + sign * tick
            assert values() == tuple(expected), (row, x, tick, values(), expected)
        q.input(0, 359, 1)
        q.input(479, 0, 1)
        q.input(479, 0, 0)
        expected[row] = start + sign * steps
        assert values() == tuple(expected) and q.rd(hw.mode + 1, 1) == MANUAL
        assert q.rd(S + 7, 1) == 2
        assert all(frame.startswith("a90b") for frame in q.sync(4))
    assert bytes(q.u.mem_read(remote + 6, 6 * 14)) == initial

    # Vertical-only motion cannot change modes. Swiping over +/- must not
    # trigger a repeat or a tap on release, even when held stationary.
    q.drag(260, 45, 258, 245)
    q.drag(238, 230, 241, 22)
    assert q.rd(hw.mode + 1, 1) == MANUAL and q.rd(remote, 1) == 2
    q.input(238, 230, 1)
    q.input(179, 328, 1)
    q.sync(3)
    q.render()
    q.frames.clear()
    for down in (1, 1, 0):
        q.input(179, 328, down, 700)
        q.call(q.redraw, q.refresh)
        assert not q.frames and not q.rd(remote + 4, 1)
        assert not q.sync()
    assert values()[2:] == (35, 60)
    q.drag(231, 356, 223, 22)  # Bottom margin accepts a CCT drag
    q.tap(322, 317)
    # Selecting a target alone sends nothing and cancels queued temperature.
    assert not q.sync(3)
    q.tap(440, 310)
    assert set(q.sync(3)) == {"a90bc338"}
    q.tap(322, 317)
    assert not q.sync(3)
    assert values()[2:] == (35, 42)
    q.drag(289, 144, 271, 56)
    q.drag(300, 48, 260, 223)
    assert values() == (75, 4, 35, 42)
    q.sync(4)
    if screens:
        q.render(screens / "tx-drag.png")

    # The two old label buttons no longer exist. Tap the wide strip to
    # toggle, hold it to follow power. No rounded D1 may cancel PROP.
    for duration, lamp, commands in (
        (0, 1, {"d300"}),
        (0, 2, {"d301", "d600", "d123"}),
        (750, 3, {"d301", "d601"}),
        (0, 1, {"d300"}),
        (0, 3, {"d301", "d601"}),
        (750, 2, {"d301", "d600", "d123"}),
    ):
        q.tap(124, 230, duration)
        assert q.rd(remote, 1) == lamp and values()[2:] == (35, 42)
        assert set(q.sync(4)) == {"a90b" + cmd for cmd in commands}
    for x, delta in ((44, -1), (440, 1)):
        q.tap(x, 230)
        assert values()[2] == (34 if delta == -1 else 35)
        q.tap(x, 310)
        assert values()[3] == (41 if delta == -1 else 42)
    # All 14 visible controls appear exactly once in the encoder order.
    for index in (*range(2, 14), 0, 1, 2):
        q.wheel(1)
        assert q.rd(S + 27, 1) == index
    print(
        "Power, zoom, LED and CCT: all drag positions, release, border, repeat, PROP and encoder passed"
    )


def verify_modes(image, tiles, screens):
    q = Board(image)
    q.enable_low()
    q.pick()
    for x in (60, 180, 300):
        q.tap(x, 300)
    q.tap(420, 300)
    q.sync(20)
    for i in tiles:
        addr = hw.mode + i if i < 5 else 0x1000FF88 + i - 5
        radio = f"a9{(i + 10) % 16:02x}"
        q.open(i)
        if q.rd(addr, 1) == OFF:
            q.tap(70, 144)
        assert q.rd(addr, 1) == MANUAL
        q.drag(311, 42, 155, 160)
        assert radio + "bc82" in q.sync(4)
        sequence = (OFF, TTL, MANUAL) if i <= 4 else (OFF, MANUAL)
        for action in ("tap", "hold", "main"):
            if action == "main":
                q.tap(28, 41)
            for target in sequence:
                if action == "main":
                    hold(q, 250, q.rect(q.row(i))[1] + 40)
                    assert not q.rd(S + 7, 1)
                elif action == "tap":
                    q.tap(267, 45)
                else:
                    hold(q, 267, 45)
                assert q.rd(addr, 1) == target, (i, action, target)
                frames = q.sync(4)
                assert all(f.startswith(radio) for f in frames)
                assert radio + ("b100", "bc82", "bcff")[target] in frames, (i, action, target, frames)
                if i < hw.native_count:
                    assert q.rd(hw.enabled + i, 1) == (target != OFF)
                    assert bool(q.rd(hw.active_mask, 1) & (1 << (i + hw.first_row))) == (target != OFF)
                if i == 4 and target == TTL and action == "tap":
                    q.tap(437, 43)
                    assert q.rd(hw.fec + 4 if not hw.first_row else E_FEC, 1) == fec(-1)
                    if screens:
                        q.render(screens / "tx-ttl.png")
                        q.tap(21, 47)
                        q.render(screens / "tx-ttl-list.png")
                        q.open(i)
                    q.tap(120, 47)
        if i > 4:
            continue
        # Check all signed TTL ticks and round-trip wheel and list values.
        q.open(i)
        q.tap(70, 145)
        q.tap(70, 145)
        fec_addr = hw.fec + i if i < hw.native_count else E_FEC
        q.input(243, 40, 1)
        for j in range(19):
            x = 161 + round(j * 233 / 18)
            q.input(x, 260, 1)
            assert q.rd(fec_addr, 1) == fec(9 - j)
        q.input(278, 45, 1)
        q.input(278, 45, 0)
        assert q.rd(fec_addr, 1) == 0
        q.tap(28, 41)
        y = q.rect(q.row(i))[1] + 40
        q.tap(433, y)
        assert q.rd(fec_addr, 1) == fec(-1)
        q.tap(90, y)
        assert q.rd(fec_addr, 1) == 0
        q.wheel(0, True)
        q.wheel(0, False)
        q.call(hw.less)
        q.poll()
        assert q.rd(fec_addr, 1) == fec(-1)
        q.call(hw.more)
        q.poll()
        assert q.rd(fec_addr, 1) == 0
        q.wheel(0, True)
        q.wheel(0, False)
        if i == 4 and hw.first_row:
            q.drag(240, y, 350, y)
            assert q.rd(fec_addr, 1) == 246
            q.drag(350, y, 240, y)
            assert q.rd(fec_addr, 1) == 0
    print("Main and detail mode cycles, power recall, A-E FEC, F/1/2/3 M/OFF and radio isolation passed")
