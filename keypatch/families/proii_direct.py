"""Direct EV on Pro II lights with separate normal and HSS TTL tables.

Both RF dispatchers check the group before these tails. Only a directed
E5 selects the linear scale. Each layout supplies the native energy load
and its bounded 101-entry table lookup, leaving head selection in ROM.
"""

from __future__ import annotations

import native_ttl_rx as nttl_rx

# Reserved, boot-cleared bytes following the four telemetry bytes.
# +4 is reserved for the Shoot setting on other M4 boards.
DIRECT_ACTIVE = 6
DIRECT_BRAND = 7

# (energy load, start of lookup) for normal and high-speed sync.
SITES = {
    "ad200proii_mask": ((0x0800CFCC, 0x0800D00C), (0x0800D0A8, 0x0800D0EE)),
    "ad300proii": ((0x0800D546, 0x0800D586), (0x0800D64A, 0x0800D690)),
    "ad400proii": ((0x0800F30C, 0x0800F34C), (0x0800F3FC, 0x0800F442)),
    "ad600proii": ((0x0800F19E, 0x0800F1DE), (0x0800F29C, 0x0800F2E6)),
}


# Each normal B4=2 case stores 10 through r4 after checking sync. Include
# both RF dispatchers. The native background selector writes the width
# used by the shutter ISR. Its ADC input and output are both halfwords.
# (mode, ADC, width, selector, ((entry, expected bytes), ...))
PREPARE = {
    "ad200proii_mask": (0x04, 0x46, 0x4E, 0x0800FD80,
                        ((0x08016B7C, "84f800e0"), (0x08017C06, "84f800e0"))),
    "ad300proii": (0x9E, 0xE2, 0xEC, 0x0800FC3C,
                   ((0x080175FC, "84f80080"), (0x08018E92, "84f80080"))),
    "ad400proii": (0x2C, 0x74, 0x7E, 0x08011AFC,
                   ((0x08018A9C, "84f80090"), (0x0801A368, "0a202070"))),
    "ad600proii": (0xA3, 0xEA, 0xF4, 0x08011930,
                   ((0x0801853A, "84f80090"), (0x08019DD8, "0a202070"))),
}


def emit_prepare(a, device):
    """Refresh the normal TTL width before an immediate D5, for B9 and E5."""
    mode, adc, width, poll, _ = PREPARE[device]
    a.label("ttl_prepare")
    a.movs(0, 10)
    a.strb_i(0, 4)
    a.ldr_lit(0, 0x20000000 + mode)
    a.ldrb_i(0, 0)
    a.lsls_i(0, 0, 30)
    a.bcc16("ne", "prepared")  # M and Multi keep their original paths
    a.ldr_lit(0, 0x20000000 + adc)
    if device == "ad400proii":
        # The boot routine populates the revision's table pointers.
        a.ldr_lit(1, 0x20000158 + 0x28)
        a.ldr_i(1, 1)
        a.cmp_i(1, 0)
        a.bcc16("eq", "disarm")
    a.ldrh_i(1, 0)
    a.cmp_i(1, 0)
    a.bcc("ne", poll)
    a.label("disarm")
    a.strh_i(1, 0, width - adc)
    a.strb_i(1, 4)
    a.label("prepared")
    a.bx_lr()


def emit(a, state, energy, profile, sites, *, drive=None):
    # These two tails run only after RF group filtering. Borrow profile 1
    # for the dispatch, remembering the real profile across repeated E5s.
    a.label("direct")
    a.push([4, 5])
    a.ldr_lit(4, state)
    a.ldr_lit(5, profile)
    a.ldrb_i(3, 4, DIRECT_ACTIVE)
    a.cmp_i(3, 0)
    a.bcc16("ne", "borrowed")
    a.ldrb_i(3, 5)
    a.strb_i(3, 4, DIRECT_BRAND)
    a.label("borrowed")
    a.movs(3, 1)
    a.strb_i(3, 4, DIRECT_ACTIVE)
    a.strb_i(3, 5)
    a.movs(1, nttl_rx.KEY_STOCK_TTL)
    a.b16("continue")

    a.label("standard")
    # A high-speed X3 burst ends with E5, C0=1, B4. This C0 selects
    # the sync path, and must not cancel the just-received energy.
    # Remember it for a subsequent B9, including an explicit profile 1.
    a.push([4, 5])
    a.ldr_lit(4, state)
    a.cmp_i(1, nttl_rx.KEY_STOCK_BRAND)
    a.bcc16("ne", "maybe_ttl")
    a.strb_i(2, 4, DIRECT_BRAND)
    a.cmp_i(2, 1)
    a.bcc16("eq", "continue")
    a.b16("clear")
    a.label("maybe_ttl")
    a.cmp_i(1, nttl_rx.KEY_STOCK_TTL)
    a.bcc16("ne", "continue")
    a.ldrb_i(3, 4, DIRECT_ACTIVE)
    a.cmp_i(3, 0)
    a.bcc16("eq", "continue")
    a.ldr_lit(5, profile)
    a.ldrb_i(3, 4, DIRECT_BRAND)
    a.strb_i(3, 5)
    a.label("clear")
    a.movs(3, 0)
    a.strb_i(3, 4, DIRECT_ACTIVE)
    a.label("continue")
    a.pop([4, 5])
    a.movs(3, 0)
    a.bx_lr()

    # The two native selectors add different camera offsets (up to +29)
    # to their raw input. E5 already includes compensation. Convert it
    # once, with the same rounding as TCM, then rejoin before head lookup.
    for name, (site, lookup) in zip(("normal", "hss"), sites, strict=True):
        a.label(name)
        # r1 holds the operating mode on some boards. Only r0 was
        # overwritten by the displaced load. LDR preserves the CMP flags.
        a.ldr_lit(0, state)
        a.ldrb_i(0, 0, DIRECT_ACTIVE)
        a.cmp_i(0, 0)
        a.ldr_lit(0, energy)
        a.ldrb_i(0, 0)
        a.bcc("eq", site + 4)
        a.push([1], lr=True)
        a.bl("convert")
        a.pop([1], lr=True)
        a.b(drive[name] if drive else lookup)

    emit_conversion(a, power_code=bool(drive))


def emit_conversion(a, *, power_code=False):
    """Decode E5 into a bounded table index or tenths below full power."""
    a.label("convert")
    a.cmp_i(0, 0xC0)
    a.raw(b"\x88\xbf")  # IT HI
    a.movs(0, 0xC0)
    floor = 0x58 if power_code else 0x70
    a.cmp_i(0, floor)
    a.raw(b"\x38\xbf")  # IT LO
    a.movs(0, floor)
    a.rsb_i(0, 0, 0xC0)
    a.movs(1, 10)
    a.muls(0, 1)
    a.adds_i(0, 4)
    a.lsrs_i(0, 0, 3)
    if not power_code:
        a.rsb_i(0, 0, 100)
    a.bx_lr()
