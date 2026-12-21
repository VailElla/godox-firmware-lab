"""Exercise Settings with the application's native screen loader, touch, wheel and flash record."""

import itertools
from pathlib import Path

import settings
from targets import hw
from families import ttl_labels as ttl
from controls import CCT, MINUS, PLUS, VALUE, Controller, command
from lvgl import FOCUS, MASK, TX_SCREEN, check

PAGE, CURRENT, CAPTION, CONTAINER = hw.scene, hw.menu_id, hw.title, hw.menu_cont
LANG, OPT, OPT_RAM, TCM, HIDDEN = hw.language, hw.optical_setting, hw.optical, hw.other_setting, 0x2001FF59
FLAGS, DIRTY = 0x2001FF94, hw.dirty
KEY_TILE, OPT_TILE, SHOOT, PIN, LAMP, TX, RX, LOW, OD = range(hw.tiles, hw.tiles + 9)
IDS = (0, SHOOT, PIN, LAMP, TX, RX, LOW, OD, 1, 2, KEY_TILE, OPT_TILE, *range(3, hw.tiles))
CN = (
    ("拍摄模式 · 单拍", "拍摄模式 · 群拍"),
    ("单触点 · 关", "单触点 · 开"),
    ("常亮灯管理 · LED常亮灯", "常亮灯管理 · 闪光灯模式"),
    (f"{ttl.TX_CN} · {ttl.STANDARD_CN}", f"{ttl.TX_CN} · {ttl.LINEAR_CN}"),
    (f"{ttl.RX_CN} · {ttl.AUTO_CN}", f"{ttl.RX_CN} · {ttl.STANDARD_ONLY_CN}"),
    ("低功率扩展 · 关", "低功率扩展 · 开"),
    ("超频 · 关", "超频 · 开"),
)
EN = (
    ("Shoot: One-Shoot", "Shoot: All-Shoot"),
    ("Legacy Hot Shoe: OFF", "Legacy Hot Shoe: ON"),
    ("LED Lamp Mgr: LED", "LED Lamp Mgr: Flash"),
    (f"{ttl.TX_EN}: {ttl.STANDARD_EN}", f"{ttl.TX_EN}: {ttl.LINEAR_EN}"),
    (f"{ttl.RX_EN}: {ttl.AUTO_EN}", f"{ttl.RX_EN}: {ttl.STANDARD_ONLY_EN}"),
    ("Low power: OFF", "Low power: ON"),
    ("Overdrive: OFF", "Overdrive: ON"),
)


class Menu(Controller):
    def byte(self, addr, value=None):
        if value is not None:
            self.u.mem_write(addr, bytes([value]))
        return self.rd(addr, 1)

    def layout(self):
        # Screen changes destroy the previous object asynchronously.
        self.screen = self.call(hw.active, 0)
        super().layout()

    def settle_page(self):
        self.settle()
        self.screen = self.call(hw.active, 0)
        # Finish the native 300/800 ms transition timers like lv_timer_handler.
        for offset, flag, fn in ((0x80, 14, hw.switch_timer), (0x7C, 13, hw.exit_timer)):
            if self.byte(PAGE + flag):
                timer = self.rd(PAGE + offset)
                check(self.rd(timer + 8) == fn + 1 and self.rd(timer + 16) == 1, "Transition timer")
                self.call(fn, timer)
                self.call(hw.timer_delete, timer)
        self.settle()
        self.layout()

    def switch(self, page):
        self.call(hw.switch, page, 0)
        self.settle_page()
        check(self.byte(PAGE + 7) == page, "Page transition failed")
        if page == 3:
            check(self.rd(PAGE + 0x48) == self.screen, "Menu is not active")
        if page == 1:
            check(self.rd(TX_SCREEN) == self.screen, "Did not return to TX")

    def tile(self, idx):
        return self.call(hw.child, self.rd(CONTAINER), idx)

    def caption(self):
        return self.text(self.rd(CAPTION))

    def centered(self, idx):
        self.settle()
        obj = self.tile(idx)
        check(self.rd(CURRENT, 1) == self.rd(PAGE + 5, 1) == idx, f"Tile {idx} logical focus")
        check(self.call(hw.focused, self.rd(FOCUS)) == obj, f"Tile {idx} encoder focus")
        check(self.rect(obj) == (128, 40, 191, 103), f"Tile {idx} position: {self.rect(obj)}")
        check(self.hit(160, 72) == obj, f"Tile {idx} touch hit")
        x, y, end, bottom = self.rect(self.rd(CAPTION))
        check(0 <= x < end < 320 and 103 < y < bottom < 172, "Title clipped: " + self.caption())

    def check_order(self, show_optical, direct=True, low=True, overdrive=True, standalone=True):
        check(self.call(hw.count, self.rd(CONTAINER)) == len(IDS) + 1, "Wrong carousel length")
        order = [i for i in IDS if (i != hw.optical_id or show_optical) and (i != TX or direct)
                 and (i != LOW or low) and (i != OD or overdrive) and (i != LAMP or standalone)]
        for i in IDS:
            o = self.tile(i)
            check(bool(self.byte(o + 0x1C) & 1) == (i not in order), f"Hidden tile {i}")
        xx = [self.rect(self.tile(i))[0] for i in order]
        check(all(b - a == 104 for a, b in itertools.pairwise(xx)), "Gap or overlap in Settings")
        return order

    def goto(self, idx):
        self.call(hw.focus, self.tile(idx))
        self.settle()
        self.centered(idx)

    def menu_press(self, x=160):
        self.press(x, 70)
        self.settle()
        self.settle()

    def preview(self, directory, name):
        if directory:
            directory.mkdir(exist_ok=True, parents=True)
            self.save_png(directory / ("menu-" + name + ".png"))


