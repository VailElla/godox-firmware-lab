/* Shared Thumb-1 controls. Every board-specific address and scale is
 * provided by the verified profile. Pairing and radio setup are native. */
#include <stdint.h>
#include <stddef.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
#define B(p) (*(volatile u8 *)(p))
#define W(p) (*(volatile u32 *)(p))
#define BIT(i) (1u << (i))
#define FN(p, result, ...) ((result (*)(__VA_ARGS__))((p) | 1u))

struct Profile {
    u32 config, cursor, frame, glyph, menu, pack, unpack, reset, step;
    u32 erase, unlock, program, lock, settle, pages;
    u32 zoom, build, floor, last, ttl, brand, bias, bias_hs;
    u32 ticks, begin, end, sync, sync_mask, group_mode, muted, shutter;
};
#define P ((const struct Profile *)0x08018800u)
_Static_assert(sizeof(*P) <= 128, "profile overflow");

enum { TTL, M, OFF };
enum { LINEAR = 1, LOW = 2, OD = 4, BOOST = 254, NONE = 255, READY = 0x73 };
#define CFG(i) B(P->config + (i))
#define MODE(i) B(P->config - 64 + (i))
#define POWER(i) B(P->config - 48 + (i))
#define FEC(i) B(P->config - 32 + (i))
#define ZOOM(i) B(P->zoom + (i))
#define LAMP(i) B(P->config - 112 + (i))
#define FIXED(i) B(P->config - 96 + (i))
#define LEVEL(i) B(P->config - 80 + (i))
#define WIDE B(P->group_mode)
#define TCM CFG(6)
#define CURSOR B(P->cursor)
#define EDIT B(P->cursor - 1)
#define NOW W(P->ticks)

struct Row {
    u8 mode, power, fec, zoom, lamp, fixed, level;
};
struct Scene {
    u8 slot, version, wide, used;
    struct Row rows[16];
};
struct Bank {
    u32 magic, seq;
    struct Scene slots[5];
    u32 crc, commit;
};
struct Reading {
    u8 value[5], fec[5], mask, sync, context, linear, tcm;
};
struct State {
    u8 ready, flags, note, slot;
    u16 hold;
    u8 phase, reserved;
    u32 changed, staged;
    struct Reading draft, completed;
    struct Bank work;
};
_Static_assert(sizeof(struct Bank) == 596, "scene ABI");
_Static_assert(sizeof(struct State) <= 768, "SRAM exceeds reserved range");
#define S ((volatile struct State *)0x20003000u)

static void fill(volatile void *p, unsigned count, u8 value) {
    volatile u8 *d = p;
    while (count--) *d++ = value;
}
static unsigned enter(void) {
    u32 previous;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(previous) :: "memory");
    return previous;
}
static void leave(unsigned previous) {
    __asm__ volatile("msr primask,%0" :: "r"(previous) : "memory");
}
static unsigned flags(void) {
    return S->ready == READY ? S->flags & P->build : 0;
}
static int visible(unsigned i) {
    return i < 16 && (WIDE == 1 || (i >= 10 && i < 15));
}
static int metered(unsigned i) {
    return i >= 10 && i < 10 + P->ttl && WIDE == 0;
}
static unsigned maximum(void) {
    if (flags() & LOW) return P->floor;
    /* Native STEP offers 1/128, 1/256 and 1/512 in both dial modes. */
    unsigned j = CFG(4);
    if (j > 5) j = 0;
    unsigned limit = 70 + 10 * (j >= 3 ? j - 3 : j);
    return P->floor < limit ? P->floor : limit;
}
static int allowed(unsigned value) {
    return value == BOOST ? !!(flags() & OD) : value <= maximum();
}
static void guard(void) {
    for (unsigned i = 0; i < 16; ++i) {
        if (!visible(i)) continue;
        if (MODE(i) != TTL && !allowed(POWER(i))) {
            MODE(i) = OFF;
            S->hold |= BIT(i);
        } else if (MODE(i) == TTL && !metered(i)) {
            MODE(i) = OFF;
        } else if (MODE(i) != OFF || allowed(POWER(i))) {
            S->hold &= ~BIT(i);
        }
    }
}
static void forget(void) {
    S->phase = S->completed.mask = S->draft.mask = 0;
}
static void notify(unsigned note, unsigned slot) {
    S->note = note;
    S->slot = slot;
    S->changed = NOW;
}

#include "scenes.h"

/* Byte 3 is padding in the native header. Native pack also emits zeros
 * at 138 and 139. Neither field is consumed by the settings decoder. */
