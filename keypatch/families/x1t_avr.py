"""X1T C/N/S runtime preferences. Preserve the existing GR offset, including ALL."""

from __future__ import annotations

import struct

from common import normalize_options

from families import avr_direct
from families import g1_fri as v
from families import panel_fri as image

SIZE = 896
LIMIT = 0x10000
# First free bytes beyond the existing board data and radio scratch.
STATE = {"x1tc": 0x2469, "x1tn": 0x277A, "x1ts": 0x22B3}


def menu(spec):
    return spec["x1t_ext"]["cfn_count_orig"] + 2


def jump(data, at):
    op, lo = struct.unpack_from("<HH", data, at)
    if op != 0x940C:
        raise ValueError(f"Unexpected AVR jump at {at:#x}")
    return lo * 2


def _settings(a, ops, rom, spec):
    d = spec["id"]
    e = spec["x1t_ext"]
    state = STATE[d]
    first = menu(spec)
    emit = a.emit

    def hook(site):
        original = jump(rom, site)
        ops[site] = v._avr_jmp(a.pc)
        return original

    for name, op, i in (
        ("cfn_up_wrap", v._avr_cpi, first),
        ("cfn_dn_wrap", v._avr_ldi, first - 1),
    ):
        addr = e[name]
        if rom[addr : addr + 2] != op(24, i):
            raise ValueError("X1T Fn number changed")
        ops[addr] = op(24, i + 3)

    # Both directions enter the same handler with the direction in r25.
    original = hook(e["cfn_val_up"] + 2)
    if hook(e["cfn_val_dn"] + 2) != original:
        raise ValueError("Unpaired X1T edit handlers")
    emit(v._avr_lds(24, e["cfn_sel_ram"]) + v._avr_cpi(24, first))
    a.brcc("edit")
    emit(v._avr_jmp(original))
    a.label("edit")
    a.rcall("bit")
    emit(v._avr_lds(18, state) + v._avr_eor(18, 24) + v._avr_sts(state, 18))
    emit(v._avr_sts(state + 1, 1))
    emit(v._avr_and(25, 25))
    a.brne("decreased")
    emit(v._avr_jmp(e["cfn_val_up_exit"]))
    a.label("decreased")
    emit(v._avr_jmp(e["cfn_val_dn_exit"]))
    a.label("bit")
    emit(v._avr_subi(24, first) + v._avr_mov(18, 24) + v._avr_ldi(24, 1))
    a.label("bit_loop")
    emit(v._avr_and(18, 18))
    a.breq("ready")
    emit(v._avr_lsl(24) + v._avr_dec(18))
    a.rjmp("bit_loop")
    a.label("ready")
    emit(v._avr_ret())

    for ver in ("v1", "v2"):
        site = "cfn_disp_" + ver
        if site not in e:
            continue
        target = hook(e[site])
        emit(v._avr_cpi(30, first))
        a.brcc("draw_" + ver)
        emit(v._avr_jmp(target))
        a.label("draw_" + ver)
        emit(v._avr_mov(24, 30))
        a.rcall("bit")
        emit(v._avr_lds(18, state + 1) + v._avr_and(18, 24))
        a.brne("hold_" + ver)
        emit(v._avr_lds(18, state) + v._avr_and(18, 24))
        a.breq("clear_" + ver)
        emit(v._avr_ldi(24, 1) + v._avr_jmp(e[site + "_bool"]))
        a.label("clear_" + ver)
        emit(v._avr_ldi(24, 0) + v._avr_jmp(e[site + "_bool"]))
        a.label("hold_" + ver)
        if ver == "v1":
            emit(
                v._avr_ldi(28, 0x12)
                + v._avr_ldi(29, 14)
                + v._avr_jmp(e[site + "_draw"])
            )
        else:
            for position, char in ((8, 0x12), (10, 14)):
                emit(
                    v._avr_ldi(22, position)
                    + v._avr_ldi(24, char)
                    + v._avr_call(e["draw7_v2_fn"])
                )
            emit(v._avr_jmp(e[site + "_done"]))

    # Existing Page 1 offsets 0 and 1 stay with KEY and GR. Tag plus
    # complement at 2/3 defaults to zero across a torn write.
    def read(offset):
        emit(v._avr_ldi(22, offset) + v._avr_ldi(24, 1) + v._avr_call(e["ee_rd_fn"]))

    target = hook(e["ee_load_end"])
    emit(v._avr_sts(state, 1) + v._avr_sts(state + 1, 1) + v._avr_push(16))
    read(2)
    emit(v._avr_mov(16, 24) + v._avr_andi(24, 0xF8) + v._avr_cpi(24, 0xA0))
    a.brne("loaded")
    read(3)
    emit(v._avr_com(24) + v._avr_cp(24, 16))
    a.brne("loaded")
    emit(v._avr_andi(24, 7) + v._avr_sts(state, 24))
    a.label("loaded")
    emit(v._avr_pop(16) + v._avr_jmp(target))

    for name in ("ee_save_end", "ee_reset_end"):
        target = hook(e[name])
        if name == "ee_reset_end":
            emit(v._avr_sts(state, 1) + v._avr_sts(state + 1, 1))
        a.rcall("save")
        emit(v._avr_jmp(target))
    a.label("save")
    emit(
        v._avr_push(16)
        + v._avr_lds(16, state)
        + v._avr_andi(16, 7)
        + v._avr_ori(16, 0xA0)
    )
    for offset in (2, 3):
        read(offset)
        emit(v._avr_cp(24, 16))
        a.breq(f"same{offset}")
        emit(
            v._avr_mov(20, 16)
            + v._avr_ldi(22, offset)
            + v._avr_ldi(24, 1)
            + v._avr_call(e["ee_wr_fn"])
        )
        a.label(f"same{offset}")
        if offset == 2:
            emit(v._avr_com(16))
    emit(v._avr_pop(16) + v._avr_ret())


