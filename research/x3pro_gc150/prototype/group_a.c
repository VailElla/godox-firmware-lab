/* 独立实验函数。调用方只在用户显式开启跟随并完成机身初始化后，
 * 每 5 ms 传入 A 组一致的 10 字节快照。返回 1 时用 Send_Step_BA(0xff, step)。
 * 无地址依赖，不修改原来的组数据。仅供离线验证。 */
#include <stdint.h>
typedef struct {
    uint8_t have, age, dim, temp, pending_dim, pending_temp;
} mirror;

int follow_a(mirror *s, const uint8_t a[10], uint8_t enabled, uint8_t step[16]) {
    if (!enabled) {
        s->have = 0;
        s->age = 0;
        return 0;
    }
    uint8_t active = a[3] & a[4] & 0x80;
    uint8_t dim = a[4] & 0x7f, temp = a[8];
    /* 不将比例造型模式、未知亮度和未初始化的色温当作有效手动指令。 */
    if (active && (a[5] || dim > 100 || temp < 18 || temp > 100)) {
        s->age = 0;
        s->have = 0;
        return 0;
    }
    if (!active || !dim) { dim = 0; temp = 0; }
    else { temp = temp < 27 ? 27 : temp > 65 ? 65 : temp; }
    if (!s->have) {
        s->dim = dim;
        s->temp = temp;
        s->have = 1;
        return 0;
    }
    if (dim == s->dim && temp == s->temp) {
        s->age = 0;
        return 0;
    }
    if (!s->age || dim != s->pending_dim || temp != s->pending_temp) {
        s->pending_dim = dim;
        s->pending_temp = temp;
        s->age = 0;
    }
    if (++s->age < (dim ? 20 : 2)) return 0;
    s->age = 0;
    s->dim = dim;
    s->temp = temp;
    for (unsigned i=0; i<16; ++i) step[i] = 0;
    step[0] = 0x40; step[1] = 0x0a; step[2] = dim != 0;
    step[3] = dim; step[4] = temp;
    return 1;
}
