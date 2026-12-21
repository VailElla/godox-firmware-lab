"""X1T-F/O compact Fn menu and final A9 policy. No changes to the radio driver."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from zlib import crc32

from common import normalize_options
from dfuse import unpack_dfu

from families import cm0_dfuse as thumb
from families import x1t_panel_code as asm
from families.panel_image import BASE, LIMIT, resize

RAM = 0x20000D80
SIZE = 848
TRAILER = 80
TAG = b"X1M1"


def flags(opts):
    return (
        1
        | (int(opts["unlock_1024"]) << 1)
        | (int(opts["overdrive_11"]) << 2)
        | (int(opts["anti_replay"]) << 3)
        | ((int(opts["tx_id"]) if opts["anti_replay"] else 0) << 4)
    )


def detect(mask):
    return {
        "unlock_1024": bool(mask & 2),
        "overdrive_11": bool(mask & 4),
        "anti_replay": bool(mask & 8),
        "tx_id": str(mask >> 4),
    }


def rows(mask):
    # Bit, label, two choices, padding. Seven-segment masks follow the
    # device ROM so the new t/L glyphs leave all old characters intact.
    choices = (
        (1, 0xE1, 0xA1, 0xCB, 0xE1, 0xA1, 0x06, 0),  # tL St/L1
        (2, 0xA1, 0x63, 0xAF, 0xE8, 0xAF, 0x62, 0),  # Lo OF/On
        (4, 0x63, 0x67, 0xAF, 0xE8, 0xAF, 0x62, 0),  # od OF/On
    )
    return b"".join(bytes(r) for r in choices if mask & r[0])


@dataclass(frozen=True)
class Panel:
    spec: object
    e: object

    def hooks(self):
        e = self.e
        return {
            "render": e.cfn_disp_va + 14,
            "dec": e.kd_wrap_va - 56,
            "inc": e.ku_max_va - 10,
            "load": e.ee_load_max_va,
            "save": e.ee_save_lim_va - 16,
            "reset": e.fr_lim_va - 8,
            "wire": e.send_a9_va + 20,
            "step": e.step_up_va + 20,
            "single": e.step_up_va + 42,
            "all_down": e.all_dn_vas[0] - 4,
            "all_limit": e.all_dn_vas[2] - 4,
            "all_up_first": e.all_up_vas[0] - 2,
            "all_up_other": e.all_up_vas[1] - 2,
        }

    def replacements(self, start, mask):
        e = self.e
        last = e.cfn_count_orig + len(rows(mask)) // 8
        ops = {
            addr: thumb.t_bl(
                addr, start + asm.OFFSETS["step" if name == "single" else name]
            )
            for name, addr in self.hooks().items()
        }
        ops.update(
            {
                e.kd_wrap_va: bytes([last]),
                e.ku_wrap_va: bytes([last]),
                e.all_dn_vas[0]: thumb.t_nop(),
                e.all_dn_vas[2]: thumb.t_nop(),
            }
        )
        # C.Fn-05 always shows the two native minima, including in a
        # build that also supports 1/1024. Lo temporarily extends both.
        for off, digit in ((10, 2), (18, 5), (26, 6)):
            ops[e.cfn_disp_05_va + off] = bytes([digit])
        return ops

    def install(self, data, mask, report=None):
        body = bytearray(unpack_dfu(data)["payload"])
        start = BASE + len(body)
        if (
            len(data) != self.spec.dfu_size
            or start % 4
            or start + SIZE > LIMIT
            or len(asm.CODE) > SIZE - TRAILER
        ):
            raise ValueError("X1T extension exceeds the application range")
        hooks = self.hooks()
        e = self.e

        def original(addr, n=4):
            return bytes(body[addr - BASE : addr - BASE + n])

        def call(name):
            site = hooks[name]
            target = thumb._xpro_decode_bl(original(site), site)
            if not BASE <= target < start or thumb.t_bl(site, target) != original(site):
                raise ValueError(f"Unexpected X1T {name} branch")
            return target | 1

        for name, expected in {
            "dec": "ab7dc45c",
            "inc": "cc5c5e37",
            "save": "295d8842",
            "all_down": "525c0bd0",
            "all_limit": "012806d0",
            "all_up_first": "095c",
            "all_up_other": "1a5c",
        }.items():
            if original(hooks[name], len(expected) // 2) != bytes.fromhex(expected):
                raise ValueError(f"Unexpected X1T {name} site")
        if (
            call("render") != e.lcd_draw_char | 1
            or call("step") != call("single")
            or call("step") != (e.step_up_va + 52) | 1
        ):
            raise ValueError("X1T renderer or step engine changed")

        def literal(site, opcode):
            n, op = original(site, 2)
            if op != opcode:
                raise ValueError("Unknown X1T literal load")
            return int.from_bytes(original(((site + 4) & ~3) + 4 * n), "little")

        profile = {
            "draw": call("render"),
            "set": e.lcd_set_seg | 1,
            "index": e.cfn_cur_item_va,
            "blink": literal(e.cfn_disp_va + 54, 0x48),
            "first": e.cfn_count_orig + 1,
            "count": len(rows(mask)) // 8,
            "state": RAM,
            "max": call("load"),
            "reset": call("reset"),
            "features": mask & 7,
            "settings": self.spec.settings_base,
            "step": call("step"),
            "buffer": literal(e.send_a9_va + 4, 0x4B),
            "radio": call("wire"),
        }
        code = bytearray(asm.CODE)
        for name, value in profile.items():
            struct.pack_into("<I", code, asm.OFFSETS["cfg_" + name], value)
        pos = asm.OFFSETS["cfg_rows"]
        code[pos : pos + len(rows(mask))] = rows(mask)
        saved = bytearray(
            TAG + bytes([mask, mask ^ 255]) + struct.pack("<I", crc32(body))
        )
        for addr, new in self.replacements(start, mask).items():
            old = original(addr, len(new))
            saved.extend(old)
            body[addr - BASE : addr - BASE + len(new)] = new
            if report is not None:
                report.append(
                    {
                        "addr": addr,
                        "offset": addr - BASE,
                        "desc": "X1T C.Fn / A9",
                        "before": old.hex(" "),
                        "after": new.hex(" "),
                    }
                )
        if len(saved) > TRAILER:
            raise ValueError("X1T rollback metadata overflow")
        if report is not None:
            report.append(
                {
                    "addr": start,
                    "offset": len(body),
                    "desc": "C.Fn TTL TX / LOW / OD",
                    "before": "",
                    "after": f"+{SIZE} B",
                }
            )
        return resize(
            data,
            bytes(
                body
                + code.ljust(SIZE - TRAILER, b"\xff")
                + saved.ljust(TRAILER, b"\xff")
            ),
        )

    def restore(self, data):
        if len(data) != self.spec.dfu_size + SIZE:
            raise ValueError("X1T image length changed")
        payload = unpack_dfu(data)["payload"]
        body = bytearray(payload[:-SIZE])
        saved = payload[-TRAILER:]
        mask = saved[4]
        if saved[:4] != TAG or mask ^ saved[5] != 255 or not mask & 1 or mask > 63:
            raise ValueError("Invalid X1T menu header")
        pos = 10
        for addr, new in self.replacements(BASE + len(body), mask).items():
            body[addr - BASE : addr - BASE + len(new)] = saved[pos : pos + len(new)]
            pos += len(new)
        if crc32(body) != struct.unpack_from("<I", saved, 6)[0]:
            raise ValueError("Invalid X1T menu backup")
        return resize(data, bytes(body)), mask

    def apply(self, data, key, options):
        opts = normalize_options(self.spec.device, options)
        raw, report = thumb.apply_model(self.spec, data, key, options=opts)
        return self.install(raw, flags(opts), report), report

    def verify(self, patched, key, options):
        if len(patched) == self.spec.dfu_size:
            return thumb.verify_model(self.spec, patched, key, options=options)
        try:
            data, mask = self.restore(patched)
            opts = normalize_options(
                self.spec.device, detect(mask) | dict(options or {})
            )
            if flags(opts) != mask or self.install(data, mask) != patched:
                raise ValueError("X1T menu, hooks or selected options differ")
        except (ValueError, IndexError, AssertionError, struct.error) as exc:
            return [(False, str(exc))]
        return thumb.verify_model(self.spec, data, key, options=opts) + [
            (True, "X1T C.Fn TX / LOW / OD")
        ]
