/**
 * @file app_main.c
 * @brief 神牛 X3 Pro 蓝牙协处理器主程序 (ESP-IDF v5.x + NimBLE 双角色架构)
 *
 * 硬件 4 线精准对接 X3 Pro STM32U599/5A9：
 *   - UART1 (115200 8N1) <-> X3 Pro USART2 (PA2 TX / PA3 RX)
 *   - GPIO_EN (高有效)    <-> X3 Pro PC3 (原厂 BLE 电源使能)
 *   - GPIO_TRIG_OUT       <-> X3 Pro PA1 (EXTI1 上升沿硬件引闪触发)
 *
 * NimBLE 并发双角色能力：
 *   1. Peripheral (GATT Server)：暴露 0xFFF0 (FFF1/FFF4) 与 0xFEC0 (FEC7/FEC8)，
 *      100% 兼容原厂 Godox Flash App 与上位机 0xF0 0xB0..0xBA 扩展通道。
 *   2. Central + ADV Bearer：自动连接并缓存最多 4 路三品牌常亮灯写句柄
 *      （神牛 Mesh Proxy 0x1828/0x2ADD + AD Type 0x2A 无连接广播直发、
 *        智云 ZYBL 0xFEE9、斯丹德 SIS 0xA002/0xC304 与 Nor_Photo 6E400001/02），
 *      响应 X3 Pro 0xF0 0xB8 / 0xBA 在毫秒级内齐发三品牌常亮灯！
 */

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "driver/gpio.h"
#include "driver/uart.h"
#include "esp_log.h"
#include "esp_rom_sys.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "nvs_flash.h"

#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

#include "brand_ble_encoders.h"
#include "x3pro_bridge_proto.h"

static const char *TAG = "X3PRO_BLE_COPROC";

/* ========================================================================= */
/* 硬件引脚映射（按目标芯片自动匹配 ESP32-C3 / ESP32-S3，安全避开 Strapping 脚） */
/* ========================================================================= */

#if CONFIG_IDF_TARGET_ESP32C3
#define X3P_UART_PORT        UART_NUM_1
#define X3P_UART_TX_GPIO     GPIO_NUM_4   /* -> X3 Pro PA3 (USART2_RX) */
#define X3P_UART_RX_GPIO     GPIO_NUM_5   /* <- X3 Pro PA2 (USART2_TX) */
#define X3P_TRIG_OUT_GPIO    GPIO_NUM_6   /* -> X3 Pro PA1 (EXTI1 引闪脉冲) */
#define X3P_EN_SENSE_GPIO    GPIO_NUM_7   /* <- X3 Pro PC3 (可选使能状态监测) */
#else /* ESP32-S3 及其他默认配置 */
#define X3P_UART_PORT        UART_NUM_1
#define X3P_UART_TX_GPIO     GPIO_NUM_17  /* -> X3 Pro PA3 (USART2_RX) */
#define X3P_UART_RX_GPIO     GPIO_NUM_18  /* <- X3 Pro PA2 (USART2_TX) */
#define X3P_TRIG_OUT_GPIO    GPIO_NUM_19  /* -> X3 Pro PA1 (EXTI1 引闪脉冲) */
#define X3P_EN_SENSE_GPIO    GPIO_NUM_20  /* <- X3 Pro PC3 (可选使能状态监测) */
#endif

#define MAX_LIGHT_PEERS      4

/* ========================================================================= */
/* 蓝牙 UUID 定义（100% 对齐三品牌及原厂 Godox Flash 规范）                   */
/* ========================================================================= */

/* 神牛引闪器原厂 GATT Server (Peripheral) */
static const ble_uuid16_t k_uuid_svc_fff0 = BLE_UUID16_INIT(0xFFF0);
static const ble_uuid16_t k_uuid_chr_fff1 = BLE_UUID16_INIT(0xFFF1);
static const ble_uuid16_t k_uuid_chr_fff4 = BLE_UUID16_INIT(0xFFF4);
static const ble_uuid16_t k_uuid_svc_fec0 = BLE_UUID16_INIT(0xFEC0);
static const ble_uuid16_t k_uuid_chr_fec7 = BLE_UUID16_INIT(0xFEC7);
static const ble_uuid16_t k_uuid_chr_fec8 = BLE_UUID16_INIT(0xFEC8);

/* 三品牌常亮灯 GATT Client UUID (Central) */
static const ble_uuid16_t k_uuid_godox_proxy_svc = BLE_UUID16_INIT(0x1828);
static const ble_uuid16_t k_uuid_godox_proxy_in  = BLE_UUID16_INIT(0x2ADD);

static const ble_uuid16_t k_uuid_zhiyun_svc = BLE_UUID16_INIT(0xFEE9);
/* d44bc439-abfd-45a2-b575-925416129600 (little-endian 128-bit) */
static const ble_uuid128_t k_uuid_zhiyun_write = BLE_UUID128_INIT(
    0x00, 0x96, 0x12, 0x16, 0x54, 0x92, 0x75, 0xB5,
    0xA2, 0x45, 0xFD, 0xAB, 0x39, 0xC4, 0x4B, 0xD4
);

static const ble_uuid16_t k_uuid_sis_svc   = BLE_UUID16_INIT(0xA002);
static const ble_uuid16_t k_uuid_sis_write = BLE_UUID16_INIT(0xC304);

/* Nordic UART: 6E400001-B5A3-F393-E0A9-E50E24DCCA9E / 6E400002-... */
static const ble_uuid128_t k_uuid_nor_svc = BLE_UUID128_INIT(
    0x9E, 0xCA, 0xDC, 0x24, 0x0E, 0xE5, 0xA9, 0xE0,
    0x93, 0xF3, 0xA3, 0xB5, 0x01, 0x00, 0x40, 0x6E
);
static const ble_uuid128_t k_uuid_nor_write = BLE_UUID128_INIT(
    0x9E, 0xCA, 0xDC, 0x24, 0x0E, 0xE5, 0xA9, 0xE0,
    0x93, 0xF3, 0xA3, 0xB5, 0x02, 0x00, 0x40, 0x6E
);

