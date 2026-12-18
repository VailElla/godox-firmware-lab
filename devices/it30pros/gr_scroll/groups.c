/* iT30Pro S V1.07: continuous TX/Gr list on the stock LVGL display.
 * The three original cards are a window on the selected groups. Radio
 * slots do not move with the window. Reuse the TX16 RAM window. No USB I/O. */
#include <stdint.h>
#include <stddef.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef void *Obj;
/* rebuild.py supplies unique Thumb literal markers. The Python
 * planner binds them to the current build's status bar and settings
 * functions, whose addresses vary with the other enhancement options. */
#define STR_IMPL(n) #n
#define STR(n) STR_IMPL(n)
#define CALL(addr, ret, ...) ((ret(*)(__VA_ARGS__))((addr) | 1u))
#define B(a) (*(volatile u8 *)(a))
#define H(a) (*(volatile u16 *)(a))
#define PTR(a) (*(Obj volatile *)(a))
#define MODE(i) B(0x20000581u + (i))
#define POWER(i) B(0x2000058cu + (i))
#define FEC(i) B(0x200005acu + (i))
#define ENABLE(i) B(0x200005c2u + (i))
#define IS_MULTI ((B(0x20000580) & 3) == 2)
#define TX (B(0x200003d8) == 3)
#define SCREEN PTR(0x200006c0)
#define GROUP PTR(0x20000a64)
#define UI(off) PTR(0x20001364u + (off))
#define ROW(i) UI(4u + 4u * (i))
#define EDIT B(0x200005a1)
#define BIT(i) (1u << (i))
enum { TTL = 0, MANUAL = 1, OFF = 2, GROUPS = 16, EMPTY = 16, ABC = 7, PITCH = 71 };
struct gr_state {
    u8 first, init, busy, guard; /* first is a list offset, never a radio address. */
    Obj footer;
    u16 mask, retired, draft;
    u8 bound, open;
    u8 mode[16], power[16], reserved[16], fec[16];
    Obj panel;
    Obj owner;
    u8 pending, loaded, was_multi, ready;
    u16 live; /* radio groups bound to the three native slots */
    u8 reserved_ui[2];
    /* Mirror the native mode, power, compensation, enable and flag arrays. */
    u8 vm[5], vp[5], vf[5], ve[5], bits;
    u8 last_m[4], last_p[4], last_f[4];
};
#define S ((volatile struct gr_state *)0x2001fea0u)
_Static_assert(offsetof(struct gr_state, panel) == 0x50 && sizeof(*S) <= 0xa0, "TX16 RAM");
_Static_assert(offsetof(struct gr_state, vm) == 0x60 && offsetof(struct gr_state, vp) == 0x65 &&
                   offsetof(struct gr_state, vf) == 0x6a && offsetof(struct gr_state, ve) == 0x6f &&
                   offsetof(struct gr_state, bits) == 0x74,
               "view literals");
/* Single-group TX controls. No receiver telemetry is available: an untouched
 * field is unknown, not a reading. No extra non-volatile settings. This RAM
 * is above the initial MSP (0x2001f478) and below the TX16 view. */
enum { PICKER = 1, DETAIL = 2, PRESETS = 3 };
/* Eligibility follows the group letter, independent of screen row and TX slot. */
/* Three columns, like X3 Pro. Keep the native indices of 1/2/3 (7..9)
 * and the old 16-bit record layout, even though the grid omits 0 and 4..9. */
enum { AVAILABLE = 0x03bf, CANCEL = 9, PALETTE, APPLY, PICK_RING };
static unsigned grid_index(unsigned k) {
    return k < 6 ? k : k + 1;
}
#include "shoot.h"
static int ttl_group(unsigned i) { return i < 5 && !LEGACY; }
enum { UNKNOWN, DARK, FIXED, FOLLOW };
enum { LAMP_JOB = 1, CCT_JOB = 2, ZOOM_JOB = 4, FLASH_JOB = 8 };
struct lamp {
    u8 mode, pct, cct, zoom, jobs, low;
};
struct details {
    struct lamp group[16];
    u16 manual, queued;
    u8 camera, group_id, slot, adjust, drag, start, axis, next;
    int16_t down_x, down_y;
    u8 pressed, mono, draft_mono, param, primed;
    Obj lamps[3], preset_key;
    u8 selected, confirm, feedback;
};
#define D ((volatile struct details *)0x2001fe00u)
_Static_assert(sizeof(*D) <= 0xa0 && 0x2001fe00u + sizeof(*D) <= 0x2001fea0u,
               "Detail storage overlaps TX16");
static void clear_detail(void) {
    for (unsigned i = 0; i < sizeof(*D); ++i) B(0x2001fe00u + i) = 0;
    for (unsigned i = 0; i < 16; ++i) FLASH_K(i) = 0;
}
static void queue(unsigned i, unsigned flags) {
    D->group[i].jobs |= flags;
    D->queued |= BIT(i);
}
static void retire(unsigned i) {
    volatile struct lamp *l = &D->group[i];
    int lit = l->mode == FIXED || l->mode == FOLLOW || (l->jobs & LAMP_JOB);
    D->manual &= ~BIT(i);
    D->queued &= ~BIT(i);
    l->mode = lit ? DARK : UNKNOWN;
    l->zoom = l->pct = l->cct = l->jobs = FLASH_K(i) = 0;
    if (lit) queue(i, LAMP_JOB);
}

static const char names[][2] = {"A", "B", "C", "D", "E", "F", "0", "1", "2",
                                "3", "4", "5", "6", "7", "8", "9", ""};
static unsigned count(u16 mask) {
    unsigned n = 0;
    for (; mask; mask &= mask - 1) n++;
    return n;
}
static unsigned nth(u16 mask, unsigned n) {
    for (unsigned i = 0; i < 16; i++)
        if (mask & BIT(i)) {
            if (!n) return i;
            n--;
        }
    return EMPTY;
}
static unsigned idx(unsigned slot) {
    return nth(S->live, slot - 1);
}
static unsigned visible(unsigned slot) {
    return nth(S->mask, S->first + slot - 1);
}
static unsigned lock(void) {
    unsigned p;
    __asm__ volatile("mrs %0, primask\n cpsid i" : "=r"(p)::"memory");
    return p;
}
static void unlock(unsigned p) {
    __asm__ volatile("msr primask, %0" ::"r"(p) : "memory");
}
/* Original loads of r4 / r8 share a literal with non-Gr paths. Patch
 * only the instruction in each Gr branch. These routines preserve flags. */
__attribute__((naked)) void gr_power_r4(void) {
    __asm__ volatile("ldr r0,=0x2000009e\n ldr r4,=0x2001ff05\n bx lr\n .ltorg");
}
__attribute__((naked)) void gr_power_r8(void) {
    __asm__ volatile("ldr r8,=0x2001ff05\n bx lr\n .ltorg");
}
static void save_slots(void) {
    for (unsigned j = 1; j <= 3; j++) {
        unsigned i = idx(j);
        if (i == EMPTY) break;
        /* Never turn stray TTL metadata for a manual-only group into a flash. */
        if (!ttl_group(i) && MODE(j) == TTL) {
            MODE(j) = OFF;
            ENABLE(j) = 0;
            B(0x200004be) &= ~BIT(j);
        }
        S->mode[i] = MODE(j);
        S->power[i] = POWER(j);
        unsigned low = D->group[i].low;
        if (low && S->power[i] != 91 + (low - 101) % 10) D->group[i].low = 0;
        S->fec[i] = FEC(j);
    }
}
/* Keep up to three metered groups in the native slots. Other selected
 * receivers use explicit manual or OFF frames, irrespective of scroll. */
static u16 pick_slots(u16 mask) {
    u16 live = 0;
    unsigned n = 0;
    for (unsigned i = 0; i < 16 && n < 3; i++)
        if (ttl_group(i) && (mask & BIT(i)) && S->mode[i] == TTL) {
            live |= BIT(i);
            n++;
        }
    for (unsigned i = 0; i < 16 && n < 3; i++)
        if ((mask & BIT(i)) && !(live & BIT(i))) {
            live |= BIT(i);
            n++;
        }
    return live;
}
static void load_slots(void) {
    u8 f = B(0x200004be) & ~0x0e;
    u16 before = S->live;
    S->live = pick_slots(S->mask);
    for (unsigned j = 1; j <= 3; j++) {
        unsigned i = idx(j);
        if (i != EMPTY && !ttl_group(i) && S->mode[i] == TTL) S->mode[i] = OFF;
        u8 mode = i == EMPTY ? OFF : S->mode[i];
        MODE(j) = mode;
        POWER(j) = i == EMPTY ? 70 : S->power[i];
        FEC(j) = i == EMPTY ? 0 : S->fec[i];
        if (TX && !IS_MULTI) {
            ENABLE(j) = mode != OFF;
            if (mode != OFF) f |= BIT(j);
        }
        if (!S->loaded || before != S->live) {
            B(0x200003fcu + j) = 0xfe;
            B(0x20000401u + j) = 0xfd;
        }
    }
    if (TX && !IS_MULTI) B(0x200004be) = f;
    if (before != S->live && S->loaded) S->pending = 1;
    S->loaded = 1;
}
static void bind_view(void) {
    S->bits = B(0x200004be) & ~0x0f;
    for (unsigned j = 0; j <= 3; j++) {
        unsigned i = j ? visible(j) : EMPTY;
        u8 m = j ? (i == EMPTY ? OFF : S->mode[i]) : MODE(0);
        S->last_m[j] = S->vm[j] = m;
        S->last_p[j] = S->vp[j] = j ? (i == EMPTY ? 70 : S->power[i]) : POWER(0);
        S->last_f[j] = S->vf[j] = j ? (i == EMPTY ? 0 : S->fec[i]) : FEC(0);
        S->ve[j] = m != OFF;
        if (m != OFF) S->bits |= BIT(j);
    }
    S->bound = 1;
}
/* Only deliberate edits change backing data. Rotation of the viewport
 * cannot fire a radio update, move a TTL group, or mark settings dirty. */
