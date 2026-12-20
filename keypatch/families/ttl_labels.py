"""Shared menu text. Indices match the two existing protocol preference bits."""

TX_CN = "TTL 发射"
RX_CN = "TTL 接收"
TX_EN = "TTL TX"
RX_EN = "TTL RX"
STANDARD_CN = "标准原版协议"
LINEAR_CN = "精准线性协议"
STANDARD_EN = "Standard"
LINEAR_EN = "Linear"
STANDARD_ONLY_CN = "仅标准"
AUTO_CN = "自动"
STANDARD_ONLY_EN = "Standard only"
AUTO_EN = "Auto"


def buttons(english: bool) -> tuple[str, ...]:
    """The V100 has two rows of two buttons, without a separate row title."""
    if english:
        tx, rx = TX_EN, RX_EN
        choices = STANDARD_ONLY_EN, AUTO_EN, STANDARD_EN, LINEAR_EN
    else:
        tx, rx = TX_CN, RX_CN
        choices = STANDARD_ONLY_CN, AUTO_CN, STANDARD_CN, LINEAR_CN
    return tuple(f"{title}\n{choice}" for title, choice in zip((rx, rx, tx, tx), choices, strict=True))
