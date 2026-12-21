/* V480 C/S/N/F/O and V1 mid N. Modal LVGL controls for remote TX rows.
 * The local head, radio driver and native TTL/FEC conversion stay native. */
#include <stddef.h>
#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef void *Obj;
typedef struct {
    Obj target, current;
    u8 code, pad[3];
    unsigned id;
    void *param;
} Event;
typedef void (*Handler)(Event *);
typedef struct {
    unsigned radio, encoder, send, delay, step_fec, active, destroy, label, set_text,
             set_pos, set_size, bg, opacity, fg, font, align, radius, add, clear,
             listen, child, valid, pad_top, ui_font, menu_font;
    volatile u8 *role, *mode, *power, *fec, *lock, *dirty, *flags, *mm;
    Obj volatile *screen, *list, *touch;
    unsigned first, available;
} Board;
_Static_assert(sizeof(Board) == 38 * 4, "Board table mismatch");
#define HW ((const Board *)0x080a6000u)
#define FN(addr, type, ...) ((type (*)(__VA_ARGS__))((addr) | 1u))
#define B(addr) (*(volatile u8 *)(addr))
#define W(addr) (*(volatile u32 *)(addr))
#define BIT(n) (1u << (n))
enum { LOW = 1, OD = 2, TTL = 0, MANUAL = 1, OFF = 2, EXTRA = 0xfe };
enum { BACK, MODE, LO, HIGH, DEC, OUTPUT, INC, Z_MINUS, ZOOM, Z_PLUS,
       L_MINUS, LAMP, L_PLUS, K_MINUS, COLOR, K_PLUS, COUNT };
enum { LENS = 1, ENABLE = 2, FOLLOW = 4, LEVEL = 8, KELVIN = 16, PULSE = 32 };
enum { PRESSED = 1, MOVING = 2, LOST = 3, SHORT = 4, LONG = 5, REPEAT = 6,
       RELEASE = 8, DELETE = 33 };
typedef struct {
    u8 zoom, lamp, dim, temp, flash, jobs, od, hold;
} Remote;
typedef struct {
    u32 magic, network;
    Obj owner, panel, card[COUNT];
    Remote group[5];
    u8 cursor, selected, flash, edit, pressing, drag, repeat, wheel, next, busy;
    int16_t x, y, start;
} State;
#define S ((volatile State *)0x2005fc00u)
_Static_assert(sizeof(State) <= 256, "panel state overflow");
#define MAGIC 0x354c5056u
#define PULSE_TARGET (STANDALONE && S->flash)
static const u8 mm[] = {0, 24, 28, 35, 50, 70, 80, 105, 135, 200};
static const u8 order[] = {BACK, MODE, OUTPUT, ZOOM, LAMP, COLOR, LO, HIGH};

static u32 network(void) { return W(HW->role); }
static unsigned flags(void) { return ((HW->flags[0] == 1) | ((HW->flags[1] == 1) << 1)) & HW->available; }
static int remote(unsigned i) { return i >= HW->first && i < 5; }
static int max_power(void) { return flags() & LOW ? 100 : 80; }
static int tx(void) { return *HW->role == 3 && (*HW->mode & 3) != 2; }
static int live(void) {
    return S->magic == MAGIC && S->owner && S->owner == *HW->screen && tx();
}
static int active(void) {
    return live() && S->panel && remote(S->selected) &&
           FN(HW->active, Obj, Obj)(0) == S->owner;
}
static int blocked(void) {
    return (B(0x20000031) & 8) || (B(0x2000003a) & 2) || *HW->lock == 1 || S->busy;
}
static int bound(int v, int min, int max) { return v < min ? min : v > max ? max : v; }
static void initialize(void) {
    if (S->magic == MAGIC) return;
    for (unsigned i = 0; i < sizeof(*S); ++i) B((unsigned)S + i) = 0;
    S->network = network();
    S->magic = MAGIC;
}
static void synchronize(void) {
    unsigned current = network();
    if (S->network == current) return;
    for (unsigned i = 0; i < 5; ++i) {
        volatile Remote *g = S->group + i;
        g->jobs = g->lamp = g->temp = g->dim = g->flash = g->zoom = g->od = g->hold = 0;
    }
    S->network = current;
}
static u8 mode(unsigned i) { return HW->mode[1 + i]; }
static void changed(void) { *HW->dirty = 1; }
/* Never turn a local 1/1 selection into a remote overdrive request.
 * A suspended group keeps its requested value but remains OFF until edited. */
