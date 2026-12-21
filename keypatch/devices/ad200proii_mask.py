# -*- coding: utf-8 -*-
"""Godox AD200 Pro II —— 独立 KEY 菜单版（ad200proii_mask）

作者：Priestess (@PriestessVFTS)（原始同步字代码洞架构）；独立菜单 KEY / V9.1.2 / RF 0xFE 扩展

不再占用原版 Mask（蒙版，+0x13/+0x14 完整保留原版功能），而是将主菜单由 15 项扩展为 17 项，
新增独立「KEY / KEY模式」开关，状态保存至设置结构体空闲持久化字节 0x200009B4 + 0x0E：

    +0x0E == 0   ->  原版公式   sync = 50024 / (ID + 1)
    +0x0E >= 1   ->  私有密钥   sync = KEY ^ (ID & 0x7F)  (ID=0 时等于 KEY，支持 CH+ID 双区分)

切换 KEY 后立即触发 CC2500 重载同步字，并随原版 64 B EEPROM 块（偏移 +0x20）自动掉电保存；
开机与菜单版本显示更新为 V9.1.2；其余固件能力支持通过 options 独立开关：
1. unlock_1024    : 解锁 1/1024 超低功率（复用原版 TTL101 101 项单调表，本机 M / 接收引闪 RX / S1/S2 全支持）
2. unlock_8192    : M 档可选实验档，普通闪光外推脉宽，高速同步外推定时器比较值，未做测光标定。
3. overdrive_11   : 途径 A 安全满放档 1.1/1（绝不改高压充电目标电压；保留原版 1/1 与脉宽，
                    维持 1/2+0.9 <-> 1/1 <-> 1.1/1 严格阶梯，并支持 2.4G RF 0xFE 远程 1.1/1）
4. ui_redesign    : 彩屏主界面顶部独立位置显示金字 KEY（不占用原版 Mask 图标），
                    保留全部原版元素与前置分组识别色灯（0x08010158），清晰渲染 1/1024 与 1.1/1
5. led_flash_mode : LED 造型灯/常亮灯新增闪光模式（Cont/Inter/Flash，持续/闪灭/闪光）：
                    空闲自动压至 0% 输出并保留目标亮度显示，双路引闪触发瞬间恢复目标亮度曝光，
                    闪光结束后立即归 0%。
第 17 行 TTL RX 可选自动或仅标准。两路无线接收均支持 X3 Pro 的造型灯色温命令 0xD8，独立于 led_flash_mode 和功率选项。

固件运行基址为真实 STM32 Flash 基址 BASE = 0x0800C000（文件长度不变 387,248 B）：
    0x08019226 (off 0x0D226) -> 0x08067F1A (off 0x5BF1A): @PriestessVFTS 原版 34 B 同步字分支（读 +0x0E）
    0x08067F3C..0x08068537   : 无损整理 18 个状态图标后独立使用的菜单区
    0x080402DE..0x080405B5   : 728 B 释放 M91 洞（M91 与 TTL101[10..100] 364 项逐字节一致，恒常复用）
"""

import hashlib
import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import antireplay  # noqa: E402
import common  # noqa: E402
import ext_8192  # noqa: E402
import native_ttl_rx as nttl_rx  # noqa: E402
from families import proii_direct, proii_fonts, proii_rx  # noqa: E402

BASE = 0x0800C000
ORIGINAL_SIZE = 387248

IMAGE_NAME = "AD200ProII_V1.05.bin"
IMAGE_SHA256 = "30783860ede87b4bd30678cf820a8f2f6e0d8bc505344d42de1d3561c69f400b"

# CC2500 同步字函数及外部辅助桩（真实 Flash 基址 0x0800C000）
SYNC_FUNC = 0x08019224
HEAD_ADDR = 0x08019226
HEAD_SIZE = 10
HEAD_END = 0x08019230
TAIL_ADDR = 0x08019230
TAIL_SIZE = 40

HELPER_REG_WRITE = 0x08024EB4
HELPER_DELAY = 0x0801D962
HELPER_STROBE = 0x08024F80

# 代码洞布局
CAVE_ADDR = 0x08067F1A
SYNC_CAVE_SIZE = 34
LITERAL_ADDR = CAVE_ADDR + 0x1E          # 0x08067F38
EXTRA_CAVE_ADDR = CAVE_ADDR + SYNC_CAVE_SIZE  # 0x08067F3C
EXTRA_CAVE_END = 0x080682C8              # 908 B 纯 0xFF
M91_CAVE_ADDR = 0x080402DE               # 释放后的 M91 洞（728 B）
M91_CAVE_END = 0x080405B6
TTL101_TABLE_ADDR = 0x08040B66           # 101 项 x 2B x 4 bank (stride 0xCA)
TTL101_M91_ADDR = TTL101_TABLE_ADDR + 20 # M91 等效偏移（Multi 0..0x5A）
T01_91_ADDR = 0x08041562                 # 91 项 t0.1 分母表
COLOR91_ADDR = 0x080405B6                # Color 模式 91 x 4B 表
PROP_LUT_ADDR = 0x0804143E               # 91 B PROP 映射表
PROP_PCT_ADDR = 0x0804024A               # 25 B 亮度百分比表

# SRAM 地址（.data 0x20000000..0x20000707，扩展 .bss 至 0x2001D5DB，由启动 scatterload 清零）
SETTINGS_ADDR = 0x200009B4
SHADOW_SETTINGS_ADDR = 0x20000B2A
MODE_OFFSET = 0x0E                       # 独立空闲设置字节（0x0803FDF2[0x0E]==1，原版 Mask +0x13/+0x14 完整保留）
MODE_THRESHOLD = 1
KEY_FLAG_ADDR = SETTINGS_ADDR + MODE_OFFSET
KEY_FLAG_ON_VALUE = MODE_THRESHOLD

RAM_MODE_FLAGS = 0x20000004
RAM_MOD_CCT = 0x20000009                 # 造型灯色温索引 0..32，显示 (索引 + 28) × 100 K
RAM_MOD_MODE = 0x2000000A
RAM_M_POWER = 0x20000010
RAM_MENU_EDIT = 0x20000016
RAM_MENU_CURSOR = 0x20000017
RAM_RF_GROUP = 0x20000018
RAM_RF_CH = 0x2000001B
RAM_RF_ID = 0x2000001C
RAM_MOD_PCT = 0x2000001D
RAM_TTL_PWR = 0x20000039
RAM_PROP_CACHE = 0x2000003A
RAM_END_C = 0x2000003C
RAM_FLASHING = 0x2000003F
RAM_BRAND = 0x20000070
RAM_LED_MODE = 0x20000071
RAM_INTER_CNT = 0x20000072
OD11_FLAG_ADDR = 0x20000075              # 空闲 .data 字节（位于 1B 0x20000074 与 0x20000078 之间）
UI_KEY_SHADOW_ADDR = 0x20000076          # UI KEY/AR/ATK 指示缓存
OD11_UI_SHADOW_ADDR = 0x20000077         # UI 1.1/1 刷新缓存
RAM_HEAD_STATE = 0x20000090
RAM_HEAD_TYPE = 0x20000093
RAM_HEAD_SUB = 0x20000095
RAM_SLAVE_HSS = 0x20000152
RAM_RF_RXBUF = 0x20000155                # 原版 CC2500 4 B 接收包缓冲
RAM_HEAD6_LED = 0x200001E8
RAM_LAMP_SW = 0x200001F8
RAM_FMT_TMP = 0x20000554
RAM_WIDGET_DENOM = 0x20000384
RAM_WIDGET_DEC = 0x20000388
RAM_WIDGET_NUM = 0x2000038C
RAM_WIDGET_SLASH = 0x20000390
RAM_WIDGET_MASK = 0x200003C4
# 扩展 .bss 从 0x2001D588 开始，启动时额外清零 72 B，包含 Direct EV 状态
RAM_EXT_BASE = 0x2001D588
RAM_MENU_KEY_BTN = 0x2001D588            # +0x00
RAM_MENU_KEY_TITLE = 0x2001D58C          # +0x04
RAM_MENU_KEY_VAL = 0x2001D590            # +0x08
RAM_HOME_KEY_LBL = 0x2001D594            # +0x0C
RAM_AR_LAST_CTR = 0x2001D598             # +0x10..+0x1F: uint32_t last_ctr[4] (4 机位 TX_ID 0..3)
RAM_AR_CAND_CTR = 0x2001D5A8             # +0x20..+0x2F: uint32_t cand_ctr[4] (KeeLoq 双帧重同步)
RAM_AR_RXBUF = 0x2001D5B8                # +0x30..+0x3B: uint8_t ar_rxbuf[12] (12 B 安全帧缓冲)
RAM_ATK_ALARM = 0x2001D5C4               # +0x3C: uint8_t 重放/验签失败告警标志 (ATK)
RAM_AR_MODE_SYNCED = 0x2001D5C5          # +0x3D: uint8_t 上次已同步至 CC2500 的 KEY 模式 (0/1/2)
RAM_NTTL_STATE = 0x2001D5C8              # +0x40..+0x43: hdr/wire/mask/eff, +0x46..47: Direct EV active and saved profile

# 多品牌原版 TTL 2.4G RF v1 独立 106 B 重复函数去重洞（与 0x080286BC 逐字节全同，仅 1 处 BL 调用 0x080325EC，零函数指针）
NTTL_DUP_KEEP_ADDR = 0x080286BC
NTTL_DUP_CAVE_ADDR = 0x08028726
NTTL_DUP_CAVE_END = 0x08028790
NTTL_DUP_CALLER = 0x080325EC
RAM_RX_ROW = RAM_EXT_BASE + 0x48         # row, title, value
RF1_RX_FN = 0x08016930
RF1_RX_HOOK = 0x08016934
RF2_RX_FN = 0x08017994
RF2_RX_HOOK = 0x08017998

# V1.05 的两份 A9 分发表止于 D7。两路 D3 开关处理使用相同的寄存器和栈帧，
# 让 RF2 共用 RF1 的 D3 分支，腾出其余 66 B 处理 D8，不移动原版跳表或字面量。
RF1_MOD_SWITCH = 0x08016CBA
RF2_MOD_SWITCH = 0x08017D44
RF2_MOD_SWITCH_END = 0x08017D8A
RF_DEFAULT_SITES = (0x08016DAC, 0x08017E1A)
RF2_RX_TAIL = 0x08017E1E
RAM_RF_UNKNOWN = 0x2000014C

# 两份 160 B LVGL 样式查询函数仅内部 BL 位移不同，目标均为 0x080346A0。
# 仅在启用实验档时把第二份的唯一入口跳转改到第一份。
STYLE_KEEP_ADDR = 0x0803454C
STYLE_DUP_ADDR = 0x080345EC
STYLE_DUP_END = 0x0803468C
STYLE_DUP_ENTRY = 0x08034548
# 热累计使用的原版查表索引。独立副本只在进入原版函数前更新，不改原始显示值。
RAM_PROP_INDEX = RAM_EXT_BASE + 0x3E
PROP_INDEX_LITERAL = 0x08012318
PROP_CALLERS = (
    (0x08013F3E, True), (0x080151B0, False), (0x0801530C, False),
    (0x08019BAE, True), (0x08019EA0, True), (0x0801A004, True),
)

# 固件内已核验功能与 LVGL API 地址
FN_GET_T01 = 0x0800FE40
FN_GET_MANUAL_PULSE = 0x0800FFC4
FN_GET_MULTI_PULSE = 0x08010078
FN_CLAMP_POWER = 0x080147B8
FN_FMT_POWER = 0x080148AC
FN_MTASK = 0x08014BD0
FN_END_FLASH = 0x08014F58
FN_SCALE_IGBT = 0x0801795C
FN_CC2500_SET_CH = 0x080191C4
FN_CC2500_READ_RX = 0x08024DF8
FN_CC2500_WRITE_BURST = 0x08024F98
FN_LV_GET_BITMAP_FMT = 0x0802C21C
FN_LV_GET_GLYPH_DSC = 0x0802C252
FN_LV_GET_GLYPH_DSC_FMT = 0x0802C2F8
FN_LED_HW_OFF = 0x08036E34
FN_MENU_CREATE_ROW = 0x08037F0C
FN_FRONT_LED = 0x08010158                # 前置分组识别色灯（严禁改动）
FN_HV_CHARGE_WAIT = 0x08012018           # 高压充放电（严禁改动）
FN_LV_COLOR = 0x08028910
FN_LV_LABEL_CREATE = 0x0802DE7C
FN_LV_LABEL_TEXT = 0x0802EB20
FN_LV_LABEL_FMT = 0x0802EB8E
FN_LV_OBJ_ALIGN = 0x0802F66A
FN_LV_CLEAR_FLAG = 0x0802FCFC
FN_LV_GET_CHILD = 0x08030520
FN_LV_OBJ_VALID = 0x08031F1C
FN_LV_SET_POS = 0x08032FA8
FN_LV_SET_BG_COLOR = 0x080331E6
FN_LV_SET_ALIGN = 0x08033396
FN_LV_SET_COLOR = 0x080333A0
FN_LV_SET_FONT = 0x080333B8

FONT_MENU_23 = 0x080499F0                # 含 KEY / 模式 / 开 / 关 / On / Off / Flash / 闪光 / V9.1.2 / 1/1024 / AR-ON / ATK (+fallback 抗重放)
FONT_NUM_27 = 0x0804A614                 # 含 ' %.0123456789'
FONT_DENOM_27W = 0x0804B824              # 27px 宽体数字字库（含 ' -./0123456789OPR'，1024 宽 101.5px < 240px 屏幕）
FONT_DENOM_60 = 0x08050AC8               # 原版 60px 大号功率字库（含 ' .0123456789FLOT'）
FONT_ICON_18 = 0x08052ADC                # 原版图标字体

# 3 组已核验全同重复内联函数去重洞（零函数指针引用、零 16 位跳转、逐字节与主体完全一致）：
#   1) lv_color_make 8x48B 副本 (0x08028984..0x08028B04, 384 B, 14 处 BL -> 0x08028954)
#   2) lv_color_mix  4x52B 副本 (0x08028B38..0x08028C08, 208 B, 17 处 BL -> 0x08028B04)
#   3) lv_area_copy 11x18B 副本 (0x080275FC..0x080276C0, 196 B 4字节对齐, 40 BL + 1 B.W -> 0x080275E8)
COLOR_KEEP_ADDR = 0x08028954
COLOR_DUP_CAVE_ADDR = 0x08028984
COLOR_DUP_CAVE_END = 0x08028B04
COLOR_DUP_CALLERS = (
    0x080287AC, 0x080287C0, 0x080287D4, 0x080287E8, 0x08028822,
    0x08028C6A, 0x08028C7E, 0x08028C92, 0x08029564, 0x080298D8,
    0x0802D22C, 0x0802D25C, 0x0803473C, 0x0803D328,
)

MIX_KEEP_ADDR = 0x08028B04
MIX_DUP_CAVE_ADDR = 0x08028B38
MIX_DUP_CAVE_END = 0x08028C08
MIX_DUP_CALLERS = (
    0x0801C232, 0x0801C240, 0x0801C24A, 0x08024A5E, 0x08028898,
    0x0802ECDE, 0x0802ED06, 0x0802ED2E, 0x0802ED4E, 0x0802ED76,
    0x0802ED96, 0x0802EDB2, 0x0802EDD2, 0x0802EDF2, 0x0802EE12,
    0x0802EE2A, 0x0802EE42,
)

AREA_KEEP_ADDR = 0x080275E8
AREA_DUP_CAVE_ADDR = 0x080275FC
AREA_DUP_CAVE_END = 0x080276C0
AREA_DUP_CALLERS = (
    (0x0801AE4C, True), (0x0801D6D4, True), (0x0801D7B4, True), (0x0801D876, True),
    (0x0801D9C2, True), (0x0801DF7E, True), (0x0801EB6C, True), (0x0801ED34, True),
    (0x0801ED3C, True), (0x0801ED50, True), (0x0801ED7C, True), (0x0801F164, True),
    (0x0801F35E, True), (0x0801F466, True), (0x0801F612, True), (0x0801F69E, True),
    (0x0802028A, True), (0x08021126, True), (0x0802115A, True), (0x0802124A, True),
    (0x08021A88, True), (0x08023E58, True), (0x08025EC6, True), (0x0802A088, True),
    (0x0802A356, True), (0x0802A5EA, True), (0x0802ADBA, True), (0x0802AF48, True),
    (0x0802FA06, True), (0x0803055A, True), (0x08030660, False), (0x08031E50, True),
    (0x08031E9C, True), (0x08031F62, True), (0x080338BA, True), (0x0803403E, True),
    (0x08034066, True), (0x08039822, True), (0x08039868, True), (0x08039870, True),
    (0x0803D1A6, True),
)

AREA_H_KEEP_ADDR = 0x080276C0
AREA_H_DUP_CAVE_ADDR = 0x080276CC
AREA_H_DUP_CAVE_END = 0x08027738
AREA_H_DUP_CALLERS = (
    (0x0801A584, True), (0x0801C972, True), (0x0801C97E, True), (0x0801D534, True),
    (0x0801D5F0, True), (0x0801DA8E, True), (0x0801DDD8, True), (0x0801DE7E, True),
    (0x0801DF64, True), (0x0801E84E, True), (0x0801EA56, True), (0x0801F0F6, True),
    (0x0801F190, True), (0x0801F1DA, True), (0x0801F3DE, True), (0x0801F4A2, True),
    (0x08020844, True), (0x08020930, True), (0x08021196, True), (0x08021AA8, True),
    (0x08021ABA, True), (0x08021AD6, True), (0x08021AE6, True), (0x08021B8C, True),
    (0x0802286A, True), (0x080229A6, True), (0x08022CD4, True), (0x080244FE, True),
    (0x0802AE90, True), (0x0802AE98, True), (0x0802AF0E, True), (0x0802E718, True),
    (0x0802E72A, True), (0x0802E85A, True), (0x0802E8D0, True), (0x0802E918, True),
    (0x080306CC, False), (0x08037564, True), (0x080376D6, True), (0x080379C2, True),
    (0x08039460, True), (0x08039A86, True), (0x0803D1DA, True), (0x0803F1A8, True),
)
AREA_H_DUP_PTRS = (0x0801D0BC, 0x0801F554)

AREA_W_KEEP_ADDR = 0x08027754
AREA_W_DUP_CAVE_ADDR = 0x08027760
AREA_W_DUP_CAVE_END = 0x080277F0
AREA_W_DUP_CALLERS = (
    (0x0801A578, True), (0x0801CA6A, True), (0x0801CA76, True), (0x0801CAE8, True),
    (0x0801CAF4, True), (0x0801D53C, True), (0x0801D56C, True), (0x0801D5DE, True),
    (0x0801D5F8, True), (0x0801DA86, True), (0x0801DAAC, True), (0x0801DDAE, True),
    (0x0801DE60, True), (0x0801DF5C, True), (0x0801E05A, True), (0x0801E10E, True),
    (0x0801E38A, True), (0x0801E438, True), (0x0801E846, True), (0x0801EA4E, True),
    (0x0801F0EE, True), (0x0801F1B0, True), (0x0801F1D2, True), (0x0801F3D8, True),
    (0x0801F4C6, True), (0x0802040C, True), (0x0802042A, True), (0x08020822, True),
    (0x080208EE, True), (0x0802118E, True), (0x08021AA0, True), (0x08021AB2, True),
    (0x08021ACE, True), (0x08021AE0, True), (0x08021B44, True), (0x08021B76, True),
    (0x08021BF2, True), (0x08021D0C, True), (0x08021E18, True), (0x08021F34, True),
    (0x08022070, True), (0x080221C2, True), (0x080222CA, True), (0x080223DA, True),
    (0x080224D2, True), (0x08022862, True), (0x0802299E, True), (0x08022CCC, True),
    (0x080280C0, True), (0x0802814C, True), (0x080295E6, True), (0x08029736, True),
    (0x08029762, True), (0x08029A50, True), (0x08029A7A, True), (0x0802AB7E, True),
    (0x0802AC06, True), (0x0802AC5E, True), (0x0802AE88, True), (0x0802AEA0, True),
    (0x0802AF06, True), (0x0802B1B6, True), (0x0802E022, True), (0x0802E108, True),
    (0x0802E12E, True), (0x0802E1FE, True), (0x0802E34A, True), (0x0802E370, True),
    (0x0802E428, True), (0x0802E4F2, True), (0x0802E518, True), (0x0802E5CC, True),
    (0x0802E68E, True), (0x0802E69C, True), (0x0802E7D6, True), (0x0802E8FA, True),
    (0x08031846, False), (0x0803755C, True), (0x080376CE, True), (0x080379BA, True),
    (0x08039458, True), (0x08039A4C, True), (0x0803D1CA, True), (0x0803F172, True),
)
AREA_W_DUP_PTRS = (0x0801D0B8, 0x0801F550)

# LVGL v8 1-bpp 静态后备字形（用于 FONT_MENU_23.fallback，真实渲染中文“抗重放”，零豆腐块，跨平台确定性）
_AR_CJK_GLYPHS = (
    # (codepoint, box_w, box_h, ofs_x, ofs_y, adv_w_fp4, 1bpp_packed_bytes)
    (0x6297, 18, 17, 2, -1, 352, bytes.fromhex(
        "1020040c01010047fefc00040001000043f01c840c210d08404210108404611110444c11f20780")),
    (0x653E, 19, 20, 1, -2, 352, bytes.fromhex(
        "0808010100106004080ffdfe2061040c2083841f50822320446408848110f0221c08418108582111882c193b01c00000")),
    (0x91CD, 17, 16, 2, -1, 352, bytes.fromhex(
        "7ffe00403fffe01003ffe1041082087ffc208210410fff8410400803fff80201ffff")),
)


def _build_lvgl_fallback_font(
    base_va: int, get_dsc_fn: int, get_bmp_fn: int,
    line_height: int, base_line: int,
    glyphs: tuple = _AR_CJK_GLYPHS,
) -> bytes:
    """构造 231 B 标准 LVGL v8 lv_font_t + 1-bpp SPARSE_TINY 后备字库（供 FONT_MENU_23.fallback 挂接）。"""
    n = len(glyphs)
    dsc_va = base_va + 28
    cmap_va = dsc_va + 24
    gdsc_va = cmap_va + 20
    ulist_va = gdsc_va + (1 + n) * 8
    bmp_va = ulist_va + n * 2

    range_start = glyphs[0][0]
    range_len = glyphs[-1][0] - range_start + 1
    ulist = b"".join(struct.pack("<H", cp - range_start) for cp, *_ in glyphs)

    bmps = bytearray()
    gdsc = bytearray(8)  # gid 0 保留
    for _cp, bw, bh, ox, oy, adv_w, bdata in glyphs:
        bidx = len(bmps)
        bmps.extend(bdata)
        u0 = (bidx & 0xFFFFF) | ((adv_w & 0xFFF) << 20)
        u1 = (bw & 0xFF) | ((bh & 0xFF) << 8) | ((ox & 0xFF) << 16) | ((oy & 0xFF) << 24)
        gdsc.extend(struct.pack("<II", u0, u1))

    lv_font = struct.pack(
        "<IIhhbbbBIII",
        get_dsc_fn | 1, get_bmp_fn | 1,
        line_height, base_line, 0, -2, 2, 0,
        dsc_va, 0, 0,
    )
    # bitfield: cmap_num=1 (bits 0..8) | bpp=1 (bits 9..12) | bitmap_format=0
    fmt_dsc = struct.pack("<IIIIHHI", bmp_va, gdsc_va, cmap_va, 0, 0, (1 << 9) | 1, 0)
    cmap = struct.pack("<IHHIIHBB", range_start, range_len, 1, ulist_va, 0, n, 3, 0)
    blob = lv_font + fmt_dsc + cmap + bytes(gdsc) + ulist + bytes(bmps)
    if len(blob) & 1:
        blob += b"\x00"
    return blob

STR_MASK_ICON = 0x080369A0               # "\ue64f"
STR_EMPTY = 0x08036970                   # ""
STR_ON_EN = 0x08038424                   # "On"
STR_OFF_EN = 0x080384C0                  # "Off"
STR_ON_CN = 0x08038454                   # "开"
STR_OFF_CN = 0x08038480                  # "关"
STR_INTER_EN = 0x08038434                # "Inter"
STR_INTER_CN = 0x08038460                # "闪灭"
STR_FLASH_CN = 0x0803E362                # "闪光"
STR_FMT_DEC = 0x08014A6C                 # "%d.%d"
STR_FMT_INT = 0x08014A74                 # "%d"
STR_SLASH = 0x08014A7C                   # "/"
STR_FMT_EMPTY = 0x08014A84               # ""

# 原版字节校验
ORIG_HEAD = bytes.fromhex("4cf26831401cb1fbf0f4")
HEAD_MASK_ID = bytes.fromhex("00f07f00")       # and.w r0, r0, #0x7F
ORIG_HEAD_PATCH = bytes.fromhex("4ef076ba")    # b.w 0x08067F1A (from 0x0801922A)
BRANCH_ORIG = bytes.fromhex("b1f77cb9")        # b.w 0x08019230 (from 0x08067F34)

# 所有补丁点的原版精确字节表（写入前强校验）
ORIG_SITES = {
    0x08019226: bytes.fromhex("4cf26831401cb1fbf0f4"),
    0x08067F1A: b"\xff" * 942,
    # scatterload zeroinit 长度字段，扩展后清零至 0x2001D5DB
    0x0806A728: bytes.fromhex("80ce0100"),
    # 独立 KEY 持久化 / 即时同步 / 16 项主菜单扩展
    0x0800D75E: bytes.fromhex("0e490978c1777047"),
    0x08026B26: bytes.fromhex("c07f11490870"),
    0x08018250: bytes.fromhex("0f48a2790078824200d111b9a07100f0e1ff"),
    0x0803BBB2: bytes.fromhex("a06ac5f8f000"),
    0x0803BC04: bytes.fromhex("387805eb80004068"),
    0x0803BC14: bytes.fromhex("3878002105eb80004068"),
    0x0801888A: bytes.fromhex("a04205d1"),
    0x0803840E: bytes.fromhex("bde8fe83"),
    0x0803E176: bytes.fromhex("bde8f081"),
    # 固件版本号 V9.1.2 与 1/512 -> 1/1024 菜单显示
    0x0803ACC8: bytes.fromhex("052000294ff000034ff00102"),
    0x0803ADCC: b"Version: V%d.%d%d\x00\x00\x00",
    0x0803AE14: "版本: V%d.%d%d".encode("utf-8") + b"\x00\x00\x00\x00",
    0x080383E0: bytes.fromhex("0520009000230122"),
    0x080384F8: b"V%d.%d%d\x00\x00\x00\x00",
    0x08038498: b"1/512\x00\x00\x00",
    0x0803843C: b"1.0\x00",
    # M91 -> TTL101
    0x0800FF38: bytes.fromhex("de020408"),
    0x08010064: bytes.fromhex("de020408"),
    0x080100D4: bytes.fromhex("de020408"),
    0x0800FE7C: bytes.fromhex("c2f15a02"),
    0x0800FE94: bytes.fromhex("34f81120"),
    0x0800FEE6: bytes.fromhex("b2f8b620"),
    0x0800FEFC: bytes.fromhex("b2f86c21"),
    0x0800FF02: bytes.fromhex("b2f82222"),
    0x080100AC: bytes.fromhex("b0f8b600"),
    0x080100BA: bytes.fromhex("b0f86c01"),
    0x080100C0: bytes.fromhex("b0f82202"),
    # 可选 1/8192 分支的边界检查
    STYLE_DUP_ENTRY: bytes.fromhex("00f050b8"),
    PROP_INDEX_LITERAL: struct.pack("<I", RAM_M_POWER),
    0x0800DC48: bytes.fromhex("617367e6"),
    0x08012B40: bytes.fromhex("6b7344e6"),
    0x0800EBCE: bytes.fromhex("c0b2"),
    0x0800F4FC: bytes.fromhex("c7f15a00c0b2"),
    0x0800FF60: bytes.fromhex("c0f15000c2b213480a70134c01780f48124b02290078c0f15000c0b2"),
    0x080147CC: bytes.fromhex("462803d9"),
    0x080148DC: bytes.fromhex("462913d8"),
    0x08016726: bytes.fromhex("10b51368"),
    0x0800CFCC: bytes.fromhex("25480078"),
    0x0800D0A8: bytes.fromhex("2e480078"),
    0x08016B7C: bytes.fromhex("84f800e0"),
    0x08017C06: bytes.fromhex("84f800e0"),
    0x080147E2: bytes.fromhex("50255a24"),
    0x08019A7A: bytes.fromhex("0a2804d099e0"),
    # Clamps / Dial / RX / Flash
    0x0800D99A: bytes.fromhex("5a21"),
    0x0801284C: bytes.fromhex("5a23"),
    0x0800DC20: bytes.fromhex("207bff2807d0"),
    0x0800DC32: bytes.fromhex("5a28"),
    0x08012B00: bytes.fromhex("287bff2805d0"),
    0x08012B28: bytes.fromhex("5a28"),
    0x0800EBBA: bytes.fromhex("5a22"),
    0x0800EBCA: bytes.fromhex("c0f16400"),
    0x0800EBD2: bytes.fromhex("5a28"),
    0x0800DE54: bytes.fromhex("114908701149"),
    0x080147B8: bytes.fromhex("30b51848184a"),
    0x080147E4: bytes.fromhex("5a24"),
    0x08014804: bytes.fromhex("5a28"),
    0x08016C02: bytes.fromhex("5a2a027003d9ff2a01d05a210170"),
    0x080177CE: bytes.fromhex("5a200a785a2a"),
    0x08017C8C: bytes.fromhex("5a2a027003d9ff2a01d05a210170"),
    0x0801797E: bytes.fromhex("41f27c50814200d288b2"),
    0x0800FE40: bytes.fromhex("30b502460020ff2a"),
    0x0800FFC4: bytes.fromhex("214810b50078c0f15a00c1b21f480170"),
    0x0800FFF4: bytes.fromhex("c2f15a02"),
    0x08010008: bytes.fromhex("34f81100"),
    0x08010034: bytes.fromhex("b2f8b600"),
    0x0801003E: bytes.fromhex("b2f86c01"),
    0x08010044: bytes.fromhex("b2f82202"),
    # fmt_power & 独立 Home KEY 徽标（绝不改动原版 Mask 图标 0x0803671C / 0x080371B2 / 0x08039FA4）
    0x08014904: bytes.fromhex("5a29"),
    0x080149E0: bytes.fromhex("6ff00d000090c3101122"),
    0x08014A08: bytes.fromhex("0323"),
    0x0801490E: bytes.fromhex("1af03ef9"),
    0x08019924: bytes.fromhex("15f033f9"),
    0x08014914: bytes.fromhex("23784ff00a0cc3f1"),
    0x0803B51C: bytes.fromhex("fc280608"),
    0x08036494: bytes.fromhex("0078814209d1"),
    0x08037332: bytes.fromhex("206dbde8f8432e22c121fbf734be"),
    0x08036754: bytes.fromhex("8e4af1791078"),
    # 抗重放（CC2500 写寄存器 / 0x1A 盲闪门控 / RX FIFO 12B 验签 / 信道频偏 / FONT_MENU_23.fallback / 设置上限表+0x0E）
    0x08024EB4: bytes.fromhex("13b50122"),
    0x08017492: bytes.fromhex("38781a280fd0"),
    0x0801749C: bytes.fromhex("0df0acfc"),
    0x080191C4: bytes.fromhex("10b50446"),
    0x08049A04: bytes.fromhex("00000000"),
    0x0803FE00: bytes.fromhex("01"),
    # led_flash_mode
    0x0803FDF6: bytes.fromhex("01"),
    0x08038134: bytes.fromhex("f6f7f4fc"),
    0x0803823A: bytes.fromhex("f6f771fc"),
    0x08014C26: bytes.fromhex("012a01d1012b07d0"),
    0x08014D50: bytes.fromhex("534810f80a00534908705349085c"),
    0x08014E3C: bytes.fromhex("184911f80a10184a1170184a515c"),
    0x08014F86: bytes.fromhex("0748047010bd"),
    0x0800F3E2: bytes.fromhex("2548007801280ad127f023fd2348817841f001018170214940f6c4100880"),
    0x0801A120: bytes.fromhex("2e48007801280ad11cf084fe2c48817841f0010181702b4940f6c4100880"),
    # 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 106 B 去重调用与双路径 RF1/RF2 接收挂钩
    0x080325EC: bytes.fromhex("f6f79bf8"),
    0x08016934: bytes.fromhex("502803d0fa4b1b789842"),
    0x08017998: bytes.fromhex("502803d0fb4b1b789842"),
    RF_DEFAULT_SITES[0]: bytes.fromhex("04484be7"),
    RF_DEFAULT_SITES[1]: bytes.fromhex("8ef80460"),
}

