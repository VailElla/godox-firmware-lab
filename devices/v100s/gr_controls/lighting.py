
"""V100 Gr policy, lighting journal and camera-to-radio conversion replays."""

from itertools import product

from lvgl import Board, S
from metering import (
    DIRECT, E_FEC, E_TTL, READINGS, TTL, MANUAL, OFF, addressed, configure, packet, preflash, receive, setup,
)
from targets import hw
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1

POLICY = S + 154
SAMPLE = S + 172
STAGED = SAMPLE + 5
BANK = 0x1000FB18
PAGES = 0x081FB000
BANK_BYTES = 320
SCENE_BYTES = 76
HOME = 0x1000FE82


def hook(q, addr, fn):
    def work(u, pc, size, data):
        result = fn(u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1))
        u.reg_write(UC_ARM_REG_R0, result or 0)
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    q.u.hook_add(UC_HOOK_CODE, work, begin=addr, end=addr)


def toggle(q, i):
    old = q.rd(POLICY, 1)
    q.options()
    q.tap(80 + i * 160, 90)
    q.tap(400, 270)
    assert q.rd(POLICY, 1) == old ^ (1 << i)
    q.scroll(0)


def verify_policy(image, screens):
    q = Board(image)
    assert q.rd(POLICY, 1) == 0
    q.sync(5)
    q.open(0)
    q.drag(310, 40, 156, 40)
    assert q.rd(hw.power, 1) == 80 and "a90abc50" in q.sync(3)
    q.drag(185, 40, 399, 40)
    q.tap(433, 39)
    assert not q.rd(hw.power, 1) and not q.rd(S + 47, 1)
    q.tap(27, 47)
    toggle(q, 1)
    q.open(0)
    assert not q.rd(S + 47, 1)
    q.tap(433, 39)
    assert q.rd(S + 47, 1) == 254 and "a90abcfe" in q.sync(3)
    q.tap(116, 40)
    assert not q.rd(S + 47, 1) and "a90abc00" in q.sync(3)
    q.tap(433, 39)
    q.tap(27, 47)
    toggle(q, 1)
    assert q.rd(hw.mode, 1) == OFF and "a90abcff" in q.sync(4)
    assert q.rd(hw.mode + 1, 1) == MANUAL and q.rd(hw.power + 1, 1) == 50
    toggle(q, 1)
    assert q.rd(hw.mode, 1) == OFF
    toggle(q, 0)
    q.open(1)
    q.drag(300, 47, 153, 47)
    assert "a90bbc82" in q.sync(3)
    q.tap(27, 47)
    toggle(q, 0)
    assert q.rd(hw.mode + 1, 1) == OFF and "a90bbcff" in q.sync(3)
    assert q.rd(S + 53, 1) == 130
    if screens:
        q.render(screens / "tx-hold.png")

    # Simulate an older installation with an active number 7.
    q.wr(0x1000FF88 + 8, MANUAL)
    q.wr(0x1000FF98 + 8, 59)
    q.poll()
    before = q.rd(S, 2)
    assert before & (1 << 13)
    q.pick()
    q.tap(60, 295)
    q.tap(420, 295)
    assert q.rd(S, 2) == before | 128 and q.rd(0x1000FF90, 1) == MANUAL
    for confirm in (False, True):
        q.options()
        q.tap(80, 260)
        q.tap(60, 60)
        q.tap(420, 295)
        if screens:
            q.render(screens / "tx-confirm.png")
        assert q.rd(0x1000FF90, 1) == MANUAL
        q.tap(420, 295 if confirm else 60)
        assert q.rd(0x1000FF90, 1) == (OFF if confirm else MANUAL)
    print("Native 1/256, explicit OD, independent LOW, hold, legacy groups and removal passed")


class Flash:
    """Only the hardware operations are replaced. The writer and scan run on the MCU image."""

    def __init__(self, q):
        self.q = q
        self.words = self.erase_count = 0
        self.fail = -1
        self.locked = True
        q.wr(0x1FFF7A22, 2048, 2)
        q.wr(PAGES, b"\xff" * 8192)
        a = hw.flash_lock
        hook(q, a + 0xD0, lambda x, y: setattr(self, "locked", False))
        hook(q, a, lambda x, y: setattr(self, "locked", True))
        hook(q, a - 12, lambda x, y: 0)
        hook(q, a + 0x10, self.erase)
        hook(q, a + 0xF8, self.program)

    def erase(self, a, _):
        assert not self.locked and a in (PAGES, PAGES + 4096)
        self.erase_count += 1
        self.q.wr(a, b"\xff" * 4096)

    def program(self, a, val):
        assert not self.locked and PAGES <= a < PAGES + 8192 and not (a & 3)
        if self.fail == self.words:
            return 1
        self.words += 1
        assert self.q.rd(a) == 0xFFFFFFFF
        self.q.wr(a, val, 4)


