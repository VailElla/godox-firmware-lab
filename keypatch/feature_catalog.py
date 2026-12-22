"""Device capabilities used by Studio, the simulator, Android and build tools.

Membership uses registered image ids. A flash can be a transmitter as well as
a receiver. A selectable protocol, a compiled codec and a measurement channel
are three different things. Unknown targets get no inferred capabilities.
"""
from __future__ import annotations


def _ids(names: str) -> frozenset[str]:
    return frozenset(names.split())


X3 = _ids("x3c x3n x3s x3f x3o x3l")
X3_PRO = _ids("x3pro x3pron x3pros x3prof x3proo")
XPRO_II = _ids("xpro2c xpro2n xpro2s xpro2f xpro2o xpro2l")
XPRO = _ids("xproc xpron xpros xprof xproo xprop")
X2T = _ids("x2tc x2ts x2tc_z01 x2tn_z01 x2tc_v1 x2tn x2ts_v1 x2tf x2to x2tp")
X1T = _ids("x1tc x1ts x1tn x1tf x1to")
RELAY = _ids("x1rc x1rn x1rs x1rc_g1 x1rn_g1 x1rs_g1 xr xrs")
V100 = _ids("v100c v100n v100s v100f v100o")
V480 = _ids("v480c v480s v480n v480f v480o v1midn")
IT30 = _ids("it30proc it30pros it30pron it30prof it30proo it30prol")
IT32 = _ids("it32 it32r")
X5 = IT32 | {"it32_wz"}
V1_PRO = _ids("v1proc v1pron v1pros v1prof v1proo")
V860_III = _ids("v860iiic v860iiis v860iiin v860iiif v860iiio")
DOT = V1_PRO | V860_III | _ids("v1c v1s v1n v1f v1o v1p")
AVR = _ids("v860iic v860iin v860iis v860iif v860iio tt685c tt685n tt685s tt685f tt685o ad360iic ad360iin")
COMPACT = _ids("tt350c tt350n tt350s tt350f tt350o tt350p v350c v350n v350s v350f v350o")
PRO_II = _ids("ad200proii_mask ad300proii ad400proii ad600proii")
STUDIO = PRO_II | _ids("ad100 ad100proii ad200 ad200a ad200_v1 ad300 ad400 ad600pro ad1200 ad600 luxmaster")
MANUAL = _ids("ad600bmii ad600m ad600bm_g3 p2400")
TRIGGERS = X3 | X3_PRO | XPRO | XPRO_II | X2T | X1T
DUAL = V100 | V480 | IT30 | X5 | DOT | AVR | COMPACT | {"v860iin_g3"}
TX = TRIGGERS | DUAL
RX = STUDIO | DUAL | RELAY
LAMPS = STUDIO | DUAL | MANUAL
ALL = TRIGGERS | RELAY | LAMPS
TOUCH = X3 | X3_PRO | IT30 | X5 | V480 | V100 | {"luxmaster"}
USB_TRIGGER = X3 | XPRO_II | X2T
NATIVE_512 = PRO_II | X3 | X3_PRO | {"ad600bmii"}
OPTICAL_SKIP = (DUAL - _ids("v860iin_g3 v860iif v860iio tt685f tt685o it32r"))
LOW_M = (TX | LAMPS) - {"ad600bm_g3"}
HSS_M = LAMPS - V100 - _ids("ad100proii ad360iic ad360iin ad600 ad600m ad600bm_g3 p2400 it32")
SHOOT = {
    **dict.fromkeys(X3 | X3_PRO, "设置 / 拍摄模式"),
    **dict.fromkeys(XPRO_II | XPRO | X2T, "C.Fn / SHOOT"),
    **dict.fromkeys(_ids("x1tc x1ts x1to"), "C.Fn-08"),
    **dict.fromkeys(_ids("x1tn x1tf"), "C.Fn-09"),
    **dict.fromkeys(AVR, "C.Fn / SHT"),
    **dict.fromkeys(COMPACT, "C.Fn / SH"),
    **dict.fromkeys(DOT, "C.Fn 4 / SHOOT"),
    **dict.fromkeys(V100, "All-Shoot"),
    **dict.fromkeys(V480, "设置 / Shoot"),
    **dict.fromkeys(IT30, "SHT 或 Gr 拍摄模式"),
    **dict.fromkeys(IT32, "快捷 / All-Shoot"),
    "it32_wz": "设置 / SHT", "v860iin_g3": "C.Fn 3 / SHT",
}

