"""V100 RC9, V480 and V1 mid settings, language resources and object lifetimes (LVGL 8)."""

import base64
import struct
import zlib

from . import compact_preferences, ttl_labels
from .lvgl_menu_font import build_menu_font

DELETE = 33
MENU = 0x080C6000
SMALL = 0x080CA000
POWER = 0x080CD000
COMPACT = 0x08094000

# RC9 protocol string block, lv_mem_alloc, lv_mem_realloc, compact font.
# None of these addresses are shared with other speedlight families.
RC9 = {
    "v100s": (0x0804C2E0, 0x08039B50, 0x08039D3C, 0x08084B64),
    "v100c": (0x0804C110, 0x08039A04, 0x08039BF0, 0x08084BE8),
    "v100n": (0x0804B8D4, 0x08039230, 0x0803941C, 0x080840E0),
    "v100f": (0x0804C33C, 0x08039AE0, 0x08039CCC, 0x08084BD4),
    "v100o": (0x0804B670, 0x08038FE4, 0x080391D0, 0x08083E90),
}
# Scene entry after loading r5 (UI state), continuation, active screen,
# lv_obj_del. The N build has two in-line MOVs instead of the RC9 branch.
TRANSITION = {
    "v100s": (0x0801D168, 0x0809F814, 0x08031754, 0x0803ABAC),
    "v100c": (0x0801CEA8, 0x0809F898, 0x08031604, 0x0803AA60),
    "v100n": (0x0801C2A0, None, 0x08030E34, 0x0803A28C),
    "v100f": (0x0801D014, 0x0809F884, 0x080316E4, 0x0803AB3C),
    "v100o": (0x0801C3C8, 0x0809EB40, 0x08030BE8, 0x0803A040),
    # The compact panels also displace two MOVs. Their Settings root is
    # the pointer at UI + 0x50, not the one at +0x48 on the larger panel.
    "v480s": (0x0801D620, None, 0x08032474, 0x0803B8D0),
    "v480c": (0x0801D5BC, None, 0x080324B8, 0x0803B914),
    "v480n": (0x0801C73C, None, 0x080319F4, 0x0803AE50),
    "v480f": (0x0801D3F8, None, 0x08032270, 0x0803B6CC),
    "v480o": (0x0801C888, None, 0x080316A4, 0x0803AB00),
    "v1midn": (0x0801C40C, None, 0x080316E8, 0x0803AB44),
}


def _protocol_text():
    # The menu indexes the two rows in Chinese first, then in English.
    # A one-byte displacement skips '+' on each inactive option.
    data = bytearray()
    offsets = []
    for english in (False, True):
        for label in ttl_labels.buttons(english):
            offsets.append(len(data))
            data.extend(("+" + label + "\0").encode())
    if len(data) > 256:
        raise ValueError("V100 protocol captions exceed the byte offset table")
    return bytes(data), bytes(offsets)


def options(*, supports_gr=False):
    """Describe the controls actually exposed by RC9, preserving IDs and defaults."""
    from .cm4_v100 import make_speedlight_options

    captions = {
        "ui_redesign": (
            "顶栏无线密钥状态",
            "显示密钥、防护或告警。"
            + ("启用主控 Gr 选组后，请在设置里查看状态。" if supports_gr else ""),
        ),
        "touch_ui": (
            "触屏切换无线密钥与本机闪光",
            "点顶栏切换密钥和闪光模式（TTL、手动、频闪）。"
            + ("启用主控 Gr 选组后，使用设置里的整行按钮。" if supports_gr else ""),
        ),
        "led_flash_mode": (
            "造型灯闪光",
            "点顶栏的「灯」切换。引闪时点亮机内造型灯，曝光结束后熄灭并保留设定亮度。"
            + ("启用主控 Gr 选组后，入口移到设置里的「造型灯闪光」。" if supports_gr else ""),
        ),
        "anti_replay": (
            "抗重放保护",
            (
                "在设置里增加「抗重放」开关，初始为关。开启后会同时启用无线密钥。"
                "收发两端需使用匹配的密钥和保护设置。关闭无线密钥会暂停保护，保留开关偏好。"
            ),
        ),
    }
    result = []
    for opt in make_speedlight_options():
        # RC9 supplies the power range, groups and Direct EV TTL itself.
        if opt["id"] in ("unlock_1024", "overdrive_11", "native_ttl"):
            continue
        if opt["id"] != "tx_id":
            opt["label"], opt["description"] = captions[opt["id"]]
        result.append(opt)
    return result


