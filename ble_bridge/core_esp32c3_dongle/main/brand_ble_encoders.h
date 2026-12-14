/**
 * @file brand_ble_encoders.h
 * @brief 三品牌蓝牙常亮灯原生协议编码器 + 纯 C99 SIG BLE Mesh 加密栈 (零平台依赖)
 *
 * 1. 神牛 Godox BLE Mesh：
 *    - V2 8B 定长帧 (FE 开关/极性反转, F0 CCT+G/M, F1 HSI-小端Hue, F3 旧FX)
 *    - V3 变长帧 (F7 参数化 FX 硬件单次闪光 trigger=0x01/0x02, FC 平滑度 OFF)
 *    - 完整纯 C99 FIPS-197 AES-128 ECB / RFC-4493 CMAC / RFC-3610 CCM / SIG Mesh k2, k4
 *    - Mesh Network PDU + GATT Proxy 0x1828 + BLE ADV Bearer (AD Type 0x2A, 支持自动分片)
 * 2. 智云 Zhiyun ZYBL (0xFEE9)：
 *    - 24 3C 帧封装 + CRC-16/XMODEM (LE)
 *    - 亮度 0x1001 (19B 极速脉冲), 色温 0x1002, Hue 0x1004, Sat 0x1005, Sleep 0x1008, HSI 0x100A
 *    - 支持三套 Profile (PL103=0x0000/0x01, X100=0x8003/0x01, M20C=0x8000/0x01, SDK=0x0001/0x33)
 * 3. 斯丹德 Sidande：
 *    - SIS 新协议 (0xA002, 55 AA + CRC-16/MODBUS LE, 5B 标准与 FS/LCP 13B, 修复 hue=256)
 *    - CCT+G/M, HSI, FX, 彩虹自定义 (8,4), 流光自定义 (9,4 含 1~24Hz 频闪)
 *    - Nor_Photo 旧协议 (NUS 6E400001, 6B LE + XOR)
 */

#ifndef BRAND_BLE_ENCODERS_H
#define BRAND_BLE_ENCODERS_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "x3pro_bridge_proto.h"

