/**
 * @file x3pro_bridge_proto.h
 * @brief 神牛 X3 Pro USART2 (0xF0) 权威扩展协议与全品牌校验算法 (纯 C99 零平台依赖)
 *
 * 100% 逐字节对齐 STM32U5 原厂固件 + 全 5 版原位补丁固件 (`keypatch/x3pro_led_prog.py`)
 * 与神牛 X3 全 6 版 Type-C 外挂蓝牙固件 (`keypatch/x3_typec_ble_led.py`)：
 * - 物理层：USART2/USART6 115200 8N1
 * - 常规帧：[0xF0] [CMD] [LEN] [PAYLOAD: LEN B] [CRC8_MAXIM_DOW]
 * - 2B ACK：[0xF0] [CMD]（无 LEN 与 CRC）
 * - 红雷 #4 硬限：扩展指令 0xB0..0xBF 严格保证 LEN <= 16 (总帧长 <= 20B < 22B rx_buf)
 *
 * 权威扩展命令字与载荷偏移（小端序）：
 * - 0xB0 (Host->U5, LEN=2..4):   [enable][brand_mask]([sync_mode]([fl_mode]))
 * - 0xB1 (Host->U5, LEN=6):      [brand_mask][ch_grp][power_on][dim][cct][mode]
 * - 0xB2 (Host->U5, LEN=6):      [hue:u16le][sat][fx_grp][fx_sub][single_flash_trig]
 * - 0xB3 (Host->U5, LEN=12..14): [step_idx][brand_mask][gid][mode][dim][cct]
 *                                [hue:u16le][sat][dur_ticks:u16le][flags]([fx_grp]([fx_sub]))
 * - 0xB4 (Host->U5, LEN=1..4):   [op]([preset_id]([loop_cnt]([total_steps])))
 * - 0xB5 (Host->U5, LEN=7..8):   [pulse_ticks:u16le][peak_dim][peak_cct][base_dim][base_cct]
 *                                [flags]([sync_gid])
 * - 0xB6 (Host->U5, LEN=0..1):   ([query_type]) -> U5 回报 0xF0 0xB9
 * - 0xB8 (U5->Host, LEN=9):      [fire_cmd][phase][brand_mask][gid][dim][cct]
 *                                [pulse_ticks:u16le][mode]
 * - 0xB9 (U5->Host, LEN=12):     [ver_code][enable][brand_mask][sync_mode][tl_state][preset_id]
 *                                [cur_step][total_steps][fl_mode][focus_grp][fire_count][tx_seq]
 * - 0xBA (U5->Host, LEN=12):     [step_idx][brand_mask][gid][mode][dim][cct]
 *                                [hue:u16le][sat][fx_grp][fx_sub][flags]
 * - 0xBB (U5->Host, LEN=4):      [gid][prop_key][prop_val][flags]  组属性/2.4G短命令实时镜像
 * - 0xBC (BiDir,   LEN=4..8):    [op][gid][slot_idx][sync_policy]([brand_mask][mesh_dst:u16le][flags])
 */

#ifndef X3PRO_BRIDGE_PROTO_H
#define X3PRO_BRIDGE_PROTO_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#if defined(_WIN32) && defined(X3P_BUILD_DLL)
#define X3P_API __declspec(dllexport)
#else
#define X3P_API
#endif

/* ========================================================================= */
/* 常量与命令枚举                                                             */
/* ========================================================================= */

#define X3P_UART_BAUD            115200
#define X3P_FRAME_HEADER         0xF0U
#define X3P_EXT_MAX_PAYLOAD_LEN  16U
#define X3P_EXT_MAX_FRAME_LEN    20U
#define X3P_PARSER_MAX_PAYLOAD   32U

/* 原厂命令字 */
#define X3P_CMD_GLOBAL_CTRL      0xA0U
#define X3P_CMD_GROUP_CTRL       0xA1U
#define X3P_CMD_DEVICE_NAME      0xC1U
#define X3P_CMD_LEGACY_STATE     0xE0U
#define X3P_CMD_MODULE_CTRL      0xE1U