def bank_open(q):
    q.bottom()
    q.tap(78, q.y)
    assert q.rd(S + 7, 1) == 4


def press(q, key):
    q.tap(60 + key * 120, 312)


def verify_scenes(image, screens=None, cuts=True):
    q = Board(image)
    flash = Flash(q)
    q.enable_low()
    configure(q, [MANUAL] * 4 + [TTL], [0, 0, 0, 0, 6])
    q.open(2)
    q.drag(310, 45, 159, 45)
    q.tap(435, 315)
    q.tap(220, 315)
    q.tap(435, 315)
    q.tap(435, 150)
    q.tap(30, 40)
    q.sync(8)
    bank_open(q)
    assert q.rd(BANK + 4) == 0
    for i in range(4):
        q.tap(60 + 120 * i, 63)
        press(q, 1)
        assert flash.words == i * BANK_BYTES // 4
        press(q, 1)
        assert flash.locked and q.rd(BANK + 4) == i + 1
        assert q.rd(BANK + 8 + i * SCENE_BYTES + 2, 1) == 1
    q.tap(60, 63)
    press(q, 1)
    if screens:
        q.render(screens / "tx-scenes.png")
    press(q, 3)
    assert flash.words == BANK_BYTES
    q.open(2)
    q.drag(177, 44, 379, 44)
    q.tap(24, 44)
    toggle(q, 1)
    configure(q, [MANUAL] * 4 + [OFF], [0] * 5)
    q.wr(DIRECT, 3)
    q.wr(0x1000FFE4, 0x41534F4E, 4)
    bank_open(q)
    first = bytes(q.u.mem_read(BANK, BANK_BYTES))
    assert first[4] == 4
    for _ in range(2):
        press(q, 0)
    assert not q.rd(S + 7, 1)
    assert q.rd(hw.mode + 4, 1) == TTL
    assert q.rd(E_FEC if hw.first_row else hw.fec + 4, 1) == 6
    if hw.first_row:
        assert q.rd(E_TTL, 1) == 1
    assert q.rd(S + 47 + 12, 1) == 130 and q.rd(S + 46 + 12, 1) == 42
    assert q.rd(S + 156 + 2, 1) == 56
    assert q.rd(POLICY, 1) == q.rd(DIRECT, 1) == 3 and q.rd(0x1000FFE4) == 0x41534F4E
    assert not any(q.u.mem_read(SAMPLE, 10))
    toggle(q, 0)
    bank_open(q)
    press(q, 0)
    assert q.rd(S + 7, 1) == 4 and q.rd(hw.mode + 2, 1) == OFF
    flash.fail = flash.words + 45
    for _ in range(2):
        press(q, 2)
    assert flash.locked and bytes(q.u.mem_read(BANK, BANK_BYTES)) == first
    flash.fail = -1
    for _ in range(2):
        press(q, 2)
    second = bytes(q.u.mem_read(BANK, BANK_BYTES))
    assert second[4] == 5 and second[10] == 0 and second[84:312] == first[84:312]
    press(q, 3)
    q.wr(BANK, bytes(512))
    bank_open(q)
    assert bytes(q.u.mem_read(BANK, BANK_BYTES)) == second
    if cuts:
        press(q, 3)
        q.wr(PAGES, b"\xff" * 8192)
        q.wr(PAGES, first)
        for i in range(BANK_BYTES):
            for corrupted in (False, True):
                data = bytearray(second)
                if corrupted:
                    data[i] ^= 1
                else:
                    data[i:] = b"\xff" * (len(data) - i)
                q.wr(PAGES + 4096, data)
                q.wr(BANK, bytes(512))
                assert q.call(hw.preset_open, q.screen, 0) == 1
                assert bytes(q.u.mem_read(BANK, BANK_BYTES)) == first, (i, corrupted)
                q.wr(HOME, 1)
                q.poll()
        q.wr(PAGES + 4096, second)
        bank_open(q)
    for _ in range(19):
        press(q, 1)
        press(q, 1)
        assert flash.locked
    assert flash.erase_count >= 1
    words = flash.words
    q.wr(PAGES + 511, 1)
    press(q, 2)
    press(q, 2)
    assert flash.words == words and q.rd(PAGES + 511, 1) == 1
    press(q, 3)
    q.wr(0x1FFF7A22, 1024, 2)
    bank_open(q)
    press(q, 1)
    press(q, 1)
    assert flash.words == words
    print("Four presets, cancel, reload, protocol isolation, density, foreign data and page recycling passed")


