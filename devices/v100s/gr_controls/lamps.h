/* Optional row after the last native TX group. Use the RC9 drawing
 * primitives and idle callback. No virtual Gr slots or edits to RC9
 * presets are needed for standalone lamps. */
typedef struct {
    Obj screen, list, strip;
    u32 radio;
    u8 values[9][4], index, channel, pending, busy;
} Strip;
#define STRIP_STATE ((volatile Strip *)0x1000fd18u)
_Static_assert(sizeof(Strip) <= 256, "V100 lamp row overlaps RC9 state");

static const u8 commands[] = {0xd3, 0xd1, 0xd8, 0xc3};
static const u8 low[] = {0, 1, 18, 18}, high[] = {1, 100, 100, 100};

static int lamp_active(void) {
    volatile Strip *s = STRIP_STATE;
    return TX && !MULTI && SCENE == 1 && SCREEN && s->screen == SCREEN && s->list == LIST &&
           s->strip && s->index < 9 && s->channel < 4;
}
static int occupied(void) {
    return (FLAGS & 128) || (B(0x20000031) & 8) || (B(0x20000036) & 2) || B(K_BLOCKED) == 1;
}
static void draw_lamps(void *ctx) {
    volatile Strip *s = STRIP_STATE;
    static const char *const labels[] = {"LED", "DIM", "CCT", "FLASH"};
    static const int edge[] = {0, 72, 186, 254, 412, 480};
    int y = ((i16 *)((u8 *)s->strip + 20))[1];
    for (int j = 0; j < 5; ++j)
        box(ctx, edge[j] + 2, y + 2, edge[j + 1] - edge[j] - 4, 78,
            j == 3 ? RGB(0x126b5c) : CARD, 7);
    char id[2] = {names[tile_index[s->index]], 0};
    label(ctx, 36, y + 41, NORMAL, WHITE, id);
    label(ctx, 129, y + 41, NORMAL, WHITE, labels[s->channel]);
    sign(ctx, 220, y + 41, 0, WHITE);
    sign(ctx, 446, y + 41, 1, WHITE);
    unsigned m = s->channel, n = s->values[s->index][m];
    char buf[12], *end = decimal(buf, m > 1 ? n * 100 : n);
    *end++ = m > 1 ? 'K' : '%';
    *end = 0;
    label(ctx, 333, y + 41, NORMAL, WHITE, m ? buf : n ? "ON" : "OFF");
}
static void lamp_event(Event *e) {
    volatile Strip *s = STRIP_STATE;
    if (e->target != e->current || e->current != s->strip) return;
    unsigned code = e->code & 127;
    if (code == DELETE) {
        s->strip = 0;
        s->pending = 0;
        return;
    }
    if (!lamp_active() || zooming()) return;
    if (code == POST) {
        draw_lamps(e->param);
        return;
    }
    if (code != SHORT || e->param != TOUCH || !e->param || s->busy) return;
    const Pointer *p = e->param;
    if (p->x < 0 || p->x >= 480) return;
    unsigned x = p->x, m = s->channel;
    if (x >= 254 && x < 412) {
        if (!occupied() && !s->pending) {
            s->radio = identity();
            s->pending = 1;
        }
        return;
    }
    s->pending = 0;
    if (x < 72) s->index = (s->index + 1) % 9;
    else if (x < 186) s->channel = (m + 1) % 4;
    else {
        int n = s->values[s->index][m];
        s->values[s->index][m] = limit(n + (x >= 412 ? 1 : -1), low[m], high[m]);
    }
    invalidate(s->strip);
}
__attribute__((used, noinline)) static void lamp_mount(void) {
    volatile Strip *s = STRIP_STATE;
    memset((void *)s, 0, sizeof(*s));
    if (!TX || MULTI || SCENE != 1 || !SCREEN || !LIST ||
        FN(K_COUNT, unsigned, Obj)(LIST) != 16 + FIRST_ROW) return;
    for (unsigned i = 0; i < 9; ++i) {
        s->values[i][1] = 50;
        s->values[i][2] = 42;
        s->values[i][3] = 56;
    }
    Obj row = surface(LIST, (16 + FIRST_ROW) * PITCH, 82);
    if (!row) return;
    if (!listen(row, lamp_event, 0, 0)) {
        destroy(row);
        return;
    }
    s->screen = SCREEN;
    s->list = LIST;
    s->strip = row;
}
__attribute__((used, noinline)) static void lamp_flush(void) {
    volatile Strip *s = STRIP_STATE;
    if (!s->pending || s->busy) return;
    s->pending = 0;
    if (!lamp_active() || s->radio != identity() || occupied() || zooming()) return;
    unsigned i = s->index, m = s->channel, n = s->values[i][m];
    if (n < low[m] || n > high[m]) return;
    s->busy = 1;
    emit(tile_index[i], commands[m], n);
    s->busy = 0;
}
