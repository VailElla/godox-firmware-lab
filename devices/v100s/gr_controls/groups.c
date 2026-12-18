/* V100S V1.06 + RC9. Dedicated TX Gr controls. No changes to discharge
 * timing, the hot shoe, on-camera output, RX, or the factory Multi page. */
#include <stdint.h>
#include <stddef.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int16_t i16;
typedef void *Obj;
void *memset(void *dst, int value, size_t n) {
    volatile u8 *p = dst;
    for (size_t i = 0; i < n; i++)
        p[i] = value;
    return dst;
}
#define FN(a, ret, ...) ((ret (*)(__VA_ARGS__))((a) | 1u))
#define B(a) (*(volatile u8 *)(a))
#define H(a) (*(volatile u16 *)(a))
#define W(a) (*(volatile u32 *)(a))
#define PTR(a) (*(Obj volatile *)(a))
#define BIT(i) (1u << (i))
#define SCREEN PTR(0x20000650)
#define LIST PTR(0x20001604)
#define GROUP PTR(0x20000a38)
#define TOUCH PTR(0x20000a2c)
#define SCENE B(0x200005ef)
#define TX (B(0x2000038c) == 3)
#define MULTI ((B(0x20000513) & 3) == 2)
#define FLAGS B(0x20000035)
#define SAVE B(0x20000383)
#define COLOR(r, g, b) ((((r) & 248u) << 8) | (((g) & 252u) << 3) | ((b) >> 3))
#define RGB(x) COLOR((x) >> 16, (x) >> 8, (x) & 255)
enum { TTL, MANUAL, OFF };
enum { LIST_VIEW, PICK, DETAIL };
enum { UNKNOWN, DARK, FREE, PROP };
enum { LAMP = 1, TEMP = 2, ZOOM = 4, FLASH = 8, RETIRE = 16 };
enum {
    WHITE = 0xffff,
    GRAY = RGB(0x505050),
    BLACK = 0,
    ACCENT = RGB(0x69db37),
    CARD = RGB(0x222223),
    DIM = RGB(0xb3b3b3),
    TRACK = RGB(0x404041)
};
enum { ALPHABET = 0x3f, SUPPORTED = 0x3bf, PITCH = 86, NONE = 255 };
static const u8 tile_index[9] = {0, 1, 2, 3, 4, 5, 7, 8, 9};
static const char names[] = "ABCDEF0123456789";
static const u8 stops[] = {0, 24, 28, 35, 50, 70, 80, 105, 135, 200};
static const u16 colors[] = {0xf800,        0x07e0,        0x001f,        0x07ff,
                             0xf81f,        0xffe0,        RGB(0xff6600), RGB(0x00c177),
                             RGB(0x8000ff), RGB(0xff0074), RGB(0xcfacff), RGB(0xffdc90),
                             RGB(0xffbebc), RGB(0xc9f8ab), RGB(0xff9f9f), RGB(0xfdbb85)};
typedef struct {
    Obj target, current;
    u8 code, pad[3];
    u32 id;
    void *param;
} Event;
typedef struct {
    u32 driver;
    u8 state, flags;
    u16 pad;
    i16 x, y;
} Pointer;
struct Remote {
    u8 lamp, level, kelvin, power, jobs, anchor;
};
struct State {
    u16 mask, draft;
    u8 ready, mono, preview, view;
    Obj list, footer, panel, owner;
    u8 index, pressed, drag, cursor, editing, held, opening, selected;
    i16 x, y;
    u16 pending;
    u8 next, busy;
    u32 identity;
    struct Remote group[16];
    Obj slider;
    u8 start, step;
};
#define S ((volatile struct State *)0x1000fd18u)
_Static_assert(sizeof(*S) <= 256, "State overlaps RC9 CCM data");
_Static_assert(offsetof(struct State, group) == 44, "Status offset");
/* The image scatter loader zeroes CCM. Shorten TLSF by exactly 256 bytes,
 * preserving the RC9 arena starting at 0x1000fe18, including every preset. */
static unsigned lock(void) {
    unsigned p;
    __asm__ volatile("mrs %0,primask\n cpsid i" : "=r"(p)::"memory");
    return p;
}
static void unlock(unsigned p) {
    __asm__ volatile("msr primask,%0" ::"r"(p) : "memory");
}
static int limit(int n, int lo, int hi) {
    return n < lo ? lo : n > hi ? hi : n;
}
static unsigned count(unsigned m) {
    unsigned n = 0;
    for (; m; m &= m - 1)
        n++;
    return n;
}
static unsigned identity(void) {
    return W(0x2000038c) & 0xff00ffffu;
}
static int zooming(void) {
    return SCREEN && (W((u32)SCREEN + 16) & 0xfe000000u) == 0x5a000000u;
}
static int live(void) {
    return TX && !MULTI && SCENE == 1 && S->owner && SCREEN == S->owner && S->list == LIST && S->footer;
}
static volatile u8 *mode(unsigned i) {
    return i < 5 ? (volatile u8 *)(0x20000515u + i) : (volatile u8 *)(0x1000ff88u + i - 5);
}
static volatile u8 *power(unsigned i) {
    return mode(i) + (i < 5 ? 12 : 16);
}
static u16 hue(unsigned i, int mono) {
    return mono ? WHITE : colors[i & 15];
}
static Obj child(Obj o, int i) {
    return FN(0x0803b574, Obj, Obj, int)(o, i);
}
static void show(Obj o, int visible) {
    FN(visible ? 0x0803aa72u : 0x0803a14au, void, Obj, unsigned)(o, 1);
}
static void invalidate(Obj o) {
    FN(0x0803cd10, void, Obj)(o);
}
static void focus(Obj o) {
    FN(0x08036b60, void, Obj)(o);
}
static void edit(int on) {
    FN(0x08036e28, void, Obj, int)(GROUP, on);
}
static void position(Obj o, int x, int y) {
    FN(0x0803e3b4, void, Obj, int, int)(o, x, y);
}
static void scroll(int y) {
    FN(0x0803e1b8, void, Obj, int, int)(LIST, y, 0);
}
static void destroy(Obj o) {
    FN(0x0803abac, void, Obj)(o);
}
static void *listen(Obj o, void (*cb)(Event *), unsigned code, unsigned id) {
    return FN(0x0803a0ac, void *, Obj, void (*)(Event *), unsigned, unsigned)(o, cb, code, id);
}
static void changed(unsigned i, unsigned jobs) {
    S->group[i].jobs |= jobs;
    S->pending |= BIT(i);
}
static void clear_remote(unsigned i) {
    volatile struct Remote *d = &S->group[i];
    d->lamp = d->level = d->kelvin = d->power = d->jobs = d->anchor = 0;
    S->pending &= ~BIT(i);
}
static void init(void) {
    if (!S->ready) {
        S->mask = ALPHABET;
        S->ready = 1;
    }
    if (S->identity != identity()) {
        for (unsigned i = 0; i < 16; i++)
            clear_remote(i);
        S->identity = identity();
    }
}
/* Original settings bytes 0x29..0x2d carry one enable bit apiece. Both
 * V1.06 and RC9 mask them to bit 0 on boot (0x0801542a). Leave KEY,
 * anti-replay, the step and preset records alone. */
