/* X3 Pro S V1.11, Screen1_1View. Reuse the two sliding single-group
 * containers, the native power panel, status bar, overlay and group switch.
 * Only the content of the lower card and its input handling are replaced. */
#include <stdint.h>
#include <stddef.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
typedef u8 *View;
typedef struct { s16 x, y, w, h; } Rect;
typedef struct {
    u32 *vtable;
    Rect bounds;
    u32 reserved[2];
    void *parent;
    void *next;
    u32 drawing[2];
    u8 touch, visible, alpha, padding;
    u32 color;
} Box;

_Static_assert(sizeof(Box) == 44 && offsetof(Box, visible) == 0x25, "TouchGFX Box ABI");

#define B(addr) (*(volatile u8 *)(addr))
#define H(addr) (*(volatile u16 *)(addr))
#define P(addr) (*(void **)(addr))
#define FN(addr, result, ...) ((result (*)(__VA_ARGS__))((uintptr_t)(addr) | 1u))
#define GROUP(i) ((volatile u8 *)(0x20001644u + (i) * 10u))
#define PAGE B(0x20000087)
#define FOCUS B(0x20000fae)
#define MASTER B(0x200010d8)
#define FLASH_LED B(0x2000174f)
#define ENGLISH B(0x2000174d)
#define DIAL_EDIT B(0x20000fb8)
#define DIAL_IDX B(0x20000fb9)
#define LOCKED B(0x2000113a)
#define CURRENT_CARD 0x153db
#define DRAG_STATE 0x153dc
#define ZOOM_TABLE ((const u8 *)0x080b9684)

enum { WIDTH = 460, HEIGHT = 260, LEFT = 12, TOP = 339, KEY = 80, GAP = 7 };
enum { NONE, ZOOM, LAMP, TEMP, FLASH };
enum { MINUS, VALUE, PLUS, MODE };
enum { TAP, SLIDE, HELD, VERTICAL, CANCEL };
enum { FIRST = 0x7e08, PREVIEW = 0x9b78 };
enum { INK = 0xffffffff, MUTED = 0xffb7b7b7, FAINT = 0xff888888, GREEN = 0xff00ff00 };

typedef struct {
    Box box;
    u8 index;
    u8 display[10];
} Panel;

typedef struct {
    s16 x, y, origin;
    u8 row, key, index, gesture, ticks, extra;
} Touch;

typedef struct {
    View view;
    u32 box_methods[24];
    Panel panels[2];
    Touch touch;
    volatile u8 dial_temp, dial_group;
    u8 dial_row, editing, master, extra;
    u8 manual_zoom[16];
} State;

/* Independent of the LED timeline, presets and TTL telemetry. No settings
 * storage or persistent state is added. Reset before each screen setup. */
#define S ((State *)0x20183000)
_Static_assert(sizeof(State) <= 0x100, "UI storage limit");

static int min(int a, int b) { return a < b ? a : b; }
static int max(int a, int b) { return a > b ? a : b; }
static int clamp(int x, int a, int b) { return min(max(x, a), b); }
static int distance(int n) { return n < 0 ? -n : n; }
static int is_on(const volatile u8 *g) { return (g[3] & 0xc0) == 0xc0; }
static int has_mode(unsigned i) {
    return !B(0x200010d6) && i < 5 && (!B(0x20000e8e) || i < 3);
}

static int zoom_index(const volatile u8 *g) {
    if (g[7]) return 0;
    for (int k = 1; k <= 9; k++)
        if (ZOOM_TABLE[k] == g[6]) return k;
    return 0;
}

/* Read the native limits. The optional extended CCT engine changes these
 * immediates in the same build, independently for the two radio fields. */
static int low(int row) {
    if (row == LAMP) return 10;
    if (row == ZOOM) return 0;
    return row == TEMP ? B(0x0807dc7e) : B(0x08085304);
}
static int high(int row) {
    if (row == LAMP) return 100;
    if (row == ZOOM) return 9;
    return row == TEMP ? B(0x0807dcc6) + 1 : B(0x080842da);
}
static int value(int row, const volatile u8 *g) {
    if (row == ZOOM) return zoom_index(g);
    if (row == LAMP) return clamp(g[4] & 127, 10, 100);
    int k = g[row == FLASH ? 9 : 8];
    return k < low(row) || k > high(row) ? (row == FLASH ? 56 : 42) : k;
}