static unsigned checksum(unsigned value) {
    unsigned c = 0x93 ^ value;
    for (unsigned j = 0; j < 8; ++j)
        c = (c >> 1) ^ (c & 1 ? 0x8c : 0);
    return c;
}
static void init(unsigned value) {
    fill(S, offsetof(struct State, work), 0);
    S->flags = value & P->build;
    S->ready = READY;
}
void panel_pack(volatile u8 *dst, unsigned a, unsigned b) {
    FN(P->pack, void, volatile u8 *, unsigned, unsigned)(dst, a, b);
    if (S->ready == READY && dst[0] == 0x55 && dst[1] == 0xaa) {
        dst[3] = 0xd3;
        dst[138] = 0x50 | flags();
        dst[139] = checksum(dst[138]);
    }
}
void panel_factory(volatile u8 *dst, unsigned a, unsigned b) {
    init(0);
    panel_pack(dst, a, b);
}
void panel_reset(void) {
    init(0);
    FN(P->reset, void, void)();
}
void panel_boot(volatile u8 *src) {
    FN(P->unpack, void, volatile u8 *)(src);
    unsigned valid = src[0] == 0x55 && src[1] == 0xaa;
    unsigned known = valid && src[3] == 0xd3 && (src[138] & 0xf8) == 0x50 &&
                     src[139] == checksum(src[138]);
    init(known ? (src[138] & 7) : 0);
    if (valid) {
        /* The native unpacker copies bytes 118..119 to levels 0..1 and
         * skips levels 2..3. Pack writes all sixteen in group order. */
        for (unsigned i = 0; i < 4; ++i) {
            unsigned value = src[116 + i];
            LEVEL(i) = value >= 10 && value <= 100 ? value : 50;
        }
        guard();
    }
}
unsigned panel_step(unsigned dir, unsigned value) {
    unsigned next = FN(P->step, unsigned, unsigned, unsigned)(dir, value);
    if (!allowed(value)) {
        /* Moving back into range is an explicit dial action. */
        if ((value == BOOST && dir) || (value != BOOST && value < BOOST && !dir))
            return value == BOOST ? 0 : maximum();
        return value;
    }
    if (next == BOOST && !(flags() & OD)) return 0;
    return allowed(next) ? next : maximum();
}

/* The native ALL loop first checks every participating group, then
 * changes them. Apply the runtime range during that first pass. */
unsigned panel_edge(unsigned dir, unsigned value) {
    if (!allowed(value)) return 1;
    return dir ? value == maximum() : value == ((flags() & OD) ? BOOST : 0);
}

static unsigned setting(unsigned index) {
    unsigned n = P->last;
    for (unsigned mask = 1; mask <= OD; mask <<= 1)
        if ((P->build & mask) && ++n == index) return mask;
    return 0;
}
void panel_toggle(unsigned index) {
    unsigned mask = setting(index);
    if (!mask) return;
    unsigned irq = enter();
    if (S->ready != READY) init(0);
    S->flags ^= mask;
    forget();
    guard();
    leave(irq);
}
static void text(unsigned line, unsigned x, const char *s) {
    while (*s && x < 137) {
        unsigned c = *s++;
        if (c != ' ') {
            unsigned g = c >= 'A' ? c - 'A' + 10 : (c == '>' ? 0x41 : c - '0');
            FN(P->glyph, void, unsigned, unsigned, unsigned, unsigned)(line, x, g, 0);
        }
        x += 8;
    }
}
static void inverse(unsigned line) {
    for (unsigned i = 0; i < 288; ++i) B(P->frame + 144 * line + i) ^= 255;
}
void panel_menu(void) {
    if (CURSOR <= P->last || EDIT > 1) {
        FN(P->menu, void, void)();
        return;
    }
    text(17, 4, EDIT ? "SET TO RETURN" : "LIGHT SETTINGS");
    for (unsigned j = 1; j <= 3; ++j) {
        unsigned mask = setting(P->last + j);
        if (!mask) break;
        unsigned line = 16 - 4 * j;
        unsigned on = flags() & mask;
        text(line + 1, 10, mask == LINEAR ? "TTL TX" : mask == LOW ? "LOW" : "OD");
        text(line + 1, 92, mask == LINEAR ? (on ? "LIN" : "STD") : (on ? "ON" : "OFF"));
        if (CURSOR == P->last + j) {
            if (EDIT) text(line + 1, 81, ">");
            inverse(line);
        }
    }
}
void panel_banner(void) {
    if (S->ready != READY || B(0x20000115u)) return;
    guard();
    unsigned n = S->note;
    if (NOW - S->changed > 1400) S->note = n = 0;
    if (!n && S->hold) n = HELD;
    if (!n || n > HELD) return;
    if (B(P->cursor - 2) == 1 && n == HELD) return;
    static const char *const label[] = {"", "SAVED", "LOADED", "EMPTY", "CHECK GROUP",
                                       "SAVE ERROR", "RETRY TTL", "POWER HOLD"};
    fill((volatile void *)(P->frame + 16 * 144), 288, 0);
    text(17, 6, label[n]);
    if (n <= EMPTY && S->slot < 5) {
        char slot[] = {'P', (char)('1' + S->slot), 0};
        text(17, 114, slot);
    }
    inverse(16);
}

