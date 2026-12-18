#ifndef LIGHT_BG22_OTA_H
#define LIGHT_BG22_OTA_H
#include "bg22_bridge.h"

/* Optional application-side handoff to the existing AppLoader. The board
 * supplies the generated characteristic handle and authenticates the peer.
 * Route OTA control writes here only once; never run a second OTA handler.
 * Start zero-initialized. Call light_ota_allow once from a trusted board
 * action for one connection, and light_ota_cancel on lock/expiry. */
typedef struct {
    uint8_t allowed, closing, connection;
} light_ota;
sl_status_t light_ota_allow(light_ota *ota, uint8_t connection);
void light_ota_cancel(light_ota *ota);
sl_status_t light_ota_event(light_ota *ota, light_bridge *bridge, uint16_t control,
                            const sl_bt_msg_t *event, bool *handled);
#endif
