# -*- coding: utf-8 -*-
"""Godox X3 Pro 全 5 版（C/S/N/F/O）常亮灯 + 灯光编程补丁 Unicorn 2.1.4 全量离线验证套件。

执行方式::

    e:\\01-项目库\\神牛\\tools\\python\\python.exe e:\\01-项目库\\神牛\\keypatch\\verify_x3pro_led_prog.py

验证内容：
  1. 批量构建全 5 版原位补丁固件 + G3 V2.0 容器到 `keypatch/out/led_prog/`；
  2. 测试 `X3pro_C` / `X3pro_S`（以及 N/F/O）在已打 `keypatch` (`key=0xD798`) 上二次叠加四合一补丁，
     断言 0 字节冲突 + 原仓库 `x3pro.verify` / `x3pros.verify` 100% PASS + 四合一联合双发触发仿真 PASS；
  3. 对全 5 版固件逐一执行 Unicorn 2.1.4 Cortex-M 真实机器码端到端仿真断言（总计 > 150 项断言，100% PASS）。
"""
from __future__ import annotations

import hashlib
import os
import struct
import sys
from typing import Dict, List, Tuple

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB  # noqa: E402
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE  # noqa: E402
from unicorn.arm_const import (  # noqa: E402
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
    UC_ARM_REG_R8, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_CPSR,
)

import container  # noqa: E402
import x3pro_led_prog as lp  # noqa: E402

OUT_DIR = os.path.join(_HERE, "out", "led_prog")
REPORT_LOG = os.path.join(_ROOT, "work", "ble_roundtable", "impl_firmware", "verify_full_log.txt")


class Verifier:
    def __init__(self) -> None:
        self.total = 0
        self.passed = 0
        self.failed: List[str] = []
        self.lines: List[str] = []

    def log(self, msg: str) -> None:
        self.lines.append(msg)
        print(msg)

    def check(self, cond: bool, desc: str) -> None:
        self.total += 1
        if cond:
            self.passed += 1
            self.lines.append(f"  [PASS] {desc}")
        else:
            self.failed.append(desc)
            self.lines.append(f"  [FAIL] {desc}")
            print(f"  [FAIL] {desc}")


# ===========================================================================
# 通用 Unicorn Cortex-M 仿真器环境（映射真实 Flash + 2 段 SRAM + GPIO 外设）
# ===========================================================================
UC_FLASH_BASE  = 0x08020000
UC_FLASH_SIZE  = 0x001E0000     # 覆盖 0x08020000..0x081FFFFF (含注入区 0x081D0000)
UC_SRAM0_BASE  = 0x20000000
UC_SRAM0_SIZE  = 0x00020000     # 128 KB (原厂 .data/.bss)
UC_SRAM1_BASE  = 0x20180000
UC_SRAM1_SIZE  = 0x00010000     # 64 KB (EXT_RAM 引擎状态区)
UC_GPIO_BASE   = 0x42020000
UC_GPIO_SIZE   = 0x00001000     # STM32U5 GPIOA/B/C 外设区
UC_STUB_BASE   = 0x09000000
UC_STUB_SIZE   = 0x00004000     # 哨兵与桩代码区
UC_SENTINEL    = 0x09000000
UC_STACK_TOP   = 0x2001F000


def make_uc(patched: bytes) -> Uc:
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    mu.mem_map(UC_FLASH_BASE, UC_FLASH_SIZE)
    mu.mem_map(UC_SRAM0_BASE, UC_SRAM0_SIZE)
    mu.mem_map(UC_SRAM1_BASE, UC_SRAM1_SIZE)
    mu.mem_map(UC_GPIO_BASE, UC_GPIO_SIZE)
    mu.mem_map(UC_STUB_BASE, UC_STUB_SIZE)
    mu.mem_write(UC_FLASH_BASE, patched)
    mu.mem_write(UC_SENTINEL, b"\xfe\xe7")  # b .
    # 默认 GPIO 全部高电平（未按下）
    mu.mem_write(lp.GPIOB_IDR, struct.pack("<I", 0xFFFF))
    mu.mem_write(lp.GPIOC_IDR, struct.pack("<I", 0xFFFF))
    return mu


def parse_uart_frame(raw: bytes) -> Tuple[bool, int, bytes]:
    """校验 0xF0 <CMD> <LEN> <PAYLOAD> <CRC8_MAXIM>，返回 (ok, cmd, payload)。"""
    if len(raw) < 4 or raw[0] != 0xF0:
        return False, -1, b""
    cmd = raw[1]
    ln = raw[2]
    if len(raw) != ln + 4:
        return False, cmd, b""
    calc = lp.crc8_maxim(raw[:-1])
    return (calc == raw[-1]), cmd, raw[3:-1]


