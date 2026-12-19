"""Direct EV adapters for the existing G1 AVR radio handlers.

All addresses are byte addresses. Call the existing A9 transmitter below
its entry stub so all messages use the configured radio and framing.
"""

from __future__ import annotations

from dataclasses import dataclass

from families import g1_fri as avr

# profile (C0), meter byte (B9). The B9 path still selects the active slot.
RX = {
    "ad600": (0x33B3, 0x2F13),
    "ad360iic": (0x39A6, 0x3176),
    "ad360iin": (0x388F, 0x3028),
    "v860iic": (0x3B5D, 0x3326),
    "v860iin": (0x38F8, 0x3088),
    "v860iis": (0x37B4, 0x2F2D),
    "v860iif": (0x38D3, 0x2FDE),
    "v860iio": (0x37C0, 0x2F29),
    "tt685c": (0x3B5E, 0x3327),
    "tt685n": (0x38F9, 0x3089),
    "tt685s": (0x35B2, 0x2D2D),
    "tt685f": (0x36D1, 0x2DDE),
    "tt685o": (0x35BE, 0x2D29),
    "x1rc_g1": (0x2328, 0x226F),
    "x1rn_g1": (0x2205, 0x213A),
    "x1rs_g1": (0x22F6, 0x2252),
}


@dataclass(frozen=True)
class Sender:
    entry: int  # ldi r25,A9 / sts buf,r25
    buf: int
    proto: int


TX = {
    "ad360iic": Sender(0xE580, 0x39DC, 0x10),
    "ad360iin": Sender(0xC884, 0x38D1, 0x30),
    "x1tc": Sender(0xA858, 0x2427, 0x10),
    "x1tn": Sender(0xB5E6, 0x273A, 0x30),
    "x1ts": Sender(0x7DF4, 0x2273, 0x20),
    "v860iic": Sender(0x105D6, 0x3B9C, 0x10),
    "v860iin": Sender(0xE884, 0x3942, 0x30),
    "v860iis": Sender(0xF430, 0x3801, 0x20),
    "v860iif": Sender(0x110DA, 0x3920, 0x40),
    "v860iio": Sender(0xFA04, 0x386E, 0x50),
    "tt685c": Sender(0x105FC, 0x3B9D, 0x10),
    "tt685n": Sender(0xE8A2, 0x3943, 0x30),
    "tt685s": Sender(0xEF6E, 0x35FF, 0x20),
    "tt685f": Sender(0x10C0A, 0x371E, 0x40),
    "tt685o": Sender(0xF508, 0x366C, 0x50),
}


def _match(base, profile):
    # Broadcast branches around this entire hook. For a wrong group,
    # neither the radio profile nor the energy byte may change.
    a = avr._AvrAsm(base)
    a.emit(avr._avr_andi(18, 15))
    a.emit(avr._avr_cp(24, 18))
    a.brne("done")
    a.emit(avr._avr_cpi(22, 0xE5))
    a.brne("done")
    a.emit(avr._avr_ldi(22, 0xB9))
    a.emit(avr._avr_ldi(19, 1))
    a.emit(avr._avr_sts(profile, 19))
    a.label("done")
    a.emit(avr._avr_ldi(19, 0))
    a.emit(avr._avr_ret())
    return a.link()


def group_code(spec, group, entry):
    offset = 9 if spec["id"] == "ad600" else 10
    return avr._avr_lds(18, group) + avr._avr_subi(18, 256 - offset) + avr._avr_call(entry)


def rx_code(spec, pool, *, in_sync=False):
    if in_sync:
        return spec["sync_fn"] + 4
    return pool.alloc_code(
        lambda addr: _match(addr, RX[spec["id"]][0]), "Direct EV 接收组号与 C0/B9"
    )


def _original(tx):
    return avr._avr_ldi(25, 0xA9) + avr._avr_sts(tx.buf, 25)


