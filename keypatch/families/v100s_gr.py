"""TX Gr controls for all five V100 RC9 baselines."""

from __future__ import annotations

import hashlib
import struct

from .control_code import expand
from .v100_gr_hooks import HEAP_LIMIT, HOOKS as MOUNT_HOOKS

OPTION = {
    "id": "tx_gr_scroll",
    "label": "主控 Gr 选组与单组调节（实验）",
    "default": False,
    "filename_tag": {True: "grcontrols"},
    "desc": "在主控 Gr 列表上滑到底，点 ☰ ± 选择 A–F 和 1、2、3。点组内数值调功率、"
    "焦距、造型灯亮度和色温。轻点功率切换模式，A–E 可选 TTL，测光位置按固件版本处理。轻点亮度条开关外灯造型灯。"
    "保留状态栏，快捷键移入设置菜单。新增组默认关闭。P1–P4 只存布光。LOW 与 OD 分开保存，首次均关。低档最远至 1/8192。",
}

# Each operation replaces one four-byte instruction or one Thumb pointer.
# Apply and verify against the unmodified bytes of the RC9 image.
HOOKS = MOUNT_HOOKS["v100s"]


def patches(device_id="v100s", *, standalone=False, strip=False) -> list[tuple[int, bytes, bytes, str]]:
    from .cm4_v100 import _t_branch_w, _t_movw
    if strip and not standalone:
        raise ValueError("The separate lamp strip requires stand-alone controls")
    if strip:
        from .v100s_strip_code import CODE, CODE_SHA256, ENTRIES, START, VARIANTS
    elif standalone:
        from .v100s_lamps_code import CODE, CODE_SHA256, ENTRIES, START, VARIANTS
    else:
        from .v100s_gr_code import CODE, CODE_SHA256, ENTRIES, START, VARIANTS

    if device_id not in MOUNT_HOOKS:
        raise ValueError(f"Unknown V100 layout: {device_id}")
    hooks = MOUNT_HOOKS[device_id]
    if strip:
        hooks = [row for row in hooks if row[-1] in ("gr_mount", "gr_deferred")]
    if (START != 0x080E0000 or not 0 < len(CODE) <= 0x8000
            or hashlib.sha256(CODE).hexdigest() != CODE_SHA256):
        raise ValueError("V100 Gr 代码长度、位置或校验值错误")
    code, entries = CODE, ENTRIES
    if device_id != "v100s":
        entries, digest, packed = VARIANTS[device_id]
        code = expand(CODE, packed, digest, 0x8000)
    if set(entries) != {name for _, _, _, name in hooks}:
        raise ValueError("V100 Gr 入口与钩子不匹配")
    result = [
        (START, b"\xff" * len(code), code, "V100 独立常亮灯" if strip else "V100 TX Gr 选组、分组 TTL 与 TCM、四槽预设、造型灯和焦距"),
        (HEAP_LIMIT[device_id], bytes.fromhex("4ff61861"), _t_movw(1, 0xFB18), "V100 TX Gr 预留 768 字节 CCM"),
    ]
    for address, before, kind, name in hooks:
        target = entries[name]
        if target & 1 or not START <= target < START + len(code):
            raise ValueError(f"V100 Gr 入口地址无效 {name}")
        if kind == "ptr":
            replacement = struct.pack("<I", target | 1)
        elif kind in ("b", "bl"):
            replacement = _t_branch_w(address, target, kind == "bl")
        else:
            raise ValueError(f"未知 Gr 钩子类型 {kind}")
        result.append((address, bytes.fromhex(before), replacement, "V100 TX Gr " + name))
    return result
