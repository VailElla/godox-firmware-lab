#pragma once
#include <stdint.h>
#include "eligibility.h"

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef void *Obj;
typedef struct {
    u8 mode, power, fec, flags, lamp, prop;
} Group;

typedef struct {
    volatile Group *group;
    volatile u8 *saved, *minimum, *step, *decimal, *dirty, *busy;
    unsigned maximum, has_od, metered;
    Obj (*card)(Obj, int, int, int, int, int);
    Obj (*label)(Obj, int, int, int, const void *, u16, const char *);
    void (*text)(Obj, const char *);
    void (*fill)(Obj, u16, unsigned);
    void (*opacity)(Obj, unsigned, unsigned);
    void (*radius)(Obj, int, unsigned);
    void (*listen)(Obj, void (*)(void *), unsigned, unsigned);
    void (*hide)(Obj, unsigned);
    void (*align)(Obj, int, int, int);
    const void *font;
    unsigned (*choice)(Obj);
    void (*select)(Obj, unsigned, unsigned);
    void (*value_changed)(unsigned);
    const char *limited_options;
    const char *extended_options;
    void (*focus_add)(Obj, Obj);
    Obj volatile *focus_group;
    void (*font_style)(Obj, const void *, int);
    const void *big_font;
    unsigned sender;
    Obj (*child)(Obj, int);
    void (*border)(Obj, int, unsigned);
} Board;

#define BOARD ((const Board *)0x080f2800u)
#define IN_RAM(at) (*(volatile u8 *)(at))
#define NATIVE_END 90
#define BOOST 254
#define OFF 255
#define VISIBLE 128
#define ENABLED 64
#define LOW 0x37u
#define OD 0x4fu
#define MARK 0xb4u

_Static_assert(sizeof(Board) <= 128, "X3 controls binding area");

/* These bytes were the 0/1 PROP values of hidden addresses 0 and 4.
 * Preserve that low bit. Only a complete, explicit marker opts in. */
static inline int selected(unsigned offset) {
    return (BOARD->saved[offset] & 254) == MARK;
}

static inline int overdrive(void) {
    return BOARD->has_od && selected(OD);
}

static inline int expanded(void) {
    return BOARD->maximum > NATIVE_END && selected(LOW);
}

static inline unsigned cap(void) {
    unsigned limit = BOARD->maximum;
    return !expanded() && limit > NATIVE_END ? NATIVE_END : limit;
}

static inline int supported(unsigned i) {
    return i < 6 || (i >= 7 && i < 10);
}

static inline int within(unsigned p) {
    return p == BOOST ? overdrive() : p <= *BOARD->minimum;
}

static inline void choose(unsigned field, int enable) {
    BOARD->saved[field] = (BOARD->saved[field] & 1) | (enable ? MARK : 0);
}
