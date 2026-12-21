/* iT30Pro: continuous TX/Gr list on the stock LVGL display.
 * The original cards are a window on the selected groups. Radio
 * slots do not move with the window. Reuse the TX16 RAM window. No USB I/O. */
#include <stdint.h>
#include <stddef.h>
#include "layout.h"
/* C uses A-D. The other mounts have a fixed local row followed by A-C. */
enum { SLOTS = 4 - FIRST, NATIVE_MASK = (1 << SLOTS) - 1 };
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
#define MODE(i) B(K_MODE + (i))
#define POWER(i) B(K_POWER + (i))
#define FEC(i) B(K_FEC + (i))
#define ENABLE(i) B(K_ENABLED + (i))
#define IS_MULTI ((B(K_SHOE_MODE) & 3) == 2)
#define TX (B(K_ROLE) == 3)
#define SCREEN PTR(K_SCREEN)
#define GROUP PTR(K_GROUP)
#define UI(off) PTR(K_UI + (off))
#define ROW(i) UI(4u + 4u * (i))
#define EDIT B(K_DIAL)
#define BIT(i) (1u << (i))
enum { TTL = 0, MANUAL = 1, OFF = 2, GROUPS = 16, EMPTY = 16, PITCH = 71 };
struct gr_state {
    u8 first, init, busy, guard; /* first is a list offset, never a radio address. */
    Obj footer;
    u16 mask, retired, draft;
    u8 bound, open;
    u8 mode[16], power[16];
    /* Logical A..E, independent of row and native metering slot. Stored
     * as M code + 1: zero means no measurement, 1 means full power. */
    u8 staged[5], tcm[5], reserved[6], fec[16];
    Obj panel;
    Obj owner;
    u8 pending, loaded, was_multi, ready;
    u16 live; /* radio groups bound to the native slots */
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
 * is above the highest initial MSP (0x2001f478) and below the TX16 view. */
enum { PICKER = 1, DETAIL = 2, PRESETS = 3 };
/* Eligibility follows the group letter, independent of screen row and TX slot. */
/* Three columns, like X3 Pro. Keep the native indices of 1/2/3 (7..9)
 * and the old 16-bit record layout, even though the grid omits 0 and 4..9. */
enum { AVAILABLE = 0x03bf, CANCEL = 9, PALETTE, APPLY, PICK_RING };
static unsigned grid_index(unsigned k) {
    return k < 6 ? k : k + 1;
}
#include "shoot.h"
/* Address eligibility is independent from the count of simultaneous
 * metering slots. One of the available slots can serve D or E. */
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
    Obj lamps[SLOTS], preset_key;
    u8 selected, confirm, feedback;
    u16 held;  /* a source value outside the chosen range needs an explicit edit */
};
#define D ((volatile struct details *)0x2001fe00u)
_Static_assert(sizeof(*D) <= 0xa0 && 0x2001fe00u + sizeof(*D) <= 0x2001fea0u,
               "Detail storage overlaps TX16");
enum { BOOST = 0xfe, NATIVE_LIMIT = 70 };
static int limit(void) {
    return LOW_AVAILABLE && (PREF->flags & LOW_POWER) ? 130 : NATIVE_LIMIT;
}
static unsigned output(unsigned i) {
    unsigned extra = D->group[i].low;
    return extra ? extra : S->power[i];
}
static unsigned proxy_for(unsigned value) {
    if (value == BOOST) return 0;
    return value > 100 ? 91 + (value - 101) % 10 : value;
}
static int allowed(unsigned p) {
    return p == BOOST ? OD_ALLOWED : p <= (unsigned)limit();
}
static int held(unsigned i) {
    return (D->held & BIT(i)) || !allowed(output(i));
}
static void suspend_outliers(void) {
    if (!S->init) return;
    for (unsigned i = 0; i < 16; ++i)
        if ((S->mask & BIT(i)) && S->mode[i] == MANUAL && !allowed(output(i)))
            D->held |= BIT(i);
    /* Only invalidate comparison bytes. A menu callback never transmits,
     * enters an ISR, or substitutes the brighter boundary for a low group. */
    S->pending = 1;
    for (unsigned j = FIRST; j <= 3; ++j) B(K_LAST_POWER + j) = 0xfd;
}
#if MOUNT_C
/* C's Sender Flash setting follows the physical A slot. A scroll must
 * never turn an unrelated receiver or a low-power display proxy into
 * local light. Only redirect the two local trigger readers, never the
 * metering/radio array or the user's Sender Flash setting. */
__attribute__((used, noinline)) static volatile u8 *sender_mode(void) {
    static const u8 mute = OFF;
    if (S->init && TX && !IS_MULTI &&
        (!(S->live & S->mask & 1u) || (MODE(0) == MANUAL && (D->group[0].low || held(0)))))
        return (volatile u8 *)&mute;
    return &MODE(0);
}
__attribute__((naked)) void gr_sender_mode(void) {
    __asm__ volatile("push {r1-r3,lr}\n bl sender_mode\n ldrb r0,[r0]\n pop {r1-r3,pc}");
}
__attribute__((naked)) void gr_sender_source(void) {
    /* Restore the original ORRS flags for the native trigger decision. */
    __asm__ volatile(
        "push {r0-r4,lr}\n bl sender_mode\n mov r4,r0\n pop {r0-r3}\n"
        "ldrb r0,[r0]\n ldrb r1,[r1]\n orrs r1,r0\n ldrb r1,[r7]\n mov r0,r4\n pop {r4,pc}");
}
#endif
static void clear_detail(void) {
    clear_tcm();
    for (unsigned i = 0; i < sizeof(*D); ++i) B(0x2001fe00u + i) = 0;
    for (unsigned i = 0; i < 16; ++i) FLASH_K(i) = 0;
}
static void queue(unsigned i, unsigned flags) {
    D->group[i].jobs |= flags;
    D->queued |= BIT(i);
}
static void retire(unsigned i) {
    if (i < 5) S->tcm[i] = S->staged[i] = 0;
    D->held &= ~BIT(i);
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
    return nth(S->live, slot - FIRST);
}
static unsigned visible(unsigned slot) {
    return nth(S->mask, S->first + slot - FIRST);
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
    __asm__ volatile("ldr r0,=" STR(K_THIRDS) "\n ldr r4,=0x2001ff05\n bx lr\n .ltorg");
}
__attribute__((naked)) void gr_power_r8(void) {
    __asm__ volatile("ldr r8,=0x2001ff05\n bx lr\n .ltorg");
}
static void save_slots(void) {
    for (unsigned j = FIRST; j <= 3; j++) {
        unsigned i = idx(j);
        if (i == EMPTY) break;
        /* Never turn stray TTL metadata for a manual-only group into a flash. */
        if (!ttl_group(i) && MODE(j) == TTL) {
            MODE(j) = OFF;
            ENABLE(j) = 0;
            B(K_ACTIVE_MASK) &= ~BIT(j);
        }
        S->mode[i] = MODE(j);
        S->power[i] = POWER(j);
        unsigned low = D->group[i].low;
        if (low && S->power[i] != proxy_for(low)) D->group[i].low = 0;
        S->fec[i] = FEC(j);
    }
}
/* Keep metered groups in the native slots. Other selected
 * receivers use explicit manual or OFF frames, irrespective of scroll. */
