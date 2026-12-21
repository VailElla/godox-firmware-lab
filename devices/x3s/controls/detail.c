/* Two extra controls below the native power and modelling-light rows.
 * A drag only previews on its original card. One release queues one value. */
#include "controls.h"
#include "detail.h"

typedef struct {
    Obj (*input)(void);
    void (*point)(Obj, int *);
    void (*send)(unsigned, unsigned, unsigned);
    volatile u32 *tick;
    volatile u8 *prearm, *screen;
    unsigned cct;
} Hooks;

#define HW ((const Hooks *)0x080f5100u)
#define D DETAIL
#define CCT (LIGHTING && HW->cct)
static const u8 mm[] = {0, 24, 28, 35, 50, 70, 80, 105, 135, 200};

static unsigned lens_index(unsigned value) {
    unsigned i = 0;
    while (i < 9 && value > mm[i]) ++i;
    return i;
}

static unsigned value(unsigned kind) {
    return LIGHTING && kind ? D->cct[D->group] : D->zoom[D->group];
}

static void paint(unsigned kind, unsigned n) {
    char buf[12];
    char *p = buf;
    if (LIGHTING && kind) *p++ = 'K';
    else *p++ = 'Z';
    *p++ = ' ';
    if (n) {
        if (n >= 100) *p++ = '0' + n / 100;
        *p++ = '0' + n / 10 % 10;
        *p++ = '0' + n % 10;
        if (LIGHTING && kind) *p++ = '0', *p++ = '0';
        else *p++ = ' ', *p++ = 'm', *p++ = 'm';
        *p = 0;
    }
    Obj tile = D->cards[kind];
    BOARD->fill(tile, D->pressed == kind + 1 ? 0x49c9 : 0x2124, 0);
    BOARD->text(BOARD->child(tile, 0), n ? buf : LIGHTING && kind ? "K  --" : "Z  AUTO");
}

static void store(unsigned kind, unsigned n) {
    unsigned i = D->group;
    if (LIGHTING && kind) {
        D->cct[i] = n;
        D->cct_jobs |= 1u << i;
    } else {
        D->zoom[i] = n;
        D->lens_jobs |= 1u << i;
    }
    D->pressed = 0;
    paint(kind, n);
}

static unsigned next(unsigned kind, int delta) {
    int n = value(kind);
    if (!LIGHTING || !kind) return mm[(lens_index(n) + delta + 10) % 10];
    if (!n) return 56;
    return n + delta < 28 ? 28 : n + delta > 60 ? 60 : n + delta;
}

static void detail_event(void *event) {
    unsigned id = ((u32 *)event)[3];
    unsigned code = ((u8 *)event)[8] & 127;
    if (id > (unsigned)CCT || D->cards[id] != ((Obj *)event)[1] || !supported(D->group)) return;
    if (*HW->screen != D->group + 1 || HW->screen[6] ||
        !(BOARD->group[D->group].flags & VISIBLE)) {
        D->pressed = 0;
        return;
    }
    if (code == 13) {
        const u8 *key = ((Obj *)event)[4];
        if (key && (*key == 19 || *key == 20)) store(id, next(id, *key == 20 ? 1 : -1));
        return;
    }
    if (code == 1 || code == 2) {
        int pt[2];
        HW->point(HW->input(), pt);
        if (code == 1) {
            D->pressed = id + 1;
            D->x = pt[0];
            D->y = pt[1];
            D->dragged = 0;
            D->preview = value(id);
            paint(id, D->preview);
            return;
        }
        if (D->pressed != id + 1) return;
        int dx = pt[0] - D->x, dy = pt[1] - D->y;
        if (dy > 26 || dy < -26) {
            D->pressed = 0;
            paint(id, value(id));
            return;
        }
        if (dx > -5 && dx < 5 && !D->dragged) return;
        int n = value(id);
        if (LIGHTING && id) {
            n = (n ? n : 56) + dx / 5;
            n = n < 28 ? 28 : n > 60 ? 60 : n;
        } else {
            n = (int)lens_index(n) + dx / 14;
            n = mm[n < 0 ? 0 : n > 9 ? 9 : n];
        }
        D->dragged = 1;
        if (D->preview != n) paint(id, D->preview = n);
        return;
    }
    if (D->pressed != id + 1) return;
    if (code == 8) {
        store(id, D->dragged ? D->preview : next(id, 1));
    } else if (code == 3 || code == 5 || code == 15 || code == 9 || code == 12) {
        D->pressed = 0;
        paint(id, value(id));
    }
}

void x3d_cards(Obj parent, unsigned i) {
    D->pressed = 0;
    D->group = i;
    D->cards[0] = D->cards[1] = 0;
    if (!supported(i)) return;
    for (unsigned k = 0; k <= CCT; ++k) {
        Obj card = BOARD->card(parent, 1, 14 + k * 174, 352, CCT ? 166 : 340, 50);
        if (!card) break;
        BOARD->opacity(card, 255, 0);
        BOARD->radius(card, 12, 0);
        BOARD->border(card, 3, 4);
        Obj label = BOARD->label(card, 9, 0, 0, BOARD->font, 0xffff, "");
        if (!label) break;
        D->cards[k] = card;
        paint(k, value(k));
        BOARD->listen(card, detail_event, 0, k);
    }
}

void x3d_focus(unsigned index) {
    if (index != D->group + 1u) return;
    for (unsigned i = 0; i <= CCT; ++i)
        if (D->cards[i]) BOARD->focus_add(*BOARD->focus_group, D->cards[i]);
}

void x3d_tick(void) {
    unsigned now = *HW->tick;
    if (IN_RAM(0x20000034u) & 128 || *HW->prearm || now - D->last_send < 4) return;
    if (IN_RAM(0x2005fdc4u) == 2 && now - *(volatile u32 *)0x2005fdc0u <= 250) return;
    u8 lens = IN_RAM(0x20000062u);
    if (D->lens != lens) {
        D->lens = lens;
        for (unsigned i = 0; i < 10; ++i)
            if (D->zoom[i]) D->lens_jobs |= 1u << i;
    }
    for (unsigned k = 0; k <= CCT; ++k) {
        volatile u16 *queue = k ? &D->cct_jobs : &D->lens_jobs;
        if (!*queue) continue;
        unsigned i = __builtin_ctz(*queue);
        *queue &= ~(1u << i);
        if (!supported(i) || !(BOARD->group[i].flags & VISIBLE)) continue;
        unsigned n = k ? D->cct[i] : D->zoom[i] ? D->zoom[i] : lens;
        if (k ? n < 28 || n > 60 : !valid_zoom(n) || !n) continue;
        D->last_send = now;
        HW->send((i + 10) & 15, k ? 0xd8 : 0xb2, n);
        return;
    }
}
