"""Independent protocol and output choices for the six compact LVGL speedlights.

On these builds the settings reader masks bytes 1 and 2 to 5 bits. Write an even
parity code above those bits. Zero matches a stock record. A single torn
bit or an erased field cannot enable linear transmission. The tail byte
and its optional V480 S color-temperature writer are left intact.
"""

from typing import NamedTuple

from . import ttl_labels as text

# Extension base, byte-1 store, byte-1 load, boot mask.
LAYOUT = {
    "v480s": (0x2005D210, 0x0800BCEA, 0x0802FD80, 0x08015348),
    "v480c": (0x2005D210, 0x0800B32A, 0x0802FDCC, 0x08014A98),
    "v480n": (0x2005D190, 0x0800B1A6, 0x0802F308, 0x08014AE4),
    "v480f": (0x2005D198, 0x0800B752, 0x0802FB8C, 0x08015622),
    "v480o": (0x2005D1E0, 0x0800B2B6, 0x0802EFC0, 0x08014B74),
    "v1midn": (0x2005D178, 0x0800B1AA, 0x0802EFFC, 0x080148E4),
}

# Below the S CT guard and above its three LVGL pointers, respectively.
TX, RX, LOW, OD = 0x118, 0x119, 0x11A, 0x11B
PANEL_STATE = 0x2005FC00
POINTERS = range(0x130, 0x148, 4)


class Row(NamedTuple):
    slot: int
    flag: int
    icon: str
    caption: tuple[str, str]
    off: tuple[str, str]
    on: tuple[str, str]


def rows(opts):
    if opts.get("native_ttl"):
        yield Row(
            0x130,
            TX,
            "T",
            (text.TX_EN, text.TX_CN),
            ("Std", "标准"),
            (text.LINEAR_EN, "线性"),
        )
    yield Row(
        0x13C,
        RX,
        "R",
        (text.RX_EN, text.RX_CN),
        (text.AUTO_EN, text.AUTO_CN),
        ("Std", text.STANDARD_ONLY_CN),
    )


def emit_storage(a, spec):
    ram, pack, unpack, _ = LAYOUT[spec.device_id]
    if ram != spec.ext_sl.ext_sram:
        raise ValueError("Mismatched settings memory")
    _pair(a, ram, "proto", pack, unpack, 1, TX)
    _pair(a, ram, "range", pack + 6, unpack + 6, 2, LOW)


def _pair(a, ram, tag, pack, unpack, offset, first):
    a.label(tag + "_pack")
    a.ldrb_i(1, 1, 0)
    a.and_i(1, 1, 31)
    a.push([2, 3, 4])
    a.ldr_lit(2, ram)
    a.ldrb_i(3, 2, 0x13)
    a.cmp_i(3, 0x5A)
    a.bcond("ne", tag + "_write")
    # bits 7:5 = parity, second option, first option
    a.ldrb_w_i(3, 2, first)
    a.ldrb_w_i(4, 2, first + 1)
    a.and_i(3, 3, 1)
    a.and_i(4, 4, 1)
    a.mov(2, 3)
    a.eors(2, 4)
    for reg, shift in ((2, 7), (3, 5), (4, 6)):
        a.lsls_i(reg, reg, shift)
        a.orrs(1, reg)
    a.label(tag + "_write")
    a.strb_i(1, 0, offset)
    a.pop([2, 3, 4])
    a.bw_abs(pack + 4)

    a.label(tag + "_unpack")
    a.ldrb_i(1, 0, offset)
    a.push([2, 3, 4])
    a.lsrs_i(3, 1, 5)
    a.lsrs_i(4, 3, 1)
    a.eors(4, 3)
    a.lsrs_i(2, 3, 2)
    a.eors(4, 2)
    a.and_i(4, 4, 1)
    a.cbz(4, tag + "_valid")
    a.movs_i(3, 0)
    a.label(tag + "_valid")
    a.ldr_lit(2, ram)
    a.and_i(4, 3, 1)
    a.strb_w_i(4, 2, first)
    a.lsrs_i(3, 3, 1)
    a.and_i(3, 3, 1)
    a.strb_w_i(3, 2, first + 1)
    a.pop([2, 3, 4])
    a.and_i(1, 1, 31)
    a.strb_i(1, 2, 0)
    a.bw_abs(unpack + 4)
    a.flush_pool()


def patches(device, labels, bw):
    _, pack, unpack, _ = LAYOUT[device]
    yield (
        pack,
        bytes.fromhex("09784170"),
        bw(pack, labels["proto_pack"]),
        "TTL preferences store",
    )
    yield (
        unpack,
        bytes.fromhex("41781170"),
        bw(unpack, labels["proto_unpack"]),
        "TTL preferences load",
    )

    yield (
        pack + 6,
        bytes.fromhex("09788170"),
        bw(pack + 6, labels["range_pack"]),
        "Output preferences store",
    )
    yield (
        unpack + 6,
        bytes.fromhex("81781170"),
        bw(unpack + 6, labels["range_unpack"]),
        "Output preferences load",
    )


