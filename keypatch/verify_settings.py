"""Image-free checks for edits, firmware-specific group boundaries and shutter history."""
from __future__ import annotations

import itertools
from pathlib import Path
import sys
import unittest

import devices
import feature_catalog as catalog
import feature_config
from verify_ttl_matrix import rows

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.sim import protocol
from studio.sim.firmware_store import FirmwareStore
from studio.sim.tier3_model import ProtocolModelNode


def node(did="x3pros", **kwargs):
    return ProtocolModelNode("fixture", did, FirmwareStore(), **kwargs)


def act(n, action, **kw):
    return n.perform_action(action, kw)["result"]


class Settings(unittest.TestCase):
    def test_partial_edits_are_atomic(self):
        n = node(options={"native_ttl": True, "tx_id": "2"})
        n.configure({"options": {"touch_ui": False}})
        self.assertEqual(n.options["tx_id"], "2")
        self.assertTrue(n.options["native_ttl"])
        self.assertEqual(n.tx_id, 2)
        before = n.snapshot()
        for invalid in ({"ttl_protocol": "bad"}, {"options": {"not_known": True}},
                        {"groups_state": {"Z": {"mode": "TTL"}}}, {"tx_id": 4},
                        {"options": {"native_ttl": "maybe"}}, {"sync_mode": "unknown"}):
            with self.assertRaises(ValueError):
                n.configure({"channel": 12, "label": "must not persist", **invalid})
            for field in ("label", "channel", "tx_id", "groups_state", "ttl_protocol"):
                self.assertEqual(n.snapshot()[field], before[field])

    def test_build_dependencies_are_previewed_and_can_be_cancelled(self):
        dev = devices.load("ad200proii_mask").DEVICE
        old = {"unlock_1024": False, "unlock_8192": False}
        result = feature_config.edit_options(dev, old, {"unlock_8192": True})
        self.assertTrue(result["after"]["unlock_1024"])
        self.assertEqual(result["dependencies"], {"unlock_1024": True})
        self.assertEqual(old, {"unlock_1024": False, "unlock_8192": False})
        self.assertTrue(feature_config.edit_options(dev, result["after"], {})["after"]["unlock_8192"])

    def test_old_group_list(self):
        for did, old in itertools.product(("it30pros", "v100s"), ("0", "456789", "ABF012379", "")):
            n = node(did, wireless_mode="TX")
            n.configure({"selected_groups": list(old)})
            before = n.snapshot()
            hidden = [g for g in old if g in "0456789"]
            archived = hidden if did == "it30pros" else []
            retained = hidden if did == "v100s" else []
            self.assertEqual(before["saved_groups"], list(old))
            preview = act(n, "preview_groups", groups=list("AC"))
            self.assertEqual(preview["retained"], retained)
            self.assertEqual(preview["archived"], archived)
            self.assertEqual(n.snapshot()["selected_groups"], before["selected_groups"])
            act(n, "cancel_groups")
            self.assertEqual(n.snapshot()["groups_state"], before["groups_state"])
            act(n, "preview_groups", groups=list("AC"))
            act(n, "confirm_groups")
            self.assertEqual(n.snapshot()["selected_groups"], list("AC") + retained)
            act(n, "preview_groups", groups=[])
            act(n, "reboot_node")
            with self.assertRaises(ValueError):
                act(n, "confirm_groups")
            self.assertEqual(n.snapshot()["saved_groups"], list("AC") + hidden)
            if archived:
                with self.assertRaises(ValueError):
                    act(n, "preview_groups", groups=[], remove_hidden=True)
            if retained:
                act(n, "preview_groups", groups=[], remove_hidden=retained[:1])
                self.assertEqual(act(n, "confirm_groups")["selected"], retained[1:])
            act(n, "preview_groups", groups=[], remove_hidden=bool(retained))
            act(n, "confirm_groups")
            self.assertFalse(n.snapshot()["selected_groups"])
            self.assertEqual(n.snapshot()["saved_groups"], archived)
            self.assertTrue(all(v["mode"] == "OFF" for v in n.groups_state.values()))

    def test_shoot_and_receiver_preferences(self):
        n = node("it30pros", wireless_mode="TX", tx_id=2, rf_id=23)
        for tx, rx in itertools.product(("standard", "linear"), ("auto", "standard")):
            n.configure({"ttl_protocol": tx, "ttl_receive": rx, "shoot_mode": "ALL"})
            act(n, "power_cycle")
            s = n.snapshot()
            self.assertEqual((s["ttl_protocol"], s["ttl_receive"], s["shoot_mode"]), (tx, rx, "ALL"))
            self.assertEqual((s["tx_id"], s["rf_id"]), (2, 23))
        n.configure({"single_contact": True})
        self.assertEqual(n.snapshot()["shoot_mode"], "ONE")
        with self.assertRaises(ValueError):
            n.configure({"groups_state": {"A": {"mode": "TTL"}}})
        with self.assertRaises(ValueError):
            act(n, "hss_fire")
        with self.assertRaises(ValueError):
            n.configure({"shoot_mode": "ALL"})
        self.assertFalse(n.meter.last)
        n.configure({"single_contact": False})
        act(n, "reset")
        self.assertEqual((n.ttl_protocol, n.ttl_receive), ("standard", "auto"))

    def test_controller_isolation_and_slot_capability(self):
        a = node("it30pros", wireless_mode="TX", rf_id=35, tx_id=1, key_enabled=False)
        b = node("x3pros", rf_id=35, tx_id=2, key_enabled=False)
        for n, power, mode in ((a, "1/32", "OFF"), (b, "1/8", "M")):
            n.configure({"shoot_mode": "ALL", "selected_groups": ["A", "B"],
                         "groups_state": {"A": {"mode": "M", "power": power},
                                          "B": {"mode": mode, "power": "1/2"}}})
        for n in (a, b, a, b):
            sent = [f["payload"].hex() for f in n.perform_action("shutter_fire")["tx_burst"]]
            self.assertEqual(sent, (["a90ab101", "a90abc32", "a90bbcff", "d5190000"] if n is a else
                                    ["a90ab101", "a90abc1e", "a90bb101", "a90bbc0a", "d5190000"]))
        self.assertEqual((a.tx_id, b.tx_id, a.rf_id, b.rf_id), (1, 2, 35, 35))
        r = node("it32r", wireless_mode="TX")
        r.configure({"mount": "S", "shoot_mode": "ALL"})
        for update in ({"tx_id": 1}, {"anti_replay": True}):
            with self.assertRaises(ValueError):
                r.configure(update)
        self.assertEqual(act(r, "sync_all_groups", include_off=True)["synced_groups"], list("ABCD"))
        wz = node("it32_wz", wireless_mode="TX")
        wz.configure({"mount": "S", "shoot_mode": "ALL"})
        self.assertEqual(act(wz, "sync_all_groups", include_off=True)["synced_groups"], list("ABC"))

    def test_disabled_build_and_old_options(self):
        n = node("x3pros", options={"led_prog": True})
        n.configure({"options": {"touch_ui": False}})
        self.assertIs(n.options["led_mgr"], True)
        self.assertNotIn("led_prog", n.options)
        with self.assertRaises(ValueError):
            n.configure({"ttl_protocol": "linear"})
        n.configure({"options": {"touch_ui": True}, "ttl_protocol": "linear"})
        n.configure({"options": {"native_ttl": False}})
        self.assertEqual(n.snapshot()["active_ttl_protocol"], "standard")
        self.assertEqual(n.ttl_protocol, "linear")
        n.configure({"options": {"native_ttl": True}})
        self.assertEqual(n.snapshot()["active_ttl_protocol"], "linear")

    def test_group_limits(self):
        for did, selectable in (("x3pron", "ABC"), ("x3s", "ABCDE"), ("x3pros", "ABCDE"),
                                ("it30pros", "ABCDE"), ("x3n", "ABC")):
            n = node(did, wireless_mode="TX")
            self.assertEqual(n.snapshot()["ttl_limits"]["selectable"], selectable)
        n = node("x3n")
        with self.assertRaises(ValueError):
            act(n, "set_group_mode", group="E", mode="TTL")
        n.configure({"ttl_protocol": "linear"})
        act(n, "set_group_mode", group="E", mode="TTL")
        n.configure({"three_group_limit": True})
        self.assertEqual(n.snapshot()["ttl_limits"]["selectable"], "ABC")
        self.assertEqual(n.groups_state["E"]["mode"], "TTL")
        act(n, "shutter_fire", meter_ev={"E": -2})
        self.assertFalse(n.meter.last)

    def test_x5_selection_and_detach(self):
        for did in ("it32", "it32r", "it32_wz"):
            n = node(did, wireless_mode="TX")
            self.assertIsNone(n.snapshot()["ttl_limits"])
            for component in n.profile["identity"]["components"]:
                n.configure({"x5_sha256": component["sha256"], "sync_mode": "FRONT"})
                self.assertEqual(n.snapshot()["ttl_limits"]["component"], component["id"])
                self.assertEqual(n.snapshot()["ttl_limits"]["selectable"],
                                 "ABCD" if component["mount"] == "C" else "A")
                n.configure({"sync_mode": "HSS"})
                self.assertEqual(n.snapshot()["ttl_limits"]["selectable"],
                                 "ABC" if component["mount"] == "C" else "A")
                n.configure({"x5_sha256": None, "mount": component["mount"]})
                self.assertIsNone(n.snapshot()["ttl_limits"]["component"])
            with self.assertRaises(ValueError):
                n.configure({"x5_sha256": "C"})

    def test_manual_bounds_preserve_group_switches(self):
        n = node()
        n.configure({"groups_state": {"A": {"mode": "M", "power": "1/1024"},
                                      "B": {"mode": "M", "power": "1.1/1"},
                                      "C": {"mode": "OFF"}}})
        out = n.perform_action("set_power_bounds", {"min_power": "1/256", "max_power": "1/1"})
        self.assertFalse(out["tx_burst"])
        self.assertEqual([n.groups_state[g]["mode"] for g in "ABC"], ["M", "M", "OFF"])
        self.assertEqual([n.groups_state[g]["power"] for g in "AB"], ["1/256", "1/1"])
        self.assertEqual(n.snapshot()["power"], "1/256")
        with self.assertRaises(ValueError):
            act(n, "set_power_bounds", min_power="1/1", max_power="1/4")
        self.assertFalse(n.perform_action("shutter_fire", {"ready": False})["tx_burst"])
        sent = {f["payload"].hex() for f in n.perform_action("shutter_fire")["tx_burst"]}
        self.assertEqual(sent, {"a90ab101", "a90abc50", "a90bb101", "a90bbc00", "d5190000"})
        self.assertTrue(all(f["payload"][0] == 213 for f in n.perform_action("shutter_fire")["tx_burst"]))


