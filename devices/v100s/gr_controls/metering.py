"""Drive the V100 packet builder and byte parser, down to the RF FIFO."""

from itertools import product

from lvgl import Board, S
from targets import hw
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

E_FEC = S + 147
E_TTL = S + 148
DIRECT = 0x1000FE88
READINGS = (32, 45, 56)
TTL, MANUAL, OFF = range(3)


def setup(q):
    def ready(u, _addr, _size, _data):
        u.reg_write(UC_ARM_REG_R0, 1)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    for addr in (hw.ready, hw.ready + 4):
        q.u.hook_add(UC_HOOK_CODE, ready, begin=addr, end=addr)
    for i in range(5):
        q.wr(hw.available + 3 + 6 * i, 0x80)  # Local and four native lamps present
    q.wr(hw.shoe + 9 + hw.first_row, {"v100s": 3, "v100c": 1, "v100n": 2, "v100f": 5, "v100o": 4}[hw.device])
    q.wr(hw.guard, 0)
    q.wr(hw.flash_state, 0)
    q.sync(3)


def packet(q):
    # Stop just before the SPI peripheral, after the native guard and checksum.
    q.call(hw.camera, end=hw.checksum)
    data = bytes(q.u.mem_read(q.u.reg_read(UC_ARM_REG_SP), 24))
    assert (0xD1 + sum(data[:23])) & 255 == data[23]
    return data


def receive(q, data):
    q.rf.clear()
    for byte in (*data, (sum(data) + 1) & 255):
        q.call(hw.parser, byte)
    assert not q.rd(hw.shoe + 0x18 + hw.first_row, 1)
    return [bytes.fromhex(frame) for frame in q.rf]


def shot(q, hss):
    pre = receive(q, [0xB2, 0x50, 37 | hss << 7])
    assert q.rd(hw.flash_state, 1) == (0x18 if hss else 8)
    # Last byte deliberately differs from all three external meter readings.
    fire = receive(q, [0xB6, hss, 12, 16, *READINGS, 69])
    assert q.rd(hw.flash_state, 1) == (0x1A if hss else 10)
    return pre, fire


def configure(q, modes, offsets, *, overlay=True):
    q.wr(hw.flash_state, 0)
    q.wr(hw.mode, bytes(modes))
    q.wr(hw.enabled, bytes(m != OFF for m in modes[:hw.native_count]))
    q.wr(hw.fec, bytes(offsets[:hw.native_count]))
    if overlay and hw.first_row:
        q.wr(E_FEC, offsets[4])
        q.wr(E_TTL, int(modes[4] == TTL))
    q.sync(3)


def addressed(frames, cmd):
    return [(f[1] - 10, f[3]) for f in frames if f[2] == cmd and f[1] != 0x50]


def verify_standard(image, stock):
    """Compare A and broadcast packets with the pristine sender, before RC9."""
    control, current = Board(stock), Board(image)
    for board in (control, current):
        setup(board)
    # Selecting Auto on RX must not enable linear TX.
    current.wr(DIRECT, 1)
    for hs, fec, gain in product((0, 1), (0, -6, 6, 18), (5, 15, 32, 48, 72, 90)):
        results = []
        for q in (control, current):
            configure(q, [TTL, OFF, OFF, OFF, OFF], [fec & 255, 0, 0, 0, 0], overlay=q is current)
            packet(q)
            sample = {
                "v100s": [0xB2, 80, 37 | hs << 7], "v100c": [0xB1, 80],
                "v100n": [0xB2, 1, 1], "v100f": [0xB1, 37], "v100o": [0xB1, 37, 1],
            }[hw.device]
            pre = receive(q, sample)
            main = receive(q, [0xB6, hs, 12] + [gain] * 5)
            assert not any(0xE0 <= f[2] <= 0xE5 for f in pre + main)
            assert len(addressed(main, 0xB9)) == 1
            # The stock UI also refreshes unselected manual groups.
            results.append([f for f in pre + main if f[1] in (10, 80)])
        expected, actual = results
        if hw.device == "v100s" and hs and fec > 0 and gain <= fec * 10 // 6:
            # The S low-end correction is retained even with B9 alone.
            expected = [f[:3] + b"\x00" if f[1:3] == b"\x0a\xb9" else f for f in expected]
        assert actual == expected, (hw.device, hs, fec, gain, expected, actual)
    print(f"{hw.device}: 48 standard TTL shots checked against the stock transmitter")