/* 权威扩展命令字 0xB0..0xBC */
#define X3P_CMD_GLOBAL_ENABLE_MODE    0xB0U /* Host->U5, LEN=2..4   */
#define X3P_CMD_REALTIME_LIGHT_CTRL   0xB1U /* Host->U5, LEN=6      */
#define X3P_CMD_REALTIME_HSI_FX_FLASH 0xB2U /* Host->U5, LEN=6      */
#define X3P_CMD_TIMELINE_WRITE_STEP   0xB3U /* Host->U5, LEN=12..14 */
#define X3P_CMD_TIMELINE_CTRL         0xB4U /* Host->U5, LEN=1..4   */
#define X3P_CMD_FLASH_SYNC_CFG        0xB5U /* Host->U5, LEN=7..8   */
#define X3P_CMD_QUERY_STATUS          0xB6U /* Host->U5, LEN=0..1   */
#define X3P_CMD_EVENT_FLASH_PULSE     0xB8U /* U5->Host, LEN=9      */
#define X3P_CMD_TELEMETRY_STATUS      0xB9U /* U5->Host, LEN=12     */
#define X3P_CMD_EVENT_TIMELINE_DRIVE  0xBAU /* U5->Host, LEN=12     */
#define X3P_CMD_GROUP_PROP_MIRROR     0xBBU /* U5->Host, LEN=4      */
#define X3P_CMD_GROUP_BIND_SYNC       0xBCU /* BiDir,    LEN=4..8   */

/* 0xB0 enable 位域 */
#define X3P_EN_LED_TIMELINE           0x01U
#define X3P_EN_FLASH_SYNC             0x02U
#define X3P_EN_UART_PUSH              0x04U
#define X3P_EN_LED_ONLY_MUTE_XENON    0x08U

/* 多品牌掩码 */
#define X3P_BRAND_MASK_GODOX_24G      0x01U
#define X3P_BRAND_MASK_GODOX_MESH     0x02U
#define X3P_BRAND_MASK_ZHIYUN_ZYBL    0x04U
#define X3P_BRAND_MASK_SIDANDE_SIS    0x08U
#define X3P_BRAND_MASK_SIDANDE_NOR    0x10U
#define X3P_BRAND_MASK_AMARAN_MESH    0x20U
#define X3P_BRAND_MASK_INKEE_GC       0x40U

/* 灯光模式枚举 */
#define X3P_MODE_OFF                  0U
#define X3P_MODE_CCT                  1U
#define X3P_MODE_HSI                  2U
#define X3P_MODE_FX                   3U

/* 闪光同步模式 */
#define X3P_SYNC_OFF                  0U
#define X3P_SYNC_HYBRID               1U
#define X3P_SYNC_LED_ONLY             2U

/* 0xB4 时间轴控制操作码 */
#define X3P_TL_OP_STOP                0U
#define X3P_TL_OP_PLAY                1U
#define X3P_TL_OP_PAUSE               2U
#define X3P_TL_OP_LOAD_PRESET_STOP    3U
#define X3P_TL_OP_LOAD_PRESET_PLAY    4U

/* 神牛 2.4G 组号编码（与 X3 原厂 0xA9 协议 100% 对齐） */
#define X3P_GID_A                     0x0AU
#define X3P_GID_B                     0x0BU
#define X3P_GID_C                     0x0CU
#define X3P_GID_D                     0x0DU
#define X3P_GID_E                     0x0EU
#define X3P_GID_F                     0x0FU
#define X3P_GID_ALL                   0x50U
#define X3P_GID_NONE                  0xFFU

/* 0xBB 组属性镜像标志与神牛 0xA9 / 0xD5 原厂属性键 */
#define X3P_GPM_FLAG_PROP_A9          0x00U /* bit0=0: 镜像 0xA9 <gid> <key> <val> */
#define X3P_GPM_FLAG_SHORT_D5         0x01U /* bit0=1: 镜像 0xD5 <short_cmd>       */

