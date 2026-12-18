#include "bg22_ota.h"

void light_ota_cancel(light_ota *ota) {
    if (ota) *ota = (light_ota){0};
}

sl_status_t light_ota_allow(light_ota *ota, uint8_t connection) {
    if (!ota) return SL_STATUS_NULL_POINTER;
    if (connection == 0xff) return SL_STATUS_INVALID_PARAMETER;
    if (ota->closing || ota->allowed) return SL_STATUS_INVALID_STATE;
    *ota = (light_ota){.allowed=1, .connection=connection};
    return SL_STATUS_OK;
}

sl_status_t light_ota_event(light_ota *ota, light_bridge *bridge, uint16_t control,
                            const sl_bt_msg_t *event, bool *handled) {
    if (!ota || !bridge || !event || !handled) return SL_STATUS_NULL_POINTER;
    *handled = false;
    switch (SL_BT_MSG_ID(event->header)) {
    case sl_bt_evt_system_boot_id:
        light_ota_cancel(ota);
        return SL_STATUS_OK;
    case sl_bt_evt_connection_closed_id:
        if (event->data.evt_connection_closed.connection == ota->connection) {
            bool authorized = ota->closing;
            light_ota_cancel(ota);
            if (authorized) sl_bt_system_reset(sl_bt_system_boot_mode_ota_dfu);
        }
        return SL_STATUS_OK;
    case sl_bt_evt_gatt_server_user_write_request_id:
        break;
    default:
        return SL_STATUS_OK;
    }
    const sl_bt_evt_gatt_server_user_write_request_t *w =
        &event->data.evt_gatt_server_user_write_request;
    if (!control || w->characteristic != control) return SL_STATUS_OK;
    *handled = true;
    uint8_t error = 0;
    if (!bridge->booted || !ota->allowed || ota->connection != w->connection)
        error = 0x08; /* insufficient authorization */
    else if (w->att_opcode != sl_bt_gatt_write_request || w->offset ||
             w->value.len != 1 || w->value.data[0] != 0)
        error = 0x0d; /* only support a single write with the mode switch */
    else {
        ota->allowed = 0;
        if (light_disable(bridge) != SL_STATUS_OK) error = 0x0e;
    }
    sl_status_t rc = sl_bt_gatt_server_send_user_write_response(w->connection, control, error);
    if (error || rc != SL_STATUS_OK) return rc;
    bridge->booted = 0; /* no further enable until the next boot */
    rc = sl_bt_connection_close(w->connection);
    if (rc == SL_STATUS_OK) ota->closing = 1;
    else bridge->booted = 1;
    return rc;
}
