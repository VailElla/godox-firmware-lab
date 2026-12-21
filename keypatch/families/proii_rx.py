"""Independent reception preference for the four TTL Pro II boards.

Store a single marked value in the unused byte after KEY. Stock records,
partial writes, erased records and reset all choose automatic reception.
The fifth byte after the telemetry base is free on the studio boards.
"""

STANDARD = 0xA5
OFFSET = 5


def filter_extensions(a, state):
    # The transmitter has already sent the compatibility B9. Only E0..E5
    # reach here. Keep group, packet, B9 profile and energy registers intact.
    a.ldrb_i(4, 4, OFFSET)
    a.cmp_i(4, STANDARD)
    a.bcc16("eq", "nttl_pop_exit")
    a.ldr_lit(4, state)


def restore(a, page, offset, temp, pointer, state):
    a.ldrb_i(temp, page, offset)
    a.cmp_i(temp, STANDARD)
    a.bcc16("eq", "rx_valid")
    a.movs(temp, 0)
    a.label("rx_valid")
    a.ldr_lit(pointer, state)
    a.strb_i(temp, pointer, OFFSET)


def toggle(a, state):
    a.ldr_lit(2, state)
    a.ldrb_i(3, 2, OFFSET)
    a.eor_i(3, 3, STANDARD)
    a.strb_i(3, 2, OFFSET)