static void commit_view(void) {
    if (!S->bound || !S->loaded || !TX || IS_MULTI) return;
    unsigned dirty = 0;
    for (unsigned j = 0; j < 4; j++)
        dirty |= (S->vm[j] ^ S->last_m[j]) | (S->vp[j] ^ S->last_p[j]) | (S->vf[j] ^ S->last_f[j]);
    if (!dirty) {
        /* Poll native camera changes without masking interrupts on each frame. */
        save_slots();
        bind_view();
        return;
    }
    unsigned irq = lock();
    save_slots();
    int changed = 0;
    for (unsigned j = 0; j < 4; j++) {
        u8 m = S->vm[j], p = S->vp[j], t = S->vf[j];
        int dm = m != S->last_m[j], dp = p != S->last_p[j], dt = t != S->last_f[j];
        if (!dm && !dp && !dt) continue;
        if (!j) {
            if (dm) {
                if (LEGACY && m == TTL) m = MANUAL;
                MODE(0) = m;
                ENABLE(0) = m != OFF;
                B(0x200004be) = (B(0x200004be) & ~1u) | (m != OFF);
            }
            if (dp) POWER(0) = p;
            if (dt) FEC(0) = t;
            continue;
        }
        unsigned i = visible(j);
        if (i == EMPTY) continue;
        if (dm) {
            if (m == TTL) {
                unsigned metered = 0;
                for (unsigned k = 0; k < 16; k++)
                    if (k != i && (S->mask & BIT(k)) && S->mode[k] == TTL) metered++;
                if (!ttl_group(i) || metered >= 3) m = MANUAL;
            }
            S->mode[i] = m;
            if (m != OFF && D->manual && !D->group[i].zoom) queue(i, ZOOM_JOB);
        }
        if (dp) {
            S->power[i] = p;
            /* A native drag can leave the extra range without a detent. */
            unsigned ext = D->group[i].low;
            if (ext && p != 91 + (ext - 101) % 10) D->group[i].low = 0;
        }
        if (dt) S->fec[i] = t;
        if (!(S->live & BIT(i))) S->pending = 1;
        changed = 1;
    }
    if (changed) load_slots();
    bind_view();
    unlock(irq);
}
static void seed(u16 selection) {
    selection &= AVAILABLE;
    S->init = 0;
    clear_detail();
    S->first = 0;
    S->mask = S->live = ABC;
    S->busy = 0;
    S->retired = 0;
    S->pending = 0;
    S->loaded = 0;
    S->was_multi = IS_MULTI;
    S->bound = 0;
    S->guard = 0;
    for (unsigned i = 0; i < 16; i++) {
        S->mode[i] = OFF;
        S->power[i] = 70;
        S->fec[i] = 0;
    }
    save_slots();
    S->mask = selection;
    for (unsigned i = 0; i < 3; i++)
        if (!(selection & BIT(i))) S->mode[i] = OFF;
    if (TX && !IS_MULTI) load_slots();
    bind_view();
    S->init = 1;
}
static void apply_mask(u16 mask) {
    mask &= AVAILABLE;
    unsigned irq = lock();
    save_slots();
    u16 before = S->mask;
    S->retired = (S->retired | before) & ~mask;
    for (unsigned i = 0; i < 16; i++) {
        if ((before ^ mask) & BIT(i)) S->mode[i] = OFF;
        if ((before & ~mask) & BIT(i)) retire(i);
    }
    D->camera = 0;
    S->mask = mask;
    S->first = 0;
    load_slots();
    bind_view();
    if (before != mask) B(0x200003cf) = 1;
    S->pending = 1;
    unlock(irq);
}

/* Preserve the original ABC values on disk even if the live slots are
   D/E/F. The OEM loader ANDs all five enable flags with 1. Use only
   their high bits, and accept them only with a version tag and CRC-8. */
static u8 crc(u16 mask) {
    u8 c = 0x63;
    for (unsigned j = 0; j < 16; j++) {
        unsigned mix = (c ^ (mask >> j)) & 1;
        c = (c >> 1) ^ (mix ? 0x8c : 0);
    }
    return c;
}
u8 *gr_pack(u8 *record, unsigned nibble) {
    CALL(GR_PACK, void, u8 *, unsigned)(record, nibble);
    if (record != (u8 *)0x20000c04) return record;
    if (!S->init && !PREF->flags) return record;
    u16 mask = pack_choices(S->init ? S->mask : ABC);
    if (S->loaded) {
        for (unsigned i = 0; i < 3; i++) {
            unsigned m = S->mode[i], p = S->power[i], t = S->fec[i];
            for (unsigned j = 1; j <= 3; j++)
                if (idx(j) == i) {
                    m = MODE(j);
                    p = POWER(j);
                    t = FEC(j);
                }
            /* Never persist a UI proxy as a stronger firing power. */
            if (m == MANUAL && D->group[i].low) m = OFF;
            record[0x11 + i] = p;
            record[0x20 + i] = m;
            record[0x25 + i] = t;
            if (TX && !IS_MULTI) record[0x2a + i] = m != OFF;
        }
    }
    unsigned check = crc(mask);
    for (unsigned i = 0; i < 4; i++) {
        unsigned v = (mask >> (4 * i)) & 15;
        record[0x29 + i] = (record[0x29 + i] & 1) | (v << 1) | (((check >> (2 * i)) & 3) << 5);
    }
    unsigned tag = clean_flags(PREF->flags) ? FLAGS_TAG : LEGACY_TAG;
    record[0x2d] = (record[0x2d] & 1) | (tag << 1);
    return record;
}
void gr_loaded(void) {
    const u8 *p = (const u8 *)0x20000bdd; /* record at 0x20000bb4 + 0x29 */
    unsigned m = 0, c = 0;
    for (unsigned i = 0; i < 4; i++) {
        m |= ((p[i] >> 1) & 15) << (4 * i);
        c |= ((p[i] >> 5) & 3) << (2 * i);
    }
    seed(load_choices(p[4] >> 1, m, crc(m) == c));
}
void gr_reset(void) {
    clear_options();
    S->init = 0;
    clear_detail();
    S->first = 0;
    S->mask = S->live = ABC;
    S->retired = 0;
    S->loaded = 0;
    S->pending = 0;
    S->busy = 0;
    S->open = 0;
    S->guard = 0;
    S->bound = 0;
    S->ready = 0;
    S->panel = 0;
    S->owner = 0;
    S->footer = 0;
    S->was_multi = 0;
}
__attribute__((naked)) void gr_boot_tail(void) {
    __asm__ volatile("bl gr_loaded\n ldr r3,=" STR(GR_LOAD) "\n bx r3\n .ltorg");
}
__attribute__((naked)) void gr_reset_tail(void) {
    __asm__ volatile(
        "sub sp,#4\n bl gr_reset\n add sp,#4\n ldr r3,=" STR(GR_RESET) "\n bx r3\n .ltorg");
}

/* Keep existing KEY / replay / 1.1/1 paths. Never use an empty slot as a
   real destination. Only explicitly retired groups receive stop frames. */
void gr_wire(unsigned slot, unsigned key, unsigned val, volatile u8 *buf) {
    if (key >= 0xe0 && key <= 0xe5 && (PREF->flags & TX_STANDARD)) return;
    if (contact_active() && (key == 0xb9 || (key >= 0xe0 && key <= 0xe5))) return;
    unsigned wire;
    if (slot == 0x50)
        wire = slot;
    else if (slot & 0x80)
        wire = slot & 15;
    else if (!slot || !S->init || IS_MULTI || !TX)
        wire = slot + 9;
    else {
        if (slot > 3) return;
        unsigned i = idx(slot);
        if (i == EMPTY) return;
        wire = (i + 10) & 15;
    }
    if (key == 0xb1 && val == TTL && slot && wire < 16 && S->init && TX && !IS_MULTI &&
        !ttl_group((wire + 6) & 15)) return;
    if (key == 0xbc && slot && wire < 16 && val != 0xff && S->init && TX && !IS_MULTI) {
        unsigned i = (wire + 6) & 15;
        unsigned low = D->group[i].low;
        if ((S->mask & BIT(i)) && S->mode[i] == MANUAL && low >= 101 && low <= 130 &&
            val == 91 + (low - 101) % 10)
            val = low;
    }
    buf[1] = wire;
    buf[2] = key;
    buf[3] = val;
    CALL(0x080231dc, void, void)();
}
static void send(unsigned slot, unsigned key, unsigned value) {
    CALL(0x08018748, void, unsigned, unsigned, unsigned)(slot, key, value);
}
static void emit(unsigned i, unsigned key, unsigned value, unsigned us) {
    send(0x80 | ((i + 10) & 15), key, value);
    CALL(0x08028048, void, unsigned)(us);
}
static void sync_others(unsigned us) {
    if (!S->init || !TX || IS_MULTI || S->busy) return;
    S->busy = 1;
    unsigned mask = S->mask, retired = S->retired & ~mask;
    unsigned live = S->live;
    for (unsigned i = 0; i < 16; i++) {
        if (retired & BIT(i)) {
            emit(i, 0xb1, MANUAL, us);
            emit(i, 0xbc, 0xff, us);
        } else if (mask & BIT(i)) {
            if (live & BIT(i)) continue;
            /* No unmetered compensation values go on the wire. */
            emit(i, 0xb1, MANUAL, us);
            emit(i, 0xbc, S->mode[i] == MANUAL ? S->power[i] : 0xff, us);
        }
    }
    S->busy = 0;
}
/* X3 Pro single-group A9 updates, issued by the normal TX poll. Send at
 * most one changed group per pass. A drag replaces stale intermediate
 * values; it cannot fill a FIFO with hundreds of LED/zoom commands. */
