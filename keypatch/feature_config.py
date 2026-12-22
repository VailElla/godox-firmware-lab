"""One build option resolver for full profiles, local edits and previews.

Power requests are axes, not a bundle of implicit defaults. Firmware spellings
(e.g. stock vs 256) stay in the adapter, never in the UI.
"""
from __future__ import annotations

if __package__:
    from . import common, feature_catalog as catalog, target_identity, ttl_groups
else:
    import common
    import feature_catalog as catalog
    import target_identity
    import ttl_groups


MINIMUM = ("stock", "256", "512", "1024", "2048", "4096", "8192")
MAXIMUM = ("stock", "1.1", "1.3")
AXES = {"min_power": MINIMUM, "max_power": MAXIMUM}
DOMAIN = {k: spec[0] for k, spec in catalog.OPTIONS.items()}
POWER_FIELDS = {k for k, domain in DOMAIN.items() if domain in ("power_min", "power_max")}


def _choices(spec: dict) -> set[str]:
    return {str(v["value"] if isinstance(v, dict) else v) for v in spec.get("choices", ())}


def _minimum(did: str, specs: dict, value: str) -> tuple[dict, str | None]:
    """Return an exact spelling or the supported range containing the request."""
    if "min_power" in specs:
        values = _choices(specs["min_power"])
        pick = value
        if value == "stock" and "stock" not in values:
            pick = "256"
        elif value == "512" and "512" not in values and did in catalog.NATIVE_512:
            pick = "stock"
        if pick in values:
            return {"min_power": pick}, "512" if pick == "stock" and did in catalog.NATIVE_512 else pick
        return {}, None
    # 256 is never an alias for disabling unlock flags. No known enum,
    # no change. A request beyond a build's ceiling must not get brighter.
    if value == "256":
        return {}, None
    low = {k: False for k in ("unlock_512", "unlock_1024", "unlock_8192") if k in specs}
    native = did in catalog.NATIVE_512
    if not low:
        return {}, None
    if value == "stock" or (native and value == "512"):
        return low, "512" if native else "stock"
    if value == "512" and "unlock_512" in low:
        return {**low, "unlock_512": True}, "512"
    if value in ("512", "1024") and "unlock_1024" in low:
        actual = "1024"
    elif value in ("2048", "4096", "8192") and "unlock_8192" in low:
        low["unlock_8192"] = True
        actual = "8192"
    else:
        return {}, None
    if "unlock_1024" in low:
        low["unlock_1024"] = True
    if "unlock_512" in low:
        low["unlock_512"] = bool(specs["unlock_512"].get("default", False))
    return low, actual


def _maximum(specs: dict, value: str) -> tuple[dict, str | None]:
    changes = {}
    if "overdrive_level" in specs:
        level = "off" if value == "stock" else value
        if level in _choices(specs["overdrive_level"]):
            changes["overdrive_level"] = level
        elif level != "off" or "overdrive_11" not in specs:
            return {}, None
    elif value == "1.3":
        return {}, None
    if "overdrive_11" in specs:
        changes["overdrive_11"] = value != "stock"
    return changes, value if changes else None


def power_axis(info: dict, axis: str, request: str) -> dict:
    value = str(request).strip().lower()
    if axis not in AXES or value not in AXES[axis]:
        raise common.PatchError(f"无效功率选项 {axis}={value}")
    specs = {o["id"]: o for o in info.get("options", ()) if isinstance(o, dict) and o.get("id")}
    if axis == "min_power":
        patch, actual = _minimum(info.get("id", ""), specs, value)
    else:
        patch, actual = _maximum(specs, value)
    status = "unmapped" if not patch else "exact" if actual == value or value == "stock" else "range"
    return {"requested": value, "actual": actual, "status": status, "patch": patch}


def power_table(info: dict) -> dict:
    """Small, deterministic UI table. Nothing in it is an optical measurement."""
    return {axis: {v: power_axis(info, axis, v) for v in values} for axis, values in AXES.items()}


def power_change(info: dict, minimum=None, maximum=None) -> dict:
    patch, results = {}, {}
    for axis, value in (("min_power", minimum), ("max_power", maximum)):
        if value is not None:
            item = power_axis(info, axis, value)
            patch.update(item["patch"])
            results[axis] = item
    return {"patch": patch, "axes": results}


