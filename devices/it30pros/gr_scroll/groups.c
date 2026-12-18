/* iT30Pro S V1.07: continuous TX/Gr list on the stock LVGL display.
 * The three original cards are a window on the selected groups. Radio
 * slots do not move with the window. Reuse the TX16 RAM window. No USB I/O. */
#include <stdint.h>
#include <stddef.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef void *Obj;
/* rebuild.py supplies four unique Thumb literal markers. The Python
 * planner binds them to the current build's status bar and settings
 * functions, whose addresses vary with the other enhancement options. */
#define STR_IMPL(n) #n
#define STR(n) STR_IMPL(n)
#define CALL(addr, ret, ...) ((ret(*)(__VA_ARGS__))((addr) | 1u))
#define B(a) (*(volatile u8 *)(a))
#define H(a) (*(volatile u16 *)(a))
#define PTR(a) (*(Obj volatile *)(a))
#define MODE(i) B(0x20000581u + (i))
#define POWER(i) B(0x2000058cu + (i))
#define FEC(i) B(0x200005acu + (i))
#define ENABLE(i) B(0x200005c2u + (i))
#define IS_MULTI ((B(0x20000580) & 3) == 2)
#define TX (B(0x200003d8) == 3)
#define SCREEN PTR(0x200006c0)
#define GROUP PTR(0x20000a64)
#define UI(off) PTR(0x20001364u + (off))
#define ROW(i) UI(4u + 4u * (i))
#define EDIT B(0x200005a1)
#define BIT(i) (1u << (i))
enum { TTL = 0, MANUAL = 1, OFF = 2, GROUPS = 16, EMPTY = 16, ABC = 7, PITCH = 71 };
struct gr_state {
    u8 first, init, busy, guard; /* first is a list offset, never a radio address. */
    Obj footer;
    u16 mask, retired, draft;
    u8 bound, open;
    u8 mode[16], power[16], reserved[16], fec[16];
    Obj panel;
    Obj owner;
    u8 pending, loaded, was_multi, ready;
    u16 live; /* radio groups bound to the three native slots */
    u8 reserved_ui[2];
    /* Mirror the native mode, power, compensation, enable and flag arrays. */
    u8 vm[5], vp[5], vf[5], ve[5], bits;
    u8 last_m[4], last_p[4], last_f[4];
};
#define S ((volatile struct gr_state *)0x2001fea0u)
_Static_assert(offsetof(struct gr_state, panel) == 0x50 && sizeof(*S) <= 0xa0, "TX16 RAM");
_Static_assert(offsetof(struct gr_state, vm) == 0x60 && offsetof(struct gr_state, vp) == 0x65 &&
                   offsetof(struct gr_state, vf) == 0x6a && offsetof(struct gr_state, ve) == 0x6f &&
                   offsetof(struct gr_state, bits) == 0x74,
               "view literals");
static const char names[][2] = {"A", "B", "C", "D", "E", "F", "0", "1", "2",
                                "3", "4", "5", "6", "7", "8", "9", ""};
static unsigned count(u16 mask) {
    unsigned n = 0;
    for (; mask; mask &= mask - 1) n++;
    return n;
}
static unsigned nth(u16 mask, unsigned n) {
    for (unsigned i = 0; i < 16; i++)
        if (mask & BIT(i)) {
            if (!n) return i;
            n--;
        }
    return EMPTY;
}
static unsigned idx(unsigned slot) {
    return nth(S->live, slot - 1);
}
static unsigned visible(unsigned slot) {
    return nth(S->mask, S->first + slot - 1);
}
static unsigned lock(void) {
    unsigned p;
    __asm__ volatile("mrs %0, primask\n cpsid i" : "=r"(p)::"memory");
    return p;
}
static void unlock(unsigned p) {
    __asm__ volatile("msr primask, %0" ::"r"(p) : "memory");
}
/* Original loads of r4 / r8 share a literal with non-Gr paths. Patch
 * only the instruction in each Gr branch. These routines preserve flags. */