# Current scene storage. A slot count never implies a TTL group count.
SLOTS = {**dict.fromkeys(X3_PRO | IT32, 8), **dict.fromkeys(XPRO_II, 5),
         **dict.fromkeys(X3 | IT30 | V100, 4), **dict.fromkeys(X2T, 3)}
SLOT_DEPS = {**dict.fromkeys(X3, ("preset",)),
             **dict.fromkeys(IT30 | V100, ("tx_gr_scroll",))}
PANEL = {**dict.fromkeys(TOUCH, "amoled_touch"),
         **dict.fromkeys(RELAY, "mini_receiver"),
         **dict.fromkeys(TRIGGERS - TOUCH - X1T, "dot_matrix_trigger"),
         **dict.fromkeys(X1T, "segment_trigger"),
         **dict.fromkeys(COMPACT, "segment_flash"),
         **dict.fromkeys(PRO_II | V1_PRO | _ids("ad1200 ad600bmii p2400"), "color_lcd"),
         "ad100": "oled_128x64", "ad200": "seg_lcd_ad200", "luxmaster": "round_touch"}

# (domain, Chinese name, English name, unit or short display label).
# Keep persisted option ids and family-specific values stable across releases.
OPTIONS = {
    "anti_replay": ("wireless", "抗重放", "Anti-replay", "AR"),
    "tx_id": ("wireless", "机位编号", "Transmitter number", "TX ID"),
    "mode": ("wireless", "按键模式", "Button mode", "KEY"),
    "key_menu14": ("wireless", "配对菜单", "Pairing menu", "KEY"),
    "badge": ("wireless", "配对标记", "Pairing badge", "KEY"),
    "min_power": ("power_min", "最低功率", "Minimum power", "1/n"),
    "unlock_512": ("power_min", "开放 1/512", "Enable 1/512", "1/n"),
    "unlock_1024": ("power_min", "开放 1/1024", "Enable 1/1024", "1/n"),
    "unlock_8192": ("power_min", "实验低功率", "Experimental minimum", "1/n"),
    "overdrive_level": ("power_max", "本机上限", "Local ceiling", "n/1"),
    "overdrive_11": ("power_max", "超频", "Overdrive", "OD"),
    "native_ttl": ("metering", "线性测光", "Linear TTL", "TTL"),
    "canon_ttl": ("metering", "线性测光", "Linear TTL", "TTL"),
    "sony_oem_fix": ("metering", "热靴兼容", "Hot shoe compatibility", "TTL"),
    "tx_gr_scroll": ("group", "主控 Gr 选组", "Group selection", "Gr"),
    "group_controls": ("group", "单组同屏调节", "Group controls", "Gr"),
    "preset": ("group", "布光预设", "Lighting presets", "P"),
    "led_flash_mode": ("lighting", "造型灯闪光", "Modeling flash", "FL"),
    "led_mgr": ("lighting", "独立常亮灯管理", "Standalone lights", "LED"),
    "ui_redesign": ("interface", "界面优化", "Display layout", "UI"),
    "touch_ui": ("interface", "触摸屏入口", "Touch controls", "UI"),
    "devinfo_batt": ("interface", "信息页电量", "Battery level", "%"),
    "usb_trigger": ("connection", "USB 引闪", "USB trigger", "USB"),
}

TX_LABEL, RX_LABEL = "TTL 发射", "TTL 接收"
MIXED = ("混用未修改固件的灯时，用普通无线模式（KEY OFF，关闭抗重放），选「标准原版协议」。"
         "所有接收灯都支持线性指令时，可手动选择「精准线性协议」。")
RECEIVE = "「自动」接收标准和线性指令。「仅标准」只接收标准指令。此设置不改变发射协议。"
BUILD_LABEL = "精准线性协议与测光修正"
BUILD_HELP = "生成固件时选择是否启用精准线性协议。关闭后使用标准原版协议。"


# Radio roles come from the registered image families. Runtime selectors are
# narrower: a bridge may forward TTL without exposing a lamp preference.
_TX_SWITCH = X3 | X3_PRO | XPRO | XPRO_II | X2T | DOT | V480 | COMPACT | IT30 | {"it32_wz"}
_RX_SWITCH = COMPACT | {"it32_wz"}
MODELING_REMOTE = X3 | X3_PRO | V480 | IT30 | V100
SHARED_TTL_LABEL = "TTL 收发"