class RegisteredTargets(unittest.TestCase):
    def test_current_shot_at_every_effective_group(self):
        profiles = rows()
        for did in sorted(catalog.TX):
            n = node(did, wireless_mode="TX", key_enabled=False)
            for row in (r for r in profiles if r["device"] == did):
                cfg = {"shoot_mode": "ALL", "groups_state": {g: {"mode": "OFF"} for g in "ABCDE"}}
                if did in catalog.X5:
                    if row["component"] == "主机":
                        cfg["mount"] = row["mount"]
                    else:
                        cfg["x5_sha256"] = row["component_sha256"]
                for proto, sync in itertools.product(("standard", "linear"), ("FRONT", "HSS")):
                    with self.subTest(did=did, mount=row["mount"], part=row["component"], protocol=proto, sync=sync):
                        n.configure({**cfg, "ttl_protocol": proto, "sync_mode": sync})
                        for g in n.snapshot()["ttl_limits"]["effective"]:
                            act(n, "set_group_mode", group=g, mode="TTL")
                            seq = act(n, "prepare_exposure", meter_ev={g: -5})["sequence"]
                            self.assertEqual(act(n, "shutter_fire", sequence=seq)["metered"], [g])
                            self.assertFalse(n.perform_action("shutter_fire", {"sequence": seq})["tx_burst"])
                            converted = act(n, "tcm_convert", group=g)["converted"]
                            self.assertEqual([(r["group"], r["power"]) for r in converted], [(g, "1/32")])
                            act(n, "set_group_mode", group=g, mode="OFF")

    def test_receiver_windows_against_address_inventory(self):
        cases = ((["e580", "b931"], [229, 128]), (["b931", "e580"], [229, 128]),
                 (["b931"], [185, 49]), ([], None))
        inventory = {r["device"]: r["rx_ttl"].split()[0] for r in rows() if r["component"] == "主机"}
        for did in sorted(catalog.RX):
            n = node(did, wireless_mode="RX")
            valid = {"A–C": "ABC", "A–E": "ABCDE", "A–F/0–9": "ABCDEF0123456789"}[inventory[did]]
            for group in "ABCDEF0123456789":
                with self.subTest(did=did, group=group):
                    n.configure({"group": group})
                    for codes, expected in cases:
                        frames = [f"a9{int(group, 16):02x}{code}" for code in codes]
                        selected = act(n, "receive_preparation", frames=frames)["measurement"]
                        self.assertEqual(selected, expected if group in valid else None)


