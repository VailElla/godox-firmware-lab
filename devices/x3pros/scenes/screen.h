/* Clipped status, painted only when returning to the group view. */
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