def _codec_dependencies(did: str, role: str) -> tuple[str, ...]:
    if did in (_TX_SWITCH if role == "tx" else _RX_SWITCH):
        return ("canon_ttl" if did == "x3c" else "native_ttl",)
    return ()


def ttl_controls(did: str) -> dict[str, tuple[str, ...]]:
    """Panel dependencies differ from codec dependencies on touch models."""
    controls = {}
    if did in TX:
        page = ("touch_ui",) if did in X3_PRO else ("tx_gr_scroll",) if did in IT30 else ()
        controls["tx"] = page + _codec_dependencies(did, "tx")
    if did in RX - RELAY:
        page = ("tx_gr_scroll",) if did in IT30 else ()
        controls["rx"] = page + _codec_dependencies(did, "rx")
    return controls


def ttl_help(did: str, declared: set[str]) -> tuple[str, str]:
    controls = {k for k, deps in ttl_controls(did).items() if declared.issuperset(deps)}
    tx = rx = ""
    if "tx" in controls:
        if did in V100:
            tx = "在设置中选择，无需开启 Gr 选组。"
        elif did == "it32_wz":
            tx = "生成时开启「TTL 收发」，在 TTL / POWER 页分别设置发射和接收。未编入时两项置灰。"
        elif did in IT32:
            tx = "在内置双列协议页分别设置收发偏好。"
        elif did in IT30:
            tx = "生成时同时开启「TTL 发射」和「主控 Gr 滑动选组」后，可在设置中切换。"
        elif did in COMPACT:
            tx = "生成时开启「TTL 收发」后，tL 和 rL 分别设置发射和接收。"
        elif did in X1T | AVR | {"v860iin_g3"}:
            tx = "机内可直接选择发射协议。"
        else:
            touch = "和触摸屏入口" if did in X3_PRO else ""
            tx = f"生成时开启「TTL 发射」{touch}后，可在设置中切换发射协议。"
            if did == "x3pros":
                tx += "ID=99 兼容模式不编入线性发射。"
        tx += MIXED
    if "rx" in controls:
        if did in IT30:
            rx = "开启「主控 Gr 滑动选组」后可设置。"
        elif did == "it32_wz":
            rx = "开启「TTL 收发」后可在 TTL / POWER 页独立设置接收。"
        elif did in COMPACT:
            rx = "开启「TTL 收发」后用 rL 独立设置接收。"
        elif did == "luxmaster":
            rx = "在第 3 页选择 AUT 或 STD。"
        else:
            rx = "机内可独立设置接收。"
        rx += RECEIVE
    return tx, rx


def describe(info: dict, *, reviewed: bool = True) -> dict:
    """Normalize old content spellings without changing DEVICE or its choices."""
    did = info["id"]
    kind = info.get("kind") or info.get("role") or "unknown"
    opts = [dict(o) for o in info.get("options", ()) if isinstance(o, dict) and o.get("id")]
    tx, rx = ttl_help(did if reviewed else "", {o["id"] for o in opts})

    def display(value):
        if not isinstance(value, str):
            return value
        return (value.replace("TTL协议 / TTL Protocol", "TTL 发射 / TTL TX")
                     .replace("TTL协议 / TTL Proto", "TTL 发射 / TTL TX")
                     .replace("和独立 TTL 收发选择", "、TTL 发射和 TTL 接收" if tx else "和 TTL 接收"))

    for opt in opts:
        key = opt["id"]
        description = display(opt.get("description") or opt.get("desc") or opt.get("help") or "")
        if key in ("native_ttl", "canon_ttl"):
            if tx and did in _RX_SWITCH:
                opt["label"] = SHARED_TTL_LABEL
            else:
                opt["label"] = TX_LABEL if tx else BUILD_LABEL
            description = tx or BUILD_HELP
        opt["description"] = description
        if "desc" in opt:
            opt["desc"] = description
    row = dict(info, options=opts, kind=kind, role=kind)
    if "notes" in info:
        row["notes"] = display(info["notes"])
    if isinstance(info.get("usage"), dict):
        row["usage"] = {k: display(v) for k, v in info["usage"].items()}
    return row


def simulator_controls(did: str, caps: dict) -> dict[str, bool]:
    """Simulator UI coverage only. Pro II has a local modeling-light demo."""
    return {"has_bluetooth": caps["bluetooth_control"], "is_touch": caps["touch"],
            "supports_1024": caps["manual_1024"],
            "supports_led_ctrl": caps["modeling_control"] or did in PRO_II}