#define X3P_PROP_GRP_MODE_B1          0xB1U /* 组模式/使能 (0=OFF, 非0=启用) */
#define X3P_PROP_GRP_MODE_B2          0xB2U /* 组模式/使能 (0=OFF, 非0=启用) */
#define X3P_PROP_GRP_POWER            0xBCU /* 组手动功率码 (0.1 EV 步进: 0x00=1/1..0x82=1/8192, 0xFE=1.1/1, 0xFF=OFF) */
#define X3P_PROP_LED_CCT              0xC3U /* 组 LED 闪光色温 (0x12..0x64 -> 1800K..10000K) */
#define X3P_PROP_MODEL_DIM            0xD1U /* 组造型灯/常亮亮度 (0..100) */
#define X3P_PROP_MODEL_ON             0xD3U /* 组造型灯/常亮开关 (0=关, 1=开) */
#define X3P_PROP_MODEL_CCT            0xD8U /* 组造型灯色温 (0x12..0x64 -> 1800K..10000K) */
#define X3P_SHORT_LIGHTS_OFF          0x88U /* 0xD5 0x88: 全局常亮/造型灯总关 */
#define X3P_SHORT_LIGHTS_ON           0x89U /* 0xD5 0x89: 全局常亮/造型灯总开 */

/* 0xBC 组绑定同步操作码与协同策略 */
#define X3P_BIND_OP_QUERY             0U
#define X3P_BIND_OP_SET               1U
#define X3P_BIND_OP_UNBIND            2U

#define X3P_BIND_POLICY_FOLLOW        0U /* 常亮跟随 */
#define X3P_BIND_POLICY_FLASH         1U /* 仅快门闪光 */
#define X3P_BIND_POLICY_HYBRID        2U /* 常亮+快门闪光 */

/* 解析器角色 */
typedef enum {
    X3P_ROLE_COPROCESSOR = 0, /* 解析 U5 -> BLE 字节流 (2B ACK + 0xE1/B8/B9/BA/BB/BC) */
    X3P_ROLE_MCU         = 1  /* 解析 BLE/Host -> U5 字节流 (0xF0 0xE1 2B 复位确认 + 完整帧) */
} x3p_parser_role_t;

/* 解析得到的单条帧 */
typedef struct {
    uint8_t cmd;
    uint8_t len;
    uint8_t is_ack;
    uint8_t crc;
    uint8_t payload[X3P_PARSER_MAX_PAYLOAD];
} x3p_frame_t;

/* 0xB8 快门脉冲事件 (U5 -> Host, LEN=9) */
typedef struct {
    uint8_t  fire_cmd;
    uint8_t  phase;       /* 1=脉冲开始(峰值), 0=脉宽到期回暗(基线) */
    uint8_t  brand_mask;
    uint8_t  gid;
    uint8_t  dim;         /* 0..100 */
    uint8_t  cct_100k;    /* 0x12..0x64 */
    uint16_t pulse_ticks; /* ms / 5 */
    uint8_t  mode;        /* 0=OFF, 1=CCT */
} x3p_evt_flash_pulse_t;

/* 0xB9 引擎状态遥测回复 (U5 -> Host, LEN=12) */
typedef struct {
    uint8_t ver_code;    /* 1=C, 2=S, 3=N, 4=F, 5=O */
    uint8_t enable;
    uint8_t brand_mask;
    uint8_t sync_mode;
    uint8_t tl_state;
    uint8_t preset_id;
    uint8_t cur_step;
    uint8_t total_steps;
    uint8_t fl_mode;
    uint8_t focus_grp;
    uint8_t fire_count;
    uint8_t tx_seq;
} x3p_telemetry_status_t;

/* 0xBA 步进 / 实时广播帧 (U5 -> Host, LEN=12) */
typedef struct {
    uint8_t  step_idx;    /* 0..15 或 0xFF 实时 */
    uint8_t  brand_mask;
    uint8_t  gid;
    uint8_t  mode;        /* 0=OFF, 1=CCT, 2=HSI, 3=FX */
    uint8_t  dim;         /* 0..100 */
    uint8_t  cct_100k;    /* 0x12..0x64 */
    uint16_t hue;         /* 0..360 (u16le) */
    uint8_t  sat;         /* 0..100 */
    uint8_t  fx_grp;
    uint8_t  fx_sub;
    uint8_t  flags;       /* bit0=fade, bit1=wait_trig */
} x3p_evt_timeline_drive_t;