static unsigned checksum(u16 val) {
    u8 c = 0x71;
    for (unsigned i = 0; i < 16; i++) {
        unsigned b = (c ^ (val >> i)) & 1;
        c = (c >> 1) ^ (b ? 0x8c : 0);
    }
    return c;
}
__attribute__((used, noinline)) static void store_selection(u8 *p) {
    if ((u32)p != 0x20001014 || !S->ready)
        return;
    unsigned v = (S->mask & SUPPORTED) | (S->mono << 10);
    unsigned bits = v | (checksum(v) << 16);
    for (unsigned i = 0; i < 4; i++) {
        p[0x29 + i] = (p[0x29 + i] & 1) | (((bits >> (6 * i)) & 63) << 1);
        if (S->group[i].power && p[0x20 + i] == MANUAL) {
            p[0x20 + i] = OFF;
            p[0x2a + i] &= ~1;
        }
    }
    p[0x2d] = (p[0x2d] & 1) | 0xd4;
}
__attribute__((naked)) void gr_pack(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl store_selection\n pop {r0-r3,r12,lr}\n"
                     "ldr r12,=0x0807f691\n bx r12\n .ltorg");
}
void gr_load(void) {
    FN(0x0802f038, void, void)();
    unsigned bits = 0;
    const u8 *rec = (const u8 *)0x20000fc4;
    for (unsigned i = 0; i < 4; i++)
        bits |= ((rec[0x29 + i] >> 1) & 63) << (6 * i);
    u16 v = bits;
    int ok = (rec[0x2d] & 254) == 0xd4 && !(v & ~(SUPPORTED | 0x400)) && checksum(v) == (bits >> 16);
    S->mask = ok ? v & SUPPORTED : ALPHABET;
    S->mono = ok ? (v >> 10) & 1 : 0;
    S->ready = 1;
}
__attribute__((naked)) void gr_reset(void) {
    __asm__ volatile("ldr r0,=0x1000fd18\n movs r1,#0\n movs r2,#64\n"
                     "1: str r1,[r0],#4\n subs r2,#1\n bne 1b\n"
                     "ldr r0,=0x20000056\n strb r5,[r0]\n ldr r12,=0x0800c6f5\n bx r12\n .ltorg");
}

/* The native Gr page already allocates 17 rows. Use the same LVGL
 * primitives as its compact rows so the picker and detail page need one
 * object each, without allocating a label and style for every glyph. */
