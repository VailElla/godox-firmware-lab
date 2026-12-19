"""G1 HSS M lookups for TT685 / V860II, with the stock thermal index.

Each site used to run power-to-index, then fetch one of 22 timer pairs.
The extended values all map to index zero. Save the original setting across
that call, adjust the compare byte only and keep the period and all later
timer clamps. Reuse space from repeated lookups within the same function.
"""

from __future__ import annotations

from dataclasses import dataclass

from families import g1_fri as avr


@dataclass(frozen=True)
class Layout:
    table: int
    bank: int
    out: int
    calls: tuple[int, ...]  # first two join at the same lookup


_DEVICES = {
    "v860iic": Layout(
        0x2D19, 0x332F, 0x3B2B, (0x8B4A, 0x8B52, 0x8D36, 0x8EC8, 0x9056, 0x91E4, 0x9372)
    ),
    "v860iin": Layout(
        0x2A65, 0x309A, 0x38C1, (0x78B8, 0x78C0, 0x7A58, 0x7BA6, 0x7D0A, 0x7E62, 0x7FC8)
    ),
    "v860iis": Layout(
        0x2AA7, 0x2F40, 0x3776, (0x7F0E, 0x7F18, 0x80F8, 0x8250, 0x83C6, 0x852A, 0x868E)
    ),
    "v860iif": Layout(
        0x2B31, 0x2FF2, 0x3862, (0x8160, 0x816A, 0x82DC, 0x8434, 0x85AA, 0x870E, 0x8872)
    ),
    "v860iio": Layout(
        0x2ACB, 0x2F3C, 0x3782, (0x7E3E, 0x7E48, 0x7FBA, 0x8112, 0x8288, 0x83EC, 0x8550)
    ),
    "tt685c": Layout(
        0x2D19, 0x3330, 0x3B2C, (0x8AE6, 0x8AEE, 0x8CD2, 0x8E64, 0x8FF2, 0x9180, 0x930E)
    ),
    "tt685n": Layout(
        0x2A65, 0x309B, 0x38C2, (0x7854, 0x785C, 0x79F4, 0x7B42, 0x7CA6, 0x7DFE, 0x7F64)
    ),
    "tt685s": Layout(0x29DD, 0, 0, (0x7D0C, 0x7D16, 0x7EF6, 0x805E, 0x81C2, 0x8326)),
    "tt685f": Layout(0x2A67, 0, 0, (0x7F4E, 0x7F58, 0x80CA, 0x8232, 0x8396, 0x84FA)),
    "tt685o": Layout(0x2A01, 0, 0, (0x7C38, 0x7C42, 0x7DB4, 0x7F1C, 0x8080, 0x81E4)),
}


def _index_call(ps, pc):
    target = ps["p2i_addr"]
    if -4096 <= target - (pc + 2) <= 4094:
        return avr._avr_rcall(pc, target)
    return avr._avr_call(target)


def _address(table):
    return (
        avr._avr_ldi(31, 0)
        + avr._avr_add(30, 30)
        + avr._avr_adc(31, 31)
        + avr._avr_subi(30, -table & 255)
        + avr._avr_sbci(31, (-table >> 8) & 255)
    )


def _sites(model, ps, layout):
    idx = ps["idx_ram"]
    load = avr._avr_lds(30, idx)
    pair = avr._avr_ldd_z(24) + avr._avr_ldd_z(25, 1)
    first = load + _address(layout.table) + pair
    for i, call in enumerate(layout.calls[1:]):
        pc = call + len(_index_call(ps, call))
        if model.endswith(("c", "n")) or (layout.bank and i == 2):
            store = avr._avr_sts(layout.out, 24) + avr._avr_sts(layout.out + 1, 25)
            select = avr._avr_lds(24, layout.bank) + avr._avr_cpi(24, 1)
            second = load + _address(layout.table + 44) + pair
            original = (
                select
                + avr._avr_brne(pc + 6, pc + 36)
                + first
                + store
                + avr._avr_rjmp(pc + 34, pc + 62)
                + second
                + store
            )
            yield pc, original, "dual"
        elif i < len(layout.calls) - 3:
            original = (
                avr._avr_lds(24, idx)
                + avr._avr_cpi(24, 22)
                + avr._avr_brcs(pc + 6, pc + 14)
                + avr._avr_ldi(24, 21)
                + avr._avr_sts(idx, 24)
                + avr._avr_lds(24, idx)
                + avr._avr_mov(30, 24)
                + _address(layout.table)
                + avr._avr_ldd_z(18)
                + avr._avr_ldd_z(19, 1)
            )
            yield pc, original, "indexed"
        else:
            yield pc, first, "single"


