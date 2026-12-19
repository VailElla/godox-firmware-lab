"""Fill the mixed TTL gap in the V100 RC9 All-Shoot dispatcher.

The short 09/19 trigger already refreshes manual groups when no primary
group is TTL. It deliberately bypasses that loop when any group is TTL.
Do the missing work on B6 in that case, before the metered B9/E5 frames.
The firing interrupt, TEST and the short trigger stay on their RC9 paths.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Layout:
    arm: int
    role: str
    levels: tuple[int, ...]
    force: int = 0
    full: int = 0
    zoom: int = 0


SITES = {
    "v100c": Layout(0x08019708, "9bf80000", (0x0801987E,)),
    "v100s": Layout(0x08019A76, "9af80000", (0x08019B0A,), 0x08019A5E, 0x0800F86C, 0x20000427),
    "v100n": Layout(0x08018C5E, "9af80000", (0x08018D1E,), 0x08018C1E, 0x0800EDE0, 0x200003E7),
    "v100f": Layout(
        0x08019906, "98f80000", (0x080199F4, 0x08019A0C), 0x080198C8, 0x0800F9C4, 0x200003D7
    ),
    "v100o": Layout(
        0x08018DD0, "98f80000", (0x08018EAC, 0x08018EC2), 0x08018D92, 0x0800EF58, 0x20000427
    ),
}


def _rc9(device):
    return 0x080BFB14 if device == "v100c" else 0x080BFB58


def emit(a, spec):
    from speedlite_cm4_native_ttl import SPEEDLITE_NATIVE_TTL_SPECS

    device = spec.device_id
    sites = SITES[device]
    ext = spec.ext_sl
    send = SPEEDLITE_NATIVE_TTL_SPECS[device].send_prop_va
    base = _rc9(device)
    first = ext.grp_cur_base
    a.flush_pool()
    a.align(4)

    def prop(key, broadcast=False):
        if broadcast:
            a.movs_i(0, 0x50)
        else:
            a.mov(0, 4)
        a.movs_i(1, key)
        a.bl_abs(send)
        a.movs_i(0, 200)
        a.bl_abs(spec.delay_us)

    def gate():
        a.push_w(0x500F)  # preserve group / property / value, ip and lr
        a.bl("vs_mixed")
        a.cmp_i(0, 0)
        a.pop_w(0x500F)

    # Same checks and primary range as the short-trigger dispatcher.
    a.label("vs_mixed")
    a.push([4], lr=True)
    for offset in (8, 0x24):  # master, not Multi; persisted All-Shoot
        a.bl_abs(base + offset)
        a.cbz(0, "vs_ret")
    a.ldr_lit(1, ext.mode_byte_ram + 1)
    a.movs_i(2, first)
    a.label("vs_scan")
    a.ldrb_r(0, 1, 2)
    a.cbz(0, "vs_ttl")
    a.adds_i8(2, 1)
    a.cmp_i(2, 5)
    a.bcond("lo", "vs_scan")
    a.movs_i(0, 0)
    a.b("vs_ret")
    a.label("vs_ttl")
    a.movs_i(0, 1)
    a.label("vs_ret")
    a.pop([4], pc=True)

    # In mixed mode the optional force refresh would write BC=FF to
    # metered groups. Keep its zoom broadcast, skip only the group loop.
    if sites.force:
        a.label("vs_force")
        gate()
        a.bcond("eq", "vs_full")
        a.push([4], lr=True)
        a.ldr_lit(2, sites.zoom)
        a.ldrb_i(2, 2)
        prop(0xB2, True)
        a.pop([4], pc=True)
        a.label("vs_full")
        a.bw_abs(sites.full)

    a.label("vs_level")
    a.cmp_i(1, 0xBC)
    a.bcond("ne", "vs_native")
    gate()
    a.bcond("eq", "vs_native")
    a.bx_lr()
    a.label("vs_native")
    a.bw_abs(base + 6)

    # At the common role check B6 has copied the gains on all paths.
    a.label("vs_arm")
    a.push_w(0x50FF)
    a.bl("vs_mixed")
    a.cbz(0, "vs_done")
    a.movs_i(4, first)
    a.ldr_lit(5, ext.mode_byte_ram + 1)
    a.ldr_lit(6, ext.m_arr_ram)
    a.label("vs_loop")
    a.ldrb_r(7, 5, 4)
    a.movs_i(2, 0)
    a.cbz(7, "vs_mode")
    a.movs_i(2, 1)
    a.label("vs_mode")
    prop(0xB1)
    a.cbz(7, "vs_next")  # only the camera knows the metered level
    a.movs_i(2, 0xFF)
    a.cmp_i(7, 1)
    a.bcond("ne", "vs_off")
    a.ldrb_r(2, 6, 4)
    a.label("vs_off")
    prop(0xBC)
    a.label("vs_next")
    a.adds_i8(4, 1)
    a.cmp_i(4, 5)
    a.bcond("lo", "vs_loop")
    # RC9 takes force in r4. Preserve its E-group and Gr wire hooks.
    a.movs_i(4, 1)
    a.bl_abs(0x080BDDF2 if device == "v100c" else 0x080BDE10)
    a.label("vs_done")
    a.pop_w(0x50FF)
    a.emit(bytes.fromhex(sites.role))
    a.bx_lr()
    a.flush_pool()


def patches(device, labels, bl):
    s = SITES[device]
    before = [(s.arm, bytes.fromhex(s.role), "arm")]
    if s.force:
        before.append((s.force, bl(s.force, s.full), "force"))
    before.extend((va, bl(va, _rc9(device) + 6), "level") for va in s.levels)
    return [
        (va, raw, bl(va, labels["vs_" + k]), "V100 mixed TTL All-Shoot " + k)
        for va, raw, k in before
    ]