def verify_storage(stock, image):
    """Verify all valid flag sets, v1 migration, CRC damage and independent OPT/TCM."""
    u, old = settings._cpu(image), settings._cpu(stock)
    valid = corrupt = 0
    for flags in range(128):
        if flags & 3 == 3:
            continue
        settings._seed(u, 0x389, 0)
        u.mem_write(settings.MODE, b"\x01" * 4)
        u.mem_write(FLAGS, bytes([flags]))
        u.mem_write(settings.KEY_AND_OPT, b"\x02\x01")
        u.mem_write(OPT, b"\x02\x01")
        u.mem_write(OPT_RAM, b"\x02")
        record = settings._pack(u)
        check((record[0x2D] >> 1) == (0x20 | (flags >> 4)), "Settings tag")
        settings._boot(u, record)
        check(
            u.mem_read(FLAGS, 1)[0] == flags and settings._mask(u) == 0x389, "Menu or group drift"
        )
        check(
            u.mem_read(OPT, 2) == b"\x00\x01" and not u.mem_read(OPT_RAM, 1)[0], "OPT changed TCM"
        )
        check(u.mem_read(settings.KEY_AND_OPT, 2) == b"\x02\x01", "Lost independent radio settings")
        settings._boot(old, record)
        check(
            old.mem_read(settings.ENABLED, 5) == bytes(v & 1 for v in record[0x29:0x2E]), "Rollback"
        )
        settings._run(u, settings.FACTORY)
        check(not u.mem_read(FLAGS, 1)[0], "Factory reset retained flags")
        valid += 1
        if flags in (0, 29, 32, 64, 96):
            for offset in range(0x29, 0x2E):
                for bit in range(1, 8):
                    bad = bytearray(record)
                    bad[offset] ^= 1 << bit
                    settings._boot(u, bytes(bad))
                    check(
                        not u.mem_read(FLAGS, 1)[0] and settings._mask(u) == hw.initial,
                        "Bad options accepted",
                    )
                    corrupt += 1
    def historic(word, tag):
        settings._seed(u, 0x389, 0)
        data = bytearray(settings._pack(u))
        crc = 0x63
        for byte in word.to_bytes(2, "little"):
            crc ^= byte
            for _ in range(8):
                crc = (crc >> 1) ^ (0x8C if crc & 1 else 0)
        for i in range(4):
            data[41 + i] = ((data[41 + i] & 1) | (((word >> (4 * i)) & 15) << 1)
                            | (((crc >> (2 * i)) & 3) << 5))
        data[45] = (tag << 1) | (data[45] & 1)
        return bytes(data)

    for old_flags in (1, 8, 13, 16, 24):
        settings._boot(u, historic(0x389 | (old_flags << 10), 0x49))
        check(u.mem_read(FLAGS, 1)[0] == old_flags ^ 8, "Old protocol choice changed")
        check(settings._mask(u) == 0x389, "Old selector lost")
    settings._boot(u, historic(0xFFFF, 0x56))
    check(not u.mem_read(FLAGS, 1)[0] and settings._mask(u) == 0x3BF, "V1 mask activated options")
    def saved(power):
        settings._seed(u, 0x389, 0)
        u.mem_write(FLAGS, bytes([power | 9]))
        return settings._pack(u)

    pages = {power: saved(power) for power in (0, 32, 64, 96)}
    restored = 0
    for old, first in pages.items():
        for new, second in pages.items():
            for cut in range(81):
                u.mem_write(0x20000000, settings.RAM)
                u.mem_write(settings.FLASH_PAGE, first + second[:cut] + bytes([255]) * (2048 - 80 - cut))
                settings._run(u, settings.LOAD)
                want = (new if cut == 80 else old) | 9
                check(u.mem_read(FLAGS, 1)[0] == want, f"Torn option record {old}/{new} at {cut}")
                restored += 1
    return {"option_sets": valid, "bad_records": corrupt, "v1": True, "rollback": True,
            "interrupted_and_complete": restored}


