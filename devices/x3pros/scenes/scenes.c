/* Eight X3 Pro slots. Only lighting values are part of a scene. */
#include <stdint.h>
#include <stddef.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
#define B(a) (*(volatile u8 *)(a))
#define W(a) (*(volatile u32 *)(a))
#define PTR(a) (*(void **)(a))
#define FN(p,result,...) ((result (*)(__VA_ARGS__))((p) | 1u))
#define BIT(i) (1u << (i))
typedef struct {
    u32 draw, hal, text, ticks, modal, drawer;
    u32 groups, config, multi, mask, tcm, ttl, limit, boost, panel;
    u32 unlock, erase, cache, scratch;
} Board;
#define P ((const Board *)0x081e6000u)
#define LOW (B(0x20000e12u)==0x96)
#define OD (B(0x20000e13u)==0x4b)
#define SNAPSHOT 0x20183100u
#define SAVE B(0x2000067du)
#define MASK B(P->mask)
#define SIZE 0x6b0u
#define PAGE 8192u
#define BASE 0x081f0000u
#define MAGIC 0x4b3c2d1eu
#define V1 0x31503858u
#define LAST 0x3153385au
#define OFFSET(i) (BASE+(i)*SIZE)
#define TEMP ((Record *)P->scratch)
#define S ((volatile Status *)0x20183200u)
#define TICKS W(P->ticks)
#define NOTE 0x3353434eu

typedef struct {
    u8 mode, power, fec, flags, lamp, follow, zoom, automatic, cct, flash;
} Row;
typedef struct {
    u8 unused[3];
    Row rows[16];
    u8 multi[5], reserved[37];
} Slot;
typedef struct {
    u32 magic;
    Slot slot[8];
    u32 tag, seq;
    u8 active, full, zeros[42];
    u32 last, version, sequence, crc;
} Record;
typedef struct { u32 magic, expiry, message; } Status;
enum { OK, EMPTY, INVALID, RANGE, WRITE, BAD, SAVED, LOADED };
_Static_assert(sizeof(Board)<=128 && sizeof(Slot)==205 && sizeof(Row)==10, "ABI");
_Static_assert(sizeof(Record)==SIZE && offsetof(Record,last)==0x6a0, "preset layout");

static unsigned enter(void) {
    u32 before;
    __asm__ volatile ("mrs %0,primask\n cpsid i" : "=r"(before) :: "memory");
    return before;
}
static void leave(u32 before) {
    __asm__ volatile ("msr primask,%0" :: "r"(before) : "memory");
}
static void note(unsigned m) {
    S->magic=NOTE;
    S->message=m;
    S->expiry=TICKS+2000;
}
static void copy(void *out, const void *in, unsigned n) {
    u8 *d=out;
    const u8 *s=in;
    while (n--) *d++=*s++;
}
void *memset(void *p,int value,size_t n) {
    volatile u8 *d=p;
    while (n--) *d++=value;
    return p;
}
static int same(const void *a,const void *b,unsigned n) {
    const u8 *x=a,*y=b;
    while(n--) if (*x++!=*y++) return 0;
    return 1;
}
static int erased(u32 addr,unsigned n) {
    for (unsigned i=0;i<n;i+=4) if (W(addr+i)!=0xffffffffu) return 0;
    return 1;
}
static u32 check(const Record *r) {
    static const u32 table[]={
        0,0x1db71064,0x3b6e20c8,0x26d930ac,0x76dc4190,0x6b6b51f4,0x4db26158,0x5005713c,
        0xedb88320,0xf00f9344,0xd6d6a3e8,0xcb61b38c,0x9b64c2b0,0x86d3d2d4,0xa00ae278,0xbdbdf21c
    };
    u32 v=~0u;
    const u8 *bytes=(const u8 *)r;
    for(unsigned i=0;i<offsetof(Record,crc);++i) {
        v^=bytes[i];
        v=(v>>4)^table[v&15];
        v=(v>>4)^table[v&15];
    }
    return ~v;
}
static int old(const Record *r) {
    /* Legacy saves had no tag, generation or per-slot CCT flag. Never
     * fall back to legacy decoding for a damaged V1 record. */
    return r->magic==MAGIC && (u8)r->last==0x5a &&
           (!r->tag || r->tag==~0u) && (!r->version || r->version==~0u) &&
           (r->last==0x5a || r->last==0xffffff5au);
}
static const Record *latest(void) {
    const Record *best=0,*legacy=0;
    for (unsigned i=0;i<9;++i) {
        const Record *r=(const Record *)OFFSET(i);
        if (old(r)) legacy=r;
        else if (r->magic==MAGIC && r->tag==V1 && r->last==LAST &&
                 r->version==V1 && r->sequence==~r->seq &&
                 !(r->full & ~r->active) &&
                 (!best || (int32_t)(r->seq-best->seq)>0) && check(r)==r->crc)
            best=r;
    }
    return best?best:legacy;
}
static unsigned active(const Record *r) {
    if (!r) return 0;
    return old(r)?MASK:(r->active & MASK);
}
static int full(const Record *r,unsigned i) {
    return !old(r) && (r->full & BIT(i));
}
static int fits(unsigned v) {
    if (v==254) return P->boost && (!P->panel || OD);
    unsigned limit=P->limit;
    if (P->panel && !LOW && limit>90) limit=90;
    unsigned selected=B(P->config+1);
    if (selected<70 || selected>130 || selected%10) selected=80;
    return v<=limit && v<=selected;
}
static int temperature(unsigned v) { return !v || (v>=18 && v<=100); }
static int zoom(unsigned v) {
    return v==0 || v==24 || v==28 || v==35 || v==50 || v==70 ||
           v==80 || v==105 || v==135 || v==200;
}
static int valid(const Slot *s,int extended) {
    for (unsigned i=0;i<16;++i) {
        const Row *g=s->rows+i;
        unsigned light=g->lamp&127;
        if (g->mode>2 || (g->mode==1 && i>=P->ttl) ||
            (g->power>130 && g->power!=254) || g->fec>60 || (g->flags&63) ||
            light<10 || light>100 || g->follow>1 || !zoom(g->zoom) ||
            g->automatic>1 || (extended && (!temperature(g->cct) ||
                                             !temperature(g->flash)))) return INVALID;
        if (!g->mode && (g->flags&0xc0)==0xc0 && !fits(g->power)) return RANGE;
    }
    if (extended) {
        const u8 *m=s->multi;
        if (!m[1] || m[1]>100 || m[2]>130 || !m[3] || m[3]>199 ||
            !temperature(m[4])) return INVALID;
        if (m[0]&0x80 && !fits(m[2])) return RANGE;
    }
    return OK;
}

