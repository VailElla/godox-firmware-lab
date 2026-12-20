/* N, F and O have native A-D rows. Keep their packet and transmit loops
 * intact. Request a spare reading only for E. F/O use the same camera
 * reading for all external lamps, N supplies a reading per requested slot.
 * C has five native groups, with no local row and no need for these hooks. */
__attribute__((used, noinline)) static void request_metering(u8 *packet) {
    S->routes = 0;
    if (!sender() || !metered(4) || (packet[2] & 15) > 1)
        return;
    unsigned slot = 1;
    for (unsigned pass = 0; pass < 2; pass++) {
        for (unsigned i = 0; i < 4; i++) {
            if (!metered(i) && (pass || *mode(i) == OFF)) {
                slot = i;
                packet[15 + 2 * i] = TTL;
                packet[16 + 2 * i] = FN(K_FMT_FEC, u8, unsigned)(*compensation(4));
                packet[9] |= BIT(i + 1);
                goto assigned;
            }
        }
    }
assigned:
    packet[2] &= 0xf0;
    S->routes = slot + 1;
}
__attribute__((naked)) void gr_shoe(void) {
    __asm__ volatile("adds r0,r3,#1\n uxtb r3,r0\n cmp r3,#5\n bne 1f\n"
                     "push {r0-r3,r12,lr}\n mov r0,r8\n bl request_metering\n pop {r0-r3,r12,lr}\n"
                     "1: ldr pc,=" STR(K_SHOE_RESUME) "\n .ltorg");
}
static int e_ready(void) {
    return sender() && metered(4) && S->routes && S->routes <= 4;
}
#if MOUNT_N
/* N uses a targeted B4 command for the camera's chosen preflash slot.
 * The physical address of a manual or disabled donor must stay silent. */
void gr_preflash(unsigned group, unsigned cmd, unsigned value) {
    if (e_ready() && group == S->routes) {
        if (metered(group - 1)) {
            FN(K_SEND, void, unsigned, unsigned, unsigned)(group, cmd, value);
            FN(K_DELAY, void, unsigned)(200);
        }
        group = 5;
    }
    FN(K_SEND, void, unsigned, unsigned, unsigned)(group, cmd, value);
}
#else
__attribute__((used, noinline)) static void extra_preflash(void) {
    if (e_ready()) {
        FN(K_SEND, void, unsigned, unsigned, unsigned)(5, 0xb1, 0);
        FN(K_DELAY, void, unsigned)(20);
    }
}
__attribute__((naked)) void gr_preflash(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl extra_preflash\n pop {r0-r3,r12,lr}\n"
                     "ldrb.w r0,[r8]\n ldr pc,=" STR(K_PREFLASH_RESUME) "\n .ltorg");
}
#endif
__attribute__((used, noinline)) static void extra_exposure(void) {
    if (!e_ready() || B(K_SHOE + 10) != SHOE_ID)
        return;
    unsigned raw = B(K_METER + S->routes);
#if MOUNT_N
    unsigned fn = B(K_CORRECTION_MODE) ? K_HSS_CORRECT : 0x08008790;
    unsigned corrected = FN(fn, u8, unsigned, unsigned)(raw, *compensation(4));
#else
    unsigned fn = B(K_CORRECTION_MODE) ? K_HIGH_METER : K_GROUP_METER;
    unsigned corrected = FN(fn, unsigned, unsigned, unsigned)(raw, *compensation(4));
#endif
    FN(K_B9, void, unsigned, unsigned, unsigned)(5, 0xb9, corrected);
    FN(K_DELAY, void, unsigned)(200);
}
__attribute__((naked)) void gr_exposure(void) {
    __asm__ volatile("push {r0-r3,r12,lr}\n bl extra_exposure\n pop {r0-r3,r12,lr}\n"
#if MOUNT_N
                     "ldrb.w r0,[r10]\n"
#else
                     "ldrb.w r0,[r8]\n"
#endif
                     "ldr pc,=" STR(K_EXPOSURE_RESUME) "\n .ltorg");
}
