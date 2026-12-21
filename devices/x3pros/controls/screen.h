/* Draw in the unused band below the native STEP rollers. A gesture is
 * captured only on press in that band. Leaving the button cancels it. */
typedef struct { s16 x, y, w, h; } Rect;
typedef struct { u32 vtable; u8 kind, pad; s16 x,y,x2,y2; } Event;
typedef struct {
    u32 font;
    u8 align,direction,rotation,wrap;
    u32 color;
    s16 spacing;
    u8 alpha,indent,flags,pad[3];
} TextStyle;

#define GREY 0xffb4b4b4u
#define WHITE 0xffffffffu
#define GREEN 0xff54ee9fu
#define GOLD 0xffffbb55u
static int max(int a, int b) { return a>b?a:b; }
static int min(int a, int b) { return a<b?a:b; }
static int distance(int a, int b) { return a>b?a-b:b-a; }

static void rect(const Rect *clip, Rect area, u16 color) {
    int left = max(clip->x,area.x), right = min(clip->x+clip->w,area.x+area.w);
    int top = max(clip->y,area.y), bottom = min(clip->y+clip->h,area.y+area.h);
    if (right<=left || bottom<=top) return;
    void *hal = PTR(P->hal);
    const u32 *vt = PTR(hal);
    u16 *pixels = FN(vt[10], u16 *, void *)(hal);
    if (pixels) for (int j=top; j<bottom; ++j) {
        int y = min(j-area.y,area.y+area.h-1-j);
        int pad = y<1 ? 8 : y<2 ? 5 : y<4 ? 3 : y<6 ? 2 : y<8 ? 1 : 0;
        int end = min(right,area.x+area.w-pad);
        for (int k=max(left,area.x+pad); k<end; ++k)
            pixels[480*j+k]=color;
    }
    FN(vt[11], void, void *)(hal);
}
static void text(const Rect *damage,int x,int y,int width,u32 color,const u16 *value) {
    void *hal = PTR(P->hal);
    const u32 *fonts = PTR(P->hal+0x60);
    u32 font = fonts[27];
    int h = *(const u16 *)(font+4)+4;
    Rect bounds = {x-width/2,y-h/2,width,h};
    int l=max(bounds.x,damage->x), t=max(bounds.y,damage->y);
    int r=min(bounds.x+width,damage->x+damage->w);
    int b=min(bounds.y+h,damage->y+damage->h);
    if (r<=l || b<=t) return;
    Rect clip = {l-bounds.x,t-bounds.y,r-l,b-t};
    TextStyle style = {.font=font,.align=1,.alpha=255,.color=color};
    FN(P->text,void,void *,Rect,const Rect *,const TextStyle *,const u16 *,...)
        (PTR((u8 *)hal+8),bounds,&clip,&style,value,0,0);
}
static void request(u8 *view) {
    Rect dirty={10,518,460,104};
    FN(P->invalidate+0xa4,void,u8 *,Rect *)(view+4,&dirty);
}
static int hit(int x,int y) {
    if (y<523 || y>=617) return 0;
    if (P->limit>90 && x>=12 && x<234) return 1;
    if (P->boost && x>=246 && x<468) return 2;
    return 0;
}
void panel_click(u8 *view,const Event *e) {
    start();
    int button=hit(e->x,e->y);
    if (!e->kind) {
        S->touch=button;
        if (button) {
            S->x=e->x;
            S->y=e->y;
            request(view);
            return;
        }
    } else if (S->touch) {
        if (e->kind==1 && button && S->touch==button &&
            distance(e->x,S->x)<14 && distance(e->y,S->y)<14)
            panel_toggle(button);
        S->touch=0;
        request(view);
        return;
    }
    FN(P->step_click,void,u8 *,const Event *)(view,e);
}
void panel_drag(u8 *view,const Event *e) {
    if (S->magic == MAGIC && S->touch) {
        if (distance(e->x2,S->x)>=14 || distance(e->y2,S->y)>=14) {
            S->touch=255;
            request(view);
        }
        return;
    }
    FN(P->step_drag,void,u8 *,const Event *)(view,e);
}

void panel_step_screen(u8 *view,const Rect *clip) {
    FN(P->draw,void,u8 *,const Rect *)(view,clip);
    if (clip->y+clip->h<=518) return;
    start();
    for (int k=1; k<=2; ++k) {
        int x=k==1?12:246;
        if (!hit(x,550)) continue;
        unsigned on=k==1?low():boost();
        rect(clip,(Rect){x,523,222,94},S->touch==k?0x4208:on?0x11e5:0x2124);
        text(clip,x+111,549,210,on?WHITE:GREY,k==1?u"LOW":u"OD");
        text(clip,x+111,590,210,on?GREEN:WHITE,on?u"ON":u"OFF");
    }
}
void panel_main_screen(u8 *view,const Rect *clip) {
    FN(P->draw,void,u8 *,const Rect *)(view,clip);
    if (S->magic != MAGIC || clip->y>=50 || view[P->modal] ||
        *(s16 *)(view+P->drawer)>-640) return;
    if ((int32_t)(TICKS-S->expires)>0) S->message=0;
    const u16 *value;
    u16 row[]=u"A  HOLD";
    if (S->message == RETRY) value=u"RETRY TTL";
    else if (S->message == INVALID) value=u"CHECK POWER";
    else if (S->message == EMPTY) value=u"EMPTY";
    else if (S->hold) {
        unsigned i=0;
        while (i<16 && !(S->hold & BIT(i))) ++i;
        if (i==16) return;
        row[0]=i<6?'A'+i:'0'+i-6;
        value=row;
    } else return;
    rect(clip,(Rect){108,0,264,50},0x20c0);
    text(clip,240,25,264,GOLD,value);
}