def usage(*, supports_gr=False):
    return {
        "on": "在设置中点「无线密钥」开启密钥模式。点「抗重放」启用保护，出现红色「告警」时，点无线密钥只确认告警。",
        "toggle": "设置中有无线密钥、抗重放和关闭光控。TTL 发射和 TTL 接收分别设置。搭配未修改的灯时请选择标准原版协议。"
        + (
            "启用主控 Gr 选组后，本机闪光和造型灯闪光也可在这里切换。"
            if supports_gr
            else "开启触屏快捷键后也可点顶栏切换。"
        ),
        "indicator": "「已保护」表示抗重放生效。「已暂停」表示无线密钥已关，重新开启密钥即可恢复保护。"
        "英文界面对应 KEY、Anti-Replay、ON+AR、Paused 和 ATK。",
    }


def _glyphs(encoded):
    data = zlib.decompress(base64.b64decode(encoded))
    pos = 0
    while pos < len(data):
        code, advance, w, h, x, y, length = struct.unpack_from("<HBBBbbH", data, pos)
        pos += 9
        yield code, advance * 16, w, h, x, y, data[pos : pos + length]
        pos += length


def fonts(ext, payload, gr):
    from . import v100_menu_glyphs
    from .cm4_v100 import BASE

    entries = []
    resources = [
        (MENU, SMALL, ext.menu_font, 32, 6, v100_menu_glyphs.MENU),
        (SMALL, POWER, ext.ui_font, 26, 5, v100_menu_glyphs.SMALL),
    ]
    if not ext.is_v100:
        resources = [(COMPACT, 0x080A0000, ext.menu_font, 26, 5, v100_menu_glyphs.COMPACT)]
    if gr:
        resources.append((POWER, 0x080CE000, ext.menu_font, 56, 10, v100_menu_glyphs.POWER))
    for start, end, parent, height, baseline, glyphs in resources:
        desc, bitmap = struct.unpack_from("<II", payload, parent - BASE)
        shapes = {row[0]: row for row in _glyphs(glyphs)}
        if start == COMPACT:
            # Both fonts have the same 22 px em and 5 px baseline.
            for row in _glyphs(v100_menu_glyphs.SMALL):
                if chr(row[0]) in "发射接收标准仅自动线性":
                    shapes.setdefault(row[0], row)
        font = bytearray(
            build_menu_font(start, desc, bitmap, height, baseline, 4, tuple(sorted(shapes.values())))
        )
        struct.pack_into("<I", font, 20, parent)  # lv_font_t.fallback
        if start + len(font) > end:
            raise ValueError("菜单字形超出预留区")
        entries.append((start, b"\xff" * len(font), bytes(font), "中文菜单补充字形"))
    return entries


def localized(a, spec, dest, en, cn, tag):
    """Load a language-dependent pointer. The V100 language byte is zero for Chinese."""
    a.ldr_lit(dest, spec.settings_base)
    a.ldrb_i(dest, dest, spec.ext_sl.lang_off)
    a.cbz(dest, tag + "_cn")
    a.adr_str(dest, en)
    a.b(tag + "_ready")
    a.label(tag + "_cn")
    a.adr_utf8(dest, cn)
    a.label(tag + "_ready")


