/* WZ stores its FEC in signed sixths. E6 carries a display-only index.
 * The foreground coalesces dial updates. No extra frame is inserted in
 * the pre-flash / main-flash burst. */
typedef struct {
    u32 owner,published;
    u8 active,value,local,pending;
    u32 source,last,changed[4];
    u8 seen[4],pending_tx[4],row;
} Echo;
#define E ((volatile Echo *)0x2001fd20u)
#define ADDRESS W(0x20000828u)
#define LOCAL B(0x20000b2cu)
#define IN_TTL (!(B(0x20000af9u)&3))
#define VIEW B(0x20000be4u)
#define TICK W(0x20001110u)
_Static_assert(sizeof(State)<=32 && sizeof(Echo)<=96,"WZ state overflow");
void wz_clear(void) {clear((void *)S,128);}
__attribute__((naked)) void wz_start(void) {
    __asm__ volatile(
    "push {r0-r3,r12,lr}\n bl wz_clear\n pop {r0-r3,r12,lr}\n"
    "push {r4-r11,lr}\n ldr pc,=0x08023a3d\n");
}

unsigned wz_load(unsigned v,unsigned row) {
    if (v<=70) return v;
    if (external(row)) {
        if (!fits(v) && B(MODES+row)==1) {
            B(MODES+row)=2;
            if (!S->hold) S->hold=row+1-MOUNT;
        }
        return v<=MAX_VALUE || v==BOOST?v:OFF;
    }
    if (v>MAX_VALUE) return v==BOOST?0:OFF;
    return P->low?(v>100?100:v):70;
}
__attribute__((naked)) void wz_restore(void) {
    __asm__ volatile(
        "push {r0-r3,r12,lr}\n mov r0,r1\n mov r1,r4\n bl wz_load\n str r0,[sp,#4]\n"
        "pop {r0-r3,r12,lr}\n strb r1,[lr,r4]\n ldr pc,=0x08023be1\n");
}
void wz_echo(unsigned group,unsigned key,unsigned value,unsigned selected) {
    if (key==0xb1) {
        if (value) E->pending=E->active=0;
        return;
    }
    if (group!=selected || group<10 || group>13 || value<0xa0 || value>0xb2 ||
        MODE!=4 || !follow() || !IN_TTL) return;
    E->published=ADDRESS;
    E->pending=(value-0xa0)+1;
}
static void receive_echo(void) {
    if (VIEW!=2 || MODE!=4 || !IN_TTL) {
        E->pending=E->active=0;
        return;
    }
    unsigned irq;
    __asm__ volatile("mrs %0,primask\n cpsid i":"=r"(irq)::"memory");
    unsigned pending=E->pending;
    E->pending=0;
    unsigned before=E->active;
    unsigned old=E->value;
    if (pending && pending<=19 && follow() && E->published==ADDRESS) {
        E->owner=ADDRESS;
        E->value=2*(10-(int)pending);
        E->local=LOCAL;
        E->active=1;
    } else if (!follow() || E->owner!=ADDRESS || E->local!=LOCAL) E->active=0;
    __asm__ volatile("msr primask,%0"::"r"(irq):"memory");
    if ((before!=E->active || old!=E->value) && W(0x20000cc0u))
        FN(0x080260c8u,void,void)();
}

static int busy(void) {
    return B(0x2000009du) || B(0x200000a4u) || B(0x200000a5u) ||
           B(0x20000a05u) || B(0x20000b70u) || B(0x20000b73u) ||
           B(0x20000b86u) || B(0x20000112u) || B(0x20000ab7u) ||
           B(0x20000b4au) || S->view;
}
static void send_echo(void) {
    if (!linear() || VIEW!=1 || MODE!=3 || MOUNT>1 || (B(MODES-1)&3)==2) {
        E->source=0;
        return;
    }
    u32 now=TICK;
    u32 source=ADDRESS ^ ((u32)MOUNT<<23) ^ ((u32)B(0x200000bcu)<<16);
    unsigned first=source!=E->source;
    E->source=source;
    unsigned count=B(0x200000cfu);
    if (count>4u-MOUNT) count=4u-MOUNT;
    for (unsigned i=0;i<4;i++) {
        unsigned row=i+MOUNT;
        int v=i<count && !B(MODES+row)?(int8_t)B(0x20000b26u+row):99;
        if (v< -18 || v>18 || v%2) v=99;
        if (first || v!=(int8_t)E->seen[i]) {
            E->seen[i]=(u8)v;
            E->pending_tx[i]=first || v==99?0:4;
            E->changed[i]=now;
        }
    }
    if (first || now-E->last<5 || busy()) return;
    for (unsigned n=0;n<count;n++) {
        unsigned i=(E->row+n)%count;
        unsigned state=E->pending_tx[i];
        if (!state) continue;
        unsigned age=now-E->changed[i];
        if (age>=1501) {E->pending_tx[i]=0;continue;}
        if (age<(state>2?25:65)) continue;
        int v=(int8_t)E->seen[i];
        unsigned key=state%2?0xe6:0xb1;
        unsigned val=state%2?0xa9-v/2:0;
        FN(0x08022e44u,void,unsigned,unsigned,unsigned)(i+MOUNT,key,val);
        E->pending_tx[i]--;
        E->row=(i+1)%count;
        E->last=now;
        break;
    }
}
void wz_service(void) {
    FN(0x0801fef0u,void,void)();
    receive_echo();
    send_echo();
}

__attribute__((naked)) void wz_visibility(void) {
    __asm__ volatile(
        "ldr r0,=0x2001fd28\n ldrb r0,[r0]\n cbz r0,1f\n ldr pc,=0x0802628f\n"
        "1: ldr r0,=0x20000a23\n ldrb r0,[r0]\n ldr pc,=0x08026237\n");
}
__attribute__((naked)) void wz_number(void) {
    __asm__ volatile(
        "ldr r0,=0x2001fd28\n ldrb r1,[r0]\n cbz r1,1f\n adds r5,r0,#1\n ldr pc,=0x08030383\n"
        "1: ldr r0,=0x20000a23\n ldrb r0,[r0]\n ldr pc,=0x08030353\n");
}
__attribute__((naked)) void wz_slider(void) {
    __asm__ volatile(
        "ldr r0,=0x2001fd28\n ldrb r1,[r0]\n cmp r1,#0\n"
        "ite eq\n ldreq r0,=0x20000b2c\n addne r0,#1\n"
        "ldr r5,[r11,#24]\n ldr pc,=0x080596ed\n");
}
__attribute__((naked)) void wz_watch(void) {
    __asm__ volatile(
        "ldr r1,=0x2001fd28\n ldrb r2,[r1]\n cmp r2,#0\n"
        "ite eq\n ldreq r1,=0x20000b2c\n addne r1,#1\n"
        "ldrb r2,[r7,#26]\n ldr pc,=0x08054653\n");
}
