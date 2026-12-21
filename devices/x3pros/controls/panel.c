/* X3 Pro. Board addresses are provided by the checked adapter. The
 * manufacturer control flow still owns camera and radio I/O. */
#include <stdint.h>
#include <stddef.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
#define B(a) (*(volatile u8 *)(a))
#define W(a) (*(volatile u32 *)(a))
#define PTR(a) (*(void **)(a))
#define FN(p, result, ...) ((result (*)(__VA_ARGS__))((p) | 1u))
#define BIT(i) (1u << (i))

typedef struct {
    u32 draw, step_click, step_drag, hal, text, invalidate, config, groups;
    u32 unpack, factory, power, all, set, tx4, queue, packet, busy, fast;
    u32 short_tx, receiver, tcm, conv, hss, protocol, limit, boost, ttl;
    u32 ticks, modal, drawer, saved_flags, preset;
} Board;
#define P ((const Board *)0x081e2000u)
_Static_assert(sizeof(Board) == 128, "adapter mismatch");

typedef struct {
    u8 mode, power, fec, flags, lamp, follow, zoom, automatic, cct, flash;
} Group;
typedef struct {
    u8 values[5], fec[5], mask, profile, linear, hss, sync;
} Reading;
typedef struct {
    u32 magic, staged, expires;
    u16 hold;
    u8 touch, phase, message, reserved;
    s16 x,y;
    Reading draft, complete;
} Runtime;
#define S ((volatile Runtime *)0x20183100u)
_Static_assert(sizeof(Runtime) <= 256 && sizeof(Group) == 10, "RAM");
#define MAGIC 0x33504f57u
#define GROUP(i) (((volatile Group *)P->groups) + (i))
#define CONFIG(i) B(P->config + (i))
#define TCM B(P->tcm + 3)
#define TICKS W(P->ticks)
#define LOW B(P->saved_flags)
#define OVER B(P->saved_flags + 1)
#define SAVE B(0x2000067du)
#define ON_LOW 0x96
#define ON_OVER 0x4b
#define OFF_LOW 0x69
#define OFF_OVER 0xb4
#define BOOST 254u
#define NONE 255u

enum { MANUAL, TTL, MULTI };
enum { NO_NOTE, RETRY, INVALID, EMPTY };
static unsigned enter(void) {
    u32 before;
    __asm__ volatile ("mrs %0,primask\n cpsid i" : "=r"(before) :: "memory");
    return before;
}
static void leave(u32 before) {
    __asm__ volatile ("msr primask,%0" :: "r"(before) : "memory");
}
static void clear(volatile void *target, unsigned n) {
    volatile u8 *data = target;
    while (n--) *data++ = 0;
}
static void initialize(void) {
    clear(S,sizeof(*S));
    S->magic = MAGIC;
}
static void start(void) {
    if (S->magic != MAGIC) initialize();
}
static void reset_measurements(void) {
    S->phase = S->draft.mask = S->complete.mask = 0;
}
static void note(unsigned message) {
    S->message = message;
    S->expires = TICKS + 1500;
}
static unsigned low(void) { return P->limit > 90 && LOW == ON_LOW; }
static unsigned boost(void) { return P->boost && OVER == ON_OVER; }
static unsigned linear(void) { return P->protocol && B(P->protocol) == 1; }
static unsigned cap(void) {
    unsigned limit = P->limit;
    if (!low() && limit > 90) limit = 90;
    unsigned v = CONFIG(1);
    if (v < 70 || v > 130 || v % 10) v = 80;
    return v < limit ? v : limit;
}
static int allowed(unsigned power) {
    return power == BOOST ? boost() : power <= cap();
}
static unsigned nearest(unsigned value) {
    unsigned rest = value % 10;
    return value - rest + (rest < 2 ? 0 : rest < 5 ? 3 : rest < 9 ? 7 : 10);
}
static void guard(unsigned i) {
    volatile Group *g = GROUP(i);
    if ((g->flags & 0x80) && g->mode == MANUAL && !allowed(g->power)) {
        g->flags &= ~0x40;
        S->hold |= BIT(i);
    } else {
        S->hold &= ~BIT(i);
    }
}
static void guard_all(void) {
    for (unsigned i=0; i<16; ++i) guard(i);
}
void panel_reconcile(void) {
    /* Preserve requests outside the active range. The old STEP loop
     * rounded 0xfe and then silently raised every out-of-range group. */
    start();
    for (unsigned i = 0; i < 16; ++i) {
        volatile Group *g = GROUP(i);
        if ((g->flags & 0x80) && g->mode == MANUAL && !CONFIG(2) &&
            g->power != BOOST && allowed(g->power))
            g->power = nearest(g->power);
        guard(i);
    }
}
static void save_choices(void) {
    if (LOW != ON_LOW) LOW = OFF_LOW;
    if (OVER != ON_OVER) OVER = OFF_OVER;
    SAVE = 1;
}
void panel_boot(void) {
    FN(P->unpack, void, void)();
    initialize();
    if (LOW != ON_LOW) LOW = OFF_LOW;
    if (OVER != ON_OVER) OVER = OFF_OVER;
    guard_all();
}
void panel_reset(void) {
    FN(P->factory, void, void)();
    initialize();
    LOW = OFF_LOW;
    OVER = OFF_OVER;
    B(P->saved_flags-1) = 0;
    save_choices();
}
void panel_toggle(unsigned button) {
    start();
    if ((button == 1 && P->limit > 90) || (button == 2 && P->boost)) {
        unsigned irq = enter();
        if (button == 1) LOW = low() ? OFF_LOW : ON_LOW;
        else OVER = boost() ? OFF_OVER : ON_OVER;
        reset_measurements();
        guard_all();
        save_choices();
        leave(irq);
    }
}

