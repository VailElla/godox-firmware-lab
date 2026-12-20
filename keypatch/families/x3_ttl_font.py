"""X3 LVGL fonts shared by the six transmitter builds."""

import struct

from .x3_ttl_glyphs import LVGL


def tx_fallback(a, spec):
    # The original 2176-byte protocol font fits seven glyphs. Keep it
    # intact and chain to the two title glyphs in the main TTL region.
    a.align(4)
    a.label("ttl_title_font")
    a.emit(build(spec, a.here(), LVGL, spec.font_cn_addr))


def build(spec, address, glyphs, fallback):
    from families import x3_family

    a = x3_family._Asm(address)
    r_start = glyphs[0][0]
    r_end = glyphs[-1][0]
    r_len = (r_end - r_start) + 1
    deltas = [g[0] - r_start for g in glyphs]

    a.label("font_cttl_cn")
    a.emit(struct.pack("<IIIII",
                       spec.lv_font_get_dsc_fn,
                       spec.lv_font_get_bmp_fn,
                       33, 8, 0x0001FD00))
    a.word_label("cttl_font_dsc")
    a.emit(struct.pack("<II", fallback, 0))

    a.label("cttl_font_dsc")
    a.word_label("cttl_glyph_bmp")
    a.word_label("cttl_glyph_dsc")
    a.word_label("cttl_cmap")
    a.emit(struct.pack("<IHHI", 0, 0x0010, 0x0801, 0))

    a.label("cttl_cmap")
    a.emit(struct.pack("<IHH", r_start, r_len, 1))
    a.word_label("cttl_cmap_ulist")
    a.emit(struct.pack("<IHBB", 0, len(glyphs), 3, 0))

    a.label("cttl_cmap_ulist")
    for d in deltas:
        a.emit(struct.pack("<H", d))
    a.align(4)

    a.label("cttl_glyph_dsc")
    a.emit(b"\x00" * 8)
    bmp_blob = bytearray()
    for _cp, adv, bw, bh, ox, oy, raw in glyphs:
        bidx = len(bmp_blob)
        w0 = ((adv * 16) << 20) | (bidx & 0xFFFFF)
        a.emit(struct.pack("<IBBbb", w0, bw, bh, ox, oy))
        bmp_blob.extend(raw)
    a.label("cttl_glyph_bmp")
    a.emit(bytes(bmp_blob))
    a.align(4)
    blob = a.build()
    return blob
