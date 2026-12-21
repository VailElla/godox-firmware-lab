/* iT30Pro. The native settings scan uses the final 25 x 80
 * bytes at 0x0800b800 in erase sector 2. Nothing below is an erase-on-save
 * path. Never write the application, native settings, or the board word at
 * 0x08008000. A foreign or damaged journal fails closed. */
enum { NSCENES = 4, NROWS = 9, LOG_BASE = 0x0800a000u, LOG_END = 0x0800b800u };
enum { SCENE_V1 = 0x31525040u, TOMBSTONE = 4, COMPLETE = 0x214b4f50u };
struct saved_row {
    u8 flags;                    /* flash mode and lamp mode, two bits each */
    u8 power, fec, pct, cct, mm; /* keep exact lens position, not a detent index */
};
typedef union {
    struct {
        u32 tag;
        u16 mask;
        u8 mono, boost;
        struct saved_row rows[NROWS];
        u8 reserved[2];
        u32 crc32, commit;
    };
    u32 words[18];
} Scene;
_Static_assert(sizeof(Scene) == 72 && offsetof(Scene, crc32) == 64, "scene format");
enum { NLOG = (LOG_END - LOG_BASE) / sizeof(Scene), NWORDS = sizeof(Scene) / 4 };
static const Scene *const journal = (const Scene *)LOG_BASE;
struct index {
    const Scene *slot[NSCENES];
    unsigned next;
};
static u32 scene_crc(const Scene *r) {
    u32 c = ~0u;
    const u8 *p = (const u8 *)r;
    for (unsigned i = 0; i < offsetof(Scene, crc32); ++i) {
        c ^= p[i];
        for (unsigned j = 0; j < 8; ++j) c = (c >> 1) ^ ((0u - (c & 1)) & 0xedb88320u);
    }
    return ~c;
}
static int erased(const Scene *r) {
    for (unsigned j = 0; j < NWORDS; ++j)
        if (r->words[j] != ~0u) return 0;
    return 1;
}
/* Header first, commit last. An interrupted write consumes its position
 * without superseding the previous save. Never reuse a partially written row. */
static int read_index(struct index *book) {
    for (unsigned s = 0; s < NSCENES; ++s) book->slot[s] = 0;
    book->next = 0;
    for (unsigned n = 0; n < NLOG; n++) {
        const Scene *r = journal + n;
        if (r->tag == ~0u && erased(r)) continue;
        if ((r->tag & ~7u) != SCENE_V1 || n != book->next) return 0;
        book->next = n + 1;
        if (r->commit != COMPLETE) {
            if ((r->commit & COMPLETE) != COMPLETE) return 0;
            continue;
        }
        if (r->crc32 != scene_crc(r)) return 0;
        book->slot[r->tag & 3] = (r->tag & TOMBSTONE) ? 0 : r;
    }
    return 1;
}
static int equal_scene(const Scene *a, const Scene *b) {
    for (unsigned i = 0; i < NWORDS; ++i)
        if (a->words[i] != b->words[i]) return 0;
    return 1;
}
#define FLASH_STATUS (*(volatile u32 *)0x40023c0cu)
#define FLASH_CONTROL (*(volatile u32 *)0x40023c10u)
static int append_scene(unsigned n, const Scene *value) {
    if (n >= NLOG || value->commit != COMPLETE || value->crc32 != scene_crc(value)) return 0;
    unsigned irq = lock();
    const Scene *dest = journal + n;
    int ok = 0;
    if (irq || B(K_FLASH_BUSY) || (FLASH_STATUS & 0x10000u) || !(FLASH_CONTROL & 0x80000000u) ||
        !erased(dest))
        goto out;
    /* Use the same unlock / word-program / lock calls as the native writer.
     * value always lives on the stack. Verify all data before committing. */
    ok = !CALL(K_FLASH_UNLOCK, unsigned, void)();
    for (unsigned j = 0; ok && j < NWORDS; ++j) {
        if (j == NWORDS - 1) {
            /* The erased check can populate the data cache. Invalidate it
             * before comparing the full payload, then commit one last word. */
            CALL(K_INVALIDATE_CACHE, void, void)();
            for (unsigned k = 0; k < j; ++k)
                if (*(volatile u32 *)&dest->words[k] != value->words[k]) ok = 0;
            if (!ok) break;
        }
        u32 address = (u32)&dest->words[j];
        FLASH_STATUS = 0xf3;
        ok = !CALL(K_FLASH_PROGRAM, unsigned, unsigned, u32, u32, u32)(2, address, value->words[j], 0);
    }
    CALL(K_FLASH_LOCK, void, void)();
    CALL(K_INVALIDATE_CACHE, void, void)();
    ok = ok && (FLASH_CONTROL & 0x80000000u) && equal_scene(value, dest);
out:
    unlock(irq);
    return ok;
}

