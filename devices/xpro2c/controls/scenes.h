/* A complete update contains all five slots. Two copies per page.
 * The native 0x0801e800 page stays read-only, including on first use.
 * A valid slot in the new bank has precedence over a legacy scene. */
enum { MAGIC = 0x32475058, COMMIT = 0x544d4f43, PAGE = 2048, STRIDE = 1024 };
enum { SAVED = 1, LOADED, EMPTY, RANGE, FAULT, RETRY, HELD };

static u32 crc(const volatile struct Bank *b) {
    u32 v = ~0u;
    const volatile u8 *p = (const volatile u8 *)b;
    for (unsigned j = 0; j < offsetof(struct Bank, crc); ++j) {
        v ^= p[j];
        for (unsigned k = 0; k < 8; ++k)
            v = (v >> 1) ^ ((0u - (v & 1u)) & 0xedb88320u);
    }
    return ~v;
}
static unsigned blank(u32 ptr, unsigned n) {
    for (unsigned i = 0; i < n; i += 4)
        if (W(ptr + i) != ~0u) return 0;
    return 1;
}
static int complete(const volatile struct Bank *b) {
    return b->magic == MAGIC && b->commit == COMMIT && b->crc == crc(b);
}
static const volatile struct Bank *latest(void) {
    const volatile struct Bank *best = 0;
    for (unsigned j = 0; j < 4; ++j) {
        const volatile struct Bank *b = (const volatile struct Bank *)(P->pages + j * STRIDE);
        if (complete(b) && (!best || (int32_t)(b->seq - best->seq) > 0)) best = b;
    }
    return best;
}
/* Do not erase any page containing unrelated data. A write to a new
 * page can lose power before it has produced a complete record. */