def verify_limits(image):
    d = Menu(image)
    d.drain()
    check(d.byte(FLAGS) == 0, "Fresh power or protocol setting")

    def toggle(tile, expected):
        d.switch(3)
        d.goto(tile)
        d.menu_press()
        check(d.byte(FLAGS) == expected, "Switch changed its neighbour")
        check(not d.frames, "A menu event transmitted")
        d.switch(1)
        return d.drain()

    def detail():
        d.detail("A")
        d.manual()
        d.drain()

    def sent(code):
        shots = d.run_tx("test")
        check(command("A", 0xBC, code) in shots and command("B", 0xBC, 0) in shots,
              f"Remote group isolation for {code}: {shots!r}")

    detail()
    d.drag(155, 30, 66, 30, 5)
    d.key(MINUS)
    check(d.label(VALUE) == "1/128", "Fresh native lower bound")
    d.back()
    d.drain()
    sent(70)
    detail()
    d.drag(89, 30, 259, 30, 6)
    d.key(PLUS)
    check(d.label(VALUE) == "1/1", "OD active without consent")
    d.back()
    d.drain()
    toggle(OD, 64)
    sent(0)
    detail()
    d.key(PLUS)
    check(d.label(VALUE) == "1.1/1" and not d.byte(0x2001FF40), "OD leaked into local power")
    d.back()
    d.drain()
    sent(254)
    detail()
    d.key(MINUS)
    check(d.label(VALUE) == "1/1", "Skipped full power")
    d.key(PLUS)
    d.back()
    d.drain()
    check(command("A", 0xBC, 255) in toggle(OD, 0), "Disabling OD brightened group")
    sent(255)
    detail()
    check(d.label(VALUE) == "OFF", "Suspension absent")
    d.key(MINUS)
    d.back()
    d.drain()
    sent(0)
    toggle(LOW, 32)
    detail()
    d.drag(155, 30, 66, 30, 5)
    d.back()
    d.drain()
    sent(130)
    toggle(OD, 96)
    sent(130)
    check(command("A", 0xBC, 255) in toggle(LOW, 64), "Low power fell back to a brighter command")
    sent(255)
    toggle(LOW, 96)
    sent(255)
    detail()
    check(d.label(VALUE) == "OFF", "A switch re-armed a held group")
    d.key(PLUS)
    d.back()
    d.drain()
    sent(129)
    return {"normal": 0, "boost": 254, "floor": 130, "held": 255, "neighbour": 0}