__attribute__((naked)) void gr_power_r4(void) {
    __asm__ volatile("ldr r0,=0x2000009e\n ldr r4,=0x2001ff05\n bx lr\n .ltorg");
}
__attribute__((naked)) void gr_power_r8(void) {
    __asm__ volatile("ldr r8,=0x2001ff05\n bx lr\n .ltorg");
}
static void save_slots(void) {
    for (unsigned j = 1; j <= 3; j++) {
        unsigned i = idx(j);
        if (i == EMPTY) break;
        S->mode[i] = MODE(j);
        S->power[i] = POWER(j);
        S->fec[i] = FEC(j);
    }
}
/* Keep up to three metered groups in the native slots. Other selected
 * receivers use explicit manual or OFF frames, irrespective of scroll. */
static u16 pick_slots(u16 mask) {
    u16 live = 0;
    unsigned n = 0;
    for (unsigned i = 0; i < 16 && n < 3; i++)
        if ((mask & BIT(i)) && S->mode[i] == TTL) {
            live |= BIT(i);
            n++;
        }
    for (unsigned i = 0; i < 16 && n < 3; i++)
        if ((mask & BIT(i)) && !(live & BIT(i))) {
            live |= BIT(i);
            n++;
        }
    return live;
}
static void load_slots(void) {
    u8 f = B(0x200004be) & ~0x0e;
    u16 before = S->live;
    S->live = pick_slots(S->mask);
    for (unsigned j = 1; j <= 3; j++) {
        unsigned i = idx(j);
        u8 mode = i == EMPTY ? OFF : S->mode[i];
        MODE(j) = mode;
        POWER(j) = i == EMPTY ? 70 : S->power[i];
        FEC(j) = i == EMPTY ? 0 : S->fec[i];
        if (TX && !IS_MULTI) {
            ENABLE(j) = mode != OFF;
            if (mode != OFF) f |= BIT(j);
        }
        if (!S->loaded || before != S->live) {
            B(0x200003fcu + j) = 0xfe;
            B(0x20000401u + j) = 0xfd;
        }
    }
    if (TX && !IS_MULTI) B(0x200004be) = f;
    if (before != S->live && S->loaded) S->pending = 1;
    S->loaded = 1;
}
static void bind_view(void) {
    S->bits = B(0x200004be) & ~0x0f;
    for (unsigned j = 0; j <= 3; j++) {
        unsigned i = j ? visible(j) : EMPTY;
        u8 m = j ? (i == EMPTY ? OFF : S->mode[i]) : MODE(0);
        S->last_m[j] = S->vm[j] = m;
        S->last_p[j] = S->vp[j] = j ? (i == EMPTY ? 70 : S->power[i]) : POWER(0);
        S->last_f[j] = S->vf[j] = j ? (i == EMPTY ? 0 : S->fec[i]) : FEC(0);
        S->ve[j] = m != OFF;
        if (m != OFF) S->bits |= BIT(j);
    }
    S->bound = 1;
}
/* Only deliberate edits change backing data. Rotation of the viewport
 * cannot fire a radio update, move a TTL group, or mark settings dirty. */
