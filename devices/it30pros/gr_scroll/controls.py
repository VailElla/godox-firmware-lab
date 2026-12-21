"""Touch, encoder, settings and TX integration checks for the single-group page.

Execute the built image and capture the command bytes before the physical
radio FIFO. These tests never open a USB device or fire a real flash.
"""

from __future__ import annotations

from pathlib import Path

import settings
from lvgl import (
    DIAL,
    ENTRY,
    FOCUS,
    GROUPS,
    MASK,
    PALETTE,
    POPUP,
    RADIO_GROUPS,
    STATE,
    TX_UI,
    Display,
    check,
)
from targets import hw
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_PRIMASK,
    UC_ARM_REG_SP,
)

BACK, ZOOM, LIGHT, PROP, CCT, MINUS, VALUE, PLUS = range(8)
ZOOMS = (0, 24, 28, 35, 50, 70, 80, 105, 135, 200)
DETAIL = 0x2001FE00
LENS = hw.zoom
RADIO_FIFO = hw.buf
MODELING = (0xD1, 0xD3, 0xD6, 0xD8)
EXTRAS = (*MODELING, 0xB2)


def address(name):
    return (RADIO_GROUPS.index(name) + 10) & 15


def command(name, key, value):
    return bytes((0xA9, address(name), key, value))


def extras(frames):
    return [f for f in frames if len(f) == 4 and f[2] in EXTRAS]


def snapshot(d, output, name):
    from PIL import Image

    image = d.save_png()
    if output is not None:
        output.mkdir(parents=True, exist_ok=True)
        image.save(output / name)
    with Image.open(Path(__file__).with_name(name)) as expected:
        # The C status bar has its own Sender Flash icon.
        region = (0, 24 if not hw.first and name == "tx-8192.png" else 0, 320, 172)
        reference = expected.convert("RGB")
        if region[1]:
            # C uses the last physical row's larger OFF glyphs for E.
            with Image.open(Path(__file__).with_name("tx-footer.png")) as last:
                reference.paste(last.convert("RGB").crop((96, 31, 240, 92)), (96, 102))
        check(
            expected.size == image.size and reference.crop(region).tobytes() == image.crop(region).tobytes(),
            "LCD example changed: " + name,
        )


class Controller(Display):
    def __init__(self, image, record=None):
        super().__init__(image, record)
        self.frames = []
        self.controls = []
        self.u.mem_write(hw.cache, b"\x14")
        self.u.mem_write(hw.last_role, b"\3")
        self.u.mem_write(0x20000078, b"\4")
        self.u.mem_write(LENS - 1, bytes([hw.camera, 50]))  # Camera with a 50 mm lens.
        self.u.hook_add(UC_HOOK_CODE, self.capture, begin=hw.fifo, end=hw.fifo)
        self.u.hook_add(UC_HOOK_CODE, self.test_fifo, begin=hw.trigger_fifo, end=hw.trigger_fifo)

    def capture(self, u, *_):
        self.frames.append(bytes(u.mem_read(RADIO_FIFO, 4)))

    def test_fifo(self, u, *_):
        self.frames.append(bytes(u.mem_read(RADIO_FIFO, 2)))
        u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    def run_tx(self, source="poll"):
        check(not self.frames, "UI callback touched the radio")
        if source == "test":
            self.call(hw.test, end=hw.test_end)
            check(self.frames and self.frames[-1] == b"\xd5\x09", "Missing TEST trigger")
        else:
            self.call(hw.full_sync if source == "shoe" else hw.poll)
            check(self.u.reg_read(UC_ARM_REG_SP) == hw.stack, "TX stack imbalance")
        check(self.u.reg_read(UC_ARM_REG_PRIMASK) == 0, "Left interrupts masked")
        result = self.frames[:]
        self.frames.clear()
        return result

    def drain(self):
        frames = []
        for _ in range(18):
            row = self.run_tx()
            if not row:
                return frames
            frames.extend(row)
        raise AssertionError("Idle radio did not settle")

    def named(self, name):
        mask = self.rd(MASK, 2)
        index = RADIO_GROUPS.index(name)
        check(mask & (1 << index), "Missing group " + name)
        return self.show((mask & ((1 << index) - 1)).bit_count() + hw.first)

    def detail(self, name, x=160, *, second=False):
        j, y = self.named(name)
        if second:
            rank = self.rd(STATE, 1) + j
            self.scroll(self.offset() - 71)
            j, y = rank - self.rd(STATE, 1), y + 71
        self.origin = self.offset(), self.rd(TX_UI + 4 + 4 * j)
        self.press(x, y)
        panel = self.rd(POPUP)
        check(panel and self.call(hw.count, panel) == 9, "No detail page for " + name)
        self.controls = [self.call(hw.child, panel, i) for i in range(8)]
        check(self.label(BACK).strip() == name, "Details opened for a different group")
        check(self.rd(DIAL, 1) == 0xFF, "Native encoder not suspended")
        self.min_free = min(self.min_free, self.heap()[0])

    def label(self, key):
        return self.text(self.controls[key])

    def mode(self):
        return self.text(self.call(hw.child, self.controls[VALUE], 2))

    def key(self, key):
        self.tap(self.controls[key])

    def back(self):
        self.key(BACK)
        self.snap()
        check(not self.rd(POPUP) and self.rd(DIAL, 1) == 0, "Modal remained active")
        check(
            (self.offset(), self.call(hw.focused, self.rd(FOCUS))) == self.origin,
            "Lost scroll position or focus after closing detail",
        )

    def manual(self):
        if self.mode() == "OFF":
            self.key(VALUE)
        if self.mode() == "TTL":
            self.key(VALUE)
        check(self.mode() == "M", "Cannot enable manual mode")

    def expect(self, name, *pairs):
        got = extras(self.drain())
        want = [command(name, key, arg) for key, arg in pairs] * 2
        check(got == want, f"{name} expected {want!r}, got {got!r}")