def _mode(spec, ar_on):
    if spec["id"] == "x1tn":
        # X1T-N sends group B9 before B3. Use the exact selector used by
        # the Normal/HSS calculation and the B3 emitter at 0xB834.
        return 0x262F
    return spec["ar_ext"]["sram_base"] + (49 if ar_on else 0)


def _convert(base, tx, mode, divide):
    # r24 holds the stock group B9. Shift before adding the bias in
    # sixteen bits. All numerators are positive, even for B9 == 0.
    a = avr._AvrAsm(base)
    if tx.proto == 0x10:
        a.emit(avr._avr_mov(20, 24))
        a.emit(avr._avr_ret())
        return a.link()

    def add_bias(value):
        lo, hi = avr._avr_neg16(value)
        a.emit(avr._avr_subi(24, lo))
        a.emit(avr._avr_sbci(25, hi))

    a.emit(avr._avr_lds(20, mode))
    if tx.proto == 0x30:
        # 12 units/EV. HSS B9 wraps at 0xFF.
        a.emit(avr._avr_cpi(20, 1))
        a.brne("unsigned")
        a.emit(avr._avr_subi(24, 128))
        a.label("unsigned")
        scale, denominator, offsets = 2, 3, (58, 68)
    else:
        scale, denominator = 4, 5
        offsets = {0x20: (23, 5), 0x40: (10, 0), 0x50: (7, 3)}[tx.proto]
    a.emit(avr._avr_ldi(25, 0))
    for _ in range(1 if scale == 2 else 2):
        a.emit(avr._avr_lsl(24))
        a.emit(avr._avr_rol(25))
    a.emit(avr._avr_cpi(20, 1))
    a.brne("normal")
    bias = 112 * denominator + denominator // 2
    add_bias(bias - offsets[1] * scale)
    a.rjmp("divide")
    a.label("normal")
    add_bias(bias - offsets[0] * scale)
    a.label("divide")
    a.emit(avr._avr_ldi(22, denominator))
    a.emit(avr._avr_ldi(23, 0))
    a.emit(avr._avr_call(divide))
    a.emit(avr._avr_mov(20, 22))
    a.emit(avr._avr_cpi(23, 0))
    a.breq("ok")
    a.emit(avr._avr_ldi(20, 255))
    a.label("ok")
    a.emit(avr._avr_ret())
    return a.link()


def _gate(base, device, mode, send):
    tx = TX[device]
    a = avr._AvrAsm(base)
    if device != "x1tn":
        a.emit(avr._avr_cpi(22, 0xB3))
        a.brne("check")
        a.emit(avr._avr_sts(mode, 20))
    a.label("check")
    a.emit(avr._avr_cpi(22, 0xB9))
    a.brne("stock")
    a.emit(avr._avr_cpi(24, 0x50))
    a.breq("stock")  # ALL must not overwrite the preflash mask
    if tx.proto in (0x20, 0x40, 0x50):
        a.emit(avr._avr_cpi(20, 0xFF))
        a.breq("stock")  # disabled group
    a.emit(avr._avr_push(24))
    a.emit(avr._avr_push(20))
    a.emit(avr._avr_ldi(24, 0x50))
    a.emit(avr._avr_ldi(22, 0xE0))
    a.emit(avr._avr_lds(20, mode))
    a.emit(avr._avr_andi(20, 1))
    a.emit(avr._avr_ori(20, tx.proto))
    a.emit(avr._avr_jmp(send))
    a.label("stock")
    if device in ("x1tn", "x1ts"):
        a.emit(avr._u16(0x94F8))  # original CLI paired with sender's SEI
    a.emit(_original(tx))
    a.emit(avr._avr_jmp(tx.entry + 6))
    return a.link(), a.labels["stock"]