/* 0xBB 组属性 / 2.4G 短命令实时镜像 (U5 -> Host, LEN=4) */
typedef struct {
    uint8_t gid;          /* 0x0A..0x0F (A..F), 0x00..0x09 (0..9), 0x50 (ALL) */
    uint8_t prop_key;     /* 0xA9 属性键 (0xB1/B2/BC/C3/D1/D3/D8) 或 0xD5 短命令 (0x88/0x89) */
    uint8_t prop_val;     /* 属性值 */
    uint8_t flags;        /* bit0=0: 0xA9 属性帧, bit0=1: 0xD5 全局短命令 */
} x3p_evt_group_prop_mirror_t;

/* 0xBC 组绑定双向同步帧 (Host <-> U5, LEN=4..8) */
typedef struct {
    uint8_t  op;          /* 0=QUERY, 1=SET, 2=UNBIND */
    uint8_t  gid;         /* 0x0A..0x0F, 0x00..0x09, 0x50, 0xFF=未绑定 */
    uint8_t  slot_idx;    /* 绑定槽位 0..7 (或 0xFF 表示全部) */
    uint8_t  sync_policy; /* 0=常亮跟随, 1=快门闪光, 2=常亮+闪光 */
    uint8_t  brand_mask;  /* 可选扩展字节 4 */
    uint16_t mesh_dst;    /* 可选扩展字节 5..6 (u16le) */
    uint8_t  flags;       /* 可选扩展字节 7: bit0=valid, bit1=connected */
    uint8_t  has_ext;     /* 非 0 时编码为 8 字节，否则 4 字节 */
} x3p_cmd_group_bind_sync_t;

/* 0xB0 全局使能与模式 (Host -> U5, LEN=4) */
typedef struct {
    uint8_t enable;
    uint8_t brand_mask;
    uint8_t sync_mode;
    uint8_t fl_mode;      /* 0/1 或 0xFF=不变 */
} x3p_cmd_b0_global_t;

/* 0xB1 实时常亮灯控制 (Host -> U5, LEN=6) */
typedef struct {
    uint8_t brand_mask;
    uint8_t ch_grp;
    uint8_t power_on;
    uint8_t dim;
    uint8_t cct_100k;
    uint8_t mode;
} x3p_cmd_b1_realtime_t;

/* 0xB2 实时 HSI/FX/单闪 (Host -> U5, LEN=6) */
typedef struct {
    uint16_t hue;
    uint8_t  sat;
    uint8_t  fx_grp;
    uint8_t  fx_sub;
    uint8_t  single_flash_trig;
} x3p_cmd_b2_hsi_fx_t;

/* 0xB3 写 16 步时间轴条目 (Host -> U5, LEN=14) */
typedef struct {
    uint8_t  step_idx;
    uint8_t  brand_mask;
    uint8_t  gid;
    uint8_t  mode;
    uint8_t  dim;
    uint8_t  cct_100k;
    uint16_t hue;
    uint8_t  sat;
    uint16_t dur_ticks;
    uint8_t  flags;
    uint8_t  fx_grp;
    uint8_t  fx_sub;
} x3p_cmd_b3_step_t;

/* 0xB5 闪光同步配置 (Host -> U5, LEN=8) */
typedef struct {
    uint16_t pulse_ticks;
    uint8_t  peak_dim;
    uint8_t  peak_cct_100k;
    uint8_t  base_dim;
    uint8_t  base_cct_100k;
    uint8_t  flags;
    uint8_t  sync_gid;
} x3p_cmd_b5_sync_cfg_t;

/* 流式状态机上下文 */
typedef struct {
    uint8_t  role;
    uint8_t  state;      /* 0=WAIT_HDR, 1=WAIT_CMD, 2=WAIT_LEN, 3=WAIT_BODY */
    uint8_t  cmd;
    uint8_t  expected_len;
    uint8_t  pos;
    uint8_t  raw_buf[4 + X3P_PARSER_MAX_PAYLOAD];
    uint32_t crc_errors;
    uint32_t invalid_bytes;
} x3p_uart_parser_t;

/* ========================================================================= */
/* 校验算法 API                                                               */
/* ========================================================================= */

X3P_API uint8_t  x3p_crc8_maxim(const uint8_t *data, size_t len);
X3P_API uint16_t x3p_crc16_xmodem(const uint8_t *data, size_t len);
X3P_API uint16_t x3p_crc16_modbus(const uint8_t *data, size_t len);
X3P_API uint8_t  x3p_xor8(const uint8_t *data, size_t len);