def map_unified_options(info: dict, request: dict | None) -> dict:
    """Translate only submitted fields, including explicit legacy power_ext."""
    if not request:
        return {}
    if not isinstance(request, dict):
        raise common.PatchError("统一配置必须是对象")
    req = dict(request)
    for k in ("power_ext", "anti_replay", "touch_ui", "led_suite", "usb_trigger"):
        if k in req and not isinstance(req[k], bool):
            raise common.PatchError(f"{k} 必须是布尔值")
    if "power_ext" in req:
        req.setdefault("min_power", "1024" if req["power_ext"] else "stock")
        req.setdefault("max_power", "1.1" if req["power_ext"] else "stock")
    for k in AXES:
        if k in req and req[k] is None:
            raise common.PatchError(f"{k} 不能为空")
    patch = power_change(info, req.get("min_power"), req.get("max_power"))["patch"]
    for opt in info.get("options", ()):
        k = opt["id"]
        if k == "tx_id" and "tx_id" in req:
            tx_id = str(req["tx_id"])
            if tx_id not in _choices(opt):
                raise common.PatchError("机位编号不在可选范围内")
            patch[k] = tx_id
        elif k in ("touch_ui", "ui_redesign", "anti_replay", "led_mgr", "usb_trigger"):
            name = {"ui_redesign": "touch_ui", "led_mgr": "led_suite"}.get(k, k)
            if name in req:
                patch[k] = req[name]
    return patch


def edit_options(info: dict, current: dict, edits: dict) -> dict:
    """Validate a local edit without replacing the rest of an existing profile."""
    if not isinstance(edits, dict):
        raise common.PatchError("选项更新必须为对象")
    before = common.normalize_options(info, current)
    # Old lighting records may still carry the retired program key. Resolve it
    # before merging so an implicit default cannot shadow an explicit choice.
    supplied = dict(edits)
    if "led_prog" in supplied and any(
        o["id"] == "led_mgr" and "program" in o.get("lighting_features", ())
        for o in info.get("options", ())
    ):
        supplied.setdefault("led_mgr", supplied.pop("led_prog"))
    after = common.normalize_options(info, {**before, **supplied})
    changed = {k: v for k, v in after.items() if before[k] != v}
    dependencies = {k: v for k, v in changed.items() if k not in supplied}
    keys = set(current) | supplied.keys() | dependencies.keys()
    if "led_prog" in keys and "led_prog" not in after:
        keys.discard("led_prog")
        keys.add("led_mgr")
    # Persist explicit choices and forced dependencies only. Other defaults
    # should still come from the device when the next version is loaded.
    saved = {k: v for k, v in after.items() if k in keys}
    return {"before": before, "after": after, "changed": changed,
            "dependencies": dependencies, "saved": saved}


def preview(info: dict, current: dict, *, minimum=None, maximum=None) -> dict:
    result = power_change(info, minimum, maximum)
    previewed = edit_options(info, current, result["patch"])
    allowed = {DOMAIN[k] for k in result["patch"]}
    if any(DOMAIN.get(k) not in allowed for k in previewed["changed"]):
        raise common.PatchError("此设置会影响另一项功能，请单独核对")
    return {**result, **previewed}


def project(info: dict, current: dict | None = None) -> dict:
    """One projection for a default or edited build. Leave the device record intact."""
    identity = target_identity.identify(info)
    # New content with a reused ID may have different menu or storage layouts.
    # Keep its build schema; withhold our image-specific claims until reviewed.
    reviewed = info["id"] not in target_identity.TARGETS or identity["matched"]
    did = info["id"] if reviewed else ""
    row = catalog.describe(info, reviewed=reviewed)
    options = common.normalize_options(info, current)
    row["identity"] = identity
    row["capabilities"] = catalog.capabilities(did, options)
    if did in catalog.TX and identity["matched"]:
        row["capabilities"]["ttl_profiles"] = {
            mount: {
                protocol: {sync: ttl_groups.limits(identity, protocol, sync, mount=mount)
                           for sync in ("FRONT", "HSS")}
                for protocol in ("standard", "linear")
            }
            for mount in identity["mount"].split("/")
        }
    row["power"] = power_table(info)
    return row