/* ========================================================================= */
/* 全局状态与灯具连接池                                                       */
/* ========================================================================= */

typedef enum {
    PEER_BRAND_NONE        = 0,
    PEER_BRAND_GODOX_MESH  = 1,
    PEER_BRAND_ZHIYUN_ZYBL = 2,
    PEER_BRAND_SIDANDE_SIS = 3,
    PEER_BRAND_SIDANDE_NOR = 4
} peer_brand_t;

typedef struct {
    bool         in_use;
    bool         connected;
    peer_brand_t brand;
    bool         is_lcp;
    ble_addr_t   addr;
    uint16_t     conn_handle;
    uint16_t     svc_start_handle;
    uint16_t     svc_end_handle;
    uint16_t     write_val_handle;
    char         name[20];
} light_peer_t;

static light_peer_t s_peers[MAX_LIGHT_PEERS];

/* Peripheral 连接句柄与属性句柄 */
static uint8_t  s_own_addr_type = BLE_OWN_ADDR_PUBLIC;
static uint16_t s_app_conn_handle = BLE_HS_CONN_HANDLE_NONE;
static uint16_t s_fff4_val_handle = 0;
static uint16_t s_fec8_val_handle = 0;
static bool     s_fff4_notify_en = false;
static bool     s_fec8_notify_en = false;
static char     s_ble_name[10] = "GDBH-E32C";

/* 三品牌编码运行时状态 */
static godox_mesh_ctx_t s_godox_mesh;
static uint32_t s_godox_seq = 0x000100U;
static uint16_t s_zhiyun_seq = 1U;
static uint8_t  s_inkee_seq  = 1U;
static uint16_t s_zhiyun_last_cct = 0U;
static bool     s_godox_v3_flash_mode = true;

/* 跨任务 UART -> BLE 调度队列 */
static QueueHandle_t s_x3_evt_queue = NULL;

/* 前向声明 */
static void start_peripheral_adv(void);
static void start_central_scan(void);
static int  gap_event_cb(struct ble_gap_event *event, void *arg);

/* ========================================================================= */
/* 硬件引脚驱动：PA1 引闪脉冲与 UART1 发送                                   */
/* ========================================================================= */

static void pulse_x3pro_trig_pa1(void) {
    /* 产生 ~2ms 上升沿脉冲驱动 X3 Pro PA1 (EXTI1) 立即触发 2.4GHz 引闪 */
    gpio_set_level(X3P_TRIG_OUT_GPIO, 1);
    esp_rom_delay_us(2000);
    gpio_set_level(X3P_TRIG_OUT_GPIO, 0);
}

static void uart_send_to_x3pro(const uint8_t *buf, size_t len) {
    if (buf && len > 0U) {
        uart_write_bytes(X3P_UART_PORT, (const char *)buf, len);
    }
}

static void notify_app_fec8(const uint8_t *data, size_t len) {
    if (s_app_conn_handle == BLE_HS_CONN_HANDLE_NONE || !s_fec8_notify_en || !data || len == 0U) {
        return;
    }
    struct os_mbuf *om = ble_hs_mbuf_from_flat(data, (uint16_t)len);
    if (om) {
        ble_gatts_notify_custom(s_app_conn_handle, s_fec8_val_handle, om);
    }
}

static void notify_app_fff4(const char *ascii_msg) {
    if (s_app_conn_handle == BLE_HS_CONN_HANDLE_NONE || !s_fff4_notify_en || !ascii_msg) {
        return;
    }
    struct os_mbuf *om = ble_hs_mbuf_from_flat(ascii_msg, (uint16_t)strlen(ascii_msg));
    if (om) {
        ble_gatts_notify_custom(s_app_conn_handle, s_fff4_val_handle, om);
    }
}

/* ========================================================================= */
/* 神牛 BLE Mesh ADV Bearer (AD Type 0x2A) 无连接突发广播                     */
/* ========================================================================= */

static void godox_adv_bearer_burst(const uint8_t *adv_ad, size_t adv_len) {
    if (!adv_ad || adv_len == 0U || adv_len > 31U) {
        return;
    }
    /* 短暂停掉可连接广播，突发广播 AD Type 0x2A Mesh Message 60ms，然后立即恢复 Peripheral 广播 */
    ble_gap_adv_stop();

    if (ble_gap_adv_set_data(adv_ad, (int)adv_len) == 0) {
        struct ble_gap_adv_params adv_params;
        memset(&adv_params, 0, sizeof(adv_params));
        adv_params.conn_mode = BLE_GAP_CONN_MODE_NON;
        adv_params.disc_mode = BLE_GAP_DISC_MODE_NON;
        adv_params.itvl_min = BLE_GAP_ADV_FAST_INTERVAL1_MIN; /* ~20ms */
        adv_params.itvl_max = BLE_GAP_ADV_FAST_INTERVAL1_MIN;
        if (ble_gap_adv_start(s_own_addr_type, NULL, 60, &adv_params, gap_event_cb, NULL) == 0) {
            vTaskDelay(pdMS_TO_TICKS(65));
            ble_gap_adv_stop();
        }
    }

    if (s_app_conn_handle == BLE_HS_CONN_HANDLE_NONE) {
        start_peripheral_adv();
    }
}

