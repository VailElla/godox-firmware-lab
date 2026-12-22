"""Compare Studio/CLI/Android outputs using a local, hash-pinned set of images.

Usage: python scripts/check_feature_builds.py <root-containing-devices>
No discovery, download, flash, real pairing or permanent image export.
"""
from __future__ import annotations

from collections import Counter
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
KEY = 0x6B21  # public selftest fixture


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def run(inputs, scratch, phone=None):
    if phone:
        sys.path.insert(0, str(phone))
        import mobile_studio_api as mobile
        rows = {r["id"]: r for r in json.loads(mobile.list_devices_json())}
    else:
        sys.path[:0] = [str(ROOT / "keypatch"), str(ROOT)]
        import keypatch as cli
        from studio import server
        rows = {r["id"]: r for r in server._device_rows()}
    import antireplay
    import common
    import devices
    assert set(rows) == set(devices.DEVICE_IDS)
    assert Path(devices.__file__).resolve().is_relative_to((phone or ROOT / "keypatch").resolve())
    output = {}
    for did in devices.DEVICE_IDS:
        mod = devices.load(did)
        info = mod.DEVICE
        raw = (inputs / info["image"]).read_bytes()
        assert sha(raw) == info["sha256"], did
        defaults = common.normalize_options(rows[did])
        cases = {"new": (defaults, None)}
        if "led_mgr" in defaults:
            assert defaults["led_mgr"] is False, did
            cases["standalone_lights"] = ({**defaults, "led_mgr": True}, None)
        if "led_flash_mode" in defaults:
            assert defaults["led_flash_mode"] is True, did
        if "tx_id" in defaults:
            cases["keep_tx"] = ({**defaults, "tx_id": "2"}, "stock")
        if any(s["id"] == "min_power" and "256" in common._enum_choices(s)
               for s in rows[did].get("options", [])):
            cases["explicit_256"] = (defaults, "256")
        # Check the non-default firmware paths too. Select axes from the
        # original device schema, independently of the catalog under test.
        for key in ("native_ttl", "canon_ttl", "tx_gr_scroll", "preset", "touch_ui", "key_menu14"):
            if key in defaults:
                cases["without_" + key] = ({**defaults, key: False}, None)
        if did == "x3pros":
            cases["legacy_id"] = ({**defaults, "mode": "id99"}, None)
        for case, (current, minimum) in cases.items():
            if phone:
                change = json.loads(mobile.map_unified_power_json(did, minimum))
            else:
                change = rows[did]["power"]["min_power"][minimum]["patch"] if minimum else {}
            options = common.normalize_options(info, {**current, **change})
            if case == "standalone_lights":
                assert options == {**defaults, "led_mgr": True}, did
            if case == "keep_tx":
                assert options["tx_id"] == "2", did
            elif case == "explicit_256":
                assert options["min_power"] == "256", did
            if phone:
                generated = mobile.generate_firmware(did, raw, KEY, options_json=json.dumps(options))
                assert generated["ok"], (did, case, generated.get("error"))
                name, data = generated["filename"], generated["bytes"]
                assert len(data) == generated["size"] and sha(data) == generated["sha256"]
                assert options == generated["applied_options"]
            else:
                data, _, norm = server._apply_patch(mod, raw, KEY, options, "")
                name = common.format_output_names(info, KEY, norm, antireplay.classify_ar_secret("")["fingerprint"])[0]
                assert options == norm
                # Resolve only the source path. Exercise the CLI build, not just normalization.
                with patch.object(cli, "_read_original", return_value=raw):
                    ok, dst = cli._patch_one(did, f"{KEY:04X}", str(scratch), False, quiet=True, options=options)
                assert ok and Path(dst).name == name and Path(dst).read_bytes() == data, (did, case)
                Path(dst).unlink()
            if did == "x3pros":
                import x3pro_native_ttl
                actual = x3pro_native_ttl.detect_native_ttl(data, base=info["base"])
                assert actual == (case not in ("legacy_id", "without_native_ttl")), case
            output[did + "/" + case] = [sha(data), len(data), name, options]
    return output


def main():
    if not __debug__:
        raise SystemExit("Enable Python assertions for verification")
    with TemporaryDirectory(prefix="feature-builds-") as temp:
        tmp = Path(temp)
        os.environ["GODOX_DATA_DIR"] = os.environ["OPENFLASH_DATA_DIR"] = temp
        os.environ.pop("OPENFLASH_ACTIVE_CONTENT", None)
        os.environ.pop("GODOX_AR_SECRET", None)
        if len(sys.argv) == 4 and sys.argv[1] == "--mobile":
            with redirect_stdout(io.StringIO()):
                result = run(Path(sys.argv[2]), tmp, Path(sys.argv[3]))
            print(json.dumps(result))
            return
        if len(sys.argv) != 2:
            raise SystemExit(__doc__)
        inputs = Path(sys.argv[1]).resolve()
        sys.path.insert(0, str(ROOT))
        from scripts import sync_android_python as sync
        bundle = tmp / "python"
        bundle.mkdir()
        shutil.copy2(sync.DST / "mobile_studio_api.py", bundle)
        with patch.object(sync, "DST", bundle):
            sync.sync()
        with redirect_stdout(io.StringIO()):
            desktop = run(inputs, tmp)
        phone = json.loads(subprocess.check_output([
            sys.executable, "-I", "-S", "-B", str(Path(__file__).resolve()),
            "--mobile", str(inputs), str(bundle)], cwd=temp))
        different = sorted(k for k in desktop.keys() | phone.keys() if desktop.get(k) != phone.get(k))
        assert not different, different
        print("Matching Studio, CLI and Android builds:", dict(Counter(k.split("/")[1] for k in desktop)))


if __name__ == "__main__":
    main()