/* Same write paths as the two native input sources. Touch goes through the
 * presenter (including its model cache). The encoder runs outside the view
 * callback and only edits group bytes, picked up by the native Model::tick. */
static void set(View v, unsigned i, unsigned field, u8 n) {
    if (GROUP(i)[field] == n) return;
    if (v)
        FN(0x0808237c, void, void *, unsigned, unsigned, unsigned)(P(v + 60), i, field, n);
    else
        GROUP(i)[field] = n;
}

static void adjust(View v, unsigned i, int row, int target) {
    if (i >= 16 || !is_on(GROUP(i))) return;
    if ((row == LAMP || row == TEMP) && !MASTER) return;
    target = clamp(target, low(row), high(row));
    switch (row) {
    case ZOOM:
        /* In AUTO, the camera can update field 6 independently. Remember
         * the last manual position without changing the AUTO flag format. */
        if (target) {
            S->manual_zoom[i] = target;
            set(v, i, 6, ZOOM_TABLE[target]);
        } else if (zoom_index(GROUP(i))) {
            S->manual_zoom[i] = zoom_index(GROUP(i));
        }
        set(v, i, 7, !target);
        break;
    case LAMP:
        set(v, i, 5, 0);
        set(v, i, 4, 128 | target);
        break;
    case TEMP: set(v, i, 8, target); break;
    case FLASH: if (FLASH_LED) set(v, i, 9, target); break;
    }
}

static void action(View v, const Touch *t, int hold) {
    unsigned i = t->index;
    const volatile u8 *g = GROUP(i);
    int row = t->row;
    if (i >= 16 || !is_on(g)) return;
    if ((row == LAMP || row == TEMP) && !MASTER) {
        /* Explicit master switch. Do not touch the stored level, mode or
         * temperature of any group, or open the old confirmation screen. */
        if (row == LAMP && t->key == VALUE && !hold)
            FN(0x080823b0, void, void *, unsigned, unsigned)(P(v + 60), 8, 1);
        return;
    }
    if (t->key == VALUE) {
        if (row == ZOOM) {
            int prev = 1;
            for (int k = 1; k <= 9; k++)
                if (g[6] == ZOOM_TABLE[k]) prev = k;
            if (S->manual_zoom[i]) prev = S->manual_zoom[i];
            adjust(v, i, row, zoom_index(g) ? 0 : prev);
        } else if (row == LAMP) {
            int enabled = g[4] & 128;
            if (hold) {
                if (g[0] != 0) return; /* PROP requires manual power. */
                set(v, i, 5, !g[5]);
                enabled = 128;
            } else {
                if (g[0] == 1 && !enabled) set(v, i, 5, 0);
                enabled ^= 128;
            }
            set(v, i, 4, enabled | value(LAMP, g));
        }
    } else if (t->key == PLUS || t->key == MINUS) {
        int inc = hold && row != ZOOM ? 5 : 1;
        adjust(v, i, row, value(row, g) + (t->key == PLUS ? inc : -inc));
    }
}

static int row_top(int row, int extra) {
    if (extra) return row == FLASH ? 0 : row * 67;
    return (row - 1) * 89;
}
static int row_height(int extra) { return extra ? 59 : 82; }
static int center_left(int row) { return (row == ZOOM ? 2 : 1) * (KEY + GAP); }
static int center_width(int row) { return WIDTH - KEY - GAP - center_left(row); }
static int span(int row) { return center_width(row) - 36; }
static Rect cell(int row, int key, int extra) {
    int x = 0, w = KEY;
    if (key == MINUS) x = center_left(row) - KEY - GAP;
    if (key == PLUS) x = WIDTH - KEY;
    if (key == VALUE) { x = center_left(row); w = center_width(row); }
    return (Rect){x, row_top(row, extra), w, row_height(extra)};
}

