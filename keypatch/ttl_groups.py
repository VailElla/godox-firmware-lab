"""Version-specific external TTL groups for setup, replay and display.

A slot is an addressable input to the firmware. It says nothing about
independent metering by the attached camera. Keep radio addresses separate.
"""
from __future__ import annotations

if __package__:
    from . import feature_catalog as catalog, target_identity
else:
    import feature_catalog as catalog
    import target_identity


# Explicit image exceptions. The default below is confined to the pinned TX
# registry. verify_ttl_matrix checks every version against the replay records.
_FIVE = (catalog.X3 | (catalog.X3_PRO - {"x3pron"}) | catalog.V100 | catalog.X1T |
         catalog.IT30 | catalog.XPRO |
         {"xpro2c", "xpro2f", "xpro2o", "x2tc", "x2tc_z01", "x2tc_v1",
          "x2tf", "x2to", "v480c", "ad360iic", "v860iic", "tt685c"})
_FOUR_THREE = {"v1c", "v1proc", "v860iiic"}
_GROUPS = "ABCDE"
_HIGH_SHARED = _FOUR_THREE | {"tt350c", "v350c"}
# The distinction here is the sampled packet layout, never the camera's meter.
_SPLIT = {"x3n", "x3pron", "x2tn", "x2tn_z01", "xpro2n", "xpron"}
_UNKNOWN_INPUT = catalog.V480 | {"tt685f", "tt685o", "v860iif", "v860iio"}
_SHARED = frozenset("""
    tt350f tt350o tt350p tt350s v350f v350o v350s v1f v1o v1p v1s v1prof v1proo v1pros
    v860iiif v860iiio v860iiis x1tf x1to x1ts x2tf x2to x2tp x2ts x2ts_v1
    x3f x3l x3o x3prof x3proo xpro2f xpro2l xpro2o xpro2s xprof xproo xprop xpros
    v100f v100o tt685s v860iis
""".split())


def _input_route(did, high, component):
    if did in ("x3s", "x3pros"):
        return "MI[9]"
    if did in _SHARED:
        return "shared"
    if did in _UNKNOWN_INPUT or (did in catalog.X5 and not component):
        return "unverified"
    if high and (did in _HIGH_SHARED or component):
        return "A"
    if did in catalog.IT30:
        return "selected"
    if did in ("v100s", "v100n"):
        return "spare"
    if did in _SPLIT:
        return "packet"
    return "positions"


def receive_groups(did: str) -> str:
    """Supported TTL addresses for the enhanced receiver, independently of TX."""
    if did not in catalog.RX:
        return ""
    if did == "v860iin_g3":
        return "ABC"
    if did in catalog.V100 | catalog.IT30:
        return _GROUPS
    return "ABCDEF0123456789"


def limits(identity: dict, protocol: str, sync: str, *, mount=None, component_sha256=None,
           restricted=False, shifted=False) -> dict | None:
    """Resolve a selected host or a hash-identified detached X5. No name guessing."""
    if protocol not in ("standard", "linear") or sync not in ("FRONT", "REAR", "HSS"):
        raise ValueError("Unknown protocol or synchronization mode")
    did = identity["target_id"]
    pin = target_identity.TARGETS.get(did)
    if (not identity.get("matched") or did not in catalog.TX or pin is None
            or identity.get("input_sha256") != pin.sha256 or identity.get("mount") != pin.mount):
        return None
    component = None
    if component_sha256 is not None:
        component = target_identity.resolve_component(identity, component_sha256)
        if component is None or (mount and mount != component["mount"]):
            raise ValueError("X5 component and mount do not match this image")
        mount = component["mount"]
    if did in catalog.X5:
        if not mount:
            return None
        if mount not in identity["mount"].split("/"):
            raise ValueError("Unsupported X5 mount")
    elif mount is not None and mount != identity["mount"]:
        raise ValueError("Mount does not match this image")
    high = sync == "HSS"
    count = 5 if did in _FIVE else 3
    if did in catalog.X5:
        count = (3 if high and component else 4) if mount == "C" else (1 if component else 3)
    elif did in _FOUR_THREE:
        count = 3 if high else 4
    elif did in catalog.V480 and did != "v480c":
        count = 4
    elif did in catalog.X3 and (restricted or (did == "x3n" and protocol == "standard")):
        count = 3
    elif did in catalog.X1T and restricted:
        count = 3
    if shifted and (did not in ("x1tf", "x1to") or restricted):
        raise ValueError("No shifted five-group view on this profile")
    selectable = "BCDEF" if shifted else _GROUPS[:count]
    active = count
    effective = selectable
    pending = ""
    if did in catalog.IT30:
        # The Gr selector maps an arbitrary subset of five to the available inputs.
        active = 4 if did == "it30proc" else 3
    elif did == "xprop":
        active = 3
        effective = "ABC"
    elif did in ("xpron", "x1tn") and count == 5:
        pending = "DE"  # editable FEC, no evidence of fresh D/E camera inputs
        effective = "ABC"
        active = 3
    return {
        "mount": mount or identity["mount"], "component": component["id"] if component else None,
        "selectable": selectable, "effective": effective, "simultaneous": active,
        "compensation_groups": count if pending else active, "pending": pending,
        "input_route": _input_route(did, high, component), "camera_channels": None,
    }


def sources(did: str, modes: dict[str, str], profile: dict, *, shared=False) -> dict[str, str]:
    """Known routing for explicit input samples. Never manufacture missing readings."""
    enabled = [g for g in profile["effective"] if modes.get(g) == "TTL"]
    if len(enabled) > profile["simultaneous"]:
        raise ValueError("Too many active TTL groups")
    route = profile["input_route"]
    if route in ("MI[9]", "shared", "A"):
        return dict.fromkeys(enabled, route)
    if route == "positions":
        return {g: g for g in enabled}
    if route == "packet":
        if shared:
            return dict.fromkeys(enabled, "shared")
        return {g: "A" if did == "x3n" and g in "DE" else g for g in enabled}
    if did in ("v100s", "v100n"):
        slots = "ABC" if did == "v100s" else "ABCD"
        spare = iter(g for mode in ("OFF", "M") for g in slots if modes.get(g, "OFF") == mode)
        return {g: g if g in slots else next(spare, "A" if g == "D" else "B") for g in enabled}
    if did in catalog.IT30:
        # pick_slots retains TTL groups first, fills remaining slots from
        # selected rows, and then orders the resulting mask by address.
        remaining = [g for g in _GROUPS if g in modes and g not in enabled]
        live = sorted(enabled + remaining[:profile["simultaneous"] - len(enabled)])
        return {g: _GROUPS[live.index(g)] for g in enabled}
    raise ValueError("Use group readings for this firmware; input routing is not established")