static u16 pick_slots(u16 mask) {
    u16 live = 0;
    unsigned n = 0;
    for (unsigned i = 0; i < 16 && n < SLOTS; i++)
        if (ttl_group(i) && (mask & BIT(i)) && S->mode[i] == TTL) {
            live |= BIT(i);
            n++;
        }
    for (unsigned i = 0; i < 16 && n < SLOTS; i++)
        if ((mask & BIT(i)) && !(live & BIT(i))) {
            live |= BIT(i);
            n++;
        }
    return live;
}
static void load_slots(void) {
    u8 f = B(K_ACTIVE_MASK) & ~(NATIVE_MASK << FIRST);
    u16 before = S->live;
    S->live = pick_slots(S->mask);
    for (unsigned j = FIRST; j <= 3; j++) {
        unsigned i = idx(j);
        if (i != EMPTY && !ttl_group(i) && S->mode[i] == TTL) S->mode[i] = OFF;
        u8 mode = i == EMPTY ? OFF : S->mode[i];
        /* A mode change must deliver BC even when TCM yields the same
         * number as the last manual command cached by the idle sender. */
        if (MODE(j) == TTL && mode == MANUAL) B(K_LAST_POWER + j) = 0xfd;
        MODE(j) = mode;
        POWER(j) = i == EMPTY ? 70 : S->power[i];
        FEC(j) = i == EMPTY ? 0 : S->fec[i];
        if (TX && !IS_MULTI) {
            ENABLE(j) = mode != OFF;
#if MOUNT_S || MOUNT_C || MOUNT_N
            /* The camera parser skips B9 when a newly bound record is
             * hidden. Keep the lower seven native settings intact. */
            if (mode == TTL) B(K_METERED + 6 * j) |= 0x80;
#endif
            if (mode != OFF) f |= BIT(j);
        }
        if (!S->loaded || before != S->live) {
            B(K_LAST_MODE + j) = 0xfe;
            B(K_LAST_POWER + j) = 0xfd;
        }
    }
    if (TX && !IS_MULTI) B(K_ACTIVE_MASK) = f;
    if (before != S->live && S->loaded) S->pending = 1;
    S->loaded = 1;
}
static void bind_view(void) {
    S->bits = B(K_ACTIVE_MASK) & ~0x0f;
    for (unsigned j = 0; j <= 3; j++) {
        unsigned i = (!FIRST || j) ? visible(j) : EMPTY;
        u8 m = (!FIRST || j) ? (i == EMPTY ? OFF : S->mode[i]) : MODE(0);
        S->last_m[j] = S->vm[j] = m;
        S->last_p[j] = S->vp[j] = (!FIRST || j) ? (i == EMPTY ? 70 : S->power[i]) : POWER(0);
        S->last_f[j] = S->vf[j] = (!FIRST || j) ? (i == EMPTY ? 0 : S->fec[i]) : FEC(0);
        S->ve[j] = m != OFF;
        if (m != OFF) S->bits |= BIT(j);
    }
    S->bound = 1;
}
/* Only deliberate edits change backing data. Rotation of the viewport
 * cannot fire a radio update, move a TTL group, or mark settings dirty. */
static unsigned set_output(unsigned i, unsigned value);
static int snap_thirds(int v);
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
        if (FIRST && !j) {
            if (dm) {
                if (LEGACY && m == TTL) m = MANUAL;
                MODE(0) = m;
                ENABLE(0) = m != OFF;
                B(K_ACTIVE_MASK) = (B(K_ACTIVE_MASK) & ~1u) | (m != OFF);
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
                if (!ttl_group(i) || metered >= SLOTS) m = MANUAL;
            }
            if (i < 5) {
                check_meter();
                unsigned sample = S->tcm[i];
                if (S->mode[i] == TTL && m == MANUAL && B(K_TCM) && sample) {
                    int level = sample - 1;
                    if (B(K_THIRDS)) level = snap_thirds(level);
                    S->power[i] = set_output(i, level);
                    dp = 0;  /* ignore stale power in the recycled UI row */
                }
                S->tcm[i] = S->staged[i] = 0;
            }
            S->mode[i] = m;
            if (m != OFF && D->manual && !D->group[i].zoom) queue(i, ZOOM_JOB);
        }
        if (dp) {
            S->power[i] = p;
            /* A native drag can leave the extra range without a detent. */
            unsigned ext = D->group[i].low;
            if (ext && p != proxy_for(ext)) D->group[i].low = 0;
        }
        if (dt) {
            S->fec[i] = t;
            if (i < 5) S->tcm[i] = S->staged[i] = 0;
        }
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
    S->mask = S->live = NATIVE_MASK;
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
    for (unsigned i = 0; i < SLOTS; i++)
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
    if (before != mask) B(K_DIRTY) = 1;
    S->pending = 1;
    unlock(irq);
}

