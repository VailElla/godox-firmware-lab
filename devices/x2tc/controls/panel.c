
/* X2T common Thumb-1 layer. All mount-specific addresses come from the
 * verified payload profile. No interrupt, transport or pairing ownership. */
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
    u32 ram, config, selection, page2, cursor, frame, glyph, main, menu;
    u32 saved, record, pack, unlock, erase, program, lock, pages;
    u32 zoom, light, send, build, floor, key_index, chip, ttl_groups, thirds, supplement, mode;
};
#define P ((const struct Profile *)0x08018800)
_Static_assert(sizeof(*P) <= 128, "Profile crosses first instruction");

enum { TTL, M, OFF };
enum { LINEAR = 1, LOW = 2, OD = 4, BOOST = 254, NONE = 255, READY = 0x3d };
enum { SIX, THREE, WIDE };
enum { G0, F0, M4 };
enum { A = 10, D = 13, F = 15 };
#define CFG(i) B(P->config + (i))
#define MODE(i) B(P->config - 64 + (i))
#define POWER(i) B(P->config - 48 + (i))
#define FEC(i) B(P->config - 32 + (i))
#define ZOOM(i) B(P->zoom + (i))
#define LAMP(i) B(P->light + (i))
#define FIXED(i) B(P->light + 16 + (i))
#define LEVEL(i) B(P->light + 32 + (i))
#define GROUP CFG(12)
#define TOP B(P->selection + 4)
#define SEL B(P->selection + 5)
#define LAST B(P->selection + 6)
#define PAGE B(P->page2)
#define CURSOR B(P->cursor)
#define IN_EDIT B(P->cursor - 1)
#define SAVE_KEY (P->key_index + 1)
#define LOAD_KEY (P->key_index + 2)

struct Row {
    u8 mode, power, fec, zoom, lamp, fixed, level;
};
struct Scene {
    u8 slot, version, group_mode, used;
    struct Row row[16];
};
struct Bank {
    u32 magic, seq;
    struct Scene slots[3];
    u32 crc, reserved, commit;
};
struct State {
    u8 ready, flags, slot, draft;
    u8 editing, pending, status, last;
    u16 hold;
    u8 browsing, stop;
    struct Bank work;
};
_Static_assert(sizeof(struct Bank) == 368, "Lighting ABI");
_Static_assert(sizeof(struct State) <= 512, "State exceeds reserved SRAM");
#define S ((volatile struct State *)P->ram)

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
static int visible(unsigned i, unsigned mode) {
    return i < 16 && (mode == WIDE || (i >= A && (mode == SIX || i < D)));
}
static int legal_ttl(unsigned i) {
    return i >= A && i < A + P->ttl_groups && visible(i, GROUP) && GROUP != WIDE;
}
static unsigned maximum(void) {
    return (flags() & LOW) ? P->floor : 80;
}
static int allowed(unsigned p) {
    return p == BOOST ? !!(flags() & OD) : p <= maximum();
}
static void check_groups(void) {
    for (unsigned i = 0; i < 16; ++i) {
        if (!visible(i, GROUP)) continue;
        unsigned m = MODE(i);
        if ((m == M || m == OFF) && !allowed(POWER(i))) {
            MODE(i) = OFF;
            S->hold |= BIT(i);
        } else if (m == TTL && !legal_ttl(i)) {
            /* An old hidden manual row must never turn into an active
             * light solely because the visible range changed. */
            MODE(i) = OFF;
        } else if (m != OFF) {
            S->hold &= ~BIT(i);
        }
    }
}
static void position(void) {
    if (GROUP != SIX) return;
    if (SEL >= A && SEL <= F)
        LAST = SEL;
    if (LAST < A || LAST > F) LAST = A;
    TOP = LAST < D ? A : D;
    /* The native second-page bit hides its third line. */
    PAGE = 0;
}

