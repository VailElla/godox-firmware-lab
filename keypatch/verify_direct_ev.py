"""Replay generated X3 group properties through the production receiver code.

The registry test works without firmware. The radio matrix requires local
input images, pinned exactly as for the full selftest. It executes A9
dispatchers, not camera metering or the physical flash drivers.
"""

from __future__ import annotations

import unittest
from pathlib import Path

import cm0_dfuse_native_ttl as compact
import dfuse
import fri
import speedlite_cm4_native_ttl as dual
import trigger_native_ttl
import verify_hss
from families import (
    avr_direct,
    cm0_speedlite,
    cm4_proii,
    cm4_v100,
    compact_direct,
    g1_fri,
    legacy_direct,
)
from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_SP,
)

from devices import DEVICE_IDS, load

# Fixed A9 dispatchers: entry, current TTL byte, profile, initial RAM for
# group A. Offsets are relative to flash and SRAM; no firmware is bundled.
_STUDIO = {
    "ad100": (0xAFC4, 0x1BE, 0x185, {0x17D: 1, 0x17C: 1, 0x487: 1}),
    "ad200": (0xB170, 0x1AC, 0x16E, {0x166: 1, 0x165: 1, 0x421: 1}),
    "ad200a": (0xB044, 0x90, 0x52, {0x49: 1, 0x4A: 1, 0x370: 1}),
    "ad200_v1": (0xA7FC, 0x88, 0x51, {0x49: 1, 0x7C: 1, 0x335: 1}),
    "ad300": (0xADE8, 0x1F0, 0x1B1, {0x1A9: 1, 0x1E3: 1, 0x495: 1}),
    "ad400": (0xC134, 0x169, 0x143, {0x123: 10}),
    "ad600pro": (0xC104, 0x179, 0x150, {0x12F: 10, 0x148: 1}),
    "ad1200": (0xC178, 0x1C9, 0x17B, {}),
}
_MANUAL = {"ad600m", "ad600bm_g3", "ad600bmii", "p2400"}
_MATRIX = {"v1" + m for m in "csnfop"} | {
    prefix + m for prefix in ("v1pro", "v860iii") for m in "csnfo"
}
_IT32 = {"it32", "it32r", "it32_wz"}
_POCKET = {"ad100proii", "ad200proii_mask"}
_COMPACT = {k for k, v in compact._MODEL_SPECS.items() if v["rx"]}
_RECEIVERS = (
    set(avr_direct.RX)
    | set(legacy_direct.RECEIVERS)
    | _COMPACT
    | _MATRIX
    | set(_STUDIO)
    | _POCKET
    | set(cm4_proii.PROII_NTTL_SPECS)
    | set(cm4_proii.IT_NTTL_SPECS)
    | set(cm4_v100.NATIVE_TTL_RX_SPECS)
    | _IT32
) - _MANUAL
_SENDERS = (
    set(avr_direct.TX)
    | set(legacy_direct.MASTERS)
    | set(verify_hss.MODELS)
    | set(trigger_native_ttl.SUPPORTED_DEVICE_IDS)
    | set(compact_direct.SUPPORTED_MODELS)
    | _MATRIX
    | set(dual.SPEEDLITE_NATIVE_TTL_SPECS)
    | _IT32
)


def _arm(model, original):
    """Return (entry points, energy byte, optional profile byte, RAM setup)."""
    ram = 0x20000000
    device = load(model)
    if model in _STUDIO:
        fn, value, profile, init = _STUDIO[model]
        return [0x08000000 + fn], ram + value, ram + profile, {ram + a: v for a, v in init.items()}
    if model == "ad100proii":
        return [0x080149A0, 0x08016024], ram + 0x60, ram + 0x21, {device.RAM_SETTINGS + 16: 0}
    if model == "ad200proii_mask":
        return (
            [device.RF1_RX_FN, device.RF2_RX_FN],
            device.RAM_TTL_PWR,
            device.RAM_BRAND,
            {device.RAM_RF_GROUP: 10},
        )
    if model in _MATRIX:
        sites = cm0_speedlite._discover_dotmatrix_sites(original)
        ext = cm0_speedlite._discover_extended_sites(original, device.SPEC, sites)
        return (
            [ext["rx_a9"]],
            ext["nttl_ttl_ram"],
            ext["nttl_brand_ram"],
            {ext["nttl_cur_g"]: 0, cm0_speedlite._NTTL_BASE_ADDR + 3: 0},
        )
    if model in _COMPACT:
        rx = compact._MODEL_SPECS[model]["rx"]
        index = 0 if model.endswith("c") else 1
        return [rx["a9_entry"]], rx["ttl_ram"] + index, None, {rx["sgrp_addr"]: index}
    if model in legacy_direct.RECEIVERS:
        rx = legacy_direct.RECEIVERS[model]
        index = int(model == "v860iin_g3")
        return [rx.duplicate], ram + rx.energy + index, ram + rx.profile, {ram + rx.group: index}
    if model in cm4_proii.PROII_NTTL_SPECS:
        p = cm4_proii.PROII_NTTL_SPECS[model]
        return [p["p1_fn"], p["p2_fn"]], p["ttl"], p["brand"], {p["grp_s"] + p["grp_off"]: 0}
    if model == "it32r":
        return [0x08026900], 0x1000FF49, 0x20000B89, {0x20000828: 4, 0x2000082A: 10, 0x20000B3D: 1}
    p = (cm4_v100.NATIVE_TTL_RX_SPECS | cm4_proii.IT_NTTL_SPECS)[model]
    init = {p["rx_s"]: 4, p["rx_s"] + 2: 10, p["cur_g"]: 1}
    energy = p.get("ttl_arr", p.get("ttl")) + 1
    if model.startswith("v100"):
        init[0x1000FE88] = 3
    if model == "it32":
        init[0x1000FA4C] = 1
        energy = 0x1000FF49
    return [p["fn"]], energy, p["brand"], init


