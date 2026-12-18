# -*- coding: utf-8 -*-
"""Godox G1 / G2 / G3 自动硬件型号匹配与统一配置映射引擎（零瞎猜防变砖版）。

核心防变砖铁律：
1. **只有硬件自身明确上报唯一精确型号 ID（`hardware_exact`）才允许 `auto_flash_safe = True`**；
   - G1 (`03EB:2FEA`/`2FED`)、G2 (`0483:DF11`)、G3 Legacy (`0483:572B` 无 A1 回复)
     底层 USB 协议均不上报具体机型与卡口，**永远** `auto_flash_safe = False` 且
     `requires_manual_confirm = True`，绝不允许倒计时自动刷入！
2. **禁止子串瞎猜**：彻底取消 `needle in fw_path` 类危险子串匹配（杜绝 `XR` 撞 `XRS`、
   `X3Pro` 撞 `X3ProS`、`AD200` 撞 `AD200ProII`、`V1` 撞 `V100`、`V480S` 撞 `iT30ProS`）。
3. **禁止硬件自报失配后跌落到队列**：只要硬件自身报告了非通用型号字符串（如 G3 V2.0
   `g3_device_id`），若未唯一命中设备库，必须返回 `hardware_mismatch` 或 `hardware_ambiguous`
   并阻断自动匹配，绝不回落到 `queue_exact`！
4. **G3 V2.0 与 G3 Legacy 严格隔离**：G3 Legacy 硬件绝不匹配原生 G3 V2.0 机型；
   G2 按设备真实 `flash_layout` 容量/只读分区自动过滤越界固件；G1 按精确芯片 PID 过滤。
"""
from __future__ import annotations

import os
import re
from typing import Any

from flasher.firmware_probe import (
    extract_model_stem,
    g3_device_id_matches_text,
    inspect_firmware,
)
from flasher.proto_g2 import (
    G2ProtocolError,
    parse_dfuse_memory_layout,
    validate_g2_range_against_sectors,
)

# 通用的、不含具体机型信息的 USB 描述符字符串（黑名单，避免误匹配）
_GENERIC_USB_STRINGS = {
    "",
    "st",
    "stm",
    "stmicro",
    "stmicroelectronics",
    "hid",
    "iap",
    "usb",
    "dfu",
    "boot",
    "bootloader",
    "custom hid",
    "generic hid",
    "hid device",
    "godox",
    "godox_iap",
    "godox iap",
    "godox_hid",
    "godox hid",
    "godox hid iap",
    "hid iap interface",
    "godox g3",
    "godox g3 hid",
    "godox g3 legacy hid",
    "godox g3 v2.0 hid",
    "stm32 bootloader",
    "stm32 custom hid",
    "stm32 human interface",
    "stm32 custom human interface",
    "stm device in dfu mode",
    "usb input device",
    "usb 输入设备",
    "hid-compliant vendor-defined device",
    "符合 hid 标准的供应商定义设备",
    "atxmega128b1",
    "atxmega128a1u",
    "at32",
    "gd32",
    "ch32",
    "usb composite device",
}

# 固件元信息轻量缓存，避免 2s 轮询反复读盘解析 .fri / .dfu / .bin
_CATALOG_FW_CACHE: dict[str, tuple[tuple[int, ...], int | None, bool, tuple[tuple[int, int], ...]]] = {}