def expected_level(value, linear, hss):
    """Work from the final command, independent of the selected FEC."""
    if linear or hw.device == "v100c":
        x = (192 - value) * 10 / 8
    elif hw.device == "v100n":
        raw = (value + 128) % 256 - 75 if hss else value - 59
        x = 100 - raw * 10 / 12
    else:
        x = 100 + {"v100s": 17, "v100o": 9 if hss else 10, "v100f": 2 if hss else 11}[hw.device] - value
    return min(130, max(0, int(x + 0.5)))


def verify_tcm(image):
    q = Board(image)
    setup(q)
    toggle(q, 0)
    toggle(q, 2)
    captured = []
    hook(q, hw.short_send, lambda a, b: captured.append(a))
    modes = [TTL] * 5
    offsets = [(i * 2 - 4) & 255 for i in range(5)]
    for linear, high, outcome in product((0, 2), (0, 1), ("ok", "cancel", "expired", "changed", "protocol", "sync")):
        q.wr(DIRECT, linear)
        configure(q, modes, offsets)
        packet(q)
        if hw.device == "v100s":
            receive(q, [0xB2, 0x50, 37 | (high << 7)])
        else:
            preflash(q, {i: (i if i < hw.native_count else 1) for i in range(5)})
        fire = receive(q, [0xB6, high, 12, 110, *READINGS, 69])
        commands = addressed(fire, 0xE5 if linear else 0xB9)
        assert len(commands) == 5 and not any(q.u.mem_read(SAMPLE, 5))
        for i, value in commands:
            assert q.rd(STAGED + i, 1) == expected_level(value, linear, high) + 1, (i, value, high, linear)
        if outcome == "expired":
            q.call(hw.tick, 251)
        if outcome == "changed":
            q.wr(hw.fec, 0)
        if outcome == "protocol":
            q.wr(DIRECT, linear ^ 2)
        if outcome == "sync":
            q.wr(hw.flash_state, 10 if high else 26)
        trigger = 9 if outcome == "cancel" else 25
        q.call(hw.short_cmd, trigger)
        assert captured[-1] == trigger
        for i, value in commands:
            exp = expected_level(value, linear, high) + 1
            good = outcome == "ok" or (outcome == "changed" and i > 0)
            assert q.rd(SAMPLE + i, 1) == (exp if good else 0), (i, outcome, value, exp)
        q.wr(hw.flash_state, 0)
        if outcome == "ok":
            for i, value in commands:
                q.open(i)
                q.tap(68, 142)
                assert q.rd(hw.mode + i, 1) == MANUAL and not q.rd(SAMPLE + i, 1)
                assert (q.rd(S + 47 + 6 * i, 1) or q.rd(hw.power + i, 1)) == expected_level(value, linear, high)
                q.tap(16, 40)
        elif outcome == "cancel":
            q.open(0)
            q.tap(70, 150)
            assert q.rd(hw.mode, 1) == TTL
            q.tap(15, 47)
    print("24 group exposures: standard, linear, HSS, main edge, cancel, FEC, expiry and protocol change passed")


