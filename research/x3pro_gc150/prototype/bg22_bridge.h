#ifndef LIGHT_BG22_BRIDGE_H
#define LIGHT_BG22_BRIDGE_H
#include "bg22_gc150.h"
/* Only call from the Bluetooth application event loop. Start zero-initialized.
 * Board firmware owns UART routing, explicit enable, persistent configuration,
 * original GATT/OTA services and restoration of settings on a fresh boot. */
typedef struct {
    gc150_tx tx;
    uint8_t booted, allocated, enabled;
} light_bridge;

sl_status_t light_on_event(light_bridge *, const sl_bt_msg_t *);
sl_status_t light_enable(light_bridge *, const uint8_t target[4], uint8_t seq);
sl_status_t light_receive(light_bridge *, const uint8_t *data, size_t size);
sl_status_t light_disable(light_bridge *);
#endif
