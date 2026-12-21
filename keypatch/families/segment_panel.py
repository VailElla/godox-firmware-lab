"""Four independent C.Fn preferences for TT350 / V350.

Keep the family builder and verifier authoritative for the original region.
The extension stores the displaced instructions, so the same verifier can
also inspect a finished image without the original DFU on disk.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from zlib import crc32

from cm0_dfuse_native_ttl import _MODEL_SPECS, NTTL_RAM_ADDR
from common import normalize_options
from dfuse import calc_crc, unpack_dfu

from families import cm0_dfuse as thumb
from families import segment_panel_code as asm

BASE = 0x08003000
LIMIT = 0x08010000
RAM = 0x20000F80
SIZE = 800
TRAILER = 60
TAG = b"SG03"
FEATURES = {
    "native_ttl": 1,
    "unlock_1024": 4,
    "overdrive_11": 8,
    "anti_replay": 16,
    "ui_redesign": 32,
}


def flags(opts):
    # One build option supplies both codecs. Their runtime preferences are independent.
    return (
        (2 if opts["native_ttl"] else 0)
        | sum(bit for name, bit in FEATURES.items() if opts[name])
        | int(opts["tx_id"]) << 6
    )


def detect(value):
    return {name: bool(value & bit) for name, bit in FEATURES.items()} | {
        "tx_id": str(value >> 6)
    }


def rows(value, p):
    # mask / name / off value / on value / padding. No holes for omitted features.
    entries = (
        (1, 21, 27, 5, 21, 27, 1, 0),  # tL St/L1
        (2, 31 if p else 30, 27, 10, 0, 5, 21, 0),  # rL A0/St
        (4, 27, 25, 0, 15, 0, 26, 0),  # Lo OF/On
        (8, 25, 13, 0, 15, 0, 26, 0),  # od OF/On
    )
    return b"".join(bytes(row) for row in entries if row[0] & value)


def resize(data, payload):
    """Change only one single-element G2 image. Preserve its prefix and suffix."""
    info = unpack_dfu(data)
    if (
        info["payload_offset"] != 293
        or info["base_addr"] != BASE
        or info["payload_size"] + 309 != len(data)
        or len(info["targets"]) != 1
        or len(info["targets"][0]["elements"]) != 1
    ):
        raise ValueError("Unexpected segment display DFU profile")
    out = bytearray(data[:293] + payload + data[-16:])
    for addr, size in (
        (6, len(out) - 16),
        (277, len(payload) + 8),
        (289, len(payload)),
    ):
        struct.pack_into("<I", out, addr, size)
    struct.pack_into("<I", out, len(out) - 4, calc_crc(out[:-4]))
    if unpack_dfu(out)["payload"] != payload:
        raise ValueError("DFU element length mismatch")
    return bytes(out)


@dataclass(frozen=True)
class Panel:
    spec: object
    controls: object

    @property
    def did(self):
        return self.spec.device["id"]

    @property
    def p(self):
        return self.did == "tt350p"

    @property
    def size(self):
        return self.spec.image_size if self.p else self.spec.dfu_size

    def payload(self, data):
        return data if self.p else unpack_dfu(data)["payload"]

    def emit(self, data, image):
        return bytes(image) if self.p else resize(data, bytes(image))

    def sites(self, value):
        """Return logical hook sites in the same order for installation and undo."""
        e, p = self.controls, self.p
        o, c = self.did.endswith("o"), self.did.endswith("c")
        tx = _MODEL_SPECS[self.did]["send_prop"]
        dec, inc = (0x080096A0, 0x08008BAC) if p else (e.dec_wrap, e.inc_wrap)
        ops = {
            "dec_wrap": dec,
            "inc_wrap": inc,
            "render": (e._CFN_DISP_ENTRY if p else e.cfn_disp_entry) + 14,
            "dec": 0x080046DA if p else dec - (44 if o else 36),
            "inc": inc - 36,
            "wire": tx + 20,
            "receive": (e._RF_A9_ENTRY if p else e.a9_entry) + 2,
        }
        if p:
            # The P variant serializes a pending OD request one call later
            # than the DfuSe variants. Guard the actual radio call.
            if value & 8:
                ops["wire"] = e._CAVE_KUL_START + 36
            ops.update(
                save_p=e._FLASH_SAVE_CALL1,
                save_p2=e._FLASH_SAVE_CALL2,
                load_p=0x0800AB4E,
                reset=e._FACTORY_RST_HOOK,
            )
        else:
            ops.update(
                ee_load=e.ee_loop_addrs[1] - 14,
                ee_store=e.ee_save_va + (34 if e.ee_save_extra_bne else 28),
                reset=e.ee_loop_addrs[0] - 8,
            )
        if value & 12:
            ops.update(
                down=e._KD_M if p else e.kd_m,
                up=e._KU_M if p else e.ku_m + (0 if c else 2),
            )
        return ops

    def install(self, data, value, report=None):
        body = bytearray(self.payload(data))
        start = BASE + len(body)
        if (
            len(data) != self.size
            or start % 4
            or start + SIZE > LIMIT
            or len(asm.CODE) > SIZE - TRAILER
        ):
            raise ValueError("Segment panel would exceed the application window")
        ops = self.sites(value)
        e, p = self.controls, self.p
        first = 7 if p else len(self.spec.cfn_max_table) + 3
        c, n = self.did.endswith("c"), self.did.endswith("n")
        table = rows(value, p)
        code = bytearray(asm.CODE)
        names = asm.OFFSETS

        def put(name, data):
            ix = names[name]
            code[ix : ix + len(data)] = data

        def old(name):
            pos = ops[name] - BASE
            return bytes(body[pos : pos + 4])

        def call(name):
            site = ops[name]
            target = thumb._xpro_decode_bl(old(name), site)
            if thumb.t_bl(site, target) != old(name) or not BASE <= target < start:
                raise ValueError(f"{self.did} unexpected {name} call at {site:#x}")
            return target | 1

        def expect(name, expected):
            if old(name)[: len(expected)] != expected:
                raise ValueError(f"{self.did} unexpected {name} instruction")

        tx = _MODEL_SPECS[self.did]["send_prop"]
        if body[tx + 4 - BASE : tx + 6 - BASE] != b"\x05\x4b":
            raise ValueError("Unknown A9 buffer setup")
        buffer = struct.unpack_from("<I", body, ((tx + 8) & ~3) + 20 - BASE)[0]
        segment = e._SEG_SET_ADDR if p else e.seg_set
        if call("render") != segment | 1:
            raise ValueError("Unexpected segment renderer")
        cfg = {
            "segment": segment | 1,
            "digit": (e._DIGIT_DRAW_ADDR if p else e.digit_draw) | 1,
            "index": 0x2000014C if p else e.cfn_idx_addr,
            "blink": 0x20000118 if p else e.cfn_blink_addr,
            "first": first,
            "count": len(table) // 8,
            "policy": RAM,
            "telemetry": NTTL_RAM_ADDR,
            "buffer": buffer,
            "radio": call("wire"),
            "available": value & 15,
            "slave": e._SLAVE_GRP_ADDR if p else e.slave_grp_addr,
            "reset": call("reset"),
        }
        put("op_n", struct.pack("<H", 0x2300 | int(n)))
        for name in ("dec", "inc"):
            expect(name + "_wrap", bytes([first - 1]))
            put("op_" + name + "1", old(name))
        if p:
            if cfg["radio"] != e._RF_SEND_HW | 1:
                raise ValueError("Unexpected P A9 radio submission")
            cfg.update(save=call("save_p"), settings=self.spec.settings_base)
            if call("save_p2") != cfg["save"] or cfg["save"] != e._FLASH_SAVE_FN | 1:
                raise ValueError("Unexpected P settings serializer")
            expect("load_p", bytes.fromhex("2c4a0020"))
        else:
            expect("ee_store", bytes.fromhex("31788842"))
            expect("ee_load", bytes.fromhex("a854b15c" if c else "e054f15c"))
            put("op_load_index", struct.pack("<H", 0x2A00 if c else 0x2B00))
            put("op_load1", old("ee_load"))
        if value & 12:
            cfg.update(
                down=call("down"),
                up=call("up"),
                power=e._UI_MP_ADDR if p else e.ui_mp,
                od=0x20000FF0,
            )
            for name, hw in (
                ("first_group", 0x2000 if c else 0x2001),
                ("limit", 0x2400 | (56 if c else 42)),
                ("p", 0x2200 | int(p)),
                ("down_slot", 0x9900 if c else 0x9901),
                ("down_limit", 0x25FF if c else 0x2500),
                ("up_slot", 0x9900 if c else 0x9904),
                ("stride", 0x3005 if c else 0x3004),
            ):
                put("op_" + name, struct.pack("<H", hw))
        for name, word in cfg.items():
            put("cfg_" + name, struct.pack("<I", word))
        put("cfg_rows", table)
        saved = bytearray(
            TAG + bytes((value, value ^ 255)) + struct.pack("<I", crc32(body))
        )
        for name, addr in ops.items():
            off = addr - BASE
            if name.endswith("_wrap"):
                replacement = bytes([first + len(table) // 8 - 1])
            else:
                target = "save_p" if name == "save_p2" else name
                replacement = thumb.t_bl(addr, start + names[target])
            original = old(name)[: len(replacement)]
            saved.extend(original)
            body[off : off + len(replacement)] = replacement
            if report is not None:
                report.append(
                    {
                        "addr": addr,
                        "offset": off,
                        "before": original.hex(" "),
                        "after": replacement.hex(" "),
                        "desc": "C.Fn " + name,
                    }
                )
        if len(saved) > TRAILER:
            raise ValueError("Segment settings backup overflow")
        if report is not None:
            report.append(
                {
                    "addr": start,
                    "offset": len(body),
                    "before": "",
                    "after": f"+{SIZE} B",
                    "desc": "C.Fn 主控和接收偏好、扩展功率、单档 OD",
                }
            )
        return self.emit(
            data,
            body + code.ljust(SIZE - TRAILER, b"\xff") + saved.ljust(TRAILER, b"\xff"),
        )

    def restore(self, data):
        if len(data) != self.size + SIZE:
            raise ValueError("Unexpected output length")
        payload = self.payload(data)
        body = bytearray(payload[:-SIZE])
        undo = payload[-TRAILER:]
        value = undo[4]
        if undo[:4] != TAG or value ^ undo[5] != 255 or value & 3 not in (0, 3):
            raise ValueError("Damaged segment settings header")
        pos = 10
        for name, addr in self.sites(value).items():
            n = 1 if name.endswith("_wrap") else 4
            body[addr - BASE : addr - BASE + n] = undo[pos : pos + n]
            pos += n
        if crc32(body) != struct.unpack_from("<I", undo, 6)[0]:
            raise ValueError("Damaged segment settings base image")
        return self.emit(data, body), value

    def apply(self, builder, data, key, options):
        opts = normalize_options(self.spec.device, options)
        patched, report = builder(data, key, options=opts)
        return self.install(patched, flags(opts), report), report

    def verify(self, verifier, patched, key, options):
        if len(patched) == self.size:
            return verifier(patched, key, options=options)
        try:
            data, value = self.restore(patched)
            opts = normalize_options(
                self.spec.device, detect(value) | dict(options or {})
            )
            if flags(opts) != value or self.install(data, value) != patched:
                raise ValueError("C.Fn panel, hooks, or build options differ")
        except (ValueError, AssertionError, IndexError, struct.error) as exc:
            return [(False, f"C.Fn {exc}")]
        return verifier(data, key, options=opts) + [
            (True, "C.Fn TX, RX, LOW and OD profile")
        ]
