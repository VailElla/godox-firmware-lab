
/* Four lighting scenes. Do not reuse RC9's pages D/E, which also carry
 * All-Shoot. Never write the device settings page F or a foreign page.
 * Each page has eight append positions, with a commit word programmed last.
 * Controllers without the two 4 KiB pages return a read-only error. */
enum {
    BANK_A = 0x081fb000, BANK_B = 0x081fc000, PAGE_BYTES = 4096,
    VOLUME = 0x3356474c, COMMIT = 0x34544d43,
    NO_SPACE = 1, OUTSIDE, EMPTY, BUSY, DONE
};
struct SceneGroup {
    u8 mode, level, fec, zoom, lamp, pct, led, flash;
};
struct Scene {
    u16 mask;
    u8 version, index;
    struct SceneGroup group[9];
};
struct Bank {
    u32 magic, gen;
    struct Scene scene[4];
    u32 checksum, commit;
};
#define BANK ((volatile struct Bank *)0x1000fb18u)
_Static_assert(sizeof(struct Scene) == 76, "V100 scene layout mismatch");
_Static_assert(sizeof(struct Bank) <= 512, "Scene workspace exceeds CCM allocation");

static u32 check_bank(const volatile struct Bank *bank) {
    u32 a = ~0u;
    const volatile u8 *p = (const volatile u8 *)bank;
    for (unsigned j = 0; j < offsetof(struct Bank, checksum); j++) {
        a ^= p[j];
        for (unsigned n = 0; n < 8; n++) a = (a >> 1) ^ ((0u - (a & 1u)) & 0xedb88320u);
    }
    return ~a;
}
static int is_blank(u32 start, unsigned count) {
    for (unsigned j = 0; j < count; j += 4)
        if (W(start + j) != ~0u) return 0;
    return 1;
}
static int valid_bank(const volatile struct Bank *b) {
    return b->magic == VOLUME && b->commit == COMMIT && b->checksum == check_bank(b);
}
static u32 scan_bank(int writing) {
    if (H(0x1fff7a22) != 2048)
        return 0;
    const volatile struct Bank *best = 0;
    u32 blank[2] = {0};
    int foreign = 0;
    for (unsigned p = 0; p < 2; p++) {
        for (unsigned i = 0; i < 8; i++) {
            u32 slot = BANK_A + p * PAGE_BYTES + i * 512;
            const volatile struct Bank *b = (const volatile struct Bank *)slot;
            if (is_blank(slot, 512)) {
                if (!blank[p]) blank[p] = slot;
                continue;
            }
            if (b->magic != VOLUME || !is_blank(slot + sizeof(*b), 512 - sizeof(*b))) {
                /* A partial first word occupies an unusable slot. An
                 * unrelated record anywhere prevents programming. */
                if ((b->magic & VOLUME) != VOLUME || !is_blank(slot + 4, 508))
                    foreign = 1;
                continue;
            }
            if (valid_bank(b) && (!best || (int32_t)(b->gen - best->gen) > 0))
                best = b;
        }
    }
    if (!writing) {
        if (best)
            for (unsigned j = 0; j < sizeof(*BANK); j += 4)
                W((u32)BANK + j) = W((u32)best + j);
        else {
            memset((void *)BANK, 0, sizeof(*BANK));
            BANK->magic = VOLUME;
        }
        return !foreign || best;
    }
    if (foreign || (best && best->gen != BANK->gen) || (!best && BANK->gen))
        return 0;
    unsigned p = (u32)best >= BANK_B;
    if (blank[p]) return blank[p];
    if (blank[p ^ 1]) return blank[p ^ 1];
    /* Reclaim only the older page. Require a valid copy on the other one. */
    return best ? (p ? BANK_A : BANK_B) : 0;
}
static int commit_scene(void) {
    u32 dst = scan_bank(1);
    if (!dst || SHOT || (FLAGS & 128) || S->busy)
        return 0;
    BANK->gen++;
    BANK->checksum = check_bank(BANK);
    BANK->commit = COMMIT;
    FN(K_FLASH_LOCK + 0xd0, void, void)();
    FN(K_FLASH_LOCK - 12, void, unsigned)(0xd3);
    int ok = is_blank(dst, 512);
    if (!ok && !(dst & (PAGE_BYTES - 1)))
        ok = !FN(K_FLASH_LOCK + 0x10, int, unsigned)(dst) && is_blank(dst, PAGE_BYTES);
    for (unsigned j = 0; ok && j < sizeof(*BANK); j += 4) {
        u32 word = W((u32)BANK + j);
        ok = !FN(K_FLASH_LOCK + 0xf8, int, unsigned, unsigned)(dst + j, word) && W(dst + j) == word;
    }
    FN(K_FLASH_LOCK, void, void)();
    return ok && valid_bank((const volatile struct Bank *)dst);
}
static unsigned scene_check(const volatile struct Scene *p, unsigned index) {
    if (p->version != 1 || p->index != index || (p->mask & ~SUPPORTED))
        return EMPTY;
    for (unsigned k = 0; k < 9; k++) {
        unsigned i = tile_index[k];
        const volatile struct SceneGroup *g = &p->group[k];
        int fec = (int8_t)g->fec;
        if (g->mode > OFF || (g->mode == TTL && i >= NATIVE_COUNT) ||
            (g->mode != OFF && !(p->mask & BIT(i))) ||
            (g->level > 130 && g->level != BOOST) || g->zoom > 9 ||
            g->lamp > PROP || g->pct > 100 || (g->lamp >= FREE && g->pct < 10) ||
            (g->led && (g->led < 28 || g->led > 60)) ||
            (g->flash && (g->flash < 18 || g->flash > 100)) ||
            (MOUNT_C ? (fec < -24 || fec > 24) : (fec < -18 || fec > 18)))
            return OUTSIDE;
        if (g->mode == MANUAL && !allowed(g->level)) return OUTSIDE;
    }
    return 0;
}
static void capture_scene(volatile struct Scene *p, unsigned index) {
    p->version = 1;
    p->index = index;
    p->mask = S->mask & SUPPORTED;
    for (unsigned k = 0; k < 9; k++) {
        unsigned i = tile_index[k];
        const volatile struct Remote *l = &S->group[i];
        volatile struct SceneGroup *g = &p->group[k];
        g->mode = (p->mask & BIT(i)) ? flash_mode(i) : OFF;
        g->level = g->mode == MANUAL ? output(i) : (unsigned)limit(*power(i), 0, 100);
        g->fec = i < NATIVE_COUNT ? *compensation(i) : 0;
        g->zoom = zoom_index(i);
        g->lamp = l->lamp;
        g->pct = l->level;
        g->led = l->kelvin;
        g->flash = S->flash_k[i];
    }
}
static void restore_scene(const volatile struct Scene *p) {
    unsigned irq = lock();
    forget_meter();
    S->warning = 0;
    unsigned old = S->mask;
    S->mask = (old & ~SUPPORTED) | p->mask;
    for (unsigned k = 0; k < 9; k++) {
        unsigned i = tile_index[k];
        if (!((old | p->mask) & BIT(i))) continue;
        const volatile struct SceneGroup *g = &p->group[k];
        volatile struct Remote *l = &S->group[i];
        int lit = l->lamp >= FREE || FN(K_LAMP_GET, int, unsigned)(i) > 0;
        clear_remote(i);
        set_mode(i, g->mode);
        if (g->mode == MANUAL)
            set_power(i, g->level);
        else {
            *power(i) = limit(g->level, 0, remote_max() > 100 ? 100 : remote_max());
            if (g->mode == OFF) changed(i, RETIRE);
        }
        if (i < NATIVE_COUNT) *compensation(i) = g->fec;
        FN(0x080bcda0, int, unsigned, unsigned)(i, g->zoom);
        if (p->mask & BIT(i)) {
            changed(i, ZOOM);
            l->kelvin = g->led;
            S->flash_k[i] = g->flash;
            l->lamp = g->lamp;
            l->level = g->pct;
            if (l->lamp == PROP) S->follow |= BIT(i);
            if (S->flash_target ? g->flash : g->led)
                changed(i, S->flash_target ? STROBE_CCT : TEMP);
        }
        if (lit && !l->lamp) l->lamp = DARK;
        if (l->lamp) {
            FN(K_LAMP_SET, int, unsigned, unsigned)(i, l->lamp == DARK ? 0 : (l->level + 5) / 10);
            changed(i, LAMP);
        }
    }
    SAVE = 1;
    unlock(irq);
    project(-1);
}
static void open_bank(void) {
    S->confirm = 0;
    S->slot &= 3;
    S->memory = scan_bank(0);
    S->error = S->memory ? 0 : NO_SPACE;
}
static void scene_action(unsigned key) {
    if (key < 4) {
        S->slot = key;
        S->confirm = 0;
        S->error = S->memory ? 0 : NO_SPACE;
        return;
    }
    if (!S->memory || key > 6)
        return;
    if (SHOT || S->busy || (FLAGS & 128)) {
        S->error = BUSY;
        S->confirm = 0;
        return;
    }
    volatile struct Scene *p = &BANK->scene[S->slot];
    unsigned error = scene_check(p, S->slot);
    if ((key == 4 && error) || (key == 6 && error == EMPTY)) {
        S->error = error;
        S->confirm = 0;
        return;
    }
    if (S->confirm != key) {
        S->confirm = key;
        S->error = 0;
        return;
    }
    S->confirm = 0;
    if (key == 4) {
        restore_scene(p);
        close_panel();
        return;
    }
    if (key == 5) {
        unsigned irq = lock();
        capture_scene(p, S->slot);
        unlock(irq);
    } else
        memset((void *)p, 0, sizeof(*p));
    error = key == 5 ? scene_check(p, S->slot) : 0;
    if (error || !commit_scene()) {
        open_bank();
        S->error = error ? error : NO_SPACE;
    } else
        S->error = DONE;
}
