"""Exercise the same option dictionaries as Studio. No image or USB required."""
from __future__ import annotations

import itertools
from pathlib import Path
import sys
import unittest

import common
import devices
from families import lighting

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flasher.auto_match import map_unified_options


class LightingOptions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = {did: devices.load(did).DEVICE for did in devices.DEVICE_IDS}

    def test_single_switch_and_builtin_defaults(self):
        for did, info in self.catalog.items():
            with self.subTest(device=did):
                options = info.get("options", ())
                defaults = common.normalize_options(info)
                self.assertNotIn("led_prog", defaults)
                if "led_flash_mode" in defaults:
                    self.assertIs(defaults["led_flash_mode"], True)
                controls = [o for o in options if o["id"] == "led_mgr"]
                self.assertLessEqual(len(controls), 1)
                if controls:
                    self.assertEqual(controls[0]["label"], "独立常亮灯管理")
                    self.assertIs(defaults["led_mgr"], False)
                    self.assertTrue(controls[0]["lighting_features"])
                for enabled in (False, True):
                    patch = map_unified_options(info, {"led_suite": enabled})
                    self.assertNotIn("led_flash_mode", patch)
                    self.assertNotIn("led_prog", patch)
                    if controls:
                        self.assertIs(patch["led_mgr"], enabled)
                    else:
                        self.assertNotIn("led_mgr", patch)
                self.assertNotIn("led_mgr", map_unified_options(info, {"touch_ui": True}))

    def test_group_and_protocol_independence(self):
        for did, info in self.catalog.items():
            defaults = common.normalize_options(info)
            if "led_mgr" not in defaults:
                continue
            axes = [k for k in ("group_controls", "tx_gr_scroll", "touch_ui", "native_ttl",
                                "canon_ttl", "led_flash_mode", "preset") if k in defaults]
            for values in itertools.product((False, True), repeat=len(axes)):
                with self.subTest(device=did, settings=values):
                    opts = dict(zip(axes, values))
                    off = common.normalize_options(info, opts)
                    on = common.normalize_options(info, {**opts, "led_mgr": True})
                    self.assertEqual(on, {**off, "led_mgr": True})

    def test_supported_lights_follow_descriptors(self):
        info = {"id": "example", "options": [lighting.option("control", "program"),
                {"id": "led_flash_mode", "type": "bool", "default": True}]}
        patch = map_unified_options(info, {"led_suite": True})
        self.assertEqual(patch, {"led_mgr": True})
        self.assertTrue(common.normalize_options(info, patch)["led_flash_mode"])
        with self.assertRaises(ValueError):
            lighting.option()

    def test_legacy_program_profiles(self):
        info = self.catalog["x3pros"]
        mixed = {"led_mgr": False, "led_prog": True}
        self.assertFalse(common.normalize_options(info, mixed)["led_mgr"])
        self.assertTrue(common.normalize_options(info, {"led_prog": "true"})["led_mgr"])
        self.assertTrue(common.normalize_options(info, {"led_mgr": True, "led_prog": False})["led_mgr"])
        self.assertEqual(mixed, {"led_mgr": False, "led_prog": True})
        with self.assertRaises(common.PatchError):
            common.normalize_options(info, {"led_prog": "unknown"})
        with self.assertRaises(common.PatchError):
            common.normalize_options(self.catalog["ad200proii_mask"], {"led_mgr": True})


if __name__ == "__main__":
    unittest.main()