/* The hot-shoe sender reads this exact byte for the group-independent B2
 * broadcast. Do not snap an incoming focal length to a UI detent. */
static unsigned lens_mm(void) {
    unsigned mm = B(0x200004bb);
    return mm == 0xff ? 0 : mm;
}
static void update_camera(unsigned mm) {
    if (!mm || mm == 0xff || mm == D->camera || !D->manual) return;
    D->camera = mm;
    unsigned automatic = S->mask & ~D->manual;
    for (unsigned i = 0; i < 16; i++)
        if ((automatic & BIT(i)) && S->mode[i] != OFF) queue(i, ZOOM_JOB);
}
static void flush_detail(void) {
    if (!S->init || S->busy || !TX || IS_MULTI || (B(0x20000079) & 0x80) || B(0x200005d0)) return;
    unsigned irq = lock();
    update_camera(lens_mm());
    unsigned pending = D->queued;
    if (!pending) {
        unlock(irq);
        return;
    }
    unsigned i = D->next & 15;
    while (!(pending & BIT(i))) i = (i + 1) & 15;
    D->next = (i + 1) & 15;
    volatile struct lamp *l = &D->group[i];
    unsigned job = l->jobs, mode = l->mode, pct = l->pct, cct = l->cct;
    unsigned zoom = l->zoom ? l->zoom : lens_mm(), flash = FLASH_K(i);
    l->jobs = 0;
    D->queued &= ~BIT(i);
    if (!(S->mask & BIT(i))) job = mode == DARK ? job & LAMP_JOB : 0;
    S->busy = 1;
    unlock(irq);
    /* D3 changes the lamp switch, D6 selects FREE/PROP, D1 sets FREE
     * brightness. D8 and B2 alone must not change the power or lamp mode. */
    for (unsigned pass = 0; pass < 2; pass++) {
        if ((job & LAMP_JOB) && mode) {
            emit(i, 0xd3, mode != DARK, 500);
            if (mode != DARK) {
                emit(i, 0xd6, mode == FOLLOW, 500);
                if (mode == FIXED) emit(i, 0xd1, pct, 500);
            }
        }
        if ((job & CCT_JOB) && cct) emit(i, 0xd8, cct, 500);
        if ((job & FLASH_JOB) && flash && LED_FLASH) emit(i, 0xc3, flash, 500);
        if ((job & ZOOM_JOB) && zoom) emit(i, 0xb2, zoom, 500);
    }
    S->busy = 0;
}

void gr_zoom(unsigned slot, unsigned key, unsigned val) {
    sync_others(200);
    if (key == 0xb2 && (!val || val == 0xff) && !D->manual) return;
    /* A broadcast camera focal length would immediately undo manual zoom.
     * Keep this shutter path at one B2 frame. The idle task sends changes
     * to all other automatic groups outside the exposure timing window. */
    if (S->init && TX && !IS_MULTI && slot == 0x50 && key == 0xb2 && D->manual) {
        unsigned irq = lock();
        /* The very first exposure may follow a manual zoom assignment
         * before any camera broadcast. Prime the other groups once. */
        if (!D->primed) D->camera = 0;
        update_camera(val);
        if (val) D->primed = 1;
        unsigned i = nth(D->manual & S->mask, 0);
        unsigned mm = i == EMPTY ? 0 : D->group[i].zoom;
        unlock(irq);
        if (mm) send(0x80 | ((i + 10) & 15), key, mm);
        return;
    }
    send(slot, key, val);
}
void gr_test(void) {
    CALL(0x0801bdc8, void, void)();
    sync_others(500);
}
/* Never touch the radio from an LVGL callback. This epilogue runs after
   the firmware's existing TX busy checks and native three-slot update. */
__attribute__((used, noinline)) void gr_deferred(void) {
    if (S->pending && !S->busy && TX && !IS_MULTI && !(B(0x20000079) & 0x80)) {
        S->pending = 0;
        sync_others(500);
    }
    flush_detail();
}
__attribute__((naked)) void gr_tx_tail(void) {
    __asm__ volatile("bl gr_deferred\n pop.w {r4-r10,pc}");
}

/* LVGL calls: addresses in Sony V1.07, tested with r3's actual heap. */
static int valid(Obj o) {
    return o && CALL(0x0803f244, int, Obj)(o);
}
static void style(Obj o, unsigned a, unsigned v) {
    CALL(a, void, Obj, unsigned, unsigned)(o, v, 0);
}
static void text(Obj o, const char *s) {
    CALL(0x0803b978, void, Obj, const char *)(o, s);
}
/* The OEM brightness renderer, EEPROM and local pulse tables stop at
 * 100. For a remote M code from 101 through 130, project the matching
 * tenth of a stop in the 1/1024 decade. Only the group sender substitutes
 * the real code. The local flash, TTL, RX, OFF and Multi never see it. */
static unsigned output(unsigned i) {
    unsigned low = D->group[i].low;
    return low ? low : S->power[i];
}
static unsigned set_output(unsigned i, unsigned value) {
    if (value > 130) value = 130;
    unsigned low = value > 100 ? value : 0;
    unsigned proxy = low ? 91 + (low - 101) % 10 : value;
    if (D->group[i].low != low) {
        unsigned irq = lock();
        /* A shutter interrupt must see either the old pair or the new
         * pair, never a 1/1024 proxy without its remote power code. */
        D->group[i].low = low;
        S->power[i] = proxy;
        if (S->live & BIT(i)) {
            for (unsigned slot = 1; slot <= 3; slot++)
                if (idx(slot) == i) {
                    POWER(slot) = proxy;
                    B(0x20000401u + slot) = 0xfd;
                }
        } else
            S->pending = 1;
        unlock(irq);
    }
    return proxy;
}
static unsigned native_step(unsigned dim, unsigned v, unsigned quantum) {
    return CALL(0x08020e40, unsigned, unsigned, unsigned, unsigned)(dim, v, quantum);
}
static unsigned next_power(unsigned j, unsigned dim, unsigned v, unsigned quantum) {
    if (!j || j > 3 || !TX || IS_MULTI || !S->init || S->vm[j] != MANUAL || B(0x08049400) != 101)
        return native_step(dim, v, quantum);
    unsigned i = visible(j);
    if (i == EMPTY || v == 0xff) return native_step(dim, v, quantum);
    unsigned p = D->group[i].low;
    if (!p && (v < 100 || !dim)) return native_step(dim, v, quantum);
    /* Reuse the native tenths/thirds sequence away from either endpoint. */
    if (!p) p = v;
    unsigned adjusted = native_step(dim, p - 60, quantum) + 60;
    return set_output(i, adjusted);
}
__attribute__((used, noinline)) unsigned gr_step_impl(unsigned dim, unsigned v, unsigned quantum) {
    return next_power(B(0x20000572), dim, v, quantum);
}
/* The two dial handlers keep the row pointer in r3 across the stock call. */
__attribute__((naked)) void gr_step(void) {
    __asm__ volatile("push {r3,lr}\n bl gr_step_impl\n pop {r3,pc}");
}
void gr_mtx(Obj den, Obj num, Obj slash, Obj sub, Obj slider, Obj track, Obj more,
            volatile u8 *level) {
    CALL(0x08016bcc, void, Obj, Obj, Obj, Obj, Obj, Obj, Obj,
         volatile u8 *)(den, num, slash, sub, slider, track, more, level);
    if (!TX || IS_MULTI || !S->init) return;
    for (unsigned j = 1; j <= 3; j++) {
        if (level != S->vp + j || S->vm[j] != MANUAL) continue;
        unsigned i = visible(j);
        if (i == EMPTY) return;
        unsigned v = D->group[i].low;
        if (v < 101 || v > 130) return;
        const char *prefix = PTR((u32)num + 0x24);
        if (prefix && *prefix == '1') {
            text(den, v <= 110 ? "2048" : v <= 120 ? "4096" : "8192");
        } else {
            char dec[5] = {'-', '0' + (v - 100) / 10, '.', '0' + v % 10, 0};
            /* The native 42 px numeric font has no minus glyph. */
            style(den, 0x08040c90, 0x08064a14);
            text(den, dec);
        }
        return;
    }
}

