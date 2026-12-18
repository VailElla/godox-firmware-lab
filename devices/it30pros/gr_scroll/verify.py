"""Offline TX Gr checks. Simulated peripherals only. No USB or flash access."""

from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_PRIMASK
from lvgl import Display, ENTRY, TX_UI, STATE, MASK, DRAFT, GROUPS, check, verify_ui
from radio import verify_radio
from settings import verify_settings

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "keypatch"))
from devices import it30pros  # noqa: E402


def exercise(image):
    d = Display(image)
    # An already configured radio on synthetic CH 21. The firmware regularly
    # checks the cached radio channel (the physical transceiver is absent).
    d.u.mem_write(0x200003E1, b"\x14")
    d.u.mem_write(0x200003ED, b"\x03")
    frames = []

    def capture(u, pc, size, data):
        frames.append(bytes(u.mem_read(0x2000040B, 4)).hex())

    d.u.hook_add(UC_HOOK_CODE, capture, begin=0x080231DC, end=0x080231DC)

    def poll():
        check(not frames, "Unexpected direct radio access from an LVGL callback")
        d.call(0x0801BF14)
        check(d.u.reg_read(UC_ARM_REG_SP) == 0x2001F478, "TX tail stack imbalance")
        check(d.u.reg_read(UC_ARM_REG_PRIMASK) == 0, "UI left interrupts disabled")
        result = frames[:]
        frames.clear()
        return result

    d.select("ABCDEF")
    d.u.mem_write(0x200005D0, b"\1")
    check(not poll() and d.rd(STATE + 0x58, 1) == 1, "Busy guard")
    d.u.mem_write(0x200005D0, b"\0")
    initial = poll()
    check(all("a90" + i + "bcff" in initial for i in "def"), "New groups must be OFF")
    check(not poll(), "Unexpected repeated idle TX")
    for rank in (4, 5, 6):
        j, y = d.show(rank)
        check(d.hit(160, y) == d.rd(TX_UI + 0x64 + j * 28), "Power cell unavailable")
        for want in (0, 1):
            d.press(160, y, long=True, repeat=True)
            check(d.rd(STATE + 0x0F + rank, 1) == want, "OFF to TTL to M")
            events = poll()
            check(f"a90{9 + rank:x}b1{want:02x}" in events, "Mode went to the wrong receiver")
        for _ in range(rank - 2):
            d.press(294, y)
        check(d.rd(STATE + 0x1F + rank, 1) == 72 - rank, "Incorrect manual power")
        live = poll()
    check(
        set(("a90dbc44", "a90ebc43", "a90fbc42")) <= set(live),
        "D, E and F must have independent powers",
    )
    before = d.live()
    for x, y, dx, dy in (
        (135, 53, 138, 143),
        (25, 46, 23, 144),
        (288, 145, 293, 52),
        (68, 144, 68, 42),
    ):
        d.drag(x, y, dx, dy)
        check(before == d.live() and not poll(), "Browsing issued radio changes")
    d.select("ABCEF")
    after = poll()
    check({"a90db101", "a90dbcff", "a90ebc43", "a90fbc42"} <= set(after), "Deleting D disturbed E/F")
    d.select("ABCDEF")
    check(d.rd(STATE + 0x13, 1) == 2 and d.rd(STATE + 0x15, 1) == 1, "D must stay off on re-add")
    check(d.rd(STATE + 0x25, 1) == 66, "F changed on re-add")
    poll()
    _, y = d.show(6)
    d.drag(150, y, 210, y, 8)
    slide = d.rd(STATE + 0x25, 1)
    check(slide != 66 and d.rd(STATE + 0x24, 1) == 67, "Horizontal power slider failed")
    check(f"a90fbc{slide:02x}" in poll(), "Slider edited a different group")
    # Shrink and expand across the 3-slot boundary, including migration of F.
    d.select("ADF")
    shifted = poll()
    check(
        {"a90dbcff", f"a90fbc{slide:02x}", "a90ebcff"} <= set(shifted),
        "Wrong active addresses after shrinking",
    )
    check(d.rd(0x2000058F, 1) == slide, "Native slot 3 must follow F")
    d.select("AF")
    check(d.rd(0x2000058E, 1) == slide and d.rd(0x20000583, 1) == 1, "F did not follow its own power")
    poll()
    d.select("ABCDEF")
    poll()
    d.u.mem_write(0x20000580, b"\x02")
    d.update()
    check(
        d.call(0x0803EA90, d.rd(ENTRY), 1) and d.call(0x0803EA90, d.rd(TX_UI), 1), "Picker covers Multi"
    )
    d.u.mem_write(0x20000580, b"\x01")
    d.update()
    d.scroll_bottom()
    check(d.hit(154, 132) == d.rd(ENTRY) and d.rows() == "F", "Return from Multi failed")
    check(d.rd(STATE + 0x25, 1) == slide, "Power corrupted on return from Multi")
    return dict(
        manual_updates=live,
        after_removing_D=after,
        after_shrinking=shifted,
        horizontal_slider=slide,
        multi_return=True,
        deferred_tx=True,
        radio_busy_guard=True,
        scroll_does_not_transmit=True,
    )