def _power(a, ops, rom, spec):
    e = spec["x1t_ext"]
    p = e["pwr_ext"]
    state = STATE[spec["id"]]
    entry = p["enc_sw_cave"]["start"] + 126
    normal = (56, 64, 80) if p["is_8ev"] else (42, 48, 60)
    lower, higher, extended = normal
    # Avoid the legacy invalid -> 1/128 conversion before the final gate.
    bad = p["enc_pwr"]["start"] + (44 if p["is_8ev"] else 30)
    if rom[bad : bad + 4] != v._avr_ldi(24, 70) + v._avr_ret():
        raise ValueError("Unknown X1T invalid power path")
    ops[bad] = v._avr_ldi(24, 255)
    down = entry + (52 if p["is_8ev"] else 38)
    if rom[entry : entry + 4] != v._avr_and(25, 25) + v._avr_brne(entry + 2, down):
        raise ValueError("Unexpected X1T power step")
    ops[entry] = v._avr_jmp(a.pc)
    emit = a.emit
    # Single and ALL call the same step. Only r24:r25 and Z are scratch.
    emit(v._avr_sts(state + 1, 1) + v._avr_lds(24, state))
    emit(v._avr_cpi(30, 254))
    a.breq("od_request")
    emit(v._avr_cpi(30, extended + 1))
    a.brcc("invalid")
    emit(v._avr_sbrc(24, 1))
    a.rjmp("direction")
    emit(v._avr_lds(31, spec["settings_base"] + 5) + v._avr_cpi(31, 1))
    a.breq("higher")
    emit(v._avr_ldi(31, lower))
    a.rjmp("test_limit")
    a.label("higher")
    emit(v._avr_ldi(31, higher))
    a.label("test_limit")
    emit(v._avr_cp(30, 31))
    a.brcs("direction")
    a.brne("minimum")
    emit(v._avr_and(25, 25))
    a.breq("direction")
    a.label("minimum")
    emit(v._avr_mov(24, 31))
    a.rjmp("same")
    a.label("invalid")
    emit(v._avr_ldi(24, 255))
    a.rjmp("same")
    a.label("direction")
    emit(v._avr_and(25, 25))
    a.brne("down")
    emit(v._avr_and(30, 30))
    a.brne("up")
    a.label("od_request")
    emit(v._avr_sbrs(24, 2))
    a.rjmp("full")
    emit(v._avr_and(25, 25))
    a.brne("down")
    a.label("up")
    emit(v._avr_jmp(entry + 4))
    a.label("down")
    emit(v._avr_jmp(down))
    a.label("full")
    emit(v._avr_ldi(24, 0))
    a.label("same")
    emit(v._avr_mov(25, 24) + v._avr_ret())