/* ========================================================================= */
/* 0xF0 帧编解码 & 状态机解析 API                                             */
/* ========================================================================= */

X3P_API size_t x3p_uart_encode_frame(
    uint8_t cmd,
    const uint8_t *payload,
    uint8_t payload_len,
    uint8_t *out_buf,
    size_t out_cap
);
X3P_API size_t x3p_uart_encode_ack(uint8_t cmd, uint8_t *out_buf, size_t out_cap);
X3P_API size_t x3p_uart_encode_c1_name(const char *name9, uint8_t *out_buf, size_t out_cap);

X3P_API void x3p_uart_parser_init(x3p_uart_parser_t *parser, x3p_parser_role_t role);
X3P_API bool x3p_uart_parser_feed_byte(x3p_uart_parser_t *parser, uint8_t byte, x3p_frame_t *out_frame);

/* 上行事件解码 (0xB8 / 0xB9 / 0xBA / 0xBB / 0xBC) */
X3P_API bool x3p_decode_b8_flash_pulse(const uint8_t *payload, uint8_t len, x3p_evt_flash_pulse_t *out_evt);
X3P_API bool x3p_decode_b9_telemetry(const uint8_t *payload, uint8_t len, x3p_telemetry_status_t *out_st);
X3P_API bool x3p_decode_ba_timeline_drive(const uint8_t *payload, uint8_t len, x3p_evt_timeline_drive_t *out_evt);
X3P_API bool x3p_decode_bb_group_prop(const uint8_t *payload, uint8_t len, x3p_evt_group_prop_mirror_t *out_evt);
X3P_API bool x3p_decode_bc_group_bind(const uint8_t *payload, uint8_t len, x3p_cmd_group_bind_sync_t *out_cmd);

/* 下行/双向命令编码 (0xB0..0xB6, 0xBB, 0xBC) */
X3P_API size_t x3p_encode_b0_global(const x3p_cmd_b0_global_t *cmd, uint8_t *out_buf, size_t out_cap);
X3P_API size_t x3p_encode_b1_realtime(const x3p_cmd_b1_realtime_t *cmd, uint8_t *out_buf, size_t out_cap);
X3P_API size_t x3p_encode_b2_hsi_fx(const x3p_cmd_b2_hsi_fx_t *cmd, uint8_t *out_buf, size_t out_cap);
X3P_API size_t x3p_encode_b3_step(const x3p_cmd_b3_step_t *cmd, uint8_t *out_buf, size_t out_cap);
X3P_API size_t x3p_encode_b4_ctrl(uint8_t op, uint8_t preset_id, uint8_t loop_cnt, uint8_t total_steps, uint8_t *out_buf, size_t out_cap);
X3P_API size_t x3p_encode_b5_sync_cfg(const x3p_cmd_b5_sync_cfg_t *cmd, uint8_t *out_buf, size_t out_cap);
X3P_API size_t x3p_encode_b6_query(uint8_t query_type, uint8_t *out_buf, size_t out_cap);
X3P_API size_t x3p_encode_bb_group_prop(const x3p_evt_group_prop_mirror_t *evt, uint8_t *out_buf, size_t out_cap);
X3P_API size_t x3p_encode_bc_group_bind(const x3p_cmd_group_bind_sync_t *cmd, uint8_t *out_buf, size_t out_cap);

/* 神牛 2.4G 组号 & 0xBC 功率码编解码工具 (对齐 X3 原厂 0.1 EV 规范) */
X3P_API int         x3p_gid_to_idx(uint8_t gid);
X3P_API uint8_t     x3p_idx_to_gid(int idx);
X3P_API const char *x3p_gid_label(uint8_t gid);
X3P_API uint8_t     x3p_godox_power_to_dim(uint8_t power_raw);
X3P_API uint8_t     x3p_dim_to_godox_power(uint8_t dim);
X3P_API size_t      x3p_format_godox_power(uint8_t power_raw, char *out, size_t cap);

#ifdef __cplusplus
}
#endif

#endif /* X3PRO_BRIDGE_PROTO_H */
