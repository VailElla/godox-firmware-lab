/* Reuse the native Settings carousel, tile creator, press animation and
 * encoder group. IDs stay stable (including the native subpage switch).
 * Only visual positions change. The old list left a full empty step when
 * the photocell tile was hidden. Never include the end spacer as a tile. */
enum { KEY_TILE = NATIVE_TILES, OPT_TILE, SHOOT, CONTACT, LAMPS, TTL_TX, TTL_RX, LOW_TILE, OD_TILE, TILE_COUNT };
enum { MENU_PITCH = 104, MENU_X = 128 };
#define MENU_ID B(K_MENU_ID)
#define MENU_SCREEN PTR(K_MENU_SCREEN)
#define MENU_CONT PTR(K_MENU_CONT)
#define MENU_CAPTION PTR(K_TITLE)
#define MENU_CURSOR B(K_CURSOR)
#define MENU_ACTIVE (B(K_PAGE) == 3)
extern const char menu_font, menu_icons;
static const u8 menu_order[TILE_COUNT] = {
    0, SHOOT, CONTACT, LAMPS, TTL_TX, TTL_RX, LOW_TILE, OD_TILE, 1, 2, KEY_TILE, OPT_TILE, 3, 4, 5, 6, 7, 8, 9, 10,
#if NATIVE_TILES == 12
    11,
#endif
};
static Obj tile(unsigned id) {
    return CALL(K_CHILD, Obj, Obj, int)(MENU_CONT, id);
}
static int hidden(Obj o) {
    /* LVGL v8 obj->flags immediately follows its four int16 coordinates. */
    return !o || (B((u32)o + 0x1c) & 1);
}
static unsigned visibility(void) {
    return (B(0x2001ff59) ? 1u : 0u) | (DIRECT_AVAILABLE ? 0u : 2u);
}
static void caption(const char *cn, const char *en) {
    Obj title = MENU_CAPTION;
    if (!title) return;
    PREF->font_changed = 1;
    localized(title, cn, en, (u32)&menu_font, K_NORMAL);
}
void gr_menu_title(void) {
    unsigned id = MENU_ID, f = PREF->flags;
    if (id < SHOOT) {
        if (PREF->font_changed && MENU_CAPTION) {
            style(MENU_CAPTION, K_FONT, K_NORMAL);
            PREF->font_changed = 0;
        }
        CALL(GR_TITLE, void, void)();
    } else if (id == SHOOT) {
        if (f & ALL_SHOOT) caption("拍摄模式 · 群拍", "Shoot: All-Shoot");
        else caption("拍摄模式 · 单拍", "Shoot: One-Shoot");
    } else if (id == CONTACT) {
        if (f & SINGLE_PIN) caption("单触点 · 开", "Legacy Hot Shoe: ON");
        else caption("单触点 · 关", "Legacy Hot Shoe: OFF");
    } else if (STANDALONE && id == LAMPS) {
        if (f & FLASH_CCT) caption("常亮灯管理 · 闪光灯模式", "LED Lamp Mgr: Flash");
        else caption("常亮灯管理 · LED常亮灯", "LED Lamp Mgr: LED");
    } else if (id == TTL_TX) {
        if (!(f & TX_LINEAR)) caption("TTL 发射 · 标准原版协议", "TTL TX: Standard");
        else caption("TTL 发射 · 精准线性协议", "TTL TX: Linear");
    } else if (id == TTL_RX) {
        if (f & RX_STANDARD) caption("TTL 接收 · 仅标准", "TTL RX: Standard only");
        else caption("TTL 接收 · 自动", "TTL RX: Auto");
    } else if (id == LOW_TILE) {
        if (f & LOW_POWER) caption("低功率扩展 · 开", "Low power: ON");
        else if (D->held) caption("低功率扩展 · 超限组暂停", "Low power: OFF (held)");
        else caption("低功率扩展 · 关", "Low power: OFF");
    } else if (id == OD_TILE) {
        if (f & OVERDRIVE) caption("超频 · 开", "Overdrive: ON");
        else if (D->held) caption("超频 · 超限组暂停", "Overdrive: OFF (held)");
        else caption("超频 · 关", "Overdrive: OFF");
    }
}
static int missing(unsigned id) {
    return (id == LAMPS && !STANDALONE) || (id == TTL_TX && !DIRECT_AVAILABLE) || (id == LOW_TILE && !LOW_AVAILABLE) ||
           (id == OD_TILE && !OD_AVAILABLE);
}
__attribute__((used, noinline)) static void menu_create(void) {
    static const u32 bg[] = {0x2872e8, 0x317f9c, 0xc97c16, 0x7760da, 0x128375, 0x1f78aa, 0xa85e2a};
    static const char glyph[][2] = {"A", "B", "C", "D", "E", "F", "G"};
    PREF->font_changed = 0;
    for (unsigned i = 0; i < TILE_COUNT - SHOOT; ++i) {
        CALL(K_TILE, void, Obj, unsigned, unsigned)(MENU_CONT, 64, 64);
        Obj b = PTR(K_MENU_TILE), label = PTR(K_MENU_LABEL);
        style(b, K_BG, CALL(K_COLOR, u16, unsigned)(bg[i]));
        style(label, K_FONT, (u32)&menu_icons);
        text(label, glyph[i]);
        if (missing(i + SHOOT)) show(b, 0);
    }
}
__attribute__((naked)) void gr_menu_add(void) {
    __asm__ volatile(
        "push {r2-r4,lr}\n ldr r3,=" STR(GR_APPEND) "\n blx r3\n bl menu_create\n"
        "movs r0,#74\n movs r1,#64\n pop {r2-r4,pc}\n .ltorg");
}
__attribute__((used, noinline)) static void menu_arrange(void) {
    int x = MENU_X;
    PREF->last_visibility = visibility();
    for (unsigned n = 0; n < TILE_COUNT; ++n) {
        Obj b = tile(menu_order[n]);
        if (!b) continue;
        /* The native scroll-end scan reads raw rectangles. Park hidden
         * rectangles behind the first item, which always wins the scan. */
        int skip = hidden(b);
        align(b, 7, skip ? MENU_X : x, 0);
        if (!skip) x += MENU_PITCH;
    }
    Obj spacer = tile(TILE_COUNT);
    if (spacer) {
        size(spacer, 192 - MENU_PITCH, 64);
        align(spacer, 7, x, 0);
    }
    if (MENU_ID >= TILE_COUNT || hidden(tile(MENU_ID))) {
        MENU_ID = 0;
        gr_menu_title();
    }
    MENU_CURSOR = MENU_ID;
}
/* The two native edge fades span the full height. Place the title after
 * them so the ends of a longer title do not fade like the side icons. */