def verify_grid(image):
    d = Controller(image)
    buttons = d.open()
    for key in buttons[hw.slots:9]:
        d.tap(key)
    # The X3 group colours quantised to the actual 565 panel.
    colours = (
        (255, 0, 0),
        (0, 255, 0),
        (0, 0, 255),
        (0, 255, 255),
        (255, 0, 255),
        (255, 255, 0),
        (0, 194, 115),
        (131, 0, 255),
        (255, 0, 115),
    )
    for mono in (False, True):
        if mono:
            d.tap(buttons[PALETTE])
        frame = d.save_png()
        for i, b in enumerate(buttons[:9]):
            x, y, r, bottom = d.rect(b)
            check((r - x + 1, bottom - y + 1) == (76, 52), "Group hit area shrank")
            check(
                frame.getpixel((x + 38, y + 44)) == ((255,) * 3 if mono else colours[i]),
                "Group colour " + GROUPS[i],
            )
    d.close(buttons, save=False)
    buttons = d.open()
    check(
        d.save_png().getpixel((40, 47)) == colours[0] and d.rd(MASK, 2) == hw.initial,
        "X retained draft palette or groups",
    )
    d.tap(buttons[PALETTE])
    d.close(buttons, save=True)
    d.snap()
    d.named("A")
    check(d.save_png().getpixel((24, 83)) == (255,) * 3, "List did not adopt white stripes")
    buttons = d.open()
    check(d.save_png().getpixel((40, 47)) == (255,) * 3, "Group colour option lost")
    d.tap(buttons[PALETTE])
    d.close(buttons, save=True)
    return dict(choices=GROUPS, hit_area=[76, 52], palette_cancel=True, palette_apply=True)