DEVICE = {
    "id": "ad200proii_mask",
    "name": "Godox AD200 Pro II（独立 KEY 菜单 + 抗重放版）",
    "kind": "flash",
    "model": "AD200 Pro II",
    "firmware_version": "V9.1.2",
    "image": "devices/ad200proii/firmware/" + IMAGE_NAME,
    "base": BASE,
    "sha256": IMAGE_SHA256,
    "out_name": "AD200ProII_V9.1.2_key{key:04X}_mask.bin",
    "container_name": "AD200ProII_V9.1.2_key{key:04X}_mask_container.bin",
    "notes": (
        "第 17 项 TTL RX 切换自动和仅标准接收。主菜单新增第 16 项独立 KEY / KEY模式三态开关（关 / 开 / 抗重放，+0x0E 持久化，原版 Mask 蒙版完整保留）；"
        "支持普通私钥同步字 KEY^(ID&0x7F) 与 12B SPECK-64/128 滚动码+白化+密钥频偏+ATK 告警抗重放，版本号 V9.1.2，"
        "支持 X3 Pro 遥控双色温造型灯（2800–6000 K）。本机 M / 接收引闪 RX / S1/S2 默认 1/1024..1.1/1 与 RF 0xFE。普通 M 和高速同步 M 可选实验下限 1/8192，未做测光标定。（作者：@PriestessVFTS）"
    ),
    "options": [
        antireplay.ANTI_REPLAY_OPTION,
        {
            "id": "unlock_1024",
            "label": "解锁 1/1024 超低功率",
            "default": True,
            "filename_tag": {False: "no1024"},
            "desc": "复用原版 TTL101 101 项单调脉冲表，解锁本机 M / 接收引闪 RX / S1/S2 1/1024 (0.0) 超低功率输出与动态缩字防溢出显示。M 高速同步低于 1/128 的输出为实验档，未经测光标定。",
        },
        {
            "id": "unlock_8192",
            "implies": ["unlock_1024"],
            "label": "实验：M 档解锁 1/2048、1/4096、1/8192",
            "desc": "包含 1/1024。普通 M 和高速同步 M，适用 H200 II、H200J II、H200、H200J 和 H200R。脉宽由原始数据表外推，未经测光标定，极低档可能不闪或输出不稳定。高速同步按定时器比较值外推，保留色温和频闪限制。",
            "default": False,
            "type": "bool",
            "risk": "high",
            "filename_tag": {True: "8192"},
        },
        {
            "id": "overdrive_11",
            "label": "安全满放档 1.1/1",
            "default": True,
            "filename_tag": {False: "no11"},
            "desc": "途径 A 在 1/1 之上新增 1.1/1（不改高压目标电压，IGBT 脉宽约 1.6x，严格保留 1/2+0.9 <-> 1/1 <-> 1.1/1，接受 RF 0xFE）",
        },
        dict(ext_8192.OVERDRIVE_LEVEL_OPTION),
        {
            "id": "ui_redesign",
            "label": "彩屏独立 KEY/AR/ATK 状态徽标",
            "default": True,
            "filename_tag": {False: "noui"},
            "desc": "主屏顶部独立位置醒目显示金字 KEY / 青字 AR / 红字 ATK 重放告警（不占用原版 Mask 图标），保留前置色灯与全部元素",
        },
        {
            "id": "led_flash_mode",
            "label": "LED 造型灯闪光模式",
            "default": True,
            "filename_tag": {False: "noflash"},
            "desc": "造型灯循环增加 Flash/闪光 档：空闲归 0% 保留目标%显示，引闪瞬间恢复目标亮度，结束后归 0%",
        },
    ],
    "usage": {
        "toggle": "主菜单滚动到底部第 16 项「KEY / KEY模式」，按 SET 一键循环切换 关(Off) -> 开(On) -> 抗重放(AR-ON)，原版 Mask 蒙版完全不受影响",
        "on_state": "「开」立即启用私有同步字 KEY^(ID&0x7F)；「抗重放」进一步启用 12B SPECK-64/128 滚动码 + 32-bit MAC + CC2500 白化 + 密钥频偏 + 封堵 PKTLEN=1 盲闪，拦截重放弹出红字 ATK 告警",
        "off_state": "CC2500 立即恢复原版公式 50024/(ID+1)、4B 明文帧与原版频点，主屏徽标隐藏",
        "indicator": "彩屏主界面顶部独立显示金字 KEY / 青字 AR / 红字 ATK（不占用 Mask 图标）；1/1024 自动缩字防溢出，版本显示 V9.1.2",
        "side_effect": "实验档 1/2048 至 1/8192 可用于普通 M 和高速同步 M。极短脉宽可能出现亮度不稳定或不闪。保留特殊灯头、恒色温和频闪限制，原版 16 组与 Mask 保留。",
        "persistence": "是（随原版 64 B EEPROM 块 +0x20 自动保存，恢复出厂设置自动复位为关闭）",
    },
}


# ---------------------------------------------------------------- Thumb-2 编码与两遍汇编器


def _off(va: int) -> int:
    return va - BASE


def _t_movw(rd: int, imm16: int) -> bytes:
    imm16 &= 0xFFFF
    h1 = 0xF240 | (((imm16 >> 11) & 1) << 10) | ((imm16 >> 12) & 0xF)
    h2 = (((imm16 >> 8) & 0x7) << 12) | ((rd & 0xF) << 8) | (imm16 & 0xFF)
    return struct.pack("<HH", h1, h2)


def _t_movt(rd: int, imm16: int) -> bytes:
    imm16 &= 0xFFFF
    h1 = 0xF2C0 | (((imm16 >> 11) & 1) << 10) | ((imm16 >> 12) & 0xF)
    h2 = (((imm16 >> 8) & 0x7) << 12) | ((rd & 0xF) << 8) | (imm16 & 0xFF)
    return struct.pack("<HH", h1, h2)


def _t_mov32(rd: int, val: int) -> bytes:
    val &= 0xFFFFFFFF
    if val == 0x20000000:
        return struct.pack("<HH", 0xF04F, 0x5000 | ((rd & 0xF) << 8))
    if val == 0x08000000:
        return struct.pack("<HH", 0xF04F, 0x6000 | ((rd & 0xF) << 8))
    lo = val & 0xFFFF
    hi = (val >> 16) & 0xFFFF
    out = _t_movw(rd, lo)
    if hi:
        out += _t_movt(rd, hi)
    return out


def _t_b_w(src: int, dst: int, link: bool = False) -> bytes:
    off = dst - (src + 4)
    if not (-16777216 <= off <= 16777214) or (off & 1):
        raise ValueError("B.W/BL out of range: %#x -> %#x (%d)" % (src, dst, off))
    s = (off >> 24) & 1
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = (~(i1 ^ s)) & 1
    j2 = (~(i2 ^ s)) & 1
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    h1 = 0xF000 | (s << 10) | imm10
    h2 = (0xD000 if link else 0x9000) | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", h1, h2)


def _t_bcc_w(cond: int, src: int, dst: int) -> bytes:
    off = dst - (src + 4)
    if not (-1048576 <= off <= 1048574) or (off & 1):
        raise ValueError("Bcc.W out of range: %#x -> %#x (%d)" % (src, dst, off))
    s = (off >> 20) & 1
    j2 = (off >> 19) & 1
    j1 = (off >> 18) & 1
    imm6 = (off >> 12) & 0x3F
    imm11 = (off >> 1) & 0x7FF
    h1 = 0xF000 | (s << 10) | ((cond & 0xF) << 6) | imm6
    h2 = 0x8000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", h1, h2)


