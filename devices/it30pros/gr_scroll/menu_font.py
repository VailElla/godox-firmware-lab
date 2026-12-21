"""Regenerate the two-bit menu subset and seven icons. Rebuilds use menu_font.S directly.

Use the Regular SC OTF in https://github.com/notofonts/noto-cjk/tree/main/Sans/OTF/SimplifiedChinese
and Pillow. The subset is distributed under menu-font-OFL.txt.
"""

import hashlib
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SOURCE = "2c76254f6fc379fddfce0a7e84fb5385bb135d3e399294f6eeb6680d0365b74b"
GLYPHS = " DELMT·低功率扩展超频限组暂停中亮仅先光关准切动协单原发射常开式性手拍接摄收标模灯点版理管精线群自至触议请闪闭"


def icon(index):
    """White line drawings on a 40 px box, in the same scale as Trigger Dist."""
    im = Image.new("L", (160, 160))
    pen = ImageDraw.Draw(im)

    def coords(values):
        return [round(4 * v) for v in values]

    def line(*values, width=2.5):
        pen.line(coords(values), fill=255, width=round(width * 4), joint="curve")

    def circle(x, y, radius, solid=False):
        pen.ellipse(
            coords((x - radius, y - radius, x + radius, y + radius)),
            fill=255 if solid else None,
            outline=255,
            width=10,
        )

    def rect(left, top, right, bottom, radius):
        pen.rounded_rectangle(
            coords((left, top, right, bottom)), radius=radius * 4, outline=255, width=10
        )

    if index == 0:  # camera
        rect(3, 10, 37, 34, 5)
        line(12, 10, 15, 5, 25, 5, 28, 10)
        circle(20, 22, 7.5)
        circle(31, 16, 1.5, True)
    elif index == 1:  # centre contact
        rect(5, 4, 35, 36, 5)
        line(6, 12, 12, 12, 12, 28, 6, 28)
        line(34, 12, 28, 12, 28, 28, 34, 28)
        circle(20, 20, 4.2, True)
    elif index == 2:
        circle(20, 18, 10.5)
        line(14, 28, 15, 31, 25, 31, 26, 28)
        line(16, 35, 24, 35)
        for ray in (
            (1, 18, 6, 18),
            (34, 18, 39, 18),
            (20, 0, 20, 4),
            (6, 4, 10, 8),
            (30, 8, 34, 4),
        ):
            line(*ray)
    elif index == 5:  # falling scale
        for x, y in ((5, 13), (13, 20), (21, 27)):
            line(x, y, x, 35, width=4)
        line(17, 5, 35, 23, 35, 12)
        line(35, 23, 24, 23)
    elif index == 6:  # selectable step above full power
        line(24, 3, 8, 23, 19, 23, 16, 37, 31, 16, 21, 16, 24, 3)
    else:
        # Distinguish outgoing and incoming exposure values by arrow direction.
        for x in (3, 15):
            line(x, 24, x + 10, 24)
            line(x + 5, 24, x + 5, 37)
        line(29, 23, 29, 36, 38, 36)
        if index == 3:
            line(20, 18, 20, 3)
            line(12, 11, 20, 3, 28, 11)
        else:
            line(20, 2, 20, 17)
            line(12, 9, 20, 17, 28, 9)
    return im.resize((40, 40), Image.Resampling.LANCZOS).point(lambda a: 0 if a < 22 else a)


def face(name, height, base, glyphs):
    keys = sorted(glyphs)
    rows = [
        f'.section .rodata.{name},"a",%progbits',
        ".balign 4",
        f".global {name}",
        f"{name}:",
        ".word 0x080388c9,0x080387dd",
        f".short {height},{base}",
        f".word 0x1fe00,{name}_info,0,0",
        f"{name}_info:",
        f".word {name}_pixels,{name}_metrics,{name}_cmap,0",
        ".short 0,0x401",
        ".word 0",
        f"{name}_cmap:",
        f".word {keys[0]}",
        f".short {keys[-1] - keys[0] + 1},1",
        f".word {name}_codes,0",
        f".short {len(keys)}",
        ".byte 3,0",
        f"{name}_codes:",
        ".short " + ",".join(str(k - keys[0]) for k in keys),
        ".balign 4",
        f"{name}_metrics:",
        ".space 8",
    ]
    masks = bytearray()
    for key in keys:
        advance, mask, baseline = glyphs[key]
        box = mask.getbbox()
        if box:
            x, _, _, bottom = box
            mask = mask.crop(box)
            w, h = mask.size
            y = baseline - bottom
        else:
            x = y = w = h = 0
        rows += [f".word {len(masks) | (advance << 20)}", f".byte {w},{h},{x},{y}"]
        if box:
            bits = "".join(f"{min(3, (v + 42) // 85):02b}" for v in mask.tobytes())
            bits += "0" * (-len(bits) % 8)
            masks.extend(int(bits[i : i + 8], 2) for i in range(0, len(bits), 8))
    rows.append(f"{name}_pixels:")
    rows += [".byte " + ",".join(map(str, masks[i : i + 24])) for i in range(0, len(masks), 24)]
    return rows


def main():
    path = Path(sys.argv[1])
    if hashlib.sha256(path.read_bytes()).hexdigest() != SOURCE:
        raise SystemExit("Unexpected font input")
    font = ImageFont.truetype(str(path), 22)
    glyphs = {}
    for char in set(GLYPHS):
        im = Image.new("L", (28, 34))
        ImageDraw.Draw(im).text((0, 25), char, font=font, anchor="ls", fill=255)
        glyphs[ord(char)] = (round(font.getlength(char) * 16), im, 25)
    rows = [".syntax unified"] + face("menu_font", 30, 6, glyphs)
    rows += face("menu_icons", 40, 0, {65 + i: (40 * 16, icon(i), 40) for i in range(7)})
    Path(__file__).with_suffix(".S").write_text("\n".join(rows) + "\n", encoding="ascii")


if __name__ == "__main__":
    main()
