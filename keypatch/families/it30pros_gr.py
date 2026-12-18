"""Optional TX/Gr list for the iT30Pro S V1.07 application only.

Compose the overlay with the existing patch plan, before image validation and
packing. No compiler, external image, or USB driver is used at runtime.
"""

from __future__ import annotations

import hashlib
import struct

from .it30pros_gr_code import (
    ASSET_DATA,
    ASSET_SHA256,
    ASSETS,
    CODE,
    CODE_SHA256,
    ENTRIES,
    SLOTS,
    START,
)

OPTION = {
    "id": "tx_gr_scroll",
    "label": "主控 Gr 滑动选组（实验）",
    "default": False,
    "filename_tag": {True: "grscroll"},
    "desc": "主控 Gr 列表底部可选 A–F、1–3，或调用 P1–P4 外灯预设。首次储存、覆盖和删除都需确认。"
    "单组页轻点上方功率、TTL 补偿或 OFF 切换模式，横滑调节。轻点 LED 开关，横滑调亮度。ZOOM 显示 AUTO，点按锁定当前焦距或恢复自动。"
    "只有 A–E 可用 TTL，同时最多 3 组。F 和 1–3 仅支持 OFF、M。"
    "开启 1/1024 后兼容外灯可调至 1/8192。新增组默认 OFF。预设需手动应用，恢复出厂时清空。"
    "设置页增加拍摄模式、单触点、常亮灯管理和独立 TTL 收发选择。单触点限 M，关闭群拍。",
}

# Stock bytes, not the output of any particular personal enhancement build.
# Keep each complete original instruction span for the rollback check.
HOOKS = (
    (0x0804C8C4, "40214a20", "gr_menu_add", True),
    (0x0804CA58, "02f00cf9", "gr_menu_layout", True),
    (0x0804EC74, "3e484049", "gr_menu_title", False),
    (0x0801F124, "0cbf0b20bde8f081", "gr_menu_match", False),
    (0x0801F138, "0a2808d0", "gr_menu_action", False),
    (0x0801F160, "70792870", "gr_menu_done", True),
    (0x0801B71A, "a1f1b000", "gr_rx_policy", False),
    (0x0801063A, "b979dff80491", "gr_contact", False),
    (0x0801D1E2, "99f80000", "gr_camera", False),
    (0x0801D580, "03f058fa", "gr_shot_modes", True),
    (0x0801D5F0, "98f80500012802bf9af800000328f3f77dfc", "gr_shot_sync", True),
    (0x0801D664, "fbf770f8", "gr_shot_multi", True),
    (0x0801D676, "fbf767f8", "gr_shot_multi", True),
    (0x0801D6DA, "fbf735f8", "gr_shot_power", True),
    (0x0804CD42, "f9f781fa", "gr_mount", True),
    (0x0804CE8E, "cdf7bbfa", "gr_refresh", True),
    (0x08044B44, "d1f772ff", "gr_tick", True),
    (0x08045692, "d4f7b9fe", "gr_refresh", True),
    (0x0801C226, "bde8f087", "gr_tx_tail", False),
    (0x08030438, "0af010fb", "gr_hit", True),
    (0x08030464, "0af0fafa", "gr_hit", True),
    (0x08018760, "18bf09305870", "gr_wire", False),
    (0x08011094, "07f058fb", "gr_zoom", True),
    (0x08022AC6, "f9f77ff9", "gr_test", True),
    (0x0800E186, "80f84f107047", "gr_pack", False),
    # Replace the complete native erase + index reset + write(0) sequence.
    # The explicit factory reset and empty-settings recovery are untouched.
    (0x08016B2A, "f9f7c5fc2846657006f087ff", "gr_rollover", True),
    (0x08019144, "bde8f09f", "gr_boot_tail", False),
    (0x0800EA04, "bde8f08f", "gr_reset_tail", False),
    # Only the Gr instructions that share literals with other modes.
    (0x080493E2, "dff85080", "gr_power_r8", True),
    (0x0800E358, "c948ca4c", "gr_power_r4", True),
    (0x08014F70, "c248c34c", "gr_power_r4", True),
    (0x08039220, "10b50446", "gr_next", False),
    (0x08039328, "10b50446", "gr_prev", False),
    # Group-only detents and on-screen +/- use the OEM step outside Gr.
    (0x0800E366, "12f06bfd", "gr_step", True),
    (0x0800E384, "12f05cfd", "gr_step", True),
    (0x08014F7E, "0bf05fff", "gr_step", True),
    (0x08014FA0, "0bf04eff", "gr_step", True),
    (0x08019FB8, "06f042ff", "gr_step", True),
    (0x08019FC6, "06f03bff", "gr_step", True),
    (0x08019FFC, "06f020ff", "gr_step", True),
    (0x0801A01E, "06f00fff", "gr_step", True),
    (0x0801A584, "fcf722fb", "gr_mtx", True),
    (0x08045972, "d1f72bf9", "gr_mtx", True),
    (0x0801A91A, "914a0724", "gr_drag", False),
    (0x0804947E, "e9f7f5f9", "gr_track", True),
)