static void show(Obj o, int visible) {
    CALL(visible ? 0x0803ce8a : 0x0803c562, void, Obj, unsigned)(o, 1);
}
static void clear(Obj o, unsigned f) {
    CALL(0x0803ce8a, void, Obj, unsigned)(o, f);
}
static void add(Obj o, unsigned f) {
    CALL(0x0803c562, void, Obj, unsigned)(o, f);
}
static void align(Obj o, int a, int x, int y) {
    CALL(0x0803c69a, void, Obj, int, int, int)(o, a, x, y);
}
static void colors(Obj o, unsigned bg, unsigned fg) {
    style(o, 0x08040b54, CALL(0x080338e4, u16, unsigned)(bg));
    style(o, 0x08040c78, CALL(0x080338e4, u16, unsigned)(fg));
}
static Obj child(unsigned i) {
    return CALL(0x0803d98c, Obj, Obj, int)(S->panel, i);
}

static Obj part(unsigned id, unsigned k) {
    return CALL(0x0803d98c, Obj, Obj, int)(child(id), k);
}
static Obj label(Obj parent) {
    return CALL(0x0803ac04, Obj, Obj)(parent);
}
static void listen(Obj o, void (*fn)(void *), unsigned code, unsigned id) {
    CALL(0x0803c4c4, void, Obj, void (*)(void *), unsigned, unsigned)(o, fn, code, id);
}
static void size(Obj o, int w, int h) {
    CALL(0x0804086c, void, Obj, int, int)(o, w, h);
}
static void tint(Obj o, u16 c) {
    style(o, 0x08040b54, c);
}
static unsigned hue(unsigned i) {
    return H(0x200007b8u + 2 * ((i + 10) & 15));
}
static Obj mark(Obj o, int x, int y, int w, int h, u16 c) {
    Obj a = CALL(0x08047228, Obj, Obj, int, int, int, int, int)(o, 1, x, y, w, h);
    if (!a) return 0;
    clear(a, 2 | 0x10 | 0x4000 | 0x8000);
    style(a, 0x08040b98, 0);
    style(a, 0x08040c64, 1);
    style(a, 0x08040b6c, 255);
    tint(a, c);
    return a;
}
/* The X3 list shows the modelling lamp separately from flash mode.
 * The indicator is passive, so swiping over it still scrolls the row. */
static Obj lamp_icon(Obj row) {
    Obj icon = mark(row, 15, 2, 18, 18, 0);
    if (!icon) return 0;
    style(icon, 0x08040b6c, 0);
    Obj bulb = mark(icon, 4, 1, 10, 10, 0xffff);
    if (bulb) style(bulb, 0x08040c64, 5);
    mark(icon, 7, 9, 4, 3, 0xffff);
    mark(icon, 7, 13, 4, 2, 0xffff);
    show(icon, 0);
    return icon;
}
static void scroll_to(int y) {
    CALL(0x080405d0, void, Obj, int, int)(UI(0), y, 0);
}
static int scroll_y(void) {
    return CALL(0x0803df28, int, Obj)(UI(0));
}
static void focus(Obj o) {
    CALL(0x0803924c, void, Obj)(o);
}
static unsigned window(int y, unsigned n) {
    if (n <= 3 || y < 2 * PITCH) return 0;
    unsigned first = (unsigned)y / PITCH - 1;
    return first > n - 3 ? n - 3 : first;
}
static void project(void) {
    unsigned n = count(S->mask);
    for (unsigned j = 1; j <= 3; j++) {
        unsigned i = visible(j);
        Obj row = ROW(j), l = UI(0x34 + 4 * j), pill = UI(0x14 + 4 * j);
        show(row, i != EMPTY);
        if (i == EMPTY) continue;
        align(row, 1, 0, (j + S->first) * PITCH);
        style(l, 0x08040c90, 0x0805d5a4);
        text(l, names[i]);
        CALL(0x0803c6b6, void, Obj, Obj, int, int, int)(l, pill, 9, 0, -3);
        tint(UI(0x44 + 4 * j), D->mono ? 0xffff : hue(i));
        if (D->lamps[j - 1]) show(D->lamps[j - 1], D->group[i].mode >= FIXED);
    }
    align(S->footer, 1, 0, (n + 1) * PITCH);
    if (D->preset_key) align(D->preset_key, 1, 162, (n + 1) * PITCH);
}
static void repaint(void) {
    project();
    if (S->ready)
        CALL(0x0801a408, void, void)();
    else
        CALL(0x0801a050, void, void)();
}
static void scroll_event(void *e) {
    if (S->guard || S->open || !S->init || !S->ready || S->owner != SCREEN ||
        ((Obj *)e)[1] != UI(0) || !TX || IS_MULTI)
        return;
    unsigned pos = window(scroll_y(), count(S->mask));
    if (pos == S->first) return;
    S->guard = 1;
    if (EDIT == 0x11) CALL(0x0801f838, void, void)();
    commit_view();
    S->first = pos;
    bind_view();
    for (unsigned j = 1; j <= 3; j++) B(0x2000085cu + j) = 0;
    repaint();
    S->guard = 0;
}
static void paint(void) {
    unsigned mask = S->draft;
    for (unsigned k = 0; k < CANCEL; k++) {
        unsigned i = grid_index(k);
        Obj b = child(k);
        /* X3 Pro GroupAdj: the tile stays charcoal. Selection lives
         * in the white glyph and the optional group-colour underline. */
        int on = mask & BIT(i);
        colors(b, 0x202020, on ? 0xffffff : 0x505050);
        Obj bar = CALL(0x0803d98c, Obj, Obj, int)(b, 0);
        if (bar) tint(bar, on ? (D->draft_mono ? 0xffff : hue(i)) : 0);
    }
    for (unsigned i = 0; i < 6; i++) {
        Obj bar = part(PALETTE, i);
        if (bar) tint(bar, D->draft_mono ? 0xffff : hue(i));
    }
    char s[4] = {'0' + count(mask), '/', '9', 0};
    text(child(PALETTE), s);
}
static void attach_footer(void) {
    if (GROUP && CALL(0x0803db54, Obj, Obj)(ROW(0)) == GROUP &&
        CALL(0x0803db54, Obj, Obj)(S->footer) != GROUP)
        CALL(0x08039158, void, Obj, Obj)(GROUP, S->footer);
    if (D->preset_key && GROUP && CALL(0x0803db54, Obj, Obj)(ROW(0)) == GROUP &&
        CALL(0x0803db54, Obj, Obj)(D->preset_key) != GROUP)
        CALL(0x08039158, void, Obj, Obj)(GROUP, D->preset_key);
}
static void drop_panel(void) {
    D->adjust = D->pressed = 0;
    Obj panel = S->panel;
    S->panel = 0;
    S->open = 0;
    if (valid(panel)) CALL(0x0803cfc4, void, Obj)(panel);
    if (EDIT == 0xff) EDIT = 0;
}
static void close_picker(int commit) {
    S->guard = 1;
    unsigned origin = S->open == DETAIL ? D->slot : 0;
    int presets = S->open == PRESETS, recalled = presets && commit;
    if (presets) commit = 0;
    if (commit) D->mono = D->draft_mono;
    drop_panel();
    int y = recalled ? 0 : scroll_y();
    if (commit && S->draft != S->mask) {
        unsigned added = S->draft & ~S->mask;
        apply_mask(S->draft);
        int n = count(S->mask);
        if (added) {
            for (int k = 15; k >= 0; k--)
                if (added & BIT(k)) {
                    int rank = count(S->mask & (BIT(k) - 1));
                    y = rank * PITCH;
                    break;
                }
        } else
            y = n ? (n - 1) * PITCH : 0;
    }
    if (y < 0) y = 0;
    if (y > (int)count(S->mask) * PITCH) y = (int)count(S->mask) * PITCH;
    S->first = window(y, count(S->mask));
    bind_view();
    B(0x200007e4) = 0;
    B(0x20000572) = 0;
    H(0x20000802) = y;
    H(0x20000804) = y;
    CALL(0x0802f320, void, void)();
    attach_footer();
    repaint();
    unsigned r = (unsigned)y / PITCH;
    Obj target = r == count(S->mask) ? S->footer : ROW(r - S->first + 1);
    if (origin && origin <= 3 && visible(origin) == D->group_id) target = ROW(origin);
    if (presets) target = recalled ? ROW(0) : D->preset_key;
    focus(target);
    scroll_to(y);
    S->guard = 0;
}
/* The X3 Pro's portrait layout becomes three bands on the 320 x 172 LCD.
 * A single large +/- control, value and slider always edit the highlighted
 * field. The compact fields are touch targets in their own right. */
enum { BACK, ZOOM, LIGHT, PROP, KELVIN, MINUS, OUTPUT, PLUS, RING, LED_SWITCH, MODE_SWITCH };
enum { BG = 0x181818, TILE = 0x202020, ACTIVE = 0x343434, WHITE = 0xffffff, MUTED = 0x888888 };
static const u8 stops[] = {0, 24, 28, 35, 50, 70, 80, 105, 135, 200};
static unsigned focal_index(unsigned focal) {
    for (unsigned n = 1; n < sizeof(stops); n++)
        if (stops[n] >= focal) return n;
    return 9;
}
static unsigned next_zoom(unsigned mm, int dir) {
    unsigned n = focal_index(mm);
    if (dir > 0 && mm >= stops[n] && n < 9) ++n;
    if (dir < 0 && n > 1) --n;
    return stops[n];
}
static int bound(int v, int lo, int hi) {
    return v < lo ? lo : v > hi ? hi : v;
}
/* The big invisible slider in a row reports a delta, not absolute power.
 * Keep the OEM touch resolution and endpoints. Convert only the remote
 * manual value, before it can be clipped to 100 by the native handler. */