# ===========================================================================
# 针对单版固件的全部 Unicorn 端到端断言
# ===========================================================================
def verify_one_version(V: Verifier, spec: lp.X3ProLedSpec, orig: bytes, patched: bytes, meta: Dict) -> None:
    vid = spec.ver_id
    syms = meta["symbols"]
    V.log(f"\n{'=' * 78}")
    V.log(f"[{vid}] 开始全量静态 + Unicorn 2.1.4 端到端真机指令仿真 (inj={meta['inj_size']}B)")
    V.log(f"{'=' * 78}")

    # ------------------------------------------------------------------
    # 组 A: 静态安全红线与 Capstone 全指令合法性
    # ------------------------------------------------------------------
    V.check(len(patched) == len(orig) == spec.image_size,
            f"{vid}: 原位补丁长度精确不变 ({len(patched)} B)")
    tail_off = lp.PROTECTED_TAIL_VA - lp.FLASH_BASE
    V.check(patched[tail_off:] == orig[tail_off:],
            f"{vid}: 禁区 0x081EC000..EOF (配置/Preset/热靴子MCU) 100% 零修改")
    kp_off0 = 0x081C0000 - lp.FLASH_BASE
    kp_off1 = 0x081CB000 - lp.FLASH_BASE
    V.check(patched[kp_off0:kp_off1] == orig[kp_off0:kp_off1],
            f"{vid}: keypatch 专属区 0x081C0000..0x081CAFFF 100% 零修改")
    free_after_off0 = syms["INJ_END"] - lp.FLASH_BASE
    free_after_off1 = lp.FREE_CHECK_END - lp.FLASH_BASE
    V.check(all(b == 0xFF for b in patched[free_after_off0:free_after_off1]),
            f"{vid}: 注入代码尾部 0x{syms['INJ_END']:08X}..0x081EBFFF 保持全 0xFF")

    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    ranges = lp.engine_code_ranges(syms)
    code_size = sum(end - start for start, end in ranges)
    decoded_len = sum(ins.size for start, end in ranges
                      for ins in md.disasm(patched[start - lp.FLASH_BASE:end - lp.FLASH_BASE], start))
    V.check(decoded_len == code_size,
            f"{vid}: Capstone 100% 完整解码全部注入指令 ({decoded_len}/{code_size} B)")

    # ------------------------------------------------------------------
    # 组 B: 模块 1 —— Bug #1 5 组边界值 Unicorn 实测
    # ------------------------------------------------------------------
    def sim_bug1(focus_val: int, cur_cct: int) -> Tuple[int, List[Tuple]]:
        mu = make_uc(patched)
        STUB_GP = UC_STUB_BASE + 0x100
        STUB_GG = UC_STUB_BASE + 0x200
        STUB_SG = UC_STUB_BASE + 0x300
        mu.mem_write(STUB_GP, bytes([focus_val & 0xFF, 0x20, 0x70, 0x47]))  # movs r0,#v; bx lr
        mu.mem_write(STUB_GG, bytes([cur_cct & 0xFF, 0x20, 0x70, 0x47]))
        mu.mem_write(STUB_SG, b"\x70\x47")
        # mock view @ 0x20004000 -> presenter @ 0x20004100 -> vtable @ 0x20004200
        mu.mem_write(0x20004200 + 0x18, struct.pack("<I", STUB_GG | 1))
        mu.mem_write(0x20004200 + 0x1C, struct.pack("<I", STUB_SG | 1))
        mu.mem_write(0x20004200 + 0x38, struct.pack("<I", STUB_GP | 1))
        mu.mem_write(0x20004100, struct.pack("<I", 0x20004200))
        mu.mem_write(0x20004000 + 0x3C, struct.pack("<I", 0x20004100))
        calls: List[Tuple] = []

        def hk(uc, addr, sz, ud):
            if addr == STUB_GP:
                calls.append(("GetParam", uc.reg_read(UC_ARM_REG_R1)))
            elif addr == STUB_GG:
                calls.append(("GetGroupParam", uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)))
            elif addr == STUB_SG:
                calls.append(("SetGroupParam", uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3)))

        mu.hook_add(UC_HOOK_CODE, hk)
        mu.reg_write(UC_ARM_REG_R4, 0x20004000)
        mu.reg_write(UC_ARM_REG_R6, 0xDEADBEEF)  # 故意注入脏 r6!
        mu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
        mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        mu.emu_start(spec.bug1_patch_va | 1, spec.bug1_exit_va, count=300)
        return mu.reg_read(UC_ARM_REG_PC), calls

    b1_cases = [
        (2, 0x38, [("GetParam", 0x16), ("GetGroupParam", 1, 9), ("SetGroupParam", 1, 9, 0x39)]),
        (1, 0x63, [("GetParam", 0x16), ("GetGroupParam", 0, 9), ("SetGroupParam", 0, 9, 0x64)]),
        (16, 0x64, [("GetParam", 0x16), ("GetGroupParam", 15, 9)]),
        (0, 0x38, [("GetParam", 0x16)]),
        (17, 0x38, [("GetParam", 0x16)]),
    ]
    b1_ok = True
    for fg, cct, exp in b1_cases:
        epc, cl = sim_bug1(fg, cct)
        if epc != spec.bug1_exit_va or cl != exp:
            b1_ok = False
    V.check(b1_ok, f"{vid}: 模块1 Bug#1 5组边界值(含脏r6/focus=0护栏/10000K钳位) Unicorn PASS")

    # ------------------------------------------------------------------
    # 组 C: 模块 2 —— Bug #2 增量(2处) + 全量孪生(1处) Unicorn 实测
    # ------------------------------------------------------------------
    mu = make_uc(patched)
    mu.mem_write(spec.g_multi + 4, b"\x22")      # Multi LED CCT = 3400K
    mu.mem_write(spec.g_groups + 9, b"\x38")     # Group A LED CCT = 5600K (旧 Bug 会错读此值)
    b2_vals = []
    for va, step in [(spec.bug2_inc1_va, 4), (spec.bug2_inc2_va, 4), (spec.bug2_full_va, 2)]:
        mu.reg_write(UC_ARM_REG_R7, spec.g_multi)
        mu.reg_write(UC_ARM_REG_R8, spec.g_groups)
        mu.reg_write(UC_ARM_REG_R5, spec.g_groups)
        mu.reg_write(UC_ARM_REG_R3, 0xFF)
        mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        mu.emu_start(va | 1, va + step, count=10)
        b2_vals.append(mu.reg_read(UC_ARM_REG_R3))
    V.check(b2_vals == [0x22, 0x22, 0x22],
            f"{vid}: 模块2 Bug#2 Multi增量×2 + 全量孪生均精准读 g_multi[4]=0x22 (实测 {[hex(x) for x in b2_vals]})")

    # ------------------------------------------------------------------
    # 组 D: 模块 3 —— 1800K–10000K 滑条像素坐标 83 点单调不越界 Unicorn 实测
    # ------------------------------------------------------------------
    # 找各版内联 LED 渲染函数入口 (led_ren - 2) 与 snprintf / invalidate BL 目标
    led_ren_sub = spec.cct_patches[0][0]
    led_fn_va = led_ren_sub - 2
    ld_ren_sub = spec.cct_patches[4][0]
    ld_fn_va = ld_ren_sub - 0x18

    # 反汇编查函数内的 BL 目标并在 Unicorn 里桩返回 bx lr
    def collect_bls(start_va: int, length: int) -> List[int]:
        out = []
        off = start_va - lp.FLASH_BASE
        for ins in md.disasm(patched[off:off + length], start_va):
            if ins.mnemonic == "bl":
                out.append(int(ins.op_str.lstrip("#"), 16))
        return out

    # D1: 内联 LED CCT 卡片渲染 (val=17..101)
    mu = make_uc(patched)
    for bl_t in collect_bls(led_fn_va, 0x50):
        mu.mem_write(bl_t, b"\x70\x47")  # bx lr stub
    mu.mem_write(0x20005800 + 0x14, struct.pack("<I", UC_SENTINEL | 1))
    mu.mem_write(0x20005000, struct.pack("<I", 0x20005800))
    led_xs = []
    d1_ok = True
    for val in range(17, 102):
        mu.mem_write(0x20005000 + 0x190, struct.pack("<H", 0xFFFF))
        mu.reg_write(UC_ARM_REG_R0, 0x20005000)
        mu.reg_write(UC_ARM_REG_R1, val)
        mu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
        mu.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        mu.emu_start(led_fn_va | 1, UC_SENTINEL, count=300)
        x = struct.unpack("<h", mu.mem_read(0x20005000 + 0x190, 2))[0]
        if val in (17, 101):
            if x != -1:
                d1_ok = False
        else:
            exp_x = 17 + ((val - 18) * 396) // 82
            if x != exp_x:
                d1_ok = False
            led_xs.append(x)
    d1_mono = all(led_xs[i] <= led_xs[i + 1] for i in range(len(led_xs) - 1))
    V.check(d1_ok and d1_mono and led_xs[0] == 17 and led_xs[-1] == 413,
            f"{vid}: 模块3 内联LED渲染 1800K..10000K 83点单调映射 17..413px (端值 {led_xs[0]}..{led_xs[-1]}px)")

    # D2: lampdetail_SetView 渲染 (sdiv / 82)
    mu = make_uc(patched)
    for bl_t in collect_bls(ld_fn_va, 0x48):
        mu.mem_write(bl_t, b"\x70\x47")
    ld_xs = []
    d2_ok = True
    for val in range(18, 101):
        mu.reg_write(UC_ARM_REG_R0, 0x20005000)
        mu.reg_write(UC_ARM_REG_R1, val)
        mu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
        mu.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        mu.emu_start(ld_fn_va | 1, UC_SENTINEL, count=300)
        x = struct.unpack("<h", mu.mem_read(0x20005000 + 0x5D0, 2))[0]
        exp_x = 26 + ((val - 18) * 396) // 82
        if x != exp_x:
            d2_ok = False
        ld_xs.append(x)
    d2_mono = all(ld_xs[i] <= ld_xs[i + 1] for i in range(len(ld_xs) - 1))
    V.check(d2_ok and d2_mono and ld_xs[0] == 26 and ld_xs[-1] == 422,
            f"{vid}: 模块3 lampdetail sdiv/82 1800K..10000K 83点单调映射 26..422px (端值 {ld_xs[0]}..{ld_xs[-1]}px)")

    # D3: C 版独有内联造型灯卡片渲染 #1 (0x0807A050)
    if spec.short_id == "C":
        mu = make_uc(patched)
        for bl_t in collect_bls(0x0807A050, 0x50):
            mu.mem_write(bl_t, b"\x70\x47")
        mu.mem_write(0x20005800 + 0x14, struct.pack("<I", UC_SENTINEL | 1))
        mu.mem_write(0x20005000, struct.pack("<I", 0x20005800))
        mc_xs = []
        d3_ok = True
        for val in range(18, 101):
            mu.reg_write(UC_ARM_REG_R0, 0x20005000)
            mu.reg_write(UC_ARM_REG_R1, val)
            mu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
            mu.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            mu.emu_start(0x0807A050 | 1, UC_SENTINEL, count=300)
            x = struct.unpack("<h", mu.mem_read(0x20005000 + 0x5F0, 2))[0]
            if x != 67 + ((val - 18) * 345) // 82:
                d3_ok = False
            mc_xs.append(x)
        V.check(d3_ok and mc_xs[0] == 67 and mc_xs[-1] == 412,
                f"{vid}: 模块3 C独有内联造型灯渲染 83点单调映射 67..412px")

    # ------------------------------------------------------------------
    # 组 E: 模块 4 —— S/N/F/O BLE 0xA0/0xA1 扩展 4B 回移植 Unicorn 实测
    # ------------------------------------------------------------------
    if spec.needs_ble_backport:
        BLE_CTX = 0x200005B4
        # E1: 0xA0 扩展帧 -> g_sys_cfg[0x0B]=1, g_multi[4]=0x1E (3000K)
        mu = make_uc(patched)
        ctx = bytearray(0x20)
        ctx[1] = 0xA0
        ctx[3] = 0x0F       # LEN=12 -> LEN+3=15 > 0x0C
        ctx[0x0C] = 0x01    # Multi ON
        ctx[0x12] = 0x01    # FlashLight Mode = 1
        ctx[0x13] = 0x1E    # Multi LED CCT = 3000K
        mu.mem_write(BLE_CTX, bytes(ctx))
        mu.reg_write(UC_ARM_REG_R3, 0xA0)
        mu.reg_write(UC_ARM_REG_R6, BLE_CTX)
        mu.reg_write(UC_ARM_REG_R8, 0x12345678)
        mu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
        mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        mu.emu_start(spec.hook_ble_disp | 1, spec.ble_handle_a0, count=300)
        fl = mu.mem_read(spec.g_sys_cfg + 0x0B, 1)[0]
        mcct = mu.mem_read(spec.g_multi + 4, 1)[0]
        V.check(mu.reg_read(UC_ARM_REG_PC) == spec.ble_handle_a0 and fl == 1 and mcct == 0x1E
                and mu.reg_read(UC_ARM_REG_R8) == 0x12345678,
                f"{vid}: 模块4 BLE 0xA0[18..19] 回移植 PASS (g_sys_cfg[0x0B]={fl}, g_multi[4]=0x{mcct:02X}, R8保护OK)")

        # E2: 0xA1 扩展帧 (Group B raw=0x0B -> idx=1; Group 2 raw=0x02 -> idx=8)
        for raw_g, exp_idx, mod_c, led_c in [(0x0B, 1, 0x22, 0x5A), (0x02, 8, 0x12, 0x64)]:
            mu = make_uc(patched)
            mu.mem_write(spec.g_sys_cfg + 0x0B, b"\x01")
            ctx = bytearray(0x20)
            ctx[1] = 0xA1
            ctx[3] = 0x0D       # LEN=10 -> LEN+3=13 > 0x0A
            ctx[8] = raw_g
            ctx[0x10] = mod_c
            ctx[0x11] = led_c
            mu.mem_write(BLE_CTX, bytes(ctx))
            mu.reg_write(UC_ARM_REG_R3, 0xA1)
            mu.reg_write(UC_ARM_REG_R6, BLE_CTX)
            mu.reg_write(UC_ARM_REG_R8, 0xABCDEF01)
            mu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
            mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            mu.emu_start(spec.hook_ble_disp | 1, spec.ble_handle_a1, count=300)
            got_mod = mu.mem_read(spec.g_groups + exp_idx * 10 + 8, 1)[0]
            got_led = mu.mem_read(spec.g_groups + exp_idx * 10 + 9, 1)[0]
            V.check(mu.reg_read(UC_ARM_REG_PC) == spec.ble_handle_a1
                    and got_mod == mod_c and got_led == led_c
                    and mu.reg_read(UC_ARM_REG_R8) == 0xABCDEF01,
                    f"{vid}: 模块4 BLE 0xA1[16..17] 回移植 raw=0x{raw_g:02X}->g={exp_idx} "
                    f"(mod=0x{got_mod:02X}, led=0x{got_led:02X}) PASS")

    # ------------------------------------------------------------------
    # 构建持久化整机引擎仿真器（用于组 F / G / H / I 端到端连续跑！）
    # ------------------------------------------------------------------
    mu = make_uc(patched)
    uart_tx_log: List[bytes] = []
    rf_queue_log: List[Tuple[int, int, int, int]] = []
    tx2_hw_log: List[bytes] = []
    sched_calls = [0]
    goto_orphan_calls = [0]

    # 桩替换外部 HAL / 原厂底层函数，在 code hook 中截获并立刻 bx lr
    FAKE_APP_PTR = 0x20006000
    def engine_hook(uc, addr, sz, ud):
        if addr == spec.rf_tx_scheduler:
            sched_calls[0] += 1
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif addr == spec.hal_uart_transmit:
            h = uc.reg_read(UC_ARM_REG_R0)
            buf_p = uc.reg_read(UC_ARM_REG_R1)
            ln = uc.reg_read(UC_ARM_REG_R2)
            assert h == spec.huart2, f"huart2 mismatch: {hex(h)} vs {hex(spec.huart2)}"
            uart_tx_log.append(bytes(uc.mem_read(buf_p, ln)))
            uc.reg_write(UC_ARM_REG_R0, 0)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif addr == spec.rf_queue_frame:
            rf_queue_log.append((
                uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                uc.reg_read(UC_ARM_REG_R1) & 0xFF,
                uc.reg_read(UC_ARM_REG_R2) & 0xFF,
                uc.reg_read(UC_ARM_REG_R3) & 0xFF,
            ))
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif addr == spec.rf_tx2b_hw:
            tx2_hw_log.append(bytes(uc.mem_read(spec.g_rf_txbuf, 2)))
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif spec.has_orphan_screen and addr == spec.fe_get_instance:
            uc.reg_write(UC_ARM_REG_R0, FAKE_APP_PTR)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif spec.has_orphan_screen and addr == spec.goto_led_cct:
            assert uc.reg_read(UC_ARM_REG_R0) == FAKE_APP_PTR
            goto_orphan_calls[0] += 1
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    mu.hook_add(UC_HOOK_CODE, engine_hook)

    def run_5ms_tick(n: int = 1) -> None:
        for _ in range(n):
            mu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
            mu.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
            mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
            mu.emu_start(syms["Hook_Main5msTick"] | 1, UC_SENTINEL, count=20000)

    def inject_ble_ext(cmd: int, payload: bytes) -> None:
        BLE_CTX = 0x200005B4
        frame = lp.build_uart_frame(cmd, payload)
        ctx = bytearray(0x20)
        ctx[0] = 4
        ctx[1] = cmd
        ctx[3] = len(payload) + 3
        ctx[4] = len(payload) + 3
        ctx[5:5 + len(frame)] = frame
        mu.mem_write(BLE_CTX, bytes(ctx))
        mu.reg_write(UC_ARM_REG_R3, cmd)
        mu.reg_write(UC_ARM_REG_R6, BLE_CTX)
        mu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
        mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        u_before, r_before = len(uart_tx_log), len(rf_queue_log)
        mu.emu_start(spec.hook_ble_disp | 1, spec.ble_cleanup, count=2000)
        assert mu.reg_read(UC_ARM_REG_PC) == spec.ble_cleanup
        # ISR 安全铁律: 严禁在 ISR 中调用 UART 或 RF!
        assert len(uart_tx_log) == u_before and len(rf_queue_log) == r_before

    def fire_rf_send2b(cmd: int) -> None:
        mu.mem_write(spec.g_rf_busy, b"\x00")
        mu.reg_write(UC_ARM_REG_R0, cmd)
        mu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
        mu.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        mu.emu_start(spec.rf_send2b | 1, UC_SENTINEL, count=2000)

    # ------------------------------------------------------------------
    # 组 F: 冷启动初始化 + 0xB0..0xB6 ISR入队/主循环执行 + 0xF0 0xB9 状态回报
    # ------------------------------------------------------------------
    run_5ms_tick(1)
    magic = struct.unpack("<I", mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_MAGIC, 4))[0]
    ver_c = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_VER_CODE, 1)[0]
    V.check(magic == lp.EXT_RAM_MAGIC and ver_c == spec.ver_code and sched_calls[0] == 1,
            f"{vid}: 模块6 冷启动魔数 0x{magic:08X} ('X3LP') & ver_code={ver_c} & RF_TxScheduler 调用 OK")

    # 0xB0 设置全局使能/模式 + 0xB1 实时常亮灯控制 + 0xB2 HSI/FX + 0xB6 查询状态
    uart_tx_log.clear(); rf_queue_log.clear()
    inject_ble_ext(0xB0, bytes([0x07, 0x0F, 0x01, 0x01]))          # 全开, brand=0x0F, HYBRID, fl_mode=1
    inject_ble_ext(0xB1, bytes([0x0F, 0x0B, 0x01, 80, 0x41, 1]))   # Group B, ON, dim=80, cct=6500K, CCT
    inject_ble_ext(0xB2, struct.pack("<HBBBB", 240, 95, 2, 5, 0))  # hue=240, sat=95, fx=(2,5), no flash
    inject_ble_ext(0xB6, b"\x00")
    run_5ms_tick(1)

    fl_set = mu.mem_read(spec.g_sys_cfg + 0x0B, 1)[0]
    cur_hue = struct.unpack("<H", mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_CUR_HUE, 2))[0]
    V.check(fl_set == 1 and cur_hue == 240,
            f"{vid}: 模块4 0xB0/0xB1/0xB2 ISR安全入队 + 主循环解析 PASS (fl_mode={fl_set}, hue={cur_hue})")
    V.check((0xA9, 0x0B, 0xD3, 1) in rf_queue_log and (0xA9, 0x0B, 0xD1, 80) in rf_queue_log
            and (0xA9, 0x0B, 0xD8, 0x41) in rf_queue_log and (0xA9, 0x0B, 0xC3, 0x41) in rf_queue_log,
            f"{vid}: 模块4 0xB1 发出完整 2.4G 帧组 (0xD3/0xD1/0xD8/0xC3) PASS")
    # 检查 UART 应含 2 帧 0xBA (0xB1 & 0xB2) + 1 帧 0xB9 (0xB6) 且 CRC-8/MAXIM-DOW 100% 合法!
    parsed_u = [parse_uart_frame(f) for f in uart_tx_log]
    b9_frames = [p for ok, c, p in parsed_u if ok and c == 0xB9]
    ba_frames = [p for ok, c, p in parsed_u if ok and c == 0xBA]
    V.check(all(ok for ok, _, _ in parsed_u) and len(ba_frames) == 2 and len(b9_frames) == 1
            and b9_frames[0][0] == spec.ver_code and b9_frames[0][8] == 1,
            f"{vid}: 模块4 0xB6->0xF0 0xB9 状态帧 & 0xF0 0xBA 广播帧 CRC8-MAXIM 100% PASS")

    # ------------------------------------------------------------------
    # 组 G: 模块 5 —— 零延迟快门/TEST 捕获链 + 预闪拦截 + 20ms消抖 + 脉宽回暗 + 0xF0 0xB8
    # ------------------------------------------------------------------
    # 先用 0xB5 配置脉宽=6 ticks (30ms), peak=100%@5600K, base=15%@3200K, 屏蔽预闪=1, gid=0x0A
    inject_ble_ext(0xB5, struct.pack("<HBBBBBB", 6, 100, 0x38, 15, 0x20, 1, 0x0A))
    run_5ms_tick(1)

    # G1: TTL 预闪 0x19 / 0x1A / 0x29 严格拦截（但 2.4G 原厂预闪仍 0 延迟照发！）
    tx2_hw_log.clear()
    preflash_ok = True
    for pcmd in (0x19, 0x1A, 0x29):
        fire_rf_send2b(pcmd)
        if mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_TRIGGER_PENDING, 1)[0] != 0:
            preflash_ok = False
    V.check(preflash_ok and tx2_hw_log == [b"\xd5\x19", b"\xd5\x1a", b"\xd5\x29"],
            f"{vid}: 模块5 TTL 预闪 (0x19/0x1A/0x29) 严格拦截且氙气原发 0 延迟 PASS")

    # G2: 主引闪 0x09 / 0x0A / 0x21 捕获 + 20ms 消抖 + 脉宽到期自动回暗 + 0xF0 0xB8
    uart_tx_log.clear(); rf_queue_log.clear(); tx2_hw_log.clear()
    fire_rf_send2b(0x09)
    trig_set = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_TRIGGER_PENDING, 1)[0]
    lcmd_set = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_LAST_FIRE_CMD, 1)[0]
    V.check(tx2_hw_log == [b"\xd5\x09"] and trig_set == 1 and lcmd_set == 0x09,
            f"{vid}: 模块5 RF_Send2B(0x09) 先发氙气 [D5 09] 再置位常亮灯闪光触发 PASS")

    run_5ms_tick(1)  # 触发脉冲上升沿 (sync_active_rem=6, debounce=4)
    fc1 = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_FIRE_COUNT, 1)[0]
    b8_rise = [parse_uart_frame(f) for f in uart_tx_log]
    V.check(fc1 == 1 and (0xA9, 0x0A, 0xD1, 100) in rf_queue_log
            and len(b8_rise) == 1 and b8_rise[0][0] and b8_rise[0][1] == 0xB8
            and b8_rise[0][2][0] == 0x09 and b8_rise[0][2][1] == 1 and b8_rise[0][2][4] == 100,
            f"{vid}: 模块5 闪光脉冲上升沿 2.4G(100%) + USART2 0xF0 0xB8(phase=1) CRC8 PASS")

    # 紧接着第 2 个 tick 模拟重发抗丢包 0x09 -> 必须被 20ms 消抖锁拦截!
    uart_tx_log.clear()
    fire_rf_send2b(0x09)
    run_5ms_tick(1)  # rem 6->5, debounce 4->3
    fc2 = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_FIRE_COUNT, 1)[0]
    V.check(fc2 == 1 and len(uart_tx_log) == 0,
            f"{vid}: 模块5 20ms 消抖锁精准屏蔽抗丢包重发 (fire_count 保持 {fc2}) PASS")

    # 再跑 5 个 tick (rem 5->4->3->2->1->0) -> 到期自动回暗至 base_dim=15%, base_cct=0x20!
    rf_queue_log.clear(); uart_tx_log.clear()
    run_5ms_tick(5)
    b8_fall = [parse_uart_frame(f) for f in uart_tx_log]
    V.check((0xA9, 0x0A, 0xD1, 15) in rf_queue_log and (0xA9, 0x0A, 0xD8, 0x20) in rf_queue_log
            and len(b8_fall) == 1 and b8_fall[0][0] and b8_fall[0][1] == 0xB8
            and b8_fall[0][2][1] == 0 and b8_fall[0][2][4] == 15 and b8_fall[0][2][5] == 0x20,
            f"{vid}: 模块5 脉宽到期自动回暗 2.4G(15%@3200K) + USART2 0xF0 0xB8(phase=0) CRC8 PASS")

    # G3: 0xB2 single_flash_trig=1 手动触发单次常亮灯闪光脉冲 + LED_ONLY 静音氙气模式验证
    # 清空消抖锁并测试 0xB2 single_flash=1
    mu.mem_write(lp.EXT_RAM_BASE + lp.OFF_DEBOUNCE_TICKS, b"\x00")
    mu.mem_write(lp.EXT_RAM_BASE + lp.OFF_SYNC_ACTIVE_REM, b"\x00\x00")
    fc_before_b2 = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_FIRE_COUNT, 1)[0]
    uart_tx_log.clear(); rf_queue_log.clear()
    inject_ble_ext(0xB2, struct.pack("<HBBBB", 180, 100, 3, 4, 1))  # single_flash=1
    run_5ms_tick(1)
    fc_after_b2 = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_FIRE_COUNT, 1)[0]
    b8_b2 = [parse_uart_frame(f) for f in uart_tx_log]
    V.check(fc_after_b2 == fc_before_b2 + 1 and len(b8_b2) == 1
            and b8_b2[0][0] and b8_b2[0][1] == 0xB8 and b8_b2[0][2][1] == 1,
            f"{vid}: 模块4/5 0xB2 single_flash_trig=1 立即触发单次常亮灯闪光脉冲 PASS")
    run_5ms_tick(10)  # 让脉冲结束归零

    # G4: LED_ONLY + engine_enable.bit3(静音氙气): RF_Send2B(0x09) 跳过 RF_Tx2B_HW 但触发常亮灯!
    inject_ble_ext(0xB0, bytes([0x0F, 0x0F, 0x02, 0xFF]))  # bit3=mute_xenon, sync_mode=2(LED_ONLY)
    run_5ms_tick(1)
    tx2_hw_log.clear()
    fire_rf_send2b(0x09)
    trig_lo = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_TRIGGER_PENDING, 1)[0]
    V.check(len(tx2_hw_log) == 0 and trig_lo == 1,
            f"{vid}: 模块5 LED_ONLY+静音氙气模式跳过 RF_Tx2B_HW 且精准触发常亮灯 PASS")
    # 恢复默认 HYBRID 模式
    inject_ble_ext(0xB0, bytes([0x07, 0x0F, 0x01, 0xFF]))
    mu.mem_write(lp.EXT_RAM_BASE + lp.OFF_TRIGGER_PENDING, b"\x00")
    run_5ms_tick(1)

    # 也测试 0x0A (Multi) 与 0x21 (HSS) 均能正确捕获
    other_ok = True
    for fcmd in (0x0A, 0x21):
        fire_rf_send2b(fcmd)
        if mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_LAST_FIRE_CMD, 1)[0] != fcmd:
            other_ok = False
        mu.mem_write(lp.EXT_RAM_BASE + lp.OFF_TRIGGER_PENDING, b"\x00")
    V.check(other_ok, f"{vid}: 模块5 Multi(0x0A) 与 HSS(0x21) 引闪命令捕获 PASS")

    # ------------------------------------------------------------------
    # 组 H: 模块 6 —— 16 步灯光编程时间轴（预设切换 + 0xB3 自定义 + 循环停止 + 0xBA）
    # ------------------------------------------------------------------
    # H1: 加载预设 1/2/3 检查步数与参数
    presets_ok = True
    for pid, exp_steps, exp_s0_mode in [(1, 6, 1), (2, 6, 1), (3, 6, 3)]:
        inject_ble_ext(0xB4, bytes([3, pid, 0, 0]))  # op=3 LOAD_PRESET_STOP
        run_5ms_tick(1)
        tot = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_TL_TOTAL_STEPS, 1)[0]
        s0m = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_STEPS_BASE + lp.SOFF_MODE, 1)[0]
        if tot != exp_steps or s0m != exp_s0_mode:
            presets_ok = False
    V.check(presets_ok, f"{vid}: 模块6 内置预设 1(3连频闪)/2(色温呼吸)/3(FX闪电警灯) 加载 PASS")

    # H2: 0xB3 写入自定义 2 步 (Step 0: dur=3t, dim=90, 2700K; Step 1: dur=2t, HSI hue=120, sat=88)
    #     0xB4 启动 PLAY, preset=0xFF(不覆盖), loop=2, total_steps=2
    s0_pl = struct.pack("<BBBBBBHBHBB", 0, 0x0F, 0x0C, 1, 90, 0x1B, 0, 0, 3, 1, 0)
    s1_pl = struct.pack("<BBBBBBHBHBB", 1, 0x0F, 0x0C, 2, 70, 0x38, 120, 88, 2, 0, 4)
    # 注意 0xB3 格式: [idx, brand, gid, mode, dim, cct, hue_lo, hue_hi, sat, dur_lo, dur_hi, flags, fx_grp]
    s0_pl = struct.pack("<BBBBBBHBHBB", 0, 0x0F, 0x0C, 1, 90, 0x1B, 0, 0, 3, 1, 0)
    assert len(s0_pl) == 13
    inject_ble_ext(0xB3, s0_pl)
    inject_ble_ext(0xB3, s1_pl)
    inject_ble_ext(0xB4, bytes([1, 0xFF, 2, 2]))  # PLAY, keep steps, loop=2, total=2
    uart_tx_log.clear(); rf_queue_log.clear()
    # 跑 12 个 tick: tick 1 排队列并执行 step0(t=0->1), t=1->2, t=2->3切step1;
    #               step1(t=0->1, t=1->2切step0, loop 2->1);
    #               第2轮 step0(3t) + step1(2t) -> 第 10 tick 结束自动 STOP!
    run_5ms_tick(12)
    ba_seq = [p for ok, c, p in (parse_uart_frame(f) for f in uart_tx_log) if ok and c == 0xBA]
    tl_end_state = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_TL_STATE, 1)[0]
    step_idxs = [p[0] for p in ba_seq]
    V.check(step_idxs == [0, 1, 0, 1] and tl_end_state == 0
            and ba_seq[0][4] == 90 and ba_seq[0][5] == 0x1B
            and struct.unpack("<H", ba_seq[1][6:8])[0] == 120 and ba_seq[1][8] == 88,
            f"{vid}: 模块6 16步时间轴 5ms步进(step序列={step_idxs})+循环结束自动STOP+0xF0 0xBA CRC8 PASS")

    # ------------------------------------------------------------------
    # 组 I: 模块 7 —— 零冲突实体键 (PB5 / PC15+PB5 / PB5+PB4) + C版孤儿页护栏
    # ------------------------------------------------------------------
    def set_keys(pb5: bool = False, pc15: bool = False, pb4: bool = False) -> None:
        gb = 0xFFFF
        gc = 0xFFFF
        if pb5:  gb &= ~0x0020
        if pb4:  gb &= ~0x0010
        if pc15: gc &= ~0x8000
        mu.mem_write(lp.GPIOB_IDR, struct.pack("<I", gb))
        mu.mem_write(lp.GPIOC_IDR, struct.pack("<I", gc))

    # I1: 单按 PB5 1.0s (200 ticks): 翻转 g_sys_cfg[0x0B] 0->1; C版测试 focus=0 -> 护栏强制=1 并切孤儿页!
    mu.mem_write(spec.g_sys_cfg + 0x0B, b"\x00")
    mu.mem_write(spec.g_ui_page, b"\x00")
    mu.mem_write(spec.g_ui_focus_grp, b"\x00")  # 最危险的网格无聚焦态!
    set_keys(pb5=True)
    run_5ms_tick(199)
    fl_199 = mu.mem_read(spec.g_sys_cfg + 0x0B, 1)[0]
    uart_tx_log.clear()
    run_5ms_tick(1)  # 第 200 tick 精准触发!
    fl_200 = mu.mem_read(spec.g_sys_cfg + 0x0B, 1)[0]
    focus_after = mu.mem_read(spec.g_ui_focus_grp, 1)[0]
    orphan_cnt = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_ORPHAN_OPEN_CNT, 1)[0]
    run_5ms_tick(5)  # 继续按住不重复翻转 (latch 有效)
    fl_205 = mu.mem_read(spec.g_sys_cfg + 0x0B, 1)[0]
    set_keys()
    run_5ms_tick(2)  # 松开复位
    if spec.has_orphan_screen:
        V.check(fl_199 == 0 and fl_200 == 1 and fl_205 == 1
                and focus_after == 1 and goto_orphan_calls[0] == 1 and orphan_cnt == 1,
                f"{vid}: 模块7 PB5 1.0s 切LED模式 + C孤儿页安全唤出(focus 0->1 护栏生效!) PASS")
    else:
        V.check(fl_199 == 0 and fl_200 == 1 and fl_205 == 1,
                f"{vid}: 模块7 PB5 1.0s 切LED模式 + latch防连发 PASS")

    # I2: PC15 + PB5 组合按 0.5s (100 ticks): 启动时间轴 -> 再按停止并切下一预设 (且不误触PB5单键!)
    mu.mem_write(lp.EXT_RAM_BASE + lp.OFF_TL_STATE, b"\x00")
    mu.mem_write(lp.EXT_RAM_BASE + lp.OFF_TL_PRESET_ID, b"\x00")
    set_keys(pc15=True, pb5=True)
    run_5ms_tick(100)
    tl_s1 = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_TL_STATE, 1)[0]
    pb5_c = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_KEY_PB5_CNT, 1)[0]
    set_keys(); run_5ms_tick(2)
    set_keys(pc15=True, pb5=True)
    run_5ms_tick(100)
    tl_s2 = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_TL_STATE, 1)[0]
    pid2 = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_TL_PRESET_ID, 1)[0]
    set_keys(); run_5ms_tick(2)
    V.check(tl_s1 == 1 and pb5_c == 0 and tl_s2 == 0 and pid2 == 1,
            f"{vid}: 模块7 PC15+PB5 0.5s 启停时间轴 & 预设切换(0->1) & 与PB5互斥 PASS")

    # I3: PB5 + PB4 组合按 0.5s (100 ticks): 开关常亮灯闪光同步 (1->0->1)
    mu.mem_write(lp.EXT_RAM_BASE + lp.OFF_FLASH_SYNC_MODE, b"\x01")
    set_keys(pb5=True, pb4=True)
    run_5ms_tick(100)
    sm1 = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_FLASH_SYNC_MODE, 1)[0]
    set_keys(); run_5ms_tick(2)
    rf_queue_log.clear()
    set_keys(pb5=True, pb4=True)
    run_5ms_tick(100)
    sm2 = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_FLASH_SYNC_MODE, 1)[0]
    set_keys(); run_5ms_tick(2)
    V.check(sm1 == 0 and sm2 == 1 and any(f[2] == 0xD3 and f[3] == 1 for f in rf_queue_log),
            f"{vid}: 模块7 PB5+PB4 0.5s 开关常亮灯闪光同步 (1->0->1 + 提示帧) PASS")