#ifdef __cplusplus
extern "C" {
#endif

/* ========================================================================= */
/* 1. 神牛 Godox V2/V3 应用层 & SIG BLE Mesh 加密栈                           */
/* ========================================================================= */

#define GODOX_OPCODE_REQ_B0  0xF0U
#define GODOX_OPCODE_REQ_B1  0x11U
#define GODOX_OPCODE_REQ_B2  0x02U

#define GODOX_FX_TRIG_AUTO        0x00U
#define GODOX_FX_TRIG_ARMED       0x01U
#define GODOX_FX_TRIG_FIRE_ONCE   0x02U
#define GODOX_FX_TRIG_ARM_FIRE    0x03U

typedef struct {
    uint8_t  net_key[16];
    uint8_t  app_key[16];
    uint8_t  nid;
    uint8_t  aid;
    uint8_t  enc_key[16];
    uint8_t  priv_key[16];
    uint32_t iv_index;
    uint16_t src_addr;
    uint16_t dst_addr;
    uint8_t  ttl;
} godox_mesh_ctx_t;

/* 纯 C99 Mesh 密钥派生初始化 (派生 NID/EncKey/PrivKey/AID) */
X3P_API void godox_mesh_ctx_init(
    godox_mesh_ctx_t *ctx,
    const uint8_t net_key[16],
    const uint8_t app_key[16],
    uint32_t iv_index,
    uint16_t src_addr,
    uint16_t dst_addr,
    uint8_t ttl
);

/* 神牛应用层 V2 / V3 帧构造 */
X3P_API size_t godox_encode_power(bool on, uint8_t *out, size_t cap);
X3P_API size_t godox_encode_cct(
    uint8_t pct,
    uint8_t tenths,
    uint16_t kelvin,
    int8_t gm,
    bool supports_gm,
    uint8_t curve,
    uint8_t *out,
    size_t cap
);
X3P_API size_t godox_encode_hsi(
    uint8_t pct,
    uint8_t tenths,
    uint16_t hue,
    uint8_t sat,
    uint8_t mode,
    uint8_t *out,
    size_t cap
);
X3P_API size_t godox_encode_fx_v2(
    uint8_t pct,
    uint8_t symbol,
    uint8_t speed,
    uint8_t *out,
    size_t cap
);
X3P_API size_t godox_encode_fx_v3_flash(
    uint8_t pct,
    uint8_t tenths,
    uint8_t speed,
    uint8_t trigger,
    uint8_t mode,
    uint8_t option,
    uint16_t option_value,
    uint8_t gm_wire,
    uint8_t *out,
    size_t cap
);
X3P_API size_t godox_encode_smoothness(uint8_t mode, uint8_t *out, size_t cap);

/**
 * @brief 将神牛应用层帧 (V2 8B 或 V3 变长) 封装并加密为 1~4 条 Mesh Proxy PDU (0x00 + NetPDU)
 * @param app_frame     神牛应用层帧 (如 FE 00 ... 或 F7 0D ...)
 * @param app_len       应用层帧字节数
 * @param seq           起始 24-bit 序列号（若分片则每片递增 seq+i）
 * @param out_pdus      输出二维数组，每行最多 30B (1B ProxyHdr + 29B NetPDU)
 * @param out_lens      输出每条 PDU 实际长度
 * @param max_pdus      out_pdus 最大行数（建议 >= 4）
 * @return 生成的 PDU 条数 (0 表示失败)
 */
X3P_API size_t godox_mesh_pack_proxy_pdus(
    const godox_mesh_ctx_t *ctx,
    const uint8_t *app_frame,
    size_t app_len,
    uint32_t seq,
    uint8_t out_pdus[][30],
    uint8_t out_lens[],
    size_t max_pdus
);

/**
 * @brief 将单条 Proxy PDU (0x00 + NetPDU) 转为 BLE ADV Bearer AD Structure ([len][0x2A][NetPDU])
 * @return AD Structure 总字节数 (<=31B)，失败返回 0
 */
X3P_API size_t godox_mesh_proxy_to_adv_bearer(
    const uint8_t *proxy_pdu,
    size_t proxy_len,
    uint8_t *out_adv,
    size_t out_cap
);

/* ========================================================================= */
/* 2. 智云 Zhiyun ZYBL (0xFEE9) 编码器                                       */
/* ========================================================================= */

#define ZYBL_CMD_NATIVE_FX_MODE   0x0A01U
#define ZYBL_CMD_BRIGHTNESS       0x1001U
#define ZYBL_CMD_CCT              0x1002U
#define ZYBL_CMD_RGB              0x1003U
#define ZYBL_CMD_HUE              0x1004U
#define ZYBL_CMD_SATURATION       0x1005U
#define ZYBL_CMD_SLEEP_POWER      0x1008U
#define ZYBL_CMD_HSI              0x100AU
#define ZYBL_CMD_DEVICE_INFO      0x2003U
#define ZYBL_CMD_DEVICE_ID        0x2005U

X3P_API size_t zybl_encode_frame(
    uint16_t cmd,
    uint16_t seq,
    const uint8_t *payload,
    size_t payload_len,
    uint8_t *out,
    size_t cap
);
X3P_API size_t zybl_encode_brightness(
    float brightness,
    uint16_t seq,
    uint16_t target,
    uint8_t op_write,
    uint8_t *out,
    size_t cap
);
X3P_API size_t zybl_encode_cct(
    uint16_t kelvin,
    uint16_t seq,
    uint16_t target,
    uint8_t op_write,
    uint8_t *out,
    size_t cap
);
X3P_API size_t zybl_encode_hue(
    float hue,
    uint16_t seq,
    uint16_t target,
    uint8_t op_write,
    uint8_t *out,
    size_t cap
);
X3P_API size_t zybl_encode_saturation(
    float sat,
    uint16_t seq,
    uint16_t target,
    uint8_t op_write,
    uint8_t *out,
    size_t cap
);
X3P_API size_t zybl_encode_hsi(
    float hue,
    float sat,
    uint16_t intensity,
    uint16_t seq,
    uint16_t target,
    uint8_t op_write,
    uint8_t *out,
    size_t cap
);
X3P_API size_t zybl_encode_sleep_power(
    uint8_t value,
    uint16_t seq,
    uint16_t target,
    uint8_t op_write,
    uint8_t *out,
    size_t cap
);

/* ========================================================================= */
/* 3. 斯丹德 Sidande SIS (55 AA + Modbus-CRC16) & Nor_Photo (6B XOR) 编码器  */
/* ========================================================================= */

#define SIS_DEFAULT_TARGET_ADDR   0x03U
#define SIS_CMD_LIGHT_CTRL        0x01U
#define SIS_CMD_QUERY_DEV_INFO    0x21U

X3P_API size_t sis_encode_frame(
    uint8_t cmd_type,
    const uint8_t *payload,
    uint16_t payload_len,
    uint8_t target_addr,
    uint8_t *out,
    size_t cap
);
X3P_API size_t sis_encode_cct(
    uint8_t brightness,
    uint16_t kelvin,
    uint8_t color_scale,
    bool is_lcp,
    uint8_t *out,
    size_t cap
);
X3P_API size_t sis_encode_hsi(
    uint8_t brightness,
    uint16_t hue,
    uint8_t saturation,
    bool is_lcp,
    uint8_t *out,
    size_t cap
);
X3P_API size_t sis_encode_fx(
    uint8_t brightness,
    uint8_t group_num,
    uint8_t item_num,
    bool is_lcp,
    uint8_t *out,
    size_t cap
);
X3P_API size_t sis_encode_custom_rainbow(
    uint8_t brightness,
    uint8_t speed,
    uint8_t direction,
    uint8_t strobe_freq,
    uint8_t *out,
    size_t cap
);
X3P_API size_t sis_encode_custom_flow(
    uint8_t brightness,
    const uint8_t *colors,
    uint8_t color_cnt,
    uint8_t flow_mode,
    uint8_t param1,
    uint8_t param2,
    uint8_t *out,
    size_t cap
);
X3P_API size_t nor_encode_frame(
    uint8_t cmd,
    uint32_t value_u32,
    uint8_t *out,
    size_t cap
);

/* ========================================================================= */
/* 4. 爱图仕 / Amaran (Pano 60c 等全系) Telink BLE SIG Mesh 0x26 编码器       */
/* ========================================================================= */

#define AMARAN_TELINK_OPCODE          0x26U
#define AMARAN_LOCAL_SRC              0x0001U
#define AMARAN_GROUP_ALL              0xC000U
#define AMARAN_CMD_STATUS_REQ         0x0EU
#define AMARAN_CMD_HSI                0x81U
#define AMARAN_CMD_CCT                0x82U
#define AMARAN_CMD_ONOFF              0x8CU
#define AMARAN_CMD_BRIGHTNESS         0x8FU

X3P_API size_t amaran_encode_status_req(uint8_t *out, size_t cap);
X3P_API size_t amaran_encode_power(bool on, uint8_t *out, size_t cap);
X3P_API size_t amaran_encode_brightness(
    uint16_t intensity_0_1000,
    uint8_t *out,
    size_t cap
);
X3P_API size_t amaran_encode_cct(
    uint16_t intensity_0_1000,
    uint16_t kelvin,
    int8_t gm,
    uint8_t *out,
    size_t cap
);
X3P_API size_t amaran_encode_hsi(
    uint16_t intensity_0_1000,
    uint16_t hue,
    uint8_t sat,
    uint8_t *out,
    size_t cap
);

/**
 * @brief 将 10 字节 Amaran Telink 载荷打包加密为单条 30 字节 Mesh Proxy PDU (0x00 + 29B NetPDU)
 * @return 生成字节数 (30)，失败返回 0
 */
X3P_API size_t amaran_mesh_pack_proxy_pdu(
    const godox_mesh_ctx_t *ctx,
    const uint8_t telink_10b[10],
    uint32_t seq,
    uint8_t *out_pdu,
    size_t cap
);

/**
 * @brief 构造 Telink 专用 4-byte MIC Proxy Configuration PDU (Type=0x02, Whitelist / Add Addresses)
 * @return 生成字节数，失败返回 0
 */
X3P_API size_t amaran_mesh_pack_proxy_config_pdu(
    const godox_mesh_ctx_t *ctx,
    uint8_t opcode,
    const uint8_t *params,
    size_t params_len,
    uint32_t seq,
    uint8_t *out_pdu,
    size_t cap
);

/* ========================================================================= */
/* 5. 影器 INKEE Gold Crow (GC30/GC60/GC150/GCA 无连接 BLE 广播 0x004E)      */
/* ========================================================================= */

#define INKEE_COMPANY_ID              0x004EU
#define INKEE_DEV_TYPE_MFR            0x05U
#define INKEE_PAIR_GROUP              0xFEU
#define INKEE_CCT_MIN                 2700U
#define INKEE_CCT_MAX                 6500U
#define INKEE_AD_PDU_LEN              20U

#define INKEE_CMD_PAIR                0x10U
#define INKEE_CMD_UNPAIR              0x11U
#define INKEE_CMD_LIGHT_ON            0x41U
#define INKEE_CMD_LIGHT_OFF           0x42U
#define INKEE_CMD_BRIGHTNESS          0x43U
#define INKEE_CMD_CCT                 0x46U
#define INKEE_CMD_HSI                 0x4AU
#define INKEE_CMD_FX_LOW              0xA0U
#define INKEE_CMD_FX_HIGH             0xB0U
#define INKEE_CMD_TURBO               0xA1U

/**
 * @brief 封装 20 字节影器 INKEE 裸 BLE Legacy Advertising AD PDU (AD Type 0xFF + Company ID 0x004E)
 * @return 生成字节数 (20)，失败返回 0
 */
X3P_API size_t inkee_encode_ad_pdu(
    uint8_t cmd,
    const uint8_t data5[5],
    uint8_t seq,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t *out_ad,
    size_t cap
);

X3P_API size_t inkee_encode_pair(
    const uint8_t my_uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
);

X3P_API size_t inkee_encode_unpair(
    const uint8_t my_uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
);

X3P_API size_t inkee_encode_power(
    bool on,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
);

X3P_API size_t inkee_encode_brightness(
    uint8_t brightness_0_150,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
);

X3P_API size_t inkee_encode_cct(
    uint16_t kelvin,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
);

X3P_API size_t inkee_encode_hsi(
    uint16_t hue,
    uint8_t sat,
    uint8_t intensity,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
);

X3P_API size_t inkee_encode_fx(
    uint8_t fx_id,
    uint8_t speed,
    uint8_t brightness,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
);

X3P_API size_t inkee_encode_turbo(
    bool on,
    const uint8_t uuid3[3],
    uint8_t group_id,
    uint8_t seq,
    uint8_t *out_ad,
    size_t cap
);

#ifdef __cplusplus
}
#endif

#endif /* BRAND_BLE_ENCODERS_H */
