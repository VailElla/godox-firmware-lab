/* A 320 x 172 two-column preset picker. Its focus list is private to the
 * panel. Selecting, previewing and cancelling never submit radio/flash work. */
extern const char page_font, action_font, card_font;
enum { RECALL = 4, SAVE, DELETE_SLOT, EXIT_PRESETS, PRESET_RING };
enum { NOTICE_NONE, SAVED, DELETED, FAILED, FULL };
/* Distinguish an empty slot from an overwrite until the final click. */
enum { SAVE_NEW = 1, REPLACE, REMOVE };
static int chinese(void) {
    return !B(0x20000f21);
}

static void localized(Obj obj, const char *cn, const char *en, unsigned font, unsigned latin) {
    style(obj, 0x08040c90, chinese() ? font : latin);
    text(obj, chinese() ? cn : en);
}
static int blocked(void) {
    return !S->ready || !S->loaded || S->busy || (B(0x20000079) & 0x80) || B(0x200005d0);
}
static void paint_presets(void) {
    struct index book;
    int readable = read_index(&book);
    unsigned cur = D->selected, confirm = D->confirm;
    int used = readable && book.slot[cur];
    int available = used && scene_valid(book.slot[cur]);
    for (unsigned s = 0; s < NSCENES; s++) {
        Obj b = child(s), summary = part(s, 0);
        int chosen = s == cur;
        const Scene *r = readable ? book.slot[s] : 0;
        unsigned fg = chosen ? WHITE : r ? 0xcccccc : MUTED;
        colors(b, chosen ? 0x393939 : TILE, fg);
        show(part(s, 1), chosen);
        int prompt = chosen && confirm;
        int error = !readable || (r && !scene_valid(r)) || (chosen && D->feedback == FAILED);
        style(summary, 0x08040c78, error ? 0xf986 : prompt ? 0xfec0 : r ? 0xffff : 0x8c51);
        if (prompt) {
            if (confirm == SAVE_NEW) localized(summary, "储存", "Save", (u32)&action_font, 0x08055248);
            else if (confirm == REPLACE) localized(summary, "覆盖", "Replace", (u32)&page_font, 0x08055248);
            else localized(summary, "删除", "Delete", (u32)&action_font, 0x08055248);
        } else if (error) localized(summary, "失败", "Error", (u32)&page_font, 0x08055248);
        else if (chosen && D->feedback == FULL)
            localized(summary, "失败", "Full", (u32)&page_font, 0x08055248);
        else if (!r) localized(summary, "空槽", "Empty", (u32)&page_font, 0x08055248);
        else {
            char a[NROWS + 1];
            unsigned j = 0;
            for (unsigned k = 0; k < NROWS; k++) {
                unsigned i = grid_index(k);
                if (r->mask & BIT(i)) a[j++] = names[i][0];
            }
            a[j] = 0;
            style(summary, 0x08040c90, 0x08055248);
            text(summary, j ? a : "--");
        }
    }
    Obj back = child(EXIT_PRESETS), apply = child(RECALL);
    Obj save = child(SAVE), del = child(DELETE_SLOT);
    unsigned normal = (u32)&action_font, small = (u32)&page_font;
    if (confirm) {
        localized(back, "取消", "Cancel", small, 0x08055248);
        localized(apply, "确认", "OK", small, 0x0805d5a4);
    } else {
        style(back, 0x08040c90, 0x0805d5a4);
        text(back, "X");
        localized(apply, "应用", "Apply", normal, 0x08055248);
    }
    if (D->feedback == SAVED) localized(save, "已存", "Saved", small, 0x08055248);
    else localized(save, "储存", "Save", normal, 0x08055248);
    if (D->feedback == DELETED) localized(del, "成功", "Done", small, 0x08055248);
    else localized(del, "删除", "Delete", normal, 0x08055248);
    colors(back, 0x303030, WHITE);
    colors(apply, confirm ? 0x493719 : TILE, confirm ? 0xffcd44 : available ? WHITE : 0x555555);
    colors(save, TILE, !confirm && readable ? WHITE : 0x555555);
    colors(del, TILE, !confirm && (used || D->feedback == DELETED) ? WHITE : 0x555555);
}
static unsigned preset_y(unsigned n) {
    return 2 + 43 * (n < 4 ? n : (n - 3) % 4);
}
static void preset_focus(unsigned n) {
    Obj ring = child(PRESET_RING);
    if (!ring) return;
    if (n < PRESET_RING) {
        size(ring, n < 4 ? 201 : 111, 39);
        align(ring, 1, n < 4 ? 2 : 207, preset_y(n));
    }
    show(ring, n < PRESET_RING);
}
static void preset_event(void *e) {
    if (S->open != PRESETS || S->owner != SCREEN || !S->panel || S->guard || !TX || IS_MULTI)
        return;
    unsigned id = ((u32 *)e)[3], code = ((u8 *)e)[8] & 0x7f;
    if (id >= PRESET_RING || ((Obj *)e)[1] != child(id)) return;
    int touch = CALL(0x0803a2d0, Obj, void)() == PTR(0x20000a58);
    if (code == 14 || code == 1) {
        preset_focus(touch ? PRESET_RING : id);
        return;
    }
    if (code != 4) return;
    unsigned slot = D->selected, confirm = D->confirm;
    D->feedback = 0;
    if (id == EXIT_PRESETS) {
        if (!confirm) {
            close_picker(0);
            return;
        }
        D->confirm = 0;
    } else if (id < NSCENES) {
        D->selected = id;
        D->confirm = 0;
    } else if (!confirm || id == RECALL) {
        struct index book;
        if (!read_index(&book) || blocked()) {
            D->feedback = FAILED;
            D->confirm = 0;
        } else if (confirm) {
            D->confirm = 0;
            /* Only the separate OK key can reach this write. If the slot
             * changed from empty to occupied or vice versa, ask again. */
            int del = confirm == REMOVE;
            if ((confirm == SAVE_NEW) != (book.slot[slot] == 0)) D->feedback = FAILED;
            else if (store_scene(slot, del)) D->feedback = del ? DELETED : SAVED;
            else D->feedback = book.next >= NLOG ? FULL : FAILED;
        } else if (id == RECALL) {
            if (!book.slot[slot]) return;
            if (recall_scene(slot)) {
                close_picker(1);
                return;
            }
            D->feedback = FAILED;
        } else if (id == SAVE) {
            D->confirm = book.slot[slot] ? REPLACE : SAVE_NEW;
        } else if (id == DELETE_SLOT && book.slot[slot]) {
            D->confirm = REMOVE;
        }
    }
    paint_presets();
    /* Even a touch-initiated prompt must move SET off the old Apply
     * position. A second press in the same place can never confirm. */
    if (!touch || D->confirm) {
        unsigned next = D->confirm ? EXIT_PRESETS : id < NSCENES ? RECALL : slot;
        focus(child(next));
        preset_focus(touch ? PRESET_RING : next);
    }
}
static void open_presets(int dial) {
    if (S->open || S->guard || !S->ready || !valid(S->owner) || IS_MULTI || !TX) return;
    commit_view();
    Obj panel = CALL(0x08047228, Obj, Obj, int, int, int, int, int)(S->owner, 1, 0, 0, 320, 172);
    if (!panel) return;
    clear(panel, 0x10 | 0x4000 | 0x8000);
    add(panel, 2);
    style(panel, 0x08040b6c, 255);
    tint(panel, 0);
    S->panel = panel;
    D->confirm = D->feedback = D->adjust = 0;
    if (D->selected >= NSCENES) D->selected = 0;
    for (unsigned n = 0; n < PRESET_RING; n++) {
        Obj b = label(panel);
        if (!b) goto fail;
        clear(b, 0x10 | 0x4000 | 0x8000);
        add(b, 2);
        style(b, 0x08040c90, 0x0805d5a4);
        style(b, 0x08040b6c, 255);
        style(b, 0x08040c64, 5);
        style(b, 0x08040c5a, n < 4 ? 6 : 8);
        style(b, 0x08040c6e, n < 4 ? 0 : 2);
        size(b, n < 4 ? 201 : 111, 39);
        align(b, 1, n < 4 ? 2 : 207, preset_y(n));
        if (n < 4) {
            char title[] = {' ', ' ', ' ', 'P', '1' + n, 0};
            text(b, title);
            Obj summary = label(b);
            if (!summary) goto fail;
            clear(summary, 2 | 0x10 | 0x4000 | 0x8000);
            align(summary, 9, 27, -3);
            if (!mark(b, 4, 3, 3, 21, 0xffff)) goto fail;
        }
        listen(b, preset_event, 0, n);
    }
    Obj ring = mark(panel, 2, 2, 201, 39, 0);
    if (!ring) goto fail;
    style(ring, 0x08040b6c, 0);
    style(ring, 0x08040b76, 0xffff);
    style(ring, 0x08040b98, 2);
    style(ring, 0x08040c64, 5);
    paint_presets();
    if (EDIT) CALL(0x0801f838, void, void)();
    EDIT = 0xff;
    if (GROUP) {
        CALL(0x0803920c, void, Obj, int)(GROUP, 0);
        CALL(0x08039514, void, Obj, int)(GROUP, 0);
        CALL(0x080393dc, void, Obj)(GROUP);
        for (unsigned n = 0; n < PRESET_RING; n++)
            CALL(0x08039158, void, Obj, Obj)(GROUP, child(n));
        focus(child(D->selected));
    }
    S->open = PRESETS;
    preset_focus(dial ? D->selected : PRESET_RING);
    return;
fail:
    S->panel = 0;
    CALL(0x0803cfc4, void, Obj)(panel);
}
