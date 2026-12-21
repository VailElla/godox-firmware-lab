/* WZ V1.18 has a different menu, group layout and EEPROM from Test3. */
#include <stdint.h>
#include <stddef.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
#define B(a) (*(volatile u8 *)(a))
#define W(a) (*(volatile u32 *)(a))
#define FN(p,result,...) ((result (*)(__VA_ARGS__))((p) | 1u))
typedef struct {
    u32 create, layout, miss, same, title, receive;
    u32 linear, low, od, take, manual, send, repeat;
} Board;
#define P ((const Board *)0x080a6700u)
typedef struct {
    u8 left,right,hold,focus;
    u32 card,view;
    s16 x,y;
    u8 touch,key,drag,ready;
} State;
#define S ((volatile State *)0x2001fd00u)
#define PAGE 0x20000bdcu
#define COUNT B(0x200000dbu)
#define CURRENT B(0x20000b2eu)
#define DIRTY B(0x20000820u)
#define MODE B(0x20000828u)
#define MOUNT B(0x200000c9u)

static int low(void) {return P->low && (S->left&240)==0x90;}
static int boost(void) {return P->od && (S->right&240)==0x40;}
static int linear(void) {return P->linear && (S->left&14)==6;}
static int follow(void) {return P->linear && (S->right&14)!=6;}
static void clear(void *p,unsigned size) {
    volatile u8 *v=p;
    while(size--) *v++=0;
}
void *memset(void *p,int v,size_t n) {
    volatile u8 *q=p;
    while(n--)*q++=v;
    return p;
}
void wz_guard(void);
static void restore_profile(void) {
    if (P->linear && B(0x2001ff95u)==1) B(0x20000b87u)=B(0x2001ff96u);
    if (P->linear) {
        W(0x2001ff90u)=0;
        B(0x2001ff95u)=0;
    }
}

#define WRITE(name,source,offset,resume) \
__attribute__((naked)) void wz_##name(void) { \
    __asm__ volatile("push {r2,r3}\n ldr r3,=" source "\n ldrb r3,[r3]\n" \
      "bic r3,r3,#1\n and r2,r2,#1\n orrs r3,r2\n strb r3,[r0,#" offset "]\n" \
      "pop {r2,r3}\n ldr pc,=" resume "\n"); \
}
#define READ(name,dest,offset,resume) \
__attribute__((naked)) void wz_##name(void) { \
    __asm__ volatile("push {r2,r3}\n ldrb r1,[r4,#" offset "]\n" \
      "ldr r3,=" dest "\n bic r2,r1,#1\n strb r2,[r3]\n and r1,r1,#1\n" \
      "pop {r2,r3}\n ldr pc,=" resume "\n"); \
}
WRITE(pack_left,"0x2001fd00","77","0x0801486f")
WRITE(pack_right,"0x2001fd01","78","0x08014879")
READ(read_left,"0x2001fd00","77","0x08040bcf")
READ(read_right,"0x2001fd01","78","0x08040bd9")
__attribute__((naked)) void wz_reset(void) {
    __asm__ volatile("strb r0,[r9,#25]\n push {r0,r1}\n ldr r0,=0x2001fd00\n"
        "movw r1,#0xba6a\n strh r1,[r0]\n movs r1,#0\n strb r1,[r0,#2]\n"
        "pop {r0,r1}\n ldr pc,=0x08015349\n");
}

void wz_emit(unsigned group,unsigned key,unsigned value) {
    FN(linear()?0x080a6000u:0x08022e44u,void,unsigned,unsigned,unsigned)(group,key,value);
}

#include "screen.h"

#include "power.h"
#include "echo.h"

__attribute__((naked)) void wz_dispatch(void) {
    __asm__ volatile(
        "cmp r1,#0xe6\n beq 2f\n cmp r1,#0xb1\n bne 3f\n"
        "2: push {r0-r3,r12,lr}\n bl wz_echo\n pop {r0-r3,r12,lr}\n"
        "cmp r1,#0xe6\n it eq\n ldreq pc,=0x08026f99\n"
        "3: cmp r1,#224\n blo 1f\n cmp r1,#230\n bhi 1f\n"
        "push {r0-r3,r12,lr}\n bl wz_filter\n cmp r0,#0\n pop {r0-r3,r12,lr}\n"
        "it eq\n ldreq pc,=0x08026f99\n"
        "1: ldr r12,=0x080a6714\n ldr pc,[r12]\n");
}
unsigned wz_filter(void) {return follow();}
