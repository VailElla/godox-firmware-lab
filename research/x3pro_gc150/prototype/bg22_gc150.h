/* GC150 发送端，使用一个与常规 GATT 广播分开的广播集。
 * 在蓝牙事件循环中使用。在启动后初始化一次，将 UART2 收到的字节送入
 * gc150_receive，再从 sl_bt_evt_advertiser_timeout 转交对应 handle。
 * 不在中断中调用。不发配对、解绑或升级命令。 */
#ifndef X3_BG22_GC150_H
#define X3_BG22_GC150_H
#include "sl_bt_api.h"
#include <stdint.h>

typedef struct {
    uint8_t target[4];   /* 已配对的 3 字节控制器标识和 1 字节分组 */
    uint8_t adv, ready, seq;
    uint8_t source_gid; /* 主控串口组号。A 为 0x0a，与影器灯组分开。 */
    uint8_t input[16], buffered;
    uint8_t bytes[60], count, index;
    uint8_t waiting[16], queued;
} gc150_tx;

sl_status_t gc150_init(gc150_tx *tx, const uint8_t target[4], uint8_t source_gid, uint8_t seq);
sl_status_t gc150_receive(gc150_tx *tx, uint8_t byte);
sl_status_t gc150_timeout(gc150_tx *tx, uint8_t handle);
#endif