def _t_nop_pad(nbytes: int) -> bytes:
    if nbytes < 0 or (nbytes & 1):
        raise ValueError("Bad NOP pad length: %d" % nbytes)
    return b"\x00\xbf" * (nbytes // 2)


_COND = {
    "eq": 0, "ne": 1, "hs": 2, "cs": 2, "lo": 3, "cc": 3,
    "mi": 4, "pl": 5, "vs": 6, "vc": 7, "hi": 8, "ls": 9,
    "ge": 10, "lt": 11, "gt": 12, "le": 13,
}


class _ThumbAsm:
    """简洁两遍 Thumb-2 符号汇编器（支持内部标签与远距离 32 位跳转）。"""

    def __init__(self, base_va: int, end_va: int):
        self.base_va = base_va
        self.end_va = end_va
        self.ops: list[tuple[str, tuple]] = []
        self.labels: dict[str, int] = {}
        self._pool: list[int] = []
        self._pool_set: set[int] = set()

    def ldr_lit(self, rt: int, val: int) -> None:
        assert 0 <= rt <= 7
        v = val & 0xFFFFFFFF
        if v not in self._pool_set:
            self._pool_set.add(v)
            self._pool.append(v)
        self.ops.append(("ldr_lit", (rt, v)))

    def label(self, name: str) -> None:
        self.ops.append(("label", (name,)))

    def raw(self, data: bytes) -> None:
        self.ops.append(("raw", (data,)))

    def align(self, n: int = 4) -> None:
        self.ops.append(("align", (n,)))

    def cstr(self, name: str, s: str) -> None:
        self.label(name)
        b = s.encode("utf-8") + b"\x00"
        if len(b) & 1:
            b += b"\x00"
        self.raw(b)

    def nop(self) -> None:
        self.raw(b"\x00\xbf")

    def movs(self, rd: int, imm8: int) -> None:
        assert 0 <= rd <= 7 and 0 <= imm8 <= 255
        self.raw(struct.pack("<H", 0x2000 | (rd << 8) | imm8))

    def movw(self, rd: int, imm16: int) -> None:
        self.raw(_t_movw(rd, imm16))

    def mov32(self, rd: int, val: int) -> None:
        self.raw(_t_mov32(rd, val))

    def mov_sym(self, rd: int, sym: str) -> None:
        self.ops.append(("mov_sym", (rd, sym)))

    def adr(self, rt: int, sym: str) -> None:
        assert 0 <= rt <= 7
        self.ops.append(("adr", (rt, sym)))

    def cmp_i(self, rn: int, imm8: int) -> None:
        assert 0 <= rn <= 7 and 0 <= imm8 <= 255
        self.raw(struct.pack("<H", 0x2800 | (rn << 8) | imm8))

    def adds_i(self, rd: int, imm8: int) -> None:
        assert 0 <= rd <= 7 and 0 <= imm8 <= 255
        self.raw(struct.pack("<H", 0x3000 | (rd << 8) | imm8))

    def subs_i(self, rd: int, imm8: int) -> None:
        assert 0 <= rd <= 7 and 0 <= imm8 <= 255
        self.raw(struct.pack("<H", 0x3800 | (rd << 8) | imm8))

    def mov_r(self, rd: int, rm: int) -> None:
        self.raw(struct.pack("<H", 0x4600 | ((rd >> 3) << 7) | ((rm & 0xF) << 3) | (rd & 7)))

    def cmp_r(self, rn: int, rm: int) -> None:
        self.raw(struct.pack("<H", 0x4500 | ((rn >> 3) << 7) | ((rm & 0xF) << 3) | (rn & 7)))

    def muls(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x4340 | (rm << 3) | rd))

    def adds_r(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x1800 | (rm << 6) | (rn << 3) | rd))

    def lsls_i(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 0 <= imm5 <= 31
        self.raw(struct.pack("<H", 0x0000 | (imm5 << 6) | (rm << 3) | rd))

    def lsrs_i(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7 and 1 <= imm5 <= 32
        self.raw(struct.pack("<H", 0x0800 | ((imm5 & 31) << 6) | (rm << 3) | rd))

    def subs_r(self, rd: int, rn: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x1A00 | (rm << 6) | (rn << 3) | rd))

    def eors_r(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x4040 | (rm << 3) | rd))

    def orrs_r(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x4300 | (rm << 3) | rd))

    def ldr_idx(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x5800 | (rm << 6) | (rn << 3) | rt))

    def str_idx(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x5000 | (rm << 6) | (rn << 3) | rt))

    def ldrb_idx(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x5C00 | (rm << 6) | (rn << 3) | rt))

    def strb_idx(self, rt: int, rn: int, rm: int) -> None:
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0x5400 | (rm << 6) | (rn << 3) | rt))

    def sub_sp(self, imm: int) -> None:
        assert (imm & 3) == 0 and 4 <= imm <= 508
        self.raw(struct.pack("<H", 0xB080 | (imm >> 2)))

    def add_sp(self, imm: int) -> None:
        assert (imm & 3) == 0 and 4 <= imm <= 508
        self.raw(struct.pack("<H", 0xB000 | (imm >> 2)))

    def str_sp(self, rt: int, off: int) -> None:
        assert 0 <= rt <= 7 and (off & 3) == 0 and 0 <= off <= 1020
        self.raw(struct.pack("<H", 0x9000 | (rt << 8) | (off >> 2)))

    def ldr_sp(self, rt: int, off: int) -> None:
        assert 0 <= rt <= 7 and (off & 3) == 0 and 0 <= off <= 1020
        self.raw(struct.pack("<H", 0x9800 | (rt << 8) | (off >> 2)))

    def ror_i(self, rd: int, rm: int, imm5: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rm <= 12 and 1 <= imm5 <= 31
        h1 = 0xEA4F
        h2 = ((imm5 >> 2) << 12) | (rd << 8) | ((imm5 & 3) << 6) | 0x30 | rm
        self.raw(struct.pack("<HH", h1, h2))

    def ubfx(self, rd: int, rn: int, lsb: int, width: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= lsb <= 31 and 1 <= width <= 32 - lsb
        h1 = 0xF3C0 | rn
        h2 = ((lsb >> 2) << 12) | (rd << 8) | ((lsb & 3) << 6) | (width - 1)
        self.raw(struct.pack("<HH", h1, h2))

    def orr_lsl(self, rd: int, rn: int, rm: int, shift: int) -> None:
        assert 0 <= rd <= 12 and 0 <= rn <= 12 and 0 <= rm <= 12 and 0 <= shift <= 31
        h1 = 0xEA40 | rn
        h2 = ((shift >> 2) << 12) | (rd << 8) | ((shift & 3) << 6) | rm
        self.raw(struct.pack("<HH", h1, h2))

    def uxtb(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0xB2C0 | (rm << 3) | rd))

    def uxth(self, rd: int, rm: int) -> None:
        assert 0 <= rd <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<H", 0xB280 | (rm << 3) | rd))

    def ldrb_i(self, rt: int, rn: int, imm5: int = 0) -> None:
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31:
            self.raw(struct.pack("<H", 0x7800 | (imm5 << 6) | (rn << 3) | rt))
        else:
            assert 0 <= imm5 <= 4095
            self.raw(struct.pack("<HH", 0xF890 | rn, (rt << 12) | imm5))

    def strb_i(self, rt: int, rn: int, imm5: int = 0) -> None:
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= imm5 <= 31:
            self.raw(struct.pack("<H", 0x7000 | (imm5 << 6) | (rn << 3) | rt))
        else:
            assert 0 <= imm5 <= 4095
            self.raw(struct.pack("<HH", 0xF880 | rn, (rt << 12) | imm5))

    def ldrh_i(self, rt: int, rn: int, off: int = 0) -> None:
        assert (off & 1) == 0
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= off <= 62:
            self.raw(struct.pack("<H", 0x8800 | ((off >> 1) << 6) | (rn << 3) | rt))
        else:
            assert 0 <= off <= 4095
            self.raw(struct.pack("<HH", 0xF8B0 | rn, (rt << 12) | off))

    def strh_i(self, rt: int, rn: int, off: int = 0) -> None:
        assert (off & 1) == 0
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= off <= 62:
            self.raw(struct.pack("<H", 0x8000 | ((off >> 1) << 6) | (rn << 3) | rt))
        else:
            assert 0 <= off <= 4095
            self.raw(struct.pack("<HH", 0xF8A0 | rn, (rt << 12) | off))

    def ldr_i(self, rt: int, rn: int, off: int = 0) -> None:
        assert (off & 3) == 0
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= off <= 124:
            self.raw(struct.pack("<H", 0x6800 | ((off >> 2) << 6) | (rn << 3) | rt))
        else:
            assert 0 <= off <= 4095
            self.raw(struct.pack("<HH", 0xF8D0 | rn, (rt << 12) | off))

    def str_i(self, rt: int, rn: int, off: int = 0) -> None:
        assert (off & 3) == 0
        if 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= off <= 124:
            self.raw(struct.pack("<H", 0x6000 | ((off >> 2) << 6) | (rn << 3) | rt))
        else:
            assert 0 <= off <= 4095
            self.raw(struct.pack("<HH", 0xF8C0 | rn, (rt << 12) | off))

    def ldr_r(self, rt: int, rn: int) -> None:
        self.ldr_i(rt, rn, 0)

    def ldrh_idx2(self, rt: int, rn: int, rm: int) -> None:
        self.raw(struct.pack("<HH", 0xF830 | (rn & 0xF), ((rt & 0xF) << 12) | 0x0010 | (rm & 0xF)))

    def ldrh_idx4_2(self, rt: int, rn: int, rm: int) -> None:
        """rn += rm*4 + 2 辅助: lsls idx,2 + add + ldrh [tmp,#2]"""
        assert 0 <= rt <= 7 and 0 <= rn <= 7 and 0 <= rm <= 7
        self.raw(struct.pack("<HH", 0xF830 | rn, (rt << 12) | 0x0020 | rm))

    def and_i(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 255
        self.raw(struct.pack("<HH", 0xF000 | (rn & 0xF), ((rd & 0xF) << 8) | imm8))

    def orr_i(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 255
        self.raw(struct.pack("<HH", 0xF040 | (rn & 0xF), ((rd & 0xF) << 8) | imm8))

    def eor_i(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 255
        self.raw(struct.pack("<HH", 0xF080 | (rn & 0xF), ((rd & 0xF) << 8) | imm8))

    def tst_i(self, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 255
        self.raw(struct.pack("<HH", 0xF010 | (rn & 0xF), 0x0F00 | imm8))

    def rsb_i(self, rd: int, rn: int, imm8: int) -> None:
        assert 0 <= imm8 <= 255
        self.raw(struct.pack("<HH", 0xF1C0 | (rn & 0xF), ((rd & 0xF) << 8) | imm8))

    def udiv(self, rd: int, rn: int, rm: int) -> None:
        self.raw(struct.pack("<HH", 0xFBB0 | (rn & 0xF), 0xF0F0 | ((rd & 0xF) << 8) | (rm & 0xF)))

    def push(self, regs: list[int], lr: bool = False) -> None:
        hi = [r for r in regs if r >= 8]
        if hi:
            mask = sum(1 << r for r in regs) | (0x4000 if lr else 0)
            self.raw(struct.pack("<HH", 0xE92D, mask))
        else:
            mask = sum(1 << r for r in regs) | (0x100 if lr else 0)
            self.raw(struct.pack("<H", 0xB400 | mask))

    def pop(self, regs: list[int], pc: bool = False, lr: bool = False) -> None:
        assert not (pc and lr)
        hi = [r for r in regs if r >= 8]
        if hi or lr:
            mask = sum(1 << r for r in regs) | (0x8000 if pc else 0) | (0x4000 if lr else 0)
            self.raw(struct.pack("<HH", 0xE8BD, mask))
        else:
            mask = sum(1 << r for r in regs) | (0x100 if pc else 0)
            self.raw(struct.pack("<H", 0xBC00 | mask))

    def bx_lr(self) -> None:
        self.raw(b"\x70\x47")

    def b(self, target) -> None:
        self.ops.append(("b", (target,)))

    def b16(self, target) -> None:
        self.ops.append(("b16", (target,)))

    def bl(self, target) -> None:
        self.ops.append(("bl", (target,)))

    def bcc(self, cond_name: str, target) -> None:
        self.ops.append(("bcc", (_COND[cond_name], target)))

    def bcc16(self, cond_name: str, target) -> None:
        self.ops.append(("bcc16", (_COND[cond_name], target)))

    def build(self) -> tuple[bytes, dict[str, int]]:
        cur = self.base_va
        self.labels = {}
        for kind, args in self.ops:
            if kind == "label":
                name = args[0]
                if name in self.labels:
                    raise ValueError("Duplicate label: %s" % name)
                self.labels[name] = cur
            elif kind == "raw":
                cur += len(args[0])
            elif kind == "align":
                n = args[0]
                cur = (cur + n - 1) & ~(n - 1)
            elif kind == "mov_sym":
                cur += 8  # fixed movw+movt
            elif kind in ("ldr_lit", "adr"):
                cur += 2
            elif kind in ("bcc16", "b16"):
                cur += 2
            elif kind in ("b", "bl", "bcc"):
                cur += 4

        pool_addrs: dict[int, int] = {}
        if self._pool:
            pool_cur = (cur + 3) & ~3
            for v in self._pool:
                pool_addrs[v] = pool_cur
                pool_cur += 4

        buf = bytearray()
        cur = self.base_va
        for kind, args in self.ops:
            if kind == "label":
                pass
            elif kind == "raw":
                buf.extend(args[0])
                cur += len(args[0])
            elif kind == "align":
                n = args[0]
                nxt = (cur + n - 1) & ~(n - 1)
                if nxt > cur:
                    buf.extend(_t_nop_pad(nxt - cur))
                    cur = nxt
            elif kind == "mov_sym":
                rd, sym = args
                val = self.labels[sym]
                buf.extend(_t_movw(rd, val & 0xFFFF))
                buf.extend(_t_movt(rd, (val >> 16) & 0xFFFF))
                cur += 8
            elif kind == "adr":
                rt, sym = args
                dst = self.labels[sym]
                delta = dst - ((cur + 4) & ~3)
                assert 0 <= delta <= 1020 and (delta & 3) == 0, (sym, hex(cur), hex(dst), delta)
                buf.extend(struct.pack("<H", 0xA000 | ((rt & 7) << 8) | (delta >> 2)))
                cur += 2
            elif kind == "ldr_lit":
                rt, v = args
                delta = pool_addrs[v] - ((cur + 4) & ~3)
                assert 0 <= delta <= 1020 and (delta & 3) == 0, (hex(cur), hex(pool_addrs[v]), delta)
                buf.extend(struct.pack("<H", 0x4800 | ((rt & 7) << 8) | (delta >> 2)))
                cur += 2
            elif kind == "b":
                t = args[0]
                dst = self.labels[t] if isinstance(t, str) else int(t)
                buf.extend(_t_b_w(cur, dst, link=False))
                cur += 4
            elif kind == "bl":
                t = args[0]
                dst = self.labels[t] if isinstance(t, str) else int(t)
                buf.extend(_t_b_w(cur, dst, link=True))
                cur += 4
            elif kind == "bcc":
                cond, t = args
                dst = self.labels[t] if isinstance(t, str) else int(t)
                buf.extend(_t_bcc_w(cond, cur, dst))
                cur += 4
            elif kind == "b16":
                t = args[0]
                dst = self.labels[t] if isinstance(t, str) else int(t)
                delta = dst - (cur + 4)
                assert (delta & 1) == 0 and -2048 <= delta <= 2046, (hex(cur), hex(dst), delta)
                imm11 = (delta >> 1) & 0x7FF
                buf.extend(struct.pack("<H", 0xE000 | imm11))
                cur += 2
            elif kind == "bcc16":
                cond, t = args
                dst = self.labels[t] if isinstance(t, str) else int(t)
                delta = dst - (cur + 4)
                assert (delta & 1) == 0 and -256 <= delta <= 254, (hex(cur), hex(dst), delta)
                imm8 = (delta >> 1) & 0xFF
                buf.extend(struct.pack("<H", 0xD000 | (cond << 8) | imm8))
                cur += 2

        if self._pool:
            pad = ((cur + 3) & ~3) - cur
            if pad:
                buf.extend(_t_nop_pad(pad))
                cur += pad
            for v in self._pool:
                buf.extend(struct.pack("<I", v))
                cur += 4

        if self.base_va + len(buf) > self.end_va:
            raise ValueError("Code cave overflow: 0x%08X > 0x%08X (need %d B, max %d B)" % (
                self.base_va + len(buf), self.end_va, len(buf), self.end_va - self.base_va))
        return bytes(buf), dict(self.labels)


# ---------------------------------------------------------------- 补丁构造


def build_head() -> bytes:
    code = HEAD_MASK_ID + _t_b_w(HEAD_ADDR + 4, CAVE_ADDR) + b"\x00\xbf"
    assert len(code) == HEAD_SIZE, len(code)
    return code


def build_sync_cave(key: int) -> bytes:
    c = b""
    c += b"\x07\x4b"                        # +00 ldr  r3,[pc,#0x1c] -> 0x08067F38
    c += b"\x9b\x7b"                        # +02 ldrb r3,[r3,#0x0e] (独立 KEY 设置字节)
    c += b"\x01\x2b"                        # +04 cmp  r3,#1
    c += b"\x03\xd3"                        # +06 blo  0x08067F2A (原版公式)
    c += _t_movw(4, key)                    # +08 movw r4,#KEY
    c += b"\x44\x40"                        # +0C eors r4, r0 (KEY ^ (ID & 0x7F))
    c += b"\x04\xe0"                        # +0E b.n  0x08067F34
    c += b"\x4c\xf2\x68\x31"                # +10 movw r1,#0xC368
    c += b"\x40\x1c"                        # +14 adds r0,r0,#1
    c += b"\xb1\xfb\xf0\xf4"                # +16 udiv r4,r1,r0
    c += BRANCH_ORIG                        # +1A b.w  0x08019230
    c += struct.pack("<I", SETTINGS_ADDR)   # +1E 字面量 0x08067F38
    assert len(c) == SYNC_CAVE_SIZE, len(c)
    return c


# 兼容旧符号名 build_cave
build_cave = build_sync_cave


def _norm_options(options: dict | None) -> dict:
    opts = common.normalize_options(DEVICE, options)
    if opts.get("overdrive_level") == "off":
        opts["overdrive_11"] = False
    return opts


def _emit_can_od11_sub(a: _ThumbAsm) -> None:
    """生成共享子函数 can_od11() -> r0=1/0（先判断 M_power==0 && OD11_FLAG!=0 的入口 is_od11_active 随后紧接）。"""
    a.label("is_od11_active")
    a.mov32(3, 0x20000000)
    a.ldrb_i(0, 3, 0x10)                # M_power
    a.cmp_i(0, 0)
    a.bcc16("ne", "od11_false")
    a.ldrb_i(0, 3, OD11_FLAG_ADDR - 0x20000000)
    a.cmp_i(0, 0)
    a.bcc16("eq", "od11_false")
    # 顺序落入 can_od11
    a.label("can_od11")
    a.mov32(3, 0x20000000)
    a.ldrb_i(0, 3, 0x04)                # RAM_MODE_FLAGS (bit0..1=1 M模式, bit4=0 非HSS; 常规/RX/S1/S2均适用)
    a.and_i(0, 0, 0x13)
    a.cmp_i(0, 1)
    a.bcc16("ne", "od11_false")
    a.ldrb_i(0, 3, 0x152)               # RAM_SLAVE_HSS
    a.cmp_i(0, 0)
    a.bcc16("ne", "od11_false")
    a.ldrb_i(0, 3, 0x95)                # RAM_HEAD_SUB
    a.cmp_i(0, 5)
    a.bcc16("eq", "od11_false")
    a.movs(0, 1)
    a.bx_lr()
    a.label("od11_false")
    a.movs(0, 0)
    a.bx_lr()


def _emit_clr_od11(a: _ThumbAsm, r_tmp: int = 2, r_base: int = 3) -> None:
    a.mov32(r_base, 0x20000000)
    a.movs(r_tmp, 0)
    a.strb_i(r_tmp, r_base, OD11_FLAG_ADDR - 0x20000000)


def _emit_extra_power_helpers(clabels: dict, wlabels: dict) -> tuple[bytes, dict[str, int]]:
    """101..130 不得用于原版 101 项 TTL 表寻址。M 和 t0.1 共用同一脉宽。"""
    a = _ThumbAsm(STYLE_DUP_ADDR, STYLE_DUP_END)

    # manual_pulse_entry 已压入 r4,lr。t0.1 从原版入口尾跳，自己保存返回地址。
    a.label("t01_extra")
    a.push([4], lr=True)
    a.bl("micro_pulse")
    a.cmp_i(0, 0)
    a.bcc16("eq", "t01_done")
    a.udiv(0, 1, 0)
    a.label("t01_done")
    a.pop([4], pc=True)

    # 输入 r0=功率码，输出 r0=微秒、r1=各灯头原有的 t0.1 换算系数。
    # 切换模式期间的陈旧值和 OFF 不可进入算术外推或变成非零脉冲。
    a.label("micro_pulse")
    a.cmp_i(0, ext_8192.PWR_MIN_8192)
    a.bcc16("hi", "invalid")
    a.mov32(3, 0x20000000)
    a.ldrb_i(2, 3, RAM_MODE_FLAGS - 0x20000000)
    a.and_i(2, 2, 0x13)
    a.cmp_i(2, 1)
    a.bcc16("ne", "invalid")
    a.label("direct_pulse")  # Caller already checked TTL and bounded the power code.
    a.ldrb_i(2, 3, RAM_SLAVE_HSS - 0x20000000)
    a.cmp_i(2, 0)
    a.bcc16("ne", "invalid")
    a.ldrb_i(2, 3, RAM_HEAD_SUB - 0x20000000)
    a.cmp_i(2, 5)
    a.bcc16("eq", "invalid")
    a.ldr_lit(1, SETTINGS_ADDR)
    a.ldrb_i(1, 1, 1)
    a.cmp_i(1, 1)
    a.bcc16("eq", "invalid")
    a.ldrb_i(2, 3, RAM_HEAD_TYPE - 0x20000000)
    a.cmp_i(2, 1)
    a.bcc16("ne", "try_j")
    a.movs(2, 41)  # TTL101[0][0]
    a.ldr_lit(1, 23500 * 50)
    a.b16("extrapolate")
    a.label("try_j")
    a.subs_i(2, 2)
    a.cmp_i(2, 1)
    a.bcc16("hi", "invalid")
    a.movs(2, 50)  # TTL101[1][0]
    a.ldr_lit(1, 16200 * 60)
    a.label("extrapolate")
    # 按一代的 1 - (code - 100) / 64 比例，四舍五入到整微秒。
    # H200II 41 -> 22 µs，H200JII 50 -> 27 µs。标称档位未经测光标定。
    a.rsb_i(0, 0, 164)
    a.muls(0, 2)
    a.adds_i(0, 32)
    a.lsrs_i(0, 0, 6)
    a.bx_lr()
    a.label("invalid")
    a.movs(0, 0)
    a.bx_lr()

    # 101..130：分母 8192、4096、2048，余数为 0..9。负小数也使用含减号的小字库。
    a.label("fmt_extra")
    a.bl(clabels["fmt_set_denom_27"])
    a.ldr_lit(1, SETTINGS_ADDR)
    a.ldrb_i(1, 1, 6)
    a.cmp_i(1, 0)
    a.bcc("ne", wlabels["negative_decimal"])
    a.rsb_i(3, 3, ext_8192.PWR_MIN_8192)
    a.movw(2, 8192)
    a.label("denom")
    a.cmp_i(3, 10)
    a.bcc16("lo", "fraction")
    a.subs_i(3, 10)
    a.lsrs_i(2, 2, 1)
    a.b16("denom")
    a.label("fraction")
    a.ldr_lit(1, RAM_FMT_TMP)
    a.strh_i(2, 1, 8)
    a.strb_i(3, 1, 1)
    a.b(0x0801499C)
    return a.build()


def _emit_negative_decimal(a: _ThumbAsm) -> None:
    a.label("negative_decimal")
    a.subs_i(3, 100)
    a.movs(2, 0)
    a.label("tenths")
    a.cmp_i(3, 10)
    a.bcc16("lo", "negative_value")
    a.adds_i(2, 1)
    a.subs_i(3, 10)
    a.b16("tenths")
    a.label("negative_value")
    a.adr(1, "negative_format")
    a.bl(FN_LV_LABEL_FMT)
    a.b(0x08014A26)
    a.align(4)
    a.cstr("negative_format", "-%d.%d")
    a.align(2)


# HSS on V1.05 uses the first three 81-word banks (heads 1 / 2,3 / 4).
# The fourth is an unreferenced duplicate of bank 3, before the independent
# TTL tables. Neither the drive tables in use nor the timer period are edited.
HSS_TABLE = 0x08040E8E
HSS_STRIDE = 81 * 2
HSS_AUX = HSS_TABLE + 3 * HSS_STRIDE
HSS_COMPARE = 0x20000062
HSS_PERIOD = 0x20000052
HSS_M_ANCHOR = 42  # both main heads, weakest native M command
HSS_M_FLOOR = 32   # previous 1/512 command, above the reported dropout range

# Two identical HSS profile readers, including their PC-relative literals.
# Keep a tail branch at the second entry. Only reuse its instruction bytes.
HSS_KEEP = 0x0800E46C
HSS_CLONE = 0x080136D4
HSS_CLONE_END = 0x0801378A
DIRECT_CURVE = HSS_CLONE + 4


def _hss_manual_patches(max_power: int) -> tuple[list[tuple[int, bytes, str]], dict[str, int]]:
    """Share the M limit between the dial, both RF paths and the LCD writer."""
    if max_power not in (90, 100, 130):
        raise ValueError("unsupported HSS M range")
    a = _ThumbAsm(HSS_AUX, HSS_AUX + HSS_STRIDE)
    a.label("limit")
    # r3 only. Keep special heads, Multi, TTL and stable colour on their
    # existing paths. The sync bit and the short receiver hold use this code.
    a.ldr_lit(3, RAM_MODE_FLAGS)
    a.ldrb_i(3, 3)
    a.subs_i(3, 1)
    a.lsls_i(3, 3, 30)  # Z iff (flags & 3) == M, including slave HSS
    a.bcc16("ne", "stock")
    a.label("eligible")
    a.ldr_lit(3, RAM_HEAD_TYPE)
    a.ldrb_i(3, 3)
    a.subs_i(3, 1)
    a.cmp_i(3, 2)
    a.bcc16("hi", "stock")
    a.ldr_lit(3, RAM_HEAD_TYPE)
    a.ldrb_i(3, 3, RAM_HEAD_SUB - RAM_HEAD_TYPE)
    a.cmp_i(3, 5)
    a.bcc16("eq", "stock")
    a.ldr_lit(3, SETTINGS_ADDR)
    a.ldrb_i(3, 3, 1)
    a.cmp_i(3, 1)
    a.bcc16("eq", "stock")
    a.movs(3, max_power)
    a.bx_lr()
    a.label("stock")
    a.movs(3, 70)
    a.bx_lr()

    a.label("clamp")
    a.bl("limit")
    a.cmp_i(0, 0xFF)
    a.bcc16("eq", "done")
    a.cmp_r(0, 3)
    a.bcc16("ls", "done")
    a.strb_i(3, 2)
    a.label("done")
    a.pop([4, 5], pc=True)

    a.label("display")
    a.bl("limit")
    a.cmp_r(1, 3)
    a.bcc("ls", 0x08014914)
    a.b(0x08014908)  # OFF or out of range, using r3 as the cap

    a.label("low")
    a.cmp_i(0, 0xFF)
    a.bcc16("eq", "return")
    a.bl("limit")
    a.cmp_r(0, 3)
    a.bcc16("hi", "invalid")
    # The 12-tick register guard is not an ignition threshold. At 1/1024
    # and below the old ramp used 27..12 even during startup. Compress
    # the six extra stops into 10 ticks, rounding to the nearest tick.
    # Keep the same curve for all builds, independent of the dial limit.
    a.label("sustain")
    a.movs(2, 0)
    a.strb_i(2, 1)
    a.subs_i(0, 70 - 3)
    a.movs(2, 6)
    a.udiv(0, 0, 2)
    a.rsb_i(0, 0, HSS_M_ANCHOR)
    a.ldr_lit(3, HSS_PERIOD)
    a.strh_i(0, 3, HSS_COMPARE - HSS_PERIOD)
    a.movs(0, 40)
    a.strh_i(0, 3)
    a.label("return")
    a.pop([4], pc=True)
    a.label("invalid")
    a.movs(2, 10)
    a.b(0x0800FF6C)

    # Local and RF HSS both call 16724 once, then 16750 for each update.
    # Use the table anchor only for the first interval. Leave the saved
    # sustain compare, period, update loop and shutdown code untouched.
    a.label("start")
    a.push([4], lr=True)
    a.cmp_i(1, HSS_M_FLOOR)
    a.bcc16("lo", "resume")
    a.cmp_i(1, HSS_M_ANCHOR)
    a.bcc16("hs", "resume")
    a.bl(DIRECT_CURVE)  # same eligibility for a converted group and its TTL shot
    a.cmp_i(3, 70)
    a.bcc16("ls", "resume")
    a.movs(1, HSS_M_ANCHOR)
    a.label("resume")
    a.ldr_i(3, 2)
    a.b(0x0801672A)
    code, labels = a.build()

    # Read M once. Index 80-code only for 0..70 and retain the existing
    # per-head lookup. The instruction at FF80 uses the flags of cmp r1,2.
    entry = _ThumbAsm(0x0800FF60, 0x0800FF7C)
    entry.cmp_i(0, 70)
    entry.bcc("hi", labels["low"])
    entry.movs(2, 80)
    entry.subs_r(2, 2, 0)
    entry.nop()
    entry.label("store")
    entry.strb_i(2, 1)
    entry.raw(bytes.fromhex("1148 114c 0178 114b"))
    entry.cmp_i(1, 2)
    entry.mov_r(0, 2)
    entry.nop()
    lookup, sites = entry.build()
    if sites["store"] != 0x0800FF6C or len(lookup) != 28:
        raise ValueError("unexpected M HSS lookup layout")
    return [
        (HSS_AUX, code, "M HSS 低功率，保留周期、保护和特殊灯头限制"),
        (0x080147CC, _t_b_w(0x080147CC, labels["clamp"]), "M HSS 拨轮和无线限幅"),
        (0x080148DC, _t_b_w(0x080148DC, labels["display"]), "M HSS 显示不再写回 1/128"),
        (0x08016726, _t_b_w(0x08016726, labels["start"]), "M HSS 低档启动沿用 1/128 起始比较值"),
        (0x0800FF60, lookup, "M HSS 低档独立处理，避免表索引下溢"),
    ], labels


# All seven V1.05 HSS TTL readers use offsets 0, 0xCA and 0x194.
# The fourth bank repeats the third. The *normal* table also uses +0x25E
# for a special head, so that table must remain intact.
HSS_TTL_TABLE = 0x08041116
HSS_TTL_STRIDE = 101 * 2
DIRECT_AUX = HSS_TTL_TABLE + 3 * HSS_TTL_STRIDE


def _direct_drive(manual: dict[str, int], micro: int | None) -> tuple[bytes, dict[str, int]]:
    """Use the same attainable pulse before and after TTL-to-M conversion."""
    a = _ThumbAsm(DIRECT_CURVE, HSS_CLONE_END)
    # Timer startup has live r0..r2. Only a TTL group with a pending E5
    # can join manual mode here. Multi, B9 and special heads stay native.
    a.ldr_lit(3, RAM_MODE_FLAGS)
    a.ldrb_i(3, 3)
    a.lsls_i(3, 3, 30)
    a.bcc("ne", manual["limit"])
    a.ldr_lit(3, RAM_NTTL_STATE)
    a.ldrb_i(3, 3, proii_direct.DIRECT_ACTIVE)
    a.cmp_i(3, 0)
    a.bcc("eq", manual["stock"])
    a.b(manual["eligible"])

    # Both selectors enter with r0 = tenths below full, saturated at 130.
    # Keep the heat index within the physical 101-entry TTL table. A
    # restricted head falls back to that table, including its own minimum.
    a.label("normal")
    a.cmp_i(0, 100)
    a.bcc16("ls", "regular")
    if micro is not None:
        a.mov32(3, 0x20000000)
        a.bl(micro)
        a.cmp_i(0, 0)
        a.bcc16("eq", "minimum")
        a.movs(1, 0)
        a.ldr_lit(2, 0x2000015C)
        a.strb_i(1, 2)
        a.b(0x0800CFA4)  # native voltage scaling
    a.label("minimum")
    a.movs(0, 100)
    a.label("regular")
    a.rsb_i(0, 0, 100)
    a.b(0x0800D00C)

    a.label("hss")
    a.push([1], lr=True)
    a.bl(manual["eligible"])
    a.pop([1], lr=True)
    a.cmp_i(3, 70)
    a.bcc16("ls", "index")
    a.cmp_r(0, 3)
    a.bcc16("ls", "index")
    a.mov_r(0, 3)
    a.label("index")
    a.movs(2, 100)
    a.subs_r(2, 2, 0)
    a.bcc16("hs", "bounded")
    a.movs(2, 0)
    a.label("bounded")
    a.cmp_i(3, 70)
    a.bcc16("hi", "matched")
    a.mov_r(0, 2)
    a.b(0x0800D0EE)
    a.label("matched")
    a.ldr_lit(1, 0x2000015C)
    a.strb_i(2, 1)
    # FF60 and sustain store a manual table index through r1. Give them
    # a stack byte so no manual setting, mode or cached index is changed.
    a.sub_sp(4)
    a.mov_r(1, 13)
    a.bl("lookup")
    a.add_sp(4)
    a.b(0x0800D12E)  # retain the native compare and period bounds
    a.label("lookup")
    a.push([4], lr=True)
    a.cmp_i(0, 70)
    a.bcc("hi", manual["sustain"])
    a.b(0x0800FF60)
    return a.build()


def _direct_ev_patches(max_power: int = 100, micro: int | None = None
                       ) -> tuple[list[tuple[int, bytes, str]], dict[str, int]]:
    """Keep E5 independent of the legacy camera compensation curves."""
    patches, manual = _hss_manual_patches(max_power)
    curve, drive = _direct_drive(manual, micro)
    a = _ThumbAsm(DIRECT_AUX, DIRECT_AUX + HSS_TTL_STRIDE)
    sites = proii_direct.SITES["ad200proii_mask"]
    proii_direct.emit(a, RAM_NTTL_STATE, RAM_TTL_PWR, RAM_BRAND, sites, drive=drive)

    proii_direct.emit_prepare(a, "ad200proii_mask")
    code, labels = a.build()
    (normal, _), (hss, _) = sites
    return patches + [
        (HSS_CLONE, _t_b_w(HSS_CLONE, HSS_KEEP) + curve, "共享相同的高速同步入口，统一 E5 与 M 输出"),
        (DIRECT_AUX, code, "Direct EV 主闪与标准 TTL 分开选表"),
        (normal, _t_b_w(normal, labels["normal"]), "普通 TTL 独立解码分组 E5"),
        (hss, _t_b_w(hss, labels["hss"]), "高速 TTL 独立解码分组 E5"),
        *((site, _t_b_w(site, labels["ttl_prepare"], link=True), "普通 TTL 准备时更新主闪脉宽")
          for site, _ in proii_direct.PREPARE["ad200proii_mask"][4]),
    ], labels


def _emit_prop_index_guard(a: _ThumbAsm) -> None:
    # 原版热累计表只有 91 项，使用原版最低档对应的累计系数，不改变阈值和保护逻辑。
    # 入口保留 BL/B.W 语义；原函数开头会重新载入 r0、r1。
    a.label("bounded_prop_index")
    a.ldr_lit(1, RAM_M_POWER)
    a.ldrb_i(0, 1, 0)
    a.cmp_i(0, 90)
    a.bcc16("ls", "prop_index_ready")
    a.movs(0, 90)
    a.label("prop_index_ready")
    a.ldr_lit(1, RAM_PROP_INDEX)
    a.strb_i(0, 1, 0)
    a.b(FN_HV_CHARGE_WAIT)


def _modeling_cct_patches() -> list[tuple[int, bytes, str]]:
    """在原有分组、抗重放和原生 TTL 处理之后接收 A9 <组> D8 <百 K>。"""
    a = _ThumbAsm(RF2_MOD_SWITCH, RF2_MOD_SWITCH_END)
    a.b(RF1_MOD_SWITCH)
    a.label("dispatch")
    # RF1/RF2 进入 default 时 r1=命令-0xB0，r2=值，r6=1，r11=&mode_flags。
    # 两路尾部同样检查 r4 指向的标志并恢复 r4-r12、pc。
    a.cmp_i(1, 0xD8 - 0xB0)
    a.bcc16("eq", "cct")
    a.strb_i(6, 11, RAM_RF_UNKNOWN - RAM_MODE_FLAGS)
    a.b16(RF2_RX_TAIL)
    a.label("cct")
    # 只更新原版 mtask 使用双色温输出的灯头。旧灯头、非法帧均不改色温。
    a.ldrb_i(0, 11, RAM_HEAD_SUB - RAM_MODE_FLAGS)
    a.subs_i(0, 6)
    a.cmp_i(0, 1)
    a.bcc16("hi", RF2_RX_TAIL)
    a.cmp_i(2, 18)
    a.bcc16("lo", RF2_RX_TAIL)
    a.cmp_i(2, 100)
    a.bcc16("hi", RF2_RX_TAIL)
    # X3 Pro 增强版可选 1800..10000 K。映射到本机 2800..6000 K，
    # 不改变开关、FREE/PROP、亮度或闪光参数，下一次 mtask 自行应用。
    a.subs_i(2, 28)
    a.bcc16("hs", "upper")
    a.movs(2, 0)
    a.label("upper")
    a.cmp_i(2, 32)
    a.bcc16("ls", "store")
    a.movs(2, 32)
    a.label("store")
    a.strb_i(2, 11, RAM_MOD_CCT - RAM_MODE_FLAGS)
    a.b16(RF2_RX_TAIL)
    code, labels = a.build()
    patches = [(RF2_MOD_SWITCH, code, "共用原版 D3 开关处理，接收双色温造型灯 D8 指令")]
    for i, va in enumerate(RF_DEFAULT_SITES, 1):
        patches.append((va, _t_b_w(va, labels["dispatch"]), f"RF{i} 造型灯色温 0xD8 分发"))
    return patches


def _receiver_menu(upper, main):
    """A seventeenth row with its own pointers. Never index past the native arrays."""
    a = _ThumbAsm(EXTRA_CAVE_END, proii_fonts.ICON_END)
    a.label("rx_create")
    a.push([6], lr=True)
    a.bl(upper["menu_create_key_hook"])
    a.ldr_i(0, 4, 0x30)
    a.movs(1, 240)
    a.movs(2, 50)
    a.bl(FN_MENU_CREATE_ROW)
    a.ldr_lit(6, RAM_RX_ROW)
    for src, dst in ((0x18, 0), (0x24, 4), (0x28, 8)):
        a.ldr_i(0, 4, src)
        a.str_i(0, 6, dst)
    a.ldr_i(0, 4, 0x20)
    a.ldr_lit(1, FONT_MENU_23)
    a.movs(2, 0)
    a.bl(FN_LV_SET_FONT)
    a.ldr_i(0, 4, 0x20)
    a.adr(1, "rx_icon")
    a.bl(FN_LV_LABEL_TEXT)
    a.ldr_i(0, 6, 4)
    a.adr(1, "rx_label")
    a.bl(FN_LV_LABEL_TEXT)
    a.pop([6], pc=True)

    a.label("rx_focus")
    a.ldrb_i(0, 7, 0)
    a.cmp_i(0, 16)
    a.bcc("ne", upper["menu_get_focus_btn"])
    a.ldr_lit(0, RAM_RX_ROW)
    a.ldr_i(0, 0)
    a.bx_lr()

    a.label("rx_click")
    a.ldr_lit(1, RAM_RX_ROW)
    a.ldr_i(1, 1)
    a.cmp_r(1, 4)
    a.bcc("ne", upper["menu_click_key_hook"])
    proii_rx.toggle(a, RAM_NTTL_STATE)
    a.movs(0, 16)
    a.strb_i(0, 6, 3)
    a.ldr_lit(1, RAM_MENU_EDIT)
    a.strb_i(0, 1, 1)
    a.strb_i(5, 1, 0)
    a.bl(0x080185AC)  # restart the native 400-tick deferred save
    a.bl("rx_refresh")
    a.pop([4, 5, 6, 7, 8], pc=True)

    a.label("rx_values")
    a.bl("rx_refresh")
    a.b(upper["menu_val_key_tail"])
    a.label("rx_refresh")
    a.push([4], lr=True)
    a.ldr_lit(4, RAM_RX_ROW)
    a.ldr_i(4, 4, 8)
    a.cmp_i(4, 0)
    a.bcc16("eq", "rx_done")
    a.mov_r(0, 4)
    a.bl(FN_LV_OBJ_VALID)
    a.cmp_i(0, 0)
    a.bcc16("eq", "rx_done")
    a.ldr_lit(0, SETTINGS_ADDR)
    a.ldrb_i(0, 0, 12)
    a.ldr_lit(2, RAM_NTTL_STATE)
    a.ldrb_i(2, 2, proii_rx.OFFSET)
    a.cmp_i(2, proii_rx.STANDARD)
    a.bcc16("eq", "rx_std")
    a.adr(1, "rx_auto_en")
    a.cmp_i(0, 0)
    a.bcc16("ne", "rx_set")
    a.adr(1, "rx_auto_cn")
    a.b16("rx_set")
    a.label("rx_std")
    a.adr(1, "rx_std_en")
    a.cmp_i(0, 0)
    a.bcc16("ne", "rx_set")
    a.adr(1, "rx_std_cn")
    a.label("rx_set")
    a.mov_r(0, 4)
    a.bl(FN_LV_LABEL_TEXT)
    a.label("rx_done")
    a.pop([4], pc=True)

    a.label("rx_pack")
    a.ldr_lit(1, RAM_NTTL_STATE)
    a.ldrb_i(1, 1, proii_rx.OFFSET)
    a.strb_i(1, 0, 0x21)
    a.b(main["eeprom_pack_hook"])
    a.label("rx_load")
    a.push([2])
    proii_rx.restore(a, 0, 0x21, 6, 2, RAM_NTTL_STATE)
    a.pop([2])
    a.b(main["eeprom_unpack_hook"])
    a.label("rx_defaults")
    a.ldr_lit(1, RAM_NTTL_STATE)
    a.strb_i(0, 1, proii_rx.OFFSET)
    a.b(main["defaults_clr"])
    for name, text in (("icon", "R"), ("label", "TTL RX"), ("auto_cn", "自动"), ("std_cn", "标准"),
                       ("auto_en", "Auto"), ("std_en", "Std")):
        a.align(4)
        a.cstr("rx_" + name, text)
    a.align(4)
    return a.build()


def _build_all_patches(key: int, opts: dict) -> tuple[list[tuple[int, bytes, str]], dict]:
    """根据 options 生成所有确定性补丁块 [(va, new_bytes, desc), ...], meta。"""
    anti_replay = bool(opts["anti_replay"])
    unlock_1024 = bool(opts["unlock_1024"])
    unlock_8192 = bool(opts["unlock_8192"])
    overdrive_11 = bool(opts["overdrive_11"])
    is_od13 = overdrive_11 and (opts.get("overdrive_level") == "1.3")
    ui_redesign = bool(opts["ui_redesign"])
    led_flash_mode = bool(opts["led_flash_mode"])

    max_pwr = ext_8192.PWR_MIN_8192 if unlock_8192 else (0x64 if unlock_1024 else 0x5A)
    max_key_mode = 2 if anti_replay else 1
    patches: list[tuple[int, bytes, str]] = []
    meta: dict = {"labels_upper": {}, "labels_m91": {}, "options": dict(opts)}

    # 1. 始终写入 @PriestessVFTS 原版 10 B + 34 B KEY ^ (ID & 0x7F)（读独立 +0x0E >= 1，对 KEY=1 与抗重放=2 均生效）
    patches.append((
        HEAD_ADDR,
        build_head(),
        "B.W 0x%08X（判设置字节 +0x0E，覆盖 10 B 含后续 NOP）" % CAVE_ADDR,
    ))
    patches.append((
        CAVE_ADDR,
        build_sync_cave(key),
        "+0x%02X >= %d -> 0x%04X^(ID&0x7F)，否则原版公式（原版 Mask 完整保留）" % (MODE_OFFSET, MODE_THRESHOLD, key),
    ))
    # Include three pointers ending at 0x2001D5DB, below the next block at 0x2001E000.
    patches.append((
        0x0806A728,
        struct.pack("<I", 0x0001CED4),
        "scatterload zeroinit 长度 0x1CE80 -> 0x1CED4（启动清零独立 KEY、抗重放与 Native TTL 状态槽）",
    ))
    # 固件版本号 V9.1.2（设备信息中英文 + 主菜单第 15 项版本行）
    patches.extend([
        (0x0803ACC8, bytes.fromhex("022000294ff001034ff00902"), "设备信息版本号参数 1.05 -> 9.1.2"),
        (0x0803ADCC, b"Version: V%d.%d.%d\x00\x00", "设备信息 EN 版本格式 V%d.%d.%d"),
        (0x0803AE14, "版本: V%d.%d.%d".encode("utf-8") + b"\x00\x00\x00", "设备信息 CN 版本格式 V%d.%d.%d"),
        (0x080383E0, bytes.fromhex("0220009001230922"), "主菜单版本号参数 1.05 -> 9.1.2"),
        (0x080384F8, b"V%d.%d.%d\x00\x00\x00", "主菜单版本格式 V%d.%d.%d"),
    ])

    # 2. 上代码洞：0x08067F3C..0x080682C7（908 B 纯 0xFF）
    #    存放：独立 16 项 KEY 三态菜单、OD11 基础/UI 脏检查、独立 Home KEY/AR/ATK 徽标、LED 闪光模式
    ua = _ThumbAsm(EXTRA_CAVE_ADDR, EXTRA_CAVE_END)

    def _emit_ua_strings() -> None:
        ua.align(4)
        ua.cstr("s_k", "K")
        ua.align(4)
        ua.cstr("s_key", "KEY")
        ua.align(4)
        ua.cstr("s_key_cn", "KEY模式")
        ua.align(4)
        if anti_replay:
            ua.cstr("s_ar_en", "AR-ON")
            ua.align(4)
            ua.cstr("s_ar_cn", "抗重放")
            ua.align(4)
            if ui_redesign:
                ua.cstr("s_ar_badge", "AR")
                ua.align(4)
                ua.cstr("s_atk_badge", "ATK")
                ua.align(4)
        if overdrive_11:
            ua.cstr("s_one_dot_one", "1.3" if is_od13 else "1.1")
            ua.align(4)
        if led_flash_mode:
            ua.cstr("s_flash_en", "Flash")
            ua.align(4)

    # ---------- 2A. 独立 KEY 菜单（第 16 项，零占位，支持 关/开/抗重放 三态切换）
    ua.label("menu_create_key_hook")
    ua.push([6], lr=True)
    ua.ldr_i(0, 4, 0x28)
    ua.str_i(0, 5, 0xF0)                # 原版第 15 项（版本）值标签保存
    ua.ldr_i(0, 4, 0x30)                # flex 列表容器（自动扩展滚动高度）
    ua.movs(1, 0xF0)
    ua.movs(2, 0x32)
    ua.bl(FN_MENU_CREATE_ROW)           # 自动绑定点击回调 0x08018755 与 LVGL 编码器组
    ua.ldr_lit(0, 0x00FFD700)
    ua.bl(FN_LV_COLOR)
    ua.mov_r(1, 0)
    ua.ldr_i(0, 4, 0x1C)                # icon 容器设金底色
    ua.movs(2, 0)
    ua.bl(FN_LV_SET_BG_COLOR)
    ua.ldr_i(0, 4, 0x20)                # icon 文本用 FONT_MENU_23 显示 "K"（零缺字）
    ua.ldr_lit(1, FONT_MENU_23)
    ua.movs(2, 0)
    ua.bl(FN_LV_SET_FONT)
    ua.ldr_i(0, 4, 0x20)
    ua.adr(1, "s_k")
    ua.bl(FN_LV_LABEL_TEXT)
    ua.ldr_lit(6, RAM_EXT_BASE)
    ua.ldr_i(0, 4, 0x18)
    ua.str_i(0, 6, 0)                   # RAM_MENU_KEY_BTN
    ua.ldr_i(0, 4, 0x24)
    ua.str_i(0, 6, 4)                   # RAM_MENU_KEY_TITLE
    ua.ldr_i(0, 4, 0x28)
    ua.str_i(0, 6, 8)                   # RAM_MENU_KEY_VAL
    ua.pop([6], pc=True)

    # 重入菜单时支持 cursor == 15 聚焦定位（0x0803BC04 / 0x0803BC14）
    ua.label("menu_get_focus_btn")
    ua.ldrb_i(0, 7, 0)
    ua.cmp_i(0, 15)
    ua.bcc16("ne", "mgf_orig")
    ua.ldr_lit(0, RAM_EXT_BASE)
    ua.ldr_i(0, 0, 0)
    ua.bx_lr()
    ua.label("mgf_orig")
    ua.lsls_i(0, 0, 2)
    ua.adds_r(0, 5, 0)
    ua.ldr_i(0, 0, 4)
    ua.bx_lr()

    # 第 16 项点击回调：按 SET 一键循环 settings[0x0E] (0->1->2->0 或 0<->1) 并清除 ATK 告警
    ua.label("menu_click_key_hook")
    ua.cmp_r(0, 4)
    ua.bcc("eq", 0x0801888E)            # 命中原版第 15 项（版本）
    ua.ldr_i(0, 7, 0x30)
    ua.movs(1, 15)
    ua.bl(FN_LV_GET_CHILD)
    ua.cmp_r(0, 4)
    ua.bcc("ne", 0x0801889A)
    ua.ldr_lit(2, SETTINGS_ADDR)
    ua.ldrb_i(0, 2, MODE_OFFSET)
    ua.adds_i(0, 1)
    ua.cmp_i(0, max_key_mode)
    ua.bcc16("ls", "mck_st")
    ua.movs(0, 0)
    ua.label("mck_st")
    ua.strb_i(0, 2, MODE_OFFSET)
    if anti_replay:
        ua.ldr_lit(1, RAM_EXT_BASE)
        ua.strb_i(5, 1, 0x3C)           # r5==0: 点击 KEY 菜单时清除 ATK 告警
    ua.movs(0, 15)
    ua.strb_i(0, 6, 3)
    ua.mov32(1, 0x20000000)
    ua.strb_i(0, 1, RAM_MENU_CURSOR - 0x20000000)
    ua.strb_i(5, 1, RAM_MENU_EDIT - 0x20000000)   # r5==0，退出编辑态，单击即生效
    ua.bl("menu_val_key_apply")
    ua.pop([4, 5, 6, 7, 8], pc=True)

    # 菜单标题刷新尾挂钩（0x0803E176，支持中英文切换）
    ua.label("menu_title_key_tail")
    ua.ldr_lit(4, RAM_EXT_BASE)
    ua.ldr_i(4, 4, 4)
    ua.cmp_i(4, 0)
    ua.bcc16("eq", "mtk_ret")
    ua.mov_r(0, 4)
    ua.bl(FN_LV_OBJ_VALID)
    ua.cmp_i(0, 0)
    ua.bcc16("eq", "mtk_ret")
    ua.ldr_lit(5, SETTINGS_ADDR)
    ua.ldrb_i(0, 5, 0x0C)
    ua.adr(1, "s_key")
    ua.cmp_i(0, 0)
    ua.bcc16("ne", "mtk_set")
    ua.adr(1, "s_key_cn")
    ua.label("mtk_set")
    ua.mov_r(0, 4)
    ua.bl(FN_LV_LABEL_TEXT)
    ua.label("mtk_ret")
    ua.pop([4, 5, 6, 7, 8], pc=True)

    # 菜单值刷新尾挂钩（0x0803840E）+ 共享应用子函数（支持 关/开/抗重放 与 Off/On/AR-ON）
    ua.label("menu_val_key_tail")
    ua.bl("menu_val_key_apply")
    ua.pop([1, 2, 3, 4, 5, 6, 7, 8, 9], pc=True)

    ua.label("menu_val_key_apply")
    ua.push([4, 5, 6], lr=True)
    ua.ldr_lit(4, RAM_EXT_BASE)
    ua.ldr_i(4, 4, 8)
    ua.cmp_i(4, 0)
    ua.bcc16("eq", "mvk_ret")
    ua.mov_r(0, 4)
    ua.bl(FN_LV_OBJ_VALID)
    ua.cmp_i(0, 0)
    ua.bcc16("eq", "mvk_ret")
    ua.ldr_lit(5, SETTINGS_ADDR)
    ua.ldrb_i(6, 5, MODE_OFFSET)
    ua.ldrb_i(2, 5, 0x0C)
    if anti_replay:
        ua.cmp_i(6, 2)
        ua.bcc16("lo", "mvk_not_ar")
        ua.adr(1, "s_ar_en")
        ua.cmp_i(2, 0)
        ua.bcc16("ne", "mvk_ar_col")
        ua.adr(1, "s_ar_cn")
        ua.label("mvk_ar_col")
        ua.ldr_lit(6, 0x0000E5FF)       # 青色突出抗重放激活态
        ua.b16("mvk_set")
        ua.label("mvk_not_ar")
    ua.ldr_lit(1, STR_ON_EN)
    ua.cmp_i(6, MODE_THRESHOLD)
    ua.bcc16("lo", "mvk_off")
    ua.cmp_i(2, 0)
    ua.bcc16("ne", "mvk_on_col")
    ua.adds_i(1, STR_ON_CN - STR_ON_EN)
    ua.label("mvk_on_col")
    ua.ldr_lit(6, 0x00FFD700)
    ua.b16("mvk_set")
    ua.label("mvk_off")
    ua.cmp_i(2, 0)
    ua.bcc16("eq", "mvk_off_cn")
    ua.adds_i(1, STR_OFF_EN - STR_ON_EN)
    ua.b16("mvk_off_col")
    ua.label("mvk_off_cn")
    ua.adds_i(1, STR_OFF_CN - STR_ON_EN)
    ua.label("mvk_off_col")
    ua.raw(b"\x6f\xf0\x7f\x46")         # mvn.w r6, #0xFF000000 (= 0x00FFFFFF)
    ua.label("mvk_set")
    ua.mov_r(0, 4)
    ua.bl(FN_LV_LABEL_TEXT)
    ua.mov_r(0, 6)
    ua.bl(FN_LV_COLOR)
    ua.mov_r(1, 0)
    ua.mov_r(0, 4)
    ua.movs(2, 0)
    ua.bl(FN_LV_SET_COLOR)
    ua.label("mvk_ret")
    ua.pop([4, 5, 6], pc=True)

    # ---------- 2B. OD11 基础子函数与钩子
    if overdrive_11:
        _emit_can_od11_sub(ua)

        # clamp_power 入口校验（0x080147B8 -> 0x080147BE）
        ua.label("clamp_entry")
        ua.push([4, 5], lr=True)
        ua.bl("is_od11_active")
        ua.mov32(3, 0x20000000)
        ua.strb_i(0, 3, OD11_FLAG_ADDR - 0x20000000)
        ua.mov_r(0, 3)
        ua.adds_i(0, 0x04)
        ua.mov_r(2, 3)
        ua.adds_i(2, 0x10)
        ua.b(0x080147BE)

        # UI 1/1 <-> 1.1/1 脏检查（0x08036494）
        ua.label("ui_pow_dirty")
        ua.ldrb_i(0, 0, 0)
        ua.mov32(3, 0x20000000)
        ua.ldrb_i(2, 3, OD11_FLAG_ADDR - 0x20000000)
        ua.raw(b"\x93\xf8" + struct.pack("<H", 0xC000 | (OD11_UI_SHADOW_ADDR - 0x20000000)))
        ua.raw(b"\x62\x45")              # cmp r2, ip
        ua.bcc16("eq", "ui_pow_chk_m")
        ua.strb_i(2, 3, OD11_UI_SHADOW_ADDR - 0x20000000)
        ua.b(0x080364AE)
        ua.label("ui_pow_chk_m")
        ua.cmp_r(1, 0)
        ua.bcc("ne", 0x080364AE)
        ua.b(0x0803649A)

    # ---------- 2C. ui_redesign 主屏顶部独立 KEY / AR / ATK 状态徽标（不占用 Mask 图标！）
    if ui_redesign:
        ua.label("home_key_create_hook")
        ua.ldr_i(0, 4, 0x50)
        ua.movs(1, 0xC1)
        ua.movs(2, 0x2E)
        ua.bl(FN_LV_SET_POS)            # 原版警告图标定位
        ua.mov_r(0, 9)                  # sb 主屏容器
        ua.bl(FN_LV_LABEL_CREATE)
        ua.mov_r(6, 0)
        ua.ldr_lit(1, RAM_EXT_BASE)
        ua.str_i(6, 1, 0x0C)            # RAM_HOME_KEY_LBL
        ua.mov_r(0, 6)
        ua.ldr_lit(1, FONT_MENU_23)
        ua.movs(2, 0)
        ua.bl(FN_LV_SET_FONT)
        ua.mov_r(0, 6)
        ua.movs(1, 2)                   # LV_ALIGN_TOP_MID（顶部居中，避开 Group/Mask/状态栏/功率）
        ua.movs(2, 0)
        ua.movs(3, 44)
        ua.bl(FN_LV_OBJ_ALIGN)
        ua.bl("home_key_apply")
        ua.pop([3, 4, 5, 6, 7, 8, 9], pc=True)

        ua.label("home_key_poll_hook")
        ua.push([], lr=True)
        ua.bl("home_key_state")         # r0 = 0x80|state (0=OFF,1=KEY,2=AR,4=ATK), r3 = 0x20000000
        ua.ldrb_i(1, 3, UI_KEY_SHADOW_ADDR - 0x20000000)
        ua.cmp_r(0, 1)
        ua.bcc16("ne", "hkp_do")
        ua.ldrb_i(1, 4, 2)
        ua.lsls_i(1, 1, 24)
        ua.bcc16("pl", "hkp_orig")
        ua.label("hkp_do")
        ua.bl("home_key_apply_r0")
        ua.label("hkp_orig")
        ua.mov32(2, 0x20000000)
        ua.adds_i(2, 4)                 # r2 = 0x20000004 (RAM_MODE_FLAGS)
        ua.ldrb_i(1, 6, 7)
        ua.ldrb_i(0, 2, 0)
        ua.pop([], pc=True)

        ua.label("home_key_state")
        if anti_replay:
            ua.ldr_lit(1, RAM_EXT_BASE)
            ua.ldrb_i(0, 1, 0x3C)       # RAM_ATK_ALARM
            ua.cmp_i(0, 0)
            ua.bcc16("eq", "hks_no_atk")
            ua.mov32(3, 0x20000000)
            ua.movs(0, 0x84)            # ATK 告警优先显示
            ua.bx_lr()
            ua.label("hks_no_atk")
        ua.ldr_lit(3, SETTINGS_ADDR)
        ua.ldrb_i(0, 3, MODE_OFFSET)
        ua.mov32(3, 0x20000000)
        ua.cmp_i(0, max_key_mode)
        ua.bcc16("ls", "hks_orr")
        ua.movs(0, 0)
        ua.label("hks_orr")
        ua.orr_i(0, 0, 0x80)
        ua.bx_lr()

        ua.label("home_key_apply")
        ua.push([4, 5, 6], lr=True)
        ua.bl("home_key_state")
        ua.b16("hka_st")
        ua.label("home_key_apply_r0")
        ua.push([4, 5, 6], lr=True)
        ua.label("hka_st")
        ua.mov_r(5, 0)
        ua.strb_i(5, 3, UI_KEY_SHADOW_ADDR - 0x20000000)
        ua.ldr_lit(4, RAM_EXT_BASE)
        ua.ldr_i(4, 4, 0x0C)
        ua.cmp_i(4, 0)
        ua.bcc16("eq", "hka_ret")
        ua.mov_r(0, 4)
        ua.bl(FN_LV_OBJ_VALID)
        ua.cmp_i(0, 0)
        ua.bcc16("eq", "hka_ret")
        ua.ldr_lit(6, 0x00FFD700)       # 默认金字
        if anti_replay:
            ua.cmp_i(5, 0x84)
            ua.bcc16("ne", "hka_chk_ar")
            ua.adr(1, "s_atk_badge")
            ua.ldr_lit(6, 0x00FF2020)   # 红色 ATK 告警
            ua.b16("hka_set")
            ua.label("hka_chk_ar")
            ua.cmp_i(5, 0x82)
            ua.bcc16("ne", "hka_chk_key")
            ua.adr(1, "s_ar_badge")
            ua.ldr_lit(6, 0x0000E5FF)   # 青色 AR 徽标
            ua.b16("hka_set")
            ua.label("hka_chk_key")
        ua.adr(1, "s_key")
        ua.cmp_i(5, 0x80)
        ua.bcc16("ne", "hka_set")
        ua.ldr_lit(1, STR_EMPTY)
        ua.label("hka_set")
        ua.mov_r(0, 4)
        ua.bl(FN_LV_LABEL_TEXT)
        ua.mov_r(0, 6)
        ua.bl(FN_LV_COLOR)
        ua.mov_r(1, 0)
        ua.mov_r(0, 4)
        ua.movs(2, 0)
        ua.bl(FN_LV_SET_COLOR)
        ua.label("hka_ret")
        ua.pop([4, 5, 6], pc=True)

    # ---------- 2D. led_flash_mode
    if led_flash_mode:
        # 钩子落在 0x08038134 / 0x0803823A（原版 4B BL FN_LV_LABEL_TEXT 位置），保留 0x08038132 / 0x08038238
        # 原版 2B `adr r1` 不动，避免 Cont/持续分支 0x08038360->0x08038134 与 0x080382D6->0x0803823A 跳入 BL 中间导致 HardFault
        ua.label("menu_model_en")
        ua.adr(3, "s_flash_en")
        ua.b16("mm_common")

        ua.label("menu_model_cn")
        ua.ldr_lit(3, STR_FLASH_CN)
        ua.label("mm_common")
        ua.ldrb_i(2, 5, 4)
        ua.cmp_i(2, 2)
        ua.bcc16("ne", "mm_go")
        ua.mov_r(1, 3)
        ua.label("mm_go")
        ua.b(FN_LV_LABEL_TEXT)

        ua.label("mtask_gate")
        ua.cmp_i(3, 2)
        ua.bcc16("ne", "mt_normal")
        ua.cmp_i(2, 0)
        ua.bcc("eq", 0x08014C44)
        ua.movs(0, 0)
        ua.strh_i(0, 8, 0x22)
        ua.b(0x08014C2E)
        ua.label("mt_normal")
        ua.cmp_i(2, 1)
        ua.bcc("ne", 0x08014C2E)
        ua.cmp_i(3, 1)
        ua.bcc("eq", 0x08014C3E)
        ua.b(0x08014C2E)

        ua.label("fire_led_hook")
        ua.push([4], lr=True)
        ua.mov32(2, 0x20000000)
        ua.ldrb_i(0, 2, RAM_LED_MODE - 0x20000000)
        ua.cmp_i(0, 1)
        ua.bcc16("ne", "flh_chk_flash")
        ua.mov_r(4, 2)
        ua.bl(FN_LED_HW_OFF)
        ua.ldrb_i(1, 4, RAM_LAMP_SW + 2 - 0x20000000)
        ua.orr_i(1, 1, 1)
        ua.strb_i(1, 4, RAM_LAMP_SW + 2 - 0x20000000)
        ua.movw(0, 0x09C4)
        ua.strh_i(0, 4, RAM_INTER_CNT - 0x20000000)
        ua.pop([4], pc=True)

        ua.label("flh_chk_flash")
        ua.cmp_i(0, 2)
        ua.bcc16("ne", "flh_ret")
        ua.ldrb_i(0, 2, RAM_LAMP_SW - 0x20000000)
        ua.tst_i(0, 4)
        ua.bcc16("eq", "flh_ret")
        ua.ldrb_i(0, 2, RAM_MOD_MODE - 0x20000000)
        ua.cmp_i(0, 0)
        ua.bcc16("eq", "flh_ret")
        ua.movs(1, 1)
        ua.strb_i(1, 2, RAM_FLASHING - 0x20000000)
        ua.movs(1, 0)
        ua.strh_i(1, 2, RAM_INTER_CNT - 0x20000000)
        ua.strh_i(1, 2, RAM_HEAD_STATE + 0x22 - 0x20000000)
        ua.bl(FN_MTASK)
        ua.label("flh_ret")
        ua.pop([4], pc=True)

        ua.label("end_flash_hook")
        ua.strb_i(4, 0, 0)
        ua.mov32(2, 0x20000000)
        ua.ldrb_i(0, 2, RAM_LED_MODE - 0x20000000)
        ua.cmp_i(0, 2)
        ua.bcc16("ne", "ef_done")
        ua.strh_i(4, 2, RAM_INTER_CNT - 0x20000000)
        ua.bl(FN_LED_HW_OFF)
        ua.mov32(2, 0x20000000)
        ua.strh_i(4, 2, RAM_HEAD6_LED - 0x20000000)
        ua.label("ef_done")
        ua.pop([4], pc=True)

    # 远程触发的普通闪光分支没有本机入口的零脉宽检查。原延时例程先做
    # --count，再判断是否退出，故须在打开输出前丢弃无效命令。HSS 走独立分支。
    ua.label("rf_nonzero_pulse")
    ua.cmp_i(0, 0x0A)
    ua.bcc16("ne", "rf_skip_pulse")
    ua.ldrh_i(0, 1)
    ua.cmp_i(0, 0)
    ua.bcc("ne", 0x08019A88)
    ua.label("rf_skip_pulse")
    ua.b(0x08019BB4)

    _emit_ua_strings()
    upper_bytes, ulabels = ua.build()
    meta["labels_upper"] = ulabels
    patches.append((EXTRA_CAVE_ADDR, upper_bytes, "上代码洞 0x%08X 写入 (%d B)" % (EXTRA_CAVE_ADDR, len(upper_bytes))))

    patches.append((0x08019A7A, _t_b_w(0x08019A7A, ulabels["rf_nonzero_pulse"]) + _t_nop_pad(2),
                    "远程普通闪光跳过零脉宽，避免延时计数回绕"))

    # 2E. 去重代码洞 #1：lv_color_make 8x48B (0x08028984..0x08028B04, 384 B)
    #     存放：LVGL 1-bpp 真实中文「抗重放」后备字库 (232 B) + 1/1024 动态缩字助手 + CC2500 即时同步 poll
    ca = _ThumbAsm(COLOR_DUP_CAVE_ADDR, COLOR_DUP_CAVE_END)
    if anti_replay:
        fb_blob = _build_lvgl_fallback_font(
            COLOR_DUP_CAVE_ADDR, FN_LV_GET_GLYPH_DSC_FMT, FN_LV_GET_BITMAP_FMT, 23, 4
        )
        ca.label("ar_fallback_font")
        ca.raw(fb_blob)
        ca.align(4)
        patches.append((
            0x08049A04,
            struct.pack("<I", COLOR_DUP_CAVE_ADDR),
            "FONT_MENU_23.fallback -> 0x%08X（1-bpp 真实中文「抗重放」后备字库，零豆腐块）" % COLOR_DUP_CAVE_ADDR,
        ))

    # CC2500 周期同步轮询（支持 ID 变更 + 0/1/2 模式切换即时重载 SYNC / PKTLEN / PKTCTRL0 / 频偏 / SFRX / SRX）
    ca.label("sync_poll_hook")
    ca.push([4, 5, 6], lr=True)
    ca.mov32(0, 0x20000000)
    ca.ldrb_i(5, 0, RAM_RF_ID - 0x20000000)
    ca.and_i(5, 5, 0x7F)
    ca.ldr_lit(3, SETTINGS_ADDR)
    ca.ldrb_i(6, 3, MODE_OFFSET)
    ca.mov_r(2, 5)
    ca.cmp_i(6, MODE_THRESHOLD)
    ca.bcc16("lo", "sp_cmp")
    ca.orr_i(2, 2, 0x80)
    ca.label("sp_cmp")
    ca.ldrb_i(0, 4, 6)
    ca.cmp_r(0, 2)
    ca.bcc16("ne", "sp_do")
    if anti_replay:
        ca.ldr_lit(3, RAM_EXT_BASE)
        ca.ldrb_i(0, 3, 0x3D)           # RAM_AR_MODE_SYNCED
        ca.cmp_r(0, 6)
        ca.bcc16("ne", "sp_do")
    ca.cmp_i(1, 0)
    ca.bcc16("ne", "sp_ret")
    ca.label("sp_do")
    ca.strb_i(2, 4, 6)
    if anti_replay:
        ca.ldr_lit(3, RAM_EXT_BASE)
        ca.strb_i(6, 3, 0x3D)           # 记录已同步模式 (0/1/2)
    ca.mov_r(0, 5)
    ca.bl(SYNC_FUNC)
    if anti_replay:
        ca.movs(0, 0x06)                # PKTLEN (hook 自动在 mode==2 升至 12，否则恢复 4)
        ca.movs(1, 4)
        ca.bl(HELPER_REG_WRITE)
        ca.movs(0, 0x08)                # PKTCTRL0 (hook 自动在 mode==2 置 bit6 WHITE_DATA=1，否则 0)
        ca.movs(1, 0)
        ca.bl(HELPER_REG_WRITE)
        ca.mov32(0, 0x20000000)
        ca.ldrb_i(0, 0, RAM_RF_CH - 0x20000000)
        ca.bl(FN_CC2500_SET_CH)         # 自动施加或撤除密钥频偏 + 校准 SCAL
        ca.movs(0, 0x3A)                # SFRX
        ca.bl(HELPER_STROBE)
        ca.movs(0, 0x34)                # SRX
        ca.bl(HELPER_STROBE)
    ca.label("sp_ret")
    ca.pop([4, 5, 6], pc=True)

    if unlock_1024:
        ca.label("fmt_set_denom_27")
        ca.push([1, 2, 3], lr=True)
        ca.ldr_lit(1, FONT_DENOM_27W)
        ca.b16("fsd_apply")

        ca.label("fmt_set_denom_60")
        ca.push([1, 2, 3], lr=True)
        ca.ldr_lit(1, FONT_DENOM_60)
        ca.label("fsd_apply")
        ca.mov_r(0, 9)
        ca.ldr_r(0, 0)
        ca.movs(2, 0)
        ca.bl(FN_LV_SET_FONT)
        ca.mov_r(0, 9)
        ca.ldr_r(0, 0)
        ca.pop([1, 2, 3], pc=True)

    cdup_bytes, clabels = ca.build()
    meta["labels_cdup"] = clabels
    for c_va in COLOR_DUP_CALLERS:
        patches.append((
            c_va, _t_b_w(c_va, COLOR_KEEP_ADDR, link=True),
            "重定向 lv_color_make 副本调用 0x%08X -> 0x%08X" % (c_va, COLOR_KEEP_ADDR),
        ))
    patches.append((
        COLOR_DUP_CAVE_ADDR, cdup_bytes,
        "lv_color_make 去重洞写入后备字库/即时同步/缩字助手 (%d B)" % len(cdup_bytes),
    ))

    # 2F. 去重代码洞 #2/#3/#4/#5：lv_area_copy (196 B) + lv_area_get_height (108 B) + lv_area_get_width (144 B) + lv_color_mix (208 B)
    alabels: dict[str, int] = {}
    hlabels: dict[str, int] = {}
    wlabels: dict[str, int] = {}
    xlabels: dict[str, int] = {}

    # AREA_DUP_CAVE (0x080275FC..0x080276C0, 196 B):
    #   SPECK-64/128 (88 B) + K128 (16 B) + rx_pow_hook / scale_igbt_hook / prop_lut_r0/r1
    aa = _ThumbAsm(AREA_DUP_CAVE_ADDR, AREA_DUP_CAVE_END)
    if anti_replay:
        k128 = antireplay.derive_master_key_128(key)
        aa.label("ar_speck64_128")
        aa.raw(antireplay.emit_speck64_128_thumb1())
        aa.align(4)
        aa.label("ar_k128")
        aa.raw(struct.pack("<4I", *k128))
    if overdrive_11:
        aa.label("scale_igbt_hook")
        aa.push([1], lr=True)
        aa.bl(ulabels["is_od11_active"])
        aa.pop([1], lr=True)
        aa.movw(2, 0x157C)
        aa.cmp_i(0, 0)
        aa.bcc16("eq", "scale_cmp")
        aa.movw(2, 0x2EE0 if is_od13 else 0x2328)
        aa.label("scale_cmp")
        aa.mov_r(0, 2)
        aa.cmp_r(1, 0)
        aa.bcc16("hs", "scale_ret")
        aa.uxth(0, 1)
        aa.label("scale_ret")
        aa.bx_lr()
    if unlock_1024:
        # Multi 的 B 指令直接跳到 0x08014D56 / 0x08014E42，因此只替换前 6 B。
        # M 和 Multi 共用的后半段必须保留，不能用 NOP 填掉。
        aa.label("bounded_prop_r1")
        aa.push([0], lr=True)
        aa.bl("bounded_prop_r0")
        aa.mov_r(1, 0)
        aa.pop([0], pc=True)
        aa.label("bounded_prop_r0")
        aa.mov_r(0, 10)
        aa.cmp_i(0, 90)
        aa.bcc16("ls", "bounded_prop_load")
        aa.movs(0, 90)
        aa.label("bounded_prop_load")
        aa.ldr_lit(1, PROP_LUT_ADDR)
        aa.ldrb_idx(0, 1, 0)
        aa.bx_lr()

        # 保留原版高速同步和特殊灯头分支。色温表只有 91 项。
        aa.label("m_limit")
        aa.movs(5, 80)
        aa.ldr_lit(4, SETTINGS_ADDR)
        aa.ldrb_i(4, 4, 1)
        aa.cmp_i(4, 1)
        aa.bcc16("eq", "color_limit")
        aa.movs(4, max_pwr)
        aa.bx_lr()
        aa.label("color_limit")
        aa.movs(4, 90)
        aa.bx_lr()
    area_bytes, alabels = aa.build()
    if area_bytes:
        meta["labels_area"] = alabels
        for a_va, is_bl in AREA_DUP_CALLERS:
            patches.append((
                a_va, _t_b_w(a_va, AREA_KEEP_ADDR, link=is_bl),
                "重定向 lv_area_copy 副本调用 0x%08X -> 0x%08X" % (a_va, AREA_KEEP_ADDR),
            ))
        patches.append((
            AREA_DUP_CAVE_ADDR, area_bytes,
            "lv_area_copy 去重洞写入 SPECK-64/128 + K128 + OD11/PROP 助手 (%d B)" % len(area_bytes),
        ))

    if anti_replay:
        freq_delta = antireplay.derive_cc2500_freq_delta(key)

        # AREA_H_DUP_CAVE (0x080276CC..0x08027738, 108 B):
        #   信道频偏 hook + write_reg 拦截 (PKTLEN=12 & WHITE_DATA=1)
        ha = _ThumbAsm(AREA_H_DUP_CAVE_ADDR, AREA_H_DUP_CAVE_END)
        ha.label("ar_set_channel_hook")
        ha.push([4], lr=True)
        ha.cmp_i(0, 0x20)
        ha.bcc16("ne", "asc_tbl")
        ha.ldr_lit(4, 0x005F4EC4)
        ha.b16("asc_chk_ar")
        ha.label("asc_tbl")
        ha.cmp_i(0, 0x1F)
        ha.bcc16("ls", "asc_ok")
        ha.movs(0, 0x1F)
        ha.label("asc_ok")
        ha.ldr_lit(1, 0x0804027E)
        ha.ldrb_idx(4, 1, 0)
        ha.lsls_i(4, 4, 8)
        ha.adds_i(1, 0x20)
        ha.ldrb_idx(2, 1, 0)
        ha.orrs_r(4, 2)
        ha.lsls_i(4, 4, 8)
        ha.adds_i(1, 0x20)
        ha.ldrb_idx(2, 1, 0)
        ha.orrs_r(4, 2)
        ha.label("asc_chk_ar")
        ha.ldr_lit(1, SETTINGS_ADDR)
        ha.ldrb_i(1, 1, MODE_OFFSET)
        ha.cmp_i(1, 2)
        ha.bcc16("ne", "asc_wr")
        ha.ldr_lit(2, freq_delta & 0xFFFFFFFF)
        ha.adds_r(4, 4, 2)
        ha.label("asc_wr")
        ha.ubfx(1, 4, 16, 8)
        ha.movs(0, 0x0D)
        ha.bl(HELPER_REG_WRITE)
        ha.ubfx(1, 4, 8, 8)
        ha.movs(0, 0x0E)
        ha.bl(HELPER_REG_WRITE)
        ha.uxtb(1, 4)
        ha.movs(0, 0x0F)
        ha.bl(HELPER_REG_WRITE)
        ha.b(0x080191F4)

        area_h_bytes, hlabels = ha.build()
        meta["labels_area_h"] = hlabels
        for ah_va, is_bl in AREA_H_DUP_CALLERS:
            patches.append((
                ah_va, _t_b_w(ah_va, AREA_H_KEEP_ADDR, link=is_bl),
                "重定向 lv_area_get_height 副本调用 0x%08X -> 0x%08X" % (ah_va, AREA_H_KEEP_ADDR),
            ))
        for p_va in AREA_H_DUP_PTRS:
            patches.append((
                p_va, struct.pack("<I", AREA_H_KEEP_ADDR | 1),
                "重定向 lv_area_get_height 函数指针 0x%08X -> 0x%08X" % (p_va, AREA_H_KEEP_ADDR | 1),
            ))
        patches.append((
            AREA_H_DUP_CAVE_ADDR, area_h_bytes,
            "lv_area_get_height 去重洞写入信道频偏 (%d B)" % len(area_h_bytes),
        ))

        # MIX_DUP_CAVE (0x08028B38..0x08028C08, 208 B):
        #   CC2500 12B 安全帧验签/解密/4机位窗口/双帧重同步/ATK 告警
        xa = _ThumbAsm(MIX_DUP_CAVE_ADDR, MIX_DUP_CAVE_END)

        xa.label("ar_rx_verify_hook")
        xa.ldr_lit(3, SETTINGS_ADDR)
        xa.ldrb_i(3, 3, MODE_OFFSET)
        xa.cmp_i(3, 2)
        xa.bcc("ne", FN_CC2500_READ_RX) # 非抗重放模式直接透传原版 4B 读 FIFO
        xa.push([4, 5, 6, 7], lr=True)
        xa.sub_sp(16)                   # [sp+0]=x, [sp+4]=y, [sp+8]=x1, [sp+12]=ks_lo
        xa.mov_r(4, 0)                  # r4 = 0x20000155 (目标 4B 缓冲)
        xa.ldr_lit(5, RAM_EXT_BASE)
        xa.mov_r(0, 5)
        xa.adds_i(0, 0x30)              # RAM_AR_RXBUF (12B)
        xa.movs(1, antireplay.SECURE_PKTLEN)
        xa.bl(FN_CC2500_READ_RX)
        # x1 = ROR32(u32[rx+4], 24) = (ctr24 << 8) | meta
        xa.ldr_i(6, 5, 0x34)
        xa.ror_i(2, 6, 24)
        xa.str_sp(2, 0)
        xa.str_sp(2, 8)
        # y1 = ((ch + 1) << 24) | (rf_id << 16) | 0xA55A
        xa.mov32(3, 0x20000000)
        xa.ldrb_i(0, 3, RAM_RF_CH - 0x20000000)
        xa.adds_i(0, 1)
        xa.ldrb_i(1, 3, RAM_RF_ID - 0x20000000)
        xa.lsls_i(0, 0, 24)
        xa.orr_lsl(0, 0, 1, 16)
        xa.movw(1, 0xA55A)
        xa.orrs_r(0, 1)
        xa.str_sp(0, 4)
        # Block 1: SPECK-64/128(x1, y1, K128) -> (ks_hi, ks_lo)
        xa.mov_r(0, 13)                 # sp
        xa.ldr_lit(1, alabels["ar_k128"])
        xa.bl(alabels["ar_speck64_128"])
        xa.ldr_sp(0, 0)                 # ks_hi
        xa.ldr_sp(1, 4)                 # ks_lo
        xa.str_sp(1, 12)                # save ks_lo
        xa.ldr_i(7, 5, 0x30)            # r7 = c_word = u32[rx+0]
        xa.eors_r(0, 7)                 # x2 = ks_hi ^ c_word
        xa.ldr_sp(2, 8)                 # x1
        xa.eors_r(1, 2)                 # y2 = ks_lo ^ x1
        xa.str_sp(0, 0)
        xa.str_sp(1, 4)
        # Block 2: SPECK-64/128(x2, y2, K128) -> (tag_hi, tag_lo)
        xa.mov_r(0, 13)
        xa.ldr_lit(1, alabels["ar_k128"])
        xa.bl(alabels["ar_speck64_128"])
        xa.ldr_sp(0, 0)
        xa.ldr_sp(1, 4)
        xa.eors_r(0, 1)                 # want_tag = tag_hi ^ tag_lo
        xa.ldr_i(1, 5, 0x38)            # rx_tag = u32[rx+8]
        xa.cmp_r(0, 1)
        xa.bcc16("ne", "ar_atk_drop")
        # 4 机位滑动窗 (W=4096) + 顶格防永锁 + KeeLoq 双帧重同步
        xa.ubfx(0, 6, 0, 24)            # r0 = ctr24
        xa.lsrs_i(3, 0, 8)
        xa.adds_i(3, 1)
        xa.lsrs_i(3, 3, 16)
        xa.bcc16("ne", "ar_atk_drop")   # rx_ctr >= 0xFFFF00 -> 顶格防永锁拦截!
        xa.ubfx(1, 6, 24, 2)            # r1 = tx_id (0..3)
        xa.lsls_i(1, 1, 2)              # slot byte offset (0,4,8,12)
        xa.mov_r(2, 5)
        xa.adds_i(2, 0x10)              # &last_ctr[0]
        xa.ldr_idx(3, 2, 1)             # prev = last_ctr[slot]
        xa.cmp_r(0, 3)
        xa.bcc16("ls", "ar_atk_drop")   # ctr <= prev -> 重放攻击 -> ATK!
        xa.subs_r(6, 0, 3)              # diff = ctr - prev (>= 1)
        xa.subs_i(6, 1)                 # diff - 1 <= 4095 <=> (diff-1)>>12 == 0
        xa.lsrs_i(6, 6, 12)
        xa.bcc16("eq", "ar_accept")
        # 超出 4096 窗口：KeeLoq 双帧重同步
        xa.mov_r(3, 5)
        xa.adds_i(3, 0x20)              # &cand_ctr[0]
        xa.ldr_idx(6, 3, 1)             # cand = cand_ctr[slot]
        xa.cmp_i(6, 0)
        xa.bcc16("eq", "ar_arm")
        xa.adds_i(6, 1)
        xa.cmp_r(0, 6)
        xa.bcc16("eq", "ar_accept")
        xa.label("ar_arm")
        xa.str_idx(0, 3, 1)             # cand_ctr[slot] = ctr（第 1 帧挂起不闪光且不误报 ATK）
        xa.b16("ar_drop_silent")
        xa.label("ar_accept")
        xa.str_idx(0, 2, 1)             # last_ctr[slot] = ctr
        xa.mov_r(3, 5)
        xa.adds_i(3, 0x20)
        xa.movs(0, 0)
        xa.str_idx(0, 3, 1)             # cand_ctr[slot] = 0
        xa.ldr_sp(1, 12)                # ks_lo
        xa.eors_r(7, 1)                 # payload4 = c_word ^ ks_lo
        xa.str_i(7, 4, 0)               # 写回解密后的 4B 原版载荷至 0x20000155
        xa.b16("ar_done")
        xa.label("ar_atk_drop")
        xa.movs(0, 1)
        xa.strb_i(0, 5, 0x3C)           # 置 RAM_ATK_ALARM = 1 -> 主屏红字 ATK 告警
        xa.label("ar_drop_silent")
        xa.movs(0, 0)
        xa.str_i(0, 4, 0)               # 清零 0x20000155 -> 上层丢弃并清 FIFO
        xa.label("ar_done")
        xa.add_sp(16)
        xa.pop([4, 5, 6, 7], pc=True)

        mix_bytes, xlabels = xa.build()
        meta["labels_mix"] = xlabels
        for m_va in MIX_DUP_CALLERS:
            patches.append((
                m_va, _t_b_w(m_va, MIX_KEEP_ADDR, link=True),
                "重定向 lv_color_mix 副本调用 0x%08X -> 0x%08X" % (m_va, MIX_KEEP_ADDR),
            ))
        patches.append((
            MIX_DUP_CAVE_ADDR, mix_bytes,
            "lv_color_mix 去重洞写入 12B 抗重放验签 (%d B)" % len(mix_bytes),
        ))

    # AREA_W_DUP_CAVE (0x08027760..0x080277F0, 144 B):
    #   CC2500 write_reg 拦截 + 0x1A 盲闪门控 + rx_pow_hook
    wa = _ThumbAsm(AREA_W_DUP_CAVE_ADDR, AREA_W_DUP_CAVE_END)
    if anti_replay:
        wa.label("ar_write_reg_hook")
        wa.ldr_lit(3, SETTINGS_ADDR)
        wa.ldrb_i(3, 3, MODE_OFFSET)
        wa.cmp_i(3, 2)
        wa.bcc16("ne", "awr_orig")
        wa.cmp_i(0, 0x06)               # PKTLEN -> 12
        wa.bcc16("ne", "awr_chk8")
        wa.movs(1, antireplay.SECURE_PKTLEN)
        wa.b16("awr_orig")
        wa.label("awr_chk8")
        wa.cmp_i(0, 0x08)               # PKTCTRL0 |= 0x40 (WHITE_DATA=1)
        wa.bcc16("ne", "awr_orig")
        wa.orr_i(1, 1, antireplay.CC2500_WHITE_DATA_BIT)
        wa.label("awr_orig")
        wa.push([0, 1, 4], lr=True)
        wa.movs(2, 1)
        wa.b(0x08024EB8)

        wa.label("ar_check_1a_gate")
        wa.ldrb_i(0, 7, 0)
        wa.cmp_i(0, 0x1A)
        wa.bcc("ne", 0x08017498)
        wa.ldr_lit(3, SETTINGS_ADDR)
        wa.ldrb_i(3, 3, MODE_OFFSET)
        wa.cmp_i(3, 2)
        wa.bcc("ne", 0x080174B8)
        wa.b(0x08017498)
    if overdrive_11:
        wa.label("rx_pow_hook")
        _emit_clr_od11(wa, 1, 3)
        wa.rsb_i(0, 0, 0x64)
        wa.b(0x0800EBCE)
    if unlock_1024:
        # 0x08019924: 从 1/1024(27px 字库，缺 T/L) 切回 TTL 模式时恢复原版 60px 字库再尾调 0x0802EB8E
        wa.label("fmt_ttl_restore_font")
        wa.push([0, 1, 2, 3], lr=True)
        wa.ldr_lit(1, FONT_DENOM_60)
        wa.movs(2, 0)
        wa.bl(FN_LV_SET_FONT)
        wa.pop([0, 1, 2, 3], lr=True)
        wa.b(0x0802EB8E)
    if unlock_8192:
        _emit_negative_decimal(wa)
    if unlock_1024:
        # 刚从低功率切到色温模式时，旧功率可能还没经过 clamp_power。
        wa.label("color_index")
        wa.movs(0, 90)
        wa.subs_r(0, 0, 7)
        wa.bcc16("hs", "color_index_done")
        wa.movs(0, 0)
        wa.label("color_index_done")
        wa.bx_lr()
    area_w_bytes, wlabels = wa.build()
    if area_w_bytes:
        meta["labels_area_w"] = wlabels
        for aw_va, is_bl in AREA_W_DUP_CALLERS:
            patches.append((
                aw_va, _t_b_w(aw_va, AREA_W_KEEP_ADDR, link=is_bl),
                "重定向 lv_area_get_width 副本调用 0x%08X -> 0x%08X" % (aw_va, AREA_W_KEEP_ADDR),
            ))
        for p_va in AREA_W_DUP_PTRS:
            patches.append((
                p_va, struct.pack("<I", AREA_W_KEEP_ADDR | 1),
                "重定向 lv_area_get_width 函数指针 0x%08X -> 0x%08X" % (p_va, AREA_W_KEEP_ADDR | 1),
            ))
        patches.append((
            AREA_W_DUP_CAVE_ADDR, area_w_bytes,
            "lv_area_get_width 去重洞写入寄存器拦截/0x1A门控/RX清理 (%d B)" % len(area_w_bytes),
        ))

    # 3. 释放 M91 代码洞（0x080402DE..0x080405B5，728 B）：
    #    原版 M91[0..90] 与 TTL101[10..100] 全部 4×91=364 项逐字节完全一致，因此无论 unlock_1024 开/关均可安全复用！
    m_base_tbl = TTL101_TABLE_ADDR if unlock_1024 else TTL101_M91_ADDR
    for va_lit, tbl in ((0x0800FF38, m_base_tbl), (0x08010064, m_base_tbl), (0x080100D4, TTL101_M91_ADDR)):
        patches.append((va_lit, struct.pack("<I", tbl), "M91 引用改指 TTL101 (0x%08X)" % tbl))
    patches.extend([
        (0x0800FEE6, bytes.fromhex("b2f8ca20"), "get_t01 bank1 stride 0xB6 -> 0xCA"),
        (0x0800FEFC, bytes.fromhex("b2f89421"), "get_t01 bank2 stride 0x16C -> 0x194"),
        (0x0800FF02, bytes.fromhex("b2f85e22"), "get_t01 bank3 stride 0x222 -> 0x25E"),
        (0x08010034, bytes.fromhex("b2f8ca00"), "get_manual_pulse bank1 stride 0xB6 -> 0xCA"),
        (0x0801003E, bytes.fromhex("b2f89401"), "get_manual_pulse bank2 stride 0x16C -> 0x194"),
        (0x08010044, bytes.fromhex("b2f85e02"), "get_manual_pulse bank3 stride 0x222 -> 0x25E"),
        (0x080100AC, bytes.fromhex("b0f8ca00"), "get_multi_pulse bank1 stride 0xB6 -> 0xCA"),
        (0x080100BA, bytes.fromhex("b0f89401"), "get_multi_pulse bank2 stride 0x16C -> 0x194"),
        (0x080100C0, bytes.fromhex("b0f85e02"), "get_multi_pulse bank3 stride 0x222 -> 0x25E"),
    ])

    if unlock_8192:
        extra_bytes, extra_labels = _emit_extra_power_helpers(clabels, wlabels)
        meta["labels_extra"] = extra_labels
        patches.extend([
            (STYLE_DUP_ENTRY, _t_b_w(STYLE_DUP_ENTRY, STYLE_KEEP_ADDR), "LVGL 样式查询复用等价实现"),
            (STYLE_DUP_ADDR, extra_bytes, "1/2048..1/8192 实验档脉宽、t0.1 和分数显示"),
        ])
    ma = _ThumbAsm(M91_CAVE_ADDR, M91_CAVE_END)

    # 3A. EEPROM 持久化 + 默认值清零 + OFF 恢复大字库 + RF 0xA9 远程功率
    ma.label("eeprom_pack_hook")
    ma.ldr_lit(1, 0x2000010D)
    ma.ldrb_i(1, 1, 0)
    ma.strb_i(1, 0, 0x1F)
    ma.ldr_lit(1, SETTINGS_ADDR)
    ma.ldrb_i(1, 1, MODE_OFFSET)
    ma.strb_i(1, 0, 0x20)               # 64 B EEPROM 块空闲字节 +0x20（保存 0/1/2）
    ma.bx_lr()

    ma.label("eeprom_unpack_hook")
    ma.ldrb_i(6, 0, 0x20)
    ma.cmp_i(6, max_key_mode)
    ma.bcc16("ls", "eu_ok")
    ma.movs(6, 0)                       # 擦除态 0xFF 默认复位为 KEY=OFF
    ma.label("eu_ok")
    ma.strb_i(6, 1, MODE_OFFSET)
    ma.ldrb_i(0, 0, 0x1F)
    ma.ldr_lit(1, 0x2000010D)
    ma.strb_i(0, 1, 0)
    ma.bx_lr()

    ma.label("defaults_clr")
    ma.mov32(1, 0x20000000)
    ma.strb_i(0, 1, 0x74)               # r0==0
    if overdrive_11:
        ma.strb_i(0, 1, 0x75)           # OD11_FLAG (0x20000075) = 0
    ma.ldr_lit(1, SETTINGS_ADDR)
    ma.strb_i(0, 1, MODE_OFFSET)        # 恢复出厂复位 KEY = OFF
    if anti_replay:
        ma.ldr_lit(1, RAM_EXT_BASE)
        ma.strb_i(0, 1, 0x3C)           # 清除 ATK 告警
        ma.strb_i(0, 1, 0x3D)           # 复位同步缓存
    ma.ldr_lit(1, 0x2000010D)
    ma.bx_lr()

    if unlock_1024:
        ma.label("fmt_off_restore_font")
        ma.push([0, 1, 2, 3], lr=True)
        ma.ldr_lit(1, FONT_DENOM_60)
        ma.movs(2, 0)
        ma.bl(FN_LV_SET_FONT)
        ma.pop([0, 1, 2, 3], lr=True)
        ma.b(FN_LV_LABEL_FMT)

    if unlock_1024 or overdrive_11:
        # 2.4G RF 0xA9 远程功率处理（0x08016C02 & 0x08017C8C）：支持 0x64..0x00 与 0xFE (1.1/1)
        ma.label("rf_rx_m_pwr_hook")
        if overdrive_11:
            ma.mov32(3, 0x20000000)
            ma.cmp_i(2, 0xFE)
            ma.bcc16("ne", "rf_norm")
            ma.movs(1, 0)
            ma.strb_i(1, 0, 0)          # M_power = 0 (1/1)
            ma.movs(1, 1)
            ma.strb_i(1, 3, OD11_FLAG_ADDR - 0x20000000)  # OD11 = 1（随后 clamp_power 校验）
            ma.bx_lr()
            ma.label("rf_norm")
            ma.movs(1, 0)
            ma.strb_i(1, 3, OD11_FLAG_ADDR - 0x20000000)  # 正常功率/OFF 清除 OD11
        ma.strb_i(2, 0, 0)
        ma.cmp_i(2, max_pwr)
        ma.bcc16("ls", "rf_done")
        ma.cmp_i(2, 0xFF)
        ma.bcc16("eq", "rf_done")
        ma.movs(1, max_pwr)
        ma.strb_i(1, 0, 0)
        ma.label("rf_done")
        ma.bx_lr()

    def _emit_dec_inc(a: _ThumbAsm, can_od_lbl: int) -> None:
        # 紧贴包装原版 Dec (0x0800DC20 -> 0x0800DC26, 保留 r1=max_pwr, r4=0x20000004)
        a.label("dec_hook")
        a.mov32(3, 0x20000000)
        a.ldrb_i(2, 3, OD11_FLAG_ADDR - 0x20000000)
        a.movs(0, 0)
        a.strb_i(0, 3, OD11_FLAG_ADDR - 0x20000000)
        a.ldrb_i(0, 4, 0x0C)
        a.cmp_i(0, 0xFF)
        a.bcc("eq", 0x0800DC36)
        a.cmp_i(0, 0)
        a.bcc("ne", 0x0800DC26)
        a.cmp_i(2, 0)
        a.bcc("eq", 0x0800DC26)
        a.b(0x0800DC38)

        # 紧贴包装原版 Inc (0x08012B00 -> 0x08012B06, 保留 r3=max_pwr, r4=0, r5=0x20000004)
        a.label("inc_hook")
        a.ldrb_i(0, 5, 0x0C)
        a.cmp_i(0, 0)
        a.bcc16("ne", "inc_not0")
        a.bl(can_od_lbl)
        a.mov32(1, 0x20000000)
        a.strb_i(0, 1, OD11_FLAG_ADDR - 0x20000000)
        a.b(0x08012B2C)
        a.label("inc_not0")
        a.mov32(1, 0x20000000)
        a.movs(2, 0)
        a.strb_i(2, 1, OD11_FLAG_ADDR - 0x20000000)
        a.cmp_i(0, 0xFF)
        a.bcc("eq", 0x08012B12)
        a.b(0x08012B06)

    if overdrive_11:
        _emit_dec_inc(ma, ulabels["can_od11"])

    if unlock_1024:
        # 3B. 完整 1/1024 + 可选 OD11（使用 ldr_lit 紧凑编码）
        s11_addr = ulabels.get("s_one_dot_one", 0)
        active_od_addr = ulabels.get("is_od11_active")

        if overdrive_11:
            assert active_od_addr is not None
            ma.label("manual_pulse_entry")
            ma.push([4], lr=True)
            ma.bl("mp_inner")
            ma.mov_r(4, 0)
            ma.bl(active_od_addr)
            ma.cmp_i(0, 0)
            ma.mov_r(0, 4)
            ma.bcc16("eq", "mp_ret")
            ma.lsls_i(0, 0, 3)
            ma.movs(1, 4 if is_od13 else 5)
            ma.udiv(0, 0, 1)
            ma.uxth(0, 0)
            ma.label("mp_ret")
            ma.pop([4], pc=True)
            ma.label("mp_inner")
        else:
            ma.label("manual_pulse_entry")

        ma.push([4], lr=True)
        ma.mov32(3, 0x20000000)
        ma.ldrb_i(0, 3, 0x10)
        ma.movs(1, 0)
        ma.cmp_i(0, 0x5A)
        ma.bcc16("hs", "mp_c_ok")
        ma.rsb_i(1, 0, 0x5A)
        if not unlock_8192:  # 0 <= r0 < 90，此处无需再次截断
            ma.uxtb(1, 1)
        ma.label("mp_c_ok")
        ma.strb_i(1, 3, 0x3A)
        ma.cmp_i(0, 0x64)
        ma.bcc("ls", 0x0800FFD4)
        if unlock_8192:
            ma.bl(extra_labels["micro_pulse"])
            ma.pop([4], pc=True)
        else:
            ma.movs(0, 0)
            ma.pop([4], pc=True)

        ma.label("t01_entry")
        if overdrive_11:
            assert active_od_addr is not None
            ma.cmp_i(0, 0)
            ma.bcc16("ne", "t01_chk_1024")
            ma.push([0], lr=True)
            ma.bl(active_od_addr)
            ma.mov_r(1, 0)
            ma.pop([0], lr=True)
            ma.cmp_i(1, 0)
            ma.bcc("eq", "t01_orig")
            ma.push([], lr=True)
            ma.bl("t01_call_orig0")
            ma.cmp_i(0, 0)
            ma.bcc16("eq", "t01_od11_ret")
            ma.movs(1, 4 if is_od13 else 5)
            ma.muls(0, 1)
            ma.movs(1, 8)
            ma.udiv(0, 0, 1)
            ma.uxth(0, 0)
            ma.label("t01_od11_ret")
            ma.pop([], pc=True)
            ma.label("t01_call_orig0")
            ma.push([4, 5], lr=True)
            ma.movs(2, 0)
            ma.movs(0, 0)
            ma.b(0x0800FE4A)

        ma.label("t01_chk_1024")
        ma.cmp_i(0, 0xFF)
        ma.bcc16("eq", "t01_orig")
        ma.cmp_i(0, 0x5A)
        ma.bcc16("ls", "t01_orig")
        if unlock_8192:
            ma.cmp_i(0, 100)
            ma.bcc("hi", extra_labels["t01_extra"])
        ma.mov32(2, 0x20000000)
        ma.ldrb_i(3, 2, 0x04)
        ma.tst_i(3, 0x10)
        ma.bcc16("ne", "t01_ret0")
        ma.ldrb_i(1, 2, 0x152)
        ma.cmp_i(1, 0)
        ma.bcc16("ne", "t01_ret0")
        ma.movs(1, 0)
        ma.strb_i(1, 2, 0x3A)
        ma.and_i(1, 3, 0x13)
        ma.cmp_i(1, 1)
        ma.bcc16("ne", "t01_ttl")
        ma.ldr_lit(2, SETTINGS_ADDR)
        ma.ldrb_i(1, 2, 1)
        ma.cmp_i(1, 1)
        ma.bcc16("ne", "t01_ttl")
        ma.movs(0, 0x5A)
        ma.b16("t01_orig")

        ma.label("t01_ttl")
        ma.push([4, 5], lr=True)
        ma.mov_r(4, 0)
        ma.mov32(5, 0x20000000)
        ma.ldrb_i(3, 5, 0x95)
        ma.ldrb_i(2, 5, 0x93)
        ma.movs(1, 0)
        ma.cmp_i(4, 0x64)
        ma.bcc16("hs", "t01_iok")
        ma.rsb_i(1, 4, 0x64)
        ma.uxtb(1, 1)
        ma.label("t01_iok")
        ma.ldr_lit(0, TTL101_TABLE_ADDR)
        ma.cmp_i(2, 2)
        ma.bcc16("eq", "t01_b1")
        ma.cmp_i(2, 3)
        ma.bcc16("eq", "t01_b1")
        ma.cmp_i(2, 4)
        ma.bcc16("eq", "t01_b23")
        ma.b16("t01_rd")
        ma.label("t01_b1")
        ma.adds_i(0, 0xCA)
        ma.b16("t01_rd")
        ma.label("t01_b23")
        ma.cmp_i(3, 0x44)
        ma.bcc16("eq", "t01_b3")
        ma.movw(4, 0x194)
        ma.b16("t01_add")
        ma.label("t01_b3")
        ma.movw(4, 0x25E)
        ma.label("t01_add")
        ma.adds_r(0, 0, 4)
        ma.label("t01_rd")
        ma.ldrh_idx2(1, 0, 1)
        ma.ldrb_i(0, 5, 0x04)
        ma.and_i(0, 0, 0x13)
        ma.cmp_i(0, 1)
        ma.bcc16("ne", "t01_1e6")
        ma.cmp_i(2, 1)
        ma.bcc16("ne", "t01_chk_b1")
        ma.ldr_lit(0, 23500 * 50)
        ma.b16("t01_div_ret")
        ma.label("t01_chk_b1")
        ma.cmp_i(2, 2)
        ma.bcc16("eq", "t01_do_b1")
        ma.cmp_i(2, 3)
        ma.bcc16("ne", "t01_1e6")
        ma.label("t01_do_b1")
        ma.ldr_lit(0, 16200 * 60)
        ma.label("t01_div_ret")
        ma.udiv(0, 0, 1)
        ma.b16("t01_1e6_ok")
        ma.label("t01_1e6")
        ma.ldr_lit(0, 1000000)
        ma.udiv(0, 0, 1)
        ma.cmp_i(0, 0xDC)
        ma.bcc16("hs", "t01_1e6_ok")
        ma.movs(0, 0xDC)
        ma.label("t01_1e6_ok")
        ma.uxth(0, 0)
        ma.pop([4, 5], pc=True)

        ma.label("t01_ret0")
        ma.movs(0, 0)
        ma.bx_lr()

        ma.label("t01_orig")
        ma.push([4, 5], lr=True)
        ma.mov_r(2, 0)
        ma.movs(0, 0)
        ma.cmp_i(2, 0xFF)
        ma.b(0x0800FE48)

        ma.label("fmt_power_hook")
        ma.ldrb_i(3, 4, 0)
        if overdrive_11:
            assert active_od_addr is not None
            ma.cmp_i(3, 0)
            ma.bcc16("ne", "fp_chk_1024")
            ma.bl(active_od_addr)
            ma.mov_r(1, 0)
            ma.movs(3, 0)
            ma.cmp_i(1, 0)
            ma.bcc("eq", "fp_orig")
            ma.ldr_lit(2, SETTINGS_ADDR)
            ma.ldrb_i(2, 2, 6)
            ma.cmp_i(2, 0)
            ma.bcc16("ne", "fp_od11_dec")
            ma.bl(clabels["fmt_set_denom_60"])
            ma.ldr_lit(1, STR_FMT_DEC)
            ma.adds_i(1, STR_FMT_INT - STR_FMT_DEC)
            ma.movs(2, 1)
            ma.bl(FN_LV_LABEL_FMT)
            ma.ldr_r(0, 7)
            ma.ldr_lit(1, s11_addr)
            ma.bl(FN_LV_LABEL_TEXT)
            ma.ldr_r(0, 6)
            ma.ldr_lit(1, STR_FMT_DEC)
            ma.adds_i(1, STR_SLASH - STR_FMT_DEC)
            ma.bl(FN_LV_LABEL_TEXT)
            ma.ldr_r(0, 5)
            ma.ldr_lit(1, STR_FMT_DEC)
            ma.adds_i(1, STR_FMT_EMPTY - STR_FMT_DEC)
            ma.bl(FN_LV_LABEL_TEXT)
            ma.b(0x080149CE)
            ma.label("fp_od11_dec")
            ma.bl(clabels["fmt_set_denom_60"])
            ma.ldr_lit(1, STR_FMT_DEC)
            ma.movs(2, 10)
            ma.movs(3, 3 if is_od13 else 1)
            ma.bl(FN_LV_LABEL_FMT)
            ma.b(0x08014A26)

        ma.label("fp_chk_1024")
        ma.cmp_i(3, 0x5A)
        ma.bcc16("ls", "fp_orig")
        ma.cmp_i(3, 0x64)
        if unlock_8192:
            ma.bcc("hi", extra_labels["fmt_extra"])
        else:
            ma.bcc16("hi", "fp_orig")
        ma.ldr_lit(2, SETTINGS_ADDR)
        ma.ldrb_i(2, 2, 6)
        ma.cmp_i(2, 0)
        ma.bcc16("ne", "fp_1024_dec")
        ma.bl(clabels["fmt_set_denom_27"])
        ma.ldr_lit(1, RAM_FMT_TMP)
        ma.movw(2, 1024)
        ma.strh_i(2, 1, 8)
        ma.rsb_i(2, 3, 0x64)
        ma.strb_i(2, 1, 1)
        ma.b(0x0801499C)
        ma.label("fp_1024_dec")
        ma.bl(clabels["fmt_set_denom_60"])
        ma.ldr_lit(1, RAM_FMT_TMP)
        ma.movw(12, 10)
        ma.b(0x08014958)

        ma.label("fp_orig")
        ma.bl(clabels["fmt_set_denom_60"])
        ma.movw(12, 10)
        ma.rsb_i(1, 3, 0x5A)
        ma.b(0x0801491E)

        patches.extend([
            (0x0800FE7C, bytes.fromhex("c2f16402"), "get_t01: rsb #0x5a -> #0x64"),
            (0x0800FE94, bytes.fromhex("128800bf"), "get_t01 bank0: ldrh r2,[r2]; nop"),
            (0x0800FFF4, bytes.fromhex("c2f16402"), "get_manual_pulse: rsb #0x5a -> #0x64"),
            (0x08010008, bytes.fromhex("108800bf"), "get_manual_pulse bank0: ldrh r0,[r2]; nop"),
            (0x0800D99A, bytes([max_pwr, 0x21]), "Dec/CCW 最低档"),
            (0x0800DC32, bytes([max_pwr, 0x28]), "Dec/CCW 限幅"),
            (0x0801284C, bytes([max_pwr, 0x23]), "Inc/CW 最低档"),
            (0x08012B28, bytes([max_pwr, 0x28]), "Inc/CW 限幅"),
            (0x0800EBD2, bytes.fromhex("6428"), "旧式 1/3 档 RX 解码保留 100 基准"),
            (0x08014904, bytes([max_pwr, 0x29]), "fmt_power 最低档"),
            # lv_obj_align_to(slash, denominator, OUT_LEFT_TOP, -2, 0).
            # The native -14 px center offset assumes a 60 px denominator.
            # Four digits use a 27 px face. Anchor to the top of either
            # face and leave a visible gap before the separate EV label.
            (0x080149E0, bytes.fromhex("002000906ff001031022"), "分数前缀随分母字号对齐"),
            (0x08014A08, bytes.fromhex("0823"), "功率补偿标签间距 8 px"),
        ])
        patches.extend([
            # 拨轮上限寄存器也被 Multi 复用。跳到原版 strb r0，写回原版 90。
            (0x0800DC48, bytes.fromhex("5a2002e0"), "Multi 递减下限保留 1/512"),
            (0x08012B40, bytes.fromhex("5a2002e0"), "Multi 递增回绕保留 1/512"),
            # 0xEBBA 的 r2 保留 90，只有 M 分支在 rsb 后改用 100。
            (0x0800EBCE, bytes.fromhex("6422"), "旧式 RX 分离 M 与 Multi 上限"),
            (0x080147E2, _t_b_w(0x080147E2, alabels["m_limit"], link=True),
             "按模式选择 M 最低档，保持独立的 HSS 和灯头限幅"),
            (0x08014804, bytes.fromhex("a042"), "clamp_power 比较 r0 与当前模式上限 r4"),
            (0x080177CE, bytes([90, 0x20, 0x0A, 0x78, max_pwr, 0x2A]),
             f"EEPROM 允许 M 至 {max_pwr}，非法 M / Multi 值回退 1/512"),
            (0x0800F4FC, _t_b_w(0x0800F4FC, wlabels["color_index"], link=True) + _t_nop_pad(2),
             "色温表索引限制在原版 0..90"),
            (0x08014D50, _t_b_w(0x08014D50, alabels["bounded_prop_r0"], link=True) + _t_nop_pad(2),
             "M 造型灯 PROP 限幅 r0，保留 Multi 共享尾部"),
            (0x08014E3C, _t_b_w(0x08014E3C, alabels["bounded_prop_r1"], link=True) + _t_nop_pad(2),
             "M 造型灯 PROP 限幅 r1，保留 Multi 共享尾部"),
        ])
        if unlock_8192:
            patches.extend([
                (0x08038498, b"1/8192\x00\x00", "主菜单分数下限 1/8192"),
                (0x0803843C, b"-3\x00\x00", "主菜单小数下限 -3"),
            ])
        else:
            patches.extend([
                (0x08038498, b"1/1024\x00\x00", "主菜单功率显示步进选项 1/512 -> 1/1024"),
                (0x0803843C, b"0.0\x00", "主菜单功率显示小数步进选项 1.0 -> 0.0"),
            ])
        if not overdrive_11:
            patches.append((0x0800EBCA, bytes.fromhex("c0f16400"), "RX rsb #0x64"))
    elif overdrive_11:
        # 仅 OD11（不解锁 1/1024）同样放在释放的 M91 洞
        s11_addr = ulabels["s_one_dot_one"]
        active_od_addr = ulabels["is_od11_active"]

        ma.label("manual_pulse_entry")
        ma.push([4], lr=True)
        ma.bl("mp_call_orig")
        ma.mov_r(4, 0)
        ma.bl(active_od_addr)
        ma.cmp_i(0, 0)
        ma.mov_r(0, 4)
        ma.bcc16("eq", "mp_lite_ret")
        ma.lsls_i(0, 0, 3)
        ma.movs(1, 4 if is_od13 else 5)
        ma.udiv(0, 0, 1)
        ma.uxth(0, 0)
        ma.label("mp_lite_ret")
        ma.pop([4], pc=True)
        ma.label("mp_call_orig")
        ma.push([4], lr=True)
        ma.ldr_lit(0, RAM_M_POWER)
        ma.b(0x0800FFC8)

        ma.label("t01_entry")
        ma.push([4, 5], lr=True)
        ma.mov_r(4, 0)
        ma.cmp_i(4, 0)
        ma.bcc16("ne", "t01_orig_go")
        ma.bl(active_od_addr)
        ma.cmp_i(0, 0)
        ma.bcc16("ne", "t01_od_go")
        ma.label("t01_orig_go")
        ma.mov_r(2, 4)
        ma.b(0x0800FE44)
        ma.label("t01_od_go")
        ma.bl("t01_call_orig0")
        ma.cmp_i(0, 0)
        ma.bcc16("eq", "t01_lite_ret")
        ma.movs(1, 4 if is_od13 else 5)
        ma.muls(0, 1)
        ma.movs(1, 8)
        ma.udiv(0, 0, 1)
        ma.uxth(0, 0)
        ma.label("t01_lite_ret")
        ma.pop([4, 5], pc=True)
        ma.label("t01_call_orig0")
        ma.push([4, 5], lr=True)
        ma.movs(2, 0)
        ma.b(0x0800FE44)

        ma.label("fmt_power_hook")
        ma.ldrb_i(3, 4, 0)
        ma.cmp_i(3, 0)
        ma.bcc16("ne", "fp_orig")
        ma.bl(active_od_addr)
        ma.mov_r(1, 0)
        ma.movs(3, 0)
        ma.cmp_i(1, 0)
        ma.bcc16("eq", "fp_orig")
        ma.ldr_lit(2, SETTINGS_ADDR)
        ma.ldrb_i(2, 2, 6)
        ma.mov_r(0, 9)
        ma.ldr_r(0, 0)
        ma.cmp_i(2, 0)
        ma.bcc16("ne", "fp_od11_dec")
        ma.ldr_lit(1, STR_FMT_DEC)
        ma.adds_i(1, STR_FMT_INT - STR_FMT_DEC)
        ma.movs(2, 1)
        ma.bl(FN_LV_LABEL_FMT)
        ma.ldr_r(0, 7)
        ma.ldr_lit(1, s11_addr)
        ma.bl(FN_LV_LABEL_TEXT)
        ma.ldr_r(0, 6)
        ma.ldr_lit(1, STR_FMT_DEC)
        ma.adds_i(1, STR_SLASH - STR_FMT_DEC)
        ma.bl(FN_LV_LABEL_TEXT)
        ma.ldr_r(0, 5)
        ma.ldr_lit(1, STR_FMT_DEC)
        ma.adds_i(1, STR_FMT_EMPTY - STR_FMT_DEC)
        ma.bl(FN_LV_LABEL_TEXT)
        ma.b(0x080149CE)
        ma.label("fp_od11_dec")
        ma.ldr_lit(1, STR_FMT_DEC)
        ma.movs(2, 10)
        ma.movs(3, 3 if is_od13 else 1)
        ma.bl(FN_LV_LABEL_FMT)
        ma.b(0x08014A26)
        ma.label("fp_orig")
        ma.mov_r(0, 9)
        ma.ldr_r(0, 0)
        ma.movw(12, 10)
        ma.rsb_i(1, 3, 0x5A)
        ma.b(0x0801491E)

    m91_bytes, mlabels = ma.build()
    meta["labels_m91"] = mlabels
    patches.append((M91_CAVE_ADDR, m91_bytes, "释放 M91 洞写入核心助手 (%d B)" % len(m91_bytes)))

    # 4. 回填所有 hook 点真实分支地址
    resolved: list[tuple[int, bytes, str]] = list(patches)

    rx, choices = _receiver_menu(ulabels, mlabels)
    resolved.append((EXTRA_CAVE_END, rx, "TTL RX menu and persistence"))
    meta["labels_rx"] = choices
    # 4A. 独立 KEY、TTL RX 与原有菜单
    resolved.extend([
        (0x0800D75E, _t_b_w(0x0800D75E, choices["rx_pack"]) + _t_nop_pad(4),
         "EEPROM 打包保存独立 KEY 字节至 +0x20"),
        (0x08026B26, _t_b_w(0x08026B26, choices["rx_load"], link=True) + _t_nop_pad(2),
         "EEPROM 解包恢复独立 KEY 字节（0xFF 默认清零）"),
        (0x0800DE54, _t_b_w(0x0800DE54, choices["rx_defaults"], link=True) + _t_nop_pad(2),
         "出厂复位清零独立 KEY、ATK 告警与 OD11_FLAG"),
        (0x08018250, _t_b_w(0x08018250, clabels["sync_poll_hook"], link=True) + _t_nop_pad(14),
         "CC2500 周期轮询：切换 KEY/抗重放或 ID 立即重载同步字与无线参数"),
        (0x0803BBB2, _t_b_w(0x0803BBB2, choices["rx_create"], link=True) + _t_nop_pad(2),
         "主菜单新增第 16 项独立 KEY / KEY模式行（原版 Mask 完整保留）"),
        (0x0803BC04, _t_b_w(0x0803BC04, choices["rx_focus"], link=True) + _t_nop_pad(4),
         "主菜单重入焦点定位支持 cursor=15 (#1)"),
        (0x0803BC14, _t_b_w(0x0803BC14, choices["rx_focus"], link=True) + bytes.fromhex("0021") + _t_nop_pad(4),
         "主菜单重入焦点定位支持 cursor=15 (#2)"),
        (0x0801888A, _t_b_w(0x0801888A, choices["rx_click"]),
         "主菜单第 16 项点击一键循环切换 KEY 模式（关/开/抗重放）"),
        (0x0803E176, _t_b_w(0x0803E176, ulabels["menu_title_key_tail"]),
         "主菜单标题刷新同步更新 KEY / KEY模式"),
        (0x0803840E, _t_b_w(0x0803840E, choices["rx_values"]),
         "主菜单值刷新同步更新 关/开/抗重放 与金/青配色"),
    ])

    if anti_replay:
        resolved.extend([
            (0x0803FE00, bytes([2]),
             "设置上限表 0x0803FDF2[+0x0E] 1 -> 2（开机校验放行抗重放档位=2，防止掉电回退为关）"),
            (0x08024EB4, _t_b_w(0x08024EB4, wlabels["ar_write_reg_hook"]),
             "CC2500 写寄存器拦截：抗重放模式强制 PKTLEN=12 与 PKTCTRL0|=0x40 (WHITE_DATA=1)"),
            (0x08017492, _t_b_w(0x08017492, wlabels["ar_check_1a_gate"]) + _t_nop_pad(2),
             "CC2500 封堵 0x1A 预备态 PKTLEN=1 盲闪绕过"),
            (0x0801749C, _t_b_w(0x0801749C, xlabels["ar_rx_verify_hook"], link=True),
             "CC2500 RX FIFO 12B SPECK-64/128 滚动码 + 32-bit MAC + 4机位滑动窗/双帧重同步/ATK 告警"),
            (0x080191C4, _t_b_w(0x080191C4, hlabels["ar_set_channel_hook"]),
             "CC2500 信道设置：抗重放模式施加确定性密钥 ISM 频偏"),
        ])

    if unlock_1024:
        resolved.extend([
            (0x0801490E, _t_b_w(0x0801490E, mlabels["fmt_off_restore_font"], link=True),
             "fmt_power OFF 分支恢复原版 60px 字库（避免从 1/1024 切 OFF 缺字）"),
            (0x08019924, _t_b_w(0x08019924, wlabels["fmt_ttl_restore_font"], link=True),
             "TTL 主功率标签(0x20000384) 刷新恢复原版 60px 字库（避免从 1/1024 切 TTL 缺字且绝不污染左上角图标）"),
        ])

    if unlock_1024 or overdrive_11:
        resolved.extend([
            (0x08016C02, _t_b_w(0x08016C02, mlabels["rf_rx_m_pwr_hook"], link=True) + _t_nop_pad(10),
             "RF 0xA9 远程功率 #1（支持 1/1024 与 0xFE 1.1/1，普通功率清 OD11）"),
            (0x08017C8C, _t_b_w(0x08017C8C, mlabels["rf_rx_m_pwr_hook"], link=True) + _t_nop_pad(10),
             "RF 0xA9 远程功率 #2（支持 1/1024 与 0xFE 1.1/1，普通功率清 OD11）"),
            (0x0800FE40, _t_b_w(0x0800FE40, mlabels["t01_entry"]) + (_t_nop_pad(4) if unlock_1024 else b""),
             "get_t01 hook (1/1024 外推 / 1.1/1 缩放)"),
            (0x0800FFC4, _t_b_w(0x0800FFC4, mlabels["manual_pulse_entry"]) + (_t_nop_pad(12) if unlock_1024 else b""),
             "get_manual_pulse hook (TTL101 + OD11 1.6x 满放)"),
            (0x08014914, _t_b_w(0x08014914, mlabels["fmt_power_hook"]) + _t_nop_pad(4),
             "fmt_power hook (清晰渲染 1/1024 动态缩字 / 1.1/1 / 10.1)"),
        ])

    if overdrive_11:
        resolved.extend([
            (0x0800DC20, _t_b_w(0x0800DC20, mlabels["dec_hook"]) + _t_nop_pad(2),
             "Dec/CCW 拨轮 hook -> 1.1/1 <-> 1/1 <-> 1/2+0.9"),
            (0x08012B00, _t_b_w(0x08012B00, mlabels["inc_hook"]) + _t_nop_pad(2),
             "Inc/CW 拨轮 hook -> 1/2+0.9 -> 1/1 -> 1.1/1"),
            (0x080147B8, _t_b_w(0x080147B8, ulabels["clamp_entry"]) + _t_nop_pad(2),
             "clamp_power 状态规整 OD11_FLAG"),
            (0x0800EBCA, _t_b_w(0x0800EBCA, wlabels["rx_pow_hook"]),
             "RX 1/3 档设功率清除 OD11_FLAG -> 0x0800EBCE"),
            (0x0801797E, _t_b_w(0x0801797E, alabels["scale_igbt_hook"]) + _t_nop_pad(6),
             "scale_igbt: 仅 1.1/1 放开上限 9000us（1/1 保持 5500us）"),
            (0x08036494, _t_b_w(0x08036494, ulabels["ui_pow_dirty"]) + _t_nop_pad(2),
             "UI 1/1 <-> 1.1/1 脏检查实时刷新"),
        ])

    if overdrive_11 or ui_redesign:
        resolved.append((0x0803B51C, struct.pack("<I", FONT_NUM_27),
                         "分子标签字库换为 0x0804A614 (' %.0123456789' 以清晰显示 1.1)"))

    if ui_redesign:
        resolved.extend([
            (0x08037332, _t_b_w(0x08037332, ulabels["home_key_create_hook"]) + _t_nop_pad(10),
             "UI 主屏创建顶部独立 KEY/AR/ATK 徽标（不占用原版 Mask 图标）"),
            (0x08036754, _t_b_w(0x08036754, ulabels["home_key_poll_hook"], link=True) + _t_nop_pad(2),
             "UI 周期刷新独立 KEY/AR/ATK 徽标（原版 Mask 0x0803671C 保持原样）"),
        ])

    if led_flash_mode:
        resolved.extend([
            (0x0803FDF6, bytes([2]), "C.Fn[4] Model 上限 1 -> 2（持续 <-> 闪灭 <-> 闪光）"),
            (0x08038134, _t_b_w(0x08038134, ulabels["menu_model_en"], link=True),
             "Menu EN Model==2 显示 'Flash'（保留 0x08038132 原版 adr r1，对齐 0x08038360->0x08038134）"),
            (0x0803823A, _t_b_w(0x0803823A, ulabels["menu_model_cn"], link=True),
             "Menu CN Model==2 显示 '闪光'（保留 0x08038238 原版 adr r1，对齐 0x080382D6->0x0803823A）"),
            (0x08014C26, _t_b_w(0x08014C26, ulabels["mtask_gate"]) + _t_nop_pad(4),
             "mtask Flash 门控：空闲 0% / flashing 立即恢复目标亮度"),
            (0x0800F3E2, _t_b_w(0x0800F3E2, ulabels["fire_led_hook"], link=True) + _t_nop_pad(26),
             "引闪分发器 #1 瞬间恢复造型灯目标亮度"),
            (0x0801A120, _t_b_w(0x0801A120, ulabels["fire_led_hook"], link=True) + _t_nop_pad(26),
             "引闪分发器 #2 瞬间恢复造型灯目标亮度"),
            (0x08014F86, _t_b_w(0x08014F86, ulabels["end_flash_hook"]) + _t_nop_pad(2),
             "闪光结束立即将造型灯硬件归 0%（保留目标%显示）"),
        ])

    # ------------------------------------------------------------------
    # 7. 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) 双路径 RF1/RF2 统一接收引擎（106 B 独立去重洞）
    # ------------------------------------------------------------------
    direct_patches, direct = _direct_ev_patches(max_pwr, extra_labels["direct_pulse"] if unlock_8192 else None)
    resolved.extend(direct_patches)
    na = _ThumbAsm(NTTL_DUP_CAVE_ADDR, NTTL_DUP_CAVE_END)
    na.label("nttl_rx_check")
    na.cmp_i(0, nttl_rx.GRP_ALL)
    na.bcc16("eq", "nttl_grp_ok")
    na.ldr_lit(3, RAM_RF_GROUP)
    na.ldrb_i(3, 3, 0)
    na.cmp_r(0, 3)
    na.bcc16("ne", "nttl_ret_exit")
    na.label("nttl_grp_ok")
    na.mov_r(3, 1)
    na.subs_i(3, nttl_rx.KEY_MIN)
    na.cmp_i(3, nttl_rx.KEY_MAX - nttl_rx.KEY_MIN)
    na.bcc("hi", direct["standard"])
    na.push([4], lr=False)
    na.ldr_lit(4, RAM_NTTL_STATE)
    proii_rx.filter_extensions(na, RAM_NTTL_STATE)
    na.cmp_i(3, 1)
    na.bcc16("ls", "nttl_st_idx")
    na.cmp_i(3, nttl_rx.KEY_EFF - nttl_rx.KEY_MIN)
    na.bcc16("ne", "nttl_pop_exit")
    na.cmp_i(0, nttl_rx.GRP_ALL)
    na.bcc16("eq", "nttl_e5_mask")
    na.strb_i(2, 4, nttl_rx.NTTL_OFF_EFF)
    na.pop([4])
    na.b(direct["direct"])
    na.label("nttl_e5_mask")
    na.strb_i(2, 4, nttl_rx.NTTL_OFF_MASK)
    na.b16("nttl_pop_exit")
    na.label("nttl_st_idx")
    na.strb_idx(2, 4, 3)
    na.label("nttl_pop_exit")
    na.pop([4], pc=False)
    na.label("nttl_ret_exit")
    na.movs(3, 1)
    na.bx_lr()

    if unlock_1024:
        _emit_prop_index_guard(na)
    nttl_bytes, nttl_labels = na.build()
    if unlock_1024:
        resolved.append((PROP_INDEX_LITERAL, struct.pack("<I", RAM_PROP_INDEX),
                         "热累计查表引用限定在原版 0..90 的独立索引"))
        for site, link in PROP_CALLERS:
            resolved.append((site, _t_b_w(site, nttl_labels["bounded_prop_index"], link=link),
                             "热累计查表前限幅，保留原版调用与保护逻辑"))
    meta["labels_nttl"] = nttl_labels
    resolved.append((
        NTTL_DUP_CALLER,
        _t_b_w(NTTL_DUP_CALLER, NTTL_DUP_KEEP_ADDR, link=True),
        "重复函数去重重定向 0x%08X -> 0x%08X（释放 106 B 洞）" % (NTTL_DUP_CALLER, NTTL_DUP_KEEP_ADDR),
    ))
    resolved.append((
        NTTL_DUP_CAVE_ADDR,
        nttl_bytes,
        "Native TTL 2.4G RF v1 (0xE0..0xE5) 接收引擎 (%d/%d B)" % (len(nttl_bytes), NTTL_DUP_CAVE_END - NTTL_DUP_CAVE_ADDR),
    ))
    for p_lbl, hva in (("RF1", RF1_RX_HOOK), ("RF2", RF2_RX_HOOK)):
        resolved.append((
            hva,
            _t_b_w(hva, nttl_labels["nttl_rx_check"], link=True) + _t_nop_pad(4) + b"\x00\x2b",
            "多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) %s 接收挂钩 @ 0x%08X" % (p_lbl, hva),
        ))

    resolved.extend(_modeling_cct_patches())
    return resolved, meta


# ---------------------------------------------------------------- 补丁应用与检查


def _check(data: bytes, patches: list[tuple[int, bytes, str]]) -> None:
    if len(data) != ORIGINAL_SIZE:
        raise ValueError("固件长度应为 %d 字节，实际 %d 字节（版本不符，拒绝打补丁）"
                         % (ORIGINAL_SIZE, len(data)))
    digest = hashlib.sha256(data).hexdigest()
    if digest != IMAGE_SHA256:
        raise ValueError("原版固件 sha256 不匹配（%s），拒绝打补丁" % digest)

    occupied: dict[int, int] = {}
    for va, new_b, desc in patches:
        off = _off(va)
        if off < 0 or off + len(new_b) > ORIGINAL_SIZE:
            raise ValueError("补丁越界 0x%08X +%d (%s)" % (va, len(new_b), desc))
        for i in range(off, off + len(new_b)):
            if i in occupied:
                raise ValueError("补丁字节重叠 off=0x%X (0x%08X vs 0x%08X)" % (i, occupied[i], va))
            occupied[i] = va

        if va == HSS_CLONE:
            # Compare the full reader including its literal pool. The one
            # relative BL must have exactly the same manual target in both.
            size = 0xDC
            keep = data[_off(HSS_KEEP):_off(HSS_KEEP) + size]
            clone = bytearray(data[off:off + size])
            for entry, src in ((HSS_KEEP, keep), (HSS_CLONE, clone)):
                if src[0x8E:0x92] != _t_b_w(entry + 0x8E, 0x0800FF58, link=True):
                    raise ValueError("unexpected HSS manual target")
            clone[0x8E:0x92] = keep[0x8E:0x92]
            if clone != keep or len(new_b) > HSS_CLONE_END - HSS_CLONE:
                raise ValueError("unexpected duplicate HSS reader")
        elif va == HSS_AUX:
            start = _off(HSS_TABLE)
            banks = data[start:start + 4 * HSS_STRIDE]
            if (len(new_b) > HSS_STRIDE or banks[-HSS_STRIDE:] != banks[-2*HSS_STRIDE:-HSS_STRIDE]
                    or hashlib.sha256(banks).hexdigest() != "3888accb30600c0d44040196d77b6afea2313598b96829996a79ee5c681121f2"):
                raise ValueError("M HSS 表或重复区域不匹配")
        elif va == DIRECT_AUX:
            start = _off(HSS_TTL_TABLE)
            banks = data[start:start + 4 * HSS_TTL_STRIDE]
            if (len(new_b) > HSS_TTL_STRIDE or banks[-HSS_TTL_STRIDE:] != banks[-2*HSS_TTL_STRIDE:-HSS_TTL_STRIDE]
                    or hashlib.sha256(banks).hexdigest() != "93573ebea282c26ec2a4401caa9db22f9f447fc27af24fe054ef887cf32befea"):
                raise ValueError("TTL HSS 表或重复区域不匹配")
        elif va in dict(PROP_CALLERS):
            if data[off:off+4] != _t_b_w(va, FN_HV_CHARGE_WAIT, link=dict(PROP_CALLERS)[va]):
                raise ValueError("原版热累计入口调用点不匹配")
        elif va in ORIG_SITES:
            orig_slice = ORIG_SITES[va][:len(new_b)]
            if len(orig_slice) == len(new_b) and data[off:off + len(new_b)] != orig_slice:
                raise ValueError("0x%08X 处原版字节不符（%s）" % (va, desc))
        elif va == RF2_MOD_SWITCH:
            # 两份开关代码仅 PC 相对寻址和跳转位移不同。锁定完整分支和边界。
            size = RF2_MOD_SWITCH_END - RF2_MOD_SWITCH
            for site, digest in (
                (RF1_MOD_SWITCH, "cd84712de1c224e6839c26be5bbc1287279fef0519526cf74c3176dca22b5a7b"),
                (RF2_MOD_SWITCH, "0f87a48a30518f65d7db2e2aef54d985133a724293f43773eed77da671af8223"),
            ):
                start = _off(site)
                if len(new_b) > size or hashlib.sha256(data[start:start + size]).hexdigest() != digest:
                    raise ValueError("原版造型灯开关分支不匹配或空间不足")
        elif va == EXTRA_CAVE_ADDR:
            if data[off:off + len(new_b)] != b"\xff" * len(new_b):
                raise ValueError("上代码洞 0x%08X 非全 0xFF，放弃写入" % va)
        elif va == STYLE_DUP_ADDR:
            keep = data[_off(STYLE_KEEP_ADDR):_off(STYLE_DUP_ADDR)]
            clone = bytearray(data[_off(STYLE_DUP_ADDR):_off(STYLE_DUP_END)])
            # 相同的外部调用在副本中的相对偏移不同，先核对目标再比较函数体。
            call_offset = 0x6A
            if clone[call_offset:call_offset+4] != _t_b_w(STYLE_DUP_ADDR + call_offset, 0x080346A0, link=True):
                raise ValueError("LVGL 样式查询副本调用目标不符")
            clone[call_offset:call_offset+4] = _t_b_w(STYLE_KEEP_ADDR + call_offset, 0x080346A0, link=True)
            if keep != clone or len(new_b) > len(keep):
                raise ValueError("LVGL 样式查询函数不等价或空间不足")
        elif va == M91_CAVE_ADDR:
            # M91 洞仅当 3 处字面量引用均已校验并改向 TTL101 时写入
            pass
        elif va == COLOR_DUP_CAVE_ADDR:
            keep = data[_off(COLOR_KEEP_ADDR):_off(COLOR_KEEP_ADDR) + 48]
            for k in range(8):
                if data[_off(COLOR_DUP_CAVE_ADDR) + k * 48:_off(COLOR_DUP_CAVE_ADDR) + (k + 1) * 48] != keep:
                    raise ValueError("lv_color_make 重复副本 #%d 与主体非逐字节一致，放弃写入" % k)
        elif va == MIX_DUP_CAVE_ADDR:
            keep = data[_off(MIX_KEEP_ADDR):_off(MIX_KEEP_ADDR) + 52]
            for k in range(4):
                if data[_off(MIX_DUP_CAVE_ADDR) + k * 52:_off(MIX_DUP_CAVE_ADDR) + (k + 1) * 52] != keep:
                    raise ValueError("lv_color_mix 重复副本 #%d 与主体非逐字节一致，放弃写入" % k)
        elif va == AREA_DUP_CAVE_ADDR:
            keep = data[_off(AREA_KEEP_ADDR):_off(AREA_KEEP_ADDR) + 18]
            for k in range(11):
                base_k = _off(AREA_KEEP_ADDR + (k + 1) * 18)
                if data[base_k:base_k + 18] != keep:
                    raise ValueError("lv_area_copy 重复副本 #%d 与主体非逐字节一致，放弃写入" % k)
        elif va == AREA_H_DUP_CAVE_ADDR:
            keep = data[_off(AREA_H_KEEP_ADDR):_off(AREA_H_KEEP_ADDR) + 12]
            for k in range(9):
                base_k = _off(AREA_H_KEEP_ADDR + (k + 1) * 12)
                if data[base_k:base_k + 12] != keep:
                    raise ValueError("lv_area_get_height 重复副本 #%d 与主体非逐字节一致，放弃写入" % k)
        elif va == AREA_W_DUP_CAVE_ADDR:
            keep = data[_off(AREA_W_KEEP_ADDR):_off(AREA_W_KEEP_ADDR) + 12]
            for k in range(12):
                base_k = _off(AREA_W_KEEP_ADDR + (k + 1) * 12)
                if data[base_k:base_k + 12] != keep:
                    raise ValueError("lv_area_get_width 重复副本 #%d 与主体非逐字节一致，放弃写入" % k)
        elif va == NTTL_DUP_CAVE_ADDR:
            keep = data[_off(NTTL_DUP_KEEP_ADDR):_off(NTTL_DUP_KEEP_ADDR) + 106]
            if data[_off(NTTL_DUP_CAVE_ADDR):_off(NTTL_DUP_CAVE_ADDR) + 106] != keep:
                raise ValueError("0x%08X 106 B 重复函数与 0x%08X 非逐字节一致，放弃写入" % (NTTL_DUP_CAVE_ADDR, NTTL_DUP_KEEP_ADDR))


def apply(data: bytes, key: int, full: bool = True, options: dict | None = None):
    """打补丁，返回 (patched, patch_log)。原位、长度不变。"""
    key = common.validate_key(key)
    opts = _norm_options(options)
    patches, _ = _build_all_patches(key, opts)
    if hashlib.sha256(data).hexdigest() != IMAGE_SHA256:
        raise ValueError("AD200 Pro II image mismatch")
    _, icons = proii_fonts.arrange("ad200proii_mask", data)
    patches.extend(icons)
    _check(data, patches)

    out = bytearray(data)
    log = []
    for va, new_b, desc in patches:
        off = _off(va)
        before_b = data[off:off + len(new_b)]
        out[off:off + len(new_b)] = new_b
        log.append({
            "addr": va,
            "offset": off,
            "before": before_b[:16].hex(" ") + ("…" if len(before_b) > 16 else ""),
            "after": new_b[:16].hex(" ") + ("…" if len(new_b) > 16 else ""),
            "desc": desc,
        })
    return bytes(out), log


# ---------------------------------------------------------------- Unicorn 验证与自检


def _make_uc(image: bytes):
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_CPSR

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x0800C000, 0x60000)
    uc.mem_map(0x20000000, 0x20000)
    uc.mem_map(0x10000000, 0x10000)
    # 外设寄存器页：GPIO/TIM 等直接读写不崩溃
    uc.mem_map(0x40000000, 0x30000)
    uc.mem_write(0x0800C000, image)
    SENTINEL = 0x2001FF00
    uc.mem_write(SENTINEL, bytes.fromhex("fee7"))
    uc.reg_write(UC_ARM_REG_SP, 0x1000E000)
    uc.reg_write(UC_ARM_REG_LR, SENTINEL)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)

    def _run_decompress() -> None:
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2
        uc.reg_write(UC_ARM_REG_R0, 0x0806A740)
        uc.reg_write(UC_ARM_REG_R1, 0x20000000)
        uc.reg_write(UC_ARM_REG_R2, 0x708)
        uc.reg_write(UC_ARM_REG_LR, SENTINEL)
        uc.emu_start(0x0800C1C5, SENTINEL, count=200000)

    _run_decompress()
    return uc, SENTINEL


def _run_sync(image: bytes, ident: int, mode: int) -> int:
    """在 Unicorn 里执行 0x08019224，桩掉三个 helper，返回写进 CC2500 的同步字。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC, UC_ARM_REG_LR

    uc, SENTINEL = _make_uc(image)
    uc.reg_write(UC_ARM_REG_R0, ident)
    uc.mem_write(SETTINGS_ADDR + MODE_OFFSET, bytes([mode & 0xFF]))
    uc.mem_write(SETTINGS_ADDR + 0x12, bytes([ident & 0xFF]))

    calls = []

    def hook(_uc, address, _size, _user):
        if address == HELPER_REG_WRITE:
            calls.append((_uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    for addr in (HELPER_REG_WRITE, HELPER_DELAY, HELPER_STROBE):
        uc.hook_add(UC_HOOK_CODE, hook, begin=addr, end=addr)
    uc.emu_start(SYNC_FUNC | 1, SENTINEL, count=50000)

    hi = lo = None
    for reg, val in calls:
        if reg == 4:
            hi = val & 0xFF
        elif reg == 5:
            lo = val & 0xFF
    if hi is None or lo is None:
        raise RuntimeError("没有捕获到同步字写入")
    return (hi << 8) | lo


def _call(uc, sent: int, va: int, regs: dict | None = None, sp: int = 0x1000E000) -> int:
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_CPSR,
    )
    reg_map = {0: UC_ARM_REG_R0, 1: UC_ARM_REG_R1, 2: UC_ARM_REG_R2, 3: UC_ARM_REG_R3}
    uc.reg_write(UC_ARM_REG_SP, sp)
    uc.reg_write(UC_ARM_REG_LR, sent)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    for k, v in (regs or {}).items():
        uc.reg_write(reg_map[k], v)
    uc.emu_start(va | 1, sent, count=100000)
    return uc.reg_read(UC_ARM_REG_R0)


def _dial_step(patched: bytes, m_power: int, od11: int, direction: str, speed: int = 1,
               mode_flags: int = 0x01, head: int = 1, sub: int = 0,
               slave_hss: int = 0, color: int = 0) -> tuple[int, int]:
    """在 Unicorn 里直接运行补丁后的真实拨轮逻辑（Dec @ 0x0800DC20 / Inc @ 0x08012B00 -> clamp_power）。"""
    from unicorn.arm_const import (
        UC_ARM_REG_R1, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R8, UC_ARM_REG_LR,
    )
    uc, sent = _make_uc(patched)
    uc.mem_write(RAM_MODE_FLAGS, bytes([mode_flags & 0xFF]))
    uc.mem_write(RAM_M_POWER, bytes([m_power & 0xFF]))
    uc.mem_write(OD11_FLAG_ADDR, bytes([od11 & 0xFF]))
    uc.mem_write(RAM_HEAD_TYPE, bytes([head & 0xFF]))
    uc.mem_write(RAM_HEAD_SUB, bytes([sub & 0xFF]))
    uc.mem_write(RAM_SLAVE_HSS, bytes([slave_hss & 0xFF]))
    uc.mem_write(SETTINGS_ADDR + 1, bytes([color & 0xFF]))
    uc.mem_write(RAM_MODE_FLAGS + 0x24, struct.pack("<H", speed))
    # 压栈模拟 pop.w {r4, r5, r6, r7, r8, lr} 在 0x0800DC38 / 0x08012B2C
    sp = 0x1000DF00
    uc.mem_write(sp, struct.pack("<6I", 0, 0, 0, 0, 0, sent))
    if direction == "dec":
        uc.reg_write(UC_ARM_REG_R4, RAM_MODE_FLAGS)
        uc.reg_write(UC_ARM_REG_R1, patched[_off(0x0800D99A)])
        entry = 0x0800DC20
    else:
        uc.reg_write(UC_ARM_REG_R5, RAM_MODE_FLAGS)
        uc.reg_write(UC_ARM_REG_R3, patched[_off(0x0801284C)])
        uc.reg_write(UC_ARM_REG_R4, 0)
        entry = 0x08012B00
    _call(uc, sent, entry, sp=sp)
    return uc.mem_read(RAM_M_POWER, 1)[0], uc.mem_read(OD11_FLAG_ADDR, 1)[0]


def _query_pulse(patched: bytes, m_power: int, od11: int, mode_flags: int = 0x01,
                 head: int = 1, sub: int = 0, color: int = 0, slave_hss: int = 0,
                 vcap: int = 495, vref: int = 495) -> tuple[int, int, int]:
    """在 Unicorn 里执行真实 get_manual_pulse + scale_igbt + get_t01，返回 (pulse, scaled, t01)。"""
    uc, sent = _make_uc(patched)
    uc.mem_write(RAM_MODE_FLAGS, bytes([mode_flags & 0xFF]))
    uc.mem_write(RAM_M_POWER, bytes([m_power & 0xFF]))
    uc.mem_write(OD11_FLAG_ADDR, bytes([od11 & 0xFF]))
    uc.mem_write(RAM_HEAD_TYPE, bytes([head & 0xFF]))
    uc.mem_write(RAM_HEAD_SUB, bytes([sub & 0xFF]))
    uc.mem_write(RAM_SLAVE_HSS, bytes([slave_hss & 0xFF]))
    uc.mem_write(SETTINGS_ADDR + 1, bytes([color & 0xFF]))
    pulse = _call(uc, sent, FN_GET_MANUAL_PULSE)
    scaled = _call(uc, sent, FN_SCALE_IGBT, {0: pulse, 1: vcap, 2: vref})
    t01 = _call(uc, sent, FN_GET_T01, {0: m_power})
    return pulse, scaled, t01


def _query_fmt_power(patched: bytes, m_power: int, od11: int, decimal: int = 0,
                     head: int = 1, mode_flags: int = 0x01) -> dict[int, str]:
    """在 Unicorn 里执行真实 fmt_power，桩掉 LVGL 调用，捕获所有标签输出文本。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_PC, UC_ARM_REG_LR
    uc, sent = _make_uc(patched)
    uc.mem_write(RAM_MODE_FLAGS, bytes([mode_flags & 0xFF]))
    uc.mem_write(RAM_M_POWER, bytes([m_power & 0xFF]))
    uc.mem_write(OD11_FLAG_ADDR, bytes([od11 & 0xFF]))
    uc.mem_write(RAM_HEAD_TYPE, bytes([head & 0xFF]))
    uc.mem_write(RAM_HEAD_SUB, bytes([6]))
    uc.mem_write(SETTINGS_ADDR + 6, bytes([decimal & 0xFF]))
    # 赋 4 个可区分的伪对象句柄
    for ptr_addr, oid in ((RAM_WIDGET_DENOM, 0x1001), (RAM_WIDGET_DEC, 0x1002),
                          (RAM_WIDGET_NUM, 0x1003), (RAM_WIDGET_SLASH, 0x1004)):
        uc.mem_write(ptr_addr, struct.pack("<I", oid))

    texts: dict[int, str] = {}

    def _cstr(addr: int) -> str:
        raw = bytes(uc.mem_read(addr, 48))
        return raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")

    def hook_text(_uc, _addr, _sz, _user):
        obj = _uc.reg_read(UC_ARM_REG_R0)
        s = _cstr(_uc.reg_read(UC_ARM_REG_R1))
        texts[obj] = s
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def hook_fmt(_uc, _addr, _sz, _user):
        obj = _uc.reg_read(UC_ARM_REG_R0)
        fmt = _cstr(_uc.reg_read(UC_ARM_REG_R1))
        r2 = _uc.reg_read(UC_ARM_REG_R2)
        r3 = _uc.reg_read(UC_ARM_REG_R3)
        if fmt in ("%d.%d", "-%d.%d"):
            texts[obj] = fmt % (r2, r3)
        elif fmt == "0.%d":
            texts[obj] = "0.%d" % r2
        elif fmt == "%d":
            texts[obj] = "%d" % r2
        else:
            texts[obj] = fmt
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def hook_nop(_uc, _addr, _sz, _user):
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    fonts: dict[int, int] = {}

    def hook_font(_uc, _a, _s, _u):
        fonts[_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R1)
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook_text, begin=FN_LV_LABEL_TEXT, end=FN_LV_LABEL_TEXT)
    uc.hook_add(UC_HOOK_CODE, hook_fmt, begin=FN_LV_LABEL_FMT, end=FN_LV_LABEL_FMT)
    uc.hook_add(UC_HOOK_CODE, hook_font, begin=FN_LV_SET_FONT, end=FN_LV_SET_FONT)
    for fn in (0x0802F66A, 0x0802F686, 0x0800DEA4):
        uc.hook_add(UC_HOOK_CODE, hook_nop, begin=fn, end=fn)

    _call(uc, sent, FN_FMT_POWER)
    return {
        "denom": texts.get(0x1001, ""),
        "dec": texts.get(0x1002, ""),
        "num": texts.get(0x1003, ""),
        "slash": texts.get(0x1004, ""),
        "denom_font": fonts.get(0x1001, 0),
    }


def _font_str_width(image: bytes, fva: int, text: str) -> float:
    """解析真实 LVGL v8 lv_font_t 字形 adv_w (12.4 定点)，返回渲染总像素宽。"""
    ws = struct.unpack_from("<8I", image, _off(fva))
    dsc = next((w for w in ws[3:7] if BASE <= w < BASE + len(image)), 0)
    assert dsc, "未找到字库 dsc @ 0x%08X" % fva
    dws = struct.unpack_from("<6I", image, _off(dsc))
    gd_ptr, cm_ptr = dws[1], dws[2]
    cmap_num = struct.unpack_from("<H", image, _off(dsc + 18))[0] & 0x1FF
    cp2g: dict[int, int] = {}
    for c in range(cmap_num):
        off = _off(cm_ptr) + c * 20
        rstart, rlen, gid, ulist, _gidofs, lcnt, typ = struct.unpack_from("<IHHIIHB", image, off)
        if typ in (0, 2):
            for k in range(rlen):
                cp2g[rstart + k] = gid + k
        elif typ in (1, 3):
            for k in range(lcnt):
                u = struct.unpack_from("<H", image, _off(ulist) + k * 2)[0]
                cp2g[rstart + u] = gid + k
    total = 0.0
    for ch in text:
        g = cp2g[ord(ch)]
        w0 = struct.unpack_from("<I", image, _off(gd_ptr) + g * 8)[0]
        total += ((w0 >> 20) & 0xFFF) / 16.0
    return total


def _font_missing_glyphs(image: bytes, fva: int, required: str) -> list[str]:
    """解析真实 LVGL v8 lv_font_t（含 fallback 链）子集字库，返回缺失字符列表（必须为 []）。"""
    chars: set[str] = set()
    cur = fva
    seen: set[int] = set()
    while cur and cur not in seen and BASE <= cur < BASE + len(image):
        seen.add(cur)
        ws = struct.unpack_from("<8I", image, _off(cur))
        dsc = ws[4]
        if BASE <= dsc < BASE + len(image):
            dws = struct.unpack_from("<6I", image, _off(dsc))
            cmaps_ptr = dws[2]
            cmap_num = struct.unpack_from("<H", image, _off(dsc + 18))[0] & 0x1FF
            for c in range(cmap_num):
                off = _off(cmaps_ptr) + c * 20
                rstart, rlen, _gid, ulist, _gidofs, lcnt, typ = struct.unpack_from("<IHHIIHB", image, off)
                if typ in (0, 2):
                    for k in range(rlen):
                        chars.add(chr(rstart + k))
                elif typ in (1, 3):
                    for k in range(lcnt):
                        u = struct.unpack_from("<H", image, _off(ulist) + k * 2)[0]
                        chars.add(chr(rstart + u))
        cur = ws[5]  # lv_font_t.fallback
    return [ch for ch in required if ch not in chars]


def _query_eeprom_and_reset(patched: bytes, anti_replay: bool = True) -> dict:
    """在 Unicorn 里真实执行 EEPROM pack / unpack（含 0xFF 擦除态保护）与出厂默认清零。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R1
    uc, sent = _make_uc(patched)
    # 1) pack_eeprom (0x0800D6C8, r0=dst): settings[0x0E]=1/2/0 -> buf[0x20]
    uc.mem_write(SETTINGS_ADDR + MODE_OFFSET, b"\x01")
    uc.mem_write(RAM_NTTL_STATE + 5, bytes([0xA5]))
    uc.mem_write(0x20000A4C, b"\x00" * 64)
    _call(uc, sent, 0x0800D6C8, {0: 0x20000A4C})
    packed_on = uc.mem_read(0x20000A4C + 0x20, 1)[0]

    uc.mem_write(SETTINGS_ADDR + MODE_OFFSET, b"\x02")
    _call(uc, sent, 0x0800D6C8, {0: 0x20000A4C})
    packed_ar = uc.mem_read(0x20000A4C + 0x20, 1)[0]

    uc.mem_write(SETTINGS_ADDR + MODE_OFFSET, b"\x00")
    _call(uc, sent, 0x0800D6C8, {0: 0x20000A4C})
    packed_off = uc.mem_read(0x20000A4C + 0x20, 1)[0]

    # 2) unpack_eeprom hook (0x08026B26..0x08026B2C): 1->1, 2->(2 if ar else 0), 0xFF->0
    packed_rx = uc.mem_read(0x20000A4C + 0x21, 1)[0]
    choices = []

    def _run_unpack(b20: int, rx: int = 0) -> int:
        uc2, s2 = _make_uc(patched)
        uc2.mem_write(0x20000A0C + 0x20, bytes([b20, rx]))
        uc2.mem_write(0x20000A0C + 0x1F, b"\x01")
        uc2.mem_write(SETTINGS_ADDR + MODE_OFFSET, b"\x00")
        uc2.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=0x08026B2C, end=0x08026B2C)
        _call(uc2, s2, 0x08026B26, {0: 0x20000A0C, 1: SETTINGS_ADDR})
        choices.append(uc2.mem_read(RAM_NTTL_STATE + 5, 1)[0])
        return uc2.mem_read(SETTINGS_ADDR + MODE_OFFSET, 1)[0]

    unpacked_1 = _run_unpack(1, packed_rx)
    unpacked_2 = _run_unpack(2, 0xA4)
    unpacked_ff = _run_unpack(0xFF, 0xFF)

    # 3) defaults_clr (0x0800DE54..0x0800DE5C)
    uc3, s3 = _make_uc(patched)
    uc3.mem_write(SETTINGS_ADDR + MODE_OFFSET, b"\x02")
    uc3.mem_write(OD11_FLAG_ADDR, b"\x01")
    uc3.mem_write(RAM_NTTL_STATE + 5, b"\xa5")
    uc3.mem_write(RAM_ATK_ALARM, b"\x01")
    uc3.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=0x0800DE5A, end=0x0800DE5A)
    _call(uc3, s3, 0x0800DE54, {0: 0})
    rst_key = uc3.mem_read(SETTINGS_ADDR + MODE_OFFSET, 1)[0]
    rst_od11 = uc3.mem_read(OD11_FLAG_ADDR, 1)[0]
    rst_atk = uc3.mem_read(RAM_ATK_ALARM, 1)[0]
    rst_r1 = uc3.reg_read(UC_ARM_REG_R1)

    return {
        "rx": [packed_rx, *choices, uc3.mem_read(RAM_NTTL_STATE + 5, 1)[0]],
        "packed": (packed_on, packed_ar, packed_off),
        "unpacked": (unpacked_1, unpacked_2, unpacked_ff),
        "reset": (rst_key, rst_od11, rst_atk, rst_r1),
    }


def _query_sync_poll(patched: bytes, anti_replay: bool = True) -> dict:
    """在 Unicorn 里执行 0x08018250：验证同 ID 下切换 KEY 0/1/2 立即重载 CC2500 全部寄存器。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4, UC_ARM_REG_PC, UC_ARM_REG_LR
    uc, sent = _make_uc(patched)
    radio_st = 0x2000B400
    uc.mem_write(RAM_RF_ID, bytes([5]))
    uc.mem_write(RAM_RF_CH, bytes([6]))           # CH7 (0-based 6)
    uc.mem_write(radio_st + 6, bytes([5]))        # 已缓存 ID=5, KEY=OFF
    uc.mem_write(RAM_AR_MODE_SYNCED, bytes([0]))
    reg_writes: list[tuple[int, int]] = []

    def h_burst(_uc, _a, _s, _u):
        reg = _uc.reg_read(UC_ARM_REG_R0) & 0x3F
        buf_p = _uc.reg_read(UC_ARM_REG_R1)
        val = _uc.mem_read(buf_p, 1)[0]
        reg_writes.append((reg, val))
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_skip(_uc, _a, _s, _u):
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, h_burst, begin=FN_CC2500_WRITE_BURST, end=FN_CC2500_WRITE_BURST)
    for fn in (HELPER_DELAY, HELPER_STROBE):
        uc.hook_add(UC_HOOK_CODE, h_skip, begin=fn, end=fn)
    uc.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=0x08018262, end=0x08018262)

    def _run_once(key_en: int) -> tuple[int | None, int, dict[int, int]]:
        reg_writes.clear()
        uc.mem_write(SETTINGS_ADDR + MODE_OFFSET, bytes([key_en]))
        uc.reg_write(UC_ARM_REG_R4, radio_st)
        _call(uc, sent, 0x08018250, {1: 1})
        cache = uc.mem_read(radio_st + 6, 1)[0]
        d = dict(reg_writes)
        sync = ((d[4] << 8) | d[5]) if (4 in d and 5 in d) else None
        return sync, cache, d

    s_same = _run_once(0)    # 无变化 -> 不触发重载
    s_on = _run_once(1)      # KEY OFF->ON -> 立即重载私钥同步字
    s_on2 = _run_once(1)     # 稳态 -> 不重复重载
    s_ar = _run_once(2) if anti_replay else None  # KEY->抗重放 -> 立即重载 PKTLEN=12/WHITE_DATA/频偏
    s_off = _run_once(0)     # ->OFF -> 立即恢复原版同步字/4B/0/原版频点
    return {"same": s_same, "on": s_on, "on2": s_on2, "ar": s_ar, "off": s_off}


