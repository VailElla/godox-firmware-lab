"""Cross-client checks requiring neither an image nor a connected device."""
from __future__ import annotations

import contextlib
import io
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import common
import devices
import feature_catalog as catalog
import feature_config as config

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import sync_android_python as mobile


class CatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.targets = {i: devices.load(i).DEVICE for i in devices.DEVICE_IDS}

    def test_registry(self):
        self.assertEqual(set(self.targets), catalog.ALL)
        self.assertEqual(len(self.targets), 125)
        self.assertEqual((len(catalog.TX), len(catalog.RX), len(catalog.DUAL)), (98, 83, 60))
        self.assertEqual(catalog.TX, set(catalog.SHOOT))
        self.assertEqual((len(catalog.MANUAL), len(catalog.RELAY)), (4, 8))
        self.assertEqual(len(catalog.HSS_M), 66)
        self.assertEqual(len(catalog.LOW_M), 116)
        self.assertEqual(len(catalog.USB_TRIGGER), 22)
        self.assertEqual(set(catalog.OPTIONS), {o["id"] for d in self.targets.values() for o in d.get("options", [])})
        for did, dev in self.targets.items():
            self.assertEqual(dev["kind"], "trigger" if did in catalog.TRIGGERS | catalog.RELAY else "flash")
            self.assertEqual(config.project(dev)["role"], dev["kind"])
        for lookalike in ("it32_wz_other", "x3proS_old", "ad200proii_not_registered"):
            cap = catalog.capabilities(lookalike)
            self.assertFalse(any(cap[k] for k in ("registered", "transmitter", "receiver", "ttl_menu", "touch")))

    def test_menu_dependencies_and_aliases(self):
        # These roles come from the independent radio replay fixtures. A receiver
        # bridge having a codec does not prove that it exposes a preference.
        from verify_direct_ev import _RECEIVERS, _SENDERS
        for did, dev in self.targets.items():
            raw = json.dumps(dev.get("options"))
            row = config.project(dev)
            self.assertEqual(raw, json.dumps(dev.get("options")))
            menus = row["capabilities"]["ttl_menu"]
            with self.subTest(did=did):
                self.assertEqual("tx" in menus, did in _SENDERS)
                self.assertEqual("rx" in menus, did in _RECEIVERS and dev["kind"] == "flash")
            for role, spec in menus.items():
                deps = spec["requires"]
                self.assertTrue(set(deps) <= {o["id"] for o in row["options"]})
                for values in itertools.product((True, False), repeat=len(deps)):
                    menu = catalog.capabilities(did, dict(zip(deps, values)))["ttl_menu"]
                    self.assertEqual(menu[role]["enabled"], all(values))
        for state in (True, False):
            lux = catalog.capabilities("luxmaster", {"anti_replay": state, "ui_redesign": state})
            self.assertTrue(lux["touch"])
            self.assertEqual(lux["panel"], "round_touch")
            self.assertEqual(lux["ttl_menu"], {"rx": {"requires": [], "enabled": True}})
        for key in ("desc", "description", "help"):
            old = {"id": "old", "role": "trigger", "options": [{"id": "control", key: "说明"}]}
            row = catalog.describe(old)
            self.assertEqual(row["kind"], "trigger")
            self.assertEqual(row["options"][0]["description"], "说明")

    def test_shoot_menu_is_independent_of_the_numbered_slot(self):
        slots = set()
        for did in catalog.TX:
            info = self.targets[did]
            available = {o["id"] for o in info["options"]}
            controls = config.project(info)["capabilities"]["controls"]
            self.assertIn("B01", controls)
            self.assertEqual("B02" in controls, "tx_id" in available)
            if "B02" in controls:
                slots.add(did)
                off = config.project(info, {"anti_replay": False})["capabilities"]["controls"]
                self.assertEqual(off["B02"]["state"], "disabled")
                self.assertEqual(off["B01"], controls["B01"])
        self.assertEqual(catalog.TX - slots, {"it32r"})

    def test_panel_paths(self):
        from families import compact_preferences, segment_panel
        for on in (False, True):
            opts = {"native_ttl": on, "anti_replay": False, "ui_redesign": False,
                    "touch_ui": False, "unlock_1024": False, "overdrive_11": False}
            # The two WZ flags are independent in RAM, but both paths need the codec.
            wz = catalog.capabilities("it32_wz", opts)
            for role in ("tx", "rx"):
                self.assertEqual(wz["ttl_menu"][role]["enabled"], on)
            self.assertIsNone(wz["presets"])
            self.assertTrue(catalog.capabilities("it32r", opts)["ttl_menu"]["rx"]["enabled"])
            for did in compact_preferences.LAYOUT:
                caps = catalog.capabilities(did, opts)
                rows = {r.flag for r in compact_preferences.rows(opts)}
                for role, flag in (("tx", compact_preferences.TX), ("rx", compact_preferences.RX)):
                    self.assertEqual(caps["ttl_menu"][role]["enabled"], flag in rows, did)
                self.assertTrue(caps["modeling_brightness"] and caps["modeling_cct"])
                self.assertFalse(caps["standalone_lights"])
            self.assertTrue(catalog.capabilities("v1s", opts)["ttl_menu"]["rx"]["enabled"])
            self.assertEqual(catalog.capabilities("x2tc", opts)["ttl_menu"]["tx"]["enabled"], on)
            self.assertTrue(catalog.capabilities("x1tc", opts)["ttl_menu"]["tx"]["enabled"])
            self.assertFalse(catalog.capabilities("x3pros", opts)["ttl_menu"]["tx"]["enabled"])
            self.assertEqual(catalog.capabilities("x3pros", opts)["linear_tx"], on)
            flags = segment_panel.flags(opts)
            visible = segment_panel.rows(flags, False)[::8]
            for bit, role in ((1, "tx"), (2, "rx")):
                self.assertEqual(catalog.capabilities("tt350s", opts)["ttl_menu"][role]["enabled"],
                                 bit in visible)
        for did in ("ad600bmii", "ad600bm_g3", "x1rs", "xr", "xrs", "x3s_old"):
            self.assertFalse(catalog.capabilities(did)["ttl_menu"], did)

    def test_slot_limits_and_options(self):
        import x3_preset
        from families import trigger_cm0_m4 as trigger
        for count, models in ((3, trigger._X2T_PRESET_TABLE), (5, trigger._XPRO2_PRESET_LOAD_BL),
                              (8, ("it32", "it32r", "x3pros"))):
            for did in models:
                self.assertEqual(config.project(self.targets[did])["capabilities"]["presets"], count, did)
        self.assertEqual(x3_preset.PRESET_SLOTS, 4)
        for did, key in (("x3s", "preset"), ("v100s", "tx_gr_scroll"), ("it30pros", "tx_gr_scroll")):
            for enabled in (False, True):
                caps = catalog.capabilities(did, {key: enabled})
                self.assertEqual(caps["presets"], 4 if enabled else None)
                self.assertEqual(caps["preset_capacity"], 4)
                self.assertEqual(caps["preset_slots"], [1, 2, 3, 4] if enabled else [])
        self.assertIsNone(catalog.capabilities("x1tc")["preset_capacity"])

    def test_image_identity_and_unknown_versions(self):
        import target_identity
        from verify_ttl_matrix import rows

        inventory = rows()
        self.assertEqual(set(target_identity.TARGETS), set(self.targets) - {"p2400"})
        for did in target_identity.TARGETS:
            raw = self.targets[did]
            identity = config.project(raw)["identity"]
            records = [r for r in inventory if r["device"] == did]
            expected = [(r["component"], r["mount"], r["component_sha256"])
                        for r in records if r["component"] != "主机"]
            self.assertEqual([(x["id"], x["mount"], x["sha256"]) for x in identity["components"]],
                             expected, did)
            mounts = {r["mount"] for r in records if r["component"] == "主机"}
            if identity["mount"]:
                self.assertEqual(set(identity["mount"].split("/")), mounts, did)
            self.assertEqual((identity["target_id"], identity["input_sha256"]), (did, raw["sha256"]))
            self.assertTrue(identity["input_version"].startswith("V"))
        c, z = [config.project(self.targets[d])["identity"] for d in ("x2tc_v1", "x2tc_z01")]
        self.assertEqual(c["input_version"], z["input_version"])
        self.assertNotEqual(c["board"], z["board"])
        self.assertNotEqual(c["input_sha256"], z["input_sha256"])
        wrong = config.project(dict(self.targets["x2tc_v1"], sha256=z["input_sha256"]))
        self.assertFalse(wrong["identity"]["matched"])
        self.assertFalse(wrong["capabilities"]["ttl_menu"])
        self.assertEqual(config.project(self.targets["x3pros"])["identity"]["input_version"], "V1.11")

    def test_conditional_pages_without_changing_requested_options(self):
        overrides = {"mode": "id99", "native_ttl": True, "touch_ui": True}
        legacy = config.project(self.targets["x3pros"], overrides)["capabilities"]
        self.assertFalse(legacy["linear_tx"])
        self.assertFalse(legacy["ttl_menu"]["tx"]["enabled"])
        self.assertEqual(legacy["controls"]["A03"]["state"], "unavailable")
        overrides["mode"] = "keybtn"
        self.assertTrue(config.project(self.targets["x3pros"], overrides)["capabilities"]["linear_tx"])
        compact = config.project(self.targets["ad100proii"], {"key_menu14": False})["capabilities"]
        self.assertEqual(compact["controls"]["A12"]["state"], "disabled")
        self.assertTrue(compact["ttl_menu"]["rx"]["enabled"])

    def test_same_catalog_on_desktop_and_simulator(self):
        import keypatch as cli
        from studio import server
        from studio.sim.firmware_store import FirmwareStore

        registered = {r["id"]: r for r in devices.list_devices()}
        desktop = {r["id"]: r for r in server._device_rows()}
        simulation = {r["id"]: r for r in FirmwareStore().list_catalog()}
        for rows in (registered, desktop, simulation):
            self.assertEqual(set(rows), set(self.targets))
        for did in self.targets:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                cli.cmd_preview(SimpleNamespace(device=did, opt=[], minimum=None, maximum=None))
            preview = json.loads(output.getvalue())
            for field in ("identity", "capabilities"):
                for row in (desktop[did], simulation[did], preview):
                    self.assertEqual(row[field], registered[did][field], (did, field))
            self.assertEqual(simulation[did]["panel_style"], preview["capabilities"]["panel"], did)
        pro = simulation["ad200proii_mask"]
        self.assertTrue(pro["simulator_controls"]["supports_led_ctrl"])
        self.assertFalse(pro["capabilities"]["modeling_control"])
        self.assertIn("A04", desktop["xrs"]["capabilities"]["unverified"])

    def test_switch_dependencies_and_radio_isolation(self):
        for did in ("it32_wz", "v480s", "v100s", "x3c", "it30pros", "tt350s", "x3pros"):
            info = self.targets[did]
            defaults = common.normalize_options(info)
            axes = [k for k in ("touch_ui", "tx_gr_scroll", "native_ttl", "canon_ttl")
                    if k in defaults]
            for case in itertools.product((True, False), repeat=len(axes)):
                options = dict(zip(axes, case))
                cap = config.project(info, options)["capabilities"]
                other = config.project(info, dict(options, anti_replay=False))["capabilities"]
                self.assertEqual(cap["ttl_menu"], other["ttl_menu"])
                self.assertEqual(cap["presets"], other["presets"])
                if did == "it30pros":
                    self.assertEqual(cap["ttl_menu"]["tx"]["enabled"],
                                     options["tx_gr_scroll"] and options["native_ttl"])
                    self.assertEqual(cap["ttl_menu"]["rx"]["enabled"], options["tx_gr_scroll"])
                if did == "v100s":
                    self.assertTrue(all(c["enabled"] for c in cap["ttl_menu"].values()))
                if did == "x3c":
                    self.assertEqual(cap["linear_tx"], options["canon_ttl"])
                if did == "x3pros":
                    self.assertEqual(cap["ttl_menu"]["tx"]["enabled"],
                                     options["touch_ui"] and options["native_ttl"])
                if "led_mgr" in defaults:
                    lights = config.project(info, dict(options, led_mgr=True))["capabilities"]
                    self.assertTrue(lights["standalone_lights"])
                    self.assertFalse(cap["standalone_lights"])
                    for key in ("modeling_brightness", "modeling_cct", "ttl_menu", "presets"):
                        self.assertEqual(cap[key], lights[key], (did, key))

    def test_every_power_edit_is_local_and_idempotent(self):
        explicit = 0
        kept = 0
        for did, dev in self.targets.items():
            current = common.normalize_options(dev)
            if "tx_id" in current:
                current["tx_id"] = "2"
                kept += 1
            supported = any(o["id"] == "min_power" and "256" in common._enum_choices(o)
                            for o in dev.get("options", ()))
            explicit += supported
            for lo, hi in itertools.product(config.MINIMUM, config.MAXIMUM):
                for kw, field in (({"minimum": lo}, "power_min"), ({"maximum": hi}, "power_max")):
                    result = config.preview(dev, current, **kw)
                    self.assertTrue(all(config.DOMAIN[k] == field for k in result["patch"]))
                    self.assertEqual(config.preview(dev, result["after"], **kw)["changed"], {})
                    if kw.get("minimum") == "256":
                        self.assertEqual(result["patch"], {"min_power": "256"} if supported else {})
                both = config.preview(dev, current, minimum=lo, maximum=hi)
                for k, v in current.items():
                    if k not in config.POWER_FIELDS:
                        self.assertEqual(both["after"][k], v, (did, k))
                self.assertEqual(config.map_unified_options(dev, {"min_power": lo, "max_power": hi}),
                                 both["patch"])
        self.assertEqual(explicit, 17)
        self.assertGreaterEqual(kept, 58)

    def test_examples_and_invalid_inputs(self):
        for did, request, actual, status in (
            ("x3pros", "512", "512", "exact"), ("x3pros", "256", None, "unmapped"),
            ("x2ts", "stock", "256", "exact"), ("v860iiis", "512", "1024", "range"),
            ("ad200proii_mask", "4096", "8192", "range"), ("ad400", "8192", None, "unmapped"),
        ):
            result = config.power_axis(self.targets[did], "min_power", request)
            self.assertEqual((result["actual"], result["status"]), (actual, status), did)
        info = self.targets["x3pros"]
        self.assertEqual(config.map_unified_options(info, {"power_ext": False}),
                         {"min_power": "stock", "overdrive_level": "off"})
        self.assertEqual(config.map_unified_options(info, {"tx_id": "3"}), {"tx_id": "3"})
        for req in ({"min_power": "bad"}, {"max_power": "1.2"}, {"min_power": None},
                    {"power_ext": "false"}, {"tx_id": 9}):
            with self.assertRaises(common.PatchError):
                config.map_unified_options(info, req)

    def test_packaged_android(self):
        # No site-packages, inherited active content, or import from the checkout.
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp, "python")
            bundle.mkdir()
            shutil.copy2(mobile.DST / "mobile_studio_api.py", bundle)
            with patch.object(mobile, "DST", bundle):
                mobile.sync()
            source = """
import sys, json
sys.path.insert(0, sys.argv[1])
import mobile_studio_api as app
rows = json.loads(app.list_devices_json())
for d in rows:
    for axis in ('min_power', 'max_power'):
        for val, case in d['power'][axis].items():
            patch = app.map_unified_power_json(d['id'], **{axis:val})
            assert json.loads(patch) == case['patch'], (d['id'], axis, val)
print(json.dumps(rows))
"""
            rows = json.loads(subprocess.check_output(
                [sys.executable, "-I", "-S", "-B", "-c", source, str(bundle)],
                env={**os.environ, "GODOX_DATA_DIR": tmp, "OPENFLASH_DATA_DIR": tmp}, cwd=tmp))
            self.assertCountEqual(self.targets, [r["id"] for r in rows])
            for row in rows:
                desk = config.project(self.targets[row["id"]])
                for k in ("role", "kind", "identity", "capabilities", "power"):
                    self.assertEqual(desk[k], row[k], (row["id"], k))
                for o, m in zip(desk["options"], row["options"], strict=True):
                    for k in ("id", "description", "default"):
                        self.assertEqual(o.get(k), m[k], (row["id"], k))


if __name__ == "__main__":
    unittest.main()
