"""Independent controls on V860II-N V2.0. The G1 version uses a different MCU."""

from __future__ import annotations

import struct

import common

from families import cm0_flash as family
from families import g3_panel_code as asm

F = 0x08000000
RAM = 0x200000F0
LIMIT = 0x0801F000  # First settings bank. Firmware and records never share a page.
SIZE = ((len(asm.CODE) + 8 + 31) // 32) * 32
# Check the output of the preceding patch, not just the input. The last
# two calls only exist in a build with extended manual steps.
HOOKS = {
    "render": (0x43AE, "00990822"),
    "dec": (0x516C, "0af0acf8"),
    "inc": (0xBD3E, "03f0c8fa"),
    "save": (0x4ED0, "0af00afa"),
    "load": (0xE910, "00f0effc"),
    "reset": (0x3012, "0cf079f9"),
    "clear": (0xCBDA, "02f09cfb"),
    "wire": (0xE5C4, "03f0eefd"),
    "receive": (0xF36E, "f7f7d7fa"),
    "dim": (0x5272, "09f0d8ff"),
    "bright": (0xBE32, "03f006fa"),
}


def flags(opts):
    return (4 if opts["unlock_1024"] else 0) | (
        8 + int(opts["tx_id"]) if opts["anti_replay"] else 0
    )


def detect(mask):
    return {
        "unlock_1024": bool(mask & 4),
        "anti_replay": bool(mask & 8),
        "tx_id": str(mask & 3),
    }


def ops(start, mask):
    low = bool(mask & 4)
    for name, (offset, old) in HOOKS.items():
        if name in ("dim", "bright") and not low:
            continue
        addr = F + offset
        yield addr, bytes.fromhex(old), family.t_bl(addr, start + asm.OFFSETS[name])
    for addr in (0x5196, 0xBD68):
        yield F + addr, b"\x0a", bytes((13 if low else 12,))


def install(spec, data, mask, report=None):
    start = spec.base + spec.image_size
    if len(data) != spec.image_size or start % 4 or start + SIZE > LIMIT:
        raise ValueError("G3 panel outside the application area")
    out = bytearray(data)
    for addr, old, new in ops(start, mask):
        i = addr - spec.base
        if out[i : i + len(old)] != old:
            raise ValueError(f"V860II-N G3 panel conflict at {addr:#x}")
        out[i : i + len(new)] = new
        if report is not None:
            report.append(
                {
                    "addr": addr,
                    "offset": i,
                    "before": old.hex(),
                    "after": new.hex(),
                    "desc": "G3 C.Fn / TX / RX",
                }
            )
    code = bytearray(asm.CODE)
    code[asm.OFFSETS["compiled"]] = 3 | (mask & 4)
    out.extend(code.ljust(SIZE - 8, b"\xff"))
    out.extend(struct.pack("<6sBB", b"PG3V02", mask, mask ^ 255))
    if report is not None:
        report.append(
            {
                "addr": start,
                "offset": len(data),
                "before": "",
                "after": f"{SIZE} B",
                "desc": "G3 C.Fn TX STD/LIN, RX AUT/STD"
                + (", LOW" if mask & 4 else ""),
            }
        )
    return bytes(out)


def apply(spec, source, key, options):
    opts = common.normalize_options(spec.device, options)
    body, report = family.apply(spec, source, key, options=opts)
    return install(spec, body, flags(opts), report), report


def verify(spec, patched, key, options):
    if len(patched) != spec.image_size + SIZE:
        return [(False, "V860II-N G3 application length")]
    mask = patched[-2]
    opts = common.normalize_options(
        spec.device, detect(mask) if options is None else options
    )
    data = bytearray(patched[: spec.image_size])
    for addr, old, _ in ops(spec.base + len(data), mask):
        i = addr - spec.base
        data[i : i + len(old)] = old
    if flags(opts) != mask or install(spec, data, mask) != patched:
        return [(False, "V860II-N G3 panel or build settings changed")]
    return [(True, f"V860II-N G3 C.Fn TX/RX, {SIZE} B")] + family.verify(
        spec, bytes(data), key, options=opts
    )