def emit_protocol(a, spec):
    ext = spec.ext_sl
    _, alloc, realloc, _ = RC9[spec.device_id]
    # RC9 gates two independent button rows on a single 8 KiB probe. If
    # fragmented, require the same total space in two simultaneous blocks.
    # Release one here. RC9 frees the returned block, including on its fast path.
    a.label("v100_probe_rows")
    a.push([4, 5, 6], lr=True)
    a.bl_abs(alloc)
    a.cbnz(0, "v100_probe_done")
    a.movw(0, 4096)
    a.bl_abs(alloc)
    a.cbz(0, "v100_probe_done")
    a.mov(4, 0)
    a.movw(0, 4096)
    a.bl_abs(alloc)
    a.mov(5, 0)
    a.mov(0, 4)
    a.movs_i(1, 0)
    a.bl_abs(realloc)
    a.mov(0, 5)
    a.label("v100_probe_done")
    a.pop([4, 5, 6], pc=True)

    a.label("v100_back_label")
    a.push([0, 1, 4], lr=True)
    a.ldr_lit(1, SMALL)
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_font)
    a.pop_w(0x4013)
    a.bw_abs(ext.lv_set_text)

    # Center both lines inside the same button. Keep LVGL's original
    # alignment of the label object and the entire button's touch area.
    a.label("v100_protocol_label")
    a.push([0, 1, 4], lr=True)
    a.movs_i(1, 2)  # LV_TEXT_ALIGN_CENTER
    a.movs_i(2, 0)
    a.bl_abs(ext.lv_text_align)
    a.pop_w(0x4013)
    a.bw_abs(ext.lv_set_text)

    a.label("v100_protocol_error")
    localized(a, spec, 1, "Save failed", "保存失败", "v100_save")
    a.bw_abs(ext.lv_set_text)
    a.flush_pool()
    a.align()
    a.label("v100_protocol_text")
    a.emit(_protocol_text()[0])
    a.align()


def emit_transition(a, spec):
    """Mirror HOME cleanup for direct Settings → TX before allocating the TX list."""
    ext = spec.ext_sl
    site, resume, screen, delete = TRANSITION[spec.device_id]
    a.label("v100_leave_settings")
    a.push_w(0x503F)  # r0..r5, r12, lr
    a.cmp_i(0, 1)
    a.bcond("ne", "v100_transition_done")
    a.ldrb_i(0, 5, 7)
    a.cmp_i(0, 3)
    a.bcond("ne", "v100_transition_done")
    a.ldrb_i(0, 5, 1)
    a.cbnz(0, "v100_transition_done")
    a.ldr_w_i(4, 5, ext.menu_cont_off)
    a.cbz(4, "v100_transition_done")
    a.mov(0, 4)
    a.bl_abs(ext.lv_is_valid)
    a.cbz(0, "v100_transition_done")
    a.movs_i(0, 0)
    a.bl_abs(screen)
    a.cbz(0, "v100_transition_done")
    for base, offset in ((5, 0x48 if ext.is_v100 else 0x50), (4, 4)):
        a.ldr_i(1, base, offset)
        a.cmp_r(0, 1)
        a.bcond("ne", "v100_transition_done")
    a.movs_i(1, 0)
    a.str_w_i(1, 5, ext.menu_cont_off)
    a.mov(0, 4)
    a.bl_abs(delete)
    a.label("v100_transition_done")
    a.pop_w(0x503F)
    if resume is None:
        a.mov(6, 0)
        a.mov(10, 1)
    a.bw_abs(resume or site + 4)


def patches(spec, labels):
    from .cm4_v100 import _t_bl, _t_bw

    entry, resume, _, _ = TRANSITION[spec.device_id]
    displaced = _t_bw(entry, resume) if resume else bytes.fromhex("06468a46")
    transition = (entry, displaced, _t_bw(entry, labels["v100_leave_settings"]), "返回主控前释放设置列表")
    if not spec.ext_sl.is_v100:
        return [transition]
    text, alloc, _, face = RC9[spec.device_id]
    ext = spec.ext_sl
    # The fixed RC9 string slot is too short for the same bilingual names
    # as the other controllers. Repoint its label base and all eight offsets.
    _, positions = _protocol_text()
    pointer = text + (0x10C if spec.device_id == "v100f" else 0x110)
    setter = pointer - 14
    offsets = text + (0x1A4 if spec.device_id in ("v100s", "v100c") else 0x1A0)
    patches = [
        transition,
        (setter, _t_bw(setter, ext.lv_set_text), _t_bw(setter, labels["v100_protocol_label"]),
         "V100 TTL 双行选项居中"),
        (pointer, struct.pack("<I", text), struct.pack("<I", labels["v100_protocol_text"]),
         "V100 TTL 收发协议中英文选项"),
        (offsets, bytes((0, 16, 33, 46, 68, 85, 98, 110)), positions, "V100 TTL 收发选项偏移"),
        (text - 0xC4, struct.pack("<I", face), struct.pack("<I", SMALL), "V100 TTL 收发选项字形"),
    ]
    for offset, original, replacement in (
        (-0x18E, alloc, "v100_probe_rows"),
        (0x136 if spec.device_id == "v100f" else 0x13A, ext.lv_set_text, "v100_back_label"),
        (-0x32, ext.lv_set_text, "v100_protocol_error"),
    ):
        site = text + offset
        patches.append(
            (site, _t_bl(site, original), _t_bl(site, labels[replacement]), "V100 " + replacement)
        )
    return patches


