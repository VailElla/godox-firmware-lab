#pragma once
#include <stdint.h>

typedef struct {
    uint8_t zoom[10], cct[10]; /* native record indices, hole at index 6 */
    uint16_t lens_jobs, cct_jobs;
    void *cards[2];
    uint32_t last_send;
    int16_t x, y;
    uint8_t group, pressed, preview, dragged, lens, reserved[3];
} Detail;

_Static_assert(sizeof(Detail) == 48, "Detail RAM");
#define DETAIL ((volatile Detail *)0x2005fdd0u)

static inline void clear_detail(void) {
    volatile uint32_t *p = (volatile uint32_t *)DETAIL;
    for (unsigned i = 0; i < sizeof(Detail) / 4; ++i) p[i] = 0;
}

static inline unsigned valid_zoom(unsigned mm) {
    return !mm || (mm >= 24 && mm <= 200);
}
