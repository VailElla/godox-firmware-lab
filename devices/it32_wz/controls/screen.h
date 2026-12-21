/* One additional native Settings tile. The existing spacer retains its
 * address. A single modal owns input only until it is closed or deleted. */
#define ACTIVE W(PAGE+0x54)
#define LIST W(PAGE+0x100)
#define SPACER W(PAGE+0xf8)
#define TILE_LABEL W(PAGE+0xfc)
#define TITLE W(0x20001c30u)
#define FACE 0x080655d4u
#define WHITE 0xffffu
#define ORANGE 0xfea0u
#define GREEN 0x6ff3u
#define GREY 0xa514u
typedef struct {s16 l,t,r,b;} Area;
typedef struct {s16 x,y;u32 key,btn; s16 delta; u8 down,more;} Input;
typedef struct {u32 target,current;u8 type;} Event;

static void name(u32 obj,const char *s) {
    FN(0x0804ad50,void,u32,const char *)(obj,s);
}
static void align(u32 obj,int x) {
    FN(0x0804ba8e,void,u32,int,int,int)(obj,7,x,0);
}
static void refresh(void) {
    if (S->view) FN(0x0804e55c,void,u32)(S->view);
}
void wz_card(void) {
    S->view=S->card=S->touch=S->key=0;
    FN(0x08057268,void,u32,unsigned,unsigned)(LIST,64,64);
    S->card=SPACER;
    if (!S->card || !TILE_LABEL) return;
    FN(0x0804ff8c,void,u32,u32,int)(S->card,0x2c79,0);
    FN(0x080500c8,void,u32,u32,int)(TILE_LABEL,FACE,0);
    name(TILE_LABEL,"TTL");
}
__attribute__((naked)) void wz_create(void) {
    __asm__ volatile(
        "push {r2-r4,lr}\n ldr r4,=0x080a6700\n ldr r4,[r4]\n blx r4\n"
        "bl wz_card\n movs r1,#64\n movs r0,#74\n pop {r2-r4,pc}\n");
}
void wz_align(void) {
    if (!S->card) return;
    unsigned x=128+118*(COUNT+3u);
    align(S->card,x);
    align(SPACER,x+118);
}
__attribute__((naked)) void wz_layout(void) {
    __asm__ volatile("push {r4,lr}\n ldr r4,=0x080a6704\n ldr r4,[r4]\n"
        "blx r4\n bl wz_align\n pop {r4,pc}\n");
}
__attribute__((naked)) void wz_miss(void) {
    __asm__ volatile(
        "ldr r1,=0x2001fd04\n ldr r1,[r1]\n cmp r1,r4\n bne 1f\n"
        "ldr r0,=0x200000db\n ldrb r0,[r0]\n adds r0,#3\n ldr pc,=0x0802bc2d\n"
        "1: ldr r1,=0x080a6708\n ldr pc,[r1]\n");
}
__attribute__((naked)) void wz_same(void) {
    __asm__ volatile(
        "ldr r2,=0x200000db\n ldrb r2,[r2]\n adds r2,#3\n cmp r0,r2\n bne 1f\n"
        "bl wz_open\n ldr pc,=0x0802bc91\n"
        "1: ldr r2,=0x080a670c\n ldr pc,[r2]\n");
}
void wz_title(void) {
    if (CURRENT==COUNT+3 && TITLE) name(TITLE,"TTL / POWER");
    else FN(P->title,void,void)();
}