/* TouchGFX passes a local damage rectangle to each widget. Translate through
 * the live parent chain so a partly visible group also clips during a swipe. */
typedef struct {
    int x, y, l, t, r, b;
    u16 *pixels;
    void *hal, *lcd;
    u32 *fonts;
} Canvas;

#define RGB565(c) (u16)((((c) >> 8) & 0xf800) | (((c) >> 5) & 0x07e0) | (((c) >> 3) & 31))
static u16 mix(u16 a, u16 b, unsigned t) {
    u32 x = (a | ((u32)a << 16)) & 0x07e0f81f;
    u32 y = (b | ((u32)b << 16)) & 0x07e0f81f;
    u32 z = (x + (((y - x) * t) >> 5)) & 0x07e0f81f;
    return z | (z >> 16);
}

static void fill(Canvas *c, int x, int y, int w, int h, int radius, u16 color) {
    int x1 = max(x, c->l), x2 = min(x + w, c->r);
    int y1 = max(y, c->t), y2 = min(y + h, c->b);
    if (x1 >= x2) return;
    for (int j = y1; j < y2; j++) {
        u16 *line = c->pixels + (j + c->y) * 480 + c->x + x1;
        int dy = radius - min(j - y, y + h - j - 1);
        if (dy <= 0) {
            for (int k = x1; k < x2; k++) *line++ = color;
            continue;
        }
        for (int k = x1; k < x2; k++, line++) {
            int dx = radius - min(k - x, x + w - k - 1);
            if (dx > 0) {
                int d = radius * radius - (dx * dx - dx + dy * dy - dy);
                if (d < -radius) continue;
                if (d < radius) {
                    *line = mix(*line, color, (d + radius) * 16 / radius);
                    continue;
                }
            }
            *line = color;
        }
    }
}

static void pill(Canvas *c, Rect r, int inset, u32 color) {
    fill(c, r.x + inset, r.y + inset, r.w - 2 * inset, r.h - 2 * inset,
         14 - inset, RGB565(color));
}

static void rail(Canvas *c, int row, Rect r, int v, int lit) {
    int length = span(row), x = r.x + 18, y = r.y + r.h - (r.h > 60 ? 18 : 12);
    int progress = (v - low(row)) * length / (high(row) - low(row));
    u16 track = RGB565(lit ? 0xff505050u : 0xff383838u);
    fill(c, x - 3, y - 3, length + 6, 6, 3, track);
    if (!lit) return;
    if (row == LAMP) {
        fill(c, x - 3, y - 3, progress + 6, 6, 3, 0xffff);
    } else {
        for (int k = max(0, c->l - x); k <= min(length, c->r - x - 1); k++) {
            int f = k * 64 / length;
            u16 shade = f < 32 ? mix(RGB565(0xffff951eu), 0xffff, f)
                               : mix(0xffff, RGB565(0xff53b4ffu), f - 32);
            fill(c, x + k, y - 3, 1, 6, 0, shade);
        }
    }
    int d = r.h > 60 ? 10 : 8;
    fill(c, x + progress - d, y - d, 2*d, 2*d, d, 0x1082);
    d -= 2;
    fill(c, x + progress - d, y - d, 2*d, 2*d, d, 0xffff);
}

/* Native LCD text visuals, including the font generated for this image.
 * Absolute text bounds, relative damage, UTF-16 and centered alignment. */
typedef struct {
    u32 font;
    u8 align, direction, rotation, wrap;
    u32 color;
    s16 spacing;
    u8 alpha, indent, flags, pad[3];
} TextStyle;

static void label(Canvas *c, int cx, int cy, int width, unsigned font, u32 color, const u16 *text) {
    u32 f = c->fonts[font];
    int height = H(f + 4) + 4;
    int x = cx - width / 2, y = cy - height / 2;
    int left = max(c->l, x), top = max(c->t, y);
    int w = min(c->r, x + width) - left, h = min(c->b, y + height) - top;
    if (w <= 0 || h <= 0) return;
    Rect dst = {c->x + x, c->y + y, width, height};
    Rect clip = {left - x, top - y, w, h};
    TextStyle style = {.font = f, .align = 1, .alpha = 255, .color = color};
    FN(0x08075f78, void, void *, Rect, const Rect *, const TextStyle *, const u16 *, ...)
        (c->lcd, dst, &clip, &style, text, 0, 0);
}