typedef struct {
    i16 x1, y1, x2, y2;
} Box;
typedef struct {
    int x, y, w, h;
} Cell;
typedef struct {
    u32 font, sel1, sel2;
    u16 color;
    u8 unused[12], opa, unused2, align, flags, extra[2];
} Ink;
_Static_assert(offsetof(Ink, opa) == 26 && sizeof(Ink) == 32, "LVGL font ABI");
static void box(void *ctx, int x, int y, int w, int h, u16 color, int radius) {
    if (w <= 0 || h <= 0)
        return;
    u32 desc[14] = {0};
    desc[0] = (u16)radius | 0xff000000u;
    desc[1] = color;
    Box rect = {x, y, x + w - 1, y + h - 1};
    void (*put)(void *, void *, Box *) = *(void (**)(void *, void *, Box *))((u8 *)ctx + 16);
    put(ctx, desc, &rect);
}
static int width(unsigned font, unsigned c) {
    u32 m[5] = {0};
    return FN(0x080361dc, int, u32, void *, unsigned, unsigned)(font, m, c, 0) ? m[1] & 65535 : 0;
}
static int measure(unsigned font, const char *s) {
    int n = 0;
    for (; *s; s++)
        n += width(font, *s);
    return n;
}
static void write_at(void *ctx, int x, int y, unsigned font, u16 color, const char *s) {
    Ink ink = {font, ~0u, ~0u, color, {0}, 255, 0, 2, 4, {0}};
    void (*letter)(void *, Ink *, i16 *, unsigned) =
        *(void (**)(void *, Ink *, i16 *, unsigned))((u8 *)ctx + 32);
    for (; *s; s++) {
        i16 p[2] = {x, y};
        letter(ctx, &ink, p, *s);
        x += width(font, *s);
    }
}
static void label(void *ctx, int cx, int cy, unsigned font, u16 color, const char *s) {
    write_at(ctx, cx - measure(font, s) / 2, cy - H(font + 8) / 2, font, color, s);
}
enum {
    SMALL = 0x0805ad10,
    NORMAL = 0x0805fcac,
    LARGE = 0x080b9964,
    NUM = 0x08064a64,
    BIG = 0x0806a448,
    GROUP_A = 0x080bf3c8,
    GROUP_F = 0x080bf3ac
};
static char *decimal(char *s, unsigned n) {
    if (n > 9)
        s = decimal(s, n / 10);
    *s++ = '0' + n % 10;
    *s = 0;
    return s;
}
static void identifier(void *ctx, int x, int y, unsigned i, int active, int mono, int large) {
    char str[2] = {names[i], 0};
    if (large && i == 5) {
        /* The fallback F glyph is six pixels shorter than A..E. Match
         * the stem, cap height and crossbar of the adjacent native E. */
        u16 c = active ? WHITE : GRAY;
        box(ctx, x - 13, y - 27, 9, 46, c, 0);
        box(ctx, x - 5, y - 27, 20, 7, c, 0);
        box(ctx, x - 5, y - 9, 18, 7, c, 0);
    } else
        label(ctx, x, y - 5, large ? (i < 5 ? GROUP_A : GROUP_F) : LARGE, active ? WHITE : GRAY, str);
    box(ctx, x - 19, y + (large ? 28 : 19), 38, 6, active ? hue(i, mono) : BLACK, 2);
}
static void sign(void *ctx, int x, int y, int plus, u16 c) {
    box(ctx, x - 13, y - 2, 27, 5, c, 1);
    if (plus)
        box(ctx, x - 2, y - 13, 5, 27, c, 1);
}
static void back(void *ctx, int x, int y) {
    for (int j = -11; j <= 11; j++)
        box(ctx, x + (j < 0 ? -j : j), y + j - 2, 6, 5, WHITE, 2);
}
static void line(void *ctx, int x, int y, int w, int val, int max, u16 c, int dot) {
    box(ctx, x, y, w, 5, TRACK, 2);
    if (val < 0)
        return;
    int amount = (w - 6) * limit(val, 0, max) / max;
    box(ctx, x, y, amount + 6, 5, c, 2);
    if (dot)
        box(ctx, x + amount - 4, y - 5, 15, 15, c, 8);
}
static Cell cell(unsigned view, unsigned id) {
    if (view == PICK) {
        int col = id < 9 ? id % 3 : 3;
        int row = id < 9 ? id / 3 : id - 9;
        return (Cell){120 * col + 3, 120 * row + 3, 114, 114};
    }
    if (id == 0)
        return (Cell){3, 3, 88, 99};
    if (id == 1)
        return (Cell){94, 3, 58, 99};
    if (id == 2)
        return (Cell){155, 3, 245, 99};
    if (id == 3)
        return (Cell){403, 3, 74, 99};
    unsigned k = id & 3;
    static const u16 x[] = {3, 148, 216, 413};
    static const u8 w[] = {139, 62, 191, 64};
    return (Cell){x[k], 106 + 84 * ((int)(id >> 2) - 1), w[k], 78};
}
static void panel_key(void *ctx, Cell r, unsigned id, u16 bg) {
    if (S->cursor == id || (S->pressed == id && !S->drag)) {
        box(ctx, r.x, r.y, r.w, r.h, S->editing ? ACCENT : WHITE, 10);
        r.x += 3;
        r.y += 3;
        r.w -= 6;
        r.h -= 6;
    }
    box(ctx, r.x, r.y, r.w, r.h, bg, 8);
}
static void paint_picker(void *ctx) {
    unsigned m = S->draft;
    box(ctx, 0, 0, 480, 360, BLACK, 0);
    for (unsigned k = 0; k < 12; k++) {
        Cell r = cell(PICK, k);
        int x = r.x + r.w / 2, y = r.y + r.h / 2;
        panel_key(ctx, r, k, (k == 9 || k == 11) ? RGB(0x323233) : RGB(0x191d1b));
        if (k < 9) {
            unsigned i = tile_index[k];
            identifier(ctx, x, y, i, m & BIT(i), S->preview, 1);
        } else if (k == 10) {
            char a[8];
            char *p = decimal(a, count(m & SUPPORTED));
            *p++ = '/';
            *p++ = '9';
            *p = 0;
            label(ctx, x, y - 5, LARGE, WHITE, a);
            for (int j = 0; j < 6; j++)
                box(ctx, x - 42 + j * 14, y + 19, 14, 5, hue(j, S->preview), 0);
        } else if (k == 9) {
            for (int j = -12; j <= 12; j++) {
                box(ctx, x + j - 2, y + j - 2, 5, 5, WHITE, 2);
                box(ctx, x - j - 2, y + j - 2, 5, 5, WHITE, 2);
            }
        } else
            label(ctx, x, y, LARGE, WHITE, "OK");
    }
}
static unsigned output(unsigned i) {
    const volatile struct Remote *l = &S->group[i];
    unsigned p = *power(i);
    return l->power && p == l->anchor && *mode(i) == MANUAL ? l->power : p;
}
static int remote_max(void);
static void paint_power(void *ctx, int x, int y, unsigned i, int large) {
    unsigned m = *mode(i), v = output(i);
    char a[12], b[10];
    if (m == OFF) {
        label(ctx, x, y, large ? BIG : NUM, WHITE, "OFF");
        return;
    }
    if (m == TTL) {
        int t = (int8_t)B(0x20000541u + i);
        unsigned mag = ((t < 0 ? -t : t) * 10 + 3) / 6;
        char *s = a;
        s = decimal(s, mag / 10);
        *s++ = '.';
        decimal(s, mag % 10);
        unsigned f = large ? BIG : NUM;
        if (t) {
            int left = x - measure(f, a) / 2;
            sign(ctx, left, y, t < 0, ACCENT);
            x += 21;
        }
        label(ctx, x, y, f, ACCENT, a);
        return;
    }
    v = limit(v, 0, 130);
    decimal(a, 1u << ((v + 9) / 10));
    b[0] = 0;
    if (v % 10) {
        b[0] = '+';
        b[1] = '0';
        b[2] = '.';
        b[3] = '0' + 10 - v % 10;
        b[4] = 0;
    }
    unsigned f = large && !(v >= 100 && v % 10) ? BIG : NUM;
    int w = measure(f, a), w1 = measure(SMALL, "1/"), w2 = measure(SMALL, b);
    int start = x - (w + w1 + w2 + 6) / 2;
    write_at(ctx, start, y + (f == BIG ? 1 : -5), SMALL, WHITE, "1/");
    write_at(ctx, start + w1 + 3, y - H(f + 8) / 2, f, WHITE, a);
    write_at(ctx, start + w1 + 6 + w, y + (f == BIG ? 1 : -5), SMALL, WHITE, b);
}
static unsigned zoom_index(unsigned i) {
    unsigned v = FN(0x080bcda4, unsigned, unsigned)(i);
    return v <= 9 ? v : 0;
}
static void paint_detail(void *ctx) {
    unsigned i = S->index;
    if (i >= 16)
        return;
    const volatile struct Remote *r = &S->group[i];
    unsigned m = *mode(i), z = zoom_index(i), pct = r->level, k = r->kelvin;
    box(ctx, 0, 0, 480, 360, RGB(0x141414), 0);
    for (unsigned id = 0; id < 16; id++) {
        Cell c = cell(DETAIL, id);
        int x = c.x + c.w / 2, y = c.y + c.h / 2;
        u16 bg = id < 4 ? RGB(0x141414) : CARD;
        panel_key(ctx, c, id, bg);
        if (!id) {
            back(ctx, 14, y);
            identifier(ctx, 60, y, i, 1, S->mono, 0);
        } else if ((id & 3) == 1 || (id & 3) == 3) {
            sign(ctx, x, y - (id < 4 ? 6 : 0), (id & 3) == 3, id < 4 && m == OFF ? GRAY : WHITE);
        } else if (id == 2) {
            paint_power(ctx, x, y - 8, i, 1);
            int max = m == MANUAL ? remote_max() : 36;
            int value = m == OFF      ? -1
                        : m == MANUAL ? max - (int)output(i)
                                      : 18 - (int8_t)B(0x20000541u + i);
            line(ctx, c.x + 6, y + 34, c.w - 12, value, max, m == TTL ? ACCENT : WHITE, 0);
        } else if (id == 4) {
            label(ctx, x, y, LARGE, m == TTL ? ACCENT : WHITE,
                  m == TTL      ? "TTL"
                  : m == MANUAL ? "M"
                                : "OFF");
        } else if (id == 6) {
            label(ctx, x, y - 18, SMALL, DIM, "ZOOM");
            char s[10] = "AUTO";
            if (z) {
                char *p = decimal(s, stops[z]);
                *p++ = 'm';
                *p++ = 'm';
                *p = 0;
            }
            label(ctx, x, y + 11, LARGE, WHITE, s);
        } else if (id == 8) {
            label(ctx, x, y, NORMAL, r->lamp == DARK ? DIM : WHITE, "LED");
        } else if (id == 10) {
            char s[8] = "--%";
            if (r->lamp == FREE) {
                char *p = decimal(s, pct);
                *p++ = '%';
                *p = 0;
            }
            label(ctx, x, y - 6, LARGE, WHITE, r->lamp == DARK ? "OFF" : r->lamp == PROP ? "PROP" : s);
            line(ctx, c.x + 15, y + 23, c.w - 30, r->lamp == FREE ? (int)pct - 10 : -1, 90, WHITE, 1);
        } else if (id == 12) {
            label(ctx, x, y, NORMAL, WHITE, "CCT");
        } else if (id == 14) {
            char s[10] = "-- K";
            if (k) {
                char *p = decimal(s, k * 100);
                *p++ = ' ';
                *p++ = 'K';
                *p = 0;
            }
            label(ctx, x, y - 6, LARGE, WHITE, s);
            line(ctx, c.x + 15, y + 23, c.w - 30, k ? (int)k - 28 : -1, 32, WHITE, 1);
        }
    }
}
static void paint_footer(void *ctx, Obj o) {
    i16 *r = (i16 *)((u8 *)o + 20);
    int y = r[1];
    int on = (H((u32)o + 0x20) & 2) != 0;
    if (on)
        box(ctx, 0, y, 480, 82, WHITE, 10);
    box(ctx, 2, y + 2, 476, 78, CARD, 8);
    for (int j = -1; j <= 1; j++)
        box(ctx, 193, y + 38 + 14 * j, 37, 6, WHITE, 3);
    sign(ctx, 266, y + 31, 1, WHITE);
    box(ctx, 253, y + 56, 27, 5, WHITE, 2);
}

