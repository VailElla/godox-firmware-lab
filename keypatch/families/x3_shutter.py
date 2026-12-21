"""X3 main flash handshake for the S, N, F, O and L dual-MCU layouts.

BA carries the sync mode but no B6 one-byte preload request. A group E5
selects the linear (C0=1) decoder, which waits for the full D5 19 command.
Manual groups receive no E5, so explicitly select that same radio profile
before arming HSS. Both main-frame handlers use the SHOOT menu selection.
"""

from __future__ import annotations

import dataclasses

import x3_brand_ttl as ttl

from families import shoot_x3, x3_controls, x3_program, x3_scan
from families import x3_family as x3


def _sony_aux(a, resume):
    """MI sync 08 is ambiguous. Mirror the hot shoe's auxiliary checks."""
    ttl._ldrb_w_hi(a, 2, 11, 1)
    a.cmp_imm(2, 8)
    a.bne("done")
    ttl._ldrb_w_hi(a, 3, 11, 17)
    a.cmp_imm(3, 1)
    a.bne("done")
    ttl._ldrb_w_hi(a, 3, 11, 19)
    a.cmp_imm(3, 1)
    a.beq("hss")
    a.cmp_imm(3, 0)
    a.bne("done")
    ttl._ldrb_w_hi(a, 3, 11, 20)
    a.cmp_imm(3, 0x3C)
    a.beq("done")
    a.label("hss")
    a.movs(2, 0x1A)
    a.label("done")
    a.b_w(resume)


def _patches(spec):
    """Validate the generated BA tail against its symbols, including both BLs."""
    code, layout = ttl.build_main_brand_ttl_injection(spec)
    base = ttl.BTTL_INJ_BASE
    start = layout["hook_brand_tcm"] - 36
    helper = x3._decode_bl(dataclasses.replace(spec, base=base), code, start + 6)
    if helper is None or not base <= helper < layout["brand_rx_ba"]:
        raise ValueError("X3 BA send helper changed")
    # The active emitter can carry either version of the MI sync decoder.
    # No code is searched for or replaced in the stock firmware.
    old = x3._Asm(start)
    old.movs(0, 0x50)
    old.movs(1, 0xB4)
    old.movs(2, 2)
    old.bl(helper)
    old.cmp_imm(6, 1)
    old.bne("done")
    x3._emit_addr(old, 1, spec.prearm_flag_ram)
    old.movs(0, 0x28)
    old.strb_imm(0, 1)
    old.bl(spec.hotshoe_prearm)
    old.label("done")
    before = old.build()
    if code[start - base : start - base + len(before)] != before:
        raise ValueError("X3 BA preload layout changed")

    # Reuse the TX+delay helper and return to the original SPI epilogue.
    # B3 and sl_hss retain their HSS value for the shutter interrupt.
    ext = x3._Asm(base + len(code))
    tail = x3._Asm(start)
    x3._emit_addr(tail, 1, spec.prearm_flag_ram)
    tail.movs(0, 0)
    tail.strb_imm(0, 1)
    tail.cmp_imm(6, 1)
    tail.bne("arm")
    tail.bl(ext.here())
    tail.label("arm")
    tail.movs(0, 0x50)
    tail.movs(1, 0xB4)
    tail.movs(2, 2)
    tail.bl(helper)
    ext.movs(0, 0x50)
    ext.movs(1, 0xC0)
    ext.movs(2, 1)
    ext.b_w(helper)
    after = tail.build()
    if len(after) != len(before):
        raise ValueError("X3 BA shutter size changed")
    yield start, before, after, "Direct EV HSS D5 19"

    if spec.device_id == "x3s":
        sync = layout["brand_rx_ba"] + 40
        prev = code[sync - base : sync - base + 12]
        if prev[:10] != bytes.fromhex("9bf80120 0026 2024 3d25"):
            raise ValueError("X3-S BA sync layout changed")
        if prev[10:] == bytes.fromhex("1a2a"):
            branch = x3._Asm(sync)
            branch.b_w(ext.here())
            _sony_aux(ext, sync + 4)
            yield sync, prev[:4], branch.build(), "MI sync 08"
        elif prev[10:] != bytes.fromhex("082a"):
            raise ValueError("unknown X3-S sync decoder")
    # B3 is followed by STRB.W of the sync flag. Both supported BA
    # layouts generate this pair once. Preserve the store and call the
    # same preparation routine as B6, before sending group E5 values.
    lo, hi = layout["brand_rx_ba"] - base, start - base
    args = bytes.fromhex("5020 b321 3246")
    if code.count(args, lo, hi) != 1:
        raise ValueError("X3 BA B3 argument layout changed")
    at = base + code.index(args, lo, hi) + len(args)
    store = bytes((0x8A, 0xF8, ttl.X3_BRAND_SPECS[spec.device_id]["main"]["sl_hss"], 0x60))
    seq = x3._Asm(at)
    seq.bl(helper)
    seq.emit(store)
    if code[at - base : at - base + 8] != seq.build():
        raise ValueError("X3 BA B3 store layout changed")
    branch = x3._Asm(at + 4)
    branch.bl(ext.here())
    ext.emit(store)
    ext.b_w(shoot_x3.X3)
    yield at + 4, store, branch.build(), "Direct EV All-Shoot"
    extra = ext.build()
    if len(code) + len(extra) > ttl.BTTL_INJ_SIZE:
        raise ValueError("X3 BA extension exceeds slot")
    yield ext.base, b"\xff" * len(extra), extra, "Direct EV radio profile"


def apply(spec, data, key, options):
    image, log = x3.apply(spec, data, key, options=options)
    out = bytearray(image)
    changes = shoot_x3.regions(spec) + x3_scan.regions(spec)
    if ttl.detect_brand_ttl_from_image(spec, image):
        changes.extend(_patches(spec))
    for va, before, after, desc in changes:
        off = va - spec.base
        if out[off : off + len(before)] != before:
            raise ValueError(f"{spec.device_id} {desc} @ {va:#x}")
        out[off : off + len(before)] = after
        log.append(
            {"addr": va, "offset": off, "before": before.hex(), "after": after.hex(), "desc": desc}
        )
    return x3_program.apply(spec, *x3_controls.apply(spec, bytes(out), log))


def verify(spec, patched, key, options):
    try:
        patched = x3_controls.previous(spec, x3_program.transform(spec, patched))
    except ValueError as exc:
        return [(False, str(exc))]
    out = bytearray(patched)
    changes = shoot_x3.regions(spec) + x3_scan.regions(spec)
    direct = ttl.detect_brand_ttl_from_image(spec, patched)
    if direct:
        changes.extend(_patches(spec))
    for va, before, after, desc in changes:
        off = va - spec.base
        if patched[off : off + len(after)] != after:
            return [(False, f"{spec.device_id} {desc} @ {va:#x}")]
        out[off : off + len(after)] = before
    checks = x3.verify(spec, bytes(out), key, options=options)
    checks.append((True, "X3 scan / clear RSSI sum after sorting"))
    checks.append((True, "All-Shoot 组参数准备与模式检查"))
    if direct:
        checks.append((True, "Direct EV HSS 主闪使用完整快门指令 D5 19"))
    return checks