def _send(base, stock, convert):
    # The existing sender may trash all call-clobbered registers.
    a = avr._AvrAsm(base)
    a.emit(avr._avr_call(stock))  # E0
    a.emit(avr._avr_pop(20))
    a.emit(avr._avr_pop(24))
    a.emit(avr._avr_push(24))
    a.emit(avr._avr_push(20))
    a.emit(avr._avr_ldi(22, 0xB9))
    a.emit(avr._avr_call(stock))
    a.emit(avr._avr_pop(24))
    a.emit(avr._avr_call(convert))
    a.emit(avr._avr_pop(24))
    a.emit(avr._avr_ldi(22, 0xE5))
    a.emit(avr._avr_jmp(stock))
    return a.link()


def _entry(tx, dest):
    return (tx.entry, _original(tx), avr._avr_jmp(dest) + avr._avr_nop(), "Direct EV 主控 E0/B9/E5")


def extend_switch(spec, ar_on, start, code, patches):
    """Reuse the unused tail of the X1T power switch after its last JMP."""
    device = spec["id"]
    tx = TX[device]
    mode = _mode(spec, ar_on)
    first = start + len(code)
    convert = _convert(first, tx, mode, spec["div_fn"])
    gate = first + len(convert)
    send = gate + len(_gate(gate, device, mode, 0)[0])
    header, stock = _gate(gate, device, mode, send)
    patches.append(_entry(tx, gate))
    return code + convert + header + _send(send, stock, first)


def _shared_sync(device, ar_on):
    return ar_on and device in ("v860iis", "tt685s")


def _version_slot(spec):
    # The S builds have only one contiguous 50-byte hole left. Place the
    # short send sequence after an explicit branch over the version padding.
    return spec["flash_ext"]["ver_addr"] + 26


def flash_tx(spec, ar_on, pool, patches):
    device = spec["id"]
    tx = TX[device]
    mode = _mode(spec, ar_on)
    convert = lambda a: _convert(a, tx, mode, spec["div_fn"])
    if _shared_sync(device, ar_on):
        conv = spec["sync_fn"] + 4
        send = _version_slot(spec)
        gate = pool.alloc_code(lambda a: _gate(a, device, mode, send)[0], "Direct EV 主控分派")
        _, stock = _gate(gate, device, mode, send)
        for i, (site, old, new, desc) in enumerate(patches):
            if site == send - 26:
                blob = _send(send, stock, conv)
                if new[24:] != bytes(len(new) - 24) or len(blob) > len(new) - 26:
                    raise ValueError(f"{device} unexpected version layout")
                jump = avr._avr_rjmp(site + 24, site + len(new))
                replacement = new[:24] + jump + blob
                patches[i] = site, old, replacement.ljust(len(new), b"\0"), desc + " + 线性发射"
                break
        else:
            raise ValueError("missing C.Fn version patch")
    else:
        # Absolute CALL/JMP lengths do not depend on allocation order.
        conv = pool.alloc_code(convert, "B9 到线性 EV 换算")

        def body(addr):
            header, stock = _gate(addr, device, mode, 0)
            code, _ = _gate(addr, device, mode, addr + len(header))
            return code + _send(addr + len(header), stock, conv)

        gate = pool.alloc_code(body, "Direct EV 主控发射")
    patches.append(_entry(tx, gate))


def sync_tail(spec):
    device = spec["id"]
    start = spec["sync_fn"] + 4
    if device in RX and spec.get("x1r_ext"):
        return _match(start, RX[device][0])
    if _shared_sync(device, True):
        return _convert(start, TX[device], _mode(spec, True), spec["div_fn"])
    return b""


