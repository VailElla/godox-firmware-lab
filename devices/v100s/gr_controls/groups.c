/* V100 + RC9. TX Gr controls. Keep the native per-mount hot shoe,
 * local output, RX and Multi paths. Build one image profile at a time. */
#include <stdint.h>
#include <stddef.h>
#include "layout.h"  /* generated from targets.py by rebuild.py */
#define STR1(x) #x
#define STR(x) STR1(x)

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
#define SCREEN PTR(K_SCREEN)
#define LIST PTR(K_LIST_VIEW)
#define GROUP PTR(K_GROUP)
#define TOUCH PTR(K_TOUCH)
#define SCENE B(K_SCENE)
#define TX (B(K_ROLE) == 3)
#define MULTI ((B(K_LOCAL_MODE) & 3) == 2)
#define FLAGS B(0x20000035)
#define SAVE B(K_SAVE)
#define CHINESE (B(K_LANGUAGE) == 0)
#define COLOR(r, g, b) ((((r) & 248u) << 8) | (((g) & 252u) << 3) | ((b) >> 3))
#define RGB(x) COLOR((x) >> 16, (x) >> 8, (x) & 255)
enum { TTL, MANUAL, OFF };
enum { LIST_VIEW, PICK, DETAIL, OPTIONS, PRESETS };
enum { TAP, TRACKING, NO_TAP, HELD };
enum { IDLE, OPEN_PENDING, MOVED, SWIPING, LONG_PENDING, ARMED };
enum { POWER_SLOP = 4 };
enum { POWER_VALUE = 2, MODE_KEY = 4, ZOOM_VALUE = 6, LED_VALUE = 9, CCT_VALUE = 12, DETAIL_KEYS = 14 };
enum { LOW = 1, OD = 2, TCM = 4, BOOST = 254 };
enum { UNKNOWN, DARK, FREE, PROP };
enum { LAMP = 1, TEMP = 2, ZOOM = 4, FLASH = 8, RETIRE = 16, STROBE_CCT = 32 };
enum {
    WHITE = 0xffff,
    GRAY = RGB(0x505050),
    BLACK = 0,
    PANEL = RGB(0x141414),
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
    u8 start, step, last_tick;
    u8 e_fec, e_ttl, routes, shot_routes;
    u16 follow;
    u8 policy, flash_target;
    u8 flash_k[16], sample[5], stage[5], sample_fec[5], source[5], collect, armed;
    u32 since;
    u16 paused;
    u8 slot, confirm, error, memory, warning, memo_e;
    u8 removed, alt, old_count;
    u8 old_tiles[7];
};
#define S ((volatile struct State *)0x1000fd18u)
#define PULSE (STANDALONE && S->flash_target)
_Static_assert(sizeof(*S) <= 256, "State overlaps RC9 CCM data");
_Static_assert(offsetof(struct State, group) == 44, "Status offset");
/* The image scatter loader zeroes CCM. Reserve 256 bytes for live controls and 512 for scene I/O,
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
    return W(K_ROLE) & 0xff00ffffu;
}
static int zooming(void) {
    return SCREEN && (W((u32)SCREEN + 16) & 0xfe000000u) == 0x5a000000u;
}
static int live(void) {
    return TX && !MULTI && SCENE == 1 && S->owner && SCREEN == S->owner && S->list == LIST && S->footer;
}
static volatile u8 *mode(unsigned i) {
    return i < 5 ? (volatile u8 *)(K_MODE + i) : (volatile u8 *)(0x1000ff88u + i - 5);
}
static volatile u8 *power(unsigned i) {
    return mode(i) + (i < 5 ? 12 : 16);
}
static volatile u8 *compensation(unsigned i) {
    /* C has five external FEC bytes, other mounts have four. */
    return i < NATIVE_COUNT ? (volatile u8 *)(K_FEC + i) : &S->e_fec;
}
static unsigned flash_mode(unsigned i) {
    unsigned m = *mode(i);
    /* Uninitialized legacy E bytes must never become TTL. */
    return m > OFF || (m == TTL && (i >= 5 || (FIRST_ROW && i == 4 && !S->e_ttl))) ? OFF : m;
}
#if MOUNT_C
/* C can fire its own head from A. A manual radio code below 1/1024
 * has no equivalent local pulse. Give both local dispatchers OFF while
 * the remote uses a proxy, without modifying A or Sender Flash. */
__attribute__((used, noinline)) static unsigned local_mode(void) {
    unsigned m = *mode(0);
    if (TX && !MULTI && S->ready && m == MANUAL &&
        (!(S->mask & 1u) || (S->group[0].power && *power(0) == S->group[0].anchor)))
        return OFF;
    return m;
}
__attribute__((naked)) void gr_local_mode(void) {
    __asm__ volatile("push {r1-r3,lr}\n bl local_mode\n pop {r1-r3,pc}");
}
#endif
static u16 hue(unsigned i, int mono) {
    return mono ? WHITE : colors[i & 15];
}
static Obj child(Obj o, int i) {
    return FN(K_CHILD, Obj, Obj, int)(o, i);
}
static void show(Obj o, int visible) {
    FN(visible ? K_SHOW : K_HIDE, void, Obj, unsigned)(o, 1);
}
static void invalidate(Obj o) {
    FN(K_INVALIDATE, void, Obj)(o);
}
static void focus(Obj o) {
    FN(K_FOCUS, void, Obj)(o);
}
static void edit(int on) {
    FN(K_EDIT, void, Obj, int)(GROUP, on);
}
static void position(Obj o, int x, int y) {
    FN(K_POS, void, Obj, int, int)(o, x, y);
}
static void scroll(int y) {
    FN(K_SCROLL, void, Obj, int, int)(LIST, y, 0);
}
static void destroy(Obj o) {
    FN(K_DESTROY, void, Obj)(o);
}
static void *listen(Obj o, void (*cb)(Event *), unsigned code, unsigned id) {
    return FN(K_LISTEN, void *, Obj, void (*)(Event *), unsigned, unsigned)(o, cb, code, id);
}
static void changed(unsigned i, unsigned jobs) {
    S->group[i].jobs |= jobs;
    S->pending |= BIT(i);
}
static void forget_meter(void);
static void clear_remote(unsigned i) {
    S->paused &= ~BIT(i);
    S->flash_k[i] = 0;
    if (i < 5)
        S->sample[i] = S->stage[i] = 0;
    volatile struct Remote *d = &S->group[i];
    d->lamp = d->level = d->kelvin = d->power = d->jobs = d->anchor = 0;
    S->pending &= ~BIT(i);
    S->follow &= ~BIT(i);
    if (i == 4)
        S->e_ttl = S->e_fec = 0;
}
static void init(void) {
    if (!S->ready) {
        S->mask = ALPHABET;
        S->ready = 1;
    }
    if (S->identity != identity()) {
        for (unsigned i = 0; i < 16; i++)
            clear_remote(i);
        S->routes = S->shot_routes = 0;
        forget_meter();
        S->identity = identity();
    }
}
/* Original settings bytes 0x29..0x2d carry one enable bit apiece. Both
 * the native and RC9 loaders mask them to bit 0 on boot. Leave KEY,
 * anti-replay, the step and preset records alone. */