static void fanout_godox_app_frame(const uint8_t *app_frame, size_t app_len) {
    uint8_t proxy_pdus[4][30];
    uint8_t proxy_lens[4] = {0};
    size_t count = godox_mesh_pack_proxy_pdus(
        &s_godox_mesh, app_frame, app_len, s_godox_seq, proxy_pdus, proxy_lens, 4
    );
    if (count == 0U) {
        return;
    }
    s_godox_seq = (s_godox_seq + (uint32_t)count) & 0xFFFFFFU;

    /* 1) 若已连接神牛 Proxy 节点 (0x1828/0x2ADD)，优先走 GATT Proxy WriteNoRsp */
    bool sent_proxy = false;
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (s_peers[i].connected && s_peers[i].brand == PEER_BRAND_GODOX_MESH && s_peers[i].write_val_handle != 0) {
            for (size_t k = 0; k < count; ++k) {
                ble_gattc_write_no_rsp_flat(s_peers[i].conn_handle, s_peers[i].write_val_handle, proxy_pdus[k], proxy_lens[k]);
            }
            sent_proxy = true;
        }
    }

    /* 2) 同时通过 ADV Bearer (AD Type 0x2A) 无连接广播洪泛，实现全组零连接毫秒级同步！ */
    if (!sent_proxy || count == 1U) {
        for (size_t k = 0; k < count; ++k) {
            uint8_t adv_buf[31];
            size_t adv_len = godox_mesh_proxy_to_adv_bearer(proxy_pdus[k], proxy_lens[k], adv_buf, sizeof(adv_buf));
            if (adv_len > 0U) {
                godox_adv_bearer_burst(adv_buf, adv_len);
            }
        }
    }
}

static void fanout_write_brand(peer_brand_t brand, const uint8_t *data, size_t len, bool with_rsp) {
    if (!data || len == 0U) {
        return;
    }
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (s_peers[i].connected && s_peers[i].brand == brand && s_peers[i].write_val_handle != 0) {
            if (with_rsp) {
                ble_gattc_write_flat(s_peers[i].conn_handle, s_peers[i].write_val_handle, data, (uint16_t)len, NULL, NULL);
            } else {
                ble_gattc_write_no_rsp_flat(s_peers[i].conn_handle, s_peers[i].write_val_handle, data, (uint16_t)len);
            }
        }
    }
}

/* ========================================================================= */
/* 响应 X3 Pro 0xF0 0xB8 (快门脉冲) 与 0xF0 0xBA (时间轴驱动)                 */
/* ========================================================================= */

