"""Check XPro/X1T generation with no repository-shaped firmware cache."""

import hashlib
import struct
import unittest
from dataclasses import replace
from unittest.mock import patch

import common
import dfuse
from families import cm0_dfuse as family

from devices import load

DEVICES = ("xproc", "xpron", "xpros", "xprof", "xproo", "x1tf", "x1to")


def marker_options(spec):
    # A marker-filled element cannot supply the hash-pinned glyph bank.
    # Still exercise the complete container and radio paths on synthetic data.
    if spec.device["id"].startswith("xpro"):
        return {"native_ttl": False, "unlock_1024": False, "overdrive_11": False}
    return {}


def fixture(spec):
    # Build a single-element synthetic DFU with just the expected patch sites.
    # Unmodified bytes remain the marker value. No device images are required.
    payload = bytearray(b"\xa5" * spec.payload_size)
    if spec.cfn_max_table is not None:
        start = spec.cfn_max_table_addr - family.BASE
        payload[start : start + len(spec.cfn_max_table)] = spec.cfn_max_table
    opts = common.normalize_options(spec.device, marker_options(spec))
    raw = replace(spec, original_payload=bytes(payload))
    regions = family.collect_regions(raw, 0x6B21, opts)
    for address, before, _, _ in regions:
        offset = address - family.BASE
        payload[offset : offset + len(before)] = before

    element = struct.pack(dfuse.ELEMENT_HEADER_FMT, family.BASE, len(payload)) + payload
    target = (
        struct.pack(dfuse.TARGET_PREFIX_FMT, b"Target", 0, 0, b"", len(element), 1)
        + element
    )
    body = (
        struct.pack(
            dfuse.DFU_PREFIX_FMT, b"DfuSe", 1, dfuse.DFU_PREFIX_SIZE + len(target), 1
        )
        + target
    )
    body += struct.pack(dfuse.DFU_SUFFIX_FMT, 0, 0, 0, 0x11A, b"UFD", 16, 0)[:-4]
    data = body + struct.pack("<I", dfuse.calc_crc(body))
    test_spec = replace(
        spec,
        device={**spec.device, "sha256": hashlib.sha256(data).hexdigest()},
        payload_sha256=hashlib.sha256(payload).hexdigest(),
        dfu_size=len(data),
    )
    return test_spec, data


class DfuInputTests(unittest.TestCase):
    def test_default_panel_rejects_missing_glyph_bank(self):
        for name in DEVICES:
            if not name.startswith("xpro"):
                continue
            with self.subTest(device=name):
                spec, data = fixture(load(name).SPEC)
                with patch.object(
                    common,
                    "resolve_repo_path",
                    side_effect=AssertionError("disk lookup"),
                ), self.assertRaisesRegex(
                    ValueError, "XPro control site|XPro glyph bank"
                ):
                    family.apply_model(spec, data, 0x6B21)

    def test_default_in_memory_with_pinned_images(self):
        from verify_hss import _original

        for name in DEVICES:
            with self.subTest(device=name):
                module = load(name)
                source = _original(name)
                with patch.object(
                    common,
                    "resolve_repo_path",
                    side_effect=AssertionError("disk lookup"),
                ):
                    output, report = module.apply(source, 0x6B21)
                    common.validate_patch_output(module.DEVICE, source, output)
                    self.assertTrue(dfuse.is_dfuse(output, check_crc=True))
                    self.assertTrue(report)
                    self.assertIsNone(module.SPEC.original_payload)

    def test_apply_from_memory(self):
        for name in DEVICES:
            with self.subTest(device=name):
                original = load(name).SPEC
                spec, data = fixture(original)
                with patch.object(
                    common,
                    "resolve_repo_path",
                    side_effect=AssertionError("disk lookup"),
                ):
                    patched, log = family.apply_model(
                        spec, data, 0x6B21, options=marker_options(spec)
                    )
                    self.assertTrue(log)
                    self.assertNotEqual(patched, data)
                    self.assertEqual(len(patched), len(data))
                    self.assertTrue(dfuse.is_dfuse(patched, check_crc=True))
                    self.assertIsNone(spec.original_payload)
                    self.assertIsNone(original.original_payload)
                    for bad in (data[:-1], data[:-1] + bytes([data[-1] ^ 1])):
                        with self.assertRaises(ValueError):
                            family.apply_model(
                                spec, bad, 0x6B21, options=marker_options(spec)
                            )


if __name__ == "__main__":
    unittest.main()