static unsigned checksum(unsigned val, unsigned bits) {
    u8 c = 0x71;
    for (unsigned i = 0; i < bits; i++) {
        unsigned b = (c ^ (val >> i)) & 1;
        c = (c >> 1) ^ (b ? 0x8c : 0);
    }
    return c;
}
__attribute__((used, noinline)) static void store_selection(u8 *p) {
    if ((u32)p != K_RECORD || !S->ready)
        return;
    unsigned v = (S->mask & SUPPORTED) | (S->mono << 10);
    /* v2 adds the independent permissions and the legal manual E value
     * on four-row mounts. Keep all five native enable bits where they are. */
    unsigned m = FIRST_ROW && *mode(4) == MANUAL && !S->group[4].power && *power(4) <= 100
                     ? *power(4) : 127;
    /* Preserve an explicit E assignment in the spare codes 101..119.
     * A zero-filled legacy row has no authority to enable E. */
    int ef = (int8_t)S->e_fec;
    if (FIRST_ROW && flash_mode(4) == TTL && ef >= -18 && ef <= 18 && !(ef & 1))
        m = 101 + (ef + 18) / 2;
    v |= (S->policy & 7) << 11 | ((m & 1) << 6) | ((m >> 1) << 14);
    unsigned bits = v | (checksum(v, 20) << 20);
    for (unsigned i = 0; i < 4; i++) {
        p[0x29 + i] = (p[0x29 + i] & 1) | (((bits >> (7 * i)) & 127) << 1);
        if (S->group[i].power && p[0x1f + FIRST_ROW + i] == MANUAL) {
            p[0x1f + FIRST_ROW + i] = OFF;
            p[0x29 + FIRST_ROW + i] &= ~1;
        }
    }
#if MOUNT_C
    if (S->group[4].power && p[0x23] == MANUAL) {
        p[0x23] = OFF;
        p[0x2d] &= ~1;
    }
#endif
    p[0x2d] = (p[0x2d] & 1) | 0xb2;
}
__attribute__((naked)) void gr_pack(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl store_selection\n pop {r0-r3,r12,lr}\n"
                     "ldr r12,=" STR(K_PACK_TAIL) "\n bx r12\n .ltorg");
}
void gr_load(void) {
    FN(K_UNPACK, void, void)();
    unsigned bits = 0;
    const u8 *rec = (const u8 *)K_READ_RECORD;
    unsigned marker = rec[0x2d] & 254;
    int old = marker == 0xd4;
    unsigned width = old ? 6 : 7, size = old ? 16 : 20;
    for (unsigned i = 0; i < 4; i++)
        bits |= ((rec[0x29 + i] >> 1) & (BIT(width) - 1)) << (width * i);
    unsigned v = bits & (BIT(size) - 1);
    int ok = checksum(v, size) == (bits >> size) &&
        (old ? !(v & ~(SUPPORTED | 0x400)) : marker == 0xb2);
    S->policy = ok && !old ? (v >> 11) & 7 : 0;
    unsigned m = (v >> 14) * 2 + ((v >> 6) & 1);
    S->e_ttl = 0;
    S->memo_e = ok && !old && FIRST_ROW && m <= 119 && (v & BIT(4)) ? m + 1 : 0;
    forget_meter();
    S->mask = ok ? v & SUPPORTED : ALPHABET;
    S->mono = ok ? (v >> 10) & 1 : 0;
    S->ready = 1;
}
/* Menu reset already updates RC9 protocol preferences. The hardware-key
 * reset also calls this factory path but used to retain the old selection.
 * Do not treat fallback on an empty native record as explicit consent to
 * discard protocol choices stored separately by RC9. */
void gr_factory(void) {
    if (B(0x1000fe95) && !B(0x1000fe96) && B(0x1000fe88) != 1)
        FN(0x080bcc10, unsigned, unsigned)(1);
    FN(K_RESET, void, void)();
}
__attribute__((naked)) void gr_reset(void) {
#if MOUNT_O
    /* O still needs r0 for the last store before the native epilogue. */
    __asm__ volatile("push {r0}\n"
                     "ldr r0,=0x1000fd18\n movs r1,#0\n movs r2,#64\n"
                     "1: str r1,[r0],#4\n subs r2,#1\n bne 1b\n pop {r0}\n"
                     "ldr r1,=" STR(K_RESET_BYTE) "\n strb r5,[r1]\n ldr r12,=" STR(K_RESET_RESUME) "\n bx r12\n .ltorg");
#else
    __asm__ volatile("ldr r0,=0x1000fd18\n movs r1,#0\n movs r2,#64\n"
                     "1: str r1,[r0],#4\n subs r2,#1\n bne 1b\n"
                     "ldr r0,=" STR(K_RESET_BYTE) "\n strb r5,[r0]\n ldr r12,=" STR(K_RESET_RESUME) "\n bx r12\n .ltorg");
#endif
}

/* Reuse the native Gr rows. Use the same LVGL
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
    return FN(K_GLYPH, int, u32, void *, unsigned, unsigned)(font, m, c, 0) ? m[1] & 65535 : 0;
}
/* Panel strings are firmware constants or decimal digits. LVGL's letter
 * callback accepts a Unicode code point, not the individual UTF-8 bytes. */
