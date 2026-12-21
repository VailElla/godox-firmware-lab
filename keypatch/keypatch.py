# -*- coding: utf-8 -*-
"""keypatch.py —— Godox固件"私有密钥(16 位同步字)"补丁工具。

用法示例（在 <repo> 根目录下运行）::

    # 列出支持的设备 / 原版固件是否就位
    tools\\python\\python.exe keypatch\\keypatch.py list

    # 生成一把随机密钥（或由口令派生）
    tools\\python\\python.exe keypatch\\keypatch.py keygen
    tools\\python\\python.exe keypatch\\keypatch.py keygen --passphrase "我的口令"

    # 给单个设备打补丁并做离线验证（支持可选增强开关 --opt）
    tools\\python\\python.exe keypatch\\keypatch.py patch --device ad100 --key 6B21 --verify
    tools\\python\\python.exe keypatch\\keypatch.py patch --device x3pros --key 6B21 --opt mode=id99 --verify

    # 给全部已放置原版固件的设备打同一把密钥（灯 + 引闪器必须一致！）
    tools\\python\\python.exe keypatch\\keypatch.py patch-all --key 6B21 --verify
    tools\\python\\python.exe keypatch\\keypatch.py patch-all --key 6B21 --opt x3pros:mode=id99 --verify

    # 额外生成 G3 V2.0 容器备用件（文件名在 out_name 后加 _container：
    #   AD100pro_V1.2_key6B21_container.bin 等；只有 V2.0/A1 设备才需要）
    tools\\python\\python.exe keypatch\\keypatch.py patch-all --key 6B21 --container

    # 校验一个已经打好的 bin
    tools\\python\\python.exe keypatch\\keypatch.py verify --device ad200 ^
        --image keypatch\\out\\AD200pro_V1.60_key6B21.bin --key 6B21

    # 查看补丁清单
    tools\\python\\python.exe keypatch\\keypatch.py info --device x3c

打补丁后的 bin 与原版 bin 长度完全一致（原位补丁），可直接用官方 G3 升级软件刷入。
原版固件不会被修改。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import antireplay  # noqa: E402
import feature_config
import common  # noqa: E402
import container as container_lib  # noqa: E402
import devices as devs  # noqa: E402


def _rel(p: str) -> str:
    try:
        return os.path.relpath(p, ROOT)
    except ValueError:
        return p


def _resolve(p: str) -> str:
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


def _load(device_id: str):
    mod = devs.load(device_id)
    if mod is None:
        raise common.PatchError("设备 %r 的补丁模块还没实现（keypatch/devices/%s.py 不存在）"
                                % (device_id, device_id))
    return mod


def _read_original(mod) -> bytes:
    path = _resolve(mod.DEVICE["image"])
    if not os.path.isfile(path):
        raise common.PatchError("找不到原版固件: %s" % path)
    data = common.read_file(path)
    want = mod.DEVICE.get("sha256")
    got = common.sha256_hex(data)
    if want and got != want:
        raise common.PatchError("原版固件 sha256 不匹配，拒绝打补丁\n  期望 %s\n  实际 %s" % (want, got))
    return data


def _print_patch_log(log: list[dict]) -> None:
    for i, p in enumerate(log, 1):
        addr = p.get("addr")
        print("  [%d] %s  0x%08X  %-22s -> %-22s  %s" % (
            i, "off+0x%05X" % p["offset"] if "offset" in p else "",
            addr if isinstance(addr, int) else 0,
            p.get("before", ""), p.get("after", ""), p.get("desc", "")))


def cmd_list(args) -> int:
    print("已实现补丁的设备：")
    any_dev = False
    for d in devs.DEVICE_IDS:
        try:
            mod = devs.load(d)
        except Exception as e:  # noqa: BLE001
            print("  %-6s  加载失败: %s" % (d, e)); continue
        if mod is None:
            print("  %-6s  (未实现)" % d); continue
        any_dev = True
        info = mod.DEVICE
        path = _resolve(info["image"])
        ok = os.path.isfile(path)
        sha_ok = ""
        if ok:
            got = common.sha256_hex(common.read_file(path))
            sha_ok = " sha256 OK" if got == info.get("sha256") else " sha256 MISMATCH!"
        print("  %-6s  %-24s  %s%s" % (d, info.get("name", "?"), _rel(path), sha_ok))
    if not any_dev:
        print("  （无）")
    return 0


def cmd_keygen(args) -> int:
    if args.passphrase:
        key = common.derive_key(args.passphrase)
        print("口令         : %s" % args.passphrase)
    else:
        key = common.random_key()
        print("（随机生成，请自行保存）")
    ar_sec = antireplay.generate_ar_secret()
    print("私有密钥     : 0x%04X  (%d)" % (key, key))
    print("十进制       : %d" % key)
    print("十六进制字节 : SYNC1=0x%02X SYNC0=0x%02X" % (key >> 8, key & 0xFF))
    print("AR 安全密钥  : %s  (128-bit 独立抗重放加密密钥，可选 --ar-secret 传入)" % ar_sec)
    print("提示：灯和引闪器必须使用同一把密钥（及相同的 AR 安全密钥）；换密钥需重新给所有设备打补丁并刷机。")
    return 0


def _patch_one(device_id: str, key_text: str, out_dir: str,
               do_verify: bool, quiet: bool = False,
               do_container: bool = False,
               options: dict | None = None,
               ar_secret: str = "") -> tuple[bool, str]:
    mod = _load(device_id)
    info = mod.DEVICE
    key = common.key_from_text(key_text)
    norm_opts = common.normalize_options(info, options)
    src = _read_original(mod)
    sec_norm = antireplay.normalize_ar_secret(ar_secret)
    sec_meta = antireplay.classify_ar_secret(sec_norm)
    with antireplay.ar_secret_context(sec_norm):
        patched, log = common.call_with_options(mod.apply, src, key, options=norm_opts or None)
    # 输出长度以 DEVICE["out_size"] 声明为准：未声明时默认 = 原版长度（强制等长）；
    # 声明了 out_size 的设备（如 AD100 Pro II）允许按声明值延长镜像（尾部 0xFF，
    # 已真机验证可刷、可回刷原版）。
    common.validate_patch_output(info, src, patched)
    name, cname = common.format_output_names(info, key, norm_opts, sec_meta["fingerprint"])
    if not quiet:
        print("\n== %s (%s)" % (info.get("name", device_id), device_id))
        print("   原版固件 : %s  (%d 字节, sha256 %s)" % (_rel(_resolve(info["image"])),
                                                       len(src), common.sha256_hex(src)[:16] + "…"))
        print("   私有密钥 : 0x%04X  ->  SYNC1=0x%02X SYNC0=0x%02X"
              % (key, key >> 8, key & 0xFF))
        if sec_norm:
            print("   AR 加密  : %s  (指纹 s%s)" % (sec_meta["label"], sec_meta["fingerprint"]))
        if norm_opts:
            opt_desc = ", ".join("%s=%s" % (k, v) for k, v in norm_opts.items())
            print("   选项     : %s" % opt_desc)
        print("   补丁点   :")
        _print_patch_log(log)

    # 验证通过后才写入，避免失败的构建覆盖已有成品或留下可误用的备用容器。
    if do_verify:
        ver = getattr(mod, "verify", None)
        if ver is None:
            # 退化：静态检查补丁后字节
            results = []
            for p in log:
                off = p["offset"]; want = p.get("after_bytes")
                if want is not None:
                    results.append((patched[off:off + len(want)] == want,
                                    "offset 0x%05X = %s" % (off, want.hex(" "))))
            results = results or [(False, "模块未提供 verify()，也没有可静态检查的 after_bytes")]
        else:
            with antireplay.ar_secret_context(sec_norm):
                results = list(common.call_with_options(ver, patched, key, options=norm_opts or None) or [])
        if not quiet:
            for ok, msg in results:
                print("   [%s] %s" % ("PASS" if ok else "FAIL", msg))
        if not results or not all(r[0] for r in results):
            raise common.PatchError("%s 离线验证失败" % device_id)

    dst = os.path.join(out_dir, name)
    common.write_file(dst, patched)
    if not quiet:
        print("   输出     : %s  (%d 字节, sha256 %s)"
              % (_rel(dst), len(patched), common.sha256_hex(patched)[:16] + "…"))
    if do_container:
        if cname is None:
            if not quiet:
                print("   容器备用 : 跳过（仅适用于 G3 裸 .bin 固件）")
        else:
            # G3 V2.0 容器备用件（仅少数 V2.0/A1 设备需要；内嵌文件名必须含设备 ID，
            # 如 AD100Pro / AD200Pro / X3C，由设备模块的 container_name 模板给出）
            cdst = os.path.join(out_dir, cname)
            blob = container_lib.build(patched, cname)
            common.write_file(cdst, blob)
            if not quiet:
                print("   容器备用 : %s  (%d 字节, payload %d + footer %d)"
                      % (_rel(cdst), len(blob), len(patched), len(blob) - len(patched)))
    return True, dst


def _ar_secret_from_args(args) -> str:
    """解析 --ar-secret / --ar-secret-file；文件模式按原始字节 SHA-256 前 128 位派生。"""
    path = getattr(args, "ar_secret_file", "") or ""
    if path:
        try:
            return antireplay.derive_ar_secret_from_file(os.path.abspath(path))
        except OSError as exc:
            raise common.PatchError("无法读取 AR 密钥文件: %s" % exc)
        except ValueError as exc:
            raise common.PatchError(str(exc))
    return args.ar_secret or ""


def cmd_patch(args) -> int:
    out_dir = _resolve(args.out)
    os.makedirs(out_dir, exist_ok=True)
    global_opts, _ = common.parse_opt_specs(args.opt, allow_device_prefix=False)
    _patch_one(args.device, args.key, out_dir, args.verify,
               do_container=args.container, options=global_opts,
               ar_secret=_ar_secret_from_args(args))
    return 0


def cmd_ar_from_file(args) -> int:
    """从文件原始字节派生 128-bit AR 密钥（SHA-256 前 128 位），打印结果供复制。"""
    path = os.path.abspath(args.file)
    try:
        sec = antireplay.derive_ar_secret_from_file(path)
    except (OSError, ValueError) as exc:
        raise common.PatchError(str(exc))
    sm = antireplay.classify_ar_secret(sec)
    print("文件     : %s" % path)
    print("AR 密钥  : %s" % sec)
    print("等级     : %s (指纹 s%s)" % (sm["label"], sm["fingerprint"]))
    print("说明     : SHA-256(文件原始字节) 前 128 位；同一文件在 Studio / Android / CLI 均得到同一密钥。")
    print("注意     : 请保持文件逐字节一致（不要把 CRLF 改成 LF 或增删换行），否则派生结果会变化。")
    return 0


def cmd_patch_all(args) -> int:
    out_dir = _resolve(args.out)
    os.makedirs(out_dir, exist_ok=True)
    key = common.key_from_text(args.key)
    global_opts, per_dev_opts = common.parse_opt_specs(args.opt, allow_device_prefix=True)
    avail_ids = devs.available()
    unknown_devs = [d for d in per_dev_opts if d not in avail_ids]
    if unknown_devs:
        raise common.PatchError("--opt 指定了未知设备前缀: %r" % (unknown_devs,))

    # 检查不带设备前缀的 global_opts 至少匹配一台设备，防止拼写错误静默被吞
    if global_opts:
        all_declared: set[str] = set()
        for d in avail_ids:
            m = _load(d)
            for s in (m.DEVICE.get("options") or []):
                all_declared.add(str(s["id"]))
        unmatched = [k for k in global_opts if k not in all_declared]
        if unmatched:
            raise common.PatchError("全局 --opt 包含没有任何设备支持的选项: %r" % (unmatched,))

    print("=== 给全部已实现设备打同一把密钥 0x%04X ===" % key)
    made = []
    skipped = []
    for d in avail_ids:
        mod = _load(d)
        img_path = _resolve(mod.DEVICE["image"])
        if not os.path.isfile(img_path):
            skipped.append((d, _rel(img_path)))
            print("\n== %s (%s)  [跳过：未放置原版固件 %s]"
                  % (mod.DEVICE.get("name", d), d, _rel(img_path)))
            continue
        declared = {str(s["id"]) for s in (mod.DEVICE.get("options") or [])}
        dev_opts = {k: v for k, v in global_opts.items() if k in declared}
        dev_opts.update(per_dev_opts.get(d, {}))
        ok, dst = _patch_one(d, "0x%04X" % key, out_dir, args.verify, quiet=False,
                             do_container=args.container, options=dev_opts or None,
                             ar_secret=_ar_secret_from_args(args))
        made.append(dst)
    print("\n全部完成（%d 个，跳过 %d 个未放固件的设备）:" % (len(made), len(skipped)))
    for m in made:
        print("  " + _rel(m))
    print("\n注意：同一套灯光系统里的灯和引闪器必须使用同一把密钥；刷机时灯和引闪器都要刷。")
    return 0


def cmd_verify(args) -> int:
    mod = _load(args.device)
    info = mod.DEVICE
    key = common.key_from_text(args.key)
    global_opts, _ = common.parse_opt_specs(args.opt, allow_device_prefix=False)
    norm_opts = common.normalize_options(info, global_opts) if global_opts else None
    sec_norm = antireplay.normalize_ar_secret(_ar_secret_from_args(args))
    path = _resolve(args.image)
    data = common.read_file(path)
    orig = _read_original(mod)
    print("既有固件 : %s" % _rel(path))
    print("密钥     : 0x%04X" % key)
    if sec_norm:
        sm = antireplay.classify_ar_secret(sec_norm)
        print("AR 加密  : %s (指纹 s%s)" % (sm["label"], sm["fingerprint"]))
    if norm_opts:
        print("选项     : %s" % ", ".join("%s=%s" % (k, v) for k, v in norm_opts.items()))
    # 1) 与原版比较：差异必须只出现在补丁点内
    diffs = [i for i in range(min(len(data), len(orig))) if data[i] != orig[i]]
    print("差异字节 : %d 个, offset=%s" % (len(diffs), [hex(x) for x in diffs[:16]]))
    ver = getattr(mod, "verify", None)
    if ver is None:
        print("（模块未提供 verify()）")
        return 1
    with antireplay.ar_secret_context(sec_norm):
        results = list(common.call_with_options(ver, data, key, options=norm_opts) or [])
    ok_all = bool(results) and all(r[0] for r in results)
    for ok, msg in results:
        print("  [%s] %s" % ("PASS" if ok else "FAIL", msg))
    print("\n结论:", "PASS" if ok_all else "FAIL")
    return 0 if ok_all else 1


def cmd_info(args) -> int:
    mod = _load(args.device)
    info = feature_config.project(mod.DEVICE)
    print("设备     : %s (%s)" % (info.get("name"), info.get("id")))
    print("原版固件 : %s" % info.get("image"))
    print("基址     : 0x%08X" % info.get("base", 0))
    print("sha256   : %s" % info.get("sha256"))
    if info.get("notes"):
        print("说明     : %s" % info["notes"])
    usage = info.get("usage")
    if isinstance(usage, dict):
        print("使用方式 :")
        for k, label in (("toggle", "开关方式"), ("on_state", "开启效果"),
                         ("off_state", "关闭效果"), ("indicator", "状态指示"),
                         ("side_effect", "副作用"), ("persistence", "掉电保存")):
            if usage.get(k):
                print("  - %-6s: %s" % (label, usage[k]))
    opts = info.get("options") or []
    if opts:
        print("可选开关 (--opt KEY[=VAL]):")
        for spec in opts:
            oid = spec.get("id")
            otype = spec.get("type", "bool")
            default = spec.get("default")
            risk = spec.get("risk", "low")
            label = spec.get("label") or oid
            desc = spec["description"]
            if otype == "enum":
                ch = []
                for c in (spec.get("choices") or []):
                    ch.append(c["value"] if isinstance(c, dict) else str(c))
                type_hint = "enum[%s]" % "|".join(ch)
            else:
                type_hint = "bool"
            print("  - %-16s (%s, 默认=%s, 风险=%s) %s" % (oid, type_hint, default, risk, label))
            if desc:
                print("    %s" % desc)
    return 0


def cmd_preview(args) -> int:
    info = _load(args.device).DEVICE
    current, _ = common.parse_opt_specs(args.opt, allow_device_prefix=False)
    record = feature_config.preview(info, current, minimum=args.minimum, maximum=args.maximum)
    caps = feature_config.catalog.capabilities(args.device, record["after"])
    print(json.dumps(dict(record, device=args.device, capabilities=caps), ensure_ascii=False))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Godox固件私有密钥(CC2500 16 位同步字)补丁工具",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--version", action="version", version="%(prog)s " + common.TOOL_VERSION)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list", help="列出支持的设备与原版固件状态")
    p.set_defaults(fn=cmd_list)

    p = sub.add_parser("keygen", help="生成/派生私有密钥")
    p.add_argument("--passphrase", help="由口令派生（同一口令每次得到同一密钥）")
    p.set_defaults(fn=cmd_keygen)

    p = sub.add_parser("patch", help="给单个设备打补丁")
    p.add_argument("--device", required=True)
    p.add_argument("--key", required=True, help="16 位密钥：6B21 / 0x6B21 / 十进制 / 口令")
    p.add_argument("--ar-secret", default="", help="可选：独立 128-bit AR 加密密钥（32位HEX或强口令，留空兼容旧版）")
    p.add_argument("--ar-secret-file", default="", metavar="FILE",
                   help="可选：从文件派生 AR 密钥（SHA-256 文件原始字节前 128 位，自动填入，优先于 --ar-secret）")
    p.add_argument("--out", default="keypatch/out")
    p.add_argument("--verify", action="store_true", help="打完后做离线验证")
    p.add_argument("--container", action="store_true",
                   help="额外生成 G3 V2.0 容器备用件（*_container.bin，仅 V2.0/A1 设备需要）")
    p.add_argument("--opt", action="append", default=[], metavar="KEY[=VAL]",
                   help="可选固件增强开关（可重复传入），可用 info --device <id> 查看支持项")
    p.set_defaults(fn=cmd_patch)

    p = sub.add_parser("patch-all", help="给全部设备打同一把密钥")
    p.add_argument("--key", required=True)
    p.add_argument("--ar-secret", default="", help="可选：独立 128-bit AR 加密密钥（32位HEX或强口令）")
    p.add_argument("--ar-secret-file", default="", metavar="FILE",
                   help="可选：从文件派生 AR 密钥（SHA-256 文件原始字节前 128 位）")
    p.add_argument("--out", default="keypatch/out")
    p.add_argument("--verify", action="store_true")
    p.add_argument("--container", action="store_true",
                   help="额外生成 G3 V2.0 容器备用件（*_container.bin）")
    p.add_argument("--opt", action="append", default=[], metavar="[DEV:]KEY[=VAL]",
                   help="可选增强开关（支持 device:KEY=VAL 指定单台设备，可重复传入）")
    p.set_defaults(fn=cmd_patch_all)

    p = sub.add_parser("verify", help="验证一个已打好的 bin")
    p.add_argument("--device", required=True)
    p.add_argument("--image", required=True)
    p.add_argument("--key", required=True)
    p.add_argument("--ar-secret", default="", help="与打补丁时一致的独立 AR 加密密钥")
    p.add_argument("--ar-secret-file", default="", metavar="FILE",
                   help="与打补丁时一致的 AR 密钥文件（SHA-256 前 128 位派生）")
    p.add_argument("--opt", action="append", default=[], metavar="KEY[=VAL]",
                   help="与打补丁时一致的可选开关（可重复传入）")
    p.set_defaults(fn=cmd_verify)

    p = sub.add_parser("ar-from-file", help="从文件派生 128-bit AR 密钥（SHA-256 前 128 位）")
    p.add_argument("file", help="包含口令/密钥文本的文件；按原始字节计算，不规范化换行")
    p.set_defaults(fn=cmd_ar_from_file)

    p = sub.add_parser("preview", help="只读预览逐机型功率映射与机内入口")
    p.add_argument("--device", required=True)
    p.add_argument("--opt", action="append", help="当前构建设置 KEY=VALUE，可重复")
    p.add_argument("--minimum", choices=feature_config.MINIMUM)
    p.add_argument("--maximum", choices=feature_config.MAXIMUM)
    p.set_defaults(fn=cmd_preview)

    p = sub.add_parser("info", help="显示设备信息")
    p.add_argument("--device", required=True)
    p.set_defaults(fn=cmd_info)

    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except common.PatchError as e:
        print("错误: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
