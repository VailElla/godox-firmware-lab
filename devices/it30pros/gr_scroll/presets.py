"""Run the personal-settings journal, the original word writer and LVGL in RAM.

Only MCU register effects, the camera, timing and radio hardware are simulated.
The 16 KiB settings sector is a byte array, never a real USB target.
"""

import struct
import zlib

import settings
from controls import (
    CCT,
    LENS,
    LIGHT,
    MINUS,
    PLUS,
    PROP,
    VALUE,
    ZOOM,
    Controller,
    command,
    extras,
    snapshot,
)
from lvgl import (
    DIAL,
    ENTRY,
    FOCUS,
    GROUPS,
    MASK,
    POPUP,
    RADIO_GROUPS,
    STATE,
    TX_UI,
    check,
)
from targets import hw
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_PRIMASK,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_SP,
)

SECTOR, LOG, PAGE, END = 0x08008000, 0x0800A000, 0x0800B800, 0x0800C000
WORD, RECORD = 4, 72
KEY, SR, CR = 0x40023C04, 0x40023C0C, 0x40023C10
P1, P2, P3, P4, USE, SAVE, DELETE, CLOSE = range(8)
LOCK = 1 << 31
U32 = struct.Struct("<I")


class Flash:
    """Simulate write-one-to-clear flags, unlock, program and sector erase."""

    def __init__(self, d, contents=None):
        u = d.u
        self.d = d
        self.programs = []
        self.erases = self.key = self.fail_word = 0
        self.erase_failure = False
        if not any(begin <= CR <= end for begin, end, _ in u.mem_regions()):
            u.mem_map(0x40023000, 0x1000)
        u.mem_write(CR, U32.pack(LOCK))
        u.mem_write(0x40023C00, U32.pack(0x600))
        u.mem_write(SECTOR, contents if contents is not None else b"\xff" * (END - SECTOR))
        u.hook_add(UC_HOOK_MEM_READ, self.clear_flags, begin=SR, end=SR + 3)
        u.hook_add(UC_HOOK_MEM_WRITE, self.register, begin=KEY, end=CR + 3)
        u.hook_add(UC_HOOK_MEM_WRITE, self.program, begin=0x08000000, end=0x080FFFFF)
        u.hook_add(UC_HOOK_CODE, self.inject, begin=hw.flash_program, end=hw.flash_program)

    def contents(self):
        return bytes(self.d.u.mem_read(SECTOR, END - SECTOR))

    def clear_flags(self, u, *_):
        u.mem_write(SR, U32.pack(0))

    def register(self, u, access, address, size, value, _):
        if address == KEY:
            if self.key == 0x45670123 and value == 0xCDEF89AB:
                u.mem_write(CR, U32.pack(self.d.rd(CR) & ~LOCK))
            self.key = value
        if address == CR and value & 0x10000 and value & 2 and not value & 4:
            check(value >> 3 & 31 == 2 and not value & LOCK, "Wrong erase sector or locked")
            check(u.reg_read(UC_ARM_REG_PRIMASK) == 1, "Erase outside guarded block")
            self.erases += 1
            if not self.erase_failure:
                u.mem_write(SECTOR, b"\xff" * (END - SECTOR))
        if address == CR:
            check(not value & 4, "Mass erase is never a preset operation")

    def inject(self, u, *_):
        address = u.reg_read(UC_ARM_REG_R1)
        check(u.reg_read(UC_ARM_REG_R0) == 2, "Unexpected programming size")
        if LOG <= address < PAGE and self.fail_word == len(self.programs) + 1:
            u.reg_write(UC_ARM_REG_R0, 1)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def program(self, u, access, address, size, value, _):
        cr = self.d.rd(CR)
        check(
            LOG <= address <= END - 4 and not address % 4 and size == 4, f"Bad write {address:#x}"
        )
        check(not cr & LOCK and cr & 1 and cr & 0x300 == 0x200, "Bad programming control")
        check(u.reg_read(UC_ARM_REG_PRIMASK) == 1, "Unprotected write")
        check(self.erase_failure or self.d.rd(address) == 0xFFFFFFFF, "Overwriting live words")
        self.programs.append((address, value))

    def idle(self):
        check(self.d.rd(CR) & LOCK, "Flash left unlocked")
        check(self.d.u.reg_read(UC_ARM_REG_PRIMASK) == 0, "Interrupts left disabled")

    def rollover(self):
        d = self.d
        d.u.reg_write(UC_ARM_REG_R4, hw.eep)
        d.u.reg_write(UC_ARM_REG_R5, 0)
        d.call(hw.rollover, end=hw.rollover_end)
        check(d.u.reg_read(UC_ARM_REG_SP) == hw.stack, "Rollover stack imbalance")
        self.idle()


