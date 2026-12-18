"""可选的 iPhone GCSync 观察工具。仅显示解出的设定值，不推断设备归属。"""

import argparse
import asyncio
import sys
import time
from pathlib import Path

from ios_gc150 import read_setting, short_payload

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ble_bridge"))
from protocols import inkee_gc as gc


def describe(name, services):
    if not gc.is_inkee_adv_name(name.strip()):
        return None
    raw = short_payload(services)
    value = read_setting(raw) if raw else None
    if value is None:
        return None
    if value.brightness is not None:
        return f"亮度 {value.brightness}%"
    return f"色温 {gc.cct_step_to_kelvin(value.cct_step)} K（步数 {value.cct_step}）"


async def observe(seconds):
    from bleak import BleakScanner

    start = time.monotonic()
    previous = None

    def callback(device, adv):
        nonlocal previous
        result = describe(adv.local_name or device.name or "", adv.service_uuids)
        if result and result != previous:
            print(f"{time.monotonic() - start:.1f}s  {result}", flush=True)
            previous = result

    async with BleakScanner(detection_callback=callback):
        await asyncio.sleep(seconds)
    if previous is None:
        print("未识别到符合样本的设定值，不能据此推断空口没有广播。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=60)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 300:
        parser.error("请设置 1 至 300 秒")
    asyncio.run(observe(args.seconds))
