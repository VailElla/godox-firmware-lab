"""Native G1 speedlight Fn pages. Keep local/manual, TX and RX state separate."""

from __future__ import annotations

import struct

from common import normalize_options

from families import avr_direct as ev
from families import g1_fri as v
from families import panel_fri as container

TX = 1
RX = 2
LOW = 4
OD = 8
SIZE = 2304
LIMIT = 0x20000


def settings(spec):
    # Beyond B3, SHOOT and the saved receiver profile. Bytes 2..7 are
    # independent, volatile OD requests indexed by the board's UI group.
    return spec["ar_ext"]["sram_base"] + 56


def options_byte(opts):
    return (
        TX
        | RX
        | (LOW if opts["unlock_1024"] else 0)
        | (OD if opts["overdrive_11"] else 0)
        | (16 if opts["anti_replay"] else 0)
        | (32 if opts["ui_redesign"] else 0)
        | ((int(opts["tx_id"]) if opts["anti_replay"] else 0) << 6)
    )


def detect(mask):
    return {
        "unlock_1024": bool(mask & LOW),
        "overdrive_11": bool(mask & OD),
        "anti_replay": bool(mask & 16),
        "ui_redesign": bool(mask & 32),
        "tx_id": str(mask >> 6),
    }


def first(spec):
    fe = spec["flash_ext"]
    return fe["cfn_count_orig"] + 2 + int(bool(fe.get("opt_ram")))


def rows(mask):
    return [
        row
        for row in (
            (TX, "TX", "STD", "LIN"),
            (RX, "RX", "AUT", "STD"),
            (LOW, "LOW", "OFF", "ON"),
            (OD, "OD", "OFF", "ON"),
        )
        if mask & row[0]
    ]


def branch(rom, site, call=False):
    op, lo = struct.unpack_from("<HH", rom, site)
    if op != (0x940E if call else 0x940C):
        raise ValueError(f"Unexpected G1 branch at {site:#x}")
    return lo * 2


def position(pair, base, idx):
    lo, hi = v._avr_neg16(base)
    return (
        v._avr_mov(pair, idx)
        + v._avr_ldi(pair + 1, 0)
        + v._avr_subi(pair, lo)
        + v._avr_sbci(pair + 1, hi)
    )


def persistence(a, ops, rom, fe, state, slot=4):
    """Two tagged EEPROM bytes. Leave existing fields and their save cadence alone."""
    out = a.emit

    def read(index):
        out(v._avr_ldi(22, index) + v._avr_ldi(24, 1) + v._avr_call(fe["ee_rd_fn"]))

    for key in ("load", "save", "reset"):
        site = fe["ee_" + key + "_end"]
        target = branch(rom, site)
        ops[site] = v._avr_jmp(a.pc)
        if key != "save":
            for i in range(12):
                out(v._avr_sts(state + i, 1))
        out(v._avr_push(16))
        if key == "load":
            read(slot)
            out(v._avr_mov(16, 24) + v._avr_andi(24, 0xF0) + v._avr_cpi(24, 0xA0))
            a.brne("previous")
            read(slot + 1)
            out(v._avr_com(24) + v._avr_cp(24, 16))
            a.brne("previous")
            out(v._avr_andi(24, 15) + v._avr_sts(state, 24))
            a.label("previous")
        else:
            a.rcall("store")
        out(v._avr_pop(16) + v._avr_jmp(target))

    a.label("store")
    out(v._avr_lds(16, state) + v._avr_andi(16, 15) + v._avr_ori(16, 0xA0))
    for offset in (0, 1):
        read(slot + offset)
        out(v._avr_cp(24, 16))
        a.breq(f"same{offset}")
        out(
            v._avr_mov(20, 16)
            + v._avr_ldi(22, slot + offset)
            + v._avr_ldi(24, 1)
            + v._avr_call(fe["ee_wr_fn"])
        )
        a.label(f"same{offset}")
        if not offset:
            out(v._avr_com(16))
    out(v._avr_ret())