def refresh(a, ext, controls, menu_text):
    for row in controls:
        prefix = f"protocol_{row.flag}_"
        for offset, name, next_name in ((4, "title", "value"), (8, "value", "end")):
            a.label(prefix + name)
            a.ldr_w_i(5, 4, row.slot + offset)
            a.cbz(5, prefix + next_name)
            a.mov(0, 5)
            a.bl_abs(ext.lv_is_valid)
            a.cbz(0, prefix + next_name)
            a.mov(0, 5)
            if offset == 4:
                menu_text(*row.caption, prefix + "caption")
            else:
                a.ldrb_w_i(1, 4, row.flag)
                a.cbz(1, prefix + "default")
                menu_text(*row.on, prefix + "alt")
                a.b(prefix + "end")
                a.label(prefix + "default")
                menu_text(*row.off, prefix + "base")
        a.label(prefix + "end")


def click(a, ext, controls):
    for row in controls:
        after = f"protocol_skip_{row.flag}"
        a.ldr_w_i(1, 0, row.slot)
        a.cbz(1, after)
        a.cmp_r(4, 1)
        a.bcond("ne", after)
        a.ldrb_w_i(1, 0, row.flag)
        a.eor_i(1, 1, 1)
        a.strb_w_i(1, 0, row.flag)
        a.ldr_lit(2, ext.save_flag_addr)
        a.movs_i(1, 1)
        a.strb_i(1, 2, 0)
        a.bl("upd_menu_rows")
        a.pop_w(0x81F0)
        a.label(after)


def verify_storage(spec, payload, check):
    """Execute both sites and validate the original boot-time mask."""
    from .cm4_v100 import BASE

    base, pack, unpack, mask = LAYOUT[spec.device_id]
    check(
        payload[mask - BASE : mask - BASE + 4] == bytes.fromhex("01f01f01"),
        "参数页第二字节原有低五位掩码",
    )
    check(
        payload[mask - BASE + 28 : mask - BASE + 32] == bytes.fromhex("10f01f00"),
        "第三字节低五位掩码",
    )
    _verify_pair(spec, payload, check, base, pack, unpack, TX, 1, "TTL 收发")
    _verify_pair(spec, payload, check, base, pack + 6, unpack + 6, LOW, 2, "弱光与 OD")


def _verify_pair(spec, payload, check, base, pack, unpack, first, offset, name):
    from unicorn.arm_const import UC_ARM_REG_LR as LR
    from unicorn.arm_const import UC_ARM_REG_PC as PC
    from unicorn.arm_const import UC_ARM_REG_R0 as R0
    from unicorn.arm_const import UC_ARM_REG_R1 as R1
    from unicorn.arm_const import UC_ARM_REG_R2 as R2
    from unicorn.arm_const import UC_ARM_REG_SP as SP

    from .cm4_v100 import PERSIST_MAGIC, UC_SENTINEL, UC_STACK, _uc_create

    page, mode = 0x20038000, 0x20038100
    u = _uc_create(spec, payload)
    u.mem_write(base + 0x13, bytes([PERSIST_MAGIC]))

    def run(where):
        u.reg_write(R0, page)
        u.reg_write(R1 if where == pack else R2, mode)
        u.emu_start(where | 1, where + 4, count=100)
        return (
            u.reg_read(PC) == where + 4
            and u.reg_read(SP) == UC_STACK
            and u.reg_read(LR) == UC_SENTINEL | 1
        )

    passed = True
    for flags, code in (
        (b"\x00\x00", 0),
        (b"\x01\x00", 5),
        (b"\x00\x01", 6),
        (b"\x01\x01", 3),
    ):
        for low in (0, 7, 31):
            u.mem_write(base + first, flags)
            u.mem_write(mode, bytes([low]))
            before = bytearray(range(80))
            u.mem_write(page, bytes(before))
            passed &= run(pack)
            before[offset] = (code << 5) | low
            passed &= u.mem_read(page, 80) == before
            for flip in (0, 32, 64, 128):
                u.mem_write(base + first, b"\xff\xff")
                u.mem_write(mode, b"\x00")
                u.mem_write(page + offset, bytes([before[offset] ^ flip]))
                passed &= run(unpack)
                passed &= (
                    u.mem_read(base + first, 2) == (bytes(2) if flip else flags)
                    and u.mem_read(mode, 1)[0] == low
                )
    check(passed, name + "四组合保存、原设置隔离与单比特损坏回退")
