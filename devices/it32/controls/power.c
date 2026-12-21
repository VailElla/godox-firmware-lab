/* The body, Multi and RX must continue to use their own timing paths. */
#include "controls.h"
#if R_MODEL
#define OLD_STEP 0x0809c268u
#define START_DISPLAY "0x0809c22d"
#define END_DISPLAY "0x080201cf"
#define TITLE 0x0804ab14u
#define LABEL 0x0804ab92u
#define STEPS "0x080a9fb0"
#define SENSOR 0x20000e24u
#else
#define OLD_STEP 0x0809c500u
#define START_DISPLAY "0x0809e741"
#define END_DISPLAY "0x080201af"
#define TITLE 0x0804ab8cu
#define LABEL 0x0804ac0au
#define STEPS "0x080abb38"
#define SENSOR 0x20000e28u
#endif

void it_guard(void) {
    if (MODE!=3 || MOUNT>1) return;
    HOLD=0;
    for (unsigned i=0;i<16;++i) {
        unsigned m=i<4?MODES+MOUNT+i:EXTRA+2*(i-4);
        unsigned v=B(i<4?MANUALS+MOUNT+i:m+1);
        if (B(m)==1 && !fits(v)) {
            B(m)=2;
            if (!HOLD) HOLD=i+1;
        }
    }
}

static int remote(u32 site,u32 r4,u32 r5) {
    if (MODE!=3 || MOUNT>1 || (B(MODES-1)&3)==2) return 0;
    unsigned row;
    switch (site) {
#if R_MODEL
    case 0x1499a: case 0x149b8: case 0x1d902: case 0x1d920:
    case 0x24f3c: case 0x24f4a: case 0x24f80: case 0x24fa2:
        row=B(0x20000aecu);break;
    case 0x14aa8: case 0x14ac0: case 0x14bac: case 0x14bd0:
    case 0x1db0a: case 0x1db2a: case 0x26e70: case 0x26e8e:
    case 0x2a83c: case 0x2a84a: case 0x2a8ba: case 0x2a8c8:
    case 0x2cdb4: case 0x2cdc2: case 0x2ce32: case 0x2ce40:
        row=B(0x20000b19u);break;
    case 0x2e1fe: case 0x2e27a:row=r4;break;
#else
    case 0x14a2e: case 0x14a4c: case 0x1d96e: case 0x1d98c:
    case 0x24f38: case 0x24f46: case 0x24f7c: case 0x24f9e:
        row=B(0x20000aeau);break;
    case 0x14b3c: case 0x14b54: case 0x14c40: case 0x14c64:
    case 0x1db76: case 0x1db96: case 0x26e6c: case 0x26e8a:
    case 0x2a850: case 0x2a85e: case 0x2a8ce: case 0x2a8dc:
    case 0x2cdc8: case 0x2cdd6: case 0x2ce46: case 0x2ce54:
        row=B(0x20000b17u);break;
    case 0x2e21e: case 0x2e29a:row=r4;break;
#endif
    case 0x9e59c:return r5>=EXTRA && r5<EXTRA+24;
    default:return 0;
    }
    return row>=MOUNT && row<MOUNT+4u;
}