class Panel(Controller):
    def __init__(self, image, contents=None):
        record = None
        if contents is not None:
            for n in reversed(range(25)):
                index = PAGE - SECTOR + n * 80
                if contents[index] == 0x5A:
                    record = contents[index : index + 80]
                    break
        super().__init__(image, record)
        self.flash = Flash(self, contents)

    def presets(self, dial=False):
        self.scroll_bottom()
        key = self.hit(238, 132)
        check(key != self.rd(ENTRY), "Footer targets overlap")
        if dial:
            self.call(hw.focus, self.rd(ENTRY))
            self.turn(1)
            check(self.focused() == key, "Cannot reach presets with dial")
            self.click()
        else:
            self.tap(key)
        panel = self.rd(POPUP)
        check(panel and self.rd(STATE + 15, 1) == 3, "Preset page did not open")
        check(self.call(hw.count, panel) == 9, "Wrong number of preset controls")
        self.buttons_p = [self.call(hw.child, panel, i) for i in range(8)]
        for item in self.buttons_p:
            self.center(item)

    def focused(self):
        return self.call(hw.focused, self.rd(FOCUS))

    def action(self, button):
        self.tap(self.buttons_p[button])
        self.flash.idle()

    def summary(self, slot):
        return self.text(self.call(hw.child, self.buttons_p[slot], 0))

    def action_text(self, button):
        return self.text(self.buttons_p[button])


def crc_record(row):
    return row[:64] + U32.pack(zlib.crc32(row[:64])) + row[68:]


def names_mask(names):
    return sum(1 << RADIO_GROUPS.index(n) for n in names)