static unsigned gauge(unsigned p) {
    return 1 + ((130 - p) * 100 + 65) / 130;
}
__attribute__((used, noinline)) unsigned gr_drag_impl(unsigned at, unsigned j) {
    if (!j || j > 3 || !TX || IS_MULTI || !S->ready || S->open || S->vm[j] != MANUAL ||
        B(0x08049400) != 101 || S->vp[j] == 0xff)
        return 0;
    unsigned i = visible(j);
    if (i == EMPTY) return 0;
    int thirds = B(0x2000009e) != 0;
    int previous = B(0x2000085c + j);
    int delta = (int)at - previous;
    if (!delta && at == 0) delta = -1;
    if (!delta && at == (thirds ? 30u : 100u)) delta = 1;
    int p = D->group[i].low ? D->group[i].low : S->vp[j];
    if (!delta) return gauge(p);
    if (thirds) {
        int ticks = (p / 10) * 3 + (p % 10 >= 5 ? 2 : p % 10 >= 2 ? 1 : 0);
        ticks = bound(ticks - delta, 0, 39);
        p = 10 * (ticks / 3) + (ticks % 3 == 0 ? 0 : ticks % 3 == 1 ? 3 : 7);
    } else
        p = bound(p - delta, 0, 130);
    S->vp[j] = set_output(i, p);
    return gauge(p);
}
__attribute__((naked)) void gr_drag(void) {
    __asm__ volatile("push {r0,r1}\n bl gr_drag_impl\n cmp r0,#0\n mov r12,r0\n pop {r0,r1}\n"
                     "beq 1f\n mov r4,r12\n ldr pc,=0x0801ab05\n"
                     "1: ldr r2,=0x20000096\n movs r4,#7\n ldr pc,=0x0801a91f\n .ltorg");
}
void gr_track(Obj o, unsigned value, unsigned anim) {
    if (S->init && TX && !IS_MULTI && B(0x08049400) == 101) {
        for (unsigned j = 1; j <= 3; j++) {
            if (UI(0x68 + 28 * j) != o || S->vm[j] != MANUAL || S->vp[j] == 0xff) continue;
            unsigned i = visible(j);
            if (i != EMPTY) value = gauge(D->group[i].low ? D->group[i].low : S->vp[j]);
            break;
        }
    }
    CALL(0x0803286c, void, Obj, unsigned, unsigned)(o, value, anim);
}

static char *number(char *p, unsigned v) {
    if (v >= 10) p = number(p, v / 10);
    *p++ = '0' + v % 10;
    *p = 0;
    return p;
}
static void value_text(unsigned id, unsigned value, const char *unit) {
    char a[16] = "--";
    char *p = value ? number(a, value) : a + 2;
    while (*unit) *p++ = *unit++;
    *p = 0;
    text(child(id), a);
}
static void power_text(unsigned i) {
    char a[18], *p = a;
    if (S->mode[i] == OFF) {
        text(child(OUTPUT), "OFF");
        return;
    }
    if (S->mode[i] == TTL) {
        int f = (int8_t)S->fec[i];
        if (f) *p++ = f > 0 ? '-' : '+';
        unsigned tenths = ((unsigned)(f < 0 ? -f : f) * 10 + 3) / 6;
        p = number(p, tenths / 10);
        *p++ = '.';
        number(p, tenths % 10);
    } else {
        unsigned v = output(i);
        if (v > 130) {
            text(child(OUTPUT), "--");
            return;
        }
        if (B(0x20000f24)) {
            int t = !v && B(0x2001ff40) ? 101 : 100 - (int)v;
            if (t < 0) {
                *p++ = '-';
                t = -t;
            }
            p = number(p, t / 10);
            *p++ = '.';
            number(p, t % 10);
            text(child(OUTPUT), a);
            return;
        }
        if (!v && B(0x2001ff40)) {
            text(child(OUTPUT), "1.1/1");
            return;
        }
        *p++ = '1';
        *p++ = '/';
        p = number(p, 1u << ((v + 9) / 10));
        if (v % 10) {
            *p++ = '+';
            *p++ = '0';
            *p++ = '.';
            number(p, 10 - v % 10);
        }
    }
    text(child(OUTPUT), a);
}
/* The patched Gr slider range (max + 1) also tells us whether the
 * 1/1024 option is installed. Leave non-extended images at stock range. */
static int limit(void) {
    return B(0x08049400) == 101 ? 130 : 80;
}
/* AUTO follows the lens on the wire. Only a manual setting has a numeric readout. */
static void zoom_text(unsigned id, unsigned mm) {
    if (mm)
        value_text(id, mm, " mm");
    else
        text(child(id), "AUTO");
}
static void draw_detail(void) {
    unsigned i = D->group_id, active = D->param;
    volatile struct lamp *l = &D->group[i];
    unsigned mode = S->mode[i], pct = l->pct, k = LED_FLASH ? FLASH_K(i) : l->cct, z = l->zoom;
    Obj badge = part(OUTPUT, 2);
    text(badge, mode == OFF ? "OFF" : mode == TTL ? "TTL" : "M");
    show(badge, active == OUTPUT && mode != OFF);
    zoom_text(ZOOM, z);
    text(part(ZOOM, 0), z ? "ZOOM  M" : "ZOOM");
    colors(child(ZOOM), active == ZOOM ? ACTIVE : TILE, WHITE);
    int lit = l->mode >= FIXED;
    Obj knob = part(LIGHT, 2);
    if (knob) {
        tint(knob, lit ? 0xffff : 0x94b2);
        align(knob, 1, lit ? -19 : -34, 14);
    }
    style(part(LIGHT, 0), 0x08040c78, lit ? 0xffff : 0x94b2);
    value_text(LIGHT, pct, "%");
    colors(child(LIGHT), active == LIGHT ? ACTIVE : TILE,
           active == LIGHT || l->mode == FIXED ? WHITE : MUTED);
    colors(child(PROP), l->mode == FOLLOW ? ACTIVE : TILE, l->mode == FOLLOW ? WHITE : MUTED);
    value_text(KELVIN, k * 100, " K");
    colors(child(KELVIN), active == KELVIN ? ACTIVE : TILE, k || active == KELVIN ? WHITE : MUTED);
    int amount = -1;
    unsigned font = 0x08064a14;
    if (active == ZOOM) {
        zoom_text(OUTPUT, z);
        if (z) amount = (focal_index(z) - 1) * 180 / 8;
    } else if (active == KELVIN) {
        value_text(OUTPUT, k * 100, " K");
        if (k) amount = (k - 18) * 180 / 82;
    } else if (active == LIGHT) {
        value_text(OUTPUT, pct, "%");
        if (pct) amount = (pct - 10) * 2;
    } else {
        power_text(i);
        if (mode == MANUAL && output(i) <= 130) {
            amount = 180 - (int)output(i) * 180 / limit();
            if (!(output(i) % 10) && !B(0x20000f24)) font = 0x08066f98;
        } else if (mode == TTL)
            amount = (18 - (int8_t)S->fec[i]) * 5;
    }
    style(child(OUTPUT), 0x08040c90, font);
    colors(child(OUTPUT), BG, mode == OFF && active == OUTPUT ? MUTED : WHITE);
    Obj fill = part(OUTPUT, 1);
    if (fill) {
        show(fill, amount >= 0);
        if (amount >= 0) size(fill, 4 + bound(amount, 0, 180), 3);
    }
    for (unsigned id = ZOOM; id <= KELVIN; id++) {
        if (id == PROP) continue;
        Obj line = part(id, id == ZOOM || (id == KELVIN && LED_FLASH) ? 1 : id == LIGHT ? 3 : 0);
        if (line) show(line, id == active);
    }
}
static void outline(unsigned id) {
    Obj ring = child(RING);
    if (!ring) return;
    if (id >= RING) {
        show(ring, 0);
        return;
    }
    Obj b = child(id);
    CALL(0x08040de8, void, Obj)(S->panel);
    const int16_t *r = (const int16_t *)((u8 *)b + 0x14);
    size(ring, r[2] - r[0] + 1, r[3] - r[1] + 1);
    align(ring, 1, r[0], r[1]);
    style(ring, 0x08040b76, D->adjust ? 0xf800 : 0xffff);
    show(ring, 1);
}
static unsigned focus_key(void) {
    Obj obj = CALL(0x0803936c, Obj, Obj)(GROUP);
    for (unsigned n = 0; n < RING; n++)
        if (child(n) == obj) return n;
    return RING;
}
static int snap_thirds(int v) {
    int r = v % 10;
    return v - r + (r < 2 ? 0 : r < 5 ? 3 : r < 9 ? 7 : 10);
}
static void edit_flash(int mode, int dir, int pos, int fast) {
    unsigned slot = D->slot;
    if (visible(slot) != D->group_id) return;
    unsigned m = S->vm[slot];
    if (mode)
        S->vm[slot] = m == OFF ? (ttl_group(D->group_id) ? TTL : MANUAL) : m + 1;
    else if (m == MANUAL) {
        if (pos >= 0) {
            int p = ((180 - pos) * limit() + 90) / 180;
            if (B(0x2000009e)) p = snap_thirds(p);
            S->vp[slot] = set_output(D->group_id, p);
        } else if (dir)
            S->vp[slot] = next_power(slot, dir < 0, S->vp[slot], fast ? 10 : B(0x2000009e) ? 3 : 1);
        else
            return;
    } else if (m == TTL) {
        if (pos >= 0)
            S->vf[slot] = 18 - 2 * ((pos + 5) / 10);
        else if (dir)
            S->vf[slot] = CALL(0x08020d78, unsigned, unsigned, unsigned)(dir < 0, S->vf[slot]);
        else
            return;
    } else
        return;
    commit_view();
    B(0x200003cf) = 1;
    repaint();
}
static void set_zoom(unsigned i, unsigned mm) {
    unsigned before = D->manual;
    D->group[i].zoom = mm;
    if (mm)
        D->manual |= BIT(i);
    else
        D->manual &= ~BIT(i);
    if (!before) {
        D->camera = lens_mm();
        D->primed = 0;
    }
    if (mm || lens_mm()) queue(i, ZOOM_JOB);
}
/* Position 0..180 is absolute. +/- and the encoder move one detent.
 * A tap on an unknown field only selects it. No invented receiver value
 * is transmitted until there is an explicit edit. */