static u16 *number(u16 *buffer, unsigned n, const u16 *unit) {
    u16 *end = buffer + 6, *at = end;
    do {
        *--at = '0' + n % 10;
        n /= 10;
    } while (n);
    while ((*end++ = *unit++)) {}
    return at;
}

static int dial_row(int extra) {
    int key = DIAL_IDX;
    if (key < 3) return NONE;
    if (key == 3 && extra) return FLASH;
    key -= extra;
    if (key == 3) return -1; /* mode */
    if (key == 4) return ZOOM;
    if (key == 5) return MASTER && S->dial_temp && FOCUS == S->dial_group ? TEMP : LAMP;
    return NONE;
}

static void draw_row(Canvas *c, Panel *panel, int row, int extra, int graphics) {
    Rect r = cell(row, VALUE, extra);
    if (r.y >= c->b || r.y + r.h <= c->t) return;
    const volatile u8 *g = GROUP(panel->index);
    int allowed = MASTER || row == ZOOM || row == FLASH;
    int main = panel == S->panels;
    int selected = main ? dial_row(extra) : NONE;
    Touch *t = &S->touch;
    int pressed = main && t->row == row && t->gesture != CANCEL && t->gesture != VERTICAL;
    int x = r.x + r.w / 2, y = r.y + r.h / 2;
    int v = value(row, g);
    int active = allowed && (row != LAMP || ((g[4] & 128) && !g[5]));
    if (graphics) {
        for (int key = MINUS; key <= (row == ZOOM ? MODE : PLUS); key++) {
            Rect k = cell(row, key, extra);
            int focus = key == MODE ? selected == -1 : key == VALUE && selected == row;
            int enabled = allowed || (row == LAMP && key == VALUE);
            u32 bg = pressed && t->key == key && enabled ? 0xff454545 : 0xff212121;
            if (focus) pill(c, k, 0, DIAL_EDIT ? 0xff78d3ff : INK);
            pill(c, k, focus ? 3 : 0, bg);
            if (key == PLUS || key == MINUS) {
                int cx = k.x + k.w / 2;
                u16 fg = allowed ? 0xffff : RGB565(0xff636363u);
                fill(c, cx - 17, y - 3, 34, 6, 3, fg);
                if (key == PLUS) fill(c, cx - 3, y - 17, 6, 34, 3, fg);
            }
        }
        if (row != ZOOM && (row != LAMP || allowed)) rail(c, row, r, v, active);
        return;
    }
    u16 buf[12];
    if (row == ZOOM) {
        int ttl = g[0] == 1;
        label(c, KEY / 2, y + 1, KEY, ttl ? 13 : 1,
              ttl ? GREEN : has_mode(panel->index) ? INK : MUTED, ttl ? u"TTL" : u"M");
        int local = !v && !ENGLISH;
        const u16 *text = v ? number(buf, ZOOM_TABLE[v], extra ? u"mm" : u" mm") : local ? u"自动" : u"AUTO";
        if (extra) {
            label(c, x - 60, y + 1, 74, 24, MUTED, u"ZOOM");
            label(c, x + 34, y + 1, 126, local ? 37 : 27, INK, text);
        } else {
            label(c, x, y - 18, 110, 46, MUTED, u"ZOOM");
            label(c, x, y + 15, r.w - 10, local ? 37 : 25, INK, text);
        }
    } else if (row == LAMP && !MASTER) {
        label(c, x, y + 1, r.w - 8, ENGLISH ? 27 : 37, INK,
              ENGLISH ? u"Master LED ON" : u"打开总造型灯");
    } else {
        const u16 *name = row == LAMP ? u"LED" : row == TEMP ? u"CCT" : u"FLASH";
        int yy = y - (extra ? 5 : 7);
        label(c, r.x + (row == FLASH ? 50 : 41), yy, row == FLASH ? 92 : 76, 46, MUTED, name);
        int off = row == LAMP && !(g[4] & 128);
        int follow = row == LAMP && !off && g[5];
        const u16 *text = row != LAMP ? number(buf, v * 100, u" K")
                          : off ? (ENGLISH ? u"OFF" : u"关闭")
                          : follow ? u"PROP" : number(buf, v, u"%");
        int font = off && !ENGLISH ? 37 : extra ? 22 : 25;
        label(c, x + (row == FLASH ? 32 : row == TEMP ? 16 : 0), yy,
              r.w - 85, font, allowed ? INK : FAINT, text);
    }
}