unsigned it_change(unsigned dim,unsigned v,unsigned step,u32 lr,u32 r4,u32 r5) {
    if (!remote(lr-0x08000005u,r4,r5))
        return FN(OLD_STEP,unsigned,unsigned,unsigned,unsigned)(dim,v,step);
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
__attribute__((naked)) void it_step(void) {
    __asm__ volatile(
    "push {r1,r2,r3,lr}\n push {r4,r5}\n mov r3,lr\n bl it_change\n"
    "pop {r4,r5}\n pop {r1,r2,r3,pc}\n");
}

/* Same four selectable STEP positions. The last position opens the
 * extended range only for remote M rows while LOW is on. */
static const char full[4][8]={"1/128","1/256","1/512","1/8192"};
const void *it_labels(void) {
    if (MODE==3 && low()) return full;
    return (const void *)(R_MODEL?0x080a9fb0:0x080abb38);
}

void it_extended(u32 denominator,u32 numerator,u32 slash,u32 tenths,unsigned v) {
    unsigned unit=0,ev=0;
    if (v<=MAX_VALUE) {
        unsigned stop=(v+9)/10;
        unit=1u<<stop;
        ev=10*stop-v;
    } else if (v==BOOST) unit=1;
    B(SENSOR+4)=ev;
    *(volatile u16 *)(SENSOR+22)=unit;
    FN(LABEL,void,u32,const char *,unsigned)(denominator,"%d",unit);
    FN(TITLE,void,u32,const char *)(numerator,v==BOOST?"1.1":"1");
    FN(TITLE,void,u32,const char *)(slash,"/");
    FN(LABEL,void,u32,const char *,unsigned)(tenths,ev?"+0.%d":"",ev);
}
__attribute__((naked)) void it_display(void) {
    __asm__ volatile(
    "cmp r0,#100\n it ls\n ldrls pc,=" START_DISPLAY "\n"
    "push {r0,r1}\n mov r0,r4\n mov r1,r7\n mov r2,r5\n mov r3,r6\n"
    "bl it_extended\n add sp,#8\n ldr pc,=" END_DISPLAY "\n");
}

static int storable(unsigned v) {return v<=MAX_VALUE || v==BOOST;}
unsigned it_power_ok(const u8 *rec) {
    unsigned modes=rec[22]|rec[23]<<8|rec[24]<<16;
    if (modes>>22) return 0;
    for (unsigned i=0;i<4;++i)
        if (((modes>>(2*i))&3)==3 || !storable(rec[i])) return 0;
    if (rec[4]>100) return 0;  /* optional local row */
    for (unsigned i=10;i<22;++i) if (!storable(rec[i])) return 0;
    return 1;
}

static int compatible(const u8 *rec,int legacy) {
    for (unsigned i=0;i<16;++i) {
        unsigned v=legacy?rec[i<4?3*i+1:16+2*(i-4)]:rec[i<4?i:i+6];
        if (!storable(v) || !fits(v)) {
            HOLD=i+1;
            return 0;
        }
    }
    if (MOUNT && rec[legacy?13:4]>100) return 0;
    return 1;
}
#if R_MODEL
/* Keep both V2 checks. The only extra byte with a meaning is FE. */
#define CHECK(name,reg,next) \
__attribute__((naked)) void it_##name(void) { \
    __asm__ volatile( \
    "cmp " reg ",#254\n it ne\n cmpne " reg ",#130\n" \
    "bhi 1f\n ldr pc,=" next "\n1: ldr pc,=0x080a0009\n"); \
}
CHECK(main_check,"r7","0x0809fddf")
CHECK(extra_check,"r5","0x0809fdf3")
unsigned it_recall(unsigned slot,const u8 *rec) {
    if (slot>=8) return 1;
    int old=!(B(0x1000fdc6u)&(1u<<slot));
    if ((old || !rec[36] || rec[36]&1) && !compatible(rec,old)) return 1;
    FN(0x0809fca8,void,unsigned,const u8 *)(slot,rec);
    HOLD=0;
    return 0;
}
#else
unsigned it_recall(const u8 *rec,unsigned mask) {
    if ((mask&1) && !compatible(rec,0)) return 1;
    unsigned result=FN(0x08094d1c,unsigned,const u8 *,unsigned)(rec,mask);
    if (!result) HOLD=0;
    return result;
}
#endif

/* The manual Gr callback uses slider coordinates increasing towards
 * full power. An optional OD coordinate follows, never replaces, 1/1. */
#define ROWS (R_MODEL?0x20001a2cu:0x200019e8u)
#define PREVIOUS (R_MODEL?0x20000e1cu:0x20000e20u)
#define RANGE (R_MODEL?0x080418c4u:0x0804193cu)
#define VALUE (R_MODEL?0x08041960u:0x080419d8u)
#define THIRD B(0x20000115u)
static int direct_row(unsigned i) {
    return i<4 && MODE==3 && MOUNT<=1 && i>=MOUNT && B(MODES+i)==1 &&
           B(0x1000fda3u)!=1 && (B(MODES-1)&3)!=2;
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

void it_range(unsigned i) {
    if (!direct_row(i)) {
        FN(R_MODEL?0x080a7514u:0x080a3040u,void,unsigned)(i);
        return;
    }
    u32 row=ROWS+28*i;
    u32 bar=W(row+104),slide=W(row+100);
    unsigned value=B(MANUALS+i);
    unsigned pos=position(value);
    range(bar,cap()+1+boost());
    if (bar) FN(VALUE,void,u32,int,int)(bar,gauge(value),0);
    range(slide,position(BOOST));
    B(PREVIOUS+i)=pos;
}
unsigned it_touch(unsigned pos,unsigned i) {
    if (!direct_row(i))
        return FN(R_MODEL?0x080a3cbeu:0x080a32f4u,unsigned,unsigned,unsigned)(pos,i);
    if (pos>position(BOOST)) return 0;
    unsigned v=amount(pos);
    if (B(MANUALS+i)==v) return 0;
    B(MANUALS+i)=v;
    u32 *row=(u32 *)(ROWS+28*i+84);
    range(row[5],cap()+1+boost());
    FN(R_MODEL?0x08020030u:0x08020010u,void,u32,u32,u32,u32,u32,u32,u32,u32)
        (row[0],row[1],row[2],row[3],row[4],row[5],row[6],MANUALS+i);
    return gauge(v);
}

#if R_MODEL
#define NEXT_MULTI "0x0801fe19"
#else
#define NEXT_MULTI "0x0801fdf9"
#endif
/* The periodic validation loop also runs on each LCD refresh. Its
 * local row clamp and separate HSS restrictions remain in place. */
__attribute__((naked)) void it_periodic(void) {
    __asm__ volatile(
        "push {r1,r2}\n ldr r1,=0x20000828\n ldrb r1,[r1]\n"
        "cmp r1,#3\n bne 1f\n ldr r1,=0x200000c9\n ldrb r1,[r1]\n"
        "subs r2,r0,r1\n cmp r2,#4\n bhs 1f\n"
        "cmp r12,#130\n bls 2f\n cmp r12,#254\n beq 2f\n"
        "movs r1,#255\n strb r1,[r5,r0]\n b 2f\n"
        "1: strb lr,[r5,r0]\n2: pop {r1,r2}\n ldr pc,=" NEXT_MULTI "\n");
}
