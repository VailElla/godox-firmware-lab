/**
 * @file ble_engine.c
 * @brief NimBLE 5.0 双角色三品牌常亮灯引擎 + 引闪器分组绑定协同引擎 + 16 步时间轴 + NVS 持久化 (2.0.0-aurora)
 */

#include "dongle_core.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nvs.h"

#include "host/ble_hs.h"
#include "host/util/util.h"
#include "nimble/nimble_port.h"
#include "nimble/nimble_port_freertos.h"
#include "services/gap/ble_svc_gap.h"
#include "services/gatt/ble_svc_gatt.h"

static const char *TAG = "BLE_ENGINE";

#define NVS_NAMESPACE         "dongle_cfg"
#define NVS_KEY_MESH          "mesh_cfg"
#define NVS_KEY_FLASH         "flash_cfg"
#define NVS_KEY_BINDINGS      "grp_binds"
#define NVS_BINDINGS_MAGIC    0x41555242U /* "AURB" */
#define NVS_BINDINGS_VER      1U

typedef struct {
    uint32_t              magic;
    uint16_t              version;
    uint16_t              count;
    light_group_binding_t items[MAX_GROUP_BINDINGS];
} nvs_bindings_blob_t;

/* ========================================================================= */
/* 蓝牙 UUID 定义（100% 对齐三品牌及原厂 Godox Flash 规范）                   */
/* ========================================================================= */

static const ble_uuid16_t k_uuid_svc_fff0 = BLE_UUID16_INIT(0xFFF0);
static const ble_uuid16_t k_uuid_chr_fff1 = BLE_UUID16_INIT(0xFFF1);
static const ble_uuid16_t k_uuid_chr_fff4 = BLE_UUID16_INIT(0xFFF4);
static const ble_uuid16_t k_uuid_svc_fec0 = BLE_UUID16_INIT(0xFEC0);
static const ble_uuid16_t k_uuid_chr_fec7 = BLE_UUID16_INIT(0xFEC7);
static const ble_uuid16_t k_uuid_chr_fec8 = BLE_UUID16_INIT(0xFEC8);

static const ble_uuid16_t k_uuid_godox_proxy_svc = BLE_UUID16_INIT(0x1828);
static const ble_uuid16_t k_uuid_godox_proxy_in  = BLE_UUID16_INIT(0x2ADD);

static const ble_uuid16_t k_uuid_zhiyun_svc = BLE_UUID16_INIT(0xFEE9);
static const ble_uuid128_t k_uuid_zhiyun_write = BLE_UUID128_INIT(
    0x00, 0x96, 0x12, 0x16, 0x54, 0x92, 0x75, 0xB5,
    0xA2, 0x45, 0xFD, 0xAB, 0x39, 0xC4, 0x4B, 0xD4
);

static const ble_uuid16_t k_uuid_sis_svc   = BLE_UUID16_INIT(0xA002);
static const ble_uuid16_t k_uuid_sis_write = BLE_UUID16_INIT(0xC304);

static const ble_uuid128_t k_uuid_nor_svc = BLE_UUID128_INIT(
    0x9E, 0xCA, 0xDC, 0x24, 0x0E, 0xE5, 0xA9, 0xE0,
    0x93, 0xF3, 0xA3, 0xB5, 0x01, 0x00, 0x40, 0x6E
);
static const ble_uuid128_t k_uuid_nor_write = BLE_UUID128_INIT(
    0x9E, 0xCA, 0xDC, 0x24, 0x0E, 0xE5, 0xA9, 0xE0,
    0x93, 0xF3, 0xA3, 0xB5, 0x02, 0x00, 0x40, 0x6E
);

/* ========================================================================= */
/* 工作队列事件定义（所有耗时/异步 BLE 操作统一在 ble_worker_task 串行执行）  */
/* ========================================================================= */

typedef enum {
    WORK_DISPATCH_LIGHT = 1,
    WORK_DISPATCH_FLASH_EVENT,
    WORK_DISPATCH_TIMELINE_EVENT,
    WORK_DISPATCH_GROUP_STATE,
    WORK_SYNC_SINGLE_PEER,
    WORK_START_CONNECT,
    WORK_START_SCAN,
    WORK_SAVE_MESH_SEQ
} ble_work_type_t;

typedef struct {
    ble_work_type_t type;
    union {
        x3p_evt_flash_pulse_t    flash_evt;
        x3p_evt_timeline_drive_t tl_evt;
        uint8_t                  group_gid;
        uint8_t                  peer_mac[6];
        struct {
            ble_addr_t    addr;
            light_brand_t brand;
            bool          is_lcp;
            char          name[24];
        } conn;
        struct {
            uint32_t duration_ms;
            bool     auto_conn;
        } scan;
    } u;
} ble_work_msg_t;

/* ========================================================================= */
/* 内部全局状态                                                               */
/* ========================================================================= */

static SemaphoreHandle_t  s_mux = NULL;
static QueueHandle_t      s_work_q = NULL;
static esp_timer_handle_t s_tick_timer = NULL;

static ble_scan_item_t       s_scan_list[MAX_SCAN_RESULTS];
static ble_light_peer_t      s_peers[MAX_LIGHT_PEERS];
static light_group_state_t   s_groups[NUM_LIGHT_GROUPS];
static light_group_binding_t s_bindings[MAX_GROUP_BINDINGS];

static uint8_t  s_own_addr_type = BLE_OWN_ADDR_PUBLIC;
static bool     s_ble_synced = false;
static bool     s_scanning = false;
static bool     s_auto_connect_on_scan = false;
static bool     s_connecting_busy = false;
static uint16_t s_app_conn_handle = BLE_HS_CONN_HANDLE_NONE;
static uint16_t s_fff4_val_handle = 0;
static uint16_t s_fec8_val_handle = 0;
static bool     s_fff4_notify_en = false;
static bool     s_fec8_notify_en = false;

static godox_mesh_cfg_t  s_mesh_cfg;
static godox_mesh_ctx_t  s_godox_ctx;
static uint32_t          s_mesh_seq_dirty_cnt = 0;
static uint16_t          s_zhiyun_seq = 1U;
static uint8_t           s_inkee_seq  = 1U;
static uint16_t          s_zhiyun_last_cct = 0U;

static flash_sync_cfg_t   s_flash_cfg;
static light_live_state_t s_live_state;
static timeline_step_t    s_tl_steps[MAX_TIMELINE_STEPS];
static timeline_status_t  s_tl_status;

/* 本地闪光脉冲 5ms 倒计时 */
static volatile bool     s_local_flash_active = false;
static volatile uint32_t s_local_flash_rem_ticks = 0;
static volatile uint8_t  s_local_flash_gid = X3P_GID_NONE;
static uint8_t           s_tx_seq = 0;
static uint8_t           s_fire_cnt_u8 = 0;

/* BLE 0xFEC7 上行 Host 命令解析器 */
static x3p_uart_parser_t s_ble_host_parser;

/* 前向声明 */
static void start_peripheral_adv(void);
static int  gap_event_cb(struct ble_gap_event *event, void *arg);
static void start_scan_internal(uint32_t duration_ms, bool auto_connect);
static void load_preset_steps_locked(uint8_t preset_id);
static void apply_step_event_post(const timeline_step_t *st, uint8_t step_idx);
static void post_group_dispatch(uint8_t gid);

/* ========================================================================= */
/* 通用辅助函数                                                               */
/* ========================================================================= */

static uint16_t clamp_u16(uint16_t v, uint16_t lo, uint16_t hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static bool str_contains_ci(const char *hay, const char *needle) {
    if (!hay || !needle || !*needle) return false;
    size_t nlen = strlen(needle);
    for (const char *p = hay; *p; ++p) {
        size_t i = 0;
        while (i < nlen && p[i] && tolower((unsigned char)p[i]) == tolower((unsigned char)needle[i])) {
            ++i;
        }
        if (i == nlen) return true;
    }
    return false;
}

static bool str_starts_ci(const char *str, const char *prefix) {
    if (!str || !prefix) return false;
    while (*prefix) {
        if (!*str || tolower((unsigned char)*str) != tolower((unsigned char)*prefix)) {
            return false;
        }
        ++str;
        ++prefix;
    }
    return true;
}

const char *dongle_brand_name(light_brand_t brand) {
    switch (brand) {
        case BRAND_GODOX_MESH:  return "GODOX_MESH";
        case BRAND_ZHIYUN_ZYBL: return "ZHIYUN_ZYBL";
        case BRAND_SIDANDE_SIS: return "SIDANDE_SIS";
        case BRAND_SIDANDE_NOR: return "SIDANDE_NOR";
        default:                return "UNKNOWN";
    }
}

const char *dongle_policy_name(uint8_t policy) {
    switch (policy) {
        case SYNC_POLICY_FOLLOW_CONTINUOUS: return "follow";
        case SYNC_POLICY_FLASH_SYNC:        return "flash";
        case SYNC_POLICY_HYBRID_BOTH:       return "hybrid";
        default:                            return "hybrid";
    }
}

uint8_t dongle_parse_gid_str(const char *str) {
    if (!str || !str[0]) return X3P_GID_NONE;
    if (strcasecmp(str, "ALL") == 0) return X3P_GID_ALL;
    if (strcasecmp(str, "NONE") == 0 || strcmp(str, "-") == 0) return X3P_GID_NONE;
    if (str[1] == '\0') {
        char c = (char)toupper((unsigned char)str[0]);
        if (c >= 'A' && c <= 'F') return (uint8_t)(0x0AU + (c - 'A'));
        if (c >= '0' && c <= '9') return (uint8_t)(c - '0');
    }
    char *end = NULL;
    unsigned long v = strtoul(str, &end, 0);
    if (end && *end == '\0' && v <= 0xFFUL) {
        uint8_t g = (uint8_t)v;
        if (x3p_gid_to_idx(g) >= 0 || g == X3P_GID_ALL || g == X3P_GID_NONE) {
            return g;
        }
    }
    return X3P_GID_NONE;
}

void dongle_format_mac(const uint8_t val[6], char out[18]) {
    snprintf(out, 18, "%02X:%02X:%02X:%02X:%02X:%02X",
             val[5], val[4], val[3], val[2], val[1], val[0]);
}

bool dongle_parse_mac(const char *str, uint8_t out[6]) {
    unsigned int b[6] = {0};
    if (!str || !out) return false;
    if (sscanf(str, "%2x:%2x:%2x:%2x:%2x:%2x",
               &b[5], &b[4], &b[3], &b[2], &b[1], &b[0]) != 6) {
        if (sscanf(str, "%2x-%2x-%2x-%2x-%2x-%2x",
                   &b[5], &b[4], &b[3], &b[2], &b[1], &b[0]) != 6) {
            return false;
        }
    }
    for (int i = 0; i < 6; ++i) {
        out[i] = (uint8_t)b[i];
    }
    return true;
}

static int hex_nibble(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

bool dongle_parse_hex(const char *hex, uint8_t *out, size_t out_len) {
    if (!hex || !out || out_len == 0U) return false;
    size_t idx = 0;
    int hi = -1;
    for (const char *p = hex; *p && idx < out_len; ++p) {
        if (*p == ' ' || *p == ':' || *p == '-') continue;
        int v = hex_nibble(*p);
        if (v < 0) return false;
        if (hi < 0) {
            hi = v;
        } else {
            out[idx++] = (uint8_t)((hi << 4) | v);
            hi = -1;
        }
    }
    return (idx == out_len && hi < 0);
}

void dongle_format_hex(const uint8_t *in, size_t len, char *out, size_t out_cap) {
    if (!in || !out || out_cap < (len * 2U + 1U)) return;
    static const char k_hex[] = "0123456789ABCDEF";
    for (size_t i = 0; i < len; ++i) {
        out[i * 2U]      = k_hex[(in[i] >> 4) & 0x0FU];
        out[i * 2U + 1U] = k_hex[in[i] & 0x0FU];
    }
    out[len * 2U] = '\0';
}

void ble_engine_make_virtual_mesh_mac(uint16_t mesh_dst, uint8_t out_mac[6]) {
    if (!out_mac) return;
    /* 格式化显示为 C0:DE:00:00:HH:LL */
    out_mac[5] = 0xC0U;
    out_mac[4] = 0xDEU;
    out_mac[3] = 0x00U;
    out_mac[2] = 0x00U;
    out_mac[1] = (uint8_t)((mesh_dst >> 8) & 0xFFU);
    out_mac[0] = (uint8_t)(mesh_dst & 0xFFU);
}

bool ble_engine_is_virtual_mesh_mac(const uint8_t mac[6]) {
    if (!mac) return false;
    return (mac[5] == 0xC0U && mac[4] == 0xDEU && mac[3] == 0x00U && mac[2] == 0x00U);
}

static uint8_t brand_to_mask(light_brand_t brand) {
    switch (brand) {
        case BRAND_GODOX_MESH:  return X3P_BRAND_MASK_GODOX_MESH;
        case BRAND_ZHIYUN_ZYBL: return X3P_BRAND_MASK_ZHIYUN_ZYBL;
        case BRAND_SIDANDE_SIS: return X3P_BRAND_MASK_SIDANDE_SIS;
        case BRAND_SIDANDE_NOR: return X3P_BRAND_MASK_SIDANDE_NOR;
        default:                return 0U;
    }
}

/* ========================================================================= */
/* NVS 持久化读写 & 16 组影子表默认初始化                                     */
/* ========================================================================= */

static void init_groups_default_locked(void) {
    memset(s_groups, 0, sizeof(s_groups));
    for (int i = 0; i < NUM_LIGHT_GROUPS; ++i) {
        uint8_t gid = x3p_idx_to_gid(i);
        s_groups[i].gid        = gid;
        s_groups[i].enabled    = (i < NUM_MAIN_GROUPS); /* Group A..F 默认启用 */
        s_groups[i].x3_mode    = (i < NUM_MAIN_GROUPS) ? 1U : 0U;
        s_groups[i].light_mode = (i < NUM_MAIN_GROUPS) ? X3P_MODE_CCT : X3P_MODE_OFF;
        s_groups[i].power_raw  = 0x14U; /* 1/4 = 50% */
        x3p_format_godox_power(s_groups[i].power_raw, s_groups[i].power_label, sizeof(s_groups[i].power_label));
        s_groups[i].dim        = 50U;
        s_groups[i].model_dim  = 0xFFU; /* 未单独设造型灯亮度时按 dim*25% 自动推导 */
        s_groups[i].model_on   = true;
        s_groups[i].kelvin     = 5600U;
        s_groups[i].hue        = 0U;
        s_groups[i].sat        = 100U;
        s_groups[i].fx_grp     = 1U;
        s_groups[i].fx_sub     = 1U;
        s_groups[i].last_sync_ms = 0;
    }
}

static esp_err_t save_bindings_nvs_locked(void) {
    nvs_bindings_blob_t blob;
    memset(&blob, 0, sizeof(blob));
    blob.magic   = NVS_BINDINGS_MAGIC;
    blob.version = NVS_BINDINGS_VER;
    uint16_t cnt = 0;
    for (int i = 0; i < MAX_GROUP_BINDINGS; ++i) {
        blob.items[i] = s_bindings[i];
        if (s_bindings[i].valid) cnt++;
    }
    blob.count = cnt;

    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_NAMESPACE, NVS_READWRITE, &h);
    if (err != ESP_OK) return err;
    err = nvs_set_blob(h, NVS_KEY_BINDINGS, &blob, sizeof(blob));
    if (err == ESP_OK) err = nvs_commit(h);
    nvs_close(h);
    return err;
}

static void load_defaults_and_nvs(void) {
    /* 神牛默认 Telink Fast Provisioning / Godox 测试网密钥 */
    static const uint8_t k_def_net[16] = {
        0xBC,0x6B,0xF9,0x9F,0x84,0x0F,0x9C,0xA3,0x79,0x56,0x24,0x68,0xA1,0x10,0xD2,0xA9
    };
    static const uint8_t k_def_app[16] = {
        0x9F,0x36,0x0E,0x3D,0x7D,0x27,0xA7,0xE9,0xAA,0x56,0xAB,0x73,0x42,0xF1,0xE3,0xE4
    };

    memset(&s_mesh_cfg, 0, sizeof(s_mesh_cfg));
    memcpy(s_mesh_cfg.net_key, k_def_net, 16);
    memcpy(s_mesh_cfg.app_key, k_def_app, 16);
    s_mesh_cfg.src_addr = 0x00F0U;
    s_mesh_cfg.dst_addr = 0xC001U;
    s_mesh_cfg.iv_index = 0U;
    s_mesh_cfg.seq      = 0x000100U;
    s_mesh_cfg.ttl      = 10U;

    s_flash_cfg.pulse_ms       = 80U;
    s_flash_cfg.peak_dim       = 100U;
    s_flash_cfg.peak_cct       = 5600U;
    s_flash_cfg.base_dim       = 25U; /* HYBRID 模式默认回落底亮比例 25% */
    s_flash_cfg.base_cct       = 5600U;
    s_flash_cfg.brand_mask     = DEFAULT_BRAND_MASK;
    s_flash_cfg.godox_v3_flash = true;

    s_live_state.mode       = X3P_MODE_CCT;
    s_live_state.brand_mask = DEFAULT_BRAND_MASK;
    s_live_state.dim        = 50U;
    s_live_state.kelvin     = 5600U;
    s_live_state.hue        = 0U;
    s_live_state.sat        = 100U;
    s_live_state.fx_grp     = 1U;
    s_live_state.fx_sub     = 1U;

    init_groups_default_locked();
    memset(s_bindings, 0, sizeof(s_bindings));

    nvs_handle_t h;
    if (nvs_open(NVS_NAMESPACE, NVS_READWRITE, &h) == ESP_OK) {
        size_t sz = sizeof(s_mesh_cfg);
        if (nvs_get_blob(h, NVS_KEY_MESH, &s_mesh_cfg, &sz) == ESP_OK && sz == sizeof(s_mesh_cfg)) {
            /* 每次开机前推 SEQ + 64，防止 Mesh 节点的 Replay Protection 拒包 */
            s_mesh_cfg.seq = (s_mesh_cfg.seq + 64U) & 0xFFFFFFU;
            nvs_set_blob(h, NVS_KEY_MESH, &s_mesh_cfg, sizeof(s_mesh_cfg));
            nvs_commit(h);
            ESP_LOGI(TAG, "已从 NVS 恢复神牛 Mesh 密钥 (dst=0x%04X iv=%lu seq=%lu)",
                     s_mesh_cfg.dst_addr, (unsigned long)s_mesh_cfg.iv_index, (unsigned long)s_mesh_cfg.seq);
        }
        sz = sizeof(s_flash_cfg);
        if (nvs_get_blob(h, NVS_KEY_FLASH, &s_flash_cfg, &sz) == ESP_OK && sz == sizeof(s_flash_cfg)) {
            ESP_LOGI(TAG, "已从 NVS 恢复闪光同步配置 (pulse=%ums peak=%u%% base=%u%%)",
                     s_flash_cfg.pulse_ms, s_flash_cfg.peak_dim, s_flash_cfg.base_dim);
        }

        nvs_bindings_blob_t *blob = (nvs_bindings_blob_t *)calloc(1, sizeof(nvs_bindings_blob_t));
        if (blob) {
            sz = sizeof(nvs_bindings_blob_t);
            if (nvs_get_blob(h, NVS_KEY_BINDINGS, blob, &sz) == ESP_OK &&
                sz == sizeof(nvs_bindings_blob_t) &&
                blob->magic == NVS_BINDINGS_MAGIC &&
                blob->version == NVS_BINDINGS_VER) {
                memcpy(s_bindings, blob->items, sizeof(s_bindings));
                ESP_LOGI(TAG, "已从 NVS 恢复灯具分组绑定表 (%u 条记录)", (unsigned)blob->count);
            }
            free(blob);
        }
        nvs_close(h);
    }

    godox_mesh_ctx_init(
        &s_godox_ctx,
        s_mesh_cfg.net_key,
        s_mesh_cfg.app_key,
        s_mesh_cfg.iv_index,
        s_mesh_cfg.src_addr,
        s_mesh_cfg.dst_addr,
        s_mesh_cfg.ttl
    );

    load_preset_steps_locked(0U);
}

static esp_err_t save_mesh_cfg_nvs(const godox_mesh_cfg_t *cfg) {
    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_NAMESPACE, NVS_READWRITE, &h);
    if (err != ESP_OK) return err;
    err = nvs_set_blob(h, NVS_KEY_MESH, cfg, sizeof(*cfg));
    if (err == ESP_OK) err = nvs_commit(h);
    nvs_close(h);
    return err;
}