static void draw(Panel *p, const Rect *dirty) {
    if (p->index >= 16) return;
    Rect origin = {0};
    FN(0x0809c73c, void, Box *, Rect *)(&p->box, &origin);
    Canvas c = {
        .x = origin.x, .y = origin.y,
        .l = max(dirty->x, -origin.x), .t = max(dirty->y, -origin.y),
        .r = min(dirty->x + dirty->w, 480 - origin.x),
        .b = min(dirty->y + dirty->h, 640 - origin.y),
        .hal = P(0x20019488), .fonts = P(0x200194e8)
    };
    if (c.l >= c.r || c.t >= c.b) return;
    u32 *vt = P(c.hal);
    c.lcd = P((u8 *)c.hal + 8);
    c.pixels = FN(vt[10], u16 *, void *)(c.hal);
    int extra = FLASH_LED != 0;
    if (c.pixels) {
        fill(&c, 0, 0, WIDTH, HEIGHT, 0, RGB565(0xff121212u));
        for (int row = ZOOM; row <= TEMP + extra; row++) draw_row(&c, p, row, extra, 1);
    }
    /* drawString acquires the framebuffer itself. Never nest HAL locks. */
    FN(vt[11], void, void *)(c.hal);
    for (int row = ZOOM; row <= TEMP + extra; row++) draw_row(&c, p, row, extra, 0);
}

static void invalidate(Panel *p, int row) {
    int extra = FLASH_LED != 0;
    Rect damage = {0, row ? row_top(row, extra) : 0, WIDTH, row ? row_height(extra) : HEIGHT};
    FN(0x0809c7a4, void, Box *, Rect *)(&p->box, &damage);
}

static void align_fraction(View v, int alternate) {
    View power = v + (alternate ? 0x9544 : 0x77d4);
    /* The extended-power formatter chose the small wildcard for a four
     * digit denominator. Keep its value, use the larger numeric wildcard
     * and align the prefix and tenths on the same baseline. Decimal power
     * has no prefix. The native formatter restores the other layouts. */
    if (H(power + 0x284) != 463 || !power[0x235]) return;
    int tenths = power[0x2c9];
    H(power + 0x284) = 497;
    H(power + 0x214) = tenths ? 48 : 107;
    H(power + 0x25c) = tenths ? 114 : 173;
    H(power + 0x25e) = 33;
    if (tenths) {
        H(power + 0x2f4) = 305;
        H(power + 0x2a8) = 335;
    }
    FN(0x0809c700, void, View)(power);
}

static void mount(View v, unsigned alternate, unsigned index) {
    Panel *p = S->panels + alternate;
    Box *parent = (Box *)(v + (alternate ? PREVIEW : FIRST));
    Box *flash = (Box *)(v + (alternate ? 0x9178 : 0x7408));
    /* The native group refresh positions a separate flash LED card when
     * enabled. Use a fourth row for it within the same 260 px instead. */
    flash->visible = 0;
    parent->bounds = (Rect){LEFT, TOP, WIDTH, HEIGHT};
    P((u8 *)parent + 40) = p;
    p->index = index;
    align_fraction(v, alternate);
    invalidate(p, NONE);
}

void ui_group(View v, unsigned alternate, unsigned index) {
    FN(0x08085d14, void, View, unsigned, unsigned)(v, alternate, index);
    if (S->view == v && index < 16) mount(v, alternate != 0, index);
}

