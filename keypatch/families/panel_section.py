"""Reversible ARM application sections. Preserve the native verifier and input size."""

from __future__ import annotations

import struct
from collections.abc import Callable
from dataclasses import dataclass
from zlib import crc32

from common import normalize_options
from dfuse import unpack_dfu

from families.panel_image import resize

HEADER = struct.Struct("<4sHHI")


@dataclass(frozen=True)
class Section:
    magic: bytes
    source_size: int
    size: int
    base: int
    end: int
    dfu: bool
    build: Callable[[bytes, int, int], tuple[bytes, dict[int, bytes]]]
    pack: Callable[[dict], int]
    detect: Callable[[int], dict]

    def split(self, data):
        return unpack_dfu(data)["payload"] if self.dfu else data

    def join(self, data, body):
        return resize(data, bytes(body)) if self.dfu else bytes(body)

    def install(self, data, mask, report=None):
        payload = self.split(data)
        start = self.base + len(payload)
        page = 2048 if self.dfu else 1024
        if (
            len(data) != self.source_size
            or start % 4
            or self.size % 4
            or ((start + self.size + page - 1) & -page) > self.end
        ):
            raise ValueError("Panel outside application range")
        body = bytearray(payload)
        code, ops = self.build(payload, start, mask)
        undo = bytearray()
        previous = 0
        for addr, replacement in sorted(ops.items()):
            i = addr - self.base
            stop = i + len(replacement)
            if not replacement or i < previous or stop > len(payload) or addr % 2:
                raise ValueError(f"Overlapping or invalid panel hook {addr:#x}")
            old = payload[i:stop]
            previous = stop
            undo.extend(struct.pack("<IB", i, len(old)) + old)
            body[i:stop] = replacement
            if report is not None:
                report.append(
                    {
                        "addr": addr,
                        "offset": i,
                        "before": old.hex(),
                        "after": replacement.hex(),
                        "desc": "C.Fn / RX",
                    }
                )
        tail = undo + HEADER.pack(self.magic, mask, len(undo), crc32(payload))
        if not code or not ops or len(code) + len(tail) > self.size:
            raise ValueError("Panel exceeds its reserved section")
        if report is not None:
            report.append(
                {
                    "addr": start,
                    "offset": len(payload),
                    "before": "",
                    "after": f"{self.size} B",
                    "desc": "C.Fn TTL receive preference / local range",
                }
            )
        result = self.join(
            data, body + code.ljust(self.size - len(tail), b"\xff") + tail
        )
        if len(result) != self.source_size + self.size:
            raise ValueError("Unexpected complete application size")
        return result

    def restore(self, data):
        if len(data) != self.source_size + self.size:
            raise ValueError("Unexpected panel image length")
        payload = self.split(data)
        body = bytearray(payload[: -self.size])
        magic, mask, n, checksum = HEADER.unpack_from(
            payload, len(payload) - HEADER.size
        )
        if magic != self.magic or not 0 < n < self.size - HEADER.size:
            raise ValueError("Unexpected panel record")
        items = payload[-n - HEADER.size : -HEADER.size]
        at = previous = 0
        while at < n:
            i, w = struct.unpack_from("<IB", items, at)
            at += 5
            if not w or i < previous or i + w > len(body) or at + w > n:
                raise ValueError("Invalid panel restore entry")
            body[i : i + w] = items[at : at + w]
            previous = i + w
            at += w
        if crc32(body) != checksum:
            raise ValueError("Modified base application")
        return self.join(data, body), mask

    def apply(self, device, legacy, data, key, options):
        opts = normalize_options(device, options)
        base, report = legacy(data, key, options=opts)
        return self.install(base, self.pack(opts), report), report

    def verify(self, device, legacy, data, key, options):
        try:
            base, mask = self.restore(data)
            opts = normalize_options(device, self.detect(mask) | dict(options or {}))
            if mask != self.pack(opts) or self.install(base, mask) != data:
                raise ValueError("Panel or options differ from the build")
        except (ValueError, IndexError, AssertionError, struct.error) as exc:
            return [(False, str(exc))]
        return [(True, f"C.Fn / RX, +{self.size} B")] + legacy(base, key, options=opts)