class Exposure(unittest.TestCase):
    def test_finish_only_current_main(self):
        n = node()
        act(n, "set_group_mode", group="A", mode="TTL")
        act(n, "shutter_fire", meter_ev={"A": -5})
        first = act(n, "prepare_exposure", meter_ev={"A": -4})["sequence"]
        second = act(n, "prepare_exposure", meter_ev={"A": -2})["sequence"]
        self.assertFalse(n.perform_action("shutter_fire", {"sequence": first})["tx_burst"])
        act(n, "cancel_exposure", sequence=second)
        self.assertFalse(n.perform_action("shutter_fire", {"sequence": second})["tx_burst"])
        act(n, "preflash", meter_ev={"A": -1})
        act(n, "test_fire", meter_ev={"A": -1})
        self.assertEqual(act(n, "tcm_convert", group="A")["converted"][0]["power"], "1/32")

    def test_sync_context_including_empty_shots(self):
        n = node()
        for groups in ({}, {"A": -3}):
            if groups:
                act(n, "set_group_mode", group="A", mode="TTL")
            seq = act(n, "prepare_exposure", meter_ev=groups)["sequence"]
            self.assertFalse(n.perform_action("hss_fire", {"sequence": seq})["tx_burst"])
            self.assertFalse(n.meter.last)
            self.assertIsNone(n.meter.pending)

    def test_no_snapshots_for_unfired_groups(self):
        n = node()
        n.configure({"groups_state": {g: {"mode": "TTL"} for g in "AB"}})
        act(n, "shutter_fire", meter_ev={"A": -2, "B": -5}, fired=["B"])
        self.assertEqual(set(n.meter.last), {"B"})
        out = n.perform_action("shutter_fire", {"meter_ev": {"B": -1}, "ready": False})
        self.assertFalse(out["tx_burst"])
        n.configure({"groups_state": {"B": {"zoom": 35}}})
        self.assertEqual(n.meter.last["B"].command.manual(), 50)
        n.configure({"channel": 19})
        self.assertFalse(n.meter.last)

    def test_same_frame_and_next_frame(self):
        n = node("ad200proii_mask", group="A")
        both = ["a90ae580", "a950e501", "a90ab930", "a90be581", "a90ae607"]
        for frames in (both, list(reversed(both))):
            self.assertEqual(act(n, "receive_preparation", frames=frames)["measurement"], [0xE5, 128])
        self.assertEqual(act(n, "receive_preparation", frames=["a90ab931"])["measurement"], [0xB9, 49])
        self.assertIsNone(act(n, "receive_preparation", frames=[])["measurement"])
        n.configure({"ttl_receive": "standard"})
        self.assertEqual(act(n, "receive_preparation", frames=both)["measurement"], [0xB9, 48])

    def test_received_power_is_version_specific(self):
        def send(n, command):
            n.on_rf_receive({"decoded": protocol.decode_frame(command), "payload_hex": command,
                             "tx_label": "fixture", "sync_hex": "", "seq": 1})

        for did in ("v1s", "v480s", "v100s"):
            n = node(did, options={} if did == "v100s" else {"overdrive_11": False})
            send(n, "a90abcfe")
            if did == "v1s":
                self.assertEqual((n.mode, n.power_tenths), ("M", 90))
            else:
                self.assertEqual(n.mode, "OFF")
            send(n, "a90abcff")
            send(n, "a90abcfe")
            send(n, "a90abc01")
            self.assertEqual(n.mode, "OFF")
            send(n, "a90ab101")
            send(n, "a90abc82")
            self.assertEqual(n.mode, "M" if did == "v1s" else "OFF")

    def test_receive_group_and_build_restrictions(self):
        for did in ("v860iin_g3", "v100s", "it30pros", "tt350s", "ad200proii_mask"):
            n = node(did, group="F")
            m = act(n, "receive_preparation", frames=["a90fe580", "a90fb930"])["measurement"]
            self.assertEqual(m, [229, 128] if did in ("tt350s", "ad200proii_mask") else None)
        n = node("tt350s", options={"native_ttl": False})
        for fw in ("patched", "original"):
            n.configure({"firmware_mode": fw})
            self.assertEqual(act(n, "receive_preparation", frames=["a90ae580", "a90ab930"])["measurement"],
                             [185, 48])

    def test_sources_under_partial_group_masks(self):
        for did, protocol, sync in itertools.product(("x3pros", "v100s"), ("standard", "linear"), ("FRONT", "HSS")):
            n = node(did, wireless_mode="TX")
            n.configure({"ttl_protocol": protocol, "sync_mode": sync})
            for modes in itertools.product(("TTL", "M", "OFF"), repeat=3):
                groups = dict(zip("ABC", modes))
                groups.update(D="TTL", E="TTL")
                n.configure({"groups_state": {g: {"mode": m, "ttl_comp": int(g == "D")}
                                               for g, m in groups.items()}})
                act(n, "shutter_fire", input_ev={"MI[9]": -4, "A": -3, "B": -5, "C": -6})
                free = [g for m in ("OFF", "M") for g in "ABC" if groups[g] == m]
                want = ["MI[9]"] * 2 if did == "x3pros" else [
                    free[i] if i < len(free) else "AB"[i] for i in (0, 1)]
                self.assertEqual([n.meter.last[g].command.source for g in "DE"], want)
                self.assertEqual([n.meter.last[g].command.compensation for g in "DE"], [1, 0])

    def test_pending_changes_and_unsupported_presets(self):
        n = node("it30pros", wireless_mode="TX")
        n.configure({"groups_state": {g: {"mode": "TTL"} for g in "ABC"}})
        with self.assertRaises(ValueError):
            act(n, "set_group_mode", group="E", mode="TTL")
        n.configure({"groups_state": {"E": {"mode": "TTL"}, "B": {"mode": "M"}}})
        seq = act(n, "prepare_exposure", meter_ev={"E": -2})["sequence"]
        act(n, "set_tx_id", tx_id=2)
        self.assertFalse(n.perform_action("shutter_fire", {"sequence": seq})["tx_burst"])
        n.configure({"groups_state": {g: {"mode": "M"} for g in "ACE"}, "single_contact": True})
        before = n.snapshot()
        with self.assertRaises(ValueError):
            n.configure({"groups_state": {"A": {"power": "1/2"}, "B": {"mode": "TTL"}}})
        self.assertEqual(n.snapshot()["groups_state"], before["groups_state"])
        for cmd in ("preflash", "hss_fire", "multi_fire", "touch_cycle_mode"):
            with self.assertRaises(ValueError):
                act(n, cmd)
        self.assertFalse(n.perform_action("shutter_fire", {"ready": False})["tx_burst"])
        self.assertEqual(act(n, "shutter_fire")["payload_hex"], "D5190000")

    def test_input_mapping_and_compensation(self):
        for did in ("x3pros", "v100s", "v100n"):
            n = node(did, wireless_mode="TX")
            n.configure({"groups_state": {g: {"mode": "TTL", "ttl_comp": 1 if g == "D" else 0}
                                           for g in "ABCDE"}})
            levels = {"MI[9]": -4, "A": -3, "B": -5, "C": -6, "D": -7}
            act(n, "shutter_fire", input_ev=levels)
            self.assertEqual([n.meter.last[g].command.manual() for g in "DE"],
                             {"x3pros": [30, 40], "v100s": [20, 50], "v100n": [60, 50]}[did])
        n = node("x3pros")
        n.configure({"ttl_protocol": "linear", "groups_state": {"A": {"mode": "TTL", "ttl_comp": 1}}})
        act(n, "shutter_fire", meter_ev={"A": -1}, e5={"A": 152})
        self.assertEqual(act(n, "tcm_convert", group="A")["converted"][0]["power"], "1/32")


if __name__ == "__main__":
    unittest.main()