static void suspend(unsigned i) {
    volatile Remote *g = S->group + i;
    if (mode(i) == MANUAL &&
        (HW->power[i] > max_power() || (g->od && !(flags() & OD)))) {
        HW->mode[i + 1] = OFF;
        g->hold = 1;
        g->jobs = 0;
        changed();
    }
}
static void check_groups(void) {
    if (!tx()) return;
    for (unsigned i = HW->first; i < 5; ++i) suspend(i);
}
__attribute__((used,noinline)) static void validate(u8 *buf) {
    if (buf[0] != 0xa9 || buf[2] != 0xbc || buf[1] < 10 || buf[3] == 0xff || !tx()) return;
    unsigned i = buf[1] - 10 + HW->first;
    if (!remote(i)) return;
    initialize();
    synchronize();
    volatile Remote *g = S->group + i;
    if (mode(i) == MANUAL && buf[3] == HW->power[i]) g->jobs &= ~64;
    if (mode(i) > MANUAL || g->hold || buf[3] > 100) {
        buf[3] = 0xff;
    } else if (mode(i) == MANUAL && (buf[3] > max_power() || (g->od && !(flags() & OD)))) {
        buf[3] = 0xff;
        suspend(i);
    } else if (!buf[3] && !HW->power[i] && mode(i) == MANUAL && g->od && (flags() & OD)) {
        buf[3] = EXTRA;
    } else g->od = 0;
}
__attribute__((naked)) void panel_wire(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n mov r0,r3\n bl validate\n pop {r0-r3,r12,lr}\n"
                     "ldr r12,=0x080a6000\n ldr r12,[r12]\n bx r12\n .ltorg");
}
/* One pending property per successful native TX polling pass. UI events
 * never send radio data. Changes to pairing or mode invalidate queued work. */
__attribute__((used,noinline)) static void flush(void) {
    initialize();
    synchronize();
    if (!tx()) {
        for (unsigned i = 0; i < 5; ++i) S->group[i].jobs = 0;
        return;
    }
    if (blocked() || (B(0x20000039) & 0x80)) return;
    check_groups();
    for (unsigned k = 0; k < 5; ++k) {
        unsigned i = (S->next + k) % 5;
        volatile Remote *g = S->group + i;
        if (!g->jobs || !remote(i)) continue;
        if (mode(i) > MANUAL || g->hold) { g->jobs = 0; continue; }
        unsigned job = g->jobs & -g->jobs, cmd, v;
        g->jobs &= ~job;
        if (job == 64 && mode(i) == MANUAL) { cmd = 0xbc; v = HW->power[i]; }
        else if (job == LENS) {
            cmd = 0xb2;
            v = g->zoom && g->zoom < 10 ? mm[g->zoom] : *HW->mm;
            if (v < 20 || v > 200) continue;
        } else if (job == ENABLE) { cmd = 0xd3; v = !!g->lamp; }
        else if (job == FOLLOW) { cmd = 0xd6; v = g->lamp == 2 && mode(i) == MANUAL; }
        else if (job == LEVEL) { cmd = 0xd1; v = g->dim; }
        else if (job == KELVIN) { cmd = 0xd8; v = g->temp; }
        else if (STANDALONE && job == PULSE) { cmd = 0xc3; v = g->flash; }
        else continue;
        S->next = (i + 1) % 5;
        S->busy = 1;
        FN(HW->send, void, unsigned, unsigned, unsigned)(i, cmd, v);
        FN(HW->delay, void, unsigned)(500);
        S->busy = 0;
        return;
    }
}
#define RETURN_FROM_POLL(name,load) \
__attribute__((naked)) void name(void) { \
    __asm__ volatile("push {r0-r3,r12,lr}\n bl flush\n pop {r0-r3,r12,lr}\n" load "\n bx lr"); \
}
RETURN_FROM_POLL(panel_tick, "ldrb.w r0,[r8,#1]")
RETURN_FROM_POLL(panel_tick_c, "ldrb.w r0,[r8,#2]")
RETURN_FROM_POLL(panel_tick_mid, "ldrb r0,[r4]\n ldrb r1,[r7,#15]")