def verify_faults(image):
    d = Panel(image)
    d.presets()
    f = d.flash
    check(not (d.frames or f.programs or f.erases), "Browsing must be passive")
    d.action(USE)
    d.action(DELETE)
    check(not f.programs and d.rd(POPUP), "Empty action had side effects")
    d.action(SAVE)
    check(d.summary(P1) == "储存" and not f.programs, "Unconfirmed first append")
    d.action(USE)
    check(d.summary(P1) == hw.default_groups and len(f.programs) == RECORD // 4, "First append")
    check([a for a, _ in f.programs] == list(range(LOG, LOG + RECORD, 4)), "Commit order")
    first = bytes(d.u.mem_read(LOG, RECORD))
    check(first == crc_record(first), "Record CRC")
    d.action(SAVE)
    d.action(USE)
    check(len(f.programs) == RECORD // 4, "Repeated unchanged save wore flash")
    d.action(CLOSE)
    d.select("DEF3")
    d.drain()
    d.presets()
    d.action(SAVE)
    d.action(CLOSE)
    check(d.summary(P1) == hw.default_groups and len(f.programs) == RECORD // 4, "Cancelled overwrite")
    original = f.contents()
    # Every possible cut before the final commit, with a clean application
    # boot from the entire surviving sector. Failures must leave the lock set.
    for failed in range(1, RECORD // 4 + 1):
        d.u.mem_write(SECTOR, original)
        f.programs.clear()
        f.fail_word = failed
        d.action(SAVE)
        d.action(USE)
        check(len(f.programs) == failed - 1 and not f.erases, f"Fault location {failed}")
        check(d.summary(P1) == "失败", "Partial write was reported as success")
        after = f.contents()
        index = LOG - SECTOR + RECORD
        check(
            original[:index] == after[:index]
            and original[index + RECORD :] == after[index + RECORD :],
            "Collateral damage from append",
        )
        e = Panel(image, after)
        e.presets()
        check(e.summary(P1) == hw.default_groups, "Torn overwrite replaced live entry")
        e.action(USE)
        check(not e.rd(POPUP) and e.rd(MASK, 2) == hw.initial, "Could not apply prior scene")
    f.fail_word = 0
    d.action(SAVE)
    d.action(USE)
    check(f.programs[-1][0] == LOG + 3 * RECORD - 4 and d.summary(P1) == "DEF3", "Torn row reuse")
    d.action(DELETE)
    d.action(CLOSE)
    check(d.summary(P1) == "DEF3", "Cancelled deletion")
    d.action(DELETE)
    d.action(USE)
    check(d.summary(P1) == "空槽", "Delete")
    e = Panel(image, f.contents())
    e.presets()
    check(e.summary(P1) == "空槽", "Tombstone did not survive restart")
    before = d.live(), d.rd(MASK, 2)
    f.programs.clear()
    # Damage a committed CRC, or create well-checksummed but nonsensical data.
    # Keep the selected scene different from the running scene in every case.
    for offset, value in [
        (8, 3),
        (9, 131),
        (10, 127),
        (11, 101),
        (12, 17),  # below the first supported colour temperature
        (12, 101),  # above the upper 10000 K endpoint
        (13, 255),
        (4, 0x40),
        (6, 9),
        (0, 0),
        (64, first[64] ^ 1),
    ]:
        bad = bytearray(first)
        bad[offset] = value
        d.u.mem_write(SECTOR, original)
        d.u.mem_write(LOG, bytes(bad) if offset == 64 else crc_record(bytes(bad)))
        d.action(USE)
        check(d.rd(POPUP) and (d.live(), d.rd(MASK, 2)) == before, f"Invalid field {offset}")
    d.u.mem_write(SECTOR, original)
    d.u.mem_write(LOG + RECORD, b"Other data")
    d.action(P2)
    d.action(SAVE)
    d.action(USE)
    check(not f.programs and not f.erases, "Unrecognized data was overwritten")
    d.u.mem_write(SECTOR, original)
    d.u.mem_write(LOG, first * ((PAGE - LOG) // RECORD))
    d.action(SAVE)
    d.action(USE)
    check(not f.programs and not f.erases, "Log full should never trigger an erase")
    check(not d.frames and (d.live(), d.rd(MASK, 2)) == before, "Storage changed shooting data")
    d.action(CLOSE)
    f.rollover()
    check(f.erases == 1 and len(f.programs) == 20 + RECORD // 4, "Journal not compacted")
    d.presets()
    d.action(P2)
    d.action(SAVE)
    d.action(USE)
    check(d.summary(P2) == "DEF3", "No room after native rollover")
    return {
        "interrupted_writes": RECORD // 4,
        "corrupt_settings": 10,
        "duplicate_no_write": True,
        "cancelled_delete": True,
        "foreign_log_blocked": True,
        "full_log_recovered": True,
    }


def verify_focus_and_modes(image):
    """All mode entry points, off-detent zoom, no lens, and combined LED."""
    d = Panel(image)
    d.select(GROUPS)
    d.drain()
    for c in GROUPS:
        d.detail(c)
        if d.mode() == "M":
            d.key(VALUE)
        check(d.mode() == "OFF", "Invalid initial mode")
        d.drain()
        d.key(VALUE)
        first = d.drain()
        if c in hw.default_groups:
            check(d.mode() == "TTL" and command(c, 0xB1, 0) in first, f"{c} TTL")
            d.key(VALUE)
            d.drain()
        else:
            check(command(c, 0xB1, 0) not in first, "Forbidden TTL on " + c)
        check(d.mode() == "M", f"{c} cannot enter M")
        d.key(VALUE)
        check(d.mode() == "OFF", "Cannot turn off")
        d.drain()
        d.back()
    d.select("ABC")
    for c in "ABC":
        d.detail(c)
        d.manual()
        d.back()
    d.drain()
    d.detail("A")

    def lens(mm):
        d.u.mem_write(LENS, bytes([mm]))
        d.update()

    def zoom():
        title = d.call(hw.child, d.controls[ZOOM], 0)
        return d.text(title), d.label(ZOOM)

    # A changing lens must not change the visible AUTO tile. The next tap
    # still locks the latest unsnapped millimeter value supplied by the body.
    auto = ("ZOOM", "AUTO")
    check(zoom() == auto, "Automatic zoom must show only AUTO")
    tile = (125, 67, 318, 116)
    auto_pixels = d.save_png().crop(tile).tobytes()
    lens(47)
    check(
        zoom() == auto and d.save_png().crop(tile).tobytes() == auto_pixels, "Lens leaked into AUTO"
    )
    d.key(ZOOM)
    check(zoom() == ("ZOOM  M", "47 mm"), "Lock must not jump to a nearby detent")
    d.expect("A", (0xB2, 47))
    lens(87)
    check(zoom() == ("ZOOM  M", "47 mm"), "Manual group followed the lens")
    check(set(extras(d.drain())) == {command(c, 0xB2, 87) for c in "BC"}, "Mixed manual and auto")
    d.key(PLUS)
    d.expect("A", (0xB2, 50))
    d.key(MINUS)
    d.expect("A", (0xB2, 35))
    d.key(ZOOM)
    check(
        zoom() == auto and d.save_png().crop(tile).tobytes() == auto_pixels,
        "Stale manual value on release",
    )
    d.expect("A", (0xB2, 87))
    lens(47)
    d.key(ZOOM)
    d.expect("A", (0xB2, 47))
    d.key(MINUS)
    d.expect("A", (0xB2, 35))
    d.key(ZOOM)
    d.expect("A", (0xB2, 47))
    for invalid in (0, 255):
        lens(invalid)
        d.key(ZOOM)
        check(zoom() == auto and d.label(VALUE) == "AUTO", "Missing lens must still show AUTO")
        d.expect("A")
    d.key(PLUS)
    d.expect("A", (0xB2, 24))
    d.key(ZOOM)
    d.expect("A")
    # The two formerly separate halves share one target. A drag must not
    # send an intermediate ON/OFF toggle on release.
    check(d.hit(21, 140) == d.hit(85, 140) == d.controls[LIGHT], "Split LED target")
    d.press(22, 144)
    d.expect("A", (0xD3, 1), (0xD6, 0), (0xD1, 10))
    d.drag(30, 143, 115, 143, 4)
    d.expect("A", (0xD3, 1), (0xD6, 0), (0xD1, 100))
    d.press(85, 143)
    d.expect("A", (0xD3, 0))
    d.press(22, 144)
    d.expect("A", (0xD3, 1), (0xD6, 0), (0xD1, 100))
    d.key(VALUE)
    check(d.label(VALUE) == "1/1", "Could not return to flash power")
    d.back()
    return {
        "ttl": hw.default_groups,
        "manual_only": GROUPS[hw.slots:],
        "lock_mm": 47,
        "follow_mm": 87,
        "automatic_display": "AUTO",
        "stable_auto_pixels": True,
        "next_detents": [35, 50],
        "invalid_lens_guard": True,
        "combined_light": True,
    }


def verify_swap(image, output=None):
    d = Panel(image)
    d.u.mem_write(0x2001FF94, bytes([32]))  # enable before saving extended power
    d.drain()
    f = d.flash
    d.select("AD1")
    d.drain()
    d.u.mem_write(LENS, b"\x2f")
    d.detail("A")
    d.key(VALUE)
    d.key(VALUE)
    d.key(PLUS)
    check(d.mode() == "TTL" and d.label(VALUE) == "+0.3", "Seed A TTL")
    d.back()
    d.detail("D")
    d.manual()
    d.drag(155, 30, 66, 30, 5)
    d.key(LIGHT)
    d.drag(75, 30, 118, 30, 3)
    d.key(CCT)
    d.key(PLUS)
    d.key(ZOOM)
    d.back()
    d.detail("1")
    d.manual()
    d.key(PROP)
    d.back()
    d.drain()

    def save(slot, groups):
        d.presets()
        before = d.live()
        d.action(slot)
        writes = len(f.programs)
        d.action(SAVE)
        check(d.summary(slot) == "储存" and len(f.programs) == writes, "New slot wrote too early")
        d.action(USE)
        check(d.summary(slot) == groups, f"P{slot + 1} did not save")
        d.action(CLOSE)
        d.snap()
        check(before == d.live() and not d.frames, "Storage affected shooting parameters")

    save(P1, "AD1")
    d.select("BEF3")
    d.drain()
    d.detail("F")
    d.manual()
    d.key(LIGHT)
    d.back()
    d.drain()
    save(P2, "BEF3")
    d.select("ABC")
    d.drain()
    save(P3, "ABC")
    d.select(GROUPS)
    d.drain()
    save(P4, GROUPS)
    check(len(f.programs) == 4 * RECORD // WORD and not f.erases, "Unexpected write count")
    d.presets()
    d.action(P2)
    check([d.summary(i) for i in range(4)] == ["AD1", "BEF3", "ABC", GROUPS], "Slot order")
    snapshot(d, output, "tx-presets.png")
    d.action(USE)
    d.snap()
    d.drain()
    check(d.rd(MASK, 2) == names_mask("BEF3"), "P2 failed to restore")
    d.u.mem_write(LENS, b"\x50")
    owner = [
        (addr, d.rd(addr, length))
        for addr, length in (
            (hw.channel, 1),
            (hw.id, 1),
            (0x2001FF58, 2),
            *(((hw.mode, 1), (hw.power, 1), (hw.fec, 1)) if hw.first else ()),
        )
    ]
    previous = d.live()
    d.presets()
    d.action(P1)
    d.action(SAVE)
    check(d.summary(P1) == "覆盖", "Missing replace confirmation")
    if output is not None:
        d.save_png(output / "tx-replace.png")
    d.action(SAVE)
    d.action(CLOSE)
    check(d.summary(P1) == "AD1" and len(f.programs) == 72, "Double tap overwrote a slot")
    d.action(DELETE)
    d.action(CLOSE)
    check(d.summary(P1) == "AD1" and d.live() == previous and not d.frames, "Preview leak")
    d.u.mem_write(hw.shot, b"\1")
    d.action(USE)
    check(d.live() == previous and d.rd(POPUP) and not d.frames, "Busy restore")
    d.u.mem_write(hw.shot, b"\0")
    d.action(P1)
    d.action(USE)
    d.snap()
    check(d.rd(MASK, 2) == names_mask("AD1") and d.offset() == 0, "Restore scroll position")
    check(all(d.rd(a, 2 if a == 0x2001FF58 else 1) == v for a, v in owner), "Global data changed")
    sent = d.drain()
    check(all(command(c, 0xBC, 255) in sent for c in "BEF3"), "Missing stop")
    check(command("F", 0xD3, 0) in sent, "F modeling lamp left on")
    check(command("A", 0xB1, 0) in sent and command("1", 0xD6, 1) in sent, "TTL or PROP")
    for key, value in [(0xBC, 130), (0xB2, 47), (0xD1, 35), (0xD8, 42), (0xD3, 1)]:
        check(command("D", key, value) in sent, f"Missing D {key:x}/{value}")
    check(command("D", 0xBC, 100) not in sent, "Low power became display proxy")
    d.detail("A")
    check(d.label(VALUE) == "+0.3", "TTL compensation lost")
    d.back()
    d.detail("D")
    check(
        [d.label(k) for k in (VALUE, LIGHT, CCT, ZOOM)] == ["1/8192", "35%", "4200 K", "47 mm"],
        "Stored fields lost",
    )
    d.back()
    d.drain()
    d.presets(dial=True)
    check(d.focused() == d.buttons_p[P1], "Dial entry")
    d.turn(1)
    d.click()
    check(d.focused() == d.buttons_p[USE], "SET did not select P2")
    d.click()
    check(not d.rd(POPUP) and d.rd(MASK, 2) == names_mask("BEF3"), "Dial recall failed")
    d.drain()
    d.presets()
    d.action(P3)
    d.action(DELETE)
    d.action(USE)
    d.action(CLOSE)
    d.snap()
    # Exercise actual sector rotation with the fourth slot present and one
    # tombstone. The unmodified firmware must still see a standard record.
    before = d.live()
    native = settings._pack(d.u)
    f.rollover()
    check(f.erases == 1 and d.live() == before, "Rollover changed shooting")
    check(bytes(d.u.mem_read(PAGE, 80)) == native, "Native record was not written first")
    check(f.programs[-(20 + 3 * 18)][0] == PAGE, "Preset was written before native settings")
    saved = f.contents()
    e = Panel(image, saved)
    e.drain()
    check(e.rd(STATE + 16 + 5, 1) == 2, "Cold boot activated F")
    e.presets()
    check([e.summary(i) for i in range(4)] == ["AD1", "BEF3", "空槽", GROUPS], "Cold boot slots")
    e.action(USE)
    check(e.rd(MASK, 2) == names_mask("AD1"), "Cold recall mask")
    frames = e.drain()
    check(command("D", 0xBC, 130) in frames and command("D", 0xB2, 47) in frames, "Cold recall")
    e.call(hw.flash_wait)  # actual factory reset, including sector erase and native write
    e.flash.idle()
    check(
        e.flash.erases == 1 and bytes(e.u.mem_read(LOG, PAGE - LOG)) == b"\xff" * (PAGE - LOG),
        "Factory reset retained user slots",
    )
    check(e.rd(PAGE, 1) == 0x5A, "Factory reset lost native settings")
    return {
        "slots": 4,
        "cold_recall": True,
        "manual_zoom": 47,
        "light_pct": 35,
        "kelvin": 4200,
        "remote_denominator": 8192,
        "ttl": "A +0.3",
        "prop": "1",
        "stopped": "BEF3",
        "rotary": True,
        "native_rollover": True,
        "factory_reset": True,
    }


def verify_guards(image):
    d = Panel(image)
    d.select(GROUPS)
    d.drain()
    d.presets()
    d.action(SAVE)
    d.action(USE)
    f = d.flash
    row = bytes(d.u.mem_read(LOG, RECORD))
    check(d.summary(P1) == GROUPS, "Full group name list")
    d.action(CLOSE)
    d.select("ABC")
    d.drain()
    d.presets()
    state = d.live(), d.rd(MASK, 2)
    excess = ["ABCD", "BCDE"] if hw.first else ["ABCDE"]
    manual = GROUPS[hw.slots:]
    for illegal in [*manual, *excess]:
        damaged = bytearray(row)
        for group in illegal:
            damaged[8 + GROUPS.index(group) * 6] = 0  # TTL
        d.u.mem_write(LOG, crc_record(bytes(damaged)))
        d.action(USE)
        check(d.rd(POPUP) and state == (d.live(), d.rd(MASK, 2)), "Illegal recall " + illegal)
        check(not d.frames, "Incorrect TTL went on wire")
    d.u.mem_write(LOG, row)
    d.action(CLOSE)
    d.snap()
    d.u.mem_write(hw.language, b"\1")
    initial = d.heap()[0]
    for index in range(8):
        d.presets()
        check(d.action_text(USE) == "Apply" and d.action_text(DELETE) == "Delete", "English UI")
        d.action(P1)
        d.action(SAVE)
        check(d.action_text(USE) == "OK" and d.action_text(CLOSE) == "Cancel", "Overwrite")
        d.action(CLOSE)
        d.action(CLOSE)
        d.snap()
        check(d.rd(DIAL, 1) == 0 and d.heap()[0] > initial - 650, "Lost focus or leaked widgets")
    check(not d.frames and len(f.programs) == RECORD // 4, "Cancel produced side effects")
    # Check every manually controlled group as a native slot, not just an
    # off-screen extra row. Turning the physical dial must also skip TTL.
    for name in manual:
        d.select(name)
        d.drain()
        j, _ = d.named(name)
        d.call(hw.focus, d.rd(TX_UI + 4 + 4 * j))
        d.snap()
        d.click(hold=True)
        sent = d.drain()
        index = RADIO_GROUPS.index(name)
        check(
            d.rd(STATE + 16 + index, 1) == 1 and command(name, 0xB1, 0) not in sent,
            "Dial emitted non-eligible TTL on " + name,
        )
        d.click(hold=True)
        check(d.rd(STATE + 16 + index, 1) == 2, "Dial did not cycle back to OFF")
        d.drain()
    d.presets()
    d.u.mem_write(hw.shoe_mode, b"\2")
    d.update()
    check(not d.rd(POPUP) and d.rd(DIAL, 1) == 0, "Preset panel leaked into Multi")
    return {
        "rejected_ttl": len(manual) + len(excess),
        "cancel_cycles": 8,
        "languages": ["zh", "en"],
        "encoder_manual_only": manual,
    }


def verify_confirmations(image, output=None):
    """Record both UI and simulated flash traffic before each affirmative click."""
    d = Panel(image)
    d.presets()
    f = d.flash

    def quiet():
        return f.contents(), len(f.programs), f.erases, d.live(), tuple(d.frames)

    def prompt(slot, action, expected):
        before = quiet()
        d.action(action)
        check(d.summary(slot) == expected, f"Wrong action on P{slot + 1}")
        check(d.action_text(USE) == "确认" and d.action_text(CLOSE) == "取消", "Missing prompt")
        check(d.focused() == d.buttons_p[CLOSE], "Touch left the dial focused on OK")
        d.action(action)
        check(d.action_text(USE) == "确认" and quiet() == before, "Repeat touch confirmed")
        return before

    for slot in range(4):
        d.action(slot)
        before = prompt(slot, SAVE, "储存")
        if slot == P2 and output is not None:
            output.mkdir(exist_ok=True, parents=True)
            d.save_png(output / "tx-save.png")
        d.action(CLOSE)
        check(d.summary(slot) == "空槽" and quiet() == before, "Cancelled first save")
        d.action(SAVE)
        d.action((slot + 1) % 4)
        check(d.action_text(USE) == "应用" and quiet() == before, "Stale confirm after switching")
        d.action(slot)
        prompt(slot, SAVE, "储存")
        d.action(USE)
        check(
            d.summary(slot) == hw.default_groups and len(f.programs) == before[1] + RECORD // WORD,
            "Confirmed first save was not exactly one record",
        )
        before = prompt(slot, SAVE, "覆盖")
        d.action(CLOSE)
        check(d.summary(slot) == hw.default_groups and quiet() == before, "Cancelled overwrite")
        before = prompt(slot, DELETE, "删除")
        if slot == P2 and output is not None:
            d.save_png(output / "tx-delete.png")
        d.action(CLOSE)
        check(d.summary(slot) == hw.default_groups and quiet() == before, "Cancelled delete")
        prompt(slot, DELETE, "删除")
        d.action(USE)
        check(
            d.summary(slot) == "空槽" and len(f.programs) == before[1] + RECORD // WORD,
            "Confirmed delete was not exactly one tombstone",
        )
        after = quiet()
        d.action(DELETE)
        check(d.action_text(USE) == "应用" and quiet() == after, "Deleting an empty slot")
    check(not f.erases and not d.frames, "A confirmation touched unrelated hardware")

    d = Panel(image)
    f = d.flash
    d.presets(dial=True)
    for key, label in ((SAVE, "储存"), (SAVE, "覆盖"), (DELETE, "删除")):
        prior = quiet()
        for accept in (False, True):
            d.click()  # P1 -> Apply
            for _ in range(key - USE):
                d.turn(1)
            check(d.focused() == d.buttons_p[key], "Dial missed action")
            d.click()
            check(d.summary(P1) == label and d.focused() == d.buttons_p[CLOSE], "Unsafe default")
            if accept:
                d.turn(1)
                check(d.focused() == d.buttons_p[USE], "Cannot select OK")
            check(quiet() == prior, "Dial modified data before confirmation")
            d.click()
            if not accept:
                check(quiet() == prior, "Double SET committed a change")
        check(d.summary(P1) == ("空槽" if key == DELETE else hw.default_groups), "Wrong dial result")
    check(len(f.programs) == 2 * RECORD // WORD and not f.erases, "Duplicate writes by dial")
    d.click()  # Deliberately leave encoder focus on Apply before touching Save.
    before = quiet()
    d.action(SAVE)
    d.click()
    check(d.summary(P1) == "空槽" and quiet() == before, "Touch then SET confirmed accidentally")
    d.action(CLOSE)
    d.u.mem_write(hw.language, b"\1")
    d.presets()
    for key, label in ((SAVE, "Save"), (SAVE, "Replace"), (DELETE, "Delete")):
        d.action(key)
        check(
            d.summary(P1) == label
            and d.action_text(USE) == "OK"
            and d.action_text(CLOSE) == "Cancel",
            "Missing English prompt",
        )
        d.action(USE)
    return {
        "slots": 4,
        "new_save": True,
        "replace": True,
        "delete": True,
        "repeated_tap_ignored": True,
        "dial_default_cancel": True,
        "mixed_input": True,
        "switch_slot_cancels": True,
        "languages": ["zh", "en"],
    }


def verify_both_temperatures(image):
    """Save LED and flash K, including negative FEC in the same compact row."""
    from menu import FLAGS

    d = Panel(image)
    d.select("ABCDEF123")
    d.drain()
    d.detail("A")
    d.key(LIGHT)
    d.drag(75, 30, 118, 30, 3)
    d.key(CCT)
    d.key(PLUS)
    d.back()
    d.drain()
    d.u.mem_write(FLAGS, b"\4")
    for i, name in enumerate("ABCDEF123"):
        d.detail(name)
        d.key(CCT)
        d.key(PLUS)
        for _ in range(i):
            d.key(PLUS)
        d.back()
        d.drain()
    # Keep a signed compensation even when the current mode is M.
    d.u.mem_write(hw.fec + 1, bytes([0xEE, 18, 0xFF]))
    d.update()
    d.presets()
    d.action(SAVE)
    check(not d.flash.programs, "Unconfirmed dual-temperature save")
    d.action(USE)
    check(d.summary(P1) == "ABCDEF123" and len(d.flash.programs) == 18, "Dual-temperature save")
    contents = d.flash.contents()
    first = bytes(d.u.mem_read(LOG, RECORD))
    check(first[62:64] == b"\xc3\0" and first == crc_record(first), "Temperature row marker")
    for use_flash in (False, True):
        fresh = Panel(image, contents)
        fresh.u.mem_write(FLAGS, bytes([4 if use_flash else 0]))
        fresh.presets()
        fresh.action(USE)
        check(not fresh.rd(POPUP), "Dual-temperature scene not restored")
        frames = fresh.drain()
        check(frames.count(command("A", 0xD8, 42)) == 2, "Lost continuous LED K")
        check(frames.count(command("A", 0xD1, 35)) == 2, "Packed CCT altered brightness")
        check(fresh.u.mem_read(hw.fec + 1, 3) == bytes([0xEE, 18, 0xFF]), "Packed CCT altered FEC")
        for i, name in enumerate("ABCDEF123"):
            check(frames.count(command(name, 0xC3, 56 + i)) == 2 * use_flash, "Recalled flash K")
        fresh.detail("A")
        check(fresh.label(CCT) == ("5600 K" if use_flash else "4200 K"), "Wrong active K")
    bad = Panel(image, contents)
    bad.presets()
    for pos, val in ((62, 0), (63, 1), (8, 0x11), (8, 0xF1), (11, 0xFF), (10, 0x1F)):
        record = bytearray(first)
        record[pos] = val
        bad.u.mem_write(LOG, crc_record(bytes(record)))
        bad.action(USE)
        check(bad.rd(POPUP) and not bad.frames, "Malformed dual-temperature row loaded")
    return {"rows": 9, "record_bytes": 72, "rejected": 6, "separate": True}


def verify_group_limits(image):
    """A saved manual code can never opt another group or the controller in."""
    from menu import FLAGS

    d = Panel(image)
    d.u.mem_write(FLAGS, bytes([64]))
    d.drain()
    d.detail("A")
    d.manual()
    d.drag(89, 30, 259, 30, 6)
    d.key(PLUS)
    check(d.label(VALUE) == "1.1/1", "Expected a boosted A")
    d.back()
    d.drain()
    d.presets()
    d.action(SAVE)
    d.action(USE)
    d.action(CLOSE)
    d.detail("A")
    d.key(MINUS)
    check(d.label(VALUE) == "1/1", "Could not restore A before recall")
    d.back()
    d.drain()
    d.u.mem_write(FLAGS, bytes([16]))
    d.presets()
    state = d.live()
    d.action(USE)
    check(d.rd(POPUP) and d.live() == state, "Recall bypassed the controller limit")
    check(d.rd(FLAGS, 1) == 16 and not d.frames, "Blocked scene changed settings or sent power")
    d.action(CLOSE)
    d.u.mem_write(FLAGS, bytes([64 | 16]))
    d.presets()
    d.action(USE)
    check(not d.rd(POPUP) and d.rd(FLAGS, 1) == 80, "Preset changed power or protocol policy")
    d.drain()
    frames = d.run_tx("test")
    check(command("A", 0xBC, 254) in frames and command("B", 0xBC, 0) in frames,
          f"Overdrive escaped its saved group: {frames}")
    return {"boost": "A", "full": "B", "gated": True}


def verify_presets(image, output=None):
    return {
        "power_policy": verify_group_limits(image),
        "dual_temperature": verify_both_temperatures(image),
        "confirmation": verify_confirmations(image, output),
        "scene_restore": verify_swap(image, output),
        "camera": verify_focus_and_modes(image),
        "errors": verify_faults(image),
        "guards": verify_guards(image),
        "hardware": False,
    }
