#include <stdint.h>
#include <stddef.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef int16_t s16;
typedef uint32_t u32;
#define B(a) (*(volatile u8 *)(a))
#define W(a) (*(volatile u32 *)(a))
#define FN(p,result,...) ((result (*)(__VA_ARGS__))((p) | 1u))
#define POWER 0x2001fd80u
#define LOW B(POWER)
#define OD B(POWER+1)
#define DIRTY B(0x20000820u)
#define MODE B(0x20000828u)
#define MAX_VALUE 130
#define BOOST 254
#define OFF 255
#define ON_LOW 0x96u
#define ON_OD 0x4au
#define OFF_LOW 0x68u
#define OFF_OD 0xb4u
#define FOCUS B(R_MODEL?0x1000fb04u:0x1000fa4du)
#define FAILED B(R_MODEL?0x1000fb07u:0x1000fa50u)
static inline int low(void) {return LOW==ON_LOW;}
static inline int boost(void) {return OD==ON_OD;}

#define MOUNT B(0x200000c9u)
#define LIMIT B(0x1000fda2u)
#define MODES (R_MODEL?0x20000afcu:0x20000afau)
#define MANUALS 0x1000ff20u
#define EXTRA 0x1000ffa0u
#define HOLD B(POWER+2)
static inline unsigned cap(void) {
    unsigned selected=LIMIT;
    if (selected<70 || selected>100 || selected%10) selected=100;
    if (!low()) return selected<80?selected:80;
    return selected==100?MAX_VALUE:selected;
}
static inline int fits(unsigned v) {
    return v==BOOST?boost():v<=cap();
}
void it_guard(void);