static void edit_detail(unsigned id, int dir, int pos, int fast) {
    unsigned i = D->group_id;
    if (i >= 16 || !(S->mask & BIT(i))) return;
    volatile struct lamp *l = &D->group[i];
    if (id == OUTPUT || id == MODE_SWITCH) {
        edit_flash(id == MODE_SWITCH, dir, pos, fast);
    } else {
        unsigned irq = lock();
        if (id == LED_SWITCH || id == LIGHT || id == PROP) {
            if (id == LED_SWITCH)
                l->mode = l->mode >= FIXED ? DARK : FIXED;
            else if (id == PROP)
                l->mode = l->mode == FOLLOW ? FIXED : FOLLOW;
            else {
                int prev = l->pct;
                l->pct = pos >= 0 ? 10 + (pos + 1) / 2
                         : prev   ? bound(prev + dir * (fast ? 5 : 1), 10, 100)
                                  : 10;
                l->mode = FIXED;
            }
            if (!l->pct && l->mode == FIXED) l->pct = 10;
            queue(i, LAMP_JOB);
        } else if (id == KELVIN) {
            int flash = LED_FLASH, lo = 18, hi = 100;
            volatile u8 *temperature = flash ? &FLASH_K(i) : &l->cct;
            int k = *temperature;
            *temperature = pos >= 0 ? lo + (pos * (hi - lo) + 90) / 180
                           : k      ? bound(k + dir * (fast ? 5 : 1), lo, hi)
                                    : flash ? 56 : 42;
            queue(i, flash ? FLASH_JOB : CCT_JOB);
        } else if (id == ZOOM) {
            unsigned mm = l->zoom ? l->zoom : lens_mm();
            set_zoom(i, pos >= 0 ? stops[1 + (pos * 8 + 90) / 180] : next_zoom(mm, dir));
        }
        unlock(irq);
    }
    draw_detail();
}
static void detail_event(void *e) {
    if (S->open != DETAIL || S->owner != SCREEN || !TX || IS_MULTI || !S->panel) return;
    unsigned id = ((u32 *)e)[3], code = ((u8 *)e)[8] & 0x7f;
    if (id >= RING || ((Obj *)e)[1] != child(id)) return;
    int touch = CALL(0x0803a2d0, Obj, void)() == PTR(0x20000a58);
    int value = id == ZOOM || id == LIGHT || id == KELVIN || id == OUTPUT;
    int dir = id == MINUS ? -1 : id == PLUS ? 1 : 0;
    if (code == 14 || code == 1) {
        if (touch) D->adjust = 0;
        outline(touch ? RING : id);
    }
    if (code == 1) D->drag = 0;
    if (touch && (code == 1 || code == 2)) {
        int16_t xy[2];
        CALL(0x0803a304, void, Obj, int16_t *)(PTR(0x20000a58), xy);
        const int16_t *r = (const int16_t *)((u8 *)child(id) + 0x14);
        int x = bound(xy[0] - r[0], 0, r[2] - r[0]);
        int y = bound(xy[1] - r[1], 0, 70);
        if (code == 1) {
            D->start = x;
            D->axis = y;
            return;
        }
        if (!D->drag) {
            if (y - D->axis > 12 || D->axis - y > 12)
                D->drag = 2;
            else if (x - D->start > 6 || D->start - x > 6)
                D->drag = value ? 1 : 2;
        }
        if (D->drag == 1 && D->start != x) {
            int span = r[2] - r[0] - 16;
            int pos = bound(((x - 8) * 180 + span / 2) / span, 0, 180);
            if (id != OUTPUT) D->param = id;
            edit_detail(D->param, 0, pos, 0);
            D->start = x;
        }
        return;
    }
    if (D->drag) return;
    if (dir && (code == 5 || code == 6)) {
        edit_detail(D->param, dir, -1, code == 6);
        return;
    }
    /* A tap on the power itself (including TTL compensation or OFF)
     * replaces the separate mode key. In a secondary field the first
     * tap only returns to power. Keep short SET for encoder adjustment. */
    if (id == OUTPUT && D->param == OUTPUT &&
        ((touch && code == 4) || (!touch && code == 5))) {
        D->adjust = 0;
        edit_detail(MODE_SWITCH, 0, -1, 0);
        if (!touch) outline(id);
        return;
    }
    int switch_key = id == LIGHT || id == ZOOM;
    int held = switch_key && code == 5 && !touch;
    if (code != 4 && !held) return;
    if (id == BACK) {
        close_picker(0);
        return;
    }
    if (dir) {
        edit_detail(D->param, dir, -1, 0);
        return;
    }
    /* The whole combined lamp key and the zoom key have one short-tap
     * action each. Horizontal drags never also activate the switch. */
    /* With the encoder, short SET enters/exits an existing adjustment.
     * Long SET toggles without losing a locked setting on re-entry. */
    unsigned i = D->group_id;
    int enabled = id == LIGHT ? D->group[i].mode >= FIXED : D->group[i].zoom != 0;
    if (switch_key && (touch || held || (!D->adjust && !enabled))) {
        if (id == LIGHT) {
            D->param = D->group[i].mode >= FIXED ? OUTPUT : LIGHT;
            edit_detail(LED_SWITCH, 0, -1, 0);
        } else {
            int manual = D->group[i].zoom != 0;
            unsigned irq = lock();
            unsigned mm = lens_mm();
            if (manual || mm) set_zoom(i, manual ? 0 : mm);
            unlock(irq);
            D->param = manual ? OUTPUT : ZOOM;
            draw_detail();
        }
        D->adjust = D->param == id ? id : 0;
        if (!touch) outline(id);
        return;
    }
    if (value) {
        if (touch) {
            D->param = id == D->param ? OUTPUT : id;
            D->adjust = D->param;
        } else {
            if (id != OUTPUT) D->param = id;
            D->adjust = D->adjust ? 0 : D->param;
            outline(id);
        }
        draw_detail();
        return;
    }
    if (id == PROP && D->param == LIGHT) D->param = OUTPUT;
    edit_detail(id, 0, -1, 0);
}
static void open_detail(void *e) {
    unsigned j = ((u32 *)e)[3];
    unsigned code = ((u8 *)e)[8] & 0x7f;
    if (code != 1 && code != 2 && code != 4 && code != 8) return;
    if (S->open || S->guard || S->owner != SCREEN || !S->ready || !TX || IS_MULTI || !j || j > 3 ||
        B(0x2000065a) || B(0x2000065f) != 1 || CALL(0x08033e40, Obj, Obj)(0) != SCREEN)
        return;
    unsigned i = visible(j);
    if (i == EMPTY) return;
    /* The stock slider may emit SHORT_CLICKED even after changing power.
     * Check the whole path, not just the position at release. */
    Obj indev = CALL(0x0803a2d0, Obj, void)();
    if (indev != PTR(0x20000a58)) return;
    int16_t pt[2];
    CALL(0x0803a304, void, Obj, int16_t *)(indev, pt);
    if (code == 1) {
        D->down_x = pt[0];
        D->down_y = pt[1];
        D->pressed = i + 1;
        return;
    }
    int dx = pt[0] - D->down_x, dy = pt[1] - D->down_y;
    if (dx > 8 || dx < -8 || dy > 8 || dy < -8) D->pressed = 0;
    if (code != 4 || D->pressed != i + 1) return;
    D->pressed = 0;
    commit_view();
    Obj panel = CALL(0x08047228, Obj, Obj, int, int, int, int, int)(S->owner, 1, 0, 0, 320, 172);
    if (!panel) return;
    clear(panel, 0x10 | 0x4000 | 0x8000);
    add(panel, 2);
    style(panel, 0x08040b6c, 255);
    tint(panel, 0x18c3);
    S->panel = panel;
    D->group_id = i;
    D->slot = j;
    D->adjust = D->drag = 0;
    D->param = OUTPUT;
    char back[5] = {' ', ' ', ' ', names[i][0], 0};
    for (unsigned id = 0; id < RING; id++) {
        static const struct {
            u16 x;
            u8 y, w, h, pad;
        } box[] = {{2, 67, 119, 49, 11},    {125, 67, 193, 49, 18},
                   {2, 120, 119, 50, 12},  {125, 120, 78, 50, 13},
                   {207, 120, 111, 50, 12}, {2, 1, 55, 62, 0},    {59, 1, 202, 62, 9},
                   {263, 1, 55, 62, 0}};
        int flash_k = id == KELVIN && LED_FLASH;
        unsigned w = box[id].w, pad = flash_k ? 19 : box[id].pad;
        Obj b = label(panel);
        if (!b) goto fail;
        clear(b, 0x10 | 0x4000 | 0x8000);
        add(b, 2);
        style(b, 0x08040c90, id == PROP || flash_k ? 0x08055248 : 0x0805d5a4);
        style(b, 0x08040c6e, 2);
        style(b, 0x08040b6c, 255);
        style(b, 0x08040c64, 5);
        style(b, 0x08040c5a, pad);
        colors(b, id >= MINUS ? BG : TILE, WHITE);
        text(b, id == BACK ? back : id == PROP ? "PROP" : "");
        size(b, w, box[id].h);
        align(b, 1, box[id].x, box[id].y);
        listen(b, detail_event, 0, id);
        if (id == BACK) {
            mark(b, 59, 28, 19, 3, D->mono ? 0xffff : hue(i));
            for (int k = -3; k <= 3; k++)
                mark(b, 21 + (k < 0 ? -k : k) * 2, 11 + k * 2, 5, 4, 0xffff);
        } else if (id == MINUS || id == PLUS) {
            mark(b, w / 2 - 9, 24, 19, 3, 0xffff);
            if (id == PLUS) mark(b, w / 2 - 1, 16, 3, 19, 0xffff);
        } else if (id == OUTPUT) {
            if (!mark(b, 9, 43, 184, 3, 0x3186) || !mark(b, 9, 43, 4, 3, 0xffff)) goto fail;
            Obj badge = label(b);
            if (!badge) goto fail;
            clear(badge, 2 | 0x10 | 0x4000 | 0x8000);
            style(badge, 0x08040c90, 0x08053198);
            style(badge, 0x08040c78, 0xb5b6);
            align(badge, 1, 10, 9);
        } else if (id == LIGHT) {
            /* One 119 x 50 target, with a passive switch and readout. */
            style(b, 0x08040c46, 45);
            Obj title = label(b);
            if (!title) goto fail;
            clear(title, 2 | 0x10 | 0x4000 | 0x8000);
            style(title, 0x08040c90, 0x08053198);
            text(title, "LED");
            align(title, 1, -35, -7);
            Obj track = mark(b, -36, 12, 30, 15, 0x5aeb);
            Obj knob = mark(b, -34, 14, 11, 11, 0xffff);
            if (!track || !knob) goto fail;
            style(track, 0x08040c64, 8);
            style(knob, 0x08040c64, 6);
            mark(b, 25, 44 - pad, 24, 3, 0xffff);
        } else if (id != PROP) {
            if (id == ZOOM || flash_k) {
                Obj title = label(b);
                if (!title) goto fail;
                clear(title, 2 | 0x10 | 0x4000 | 0x8000);
                style(title, 0x08040c90, 0x08053198);
                style(title, 0x08040c78, 0xa514);
                text(title, flash_k ? "FLASH" : "ZOOM");
                align(title, 2, 0, -17);
            }
            mark(b, w / 2 - 12, 44 - pad, 24, 3, 0xffff);
        }
    }
    Obj ring = CALL(0x08047228, Obj, Obj, int, int, int, int, int)(panel, 1, 2, 2, 62, 39);
    if (!ring) goto fail;
    clear(ring, 2 | 0x10 | 0x4000 | 0x8000);
    style(ring, 0x08040b6c, 0);
    style(ring, 0x08040b98, 2);
    style(ring, 0x08040c64, 5);
    show(ring, 0);
    draw_detail();
    if (EDIT) CALL(0x0801f838, void, void)();
    EDIT = 0xff;
    if (GROUP) {
        CALL(0x0803920c, void, Obj, int)(GROUP, 0);
        CALL(0x08039514, void, Obj, int)(GROUP, 0);
        CALL(0x080393dc, void, Obj)(GROUP);
        for (unsigned n = 0; n < RING; n++) CALL(0x08039158, void, Obj, Obj)(GROUP, child(n));
    }
    S->open = DETAIL;
    return;
fail:
    S->panel = 0;
    CALL(0x0803cfc4, void, Obj)(panel);
}

