/* Decode one clipped row into the index buffer already allocated by
 * the display library. Palette conversion and blending stay native. */
#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
#if R_MODEL
#define WIDE1 0x08094034u
#define WIDE2 0x080956e8u
#define ICON1 0x080891c0u
#define ICON2 0x08089eccu
#define RETURN "0x08048dc8"
#else
#define WIDE1 0x08082318u
#define WIDE2 0x08097bbcu
#define ICON1 0x0808954cu
#define ICON2 0x0808a24cu
#define RETURN "0x08048e40"
#endif

const u8 *it_read(const u8 *data,unsigned offset,u8 *dst,unsigned count) {
    uintptr_t addr=(uintptr_t)data;
    unsigned wide=addr==WIDE1 || addr==WIDE2;
    if (!wide && addr!=ICON1 && addr!=ICON2) return data+offset;
    unsigned width=wide?111:48;
    if (offset<1024 || (offset-=1024)>=(wide?111*43:48*48)) return dst;
    unsigned y=offset/width, x=offset%width;
    data+=1024;
    const u16 *index=(const u16 *)data;
    const u8 *p=data+index[y],*end=data+index[y+1];
    if (count>width-x) count=width-x;
    if (wide) {
        for (unsigned i=0;i<count;++i) dst[i]=data[88+x+i];
        for (;p<end;p+=2) {
            unsigned pos=p[0]-x;
            if (pos<count) dst[pos]=p[1];
        }
    } else {
        unsigned left=0;
        for (;p<end;p+=2) {
            unsigned right=left+p[0];
            if (left<x) left=x;
            for (;left<right && left-x<count;++left) dst[left-x]=p[1];
            if (right>=x+count) break;
            left=right;
        }
    }
    return dst;
}
__attribute__((naked)) void it_row(void) {
    __asm__ volatile(
        "ldr r0,[r4,#4]\n ldr r0,[r0,#8]\n mov r1,r10\n"
        "mov r2,r7\n mov r3,r6\n bl it_read\n mov r1,r0\n"
        "ldr r0,=" RETURN "+1\n bx r0\n");
}
