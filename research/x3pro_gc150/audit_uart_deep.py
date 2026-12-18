"""串口补充核对。只在内存中构建测试镜像。不访问外设。"""

import argparse
import hashlib
import re
import struct
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO

# isort: split
# audit 将本仓库的 keypatch 和 ble_bridge 加入模块路径。
from audit import (
    BASE,
    DISPATCH,
    FIRMWARE_ROOT,
    INDEX,
    RX_STATE,
    direct_branches,
    fw,
    load_firmware,
)

# isort: split
from devices import x3pros as sony
from protocols import x3pro_uart as uart
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_SP,
)
from verify_x3pro_led_prog import UC_SENTINEL, UC_STACK_TOP, make_uc


def word(data, off):
    return struct.unpack_from("<I", data, off)[0]


def offsets(data, n):
    return [m.start() for m in re.finditer(re.escape(struct.pack("<I", n)), data)]


def ldr_refs(data, pool):
    # Thumb LDR literal T1 和向前寻址的 T2，半字对齐。
    for i in range(max(0, pool - 4100), pool, 2):
        u, v = struct.unpack_from("<HH", data, i)
        if u & 0xF800 == 0x4800 and ((i + 4) & ~3) + (u & 255) * 4 == pool:
            yield i
        if u == 0xF8DF and ((i + 4) & ~3) + (v & 0xFFF) == pool:
            yield i


def narrow_jumps(data, offset):
    for i in range(max(0, offset - 2052), min(len(data) - 1, offset + 2046), 2):
        x = struct.unpack_from("<H", data, i)[0]
        if x & 0xF800 == 0xE000 and i + 4 + ((x & 0x3FF) - (x & 0x400)) * 2 == offset:
            yield i


def audit(s):
    data = load_firmware(s)
    entry = BASE + data.index(DISPATCH)
    pools = offsets(data, s.huart2)
    loads = [list(ldr_refs(data, p)) for p in pools]
    assert list(map(len, loads)) == [2, 1, 2, 2, 1, 8, 1]
    assert word(data, 4 * (16 + 62)) == BASE + loads[4][0] + 1
    for target in (entry, s.hal_uart_transmit):
        assert not offsets(data, target | 1) and not offsets(data, target)
        assert not list(narrow_jumps(data, target - BASE))
    links = list(direct_branches(data))
    assert [
        sum(b == target for _, b in links) for target in (entry, s.hal_uart_transmit)
    ] == [2, 3]
    # 验证低功耗切换用的 4 次访问清除 USART CR1 的使能位。
    for off in loads[2] + loads[3]:
        assert any(
            bytes.fromhex(code) in data[off : off + 16]
            for code in ("23f00103", "22f00102")
        )
    init = loads[5][0] - 16
    assert data[init : init + 6] == bytes.fromhex("38b520210023")
    u = make_uc(data)
    u.reg_write(UC_ARM_REG_SP, UC_STACK_TOP)
    u.emu_start((BASE + init) | 1, BASE + init + 44, count=40)
    assert u.reg_read(UC_ARM_REG_PC) == BASE + init + 44
    settings = struct.unpack("<7I", u.mem_read(s.huart2, 28))
    assert settings == (0x40004400, 115200, 0, 0, 0, 12, 0), settings
    print(
        s.short_id,
        "USART2 115200 8N1，17 处句柄引用，IRQ62 已匹配；两个入口未见内嵌函数指针或额外短 B。",
    )
    return loads


def other_models():
    profiles = Counter()
    for k, cfg in INDEX.items():
        if not k.startswith(("xpro2", "x2t")):
            continue
        path = FIRMWARE_ROOT / "devices" / k / "firmware" / cfg["expected_filename"]
        if not path.is_file():
            path = FIRMWARE_ROOT / "work" / "x3pro-ble" / "related" / (k + ".bin")
        b = path.read_bytes()
        if hashlib.sha256(b).hexdigest() != cfg["sha256"]:
            raise ValueError(k + " SHA-256 不符")
        short5 = bytes.fromhex("e12058700520d8700120")
        short6 = bytes.fromhex("e12058700620d8700120")
        wide = bytes.fromhex("4ff0e10c0fd580f801c00522c2700120")
        if b.count(short5) == 1:
            a = b.index(short5)
            assert b[a + 36 :].startswith(short6) and b.count(short6) == 1
            assert bytes.fromhex("e026002f05da5e70d8701871") in b[a + 76 : a + 100]
            profiles["Thumb"] = profiles["Thumb"] + 1
        elif b.count(wide) == 1:
            a = b.index(wide)
            assert bytes.fromhex("80f801c00621c1700120") in b[a + 36 : a + 72]
            assert bytes.fromhex("4ff0e006") in b[a + 70 : a + 120]
            profiles["Thumb2"] += 1
        else:
            raise AssertionError(k)
    print(
        "XPro II 与 X2T",
        sum(profiles.values()),
        "份 SHA-256 一致，均找到 E1/05、E1/06 和 E0 构造路径。",
        dict(profiles),
    )


