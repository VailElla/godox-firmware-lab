"""GCSync 短 UUID 尾部只读解析。实验性，只判断亮度和色温步数，不读取灯组和控制器标识。"""

from dataclasses import dataclass
from uuid import UUID

BLE_BASE = "-0000-1000-8000-00805f9b34fb"


@dataclass(frozen=True)
class IOSSetting:
    brightness: int | None = None
    cct_step: int | None = None


def read_setting(raw: bytes) -> IOSSetting | None:
    """输入已按小端拼接并去掉 004E 的 16 字节，不假定中间字段与 Android 相同。"""
    if len(raw) != 16 or raw[:2] != b"\x7f\x80":
        return None
    lo, hi = raw[2:4]
    # 现有现场样本没有发生加法进位。暂时保留边界样本为未知类型。
    if lo > 251:
        return None
    cmd, d0, d1, d2, d3, d4 = (
        byte ^ (hi if i % 2 else lo + 2 + i // 2) for i, byte in enumerate(raw[10:16])
    )
    if (d0, d1, d4) != (0, 1, 0):
        return None
    if cmd == 0x43 and d2 == 0 and d3 <= 150:
        return IOSSetting(brightness=d3)
    if cmd == 0x46 and d3 == 0 and d2 <= 100:
        return IOSSetting(cct_step=d2)
    return None


def short_payload(labels):
    """只在 9 个蓝牙短 UUID 按实测顺序出现时重组。结果不能直接按厂商帧解码。"""
    if len(labels) != 9:
        return None
    try:
        words = [
            UUID(label).bytes[2:4][::-1]
            for label in labels
            if label.lower().startswith("0000") and label.lower().endswith(BLE_BASE)
        ]
    except ValueError:
        return None
    if len(words) != 9 or words[0] != (0x004E).to_bytes(2, "little"):
        return None
    return b"".join(words[1:])
