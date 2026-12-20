"""End-to-end CLI update tests. All inputs are synthetic and USB is in memory."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts import ai_studio as cli
from scripts import ai_update as update
from studio import server
from flasher import engine, usb_transport
from flasher.tests.test_flasher import MockG3HidDevice
from flasher.usb_transport import DeviceInfo
import openflash_update as updater


def digest(data):
    return hashlib.sha256(data).hexdigest()


def target(path="usb:1", serial="unit-1", *, v2=False, hw=""):
    return DeviceInfo("mock", "G3", 0x0483, 0x572B, "mock", path, "test",
                      serial_number=serial, g3_v2=v2, g3_device_id=hw)


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name)
        self.work = root / "work/ai-studio"
        self.work.mkdir(parents=True)
        self.stub(cli, "ROOT", root)
        self.stub(cli, "WORK", self.work)
        self.desktop = root / "desktop"
        self.stub(cli, "desktop_data", return_value=self.desktop)
        self.stub(server, "DEFAULT_BUILDS_DIR", str(root / "studio/builds"))
        self.stub(server, "REPO", str(root))
        self.profile = root / "old settings.json"
        self.profile.write_text(json.dumps({"key": "6B21", "ar_secret": "PRIVATE_TEST_VALUE"}))
        self.rows = []
        self.inputs = {}
        # Filename collisions are intentional. No vendor firmware is required.
        for device in ("ad200", "ad200a", "ad200proii_mask", "x2ts_v1", "x2ts",
                       "x2tc_z01", "x2tc_v1", "x2tc", "x2tn", "x2tn_z01", "x2tf"):
            info = server._load_device(device).DEVICE
            data = device.encode().ljust(1400, b"\x11")
            self.inputs[device] = data
            file = root / device / "input.bin"
            file.parent.mkdir()
            file.write_bytes(data)
            self.rows.append({"model": info["model"], "id": device, "options": info["options"],
                              "original_sha256": digest(data), "container_builtin": device == "x2tc",
                              "firmware": {"path": str(file.relative_to(root)), "present": True,
                                           "matches": True, "fetchable": True}})

        self.stub(server, "_device_rows", lambda: self.rows)
        self.stub(server, "api_generate", self.generate)
        self.transport = MockG3HidDevice()
        self.device = target()
        self.scan = self.stub(usb_transport, "scan_devices", return_value=[self.device])
        self.opened = self.stub(engine, "open_device_transport", return_value=self.transport)
        self.stub(engine, "scan_devices", side_effect=AssertionError("unexpected hardware scan"))
        self.stub(usb_transport, "open_device_transport", side_effect=AssertionError("unexpected USB access"))
        self.stub(server.fw_fetcher, "fetch_one", side_effect=AssertionError("unexpected network"))
        self.payloads = []
        self.parser = cli.parser()

    def stub(self, obj, name, *args, **kwargs):
        p = patch.object(obj, name, *args, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def generate(self, payload, dest):
        self.payloads.append(payload)
        self.assertTrue(payload["verify"])
        self.assertFalse(payload["auto_fetch"])
        root = Path(dest) / "internal"
        root.mkdir()
        files = []
        (root / "manifest.json").write_text(json.dumps(payload))
        with zipfile.ZipFile(root / "all.zip", "w") as z:
            for d in payload["devices"]:
                fn = f"{d}_key{payload['key']}.bin"
                out = b"modified" + self.inputs[d]
                (root / fn).write_bytes(out)
                z.writestr(fn, out)
                files.append({"device": d, "filename": fn, "sha256": digest(out),
                              "verify_results": [{"ok": True}]})
        return {"id": root.name, "files": files}

    def prepare(self, device="AD200 Pro", *extra):
        return self.build(device, "--profile", str(self.profile), "--trial", *extra)

    def build(self, *args):
        result = cli.prepare(server, self.rows, self.parser.parse_args(["update", *args]), "source")
        self.assertFalse(result["completed"])
        self.assertFalse(result["flashed"])
        self.assertTrue(result["verified"])
        self.assertPrivate(result)
        return result

    def assertPrivate(self, result):
        text = json.dumps(result)
        for value in ("6B21", "PRIVATE_TEST_VALUE", "unit-1", "old settings.json", str(self.root)):
            self.assertNotIn(value, text)

    def act(self, *args):
        a = self.parser.parse_args(list(args))
        if a.command in ("progress", "feedback", "history"):
            result = cli.local_action(a)
        else:
            result = update.Session(self.work, a.job).transfer(
                self.rows, self.root, restore=a.command == "restore", confirm=a.confirm)
        self.assertPrivate(result)
        return result

    def fails(self, code, method, *args):
        with self.assertRaises(cli.Halt) as caught:
            method(*args)
        self.assertEqual(caught.exception.result["error"], code)
        self.assertPrivate(caught.exception.result)
        return caught.exception.result

    def write(self, job, device, command="flash"):
        preview = self.act(command, job)
        self.assertEqual(preview["stage"], "preview")
        self.assertFalse(preview["flashed"])
        self.assertEqual(preview["next"], f"{command} {job} --confirm {device}")
        return self.act(*preview["next"].split())

    def test_find_and_prepare_have_no_usb_side_effects(self):
        for query, want in (("AD200 Pro", ["ad200", "ad200a"]), ("AD200 Pro 一代", ["ad200", "ad200a"]),
                            ("X2T-C", ["x2tc_v1", "x2tc_z01"]), ("X2T-S", ["x2ts_v1", "x2ts"]),
                            ("X2T-N", ["x2tn", "x2tn_z01"])):
            found = cli.find(self.rows, query)
            self.assertTrue(found["needs_confirmation"])
            self.assertEqual(found["trial_order"], want)
            self.fails("unknown_device", cli.resolve, self.rows, query)
            result = self.prepare(query)
            self.assertEqual(result["devices"], want)
            self.assertTrue(all((self.root / p).is_file() for p in result["recovery"]))
            self.assertTrue((self.root / result["zip"]).is_file())
            self.assertEqual(self.prepare(want[1])["devices"], want[::-1])
        self.scan.assert_not_called()
        self.opened.assert_not_called()

    def test_only_known_sibling_boards(self):
        for name in ("x2tc", "X2T-C Z02", "X2T-F", "AD200 Pro II"):
            self.fails("not_trial_pair", self.prepare, name)
        self.fails("unknown_device", self.prepare, "X2T")
        self.assertEqual(self.payloads, [])

    def test_one_profile_for_both_and_local_overrides(self):
        self.profile.write_text(json.dumps({"key": "6B21", "ar_secret": "PRIVATE_TEST_VALUE",
                                           "options": {"ad200a": {"unlock_8192": True},
                                                       "x2ts": {"tx_id": "2"}}}))
        result = self.prepare("AD200 Pro", "--set", "ui_redesign=false")
        self.assertEqual(self.payloads[-1]["ar_secret"], "PRIVATE_TEST_VALUE")
        for d in result["devices"]:
            self.assertTrue(result["options"][d]["unlock_8192"])
            self.assertFalse(result["options"][d]["ui_redesign"])
        self.fails("invalid_option", self.prepare, "X2T-S", "--set", "tx_id=9")
        self.fails("invalid_option", self.prepare, "AD200 Pro", "--set", "force=true")
        self.fails("invalid_option", self.prepare, "X2T-S", "--set", "tx_id=1", "--set", "tx_id=2")
        self.assertEqual(len(self.payloads), 1)

    def test_presets_and_studio_manifests(self):
        preset = {"id": "pair1", "name": "saved", "key": "6B21", "ar_secret": "PRIVATE_TEST_VALUE"}
        with patch.object(server, "api_list_key_presets", return_value={"presets": [preset]}):
            self.build("ad200", "--preset", "saved")
            self.assertEqual(self.payloads[-1]["ar_secret"], preset["ar_secret"])
            self.fails("preset_not_unique", self.build, "ad200", "--preset", "unknown")
        manifest = {"key": {"hex": "0x6B21"}, "files": [{"device": "ad200"}],
                    "options": {"ad200": {"ui_redesign": False}}, "ar_security": {"level": "legacy16"}}
        self.profile.write_text(json.dumps(manifest))
        self.assertFalse(self.prepare()["options"]["ad200a"]["ui_redesign"])
        other = self.build("ad200a", "--profile", str(self.profile))
        self.assertEqual(other["devices"], ["ad200a"])
        self.assertFalse(other["options"]["ad200a"]["ui_redesign"])
        self.fails("profile_device_mismatch", self.prepare, "X2T-S")
        manifest["ar_security"]["level"] = "passphrase"
        self.profile.write_text(json.dumps(manifest))
        self.fails("ar_profile_required", self.prepare)

    def test_no_guess_or_new_pair_on_missing_settings(self):
        with patch.object(server.common, "random_key") as new:
            self.fails("profile_required", self.build, "ad200")
            self.fails("profile_required", self.build, "ad200", "--profile", "missing.json")
            self.profile.write_text('{"key":"6B21","key":"1234"}')
            self.fails("invalid_profile", self.prepare)
            new.assert_not_called()
        self.scan.assert_not_called()

    def test_history_can_reuse_studio_build_without_printing_manifest_or_path(self):
        folder = self.root / "studio/builds/key_6B21_test"
        folder.mkdir(parents=True)
        file = folder / "manifest.json"
        manifest = {"key": {"hex": "0x6B21"}, "files": [{"device": "ad200"}],
                    "ar_security": {"level": "legacy16"}, "options": {"ad200": {"unlock_8192": True}}}
        file.write_text(json.dumps(manifest))
        entry, = self.act("history")["builds"]
        self.assertFalse(entry["needs_profile"])
        self.assertEqual(entry["devices"], ["ad200"])
        result = self.build("AD200 Pro", "--saved", entry["saved"], "--trial")
        self.assertTrue(result["options"]["ad200a"]["unlock_8192"])
        self.assertEqual(self.payloads[-1]["key"], "6B21")
        manifest["ar_security"]["level"] = "passphrase"
        file.write_text(json.dumps(manifest))
        self.fails("profile_required", self.build, "ad200", "--saved", entry["saved"])
        entry, = self.act("history")["builds"]
        self.assertTrue(entry["needs_profile"])
        self.fails("ar_profile_required", self.build, "ad200", "--saved", entry["saved"])
        self.scan.assert_not_called()

    def test_two_same_name_sources_matched_by_content_in_reverse_order(self):
        for row in self.rows:
            if row["id"] in ("x2ts", "x2ts_v1"):
                row["firmware"].update(present=False, matches=False)

        def receive(device, data):
            self.assertEqual(data, self.inputs[device])
            row = next(r for r in self.rows if r["id"] == device)
            row["firmware"].update(present=True, matches=True)

        a, b = (str(self.root / d / "input.bin") for d in ("x2ts", "x2ts_v1"))
        with patch.object(server, "api_upload", side_effect=receive) as upload:
            self.fails("duplicate_source", self.prepare, "X2T-S", "--source", a, "--source", a)
            upload.assert_not_called()
            result = self.prepare("X2T-S", "--offline", "--source", a, "--source", b)
            self.assertEqual(upload.call_count, 2)
            self.assertEqual(result["devices"], ["x2ts_v1", "x2ts"])

    def test_offline_desktop_record_and_stock_cache_without_setup_or_usb(self):
        folder = self.desktop / "builds/key_6B21"
        folder.mkdir(parents=True)
        (folder / "manifest.json").write_text(json.dumps({
            "key": {"hex": "0x6B21"}, "files": [{"device": "ad200"}], "ar_security": {"level": "legacy16"},
        }))
        self.work.rmdir()
        with patch.object(cli, "install", side_effect=AssertionError("unexpected install")):
            history = cli.execute(self.parser.parse_args(["history"]))
        self.assertPrivate(history)
        self.work.mkdir()
        record, = history["builds"]
        row = self.rows[0]
        rel = "devices/ad200/firmware/input.bin"
        for root in (self.root, self.desktop):
            file = root / rel
            file.parent.mkdir(parents=True)
            file.write_bytes(self.inputs["ad200"])
        row["firmware"].update(path=rel, matches=False, present=False)
        with patch.object(server, "api_upload", side_effect=lambda d, b: row["firmware"].update(
                present=True, matches=True)) as upload:
            self.build("ad200", "--offline", "--saved", record["saved"])
        upload.assert_called_once_with("ad200", self.inputs["ad200"])
        self.scan.assert_not_called()

    def test_bad_content_cache_or_update_refuses_activation(self):
        cache = self.root / "openflash/content"
        cache.mkdir(parents=True)
        pointer = cache / "current.json"
        for value in ("{", '{"version":"../bad"}', '{"version":"missing"}'):
            pointer.write_text(value)
            self.fails("invalid_update", cli.activate_rules, updater)
        with patch.object(updater, "check_updates", return_value={"ok": False}), \
                patch.object(updater, "install_content_pack") as install:
            self.fails("update_check_failed", cli.sync_rules, updater)
            install.assert_not_called()
        self.scan.assert_not_called()

    def test_checksum_identifies_file_not_board(self):
        self.assertEqual(cli.identify(self.rows, self.inputs["x2ts"]), ["x2ts"])
        self.fails("input_rejected", cli.identify, self.rows, b"other")
        self.fails("input_rejected", self.prepare, "X2T-S", "--source", str(self.root / "x2tn/input.bin"))
        self.fails("input_rejected", self.prepare, "X2T-S", "--source", str(self.profile))
        self.scan.assert_not_called()

    def test_offline_missing_or_invalid_inputs_do_not_trigger_generation(self):
        self.rows[1]["firmware"].update(present=False, matches=False)
        self.fails("missing", self.prepare, "AD200 Pro", "--offline")
        self.rows[1]["firmware"].update(present=True)
        self.fails("mismatch", self.prepare)
        self.assertFalse(self.payloads)
        self.opened.assert_not_called()

    def test_authorization_is_specific_and_preview_expires(self):
        job = self.prepare()["job"]
        self.fails("check_required", self.act, "flash", job, "--confirm", "ad200")
        self.act("flash", job)
        self.fails("wrong_confirmation", self.act, "flash", job, "--confirm", "ad200a")
        self.act("flash", job)
        with patch.object(update.time, "time", return_value=1e12):
            self.fails("check_required", self.act, "flash", job, "--confirm", "ad200")
        self.fails("invalid_arguments", self.parser.parse_args, ["flash", job, "--force"])
        self.fails("invalid_job", self.act, "flash", "../../tmp")
        self.opened.assert_not_called()

    def test_missing_device_clears_preview_even_if_it_returns_to_same_port(self):
        job = self.prepare()["job"]
        self.act("flash", job)
        self.scan.return_value = []
        self.fails("usb_missing", self.act, "flash", job, "--confirm", "ad200")
        self.scan.return_value = [target()]
        self.fails("check_required", self.act, "flash", job, "--confirm", "ad200")
        self.opened.assert_not_called()

    def test_cannot_skip_first_attempt_or_mix_job_states(self):
        job = self.prepare()["job"]
        first = update.Session(self.work, job)
        other = update.Session(self.work, self.prepare("X2T-S")["job"])
        state = first.path / "state.json"
        update.save(state, other.state)
        self.fails("artifact_changed", self.act, "flash", job)
        update.save(state, dict(first.state, index=1, stage="alternate_ready"))
        self.fails("artifact_changed", self.act, "flash", job)
        self.scan.assert_not_called()

    def test_changed_disconnected_multiple_and_conflicting_devices(self):
        job = self.prepare()["job"]
        self.act("flash", job)
        self.scan.return_value = [target("usb:2")]
        self.fails("device_changed", self.act, "flash", job, "--confirm", "ad200")
        self.scan.return_value = []
        self.fails("usb_missing", self.act, "flash", job)
        self.scan.return_value = [target(), target("usb:2")]
        self.fails("usb_multiple", self.act, "flash", job)
        for candidate in (target(v2=True, hw="X2TC_Z02"), target(v2=True)):
            self.scan.return_value = [candidate]
            self.fails("incompatible", self.act, "flash", job)
        self.device.driver_status = "error"
        self.scan.return_value = [self.device]
        self.fails("usb_unavailable", self.act, "flash", job)
        self.opened.assert_not_called()

    def test_recheck_inputs_before_transfer(self):
        for what in ("plan", "stock", "zip"):
            result = self.prepare()
            job = result["job"]
            self.act("flash", job)
            file = {"plan": update.Session(self.work, job).path / "plan.json", "stock": self.root / result["recovery"][0],
                    "zip": self.root / result["zip"]}[what]
            file.write_bytes(b"changed")
            self.fails("artifact_changed", self.act, "flash", job, "--confirm", "ad200")
        self.opened.assert_not_called()

    def test_conflicting_handshake_does_not_erase_or_select_sibling(self):
        job = self.prepare()["job"]
        other = MockG3HidDevice(v2_mode=True, device_id="X2TC_Z02")
        self.opened.return_value = other
        self.fails("transfer_failed", self.write, job, "ad200")
        self.assertFalse(other.prepared)
        status = self.act("progress", job)
        self.assertEqual(status["stage"], "transfer_error")
        self.assertNotIn("next", status)
        self.fails("no_pending_check", self.act, "feedback", job, "abnormal")
        self.fails("wrong_stage", self.act, "flash", job)

    def test_transfer_exception_and_short_transfer_do_not_try_second(self):
        for effect in (OSError("PRIVATE_TEST_VALUE"), {"dry_run": False, "bytes_written": 5}):
            job = self.prepare()["job"]
            self.act("flash", job)
            with patch.object(engine, "flash_firmware", side_effect=[effect]) as flash:
                self.fails("transfer_failed", self.act, "flash", job, "--confirm", "ad200")
                flash.assert_called_once()
            self.fails("no_pending_check", self.act, "feedback", job, "abnormal")
            self.assertEqual(self.act("progress", job)["device"], "ad200")

    def test_second_only_after_physical_failure_and_reuse_successful_branch(self):
        job = self.prepare("X2T-S", "--set", "min_power=8192")["job"]
        self.fails("no_pending_check", self.act, "feedback", job, "abnormal")
        first = self.write(job, "x2ts_v1")
        self.assertFalse(first["completed"])
        self.assertEqual(first["attempts"][0]["verification"], "ack")
        self.assertEqual(first["stage"], "awaiting_check")
        self.fails("wrong_stage", self.act, "flash", job)
        self.fails("previous_not_confirmed", self.build, "--reuse", job)
        self.assertEqual(self.opened.call_count, 1)
        change = self.act("feedback", job, "abnormal")
        self.assertEqual(change["device"], "x2ts")
        self.assertEqual(self.opened.call_count, 1)
        self.scan.return_value = [target(serial="different")]
        self.fails("device_changed", self.act, "flash", job)
        self.scan.return_value = [target("usb:2")]
        self.opened.return_value = MockG3HidDevice()
        second = self.write(job, "x2ts")
        self.assertFalse(second["completed"])
        done = self.act("feedback", job, "ok")
        self.assertEqual([r["feedback"] for r in done["attempts"]], ["abnormal", "ok"])
        self.assertTrue(done["completed"])
        self.assertEqual(self.act("history")["jobs"][0]["stage"], "working")
        again = self.build("--reuse", job)
        self.assertEqual(again["devices"], ["x2ts"])
        named = self.build("X2T-S", "--reuse", job)
        self.assertEqual(named["devices"], ["x2ts"])
        self.assertEqual(named["options"], again["options"])
        self.fails("profile_device_mismatch", self.build, "X2T-S 标准版", "--reuse", job)
        self.fails("profile_device_mismatch", self.build, "x2ts_v1", "--reuse", job)
        self.fails("profile_device_mismatch", self.build, "X2T-N", "--reuse", job)
        self.assertEqual(again["options"]["x2ts"]["min_power"], "8192")
        self.scan.return_value = [target(serial="different")]
        self.fails("device_changed", self.act, "flash", again["job"])
        self.profile.write_text('{"key":"1234"}')
        self.fails("profile_changed", self.build, "--reuse", job)

    def test_named_reuse_resolves_a_confirmed_board_without_trial(self):
        result = self.prepare("AD200 Pro", "--set", "unlock_8192=true")
        job = result["job"]
        self.write(job, "ad200")
        self.act("feedback", job, "abnormal")
        self.fails("previous_not_confirmed", self.build, "AD200 Pro", "--reuse", job)
        self.opened.return_value = MockG3HidDevice()
        self.write(job, "ad200a")
        self.act("feedback", job, "ok")
        for label in ("AD200 Pro", "AD200 Pro 一代", "AD200 Pro Ver.A"):
            reused = self.build(label, "--reuse", job, "--set", "unlock_8192=true")
            self.assertEqual(reused["devices"], ["ad200a"])
            self.assertFalse(reused["trial"])
            self.assertTrue(reused["options"]["ad200a"]["unlock_8192"])
        for other in ("ad200", "AD200 Pro 标准版", "AD200 Pro II", "X2T-C"):
            self.fails("profile_device_mismatch", self.build, other, "--reuse", job)
        self.fails("unknown_device", self.build, "AD200 Pro", "--profile", str(self.profile))

    def test_first_success_and_new_pair_persist(self):
        result = self.build("AD200 Pro", "--trial", "--new-pair")
        job = result["job"]
        self.assertTrue((self.root / result["pairing"]).is_file())
        self.write(job, "ad200")
        self.act("feedback", job, "ok")
        self.fails("wrong_stage", self.act, "flash", job)
        self.fails("no_pending_check", self.act, "feedback", job, "abnormal")
        self.build("--reuse", job)
        self.assertEqual(self.payloads[0]["key"], self.payloads[1]["key"])
        self.assertEqual(self.opened.call_count, 1)

    def test_both_fail_then_explicit_stock_recovery(self):
        job = self.prepare()["job"]
        self.write(job, "ad200")
        self.act("feedback", job, "abnormal")
        self.opened.return_value = MockG3HidDevice()
        self.write(job, "ad200a")
        self.assertEqual(self.act("feedback", job, "abnormal")["stage"], "needs_recovery")
        self.fails("wrong_stage", self.act, "flash", job)
        self.fails("check_required", self.act, "restore", job, "--confirm", "ad200a")
        transport = MockG3HidDevice()
        self.opened.return_value = transport
        result = self.write(job, "ad200a", "restore")
        self.assertFalse(result["completed"])
        self.assertEqual(result["stage"], "restored")
        data = self.inputs["ad200a"]
        self.assertEqual(transport.reconstructed_flash(len(data)), data)
        self.fails("wrong_stage", self.act, "restore", job)

    def test_recovery_before_second_write_targets_first_attempt(self):
        job = self.prepare("ad200a")["job"]
        self.write(job, "ad200a")
        self.act("feedback", job, "abnormal")
        preview = self.act("restore", job)
        self.assertEqual(preview["device"], "ad200a")
        self.assertEqual(self.act("progress", job)["device"], "ad200")
        self.fails("check_required", self.act, "flash", job, "--confirm", "ad200")
        self.opened.return_value = MockG3HidDevice()
        result = self.write(job, "ad200a", "restore")
        self.assertEqual(result["stage"], "restored")
        self.assertEqual(result["device"], "ad200a")
        self.assertEqual(self.act("progress", job)["device"], "ad200a")

    def test_lock_excludes_other_cli_processes(self):
        with update.exclusive(self.work):
            self.fails("busy", self.act, "feedback", "f" * 10, "ok")


if __name__ == "__main__":
    unittest.main()