static void style(Obj o, unsigned method, unsigned v) {
    FN(method, void, Obj, unsigned, unsigned)(o, v, 0);
}
static void text(unsigned id, const char *s) { FN(HW->set_text, void, Obj, const char *)(S->card[id],s); }
static char *digits(char *s, unsigned n) {
    if (n >= 10) s = digits(s, n / 10);
    *s++ = n % 10 + '0';
    *s = 0;
    return s;
}
static char *copy(char *s, const char *name) {
    while (*name) *s++ = *name++;
    *s = 0;
    return s;
}
static void paint(void) {
    unsigned i = S->selected, m = mode(i), cursor = order[S->cursor];
    volatile Remote *g = S->group + i;
    char buf[24], *p;
    char group[3] = {'A' + i - HW->first, 0};
    text(BACK, "X");
    p = copy(buf, group);
    copy(p, m == TTL ? "  TTL" : m == MANUAL ? "  M" : "  OFF");
    text(MODE, buf);
    if (HW->available & LOW) text(LO, flags() & LOW ? "LOW +" : "LOW");
    if (HW->available & OD) text(HIGH, flags() & OD ? "OD +" : "OD");
    if (g->hold) text(OUTPUT,"HOLD");
    else if (m == MANUAL) {
        unsigned n = HW->power[i];
        if (g->od) text(OUTPUT, "OD");
        else if (n > 100) text(OUTPUT, "--");
        else {
            p = digits(copy(buf,"1/"),1u << (n / 10));
            if (n % 10) {
                unsigned v = 10 - n % 10;
                p = digits(copy(buf,"1/"),1u << (n / 10 + 1));
                digits(copy(p," +0."),v);
            }
            text(OUTPUT,buf);
        }
    } else if (m == TTL) {
        int ev = -(int8_t)HW->fec[i];
        p = copy(buf, ev < 0 ? "TTL -" : "TTL +");
        unsigned n = ev < 0 ? -ev : ev;
        unsigned thirds = HW->first ? n / 2 : (n * 3 + 4) / 8;
        p = digits(p, thirds / 3);
        *p++ = '.';
        digits(p,(thirds % 3 * 10 + 1) / 3);
        text(OUTPUT,buf);
    } else text(OUTPUT,"OFF");
    p = copy(buf,"ZOOM  ");
    if (g->zoom && g->zoom < 10) copy(digits(p,mm[g->zoom])," mm"); else copy(p,"AUTO");
    text(ZOOM,buf);
    p = copy(buf,"LED  ");
    if (g->lamp == 1) copy(digits(p,g->dim),"%"); else copy(p,g->lamp ? "PROP" : "OFF");
    text(LAMP,buf);
    unsigned n = PULSE_TARGET ? g->flash : g->temp;
    p = copy(buf, PULSE_TARGET ? "FLASH  " : "CCT  ");
    if (n) copy(digits(p, n * 100)," K"); else copy(p,"-- K");
    text(COLOR,buf);
    for (unsigned j = 0; j < COUNT; ++j) {
        if (!S->card[j]) continue;
        int enabled = (j == LO && (flags() & LOW)) || (j == HIGH && (flags() & OD));
        style(S->card[j], HW->bg, j == OUTPUT && g->hold ? 0x98a2 : j == cursor ? (S->edit ? 0x05a6 : 0x2450) :
              enabled ? 0x1b6b : j < 4 ? 0x2124 : 0x2945);
    }
}

