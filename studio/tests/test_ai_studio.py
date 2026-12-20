"""Local assistant CLI regression tests. No image, remote service or USB required."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts import ai_studio as cli
from studio import server


def source(device, model, data=None):
    return {
        "id": device, "model": model,
        "firmware": {"path": "stock.bin", "present": data is not None,
                     "matches": data == b"good", "fetchable": True},
        "original_sha256": hashlib.sha256(b"good").hexdigest(),
    }


class AssistantTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("ROOT", "WORK"):
            override = patch.object(cli, name, self.root)
            override.start()
            self.addCleanup(override.stop)
        self.rows = [source("x3pros", "X3 Pro S", b"good")]
        self.profile = self.root / "private profile.json"
        self.profile.write_text(json.dumps({"key": "6B21"}), encoding="utf-8")

    def error(self, name, fun, *args):
        with self.assertRaises(cli.Halt) as err:
            fun(*args)
        self.assertEqual(err.exception.result["error"], name)
        self.assertFalse(err.exception.result["ok"])
        return err.exception.result

    def generate_command(self, *args):
        parsed = cli.parser().parse_args(list(args))
        return cli.build(server, self.rows, parsed)

    def test_typographic_quotes_around_names_and_paths(self):
        parse = cli.parser().parse_args
        rows = server._device_rows()
        for query in ("“X2T-C”", "「X2T-C」", "‘X2T‑C’"):
            found = cli.find(rows, parse(["find", query]).query)
            self.assertEqual({d["id"] for d in found["matches"]}, {"x2tc_v1", "x2tc_z01", "x2tc"})
            self.assertTrue(found["needs_confirmation"])
        args = parse(["update", "“AD200", "Pro”", "--trial", "--profile", "“我的", "配置.json”", "--offline"])
        self.assertEqual(cli.targets(rows, args.device, args.trial), ["ad200", "ad200a"])
        self.assertEqual(args.profile, Path("我的 配置.json"))
        self.assertTrue(args.offline)
        self.assertEqual(parse(["build", "x3pros", "work/我的“配置”.json"]).profile,
                         Path("work/我的“配置”.json"))

    def test_typographic_quotes_do_not_create_flags_or_authorize_writes(self):
        parse = cli.parser().parse_args
        for args in (["find", "“X2T-C"], ["update", "“AD200", "Pro", "--new-pair", "X”"],
                     ["update", "x3pros", "“--new-pair”"], ["update", "AD200", "“”"]):
            self.error("invalid_arguments", parse, args)
        for action in ("flash", "restore"):
            args = parse([action, "0123456789", "--confirm", "“ad200”"])
            self.assertNotEqual(args.confirm, "ad200")
            self.error("invalid_arguments", parse, [action, "0123456789", "“--confirm”", "ad200"])

    def test_variants_are_distinct(self):
        matches = cli.find(server._device_rows(), "X2T-S")["matches"]
        self.assertEqual({r["model"] for r in matches}, {"X2T-S Z01", "X2T-S 标准版"})
        self.assertEqual({r["id"] for r in matches}, {"x2ts", "x2ts_v1"})
        found = cli.find(server._device_rows(), "X2T-S")
        self.assertTrue(found["needs_confirmation"])
        self.assertNotIn("device", found)
        self.assertEqual(found["trial_order"], ["x2ts_v1", "x2ts"])
        self.assertEqual(len({r["model"] for r in matches}), 2)
        self.assertEqual(cli.find(server._device_rows(), "it32")["count"], 3)
        self.assertEqual(cli.find(self.rows, "X3-Pro S")["count"], 1)
        self.assertEqual(cli.find(self.rows, "No such model")["count"], 0)

    def test_physical_variant_required_for_names(self):
        rows = server._device_rows()
        for name in ("X2T-S", "V860II-N", "AD600BM", "iT32", "X3 Pro"):
            self.error("unknown_device", cli.resolve, rows, name)
        for name, expected in [("X2T-S 标准版", "x2ts_v1"), ("X2T-S Z01", "x2ts"),
                               ("iT32 普通版", "it32"), ("AD200 Pro II", "ad200proii_mask"),
                               ("X3 Pro S", "x3pros")]:
            self.assertEqual(cli.resolve(rows, name), expected)

    def test_unknown_or_wrong_source_stops_before_generation(self):
        with patch.object(server, "api_generate") as generate:
            self.error("unknown_device", self.generate_command, "new-pair", "x3pro")
            self.error("duplicate_device", self.generate_command, "new-pair", "x3pros", "x3pros")
            for data, code in [(None, "missing"), (b"bad", "mismatch")]:
                self.rows = [source("x3pros", "X3 Pro S", data)]
                self.error(code, self.generate_command, "new-pair", "x3pros")
            generate.assert_not_called()

    def test_profile_must_be_explicit(self):
        with patch.object(server.common, "random_key") as new:
            self.error("profile_required", self.generate_command, "build", "x3pros")
            self.error("profile_required", self.generate_command, "build", "x3pros", "not-a-file")
            self.error("invalid_arguments", cli.parser().parse_args, ["new-pair", "x3pros", "--profile", str(self.profile)])
            self.error("invalid_arguments", cli.parser().parse_args, ["new", "x3pros"])
            new.assert_not_called()

    def test_profile_cannot_override_validation_or_leak(self):
        for data in ('{"key":"FFFF"}', '{"key":"6B21","key":"4567"}',
                     '{"key":"6B21","verify":false}', '{"key":"6B21","auto_fetch":true}',
                     '{"key":"6B21","options":{"other":{}}}', '{"key":1234}', 'not json'):
            self.profile.write_text(data, encoding="utf-8")
            result = self.error("invalid_profile", self.generate_command, "build", "x3pros", str(self.profile))
            self.assertNotIn(data, json.dumps(result))

    def test_fetch_never_replaces_mismatched_input(self):
        args = cli.parser().parse_args(["fetch", "x3pros"])
        with patch.object(server.fw_fetcher, "fetch_one") as fetch:
            rows = [source("x3pros", "X3 Pro S", b"bad")]
            self.error("mismatch", cli.get_image, server, rows, args)
            fetch.assert_not_called()

    def test_fetch_rechecks_download(self):
        args = cli.parser().parse_args(["fetch", "x3pros"])
        rows = [source("x3pros", "X3 Pro S")]
        with patch.object(server.fw_fetcher, "fetch_one", return_value={"ok": True}), \
                patch.object(server, "_device_rows", return_value=rows):
            self.error("missing", cli.get_image, server, rows, args)

    def test_wrong_import_rejected_even_with_ready_cache(self):
        f = self.root / "stock.bin"
        f.write_bytes(b"other")
        args = cli.parser().parse_args(["import-file", "x3pros", str(f)])
        with patch.object(server, "api_upload") as upload:
            self.error("input_rejected", cli.get_image, server, self.rows, args)
            upload.assert_not_called()

    def generate(self, payload, tmp):
        self.assertIs(payload["verify"], True)
        self.assertIs(payload["auto_fetch"], False)
        output = Path(tmp) / "internal"
        output.mkdir()
        (output / "manifest.json").write_text(json.dumps(payload))
        files = []
        with zipfile.ZipFile(output / "all.zip", "w") as archive:
            for device in payload["devices"]:
                name = device + ".bin"
                data = device.encode()
                (output / name).write_bytes(data)
                archive.writestr(name, data)
                files.append({"device": device, "filename": name, "verify_results": [{"ok": True}],
                              "sha256": hashlib.sha256(data).hexdigest()})
        return {"id": output.name, "files": files}

    def test_private_arguments_and_no_plaintext_manifest(self):
        with patch.object(server, "api_generate", side_effect=self.generate) as run:
            r = self.generate_command("build", "x3pros", str(self.profile))
            self.assertEqual(run.call_args.args[0]["key"], "6B21")
        self.assertNotIn("6B21", json.dumps(r))
        self.assertTrue(r["verified"])
        self.assertFalse(r["flashed"])
        archive = self.root / r["zip"]
        self.assertEqual(r["sha256"], hashlib.sha256(archive.read_bytes()).hexdigest())
        self.assertFalse((archive.parent / "pairing.json").exists())
        self.assertFalse((archive.parent / "manifest.json").exists())

    def test_new_pair_reused_for_two_devices(self):
        self.rows.append(source("it32r", "iT32R", b"good"))
        with patch.object(server, "api_generate", side_effect=self.generate) as run:
            r = self.generate_command("new-pair", "x3pros", "it32r")
            cfg = (self.root / r["zip"]).parent / "pairing.json"
            self.assertEqual(self.root / r["pairing"], cfg)
            second = self.generate_command("build", "x3pros", "it32r", str(cfg))
            self.assertNotEqual(r["zip"], second["zip"])
            self.assertEqual(run.call_args_list[0].args[0], run.call_args_list[1].args[0])

    def test_no_result_on_failed_verification(self):
        def fail(payload, tmp):
            result = self.generate(payload, tmp)
            result["files"][0]["sha256"] = "0" * 64
            return result
        with patch.object(server, "api_generate", side_effect=fail):
            self.error("verification_failed", self.generate_command, "new-pair", "x3pros")
        self.assertFalse(list(self.root.glob("result-*")))

    def test_loopback_health(self):
        self.error("invalid_port", cli.health, 0)
        with server.make_server(cli.HOST, 0, str(self.root)) as httpd:
            t = threading.Thread(target=httpd.handle_request, daemon=True)
            t.start()
            result = cli.health(httpd.server_port)
            t.join(5)
        self.assertTrue(result["url"].startswith("http://127.0.0.1:"))
        self.assertEqual(result["devices"], len(server._device_ids()))

    def test_bad_arguments_never_echo_secrets(self):
        p = subprocess.run([sys.executable, str(Path(cli.__file__)), "build", "x3pros",
                            "--key", "PRIVATE_VALUE"], capture_output=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn(b"PRIVATE_VALUE", p.stdout + p.stderr)
        self.assertIn(json.loads(p.stdout)["error"], ("invalid_arguments", "profile_required"))


if __name__ == "__main__":
    unittest.main()
