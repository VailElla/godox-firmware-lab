"""Rebuild the X3 scene code with Arm GNU 14.2.1. No firmware input needed."""

import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile


HERE = Path(__file__).resolve().parent
DEST = HERE.parents[2] / "keypatch" / "families"
FLAGS = [
    "-std=c11", "-Os", "-Wall", "-Wextra", "-Werror", "-ffreestanding",
    "-mcpu=cortex-m4", "-mthumb", "-mfloat-abi=soft", "-fno-builtin",
    "-fno-stack-protector", "-nostdlib", "-Wl,--build-id=none",
]


def compile_module(directory, source, base, prefix, entry, lighting=1):
    elf = directory / "controls.elf"
    binary = directory / "controls.bin"
    script = directory / "controls.ld"
    script.write_text(
        "ENTRY(" + entry + ")\nSECTIONS {\n"
        f"  . = 0x{base:08x};\n"
        "  .text : { *(.text*) *(.rodata*) . = ALIGN(4); }\n"
        "  .bad : { *(.data*) *(.bss*) *(COMMON) }\n"
        '  ASSERT(SIZEOF(.bad) == 0, "unexpected RAM section")\n'
        "}\n"
    )
    subprocess.run(
        ["arm-none-eabi-gcc", *FLAGS, f"-DLIGHTING={lighting}", "-T", script, HERE / source, "-o", elf], check=True
    )
    subprocess.run(
        ["arm-none-eabi-objcopy", "-O", "binary", "-j", ".text", elf, binary], check=True
    )
    symbols = subprocess.check_output(["arm-none-eabi-nm", "-n", elf], text=True)
    exported = {}
    for line in symbols.splitlines():
        addr, kind, name = line.split()
        if kind == "T" and name.startswith(prefix):
            exported[name] = int(addr, 16)
    data = binary.read_bytes()
    if entry not in exported or any(not base <= v < base + len(data) for v in exported.values()):
        raise ValueError("invalid controls entry")
    return (
        f'"""Generated from devices/x3s/controls/{source} by rebuild.py."""\n\n'
        f"START = 0x{base:08X}\n"
        "ENTRIES = {\n"
        + "".join(f'    "{name}": 0x{va:08X},\n' for name, va in exported.items())
        + "}\n"
        + f'SHA256 = "{hashlib.sha256(data).hexdigest()}"\n'
        + "CODE = bytes.fromhex(\n"
        + "".join(f'    "{data[i:i+48].hex()}"\n' for i in range(0, len(data), 48))
        + ")\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    modules = (
        ("x3_detail_code.py", "detail.c", 0x080F5120, "x3d_", "x3d_cards"),
        ("x3_zoom_code.py", "detail.c", 0x080F5120, "x3d_", "x3d_cards", 0),
        ("x3_meter_code.py", "meter.c", 0x080F3A20, "x3m_", "x3m_done"),
        ("x3_power_code.py", "power.c", 0x080EE600, "x3p_", "x3p_enforce"),
        ("x3_group_code.py", "groups.c", 0x080F2880, "x3g_", "x3g_place"),
        ("x3_scene_code.py", "scenes.c", 0x080F4040, "preset_", "preset_active"),
        ("x3_plain_scene_code.py", "scenes.c", 0x080F4040, "preset_", "preset_active", 0),
    )
    with tempfile.TemporaryDirectory() as directory:
        for name, *params in modules:
            result = compile_module(Path(directory), *params)
            dest = DEST / name
            if args.write:
                dest.write_text(result)
            elif dest.read_text() != result:
                raise SystemExit(f"{name} does not match its source")
            print(f"{name} matches {params[0]}")


if __name__ == "__main__":
    main()