def cross_boot(image):
    import settings as ts

    u = ts._cpu(image)
    ts._seed(u, 0x3F, 1)
    d = Display(image, ts._pack(u))
    check(d.rows() == "MA" and d.rd(MASK, 2) == 63, "Saved settings did not boot into six-group list")
    d.scroll(213)
    check(d.rows() == "CD" and d.rd(STATE + 0x13, 1) == 2, "D not restored OFF")
    d.select("ADF")
    for rank in [2, 3]:
        j, y = d.show(rank)
        d.press(160, y, True)
        d.press(160, y, True)
        check(d.rd(STATE + 0x60 + j, 1) == 1, "Cannot enable D/F on import")
    record = ts._pack(d.u)
    again = Display(image, record)
    check(again.rows() == "MA" and again.rd(MASK, 2) == 41, "Realistic reboot lost ADF")
    again.scroll(142)
    check(
        again.rows() == "DF" and bytes(again.u.mem_read(0x20000583, 2)) == b"\x02\x02",
        "Power cycle activated D/F",
    )
    return dict(previous="ABCDEF", updated="ADF", rebooted="ADF", extras_default_off=True)


def exercise_all(image):
    d = Display(image)
    d.select(GROUPS)

    def metered():
        return "".join(n for i, n in enumerate(GROUPS) if d.rd(STATE + 16 + i, 1) == 0)

    def active():
        return "".join(n for i, n in enumerate(GROUPS) if d.rd(STATE + 0x5C, 2) & (1 << i))

    def switch(name, count=1):
        index = GROUPS.index(name)
        slot, y = d.show(index + 1)
        for _ in range(count):
            d.press(160, y, True)
        mode = d.rd(STATE + 0x60 + slot, 1)
        check(mode == d.rd(STATE + 16 + index, 1), "Mode misrouted for " + name)
        return mode

    def browse(ranks):
        before = d.live()
        for r in ranks:
            d.scroll(71 * r)
            check(
                d.rows() == ("M" + GROUPS)[r : r + 2] and d.live() == before,
                "Unexpected edit at " + str(r),
            )

    for i, n in enumerate("D39"):
        check(
            switch(n) == 0 and metered() == "D39"[: i + 1] and set(metered()) <= set(active()),
            "TTL group " + n,
        )
    check(switch("F") == 1 and metered() == active() == "D39", "Fourth TTL request")
    check(switch("3") == 1 and metered() == "D9", "Release 3")
    check(switch("E") == 0 and metered() == active() == "DE9", "Acquire E")
    browse(list(range(17)) + list(range(15, -1, -1)))

    for n in "DE9":
        check(switch(n) == 1, "Back to M for " + n)
    for i, n in enumerate(GROUPS):
        if d.rd(STATE + 16 + i, 1) == 2:
            check(switch(n, 2) == 1, "Enable " + n)
        check(d.rd(STATE + 16 + i, 1) == 1, "Not manual " + n)
        _, y = d.show(i + 1)
        old = bytes(d.u.mem_read(STATE + 32, 16))
        d.press(292 if old[i] else 68, y)
        new = bytes(d.u.mem_read(STATE + 32, 16))
        check([k for k in range(16) if old[k] != new[k]] == [i], "Power edit leaked from " + n)
    browse([16, 2, 7, 0, 13, 4, 8, 15, 11, 5, 3, 1, 10, 9, 14, 6, 12, 0])
    return dict(
        touch_threshold_ms=d.long_ms,
        ttl_slots=["D39", "DE9"],
        fourth_TTL="F switched to M",
        scroll_positions=51,
        independent_power_changes=16,
        hardware=False,
    )


