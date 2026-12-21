
/* The group command has already had its exposure compensation applied.
 * B9 follows the mount's legacy scale. E5 is the final linear level.
 * Never infer a physical output from either. */
#define TX_LINEAR (B(0x1000fe88) & 2u)
#define SHOT B(K_SHOT)
static unsigned context(void) {
    return (SHOT == 26 ? 1 : 0) | TX_LINEAR;
}
static void forget_meter(void) {
    S->armed = S->collect = 0;
    for (unsigned i = 0; i < 5; i++)
        S->stage[i] = S->sample[i] = 0;
}
static int main_level(int val) {
    if (TX_LINEAR || MOUNT_C)
        return ((192 - val) * 10 + 4) / 8;
    if (MOUNT_N) {
        int delta = SHOT == 26 ? ((val + 128) & 255) - 0x4b : val - 0x3b;
        return (1200 - delta * 10 + 6) / 12;
    }
    int zero = MOUNT_S ? 17 : MOUNT_O ? (SHOT == 26 ? 9 : 10) : (SHOT == 26 ? 2 : 11);
    return 100 + zero - val;
}
static void measure_frame(unsigned wire, unsigned cmd, unsigned val) {
    if (!(S->policy & TCM))
        return;
    if (wire == 0x50) {
        if (cmd == 0xb3) {
            /* Only B6's accepted exposure path opens a new collection. */
            forget_meter();
            S->collect = 1;
            S->since = W(K_CLOCK);
        } else if (cmd == 0xb4) {
            S->armed = val == 2 && S->collect && (SHOT == 10 || SHOT == 26);
            S->collect = 0;
        }
        return;
    }
    if (!S->collect || wire < 10 || wire >= 10 + NATIVE_COUNT || (SHOT != 10 && SHOT != 26))
        return;
    unsigned i = wire - 10;
    if (metered(i) && cmd == (TX_LINEAR ? 0xe5u : 0xb9u)) {
        S->stage[i] = 1 + limit(main_level(val), 0, 130);
        S->sample_fec[i] = *compensation(i);
        S->source[i] = context();
    }
}
/* Entered after the RC9 09/19 selection, ready check and transmit gates.
 * Hand the real short frame to the unmodified driver first. */
__attribute__((used, noinline)) static void completed(unsigned trigger) {
    if (trigger != 0x19 || !S->armed)
        return;
    S->armed = 0;
    if (!TX || MULTI || (SHOT != 10 && SHOT != 26) || !(S->policy & TCM) ||
        S->identity != identity() || W(K_CLOCK) - S->since > 250) {
        forget_meter();
        return;
    }
    for (unsigned i = 0; i < NATIVE_COUNT; i++) {
        if (metered(i) && S->sample_fec[i] == *compensation(i) && S->source[i] == context())
            S->sample[i] = S->stage[i];
        if (S->sample[i] && S->warning == i + 1) S->warning = 0;
        S->stage[i] = 0;
    }
}
__attribute__((naked)) void gr_main(void) {
    __asm__ volatile("push {r4,lr}\n mov r4,r0\n ldr r12,=" STR(K_SHORT_SEND) "+1\n blx r12\n"
                     "push {r0,r1}\n mov r0,r4\n bl completed\n pop {r0,r1}\n pop {r4,pc}\n .ltorg");
}
static unsigned consume(unsigned i) {
    if (i >= NATIVE_COUNT)
        return 0;
    unsigned sample = S->sample[i];
    S->sample[i] = S->stage[i] = 0;
    return (S->policy & TCM) && S->identity == identity() && S->sample_fec[i] == *compensation(i) &&
           (S->source[i] & 2) == TX_LINEAR && (!(SHOT == 10 || SHOT == 26) || S->source[i] == context())
               ? sample : 0;
}
