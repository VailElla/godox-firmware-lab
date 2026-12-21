/* Use the existing fuel monitor result. Never initiate another conversion. */
#include <stdint.h>
#include <stddef.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
#define B(a) (*(volatile u8 *)(a))
#define W(a) (*(volatile u32 *)(a))
#define FN(p,t,...) ((t (*)(__VA_ARGS__))((p) | 1u))
typedef struct { s16 x,y,w,h; } Rect;
typedef struct {
    u32 model,draw,tick,gui,text,invalidate,clock,power;
} Profile;
#define P ((const Profile *)0x081dd000u)
typedef struct {
    u32 when,last_view;
    u8 level,plug,valid,shown;
} Cache;
#define S ((volatile Cache *)0x20183300u)
#define UNAVAILABLE 255u
#define NOW W(P->clock)
#define PLUG B(P->power)
#define TO_PERCENT 0x08020d1cu
#define CAPACITY 0x20000088u

/* The object constructor runs before the first page and may follow
 * a warm restart. Never use a saved value in the absence of a result. */
__attribute__((naked)) void battery_start(void) {
    __asm__ volatile(
        "movs r2,#0\n push {r4-r11,lr}\n ldr r3,=0x20183300\n"
        "str r2,[r3]\n str r2,[r3,#4]\n str r2,[r3,#8]\n"
        "ldr r3,=0x081dd000\n ldr pc,[r3]\n");
}
int battery_read(volatile u32 *dst) {
    int status=FN(TO_PERCENT,int,volatile u32 *)(dst);
    S->valid=0;
    if (!status && dst==(volatile u32 *)CAPACITY && *dst<=100) {
        S->when=NOW;
        S->level=*dst;
        S->plug=PLUG;
        S->valid=1;
    }
    return status;
}
static unsigned level(void) {
    if (S->valid!=1 || S->level>100 || S->plug!=PLUG || S->level!=W(CAPACITY)
        || (u32)(NOW-S->when)>5000u) {
        S->valid=0;
        return UNAVAILABLE;
    }
    return S->level;
}
static int visible(u32 view) {
    /* Leave the alternate status / diagnostics widgets alone. */
    return !(B(view+0x5f1)|B(view+0x63d)|B(view+0x689)|
             B(view+0x6d5)|B(view+0x721)|B(view+0x76d));
}
static Rect row(void) {
    return (Rect){18,201,222,54};
}
void battery_tick(u32 view) {
    FN(P->tick,void,u32)(view);
    if (!visible(view)) {S->last_view=0;return;}
    unsigned v=level();
    if (S->last_view==view && S->shown==v) return;
    S->last_view=view;
    S->shown=v;
    Rect r=row();
    FN(P->invalidate+0xa4,void,u32,Rect *)(view+4,&r);
}

typedef struct {
    u32 font;
    u8 align,direction,rotation,wrap;
    u32 color;
    s16 spacing;
    u8 alpha,indent,flags,pad[3];
} Style;

void *memset(void *dst,int value,size_t n) {
    volatile u8 *p=dst;
    while (n--) *p++=value;
    return dst;
}
static int min(int a,int b) {return a<b?a:b;}
static int max(int a,int b) {return a>b?a:b;}

/* White outline and proportional bar. A failed reading uses dashes,
 * a successful zero still has an explicit numeric label. */
static int dot(int x,int y,unsigned v) {
    if (x>=74) return x<80 && 10<=y && y<24;
    int edge=min(x,73-x);
    int end=min(y,33-y);
    if (edge<0 || end<0 || edge+end<3) return 0;
    if (edge<3 || end<3 || edge+end<8) return 1;
    return v<=100 && end>=7 && x>=7 && (unsigned)(x-7)<(60*v+50)/100;
}
void battery_draw(u32 view,const Rect *damage) {
    Rect dirty=*damage;
    FN(P->draw,void,u32,const Rect *)(view,damage);
    if (!visible(view)) return;
    Rect origin={0}, requested=row();
    FN(P->invalidate+0x3c,void,u32,Rect *)(view+4,&origin);
    int x=origin.x,y=origin.y;
    int left=max(max(dirty.x,requested.x),-x);
    int top=max(max(dirty.y,requested.y),-y);
    int right=min(min(dirty.x+dirty.w,requested.x+requested.w),480-x);
    int bottom=min(min(dirty.y+dirty.h,requested.y+requested.h),640-y);
    if (left>=right || top>=bottom) return;
    u32 hal=W(P->gui),fonts=W(P->gui+0x60);
    if (!hal || !fonts) return;
    unsigned v=level();
    if (left<101 && right>21 && top<245 && bottom>211) {
        u32 table=W(hal);
        u16 *fb=FN(W(table+40),u16 *,u32)(hal);
        if (fb) {
            for (int j=max(top,211);j<min(bottom,245);j++)
                for (int i=max(left,21);i<min(right,101);i++)
                    if (dot(i-21,j-211,v)) fb[(j+y)*480+(i+x)]=0xffff;
        }
        FN(W(table+44),void,u32)(hal);
    }
    int l=max(left,119),t=max(top,203);
    if (l>=right || t>=bottom) return;
    u16 text[6];
    unsigned n=0;
    if (v>100) {
        text[n++]='-';text[n++]='-';
    } else {
        if (v==100) text[n++]='1';
        if (v>=10) text[n++]='0'+v/10%10;
        text[n++]='0'+v%10;
        text[n++]='%';
    }
    text[n]=0;
    Style style={.font=W(fonts+22*4),.alpha=255,.color=0xffffffff};
    Rect dst={x+119,y+203,121,52};
    Rect clip={l-119,t-203,right-l,bottom-t};
    FN(P->text,void,u32,Rect,const Rect *,const Style *,const u16 *,...)
        (W(hal+8),dst,&clip,&style,text,0,0);
}
