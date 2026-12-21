"""Rebuild just the authored Thumb code. No firmware image or pairing key is used."""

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
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "keypatch")]
from control_build import variant
from families.v100_gr_hooks import HOOKS
from speedlite_cm4_native_ttl import V100_GROUP_METER, V100_HSS_METER
from targets import DEVICES, SYMBOLS, profile

SOURCE = HERE / "groups.c"
MODULE = HERE.parents[2] / "keypatch/families/v100s_gr_code.py"
START = 0x080E0000
END = 0x080E8000

LINKER = f"""SECTIONS {{
  . = {START:#x};
  .text : {{ *(.text*) *(.rodata*) }}
  .data : {{ *(.data*) *(.bss*) *(COMMON) }}
  ASSERT(SIZEOF(.data) == 0, "unexpected static RAM allocation")
  ASSERT(. <= {END:#x}, "Gr overlay too large")
  /DISCARD/ : {{ *(.comment) *(.ARM.exidx*) *(.ARM.extab*) }}
}}"""


def compile_groups(directory: Path, name):
    hw = profile(name)
    constants = {f"K_{key.upper()}": getattr(hw, key) for key in SYMBOLS}
    constants.update({f"MOUNT_{d[-1].upper()}": int(d == name) for d in DEVICES})
    constants.update(K_SHOT=hw.flash_state, K_RESET=hw.reset, K_GROUP_METER=V100_GROUP_METER, K_HIGH_METER=V100_HSS_METER,
                     FIRST_ROW=hw.first_row, NATIVE_COUNT=hw.native_count,
                     SHOE_ID={"v100n": 2, "v100f": 5, "v100o": 4}.get(name, 0))
    (directory / "layout.h").write_text(
        "".join(f"#define {key} {value:#x}\n" for key, value in constants.items()), encoding="ascii"
    )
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
            "-I",
            directory,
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
    code = binary.read_bytes()
    if not entries or not 0 < len(code) <= END - START:
        raise ValueError("Invalid overlay")
    if set(entries) != {row[-1] for row in HOOKS[name]}:
        raise ValueError(f"Wrong {name} entry set: {entries.keys()}")
    return entries, code


def generate(directory: Path) -> str:
    entries, code = compile_groups(directory, "v100s")
    variants = []
    for name in DEVICES:
        if name != "v100s":
            symbols, other = compile_groups(directory, name)
            variants.extend(variant(name, symbols, code, other))
    source = b"".join((HERE / filename).read_text(encoding="utf-8").encode("utf-8")
                      for filename in ("groups.c", "metering.h", "extra_meter.h", "scenes.h", "targets.py"))
    rows = [
        '"""Thumb code generated from devices/v100s/gr_controls/groups.c with rebuild.py.',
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
        "CODE = bytes.fromhex(",
        *(f'    "{line}"' for line in textwrap.wrap(code.hex(), 96)),
        ")",
        "",
        "VARIANTS = {",
        *variants,
        "}",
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
