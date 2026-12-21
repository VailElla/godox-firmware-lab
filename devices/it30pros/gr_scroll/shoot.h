/* iT30Pro. The 12 bytes immediately after the existing four
 * telemetry bytes are cleared by the shared reset handler. No settings
 * write, serial handshake or I/O in a menu event. */
enum { ALL_SHOOT = 1, SINGLE_PIN = 2, FLASH_CCT = 4, TX_LINEAR = 8, RX_STANDARD = 16,
       LOW_POWER = 32, OVERDRIVE = 64 };
enum { OPTIONS_MASK = 127, MENU_TAG = 0x20, FLAGS_TAG = 0x49, LEGACY_TAG = 0x56 };
struct options {
    u8 flags, borrowed, brand, font_changed, last_visibility, meter_context;
    u16 archived;
};
#define PREF ((volatile struct options *)0x2001ff94u)
#define SHOE_MODE B(K_SHOE_MODE)
#define ROLE B(K_ROLE)
#define LEGACY (PREF->flags & SINGLE_PIN)
#define LED_FLASH (STANDALONE && (PREF->flags & FLASH_CCT))
#define FLASH_K(i) B(0x2001fdc0u + (i))
#define DIRECT_AVAILABLE (B(0x080a8000) != 0xff)
#define RX_BRAND B(K_BRAND)
#define LOW_AVAILABLE (B(K_MAX_LEVEL) == 101)
/* The OD build replaces MOV.W ip,#0xA9 at the checked A9 entry. */
#define OD_AVAILABLE ((H(K_SEND + 12) & 0xf800u) == 0xf000u && (H(K_SEND + 14) & 0xd000u) == 0x9000u)
#define LINEAR (DIRECT_AVAILABLE && (PREF->flags & TX_LINEAR))
#define OD_ALLOWED ((PREF->flags & OVERDRIVE) && OD_AVAILABLE)
_Static_assert(sizeof(*PREF) <= 12, "settings cross the cleared extension");
static unsigned clean_flags(unsigned v) {
    v &= OPTIONS_MASK;
    if (v & SINGLE_PIN) v &= ~ALL_SHOOT;
    return v;
}
static void restore_rx_brand(void) {
    if (PREF->borrowed && RX_BRAND == 1) RX_BRAND = PREF->brand;
    PREF->borrowed = 0;
}
static void clear_options(void) {
    restore_rx_brand();
    for (unsigned j = 0; j < sizeof(*PREF); ++j) B(0x2001ff94u + j) = 0;
}
/* Stock consumes only bit zero of the five enable bytes. V1 stored
 * sixteen group bits and V2 reused some of them for options. V3 keeps
 * the entire selector, with the seven options in the four unused high
 * bits plus three bits of the tag. CRC covers both mask and options. */
static u8 crc(unsigned bits, unsigned count) {
    u8 c = 0x63;
    while (count--) {
        unsigned mix = (c ^ bits) & 1;
        c = (c >> 1) ^ (mix ? 0x8c : 0);
        bits >>= 1;
    }
    return c;
}
static int decode_choices(const volatile u8 *p) {
    /* The last native byte holds the step and radio choices. Even with
     * every option set it cannot be FF. Do not accept a torn page. */
    if (p[79 - 41] == 0xff) return -1;
    unsigned word = 0, check = 0, tag = p[4] >> 1;
    unsigned flags = (tag & 7) << 4;
    for (unsigned i = 0; i < 4; ++i) {
        word |= ((p[i] >> 1) & 15) << (4 * i);
        check |= ((p[i] >> 5) & 3) << (2 * i);
        flags |= (p[i] >> 7) << i;
    }
    if ((tag & ~7u) == MENU_TAG) {
        if (crc(word | ((flags | 128) << 16), 24) != check) return -1;
    } else {
        if (crc(word, 16) != check) return -1;
        if (tag == LEGACY_TAG) flags = 0;
        else if (tag == FLAGS_TAG && !(word & ~(AVAILABLE | (31 << 10))) && (word >> 10)) {
            /* Earlier records with a saved protocol bit used the opposite polarity. */
            flags = (word >> 10) ^ TX_LINEAR;
            word &= AVAILABLE;
        } else return -1;
    }
    if (flags != clean_flags(flags)) return -1;
    PREF->flags = STANDALONE ? flags : flags & ~FLASH_CCT;
    PREF->archived = word & ~AVAILABLE;
    return word & AVAILABLE;
}

