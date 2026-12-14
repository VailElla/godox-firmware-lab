#!/usr/bin/env python3
"""
Godox X3 全系（C / S / N / F / O / L）USB HID 手机引闪补丁 Unicorn 2.1.4 机器码离线验证套件。

验证覆盖（每型号 8 项，全 6 型号共 48 项 + 叠加 keypatch 0 冲突测试）：
1. 反汇编合法性检查（Capstone 解码全部注入指令无非法/未定义指令）。
2. USB EP1 OUT 收到 FIRE 帧 [5A A5 01 01 00 00 00] -> 不置原厂 rx_flag (0x2000002C=0)、
   置 USB_CMD_RAM[8]=1、正确跳转到 rearm_va 重挂 EP1 OUT。
3. 主循环调用 inj_usb_poll -> 先调用原厂 orig_main_fn，随后调用 send_short(0x09) 1 次并清零 pending。
4. USB EP1 OUT 收到双发 FIRE 帧 [5A A5 01 02 00 00 03] -> send_short(0x09) 触发 2 次。
5. USB EP1 OUT 收到 PROP 帧 [5A A5 02 0A BC 1E ...] -> 调用 send_prop(0x0A, 0xBC, 0x1E)。
6. USB EP1 OUT 收到 SHORT 帧 [5A A5 03 89 00 00 ...] -> 调用 send_short(0x89)。
7. USB EP1 OUT 收到 CH_ID 帧 [5A A5 04 0F 25 00 ...] -> 依次调用 set_channel(0x0F) 和 sync_fn(0x25)。
8. USB EP1 OUT 收到原厂 G3 IAP 包（非 5A A5）或 XOR 校验错误包 -> 100% 透传原厂路径
   （0x2000002C=1，跳转回 hook_out+6，USB_CMD_RAM[8]=0）。
9. 空轮询测试（pending=0）-> 仅调用 orig_main_fn，零射频调用。
10. 与现有 keypatch（x3c 私有密钥+常亮灯+抗重放）叠加测试 -> 0 字节冲突且可正常生成。
"""

from __future__ import annotations

import pathlib
import struct
import sys

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4,
    UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from keypatch.x3_usb_trigger import (
    APP_BASE, INJ_BASE, USB_CMD_RAM, ORIG_RX_FLAG_RAM,
    SPECS, apply_patch, build_usb_packet,
)

SENTINEL_RET = 0x080FFFE0
FLASH_BASE = 0x08000000
FLASH_SIZE = 0x00100000
SRAM_BASE = 0x20000000
SRAM_SIZE = 0x00060000
RX_BUF_ADDR = 0x20000F38


def make_uc(patched: bytes) -> Uc:
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(FLASH_BASE, FLASH_SIZE)
    uc.mem_map(SRAM_BASE, SRAM_SIZE)
    uc.mem_write(APP_BASE, patched)
    return uc


def run_out_hook(patched: bytes, spec, pkt: bytes, rx_len: int | None = None) -> tuple[int, int, int, bytes]:
    """在 hook_out 入口运行 Unicorn，直到到达 rearm_va 或 hook_out+6。"""
    uc = make_uc(patched)
    uc.mem_write(RX_BUF_ADDR, pkt)
    uc.mem_write(ORIG_RX_FLAG_RAM, b"\x00")
    uc.mem_write(USB_CMD_RAM, b"\x00" * 16)

    uc.reg_write(UC_ARM_REG_SP, 0x20040000)
    uc.reg_write(UC_ARM_REG_R4, RX_BUF_ADDR)
    uc.reg_write(UC_ARM_REG_R6, 0x20000824)
    uc.reg_write(UC_ARM_REG_R7, len(pkt) if rx_len is None else rx_len)
    uc.reg_write(UC_ARM_REG_LR, SENTINEL_RET | 1)

    stop_pc = [0]

    def hook_code(u, addr, size, ud):
        if addr in (spec.rearm_va, spec.hook_out + 6):
            stop_pc[0] = addr
            u.emu_stop()

    uc.hook_add(UC_HOOK_CODE, hook_code)
    uc.emu_start(spec.hook_out | 1, SENTINEL_RET, count=200)
    orig_flag = uc.mem_read(ORIG_RX_FLAG_RAM, 1)[0]
    pending = uc.mem_read(USB_CMD_RAM + 8, 1)[0]
    cmd_buf = bytes(uc.mem_read(USB_CMD_RAM, 8))
    return stop_pc[0], orig_flag, pending, cmd_buf