# Each literal below belongs to a TX Gr rendering or edit path. Layout
# asserted by groups.c. Keep the actual camera/radio/settings RAM untouched.
VIEW = [
    (
        0x20000581,
        0x2001FF00,
        [
            0x0801A0FC,
            0x0801A6A4,
            0x0801A044,
            0x0801AB58,
            0x0801AE6C,
            0x0801F7FC,
            0x08049444,
            0x0800E67C,
            0x08015278,
            0x08045878,
        ],
    ),
    (0x2000058C, 0x2001FF05, [0x0801A6BC, 0x0801A040, 0x0801AB70, 0x08045880]),
    (
        0x200005AC,
        0x2001FF0A,
        [0x0801A6B8, 0x0801A038, 0x0801AB5C, 0x08049468, 0x0800E688, 0x08015284, 0x08045C88],
    ),
    (0x200005C2, 0x2001FF0F, [0x0801AE70, 0x0801F800]),
    (0x200004BE, 0x2001FF14, [0x0801AE74, 0x0801F804]),
]


def bind_code(spec, symbols: dict[str, int]) -> bytes:
    """Resolve variable positions of shared routines in this build."""
    if spec.device_id != "it30pros" or spec.version != "V1.07" or not spec.ext:
        raise ValueError("Gr scroll requires iT30Pro S V1.07")
    ext = spec.ext
    if (
        ASSETS != 0x0809BB00
        or not 0 < len(ASSET_DATA) <= ext.ext_cave_va - ASSETS
        or hashlib.sha256(ASSET_DATA).hexdigest() != ASSET_SHA256
        or START != 0x080A2000
        or not 0 < len(CODE) <= 0x6000
        or START < ext.ext_cave_va
        or START + len(CODE) > ext.ext_cave_va + ext.ext_cave_size
        or hashlib.sha256(CODE).hexdigest() != CODE_SHA256
    ):
        raise ValueError("Invalid Gr code or flash range")
    if set(SLOTS) != {
        "cave_sbar_wrap",
        "cave_eep_pack_tail",
        "cave_eep_load_pop",
        "cave_fac_rst_pop",
        "cave_car_add_tiles",
        "cave_car_after_layout",
        "cave_car_click_same",
        "cave_car_title",
        "cave_nttl_rx",
    }:
        raise ValueError("Unexpected Gr relocation table")
    code = bytearray(CODE)
    for name, offset in SLOTS.items():
        target = symbols.get(name)
        if target is None and name == "cave_sbar_wrap":
            # UI, touch shortcuts and AR can all be disabled.
            target = ext.sbar_va
        elif target is None or not ext.ext_cave_va <= target < START:
            raise ValueError("Missing or invalid Gr continuation: " + name)
        if target % 2 or offset % 4 or offset < 0 or code[offset : offset + 4] != bytes(4):
            raise ValueError("Invalid Gr slot: " + name)
        struct.pack_into("<I", code, offset, target | 1)
    return bytes(code)