def verify_protocol_boot(image):
    from families.v100_gr_hooks import HOOKS
    factory = next(address for address, _, _, entry in HOOKS[hw.device] if entry == "gr_factory")
    q = Board(image, start_ui=False)
    q.wr(0x1FFF7A22, 2048, 2)
    q.wr(0x081FD000, b"\xff" * 8192)
    # Exercise the full RC9 preference store. The original routines access
    # pages D/E only. The separate lighting writer is not run by this test.
    def burn(a, value):
        assert 0x081FD000 <= a < 0x081FF000 and q.rd(a) == 0xFFFFFFFF
        q.wr(a, value, 4)
    hook(q, hw.flash_lock + 0xF8, burn)
    for addr in (hw.flash_lock - 12, hw.flash_lock, hw.flash_lock + 0xD0):
        hook(q, addr, lambda a, b: 0)
    q.wr(0x1000FE95, bytes((1, 0)))
    q.wr(DIRECT, 255)
    assert q.call(hw.proto_boot) == 0 and q.rd(DIRECT, 1) == 1
    for expected in (2, 3, 0, 1, 3):
        if q.rd(DIRECT, 1) != expected:
            assert q.call(0x080BCC10, expected) == expected
        q.wr(DIRECT, 0xFF)
        assert q.call(hw.proto_boot) == 0
        assert q.rd(DIRECT, 1) == expected
    q.wr(POLICY, 7)
    q.call(factory, end=factory + 4)
    assert q.rd(DIRECT, 1) == 1 and q.rd(POLICY, 1) == 0
    q.wr(DIRECT, 0xFF)
    assert q.call(hw.proto_boot) == 0 and q.rd(DIRECT, 1) == 1
    print("Empty, explicit TX/RX choices and hardware reset passed the RC9 journal")


def verify_preferences(image):
    writer = Board(image, start_ui=False)
    reader = Board(image, start_ui=False)
    writer.call(hw.reset)
    writer.wr(hw.role, 3)
    writer.wr(hw.mode, bytes([MANUAL] * 5))
    writer.wr(hw.local_mode, b"\1" * 6)
    writer.wr(hw.power_first, bytes([30, 40, 50, 60, 70, 80]))
    writer.wr(hw.flag_first, b"\1" * 5)
    writer.wr(S + 4, 1)
    writer.wr(S, 63, 2)
    for flags in range(8):
        writer.wr(POLICY, flags)
        writer.call(hw.save_record, hw.record)
        raw = bytes(writer.u.mem_read(hw.record, 80))
        reader.wr(0x081FF800 + 24 * 80, raw)
        reader.call(hw.load_record)
        assert reader.rd(POLICY, 1) == flags
        if hw.first_row:
            assert reader.rd(S + 207, 1) == 81
        for bit in range(35):
            damaged = bytearray(raw)
            damaged[41 + bit // 7] ^= 1 << (bit % 7 + 1)
            reader.wr(0x081FF800 + 24 * 80, damaged)
            reader.call(hw.load_record)
            assert reader.rd(POLICY, 1) == 0
    if hw.first_row:
        writer.wr(hw.mode + 4, TTL)
        writer.wr(E_TTL, 1)
        for step in range(-18, 19, 2):
            writer.wr(E_FEC, step & 255)
            writer.call(hw.save_record, hw.record)
            saved = bytes(writer.u.mem_read(hw.record, 80))
            reader.wr(0x081FF800 + 24 * 80, saved)
            reader.call(hw.load_record)
            assert reader.rd(S + 207, 1) == 102 + (step + 18) // 2
        booted = Board(image, record=saved)
        assert booted.rd(hw.mode + 4, 1) == TTL and booted.rd(E_TTL, 1) == 1, (
            booted.rd(hw.mode + 4, 1), booted.rd(E_TTL, 1), booted.rd(S + 207, 1), booted.rd(S, 8),
            booted.rd(hw.role, 1), booted.rd(hw.configured, 1), booted.rd(hw.blocked, 1), booted.rd(S + 12, 4),
        )
        assert booted.rd(E_FEC, 1) == 18 and booted.rd(S + 207, 1) == 0
        damaged = bytearray(saved)
        damaged[41] ^= 2
        booted = Board(image, record=damaged)
        assert not booted.rd(E_TTL, 1) and booted.rd(hw.mode + 4, 1) != TTL
    # The previous picker stored four six-bit chunks, marker D4.
    legacy = bytearray(raw)
    v1 = 0x400 | 0x1B7
    crc = 0x71
    for j in range(16):
        crc = (crc >> 1) ^ (0x8C if (crc ^ (v1 >> j)) & 1 else 0)
    for j in range(4):
        legacy[41 + j] = 1 | ((((v1 | (crc << 16)) >> (6 * j)) & 63) << 1)
    legacy[45] = 0xD5
    reader.wr(0x081FF800 + 24 * 80, legacy)
    reader.call(hw.load_record)
    assert reader.rd(S, 2) == 0x1B7 and reader.rd(S + 5, 1) == 1
    assert reader.rd(POLICY, 1) == 0
    reader.call(hw.reset)
    assert reader.rd(POLICY, 1) == 0
    print("Eight permission combinations and 280 corrupted records passed")
