/* Silicon Labs Bluetooth SDK 3.1 广播适配器。仅处理已配对设备的 CCT 和 OFF。 */
#include "bg22_gc150.h"
extern unsigned x3_inkee(const uint8_t ba[static 16], const uint8_t target[static 4],
                         uint8_t *seq, uint8_t out[static 60]);

sl_status_t gc150_init(gc150_tx *tx, const uint8_t target[4], uint8_t source_gid, uint8_t seq) {
    *tx = (gc150_tx){.seq = seq, .source_gid = source_gid};
    for (unsigned i=0; i<4; ++i) tx->target[i] = target[i];
    sl_status_t rc = sl_bt_advertiser_create_set(&tx->adv);
    if (rc != SL_STATUS_OK) return rc;
    /* 100~105 ms，每条命令最多广播 3 次，交由超时事件推进下一条。 */
    rc = sl_bt_advertiser_set_timing(tx->adv, 160, 168, 0, 3);
    if (rc != SL_STATUS_OK) {
        (void)sl_bt_advertiser_delete_set(tx->adv);
        return rc;
    }
    tx->ready = 1;
    return SL_STATUS_OK;
}

static sl_status_t start_frame(gc150_tx *tx) {
    sl_status_t rc = sl_bt_advertiser_set_data(tx->adv, 0, 20, tx->bytes + 20*tx->index);
    if (rc == SL_STATUS_OK)
        rc = sl_bt_advertiser_start(tx->adv, sl_bt_advertiser_user_data,
                                    sl_bt_advertiser_non_connectable);
    if (rc != SL_STATUS_OK) tx->count = tx->queued = 0;
    return rc;
}

static sl_status_t submit(gc150_tx *tx, const uint8_t *raw) {
    tx->index = 0;
    tx->count = (uint8_t)x3_inkee(raw, tx->target, &tx->seq, tx->bytes);
    return tx->count ? start_frame(tx) : SL_STATUS_OK;
}

sl_status_t gc150_receive(gc150_tx *tx, uint8_t byte) {
    if (!tx->ready) return SL_STATUS_INVALID_STATE;
    /* 滑动窗口允许从串口分片、短 ACK 和损坏帧中恢复。 */
    if (tx->buffered < sizeof tx->input) {
        tx->input[tx->buffered++] = byte;
    } else {
        for (unsigned i=1; i<sizeof tx->input; ++i) tx->input[i-1] = tx->input[i];
        tx->input[15] = byte;
    }
    const uint8_t *p = tx->input;
    if (tx->buffered < 16 || p[0] != 0xf0 || p[1] != 0xba || p[2] != 12 ||
        !(p[4] & 0x40) || p[5] != tx->source_gid) return SL_STATUS_OK;
    if (!tx->count) {
        sl_status_t rc = submit(tx, p);
        if (tx->count || rc != SL_STATUS_OK) tx->buffered = 0;
        return rc;
    }
    /* 先校验完整帧，不能因错帧覆盖等待中的有效命令。 */
    uint8_t ignored[60], seq = tx->seq;
    if (!x3_inkee(p, tx->target, &seq, ignored)) return SL_STATUS_OK;
    tx->buffered = 0;
    for (unsigned i=0; i<16; ++i) tx->waiting[i] = p[i];
    tx->queued = 1;
    return SL_STATUS_OK;
}

sl_status_t gc150_timeout(gc150_tx *tx, uint8_t handle) {
    if (!tx->ready || tx->adv != handle || !tx->count) return SL_STATUS_OK;
    /* 普通更新等本组发完，防止长时间调节时只反复发开灯。关灯和熄暗优先。 */
    if (tx->queued && (!tx->waiting[6] || !tx->waiting[7] || tx->index+1 == tx->count)) {
        tx->queued = 0;
        return submit(tx, tx->waiting);
    }
    if (++tx->index < tx->count) return start_frame(tx);
    tx->count = 0;
    return SL_STATUS_OK;
}
