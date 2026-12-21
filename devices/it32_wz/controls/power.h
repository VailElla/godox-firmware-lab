/* Only the external M rows use the transmitter's extended coordinates. */
#define OFF 255u
#define BOOST 254u
#define MAX_VALUE 130u
#define MANUALS 0x20000b05u
#define MODES 0x20000afau
#define ROWS 0x200019f4u
#define PREVIOUS 0x20000e24u
#define RANGE 0x08041b00u
#define VALUE 0x08041b9cu
#define THIRD B(0x20000115u)
#define POWER_TITLE 0x0804ad50u
#define LABEL 0x0804adceu
#define SENSOR 0x20000e2cu
#define NEXT_MULTI "0x0801fe2d"

static unsigned cap(void) {return low()?MAX_VALUE:70;}
static int fits(unsigned v) {return v==BOOST?boost():v<=cap();}
static int external(unsigned row) {
    return MODE==3 && MOUNT<=1 && row>=MOUNT && row<4 && (B(MODES-1)&3)!=2;
}
void wz_guard(void) {
    S->hold=0;
    for (unsigned i=0;i<4;++i) {
        if (external(i) && B(MODES+i)==1 && !fits(B(MANUALS+i))) {
            B(MODES+i)=2;
            if (!S->hold) S->hold=i+1-MOUNT;
        }
    }
}
unsigned wz_change(unsigned dim,unsigned v,unsigned step,u32 lr,u32 r4) {
    u32 row;
    switch (lr-0x08000005u) {
    case 0x14a3a: case 0x14a58: case 0x1d964: case 0x1d982:
    case 0x24fcc: case 0x24fda: case 0x25010: case 0x25032:
        row=B(0x20000aeau);break;
    case 0x2e3e2: case 0x2e45e: row=r4;break;
    default: row=B(0x20000b17u);break;
    }
    if (!external(row))
        return FN(0x0802e6c8u,unsigned,unsigned,unsigned,unsigned)(dim,v,step);
    unsigned limit=cap();
    if (step!=1 && step!=3 && step!=10) return v;
    if (v==OFF) return OFF;
    if (v==BOOST) return dim?0:v;
    if (v>MAX_VALUE) return OFF;
    if (v>limit) return dim?v:limit;
    if (!dim && !v) return boost()?BOOST:0;
    if (dim && v==limit) return v;
    if (step==3) {
        do {
            v+=dim?1:-1;
        } while (v && v<limit && v%10 && v%10!=3 && v%10!=7);
    } else if (dim) {
        v+=step;
        if (v>limit) v=limit;
    } else v=step>v?0:v-step;
    return v;
}

/* Some call sites keep the bank pointer in r3 across this leaf. */
__attribute__((naked)) void wz_step(void) {
    __asm__ volatile(
    "push {r1,r2,r3,lr}\n push {r4,r5}\n mov r3,lr\n bl wz_change\n"
    "pop {r4,r5}\n pop {r1,r2,r3,pc}\n");
}

void wz_extended(u32 denominator,u32 numerator,u32 slash,u32 tenths,unsigned v) {
    unsigned unit=0,ev=0;
    if (v<=MAX_VALUE) {
        unsigned stop=(v+9)/10;
        unit=1u<<stop;
        ev=10*stop-v;
    } else if (v==BOOST) unit=1;
    B(SENSOR+4)=ev;
    *(volatile u16 *)(SENSOR+22)=unit;
    FN(LABEL,void,u32,const char *,unsigned)(denominator,"%d",unit);
    FN(POWER_TITLE,void,u32,const char *)(numerator,v==BOOST?"1.1":"1");
    FN(POWER_TITLE,void,u32,const char *)(slash,"/");
    FN(LABEL,void,u32,const char *,unsigned)(tenths,ev?"+0.%d":"",ev);
}

unsigned wz_external(u32 pointer) {return external(pointer-MANUALS);}

#define REMOTE \
    "push {r0-r3,r12,lr}\n mov r0,r8\n bl wz_external\n cmp r0,#0\n pop {r0-r3,r12,lr}\n"
__attribute__((naked)) void wz_clamp(void) {
    __asm__ volatile(REMOTE
        "bne 2f\n push {r1}\n ldr r1,=0x080a671c\n ldr r1,[r1]\n"
        "cmp r1,#0\n ite eq\n moveq r1,#70\n movne r1,#100\n"
        "cmp r0,r1\n bls 1f\n cmp r0,#255\n itt ne\n movne r0,r1\n strbne r0,[r8]\n"
        "1: pop {r1}\n2: ldr pc,=0x0802006b\n");
}
__attribute__((naked)) void wz_display(void) {
    __asm__ volatile(REMOTE
        "beq 1f\n push {r0,r1}\n mov r0,r4\n mov r1,r7\n mov r2,r5\n mov r3,r6\n"
        "bl wz_extended\n add sp,#8\n ldr pc,=0x080201e3\n"
        "1: ldr r1,=0x080a6728\n ldr r1,[r1]\n cbz r1,2f\n bx r1\n"
        "2: rsb r0,r0,#90\n ldr pc,=0x080200ad\n");
}
static int direct_row(unsigned i) {
    return external(i) && B(MODES+i)==1 && B(MANUALS+i)!=OFF;
}
static unsigned position(unsigned v) {
    unsigned z=cap();
    if (v==BOOST) return (THIRD?3*(z/10):z)+boost();
    if (v>z) return 0;
    return THIRD?(z-v)*3/10+(((z-v)*3%10>=5)?1:0):z-v;
}
static unsigned amount(unsigned pos) {
    unsigned n=cap(),last=THIRD?n/10*3:n;
    if (pos>last) return boost() && pos==last+1?BOOST:0;
    return THIRD?n-(pos*10+1)/3:n-pos;
}
static unsigned gauge(unsigned v) {
    return v==BOOST?cap()+1+boost():v>=cap()?1:cap()+1-v;
}
static void range(u32 obj,unsigned end) {
    if (obj) FN(RANGE,void,u32,int,int)(obj,0,end);
}