/* Gr uses signed offsets from 9. A..F occupy radio addresses 10..15
 * and the numeric labels 1/2/3 MUST keep addresses 1/2/3, even after
 * the unused 0 tile is dropped. The radio remains idle in UI callbacks. */
static void emit(unsigned i, unsigned cmd, unsigned val) {
    int address = (int)((i + 10) & 15) - 9;
    FN(0x08014c50, void, int, unsigned, unsigned)(address, cmd, val);
    FN(0x08025114, void, unsigned)(500);
}
__attribute__((used, noinline)) static void format_frame(unsigned wire, unsigned cmd, unsigned val,
                                                         volatile u8 *frame) {
    if (!S->ready || !TX || MULTI || wire >= 16 || S->identity != identity())
        return;
    unsigned i = (wire + 6) & 15;
    volatile struct Remote *l = &S->group[i];
    if (cmd == 0xbc && val != 255 && val == l->anchor && l->power && *mode(i) == MANUAL &&
        *power(i) == val && (S->mask & BIT(i)))
        frame[3] = l->power;
    if (cmd == 0xd1 && l->lamp == FREE && val == ((l->level + 5u) / 10) * 10)
        frame[3] = l->level;
}
__attribute__((naked)) void gr_wire(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl format_frame\n pop {r0-r3,r12,lr}\n"
                     "ldr r12,=0x0809dc5d\n bx r12\n .ltorg");
}
__attribute__((used, noinline)) static void flush(void) {
    if (!TX || MULTI || S->busy || !S->pending || (FLAGS & 128) || S->identity != identity())
        return;
    unsigned irq = lock();
    unsigned i = S->next, mask = S->pending;
    if (!mask) {
        unlock(irq);
        return;
    }
    while (!(mask & BIT(i)))
        i = (i + 1) & 15;
    S->next = (i + 1) & 15;
    volatile struct Remote *d = &S->group[i];
    unsigned work = d->jobs, lamp = d->lamp, pct = d->level, k = d->kelvin;
    S->busy = 1;
    S->pending &= ~BIT(i);
    d->jobs = 0;
    int enabled = !!(S->mask & BIT(i));
    unlock(irq);
    if (!enabled)
        work &= RETIRE | LAMP;
    for (int j = 0; j < 2; j++) {
        if (work & RETIRE) {
            emit(i, 0xb1, 1);
            emit(i, 0xbc, 255);
        }
        if ((work & FLASH) && *mode(i) == MANUAL)
            emit(i, 0xbc, output(i));
        if (work & ZOOM) {
            unsigned n = zoom_index(i);
            unsigned current = B(0x2000051a) & 15;
            unsigned mm = n ? stops[n] : stops[limit(current, 1, 9)];
            if (mm)
                emit(i, 0xb2, mm);
        }
        if ((work & LAMP) && lamp && (enabled || lamp == DARK)) {
            emit(i, 0xd3, lamp != DARK);
            if (lamp != DARK) {
                emit(i, 0xd6, lamp == PROP);
                if (lamp == FREE)
                    emit(i, 0xd1, pct);
            }
        }
        if ((work & TEMP) && k)
            emit(i, 0xd8, k);
    }
    S->busy = 0;
}
__attribute__((naked)) void gr_deferred(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl flush\n pop {r0-r3,r12,lr}\n"
                     "ldr r12,=0x0809dc55\n bx r12\n .ltorg");
}
static void set_mode(unsigned i, unsigned m) {
    if (i > 3 && m == TTL)
        m = MANUAL;
    *mode(i) = m;
    if (i < 4)
        B(0x20000557u + i) = m != OFF;
    if (m != MANUAL)
        S->group[i].power = 0;
    SAVE = 1;
}
static void set_power(unsigned i, int n) {
    volatile struct Remote *l = &S->group[i];
    unsigned v = limit(n, 0, 130);
    unsigned anchor = FN(0x0807f7b6, unsigned, void)();
    /* Remote output uses a separate field. Never put a code >100 in a
     * native pulse table, an OEM slider, a preset or the MI shoe path. */
    l->anchor = anchor;
    l->power = v > anchor ? v : 0;
    *power(i) = v > anchor ? anchor : v;
    changed(i, FLASH);
    SAVE = 1;
}
static int thirds(int v) {
    return 10 * (v / 3) + (v % 3 == 1 ? 3 : v % 3 == 2 ? 7 : 0);
}
static int remote_max(void) {
    int max = FN(0x0807f7b6, int, void)();
    return max == 100 ? 130 : max;
}
static void flash_step(unsigned i, int dir, int pos, int fast) {
    unsigned m = *mode(i);
    if (m == TTL && i < 4) {
        volatile u8 *fec = (volatile u8 *)(0x20000541u + i);
        *fec = pos >= 0 ? 18 - 2 * ((pos * 18 + 50) / 100)
                        : FN(0x0801d8c4, u8, int, unsigned)(dir < 0, *fec);
        SAVE = 1;
    } else if (m == MANUAL) {
        int v = output(i), max = remote_max();
        if (pos >= 0) {
            v = B(0x2000005a) ? thirds(((100 - pos) * (max * 3 / 10) + 50) / 100)
                              : ((100 - pos) * max + 50) / 100;
        } else if (fast)
            v -= dir * 10;
        else if (B(0x2000005a)) {
            int m = v % 10;
            if (dir < 0)
                v += m < 3 ? 3 - m : m < 7 ? 7 - m : 10 - m;
            else
                v -= m > 7 ? m - 7 : m > 3 ? m - 3 : m ? m : 3;
        } else
            v -= dir;
        set_power(i, limit(v, 0, max));
    }
}
static void change(unsigned id, int dir, int pos, int fast) {
    unsigned i = S->index;
    if (i >= 16 || !(S->mask & BIT(i)) || !live())
        return;
    volatile struct Remote *l = &S->group[i];
    unsigned irq = lock();
    if (id < 4) {
        if (dir || pos >= 0)
            flash_step(i, dir, pos, fast);
    } else if (id == 4) {
        unsigned m = *mode(i);
        set_mode(i, m == OFF ? TTL : m == TTL ? MANUAL : OFF);
    } else if (id < 8) {
        int n = zoom_index(i);
        n = pos >= 0 ? (pos * 9 + 50) / 100 : dir ? limit(n + dir, 0, 9) : n ? 0 : 1;
        FN(0x080bcda0, int, unsigned, unsigned)(i, n);
        changed(i, ZOOM);
    } else if (id < 12) {
        unsigned m = l->lamp;
        int v = l->level ? l->level : 10;
        if (id == 8)
            l->lamp = m >= FREE ? DARK : FREE;
        else if (pos >= 0 || dir) {
            v = pos >= 0    ? 10 + (pos * 90 + 50) / 100
                : m == FREE ? limit(v + dir * (fast ? 5 : 1), 10, 100)
                            : v;
            l->lamp = FREE;
        } else
            l->lamp = m == FREE ? PROP : FREE;
        l->level = v;
        FN(0x080819a8, int, unsigned, unsigned)(i, l->lamp == DARK ? 0 : (v + 5) / 10);
        changed(i, LAMP);
    } else {
        int k = l->kelvin;
        if (pos >= 0)
            k = 28 + (pos * 32 + 50) / 100;
        else if (dir)
            k = k ? limit(k + dir * (fast ? 5 : 1), 28, 60) : 42;
        else
            k = k < 42 ? 42 : k < 56 ? 56 : k < 60 ? 60 : 28;
        l->kelvin = k;
        changed(i, TEMP);
    }
    unlock(irq);
    invalidate(S->panel);
    invalidate(child(LIST, i + 1));
}
static void project(int reveal) {
    unsigned n = 1, mark = 0;
    for (unsigned j = 0; j < 16; j++) {
        Obj row = child(LIST, j + 1);
        if (!row)
            continue;
        int visible = (S->mask & BIT(j)) != 0;
        show(row, visible);
        /* RC9's Zoom painter iterates the same 17 objects, even if
         * hidden. Park unused rows entirely above its clip region. */
        position(row, 0, visible ? (int)n * PITCH : -2 * PITCH);
        if (visible) {
            if (reveal & BIT(j))
                mark = n;
            n++;
        }
    }
    position(S->footer, 0, n * PITCH);
    show(S->footer, !zooming());
    if (reveal >= 0) {
        int target = mark ? (int)mark - 1 : (int)n - 2;
        focus(mark ? child(LIST, S->index + 1) : S->footer);
        scroll(PITCH * limit(target, 0, n > 2 ? (int)n - 2 : 0));
    }
    invalidate(LIST);
}
static void apply_mask(void) {
    unsigned irq = lock();
    unsigned mask = S->draft & SUPPORTED, old = S->mask, added = mask & ~old;
    for (unsigned i = 0; i < 16; i++) {
        if (added & BIT(i)) {
            set_mode(i, OFF);
            clear_remote(i);
            S->index = i;
        }
        if ((old & ~mask) & BIT(i)) {
            int lit = S->group[i].lamp >= FREE || FN(0x080819ac, int, unsigned)(i) > 0;
            set_mode(i, OFF);
            clear_remote(i);
            FN(0x080bcda0, int, unsigned, unsigned)(i, 255);
            if (lit) {
                S->group[i].lamp = DARK;
                FN(0x080819a8, int, unsigned, unsigned)(i, 0);
                changed(i, LAMP);
            }
            changed(i, RETIRE);
        }
    }
    S->mask = mask;
    S->mono = S->preview;
    SAVE = 1;
    unlock(irq);
    project(added);
}