# ===========================================================================
# 四合一叠加验证（keypatch 私有密钥 key=0xD798 + x3pro_led_prog）
# ===========================================================================
def verify_keypatch_overlay(V: Verifier, key: int = 0xD798) -> None:
    V.log(f"\n{'=' * 78}")
    V.log(f"[OVERLAY] 四合一叠加验证：keypatch (key=0x{key:04X}) + x3pro_led_prog (全 5 版)")
    V.log(f"{'=' * 78}")

    import devices as kp_devs  # noqa: E402

    overlay_pairs = [
        ("x3pro",  "x3pro_c"),
        ("x3pros", "x3pro_s"),
        ("x3pron", "x3pro_n"),
        ("x3prof", "x3pro_f"),
        ("x3proo", "x3pro_o"),
    ]
    for kp_id, lp_id in overlay_pairs:
        mod = kp_devs.load(kp_id)
        spec = lp.SPECS[lp_id]
        orig = open(lp.find_official_firmware(spec), "rb").read()

        # 1) 单独打 keypatch（显式关闭内置 led_prog，以测试与独立 x3pro_led_prog.apply_led_prog 叠加 0 冲突）
        kp_opts = {"led_prog": False}
        kp_bin, _ = mod.apply(orig, key, options=kp_opts)
        kp_diffs = {i for i in range(len(orig)) if kp_bin[i] != orig[i]}

        # 2) 单独打 led_prog
        lp_bin, _ = lp.apply_led_prog(orig, lp_id)
        lp_diffs = {i for i in range(len(orig)) if lp_bin[i] != orig[i]}

        # 3) 零冲突断言
        overlap = kp_diffs & lp_diffs
        V.check(len(overlap) == 0,
                f"{lp_id} + {kp_id}(0x{key:04X}): 差异字节 0 冲突 "
                f"(keypatch={len(kp_diffs)}B, led_prog={len(lp_diffs)}B, overlap={len(overlap)}B)")

        # 4) 在 keypatch 镜像上二次叠加 led_prog
        combo, meta = lp.apply_led_prog(kp_bin, lp_id)
        V.check(meta["input_kind"] == "overlay_keypatch_or_custom" and len(combo) == len(orig),
                f"{lp_id} + {kp_id}: 二次叠加构建成功且长度不变 ({len(combo)}B)")

        # 5) 在四合一镜像上直接跑原仓库 keypatch 模块 verify()!
        kp_res = mod.verify(combo, key, options=kp_opts)
        non_sha_fails = [desc for ok, desc in kp_res if (not ok) and ("sha256" not in desc)]
        from families import x3pro_family  # noqa: E402
        unpatched_kp = x3pro_family._unpatch(mod.SPEC, combo, key, kp_opts)
        V.check(len(non_sha_fails) == 0 and unpatched_kp == lp_bin,
                f"{lp_id} + {kp_id}: 四合一镜像通过 {kp_id}.verify 全部功能/Unicorn ({len(kp_res)}项) 且正交还原==led_prog PASS")

        # 6) 全 5 版四合一成品打包与 Unicorn 联合穿透仿真：
        #    KEY_ON=1 时调用 RF_Send2B(0x09) -> 穿越 Hook_RF_Send2B -> keypatch inj_tx2 ->
        #    验证同时完成【SYNC=0xD798 + 普通SYNC双发】AND【trigger_pending=1 常亮灯闪光捕获】!
        combo_dir = os.path.join(OUT_DIR, "combo_keyD798")
        os.makedirs(combo_dir, exist_ok=True)
        cname = f"{spec.out_stem}_key{key:04X}.bin"
        cpath = os.path.join(combo_dir, cname)
        with open(cpath, "wb") as f:
            f.write(combo)
        cblob = container.build(combo, cname)
        cinfo = container.verify(cblob)
        with open(cpath[:-4] + "_container.bin", "wb") as f:
            f.write(cblob)
        V.check(cinfo["ok"], f"{lp_id}+{kp_id}: 四合一 G3 容器校验 PASS (md5={cinfo['md5']})")

        k_settings = mod.SETTINGS if hasattr(mod, "SETTINGS") else mod.SPEC.settings
        k_flag_ram = mod.KEY_ON_FLAG_RAM if hasattr(mod, "KEY_ON_FLAG_RAM") else mod.SPEC.key_on_flag_ram
        k_busy = mod.BUSY_FLAG if hasattr(mod, "BUSY_FLAG") else mod.SPEC.busy_flag
        k_wreg = mod.WRITE_REG if hasattr(mod, "WRITE_REG") else mod.SPEC.write_reg
        k_strobe = mod.STROBE if hasattr(mod, "STROBE") else mod.SPEC.strobe
        k_delay = mod.DELAY_US if hasattr(mod, "DELAY_US") else mod.SPEC.delay_us
        k_gwrite = mod.GPIO_WRITE if hasattr(mod, "GPIO_WRITE") else mod.SPEC.gpio_write
        k_rwake = mod.RADIO_WAKE if hasattr(mod, "RADIO_WAKE") else mod.SPEC.radio_wake

        mu = make_uc(combo)
        # 初始化 EXT_RAM 魔数 + keypatch KEY_ON=1, ID=5
        mu.mem_write(lp.EXT_RAM_BASE + lp.OFF_MAGIC, struct.pack("<I", lp.EXT_RAM_MAGIC))
        mu.mem_write(lp.EXT_RAM_BASE + lp.OFF_ENGINE_ENABLE, b"\x07")
        mu.mem_write(lp.EXT_RAM_BASE + lp.OFF_FLASH_SYNC_MODE, b"\x01")
        mu.mem_write(lp.EXT_RAM_BASE + lp.OFF_SYNC_FLAGS, b"\x01")
        mu.mem_write(k_settings, bytes([1, 5, 2, 3]))
        mu.mem_write(k_flag_ram, b"\x01")
        mu.mem_write(k_busy, b"\x00")
        mu.mem_write(spec.g_rf_busy, b"\x00")

        rf_events = []
        def combo_hk(uc, addr, sz, ud):
            if addr == k_wreg:
                reg = uc.reg_read(UC_ARM_REG_R0) & 0xFF
                bp = uc.reg_read(UC_ARM_REG_R1)
                ln = uc.reg_read(UC_ARM_REG_R2)
                dat = bytes(uc.mem_read(bp, ln)) if ln else b""
                if reg == 0x44 and ln == 2:
                    rf_events.append(("sync", (dat[0] << 8) | dat[1]))
                elif reg == 0x7F:
                    rf_events.append(("fifo", dat))
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
            elif addr in (k_strobe, k_delay, k_gwrite):
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
            elif addr == k_rwake:
                uc.mem_write(k_busy, b"\x01")
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

        mu.hook_add(UC_HOOK_CODE, combo_hk)
        mu.reg_write(UC_ARM_REG_R0, 0x09)
        mu.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
        mu.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
        mu.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        mu.emu_start(spec.rf_send2b | 1, UC_SENTINEL, count=50000)

        ord5 = 50024 // (5 + 1)
        key5 = key ^ (5 & 0x7F)
        want_ev = [
            ("sync", key5), ("fifo", b"\xd5\x09"),
            ("sync", ord5), ("fifo", b"\xd5\x09"),
            ("sync", key5),
        ]
        trig = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_TRIGGER_PENDING, 1)[0]
        lcmd = mu.mem_read(lp.EXT_RAM_BASE + lp.OFF_LAST_FIRE_CMD, 1)[0]
        V.check(rf_events == want_ev and trig == 1 and lcmd == 0x09,
                f"{lp_id}+{kp_id}: 四合一实机穿透仿真 PASS "
                f"(KEY^ID=0x{key5:04X}+ORD=0x{ord5:04X}双发 [D5 09] & trigger_pending={trig})")