void ui_setup(View v) {
    for (unsigned n = 0; n < sizeof(State); n++) ((u8 *)S)[n] = 0;
    S->view = v;
    /* Copy the Box methods at run time. Only draw differs, retaining native
     * damage, opacity, hit testing and clipping for both slide directions. */
    Box *base = (Box *)(v + 0x6c);
    for (unsigned j = 0; j < 24; j++) S->box_methods[j] = base->vtable[j];
    S->box_methods[2] = (u32)draw;
    for (int j = 0; j < 2; j++) {
        Panel *p = S->panels + j;
        p->index = 255;
        p->box = (Box){.vtable = S->box_methods, .bounds = {0, 0, WIDTH, HEIGHT},
                       .parent = v + (j ? PREVIEW : FIRST), .visible = 1, .alpha = 255};
    }
    FN(0x0808472c, void, View)(v);
}


/* Aggregate initialization with -nostdlib. */
void *memset(void *p, int n, size_t size) {
    u8 *b = p;
    while (size--) *b++ = n;
    return p;
}


static int group_active(View v) {
    return v == S->view && !PAGE && !LOCKED && FOCUS - 1u < 16
        && FOCUS == S->panels[0].index + 1 && !H(0x20000faa)
        && !H(v + 0x7394) && !H(v + 0x7396) && !v[0x153eb]
        && !v[0xb1f5] && (s16)H(v + 0x1119a) <= -640;
}

static int same_touch(View v, const Touch *t) {
    return group_active(v) && t->index + 1 == FOCUS && is_on(GROUP(t->index))
        && t->extra == !!FLASH_LED;
}

static int hit(int x, int y, int extra, Touch *t) {
    x -= LEFT;
    y -= TOP;
    if (x < 0 || x >= WIDTH || y < 0 || y >= HEIGHT) return 0;
    for (int row = ZOOM; row <= TEMP + extra; row++) {
        if (y < row_top(row, extra) || y >= row_top(row, extra) + row_height(extra)) continue;
        for (int k = MINUS; k <= (row == ZOOM ? MODE : PLUS); k++) {
            Rect r = cell(row, k, extra);
            if (x >= r.x && x < r.x + r.w) {
                t->row = row;
                t->key = k;
                return 1;
            }
        }
    }
    return 0;
}

static int pointer(const u8 *event, int offset) {
    return *(const s16 *)(event + offset);
}

void ui_click(View v, const u8 *event) {
    const int kind = event[4], x = pointer(event, 6), y = pointer(event, 8);
    Touch *t = &S->touch;
    if (!kind) {
        /* The native press sets the hit card, touch anchor and parent drag
         * target. Its release alone performs the old page navigation. */
        FN(0x08084ebc, void, View, const u8 *)(v, event);
        if (t->row) invalidate(S->panels, t->row);
        *t = (Touch){.x = x, .y = y, .index = FOCUS - 1, .extra = !!FLASH_LED};
        if (v[CURRENT_CARD] != 0x12 || !group_active(v) || !is_on(GROUP(t->index))) return;
        if (!hit(x, y, t->extra, t)) return;
        int row = t->row, n = value(row, GROUP(t->index)) - low(row);
        t->origin = n * span(row) / (high(row) - low(row));
        invalidate(S->panels, row);
        return;
    }

    int mode_tap = 0;
    if (t->row) {
        Touch end;
        if (kind == 1 && t->gesture == TAP && same_touch(v, t)
            && distance(x - t->x) < 14 && distance(y - t->y) < 14
            && hit(x, y, t->extra, &end) && t->key == end.key && t->row == end.row) {
            /* Keep all native M/TTL capability checks and PROP handling. */
            mode_tap = t->key == MODE;
            if (!mode_tap) action(v, t, 0);
        }
        invalidate(S->panels, t->row);
        t->row = NONE;
    }
    /* Swipes, releases in gaps and disabled groups must never fall through
     * to the old card's zoom or modeling-light destinations. */
    if (v[CURRENT_CARD] == 0x12 && !mode_tap) v[CURRENT_CARD] = 0;
    FN(0x08084ebc, void, View, const u8 *)(v, event);
    if (kind != 1) {
        v[CURRENT_CARD] = v[DRAG_STATE] = v[CURRENT_CARD - 1] = 0;
    }
}