void panel_adjust(unsigned i, int delta) {
    if (i >= 16 || !delta) return;
    start();
    volatile Group *g = GROUP(i);
    unsigned v = g->power;
    if (!allowed(v)) {
        if (v == BOOST && delta < 0) g->power = 0;
        else if (v < BOOST && delta > 0) g->power = cap();
    } else if (!(!v && delta > 0 && !boost()) && !(v == cap() && delta < 0)) {
        FN(P->power, void, unsigned, int)(i, delta);
        if (!allowed(g->power)) g->power = delta < 0 ? cap() : v;
    }
    guard(i);
}

void panel_all(int delta) {
    if (!delta) return;
    for (unsigned i=0; i<16; ++i) {
        const volatile Group *g = GROUP(i);
        if ((g->flags & 0xc0) != 0xc0 || g->mode != MANUAL) continue;
        unsigned v = g->power;
        if (!allowed(v) || (delta > 0 && v == (boost() ? BOOST : 0)) ||
            (delta < 0 && v == cap())) return;
    }
    FN(P->all, void, int)(delta);
}

void panel_set(u32 model, unsigned group, unsigned key, unsigned value) {
    if (group >= 16) return;
    start();
    if (key == 1 && !allowed(value)) {
        note(INVALID);
        return;
    }
    FN(P->set, void, u32, unsigned, unsigned, unsigned)(model,group,key,value);
    guard(group);
}

static unsigned limit_packet(unsigned key, unsigned value) {
    if (key != 0xbc || value == NONE || allowed(value)) return value;
    start();
    note(INVALID);
    return NONE;
}
u32 panel_queue(unsigned cmd, unsigned group, unsigned key, unsigned value) {
    if (cmd == 0xa9) value = limit_packet(key,value);
    return FN(P->queue,u32,unsigned,unsigned,unsigned,unsigned)(cmd,group,key,value);
}