def _query_menu_key(patched: bytes, anti_replay: bool = True) -> dict:
    """在 Unicorn 里完整测试第 16 项独立 KEY 菜单：创建 / 焦点定位 / 中英文标题与三态值 / 点击切换。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R4,
        UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8,
        UC_ARM_REG_PC, UC_ARM_REG_LR,
    )
    uc, sent = _make_uc(patched)
    UI40C = 0x2000040C
    UIB7C = 0x20000B7C
    OBJ_CONT = 0x2000C100
    OBJ_BTN15 = 0x2000C150
    OBJ_ICONBOX = 0x2000C154
    OBJ_ICONLBL = 0x2000C158
    OBJ_TITLE = 0x2000C15C
    OBJ_VAL = 0x2000C160
    OBJ_PREV_VAL = 0x2000C14E

    uc.mem_write(UI40C + 0x30, struct.pack("<I", OBJ_CONT))
    uc.mem_write(UI40C + 0x28, struct.pack("<I", OBJ_PREV_VAL))
    for i in range(15):
        uc.mem_write(UIB7C + 4 + i * 4, struct.pack("<I", 0x2000C000 + i * 4))

    log_create = {"row_args": None, "icon_text": None, "icon_font": None, "icon_bg": None}
    texts: dict[int, str] = {}
    colors: dict[int, int] = {}

    def _cstr(u, addr: int) -> str:
        return bytes(u.mem_read(addr, 32)).split(b"\x00", 1)[0].decode("utf-8", errors="replace")

    def h_create_row(_uc, _a, _s, _u):
        if log_create["row_args"] is not None:
            _uc.mem_write(UI40C + 0x18, struct.pack("<5I", 0x2000C180, 0x2000C184, 0x2000C188,
                                                     0x2000C18C, 0x2000C190))
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))
            return
        log_create["row_args"] = (
            _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1), _uc.reg_read(UC_ARM_REG_R2)
        )
        _uc.mem_write(UI40C + 0x18, struct.pack("<I", OBJ_BTN15))
        _uc.mem_write(UI40C + 0x1C, struct.pack("<I", OBJ_ICONBOX))
        _uc.mem_write(UI40C + 0x20, struct.pack("<I", OBJ_ICONLBL))
        _uc.mem_write(UI40C + 0x24, struct.pack("<I", OBJ_TITLE))
        _uc.mem_write(UI40C + 0x28, struct.pack("<I", OBJ_VAL))
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_color(_uc, _a, _s, _u):
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_bg_color(_uc, _a, _s, _u):
        if _uc.reg_read(UC_ARM_REG_R0) == OBJ_ICONBOX:
            log_create["icon_bg"] = _uc.reg_read(UC_ARM_REG_R1)
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_set_color(_uc, _a, _s, _u):
        colors[_uc.reg_read(UC_ARM_REG_R0)] = _uc.reg_read(UC_ARM_REG_R1)
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_set_font(_uc, _a, _s, _u):
        if _uc.reg_read(UC_ARM_REG_R0) == OBJ_ICONLBL:
            log_create["icon_font"] = _uc.reg_read(UC_ARM_REG_R1)
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_set_text(_uc, _a, _s, _u):
        obj = _uc.reg_read(UC_ARM_REG_R0)
        s = _cstr(_uc, _uc.reg_read(UC_ARM_REG_R1))
        texts[obj] = s
        if obj == OBJ_ICONLBL:
            log_create["icon_text"] = s
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_valid(_uc, _a, _s, _u):
        _uc.reg_write(UC_ARM_REG_R0, 1)
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_get_child(_uc, _a, _s, _u):
        idx = _uc.reg_read(UC_ARM_REG_R1)
        _uc.reg_write(UC_ARM_REG_R0, OBJ_BTN15 if idx == 15 else (0x2000C000 + idx * 4))
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, h_create_row, begin=FN_MENU_CREATE_ROW, end=FN_MENU_CREATE_ROW)
    uc.hook_add(UC_HOOK_CODE, h_color, begin=FN_LV_COLOR, end=FN_LV_COLOR)
    uc.hook_add(UC_HOOK_CODE, h_bg_color, begin=FN_LV_SET_BG_COLOR, end=FN_LV_SET_BG_COLOR)
    uc.hook_add(UC_HOOK_CODE, h_set_color, begin=FN_LV_SET_COLOR, end=FN_LV_SET_COLOR)
    uc.hook_add(UC_HOOK_CODE, h_set_font, begin=FN_LV_SET_FONT, end=FN_LV_SET_FONT)
    uc.hook_add(UC_HOOK_CODE, h_set_text, begin=FN_LV_LABEL_TEXT, end=FN_LV_LABEL_TEXT)
    uc.hook_add(UC_HOOK_CODE, h_valid, begin=FN_LV_OBJ_VALID, end=FN_LV_OBJ_VALID)
    uc.hook_add(UC_HOOK_CODE, h_get_child, begin=FN_LV_GET_CHILD, end=FN_LV_GET_CHILD)
    uc.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=0x0803BBB8, end=0x0803BBB8)

    # 1) 创建第 16 项菜单行
    uc.reg_write(UC_ARM_REG_R4, UI40C)
    uc.reg_write(UC_ARM_REG_R5, UIB7C)
    _call(uc, sent, 0x0803BBB2)
    saved_handles = struct.unpack_from("<3I", uc.mem_read(RAM_EXT_BASE, 12))
    prev_val_saved = struct.unpack_from("<I", uc.mem_read(UIB7C + 0xF0, 4))[0]

    # 2) 重入菜单焦点定位 cursor=14 vs cursor=15
    uc.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=0x0803BC0C, end=0x0803BC0C)
    uc.reg_write(UC_ARM_REG_R5, UIB7C)
    uc.reg_write(UC_ARM_REG_R7, RAM_MENU_CURSOR)
    uc.mem_write(RAM_MENU_CURSOR, bytes([14]))
    focus14 = _call(uc, sent, 0x0803BC04)
    uc.mem_write(RAM_MENU_CURSOR, bytes([15]))
    focus15 = _call(uc, sent, 0x0803BC04)

    # 3) 中英文标题刷新 (0x0803E176)
    titles = {}
    for lang_name, lval in (("cn", 0), ("en", 1)):
        uc.mem_write(SETTINGS_ADDR + 0x0C, bytes([lval]))
        sp = 0x1000DF00
        uc.mem_write(sp, struct.pack("<6I", 0, 0, 0, 0, 0, sent))
        _call(uc, sent, 0x0803E176, sp=sp)
        titles[lang_name] = texts.get(OBJ_TITLE, "")

    # 4) 中英文值刷新 (0x0803840E)
    vals = {}
    k_states = (0, 1, 2) if anti_replay else (0, 1)
    for lang_name, lval in (("cn", 0), ("en", 1)):
        for kval in k_states:
            uc.mem_write(SETTINGS_ADDR + 0x0C, bytes([lval]))
            uc.mem_write(SETTINGS_ADDR + MODE_OFFSET, bytes([kval]))
            sp = 0x1000DF00
            uc.mem_write(sp, struct.pack("<10I", 0, 0, 0, 0, 0, 0, 0, 0, 0, sent))
            _call(uc, sent, 0x0803840E, sp=sp)
            vals[(lang_name, kval)] = (texts.get(OBJ_VAL, ""), colors.get(OBJ_VAL))

    # 5) 点击第 16 项循环 0 -> 1 -> (2 ->) 0（同时清除 ATK 告警）
    uc.mem_write(SETTINGS_ADDR + 0x0C, b"\x00")
    uc.mem_write(SETTINGS_ADDR + MODE_OFFSET, b"\x00")
    uc.mem_write(RAM_MENU_EDIT, b"\x01")
    uc.mem_write(RAM_ATK_ALARM, b"\x01")
    clicks = []
    for _ in range(3 if anti_replay else 2):
        sp = 0x1000DF00
        uc.mem_write(sp, struct.pack("<6I", 0, 0, 0, 0, 0, sent))
        uc.reg_write(UC_ARM_REG_R4, OBJ_BTN15)
        uc.reg_write(UC_ARM_REG_R5, 0)
        uc.reg_write(UC_ARM_REG_R6, 0x2000030C)
        uc.reg_write(UC_ARM_REG_R7, UI40C)
        uc.reg_write(UC_ARM_REG_R8, RAM_HEAD_SUB)
        _call(uc, sent, 0x0801888A, {0: 0x2000C038}, sp=sp)
        clicks.append((
            uc.mem_read(SETTINGS_ADDR + MODE_OFFSET, 1)[0],
            uc.mem_read(RAM_MENU_CURSOR, 1)[0],
            uc.mem_read(RAM_MENU_EDIT, 1)[0],
            texts.get(OBJ_VAL, ""),
        ))
    atk_after_click = uc.mem_read(RAM_ATK_ALARM, 1)[0]

    return {
        "create": log_create,
        "handles": saved_handles,
        "prev_val": prev_val_saved,
        "focus": (focus14, focus15),
        "titles": titles,
        "vals": vals,
        "clicks": clicks,
        "atk_after_click": atk_after_click,
    }


def _query_home_key(patched: bytes, anti_replay: bool = True) -> dict:
    """在 Unicorn 里执行 0x08037332 创建与 0x08036754 周期刷新，验证顶部独立 KEY/AR/ATK 徽标。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
        UC_ARM_REG_R4, UC_ARM_REG_R6, UC_ARM_REG_R9, UC_ARM_REG_PC, UC_ARM_REG_LR,
    )
    uc, sent = _make_uc(patched)
    SB_OBJ = 0x2000C900
    WARN_OBJ = 0x2000C950
    KEY_OBJ = 0x2000C999
    uc.mem_write(0x2000038C + 0x50, struct.pack("<I", WARN_OBJ))

    rec = {"warn_pos": None, "font": None, "color": None, "align": None, "text": None}

    def h_create(_uc, _a, _s, _u):
        _uc.reg_write(UC_ARM_REG_R0, KEY_OBJ)
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_valid(_uc, _a, _s, _u):
        _uc.reg_write(UC_ARM_REG_R0, 1)
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_color(_uc, _a, _s, _u):
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_set_color(_uc, _a, _s, _u):
        rec["color"] = _uc.reg_read(UC_ARM_REG_R1)
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_set_font(_uc, _a, _s, _u):
        rec["font"] = _uc.reg_read(UC_ARM_REG_R1)
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_set_pos(_uc, _a, _s, _u):
        if _uc.reg_read(UC_ARM_REG_R0) == WARN_OBJ:
            rec["warn_pos"] = (_uc.reg_read(UC_ARM_REG_R1), _uc.reg_read(UC_ARM_REG_R2))
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_align(_uc, _a, _s, _u):
        rec["align"] = (
            _uc.reg_read(UC_ARM_REG_R1), _uc.reg_read(UC_ARM_REG_R2), _uc.reg_read(UC_ARM_REG_R3)
        )
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_text(_uc, _a, _s, _u):
        raw = bytes(_uc.mem_read(_uc.reg_read(UC_ARM_REG_R1), 32))
        rec["text"] = raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, h_create, begin=FN_LV_LABEL_CREATE, end=FN_LV_LABEL_CREATE)
    uc.hook_add(UC_HOOK_CODE, h_valid, begin=FN_LV_OBJ_VALID, end=FN_LV_OBJ_VALID)
    uc.hook_add(UC_HOOK_CODE, h_color, begin=FN_LV_COLOR, end=FN_LV_COLOR)
    uc.hook_add(UC_HOOK_CODE, h_set_color, begin=FN_LV_SET_COLOR, end=FN_LV_SET_COLOR)
    uc.hook_add(UC_HOOK_CODE, h_set_font, begin=FN_LV_SET_FONT, end=FN_LV_SET_FONT)
    uc.hook_add(UC_HOOK_CODE, h_set_pos, begin=FN_LV_SET_POS, end=FN_LV_SET_POS)
    uc.hook_add(UC_HOOK_CODE, h_align, begin=FN_LV_OBJ_ALIGN, end=FN_LV_OBJ_ALIGN)
    uc.hook_add(UC_HOOK_CODE, h_text, begin=FN_LV_LABEL_TEXT, end=FN_LV_LABEL_TEXT)

    # 1) 创建时 KEY=1
    uc.mem_write(SETTINGS_ADDR + MODE_OFFSET, b"\x01")
    uc.mem_write(RAM_ATK_ALARM, b"\x00")
    sp = 0x1000DF00
    uc.mem_write(sp, struct.pack("<8I", 0, 0, 0, 0, 0, 0, 0, sent))
    uc.reg_write(UC_ARM_REG_R4, 0x2000038C)
    uc.reg_write(UC_ARM_REG_R9, SB_OBJ)
    _call(uc, sent, 0x08037332, sp=sp)
    created_lbl = struct.unpack_from("<I", uc.mem_read(RAM_HOME_KEY_LBL, 4))[0]
    created_text = rec["text"]
    created_color = rec["color"]

    # 2) 周期刷新 0x08036754：KEY 1 -> 0 -> 1 -> 2 (AR) -> ATK
    ui_state = 0x2000B000
    uc.mem_write(ui_state, bytes([0, 0, 0, 0]))
    uc.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=0x0803675A, end=0x0803675A)

    def _poll(kval: int, atk: int = 0) -> tuple[str, int]:
        uc.mem_write(SETTINGS_ADDR + MODE_OFFSET, bytes([kval]))
        uc.mem_write(RAM_ATK_ALARM, bytes([atk]))
        uc.reg_write(UC_ARM_REG_R4, ui_state)
        uc.reg_write(UC_ARM_REG_R6, ui_state + 0x20)
        _call(uc, sent, 0x08036754)
        return rec["text"], rec["color"]

    poll_off = _poll(0, 0)
    poll_on = _poll(1, 0)
    poll_ar = _poll(2, 0) if anti_replay else None
    poll_atk = _poll(2, 1) if anti_replay else None

    return {
        "lbl": created_lbl,
        "warn_pos": rec["warn_pos"],
        "font": rec["font"],
        "color": created_color,
        "align": rec["align"],
        "created_text": created_text,
        "poll_off": poll_off,
        "poll_on": poll_on,
        "poll_ar": poll_ar,
        "poll_atk": poll_atk,
    }


