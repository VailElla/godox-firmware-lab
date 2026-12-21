/* Separate the frame being prepared from a completed digital main flash.
 * The native conversion still owns the calibration and rounding rules. */
#include "controls.h"

typedef struct {
    volatile u8 *protocol, *hss;
    volatile u32 *ticks;
    u32 standard_start, standard_end;
} MeterBoard;

typedef struct {
    u8 values[5], fec[5], mode, sync, mask, tcm;
} Reading;

typedef struct {
    u32 magic;
    Reading draft, complete;
    u32 staged_at;
    u8 phase;
} State;

#define CFG ((const MeterBoard *)0x080f3a00u)
#define STATE ((volatile State *)0x2005fda0u)
#define MAGIC 0x324d4354u

_Static_assert(sizeof(State) <= 48, "X3 metering RAM");

static unsigned protocol(void) {
    return CFG->protocol && *CFG->protocol == 1;
}

static int current(const volatile Reading *r) {
    return r->mode == protocol() && r->sync == !!*CFG->hss &&
           r->tcm && r->tcm == IN_RAM(0x2000006bu);
}

static void clear(void) {
    STATE->phase = 0;
    STATE->complete.mask = 0;
    STATE->magic = MAGIC;
}

void x3m_observe(unsigned group, unsigned key, unsigned value, u32 origin) {
    /* Only accept the hot shoe decoder's frame source. Ordinary test,
     * USB property, manual and lighting-control paths cannot take a sample. */
    int linear = origin >= 0x080ed000 && origin < 0x080ee000;
    if (!linear && (origin < CFG->standard_start || origin >= CFG->standard_end)) return;
    volatile Reading *d = &STATE->draft;
    if (group == 0x50 && key == 0xb3) {
        if (STATE->magic != MAGIC) clear();
        STATE->phase = 0;
        d->tcm = IN_RAM(0x2000006bu);
        d->mode = linear;
        d->sync = !!value;
        d->mask = 0;
        if (STATE->complete.mode != d->mode || STATE->complete.sync != d->sync ||
            STATE->complete.tcm != d->tcm) STATE->complete.mask = 0;
        if (d->tcm && protocol() == (unsigned)linear) STATE->phase = 1;
        return;
    }
    if (STATE->phase != 1 || d->mode != linear) return;
    if (group == 0x50 && key == 0xb4) {
        STATE->staged_at = *CFG->ticks;
        STATE->phase = value == 2 && d->mask ? 2 : 0;
    } else if (group >= 10 && group < 10 + ttl_addresses(BOARD->metered) &&
               key == (linear ? 0xe5u : 0xb9u)) {
        unsigned i = group - 10;
        const volatile Group *g = BOARD->group + i;
        if (g->mode != 1 || (g->flags >> 6) != 3) return;
        d->values[i] = value;
        d->fec[i] = g->fec;
        d->mask |= 1u << i;
    }
}

void x3m_done(void) {
    volatile Reading *d = &STATE->draft;
    unsigned pending = STATE->phase;
    STATE->phase = 0;
    if (STATE->magic != MAGIC || pending != 2 || *CFG->ticks - STATE->staged_at > 250 ||
        !current(d)) return;
    volatile Reading *r = &STATE->complete;
    r->mode = d->mode;
    r->sync = d->sync;
    r->tcm = d->tcm;
    unsigned mask = 0;
    for (unsigned i = 0; i < ttl_addresses(BOARD->metered); ++i) {
        const volatile Group *g = BOARD->group + i;
        if ((d->mask & (1u << i)) && g->mode == 1 && (g->flags >> 6) == 3 && d->fec[i] == g->fec) {
            r->values[i] = d->values[i];
            r->fec[i] = d->fec[i];
            mask |= 1u << i;
        }
    }
    r->mask = mask;
}

void x3m_cancel(void) {
    STATE->phase = 0;
}

unsigned x3m_take(unsigned i) {
    volatile Reading *r = &STATE->complete;
    if (i >= ttl_addresses(BOARD->metered) || STATE->magic != MAGIC || !current(r)) {
        clear();
        return 256;  /* native invalid-reading sentinel */
    }
    if (!(r->mask & (1u << i))) return 256;
    r->mask &= ~(1u << i);
    const volatile Group *g = BOARD->group + i;
    return (g->flags >> 6) == 3 && g->fec == r->fec[i] ? r->values[i] : 256;
}

void x3m_membership(unsigned i) {
    if (i >= 16) return;
    volatile Group *group = BOARD->group + i;
    if (!supported(i)) group->flags &= ~(VISIBLE | ENABLED);
    if (!group->mode && !within(group->power)) group->flags &= ~ENABLED;
    if (i < ttl_addresses(BOARD->metered)) {
        STATE->complete.mask &= ~(1u << i);
        STATE->draft.mask &= ~(1u << i);
    }
}
