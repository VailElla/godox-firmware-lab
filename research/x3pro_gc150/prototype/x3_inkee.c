/* X3 Pro 0xBA -> INKEE 金乌 20 字节 AD 结构。纯编码，无射频操作。
 * ba 为完整 16 字节串口帧。target 为控制器标识 3 字节加灯组 1 字节。
 * next_seq 保存下一条命令的序号。返回结构数 0、1 或 3，输出上限 60 字节。
 * 目标配置应由调用者从已配置的灯组取得。未实现配对、撤销配对或固件更新。 */
#include <stdint.h>

unsigned x3_inkee(const uint8_t ba[static 16], const uint8_t target[static 4],
                  uint8_t *next_seq, uint8_t out[static 60]) {
    if (ba[0] != 0xf0 || ba[1] != 0xba || ba[2] != 12 || !(ba[4] & 0x40))
        return 0;
    uint8_t crc = 0;
    for (unsigned i = 0; i < 15; ++i) {
        crc ^= ba[i];
        for (unsigned bit = 0; bit < 8; ++bit)
            crc = (crc >> 1) ^ ((crc & 1) ? 0x8c : 0);
    }
    const unsigned mode = ba[6], dim = ba[7], temp = ba[8];
    if (crc != ba[15] || mode > 1 || dim > 100 || (mode && (temp < 18 || temp > 100)))
        return 0;
    const unsigned step = temp < 27 ? 0 : temp > 65 ? 100 : (temp * 100 - 2700) / 38;
    const unsigned count = mode && dim ? 3 : 1;
    for (unsigned i = 0; i < count; ++i, out += 20) {
        uint8_t command = !mode ? 0x42 : !dim ? 0x43 : (i == 0 ? 0x41 : i == 1 ? 0x46 : 0x43);
        out[0] = 19; out[1] = 0xff; out[2] = 0x4e; out[3] = 0;
        out[4] = 0x7f; out[5] = 0x6d; out[6] = 0x3f; out[7] = 0x65;
        out[8] = (*next_seq)++; out[9] = 5;
        for (unsigned j = 0; j < 4; ++j)
            out[10+j] = target[j];
        out[14] = command; out[15] = 0; out[16] = 1;
        out[17] = command == 0x46 ? step : command == 0x43 ? 0 : 1;
        out[18] = command == 0x43 ? dim : 0;
        out[19] = 0;
    }
    return count;
}