/* Save real native groups even when another page occupies the display. */
u8 *gr_pack(u8 *record, unsigned nibble) {
    CALL(GR_PACK, void, u8 *, unsigned)(record, nibble);
    if (record != (u8 *)K_RECORD) return record;
    if (!S->init && !PREF->flags) return record;
    u16 mask = (S->init ? S->mask : NATIVE_MASK) | PREF->archived;
    unsigned flags = clean_flags(PREF->flags);
    if (S->loaded) {
        for (unsigned i = 0; i < SLOTS; i++) {
            unsigned m = S->mode[i], p = S->power[i], t = S->fec[i];
            for (unsigned j = FIRST; j <= 3; j++)
                if (idx(j) == i) {
                    m = MODE(j);
                    p = POWER(j);
                    t = FEC(j);
                }
            /* Never persist a UI proxy as a stronger firing power. */
            if (m == MANUAL && (D->group[i].low || held(i))) m = OFF;
            record[0x10 + FIRST + i] = p;
            record[0x1f + FIRST + i] = m;
            record[0x24 + FIRST + i] = t;
            if (TX && !IS_MULTI) record[0x29 + FIRST + i] = m != OFF;
        }
    }
    unsigned check = crc(mask | ((flags | 128) << 16), 24);
    for (unsigned i = 0; i < 4; i++) {
        unsigned v = (mask >> (4 * i)) & 15;
        record[0x29 + i] = (record[0x29 + i] & 1) | (v << 1) | (((check >> (2 * i)) & 3) << 5) |
                           (((flags >> i) & 1) << 7);
    }
    unsigned tag = MENU_TAG | (flags >> 4);
    record[0x2d] = (record[0x2d] & 1) | (tag << 1);
    return record;
}
void gr_loaded(void) {
    clear_options();
    int mask = decode_choices((const volatile u8 *)K_READ_FLAGS);
    if (mask < 0 && B(K_READ_RECORD) == 0x5a) {
        /* A torn final record can have a good native header but no valid
         * selector. Stop at that record. Never restore older preferences
         * across an explicit factory reset (unmarked native record). */
        unsigned last = B(K_RECORD_INDEX);
        if (last < 25 && (B(K_READ_FLAGS + 4) >> 1) != 0) {
            while (last && mask < 0) {
                const volatile u8 *prior = (const volatile u8 *)(0x0800b800u + (--last) * 80);
                if (prior[0] != 0x5a || !(prior[0x2d] >> 1)) break;
                mask = decode_choices(prior + 0x29);
            }
        }
    }
    seed(mask < 0 ? NATIVE_MASK : mask);
}
void gr_reset(void) {
    clear_options();
    S->init = 0;
    clear_detail();
    S->first = 0;
    S->mask = S->live = NATIVE_MASK;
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
    if (key >= 0xe0 && key <= 0xe5 && !LINEAR) return;
    if (contact_active() && (key == 0xb9 || (key >= 0xe0 && key <= 0xe5))) return;
    unsigned wire;
    if (slot == 0x50)
        wire = slot;
    else if (slot & 0x80)
        wire = slot & 15;
    else if ((FIRST && !slot) || !S->init || IS_MULTI || !TX)
        wire = slot + 10 - FIRST;
    else {
        if (slot > 3) return;
        unsigned i = idx(slot);
        if (i == EMPTY) return;
        wire = (i + 10) & 15;
    }
    if ((key == 0xb9 || key == 0xe5 || (key == 0xb1 && val == TTL)) &&
        (!FIRST || slot) && wire < 16 && TX && !IS_MULTI && !ttl_group((wire + 6) & 15)) return;
    if (key == 0xbc && (!FIRST || slot) && wire < 16 && val != 0xff && S->init && TX && !IS_MULTI) {
        unsigned i = (wire + 6) & 15;
        /* The local head may still be in overdrive from another role.
         * Restore normal 1/1 here. Only this group's explicit selection
         * can request FE. A suspended group always sends OFF. */
        if (val == BOOST) val = 0;
        if ((S->mask & BIT(i)) && S->mode[i] == MANUAL) {
            unsigned extra = D->group[i].low;
            if (held(i)) val = 0xff;
            else if (extra && val == proxy_for(extra)) val = extra;
        }
        if (val != 0xff && !allowed(val)) val = 0xff;
    }
    if ((key == 0xb9 || key == 0xe5) && wire >= 10 && wire <= 14 &&
        (!FIRST || slot) && slot <= 3 && TX && S->init && !IS_MULTI &&
        B(K_PACKET) == 0xb6 && MODE(slot) == TTL && B(K_TCM))
        stage_tcm(wire - 10, key, val);
    buf[1] = wire;
    buf[2] = key;
    buf[3] = val;
    CALL(K_FIFO, void, void)();
}
static void send(unsigned slot, unsigned key, unsigned value) {
    CALL(K_SEND, void, unsigned, unsigned, unsigned)(slot, key, value);
}
static void emit(unsigned i, unsigned key, unsigned value, unsigned us) {
    send(0x80 | ((i + 10) & 15), key, value);
    CALL(K_DELAY, void, unsigned)(us);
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
    unsigned mm = B(K_ZOOM);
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
    if (!S->init || S->busy || !TX || IS_MULTI || (B(0x20000079) & 0x80) || B(K_SHOT)) return;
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
    CALL(K_TEST_SYNC, void, void)();
    sync_others(500);
}
/* Never touch the radio from an LVGL callback. This epilogue runs after
   the firmware's existing TX busy checks and native slot update. */
__attribute__((used, noinline)) void gr_deferred(void) {
#if MOUNT_F || MOUNT_O || MOUNT_L
    /* These native pollers use a separate radio-busy flag. */
    if (B(K_SHOT)) return;
#endif
    if (S->pending && !S->busy && TX && !IS_MULTI && !(B(0x20000079) & 0x80)) {
        S->pending = 0;
        sync_others(500);
    }
    flush_detail();
}
__attribute__((naked)) void gr_tx_tail(void) {
    __asm__ volatile("bl gr_deferred\n pop.w {r4-r10,pc}");
}

/* All LVGL calls use the target application's own heap and widget ABI. */
static int valid(Obj o) {
    return o && CALL(K_VALID, int, Obj)(o);
}
static void style(Obj o, unsigned a, unsigned v) {
    CALL(a, void, Obj, unsigned, unsigned)(o, v, 0);
}
static void text(Obj o, const char *s) {
    CALL(K_TEXT, void, Obj, const char *)(o, s);
}
/* The OEM brightness renderer, EEPROM and local pulse tables stop at
 * 100. For a remote M code from 101 through 130, project the matching
 * tenth of a stop in the 1/1024 decade. Only the group sender substitutes
 * the real code. The local flash, TTL, RX, OFF and Multi never see it. */
