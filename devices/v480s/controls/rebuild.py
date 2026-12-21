"""Build authored Thumb code for both compact touch layouts. No firmware needed."""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import textwrap
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
DEST = HERE.parents[2] / "keypatch/families"
BASE = 0x080A6100
SOURCE = HERE / "panel.c"


def build(work, standalone):
    linker, elf, binary = [work / n for n in ("controls.ld", "panel.elf", "panel.bin")]
    linker.write_text("""ENTRY(panel_attach)
SECTIONS {
    . = 0x080a6100;
    .text : { *(.text*) *(.rodata*) }
    .data : { *(.data*) *(.bss*) *(COMMON) }
    ASSERT(SIZEOF(.data) == 0, "unexpected writable segment")
    ASSERT(. <= 0x080a9000, "panel out of bounds")
    /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment*) }
}
""")
    subprocess.run(
        [
            "arm-none-eabi-gcc",
            "-Os",
            "-mthumb",
            "-mcpu=cortex-m4",
            "-mfloat-abi=soft",
            "-std=c11",
            "-ffreestanding",
            "-nostdlib",
            "-fno-stack-protector",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wl,--build-id=none",
            f"-DSTANDALONE={int(standalone)}",
            "-T",
            linker,
            SOURCE,
            "-o",
            elf,
        ],
        check=True,
    )
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", elf, binary], check=True)
    symbols = subprocess.check_output(
        ["arm-none-eabi-nm", "-n", elf], text=True
    ).splitlines()
    entries = {
        name: int(value, 16)
        for value, kind, name in map(str.split, symbols)
        if kind == "T" and name.startswith("panel_")
    }
    data = binary.read_bytes()
    if (
        not entries
        or not data
        or not all(BASE <= v < BASE + len(data) for v in entries.values())
    ):
        raise ValueError("Invalid compact control entry")
    return "\n".join(
        [
            '"""Generated from devices/v480s/controls/panel.c by rebuild.py."""',
            f"START = {BASE:#x}",
            f'SOURCE_SHA256 = "{hashlib.sha256(SOURCE.read_bytes()).hexdigest()}"',
            f'SHA256 = "{hashlib.sha256(data).hexdigest()}"',
            "ENTRIES = {",
            *(f'    "{name}": {va:#010x},' for name, va in entries.items()),
            "}",
            "CODE = bytes.fromhex(",
            *(f'    "{line}"' for line in textwrap.wrap(data.hex(), 96)),
            ")",
            "",
        ]
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    with TemporaryDirectory() as tmp:
        for name in ("panel", "lamps"):
            dest = DEST / f"compact_{name}_code.py"
            result = build(Path(tmp), name == "lamps")
            if parser.parse_args().write:
                dest.write_text(result, encoding="utf-8", newline="\n")
            if dest.read_text(encoding="utf-8") != result:
                raise SystemExit(f"Code mismatch for {dest.name}")
            print(dest.name, "matches panel.c")
