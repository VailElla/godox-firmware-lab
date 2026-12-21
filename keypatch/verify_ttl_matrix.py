"""Validate one row per actual hardware, firmware, mount and component combination.

Run this file from a full checkout. By default it also runs the device
replays, which skip missing local images. --require-images treats gaps
as failures. The manifest checks do not require any firmware.
"""

from __future__ import annotations

import csv
import hashlib
import sys
import unittest
from pathlib import Path

from families import it32_direct

from devices import DEVICE_IDS, load

ROOT = Path(__file__).resolve().parents[1]
SUITES = (
    "verify_x3pro_sources",
    "verify_x3_inputs",
    "verify_trigger_groups",
    "verify_touch_groups",
    "verify_speedlite_groups",
    "verify_compact_groups",
    "verify_receiver_groups",
)


def rows():
    with (ROOT / "docs/ttl-groups.csv").open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


class Inventory(unittest.TestCase):
    def test_inventory(self):
        targets = rows()
        keys = [(row["device"], row["mount"], row["component"]) for row in targets]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual({d for d, m, c in keys}, set(DEVICE_IDS))
        self.assertEqual(len(keys), 161)
        for name in DEVICE_IDS:
            with self.subTest(device=name):
                device = load(name)
                info = device.DEVICE
                selected = [r for r in targets if r["device"] == name]
                for row in selected:
                    self.assertTrue(all(row.values()))
                    self.assertNotIn(None, row)
                    self.assertEqual(row["sha256"], info["sha256"])
                    self.assertEqual(row["input"], Path(info["image"]).name)
                    self.assertIn(row["camera_independent"], ("待实机", "—"))
                if name not in it32_direct._MAIN_TEST:
                    self.assertEqual([r["component"] for r in selected], ["主机"])
                    continue
                self.assertEqual(
                    {r["mount"] for r in selected if r["component"] == "主机"},
                    set("CNSOFL"),
                )
                path = ROOT / info["image"]
                image = path.read_bytes() if path.is_file() else None
                for index, sub in enumerate(device.SPEC.x5_subs):
                    (row,) = (r for r in selected if r["component"] == f"X5-{index}")
                    self.assertEqual(
                        row["mount"], "-CNSOF-L"[it32_direct._SLOTS[index][0]]
                    )
                    if image:
                        data = image[sub.file_off : sub.file_off + sub.sub_len]
                        self.assertEqual(
                            hashlib.sha256(data).hexdigest(), row["component_sha256"]
                        )

    def test_independent_axes(self):
        from verify_direct_ev import _MANUAL, _RECEIVERS, _SENDERS
        from verify_trigger_groups import MODE, X2

        main = {r["device"]: r for r in rows() if r["component"] == "主机"}
        self.assertEqual({d for d, r in main.items() if r["tx_std"] != "—"}, _SENDERS)
        self.assertEqual({d for d, r in main.items() if r["rx_ttl"] != "—"}, _RECEIVERS)
        self.assertEqual({d for d, r in main.items() if r["evidence"] == "M"}, _MANUAL)
        for d, row in main.items():
            for proto in ("std", "linear"):
                for field in ("tx_", "fec_", "meter_"):
                    self.assertEqual(
                        row[field + proto] != "—", d in _SENDERS, (d, field, proto)
                    )
                if d in MODE or d in X2:
                    count = MODE[d][-1] if d in MODE else X2[d]
                    self.assertEqual(
                        row["tx_" + proto], "A–E" if count == 5 else "A–C", d
                    )
                if d.startswith(("it30pro", "v100")):
                    self.assertEqual(row["tx_" + proto], "A–E", d)
                if d in ("x3pros", "x3s"):
                    self.assertIn("共用 1", row["meter_" + proto])
                    self.assertEqual(
                        (row["tx_" + proto], row["fec_" + proto]), ("A–E", "5")
                    )
                if d == "x3pron":
                    self.assertEqual(
                        (row["tx_" + proto], row["fec_" + proto]), ("A–C", "3")
                    )
        self.assertEqual(
            (main["x3n"]["tx_std"], main["x3n"]["tx_linear"]), ("A–C", "A–E")
        )
        self.assertNotEqual(
            main["v860iin"]["rx_addresses"], main["v860iin_g3"]["rx_addresses"]
        )


def run(strict):
    if strict:
        missing = [
            d for d in DEVICE_IDS if not (ROOT / load(d).DEVICE["image"]).is_file()
        ]
        if missing:
            raise SystemExit("Missing input images for " + ", ".join(sorted(missing)))
        for name in DEVICE_IDS:
            info = load(name).DEVICE
            if (
                hashlib.sha256((ROOT / info["image"]).read_bytes()).hexdigest()
                != info["sha256"]
            ):
                raise SystemExit(f"Unexpected firmware for {name}")
    tests = unittest.TestSuite(
        [unittest.defaultTestLoader.loadTestsFromTestCase(Inventory)]
    )
    tests.addTests(unittest.defaultTestLoader.loadTestsFromNames(SUITES))
    result = unittest.TextTestRunner(verbosity=2).run(tests)
    return result.wasSuccessful() and (not strict or not result.skipped)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--require-images"]):
        raise SystemExit("Usage: verify_ttl_matrix.py [--require-images]")
    sys.exit(not run("--require-images" in sys.argv))
