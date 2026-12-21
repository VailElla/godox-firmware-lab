"""Remote group detail page for the six compact touch boards."""

from __future__ import annotations

import hashlib
import struct
from typing import NamedTuple

from . import compact_preferences as preferences

TABLE = 0x080A6000
POWER = preferences.LOW


class Profile(NamedTuple):
    attach: int
    idle: int
    reader: int
    rows: int
    fec: int
    step: int
    lock: int


# Button listener registration, TX poller, encoder read callback,
# native row pointer table, compensation bytes and native FEC increment.
BOARDS = {
    "v480s": Profile(
        0x0804D67C,
        0x08018542,
        0x0802A99D,
        0x2000167C,
        0x20000598,
        0x0801DE00,
        0x200005F3,
    ),
    "v480c": Profile(
        0x0804D6A0,
        0x0801899E,
        0x0802A9E9,
        0x20001678,
        0x2000059A,
        0x0801DD70,
        0x200005F5,
    ),
    "v480n": Profile(
        0x0804CAEC,
        0x08017E06,
        0x08029F25,
        0x2000163C,
        0x20000557,
        0x0801D24C,
        0x200005B1,
    ),
    "v480f": Profile(
        0x0804D584,
        0x080189BA,
        0x0802A79D,
        0x2000162C,
        0x20000547,
        0x0801DB30,
        0x200005A3,
    ),
    "v480o": Profile(
        0x0804C938,
        0x08017EAA,
        0x08029BD1,
        0x20001674,
        0x20000591,
        0x0801CFC0,
        0x200005ED,
    ),
    "v1midn": Profile(
        0x0804C664,
        0x08017B6A,
        0x08029C19,
        0x2000163C,
        0x20000557,
        0x0801CF04,
        0x200005B1,
    ),
}


def patches(spec, opts, bl, bw):
    did = spec.device_id
    if opts.get("led_mgr"):
        from . import compact_lamps_code as panel
    else:
        from . import compact_panel_code as panel

    b = BOARDS[did]
    e = spec.ext_sl
    delta = e.lv_text_font - 0x0803F5F0
    if e.ext_sram != preferences.LAYOUT[did][0] or e.grp_cur_base != int(
        did != "v480c"
    ):
        raise ValueError("Wrong compact board")
    config = (
        e.rf_tx_send_va | 1,
        b.reader,
        e.rf_tx_a9_tail_va - 34,
        spec.delay_us,
        b.step,
        0x08032474 + delta,
        0x0803B8D0 + delta,
        e.lv_lbl_create,
        e.lv_set_text,
        e.lv_set_pos,
        e.lv_set_size,
        e.lv_bg_color,
        e.lv_bg_opa,
        e.lv_text_color,
        e.lv_text_font,
        e.lv_text_align,
        e.lv_radius,
        e.lv_add_flag,
        e.lv_clear_flag,
        e.lv_add_event_cb,
        e.lv_get_child_va,
        e.lv_is_valid,
        0x0803F5BA + delta,
        e.ui_font,
        e.menu_font,
        spec.rf_cfg_base,
        e.mode_byte_ram,
        e.m_arr_ram,
        b.fec,
        b.lock,
        e.save_flag_addr,
        e.ext_sram + POWER,
        e.mod_on_ram + 6,
        e.menu_ui_struct + 0x70,
        b.rows,
        b.rows - 0xBD8,
        e.grp_cur_base,
        int(opts.get("unlock_1024", False)) | 2 * int(opts.get("overdrive_11", False)),
    )
    raw = struct.pack("<38I", *config)
    blob = raw.ljust(256, b"\xff") + panel.CODE
    symbols = panel.ENTRIES
    if (
        panel.START != TABLE + 256
        or not 256 < len(blob) <= 0x3000
        or hashlib.sha256(panel.CODE).hexdigest() != panel.SHA256
        or not all(
            not (p & 1) and panel.START <= p < TABLE + len(blob)
            for p in symbols.values()
        )
    ):
        raise ValueError("Invalid compact controls")
    yield TABLE, b"\xff" * len(blob), blob, "Compact remote group controls"
    hook, sig = {
        "v480c": ("panel_tick_c", "98f80200"),
        "v1midn": ("panel_tick_mid", "2078f97b"),
    }.get(did, ("panel_tick", "98f80100"))
    yield (
        b.idle,
        bytes.fromhex(sig),
        bl(b.idle, symbols[hook]),
        "Deferred modelling controls",
    )
    yield (
        b.attach,
        bl(b.attach, e.lv_add_event_cb),
        bl(b.attach, symbols["panel_attach"]),
        "Group name tap",
    )
    yield (
        0x0803FAB8 + delta,
        struct.pack("<I", b.reader),
        struct.pack("<I", symbols["panel_wheel"] | 1),
        "Compact panel dial",
    )
    yield (
        e.rf_tx_a9_tail_va,
        e.rf_tx_a9_orig4,
        bw(e.rf_tx_a9_tail_va, symbols["panel_wire"]),
        "Per-group manual output and pause",
    )