/* The stock group compare has already discarded packets
 * for other receivers. Match the V100 S policy: a global E5 is only a
 * preflash mask. A group's E5 can borrow the 8-unit scale until the next
 * ordinary B9/C0. No 8-unit interpretation leaks into a standard frame. */
__attribute__((used, noinline)) static unsigned rx_skip(unsigned wire, unsigned key, unsigned val) {
    if (key == 0xc0 && val == 1 && PREF->borrowed) {
        /* X3 sends this sync profile after the last HSS group energy. */
        PREF->brand = 1;
    } else if (key == 0xb9 || key == 0xc0) restore_rx_brand();
    unsigned my_wire = B(K_WIRE);
    if (ROLE == 4 && (my_wire < 10 || my_wire > 14) &&
        (key == 0xb9 || (key == 0xb1 && val == TTL))) return 1;
    if (key < 0xe0 || key > 0xe5) return 0;
    if (ROLE != 4 || (PREF->flags & RX_STANDARD)) return 1;
    if (wire == 0x50) return 0;
    if (key != 0xe5 || wire < 10 || wire > 14 || B(K_RX_SLOT) > 4) return 1;
    if (!PREF->borrowed) PREF->brand = RX_BRAND;
    PREF->borrowed = 1;
    return 0;
}
__attribute__((naked)) void gr_rx_policy(void) {
    __asm__ volatile(
        "push {r0-r2,lr}\n bl rx_skip\n cmp r0,#0\n pop.w {r0-r2,lr}\n"
        "bne 1f\n ldr r3,=" STR(GR_RX) "\n bx r3\n"
        "1: pop {r4,pc}\n .ltorg");
}

/* External groups never pass through the local head's TTL-to-M routine.
 * Capture only a checked B6's per-group meter value. For a standard-only
 * sender convert the native B9 scale; on Direct EV use the final E5. */
static void clear_tcm(void) {
    for (unsigned i = 0; i < 5; ++i) S->tcm[i] = S->staged[i] = 0;
}
static unsigned meter_context(void) {
    return (PREF->flags & TX_LINEAR) | !!B(K_HSS);
}
static void check_meter(void) {
    unsigned now = meter_context();
    if (now != PREF->meter_context) {
        clear_tcm();
        PREF->meter_context = now;
    }
}
static void stage_tcm(unsigned i, unsigned key, int value) {
    check_meter();
    int level;
    if (key == 0xe5) {
        level = ((192 - value) * 10 + 4) / 8;
    } else {
        if (LINEAR) return;
#if MOUNT_C
        level = ((192 - value) * 10 + 4) / 8;
#elif MOUNT_N
        int delta = B(K_HSS) ? ((value + 128) & 255) - 0x4b : value - 0x3b;
        level = (1200 - delta * 10 + 6) / 12;
#else
        int base = MOUNT_S ? 17 : MOUNT_O ? (B(K_SHOT) == 26 ? 9 : 10) :
                   MOUNT_F ? (B(K_HSS) ? 2 : 11) : (B(K_HSS) ? 5 : 10);
        level = 100 + base - value;
#endif
    }
    S->staged[i] = 1 + (level < 0 ? 0 : level > 130 ? 130 : level);
}

/* The camera's PA10 falling edge is already debounced by the legacy
 * arm of the native sync routine, including wake, busy and GPIO checks.
 * Select that arm only for a manual camera/commander, never for RX.
 * Do not fabricate a TTL exposure or convert unknown TTL power to M. */
