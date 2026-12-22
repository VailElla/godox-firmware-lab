# -*- coding: utf-8 -*-
"""/api/sim/* HTTP 路由分发器（供 studio/server.py 转发调用）。

全部接口：
- GET    /api/sim/catalog
- GET    /api/sim/studio
- POST   /api/sim/preset
- POST   /api/sim/nodes
- DELETE /api/sim/nodes/<id>
- POST   /api/sim/nodes/<id>/delete
- POST   /api/sim/nodes/<id>/config
- POST   /api/sim/nodes/<id>/action
- GET    /api/sim/nodes/<id>/screen
- POST   /api/sim/nodes/<id>/mcu
- GET    /api/sim/rf/log
- POST   /api/sim/rf/clear
- POST   /api/sim/rf/replay_attack
"""
from __future__ import annotations

from typing import Any

from .manager import SimError, StudioSimManager


def _first(query: dict[str, list[str]], name: str, default: str = "") -> str:
    vals = query.get(name)
    return vals[0] if vals else default


def _as_int(text: str, default: int) -> int:
    try:
        return int(text, 0)
    except (TypeError, ValueError):
        return default


def handle_sim_request(
    manager: StudioSimManager,
    method: str,
    path: str,
    query: dict[str, list[str]] | None = None,
    body: dict[str, Any] | None = None,
) -> tuple[int, Any, str]:
    """路由 `/api/sim/*` 请求。

    返回 `(status_code, payload_or_bytes, content_type)`。
    业务错误抛出 SimError（调用方转为 JSON 响应）。
    """
    m = method.upper()
    q = query or {}
    data = body if isinstance(body, dict) else {}

    if not path.startswith("/api/sim/"):
        raise SimError("未知模拟器接口: %s" % path, status=404)

    rel = path[len("/api/sim/"):].strip("/")
    parts = rel.split("/") if rel else []

    # ---- GET ----
    if m == "GET":
        if rel == "catalog":
            return 200, manager.catalog(), "application/json"
        if rel == "studio":
            return 200, manager.studio_state(), "application/json"
        if rel == "rf/log":
            limit = _as_int(_first(q, "limit", "100"), 100)
            since = _as_int(_first(q, "since", "0"), 0)
            return 200, manager.rf_log(limit=limit, since_seq=since), "application/json"
        if len(parts) == 3 and parts[0] == "nodes" and parts[2] == "screen":
            node_id = parts[1]
            fmt = _first(q, "format", "json").strip().lower()
            if fmt not in ("json", "png"):
                raise SimError("不支持的 screen format: %s" % fmt, status=400)
            kwargs = {
                "rotate": _as_int(_first(q, "rotate", "90"), 90),
                "scale": _as_int(_first(q, "scale", "4"), 4),
                "boot_lcd": _first(q, "boot_lcd", "0"),
            }
            payload, ctype = manager.node_screen(node_id, fmt=fmt, **kwargs)
            if ctype == "application/json":
                return 200, {"ok": True, "screen": payload}, "application/json"
            return 200, payload, ctype
        raise SimError("未知模拟器 GET 接口: %s" % path, status=404)

    # ---- POST ----
    if m == "POST":
        if rel == "preset":
            preset_id = data.get("preset") or data.get("id") or ""
            return 200, manager.load_preset(preset_id, key=data.get("key")), "application/json"
        if rel == "nodes":
            try:
                res = manager.add_node(data)
            except ValueError as exc:
                raise SimError(str(exc), status=400) from exc
            ext_patch = {
                k: data[k]
                for k in ("anti_replay", "tx_id", "wireless_mode", "radio_mode", "hide_optical",
                          "mount", "x5_sha256", "ttl_protocol", "ttl_receive", "shoot_mode",
                          "single_contact", "sync_mode", "selected_groups", "groups_state",
                          "three_group_limit", "shifted_groups")
                if k in data and data[k] is not None
            }
            if ext_patch and isinstance(res, dict) and isinstance(res.get("node"), dict):
                try:
                    res = manager.update_node_config(res["node"]["node_id"], ext_patch)
                except ValueError as exc:
                    manager.remove_node(res["node"]["node_id"])
                    raise SimError(str(exc), status=400) from exc
            return 200, res, "application/json"
        if rel == "rf/clear":
            return 200, manager.rf_clear(), "application/json"
        if rel == "rf/replay_attack":
            mode = str(data.get("mode") or "hackrf").strip().lower()
            frame_seq = data.get("frame_seq")
            tamper = bool(data.get("tamper", False))
            with manager._lock:
                all_nodes = list(manager._nodes.values())
            try:
                atk = manager.bus.replay_attack(
                    all_nodes,
                    mode=mode,
                    frame_seq=int(frame_seq) if frame_seq is not None else None,
                    tamper=tamper,
                )
            except ValueError as exc:
                raise SimError(str(exc), status=400)
            with manager._lock:
                nodes_snap = [n.snapshot() for n in manager._nodes.values()]
            atk["frames"] = [atk["frame"]] if atk.get("frame") else []
            atk["nodes"] = nodes_snap
            atk["rf_stats"] = manager.bus.stats()
            return 200, atk, "application/json"
        if len(parts) == 3 and parts[0] == "nodes":
            node_id, sub = parts[1], parts[2]
            if sub == "delete":
                return 200, manager.remove_node(node_id), "application/json"
            if sub == "config":
                try:
                    return 200, manager.update_node_config(node_id, data), "application/json"
                except ValueError as exc:
                    raise SimError(str(exc), status=400) from exc
            if sub == "action":
                action = data.get("action") or data.get("cmd") or ""
                params = data.get("params") if isinstance(data.get("params"), dict) else data
                return 200, manager.node_action(node_id, action, params), "application/json"
            if sub == "mcu":
                cmd = data.get("cmd") or data.get("action") or "regs"
                params = data.get("params") if isinstance(data.get("params"), dict) else data
                return 200, manager.node_mcu(node_id, cmd, params), "application/json"
        raise SimError("未知模拟器 POST 接口: %s" % path, status=404)

    # ---- DELETE ----
    if m == "DELETE":
        if len(parts) == 2 and parts[0] == "nodes":
            return 200, manager.remove_node(parts[1]), "application/json"
        raise SimError("未知模拟器 DELETE 接口: %s" % path, status=404)

    raise SimError("不支持的 HTTP 方法: %s" % m, status=405)
