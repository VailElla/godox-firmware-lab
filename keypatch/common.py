# -*- coding: utf-8 -*-
"""keypatch 公共库：密钥校验/派生、固件读写、补丁日志。

私有密钥原理
------------
Godox 2.4G 链路使用 TI CC2500 兼容收发芯片。固件把 "ID" 编码成 16 位硬件同步字
(SYNC1/SYNC0)：

    sync = 50024 // (ID + 1)        # 原版固件公式, ID = 0..99

因此原版引闪器能发出的同步字只有 100 个公开取值。本工具把固件里的这条公式替换成
"同步字 = 固定 16 位私有密钥"，灯和引闪器都用同一把密钥，于是：

* 你的引闪器（已打补丁）发出的帧带私有同步字，你的灯（已打补丁）能收到并引闪；
* 其他人的任意原版Godox引闪器只能发那 100 个公开同步字，灯不会解出同步字，
  硬件层直接丢弃 -> 无法引闪。

注意：这是 16 位硬件同步字级别的"密钥"，能挡住正常原版设备，但不是密码学级别的
认证（用 SDR 抓包理论上可克隆）。不要把它当作防专业攻击手段。
"""
from __future__ import annotations

import hashlib
import inspect
import os
import struct
import sys

# 工具修订号独立于各机型屏幕可显示的固件版本。
TOOL_VERSION = "9.1.2-r7"

# 原版固件 ID 编码公式里的分子
ID_NUMERATOR = 50024
# 原版 ID 允许范围 0..99 -> 100 个公开同步字
PUBLIC_IDS = range(0, 100)


def public_sync(ident: int) -> int:
    """原版 16 位同步字公式：floor(50024 / ((id & 0x7F) + 1))。"""
    return ID_NUMERATOR // ((int(ident) & 0x7F) + 1)


def private_sync(key: int, ident: int) -> int:
    """密钥模式 16 位同步字公式：(KEY ^ (ID & 0x7F)) & 0xFFFF。

    - ID = 0 (OFF) 时退化为 KEY 本身（100% 向后兼容）；
    - ID = 1..99 时与 KEY 异或生成 100 个互不相同的硬件同步字，
      即使两套设备撞了同一把 KEY，仍可通过 CH(1..32) + ID(0..99) 精确区分！
    """
    return (int(key) ^ (int(ident) & 0x7F)) & 0xFFFF