def _norm_token(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _is_meaningful_hw_name(text: str) -> bool:
    clean = (text or "").strip()
    if not clean:
        return False
    low = clean.lower()
    if low in _GENERIC_USB_STRINGS:
        return False
    if (
        low.startswith("stm32")
        or low.startswith("stmicro")
        or low.startswith("stm device")
        or low.startswith("godox_iap")
        or low.startswith("at32")
        or low.startswith("gd32")
        or low.startswith("hid ")
        or low.startswith("usb ")
    ):
        return False
    return len(_norm_token(clean)) >= 2


def infer_catalog_protocol(row: dict[str, Any]) -> str:
    """从 Studio 设备目录条目推算该机型所属刷机协议（G1 / G2 / G3）。"""
    fw = row.get("firmware") or {}
    img = str(fw.get("path") or row.get("image") or row.get("out_name") or "").lower()
    if img.endswith(".fri"):
        return "G1"
    if img.endswith(".dfu"):
        return "G2"
    return "G3"


def _resolve_fw_abs(row: dict[str, Any], repo_root: str = "") -> str:
    fw = row.get("firmware") or {}
    path_abs = str(fw.get("path_abs") or "")
    if not path_abs and repo_root and fw.get("path"):
        path_abs = os.path.join(repo_root, str(fw["path"]))
    return path_abs


def _inspect_catalog_fw_cached(row: dict[str, Any], repo_root: str = "") -> tuple[int | None, bool, tuple[tuple[int, int], ...]]:
    """返回 (expected_pid, g3_is_v2_container, g2_ranges)。"""
    path_abs = _resolve_fw_abs(row, repo_root=repo_root)
    if not path_abs or not os.path.isfile(path_abs):
        return None, False, ()
    try:
        st = os.stat(path_abs)
    except OSError:
        return None, False, ()
    # 原子替换可能保留文件长度和时间戳，需同时检查文件身份。
    signature = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    cached = _CATALOG_FW_CACHE.get(path_abs)
    if cached is not None and cached[0] == signature:
        return cached[1], cached[2], cached[3]
    try:
        info = inspect_firmware(path_abs)
        if not info.valid:
            return None, False, ()
        g2_ranges: list[tuple[int, int]] = []
        if info.protocol == "G2" and info.g2_targets:
            for tgt in info.g2_targets:
                for el in tgt.get("elements") or []:
                    if el.get("size", 0) > 0:
                        g2_ranges.append((int(el["address"]), int(el["size"])))
        res = (info.expected_pid, bool(info.g3_is_v2_container), tuple(g2_ranges))
        _CATALOG_FW_CACHE[path_abs] = (signature, *res)
        return res
    except Exception:
        return None, False, ()


def infer_catalog_g1_pid(row: dict[str, Any], repo_root: str = "") -> int | None:
    """若该机型为 G1 且本地原厂 .fri 可读，解析其精确目标芯片 PID（0x2FEA 或 0x2FED）。"""
    if infer_catalog_protocol(row) != "G1":
        return None
    exp_pid, _v2, _g2 = _inspect_catalog_fw_cached(row, repo_root=repo_root)
    return exp_pid


def infer_catalog_g3_is_v2(row: dict[str, Any], repo_root: str = "") -> bool | None:
    """判定 G3 目录条目是否为原生 G3 V2.0 硬件机型（True=V2.0, False=Legacy, None=未知）。"""
    if infer_catalog_protocol(row) != "G3":
        return None
    if "container_builtin" in row:
        return bool(row.get("container_builtin"))
    path_abs = _resolve_fw_abs(row, repo_root=repo_root)
    if path_abs and os.path.isfile(path_abs):
        _pid, is_v2, _g2 = _inspect_catalog_fw_cached(row, repo_root=repo_root)
        return is_v2
    return None


def infer_catalog_g2_ranges(row: dict[str, Any], repo_root: str = "") -> tuple[tuple[int, int], ...]:
    """若该机型为 G2 且本地原厂 .dfu 可读，返回其各 Element 的 (address, size) 列表。"""
    if infer_catalog_protocol(row) != "G2":
        return ()
    _pid, _v2, g2_ranges = _inspect_catalog_fw_cached(row, repo_root=repo_root)
    return g2_ranges


# 原厂已原生支持 1/512 的 Pro II / BM II 机型（选择统一 1/512 时无需强制启用 unlock_1024）
_NATIVE_512_IDS = frozenset({
    "ad200proii_mask",
    "ad300proii",
    "ad400proii",
    "ad600proii",
    "ad600bmii",
})


def map_unified_options(
    device_meta: dict[str, Any],
    unified_cfg: dict[str, Any] | None,
) -> dict[str, Any]:
    """将统一刷机配置自动映射为目标机型支持的 options 字典。

    unified_cfg 支持字段：
    - `min_power`   (str,  默认 "1024") -> "stock" | "512" | "1024" | "2048" | "4096" | "8192"
    - `max_power`   (str,  默认 "1.1")  -> "stock" | "1.1" | "1.3"
    - `anti_replay` (bool, 默认 True)   -> anti_replay
    - `touch_ui`    (bool, 默认 True)   -> touch_ui / ui_redesign
    - `led_suite`   (bool, 默认 True)   -> led_mgr / led_prog / led_flash_mode
    - `usb_trigger` (bool, 默认 True)   -> usb_trigger
    - `tx_id`       (str,  默认 "0")    -> tx_id

    注：`devinfo_batt`（X3-S 设备信息页电量行）**不由统一配置映射** ——
    它只在「单独设备设置」里提供开关；统一刷入时不传该键，走设备选项默认值。
    - `power_ext`   (bool, 向后兼容旧字段，仅当未显式传 min_power/max_power 时生效)
    """
    if not isinstance(unified_cfg, dict) or not unified_cfg:
        return {}
    specs = device_meta.get("options") or []
    if not isinstance(specs, list) or not specs:
        return {}

    dev_id = str(device_meta.get("id") or "").strip().lower()
    has_unlock_512 = any(
        isinstance(o, dict) and str(o.get("id") or "") == "unlock_512"
        for o in specs
    )
    mapped: dict[str, Any] = {}
    ar_on = bool(unified_cfg.get("anti_replay", True))
    touch_on = bool(unified_cfg.get("touch_ui", True))
    led_on = bool(unified_cfg.get("led_suite", True))
    usb_trig_on = bool(unified_cfg.get("usb_trigger", True))
    tx_id = str(unified_cfg.get("tx_id", "0")).strip()

    legacy_pwr = unified_cfg.get("power_ext", True)
    min_pwr = str(unified_cfg.get("min_power") or ("1024" if legacy_pwr else "stock")).strip().lower()
    if min_pwr not in ("stock", "512", "1024", "2048", "4096", "8192"):
        min_pwr = "1024"
    max_pwr = str(unified_cfg.get("max_power") or ("1.1" if legacy_pwr else "stock")).strip().lower()
    if max_pwr not in ("stock", "1.1", "1.3"):
        max_pwr = "1.1"

    for opt in specs:
        if not isinstance(opt, dict):
            continue
        oid = str(opt.get("id") or "")
        otype = str(opt.get("type") or "").lower()
        choices_raw = opt.get("choices") or []
        is_enum = otype == "enum" or bool(choices_raw)
        is_bool = (not is_enum) and (
            otype in ("bool", "boolean") or (not otype and isinstance(opt.get("default"), bool))
        )
        if not oid:
            continue

        if oid == "anti_replay" and is_bool:
            mapped[oid] = ar_on
        elif oid in ("touch_ui", "ui_redesign") and is_bool:
            mapped[oid] = touch_on
        elif oid in ("led_mgr", "led_prog", "led_flash_mode") and is_bool:
            mapped[oid] = led_on
        elif oid == "usb_trigger" and is_bool:
            mapped[oid] = usb_trig_on
        elif oid == "devinfo_batt" and is_bool:
            # 统一刷入不映射该键：仅单独设备设置提供开关，这里不写 = 走设备默认值
            pass
        elif oid == "min_power" and is_enum:
            choices = {
                str(c.get("value") if isinstance(c, dict) else c)
                for c in choices_raw
            }
            # X3 系原版 1/512 用 stock 表示，X2T/XProII 则有独立的 256、512 档。
            if min_pwr == "stock":
                want_min = "stock" if "stock" in choices else "256"
            elif min_pwr == "512" and "512" not in choices and "stock" in choices:
                want_min = "stock"
            else:
                want_min = min_pwr
            if want_min in choices:
                mapped[oid] = want_min
        elif oid == "unlock_8192" and is_bool:
            mapped[oid] = min_pwr in ("2048", "4096", "8192")
        elif oid == "unlock_1024" and is_bool:
            if min_pwr in ("1024", "2048", "4096", "8192"):
                mapped[oid] = True
            elif min_pwr == "512":
                # 无独立 unlock_512 且非原生 1/512 机型：启用 unlock_1024（含 1/512），避免静默回退原厂 1/128 或 1/256
                mapped[oid] = (not has_unlock_512) and (dev_id not in _NATIVE_512_IDS)
            else:
                mapped[oid] = False
        elif oid == "unlock_512" and is_bool:
            if min_pwr == "stock":
                mapped[oid] = False
            elif min_pwr == "512":
                mapped[oid] = True
            else:
                mapped[oid] = bool(opt.get("default", False))
        elif oid == "overdrive_11" and is_bool:
            mapped[oid] = max_pwr in ("1.1", "1.3")
        elif oid == "overdrive_level" and is_enum:
            choices = {
                str(c.get("value") if isinstance(c, dict) else c)
                for c in choices_raw
            }
            if max_pwr == "stock" and "off" in choices:
                mapped[oid] = "off"
            else:
                want_lv = "1.3" if max_pwr == "1.3" else "1.1"
                if want_lv in choices:
                    mapped[oid] = want_lv
        elif oid == "tx_id" and is_enum:
            choices = {
                str(c.get("value") if isinstance(c, dict) else c)
                for c in choices_raw
            }
            if tx_id in choices:
                mapped[oid] = tx_id
    return mapped


def _exact_match_by_hardware_name(
    hw_name: str,
    catalog_rows: list[dict[str, Any]],
    protocol: str,
    *,
    g3_v2: bool = False,
    repo_root: str = "",
) -> list[dict[str, Any]]:
    """按硬件上报的精确型号字符串（如 G3 V2.0 `iT30ProC`）查找目录设备（绝不做子串瞎猜）。"""
    clean = (hw_name or "").strip()
    if not _is_meaningful_hw_name(clean):
        return []
    needle = _norm_token(clean)
    if len(needle) < 2:
        return []

    exact_hits: list[dict[str, Any]] = []
    stem_hits: list[dict[str, Any]] = []

    for row in catalog_rows:
        if infer_catalog_protocol(row) != protocol:
            continue
        # 若硬件已明确为 G3 V2.0，排除已确定为 G3 Legacy 的条目（避免如 X2TC 撞到 X2T-C Z01 / V1）
        if protocol == "G3" and g3_v2:
            cat_v2 = infer_catalog_g3_is_v2(row, repo_root=repo_root)
            if cat_v2 is False:
                continue

        rid = _norm_token(row.get("id") or "")
        rmodel = _norm_token(row.get("model") or "")
        rname = _norm_token((row.get("name") or "").replace("Godox", ""))
        fw_file = os.path.basename(str((row.get("firmware") or {}).get("path") or ""))
        fw_stem = extract_model_stem(fw_file) if fw_file else ""

        if needle in (rid, rmodel, rname):
            exact_hits.append(row)
        elif fw_file and (fw_stem == needle or g3_device_id_matches_text(clean, fw_file)):
            stem_hits.append(row)

    # 若 exact_hits 与 stem_hits 合并去重：例如 iT32 的标准版 (exact_hits) 与 王者荣耀版 (stem_hits，固件名同为 iT32_V1.18)
    # 均针对完全相同的物理 iT32 硬件，必须一并暴露给调用方，避免忽略队列里的特别版或错判。
    combined: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for bucket in (exact_hits, stem_hits):
        for r in bucket:
            rid_raw = str(r.get("id") or "")
            if rid_raw and rid_raw not in seen_ids:
                seen_ids.add(rid_raw)
                combined.append(r)
    return combined


def match_connected_device(
    usb_dev: dict[str, Any],
    catalog_rows: list[dict[str, Any]],
    *,
    queue_ids: list[str] | None = None,
    done_ids: list[str] | None = None,
    repo_root: str = "",
) -> dict[str, Any]:
    """对单台已连接 USB 设备执行严格防变砖型号匹配评估。

    分级结论（`confidence`）：
    - `hardware_exact`     : 硬件自报唯一精确型号，且驱动就绪时 `auto_flash_safe = True`；
    - `hardware_ambiguous` : 硬件自报型号对应多套同硬件固件变体（如 iT32 标准版 / 王者版），需点选确认；
    - `hardware_mismatch`  : 硬件自报了明确型号 ID，但设备库中无精确匹配机型，强制锁定防误刷（绝不跌落队列！）；
    - `queue_exact`        : 底层协议不上报型号（G1/G2/G3 Legacy），队列中仅剩 1 台同代待刷；
                             **`auto_flash_safe = False`**, **`requires_manual_confirm = True`**；
    - `queue_ambiguous`    : 队列中有多台同代待刷设备，必须人工点选并核对型号；
    - `protocol_only` / `none`: 仅识别协议/芯片，等待用户选择并人工核对。
    """
    proto = str(usb_dev.get("protocol") or "").upper()
    vid = int(usb_dev.get("vid_int") or 0)
    pid = int(usb_dev.get("pid_int") or 0)
    g3_v2 = bool(usb_dev.get("g3_v2", False))
    g3_dev_id = str(usb_dev.get("g3_device_id") or "").strip()
    prod_str = str(usb_dev.get("product_string") or "").strip()
    flash_layout = str(usb_dev.get("flash_layout") or "").strip()
    driver_ready = str(usb_dev.get("driver_status") or "ready") == "ready"

    by_id = {str(r["id"]): r for r in catalog_rows if r.get("id")}
    q_list = [str(x) for x in (queue_ids or []) if x]
    done_set = {str(x) for x in (done_ids or [])}
    pending_queue = [
        by_id[did]
        for did in q_list
        if did in by_id and did not in done_set
    ]

    # -----------------------------------------------------------------------
    # 层级 1：硬件自报型号（仅限 G3 V2.0 A1 协议直报的 g3_device_id）
    # 铁律：
    # - 只要硬件通过 G3 V2.0 握手明确上报了型号（或声明为 G3 V2.0），绝不允许跌落到下层盲队列匹配！
    # - G1 / G2 / G3 Legacy 的 USB ProductString 只是芯片/Bootloader 通用描述（如 V860III-S
    #   的 STM32 Bootloader 会返回 "st"、中文系统会返回 "USB 输入设备"），不是权威机型 ID，
    #   绝不能将其误判为硬件自报型号而触发 hardware_mismatch 锁死合法设备！
    # -----------------------------------------------------------------------
    hw_probe_str = g3_dev_id if g3_dev_id else ""
    if g3_v2 or hw_probe_str:
        if not hw_probe_str:
            return {
                "confidence": "hardware_mismatch",
                "auto_flash_safe": False,
                "hardware_verified": False,
                "requires_manual_confirm": True,
                "blocked": True,
                "matched_device_id": None,
                "matched_model": "",
                "in_queue": False,
                "already_done": False,
                "reason": "检测到 G3 V2.0 硬件但未读到有效型号 ID，已锁定防误刷，请重新插拔数据线并点击「立即扫描」",
                "candidates": [],
            }

        hw_hits = _exact_match_by_hardware_name(
            hw_probe_str, catalog_rows, proto, g3_v2=g3_v2, repo_root=repo_root
        )
        # 若同一硬件存在多套固件变体（如 iT32 标准版 + 王者荣耀版），且队列中只明确点了其中 1 套，按队列优先收敛
        if len(hw_hits) > 1 and q_list:
            q_variant_hits = [r for r in hw_hits if str(r["id"]) in q_list]
            if len(q_variant_hits) == 1:
                hw_hits = q_variant_hits

        if len(hw_hits) == 1:
            hit = hw_hits[0]
            hid = str(hit["id"])
            return {
                "confidence": "hardware_exact",
                "auto_flash_safe": driver_ready,
                "hardware_verified": True,
                "requires_manual_confirm": False,
                "blocked": False,
                "matched_device_id": hid,
                "matched_model": hit.get("model") or hit.get("name") or hid,
                "in_queue": hid in q_list,
                "already_done": hid in done_set,
                "reason": f"硬件直报型号 '{hw_probe_str}' → 精确核验为 {hit.get('model') or hid}",
                "candidates": [hid],
            }

        if len(hw_hits) > 1:
            names = " / ".join(str(r.get("model") or r["id"]) for r in hw_hits[:4])
            return {
                "confidence": "hardware_ambiguous",
                "auto_flash_safe": False,
                "hardware_verified": True,
                "requires_manual_confirm": True,
                "blocked": False,
                "matched_device_id": None,
                "matched_model": "",
                "in_queue": any(str(r["id"]) in q_list for r in hw_hits),
                "already_done": False,
                "reason": f"硬件直报型号 '{hw_probe_str}' 对应 {len(hw_hits)} 个同硬件固件版本（{names}），请点选要刷入的版本",
                "candidates": [str(r["id"]) for r in hw_hits],
            }

        # 硬件自报了明确型号但设备库无精确匹配 -> 强拦截，绝不跌落到 queue_exact！
        return {
            "confidence": "hardware_mismatch",
            "auto_flash_safe": False,
            "hardware_verified": False,
            "requires_manual_confirm": True,
            "blocked": True,
            "matched_device_id": None,
            "matched_model": "",
            "in_queue": False,
            "already_done": False,
            "reason": (
                f"硬件直报型号 '{hw_probe_str}'，但工坊设备库中未找到精确匹配机型！"
                "已禁止匹配待刷队列以防错刷变砖，请核对机身实际型号。"
            ),
            "candidates": [],
        }

    # -----------------------------------------------------------------------
    # 层级 2：底层协议不上报型号的硬件（G1 / G2 / G3 Legacy）
    # 按物理特征严格收窄（协议代次 + G1 精确 PID + G2 Flash 分区容量 + 排除原生 G3 V2.0）
    # 铁律：永远 auto_flash_safe = False，永远 requires_manual_confirm = True！
    # -----------------------------------------------------------------------
    g2_sectors = parse_dfuse_memory_layout(flash_layout) if (proto == "G2" and flash_layout) else []

    def _matches_hw(row: dict[str, Any]) -> bool:
        if infer_catalog_protocol(row) != proto:
            return False
        if proto == "G1" and pid in (0x2FEA, 0x2FED):
            exp_pid = infer_catalog_g1_pid(row, repo_root=repo_root)
            if exp_pid is not None and exp_pid != pid:
                return False
        if proto == "G3":
            # 当前硬件为 G3 Legacy (未通过 A0/A1 握手)，严禁匹配原生 G3 V2.0 机型
            if infer_catalog_g3_is_v2(row, repo_root=repo_root) is True:
                return False
        if proto == "G2" and g2_sectors:
            g2_ranges = infer_catalog_g2_ranges(row, repo_root=repo_root)
            for addr, size in g2_ranges:
                try:
                    validate_g2_range_against_sectors(g2_sectors, addr, size)
                except G2ProtocolError:
                    return False
        return True

    q_hits = [r for r in pending_queue if _matches_hw(r)]
    if len(q_hits) == 1:
        hit = q_hits[0]
        hid = str(hit["id"])
        mcu_note = f" (PID 0x{pid:04X})" if proto == "G1" else (" Legacy" if proto == "G3" else "")
        return {
            "confidence": "queue_exact",
            "auto_flash_safe": False,
            "hardware_verified": False,
            "requires_manual_confirm": True,
            "blocked": False,
            "matched_device_id": hid,
            "matched_model": hit.get("model") or hit.get("name") or hid,
            "in_queue": True,
            "already_done": False,
            "reason": (
                f"检测到 {proto}{mcu_note} 设备（底层协议无法自报具体型号），"
                f"队列中仅有 1 台兼容待刷：{hit.get('model') or hid} — 刷前必须亲眼核对机身型号与卡口！"
            ),
            "candidates": [hid],
        }

    if len(q_hits) > 1:
        names = " / ".join(str(r.get("model") or r["id"]) for r in q_hits[:4])
        return {
            "confidence": "queue_ambiguous",
            "auto_flash_safe": False,
            "hardware_verified": False,
            "requires_manual_confirm": True,
            "blocked": False,
            "matched_device_id": None,
            "matched_model": "",
            "in_queue": True,
            "already_done": False,
            "reason": f"检测到 {proto} 设备（底层协议不上报型号），待刷队列仍有 {len(q_hits)} 台同代设备：{names}，请人工核对并点选确认防误刷",
            "candidates": [str(r["id"]) for r in q_hits],
        }

    # 3. 队列中无待刷匹配项：给出同协议/同芯片候选（若队列有原厂 G3 V2.0 但接的是 G3 Legacy，明确提示原因！）
    all_proto = [r for r in catalog_rows if _matches_hw(r)]
    v2_only_in_queue = [
        r for r in pending_queue
        if proto == "G3" and infer_catalog_protocol(r) == "G3" and infer_catalog_g3_is_v2(r, repo_root=repo_root) is True
    ]
    if v2_only_in_queue:
        v2_names = " / ".join(str(r.get("model") or r["id"]) for r in v2_only_in_queue[:3])
        reason = (
            f"当前 USB 设备表现为 G3 Legacy（未响应 V2.0 握手），但队列中的 {v2_names} 属于原生 G3 V2.0 机型！"
            "已拦截匹配以防降级变砖；请核实是否插错了设备，或重新插拔数据线后点「立即扫描」。"
        )
    elif q_list:
        reason = f"检测到 {proto} 设备，但当前待刷队列中已无兼容且未刷的 {proto} 机型（可勾选新设备或重置队列）"
    else:
        reason = f"检测到 {proto} 设备（0x{vid:04X}:0x{pid:04X}），请将对应机型加入右侧待刷队列并人工核对型号"
    return {
        "confidence": "protocol_only" if all_proto else "none",
        "auto_flash_safe": False,
        "hardware_verified": False,
        "requires_manual_confirm": True,
        "blocked": bool(v2_only_in_queue),
        "matched_device_id": None,
        "matched_model": "",
        "in_queue": False,
        "already_done": False,
        "reason": reason,
        "candidates": [str(r["id"]) for r in all_proto[:24]],
    }
