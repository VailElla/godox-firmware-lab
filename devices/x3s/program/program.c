/* Touch controls and a foreground queue for the six X3 LED pages. */
#include <stdint.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
typedef void *Obj;
typedef struct {u8 group,dim,cct,time;} Step;
typedef struct {
    Obj target,current;
    u32 code,data;
    const u8 *key;
} Event;
typedef struct {
    void (*refresh)(void);
    void (*startup)(void);
    void (*poll)(void);
    void (*send)(unsigned,unsigned,unsigned);
    unsigned (*shutter)(unsigned);
    Obj (*card)(Obj,int,int,int,int,int);
    Obj (*label)(Obj,int,int,int,const void *,u16,const char *);
    void (*text)(Obj,const char *);
    void (*fill)(Obj,u16,unsigned);
    void (*opacity)(Obj,unsigned,unsigned);
    void (*radius)(Obj,int,unsigned);
    void (*listen)(Obj,void (*)(Event *),unsigned,unsigned);
    void (*hide)(Obj,unsigned);
    void (*clear)(Obj,unsigned);
    int (*valid)(Obj);
    Obj (*child)(Obj,int);
    const void *font;
    volatile u8 *page,*led,*prearm,*gate,*channel,*id,*key;
    volatile u32 *tick;
    u32 group_count;
    void (*border)(Obj,int,unsigned);
    void (*add)(Obj,Obj);
    Obj volatile *focus;
    void (*rebuild)(unsigned);
    void (*remove_all)(Obj);
    u32 usb;
} Config;
#define P ((const Config *)0x080f5b60u)
#define B(a) (*(volatile u8 *)(a))
#define NOW (*P->tick)
#define ROW 14u
#define N 16u
enum {BACK, ADD, DEL, PREV, NEXT, GM, GP, DM, DP, KM, KP, TM, TP,
      LOOP, PLAY, STEP, GROUP, DIM, CCT, TIME, TITLE, OPEN, ITEMS};
typedef struct {
    u32 stamp,last,fire_time;
    Obj parent,root;
    Obj card[ITEMS];
    Step steps[N];
    u8 count,index,loop,active;
    volatile u8 serial;
    u8 seen,phase,playing,dirty,stopdown;
    u8 channel,id,key,ready;
    u32 service;
} Status;
#define S ((Status *)0x2005fe00u)
_Static_assert(sizeof(Config)<=128 && sizeof(Status)<=256,"X3 program allocation");
static const u16 durations[]={0,100,200,300,500,750,1000,1500,2000,3000,5000,10000,15000,30000,60000};
#define DURATIONS (sizeof(durations)/sizeof(durations[0]))
#define BUTTON 0x2124u
#define GREY 0x4208u
#define ORANGE 0xfd00u
#define WHITE 0xffffu
#define BUSY (P->page[11] || *P->prearm || *P->gate || (B(0x20000034u)&128))
#define PART(name) __attribute__((section("." #name),noinline))
#define CUR (S->steps[S->index])
#define STAGE 4
#define IDLE 5

void seq_event(Event *event);
void seq_paint(void);

static unsigned wire(unsigned i) {
    return !i?0x50:i<7?i+9:i-6;
}
static void stop(void) {
    S->playing=0;
    S->phase=IDLE;
    S->dirty=1;
}
PART(runtime) void seq_reset(void) {
    volatile u32 *p=(volatile u32 *)S;
    for (unsigned i=0;i<64;i++) p[i]=0;
    P->startup();
}

/* Called at the two existing trigger frame sends. Keep the frame and
 * its return value unchanged. Do no radio or UI work in the callback. */
PART(runtime) unsigned seq_sent(unsigned cmd) {
    unsigned v=P->shutter(cmd);
    if ((cmd==9 || cmd==25) && S->playing) {
        S->fire_time=NOW;
        S->serial++;
    }
    return v;
}
static void run(void) {
    S->channel=*P->channel;
    S->id=*P->id;
    S->key=*P->key;
    S->index=0;
    S->phase=0;
    S->playing=S->dirty=1;
    S->service=S->last=NOW;
    S->fire_time=NOW-20;
}

/* D8 adjusts continuous lighting only. Consume at most one attribute per
 * iteration. The camera, USB command and normal RF path all have priority. */