static unsigned set_output(unsigned i, unsigned value) {
    if (value > 130 && value != BOOST) return S->power[i];
    unsigned low = value > 100 ? value : 0;
    unsigned proxy = proxy_for(value);
    if (D->group[i].low != low || (D->held & BIT(i)) || !allowed(value)) {
        unsigned irq = lock();
        /* A shutter interrupt must see either the old pair or the new
         * pair, never a 1/1024 proxy without its remote power code. */
        if (allowed(value)) D->held &= ~BIT(i);
        else D->held |= BIT(i);
        D->group[i].low = low;
        S->power[i] = proxy;
        if (S->live & BIT(i)) {
            for (unsigned slot = FIRST; slot <= 3; slot++)
                if (idx(slot) == i) {
                    POWER(slot) = proxy;
                    B(K_LAST_POWER + slot) = 0xfd;
                }
        } else
            S->pending = 1;
        unlock(irq);
    }
    return proxy;
}
static unsigned native_step(unsigned dim, unsigned v, unsigned quantum) {
    return CALL(K_M_STEP, unsigned, unsigned, unsigned, unsigned)(dim, v, quantum);
}
static unsigned next_power(unsigned j, unsigned dim, unsigned v, unsigned quantum) {
    if ((FIRST && !j) || j > 3 || !TX || IS_MULTI || !S->init || S->vm[j] != MANUAL)
        return native_step(dim, v, quantum);
    unsigned i = visible(j);
    if (i == EMPTY || v == 0xff) return v;
    unsigned p = D->group[i].low;
    if (p == BOOST) return dim ? set_output(i, 0) : v;
    if (!p) p = v;
    if (p > (unsigned)limit()) return dim ? v : set_output(i, limit());
    if (!p && !dim) return OD_ALLOWED ? set_output(i, BOOST) : 0;
    /* Match the native 0/3/7 grid. An external group
     * button must not toggle the local head's global OD state. */
    int next = p;
    if (quantum == 3) {
        unsigned rem = p % 10;
        int delta = dim ? (rem < 3 ? 3 : rem < 7 ? 7 : 10) : (rem > 7 ? 7 : rem > 3 ? 3 : rem ? 0 : -3);
        next += delta - (int)rem;
    } else if (quantum == 1 || quantum == 10)
        next += dim ? (int)quantum : -(int)quantum;
    return set_output(i, next < 0 ? 0 : next > limit() ? limit() : next);
}
__attribute__((used, noinline)) unsigned gr_step_impl(unsigned dim, unsigned v, unsigned quantum) {
    return next_power(B(K_ROW), dim, v, quantum);
}
/* The two dial handlers keep the row pointer in r3 across the stock call. */
__attribute__((naked)) void gr_step(void) {
    __asm__ volatile("push {r3,lr}\n bl gr_step_impl\n pop {r3,pc}");
}
void gr_mtx(Obj den, Obj num, Obj slash, Obj sub, Obj slider, Obj track, Obj more,
            volatile u8 *level) {
    CALL(K_DRAW_LEVEL, void, Obj, Obj, Obj, Obj, Obj, Obj, Obj,
         volatile u8 *)(den, num, slash, sub, slider, track, more, level);
    if (!TX || IS_MULTI || !S->init) return;
    for (unsigned j = FIRST; j <= 3; j++) {
        if (level != S->vp + j || S->vm[j] != MANUAL) continue;
        unsigned i = visible(j);
        if (i == EMPTY) return;
        unsigned v = D->group[i].low;
        if (held(i) || v == BOOST) {
            text(num, "");
            text(slash, "");
            text(sub, "");
            style(den, K_FONT, K_VALUE_FONT);
            text(den, held(i) ? "OFF" : "1.1/1");
            return;
        }
        if (v < 101 || v > 130) return;
        const char *prefix = PTR((u32)num + 0x24);
        if (prefix && *prefix == '1') {
            text(den, v <= 110 ? "2048" : v <= 120 ? "4096" : "8192");
        } else {
            char dec[5] = {'-', '0' + (v - 100) / 10, '.', '0' + v % 10, 0};
            /* The native 42 px numeric font has no minus glyph. */
            style(den, K_FONT, K_VALUE_FONT);
            text(den, dec);
        }
        return;
    }
}

static void show(Obj o, int visible) {
    CALL(visible ? K_CLEAR_FLAG : K_ADD_FLAG, void, Obj, unsigned)(o, 1);
}
static void clear(Obj o, unsigned f) {
    CALL(K_CLEAR_FLAG, void, Obj, unsigned)(o, f);
}
static void add(Obj o, unsigned f) {
    CALL(K_ADD_FLAG, void, Obj, unsigned)(o, f);
}
static void align(Obj o, int a, int x, int y) {
    CALL(K_ALIGN, void, Obj, int, int, int)(o, a, x, y);
}
static void colors(Obj o, unsigned bg, unsigned fg) {
    style(o, K_BG, CALL(K_COLOR, u16, unsigned)(bg));
    style(o, K_FG, CALL(K_COLOR, u16, unsigned)(fg));
}
static Obj child(unsigned i) {
    return CALL(K_CHILD, Obj, Obj, int)(S->panel, i);
}

static Obj part(unsigned id, unsigned k) {
    return CALL(K_CHILD, Obj, Obj, int)(child(id), k);
}
static Obj label(Obj parent) {
    return CALL(K_LABEL, Obj, Obj)(parent);
}
static void listen(Obj o, void (*fn)(void *), unsigned code, unsigned id) {
    CALL(K_LISTEN, void, Obj, void (*)(void *), unsigned, unsigned)(o, fn, code, id);
}
static void size(Obj o, int w, int h) {
    CALL(K_SIZE, void, Obj, int, int)(o, w, h);
}
static void tint(Obj o, u16 c) {
    style(o, K_BG, c);
}
static unsigned hue(unsigned i) {
    return H(K_COLORS + 2 * ((i + 10) & 15));
}
static Obj mark(Obj o, int x, int y, int w, int h, u16 c) {
    Obj a = CALL(K_BOX, Obj, Obj, int, int, int, int, int)(o, 1, x, y, w, h);
    if (!a) return 0;
    clear(a, 2 | 0x10 | 0x4000 | 0x8000);
    style(a, K_BORDER_WIDTH, 0);
    style(a, K_RADIUS, 1);
    style(a, K_OPACITY, 255);
    tint(a, c);
    return a;
}
/* The X3 list shows the modelling lamp separately from flash mode.
 * The indicator is passive, so swiping over it still scrolls the row. */