static uint16_t clamp_u16(uint16_t v, uint16_t lo, uint16_t hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static void dispatch_flash_pulse_b8(const x3p_evt_flash_pulse_t *evt) {
    bool rising = (evt->phase == 1U);
    uint16_t kelvin = (evt->cct_100k >= 0x12U) ? (uint16_t)evt->cct_100k * 100U : 5600U;
    uint8_t buf[32];

    ESP_LOGI(TAG, "0xB8 Pulse [%s] cmd=0x%02X mask=0x%02X gid=0x%02X dim=%u cct=%uK mode=%u",
             rising ? "FIRE" : "RESTORE", evt->fire_cmd, evt->brand_mask, evt->gid, evt->dim, kelvin, evt->mode);

    /* 1) 神牛 BLE Mesh (phase=1 触发 V3 0xF7 单次闪光或 V2 脉冲；phase=0 直接用帧内 dim/cct 回暗) */
    if (evt->brand_mask & X3P_BRAND_MASK_GODOX_MESH) {
        size_t n = 0;
        if (rising && s_godox_v3_flash_mode) {
            n = godox_encode_fx_v3_flash(
                evt->dim, 0, 100, GODOX_FX_TRIG_FIRE_ONCE, 1, 0, (uint16_t)(kelvin / 100U), 50, buf, sizeof(buf)
            );
        } else {
            n = godox_encode_cct(evt->dim, 0, kelvin, 0, false, 0, buf, sizeof(buf));
        }
        if (n > 0U) {
            fanout_godox_app_frame(buf, n);
        }
    }

    /* 2) 智云 ZYBL (0xFEE9): 仅在色温变化时发 0x1002，再发 19B 极速亮度帧 0x1001 */
    if (evt->brand_mask & X3P_BRAND_MASK_ZHIYUN_ZYBL) {
        uint16_t zk = clamp_u16(kelvin, 2500U, 10000U);
        if ((rising || evt->dim > 0U) && s_zhiyun_last_cct != zk) {
            size_t nc = zybl_encode_cct(zk, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            fanout_write_brand(PEER_BRAND_ZHIYUN_ZYBL, buf, nc, true);
            s_zhiyun_last_cct = zk;
        }
        size_t nb = zybl_encode_brightness((float)evt->dim, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
        fanout_write_brand(PEER_BRAND_ZHIYUN_ZYBL, buf, nb, true);
    }

    /* 3) 斯丹德 SIS (0xA002 / 0xC304): 直接使用 STM32U5 0xB8 自包含的 dim & cct */
    if (evt->brand_mask & X3P_BRAND_MASK_SIDANDE_SIS) {
        uint16_t sk = clamp_u16(kelvin, 2500U, 9900U);
        for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
            if (s_peers[i].connected && s_peers[i].brand == PEER_BRAND_SIDANDE_SIS && s_peers[i].write_val_handle != 0) {
                size_t ns = sis_encode_cct(evt->dim, sk, 0, s_peers[i].is_lcp, buf, sizeof(buf));
                if (ns > 0U) {
                    ble_gattc_write_no_rsp_flat(s_peers[i].conn_handle, s_peers[i].write_val_handle, buf, (uint16_t)ns);
                }
            }
        }
    }

    /* 4) 斯丹德 Nor_Photo (NUS 6E400002) */
    if (evt->brand_mask & X3P_BRAND_MASK_SIDANDE_NOR) {
        size_t n1 = nor_encode_frame(0x05U, evt->dim, buf, sizeof(buf));
        fanout_write_brand(PEER_BRAND_SIDANDE_NOR, buf, n1, false);
    }

    /* 5) 影器 INKEE Gold Crow (无连接 BLE 广播 0x004E) */
    if (evt->brand_mask & X3P_BRAND_MASK_INKEE_GC) {
        uint8_t ad[INKEE_AD_PDU_LEN];
        if (rising) {
            size_t nc = inkee_encode_cct(kelvin, NULL, 1U, s_inkee_seq++, ad, sizeof(ad));
            if (nc > 0U) { godox_adv_bearer_burst(ad, nc); }
        }
        size_t nb = inkee_encode_brightness(evt->dim, NULL, 1U, s_inkee_seq++, ad, sizeof(ad));
        if (nb > 0U) { godox_adv_bearer_burst(ad, nb); }
    }
}

static void dispatch_timeline_drive_ba(const x3p_evt_timeline_drive_t *evt) {
    uint16_t kelvin = (evt->cct_100k >= 0x12U) ? (uint16_t)evt->cct_100k * 100U : 5600U;
    uint8_t buf[32];

    /* 1) 神牛 BLE Mesh */
    if (evt->brand_mask & X3P_BRAND_MASK_GODOX_MESH) {
        size_t n = 0;
        if (evt->mode == X3P_MODE_OFF || evt->dim == 0U) {
            n = godox_encode_power(false, buf, sizeof(buf));
        } else if (evt->mode == X3P_MODE_CCT) {
            n = godox_encode_cct(evt->dim, 0, kelvin, 0, false, 0, buf, sizeof(buf));
        } else if (evt->mode == X3P_MODE_HSI) {
            n = godox_encode_hsi(evt->dim, 0, evt->hue, evt->sat, 0, buf, sizeof(buf));
        } else {
            uint8_t spd = evt->fx_sub ? (uint8_t)((evt->fx_sub * 10U <= 100U) ? evt->fx_sub * 10U : 100U) : 50U;
            n = godox_encode_fx_v3_flash(evt->dim, 0, spd,
                                         GODOX_FX_TRIG_AUTO, 1, 0, (uint16_t)(kelvin / 100U), 50, buf, sizeof(buf));
        }
        if (n > 0U) {
            fanout_godox_app_frame(buf, n);
        }
    }

    /* 2) 智云 ZYBL */
    if (evt->brand_mask & X3P_BRAND_MASK_ZHIYUN_ZYBL) {
        if (evt->mode == X3P_MODE_OFF || evt->dim == 0U) {
            size_t n = zybl_encode_brightness(0.0f, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            fanout_write_brand(PEER_BRAND_ZHIYUN_ZYBL, buf, n, true);
        } else if (evt->mode == X3P_MODE_CCT) {
            uint16_t zk = clamp_u16(kelvin, 2500U, 10000U);
            size_t nc = zybl_encode_cct(zk, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            fanout_write_brand(PEER_BRAND_ZHIYUN_ZYBL, buf, nc, true);
            s_zhiyun_last_cct = zk;
            size_t nb = zybl_encode_brightness((float)evt->dim, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            fanout_write_brand(PEER_BRAND_ZHIYUN_ZYBL, buf, nb, true);
        } else if (evt->mode == X3P_MODE_HSI) {
            size_t nh = zybl_encode_hsi((float)evt->hue, (float)evt->sat, evt->dim, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            fanout_write_brand(PEER_BRAND_ZHIYUN_ZYBL, buf, nh, true);
        }
    }

    /* 3) 斯丹德 SIS */
    if (evt->brand_mask & X3P_BRAND_MASK_SIDANDE_SIS) {
        uint16_t sk = clamp_u16(kelvin, 2500U, 9900U);
        for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
            if (!s_peers[i].connected || s_peers[i].brand != PEER_BRAND_SIDANDE_SIS || s_peers[i].write_val_handle == 0) {
                continue;
            }
            size_t ns = 0;
            if (evt->mode == X3P_MODE_OFF || evt->dim == 0U) {
                ns = sis_encode_cct(0, sk, 0, s_peers[i].is_lcp, buf, sizeof(buf));
            } else if (evt->mode == X3P_MODE_CCT) {
                ns = sis_encode_cct(evt->dim, sk, 0, s_peers[i].is_lcp, buf, sizeof(buf));
            } else if (evt->mode == X3P_MODE_HSI) {
                ns = sis_encode_hsi(evt->dim, evt->hue, evt->sat, s_peers[i].is_lcp, buf, sizeof(buf));
            } else if (evt->fx_grp == 4U && evt->fx_sub >= 1U && evt->fx_sub <= 10U && s_peers[i].is_lcp) {
                const uint8_t rb[2] = {0, 2};
                ns = sis_encode_custom_flow(evt->dim, rb, 2, 3, evt->fx_sub, 0, buf, sizeof(buf));
            } else {
                uint8_t grp = (evt->fx_grp >= 1U && evt->fx_grp <= 9U) ? evt->fx_grp : 1U;
                uint8_t sub = (evt->fx_sub >= 1U && evt->fx_sub <= 4U) ? evt->fx_sub : 1U;
                ns = sis_encode_fx(evt->dim, grp, sub, s_peers[i].is_lcp, buf, sizeof(buf));
            }
            if (ns > 0U) {
                ble_gattc_write_no_rsp_flat(s_peers[i].conn_handle, s_peers[i].write_val_handle, buf, (uint16_t)ns);
            }
        }
    }

    /* 4) 斯丹德 Nor_Photo */
    if (evt->brand_mask & X3P_BRAND_MASK_SIDANDE_NOR) {
        size_t n = nor_encode_frame(0x05U, (evt->mode == X3P_MODE_OFF) ? 0U : evt->dim, buf, sizeof(buf));
        fanout_write_brand(PEER_BRAND_SIDANDE_NOR, buf, n, false);
    }

    /* 5) 影器 INKEE Gold Crow (无连接 BLE 广播 0x004E) */
    if (evt->brand_mask & X3P_BRAND_MASK_INKEE_GC) {
        uint8_t ad[INKEE_AD_PDU_LEN];
        size_t n = 0;
        if (evt->mode == X3P_MODE_OFF) {
            n = inkee_encode_power(false, NULL, 1U, s_inkee_seq++, ad, sizeof(ad));
            if (n > 0U) { godox_adv_bearer_burst(ad, n); }
        } else if (evt->dim == 0U) {
            n = inkee_encode_brightness(0U, NULL, 1U, s_inkee_seq++, ad, sizeof(ad));
            if (n > 0U) { godox_adv_bearer_burst(ad, n); }
        } else if (evt->mode == X3P_MODE_HSI) {
            n = inkee_encode_hsi(evt->hue, evt->sat, evt->dim, NULL, 1U, s_inkee_seq++, ad, sizeof(ad));
            if (n > 0U) { godox_adv_bearer_burst(ad, n); }
        } else if (evt->mode == X3P_MODE_FX) {
            uint8_t fid = evt->fx_grp ? evt->fx_grp : 1U;
            uint8_t spd = evt->fx_sub ? (uint8_t)((evt->fx_sub * 10U <= 100U) ? evt->fx_sub * 10U : 100U) : 50U;
            n = inkee_encode_fx(fid, spd, evt->dim, NULL, 1U, s_inkee_seq++, ad, sizeof(ad));
            if (n > 0U) { godox_adv_bearer_burst(ad, n); }
        } else {
            n = inkee_encode_cct(kelvin, NULL, 1U, s_inkee_seq++, ad, sizeof(ad));
            if (n > 0U) { godox_adv_bearer_burst(ad, n); }
            n = inkee_encode_brightness(evt->dim, NULL, 1U, s_inkee_seq++, ad, sizeof(ad));
            if (n > 0U) { godox_adv_bearer_burst(ad, n); }
        }
    }
}

/* ========================================================================= */
/* Peripheral GATT Server 回调 (0xFFF0 + 0xFEC0 原厂完全兼容)                 */
/* ========================================================================= */

static int gatt_svr_access_cb(uint16_t conn_handle, uint16_t attr_handle,
                              struct ble_gatt_access_ctxt *ctxt, void *arg) {
    (void)conn_handle;
    (void)attr_handle;
    (void)arg;
    if (ctxt->op != BLE_GATT_ACCESS_OP_WRITE_CHR) {
        return 0;
    }

    uint8_t rx[64];
    uint16_t rx_len = 0;
    int rc = ble_hs_mbuf_to_flat(ctxt->om, rx, sizeof(rx) - 1U, &rx_len);
    if (rc != 0 || rx_len == 0U) {
        return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
    }

    const ble_uuid_t *uuid = ctxt->chr->uuid;
    if (ble_uuid_cmp(uuid, &k_uuid_chr_fff1.u) == 0) {
        rx[rx_len] = '\0';
        const char *str = (const char *)rx;
        if (strstr(str, ",Test") != NULL) {
            ESP_LOGI(TAG, "App 0xFFF1 Test Fire -> 触发 PA1 硬件脉冲");
            pulse_x3pro_trig_pa1();
        } else if (strstr(str, ",Psub,") != NULL) {
            ESP_LOGI(TAG, "App 0xFFF1 密码认证通过 -> 回复 PWOK");
            notify_app_fff4("PWOK,250000000000");
        } else if (strstr(str, ",Sync") != NULL) {
            ESP_LOGD(TAG, "App 0xFFF1 Sync 收到");
        }
        return 0;
    }

    if (ble_uuid_cmp(uuid, &k_uuid_chr_fec7.u) == 0) {
        /* 拦截校验并透传 0xF0 帧给 X3 Pro STM32U5 (红雷 #4: 扩展帧严格 LEN<=16) */
        if (rx_len >= 4U && rx[0] == X3P_FRAME_HEADER) {
            uint8_t cmd = rx[1];
            uint8_t plen = rx[2];
            if (cmd >= 0xB0U && cmd <= 0xBFU && plen > X3P_EXT_MAX_PAYLOAD_LEN) {
                ESP_LOGW(TAG, "拒绝非法超长扩展帧 cmd=0x%02X len=%u (>16)", cmd, plen);
                return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
            }
        }
        uart_send_to_x3pro(rx, rx_len);
        return 0;
    }
    return 0;
}

static const struct ble_gatt_svc_def k_gatt_svcs[] = {
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &k_uuid_svc_fff0.u,
        .characteristics = (struct ble_gatt_chr_def[]) {
            {
                .uuid = &k_uuid_chr_fff1.u,
                .access_cb = gatt_svr_access_cb,
                .flags = BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_WRITE_NO_RSP,
            },
            {
                .uuid = &k_uuid_chr_fff4.u,
                .access_cb = gatt_svr_access_cb,
                .val_handle = &s_fff4_val_handle,
                .flags = BLE_GATT_CHR_F_NOTIFY,
            },
            {0}
        }
    },
    {
        .type = BLE_GATT_SVC_TYPE_PRIMARY,
        .uuid = &k_uuid_svc_fec0.u,
        .characteristics = (struct ble_gatt_chr_def[]) {
            {
                .uuid = &k_uuid_chr_fec7.u,
                .access_cb = gatt_svr_access_cb,
                .flags = BLE_GATT_CHR_F_WRITE | BLE_GATT_CHR_F_WRITE_NO_RSP,
            },
            {
                .uuid = &k_uuid_chr_fec8.u,
                .access_cb = gatt_svr_access_cb,
                .val_handle = &s_fec8_val_handle,
                .flags = BLE_GATT_CHR_F_NOTIFY | BLE_GATT_CHR_F_INDICATE,
            },
            {0}
        }
    },
    {0}
};

/* ========================================================================= */
/* Central GATT 特征发现与自动连接三品牌常亮灯                               */
/* ========================================================================= */

static light_peer_t *find_peer_by_conn(uint16_t conn_handle) {
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (s_peers[i].in_use && s_peers[i].conn_handle == conn_handle) {
            return &s_peers[i];
        }
    }
    return NULL;
}

static int gatt_chr_disc_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                            const struct ble_gatt_chr *chr, void *arg) {
    (void)arg;
    light_peer_t *peer = find_peer_by_conn(conn_handle);
    if (!peer || error->status != 0 || !chr) {
        return 0;
    }
    const ble_uuid_t *target_uuid = NULL;
    if (peer->brand == PEER_BRAND_GODOX_MESH) {
        target_uuid = &k_uuid_godox_proxy_in.u;
    } else if (peer->brand == PEER_BRAND_ZHIYUN_ZYBL) {
        target_uuid = &k_uuid_zhiyun_write.u;
    } else if (peer->brand == PEER_BRAND_SIDANDE_SIS) {
        target_uuid = &k_uuid_sis_write.u;
    } else if (peer->brand == PEER_BRAND_SIDANDE_NOR) {
        target_uuid = &k_uuid_nor_write.u;
    }
    if (target_uuid && ble_uuid_cmp(&chr->uuid.u, target_uuid) == 0) {
        peer->write_val_handle = chr->val_handle;
        ESP_LOGI(TAG, "灯具 [%s] 写句柄已就绪: handle=0x%04X", peer->name, chr->val_handle);
    }
    return 0;
}

static int gatt_svc_disc_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                            const struct ble_gatt_svc *service, void *arg) {
    (void)arg;
    light_peer_t *peer = find_peer_by_conn(conn_handle);
    if (!peer) {
        return 0;
    }
    if (error->status == 0 && service) {
        peer->svc_start_handle = service->start_handle;
        peer->svc_end_handle = service->end_handle;
    } else if (error->status == BLE_HS_EDONE && peer->svc_start_handle != 0) {
        ble_gattc_disc_all_chrs(conn_handle, peer->svc_start_handle, peer->svc_end_handle, gatt_chr_disc_cb, NULL);
    }
    return 0;
}

static void try_connect_discovered_light(const struct ble_gap_disc_desc *disc) {
    struct ble_hs_adv_fields fields;
    if (ble_hs_adv_parse_fields(&fields, disc->data, disc->length_data) != 0) {
        return;
    }
    if (!fields.name || fields.name_len == 0) {
        return;
    }

    char name[20] = {0};
    size_t copy_len = (fields.name_len < sizeof(name) - 1U) ? fields.name_len : (sizeof(name) - 1U);
    memcpy(name, fields.name, copy_len);

    peer_brand_t brand = PEER_BRAND_NONE;
    bool is_lcp = false;
    if (strcmp(name, "GD_LED") == 0) {
        brand = PEER_BRAND_GODOX_MESH;
    } else if (strncmp(name, "PL", 2) == 0) {
        brand = PEER_BRAND_ZHIYUN_ZYBL;
    } else if (strncmp(name, "SIS", 3) == 0) {
        brand = PEER_BRAND_SIDANDE_SIS;
        is_lcp = (copy_len >= 9U && strncmp(&name[3], "FS", 2) == 0 && strncmp(&name[6], "LCP", 3) == 0);
    } else if (strncmp(name, "Nor_Photo", 9) == 0) {
        brand = PEER_BRAND_SIDANDE_NOR;
    } else {
        return;
    }

    int free_slot = -1;
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (s_peers[i].in_use && memcmp(&s_peers[i].addr, &disc->addr, sizeof(ble_addr_t)) == 0) {
            return; /* 已在连接池中 */
        }
        if (!s_peers[i].in_use && free_slot < 0) {
            free_slot = i;
        }
    }
    if (free_slot < 0) {
        return;
    }

    ble_gap_disc_cancel();
    memset(&s_peers[free_slot], 0, sizeof(light_peer_t));
    s_peers[free_slot].in_use = true;
    s_peers[free_slot].brand = brand;
    s_peers[free_slot].is_lcp = is_lcp;
    s_peers[free_slot].addr = disc->addr;
    s_peers[free_slot].conn_handle = BLE_HS_CONN_HANDLE_NONE;
    memcpy(s_peers[free_slot].name, name, sizeof(name));

    ESP_LOGI(TAG, "发现三品牌灯具 [%s] (brand=%d), 发起 Central 连接...", name, (int)brand);
    if (ble_gap_connect(s_own_addr_type, &disc->addr, 5000, NULL, gap_event_cb, &s_peers[free_slot]) != 0) {
        s_peers[free_slot].in_use = false;
        start_central_scan();
    }
}