def _preflight(a, ops, rom, spec):
    """The stock ALL loops check every request before invoking a dial step."""
    d = spec["id"]
    state = STATE[d]
    emit = a.emit
    c = d == "x1tc"
    settings = spec["settings_base"]
    upper, indirect, lower, select = {
        "x1tc": (0x804A, 0x8254, None, ((0x8E08, 24), (0x8E70, 24), (0x8F1C, 20))),
        "x1tn": (0x8904, 0x8B5E, 0x9602, ((0x9836, 26),)),
        "x1ts": (0x5F4C, 0x6152, 0x6B24, ((0x6D38, 26),)),
    }[d]

    def check(site, raw):
        if rom[site : site + len(raw)] != raw:
            raise ValueError(f"Unknown X1T ALL guard at {site:#x}")

    def ceiling(reg, label):
        # The existing TST or CPSE treats zero as blocked. Preserve its
        # input except at the extra detent. R19 must survive the loop.
        emit(v._avr_cpi(reg, 254))
        a.breq(label)
        emit(v._avr_and(reg, reg))
        a.brne(label + "_return")
        emit(v._avr_push(19) + v._avr_lds(19, state) + v._avr_sbrc(19, 2))
        emit(v._avr_ldi(reg, 1))
        emit(v._avr_pop(19))
        a.rjmp(label + "_return")
        a.label(label)
        emit(v._avr_ldi(reg, 0))
        a.label(label + "_return")
        emit(v._avr_and(reg, reg) + v._avr_ret())

    if c:
        for k in range(3):
            old = v._avr_lds(24, 0x2305 + k)
            for site in (0x7F78 + 10 * k, 0x8146 + 10 * k):
                check(site, old + v._avr_and(24, 24))
                ops[site] = v._avr_call(a.pc)
            emit(old)
            a.rjmp("ceiling24")
    check(upper, v._avr_ld_x(24) + v._avr_and(24, 24))
    ops[upper] = v._avr_call(a.pc)
    emit(v._avr_ld_x(24))
    a.label("ceiling24")
    ceiling(24, "block24")
    old, reg = {
        "x1tc": ("bb4d2c91", 18),
        "x1tn": ("f84d9081", 25),
        "x1ts": ("fd4d8081", 24),
    }[d]
    check(indirect, bytes.fromhex(old))
    ops[indirect] = v._avr_call(a.pc)
    emit(bytes.fromhex(old))
    if reg == 24:
        a.rjmp("ceiling24")
    else:
        ceiling(reg, "block_alt")
    # Only relax the lower limit. Multi still uses its own upper guard.
    for site, reg in select:
        old = v._avr_lds(24, settings + 5)
        check(site, old + v._avr_cpi(24, 1))
        ops[site] = v._avr_jmp(a.pc)
        emit(v._avr_lds(24, state) + v._avr_sbrs(24, 1))
        a.rjmp(f"native{site}")
        emit(v._avr_ldi(reg, 80 if c else 60) + v._avr_jmp(site + 14))
        a.label(f"native{site}")
        emit(old + v._avr_jmp(site + 4))
    if lower:
        for site, limit in ((lower, 42), (lower + 8, 48)):
            check(site, v._avr_ld_x(24) + v._avr_cpi(24, limit))
            ops[site] = v._avr_call(a.pc)
            emit(v._avr_lds(24, state) + v._avr_sbrs(24, 1))
            a.rjmp(f"native{limit}")
            emit(v._avr_ld_x(24) + v._avr_cpi(24, 60) + v._avr_ret())
            a.label(f"native{limit}")
            emit(v._avr_ld_x(24) + v._avr_cpi(24, limit) + v._avr_ret())