/* Replace only the normal 25-record rollover, never factory reset. The
 * original erase and native record 0 have priority. If power is lost during
 * that shared erase there is no independent sector to recover from. */
void gr_rollover(void) {
    Scene keep[NSCENES];
    struct index book;
    unsigned count = 0;
    if (read_index(&book)) {
        for (unsigned s = 0; s < NSCENES; ++s) {
            if (!book.slot[s]) continue;
            for (unsigned j = 0; j < NWORDS; ++j) keep[count].words[j] = book.slot[s]->words[j];
            ++count;
        }
    }
    CALL(K_ERASE, void, void)();
    B(K_RECORD_INDEX) = 0;
    CALL(K_EEP_WRITE, void, unsigned)(0);
    if (!count || B(LOG_END) != 0x5a) return;
    for (unsigned i = 0; i < 80; ++i)
        if (B(LOG_END + i) != B(K_READ_RECORD + i)) return;
    if (!read_index(&book) || book.next) return;
    for (unsigned s = 0; s < count; ++s)
        if (!append_scene(s, keep + s)) break;
}

/* Optional independent LED flash CCT inside the same 72-byte record.
 * Keep old rows byte-for-byte when no flash CCT is known. The top nibble
 * is always nonzero for 18..100, so a previous reader declines this
 * scene instead of treating flash temperature as continuous light.
 * EV compensation (up to ±24) fits in six signed bits. Percent fits in 7.
 * A separate tag protects ordinary rows with a damaged high nibble. */
static unsigned flash_code(const struct saved_row *v) {
    if (v->flags < 16) return 0;
    return ((v->flags >> 4) << 3) | ((v->pct >> 7) << 2) | (v->fec >> 6);
}
static int saved_fec(const struct saved_row *v) {
    return v->flags < 16 ? (int8_t)v->fec : (int)((v->fec & 63) ^ 32) - 32;
}
static unsigned saved_pct(const struct saved_row *v) {
    return v->flags < 16 ? v->pct : v->pct & 127;
}
static int scene_valid(const Scene *r) {
    unsigned ttl = 0, marker = 0;
    if ((r->tag & ~3u) != SCENE_V1 || (r->mask & ~AVAILABLE) || r->mono > 1 || r->boost > 1 ||
        r->commit != COMPLETE || r->crc32 != scene_crc(r))
        return 0;
    for (unsigned k = 0; k < NROWS; ++k) {
        unsigned i = grid_index(k);
        const struct saved_row *v = r->rows + k;
        unsigned mode = v->flags & 3, lamp = (v->flags >> 2) & 3;
        int f = saved_fec(v);
        unsigned pct = saved_pct(v), flash = flash_code(v);
        if (flash) {
            if (flash < 18 || flash > 100) return 0;
            marker = 0xc3;
        }
        if (!(r->mask & BIT(i))) {
            if (v->flags || v->power || v->fec || v->pct || v->cct || v->mm) return 0;
            continue;
        }
        if (mode > OFF || !allowed(v->power) || f < -FEC_LIMIT || f > FEC_LIMIT ||
            v->mm == 255 || (pct && (pct < 10 || pct > 100)) ||
            (v->cct && (v->cct < 18 || v->cct > 100)) || (lamp == FIXED && !pct))
            return 0;
        if (mode == TTL && (!ttl_group(i) || ++ttl > SLOTS)) return 0;
        if (v->power == BOOST && mode != MANUAL) return 0;
        if (mode == MANUAL && !v->power && r->boost && !OD_ALLOWED) return 0;
    }
    return r->reserved[0] == marker && r->reserved[1] == 0;
}
static void capture_scene(Scene *r, unsigned slot, int remove) {
    for (unsigned j = 0; j < NWORDS; ++j) r->words[j] = 0;
    r->tag = SCENE_V1 | slot | (remove ? TOMBSTONE : 0);
    if (!remove) {
        unsigned irq = lock();
        save_slots();
        r->mask = S->mask;
        r->mono = D->mono;
        /* New scenes carry FE per group. Old boost metadata is read only. */
        for (unsigned k = 0; k < NROWS; ++k) {
            unsigned i = grid_index(k);
            if (!(r->mask & BIT(i))) continue;
            volatile struct lamp *l = &D->group[i];
            struct saved_row *v = r->rows + k;
            v->flags = S->mode[i] | (l->mode << 2);
            v->mm = l->zoom;
            v->power = output(i) == BOOST && S->mode[i] != MANUAL ? 0 : output(i);
            v->fec = S->fec[i];
            v->pct = l->pct;
            v->cct = l->cct;
            unsigned flash = STANDALONE ? FLASH_K(i) : 0;
            if (flash) {
                r->reserved[0] = 0xc3;
                v->flags |= (flash >> 3) << 4;
                v->pct |= (flash & 4) << 5;
                v->fec = (v->fec & 63) | ((flash & 3) << 6);
            }
        }
        unlock(irq);
    }
    r->crc32 = scene_crc(r);
    r->commit = COMPLETE;
}