# Unused upper bits in the W and X glyphs differ across the small LCDs.
# Only new labels use these two clean shapes. All existing glyphs stay intact.
GLYPHS = {
    "W": (
        0b1000001,
        0b1000001,
        0b1001001,
        0b1001001,
        0b1101011,
        0b1101011,
        0b0111110,
        0b0110110,
        0b0100010,
    ),
    "X": (
        0b1100110,
        0b1100110,
        0b0111100,
        0b0011000,
        0b0011000,
        0b0011000,
        0b0111100,
        0b1100110,
        0b1100110,
    ),
}


def _menu(a, ops, rom, spec, mask):
    e = spec["flash_ext"]
    start = first(spec)
    choices = rows(mask)
    state = settings(spec)
    select = e["cfn_sel_ram"]
    out = a.emit
    for name, op, old in (
        ("cfn_up_wrap", v._avr_cpi, start),
        ("cfn_dn_wrap", v._avr_ldi, start - 1),
    ):
        site = e[name]
        if rom[site : site + 2] != op(24, old):
            raise ValueError("Unexpected AVR page count")
        ops[site] = op(24, old + len(choices))

    # Preserve the device's original page dispatcher for every page
    # containing native rows. Later pages must never fall back to page 2.
    where = e["cfn_disp_entry"] + 130
    page = e["cfn_page_reg"]
    row, item = (28, 24) if page == 25 else (29, 18)
    old = v._avr_mov(row, item) + v._avr_andi(row, 3)
    if rom[where : where + 4] != old:
        raise ValueError("Unexpected AVR Fn highlight")
    ops[where] = v._avr_jmp(a.pc)
    out(old + v._avr_cpi(page, (e["cfn_count_orig"] + 3) // 4))
    a.brcs("stock_page")
    out(v._avr_jmp(e["cfn_hl"]))
    a.label("stock_page")
    out(v._avr_jmp(where + 4))

    def text(pos, title, line=None):
        for col, ch in enumerate(title):
            if ch in GLYPHS and line is not None:
                addr = (
                    spec["power_spec"]["fb_addr"]
                    + 160 * line
                    + pos
                    - col * 7
                    - int(page == 24)
                )
                for x in range(7):
                    data = sum(
                        1 << (11 - y)
                        for y, bits in enumerate(GLYPHS[ch])
                        if bits & (64 >> x)
                    )
                    for off, val in ((0, data >> 8), (-160, data & 255)):
                        out(v._avr_ldi(24, val) + v._avr_sts(addr + off - x, 24))
                continue
            out(v._avr_mov(24, 17) + v._avr_ldi(22, pos - col * 7))
            out(v._avr_ldi(20, ord(ch) - 55) + v._avr_call(e["draw_char_fn"]))

    # Render before the existing row inversion so all rows are selectable.
    # Dispatch out of line to stay within AVR's short conditional branches.
    ops[e["cfn_hl"]] = v._avr_jmp(a.pc)
    out(v._avr_push(16) + v._avr_push(17))
    out(v._avr_lds(16, select) + v._avr_lsr(16) + v._avr_lsr(16))
    for ix, choice in enumerate(choices, start):
        n, r = divmod(ix, 4)
        out(v._avr_cpi(16, n))
        a.brne("skip" + str(ix))
        out(v._avr_ldi(17, 9 - r * 2))
        a.rcall("row" + str(ix))
        a.label("skip" + str(ix))
    out(v._avr_pop(17) + v._avr_pop(16) + v._avr_jmp(branch(rom, e["cfn_hl"])))
    values = set()
    for ix, (bit, title, off, on) in enumerate(choices, start):
        a.label("row" + str(ix))
        text(136, title, 9 - 2 * (ix % 4))
        if bit in (LOW, OD):
            out(v._avr_lds(24, state + 1) + v._avr_sbrc(24, bit.bit_length() - 1))
            a.rjmp("HLD")
            values.add("HLD")
        out(v._avr_lds(24, state) + v._avr_sbrc(24, bit.bit_length() - 1))
        a.rjmp(on)
        a.rjmp(off)
        values.update((off, on))
    for name in sorted(values):
        a.label(name)
        text(61 if len(name) == 3 else 57, name)
        out(v._avr_ret())

    for direction in ("up", "dn"):
        name = "cfn_val_" + direction
        site = e[name]
        ops[site] = v._avr_jmp(a.pc)
        out(v._avr_lds(24, select) + v._avr_cpi(24, start))
        a.brcc("edit" + direction)
        out(v._avr_jmp(branch(rom, site)))
        a.label("edit" + direction)
        a.rcall("toggle")
        out(v._avr_jmp(e[name + "_exit"]))
    a.label("toggle")
    for ix, (bit, *_) in enumerate(choices, start):
        out(v._avr_cpi(24, ix))
        a.brne("other" + str(ix))
        out(
            v._avr_lds(25, state)
            + v._avr_ldi(24, bit)
            + v._avr_eor(25, 24)
            + v._avr_sts(state, 25)
        )
        if bit == RX:
            a.rcall("rx_restore")
        if bit in (LOW, OD):
            out(
                v._avr_lds(25, state + 1)
                + v._avr_andi(25, 255 - bit)
                + v._avr_sts(state + 1, 25)
            )
        out(v._avr_ret())
        a.label("other" + str(ix))
    out(v._avr_ret())


def receiver(a, ops, rom, spec, mask, site, state):
    """Intercept only frames that already passed the device's group selector."""
    profile, energy = ev.RX[spec["id"]]
    saved = ev.saved_profile(spec, bool(mask & 16))
    original = branch(rom, site, True)
    out = a.emit
    a.label("rx_restore")
    out(v._avr_lds(19, saved) + v._avr_and(19, 19))
    a.breq("restore_energy")
    out(v._avr_inc(19) + v._avr_sts(profile, 19) + v._avr_sts(saved, 1))
    a.label("restore_energy")
    out(v._avr_lds(19, state + 9) + v._avr_and(19, 19))
    a.breq("restored")
    # State + 9 stores slot + 1, not a boolean. A user may change groups
    # between the last directed E5 and returning to standard reception.
    out(v._avr_push(30) + v._avr_push(31) + position(30, energy - 1, 19))
    out(v._avr_lds(19, state + 8) + v._avr_st_z(19) + v._avr_sts(state + 9, 1))
    out(v._avr_pop(31) + v._avr_pop(30))
    a.label("restored")
    out(v._avr_ret())
    ops[site] = v._avr_call(a.pc)
    out(v._avr_cpi(22, 0xE5))
    a.brne("rx_main")
    out(v._avr_lds(19, state) + v._avr_sbrc(19, 1))
    out(v._avr_ret())
    out(v._avr_cpi(24, 80))
    a.brne("rx_direct")
    a.rjmp("rx_native")
    a.label("rx_direct")
    # GR in the receiver RAM selects the local meter slot. The 16 radio
    # addresses are matched before this code, independently of that slot.
    fe = spec["flash_ext"]
    out(v._avr_push(18) + v._avr_lds(18, fe["gr_ram"]))
    out(v._avr_cpi(18, 4 if fe["gr_1based"] else 5))
    a.brcs("rx_in_range")
    out(v._avr_pop(18) + v._avr_ret())
    a.label("rx_in_range")
    out(v._avr_inc(18) + v._avr_lds(19, state + 9) + v._avr_cp(18, 19))
    a.breq("rx_remembered")
    a.rcall("rx_restore")
    out(v._avr_sts(state + 9, 18) + v._avr_push(30) + v._avr_push(31))
    out(position(30, energy - 1, 18) + v._avr_ldd_z(19) + v._avr_sts(state + 8, 19))
    out(v._avr_pop(31) + v._avr_pop(30))
    a.label("rx_remembered")
    out(v._avr_pop(18))
    a.rjmp("rx_native")
    a.label("rx_main")
    out(v._avr_cpi(22, 0xB9))
    # X3 Pro S HSS sends broadcast C0=1 *after* the directed E5.
    # Let the existing handler switch the profile without restoring
    # the preceding B9 energy. Only another B9 or an explicit change of
    # receive mode ends the directed assignment.
    a.brne("rx_manual")
    a.rcall("rx_restore")
    a.rjmp("rx_native")
    a.label("rx_manual")
    out(v._avr_cpi(22, 0xBC))
    a.brne("rx_native")
    out(v._avr_cpi(20, 101))
    a.brcs("rx_valid")
    if mask & OD:
        out(v._avr_cpi(20, 254))
        a.breq("rx_native")
    out(v._avr_sts(spec["power_spec"]["od11_flag"], 1) + v._avr_ldi(20, 255))
    a.rjmp("rx_native")
    a.label("rx_valid")
    if not mask & LOW:
        out(v._avr_cpi(20, 71))
        a.brcs("rx_native")
        out(v._avr_ldi(20, 70))
    a.label("rx_native")
    out(v._avr_jmp(original))


def _dial(a, ops, rom, spec, mask):
    """Share the board's step table, not the global OD state, for TX slots."""
    ps = spec["power_spec"]
    fe = spec["flash_ext"]
    state = settings(spec)
    unit = 8 if ps["is_8ev"] else 6
    table = (
        bytes((i * unit // 3) | (128 if i % 3 == 0 else 0) for i in range(31)) + b"\0"
    )
    lut = rom.index(table, 0, 0x10000)
    out = a.emit
    first_group = int(fe["gr_1based"])
    count = 3 if first_group else 5
    for key in ("up", "dn"):
        prior = ps["dial_" + key]
        group = prior["gr_ram"]
        start = prior["start"]
        site = fe["master_dial_" + key]["addr"]
        if rom[site : site + 2] != v._avr_rjmp(site, start) or rom[
            start : start + 4
        ] != v._avr_lds(24, group):
            raise ValueError("Unknown G1 dial entry")
        ops[start] = v._avr_jmp(a.pc)
        out(
            v._avr_lds(24, group)
            + v._avr_lds(25, fe["wireless_ram"])
            + v._avr_cpi(25, 3)
        )
        a.brne("local_" + key)
        out(v._avr_cpi(24, first_group))
        a.brcs("local_" + key)
        out(v._avr_cpi(24, first_group + count))
        a.brcs("external_" + key)
        a.label("local_" + key)
        out(v._avr_jmp(start + 4))
        a.label("external_" + key)
        out(position(26, ps["pwr_arr"], 24) + v._avr_ld_x(18))
        out(v._avr_cpi(18, unit * 10 + 1))
        a.brcs("valid_" + key)
        out(v._avr_jmp(prior["exit"]))
        a.label("valid_" + key)
        out(v._avr_sts(state + 1, 1))
        out(position(30, state + 2, 24) + v._avr_ldd_z(18) + v._avr_sts(state + 10, 18))
        a.rjmp("select_" + key)
        finish = a.pc
        out(v._avr_lds(24, group) + position(30, state + 2, 24))
        out(v._avr_lds(18, state + 10) + v._avr_lds(19, state))
        out(v._avr_sbrs(19, 3) + v._avr_ldi(18, 0))
        out(v._avr_st_z(18) + v._avr_jmp(prior["exit"]))
        external = {
            **ps,
            "od11_flag": state + 10,
            "dial_" + key: {**prior, "exit": finish},
        }
        a.label("select_" + key)
        if mask & LOW:
            out(v._avr_lds(24, state) + v._avr_sbrs(24, 2))
            a.rjmp("base_" + key)
            out(
                v._build_dial_handler(
                    key == "dn", external, a.pc, lut, True, bool(mask & OD)
                )
            )
        a.label("base_" + key)
        out(
            v._build_dial_handler(
                key == "dn", external, a.pc, lut, False, bool(mask & OD)
            )
        )


def _transmit(a, ops, rom, spec, mask):
    ps = spec["power_spec"]
    fe = spec["flash_ext"]
    state = settings(spec)
    d = spec["id"]
    tx = ev.TX[d]
    out = a.emit
    gate = branch(rom, tx.entry)
    stock = rom.index(ev._original(tx), gate, gate + 80)
    ops[tx.entry] = v._avr_jmp(a.pc)
    out(v._avr_cpi(22, 0xB9))
    a.brne("tx_manual")
    out(v._avr_lds(25, state) + v._avr_sbrc(25, 0))
    a.rjmp("send")
    out(v._avr_jmp(stock))
    a.label("tx_manual")
    out(v._avr_cpi(22, 0xBC))
    a.breq("tx_group")
    out(v._avr_cpi(22, 0xBD))
    a.brne("send")
    out(v._avr_cpi(20, 254))
    a.breq("disable")
    a.rjmp("range")
    a.label("tx_group")
    # The local and RX driver may be using OD. A local full-power marker
    # encoded by a shared serializer must never affect another group.
    out(v._avr_cpi(20, 254))
    a.brne("check_zero")
    out(v._avr_lds(25, ps["od11_flag"]) + v._avr_cpi(25, 1))
    a.brne("check_od")
    out(v._avr_ldi(20, 0))
    a.label("check_zero")
    out(v._avr_and(20, 20))
    a.brne("range")
    out(v._avr_cpi(24, 3 if fe["gr_1based"] else 5))
    a.brcc("send")
    out(
        v._avr_push(30)
        + v._avr_push(31)
        + position(30, state + 2 + int(fe["gr_1based"]), 24)
    )
    out(v._avr_ldd_z(25) + v._avr_pop(31) + v._avr_pop(30) + v._avr_cpi(25, 1))
    a.brne("send")
    out(v._avr_ldi(20, 254))
    a.label("check_od")
    if mask & OD:
        out(v._avr_lds(25, state) + v._avr_sbrc(25, 3))
        a.rjmp("send")
    out(v._avr_ldi(25, OD))
    a.rjmp("hold")
    a.label("range")
    out(v._avr_cpi(20, 71))
    a.brcs("send")
    out(v._avr_cpi(20, 101))
    a.brcc("disable")
    if mask & LOW:
        out(v._avr_lds(25, state) + v._avr_sbrc(25, 2))
        a.rjmp("send")
    out(v._avr_ldi(25, LOW))
    a.label("hold")
    out(
        v._avr_push(24)
        + v._avr_lds(24, state + 1)
        + v._avr_or(25, 24)
        + v._avr_sts(state + 1, 25)
        + v._avr_pop(24)
    )
    a.label("disable")
    out(v._avr_ldi(20, 255))
    a.label("send")
    out(v._avr_jmp(gate))
    # Keep malformed UI codes from becoming a valid 1/128 in the
    # shared EEPROM/RF encoder. OFF and real power codes retain their path.
    encoder = ps["enc_eep"]["start"]
    tail = v._avr_ldi(24, 70) + bytes.fromhex("f9cf")
    invalid = rom.index(tail, encoder, encoder + 88)
    ops[invalid] = v._avr_ldi(24, 255)


# Calls to small_pwr_disp that read the manual group array. Omit Multi,
# optical and local-only fields. The four bytes at call-8 are either a
# direct load or SBCI+LD after indexing the array with a group number.
DISPLAY = {
    "ad360iic": (0x43F4, 0x4406, 0x4450, 0x4462, 0x4474, 0x44A6, 0x467C, 0x4E3C),
    "ad360iin": (0x4382, 0x46DA),
    "v860iic": (0x4F7A, 0x4F8C, 0x4FD6, 0x4FE8, 0x4FFA, 0x502C, 0x51D4, 0x59B4),
    "tt685c": (0x4EFE, 0x4F10, 0x4F5A, 0x4F6C, 0x4F7E, 0x4FB0, 0x5158, 0x5938),
    "v860iin": (0x51AC, 0x5500),
    "tt685n": (0x5130, 0x5484),
    "v860iis": (0x53E2, 0x5A06),
    "tt685s": (0x5330, 0x5954),
    "v860iif": (0x5654, 0x5C62),
    "tt685f": (0x55A2, 0x5BB0),
    "v860iio": (0x5372, 0x5980),
    "tt685o": (0x52BE, 0x58CC),
}


def _small_display(a, ops, rom, spec, mask):
    if not mask & OD:
        return
    e = spec["flash_ext"]
    ps = spec["power_spec"]
    state = settings(spec)
    out = a.emit
    # A one-use selector overrides only the small display call. Local
    # output, HSS and the EEPROM format keep using the native state.
    power = ps["pwr_arr"]
    hi = v._avr_neg16(power)[1]
    direct = {v._avr_lds(20, power + i): i for i in range(5)}
    indexed = {
        v._avr_sbci(31, hi) + v._avr_ldd_z(20): 30,
        v._avr_sbci(29, hi) + v._avr_ldd_y(20): 28,
    }
    entries = {}
    for call in DISPLAY[spec["id"]]:
        site = call - 8
        if rom[call : call + 4] != v._avr_call(e["spd_fn"]) and rom[
            call : call + 2
        ] != v._avr_rcall(call, e["spd_fn"]):
            raise ValueError("Unknown AVR power display call")
        old = rom[site : site + 4]
        if old not in entries:
            entries[old] = a.pc
            out(old + v._avr_push(25))
            if old in direct:
                out(v._avr_ldi(25, direct[old]))
            elif old in indexed:
                out(v._avr_mov(25, indexed[old]) + v._avr_subi(25, power & 255))
            else:
                raise ValueError("Unknown AVR group display load")
            a.rjmp("display_request")
        ops[site] = v._avr_call(entries[old])
    a.label("display_request")
    out(v._avr_sts(state + 11, 1) + v._avr_and(20, 20))
    a.brne("display_return")
    out(v._avr_push(24) + v._avr_lds(24, e["wireless_ram"]) + v._avr_cpi(24, 3))
    a.brne("display_local")
    if e["gr_1based"]:
        out(v._avr_cpi(25, 1))
        a.brcs("display_local")
    out(v._avr_cpi(25, 4 if e["gr_1based"] else 5))
    a.brcc("display_local")
    out(v._avr_push(30) + v._avr_push(31) + position(30, state + 2, 25))
    out(v._avr_ldd_z(24) + v._avr_inc(24) + v._avr_sts(state + 11, 24))
    out(v._avr_pop(31) + v._avr_pop(30))
    a.label("display_local")
    out(v._avr_pop(24))
    a.label("display_return")
    out(v._avr_pop(25) + v._avr_ret())
    spd = e["spd_body_start"] + 52
    old = v._avr_lds(24, ps["od11_flag"])
    if rom[spd : spd + 4] != old:
        raise ValueError("Unknown AVR OD indicator")
    ops[spd] = v._avr_call(a.pc)
    out(v._avr_lds(24, state + 11) + v._avr_and(24, 24))
    a.breq("native_od")
    out(v._avr_sts(state + 11, 1) + v._avr_dec(24) + v._avr_ret())
    a.label("native_od")
    out(old + v._avr_ret())


def program(spec, rom, mask):
    e = spec["flash_ext"]
    state = settings(spec)
    a = v._AvrAsm(len(rom))
    ops = {}
    persistence(a, ops, rom, e, state)
    _menu(a, ops, rom, spec, mask)
    site = e["rf_match"] + (10 if spec["id"][-1] in "sof" else 8)
    receiver(a, ops, rom, spec, mask, site, state)
    _transmit(a, ops, rom, spec, mask)
    _dial(a, ops, rom, spec, mask)
    _small_display(a, ops, rom, spec, mask)
    return a.link(), ops


def apply(spec, device, data, key, options):
    opts = normalize_options(device, options)
    base, report = v.apply_spec(spec, device, data, key, options=opts)
    mask = options_byte(opts)
    out = container.install(
        base, SIZE, LIMIT, mask, lambda rom: program(spec, rom, mask), report
    )
    return out, report


def verify(spec, device, data, key, options):
    if len(data) == spec["fri_size"]:
        return v.verify_spec(spec, device, data, key, options=options)
    try:
        base, mask = container.restore(data, SIZE)
        opts = normalize_options(device, detect(mask) | dict(options or {}))
        if (
            mask != options_byte(opts)
            or container.install(
                base, SIZE, LIMIT, mask, lambda rom: program(spec, rom, mask)
            )
            != data
        ):
            raise ValueError("AVR settings image mismatch")
    except (ValueError, IndexError, AssertionError, struct.error) as exc:
        return [(False, str(exc))]
    return v.verify_spec(spec, device, base, key, options=opts) + [
        (True, "G1 Fn settings and independent TX/RX / LOW / OD")
    ]