def public_sync_values() -> set[int]:
    """原版设备能够产生的全部同步字（100 个）。私有密钥必须避开这些值。"""
    return {ID_NUMERATOR // (i + 1) for i in PUBLIC_IDS}


# 一些额外要避开的"危险"同步字：
#   0x0000 / 0xFFFF：部分芯片复位值或特殊图案，容易造成误同步/无法同步
#   0xAAAA / 0x5555：前导码/训练图案，可能导致同步检测异常
EXTRA_FORBIDDEN = {0x0000, 0xFFFF, 0xAAAA, 0x5555, 0x8000}


class PatchError(RuntimeError):
    pass


def validate_key(key: int) -> int:
    """校验私有密钥（16 位同步字）。返回规范化后的 int，非法则抛 PatchError。

    同时校验全部 ID (0..99) 经 `KEY ^ ID` 派生的 100 个私有同步字均不与原版公开表
    及危险保留图案冲突，确保密钥模式下 CH + ID 自由切换 100% 物理隔离。
    """
    if not isinstance(key, int):
        raise PatchError("key 必须是整数")
    if not (0 <= key <= 0xFFFF):
        raise PatchError("key 必须是 16 位值 (0x0000..0xFFFF)")
    if key in EXTRA_FORBIDDEN:
        raise PatchError("key 0x%04X 是保留/危险同步字（0x0000/0xFFFF/0xAAAA/0x5555/0x8000）" % key)
    pub = public_sync_values()
    if key in pub:
        raise PatchError(
            "key 0x%04X 与原版 ID 同步字冲突（原版设备能产生该值，会破坏隔离性）；"
            "请换一个密钥（可运行 keypatch.py keygen）" % key)
    for ident in PUBLIC_IDS:
        ps = private_sync(key, ident)
        if ps in EXTRA_FORBIDDEN:
            raise PatchError(
                "key 0x%04X 在 ID=%02d 下派生同步字 0x%04X 命中危险保留值；"
                "请换一个密钥（可运行 keypatch.py keygen）" % (key, ident, ps))
        if ps in pub:
            raise PatchError(
                "key 0x%04X 在 ID=%02d 下派生同步字 0x%04X 与原版公开同步字冲突；"
                "请换一个密钥（可运行 keypatch.py keygen）" % (key, ident, ps))
    return key


def derive_key(passphrase: str, salt: str = "godox-private-sync-v1") -> int:
    """由口令确定性地派生一个合规的 16 位密钥（SHA-256 前 2 字节，冲突则重试）。"""
    if not passphrase:
        raise PatchError("passphrase 不能为空")
    counter = 0
    while True:
        h = hashlib.sha256(("%s|%s|%d" % (salt, passphrase, counter)).encode("utf-8")).digest()
        key = struct.unpack(">H", h[:2])[0]
        try:
            return validate_key(key)
        except PatchError:
            counter += 1
            if counter > 10000:
                raise PatchError("无法派生合规密钥")


def random_key() -> int:
    """生成随机合规密钥（用 os.urandom，避开公开同步字）。"""
    while True:
        key = struct.unpack(">H", os.urandom(2))[0]
        try:
            return validate_key(key)
        except PatchError:
            continue


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_file(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def write_file(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def key_from_text(text: str) -> int:
    """解析命令行里的密钥：0xABCD / ABCD / 十进制 / 口令（用 passphrase: 前缀或自动判定）。"""
    t = text.strip()
    try:
        if t.lower().startswith("0x"):
            return validate_key(int(t, 16))
        if all(c in "0123456789abcdefABCDEF" for c in t) and 1 <= len(t) <= 4:
            return validate_key(int(t, 16))
        return validate_key(int(t, 10))
    except ValueError:
        pass
    # 不是十六进制数字 -> 当作口令派生的种子
    return derive_key(t)


def find_original(path_candidates: list[str]) -> str:
    """在若干候选中找存在的原版固件路径。"""
    for p in path_candidates:
        if os.path.isfile(p):
            return p
    raise PatchError("找不到原版固件，尝试过: %r" % (path_candidates,))


# ==============================================================================
# 可选固件增强开关（options / variants）向后兼容协议（SCHEMA_VERSION >= 2）
# ==============================================================================

def _parse_bool_value(opt_id: str, val) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, int) and val in (0, 1):
        return bool(val)
    if isinstance(val, str):
        t = val.strip().lower()
        if t in ("1", "true", "yes", "on"):
            return True
        if t in ("0", "false", "no", "off"):
            return False
    raise PatchError("选项 %r 需要布尔值（true/false），收到: %r" % (opt_id, val))


def _enum_choices(spec: dict) -> list[str]:
    out: list[str] = []
    for item in (spec.get("choices") or []):
        if isinstance(item, dict):
            if "value" in item:
                out.append(str(item["value"]))
        else:
            out.append(str(item))
    return out


def _is_option_active(spec: dict, value) -> bool:
    """判断某个选项在 requires/conflicts 语义下是否处于"启用/非默认"状态。"""
    if spec.get("type", "bool") == "bool":
        return bool(value)
    return value != spec.get("default")


def normalize_options(device_info: dict | None, raw: dict | None = None) -> dict:
    """按 DEVICE["options"] 声明校验并填充默认选项值，返回规范化 dict。

    - 设备未声明 options 时：raw 为 None 或空 dict 返回 {}；传入未知键抛 PatchError。
    - 声明了 options 时：展开 implies 包含的布尔选项，再校验 requires / conflicts。
    """
    info = device_info or {}
    specs = info.get("options") or []
    dev_id = info.get("id", "?")
    if raw is None:
        raw_dict: dict = {}
    elif isinstance(raw, dict):
        raw_dict = dict(raw)
    else:
        raise PatchError("options 必须是 dict，收到: %s" % type(raw).__name__)

    spec_by_id: dict[str, dict] = {}
    for spec in specs:
        oid = str(spec["id"])
        spec_by_id[oid] = spec

    # Read old profiles, but never publish multiple lighting switches.
    # The explicit suite value wins, including an explicit false.
    lighting = spec_by_id.get("led_mgr", {}).get("lighting_features", ())
    for alias, feature in (("led_prog", "program"), ("led_flash_mode", "flash")):
        if alias in raw_dict and alias not in spec_by_id and feature in lighting:
            raw_dict.setdefault("led_mgr", _parse_bool_value(alias, raw_dict.pop(alias)))

    unknown = [k for k in raw_dict.keys() if str(k) not in spec_by_id]
    if unknown:
        avail = ", ".join(spec_by_id.keys()) if spec_by_id else "（无）"
        raise PatchError("设备 %s 不支持选项 %r；可用选项: %s" % (dev_id, unknown, avail))

    normalized: dict = {}
    for spec in specs:
        oid = str(spec["id"])
        otype = spec.get("type", "bool")
        default = spec.get("default", False if otype == "bool" else None)
        val = raw_dict.get(oid, default)
        if otype == "bool":
            normalized[oid] = _parse_bool_value(oid, val)
        elif otype == "enum":
            choices = _enum_choices(spec)
            sval = str(val) if val is not None else ""
            if choices and sval not in choices:
                raise PatchError("设备 %s 选项 %r 取值 %r 非法；可选值: %s"
                                 % (dev_id, oid, val, ", ".join(choices)))
            normalized[oid] = sval
        elif otype == "int":
            if isinstance(val, bool):
                raise PatchError("设备 %s 选项 %r 需要整数值，收到布尔值: %r" % (dev_id, oid, val))
            try:
                ival = int(val)
            except (TypeError, ValueError):
                raise PatchError("设备 %s 选项 %r 需要整数值，收到: %r" % (dev_id, oid, val))
            if "min" in spec and ival < int(spec["min"]):
                raise PatchError("设备 %s 选项 %r 取值 %d 小于最小值 %d" % (dev_id, oid, ival, int(spec["min"])))
            if "max" in spec and ival > int(spec["max"]):
                raise PatchError("设备 %s 选项 %r 取值 %d 大于最大值 %d" % (dev_id, oid, ival, int(spec["max"])))
            normalized[oid] = ival
        else:
            raise PatchError("设备 %s 选项 %r 声明了未知类型 %r" % (dev_id, oid, otype))

    # 包含关系要同时反映在镜像、文件名和工坊清单中。每个布尔值至多由假变真一次。
    pending = [spec for spec in specs if spec.get("implies")
               and _is_option_active(spec, normalized[str(spec["id"])])]
    while pending:
        spec = pending.pop()
        for target in spec["implies"]:
            implied = spec_by_id.get(target)
            if not implied or implied.get("type", "bool") != "bool":
                raise PatchError("设备 %s 选项 %r 包含无效的布尔项 %r" % (dev_id, spec["id"], target))
            if not normalized[target]:
                normalized[target] = True
                if implied.get("implies"):
                    pending.append(implied)

    # 校验 requires / conflicts
    for spec in specs:
        oid = str(spec["id"])
        if not _is_option_active(spec, normalized[oid]):
            continue
        for req in (spec.get("requires") or []):
            req_id = str(req)
            if req_id not in spec_by_id or not _is_option_active(spec_by_id[req_id], normalized[req_id]):
                raise PatchError("设备 %s 选项 %r 需要同时启用 %r" % (dev_id, oid, req_id))
        for conf in (spec.get("conflicts") or []):
            conf_id = str(conf)
            if conf_id in spec_by_id and _is_option_active(spec_by_id[conf_id], normalized[conf_id]):
                raise PatchError("设备 %s 选项 %r 与 %r 互斥，不能同时启用" % (dev_id, oid, conf_id))

    return normalized


def format_out_name(template: str, key: int, device_info: dict | None = None,
                    opts: dict | None = None) -> str:
    """根据模板、密钥与非默认选项生成输出文件名。

    全默认值（或未声明 options）时与旧版 `template.format(key=key)` 字节级完全一致；
    存在非默认选项时，在扩展名前按 DEVICE["options"] 声明顺序追加 `_<tag>`。
    """
    base = template.format(key=key)
    info = device_info or {}
    specs = info.get("options") or []
    if not specs or not opts:
        return base

    norm = normalize_options(info, opts)
    tags: list[str] = []
    for spec in specs:
        oid = str(spec["id"])
        otype = spec.get("type", "bool")
        default = spec.get("default", False if otype == "bool" else None)
        val = norm.get(oid, default)
        if val == default:
            continue
        ftag = spec.get("filename_tag")
        if otype == "bool":
            if isinstance(ftag, dict):
                tag = str(ftag.get(val, ftag.get("true" if val else "false", "")))
            elif isinstance(ftag, str) and ftag:
                tag = ftag if val else ("no_" + ftag)
            else:
                tag = oid if val else ("no_" + oid)
        else:
            if isinstance(ftag, dict):
                tag = str(ftag.get(val, val))
            elif isinstance(ftag, str) and ftag:
                tag = ftag.format(value=val) if "{value}" in ftag else ("%s_%s" % (ftag, val))
            else:
                tag = str(val)
        tag = tag.strip("_ ")
        if tag:
            tags.append(tag)

    if not tags:
        return base
    stem, ext = os.path.splitext(base)
    return "%s_%s%s" % (stem, "_".join(tags), ext or ".bin")


def validate_patch_output(info: dict, src: bytes, patched: bytes) -> None:
    """所有生成路径都检查长度及原生 G3 容器，不依赖可选的离线模拟器。"""
    expected = info.get("out_size", len(src))
    if len(patched) != expected:
        raise PatchError("%s 输出固件长度 %d 与期望 %d 不符（原版 %d）"
                         % (info["id"], len(patched), expected, len(src)))
    if not info.get("container_builtin") or not info["image"].lower().endswith(".bin"):
        return

    import container as g3_container

    original = g3_container.verify(src)
    output = g3_container.verify(patched)
    if not original["ok"] or not output["ok"]:
        raise PatchError("%s G3 容器校验失败：%s" % (info["id"], original["error"] or output["error"]))
    # 容器 MD5 只覆盖 payload，内嵌机型名需单独核对。
    if output["name"] != original["name"]:
        raise PatchError("%s G3 容器内嵌名称与原版不一致" % info["id"])


def format_output_names(info: dict, key: int, opts: dict | None = None,
                        ar_fingerprint: str = "") -> tuple[str, str | None]:
    """CLI、Studio 与移动端共用的镜像和备用容器文件名，选项和 AR 指纹各追加一次。"""
    def render(template: str) -> str:
        name = os.path.basename(format_out_name(template, key, info, opts))
        if not ar_fingerprint:
            return name
        stem, ext = os.path.splitext(name)
        return f"{stem}_s{ar_fingerprint}{ext or '.bin'}"

    name = render(info.get("out_name") or "%s_key{key:04X}.bin" % info["id"])
    # G1 / G2 使用各自的封装，不能再追加 G3 的尾部。
    if not name.lower().endswith(".bin") or info.get("container_builtin"):
        return name, None
    if info.get("container_name"):
        return name, render(info["container_name"])
    stem, ext = os.path.splitext(name)
    return name, f"{stem}_container{ext or '.bin'}"


def call_with_options(fn, *args, options: dict | None = None):
    """兼容调用 2 参数旧模块与 3 参数新模块（apply / verify）。

    - 若 fn 接受 `options` 关键字参数或 `**kwargs`，传入 `options=options`；
    - 否则若 options 为空/None，按原签名 `fn(*args)` 调用；
    - 否则抛出 PatchError，避免静默忽略用户传入的非空选项。
    """
    sig = inspect.signature(fn)
    params = sig.parameters
    accepts_options = (
        "options" in params
        or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    )
    if accepts_options:
        return fn(*args, options=options)
    if options:
        raise PatchError("函数 %s 不支持 options 参数: %r" % (getattr(fn, "__name__", fn), options))
    return fn(*args)


def parse_opt_specs(opt_args: list[str] | None, *, allow_device_prefix: bool = False) -> tuple[dict, dict[str, dict]]:
    """解析 CLI `--opt` 列表，返回 `(global_opts, per_device_opts)`。

    语法：
      - `--opt low_power`          -> global_opts["low_power"] = True
      - `--opt low_power=false`    -> global_opts["low_power"] = "false"
      - `--opt mode=id99`          -> global_opts["mode"] = "id99"
      - `--opt ad100:low_power=1`  -> （仅 allow_device_prefix=True 时）per_device_opts["ad100"]["low_power"] = "1"
    """
    global_opts: dict = {}
    per_device: dict[str, dict] = {}
    for item in (opt_args or []):
        text = str(item).strip()
        if not text:
            continue
        dev_prefix = None
        if allow_device_prefix and ":" in text:
            head, rest = text.split(":", 1)
            if "=" not in head and head.strip():
                dev_prefix = head.strip()
                text = rest.strip()
        if "=" in text:
            k, v = text.split("=", 1)
            k = k.strip()
            v = v.strip()
        else:
            k = text
            v = True
        if not k:
            raise PatchError("非法的 --opt 参数: %r" % (item,))
        if dev_prefix:
            per_device.setdefault(dev_prefix, {})[k] = v
        else:
            global_opts[k] = v
    return global_opts, per_device


def resolve_repo_path(rel_path: str, fallback_root: str | None = None) -> str:
    """解析原版固件等相对路径，兼容源码运行与 PyInstaller 独立打包（Windows .exe / macOS .app）。

    查找优先级（首个实际存在的文件命中即返回）：
    1. 绝对路径直接返回；
    2. `GODOX_DATA_DIR` 环境变量指定的数据根目录（桌面版/打包版下载或上传的原版固件所在位置）；
    3. `sys.frozen` 模式下可执行文件所在目录；
    4. `fallback_root` 或 `keypatch/` 的上级仓库目录（源码开发模式）；
    5. 当前工作目录。
    若以上路径均不存在，则返回首选根目录拼接出的绝对路径以便报错指向正确位置。
    """
    if not rel_path:
        return ""
    norm_rel = rel_path.replace("/", os.sep).replace("\\", os.sep)
    if os.path.isabs(norm_rel):
        return os.path.normpath(norm_rel)

    roots: list[str] = []
    env_dir = os.environ.get("GODOX_DATA_DIR")
    if env_dir:
        roots.append(env_dir)
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        if exe_dir not in roots:
            roots.append(exe_dir)
    base_root = fallback_root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if base_root and base_root not in roots:
        roots.append(base_root)
    cwd = os.getcwd()
    if cwd and cwd not in roots:
        roots.append(cwd)

    for root in roots:
        cand = os.path.normpath(os.path.join(root, norm_rel))
        if os.path.isfile(cand):
            return cand
    return os.path.normpath(os.path.join(roots[0], norm_rel))
