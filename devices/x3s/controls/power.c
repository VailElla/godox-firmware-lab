/* X3 physical buttons, dial, touch range, ALL headroom and saved settings. */
#include "controls.h"
#include "detail.h"

static int ticks(unsigned value) {
    if (!*BOARD->step) return value;
    unsigned r = value % 10;
    return (value / 10) * 3 + (r >= 7 ? 2 : r >= 3 ? 1 : 0);
}

static int power(int index) {
    if (index < 0) return overdrive() ? BOOST : 0;
    if (!*BOARD->step) return index;
    return index / 3 * 10 + (index % 3 == 2 ? 7 : index % 3 == 1 ? 3 : 0);
}

unsigned x3p_top(void) {
    return overdrive() ? BOOST : 0;
}

unsigned x3p_step(u8 before, int8_t delta) {
    if (before == OFF) return OFF;
    if (!within(before)) return delta ? (before == BOOST ? 0 : *BOARD->minimum) : before;
    int position = (before == BOOST ? -1 : ticks(before)) - delta;
    return position > ticks(*BOARD->minimum) ? *BOARD->minimum : (unsigned)power(position);
}

unsigned x3p_max(void) {
    return ticks(*BOARD->minimum) + overdrive();
}

unsigned x3p_position(u8 value) {
    if (value == BOOST) return x3p_max();
    return within(value) ? ticks(*BOARD->minimum) - ticks(value) : 0;
}

unsigned x3p_slider(u8 position) {
    return power(ticks(*BOARD->minimum) - position);
}

void x3p_room(u16 *down, u16 *up) {
    unsigned dn = 127, inc = 127, found = 0;
    for (unsigned i = 0; i < 10; ++i) {
        volatile Group *g = BOARD->group + i;
        if (!supported(i) || (g->flags >> 6) != 3) continue;
        int d, u;
        if (g->mode == 0 && within(g->power)) {
            int p = g->power == BOOST ? -1 : ticks(g->power);
            d = ticks(*BOARD->minimum) - p;
            u = p + overdrive();
        } else if (g->mode == 1 && i < ttl_addresses(BOARD->metered) && g->fec <= 60) {
            d = ticks(g->fec);
            u = ticks(60 - g->fec);
        } else continue;
        found = 1;
        if ((unsigned)d < dn) dn = d;
        if ((unsigned)u < inc) inc = u;
    }
    *down = found ? dn : 0;
    *up = found ? inc : 0;
}

/* Quarantine before another frame can be sent. A request outside the
 * new range stays in its group. Turning a switch on never arms a group. */
void x3p_enforce(unsigned floor) {
    if (floor < 70 || floor % 10) floor = 80;
    *BOARD->minimum = floor > cap() ? cap() : floor;
    for (unsigned i = 0; i < 16; ++i) {
        volatile Group *g = BOARD->group + i;
        if (!supported(i)) {
            g->flags &= ~(ENABLED | VISIBLE);
            g->lamp &= 127;
        } else if (g->mode == 1 && i >= ttl_addresses(BOARD->metered)) {
            if (i >= 5) g->mode = 0;
            g->flags &= ~ENABLED;
        } else if (!g->mode && !within(g->power))
            g->flags &= ~ENABLED;
    }
    if (IN_RAM(0x20000065u) > *BOARD->minimum)
        IN_RAM(0x20000034u) &= 0x80;
}

unsigned x3p_ttl_limit(void) {
    return ttl_addresses(BOARD->metered);
}

void x3p_restore(void) {
    clear_detail();
    *(volatile u32 *)0x2005fda0u = 0;  /* no stale group measurements */
    /* The old loader substituted 1/256 for a saved out-of-range request.
     * Recover the raw code before enforcement, including previously hidden
     * extensions. Do not activate it, even if its new ceiling changed. */
    for (unsigned i = 0; i < 10; ++i) {
        unsigned before = BOARD->saved[15 + 6 * i];
        if (before > cap() || before > *BOARD->minimum || before == BOOST)
            BOARD->group[i].power = before;
    }
    x3p_enforce(*BOARD->minimum);
}

void x3p_reset(void) {
    clear_detail();
    *(volatile u32 *)0x2005fda0u = 0;  /* no stale group measurements */
    choose(LOW, 0);
    choose(OD, 0);
    for (unsigned i = 6; i < 16; ++i) {
        if (!supported(i)) {
            BOARD->saved[17 + i * 6] = 0;
            BOARD->saved[18 + i * 6] &= 127;
        }
    }
    x3p_enforce(80);
}

static unsigned length(void) {
    return cap() / 10 - 6;
}

void x3p_init_selection(Obj roller) {
    unsigned i = *BOARD->minimum / 10;
    if (i < 7 || i - 7 >= length()) i = 7;
    BOARD->select(roller, i - 7 + (*BOARD->decimal ? length() : 0), 0);
}

void x3p_minimum(void *event) {
    if (((u8 *)event)[8] != 28 || BOARD->busy[11]) return;
    unsigned index = BOARD->choice(((Obj *)event)[1]);
    unsigned n = length();
    if (index >= 2 * n) return;
    *BOARD->decimal = index >= n;
    x3p_enforce(70 + 10 * (index % n));
    *BOARD->dirty = 1;
}

const char *x3p_options(Obj roller) {
    BOARD->font_style(roller, BOARD->big_font, 0);
    return expanded() ? BOARD->extended_options : BOARD->limited_options;
}

unsigned x3p_filter(unsigned group, unsigned property, unsigned value) {
    if (property == 0xbc && group < 16) {
        unsigned i = (group + 6) & 15;
        if (!supported(i) || !within(value)) return OFF;
    }
    return value;
}
