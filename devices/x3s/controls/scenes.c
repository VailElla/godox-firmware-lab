/* X3 four-scene journal. Flash I/O always uses RAM as its source.
 * A committed page is authoritative only after header AND body validation. */
#include <stdint.h>
#include <stddef.h>
#include "detail.h"
#include "eligibility.h"

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;

typedef struct {
    u8 mode, power, fec, flags, lamp, prop;
} Group;

typedef struct {
    u16 magic;
    u8 version, index, present, selected;
    u16 crc;
    Group groups[9];
    u8 zoom, auto_zoom;
    u8 manual[9], cct[9], reserved[2];
} Scene;

typedef struct {
    Scene slot[4];
    u32 magic, generation;
    u8 valid, last;
    u16 crc;
    u32 commit;
} Page;

typedef struct {
    void (*unlock)(void);
    void (*lock)(void);
    unsigned (*erase)(u32);
    int (*write)(u32, const void *, u32);
    volatile Group *group;
    volatile u8 *minimum;
    volatile u8 *zoom;
    volatile u8 *ui;
    volatile u8 *save;
    volatile u8 *multi;
    unsigned ttl_groups;
    volatile u8 *od_choice;
    const unsigned *has_od, *has_cct;
} Hooks;

#define HW ((const Hooks *)0x080f4004u)
#define A ((const Page *)0x080f6000u)
#define B ((const Page *)0x080f6800u)
#define MAGIC 0x34525350u
#define COMMIT 0x5aa55a5au
#define SLOT 0x3450
#define VERSION 3
#define MANUAL 0
#define TTL 1
#define SHOW 0x80
#define ARMED 0x40

_Static_assert(sizeof(Scene) == 84 && sizeof(Page) == 352, "X3 scene ABI");
_Static_assert(sizeof(Hooks) <= 60 && sizeof(void *) == 4, "X3 hook table");

u16 preset_crc16(const void *data, unsigned length) {
    const u8 *p = data;
    u16 crc = 0xffff;
    while (length--) {
        crc ^= *p++ << 8;
        for (int j = 0; j < 8; ++j)
            crc = (crc << 1) ^ ((crc & 0x8000) ? 0x1021 : 0);
    }
    return crc;
}

static int intact(const Scene *s, unsigned index) {
    return s->magic == SLOT && s->version == VERSION && s->index == index &&
           s->present == 1 && s->crc == preset_crc16(s->groups, sizeof(*s) - 8);
}

u32 preset_check_sector(const Page *p) {
    if (p->magic != MAGIC || p->commit != COMMIT || !p->generation ||
        p->valid >= 16 || p->last >= 4 || p->crc != preset_crc16(p, offsetof(Page, crc)))
        return 0;
    return p->generation;
}

const Page *preset_active(void) {
    u32 a = preset_check_sector(A);
    u32 b = preset_check_sector(B);
    if (!a) return b ? B : 0;
    return b && (int32_t)(b - a) > 0 ? B : A;
}

/* Ordinals 6..8 stay at radio addresses 1..3, skipping native address 0. */
static volatile Group *native(unsigned i) {
    return HW->group + i + (i >= 6);
}

static void copy(void *out, const void *in, unsigned n) {
    u8 *q = out;
    const u8 *p = in;
    while (n--) *q++ = *p++;
}

static int allowed(const Scene *s) {
    if (s->zoom < 24 || s->zoom > 200 || s->auto_zoom > 1) return 0;
    unsigned count = 0;
    for (unsigned i = 0; i < 9; ++i) {
        const Group *g = s->groups + i;
        if (!(g->flags & SHOW)) continue;
        if (!valid_zoom(s->manual[i])) return 0;
        if (LIGHTING && s->cct[i] && (*HW->has_cct != 1 || s->cct[i] < 28 || s->cct[i] > 60))
            return 0;
        if (g->mode > TTL || (g->mode == TTL && i >= ttl_addresses(HW->ttl_groups)) || g->prop > 1) return 0;
        if (g->fec > 60 || (g->lamp & 127) < 10 || (g->lamp & 127) > 100) return 0;
        if (g->power == 254 && (*HW->has_od != 1 || (*HW->od_choice & 254) != 0xb4))
            return 0;
        if (g->power > 130 && g->power != 254 && g->power != 255) return 0;
        if (g->mode == MANUAL && (g->flags & ARMED) &&
            g->power > *HW->minimum && g->power != 254) return 0;
        ++count;
    }
    return count == s->selected;
}