/* Use only three padding bytes. The two source formats encode them as
 * 00 FF FF, and neither native unpacker reads any of them. */
static unsigned check_flags(unsigned value) {
    unsigned c = 0x87 ^ value;
    for (unsigned j = 0; j < 8; ++j)
        c = (c >> 1) ^ (c & 1 ? 0x8c : 0);
    return c;
}
void panel_pack(volatile u8 *dst) {
    if (S->ready != READY || (u32)dst != P->record) return;
    dst[168] = 0xad;
    dst[170] = flags();
    dst[171] = check_flags(dst[170]);
}
static void init(unsigned value) {
    fill(S, offsetof(struct State, work), 0);
    S->flags = value & P->build;
    S->ready = READY;
}
void panel_factory(volatile u8 *dst) {
    init(0);
    FN(P->pack, void, volatile u8 *)(dst);
}
void panel_boot(void) {
    const volatile u8 *p = (const volatile u8 *)P->saved;
    int known = p[0] == 0x55 && p[1] == 0xaa && p[168] == 0xad &&
                p[170] <= 7 && p[171] == check_flags(p[170]);
    init(known ? p[170] : 0);
    if (!known && GROUP != WIDE) MODE(F) = OFF;
    /* Boot validation can replace an unrecognised 0xff with a bright
     * factory value. A saved M with an invalid value stays suspended.
     * Keep the original request so a later opt-in can recover it. */
    if (p[0] == 0x55 && p[1] == 0xaa) {
        for (unsigned i = 0; i < 16; i++) {
            if (p[4 + i] == M && !allowed(p[36 + i])) {
                POWER(i) = p[36 + i];
                MODE(i) = OFF;
                S->hold |= BIT(i);
            }
        }
    }
    check_groups();
    position();
}

/* The quick group keys still write the native selection. The wheel moves
 * LAST between A-F until SET copies it into SEL. Native edit code then owns
 * the wheel until SET again. Hidden numeric groups are never enumerated. */
unsigned panel_turn(unsigned forward) {
    if (GROUP == WIDE) {
        TOP = (TOP + (forward ? 1 : 15)) & 15;
        PAGE = 0;
        SEL = NONE;
    } else if (GROUP == SIX) {
        unsigned i = LAST;
        if (i < A || i > F) i = A;
        LAST = forward ? (i == F ? A : i + 1) : (i == A ? F : i - 1);
        SEL = NONE;
        S->browsing = 1;
        position();
    }
    return 2;
}
unsigned panel_select(void) {
    if (GROUP == THREE) return PAGE;
    if (GROUP == WIDE)
        SEL = LAST = TOP & 15;
    else {
        position();
        SEL = LAST;
    }
    S->browsing = 0;
    return 2;
}
void panel_mode(void) {
    unsigned i = SEL;
    unsigned before = i < 16 ? MODE(i) : OFF;
    FN(P->mode, void, void)();
    if (i < 16 && SEL == i && !legal_ttl(i) && before == OFF && MODE(i) == TTL) {
        /* Some native MODE loops offer TTL for every address. Numeric
         * groups and F have no extra meter slot. Skip straight to M. */
        MODE(i) = M;
    }
    check_groups();
}
/* Snapshot both stop conditions before the native ALL loop writes any
 * row. Rechecking mid-loop would split the groups at the final step. */
