"""Rebuild the relocatable menu. No device image is required."""

import argparse
import hashlib
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import wrap

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "panel.S"
COMMON = HERE.parents[2] / "keypatch/families/studio_receiver.inc"
TARGET = HERE.parents[2] / "keypatch/families/studio_panel_code.py"


def build(directory):
    elf = Path(directory) / "panel.elf"
    raw = elf.with_suffix(".bin")
    subprocess.run(
        [
            "arm-none-eabi-gcc",
            "-mcpu=cortex-m0",
            "-mthumb",
            "-nostdlib",
            "-Wl,-Ttext=0,-e,render,--build-id=none",
            SOURCE,
            "-o",
            elf,
        ],
        check=True,
    )
    subprocess.run(
        ["arm-none-eabi-objcopy", "-O", "binary", "-j", ".text", elf, raw], check=True
    )
    symbols = subprocess.check_output(
        ["arm-none-eabi-nm", "-ng", elf], text=True
    ).splitlines()
    body = raw.read_bytes()
    names = {
        name: int(value, 16)
        for value, kind, name in map(str.split, symbols)
        if kind == "T" and int(value, 16) < len(body) and not name.startswith("_")
    }
    if not names or not body or len(body) % 4:
        raise ValueError("unexpected menu layout")
    return "\n".join(
        [
            '"""Generated from devices/ad400/controls/panel.S by rebuild.py."""',
            f'SOURCE_SHA256 = "{hashlib.sha256(SOURCE.read_bytes() + COMMON.read_bytes()).hexdigest()}"',
            f'SHA256 = "{hashlib.sha256(body).hexdigest()}"',
            "OFFSETS = {",
            *(f'    "{k}": {v},' for k, v in names.items()),
            "}",
            "CODE = bytes.fromhex(",
            *(f'    "{line}"' for line in wrap(body.hex(), 96)),
            ")",
            "",
        ]
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        result = build(tmp)
    if args.write:
        TARGET.write_text(result, encoding="utf-8", newline="\n")
    if TARGET.read_text(encoding="utf-8") != result:
        raise SystemExit("Rebuild the studio display menu after changing panel.S")
    print("Studio flash display menu matches panel.S")