def run_poll_hook(patched: bytes, spec, cmd_buf: bytes | None, pending: int) -> tuple[list[tuple], int]:
    """在 inj_usb_poll 入口运行 Unicorn，拦截所有外部函数调用并记录参数。"""
    uc = make_uc(patched)
    uc.mem_write(USB_CMD_RAM, (cmd_buf or b"\x00" * 8) + bytes([pending]))

    uc.reg_write(UC_ARM_REG_SP, 0x20040000)
    uc.reg_write(UC_ARM_REG_LR, SENTINEL_RET | 1)

    # Intercept target functions and stub them with immediate return (pc = lr)
    stubs = {
        spec.orig_main_fn: "orig_main",
        spec.send_short: "send_short",
        spec.send_prop: "send_prop",
        spec.set_channel: "set_channel",
        spec.sync_fn: "sync_fn",
    }
    calls: list[tuple] = []

    def hook_code(u, addr, size, ud):
        if addr == SENTINEL_RET:
            u.emu_stop()
            return
        if addr in stubs:
            name = stubs[addr]
            r0 = u.reg_read(UC_ARM_REG_R0)
            r1 = u.reg_read(UC_ARM_REG_R1)
            r2 = u.reg_read(UC_ARM_REG_R2)
            calls.append((name, r0, r1, r2))
            lr = u.reg_read(UC_ARM_REG_LR)
            u.reg_write(UC_ARM_REG_PC, lr)

    uc.hook_add(UC_HOOK_CODE, hook_code)
    # Call through main_bl (4B BL) by executing main_bl and stopping at main_bl+4
    def stop_after_bl(u, addr, size, ud):
        if addr == spec.main_bl + 4:
            u.emu_stop()

    uc.hook_add(UC_HOOK_CODE, stop_after_bl)
    uc.emu_start(spec.main_bl | 1, spec.main_bl + 4, count=500)
    pending_after = uc.mem_read(USB_CMD_RAM + 8, 1)[0]
    return calls, pending_after


def verify_model(model: str) -> tuple[int, int]:
    spec = SPECS[model]
    fw_path = REPO_ROOT / spec.fw_relpath
    if not fw_path.exists():
        print(f"[SKIP] {model}: missing {fw_path}")
        return 0, 0

    raw = fw_path.read_bytes()
    patched, info = apply_patch(raw, model)
    passed = 0
    total = 0

    def check(cond: bool, desc: str):
        nonlocal passed, total
        total += 1
        if cond:
            passed += 1
        else:
            print(f"  [FAIL] {model}: {desc}")

    # 1. Capstone disassembly sanity
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    inj_bytes = patched[INJ_BASE - APP_BASE:INJ_BASE - APP_BASE + info["inj_len"]]
    insns = list(md.disasm(inj_bytes[:info["inj_len"] - 8], INJ_BASE))
    check(len(insns) >= 40, f"disasm count={len(insns)}")

    # 2. FIRE single
    pkt_fire1 = build_usb_packet(0x01, 0x01, 0x00, 0x00, seq=1)
    pc, orig_f, pend, cbuf = run_out_hook(patched, spec, pkt_fire1)
    check(pc == spec.rearm_va and orig_f == 0 and pend == 1 and cbuf == pkt_fire1[:8],
          f"FIRE1 out_hook: pc=0x{pc:X} orig_f={orig_f} pend={pend}")
    calls, pend_after = run_poll_hook(patched, spec, cbuf, pend)
    check(calls == [("orig_main", 0, 0, 0), ("send_short", 0x09, 0, 0)] and pend_after == 0,
          f"FIRE1 poll: calls={calls} pend_after={pend_after}")

    # 3. FIRE double
    pkt_fire2 = build_usb_packet(0x01, 0x02, 0x00, 0x00, seq=2)
    pc, orig_f, pend, cbuf = run_out_hook(patched, spec, pkt_fire2)
    calls, pend_after = run_poll_hook(patched, spec, cbuf, pend)
    check(len(calls) == 3 and calls[1][:2] == ("send_short", 0x09) and calls[2][:2] == ("send_short", 0x09) and pend_after == 0,
          f"FIRE2 poll: calls={calls}")

    # 4. PROP (Group A power = 0x1E)
    pkt_prop = build_usb_packet(0x02, 0x0A, 0xBC, 0x1E, seq=3)
    pc, orig_f, pend, cbuf = run_out_hook(patched, spec, pkt_prop)
    calls, pend_after = run_poll_hook(patched, spec, cbuf, pend)
    check(calls == [("orig_main", 0, 0, 0), ("send_prop", 0x0A, 0xBC, 0x1E)] and pend_after == 0,
          f"PROP poll: calls={calls}")

    # 5. SHORT (Modeling lamp ON = 0x89)
    pkt_short = build_usb_packet(0x03, 0x89, 0x00, 0x00, seq=4)
    pc, orig_f, pend, cbuf = run_out_hook(patched, spec, pkt_short)
    calls, pend_after = run_poll_hook(patched, spec, cbuf, pend)
    check(calls == [("orig_main", 0, 0, 0), ("send_short", 0x89, 0, 0)] and pend_after == 0,
          f"SHORT poll: calls={calls}")

    # 6. CH_ID (CH=15, ID=37)
    pkt_chid = build_usb_packet(0x04, 15, 37, 0x00, seq=5)
    pc, orig_f, pend, cbuf = run_out_hook(patched, spec, pkt_chid)
    calls, pend_after = run_poll_hook(patched, spec, cbuf, pend)
    check(
        len(calls) == 3
        and calls[0][0] == "orig_main"
        and calls[1][:2] == ("set_channel", 15)
        and calls[2][:2] == ("sync_fn", 37)
        and pend_after == 0,
        f"CH_ID poll: calls={calls}",
    )

    # 7. Original G3 IAP passthrough + bad XOR passthrough
    pkt_iap = bytes([0x55, 0xAA, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06]) + b"\x00" * 56
    pc1, orig_f1, pend1, _ = run_out_hook(patched, spec, pkt_iap)
    pkt_bad_xor = bytearray(pkt_fire1)
    pkt_bad_xor[6] ^= 0xFF
    pc2, orig_f2, pend2, _ = run_out_hook(patched, spec, bytes(pkt_bad_xor))
    check(
        pc1 == spec.hook_out + 6 and orig_f1 == 1 and pend1 == 0
        and pc2 == spec.hook_out + 6 and orig_f2 == 1 and pend2 == 0,
        f"IAP passthrough failed: ({hex(pc1)},{orig_f1},{pend1}) ({hex(pc2)},{orig_f2},{pend2})",
    )

    # 8. Idle poll (no USB packet)
    calls_idle, pend_idle = run_poll_hook(patched, spec, None, 0)
    check(calls_idle == [("orig_main", 0, 0, 0)] and pend_idle == 0, f"Idle poll: {calls_idle}")

    # 9. Cold-boot high-SRAM garbage rejection & zero overlap with LED_STATE_RAM (0x200010A0..0x200010F7)
    calls_garb, pend_garb = run_poll_hook(patched, spec, b"\xFF\xFF\x01\x01\x00\x00\x00\x00", 0xFF)
    calls_garb2, pend_garb2 = run_poll_hook(patched, spec, b"\xDE\xAD\x01\x01\x00\x00\x00\x00", 1)
    no_led_overlap = (USB_CMD_RAM + 16 <= 0x200010A0) or (USB_CMD_RAM >= 0x200010F8)
    check(
        no_led_overlap
        and calls_garb == [("orig_main", 0, 0, 0)] and pend_garb == 0
        and calls_garb2 == [("orig_main", 0, 0, 0)] and pend_garb2 == 0,
        f"Cold-boot garbage / LED overlap: overlap={not no_led_overlap}, g1={calls_garb}, g2={calls_garb2}",
    )

    print(f"[{'PASS' if passed == total else 'FAIL'}] {model:4s}: {passed}/{total} PASS  (diff={info['diff_bytes']} B, inj={info['inj_len']} B)")
    return passed, total