void ui_drag(View v, const u8 *event) {
    Touch *t = &S->touch;
    int x = pointer(event, 10), y = pointer(event, 12);
    int dx = x - t->x, dy = y - t->y;
    if (!t->row || t->gesture == VERTICAL) {
        FN(0x08083e8c, void, View, const u8 *)(v, event);
        return;
    }
    if (t->gesture == HELD || t->gesture == CANCEL) return;
    if (!same_touch(v, t)) {
        t->gesture = CANCEL;
        return;
    }
    if (t->gesture == TAP) {
        if (distance(dy) >= 8 && distance(dy) >= distance(dx)) {
            /* Keep the original up/down group switch, including its
             * animation. Do not let a later diagonal turn become a tap. */
            t->gesture = VERTICAL;
            v[DRAG_STATE] = 2;
            invalidate(S->panels, t->row);
            FN(0x08083e8c, void, View, const u8 *)(v, event);
            return;
        }
        if (distance(dx) < 4 || distance(dx) <= distance(dy)) return;
        if (t->key != VALUE) {
            if (distance(dx) >= 12) {
                t->gesture = CANCEL;
                invalidate(S->panels, t->row);
            }
            return;
        }
        t->gesture = SLIDE;
        v[DRAG_STATE] = 1;
    }
    int row = t->row, length = span(row);
    int pos = clamp(t->origin + dx, 0, length);
    if (pos != t->origin + dx) {
        /* No dead travel after overshooting an endpoint. */
        t->x = x;
        t->origin = pos;
    }
    int n = low(row) + (pos * (high(row) - low(row)) + length / 2) / length;
    if (value(row, GROUP(t->index)) != n) {
        adjust(v, t->index, row, n);
        invalidate(S->panels, row);
    }
}

/* Keep the native encoder cursor in its original range. The last stop
 * represents either brightness or temperature. The separate flash-LED
 * stop, when present, still precedes the mode button. */
__attribute__((used)) static int dial(int dir) {
    int extra = !!FLASH_LED;
    int row = dial_row(extra);
    unsigned i = FOCUS - 1u;
    if (i >= 16 || !is_on(GROUP(i))) return 0;
    if (H(0x20000faa) || H(0x20001072) || LOCKED || PAGE) return 0;
    if (dir > 0 && !DIAL_EDIT && (DIAL_IDX == 2 + extra || row == -1)) {
        /* Some native group layouts skip a different cursor index. Always
         * leave zoom reachable and skip M/TTL only when it is fixed. */
        DIAL_IDX = (has_mode(i) && row != -1 ? 3 : 4) + extra;
        return 1;
    }
    if (row < ZOOM || row == FLASH) return 0;
    if (!dir) {
        if (row == LAMP && !MASTER) {
            MASTER = 1;
            DIAL_EDIT = 0;
            return 1;
        }
        DIAL_EDIT = !DIAL_EDIT;
        return 1;
    }
    if (DIAL_EDIT) {
        /* Advancing the list cursor lowers values on the native power,
         * modeling-light and flash temperature controls. */
        dir = -dir;
        int val = value(row, GROUP(i));
        if (row == LAMP && MASTER && (GROUP(i)[4] & 128) && dir < 0 && val == 10) {
            set(0, i, 4, 10);
        } else {
            if (row == LAMP && !(GROUP(i)[4] & 128)) {
                if (dir < 0) return 1;
                dir = 0;
            }
            adjust(0, i, row, val + dir);
        }
        return 1;
    }
    if ((row == LAMP && dir > 0) || row == TEMP) {
        S->dial_temp = dir > 0 && MASTER;
        S->dial_group = FOCUS;
        return 1;
    }
    S->dial_temp = 0;
    if (row == LAMP && dir < 0) {
        DIAL_IDX = 4 + extra;
        return 1;
    }
    if (row == ZOOM && dir < 0) {
        DIAL_IDX = (has_mode(i) ? 3 : 2) + extra;
        return 1;
    }
    return 0;
}

