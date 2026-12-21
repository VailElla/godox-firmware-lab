"""Optional TX/Gr list for all six iT30Pro applications.

Compose the overlay with the existing patch plan, before image validation and
packing. No compiler, external image, or USB driver is used at runtime.
"""

from __future__ import annotations

import hashlib
import struct

from .control_code import expand
from .it30pro_gr_hooks import HOOKS, VIEW
from .it30pros_gr_code import (
    ASSET_DATA,
    ASSET_SHA256,
    ASSETS,
    CODE,
    CODE_SHA256,
    ENTRIES,
    OTHER_ASSETS,
    SLOTS,
    START,
    VARIANTS,
)

OPTION = {
    "id": "tx_gr_scroll",
    "label": "主控 Gr 滑动选组（实验）",
    "default": False,
    "filename_tag": {True: "grscroll"},
    "desc": "主控 Gr 列表底部可选 A–F、1–3，或调用 P1–P4 外灯预设。首次储存、覆盖和删除都需确认。"
    "单组页轻点上方功率、TTL 补偿或 OFF 切换模式，横滑调节。轻点 LED 开关，横滑调亮度。ZOOM 显示 AUTO，点按锁定当前焦距或恢复自动。"
    "只有 A–E 可用 TTL，同时最多 3 组。F 和 1–3 仅支持 OFF、M。"
    "编入 1/1024 后可在设置中开启低功率扩展，外灯可请求至 1/8192。超频单独开启，1/1 仍可用。两项初始关。新增组默认 OFF。预设需手动应用，恢复出厂时清空。"
    "设置页增加拍摄模式、单触点、TTL 发射和 TTL 接收。独立常亮灯管理单独选配，不影响造型灯。初始和复位使用标准原版协议，精准线性需手动选择。单触点限 M，关闭群拍。",
}

OPTION_C = {**OPTION, "desc": OPTION["desc"].replace("最多 3 组", "最多 4 组")}
VERSIONS = {
    "it30pros": "V1.07", "it30proc": "V1.02", "it30pron": "V1.02",
    "it30prof": "V1.02", "it30proo": "V1.01", "it30prol": "V1.01",
}