static Obj lamp_icon(Obj row) {
    Obj icon = mark(row, 15, 2, 18, 18, 0);
    if (!icon) return 0;
    style(icon, K_OPACITY, 0);
    Obj bulb = mark(icon, 4, 1, 10, 10, 0xffff);
    if (bulb) style(bulb, K_RADIUS, 5);
    mark(icon, 7, 9, 4, 3, 0xffff);
    mark(icon, 7, 13, 4, 2, 0xffff);
    show(icon, 0);
    return icon;
}
static void scroll_to(int y) {
    CALL(K_SCROLL_TO, void, Obj, int, int)(UI(0), y, 0);
}
static int scroll_y(void) {
    return CALL(K_SCROLL_Y, int, Obj)(UI(0));
}
static void focus(Obj o) {
    CALL(K_FOCUS, void, Obj)(o);
}
static unsigned window(int y, unsigned n) {
    if (n <= SLOTS || y < (1 + FIRST) * PITCH) return 0;
    unsigned first = (unsigned)y / PITCH - FIRST;
    return first > n - SLOTS ? n - SLOTS : first;
}
static void project(void) {
    unsigned n = count(S->mask);
    for (unsigned j = FIRST; j <= 3; j++) {
        unsigned i = visible(j);
        Obj row = ROW(j), l = UI(0x34 + 4 * j), pill = UI(0x14 + 4 * j);
        show(row, i != EMPTY);
        if (i == EMPTY) continue;
        align(row, 1, 0, (j + S->first) * PITCH);
        style(l, K_FONT, K_NORMAL);
        text(l, names[i]);
        CALL(K_ALIGN_TO, void, Obj, Obj, int, int, int)(l, pill, 9, 0, -3);
        tint(UI(0x44 + 4 * j), D->mono ? 0xffff : hue(i));
        if (D->lamps[j - FIRST]) show(D->lamps[j - FIRST], D->group[i].mode >= FIXED);
    }
    align(S->footer, 1, 0, (n + FIRST) * PITCH);
    if (D->preset_key) align(D->preset_key, 1, 162, (n + FIRST) * PITCH);
}
static void repaint(void) {
    project();
    if (S->ready)
        CALL(K_REFRESH, void, void)();
    else
        CALL(K_INIT_VIEW, void, void)();
}
static void scroll_event(void *e) {
    if (S->guard || S->open || !S->init || !S->ready || S->owner != SCREEN ||
        ((Obj *)e)[1] != UI(0) || !TX || IS_MULTI)
        return;
    unsigned pos = window(scroll_y(), count(S->mask));
    if (pos == S->first) return;
    S->guard = 1;
    if (EDIT == 0x11) CALL(K_END_EDIT, void, void)();
    commit_view();
    S->first = pos;
    bind_view();
    for (unsigned j = FIRST; j <= 3; j++) B(K_LAST_DRAG + j) = 0;
    repaint();
    S->guard = 0;
}
static void paint(void) {
    unsigned mask = S->draft;
    for (unsigned k = 0; k < CANCEL; k++) {
        unsigned i = grid_index(k);
        Obj b = child(k);
        /* Show exactly which live groups will be retired before OK. */
        int on = mask & BIT(i);
        int removal = !on && (S->mask & BIT(i));
        colors(b, removal ? 0x8c1818 : 0x202020, on || removal ? 0xffffff : 0x505050);
        Obj bar = CALL(K_CHILD, Obj, Obj, int)(b, 0);
        if (bar) tint(bar, on ? (D->draft_mono ? 0xffff : hue(i)) : 0);
    }
    for (unsigned i = 0; i < 6; i++) {
        Obj bar = part(PALETTE, i);
        if (bar) tint(bar, D->draft_mono ? 0xffff : hue(i));
    }
    colors(child(APPLY), (S->mask & ~mask) ? 0x8c1818 : 0x303030, 0xffffff);
    char s[4] = {'0' + count(mask), '/', '9', 0};
    text(child(PALETTE), s);
}
static void attach_footer(void) {
    if (GROUP && CALL(K_OBJ_GROUP, Obj, Obj)(ROW(0)) == GROUP &&
        CALL(K_OBJ_GROUP, Obj, Obj)(S->footer) != GROUP)
        CALL(K_ADD_FOCUS, void, Obj, Obj)(GROUP, S->footer);
    if (D->preset_key && GROUP && CALL(K_OBJ_GROUP, Obj, Obj)(ROW(0)) == GROUP &&
        CALL(K_OBJ_GROUP, Obj, Obj)(D->preset_key) != GROUP)
        CALL(K_ADD_FOCUS, void, Obj, Obj)(GROUP, D->preset_key);
}
static void drop_panel(void) {
    D->adjust = D->pressed = 0;
    Obj panel = S->panel;
    S->panel = 0;
    S->open = 0;
    if (valid(panel)) CALL(K_DESTROY, void, Obj)(panel);
    if (EDIT == 0xff) EDIT = 0;
}
static void close_picker(int commit) {
    S->guard = 1;
    unsigned origin = S->open == DETAIL ? D->slot : (FIRST ? 0 : EMPTY);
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
                    y = (rank + FIRST - 1) * PITCH;
                    break;
                }
        } else
            y = n ? (n + FIRST - 2) * PITCH : 0;
    }
    if (y < 0) y = 0;
    if (!FIRST && !S->mask) y = 0;
    if (y > (int)count(S->mask) * PITCH) y = (int)count(S->mask) * PITCH;
    S->first = window(y, count(S->mask));
    bind_view();
    B(K_SCROLLING) = 0;
    B(K_ROW) = 0;
    H(K_CURRENT_Y) = y;
    H(K_TARGET_Y) = y;
    CALL(K_RESTORE_FOCUS, void, void)();
    attach_footer();
    repaint();
    unsigned r = (unsigned)y / PITCH;
    Obj target = r == count(S->mask) ? S->footer : ROW(r - S->first + FIRST);
    if ((!FIRST || origin) && origin <= 3 && visible(origin) == D->group_id) target = ROW(origin);
    if (presets) target = recalled ? (!FIRST && !S->mask ? S->footer : ROW(0)) : D->preset_key;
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
    unsigned end = limit();
    if (p == BOOST) p = 0;
    if (p > end) p = end;
    return 1 + ((end - p) * 100 + end / 2) / end;
}
__attribute__((used, noinline)) unsigned gr_drag_impl(unsigned at, unsigned j) {
    if ((FIRST && !j) || j > 3 || !TX || IS_MULTI || !S->ready || S->open || S->vm[j] != MANUAL ||
        B(K_MAX_LEVEL) != 101 || S->vp[j] == 0xff)
        return 0;
    unsigned i = visible(j);
    if (i == EMPTY) return 0;
    int thirds = B(K_THIRDS) != 0;
    int previous = B(K_LAST_DRAG + j);
    int delta = (int)at - previous;
    if (!delta && at == 0) delta = -1;
    if (!delta && at == (thirds ? 30u : 100u)) delta = 1;
    int p = D->group[i].low ? D->group[i].low : S->vp[j];
    if (!delta) return gauge(p);
    if (p == BOOST) p = 0;
    if (thirds) {
        int ticks = (p / 10) * 3 + (p % 10 >= 5 ? 2 : p % 10 >= 2 ? 1 : 0);
        ticks = bound(ticks - delta, 0, limit() * 3 / 10);
        p = 10 * (ticks / 3) + (ticks % 3 == 0 ? 0 : ticks % 3 == 1 ? 3 : 7);
    } else
        p = bound(p - delta, 0, limit());
    S->vp[j] = set_output(i, p);
    return gauge(p);
}
__attribute__((naked)) void gr_drag(void) {
    __asm__ volatile("push {r0,r1}\n bl gr_drag_impl\n cmp r0,#0\n mov r12,r0\n pop {r0,r1}\n"
                     "beq 1f\n mov r4,r12\n ldr pc,=" STR(K_DRAG_DONE) "\n"
                     "1: ldr r2,=" STR(K_FLASH_MODE) "\n movs r4,#7\n ldr pc,=" STR(K_DRAG_RESUME) "\n .ltorg");
}
void gr_track(Obj o, unsigned value, unsigned anim) {
    if (S->init && TX && !IS_MULTI && B(K_MAX_LEVEL) == 101) {
        for (unsigned j = FIRST; j <= 3; j++) {
            if (UI(0x68 + 28 * j) != o || S->vm[j] != MANUAL || S->vp[j] == 0xff) continue;
            unsigned i = visible(j);
            if (i != EMPTY) value = gauge(D->group[i].low ? D->group[i].low : S->vp[j]);
            break;
        }
    }
    CALL(K_BAR_VALUE, void, Obj, unsigned, unsigned)(o, value, anim);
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
/* C stores compensation in eighths. Convert only the UI, never the
 * value kept in a scene or passed back to native metering. */
#if MOUNT_C
static int fec_display(unsigned i) {
    int f = (int8_t)S->fec[i];
    return f < 0 ? -((-f * 6 + 4) / 8) : (f * 6 + 4) / 8;
}
static int fec_tick(int tick) {
    int n = 9 - tick;
    return n < 0 ? -((-n * 8 + 1) / 3) : (n * 8 + 1) / 3;
}
#else
#define fec_display(i) ((int8_t)S->fec[i])
#define fec_tick(t) (18 - 2 * (t))
#endif
static void power_text(unsigned i) {
    char a[18], *p = a;
    if (S->mode[i] == OFF) {
        text(child(OUTPUT), "OFF");
        return;
    }
    if (S->mode[i] == TTL) {
        int f = fec_display(i);
        if (f) *p++ = f > 0 ? '-' : '+';
        unsigned tenths = ((unsigned)(f < 0 ? -f : f) * 10 + 3) / 6;
        p = number(p, tenths / 10);
        *p++ = '.';
        number(p, tenths % 10);
    } else {
        unsigned v = output(i);
        if (held(i)) {
            text(child(OUTPUT), "OFF");
            return;
        }
        if (v == BOOST) {
            text(child(OUTPUT), B(K_DECIMAL) ? "10.1" : "1.1/1");
            return;
        }
        if (v > 130) {
            text(child(OUTPUT), "--");
            return;
        }
        if (B(K_DECIMAL)) {
            int t = 100 - (int)v;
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
    style(part(LIGHT, 0), K_FG, lit ? 0xffff : 0x94b2);
    value_text(LIGHT, pct, "%");
    colors(child(LIGHT), active == LIGHT ? ACTIVE : TILE,
           active == LIGHT || l->mode == FIXED ? WHITE : MUTED);
    colors(child(PROP), l->mode == FOLLOW ? ACTIVE : TILE, l->mode == FOLLOW ? WHITE : MUTED);
    value_text(KELVIN, k * 100, " K");
    colors(child(KELVIN), active == KELVIN ? ACTIVE : TILE, k || active == KELVIN ? WHITE : MUTED);
    int amount = -1;
    unsigned font = K_VALUE_FONT;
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
        if (mode == MANUAL && !held(i) && output(i) <= 130) {
            amount = 180 - (int)output(i) * 180 / limit();
            if (!(output(i) % 10) && !B(K_DECIMAL)) font = K_LARGE;
        } else if (mode == TTL)
            amount = (18 - fec_display(i)) * 5;
    }
    style(child(OUTPUT), K_FONT, font);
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
    CALL(K_LAYOUT, void, Obj)(S->panel);
    const int16_t *r = (const int16_t *)((u8 *)b + 0x14);
    size(ring, r[2] - r[0] + 1, r[3] - r[1] + 1);
    align(ring, 1, r[0], r[1]);
    style(ring, K_BORDER_COLOR, D->adjust ? 0xf800 : 0xffff);
    show(ring, 1);
}
static unsigned focus_key(void) {
    Obj obj = CALL(K_FOCUSED, Obj, Obj)(GROUP);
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
            if (B(K_THIRDS)) p = snap_thirds(p);
            S->vp[slot] = set_output(D->group_id, p);
        } else if (dir)
            S->vp[slot] = next_power(slot, dir < 0, S->vp[slot], fast ? 10 : B(K_THIRDS) ? 3 : 1);
        else
            return;
    } else if (m == TTL) {
        if (pos >= 0)
            S->vf[slot] = fec_tick((pos + 5) / 10);
        else if (dir)
            S->vf[slot] = CALL(K_FEC_STEP, unsigned, unsigned, unsigned)(dir < 0, S->vf[slot]);
        else
            return;
    } else
        return;
    commit_view();
    B(K_DIRTY) = 1;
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
    int touch = CALL(K_INPUT, Obj, void)() == PTR(K_TOUCH);
    int value = id == ZOOM || id == LIGHT || id == KELVIN || id == OUTPUT;
    int dir = id == MINUS ? -1 : id == PLUS ? 1 : 0;
    if (code == 14 || code == 1) {
        if (touch) D->adjust = 0;
        outline(touch ? RING : id);
    }
    if (code == 1) D->drag = 0;
    if (touch && (code == 1 || code == 2)) {
        int16_t xy[2];
        CALL(K_POINT, void, Obj, int16_t *)(PTR(K_TOUCH), xy);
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
    if (S->open || S->guard || S->owner != SCREEN || !S->ready || !TX || IS_MULTI || (FIRST && !j) || j > 3 ||
        B(K_TRANSITION) || B(K_PAGE) != 1 || CALL(K_ACTIVE, Obj, Obj)(0) != SCREEN)
        return;
    unsigned i = visible(j);
    if (i == EMPTY) return;
    /* The stock slider may emit SHORT_CLICKED even after changing power.
     * Check the whole path, not just the position at release. */
    Obj indev = CALL(K_INPUT, Obj, void)();
    if (indev != PTR(K_TOUCH)) return;
    int16_t pt[2];
    CALL(K_POINT, void, Obj, int16_t *)(indev, pt);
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
    Obj panel = CALL(K_BOX, Obj, Obj, int, int, int, int, int)(S->owner, 1, 0, 0, 320, 172);
    if (!panel) return;
    clear(panel, 0x10 | 0x4000 | 0x8000);
    add(panel, 2);
    style(panel, K_OPACITY, 255);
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
        style(b, K_FONT, id == PROP || flash_k ? K_SMALL : K_NORMAL);
        style(b, K_SHADOW, 2);
        style(b, K_OPACITY, 255);
        style(b, K_RADIUS, 5);
        style(b, K_PAD_TOP, pad);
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
            style(badge, K_FONT, K_CAPTION);
            style(badge, K_FG, 0xb5b6);
            align(badge, 1, 10, 9);
        } else if (id == LIGHT) {
            /* One 119 x 50 target, with a passive switch and readout. */
            style(b, K_PAD_LEFT, 45);
            Obj title = label(b);
            if (!title) goto fail;
            clear(title, 2 | 0x10 | 0x4000 | 0x8000);
            style(title, K_FONT, K_CAPTION);
            text(title, "LED");
            align(title, 1, -35, -7);
            Obj track = mark(b, -36, 12, 30, 15, 0x5aeb);
            Obj knob = mark(b, -34, 14, 11, 11, 0xffff);
            if (!track || !knob) goto fail;
            style(track, K_RADIUS, 8);
            style(knob, K_RADIUS, 6);
            mark(b, 25, 44 - pad, 24, 3, 0xffff);
        } else if (id != PROP) {
            if (id == ZOOM || flash_k) {
                Obj title = label(b);
                if (!title) goto fail;
                clear(title, 2 | 0x10 | 0x4000 | 0x8000);
                style(title, K_FONT, K_CAPTION);
                style(title, K_FG, 0xa514);
                text(title, flash_k ? "FLASH" : "ZOOM");
                align(title, 2, 0, -17);
            }
            mark(b, w / 2 - 12, 44 - pad, 24, 3, 0xffff);
        }
    }
    Obj ring = CALL(K_BOX, Obj, Obj, int, int, int, int, int)(panel, 1, 2, 2, 62, 39);
    if (!ring) goto fail;
    clear(ring, 2 | 0x10 | 0x4000 | 0x8000);
    style(ring, K_OPACITY, 0);
    style(ring, K_BORDER_WIDTH, 2);
    style(ring, K_RADIUS, 5);
    show(ring, 0);
    draw_detail();
    if (EDIT) CALL(K_END_EDIT, void, void)();
    EDIT = 0xff;
    if (GROUP) {
        CALL(K_FREEZE, void, Obj, int)(GROUP, 0);
        CALL(K_EDIT, void, Obj, int)(GROUP, 0);
        CALL(K_REMOVE_ALL, void, Obj)(GROUP);
        for (unsigned n = 0; n < RING; n++) CALL(K_ADD_FOCUS, void, Obj, Obj)(GROUP, child(n));
    }
    S->open = DETAIL;
    return;