static int current(const volatile Reading *r) {
    return r->profile && r->profile == TCM && r->linear == linear() &&
           r->sync == B(P->tcm) && r->hss == !!B(P->hss);
}
static int eligible(unsigned i) {
    const volatile Group *g = GROUP(i);
    return i < P->ttl && g->mode == TTL && (g->flags & 0xc0) == 0xc0;
}
static void observe(unsigned group, unsigned key, unsigned value, u32 from) {
    int lin = from >= 0x081e8000 && from < 0x081ec000;
    if (!lin && (from < P->receiver || from >= P->receiver + 0xc00)) return;
    start();
    volatile Reading *r = &S->draft;
    if (group == 80 && key == 0xb3) {
        reset_measurements();
        if (value > 1 || !TCM || (unsigned)lin != linear()) return;
        r->profile = TCM;
        r->sync = B(P->tcm);
        r->linear = lin;
        r->hss = value;
        S->phase = 1;
        return;
    }
    if (S->phase != 1 || lin != r->linear) return;
    if (group == 80 && key == 0xb4) {
        S->staged = TICKS;
        S->phase = value == 2 && r->mask ? 2 : 0;
        return;
    }
    if (group < 10 || group >= 10 + P->ttl || key != (lin ? 0xe5u : 0xb9u)) return;
    unsigned i = group-10;
    if (eligible(i)) {
        r->values[i] = value;
        r->fec[i] = GROUP(i)->fec;
        r->mask |= BIT(i);
    }
}
u32 panel_transmit(u32 a,u32 b,u32 c,u32 d) {
    /* Capture the last command on the actual TX path. A muted frame
     * never reaches this routine. Preserve all four original arguments. */
    u32 caller = (u32)__builtin_return_address(0);
    volatile u8 *buf = (volatile u8 *)P->packet;
    u8 cmd = buf[0], group = buf[1], key = buf[2], value = buf[3];
    if (cmd == 0xa9) {
        unsigned next = limit_packet(key,value);
        if (next != value) buf[3] = value = next;
    }
    u32 result = FN(P->tx4,u32,u32,u32,u32,u32)(a,b,c,d);
    if (cmd == 0xa9) observe(group,key,value,caller);
    return result;
}

static void done(void) {
    if (S->magic != MAGIC || S->phase != 2) return;
    S->phase = 0;
    const volatile Reading *a = &S->draft;
    volatile Reading *b = &S->complete;
    if (TICKS-S->staged > 250 || !current(a)) return;
    b->mask = 0;
    b->profile = a->profile;
    b->sync = a->sync;
    b->linear = a->linear;
    b->hss = a->hss;
    for (unsigned i=0; i<P->ttl; ++i)
        if ((a->mask & BIT(i)) && eligible(i) && a->fec[i] == GROUP(i)->fec) {
            b->values[i] = a->values[i];
            b->fec[i] = a->fec[i];
            b->mask |= BIT(i);
        }
}
void panel_fire(unsigned command) {
    int busy = B(P->busy);
    FN(P->short_tx,void,unsigned)(command);
    if (!busy && command == 0x19) done();
    else reset_measurements();
}
void panel_fast(unsigned a, unsigned b) {
    FN(P->fast,void,unsigned,unsigned)(a,b);
    done();
}
void panel_take(unsigned i) {
    /* Entered from MODE after the group byte has switched to M. */
    if (i >= P->ttl) return;
    start();
    volatile Reading *r = &S->complete;
    volatile Group *g = GROUP(i);
    unsigned mask = r->mask;
    r->mask &= ~BIT(i);
    if (TCM) {
        if (current(r) && (mask & BIT(i)) && (g->flags & 0xc0) == 0xc0 && r->fec[i] == g->fec) {
            /* The standard calibration reads the menu sync byte. Use
             * the completed shot's B3, even for camera-selected HSS.
             * Conversion is a pure native lookup with no I/O. */
            unsigned irq = enter();
            unsigned saved = B(P->tcm);
            B(P->tcm) = r->hss;
            unsigned v = FN(P->conv,unsigned,unsigned,unsigned)(r->values[i],i);
            B(P->tcm) = saved;
            leave(irq);
            if (v <= cap()) g->power = v;
            else note(INVALID);
        } else note(RETRY);
    }
    guard(i);
}

#include "screen.h"

/* Freestanding aggregate initialization for the native text style. */
void *memset(void *ptr, int value, size_t n) {
    volatile u8 *data = ptr;
    while (n--) *data++ = value;
    return ptr;
}