def _bind(spec, symbols, standalone=False):
    """Select one checked application layout and resolve this build's continuations."""
    if standalone:
        from . import it30pros_lamps_code as module
    else:
        from . import it30pros_gr_code as module
    device = spec.device_id
    ext = spec.ext
    if device not in VERSIONS or VERSIONS[device] != spec.version or not ext:
        raise ValueError("Unsupported iT30Pro Gr image")
    if (
        ASSETS != 0x0809BB00
        or OTHER_ASSETS != 0x0809BE00
        or not 0 < len(module.ASSET_DATA) <= 0x080A0000 - ASSETS
        or hashlib.sha256(module.ASSET_DATA).hexdigest() != module.ASSET_SHA256
        or START != 0x080A1800
        or not 0 < len(module.CODE) <= 0x6800
        or hashlib.sha256(module.CODE).hexdigest() != module.CODE_SHA256
    ):
        raise ValueError("Invalid Gr code or flash range")
    # S shares the 32 KiB extension with the overlay. All other images
    # place their normal enhancements above the native TTL block.
    limit = ext.ext_cave_va + ext.ext_cave_size
    if device == "it30pros":
        if ext.ext_cave_va != 0x080A0000 or limit != 0x080A8000:
            raise ValueError("Invalid Gr extension")
        limit = START
        entries, slots, address, data, raw = module.ENTRIES, module.SLOTS, ASSETS, module.ASSET_DATA, module.CODE
    else:
        if ext.ext_cave_va < 0x080A8000 or limit != 0x080B4000:
            raise ValueError("Invalid Gr extension")
        entries, slots, asset_sha, asset_zip, code_sha, code_zip = module.VARIANTS[device]
        address = OTHER_ASSETS
        data = expand(module.ASSET_DATA, asset_zip, asset_sha, 0x080A0000 - address)
        raw = expand(module.CODE, code_zip, code_sha, 0x6800)
    if set(slots) != {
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
    code = bytearray(raw)
    for name, offset in slots.items():
        target = symbols.get(name)
        if target is None and name == "cave_sbar_wrap":
            # UI, touch shortcuts and AR can all be disabled.
            target = ext.sbar_va
        elif target is None or not ext.ext_cave_va <= target < limit:
            raise ValueError("Missing or invalid Gr continuation: " + name)
        if target % 2 or offset % 4 or offset < 0 or code[offset : offset + 4] != bytes(4):
            raise ValueError("Invalid Gr slot: " + name)
        struct.pack_into("<I", code, offset, target | 1)
    return bytes(code), entries, address, data


def bind_code(spec, symbols: dict[str, int]) -> bytes:
    return _bind(spec, symbols)[0]


def integrate(spec, patches, symbols, standalone=False):
    """Return one non-overlapping plan for both apply() and verify()."""
    from .cm4_proii import BASE, t32_bl, t32_bw

    code, entries, address, data = _bind(spec, symbols, standalone)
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
    for va, signature, entry, link in HOOKS[spec.device_id]:
        offset = va - BASE
        old = bytes.fromhex(signature)
        target = entries[entry]
        if target % 2 or not START <= target < START + len(code):
            raise ValueError("Invalid Gr entry: " + entry)
        branch = t32_bl if link else t32_bw
        tail = b"\x00\xbf" * ((len(old) - 4) // 2)
        row = (offset, old, branch(va, target) + tail, "iT30Pro TX Gr: " + entry)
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
    # KEY/OPT and five Gr settings follow 11 or 12 built-in tiles.
    # Never let the native snap handler focus the trailing spacer.
    def clamp(last):
        return bytes((last, 0x2C, 0x84, 0xBF, last, 0x20))

    count = spec.ext.car_n_items
    offset = spec.ext.car_snap_clamp_va - BASE
    index = by_offset.get(offset)
    if index is None or result[index][1:3] != (clamp(count - 1), clamp(count + 1)):
        raise ValueError("Unexpected menu snap clamp")
    result[index] = (offset, clamp(count - 1), clamp(count + 8), "Settings: last real tile")
    result.append((address - BASE, b"\xff" * len(data), data, "iT30Pro: UI data and fonts"))
    for before, after, sites in VIEW[spec.device_id]:
        for va in sites:
            result.append(
                (
                    va - BASE,
                    struct.pack("<I", before),
                    struct.pack("<I", after),
                    "iT30Pro TX Gr: visible row values",
                )
            )
    result.append(
        (
            START - BASE,
            b"\xff" * len(code),
            code,
            "iT30Pro TX Gr: list, picker and remote controls",
        )
    )
    return result


def standalone_header(spec, patches, symbols):
    """Install the lamp controls on the original settings layout, without Gr."""
    from . import it30pros_header_code as header
    from .cm4_proii import BASE, t32_bl, t32_bw

    did = spec.device_id
    if VERSIONS.get(did) != spec.version or not spec.ext:
        raise ValueError("Unrecognised lamp control layout")
    entries, digest, raw = header.MODULES[did]
    if (header.START != 0x080A5000 or not 0 < len(raw) <= 0x2000
            or hashlib.sha256(raw).hexdigest() != digest):
        raise ValueError("Lamp control image mismatch")
    append = symbols["cave_car_after_layout"]
    code = bytearray(raw)
    for marker, target in ((0x51AB0001, append | 1),
                           (0x51AB0003, int("cave_tx16_send_prop" in symbols))):
        token = struct.pack("<I", marker)
        if code.count(token) != 1 or code.index(token) % 4:
            raise ValueError("Lamp control binding lost")
        struct.pack_into("<I", code, code.index(token), target)
    result = list(patches)
    sites = {name: (a, bytes.fromhex(old)) for a, old, name, _ in HOOKS[did]}
    for hook, name in (("gr_menu_layout", "lamp_header"), ("gr_tx_tail", "lamp_tail")):
        va, before = sites[hook]
        dest = entries[name]
        if dest & 1 or not header.START <= dest < header.START + len(code):
            raise ValueError("Lamp entry outside header")
        found = [i for i, p in enumerate(result) if p[0] == va - BASE]
        if name == "lamp_header":
            if len(found) != 1 or result[found[0]][1:3] != (before, t32_bl(va, append)):
                raise ValueError("Settings layout was replaced")
            result[found[0]] = (va - BASE, before, t32_bl(va, dest), "Independent lamp header")
        else:
            if found or before != bytes.fromhex("bde8f087"):
                raise ValueError("TX poller tail changed")
            result.append((va - BASE, before, t32_bw(va, dest), "Deferred lamp control"))
    result.append((header.START - BASE, b"\xff" * len(code), bytes(code), "Settings lamp controls"))
    return result


def verify_slots(spec, payload, check, unlock_1024):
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

    ext = spec.ext
    first = ext.rx_grp_base
    fifo_va = ext.tx4_ldbuf_va - 0x1A
    cpu, end, sp = _make_uc(payload)
    frames = []

    def fifo(uc, addr, size, user):
        frames.append(bytes(uc.mem_read(ext.tx_buf_ram, 4)))
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def send(slot, value):
        cpu.reg_write(UC_ARM_REG_R0, slot)
        cpu.reg_write(UC_ARM_REG_R1, 0xBC)
        cpu.reg_write(UC_ARM_REG_R2, value)
        cpu.reg_write(UC_ARM_REG_LR, end | 1)
        cpu.emu_start(ext.send_a9_vas[0] | 1, end, count=1000)
        return cpu.reg_read(UC_ARM_REG_PC) == end and cpu.reg_read(UC_ARM_REG_SP) == sp

    cpu.hook_add(UC_HOOK_CODE, fifo, begin=fifo_va, end=fifo_va)
    cpu.mem_write(spec.rf_state_addr, b"\x03")
    cpu.mem_write(ext.mode_ram, b"\x01")
    cpu.mem_write(TX16_RAM_BASE + 1, b"\x01")
    ok = True
    cases = [(0x29, (10, 13, 15)), (0x380, (1, 2, 3)), (0x280, (1, 3)), (0, ())]
    if first == 0:
        cases.append((0x229, (10, 13, 15, 3)))
    for mask, expected in cases:
        cpu.mem_write(TX16_RAM_BASE + 0x5C, struct.pack("<H", mask))
        for page in (0, 4, 6):
            cpu.mem_write(TX16_RAM_BASE, bytes([page]))
            frames.clear()
            for slot in range(first, 4):
                ok &= send(slot, 0x32)
            ok &= frames == [bytes((0xA9, wire, 0xBC, 0x32)) for wire in expected]
    check(ok, "Unicorn TX Gr 滑动选组，校验 A/D/F、1/2/3、1/3 及空清单的无线组号和空槽")
    if unlock_1024:
        # Directly exercise a live slot and the explicit D address used
        # outside the viewport. Never replace a mute or unrelated value.
        cpu.mem_write(TX16_RAM_BASE + 8, b"\x08\0")
        cpu.mem_write(TX16_RAM_BASE + 0x5C, b"\x08\0")
        cpu.mem_write(TX16_RAM_BASE + 0x13, b"\1")
        cpu.mem_write(0x2001FE00 + 3 * 6 + 5, b"\x82")
        frames.clear()
        ok = True
        for slot in (first, 0x8D):
            for value in (100, 0xFF, 50):
                ok &= send(slot, value)
        ok &= frames == [bytes((0xA9, 13, 0xBC, 255))] * 6
        cpu.mem_write(0x2001FF94, bytes([32]))
        frames.clear()
        for slot in (first, 0x8D):
            for value in (100, 0xFF, 50):
                ok &= send(slot, value)
        ok &= frames == [bytes((0xA9, 13, 0xBC, p)) for p in (130, 255, 50)] * 2
        check(ok, "Unicorn TX Gr 外灯 1/8192、关闭和普通功率的地址与参数")
