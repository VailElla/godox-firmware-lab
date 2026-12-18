/* Minimal local test doubles. Arbitrary event numbers, no SDK or wire ABI.
 * Only for compiling verify_bridge.c on a desktop. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef uint32_t sl_status_t;
enum {
    SL_STATUS_OK = 0, SL_STATUS_INVALID_STATE = 2, SL_STATUS_NULL_POINTER = 3,
    SL_STATUS_INVALID_PARAMETER = 4, sl_bt_advertiser_user_data = 4,
    sl_bt_advertiser_non_connectable = 0, sl_bt_system_boot_mode_ota_dfu = 2,
    sl_bt_evt_system_boot_id = 10, sl_bt_evt_advertiser_timeout_id,
    sl_bt_evt_connection_closed_id, sl_bt_evt_gatt_server_user_write_request_id,
    sl_bt_gatt_write_request
};
typedef struct {
    uint16_t characteristic, offset;
    uint8_t connection, att_opcode;
    struct { uint8_t len, data[1]; } value;
} sl_bt_evt_gatt_server_user_write_request_t;
typedef struct {
    uint32_t header;
    union {
        struct { uint8_t handle; } evt_advertiser_timeout;
        struct { uint8_t connection; } evt_connection_closed;
        sl_bt_evt_gatt_server_user_write_request_t evt_gatt_server_user_write_request;
    } data;
} sl_bt_msg_t;
#define SL_BT_MSG_ID(x) (x)
sl_status_t sl_bt_advertiser_create_set(uint8_t *);
sl_status_t sl_bt_advertiser_delete_set(uint8_t);
sl_status_t sl_bt_advertiser_set_timing(uint8_t, uint32_t, uint32_t, uint16_t, uint8_t);
sl_status_t sl_bt_advertiser_set_data(uint8_t, uint8_t, size_t, const uint8_t *);
sl_status_t sl_bt_advertiser_start(uint8_t, uint8_t, uint8_t);
sl_status_t sl_bt_advertiser_stop(uint8_t);
sl_status_t sl_bt_gatt_server_send_user_write_response(uint8_t, uint16_t, uint8_t);
sl_status_t sl_bt_connection_close(uint8_t);
void sl_bt_system_reset(uint8_t);
