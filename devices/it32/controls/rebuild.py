"""Build the additional iT32 and iT32R Thumb code with Arm GCC 14.2.1."""

import argparse
import hashlib
import subprocess
import textwrap
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
MODULE = HERE.parents[2] / "keypatch/families/it32_panel_code.py"
SITES = {
    "it32": (
        (0x08082B80, 0x080839BD),
        (0x08098490, 0x08099261),
        (0x08089D50, 0x0808A24C),
        (0x0808AA50, 0x0808AF4C),
    ),
    "it32r": (
        (0x080948A0, 0x080956D9),
        (0x08095FC0, 0x08096D8D),
        (0x080899C0, 0x08089EC0),
        (0x0808A6D0, 0x0808ABCC),
    ),
}
FILES = ("rows.c", "control.c", "power.c", "radio.c")
BANKS = ("power", "control", "radio", "rows")


def assembly(board, tmp):
    ld, elf = tmp / "sections.ld", tmp / "controls.elf"
    parts = ["SECTIONS {"]
    for name, (start, end) in reversed(list(zip(BANKS, SITES[board]))):
        parts.extend(
            [
                f".{name} 0x{start:x} : {{ *{name}.o(.text* .rodata*) }}",
                f'ASSERT(SIZEOF(.{name})<=0x{end - start:x}, "budget for {name}")',
            ]
        )
    parts.extend(
        [
            ".extra : { *(.data* .bss* .text* .rodata*) *(COMMON) }",
            'ASSERT(SIZEOF(.extra)==0, "unexpected allocation")',
            "/DISCARD/ : { *(.comment .ARM.extab* .ARM.exidx*) }",
            "}",
        ]
    )
    ld.write_text("\n".join(parts), encoding="utf-8")
    cc = [
        "arm-none-eabi-gcc",
        "-Os",
        "-std=c11",
        "-mthumb",
        "-mcpu=cortex-m4",
        "-mfloat-abi=soft",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-stack-protector",
        "-Wall",
        "-Wextra",
        "-Werror",
        f"-DR_MODEL={int(board == 'it32r')}",
    ]
    objects = []
    for f in FILES:
        obj = tmp / (Path(f).stem + ".o")
        subprocess.run([*cc, "-c", HERE / f, "-o", obj], check=True)
        objects.append(obj)
    subprocess.run(
        [*cc, "-nostdlib", "-Wl,--build-id=none", "-T", ld, *objects, "-o", elf],
        check=True,
    )
    labels = {}
    for row in subprocess.check_output(
        ["arm-none-eabi-nm", "-n", elf], text=True
    ).splitlines():
        columns = row.split()
        if len(columns) == 3 and columns[1] == "T" and columns[2].startswith("it_"):
            labels[columns[2]] = int(columns[0], 16)
    lines = [f'    "{board}": (', "        {"]
    lines.extend(f'            "{k}": 0x{v:08X},' for k, v in sorted(labels.items()))
    lines.append("        },")
    lines.append("        (")
    for name, (start, end) in zip(BANKS, SITES[board]):
        out = tmp / (name + ".bin")
        subprocess.run(
            ["arm-none-eabi-objcopy", "-O", "binary", "-j", "." + name, elf, out],
            check=True,
        )
        data = out.read_bytes()
        if not data:
            continue
        if start + len(data) > end:
            raise RuntimeError(name)
        print(board, name, len(data), "free", end - start - len(data))
        lines.extend(
            [
                "            (",
                f"                0x{start:08X},",
                f'                "{hashlib.sha256(data).hexdigest()}",',
                "                bytes.fromhex(",
            ]
        )
        lines.extend(
            f'                    "{s}"' for s in textwrap.wrap(data.hex(), 88)
        )
        lines.extend(["                ),", "            ),"])
    return lines + ["        ),", "    ),"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    source = b"".join((HERE / f).read_bytes() for f in (*FILES, "controls.h"))
    lines = [
        '"""Generated iT32 controls only. See devices/it32/controls/rebuild.py."""',
        "",
        f'SOURCE_SHA256 = "{hashlib.sha256(source).hexdigest()}"',
        "MODULES = {",
    ]
    for board in SITES:
        with TemporaryDirectory() as d:
            lines.extend(assembly(board, Path(d)))
    result = "\n".join(lines + ["}", ""])
    if args.write:
        MODULE.write_text(result, encoding="utf-8", newline="\n")
    if MODULE.read_text(encoding="utf-8") != result:
        raise SystemExit("Unexpected iT32 module")


if __name__ == "__main__":
    main()