static void commit_view(void) {
    if (!S->bound || !S->loaded || !TX || IS_MULTI) return;
    unsigned dirty = 0;
    for (unsigned j = 0; j < 4; j++)
        dirty |= (S->vm[j] ^ S->last_m[j]) | (S->vp[j] ^ S->last_p[j]) | (S->vf[j] ^ S->last_f[j]);
    if (!dirty) {
        /* Poll native camera changes without masking interrupts on each frame. */
        save_slots();
        bind_view();
        return;
    }
    unsigned irq = lock();
    save_slots();
    int changed = 0;
    for (unsigned j = 0; j < 4; j++) {
        u8 m = S->vm[j], p = S->vp[j], t = S->vf[j];
        int dm = m != S->last_m[j], dp = p != S->last_p[j], dt = t != S->last_f[j];
        if (!dm && !dp && !dt) continue;
        if (!j) {
            if (dm) {
                MODE(0) = m;
                ENABLE(0) = m != OFF;
                B(0x200004be) = (B(0x200004be) & ~1u) | (m != OFF);
            }
            if (dp) POWER(0) = p;
            if (dt) FEC(0) = t;
            continue;
        }
        unsigned i = visible(j);
        if (i == EMPTY) continue;
        if (dm) {
            if (m == TTL) {
                unsigned metered = 0;
                for (unsigned k = 0; k < 16; k++)
                    if (k != i && (S->mask & BIT(k)) && S->mode[k] == TTL) metered++;
                if (metered >= 3) m = MANUAL;
            }
            S->mode[i] = m;
        }
        if (dp) S->power[i] = p;
        if (dt) S->fec[i] = t;
        if (!(S->live & BIT(i))) S->pending = 1;
        changed = 1;
    }
    if (changed) load_slots();
    bind_view();
    unlock(irq);
}
static void seed(u16 selection) {
    S->init = 0;
    S->first = 0;
    S->mask = S->live = ABC;
    S->busy = 0;
    S->retired = 0;
    S->pending = 0;
    S->loaded = 0;
    S->was_multi = IS_MULTI;
    S->bound = 0;
    S->guard = 0;
    for (unsigned i = 0; i < 16; i++) {
        S->mode[i] = OFF;
        S->power[i] = 70;
        S->fec[i] = 0;
    }
    save_slots();
    S->mask = selection;
    for (unsigned i = 0; i < 3; i++)
        if (!(selection & BIT(i))) S->mode[i] = OFF;
    if (TX && !IS_MULTI) load_slots();
    bind_view();
    S->init = 1;
}
static void apply_mask(u16 mask) {
    unsigned irq = lock();
    save_slots();
    u16 before = S->mask;
    S->retired = (S->retired | before) & ~mask;
    for (unsigned i = 0; i < 16; i++)
        if ((before ^ mask) & BIT(i)) S->mode[i] = OFF;
    S->mask = mask;
    S->first = 0;
    load_slots();
    bind_view();
    if (before != mask) B(0x200003cf) = 1;
    S->pending = 1;
    unlock(irq);
}

/* Preserve the original ABC values on disk even if the live slots are
   D/E/F. The OEM loader ANDs all five enable flags with 1. Use only
   their high bits, and accept them only with a version tag and CRC-8. */
static u8 crc(u16 mask) {
    u8 c = 0x63;
    for (unsigned j = 0; j < 16; j++) {
        unsigned mix = (c ^ (mask >> j)) & 1;
        c = (c >> 1) ^ (mix ? 0x8c : 0);
    }
    return c;
}
u8 *gr_pack(u8 *record, unsigned nibble) {
    CALL(GR_PACK, void, u8 *, unsigned)(record, nibble);
    if (record != (u8 *)0x20000c04 || !S->init) return record;
    u16 mask = S->mask;
    if (S->loaded) {
        for (unsigned i = 0; i < 3; i++) {
            unsigned m = S->mode[i], p = S->power[i], t = S->fec[i];
            for (unsigned j = 1; j <= 3; j++)
                if (idx(j) == i) {
                    m = MODE(j);
                    p = POWER(j);
                    t = FEC(j);
                }
            record[0x11 + i] = p;
            record[0x20 + i] = m;
            record[0x25 + i] = t;
            if (TX && !IS_MULTI) record[0x2a + i] = m != OFF;
        }
    }
    unsigned check = crc(mask);
    for (unsigned i = 0; i < 4; i++) {
        unsigned v = (mask >> (4 * i)) & 15;
        record[0x29 + i] = (record[0x29 + i] & 1) | (v << 1) | (((check >> (2 * i)) & 3) << 5);
    }
    record[0x2d] = (record[0x2d] & 1) | (0x56 << 1);
    return record;
}
void gr_loaded(void) {
    const u8 *p = (const u8 *)0x20000bdd; /* record at 0x20000bb4 + 0x29 */
    unsigned m = 0, c = 0;
    for (unsigned i = 0; i < 4; i++) {
        m |= ((p[i] >> 1) & 15) << (4 * i);
        c |= ((p[i] >> 5) & 3) << (2 * i);
    }
    seed((p[4] >> 1) == 0x56 && crc(m) == c ? m : ABC);
}
void gr_reset(void) {
    S->init = 0;
    S->first = 0;
    S->mask = S->live = ABC;
    S->retired = 0;
    S->loaded = 0;
    S->pending = 0;
    S->busy = 0;
    S->open = 0;
    S->guard = 0;
    S->bound = 0;
    S->ready = 0;
    S->panel = 0;
    S->owner = 0;
    S->footer = 0;
    S->was_multi = 0;
}
__attribute__((naked)) void gr_boot_tail(void) {
    __asm__ volatile("bl gr_loaded\n ldr r3,=" STR(GR_LOAD) "\n bx r3\n .ltorg");
}
__attribute__((naked)) void gr_reset_tail(void) {
    __asm__ volatile(
        "sub sp,#4\n bl gr_reset\n add sp,#4\n ldr r3,=" STR(GR_RESET) "\n bx r3\n .ltorg");
}

