"""Optional in-place controls for X3 Pro S V1.11, installed after the other layers."""

from __future__ import annotations

import hashlib
import struct

from .x3pro_family import _Asm

OPTION = {
    "id": "group_controls",
    "label": "单组同屏调节（实验）",
    "default": False,
    "filename_tag": {True: "group"},
    "desc": "单组页直接调焦距、造型灯亮度和色温。点亮度开关造型灯，M 档长按切换 PROP。"
            "可横滑、点加减或用拨轮。保留上下切组和独立 LED 闪光色温。",
}

BASE = 0x08020000
SIZE = 1_931_868
START = 0x081E0000
END = 0x081E8000

# The native tick entry is shared with the preset wrapper. Intercept its
# prologue, leaving both patched timer slots and their call chains intact.
HOOKS = (
    (0x080B95A4, "2d470808", "ptr", "ui_setup"),
    (0x080B9618, "155d0808", "ptr", "ui_group"),
    (0x080B95B0, "bd4e0808", "ptr", "ui_click"),
    (0x080B95B4, "8d3e0808", "ptr", "ui_drag"),
    (0x08085678, "2de9f84f", "b", "ui_tick"),
    (0x08027356, "0ff2080c", "b", "ui_press"),
    (0x08028872, "684b1a78", "b", "ui_next"),
    (0x0802921E, "1a78002a", "b", "ui_prev"),
)


def patches() -> list[tuple[int, bytes, bytes, str]]:
    from . import x3pros_group_code as module

    code, entries = module.CODE, module.ENTRIES
    if (module.START != START or not 0 < len(code) <= END - START
            or hashlib.sha256(code).hexdigest() != module.CODE_SHA256
            or set(entries) != {name for _, _, _, name in HOOKS}):
        raise ValueError("X3 Pro S 单组调节模块与入口不匹配")
    result = [(START, b"\xff" * len(code), code, "单组同屏调节")]
    for address, before, kind, name in HOOKS:
        target = entries[name]
        if target & 1 or not START <= target < START + len(code):
            raise ValueError(f"单组调节入口地址无效 {name}")
        if kind == "ptr":
            replacement = struct.pack("<I", target | 1)
        elif kind == "b":
            branch = _Asm(address)
            branch.b_w(target)
            replacement = branch.build()
        else:
            raise ValueError(f"未知的单组调节入口类型 {kind}")
        result.append((address, bytes.fromhex(before), replacement, name))
    return result


def apply(image: bytes, log: list[dict]) -> bytes:
    """The caller has already verified the exact S image and base options."""
    if len(image) != SIZE:
        raise ValueError("X3 Pro S 单组调节镜像大小不符")
    buf = bytearray(image)
    for address, before, after, name in patches():
        offset = address - BASE
        if len(before) != len(after) or buf[offset:offset + len(before)] != before:
            raise ValueError(f"X3 Pro S 单组调节地址冲突 0x{address:08X} ({name})")
        buf[offset:offset + len(before)] = after
        log.append({
            "addr": address, "offset": offset, "before": before[:4].hex(" "),
            "after": after[:4].hex(" "), "desc": f"X3 Pro S 单组调节 {name}",
        })
    return bytes(buf)


def verify_and_restore(image: bytes, enabled: bool | None) -> tuple[bytes, list[tuple[bool, str]]]:
    """Check every byte before removing this layer for the base verifier."""
    if len(image) != SIZE:
        return image, [(False, "X3 Pro S 固件长度不符")]
    detected = image[START - BASE:START - BASE + 4] != b"\xff" * 4
    if enabled is None:
        enabled = detected
    if not enabled:
        return image, [(False, "检测到未指定的单组调节模块")] if detected else []
    checks = []
    buf = bytearray(image)
    for address, before, after, name in patches():
        offset = address - BASE
        valid = image[offset:offset + len(after)] == after
        checks.append((valid, f"X3 Pro S 单组调节 0x{address:08X} {name}"))
        if valid:
            buf[offset:offset + len(before)] = before
    return bytes(buf), checks