static esp_err_t save_flash_cfg_nvs(const flash_sync_cfg_t *cfg) {
    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_NAMESPACE, NVS_READWRITE, &h);
    if (err != ESP_OK) return err;
    err = nvs_set_blob(h, NVS_KEY_FLASH, cfg, sizeof(*cfg));
    if (err == ESP_OK) err = nvs_commit(h);
    nvs_close(h);
    return err;
}

/* ========================================================================= */
/* 16 步时间轴预设库 (预设 0..3: 单闪 / 频闪 / 呼吸 / FX)                     */
/* ========================================================================= */

static void load_preset_steps_locked(uint8_t preset_id) {
    if (preset_id >= NUM_TIMELINE_PRESETS) {
        preset_id = 0U;
    }
    memset(s_tl_steps, 0, sizeof(s_tl_steps));
    s_tl_status.preset_id = preset_id;
    s_tl_status.cur_step = 0U;
    s_tl_status.loop_cnt = 0U;
    s_tl_status.step_elapsed_ticks = 0U;

    uint8_t mask = s_live_state.brand_mask ? s_live_state.brand_mask : DEFAULT_BRAND_MASK;

    if (preset_id == 0U) {
        /* 预设 0：单闪（底亮待命 + 5600K 峰值脉冲） */
        s_tl_status.total_steps = 2U;
        s_tl_steps[0] = (timeline_step_t){
            .brand_mask = mask, .gid = X3P_GID_ALL, .mode = X3P_MODE_CCT,
            .dim = 100U, .kelvin = 5600U, .hue = 0, .sat = 0,
            .dur_ticks = 16U, .flags = 0U, .fx_grp = 1U, .fx_sub = 1U
        };
        s_tl_steps[1] = (timeline_step_t){
            .brand_mask = mask, .gid = X3P_GID_ALL, .mode = X3P_MODE_OFF,
            .dim = 0U, .kelvin = 5600U, .hue = 0, .sat = 0,
            .dur_ticks = 180U, .flags = 0U, .fx_grp = 1U, .fx_sub = 1U
        };
    } else if (preset_id == 1U) {
        /* 预设 1：高速频闪（3 连爆闪 + 停顿） */
        const uint8_t  modes[6] = {X3P_MODE_CCT, X3P_MODE_OFF, X3P_MODE_CCT, X3P_MODE_OFF, X3P_MODE_CCT, X3P_MODE_OFF};
        const uint8_t  dims[6]  = {100, 0, 100, 0, 100, 0};
        const uint16_t durs[6]  = {10, 14, 10, 14, 10, 80};
        s_tl_status.total_steps = 6U;
        for (int i = 0; i < 6; ++i) {
            s_tl_steps[i] = (timeline_step_t){
                .brand_mask = mask, .gid = X3P_GID_ALL, .mode = modes[i],
                .dim = dims[i], .kelvin = 5600U, .hue = 0, .sat = 0,
                .dur_ticks = durs[i], .flags = 0U, .fx_grp = 1U, .fx_sub = 1U
            };
        }
    } else if (preset_id == 2U) {
        /* 预设 2：冷暖呼吸渐变（8 步, 每步 800ms = 160 ticks） */
        const uint16_t kts[8]  = {2700, 3200, 4200, 5600, 7000, 5600, 4200, 3200};
        const uint8_t  dims[8] = {20,   45,   75,   100,  80,   60,   40,   25};
        s_tl_status.total_steps = 8U;
        for (int i = 0; i < 8; ++i) {
            s_tl_steps[i] = (timeline_step_t){
                .brand_mask = mask, .gid = X3P_GID_ALL, .mode = X3P_MODE_CCT,
                .dim = dims[i], .kelvin = kts[i], .hue = 0, .sat = 100,
                .dur_ticks = 160U, .flags = 1U, .fx_grp = 1U, .fx_sub = 1U
            };
        }
    } else {
        /* 预设 3：影视 FX（红蓝警灯 + 闪电爆闪） */
        const uint8_t  modes[8] = {
            X3P_MODE_HSI, X3P_MODE_OFF, X3P_MODE_HSI, X3P_MODE_OFF,
            X3P_MODE_HSI, X3P_MODE_OFF, X3P_MODE_FX,  X3P_MODE_OFF
        };
        const uint16_t hues[8]  = {0, 0, 0, 0, 240, 240, 0, 0};
        const uint8_t  dims[8]  = {100, 0, 100, 0, 100, 0, 100, 0};
        const uint16_t durs[8]  = {36, 20, 36, 30, 36, 20, 40, 50};
        s_tl_status.total_steps = 8U;
        for (int i = 0; i < 8; ++i) {
            s_tl_steps[i] = (timeline_step_t){
                .brand_mask = mask, .gid = X3P_GID_ALL, .mode = modes[i],
                .dim = dims[i], .kelvin = 6500U, .hue = hues[i], .sat = 100U,
                .dur_ticks = durs[i], .flags = 0U, .fx_grp = 4U, .fx_sub = 3U
            };
        }
    }
}

/* ========================================================================= */
/* Peripheral Notify 与神牛 ADV Bearer 0x2A 无连接突发广播                    */
/* ========================================================================= */

void ble_engine_notify_app_fec8(const uint8_t *data, size_t len) {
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

static void godox_adv_bearer_burst(const uint8_t *adv_ad, size_t adv_len) {
    if (!s_ble_synced || !adv_ad || adv_len == 0U || adv_len > 31U) {
        return;
    }
    ble_gap_adv_stop();

    if (ble_gap_adv_set_data(adv_ad, (int)adv_len) == 0) {
        struct ble_gap_adv_params adv_params;
        memset(&adv_params, 0, sizeof(adv_params));
        adv_params.conn_mode = BLE_GAP_CONN_MODE_NON;
        adv_params.disc_mode = BLE_GAP_DISC_MODE_NON;
        adv_params.itvl_min  = BLE_GAP_ADV_FAST_INTERVAL1_MIN; /* ~20ms */
        adv_params.itvl_max  = BLE_GAP_ADV_FAST_INTERVAL1_MIN;
        if (ble_gap_adv_start(s_own_addr_type, NULL, 55, &adv_params, gap_event_cb, NULL) == 0) {
            vTaskDelay(pdMS_TO_TICKS(60));
            ble_gap_adv_stop();
        }
    }

    if (s_app_conn_handle == BLE_HS_CONN_HANDLE_NONE) {
        start_peripheral_adv();
    }
}

/* 支持按单节点专属 mesh_dst 或指定 Proxy MAC 发送神牛 Mesh 帧 */
static void fanout_godox_app_frame_dst(const uint8_t *app_frame, size_t app_len,
                                       uint16_t dst_override, const uint8_t *only_peer_mac) {
    godox_mesh_ctx_t ctx_snap;
    uint32_t seq_use = 0;
    bool need_save_seq = false;

    uint8_t proxy_pdus[4][30];
    uint8_t proxy_lens[4] = {0};

    xSemaphoreTake(s_mux, portMAX_DELAY);
    ctx_snap = s_godox_ctx;
    if (dst_override != 0U) {
        ctx_snap.dst_addr = dst_override;
    }
    seq_use = s_mesh_cfg.seq;
    xSemaphoreGive(s_mux);

    size_t count = godox_mesh_pack_proxy_pdus(
        &ctx_snap, app_frame, app_len, seq_use, proxy_pdus, proxy_lens, 4
    );
    if (count == 0U) {
        return;
    }

    xSemaphoreTake(s_mux, portMAX_DELAY);
    s_mesh_cfg.seq = (s_mesh_cfg.seq + (uint32_t)count) & 0xFFFFFFU;
    s_mesh_seq_dirty_cnt += (uint32_t)count;
    if (s_mesh_seq_dirty_cnt >= 16U) {
        s_mesh_seq_dirty_cnt = 0;
        need_save_seq = true;
    }
    xSemaphoreGive(s_mux);

    if (need_save_seq && s_work_q) {
        ble_work_msg_t msg = { .type = WORK_SAVE_MESH_SEQ };
        xQueueSend(s_work_q, &msg, 0);
    }

    /* 1) 优先走已连接神牛 Proxy 节点 (0x1828/0x2ADD) WriteNoRsp */
    uint16_t handles[MAX_LIGHT_PEERS][2];
    int hcnt = 0;
    bool match_specific = (only_peer_mac != NULL && !ble_engine_is_virtual_mesh_mac(only_peer_mac));
    xSemaphoreTake(s_mux, portMAX_DELAY);
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (!s_peers[i].connected || s_peers[i].brand != BRAND_GODOX_MESH || s_peers[i].write_val_handle == 0) {
            continue;
        }
        if (match_specific && memcmp(s_peers[i].addr.val, only_peer_mac, 6) != 0) {
            continue;
        }
        handles[hcnt][0] = s_peers[i].conn_handle;
        handles[hcnt][1] = s_peers[i].write_val_handle;
        hcnt++;
    }
    xSemaphoreGive(s_mux);

    for (int i = 0; i < hcnt; ++i) {
        for (size_t k = 0; k < count; ++k) {
            ble_gattc_write_no_rsp_flat(handles[i][0], handles[i][1], proxy_pdus[k], proxy_lens[k]);
        }
    }

    /* 2) 同时走 BLE ADV Bearer (AD Type 0x2A) 无连接广播洪泛（即使 0 直连也能精准按 dst_addr 控神牛 Mesh 灯！） */
    for (size_t k = 0; k < count; ++k) {
        uint8_t adv_buf[31];
        size_t adv_len = godox_mesh_proxy_to_adv_bearer(proxy_pdus[k], proxy_lens[k], adv_buf, sizeof(adv_buf));
        if (adv_len > 0U) {
            godox_adv_bearer_burst(adv_buf, adv_len);
        }
    }
    dongle_notify_ble_tx_activity();
}

static void fanout_godox_app_frame(const uint8_t *app_frame, size_t app_len) {
    fanout_godox_app_frame_dst(app_frame, app_len, 0U, NULL);
}

static void fanout_write_brand(light_brand_t brand, const uint8_t *data, size_t len, bool with_rsp) {
    if (!data || len == 0U) return;

    uint16_t handles[MAX_LIGHT_PEERS][2];
    int hcnt = 0;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (s_peers[i].connected && s_peers[i].brand == brand && s_peers[i].write_val_handle != 0) {
            handles[hcnt][0] = s_peers[i].conn_handle;
            handles[hcnt][1] = s_peers[i].write_val_handle;
            hcnt++;
        }
    }
    xSemaphoreGive(s_mux);

    for (int i = 0; i < hcnt; ++i) {
        if (with_rsp) {
            ble_gattc_write_flat(handles[i][0], handles[i][1], data, (uint16_t)len, NULL, NULL);
        } else {
            ble_gattc_write_no_rsp_flat(handles[i][0], handles[i][1], data, (uint16_t)len);
        }
        dongle_notify_ble_tx_activity();
    }
}

/* ========================================================================= */
/* 单台绑定灯具定向下发 & 分组协同计算引擎                                    */
/* ========================================================================= */

static bool find_connected_peer_by_mac_snap(const uint8_t mac[6], ble_light_peer_t *out) {
    bool ok = false;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (s_peers[i].connected && s_peers[i].write_val_handle != 0 &&
            memcmp(s_peers[i].addr.val, mac, 6) == 0) {
            if (out) *out = s_peers[i];
            ok = true;
            break;
        }
    }
    xSemaphoreGive(s_mux);
    return ok;
}

static uint8_t calc_binding_steady_dim(const light_group_state_t *g, uint8_t sync_policy, uint8_t cfg_base_dim) {
    if (!g || !g->enabled || g->light_mode == X3P_MODE_OFF) {
        return 0U;
    }
    if (sync_policy == SYNC_POLICY_FLASH_SYNC) {
        return 0U; /* 纯快门闪光策略平时压暗待命 */
    }
    if (!g->model_on) {
        return 0U;
    }
    if (sync_policy == SYNC_POLICY_HYBRID_BOTH) {
        if (g->model_dim <= 100U) {
            return g->model_dim;
        }
        uint8_t ratio = (cfg_base_dim > 0U && cfg_base_dim <= 100U) ? cfg_base_dim : 25U;
        uint16_t v = (uint16_t)((g->dim * ratio + 50U) / 100U);
        if (g->dim > 0U && v == 0U) v = 1U;
        return (v > 100U) ? 100U : (uint8_t)v;
    }
    return g->dim;
}

