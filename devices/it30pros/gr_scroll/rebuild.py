"""Rebuild just the authored Thumb code. No firmware image or pairing key is used."""

from __future__ import annotations

import argparse
import hashlib
import re
import struct
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "keypatch")]
from control_build import packed
from families.it30pro_gr_hooks import HOOKS
from targets import DEVICES, SYMBOLS as NATIVE, profile

SOURCE = HERE / "groups.c"
HEADERS = [HERE / f for f in ("presets.h", "preset_ui.h", "shoot.h", "menu.h", "menu_font.S", "targets.py")]
# Reuse the project's Unifont subsets; see the licenses alongside ui/font.S.
FONT_ROOT = HERE.parents[1] / "it32/preset_page/layers/it32-preset-page"
FONTS = [FONT_ROOT / name for name in ("ui/font.S", "ui/action_font.S", "entry/caption_font.S")]
MODULE = HERE.parents[2] / "keypatch/families/it30pros_gr_code.py"
ASSETS = 0x0809BB00
OTHER_ASSETS = 0x0809BE00
START = 0x080A1800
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


def compile_groups(directory: Path, name, standalone=False):
    hw = profile(name)
    base = ASSETS if name == "it30pros" else OTHER_ASSETS
    constants = {f"K_{key.upper()}": getattr(hw, key) for key in NATIVE}
    constants.update({f"MOUNT_{dev[-1].upper()}": int(name == dev) for dev in DEVICES})
    constants.update(
        STANDALONE=int(standalone), FIRST=hw.first, NATIVE_TILES=hw.tiles, LAST_NATIVE=hw.tiles - 1,
        TOTAL_TILES=hw.tiles + 9, SHOOT_ID=hw.tiles + 2, SHOE_ID=hw.camera,
        FEC_LIMIT=18 if hw.first else 24,
        K_TCM=hw.other_setting, K_METERED=hw.metered - 6,
    )
    (directory / "layout.h").write_text(
        "".join(f"#define {key} {value:#x}\n" for key, value in constants.items()), encoding="ascii"
    )
    linker = directory / "gr.ld"
    elf = directory / "gr.elf"
    binary = directory / "gr.bin"
    linker.write_text(LINKER.replace(hex(ASSETS), hex(base)), encoding="ascii")
    callbacks = f".word {hw.glyph:#010x},{hw.bitmap:#010x}"
    menu = HERE / "menu_font.S"
    asm = menu.read_text(encoding="ascii")
    original = ".word 0x080388c9,0x080387dd"
    if asm.count(original) != 2:
        raise ValueError("Unexpected menu font descriptors")
    (directory / menu.name).write_text(asm.replace(original, callbacks), encoding="ascii")
    fonts = []
    for source in FONTS:
        asm = source.read_text(encoding="ascii")
        # The font headers match, but this LVGL build uses compact (8-byte)
        # glyph metrics rather than the iT32's 16-byte "large" format.
        old = ".word 0x08047a95,0x08047999"
        if asm.count(old) != 1:
            raise ValueError("Unexpected font descriptor: " + source.name)
        asm = asm.replace(old, callbacks)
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
            "-I",
            directory,
            "-T",
            linker,
            SOURCE,
            directory / menu.name,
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
    if not 0 < len(assets) <= 0x080A0000 - base:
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
    for symbol, marker in MARKERS.items():
        raw = struct.pack("<I", marker)
        offset = code.find(raw)
        if code.count(raw) != 1 or offset % 4:
            raise ValueError(f"Expected one aligned slot for {symbol}")
        slots[SYMBOLS[symbol]] = offset
        code[offset : offset + 4] = bytes(4)

    if not {entry for _, _, entry, _ in HOOKS[name]} <= entries.keys():
        raise ValueError("Missing hook for " + name)
    return entries, slots, assets, bytes(code)


def generate(directory: Path, standalone=False) -> str:
    entries, slots, assets, code = compile_groups(directory, "it30pros", standalone)
    variants = []
    for name in DEVICES[1:]:
        symbols, offsets, data, other = compile_groups(directory, name, standalone)
        variants.extend([
            f'    "{name}": (',
            "        {",
            *(f'            "{key}": {value:#010x},' for key, value in symbols.items()),
            "        },",
            "        {",
            *(f'            "{key}": {value:#06x},' for key, value in offsets.items()),
            "        },",
            *packed(assets, data),
            *packed(code, other),
            "    ),",
        ])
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
        f"OTHER_ASSETS = {OTHER_ASSETS:#010x}",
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
        "VARIANTS = {",
        *variants,
        "}",
        "",
    ]
    return "\n".join(rows)


def build_header(directory):
    source = HERE / "lamps.c"
    result = ['"""Generated from the iT30 Pro settings header. Contains no device image."""',
              '', 'START = 0x080A5000', 'MODULES = {']
    script, elf, raw = (directory / name for name in ("header.ld", "header.elf", "header.bin"))
    script.write_text("""SECTIONS {
        . = 0x080a5000;
        .text : { *(.text*) *(.rodata*) }
        .data : { *(.data*) *(.bss*) *(COMMON) }
        ASSERT(SIZEOF(.data) == 0, "unexpected static RAM allocation")
        ASSERT(. <= 0x080a7000, "settings header too large")
        /DISCARD/ : { *(.comment) *(.ARM.exidx*) *(.ARM.extab*) }
    }""", encoding="ascii")
    for dev in DEVICES:
        hw = profile(dev)
        constants = {f"K_{name.upper()}": getattr(hw, name) for name in (*NATIVE, "channel", "id")}
        constants["FIRST"] = hw.first
        (directory / "layout.h").write_text("".join(
            f"#define {k} {v:#x}\n" for k, v in constants.items()), encoding="ascii")
        subprocess.run(["arm-none-eabi-gcc", "-std=c11", "-Os", "-Wall", "-Wextra", "-Werror",
                        "-mcpu=cortex-m4", "-mthumb", "-mfloat-abi=soft", "-ffreestanding",
                        "-nostdlib", "-Wl,--build-id=none", "-I", directory,
                        "-T", script, source, "-o", elf], check=True)
        subprocess.run(["arm-none-eabi-objcopy", "-j", ".text", "-O", "binary", elf, raw], check=True)
        code = raw.read_bytes()
        symbols = subprocess.check_output(["arm-none-eabi-nm", "-n", elf], text=True).splitlines()
        entries = {name: int(addr, 16) for addr, kind, name in map(str.split, symbols)
                   if kind == "T" and name.startswith("lamp_")}
        result.extend([f'    "{dev}": (', f'        {entries},',
                       f'        "{hashlib.sha256(code).hexdigest()}",', '        bytes.fromhex(',
                       *(f'            "{line}"' for line in textwrap.wrap(code.hex(), 96)),
                       '        ),', '    ),'])
    return "\n".join([*result, "}", ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Replace the checked-in Python module")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        for standalone, module in ((False, MODULE), (True, MODULE.with_name("it30pros_lamps_code.py"))):
            result = generate(Path(tmp), standalone)
            if args.write:
                module.write_text(result, encoding="utf-8", newline="\n")
            elif result != module.read_text(encoding="utf-8"):
                raise SystemExit(f"{module.name} differs. Check compiler version or review rebuild.py --write.")
        header = MODULE.with_name("it30pros_header_code.py")
        content = build_header(Path(tmp))
        if args.write:
            header.write_text(content, encoding="utf-8", newline="\n")
        elif header.read_text(encoding="utf-8") != content:
            raise SystemExit("Settings controls differ, review rebuild.py --write")
    print("Gr module matches groups.c and lamps.c")


if __name__ == "__main__":
    main()
