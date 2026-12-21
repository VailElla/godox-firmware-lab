"""Lossless indexed rows and runtime controls for iT32 Test3 and iT32R Test5."""

from __future__ import annotations

import hashlib
import struct
from collections import Counter
from itertools import groupby
from typing import NamedTuple

import container

from .it32_panel_code import MODULES
from .x3pro_family import _Asm

F = 0x08000000
BASE = F + 0xC000


class Image(NamedTuple):
    data: int
    descriptor: int
    width: int
    height: int
    digest: str

    @property
    def size(self):
        return 1024 + self.width * self.height

    @property
    def start(self):
        return self.data + F + 1024

    @property
    def end(self):
        return self.data + F + self.size


# The original palettes, descriptors and source bytes stay local.
IMAGES = {
    "it32": (
        Image(
            0x82318,
            0x839C0,
            111,
            43,
            "26d680210cb7c6bbacb8695d789dd8abe68a8b390cb12db0cd69d60f4c119940",
        ),
        Image(
            0x97BBC,
            0x9B3AC,
            111,
            43,
            "cd32f9fa7ea06cca02320c2e6d49ebea6fcaa659bcd1ae1d1ce8363ecbcdf6bf",
        ),
        Image(
            0x8954C,
            0x8B04C,
            48,
            48,
            "eab41094fd5ba3508d01f831ac56753f31ee63da2a71b439972a0054df6cef94",
        ),
        Image(
            0x8A24C,
            0x8AF4C,
            48,
            48,
            "00626d2c87e61ae701aece7964c393779dca2bad904157ce9386ab21ee3800c0",
        ),
    ),
    "it32r": (
        Image(
            0x94034,
            0x956DC,
            111,
            43,
            "16c9198a5cec0e36c4525e6809f7e283f97a02bc8864ba03ce9c0801b2d341bd",
        ),
        Image(
            0x956E8,
            0x96D90,
            111,
            43,
            "7c810356b76818ddd6cca023e6502a1e5d9c04154691a1e03f299c6f858f4a39",
        ),
        Image(
            0x891C0,
            0x89EC0,
            48,
            48,
            "c5045b9e37011ecc246cf374677e11a5d7ec21dbd91ae5f9057ecb14b239a643",
        ),
        Image(
            0x89ECC,
            0x8ABCC,
            48,
            48,
            "3604fa9cfd3b67df6a085238c346274d8a9f5c09bc581721b39c13f6a22f9ff9",
        ),
    ),
}
ROW = {"it32": F + 0x48EB4, "it32r": F + 0x48E3C}


def pack(img, data):
    """Row offsets, then a reference line with deltas or run lengths."""
    w, h = img.width, img.height
    if len(data) != w * h:
        raise ValueError("iT32 pixel count")
    result = bytearray(2 * (h + 1))
    if w == 111:
        reference = bytes(Counter(data[i::w]).most_common(1)[0][0] for i in range(w))
        result.extend(reference)
    for y in range(h):
        struct.pack_into("<H", result, y * 2, len(result))
        row = data[y * w : (y + 1) * w]
        if w == 111:
            for x, c in enumerate(row):
                if reference[x] != c:
                    result.extend((x, c))
        else:
            for value, run in groupby(row):
                result.extend((sum(1 for _ in run), value))
    struct.pack_into("<H", result, h * 2, len(result))
    return bytes(result)


def unpack(img, data):
    w, h = img.width, img.height
    offsets = struct.unpack_from(f"<{h + 1}H", data)
    header = 2 * (h + 1)
    if offsets[0] != header + (w if w == 111 else 0) or offsets[-1] > len(data):
        raise ValueError("Invalid iT32 row offsets")
    result = bytearray()
    for i in range(h):
        a, b = offsets[i : i + 2]
        if b < a or (b - a) % 2:
            raise ValueError("Invalid iT32 row length")
        row = bytearray(data[header : header + w] if w == 111 else b"")
        for x, c in struct.iter_unpack("BB", data[a:b]):
            if w == 111:
                if x >= w:
                    raise ValueError("Invalid iT32 column")
                row[x] = c
            else:
                if not x or len(row) + x > w:
                    raise ValueError("Invalid iT32 run")
                row.extend(bytes([c]) * x)
        if len(row) != w:
            raise ValueError("Incomplete iT32 line")
        result.extend(row)
    return bytes(result)


