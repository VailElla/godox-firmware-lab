"""Compile the X3 Pro S controls without a device image or pairing data."""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import tempfile
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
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
    ASSERT(. <= {END:#x}, "X3 Pro S controls do not fit")
    /DISCARD/ : {{ *(.comment) *(.ARM.exidx*) *(.ARM.extab*) }}
}}
"""


def generate(directory: Path) -> str:
    linker = directory / "controls.ld"
    elf = directory / "controls.elf"
    binary = directory / "controls.bin"
    linker.write_text(LINKER, encoding="ascii")
    subprocess.run(
        [
            "arm-none-eabi-gcc", "-std=c11", "-Os", "-Wall", "-Wextra", "-Werror",
            "-ffreestanding", "-mcpu=cortex-m33", "-mthumb", "-mfloat-abi=soft",
            "-fno-builtin", "-fno-stack-protector", "-nostdlib", "-Wl,--build-id=none",
            "-fstack-usage", "-T", linker, SOURCE, "-o", elf,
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
        raise ValueError("Invalid X3 Pro S controls")
    source = SOURCE.read_text(encoding="utf-8").encode("utf-8")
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
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Replace the precompiled module")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        result = generate(Path(tmp))
    if args.write:
        MODULE.write_text(result, encoding="utf-8", newline="\n")
    elif result != MODULE.read_text(encoding="utf-8"):
        raise SystemExit("Controls differ. Check compiler version or rebuild with --write.")
    print("X3 Pro S module matches controls.c")


if __name__ == "__main__":
    main()
