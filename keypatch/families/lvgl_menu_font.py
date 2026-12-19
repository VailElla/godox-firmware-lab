"""触屏菜单共用的 LVGL v8 中文点阵与 28 字节 lv_font_t 构造器。"""
from __future__ import annotations

import base64
import struct
import zlib

AR_KANG_BMP = bytes.fromhex(
    "1020040c01010047fefc00040001000043f01c840c210d08404210108404611110444c11f20780"
)
AR_FANG_BMP = bytes.fromhex(
    "0808010100106004080ffdfe2061040c2083841f50822320446408848110f0221c08418108582111882c193b01c00000"
)
AR_ZHONG_BMP = bytes.fromhex(
    "00003fff00201ffff00801fff0820841043ffe1041082087ffc208200401fffc0100ffff80"
)

# 抗重放 3 个专属 4bpp 抗锯齿中文点阵字形（抗 U+6297 / 放 U+653E / 重 U+91CD，匹配原版 font_cn lh=33 bl=8）
# 通过 LVGL v8 原生 font->fallback 挂接原版 font_cn，零缺字/零豆腐块且完全不依赖运行期字体文件。
_AR_CN_GLYPHS_ZLIB_B64 = (
    "eNqVkj9sEnEUx98dHIVW9I7JppeCutqAxsHEBJoYly6w6NgSE+NgYp0kcaFOxqntZOKCg4Pech1s0thE"
    "iIuDGhy6GpgcWyyFOyh3z/d+dxyHRhPf8H75HO/f9z1e3NX1eXBWJYD6IwCQ34JngqK4HCKofwtTdntM"
    "EvpWLpKzAsofovsDJubl/Z28LI9SYTocAeYAWkTXPyBOaBPxUy6gh3struKTXzMTIhnVEMVcYFLeCZob"
    "CoqdCsr2BM0MBTXbghJ2SjoqJ7DEtLHYKyDmagNRDfFnGu04vmK6jKPlyFUV3gTq8vd0fQGcJ7RmeY8/"
    "nDnwfojxtJDu+nHNBrm1tk/ZY3K1LZ+iNLsQRxFiN64iHtunOY8kDS9omlroaVq6q4LEC4B6n6p1gEjl"
    "q9oAxbZPiy5pXG8wkZkHrtdSZlq5QhGtEpOmUetWWWww4opBajvxEc/liC0Xj8/2WdBIlE0OqtQOaH8S"
    "skrkY89aVIh357CI5AlEmExePKQ7EKWyCcQNouoOKBRkWmK9RyWgTktYnsWPEHdlNT+YwRO+/tNCP4nY"
    "rY+ErL7ZoPzykjjw/NZCRrqYCU7wdVvXz4NTohNIWurStVt37j9/SeeqYWA08er3L5/fm/azx7dvjlPP"
    "dbx3DUNm3dhnq5+KZ3c6EpRJIM2iuIZhmENy/NdThuPI2p80nedUKpWqRa75f3n/6Dc953pIEMCKMc4z"
    "Xv8WuTml/cF+yHZ/ARhHoWc="
)

def decode_ar_cn_glyphs() -> list[tuple[int, int, int, int, int, int, bytes]]:
    """解包内嵌 3 个抗重放 4bpp 中文点阵（抗 U+6297 / 放 U+653E / 重 U+91CD，按码点升序）。"""
    blob = zlib.decompress(base64.b64decode(_AR_CN_GLYPHS_ZLIB_B64))
    out: list[tuple[int, int, int, int, int, int, bytes]] = []
    pos = 0
    while pos < len(blob):
        cp, adv, bw, bh, ox, oy, n = struct.unpack_from("<HBBBbbH", blob, pos)
        pos += 9
        raw = blob[pos:pos + n]
        pos += n
        out.append((cp, adv, bw, bh, ox, oy, raw))
    return out


def build_menu_font(
    fb_va: int, get_dsc_fmt_va: int, get_bmp_va: int, height: int, baseline: int, bpp: int,
    glyphs: tuple[tuple[int, int, int, int, int, int, bytes], ...],
    *, large_glyphs: bool = False,
) -> bytes:
    """按码点升序编码稀疏字库，字宽单位为 1/16 px，位图逐字节对齐。"""
    assert (fb_va & 3) == 0
    dsc_va = fb_va + 0x1C
    cmap_va = fb_va + 0x34
    gdsc_va = fb_va + 0x48
    # LV_FONT_FMT_TXT_LARGE changes the glyph records, even when both
    # builds use the same 28-byte lv_font_t. Include the reserved glyph 0.
    record = struct.Struct("<IIHHhh" if large_glyphs else "<IBBbb")
    ulist_va = gdsc_va + record.size * (len(glyphs) + 1)
    bmp_va = ulist_va + ((2 * len(glyphs) + 3) & ~3)

    lv_font = struct.pack(
        "<IIHHBbbBIII",
        get_dsc_fmt_va | 1,
        get_bmp_va | 1,
        height, baseline,
        0, -2, 1, 0,
        dsc_va,
        0,
        0,
    )
    assert len(lv_font) == 0x1C
    fmt_dsc = struct.pack("<IIIIHHI", bmp_va, gdsc_va, cmap_va, 0, 0, 1 | (bpp << 9), 0)
    assert len(fmt_dsc) == 0x18
    r_start = glyphs[0][0]
    r_len = glyphs[-1][0] - r_start + 1
    cmap = struct.pack("<IHHIIHH", r_start, r_len, 1, ulist_va, 0, len(glyphs), 3)
    assert len(cmap) == 0x14

    gdscs = bytearray(record.size)  # glyph_id=0 空保留槽
    ulist = bytearray()
    bmps = bytearray()
    for cp, adv16, bw, bh, ox, oy, bdata in glyphs:
        assert len(bdata) == (bw * bh * bpp + 7) // 8
        if large_glyphs:
            gdscs.extend(record.pack(len(bmps), adv16, bw, bh, ox, oy))
        else:
            w0 = (len(bmps) & 0xFFFFF) | ((adv16 & 0xFFF) << 20)
            gdscs.extend(record.pack(w0, bw, bh, ox, oy))
        ulist.extend(struct.pack("<H", cp - r_start))
        bmps.extend(bdata)
    while len(ulist) & 3:
        ulist.append(0)
    while len(bmps) & 3:
        bmps.append(0)

    return lv_font + fmt_dsc + cmap + bytes(gdscs) + bytes(ulist) + bytes(bmps)


def build_ar_title_font(va: int, header: bytes) -> bytes:
    """复用原版菜单回调和行高。V100 使用 X3 点阵，小屏使用 iT 的紧凑点阵。"""
    dsc, bmp, height, baseline = struct.unpack_from("<IIHH", header)
    if (height, baseline) == (32, 6):
        glyphs = tuple((cp, adv * 16, w, h, x, y, raw)
                       for cp, adv, w, h, x, y, raw in decode_ar_cn_glyphs())
        return build_menu_font(va, dsc, bmp, height, baseline, 4, glyphs)
    if (height, baseline) == (26, 5):
        return build_menu_font(va, dsc, bmp, height, baseline, 1, (
            (ord("抗"), 352, 18, 17, 2, -1, AR_KANG_BMP),
            (ord("放"), 352, 19, 20, 1, -3, AR_FANG_BMP),
            (ord("重"), 352, 17, 17, 2, -1, AR_ZHONG_BMP),
        ))
    raise ValueError(f"未知菜单字体尺寸 {height}/{baseline}")