def _controls(d, labels):
    r = d == "it32r"
    changes = []

    def redirect(pc, expected, name, link=False):
        a = _Asm(F + pc)
        (a.bl if link else a.b_w)(labels["it_" + name])
        changes.append((F + pc, bytes.fromhex(expected), a.build(), name))

    for name, a, b, old in (
        ("pack_low", 0x1486A, 0x147D6, "80f84d20"),
        ("pack_od", 0x14874, 0x147E0, "80f84e20"),
        ("read_low", 0x40A06, 0x4098E, "94f84d10"),
        ("read_od", 0x40A10, 0x40998, "94f84e10"),
        ("reset", 0x15358, 0x152BC, "89f81900"),
    ):
        redirect(b if r else a, old, name)
    if r:
        redirect(0x2690E, "75f0e7bc", "dispatch")
        redirect(0x8C45A, "17f0bafa", "service", True)
        redirect(0x261A2, "51480078", "visibility")
        redirect(0x300EA, "90480078", "number")
        redirect(0x59476, "7b48dbf8", "slider")
        changes.append(
            (F + 0x5947A, bytes.fromhex("1850"), bytes.fromhex("00bf"), "echo slider")
        )
        redirect(0x982D4, "0095c047", "header", True)
        redirect(0xA6E26, "01f057fe", "target", True)
        redirect(0xA6E3E, "01f04bfe", "target", True)
        redirect(0xA6E50, "02f0dbb9", "choose")
        redirect(0xA816C, "01f04db8", "choose")
    else:
        redirect(0xD338, "92f052fc", "factory", True)
        redirect(0x96724, "00f0aff8", "header", True)
        redirect(0x9637E, "00f019f8", "target", True)
        redirect(0x96396, "00f00df8", "target", True)
        redirect(0x963A0, "00f034f8", "choose", True)
        redirect(0x96582, "fff743ff", "choose", True)
    for name, a, b, plain, other in (
        ("send", 0x30B48, 0x30B40, "7af008bb", "5bf090bc"),
        ("repeat", 0x30BBC, 0x30BB0, "70b58c20", "70b58c20"),
        ("receive", 0x26DAA, 0x26DAE, "0a541b78", "0a541b78"),
        ("step", 0x2E504, 0x2E4E4, "6df0fcbf", "6df0c0be"),
        ("display", 0x20074, 0x20094, "7ef064bb", "7cf0cab8"),
    ):
        redirect(b if r else a, other if r else plain, name)
    # The display constructor must never mutate the stored request.
    before = bytes.fromhex("642804d9ff281cbf642088f80000")
    changes.append(
        (
            F + (0x20048 if r else 0x20028),
            before,
            bytes.fromhex("00bf" * 7),
            "retain request",
        )
    )
    site = F + (0x97F98 if r else 0xA46C6)
    original = bytes.fromhex("49f6b076c0f60a06" if r else "4bf63834c0f60a04")
    a = _Asm(site)
    a.bl(labels["it_labels"])
    a.mov(6 if r else 4, 0)
    changes.append((site, original, a.build() + bytes.fromhex("00bf"), "STEP label"))

    # Preserve the byte representation in the native lighting bank.
    # Reject an incompatible record before applying any of its groups.
    def change(a, old, new):
        changes.append((F + a, bytes.fromhex(old), bytes.fromhex(new), "scene bounds"))

    change(0x9F6F0, "642f88bf6427", "00bf" * 3)
    if r:
        change(0x9A878, "bcf1640f28bf6427bcf1820f88bf4627", "00bf" * 8)
        change(0x9A8FE, "642e28bf6420822e88bf4620", "00bf" * 6)
        for pc, v, key in (
            (0x9FDD8, "822f00f21581", "main_check"),
            (0x9FDEC, "822d00f20b81", "extra_check"),
        ):
            redirect(pc, v[:8], key)
            change(pc + 4, v[8:], "00bf")
        change(0x9FEB4, "e12c38bf6427", "ff2700bf00bf")
        change(0x9FF3E, "e12d38bf6427", "ff2700bf00bf")
        redirect(0xA93F4, "f6f758fc", "recall", True)
        change(0xA93F8, "0020", "00bf")
    else:
        change(0x94B2E, "642d28bf6427822d88bf4627", "00bf" * 6)
        change(
            0x94B78,
            "642e28bf6427822e03fa01f388bf4627",
            "00bf" * 4 + "03fa01f3" + "00bf" * 2,
        )
        change(0x94D82, "e12a38bf4ff0640e", "4ff0ff0e00bf00bf")
        redirect(0x94A1A, "017e3f29", "power_ok")
        redirect(0x948F2, "00f013fa", "recall", True)
    # Reconcile all rows together after both saved power preferences
    # are known. Do not clamp remote requests during initial unpack.
    change(0x23B62 if r else 0x23B4E, "642984bf64210ef80410", "00bf" * 5)
    redirect(0x23FA6 if r else 0x23F92, "7bf023b9" if r else "7bf02db9", "boot")
    change(
        0xA1524 if r else 0x9F218,
        "822801d9462002e0642888bf6420",
        "822804d9fe2802d046204ff0020c",
    )
    redirect(0xA15FC if r else 0x9F2F0, "822a27d8", "v2")
    change(0xA1842 if r else 0x9F4FC, "642b88bf6423", "00bf" * 3)
    redirect(0x8C48C if r else 0xAB17C, "1bf042f8" if r else "f7f760ff", "range", True)
    redirect(0x8C49A if r else 0xAB18A, "17f010fc" if r else "f8f7b3f8", "touch", True)
    redirect(0x1FE14 if r else 0x1FDF4, "05f800e0", "periodic")
    # Replace (focus + direction) % 5 with a seven-position loop.
    rd = "20" if r else "21"
    before = bytes.fromhex("04" + rd + "084443f234314143090c01eb8101401a")
    after = bytes.fromhex("06" + rd + "0844072828bf0738" + "00bf" * 4)
    changes.append((F + (0xA8138 if r else 0x96516), before, after, "dial"))
    return changes


