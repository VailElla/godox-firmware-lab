"""Screen1_1View ABI and native instruction boundaries of the five X3 Pro images."""

from __future__ import annotations

import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class Layout:
    size: int
    vtable: int
    setup: int
    group: int
    click: int
    drag: int
    tick: int
    press: int
    press_done: int
    inc: int
    inc_done: int
    dec: int
    dec_done: int
    inc_sig: str
    # Positions are independent. In particular F changes the order of the
    # children between the visible container and the animation preview.
    panels: tuple[int, int]
    power: tuple[int, int]
    flash: tuple[int, int]
    card: int
    drawer: int
    modal: int
    small_tid: int
    large_tid: int
    caption_font: int
    zoom_table: int
    temp_min: int
    flash_min: int
    flash_max: int
    set_group: int
    draw_text: int
    invalidate: int
    hal: int
    ram_shift: int = 0
    compact_power: bool = False
    n_encoder: bool = False

    def hooks(self):
        def pointer(slot, fn, name):
            return self.vtable + slot, struct.pack("<I", fn | 1).hex(), "ptr", name

        return (
            pointer(0x0C, self.setup, "ui_setup"),
            pointer(0x80, self.group, "ui_group"),
            pointer(0x18, self.click, "ui_click"),
            pointer(0x1C, self.drag, "ui_drag"),
            (self.tick, "2de9f84f", "b", "ui_tick"),
            (self.press, "0ff2040c" if self.n_encoder else "0ff2080c", "b", "ui_press"),
            (self.inc, self.inc_sig, "b", "ui_next"),
            (self.dec, "0c78002c" if self.n_encoder else "1a78002a", "b", "ui_prev"),
        )


LAYOUTS = {
    # V1.11
    "x3pros": Layout(
        1_931_868, 0x080B9598, 0x0808472C, 0x08085D14, 0x08084EBC, 0x08083E8C, 0x08085678,
        0x08027356, 0x0802725A, 0x08028872, 0x080287BE, 0x0802921E, 0x0802916A, "684b1a78",
        (0x7E08, 0x9B78), (0x77D4, 0x9544), (0x7408, 0x9178), 0x153DB, 0x1119A, 0xB1F5,
        463, 497, 46, 0x080B9684, 0x0807DC7E, 0x08085304, 0x080842DA,
        0x0808237C, 0x08075F78, 0x0809C700, 0x20019488,
    ),
    # C V1.22
    "x3pro": Layout(
        1_941_020, 0x080BC2F8, 0x08086E04, 0x080883E0, 0x08087580, 0x08086578, 0x08087CE8,
        0x080272DE, 0x080271E2, 0x080287E2, 0x0802871A, 0x08029196, 0x080290E2, "694b1a78",
        (0x7E34, 0x9E44), (0x748C, 0x986C), (0x7A68, 0xA570), 0x1611B, 0x11E6A, 0xBEC5,
        510, 544, 47, 0x080BC3F0, 0x0807FEB2, 0x0808774C, 0x08086986,
        0x08084AB4, 0x08077E7C, 0x0809EE6C, 0x2001A1F8, compact_power=True,
    ),
    # V1.14
    "x3pron": Layout(
        1_939_048, 0x080B99B0, 0x08084A90, 0x0808602C, 0x08085214, 0x08084200, 0x08085990,
        0x08026F6C, 0x08026E00, 0x08027E8E, 0x08027E02, 0x080287FC, 0x0802876E, "7d4b1978",
        (0x7AC0, 0x9830), (0x748C, 0x91FC), (0x8248, 0x9FB8), 0x153DB, 0x1119A, 0xB1F5,
        488, 519, 47, 0x080B9AA4, 0x0807DE3E, 0x080853E0, 0x08084612,
        0x08082634, 0x080760F4, 0x0809CAA8, 0x200194F0, n_encoder=True,
    ),
    # V1.08
    "x3prof": Layout(
        1_935_892, 0x080B9468, 0x08084650, 0x08085BEC, 0x08084DE8, 0x08083DC0, 0x08085554,
        0x0802730A, 0x0802720E, 0x0802883A, 0x08028772, 0x080291EA, 0x08029136, "704b1a78",
        (0x748C, 0x91FC), (0x7C14, 0x9980), (0x8248, 0x9FB0), 0x153CB, 0x1118A, 0xB1E5,
        463, 497, 46, 0x080B9554, 0x0807DB5E, 0x08084FB4, 0x080841D2,
        0x08082308, 0x08075E60, 0x0809C5B8, 0x20019470,
    ),
    # V1.08
    "x3proo": Layout(
        1_931_404, 0x080B94EC, 0x08084668, 0x08085C90, 0x08084E04, 0x08083DD8, 0x080855F4,
        0x0802730E, 0x08027212, 0x0802882A, 0x08028776, 0x080291D6, 0x08029122, "684b1a78",
        (0x7E8C, 0x9BFC), (0x7858, 0x91FC), (0x748C, 0x9830), 0x153DB, 0x1119A, 0xB1F5,
        487, 521, 46, 0x080B95D8, 0x0807DBC2, 0x08084FD0, 0x080841EA,
        0x080822C8, 0x08075E98, 0x0809C658, 0x20019488, ram_shift=8,
    ),
}