static void close(void) {
    Obj old = S->panel;
    S->panel = 0;
    S->pressing = S->edit = S->wheel = 0;
    if (old) FN(HW->destroy, void, Obj)(old);
}
static int reading(unsigned id) {
    unsigned i = S->selected;
    volatile Remote *g = S->group + i;
    if (id == OUTPUT) return mode(i) == TTL ? (int8_t)HW->fec[i] : (g->od ? -1 : HW->power[i]);
    if (id == ZOOM) return g->zoom;
    if (id == LAMP) return g->dim ? g->dim : 50;
    return PULSE_TARGET ? (g->flash ? g->flash : 56) : (g->temp ? g->temp : 42);
}
static int nearest(int n) {
    if (n <= 0 || !B(0x2000005e)) return n;
    int r = n % 10;
    return n - r + (r < 2 ? 0 : r < 5 ? 3 : r < 9 ? 7 : 10);
}
static void set(unsigned id, int n) {
    unsigned i = S->selected;
    unsigned m = mode(i);
    volatile Remote *g = S->group + i;
    if (m > MANUAL && !(g->hold && id == OUTPUT)) return;
    if (id == OUTPUT) {
        if (m == TTL) {
            HW->fec[i] = bound(n, HW->first ? -18 : -24, HW->first ? 18 : 24);
        } else {
            unsigned was_od = g->od;
            g->hold = 0;
            HW->mode[1+i] = MANUAL;
            g->od = n < 0 && (flags() & OD);
            HW->power[i] = bound(nearest(n),0,max_power());
            if (was_od != g->od) g->jobs |= 64;
        }
        changed();
    } else if (id == ZOOM) {
        g->zoom = bound(n,0,9);
        g->jobs |= LENS;
    } else if (id == LAMP) {
        g->dim = bound(n,10,100);
        g->lamp = 1;
        g->jobs |= ENABLE | FOLLOW | LEVEL;
    } else if (id == COLOR) {
        if (PULSE_TARGET) {
            g->flash = bound(n,18,100);
            g->jobs |= PULSE;
        } else {
            g->temp = bound(n,28,60);
            g->jobs |= KELVIN;
        }
    }
}
static void adjust(unsigned id, int plus) {
    int n = reading(id), delta = plus ? 1 : -1;
    unsigned i = S->selected;
    volatile Remote *g = S->group + i;
    if (id == OUTPUT) {
        if (mode(i) == TTL) {
            n = (int8_t)FN(HW->step_fec, unsigned, unsigned, unsigned)(!plus, (u8)n);
        } else if (g->hold) {
            n = g->od ? 0 : max_power();
        } else if (n < 0 || (n == 0 && plus)) {
            n = plus ? -1 : 0;
        } else if (B(0x2000005e)) {
            int r = n % 10;
            n += plus ? -(r > 7 ? r - 7 : r > 3 ? r - 3 : r ? r : 3) :
                         (r < 3 ? 3 - r : r < 7 ? 7 - r : 10 - r);
        } else n -= delta;
    } else if (id == COLOR && !(PULSE_TARGET ? g->flash : g->temp)) {
        n = PULSE_TARGET ? 56 : 42;
    } else n += delta;
    set(id,n);
}
static void action(unsigned id, int hold) {
    unsigned i = S->selected;
    volatile Remote *g = S->group + i;
    if (id == BACK) { close(); return; }
    if (id == LO || id == HIGH) {
        unsigned bit = id == LO ? LOW : OD;
        if (!(HW->available & bit)) return;
        HW->flags[id == HIGH] = !(flags() & bit);
        check_groups();
        changed();
    } else if (id == MODE || id == OUTPUT) {
        if (g->hold) return;
        unsigned m = mode(i);
        HW->mode[1+i] = m == MANUAL ? TTL : m == TTL ? OFF : MANUAL;
        if (m == MANUAL) g->od = 0;
        g->jobs = 0;
        if (g->lamp == 2) g->lamp = 1;
        suspend(i);
        changed();
    } else if (id == LAMP && mode(i) <= MANUAL) {
        if (hold && mode(i) != MANUAL) return;
        if (!g->dim) g->dim = 50;
        g->lamp = hold ? g->lamp == 2 ? 1 : 2 : !g->lamp;
        g->jobs &= ~(FOLLOW | LEVEL);
        g->jobs |= ENABLE | (g->lamp ? FOLLOW : 0) | (g->lamp == 1 ? LEVEL : 0);
    } else if (id == ZOOM) {
        set(ZOOM, g->zoom ? 0 : 4);
    } else if (STANDALONE && id == COLOR) {
        S->flash ^= 1;
        g->jobs &= ~(KELVIN | PULSE);
    } else if (id >= DEC && (id - DEC) % 3 != 1) {
        adjust(OUTPUT + ((id - DEC) / 3) * 3, (id - DEC) % 3 == 2);
    }
}
static void choose(unsigned id) {
    if (id >= DEC) id = OUTPUT + ((id - DEC)/3)*3;
    for (unsigned i = 0; i < sizeof(order); ++i) if (order[i] == id) S->cursor = i;
}
static void on_input(Event *e) {
    unsigned code = e->code & 127, id = e->id;
    if (code == DELETE && e->current == S->panel) { S->panel = 0; return; }
    if (id >= COUNT || e->target != e->current || S->card[id] != e->current ||
        !active() || blocked() || e->param != *HW->touch || !e->param) return;
    const int16_t *point = (const int16_t *)((u8 *)e->param + 8);
    if (code == PRESSED) {
        S->pressing = id + 1;
        S->x = point[0]; S->y = point[1];
        S->drag = S->repeat = S->edit = 0;
        S->start = reading(id);
        choose(id);
        return;
    }
    if (S->pressing != id + 1u) return;
    if (code == LOST) { S->pressing = 0; return; }
    if (code != RELEASE && code != MOVING && code != LONG && code != REPEAT) return;
    int dx = point[0] - S->x, dy = point[1] - S->y;
    int center = id == OUTPUT || id == ZOOM || id == LAMP || id == COLOR;
    if (dy < -28 || dy > 28 || (!center && (dx < -22 || dx > 22))) {
        S->pressing = 0;
        return;
    }
    if (center && (S->drag || dx < -6 || dx > 6) && !S->repeat) {
        S->drag = 1;
        int v;
        if (id == OUTPUT && mode(S->selected) == TTL) {
            int steps = bound(dx / 10,-18,18);
            v = S->start;
            for (int j = 0; j < (steps < 0 ? -steps : steps); ++j)
                v = (int8_t)FN(HW->step_fec, unsigned, unsigned, unsigned)(steps < 0, (u8)v);
        } else if (id == OUTPUT) v = bound(S->start - dx / 2,0,max_power());
        else if (id == ZOOM) v = S->start + dx / 19;
        else if (id == LAMP) v = S->start + dx / 2;
        else v = S->start + dx / (PULSE_TARGET ? 2 : 5);
        if (code == RELEASE) set(id,v);
    } else if ((code == LONG || code == REPEAT) && !S->drag) {
        if ((!center && id >= DEC) || (code == LONG && id == LAMP)) action(id,1);
        S->repeat = 1;
    } else if (code == RELEASE && !S->repeat && !S->drag) action(id,0);
    if (code == RELEASE) S->pressing = 0;
    if (S->panel && code != MOVING) paint();
}
static Obj card(Obj parent, unsigned id, int x, int y, int w, int h) {
    Obj o = FN(HW->label, Obj, Obj)(parent);
    if (!o) return 0;
    FN(HW->clear, void, Obj, unsigned)(o, 0x10 | 0x4000 | 0x8000);
    FN(HW->add, void, Obj, unsigned)(o, 2 | 0x400);
    FN(HW->set_text, void, Obj, const char *)(o, id >= COUNT ? "" : id < DEC ? "" :
                                             (id - DEC) % 3 == 0 ? "-" : "+");
    FN(HW->set_size, void, Obj, int, int)(o,w,h);
    FN(HW->set_pos, void, Obj, int, int)(o,x,y);
    style(o,HW->bg,0);
    style(o,HW->opacity,255);
    if (id < COUNT) {
        unsigned font = id < 4 ? HW->ui_font : HW->menu_font;
        style(o,HW->align,2);
        style(o,HW->fg,0xffff);
        style(o,HW->font,font);
        style(o,HW->pad_top,(h - *(const u16 *)(font + 8)) / 2);
        style(o,HW->radius,7);
    }
    FN(HW->listen, void, Obj, Handler, unsigned, unsigned)(o,on_input,0,id);
    return o;
}
static void open(unsigned i) {
    if (!remote(i) || !live() || blocked() || S->panel) return;
    check_groups();
    S->selected = i;
    S->flash = S->pressing = S->edit = S->wheel = 0;
    S->cursor = 2;
    Obj panel = card(S->owner, COUNT,0,0,320,240);
    if (!panel) return;
    S->panel = panel;
    static const u8 x[] = {3,52,154,239}, w[] = {46,99,82,78};
    for (unsigned j = 0; j < COUNT; ++j) {
        if ((j == LO && !(HW->available & LOW)) || (j == HIGH && !(HW->available & OD))) {
            S->card[j] = 0;
            continue;
        }
        unsigned c = j < 4 ? 0 : (j - 4) % 3;
        Obj b = j < 4 ? card(panel,j,x[j],2,w[j],37) :
                card(panel,j, c == 0 ? 3 : c == 1 ? 57 : 266,43 + (j - 4) / 3 * 49,c == 1 ? 206 : 51,46);
        if (!b) { close(); return; }
        S->card[j] = b;
    }
    paint();
}
static void on_group(Event *e) {
    if ((e->code & 127) == SHORT && e->target == e->current && e->param == *HW->touch &&
        *HW->screen && FN(HW->active, Obj, Obj)(0) == *HW->screen) open(e->id);
}
void *panel_attach(Obj o, Handler previous, unsigned filter, unsigned data) {
    void *out = FN(HW->listen, void *, Obj, Handler, unsigned, unsigned)(o,previous,filter,data);
    initialize();
    synchronize();
    if (S->owner != *HW->screen) {
        S->owner = *HW->screen;
        S->panel = 0;
    }
    for (unsigned i = HW->first; i < 5; ++i) {
        if (o && o == HW->list[6+i])
            FN(HW->listen, void, Obj, Handler, unsigned, unsigned)(o,on_group,SHORT,i);
    }
    return out;
}
void panel_wheel(Obj driver, u8 *data) {
    int focus = active();
    // The native driver spends the first detent on a hidden list item's
    // focus flag. Keep that detent while the modal owns the wheel.
    int32_t movement = (int32_t)W(0x20000028);
    FN(HW->encoder, void, Obj, u8 *)(driver,data);
    if (!focus || !active()) return;
    int delta = *(int16_t *)(data+12);
    if (!delta && movement && !B(0x20000018)) delta = movement;
    unsigned down = data[14], id = order[S->cursor], old = S->wheel;
    *(int16_t *)(data+12) = 0;
    data[14] = 0;
    S->wheel = down;
    if (blocked() || S->pressing) return;
    if (delta) {
        if (S->edit) adjust(id, delta > 0);
        else do {
            S->cursor = (S->cursor + (delta > 0 ? 1 : 7)) % 8;
        } while (!S->card[order[S->cursor]]);
    } else if (!down && old) {
        if (id == OUTPUT || id == ZOOM || id == LAMP || id == COLOR) S->edit ^= 1;
        else action(id,0);
    } else return;
    if (S->panel) paint();
}