def verify_metering(image, baseline):
    if hw.device != "v100s":
        return verify_mount(image, baseline)

    q, control = Board(image), Board(baseline)
    for board in (q, control):
        setup(board)
    shots = 0
    for modes in product((TTL, MANUAL, OFF), repeat=5):
        offsets = [(i * 6 - 12) & 255 for i in range(5)]
        configure(q, modes, offsets)
        before = bytes(q.u.mem_read(hw.mode, 17))
        data = packet(q)
        assert bytes(q.u.mem_read(hw.mode, 17)) == before
        assert list(q.u.mem_read(hw.fec, 4)) == offsets[:4] and q.rd(E_FEC, 1) == offsets[4]
        # A-C keep their slots. D and E get unused OFF, then manual slots.
        # Only excess groups can share a camera reading.
        slots = {i: i for i in range(3) if modes[i] == TTL}
        spare = [i for m in (OFF, MANUAL) for i in range(3) if modes[i] == m]
        for i in (3, 4):
            if modes[i] == TTL:
                slots[i] = spare.pop(0) if spare else i - 3
        assert len(set(slots.values())) == min(3, len(slots))
        for j in range(3):
            owners = [i for i in slots if slots[i] == j]
            if owners:
                assert data[2] & 15 == TTL and data[9] & (2 << j), (modes, data)
                assert data[15 + 2 * j] == TTL
                assert data[16 + 2 * j] == q.call(hw.fmt_fec, offsets[owners[0]]) & 255
            else:
                assert data[15 + 2 * j] == modes[j]
        assert data[21] == (OFF if modes[3] == TTL else modes[3])
        unchanged = modes[3] != TTL and modes[4] != TTL
        if unchanged:
            configure(control, modes, offsets, overlay=False)
            assert data == packet(control), modes

        for direct, hss in product((0, 2), (0, 1)):
            q.wr(DIRECT, direct)
            pre, fire = shot(q, hss)
            assert [i for i, m in addressed(pre, 0xB1) if m == TTL] == list(slots)
            expected = [(i, q.call(hw.hss_correct, READINGS[j], offsets[i]) & 255) for i, j in slots.items()]
            assert addressed(fire, 0xB9) == expected, (modes, direct, hss, fire, expected)
            assert [i for i, _ in addressed(fire, 0xE5)] == (list(slots) if direct else [])
            if unchanged:
                control.wr(DIRECT, direct)
                assert (pre, fire) == shot(control, hss), modes
            shots += 1

    # D and E borrow A and B for their raw readings. Both have the
    # minimum B9 here, but the original gains differ by a full stop.
    for hss in (0, 1):
        for direct in (0, 2):
            configure(q, [OFF, OFF, OFF, TTL, TTL], [0, 0, 0, 18, 18])
            q.wr(DIRECT, direct)
            packet(q)
            receive(q, [0xB2, 0x50, 37 | hss << 7])
            fire = receive(q, [0xB6, hss, 0, 16, 10, 20, 56, 69])
            minimum = 0 if hss else 10
            assert addressed(fire, 0xB9) == [(3, minimum), (4, minimum)]
            expected = [(3, 82 if hss else 90), (4, 90 if hss else 98)]
            assert addressed(fire, 0xE5) == (expected if direct else []), fire
            shots += 1

    # A valid E preflash followed by OFF must never get a stale B9.
    configure(q, [OFF, OFF, OFF, OFF, TTL], [0] * 5)
    packet(q)
    receive(q, [0xB2, 0x50, 37])
    q.wr(hw.mode + 4, OFF)
    fire = receive(q, [0xB6, 0, 12, 16, *READINGS, 69])
    assert not addressed(fire, 0xB9)
    print(
        f"Sony MI checksum, A-E metering, HSS and direct EV passed for {shots} shots (243 mode combinations)"
    )