static int owned(unsigned page) {
    /* A legacy record at index 4 overlaps both pages. Its tail may
     * survive rotation. No writes outside the two preset pages. */
    unsigned first=page?5:0;
    for (unsigned i=first;i<first+4;++i)
        if (W(OFFSET(i))!=MAGIC && !erased(OFFSET(i),SIZE)) return 0;
    if (page) return erased(OFFSET(9),BASE+PAGE*2-OFFSET(9));
    return W(OFFSET(4))==MAGIC || erased(OFFSET(4),BASE+PAGE-OFFSET(4));
}
static u32 free_record(unsigned page) {
    unsigned first=page?5:0;
    for (unsigned i=first;i<first+4;++i)
        if (erased(OFFSET(i),SIZE)) return OFFSET(i);
    return 0;
}
static u32 reserve(const Record *r) {
    unsigned page=(u32)r>=BASE+PAGE;
    u32 dst=free_record(page);
    if (dst) return dst;
    page^=1;
    dst=free_record(page);
    if (dst) return dst;
    if (!r || (u32)r==OFFSET(4) || !owned(page)) return 0;
    u32 start=BASE+page*PAGE;
    FN(P->erase,void,u32)(start);
    return erased(start,PAGE)?OFFSET(page?5:0):0;
}
static int commit(const Record *previous) {
    Record *r=TEMP;
    r->magic=MAGIC;
    r->tag=r->version=V1;
    r->seq=previous && !old(previous)?previous->seq+1:1;
    r->sequence=~r->seq;
    r->last=LAST;
    r->crc=check(r);
    u32 dst=reserve(previous);
    if (!dst) return WRITE;
    unsigned failed=FN(P->unlock,unsigned,void)();
    for (unsigned i=0;!failed && i<SIZE;i+=16) {
        /* The last quadword is the commit. Old records are never
         * overwritten, even on one-way program or verify failures. */
        failed=FN(P->unlock+0x94,unsigned,u32,u32,u32)(1,dst+i,(u32)r+i);
        if (!same((const u8 *)r+i,(const void *)(dst+i),16)) failed=1;
    }
    if (FN(P->unlock+0x28,unsigned,void)()) failed=1;
    return failed?WRITE:OK;
}
static void copy_light(Slot *dst,const Slot *src,int extended) {
    for (unsigned j=0;j<16;++j) copy(dst->rows+j,src->rows+j,extended?10:8);
    if (extended) copy(dst->multi,src->multi,5);
}
static void publish(const Record *r,unsigned mask) {
    MASK=mask;
    for (unsigned k=0;k<8;++k) if (mask&BIT(k))
        copy((void *)(P->groups-1280+160*k),r->slot[k].rows,160);
}
static int store(unsigned i) {
    const Record *r=latest();
    unsigned mask=active(r);
    /* A damaged, nonempty bank must never become an empty template. */
    if (!r && MASK) return BAD;
    if (i==8 && (!r || old(r) || mask==r->active)) return OK;
    Record *t=TEMP;
    memset(t,0,SIZE);
    t->active=mask;
    for (unsigned k=0;k<8;++k) if (mask&BIT(k)) {
        copy_light(&t->slot[k],&r->slot[k],full(r,k));
        if (full(r,k)) t->full|=BIT(k);
    }
    if (i<8) {
        Slot *s=&t->slot[i];
        copy(s->rows,(const void *)P->groups,160);
        copy(s->multi,(const void *)P->multi,5);
        int fail=valid(s,1);
        if (fail) return fail;
        t->active|=BIT(i);
        t->full|=BIT(i);
        if ((mask&BIT(i)) && full(r,i) && t->active==r->active &&
            same(s,r->slot+i,sizeof(Slot))) return OK;
    }
    int result=commit(r);
    if (result==OK) {
        publish(t,t->active);
        SAVE=1;
    }
    return result;
}
static void clear_capture(void) {
    volatile u16 *v=(volatile u16 *)P->tcm;
    for (unsigned j=0;j<5;++j) v[j]=256;
    if (P->panel) {
        *(volatile u16 *)(SNAPSHOT+12)=0;
        B(SNAPSHOT+15)=B(SNAPSHOT+32)=B(SNAPSHOT+47)=0;
        B(SNAPSHOT+16)=0;
    }
}
static int load(unsigned i) {
    const Record *r=latest();
    if (!r) return MASK?BAD:EMPTY;
    if (!(active(r)&BIT(i))) return EMPTY;
    int extended=full(r,i);
    const Slot *s=r->slot+i;
    int result=valid(s,extended);
    if (result) return result;
    /* Validate the entire scene before publishing any group. Old saves
     * never captured the two temperature bytes. Keep them as-is. */
    for (unsigned j=0;j<16;++j)
        copy((void *)(P->groups+10*j),s->rows+j,extended?10:8);
    if (extended) copy((void *)P->multi,s->multi,5);
    else {
        u8 *m=(u8 *)P->multi;
        if (s->multi[1] && s->multi[1]<=100 && fits(s->multi[2]))
            copy(m,s->multi,3);
    }
    clear_capture();
    SAVE=1;
    return OK;
}
static void update(unsigned i) {
    unsigned irq=enter();
    int res=WRITE;
    if (!FN(P->cache,unsigned,void)()) res=store(i);
    if (FN(P->cache-20,unsigned,void)()) res=WRITE;
    leave(irq);
    if (i<8 || res) note(res?res:SAVED);
}
void scene_save(unsigned i) {
    if (i<8) update(i);
    else note(INVALID);
}
void scene_load(unsigned i) {
    unsigned irq=enter();
    int res=i<8?load(i):INVALID;
    leave(irq);
    note(res?res:LOADED);
}
void scene_flush(void) {
    /* Native shutdown and deferred writes may remove slots. They must
     * never create slots or import unrelated settings. */
    update(8);
}
void scene_boot(void) {
    unsigned irq=enter();
    S->magic=0;
    const Record *r=latest();
    unsigned mask=active(r);
    if (!r && MASK) note(BAD);
    publish(r,mask);
    leave(irq);
}

#include "screen.h"

void scene_screen(u8 *view,const Rect *clip) {
    FN(P->draw,void,u8 *,const Rect *)(view,clip);
    if (S->magic!=NOTE || clip->y>=50 || view[P->modal] ||
        *(s16 *)(view+P->drawer)>-640) return;
    if ((int32_t)(TICKS-S->expiry)>0) {
        S->magic=0;
        return;
    }
    unsigned m=S->message;
    const u16 *label=m==SAVED?u"SAVED":m==LOADED?u"LOADED":m==EMPTY?u"EMPTY":
                     m==RANGE?u"CHECK POWER":m==WRITE?u"SAVE ERROR":
                     m==BAD?u"READ ERROR":u"CHECK SCENE";
    rect(clip,(Rect){100,0,280,50},m>=SAVED?0x11e5:0x20c0);
    text(clip,240,25,280,m>=SAVED?WHITE:GOLD,label);
}