/* ========================================================================= */
/* GAP 事件处理（统一管理 Peripheral + Central 双角色）                       */
/* ========================================================================= */

static int gap_event_cb(struct ble_gap_event *event, void *arg) {
    switch (event->type) {
        case BLE_GAP_EVENT_DISC:
            try_connect_discovered_light(&event->disc);
            return 0;

        case BLE_GAP_EVENT_CONNECT:
            if (arg != NULL) {
                /* Central 连接到三品牌常亮灯 */
                light_peer_t *peer = (light_peer_t *)arg;
                if (event->connect.status == 0) {
                    peer->connected = true;
                    peer->conn_handle = event->connect.conn_handle;
                    const ble_uuid_t *svc_uuid = NULL;
                    if (peer->brand == PEER_BRAND_GODOX_MESH) svc_uuid = &k_uuid_godox_proxy_svc.u;
                    else if (peer->brand == PEER_BRAND_ZHIYUN_ZYBL) svc_uuid = &k_uuid_zhiyun_svc.u;
                    else if (peer->brand == PEER_BRAND_SIDANDE_SIS) svc_uuid = &k_uuid_sis_svc.u;
                    else if (peer->brand == PEER_BRAND_SIDANDE_NOR) svc_uuid = &k_uuid_nor_svc.u;
                    if (svc_uuid) {
                        ble_gattc_disc_svc_by_uuid(peer->conn_handle, svc_uuid, gatt_svc_disc_cb, NULL);
                    }
                } else {
                    peer->in_use = false;
                }
                start_central_scan();
            } else {
                /* Peripheral: 手机 App / PC 网关连接上来 */
                if (event->connect.status == 0) {
                    s_app_conn_handle = event->connect.conn_handle;
                    ESP_LOGI(TAG, "上位机/Godox Flash App 已连接 (handle=%u)", s_app_conn_handle);
                } else {
                    start_peripheral_adv();
                }
            }
            return 0;

        case BLE_GAP_EVENT_DISCONNECT:
            if (event->disconnect.conn.conn_handle == s_app_conn_handle) {
                s_app_conn_handle = BLE_HS_CONN_HANDLE_NONE;
                s_fff4_notify_en = false;
                s_fec8_notify_en = false;
                ESP_LOGI(TAG, "上位机已断开，恢复 Peripheral 广播");
                start_peripheral_adv();
            } else {
                light_peer_t *peer = find_peer_by_conn(event->disconnect.conn.conn_handle);
                if (peer) {
                    ESP_LOGI(TAG, "灯具 [%s] 已断开，释放槽位", peer->name);
                    memset(peer, 0, sizeof(*peer));
                    start_central_scan();
                }
            }
            return 0;

        case BLE_GAP_EVENT_SUBSCRIBE:
            if (event->subscribe.attr_handle == s_fff4_val_handle) {
                s_fff4_notify_en = (event->subscribe.cur_notify != 0);
            } else if (event->subscribe.attr_handle == s_fec8_val_handle) {
                s_fec8_notify_en = (event->subscribe.cur_notify != 0 || event->subscribe.cur_indicate != 0);
            }
            return 0;

        default:
            return 0;
    }
}

