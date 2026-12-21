"""Exact relative exposure and shot lifecycle for desktop replay and adapters.

Values are fractions of a stop relative to full power. A manual overdrive
request has no calibrated EV value. Neither it nor OFF is a metering sample.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

GROUPS = "ABCDEF0123456789"
POWER = 0xBC
OVERDRIVE = 0xFE
OFF = 0xFF
LED_DIM = 0xD1
LED_CCT = 0xD8
FLASH_CCT = 0xC3


def group_address(group: str) -> int:
    if group == "ALL":
        return 0x50
    if not isinstance(group, str) or len(group) != 1 or group not in GROUPS:
        raise ValueError("Unknown wireless group")
    return int(group, 16)


def validate_manual(code: int) -> int:
    if type(code) is not int or (not 0 <= code <= 130 and code not in (OFF, OVERDRIVE)):
        raise ValueError("Invalid M command")
    return code


def receive_manual(code: int, *, floor: int, overdrive: bool, ready: bool = True,
                   protected: bool = False, matched: bool = True) -> int | None:
    """Resolve one receiver's local command. None means ignore, not minimum."""
    if not matched:
        return None
    validate_manual(code)
    if code == OFF:
        return OFF
    if protected or not ready:
        return None
    if type(floor) is not int or not 0 <= floor <= 130:
        raise ValueError("Unknown receiver floor")
    if code == OVERDRIVE:
        return OVERDRIVE if overdrive else 0
    return min(code, floor)


def _round(value: Fraction) -> int:
    """Nearest, ties away from zero, like the firmware's signed conversion."""
    a = abs(value)
    result = (2 * a.numerator + a.denominator) // (2 * a.denominator)
    return -result if value < 0 else result


def b9_ev_it30(value: int, mount: str, hss: bool) -> Fraction:
    """Native B9 calibration for this family only, before manual rounding."""
    if type(value) is not int or not 0 <= value <= 255:
        raise ValueError("Expected B9 byte")
    if mount == "C":
        return Fraction(value - 192, 8)
    if mount == "N":
        delta = ((value + 128) % 256 - 75) if hss else value - 59
        return Fraction(delta, 12) - 10
    base = {"S": (17, 17), "O": (10, 9), "F": (11, 2), "L": (10, 5)}
    if mount not in base:
        raise ValueError("Uncalibrated B9 profile")
    return Fraction(value - 100 - base[mount][int(hss)], 10)


@dataclass(frozen=True)
class Target:
    requested: Fraction
    ev: Fraction
    source: str
    compensation: Fraction = Fraction(0)

    @classmethod
    def metered(cls, reading: Fraction, compensation: Fraction, *, included=False, source="meter"):
        """Apply group compensation once and retain the command's provenance."""
        if not isinstance(reading, (Fraction, int)) or not isinstance(compensation, (Fraction, int)):
            raise ValueError("Use exact EV units")
        requested = Fraction(reading) if included else Fraction(reading) + compensation
        return cls(requested, max(Fraction(-13), min(Fraction(0), requested)), source, Fraction(compensation))

    @classmethod
    def linear(cls, code: int):
        if type(code) is not int or not 0 <= code <= 255:
            raise ValueError("Expected E5 byte")
        return cls.metered(Fraction(code - 192, 8), 0, included=True, source="E5")

    def manual(self) -> int:
        return _round(-self.ev * 10)


@dataclass(frozen=True)
class Shot:
    command: Target
    sync: str
    protocol: str
    sequence: int


class Meter:
    """One controller. Only a completed main edge may publish staged group values."""

    def __init__(self):
        self.sequence = 0
        self.staged: dict[str, Shot] = {}
        self.last: dict[str, Shot] = {}

    def clear(self, group: str | None = None):
        for table in (self.staged, self.last):
            if group is None:
                table.clear()
            else:
                table.pop(group, None)

    def prepare(self, targets: dict[str, Target], sync: str, protocol: str) -> int:
        self.staged.clear()
        if sync not in ("FRONT", "REAR", "HSS") or protocol not in ("standard", "linear"):
            raise ValueError("Unknown exposure mode")
        if any(len(g) != 1 or g not in "ABCDE" or not isinstance(t, Target) for g, t in targets.items()):
            raise ValueError("Expected a metered letter group")
        self.sequence += 1
        self.staged = {g: Shot(t, sync, protocol, self.sequence) for g, t in targets.items()}
        return self.sequence

    def finish(self, sequence: int, *, main: bool, ready: bool, fired: set[str]):
        if sequence != self.sequence:
            return
        if main and ready:
            self.last.update({g: v for g, v in self.staged.items() if g in fired})
        self.staged.clear()

    def lookup(self, group: str, sync: str, protocol: str) -> Shot | None:
        shot = self.last.get(group)
        return shot if shot and (shot.sync, shot.protocol) == (sync, protocol) else None


def choose_measurement(frames, *, address: int, standard_only: bool):
    """One preparation, already split from the preflash and other shots.

    E5 takes precedence in auto mode even if the B9 fallback arrived last.
    An E5 broadcast is a preflash mask, never a group energy.
    """
    if type(address) is not int or not 10 <= address <= 14:
        return None
    found = {}
    for frame in frames:
        if len(frame) == 4 and frame[:2] == bytes((0xA9, address)) and frame[2] in (0xB9, 0xE5):
            found[frame[2]] = frame[3]
    for key in ((0xB9,) if standard_only else (0xE5, 0xB9)):
        if key in found:
            return key, found[key]
    return None