/* Only a camera-driven preparation may stage a sample. Subscribe to the
 * final B9 or E5 value, never to a user-interface estimate of the shot. */
static unsigned context(void) {
    return B(P->sync) & P->sync_mask;
}
static int current(const volatile struct Reading *r) {
    return TCM && TCM == r->tcm && r->linear == (flags() & LINEAR) &&
           !WIDE && context() == r->context;
}
static void sample(unsigned group, unsigned key, unsigned v, u32 origin) {
    volatile struct Reading *p = &S->draft;
    if (group == 80 && key == 0xb3) {
        forget();
        if (origin < P->begin || origin >= P->end || v > 1 || !TCM || WIDE) return;
        p->linear = flags() & LINEAR;
        p->tcm = TCM;
        p->sync = v;
        p->context = context();
        p->mask = 0;
        S->phase = 1;
        return;
    }
    if (S->phase != 1) return;
    if (group == 80 && key == 0xb4) {
        S->staged = NOW;
        S->phase = v == 2 && p->mask && current(p) ? 2 : 0;
        return;
    }
    if (metered(group) && MODE(group) == TTL && key == (p->linear ? 0xe5u : 0xb9u)) {
        unsigned i = group - 10;
        p->value[i] = v;
        p->fec[i] = FEC(group);
        p->mask |= BIT(i);
    }
}
void panel_fire(unsigned command, u32 origin) {
    if (S->ready != READY || S->phase != 2) return;
    /* Only the native hot-shoe paths. USB, TEST and wireless remote
     * triggers can all emit identical D5 bytes. */
    const volatile u32 *sites = (const volatile u32 *)P->shutter;
    unsigned caller = origin - 0x08000005u;
    int match = 0;
    for (unsigned i = 0; i < 5; ++i)
        if (sites[i] && sites[i] == caller) match = 1;
    if (!match || (command != 9 && command != 0x19)) {
        S->phase = 0;
        return;
    }
    S->phase = 0;
    volatile struct Reading *p = &S->draft;
    volatile struct Reading *r = &S->completed;
    if (NOW - S->staged > 250 || !current(p)) return;
    r->mask = 0;
    r->linear = p->linear;
    r->context = p->context;
    r->sync = p->sync;
    r->tcm = p->tcm;
    for (unsigned i = 0; i < P->ttl; ++i) {
        if ((p->mask & BIT(i)) && MODE(10 + i) == TTL && FEC(10 + i) == p->fec[i]) {
            r->value[i] = p->value[i];
            r->fec[i] = p->fec[i];
            r->mask |= BIT(i);
        }
    }
}
unsigned panel_value(unsigned group, unsigned key, unsigned v, u32 origin) {
    /* Suppress even the linear header in the default standard mode. */
    if (key >= 0xe0 && key <= 0xe5 && !(flags() & LINEAR)) return 256;
    if (P->muted && (B(P->muted) == 1 || B(P->muted) == 2)) {
        forget();
        return v;
    }
    if (key == 0xbc && v != NONE && !allowed(v)) {
        if (S->ready == READY) {
            if (group < 16) S->hold |= BIT(group);
            notify(HELD, NONE);
        }
        return NONE;
    }
    if (S->ready == READY) sample(group, key, v, origin);
    return v;
}
static int level(const volatile struct Reading *r, int v) {
    if (r->linear || P->brand == 1) return v < 192 ? ((192 - v) * 10 + 4) / 8 : 0;
    if (P->brand == 2) {
        int delta = r->sync ? ((v + 128) & 255) - 68 : v - 58;
        int n = 1206 - delta * 10;
        return n <= 0 ? 0 : (n * 0xaaab) >> 19;
    }
    return 100 + (r->sync ? (int)P->bias_hs : (int)P->bias) - v;
}
void panel_take(unsigned group) {
    volatile struct Reading *r = &S->completed;
    if (S->ready != READY || !metered(group) || !TCM) return;
    unsigned i = group - 10;
    unsigned mask = r->mask;
    r->mask &= ~BIT(i);
    if (!current(r) || !(mask & BIT(i)) || r->fec[i] != FEC(group) || MODE(group) != TTL) {
        notify(RETRY, NONE);
        return;
    }
    int value = level(r, r->value[i]);
    if (value < 0) value = 0;
    if ((unsigned)value > maximum()) {
        notify(RETRY, NONE);
        return;
    }
    if (CFG(4) < 3) {
        unsigned tenths = value;
        unsigned whole = 0;
        while (tenths >= 10) { whole += 10; tenths -= 10; }
        value = whole + (tenths < 2 ? 0 : tenths < 5 ? 3 : tenths < 9 ? 7 : 10);
    }
    POWER(group) = value;
}