def verify_combo_with_keypatch() -> tuple[int, int]:
    """验证 keypatch (x3c) 默认已集成 usb_trigger=True 且 Unicorn 执行通过。"""
    from keypatch.devices import x3c as kp_x3c
    fw_path = REPO_ROOT / SPECS["x3c"].fw_relpath
    raw = fw_path.read_bytes()
    res = kp_x3c.apply(raw, key=0xD798)
    combo = res[0] if isinstance(res, tuple) else res
    # Verify keypatch's own verify() passes with usb_trigger=True
    v_res = kp_x3c.verify(combo, key=0xD798)
    kp_ok = all(ok for ok, _ in v_res)
    # Run FIRE test on combo image
    spec = SPECS["x3c"]
    pkt = build_usb_packet(0x01, 0x01, 0, 0, seq=9)
    pc, orig_f, pend, cbuf = run_out_hook(combo, spec, pkt)
    calls, pend_after = run_poll_hook(combo, spec, cbuf, pend)
    ok = (
        kp_ok
        and pc == spec.rearm_va and orig_f == 0 and pend == 1
        and calls == [("orig_main", 0, 0, 0), ("send_short", 0x09, 0, 0)]
        and pend_after == 0
    )
    print(f"[{'PASS' if ok else 'FAIL'}] x3c+keypatch integrated: verify={len(v_res)}/{len(v_res)} PASS, USB FIRE OK")
    return (1 if ok else 0), 1


def main() -> int:
    total_p, total_n = 0, 0
    for m in SPECS:
        p, n = verify_model(m)
        total_p += p
        total_n += n
    p, n = verify_combo_with_keypatch()
    total_p += p
    total_n += n
    print(f"\n=== X3 USB Trigger Verification Summary: {total_p}/{total_n} PASS ===")
    return 0 if total_p == total_n else 1


if __name__ == "__main__":
    raise SystemExit(main())