def _query_antireplay_e2e(patched: bytes, key: int, power: int = 0x64) -> dict:
    """在 Unicorn 里全链路真机执行 3 层抗重放：LVGL 后备字库 / CC2500 白化+频偏+PKTLEN=12 / 0x1A 封堵 / SPECK-64/128 滚动码+重放拦截+双帧重同步+ATK。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R7,
        UC_ARM_REG_PC, UC_ARM_REG_LR,
    )
    uc, sent = _make_uc(patched)

    # 1) 真实调用固件 LVGL 引擎 lv_font_get_glyph_dsc (0x0802C252) & lv_font_get_bitmap_fmt_txt (0x0802C21C) 解析 "抗重放"
    lvgl_glyphs = {}
    for ch in "抗重放":
        out_dsc = 0x2000E000
        uc.mem_write(out_dsc, b"\x00" * 32)
        ok = _call(uc, sent, FN_LV_GET_GLYPH_DSC, {0: FONT_MENU_23, 1: out_dsc, 2: ord(ch), 3: 0})
        rfont, adv_w, bw, bh, _ox, _oy, flags = struct.unpack("<IHHHhhB", bytes(uc.mem_read(out_dsc, 15)))
        bmp_ptr = _call(uc, sent, FN_LV_GET_BITMAP_FMT, {0: rfont, 1: ord(ch)})
        lvgl_glyphs[ch] = (ok, rfont == COLOR_DUP_CAVE_ADDR, adv_w, bw, bh, flags & 0xF, (flags >> 4) & 1, bmp_ptr != 0)

    # 2) CC2500 write_reg (PKTLEN=12, PKTCTRL0|=0x40, PKTLEN=1 封堵) + set_channel (密钥频偏)
    uc_rf, sent_rf = _make_uc(patched)
    writes: list[tuple[int, int]] = []

    def h_burst(_uc, _a, _s, _u):
        reg = _uc.reg_read(UC_ARM_REG_R0) & 0x3F
        val = _uc.mem_read(_uc.reg_read(UC_ARM_REG_R1), 1)[0]
        writes.append((reg, val))
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    def h_skip(_uc, _a, _s, _u):
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc_rf.hook_add(UC_HOOK_CODE, h_burst, begin=FN_CC2500_WRITE_BURST, end=FN_CC2500_WRITE_BURST)
    for fn in (HELPER_DELAY, HELPER_STROBE):
        uc_rf.hook_add(UC_HOOK_CODE, h_skip, begin=fn, end=fn)

    def _probe_cc(kmode: int) -> dict:
        writes.clear()
        uc_rf.mem_write(SETTINGS_ADDR + MODE_OFFSET, bytes([kmode]))
        _call(uc_rf, sent_rf, HELPER_REG_WRITE, {0: 0x06, 1: 4})
        pkt4 = writes[-1]
        _call(uc_rf, sent_rf, HELPER_REG_WRITE, {0: 0x06, 1: 1})  # 模拟 0x1A 极速盲闪写 PKTLEN=1
        pkt1 = writes[-1]
        _call(uc_rf, sent_rf, HELPER_REG_WRITE, {0: 0x08, 1: 0})
        pktctrl = writes[-1]
        writes.clear()
        _call(uc_rf, sent_rf, FN_CC2500_SET_CH, {0: 6})           # CH7 (0-based 6)
        fd = dict(writes)
        return {"pkt4": pkt4, "pkt1": pkt1, "pktctrl": pktctrl, "freq": (fd[0x0D], fd[0x0E], fd[0x0F])}

    cc_off = _probe_cc(0)
    cc_ar = _probe_cc(2)

    # 3) 0x1A 盲闪门控 (0x08017492)
    def _probe_1a(kmode: int) -> int:
        uc_g, s_g = _make_uc(patched)
        uc_g.mem_write(SETTINGS_ADDR + MODE_OFFSET, bytes([kmode]))
        uc_g.mem_write(0x20000042, bytes([0x1A]))
        hit = [0]
        for target in (0x08017498, 0x080174B8):
            uc_g.hook_add(UC_HOOK_CODE, lambda u, a, s, _, t=target: (hit.__setitem__(0, t), u.emu_stop()),
                          begin=target, end=target)
        uc_g.reg_write(UC_ARM_REG_R7, 0x20000042)
        _call(uc_g, s_g, 0x08017492)
        return hit[0]

    gate_1a_off = _probe_1a(1)
    gate_1a_ar = _probe_1a(2)

    # 4) 12B SPECK-64/128 RX 端到端真机验签（对接 antireplay.pack_secure_frame）
    uc_rx, sent_rx = _make_uc(patched)
    uc_rx.mem_write(RAM_RF_CH, bytes([6]))      # CH7 -> channel=7
    uc_rx.mem_write(RAM_RF_ID, bytes([5]))      # ID=5
    fifo_box = [b""]

    def h_read_rx(_uc, _a, _s, _u):
        dst = _uc.reg_read(UC_ARM_REG_R0)
        n = _uc.reg_read(UC_ARM_REG_R1)
        data = fifo_box[0][:n]
        assert len(data) == n, "FIFO len mismatch: want %d got %d" % (n, len(data))
        _uc.mem_write(dst, data)
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc_rx.hook_add(UC_HOOK_CODE, h_read_rx, begin=FN_CC2500_READ_RX, end=FN_CC2500_READ_RX)
    uc_rx.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=0x080174A0, end=0x080174A0)

    def _feed_rx(kmode: int, raw_frame: bytes) -> tuple[bytes, int]:
        uc_rx.mem_write(SETTINGS_ADDR + MODE_OFFSET, bytes([kmode]))
        uc_rx.mem_write(RAM_RF_RXBUF, b"\xAA\xAA\xAA\xAA")
        fifo_box[0] = raw_frame
        _call(uc_rx, sent_rx, 0x08017498)
        return bytes(uc_rx.mem_read(RAM_RF_RXBUF, 4)), uc_rx.mem_read(RAM_ATK_ALARM, 1)[0]

    p_fire = bytes([0xD5, 0x09, 0x00, 0x00])
    p_pwr = bytes([0xA9, 0x0A, 0xD1, power])
    f1 = antireplay.pack_secure_frame(key, p_fire, ctr=10, tx_id=0, channel=7, rf_id=5)
    f_bad = bytes([f1[0] ^ 1]) + f1[1:]
    f_tx1 = antireplay.pack_secure_frame(key, p_pwr, ctr=5, tx_id=1, channel=7, rf_id=5)
    f_far1 = antireplay.pack_secure_frame(key, p_fire, ctr=5000, tx_id=0, channel=7, rf_id=5)
    f_far2 = antireplay.pack_secure_frame(key, p_pwr, ctr=5001, tx_id=0, channel=7, rf_id=5)

    rx_valid = _feed_rx(2, f1)
    rx_replay = _feed_rx(2, f1)                 # 重放 f1 -> 拦截 + ATK=1
    uc_rx.mem_write(RAM_ATK_ALARM, b"\x00")
    rx_badmac = _feed_rx(2, f_bad)              # 篡改 1 bit -> 拦截 + ATK=1
    uc_rx.mem_write(RAM_ATK_ALARM, b"\x00")
    rx_tx1 = _feed_rx(2, f_tx1)                 # 机位 TX_ID=1 独立计数 -> 通过
    rx_far1 = _feed_rx(2, f_far1)               # 超出 4096 窗口第 1 帧 -> 静默挂起 (0000, ATK=0)
    rx_far2 = _feed_rx(2, f_far2)               # 紧邻第 2 帧 ctr=5001 -> 双帧重同步通过!
    rx_plain = _feed_rx(1, p_fire)              # 抗重放关闭 -> 4B 明文透传

    return {
        "lvgl_glyphs": lvgl_glyphs,
        "cc_off": cc_off,
        "cc_ar": cc_ar,
        "gate_1a": (gate_1a_off, gate_1a_ar),
        "rx_valid": rx_valid,
        "rx_replay": rx_replay,
        "rx_badmac": rx_badmac,
        "rx_tx1": rx_tx1,
        "rx_far1": rx_far1,
        "rx_far2": rx_far2,
        "rx_plain": rx_plain,
    }


def _query_version_912(patched: bytes) -> dict:
    """在 Unicorn 里执行设备信息（EN/CN）与主菜单第 15 项版本号格式化，确认输出 V9.1.2。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4,
        UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_SP, UC_ARM_REG_PC, UC_ARM_REG_LR,
    )

    def _run_fmt(entry: int, stop_va: int, lang: int, r4_v: int = 0) -> str:
        uc, sent = _make_uc(patched)
        uc.mem_write(SETTINGS_ADDR + 0x0C, bytes([lang]))
        if r4_v:
            uc.mem_write(r4_v + 0x14, struct.pack("<I", 0x2000D000))
        got = []

        def h_fmt(_uc, _a, _s, _u):
            fmt = bytes(_uc.mem_read(_uc.reg_read(UC_ARM_REG_R1), 40)).split(b"\x00", 1)[0].decode("utf-8")
            a0 = _uc.reg_read(UC_ARM_REG_R2)
            a1 = _uc.reg_read(UC_ARM_REG_R3)
            a2 = struct.unpack_from("<I", _uc.mem_read(_uc.reg_read(UC_ARM_REG_SP), 4))[0]
            got.append(fmt % (a0, a1, a2))
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

        uc.hook_add(UC_HOOK_CODE, h_fmt, begin=FN_LV_LABEL_FMT, end=FN_LV_LABEL_FMT)
        uc.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=stop_va, end=stop_va)
        uc.reg_write(UC_ARM_REG_R6, SETTINGS_ADDR)
        uc.reg_write(UC_ARM_REG_R7, 0x2000D000)
        if r4_v:
            uc.reg_write(UC_ARM_REG_R4, r4_v)
        _call(uc, sent, entry)
        return got[0] if got else ""

    return {
        "dev_en": _run_fmt(0x0803ACC6, 0x0803ACE0, lang=1),
        "dev_cn": _run_fmt(0x0803ACC6, 0x0803ACE0, lang=0),
        "menu": _run_fmt(0x080383E0, 0x080383F0, lang=1, r4_v=0x20000B7C),
    }