/* Keep existing KEY / replay / 1.1/1 paths. Never use an empty slot as a
   real destination. Only explicitly retired groups receive stop frames. */
void gr_wire(unsigned slot, unsigned key, unsigned val, volatile u8 *buf) {
    unsigned wire;
    if (slot == 0x50)
        wire = slot;
    else if (slot & 0x80)
        wire = slot & 15;
    else if (!slot || !S->init || IS_MULTI || !TX)
        wire = slot + 9;
    else {
        if (slot > 3) return;
        unsigned i = idx(slot);
        if (i == EMPTY) return;
        wire = (i + 10) & 15;
    }
    buf[1] = wire;
    buf[2] = key;
    buf[3] = val;
    CALL(0x080231dc, void, void)();
}
static void send(unsigned slot, unsigned key, unsigned value) {
    CALL(0x08018748, void, unsigned, unsigned, unsigned)(slot, key, value);
}
static void emit(unsigned i, unsigned key, unsigned value, unsigned us) {
    send(0x80 | ((i + 10) & 15), key, value);
    CALL(0x08028048, void, unsigned)(us);
}
static void sync_others(unsigned us) {
    if (!S->init || !TX || IS_MULTI || S->busy) return;
    S->busy = 1;
    unsigned mask = S->mask, retired = S->retired & ~mask;
    unsigned live = S->live;
    for (unsigned i = 0; i < 16; i++) {
        if (retired & BIT(i)) {
            emit(i, 0xb1, MANUAL, us);
            emit(i, 0xbc, 0xff, us);
        } else if (mask & BIT(i)) {
            if (live & BIT(i)) continue;
            /* No unmetered compensation values go on the wire. */
            emit(i, 0xb1, MANUAL, us);
            emit(i, 0xbc, S->mode[i] == MANUAL ? S->power[i] : 0xff, us);
        }
    }
    S->busy = 0;
}
void gr_zoom(unsigned slot, unsigned key, unsigned val) {
    sync_others(200);
    send(slot, key, val);
}
void gr_test(void) {
    CALL(0x0801bdc8, void, void)();
    sync_others(500);
}
/* Never touch the radio from an LVGL callback. This epilogue runs after
   the firmware's existing TX busy checks and native three-slot update. */
__attribute__((used, noinline)) void gr_deferred(void) {
    if (S->pending && !S->busy && TX && !IS_MULTI && !(B(0x20000079) & 0x80)) {
        S->pending = 0;
        sync_others(500);
    }
}
__attribute__((naked)) void gr_tx_tail(void) {
    __asm__ volatile("bl gr_deferred\n pop.w {r4-r10,pc}");
}

/* LVGL calls: addresses in Sony V1.07, tested with r3's actual heap. */
static int valid(Obj o) {
    return o && CALL(0x0803f244, int, Obj)(o);
}
static void style(Obj o, unsigned a, unsigned v) {
    CALL(a, void, Obj, unsigned, unsigned)(o, v, 0);
}
static void text(Obj o, const char *s) {
    CALL(0x0803b978, void, Obj, const char *)(o, s);
}
static void show(Obj o, int visible) {
    CALL(visible ? 0x0803ce8a : 0x0803c562, void, Obj, unsigned)(o, 1);
}
static void clear(Obj o, unsigned f) {
    CALL(0x0803ce8a, void, Obj, unsigned)(o, f);
}
static void add(Obj o, unsigned f) {
    CALL(0x0803c562, void, Obj, unsigned)(o, f);
}
static void align(Obj o, int a, int x, int y) {
    CALL(0x0803c69a, void, Obj, int, int, int)(o, a, x, y);
}
static void colors(Obj o, unsigned bg, unsigned fg) {
    style(o, 0x08040b54, CALL(0x080338e4, u16, unsigned)(bg));
    style(o, 0x08040c78, CALL(0x080338e4, u16, unsigned)(fg));
}
static Obj child(unsigned i) {
    return CALL(0x0803d98c, Obj, Obj, int)(S->panel, i);
}