enum {
    PRESSED = 1,
    PRESSING = 2,
    LOST = 3,
    SHORT = 4,
    LONG = 5,
    REPEAT = 6,
    CLICK = 7,
    RELEASE = 8,
    FOCUS = 14,
    DEFOCUS = 15,
    POST = 25,
    VALUE = 28,
    DELETE = 33
};
static Obj surface(Obj parent, int y, int height) {
    Obj o = FN(0x08045a20, Obj, Obj, int, int, int, int, int)(parent, 0, 0, y, 480, height);
    if (o) {
        FN(0x0803aa72, void, Obj, unsigned)(o, 0x10 | 0x4000 | 0x8000);
        FN(0x0803a14a, void, Obj, unsigned)(o, 0x2002);
    }
    return o;
}
static void close_panel(void) {
    Obj o = S->panel;
    S->view = LIST_VIEW;
    S->panel = 0;
    S->pressed = S->cursor = NONE;
    S->drag = S->editing = S->opening = 0;
    if (o)
        destroy(o);
    if (live())
        invalidate(LIST);
}
static void activate(unsigned id) {
    if (S->view == PICK) {
        if (id < 9)
            S->draft ^= BIT(tile_index[id]);
        else if (id == 10)
            S->preview ^= 1;
        else {
            if (id == 11)
                apply_mask();
            close_panel();
            return;
        }
        invalidate(S->panel);
    } else if (S->view == DETAIL) {
        if (!id) {
            close_panel();
            return;
        }
        int dir = (id & 3) == 1 ? -1 : (id & 3) == 3 ? 1 : 0;
        change(id, dir, -1, 0);
    }
}
static int distance(int v) {
    return v < 0 ? -v : v;
}
static unsigned hit(unsigned view, int x, int y) {
    for (unsigned j = 0; j < (view == PICK ? 12u : 16u); j++) {
        Cell c = cell(view, j);
        if (x >= c.x && x < c.x + c.w && y >= c.y && y < c.y + c.h)
            return j;
    }
    return NONE;
}
static void panel_event(Event *e) {
    if (e->current != S->panel || e->target != e->current)
        return;
    unsigned code = e->code & 127;
    if (code == DELETE) {
        S->panel = 0;
        S->view = LIST_VIEW;
        return;
    }
    if (!live() || !S->view)
        return;
    if (code == POST) {
        if (S->view == PICK)
            paint_picker(e->param);
        else
            paint_detail(e->param);
        return;
    }
    if (code > RELEASE || !e->param || e->param != TOUCH)
        return;
    const Pointer *p = e->param;
    int x = p->x, y = p->y;
    unsigned v = S->view;
    if (code == PRESSED) {
        S->pressed = hit(v, x, y);
        S->cursor = NONE;
        S->editing = 0;
        S->drag = 0;
        S->x = x;
        S->y = y;
        invalidate(e->current);
        return;
    }
    unsigned id = S->pressed;
    if (id == NONE)
        return;
    int same = hit(v, x, y) == id;
    if (code == LOST) {
        S->pressed = NONE;
        invalidate(e->current);
        return;
    }
    if (code == PRESSING || code == RELEASE) {
        int dx = distance(x - S->x), dy = distance(y - S->y);
        if (dy > 30 || (!(v == DETAIL && (id & 3) == 2) && !same))
            S->drag = 2;
        if (!S->drag && dx >= 7 && v == DETAIL && (id & 3) == 2)
            S->drag = 1;
        if (S->drag == 1) {
            Cell c = cell(v, id);
            int pad = id == 2 ? 6 : 15;
            int pos = limit(((x - c.x - pad) * 100 + (c.w - 2 * pad) / 2) / (c.w - 2 * pad), 0, 100);
            change(id, 0, pos, 0);
        }
        if (code == RELEASE) {
            S->pressed = NONE;
            invalidate(e->current);
            if (!S->drag && same)
                activate(id);
        }
    } else if ((code == LONG || code == REPEAT) && v == DETAIL && (id & 1) && same && S->drag != 2) {
        S->drag = 3;
        change(id, (id & 3) == 1 ? -1 : 1, -1, 1);
    }
}
static void open_panel(unsigned view, unsigned i) {
    if (S->view || !live() || zooming() || B(0x200005ea))
        return;
    Obj o = surface(SCREEN, 0, 360);
    if (!o)
        return;
    if (!listen(o, panel_event, 0, 0)) {
        destroy(o);
        return;
    }
    S->pressed = S->cursor = NONE;
    S->editing = S->drag = S->opening = S->held = 0;
    S->slider = 0;
    S->draft = S->mask;
    S->preview = S->mono;
    S->index = i;
    S->panel = o;
    S->view = view;
    edit(0);
    B(0x20000535) = 0;
    invalidate(o);
}
static void footer_event(Event *e) {
    if (e->current != S->footer || e->target != e->current)
        return;
    unsigned code = e->code & 127;
    if (code == DELETE) {
        S->footer = 0;
        S->list = 0;
        S->owner = 0;
        S->opening = 0;
        return;
    }
    if (!live() || zooming())
        return;
    if (code == POST)
        paint_footer(e->param, e->current);
    else if (code == FOCUS || code == DEFOCUS)
        invalidate(e->current);
    else if (code == SHORT && !S->view)
        open_panel(PICK, NONE);
}
static void list_event(Event *e) {
    if (e->current != S->list || e->target != e->current || !live() || zooming())
        return;
    if ((e->code & 127) != POST)
        return;
    for (unsigned i = 0; i < 16; i++) {
        if (!(S->mask & BIT(i)))
            continue;
        Obj row = child(e->current, i + 1);
        if (!row)
            continue;
        int y = (i16)H((u32)row + 22);
        if (y >= 296 || y + 82 <= 42)
            continue;
        if (S->mono)
            box(e->param, 18, y + 62, 14, 4, WHITE, 1);
        if (S->group[i].power && output(i) > 100 && *mode(i) == MANUAL) {
            box(e->param, 119, y + 6, 284, 60, RGB(0x282829), 0);
            paint_power(e->param, 251, y + 40, i, 0);
        }
    }
}
__attribute__((used, noinline)) static void mount(void) {
    if (!TX || MULTI || SCENE != 1 || !SCREEN || !LIST || FN(0x0803b59a, unsigned, Obj)(LIST) != 17)
        return;
    init();
    S->owner = SCREEN;
    S->list = LIST;
    S->footer = 0;
    S->panel = 0;
    S->view = LIST_VIEW;
    S->opening = 0;
    S->slider = 0;
    /* Keep enabled rows from an old preset accessible. A later OK
     * explicitly retires any legacy numeric groups no longer offered. */
    for (unsigned i = 0; i < 16; i++)
        if (*mode(i) == MANUAL || (i < 4 && *mode(i) == TTL))
            S->mask |= BIT(i);
    Obj o = surface(LIST, 17 * PITCH, 82);
    if (!o)
        return;
    if (!listen(o, footer_event, 0, 0)) {
        destroy(o);
        return;
    }
    listen(LIST, list_event, POST, 0);
    S->footer = o;
    FN(0x08036a6c, void, Obj, Obj)(GROUP, o);
    project(-1);
}
__attribute__((naked)) void gr_mount(void) {
    /* RC9 focus restoration reads r4 (the original list). */
    __asm__ volatile("push {r0-r3,r12,lr}\n bl mount\n pop {r0-r3,r12,lr}\n"
                     "ldr r12,=0x080bd40d\n bx r12\n .ltorg");
}
Obj gr_list_target(Obj root, int fallback) {
    /* The KEY/AR/optical buttons move the original list past child
     * #13. Resolve it by ownership before RC9 attaches its handlers. */
    Obj list = LIST;
    if (TX && !MULTI && list && root == SCREEN && PTR((u32)list + 4) == root)
        return list;
    return child(root, fallback);
}
Obj gr_zoom_view(void) {
    if (live())
        show(S->footer, !zooming());
    return FN(0x08036c68, Obj, void)();
}
static unsigned row_of(Obj obj) {
    if (!obj)
        return NONE;
    Obj row = obj;
    for (unsigned depth = 0; depth < 3; depth++) {
        Obj parent = PTR((u32)row + 4);
        if (!parent)
            return NONE;
        if (parent == LIST) {
            for (unsigned i = 0; i < 16; i++)
                if ((S->mask & BIT(i)) && row == child(LIST, i + 1))
                    return i;
            return NONE;
        }
        row = parent;
    }
    return NONE;
}
static int extended_step(unsigned i, int dim) {
    if (i >= 16 || *mode(i) != MANUAL || *power(i) != 100 || remote_max() != 130 ||
        (!dim && !S->group[i].power))
        return 0;
    unsigned irq = lock();
    flash_step(i, dim ? -1 : 1, -1, 0);
    unlock(irq);
    invalidate(child(LIST, i + 1));
    return 1;
}
/* Once a group is at the OEM lower limit, further relative swipes use
 * the remote-only power code. Never feed an extended index to LVGL or
 * to the native power tables. Keep every other slider on its old path. */