static void send_light_to_binding_item(const light_group_binding_t *b,
                                       uint8_t mode, uint8_t dim, uint16_t kelvin,
                                       uint16_t hue, uint8_t sat, uint8_t fx_grp, uint8_t fx_sub,
                                       bool is_flash_rising) {
    if (!b || !b->valid) return;
    uint8_t buf[32];
    kelvin = clamp_u16(kelvin, 1800U, 10000U);
    if (dim > 100U) dim = 100U;

    if (b->brand == BRAND_GODOX_MESH) {
        bool use_v3 = true;
        xSemaphoreTake(s_mux, portMAX_DELAY);
        use_v3 = s_flash_cfg.godox_v3_flash;
        xSemaphoreGive(s_mux);

        size_t n = 0U;
        if (is_flash_rising && use_v3 && dim > 0U) {
            n = godox_encode_fx_v3_flash(
                dim, 0, 100, GODOX_FX_TRIG_FIRE_ONCE, 1, 0,
                (uint16_t)(kelvin / 100U), 50, buf, sizeof(buf)
            );
        } else if (mode == X3P_MODE_OFF || dim == 0U) {
            n = godox_encode_cct(0, 0, kelvin, 0, false, 0, buf, sizeof(buf));
        } else if (mode == X3P_MODE_HSI) {
            n = godox_encode_hsi(dim, 0, hue, sat, 0, buf, sizeof(buf));
        } else if (mode == X3P_MODE_FX) {
            uint8_t spd = fx_sub ? (uint8_t)((fx_sub * 10U <= 100U) ? fx_sub * 10U : 100U) : 50U;
            n = godox_encode_fx_v3_flash(dim, 0, spd, GODOX_FX_TRIG_AUTO, 1, 0,
                                         (uint16_t)(kelvin / 100U), 50, buf, sizeof(buf));
        } else {
            n = godox_encode_cct(dim, 0, kelvin, 0, false, 0, buf, sizeof(buf));
        }
        if (n > 0U) {
            fanout_godox_app_frame_dst(buf, n, b->mesh_dst, b->mac);
        }
        return;
    }

    ble_light_peer_t peer;
    if (!find_connected_peer_by_mac_snap(b->mac, &peer)) {
        return;
    }

    if (b->brand == BRAND_ZHIYUN_ZYBL) {
        if (mode == X3P_MODE_OFF || dim == 0U) {
            size_t nb = zybl_encode_brightness(0.0f, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            ble_gattc_write_flat(peer.conn_handle, peer.write_val_handle, buf, (uint16_t)nb, NULL, NULL);
        } else if (mode == X3P_MODE_HSI && !is_flash_rising) {
            size_t nh = zybl_encode_hsi((float)hue, (float)sat, dim, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            ble_gattc_write_flat(peer.conn_handle, peer.write_val_handle, buf, (uint16_t)nh, NULL, NULL);
        } else {
            uint16_t zk = clamp_u16(kelvin, 2500U, 10000U);
            size_t nc = zybl_encode_cct(zk, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            ble_gattc_write_flat(peer.conn_handle, peer.write_val_handle, buf, (uint16_t)nc, NULL, NULL);
            size_t nb = zybl_encode_brightness((float)dim, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            ble_gattc_write_flat(peer.conn_handle, peer.write_val_handle, buf, (uint16_t)nb, NULL, NULL);
        }
        dongle_notify_ble_tx_activity();
    } else if (b->brand == BRAND_SIDANDE_SIS) {
        uint16_t sk = clamp_u16(kelvin, 2500U, 9900U);
        bool is_lcp = peer.is_lcp || b->is_lcp;
        size_t ns = 0U;
        if (mode == X3P_MODE_OFF || dim == 0U) {
            ns = sis_encode_cct(0, sk, 0, is_lcp, buf, sizeof(buf));
        } else if (mode == X3P_MODE_HSI && !is_flash_rising) {
            ns = sis_encode_hsi(dim, hue, sat, is_lcp, buf, sizeof(buf));
        } else if (mode == X3P_MODE_FX && !is_flash_rising) {
            if (fx_grp == 4U && fx_sub >= 1U && fx_sub <= 10U && is_lcp) {
                const uint8_t rb[2] = {0, 2};
                ns = sis_encode_custom_flow(dim, rb, 2, 3, fx_sub, 0, buf, sizeof(buf));
            } else {
                uint8_t grp = (fx_grp >= 1U && fx_grp <= 9U) ? fx_grp : 1U;
                uint8_t sub = (fx_sub >= 1U && fx_sub <= 4U) ? fx_sub : 1U;
                ns = sis_encode_fx(dim, grp, sub, is_lcp, buf, sizeof(buf));
            }
        } else {
            ns = sis_encode_cct(dim, sk, 0, is_lcp, buf, sizeof(buf));
        }
        if (ns > 0U) {
            ble_gattc_write_no_rsp_flat(peer.conn_handle, peer.write_val_handle, buf, (uint16_t)ns);
            dongle_notify_ble_tx_activity();
        }
    } else if (b->brand == BRAND_SIDANDE_NOR) {
        size_t nn = nor_encode_frame(0x05U, (mode == X3P_MODE_OFF) ? 0U : dim, buf, sizeof(buf));
        if (nn > 0U) {
            ble_gattc_write_no_rsp_flat(peer.conn_handle, peer.write_val_handle, buf, (uint16_t)nn);
            dongle_notify_ble_tx_activity();
        }
    }
}

static void dispatch_group_state_internal(uint8_t target_gid) {
    light_group_binding_t bsnap[MAX_GROUP_BINDINGS];
    light_group_state_t   gsnap[NUM_LIGHT_GROUPS];
    uint8_t cfg_base_dim = 25U;

    xSemaphoreTake(s_mux, portMAX_DELAY);
    memcpy(bsnap, s_bindings, sizeof(bsnap));
    memcpy(gsnap, s_groups, sizeof(gsnap));
    cfg_base_dim = s_flash_cfg.base_dim;
    xSemaphoreGive(s_mux);

    bool all = (target_gid == X3P_GID_ALL || target_gid == X3P_GID_NONE);
    for (int i = 0; i < MAX_GROUP_BINDINGS; ++i) {
        if (!bsnap[i].valid || bsnap[i].gid == X3P_GID_NONE) continue;
        if (!all && bsnap[i].gid != target_gid) continue;

        int gidx = x3p_gid_to_idx(bsnap[i].gid);
        if (gidx < 0 || gidx >= NUM_LIGHT_GROUPS) continue;

        const light_group_state_t *g = &gsnap[gidx];
        uint8_t steady_dim = calc_binding_steady_dim(g, bsnap[i].sync_policy, cfg_base_dim);
        uint8_t eff_mode = (steady_dim == 0U) ? X3P_MODE_OFF : g->light_mode;
        if (eff_mode == X3P_MODE_OFF && steady_dim > 0U) eff_mode = X3P_MODE_CCT;

        send_light_to_binding_item(
            &bsnap[i], eff_mode, steady_dim, g->kelvin,
            g->hue, g->sat, g->fx_grp, g->fx_sub, false
        );
    }
}

static void sync_single_peer_internal(const uint8_t mac[6]) {
    light_group_binding_t b;
    light_group_state_t   g;
    uint8_t cfg_base_dim = 25U;
    bool found = false;

    xSemaphoreTake(s_mux, portMAX_DELAY);
    cfg_base_dim = s_flash_cfg.base_dim;
    for (int i = 0; i < MAX_GROUP_BINDINGS; ++i) {
        if (s_bindings[i].valid && s_bindings[i].gid != X3P_GID_NONE &&
            memcmp(s_bindings[i].mac, mac, 6) == 0) {
            int gidx = x3p_gid_to_idx(s_bindings[i].gid);
            if (gidx >= 0 && gidx < NUM_LIGHT_GROUPS) {
                b = s_bindings[i];
                g = s_groups[gidx];
                found = true;
            }
            break;
        }
    }
    xSemaphoreGive(s_mux);

    if (!found) return;
    uint8_t steady_dim = calc_binding_steady_dim(&g, b.sync_policy, cfg_base_dim);
    uint8_t eff_mode = (steady_dim == 0U) ? X3P_MODE_OFF : g.light_mode;
    if (eff_mode == X3P_MODE_OFF && steady_dim > 0U) eff_mode = X3P_MODE_CCT;
    send_light_to_binding_item(&b, eff_mode, steady_dim, g.kelvin, g.hue, g.sat, g.fx_grp, g.fx_sub, false);
}

/* ========================================================================= */
/* 三品牌实时扇出实现 (0xB8 脉冲 & 0xBA 时间轴/实时控制，原生支持分组绑定路由)  */
/* ========================================================================= */

static void dispatch_flash_pulse_internal(const x3p_evt_flash_pulse_t *evt) {
    bool rising = (evt->phase == 1U);
    uint16_t kelvin = (evt->cct_100k >= 0x12U) ? (uint16_t)evt->cct_100k * 100U : 5600U;
    uint8_t buf[32];

    light_group_binding_t bsnap[MAX_GROUP_BINDINGS];
    light_group_state_t   gsnap[NUM_LIGHT_GROUPS];
    flash_sync_cfg_t      cfg_snap;

    xSemaphoreTake(s_mux, portMAX_DELAY);
    memcpy(bsnap, s_bindings, sizeof(bsnap));
    memcpy(gsnap, s_groups, sizeof(gsnap));
    cfg_snap = s_flash_cfg;
    xSemaphoreGive(s_mux);

    if (rising) {
        dongle_notify_flash_activity();
    }

    /* 检查是否走「按引闪器组别绑定精准爆闪」路径 */
    bool target_all = (evt->gid == X3P_GID_NONE || evt->gid == X3P_GID_ALL);
    int matched_bindings = 0;
    for (int i = 0; i < MAX_GROUP_BINDINGS; ++i) {
        if (!bsnap[i].valid || bsnap[i].gid == X3P_GID_NONE) continue;
        if (!target_all && bsnap[i].gid != evt->gid) continue;
        if (bsnap[i].sync_policy != SYNC_POLICY_FLASH_SYNC &&
            bsnap[i].sync_policy != SYNC_POLICY_HYBRID_BOTH) {
            continue;
        }
        int gidx = x3p_gid_to_idx(bsnap[i].gid);
        if (gidx < 0 || gidx >= NUM_LIGHT_GROUPS) continue;

        const light_group_state_t *g = &gsnap[gidx];
        /* 全组爆闪时严格遵循引闪器各组开关，仅闪启用的组；单组测闪则按当前组参数强制测闪 */
        if (target_all && !g->enabled) {
            continue;
        }

        matched_bindings++;
        if (rising) {
            uint8_t peak = (g->dim > 0U) ? g->dim : cfg_snap.peak_dim;
            uint16_t k = clamp_u16(g->kelvin, 1800U, 10000U);
            ESP_LOGI(TAG, "组 %s 爆闪 [FIRE] -> %s (%s) peak=%u%% cct=%uK policy=%s",
                     x3p_gid_label(g->gid), bsnap[i].name, dongle_brand_name(bsnap[i].brand),
                     peak, k, dongle_policy_name(bsnap[i].sync_policy));
            send_light_to_binding_item(&bsnap[i], X3P_MODE_CCT, peak, k, g->hue, g->sat, g->fx_grp, g->fx_sub, true);
        } else {
            uint8_t back_dim = 0U;
            uint8_t back_mode = X3P_MODE_OFF;
            if (bsnap[i].sync_policy == SYNC_POLICY_HYBRID_BOTH) {
                back_dim = calc_binding_steady_dim(g, SYNC_POLICY_HYBRID_BOTH, cfg_snap.base_dim);
                back_mode = (back_dim > 0U) ? ((g->light_mode == X3P_MODE_OFF) ? X3P_MODE_CCT : g->light_mode) : X3P_MODE_OFF;
            }
            ESP_LOGI(TAG, "组 %s 爆闪 [RESTORE] -> %s back=%u%% cct=%uK",
                     x3p_gid_label(g->gid), bsnap[i].name, back_dim, g->kelvin);
            send_light_to_binding_item(&bsnap[i], back_mode, back_dim, g->kelvin, g->hue, g->sat, g->fx_grp, g->fx_sub, false);
        }
    }

    if (matched_bindings > 0) {
        return;
    }

    /* 若指定了单组且该组无闪光策略绑定灯，不做全局误闪；仅在全局且无任何绑定时兼容回退 */
    bool any_binding_exists = false;
    for (int i = 0; i < MAX_GROUP_BINDINGS; ++i) {
        if (bsnap[i].valid && bsnap[i].gid != X3P_GID_NONE) {
            any_binding_exists = true;
            break;
        }
    }
    if (!target_all || any_binding_exists) {
        return;
    }

    /* 传统无绑定回退路径：全品牌直驱 */
    bool use_v3 = cfg_snap.godox_v3_flash;
    ESP_LOGI(TAG, "闪光脉冲(兼容全局) [%s] mask=0x%02X dim=%u%% cct=%uK mode=%u",
             rising ? "FIRE" : "RESTORE", evt->brand_mask, evt->dim, kelvin, evt->mode);

    if (evt->brand_mask & X3P_BRAND_MASK_GODOX_MESH) {
        size_t n = 0;
        if (rising && use_v3) {
            n = godox_encode_fx_v3_flash(
                evt->dim, 0, 100, GODOX_FX_TRIG_FIRE_ONCE, 1, 0,
                (uint16_t)(kelvin / 100U), 50, buf, sizeof(buf)
            );
        } else {
            n = godox_encode_cct(evt->dim, 0, kelvin, 0, false, 0, buf, sizeof(buf));
        }
        if (n > 0U) {
            fanout_godox_app_frame(buf, n);
        }
    }

    if (evt->brand_mask & X3P_BRAND_MASK_ZHIYUN_ZYBL) {
        uint16_t zk = clamp_u16(kelvin, 2500U, 10000U);
        if ((rising || evt->dim > 0U) && s_zhiyun_last_cct != zk) {
            size_t nc = zybl_encode_cct(zk, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            fanout_write_brand(BRAND_ZHIYUN_ZYBL, buf, nc, true);
            s_zhiyun_last_cct = zk;
        }
        size_t nb = zybl_encode_brightness((float)evt->dim, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
        fanout_write_brand(BRAND_ZHIYUN_ZYBL, buf, nb, true);
    }

    if (evt->brand_mask & X3P_BRAND_MASK_SIDANDE_SIS) {
        uint16_t sk = clamp_u16(kelvin, 2500U, 9900U);
        ble_light_peer_t snap[MAX_LIGHT_PEERS];
        xSemaphoreTake(s_mux, portMAX_DELAY);
        memcpy(snap, s_peers, sizeof(snap));
        xSemaphoreGive(s_mux);
        for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
            if (snap[i].connected && snap[i].brand == BRAND_SIDANDE_SIS && snap[i].write_val_handle != 0) {
                size_t ns = sis_encode_cct(evt->dim, sk, 0, snap[i].is_lcp, buf, sizeof(buf));
                if (ns > 0U) {
                    ble_gattc_write_no_rsp_flat(snap[i].conn_handle, snap[i].write_val_handle, buf, (uint16_t)ns);
                    dongle_notify_ble_tx_activity();
                }
            }
        }
    }

    if (evt->brand_mask & X3P_BRAND_MASK_SIDANDE_NOR) {
        size_t n1 = nor_encode_frame(0x05U, evt->dim, buf, sizeof(buf));
        fanout_write_brand(BRAND_SIDANDE_NOR, buf, n1, false);
    }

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

static void dispatch_timeline_drive_internal(const x3p_evt_timeline_drive_t *evt) {
    uint16_t kelvin = (evt->cct_100k >= 0x12U) ? (uint16_t)evt->cct_100k * 100U : 5600U;
    uint8_t buf[32];

    /* 若带有效组号 (A..F / 0..9)，同步更新组影子表并优先按该组绑定定向派发 */
    int gidx = x3p_gid_to_idx(evt->gid);
    if (gidx >= 0 && gidx < NUM_LIGHT_GROUPS) {
        light_group_binding_t bsnap[MAX_GROUP_BINDINGS];
        int bound_cnt = 0;

        xSemaphoreTake(s_mux, portMAX_DELAY);
        light_group_state_t *g = &s_groups[gidx];
        g->enabled      = (evt->mode != X3P_MODE_OFF && evt->dim > 0U);
        g->light_mode   = evt->mode;
        g->dim          = evt->dim;
        g->power_raw    = x3p_dim_to_godox_power(evt->dim);
        x3p_format_godox_power(g->power_raw, g->power_label, sizeof(g->power_label));
        g->kelvin       = kelvin;
        g->hue          = evt->hue;
        g->sat          = evt->sat;
        g->fx_grp       = evt->fx_grp;
        g->fx_sub       = evt->fx_sub;
        g->last_sync_ms = esp_timer_get_time() / 1000LL;
        memcpy(bsnap, s_bindings, sizeof(bsnap));
        xSemaphoreGive(s_mux);

        for (int i = 0; i < MAX_GROUP_BINDINGS; ++i) {
            if (bsnap[i].valid && bsnap[i].gid == evt->gid) {
                bound_cnt++;
                send_light_to_binding_item(
                    &bsnap[i], evt->mode, evt->dim, kelvin,
                    evt->hue, evt->sat, evt->fx_grp, evt->fx_sub, false
                );
            }
        }
        if (bound_cnt > 0) {
            return;
        }
    } else if (evt->gid == X3P_GID_ALL) {
        light_group_binding_t bsnap[MAX_GROUP_BINDINGS];
        int bound_cnt = 0;
        xSemaphoreTake(s_mux, portMAX_DELAY);
        memcpy(bsnap, s_bindings, sizeof(bsnap));
        xSemaphoreGive(s_mux);
        for (int i = 0; i < MAX_GROUP_BINDINGS; ++i) {
            if (bsnap[i].valid && bsnap[i].gid != X3P_GID_NONE) {
                bound_cnt++;
                send_light_to_binding_item(
                    &bsnap[i], evt->mode, evt->dim, kelvin,
                    evt->hue, evt->sat, evt->fx_grp, evt->fx_sub, false
                );
            }
        }
        if (bound_cnt > 0) {
            return;
        }
    }

    /* 传统全品牌广播派发 */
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

    if (evt->brand_mask & X3P_BRAND_MASK_ZHIYUN_ZYBL) {
        if (evt->mode == X3P_MODE_OFF || evt->dim == 0U) {
            size_t n = zybl_encode_brightness(0.0f, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            fanout_write_brand(BRAND_ZHIYUN_ZYBL, buf, n, true);
        } else if (evt->mode == X3P_MODE_CCT) {
            uint16_t zk = clamp_u16(kelvin, 2500U, 10000U);
            size_t nc = zybl_encode_cct(zk, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            fanout_write_brand(BRAND_ZHIYUN_ZYBL, buf, nc, true);
            s_zhiyun_last_cct = zk;
            size_t nb = zybl_encode_brightness((float)evt->dim, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            fanout_write_brand(BRAND_ZHIYUN_ZYBL, buf, nb, true);
        } else if (evt->mode == X3P_MODE_HSI) {
            size_t nh = zybl_encode_hsi((float)evt->hue, (float)evt->sat, evt->dim,
                                        s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            fanout_write_brand(BRAND_ZHIYUN_ZYBL, buf, nh, true);
        } else {
            size_t nb = zybl_encode_brightness((float)evt->dim, s_zhiyun_seq++, 0x0000U, 0x01U, buf, sizeof(buf));
            fanout_write_brand(BRAND_ZHIYUN_ZYBL, buf, nb, true);
        }
    }

    if (evt->brand_mask & X3P_BRAND_MASK_SIDANDE_SIS) {
        uint16_t sk = clamp_u16(kelvin, 2500U, 9900U);
        ble_light_peer_t snap[MAX_LIGHT_PEERS];
        xSemaphoreTake(s_mux, portMAX_DELAY);
        memcpy(snap, s_peers, sizeof(snap));
        xSemaphoreGive(s_mux);

        for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
            if (!snap[i].connected || snap[i].brand != BRAND_SIDANDE_SIS || snap[i].write_val_handle == 0) {
                continue;
            }
            size_t ns = 0;
            if (evt->mode == X3P_MODE_OFF || evt->dim == 0U) {
                ns = sis_encode_cct(0, sk, 0, snap[i].is_lcp, buf, sizeof(buf));
            } else if (evt->mode == X3P_MODE_CCT) {
                ns = sis_encode_cct(evt->dim, sk, 0, snap[i].is_lcp, buf, sizeof(buf));
            } else if (evt->mode == X3P_MODE_HSI) {
                ns = sis_encode_hsi(evt->dim, evt->hue, evt->sat, snap[i].is_lcp, buf, sizeof(buf));
            } else if (evt->fx_grp == 4U && evt->fx_sub >= 1U && evt->fx_sub <= 10U && snap[i].is_lcp) {
                const uint8_t rb[2] = {0, 2};
                ns = sis_encode_custom_flow(evt->dim, rb, 2, 3, evt->fx_sub, 0, buf, sizeof(buf));
            } else {
                uint8_t grp = (evt->fx_grp >= 1U && evt->fx_grp <= 9U) ? evt->fx_grp : 1U;
                uint8_t sub = (evt->fx_sub >= 1U && evt->fx_sub <= 4U) ? evt->fx_sub : 1U;
                ns = sis_encode_fx(evt->dim, grp, sub, snap[i].is_lcp, buf, sizeof(buf));
            }
            if (ns > 0U) {
                ble_gattc_write_no_rsp_flat(snap[i].conn_handle, snap[i].write_val_handle, buf, (uint16_t)ns);
                dongle_notify_ble_tx_activity();
            }
        }
    }

    if (evt->brand_mask & X3P_BRAND_MASK_SIDANDE_NOR) {
        size_t n = nor_encode_frame(0x05U, (evt->mode == X3P_MODE_OFF) ? 0U : evt->dim, buf, sizeof(buf));
        fanout_write_brand(BRAND_SIDANDE_NOR, buf, n, false);
    }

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
            ESP_LOGI(TAG, "手机 BLE 0xFFF1 Test -> 触发全组常亮灯闪光脉冲");
            ble_engine_trigger_flash_pulse(0U);
        } else if (strstr(str, ",Psub,") != NULL) {
            ESP_LOGI(TAG, "手机 BLE 0xFFF1 密码认证 -> 回复 PWOK");
            notify_app_fff4("PWOK,250000000000");
        }
        return 0;
    }

    if (ble_uuid_cmp(uuid, &k_uuid_chr_fec7.u) == 0) {
        if (rx_len >= 4U && rx[0] == X3P_FRAME_HEADER) {
            uint8_t cmd = rx[1];
            uint8_t plen = rx[2];
            if (cmd >= 0xB0U && cmd <= 0xBFU && plen > X3P_EXT_MAX_PAYLOAD_LEN) {
                ESP_LOGW(TAG, "拒绝超长扩展帧 cmd=0x%02X len=%u (>16)", cmd, plen);
                return BLE_ATT_ERR_INVALID_ATTR_VALUE_LEN;
            }
        }

        bool parsed_any = false;
        x3p_frame_t frame;
        for (uint16_t i = 0; i < rx_len; ++i) {
            if (x3p_uart_parser_feed_byte(&s_ble_host_parser, rx[i], &frame)) {
                parsed_any = true;
                ble_engine_handle_host_cmd_frame(&frame, true, (dongle_get_mode() == DONGLE_MODE_X3_TYPEC));
            }
        }
        if (!parsed_any && dongle_get_mode() == DONGLE_MODE_X3_TYPEC) {
            dongle_uart_send_raw(rx, rx_len);
        }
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
/* Central GATT 发现与扫描识别（支持 32 台记录 + 绑定自动回连 + 4 台并发连接） */
/* ========================================================================= */

static ble_light_peer_t *find_peer_by_conn_locked(uint16_t conn_handle) {
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (s_peers[i].in_use && s_peers[i].conn_handle == conn_handle) {
            return &s_peers[i];
        }
    }
    return NULL;
}

static int find_binding_by_mac_locked(const uint8_t mac[6]) {
    for (int i = 0; i < MAX_GROUP_BINDINGS; ++i) {
        if (s_bindings[i].valid && memcmp(s_bindings[i].mac, mac, 6) == 0) {
            return i;
        }
    }
    return -1;
}

static int gatt_chr_disc_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                            const struct ble_gatt_chr *chr, void *arg) {
    (void)arg;
    if (error->status != 0 || !chr) {
        return 0;
    }

    bool ready_now = false;
    uint8_t ready_mac[6] = {0};

    xSemaphoreTake(s_mux, portMAX_DELAY);
    ble_light_peer_t *peer = find_peer_by_conn_locked(conn_handle);
    if (peer) {
        const ble_uuid_t *target_uuid = NULL;
        if (peer->brand == BRAND_GODOX_MESH)       target_uuid = &k_uuid_godox_proxy_in.u;
        else if (peer->brand == BRAND_ZHIYUN_ZYBL) target_uuid = &k_uuid_zhiyun_write.u;
        else if (peer->brand == BRAND_SIDANDE_SIS) target_uuid = &k_uuid_sis_write.u;
        else if (peer->brand == BRAND_SIDANDE_NOR) target_uuid = &k_uuid_nor_write.u;

        if (target_uuid && ble_uuid_cmp(&chr->uuid.u, target_uuid) == 0) {
            peer->write_val_handle = chr->val_handle;
            memcpy(ready_mac, peer->addr.val, 6);
            ready_now = true;
            ESP_LOGI(TAG, "灯具 [%s] (%s) 写特征值就绪: handle=0x%04X",
                     peer->name, dongle_brand_name(peer->brand), chr->val_handle);
        }
    }
    xSemaphoreGive(s_mux);

    /* 若该灯具已绑定到引闪器组别，连接就绪瞬间自动推送该组当前参数 */
    if (ready_now && s_work_q) {
        ble_work_msg_t msg;
        memset(&msg, 0, sizeof(msg));
        msg.type = WORK_SYNC_SINGLE_PEER;
        memcpy(msg.u.peer_mac, ready_mac, 6);
        xQueueSend(s_work_q, &msg, 0);
    }
    return 0;
}

static int gatt_svc_disc_cb(uint16_t conn_handle, const struct ble_gatt_error *error,
                            const struct ble_gatt_svc *service, void *arg) {
    (void)arg;
    uint16_t start_h = 0, end_h = 0;
    bool start_chr_disc = false;

    xSemaphoreTake(s_mux, portMAX_DELAY);
    ble_light_peer_t *peer = find_peer_by_conn_locked(conn_handle);
    if (peer) {
        if (error->status == 0 && service) {
            if (peer->discovering_all) {
                if (ble_uuid_cmp(&service->uuid.u, &k_uuid_godox_proxy_svc.u) == 0) {
                    peer->brand = BRAND_GODOX_MESH;
                    peer->svc_start_handle = service->start_handle;
                    peer->svc_end_handle   = service->end_handle;
                } else if (ble_uuid_cmp(&service->uuid.u, &k_uuid_zhiyun_svc.u) == 0) {
                    peer->brand = BRAND_ZHIYUN_ZYBL;
                    peer->svc_start_handle = service->start_handle;
                    peer->svc_end_handle   = service->end_handle;
                } else if (ble_uuid_cmp(&service->uuid.u, &k_uuid_sis_svc.u) == 0) {
                    peer->brand = BRAND_SIDANDE_SIS;
                    peer->svc_start_handle = service->start_handle;
                    peer->svc_end_handle   = service->end_handle;
                } else if (ble_uuid_cmp(&service->uuid.u, &k_uuid_nor_svc.u) == 0) {
                    peer->brand = BRAND_SIDANDE_NOR;
                    peer->svc_start_handle = service->start_handle;
                    peer->svc_end_handle   = service->end_handle;
                }
            } else {
                peer->svc_start_handle = service->start_handle;
                peer->svc_end_handle   = service->end_handle;
            }
        } else if (error->status == BLE_HS_EDONE) {
            if (peer->svc_start_handle != 0) {
                start_h = peer->svc_start_handle;
                end_h   = peer->svc_end_handle;
                start_chr_disc = true;
            } else if (!peer->discovering_all) {
                peer->discovering_all = true;
                xSemaphoreGive(s_mux);
                ble_gattc_disc_all_svcs(conn_handle, gatt_svc_disc_cb, NULL);
                return 0;
            }
        }
    }
    xSemaphoreGive(s_mux);

    if (start_chr_disc) {
        ble_gattc_disc_all_chrs(conn_handle, start_h, end_h, gatt_chr_disc_cb, NULL);
    }
    return 0;
}

static light_brand_t classify_ble_device(const char *name, const struct ble_hs_adv_fields *fields, bool *out_lcp) {
    if (out_lcp) *out_lcp = false;

    if (name && name[0] != '\0') {
        if (strcmp(name, "GD_LED") == 0 || str_starts_ci(name, "GD_") || str_contains_ci(name, "GODOX")) {
            return BRAND_GODOX_MESH;
        }
        if (str_starts_ci(name, "PL") || str_contains_ci(name, "ZHIYUN") ||
            str_contains_ci(name, "MOLUS") || str_contains_ci(name, "FIVERAY")) {
            return BRAND_ZHIYUN_ZYBL;
        }
        if (str_starts_ci(name, "SIS")) {
            size_t len = strlen(name);
            if (out_lcp && len >= 9U && strncmp(&name[3], "FS", 2) == 0 && strncmp(&name[6], "LCP", 3) == 0) {
                *out_lcp = true;
            }
            return BRAND_SIDANDE_SIS;
        }
        if (str_starts_ci(name, "Nor_Photo")) {
            return BRAND_SIDANDE_NOR;
        }
    }

    if (fields) {
        for (int i = 0; i < fields->num_uuids16; ++i) {
            uint16_t u16 = fields->uuids16[i].value;
            if (u16 == 0x1828U || u16 == 0x1827U) return BRAND_GODOX_MESH;
            if (u16 == 0xFEE9U)                   return BRAND_ZHIYUN_ZYBL;
            if (u16 == 0xA002U)                   return BRAND_SIDANDE_SIS;
        }
        for (int i = 0; i < fields->num_uuids128; ++i) {
            if (ble_uuid_cmp(&fields->uuids128[i].u, &k_uuid_nor_svc.u) == 0) {
                return BRAND_SIDANDE_NOR;
            }
        }
    }

    return BRAND_UNKNOWN;
}

static void record_discovered_device(const struct ble_gap_disc_desc *disc) {
    struct ble_hs_adv_fields fields;
    memset(&fields, 0, sizeof(fields));
    bool parsed = (ble_hs_adv_parse_fields(&fields, disc->data, disc->length_data) == 0);

    char name[24] = {0};
    if (parsed && fields.name && fields.name_len > 0) {
        size_t clen = (fields.name_len < sizeof(name) - 1U) ? fields.name_len : (sizeof(name) - 1U);
        memcpy(name, fields.name, clen);
        name[clen] = '\0';
        if (strcmp(name, DONGLE_BLE_NAME) == 0) {
            return;
        }
    }

    bool is_lcp = false;
    light_brand_t brand = classify_ble_device(name, parsed ? &fields : NULL, &is_lcp);

    int64_t now_ms = esp_timer_get_time() / 1000LL;
    bool trigger_auto_conn = false;
    ble_work_msg_t conn_msg;
    memset(&conn_msg, 0, sizeof(conn_msg));

    xSemaphoreTake(s_mux, portMAX_DELAY);

    int bind_idx = find_binding_by_mac_locked(disc->addr.val);
    bool is_bound = (bind_idx >= 0);
    if (is_bound) {
        if (brand == BRAND_UNKNOWN && s_bindings[bind_idx].brand != BRAND_UNKNOWN) {
            brand = s_bindings[bind_idx].brand;
        }
        if (s_bindings[bind_idx].is_lcp) {
            is_lcp = true;
        }
    }

    if (!is_bound && name[0] == '\0' && brand == BRAND_UNKNOWN && disc->rssi < -80) {
        xSemaphoreGive(s_mux);
        return;
    }

    int slot = -1;
    int free_slot = -1;
    int worst_unknown = -1;
    int32_t worst_score = 1000000;

    for (int i = 0; i < MAX_SCAN_RESULTS; ++i) {
        if (s_scan_list[i].valid && memcmp(s_scan_list[i].addr.val, disc->addr.val, 6) == 0) {
            slot = i;
            break;
        }
        if (!s_scan_list[i].valid && free_slot < 0) {
            free_slot = i;
        }
        if (s_scan_list[i].valid && s_scan_list[i].brand == BRAND_UNKNOWN &&
            find_binding_by_mac_locked(s_scan_list[i].addr.val) < 0) {
            bool unnamed = (strcmp(s_scan_list[i].name, "(unnamed)") == 0);
            int64_t age_sec = (now_ms - s_scan_list[i].last_seen_ms) / 1000LL;
            if (age_sec > 60) age_sec = 60;
            int32_t score = (int32_t)s_scan_list[i].rssi - (unnamed ? 100 : 0) - (int32_t)age_sec;
            if (worst_unknown < 0 || score < worst_score) {
                worst_unknown = i;
                worst_score = score;
            }
        }
    }

    if (slot < 0) {
        if (free_slot >= 0) {
            slot = free_slot;
        } else if ((is_bound || brand != BRAND_UNKNOWN) && worst_unknown >= 0) {
            slot = worst_unknown;
        } else if (brand == BRAND_UNKNOWN && worst_unknown >= 0) {
            int32_t new_score = (int32_t)disc->rssi - (name[0] == '\0' ? 100 : 0);
            if (new_score > worst_score + 6) {
                slot = worst_unknown;
            }
        }
    }

    if (slot >= 0) {
        bool is_new = !s_scan_list[slot].valid ||
                      memcmp(s_scan_list[slot].addr.val, disc->addr.val, 6) != 0;
        if (is_new) {
            memset(&s_scan_list[slot], 0, sizeof(ble_scan_item_t));
            s_scan_list[slot].valid = true;
            s_scan_list[slot].addr  = disc->addr;
            if (name[0]) {
                strncpy(s_scan_list[slot].name, name, sizeof(s_scan_list[slot].name) - 1U);
            } else if (is_bound && s_bindings[bind_idx].name[0]) {
                strncpy(s_scan_list[slot].name, s_bindings[bind_idx].name, sizeof(s_scan_list[slot].name) - 1U);
            } else {
                strncpy(s_scan_list[slot].name, "(unnamed)", sizeof(s_scan_list[slot].name) - 1U);
            }
            s_scan_list[slot].brand  = brand;
            s_scan_list[slot].is_lcp = is_lcp;
        } else {
            if (name[0] != '\0') {
                strncpy(s_scan_list[slot].name, name, sizeof(s_scan_list[slot].name) - 1U);
            }
            if (brand != BRAND_UNKNOWN) {
                s_scan_list[slot].brand = brand;
                if (is_lcp) s_scan_list[slot].is_lcp = true;
            }
        }
        s_scan_list[slot].rssi = disc->rssi;
        s_scan_list[slot].last_seen_ms = now_ms;

        /* 优先自动回连 NVS 已绑定设备；或开机自动连接模式下自动连接已识别三品牌灯 */
        bool want_reconn_bound = (is_bound && s_bindings[bind_idx].auto_reconnect &&
                                  !ble_engine_is_virtual_mesh_mac(disc->addr.val));
        bool want_auto_brand   = (s_auto_connect_on_scan && s_scan_list[slot].brand != BRAND_UNKNOWN);
        if (!s_connecting_busy && (want_reconn_bound || want_auto_brand)) {
            bool already = false;
            int used = 0;
            for (int p = 0; p < MAX_LIGHT_PEERS; ++p) {
                if (s_peers[p].in_use) {
                    used++;
                    if (memcmp(s_peers[p].addr.val, disc->addr.val, 6) == 0) {
                        already = true;
                    }
                }
            }
            if (!already && used < MAX_LIGHT_PEERS) {
                s_connecting_busy = true;
                trigger_auto_conn = true;
                conn_msg.type          = WORK_START_CONNECT;
                conn_msg.u.conn.addr   = s_scan_list[slot].addr;
                conn_msg.u.conn.brand  = s_scan_list[slot].brand;
                conn_msg.u.conn.is_lcp = s_scan_list[slot].is_lcp;
                strncpy(conn_msg.u.conn.name, s_scan_list[slot].name, sizeof(conn_msg.u.conn.name) - 1U);
            }
        }
    }

    xSemaphoreGive(s_mux);

    if (trigger_auto_conn && s_work_q) {
        if (xQueueSend(s_work_q, &conn_msg, 0) != pdTRUE) {
            xSemaphoreTake(s_mux, portMAX_DELAY);
            s_connecting_busy = false;
            xSemaphoreGive(s_mux);
        }
    }
}

/* ========================================================================= */
/* GAP 统一事件处理                                                           */
/* ========================================================================= */

static int gap_event_cb(struct ble_gap_event *event, void *arg) {
    switch (event->type) {
        case BLE_GAP_EVENT_DISC:
            record_discovered_device(&event->disc);
            return 0;

        case BLE_GAP_EVENT_DISC_COMPLETE:
            xSemaphoreTake(s_mux, portMAX_DELAY);
            s_scanning = false;
            xSemaphoreGive(s_mux);
            ESP_LOGI(TAG, "BLE 扫描完成");
            return 0;

        case BLE_GAP_EVENT_CONNECT:
            if (arg != NULL) {
                ble_light_peer_t *peer = (ble_light_peer_t *)arg;
                uint16_t ch = event->connect.conn_handle;
                light_brand_t brand = BRAND_UNKNOWN;
                bool disc_all = false;

                xSemaphoreTake(s_mux, portMAX_DELAY);
                s_connecting_busy = false;
                if (event->connect.status == 0) {
                    peer->connected = true;
                    peer->conn_handle = ch;
                    brand = peer->brand;
                    disc_all = (brand == BRAND_UNKNOWN);
                    peer->discovering_all = disc_all;
                    ESP_LOGI(TAG, "已连接常亮灯 [%s] (%s), handle=%u",
                             peer->name, dongle_brand_name(peer->brand), ch);
                } else {
                    ESP_LOGW(TAG, "连接灯具 [%s] 失败 status=%d", peer->name, event->connect.status);
                    memset(peer, 0, sizeof(*peer));
                }
                xSemaphoreGive(s_mux);

                if (event->connect.status == 0) {
                    ble_gattc_exchange_mtu(ch, NULL, NULL);
                    if (disc_all) {
                        ble_gattc_disc_all_svcs(ch, gatt_svc_disc_cb, NULL);
                    } else {
                        const ble_uuid_t *svc_uuid = NULL;
                        if (brand == BRAND_GODOX_MESH)       svc_uuid = &k_uuid_godox_proxy_svc.u;
                        else if (brand == BRAND_ZHIYUN_ZYBL) svc_uuid = &k_uuid_zhiyun_svc.u;
                        else if (brand == BRAND_SIDANDE_SIS) svc_uuid = &k_uuid_sis_svc.u;
                        else if (brand == BRAND_SIDANDE_NOR) svc_uuid = &k_uuid_nor_svc.u;
                        if (svc_uuid) {
                            ble_gattc_disc_svc_by_uuid(ch, svc_uuid, gatt_svc_disc_cb, NULL);
                        }
                    }
                }
            } else {
                if (event->connect.status == 0) {
                    s_app_conn_handle = event->connect.conn_handle;
                    ESP_LOGI(TAG, "手机/上位机已连接 %s (handle=%u)", DONGLE_BLE_NAME, s_app_conn_handle);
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
                ESP_LOGI(TAG, "手机/上位机已断开，恢复 Peripheral 广播");
                start_peripheral_adv();
            } else {
                xSemaphoreTake(s_mux, portMAX_DELAY);
                ble_light_peer_t *peer = find_peer_by_conn_locked(event->disconnect.conn.conn_handle);
                if (peer) {
                    ESP_LOGI(TAG, "灯具 [%s] 已断开 (reason=%d)", peer->name, event->disconnect.reason);
                    memset(peer, 0, sizeof(*peer));
                }
                xSemaphoreGive(s_mux);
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
    if (!s_ble_synced) return;
    struct ble_hs_adv_fields fields;
    memset(&fields, 0, sizeof(fields));
    fields.flags = BLE_HS_ADV_F_DISC_GEN | BLE_HS_ADV_F_BREDR_UNSUP;
    fields.name = (uint8_t *)DONGLE_BLE_NAME;
    fields.name_len = (uint8_t)strlen(DONGLE_BLE_NAME);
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

static void start_scan_internal(uint32_t duration_ms, bool auto_connect) {
    if (!s_ble_synced) return;

    ble_gap_disc_cancel();

    xSemaphoreTake(s_mux, portMAX_DELAY);
    s_auto_connect_on_scan = auto_connect;
    s_scanning = true;
    xSemaphoreGive(s_mux);

    struct ble_gap_disc_params disc_params;
    memset(&disc_params, 0, sizeof(disc_params));
    disc_params.passive = 0;
    disc_params.filter_duplicates = 0;
    disc_params.itvl = 0x0050;
    disc_params.window = 0x0028;

    int rc = ble_gap_disc(s_own_addr_type, (int32_t)duration_ms, &disc_params, gap_event_cb, NULL);
    if (rc != 0) {
        xSemaphoreTake(s_mux, portMAX_DELAY);
        s_scanning = false;
        xSemaphoreGive(s_mux);
        ESP_LOGW(TAG, "启动 BLE 扫描失败 rc=%d", rc);
    } else {
        ESP_LOGI(TAG, "BLE 扫描已启动 (%lums, auto_conn=%d)", (unsigned long)duration_ms, auto_connect);
    }
}

static void execute_connect_internal(const ble_addr_t *addr, light_brand_t brand, bool is_lcp, const char *name) {
    if (!s_ble_synced || !addr || ble_engine_is_virtual_mesh_mac(addr->val)) {
        xSemaphoreTake(s_mux, portMAX_DELAY);
        s_connecting_busy = false;
        xSemaphoreGive(s_mux);
        return;
    }

    ble_gap_disc_cancel();

    xSemaphoreTake(s_mux, portMAX_DELAY);
    s_scanning = false;

    int free_slot = -1;
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (s_peers[i].in_use && memcmp(s_peers[i].addr.val, addr->val, 6) == 0) {
            s_connecting_busy = false;
            xSemaphoreGive(s_mux);
            return;
        }
        if (!s_peers[i].in_use && free_slot < 0) {
            free_slot = i;
        }
    }
    if (free_slot < 0) {
        s_connecting_busy = false;
        xSemaphoreGive(s_mux);
        ESP_LOGW(TAG, "灯具连接池已满 (最多 %d 台)", MAX_LIGHT_PEERS);
        return;
    }

    ble_light_peer_t *peer = &s_peers[free_slot];
    memset(peer, 0, sizeof(*peer));
    peer->in_use = true;
    peer->brand = brand;
    peer->is_lcp = is_lcp;
    peer->addr = *addr;
    peer->conn_handle = BLE_HS_CONN_HANDLE_NONE;
    strncpy(peer->name, (name && name[0]) ? name : "(device)", sizeof(peer->name) - 1U);
    xSemaphoreGive(s_mux);

    char mac_str[18];
    dongle_format_mac(addr->val, mac_str);
    ESP_LOGI(TAG, "发起 BLE Central 连接 -> [%s] %s (%s)",
             peer->name, mac_str, dongle_brand_name(brand));

    struct ble_gap_conn_params cparams = {
        .scan_itvl = 0x0040,
        .scan_window = 0x0020,
        .itvl_min = 12,
        .itvl_max = 24,
        .latency = 0,
        .supervision_timeout = 400,
        .min_ce_len = 0,
        .max_ce_len = 0,
    };

    int rc = ble_gap_connect(s_own_addr_type, addr, 6000, &cparams, gap_event_cb, peer);
    if (rc != 0) {
        ESP_LOGW(TAG, "ble_gap_connect 失败 rc=%d", rc);
        xSemaphoreTake(s_mux, portMAX_DELAY);
        memset(peer, 0, sizeof(*peer));
        s_connecting_busy = false;
        xSemaphoreGive(s_mux);
    }
}

/* ========================================================================= */
/* 5ms 节拍器（独立驱动本地闪光脉冲回暗 + 16 步灯光编程时间轴）               */
/* ========================================================================= */

static void post_group_dispatch(uint8_t gid) {
    if (!s_work_q) return;
    ble_work_msg_t msg;
    memset(&msg, 0, sizeof(msg));
    msg.type = WORK_DISPATCH_GROUP_STATE;
    msg.u.group_gid = gid;
    xQueueSend(s_work_q, &msg, 0);
}

static void apply_step_event_post(const timeline_step_t *st, uint8_t step_idx) {
    if (!st || !s_work_q) return;
    ble_work_msg_t msg;
    memset(&msg, 0, sizeof(msg));
    msg.type = WORK_DISPATCH_TIMELINE_EVENT;
    msg.u.tl_evt.step_idx   = step_idx;
    msg.u.tl_evt.brand_mask = st->brand_mask;
    msg.u.tl_evt.gid        = st->gid;
    msg.u.tl_evt.mode       = st->mode;
    msg.u.tl_evt.dim        = st->dim;
    msg.u.tl_evt.cct_100k   = (uint8_t)(clamp_u16(st->kelvin, 1800U, 10000U) / 100U);
    msg.u.tl_evt.hue        = st->hue;
    msg.u.tl_evt.sat        = st->sat;
    msg.u.tl_evt.fx_grp     = st->fx_grp;
    msg.u.tl_evt.fx_sub     = st->fx_sub;
    msg.u.tl_evt.flags      = st->flags;
    xQueueSend(s_work_q, &msg, 0);
}

static void tick_5ms_cb(void *arg) {
    (void)arg;
    if (s_local_flash_active) {
        if (s_local_flash_rem_ticks > 1U) {
            s_local_flash_rem_ticks--;
        } else {
            s_local_flash_rem_ticks = 0U;
            s_local_flash_active = false;
            if (s_work_q) {
                ble_work_msg_t msg;
                memset(&msg, 0, sizeof(msg));
                msg.type = WORK_DISPATCH_FLASH_EVENT;
                msg.u.flash_evt.fire_cmd    = 0x01U;
                msg.u.flash_evt.phase       = 0U;
                msg.u.flash_evt.brand_mask  = s_flash_cfg.brand_mask;
                msg.u.flash_evt.gid         = s_local_flash_gid;
                msg.u.flash_evt.dim         = s_flash_cfg.base_dim;
                msg.u.flash_evt.cct_100k    = (uint8_t)(clamp_u16(s_flash_cfg.base_cct, 1800U, 10000U) / 100U);
                msg.u.flash_evt.pulse_ticks = (uint16_t)((s_flash_cfg.pulse_ms + 4U) / 5U);
                msg.u.flash_evt.mode        = (s_flash_cfg.base_dim > 0U) ? X3P_MODE_CCT : X3P_MODE_OFF;
                xQueueSend(s_work_q, &msg, 0);
            }
        }
    }

    if (s_tl_status.running && !s_local_flash_active) {
        if (xSemaphoreTake(s_mux, 0) == pdTRUE) {
            if (s_tl_status.running && s_tl_status.total_steps > 0U) {
                uint8_t idx = s_tl_status.cur_step;
                if (idx >= s_tl_status.total_steps) idx = 0U;
                uint16_t dur = s_tl_steps[idx].dur_ticks;
                if (dur == 0U) dur = 100U;

                s_tl_status.step_elapsed_ticks++;
                if (s_tl_status.step_elapsed_ticks >= dur) {
                    s_tl_status.step_elapsed_ticks = 0U;
                    uint8_t next = (uint8_t)(idx + 1U);
                    if (next >= s_tl_status.total_steps) {
                        next = 0U;
                        if (s_tl_status.loop_cnt > 0U) {
                            s_tl_status.loop_cnt--;
                            if (s_tl_status.loop_cnt == 0U) {
                                s_tl_status.running = false;
                            }
                        }
                    }
                    s_tl_status.cur_step = next;
                    if (s_tl_status.running) {
                        timeline_step_t st = s_tl_steps[next];
                        xSemaphoreGive(s_mux);
                        apply_step_event_post(&st, next);
                        return;
                    }
                }
            }
            xSemaphoreGive(s_mux);
        }
    }
}

/* ========================================================================= */
/* BLE 工作线程 & NimBLE Host 线程                                            */
/* ========================================================================= */

static void ble_worker_task(void *param) {
    (void)param;
    ble_work_msg_t msg;
    while (true) {
        if (xQueueReceive(s_work_q, &msg, portMAX_DELAY) != pdTRUE) {
            continue;
        }
        switch (msg.type) {
            case WORK_DISPATCH_LIGHT:
            case WORK_DISPATCH_TIMELINE_EVENT:
                dispatch_timeline_drive_internal(&msg.u.tl_evt);
                break;

            case WORK_DISPATCH_FLASH_EVENT:
                dispatch_flash_pulse_internal(&msg.u.flash_evt);
                break;

            case WORK_DISPATCH_GROUP_STATE:
                dispatch_group_state_internal(msg.u.group_gid);
                break;

            case WORK_SYNC_SINGLE_PEER:
                sync_single_peer_internal(msg.u.peer_mac);
                break;

            case WORK_START_CONNECT:
                execute_connect_internal(&msg.u.conn.addr, msg.u.conn.brand, msg.u.conn.is_lcp, msg.u.conn.name);
                break;

            case WORK_START_SCAN:
                start_scan_internal(msg.u.scan.duration_ms, msg.u.scan.auto_conn);
                break;

            case WORK_SAVE_MESH_SEQ: {
                godox_mesh_cfg_t snap;
                xSemaphoreTake(s_mux, portMAX_DELAY);
                snap = s_mesh_cfg;
                xSemaphoreGive(s_mux);
                save_mesh_cfg_nvs(&snap);
                break;
            }

            default:
                break;
        }
    }
}

static void ble_on_sync(void) {
    ble_hs_id_infer_auto(0, &s_own_addr_type);
    ble_svc_gap_device_name_set(DONGLE_BLE_NAME);
    s_ble_synced = true;
    ESP_LOGI(TAG, "NimBLE 5.0 就绪, 蓝牙广播名: %s (%s)", DONGLE_BLE_NAME, DONGLE_FW_VERSION);
    start_peripheral_adv();

    /* 开机自动发起一次 8 秒主动扫描，自动发现并回连 NVS 已绑定设备与周围三品牌灯具 */
    ble_engine_start_scan(8000U, true);
}

static void ble_on_reset(int reason) {
    ESP_LOGW(TAG, "NimBLE Host 复位 reason=%d", reason);
    s_ble_synced = false;
}

static void nimble_host_task(void *param) {
    (void)param;
    nimble_port_run();
    nimble_port_freertos_deinit();
}

/* ========================================================================= */
/* 公共控制 API 实现                                                          */
/* ========================================================================= */

esp_err_t ble_engine_init(void) {
    s_mux = xSemaphoreCreateMutex();
    s_work_q = xQueueCreate(32, sizeof(ble_work_msg_t));
    if (!s_mux || !s_work_q) {
        return ESP_ERR_NO_MEM;
    }

    x3p_uart_parser_init(&s_ble_host_parser, X3P_ROLE_MCU);
    load_defaults_and_nvs();

    ESP_ERROR_CHECK(nimble_port_init());
    ble_hs_cfg.sync_cb = ble_on_sync;
    ble_hs_cfg.reset_cb = ble_on_reset;
    ble_svc_gap_init();
    ble_svc_gatt_init();
    ESP_ERROR_CHECK(ble_gatts_count_cfg(k_gatt_svcs));
    ESP_ERROR_CHECK(ble_gatts_add_svcs(k_gatt_svcs));

    xTaskCreate(ble_worker_task, "ble_worker", 5120, NULL, 9, NULL);
    nimble_port_freertos_init(nimble_host_task);

    const esp_timer_create_args_t targs = {
        .callback = tick_5ms_cb,
        .name = "dongle_5ms",
    };
    ESP_ERROR_CHECK(esp_timer_create(&targs, &s_tick_timer));
    ESP_ERROR_CHECK(esp_timer_start_periodic(s_tick_timer, 5000U)); /* 5ms */

    return ESP_OK;
}

esp_err_t ble_engine_start_scan(uint32_t duration_ms, bool auto_connect_known) {
    if (!s_work_q) return ESP_ERR_INVALID_STATE;
    if (duration_ms < 1000U) duration_ms = 5000U;
    ble_work_msg_t msg = {
        .type = WORK_START_SCAN,
        .u.scan = { .duration_ms = duration_ms, .auto_conn = auto_connect_known }
    };
    return (xQueueSend(s_work_q, &msg, pdMS_TO_TICKS(50)) == pdTRUE) ? ESP_OK : ESP_ERR_TIMEOUT;
}

bool ble_engine_is_scanning(void) {
    return s_scanning;
}

static int scan_item_cmp(const void *pa, const void *pb) {
    const ble_scan_item_t *a = (const ble_scan_item_t *)pa;
    const ble_scan_item_t *b = (const ble_scan_item_t *)pb;

    /* 1. 已识别三品牌常亮灯严格置顶 */
    int ka = (a->brand != BRAND_UNKNOWN) ? 1 : 0;
    int kb = (b->brand != BRAND_UNKNOWN) ? 1 : 0;
    if (ka != kb) return kb - ka;

    /* 2. 有名称设备排在 (unnamed) 之前 */
    int na = (strcmp(a->name, "(unnamed)") != 0) ? 1 : 0;
    int nb = (strcmp(b->name, "(unnamed)") != 0) ? 1 : 0;
    if (na != nb) return nb - na;

    /* 3. 按 RSSI 信号从强到弱排序 */
    if (a->rssi != b->rssi) return (int)b->rssi - (int)a->rssi;

    return memcmp(a->addr.val, b->addr.val, 6);
}

static ble_scan_item_t s_sorted_scan_buf[MAX_SCAN_RESULTS];

size_t ble_engine_get_scan_list(ble_scan_item_t *out, size_t max_items) {
    if (!out || max_items == 0U) return 0U;
    size_t total = 0U;

    xSemaphoreTake(s_mux, portMAX_DELAY);
    for (int i = 0; i < MAX_SCAN_RESULTS; ++i) {
        if (s_scan_list[i].valid) {
            s_sorted_scan_buf[total++] = s_scan_list[i];
        }
    }
    if (total > 1U) {
        qsort(s_sorted_scan_buf, total, sizeof(ble_scan_item_t), scan_item_cmp);
    }
    size_t copy_cnt = (total < max_items) ? total : max_items;
    if (copy_cnt > 0U) {
        memcpy(out, s_sorted_scan_buf, copy_cnt * sizeof(ble_scan_item_t));
    }
    xSemaphoreGive(s_mux);

    return copy_cnt;
}

size_t ble_engine_get_peers(ble_light_peer_t *out, size_t max_items) {
    if (!out || max_items == 0U) return 0U;
    size_t cnt = 0U;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    for (int i = 0; i < MAX_LIGHT_PEERS && cnt < max_items; ++i) {
        if (s_peers[i].in_use) {
            out[cnt++] = s_peers[i];
        }
    }
    xSemaphoreGive(s_mux);
    return cnt;
}

int ble_engine_connected_light_count(void) {
    int cnt = 0;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (s_peers[i].connected) cnt++;
    }
    xSemaphoreGive(s_mux);
    return cnt;
}

bool ble_engine_is_app_connected(void) {
    return (s_app_conn_handle != BLE_HS_CONN_HANDLE_NONE);
}

esp_err_t ble_engine_connect_by_index(int scan_idx, light_brand_t override_brand) {
    if (scan_idx < 0 || scan_idx >= MAX_SCAN_RESULTS) {
        return ESP_ERR_INVALID_ARG;
    }

    ble_scan_item_t target;
    bool found = false;

    xSemaphoreTake(s_mux, portMAX_DELAY);
    size_t total = 0U;
    for (int i = 0; i < MAX_SCAN_RESULTS; ++i) {
        if (s_scan_list[i].valid) {
            s_sorted_scan_buf[total++] = s_scan_list[i];
        }
    }
    if (total > 1U) {
        qsort(s_sorted_scan_buf, total, sizeof(ble_scan_item_t), scan_item_cmp);
    }
    if ((size_t)scan_idx < total) {
        target = s_sorted_scan_buf[scan_idx];
        found = true;
    }
    xSemaphoreGive(s_mux);

    if (!found) {
        return ESP_ERR_INVALID_ARG;
    }

    light_brand_t b = (override_brand != BRAND_UNKNOWN) ? override_brand : target.brand;

    ble_work_msg_t msg;
    memset(&msg, 0, sizeof(msg));
    msg.type = WORK_START_CONNECT;
    msg.u.conn.addr = target.addr;
    msg.u.conn.brand = b;
    msg.u.conn.is_lcp = target.is_lcp;
    strncpy(msg.u.conn.name, target.name, sizeof(msg.u.conn.name) - 1U);
    return (xQueueSend(s_work_q, &msg, pdMS_TO_TICKS(100)) == pdTRUE) ? ESP_OK : ESP_ERR_TIMEOUT;
}

esp_err_t ble_engine_connect_by_mac(const uint8_t mac[6], uint8_t addr_type, light_brand_t override_brand) {
    if (!mac || !s_work_q || ble_engine_is_virtual_mesh_mac(mac)) return ESP_ERR_INVALID_ARG;

    ble_work_msg_t msg;
    memset(&msg, 0, sizeof(msg));
    msg.type = WORK_START_CONNECT;
    memcpy(msg.u.conn.addr.val, mac, 6);
    msg.u.conn.addr.type = addr_type;
    msg.u.conn.brand = override_brand;
    dongle_format_mac(mac, msg.u.conn.name);

    xSemaphoreTake(s_mux, portMAX_DELAY);
    int bidx = find_binding_by_mac_locked(mac);
    if (bidx >= 0) {
        msg.u.conn.addr.type = s_bindings[bidx].addr_type;
        if (override_brand == BRAND_UNKNOWN) msg.u.conn.brand = s_bindings[bidx].brand;
        msg.u.conn.is_lcp = s_bindings[bidx].is_lcp;
        if (s_bindings[bidx].name[0]) {
            strncpy(msg.u.conn.name, s_bindings[bidx].name, sizeof(msg.u.conn.name) - 1U);
        }
    }
    for (int i = 0; i < MAX_SCAN_RESULTS; ++i) {
        if (s_scan_list[i].valid && memcmp(s_scan_list[i].addr.val, mac, 6) == 0) {
            msg.u.conn.addr = s_scan_list[i].addr;
            if (override_brand == BRAND_UNKNOWN && s_scan_list[i].brand != BRAND_UNKNOWN) {
                msg.u.conn.brand = s_scan_list[i].brand;
            }
            msg.u.conn.is_lcp = s_scan_list[i].is_lcp;
            strncpy(msg.u.conn.name, s_scan_list[i].name, sizeof(msg.u.conn.name) - 1U);
            break;
        }
    }
    xSemaphoreGive(s_mux);

    return (xQueueSend(s_work_q, &msg, pdMS_TO_TICKS(100)) == pdTRUE) ? ESP_OK : ESP_ERR_TIMEOUT;
}

esp_err_t ble_engine_disconnect_peer(int peer_idx) {
    uint16_t ch = BLE_HS_CONN_HANDLE_NONE;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    int cur = 0;
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (s_peers[i].in_use) {
            if (cur == peer_idx) {
                ch = s_peers[i].conn_handle;
                break;
            }
            cur++;
        }
    }
    xSemaphoreGive(s_mux);
    if (ch == BLE_HS_CONN_HANDLE_NONE) {
        return ESP_ERR_NOT_FOUND;
    }
    int rc = ble_gap_terminate(ch, BLE_ERR_REM_USER_CONN_TERM);
    return (rc == 0) ? ESP_OK : ESP_FAIL;
}

esp_err_t ble_engine_disconnect_by_mac(const uint8_t mac[6]) {
    if (!mac) return ESP_ERR_INVALID_ARG;
    uint16_t ch = BLE_HS_CONN_HANDLE_NONE;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
        if (s_peers[i].in_use && memcmp(s_peers[i].addr.val, mac, 6) == 0) {
            ch = s_peers[i].conn_handle;
            break;
        }
    }
    xSemaphoreGive(s_mux);
    if (ch == BLE_HS_CONN_HANDLE_NONE) {
        return ESP_ERR_NOT_FOUND;
    }
    int rc = ble_gap_terminate(ch, BLE_ERR_REM_USER_CONN_TERM);
    return (rc == 0) ? ESP_OK : ESP_FAIL;
}

/* ========================================================================= */
/* 引闪器分组影子状态 & 灯具固定绑定表 API (NVS 持久化)                        */
/* ========================================================================= */

size_t ble_engine_get_groups(light_group_state_t *out, size_t max_items) {
    if (!out || max_items == 0U) return 0U;
    size_t n = (max_items < NUM_LIGHT_GROUPS) ? max_items : NUM_LIGHT_GROUPS;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    memcpy(out, s_groups, n * sizeof(light_group_state_t));
    xSemaphoreGive(s_mux);
    return n;
}

bool ble_engine_get_group(uint8_t gid, light_group_state_t *out) {
    int idx = x3p_gid_to_idx(gid);
    if (idx < 0 || idx >= NUM_LIGHT_GROUPS || !out) return false;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    *out = s_groups[idx];
    xSemaphoreGive(s_mux);
    return true;
}

static void sync_group_to_x3_uart(const light_group_state_t *g) {
    if (!g) return;
    x3_uart_stats_t us;
    dongle_get_uart_stats(&us);
    if (dongle_get_mode() != DONGLE_MODE_X3_TYPEC && !us.x3_online) {
        return;
    }

    uint8_t tx[24];
    x3p_cmd_b1_realtime_t b1 = {
        .brand_mask = DEFAULT_BRAND_MASK,
        .ch_grp     = g->gid,
        .power_on   = (g->enabled && g->light_mode != X3P_MODE_OFF && g->dim > 0U) ? 1U : 0U,
        .dim        = g->dim,
        .cct_100k   = (uint8_t)(clamp_u16(g->kelvin, 1800U, 10000U) / 100U),
        .mode       = g->enabled ? g->light_mode : X3P_MODE_OFF,
    };
    size_t n1 = x3p_encode_b1_realtime(&b1, tx, sizeof(tx));
    if (n1 > 0U) {
        dongle_uart_send_raw(tx, n1);
    }
    if (g->enabled && (g->light_mode == X3P_MODE_HSI || g->light_mode == X3P_MODE_FX)) {
        x3p_cmd_b2_hsi_fx_t b2 = {
            .hue               = g->hue,
            .sat               = g->sat,
            .fx_grp            = g->fx_grp,
            .fx_sub            = g->fx_sub,
            .single_flash_trig = 0U,
        };
        size_t n2 = x3p_encode_b2_hsi_fx(&b2, tx, sizeof(tx));
        if (n2 > 0U) {
            dongle_uart_send_raw(tx, n2);
        }
    }
}

esp_err_t ble_engine_set_group_state(uint8_t gid, const light_group_state_t *st, bool sync_to_x3) {
    int idx = x3p_gid_to_idx(gid);
    if (idx < 0 || idx >= NUM_LIGHT_GROUPS || !st) {
        return ESP_ERR_INVALID_ARG;
    }

    light_group_state_t clamped = *st;
    clamped.gid     = gid;
    clamped.dim     = (clamped.dim > 100U) ? 100U : clamped.dim;
    clamped.kelvin  = clamp_u16(clamped.kelvin, 1800U, 10000U);
    clamped.hue     = (clamped.hue > 360U) ? 360U : clamped.hue;
    clamped.sat     = (clamped.sat > 100U) ? 100U : clamped.sat;
    if (clamped.light_mode > X3P_MODE_FX) clamped.light_mode = X3P_MODE_CCT;
    if (clamped.enabled && clamped.light_mode == X3P_MODE_OFF) clamped.light_mode = X3P_MODE_CCT;
    clamped.x3_mode = clamped.enabled ? 1U : 0U;
    x3p_format_godox_power(clamped.power_raw, clamped.power_label, sizeof(clamped.power_label));
    clamped.last_sync_ms = esp_timer_get_time() / 1000LL;

    xSemaphoreTake(s_mux, portMAX_DELAY);
    s_groups[idx] = clamped;
    xSemaphoreGive(s_mux);

    post_group_dispatch(gid);

    if (sync_to_x3) {
        sync_group_to_x3_uart(&clamped);
    }
    return ESP_OK;
}

esp_err_t ble_engine_set_group_policy_batch(uint8_t gid, uint8_t sync_policy) {
    if (sync_policy > SYNC_POLICY_HYBRID_BOTH || x3p_gid_to_idx(gid) < 0) {
        return ESP_ERR_INVALID_ARG;
    }
    bool changed = false;
    esp_err_t err = ESP_OK;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    for (int i = 0; i < MAX_GROUP_BINDINGS; ++i) {
        if (s_bindings[i].valid && s_bindings[i].gid == gid) {
            s_bindings[i].sync_policy = sync_policy;
            changed = true;
        }
    }
    if (changed) {
        err = save_bindings_nvs_locked();
    }
    xSemaphoreGive(s_mux);

    if (changed) {
        post_group_dispatch(gid);
    }
    return err;
}

size_t ble_engine_get_bindings(light_group_binding_t *out, size_t max_items) {
    if (!out || max_items == 0U) return 0U;
    size_t n = (max_items < MAX_GROUP_BINDINGS) ? max_items : MAX_GROUP_BINDINGS;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    memcpy(out, s_bindings, n * sizeof(light_group_binding_t));
    xSemaphoreGive(s_mux);
    return n;
}

bool ble_engine_find_binding_by_mac(const uint8_t mac[6], light_group_binding_t *out, int *out_slot) {
    if (!mac) return false;
    bool found = false;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    int idx = find_binding_by_mac_locked(mac);
    if (idx >= 0) {
        if (out) *out = s_bindings[idx];
        if (out_slot) *out_slot = idx;
        found = true;
    }
    xSemaphoreGive(s_mux);
    return found;
}

esp_err_t ble_engine_upsert_binding(const light_group_binding_t *item, int *out_slot) {
    if (!item) return ESP_ERR_INVALID_ARG;
    if (item->sync_policy > SYNC_POLICY_HYBRID_BOTH) return ESP_ERR_INVALID_ARG;
    if (item->gid != X3P_GID_NONE && x3p_gid_to_idx(item->gid) < 0) {
        return ESP_ERR_INVALID_ARG;
    }

    esp_err_t err = ESP_OK;
    int slot = -1;
    uint8_t sync_gid = item->gid;
    bool is_virtual = ble_engine_is_virtual_mesh_mac(item->mac);

    xSemaphoreTake(s_mux, portMAX_DELAY);
    slot = find_binding_by_mac_locked(item->mac);
    if (slot < 0) {
        for (int i = 0; i < MAX_GROUP_BINDINGS; ++i) {
            if (!s_bindings[i].valid) {
                slot = i;
                break;
            }
        }
    }
    if (slot < 0) {
        xSemaphoreGive(s_mux);
        return ESP_ERR_NO_MEM;
    }

    light_group_binding_t rec = *item;
    rec.valid = true;
    if (rec.brand == BRAND_UNKNOWN) {
        /* 尝试从扫描列表或已连接列表继承品牌与名称 */
        for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
            if (s_peers[i].in_use && memcmp(s_peers[i].addr.val, rec.mac, 6) == 0) {
                rec.brand     = s_peers[i].brand;
                rec.is_lcp    = s_peers[i].is_lcp;
                rec.addr_type = s_peers[i].addr.type;
                if (!rec.name[0]) strncpy(rec.name, s_peers[i].name, sizeof(rec.name) - 1U);
                break;
            }
        }
        if (rec.brand == BRAND_UNKNOWN) {
            for (int i = 0; i < MAX_SCAN_RESULTS; ++i) {
                if (s_scan_list[i].valid && memcmp(s_scan_list[i].addr.val, rec.mac, 6) == 0) {
                    rec.brand     = s_scan_list[i].brand;
                    rec.is_lcp    = s_scan_list[i].is_lcp;
                    rec.addr_type = s_scan_list[i].addr.type;
                    if (!rec.name[0]) strncpy(rec.name, s_scan_list[i].name, sizeof(rec.name) - 1U);
                    break;
                }
            }
        }
    }
    if (!rec.name[0]) {
        if (is_virtual && rec.mesh_dst != 0U) {
            snprintf(rec.name, sizeof(rec.name), "GD_%04X", rec.mesh_dst);
        } else {
            dongle_format_mac(rec.mac, rec.name);
        }
    }

    s_bindings[slot] = rec;
    err = save_bindings_nvs_locked();
    xSemaphoreGive(s_mux);

    if (out_slot) *out_slot = slot;

    char mac_str[18];
    dongle_format_mac(rec.mac, mac_str);
    ESP_LOGI(TAG, "绑定持久化槽 #%d: [%s] %s (%s) -> 组 %s, 策略=%s, dst=0x%04X",
             slot, rec.name, mac_str, dongle_brand_name(rec.brand),
             x3p_gid_label(rec.gid), dongle_policy_name(rec.sync_policy), rec.mesh_dst);

    if (sync_gid != X3P_GID_NONE) {
        post_group_dispatch(sync_gid);
    }

    /* 若绑定的真实蓝牙灯尚未连接，自动发起一次连接 */
    if (!is_virtual && rec.auto_reconnect && rec.gid != X3P_GID_NONE) {
        ble_light_peer_t tmp;
        if (!find_connected_peer_by_mac_snap(rec.mac, &tmp)) {
            ble_engine_connect_by_mac(rec.mac, rec.addr_type, rec.brand);
        }
    }

    return err;
}

esp_err_t ble_engine_unbind_mac(const uint8_t mac[6], bool remove_entry) {
    if (!mac) return ESP_ERR_INVALID_ARG;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    int slot = find_binding_by_mac_locked(mac);
    if (slot < 0) {
        xSemaphoreGive(s_mux);
        return ESP_ERR_NOT_FOUND;
    }
    if (remove_entry) {
        memset(&s_bindings[slot], 0, sizeof(s_bindings[slot]));
    } else {
        s_bindings[slot].gid = X3P_GID_NONE;
    }
    esp_err_t err = save_bindings_nvs_locked();
    xSemaphoreGive(s_mux);
    return err;
}

esp_err_t ble_engine_unbind_slot(int slot_idx, bool remove_entry) {
    if (slot_idx < 0 || slot_idx >= MAX_GROUP_BINDINGS) return ESP_ERR_INVALID_ARG;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    if (!s_bindings[slot_idx].valid) {
        xSemaphoreGive(s_mux);
        return ESP_ERR_NOT_FOUND;
    }
    if (remove_entry) {
        memset(&s_bindings[slot_idx], 0, sizeof(s_bindings[slot_idx]));
    } else {
        s_bindings[slot_idx].gid = X3P_GID_NONE;
    }
    esp_err_t err = save_bindings_nvs_locked();
    xSemaphoreGive(s_mux);
    return err;
}

/* ========================================================================= */
/* 实时控灯 / 闪光同步 / 时间轴编程 / 神牛 Mesh 配置                          */
/* ========================================================================= */

void ble_engine_apply_light(const light_live_state_t *st, bool sync_to_x3) {
    if (!st) return;

    light_live_state_t clamped = *st;
    clamped.dim    = (clamped.dim > 100U) ? 100U : clamped.dim;
    clamped.kelvin = clamp_u16(clamped.kelvin, 1800U, 10000U);
    clamped.hue    = (clamped.hue > 360U) ? 360U : clamped.hue;
    clamped.sat    = (clamped.sat > 100U) ? 100U : clamped.sat;
    if (clamped.brand_mask == 0U) clamped.brand_mask = DEFAULT_BRAND_MASK;

    xSemaphoreTake(s_mux, portMAX_DELAY);
    s_live_state = clamped;
    xSemaphoreGive(s_mux);

    ble_work_msg_t msg;
    memset(&msg, 0, sizeof(msg));
    msg.type = WORK_DISPATCH_LIGHT;
    msg.u.tl_evt.step_idx   = 0xFFU;
    msg.u.tl_evt.brand_mask = clamped.brand_mask;
    msg.u.tl_evt.gid        = X3P_GID_NONE;
    msg.u.tl_evt.mode       = clamped.mode;
    msg.u.tl_evt.dim        = clamped.dim;
    msg.u.tl_evt.cct_100k   = (uint8_t)(clamped.kelvin / 100U);
    msg.u.tl_evt.hue        = clamped.hue;
    msg.u.tl_evt.sat        = clamped.sat;
    msg.u.tl_evt.fx_grp     = clamped.fx_grp;
    msg.u.tl_evt.fx_sub     = clamped.fx_sub;
    msg.u.tl_evt.flags      = 0U;
    if (s_work_q) {
        xQueueSend(s_work_q, &msg, 0);
    }

    if (sync_to_x3 && dongle_get_mode() == DONGLE_MODE_X3_TYPEC) {
        uint8_t tx[24];
        x3p_cmd_b1_realtime_t b1 = {
            .brand_mask = clamped.brand_mask,
            .ch_grp     = X3P_GID_NONE,
            .power_on   = (clamped.mode != X3P_MODE_OFF && clamped.dim > 0U) ? 1U : 0U,
            .dim        = clamped.dim,
            .cct_100k   = (uint8_t)(clamped.kelvin / 100U),
            .mode       = clamped.mode,
        };
        size_t n1 = x3p_encode_b1_realtime(&b1, tx, sizeof(tx));
        if (n1 > 0U) {
            dongle_uart_send_raw(tx, n1);
        }
        if (clamped.mode == X3P_MODE_HSI || clamped.mode == X3P_MODE_FX) {
            x3p_cmd_b2_hsi_fx_t b2 = {
                .hue = clamped.hue,
                .sat = clamped.sat,
                .fx_grp = clamped.fx_grp,
                .fx_sub = clamped.fx_sub,
                .single_flash_trig = 0U,
            };
            size_t n2 = x3p_encode_b2_hsi_fx(&b2, tx, sizeof(tx));
            if (n2 > 0U) {
                dongle_uart_send_raw(tx, n2);
            }
        }
    }
}

void ble_engine_get_live_state(light_live_state_t *out) {
    if (!out) return;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    *out = s_live_state;
    xSemaphoreGive(s_mux);
}

void ble_engine_get_flash_cfg(flash_sync_cfg_t *out) {
    if (!out) return;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    *out = s_flash_cfg;
    xSemaphoreGive(s_mux);
}

esp_err_t ble_engine_set_flash_cfg(const flash_sync_cfg_t *cfg, bool save_nvs) {
    if (!cfg) return ESP_ERR_INVALID_ARG;
    flash_sync_cfg_t c = *cfg;
    c.pulse_ms   = clamp_u16(c.pulse_ms, 10U, 5000U);
    c.peak_dim   = (c.peak_dim > 100U) ? 100U : c.peak_dim;
    c.peak_cct   = clamp_u16(c.peak_cct, 1800U, 10000U);
    c.base_dim   = (c.base_dim > 100U) ? 100U : c.base_dim;
    c.base_cct   = clamp_u16(c.base_cct, 1800U, 10000U);
    if (c.brand_mask == 0U) c.brand_mask = DEFAULT_BRAND_MASK;

    xSemaphoreTake(s_mux, portMAX_DELAY);
    s_flash_cfg = c;
    xSemaphoreGive(s_mux);

    return save_nvs ? save_flash_cfg_nvs(&c) : ESP_OK;
}

void ble_engine_trigger_group_flash(uint8_t gid, uint16_t override_ms) {
    flash_sync_cfg_t cfg;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    cfg = s_flash_cfg;
    xSemaphoreGive(s_mux);

    uint16_t ms = (override_ms >= 10U) ? clamp_u16(override_ms, 10U, 5000U) : cfg.pulse_ms;
    uint32_t ticks = (uint32_t)((ms + 4U) / 5U);
    if (ticks < 2U) ticks = 2U;

    s_local_flash_gid       = gid;
    s_local_flash_rem_ticks = ticks;
    s_local_flash_active    = true;
    s_fire_cnt_u8++;

    ble_work_msg_t msg;
    memset(&msg, 0, sizeof(msg));
    msg.type = WORK_DISPATCH_FLASH_EVENT;
    msg.u.flash_evt.fire_cmd    = 0x09U;
    msg.u.flash_evt.phase       = 1U;
    msg.u.flash_evt.brand_mask  = cfg.brand_mask;
    msg.u.flash_evt.gid         = gid;
    msg.u.flash_evt.dim         = cfg.peak_dim;
    msg.u.flash_evt.cct_100k    = (uint8_t)(cfg.peak_cct / 100U);
    msg.u.flash_evt.pulse_ticks = (uint16_t)ticks;
    msg.u.flash_evt.mode        = X3P_MODE_CCT;
    if (s_work_q) {
        xQueueSend(s_work_q, &msg, 0);
    }
}

void ble_engine_trigger_flash_pulse(uint16_t override_ms) {
    ble_engine_trigger_group_flash(X3P_GID_ALL, override_ms);
}

bool ble_engine_is_flashing(void) {
    return s_local_flash_active;
}

void ble_engine_prog_load_preset(uint8_t preset_id, bool auto_play) {
    timeline_step_t first_step;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    load_preset_steps_locked(preset_id);
    s_tl_status.running = auto_play;
    first_step = s_tl_steps[0];
    xSemaphoreGive(s_mux);

    ESP_LOGI(TAG, "加载灯光编程预设 #%u (auto_play=%d)", preset_id, auto_play);
    if (auto_play) {
        apply_step_event_post(&first_step, 0U);
    }
}

void ble_engine_prog_set_running(bool play) {
    timeline_step_t cur_step;
    uint8_t idx = 0U;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    s_tl_status.running = play;
    s_tl_status.step_elapsed_ticks = 0U;
    idx = (s_tl_status.cur_step < s_tl_status.total_steps) ? s_tl_status.cur_step : 0U;
    cur_step = s_tl_steps[idx];
    xSemaphoreGive(s_mux);

    ESP_LOGI(TAG, "灯光编程引擎 -> %s (step=%u)", play ? "PLAY" : "STOP", idx);
    if (play) {
        apply_step_event_post(&cur_step, idx);
    }
}

void ble_engine_prog_write_step(uint8_t step_idx, const timeline_step_t *step) {
    if (step_idx >= MAX_TIMELINE_STEPS || !step) return;
    timeline_step_t s = *step;
    if (s.brand_mask == 0U) s.brand_mask = DEFAULT_BRAND_MASK;
    if (s.dim > 100U) s.dim = 100U;
    s.kelvin = clamp_u16(s.kelvin, 1800U, 10000U);
    if (s.hue > 360U) s.hue = 360U;
    if (s.sat > 100U) s.sat = 100U;
    if (s.dur_ticks == 0U) s.dur_ticks = 100U;

    xSemaphoreTake(s_mux, portMAX_DELAY);
    s_tl_steps[step_idx] = s;
    if (step_idx + 1U > s_tl_status.total_steps) {
        s_tl_status.total_steps = (uint8_t)(step_idx + 1U);
    }
    xSemaphoreGive(s_mux);
}

void ble_engine_get_prog_status(timeline_status_t *out) {
    if (!out) return;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    *out = s_tl_status;
    xSemaphoreGive(s_mux);
}

size_t ble_engine_get_prog_steps(timeline_step_t *out, size_t max_items) {
    if (!out || max_items == 0U) return 0U;
    size_t n = (max_items < MAX_TIMELINE_STEPS) ? max_items : MAX_TIMELINE_STEPS;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    memcpy(out, s_tl_steps, n * sizeof(timeline_step_t));
    xSemaphoreGive(s_mux);
    return n;
}

void ble_engine_get_mesh_cfg(godox_mesh_cfg_t *out) {
    if (!out) return;
    xSemaphoreTake(s_mux, portMAX_DELAY);
    *out = s_mesh_cfg;
    xSemaphoreGive(s_mux);
}

esp_err_t ble_engine_set_mesh_cfg(const godox_mesh_cfg_t *cfg, bool save_nvs) {
    if (!cfg) return ESP_ERR_INVALID_ARG;
    godox_mesh_cfg_t c = *cfg;
    if (c.src_addr == 0U) c.src_addr = 0x00F0U;
    if (c.dst_addr == 0U) c.dst_addr = 0xC001U;
    if (c.ttl == 0U || c.ttl > 127U) c.ttl = 10U;

    xSemaphoreTake(s_mux, portMAX_DELAY);
    s_mesh_cfg = c;
    godox_mesh_ctx_init(&s_godox_ctx, c.net_key, c.app_key, c.iv_index, c.src_addr, c.dst_addr, c.ttl);
    xSemaphoreGive(s_mux);

    ESP_LOGI(TAG, "更新神牛 Mesh 密钥: dst=0x%04X src=0x%04X iv=%lu seq=%lu",
             c.dst_addr, c.src_addr, (unsigned long)c.iv_index, (unsigned long)c.seq);
    return save_nvs ? save_mesh_cfg_nvs(&c) : ESP_OK;
}

/* ========================================================================= */
/* 0xF0 0xBB (组属性镜像) & 0xF0 0xBC (组绑定双向同步) 协同处理               */
/* ========================================================================= */

static void apply_prop_to_group_locked(light_group_state_t *g, uint8_t key, uint8_t val, int64_t now_ms) {
    switch (key) {
        case X3P_PROP_GRP_MODE_B1:
        case X3P_PROP_GRP_MODE_B2:
            g->x3_mode = val;
            g->enabled = (val != 0U);
            g->light_mode = g->enabled ? ((g->light_mode == X3P_MODE_OFF) ? X3P_MODE_CCT : g->light_mode) : X3P_MODE_OFF;
            g->last_sync_ms = now_ms;
            break;

        case X3P_PROP_GRP_POWER:
            g->power_raw = val;
            x3p_format_godox_power(val, g->power_label, sizeof(g->power_label));
            g->dim = x3p_godox_power_to_dim(val);
            if (val == 0xFFU) {
                g->enabled = false;
                g->light_mode = X3P_MODE_OFF;
            } else {
                g->enabled = true;
                if (g->light_mode == X3P_MODE_OFF) g->light_mode = X3P_MODE_CCT;
            }
            g->last_sync_ms = now_ms;
            break;

        case X3P_PROP_MODEL_ON:
            g->model_on = (val != 0U);
            if (g->model_on && !g->enabled) {
                g->enabled = true;
                if (g->light_mode == X3P_MODE_OFF) g->light_mode = X3P_MODE_CCT;
            }
            g->last_sync_ms = now_ms;
            break;

        case X3P_PROP_MODEL_DIM: {
            uint8_t d = (val > 100U) ? 100U : val;
            g->model_dim = d;
            g->dim = d;
            g->power_raw = x3p_dim_to_godox_power(d);
            x3p_format_godox_power(g->power_raw, g->power_label, sizeof(g->power_label));
            g->enabled = (d > 0U);
            if (g->enabled && g->light_mode == X3P_MODE_OFF) g->light_mode = X3P_MODE_CCT;
            g->last_sync_ms = now_ms;
            break;
        }

        case X3P_PROP_MODEL_CCT:
        case X3P_PROP_LED_CCT:
            if (val >= 0x12U && val <= 0x64U) {
                g->kelvin = (uint16_t)val * 100U;
                g->last_sync_ms = now_ms;
            }
            break;

        default:
            break;
    }
}

static void handle_group_prop_mirror_internal(const x3p_evt_group_prop_mirror_t *evt) {
    if (!evt) return;
    int64_t now_ms = esp_timer_get_time() / 1000LL;

    if (evt->flags & X3P_GPM_FLAG_SHORT_D5) {
        /* 0xD5 全局短命令：0x89 总开 / 0x88 总关 */
        bool turn_on = (evt->prop_key == X3P_SHORT_LIGHTS_ON);
        bool turn_off = (evt->prop_key == X3P_SHORT_LIGHTS_OFF);
        if (!turn_on && !turn_off) return;

        xSemaphoreTake(s_mux, portMAX_DELAY);
        for (int i = 0; i < NUM_LIGHT_GROUPS; ++i) {
            s_groups[i].model_on = turn_on;
            if (turn_on && i < NUM_MAIN_GROUPS) {
                s_groups[i].enabled = true;
                if (s_groups[i].light_mode == X3P_MODE_OFF) s_groups[i].light_mode = X3P_MODE_CCT;
            }
            s_groups[i].last_sync_ms = now_ms;
        }
        xSemaphoreGive(s_mux);

        ESP_LOGI(TAG, "0xBB 全局短命令 0x%02X -> %s", evt->prop_key, turn_on ? "常亮总开" : "常亮总关");
        post_group_dispatch(X3P_GID_ALL);
        return;
    }

    /* 0xA9 组属性镜像 */
    xSemaphoreTake(s_mux, portMAX_DELAY);
    if (evt->gid == X3P_GID_ALL) {
        for (int i = 0; i < NUM_LIGHT_GROUPS; ++i) {
            apply_prop_to_group_locked(&s_groups[i], evt->prop_key, evt->prop_val, now_ms);
        }
    } else {
        int idx = x3p_gid_to_idx(evt->gid);
        if (idx >= 0 && idx < NUM_LIGHT_GROUPS) {
            apply_prop_to_group_locked(&s_groups[idx], evt->prop_key, evt->prop_val, now_ms);
        }
    }
    xSemaphoreGive(s_mux);

    ESP_LOGI(TAG, "0xBB 组镜像 gid=%s(0x%02X) key=0x%02X val=0x%02X",
             x3p_gid_label(evt->gid), evt->gid, evt->prop_key, evt->prop_val);
    post_group_dispatch(evt->gid);
}

static void send_bc_slot_reply(int slot_idx, bool reply_via_ble, bool reply_via_uart) {
    if (slot_idx < 0 || slot_idx >= MAX_GROUP_BINDINGS) return;
    light_group_binding_t b;
    bool conn = false;

    xSemaphoreTake(s_mux, portMAX_DELAY);
    b = s_bindings[slot_idx];
    if (b.valid) {
        if (ble_engine_is_virtual_mesh_mac(b.mac)) {
            conn = true;
        } else {
            for (int i = 0; i < MAX_LIGHT_PEERS; ++i) {
                if (s_peers[i].connected && memcmp(s_peers[i].addr.val, b.mac, 6) == 0) {
                    conn = true;
                    break;
                }
            }
        }
    }
    xSemaphoreGive(s_mux);

    x3p_cmd_group_bind_sync_t rep;
    memset(&rep, 0, sizeof(rep));
    rep.op          = X3P_BIND_OP_QUERY;
    rep.gid         = b.valid ? b.gid : X3P_GID_NONE;
    rep.slot_idx    = (uint8_t)slot_idx;
    rep.sync_policy = b.valid ? b.sync_policy : SYNC_POLICY_HYBRID_BOTH;
    rep.brand_mask  = b.valid ? brand_to_mask(b.brand) : 0U;
    rep.mesh_dst    = b.valid ? b.mesh_dst : 0U;
    rep.flags       = (b.valid ? 0x01U : 0x00U) | (conn ? 0x02U : 0x00U);
    rep.has_ext     = 1U;

    uint8_t tx[20];
    size_t n = x3p_encode_bc_group_bind(&rep, tx, sizeof(tx));
    if (n > 0U) {
        if (reply_via_uart) dongle_uart_send_raw(tx, n);
        if (reply_via_ble)  ble_engine_notify_app_fec8(tx, n);
    }
}

static void handle_group_bind_sync_internal(const x3p_cmd_group_bind_sync_t *cmd,
                                            bool reply_via_ble, bool reply_via_uart) {
    if (!cmd) return;
    if (cmd->op == X3P_BIND_OP_QUERY) {
        if (cmd->slot_idx == 0xFFU) {
            for (int i = 0; i < MAX_GROUP_BINDINGS; ++i) {
                light_group_binding_t snap;
                xSemaphoreTake(s_mux, portMAX_DELAY);
                snap = s_bindings[i];
                xSemaphoreGive(s_mux);
                if (snap.valid) {
                    send_bc_slot_reply(i, reply_via_ble, reply_via_uart);
                }
            }
        } else if (cmd->slot_idx < MAX_GROUP_BINDINGS) {
            send_bc_slot_reply((int)cmd->slot_idx, reply_via_ble, reply_via_uart);
        }
    } else if (cmd->op == X3P_BIND_OP_SET) {
        if (cmd->slot_idx < MAX_GROUP_BINDINGS) {
            bool updated = false;
            xSemaphoreTake(s_mux, portMAX_DELAY);
            if (s_bindings[cmd->slot_idx].valid) {
                if (cmd->gid == X3P_GID_NONE || x3p_gid_to_idx(cmd->gid) >= 0) {
                    s_bindings[cmd->slot_idx].gid = cmd->gid;
                }
                if (cmd->sync_policy <= SYNC_POLICY_HYBRID_BOTH) {
                    s_bindings[cmd->slot_idx].sync_policy = cmd->sync_policy;
                }
                if (cmd->has_ext && cmd->mesh_dst != 0U) {
                    s_bindings[cmd->slot_idx].mesh_dst = cmd->mesh_dst;
                }
                save_bindings_nvs_locked();
                updated = true;
            }
            xSemaphoreGive(s_mux);
            if (updated && cmd->gid != X3P_GID_NONE) {
                post_group_dispatch(cmd->gid);
            }
            send_bc_slot_reply((int)cmd->slot_idx, reply_via_ble, reply_via_uart);
        }
    } else if (cmd->op == X3P_BIND_OP_UNBIND) {
        if (cmd->slot_idx < MAX_GROUP_BINDINGS) {
            ble_engine_unbind_slot((int)cmd->slot_idx, false);
            send_bc_slot_reply((int)cmd->slot_idx, reply_via_ble, reply_via_uart);
        }
    }
}

/* ========================================================================= */
/* 协议帧统一分发：X3 -> Dongle 与 Host(USB/BLE) -> Dongle                   */
/* ========================================================================= */

void ble_engine_handle_x3_frame(const x3p_frame_t *frame) {
    if (!frame) return;
    uint8_t tx[32];

    if (frame->is_ack) {
        size_t n = x3p_uart_encode_ack(frame->cmd, tx, sizeof(tx));
        ble_engine_notify_app_fec8(tx, n);
        return;
    }

    if (frame->cmd == X3P_CMD_MODULE_CTRL && frame->len == 1U) {
        if (frame->payload[0] == 0x06U) {
            size_t n = x3p_uart_encode_c1_name(DONGLE_BLE_NAME, tx, sizeof(tx));
            dongle_uart_send_raw(tx, n);
        } else if (frame->payload[0] == 0x05U) {
            size_t n = x3p_uart_encode_ack(X3P_CMD_MODULE_CTRL, tx, sizeof(tx));
            dongle_uart_send_raw(tx, n);
            if (s_app_conn_handle != BLE_HS_CONN_HANDLE_NONE) {
                ble_gap_terminate(s_app_conn_handle, BLE_ERR_REM_USER_CONN_TERM);
            }
        }
        return;
    }

    size_t enc_n = x3p_uart_encode_frame(frame->cmd, frame->payload, frame->len, tx, sizeof(tx));
    if (enc_n > 0U) {
        ble_engine_notify_app_fec8(tx, enc_n);
    }

    if (frame->cmd == X3P_CMD_EVENT_FLASH_PULSE) {
        x3p_evt_flash_pulse_t evt;
        if (x3p_decode_b8_flash_pulse(frame->payload, frame->len, &evt)) {
            ble_work_msg_t msg = { .type = WORK_DISPATCH_FLASH_EVENT, .u.flash_evt = evt };
            if (s_work_q) xQueueSend(s_work_q, &msg, 0);
        }
    } else if (frame->cmd == X3P_CMD_EVENT_TIMELINE_DRIVE) {
        x3p_evt_timeline_drive_t evt;
        if (x3p_decode_ba_timeline_drive(frame->payload, frame->len, &evt)) {
            ble_work_msg_t msg = { .type = WORK_DISPATCH_TIMELINE_EVENT, .u.tl_evt = evt };
            if (s_work_q) xQueueSend(s_work_q, &msg, 0);
        }
    } else if (frame->cmd == X3P_CMD_GROUP_PROP_MIRROR) {
        x3p_evt_group_prop_mirror_t evt;
        if (x3p_decode_bb_group_prop(frame->payload, frame->len, &evt)) {
            handle_group_prop_mirror_internal(&evt);
        }
    } else if (frame->cmd == X3P_CMD_GROUP_BIND_SYNC) {
        x3p_cmd_group_bind_sync_t cmd;
        if (x3p_decode_bc_group_bind(frame->payload, frame->len, &cmd)) {
            handle_group_bind_sync_internal(&cmd, false, true);
        }
    }
}

bool ble_engine_handle_host_cmd_frame(const x3p_frame_t *frame, bool from_ble, bool forward_to_x3) {
    if (!frame || frame->is_ack) return false;
    uint8_t tx[32];

    if (forward_to_x3) {
        size_t fn = x3p_uart_encode_frame(frame->cmd, frame->payload, frame->len, tx, sizeof(tx));
        if (fn > 0U) {
            dongle_uart_send_raw(tx, fn);
        }
    }

    bool handled = false;
    switch (frame->cmd) {
        case X3P_CMD_GLOBAL_ENABLE_MODE: /* 0xB0 */
            if (frame->len >= 2U) {
                xSemaphoreTake(s_mux, portMAX_DELAY);
                if (frame->payload[1] != 0U) {
                    s_live_state.brand_mask = frame->payload[1];
                    s_flash_cfg.brand_mask  = frame->payload[1];
                }
                xSemaphoreGive(s_mux);
                handled = true;
            }
            break;

        case X3P_CMD_REALTIME_LIGHT_CTRL: /* 0xB1 */
            if (frame->len == 6U) {
                uint8_t ch_grp = frame->payload[1];
                if (x3p_gid_to_idx(ch_grp) >= 0) {
                    light_group_state_t g;
                    if (ble_engine_get_group(ch_grp, &g)) {
                        g.enabled    = (frame->payload[2] != 0U && frame->payload[5] != X3P_MODE_OFF);
                        g.dim        = (frame->payload[2] != 0U) ? frame->payload[3] : 0U;
                        g.power_raw  = x3p_dim_to_godox_power(g.dim);
                        g.kelvin     = (uint16_t)frame->payload[4] * 100U;
                        g.light_mode = (frame->payload[2] != 0U) ? frame->payload[5] : X3P_MODE_OFF;
                        ble_engine_set_group_state(ch_grp, &g, false);
                    }
                } else {
                    light_live_state_t st;
                    ble_engine_get_live_state(&st);
                    st.brand_mask = frame->payload[0] ? frame->payload[0] : DEFAULT_BRAND_MASK;
                    st.dim        = (frame->payload[2] != 0U) ? frame->payload[3] : 0U;
                    st.kelvin     = (uint16_t)frame->payload[4] * 100U;
                    st.mode       = (frame->payload[2] != 0U) ? frame->payload[5] : X3P_MODE_OFF;
                    ble_engine_apply_light(&st, false);
                }
                handled = true;
            }
            break;

        case X3P_CMD_REALTIME_HSI_FX_FLASH: /* 0xB2 */
            if (frame->len == 6U) {
                light_live_state_t st;
                ble_engine_get_live_state(&st);
                st.hue    = (uint16_t)frame->payload[0] | ((uint16_t)frame->payload[1] << 8);
                st.sat    = frame->payload[2];
                st.fx_grp = frame->payload[3];
                st.fx_sub = frame->payload[4];
                uint8_t single_trig = frame->payload[5];
                if (single_trig != 0U) {
                    ble_engine_trigger_flash_pulse(0U);
                } else {
                    ble_engine_apply_light(&st, false);
                }
                handled = true;
            }
            break;

        case X3P_CMD_TIMELINE_WRITE_STEP: /* 0xB3 */
            if (frame->len >= 12U) {
                timeline_step_t st = {
                    .brand_mask = frame->payload[1] ? frame->payload[1] : DEFAULT_BRAND_MASK,
                    .gid        = frame->payload[2],
                    .mode       = frame->payload[3],
                    .dim        = frame->payload[4],
                    .kelvin     = (uint16_t)frame->payload[5] * 100U,
                    .hue        = (uint16_t)frame->payload[6] | ((uint16_t)frame->payload[7] << 8),
                    .sat        = frame->payload[8],
                    .dur_ticks  = (uint16_t)frame->payload[9] | ((uint16_t)frame->payload[10] << 8),
                    .flags      = frame->payload[11],
                    .fx_grp     = (frame->len >= 13U) ? frame->payload[12] : 1U,
                    .fx_sub     = (frame->len >= 14U) ? frame->payload[13] : 1U,
                };
                ble_engine_prog_write_step(frame->payload[0], &st);
                handled = true;
            }
            break;

        case X3P_CMD_TIMELINE_CTRL: /* 0xB4 */
            if (frame->len >= 1U) {
                uint8_t op = frame->payload[0];
                uint8_t pid = (frame->len >= 2U) ? frame->payload[1] : 0U;
                if (op == X3P_TL_OP_STOP || op == X3P_TL_OP_PAUSE) {
                    ble_engine_prog_set_running(false);
                } else if (op == X3P_TL_OP_PLAY) {
                    ble_engine_prog_set_running(true);
                } else if (op == X3P_TL_OP_LOAD_PRESET_STOP) {
                    ble_engine_prog_load_preset(pid, false);
                } else if (op == X3P_TL_OP_LOAD_PRESET_PLAY) {
                    ble_engine_prog_load_preset(pid, true);
                }
                handled = true;
            }
            break;

        case X3P_CMD_FLASH_SYNC_CFG: /* 0xB5 */
            if (frame->len >= 7U) {
                flash_sync_cfg_t cfg;
                ble_engine_get_flash_cfg(&cfg);
                uint16_t pticks = (uint16_t)frame->payload[0] | ((uint16_t)frame->payload[1] << 8);
                cfg.pulse_ms = (uint16_t)(pticks * 5U);
                cfg.peak_dim = frame->payload[2];
                cfg.peak_cct = (uint16_t)frame->payload[3] * 100U;
                cfg.base_dim = frame->payload[4];
                cfg.base_cct = (uint16_t)frame->payload[5] * 100U;
                ble_engine_set_flash_cfg(&cfg, true);
                handled = true;
            }
            break;

        case X3P_CMD_QUERY_STATUS: /* 0xB6 */ {
            timeline_status_t tl;
            light_live_state_t live;
            ble_engine_get_prog_status(&tl);
            ble_engine_get_live_state(&live);
            uint8_t b9[12] = {
                0xC3U,
                (uint8_t)(X3P_EN_LED_TIMELINE | X3P_EN_FLASH_SYNC | X3P_EN_UART_PUSH),
                live.brand_mask,
                X3P_SYNC_HYBRID,
                tl.running ? 1U : 0U,
                tl.preset_id,
                tl.cur_step,
                tl.total_steps,
                0U, 0U,
                s_fire_cnt_u8,
                s_tx_seq++
            };
            if (from_ble && !forward_to_x3) {
                size_t n9 = x3p_uart_encode_frame(X3P_CMD_TELEMETRY_STATUS, b9, sizeof(b9), tx, sizeof(tx));
                ble_engine_notify_app_fec8(tx, n9);
            }
            handled = true;
            break;
        }

        case X3P_CMD_GROUP_PROP_MIRROR: /* 0xBB (支持通过 USB/BLE 注入测试引闪器组镜像) */ {
            x3p_evt_group_prop_mirror_t evt;
            if (x3p_decode_bb_group_prop(frame->payload, frame->len, &evt)) {
                handle_group_prop_mirror_internal(&evt);
                handled = true;
            }
            break;
        }

        case X3P_CMD_GROUP_BIND_SYNC: /* 0xBC (支持通过 USB/BLE 双向查询与配置组绑定) */ {
            x3p_cmd_group_bind_sync_t cmd;
            if (x3p_decode_bc_group_bind(frame->payload, frame->len, &cmd)) {
                handle_group_bind_sync_internal(&cmd, from_ble, false);
                handled = true;
            }
            break;
        }

        default:
            break;
    }

    if (handled && from_ble && !forward_to_x3 &&
        frame->cmd != X3P_CMD_GROUP_PROP_MIRROR &&
        frame->cmd != X3P_CMD_GROUP_BIND_SYNC) {
        size_t an = x3p_uart_encode_ack(frame->cmd, tx, sizeof(tx));
        ble_engine_notify_app_fec8(tx, an);
    }
    return handled;
}
