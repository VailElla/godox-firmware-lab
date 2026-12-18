#include "bg22_bridge.h"

sl_status_t light_on_event(light_bridge *b, const sl_bt_msg_t *event) {
    if (!b || !event) return SL_STATUS_NULL_POINTER;
    switch (SL_BT_MSG_ID(event->header)) {
    case sl_bt_evt_system_boot_id:
        /* A new boot invalidates all advertising handles. Never auto-enable. */
        *b = (light_bridge){ .booted = 1 };
        return SL_STATUS_OK;
    case sl_bt_evt_advertiser_timeout_id:
        if (b->enabled)
            return gc150_timeout(&b->tx, event->data.evt_advertiser_timeout.handle);
        return SL_STATUS_OK;
    default:
        return SL_STATUS_OK;
    }
}

sl_status_t light_enable(light_bridge *b, const uint8_t target[4], uint8_t seq) {
    if (!b || !target) return SL_STATUS_NULL_POINTER;
    if (!b->booted || b->allocated) return SL_STATUS_INVALID_STATE;
    /* Reject unconfigured, broadcast, pairing and lab identifiers. */
    uint32_t id = ((uint32_t)target[0] << 16) | ((uint32_t)target[1] << 8) | target[2];
    if (id == 0 || id == 0xffffff || id == 0x123456 || target[3] >= 0xfe)
        return SL_STATUS_INVALID_PARAMETER;
    sl_status_t rc = gc150_init(&b->tx, target, 0x0a, seq);
    if (rc == SL_STATUS_OK) b->allocated = b->enabled = 1;
    return rc;
}

sl_status_t light_receive(light_bridge *b, const uint8_t *data, size_t size) {
    if (!b || (!data && size)) return SL_STATUS_NULL_POINTER;
    if (!b->enabled) return SL_STATUS_INVALID_STATE;
    for (size_t i = 0; i < size; ++i) {
        sl_status_t rc = gc150_receive(&b->tx, data[i]);
        if (rc != SL_STATUS_OK) return rc;
    }
    return SL_STATUS_OK;
}

sl_status_t light_disable(light_bridge *b) {
    if (!b) return SL_STATUS_NULL_POINTER;
    b->enabled = 0;
    b->tx.queued = b->tx.buffered = 0;
    if (!b->allocated) return SL_STATUS_OK;
    if (b->tx.count) {
        sl_status_t rc = sl_bt_advertiser_stop(b->tx.adv);
        /* If stop races timeout, deletion still has to succeed before reuse. */
        if (rc != SL_STATUS_OK && rc != SL_STATUS_INVALID_STATE) return rc;
        b->tx.count = 0;
    }
    sl_status_t rc = sl_bt_advertiser_delete_set(b->tx.adv);
    if (rc == SL_STATUS_OK) *b = (light_bridge){ .booted = b->booted };
    return rc;
}