def _parts(d, payload, reading=False):
    labels, banks = MODULES[d]
    free = {}
    changes = _controls(d, labels)
    for img in IMAGES[d]:
        start = img.start - BASE
        desc = struct.unpack_from("<3I", payload, F + img.descriptor - BASE)
        if desc != (img.height << 21 | img.width << 10 | 10, img.size, F + img.data):
            raise ValueError("iT32 resource descriptor")
        current = payload[start : img.end - BASE]
        pixels = unpack(img, current) if reading else current
        palette = payload[start - 1024 : start]
        if hashlib.sha256(palette + pixels).hexdigest() != img.digest:
            raise ValueError("iT32 original palette or index mismatch")
        packed = pack(img, pixels)
        if len(packed) >= len(pixels) or unpack(img, packed) != pixels:
            raise ValueError("iT32 image does not round-trip")
        block = bytearray(packed.ljust(len(pixels), b"\xff"))
        free[img.start] = (img.start + len(packed), img.end, block)
        changes.append((img.start, pixels, block, "indexed rows"))
    used = set()
    for addr, digest, code in banks:
        candidates = [
            (start, block)
            for start, (lo, hi, block) in free.items()
            if lo <= addr < addr + len(code) <= hi
        ]
        if len(candidates) != 1 or hashlib.sha256(code).hexdigest() != digest:
            raise ValueError("iT32 program bounds or checksum")
        start, block = candidates[0]
        if start in used:
            raise ValueError("iT32 duplicate region")
        used.add(start)
        block[addr - start : addr - start + len(code)] = code
    for entry in labels.values():
        if entry & 1 or not any(
            addr <= entry < addr + len(code) for addr, _, code in banks
        ):
            raise ValueError("iT32 entry mismatch")
    branch = _Asm(ROW[d])
    branch.b_w(labels["it_row"])
    changes.append((ROW[d], bytes.fromhex("60688068"), branch.build(), "row reader"))
    return changes


def transform(spec, image, reading=False):
    info = container.verify(image)
    if (
        len(image) != spec.file_size
        or not info["ok"]
        or info["name"] != spec.embedded_name
        or info["payload"] != spec.payload_size
    ):
        raise ValueError("iT32 input container")
    payload = image[: spec.payload_size]
    buf = bytearray(payload)
    log = []
    for addr, before, after, key in _parts(spec.device_id, payload, reading):
        off = addr - BASE
        if reading:
            before, after = after, before
        if (
            len(before) != len(after)
            or off < 0
            or off + len(before) > 0xA0000
            or buf[off : off + len(before)] != before
        ):
            raise ValueError(f"iT32 conflict 0x{addr:08x} {key}")
        buf[off : off + len(after)] = after
        log.append(
            {
                "addr": addr,
                "offset": off,
                "before": before[:4].hex(),
                "after": after[:4].hex(),
                "desc": "iT32 " + key,
            }
        )
    return container.build(bytes(buf), spec.embedded_name), log


def restore(spec, image):
    try:
        before, log = transform(spec, image, True)
    except (ValueError, struct.error) as exc:
        return image, [(False, f"iT32 runtime {exc}")]
    return before, [(True, entry["desc"] + f" 0x{entry['addr']:08x}") for entry in log]
