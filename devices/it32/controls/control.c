/* The two native Boolean EEPROM fields retain bit zero. Never expose
 * the power markers to the settings array or to the radio. */
#include "controls.h"
#if R_MODEL
#define NEXT_LOW "0x080147db"
#define NEXT_OD "0x080147e5"
#define READ_LOW "0x08040993"
#define READ_OD "0x0804099d"
#define RESET "0x080152c1"
#define TARGET 0x080a8ad8
#define CHOOSE 0x080a920a
#define FACE 0x0806a9d0
#define INIT 0x08043aec
#define DRAW 0x08043524
#else
#define NEXT_LOW "0x0801486f"
#define NEXT_OD "0x08014879"
#define READ_LOW "0x08040a0b"
#define READ_OD "0x08040a15"
#define RESET "0x0801535d"
#define TARGET 0x080963b4
#define CHOOSE 0x0809640c
#define FACE 0x0806ac48
#define INIT 0x08043b64
#define DRAW 0x0804359c
#endif
#define APPEND(name,addr,offset,on,off,next) \
__attribute__((naked)) void it_##name(void) { \
    __asm__ volatile( \
    "push {r2,r3}\n ldr r3,=" addr "\n ldrb r3,[r3]\n" \
    "cmp r3,#" on "\n it ne\n movne r3,#" off "\n and r2,r2,#1\n orrs r3,r2\n" \
    "strb r3,[r0,#" offset "]\n pop {r2,r3}\n ldr pc,=" next "\n"); \
}
#define EXTRACT(name,addr,offset,on,off,next) \
__attribute__((naked)) void it_##name(void) { \
    __asm__ volatile( \
    "push {r2,r3}\n ldrb r1,[r4,#" offset "]\n bic r2,r1,#1\n" \
    "cmp r2,#" on "\n it ne\n movne r2,#" off "\n ldr r3,=" addr "\n" \
    "strb r2,[r3]\n and r1,r1,#1\n pop {r2,r3}\n ldr pc,=" next "\n"); \
}
APPEND(pack_low,"0x2001fd80","77","150","104",NEXT_LOW)
APPEND(pack_od,"0x2001fd81","78","74","180",NEXT_OD)
EXTRACT(read_low,"0x2001fd80","77","150","104",READ_LOW)
EXTRACT(read_od,"0x2001fd81","78","74","180",READ_OD)
__attribute__((naked)) void it_reset(void) {
    __asm__ volatile(
    "strb r0,[r9,#25]\n push {r0,r1}\n ldr r0,=0x2001fd80\n"
    "movw r1,#0xb468\n strh r1,[r0]\n pop {r0,r1}\n ldr pc,=" RESET "\n");
}

int it_target(int x,int y) {
    if (y>=0 && y<34) {
        if (x>=115 && x<217) return 5;
        if (x>=220 && x<319) return 6;
    }
    return FN(TARGET,int,int,int)(x,y);
}

void it_choose(unsigned i) {
    if (i<5) {
        FN(CHOOSE,void,unsigned)(i);
        return;
    }
    if (i>6) return;
    FOCUS=i;
    FAILED=0;
    if (i==5) LOW=low()?OFF_LOW:ON_LOW;
    else OD=boost()?OFF_OD:ON_OD;
    it_guard();
    DIRTY=1;
#if R_MODEL
    FN(0x080aa314,void,void)();
#else
    FN(0x0804e398,void,u32)(W(0x1000fa44u));
#endif
}

typedef struct {s16 x,y,right,bottom;} Area;
static void label(void *ctx,int left,int right,const char *s,u16 color) {
    union {u32 w[8];u16 h[16];u8 b[32];} style;
    FN(INIT,void,void *)(&style);
    style.w[0]=FACE;
    style.h[6]=color;
    style.b[28]=2;
    Area a={left,(34-*(const s16 *)(FACE+8))/2,right,33};
    FN(DRAW,void,void *,void *,const Area *,const char *,void *)(ctx,&style,&a,s,0);
}
void it_header(void *ctx) {
    if (FAILED) {
        label(ctx,54,316,"Save failed",0xfba0);
        return;
    }
    label(ctx,54,111,HOLD?"HOLD":"TTL",HOLD?0xfea0:0xffff);
    label(ctx,115,216,low()?"LOW ON":"LOW OFF",FOCUS==5?0xfea0:low()?0x57d0:0xce59);
    label(ctx,220,318,boost()?"OD ON":"OD OFF",FOCUS==6?0xfea0:boost()?0x57d0:0xce59);
}

#if !R_MODEL
unsigned it_factory(void) {
    unsigned result=FN(0x0809fbe0,unsigned,void)();
    if (!result) {
        FN(0x08096906,void,void)();  /* Restore any temporary camera profile. */
        FN(0x0809415a,void,void)();  /* Reload the newly initialized journal. */
        B(0x1000fa53u)=B(0x1000fa54u)=B(0x1000fa55u)=0;
    }
    return result;
}
#endif