def _query_rf_rx_power(patched: bytes, site_va: int, rf_code: int,
                       mode_flags: int = 0x01, head: int = 1, sub: int = 0) -> tuple[int, int]:
    """在 Unicorn 里执行 2.4G RF 0xA9 远程功率接收（0x08016C00 / 0x08017C8A 含后续 clamp_power）。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_R2
    uc, sent = _make_uc(patched)
    uc.mem_write(RAM_MODE_FLAGS, bytes([mode_flags & 0xFF]))
    uc.mem_write(RAM_HEAD_TYPE, bytes([head & 0xFF]))
    uc.mem_write(RAM_HEAD_SUB, bytes([sub & 0xFF]))
    uc.mem_write(RAM_SLAVE_HSS, b"\x00")
    uc.mem_write(SETTINGS_ADDR + 1, b"\x00")
    uc.mem_write(0x20000008, b"\x01")            # 无线接收开启
    uc.mem_write(RAM_M_POWER, b"\x14")
    uc.mem_write(OD11_FLAG_ADDR, b"\x00")
    stop_va = site_va + 0x14                     # bl 0x080147b8 之后
    uc.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=stop_va, end=stop_va)
    uc.reg_write(UC_ARM_REG_R2, rf_code & 0xFF)
    _call(uc, sent, site_va)
    return uc.mem_read(RAM_M_POWER, 1)[0], uc.mem_read(OD11_FLAG_ADDR, 1)[0]


def _query_led_flash_mode(patched: bytes, target_pct: int = 75) -> dict:
    """在 Unicorn 里完整测试 Flash 造型灯模式（菜单文本 / 空闲归0% / 引闪恢复目标% / 结束归0%）。"""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import (
        UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6,
        UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R10, UC_ARM_REG_PC, UC_ARM_REG_LR,
    )
    uc, sent = _make_uc(patched)

    # 1) 测试 Menu EN (0x08038132/0x0803835E) & Menu CN (0x08038238/0x080382D4) 全三态 (0=Cont/持续, 1=Inter/闪灭, 2=Flash/闪光)
    menu_texts = {}
    for lang, hook_va, cont_va, ret_va in (
        ("en", 0x08038132, 0x0803835E, 0x08038138),
        ("cn", 0x08038238, 0x080382D4, 0x0803823E),
    ):
        for mval in (0, 1, 2):
            uc_m, s_m = _make_uc(patched)
            uc_m.mem_write(SETTINGS_ADDR + 4, bytes([mval]))
            got = []

            def h_txt(_uc, _a, _s, _u, box=got):
                raw = bytes(_uc.mem_read(_uc.reg_read(UC_ARM_REG_R1), 24))
                box.append(raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace"))
                _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

            def h_done(_uc, _a, _s, _u):
                _uc.emu_stop()

            uc_m.hook_add(UC_HOOK_CODE, h_txt, begin=FN_LV_LABEL_TEXT, end=FN_LV_LABEL_TEXT)
            uc_m.hook_add(UC_HOOK_CODE, h_done, begin=ret_va, end=ret_va)
            uc_m.reg_write(UC_ARM_REG_R5, SETTINGS_ADDR)
            uc_m.reg_write(UC_ARM_REG_R0, 0x20009000)
            _call(uc_m, s_m, cont_va if mval == 0 else hook_va)
            menu_texts[(lang, mval)] = got[0] if got else ""

    # 2) 配置 LED Flash 模式：settings[4]=2, 开关开启, mod_mode=1(Pct), target=75%, H200II(sub=6)
    TIM_OBJ = 0x2000E100
    TIM_OBJ2 = 0x2000E200
    TIM_OBJ3 = 0x2000E300
    uc.mem_write(0x20000804, struct.pack("<I", TIM_OBJ))
    uc.mem_write(0x2000084C, struct.pack("<I", TIM_OBJ2))
    uc.mem_write(0x20000924, struct.pack("<I", TIM_OBJ3))
    uc.mem_write(SETTINGS_ADDR + 4, bytes([2]))
    uc.mem_write(RAM_MOD_MODE, bytes([1]))
    uc.mem_write(RAM_MOD_PCT, bytes([target_pct]))
    uc.mem_write(RAM_LAMP_SW, bytes([0x04]))
    uc.mem_write(RAM_HEAD_TYPE, bytes([1]))
    uc.mem_write(RAM_HEAD_SUB, bytes([6]))
    uc.mem_write(RAM_HEAD_STATE + 6, bytes([1]))  # head attached
    uc.mem_write(0x200001CF, bytes([1]))           # flash tube mode

    # 桩掉 LED head 通信耗时子函数 0x08011F86 与 0x08011D4C
    def h_skip(_uc, _a, _s, _u):
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    for stub in (0x08011F86, 0x08011D4C, 0x08013870):
        uc.hook_add(UC_HOOK_CODE, h_skip, begin=stub, end=stub)

    # A. 空闲 mtask 两次 -> 输出保持 0%，target_pct 不变
    uc.mem_write(RAM_FLASHING, b"\x00")
    _call(uc, sent, FN_MTASK)
    idle_ccr1 = struct.unpack_from("<I", uc.mem_read(TIM_OBJ + 0x34, 4))[0]
    idle_head6 = struct.unpack_from("<H", uc.mem_read(RAM_HEAD6_LED, 2))[0]
    idle_target = uc.mem_read(RAM_MOD_PCT, 1)[0]

    # B. 引闪分发器 #1 (0x0800F3E2 -> 0x0800F400) -> 瞬间恢复目标亮度
    uc.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=0x0800F400, end=0x0800F400)
    _call(uc, sent, 0x0800F3E2)
    fire1_flashing = uc.mem_read(RAM_FLASHING, 1)[0]
    fire1_head6 = struct.unpack_from("<H", uc.mem_read(RAM_HEAD6_LED, 2))[0]
    # 再测标准头 (head_sub=0 -> PWM CCR1)
    uc.mem_write(RAM_HEAD_SUB, b"\x00")
    uc.mem_write(RAM_HEAD_STATE + 6, b"\x00")
    uc.mem_write(RAM_FLASHING, b"\x00")
    uc.mem_write(TIM_OBJ + 0x34, b"\x00\x00\x00\x00")
    uc2, s2 = _make_uc(patched)
    uc2.mem_write(0x20000804, struct.pack("<I", TIM_OBJ))
    uc2.mem_write(0x2000084C, struct.pack("<I", TIM_OBJ2))
    uc2.mem_write(SETTINGS_ADDR + 4, bytes([2]))
    uc2.mem_write(RAM_MOD_MODE, bytes([1]))
    uc2.mem_write(RAM_MOD_PCT, bytes([target_pct]))
    uc2.mem_write(RAM_LAMP_SW, bytes([0x04]))
    uc2.mem_write(RAM_HEAD_TYPE, bytes([1]))
    uc2.mem_write(RAM_HEAD_SUB, bytes([0]))
    uc2.mem_write(RAM_HEAD_STATE + 6, bytes([0]))
    uc2.mem_write(RAM_HEAD_STATE + 3, bytes([2]))
    uc2.mem_write(0x200001CF, bytes([1]))
    for stub in (0x08011F86, 0x08011D4C, 0x08013870):
        uc2.hook_add(UC_HOOK_CODE, h_skip, begin=stub, end=stub)
    _call(uc2, s2, FN_MTASK)
    uc2.hook_add(UC_HOOK_CODE, lambda u, a, s, _: u.emu_stop(), begin=0x0801A13E, end=0x0801A13E)
    _call(uc2, s2, 0x0801A120)
    fire2_flashing = uc2.mem_read(RAM_FLASHING, 1)[0]
    fire2_ccr1 = struct.unpack_from("<I", uc2.mem_read(TIM_OBJ + 0x34, 4))[0]

    # C. 闪光结束 FN_END_FLASH (0x08014F58) -> 立刻归 0%，仍保留 target_pct
    _call(uc, sent, FN_END_FLASH)
    end_flashing = uc.mem_read(RAM_FLASHING, 1)[0]
    end_ccr1 = struct.unpack_from("<I", uc.mem_read(TIM_OBJ + 0x34, 4))[0]
    end_head6 = struct.unpack_from("<H", uc.mem_read(RAM_HEAD6_LED, 2))[0]
    end_target = uc.mem_read(RAM_MOD_PCT, 1)[0]

    return {
        "menu": menu_texts,
        "idle": (idle_ccr1, idle_head6, idle_target),
        "fire1": (fire1_flashing, fire1_head6),
        "fire2": (fire2_flashing, fire2_ccr1),
        "end": (end_flashing, end_ccr1, end_head6, end_target),
    }


def _verify_modeling_cct(patched: bytes, check) -> None:
    """从两路完整的 A9 分组入口执行，包含 D3 的关闭、暂存和恢复。"""
    from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP

    for entry in (RF1_RX_FN, RF2_RX_FN):
        uc, sent = _make_uc(patched)
        uc.mem_write(RAM_RF_GROUP, b"\x0a")
        uc.mem_write(RAM_MOD_PCT, b"\x2d")
        uc.mem_write(RAM_RF_UNKNOWN, b"\x00")
        uc.mem_write(0x20000042, b"\x00")

        def receive(cmd: int, value: int, group: int = 10) -> bool:
            _call(uc, sent, entry, {0: group, 1: cmd, 2: value})
            return uc.reg_read(UC_ARM_REG_PC) == sent and uc.reg_read(UC_ARM_REG_SP) == 0x1000E000

        def cct(wire: int, expected: int, group: int = 10) -> bool:
            # 检查整个原版状态区，防止 D8 意外改动亮度、模式、功率或未知指令标志。
            before = uc.mem_read(0x20000000, 0x708)
            before[RAM_MOD_CCT - 0x20000000] = expected
            return receive(0xD8, wire, group) and uc.mem_read(0x20000000, 0x708) == before

        tag = f"造型灯 RF @0x{entry:08X}"
        for head, sub in ((1, 6), (3, 7)):
            uc.mem_write(RAM_HEAD_TYPE, bytes([head]))
            uc.mem_write(RAM_HEAD_SUB, bytes([sub]))
            for mode in (1, 2):
                uc.mem_write(RAM_MOD_MODE, bytes([mode]))
                check(all(cct(k, k - 28) for k in range(28, 61))
                      and cct(18, 0) and cct(100, 32) and cct(42, 14, 0x50)
                      and cct(60, 14, 11) and cct(17, 14) and cct(101, 14) and cct(255, 14),
                      f"{tag} 灯头 {sub} 模式 {mode}，33 档、限幅、广播、异组和非法值")
                check(receive(0xD3, 0) and uc.mem_read(RAM_MOD_MODE, 1)[0] == 0
                      and cct(32, 4) and receive(0xD3, 1)
                      and uc.mem_read(RAM_MOD_MODE, 1)[0] == mode
                      and uc.mem_read(RAM_MOD_PCT, 1)[0] == 45 and uc.mem_read(RAM_MOD_CCT, 1)[0] == 4,
                      f"{tag} 灯头 {sub} D3 关灯时调温不点亮，重新开启恢复模式 {mode} 和亮度")
        uc.mem_write(RAM_HEAD_SUB, b"\x03")
        uc.mem_write(RAM_MOD_CCT, b"\x0c")
        check(cct(60, 12) and receive(0xD9, 40) and uc.mem_read(RAM_RF_UNKNOWN, 1)[0] == 1,
              f"{tag} 旧灯头忽略 D8，其他未知命令沿用原版处理")


def _verify_8192(patched: bytes, check) -> None:
    """仿真普通 M 新增的全部 30 个码值。输出是计时参数，不能代替测光。"""
    limit = ext_8192.PWR_MIN_8192
    codes = range(101, limit + 1)
    # 原有检测逻辑在 0x0800FD2E 映射 6 -> 1、7 -> 3，0x08039EA8 按子型号显示名称。
    for head, sub, name in ((1, 6, "H200 II"), (3, 7, "H200J II"), (1, 1, "H200"),
                            (2, 2, "H200R"), (3, 3, "H200J")):
        if head == 1:
            coeff, stops = 1175000, [41, 35, 28, 22]
        else:
            coeff, stops = 972000, [50, 42, 34, 27]
        samples = [_query_pulse(patched, i, 0, head=head, sub=sub) for i in range(100, limit + 1)]
        pulses = [p for p, _, _ in samples]
        check(pulses[::10] == stops and pulses == sorted(pulses, reverse=True)
              and all(0 < p == scaled <= stops[0] and t == coeff // p <= 65535
                      for p, scaled, t in samples),
              f"M 灯头 {name} 从 1/1024 至 1/8192 整档脉宽 {pulses[::10]} µs，t0.1 未溢出")

    invalid = [dict(head=0), dict(head=4), dict(sub=5), dict(mode_flags=0),
               dict(mode_flags=2), dict(mode_flags=0x11), dict(slave_hss=1), dict(color=1)]
    check(all(_query_pulse(patched, limit, 0, **kw) == (0, 0, 0) for kw in invalid)
          and all(_query_pulse(patched, i, 0) == (0, 0, 0) for i in (131, 254, 255)),
          "非普通 M、特殊灯头、无效值和 OFF 不生成实验脉冲")
    check(all(_dial_step(patched, i - 1, 0, "dec") == (i, 0)
              and _dial_step(patched, i, 0, "inc") == (i - 1, 0) for i in codes)
          and _dial_step(patched, 120, 0, "dec", speed=2) == (130, 0)
          and _dial_step(patched, 130, 0, "inc", speed=2) == (120, 0)
          and _dial_step(patched, 129, 0, "dec", speed=2) == (130, 0),
          "拨轮慢转双向连续，快转整档，越界保持 1/8192")
    caps = [(dict(head=4), 80), (dict(mode_flags=0x11), limit), (dict(slave_hss=1), limit),
            (dict(color=1), 80), (dict(head=2, color=1), 90), (dict(head=3, color=1), 90)]
    check(all(_dial_step(patched, limit, 0, "dec", **kw) == (cap, 0) for kw, cap in caps),
          "特殊灯头、HSS、从机 HSS 和恒色温限制生效")
    for site in (0x08016C00, 0x08017C8A):
        check(all(_query_rf_rx_power(patched, site, i) == (i, 0) for i in codes)
              and _query_rf_rx_power(patched, site, 131) == (limit, 0)
              and _query_rf_rx_power(patched, site, limit, mode_flags=0x11) == (limit, 0),
              f"RF 0xA9 @0x{site:08X} 收到 101..130，含 0x80..0x82 与 HSS 限幅")

    bad_labels = []
    for i in codes:
        f = _query_fmt_power(patched, i, 0)
        d = _query_fmt_power(patched, i, 0, decimal=1)
        den = str(1 << ((i + 9) // 10))
        rem = (-i) % 10
        width = _font_str_width(patched, FONT_DENOM_27W, den)
        left = 107 - width / 2 - 17 - _font_str_width(patched, FONT_NUM_27, "1")
        right = 107 + width / 2 + 8 + _font_str_width(patched, FONT_NUM_27, f"0.{rem}")
        if not (f["num"] == "1" and f["slash"] == "/" and f["denom"] == den
                and f["dec"] == (f"0.{rem}" if rem else "") and left >= 4 and right <= 236
                and d["denom"] == f"-{(i - 100) // 10}.{i % 10}"
                and not (d["num"] or d["slash"] or d["dec"])
                and d["denom_font"] == f["denom_font"] == FONT_DENOM_27W):
            bad_labels.append(i)
    check(not bad_labels, f"分数和负小数显示、字号与 240px 边界，异常码值 {bad_labels}")


def _verify_hss_m(patched: bytes, limit: int, check) -> None:
    """Run the HSS selector on all supported heads, without driving hardware."""
    uc, sent = _make_uc(patched)
    uc.mem_write(RAM_MODE_FLAGS, b"\x11")
    for head, sub in ((1, 1), (1, 6), (2, 2), (3, 3), (3, 7)):
        uc.mem_write(RAM_HEAD_TYPE, bytes([head]))
        uc.mem_write(RAM_HEAD_SUB, bytes([sub]))
        changes = []
        intact = True
        for code in range(limit + 1):
            uc.mem_write(RAM_M_POWER, bytes([code]))
            _call(uc, sent, 0x0800FF58)
            compare = struct.unpack("<H", uc.mem_read(HSS_COMPARE, 2))[0]
            period = struct.unpack("<H", uc.mem_read(HSS_PERIOD, 2))[0]
            if code <= 70:
                off = _off(HSS_TABLE) + int(head != 1) * HSS_STRIDE + 2 * (80 - code)
                intact &= (period << 10 | compare) == struct.unpack_from("<H", patched, off)[0]
            if code >= 70:
                intact &= period == 40 and HSS_M_FLOOR <= compare <= HSS_M_ANCHOR
                changes.append(compare)
        check(intact and changes == sorted(changes, reverse=True)
              and changes[::10] == [42, 40, 39, 37, 35, 34, 32][:(limit - 70)//10 + 1],
              f"HSS M 灯头 {head}/{sub} 原有范围不变，低档比较值 {changes[::10]}，周期保持 40")
    for site in (0x08016C00, 0x08017C8A):
        codes = (70, 71, 80, 90, limit - 1, limit, 0xFF)
        check(all(_query_rf_rx_power(patched, site, code, mode_flags=0x11) == (code, 0)
                  for code in codes), f"HSS M 无线功率与 OFF @0x{site:08X}")
    check(all(_dial_step(patched, 70, 0, "dec", **kw) == (71, 0)
              and _dial_step(patched, limit, 0, "dec", **kw) == (limit, 0)
              and _dial_step(patched, limit, 0, "inc", **kw) == (limit - 1, 0)
              for kw in (dict(mode_flags=0x11), dict(slave_hss=1))),
          "HSS M 拨轮跨过 1/128，最低档双向限幅")
    check(all(_dial_step(patched, 70, 0, "dec", mode_flags=0x11, **kw) == (70, 0)
              for kw in (dict(head=4), dict(sub=5), dict(color=1))),
          "HSS 的特殊灯头与恒色温限制保留")
    check(all(_query_fmt_power(patched, code, 0, mode_flags=0x11).get("denom") == str(1 << (code//10))
              for code in range(70, limit + 1, 10)), "HSS M 分母未回写 1/128")


def _verify_power_indices(patched: bytes, limit: int, check) -> None:
    """运行实际的加载、查表和触发入口，拦在输出动作之前。"""
    from unicorn.arm_const import (
        UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP, UC_ARM_REG_R0, UC_ARM_REG_R1,
        UC_ARM_REG_R7, UC_ARM_REG_R10,
    )

    uc, sent = _make_uc(patched)

    def run_to(site: int, stop: int) -> bool:
        uc.reg_write(UC_ARM_REG_SP, 0x1000E000)
        uc.reg_write(UC_ARM_REG_LR, sent)
        uc.emu_start(site | 1, stop, count=64)
        return uc.reg_read(UC_ARM_REG_PC) == stop

    uc.mem_write(RAM_MODE_FLAGS, b"\x01")
    uc.mem_write(RAM_HEAD_TYPE, b"\x01")
    bounds = (0, 70, 80, 89, 90, 91, 100, 101, 110, 120, 127, 128, 129, 130, 131, 254, 255)
    for site, link in PROP_CALLERS:
        good = True
        for code in bounds:
            uc.mem_write(RAM_M_POWER, bytes([code]))
            good &= (run_to(site, 0x0801203A)
                     and uc.reg_read(UC_ARM_REG_LR) == (site + 5 if link else sent)
                     and uc.mem_read(RAM_PROP_INDEX, 1)[0] == min(code, 90)
                     and uc.reg_read(UC_ARM_REG_R0) == patched[_off(PROP_LUT_ADDR) + min(code, 90)]
                     and uc.mem_read(RAM_M_POWER, 1)[0] == code)
        check(good, f"热累计 @0x{site:08X} 索引保持 0..90，保留 M 值和原返回地址")

    eeprom_ok = color_ok = prop_ok = hss_ok = True
    for code in bounds:
        uc.mem_write(RAM_M_POWER, bytes([code, 130]))
        eeprom_ok &= (run_to(0x080177CC, 0x080177E4)
                      and uc.mem_read(RAM_M_POWER, 2) == bytes([code if code <= limit else 90, 90]))
        uc.reg_write(UC_ARM_REG_R7, code)
        color_ok &= (run_to(0x0800F4FA, 0x0800F504)
                     and uc.mem_read(RAM_PROP_CACHE, 1)[0] == max(0, 90 - code))
        for site, stop, reg in ((0x08014D50, 0x08014D5E, UC_ARM_REG_R0),
                                (0x08014E3C, 0x08014E4A, UC_ARM_REG_R1)):
            uc.reg_write(UC_ARM_REG_R10, code)
            idx = patched[_off(PROP_LUT_ADDR) + min(code, 90)]
            prop_ok &= (run_to(site, stop) and uc.mem_read(RAM_PROP_CACHE, 1)[0] == idx
                        and uc.reg_read(reg) == patched[_off(PROP_PCT_ADDR) + idx])
        uc.mem_write(RAM_M_POWER, bytes([code]))
        uc.mem_write(RAM_PROP_CACHE, b"\xff")
        _call(uc, sent, 0x0800FF58)
        expected = 255 if code == 255 else (80 - code if code <= 70 else 0 if code <= limit else 10)
        hss_ok &= uc.mem_read(RAM_PROP_CACHE, 1)[0] == expected
    check(eeprom_ok, f"EEPROM 加载 M 允许 0..{limit}，损坏的 M 或 Multi 值回退 90")
    check(color_ok and hss_ok and prop_ok,
          f"旧值切换时查表限幅，色温={color_ok} HSS={hss_ok} 造型灯={prop_ok}")

    gate_ok = True
    for command, pulse, stop in ((10, 0, 0x08019BB4), (10, 22, 0x08019A88),
                                 (10, 27, 0x08019A88), (0, 22, 0x08019BB4), (26, 22, 0x08019BD2)):
        uc.mem_write(0x20000042, bytes([command]))
        uc.mem_write(0x2000004E, struct.pack("<H", pulse))
        gate_ok &= run_to(0x08019A44, stop)
    check(gate_ok, "无线普通闪光在输出前拒绝零脉宽，保留有效指令和高速同步分支")


def verify(patched: bytes, key: int, full: bool = True, options: dict | None = None):
    """静态检查 + Unicorn 2.1.4 全链路真实机器码验证（无 Unicorn 时自动降级）。"""
    key = common.validate_key(key)
    opts = _norm_options(options)
    anti_replay = bool(opts["anti_replay"])
    unlock_1024 = bool(opts["unlock_1024"])
    unlock_8192 = bool(opts["unlock_8192"])
    overdrive_11 = bool(opts["overdrive_11"])
    is_od13 = overdrive_11 and (opts.get("overdrive_level") == "1.3")
    ui_redesign = bool(opts["ui_redesign"])
    led_flash_mode = bool(opts["led_flash_mode"])

    res = []

    def check(ok, msg):
        res.append((bool(ok), msg))

    check(len(patched) == ORIGINAL_SIZE, f"固件长度 {len(patched)} 字节（应为 {ORIGINAL_SIZE}）")
    if len(patched) != ORIGINAL_SIZE:
        return res
    patches, _ = _build_all_patches(key, opts)
    check(patched[_off(HEAD_ADDR):_off(HEAD_ADDR) + HEAD_SIZE] == build_head(),
          "0x%08X 处 10 B 跳转正确" % HEAD_ADDR)
    check(patched[_off(CAVE_ADDR):_off(CAVE_ADDR) + SYNC_CAVE_SIZE] == build_sync_cave(key),
          "0x%08X 处 34 B 同步字注入正确" % CAVE_ADDR)
    check(patched[_off(LITERAL_ADDR):_off(LITERAL_ADDR) + 4] == struct.pack("<I", SETTINGS_ADDR),
          "字面量指向设置结构体 0x%08X" % SETTINGS_ADDR)

    for va, want_b, desc in patches:
        got_b = patched[_off(va):_off(va) + len(want_b)]
        check(got_b == want_b, "静态块 0x%08X (%dB): %s" % (va, len(want_b), desc))

    face = proii_fonts.FACES["ad200proii_mask"]
    metrics = proii_fonts.read(patched, face)
    fingerprint = hashlib.sha256(b"".join(
        struct.pack("<HBBbb", advance, w, h, x, y) + pixels
        for advance, w, h, x, y, pixels in metrics
    )).hexdigest()
    check(fingerprint == "0a10f6899669caf16c8bae87a7b96160855fa2d627e71b942b4a1b770c953f18",
          "LVGL U+E697..E6A8 18 个图标逐像素与输入一致")

    orig = None
    try:
        orig = _original()
    except FileNotFoundError:
        check(True, "提示: 本地未放置原版镜像 %s，跳过与原版逐字节比对" % DEVICE["image"])
    if orig is not None:
        if hashlib.sha256(orig).hexdigest() != IMAGE_SHA256:
            return res + [(False, "原版固件 SHA-256 不匹配")]
        check(patched[_off(TAIL_ADDR):_off(TAIL_ADDR) + TAIL_SIZE]
              == orig[_off(TAIL_ADDR):_off(TAIL_ADDR) + TAIL_SIZE],
              "同步函数体 0x%08X 起 %d B 与原版一致" % (TAIL_ADDR, TAIL_SIZE))
        check(patched[_off(FN_FRONT_LED):_off(FN_FRONT_LED) + 0x100]
              == orig[_off(FN_FRONT_LED):_off(FN_FRONT_LED) + 0x100],
              "前置分组识别色灯 0x%08X 未受改动" % FN_FRONT_LED)
        check(patched[_off(FN_HV_CHARGE_WAIT):_off(PROP_INDEX_LITERAL)]
              == orig[_off(FN_HV_CHARGE_WAIT):_off(PROP_INDEX_LITERAL)],
              "高压充放电电压控制逻辑 0x%08X 未受改动" % FN_HV_CHARGE_WAIT)
        # 原版 Mask 蒙版 UI/图标/逻辑 100% 保留原版
        check(patched[_off(0x0803671C):_off(0x08036754)] == orig[_off(0x0803671C):_off(0x08036754)]
              and patched[_off(0x080371B2):_off(0x080371D6)] == orig[_off(0x080371B2):_off(0x080371D6)]
              and patched[_off(0x08039FA4):_off(0x08039FAE)] == orig[_off(0x08039FA4):_off(0x08039FAE)],
              "原版 Mask 蒙版状态栏与逻辑 100% 保持原版（未占用）")
        _, icons = proii_fonts.arrange("ad200proii_mask", orig)
        patches.extend(icons)
        check(all(patched[_off(addr):_off(addr) + len(data)] == data for addr, data, _ in icons),
              "指示图标与程序区隔离")
        diff = {i for i in range(ORIGINAL_SIZE) if patched[i] != orig[i]}
        allowed: set[int] = set()
        for va, b, _ in patches:
            allowed.update(range(_off(va), _off(va) + len(b)))
        check(diff <= allowed, "全镜像差异 %d 字节，全部落在已登记补丁区" % len(diff))

    if not all(ok for ok, _ in res):
        return res

    # 真实 LVGL 子集字库缺字审计（含 fallback 链，零豆腐块）
    req_menu = "KEY模式开关OnfV9.12Flash闪光/0123456789TTL RXAutoStd自动标准" + ("抗重放AR-ONATK" if anti_replay else "")
    if unlock_8192:
        req_menu += "-"
    m_menu = _font_missing_glyphs(patched, FONT_MENU_23, req_menu)
    m_num = _font_missing_glyphs(patched, FONT_NUM_27, " 0123456789.")
    m_den = _font_missing_glyphs(patched, FONT_DENOM_60, "0123456789.")
    m_den27 = _font_missing_glyphs(patched, FONT_DENOM_27W, "0123456789." + ("-" if unlock_8192 else ""))
    check(not m_menu and not m_num and not m_den and not m_den27,
          "LVGL 字库全覆盖（零缺字）: MENU_23=%r NUM_27=%r DENOM_60=%r DENOM_27W=%r"
          % (m_menu, m_num, m_den, m_den27))

    try:
        import unicorn  # noqa: F401
    except Exception:  # noqa: BLE001
        check(True, "警告: unicorn 不可用，跳过模拟执行验证（静态检查已通过）")
        return res

    # 1. 独立 KEY (+0x0E) 同步字验证（0=原版, 1=KEY, 2=抗重放）
    test_ids = (0, 1, 5, 37, 99)
    on_syncs = {}
    modes_to_test = ((0, "原版"), (1, "私钥"), (2, "抗重放")) if anti_replay else ((0, "原版"), (1, "私钥"))
    for mode, want_mode in modes_to_test:
        for ident in test_ids:
            got = _run_sync(patched, ident, mode)
            want = (50024 // (ident + 1)) if mode < MODE_THRESHOLD else common.private_sync(key, ident)
            check(got == want, "独立 KEY +0x0E=%d（%s）、ID=%-2d -> 0x%04X（实际 0x%04X）"
                  % (mode, want_mode, ident, want, got))
            if mode == MODE_THRESHOLD:
                on_syncs[ident] = got
    check(len(set(on_syncs.values())) == len(test_ids) and on_syncs[0] == key and on_syncs[5] != on_syncs[37],
          "私钥模式不同 ID 互异: ID=0->0x%04X, ID=5->0x%04X, ID=37->0x%04X"
          % (on_syncs[0], on_syncs[5], on_syncs[37]))

    if not full:
        return res

    # 1B. 独立 KEY EEPROM 持久化 + 擦除态保护 + 出厂复位 + 即时 CC2500 重载 poll + 第 16 项菜单 + V9.1.2
    ee = _query_eeprom_and_reset(patched, anti_replay=anti_replay)
    want_u2 = 2 if anti_replay else 0
    check(ee["rx"] == [0xA5, 0xA5, 0, 0, 0], "TTL RX 独立保存、损坏与擦除回退、复位")
    check(ee["packed"] == (1, 2, 0) and ee["unpacked"] == (1, want_u2, 0)
          and ee["reset"][0] == 0 and (ee["reset"][1] == 0 or not overdrive_11)
          and (ee["reset"][2] == 0 or not anti_replay)
          and ee["reset"][3] == 0x2000010D,
          "独立 KEY EEPROM 打包/解包(含0xFF保护)/出厂复位: %r" % (ee,))

    sp_res = _query_sync_poll(patched, anti_replay=anti_replay)
    want_id5_priv = common.private_sync(key, 5)
    want_id5_orig = 50024 // 6
    sp_ok = (
        sp_res["same"][:2] == (None, 5)
        and sp_res["on"][:2] == (want_id5_priv, 0x85)
        and sp_res["on2"][:2] == (None, 0x85)
        and sp_res["off"][:2] == (want_id5_orig, 5)
    )
    if anti_replay:
        ar_d = sp_res["ar"][2]
        off_d = sp_res["off"][2]
        sp_ok = sp_ok and (
            sp_res["ar"][:2] == (want_id5_priv, 0x85)
            and ar_d.get(0x06) == 12 and ar_d.get(0x08) == 0x40
            and off_d.get(0x06) == 4 and off_d.get(0x08) == 0x00
        )
    check(sp_ok, "同 ID 切换 KEY 0/1/2 立即重载 CC2500: same=%r on=%r ar=%r off=%r"
          % (sp_res["same"][:2], sp_res["on"][:2], sp_res["ar"][:2] if sp_res["ar"] else None, sp_res["off"][:2]))

    mk = _query_menu_key(patched, anti_replay=anti_replay)
    check(mk["create"]["row_args"] == (0x2000C100, 0xF0, 0x32)
          and mk["create"]["icon_text"] == "K" and mk["create"]["icon_font"] == FONT_MENU_23
          and mk["create"]["icon_bg"] == 0x00FFD700
          and mk["handles"] == (0x2000C150, 0x2000C15C, 0x2000C160)
          and mk["prev_val"] == 0x2000C14E
          and mk["focus"] == (0x2000C000 + 14 * 4, 0x2000C150),
          "主菜单第 16 项创建与 cursor=15 聚焦: %r" % (mk["create"],))
    want_clicks = (
        [(1, 15, 0, "开"), (2, 15, 0, "抗重放"), (0, 15, 0, "关")]
        if anti_replay else
        [(1, 15, 0, "开"), (0, 15, 0, "关")]
    )
    mk_val_ok = (
        mk["titles"] == {"cn": "KEY模式", "en": "KEY"}
        and mk["vals"][("cn", 1)] == ("开", 0x00FFD700)
        and mk["vals"][("cn", 0)] == ("关", 0x00FFFFFF)
        and mk["vals"][("en", 1)] == ("On", 0x00FFD700)
        and mk["vals"][("en", 0)] == ("Off", 0x00FFFFFF)
        and mk["clicks"] == want_clicks
    )
    if anti_replay:
        mk_val_ok = mk_val_ok and (
            mk["vals"][("cn", 2)] == ("抗重放", 0x0000E5FF)
            and mk["vals"][("en", 2)] == ("AR-ON", 0x0000E5FF)
            and mk["atk_after_click"] == 0
        )
    check(mk_val_ok, "主菜单第 16 项中英文三态显示与单击循环: titles=%r clicks=%r" % (mk["titles"], mk["clicks"]))

    v9 = _query_version_912(patched)
    check(v9 == {"dev_en": "Version: V9.1.2", "dev_cn": "版本: V9.1.2", "menu": "V9.1.2"},
          "固件版本号 V9.1.2 格式化验证: %r" % (v9,))

    # 1C. 3 层抗重放 Unicorn 全链路真机校验
    if anti_replay:
        power = ext_8192.PWR_MIN_8192 if unlock_8192 else 0x64
        ar = _query_antireplay_e2e(patched, key, power=power)
        g_ok = all(
            v[0] == 1 and v[1] is True and v[2] == 22 and v[5] == 1 and v[6] == 0 and v[7] is True
            for v in ar["lvgl_glyphs"].values()
        )
        check(g_ok, "LVGL 真机后备字库渲染「抗重放」(零豆腐块): %r" % (ar["lvgl_glyphs"],))

        f_base = (patched[_off(0x0804027E) + 6], patched[_off(0x0804027E) + 0x20 + 6], patched[_off(0x0804027E) + 0x40 + 6])
        f_want = antireplay.apply_cc2500_freq_offset(f_base[0], f_base[1], f_base[2], key)
        check(ar["cc_off"]["pkt4"] == (6, 4) and ar["cc_off"]["pkt1"] == (6, 1)
              and ar["cc_off"]["pktctrl"] == (8, 0) and ar["cc_off"]["freq"] == f_base
              and ar["cc_ar"]["pkt4"] == (6, 12) and ar["cc_ar"]["pkt1"] == (6, 12)
              and ar["cc_ar"]["pktctrl"] == (8, 0x40) and ar["cc_ar"]["freq"] == f_want
              and ar["gate_1a"] == (0x080174B8, 0x08017498),
              "抗重放 CC2500 物理层反制 (PKTLEN=12/WHITE_DATA/频偏/封堵0x1A): ar=%r gate=%r"
              % (ar["cc_ar"], tuple(hex(x) for x in ar["gate_1a"])))

        p_fire = bytes([0xD5, 0x09, 0x00, 0x00])
        p_pwr = bytes([0xA9, 0x0A, 0xD1, power])
        check(ar["rx_valid"] == (p_fire, 0)
              and ar["rx_replay"] == (b"\x00\x00\x00\x00", 1)
              and ar["rx_badmac"] == (b"\x00\x00\x00\x00", 1)
              and ar["rx_tx1"] == (p_pwr, 0)
              and ar["rx_far1"] == (b"\x00\x00\x00\x00", 0)
              and ar["rx_far2"] == (p_pwr, 0)
              and ar["rx_plain"] == (p_fire, 0),
              "抗重放 SPECK-64/128 滚动码真机验签 (合法/重放ATK/篡改ATK/4机位/双帧重同步/关闭透传): "
              "valid=%r replay=%r badmac=%r tx1=%r far1=%r far2=%r plain=%r"
              % (ar["rx_valid"], ar["rx_replay"], ar["rx_badmac"], ar["rx_tx1"],
                 ar["rx_far1"], ar["rx_far2"], ar["rx_plain"]))

    limit = ext_8192.PWR_MIN_8192 if unlock_8192 else (100 if unlock_1024 else 90)
    _verify_hss_m(patched, limit, check)
    if unlock_1024:
        _verify_power_indices(patched, limit, check)

    # 2. unlock_1024 Unicorn 真机运行校验（含本机 M 与无线接收 RX）
    if unlock_1024:
        m_step, od_step = _dial_step(patched, 0x5A, 0, "dec", speed=1)
        check(m_step == 0x5B and od_step == 0, "1024 阶梯: 1/512 --Dec--> 0x5B (实测 0x%02X)" % m_step)
        m_ceil, _ = _dial_step(patched, limit, 0, "dec", speed=1)
        check(m_ceil == limit, "M 下限限幅 0x%02X --Dec--> 0x%02X" % (limit, m_ceil))

        p1024_h1, _, t1024_h1 = _query_pulse(patched, 0x64, 0, head=1)
        p512_h1, _, t512_h1 = _query_pulse(patched, 0x5A, 0, head=1)
        p1024_h2, _, t1024_h2 = _query_pulse(patched, 0x64, 0, head=2)
        p512_h2, _, t512_h2 = _query_pulse(patched, 0x5A, 0, head=2)
        check(p1024_h1 == 41 and p1024_h1 < p512_h1 == 50,
              "1/1024 H200II IGBT 脉宽 %dus < 1/512 %dus (单调)" % (p1024_h1, p512_h1))
        check(p1024_h2 == 50 and p1024_h2 < p512_h2 == 60,
              "1/1024 H200R IGBT 脉宽 %dus < 1/512 %dus (单调)" % (p1024_h2, p512_h2))
        check(t1024_h1 > t512_h1 and t1024_h2 > t512_h2,
              "1/1024 t0.1 单调加速: H1 1/%d > 1/%d, H2 1/%d > 1/%d"
              % (t1024_h1, t512_h1, t1024_h2, t512_h2))

        fmt_f = _query_fmt_power(patched, 0x64, 0, decimal=0)
        fmt_f9 = _query_fmt_power(patched, 0x5B, 0, decimal=0)
        fmt_d = _query_fmt_power(patched, 0x64, 0, decimal=1)
        fmt_512 = _query_fmt_power(patched, 0x5A, 0, decimal=0)
        fmt_off = _query_fmt_power(patched, 0xFF, 0, decimal=0)
        # 实测 240px 屏幕宽度边界（DENOM 居中 x=-13 => 中心 107; SLASH dx=-2 宽14px; NUM dx=-1; DEC dx=+8）
        w_den1024 = _font_str_width(patched, fmt_f["denom_font"], "1024")
        w_num1 = _font_str_width(patched, FONT_NUM_27, "1")
        w_dec09 = _font_str_width(patched, FONT_NUM_27, "0.9")
        x_left = 107.0 - w_den1024 / 2.0 - 2.0 - 14.0 - 1.0 - w_num1
        x_right = 107.0 + w_den1024 / 2.0 + 8.0 + w_dec09
        check(fmt_f["num"] == "1" and fmt_f["slash"] == "/" and fmt_f["denom"] == "1024" and fmt_f["dec"] == ""
              and fmt_f["denom_font"] == FONT_DENOM_27W and fmt_f9["denom_font"] == FONT_DENOM_27W
              and x_left >= 4.0 and x_right <= 236.0,
              "1/1024 分数动态缩字防溢出(240px): font=0x%08X w('1024')=%.1fpx 整串[%.1f..%.1f]"
              % (fmt_f["denom_font"], w_den1024, x_left, x_right))
        check(fmt_d["denom"] == "0.0" and fmt_d["num"] == "" and fmt_d["denom_font"] == FONT_DENOM_60
              and fmt_512["denom"] == "512" and fmt_512["denom_font"] == FONT_DENOM_60
              and fmt_off["denom_font"] == FONT_DENOM_60,
              "1/512 / 小数0.0 / OFF 完整恢复原版 60px 大字库: 512=%r, dec=%r, off_font=0x%08X"
              % (fmt_512["denom"], fmt_d["denom"], fmt_off["denom_font"]))
    elif orig is not None:
        # 确认 unlock_1024=False 时 M91->TTL101_M91 重定向脉宽与原版完全一致
        p_orig, _, t_orig = _query_pulse(orig, 0x5A, 0, head=1)
        p_new, _, t_new = _query_pulse(patched, 0x5A, 0, head=1)
        check(p_new == p_orig and t_new == t_orig,
              "no1024 下 1/512 脉宽与原版逐微秒一致: %dus/%d" % (p_new, t_new))

    if unlock_8192:
        _verify_8192(patched, check)

    # 2B. 2.4G RF 0xA9 远程功率双入口验证（0x64=1/1024, 0x5A=1/512, 0x50=1/256, 0x00=1/1, 0xFE=1.1/1, 0xFF=OFF）
    if unlock_1024 or overdrive_11:
        for site in (0x08016C00, 0x08017C8A):
            r64 = _query_rf_rx_power(patched, site, 0x64)
            r5a = _query_rf_rx_power(patched, site, 0x5A)
            r50 = _query_rf_rx_power(patched, site, 0x50)
            r00 = _query_rf_rx_power(patched, site, 0x00)
            rff = _query_rf_rx_power(patched, site, 0xFF)
            want_64 = (0x64, 0) if unlock_1024 else (0x5A, 0)
            check(r64 == want_64 and r5a == (0x5A, 0) and r50 == (0x50, 0) and r00 == (0, 0) and rff == (0xFF, 0),
                  "RF 0xA9 接收 @0x%08X 常规功率对齐: 0x64->%s 0x5A->%s 0x50->%s 0x00->%s 0xFF->%s"
                  % (site, r64, r5a, r50, r00, rff))
            if overdrive_11:
                rfe = _query_rf_rx_power(patched, site, 0xFE, mode_flags=0x01)
                rfe_hss = _query_rf_rx_power(patched, site, 0xFE, mode_flags=0x11)
                check(rfe == (0, 1) and rfe_hss == (0, 0),
                      "RF 0xA9 接收 @0x%08X 0xFE (1.1/1): M=%s HSS=%s" % (site, rfe, rfe_hss))

    # 3. overdrive_11 Unicorn 严格阶梯 / 保留原版 1/1 / ~1.6x 脉宽校验
    if overdrive_11:
        # 严格往返: 1/2+0.9 -> 1/1 -> 1.1/1 -> 1/1 -> 1/2+0.9
        m1, od1 = _dial_step(patched, 1, 0, "inc", speed=1)
        m2, od2 = _dial_step(patched, m1, od1, "inc", speed=1)
        m3, od3 = _dial_step(patched, m2, od2, "inc", speed=2)
        m4, od4 = _dial_step(patched, m3, od3, "dec", speed=1)
        m5, od5 = _dial_step(patched, m4, od4, "dec", speed=1)
        # 快速拨轮 1/2 -> 1/1 -> 1.1/1（不跳过 1/1）
        mf, odf = _dial_step(patched, 5, 0, "inc", speed=2)
        check((m1, od1) == (0, 0) and (m2, od2) == (0, 1) and (m3, od3) == (0, 1)
              and (m4, od4) == (0, 0) and (m5, od5) == (1, 0) and (mf, odf) == (0, 0),
              "1.1/1 严格阶梯: (1,0)->%s->%s->%s->%s->%s, fast=%s"
              % ((m1, od1), (m2, od2), (m3, od3), (m4, od4), (m5, od5), (mf, odf)))

        # 切到 HSS 时自动清除 OD11_FLAG
        mh, odh = _dial_step(patched, 0, 1, "inc", speed=1, mode_flags=0x11)
        check(odh == 0, "HSS 下自动清除 OD11_FLAG -> %d" % odh)

        # 标准 1/1 (od11=0) vs 1.1/1 (od11=1) 脉宽与缩放验证
        p11_0, s11_0, t11_0 = _query_pulse(patched, 0, 0, head=1, vcap=495, vref=495)
        p11_1, s11_1, t11_1 = _query_pulse(patched, 0, 1, head=1, vcap=495, vref=495)
        p_od_vdrop, s_od_vdrop, _ = _query_pulse(patched, 0, 1, head=1, vcap=480, vref=495)
        p_std_h2, _, _ = _query_pulse(patched, 0, 0, head=2)
        p_od_h2, _, _ = _query_pulse(patched, 0, 1, head=2)
        check(p11_0 == 5300 and s11_0 == 5300 and t11_0 == 272 and p_std_h2 == 5000,
              "原版标准 1/1 完整保留: H1=%dus/%dus t0.1=1/%d, H2=%dus"
              % (p11_0, s11_0, t11_0, p_std_h2))
        ratio = p11_1 / p11_0
        if is_od13:
            check(1.9 <= ratio <= 2.1 and p11_1 == 10600 and p_od_h2 == 10000 and s_od_vdrop > 5500,
                  "1.3/1 脉宽娱乐超频 %.2fx: H1=%dus, vdrop缩放=%dus (>5500), H2=%dus, t0.1=1/%d"
                  % (ratio, p11_1, s_od_vdrop, p_od_h2, t11_1))
        else:
            check(1.5 <= ratio <= 1.7 and p11_1 == 8480 and p_od_h2 == 8000 and s_od_vdrop > 5500,
                  "1.1/1 脉宽安全放大 %.2fx: H1=%dus, vdrop缩放=%dus (>5500), H2=%dus, t0.1=1/%d"
                  % (ratio, p11_1, s_od_vdrop, p_od_h2, t11_1))

        fmt_std = _query_fmt_power(patched, 0, 0, decimal=0)
        fmt_od_f = _query_fmt_power(patched, 0, 1, decimal=0)
        fmt_od_d = _query_fmt_power(patched, 0, 1, decimal=1)
        want_od_num = "1.3" if is_od13 else "1.1"
        want_od_dec = "10.3" if is_od13 else "10.1"
        check(fmt_std["num"] == "1" and fmt_std["slash"] == "/" and fmt_std["denom"] == "1",
              "原版 1/1 显示保留: %r" % (fmt_std,))
        check(fmt_od_f["num"] == want_od_num and fmt_od_f["slash"] == "/" and fmt_od_f["denom"] == "1",
              "%s/1 分数显示: %r" % (want_od_num, fmt_od_f))
        check(fmt_od_d["denom"] == want_od_dec and fmt_od_d["num"] == "",
              "%s/1 小数显示: %r" % (want_od_num, fmt_od_d))

    # 4. ui_redesign Unicorn 顶部独立 KEY/AR/ATK 徽标验证（绝不占用 Mask 图标）
    if ui_redesign:
        hk = _query_home_key(patched, anti_replay=anti_replay)
        hk_ok = (
            hk["lbl"] == 0x2000C999 and hk["warn_pos"] == (0xC1, 0x2E)
            and hk["font"] == FONT_MENU_23 and hk["color"] == 0x00FFD700
            and hk["align"] == (2, 0, 44)
            and hk["created_text"] == "KEY"
            and hk["poll_off"][0] == ""
            and hk["poll_on"] == ("KEY", 0x00FFD700)
        )
        if anti_replay:
            hk_ok = hk_ok and (
                hk["poll_ar"] == ("AR", 0x0000E5FF)
                and hk["poll_atk"] == ("ATK", 0x00FF2020)
            )
        check(hk_ok, "主屏顶部独立 KEY/AR/ATK 徽标（不占用 Mask）: %r" % (hk,))

    # 5. 遥控色温不依赖可选的造型灯闪光模式。
    _verify_modeling_cct(patched, check)
    if led_flash_mode:
        lf = _query_led_flash_mode(patched, target_pct=75)
        want_ccr1 = 0xD4 + (75 * 0x314) // 100
        check(lf["menu"][("en", 2)] == "Flash" and lf["menu"][("en", 1)] == "Inter"
              and lf["menu"][("cn", 2)] == "闪光" and lf["menu"][("cn", 1)] == "闪灭",
              "造型灯菜单文本正确: %r" % (lf["menu"],))
        check(lf["idle"] == (0, 0, 75),
              "Flash 空闲压至 0%% 且保留目标亮度 75%%: ccr1=%d, head6=%d, pct=%d" % lf["idle"])
        check(lf["fire1"] == (1, 75) and lf["fire2"] == (1, want_ccr1),
              "双路引闪瞬间恢复目标亮度: fire1=%r, fire2=%r (want CCR1=%d)"
              % (lf["fire1"], lf["fire2"], want_ccr1))
        check(lf["end"] == (0, 0, 0, 75),
              "闪光结束立即归 0%% 并保留目标亮度 75%%: %r" % (lf["end"],))

    # 6. 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) RF1/RF2 双路径 Unicorn 真机器码验证
    def _run_nttl_rx(fn_va: int, grp: int, key_b: int, val_b: int, init_ttl: int = 0x77, init_brand: int = 2) -> tuple[int, int, bytes]:
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2
        uc, sent = _make_uc(patched)
        uc.mem_write(RAM_RF_GROUP, b"\x0a")           # Group A (wire 0x0A)
        uc.mem_write(RAM_TTL_PWR, bytes([init_ttl]))
        uc.mem_write(RAM_BRAND, bytes([init_brand]))
        uc.mem_write(RAM_NTTL_STATE, b"\x00\x00\x00\x00")
        uc.reg_write(UC_ARM_REG_R0, grp)
        uc.reg_write(UC_ARM_REG_R1, key_b)
        uc.reg_write(UC_ARM_REG_R2, val_b)
        uc.emu_start(fn_va | 1, sent, count=400)
        return (
            uc.mem_read(RAM_TTL_PWR, 1)[0],
            uc.mem_read(RAM_BRAND, 1)[0],
            bytes(uc.mem_read(RAM_NTTL_STATE, 4)),
        )

    nttl_ok = True
    for p_fn in (RF1_RX_FN, RF2_RX_FN):
        uc, end = _make_uc(patched)
        uc.mem_write(RAM_NTTL_STATE + 5, bytes([0xA5]))
        uc.mem_write(RAM_RF_GROUP, bytes([0x0A]))
        uc.mem_write(RAM_BRAND, bytes([2]))
        _call(uc, end, p_fn, {0: 10, 1: 0xB9, 2: 0x85})
        for k in range(0xE0, 0xE6):
            for group in (10, 0x50):
                _call(uc, end, p_fn, {0: group, 1: k, 2: 0xAF})
        check(uc.mem_read(RAM_NTTL_STATE, 4) == bytes(4)
              and uc.mem_read(RAM_TTL_PWR, 1)[0] == 0x85 and uc.mem_read(RAM_BRAND, 1)[0] == 2,
              f"TTL RX 仅标准接收 B9，过滤 E0..E5 {p_fn:#x}")
        for hdr in nttl_rx.TEST_BRAND_HDRS + nttl_rx.TEST_BRAND_HDRS_HSS:
            tv, bv, st = _run_nttl_rx(p_fn, nttl_rx.GRP_ALL, nttl_rx.KEY_HDR, hdr)
            if st[0] != hdr or tv != 0x77 or bv != 2:
                nttl_ok = False
        for g_b, k_b, v_b in nttl_rx.TEST_TELEMETRY_FRAMES:
            tv, bv, st = _run_nttl_rx(p_fn, g_b, k_b, v_b)
            if (k_b == nttl_rx.KEY_WIRE and st[1] != v_b) or tv != 0x77 or bv != 2:
                nttl_ok = False
        tv, bv, st = _run_nttl_rx(p_fn, nttl_rx.GRP_ALL, nttl_rx.KEY_EFF, nttl_rx.TEST_PREFLASH_MASK)
        if st[2] != nttl_rx.TEST_PREFLASH_MASK or st[3] != 0 or tv != 0x77 or bv != 2:
            nttl_ok = False
        tv, bv, st = _run_nttl_rx(p_fn, 0x0B, nttl_rx.KEY_EFF, 0xB8)
        if st != b"\x00\x00\x00\x00" or tv != 0x77 or bv != 2:
            nttl_ok = False
        for eff in nttl_rx.TEST_EFF_B0S:
            tv, bv, st = _run_nttl_rx(p_fn, 0x0A, nttl_rx.KEY_EFF, eff)
            if st[3] != eff or tv != eff or bv != nttl_rx.STOCK_BRAND_8EV:
                nttl_ok = False
        for b9v in nttl_rx.TEST_STOCK_B9_VALS:
            tv, bv, st = _run_nttl_rx(p_fn, 0x0A, nttl_rx.KEY_STOCK_TTL, b9v, init_brand=2)
            if st != b"\x00\x00\x00\x00" or tv != b9v or bv != 2:
                nttl_ok = False
    check(
        nttl_ok,
        "Unicorn 多品牌原版 TTL 2.4G RF v1 (0xE0..0xE5) RF1/RF2 双路径: 6品牌+HSS/遥测/掩码/0xE5(0xB8,0x98,0x58)/0xB9回归全通过",
    )

    return res


# ---------------------------------------------------------------- 原版镜像


_ORIG_CACHE = []
_IMAGE_OVERRIDE = [None]


def set_image(path: str) -> None:
    """指定原版固件路径（独立使用时用；仓库内通常不调用）。"""
    _IMAGE_OVERRIDE[0] = path
    _ORIG_CACHE.clear()


def _resolve_image() -> str:
    if _IMAGE_OVERRIDE[0]:
        return _IMAGE_OVERRIDE[0]
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(os.path.dirname(here))
    return common.resolve_repo_path(DEVICE["image"], fallback_root=root)


def _original() -> bytes:
    if not _ORIG_CACHE:
        with open(_resolve_image(), "rb") as f:
            _ORIG_CACHE.append(f.read())
    return _ORIG_CACHE[0]
