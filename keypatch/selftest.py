# -*- coding: utf-8 -*-
"""keypatch 总自检：给全部已就位固件打补丁 + 全部离线验证 + Lead 独立交叉验证。

用法（在 <repo> 根目录下）::

    tools\\python\\python.exe keypatch\\selftest.py
    tools\\python\\python.exe keypatch\\selftest.py --key 6B21 --test-options
    tools\\python\\python.exe keypatch\\selftest.py --strict
    tools\\python\\python.exe keypatch\\selftest.py --out %TEMP%\\kp_test

检查项：
1. 每台设备：原厂 sha256 / 长度校验、apply 成功、verify() 全 PASS、输出长度不变；
   默认未放置原厂固件的设备打印 [SKIP] 不中断，传入 `--strict` 时记为 FAIL；
2. 差异字节数报告（应与各设备补丁点一致，且不会新增长度）；
3. Lead 独立 Unicorn 交叉验证（灯：flag/ID 语义；引闪器双发语义由各设备 verify 覆盖）；
4. 传入 `--test-options` 时，额外覆盖声明了 `DEVICE["options"]` 设备的非默认变体组合。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import common  # noqa: E402
import devices as devs  # noqa: E402


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def resolve(p: str) -> str:
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


def lead_cross_check(device_id: str, patched: bytes, key: int) -> list[tuple[bool, str]]:
    """Lead 的独立 Unicorn 调用级验证（不复用设备模块的 verify）。

    注意：不同设备/版本的"密钥开关"语义不同：
      * ad100 v4：读 RAM 0x20000486（C.Fn 预留槽），flag=1 -> KEY，flag=0 -> 原厂公式；
      * ad200 v2：灯 ID=0 -> KEY，ID>=1 -> 原厂公式；
      * x3c v2/v3：双发语义，由 devices/x3c.py 的 verify 覆盖，这里跳过。
  * x3pros：ID=99 双发语义，由 devices/x3pros.py 的 verify 覆盖，这里跳过。
    """
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    try:
        from call_harness import DEVICES, run
    except Exception as e:  # noqa: BLE001
        return [(False, "Lead harness 不可用: %s" % e)]
    if device_id not in DEVICES or device_id in ("x3c", "x3s", "x3pro", "x3pros"):
        # X3 系列引闪器的密钥模式是双发/长按语义，由设备模块 verify 覆盖；这里跳过
        return [(True, "（%s 的 Lead 交叉验证由设备模块 verify 覆盖）" % device_id)]

    out: list[tuple[bool, str]] = []
    # 灯的「密钥开关」语义：设备模块可用 KEY_FLAG_ADDR 声明自己的开关字节；
    # 未声明时按 v2 语义（ID==0 -> KEY）验证。
    flag_addrs = {"ad100": 0x20000486, "ad200": 0x2000041F}
    try:
        flag_addr = getattr(devs.load(device_id), "KEY_FLAG_ADDR", None)
    except Exception:  # noqa: BLE001
        flag_addr = None
    if isinstance(flag_addr, int) and 0x20000000 <= flag_addr < 0x20040000:
        flag_addrs[device_id] = flag_addr
        try:
            on_value = int(getattr(devs.load(device_id), "KEY_FLAG_ON_VALUE", 1))
        except Exception:  # noqa: BLE001
            on_value = 1
    else:
        on_value = 1
    if device_id in flag_addrs:
        flag_addr = flag_addrs[device_id]
        # flag=ON_VALUE 时应写 KEY ^ ID（CH + ID 双区分，即使撞密钥仍可按 ID 隔离）
        res = run(device_id, patched, ids=(0, 1, 37, 99), key=key,
                  pre_ram={flag_addr: bytes([on_value & 0xFF])})
        for ident, r in res.items():
            want = common.private_sync(key, ident)
            got = r[0] if isinstance(r[0], int) else -1
            out.append((got == want, "flag=0x%02X(ON): ID=%-2d sync=0x%04X 期望 0x%04X"
                        % (on_value, ident, got, want)))
        # flag=0 时回到原厂公式（含 ID=0 -> 50024）
        res = run(device_id, patched, ids=(0, 1, 37, 99), key=key,
                  pre_ram={flag_addr: b"\x00"})
        for ident, r in res.items():
            want = common.ID_NUMERATOR // (ident + 1)
            got = r[0] if isinstance(r[0], int) else -1
            out.append((got == want, "flag=0: ID=%-2d sync=0x%04X 期望 0x%04X"
                        % (ident, got, want)))
        return out

    res = run(device_id, patched, ids=(0, 1, 37, 99), key=key)
    for ident, r in res.items():
        want = key if ident == 0 else common.ID_NUMERATOR // (ident + 1)
        got = r[0] if isinstance(r[0], int) else -1
        out.append((got == want, "ID=%-2d sync=0x%04X 期望 0x%04X" % (ident, got, want)))
    return out


def _option_variants(info: dict) -> list[dict]:
    """为声明了 DEVICE["options"] 的设备构造非默认选项测试用例。"""
    specs = info.get("options") or []
    if not specs:
        return []
    defaults = common.normalize_options(info, {})
    variants: list[dict] = []
    seen: set[tuple] = {tuple(sorted(defaults.items()))}

    def _try_add(raw: dict) -> None:
        try:
            norm = common.normalize_options(info, raw)
        except common.PatchError:
            return
        sig = tuple(sorted(norm.items()))
        if sig not in seen:
            seen.add(sig)
            variants.append(norm)

    # 1) 单项翻转（每个 bool 翻转，每个 enum 测全部非默认 choice）
    for spec in specs:
        oid = str(spec["id"])
        otype = spec.get("type", "bool")
        if otype == "bool":
            cand = dict(defaults)
            cand[oid] = not bool(defaults[oid])
            _try_add(cand)
        elif otype == "enum":
            for item in (spec.get("choices") or []):
                val = str(item["value"]) if isinstance(item, dict) else str(item)
                if val != defaults[oid]:
                    cand = dict(defaults)
                    cand[oid] = val
                    _try_add(cand)

    # 2) 若有多个 bool 项，尝试同时全部开启（合法则测，互斥则自动跳过）
    bool_ids = [str(s["id"]) for s in specs if s.get("type", "bool") == "bool"]
    if len(bool_ids) >= 2:
        cand = dict(defaults)
        for bid in bool_ids:
            cand[bid] = True
        _try_add(cand)

    # 最低档不能隐式打开抗重放、UI 或最高档，且需要覆盖 1.3/1 的叠加补丁。
    if info.get("id") in ("ad200", "ad200a"):
        _try_add({"unlock_8192": True, "overdrive_level": "off",
                  "anti_replay": False, "ui_redesign": False})
        _try_add({"unlock_8192": True, "overdrive_level": "1.3"})
    if info.get("id") == "ad200proii_mask":
        _try_add({"unlock_8192": True, "unlock_1024": False, "overdrive_level": "off",
                  "anti_replay": False, "ui_redesign": False, "led_flash_mode": False})
        _try_add({"unlock_8192": True, "overdrive_level": "1.3"})

    return variants


def _verify_image(ver, data: bytes, key: int, opts: dict) -> list[tuple[bool, str]]:
    if ver is None:
        return [(False, "模块未提供 verify()")]
    try:
        results = list(common.call_with_options(ver, data, key, options=opts or None) or [])
    except Exception as exc:  # noqa: BLE001
        return [(False, "verify() 抛异常: %s" % exc)]
    return results or [(False, "verify() 未返回验证结果")]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="keypatch 总自检")
    ap.add_argument("--key", default="6B21", help="测试用密钥（默认 6B21）")
    ap.add_argument("--out", default=None,
                    help="输出目录（默认临时目录，避免覆盖 keypatch/out 里的正式成品）")
    ap.add_argument("--strict", action="store_true",
                    help="严格模式：缺少原厂固件时记为 FAIL（默认 [SKIP] 不中断）")
    ap.add_argument("--device", action="append", choices=devs.DEVICE_IDS, metavar="ID",
                    help="只自检指定的机型，可重复传入。默认测试完整注册表")
    ap.add_argument("--test-options", action="store_true",
                    help="额外测试每个声明了 DEVICE['options'] 设备的非默认变体组合")
    args = ap.parse_args(argv)

    key = common.key_from_text(args.key)
    if args.out:
        out_dir = resolve(args.out)
    else:
        import tempfile
        out_dir = tempfile.mkdtemp(prefix="keypatch_selftest_")
    os.makedirs(out_dir, exist_ok=True)

    print("=" * 80)
    print("keypatch 总自检   密钥 = 0x%04X  输出目录 = %s" % (key, out_dir))
    print("=" * 80)

    fail = 0
    passed_devs = 0
    skipped_devs = 0
    for device_id in dict.fromkeys(args.device or devs.DEVICE_IDS):
        try:
            mod = devs.load(device_id)
        except Exception as e:  # noqa: BLE001
            mod, err = None, str(e)
        else:
            err = None
        print("\n### %s" % device_id)
        if mod is None:
            if args.strict:
                print("  [FAIL] 模块加载失败 %s" % (err or ""))
                fail += 1
            else:
                print("  [SKIP] 模块未实现 %s" % (err or ""))
                skipped_devs += 1
            continue

        info = mod.DEVICE
        src_path = resolve(info["image"])
        if not os.path.isfile(src_path):
            if args.strict:
                print("  [FAIL] 原厂固件缺失（--strict）: %s" % src_path)
                fail += 1
            else:
                print("  [SKIP] 原厂固件未放置: %s" % info["image"])
                skipped_devs += 1
            continue

        orig = common.read_file(src_path)
        if info.get("sha256") and sha(orig) != info["sha256"]:
            print("  [FAIL] 原厂固件 sha256 不匹配")
            fail += 1
            continue
        norm_opts = common.normalize_options(info, {})
        patched, log = common.call_with_options(mod.apply, orig, key, options=norm_opts or None)
        out_tpl = info.get("out_name", "%s_key{key:04X}.bin" % device_id)
        out_name = common.format_out_name(out_tpl, key, info, norm_opts)
        dst = os.path.join(out_dir, out_name)

        out_size = info.get("out_size", len(orig))
        checks: list[tuple[bool, str]] = [
            (len(patched) == out_size,
             "输出长度 %d 字节（期望 %d%s）" % (len(patched), out_size,
             "，按 out_size 声明延长镜像" if out_size != len(orig) else "，长度不变")),
        ]
        diffs = [i for i, (before, after) in enumerate(zip(orig, patched)) if before != after]
        checks.append((len(diffs) > 0, "差异字节 %d 个（补丁点）" % len(diffs)))
        checks.append((sha(patched) != sha(orig), "输出 sha256 与原厂不同"))

        ver = getattr(mod, "verify", None)
        checks += _verify_image(ver, patched, key, norm_opts)

        checks += lead_cross_check(device_id, patched, key)

        bad = [c for c in checks if not c[0]]
        for ok, msg in checks:
            print("  [%s] %s" % ("PASS" if ok else "FAIL", msg))
        if not bad:
            common.write_file(dst, patched)
            print("  输出: %s" % dst)
        print("  sha256: %s" % sha(patched))
        print("  补丁点:")
        for p in log:
            print("    0x%08X  %-20s -> %-20s %s" %
                  (p.get("addr", 0), p.get("before", "?"), p.get("after", "?"),
                   p.get("desc", "")))

        if args.test_options:
            for vopts in _option_variants(info):
                vlabel = ", ".join("%s=%s" % (k, v) for k, v in vopts.items())
                print("  --- 选项变体 (%s) ---" % vlabel)
                vchecks: list[tuple[bool, str]] = []
                try:
                    vpatched, _vlog = common.call_with_options(mod.apply, orig, key, options=vopts)
                    vname = common.format_out_name(out_tpl, key, info, vopts)
                    vdst = os.path.join(out_dir, vname)
                    vsize = info.get("out_size", len(orig))
                    vchecks.append((len(vpatched) == vsize,
                                    "变体输出长度 %d 字节（期望 %d%s）(%s)"
                                    % (len(vpatched), vsize,
                                       "，按 out_size 声明延长" if vsize != len(orig) else "，长度不变",
                                       vname)))
                    vchecks.append((vname != out_name,
                                    "非默认变体文件名与默认不同 (%s)" % vname))
                    vchecks += _verify_image(ver, vpatched, key, vopts)
                    if all(ok for ok, _ in vchecks):
                        common.write_file(vdst, vpatched)
                except Exception as e:  # noqa: BLE001
                    vchecks.append((False, "变体 (%s) 抛异常: %s" % (vlabel, e)))
                for ok, msg in vchecks:
                    print("    [%s] %s" % ("PASS" if ok else "FAIL", msg))
                bad += [c for c in vchecks if not c[0]]

        if bad:
            fail += 1
            print("  >>> %s 失败 %d 项" % (device_id, len(bad)))
        else:
            passed_devs += 1

    print("\n" + "=" * 80)
    if fail:
        print("总自检结论: FAIL（%d 台通过, %d 台失败, %d 台跳过）"
              % (passed_devs, fail, skipped_devs))
        return 1
    print("总自检结论: ALL PASS（%d 台通过, %d 台跳过）" % (passed_devs, skipped_devs))
    print("提示：成品 bin 在 %s，用官方 G3 升级软件刷入；刷机步骤见 keypatch/README.md" % out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
