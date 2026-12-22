"""Offline TX Gr checks. Simulated peripherals only. No USB or flash access."""

from __future__ import annotations

import argparse
import json
import sys
from importlib import import_module
from pathlib import Path

from targets import DEVICES, hw, select_device

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "keypatch"))

# Each process runs one board. Select it before importing its address constants.
device_parser = argparse.ArgumentParser(add_help=False)
device_parser.add_argument("--device", choices=DEVICES, default="it30pros")
if __name__ == "__main__":
    select_device(device_parser.parse_known_args()[0].device)

from controls import verify_controls
from lvgl import (
    DRAFT,
    ENTRY,
    GROUPS,
    MASK,
    PALETTE,
    RADIO_GROUPS,
    STATE,
    TX_UI,
    Display,
    check,
    verify_ui,
)
from menu import Menu, verify_limits, verify_menu, verify_storage
from presets import verify_presets
from radio import verify_radio
from settings import verify_settings
from shoot import verify_protocols
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_PRIMASK, UC_ARM_REG_SP

device = import_module("devices." + hw.device)


def exercise(image):
    d = Display(image)
    # An already configured radio on synthetic CH 21. The firmware regularly
    # checks the cached radio channel (the physical transceiver is absent).
    d.u.mem_write(hw.cache, b"\x14")
    d.u.mem_write(hw.last_role, b"\x03")
    frames = []

    def capture(u, pc, size, data):
        frames.append(bytes(u.mem_read(hw.buf, 4)).hex())

    d.u.hook_add(UC_HOOK_CODE, capture, begin=hw.fifo, end=hw.fifo)

    def poll():
        check(not frames, "Unexpected direct radio access from an LVGL callback")
        d.call(hw.poll)
        check(d.u.reg_read(UC_ARM_REG_SP) == hw.stack, "TX tail stack imbalance")
        check(d.u.reg_read(UC_ARM_REG_PRIMASK) == 0, "UI left interrupts disabled")
        result = frames[:]
        frames.clear()
        return result

    if not hw.first:
        # Give the fourth slot the same starting power as a newly added group.
        d.u.mem_write(hw.power + 3, b"\x46")
        d.select("ABC")
        poll()
    d.select("ABCDEF")
    d.u.mem_write(hw.poll_block, b"\1")
    check(not poll() and d.rd(STATE + 0x58, 1) == 1, "Busy guard")
    d.u.mem_write(hw.poll_block, b"\0")
    initial = poll()
    check(all("a90" + i + "bcff" in initial for i in "def"), "New groups must be OFF")
    check(not poll(), "Unexpected repeated idle TX")
    manual = []
    for rank in (4, 5, 6):
        j, y = d.show(rank + hw.first - 1)
        check(d.hit(160, y) == d.rd(TX_UI + 0x64 + j * 28), "Power cell unavailable")
        for want in (0, 1) if rank <= 5 else (1,):
            d.press(160, y, long=True, repeat=True)
            check(d.rd(STATE + 0x0F + rank, 1) == want, "Incorrect Gr mode cycle")
            events = poll()
            check(f"a90{9 + rank:x}b1{want:02x}" in events, "Mode went to the wrong receiver")
        for _ in range(rank - 2):
            d.press(294, y)
        check(d.rd(STATE + 0x1F + rank, 1) == 72 - rank, "Incorrect manual power")
        live = poll()
        manual.extend(live)
    check(
        {"a90dbc44", "a90ebc43", "a90fbc42"} <= set(manual),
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
    check(
        {"a90db101", "a90dbcff", "a90ebc43", "a90fbc42"} <= set(after), "Deleting D disturbed E/F"
    )
    d.select("ABCDEF")
    check(d.rd(STATE + 0x13, 1) == 2 and d.rd(STATE + 0x15, 1) == 1, "D must stay off on re-add")
    check(d.rd(STATE + 0x25, 1) == 66, "F changed on re-add")
    poll()
    _, y = d.show(5 + hw.first)
    d.drag(150, y, 210, y, 8)
    slide = d.rd(STATE + 0x25, 1)
    check(slide != 66 and d.rd(STATE + 0x24, 1) == 67, "Horizontal power slider failed")
    check(f"a90fbc{slide:02x}" in poll(), "Slider edited a different group")
    # Shrink and expand across the native slot boundary, including migration of F.
    d.select("ADF")
    shifted = poll()
    check(
        {"a90dbcff", f"a90fbc{slide:02x}", "a90ebcff"} <= set(shifted),
        "Wrong active addresses after shrinking",
    )
    check(d.rd(hw.power + hw.first + 2, 1) == slide, "Third native slot must follow F")
    d.select("AF")
    check(
        d.rd(hw.power + hw.first + 1, 1) == slide and d.rd(hw.mode + hw.first + 1, 1) == 1, "F did not follow its own power"
    )
    poll()
    d.select("ABCDEF")
    poll()
    d.u.mem_write(hw.shoe_mode, b"\x02")
    d.update()
    check(
        d.call(hw.has_flag, d.rd(ENTRY), 1) and d.call(hw.has_flag, d.rd(TX_UI), 1),
        "Picker covers Multi",
    )
    d.u.mem_write(hw.shoe_mode, b"\x01")
    d.update()
    d.scroll_bottom()
    check(d.hit(154, 132) == d.rd(ENTRY) and d.rows() == "F", "Return from Multi failed")
    check(d.rd(STATE + 0x25, 1) == slide, "Power corrupted on return from Multi")
    return dict(
        manual_updates=manual,
        after_removing_D=after,
        after_shrinking=shifted,
        horizontal_slider=slide,
        multi_return=True,
        deferred_tx=True,
        radio_busy_guard=True,
        scroll_does_not_transmit=True,
    )


def archived_groups(image):
    """Cancel and save through the actual nine-tile picker and cold boot reader."""
    import settings as ts

    u = ts._cpu(image)
    for mask in (0x40, 0xFC00, 0xFCDF, 0):
        ts._seed(u, mask, 0)
        d = Display(image, ts._pack(u))
        active = mask & ts.AVAILABLE
        check(d.rd(MASK, 2) == active, "An archived row became active on boot")
        before = d.live()
        buttons = d.open()
        d.tap(buttons[0])
        d.close(buttons, save=False)
        check(d.rd(MASK, 2) == active and d.live() == before, "Cancel changed the list")
        d.select("ABF3")
        d.scroll_bottom()
        record = ts._pack(d.u)
        encoded = sum(((record[0x29 + i] >> 1) & 15) << (4 * i) for i in range(4))
        check(encoded == (mask & ~ts.AVAILABLE) | 0x223, "Lost archived addresses")
        ts._boot(u, record)
        check(ts._mask(u) == 0x223, "Archived row restored as a shooting group")
    return 4


def cross_boot(image):
    import settings as ts

    u = ts._cpu(image)
    ts._seed(u, 0x3F, 1)
    d = Display(image, ts._pack(u))
    check(
        d.rows() == (hw.local + "AB")[:2] and d.rd(MASK, 2) == 63, "Saved settings did not boot into six-group list"
    )
    d.scroll(71 * (2 + hw.first))
    check(d.rows() == "CD" and d.rd(STATE + 0x10 + hw.slots, 1) == 2, "Extra group not OFF")
    d.select("ADF")
    for rank in [2, 3]:
        j, y = d.show(rank + hw.first - 1)
        for _ in range(2):
            if d.rd(STATE + 0x60 + j, 1) == 1:
                break
            d.press(160, y, True)
        check(d.rd(STATE + 0x60 + j, 1) == 1, "Cannot enable D/F on import")
    record = ts._pack(d.u)
    again = Display(image, record)
    check(again.rows() == (hw.local + "AD")[:2] and again.rd(MASK, 2) == 41, "Realistic reboot lost ADF")
    again.scroll((1 + hw.first) * 71)
    check(
        again.rows() == "DF" and bytes(again.u.mem_read(hw.mode + hw.first + 1, 2)) == bytes([2 if hw.first else 1, 2]),
        "Power cycle restored the wrong native or extra group",
    )
    return dict(previous="ABCDEF", updated="ADF", rebooted="ADF", extras_default_off=True)


def exercise_all(image):
    d = Display(image)
    d.select(GROUPS)

    def metered():
        return "".join(n for i, n in enumerate(RADIO_GROUPS) if d.rd(STATE + 16 + i, 1) == 0)

    def active():
        return "".join(n for i, n in enumerate(RADIO_GROUPS) if d.rd(STATE + 0x5C, 2) & (1 << i))

    def switch(name, count=1):
        index = RADIO_GROUPS.index(name)
        slot, y = d.show(GROUPS.index(name) + hw.first)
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
                d.rows() == (hw.local + GROUPS)[r : r + 2] and d.live() == before,
                "Unexpected edit at " + str(r),
            )

    for n in "F123":
        check(switch(n) == 1 and not metered(), "Manual only: " + n)
        check(switch(n) == 2 and not metered(), "Directly back to OFF: " + n)
    for n in hw.default_groups:
        check(switch(n) == 2, "Initial M to OFF: " + n)
    first_set, next_set = ("ADE", "CDE") if hw.first else ("ABDE", "BCDE")
    overflow = "B" if hw.first else "C"
    for i, n in enumerate(first_set):
        check(
            switch(n) == 0 and metered() == first_set[: i + 1] and set(metered()) <= set(active()),
            "TTL group " + n,
        )
    check(switch(overflow) == 1 and metered() == active() == first_set, "Excess TTL request")
    check(switch("A") == 1 and metered() == first_set[1:], "Release A")
    if not hw.first:
        check(switch("C") == 2, "C from M to OFF")
    check(switch("C") == 0 and metered() == active() == next_set, "Acquire C")
    browse(list(range(9 + hw.first)) + list(range(7 + hw.first, -1, -1)))

    for n in next_set:
        check(switch(n) == 1, "Back to M for " + n)
    for rank, n in enumerate(GROUPS, 1):
        i = RADIO_GROUPS.index(n)
        if d.rd(STATE + 16 + i, 1) == 2:
            check(switch(n, 1 if n in "F123" else 2) == 1, "Enable " + n)
        check(d.rd(STATE + 16 + i, 1) == 1, "Not manual " + n)
        _, y = d.show(rank + hw.first - 1)
        old = bytes(d.u.mem_read(STATE + 32, 16))
        d.press(292 if old[i] else 68, y)
        new = bytes(d.u.mem_read(STATE + 32, 16))
        check([k for k in range(16) if old[k] != new[k]] == [i], "Power edit leaked from " + n)
    browse([8 + hw.first, 2, 7, 0, 4, 8, 5, 3, 1, 6, 0])
    return dict(
        touch_threshold_ms=d.long_ms,
        ttl_slots=[first_set, next_set],
        manual_only="F123",
        excess_TTL=overflow + " switched to M",
        scroll_positions=28 + 2 * hw.first,
        independent_power_changes=len(GROUPS),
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
    for j in range(hw.slots, 6):
        d.tap(b[j])
    check(d.rd(MASK, 2) == hw.initial and d.rd(DRAFT, 2) == 63 and d.text(b[PALETTE]) == "6/9", "Draft six")
    snapshot("tx-select.png")
    d.tap(b[3])
    snapshot("tx-no-d.png")
    check(d.rd(MASK, 2) == hw.initial and d.rd(DRAFT, 2) == 55 and d.text(b[PALETTE]) == "5/9", "Draft five")
    d.tap(b[PALETTE])
    snapshot("tx-mono.png")
    d.tap(b[PALETTE])
    d.tap(b[3])
    d.close(b, save=True)
    check(
        d.rd(MASK, 2) == 63 and all(d.rd(STATE + 16 + i, 1) == 2 for i in range(hw.slots, 6)),
        "Group state after OK",
    )
    d.snap()
    d.scroll(71 * (2 + hw.first))
    snapshot("tx-cd.png")
    d.scroll_bottom()
    snapshot("tx-footer.png")
    d.settle()
    d.call(hw.focus, d.rd(ENTRY))
    d.click()
    d.turn(1)
    d.turn(1)
    d.turn(1)
    snapshot("tx-focus.png")
    a, b = frames["tx-select.png"], frames["tx-no-d.png"]
    # D starts selected only on C. An explicit pending removal is
    # highlighted, undoing a new addition simply returns to charcoal.
    removing = bool(hw.initial & 8)
    base = (139, 24, 24) if removing else (32, 32, 32)
    ink = (255, 255, 255) if removing else (82, 80, 82)
    check(a.getpixel((8, 68)) == (32, 32, 32) and b.getpixel((8, 68)) == base, "D background")
    check(
        a.crop((12, 61, 70, 100)).getextrema() == ((32, 255),) * 3
        and b.crop((12, 61, 70, 100)).getextrema() == tuple(zip(base, ink)),
        "Group removal preview",
    )
    mono = frames["tx-mono.png"]
    check(
        mono.getpixel((40, 47)) == (255, 255, 255) and mono.getpixel((40, 104)) == (0, 0, 0),
        "Disabling group colour should only whiten selected underlines",
    )
    # The 24 x 4 line has four antialiased corner pixels.
    for y in range(102, 106):
        inset = int(y in (102, 105))
        for x in range(28 + inset, 52 - inset):
            check(
                a.getpixel((x, y)) == (0, 255, 255) and b.getpixel((x, y)) == (0, 0, 0), "D stripe"
            )
    # Compare RGB pixels, independent of the local PNG encoder or metadata.
    for name in ("tx-footer.png", "tx-select.png"):
        with Image.open(Path(__file__).with_name(name)) as example:
            # C's Sender Flash icon is specific to its native status bar.
            rect = (0, 24 if not hw.first and name == "tx-footer.png" else 0, 320, 172)
            check(
                example.size == frames[name].size
                and example.convert("RGB").crop(rect).tobytes() == frames[name].crop(rect).tobytes(),
                "LCD example changed: " + name,
            )
    if output is not None:
        output.mkdir(parents=True, exist_ok=True)
        for name, frame in frames.items():
            frame.save(output / name)
    return dict(
        native_frames=len(frames), selected_count=6, after_removing_D=5, added_default_off=True
    )


def build_and_check(stock, opts):
    # A public test fixture used by the other regression suites as well.
    key = 0xD798
    data, _ = device.apply(stock, key, options=opts)
    results = device.verify(data, key, options=opts)
    errors = [message for ok, message in results if not ok]
    check(not errors, f"Failed {opts}: {errors}")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__, parents=[device_parser])
    parser.add_argument("--screens", type=Path, help="Export the native LCD previews")
    parser.add_argument(
        "--matrix", action="store_true", help="Verify all enhancement flag/TX_ID combinations"
    )
    parser.add_argument(
        "--v100s", type=Path, help="Compare both TTL directions with V100S V1.06 + RC9"
    )
    args = parser.parse_args()
    stock = (ROOT / device.DEVICE["image"]).read_bytes()
    original = build_and_check(stock, {"tx_gr_scroll": False})
    plain = build_and_check(stock, {"tx_gr_scroll": True})
    check(plain == build_and_check(stock, {}), "Default lacks modelling controls")
    image = build_and_check(stock, {"tx_gr_scroll": True, "led_mgr": True})
    check(len(image) == len(stock) and image != original, "Selector missing")
    for wrong in (image, original, stock[:-1], bytes(len(stock))):
        try:
            device.apply(wrong, 0xD798, options={"tx_gr_scroll": True})
        except ValueError:
            continue
        raise AssertionError("Wrong base accepted")

    report = dict(device=hw.device, hardware=False, input_rejections=4)
    report["options"] = verify_storage(stock, image)
    from menu import verify_header, verify_modelling
    for banked in (False, True):
        header = build_and_check(stock, {"led_mgr": True, "tx_gr_scroll": False,
                                         "ui_redesign": banked, "touch_ui": banked})
        report["header_" + str(banked)] = verify_header(header)
    report["modelling"] = verify_modelling(image, plain)
    report["menu"] = verify_menu(image, args.screens)
    report["protocols"] = verify_protocols(image)
    report["limits"] = verify_limits(image)
    if args.v100s is not None:
        from devices.v100_thiery_delta import apply_v100_baseline
        from reference_ttl import compare

        report["v100s"] = compare(image, apply_v100_baseline("v100s", args.v100s.read_bytes()))
    report["frames"] = capture(image, args.screens)
    report["controls"] = exercise(image)
    report["radio"] = verify_radio(image, test_button=True)
    report["settings"] = verify_settings(stock, image)
    report["cross_boot"] = cross_boot(image)
    report["archived_groups"] = archived_groups(image)
    report["ui"] = verify_ui(image)
    report["all_groups"] = exercise_all(image)
    report["single_group"] = verify_controls(image, args.screens)
    report["presets"] = verify_presets(image, args.screens)
    if args.matrix:
        import itertools

        without_linear = build_and_check(stock, {"tx_gr_scroll": True, "led_mgr": True, "native_ttl": False})
        report["menu_without_linear"] = verify_menu(without_linear, direct=False)
        for low, overdrive in ((False, False), (True, False), (False, True)):
            ui = Menu(build_and_check(stock, {"tx_gr_scroll": True, "led_mgr": True, "unlock_1024": low, "overdrive_11": overdrive}))
            ui.switch(3)
            ui.check_order(True, low=low, overdrive=overdrive)
        specs = device.DEVICE["options"]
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