static void cursor(unsigned k) {
    Obj ring = child(PICK_RING);
    if (!ring) return;
    if (k >= PICK_RING) {
        show(ring, 0);
        return;
    }
    align(ring, 1, k < CANCEL ? 2 + 80 * (k % 3) : 242, 3 + 57 * (k < CANCEL ? k / 3 : k - CANCEL));
    show(ring, 1);
}
static void picker_event(void *e) {
    if (S->open != PICKER || S->owner != SCREEN || !valid(S->panel) || !TX || IS_MULTI) return;
    unsigned k = ((u32 *)e)[3];
    if (k >= PICK_RING || ((Obj *)e)[1] != child(k)) return;
    unsigned code = ((u8 *)e)[8] & 0x7f;
    if (code == 14 || code == 1) {
        cursor(CALL(0x0803a2d0, Obj, void)() == PTR(0x20000a58) ? PICK_RING : k);
        return;
    }
    if (code != 7) return;
    if (k == CANCEL || k == APPLY) {
        close_picker(k == APPLY);
        return;
    }
    if (k == PALETTE) {
        D->draft_mono ^= 1;
    } else
        S->draft ^= BIT(grid_index(k));
    paint();
}
static void button(Obj b, const char *s, unsigned id) {
    clear(b, 0x10 | 0x4000 | 0x8000);
    add(b, 2);
    style(b, 0x08040c90, id < CANCEL ? 0x08066f98 : 0x080611e4);
    style(b, 0x08040c6e, 2);
    style(b, 0x08040b6c, 255);
    style(b, 0x08040c64, 6);
    style(b, 0x08040c5a, id < CANCEL ? 5 : id == PALETTE ? 9 : 13);
    text(b, s);
    size(b, 76, 52);
    align(b, 1, id < CANCEL ? 2 + 80 * (id % 3) : 242,
          3 + 57 * (id < CANCEL ? id / 3 : id - CANCEL));
    listen(b, picker_event, 0, id);
}
static void open_picker(int by_dial) {
    if (S->open || !valid(S->owner) || IS_MULTI || !TX) return;
    commit_view();
    Obj o = CALL(0x08047228, Obj, Obj, int, int, int, int, int)(S->owner, 1, 0, 0, 320, 172);
    if (!o) return;
    clear(o, 0x10 | 0x4000 | 0x8000);
    add(o, 2);
    style(o, 0x08040b6c, 255);
    tint(o, 0);
    S->panel = o;
    S->draft = S->mask;
    D->draft_mono = D->mono;
    for (unsigned i = 0; i < PICK_RING; i++) {
        Obj b = label(o);
        if (!b) {
            S->panel = 0;
            CALL(0x0803cfc4, void, Obj)(o);
            return;
        }
        if (i < CANCEL) {
            unsigned id = grid_index(i);
            button(b, names[id], i);
            mark(b, 26, 37, 24, 4, hue(id));
        } else {
            button(b, i == CANCEL ? "X" : i == PALETTE ? "" : "OK", i);
            colors(b, i == PALETTE ? TILE : 0x303030, WHITE);
            if (i == PALETTE)
                for (int j = 0; j < 6; j++) mark(b, 8 + 10 * j, 33, 9, 4, hue(j));
        }
    }
    Obj ring = CALL(0x08047228, Obj, Obj, int, int, int, int, int)(o, 1, 2, 3, 76, 52);
    if (!ring) {
        S->panel = 0;
        CALL(0x0803cfc4, void, Obj)(o);
        return;
    }
    clear(ring, 2 | 0x10 | 0x4000 | 0x8000);
    style(ring, 0x08040b6c, 0);
    style(ring, 0x08040b76, 0xffff);
    style(ring, 0x08040b98, 2);
    style(ring, 0x08040c64, 6);
    show(ring, by_dial);
    paint();
    if (EDIT) CALL(0x0801f838, void, void)();
    EDIT = 0xff;
    if (GROUP) {
        CALL(0x0803920c, void, Obj, int)(GROUP, 0);
        CALL(0x08039514, void, Obj, int)(GROUP, 0);
        CALL(0x080393dc, void, Obj)(GROUP);
        for (unsigned i = 0; i < PICK_RING; i++) CALL(0x08039158, void, Obj, Obj)(GROUP, child(i));
    }
    S->open = PICKER;
}
#include "presets.h"
#include "preset_ui.h"