static int extended_drag(Obj obj) {
    unsigned i = S->selected;
    if (i >= 16 || !(S->mask & BIT(i)) || *mode(i) != MANUAL || remote_max() != 130)
        return 0;
    const Pointer *p = TOUCH;
    if (!p)
        return 0;
    if (distance(p->x - S->x) < 7 && S->opening == 1)
        return 1;
    if (distance(p->y - S->y) > distance(p->x - S->x) && S->opening != 3)
        return 1;
    S->opening = 3;
    int dx = p->x - S->x;
    int inc = (distance(dx) * (S->step ? 30 : 100) + 215) / 430;
    int start = S->start;
    if (S->step)
        start = (start * 3 + 5) / 10;
    int pos = limit(start + (dx < 0 ? inc : -inc), 0, S->step ? 39 : 130);
    unsigned value = S->step ? thirds(pos) : pos;
    if (value != output(i)) {
        unsigned irq = lock();
        set_power(i, value);
        unlock(irq);
        Obj row = PTR((u32)obj + 4);
        focus(row);
        invalidate(row);
    }
    return 1;
}
int gr_event(Obj obj, unsigned event, void *param) {
    if (event == VALUE && obj && obj == S->slider && S->opening && !S->view && live() && !zooming() &&
        !B(0x200005ea) && extended_drag(obj))
        return 1;
    if (event <= RELEASE && param && param == TOUCH && obj && live() && !zooming() && !B(0x200005ea)) {
        if (S->view && obj == S->panel)
            return FN(0x08036040, int, Obj, unsigned, void *)(obj, event, param);
        if (!S->view && obj != S->footer) {
            const Pointer *p = param;
            if (event == PRESSED) {
                S->opening = 0;
                S->slider = 0;
                if (p->x >= 114 && p->x < 410 && p->y >= 42 && p->y < 296) {
                    unsigned i = row_of(obj);
                    if (i < 16) {
                        S->x = p->x;
                        S->y = p->y;
                        S->selected = i;
                        S->opening = 1;
                        if (*mode(i) == MANUAL && *power(i) == 100 && remote_max() == 130 &&
                            W((u32)obj) == 0x080bc3c4) {
                            S->slider = obj;
                            S->start = output(i);
                            S->step = B(0x2000005a);
                        }
                    }
                }
            } else if (S->opening) {
                if (event == LOST || event == RELEASE)
                    S->slider = 0;
                if (S->opening == 1 && (event == LOST || event == LONG || event == REPEAT ||
                                        distance(p->x - S->x) > 7 || distance(p->y - S->y) > 7))
                    S->opening = 2;
                if (event == SHORT) {
                    unsigned i = S->selected;
                    int open = S->opening == 1 && row_of(obj) == i;
                    S->opening = 0;
                    if (open) {
                        focus(child(LIST, i + 1));
                        open_panel(DETAIL, i);
                    }
                    return 1;
                }
                if (event == CLICK)
                    S->opening = 0;
            } else if ((event == SHORT || event == LONG || event == REPEAT) &&
                       ((p->x >= 46 && p->x < 114) || (p->x >= 410 && p->x < 456))) {
                unsigned i = row_of(obj);
                if (i < 16) {
                    Obj row = child(LIST, i + 1);
                    int dy = p->y - (i16)H((u32)row + 22);
                    if (dy >= 13 && dy < 70 && extended_step(i, p->x < 114)) {
                        focus(row);
                        return 1;
                    }
                }
            }
        }
    }
    return FN(0x08083484, int, Obj, unsigned, void *)(obj, event, param);
}
int gr_step(unsigned dim) {
    if (live() && !zooming()) {
        if (S->view)
            return 1;
        if (GROUP) {
            Obj o = FN(0x08036c80, Obj, Obj)(GROUP);
            if (o == S->footer)
                return 1;
            if (o && ((H((u32)o + 32) & 9) || FN(0x08036c74, int, Obj)(GROUP)) &&
                extended_step(row_of(o), dim))
                return 1;
        }
    }
    return FN(0x080bded4, int, unsigned)(dim);
}
void gr_encoder(Obj driver, u8 *data) {
    int queued = (i16)W(0x20000028);
    FN(0x08029c74, void, Obj, u8 *)(driver, data);
    if (!S->view || !live())
        return;
    int delta = *(i16 *)(data + 12), down = data[14];
    /* LVGL normally spends the first detent restoring keyboard focus
     * after a tap. The panel is already focused, so use that detent. */
    if (!delta && queued && !(B(0x20000031) & 8) && !(B(0x20000036) & 2) && B(0x2000059b) != 1)
        delta = queued;
    *(i16 *)(data + 12) = 0;
    data[14] = 0;
    if (delta) {
        int id = S->cursor, n = S->view == PICK ? 12 : 16;
        if (S->editing && id < n) {
            int dir = delta > 0 ? 1 : -1;
            for (int j = 0; j < limit(distance(delta), 1, 10); j++)
                change(id, dir, -1, 0);
        } else {
            if (id >= n)
                id = S->view == DETAIL ? 2 - delta : delta > 0 ? -1 : 0;
            S->cursor = (id + delta % n + n) % n;
        }
        invalidate(S->panel);
    }
    if (S->held && !down) {
        unsigned id = S->cursor;
        if (id == NONE) {
            S->cursor = S->view == PICK ? 0 : 2;
            S->editing = S->view == DETAIL;
            invalidate(S->panel);
        } else if (S->view == DETAIL && (id & 3) == 2) {
            S->editing ^= 1;
            invalidate(S->panel);
        } else
            activate(id);
    }
    S->held = down != 0;
}
__attribute__((used, noinline)) static void foreground(void) {
    if (S->view && (!live() || S->identity != identity()))
        close_panel();
    if (!S->owner && SCENE == 1 && TX && !MULTI && SCREEN && LIST && !B(0x200005ea) &&
        PTR((u32)LIST + 4) == SCREEN)
        mount();
    if (!live())
        return;
    if (S->identity != identity())
        init();
    if (S->view && B(0x1000fe82) == 1) {
        B(0x1000fe82) = 0;
        close_panel();
    }
    unsigned mask = S->mask;
    for (unsigned i = 0; i < 16; i++) {
        volatile struct Remote *l = &S->group[i];
        if (l->power && (*mode(i) != MANUAL || *power(i) != l->anchor))
            l->power = 0;
        if (*mode(i) == MANUAL || (i < 4 && *mode(i) == TTL))
            mask |= BIT(i);
    }
    if (mask != S->mask) {
        S->mask = mask;
        project(-1);
    }
}
__attribute__((naked)) void gr_menu(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl foreground\n pop {r0-r3,r12,lr}\n"
                     "ldr r12,=0x0809ee8f\n bx r12\n .ltorg");
}