static void start_peripheral_adv(void) {
    struct ble_hs_adv_fields fields;
    memset(&fields, 0, sizeof(fields));
    fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    fields.name = (uint8_t *)s_ble_name;
    fields.name_len = (uint8_t)strlen(s_ble_name);
    fields.name_is_complete = 1;
    fields.uuids16 = (ble_uuid16_t[]) { BLE_UUID16_INIT(0xFFF0), BLE_UUID16_INIT(0xFEC0) };
    fields.num_uuids16 = 2;
    fields.uuids16_is_complete = 1;

    if (ble_gap_adv_set_fields(&fields) != 0) {
        return;
    }
    struct ble_gap_adv_params adv_params;
    memset(&adv_params, 0, sizeof(adv_params));
    adv_params.conn_mode = BLE_GAP_CONN_MODE_UND;
    adv_params.disc_mode = BLE_GAP_DISC_MODE_GEN;
    ble_gap_adv_start(s_own_addr_type, NULL, BLE_HS_FOREVER, &adv_params, gap_event_cb, NULL);
}

static void start_central_scan(void) {
    struct ble_gap_disc_params disc_params;
    memset(&disc_params, 0, sizeof(disc_params));
    disc_params.passive = 0;
    disc_params.filter_duplicates = 1;
    disc_params.itvl = 0x0060;
    disc_params.window = 0x0030;
    ble_gap_disc(s_own_addr_type, 10000, &disc_params, gap_event_cb, NULL);
}