__attribute__((used, noinline)) static void menu_foreground(void) {
    Obj top = label(MENU_SCREEN);
    if (!top) return;
    show(MENU_CAPTION, 0);
    MENU_CAPTION = top;
    align(top, 5, 0, -18);
    style(top, K_FONT, K_NORMAL);
}
__attribute__((naked)) void gr_menu_layout(void) {
    __asm__ volatile(
        "push {r4,lr}\n bl menu_foreground\n ldr r3,=" STR(GR_LAYOUT) "\n blx r3\n bl menu_arrange\n"
        "pop {r4,pc}\n .ltorg");
}
static int menu_step(Obj group, int dir) {
    if (!MENU_ACTIVE || !group || group != GROUP || !MENU_CONT ||
        CALL(K_ACTIVE, Obj, Obj)(0) != MENU_SCREEN)
        return 0;
    Obj current = CALL(K_FOCUSED, Obj, Obj)(group);
    if (!current || CALL(K_PARENT, Obj, Obj)(current) != MENU_CONT) return 0;
    int n = 0;
    while (n < TILE_COUNT && current != tile(menu_order[n])) n++;
    if (n == TILE_COUNT) return 0;
    for (int j = n + dir; j >= 0 && j < TILE_COUNT; j += dir) {
        Obj target = tile(menu_order[j]);
        if (!hidden(target)) {
            focus(target);
            break;
        }
    }
    return 1;
}
/* The native callback's Z flag denotes the last built-in tile.
 * All buttons including KEY/OPT route through the same focus test. */
__attribute__((used, noinline)) static unsigned extra_id(Obj b) {
    for (unsigned i = KEY_TILE; i < TILE_COUNT; ++i)
        if (tile(i) == b && !hidden(b)) return i;
    return TILE_COUNT;
}
__attribute__((naked)) void gr_menu_match(void) {
    __asm__ volatile(
        "bne 1f\n movs r0,#" STR(LAST_NATIVE) "\n b 2f\n"
        "1: mov r0,r4\n bl extra_id\n cmp r0,#" STR(TOTAL_TILES) "\n bhs 3f\n"
        "2: ldr r3,=" STR(K_MENU_MATCH) "\n bx r3\n"
        "3: pop.w {r4-r8,pc}\n .ltorg");
}
__attribute__((used, noinline)) static void menu_change(unsigned id) {
    if (id < SHOOT || id >= TILE_COUNT || missing(id)) return;
    unsigned irq = lock();
    unsigned flags = PREF->flags ^ BIT(id - SHOOT);
    unsigned error = 0;
    if (id == SHOOT && (flags & SINGLE_PIN)) error = 1;
    if (id == CONTACT && (flags & SINGLE_PIN) && !manual_ready()) error = 2;
    if (B(K_SHOT) || S->busy || (B(0x20000079) & 0x80)) error = 3;
    if (!error) {
        if (id == TTL_RX) restore_rx_brand();
        if (id == TTL_TX || id == CONTACT) clear_tcm();
        PREF->flags = clean_flags(flags);
        if (id == LOW_TILE || id == OD_TILE) suspend_outliers();
        B(K_DIRTY) = 1;
    }
    unlock(irq);
    if (error == 1) caption("请先关闭单触点", "Turn off Legacy");
    else if (error == 2) caption("请先切至手动 M", "Set manual M first");
    else if (error) caption("拍摄中", "Busy");
    else gr_menu_title();
}
__attribute__((naked)) void gr_menu_action(void) {
    __asm__ volatile(
        "cmp r0,#" STR(SHOOT_ID) "\n bhs 1f\n ldr r3,=" STR(GR_CLICK) "\n bx r3\n"
        "1: bl menu_change\n ldr r3,=" STR(K_MENU_DONE) "\n bx r3\n .ltorg");
}
void gr_menu_done(void) {
    MENU_ID = MENU_CURSOR;
    if (!MENU_ACTIVE || MENU_ID != OPT_TILE || PREF->last_visibility == visibility()) return;
    menu_arrange();
    CALL(K_LAYOUT, void, Obj)(MENU_CONT);
    CALL(K_SCROLL_TO_VIEW, void, Obj, int)(tile(OPT_TILE), 0);
    gr_menu_title();
}
