/* iT30Pro S V1.07. The 12 bytes immediately after the existing four
 * telemetry bytes are cleared by the shared reset handler. No settings
 * write, serial handshake or I/O in a menu event. */
enum { ALL_SHOOT = 1, SINGLE_PIN = 2, FLASH_CCT = 4, TX_STANDARD = 8, RX_STANDARD = 16 };
enum { OPTIONS_MASK = 31, FLAGS_TAG = 0x49, LEGACY_TAG = 0x56 };
struct options {
    u8 flags, borrowed, brand, font_changed, last_visibility;
};
#define PREF ((volatile struct options *)0x2001ff94u)
#define SHOE_MODE B(0x20000580)
#define ROLE B(0x200003d8)
#define LEGACY (PREF->flags & SINGLE_PIN)
#define LED_FLASH (PREF->flags & FLASH_CCT)
#define FLASH_K(i) B(0x2001fdc0u + (i))
#define DIRECT_AVAILABLE (B(0x080a8000) != 0xff)
#define RX_BRAND B(0x20000609)
_Static_assert(sizeof(*PREF) <= 12, "settings cross the cleared extension");
static unsigned clean_flags(unsigned v) {
    v &= OPTIONS_MASK;
    if (v & SINGLE_PIN) v &= ~ALL_SHOOT;
    if (!DIRECT_AVAILABLE) v &= ~TX_STANDARD;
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
/* Preserve all five low enable bits. V1 used 16 group bits. Only nine
 * are selectable now. Store flags in five unselectable positions of a
 * separately tagged record and continue protecting the entire word by
 * the existing CRC-8. V1 must never turn on Legacy or group shooting. */
static unsigned pack_choices(u16 mask) {
    unsigned flags = clean_flags(PREF->flags);
    return flags ? (mask & AVAILABLE) | (flags << 10) : mask;
}
static unsigned load_choices(unsigned tag, unsigned word, int good) {
    clear_options();
    if (good && tag == LEGACY_TAG) return word & AVAILABLE;
    if (good && tag == FLAGS_TAG && !(word & ~(AVAILABLE | (OPTIONS_MASK << 10)))) {
        unsigned flags = word >> 10;
        if ((flags & (SINGLE_PIN | ALL_SHOOT)) == (SINGLE_PIN | ALL_SHOOT)) return ABC;
        PREF->flags = clean_flags(flags);
        return word & AVAILABLE;
    }
    return ABC;
}

/* The stock group compare at 0x0801b710 has already discarded packets
 * for other receivers. Match the V100 S policy: a global E5 is only a
 * preflash mask. A group's E5 can borrow the 8-unit scale until the next
 * ordinary B9/C0. No 8-unit interpretation leaks into a standard frame. */
__attribute__((used, noinline)) static unsigned rx_skip(unsigned wire, unsigned key, unsigned val) {
    if (key == 0xb9 || key == 0xc0) restore_rx_brand();
    unsigned my_wire = B(0x200003da);
    if (ROLE == 4 && (my_wire < 10 || my_wire > 14) &&
        (key == 0xb9 || (key == 0xb1 && val == TTL))) return 1;
    if (key < 0xe0 || key > 0xe5) return 0;
    if (ROLE != 4 || (PREF->flags & RX_STANDARD)) return 1;
    if (wire == 0x50) return 0;
    if (key != 0xe5 || wire < 10 || wire > 14 || B(0x200005c1) > 4) return 1;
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
    if (!contact_active()) return B(0x200004b6);
    if (!manual_ready() || B(0x200005ca) != 1 || B(0x200005d0) || (B(0x20000079) & 0x80)) return 256;
    return 1;
}
__attribute__((naked)) void gr_contact(void) {
    /* Inside EXTI10 after the stock low-edge test. Preserve r0, r2,
     * r3 and the caller's LR. Resume with the exact displaced r9 load. */
    __asm__ volatile(
        "push {r0,r2,r3,lr}\n bl contact_gate\n mov r1,r0\n pop.w {r0,r2,r3,lr}\n"
        "cmp r1,#256\n beq 1f\n ldr r9,=0x200005f8\n ldr r12,=0x08010641\n bx r12\n"
        "1: pop.w {r4-r12,pc}\n .ltorg");
}
/* Handle only complete, checksummed hot-shoe packets. Keep the MI
 * transport and upgrade path running. While using the single pin, a
 * second digital shot/TTL/Multi command must not arm another trigger. */
__attribute__((used, noinline)) static unsigned skip_packet(void) {
    unsigned op = B(0x20000e2c);
    return contact_active() && ((op >= 0xb0 && op <= 0xb7) || op == 0xb9);
}
__attribute__((naked)) void gr_camera(void) {
    __asm__ volatile(
        "push {r0-r2,lr}\n bl skip_packet\n cmp r0,#0\n pop.w {r0-r2,lr}\n"
        "bne 1f\n ldrb.w r0,[r9]\n ldr r12,=0x0801d1e7\n bx r12\n"
        "1: ldr r12,=0x0801d0d3\n bx r12\n .ltorg");
}

/* Handle the Sony B6 preparation message, never block the contact
 * edge with a batch of radio writes. The idle loop supplies parameters
 * in One-Shoot. Retain native metering, HSS and forced resynchronization. */
static unsigned idx(unsigned slot);
static void send(unsigned slot, unsigned key, unsigned value);
void gr_zoom(unsigned slot, unsigned key, unsigned val);
static int all_shoot(void) {
    return TX && (PREF->flags & (SINGLE_PIN | ALL_SHOOT)) == ALL_SHOOT;
}
static int refresh_shot(void) {
    if (B(0x200004b5) == 1 || B(0x200005d0) == 0x1a || B(0x20000e2d) == 1) return 1;
    if (IS_MULTI) return 0;
    for (unsigned j = 0; j < 4; j++)
        if (MODE(j) == TTL) return 1;
    return 0;
}
void gr_shot_modes(void) {
    if (!all_shoot() && refresh_shot()) CALL(0x08020a34, void, void)();
}
void gr_shot_sync(void) {
    if (!TX || LEGACY || B(0x200004ba) == 2) return;
    if (!all_shoot()) {
        if (B(0x200004b5) == 1) CALL(0x08010efc, void, void)();
        return;
    }
    /* The generic full sync pairs even a metered B1=TTL with BC=FF.
     * In All-Shoot issue just the mode for TTL, letting B9 and E5 follow
     * from the camera. A deliberate OFF needs both a manual mode and FF. */
    send(0x50, 0xc0, B(0x200004ba));
    CALL(0x08028048, void, unsigned)(20);
    if (IS_MULTI) {
        send(0x50, 0xb1, 2);
        CALL(0x08028048, void, unsigned)(20);
    }
    for (unsigned j = 1; j <= 3; ++j) {
        if (IS_MULTI) {
            send(j, 0xbd, ENABLE(j) ? B(0x20000598) : 0xff);
        } else {
            if (S->init && idx(j) == EMPTY) break;
            unsigned mode = MODE(j);
            send(j, 0xb1, mode == TTL ? TTL : MANUAL);
            if (mode != TTL) {
                CALL(0x08028048, void, unsigned)(200);
                send(j, 0xbc, mode == MANUAL ? POWER(j) : 0xff);
            }
        }
        CALL(0x08028048, void, unsigned)(200);
    }
    gr_zoom(0x50, 0xb2, B(0x200004bb));
    CALL(0x08028048, void, unsigned)(200);
}
void gr_shot_power(unsigned group, unsigned key, unsigned level) {
    if ((refresh_shot() && !all_shoot()) || B(0x200004ba) != 3) send(group, key, level);
}
void gr_shot_multi(unsigned group, unsigned key, unsigned level) {
    if (all_shoot() || refresh_shot() || B(0x200004ba) != 3) send(group, key, level);
}
