"""Rebuild just the authored Thumb code. No firmware image or pairing key is used."""

from __future__ import annotations

import argparse
import hashlib
import re
import struct
import subprocess
import tempfile
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "groups.c"
HEADERS = [HERE / f for f in ("presets.h", "preset_ui.h", "shoot.h", "menu.h", "menu_font.S")]
# Reuse the project's Unifont subsets; see the licenses alongside ui/font.S.
FONT_ROOT = HERE.parents[1] / "it32/preset_page/layers/it32-preset-page"
FONTS = [FONT_ROOT / name for name in ("ui/font.S", "ui/action_font.S", "entry/caption_font.S")]
MODULE = HERE.parents[2] / "keypatch/families/it30pros_gr_code.py"
ASSETS = 0x0809BB00
START = 0x080A2000
END = 0x080A8000

# Unique, deliberately non-encodable immediates. Require one word per symbol,
# even when a compiler version changes literal pool placement.
SYMBOLS = {
    "GR_SBAR": "cave_sbar_wrap",
    "GR_PACK": "cave_eep_pack_tail",
    "GR_LOAD": "cave_eep_load_pop",
    "GR_RESET": "cave_fac_rst_pop",
    "GR_APPEND": "cave_car_add_tiles",
    "GR_LAYOUT": "cave_car_after_layout",
    "GR_CLICK": "cave_car_click_same",
    "GR_TITLE": "cave_car_title",
    "GR_RX": "cave_nttl_rx",
}
MARKERS = {name: 0x51AB0001 + 2 * i for i, name in enumerate(SYMBOLS)}
LINKER = f"""SECTIONS {{
  . = {ASSETS:#x};
  .assets : {{ *(.rodata*) }}
  ASSERT(. <= 0x080a0000, "menu constants too large")
  . = {START:#x};
  .text : {{ *(.text*) }}
  .data : {{ *(.data*) *(.bss*) *(COMMON) }}
  ASSERT(SIZEOF(.data) == 0, "unexpected static RAM allocation")
  ASSERT(. <= {END:#x}, "Gr overlay too large")
  /DISCARD/ : {{ *(.comment) *(.ARM.exidx*) *(.ARM.extab*) }}
}}"""


def generate(directory: Path) -> str:
    linker = directory / "gr.ld"
    elf = directory / "gr.elf"
    binary = directory / "gr.bin"
    linker.write_text(LINKER, encoding="ascii")
    fonts = []
    for source in FONTS:
        asm = source.read_text(encoding="ascii")
        # The font headers match, but this LVGL build uses compact (8-byte)
        # glyph metrics rather than the iT32's 16-byte "large" format.
        old = ".word 0x08047a95,0x08047999"
        if asm.count(old) != 1:
            raise ValueError("Unexpected font descriptor: " + source.name)
        asm = asm.replace(old, ".word 0x080388c9,0x080387dd")
        asm = asm.replace("metrics:\n.space 16", "metrics:\n.space 8")
        asm, count = re.subn(
            r"(?m)^\.word (\d+),(\d+)\n\.short (\d+,\d+,-?\d+,-?\d+)$",
            lambda m: f".word {int(m[1]) | (int(m[2]) << 20)}\n.byte {m[3]}",
            asm,
        )
        if count != {"font.S": 33, "action_font.S": 12, "caption_font.S": 2}[source.name]:
            raise ValueError("Unexpected glyph count: " + source.name)
        asm = asm.replace(".section .preset_entry_font,", ".section .rodata.caption,")
        path = directory / source.name
        path.write_text(asm, encoding="ascii")
        fonts.append(path)
    subprocess.run(
        [
            "arm-none-eabi-gcc",
            "-std=c11",
            "-Os",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-ffreestanding",
            "-mcpu=cortex-m4",
            "-mthumb",
            "-mfloat-abi=soft",
            "-fno-builtin",
            "-fno-stack-protector",
            "-nostdlib",
            "-Wl,--build-id=none",
            *(f"-D{key}={marker:#x}" for key, marker in MARKERS.items()),
            "-T",
            linker,
            SOURCE,
            HERE / "menu_font.S",
            *fonts,
            "-o",
            elf,
        ],
        check=True,
    )

    def dump(section):
        subprocess.run(
            ["arm-none-eabi-objcopy", "-j", section, "-O", "binary", elf, binary], check=True
        )
        return binary.read_bytes()

    assets = dump(".assets")
    if not 0 < len(assets) <= 0x080A0000 - ASSETS:
        raise ValueError("Invalid asset range")
    code = bytearray(dump(".text"))
    nm = subprocess.check_output(["arm-none-eabi-nm", "-n", elf], text=True).splitlines()
    entries = {
        symbol: int(addr, 16)
        for addr, kind, symbol in map(str.split, nm)
        if kind == "T" and symbol.startswith("gr_")
    }
    if not entries or not 0 < len(code) <= END - START:
        raise ValueError("Invalid overlay")
    slots = {}
    for name, marker in MARKERS.items():
        raw = struct.pack("<I", marker)
        offset = code.find(raw)
        if code.count(raw) != 1 or offset % 4:
            raise ValueError(f"Expected one aligned slot for {name}")
        slots[SYMBOLS[name]] = offset
        code[offset : offset + 4] = bytes(4)

    source = b"".join(
        f.read_text(encoding="utf-8").encode("utf-8") for f in [SOURCE, *HEADERS, *FONTS]
    )
    rows = [
        '"""Thumb code generated from devices/it30pros/gr_scroll/groups.c with rebuild.py.',
        "",
        "Includes Unifont and Noto Sans CJK subsets. See gr_scroll/README.md for licenses.",
        "Regenerate with arm-none-eabi-gcc 14.2.1 -Os. Do not edit by hand.",
        '"""',
        "",
        f'SOURCE_SHA256 = "{hashlib.sha256(source).hexdigest()}"',
        f'CODE_SHA256 = "{hashlib.sha256(code).hexdigest()}"',
        f"ASSETS = {ASSETS:#010x}",
        f'ASSET_SHA256 = "{hashlib.sha256(assets).hexdigest()}"',
        f"START = {START:#010x}",
        "ENTRIES = {",
        *(f'    "{key}": {value:#010x},' for key, value in entries.items()),
        "}",
        "SLOTS = {",
        *(f'    "{key}": {value:#06x},' for key, value in slots.items()),
        "}",
        "ASSET_DATA = bytes.fromhex(",
        *(f'    "{line}"' for line in textwrap.wrap(assets.hex(), 96)),
        ")",
        "CODE = bytes.fromhex(",
        *(f'    "{line}"' for line in textwrap.wrap(code.hex(), 96)),
        ")",
        "",
    ]
    return "\n".join(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Replace the checked-in Python module")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        result = generate(Path(tmp))
    if args.write:
        MODULE.write_text(result, encoding="utf-8", newline="\n")
    elif result != MODULE.read_text(encoding="utf-8"):
        raise SystemExit("Gr code differs. Check compiler version or review rebuild.py --write.")
    print("Gr module matches groups.c")


if __name__ == "__main__":
    main()