/* Save/delete are explicit. A full log must wait for the next ordinary
 * settings rollover; a preset action can never erase the settings sector. */
static int store_scene(unsigned s, int remove) {
    struct index book;
    Scene draft;
    if (s >= NSCENES || !read_index(&book) || (remove && !book.slot[s])) return 0;
    capture_scene(&draft, s, remove);
    if (!remove && !scene_valid(&draft)) return 0;
    if (book.slot[s] && equal_scene(&draft, book.slot[s])) return 1;
    return append_scene(book.next, &draft);
}

/* Don't replay local power, camera, channel/ID, pairing, pending TX jobs,
 * live-row assignments, LVGL state, or a display proxy for low power. */
static int recall_scene(unsigned s) {
    struct index book;
    if (s >= NSCENES || !read_index(&book)) return 0;
    const Scene *r = book.slot[s];
    if (!r || !scene_valid(r)) return 0;
    unsigned irq = lock();
    if (S->busy || !TX || IS_MULTI || (B(0x20000079) & 0x80) || B(K_SHOT)) {
        unlock(irq);
        return 0;
    }
    unsigned before = S->mask;
    S->retired = (S->retired | before) & ~r->mask;
    clear_tcm();
    S->mask = r->mask;
    D->mono = r->mono;
    D->camera = 0;
    D->primed = 0;
    D->manual = 0;
    for (unsigned k = 0; k < NROWS; ++k) {
        unsigned i = grid_index(k);
        if (!(r->mask & BIT(i))) {
            if (before & BIT(i)) retire(i);
            S->mode[i] = OFF;
            continue;
        }
        const struct saved_row *v = r->rows + k;
        volatile struct lamp *l = &D->group[i];
        unsigned lit = l->mode >= FIXED || (l->jobs & LAMP_JOB);
        unsigned mm = l->zoom;
        l->jobs = 0;
        D->queued &= ~BIT(i);
        S->mode[i] = v->flags & 3;
        S->fec[i] = saved_fec(v);
        unsigned p = v->power;
        if (r->boost && !p && S->mode[i] == MANUAL) p = BOOST;
        D->held &= ~BIT(i);
        S->power[i] = proxy_for(p);
        l->low = p > 100 ? p : 0;
        l->mode = (v->flags >> 2) & 3;
        if (l->mode == UNKNOWN && lit) l->mode = DARK;
        l->pct = saved_pct(v);
        FLASH_K(i) = STANDALONE ? flash_code(v) : 0;
        l->cct = v->cct;
        l->zoom = v->mm;
        if (l->zoom) D->manual |= BIT(i);
        if (l->mode) queue(i, LAMP_JOB);
        if (l->cct) queue(i, CCT_JOB);
        if (LED_FLASH && FLASH_K(i)) queue(i, FLASH_JOB);
        if (l->zoom || (lens_mm() && (mm || (v->flags & 3) != OFF))) queue(i, ZOOM_JOB);
    }
    S->first = 0;
    /* Force retransmission even for two identical native proxy levels. */
    S->loaded = 0;
    load_slots();
    S->pending = 1;
    bind_view();
    B(K_DIRTY) = 1;
    unlock(irq);
    return 1;
}