def _thumb(model, original, image):
    d = load(model).DEVICE
    if d["image"].lower().endswith(".dfu"):
        image = dfuse.unpack_dfu(image)["payload"]
    entries, value, profile, memory = _arm(model, original)
    end, stack = 0x2003FF00, 0x2003FE00
    cpu = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    for start, length in [(0x08000000, 0x200000), (0x20000000, 0x60000), (0x10000000, 0x10000)]:
        cpu.mem_map(start, length)
    cpu.mem_write(d["base"], image)
    for addr, v in memory.items():
        cpu.mem_write(addr, bytes([v]))

    def receive(g, k, v):
        for reg, arg in (
            (UC_ARM_REG_R0, g),
            (UC_ARM_REG_R1, k),
            (UC_ARM_REG_R2, v),
            (UC_ARM_REG_LR, end | 1),
            (UC_ARM_REG_SP, stack),
        ):
            cpu.reg_write(reg, arg)
        cpu.emu_start(entry | 1, end, count=3000)
        if cpu.reg_read(UC_ARM_REG_PC) != end or cpu.reg_read(UC_ARM_REG_SP) != stack:
            raise AssertionError(f"{model} dispatcher {entry:#x} did not return for {k:#x}")
        return cpu.mem_read(value, 1)[0], cpu.mem_read(profile, 1)[0] if profile else None

    for entry in entries:
        yield receive


def _avr(model, image):
    spec = load(model).SPEC
    profile, value = avr_direct.RX[model]
    layout = spec.get("flash_ext") or spec["x1r_ext"]
    addr = layout.get("ext_gr_ram", layout.get("gr_addr"))
    entry = layout["rf_entry"] - {"x1rc_g1": 16, "x1rn_g1": 20, "x1rs_g1": 18}.get(model, 4)
    cpu = g1_fri.AvrEmu(fri.unpack_fri(image)["payload"])
    if spec.get("power_spec"):
        cpu.load_data_section(spec["power_spec"]["df"])
    cpu.sram[addr] = int(model == "ad600")
    sp = cpu.sp

    def receive(g, k, v):
        cpu.regs[24], cpu.regs[22], cpu.regs[20] = g, k, v
        if not cpu.run(entry, max_insns=2000) or cpu.sp != sp:
            raise AssertionError(f"{model} dispatcher {entry:#x} failed for {k:#x}")
        return cpu.sram[value], cpu.sram[profile]

    yield receive


class DirectEV(unittest.TestCase):
    def test_roles(self):
        # A newly registered product needs an explicit radio-role decision.
        lights = {d for d in DEVICE_IDS if load(d).DEVICE["kind"] == "flash"}
        triggers = set(DEVICE_IDS) - lights
        self.assertEqual(lights - _MANUAL, lights & _RECEIVERS)
        self.assertEqual(triggers, (triggers & _RECEIVERS) | (triggers & _SENDERS))
        self.assertFalse(triggers & _RECEIVERS & _SENDERS)
        self.assertFalse(_MANUAL & (_RECEIVERS | _SENDERS))
        self.assertEqual(_RECEIVERS | _SENDERS | _MANUAL, set(DEVICE_IDS))
        self.assertEqual(
            lights & _SENDERS,
            lights
            - _MANUAL
            - set(_STUDIO)
            - _POCKET
            - set(cm4_proii.PROII_NTTL_SPECS)
            - {"ad600", "luxmaster"},
        )

    def test_cross_mount_energy(self):
        root = Path(__file__).resolve().parents[1]
        if not any((root / load(d).DEVICE["image"]).is_file() for d in _RECEIVERS):
            self.skipTest("no local radio firmware")
        frames = [
            (mode, verify_hss._ba(model, mode)[0])
            for model in verify_hss.MODELS
            for mode in (10, 26)
        ]
        for d in sorted(_RECEIVERS):
            with self.subTest(device=d):
                original = verify_hss._original(d)
                image = load(d).apply(original, 0x5261)[0]
                handlers = _avr(d, image) if d in avr_direct.RX else _thumb(d, original, image)
                for receive in handlers:
                    for sync, props in frames:
                        hss = sync == 26
                        receive(80, 0xC0, 3)
                        self.assertEqual(receive(10, 0xB9, 0x77)[0], 0x77)
                        self.assertEqual(receive(80, 0xE5, 3)[0], 0x77)
                        eff = next(v for g, k, v in props if g == 10 and k == 0xE5)
                        for g, k, v in props:
                            if k == 0xB4:
                                continue
                            energy, profile = receive(g, k, v)
                        if d in _COMPACT:
                            self.assertEqual(energy, compact_direct._slot(d[-1], hss, eff))
                        else:
                            self.assertEqual((energy, profile), (eff, 1))
                        self.assertEqual(receive(11, 0xE5, 0xD3)[0], energy)


if __name__ == "__main__":
    unittest.main()