static Area bounds(unsigned item) {
    if (item==4) return (Area){3,2,61,35};
    if (item>=5) {
        int x=item==5?115:220;
        return (Area){x,2,x+96,35};
    }
    int x=item<2?9:164,y=item%2?117:65;
    return (Area){x,y,x+146,y+44};
}
static int hit(int x,int y) {
    for (unsigned i=0;i<7;++i) {
        Area a=bounds(i);
        if (x>=a.l && x<=a.r && y>=a.t && y<=a.b) return i;
    }
    return -1;
}
static void box(u32 ctx,Area a,u16 color,u8 radius) {
    union {u32 w[14];u16 h[28];u8 b[56];} style;
    clear(&style,sizeof(style));
    style.h[0]=radius;
    style.b[3]=255;
    style.h[2]=color;
    FN(W(ctx+16),void,u32,void *,const Area *)(ctx,&style,&a);
}
static void caption(u32 ctx,Area a,const char *s,u16 color) {
    union {u32 w[8];u16 h[16];u8 b[32];} style;
    FN(0x08043d28,void,void *)(&style);
    style.w[0]=FACE;
    style.h[6]=color;
    style.b[28]=2;
    a.t+=(a.b-a.t+1-*(const s16 *)(FACE+8))/2;
    FN(0x08043760,void,u32,void *,const Area *,const char *,void *)(ctx,&style,&a,s,0);
}
static int available(unsigned i) {
    if (i<4) return P->linear;
    return i==4 || (i==5?P->low:P->od);
}
static void draw(u32 ctx) {
    const char *names[]={"Stock only","Auto","Standard","Direct EV","Back",
                         low()?"LOW ON":"LOW OFF",boost()?"OD ON":"OD OFF"};
    box(ctx,(Area){0,0,319,171},0x0841,0);
    caption(ctx,(Area){62,2,114,35},S->hold?"HOLD":"TTL",S->hold?ORANGE:WHITE);
    caption(ctx,(Area){9,36,155,64},"Receive",WHITE);
    caption(ctx,(Area){164,36,310,64},"Transmit",WHITE);
    for (unsigned i=0;i<7;++i) {
        Area a=bounds(i);
        int live=available(i);
        int selected=i<2?i==(unsigned)follow():i<4?i-2==(unsigned)linear():
                     i==5?low():i==6?boost():0;
        box(ctx,a,S->focus==i?ORANGE:0x39c7,6);
        a.l+=2;a.t+=2;a.r-=2;a.b-=2;
        box(ctx,a,selected?0x1267:0x18e3,4);
        caption(ctx,a,names[i],!live?GREY:selected?GREEN:WHITE);
    }
}
void wz_event(const Event *event) {
    if (event->target!=S->view || event->target!=event->current) return;
    unsigned kind=event->type&127;
    if (kind==33) S->view=S->touch=S->key=0;
    else if (kind==22) {
        u32 ctx=W((u32)event+16);
        if (ctx) draw(ctx);
    }
}

void wz_open(void) {
    if (!ACTIVE || S->view) return;
    u32 v=FN(0x0804c3a4,u32,u32)(ACTIVE);
    if (!v) return;
    S->view=v;
    S->focus=available(0)?follow():4;
    S->touch=S->key=0;
    FN(0x0804fca4,void,u32,int,int)(v,320,172);
    FN(0x0804c282,void,u32,u32)(v,0x10);
    FN(0x0805009c,void,u32,int,int)(v,0,0);
    FN(0x0804ffd0,void,u32,int,int)(v,0,0);
    FN(0x08050046,void,u32,int,int)(v,0,0);
    align(v,0);
    FN(0x0804b8b4,void,u32,void *,int,int)(v,wz_event,0,0);
    refresh();
}
void wz_choose(unsigned item) {
    if (item>6 || !available(item)) return;
    S->focus=item;
    if (item==4) {
        u32 view=S->view;
        S->view=S->touch=S->key=0;
        if (view) FN(0x0804c3bc,void,u32)(view);
        return;
    }
    if (item<2) {
        if ((int)item!=follow()) restore_profile();
        S->right=(S->right&240)|(item?10:6);
    } else if (item<4) S->left=(S->left&240)|(item==3?6:10);
    else if (item==5) S->left=(S->left&14)|(low()?0x60:0x90);
    else S->right=(S->right&14)|(boost()?0xb0:0x40);
    if (item>4) wz_guard();
    DIRTY=1;
    refresh();
}
static int away(int d) {return d>12 || d< -12;}
void wz_input(u32 device,Input *e) {
    FN(0x08032814,void,u32,Input *)(device,e);
    if (!S->view) return;
    unsigned down=e->down;
    unsigned type=B(W(device));
    int wheel=e->delta;
    e->down=0;
    e->delta=0;
    if (B(0x20000b86u)||B(0x20000b70u)||B(0x20000ab7u)||(B(0x2000009du)&16)) {
        S->key=S->touch=0;
        return;
    }
    if (type==1) {
        if (down && !S->touch) {
            S->x=e->x; S->y=e->y;
            S->touch=1;
        }
        if (S->touch && (away(e->x-S->x)||away(e->y-S->y))) S->touch=2;
        if (!down) {
            int i=hit(e->x,e->y);
            if (S->touch==1 && i>=0 && i==hit(S->x,S->y)) wz_choose(i);
            S->touch=0;
        }
    } else if (type==4) {
        if (wheel) {
            do { S->focus=(S->focus+(wheel>0?1:6))%7; } while (!available(S->focus));
            refresh();
        }
        if (!down && S->key) wz_choose(S->focus);
        S->key=down;
    }
}
