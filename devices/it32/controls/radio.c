#include "controls.h"
#if R_MODEL
#define SEND "0x0808c465"
#define AGAIN "0x08030bb5"
#define RECEIVE "0x08026db3"
#else
#define SEND "0x080ab15d"
#define AGAIN "0x08030bc1"
#define RECEIVE "0x08026daf"
#endif

void it_packet(void) {
    volatile u8 *frame=(volatile u8 *)0x20000863u;
    if (frame[0]!=0xa9 || frame[2]!=0xbc || frame[3]==OFF) return;
    if (!fits(frame[3])) {
        HOLD=(frame[1]<16?(frame[1]+6)%16+1:17);
        frame[3]=OFF;
    }
}
#define FILTER "push {r0-r3,r12,lr}\n bl it_packet\n pop {r0-r3,r12,lr}\n"
__attribute__((naked)) void it_send(void) {
    __asm__ volatile(FILTER "ldr pc,=" SEND "\n");
}
__attribute__((naked)) void it_repeat(void) {
    __asm__ volatile(FILTER "push {r4,r5,r6,lr}\n movs r0,#140\n ldr pc,=" AGAIN "\n");
}
__attribute__((naked)) void it_receive(void) {
    /* Only reached after the native dispatcher selected a BC update
     * for its own group. OD saturates at normal full on these heads.
     * Preserve FF. Unknown values do not become a usable setting. */
    __asm__ volatile(
    "cmp r2,#100\n bls 1f\n cmp r2,#130\n bhi 2f\n movs r2,#100\n b 1f\n"
    "2: cmp r2,#254\n ite eq\n moveq r2,#0\n movne r2,#255\n"
    "1: strb r2,[r1,r0]\n ldrb r3,[r3]\n ldr pc,=" RECEIVE "\n");
}

/* The older extension record uses seven bits. Newer records have a full
 * byte per power value and a separate enabled mask. Only change V2. */
#if R_MODEL
#define RESTORE "0x080a1601"
#define FAIL "0x080a1651"
#else
#define RESTORE "0x0809f2f5"
#define FAIL "0x0809f345"
#endif
__attribute__((naked)) void it_v2(void) {
    __asm__ volatile(
        "cmp r2,#254\n it ne\n cmpne r2,#130\n bhi 1f\n"
        "ldr pc,=" RESTORE "\n1: ldr pc,=" FAIL "\n");
}

void it_begin(void) {
    HOLD=0;
    W(POWER+16)=0;
    for (unsigned i=0;i<6;++i) {
        unsigned v=B(MANUALS+i);
        if (v<=100) continue;
        if (MODE==3 && i>=MOUNT && i<MOUNT+4u) {
            if (v>MAX_VALUE && v!=BOOST) {
                B(MANUALS+i)=OFF;
                B(MODES+i)=2;
            }
        } else {
            B(MANUALS+i)=v==BOOST?0:v>MAX_VALUE?OFF:100;
        }
    }
    it_guard();
}
__attribute__((naked)) void it_boot(void) {
    __asm__ volatile(
        "push {r0-r3,r12,lr}\n bl it_begin\n pop {r0-r3,r12,lr}\n"
        "ldr pc,=0x0809f1f1\n");
}

#if R_MODEL
/* E6 describes the sender's FEC, never the light's exposure target.
 * The ISR publishes a display value with the complete receive address.
 * Only the foreground may ask the existing receiver widgets to redraw. */
typedef struct {
    u32 owner,published;
    u8 active,value,local,pending;
} Echo;
#define E ((volatile Echo *)(POWER+8))
#define ADDRESS W(0x20000828u)
#define LOCAL B(0x20000b2eu)
#define AUTO (!(B(0x1000fc00u)&1))
#define IN_TTL (!(B(0x20000afbu)&3))

void it_echo(unsigned group,unsigned key,unsigned value,unsigned selected) {
    if (key==0xb1) {
        if (value) E->pending=E->active=0;
        return;
    }
    if (group!=selected || group<10 || group>13 || value<0xa0 || value>0xb2 ||
        MODE!=4 || !AUTO || !IN_TTL) return;
    E->published=ADDRESS;
    E->pending=(value-0xa0)+1;
}
__attribute__((naked)) void it_dispatch(void) {
    __asm__ volatile(
        "cmp r1,#0xe6\n beq 1f\n cmp r1,#0xb1\n bne 2f\n"
        "1: push {r0-r3,r12,lr}\n bl it_echo\n pop {r0-r3,r12,lr}\n"
        "cmp r1,#0xe6\n it eq\n ldreq pc,=0x08026f09\n"
        "2: ldr pc,=0x0809c2e1\n");
}
void it_service(void) {
    FN(0x080a39d2u,void,void)();
    if (B(0x20000be7u)!=2 || MODE!=4 || !IN_TTL) {
        E->pending=E->active=0;
        return;
    }
    if (B(0x20000be2u)) return;
    unsigned irq;
    __asm__ volatile("mrs %0,primask\n cpsid i":"=r"(irq)::"memory");
    unsigned pending=E->pending;
    E->pending=0;
    unsigned before=E->active;
    unsigned old=E->value;
    if (pending && pending<=19 && AUTO && E->published==ADDRESS) {
        E->owner=ADDRESS;
        E->value=2*(10-(int)pending);
        E->local=LOCAL;
        E->active=1;
    } else if (!AUTO || E->owner!=ADDRESS || E->local!=LOCAL) E->active=0;
    __asm__ volatile("msr primask,%0"::"r"(irq):"memory");
    if ((before!=E->active || old!=E->value) && W(0x20000cb8u))
        FN(0x08026038u,void,void)();
}
__attribute__((naked)) void it_visibility(void) {
    __asm__ volatile(
        "ldr r0,=0x2001fd90\n ldrb r0,[r0]\n cbz r0,1f\n ldr pc,=0x080261ff\n"
        "1: ldr r0,=0x20000a23\n ldrb r0,[r0]\n ldr pc,=0x080261a7\n");
}
__attribute__((naked)) void it_number(void) {
    __asm__ volatile(
        "ldr r0,=0x2001fd90\n ldrb r1,[r0]\n cbz r1,1f\n adds r5,r0,#1\n ldr pc,=0x0803011f\n"
        "1: ldr r0,=0x20000a23\n ldrb r0,[r0]\n ldr pc,=0x080300ef\n");
}
__attribute__((naked)) void it_slider(void) {
    __asm__ volatile(
        "ldr r0,=0x2001fd90\n ldrb r1,[r0]\n cmp r1,#0\n"
        "ite eq\n ldreq r0,=0x20000b2e\n addne r0,#1\n"
        "ldr r5,[r11,#24]\n ldr pc,=0x0805947d\n");
}
#endif
