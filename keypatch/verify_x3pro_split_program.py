"""Stream complete host frames through the five generated LED engines.

A separate integration test runs the native byte receiver if the pinned
inputs are installed. The generated-engine checks need no input image.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import x3pro_led_prog as lp
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R6,
    UC_ARM_REG_SP,
)
from verify_x3pro_led_prog import UC_SENTINEL, UC_STACK_TOP, make_uc

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ble_bridge"))
from gateway import compile_program_json
from protocols import x3pro_uart as uart


class Engine:
    def __init__(self, spec, image=None):
        self.spec = spec
        self.cpu = u = make_uc(image or b"")
        code, self.labels = lp.build_engine_injection(spec)
        if image is None:
            u.mem_write(lp.INJ_BASE, code)
            u.mem_write(
                spec.crc8_table, bytes(lp.crc8_maxim(bytes([i])) for i in range(256))
            )
        else:
            start = (
                spec.ble_cleanup - 0x276
                if spec.ver_id in ("x3pro_c", "x3pro_n", "x3pro_s")
                else spec.ble_cleanup - 0x27A
            )
            self.labels["wait_byte"] = start
            self.labels["dispatch"] = start + 224
        self.rf = []
        self.out = []
        for address in (
            spec.rf_tx_scheduler,
            spec.hal_uart_transmit,
            spec.rf_queue_frame,
            spec.rf_tx2b_hw,
        ):
            u.hook_add(UC_HOOK_CODE, self.io, begin=address, end=address)
        self.tick()

    def io(self, c, pc, *_):
        regs = [c.reg_read(UC_ARM_REG_R0 + i) for i in range(4)]
        if pc == self.spec.hal_uart_transmit:
            self.out.append(uart.decode_frame(bytes(c.mem_read(regs[1], regs[2]))))
        elif pc == self.spec.rf_queue_frame:
            self.rf.append(tuple(regs))
        c.reg_write(UC_ARM_REG_R0, 0)
        c.reg_write(UC_ARM_REG_PC, c.reg_read(UC_ARM_REG_LR))

    def run(self, name, end=UC_SENTINEL):
        u = self.cpu
        u.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
        u.reg_write(UC_ARM_REG_LR, end | 1)
        u.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        u.emu_start(self.labels[name] | 1, end, count=30000)
        if (
            u.reg_read(UC_ARM_REG_PC) != end
            or u.reg_read(UC_ARM_REG_SP) != UC_STACK_TOP
        ):
            raise AssertionError((self.spec.ver_id, name))

    def read(self, offset, n=1):
        return bytes(self.cpu.mem_read(lp.EXT_RAM_BASE + offset, n))

    def tick(self, count=1):
        for _ in range(count):
            self.run("Hook_Main5msTick")

    def send(self, raw, *, tick=True):
        frame = uart.decode_frame(raw)
        length = len(frame.payload)
        ctx = bytearray((4, frame.cmd, 0, length + 3, length + 3)) + raw
        self.cpu.mem_write(0x200005B4, bytes(ctx))
        self.cpu.reg_write(UC_ARM_REG_R0 + 3, frame.cmd)
        self.cpu.reg_write(UC_ARM_REG_R6, 0x200005B4)
        before = len(self.rf), len(self.out)
        self.run("Hook_BLE_Dispatch", self.spec.ble_cleanup)
        if before != (len(self.rf), len(self.out)):
            raise AssertionError("ISR performed I/O")
        if tick:
            self.tick()

    def native(self, frame):
        for b in frame:
            self.cpu.reg_write(UC_ARM_REG_R0, b)
            self.run("wait_byte")
        self.run("dispatch")
        self.tick()

    def colors(self):
        return [
            (g, key, v)
            for cmd, g, key, v in self.rf
            if cmd == 0xA9 and key in (0xC3, 0xD8)
        ]


def timeline(count=2, play=True):
    return [
        c.frame
        for c in compile_program_json(
            {
                "query_status": False,
                "timeline": {
                    "auto_play": play,
                    "steps": [
                        {
                            "brands": ["godox_24g"],
                            "gid": i,
                            "cct_k": 1800 + i * 100,
                            "flash_cct_k": 10000 - i * 100,
                            "dur_ms": 5,
                            "dim": 75,
                        }
                        for i in range(count)
                    ],
                },
            }
        )
    ]


class SplitLighting(unittest.TestCase):
    def test_native_five_images(self):
        from verify_hss import _original

        from devices import load

        for d in ("x3pro", "x3pron", "x3pros", "x3proo", "x3prof"):
            with self.subTest(d=d):
                m = load(d)
                spec = lp.SPECS[lp.resolve_ver_id(d)]
                source = _original(d)
                for groups in (False, True):
                    plain = m.apply(source, 0x4321, options={"group_controls": groups})[0]
                    for va in (spec.hook_ble_disp, spec.hook_rf2_bw, spec.hook_main_5ms, lp.INJ_BASE):
                        i = va - m.SPEC.base
                        self.assertEqual(plain[i:i+4], source[i:i+4])
                    for va, before, after, _ in lp.modeling_regions(spec.ver_id):
                        i = va - m.SPEC.base
                        self.assertEqual(plain[i:i+len(after)], after)
                data = m.apply(source, 0x4321, options={"group_controls": True, "led_mgr": True})[0]
                e = Engine(spec, data)
                frames = timeline()
                e.native(frames[0])
                corrupt = bytearray(frames[1])
                corrupt[-1] ^= 1
                e.native(corrupt)
                self.assertEqual(e.read(lp.dual.RECEIVED), bytes(1))
                self.assertEqual([x.cmd for x in e.out if x.is_ack], [0xBD])
                e.native(frames[2])
                e.native(frames[-1])
                self.assertFalse(e.rf)
                e.out.clear()
                for frame in frames:
                    e.native(frame)
                e.tick(2)
                self.assertEqual([x.cmd for x in e.out if x.is_ack], [0xBD] * 4)
                self.assertEqual(
                    e.colors(),
                    [(0, 0xD8, 18), (0, 0xC3, 100), (1, 0xD8, 19), (1, 0xC3, 99)],
                )

    def test_frames(self):
        old = compile_program_json(
            {
                "query_status": False,
                "timeline": {
                    "steps": [
                        {"gid": 10, "cct_k": 2700, "dim": 30, "brands": ["godox_24g"]}
                    ]
                },
            }
        )
        self.assertEqual([cmd.frame[1] for cmd in old], [0xB4, 0xB3, 0xB4])
        self.assertEqual(
            old[1].frame, uart.B3TimelineWriteStep(0, 1, 10, 1, 30, 27).encode()
        )
        for raw in timeline(16):
            self.assertLessEqual(len(raw), 20)
            self.assertEqual(
                uart.decode_ext_payload(uart.decode_frame(raw)).encode(), raw
            )
        for bad in (-1, 17, 1799, 1850, 10500, False):
            with self.assertRaises(ValueError):
                compile_program_json(
                    {
                        "timeline": {
                            "steps": [{"brands": ["godox_24g"], "flash_cct_k": bad}]
                        }
                    }
                )
        for bad in (
            bytes([0x14]),
            bytes([0x24, 1, 3, 1]),
            bytes([0x11, 1, 10, 1, 45, 60, 1, 17]),
        ):
            with self.assertRaises(ValueError):
                uart.decode_ext_payload(uart.decode_frame(uart.encode_frame(0xBD, bad)))

    def test_realtime(self):
        for name, spec in lp.SPECS.items():
            with self.subTest(device=name):
                e = Engine(spec)
                live = uart.B1RealtimeLightCtrl(1, 12, 1, 42, 33)
                for flash in (100, 0, 18, None):
                    e.rf.clear()
                    src = live if flash is None else uart.BDLighting(live, flash)
                    e.send(src.encode())
                    want = [(12, 0xD8, 33)]
                    if flash != 0:
                        want.append((12, 0xC3, 33 if flash is None else flash))
                    self.assertEqual(e.colors(), want)
                    self.assertEqual(e.out[-1].payload[5], 33)
                e.rf.clear()
                e.send(
                    uart.BDLighting(
                        uart.B1RealtimeLightCtrl(1, 12, 0, 42, 33), 70
                    ).encode()
                )
                self.assertEqual(e.colors(), [])
                self.assertNotIn((0xA9, 12, 0xD3, 1), e.rf)

    def test_timeline_and_legacy_reuse(self):
        for name, spec in lp.SPECS.items():
            with self.subTest(device=name):
                e = Engine(spec)
                frames = timeline(16)
                for raw in frames[:-1]:
                    e.send(raw)
                self.assertEqual(e.read(lp.OFF_TL_STATE), bytes([0]))
                self.assertEqual(e.rf, [])
                e.send(frames[-1])
                e.tick(15)
                self.assertEqual(
                    e.colors(),
                    [
                        item
                        for g in range(16)
                        for item in ((g, 0xD8, 18 + g), (g, 0xC3, 100 - g))
                    ],
                )
                self.assertEqual(e.read(lp.OFF_TL_STATE), b"\0")
                e.rf.clear()
                e.send(frames[-1])
                self.assertFalse(e.rf)
                e.send(
                    uart.B3TimelineWriteStep(0, 1, 12, 1, 80, 43, dur_ticks=1).encode(
                        length=12
                    )
                )
                e.send(uart.B4TimelineCtrl(1, 255, 1, 1).encode())
                self.assertEqual(e.colors(), [(12, 0xD8, 43), (12, 0xC3, 43)])
                e.rf.clear()
                for raw in timeline(2, play=False):
                    e.send(raw)
                self.assertFalse(e.rf)
                self.assertEqual(e.read(lp.OFF_TL_TOTAL_STEPS), b"\x02")

    def test_invalid_or_interrupted_upload(self):
        for name, spec in lp.SPECS.items():
            with self.subTest(device=name):
                e = Engine(spec)
                old = e.read(lp.OFF_STEPS_BASE, 256)
                begin, first, second, commit = timeline()
                for middle in (
                    [],
                    [second, first],
                    [first],
                    [first, first, second],
                    [first, second, uart.encode_frame(0xBD, b"\x23")],
                    [first, uart.encode_frame(0xBD, second[3:-2] + b"\x11")],
                ):
                    for raw in (begin, *middle, commit):
                        e.send(raw, tick=False)
                    e.tick()
                    self.assertEqual(e.read(lp.OFF_STEPS_BASE, 256), old)
                    self.assertFalse(e.rf)
                for raw in timeline(16):
                    e.send(raw, tick=False)
                e.tick()
                self.assertEqual(e.read(lp.OFF_STEPS_BASE, 256), old)
                self.assertFalse(e.rf)

    def test_pulse(self):
        for name, spec in lp.SPECS.items():
            with self.subTest(device=name):
                e = Engine(spec)
                e.send(uart.encode_frame(0xB0, bytes([7, 1, 1, 1])))
                for split in (True, False):
                    e.rf.clear()
                    cfg = {
                        "pulse_ms": 30,
                        "peak_dim": 90,
                        "base_dim": 15,
                        "peak_cct_k": 6200,
                        "base_cct_k": 2800,
                    }
                    if split:
                        cfg.update(peak_flash_cct_k=3700, base_flash_cct_k=4300)
                    e.send(compile_program_json({"flash_sync": cfg})[0].frame)
                    e.cpu.reg_write(UC_ARM_REG_R0, 9)
                    e.run("Hook_RF_Send2B")
                    e.tick(9)
                    self.assertEqual(
                        e.colors(),
                        [
                            (10, 0xD8, 62),
                            (10, 0xC3, 37 if split else 62),
                            (10, 0xD8, 28),
                            (10, 0xC3, 43 if split else 28),
                        ],
                    )


if __name__ == "__main__":
    unittest.main()