def _transmit(a, ops, rom, spec):
    d = spec["id"]
    tx = avr_direct.TX[d]
    state = STATE[d]
    original = jump(rom, tx.entry)
    # A direct B9 can bypass conversion. The regular sender still owns
    # address mapping and preserves ALL. N/S have a paired CLI/SEI.
    stock = rom.index(avr_direct._original(tx), original, original + 64)
    if d != "x1tc":
        stock -= 2
        if rom[stock : stock + 2] != v._u16(0x94F8):
            raise ValueError("Unexpected X1T radio entry")
    ops[tx.entry] = v._avr_jmp(a.pc)
    emit = a.emit
    emit(v._avr_cpi(22, 0xB9))
    a.brne("manual")
    emit(v._avr_lds(25, spec["settings_base"] + 1) + v._avr_cpi(25, 1))
    a.breq("no_meter")
    emit(v._avr_lds(25, state) + v._avr_sbrs(25, 0))
    a.rjmp("standard")
    a.rjmp("send")
    a.label("no_meter")
    if d != "x1tc":
        emit(v._u16(0x9478))
    emit(v._avr_ret())
    a.label("standard")
    emit(v._avr_jmp(stock))
    a.label("manual")
    emit(v._avr_cpi(22, 0xBC))
    a.breq("request")
    emit(v._avr_cpi(22, 0xBD))
    a.brne("send")
    a.label("request")
    emit(v._avr_cpi(20, 71))
    a.brcs("send")
    emit(v._avr_cpi(20, 255))
    a.breq("send")
    emit(v._avr_cpi(20, 254))
    a.brne("limit")
    emit(v._avr_cpi(22, 0xBC))
    a.brne("off")
    emit(v._avr_lds(25, state) + v._avr_sbrc(25, 2))
    a.rjmp("send")
    emit(v._avr_ldi(25, 4))
    a.rjmp("hold")
    a.label("limit")
    emit(v._avr_cpi(20, 101))
    a.brcc("off")
    emit(v._avr_lds(25, state) + v._avr_sbrc(25, 1))
    a.rjmp("send")
    emit(v._avr_cpi(20, 81))
    a.brcc("too_low")
    emit(v._avr_lds(25, spec["settings_base"] + 5) + v._avr_cpi(25, 1))
    a.breq("send")
    a.label("too_low")
    emit(v._avr_ldi(25, 2))
    a.label("hold")
    emit(
        v._avr_push(24)
        + v._avr_lds(24, state + 1)
        + v._avr_or(25, 24)
        + v._avr_sts(state + 1, 25)
        + v._avr_pop(24)
    )
    a.label("off")
    emit(v._avr_ldi(20, 255))
    a.label("send")
    emit(v._avr_jmp(original))


def program(spec, rom):
    a = v._AvrAsm(len(rom))
    ops = {}
    for func in (_settings, _power, _preflight, _transmit):
        func(a, ops, rom, spec)
    return a.link(), ops


def _pack(options):
    return (
        int(options["anti_replay"])
        | (int(options["tx_id"]) if options["anti_replay"] else 0) << 1
    )


def apply(spec, device, data, key, options):
    opts = normalize_options(device, options)
    base, report = v.apply_spec(spec, device, data, key, options=opts)
    result = image.install(
        base, SIZE, LIMIT, _pack(opts), lambda b: program(spec, b), report
    )
    return result, report


def verify(spec, device, data, key, options):
    if len(data) == spec["fri_size"]:
        return v.verify_spec(spec, device, data, key, options=options)
    try:
        base, mask = image.restore(data, SIZE)
        opts = normalize_options(
            device,
            {"anti_replay": bool(mask & 1), "tx_id": str(mask >> 1)}
            | dict(options or {}),
        )
        if (
            mask != _pack(opts)
            or image.install(base, SIZE, LIMIT, mask, lambda b: program(spec, b))
            != data
        ):
            raise ValueError("X1T AVR overlay mismatch")
    except (ValueError, IndexError, AssertionError, struct.error) as exc:
        return [(False, str(exc))]
    return v.verify_spec(spec, device, base, key, options=opts) + [
        (True, "X1T TTL TX / LOW / OD")
    ]