static void footer_event(void *e) {
    Obj obj = ((Obj *)e)[1];
    if (S->open || !obj || (obj != S->footer && obj != D->preset_key) ||
        S->owner != SCREEN || !TX || IS_MULTI)
        return;
    unsigned code = ((u8 *)e)[8] & 0x7f;
    if (code == 7) {
        int dial = CALL(0x080386c4, Obj, Obj)(e) == PTR(0x20000a5c);
        if (obj == D->preset_key) open_presets(dial);
        else open_picker(dial);
    } else if (code == 14 || code == 15) {
        colors(obj, code == 14 ? 0x343434 : 0x202020, 0xffffff);
    }
}
void gr_mount(Obj screen) {
    CALL(GR_SBAR, void, Obj)(screen);
    if (!S->init) seed(ABC);
    if (!S->loaded && TX && !IS_MULTI) load_slots();
    S->was_multi = IS_MULTI;
    S->open = 0;
    S->panel = 0;
    S->guard = 0;
    S->ready = 0;
    S->owner = screen;
    S->first = 0;
    S->footer = 0;
    D->preset_key = 0;
    bind_view();
    Obj h = label(UI(0));
    if (!h) return;
    S->footer = h;
    clear(h, 0x10 | 0x4000 | 0x8000);
    add(h, 2 | 0x400);
    style(h, 0x08040c5a, 0);
    style(h, 0x08040b6c, 255);
    style(h, 0x08040c64, 6);
    colors(h, 0x202020, 0xffffff);
    text(h, "");
    Obj p = label(UI(0));
    D->preset_key = p;
    size(h, p ? 158 : 320, PITCH);
    listen(h, footer_event, 0, 0);
    int x = p ? 49 : 132;
    for (int i = 0; i < 3; i++) mark(h, x, 21 + 12 * i, 27, 4, 0xffff);
    mark(h, x + 35, 29, 21, 4, 0xffff);
    mark(h, x + 44, 21, 4, 20, 0xffff);
    mark(h, x + 35, 45, 21, 4, 0xffff);
    if (p) {
        clear(p, 0x10 | 0x4000 | 0x8000);
        add(p, 2 | 0x400);
        style(p, 0x08040c5a, chinese() ? 20 : 22);
        style(p, 0x08040b6c, 255);
        style(p, 0x08040c64, 6);
        style(p, 0x08040c6e, 2);
        colors(p, TILE, WHITE);
        localized(p, "预设", "Preset", (u32)&card_font, 0x0805d5a4);
        size(p, 158, PITCH);
        listen(p, footer_event, 0, 1);
        if (IS_MULTI) show(p, 0);
    }
    listen(UI(0), scroll_event, 11, 0);
    /* LV_EVENT_SHORT_CLICKED leaves native drag and long press intact. */
    for (unsigned j = 1; j <= 3; j++) {
        listen(UI(0x64 + 28 * j), open_detail, 0, j);
        listen(UI(0x14 + 4 * j), open_detail, 0, j);
        D->lamps[j - 1] = lamp_icon(ROW(j));
    }
    if (IS_MULTI)
        show(h, 0);
    else {
        project();
        attach_footer();
    }
}
/* The native refresh skips full redraws while only a power value changes.
 * Commit before the incremental comparison too, even if the mode is stable. */
void gr_tick(void) {
    if (PREF->borrowed && ROLE != 4) restore_rx_brand();
    if (S->open && !S->guard && S->owner == SCREEN && (!TX || IS_MULTI)) {
        S->guard = 1;
        drop_panel();
        if (GROUP && B(0x2000065f) == 1) CALL(0x0802f320, void, void)();
        S->guard = 0;
    }
    if (TX && !IS_MULTI && S->init && S->ready && !S->was_multi && S->owner == SCREEN &&
        !S->guard && !S->open && B(0x2000065f) == 1)
        commit_view();
    CALL(0x08016a2c, void, void)();
}
void gr_refresh(void) {
    if (!S->init || !S->footer || S->owner != SCREEN || !TX) {
        CALL(0x0801a408, void, void)();
        return;
    }
    int change = S->was_multi != IS_MULTI || !S->loaded || !S->ready;
    if (S->open && IS_MULTI && !S->guard) drop_panel();
    if (S->ready && S->was_multi != IS_MULTI && GROUP && B(0x2000065f) == 1)
        CALL(0x0802f320, void, void)();
    if (!S->loaded && !IS_MULTI) load_slots();
    S->ready = 1;
    if (!IS_MULTI) {
        if (!change)
            commit_view();
        else {
            save_slots();
            bind_view();
        }
    }
    S->was_multi = IS_MULTI;
    if (change) {
        show(S->footer, !IS_MULTI);
        if (D->preset_key) show(D->preset_key, !IS_MULTI);
        if (!IS_MULTI) project();
    }
    CALL(0x0801a408, void, void)();
    if (!IS_MULTI && !S->open) attach_footer();
}

/* Encoder traversal is linear even at the ends of a recycled row window.
 * Always fall through to unmodified LVGL navigation on other screens. */
static int move(Obj group, int dir) {
    if (!TX || IS_MULTI || S->guard || !S->ready || !S->footer || !S->owner || S->owner != SCREEN ||
        group != GROUP || CALL(0x08033e40, Obj, Obj)(0) != SCREEN)
        return 0;
    Obj cur = CALL(0x0803936c, Obj, Obj)(group);
    if (!cur) return 0;
    if (S->open) {
        if (S->open == PRESETS && S->panel) {
            unsigned id = 0;
            while (id < PRESET_RING && child(id) != cur) id++;
            if (id >= PRESET_RING) return 0;
            unsigned next = D->confirm ? (id == EXIT_PRESETS ? RECALL : EXIT_PRESETS)
                                      : (id + PRESET_RING + dir) % PRESET_RING;
            focus(child(next));
            preset_focus(next);
            return 1;
        }
        if (S->open == DETAIL && S->panel) {
            if (D->adjust) {
                edit_detail(D->adjust, dir, -1, 0);
                return 1;
            }
            unsigned id = focus_key();
            if (id < RING) {
                unsigned next = (id + RING + dir) % RING;
                focus(child(next));
                outline(next);
                return 1;
            }
            return 0;
        }
        if (S->panel && CALL(0x0803dc10, Obj, Obj)(cur) == S->panel) {
            if (dir < 0 && cur == child(0)) {
                focus(child(APPLY));
                return 1;
            }
            if (dir > 0 && cur == child(APPLY)) {
                focus(child(0));
                return 1;
            }
        }
        return 0;
    }
    if (EDIT) return 0;
    int n = count(S->mask), r = -1;
    if ((cur == S->footer || cur == D->preset_key) && D->preset_key &&
        scroll_y() >= n * PITCH - 1) {
        if (dir > 0 || cur == D->preset_key) {
            focus(dir > 0 ? D->preset_key : S->footer);
            return 1;
        }
    }
    if (cur == S->footer || cur == D->preset_key)
        r = n + 1;
    else if (cur == ROW(0))
        r = 0;
    else
        for (int j = 1; j <= 3; j++)
            if (cur == ROW(j)) r = S->first + j;
    if (r < 0) return 0;
    int y = scroll_y();
    if (r * PITCH + PITCH <= y || r * PITCH >= y + 2 * PITCH)
        r = (y + PITCH / 2) / PITCH + (dir > 0 ? 0 : 1);
    r += dir;
    if (r < 0) r = 0;
    if (r > n + 1) r = n + 1;
    if (y > r * PITCH) y = r * PITCH;
    if (y < (r - 1) * PITCH) y = (r - 1) * PITCH;
    if (y < 0) y = 0;
    if (y > n * PITCH) y = n * PITCH;
    scroll_to(y);
    Obj next = r == n + 1 ? S->footer : r ? ROW(r - S->first) : ROW(0);
    focus(next);
    return 1;
}
__attribute__((naked)) static void native_next(Obj g __attribute__((unused))) {
    __asm__ volatile("push {r4,lr}\n mov r4,r0\n ldr r3,=0x08039225\n bx r3\n .ltorg");
}
__attribute__((naked)) static void native_prev(Obj g __attribute__((unused))) {
    __asm__ volatile("push {r4,lr}\n mov r4,r0\n ldr r3,=0x0803932d\n bx r3\n .ltorg");
}
#include "menu.h"
void gr_next(Obj g) {
    if (!menu_step(g, 1) && !move(g, 1)) native_next(g);
}
void gr_prev(Obj g) {
    if (!menu_step(g, -1) && !move(g, -1)) native_prev(g);
}

/* Only a full-screen picker or detail panel can receive the top-edge
 * presses reserved for the native pull-down. Other modal layers win. */
Obj gr_hit(Obj top, const int16_t *pt) {
    Obj (*find)(Obj, const int16_t *) = CALL(0x0803aa5c, Obj, Obj, const int16_t *);
    Obj normal = find(top, pt);
    if (!normal || !S->open || !TX || IS_MULTI || !S->owner || SCREEN != S->owner) return normal;
    const int16_t *xy = (const int16_t *)((u8 *)normal + 0x14);
    if (xy[0] != 0 || xy[1] != -196 || xy[2] != 319 || xy[3] != 23) return normal;
    if (CALL(0x08033e40, Obj, Obj)(0) != SCREEN || !valid(S->panel) ||
        CALL(0x0803dc10, Obj, Obj)(S->panel) != SCREEN)
        return normal;
    return find(SCREEN, pt);
}