static Obj label(Obj parent) {
    return CALL(0x0803ac04, Obj, Obj)(parent);
}
static void listen(Obj o, void (*fn)(void *), unsigned code, unsigned id) {
    CALL(0x0803c4c4, void, Obj, void (*)(void *), unsigned, unsigned)(o, fn, code, id);
}
static void size(Obj o, int w, int h) {
    CALL(0x0804086c, void, Obj, int, int)(o, w, h);
}
static void tint(Obj o, u16 c) {
    style(o, 0x08040b54, c);
}
static unsigned hue(unsigned i) {
    return H(0x200007b8u + 2 * ((i + 10) & 15));
}
static void mark(Obj o, int x, int y, int w, int h, u16 c) {
    Obj a = CALL(0x08047228, Obj, Obj, int, int, int, int, int)(o, 1, x, y, w, h);
    if (!a) return;
    clear(a, 2 | 0x10 | 0x4000 | 0x8000);
    style(a, 0x08040b98, 0);
    style(a, 0x08040c64, 1);
    style(a, 0x08040b6c, 255);
    tint(a, c);
}
static void scroll_to(int y) {
    CALL(0x080405d0, void, Obj, int, int)(UI(0), y, 0);
}
static int scroll_y(void) {
    return CALL(0x0803df28, int, Obj)(UI(0));
}
static void focus(Obj o) {
    CALL(0x0803924c, void, Obj)(o);
}
static unsigned window(int y, unsigned n) {
    if (n <= 3 || y < 2 * PITCH) return 0;
    unsigned first = (unsigned)y / PITCH - 1;
    return first > n - 3 ? n - 3 : first;
}
static void project(void) {
    unsigned n = count(S->mask);
    for (unsigned j = 1; j <= 3; j++) {
        unsigned i = visible(j);
        Obj row = ROW(j), l = UI(0x34 + 4 * j), pill = UI(0x14 + 4 * j);
        show(row, i != EMPTY);
        if (i == EMPTY) continue;
        align(row, 1, 0, (j + S->first) * PITCH);
        style(l, 0x08040c90, 0x0805d5a4);
        text(l, names[i]);
        CALL(0x0803c6b6, void, Obj, Obj, int, int, int)(l, pill, 9, 0, -3);
        tint(UI(0x44 + 4 * j), hue(i));
    }
    align(S->footer, 1, 0, (n + 1) * PITCH);
}
static void repaint(void) {
    project();
    if (S->ready)
        CALL(0x0801a408, void, void)();
    else
        CALL(0x0801a050, void, void)();
}
static void scroll_event(void *e) {
    if (S->guard || S->open || !S->init || !S->ready || S->owner != SCREEN || ((Obj *)e)[1] != UI(0) ||
        !TX || IS_MULTI)
        return;
    unsigned pos = window(scroll_y(), count(S->mask));
    if (pos == S->first) return;
    S->guard = 1;
    if (EDIT == 0x11) CALL(0x0801f838, void, void)();
    commit_view();
    S->first = pos;
    bind_view();
    for (unsigned j = 1; j <= 3; j++) B(0x2000085cu + j) = 0;
    repaint();
    S->guard = 0;
}
static void paint(void) {
    unsigned mask = S->draft;
    for (unsigned i = 0; i < 16; i++) {
        Obj b = child(i);
        if (mask & BIT(i))
            colors(b, 0x135747, 0xf5fffc);
        else
            colors(b, 0x222529, 0x9b9fa5);
    }
    unsigned n = count(mask);
    char s[6];
    int p = 0;
    if (n > 9) s[p++] = '1';
    s[p++] = '0' + (n % 10);
    s[p++] = '/';
    s[p++] = '1';
    s[p++] = '6';
    s[p] = 0;
    text(child(17), s);
}
static void attach_footer(void) {
    if (GROUP && CALL(0x0803db54, Obj, Obj)(ROW(0)) == GROUP &&
        CALL(0x0803db54, Obj, Obj)(S->footer) != GROUP)
        CALL(0x08039158, void, Obj, Obj)(GROUP, S->footer);
}
static void close_picker(int commit) {
    S->guard = 1;
    Obj panel = S->panel;
    S->panel = 0;
    S->open = 0;
    if (valid(panel)) CALL(0x0803cfc4, void, Obj)(panel);
    EDIT = 0;
    int y = scroll_y();
    if (commit && S->draft != S->mask) {
        unsigned added = S->draft & ~S->mask;
        apply_mask(S->draft);
        int n = count(S->mask);
        if (added) {
            for (int k = 15; k >= 0; k--)
                if (added & BIT(k)) {
                    int rank = count(S->mask & (BIT(k) - 1));
                    y = rank * PITCH;
                    break;
                }
        } else
            y = n ? (n - 1) * PITCH : 0;
    }
    if (y < 0) y = 0;
    if (y > (int)count(S->mask) * PITCH) y = (int)count(S->mask) * PITCH;
    S->first = window(y, count(S->mask));
    bind_view();
    B(0x200007e4) = 0;
    B(0x20000572) = 0;
    H(0x20000802) = y;
    H(0x20000804) = y;
    CALL(0x0802f320, void, void)();
    attach_footer();
    repaint();
    unsigned r = (unsigned)y / PITCH;
    Obj target = r == count(S->mask) ? S->footer : ROW(r - S->first + 1);
    focus(target);
    scroll_to(y);
    S->guard = 0;
}
static void cursor(unsigned k) {
    Obj ring = child(19);
    if (!ring) return;
    if (k > 18 || k == 17) {
        show(ring, 0);
        return;
    }
    if (k < 16) {
        size(ring, 56, 40);
        align(ring, 1, 3 + 59 * (k % 4), 2 + 42 * (k / 4));
    } else {
        size(ring, 76, 53);
        align(ring, 1, 241, 2 + 56 * (k - 16));
    }
    show(ring, 1);
}
static void picker_event(void *e) {
    if (!S->open || S->owner != SCREEN || !valid(S->panel) || !TX || IS_MULTI) return;
    unsigned k = ((u32 *)e)[3];
    if (k > 18 || ((Obj *)e)[1] != child(k)) return;
    unsigned code = ((u8 *)e)[8] & 0x7f;
    if (code == 14 || code == 1) {
        cursor(CALL(0x0803a2d0, Obj, void)() == PTR(0x20000a58) ? 19 : k);
        return;
    }
    if (code != 7) return;
    if (k == 16 || k == 18) {
        close_picker(k == 18);
        return;
    }
    if (k < 16) {
        S->draft ^= BIT(k);
        paint();
    }
}
static void button(Obj b, int x, int y, int w, int h, const char *s, unsigned id) {
    clear(b, 0x10 | 0x4000 | 0x8000);
    add(b, 2);
    style(b, 0x08040c90, 0x0805d5a4);
    style(b, 0x08040c6e, 2);
    style(b, 0x08040b6c, 255);
    style(b, 0x08040c64, 6);
    style(b, 0x08040c5a, (h - 24) / 2 - (id < 16 ? 2 : 0));
    text(b, s);
    size(b, w, h);
    align(b, 1, x, y);
    listen(b, picker_event, 0, id);
}
static void open_picker(int by_dial) {
    if (S->open || !valid(S->owner) || IS_MULTI || !TX) return;
    commit_view();
    Obj o = CALL(0x08047228, Obj, Obj, int, int, int, int, int)(S->owner, 1, 0, 0, 320, 172);
    if (!o) return;
    clear(o, 0x10 | 0x4000 | 0x8000);
    add(o, 2);
    style(o, 0x08040b6c, 255);
    tint(o, 0x0841);
    S->panel = o;
    S->draft = S->mask;
    for (unsigned i = 0; i < 19; i++) {
        Obj b = label(o);
        if (!b) {
            S->panel = 0;
            CALL(0x0803cfc4, void, Obj)(o);
            return;
        }
        if (i < 16) {
            button(b, 3 + 59 * (i % 4), 2 + 42 * (i / 4), 56, 40, names[i], i);
            mark(b, 17, 25, 22, 4, hue(i));
        } else {
            button(b, 241, 2 + 56 * (i - 16), 76, 53, i == 16 ? "X" : i == 17 ? "" : "OK", i);
            if (i == 18)
                colors(b, 0x45efb0, 0x09281e);
            else if (i == 17) {
                colors(b, 0x101014, 0xcbd5d4);
                clear(b, 2);
            } else
                colors(b, 0x343940, 0xffffff);
        }
    }
    Obj ring = CALL(0x08047228, Obj, Obj, int, int, int, int, int)(o, 1, 3, 2, 56, 40);
    if (!ring) {
        S->panel = 0;
        CALL(0x0803cfc4, void, Obj)(o);
        return;
    }
    clear(ring, 2 | 0x10 | 0x4000 | 0x8000);
    style(ring, 0x08040b6c, 0);
    style(ring, 0x08040b76, 0xffff);
    style(ring, 0x08040b98, 2);
    style(ring, 0x08040c64, 6);
    show(ring, by_dial);
    paint();
    if (EDIT) CALL(0x0801f838, void, void)();
    EDIT = 0xff;
    if (GROUP) {
        CALL(0x0803920c, void, Obj, int)(GROUP, 0);
        CALL(0x08039514, void, Obj, int)(GROUP, 0);
        CALL(0x080393dc, void, Obj)(GROUP);
        for (unsigned i = 0; i <= 18; i++)
            if (i != 17) CALL(0x08039158, void, Obj, Obj)(GROUP, child(i));
    }
    S->open = 1;
}
static void footer_event(void *e) {
    if (S->open || ((Obj *)e)[1] != S->footer || !S->footer || S->owner != SCREEN || !TX || IS_MULTI)
        return;
    unsigned code = ((u8 *)e)[8] & 0x7f;
    if (code == 7)
        open_picker(CALL(0x080386c4, Obj, Obj)(e) == PTR(0x20000a5c));
    else if (code == 14 || code == 15) {
        colors(S->footer, code == 14 ? 0x26423b : 0x202020, 0xffffff);
    }
}
void gr_mount(Obj screen) {
    CALL(GR_SBAR, void, Obj)(screen);
    if (!S->init) seed(ABC);
    if (!S->loaded && TX && !IS_MULTI) load_slots();
    S->was_multi = IS_MULTI;
    S->open = 0;
    S->panel = 0;
    S->guard = 0;
    S->ready = 0;
    S->owner = screen;
    S->first = 0;
    S->footer = 0;
    bind_view();
    Obj h = label(UI(0));
    if (!h) return;
    S->footer = h;
    clear(h, 0x10 | 0x4000 | 0x8000);
    add(h, 2 | 0x400);
    style(h, 0x08040c5a, 0);
    style(h, 0x08040b6c, 255);
    style(h, 0x08040c64, 6);
    colors(h, 0x202020, 0xffffff);
    text(h, "");
    size(h, 320, PITCH);
    listen(h, footer_event, 0, 0);
    for (int i = 0; i < 3; i++) mark(h, 132, 21 + 12 * i, 27, 4, 0xffff);
    mark(h, 167, 29, 21, 4, 0xffff);
    mark(h, 176, 21, 4, 20, 0xffff);
    mark(h, 167, 45, 21, 4, 0xffff);
    listen(UI(0), scroll_event, 11, 0);
    if (IS_MULTI)
        show(h, 0);
    else {
        project();
        attach_footer();
    }
}
/* The native refresh skips full redraws while only a power value changes.
 * Commit before the incremental comparison too, even if the mode is stable. */