def integrate(spec, patches, symbols):
    """Return one non-overlapping plan for both apply() and verify()."""
    from .cm4_proii import BASE, t32_bl, t32_bw

    code = bind_code(spec, symbols)
    # Preserve the normal build's other functions and continuation addresses.
    # Never silently override a hook added by a different feature.
    replaced = {
        "gr_mount": "cave_sbar_wrap_tx" if "cave_sbar_wrap_tx" in symbols else "cave_sbar_wrap",
        "gr_wire": "cave_tx16_send_prop",
        "gr_menu_add": "cave_car_add_tiles",
        "gr_menu_layout": "cave_car_after_layout",
        "gr_menu_match": "cave_car_click_miss",
        "gr_menu_action": "cave_car_click_same",
        "gr_menu_title": "cave_car_title",
        "gr_rx_policy": "cave_nttl_rx",
        "gr_zoom": "cave_tx16_fire_sync",
        "gr_pack": "cave_eep_pack_tail",
        "gr_boot_tail": "cave_eep_load_pop",
        "gr_reset_tail": "cave_fac_rst_pop",
    }
    result = list(patches)
    by_offset = {offset: i for i, (offset, *_) in enumerate(result)}
    for va, signature, entry, link in HOOKS:
        offset = va - BASE
        old = bytes.fromhex(signature)
        target = ENTRIES[entry]
        if target % 2 or not START <= target < START + len(code):
            raise ValueError("Invalid Gr entry: " + entry)
        branch = t32_bl if link else t32_bw
        tail = b"\x00\xbf" * ((len(old) - 4) // 2)
        row = (offset, old, branch(va, target) + tail, "iT30Pro S TX Gr: " + entry)
        previous = symbols.get(replaced.get(entry))
        if previous is None:
            if offset in by_offset:
                raise ValueError(f"Unexpected existing hook at {va:#x}")
            result.append(row)
        else:
            index = by_offset.get(offset)
            if index is None or result[index][1:3] != (old, branch(va, previous) + tail):
                raise ValueError("Unexpected Gr hook to replace: " + entry)
            result[index] = row
    # Max native tile ID was 11, then 13 for KEY/OPT. The spacer is never
    # a valid focus. Match and replace the precise six-byte clamp.
    index = by_offset.get(0x0801F1F2 - BASE)
    if index is None or result[index][1:3] != (
        bytes.fromhex("0b2c84bf0b20"),
        bytes.fromhex("0d2c84bf0d20"),
    ):
        raise ValueError("Unexpected menu snap clamp")
    result[index] = (
        0x0801F1F2 - BASE,
        result[index][1],
        bytes.fromhex("122c84bf1220"),
        "Settings: last real tile",
    )
    result.append(
        (ASSETS - BASE, b"\xff" * len(ASSET_DATA), ASSET_DATA, "iT30Pro S: UI data and fonts")
    )
    for before, after, sites in VIEW:
        for va in sites:
            result.append(
                (
                    va - BASE,
                    struct.pack("<I", before),
                    struct.pack("<I", after),
                    "iT30Pro S TX Gr: visible row values",
                )
            )
    result.append(
        (
            START - BASE,
            b"\xff" * len(code),
            code,
            "iT30Pro S TX Gr: list, picker and remote controls",
        )
    )
    return result


def verify_slots(payload, check):
    """Exercise the actual send_prop entry with sparse, reordered and empty slots."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_LR,
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_R1,
        UC_ARM_REG_R2,
        UC_ARM_REG_SP,
    )

    from .cm4_proii import TX16_RAM_BASE, _make_uc

    cpu, end, sp = _make_uc(payload)
    frames = []

    def fifo(uc, addr, size, user):
        frames.append(bytes(uc.mem_read(0x2000040B, 4)))
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def send(slot, value):
        cpu.reg_write(UC_ARM_REG_R0, slot)
        cpu.reg_write(UC_ARM_REG_R1, 0xBC)
        cpu.reg_write(UC_ARM_REG_R2, value)
        cpu.reg_write(UC_ARM_REG_LR, end | 1)
        cpu.emu_start(0x08018749, end, count=1000)
        return cpu.reg_read(UC_ARM_REG_PC) == end and cpu.reg_read(UC_ARM_REG_SP) == sp

    cpu.hook_add(UC_HOOK_CODE, fifo, begin=0x080231DC, end=0x080231DC)
    cpu.mem_write(0x200003D8, b"\x03")
    cpu.mem_write(0x20000580, b"\x01")
    cpu.mem_write(TX16_RAM_BASE + 1, b"\x01")
    ok = True
    for mask, expected in ((0x29, (10, 13, 15)), (0x380, (1, 2, 3)), (0x280, (1, 3)), (0, ())):
        cpu.mem_write(TX16_RAM_BASE + 0x5C, struct.pack("<H", mask))
        for first in (0, 4, 6):
            cpu.mem_write(TX16_RAM_BASE, bytes([first]))
            frames.clear()
            for slot in (1, 2, 3):
                ok &= send(slot, 0x32)
            ok &= frames == [bytes((0xA9, wire, 0xBC, 0x32)) for wire in expected]
    check(ok, "Unicorn TX Gr 滑动选组，校验 A/D/F、1/2/3、1/3 及空清单的无线组号和空槽")
    if cpu.mem_read(0x08049400, 1) == b"\x65":
        # Directly exercise a live slot and the explicit D address used
        # outside the viewport. Never replace a mute or unrelated value.
        cpu.mem_write(TX16_RAM_BASE + 8, b"\x08\0")
        cpu.mem_write(TX16_RAM_BASE + 0x5C, b"\x08\0")
        cpu.mem_write(TX16_RAM_BASE + 0x13, b"\1")
        cpu.mem_write(0x2001FE00 + 3 * 6 + 5, b"\x82")
        frames.clear()
        ok = True
        for slot in (1, 0x8D):
            for value in (100, 0xFF, 50):
                ok &= send(slot, value)
        ok &= frames == [bytes((0xA9, 13, 0xBC, p)) for p in (130, 255, 50)] * 2
        check(ok, "Unicorn TX Gr 外灯 1/8192、关闭和普通功率的地址与参数")
