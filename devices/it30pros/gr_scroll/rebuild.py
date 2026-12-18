"""Rebuild just the authored Thumb code. No firmware image or pairing key is used."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import struct
import subprocess
import tempfile
import textwrap

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "groups.c"
MODULE = HERE.parents[2] / "keypatch/families/it30pros_gr_code.py"
START = 0x080A2000
END = 0x080A4000

# Unique, deliberately non-encodable immediates. Require one word per symbol,
# even when a compiler version changes literal pool placement.
SYMBOLS = {
    "GR_SBAR": "cave_sbar_wrap",
    "GR_PACK": "cave_eep_pack_tail",
    "GR_LOAD": "cave_eep_load_pop",
    "GR_RESET": "cave_fac_rst_pop",
}
MARKERS = {name: 0x51AB0001 + 2 * i for i, name in enumerate(SYMBOLS)}
LINKER = f"""SECTIONS {{
  . = {START:#x};
  .text : {{ *(.text*) *(.rodata*) }}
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
            "-o",
            elf,
        ],
        check=True,
    )
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", elf, binary], check=True)
    nm = subprocess.check_output(["arm-none-eabi-nm", "-n", elf], text=True).splitlines()
    entries = {
        symbol: int(addr, 16)
        for addr, kind, symbol in map(str.split, nm)
        if kind == "T" and symbol.startswith("gr_")
    }
    code = bytearray(binary.read_bytes())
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

    source = SOURCE.read_text(encoding="utf-8").encode("utf-8")
    rows = [
        '"""Thumb code generated from devices/it30pros/gr_scroll/groups.c with rebuild.py.',
        "",
        "Only the original Gr implementation, no firmware image or user configuration.",
        "Regenerate with arm-none-eabi-gcc 14.2.1 -Os. Do not edit by hand.",
        '"""',
        "",
        f'SOURCE_SHA256 = "{hashlib.sha256(source).hexdigest()}"',
        f'CODE_SHA256 = "{hashlib.sha256(code).hexdigest()}"',
        f"START = {START:#010x}",
        "ENTRIES = {",
        *(f'    "{key}": {value:#010x},' for key, value in entries.items()),
        "}",
        "SLOTS = {",
        *(f'    "{key}": {value:#06x},' for key, value in slots.items()),
        "}",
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
