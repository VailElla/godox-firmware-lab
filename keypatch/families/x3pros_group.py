"""Optional in-place controls for the five X3 Pro mounts, installed after the other layers."""

from __future__ import annotations

import hashlib
import struct

import common
from . import x3pro_battery, x3pro_family, x3pro_panel, x3pro_scene
from .control_code import expand
from .x3pro_layout import LAYOUTS

OPTION = {
    "id": "group_controls",
    "label": "单组同屏调节（实验）",
    "default": False,
    "filename_tag": {True: "group"},
    "desc": "单组页直接调焦距、造型灯亮度和色温。点亮度开关造型灯，M 档长按切换 PROP。"
            "可横滑、点加减或用拨轮。保留上下切组。独立常亮灯管理开启时另有闪光色温。",
}

BASE = 0x08020000
SIZE = LAYOUTS["x3pros"].size
START = 0x081E0000
END = 0x081E8000

# The native tick entry is shared with the preset wrapper. Intercept its
# prologue, leaving both patched timer slots and their call chains intact.
HOOKS = LAYOUTS["x3pros"].hooks()


def patches(device_id="x3pros", *, lighting=False) -> list[tuple[int, bytes, bytes, str]]:
    if lighting:
        from . import x3pros_group_code as module
    else:
        from . import x3pros_plain_code as module

    if device_id not in LAYOUTS:
        raise ValueError(f"Unknown X3 Pro layout: {device_id}")
    hooks = LAYOUTS[device_id].hooks()
    code, entries = module.CODE, module.ENTRIES
    if (module.START != START or not 0 < len(code) <= END - START
            or hashlib.sha256(code).hexdigest() != module.CODE_SHA256):
        raise ValueError("X3 Pro 单组调节模块校验失败")
    if device_id != "x3pros":
        entries, digest, packed = module.VARIANTS[device_id]
        code = expand(code, packed, digest, END - START)
    if set(entries) != {name for _, _, _, name in hooks}:
        raise ValueError("X3 Pro 单组调节模块与入口不匹配")
    result = [(START, b"\xff" * len(code), code, "单组同屏调节")]
    for address, before, kind, name in hooks:
        target = entries[name]
        if target & 1 or not START <= target < START + len(code):
            raise ValueError(f"单组调节入口地址无效 {name}")
        if kind == "ptr":
            replacement = struct.pack("<I", target | 1)
        elif kind == "b":
            branch = x3pro_family._Asm(address)
            branch.b_w(target)
            replacement = branch.build()
        else:
            raise ValueError(f"未知的单组调节入口类型 {kind}")
        result.append((address, bytes.fromhex(before), replacement, name))
    return result


def apply(image: bytes, log: list[dict], device_id="x3pros") -> bytes:
    """The caller has already verified the exact image and base options."""
    if len(image) != LAYOUTS[device_id].size:
        raise ValueError("X3 Pro 单组调节镜像大小不符")
    buf = bytearray(image)
    lighting = x3pro_family.detect_led_prog(image, base=BASE)
    for address, before, after, name in patches(device_id, lighting=lighting):
        offset = address - BASE
        if len(before) != len(after) or buf[offset:offset + len(before)] != before:
            raise ValueError(f"X3 Pro 单组调节地址冲突 0x{address:08X} ({name})")
        buf[offset:offset + len(before)] = after
        log.append({
            "addr": address, "offset": offset, "before": before[:4].hex(" "),
            "after": after[:4].hex(" "), "desc": f"X3 Pro 单组调节 {name}",
        })
    return bytes(buf)


def verify_and_restore(image: bytes, enabled: bool | None, device_id="x3pros") -> tuple[bytes, list[tuple[bool, str]]]:
    """Check every byte before removing this layer for the base verifier."""
    if len(image) != LAYOUTS[device_id].size:
        return image, [(False, "X3 Pro 固件长度不符")]
    detected = image[START - BASE:START - BASE + 4] != b"\xff" * 4
    if enabled is None:
        enabled = detected
    if not enabled:
        return image, [(False, "检测到未指定的单组调节模块")] if detected else []
    checks = []
    buf = bytearray(image)
    lighting = x3pro_family.detect_led_prog(image, base=BASE)
    for address, before, after, name in patches(device_id, lighting=lighting):
        offset = address - BASE
        valid = image[offset:offset + len(after)] == after
        checks.append((valid, f"X3 Pro 单组调节 0x{address:08X} {name}"))
        if valid:
            buf[offset:offset + len(before)] = before
    return bytes(buf), checks


def device_dict(spec):
    device = x3pro_family.make_device_dict(spec)
    if LAYOUTS[spec.device_id].size != spec.image_size:
        raise ValueError("X3 Pro 单组调节版本不匹配")
    return {**device, "options": [*device["options"], OPTION, x3pro_battery.OPTION]}


def apply_device(spec, device, data, key, options):
    opts = common.normalize_options(device, options)
    enabled = opts.pop("group_controls")
    battery = opts.pop("devinfo_batt")
    patched, log = x3pro_family.apply(spec, data, key, options=opts)
    if battery:
        patched = x3pro_battery.install(spec, patched, log)
    patched = x3pro_panel.install(spec, patched, log)
    patched = x3pro_scene.install(spec, patched, log, x3pro_panel.ENTRIES["panel_main_screen"])
    if enabled:
        patched = apply(patched, log, spec.device_id)
    return patched, log


def verify_device(spec, device, patched, key, options):
    opts = common.normalize_options(device, options) if options is not None else None
    enabled = opts.pop("group_controls") if opts is not None else None
    base, checks = verify_and_restore(patched, enabled, spec.device_id)
    if not all(ok for ok, _ in checks):
        return checks
    base, scene_checks = x3pro_scene.restore(spec, base, x3pro_panel.ENTRIES["panel_main_screen"])
    checks.extend(scene_checks)
    if not all(ok for ok, _ in scene_checks):
        return checks
    base, panel_checks = x3pro_panel.restore(spec, base)
    checks.extend(panel_checks)
    if not all(ok for ok, _ in panel_checks):
        return checks
    battery = opts.pop("devinfo_batt") if opts is not None else None
    base, level = x3pro_battery.restore(spec, base, battery)
    if not all(ok for ok, _ in level):
        return checks + level
    return checks + level + x3pro_family.verify(spec, base, key, options=opts)
