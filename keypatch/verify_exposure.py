"""Independent reference fixtures. The machine-code suites run separately."""
from fractions import Fraction
import itertools
from pathlib import Path
import sys
import unittest

import exposure as exp

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "studio"))
from sim import protocol


class Exposure(unittest.TestCase):
    def test_relative_ev(self):
        for thirds, eighths, tenths in itertools.product(range(-3, 4), range(8), range(10)):
            meter = Fraction(-6) + Fraction(eighths, 8) + Fraction(tenths, 10)
            fec = Fraction(thirds, 3)
            result = exp.Target.metered(meter, fec)
            units = -720 + 15 * eighths + 12 * tenths + 40 * thirds
            self.assertEqual(result.requested * 120, units)
            self.assertEqual(result.manual(), (-units + 6) // 12)
            self.assertEqual(result.manual(), exp.Target.metered(meter + fec, fec, included=True).manual())
        self.assertEqual(exp.Target.linear(112).manual(), 100)
        self.assertEqual(exp.Target.linear(192).manual(), 0)
        self.assertEqual(exp.Target.linear(255).manual(), 0)
        self.assertEqual(exp.Target.linear(0).manual(), 130)

    def test_calibrations(self):
        for mount, regular, hss in (("C", 112, 112), ("N", 59, 203), ("S", 17, 17),
                                     ("F", 11, 2), ("O", 10, 9), ("L", 10, 5)):
            for sync, code in enumerate((regular, hss)):
                self.assertEqual(exp.b9_ev_it30(code, mount, bool(sync)), -10)
        self.assertNotEqual(exp.b9_ev_it30(112, "S", False), exp.Target.linear(112).ev)
        with self.assertRaises(ValueError):
            exp.b9_ev_it30(112, "unknown", True)

    def test_power_wire_and_controls(self):
        for code in range(131):
            val = 90 - code
            self.assertEqual(protocol.encode_power_byte(val), code)
            self.assertEqual(protocol.decode_power_byte(code), val)
            self.assertEqual(protocol.parse_power(protocol.format_power(val)), val)
        self.assertEqual(protocol.encode_power_frame("C", "1/8192"), bytes.fromhex("a9 0c bc 82"))
        self.assertEqual(protocol.encode_power_frame("1", "1/1"), bytes.fromhex("a9 01 bc 00"))
        self.assertEqual(protocol.encode_power_frame("C", "1.1/1"), bytes.fromhex("a9 0c bc fe"))
        self.assertEqual(protocol.encode_mode_frame("F", "OFF"), bytes.fromhex("a9 0f bc ff"))
        for code in (*range(131, 254), 255):
            self.assertIsNone(protocol.decode_power_byte(code))
        for key in ("d1 37", "d8 38", "c3 38"):
            d = protocol.decode_frame("a9 0c " + key)
            self.assertIsNone(d["power"])
            self.assertNotEqual(d["effect_hint"], "power_sync")
        for group in ("G", "00", "AB", -1, 16, False):
            with self.assertRaises(ValueError):
                protocol.encode_power_frame(group, "1/1")

    def test_receivers(self):
        self.assertEqual([exp.receive_manual(130, floor=n, overdrive=False) for n in (80, 90, 130)],
                         [80, 90, 130])
        for od in (False, True):
            for code in (0, 80, 100, 130, 254, 255):
                self.assertIsNone(exp.receive_manual(code, floor=100, overdrive=od, matched=False))
                for event in ({"ready": False}, {"protected": True}):
                    value = exp.receive_manual(code, floor=100, overdrive=od, **event)
                    self.assertEqual(value, 255 if code == 255 else None)
            self.assertEqual(exp.receive_manual(0, floor=100, overdrive=od), 0)
            self.assertEqual(exp.receive_manual(254, floor=100, overdrive=od), 254 if od else 0)
        for invalid in (-1, 131, 253, 256, True, "0"):
            with self.assertRaises(ValueError):
                exp.receive_manual(invalid, floor=90, overdrive=True)

    def test_explicit_receiver_and_address_limits(self):
        for fallback in (0, exp.OFF):
            for od in (True, False):
                self.assertEqual(exp.receive_manual(exp.OVERDRIVE, floor=80, overdrive=od,
                                                    unsupported_od=fallback),
                                 exp.OVERDRIVE if od else fallback)
        for address in (*range(10), 15, 80):
            frames = [bytes([169, address, 229, 88])]
            self.assertIsNone(exp.choose_measurement(frames, address=address, standard_only=False))
            self.assertEqual(exp.choose_measurement(frames, address=address, standard_only=False,
                                                    allowed=exp.GROUPS),
                             None if address == 80 else (229, 88))
        with self.assertRaises(ValueError):
            exp.Meter().prepare({"F": exp.Target.linear(120)}, "FRONT", "linear")

    def test_mixed_packets(self):
        for frames in itertools.permutations(map(bytes.fromhex, ("a90ab921", "a90ae581", "a90be599", "a950e503"))):
            for pref in (False, True):
                self.assertEqual(exp.choose_measurement(frames, address=10, standard_only=pref),
                                 (0xB9, 33) if pref else (0xE5, 129))
                self.assertIsNone(exp.choose_measurement(frames, address=12, standard_only=pref))

    def test_main_edge_per_group(self):
        meter = exp.Meter()
        def lookup(group):
            return meter.lookup(group, "FRONT", "linear")
        a, b = exp.Target.linear(160), exp.Target.linear(96)
        seq = meter.prepare({"A": a, "B": b}, "FRONT", "linear")
        self.assertIsNone(lookup("A"))
        meter.finish(seq, main=True, ready=True, fired={"A"})
        self.assertEqual(lookup("A").command.manual(), 40)
        self.assertIsNone(lookup("B"))
        self.assertIsNone(meter.lookup("A", "HSS", "linear"))
        self.assertIsNone(meter.lookup("A", "FRONT", "standard"))
        for main, ready in ((True, False), (False, False), (False, True)):
            seq = meter.prepare({"A": b}, "FRONT", "linear")
            meter.finish(seq, main=main, ready=ready, fired={"A"})
            self.assertEqual(lookup("A").command, a)
        seq = meter.prepare({"B": b}, "FRONT", "linear")
        meter.finish(seq - 1, main=True, ready=True, fired={"B"})
        self.assertIsNone(lookup("B"))
        meter.finish(seq, main=True, ready=True, fired={"B"})
        self.assertEqual(lookup("B").command.manual(), 120)
        meter.clear("A")
        self.assertIsNone(lookup("A"))
        self.assertIsNotNone(lookup("B"))


if __name__ == "__main__":
    unittest.main()