def verify_layout(image, output):
    d = Controller(image)
    d.u.mem_write(0x2001FF94, bytes([32]))  # explicitly allow the extended endpoints
    d.select("ABC")
    d.select("ABCDEF")
    d.drain()
    initial = d.heap()[0]
    d.detail("D", x=22, second=True)
    check(
        [d.mode(), d.label(VALUE), d.label(ZOOM), d.label(LIGHT), d.label(CCT)]
        == ["OFF", "OFF", "AUTO", "--%", "-- K"],
        "Unknown fields or initial mode",
    )
    for b in d.controls:
        x0, y0, x1, y1 = d.rect(b)
        for x in (x0 + 5, (x0 + x1) // 2, x1 - 5):
            for y in (y0 + 5, (y0 + y1) // 2, y1 - 5):
                check(d.hit(x, y) == b, f"Detail key inaccessible at {x},{y}")
    check(not d.drain(), "Opening the page sent parameters")
    d.manual()
    d.drag(155, 30, 66, 30, 5)
    check(command("D", 0xBC, 130) in d.drain(), "Wrong 1/8192 radio code")
    d.key(LIGHT)
    d.drag(75, 30, 118, 30, 3)
    d.key(CCT)
    d.key(PLUS)
    d.key(ZOOM)
    d.drag(150, 30, 200, 30, 3)
    check(
        [d.label(k) for k in (LIGHT, CCT, ZOOM, VALUE)] == ["35%", "4200 K", "105 mm", "105 mm"],
        "Shared slider",
    )
    d.u.mem_write(hw.shot, b"\1")
    check(not d.run_tx(), "Busy transceiver used")
    d.u.mem_write(hw.shot, b"\0")
    d.expect("D", (0xD3, 1), (0xD6, 0), (0xD1, 35), (0xD8, 42), (0xB2, 105))
    d.key(VALUE)
    check(d.label(VALUE) == "1/8192", "Secondary field edited flash power")
    snapshot(d, output, "tx-detail.png")
    d.back()
    slot, _ = d.named("D")
    check(d.hit(24, 42) == d.rd(TX_UI + 0x14 + 4 * slot), "Lamp icon overlaps power minus")
    snapshot(d, output, "tx-8192.png")
    for source in ("shoe", "test"):
        frames = d.run_tx(source)
        check(command("D", 0xBC, 130) in frames, "Remote power lost in " + source)
        if source == "shoe":
            check(frames[-1] == command("D", 0xB2, 105), "Broadcast zoom clobbered manual zoom")
    auto = extras(d.drain())
    check(set(auto) == {command(c, 0xB2, 50) for c in "ABC"}, "Other groups did not follow lens")
    d.u.mem_write(LENS, b"\x50")
    auto = extras(d.drain())
    check(
        set(auto) == {command(c, 0xB2, 80) for c in "ABC"},
        "Unexpected manual or off group in auto zoom",
    )
    d.detail("E")
    check([d.label(k) for k in (LIGHT, CCT, ZOOM)] == ["--%", "-- K", "AUTO"], "D leaked into E")
    d.back()
    free = []
    for x in [160, 22] * 4:
        d.detail("D", x)
        check(
            [d.label(k) for k in (VALUE, LIGHT, CCT, ZOOM)]
            == ["1/8192", "35%", "4200 K", "105 mm"],
            "Detail state lost",
        )
        d.back()
        free.append(d.heap()[0])
    check(
        max(free[1:]) - min(free[1:]) <= 80 and free[-1] >= initial - 1000,
        f"Detail heap leak {initial} {free}",
    )
    d.detail("D")
    d.key(ZOOM)
    check(d.label(ZOOM) == "AUTO" and d.label(VALUE) == "1/8192", "Stale manual readout")
    snapshot(d, output, "tx-auto.png")
    d.expect("D", (0xB2, 80))
    d.back()
    d.select("ABCEF")
    stopped = d.drain()
    check(
        command("D", 0xBC, 255) in stopped and extras(stopped) == [command("D", 0xD3, 0)] * 2,
        "Removal must turn off previously lit lamp",
    )
    d.select("ABCDEF")
    d.drain()
    d.detail("D")
    check(
        [d.mode(), d.label(LIGHT), d.label(CCT), d.label(ZOOM)] == ["OFF", "--%", "-- K", "AUTO"],
        "Stale parameters after re-add",
    )
    d.back()
    return dict(
        hit_points=72,
        press_cycles=len(free),
        min_detail_free=d.min_free,
        final_free=free[-1],
        lens_auto=True,
        delete_lit=True,
    )


def verify_fields(image):
    """Exercise all lens, FREE and CCT values through the actual touch driver."""
    d = Controller(image)
    d.select("A13")
    d.drain()
    d.detail("1")
    d.manual()
    d.drain()
    d.key(LIGHT)
    d.expect("1", (0xD3, 1), (0xD6, 0), (0xD1, 10))
    check(d.label(LIGHT) == d.label(VALUE) == "10%", "Light ON did not select FREE")
    for pct in range(11, 101):
        d.key(PLUS)
        check(d.label(VALUE) == d.label(LIGHT) == f"{pct}%", f"FREE {pct}")
        d.expect("1", (0xD3, 1), (0xD6, 0), (0xD1, pct))
    d.key(PLUS)
    check(d.label(LIGHT) == "100%", "FREE upper limit")
    d.drain()
    d.key(PROP)
    d.expect("1", (0xD3, 1), (0xD6, 1))
    d.key(PROP)
    d.expect("1", (0xD3, 1), (0xD6, 0), (0xD1, 100))
    d.key(LIGHT)
    d.expect("1", (0xD3, 0))
    d.key(LIGHT)
    d.expect("1", (0xD3, 1), (0xD6, 0), (0xD1, 100))
    d.drag(102, 140, 7, 140, 4)
    d.expect("1", (0xD3, 1), (0xD6, 0), (0xD1, 10))
    d.key(CCT)
    d.expect("1")
    d.drag(145, 28, 61, 28, 4)
    for k in range(18, 101):
        if k != 18:
            d.key(PLUS)
        check(d.label(CCT) == d.label(VALUE) == f"{k * 100} K", f"CCT step {k}")
        d.expect("1", (0xD8, k))
    d.key(PLUS)
    check(d.label(VALUE) == "10000 K", "CCT upper limit")
    d.drain()
    d.key(ZOOM)
    d.expect("1", (0xB2, 50))
    d.drag(145, 28, 61, 28, 4)
    for n in ZOOMS[1:]:
        if n != 24:
            d.key(PLUS)
        check(d.label(ZOOM) == d.label(VALUE) == f"{n} mm", f"ZOOM {n}")
        d.expect("1", (0xB2, n))
    d.key(PLUS)
    check(d.label(ZOOM) == "200 mm", "Zoom upper limit")
    d.drain()
    d.key(ZOOM)
    check(d.label(ZOOM) == "AUTO", "AUTO still showing millimeters")
    d.expect("1", (0xB2, 50))
    check(d.run_tx("shoe")[-1] == b"\xa9\x50\xb2\x32", "Broadcast not restored after AUTO")
    d.back()
    return dict(
        free_steps=91, cct_steps=83, zoom_mm=["AUTO", *ZOOMS[1:]], prop=True, zoom_restore=True
    )


def verify_power(image):
    d = Controller(image)
    d.u.mem_write(0x2001FF94, bytes([32]))  # explicitly allow the extended endpoints
    d.select("ABCDEF")
    d.drain()
    j, y = d.named("D")
    d.detail("D")
    d.manual()
    d.drain()
    local = bytes(d.u.mem_read(hw.power, 3 + hw.first))
    d.drag(180, 28, 61, 28, 4)
    check(d.label(VALUE) == "1/8192", "Power slider endpoint")
    d.drain()
    for p in range(129, 99, -1):
        d.key(PLUS)
        label = f"1/{1 << ((p + 9) // 10)}" + (f"+0.{10 - p % 10}" if p % 10 else "")
        check(d.label(VALUE) == label, f"Power {p} expected {label} got {d.label(VALUE)}")
        check(command("D", 0xBC, p) in d.drain(), f"Detail power did not send {p}")
    d.back()
    for p in range(101, 131):
        d.press(69, y)
        check(command("D", 0xBC, p) in d.drain(), f"List power did not send {p}")
        check(
            d.rd(STATE + 0x65 + j, 1) <= 100 and d.rd(STATE + 0x23, 1) <= 100,
            "Remote value escaped to local tables",
        )
        check(bytes(d.u.mem_read(hw.power, 3 + hw.first)) == local, "Off-page group changed local output")
        den = d.rd(TX_UI + 0x54 + j * 28)
        check(d.text(den) == str(1 << ((p + 9) // 10)), f"Displayed list power {p}")
    d.press(69, y)
    check(d.rd(DETAIL + 3 * 6 + 5, 1) == 130, "Exceeded remote limit")
    d.drag(160, y, 195, y, 4)
    check(
        d.rd(DETAIL + 3 * 6 + 5, 1) == 127 and not d.rd(POPUP),
        "Relative drag jumped to the 1/1024 range",
    )
    d.drag(160, y, 118, y, 4)
    check(
        d.rd(DETAIL + 3 * 6 + 5, 1) == 130 and not d.rd(POPUP), "Reverse drag did not reach minimum"
    )
    d.drain()
    d.u.mem_write(hw.thirds, b"\1")
    for p in (127, 123, 120, 117, 113, 110, 107, 103, 100):
        d.press(294, y)
        check(command("D", 0xBC, p) in d.drain(), f"Third-stop step {p}")
    d.u.mem_write(hw.thirds, b"\0")
    d.u.mem_write(hw.decimal, b"\1")
    d.detail("D")
    d.drag(160, 30, 64, 30, 4)
    check(d.label(VALUE) == "-3.0", "Decimal power at 1/8192")
    d.key(PLUS)
    check(d.label(VALUE) == "-2.9", "Decimal power at 1/8192 +0.1")
    d.back()
    check(d.text(den) == "-2.9", "List decimal value lost")
    d.u.mem_write(hw.decimal, b"\0")
    d.detail("D")
    d.key(VALUE)
    check(d.mode() == "OFF" and command("D", 0xBC, 255) in d.drain(), "OFF sent projected power")
    d.key(VALUE)
    d.drain()
    if "D" in hw.default_groups:
        check(d.mode() == "TTL" and d.label(VALUE) == "0.0", "TTL compensation initial")
        d.key(PLUS)
        check(d.label(VALUE) == "+0.3", f"TTL step {d.label(VALUE)}")
        check(command("D", 0xBC, 129) not in d.drain(), "Manual code on TTL")
        d.key(VALUE)
    else:
        check(d.mode() == "M", "D cannot borrow a TTL slot on this mount")
    check(d.label(VALUE) == "1/8192+0.1", "Mode cycle lost M")
    d.back()
    d.select("A")
    d.detail("A")
    d.manual()
    d.drag(160, 28, 64, 28, 4)
    d.drain()
    d.back()
    for source in ("shoe", "test"):
        check(command("A", 0xBC, 130) in d.run_tx(source), "1/8192 lost in native slot")
    record = settings._pack(d.u)
    check(record[0x20] == 2 and record[0x2A] & 1 == 0, "Projected low power saved as live M")
    reboot = Display(image, record)
    check(reboot.rd(STATE + 16, 1) == 2 and reboot.rd(MASK, 2) == 1, "Low-power A armed on reboot")
    return dict(
        extended_codes=30,
        fine_steps=60,
        thirds=9,
        maximum_denominator=8192,
        off=True,
        ttl="D" in hw.default_groups,
        decimal=True,
        reboot_off=True,
    )


def verify_navigation(image):
    d = Controller(image)
    d.u.mem_write(0x2001FF94, bytes([32]))  # select extended power
    d.select(GROUPS)
    d.drain()
    for rank, name in enumerate(GROUPS):
        d.detail(name, x=22 if rank % 2 else 160)
        d.manual()
        d.drag(160, 30, 61, 30, 3)
        d.key(ZOOM)
        d.key(PLUS)
        sent = d.drain()
        check(
            command(name, 0xBC, 130) in sent and command(name, 0xB2, 70) in sent,
            "Wrong group " + name,
        )
        d.back()
    for source in ("test", "shoe"):
        frames = d.run_tx(source)
        remote = {f for f in frames if len(f) == 4 and f[2] == 0xBC}
        check(
            remote == {command(c, 0xBC, 130) for c in GROUPS},
            f"Wrong selected radio addresses {remote}",
        )
    d.drain()
    d.detail("D")

    def focused():
        return d.call(hw.focused, d.rd(FOCUS))

    # The screen wake-up detent is consumed by native firmware.
    for _ in range(4):
        if focused() == d.controls[ZOOM]:
            break
        d.turn(1)
    check(focused() == d.controls[ZOOM], "Encoder cannot reach ZOOM")
    d.click()
    d.turn(1)
    d.click()
    check(d.label(ZOOM) == "80 mm" and d.label(VALUE) == "80 mm", "Encoder lost saved mm")
    d.expect("D", (0xB2, 80))
    d.click(hold=True)
    check(d.label(ZOOM) == "AUTO", "Long SET did not restore AUTO")
    d.expect("D", (0xB2, 50))
    d.u.mem_write(hw.shoe_mode, b"\2")
    d.update()
    check(
        not d.rd(POPUP) and d.rd(DIAL, 1) == 0 and d.call(hw.has_flag, d.rd(ENTRY), 1),
        "Stale detail in Multi",
    )
    d.u.mem_write(hw.shoe_mode, b"\1")
    d.update()
    buttons = d.open()
    d.close(buttons, save=False)
    d.scroll(0)
    d.press(160, 64)
    check(bool(d.rd(POPUP)) == (hw.first == 0), "Wrong first-row tap routing")
    return dict(groups=GROUPS, encoder=True, multi=True, local_unchanged=True)


def verify_power_tap(image):
    """The large value switches mode only while it actually shows flash output."""
    d = Controller(image)
    d.u.mem_write(0x2001FF94, bytes([32]))  # select extended power
    d.select("A")
    last = hw.default_groups[-1]
    d.select("A" + last + "1")
    d.drain()
    d.detail(last)
    check(d.mode() == d.label(VALUE) == "OFF", "New remote must be disarmed")
    d.key(VALUE)
    check(d.mode() == "TTL" and d.label(VALUE) == "0.0", "OFF tap did not enable TTL")
    d.key(VALUE)
    d.drag(150, 26, 65, 26, 5)
    check(d.mode() == "M" and d.label(VALUE) == "1/8192", "Drag toggled flash mode")
    check(command(last, 0xBC, 130) in d.drain(), "Wrong low power sent")
    d.key(VALUE)
    check(d.mode() == "OFF" and command(last, 0xBC, 255) in d.drain(), "Power tap did not turn off")
    d.key(VALUE)
    d.key(VALUE)
    check(d.mode() == "M" and d.label(VALUE) == "1/8192", "Mode cycle lost low power")
    d.drain()
    for field in (LIGHT, CCT, ZOOM):
        d.key(field)
        d.drain()
        d.key(VALUE)
        check(
            d.mode() == "M" and d.label(VALUE) == "1/8192" and not d.drain(),
            "Leaving a parameter must not toggle flash mode",
        )
    d.press(160, 26, long=True, repeat=True)
    d.drag(150, 15, 150, 52, 4)
    check(d.mode() == "M" and not d.drain(), "Hold or vertical drag toggled output")
    check(d.hit(76, 26) == d.controls[VALUE], "Mode indicator stole power tap")
    d.press(76, 26)
    check(d.mode() == "OFF", "Mode mark did not share the power hit area")
    d.call(hw.focus, d.controls[VALUE])
    d.dial()
    d.click(hold=True)
    check(d.mode() == "TTL", "Long SET did not switch mode exactly once")
    d.click()
    d.turn(1)
    d.click()
    check(d.mode() == "TTL" and d.label(VALUE) != "0.0", "Short SET must retain dial editing")
    d.back()
    d.detail("1")
    for expected in ("M", "OFF"):
        d.key(VALUE)
        check(d.mode() == expected, "Manual-only cell entered TTL")
    return dict(
        power_tap=True,
        cycle=["OFF", "TTL", "M"],
        manual_only=True,
        drag_guard=True,
        parameter_return=True,
        encoder=True,
    )


def verify_fec(image):
    """A's actual compensation table must survive drag, buttons and a cold boot."""
    d = Controller(image)
    d.select("A")
    d.drain()
    d.detail("A")
    d.key(VALUE)
    d.key(VALUE)
    check(d.mode() == "TTL", "A did not enter TTL")
    codes = (0, 2, 4, 6, 8, 10, 12, 14, 16, 18) if hw.first else (0, 3, 5, 8, 11, 13, 16, 19, 21, 24)

    def expect(thirds):
        code = codes[abs(thirds)] * (-1 if thirds > 0 else 1) & 0xFF
        label = f"{thirds / 3:+.1f}" if thirds else "0.0"
        check(d.label(VALUE) == label, f"Expected {label} on {hw.device}")
        check(d.rd(hw.fec + hw.first, 1) == code, "Wrong native FEC code")
        return code

    left, _, right, _ = d.rect(d.controls[VALUE])
    d.input(150, 30, 1)
    for tick in range(19):
        x = left + 8 + round((right - left - 16) * tick / 18)
        d.input(x, 30, 1)
        expect(tick - 9)
    d.input(x, 30, 0)
    d.key(PLUS)
    expect(9)
    for tick in range(8, -10, -1):
        d.key(MINUS)
        expect(tick)
    d.key(MINUS)
    code = expect(-9)
    d.back()
    restored = Controller(image, settings._pack(d.u))
    check(restored.rd(hw.fec + hw.first, 1) == code, "TTL compensation changed on boot")
    restored.detail("A")
    check(restored.label(VALUE) == "-3.0", "TTL label changed on boot")
    return {"positions": 19, "limit": codes[-1], "cold_boot": True}


def verify_controls(image, output=None):
    return {
        "power_tap": verify_power_tap(image),
        "fec": verify_fec(image),
        "grid": verify_grid(image),
        "single": verify_layout(image, output),
        "fields": verify_fields(image),
        "power": verify_power(image),
        "navigation": verify_navigation(image),
    }