static unsigned next_char(const char **s) {
    const u8 *p = (const u8 *)*s;
    unsigned c = *p++;
    if (c >= 0xe0) {
        c = ((c & 15) << 12) | ((p[0] & 63) << 6) | (p[1] & 63);
        p += 2;
    } else if (c >= 0xc0)
        c = ((c & 31) << 6) | (*p++ & 63);
    *s = (const char *)p;
    return c;
}
static int measure(unsigned font, const char *s) {
    int n = 0;
    while (*s)
        n += width(font, next_char(&s));
    return n;
}
static void write_at(void *ctx, int x, int y, unsigned font, u16 color, const char *s) {
    Ink ink = {font, ~0u, ~0u, color, {0}, 255, 0, 2, 4, {0}};
    void (*letter)(void *, Ink *, i16 *, unsigned) =
        *(void (**)(void *, Ink *, i16 *, unsigned))((u8 *)ctx + 32);
    while (*s) {
        unsigned c = next_char(&s);
        i16 p[2] = {x, y};
        letter(ctx, &ink, p, c);
        x += width(font, c);
    }
}
static void label(void *ctx, int cx, int cy, unsigned font, u16 color, const char *s) {
    write_at(ctx, cx - measure(font, s) / 2, cy - H(font + 8) / 2, font, color, s);
}
enum {
    SMALL = K_SMALL,
    NORMAL = K_NORMAL,
    LARGE = K_LARGE,
    /* Additional glyphs are linked separately by families/v100_menu.py. */
    CN_MENU = 0x080c6000,
    CN_SMALL = 0x080ca000,
    CN_POWER = 0x080cd000,
    NUM = K_NUM,
    BIG = K_BIG,
    GROUP_A = K_GROUP_A,
    GROUP_F = K_GROUP_F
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
static unsigned key_count(unsigned view) {
    return view == PICK ? 12u : view == OPTIONS ? 6u : view == PRESETS ? 8u : DETAIL_KEYS;
}
static Cell cell(unsigned view, unsigned id) {
    if (view == OPTIONS)
        return (Cell){(int)(id % 3) * 160 + 3, (int)(id / 3) * 180 + 3, 154, 174};
    if (view == PRESETS)
        return (Cell){(int)(id % 4) * 120 + 3, id < 4 ? 3 : 265, 114, id < 4 ? 117 : 91};
    if (view == PICK) {
        int col = id < 9 ? id % 3 : 3;
        int row = id < 9 ? id / 3 : id - 9;
        return (Cell){120 * col + 3, 120 * row + 3, 114, 114};
    }
    if (id == 0)
        return (Cell){3, 3, 88, 99};
    if (id == 1)
        return (Cell){97, 3, 58, 99};
    if (id == POWER_VALUE)
        return (Cell){155, 3, 245, 99};
    if (id == 3)
        return (Cell){400, 3, 76, 99};
    if (id >= LED_VALUE - 1) {
        int y = id < CCT_VALUE - 1 ? 190 : 274;
        unsigned center = id < CCT_VALUE - 1 ? LED_VALUE : CCT_VALUE;
        if (id == center)
            return (Cell){87, y, 306, 78};
        return (Cell){id < center ? 3 : 399, y, 78, 78};
    }
    unsigned k = id - MODE_KEY;
    static const u16 x[] = {3, 87, 171, 399};
    static const u8 w[] = {78, 78, 222, 78};
    return (Cell){x[k], 106, w[k], 78};
}
static int slider(unsigned id) {
    return id == POWER_VALUE || id == ZOOM_VALUE || id == LED_VALUE || id == CCT_VALUE;
}
static int direction(unsigned id) {
    if (id == 0 || id == MODE_KEY || slider(id))
        return 0;
    return id == POWER_VALUE - 1 || id == ZOOM_VALUE - 1 || id == LED_VALUE - 1 || id == CCT_VALUE - 1
               ? -1
               : 1;
}
static void panel_key(void *ctx, Cell r, unsigned id, u16 bg) {
    if (S->cursor == id || (S->pressed == id && !S->drag)) {
        box(ctx, r.x, r.y, r.w, r.h, S->editing ? ACCENT : WHITE, 10);
        r.x += 3;
        r.y += 3;
        r.w -= 6;
        r.h -= 6;
    } else if (bg == PANEL)
        return;
    box(ctx, r.x, r.y, r.w, r.h, bg, 8);
}
static void paint_picker(void *ctx) {
    unsigned m = S->draft;
    for (unsigned k = 0; k < 12; k++) {
        Cell r = cell(PICK, k);
        int x = r.x + r.w / 2, y = r.y + r.h / 2;
        unsigned i = k < 9 ? (S->alt ? S->old_tiles[k < 7 ? k : 0] : tile_index[k]) : 0;
        if (S->alt && k < 9 && k >= S->old_count) continue;
        int leaving = k < 9 && (S->mask & ~m & BIT(i));
        panel_key(ctx, r, k, leaving || (k == 11 && S->removed) ? RGB(0x882e28) :
                             (k == 9 || k == 11) ? RGB(0x323233) : RGB(0x191d1b));
        if (k < 9) {
            identifier(ctx, x, y, i, (m & BIT(i)) || (leaving && S->removed), S->preview, 1);
        } else if (k == 10) {
            if (S->alt) {
                label(ctx, x, y, LARGE, WHITE, "OLD");
                continue;
            }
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
        } else if (S->removed)
            label(ctx, x, y, LARGE, WHITE, "OFF");
        else if (CHINESE)
            label(ctx, x, y, NORMAL, WHITE, "确定");
        else
            label(ctx, x, y, LARGE, WHITE, "OK");
    }
}
static unsigned output(unsigned i) {
    const volatile struct Remote *l = &S->group[i];
    unsigned p = *power(i);
    return l->power && p == l->anchor && *mode(i) == MANUAL ? l->power : p;
}
static int remote_max(void);
static int allowed(unsigned v) {
    return v == BOOST ? !!(S->policy & OD) : v <= (unsigned)remote_max();
}
/* C encodes one third as 3, 5, 8, ... in eighths of a stop.
 * Convert at the UI boundary only, preserving the native stored encoding. */
#if MOUNT_C
static int fec_display(unsigned i) {
    return (int8_t)FN(K_FMT_FEC, u8, unsigned)(*compensation(i));
}
#else
#define fec_display(i) ((int8_t)*compensation(i))
#endif
static u8 fec_tick(int tick) {
#if MOUNT_C
    int n = 9 - tick;
    return n < 0 ? -((-n * 8 + 1) / 3) : (n * 8 + 1) / 3;
#else
    return 18 - 2 * tick;
#endif
}
static void paint_power(void *ctx, int x, int y, unsigned i, int large) {
    unsigned m = flash_mode(i), v = output(i);
    char a[12], b[10];
    if (m == OFF && (S->paused & BIT(i))) {
        label(ctx, x, y, LARGE, RGB(0xffa500), "HOLD");
        return;
    }
    if (m == OFF) {
        if (CHINESE)
            label(ctx, x, y, large ? CN_POWER : LARGE, WHITE, "关闭");
        else
            label(ctx, x, y, large ? BIG : NUM, WHITE, "OFF");
        return;
    }
    if (m == TTL) {
        if (S->warning == i + 1) {
            label(ctx, x, y, LARGE, RGB(0xffa500), "TTL --");
            return;
        }
        int t = fec_display(i);
        unsigned mag = ((t < 0 ? -t : t) * 10 + 3) / 6;
        char *s = a;
        s = decimal(s, mag / 10);
        *s++ = '.';
        decimal(s, mag % 10);
        if (!large) {
            /* Match the sign, number and color of the adjacent native TTL row. */
            label(ctx, x - 39, y, SMALL, 0x07e0, t > 0 ? "-" : "+");
            label(ctx, x + 6, y + 1, NUM, 0x07e0, a);
            return;
        }
        unsigned f = BIG;
        if (t) {
            int left = x - measure(f, a) / 2;
            sign(ctx, left, y, t < 0, ACCENT);
            x += 21;
        }
        label(ctx, x, y, f, ACCENT, a);
        return;
    }
    if (v == BOOST) {
        label(ctx, x, y, LARGE, RGB(0xffa500), "OD");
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
    unsigned m = flash_mode(i), z = zoom_index(i), pct = r->level, k = PULSE ? S->flash_k[i] : r->kelvin;
    int cn = CHINESE;
    for (unsigned id = 0; id < DETAIL_KEYS; id++) {
        Cell c = cell(DETAIL, id);
        int x = c.x + c.w / 2, y = c.y + c.h / 2;
        u16 bg = id < 4 ? PANEL : CARD;
        panel_key(ctx, c, id, bg);
        if (!id) {
            back(ctx, 14, y);
            identifier(ctx, 60, y, i, 1, S->mono, 0);
        } else if (direction(id)) {
            sign(ctx, x, y - (id < 4 ? 6 : 0), direction(id) > 0, id < 4 && m == OFF ? GRAY : WHITE);
        } else if (id == POWER_VALUE) {
            paint_power(ctx, x, y - 8, i, 1);
            int max = m == MANUAL ? remote_max() : 36;
            int value = m == OFF      ? -1
                        : m == MANUAL ? max - (output(i) == BOOST ? 0 : (int)output(i))
                                      : 18 - fec_display(i);
            line(ctx, c.x + 6, y + 34, c.w - 12, value, max, m == TTL ? ACCENT : WHITE, 0);
        } else if (id == MODE_KEY) {
            if (m == TTL)
                label(ctx, x, y, LARGE, ACCENT, "TTL");
            else if (m == MANUAL)
                label(ctx, x, y, cn ? CN_MENU : LARGE, WHITE, cn ? "手动" : "M");
            else
                label(ctx, x, y, LARGE, WHITE, cn ? "关闭" : "OFF");
        } else if (id == ZOOM_VALUE) {
            label(ctx, x, y - 18, SMALL, DIM, cn ? "变焦" : "ZOOM");
            char s[10] = "AUTO";
            if (z) {
                char *p = decimal(s, stops[z]);
                *p++ = 'm';
                *p++ = 'm';
                *p = 0;
            }
            label(ctx, x, y + 11, LARGE, WHITE, cn && !z ? "自动" : s);
        } else if (id == LED_VALUE) {
            char s[8] = "--%";
            if (r->lamp == FREE) {
                char *p = decimal(s, pct);
                *p++ = '%';
                *p = 0;
            }
            label(ctx, c.x + (cn ? 47 : 40), y - 6, SMALL, DIM, cn ? "造型灯" : "LED");
            if (r->lamp == PROP)
                label(ctx, x, y - 6, cn ? CN_MENU : LARGE, WHITE, cn ? "跟随" : "PROP");
            else
                label(ctx, x, y - 6, LARGE, WHITE, r->lamp == DARK ? (cn ? "关闭" : "OFF") : s);
            line(ctx, c.x + 15, y + 23, c.w - 30, r->lamp == FREE ? (int)pct - 10 : -1, 90, WHITE, 1);
        } else if (id == CCT_VALUE) {
            char s[10] = "-- K";
            if (k) {
                char *p = decimal(s, k * 100);
                *p++ = ' ';
                *p++ = 'K';
                *p = 0;
            }
            label(ctx, c.x + 45, y - 6, SMALL, PULSE ? ACCENT : DIM, PULSE ? "FLASH" : "LED");
            label(ctx, x, y - 6, LARGE, WHITE, s);
            line(ctx, c.x + 15, y + 23, c.w - 30, k ? (int)k - (PULSE ? 18 : 28) : -1, PULSE ? 82 : 32, WHITE, 1);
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
    label(ctx, 76, y + 40, LARGE, WHITE, "P1-4");
    label(ctx, 403, y + 40, LARGE, S->policy ? ACCENT : WHITE, "TX");
    box(ctx, 150, y + 12, 2, 58, TRACK, 0);
    box(ctx, 328, y + 12, 2, 58, TRACK, 0);
    sign(ctx, 266, y + 31, 1, WHITE);
    box(ctx, 253, y + 56, 27, 5, WHITE, 2);
}

/* Gr uses signed offsets from 9, or 10 on C. A..F occupy radio addresses 10..15
 * and the numeric labels 1/2/3 MUST keep addresses 1/2/3, even after
 * the unused 0 tile is dropped. The radio remains idle in UI callbacks. */
static void emit(unsigned i, unsigned cmd, unsigned val) {
    int address = (int)((i + 10) & 15) - (10 - FIRST_ROW);
    FN(K_SEND, void, int, unsigned, unsigned)(address, cmd, val);
    FN(K_DELAY, void, unsigned)(500);
}
#if !MOUNT_C
static int sender(void) {
    return TX && !MULTI && S->ready && S->identity == identity();
}
#endif
static int metered(unsigned i) {
    return i < 5 && (S->mask & BIT(i)) && flash_mode(i) == TTL;
}
#if !MOUNT_C
/* RC9 maps all non-manual E values to BC FF. Give TTL its own entry in
 * its existing cache. FF is OFF and FE means invalid. Leave F..9 alone. */
__attribute__((used, noinline)) static int sync_e(unsigned full, volatile u8 *cache) {
    if (!sender() || !metered(4))
        return 0;
    if (full || *cache != 0xfd) {
        emit(4, 0xb1, 0);
        *cache = 0xfd;
    }
    return 1;
}
__attribute__((naked)) void gr_sync_e(void) {
    __asm__ volatile("cmp r1,#0\n bne 1f\n push {r0-r3,r12,lr}\n mov r0,r4\n mov r1,r5\n"
                     "bl sync_e\n cmp r0,#0\n pop {r0-r3,r12,lr}\n bne 2f\n"
                     "1: ldr pc,=" STR(K_SYNC_E) "\n 2: bx lr\n .ltorg");
}
#if MOUNT_S
/* The Sony preflash loop has three external metering slots. Keep A-C's
 * native TTL assignments, prefer idle slots for D/E, then borrow a manual
 * slot in the outgoing camera packet ONLY. More than three TTL groups
 * share camera readings, with separate RF addresses and FEC per light.
 * One pair of bits per added group: zero = absent, 1..3 = A..C reading. */
static unsigned assign_slot(unsigned used, unsigned group) {
    for (unsigned pass = 0; pass < 2; pass++)
        for (unsigned j = 0; j < 3; j++)
            if (!(used & BIT(j)) && (pass || *mode(j) == OFF))
                return j;
    return group - 3;
}
__attribute__((used, noinline)) static void request_metering(u8 *packet) {
    unsigned routes = 0;
    if (sender() && (packet[2] & 15) <= 1) {
        unsigned used = 0;
        for (unsigned j = 0; j < 3; j++)
            if (metered(j))
                used |= BIT(j);
        for (unsigned i = 3; i <= 4; i++) {
            if (!metered(i))
                continue;
            unsigned j = assign_slot(used, i);
            routes |= (j + 1) << ((i - 3) * 2);
            if (!(used & BIT(j))) {
                packet[15 + j * 2] = TTL;
                packet[16 + j * 2] = FN(K_FMT_FEC, u8, unsigned)(*compensation(i));
                packet[9] |= BIT(j + 1);
                used |= BIT(j);
            }
            packet[2] &= 0xf0;
            if (i == 3) {
                packet[9] &= ~BIT(4);
                packet[21] = OFF;
                packet[22] = limit(*power(3), 0, 80);
            }
        }
    }
    S->routes = routes;
}
__attribute__((naked)) void gr_shoe(void) {
    /* Reproduce the loop increment. On the last row, r8 is the 24-byte
     * packet before the existing Sony guard and checksum. */
    __asm__ volatile("adds r0,r3,#1\n uxtb r3,r0\n cmp r3,#5\n bne 1f\n"
                     "push {r0-r3,r12,lr}\n mov r0,r8\n bl request_metering\n pop {r0-r3,r12,lr}\n"
                     "1: ldr pc,=" STR(K_SHOE_RESUME) "\n .ltorg");
}
__attribute__((used, noinline)) static int extra_preflash(void) {
    unsigned routes = sender() && B((K_SHOE + 10)) == 3 ? S->routes : 0;
    for (unsigned i = 3; i <= 4; i++) {
        unsigned mask = 3u << ((i - 3) * 2);
        if (!(routes & mask))
            continue;
        if (!metered(i)) {
            routes &= ~mask;
            continue;
        }
        FN(K_SEND, void, unsigned, unsigned, unsigned)(i + 1, 0xb1, 0);
        FN(K_DELAY, void, unsigned)(200);
    }
    S->shot_routes = routes;
    return routes != 0;
}
__attribute__((naked)) void gr_preflash(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl extra_preflash\n cmp r0,#0\n"
                     "pop {r0-r3,r12,lr}\n it ne\n movne r5,#1\n"
                     "ldrb.w r0,[r9,#10]\n ldr pc,=" STR(K_PREFLASH_RESUME) "\n .ltorg");
}
__attribute__((used, noinline)) static int extra_exposure(void) {
    unsigned routes = S->shot_routes ? S->shot_routes : S->routes;
    S->shot_routes = 0;
    if (!routes || !sender() || B((K_SHOE + 10)) != 3)
        return 0;
    for (unsigned i = 3; i <= 4; i++) {
        unsigned slot = (routes >> ((i - 3) * 2)) & 3;
        if (!slot || !metered(i))
            continue;
        unsigned raw = B(K_METER + slot);
        unsigned corrected = FN(K_GROUP_METER, unsigned, unsigned, unsigned)(raw, *compensation(i));
        /* Same B9 / optional direct-EV encoder as A..C, including HSS. */
        FN(K_B9, void, unsigned, unsigned, unsigned)(i + 1, 0xb9, corrected);
        FN(K_DELAY, void, unsigned)(200);
    }
    return (routes & 3) && metered(3);
}
__attribute__((naked)) void gr_exposure(void) {
    /* Finish A-C first. Skip the native D iteration only if D has already
     * been sent with its metered reading. Keep manual D and Multi intact. */
    __asm__ volatile("adds r0,r5,#1\n uxtb r5,r0\n cmp r5,#3\n bne 1f\n"
                     "push {r0-r3,r12,lr}\n bl extra_exposure\n cmp r0,#0\n"
                     "pop {r0-r3,r12,lr}\n it ne\n movne r5,#4\n"
                     "1: ldr pc,=" STR(K_EXPOSURE_RESUME) "\n .ltorg");
}
#else
#include "extra_meter.h"
#endif
#endif
#include "metering.h"
__attribute__((used, noinline)) static void format_frame(unsigned wire, unsigned cmd, unsigned val,
                                                         volatile u8 *frame) {
    if (!TX || MULTI)
        return;
    if (S->ready && S->identity == identity())
        measure_frame(wire, cmd, val);
    if (wire >= 16)
        return;
    unsigned i = (wire + 6) & 15;
    if (!S->ready || S->identity != identity()) {
        if (cmd == 0xbc && val != 255 && (val == BOOST || !allowed(val)))
            frame[3] = 255;
        return;
    }
    volatile struct Remote *l = &S->group[i];
    if (cmd == 0xbc && val != 255 && val == l->anchor && l->power && *mode(i) == MANUAL &&
        *power(i) == val && (S->mask & BIT(i)))
        frame[3] = l->power;
    if (cmd == 0xbc && val != 255 && (!allowed(frame[3]) || (S->paused & BIT(i)) ||
        (frame[3] == BOOST && (l->power != BOOST || *mode(i) != MANUAL || !(S->mask & BIT(i))))))
        frame[3] = 255;
    if (cmd == 0xd1 && val == ((l->level + 5u) / 10) * 10) {
        if (l->lamp == FREE)
            frame[3] = l->level;
        else if (l->lamp == PROP) {
            /* RC9 resends a rounded D1 after D3 ON. A brightness command
             * would immediately switch the receiver out of PROP again. */
            frame[2] = 0xd6;
            frame[3] = 1;
        }
    }
}
__attribute__((naked)) void gr_wire(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl format_frame\n pop {r0-r3,r12,lr}\n"
                     "ldr r12,=" STR(K_WIRE_TAIL) "\n bx r12\n .ltorg");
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
    unsigned flash_k = STANDALONE ? S->flash_k[i] : 0;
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
            unsigned current = B(K_LOCAL_ZOOM) & 15;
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
        if ((work & TEMP) && k && !PULSE)
            emit(i, 0xd8, k);
        if ((work & STROBE_CCT) && flash_k && PULSE)
            emit(i, 0xc3, flash_k);
    }
    S->busy = 0;
}
#if STRIP
#define FLUSH "lamp_flush"
#define MOUNT "lamp_mount"
#else
#define FLUSH "flush"
#define MOUNT "mount"
#endif
__attribute__((naked)) void gr_deferred(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl " FLUSH "\n pop {r0-r3,r12,lr}\n"
                     "ldr r12,=" STR(K_TX_TAIL) "\n bx r12\n .ltorg");
}
static void set_mode(unsigned i, unsigned m) {
    if (i >= 5 && m == TTL)
        m = MANUAL;
    if (i == 4) S->e_ttl = m == TTL;
    if (i < 5)
        S->sample[i] = S->stage[i] = 0;
    S->paused &= ~BIT(i);
    if (i <= 4)
        S->routes = 0;
    *mode(i) = m;
    if (i < NATIVE_COUNT) {
        B(K_ENABLED + i) = m != OFF;
        if (m != OFF)
            B(K_ACTIVE_MASK) |= BIT(i + FIRST_ROW);
        else
            B(K_ACTIVE_MASK) &= ~BIT(i + FIRST_ROW);
    }
    SAVE = 1;
}
static void set_power(unsigned i, int n) {
    volatile struct Remote *l = &S->group[i];
    unsigned v = n == BOOST ? BOOST : limit(n, 0, 130);
    unsigned anchor = FN(K_LIMIT, unsigned, void)();
    /* Remote output uses a separate field. Never put a code >100 in a
     * native pulse table, an OEM slider, a preset or the MI shoe path. */
    if (v == BOOST) anchor = 0;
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
    int max = FN(K_LIMIT, int, void)();
    if (!(S->policy & LOW)) return max > 80 ? 80 : max;
    return max == 100 ? 130 : max;
}
static void suspend_group(unsigned i) {
    set_mode(i, OFF);
    S->paused |= BIT(i);
    changed(i, RETIRE);
}
static void enforce_limits(void) {
    for (unsigned i = 0; i < 16; i++)
        if (*mode(i) == MANUAL && !allowed(output(i)))
            suspend_group(i);
}
static void cycle_mode(unsigned i) {
    unsigned m = flash_mode(i);
    unsigned next = m == OFF ? (i < 5 ? TTL : MANUAL) : m == TTL ? MANUAL : OFF;
    unsigned sample = m == TTL ? consume(i) : 0;
    if (m == TTL && !sample && (S->policy & TCM)) {
        if (S->warning != i + 1) {
            S->warning = i + 1;
            return;
        }
        next = OFF;
    }
    S->warning = 0;
    set_mode(i, next);
    if (next == MANUAL) {
        if (sample) set_power(i, sample - 1);
        if (!allowed(output(i))) suspend_group(i);
    }
}
/* A nonnegative tick is already quantized to this control's own steps. */
static void flash_step(unsigned i, int dir, int tick, int fast) {
    unsigned m = flash_mode(i);
    /* A fresh, explicit gesture can choose an in-range value on a
     * suspended group. Toggling a permission alone never rearms it. */
    if (tick >= 0 && m == OFF && (S->paused & BIT(i))) {
        set_mode(i, MANUAL);
        m = MANUAL;
    }
    if (m == TTL) {
        volatile u8 *fec = compensation(i);
        S->stage[i] = S->sample[i] = S->warning = 0;
        *fec = tick >= 0 ? fec_tick(tick) : FN(K_FEC_STEP, u8, int, unsigned)(dir < 0, *fec);
        SAVE = 1;
    } else if (m == MANUAL) {
        int v = output(i), max = remote_max();
        if (tick < 0 && v == BOOST) {
            if (dir < 0) set_power(i, 0);
            return;
        }
        if (tick < 0 && v == 0 && dir > 0 && (S->policy & OD)) {
            set_power(i, BOOST);
            return;
        }
        if (tick >= 0)
            v = B(0x2000005a) ? thirds(max * 3 / 10 - tick) : max - tick;
        else if (fast)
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
static void change(unsigned id, int dir, int tick, int fast) {
    unsigned i = S->index;
    if (i >= 16 || !(S->mask & BIT(i)) || !live())
        return;
    volatile struct Remote *l = &S->group[i];
    unsigned irq = lock();
    if (id < 4) {
        if (dir || tick >= 0)
            flash_step(i, dir, tick, fast);
    } else if (id == MODE_KEY) {
        cycle_mode(i);
    } else if (id <= ZOOM_VALUE + 1) {
        int n = zoom_index(i);
        n = tick >= 0 ? tick : dir ? limit(n + dir, 0, 9) : n ? 0 : 1;
        FN(0x080bcda0, int, unsigned, unsigned)(i, n);
        changed(i, ZOOM);
    } else if (id <= LED_VALUE + 1) {
        unsigned m = l->lamp;
        int v = l->level ? l->level : 10;
        if (tick >= 0 || dir) {
            v = tick >= 0 ? 10 + tick : m == FREE ? limit(v + dir * (fast ? 5 : 1), 10, 100) : v;
            l->lamp = FREE;
        } else if (fast)
            l->lamp = m == PROP ? FREE : PROP;
        else
            l->lamp = m >= FREE ? DARK : (S->follow & BIT(i)) ? PROP : FREE;
        if (l->lamp == PROP)
            S->follow |= BIT(i);
        else if (l->lamp == FREE)
            S->follow &= ~BIT(i);
        l->level = v;
        FN(K_LAMP_SET, int, unsigned, unsigned)(i, l->lamp == DARK ? 0 : (v + 5) / 10);
        changed(i, LAMP);
    } else {
        volatile u8 *temp = PULSE ? &S->flash_k[i] : &l->kelvin;
        int k = *temp, lo = PULSE ? 18 : 28;
        if (tick >= 0)
            k = lo + tick;
        else if (dir)
            k = k ? limit(k + dir * (fast ? 5 : 1), lo, PULSE ? 100 : 60)
                  : PULSE ? 56 : 42;
        *temp = k;
        changed(i, PULSE ? STROBE_CCT : TEMP);
    }
    unlock(irq);
    if (tick >= 0) {
        /* lv_obj_invalidate_area. The list is covered until close_panel. */
        Cell c = cell(DETAIL, id);
        Box rect = {0, c.y, 479, c.y + c.h - 1};
        FN(K_DAMAGE, void, Obj, const Box *)(S->panel, &rect);
    } else
        invalidate(S->panel);
}
static void project(int reveal) {
    unsigned n = FIRST_ROW, mark = 0;
    for (unsigned j = 0; j < 16; j++) {
        Obj row = child(LIST, j + FIRST_ROW);
        if (!row)
            continue;
        int visible = (S->mask & BIT(j)) != 0;
        show(row, visible);
        /* RC9's Zoom painter iterates the same 17 objects, even if
         * hidden. Park unused rows entirely above its clip region. */
        position(row, 0, visible ? (int)n * PITCH : -2 * PITCH);
        if (visible) {
            if (reveal & BIT(j))
                mark = n + 1 - FIRST_ROW;
            n++;
        }
    }
    position(S->footer, 0, n * PITCH);
    show(S->footer, !zooming());
    if (reveal >= 0) {
        int target = mark ? (int)mark - 2 + FIRST_ROW : (int)n - 2;
        focus(mark ? child(LIST, S->index + FIRST_ROW) : S->footer);
        scroll(PITCH * limit(target, 0, n > 2 ? (int)n - 2 : 0));
    }
    invalidate(LIST);
}
static void apply_mask(void) {
    unsigned irq = lock();
    unsigned mask = S->draft, old = S->mask, added = mask & ~old;
    for (unsigned i = 0; i < 16; i++) {
        if (added & BIT(i)) {
            set_mode(i, OFF);
            clear_remote(i);
            S->index = i;
        }
        if ((old & ~mask) & BIT(i)) {
            int lit = S->group[i].lamp >= FREE || FN(K_LAMP_GET, int, unsigned)(i) > 0;
            set_mode(i, OFF);
            clear_remote(i);
            FN(0x080bcda0, int, unsigned, unsigned)(i, 255);
            if (lit) {
                S->group[i].lamp = DARK;
                FN(K_LAMP_SET, int, unsigned, unsigned)(i, 0);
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
    Obj o = FN(K_SURFACE, Obj, Obj, int, int, int, int, int)(parent, 0, 0, y, 480, height);
    if (o) {
        FN(K_SHOW, void, Obj, unsigned)(o, 0x10 | 0x4000 | 0x8000);
        FN(K_HIDE, void, Obj, unsigned)(o, 0x2002);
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
#include "scenes.h"
static void paint_options(void *ctx) {
    static const char *const names[] = {"LOW", "OD", "TCM", "OLD", "P1-4", "BACK"};
    for (unsigned j = 0; j < 6; j++) {
        Cell c = cell(OPTIONS, j);
        int x = c.x + c.w / 2, y = c.y + c.h / 2;
        int on = j < 3 && (S->policy & BIT(j));
        panel_key(ctx, c, j, CARD);
        label(ctx, x, y - (j < 3 ? 22 : 0), LARGE, j == 3 && !S->old_count ? GRAY : WHITE, names[j]);
        if (j < 3)
            label(ctx, x, y + 24, LARGE, on ? ACCENT : DIM, on ? "ON" : "OFF");
    }
}
static void paint_bank(void *ctx) {
    static const char *const actions[] = {"LOAD", "SAVE", "DEL", "BACK"};
    static const char *const status[] = {"", "MEM ERR", "RANGE", "EMPTY", "BUSY", "OK"};
    const volatile struct Scene *p = &BANK->scene[S->slot];
    for (unsigned j = 0; j < 8; j++) {
        Cell c = cell(PRESETS, j);
        int x = c.x + c.w / 2, y = c.y + c.h / 2;
        int confirm = j >= 4 && j == S->confirm;
        panel_key(ctx, c, j, confirm ? RGB(0x88502b) : S->slot == j ? RGB(0x254725) : CARD);
        if (j < 4) {
            char n[] = {'P', '1' + j, 0};
            label(ctx, x, y - 12, LARGE, S->slot == j ? ACCENT : WHITE, n);
            if (S->memory && BANK->scene[j].version == 1)
                box(ctx, x - 19, y + 23, 38, 5, ACCENT, 2);
        } else
            label(ctx, x, y, LARGE, WHITE, confirm ? "OK" : actions[j - 4]);
    }
    if (S->error || !p->version) {
        label(ctx, 240, 190, LARGE, S->error == DONE ? ACCENT : DIM, status[S->error ? S->error : EMPTY]);
        return;
    }
    for (unsigned k = 0; k < 9; k++) {
        unsigned i = tile_index[k];
        if (!(p->mask & BIT(i))) continue;
        int x = 78 + 160 * (k % 3), y = 145 + 42 * (k / 3);
        char text[] = {names[i], 0}, val[14] = "OFF";
        label(ctx, x - 42, y, NORMAL, WHITE, text);
        if (p->group[k].mode == MANUAL && p->group[k].level <= 130) {
            unsigned level = p->group[k].level;
            if (level % 10) {
                val[0] = '-';
                char *s = decimal(val + 1, level / 10);
                *s++ = '.';
                *s++ = '0' + level % 10;
                *s = 0;
            } else {
                val[0] = '1';
                val[1] = '/';
                decimal(val + 2, BIT(level / 10));
            }
        }
        label(ctx, x + 24, y, SMALL, DIM, p->group[k].mode == TTL ? "TTL" :
              p->group[k].mode == MANUAL && p->group[k].level == BOOST ? "OD" : val);
    }
}
static void activate(unsigned id) {
    if (S->view == OPTIONS) {
        if (id < 3) {
            unsigned irq = lock();
            S->policy ^= BIT(id);
            if (id == 2) {
                S->warning = 0;
                forget_meter();
            }
            enforce_limits();
            SAVE = 1;
            unlock(irq);
        } else if (id == 3 && S->old_count) {
            S->view = PICK;
            S->alt = 1;
            S->cursor = NONE;
        } else if (id == 4) {
            open_bank();
            S->view = PRESETS;
            S->cursor = NONE;
        } else if (id == 5) {
            close_panel();
            return;
        }
        invalidate(S->panel);
        return;
    }
    if (S->view == PRESETS) {
        if (id == 7) close_panel();
        else scene_action(id);
        if (S->panel) invalidate(S->panel);
        return;
    }
    if (S->view == PICK) {
        if (id < 9) {
            if (!S->alt || id < S->old_count) {
                S->draft ^= BIT(S->alt ? S->old_tiles[id] : tile_index[id]);
                S->removed = 0;
            }
        } else if (id == 10) {
            if (!S->alt) S->preview ^= 1;
        } else {
            if (id == 11 && !S->removed && (S->mask & ~S->draft)) {
                S->removed = 1;
                invalidate(S->panel);
                return;
            }
            if (id == 11) apply_mask();
            close_panel();
            return;
        }
        invalidate(S->panel);
    } else if (S->view == DETAIL) {
        if (!id) {
            close_panel();
            return;
        }
        if (id == CCT_VALUE) {
            if (!STANDALONE) return;
            S->flash_target ^= 1;
            for (unsigned i = 0; i < 16; i++) S->group[i].jobs &= ~(TEMP | STROBE_CCT);
            invalidate(S->panel);
            return;
        }
        if (id == POWER_VALUE)
            id = MODE_KEY;
        change(id, direction(id), -1, 0);
    }
}
static int distance(int v) {
    return v < 0 ? -v : v;
}
static unsigned hit(unsigned view, int x, int y) {
    for (unsigned j = 0; j < key_count(view); j++) {
        Cell c = cell(view, j);
        if (x >= c.x && x < c.x + c.w && y >= c.y && y < c.y + c.h)
            return j;
    }
    return NONE;
}
/* The tiny gaps next to the tracks, especially the bottom of CCT, can
 * start a drag but must never produce a tap or press an adjacent button. */
static unsigned track_at(int x, int y) {
    unsigned id = y < 104 ? POWER_VALUE : y < 187 ? ZOOM_VALUE : y < 271 ? LED_VALUE : CCT_VALUE;
    Cell c = cell(DETAIL, id);
    return x >= c.x - 6 && x < c.x + c.w + 6 ? id : NONE;
}
static void track(unsigned id, int x) {
    unsigned i = S->index;
    if (i >= 16)
        return;
    Cell c = cell(DETAIL, id);
    int pad = id == POWER_VALUE ? 6 : 15, width = c.w - 2 * pad;
    int steps = id == ZOOM_VALUE ? 9 : id == LED_VALUE ? 90 : PULSE ? 82 : 32;
    if (id == POWER_VALUE) {
        steps = flash_mode(i) == TTL ? 18 : remote_max();
        if (*mode(i) == MANUAL && B(0x2000005a))
            steps = steps * 3 / 10;
    }
    int tick = (limit(x - c.x - pad, 0, width) * steps + width / 2) / width;
    if (S->drag == TRACKING && S->last_tick == tick)
        return;
    S->last_tick = tick;
    S->drag = TRACKING;
    change(id, 0, tick, 0);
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
        else if (S->view == PRESETS)
            paint_bank(e->param);
        else if (S->view == OPTIONS)
            paint_options(e->param);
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
        S->drag = TAP;
        if (S->pressed == NONE && v == DETAIL) {
            S->pressed = track_at(x, y);
            S->drag = NO_TAP;
        }
        S->x = x;
        S->y = y;
        invalidate(e->current);
        return;
    }
    unsigned id = S->pressed;
    if (id == NONE)
        return;
    if (code == LOST) {
        S->pressed = NONE;
        S->drag = TAP;
        invalidate(e->current);
        return;
    }
    int same = hit(v, x, y) == id;
    int is_slider = v == DETAIL && slider(id);
    if (code == PRESSING || code == RELEASE) {
        int dx = distance(x - S->x), dy = distance(y - S->y);
        /* Capture the original row through release. Vertical drift rules
         * out a tap, but cannot cancel a horizontal adjustment. */
        if (is_slider) {
            int threshold = id == POWER_VALUE ? POWER_SLOP : 7;
            if (S->drag != HELD && (S->drag == TRACKING || dx >= threshold))
                track(id, x);
            else if (S->drag == TAP && (dy > 12 || !same))
                S->drag = NO_TAP;
        } else if (dy > 30 || !same)
            S->drag = NO_TAP;
        if (code == RELEASE) {
            S->pressed = NONE;
            if (S->drag != TRACKING)
                invalidate(e->current);
            /* A stationary power press (short or long) commits only here. */
            if (S->drag == TAP && same)
                activate(id);
        }
    } else if (code == LONG && v == DETAIL && id == LED_VALUE && same && S->drag == TAP) {
        S->drag = HELD;
        change(id, 0, -1, 1);
    } else if ((code == LONG || code == REPEAT) && v == DETAIL && direction(id) && same &&
               S->drag != NO_TAP) {
        S->drag = HELD;
        change(id, direction(id), -1, 1);
    }
}
static void open_panel(unsigned view, unsigned i) {
    if (S->view || !live() || zooming() || B(K_TRANSITION))
        return;
    Obj o = surface(SCREEN, 0, 360);
    if (!o)
        return;
    if (!listen(o, panel_event, 0, 0)) {
        destroy(o);
        return;
    }
    /* An opaque LVGL surface skips repainting the native list and status
     * bar behind every frame. A full-screen box in POST is too late. */
    FN(K_BACKGROUND, void, Obj, unsigned, unsigned)(o, view == PICK ? BLACK : PANEL, 0);
    FN(K_OPACITY, void, Obj, unsigned, unsigned)(o, 255, 0);
    S->pressed = S->cursor = NONE;
    S->editing = S->drag = S->opening = S->held = 0;
    S->slider = 0;
    S->draft = S->mask;
    S->removed = S->alt = S->old_count = 0;
    for (unsigned j = 0; j < 16; j++)
        if ((S->mask & ~SUPPORTED) & BIT(j))
            S->old_tiles[S->old_count++] = j;
    if (view == PRESETS) open_bank();
    S->preview = S->mono;
    S->index = i;
    S->panel = o;
    S->view = view;
    edit(0);
    B(K_CURSOR) = 0;
    invalidate(o);
}
/* All RC9 preset shortcuts use this dispatch. The nonzero swipe is
 * disabled in the base implementation. Never enter its eight-slot UI. */
int gr_presets(Obj button, unsigned alternate) {
    (void)button;
    if (!alternate) open_panel(PRESETS, NONE);
    return S->view == PRESETS;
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
    else if (code == SHORT && !S->view) {
        const Pointer *p = e->param == TOUCH ? e->param : 0;
        int x = p ? p->x : 240;
        open_panel(x < 150 ? PRESETS : x > 328 ? OPTIONS : PICK, NONE);
    }
}
static void list_event(Event *e) {
    if (e->current != S->list || e->target != e->current || !live() || zooming())
        return;
    if ((e->code & 127) != POST)
        return;
    for (unsigned i = 0; i < 16; i++) {
        if (!(S->mask & BIT(i)))
            continue;
        Obj row = child(e->current, i + FIRST_ROW);
        if (!row)
            continue;
        int y = (i16)H((u32)row + 22);
        if (y >= 296 || y + 82 <= 42)
            continue;
        if (FIRST_ROW && i == 4 && metered(i)) {
            /* RC9 compact rows only know M and OFF. Draw E's exposure
             * compensation over its OFF placeholder, inside the focus ring. */
            box(e->param, 2, y + 2, 44, 78, RGB(0x505051), 0);
            write_at(e->param, 14, y + 23, K_GROUP_E, RGB(0xcbcbcb), "E");
            box(e->param, 18, y + 62, 14, 4, hue(i, S->mono), 0);
            box(e->param, 46, y + 2, 432, 78, RGB(0x282829), 0);
            sign(e->param, 92, y + 41, 0, WHITE);
            sign(e->param, 432, y + 41, 1, WHITE);
            paint_power(e->param, 251, y + 40, i, 0);
            int on = (H((u32)row + 32) & 2) != 0;
            int span = (18 - (int8_t)S->e_fec) * 432 / 36;
            box(e->param, 46, y + 72, span, 8, on ? RGB(0xffa500) : RGB(0x393939), 0);
            continue;
        }
        /* The native bar bottoms out at 100. Match the single-group scale
         * over the entire range, including both sides of the boundary. */
        if (*mode(i) == MANUAL) {
            int max = remote_max();
            int span = output(i) == BOOST ? 432 : (max - limit(output(i), 0, max)) * 432 / max;
            int on = (H((u32)row + 32) & 2) != 0;
            box(e->param, 46, y + 72, 432, 8, RGB(0x282829), 0);
            box(e->param, 46, y + 72, span, 8, on ? RGB(0xffa500) : RGB(0x393939), 0);
        }
        if (S->mono)
            box(e->param, 18, y + 62, 14, 4, WHITE, 1);
        if ((CHINESE && flash_mode(i) == OFF) || (S->paused & BIT(i)) || S->warning == i + 1 ||
            (S->group[i].power && output(i) > 100 && *mode(i) == MANUAL)) {
            box(e->param, 119, y + 6, 284, 60, RGB(0x282829), 0);
            paint_power(e->param, 251, y + 40, i, 0);
        }
    }
}
__attribute__((used, noinline)) static void mount(void) {
    if (!TX || MULTI || SCENE != 1 || !SCREEN || !LIST || FN(K_COUNT, unsigned, Obj)(LIST) != 16 + FIRST_ROW)
        return;
    init();
    S->owner = SCREEN;
    S->list = LIST;
    S->footer = 0;
    S->panel = 0;
    S->view = LIST_VIEW;
    S->opening = 0;
    S->slider = 0;
    if (FIRST_ROW && S->memo_e) {
        if (S->memo_e <= 101) {
            *mode(4) = MANUAL;
            *power(4) = S->memo_e - 1;
        } else {
            *mode(4) = TTL;
            S->e_ttl = 1;
            S->e_fec = (S->memo_e - 102) * 2 - 18;
        }
        S->memo_e = 0;
    }
    if (FIRST_ROW && *mode(4) == TTL && !S->e_ttl)
        *mode(4) = OFF;
    enforce_limits();
    /* Scrolling or confirming an unrelated group must not retire a legacy row. */
    for (unsigned i = 0; i < 16; i++)
        if (flash_mode(i) != OFF)
            S->mask |= BIT(i);
    Obj o = surface(LIST, (16 + FIRST_ROW) * PITCH, 82);
    if (!o)
        return;
    if (!listen(o, footer_event, 0, 0)) {
        destroy(o);
        return;
    }
    listen(LIST, list_event, POST, 0);
    S->footer = o;
    FN(K_ADD_FOCUS, void, Obj, Obj)(GROUP, o);
    project(-1);
}
__attribute__((naked)) void gr_mount(void) {
    /* RC9 focus restoration reads r4 (the original list). */
    __asm__ volatile("push {r0-r3,r12,lr}\n bl " MOUNT "\n pop {r0-r3,r12,lr}\n"
                     "ldr r12,=0x080bd40d\n bx r12\n .ltorg");
}
Obj gr_list_target(Obj root, int fallback) {
    /* Resolve the list by ownership, independent of the status bar layout. */
    Obj list = LIST;
    if (TX && !MULTI && list && root == SCREEN && PTR((u32)list + 4) == root)
        return list;
    return child(root, fallback);
}
Obj gr_zoom_view(void) {
    if (live())
        show(S->footer, !zooming());
    return FN(K_FOCUSED, Obj, void)();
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
                if ((S->mask & BIT(i)) && row == child(LIST, i + FIRST_ROW))
                    return i;
            return NONE;
        }
        row = parent;
    }
    return NONE;
}
static int extended_step(unsigned i, int dim) {
    if (!(FIRST_ROW && i == 4 && metered(i)) && (i >= 16 || *mode(i) != MANUAL))
        return 0;
    unsigned irq = lock();
    flash_step(i, dim ? -1 : 1, -1, 0);
    unlock(irq);
    invalidate(child(LIST, i + FIRST_ROW));
    return 1;
}
/* Use one relative scale from touch-down to release. VALUE is generated
 * by the native slider only while its own shorter range can still move. */
static void extended_drag(Obj obj, const Pointer *p) {
    unsigned i = S->selected;
    int dx = p->x - S->x;
    if (S->opening != SWIPING &&
        (distance(dx) < POWER_SLOP || distance(p->y - S->y) > distance(dx)))
        return;
    S->opening = SWIPING;
    if (FIRST_ROW && i == 4 && metered(i)) {
        int delta = (distance(dx) * 18 + 215) / 430;
        int value = limit((int8_t)S->start + (dx < 0 ? delta : -delta) * 2, -18, 18);
        if (value != (int8_t)S->e_fec) {
            S->e_fec = value;
            Obj row = PTR((u32)obj + 4);
            focus(row);
            invalidate(row);
        }
        return;
    }
    int ticks = remote_max();
    if (S->step) ticks = ticks * 3 / 10;
    int inc = (distance(dx) * ticks + 215) / 430;
    int start = S->start;
    if (S->step)
        start = (start * 3 + 5) / 10;
    int pos = limit(start + (dx < 0 ? inc : -inc), 0, ticks);
    unsigned value = S->step ? thirds(pos) : pos;
    /* Discard travel past either stop so reversing responds immediately. */
    if ((pos == 0 && dx > 0) || (pos == ticks && dx < 0)) {
        S->x = p->x;
        S->start = value;
    }
    if (value != output(i)) {
        unsigned irq = lock();
        set_power(i, value);
        unlock(irq);
        Obj row = PTR((u32)obj + 4);
        focus(row);
        invalidate(row);
    }
}
int gr_event(Obj obj, unsigned event, void *param) {
    if (event == VALUE && obj && obj == S->slider && S->opening && !S->view && live() && !zooming() &&
        !B(K_TRANSITION))
        return 1;
    if (event <= RELEASE && param && param == TOUCH && obj && live() && !zooming() && !B(K_TRANSITION)) {
        if (S->view && obj == S->panel)
            return FN(K_DISPATCH, int, Obj, unsigned, void *)(obj, event, param);
        if (!S->view && obj != S->footer) {
            const Pointer *p = param;
            if (event == PRESSED) {
                S->opening = 0;
                S->slider = 0;
                if (p->x >= 114 && p->x < 410 && p->y >= 42 && p->y < 296) {
                    unsigned i = row_of(obj);
                    int slider = W((u32)obj) == K_SLIDER_CLASS;
                    /* Except on C, the first row is the local flash. Keep its native power
                     * and mode handlers, but guard against long drags too. */
                    if (i < 16 || (FIRST_ROW && slider && PTR((u32)obj + 4) == child(LIST, 0))) {
                        S->x = p->x;
                        S->y = p->y;
                        S->selected = i;
                        S->opening = OPEN_PENDING;
                        int e_ttl = FIRST_ROW && i == 4 && metered(i);
                        if (slider && i < 16 && (e_ttl || *mode(i) == MANUAL)) {
                            S->slider = obj;
                            S->start = e_ttl ? S->e_fec : output(i) == BOOST ? 0 : output(i);
                            S->step = B(0x2000005a);
                        }
                    }
                }
            } else if (S->opening) {
                unsigned i = S->selected;
                if (event == LOST || distance(p->x - S->x) >= POWER_SLOP ||
                    distance(p->y - S->y) > 7) {
                    if (S->opening != SWIPING)
                        S->opening = MOVED;
                }
                if ((event == PRESSING || event == RELEASE) && obj == S->slider)
                    extended_drag(obj, p);
                if (event == LONG || event == REPEAT) {
                    /* Consume native repeats on A-C and the local row, even
                     * after movement. Never send OFF while a finger is down. */
                    if (event == LONG && S->opening == OPEN_PENDING)
                        S->opening = LONG_PENDING;
                    if (event == REPEAT && S->opening == LONG_PENDING)
                        S->opening = ARMED;
                    return 1;
                }
                if (event == LOST || event == RELEASE) {
                    S->slider = 0;
                    if (event == LOST)
                        S->opening = IDLE;
                    else if (S->opening == ARMED) {
                        S->opening = MOVED;
                        if (FIRST_ROW && i == NONE && PTR((u32)obj + 4) == child(LIST, 0)) {
                            FN(K_EVENT, int, Obj, unsigned, void *)(obj, LONG, param);
                            FN(K_EVENT, int, Obj, unsigned, void *)(obj, REPEAT, param);
                        } else if (i < 16 && row_of(obj) == i) {
                            unsigned irq = lock();
                            cycle_mode(i);
                            unlock(irq);
                            Obj row = child(LIST, i + FIRST_ROW);
                            focus(row);
                            invalidate(row);
                        }
                    }
                }
                if (event == SHORT) {
                    int open = S->opening == OPEN_PENDING && row_of(obj) == i;
                    S->opening = IDLE;
                    if (open && i < 16) {
                        focus(child(LIST, i + FIRST_ROW));
                        open_panel(DETAIL, i);
                    }
                    if (!open || i < 16)
                        return 1;
                }
                if (event == CLICK)
                    S->opening = IDLE;
            } else if ((event == SHORT || event == LONG || event == REPEAT) &&
                       ((p->x >= 46 && p->x < 114) || (p->x >= 410 && p->x < 456))) {
                unsigned i = row_of(obj);
                if (i < 16) {
                    Obj row = child(LIST, i + FIRST_ROW);
                    int dy = p->y - (i16)H((u32)row + 22);
                    if (dy >= 13 && dy < 70 && extended_step(i, p->x < 114)) {
                        focus(row);
                        return 1;
                    }
                }
            }
        }
    }
    return FN(K_EVENT, int, Obj, unsigned, void *)(obj, event, param);
}
int gr_step(unsigned dim) {
    if (live() && !zooming()) {
        if (S->view)
            return 1;
        if (GROUP) {
            Obj o = FN(K_FOCUS_OBJ, Obj, Obj)(GROUP);
            if (o == S->footer)
                return 1;
            if (o && ((H((u32)o + 32) & 9) || FN(K_EDITING, int, Obj)(GROUP)) &&
                extended_step(row_of(o), dim))
                return 1;
        }
    }
    return FN(K_NORMAL_STEP, int, unsigned)(dim);
}
void gr_encoder(Obj driver, u8 *data) {
    int queued = (i16)W(0x20000028);
    FN(K_ENCODER, void, Obj, u8 *)(driver, data);
    if (!S->view || !live())
        return;
    int delta = *(i16 *)(data + 12), down = data[14];
    /* LVGL normally spends the first detent restoring keyboard focus
     * after a tap. The panel is already focused, so use that detent. */
    if (!delta && queued && !(B(0x20000031) & 8) && !(B(0x20000036) & 2) && B(K_BLOCKED) != 1)
        delta = queued;
    *(i16 *)(data + 12) = 0;
    data[14] = 0;
    if (delta) {
        int id = S->cursor, n = key_count(S->view);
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
            S->cursor = S->view == DETAIL ? 2 : 0;
            S->editing = S->view == DETAIL;
            invalidate(S->panel);
        } else if (S->view == DETAIL && slider(id)) {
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
    if (!S->owner && SCENE == 1 && TX && !MULTI && SCREEN && LIST && !B(K_TRANSITION) &&
        PTR((u32)LIST + 4) == SCREEN)
        mount();
    if (!TX || MULTI) forget_meter();
    else if (S->policy & TCM) {
        for (unsigned i = 0; i < 5; i++)
            if (S->sample[i] && (!metered(i) || S->sample_fec[i] != *compensation(i) ||
                (S->source[i] & 2) != TX_LINEAR ||
                ((SHOT == 10 || SHOT == 26) && S->source[i] != context())))
                S->sample[i] = 0;
    }
    if (!live())
        return;
    if (S->identity != identity())
        init();
    if (*mode(4) != TTL)
        S->e_ttl = 0;
    enforce_limits();
    if (S->view && B(0x1000fe82) == 1) {
        B(0x1000fe82) = 0;
        close_panel();
    }
    unsigned mask = S->mask;
    for (unsigned i = 0; i < 16; i++) {
        volatile struct Remote *l = &S->group[i];
        if (l->power && *power(i) != l->anchor)
            l->power = 0;
        if (flash_mode(i) != OFF)
            mask |= BIT(i);
    }
    if (mask != S->mask) {
        S->mask = mask;
        project(-1);
    }
}
__attribute__((naked)) void gr_menu(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl foreground\n pop {r0-r3,r12,lr}\n"
                     "ldr r12,=" STR(K_MENU_TAIL) "\n bx r12\n .ltorg");
}

#if STRIP
#include "lamps.h"
#endif
