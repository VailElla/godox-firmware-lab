#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""studio API 回归测试（stdlib unittest，不依赖 pytest）。

用法：
    tools\\python\\python.exe studio\\tests\\test_api.py -v

测试会：
  * 在随机端口起一个 studio 服务（生成目录用临时目录，不污染 studio/builds）；
  * 校验设备/密钥/生成/下载/上传/历史/静态资源；
  * 用 keypatch.py 命令行对同一把密钥再生成一次，逐字节比对 sha256（强一致性）。
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
STUDIO = os.path.dirname(HERE)
REPO = os.path.dirname(STUDIO)
KEYPATCH = os.path.join(REPO, "keypatch")

for path in (STUDIO, KEYPATCH):
    if path not in sys.path:
        sys.path.insert(0, path)

import server as studio_server  # noqa: E402


def request(port, path, method="GET", data=None, headers=None, timeout=60):
    """返回 (status, body_bytes, headers)。"""
    url = "http://127.0.0.1:%d%s" % (port, path)
    req = urllib.request.Request(url, data=data, method=method)
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


def jrequest(port, path, method="GET", obj=None, data=None, headers=None, timeout=60):
    body = data
    hdrs = dict(headers or {})
    if obj is not None:
        body = json.dumps(obj).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    status, raw, hdrs_out = request(port, path, method, body, hdrs, timeout)
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        parsed = None
    return status, parsed, raw, hdrs_out


class ExportValidationTest(unittest.TestCase):
    """用小型假镜像测试导出流程，CI 无需携带原版固件。"""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        src = self.root / "original.bin"
        src.write_bytes(b"\x00" * 64)
        self.info = {
            "id": "test", "image": str(src), "out_name": "Test_{key:04X}.bin",
            "container_name": "Test_{key:04X}_container.bin",
            "options": [{"id": "low", "type": "bool", "default": False,
                         "filename_tag": {True: "8192"}}],
        }
        self.mod = SimpleNamespace(
            DEVICE=self.info,
            apply=lambda raw, key, options=None: (raw, []),
            verify=lambda raw, key, options=None: [(True, "OK")],
        )
        self.payload = {"key": "6B21", "devices": ["test"], "container": True,
                        "options": {"test": {"low": True}}, "ar_secret": "test passphrase"}
        rows = [{"id": "test", "firmware": {"matches": True}}]
        for name, result in [("_device_rows", rows), ("_load_device", self.mod)]:
            patcher = mock.patch.object(studio_server, name, return_value=result)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_invalid_options_never_retry_with_defaults(self):
        calls = []

        def apply(raw, key, options=None):
            calls.append(options)
            if options:
                raise ValueError("invalid combination")
            return raw, []

        self.mod.apply = apply
        with self.assertRaisesRegex(studio_server.ApiError, "invalid combination"):
            studio_server.api_generate(self.payload, str(self.root))
        self.assertEqual(calls, [{"low": True}])
        self.assertEqual([p.name for p in self.root.iterdir()], ["original.bin"])
        from sim.firmware_store import _call_apply_with_options
        with self.assertRaisesRegex(ValueError, "invalid combination"):
            _call_apply_with_options(self.mod, b"test", 0x6B21, {"low": True})
        self.assertEqual(len(calls), 2)

    def test_container_matches_cli_and_keeps_one_option_and_secret_tag(self):
        import keypatch as cli

        for template in ("Test_{key:04X}_container.bin", None):
            self.info["container_name"] = template
            manifest = studio_server.api_generate(self.payload, str(self.root))
            self.assertEqual(manifest["studio_version"], studio_server.api_health()["version"])
            file = manifest["files"][0]
            name, = file["extra_files"]
            self.assertEqual(name.count("_8192"), 1)
            self.assertEqual(name.count("_s"), 1)
            with mock.patch.object(cli, "_load", return_value=self.mod):
                cli._patch_one("test", "6B21", str(self.root), False, quiet=True,
                               do_container=True, options={"low": True}, ar_secret=self.payload["ar_secret"])
            data = (self.root / manifest["id"] / name).read_bytes()
            self.assertEqual(studio_server.g3_container.verify(data)["name"], name)
            self.assertEqual(data, (self.root / name).read_bytes())

    def test_android_bundle_loads_v100_without_desktop_modules(self):
        from scripts import sync_android_python as mobile_sync

        # 用真实同步脚本构建隔离副本，禁止从桌面 flasher 或 site-packages 补齐缺失模块。
        bundle = self.root / "mobile"
        bundle.mkdir()
        shutil.copy2(mobile_sync.DST / "mobile_studio_api.py", bundle)
        with mock.patch.object(mobile_sync, "DST", bundle):
            mobile_sync.sync()
        code = (
            "import json, sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import mobile_studio_api\n"
            "print(json.dumps([row['id'] for row in json.loads(mobile_studio_api.list_devices_json())]))"
        )
        ids = json.loads(subprocess.check_output([sys.executable, "-I", "-S", "-c", code, str(bundle)]))
        self.assertTrue({"v100c", "v100f", "v100n", "v100o", "v100s"} <= set(ids))

    def test_g1_g2_and_builtin_images_keep_their_original_format(self):
        import keypatch as cli
        mobile_path = os.path.join(REPO, "android_trigger", "app", "src", "main", "python")
        with mock.patch.dict(sys.modules), mock.patch.object(sys, "path", [mobile_path, *sys.path]):
            import mobile_studio_api as mobile

        for ext in (".dfu", ".fri", ".bin"):
            with self.subTest(ext=ext):
                self.info.update(out_name="Test_{key:04X}" + ext, container_builtin=ext == ".bin")
                stock = studio_server.g3_container.build(bytes(64), "Test.bin") if ext == ".bin" else bytes(64)
                Path(self.info["image"]).write_bytes(stock)
                build = studio_server.api_generate(self.payload, str(self.root))
                entry, = build["files"]
                self.assertEqual(entry["extra_files"], [])
                self.assertTrue(entry["warnings"])
                with mock.patch.object(cli, "_load", return_value=self.mod):
                    _, dst = cli._patch_one("test", "6B21", str(self.root), True, quiet=True, do_container=True)
                self.assertFalse((self.root / "Test_6B21_container.bin").exists())
                with mock.patch.object(mobile, "_load_device", return_value=self.mod):
                    result = mobile.generate_firmware("test", stock, 0x6B21, make_container=True)
                self.assertTrue(result["ok"])
                self.assertEqual(result["filename"], Path(dst).name)
                self.assertEqual(result["bytes"], Path(dst).read_bytes())

    def test_builtin_container_cannot_change_identity_or_lose_integrity(self):
        import keypatch as cli
        mobile_path = os.path.join(REPO, "android_trigger", "app", "src", "main", "python")
        with mock.patch.dict(sys.modules), mock.patch.object(sys, "path", [mobile_path, *sys.path]):
            import mobile_studio_api as mobile

        self.info["container_builtin"] = True
        stock = studio_server.g3_container.build(bytes(64), "iT30ProS_V1.07.bin")
        Path(self.info["image"]).write_bytes(stock)
        self.payload["verify"] = False
        for bad in (stock[:-1] + b"X", b"X" + stock[1:], stock.replace(b"ProS", b"ProC")):
            self.mod.apply = mock.Mock(return_value=(bad, []))
            with self.assertRaisesRegex(studio_server.ApiError, "容器"):
                studio_server.api_generate(self.payload, str(self.root))
            with self.assertRaisesRegex(studio_server.ApiError, "容器"):
                studio_server._apply_patch(self.mod, stock, 0x6B21, {}, "")
            with mock.patch.object(cli, "_load", return_value=self.mod):
                with self.assertRaisesRegex(studio_server.common.PatchError, "容器"):
                    cli._patch_one("test", "6B21", str(self.root), False, quiet=True)
            with mock.patch.object(mobile, "_load_device", return_value=self.mod):
                result = mobile.generate_firmware("test", stock, 0x6B21)
                self.assertFalse(result["ok"])
                self.assertNotIn("bytes", result)
            self.assertEqual([p.name for p in self.root.iterdir()], ["original.bin"])

    def test_selftest_rejects_empty_checks_for_default_and_variant(self):
        import selftest

        self.mod.apply = lambda raw, key, options=None: (b"x" * len(raw), [])
        for empty_variant in (False, True):
            self.mod.verify = lambda raw, key, options=None: (
                [] if options["low"] == empty_variant else [(True, "OK")])
            dst = self.root / str(empty_variant)
            with mock.patch.object(selftest.devs, "load", return_value=self.mod), \
                    mock.patch.object(selftest, "lead_cross_check", return_value=[]), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as log:
                code = selftest.main(["--strict", "--test-options", "--device", "ad200",
                                      "--key", "6B21", "--out", str(dst)])
            self.assertEqual(code, 1, log.getvalue())
            self.assertIn("未返回验证结果", log.getvalue())
            self.assertEqual([p.name for p in dst.iterdir()],
                             ["Test_6B21.bin" if empty_variant else "Test_6B21_8192.bin"])

    def test_failed_or_empty_verification_does_not_publish(self):
        import keypatch as cli

        self.payload.pop("ar_secret")
        self.payload.pop("options")
        existing = self.root / "Test_6B21.bin"
        for checks in ([], [(False, "verification failed")]):
            existing.write_bytes(b"previous good build")
            self.mod.verify = mock.Mock(return_value=checks)
            with mock.patch.object(cli, "_load", return_value=self.mod):
                with self.assertRaises(studio_server.common.PatchError):
                    cli._patch_one("test", "6B21", str(self.root), True, quiet=True, do_container=True)
            self.assertEqual(existing.read_bytes(), b"previous good build")
            self.assertFalse((self.root / "Test_6B21_container.bin").exists())
            with self.assertRaises(studio_server.ApiError):
                studio_server.api_generate(self.payload, str(self.root))
            self.assertFalse(any(p.is_dir() for p in self.root.iterdir()))

    def test_replacing_same_size_file_with_preserved_time_invalidates_cache(self):
        def replace(path, data):
            stamp = path.stat().st_mtime_ns
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            self.assertEqual(path.stat().st_size, tmp.stat().st_size)
            os.utime(tmp, ns=(stamp, stamp))
            os.replace(tmp, path)

        image = Path(self.info["image"])
        old = studio_server._cached_file_sha256(str(image))
        data = b"\x01" * 64
        replace(image, data)
        new = studio_server._cached_file_sha256(str(image))
        self.assertNotEqual(old, new)
        self.assertEqual(new, (True, len(data), studio_server.common.sha256_hex(data)))

        fetcher = studio_server.fw_fetcher
        source = self.root / "official_sources.json"
        source.write_bytes(b'{"test":{"version":"1"}}')
        with mock.patch.object(fetcher, "SOURCES_PATH", str(source)), \
             mock.patch.object(fetcher, "_sources_cache", (None, {})):
            self.assertEqual(fetcher.get_sources()["test"]["version"], "1")
            replace(source, b'{"test":{"version":"2"}}')
            self.assertEqual(fetcher.get_sources()["test"]["version"], "2")

    @unittest.skipIf(os.name == "nt", "Windows 创建符号链接需要额外权限")
    def test_fetch_checks_both_the_read_and_replacement_paths(self):
        fetcher = studio_server.fw_fetcher
        devices = self.root / "devices"
        devices.mkdir()
        original = devices / "stock.bin"
        original.write_bytes(b"original")
        with mock.patch.object(fetcher, "REPO", str(self.root)):
            local = devices / "image.bin"
            local.symlink_to(original)
            self.assertEqual(Path(fetcher._safe_target_path(str(local), "image.bin")), local.resolve().parent / local.name)
            outside = self.root / "other.bin"
            outside.symlink_to(original)
            external = devices / "external.bin"
            external.symlink_to(self.root / "original.bin")
            for invalid in (outside, external):
                with self.assertRaises(ValueError):
                    fetcher._safe_target_path(str(invalid))

    def test_upload_preserves_link_target_and_failed_replace_preserves_mode(self):
        original = Path(self.info["image"])
        original.chmod(0o444)
        link = self.root / "linked.bin"
        link.symlink_to(original)
        self.info["image"] = str(link)
        data = b"new image"
        self.info["sha256"] = studio_server.common.sha256_hex(data)
        studio_server.api_upload("test", data)
        self.assertEqual(original.stat().st_mode & 0o777, 0o444)
        self.assertEqual(original.read_bytes(), b"\x00" * 64)
        self.assertEqual(link.read_bytes(), data)
        self.assertFalse(link.is_symlink())
        self.info["image"] = str(original)
        with mock.patch.object(os, "replace", side_effect=PermissionError("read-only")):
            with self.assertRaises(studio_server.ApiError):
                studio_server.api_upload("test", data)
        self.assertEqual(original.stat().st_mode & 0o777, 0o444)
        self.assertEqual(set(self.root.iterdir()), {link, original})


class StudioApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builds_dir = tempfile.mkdtemp(prefix="studio-test-builds-")
        cls.httpd = studio_server.make_server("127.0.0.1", 0, cls.builds_dir)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        status, parsed, _, _ = jrequest(cls.port, "/api/devices")
        assert status == 200 and parsed and parsed.get("ok"), "设备接口不可用"
        cls.devices = {d["id"]: d for d in parsed["devices"]}
        cls.ready_ids = [d for d, row in cls.devices.items() if row["firmware"]["matches"]]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        shutil.rmtree(cls.builds_dir, ignore_errors=True)

    # ---------------------------------------------------------------- health
    def test_health(self):
        status, parsed, _, _ = jrequest(self.port, "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(parsed["ok"])
        self.assertGreaterEqual(parsed["devices"], 1)
        self.assertTrue(parsed.get("version"))

    def test_ad200_verify_rejects_short_images(self):
        for device_id in ("ad200", "ad200a", "ad200proii_mask"):
            with self.subTest(device=device_id):
                mod = studio_server._load_device(device_id)
                checks = mod.verify(b"\x00" * 8, 0x6B21)
                self.assertTrue(any(not ok for ok, _ in checks))

    def test_ad200proii_low_power_options_and_filename(self):
        mod = studio_server._load_device("ad200proii_mask")
        common = studio_server.common
        defaults = common.normalize_options(mod.DEVICE)
        self.assertFalse(defaults["unlock_8192"])
        self.assertTrue(defaults["unlock_1024"])
        raw = {"unlock_8192": True, "unlock_1024": False}
        self.assertEqual(common.normalize_options(mod.DEVICE, raw), {**defaults, "unlock_8192": True})
        name = common.format_out_name(mod.DEVICE["out_name"], 0x6B21, mod.DEVICE, raw)
        self.assertTrue(name.endswith("_8192.bin"))
        self.assertNotIn("no1024", name)
        self.assertFalse(raw["unlock_1024"])

    def test_ad200proii_pulse_without_stock_image(self):
        """CI 无需分发原版固件即可执行新增的 Thumb 脉宽分支。"""
        try:
            from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
        except ImportError:
            self.skipTest("未安装 Unicorn")
        mod = studio_server._load_device("ad200proii_mask")
        for level in ("off", "1.1", "1.3"):
            opts = mod._norm_options({"unlock_8192": True, "overdrive_level": level})
            patches, meta = mod._build_all_patches(0x6B21, opts)
            image = {addr: data for addr, data, _ in patches}
            start = mod.STYLE_DUP_ADDR
            uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
            uc.mem_map(start & ~0xFFF, 4096)
            uc.mem_write(start, image[start])
            uc.mem_map(0x20000000, 4096)
            uc.mem_write(mod.RAM_MODE_FLAGS, b"\x01")
            pulse_fn = meta["labels_extra"]["micro_pulse"]
            for head, sub, expected in ((1, 6, [35, 28, 22]), (3, 7, [42, 34, 27]),
                                        (4, 4, [0, 0, 0]), (5, 5, [0, 0, 0])):
                uc.mem_write(mod.RAM_HEAD_TYPE, bytes([head]))
                uc.mem_write(mod.RAM_HEAD_SUB, bytes([sub]))
                codes = (110, 120, 130, 131, 255)
                pulses = [mod._call(uc, 0x20000F00, pulse_fn, {0: code}) for code in codes]
                self.assertEqual(pulses, expected + [0, 0], (level, head))

    def test_ad200proii_low_power_image(self):
        if "ad200proii_mask" not in self.ready_ids:
            self.skipTest("未放置 AD200 Pro II V1.05 原版固件")
        mod = studio_server._load_device("ad200proii_mask")
        original = studio_server.common.read_file(studio_server._resolve(mod.DEVICE["image"]))
        key = 0x6B21
        opts = {"unlock_8192": True, "unlock_1024": False, "overdrive_level": "off",
                "anti_replay": False, "ui_redesign": False, "led_flash_mode": False}
        status, resp, _, _ = jrequest(self.port, "/api/generate", "POST", {
            "devices": ["ad200proii_mask"], "key": "6B21", "verify": True, "auto_fetch": False,
            "options": {"ad200proii_mask": opts},
        })
        self.assertEqual(status, 200, resp)
        entry = resp["build"]["files"][0]
        self.assertIn("_8192", entry["filename"])
        self.assertNotIn("no1024", entry["filename"])
        status, image, _ = request(self.port, entry["download"])
        self.assertEqual(status, 200)
        normalized = studio_server.common.normalize_options(mod.DEVICE, opts)
        self.assertEqual(image, mod.apply(original, key, options={**opts, "unlock_1024": True})[0])
        checks = mod.verify(image, key, options=normalized)
        self.assertTrue(checks)
        self.assertEqual([msg for ok, msg in checks if not ok], [])
        for addr in (mod.STYLE_DUP_ADDR, mod.PROP_INDEX_LITERAL, mod.FN_HV_CHARGE_WAIT,
                     0x08019A7A, 0x080177CE):
            with self.subTest(address=hex(addr)):
                damaged = bytearray(image)
                damaged[addr - mod.BASE] ^= 1
                self.assertTrue(any(not ok for ok, _ in mod.verify(bytes(damaged), key, options=normalized)))
        self.assertTrue(any(not ok for ok, _ in mod.verify(image, key, options={**opts, "unlock_8192": False})))

    def test_repack_preserves_embedded_model_and_rejects_bad_md5(self):
        from flasher.firmware_probe import pack_g3_v2_container
        packed = pack_g3_v2_container(b"firmware", "iT30ProSiT30SV480S_V1.07.bin")
        for data, expected_status in ((packed, 200), (b"\xff" + packed[1:], 400)):
            status, inspected, _, _ = jrequest(
                self.port, "/api/flasher/inspect", "POST", data=data,
                headers={"Content-Type": "application/octet-stream", "X-Filename": "renamed.bin"})
            self.assertEqual(status, 200)
            status, _, raw, _ = jrequest(self.port, "/api/flasher/pack-v2", "POST",
                                         {"token": inspected["token"]})
            self.assertEqual(status, expected_status)
            if status == 200:
                self.assertEqual(raw, packed)

    def test_ad200_extended_power_verification(self):
        """两种硬件版均需按原版镜像校验选项、配对密钥及补丁范围。"""
        target_ids = [i for i in ("ad200", "ad200a") if i in self.ready_ids]
        if not target_ids:
            self.skipTest("未放置 AD200 Pro 原版固件")
        for device_id in target_ids:
            with self.subTest(device=device_id):
                mod = studio_server._load_device(device_id)
                with open(studio_server._resolve(mod.DEVICE["image"]), "rb") as f:
                    original = f.read()
                opts = dict(unlock_8192=True, overdrive_level="off", ui_redesign=False,
                            anti_replay=False)
                patched, _ = mod.apply(original, 0x6B21, options=opts)
                default_high, _ = mod.apply(original, 0x6B21, options={"unlock_8192": True})
                self.assertNotEqual(patched, default_high)
                for selected in (opts, None):
                    checks = mod.verify(patched, 0x6B21, options=selected)
                    self.assertTrue(checks)
                    self.assertEqual([msg for ok, msg in checks if not ok], [])
                changed = patched[:4095] + bytes([patched[4095] ^ 1]) + patched[4096:]
                for image, key in ((patched, 0xD798), (changed, 0x6B21),
                                   (default_high, 0x6B21), (patched[:-1], 0x6B21)):
                    checks = mod.verify(image, key, options=opts)
                    self.assertTrue(any(not ok for ok, _ in checks))

    # --------------------------------------------------------------- devices
    def test_devices_registry(self):
        status, parsed, _, _ = jrequest(self.port, "/api/devices")
        self.assertEqual(status, 200)
        ids = {d["id"] for d in parsed["devices"]}
        self.assertIn("x3c", ids)
        self.assertIn("x3pros", ids)
        self.assertIn("x3s", ids)
        self.assertIn("x2ts", ids)
        self.assertIn("x2tc", ids)
        self.assertIn("ad100", ids)
        self.assertIn("ad200", ids)
        self.assertIn("v1c", ids)
        self.assertIn("v1s", ids)
        self.assertIn("v860iiis", ids)
        self.assertIn("v860iiic", ids)
        for row in parsed["devices"]:
            for key in ("id", "name", "kind", "model", "firmware_version",
                        "out_name", "original_sha256", "firmware", "features"):
                self.assertIn(key, row)
            self.assertIn(row["kind"], ("flash", "trigger"))
            self.assertIn("present", row["firmware"])
            self.assertIn("matches", row["firmware"])
        rules = parsed["key_rules"]
        self.assertEqual(rules["width"], 4)
        self.assertEqual(len(rules["public_sync_values"]), 100)

    IT_GR = ("it30pros", "it30proc", "it30pron", "it30prof", "it30proo", "it30prol")
    V100_GR = ("v100s", "v100c", "v100n", "v100f", "v100o")
    X3_PRO = ("x3pros", "x3pro", "x3pron", "x3prof", "x3proo")

    def test_ttl_menu_coverage_and_build_options(self):
        """The device card and its switches must describe the same build."""
        def controls(options):
            return [{k: v for k, v in o.items() if k not in ("label", "description", "desc")}
                    for o in options]

        tx = {"it32", "it32r", "x3c", "x3s", "x3n", "x3f", "x3o", "x3l", *self.X3_PRO, *self.IT_GR, *self.V100_GR}
        rx = {"it32", "it32r", *self.IT_GR, *self.V100_GR}
        self.assertTrue(tx.issubset(self.devices))
        for model, row in self.devices.items():
            with self.subTest(model=model):
                features = {f["name"]: f["effect"] for f in row["feature_summary"]["added_features"]}
                self.assertEqual("TTL 发射" in features, model in tx)
                self.assertEqual("TTL 接收" in features, model in rx)
                if model in tx:
                    for label in ("标准原版协议", "精准线性协议", "KEY OFF", "关闭抗重放"):
                        self.assertIn(label, features["TTL 发射"])
                if model in rx:
                    for label in ("自动", "仅标准"):
                        self.assertIn(label, features["TTL 接收"])
                if model in self.X3_PRO:
                    self.assertIn("触摸屏入口", features["TTL 发射"])
                if model in self.IT_GR:
                    for title in ("TTL 发射", "TTL 接收"):
                        self.assertIn("主控 Gr 滑动选组", features[title])
                if model in self.V100_GR:
                    self.assertIn("无需开启 Gr", features["TTL 发射"])
                raw = studio_server._load_device(model).DEVICE.get("options", [])
                opts = row.get("options", [])
                self.assertEqual(controls(opts), json.loads(json.dumps(controls(raw))))
                for opt in opts:
                    if opt["id"] in ("canon_ttl", "native_ttl"):
                        desc = opt.get("description") or opt["desc"]
                        if model in tx:
                            self.assertEqual(opt["label"], "TTL 发射")
                            self.assertEqual(desc, features["TTL 发射"])
                        else:
                            self.assertIn("生成固件时", desc)
                            self.assertIn("标准原版协议", desc)
                text = json.dumps(row, ensure_ascii=False)
                self.assertNotRegex(text, r"TTL协议|TTL Proto|仅 X3 / X3 Pro|独立 TTL 收发选择|Godox原版协议")

    def test_ttl_legacy_content_display_is_non_mutating(self):
        device = {
            "notes": "设置「TTL协议 / TTL Protocol」",
            "usage": {"tip": "TTL协议 / TTL Proto", "other": "TTL/M"},
            "options": [{"id": "native_ttl", "desc": "TTL协议", "default": True},
                        {"id": "touch_ui", "default": False}],
        }
        before = json.dumps(device)
        row = studio_server._studio_ttl_info("x3pros", device)
        self.assertEqual(json.dumps(device), before)
        self.assertEqual(row["notes"], "设置「TTL 发射 / TTL TX」")
        self.assertEqual(row["usage"], {"tip": "TTL 发射 / TTL TX", "other": "TTL/M"})
        self.assertIn("触摸屏入口", row["options"][0]["desc"])
        gr = {"id": "tx_gr_scroll", "desc": "常亮灯管理和独立 TTL 收发选择。"}
        row = studio_server._studio_ttl_info("it30pros", {"options": [gr, device["options"][0]]})
        self.assertIn("TTL 发射和 TTL 接收", row["options"][0]["desc"])
        self.assertIn("独立 TTL 收发选择", gr["desc"])
        rx_only = studio_server._studio_ttl_info("it30pros", {"options": [gr]})
        self.assertEqual(rx_only["options"][0]["desc"], "常亮灯管理和 TTL 接收。")

    def test_ttl_batch_help_matches_device_menus(self):
        # Read the bundled labels even when the active content pack predates them.
        import runpy
        menu = runpy.run_path(os.path.join(KEYPATCH, "families", "ttl_labels.py"))
        status, raw, _ = request(self.port, "/")
        self.assertEqual(status, 200)
        text = raw.decode("utf-8").split('id="ttl-switch-hint"', 1)[1].split("</details>", 1)[0]
        for label in (f"{menu['TX_CN']} → {menu['STANDARD_CN']}", f"{menu['TX_CN']} → {menu['LINEAR_CN']}",
                      f"{menu['RX_CN']} → {menu['AUTO_CN']}", menu["STANDARD_ONLY_CN"],
                      "KEY OFF", "关闭抗重放", "X3 Pro", "iT30 Pro", "V100", "V480"):
            self.assertIn(label, text)
        self.assertNotIn("仅 X3", text)

    def _assert_control_option(self, option, models, suffix):
        import common

        for model in models:
            dev = self.devices[model]
            default = common.normalize_options(dev)[option]
            self.assertIs(type(default), bool)
            if option == "group_controls":
                self.assertTrue(default)
            for enabled in (False, True):
                tag = "" if enabled == default else "_" + ("" if enabled else "no") + suffix
                end = f"D798{tag}.bin"
                opts = common.normalize_options(dev, {option: enabled})
                filename = common.format_out_name(dev["out_name"], 0xD798, dev, opts)
                self.assertTrue(filename.endswith(end), filename)

    def test_it30pros_gr_option(self):
        """All registered mounts must expose exactly one group control layer."""
        import hashlib
        from families import it30pros_gr_code as code

        for name, expected in (("tx_gr_scroll", self.IT_GR + self.V100_GR),
                               ("group_controls", self.X3_PRO)):
            models = [row["id"] for row in self.devices.values()
                      for opt in row.get("options", []) if opt["id"] == name]
            self.assertCountEqual(models, expected)
        self._assert_control_option("tx_gr_scroll", self.IT_GR, "grscroll")
        self._assert_control_option("tx_gr_scroll", self.V100_GR, "grcontrols")
        self._assert_control_option("group_controls", self.X3_PRO, "group")
        root = Path(REPO, "devices/it30pros/gr_scroll")
        fonts = Path(REPO, "devices/it32/preset_page/layers/it32-preset-page")
        sources = [root / name for name in ("groups.c", "presets.h", "preset_ui.h",
                                           "shoot.h", "menu.h", "menu_font.S", "targets.py")]
        sources += [fonts / name for name in ("ui/font.S", "ui/action_font.S", "entry/caption_font.S")]
        self._assert_control_sources(code, sources)
        self.assertEqual(code.ASSETS, 0x0809BB00)
        self.assertEqual(code.OTHER_ASSETS, 0x0809BE00)
        self.assertEqual(hashlib.sha256(code.ASSET_DATA).hexdigest(), code.ASSET_SHA256)

    def _assert_control_sources(self, code, sources):
        import hashlib

        digest = hashlib.sha256()
        for source in sources:
            digest.update(source.read_text(encoding="utf-8").encode("utf-8"))
        self.assertEqual(digest.hexdigest(), code.SOURCE_SHA256)
        self.assertEqual(hashlib.sha256(code.CODE).hexdigest(), code.CODE_SHA256)

    def test_x3pros_single_group_option(self):
        """Apply and undo every X3 Pro layout without a firmware file."""
        from families import x3pros_group as group, x3pros_group_code as code

        self._assert_control_sources(code, [Path(REPO, "devices/x3pros/group_controls/controls.c"),
                                           Path(REPO, "keypatch/families/x3pro_layout.py")])
        self.assertCountEqual(group.LAYOUTS, self.X3_PRO)
        self.assertCountEqual(code.VARIANTS, self.X3_PRO[1:])
        for model in self.X3_PRO:
            with self.subTest(model=model):
                sample = bytearray(b"\xff" * group.LAYOUTS[model].size)
                for address, before, _, _ in group.patches(model):
                    offset = address - group.BASE
                    sample[offset:offset + len(before)] = before
                patched = group.apply(bytes(sample), [], model)
                original, checks = group.verify_and_restore(patched, None, model)
                self.assertTrue(checks and all(ok for ok, _ in checks))
                self.assertEqual(original, sample)
                with self.assertRaises(ValueError):
                    group.apply(patched, [], model)
                damaged = bytearray(patched)
                damaged[group.START - group.BASE + 5] ^= 1
                _, checks = group.verify_and_restore(bytes(damaged), True, model)
                self.assertFalse(all(ok for ok, _ in checks))

    def test_v100s_gr_overlay(self):
        """Check every overlay and hook without requiring local RC9 images."""
        from families import v100s_gr as gr, v100s_gr_code as code

        root = Path(REPO, "devices/v100s/gr_controls")
        self._assert_control_sources(code, [root / f for f in ("groups.c", "metering.h", "extra_meter.h", "scenes.h", "targets.py", "lamps.h")])
        self.assertEqual(code.START, 0x080E0000)
        self.assertCountEqual(code.VARIANTS, self.V100_GR[1:])
        for model in self.V100_GR:
            with self.subTest(model=model):
                end = int(self.devices[model]["base"], 0)
                for start, old, new, _ in sorted(gr.patches(model)):
                    self.assertGreaterEqual(start, end)
                    self.assertEqual(len(old), len(new))
                    self.assertNotEqual(old, new)
                    end = start + len(new)
                self.assertLessEqual(end, 0x080E8000)
        with patch.object(code, "CODE", code.CODE[:-1]), self.assertRaises(ValueError):
            gr.patches()
        with patch.dict(code.ENTRIES, {"gr_mount": code.START - 2}), self.assertRaises(ValueError):
            gr.patches()

    def test_control_module_integrity(self):
        """Reject truncated, oversized, trailing and wrong-digest sibling streams."""
        from families import v100s_gr_code as code
        from families.control_code import expand

        _, digest, packed = code.VARIANTS["v100c"]
        payload = expand(code.CODE, packed, digest, 0x8000)
        for data, expected, limit in ((packed[:-1], digest, 0x8000),
                                      (packed, digest, len(payload) - 1),
                                      (packed + b"!", digest, 0x8000),
                                      (packed, code.CODE_SHA256, 0x8000)):
            with self.assertRaises(ValueError):
                expand(code.CODE, data, expected, limit)

    def test_it30pros_gr_relocations(self):
        """Check per-image continuations and flash bounds on firmware-free CI."""
        import struct
        from dataclasses import replace

        from devices import load
        from families import it30pros_gr as gr

        self.assertCountEqual(gr.VARIANTS, self.IT_GR[1:])
        self.assertCountEqual(gr.HOOKS, self.IT_GR)
        self.assertCountEqual(gr.VIEW, self.IT_GR)
        for model in self.IT_GR:
            with self.subTest(model=model):
                spec = load(model).SPEC
                ext = spec.ext
                slots = gr.SLOTS if model == "it30pros" else gr.VARIANTS[model][1]
                symbols = {name: ext.ext_cave_va + 4 * i for i, name in enumerate(slots)}
                linked, entries, address, data = gr._bind(spec, symbols)
                self.assertGreater(len(data), 0)
                self.assertLessEqual(address + len(data), 0x080A0000)
                self.assertLessEqual(gr.START + len(linked), 0x080A8000)
                self.assertTrue(all(gr.START <= target < gr.START + len(linked)
                                    and not target % 2 for target in entries.values()))
                self.assertIn("gr_shot_sync", entries)
                spans = [(va, len(bytes.fromhex(old))) for va, old, _, _ in gr.HOOKS[model]]
                spans.extend((va, 4) for _, _, sites in gr.VIEW[model] for va in sites)
                end = 0x0800C000
                for va, size in sorted(spans):
                    self.assertGreaterEqual(va, end)
                    end = va + size
                self.assertLessEqual(end, address)
                for _, _, name, _ in gr.HOOKS[model]:
                    self.assertIn(name, entries)
                for name, offset in slots.items():
                    self.assertEqual(struct.unpack_from("<I", linked, offset)[0], symbols[name] | 1)
                del symbols["cave_sbar_wrap"]
                stock_bar = gr.bind_code(spec, symbols)
                self.assertEqual(struct.unpack_from("<I", stock_bar, slots["cave_sbar_wrap"])[0],
                                 ext.sbar_va | 1)
                for invalid in (None, ext.ext_cave_va + 1, gr.START, ext.ext_cave_va + ext.ext_cave_size):
                    with self.assertRaises(ValueError):
                        gr.bind_code(spec, dict(symbols, cave_eep_load_pop=invalid))
                with self.assertRaises(ValueError):
                    gr.bind_code(replace(spec, version="unknown"), symbols)
                for name in ("cave_car_title", "cave_car_add_tiles", "cave_nttl_rx"):
                    with self.assertRaises(ValueError):
                        gr.bind_code(spec, {k: v for k, v in symbols.items() if k != name})

    def _control_outputs(self, models, name, suffix):
        """Exercise the normal Studio API for all locally available mounts."""
        available = [model for model in models if model in self.ready_ids]
        if not available:
            self.skipTest("No matching images installed")
        results = []
        for model in available:
            with self.subTest(model=model):
                outputs = []
                for opts in ({}, {name: False}, {name: True}):
                    status, parsed, _, _ = jrequest(self.port, "/api/generate", "POST",
                                                    {"key": "D798", "devices": [model], "verify": True,
                                                     "options": {model: opts}}, timeout=180)
                    self.assertEqual(status, 200, parsed)
                    entry, = parsed["build"]["files"]
                    self.assertTrue(entry["verify_results"])
                    self.assertTrue(all(row["ok"] for row in entry["verify_results"]))
                    spec = next(o for o in self.devices[model]["options"] if o["id"] == name)
                    default = spec["default"]
                    enabled = opts.get(name, default)
                    self.assertEqual(f"_{suffix}." in entry["filename"], enabled and not default)
                    self.assertEqual(f"_no{suffix}." in entry["filename"], not enabled and default)
                    status, raw, _ = request(self.port, entry["download"])
                    self.assertEqual(status, 200)
                    outputs.append(raw)
                self.assertEqual(outputs[0], outputs[1 + default])
                self.assertNotEqual(outputs[1], outputs[2])
                results.append((model, outputs[1], outputs[2], entry["filename"]))
        return results

    def test_x3pros_single_group_generate(self):
        from families import x3pros_group as group

        for model, base, enabled, _ in self._control_outputs(self.X3_PRO, "group_controls", "group"):
            self.assertEqual(enabled, group.apply(base, [], model))

    def test_v100s_gr_generate(self):
        from devices import load
        from families import v100s_gr

        for model, base, enabled, _ in self._control_outputs(self.V100_GR, "tx_gr_scroll", "grcontrols"):
            # Generate just the settings menu, then check every hook against its input.
            module = load(model)
            with patch.object(v100s_gr, "patches", return_value=[]):
                menu_only, _ = module.apply((Path(REPO) / module.DEVICE["image"]).read_bytes(),
                                            0xD798, {"tx_gr_scroll": True})
            self.assertNotEqual(menu_only, base)
            expected = bytearray(menu_only)
            for address, old, new, _ in v100s_gr.patches(model):
                offset = address - int(self.devices[model]["base"], 0)
                self.assertEqual(expected[offset:offset + len(old)], old)
                expected[offset:offset + len(old)] = new
            self.assertEqual(enabled, expected)

    def test_it30pros_gr_generate(self):
        import common
        from devices import load
        from families import cm4_proii as engine
        from families import it30pros_gr as gr
        from flasher.firmware_probe import inspect_firmware, g3_device_id_matches_firmware

        for model, base, enabled, filename in self._control_outputs(self.IT_GR, "tx_gr_scroll", "grscroll"):
            fw = inspect_firmware(enabled, filename=filename)
            self.assertTrue(fw.valid and fw.g3_is_v2_container)
            self.assertEqual(fw.payload_size, 688128)
            self.assertTrue(g3_device_id_matches_firmware("iT30Pro" + model[-1].upper(), fw))
            spec = load(model).SPEC
            symbols = {name: spec.ext.ext_cave_va + 4 * i for i, name in enumerate(gr.SLOTS)}
            _, _, va, data = gr._bind(spec, symbols)
            start = va - 0x0800C000
            end = start + len(data)
            self.assertEqual(base[start:end], b"\xff" * len(data))
            self.assertEqual(enabled[start:end], data)
            # Gr adds a runtime protocol selector to the transmitter.
            # Check each complete reservation against its own plan. Keep
            # every gap byte-identical to the input, including unused padding.
            limit = 688128 if model == "it30pros" else spec.ext.ext_cave_va - engine.BASE
            ttl = 0x080A8000 - engine.BASE
            start = spec.ext.ext_cave_va - engine.BASE
            end = start + spec.ext.ext_cave_size
            if model == "it30pros":
                # S shares a 32 KiB reservation with Gr and the HSS helper.
                end = gr.START - engine.BASE
            module = load(model)
            original = (Path(REPO) / module.DEVICE["image"]).read_bytes()[:688128]
            for scroll, image in ((False, base), (True, enabled)):
                opts = common.normalize_options(module.DEVICE, {"tx_gr_scroll": scroll})
                patches, labels = engine._plan_it(spec, 0xD798, original, opts)
                planned = bytearray(original[ttl:limit])
                for address, _, patch_bytes, _ in patches:
                    if ttl <= address < limit:
                        self.assertLessEqual(address + len(patch_bytes), limit)
                        planned[address - ttl:address - ttl + len(patch_bytes)] = patch_bytes
                self.assertEqual(image[ttl:limit], planned)
                (blob,) = [value for pos, _, value, _ in patches if pos == start]
                self.assertLessEqual(start + len(blob), end)
                self.assertEqual(image[start:end], blob + original[start + len(blob):end])
                self.assertEqual("sht_arm" in labels, not scroll)
                self.assertEqual("ts_shoot" in labels, not scroll)
                if scroll:
                    linked = gr.bind_code(spec, labels)
                    pos = gr.START - engine.BASE
                    self.assertEqual(enabled[pos:pos + len(linked)], linked)
                    self.assertEqual(base[pos:pos + len(linked)], b"\xff" * len(linked))
                    if model == "it30pros":
                        self.assertEqual(base[pos + len(linked):ttl], enabled[pos + len(linked):ttl])
                for text in (b"SHT\0", b"Shoot: ONE\0", b"Shoot: ALL\0"):
                    self.assertEqual(blob.count(text), int(not scroll))

    # ------------------------------------------------------------------- key
    def test_key_validate_ok(self):
        status, parsed, _, _ = jrequest(self.port, "/api/key/validate",
                                        "POST", {"text": "D798"})
        self.assertEqual(status, 200)
        self.assertEqual(parsed["key"]["hex"], "0xD798")
        self.assertEqual(parsed["key"]["sync1"], "0xD7")
        self.assertEqual(parsed["key"]["sync0"], "0x98")

    def test_key_validate_forbidden(self):
        status, parsed, _, _ = jrequest(self.port, "/api/key/validate",
                                        "POST", {"text": "FFFF"})
        self.assertEqual(status, 400)
        self.assertFalse(parsed["ok"])
        self.assertIn("error", parsed)
        self.assertIn("suggest", parsed)

    def test_key_validate_public_sync_conflict(self):
        # 取一个原版同步字（如 ID=0 -> 50024 = 0xC368），必须被拒绝
        status, parsed, _, _ = jrequest(self.port, "/api/key/validate",
                                        "POST", {"text": "C368"})
        self.assertEqual(status, 400)
        self.assertFalse(parsed["ok"])

    def test_key_random_and_derive(self):
        status, parsed, _, _ = jrequest(self.port, "/api/key/random", "POST", {})
        self.assertEqual(status, 200)
        self.assertTrue(parsed["ok"])
        first = parsed["key"]["hex"]
        status, parsed2, _, _ = jrequest(self.port, "/api/key/derive",
                                        "POST", {"passphrase": "godox-test"})
        self.assertEqual(status, 200)
        status, parsed3, _, _ = jrequest(self.port, "/api/key/derive",
                                        "POST", {"passphrase": "godox-test"})
        self.assertEqual(parsed2["key"]["hex"], parsed3["key"]["hex"])
        self.assertEqual(len(first), 6)

    # -------------------------------------------------------------- generate
    def _require_ready(self):
        if not self.ready_ids:
            self.skipTest("原版固件未就位，跳过生成相关测试")

    def test_generate_all_no_verify(self):
        self._require_ready()
        status, parsed, _, _ = jrequest(self.port, "/api/generate", "POST",
                                        {"key": "D798", "devices": self.ready_ids,
                                         "verify": False, "container": False},
                                        timeout=120)
        self.assertEqual(status, 200, parsed)
        build = parsed["build"]
        self.assertEqual(build["key"]["hex"], "0xD798")
        self.assertEqual(len(build["files"]), len(self.ready_ids))
        by_dev = {f["device"]: f for f in build["files"]}
        for device_id in self.ready_ids:
            info = self.devices[device_id]
            entry = by_dev[device_id]
            self.assertEqual(entry["size"], info.get("out_size") or info["firmware"]["size"])
            self.assertNotEqual(entry["sha256"], info["original_sha256"])
            self.assertTrue(entry["filename"].startswith(info["out_name"].split("{")[0]))
            self.assertGreaterEqual(entry["patch_count"], 1)
            self.assertTrue(entry["patch_log"])
            # 单文件下载内容与 sha256 一致
            status, raw, hdrs = request(self.port, entry["download"])
            self.assertEqual(status, 200)
            self.assertEqual(studio_server._sha256(raw), entry["sha256"])
            self.assertIn("attachment", hdrs.get("Content-Disposition", ""))
        # zip 打包
        status, raw, _ = request(self.port, build["zip"])
        self.assertEqual(status, 200)
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = set(zf.namelist())
            for entry in build["files"]:
                self.assertIn(entry["filename"], names)
        # 历史记录
        status, parsed_hist, _, _ = jrequest(self.port, "/api/builds")
        self.assertEqual(status, 200)
        self.assertIn(build["id"], [b["id"] for b in parsed_hist["builds"]])
        # manifest
        status, parsed_manifest, _, _ = jrequest(self.port, "/api/builds/" + build["id"])
        self.assertEqual(status, 200)
        self.assertEqual(parsed_manifest["id"], build["id"])
        self.assertEqual(len(parsed_manifest["files"]), len(self.ready_ids))

    def test_generate_matches_cli(self):
        """同一把密钥：studio 生成的固件必须与 keypatch.py 命令行逐字节一致。"""
        self._require_ready()
        status, parsed, _, _ = jrequest(self.port, "/api/generate", "POST",
                                        {"key": "0x6B21", "devices": self.ready_ids,
                                         "verify": False}, timeout=120)
        self.assertEqual(status, 200, parsed)
        api_files = {f["device"]: f for f in parsed["build"]["files"]}
        tmp = tempfile.mkdtemp(prefix="keypatch-cli-")
        try:
            # 子进程 stdout/stderr 是管道：Windows 默认按 GBK 编解码，而 keypatch.py 输出含
            # 非 GBK 字符（如 «µs»/⚡）会 UnicodeEncodeError，父进程按 GBK 解码也会崩。
            # 这里强制子进程用 UTF-8 输出、父进程按 UTF-8 解码（errors=replace 兜底）。
            env = dict(os.environ)
            env["PYTHONIOENCODING"] = "utf-8"
            proc = subprocess.run(
                [sys.executable, os.path.join(KEYPATCH, "keypatch.py"),
                 "patch-all", "--key", "0x6B21", "--out", tmp],
                cwd=REPO, capture_output=True, text=True,
                encoding="utf-8", errors="replace", env=env, timeout=180)
            self.assertEqual(proc.returncode, 0, (proc.stdout or "") + (proc.stderr or ""))
            for device_id in self.ready_ids:
                fname = api_files[device_id]["filename"]
                cli_path = os.path.join(tmp, fname)
                self.assertTrue(os.path.isfile(cli_path), "CLI 未生成 %s" % fname)
                with open(cli_path, "rb") as fh:
                    cli_bytes = fh.read()
                self.assertEqual(studio_server._sha256(cli_bytes),
                                 api_files[device_id]["sha256"],
                                 "%s 与 CLI 输出不一致" % device_id)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_generate_with_verify_x3c(self):
        if "x3c" not in self.ready_ids:
            self.skipTest("X3-C 原版固件未就位")
        status, parsed, _, _ = jrequest(self.port, "/api/generate", "POST",
                                        {"key": "0x5A3C", "devices": ["x3c"],
                                         "verify": True}, timeout=180)
        self.assertEqual(status, 200, parsed)
        entry = parsed["build"]["files"][0]
        self.assertTrue(entry["verify_results"], "应有验证结果")
        for item in entry["verify_results"]:
            self.assertTrue(item["ok"], item["msg"])

    def test_generate_with_verify_x3pros(self):
        if "x3pros" not in self.ready_ids:
            self.skipTest("X3 Pro S 原版固件未就位")
        status, parsed, _, _ = jrequest(self.port, "/api/generate", "POST",
                                        {"key": "0x5A3C", "devices": ["x3pros"],
                                         "verify": True}, timeout=180)
        self.assertEqual(status, 200, parsed)
        entry = parsed["build"]["files"][0]
        self.assertTrue(entry["verify_results"], "应有验证结果")
        for item in entry["verify_results"]:
            self.assertTrue(item["ok"], item["msg"])

    def test_generate_with_container(self):
        self._require_ready()
        status, parsed, _, _ = jrequest(self.port, "/api/generate", "POST",
                                        {"key": "0x1234", "devices": self.ready_ids[:1],
                                         "verify": False, "container": True},
                                        timeout=120)
        if status == 400 and "容器" in (parsed or {}).get("error", ""):
            self.skipTest("容器模块未就绪")
        self.assertEqual(status, 200, parsed)
        entry = parsed["build"]["files"][0]
        if self.devices[entry["device"]]["container_builtin"]:
            # With only an iT30Pro S sample the primary file is already a G3
            # container. A second wrapper would put its footer in the payload.
            from flasher.firmware_probe import inspect_firmware

            self.assertEqual(entry["extra_files"], [])
            status, raw, _ = request(self.port, entry["download"])
            self.assertEqual(status, 200)
            fw = inspect_firmware(raw, filename=entry["filename"])
            self.assertTrue(fw.valid and fw.g3_is_v2_container)
            self.assertFalse(fw.payload.endswith(bytes.fromhex("aa55669977882233")))
            return
        self.assertTrue(entry["extra_files"], "应生成容器备用件")
        status, raw, _ = request(self.port, "/api/builds/%s/%s"
                                 % (parsed["build"]["id"], entry["extra_files"][0]))
        self.assertEqual(status, 200)
        self.assertTrue(raw.endswith(bytes.fromhex("aa55669977882233")))

    def test_dry_run_never_substitutes_a_virtual_device_for_an_ambiguous_or_missing_target(self):
        from flasher.usb_transport import DeviceInfo
        from flasher.firmware_probe import inspect_firmware

        fw = inspect_firmware(bytes(256), filename="example.bin")
        token = self.httpd.store_flasher_firmware(fw, "test")
        devs = [DeviceInfo(name, "G3", 0x0483, 0x572B, "mock", "mock://" + name, name)
                for name in ("left", "right")]
        with mock.patch.object(self.httpd, "get_remembered_flasher_devices", return_value=devs):
            for params, expected in (({}, 409), ({"usb_device_id": "gone"}, 400)):
                status, parsed, _, _ = jrequest(self.port, "/api/flasher/start", "POST",
                                                {"token": token, "dry_run": True, **params})
                self.assertEqual(status, expected, parsed)
            for field in ("force", "user_confirmed_model"):
                status, parsed, _, _ = jrequest(self.port, "/api/flasher/start", "POST",
                                                {"token": token, "dry_run": True, field: "false"})
                self.assertEqual(status, 400, parsed)
                self.assertIn(field, parsed["error"])

    def test_malformed_options_return_400_before_fetch_or_flash(self):
        for route, params in (
            ("/api/generate", {"devices": ["ad200"], "options": {"ad200": []}}),
            ("/api/flasher/direct-flash", {"device_id": "ad200", "options": 3}),
            ("/api/flasher/direct-flash", {"device_id": "ad200", "unified_config": "bad"}),
            ("/api/flasher/direct-flash", {"device_id": "ad200", "unified_config": {"max_power": "bad"}}),
            ("/api/flasher/direct-flash", {"device_id": "ad200", "unified_config": {"anti_replay": "false"}}),
        ):
            with self.subTest(route=route, params=params):
                status, parsed, _, _ = jrequest(self.port, route, "POST", {
                    "key": "6B21", "auto_fetch": False, "dry_run": True, **params})
                self.assertEqual(status, 400, parsed)
                self.assertRegex(parsed["error"], "options|unified_config")

    def test_generate_rejects_bad_input(self):
        self._require_ready()
        status, parsed, _, _ = jrequest(self.port, "/api/generate", "POST",
                                        {"key": "FFFF", "devices": ["x3c"]})
        self.assertEqual(status, 400)
        status, parsed, _, _ = jrequest(self.port, "/api/generate", "POST",
                                        {"key": "D798", "devices": []})
        self.assertEqual(status, 400)
        status, parsed, _, _ = jrequest(self.port, "/api/generate", "POST",
                                        {"key": "D798", "devices": ["no-such-device"]})
        self.assertEqual(status, 400)
        self.assertIn("未知设备", parsed["error"])

    # ---------------------------------------------------------------- upload
    def test_upload_roundtrip(self):
        self._require_ready()
        for device_id in self.ready_ids:
            info = self.devices[device_id]
            src = os.path.join(REPO, info["firmware"]["path"].replace("/", os.sep))
            with open(src, "rb") as fh:
                original = fh.read()
            status, parsed, _, _ = jrequest(
                self.port, "/api/firmware/upload?device=" + device_id, "POST",
                data=original,
                headers={"Content-Type": "application/octet-stream",
                         "X-Filename": os.path.basename(src)},
                timeout=60)
            self.assertEqual(status, 200, parsed)
            self.assertTrue(parsed["matches"])
            self.assertEqual(parsed["sha256"], info["firmware"]["sha256"])
            # 错误内容必须被拒绝
            status, parsed_bad, _, _ = jrequest(
                self.port, "/api/firmware/upload?device=" + device_id, "POST",
                data=b"not-a-real-firmware", headers={"Content-Type": "application/octet-stream"})
            self.assertEqual(status, 400)
            self.assertIn("sha256", parsed_bad["error"])
            self.assertIn("expected", parsed_bad)

    def test_upload_readonly_firmware_posix(self):
        """POSIX：目标固件为只读（0o444）时上传成功且仍可读、可立即构建；替换失败也不得损坏读位。

        回归点：旧实现直接 ``os.chmod(dst, stat.S_IWRITE)``（POSIX 上 = 0o200），把原版
        固件改成「只写不可读」。若随后的 ``os.replace`` 失败（磁盘/权限/占用等），
        固件读位已永久丢失，该设备再也无法构建。
        """
        if os.name == "nt":
            self.skipTest("POSIX 权限位语义测试（Windows 只读属性行为不同）")
        self._require_ready()
        device_id = self.ready_ids[0]
        info = self.devices[device_id]
        dst = os.path.join(REPO, info["firmware"]["path"].replace("/", os.sep))
        with open(dst, "rb") as fh:
            original = fh.read()
        orig_mode = stat.S_IMODE(os.stat(dst).st_mode)
        headers = {"Content-Type": "application/octet-stream",
                   "X-Filename": os.path.basename(dst)}
        try:
            # 1) 正常路径：只读固件上传成功，上传后仍可读、带写位，设备立即可用
            os.chmod(dst, 0o444)
            status, parsed, _, _ = jrequest(
                self.port, "/api/firmware/upload?device=" + device_id, "POST",
                data=original, headers=headers, timeout=60)
            self.assertEqual(status, 200, parsed)
            self.assertEqual(parsed["sha256"], info["firmware"]["sha256"])
            mode = stat.S_IMODE(os.stat(dst).st_mode)
            self.assertEqual(mode & 0o400, 0o400, "上传后固件丢失属主读位: %o" % mode)
            self.assertEqual(mode & 0o200, 0o200, "上传后固件缺属主写位: %o" % mode)
            with open(dst, "rb") as fh:
                self.assertEqual(fh.read(), original)
            status, parsed_dev, _, _ = jrequest(self.port, "/api/devices")
            self.assertEqual(status, 200, parsed_dev)
            row = next(d for d in parsed_dev["devices"] if d["id"] == device_id)
            self.assertTrue(row["firmware"]["matches"],
                            "上传只读固件后设备应仍可读且匹配原版 sha256")
            # 2) 替换失败路径：返回 500，但只读固件的读位不得被破坏（旧实现会变 0o200）
            os.chmod(dst, 0o444)
            with mock.patch.object(studio_server.os, "replace",
                                   side_effect=OSError("simulated replace failure")):
                status, parsed_fail, _, _ = jrequest(
                    self.port, "/api/firmware/upload?device=" + device_id, "POST",
                    data=original, headers=headers, timeout=60)
            self.assertEqual(status, 500, parsed_fail)
            mode = stat.S_IMODE(os.stat(dst).st_mode)
            self.assertEqual(mode & 0o400, 0o400,
                             "替换失败后只读固件丢失读位（被改成只写不可读）: %o" % mode)
            with open(dst, "rb") as fh:
                self.assertEqual(fh.read(), original)
        finally:
            os.chmod(dst, orig_mode)

    # --------------------------------------------------------------- static
    def test_static_index(self):
        status, raw, _ = request(self.port, "/")
        self.assertEqual(status, 200)
        text = raw.decode("utf-8", "replace")
        self.assertRegex(text, r"<title>[^<]*密钥工坊 · Aurora Godox Studio</title>")
        self.assertIn("app.js", text)
        status, raw, _ = request(self.port, "/favicon.svg")
        self.assertIn(status, (200, 204))

    def test_path_traversal_blocked(self):
        status, _, _ = request(self.port, "/static/..%2fserver.py")
        self.assertEqual(status, 404)
        status, _, _ = request(self.port, "/api/builds/..%2f..%2fetc/all.zip")
        self.assertEqual(status, 404)

    def test_android_trigger_and_x3_usb_endpoints(self):
        status, info, _, _ = jrequest(self.port, "/api/android-trigger/info")
        self.assertEqual(status, 200)
        self.assertTrue(info["ok"])
        self.assertRegex(str(info["version"]), r"^\d+\.\d+\.\d+$")
        self.assertGreaterEqual(tuple(int(x) for x in str(info["version"]).split(".")), (4, 0, 0))
        status, apk_raw, hdrs = request(self.port, "/api/android-trigger/apk")
        if info["available"]:
            self.assertGreater(info["size"], 100_000)
            self.assertEqual(status, 200)
            self.assertEqual(len(apk_raw), info["size"])
            self.assertEqual(studio_server._sha256(apk_raw), info["sha256"])
            self.assertIn("attachment", hdrs.get("Content-Disposition", ""))
        else:
            # 仓库不提交预编译 APK 二进制，未本地构建时接口应明确返回 404
            self.assertEqual(status, 404)

        status, x3u, _, _ = jrequest(self.port, "/api/x3-usb/list")
        self.assertEqual(status, 200)
        self.assertTrue(x3u["ok"])
        self.assertEqual(x3u["proto_version"], 1)
        self.assertEqual(len(x3u["items"]), 6)

        x3c_item = next((it for it in x3u["items"] if it.get("model") == "x3c"), None)
        self.assertIsNotNone(x3c_item)
        self.assertEqual(x3c_item["download"], "/api/x3-usb/download/x3c")
        # 没有预生成文件时，把首次下载产生的文件留在临时目录。
        with tempfile.TemporaryDirectory() as tmp:
            root = studio_server.KEYPATCH_DIR if x3c_item["available"] else tmp
            with patch.object(studio_server, "KEYPATCH_DIR", root):
                status, bin_raw, _ = request(self.port, x3c_item["download"])
        # available 只表示已有成品。原版固件就绪时，首次下载会即时生成。
        if x3c_item["available"] or "x3c" in self.ready_ids:
            self.assertEqual(status, 200)
            self.assertEqual(len(bin_raw), 1021468)
            if x3c_item["available"]:
                self.assertEqual(studio_server._sha256(bin_raw), x3c_item["sha256"])
        elif self.devices["x3c"]["firmware"]["present"]:
            self.assertEqual(status, 400)
        else:
            self.assertEqual(status, 404)

    def test_x3_usb_download_on_demand(self):
        import x3_usb_trigger

        def x3c_item():
            status, data, _, _ = jrequest(self.port, "/api/x3-usb/list")
            self.assertEqual(status, 200)
            return next(it for it in data["items"] if it["model"] == "x3c")

        # 隔离原版文件和生成目录，让无固件的 CI 也能覆盖首次下载与缓存命中。
        spec = x3_usb_trigger.SPECS["x3c"]
        stock = bytearray(b"\xff" * 1021468)
        hook = spec.hook_out - x3_usb_trigger.APP_BASE
        main = spec.main_bl - x3_usb_trigger.APP_BASE
        stock[hook:hook+6] = x3_usb_trigger.ORIG_HOOK_OUT_BYTES
        stock[main:main+4] = x3_usb_trigger.encode_bl(spec.main_bl, spec.orig_main_fn)
        stock = bytes(stock)
        usb, _ = x3_usb_trigger.apply_patch(stock, "x3c")
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(studio_server, "REPO", tmp),
            patch.object(studio_server, "KEYPATCH_DIR", tmp),
            patch.dict(studio_server._load_device("x3c").DEVICE, sha256=studio_server._sha256(stock)),
            patch.object(x3_usb_trigger, "apply_patch", wraps=x3_usb_trigger.apply_patch) as generate,
        ):
            item = x3c_item()
            self.assertFalse(item["available"])
            url = item["download"]
            self.assertEqual(request(self.port, url)[0], 404)

            src = studio_server._resolve(x3_usb_trigger.SPECS["x3c"].fw_relpath)
            studio_server.common.write_file(src, b"stocX")
            status, error, _, _ = jrequest(self.port, url)
            self.assertEqual(status, 400)
            self.assertIn("SHA-256", error["error"])
            generate.assert_not_called()
            studio_server.common.write_file(src, stock)
            self.assertFalse(x3c_item()["available"])
            with ThreadPoolExecutor(max_workers=2) as pool:
                downloads = [pool.submit(request, self.port, url) for _ in range(2)]
                for download in downloads:
                    self.assertEqual(download.result()[:2], (200, usb))

            cached = x3c_item()
            self.assertTrue(cached["available"])
            self.assertEqual(cached["size"], len(usb))
            self.assertEqual(cached["sha256"], studio_server._sha256(usb))
            os.remove(src)
            self.assertEqual(request(self.port, url)[:2], (200, usb))
            generate.assert_called_once_with(stock, "x3c")

            dst = os.path.join(tmp, "out", "usb_trigger", cached["filename"])
            for pos in (hook, 0):
                broken = bytearray(usb)
                broken[pos] ^= 1
                studio_server.common.write_file(dst, broken)
                self.assertFalse(x3c_item()["available"])
                self.assertEqual(request(self.port, url)[0], 404)
            studio_server.common.write_file(dst, usb[:100])
            studio_server.common.write_file(src, stock)
            self.assertEqual(request(self.port, url)[:2], (200, usb))
            self.assertEqual(studio_server.common.read_file(dst), usb)
            self.assertEqual(generate.call_count, 2)

    def test_x3_usb_interrupted_write_does_not_publish_partial_image(self):
        import x3_usb_trigger

        write = studio_server.common.write_file

        def interrupted(path, data):
            write(path, data[:1])
            raise OSError("interrupted")

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(studio_server._load_device("x3c").DEVICE, sha256=studio_server._sha256(b"stock")),
            patch.object(x3_usb_trigger, "apply_patch", return_value=(b"usb", {})),
        ):
            src = os.path.join(tmp, "stock.bin")
            dst = os.path.join(tmp, "out", "usb.bin")
            write(src, b"stock")
            with patch.object(studio_server.common, "write_file", side_effect=interrupted):
                with self.assertRaisesRegex(OSError, "interrupted"):
                    studio_server._x3_usb_image("x3c", src, dst)
            self.assertFalse(os.path.exists(dst))
            self.assertEqual(studio_server._x3_usb_image("x3c", src, dst), b"usb")
            self.assertEqual(studio_server.common.read_file(dst), b"usb")

    def test_ble_bridge_amaran_pano60c_control_and_import_db(self):
        status, info, _, _ = jrequest(self.port, "/api/ble/status")
        self.assertEqual(status, 200, info)
        self.assertTrue(info["ok"])
        brands = info.get("brands") or {}
        self.assertIn("amaran_mesh", brands)
        self.assertEqual(brands["amaran_mesh"]["cct_min"], 2300)
        self.assertEqual(brands["amaran_mesh"]["cct_max"], 10000)

        # 添加并控制 amaran Pano 60c（CCT 2300-10000K + G/M + HSI + 快门脉冲）
        status, added, _, _ = jrequest(
            self.port,
            "/api/ble/lights",
            "POST",
            {
                "brand": "amaran_mesh",
                "name": "amaran Pano 60c",
                "group": "A",
                "mode": "cct",
                "dim": 65,
                "cct": 4300,
                "gm": 2,
                "mesh_dst": "0xC000",
                "simulated": True,
            },
        )
        self.assertEqual(status, 200, added)
        self.assertTrue(added["ok"])
        light_id = added["light"]["id"]
        self.assertEqual(added["light"]["brand"], "amaran_mesh")
        self.assertTrue(added.get("encoded_frames"))
        self.assertEqual(added["encoded_frames"][0]["brand"], "amaran_mesh")
        self.assertEqual(len(bytes.fromhex(added["encoded_frames"][0]["frames_hex"][0])), 30)

        try:
            # 切到 HSI 全彩并验证 30B SIG Mesh Proxy PDU
            status, ctrl, _, _ = jrequest(
                self.port,
                f"/api/ble/lights/{light_id}/config",
                "POST",
                {"mode": "HSI", "dim": 80, "hue": 240, "sat": 100, "on": True},
            )
            self.assertEqual(status, 200, ctrl)
            self.assertTrue(ctrl["ok"])
            self.assertEqual(ctrl["light"]["mode"], "HSI")
            self.assertTrue(ctrl.get("encoded_frames"))
            self.assertEqual(len(bytes.fromhex(ctrl["encoded_frames"][0]["frames_hex"][0])), 30)

            # 切入闪光模式并验证快门脉冲同步触发
            status, fm, _, _ = jrequest(
                self.port,
                f"/api/ble/lights/{light_id}/config",
                "POST",
                {"flash_mode": True, "saved_dim": 100},
            )
            self.assertEqual(status, 200, fm)
            self.assertTrue(fm["light"]["flash_mode"])
            status, pulse, _, _ = jrequest(
                self.port,
                "/api/ble/flash_pulse",
                "POST",
                {"group": "A", "fire_cmd": "shutter_fire"},
            )
            self.assertEqual(status, 200, pulse)
            self.assertTrue(pulse["ok"])
            self.assertTrue(any(p.get("light_id") == light_id for p in pulse.get("pulses", [])))

            # 读取 amaran.db 端点必须永远返回 200（无 Amaran Desktop 时 available=False）
            status, imp, _, _ = jrequest(self.port, "/api/ble/amaran/import-db")
            self.assertEqual(status, 200, imp)
            self.assertTrue(imp["ok"])
            self.assertIn("available", imp)
        finally:
            jrequest(self.port, f"/api/ble/lights/{light_id}", "DELETE")

    def test_ble_bridge_inkee_gc_control_pair_and_flash_pulse(self):
        status, info, _, _ = jrequest(self.port, "/api/ble/status")
        self.assertEqual(status, 200, info)
        brands = info.get("brands") or {}
        self.assertIn("inkee_gc", brands)
        self.assertEqual(brands["inkee_gc"]["cct_min"], 2700)
        self.assertEqual(brands["inkee_gc"]["cct_max"], 6500)
        self.assertEqual(brands["inkee_gc"]["manufacturer_id"], 0x004E)

        status, added, _, _ = jrequest(
            self.port,
            "/api/ble/lights",
            "POST",
            {
                "brand": "inkee_gc",
                "name": "INKEE Gold Crow GC60",
                "group": "B",
                "mode": "CCT",
                "dim": 75,
                "cct": 5600,
                "inkee_uuid": "123456",
                "inkee_group_id": 2,
            },
        )
        self.assertEqual(status, 200, added)
        self.assertTrue(added["ok"])
        light_id = added["light"]["id"]
        self.assertEqual(added["light"]["brand"], "inkee_gc")
        self.assertEqual(added["light"]["inkee_uuid"], "123456")
        self.assertEqual(added["light"]["inkee_group_id"], 2)
        self.assertEqual(len(bytes.fromhex(added["encoded_frames"][0]["frames_hex"][0])), 20)

        try:
            # 配对广播 (0x10)
            status, pair_r, _, _ = jrequest(
                self.port,
                f"/api/ble/lights/{light_id}/config",
                "POST",
                {"action": "pair"},
            )
            self.assertEqual(status, 200, pair_r)
            pair_pdu = bytes.fromhex(pair_r["encoded_frames"][0]["frames_hex"][0])
            self.assertEqual(pair_pdu[:4], b"\x13\xFF\x4E\x00")
            self.assertEqual(pair_pdu[14], 0x10)

            # HSI 全彩控制 (0x4A, hue=300 > 255)
            status, hsi_r, _, _ = jrequest(
                self.port,
                f"/api/ble/lights/{light_id}/config",
                "POST",
                {"mode": "HSI", "dim": 85, "hue": 300, "sat": 90, "on": True},
            )
            self.assertEqual(status, 200, hsi_r)
            hsi_pdu = bytes.fromhex(hsi_r["encoded_frames"][0]["frames_hex"][-1])
            self.assertEqual(hsi_pdu[14], 0x4A)
            self.assertEqual(hsi_pdu[15:20], bytes([0x01, 0x01, 0x2C, 90, 85]))

            # 闪光同步脉冲触发
            status, fm, _, _ = jrequest(
                self.port,
                f"/api/ble/lights/{light_id}/config",
                "POST",
                {"flash_mode": True, "saved_dim": 100},
            )
            self.assertEqual(status, 200, fm)
            status, pulse, _, _ = jrequest(
                self.port,
                "/api/ble/flash_pulse",
                "POST",
                {"group": "B", "fire_cmd": "shutter_fire"},
            )
            self.assertEqual(status, 200, pulse)
            self.assertTrue(pulse["ok"])
            self.assertTrue(any(p.get("light_id") == light_id for p in pulse.get("pulses", [])))
        finally:
            jrequest(self.port, f"/api/ble/lights/{light_id}", "DELETE")

    def test_key_presets_crud(self):
        # 初始为空列表
        status, data, _, _ = jrequest(self.port, "/api/key/presets")
        self.assertEqual(status, 200, data)
        self.assertTrue(data["ok"])
        self.assertEqual(data["presets"], [])

        # 非法/保留同步字必须被拒绝
        status, bad, _, _ = jrequest(self.port, "/api/key/presets", "POST",
                                     {"name": "非法", "key": "FFFF"})
        self.assertEqual(status, 400)
        self.assertFalse(bad["ok"])

        # 保存我的主力（含 128-bit AR 独立密钥）与朋友预设（兼容 16-bit）
        ar_hex = "0123456789ABCDEF0123456789ABCDEF"
        status, r1, _, _ = jrequest(self.port, "/api/key/presets", "POST",
                                    {"name": "我的主力", "key": "d798", "ar_secret": ar_hex})
        self.assertEqual(status, 200, r1)
        self.assertEqual(r1["preset"]["key"], "D798")
        self.assertEqual(r1["preset"]["ar_secret"], ar_hex)
        self.assertEqual(r1["preset"]["ar_security"]["level"], "hex128")
        pid1 = r1["preset"]["id"]

        status, r2, _, _ = jrequest(self.port, "/api/key/presets", "POST",
                                    {"name": "朋友小王", "key": "0x5A3C", "ar_secret": ""})
        self.assertEqual(status, 200, r2)
        self.assertEqual(len(r2["presets"]), 2)
        self.assertEqual(r2["presets"][0]["name"], "朋友小王")
        pid2 = r2["preset"]["id"]

        # 同名覆盖更新
        status, r3, _, _ = jrequest(self.port, "/api/key/presets", "POST",
                                    {"name": "我的主力", "key": "BEEF", "ar_secret": ""})
        self.assertEqual(status, 200, r3)
        self.assertEqual(len(r3["presets"]), 2)
        self.assertEqual(r3["preset"]["id"], pid1)
        self.assertEqual(r3["preset"]["key"], "BEEF")
        self.assertEqual(r3["preset"]["ar_secret"], "")

        # 重新 GET 确认已持久化至磁盘
        status, listed, _, _ = jrequest(self.port, "/api/key/presets")
        self.assertEqual(status, 200)
        self.assertEqual([p["name"] for p in listed["presets"]], ["我的主力", "朋友小王"])

        # 删除后应从磁盘同步移除
        status, d1, _, _ = jrequest(self.port, f"/api/key/presets/{pid1}", "DELETE")
        self.assertEqual(status, 200, d1)
        self.assertTrue(d1["deleted"])
        self.assertEqual([p["id"] for p in d1["presets"]], [pid2])

        status, d2, _, _ = jrequest(self.port, f"/api/key/presets/{pid2}", "DELETE")
        self.assertEqual(status, 200, d2)
        self.assertEqual(d2["presets"], [])

    def test_unknown_api(self):
        status, parsed, _, _ = jrequest(self.port, "/api/nope")
        self.assertEqual(status, 404)
        self.assertFalse(parsed["ok"])

    def test_direct_flash_out_size_expanding_device(self):
        """直刷分支的长度断言必须对齐 out_size，不能写死原版长度。

        AD100ProII 的 apply 会把镜像扩容（357004 -> 368640 = out_size），
        此前 server.py 直刷分支用 `len(patched) != len(src)` 断言，导致该机型
        走 /api/flasher/direct-flash 恒报 400「补丁异常改变了镜像长度」。
        这里用 dry_run 走完整链路（不触碰真实硬件），锁住该行为。
        """
        info = self.devices.get("ad100proii")
        if not info or not info["firmware"]["matches"]:
            self.skipTest("AD100ProII 原版固件未就位")
        # 先确认前提：该机型确实是扩容机型，否则本用例测不到东西
        self.assertNotEqual(info.get("out_size"), info["firmware"]["size"],
                            "AD100ProII 应为扩容机型，用例前提不成立")
        status, parsed, _, _ = jrequest(
            self.port, "/api/flasher/direct-flash", "POST",
            {"device_id": "ad100proii", "mode": "patch", "key": "0xD798",
             "dry_run": True, "user_confirmed_model": True,
             "auto_fetch": False, "verify": False},
            timeout=240)
        self.assertEqual(status, 200, parsed)
        fw = parsed.get("firmware") or {}
        self.assertEqual(fw.get("file_size"), info["out_size"],
                         "直刷产物长度应等于 out_size，实际 %r" % (fw.get("file_size"),))
        # 直刷与导出路径必须产出同一份固件（两条路径的断言口径也要一致）。
        status, exported, _, _ = jrequest(
            self.port, "/api/generate", "POST",
            {"key": "0xD798", "devices": ["ad100proii"], "verify": False},
            timeout=240)
        self.assertEqual(status, 200, exported)
        images = exported["build"]["files"]
        self.assertEqual([row["device"] for row in images], ["ad100proii"])
        self.assertEqual(images[0]["size"], info["out_size"])
        self.assertEqual(fw["sha256"], images[0]["sha256"])

    def test_direct_flash_preset_option(self):
        """直刷必须能把 options.preset=false 带到产物名（证明设备增强选项没被丢弃）。"""
        if "x3s" not in self.ready_ids:
            self.skipTest("X3-S 原版固件未就位")
        status, parsed, _, _ = jrequest(
            self.port, "/api/flasher/direct-flash", "POST",
            {"device_id": "x3s", "mode": "patch", "key": "0xD798",
             "dry_run": True, "user_confirmed_model": True,
             "auto_fetch": False, "verify": False,
             "options": {"preset": False}},
            timeout=240)
        self.assertEqual(status, 200, parsed)
        fname = (parsed.get("firmware") or {}).get("filename") or ""
        self.assertIn("nopreset", fname, "关闭预设后产物名应带 nopreset：%r" % (fname,))

    def test_min_power_option_contract(self):
        """min_power 选项声明必须与各自的落地解析层一致（无需原版固件即可跑）。

        背景：``ext_8192.X3_MIN_POWER_OPTION`` 是被三个 family 复用的共享 dict。
        2026-12-10 把它的 choices 从 ``256/512/1024/...`` 改成 ``stock/1024/...`` 后，
        ``trigger_cm0_m4._MIN_POWER_MAP`` 仍只认原六档，于是 16 款 X2T/XProII 在选项
        面板选「原版」时会带着 ``stock`` 直达设备层并抛 ValueError（Studio 侧表现为
        整单 400，CLI 侧直接报错）。这 16 款在本机都没有原版固件，e2e 全部 skip，
        字节级回归抓不到，只能在选项层用本用例守住。

        断言四件事：

        1. 两类机型的 choices 互不串味：trigger 必须原六档且不含 ``stock``；
           X3 必须含 ``stock`` 且不含 ``256``/``512``。
        2. 声明里的每个取值都能被各自的解析层吃下：trigger 六档逐个走
           ``_parse_power_options`` 且功率码符合 ``_MIN_POWER_MAP``；X3 的 ``stock``
           走 family 归一化（X3 Pro 归一到 512 档），解析结果必须是已知合法档位。
        3. 覆盖度守卫：16 款 trigger + 11 款 X3，防止将来漏改或多改。
        4. ``map_unified_options`` 对 trigger 的显式回退：``stock`` 必须落 ``256``
           （因为 trigger 的 choices 里没有 ``stock``），X3 侧则保持 ``stock``。
        """
        import importlib

        import ext_8192
        from families import trigger_cm0_m4 as trig_fam
        from families import x3_family, x3pro_family

        if REPO not in sys.path:
            sys.path.append(REPO)
        from flasher.auto_match import map_unified_options  # noqa: E402

        # trigger_cm0_m4._MIN_POWER_MAP 的原六档与其钳位功率码
        TRIG_CHOICES = ["256", "512", "1024", "2048", "4096", "8192"]
        TRIG_PWR_CODE = {"256": 0x50, "512": 0x5A, "1024": 0x64,
                         "2048": 0x6E, "4096": 0x78, "8192": 0x82}

        def min_power_opt(row):
            for opt in (row.get("options") or []):
                if isinstance(opt, dict) and opt.get("id") == "min_power":
                    return opt
            return None

        def choice_values(opt):
            return [str(c.get("value") if isinstance(c, dict) else c)
                    for c in (opt.get("choices") or [])]

        # 机型列表一律从真实注册表取（仅限引闪器 trigger 家族），不手抄 id
        x3_ids, trig_ids = [], []
        for dev_id, row in self.devices.items():
            if row.get("kind") != "trigger":
                continue
            opt = min_power_opt(row)
            if not opt:
                continue
            ids = x3_ids if "stock" in choice_values(opt) else trig_ids
            ids.append(dev_id)

        # 3) 覆盖度守卫
        self.assertEqual(len(trig_ids), 16,
                         "trigger 侧声明 min_power 的机型应为 16 款，实际 %r" % (sorted(trig_ids),))
        self.assertEqual(len(x3_ids), 11,
                         "X3 侧声明 min_power 的机型应为 11 款，实际 %r" % (sorted(x3_ids),))

        # 1) + 2) trigger：原六档、无 stock，六档全部可解析
        for dev_id in sorted(trig_ids):
            opt = min_power_opt(self.devices[dev_id])
            values = choice_values(opt)
            self.assertEqual(sorted(values), sorted(TRIG_CHOICES),
                             "%s 的 min_power choices 应保持原六档，实际 %r" % (dev_id, values))
            self.assertNotIn("stock", values,
                             "%s 的 min_power 不得出现 stock（该机型解析层只认六档）" % dev_id)
            label_256 = [c.get("label") for c in opt["choices"]
                         if isinstance(c, dict) and c.get("value") == "256"]
            self.assertEqual(len(label_256), 1)
            self.assertRegex(label_256[0], r"^1/256（[^（）]+范围）$")
            # The choice and the parent heading must identify the same stock range.
            qualifier = label_256[0].removeprefix("1/256（").removesuffix("范围）")
            self.assertIn(f"1/256 {qualifier}", opt["label"], dev_id)
            tags = opt.get("filename_tag") or {}
            self.assertEqual(tags.get("256"), "min256",
                             "%s 的 256 档产物名后缀应为 min256，实际 %r" % (dev_id, tags.get("256")))
            self.assertEqual(tags.get("512"), "min512",
                             "%s 的 512 档产物名后缀应为 min512，实际 %r" % (dev_id, tags.get("512")))

            mod = importlib.import_module("devices.%s" % dev_id)
            for value in TRIG_CHOICES:
                mp_key, max_code, _s3, _od_lv, _od_en = trig_fam._parse_power_options(
                    mod.SPEC, {"min_power": value})
                self.assertEqual(mp_key, value,
                                 "%s 的 min_power=%r 解析后档位应保持 %r，实际 %r"
                                 % (dev_id, value, value, mp_key))
                self.assertEqual(max_code, TRIG_PWR_CODE[value],
                                 "%s 的 min_power=%r 应解析出功率码 0x%02X，实际 0x%02X"
                                 % (dev_id, value, TRIG_PWR_CODE[value], max_code))

        # 1) + 2) X3：只有 stock，且 stock 能被各自 family 归一化到合法档位
        for dev_id in sorted(x3_ids):
            opt = min_power_opt(self.devices[dev_id])
            values = choice_values(opt)
            self.assertIn("stock", values,
                          "%s 的 min_power 必须提供 stock（原版 1/512），实际 %r" % (dev_id, values))
            self.assertNotIn("256", values,
                             "%s 的 min_power 不应再有 256 档，实际 %r" % (dev_id, values))
            self.assertNotIn("512", values,
                             "%s 的 min_power 不应再有独立 512 档（由 stock 表示），实际 %r"
                             % (dev_id, values))

            mod = importlib.import_module("devices.%s" % dev_id)
            spec = getattr(mod, "SPEC", None)
            if isinstance(spec, x3pro_family.X3ProSpec):
                # X3 Pro 无 boot_clamp 函数，stock 在 _resolve_x3pro_power_opts
                # 里归一化到 512 档；归一后的 (n_stops, max_pwr) 必须与 stock 档一致，
                # 否则两个键同为 3 档会撞坏 _X3PRO_NSTOPS_TO_MINP 反查表。
                mp, n_stops, max_pwr, _od, _en = x3pro_family._resolve_x3pro_power_opts("stock")
                stock_stops, stock_max, _bc = ext_8192.X3_MIN_POWER_STOPS["stock"]
                self.assertEqual(mp, "512",
                                 "%s 的 stock 应归一化到 512 档，实际 %r" % (dev_id, mp))
                self.assertEqual((n_stops, max_pwr), (stock_stops, stock_max),
                                 "%s 归一化后的档位/功率码应与 stock 档一致，实际 %r"
                                 % (dev_id, (n_stops, max_pwr)))
            else:
                norm = x3_family.normalize_x3_options(mod.DEVICE, {"min_power": "stock"})
                self.assertEqual(norm.get("min_power"), "stock",
                                 "%s 的 stock 应被接受并原样保留，实际 %r"
                                 % (dev_id, norm.get("min_power")))
                self.assertIn(norm["min_power"], ext_8192.X3_MIN_POWER_STOPS,
                              "%s 的 stock 必须是 X3_MIN_POWER_STOPS 的合法键" % dev_id)

        # 4) map_unified_options 的回退：trigger 落 256、X3 保持 stock
        for dev_id in ("x2tc", "xpro2c"):
            mapped = map_unified_options(self.devices[dev_id], {"min_power": "stock"})
            self.assertEqual(mapped.get("min_power"), "256",
                             "%s 的 stock 应回退为 256（choices 无 stock），实际 %r"
                             % (dev_id, mapped.get("min_power")))
        for dev_id in ("x3s", "x3pro"):
            mapped = map_unified_options(self.devices[dev_id], {"min_power": "stock"})
            self.assertEqual(mapped.get("min_power"), "stock",
                             "%s 的 stock 应原样下发，实际 %r"
                             % (dev_id, mapped.get("min_power")))
        for dev_id in x3_ids + trig_ids:
            with self.subTest(device=dev_id, minimum=512):
                mapped = map_unified_options(self.devices[dev_id], {"min_power": "512"})
                self.assertEqual(mapped.get("min_power"), "stock" if dev_id in x3_ids else "512")


    def test_direct_flash_out_size_expanding_device(self):
        """直刷分支的长度断言必须对齐 out_size，不能写死原版长度。

        AD100ProII 的 apply 会把镜像扩容（357004 -> 368640 = out_size），
        此前 server.py 直刷分支用 `len(patched) != len(src)` 断言，导致该机型
        走 /api/flasher/direct-flash 恒报 400「补丁异常改变了镜像长度」。
        这里用 dry_run 走完整链路（不触碰真实硬件），锁住该行为。
        """
        info = self.devices.get("ad100proii")
        if not info or not info["firmware"]["matches"]:
            self.skipTest("AD100ProII 原版固件未就位")
        # 先确认前提：该机型确实是扩容机型，否则本用例测不到东西
        self.assertNotEqual(info.get("out_size"), info["firmware"]["size"],
                            "AD100ProII 应为扩容机型，用例前提不成立")
        status, parsed, _, _ = jrequest(
            self.port, "/api/flasher/direct-flash", "POST",
            {"device_id": "ad100proii", "mode": "patch", "key": "0xAE2D",
             "dry_run": True, "user_confirmed_model": True,
             "auto_fetch": False, "verify": False},
            timeout=240)
        self.assertEqual(status, 200, parsed)
        fw = parsed.get("firmware") or {}
        self.assertEqual(fw.get("file_size"), info["out_size"],
                         "直刷产物长度应等于 out_size，实际 %r" % (fw.get("file_size"),))
        # 直刷与导出路径必须产出同一份固件（两条路径的断言口径也要一致）。
        # 这里**不能**写死 sha 魔数：AD100ProII 的补丁内容仍在演进（功率选项；电量行已于 2026-12-14 主线移除，
        # 完整实现保留在 backup/ad100-pct-incomplete 分支），写死会让本用例在每次合法改动后假红。
        # 真正要锁的不变量是「两条路径一致」，
        # 所以走 /api/generate 现算一份当基准来比。
        status, gen, _, _ = jrequest(
            self.port, "/api/generate", "POST",
            {"key": "AE2D", "devices": ["ad100proii"], "verify": False},
            timeout=240)
        self.assertEqual(status, 200, gen)
        files = (gen.get("build") or {}).get("files") or []
        built = next((b for b in files if b.get("device") == "ad100proii"), None)
        self.assertIsNotNone(built, "generate 未产出 AD100ProII 条目：%r" % (files,))
        self.assertEqual(fw.get("sha256"), built.get("sha256"),
                         "直刷与 /api/generate 必须产出同一份固件")
        self.assertEqual(built.get("size"), info["out_size"],
                         "导出路径产物长度也必须等于 out_size")

    def test_direct_flash_preset_option(self):
        """直刷必须能把 options.preset=false 带到产物名（证明设备增强选项没被丢弃）。"""
        if "x3s" not in self.ready_ids:
            self.skipTest("X3-S 原版固件未就位")
        status, parsed, _, _ = jrequest(
            self.port, "/api/flasher/direct-flash", "POST",
            {"device_id": "x3s", "mode": "patch", "key": "0xAE2D",
             "dry_run": True, "user_confirmed_model": True,
             "auto_fetch": False, "verify": False,
             "options": {"preset": False}},
            timeout=240)
        self.assertEqual(status, 200, parsed)
        fname = (parsed.get("firmware") or {}).get("filename") or ""
        self.assertIn("nopreset", fname, "关闭预设后产物名应带 nopreset：%r" % (fname,))


if __name__ == "__main__":
    unittest.main(verbosity=2)
