"""One opt-in switch per supported device. Features are descriptive only."""

from __future__ import annotations

LABELS = {
    "control": "分组开关、亮度和常亮色温",
    "hybrid": "常亮灯闪光联动",
    "flash": "本机造型灯闪光模式",
    "dim": "遥控造型灯亮度",
    "color": "遥控造型灯色温",
    "dual": "常亮和闪光分别调色",
    "program": "机内灯光编程",
}


def option(*features: str) -> dict:
    if not features or len(set(features)) != len(features):
        raise ValueError("A supported light requires distinct capabilities")
    return {
        "id": "led_mgr",
        "label": "常亮灯管理",
        "description": "默认关闭。开启后包含" + "、".join(LABELS[k] for k in features) + "。",
        "lighting_features": list(features),
        "type": "bool",
        "default": False,
        "filename_tag": {True: "led"},
    }