def on_delete(a, ext, callback):
    """Register on the object in r0. Delete runs before TLSF can reuse its address."""
    a.ldr_label(1, callback, thumb_bit=True)
    a.movs_i(2, DELETE)
    a.movs_i(3, 0)
    a.bl_abs(ext.lv_add_event_cb)


def emit_cleanup(a, ext, topbar, gr, ar_row, ar_value, *, ct=False):
    # An outgoing screen can be deleted *after* the next one has been built.
    # Compare the current target (+4 in the V100 event ABI) before clearing.
    if topbar:
        a.label("v100_badge_deleted")
        a.ldr_i(1, 0, 4)
        a.ldr_lit(0, ext.ext_sram)
        for slot in (4, 8, 12):
            done = f"v100_keep_badge_{slot}"
            a.ldr_i(2, 0, slot)
            a.cmp_r(1, 2)
            a.bcond("ne", done)
            a.movs_i(2, 0)
            a.str_i(2, 0, slot)
            a.label(done)
        a.bx_lr()

    # All extra menu objects belong to the same container. Its first
    # extension row is the owner token, including in builds without AR.
    a.label("v100_menu_deleted")
    a.ldr_i(1, 0, 4)
    a.ldr_lit(0, ext.ext_sram)
    a.ldr_i(2, 0, 0x14)
    a.cmp_r(1, 2)
    a.bcond("ne", "v100_keep_menu")
    a.movs_i(1, 0)
    for off in range(0x14, 0x34, 4):
        a.str_i(1, 0, off)
    if gr:
        for off in (4, 8, 12, 0x34, 0x38, 0x3C):
            a.str_i(1, 0, off)
    elif not ext.is_v100:
        for off in (0x34, 0x38, 0x3C):  # Shoot
            a.str_i(1, 0, off)
        for off in compact_preferences.POINTERS:
            a.str_w_i(1, 0, off)
        if ct:
            for off in (0x124, 0x128, 0x12C):  # V480 S CT row, value and title
                a.str_w_i(1, 0, off)
    a.str_w_i(1, 0, ar_row)
    a.str_w_i(1, 0, ar_value)
    a.label("v100_keep_menu")
    a.bx_lr()
    a.flush_pool()