def preflash(q, slots):
    if hw.device == "v100n":
        frames = []
        for slot in sorted(set(slots.values())):
            frames.extend(receive(q, [0xB2, slot + 1, 1]))
        return [i for i, _ in addressed(frames, 0xB4)]
    data = {"v100c": [0xB1, 0x50], "v100f": [0xB1, 37], "v100o": [0xB1, 37, 1]}
    return [i for i, v in addressed(receive(q, data[hw.device]), 0xB1) if v == TTL]


def verify_mount(image, baseline):
    """Compare native A-D (A-E on C) against the unmodified RC9 sender.
    Check E separately against the mount's own metering and HSS functions.
    """
    q, control = Board(image), Board(baseline)
    for b in (q, control):
        setup(b)
    shots = 0
    for modes in product((TTL, MANUAL, OFF), repeat=5):
        offsets = [(-16, -8, 0, 8, 16)[i] if hw.device == "v100c" else (i - 2) * 6
                   for i in range(5)]
        offsets = [v & 255 for v in offsets]
        configure(q, modes, offsets)
        configure(control, modes, offsets, overlay=False)
        data, stock = packet(q), packet(control)
        assert tuple(q.u.mem_read(hw.mode, 5)) == modes
        assert list(q.u.mem_read(hw.fec, hw.native_count)) == offsets[:hw.native_count]
        slots = {i: i for i in range(hw.native_count) if modes[i] == TTL}
        extra = bool(hw.first_row and modes[4] == TTL)
        if extra:
            spare = [i for m in (OFF, MANUAL) for i in range(4) if modes[i] == m]
            j = slots[4] = spare[0] if spare else 1
            assert data[9] & (2 << j) and data[15 + j * 2] == TTL
            if spare:
                assert data[16 + j * 2] == q.call(hw.fmt_fec, offsets[4]) & 255
            assert q.rd(E_FEC, 1) == offsets[4]
        else:
            assert data == stock, (modes, data, stock)
        for direct, hss in product((0, 2), (0, 1)):
            for b in (q, control):
                b.wr(DIRECT, direct)
                b.wr(hw.flash_state, 0)
            pre = preflash(q, slots)
            assert sorted(pre) == list(slots), (modes, slots, pre)
            preflash(control, {i: i for i in slots if i < hw.native_count})
            payload = [0xB6, hss, 12, 16, *READINGS, 69]
            fire = receive(q, payload)
            native = receive(control, payload)
            assert q.rd(hw.flash_state, 1) == (0x1A if hss else 10)
            expected = addressed(native, 0xB9)
            if extra:
                raw = q.rd(hw.meter + slots[4] + 1, 1)
                # F/O receive a shared reading. N supplies individual bytes.
                assert raw == ((*READINGS, 69)[slots[4]] if hw.device == "v100n" else 16)
                fn = hw.hss_correct if hss else 0x08008790
                expected.append((4, q.call(fn, raw, offsets[4]) & 255))
            assert addressed(fire, 0xB9) == expected, (modes, hss, direct, expected, fire)
            assert [i for i, _ in expected] == list(slots), (modes, expected)
            assert [i for i, _ in addressed(fire, 0xE5)] == (list(slots) if direct else [])
            shots += 1
    if hw.device in ("v100o", "v100f"):
        # E and A share a reading. Preserve a three-stop difference
        # even where the lower B9 would discard the last few detents.
        for hss in (0, 1):
            configure(q, [TTL, OFF, OFF, OFF, TTL], [0, 0, 0, 0, 18])
            q.wr(DIRECT, 2)
            packet(q)
            preflash(q, {0: 0, 4: 1})
            fire = receive(q, [0xB6, hss, 12, 0, *READINGS, 69])
            a, e = addressed(fire, 0xE5)
            assert (a[0], e[0], a[1] - e[1]) == (0, 4, 24), fire
            shots += 1
    if hw.first_row:
        configure(q, [OFF, OFF, OFF, OFF, TTL], [0] * 5)
        packet(q)
        preflash(q, {4: 0})
        q.wr(hw.mode + 4, OFF)
        fire = receive(q, [0xB6, 0, 12, 16, *READINGS, 69])
        assert not addressed(fire, 0xB9)
    print(f"{hw.device}: camera packet, preflash, HSS and Direct EV passed for {shots} shots")