static void ble_on_sync(void) {
    uint8_t addr_val[6] = {0};
    if (ble_hs_id_infer_auto(0, &s_own_addr_type) == 0 &&
        ble_hs_id_copy_addr(s_own_addr_type, addr_val, NULL) == 0) {
        snprintf(s_ble_name, sizeof(s_ble_name), "GDBH-%02X%02X", addr_val[1], addr_val[0]);
    }
    ble_svc_gap_device_name_set(s_ble_name);
    ESP_LOGI(TAG, "NimBLE 就绪, 蓝牙名: %s", s_ble_name);
    start_peripheral_adv();
    start_central_scan();
}

static void nimble_host_task(void *param) {
    (void)param;
    nimble_port_run();
    nimble_port_freertos_deinit();
}

/* ========================================================================= */
/* UART1 接收任务 & 三品牌事件扇出任务                                       */
/* ========================================================================= */

static void uart_rx_task(void *param) {
    (void)param;
    x3p_uart_parser_t parser;
    x3p_uart_parser_init(&parser, X3P_ROLE_COPROCESSOR);
    uint8_t rx_chunk[64];
    x3p_frame_t frame;

    while (true) {
        int n = uart_read_bytes(X3P_UART_PORT, rx_chunk, sizeof(rx_chunk), pdMS_TO_TICKS(10));
        for (int i = 0; i < n; ++i) {
            if (x3p_uart_parser_feed_byte(&parser, rx_chunk[i], &frame)) {
                xQueueSend(s_x3_evt_queue, &frame, 0);
            }
        }
    }
}