static int manual_ready(void) {
    if (IS_MULTI || (!TX && (SHOE_MODE & 3) != MANUAL)) return 0;
    if (TX) {
        for (unsigned j = 0; j < 4; j++)
            if (MODE(j) == TTL) return 0;
        if (S->init)
            for (unsigned i = 0; i < 5; i++)
                if ((S->mask & BIT(i)) && S->mode[i] == TTL) return 0;
    }
    return 1;
}
static int contact_active(void) { return LEGACY && (TX || ROLE == 0); }
__attribute__((used, noinline)) static unsigned contact_gate(void) {
    if (!contact_active()) {
        /* Ignore the preflash edge. A cancelled preparation alone must
         * never replace the last exposure used by TCM. */
        unsigned signal = B(K_SIGNAL);
        if (TX && !IS_MULTI && B(K_TCM) && (B(K_SHOT) == 10 || B(K_SHOT) == 26)) {
            check_meter();
            int digital = !signal && B(K_READY) == 1;
            for (unsigned i = 0; i < 5; ++i) {
                if (digital && S->staged[i]) S->tcm[i] = S->staged[i];
                S->staged[i] = 0;
            }
        }
        return signal;
    }
    if (!manual_ready() || B(K_READY) != 1 || B(K_SHOT) || (B(0x20000079) & 0x80)) return 256;
    return 1;
}
__attribute__((naked)) void gr_contact(void) {
    /* EXTI10 has sampled the edge. Reproduce only the displaced
     * register loads and keep the stock wake, debounce and busy checks. */
    __asm__ volatile(
#if MOUNT_S || MOUNT_N || MOUNT_C
        "push {r0,r2,r3,lr}\n bl contact_gate\n mov r1,r0\n pop.w {r0,r2,r3,lr}\n"
        "cmp r1,#256\n beq 1f\n"
#if MOUNT_C
        "ldr r10,=0x200005a3\n"
#else
        "ldr r9,=" STR(K_BLOCKING) "\n"
#endif
#else
        "push {r0,r1,r3,lr}\n bl contact_gate\n mov r2,r0\n pop.w {r0,r1,r3,lr}\n"
        "cmp r2,#256\n beq 1f\n"
#if !MOUNT_O
        "ldr r10,=" STR(K_BLOCKING) "\n"
#endif
#endif
        "ldr r12,=" STR(K_EDGE_RESUME) "\n bx r12\n"
        "1: pop.w {r4-r12,pc}\n .ltorg");
}
/* Handle only complete, checksummed hot-shoe packets. Keep the
 * transport and upgrade path running. While using the single pin, a
 * second digital shot/TTL/Multi command must not arm another trigger. */
__attribute__((used, noinline)) static unsigned skip_packet(void) {
    unsigned op = B(K_PACKET);
    if (op == 0xb6 && TX)
        for (unsigned i = 0; i < 5; ++i) S->staged[i] = 0;
    return contact_active() && ((op >= 0xb0 && op <= 0xb7) || op == 0xb9);
}
__attribute__((naked)) void gr_camera(void) {
    __asm__ volatile(
        "push {r0-r2,lr}\n bl skip_packet\n cmp r0,#0\n pop.w {r0-r2,lr}\n"
        "bne 1f\n"
#if MOUNT_S || MOUNT_N
        "ldrb.w r0,[r9]\n"
#elif MOUNT_L
        "ldrb r0,[r6]\n ldr r7,=" STR(K_SYNC_TYPE) "\n"
#else
        "ldrb r0,[r5]\n"
#if MOUNT_C
        "and r1,r0,#0xf0\n"
#elif MOUNT_F
        "ldr r11,=" STR(K_SYNC_TYPE) "\n"
#else
        "ldr r8,=" STR(K_SYNC_TYPE) "\n"
#endif
#endif
        "ldr r12,=" STR(K_CAMERA_RESUME) "\n bx r12\n"
        "1: ldr r12,=" STR(K_CAMERA_DONE) "\n bx r12\n .ltorg");
}

