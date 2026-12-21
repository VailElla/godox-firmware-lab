"""Bounded AVR application extensions using the source IHEX address window.

The G1 base builder and verifier still run on the original-length image.
Keep its IHEX layout, header and untouched records, and add only full rows
before EOF in the last window. Do not extend the startup data copy.
"""

from __future__ import annotations

import hashlib
import struct
from zlib import crc32

import fri

EOF = b":00000001FF\r\n"
MAGIC = b"LFP1"
FOOTER = struct.Struct("<4sIIIHH")
RECORD = struct.Struct("<IB")


def extra_length(size):
    if size <= 0 or size % 16:
        raise ValueError("AVR extension must consist of whole 16-byte records")
    return size // 16 * 45


def _frame(info, ihex):
    return fri.encode_bytes(info["header16"] + hashlib.md5(ihex).digest() + ihex)


def _tail(info):
    text = info["ihex"]
    if info["base"] != 0 or not text.endswith(EOF):
        raise ValueError("Unexpected AVR start address or EOF")
    return text[: -len(EOF)]


def extend(data, extra, limit):
    added = extra_length(len(extra))
    info = fri.unpack_fri(data)
    start = len(info["payload"])
    end = start + len(extra)
    if end > limit or start % 2 or (start >> 16) != ((end - 1) >> 16):
        raise ValueError("AVR menu is outside the last program window")
    rows = bytearray(_tail(info))
    for offset in range(0, len(extra), 16):
        entry = (
            struct.pack(">BHB", 16, (start + offset) & 65535, 0)
            + extra[offset : offset + 16]
        )
        entry += bytes([-sum(entry) & 255])
        rows.extend(b":" + entry.hex().upper().encode("ascii") + b"\r\n")
    out = _frame(info, bytes(rows) + EOF)
    if (
        len(out) != len(data) + added
        or fri.unpack_fri(out)["payload"] != info["payload"] + extra
    ):
        raise ValueError("AVR program window changed")
    return out


def data_end(payload):
    """The emulator has no startup copy loop. Give it the same end as the MCU."""
    if len(payload) >= FOOTER.size:
        magic, end, _, _, count, _ = FOOTER.unpack_from(
            payload, len(payload) - FOOTER.size
        )
        if (
            magic == MAGIC
            and count
            and 0 < end < len(payload) - FOOTER.size
            and (len(payload) - end) % 16 == 0
        ):
            return end
    return len(payload)


def install(data, size, limit, options, program, report=None):
    profile = fri.unpack_fri(data)
    old = profile["payload"]
    payload = bytearray(old)
    code, ops = program(old)
    if not ops or not code or len(code) % 2:
        raise ValueError("Empty or unaligned AVR module")
    saved = bytearray()
    previous = 0
    for start, body in sorted(ops.items()):
        end = start + len(body)
        if start % 2 or not body or end % 2 or start < previous or end > len(old):
            raise ValueError(f"Invalid AVR menu hook at {start:#x}")
        previous = end
        before = old[start:end]
        saved.extend(RECORD.pack(start, len(body)) + before)
        payload[start:end] = body
        if report is not None:
            report.append(
                {
                    "addr": start,
                    "offset": start,
                    "desc": "C.Fn / A9",
                    "before": before.hex(" "),
                    "after": body.hex(" "),
                }
            )
    footer = FOOTER.pack(MAGIC, len(old), crc32(old), options, len(ops), len(saved))
    fence = size - len(footer) - len(saved)
    if len(code) > fence:
        raise ValueError(f"AVR menu needs {len(code)} bytes, available {fence}")
    extra = code.ljust(fence, b"\xff") + saved + footer
    if report is not None:
        report.append(
            {
                "addr": len(old),
                "offset": len(old),
                "desc": "C.Fn",
                "before": "",
                "after": f"+{size} B",
            }
        )
    return extend(fri.repack_fri(data, bytes(payload)), bytes(extra), limit)


def restore(data, size):
    info = fri.unpack_fri(data)
    image = info["payload"]
    start = len(image) - size
    if start <= 0 or data_end(image) != start:
        raise ValueError("Missing AVR settings footer")
    _, _, check, opts, count, total = FOOTER.unpack_from(
        image, len(image) - FOOTER.size
    )
    payload = bytearray(image[:start])
    stop = len(image) - FOOTER.size
    pos = stop - total
    prev = 0
    if pos < start:
        raise ValueError("Invalid AVR settings backup length")
    for _ in range(count):
        addr, n = RECORD.unpack_from(image, pos)
        pos += RECORD.size
        if not n or addr < prev or addr + n > start or pos + n > stop:
            raise ValueError("Invalid AVR settings backup address")
        payload[addr : addr + n] = image[pos : pos + n]
        prev = addr + n
        pos += n
    if pos != stop or crc32(payload) != check:
        raise ValueError("Damaged AVR settings backup")
    old = _frame(info, _tail(info)[: -extra_length(size)] + EOF)
    if fri.unpack_fri(old)["payload"] != image[:start]:
        raise ValueError("Source IHEX layout changed")
    return fri.repack_fri(old, bytes(payload)), opts
