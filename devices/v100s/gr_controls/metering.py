"""Drive the V100S Sony packet builder and byte parser, down to the RF FIFO."""

from itertools import product

from lvgl import Board, S
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

MI = 0x2000041C
MODE = 0x20000515
FEC = 0x20000541
E_FEC = S + 147
E_TTL = S + 148
FLASH_STATE = 0x20000564
DIRECT = 0x1000FE88
READINGS = (32, 45, 56)
TTL, MANUAL, OFF = range(3)


def setup(q):
    def ready(u, _addr, _size, _data):
        u.reg_write(UC_ARM_REG_R0, 1)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    for addr in (0x0804DEFA, 0x0804DEFE):
        q.u.hook_add(UC_HOOK_CODE, ready, begin=addr, end=addr)
    for i in range(5):
        q.wr(0x2000126F + 3 + 6 * i, 0x80)  # Local and four native lamps present
    q.wr(MI + 10, 3)
    q.wr(0x200005AA, 0)
    q.wr(FLASH_STATE, 0)
    q.sync(3)


def packet(q):
    # Stop just before the SPI peripheral, after the native guard and checksum.
    q.call(0x08018FD4, end=0x080191DC)
    data = bytes(q.u.mem_read(q.u.reg_read(UC_ARM_REG_SP), 24))
    assert (0xD1 + sum(data[:23])) & 255 == data[23]
    return data


def receive(q, data):
    q.rf.clear()
    for byte in (*data, (sum(data) + 1) & 255):
        q.call(0x08019314, byte)
    assert not q.rd(MI + 0x19, 1)
    return [bytes.fromhex(frame) for frame in q.rf]


def shot(q, hss):
    pre = receive(q, [0xB2, 0x50, 37 | hss << 7])
    assert q.rd(FLASH_STATE, 1) == (0x18 if hss else 8)
    # Last byte deliberately differs from all three external meter readings.
    fire = receive(q, [0xB6, hss, 12, 16, *READINGS, 69])
    assert q.rd(FLASH_STATE, 1) == (0x1A if hss else 10)
    return pre, fire


def configure(q, modes, offsets, *, overlay=True):
    q.wr(FLASH_STATE, 0)
    q.wr(MODE, bytes(modes))
    q.wr(0x20000557, bytes(m != OFF for m in modes[:4]))
    q.wr(FEC, bytes(offsets[:4]))
    if overlay:
        q.wr(E_FEC, offsets[4])
        q.wr(E_TTL, int(modes[4] == TTL))
    q.sync(3)


def addressed(frames, cmd):
    return [(f[1] - 10, f[3]) for f in frames if f[2] == cmd and f[1] != 0x50]


def verify_metering(image, baseline):
    q, control = Board(image), Board(baseline)
    for board in (q, control):
        setup(board)
    shots = 0
    for modes in product((TTL, MANUAL, OFF), repeat=5):
        offsets = [(i * 6 - 12) & 255 for i in range(5)]
        configure(q, modes, offsets)
        before = bytes(q.u.mem_read(MODE, 17))
        data = packet(q)
        assert bytes(q.u.mem_read(MODE, 17)) == before
        assert list(q.u.mem_read(FEC, 4)) == offsets[:4] and q.rd(E_FEC, 1) == offsets[4]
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
                assert data[16 + 2 * j] == q.call(0x0800E994, offsets[owners[0]]) & 255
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
            expected = [(i, q.call(0x08008790, READINGS[j], offsets[i]) & 255) for i, j in slots.items()]
            assert addressed(fire, 0xB9) == expected, (modes, direct, hss, fire, expected)
            assert [i for i, _ in addressed(fire, 0xE5)] == (list(slots) if direct else [])
            if unchanged:
                control.wr(DIRECT, direct)
                assert (pre, fire) == shot(control, hss), modes
            shots += 1

    # A valid E preflash followed by OFF must never get a stale B9.
    configure(q, [OFF, OFF, OFF, OFF, TTL], [0] * 5)
    packet(q)
    receive(q, [0xB2, 0x50, 37])
    q.wr(MODE + 4, OFF)
    fire = receive(q, [0xB6, 0, 12, 16, *READINGS, 69])
    assert not addressed(fire, 0xB9)
    print(
        f"Sony MI checksum, A-E metering, HSS and direct EV passed for {shots} shots (243 mode combinations)"
    )