def verify_header(image):
    """Use the native touch driver and TX poller with the original Gr layout."""
    d = Menu(image)
    d.drain()
    d.switch(3)
    d.drain()
    state = 0x2001FD40
    keys = [d.rd(state + n) for n in range(4, 24, 4)]
    group, target, less, value, more = keys
    check(d.rect(d.tile(0)) == (128, 60, 191, 123), "Lamp strip obscures carousel")
    for obj in keys:
        _, top, _, bottom = d.rect(obj)
        check(24 <= top < bottom < 60, "Lamp target obscured by drawer or carousel")
        d.center(obj)
    check(not d.drain(), "Opening Settings transmitted")
    commands = ((0xD3, 1), (0xD1, 51), (0xD8, 43), (0xC3, 57))
    for label, address in zip("ABCDEF123", (10, 11, 12, 13, 14, 15, 1, 2, 3)):
        check(d.text(group) == label, "Wrong group order")
        for prop, n in commands:
            d.tap(more)
            check(not d.drain(), "Preview sent a packet")
            d.tap(value)
            frames = d.drain()
            check(frames == [bytes((0xA9, address, prop, n))], f"{label} {prop}: {frames}")
            d.tap(target)
        d.tap(group)
    check(d.text(group) == "A" and d.text(value) == "ON", "Lost group level")
    d.tap(less)
    d.tap(value)
    d.tap(group)
    check(not d.drain(), "A selection change retransmitted an old command")
    d.byte(hw.shot, 1)
    d.tap(value)
    d.byte(hw.shot, 0)
    check(not d.drain(), "Queued during a shot")
    d.tap(value)
    d.byte(hw.id, 32)
    check(not any(f[2] in (0xD3, 0xD1, 0xD8, 0xC3) for f in d.drain() if len(f) == 4),
          "RF id changed before delivery")
    d.tap(value)
    d.switch(1)
    check(not any(f[2] == 0xD3 for f in d.drain() if len(f) == 4), "Late lamp packet")
    return {"addresses": 9, "properties": 4}


def verify_modelling(image, plain):
    # A real persisted LED flash preference must not redirect modelling
    # controls or remove the user's TTL/shot preferences after a rebuild.
    saved = Menu(image)
    saved.byte(FLAGS, 4 | 8 | 16 | 32)
    record = settings._pack(saved.u)
    for lang in (0, 1):
        d = Menu(plain, record)
        check(d.byte(FLAGS) == 8 | 16 | 32, "Unrelated flags changed")
        d.byte(LANG, lang)
        d.byte(HIDDEN, 1)
        d.switch(3)
        order = d.check_order(False, standalone=False)
        d.centered(0)
        for direction, sequence in ((1, order[1:]), (-1, order[-2::-1])):
            for idx in sequence:
                d.turn(direction)
                d.centered(idx)
                check(idx != LAMP, "Hidden control received focus")
        d.switch(1)
        d.drain()
        d.detail("A")
        d.byte(FLAGS, 4)  # even a stale in-memory bit must not select the other field
        d.key(CCT)
        d.key(PLUS)
        check(d.label(VALUE) == "4200 K", "Wrong default modelling CCT")
        check(d.drain() == [command("A", 0xD8, 42)] * 2, "Expected only modelling colour")
    return {"languages": 2, "standalone": False, "property": "D8"}