__attribute__((used)) static View poll(View v) {
    Touch *t = &S->touch;
    if (v != S->view) return v;
    if (!group_active(v)) {
        if (t->row && t->gesture != VERTICAL) t->gesture = CANCEL;
        S->dial_temp = 0;
        return v;
    }
    Panel *p = S->panels;
    align_fraction(v, 0);
    if (t->row && (t->gesture == TAP || t->gesture == HELD) && same_touch(v, t)
        && (t->row != LAMP || MASTER)
        && (t->key == MINUS || t->key == PLUS || (t->key == VALUE && t->row == LAMP))) {
        if (t->ticks < 32) t->ticks++;
        if (t->ticks == 32 && (t->gesture == TAP || t->key != VALUE)) {
            t->gesture = HELD;
            t->ticks = 25;
            action(v, t, 1);
            invalidate(p, t->row);
        }
    }
    unsigned dirty = 0;
    if (S->extra != !!FLASH_LED || S->master != MASTER) {
        S->extra = !!FLASH_LED;
        S->master = MASTER;
        dirty = 1;
    }
    const volatile u8 *g = GROUP(p->index);
    for (int i = 0; i < 10; i++) {
        if (i == 1 || i == 2) continue; /* power is drawn by the native panel */
        u8 n = g[i];
        if (p->display[i] != n) {
            p->display[i] = n;
            int row = i == 8 ? TEMP : i == 9 ? FLASH : i < 4 ? NONE : i < 6 ? LAMP : ZOOM;
            if (row != FLASH || FLASH_LED) dirty |= 1u << row;
        }
    }
    u8 row = dial_row(!!FLASH_LED);
    if (S->dial_row != row || S->editing != DIAL_EDIT) {
        S->dial_row = row;
        S->editing = DIAL_EDIT;
        dirty |= 1;
    }
    if (dirty) {
        if ((dirty & 1) || (dirty & (dirty - 1))) invalidate(p, NONE);
        else invalidate(p, __builtin_ctz(dirty));
    }
    return v;
}

/* Four short continuations. The wheel sites are after the native page,
 * focus and group-enabled guards, before its lower-card dispatch. The
 * original return paths restore the saved registers for each handler. */
__asm__(
    ".syntax unified\n.thumb\n"
    ".global ui_tick\n.thumb_func\nui_tick:\n"
    "push.w {r3-r11, lr}\n"
    "bl poll\n"
    "b.w 0x0808567c\n"
    ".global ui_press\n.thumb_func\nui_press:\n"
    "push {r0-r3, r12, lr}\n"
    "movs r0, #0\n"
    "bl dial\n"
    "cmp r0, #0\n"
    "pop {r0-r3, r12, lr}\n"
    "beq 1f\n"
    "b.w 0x0802725a\n"
    "1:\n"
    "ldr r12, =0x08027360\n"
    "b.w 0x0802735a\n"
    ".global ui_next\n.thumb_func\nui_next:\n"
    "push {r0-r3, r12, lr}\n"
    "movs r0, #1\n"
    "bl dial\n"
    "cmp r0, #0\n"
    "pop {r0-r3, r12, lr}\n"
    "beq 1f\n"
    "b.w 0x080287be\n"
    "1:\n"
    "ldr r3, =0x20000fb8\n"
    "ldrb r2, [r3]\n"
    "b.w 0x08028876\n"
    ".global ui_prev\n.thumb_func\nui_prev:\n"
    "push {r0-r3, r12, lr}\n"
    "mov r0, #-1\n"
    "bl dial\n"
    "cmp r0, #0\n"
    "pop {r0-r3, r12, lr}\n"
    "beq 1f\n"
    "b.w 0x0802916a\n"
    "1:\n"
    "ldrb r2, [r3]\n"
    "cmp r2, #0\n"
    "b.w 0x08029222\n"
    ".ltorg\n"
);