void panel_before_dial(void) {
    S->stop = 0;
    if (B(P->cursor - 5) != 25) return;
    unsigned hi = maximum();
    unsigned lo = (flags() & OD) ? BOOST : 0;
    for (unsigned k = 0; k < 16; k++) {
        if (!visible(k, GROUP) || MODE(k) != M) continue;
        unsigned v = POWER(k);
        if (!allowed(v)) S->stop = 3;
        if (v == hi) S->stop |= 2;
        if (v == lo) S->stop |= 1;
    }
}
unsigned panel_step(unsigned down, unsigned p) {
    unsigned hi = maximum();
    if (B(P->cursor - 5) == 25 && (S->stop & (down ? 2 : 1))) return p;
    if (p == BOOST) return down || !(flags() & OD) ? 0 : BOOST;
    if (p > hi) return hi;
    if (!down && !p) return (flags() & OD) ? BOOST : 0;
    if (down && p == hi) return hi;
    if (CFG(11) >= P->thirds) return down ? p + 1 : p - 1;
    unsigned rem = p;
    while (rem >= 10) rem -= 10;
    if (down) return p - rem + (rem < 3 ? 3 : rem < 7 ? 7 : 10);
    return rem == 0 ? p - 3 : p - rem + (rem > 7 ? 7 : rem > 3 ? 3 : 0);
}

/* Called from the property sender *before* the normal radio driver.
 * Never turn OFF or an invalid command into an in-range bright pulse. */
unsigned panel_value(unsigned group, unsigned key, unsigned val) {
    if (key == 0xbc && val != NONE) {
        if (!allowed(val) || (group < 16 && (S->hold & BIT(group)))) return NONE;
    }
    return val;
}
/* N/S/O/P prepare only their native A-E (P: A-C) rows. Send the
 * remaining visible M/OFF rows once when the user selects All-Shoot.
 * The C/F preparation loops already read the selected range. */
void panel_all(void) {
    if (CFG(9) != 1 || GROUP == THREE) return;
    unsigned start = P->supplement;
    for (unsigned i = 0; i < 16; i++) {
        if (!visible(i, GROUP) || (i >= A && i < start)) continue;
        unsigned m = MODE(i);
        if (m != M && m != OFF) continue;
        FN(P->send, void, unsigned, unsigned, unsigned)(i, 0xb1, 1);
        FN(P->send, void, unsigned, unsigned, unsigned)(i, 0xbc, m == M ? POWER(i) : NONE);
    }
}
static void mark(unsigned row, unsigned x, unsigned y) {
    y += row * 20;
    B(P->frame + (7 - y / 8) * 160 + x) |= 128 >> (y & 7);
}
static void hold_label(unsigned r) {
    /* Seven-pixel text, vertically centred with the native OFF dashes. */
    static const u8 label[] = {127, 8, 8, 8, 127, 0, 62, 65, 65, 65, 62, 0,
                               127, 64, 64, 64, 64, 0, 127, 65, 65, 34, 28};
    for (unsigned x = 0; x < sizeof(label); x++)
        for (unsigned y = 0; y < 7; y++)
            if (label[x] & BIT(y)) mark(r, x + 57, y + 7);
}
void panel_main(void) {
    check_groups();
    position();
    S->pending = S->editing = S->status = 0;
    FN(P->main, void, void)();
    if (GROUP == SIX && SEL == NONE && LAST >= TOP && LAST <= TOP + 2) {
        /* Draw the marker in the unused gutter between the group box
         * and the mode. The LCD stores the bottom page first. */
        unsigned center = 10;
        for (unsigned i = 0; i < 5; ++i) {
            for (unsigned y = center - 4 + i; y <= center + 4 - i; y++)
                mark(LAST - TOP, 20 + i, y);
        }
    }
    if (S->hold) {
        for (unsigned r = 0; r < 3; r++) {
            unsigned i = (TOP + r) & 15;
            if (visible(i, GROUP) && (S->hold & BIT(i)))
                hold_label(r);
        }
    }
}

#include "scenes.h"