def capabilities(did: str, options: dict | None = None) -> dict:
    """Resolve menu availability from the selected build, separate from radio roles."""
    opt = options or {}
    features = {}
    menus = {}

    def add(code, label, deps=()):
        missing = [key for key in deps if opt.get(key) is not True]
        entry = {"label": label, "requires": list(deps), "missing": missing}
        features[code] = entry
        # x3pros._apply_base selects a different builder for the legacy ID mode.
        # Retain the requested checkboxes so switching back restores the profile.
        if did == "x3pros" and code in ("A01", "A03", "A13", "B02", "C13"):
            entry["condition"] = {"key": "mode", "value": "keybtn", "hint": "需选择独立 KEY 模式"}
            if opt.get("mode", "keybtn") != "keybtn":
                entry["state"] = "unavailable"
                return False
        entry["state"] = "disabled" if missing else "enabled" if deps else "built_in"
        return not missing

    tx = did in TX and add("A01", "线性发射", _codec_dependencies(did, "tx"))
    rx = did in RX and add("A02", "线性接收", _codec_dependencies(did, "rx"))
    for role, deps in ttl_controls(did).items():
        code, label = ("A03", TX_LABEL) if role == "tx" else ("A04", RX_LABEL)
        menus[role] = {"requires": list(deps), "enabled": add(code, label, deps)}
    if did in ALL:
        add("A12", "KEY ON/OFF", ("key_menu14",) if did == "ad100proii" else ())
        if "anti_replay" in opt:
            add("A13", "抗重放", ("anti_replay",))

    if did in SHOOT:
        add("B01", "单拍和群拍")
    if did in TX and "tx_id" in opt:
        add("B02", "机位编号", ("anti_replay",))
    if did in IT30:
        add("B07", "Gr 单触点", ("tx_gr_scroll",))
    if did in X5:
        add("B12", "X5 联动")

    capacity = SLOTS.get(did)
    presets = None
    if capacity and add("B06", "布光预设", SLOT_DEPS.get(did, ())):
        presets = capacity

    # These controls address the flash head. They never require led_mgr.
    modeling = False
    if did in MODELING_REMOTE:
        deps = ("tx_gr_scroll",) if did in IT30 | V100 else ()
        modeling = add("C02", "造型灯亮度遥控", deps)
        add("C03", "造型灯色温遥控", deps)
    if "led_flash_mode" in opt and did in LAMPS:
        add("C01", OPTIONS["led_flash_mode"][1], ("led_flash_mode",))
    if "led_mgr" in opt and did in MODELING_REMOTE:
        add("C06", OPTIONS["led_mgr"][1], ("led_mgr",))
    if "touch_ui" in opt and did in TOUCH:
        add("C13", OPTIONS["touch_ui"][1], ("touch_ui",))

    # An absent evidence record does not imply a measured zero capacity.
    unverified = {}
    if did in TX and capacity is None:
        unverified["B06"] = "本版预设容量待核实"
    if did in RELAY:
        unverified["A04"] = "转发能力与接收偏好入口分别核对"
    if did in TX and did not in MODELING_REMOTE:
        unverified["C02"] = "未确认亮度遥控入口"
        unverified["C03"] = "未确认色温遥控入口"

    return {
        "registered": did in ALL,
        "transmitter": did in TX, "receiver": did in RX | MANUAL, "relay": did in RELAY,
        "ttl_tx": did in TX, "ttl_rx": did in RX, "ttl_menu": menus,
        "linear_tx": tx, "linear_rx": rx, "controls": features, "unverified": unverified,
        "shoot": SHOOT.get(did), "panel": PANEL.get(did, "dot_matrix_flash"),
        "touch": did in TOUCH, "usb_trigger": did in USB_TRIGGER and opt.get("usb_trigger") is True,
        "bluetooth_control": did in X3_PRO,
        "modeling_control": modeling, "modeling_brightness": modeling, "modeling_cct": modeling,
        "standalone_lights": "C06" in features and opt["led_mgr"] is True,
        "manual_1024": did in LOW_M, "manual_hss_driver": did in HSS_M,
        "preset_capacity": capacity, "presets": presets,
        "preset_slots": list(range(1, (presets or 0) + 1)),
        "optical_skip": did in OPTICAL_SKIP,
    }
