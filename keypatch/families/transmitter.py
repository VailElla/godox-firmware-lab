"""Build-time transmitter number for the four existing receiver slots."""

import antireplay


def number_option():
    """Use string values like the other controllers and existing profiles."""
    return {
        "id": "tx_id", "type": "enum", "default": "0",
        "choices": [{"value": str(i), "label": f"TX {i}"} for i in range(4)],
        "label": antireplay.TX_ID_OPTION["label"],
        "description": "仅在启用抗重放的发射模式下生效。不同主控可选 0–3，不改变频道和无线 ID。",
        "filename_tag": {str(i): f"tx{i}" for i in range(1, 4)},
    }
