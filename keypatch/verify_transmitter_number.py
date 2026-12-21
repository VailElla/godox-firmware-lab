"""Transmitter number coverage and four-slot image replay on newly enabled boards."""

from pathlib import Path
import unittest

import common
import devices


TOUCH = ("v100c", "v100n", "v100s", "v100f", "v100o",
         "v480c", "v480n", "v480s", "v480f", "v480o", "v1midn")
M0 = tuple(prefix + mount for prefix in ("v1", "v1pro", "v860iii") for mount in "cnsfo") + ("v1p",)
AVR = tuple(prefix + mount for prefix in ("tt685", "v860ii") for mount in "cnsfo") + ("ad360iic", "ad360iin")
TARGETS = TOUCH + M0 + AVR


class TransmitterNumbers(unittest.TestCase):
    def test_registry(self):
        self.assertEqual(len(set(TARGETS)), 39)
        for name in TARGETS:
            with self.subTest(name=name):
                info = devices.load(name).DEVICE
                number, = [o for o in info["options"] if o["id"] == "tx_id"]
                self.assertEqual(common._enum_choices(number), ["0", "1", "2", "3"])
                self.assertEqual(common.normalize_options(info)["tx_id"], "0")
                with self.assertRaises(common.PatchError):
                    common.normalize_options(info, {"tx_id": "4"})
        for name in ("luxmaster", "ad600", "ad600m", "x1rc_g1", "it32r"):
            self.assertNotIn("tx_id", common.normalize_options(devices.load(name).DEVICE))

    def test_local_images(self):
        tested = 0
        for name in TARGETS:
            mod = devices.load(name)
            path = Path(common.resolve_repo_path(mod.DEVICE["image"]))
            if not path.is_file():
                continue
            with self.subTest(name=name):
                stock = path.read_bytes()
                self.assertEqual(common.sha256_hex(stock), mod.DEVICE["sha256"])
                digests = set()
                for slot in range(4):
                    opts = {"tx_id": str(slot)}
                    image, _ = mod.apply(stock, 0x6B21, options=opts)
                    if slot == 0:
                        self.assertEqual(image, mod.apply(stock, 0x6B21)[0])
                    common.validate_patch_output(mod.DEVICE, stock, image)
                    checks = list(mod.verify(image, 0x6B21, options=opts))
                    self.assertTrue(checks)
                    self.assertEqual([msg for ok, msg in checks if not ok], [])
                    digests.add(common.sha256_hex(image))
                self.assertEqual(len(digests), 4)
                images = [mod.apply(stock, 0x6B21, options={"anti_replay": False, "tx_id": i})[0]
                          for i in ("0", "3")]
                self.assertEqual(images[0], images[1])
                tested += 1
        if not tested:
            self.skipTest("Install matching images for the full TX matrix")


if __name__ == "__main__":
    unittest.main()
