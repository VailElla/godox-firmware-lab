/* Use native card identities and events. Hidden addresses retain their
 * original indices, so nothing ever maps numeric 1 to numeric 0. */
#include "controls.h"

typedef struct {
    Obj cards[2], labels[2];
} Footer;
#define UI ((volatile Footer *)0x2005fd90u)

void x3g_place(Obj card, unsigned i) {
    if (!supported(i)) {
        BOARD->hide(card, 1);
        return;
    }
    unsigned cell = i - (i >= 7);
    BOARD->align(card, 1, 4 + cell % 3 * 123, 48 + cell / 3 * 111);
}

static void paint(unsigned i) {
    int enabled = i ? overdrive() : expanded();
    BOARD->fill(UI->cards[i], enabled ? 0x444d : 0x2124, 0);
    const char *text;
    if (i) text = enabled ? "OD +" : "OD -";
    else text = enabled ? "LOW +" : "LOW -";
    BOARD->text(UI->labels[i], text);
}

static void pressed(void *event) {
    if (((u8 *)event)[8] != 7) return;
    unsigned i = ((u32 *)event)[3];
    if (i >= 2 || ((Obj *)event)[1] != UI->cards[i]) return;
    if (i ? !BOARD->has_od : BOARD->maximum <= NATIVE_END) return;
    unsigned field = i ? OD : LOW;
    int enable = !selected(field);
    choose(field, enable);
    BOARD->value_changed(!i && enable ? BOARD->maximum : *BOARD->minimum);
    *BOARD->dirty = 1;
    paint(i);
}

void x3g_focus(Obj group, Obj palette) {
    BOARD->focus_add(group, palette);
    for (unsigned i = 0; i < 2; ++i)
        if (UI->cards[i]) BOARD->focus_add(group, UI->cards[i]);
}

void x3g_footer(Obj parent) {
    /* LVGL's native colour selector uses an 84px image. Keep the same
     * image object and handler, but fit it inside the 54px control. */
    Obj palette = BOARD->focus_group[3];
    Obj icon = palette ? BOARD->child(palette, 0) : 0;
    if (icon) {
        volatile u16 *zoom = (volatile u16 *)((u8 *)icon + 0x4c);
        if (*zoom == 256) *zoom = 132;
    }
    for (unsigned i = 0; i < 2; ++i) {
        UI->cards[i] = UI->labels[i] = 0;
        if (i ? !BOARD->has_od : BOARD->maximum <= NATIVE_END) continue;
        Obj card = BOARD->card(parent, 1, 127 + 123 * i, 382, 114, 54);
        if (!card) continue;
        BOARD->opacity(card, 255, 0);
        BOARD->radius(card, 12, 0);
        BOARD->border(card, 3, 4);
        Obj label = BOARD->label(card, 9, 0, 0, BOARD->font, 0xffff, "");
        if (!label) continue;
        UI->cards[i] = card;
        UI->labels[i] = label;
        paint(i);
        BOARD->listen(card, pressed, 0, i);
    }
}
