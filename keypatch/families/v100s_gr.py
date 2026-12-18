"""TX Gr controls for V100S V1.06 with the RC9 baseline only."""

from __future__ import annotations

import hashlib
import struct

OPTION = {
    "id": "tx_gr_scroll",
    "label": "主控 Gr 选组与单组调节（实验）",
    "default": False,
    "filename_tag": {True: "grcontrols"},
    "desc": "在主控 Gr 列表上滑到底，点 ☰ ± 选择 A–F 和 1、2、3。点组内数值调功率、"
    "焦距、造型灯亮度和色温。轻点功率切换模式，A–E 支持 TTL。轻点亮度条开关外灯造型灯。"
    "保留状态栏，快捷键移入设置菜单。新增组默认关闭。仅兼容的外灯可用 1/8192。",
}

# Each operation replaces one four-byte instruction or one Thumb pointer.
# Apply and verify against the unmodified bytes of the RC9 image.
HOOKS = (
    (0x080BD3FE, "00f005f8", "bl", "gr_mount"),
    (0x08036038, "4df024ba", "b", "gr_event"),
    (0x0807F5C8, "bbf7d4ff", "bl", "gr_list_target"),
    (0x0807F3EC, "b7f73cfc", "bl", "gr_zoom_view"),
    (0x080428C4, "5cf0e3fa", "bl", "gr_menu"),
    (0x080BDEA6, "00f015f8", "bl", "gr_step"),
    (0x080BDEBE, "00f009f8", "bl", "gr_step"),
    (0x0803EDA0, "759c0208", "ptr", "gr_encoder"),
    (0x080183B6, "85f04dbc", "b", "gr_deferred"),
    (0x08014C72, "88f0f3bf", "b", "gr_wire"),
    (0x080BDE3A, "00f013f8", "bl", "gr_sync_e"),
    (0x080191B6, "581cc3b2", "b", "gr_shoe"),
    (0x08019920, "99f80a00", "b", "gr_preflash"),
    (0x08019B14, "681cc5b2", "b", "gr_exposure"),
    (0x08015372, "19f061fe", "bl", "gr_load"),
    (0x0800BF3A, "73f0a9bb", "b", "gr_pack"),
    (0x0800C6F0, "26480570", "b", "gr_reset"),
)


def patches() -> list[tuple[int, bytes, bytes, str]]:
    from .cm4_v100 import _t_branch_w, _t_movw
    from .v100s_gr_code import CODE, CODE_SHA256, ENTRIES, START

    if (
        START != 0x080C2000
        or not 0 < len(CODE) <= 0x4000
        or hashlib.sha256(CODE).hexdigest() != CODE_SHA256
    ):
        raise ValueError("V100S Gr 代码长度、位置或校验值错误")
    if set(ENTRIES) != {name for _, _, _, name in HOOKS}:
        raise ValueError("V100S Gr 入口与钩子不匹配")
    result = [
        (START, b"\xff" * len(CODE), CODE, "V100S TX Gr 选组、A–E TTL、调光、造型灯和焦距"),
        (0x0809F0AE, bytes.fromhex("4ff61861"), _t_movw(1, 0xFD18), "V100S TX Gr 预留 256 字节 CCM"),
    ]
    for address, before, kind, name in HOOKS:
        target = ENTRIES[name]
        if target & 1 or not START <= target < START + len(CODE):
            raise ValueError(f"V100S Gr 入口地址无效 {name}")
        if kind == "ptr":
            replacement = struct.pack("<I", target | 1)
        elif kind in ("b", "bl"):
            replacement = _t_branch_w(address, target, kind == "bl")
        else:
            raise ValueError(f"未知 Gr 钩子类型 {kind}")
        result.append((address, bytes.fromhex(before), replacement, "V100S TX Gr " + name))
    return result
