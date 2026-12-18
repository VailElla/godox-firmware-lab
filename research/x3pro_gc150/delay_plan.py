"""单次 5% 实验。空品牌等待 2400 个逻辑 tick，再按 A 组影器切换 4600 K、6500 K。"""

from protocols import x3pro_uart as uart

steps = (
    uart.B3TimelineWriteStep(0, 0, 10, 0, 0, 46, dur_ticks=2400),
    uart.B3TimelineWriteStep(1, 64, 10, 1, 5, 46, dur_ticks=1400),
    uart.B3TimelineWriteStep(2, 64, 10, 1, 5, 65, dur_ticks=800),
)
frames = [x.encode() for x in steps]
play = uart.B4TimelineCtrl(1, 255, 1, 3).encode()
status = uart.B6QueryStatus(0).encode()