PART(runtime) void seq_service(void) {
    P->poll();
    if (!S->active || (!S->playing && !S->dirty)) return;
    if (*P->page!=ROW || !S->root || !P->valid(S->root)) {
        S->active=0;
        stop();
        return;
    }
    if (!S->count || S->count>N || S->index>=S->count) {S->active=0;stop();return;}
    if (S->playing && (S->id!=*P->id || S->channel!=*P->channel || S->key!=*P->key ||
                       P->led[5] || (u32)(NOW-S->service)>1500u)) stop();
    S->service=NOW;
    if (S->dirty) seq_paint();
    if (!S->playing || BUSY || (P->usb && B(0x2005fd88u))) return;
    Step s=CUR;
    if (s.group>=10 || s.cct<28 || (s.cct>60 && s.cct!=65) || s.dim>100 || s.time>=DURATIONS) {
        stop();return;
    }
    u32 now=NOW;
    if (now-S->last<5 || now-S->fire_time<15) return;
    if (S->phase==STAGE) {
        if (s.time?now-S->stamp<durations[s.time]:S->serial==S->seen) return;
        if (S->index+1==S->count) {
            if (!S->loop) {stop();return;}
            S->index=0;
        } else S->index++;
        S->phase=0;
        S->dirty=1;
        return;
    }
    if (S->phase>=STAGE) {stop();return;}
    unsigned phase=S->phase;
    unsigned group=wire(s.group);
    if (s.dim==0) {
        P->send(group,phase?0xd1:0xd3,0);
        S->phase=phase?STAGE:1;
    } else {
        unsigned cmd[]={0xd6,0xd8,0xd1,0xd3};
        unsigned value[]={0,s.cct,s.dim,1};
        P->send(group,cmd[phase],value[phase]);
        S->phase++;
    }
    S->last=NOW;
    if (S->phase==STAGE) {
        S->seen=S->serial;
        S->stamp=S->last;
        /* Keep the selected lamp and its HYBRID preference. */
        unsigned selected=s.group+(s.group>=7 && P->group_count==17);
        if (P->led[0]==selected || !s.group) {
            P->led[1]=!!s.dim;
            if (s.dim) {
                P->led[2]=P->led[6]=s.dim;
                P->led[3]=s.cct;
            }
        }
    }
}

PART(ui) static Obj tile(Obj parent,unsigned id,int x,int y,int w,int h,const char *text) {
    Obj card=P->card(parent,1,x,y,w,h);
    if (!card) return 0;
    S->card[id]=card;
    P->opacity(card,255,0);
    P->radius(card,12,0);
    P->border(card,0,0);
    P->fill(card,(id==TITLE?0:(id>=STEP && id<OPEN)?0x1082:BUTTON),0);
    if (!P->label(card,9,0,0,P->font,id==TITLE || id==OPEN?ORANGE:WHITE,text)) return 0;
    if (id<STEP || id==OPEN) {
        P->listen(card,seq_event,0,id);
        P->border(card,3,4);
    }
    return card;
}
PART(ui) static int layout(void) {
    Obj root=P->card(S->parent,1,0,0,368,448);
    if (!root) return 0;
    S->root=root;
    P->opacity(root,255,0);
    P->radius(root,0,0);
    P->fill(root,0,0);
    P->border(root,0,0);
    if (!tile(root,BACK,14,7,50,46,"<") ||
        !tile(root,TITLE,69,7,100,46,"SEQ") ||
        !tile(root,ADD,181,7,81,46,"ADD") ||
        !tile(root,DEL,270,7,84,46,"DEL")) return 0;
    for (unsigned i=0;i<5;i++) {
        int y=62+60*i;
        if (!tile(root,PREV+2*i,14,y,60,52,i?"-":"<") ||
            !tile(root,STEP+i,82,y,204,52,"") ||
            !tile(root,NEXT+2*i,294,y,60,52,i?"+":">")) return 0;
    }
    return tile(root,LOOP,14,368,160,62,"ONCE") && tile(root,PLAY,184,368,170,62,"PLAY");
}
PART(ui) void seq_add(Obj parent) {
    P->refresh();
    S->active=0;
    S->root=0;
    S->parent=parent;
    S->card[OPEN]=0;
    S->ready=0;
    stop();
    tile(parent,OPEN,269,8,85,46,"SEQ");
}

__attribute__((naked,section(".ui"))) void seq_mount(void) {
    __asm__ volatile("mov r0,r4\n b seq_add\n");
}
/* Entering the overlay replaces just the LED page's focus group.
 * Back reconstructs the native group including optional preset controls. */
