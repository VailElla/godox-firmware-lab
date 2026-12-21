"""One opt-in for stand-alone lamps. Built-in modelling controls stay independent."""

from __future__ import annotations

LABELS = {
    "control": "分组开关、亮度和常亮色温",
    "hybrid": "常亮灯闪光联动",
    "dual": "常亮和闪光分别调色",
    "program": "机内灯光编程",
}


def option(*features: str) -> dict:
    if not features or len(set(features)) != len(features):
        raise ValueError("A supported light requires distinct capabilities")
    return {
        "id": "led_mgr",
        "label": "独立常亮灯管理",
        "desc": "默认关闭。开启后可管理独立常亮灯，支持" + "、".join(LABELS[k] for k in features) + "。闪光灯自带的造型灯不受影响。",
        "lighting_features": list(features),
        "type": "bool",
        "default": False,
        "filename_tag": {True: "led"},
    }