def through_uart():
    s = fw.SPECS["x3pro_s"]
    # 仓库测试参数，测试镜像不落盘。仅比较引擎和已记录字段。
    with redirect_stdout(StringIO()):
        raw, _ = sony.apply(load_firmware(s), 0x5A3C)
    code, labels = fw.build_engine_injection(s)
    assert raw[fw.INJ_BASE - BASE : fw.INJ_BASE - BASE + len(code)] == code
    u = make_uc(raw)
    tx = []

    def intercept(mu, addr, size, arg):
        if addr == s.hal_uart_transmit:
            assert mu.reg_read(UC_ARM_REG_R0) == s.huart2
            tx.append(
                bytes(
                    mu.mem_read(mu.reg_read(UC_ARM_REG_R1), mu.reg_read(UC_ARM_REG_R2))
                )
            )
        if addr in (s.rf_queue_frame, s.rf_tx2b_hw):
            raise AssertionError("意外进入射频分支")
        mu.reg_write(UC_ARM_REG_R0, 0)
        mu.reg_write(UC_ARM_REG_PC, mu.reg_read(UC_ARM_REG_LR))

    # 2f28、2c50 为收到数据后的机身唤醒及界面相关外围调用，仿真不执行。
    for a in (
        s.rf_tx_scheduler,
        s.rf_queue_frame,
        s.rf_tx2b_hw,
        s.hal_uart_transmit,
        BASE + 0x18100,
        BASE + 0x2F28,
        BASE + 0x2C50,
    ):
        u.hook_add(UC_HOOK_CODE, intercept, begin=a, end=a)

    def call(addr, r0=0):
        for reg, value in (
            (UC_ARM_REG_R0, r0),
            (UC_ARM_REG_SP, UC_STACK_TOP),
            (UC_ARM_REG_LR, UC_SENTINEL | 1),
            (UC_ARM_REG_CPSR, 0x01000000),
        ):
            u.reg_write(reg, value)
        u.emu_start(addr | 1, UC_SENTINEL, count=30000)
        assert u.reg_read(UC_ARM_REG_PC) == UC_SENTINEL

    def feed(frame):
        tx.clear()
        for byte in frame:
            u.mem_write(0x200000B8, bytes([byte]))
            call(BASE + 0x11364, s.huart2)
        assert u.mem_read(RX_STATE, 1) == b"\x04"
        call(BASE + 0x1F10)
        call(labels["Hook_Main5msTick"])
        return list(tx)

    call(labels["Hook_Main5msTick"])
    q = uart.B6QueryStatus(0).encode()
    assert feed(q[:-1] + bytes([q[-1] ^ 1])) == []
    for temp in (None, 46, 65):
        req = uart.B1RealtimeLightCtrl(64, 10, 1, 5, temp, 1).encode() if temp else q
        ack, packet = feed(req)
        assert ack == req[:2] and len(packet) == 16
        frame = uart.decode_frame(packet)
        if temp:
            assert frame.cmd == 0xBA and frame.payload[:6] == bytes(
                (255, 64, 10, 1, 5, temp)
            )
        else:
            assert frame.cmd == 0xB9 and frame.payload[:3] == bytes((2, 7, 15))
        print(
            "测试镜像字节接收 → 主循环 → UART",
            req.hex(),
            ack.hex(),
            hex(frame.cmd),
            frame.payload[:6].hex(),
        )
    print("应答与实机观测的长度、命令及已记录字段一致。模拟未通过射频队列。")
    from delay_plan import frames, play, status, steps

    pre = uart.B9TelemetryStatus.from_payload(
        uart.decode_frame(feed(status)[1]).payload
    )
    for f in frames:
        assert feed(f) == [f[:2]]
    feed(play)
    for _ in range(4600):
        call(labels["Hook_Main5msTick"])
    assert tx[0] == play[:2] and len(tx) == 4, tx
    for sample, pkt in zip(steps, tx[1:]):
        frame = uart.decode_frame(pkt)
        assert frame.cmd == 0xBA and frame.payload[:6] == sample.to_payload()[:6]
    post = uart.B9TelemetryStatus.from_payload(
        uart.decode_frame(feed(status)[1]).payload
    )
    assert (
        post.tl_state == 0
        and post.total_steps == 3
        and (post.tx_seq - pre.tx_seq) % 256 == 4
    )
    print("仿真延迟序列通过，3 条 BA、单次停止，序号差 4，未调用 2.4G 发送。")
    reload = uart.B4TimelineCtrl(
        uart.TimelineOp.LOAD_PRESET_STOP, 0, None, None
    ).encode()
    assert feed(reload) == [reload[:2]]
    restored = uart.B9TelemetryStatus.from_payload(
        uart.decode_frame(feed(status)[1]).payload
    )
    assert (
        restored.total_steps == pre.total_steps == 2
        and restored.tl_state == restored.preset_id == 0
    )
    print("恢复原预设到 RAM 并停止，未触发播放。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--related", action="store_true", help="另外核对 XPro II 与 X2T"
    )
    parser.add_argument("--sony-only", action="store_true", help="只需 Sony 原版镜像")
    args = parser.parse_args()
    if not __debug__:
        parser.error("请关闭 Python 优化模式以检查断言")
    for spec in fw.SPECS.values():
        if not args.sony_only or spec == fw.SPECS["x3pro_s"]:
            audit(spec)
    through_uart()
    if args.related:
        other_models()