def verify_menu(image, screens: Path | None = None, direct=True):
    minimum = 65536
    traversed = 0
    for lang, titles in enumerate((CN, EN)):
        d = Menu(image)
        d.drain()
        d.byte(LANG, lang)
        d.byte(HIDDEN, 1)
        d.switch(3)
        order = d.check_order(False, direct)
        d.centered(0)
        d.preview(screens, "distance" if not lang else "distance-en")
        for direction, sequence in ((1, order[1:]), (-1, order[-2::-1])):
            for i in sequence:
                d.turn(direction)
                d.centered(i)
                if i >= SHOOT:
                    check(d.caption() == titles[i - SHOOT][0], "Wrong focus caption")
                traversed += 1
        d.menu_press(264)
        d.centered(SHOOT)
        check(not d.byte(FLAGS), "Side press triggered option")
        d.drag(214, 70, 108, 70, steps=10, rest=9)
        d.centered(PIN)
        d.drag(108, 70, 214, 70, steps=10, rest=9)
        d.centered(SHOOT)
        check(not d.byte(FLAGS), "Swipe triggered option")
        for i, name in enumerate(("shoot", "contact", "lamp", "tx", "rx", "low", "overdrive"), SHOOT):
            if i not in order:
                continue
            d.goto(i)
            d.byte(DIRTY, 0)
            key = name + ("-en" if lang else "")
            d.preview(screens, key)
            d.menu_press()
            d.centered(i)
            check(d.caption() == titles[i - SHOOT][1], "Tap did not toggle: " + key)
            check(d.byte(FLAGS) == 1 << (i - SHOOT) and d.byte(DIRTY), "Bit alias: " + key)
            d.preview(screens, key + "-alt")
            d.click()
            check(d.caption() == titles[i - SHOOT][0] and not d.byte(FLAGS), "SET toggle: " + key)
        d.goto(SHOOT)
        d.click()
        d.turn(1)
        d.centered(PIN)
        d.click()
        check(d.byte(FLAGS) == 2, "Legacy failed to leave All-Shoot")
        d.turn(-1)
        d.centered(SHOOT)
        d.menu_press()
        check(d.byte(FLAGS) == 2 and d.caption() not in titles[0], "All-Shoot enabled with Legacy")
        d.goto(PIN)
        d.click()
        for addr, value in ((hw.shoe_mode, 2), (hw.mode + 1, 0), (hw.shot, 0x1A)):
            before = d.byte(addr)
            d.byte(addr, value)
            d.menu_press()
            check(not d.byte(FLAGS), "Incompatible Legacy selection")
            d.byte(addr, before)
        d.goto(OPT_TILE)
        d.byte(TCM, 1)
        for j in range(4):
            d.byte(OPT, 2)
            d.byte(OPT_RAM, 2)
            d.click()
            d.centered(OPT_TILE)
            d.check_order(j % 2 == 0, direct)
            check(d.byte(TCM) == 1, "Hidden optical toggle changed TCM")
            if j % 2:
                check(not d.byte(OPT) and not d.byte(OPT_RAM), "Photocell still enabled")
        check(not d.frames, "Radio frame issued by menu")
        for idx, page in ((0, 4), (hw.optical_id + 1, 4), (7, 4), (hw.tiles - 1, 7)):
            d.goto(idx)
            d.click()
            d.settle_page()
            check(d.byte(PAGE + 7) == page, "Wrong native subpage")
            d.switch(3)
            d.centered(idx)
        d.goto(LAMP)
        d.click()
        d.goto(SHOOT)
        d.click()
        if direct:
            d.goto(TX)
            d.click()
        d.goto(RX)
        d.click()
        preserve = d.byte(FLAGS)
        check(preserve == (29 if direct else 21), "Independent menu switches")
        for _ in range(4):
            d.switch(1)
            minimum = min(minimum, d.heap()[0])
            d.switch(3)
            d.centered(RX)
            check(d.byte(FLAGS) == preserve, "Return to Settings lost options")
        d.switch(1)
        record = settings._pack(d.u)
        boot = Menu(image, record)
        check(boot.byte(FLAGS) == preserve and boot.rd(MASK, 2) == d.rd(MASK, 2), "Settings reboot")
        check(boot.byte(HIDDEN) and boot.byte(TCM) == 1, "Boot altered optical or TCM")
        boot.switch(3)
        boot.goto(LAMP)
        check(boot.caption() == titles[2][1], "Language or LED mode lost")
        boot.switch(1)
        boot.drain()
        boot.detail("A")
        boot.key(CCT)
        boot.key(PLUS)
        check(boot.label(VALUE) == "5600 K", "Flash CCT default")
        check(boot.drain() == [command("A", 0xC3, 56)] * 2, "Flash mode output")
        boot.preview(screens, "flash-k" + ("-en" if lang else ""))
        boot.back()
        boot.switch(3)
        boot.goto(LAMP)
        boot.click()
        boot.switch(1)
        boot.drain()
        boot.detail("A")
        check(boot.label(CCT) == "-- K", "Flash temperature leaked into constant lamp")
        boot.key(CCT)
        boot.key(PLUS)
        check(boot.label(VALUE) == "4200 K", "LED temp default")
        check(boot.drain() == [command("A", 0xD8, 42)] * 2, "LED mode output")
    return {
        "direct": direct,
        "steps": traversed,
        "pitch": 104,
        "languages": 2,
        "switches": 7 if direct else 6,
        "min_free": minimum,
        "camera_required": False,
    }