fail:
    S->panel = 0;
    CALL(K_DESTROY, void, Obj)(panel);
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
        cursor(CALL(K_INPUT, Obj, void)() == PTR(K_TOUCH) ? PICK_RING : k);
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
    style(b, K_FONT, id < CANCEL ? K_LARGE : K_BUTTON_FONT);
    style(b, K_SHADOW, 2);
    style(b, K_OPACITY, 255);
    style(b, K_RADIUS, 6);
    style(b, K_PAD_TOP, id < CANCEL ? 5 : id == PALETTE ? 9 : 13);
    text(b, s);
    size(b, 76, 52);
    align(b, 1, id < CANCEL ? 2 + 80 * (id % 3) : 242,
          3 + 57 * (id < CANCEL ? id / 3 : id - CANCEL));
    listen(b, picker_event, 0, id);
}
static void open_picker(int by_dial) {
    if (S->open || !valid(S->owner) || IS_MULTI || !TX) return;
    commit_view();
    Obj o = CALL(K_BOX, Obj, Obj, int, int, int, int, int)(S->owner, 1, 0, 0, 320, 172);
    if (!o) return;
    clear(o, 0x10 | 0x4000 | 0x8000);
    add(o, 2);
    style(o, K_OPACITY, 255);
    tint(o, 0);
    S->panel = o;
    S->draft = S->mask;
    D->draft_mono = D->mono;
    for (unsigned i = 0; i < PICK_RING; i++) {
        Obj b = label(o);
        if (!b) {
            S->panel = 0;
            CALL(K_DESTROY, void, Obj)(o);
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
    Obj ring = CALL(K_BOX, Obj, Obj, int, int, int, int, int)(o, 1, 2, 3, 76, 52);
    if (!ring) {
        S->panel = 0;
        CALL(K_DESTROY, void, Obj)(o);
        return;
    }
    clear(ring, 2 | 0x10 | 0x4000 | 0x8000);
    style(ring, K_OPACITY, 0);
    style(ring, K_BORDER_COLOR, 0xffff);
    style(ring, K_BORDER_WIDTH, 2);
    style(ring, K_RADIUS, 6);
    show(ring, by_dial);
    paint();
    if (EDIT) CALL(K_END_EDIT, void, void)();
    EDIT = 0xff;
    if (GROUP) {
        CALL(K_FREEZE, void, Obj, int)(GROUP, 0);
        CALL(K_EDIT, void, Obj, int)(GROUP, 0);
        CALL(K_REMOVE_ALL, void, Obj)(GROUP);
        for (unsigned i = 0; i < PICK_RING; i++) CALL(K_ADD_FOCUS, void, Obj, Obj)(GROUP, child(i));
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
        int dial = CALL(K_EVENT_INDEV, Obj, Obj)(e) == PTR(K_ENCODER);
        if (obj == D->preset_key) open_presets(dial);
        else open_picker(dial);
    } else if (code == 14 || code == 15) {
        colors(obj, code == 14 ? 0x343434 : 0x202020, 0xffffff);
    }
}
void gr_mount(Obj screen) {
    CALL(GR_SBAR, void, Obj)(screen);
    if (!S->init) seed(NATIVE_MASK);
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
    style(h, K_PAD_TOP, 0);
    style(h, K_OPACITY, 255);
    style(h, K_RADIUS, 6);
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
        style(p, K_PAD_TOP, chinese() ? 20 : 22);
        style(p, K_OPACITY, 255);
        style(p, K_RADIUS, 6);
        style(p, K_SHADOW, 2);
        colors(p, TILE, WHITE);
        localized(p, "预设", "Preset", (u32)&card_font, K_NORMAL);
        size(p, 158, PITCH);
        listen(p, footer_event, 0, 1);
        if (IS_MULTI) show(p, 0);
    }
    listen(UI(0), scroll_event, 11, 0);
    /* LV_EVENT_SHORT_CLICKED leaves native drag and long press intact. */
    for (unsigned j = FIRST; j <= 3; j++) {
        listen(UI(0x64 + 28 * j), open_detail, 0, j);
        listen(UI(0x14 + 4 * j), open_detail, 0, j);
        D->lamps[j - FIRST] = lamp_icon(ROW(j));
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
    if (!TX || IS_MULTI || !B(K_TCM)) clear_tcm();
    else check_meter();
    if (PREF->borrowed && ROLE != 4) restore_rx_brand();
    if (S->open && !S->guard && S->owner == SCREEN && (!TX || IS_MULTI)) {
        S->guard = 1;
        drop_panel();
        if (GROUP && B(K_PAGE) == 1) CALL(K_RESTORE_FOCUS, void, void)();
        S->guard = 0;
    }
    if (TX && !IS_MULTI && S->init && S->ready && !S->was_multi && S->owner == SCREEN &&
        !S->guard && !S->open && B(K_PAGE) == 1)
        commit_view();
    CALL(K_IDLE, void, void)();
}
void gr_refresh(void) {
    if (!S->init || !S->footer || S->owner != SCREEN || !TX) {
        CALL(K_REFRESH, void, void)();
        return;
    }
    int change = S->was_multi != IS_MULTI || !S->loaded || !S->ready;
    if (S->open && IS_MULTI && !S->guard) drop_panel();
    if (S->ready && S->was_multi != IS_MULTI && GROUP && B(K_PAGE) == 1)
        CALL(K_RESTORE_FOCUS, void, void)();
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
    CALL(K_REFRESH, void, void)();
    if (!IS_MULTI && !S->open) attach_footer();
}

/* Encoder traversal is linear even at the ends of a recycled row window.
 * Always fall through to unmodified LVGL navigation on other screens. */
static int move(Obj group, int dir) {
    if (!TX || IS_MULTI || S->guard || !S->ready || !S->footer || !S->owner || S->owner != SCREEN ||
        group != GROUP || CALL(K_ACTIVE, Obj, Obj)(0) != SCREEN)
        return 0;
    Obj cur = CALL(K_FOCUSED, Obj, Obj)(group);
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
        if (S->panel && CALL(K_PARENT, Obj, Obj)(cur) == S->panel) {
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
    int n = count(S->mask) + FIRST - 1, r = -1;
    if ((cur == S->footer || cur == D->preset_key) && D->preset_key &&
        scroll_y() >= n * PITCH - 1) {
        if (dir > 0 || cur == D->preset_key) {
            focus(dir > 0 ? D->preset_key : S->footer);
            return 1;
        }
    }
    if (cur == S->footer || cur == D->preset_key)
        r = n + 1;
    else if (FIRST && cur == ROW(0))
        r = 0;
    else
        for (int j = FIRST; j <= 3; j++)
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
    if (n >= 0 && y > n * PITCH) y = n * PITCH;
    scroll_to(y);
    Obj next = r == n + 1 ? S->footer : r ? ROW(r - S->first) : ROW(0);
    focus(next);
    return 1;
}
__attribute__((naked)) static void native_next(Obj g __attribute__((unused))) {
    __asm__ volatile("push {r4,lr}\n mov r4,r0\n ldr r3,=" STR(K_NEXT_RESUME) "\n bx r3\n .ltorg");
}
__attribute__((naked)) static void native_prev(Obj g __attribute__((unused))) {
    __asm__ volatile("push {r4,lr}\n mov r4,r0\n ldr r3,=" STR(K_PREV_RESUME) "\n bx r3\n .ltorg");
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
    Obj (*find)(Obj, const int16_t *) = CALL(K_HIT, Obj, Obj, const int16_t *);
    Obj normal = find(top, pt);
    if (!normal || !S->open || !TX || IS_MULTI || !S->owner || SCREEN != S->owner) return normal;
    const int16_t *xy = (const int16_t *)((u8 *)normal + 0x14);
    if (xy[0] != 0 || xy[1] != -196 || xy[2] != 319 || xy[3] != 23) return normal;
    if (CALL(K_ACTIVE, Obj, Obj)(0) != SCREEN || !valid(S->panel) ||
        CALL(K_PARENT, Obj, Obj)(S->panel) != SCREEN)
        return normal;
    return find(SCREEN, pt);
}
