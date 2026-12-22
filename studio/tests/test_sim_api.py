#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全系 14 设备统一硬件模拟器后端 /api/sim/* 自动化集成测试。

用法：
    tools\\python\\python.exe studio\\tests\\test_sim_api.py -v
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
STUDIO = os.path.dirname(HERE)
REPO = os.path.dirname(STUDIO)
KEYPATCH = os.path.join(REPO, "keypatch")

for p in (STUDIO, KEYPATCH):
    if p not in sys.path:
        sys.path.insert(0, p)

import server as studio_server  # noqa: E402
from sim import protocol  # noqa: E402

ALL_14_DEVICES = [
    "ad100", "ad200", "ad200proii_mask",
    "x3c", "x3pro", "x3pros", "x3s",
    "v1c", "v1s", "v860iiic", "v860iiis",
    "ad300", "x2tc", "x2ts",
]


def http_req(port, path, method="GET", obj=None, timeout=60):
    url = "http://127.0.0.1:%d%s" % (port, path)
    data = None
    headers = {}
    if obj is not None:
        data = json.dumps(obj).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            hdrs = dict(resp.headers)
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        hdrs = dict(exc.headers)
        status = exc.code
    parsed = None
    if "application/json" in (hdrs.get("Content-Type") or ""):
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except ValueError:
            parsed = None
    return status, parsed, raw, hdrs


class SimRadioModeTest(unittest.TestCase):
    def test_speedlite_test_fire_follows_radio_mode_and_tx_id(self):
        from sim.manager import SimError, StudioSimManager

        mgr = StudioSimManager()
        self.addCleanup(mgr.close)
        mgr.add_node({"device_id": "it30pros", "node_id": "master", "options": {"tx_id": "3"}})
        mgr.add_node({"device_id": "ad200a", "node_id": "receiver"})
        for node_id in ("master", "receiver"):
            mgr.update_node_config(node_id, {"anti_replay": True, "key_enabled": True})
        local = mgr.node_action("master", "test_fire")
        self.assertFalse(local["frames"])
        self.assertEqual(local["node"]["flash_count"], 1)
        with self.assertRaises(SimError):
            mgr.node_action("master", "shutter_fire")
        mgr.update_node_config("master", {"wireless_mode": "TX"})
        for tx_id in (3, 1):
            if tx_id == 1:
                mgr.update_node_config("master", {"options": {"tx_id": "1"}})
            fired = mgr.node_action("master", "test_fire")
            self.assertEqual(len(fired["frames"]), 1)
            self.assertEqual(fired["frames"][0]["ar_tx_id"], tx_id)
        receiver = next(n for n in fired["nodes"] if n["node_id"] == "receiver")
        self.assertEqual(receiver["flash_count"], 2)
        self.assertFalse(mgr.node_action("master", "test_flash")["frames"])
        mgr.update_node_config("master", {"wireless_mode": "OPT_TX"})
        self.assertFalse(mgr.node_action("master", "test_fire")["frames"])


class SimLazyInitTest(unittest.TestCase):
    """独立验证：未请求 /api/sim/* 时 sim_manager 保持 None（零启动成本）。"""

    def test_lazy_init_zero_overhead(self):
        bdir = tempfile.mkdtemp(prefix="studio-sim-lazy-")
        httpd = studio_server.make_server("127.0.0.1", 0, bdir)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            self.assertIsNone(httpd.sim_manager)
            st, parsed, _, _ = http_req(port, "/api/health")
            self.assertEqual(st, 200)
            self.assertTrue(parsed["ok"])
            st, parsed, _, _ = http_req(port, "/api/devices")
            self.assertEqual(st, 200)
            self.assertIsNone(httpd.sim_manager, "未调用 /api/sim/* 时不应初始化 sim_manager")

            st, parsed, _, _ = http_req(port, "/api/sim/catalog")
            self.assertEqual(st, 200)
            self.assertTrue(parsed["ok"])
            self.assertIsNotNone(httpd.sim_manager)
        finally:
            httpd.shutdown()
            httpd.server_close()
            self.assertIsNone(httpd.sim_manager, "server_close() 后应回收 sim_manager")
            shutil.rmtree(bdir, ignore_errors=True)


class SimApiFullTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.builds_dir = tempfile.mkdtemp(prefix="studio-sim-test-")
        cls.httpd = studio_server.make_server("127.0.0.1", 0, cls.builds_dir)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        shutil.rmtree(cls.builds_dir, ignore_errors=True)

    # ------------------------------------------------------------ 1. catalog
    def test_01_catalog_14_devices_and_channels(self):
        st, data, _, _ = http_req(self.port, "/api/sim/catalog")
        self.assertEqual(st, 200)
        self.assertTrue(data["ok"])
        self.assertTrue(data["unicorn_available"])
        ids = [d["id"] for d in data["devices"]]
        self.assertGreaterEqual(len(ids), 14)
        self.assertEqual(data["device_count"], len(ids))
        by_id = {d["id"]: d for d in data["devices"]}
        for dev_id in ALL_14_DEVICES:
            self.assertIn(dev_id, by_id)
            self.assertIn("panel_style", by_id[dev_id])
        self.assertEqual(by_id["ad100"]["panel_style"], "oled_128x64")
        self.assertEqual(by_id["ad200"]["panel_style"], "seg_lcd_ad200")
        self.assertEqual(by_id["x3c"]["panel_style"], "amoled_touch")
        self.assertEqual(by_id["ad200proii_mask"]["panel_style"], "color_lcd")
        self.assertEqual(by_id["ad300"]["panel_style"], "dot_matrix_flash")
        self.assertEqual(by_id["x2tc"]["panel_style"], "dot_matrix_trigger")
        # 32 信道精确频率表
        chs = data["channels"]
        self.assertEqual(len(chs), 32)
        self.assertEqual(chs[0]["channel"], 1)
        self.assertAlmostEqual(chs[0]["freq_mhz"], 2413.0, places=3)
        self.assertEqual(chs[31]["channel"], 32)
        self.assertAlmostEqual(chs[31]["freq_mhz"], 2464.5, places=3)
        # 4 套预设
        preset_ids = {p["id"] for p in data["presets"]}
        self.assertEqual(preset_ids, {"key_isolation", "dual_compat", "full_studio", "x2t_vs_x3"})

    # ------------------------------------------------------------ 2. 全部 14 台设备创建 & 真机同步字
    def test_02_all_14_devices_creation_sync_and_delete(self):
        KEY = "0xD798"
        EXPECTED_ID5_KEY = "0x%04X" % (0xD798 ^ 5)  # KEY ^ (ID & 0x7F) = 0xD79D
        EXPECTED_ID5_PUB = "0x2091"  # 50024 // 6 = 8337 = 0x2091
        created_ids = []

        for dev_id in ALL_14_DEVICES:
            st, res, _, _ = http_req(
                self.port,
                "/api/sim/nodes",
                "POST",
                {
                    "device_id": dev_id,
                    "firmware_mode": "patched",
                    "key": KEY,
                    "key_enabled": True,
                    "channel": 1,
                    "rf_id": 5,
                },
            )
            self.assertEqual(st, 200, "创建 %s 失败: %r" % (dev_id, res))
            node = res["node"]
            created_ids.append(node["node_id"])

            if dev_id == "ad200proii_mask":
                # 无原版 bin 时应平滑降级为 protocol_model，且同步字正确
                self.assertIn(node["exec_mode"], ("protocol_model", "unicorn_func"))
            elif dev_id in ("ad100", "ad200", "x3c", "x3s"):
                self.assertEqual(node["exec_mode"], "unicorn_full", dev_id)
                self.assertEqual(node["tier"], 1, dev_id)
            else:
                self.assertEqual(node["exec_mode"], "unicorn_func", dev_id)
                self.assertEqual(node["tier"], 2, dev_id)

            # 补丁 + 密钥开 -> 真实同步字为 KEY ^ (ID & 0x7F) = 0xD79D
            self.assertEqual(node["sync_hex"], EXPECTED_ID5_KEY, "%s 密钥开 SYNC 错误: %r" % (dev_id, node))
            self.assertTrue(node["last_uc_trace"], "%s 缺少 uc_trace" % dev_id)

            # 关闭密钥 -> 真实同步字切回原版 50024 // (5+1) = 0x2091
            st, res_off, _, _ = http_req(
                self.port,
                "/api/sim/nodes/%s/config" % node["node_id"],
                "POST",
                {"key_enabled": False},
            )
            self.assertEqual(st, 200, res_off)
            self.assertEqual(
                res_off["node"]["sync_hex"],
                EXPECTED_ID5_PUB,
                "%s 密钥关 SYNC 错误: %r" % (dev_id, res_off["node"]),
            )

            # 切换原版固件模式 -> 即使 key_enabled 试图开启也保持原版公式 0x2091
            st, res_orig, _, _ = http_req(
                self.port,
                "/api/sim/nodes/%s/config" % node["node_id"],
                "POST",
                {"firmware_mode": "original", "key_enabled": True},
            )
            self.assertEqual(st, 200, res_orig)
            self.assertEqual(res_orig["node"]["firmware_mode"], "original")
            self.assertFalse(res_orig["node"]["key_enabled"])
            self.assertEqual(res_orig["node"]["sync_hex"], EXPECTED_ID5_PUB, dev_id)

        # 验证 sys.modules 完全隔离：绝无裸名 cc2500 / machine / core 碰撞
        for forbidden in ("cc2500", "machine", "core"):
            self.assertNotIn(forbidden, sys.modules, "检测到模块名污染: %s" % forbidden)

        # 验证 DELETE 与 POST .../delete 两种删除接口
        first = created_ids[0]
        st, res, _, _ = http_req(self.port, "/api/sim/nodes/%s" % first, "DELETE")
        self.assertEqual(st, 200, res)
        self.assertEqual(res["deleted"], first)

        for nid in created_ids[1:]:
            st, res, _, _ = http_req(self.port, "/api/sim/nodes/%s/delete" % nid, "POST", {})
            self.assertEqual(st, 200, res)
            self.assertEqual(res["deleted"], nid)

        st, studio, _, _ = http_req(self.port, "/api/sim/studio")
        self.assertEqual(st, 200)
        self.assertEqual(len(studio["nodes"]), 0)

    def test_02_settings_rollback_and_shutter(self):
        path = "/api/sim/nodes"
        node = {"node_id": "shot-selection", "device_id": "it30pros", "wireless_mode": "TX",
                "selected_groups": ["A", "0"], "ttl_protocol": "linear", "tx_id": 2,
                "groups_state": {"A": {"mode": "TTL"}}}
        st, _, _, _ = http_req(self.port, path, "POST", {**node, "single_contact": True})
        self.assertEqual(st, 400)
        st, data, _, _ = http_req(self.port, path, "POST", node)
        self.assertEqual(st, 200, data)
        item = path + "/" + node["node_id"]
        self.addCleanup(http_req, self.port, item, "DELETE")
        self.assertEqual(data["node"]["archived_groups"], ["0"])
        st, _, _, _ = http_req(self.port, item + "/config", "POST", {"channel": 19, "tx_id": 9})
        self.assertEqual(st, 400)
        st, data, _, _ = http_req(self.port, item + "/action", "POST",
                                  {"action": "prepare_exposure", "e5": {"A": 152}})
        self.assertEqual(st, 200, data)
        self.assertFalse(data["frames"])
        self.assertEqual((data["node"]["channel"], data["node"]["tx_id"]), (1, 2))
        sequence = data["action_result"]["sequence"]
        st, data, _, _ = http_req(self.port, item + "/action", "POST",
                                  {"action": "shutter_fire", "sequence": sequence})
        self.assertEqual(st, 200, data)
        self.assertEqual(data["action_result"]["metered"], ["A"])
        self.assertTrue(data["frames"])
        st, data, _, _ = http_req(self.port, item + "/action", "POST",
                                  {"action": "shutter_fire", "sequence": sequence})
        self.assertEqual(st, 200, data)
        self.assertFalse(data["frames"])

    # ------------------------------------------------------------ 3. 密钥隔离与频道隔离
    def test_03_key_isolation_and_channel_blocking(self):
        st, preset, _, _ = http_req(
            self.port, "/api/sim/preset", "POST", {"preset": "key_isolation", "key": "0xD798"}
        )
        self.assertEqual(st, 200, preset)
        self.assertEqual(len(preset["nodes"]), 4)

        # 1) 路人原版 X2T-C (ID=5 -> 0x2091) 发 TEST 引闪
        st, act, _, _ = http_req(
            self.port, "/api/sim/nodes/x2tc-stranger/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200, act)
        self.assertEqual(len(act["frames"]), 1)
        f = act["frames"][0]
        self.assertEqual(f["sync_hex"], "0x2091")
        self.assertEqual(f["payload_hex"], "D5090000")
        by_rx = {d["node_id"]: d for d in f["deliveries"]}
        # 我的 AD100 (0xD798) 被 CC2500 硬件 SYNC 拦截！
        self.assertEqual(by_rx["ad100-mine"]["status"], "blocked_sync")
        self.assertEqual(by_rx["ad100-mine"]["effect"], "none")
        # 路人普通 AD200 (0x2091) 正常接收并闪光！
        self.assertEqual(by_rx["ad200-public"]["status"], "accepted")
        self.assertEqual(by_rx["ad200-public"]["effect"], "flash")

        nodes_by_id = {n["node_id"]: n for n in act["nodes"]}
        self.assertEqual(nodes_by_id["ad100-mine"]["flash_count"], 0)
        self.assertEqual(nodes_by_id["ad200-public"]["flash_count"], 1)

        # 2) 把 AD200 切到 CH12 -> 路人再发 CH1 应被 blocked_channel 拦截
        st, _cfg, _, _ = http_req(
            self.port, "/api/sim/nodes/ad200-public/config", "POST", {"channel": 12}
        )
        self.assertEqual(st, 200)
        st, act2, _, _ = http_req(
            self.port, "/api/sim/nodes/x2tc-stranger/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200)
        by_rx2 = {d["node_id"]: d for d in act2["frames"][0]["deliveries"]}
        self.assertEqual(by_rx2["ad200-public"]["status"], "blocked_channel")
        self.assertEqual(by_rx2["ad100-mine"]["status"], "blocked_sync")

    # ------------------------------------------------------------ 4. 双发兼容 + X3-C 开密钥 D5 00 嘀响帧
    def test_04_dual_compat_and_x3c_key_beep_d500(self):
        st, preset, _, _ = http_req(
            self.port, "/api/sim/preset", "POST", {"preset": "dual_compat", "key": "0x5A3C"}
        )
        self.assertEqual(st, 200, preset)

        # 先把 X3-C 设为普通模式（关密钥）
        st, cfg, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-dual/config", "POST", {"key_enabled": False}
        )
        self.assertEqual(st, 200, cfg)
        self.assertFalse(cfg["node"]["key_enabled"])
        self.assertEqual(cfg["node"]["sync_hex"], "0x2091")

        # 1) 真机 Unicorn 长按拨轮开启密钥 -> 必须真实翻转 KEY_ON=1 并广播 [D5 00] 嘀响短帧！
        st, lp_on, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-dual/action", "POST", {"action": "long_press_wheel"}
        )
        self.assertEqual(st, 200, lp_on)
        self.assertTrue(lp_on["node"]["key_enabled"])
        self.assertTrue(lp_on["action_result"]["beep_frame_sent"])
        self.assertEqual(lp_on["action_result"]["tx_buf_hex"], "D500")
        self.assertEqual(len(lp_on["frames"]), 1)
        beep_frame = lp_on["frames"][0]
        self.assertEqual(beep_frame["sync_hex"], "0x%04X" % (0x5A3C ^ 5))
        self.assertEqual(beep_frame["payload_hex"], "D500")
        self.assertEqual(beep_frame["burst_tag"], "key_beep_hint")
        self.assertEqual(beep_frame["decoded"]["cmd_name"], "key_beep")

        by_rx = {d["node_id"]: d for d in beep_frame["deliveries"]}
        # 密钥灯 AD100 收到嘀响提示！
        self.assertEqual(by_rx["ad100-key"]["status"], "accepted")
        self.assertEqual(by_rx["ad100-key"]["effect"], "beep")
        # 普通灯 AD200 与 LIGHT关的 V1S 被 SYNC 拦截不嘀响！
        self.assertEqual(by_rx["ad200-orig"]["status"], "blocked_sync")
        self.assertEqual(by_rx["v1s-normal"]["status"], "blocked_sync")

        # 2) 再次长按拨轮关闭密钥 (1 -> 0) -> 必须静默不发任何帧！
        st, lp_off, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-dual/action", "POST", {"action": "long_press_wheel"}
        )
        self.assertEqual(st, 200, lp_off)
        self.assertFalse(lp_off["node"]["key_enabled"])
        self.assertFalse(lp_off["action_result"]["beep_frame_sent"])
        self.assertEqual(len(lp_off["frames"]), 0)

        # 3) 再次长按开启密钥 -> 按一次 TEST -> 真机双发 2 帧同时引闪全部 3 盏灯！
        st, _lp_on2, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-dual/action", "POST", {"action": "long_press_wheel"}
        )
        self.assertEqual(st, 200)
        st, fire, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-dual/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200, fire)
        self.assertEqual(len(fire["frames"]), 2, "X3-C 密钥模式必须真机双发 2 帧")
        f1, f2 = fire["frames"]
        self.assertEqual(f1["sync_hex"], "0x%04X" % (0x5A3C ^ 5))
        self.assertEqual(f1["burst_tag"], "key_frame")
        self.assertEqual(f2["sync_hex"], "0x2091")
        self.assertEqual(f2["burst_tag"], "compat_public_frame")

        nodes = {n["node_id"]: n for n in fire["nodes"]}
        self.assertEqual(nodes["ad100-key"]["flash_count"], 1)
        self.assertEqual(nodes["ad200-orig"]["flash_count"], 1)
        self.assertEqual(nodes["v1s-normal"]["flash_count"], 1)

        # 验证 AD100 真机 EXTI15 RX FIFO 消费与 RAM 0x200001C4=100 证据
        ad100_deliv = {d["node_id"]: d for d in f1["deliveries"]}["ad100-key"]
        uc_rx = ad100_deliv["detail"]["unicorn_rx"]
        self.assertTrue(uc_rx["fifo_consumed"])
        self.assertEqual(uc_rx["ram_0x200001C4"], 100)

        # 4) 属性帧功率同步（1/128+0.3）仅发给组 B（V1S 在组 B，AD100/AD200 在组 A）
        st, pwr, _, _ = http_req(
            self.port,
            "/api/sim/nodes/x3c-dual/action",
            "POST",
            {"action": "set_power", "group": "B", "power": "1/128+0.3"},
        )
        self.assertEqual(st, 200, pwr)
        self.assertEqual(len(pwr["frames"]), 2)
        nodes_after = {n["node_id"]: n for n in pwr["nodes"]}
        self.assertEqual(nodes_after["v1s-normal"]["power"], "1/128+0.3")
        self.assertNotEqual(nodes_after["ad100-key"]["power"], "1/128+0.3")

    # ------------------------------------------------------------ 5. 单发 X2T vs 双发 X3-S
    def test_05_x2t_single_vs_x3s_dual(self):
        st, preset, _, _ = http_req(
            self.port, "/api/sim/preset", "POST", {"preset": "x2t_vs_x3", "key": "0x6B21"}
        )
        self.assertEqual(st, 200, preset)

        # X2T-S 单发 -> 仅 1 帧 (0x6B21 ^ 5 = 0x6B24) -> 只闪密钥灯 AD100，原版 AD200 被拦截
        st, x2t_act, _, _ = http_req(
            self.port, "/api/sim/nodes/x2ts-single/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200, x2t_act)
        self.assertEqual(len(x2t_act["frames"]), 1)
        self.assertEqual(x2t_act["frames"][0]["sync_hex"], "0x%04X" % (0x6B21 ^ 5))
        nodes = {n["node_id"]: n for n in x2t_act["nodes"]}
        self.assertEqual(nodes["ad100-key"]["flash_count"], 1)
        self.assertEqual(nodes["ad200-orig"]["flash_count"], 0)

        # X3-S 双发 -> 2 帧 0x6B21 + 0x2091 -> 两盏灯都闪
        st, x3s_act, _, _ = http_req(
            self.port, "/api/sim/nodes/x3s-dual/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200, x3s_act)
        self.assertEqual(len(x3s_act["frames"]), 2)
        nodes2 = {n["node_id"]: n for n in x3s_act["nodes"]}
        self.assertEqual(nodes2["ad100-key"]["flash_count"], 2)
        self.assertEqual(nodes2["ad200-orig"]["flash_count"], 1)

        # X3-S 真机长按切关密钥
        st, lp, _, _ = http_req(
            self.port, "/api/sim/nodes/x3s-dual/action", "POST", {"action": "long_press_wheel"}
        )
        self.assertEqual(st, 200, lp)
        self.assertFalse(lp["node"]["key_enabled"])
        self.assertEqual(lp["node"]["sync_hex"], "0x2091")

    # ------------------------------------------------------------ 6. AD100 真实 128x64 屏 + AD200 真实 16B 段码
    def test_06_ad100_framebuffer_and_ad200_segments(self):
        st, _preset, _, _ = http_req(
            self.port, "/api/sim/preset", "POST", {"preset": "key_isolation", "key": "0xD798"}
        )
        self.assertEqual(st, 200)

        # ---- AD100 真实 128×64 1bpp 帧缓冲 ----
        st, scr, _, _ = http_req(self.port, "/api/sim/nodes/ad100-mine/screen?format=json")
        self.assertEqual(st, 200, scr)
        s = scr["screen"]
        self.assertEqual(s["type"], "oled_128x64_1bpp")
        self.assertEqual(s["width"], 128)
        self.assertEqual(s["height"], 64)
        self.assertEqual(s["fb_addr"], "0x200004CC")
        self.assertEqual(s["size"], 1024)
        self.assertGreater(s["nonzero_bytes"], 50, "AD100 真机启动后帧缓冲应有大量非零像素")
        raw_fb = base64.b64decode(s["raw_b64"])
        self.assertEqual(len(raw_fb), 1024)

        # AD100 PNG 导出
        st, _, png_bytes, hdrs = http_req(self.port, "/api/sim/nodes/ad100-mine/screen?format=png")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("Content-Type"), "image/png")
        self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

        # AD100 功率调到 1/512 + 物理按键 + MCU 读 RAM 0x20000486
        st, pwr, _, _ = http_req(
            self.port,
            "/api/sim/nodes/ad100-mine/action",
            "POST",
            {"action": "set_power", "power": "1/512"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(pwr["node"]["power"], "1/512")

        st, kp, _, _ = http_req(
            self.port,
            "/api/sim/nodes/ad100-mine/action",
            "POST",
            {"action": "press_key", "key": "menu"},
        )
        self.assertEqual(st, 200, kp)
        self.assertGreater(kp["action_result"]["insn"], 0)

        st, mcu, _, _ = http_req(
            self.port,
            "/api/sim/nodes/ad100-mine/mcu",
            "POST",
            {"cmd": "read_mem", "addr": "0x20000485", "len": 2},
        )
        self.assertEqual(st, 200, mcu)
        # 0x20000485 = ID(5), 0x20000486 = KEY_FLAG(1)
        self.assertEqual(mcu["bytes"], [5, 1])

        # ---- AD200 真实 16B 段码缓冲 RAM 0x20000408 ----
        st, cfg2, _, _ = http_req(
            self.port,
            "/api/sim/nodes/ad200-public/config",
            "POST",
            {"firmware_mode": "patched", "key_enabled": True},
        )
        self.assertEqual(st, 200, cfg2)
        self.assertEqual(cfg2["node"]["sync_hex"], "0x%04X" % (0xD798 ^ 5))

        st, scr2, _, _ = http_req(self.port, "/api/sim/nodes/ad200-public/screen?format=json")
        self.assertEqual(st, 200, scr2)
        sb = scr2["screen"]["segment_buffer"]
        self.assertEqual(sb["addr"], "0x20000408")
        self.assertEqual(sb["size"], 16)
        self.assertEqual(len(sb["raw_bytes"]), 16)
        self.assertGreater(sb["nonzero_bytes"], 0, "AD200 真机段码缓冲 RAM 0x20000408 不应全零")
        self.assertEqual(len(sb["matrix_4x32"]), 4)
        self.assertEqual(len(sb["matrix_4x32"][0]), 32)
        # AD200 已升级为独立 F9 密钥槽 (0x20000420)，保留原版 F8 (0x2000041F) 不被劫持
        self.assertEqual(scr2["screen"]["status_panel"]["f9_key_ram"], 1)

        st, _, png2, hdrs2 = http_req(self.port, "/api/sim/nodes/ad200-public/screen?format=png")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs2.get("Content-Type"), "image/png")
        self.assertTrue(png2.startswith(b"\x89PNG\r\n\x1a\n"))

        # 读取 AD200 独立 F9 密钥 RAM 0x20000420
        st, mcu2, _, _ = http_req(
            self.port,
            "/api/sim/nodes/ad200-public/mcu",
            "POST",
            {"cmd": "read_mem", "addr": "0x20000420", "len": 1},
        )
        self.assertEqual(st, 200, mcu2)
        self.assertEqual(mcu2["bytes"], [1])

    # ------------------------------------------------------------ 7. X3Pro / X3ProS / full_studio & RF 日志
    def test_07_x3pro_x3pros_full_studio_and_rf_log(self):
        st, preset, _, _ = http_req(
            self.port, "/api/sim/preset", "POST", {"preset": "full_studio", "key": "0xD798"}
        )
        self.assertEqual(st, 200, preset)
        self.assertEqual(len(preset["nodes"]), 8)

        # X3 Pro-C 真机双发
        st, act_pro, _, _ = http_req(
            self.port, "/api/sim/nodes/x3pro-sub/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200, act_pro)
        self.assertEqual(len(act_pro["frames"]), 2)
        self.assertEqual(act_pro["frames"][0]["sync_hex"], "0x%04X" % (0xD798 ^ 5))
        self.assertEqual(act_pro["frames"][1]["sync_hex"], "0x2091")

        # X3 Pro-C 真机长按切关密钥
        st, lp_pro, _, _ = http_req(
            self.port, "/api/sim/nodes/x3pro-sub/action", "POST", {"action": "long_press_wheel"}
        )
        self.assertEqual(st, 200, lp_pro)
        self.assertFalse(lp_pro["node"]["key_enabled"])
        self.assertEqual(lp_pro["node"]["sync_hex"], "0x2091")

        # 添加 X3 Pro S 验证 ID=99 双发 (0xD798^99=0xD7FB + 0x01F4)
        st, add_s, _, _ = http_req(
            self.port,
            "/api/sim/nodes",
            "POST",
            {
                "node_id": "x3pros-test",
                "device_id": "x3pros",
                "firmware_mode": "patched",
                "key": "0xD798",
                "key_enabled": True,
                "channel": 1,
                "rf_id": 99,
            },
        )
        self.assertEqual(st, 200, add_s)
        self.assertEqual(add_s["node"]["rf_id"], 99)
        st, act_s, _, _ = http_req(
            self.port, "/api/sim/nodes/x3pros-test/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200, act_s)
        self.assertEqual(len(act_s["frames"]), 2)
        self.assertEqual(act_s["frames"][0]["sync_hex"], "0x%04X" % (0xD798 ^ 99))
        self.assertEqual(act_s["frames"][1]["sync_hex"], "0x01F4")  # 50024 // 100 = 500 = 0x01F4

        # RF 日志读取 & 增量过滤 & 清空
        st, rf_log, _, _ = http_req(self.port, "/api/sim/rf/log?limit=50")
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(rf_log["frames"]), 4)
        last_seq = rf_log["frames"][-1]["seq"]
        st, rf_inc, _, _ = http_req(self.port, "/api/sim/rf/log?since=%d" % last_seq)
        self.assertEqual(st, 200)
        self.assertEqual(len(rf_inc["frames"]), 0)

        st, clr, _, _ = http_req(self.port, "/api/sim/rf/clear", "POST", {})
        self.assertEqual(st, 200)
        self.assertEqual(clr["stats"]["total_frames"], 0)
        st, rf_empty, _, _ = http_req(self.port, "/api/sim/rf/log")
        self.assertEqual(len(rf_empty["frames"]), 0)

    # ------------------------------------------------------------ 8. /api/generate options 透传兼容
    def test_08_generate_options_passthrough(self):
        st, res, _, _ = http_req(
            self.port,
            "/api/generate",
            "POST",
            {
                "key": "0xD798",
                "devices": ["ad100"],
                "verify": False,
                "options": {"ad100": {"unlock_512": False}},
            },
        )
        self.assertEqual(st, 200, res)
        self.assertEqual(res["build"]["options"], {"ad100": {"unlock_512": False}})
        self.assertIn("no512", res["build"]["files"][0]["filename"])

        # 未知选项名必须返回 400
        st, unk, _, _ = http_req(
            self.port,
            "/api/generate",
            "POST",
            {
                "key": "0xD798",
                "devices": ["ad100"],
                "verify": False,
                "options": {"ad100": {"dummy_opt": True}},
            },
        )
        self.assertEqual(st, 400, unk)
        self.assertFalse(unk["ok"])

        # 非法 options 类型必须返回 400
        st, bad, _, _ = http_req(
            self.port,
            "/api/generate",
            "POST",
            {"key": "0xD798", "devices": ["ad100"], "verify": False, "options": ["bad"]},
        )
        self.assertEqual(st, 400)
        self.assertFalse(bad["ok"])

    # ------------------------------------------------------------ 9. X3-C 真实 368x448 LCD 预览
    def test_09_x3c_real_lcd_preview(self):
        st, add, _, _ = http_req(
            self.port,
            "/api/sim/nodes",
            "POST",
            {"node_id": "x3c-lcd-test", "device_id": "x3c", "firmware_mode": "patched", "key": "0xD798"},
        )
        self.assertEqual(st, 200, add)
        st, _, png_bytes, hdrs = http_req(
            self.port, "/api/sim/nodes/x3c-lcd-test/screen?format=png&boot_lcd=1", timeout=60
        )
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("Content-Type"), "image/png")
        self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

        st, scr_json, _, _ = http_req(self.port, "/api/sim/nodes/x3c-lcd-test/screen?format=json")
        self.assertEqual(st, 200, scr_json)
        lcd = scr_json["screen"]["lcd_emu"]
        self.assertTrue(lcd["booted"])
        self.assertGreater(lcd["n_cmds"], 0)
        self.assertGreater(lcd["n_pixels"], 0)
        for forbidden in ("cc2500", "machine", "core", "xmc"):
            self.assertNotIn(forbidden, sys.modules, "X3-C LCD 预览不应污染 sys.modules: %s" % forbidden)

    # ------------------------------------------------------------ 10. Tier-3 缺固件平滑降级验证
    def test_10_tier3_protocol_model_fallback(self):
        from sim.manager import StudioSimManager

        mgr = StudioSimManager(default_key=0xD798)
        orig_get = mgr.store.get_original
        try:
            # 模拟 ad200proii_mask 缺原版固件时的平滑降级
            mgr.store.get_original = lambda dev_id: None if dev_id == "ad200proii_mask" else orig_get(dev_id)
            res = mgr.add_node({
                "node_id": "mask-fallback",
                "device_id": "ad200proii_mask",
                "firmware_mode": "patched",
                "key": "0xD798",
                "key_enabled": True,
                "rf_id": 5,
            })
            node = res["node"]
            self.assertEqual(node["tier"], 3)
            self.assertEqual(node["exec_mode"], "protocol_model")
            self.assertTrue(node["fallback_reason"])
            self.assertEqual(node["sync_hex"], "0x%04X" % (0xD798 ^ 5))

            off = mgr.update_node_config("mask-fallback", {"key_enabled": False})
            self.assertEqual(off["node"]["sync_hex"], "0x2091")
        finally:
            mgr.store.get_original = orig_get
            mgr.close()

    # ------------------------------------------------------------ 11. 100+ 新设备动态扩展 / core_uc / DfuSe / options
    def test_11_dynamic_new_devices_core_uc_dfuse_and_options(self):
        import struct
        import types
        import devices as kp_devices
        import dfuse as kp_dfuse
        from sim.manager import StudioSimManager

        # 1) 验证 x3pros keybtn(touch_ui=False) 长按真机发 [D5 00] + options={"mode": "id99"} 热切换
        st, add_kb, _, _ = http_req(
            self.port,
            "/api/sim/nodes",
            "POST",
            {
                "node_id": "x3pros-opt-test",
                "device_id": "x3pros",
                "firmware_mode": "patched",
                "key": "0xD798",
                "key_enabled": False,
                "channel": 1,
                "rf_id": 5,
                "options": {"touch_ui": False},
            },
        )
        self.assertEqual(st, 200, add_kb)
        self.assertEqual(add_kb["node"]["sync_hex"], "0x2091")
        # 真机长按 PA6 开启密钥并捕获 [D5 00]
        st, lp_s, _, _ = http_req(
            self.port, "/api/sim/nodes/x3pros-opt-test/action", "POST", {"action": "long_press_wheel"}
        )
        self.assertEqual(st, 200, lp_s)
        self.assertTrue(lp_s["node"]["key_enabled"])
        self.assertEqual(lp_s["node"]["sync_hex"], "0x%04X" % (0xD798 ^ 5))
        self.assertTrue(lp_s["action_result"].get("beep_frame_sent"))
        self.assertEqual(lp_s["action_result"].get("tx_buf_hex"), "D500")
        # 热切换为 options={"mode": "id99"}，确认自动联动 ID=99 并双发 (0xD798^99=0xD7FB + 0x01F4)
        st, cfg_99, _, _ = http_req(
            self.port,
            "/api/sim/nodes/x3pros-opt-test/config",
            "POST",
            {"options": {"mode": "id99"}, "key_enabled": True},
        )
        self.assertEqual(st, 200, cfg_99)
        self.assertEqual(cfg_99["node"]["rf_id"], 99)
        st, fire_99, _, _ = http_req(
            self.port, "/api/sim/nodes/x3pros-opt-test/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200, fire_99)
        self.assertEqual(len(fire_99["frames"]), 2)
        self.assertEqual(fire_99["frames"][0]["sync_hex"], "0x%04X" % (0xD798 ^ 99))
        self.assertEqual(fire_99["frames"][1]["sync_hex"], "0x01F4")

        # 2) 动态注册 4 台全新设备（无需改任何 studio/sim/* 代码！），验证 100+ 零配置即插即用
        tmp_dir = tempfile.mkdtemp(prefix="studio-sim-dyn-")
        orig_ids = list(kp_devices.DEVICE_IDS)
        dyn_names = ["v100c_dyn", "xpro2n_dfu_dyn", "ad600proii_dyn", "x1rc_dyn"]
        try:
            # 构造最小真实 Thumb 机器码：读 KEY_FLAG(0x20000100)，若!=0 写 SYNC=key，否则 0x2091
            # 布局 @ BASE=0x08004000:
            #   0x08004000 SYNC_FN:
            #     push {r4, lr}            (10 B5)
            #     ldr r3, [pc, #0x1C]      (07 4B) -> 0x08004020 (KEY_FLAG_ADDR=0x20000100)
            #     ldrb r3, [r3, #0]        (1B 78)
            #     cmp r3, #0               (00 2B)
            #     beq +2 (0x0800400E)      (01 D0)
            #     ldr r4, [pc, #0x18]      (06 4C) -> 0x08004024 (key)
            #     b   +2 (0x08004010)      (00 E0)
            #   0x0800400E:
            #     ldr r4, [pc, #0x18]      (06 4C) -> 0x08004028 (pub_sync=0x2091)
            #   0x08004010:
            #     movs r0, #4              (04 20)
            #     lsrs r1, r4, #8          (21 0A)
            #     bl  0x08004030           (00 F0 0B F8) -> WRITE_REG
            #     movs r0, #5              (05 20)
            #     uxtb r1, r4              (E1 B2)
            #     bl  0x08004030           (00 F0 06 F8) -> WRITE_REG
            #     pop {r4, pc}             (10 BD)
            #   0x08004020: .word 0x20000100, key, 0x2091
            #   0x08004030 WRITE_REG: bx lr (70 47)
            def build_thumb_bin(key_val: int) -> bytes:
                code = bytearray(0x40)
                code[0x00:0x24] = bytes.fromhex(
                    "10b5"      # 00: push {r4, lr}
                    "084b"      # 02: ldr r3, [pc, #0x20] -> 0x24
                    "1b78"      # 04: ldrb r3, [r3, #0]
                    "002b"      # 06: cmp r3, #0
                    "01d0"      # 08: beq 0x0e
                    "074c"      # 0a: ldr r4, [pc, #0x1c] -> 0x28
                    "00e0"      # 0c: b 0x10
                    "074c"      # 0e: ldr r4, [pc, #0x1c] -> 0x2c
                    "0420"      # 10: movs r0, #4
                    "210a"      # 12: lsrs r1, r4, #8
                    "00f00cf8"  # 14: bl 0x30 (pc=0x18 + 0x18)
                    "0520"      # 18: movs r0, #5
                    "e1b2"      # 1a: uxtb r1, r4
                    "00f008f8"  # 1c: bl 0x30 (pc=0x20 + 0x10)
                    "10bd"      # 20: pop {r4, pc}
                    "00bf"      # 22: nop (align 4)
                )
                struct.pack_into("<III", code, 0x24, 0x20000100, key_val & 0xFFFF, 0x2091)
                code[0x30:0x32] = bytes.fromhex("7047")  # bx lr
                return bytes(code)

            def pack_dfuse(payload: bytes, base_addr: int = 0x08004000) -> bytes:
                elem = struct.pack("<II", base_addr, len(payload)) + payload
                tpref = struct.pack("<6sBI255sII", b"Target", 0, 1, b"ST...".ljust(255, b"\x00"), len(elem), 1)
                body = tpref + elem
                pref = struct.pack("<5sBIB", b"DfuSe", 1, 11 + len(body), 1)
                wo_crc = pref + body + struct.pack("<HHHH3sB", 0, 0, 0x0483, 0x011A, b"UFD", 16)
                crc = kp_dfuse.calc_crc(wo_crc)
                return wo_crc + struct.pack("<I", crc)

            # 写入虚拟原版固件文件
            v100_path = os.path.join(tmp_dir, "V100C.bin")
            dfu_path = os.path.join(tmp_dir, "XPro2N.dfu")
            ad600_path = os.path.join(tmp_dir, "AD600ProII.bin")
            with open(v100_path, "wb") as fh:
                fh.write(b"\x00" * 64)
            with open(dfu_path, "wb") as fh:
                fh.write(pack_dfuse(build_thumb_bin(0x2091), 0x08004000))
            with open(ad600_path, "wb") as fh:
                fh.write(b"\x00" * 64)

            # A) v100c_dyn: 带标准 sim_eval_sync 的 AMOLED 触屏闪光灯
            m_v100 = types.ModuleType("devices.v100c_dyn")
            m_v100.DEVICE = {
                "id": "v100c_dyn", "panel_style": "amoled_touch",
                "name": "Godox V100 C",
                "model": "V100 C",
                "kind": "flash",
                "firmware_version": "V1.0",
                "image": v100_path,
                "base": 0x08003000,
                "usage": {"toggle": "触屏菜单 KEY 开关"},
                "options": [{"id": "unlock_512", "type": "bool", "default": True}],
            }
            m_v100.apply = lambda raw, key, options=None: (struct.pack("<H", key) + raw[2:], [{"desc": "key"}])
            m_v100.sim_eval_sync = lambda img, ident, key_on: (
                (struct.unpack_from("<H", img, 0)[0] ^ (ident & 0x7F)) if key_on else 50024 // (ident + 1)
            )

            # B) xpro2n_dfu_dyn: ST DfuSe .dfu 容器 + 纯地址 SYNC_FN/KEY_FLAG_ADDR/WRITE_REG
            m_dfu = types.ModuleType("devices.xpro2n_dfu_dyn")
            m_dfu.DEVICE = {
                "id": "xpro2n_dfu_dyn",
                "name": "Godox XProII-N",
                "model": "XProII-N",
                "kind": "trigger",
                "firmware_version": "V1.2",
                "image": dfu_path,
                "base": 0x08004000,
                "container_builtin": True,
                "usage": {"toggle": "C.Fn 密钥开关"},
            }
            m_dfu.BASE = 0x08004000
            m_dfu.SYNC_FN = 0x08004000
            m_dfu.KEY_FLAG_ADDR = 0x20000100
            m_dfu.WRITE_REG = 0x08004030
            m_dfu.apply = lambda raw, key: (kp_dfuse.repack_dfu(raw, build_thumb_bin(key ^ 5)), [{"desc": "dfu"}])

            # C) ad600proii_dyn: 纯 DEVICE 元数据（无 Unicorn 钩子 -> 自动 Tier-3 protocol_model）
            m_ad600 = types.ModuleType("devices.ad600proii_dyn")
            m_ad600.DEVICE = {
                "id": "ad600proii_dyn", "panel_style": "color_lcd",
                "name": "Godox AD600 Pro II",
                "model": "AD600 Pro II",
                "kind": "flash",
                "firmware_version": "V1.1",
                "image": ad600_path,
                "base": 0x08000000,
            }
            m_ad600.apply = lambda raw, key: (raw, [])

            # D) x1rc_dyn: 微型接收器
            m_x1r = types.ModuleType("devices.x1rc_dyn")
            m_x1r.DEVICE = {
                "id": "x1rc_dyn", "panel_style": "mini_receiver",
                "name": "Godox X1R-C Receiver",
                "model": "X1R-C",
                "kind": "flash",
                "firmware_version": "V18",
                "image": ad600_path,
                "base": 0x08000000,
            }
            m_x1r.apply = lambda raw, key: (raw, [])

            for name, mod_obj in [
                ("v100c_dyn", m_v100),
                ("xpro2n_dfu_dyn", m_dfu),
                ("ad600proii_dyn", m_ad600),
                ("x1rc_dyn", m_x1r),
            ]:
                sys.modules["devices." + name] = mod_obj
                kp_devices.DEVICE_IDS.append(name)

            mgr = StudioSimManager(default_key=0xD798)
            try:
                cat = {d["id"]: d for d in mgr.list_catalog()["devices"]}
                self.assertEqual(cat["v100c_dyn"]["tier"], 2)
                self.assertEqual(cat["v100c_dyn"]["exec_mode"], "core_uc")
                self.assertEqual(cat["v100c_dyn"]["panel_style"], "amoled_touch")
                self.assertEqual(cat["xpro2n_dfu_dyn"]["tier"], 2)
                self.assertEqual(cat["xpro2n_dfu_dyn"]["exec_mode"], "core_uc")
                self.assertEqual(cat["xpro2n_dfu_dyn"]["panel_style"], "dot_matrix_trigger")
                self.assertEqual(cat["ad600proii_dyn"]["tier"], 3)
                self.assertEqual(cat["ad600proii_dyn"]["exec_mode"], "protocol_model")
                self.assertEqual(cat["ad600proii_dyn"]["panel_style"], "color_lcd")
                self.assertEqual(cat["x1rc_dyn"]["panel_style"], "mini_receiver")

                # 创建 3 台新设备并连入 2.4G 虚拟空气总线联调！
                want_id5 = "0x%04X" % (0xD798 ^ 5)
                n_v100 = mgr.add_node({
                    "node_id": "v100-1", "device_id": "v100c_dyn",
                    "key": "0xD798", "key_enabled": True, "channel": 3, "rf_id": 5, "power": "1/512",
                    "options": {"unlock_512": True},
                })["node"]
                self.assertEqual(n_v100["tier"], 2)
                self.assertEqual(n_v100["exec_mode"], "core_uc")
                self.assertEqual(n_v100["sync_hex"], want_id5)
                self.assertEqual(n_v100["power"], "1/512")

                n_dfu = mgr.add_node({
                    "node_id": "xpro2-1", "device_id": "xpro2n_dfu_dyn",
                    "key": "0xD798", "key_enabled": True, "channel": 3, "rf_id": 5,
                })["node"]
                self.assertEqual(n_dfu["tier"], 2)
                self.assertEqual(n_dfu["exec_mode"], "core_uc")
                self.assertEqual(n_dfu["sync_hex"], want_id5)
                self.assertTrue(n_dfu["mcu"]["ram_watch"]["container_stripped"])
                self.assertEqual(n_dfu["mcu"]["ram_watch"]["container_type"], "dfuse")

                n_ad600 = mgr.add_node({
                    "node_id": "ad600-1", "device_id": "ad600proii_dyn",
                    "key": "0xD798", "key_enabled": True, "channel": 3, "rf_id": 5,
                })["node"]
                self.assertEqual(n_ad600["tier"], 3)
                self.assertEqual(n_ad600["exec_mode"], "protocol_model")
                self.assertEqual(n_ad600["sync_hex"], want_id5)

                # DfuSe 引闪器开密钥发 TEST -> 同频道 CH3 同密钥+ID 0xD79D 的 V100(core_uc) 和 AD600ProII(protocol_model) 同时引闪！
                fire = mgr.node_action("xpro2-1", "test_fire")
                self.assertEqual(len(fire["frames"]), 1)
                self.assertEqual(fire["frames"][0]["sync_hex"], want_id5)
                by_id = {n["node_id"]: n for n in fire["nodes"]}
                self.assertEqual(by_id["v100-1"]["flash_count"], 1)
                self.assertEqual(by_id["ad600-1"]["flash_count"], 1)

                # DfuSe 引闪器关密钥 -> 真实 Thumb 机器码跑出 0x2091 -> 两台密钥灯都被 blocked_sync 拦截！
                off = mgr.update_node_config("xpro2-1", {"key_enabled": False})["node"]
                self.assertEqual(off["sync_hex"], "0x2091")
                fire2 = mgr.node_action("xpro2-1", "test_fire")
                delivs = {d["node_id"]: d for d in fire2["frames"][0]["deliveries"]}
                self.assertEqual(delivs["v100-1"]["status"], "blocked_sync")
                self.assertEqual(delivs["ad600-1"]["status"], "blocked_sync")
            finally:
                mgr.close()
        finally:
            kp_devices.DEVICE_IDS[:] = orig_ids
            for name in dyn_names:
                sys.modules.pop("devices." + name, None)
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # ------------------------------------------------------------ 12. KEY^ID 同密钥防撞 + 1/1024..1.1/1 + 引闪多组 + BLE/Type-C
    def test_12_key_xor_id_power_ladder_trigger_workstation_ble_usbc(self):
        st, _preset, _, _ = http_req(
            self.port, "/api/sim/preset", "POST", {"preset": "key_isolation", "key": "0xD798"}
        )
        self.assertEqual(st, 200)

        # 1) 同密钥 (0xD798) 同频道 (CH1) 但不同 ID (ID=5 vs ID=37) 严格硬件 SYNC 隔离
        st, add37, _, _ = http_req(
            self.port, "/api/sim/nodes", "POST",
            {"node_id": "ad100-id37", "device_id": "ad100", "key": "0xD798", "key_enabled": True, "channel": 1, "rf_id": 37, "group": "A"},
        )
        self.assertEqual(st, 200, add37)
        self.assertEqual(add37["node"]["sync_hex"], "0x%04X" % (0xD798 ^ 37))
        st, fire, _, _ = http_req(self.port, "/api/sim/nodes/x3c-mine/action", "POST", {"action": "test_fire"})
        self.assertEqual(st, 200, fire)
        delivs_k = {d["node_id"]: d for d in fire["frames"][0]["deliveries"]}
        self.assertEqual(delivs_k["ad100-mine"]["status"], "accepted")
        self.assertEqual(delivs_k["ad100-id37"]["status"], "blocked_sync")

        # 2) 1/1024 与 1/2+0.9 -> 1/1 -> 1.1/1 -> 1/1 严格不跳档
        st, _c, _, _ = http_req(self.port, "/api/sim/nodes/ad100-mine/config", "POST", {"power": "1/2+0.9"})
        self.assertEqual(st, 200)
        st, up1, _, _ = http_req(self.port, "/api/sim/nodes/ad100-mine/action", "POST", {"action": "power_up", "step": 3})
        self.assertEqual(up1["node"]["power"], "1/1")
        st, up2, _, _ = http_req(self.port, "/api/sim/nodes/ad100-mine/action", "POST", {"action": "power_up", "step": 3})
        self.assertEqual(up2["node"]["power"], "1.1/1")
        st, dn1, _, _ = http_req(self.port, "/api/sim/nodes/ad100-mine/action", "POST", {"action": "power_down", "step": 3})
        self.assertEqual(dn1["node"]["power"], "1/1")
        st, p1024, _, _ = http_req(self.port, "/api/sim/nodes/ad100-mine/action", "POST", {"action": "set_power", "power": "1/1024"})
        self.assertEqual(p1024["node"]["power"], "1/1024")

        # 3) 引闪器最小/最大功率范围 + 独立 5 组 + TCM + 常亮灯闪光模式脉冲
        st, bnd, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-mine/action", "POST",
            {"action": "set_power_bounds", "min_power": "1/128", "max_power": "1/1"},
        )
        self.assertEqual(st, 200, bnd)
        self.assertEqual(bnd["node"]["min_power"], "1/128")
        self.assertEqual(bnd["node"]["max_power"], "1/1")
        st, bnd2, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-mine/action", "POST",
            {"action": "set_power_bounds", "min_power": "1/1024", "max_power": "1.1/1"},
        )
        self.assertEqual(bnd2["node"]["min_power"], "1/1024")
        self.assertEqual(bnd2["node"]["max_power"], "1.1/1")
        st, gm, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-mine/action", "POST",
            {"action": "set_group_mode", "group": "B", "mode": "TTL"},
        )
        self.assertEqual(gm["node"]["groups_state"]["B"]["mode"], "TTL")
        st, tcm, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-mine/action", "POST", {"action": "tcm_convert", "group": "B"}
        )
        self.assertEqual(tcm["node"]["groups_state"]["B"]["mode"], "TTL")
        self.assertFalse(tcm["frames"])
        st, main, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-mine/action", "POST",
            {"action": "shutter_fire", "meter_ev": {"B": "-5/2"}},
        )
        self.assertEqual(st, 200, main)
        st, tcm, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-mine/action", "POST", {"action": "tcm_convert", "group": "B"}
        )
        self.assertEqual(tcm["node"]["groups_state"]["B"]["power"], "1/8+0.5")
        self.assertEqual(tcm["node"]["groups_state"]["B"]["mode"], "M")
        st, fm, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-mine/action", "POST",
            {"action": "toggle_led_flash_mode", "enabled": True},
        )
        self.assertTrue(fm["node"]["led_flash_mode"])
        self.assertEqual(fm["node"]["led_live_dim"], 0)
        st, led_fire, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-mine/action", "POST", {"action": "test_fire"}
        )
        self.assertGreaterEqual(led_fire["node"]["led_pulse_count"], 1)

        # 4) /api/firmware/status + /api/ble/* + /api/usbc/* 联调
        st, fws, _, _ = http_req(self.port, "/api/firmware/status")
        self.assertEqual(st, 200)
        self.assertEqual(fws["total"], 125)
        self.assertEqual(fws["fetchable"], 122)
        st, bl, _, _ = http_req(
            self.port, "/api/ble/lights", "POST",
            {"name": "UL60Bi", "brand": "godox_mesh", "group": "A", "position": "key", "dim": 80, "cct": 5600, "flash_mode": True},
        )
        self.assertEqual(st, 200, bl)
        self.assertEqual(bl["light"]["live_dim"], 0)
        st, uc_conn, _, _ = http_req(self.port, "/api/usbc/connect", "POST", {"transport": "sim", "port": "SIM-USBC-X3PRO"})
        self.assertEqual(st, 200, uc_conn)
        self.assertTrue(uc_conn["connected"])
        st, uc_trig, _, _ = http_req(self.port, "/api/usbc/trigger", "POST", {"cmd": "shutter_fire", "hybrid_led_flash": True})
        self.assertEqual(st, 200, uc_trig)
        self.assertTrue(uc_trig["ok"])
        self.assertIsInstance(uc_trig.get("ble_pulse"), dict)
        self.assertGreaterEqual(uc_trig["ble_pulse"]["triggered_count"], 1)
        self.assertGreaterEqual(len(uc_trig["ble_pulse"]["pulses"]), 1)

    # ------------------------------------------------------------ 13. 16分组实机协议 + 机顶闪正常/RX 1/1024..1.1/1 + 屏蔽光控 + V9.1.2/V9.1 + 全系ID锁
    def test_13_16_groups_patched_versions_speedlite_rx_hide_optical_and_universal_id(self):
        # 1) 真机 16 分组线缆编码与解码验证 (0..9=0x00..0x09, A..F=0x0A..0x0F, ALL=0x50)
        self.assertEqual(
            protocol.GROUP_NAMES,
            ("A", "B", "C", "D", "E", "F", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9"),
        )
        for i, d_ch in enumerate("0123456789"):
            self.assertEqual(protocol.encode_group_byte(d_ch), i)
            self.assertEqual(protocol.decode_group_byte(i), d_ch)
        for i, a_ch in enumerate("ABCDEF"):
            self.assertEqual(protocol.encode_group_byte(a_ch), 0x0A + i)
            self.assertEqual(protocol.decode_group_byte(0x0A + i), a_ch)
        self.assertEqual(protocol.encode_group_byte("ALL"), 0x50)
        self.assertEqual(protocol.decode_group_byte(0x50), "ALL")
        self.assertEqual(protocol.decode_power_byte(0xFE), 91)
        self.assertEqual(protocol.decode_power_byte(0x5B), -1)
        self.assertEqual(protocol.decode_power_byte(0x64), -10)
        self.assertIsNone(protocol.decode_power_byte(0xF6))

        # 2) 加载影棚并检查 16 分组 + 补丁版本号统一 V9.1.2
        st, _preset, _, _ = http_req(
            self.port, "/api/sim/preset", "POST", {"preset": "key_isolation", "key": "0xD798"}
        )
        self.assertEqual(st, 200)
        st, snap, _, _ = http_req(self.port, "/api/sim/studio")
        self.assertEqual(st, 200)
        by_id = {n["node_id"]: n for n in snap["nodes"]}
        self.assertEqual(set(by_id["x3c-mine"]["groups_state"].keys()), set(protocol.GROUP_NAMES))
        self.assertEqual(by_id["x3c-mine"]["patched_fw_version"], "V9.1.2")
        self.assertEqual(by_id["ad100-mine"]["patched_fw_version"], "V9.1.2")
        # 原版模式应返回原版基础版本号（非 V9.1.2），切为 patched 后统一返回 V9.1.2
        self.assertNotEqual(by_id["ad200-public"]["patched_fw_version"], "V9.1.2")
        st, ad200_p, _, _ = http_req(
            self.port, "/api/sim/nodes/ad200-public/config", "POST", {"firmware_mode": "patched", "key_enabled": True}
        )
        self.assertEqual(st, 200, ad200_p)
        self.assertEqual(ad200_p["node"]["patched_fw_version"], "V9.1.2")

        # 3) 机顶闪光灯 (V1C) 在无线 RX 模式下接收 16 分组 (F / 0 / 9) 的 1/1024 与 1.1/1 控制
        st, v1_add, _, _ = http_req(
            self.port,
            "/api/sim/nodes",
            "POST",
            {
                "node_id": "v1c-rx-test",
                "device_id": "v1c",
                "firmware_mode": "patched",
                "key": "0xD798",
                "key_enabled": True,
                "channel": 1,
                "rf_id": 5,
                "group": "F",
                "power": "1/16",
            },
        )
        self.assertEqual(st, 200, v1_add)
        self.assertTrue(v1_add["node"]["is_speedlite"])
        self.assertEqual(v1_add["node"]["patched_fw_version"], "V9.1.2")
        self.assertEqual(v1_add["node"]["wireless_mode"], "RX")
        self.assertEqual(v1_add["node"]["group"], "F")

        # 引闪器对 F 组下发 1/1024 (A9 0F BC 64) -> V1C 无线 RX 同步到 1/1024
        st, g_f_min, _, _ = http_req(
            self.port,
            "/api/sim/nodes/x3c-mine/action",
            "POST",
            {"action": "set_group_power", "group": "F", "power": "1/1024"},
        )
        self.assertEqual(st, 200, g_f_min)
        self.assertEqual(g_f_min["frames"][0]["payload_hex"], "A90FBC64")
        v1_now = {n["node_id"]: n for n in g_f_min["nodes"]}["v1c-rx-test"]
        self.assertEqual(v1_now["power"], "1/1024")

        # 引闪器对 F 组下发 1.1/1 (A9 0F BC FE) -> V1C 无线 RX 同步到 1.1/1
        st, g_f_od, _, _ = http_req(
            self.port,
            "/api/sim/nodes/x3c-mine/action",
            "POST",
            {"action": "set_group_power", "group": "F", "power": "1.1/1"},
        )
        self.assertEqual(st, 200, g_f_od)
        self.assertEqual(g_f_od["frames"][0]["payload_hex"], "A90FBCFE")
        v1_now = {n["node_id"]: n for n in g_f_od["nodes"]}["v1c-rx-test"]
        self.assertEqual(v1_now["power"], "1.1/1")

        # 引闪器对 0 组发送真机硬件 RF 码 A9 00 BC 64 (1/1024) -> V1C(0组) 接收并设为 1/1024
        st, _, _, _ = http_req(self.port, "/api/sim/nodes/v1c-rx-test/config", "POST", {"group": "0"})
        self.assertEqual(st, 200)
        st, raw0, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-mine/action", "POST", {"action": "send_raw", "hex": "A9 00 BC 64"}
        )
        self.assertEqual(st, 200, raw0)
        v1_now = {n["node_id"]: n for n in raw0["nodes"]}["v1c-rx-test"]
        self.assertEqual(v1_now["power"], "1/1024")

        # 引闪器对 9 组发送真机硬件 RF 码 A9 09 BC FE (1.1/1) + 触发引闪 -> V1C(9组) 接收 1.1/1 且成功引闪
        st, _, _, _ = http_req(self.port, "/api/sim/nodes/v1c-rx-test/config", "POST", {"group": "9"})
        self.assertEqual(st, 200)
        st, raw9, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-mine/action", "POST", {"action": "send_raw", "hex": "A9 09 BC FE"}
        )
        self.assertEqual(st, 200, raw9)
        v1_now = {n["node_id"]: n for n in raw9["nodes"]}["v1c-rx-test"]
        self.assertEqual(v1_now["power"], "1.1/1")

        st, fire_rx, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-mine/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200, fire_rx)
        v1_now = {n["node_id"]: n for n in fire_rx["nodes"]}["v1c-rx-test"]
        self.assertEqual(v1_now["flash_count"], 1)

        # 数字组可寻址，不获得额外的 TTL 通道
        st, ev9, _, _ = http_req(
            self.port,
            "/api/sim/nodes/x3c-mine/action",
            "POST",
            {"action": "set_group_ev", "group": "9", "delta": 0.7},
        )
        self.assertEqual(st, 400, ev9)
        self.assertIn("TTL", ev9["error"])
        st, ev_a, _, _ = http_req(
            self.port, "/api/sim/nodes/x3c-mine/action", "POST",
            {"action": "set_group_ev", "group": "A", "delta": 0.7},
        )
        self.assertEqual(st, 200, ev_a)
        self.assertAlmostEqual(ev_a["node"]["groups_state"]["A"]["ttl_comp"], 0.7, places=1)
        self.assertEqual(ev_a["node"]["groups_state"]["9"]["ttl_comp"], 0.0)

        # 4) 机顶闪光灯切换机顶正常模式 (ONCAM) 同样完整支持 1/1024..1/1..1.1/1，且屏蔽无线帧
        st, to_oncam, _, _ = http_req(
            self.port, "/api/sim/nodes/v1c-rx-test/action", "POST", {"action": "set_radio_mode", "wireless_mode": "ONCAM"}
        )
        self.assertEqual(st, 200, to_oncam)
        self.assertEqual(to_oncam["node"]["wireless_mode"], "ONCAM")
        self.assertEqual(to_oncam["node"]["radio_mode"], "on_camera")

        st, _, _, _ = http_req(self.port, "/api/sim/nodes/v1c-rx-test/config", "POST", {"power": "1/2+0.9"})
        self.assertEqual(st, 200)
        st, u1, _, _ = http_req(self.port, "/api/sim/nodes/v1c-rx-test/action", "POST", {"action": "power_up", "step": 3})
        self.assertEqual(u1["node"]["power"], "1/1")
        st, u2, _, _ = http_req(self.port, "/api/sim/nodes/v1c-rx-test/action", "POST", {"action": "power_up", "step": 3})
        self.assertEqual(u2["node"]["power"], "1.1/1")
        st, pmin, _, _ = http_req(self.port, "/api/sim/nodes/v1c-rx-test/action", "POST", {"action": "set_power", "power": "1/1024"})
        self.assertEqual(pmin["node"]["power"], "1/1024")
        # 机顶正常模式不响应无线引闪
        st, fire_ign, _, _ = http_req(self.port, "/api/sim/nodes/x3c-mine/action", "POST", {"action": "test_fire"})
        v1_ign = {n["node_id"]: n for n in fire_ign["nodes"]}["v1c-rx-test"]
        self.assertEqual(v1_ign["flash_count"], 1)

        # 5) 热靴闪光灯 C.Fn 屏蔽光控 (hide_optical) 模式循环与 TX/RX 标识验证
        self.assertFalse(v1_ign["hide_optical"])
        seq_all = []
        for _ in range(5):
            st, cyc, _, _ = http_req(self.port, "/api/sim/nodes/v1c-rx-test/action", "POST", {"action": "cycle_sync_mode"})
            self.assertEqual(st, 200, cyc)
            seq_all.append(cyc["node"]["wireless_mode"])
            lbl = cyc["node"]["wireless_mode_label"]
            self.assertNotIn("MASTER", lbl.upper())
            self.assertNotIn("SLAVE", lbl.upper())
        self.assertEqual(seq_all, ["OPT_TX", "OPT_RX", "TX", "RX", "ONCAM"])

        # 先切到 OPT_RX，再开启 C.Fn 屏蔽光控 -> 立即回落到 RX，之后循环只走 ONCAM -> TX -> RX
        st, _, _, _ = http_req(self.port, "/api/sim/nodes/v1c-rx-test/action", "POST", {"action": "set_radio_mode", "wireless_mode": "OPT_RX"})
        self.assertEqual(st, 200)
        st, ho_on, _, _ = http_req(self.port, "/api/sim/nodes/v1c-rx-test/action", "POST", {"action": "toggle_hide_optical", "enabled": True})
        self.assertEqual(st, 200, ho_on)
        self.assertTrue(ho_on["node"]["hide_optical"])
        self.assertEqual(ho_on["node"]["wireless_mode"], "RX")
        seq_no_opt = []
        for _ in range(3):
            st, cyc2, _, _ = http_req(self.port, "/api/sim/nodes/v1c-rx-test/action", "POST", {"action": "cycle_sync_mode"})
            self.assertEqual(st, 200, cyc2)
            seq_no_opt.append(cyc2["node"]["wireless_mode"])
        self.assertEqual(seq_no_opt, ["ONCAM", "TX", "RX"])

        # 6) 接收器 x1rc / x1rc_g1 全系无线 ID 0..99 (KEY^ID 与 50024/(ID+1)) 及统一 V9.1.2 版本号
        for rx_dev in ("x1rc", "x1rc_g1"):
            nid = rx_dev + "-id-test"
            st, rx_add, _, _ = http_req(
                self.port,
                "/api/sim/nodes",
                "POST",
                {
                    "node_id": nid,
                    "device_id": rx_dev,
                    "firmware_mode": "patched",
                    "key": "0xD798",
                    "key_enabled": True,
                    "channel": 1,
                    "rf_id": 0,
                    "group": "9",
                },
            )
            self.assertEqual(st, 200, rx_add)
            self.assertTrue(rx_add["node"]["supports_wireless_id"])
            self.assertEqual(rx_add["node"]["patched_fw_version"], "V9.1.2")
            self.assertEqual(rx_add["node"]["sync_hex"], "0xD798")

            st, c37, _, _ = http_req(self.port, f"/api/sim/nodes/{nid}/config", "POST", {"rf_id": 37, "key_enabled": True})
            self.assertEqual(st, 200, c37)
            self.assertEqual(c37["node"]["sync_hex"], "0x%04X" % (0xD798 ^ 37))

            st, c37_off, _, _ = http_req(self.port, f"/api/sim/nodes/{nid}/config", "POST", {"rf_id": 37, "key_enabled": False})
            self.assertEqual(st, 200, c37_off)
            self.assertEqual(c37_off["node"]["sync_hex"], "0x%04X" % (50024 // 38))

            st, c99, _, _ = http_req(self.port, f"/api/sim/nodes/{nid}/config", "POST", {"rf_id": 99, "key_enabled": True})
            self.assertEqual(st, 200, c99)
            self.assertEqual(c99["node"]["sync_hex"], "0x%04X" % (0xD798 ^ 99))

        # 7) 全系引闪器 (x2t / x2ts_v1 / xpro / x1t / x3pro) 在补丁模式下默认支持 1/1024..1/1..1.1/1 全量程
        for tx_dev in ("x2tc", "x2ts", "x2ts_v1", "xpro2c", "x1tc", "x3pro"):
            tid = tx_dev + "-range-test"
            st, tx_add, _, _ = http_req(
                self.port,
                "/api/sim/nodes",
                "POST",
                {
                    "node_id": tid,
                    "device_id": tx_dev,
                    "firmware_mode": "patched",
                    "key": "0xD798",
                    "key_enabled": True,
                    "channel": 1,
                    "rf_id": 5,
                },
            )
            self.assertEqual(st, 200, tx_add)
            self.assertEqual(tx_add["node"]["min_power"], "1/1024")
            self.assertEqual(tx_add["node"]["max_power"], "1.1/1")
            self.assertTrue(tx_add["node"]["supports_1024"])
            self.assertEqual(set(tx_add["node"]["groups_state"].keys()), set(protocol.GROUP_NAMES))

    # ------------------------------------------------------------ 14. 3 层 SPECK-64/128 抗重放 + 重放攻击 + Epoch 重启 + KeeLoq 2帧重同步 + TX_ID 并发
    def test_14_antireplay_speck_rolling_code_and_replay_attack(self):
        # 清空已有节点并用干净节点测试：真实 Unicorn X3Pro + 真实 Unicorn AD100 + 未防护 V1C
        st, snap0, _, _ = http_req(self.port, "/api/sim/studio")
        self.assertEqual(st, 200)
        for n in snap0.get("nodes", []):
            http_req(self.port, f"/api/sim/nodes/{n['node_id']}/delete", "POST", {})
        http_req(self.port, "/api/sim/rf/clear", "POST", {})

        st, tx_add, _, _ = http_req(
            self.port,
            "/api/sim/nodes",
            "POST",
            {
                "node_id": "ar-x3pro",
                "device_id": "x3pro",
                "firmware_mode": "patched",
                "key": "0xD798",
                "key_enabled": True,
                "anti_replay": False,
                "tx_id": 0,
                "channel": 1,
                "rf_id": 5,
            },
        )
        self.assertEqual(st, 200, tx_add)
        self.assertFalse(tx_add["node"]["anti_replay"])
        self.assertFalse(tx_add["node"]["anti_replay_active"])

        st, rx_add, _, _ = http_req(
            self.port,
            "/api/sim/nodes",
            "POST",
            {
                "node_id": "ar-ad100",
                "device_id": "ad100",
                "firmware_mode": "patched",
                "key": "0xD798",
                "key_enabled": True,
                "anti_replay": False,
                "channel": 1,
                "rf_id": 5,
                "group": "A",
            },
        )
        self.assertEqual(st, 200, rx_add)

        st, unprot_add, _, _ = http_req(
            self.port,
            "/api/sim/nodes",
            "POST",
            {
                "node_id": "ar-v1c-plain",
                "device_id": "v1c",
                "firmware_mode": "patched",
                "key": "0xD798",
                "key_enabled": True,
                "anti_replay": False,
                "channel": 1,
                "rf_id": 5,
                "group": "A",
            },
        )
        self.assertEqual(st, 200, unprot_add)

        # 1) KEY=ON, anti_replay=OFF：正常引闪成功，且 HackRF 录包重放可穿透（演示风险）
        st, fire_off, _, _ = http_req(
            self.port, "/api/sim/nodes/ar-x3pro/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200, fire_off)
        by_id = {n["node_id"]: n for n in fire_off["nodes"]}
        self.assertEqual(by_id["ar-ad100"]["flash_count"], 1)
        self.assertEqual(by_id["ar-v1c-plain"]["flash_count"], 1)
        plain_seq = fire_off["frames"][0]["seq"]

        st, rep_vuln, _, _ = http_req(
            self.port,
            "/api/sim/rf/replay_attack",
            "POST",
            {"mode": "hackrf", "frame_seq": plain_seq},
        )
        self.assertEqual(st, 200, rep_vuln)
        self.assertTrue(rep_vuln["transmitted"])
        self.assertFalse(rep_vuln["physically_blocked"])
        by_id = {n["node_id"]: n for n in rep_vuln["nodes"]}
        self.assertEqual(by_id["ar-ad100"]["flash_count"], 2)
        self.assertEqual(by_id["ar-v1c-plain"]["flash_count"], 2)

        # 2) 打开 KEY 框内独立抗重放开关 (ar-x3pro & ar-ad100)，保持 ar-v1c-plain 未开启抗重放
        st, tx_ar, _, _ = http_req(
            self.port, "/api/sim/nodes/ar-x3pro/action", "POST", {"action": "toggle_anti_replay"}
        )
        self.assertEqual(st, 200, tx_ar)
        self.assertTrue(tx_ar["node"]["anti_replay"])
        self.assertTrue(tx_ar["node"]["anti_replay_active"])
        self.assertFalse(tx_ar["node"]["dual_send"])
        self.assertNotEqual(tx_ar["node"]["freq_offset_khz"], 0)
        self.assertEqual(tx_ar["node"]["ar_pktlen"], 12)
        self.assertTrue(tx_ar["node"]["ar_white_data"])
        self.assertEqual(tx_ar["node"]["ar_airtime_us"], 640.0)

        st, rx_ar, _, _ = http_req(
            self.port, "/api/sim/nodes/ar-ad100/action", "POST", {"action": "toggle_anti_replay"}
        )
        self.assertEqual(st, 200, rx_ar)
        self.assertTrue(rx_ar["node"]["anti_replay_active"])

        # 正常引闪：严禁双发 (仅 1 帧 12B 白化 SPECK 帧)，ar-ad100 正常引闪，ar-v1c-plain 因协议不兼容被隔离
        st, fire_ar, _, _ = http_req(
            self.port, "/api/sim/nodes/ar-x3pro/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200, fire_ar)
        self.assertEqual(len(fire_ar["frames"]), 1)
        f_ar = fire_ar["frames"][0]
        self.assertEqual(f_ar["burst_tag"], "antireplay_frame")
        self.assertTrue(f_ar["anti_replay"])
        self.assertEqual(f_ar["pktlen"], 12)
        self.assertEqual(len(f_ar["payload_hex"]), 24)
        self.assertTrue(f_ar["white_data"])
        self.assertEqual(f_ar["airtime_us"], 640.0)
        self.assertNotEqual(f_ar["freq_offset_khz"], 0)
        self.assertGreaterEqual(f_ar["ar_ctr"], 65)
        pre_epoch = fire_ar["node"]["ar_epoch"]
        pre_ctr = f_ar["ar_ctr"]
        delivs_ar = {d["node_id"]: d for d in f_ar["deliveries"]}
        self.assertEqual(delivs_ar["ar-ad100"]["status"], "accepted")
        self.assertEqual(delivs_ar["ar-v1c-plain"]["status"], "blocked_antireplay")
        by_id = {n["node_id"]: n for n in fire_ar["nodes"]}
        self.assertEqual(by_id["ar-ad100"]["flash_count"], 3)
        self.assertEqual(by_id["ar-v1c-plain"]["flash_count"], 2)
        recorded_ar_seq = f_ar["seq"]

        # 3) ESP-SDR 重放攻击：640us > 403.2us 物理溢出直接失败
        st, rep_esp, _, _ = http_req(
            self.port, "/api/sim/rf/replay_attack", "POST", {"mode": "esp_sdr"}
        )
        self.assertEqual(st, 200, rep_esp)
        self.assertFalse(rep_esp["transmitted"])
        self.assertTrue(rep_esp["physically_blocked"])
        self.assertEqual(rep_esp["airtime_us"], 640.0)
        self.assertEqual(rep_esp["limit_us"], 403.2)
        self.assertIn("403.2us", rep_esp["reason"])
        self.assertEqual(rep_esp["frame"]["burst_tag"], "replay_esp_blocked")
        by_id = {n["node_id"]: n for n in rep_esp["nodes"]}
        self.assertEqual(by_id["ar-ad100"]["flash_count"], 3)

        # 4) HackRF 录包重放：被 SPECK 滚动码拦截并触发 ATK 告警，可一键清除
        st, rep_hrf, _, _ = http_req(
            self.port, "/api/sim/rf/replay_attack", "POST", {"mode": "hackrf"}
        )
        self.assertEqual(st, 200, rep_hrf)
        self.assertTrue(rep_hrf["transmitted"])
        self.assertFalse(rep_hrf["physically_blocked"])
        delivs_hrf = {d["node_id"]: d for d in rep_hrf["frame"]["deliveries"]}
        self.assertEqual(delivs_hrf["ar-ad100"]["status"], "blocked_replay")
        self.assertEqual(delivs_hrf["ar-ad100"]["effect"], "atk_alarm")
        by_id = {n["node_id"]: n for n in rep_hrf["nodes"]}
        self.assertEqual(by_id["ar-ad100"]["flash_count"], 3)
        self.assertTrue(by_id["ar-ad100"]["atk_alarm"])
        self.assertEqual(by_id["ar-ad100"]["atk_count"], 1)

        st, clr, _, _ = http_req(
            self.port, "/api/sim/nodes/ar-ad100/action", "POST", {"action": "clear_atk_alarm"}
        )
        self.assertEqual(st, 200, clr)
        self.assertFalse(clr["node"]["atk_alarm"])

        # 5) HackRF 篡改帧重放：32-bit MAC 校验拦截 (blocked_mac) 并再次拉起 ATK 告警
        st, rep_tmp, _, _ = http_req(
            self.port,
            "/api/sim/rf/replay_attack",
            "POST",
            {"mode": "hackrf", "frame_seq": recorded_ar_seq, "tamper": True},
        )
        self.assertEqual(st, 200, rep_tmp)
        delivs_tmp = {d["node_id"]: d for d in rep_tmp["frame"]["deliveries"]}
        self.assertEqual(delivs_tmp["ar-ad100"]["status"], "blocked_mac")
        self.assertEqual(delivs_tmp["ar-ad100"]["effect"], "atk_alarm")
        by_id = {n["node_id"]: n for n in rep_tmp["nodes"]}
        self.assertTrue(by_id["ar-ad100"]["atk_alarm"])
        self.assertEqual(by_id["ar-ad100"]["atk_count"], 2)
        http_req(self.port, "/api/sim/nodes/ar-ad100/action", "POST", {"action": "clear_atk_alarm"})

        # 6) 掉电重启 Epoch 持久化：双方重启后旧录包依然被拦，新帧正常引闪
        st, rb_tx, _, _ = http_req(self.port, "/api/sim/nodes/ar-x3pro/action", "POST", {"action": "reboot_node"})
        self.assertEqual(st, 200, rb_tx)
        self.assertEqual(rb_tx["node"]["ar_epoch"], pre_epoch + 1)
        st, rb_rx, _, _ = http_req(self.port, "/api/sim/nodes/ar-ad100/action", "POST", {"action": "reboot_node"})
        self.assertEqual(st, 200, rb_rx)

        st, rep_old, _, _ = http_req(
            self.port,
            "/api/sim/rf/replay_attack",
            "POST",
            {"mode": "hackrf", "frame_seq": recorded_ar_seq},
        )
        self.assertEqual(st, 200, rep_old)
        delivs_old = {d["node_id"]: d for d in rep_old["frame"]["deliveries"]}
        self.assertEqual(delivs_old["ar-ad100"]["status"], "blocked_replay")
        http_req(self.port, "/api/sim/nodes/ar-ad100/action", "POST", {"action": "clear_atk_alarm"})

        st, fire_rb, _, _ = http_req(
            self.port, "/api/sim/nodes/ar-x3pro/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200, fire_rb)
        self.assertGreater(fire_rb["frames"][0]["ar_ctr"], pre_ctr)
        by_id = {n["node_id"]: n for n in fire_rb["nodes"]}
        self.assertEqual(by_id["ar-ad100"]["flash_count"], 4)

        # 7) 超出 4096 窗口后的 KeeLoq 2 帧重同步：第 1 帧 resync_armed (不闪不报警)，第 2 帧 resync_ok (引闪)
        st, adv, _, _ = http_req(
            self.port,
            "/api/sim/nodes/ar-x3pro/action",
            "POST",
            {"action": "advance_ar_counter", "steps": 4200},
        )
        self.assertEqual(st, 200, adv)

        st, f_rs1, _, _ = http_req(self.port, "/api/sim/nodes/ar-x3pro/action", "POST", {"action": "test_fire"})
        self.assertEqual(st, 200, f_rs1)
        d_rs1 = {d["node_id"]: d for d in f_rs1["frames"][0]["deliveries"]}
        self.assertEqual(d_rs1["ar-ad100"]["status"], "resync_armed")
        by_id = {n["node_id"]: n for n in f_rs1["nodes"]}
        self.assertEqual(by_id["ar-ad100"]["flash_count"], 4)
        self.assertFalse(by_id["ar-ad100"]["atk_alarm"])

        st, f_rs2, _, _ = http_req(self.port, "/api/sim/nodes/ar-x3pro/action", "POST", {"action": "test_fire"})
        self.assertEqual(st, 200, f_rs2)
        d_rs2 = {d["node_id"]: d for d in f_rs2["frames"][0]["deliveries"]}
        self.assertEqual(d_rs2["ar-ad100"]["status"], "accepted")
        self.assertIn("重同步", d_rs2["ar-ad100"]["reason"])
        by_id = {n["node_id"]: n for n in f_rs2["nodes"]}
        self.assertEqual(by_id["ar-ad100"]["flash_count"], 5)

        # 8) 多机并发 TX_ID (TX0 + TX1)：第二台相机 (x2tc, tx_id=1) 同密钥并发引闪互不冲突
        st, tx2_add, _, _ = http_req(
            self.port,
            "/api/sim/nodes",
            "POST",
            {
                "node_id": "ar-x2tc-cam2",
                "device_id": "x2tc",
                "firmware_mode": "patched",
                "key": "0xD798",
                "key_enabled": True,
                "anti_replay": True,
                "tx_id": 1,
                "channel": 1,
                "rf_id": 5,
            },
        )
        self.assertEqual(st, 200, tx2_add)
        self.assertTrue(tx2_add["node"]["anti_replay_active"])
        self.assertEqual(tx2_add["node"]["tx_id"], 1)

        st, fire_cam2, _, _ = http_req(
            self.port, "/api/sim/nodes/ar-x2tc-cam2/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200, fire_cam2)
        self.assertEqual(fire_cam2["frames"][0]["ar_tx_id"], 1)
        by_id = {n["node_id"]: n for n in fire_cam2["nodes"]}
        self.assertEqual(by_id["ar-ad100"]["flash_count"], 6)

        # 回到 TX0 相机立即继续连拍，滚动码通道完全独立互不干扰
        st, fire_cam1_again, _, _ = http_req(
            self.port, "/api/sim/nodes/ar-x3pro/action", "POST", {"action": "test_fire"}
        )
        self.assertEqual(st, 200, fire_cam1_again)
        self.assertEqual(fire_cam1_again["frames"][0]["ar_tx_id"], 0)
        by_id = {n["node_id"]: n for n in fire_cam1_again["nodes"]}
        self.assertEqual(by_id["ar-ad100"]["flash_count"], 7)


if __name__ == "__main__":
    unittest.main(verbosity=2)