static void capture(Scene *s, unsigned index) {
    for (unsigned i = 0; i < sizeof(*s); ++i) ((u8 *)s)[i] = 0;
    s->magic = SLOT;
    s->version = VERSION;
    s->index = index;
    s->present = 1;
    for (unsigned i = 0; i < 9; ++i) {
        volatile Group *src = native(i);
        if (!(src->flags & SHOW)) continue;
        ++s->selected;
        s->groups[i] = *src;
        s->groups[i].prop &= 1;
        unsigned slot = i + (i >= 6);
        s->manual[i] = DETAIL->zoom[slot];
        if (LIGHTING) s->cct[i] = DETAIL->cct[slot];
    }
    s->zoom = HW->zoom[0];
    s->auto_zoom = HW->zoom[1];
    s->crc = preset_crc16(s->groups, sizeof(*s) - 8);
}

static int program(const void *dest, const void *data, unsigned n) {
    const u8 *src = data;
    const volatile u8 *dst = dest;
    if (!HW->write((u32)dest, data, n)) return 0;
    for (unsigned i = 0; i < n; ++i)
        if (src[i] != dst[i]) return 0;
    return 1;
}

int preset_commit_slot(unsigned slot, unsigned save) {
    if (slot >= 4 || save > 1 || *HW->multi & 128) return 0;
    const Page *old = preset_active();
    const Page *next = old == A ? B : A;
    unsigned mask = old ? old->valid : 0;
    unsigned bit = 1u << slot;
    if (!save && !(mask & bit)) return 0;
    Page draft;
    if (old) copy(&draft, old, sizeof(draft));
    else for (unsigned i = 0; i < sizeof(draft); ++i) ((u8 *)&draft)[i] = 0;
    if (save) {
        capture(draft.slot + slot, slot);
        if (!allowed(draft.slot + slot)) return 0;
    } else {
        for (unsigned i = 0; i < sizeof(Scene); ++i) ((u8 *)(draft.slot + slot))[i] = 0;
    }
    draft.magic = MAGIC;
    draft.valid = save ? (mask | bit) : (mask & ~bit);
    draft.last = slot;
    if (++draft.generation == 0) ++draft.generation;
    draft.crc = preset_crc16(&draft, offsetof(Page, crc));
    draft.commit = COMMIT;
    HW->unlock();
    int ok = HW->erase((u32)next) == 3 && *(const volatile u32 *)&next->commit == 0xffffffffu &&
        program(next, &draft, offsetof(Page, commit)) &&
        program(&next->commit, &draft.commit, sizeof(draft.commit));
    HW->lock();
    if (!ok || preset_check_sector(next) != draft.generation) return 0;
    HW->ui[1] = draft.valid;
    return 1;
}

int preset_load_slot(unsigned slot) {
    if (slot >= 4 || *HW->multi & 128) return 0;
    const Page *p = preset_active();
    if (!p || !(p->valid & (1u << slot))) return 0;
    const Scene *src = p->slot + slot;
    if (!intact(src, slot) || !allowed(src)) return 0;
    /* Keep native mode, display, protocol, contact, channel and ID settings.
     * A page change alone never reaches this explicit Load path. */
    unsigned irq;
    __asm__ volatile ("mrs %0, primask\n cpsid i" : "=r"(irq) :: "memory");
    DETAIL->cct_jobs = DETAIL->lens_jobs = 0;
    DETAIL->pressed = 0;
    for (unsigned i = 0; i < 9; ++i) {
        unsigned slot = i + (i >= 6);
        volatile Group *dest = native(i);
        const Group *g = src->groups + i;
        if (!(g->flags & SHOW)) {
            dest->flags &= ~(SHOW | ARMED);
            dest->lamp &= 0x7f;
        } else {
            *dest = *g;
            if (src->manual[i] || DETAIL->zoom[slot]) DETAIL->lens_jobs |= 1u << slot;
            if (LIGHTING && src->cct[i]) DETAIL->cct_jobs |= 1u << slot;
            DETAIL->zoom[slot] = src->manual[i];
            if (LIGHTING) DETAIL->cct[slot] = src->cct[i];
        }
    }
    HW->zoom[0] = src->zoom;
    HW->zoom[1] = src->auto_zoom;
    *HW->save = 1;
    *(volatile u32 *)0x2005fda0u = 0;  /* no stale group measurements */
    __asm__ volatile ("msr primask, %0" :: "r"(irq) : "memory");
    return 1;
}

/* Called with a 16-byte buffer. Each line fits the 166px card. */
void preset_title(const Scene *src, char *buf) {
    unsigned n = 2;
    for (unsigned i = 0; i < 9; ++i) {
        if (i == 6 && n > 2) buf[n++] = '\n';
        if (!(src->groups[i].flags & SHOW)) continue;
        if (n == 2) buf[n++] = '\n';
        buf[n++] = i < 6 ? 'A' + i : '1' + i - 6;
    }
    if (n == 2) buf[n++] = '-';
    if (buf[n-1] == '\n') --n;
    buf[n] = 0;
}
