"""Select the correct metering scale before each M4 receiver's native lookup.

Use the same raw byte and table on both paths. The stock B9 code may
apply head and camera offsets. A group's E5 already includes compensation.
"""

from __future__ import annotations

from . import proii_direct

_FLASH = 0x08000000
# Offsets of the two-byte loads of the group index and metering byte,
# then the start of the stock scale operation. Normal first, then HSS.
SITES = {
    "ad100proii": ((0xCF60, 0xCF7A), (0xCFEE, 0xD00E)),
    "luxmaster": ((0x8FC8, 0x8FE4), (0x907A, 0x909C)),
    "it30proc": ((0xD394, 0xD3BC), (0xD286, 0xD2D8)),
    "it30prof": ((0xD214, 0xD23C), (0xD106, 0xD158)),
    "it30prol": ((0xD0F4, 0xD11C), (0xCFE6, 0xD038)),
    "it30pron": ((0xD044, 0xD06C), (0xCF36, 0xCF88)),
    "it30proo": ((0xD254, 0xD27C), (0xD146, 0xD198)),
    "it30pros": ((0xD114, 0xD13C), (0xD006, 0xD058)),
    "it32": ((0xE194, 0xE1BA), (0xE08E, 0xE0D6)),
    "it32r": ((0xE19C, 0xE1C2), (0xE096, 0xE0E0)),
    "it32_wz": ((0xE194, 0xE1BA), (0xE08E, 0xE0D6)),
    "v100c": ((0x94BC, 0x94DA), (0x92D2, 0x92F4)),
    "v100f": ((0x93B4, 0x93D2), (0x91CA, 0x91EC)),
    "v100n": ((0x91E4, 0x9202), (0x8FFA, 0x901C)),
    "v100o": ((0x93F4, 0x9412), (0x920A, 0x922C)),
    "v100s": ((0x92B4, 0x92D2), (0x90CA, 0x90EC)),
    "v1midn": ((0x90A8, 0x90C6), (0x8F9A, 0x8FEA)),
    "v480c": ((0x93D0, 0x93EE), (0x92C2, 0x9312)),
    "v480f": ((0x9278, 0x9296), (0x916A, 0x91BA)),
    "v480n": ((0x90A8, 0x90C6), (0x8F9A, 0x8FEA)),
    "v480o": ((0x92B8, 0x92D6), (0x91AA, 0x91FA)),
    "v480s": ((0x9178, 0x9196), (0x906A, 0x90BA)),
}

# The iT30 Pro normal decoder keeps the selected head bank in r1.
_HEAD = {
    "it30proc": 0x200005FF, "it30prof": 0x200005B3, "it30prol": 0x20000603,
    "it30pron": 0x200005B9, "it30proo": 0x200005F9, "it30pros": 0x20000601,
}
# The included RC9 / X5 overlays already keep active and saved profile
# bytes. Intercept only the radio handler's B9/C0 release call.
_OVERLAY = {
    "v100o": (0x1000FE89, 0x080BCCE0, 0x080BCC6A),
    "v100": (0x1000FE89, 0x080BCCDC, 0x080BCC66),
    "it32": (0x1000FA51, 0x0809697C, 0x08096906),
    "it32r": (0x1000FC01, 0x0809C350, 0x0809C380),
}


def _space(device):
    if device.startswith("it30pro"):
        return 0x080AA000
    if device.startswith("v100"):
        # After the optional Gr overlay and its last power-font page.
        return 0x080CE000
    if device.startswith("v"):
        return 0x080A5000
    return {"ad100proii": 0x08063500, "luxmaster": 0x080B2000,
            "it32": 0x080B3800, "it32r": 0x080B3800, "it32_wz": 0x080A6600}[device]


def patches(device, cache=None):
    from .cm4_proii import _ThumbAsm, t32_bl, t32_bw

    start = _space(device)
    a = _ThumbAsm(start, start + 0x100)
    overlay = _OVERLAY.get(device) or (_OVERLAY["v100"] if device.startswith("v100") else None)
    if overlay:
        cache, site, restore = overlay
        # Preserve the current direct exposure for the trailing C0=1 in
        # an X3 HSS burst. A later B9 must use that explicit profile.
        a.cmp_i(1, 0xC0)
        a.bcc("ne", restore)
        a.cmp_i(2, 1)
        a.bcc("ne", restore)
        a.ldr_lit(0, cache)
        a.strb_i(2, 0, 1)
        a.bx_lr()
        yield site, t32_bl(site, restore), t32_bl(site, start), "Keep E5 through the HSS sync profile"
    if cache is None:
        raise ValueError(f"missing direct profile state for {device}")

    hooks = []
    for hs, (load, scale) in enumerate(SITES[device]):
        name = "hss" if hs else "normal"
        if not hs and device in ("luxmaster", "ad100proii"):
            pair = "0078105c"  # ldrb r0,[r0] / ldrb r0,[r2,r0]
        elif hs and device.startswith("v100"):
            pair = "0078085c"  # ldrb r0,[r0] / ldrb r0,[r1,r0]
        else:
            pair = "0978405c"  # ldrb r1,[r1] / ldrb r0,[r0,r1]
        old = bytes.fromhex(pair)
        a.label(name)
        a.raw(old)
        a.push([1], lr=True)
        a.ldr_lit(1, cache)
        a.ldrb_i(1, 1)
        a.cmp_i(1, 0)
        a.bcc16("ne", name + "_direct")
        a.pop([1], lr=True)
        a.b(_FLASH + load + 4)
        a.label(name + "_direct")
        a.bl("convert")
        a.pop([1], lr=True)
        if not hs and device in _HEAD:
            a.ldr_lit(1, _HEAD[device])
            a.ldrb_i(1, 1)
        # Rejoin with a bounded numerator. The original UBFX removes
        # three fraction bits and the original code chooses the table.
        a.lsls_i(0, 0, 3)
        a.b(_FLASH + scale + 14)
        hooks.append((_FLASH + load, old, name))
    proii_direct.emit_conversion(a)
    code, labels = a.build()
    yield start, b"\xff" * len(code), code, "Direct EV group scale, normal and high-speed"
    for site, old, name in hooks:
        yield site, old, t32_bw(site, labels[name]), f"Direct EV {name} selector"