/* Handle the B6 preparation message, never block the contact
 * edge with a batch of radio writes. The idle loop supplies parameters
 * in One-Shoot. Retain native metering, HSS and forced resynchronization. */
static unsigned idx(unsigned slot);
static void send(unsigned slot, unsigned key, unsigned value);
void gr_zoom(unsigned slot, unsigned key, unsigned val);
static int all_shoot(void) {
    return TX && (PREF->flags & (SINGLE_PIN | ALL_SHOOT)) == ALL_SHOOT;
}
static int refresh_shot(void) {
    if (B(K_FORCE_SYNC) == 1 || B(K_SHOT) == 0x1a || B(K_HSS) == 1) return 1;
    if (IS_MULTI) return 0;
    for (unsigned j = 0; j < 4; j++)
        if (MODE(j) == TTL) return 1;
    return 0;
}
#if MOUNT_S
void gr_shot_modes(void) {
    if (!all_shoot() && refresh_shot()) CALL(0x08020a34, void, void)();
}
#else
/* Keep the original conditional sync for One-Shoot. The other mounts
 * can skip it for certain camera IDs, so take the All-Shoot snapshot
 * at the common role check after the native gain copy. */
void gr_forced(void) {
    if (!all_shoot()) CALL(K_FULL_SYNC, void, void)();
}
__attribute__((naked)) void gr_shot_start(void) {
    __asm__ volatile(
        "push {r1-r3,lr}\n bl gr_shot_sync\n pop.w {r1-r3,lr}\n"
        "ldr r0,=" STR(K_ROLE) "\n ldrb r0,[r0]\n"
#if MOUNT_C || MOUNT_L
        "cmp r0,#3\n"
#endif
        "bx lr\n .ltorg");
}
#endif
void gr_shot_sync(void) {
#if MOUNT_S
    if (!TX || LEGACY || B(K_CAMERA_ID) == 2) return;
    if (!all_shoot()) {
        if (B(K_FORCE_SYNC) == 1) CALL(K_FULL_SYNC, void, void)();
        return;
    }
#else
    if (!all_shoot()) return;
#endif
    /* The generic full sync pairs even a metered B1=TTL with BC=FF.
     * In All-Shoot issue just the mode for TTL, letting B9 and E5 follow
     * from the camera. A deliberate OFF needs both a manual mode and FF. */
#if MOUNT_S
    /* The other five applications already send C0 before copying gains. */
    send(0x50, 0xc0, B(K_CAMERA_ID));
    CALL(K_DELAY, void, unsigned)(20);
#endif
    if (IS_MULTI) {
        send(0x50, 0xb1, 2);
        CALL(K_DELAY, void, unsigned)(20);
    }
    for (unsigned j = FIRST; j <= 3; ++j) {
        if (IS_MULTI) {
            send(j, 0xbd, ENABLE(j) ? B(K_MULTI) : 0xff);
        } else {
            if (S->init && idx(j) == EMPTY) break;
            unsigned mode = MODE(j);
            send(j, 0xb1, mode == TTL ? TTL : MANUAL);
            if (mode != TTL) {
                CALL(K_DELAY, void, unsigned)(200);
                send(j, 0xbc, mode == MANUAL ? POWER(j) : 0xff);
            }
        }
        CALL(K_DELAY, void, unsigned)(200);
    }
    gr_zoom(0x50, 0xb2, B(K_ZOOM));
    CALL(K_DELAY, void, unsigned)(200);
}
void gr_shot_power(unsigned group, unsigned key, unsigned level) {
    if ((refresh_shot() && !all_shoot()) || B(K_CAMERA_ID) != SHOE_ID) send(group, key, level);
}
void gr_shot_multi(unsigned group, unsigned key, unsigned level) {
#if MOUNT_F || MOUNT_O
    /* BD has already been sent for every native slot in the snapshot. */
    if (key == 0xbd && all_shoot()) return;
#endif
    if (all_shoot() || refresh_shot() || B(K_CAMERA_ID) != SHOE_ID) send(group, key, level);
}