PART(paint) void seq_encoder(unsigned page) {
    Obj group=*P->focus;
    if (page!=ROW || !group || !S->parent) {
        P->rebuild(page);
        return;
    }
    if (!S->active) {
        P->rebuild(page);
        if (S->card[OPEN] && P->valid(S->card[OPEN]))
            P->add(group,S->card[OPEN]);
    } else if (P->valid(S->root)) {
        P->remove_all(group);
        for (unsigned i=0;i<=PLAY;i++) P->add(group,S->card[i]);
    }
}
PART(ui) static int open_view(void) {
    if (!S->count || S->count>N || S->index>=S->count) {
        S->count=1; S->index=0;
        S->loop=0;
        CUR=(Step){1,50,56,6};
    }
    if (!S->root) {
        if (layout()) S->ready=1;
    }
    if (!S->ready) {
        if (S->root) P->hide(S->root,1);
        return 0;
    }
    P->clear(S->root,1);
    S->active=1;
    S->stopdown=0;
    if (*P->focus) seq_encoder(ROW);
    stop();
    return 1;
}

static void label(unsigned id,const char *text) {
    P->text(P->child(S->card[id],0),text);
}
static char *append(char *dst,const char *src) {
    while (*src) *dst++=*src++;
    return dst;
}
static char *number(char *dst,unsigned n) {
    if (n>=10) dst=number(dst,n/10);
    *dst++='0'+(n%10);
    return dst;
}
PART(paint) void seq_paint(void) {
    S->dirty=0;
    char line[20],*end;
    Step s=CUR;
    end=number(append(line,"STEP "),S->index+1);
    *end++='/';*number(end,S->count)=0; label(STEP,line);
    end=append(line,"GRP ");
    if (!s.group) end=append(end,"ALL");
    else *end++=s.group<=6?'A'+s.group-1:'0'+(int)wire(s.group);
    *end=0;label(GROUP,line);
    end=number(append(line,"DIM "),s.dim);
    *end++='%';*end=0;label(DIM,s.dim?line:"OFF");
    end=number(append(line,"CCT "),s.cct*100);
    *end++='K';*end=0;label(CCT,line);
    end=number(append(line,"T "),durations[s.time]);
    *append(end," ms")=0;
    label(TIME,s.time?line:"WAIT");
    label(LOOP,S->loop?"LOOP":"ONCE");
    label(PLAY,S->playing?"STOP":P->led[5]?"FLASH ON":"PLAY");
    P->fill(S->card[PLAY],S->playing?0xb924:P->led[5]?GREY:0x04a7,0);
    P->fill(S->card[LOOP],S->loop?0x124f:BUTTON,0);
}

static int cycle(int n,int size,int dir) {
    int x=n+dir;
    return x<0?size-1:x>=size?0:x;
}
PART(edit) static void edit(unsigned id) {
    int dir=(id&1)?-1:1;
    unsigned i=S->index;
    Step *s=&CUR;
    if (id==ADD && S->count<N) {
        for (unsigned k=S->count;k>i;k--) S->steps[k]=S->steps[k-1];
        S->count++;S->index++;
    } else if (id==DEL && S->count>1) {
        for (unsigned k=i+1;k<S->count;k++) S->steps[k-1]=S->steps[k];
        if (i==--S->count) S->index--;
    } else if (id==PREV || id==NEXT) S->index=cycle(i,S->count,dir);
    else if (id==GM || id==GP) s->group=cycle(s->group,10,dir);
    else if (id==DM || id==DP) {
        int v=s->dim+5*dir;
        s->dim=v<0?0:v>100?100:v;
    } else if (id==KM || id==KP) {
        int v=cycle(s->cct==65?33:s->cct-28,34,dir);
        s->cct=v==33?65:v+28;
    } else if (id==TM || id==TP) s->time=cycle(s->time,DURATIONS,dir);
    else if (id==LOOP) S->loop^=1;
}
PART(edit) void seq_event(Event *event) {
    unsigned id=event->data, code=event->code&127;
    if (id>=ITEMS || event->current!=S->card[id]) return;
    if (code==1 && id==PLAY) {
        S->stopdown=S->playing;
        if (S->stopdown) {stop();seq_paint();}
        return;
    }
    if (code!=4 && !(code==6 && id>=GM && id<=TP)) return;
    if (id==OPEN) {
        if (S->active || P->page[11] || !open_view()) return;
    } else if (!S->active) return;
    else if (id==BACK) {
        stop();
        S->active=0;
        P->hide(S->root,1);
        if (*P->focus) seq_encoder(ROW);
        P->refresh();
        return;
    } else if (id==PLAY) {
        if (S->stopdown) S->stopdown=0;
        else if (S->playing) stop();
        else if (!P->led[5] && !BUSY) run();
    } else if (!S->playing) edit(id);
    seq_paint();
}