def _test_rx(spec, image):
    dev = spec["id"]
    profile, energy = RX[dev]
    layout = spec.get("flash_ext") or spec["x1r_ext"]
    gr = layout.get("ext_gr_ram", layout.get("gr_addr"))
    entry = layout["rf_entry"] - {"x1rc_g1": 16, "x1rn_g1": 20, "x1rs_g1": 18}.get(dev, 4)
    cpu = avr.AvrEmu(image)
    sp = cpu.sp

    def receive(group, prop, value):
        cpu.regs[24], cpu.regs[22], cpu.regs[20] = group, prop, value
        return cpu.run(entry, max_insns=400) and cpu.sp == sp

    for i in range(16):
        cpu.sram[gr] = i + int(dev == "ad600")
        g = (i + 10) & 15
        if not (receive(0x50, 0xC0, 3) and receive(g, 0xB9, 0xA0)):
            return False
        if not all(receive(0x50, k, 31) for k in range(0xE0, 0xE6)):
            return False
        if not receive((g + 1) % 16, 0xE5, 0xAA):
            return False
        if (cpu.sram[profile], cpu.sram[energy]) != (3, 0xA0):
            return False
        for v in (0, 0x58, 0x70, 0xA0, 0xC0, 0xFF):
            if not receive(g, 0xE5, v) or (cpu.sram[profile], cpu.sram[energy]) != (1, v):
                return False
    return True


def _reference(proto, b9, hss):
    if proto == 0x10:
        return b9
    if proto == 0x30:
        delta = (b9 ^ 128) - 68 if hss else b9 - 58
        return 112 + (2 * delta + 1) // 3
    offset = {0x20: (23, 5), 0x40: (10, 0), 0x50: (7, 3)}[proto][hss]
    return min(255, 112 + (4 * (b9 - offset) + 2) // 5)


def _test_tx(spec, image):
    dev = spec["id"]
    tx = TX[dev]
    packets = []
    # Run the original group encoder and A9 packet writer. Stub only the
    # final handoff to the radio, including the two non-tail callers.
    site = tx.entry + (
        26 if dev.startswith(("tt685", "v860ii")) and tx.proto in (0x20, 0x40, 0x50) else 24
    )
    ins = int.from_bytes(image[site : site + 2], "little")
    if ins >> 12 not in (0xC, 0xD):
        return False
    off = ((ins & 0xFFF) ^ 0x800) - 0x800
    target = site + 2 + 2 * off

    def capture(cpu):
        packets.append(tuple(cpu.sram[tx.buf : tx.buf + 4]))
        for r in range(18, 28):
            cpu.regs[r] = 0xAD

    cpu = avr.AvrEmu(image, stubs={target: capture})
    sp = cpu.sp

    def send(group, prop, value):
        cpu.regs[24], cpu.regs[22], cpu.regs[20] = group, prop, value
        packets.clear()
        return cpu.run(tx.entry, max_insns=1500) and cpu.sp == sp

    for hss in (0, 1):
        if dev == "x1tn":
            cpu.sram[0x262F] = hss
        elif not send(0x50, 0xB3, hss) or packets != [(0xA9, 0x50, 0xB3, hss)]:
            return False
        for b9 in (0, 1, 23, 58, 64, 80, 100, 0x80, 0xA0, 0xC0, 0xE0, 0xFE, 0xFF):
            expected = [(0xA9, 11, 0xB9, b9)]
            if not (b9 == 255 and tx.proto in (0x20, 0x40, 0x50)):
                expected.insert(0, (0xA9, 0x50, 0xE0, tx.proto | hss))
                expected.append((0xA9, 11, 0xE5, _reference(tx.proto, b9, hss)))
            if not send(1, 0xB9, b9) or packets != expected:
                return False
    return (
        send(0x50, 0xB9, 0x88)
        and packets == [(0xA9, 0x50, 0xB9, 0x88)]
        and send(1, 0xBC, 100)
        and packets == [(0xA9, 11, 0xBC, 100)]
    )


def verify(spec, image, opts):
    checks = []
    if spec["id"] in RX:
        checks.append(
            (_test_rx(spec, image), "AVR Direct EV 从属接收，16 组过滤、广播掩码与标准协议")
        )
    if spec["id"] in TX:
        checks.append((_test_tx(spec, image), "AVR Direct EV 主控，普通/HSS、饱和、广播与 M 透传"))
    return checks