static void bridge_dispatch_task(void *param) {
    (void)param;
    x3p_frame_t frame;
    uint8_t tx_buf[32];

    while (true) {
        if (xQueueReceive(s_x3_evt_queue, &frame, portMAX_DELAY) != pdTRUE) {
            continue;
        }
        if (frame.is_ack) {
            size_t n = x3p_uart_encode_ack(frame.cmd, tx_buf, sizeof(tx_buf));
            notify_app_fec8(tx_buf, n);
            continue;
        }

        if (frame.cmd == X3P_CMD_MODULE_CTRL && frame.len == 1U) {
            if (frame.payload[0] == 0x06U) {
                /* X3 Pro 开机轮询查名 (F0 E1 01 06 04) -> 回复 0xC1 9B 名称 */
                size_t n = x3p_uart_encode_c1_name(s_ble_name, tx_buf, sizeof(tx_buf));
                uart_send_to_x3pro(tx_buf, n);
            } else if (frame.payload[0] == 0x05U) {
                /* X3 Pro 重置绑定 (F0 E1 01 05 E6) -> 回 2B 确认 F0 E1 */
                size_t n = x3p_uart_encode_ack(X3P_CMD_MODULE_CTRL, tx_buf, sizeof(tx_buf));
                uart_send_to_x3pro(tx_buf, n);
                if (s_app_conn_handle != BLE_HS_CONN_HANDLE_NONE) {
                    ble_gap_terminate(s_app_conn_handle, BLE_ERR_REM_USER_CONN_TERM);
                }
            }
            continue;
        }

        /* 先将完整扩展上报帧同步给手机/上位机 (0xFEC8 Notify) */
        size_t enc_n = x3p_uart_encode_frame(frame.cmd, frame.payload, frame.len, tx_buf, sizeof(tx_buf));
        if (enc_n > 0U) {
            notify_app_fec8(tx_buf, enc_n);
        }

        if (frame.cmd == X3P_CMD_EVENT_FLASH_PULSE) {
            x3p_evt_flash_pulse_t evt;
            if (x3p_decode_b8_flash_pulse(frame.payload, frame.len, &evt)) {
                dispatch_flash_pulse_b8(&evt);
            }
        } else if (frame.cmd == X3P_CMD_EVENT_TIMELINE_DRIVE) {
            x3p_evt_timeline_drive_t evt;
            if (x3p_decode_ba_timeline_drive(frame.payload, frame.len, &evt)) {
                dispatch_timeline_drive_ba(&evt);
            }
        }
    }
}

void app_main(void) {
    esp_err_t ret = nvs_flash_init();
    if (ret == ESP_ERR_NVS_NO_FREE_PAGES || ret == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ESP_ERROR_CHECK(nvs_flash_init());
    }

    /* 1. 初始化神牛默认 Mesh 密钥上下文（实机可通过 NVS 覆盖为 GodoxLight.db 密钥） */
    static const uint8_t k_default_net_key[16] = {
        0xBC,0x6B,0xF9,0x9F,0x84,0x0F,0x9C,0xA3,0x79,0x56,0x24,0x68,0xA1,0x10,0xD2,0xA9
    };
    static const uint8_t k_default_app_key[16] = {
        0x9F,0x36,0x0E,0x3D,0x7D,0x27,0xA7,0xE9,0xAA,0x56,0xAB,0x73,0x42,0xF1,0xE3,0xE4
    };
    godox_mesh_ctx_init(&s_godox_mesh, k_default_net_key, k_default_app_key, 0U, 0x00F0U, 0xC001U, 10U);

    /* 2. 初始化硬件 GPIO：TRIG_OUT (PA1) 与 EN_SENSE (PC3) */
    gpio_config_t out_cfg = {
        .pin_bit_mask = (1ULL << X3P_TRIG_OUT_GPIO),
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_ENABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    gpio_config(&out_cfg);
    gpio_set_level(X3P_TRIG_OUT_GPIO, 0);

    gpio_config_t in_cfg = {
        .pin_bit_mask = (1ULL << X3P_EN_SENSE_GPIO),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_ENABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    gpio_config(&in_cfg);

    /* 3. 初始化 UART1 (115200 8N1) 对接 X3 Pro USART2 (PA2/PA3) */
    uart_config_t uart_cfg = {
        .baud_rate = X3P_UART_BAUD,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    ESP_ERROR_CHECK(uart_driver_install(X3P_UART_PORT, 512, 512, 0, NULL, 0));
    ESP_ERROR_CHECK(uart_param_config(X3P_UART_PORT, &uart_cfg));
    ESP_ERROR_CHECK(uart_set_pin(X3P_UART_PORT, X3P_UART_TX_GPIO, X3P_UART_RX_GPIO, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE));

    /* 4. 创建跨任务队列并初始化 NimBLE 双角色协议栈 */
    s_x3_evt_queue = xQueueCreate(16, sizeof(x3p_frame_t));
    ESP_ERROR_CHECK(nimble_port_init());
    ble_hs_cfg.sync_cb = ble_on_sync;
    ble_svc_gap_init();
    ble_svc_gatt_init();
    ESP_ERROR_CHECK(ble_gatts_count_cfg(k_gatt_svcs));
    ESP_ERROR_CHECK(ble_gatts_add_svcs(k_gatt_svcs));

    xTaskCreate(uart_rx_task, "x3p_uart_rx", 3072, NULL, 12, NULL);
    xTaskCreate(bridge_dispatch_task, "x3p_dispatch", 4096, NULL, 10, NULL);
    nimble_port_freertos_init(nimble_host_task);

    ESP_LOGI(TAG, "X3 Pro 三品牌蓝牙协处理器启动完成 (UART1=%d bps)", X3P_UART_BAUD);
}
