
/* Reuse the five prior scene pages as an append-only bank of three
 * lighting slots. No native settings, channel, identity or TCM data.
 * One transaction spans a single page. The preceding complete bank stays
 * valid throughout erase, word programming and final commit. */
enum { MAGIC = 0x324c4758, COMMIT = 0x544d4f43, PAGE_SIZE = 2048, STRIDE = 512 };
enum { DONE = 1, EMPTY, LIMIT, FAULT };
static u32 crc(const volatile struct Bank *b) {
    u32 value = ~0u;
    const volatile u8 *p = (const volatile u8 *)b;
    for (unsigned j = 0; j < offsetof(struct Bank, crc); ++j) {
        value ^= p[j];
        for (unsigned n = 0; n < 8; n++)
            value = (value >> 1) ^ ((0u - (value & 1u)) & 0xedb88320u);
    }
    return ~value;
}
static int complete(const volatile struct Bank *b) {
    return b->magic == MAGIC && b->commit == COMMIT && b->reserved == 0 && b->crc == crc(b);
}
static int blank(u32 a, unsigned n) {
    while (n) {
        if (W(a) != ~0u) return 0;
        a += 4;
        n -= 4;
    }
    return 1;
}
static const volatile struct Bank *newest(void) {
    const volatile struct Bank *best = 0;
    u32 base = P->pages;
    for (unsigned j = 0; j < 20; j++) {
        const volatile struct Bank *b = (const volatile struct Bank *)(base + STRIDE * j);
        if ((!best || (int32_t)(b->seq - best->seq) > 0) && complete(b)) best = b;
    }
    return best;
}
static const volatile struct Scene *find_slot(unsigned n) {
    const volatile struct Bank *bank = newest();
    if (!bank || n >= 3) return 0;
    const volatile struct Scene *p = &bank->slots[n];
    return p->version == 2 && p->slot == n && p->used == 1 ? p : 0;
}
static int reusable(u32 a) {
    /* Explicit save can reuse an old A5/5A scene in this dedicated
     * reservation. A different record owner cannot be erased. */
    if (B(a) == 0xa5 && B(a + 1) == 0x5a && blank(a + 220, PAGE_SIZE - 220))
        return 1;
    for (unsigned j = 0; j < 4; j++, a += STRIDE) {
        if (!blank(a, STRIDE) && (W(a) != MAGIC ||
            !blank(a + sizeof(struct Bank), STRIDE - sizeof(struct Bank))))
            return 0;
    }
    return 1;
}
static int erase_page(u32 address) {
    if (P->chip == G0)
        FN(P->erase, void, unsigned)((address - 0x08000000u) >> 11);
    else if (P->chip == M4)
        FN(P->erase, void, unsigned)(address);
    else {
        u32 args[] = {0, address, 1, 0};
        FN(P->erase, void, u32 *, u32 *)(args, args + 3);
    }
    return blank(address, PAGE_SIZE);
}
static int write_bank(u32 dst, int erase) {
    if (P->chip != G0) FN(P->unlock, void, void)();
    int ok = !erase || erase_page(dst);
    unsigned saved = 0;
    if (P->chip == G0) {
        saved = enter();
        FN(P->unlock, void, void)();
    }
    u32 src = (u32)&S->work;
    for (unsigned j = 0; ok && j < sizeof(S->work); j += 4) {
        if (P->chip == G0) {
            W(0x40022010u) = BIT(31);
            W(0x40022010u) = BIT(23);
            W(0x40022010u) = BIT(15);
            FN(P->program, void, u32, u32, u32, u32)(1, dst + j, W(src + j), W(src + j + 4));
            ok = W(dst + j) == W(src + j);
            j += 4;
        } else if (P->chip == F0)
            FN(P->program, void, u32, u32, u32, u32)(2, dst + j, W(src + j), 0);
        else
            FN(P->program, void, u32, u32)(dst + j, W(src + j));
        ok = ok && W(dst + j) == W(src + j);
    }
    FN(P->lock, void, void)();
    if (P->chip == G0) leave(saved);
    return ok && complete((const volatile struct Bank *)dst);
}
static int legal_row(const volatile struct Row *r, unsigned i) {
    unsigned e = r->fec < 128 ? r->fec : 256 - r->fec;
    unsigned z = r->zoom;
    return r->mode <= OFF && (r->mode != TTL || legal_ttl(i)) &&
           (r->mode != M || allowed(r->power)) &&
           (e == 0 || e == 3 || e == 5 || e == 8 || e == 11 || e == 13 ||
            e == 16 || e == 19 || e == 21 || e == 24) &&
           (z == 0 || z == 24 || z == 28 || z == 35 || z == 50 || z == 70 ||
            z == 80 || z == 105 || z == 135 || z == 200) &&
           r->lamp <= 1 && r->fixed <= 1 && r->level >= 10 && r->level <= 100;
}
static unsigned store(unsigned n) {
    if (GROUP > WIDE) return LIMIT;
    const volatile struct Bank *last = newest();
    u32 page = last ? (u32)last & ~(PAGE_SIZE - 1u) : P->pages;
    u32 dst = 0;
    int erase = 0;
    for (unsigned idx = 0; idx < 5; ++idx) {
        if (reusable(page)) {
            for (unsigned k = 0; k < PAGE_SIZE; k += STRIDE) {
                /* Old storage owns its entire page. */
                if (B(page) != 0xa5 && blank(page + k, STRIDE)) {
                    dst = page + k;
                    break;
                }
            }
            if (!dst && (!last || idx)) {
                dst = page;
                erase = 1;
            }
        }
        if (dst) break;
        page += PAGE_SIZE;
        if (page >= P->pages + 5 * PAGE_SIZE) page = P->pages;
    }
    if (!dst) return FAULT;
    volatile struct Bank *bank = &S->work;
    for (unsigned j = 0; j < sizeof(*bank); j += 4)
        W((u32)bank + j) = last ? W((u32)last + j) : 0;
    bank->magic = MAGIC;
    bank->seq++;
    bank->commit = COMMIT;
    volatile struct Scene *p = &bank->slots[n];
    fill(p, sizeof(*p), 0);
    p->slot = n;
    p->version = 2;
    p->used = 1;
    unsigned irq = enter();
    p->group_mode = GROUP;
    for (unsigned i = 0; i < 16; i++) {
        if (!visible(i, GROUP)) continue;
        volatile struct Row *r = &p->row[i];
        r->mode = MODE(i);
        r->power = POWER(i);
        r->fec = FEC(i);
        r->zoom = ZOOM(i);
        r->lamp = LAMP(i);
        r->fixed = FIXED(i);
        r->level = LEVEL(i);
        if (!legal_row(r, i)) {
            leave(irq);
            return LIMIT;
        }
        /* Do not recycle a suspended group as an ordinary OFF scene. */
        if (!allowed(r->power)) {
            leave(irq);
            return LIMIT;
        }
    }
    leave(irq);
    bank->crc = crc(bank);
    return write_bank(dst, erase) ? DONE : FAULT;
}
static unsigned recall(unsigned n) {
    const volatile struct Scene *p = find_slot(n);
    if (!p) return EMPTY;
    /* A different group bank can expose different addresses. Require a
     * deliberate selection of that bank before restoring any row. */
    if (p->group_mode != GROUP || GROUP > WIDE) return LIMIT;
    for (unsigned i = 0; i < 16; i++) {
        if (!visible(i, GROUP)) continue;
        const volatile struct Row *r = &p->row[i];
        if (!legal_row(r, i) || !allowed(r->power)) return LIMIT;
    }
    unsigned irq = enter();
    for (unsigned i = 0; i < 16; i++) {
        if (!visible(i, GROUP)) continue;
        const volatile struct Row *r = &p->row[i];
        MODE(i) = r->mode;
        POWER(i) = r->power;
        FEC(i) = r->fec;
        ZOOM(i) = r->zoom;
        LAMP(i) = r->lamp;
        FIXED(i) = r->fixed;
        LEVEL(i) = r->level;
        S->hold &= ~BIT(i);
    }
    leave(irq);
    return DONE;
}