void gr_tick(void) {
    if (TX && !IS_MULTI && S->init && S->ready && !S->was_multi && S->owner == SCREEN && !S->guard &&
        !S->open && B(0x2000065f) == 1)
        commit_view();
    CALL(0x08016a2c, void, void)();
}
void gr_refresh(void) {
    if (!S->init || !S->footer || S->owner != SCREEN || !TX) {
        CALL(0x0801a408, void, void)();
        return;
    }
    int change = S->was_multi != IS_MULTI || !S->loaded || !S->ready;
    if (!S->loaded && !IS_MULTI) load_slots();
    S->ready = 1;
    if (!IS_MULTI) {
        if (!change)
            commit_view();
        else {
            save_slots();
            bind_view();
        }
    }
    S->was_multi = IS_MULTI;
    if (change) {
        show(S->footer, !IS_MULTI);
        if (!IS_MULTI) project();
    }
    CALL(0x0801a408, void, void)();
    if (!IS_MULTI && !S->open) attach_footer();
}

/* Encoder traversal is linear even at the ends of a recycled row window.
 * Always fall through to unmodified LVGL navigation on other screens. */
static int move(Obj group, int dir) {
    if (!TX || IS_MULTI || S->guard || !S->ready || !S->footer || !S->owner || S->owner != SCREEN ||
        group != GROUP || CALL(0x08033e40, Obj, Obj)(0) != SCREEN)
        return 0;
    Obj cur = CALL(0x0803936c, Obj, Obj)(group);
    if (!cur) return 0;
    if (S->open) {
        if (S->panel && CALL(0x0803dc10, Obj, Obj)(cur) == S->panel) {
            if (dir < 0 && cur == child(0)) {
                focus(child(18));
                return 1;
            }
            if (dir > 0 && cur == child(18)) {
                focus(child(0));
                return 1;
            }
        }
        return 0;
    }
    if (EDIT) return 0;
    int n = count(S->mask), r = -1;
    if (cur == S->footer)
        r = n + 1;
    else if (cur == ROW(0))
        r = 0;
    else
        for (int j = 1; j <= 3; j++)
            if (cur == ROW(j)) r = S->first + j;
    if (r < 0) return 0;
    int y = scroll_y();
    if (r * PITCH + PITCH <= y || r * PITCH >= y + 2 * PITCH)
        r = (y + PITCH / 2) / PITCH + (dir > 0 ? 0 : 1);
    r += dir;
    if (r < 0) r = 0;
    if (r > n + 1) r = n + 1;
    if (y > r * PITCH) y = r * PITCH;
    if (y < (r - 1) * PITCH) y = (r - 1) * PITCH;
    if (y < 0) y = 0;
    if (y > n * PITCH) y = n * PITCH;
    scroll_to(y);
    Obj next = r == n + 1 ? S->footer : r ? ROW(r - S->first) : ROW(0);
    focus(next);
    return 1;
}
__attribute__((naked)) static void native_next(Obj g __attribute__((unused))) {
    __asm__ volatile("push {r4,lr}\n mov r4,r0\n ldr r3,=0x08039225\n bx r3\n .ltorg");
}
__attribute__((naked)) static void native_prev(Obj g __attribute__((unused))) {
    __asm__ volatile("push {r4,lr}\n mov r4,r0\n ldr r3,=0x0803932d\n bx r3\n .ltorg");
}
void gr_next(Obj g) {
    if (!move(g, 1)) native_next(g);
}
void gr_prev(Obj g) {
    if (!move(g, -1)) native_prev(g);
}

/* The original pull-down owns all top-edge presses. Only while the
 * full-screen picker is open can its first row take those touches. */
Obj gr_hit(Obj top, const int16_t *pt) {
    Obj (*find)(Obj, const int16_t *) = CALL(0x0803aa5c, Obj, Obj, const int16_t *);
    Obj normal = find(top, pt);
    if (!normal || !S->open || !TX || IS_MULTI || !S->owner || SCREEN != S->owner) return normal;
    const int16_t *xy = (const int16_t *)((u8 *)normal + 0x14);
    if (xy[0] != 0 || xy[1] != -196 || xy[2] != 319 || xy[3] != 23) return normal;
    if (CALL(0x08033e40, Obj, Obj)(0) != SCREEN || !valid(S->panel) ||
        CALL(0x0803dc10, Obj, Obj)(S->panel) != SCREEN)
        return normal;
    return find(SCREEN, pt);
}