def capture(im, output):
    from PIL import Image

    frames = {}

    def snapshot(name):
        frames[name] = d.save_png()

    d = Display(im)
    d.scroll(0)
    snapshot("tx-screen.png")
    b = d.open()
    for j in (3, 4, 5):
        d.tap(b[j])
    check(d.rd(MASK, 2) == 7 and d.rd(DRAFT, 2) == 63 and d.text(b[17]) == "6/16", "Draft six")
    snapshot("tx-select.png")
    d.tap(b[3])
    snapshot("tx-no-d.png")
    check(d.rd(MASK, 2) == 7 and d.rd(DRAFT, 2) == 55 and d.text(b[17]) == "5/16", "Draft five")
    d.tap(b[3])
    d.close(b, save=True)
    check(
        d.rd(MASK, 2) == 63 and all(d.rd(STATE + 16 + i, 1) == 2 for i in (3, 4, 5)),
        "Group state after OK",
    )
    d.snap()
    d.scroll(213)
    snapshot("tx-cd.png")
    d.scroll_bottom()
    snapshot("tx-footer.png")
    d.settle()
    d.call(0x803924C, d.rd(ENTRY))
    d.click()
    d.turn(1)
    d.turn(1)
    d.turn(1)
    snapshot("tx-focus.png")
    a, b = frames["tx-select.png"], frames["tx-no-d.png"]
    check(a.getpixel((190, 7)) == (16, 85, 65) and b.getpixel((190, 7)) == (32, 36, 41), "D background")
    # The 22 x 4 line has four antialiased corner pixels.
    for y in range(33, 37):
        inset = int(y in (33, 36))
        for x in range(197 + inset, 219 - inset):
            check(a.getpixel((x, y)) == b.getpixel((x, y)) == (0, 255, 255), "D stripe changed")
    # Compare RGB pixels, independent of the local PNG encoder or metadata.
    for name in ("tx-footer.png", "tx-select.png"):
        with Image.open(Path(__file__).with_name(name)) as example:
            check(
                example.size == frames[name].size
                and example.convert("RGB").tobytes() == frames[name].convert("RGB").tobytes(),
                "LCD example changed: " + name,
            )
    if output is not None:
        output.mkdir(parents=True, exist_ok=True)
        for name, frame in frames.items():
            frame.save(output / name)
    return dict(native_frames=len(frames), selected_count=6, after_removing_D=5, added_default_off=True)


def build_and_check(stock, opts):
    # A public test fixture used by the other regression suites as well.
    key = 0xD798
    data, _ = it30pros.apply(stock, key, options=opts)
    results = it30pros.verify(data, key, options=opts)
    errors = [message for ok, message in results if not ok]
    check(not errors, f"Failed {opts}: {errors}")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, help="Optionally export the six synthetic LCD examples")
    parser.add_argument(
        "--matrix", action="store_true", help="Verify all enhancement flag/TX_ID combinations"
    )
    args = parser.parse_args()
    stock = (ROOT / it30pros.DEVICE["image"]).read_bytes()
    original = build_and_check(stock, {})
    check(original == build_and_check(stock, {"tx_gr_scroll": False}), "The default changed")
    image = build_and_check(stock, {"tx_gr_scroll": True})
    check(len(image) == len(stock) and image != original, "Selector missing")
    for wrong in (image, original, stock[:-1], bytes(len(stock))):
        try:
            it30pros.apply(wrong, 0xD798, options={"tx_gr_scroll": True})
        except ValueError:
            continue
        raise AssertionError("Wrong base accepted")

    report = dict(hardware=False, input_rejections=4)
    report["frames"] = capture(image, args.screens)
    report["controls"] = exercise(image)
    report["radio"] = verify_radio(image, test_button=True)
    report["settings"] = verify_settings(stock, image)
    report["cross_boot"] = cross_boot(image)
    report["ui"] = verify_ui(image)
    report["all_groups"] = exercise_all(image)
    if args.matrix:
        import itertools

        specs = it30pros.DEVICE["options"]
        switches = [
            o["id"] for o in specs if o.get("type", "bool") == "bool" and o["id"] != "tx_gr_scroll"
        ]
        tx_ids = next(o["choices"] for o in specs if o["id"] == "tx_id")
        count = 0
        for values in itertools.product((True, False), repeat=len(switches)):
            for tx_id in tx_ids:
                build_and_check(
                    stock, {**dict(zip(switches, values)), "tx_id": tx_id, "tx_gr_scroll": True}
                )
                count += 1
        report["matrix"] = count
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
