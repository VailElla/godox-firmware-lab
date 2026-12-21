"""Cross-client checks requiring neither an image nor a connected device."""
from __future__ import annotations

import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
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
        tx = rx = 0
        for did, dev in self.targets.items():
            raw = json.dumps(dev.get("options"))
            row = config.project(dev)
            self.assertEqual(raw, json.dumps(dev.get("options")))
            for role, spec in row["capabilities"]["ttl_menu"].items():
                tx += role == "tx"
                rx += role == "rx"
                deps = spec["requires"]
                self.assertTrue(set(deps) <= {o["id"] for o in row["options"]})
                for values in itertools.product((True, False), repeat=len(deps)):
                    menu = catalog.capabilities(did, dict(zip(deps, values)))["ttl_menu"]
                    self.assertEqual(menu[role]["enabled"], all(values))
        self.assertEqual((tx, rx), (24, 14))
        for state in (True, False):
            lux = catalog.capabilities("luxmaster", {"anti_replay": state, "ui_redesign": state})
            self.assertTrue(lux["touch"])
            self.assertEqual(lux["panel"], "round_touch")
            self.assertEqual(lux["ttl_menu"], {"rx": {"requires": [], "enabled": True}})
        self.assertEqual(catalog.ttl_controls("it32_wz"), {})
        for key in ("desc", "description", "help"):
            old = {"id": "old", "role": "trigger", "options": [{"id": "control", key: "说明"}]}
            row = catalog.describe(old)
            self.assertEqual(row["kind"], "trigger")
            self.assertEqual(row["options"][0]["description"], "说明")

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
                for k in ("role", "kind", "capabilities", "power"):
                    self.assertEqual(desk[k], row[k], (row["id"], k))
                for o, m in zip(desk["options"], row["options"], strict=True):
                    for k in ("id", "description", "default"):
                        self.assertEqual(o.get(k), m[k], (row["id"], k))


if __name__ == "__main__":
    unittest.main()