static void text(unsigned line, unsigned x, const char *s) {
    while (*s && x <= 152) {
        unsigned c = *s++;
        unsigned glyph = c >= 'A' && c <= 'Z' ? c - 'A' + 10 :
                         c >= '0' && c <= '9' ? c - '0' : c == '>' ? 0x41 : 0x45;
        if (c != ' ') FN(P->glyph, void, unsigned, unsigned, unsigned, unsigned)(line, x, glyph, 2);
        x += 8;
    }
}
static unsigned setting(unsigned cursor) {
    unsigned j = LOAD_KEY + 1;
    for (unsigned mask = 1; mask <= OD; mask <<= 1)
        if ((P->build & mask) && j++ == cursor) return mask;
    return 0;
}
void panel_dial(unsigned index, unsigned forward) {
    S->last = index;
    S->pending = S->status = 0;
    if (index == SAVE_KEY || index == LOAD_KEY) {
        unsigned n = S->slot;
        if (n >= 3) n = 0;
        S->slot = forward ? (n == 2 ? 0 : n + 1) : (n == 0 ? 2 : n - 1);
    } else {
        unsigned mask = setting(index);
        if (!mask) return;
        if (S->editing != index) S->draft = flags();
        S->editing = index;
        S->draft ^= mask;
    }
}
void panel_apply(unsigned index) {
    if (S->last != index) S->pending = 0;
    S->last = index;
    if (index == SAVE_KEY || index == LOAD_KEY) {
        if (S->slot >= 3) return;
        unsigned slot = S->slot;
        int occupied = find_slot(slot) != 0;
        if (index == SAVE_KEY && occupied && S->pending != slot + 1) {
            S->pending = slot + 1;
            IN_EDIT = 0; /* The native epilogue toggles this back on. */
            return;
        }
        S->pending = 0;
        S->status = index == SAVE_KEY ? store(slot) : recall(slot);
        return;
    }
    unsigned mask = setting(index);
    if (mask && S->editing == index) {
        unsigned irq = enter();
        S->flags = (flags() & ~mask) | (S->draft & mask);
        S->editing = 0;
        check_groups();
        leave(irq);
    }
}
void panel_slots(unsigned index) {
    unsigned y = P->key_index == 16 ? 5 : 3;
    text(y, 16, "SAVE");
    text(y - 2, 16, "LOAD");
    if (index != SAVE_KEY && index != LOAD_KEY) return;
    unsigned n = S->slot < 3 ? S->slot : 0;
    char label[] = {'P', '1' + n, 0};
    text(5, 72, label);
    text(5, 102, find_slot(n) ? "OK" : "--");
    text(3, 72, S->pending ? "SET OK" : "SET");
    text(1, 72, S->status == DONE ? "OK" : S->status == LIMIT ? "RANGE" :
         S->status == EMPTY ? "EMPTY" : S->status == FAULT ? "ERROR" : "1-3");
}
void panel_menu(void) {
    unsigned cur = CURSOR;
    if (cur != S->last || !IN_EDIT) S->editing = S->pending = 0;
    if (cur != S->last) S->status = 0;
    S->last = cur;
    if (cur <= LOAD_KEY) {
        FN(P->menu, void, void)();
        if (cur == 12) {
            /* GROUP=0 is six radio groups and remains encoded as zero. */
            fill((volatile u8 *)(P->frame + 4 * 160 + 82), 52, 0);
            fill((volatile u8 *)(P->frame + 5 * 160 + 82), 52, 0);
            text(5, 83, "6 A-F");
        }
        return;
    }
    fill((volatile u8 *)P->frame, 1280, 0);
    unsigned value = S->editing == cur && IN_EDIT ? S->draft : flags();
    unsigned row = 7;
    for (unsigned idx = LOAD_KEY + 1; idx <= LOAD_KEY + 3; idx++) {
        unsigned mask = setting(idx);
        if (!mask) break;
        if (idx == cur) text(row, 2, ">");
        text(row, 16, mask == LINEAR ? "TTL TX" : mask == LOW ? "LOW" : "OD");
        text(row, 95, mask == LINEAR ? (value & mask ? "LIN" : "STD") : value & mask ? "ON" : "OFF");
        row -= 2;
    }
    text(1, 16, IN_EDIT ? "SET OK" : "TX");
}
