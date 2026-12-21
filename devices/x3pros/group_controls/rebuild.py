"""Compile the X3 Pro controls without a device image or pairing data."""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "keypatch"), str(ROOT / "scripts")]
from families.x3pro_layout import LAYOUTS
from control_build import variant

SOURCE = HERE / "controls.c"
MODULE = HERE.parents[2] / "keypatch/families/x3pros_group_code.py"
START = 0x081E0000
END = 0x081E8000

LINKER = f"""
SECTIONS {{
    . = {START:#x};
    .text : {{ *(.text*) *(.rodata*) }}
    .data : {{ *(.data*) *(.bss*) *(COMMON) }}
    ASSERT(SIZEOF(.data) == 0, "Static data outside the widget allocation")
    ASSERT(. <= {END:#x}, "X3 Pro controls do not fit")
    /DISCARD/ : {{ *(.comment) *(.ARM.exidx*) *(.ARM.extab*) }}
}}
"""


def compile_controls(directory, layout, lighting):
    constants = {
        "MODE_GROUPS": 3 if layout.n_encoder else 5,
        "SHOE_LIMIT": 0x20000E92 if layout.ram_shift else 0x20000E8E,
        "FIRST": layout.panels[0], "PREVIEW": layout.panels[1],
        "MAIN_POWER": layout.power[0], "ALT_POWER": layout.power[1],
        "MAIN_FLASH": layout.flash[0], "ALT_FLASH": layout.flash[1],
        "CARD": layout.card, "DRAWER": layout.drawer, "MODAL": layout.modal,
        "TID_SMALL": layout.small_tid, "TID_LARGE": layout.large_tid,
        "CAPTION_FONT": layout.caption_font, "GUI": layout.hal,
        "RAM_SHIFT": layout.ram_shift, "POWER_SHIFT": 0x58 if layout.compact_power else 0,
        "ROM_ZOOM": layout.zoom_table, "ROM_TEMP_MIN": layout.temp_min,
        "ROM_FLASH_MIN": layout.flash_min, "ROM_FLASH_MAX": layout.flash_max,
        "ROM_SET_GROUP": layout.set_group, "ROM_TEXT": layout.draw_text, "ROM_INV": layout.invalidate,
        "ROM_SETUP": layout.setup, "ROM_GROUP": layout.group, "ROM_CLICK": layout.click,
        "ROM_DRAG": layout.drag, "DIAL_STATE": 0x20000FB8 + layout.ram_shift,
        "TICK_RESUME": layout.tick + 4, "N_ENCODER": int(layout.n_encoder),
        "PRESS_TABLE": layout.press + (8 if layout.n_encoder else 10),
        "PRESS_DONE": layout.press_done, "PRESS_RESUME": layout.press + 4,
        "NEXT_DONE": layout.inc_done, "NEXT_RESUME": layout.inc + 4,
        "PREV_DONE": layout.dec_done, "PREV_RESUME": layout.dec + 4,
    }
    (directory / "layout.h").write_text(
        "".join(f"#define {key} {value:#x}\n" for key, value in constants.items()), encoding="ascii"
    )
    linker = directory / "controls.ld"
    elf = directory / "controls.elf"
    binary = directory / "controls.bin"
    linker.write_text(LINKER, encoding="ascii")
    subprocess.run(
        [
            "arm-none-eabi-gcc", f"-DLIGHTING={int(lighting)}", "-std=c11", "-Os", "-Wall", "-Wextra", "-Werror",
            "-ffreestanding", "-mcpu=cortex-m33", "-mthumb", "-mfloat-abi=soft",
            "-fno-builtin", "-fno-stack-protector", "-nostdlib", "-Wl,--build-id=none",
            "-fstack-usage", "-I", directory, "-T", linker, SOURCE, "-o", elf,
        ],
        check=True,
    )
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", elf, binary], check=True)
    nm = subprocess.check_output(["arm-none-eabi-nm", "-n", elf], text=True).splitlines()
    entries = {
        name: int(addr, 16) for addr, kind, name in map(str.split, nm)
        if kind == "T" and name.startswith("ui_")
    }
    code = binary.read_bytes()
    if not entries or not 0 < len(code) <= END - START:
        raise ValueError("Invalid X3 Pro controls")
    if set(entries) != {hook[-1] for hook in layout.hooks()}:
        raise ValueError("Missing or unexpected entry points")
    return entries, code


def generate(directory: Path, lighting=True) -> str:
    entries, code = compile_controls(directory, LAYOUTS["x3pros"], lighting)
    variants = []
    for name, layout in LAYOUTS.items():
        if name != "x3pros":
            symbols, other = compile_controls(directory, layout, lighting)
            variants.extend(variant(name, symbols, code, other))
    source = b"".join(path.read_text(encoding="utf-8").encode("utf-8")
                      for path in (SOURCE, ROOT / "keypatch/families/x3pro_layout.py"))
    return "\n".join([
        '"""Generated from devices/x3pros/group_controls/controls.c by rebuild.py.',
        "",
        "Arm GNU 14.2.1 -Os. Contains the controls only, no device image or user data.",
        '"""',
        "",
        f'SOURCE_SHA256 = "{hashlib.sha256(source).hexdigest()}"',
        f'CODE_SHA256 = "{hashlib.sha256(code).hexdigest()}"',
        f"START = {START:#010x}",
        "ENTRIES = {",
        *(f'    "{name}": {addr:#010x},' for name, addr in entries.items()),
        "}",
        "CODE = bytes.fromhex(",
        *(f'    "{line}"' for line in textwrap.wrap(code.hex(), 96)),
        ")",
        "",
        "VARIANTS = {",
        *variants,
        "}",
        "",
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Replace the precompiled module")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        for enabled, module in ((True, MODULE), (False, MODULE.with_name("x3pros_plain_code.py"))):
            result = generate(Path(tmp), enabled)
            if args.write:
                module.write_text(result, encoding="utf-8", newline="\n")
            elif result != module.read_text(encoding="utf-8"):
                raise SystemExit(f"{module.name} differs. Check compiler version or rebuild with --write.")
    print("X3 Pro module matches controls.c")


if __name__ == "__main__":
    main()