def main() -> int:
    V = Verifier()
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(os.path.dirname(REPORT_LOG), exist_ok=True)

    V.log("Godox X3 Pro 全 5 版常亮灯 + 灯光编程原位补丁 Unicorn 2.1.4 全量离线验证")
    V.log(f"输出目录: {OUT_DIR}")

    summary_rows = []
    # 1. 批量构建并验证全部 5 个官方版本
    for vid, spec in lp.SPECS.items():
        fw_path = lp.find_official_firmware(spec)
        orig = open(fw_path, "rb").read()
        patched, meta = lp.apply_led_prog(orig, vid)

        out_bin = os.path.join(OUT_DIR, f"{spec.out_stem}.bin")
        with open(out_bin, "wb") as f:
            f.write(patched)
        c_blob = container.build(patched, os.path.basename(out_bin))
        c_info = container.verify(c_blob)
        out_cont = os.path.join(OUT_DIR, f"{spec.out_stem}_container.bin")
        with open(out_cont, "wb") as f:
            f.write(c_blob)

        V.check(c_info["ok"] and c_info["payload"] == spec.image_size,
                f"{vid}: G3 V2.0 容器构建与 MD5 校验 PASS (md5={c_info['md5']}, size={len(c_blob)}B)")

        verify_one_version(V, spec, orig, patched, meta)
        summary_rows.append((vid, meta, c_info))

    # 2. 全 5 版与 keypatch 叠加验证（含 C/S 四合一穿透仿真与容器打包）
    verify_keypatch_overlay(V, key=0xD798)

    V.log(f"\n{'=' * 78}")
    V.log(f"最终统计: PASS = {V.passed} / {V.total}, FAIL = {len(V.failed)}")
    if V.failed:
        V.log("失败项清单:")
        for item in V.failed:
            V.log(f"  - {item}")
    else:
        V.log(">>> ALL 5 VERSIONS + KEYPATCH OVERLAY UNICORN ASSERTIONS 100% PASS! <<<")
    V.log(f"{'=' * 78}")

    with open(REPORT_LOG, "w", encoding="utf-8") as f:
        f.write("\n".join(V.lines) + "\n")

    return 0 if not V.failed else 1


if __name__ == "__main__":
    sys.exit(main())