static int owned(u32 base) {
    for (unsigned j = 0; j < 2; ++j, base += STRIDE) {
        if (blank(base, STRIDE)) continue;
        if (W(base) != MAGIC || !blank(base + sizeof(struct Bank), STRIDE - sizeof(struct Bank)))
            return 0;
    }
    return 1;
}
static int program(u32 dst, unsigned erase) {
    unsigned irq = enter();
    if (erase) {
        FN(P->erase, void, u32)(dst);
        if (P->settle) FN(P->settle, void, unsigned)(30);
    } else {
        FN(P->unlock, void, void)();
    }
    int ok = blank(dst, erase ? PAGE : STRIDE);
    /* STM32F0 program type WORD. Check the return code and readback.
     * commit is the last word of the bank and is never programmed early. */
    for (unsigned i = 0; ok && i < sizeof(struct Bank); i += 4) {
        u32 value = W((u32)&S->work + i);
        ok = !FN(P->program, unsigned, u32, u32, u32, u32)(2, dst + i, value, 0)
             && W(dst + i) == value;
    }
    FN(P->lock, void, void)();
    leave(irq);
    return ok && complete((const volatile struct Bank *)dst);
}
static unsigned store(const volatile struct Bank *last) {
    u32 page = last ? (u32)last & ~(PAGE - 1u) : P->pages;
    for (unsigned n = 0; n < 2; ++n) {
        if (owned(page)) {
            for (unsigned j = 0; j < 2; ++j) {
                u32 dest = page + j * STRIDE;
                if (blank(dest, STRIDE)) return program(dest, 0) ? SAVED : FAULT;
            }
            if (!last || n)
                return program(page, 1) ? SAVED : FAULT;
        }
        page = page == P->pages ? page + PAGE : P->pages;
    }
    return FAULT;
}
static unsigned valid_row(const volatile struct Row *r, unsigned group) {
    unsigned mag = r->fec & 128 ? 256 - r->fec : r->fec;
    unsigned z = r->zoom;
    if (r->mode > OFF || (r->mode == TTL && !metered(group))) return 0;
    if (mag > (P->brand == 1 ? 24 : 18) || r->lamp > 1 || r->fixed > 1 || r->level < 10 || r->level > 100) return 0;
    if (z && z != 24 && z != 28 && z != 35 && z != 50 && z != 70 &&
        z != 80 && z != 105 && z != 135 && z != 200) return 0;
    return allowed(r->power);
}
static unsigned snapshot(unsigned slot) {
    if (slot >= 5 || WIDE > 1) return RANGE;
    const volatile struct Bank *last = latest();
    volatile struct Bank *b = &S->work;
    for (unsigned j = 0; j < sizeof(*b); j += 4)
        W((u32)b + j) = last ? W((u32)last + j) : 0;
    volatile struct Scene *p = &b->slots[slot];
    unsigned irq = enter();
    fill(p, sizeof(*p), 0);
    p->slot = slot;
    p->used = 1;
    p->version = 1;
    p->wide = WIDE;
    for (unsigned i = 0; i < 16; ++i) {
        if (!visible(i)) continue;
        volatile struct Row *r = &p->rows[i];
        r->mode = MODE(i);
        r->power = POWER(i);
        r->fec = FEC(i);
        r->zoom = ZOOM(i);
        r->lamp = LAMP(i);
        r->fixed = FIXED(i);
        r->level = LEVEL(i);
        if (!valid_row(r, i)) {
            leave(irq);
            return RANGE;
        }
    }
    leave(irq);
    if (last) {
        unsigned i = 0;
        const volatile u8 *old = (const volatile u8 *)&last->slots[slot];
        while (i < sizeof(*p) && old[i] == ((volatile u8 *)p)[i]) ++i;
        if (i == sizeof(*p)) return SAVED;
    }
    b->magic = MAGIC;
    b->seq++;
    b->commit = COMMIT;
    b->crc = crc(b);
    return store(last);
}
static const volatile struct Scene *legacy(unsigned slot) {
    const volatile u8 *old = (const volatile u8 *)(0x0801e800u + slot * 256u);
    if (old[0] != 0xa5 || old[1] != 0x5a) return 0;
    volatile struct Scene *p = &S->work.slots[0];
    p->wide = old[163];
    p->used = 1;
    p->slot = slot;
    p->version = 1;
    for (unsigned i = 0; i < 16; ++i) {
        volatile struct Row *r = &p->rows[i];
        r->mode = old[4 + i];
        r->zoom = old[20 + i];
        r->power = old[36 + i];
        r->fec = old[52 + i];
        r->lamp = old[84 + i];
        r->fixed = old[100 + i];
        r->level = old[116 + i];
    }
    return p;
}
static unsigned restore(unsigned slot) {
    if (slot >= 5) return EMPTY;
    guard();
    const volatile struct Bank *last = latest();
    const volatile struct Scene *p = last ? &last->slots[slot] : 0;
    if (!p || !p->used) p = legacy(slot);
    if (!p) return EMPTY;
    if (p->slot != slot || p->version != 1 || p->used != 1 ||
        p->wide > 1 || p->wide != WIDE) return RANGE;
    unsigned irq = enter();
    for (unsigned i = 0; i < 16; ++i) {
        /* A scene never removes an unrelated, suspended request. */
        if (visible(i) && ((S->hold & BIT(i)) || !valid_row(&p->rows[i], i))) {
            leave(irq);
            return RANGE;
        }
    }
    forget();
    for (unsigned i = 0; i < 16; ++i) {
        if (!visible(i)) continue;
        const volatile struct Row *r = &p->rows[i];
        MODE(i) = r->mode;
        POWER(i) = r->power;
        FEC(i) = r->fec;
        ZOOM(i) = r->zoom;
        LAMP(i) = r->lamp;
        FIXED(i) = r->fixed;
        LEVEL(i) = r->level;
    }
    leave(irq);
    return LOADED;
}
void panel_save(unsigned slot) {
    notify(snapshot(slot), slot);
}
void panel_load(unsigned slot) {
    notify(restore(slot), slot);
}