def verify(spec, payload, labels, gr, check):
    """Exercise the emitted code at each mount's actual RC9 hook sites."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_LR as LR
    from unicorn.arm_const import UC_ARM_REG_PC as PC
    from unicorn.arm_const import UC_ARM_REG_R0 as R0
    from unicorn.arm_const import UC_ARM_REG_R1 as R1
    from unicorn.arm_const import UC_ARM_REG_R5 as R5
    from unicorn.arm_const import UC_ARM_REG_R6 as R6
    from unicorn.arm_const import UC_ARM_REG_R10 as R10
    from unicorn.arm_const import UC_ARM_REG_SP as SP

    from .cm4_v100 import UC_SENTINEL, UC_STACK, _uc_create

    ext = spec.ext_sl
    ram, ui = ext.ext_sram, ext.menu_ui_struct
    entry, resume, screen, delete = TRANSITION[spec.device_id]
    stubs = [ext.lv_is_valid, screen, delete]
    alloc = realloc = None
    if ext.is_v100:
        _, alloc, realloc, _ = RC9[spec.device_id]
        stubs += [alloc, realloc]
    u = _uc_create(spec, payload, stubs)
    event, row, active = 0x20039000, 0x20039100, 0x20039200

    def write(addr, value):
        u.mem_write(addr, struct.pack("<I", value))

    def run(addr, arg, end=UC_SENTINEL):
        u.reg_write(LR, UC_SENTINEL | 1)
        u.reg_write(R0, arg)
        u.emu_start(addr | 1, end, count=180)
        return u.reg_read(PC) == end and u.reg_read(SP) == UC_STACK

    # A delayed deletion from another screen must leave the whole new
    # screen intact. Match the owner and check all bytes, including flags.
    seed = bytes(range(256)) + bytes(range(84))
    slots = [*range(0x14, 0x34, 4), 0xC4, 0xC8]
    if gr:
        slots += [4, 8, 12, 0x34, 0x38, 0x3C]
    elif not ext.is_v100:
        slots += [0x34, 0x38, 0x3C, *compact_preferences.POINTERS]
        if spec.device_id == "v480s":
            slots += [0x124, 0x128, 0x12C]
    cases = [("v100_menu_deleted", slots)]
    if "v100_badge_deleted" in labels:
        cases.extend(("v100_badge_deleted", [off]) for off in (4, 8, 12))
    ok = True
    for label, refs in cases:
        u.mem_write(ram, seed)
        write(event + 4, row)
        ok &= run(labels[label], event) and u.mem_read(ram, len(seed)) == seed
        u.mem_write(event + 4, seed[refs[0] : refs[0] + 4])
        expected = bytearray(seed)
        for off in refs:
            expected[off : off + 4] = bytes(4)
        ok &= run(labels[label], event) and u.mem_read(ram, len(seed)) == expected
    check(ok, "只清除已销毁控件的引用，保留新页面、密钥和抗重放状态")

    def stub(uc, addr, _size, _ctx):
        if addr == alloc:
            requests.append(uc.reg_read(R0))
            uc.reg_write(R0, next(replies, 0))
        elif addr == realloc:
            freed.append((uc.reg_read(R0), uc.reg_read(R1)))
        elif addr == ext.lv_is_valid:
            uc.reg_write(R0, int(valid and uc.reg_read(R0) == row))
        elif addr == screen:
            uc.reg_write(R0, active)
        elif addr == delete:
            deleted.append((uc.reg_read(R0), bytes(uc.mem_read(ui + ext.menu_cont_off, 4))))

    u.hook_add(UC_HOOK_CODE, stub)
    if ext.is_v100:
        ok = True
        for result in ((row,), (0, row, active), (0, row, 0), (0, 0)):
            requests, freed, replies = [], [], iter(result)
            ok &= run(labels["v100_probe_rows"], 8192) and u.reg_read(R0) == result[-1]
            ok &= requests == [8192] + [4096] * (len(result) - 1)
            ok &= freed == ([(row, 0)] if len(result) == 3 else [])
        check(ok, "V100 协议行内存探测覆盖连续、分散及不足，临时块只释放一次")

    ok = True
    for case in (
        "owned",
        "busy",
        "other_scene",
        "other_target",
        "invalid",
        "no_row",
        "old_page",
        "other_parent",
    ):
        deleted = []
        valid = case != "invalid"
        target = 5 if case == "other_target" else 1
        menu = 0 if case == "no_row" else row
        u.mem_write(ui + 1, bytes([case == "busy"]))
        u.mem_write(ui + 7, bytes([5 if case == "other_scene" else 3]))
        write(ui + ext.menu_cont_off, menu)
        write(ui + (0x48 if ext.is_v100 else 0x50), event if case == "old_page" else active)
        write(row + 4, event if case == "other_parent" else active)
        u.reg_write(R5, ui)
        u.reg_write(R1, 0x7E)
        ok &= run(entry, target, resume or entry + 4)
        ok &= u.reg_read(R0) == target and u.reg_read(R1) == 0x7E and u.reg_read(R5) == ui
        if resume is None:  # V100N and compact panels displace two MOVs
            ok &= u.reg_read(R6) == target and u.reg_read(R10) == 0x7E
        ok &= deleted == ([(row, bytes(4))] if case == "owned" else [])
        keep = 0 if case == "owned" else menu
        ok &= u.mem_read(ui + ext.menu_cont_off, 4) == struct.pack("<I", keep)
    check(ok, "直返主控仅释放当前设置列表，切页中或对象不匹配时保留")