def _adjust(pc, ps):
    # r25 contains the UI value (6 or 8 units / stop). No change for
    # native levels or OFF. At 1/1024 the lower bank reaches 36 - 18 = 18.
    a = avr._AvrAsm(pc)
    a.emit(avr._avr_subi(25, ps["oem_max_pwr"]))
    a.emit(avr._avr_cpi(25, 25 if ps["is_8ev"] else 19))
    a.brcc("end")
    if ps["is_8ev"]:
        a.emit(avr._avr_mov(18, 25))
        a.emit(avr._avr_lsr(18))
        a.emit(avr._avr_lsr(18))
        a.emit(avr._avr_sub(25, 18))
    a.emit(avr._avr_sub(24, 25))
    a.label("end")
    a.emit(avr._avr_ldd_z(25, 1))
    a.emit(avr._avr_ret())
    return a.link()


def patches(spec):
    model = spec["id"]
    if model not in _DEVICES:
        return
    ps, layout = spec["power_spec"], _DEVICES[model]
    sites = list(_sites(model, ps, layout))
    # Skip helpers placed after each in-line return branch. Each slot is
    # local to these M paths. No persistent state or interrupt-time flag.
    first, adjust, wrapper = (pc + (26 if kind == "dual" else 10) for pc, _, kind in sites[:3])
    second = wrapper + 10

    def lookup(pc, table):
        code = (
            avr._avr_mov(25, 31)
            + avr._avr_lds(30, ps["idx_ram"])
            + _address(table)
            + avr._avr_ldd_z(24)
        )
        return code + avr._avr_rjmp(pc + len(code), adjust)

    save = avr._avr_push(24) + avr._avr_call(ps["p2i_addr"]) + avr._avr_pop(31) + avr._avr_ret()
    for call in layout.calls:
        old = _index_call(ps, call)
        new = avr._avr_rcall(call, wrapper).ljust(len(old), b"\x00")
        yield call, old, new, "HSS M: retain original UI level across power conversion"

    for i, (pc, old, kind) in enumerate(sites):
        if kind == "dual":
            # Use the original board selector, then return the packed pair
            # in the same SRAM slot used by the common PWM driver.
            code = old[:6] + avr._avr_brne(pc + 6, pc + 14)
            code += avr._avr_rcall(pc + 8, first) + avr._avr_rjmp(pc + 10, pc + 16)
            code += b"\x00\x00" + avr._avr_rcall(pc + 14, second) + old[-8:]
        else:
            code = avr._avr_rcall(pc, first)
            if kind == "indexed":
                code += avr._avr_movw(18, 24) + avr._avr_lds(24, ps["idx_ram"])
        code += avr._avr_rjmp(pc + len(code), pc + len(old))
        if i < 3:
            start = (first, adjust, wrapper)[i]
            if i == 0:
                body = lookup(start, layout.table)
            elif i == 1:
                body = _adjust(start, ps)
            else:
                body = save
                if layout.bank:
                    body += lookup(start + len(save), layout.table + 44)
            assert start == pc + len(code)
            code += body
        assert len(code) <= len(old)
        yield (
            pc,
            old,
            code.ljust(len(old), b"\x00"),
            "HSS M: bounded extended compare and stock period",
        )


def verify(spec, payload):
    model = spec["id"]
    if model not in _DEVICES:
        return []
    ps, layout = spec["power_spec"], _DEVICES[model]
    sites = list(_sites(model, ps, layout))
    ok = True
    for i, entry in enumerate(layout.calls):
        pc, old, kind = sites[max(0, i - 1)]
        end = pc + len(old)
        for bank in range(2 if kind == "dual" else 1):
            mu = avr.AvrEmu(payload, stubs={end: lambda e: "stop"})
            mu.load_data_section(ps["df"])
            table = layout.table + 44 * bank
            base = int.from_bytes(mu.sram[table : table + 2], "little")
            ok &= base == (0x3224 if bank else 0x3227)
            for step in (*range(31), 0xFF):
                ui = (step * 8 // 3 if ps["is_8ev"] else 2 * step) if step < 31 else 255
                idx = max(0, 21 - step)
                ptr = table + 2 * idx
                expected = int.from_bytes(mu.sram[ptr : ptr + 2], "little")
                if 21 < step <= 30:
                    expected -= 2 * (step - 21)
                mu.regs[24] = ui
                if layout.bank:
                    mu.sram[layout.bank] = 1 - bank
                before = mu.sp
                ok &= mu.run(entry, max_insns=120) and mu.sp == before
                got = mu._get16(18 if kind == "indexed" else 24)
                if kind == "dual":
                    got = int.from_bytes(mu.sram[layout.out : layout.out + 2], "little")
                ok &= got == expected and mu.sram[ps["idx_ram"]] == idx
                if kind == "indexed":
                    ok &= mu.regs[24] == idx
    return [(ok, "HSS M: local/RX/board lookups, 31 levels + OFF, independent thermal index")]
