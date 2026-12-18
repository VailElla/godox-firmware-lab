"""GCSync 只读测试。用现场首尾片段，完全移除中间 6 个字节。"""

import json
import sys
from pathlib import Path

from ios_gc150 import BLE_BASE, IOSSetting, read_setting, short_payload
from observe import describe

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "ble_bridge"))
from protocols import inkee_gc as gc
from protocols import x3pro_uart as uart

# 两次松手时的值均解为 5%。用户确认的最终值为 5%，中间读数为推断。
samples = (
    ("865b", "cb5b885b8f5b", 5),
    ("d76f", "9a6fdb6fd56f", 14),
    ("615a", "205a655a455a", 32),
    ("4e69", "136950694169", 19),
    ("27c7", "6ac72bc72fc7", 4),
    ("cac1", "8fc1ccc1c6c1", 8),
    ("a95c", "e85cad5ca85c", 5),
)

# 真实色温片段。6500 和 4600 K 有用户读数，其余值仅是协议换算。
cct_samples = (
    ("1bae", "5bae1fca1fae", 100, 6500),
    ("7b56", "3b567f327f56", 100, 6500),
    ("823d", "c23d847c863d", 65, 5170),
    ("f901", "bd01fd33fd01", 50, 4600),
)


def collect(seed, tail):
    payload = bytes.fromhex("4e007f80" + seed) + bytes(6) + bytes.fromhex(tail)
    uuids = [
        "0000" + payload[i : i + 2][::-1].hex() + BLE_BASE
        for i in range(0, len(payload), 2)
    ]
    assert short_payload(uuids[:-1]) is None
    assert short_payload(uuids[::-1]) is None
    raw = short_payload(uuids)
    assert describe("unrelated", uuids) is None
    setting = read_setting(raw)
    if setting:
        assert describe("INKEE", uuids)
    else:
        assert describe("INKEE", uuids) is None
    return raw


def check_observations():
    facts = json.loads((HERE / "observations.json").read_text(encoding="utf-8"))
    assert bytes.fromhex(facts["query"]) == uart.B6QueryStatus(0).encode()
    assert len(facts["realtime"]) == 2
    for row, temp in zip(facts["realtime"], (46, 65)):
        request = uart.B1RealtimeLightCtrl(0x40, 10, 1, 5, temp, 1).encode()
        assert bytes.fromhex(row["request"]) == request
        assert bytes.fromhex(row["ack"]) == request[:2]
        assert bytes.fromhex(row["ba_payload_prefix"]) == bytes(
            (255, 64, 10, 1, 5, temp)
        )
    run = facts["delayed"]
    attempts = [
        (x["seq"] - run["initial_seq"] - i) % 256
        for i, x in enumerate(run["reads"], start=1)
    ]
    assert attempts == [2, 3, 3] and run["reads"][-1]["playing"] is False
    print("B6、两条 B1、已记录的 BA 前缀及延迟计数一致。")


def main():
    if not __debug__:
        raise RuntimeError("验证依赖 assert，请关闭 Python 优化模式")
    check_observations()
    for seed, tail, dim in samples:
        raw = collect(seed, tail)
        assert read_setting(raw) == IOSSetting(brightness=dim)
        assert read_setting(raw[:-1]) is None
        for i in (0, 1, 11, 12, 13, 15):
            altered = bytearray(raw)
            altered[i] ^= 1
            assert read_setting(altered) is None
        assert read_setting(gc.encode_brightness(dim)) is None
    for seed, tail, step, kelvin in cct_samples:
        raw = collect(seed, tail)
        setting = read_setting(raw)
        assert setting == IOSSetting(cct_step=step)
        assert gc.cct_step_to_kelvin(setting.cct_step) == kelvin
        assert gc.kelvin_to_cct_step(kelvin) == step
        for i in (0, 1, 11, 12, 14, 15):
            changed = bytearray(raw)
            changed[i] ^= 1
            assert read_setting(changed) is None
    # 只改变色温字节，覆盖边界和所有超范围值。
    sample = bytearray(collect("f901", "bd01fd33fd01"))
    for value in range(256):
        sample[13] = value ^ sample[3]
        assert read_setting(sample) == (
            IOSSetting(cct_step=value) if value <= 100 else None
        )
    assert read_setting(collect("fc00", "000000000000")) is None
    print(
        f"{len(samples)} 条亮度、{len(cct_samples)} 条色温、256 种色温输入及异常检查通过。"
    )


if __name__ == "__main__":
    main()
