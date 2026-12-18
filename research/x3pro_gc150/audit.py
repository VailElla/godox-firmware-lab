"""复核五版 X3 Pro 原版应用。只执行离线仿真，在 UART 发送入口前停止。"""

import hashlib
import json
import os
import re
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R6,
    UC_ARM_REG_SP,
)

ROOT = Path(__file__).resolve().parents[2]
FIRMWARE_ROOT = Path(os.environ.get("LIGHT_FIRMWARE_ROOT", ROOT))
sys.path.insert(0, str(ROOT / "keypatch"))
sys.path.insert(0, str(ROOT / "ble_bridge"))
import x3pro_led_prog as fw

INDEX = json.loads((ROOT / "studio/official_sources.json").read_text())
BASE = fw.FLASH_BASE
END = 0x081FFF00
# push {r4,r5}, cmp r0,#6, bhi, tbb [pc,r0], 已核实的七项跳转表
DISPATCH = bytes.fromhex("30b4062805d8dfe800f0472e0404041e06")
# 校验收到的帧前，r6 指向接收状态，ldrb r2,[r6,#4] 读取长度。
RX_STATE = 0x200005B4
CRC_ENTRY = bytes.fromhex("3279002a00f0")
GBL_HEADER = struct.pack("<I", 0x03A617EB)


def direct_branches(raw):
    """枚举半字对齐的 Thumb-2 BL 和无条件 B.W。跳过间接调用和条件分支。"""
    pattern = rb"(?s)(?=.[\xf0-\xf7].[\x90-\x9f\xb0-\xbf\xd0-\xdf\xf0-\xff])"
    for match in re.finditer(pattern, raw):
        off = match.start()
        if off % 2:
            continue
        a, b = struct.unpack_from("<HH", raw, off)
        sign = (a >> 10) & 1
        i1 = 1 ^ sign ^ ((b >> 13) & 1)
        i2 = 1 ^ sign ^ ((b >> 11) & 1)
        delta = (i1 << 23) | (i2 << 22) | ((a & 1023) << 12) | ((b & 2047) << 1)
        yield BASE + off, BASE + off + 4 + delta - (sign << 24)


def simulate(cpu, spec, entry, *, selector=0, frame=None):
    cpu.reg_write(UC_ARM_REG_LR, END | 1)
    cpu.reg_write(UC_ARM_REG_SP, 0x2001FE00)
    cpu.reg_write(UC_ARM_REG_R0, selector)
    if frame is not None:
        cpu.reg_write(UC_ARM_REG_R6, RX_STATE)
        cpu.mem_write(RX_STATE, bytes((4, 0, 0, 0, len(frame) - 1)) + frame)
    cpu.emu_start(entry | 1, 0, count=300)
    pc = cpu.reg_read(UC_ARM_REG_PC)
    if pc == END:
        return b""
    if pc != spec.hal_uart_transmit or cpu.reg_read(UC_ARM_REG_R0) != spec.huart2:
        raise ValueError(f"{spec.short_id} 仿真路径有差异 {pc:#x}")
    return bytes(cpu.mem_read(cpu.reg_read(UC_ARM_REG_R1), cpu.reg_read(UC_ARM_REG_R2)))


def load_firmware(spec):
    raw = Path(fw.find_official_firmware(spec, root=str(FIRMWARE_ROOT))).read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if not sha == spec.orig_sha256 == INDEX[spec.device_dir]["sha256"]:
        raise ValueError(f"{spec.short_id} 与两个原版哈希记录不符")
    return raw


def check(spec):
    raw = load_firmware(spec)
    if raw.count(DISPATCH) != 1:
        raise ValueError("调度入口不唯一")
    entry = BASE + raw.index(DISPATCH)
    refs = list(direct_branches(raw))
    tx = [pc for pc, target in refs if target == spec.hal_uart_transmit]
    if len(tx) != 3 or tx[-1] != spec.hook_ble_disp - 6:
        raise ValueError(f"UART 发送路径变化 {tx}")
    callers = [pc - BASE for pc, target in refs if target == entry]
    if len(callers) != 2 or any(
        raw[pc - 4 : pc] != bytes.fromhex("05201370")
        and raw[pc - 2 : pc] != bytes.fromhex("0620")
        for pc in callers
    ):
        raise ValueError("发送函数参数发生变化")
    commands = [
        5 if raw[pc - 4 : pc] == bytes.fromhex("05201370") else 6 for pc in callers
    ]
    if sorted(commands) != [5, 6]:
        raise ValueError("两处调用与 05 / 06 不符")
    crc = BASE + raw.index(CRC_ENTRY, entry - BASE, tx[-1] - BASE)
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.mem_map(BASE, 0x1E0000)
    cpu.mem_map(0x20000000, 0x20000)
    cpu.mem_write(BASE, raw)
    cpu.ctl_exits_enabled(True)
    cpu.ctl_set_exits((END, spec.hal_uart_transmit))
    results = [simulate(cpu, spec, entry, selector=n) for n in range(7)]
    expected = [fw.build_uart_frame(0xE0, bytes([n, 0])) for n in (0, 1)]
    expected += [b""] * 3 + [fw.build_uart_frame(0xE1, bytes([n])) for n in (5, 6)]
    if results != expected:
        raise ValueError(f"调度结果不符 {results}")
    # 从 CRC 校验入口喂入合成帧，只覆盖校验和应答，不验证整个 BLE 收包过程。
    responses = []
    for kind, payload in ((0xA0, bytes(10)), (0xA1, bytes(16)), (0xC1, b"GDBH-1234")):
        sample = fw.build_uart_frame(kind, payload)
        reply = simulate(cpu, spec, crc, frame=sample)
        if reply != sample[:2]:
            raise ValueError(f"应答不符 {reply.hex()}")
        responses.append(reply.hex())
    print(
        f"{spec.short_id} {INDEX[spec.device_dir]['version']}  SHA-256 OK  "
        f"UART2 {' '.join(f'{pc:08x}' for pc in tx)}  GBL头 {raw.count(GBL_HEADER)}"
    )
    return [result.hex() or "-" for result in results], responses


if __name__ == "__main__":
    reports = [check(s) for s in fw.SPECS.values()]
    if len(reports) != 5 or any(report != reports[0] for report in reports):
        raise ValueError("各版结果不同")
    print("选择号 0–6（直接调用仅见 5、6）", *reports[0][0])
    print("三种合成输入的应答", *reports[0][1])
    print("5 版共 50 个离线用例通过。仅覆盖上述应用路径，未检查模组内部固件。")