unsigned wz_repaint(unsigned i) {
    if (!direct_row(i)) return 0;
    u32 row=ROWS+28*i;
    u32 bar=W(row+104),slide=W(row+100);
    unsigned value=B(MANUALS+i);
    unsigned pos=position(value);
    range(bar,cap()+1+boost());
    if (bar) FN(VALUE,void,u32,int,int)(bar,gauge(value),0);
    range(slide,position(BOOST));
    B(PREVIOUS+i)=pos;
    return 1;
}
unsigned wz_action(unsigned pos,unsigned i) {
    if (!direct_row(i)) return 0;
    if (pos>position(BOOST)) return gauge(B(MANUALS+i));
    unsigned v=amount(pos);
    B(MANUALS+i)=v;
    u32 *row=(u32 *)(ROWS+28*i+84);
    range(row[5],cap()+1+boost());
    FN(0x08020044u,void,u32,u32,u32,u32,u32,u32,u32,u32)
        (row[0],row[1],row[2],row[3],row[4],row[5],row[6],MANUALS+i);
    return gauge(v);
}


__attribute__((naked)) void wz_range(void) {
    __asm__ volatile(
    "push {r0-r3,r12,lr}\n mov r0,r6\n bl wz_repaint\n cmp r0,#0\n pop {r0-r3,r12,lr}\n"
    "it ne\n ldrne pc,=0x080599d7\n ldrb r0,[r9,r6]\n ldr pc,=0x0805992b\n");
}
__attribute__((naked)) void wz_touch(void) {
    __asm__ volatile(
    "push {r0-r3,r12,lr}\n ldrb r1,[r8]\n bl wz_action\n cmp r0,#0\n"
    "it ne\n strne r0,[sp]\n pop {r0-r3,r12,lr}\n it ne\n ldrne pc,=0x08025bbf\n"
    "ldr r2,=0x2000010b\n movs r4,#7\n ldr pc,=0x080258f1\n");
}
/* The periodic validation loop also runs on each LCD refresh. Its
 * local row clamp and separate HSS restrictions remain in place. */
__attribute__((naked)) void wz_periodic(void) {
    __asm__ volatile(
        "push {r1,r2}\n ldr r1,=0x20000828\n ldrb r1,[r1]\n"
        "cmp r1,#3\n bne 1f\n ldr r1,=0x200000c9\n ldrb r1,[r1]\n"
        "cmp r0,r1\n blo 1f\n cmp r0,#4\n bhs 1f\n"
        "cmp r12,#130\n bls 2f\n cmp r12,#254\n beq 2f\n"
        "movs r1,#255\n strb r1,[r5,r0]\n b 2f\n"
        "1: strb lr,[r5,r0]\n2: pop {r1,r2}\n ldr pc,=" NEXT_MULTI "\n");
}

/* Do not translate ordinary 1/1 through the local head's latched OD bit. */
#define PREPARE(name,slot,next) \
__attribute__((naked)) void wz_##name(void) { \
    __asm__ volatile( \
        "cmp r1,#188\n beq 1f\n ldr r12,=" slot "\n ldr r12,[r12]\n" \
        "cmp r12,#0\n it ne\n bxne r12\n" \
        "1: mov r12,#169\n ldr pc,=" next "\n"); \
}
PREPARE(encode,"0x080a672c","0x08022e55")
PREPARE(again,"0x080a6730","0x08022e95")

void wz_packet(void) {
    volatile u8 *frame=(volatile u8 *)0x20000863u;
    if (frame[0]!=0xa9 || frame[2]!=0xbc || frame[3]==OFF) return;
    if (!fits(frame[3])) {
        S->hold=frame[1]>=10 && frame[1]<14 ? frame[1]-9:5;
        frame[3]=OFF;
    }
}
#define FILTER "push {r0-r3,r12,lr}\n bl wz_packet\n pop {r0-r3,r12,lr}\n"
__attribute__((naked)) void wz_send(void) {
    __asm__ volatile(FILTER "push {r4,r5,r6,lr}\n bl 0x080224dc\n ldr pc,=0x08030d13\n");
}
__attribute__((naked)) void wz_repeat(void) {
    __asm__ volatile(FILTER "push {r4,r5,r6,lr}\n movs r0,#140\n ldr pc,=0x08030d85\n");
}
unsigned wz_limit(unsigned v) {
    if (v==BOOST) return P->od?BOOST:0;
    if (v>MAX_VALUE) return OFF;
    unsigned limit=P->low?100:70;
    return v>limit?limit:v;
}
__attribute__((naked)) void wz_take(void) {
    __asm__ volatile(
        "push {r0-r3,r12,lr}\n mov r0,r2\n bl wz_limit\n str r0,[sp,#8]\n"
        "pop {r0-r3,r12,lr}\n ldr r12,=0x080a6724\n ldr r12,[r12]\n"
        "cmp r12,#0\n it ne\n bxne r12\n"
        "strb r2,[r1,r0]\n ldrb r3,[r3]\n ldr pc,=0x08026e43\n");
}
