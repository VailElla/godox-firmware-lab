# -*- coding: utf-8 -*-
"""Godox X3 Pro S（Sony 热靴）引闪器 V1.11 —— 私有密钥 + 独立 KEY Mode + 抗重放 + 常亮灯专业引擎 + Sony ADI/P-TTL 双 MCU 补丁模块。

基于 `keypatch/families/x3pro_family.py` 与 `keypatch/x3pro_native_ttl.py`：
- 默认 `mode="keybtn"` + `native_ttl=True`：100% 复用 `x3pro_family` 全部能力（独立第 15 项「锁频模式 / KEY Mode」
  与独立第 16 项「TTL协议 / TTL Protocol」Godox / Sony实时切换 + 掉电持久化 `0x20000E11` + 异步热推 `0xA0`，
  100% 保留原版「引闪距离 / Trigger Dist」、选框内独立「抗重放」3 层 SPECK-64/128 保护、
  主屏金黄 KEY 徽标、版本号 `v9.1.2`、1/1024..1/8192 动态缩放、常亮灯管理与 `x3pro_led_prog` 四合一引擎）；
- 内存严格分区零重叠：keypatch `0x081CA000..0x081CFFFF`、led_prog `0x081D0000..0x081E7FFF`、
  native_ttl 主控引擎 `0x081E8000..0x081EBFFF`（Proto `0x20` 22B `0xBA` + 根除 HSS +3EV 爆闪 + `0xB2` 预闪 + 线性 TCM）、
  Shadow Flash 保护区 `0x081EC000..0x081F3FFF`（0 差异）、内嵌热靴 STM32F0 `0x081F4000+`（94B SPI/Delay 去重双洞桩，
  `native_ttl=False` 时热靴 0 改动）；
- 同时保留 `--opt mode=id99` 旧版 ID=99 兼容回退档（按 `KEY ^ 99` 双发，含 `v9.1.2`、1/1024 动态缩放与 `led_mgr`/`led_prog`）。
"""
from __future__ import annotations

import os
import struct
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import common  # noqa: E402
from families import x3pro_battery, x3pro_family, x3pros_group, x3pro_panel, x3pro_scene

SPEC = x3pro_family.X3ProSpec(
    device_id="x3pros",
    name="Godox X3 Pro S",
    model="X3 Pro S",
    firmware_version="V9.1.2",
    image="devices/x3pros/firmware/X3pro_S_v1.11_app.bin",
    sha256="4b3465cab7975749dd3d109aa1b6f60ee065402869aa88d7b007325def90e103",
    out_name="X3pro_S_v1.11_app_key{key:04X}.bin",
    container_name="X3pro_S_v1.11_app_key{key:04X}_container.bin",
    image_size=1_931_868,
    sync_fn=0x0802F0C0,
    sync_patch_addr=0x0802F0C6,
    sync_cont=0x0802F0D0,
    tx4=0x0802EE44,
    tx4_resume=0x0802EE4A,
    tx2=0x0802EEAC,
    tx2_resume=0x0802EEB2,
    rf_pump=0x0802EF1C,
    rf_pump_c0=0x0802EFAE,
    rf_pump_c3=0x0802EF84,
    rf_pump_epi=0x0802EF70,
    rf_enq=0x0802F010,
    rf_fifo=0x20001AAC,
    rf_head_ram=0x20001D07,
    rf_dual_ram=0x2000109B,
    keyscan_fn=0x08027EE8,
    keyscan_resume=0x08027EEC,
    keyscan_orig=bytes.fromhex("2de9f84f"),
    long_cmp_addr=0x080283AE,
    long_cmp_addr2=0x08028596,
    write_reg=0x0802E79C,
    strobe=0x0802E90C,
    delay_us=0x0802B678,
    radio_wake=0x0802ECE4,
    gpio_read=0x08032AB0,
    gpio_write=0x08032ABC,
    settings=0x20001768,
    busy_flag=0x20001D09,
    tx_buf=0x20001D14,
    key_on_flag_ram=x3pro_family.DEDICATED_KEY_ON_RAM,
    pa6_key_on_flag_ram=0x20001096,
    btn_cnt_ram=0x20001098,
    btn_latch_ram=0x2000109A,
    pa_power_fn=0x0802F11C,
    pa_patch_addr=0x0802F128,
    tgfx_texts_base=0x081C7D98,
    tgfx_indices_base=0x081C7300,
    tgfx_get_text=0x0807601C,
    tgfx_tid_off=581,
    tgfx_idx_off_addr=0x081C7C14,
    tgfx_idx_off_orig=bytes.fromhex("d9030000"),
    tgfx_tid_on=582,
    tgfx_idx_on_addr=0x081C7C18,
    tgfx_idx_on_orig=bytes.fromhex("1f040000"),
    menu_cn_addr=0x080B7EB4,
    menu_en_addr=0x080B8048,
    model_set_setting=0x0807E29C,
    ui_dist_set_fn=0x08088A98,
    ui_dist_set_orig=bytes.fromhex("8068f5f7ffbb"),
    ui_dist_click_fn=0x08088BD8,
    screen_click_fn=0x0809CBDC,
    ui_dist_presenter_vtbl=0x080B9EBC,
    font33_glist=0x0814DF74,
    font33_glist_lit=0x0803A194,
    font33_gdata=0x081511DC,
    font33_gdata_lit=0x0803A190,
    font33_n=127,
    font33_n_insn=0x0803A156,
    font43_glist=0x0814E668,
    font43_glist_lit=0x0803A214,
    font43_gdata=0x0815125C,
    font43_gdata_lit=0x0803A210,
    font43_n=121,
    font43_n_insn=0x0803A1D6,
    fm_menu_cn_addr=0x080B7F54,
    fm_menu_en_addr=0x080B80B4,
    fm_str_patches=(
        (0x081C8582, "LED闪光灯", "LED常亮灯"),
        (0x081C8696, "氙气闪光灯", "闪光灯模式"),
        (0x081C8230, "LED FlashLight", "LED Lamp"),
        (0x081C8160, "Xenon FlashLight", "Flash Mode"),
    ),
    fm_tids=(
        (54, 33, "LED常亮灯"),
        (56, 33, "闪光灯模式"),
        (55, 27, "LED Lamp"),
        (57, 27, "Flash Mode"),
    ),
    inj_base=0x081CA000,
    inj_size=0x6000,
    extras=x3pro_family.X3ProExtras(
        ver_id="x3pro_s",
        scan_rssi_swap=0x0802F434,
        g_groups=0x20001644,
        g_sys_cfg=0x20001744,
        default_lang_store=0x0802410C,
        preset_apply=0x0802BCA8,
        snprintf_fn=0x0809EC1A,
        font4_glist=0x0814BB68,
        font4_glist_lit=0x0803988C,
        font4_gdata=0x08150FB0,
        font4_gdata_lit=0x08039888,
        font4_n_insn=0x0803985C,
        tid_ch=638,
        topbar_fn=0x0808678C,
        topbar_inv_bw=0x080869C8,
        topbar_inv_tgt=0x0809C700,
        ml_dist_slot=0x080B9484,
        ml_dist_orig=0x0807CBC5,
        pres_tb=0x08082474,
        pwr_adj=0x0802BDC4,
        pwr_all_top=0x0802C034,
        pwr_all_top_tgt=0x0802C0A2,
        pwr_codec_cmp=0x0802C320,
        pwr_codec_5a01=0x0802C34A,
        pwr_codec_5a00=0x0802C368,
        sgp_cmp=0x0807E060,
        sgp_rej=0x0807E10C,
        minp_cmp=0x0807EB9A,
        minp_ok=0x0807EC38,
        step_5a=0x0808D376,
        str_512=0x081C83EC,
        gc_fn=0x08078244,
        gc_shift=0x58,
        pm_fn=0x080829F0,
        fmt_fn=0x08083310,
        ver_addr=0x080B9E54,
        ver_orig=b"v1.11\x00\x00\x00",
        ver_ptr_addr=0x08088750,
        unpack_settings=0x08023F3C,
        unpack_orig=bytes.fromhex("38b5534c"),
        sv_ctor_tail=0x0808BC20,
        sv_setup_tail=0x0808BE60,
        sv_sw_va=0x0808BF80,
        sv_click2_va=0x0808C1C4,
        sv_spacer_lit=0x08065B60,
        sv_item_ctor=0x0807A798,
        sv_scroll_add=0x0809567E,
        sv_item_set_icon=0x0807A864,
        sv_item_set_cid=0x0807A47C,
        from_utf8_fn=0x0809EC34,
        inv_fn=0x0809C700,
        cont_add_fn=0x08094500,
        dist_get_fn=0x08088A8C,
        dist_setup_tail=0x08088BD0,
        dist_setup_orig=bytes.fromhex("84f8593810bd"),
        dist_click_cmp1=0x08088C08,
        dist_ref_fn=0x08088CA8,
        dist_ref_tail=0x08088CD8,
        dist_ta_proto=0x79C,
        di_ctor_fn=0x0807AFF8,
        di_setid_fn=0x0807AFA8,
        tick_slot=0x080B95AC,
        tick_orig=0x08082581,
        gc_orig_tid=655,
        gc_small_tid=463,
        fmt_orig_tid=600,
        fmt_small_tid=170,
        fmt_ta_delta=0x61D0,
        freq_f2_tbl=0x080AFC58,
        freq_f1_tbl=0x080AFC34,
        freq_f0_tbl=0x080AFC10,
        set_ch_fn=0x0802F048,
        prearm_fn=0x0802FC14,
        delay_us_tim=0x0802B648,
        f43_wc_tid=188,
        fdist_wc_tid=592,
        gl_pwr_fn=0x08078E0C,
        enc_state_ram=0x20000FB8,
        enc_sub_ram=0x20000FAE,
        enc_inc_p1_cmp=0x08028A90,
        enc_inc_p7_slot=0x08028800,
        enc_inc_p7_orig=0x08028B35,
        enc_inc_ret=0x080287BE,
        enc_clk_p1_slot=0x08027280,
        enc_clk_p1_orig=0x0802752D,
        enc_clk_p1_tail=0x08027804,
        enc_clk_p7_slot=0x08027298,
        enc_clk_p7_orig=0x08027567,
        enc_clk_ret=0x0802725A,
        sv_hl_bl=0x0808C542,
        sv_item_setsel=0x0807A890,
        dist_tick_slot=0x080BA0FC,
        dist_tick_orig=0x0804F705,
        dist_hl_bl2=0x08088DF8,
        di_setsel_fn=0x0807B018,
        sv_setup_r4_delta=0x3000,
        pdm_ctor_tail=0x08076518,
        pdm_leg_fn=0x0807673C,
        pdm_leg_caller=0x08084BCA,
        pdm_sng_fn=0x08076924,
        pdm_sng_caller=0x08084B46,
        pdm_setlang_tail=0x08076674,
        pdm_sethl_disp=0x08076D9C,
        pdm_sethl_ret=0x08076E30,
        pdm_click_hit=0x080762D0,
        pdm_click_remap=0x080762FC,
        pdm_click_disp=0x08076310,
        pdm_click_ign=0x0807631C,
        s1_pdm_cb=0x080835C8,
        s1_pdm_cb_cmp=0x080835DE,
        s1_pdm_cb_ret=0x08083610,
        s1_tick_slot=0x080B95BC,
        s1_tick_orig=0x08085679,
        app_get_inst=0x0809B530,
        goto_preset=0x0803E4D8,
        goto_s1_west=0x0803E350,
        goto_sv_west=0x0803E3C0,
        preset_exit_bw=0x08060470,
        enc12_inc_cmp=0x080288EC,
        enc12_clk_cmp=0x08027328,
        enc12_clk_exit=0x0802725A,
        step_wheel_n_addr=0x08069038,
        step_item_upd=0x0807AA5C,
        step_sel_fn=0x0808D358,
        step_sync_fn=0x0808D4F0,
        step_anim_fn=0x0809400A,
        enc_step_cw_cmp=0x080298A4,
        unpack_grp_cmp=0x08023728,
        unpack_syscfg_cmp=0x08023908,
        unpack_multi_cmp=0x08023FF4,
        preset_grp_cmp=0x080244D4,
        preset_multi_cmp=0x08024542,
        preset_syscfg_cmp=0x08024624,
    ),
)

_BASE_DEVICE = x3pro_family.make_device_dict(SPEC)
DEVICE = dict(_BASE_DEVICE)
DEVICE["options"] = [
    {
        "id": "mode",
        "type": "enum",
        "default": "keybtn",
        "label": "密钥开关方式",
        "desc": "keybtn：独立第 15 项触摸屏 KEY Mode + 抗重放 + 主屏金黄 KEY 徽标 + 长按 PA6 同步（推荐，不占引闪距离与 ID）；"
                "id99：旧版 ID=99 开关（兼容回退，SYNC = KEY ^ 99）",
        "risk": "low",
        "filename_tag": {"id99": "id99"},
        "choices": [
            {"value": "keybtn", "label": "独立触摸屏 KEY Mode / 长按 PA6（推荐，不占 ID 与引闪距离）"},
            {"value": "id99", "label": "旧版 ID=99 开关（兼容回退）"},
        ],
    },
    *_BASE_DEVICE["options"],
    x3pros_group.OPTION,
    x3pro_battery.OPTION,
]

# 兼容 verify_x3pro_led_prog.py 外部常量引用
BASE = SPEC.base
SETTINGS = SPEC.settings
KEY_ON_FLAG_RAM = SPEC.key_on_flag_ram
BUSY_FLAG = SPEC.busy_flag
WRITE_REG = SPEC.write_reg
STROBE = SPEC.strobe
DELAY_US = SPEC.delay_us
GPIO_WRITE = SPEC.gpio_write
RADIO_WAKE = SPEC.radio_wake

ID_KEY_MODE = 99
ORD_SYNC_ID99 = common.ID_NUMERATOR // (ID_KEY_MODE + 1)  # 0x01F4


# ===========================================================================
# 旧版 ID=99 兼容回退引擎（复用 x3pro_family 全部公共组件，保留 v9.1.2 与 1/1024 缩放）
# ===========================================================================
def _build_id99_injection(key: int, led_mgr: bool = False,
                          base_image: bytes | None = None,
                          min_power: str = "1024",
                          overdrive_level: str = "1.1") -> tuple[bytes, dict]:
    a = x3pro_family._Asm(SPEC.inj_base)

    def _emit_addr(reg: int, addr: int) -> None:
        a.movw(reg, addr & 0xFFFF)
        a.movt(reg, (addr >> 16) & 0xFFFF)

    key99 = common.private_sync(key, ID_KEY_MODE)
    a.label("inj_sync")
    a.cmp_imm(0, ID_KEY_MODE)
    a.bne("sync_orig")
    a.movw(4, key99)
    a.b_w(SPEC.sync_cont)
    a.label("sync_orig")
    a.emit(SPEC.sync_orig_10)
    a.b_w(SPEC.sync_cont)

    def _tx_wrapper_id99(label: str, t_key: str, t_ord: str, t_orig: str) -> None:
        a.label(label)
        a.push(0x10, lr=True)
        _emit_addr(3, SPEC.settings)
        a.ldrb(3, 3, SPEC.id_off)
        a.cmp_imm(3, ID_KEY_MODE)
        a.bne(label + "_single")
        a.bl(t_key)
        if SPEC.dual_send:
            a.bl(t_ord)
            a.bl("set_key")
        a.pop(0x10, pc=True)
        a.label(label + "_single")
        a.bl(t_orig)
        a.pop(0x10, pc=True)

    _tx_wrapper_id99("inj_tx4", "tramp4_key", "tramp4_ord", "tramp4_orig")
    _tx_wrapper_id99("inj_tx2", "tramp2_key", "tramp2_ord", "tramp2_orig")

    a.label("inj_pump_c0")
    _emit_addr(3, SPEC.settings)
    a.ldrb(0, 3, SPEC.id_off)
    a.cmp_imm(0, ID_KEY_MODE)
    a.bne("pump_c0_non99")
    _emit_addr(3, SPEC.rf_dual_ram)
    a.ldrb(0, 3)
    a.cmp_imm(0, 0)
    a.bne("pump_c0_ord")
    a.bl("set_key")
    a.b_w("pump_c0_ret")
    a.label("pump_c0_ord")
    a.bl("set_ord")
    a.b_w("pump_c0_ret")
    a.label("pump_c0_non99")
    _emit_addr(3, SPEC.rf_dual_ram)
    a.ldrb(0, 3)
    a.cmp_imm(0, 0)
    a.beq("pump_c0_ret")
    a.movs(0, 0)
    a.strb(0, 3)
    a.bl("set_ord_cur")
    a.label("pump_c0_ret")
    a.emit(SPEC.rf_pump_c0_orig)
    a.b_w(SPEC.rf_pump_c0 + 4)

    a.label("inj_pump_c3")
    _emit_addr(3, SPEC.rf_dual_ram)
    a.ldrb(1, 3)
    a.cmp_imm(1, 0)
    a.bne("pump_c3_pass2_done")
    _emit_addr(1, SPEC.settings)
    a.ldrb(1, 1, SPEC.id_off)
    a.cmp_imm(1, ID_KEY_MODE)
    a.bne("pump_c3_advance")
    if SPEC.dual_send:
        a.movs(1, 1)
        a.strb(1, 3)
        a.movs(1, 0)
        a.strb(1, 0)
        a.strb(1, 5)
        a.b_w(SPEC.rf_pump_epi)
    a.label("pump_c3_pass2_done")
    a.movs(1, 0)
    a.strb(1, 3)
    _emit_addr(1, SPEC.settings)
    a.ldrb(1, 1, SPEC.id_off)
    a.cmp_imm(1, ID_KEY_MODE)
    a.bne("pump_c3_advance")
    a.push(0x05)
    a.bl("set_key")
    a.pop(0x05)
    a.label("pump_c3_advance")
    a.movs(3, 0)
    a.emit(SPEC.rf_pump_c3_orig)
    a.b_w(SPEC.rf_pump_c3 + 8)

    a.label("set_sync")
    a.push(0x10, lr=True)
    a.sub_sp(8)
    a.mov(4, 0)
    a.lsrs_imm(3, 4, 8)
    a.mov_sp(1)
    a.strb(3, 1, 0)
    a.strb(4, 1, 1)
    a.movs(2, 2)
    a.movs(0, 0x44)
    a.bl(SPEC.write_reg)
    a.add_sp(8)
    a.pop(0x10, pc=True)

    a.label("set_key")
    a.movw(0, key99)
    a.b_w("set_sync")

    a.label("set_ord")
    a.movw(0, ORD_SYNC_ID99 & 0xFFFF)
    a.b_w("set_sync")

    a.label("set_ord_cur")
    _emit_addr(3, SPEC.settings)
    a.ldrb(0, 3, SPEC.id_off)
    a.adds_imm3(0, 0, 1)
    a.movw(1, common.ID_NUMERATOR & 0xFFFF)
    a.udiv(2, 1, 0)
    a.mov(0, 2)
    a.b_w("set_sync")

    def _tramp_id99(label: str, resume: int, sync_word: int | None) -> None:
        a.label(label)
        a.push(0x10, lr=True)
        a.bl(SPEC.radio_wake)
        if sync_word is not None:
            a.movw(0, sync_word & 0xFFFF)
            a.bl("set_sync")
        a.b_w(resume)

    _tramp_id99("tramp4_key", SPEC.tx4_resume, key99)
    _tramp_id99("tramp4_ord", SPEC.tx4_resume, ORD_SYNC_ID99)
    _tramp_id99("tramp4_orig", SPEC.tx4_resume, None)
    _tramp_id99("tramp2_key", SPEC.tx2_resume, key99)
    _tramp_id99("tramp2_ord", SPEC.tx2_resume, ORD_SYNC_ID99)
    _tramp_id99("tramp2_orig", SPEC.tx2_resume, None)

    orig_img = base_image if base_image is not None else x3pro_family._load_firmware_from_relpath(SPEC.image)
    font_meta: dict[int, tuple[int, int, int]] = {}
    if led_mgr:
        glyphs_map = x3pro_family._get_led_glyphs()
        for fid, gl_va, gd_va, n_orig in (
            (33, SPEC.font33_glist, SPEC.font33_gdata, SPEC.font33_n),
            (43, SPEC.font43_glist, SPEC.font43_gdata, SPEC.font43_n),
        ):
            while len(a.buf) % 4:
                a.emit(b"\xff")
            ext_b, gl, gd, n_new = x3pro_family.build_font_extension(
                orig_img, SPEC.base, gl_va, gd_va, n_orig, glyphs_map[str(fid)], a.here(),
            )
            a.emit(ext_b)
            font_meta[fid] = (gl, gd, n_new)

    while len(a.buf) % 4:
        a.emit(b"\xff")
    ext_blob, extra_info = x3pro_family.build_extras_blob(
        SPEC.extras, orig_img, SPEC.base, SPEC.tgfx_get_text, SPEC.pa6_key_on_flag_ram, a.here(),
        touch_ui=False, power_ext=True,
        min_power=min_power, overdrive_level=overdrive_level,
    )
    a.emit(ext_blob)
    code = a.build()
    if len(code) > SPEC.inj_size:
        raise ValueError("id99 注入代码 %d B 超出 %d B" % (len(code), SPEC.inj_size))
    return code, {
        "inj_sync": a.labels["inj_sync"],
        "inj_tx4": a.labels["inj_tx4"],
        "inj_tx2": a.labels["inj_tx2"],
        "inj_pump_c0": a.labels["inj_pump_c0"],
        "inj_pump_c3": a.labels["inj_pump_c3"],
        "font_meta": font_meta,
        "extras": extra_info,
    }


def _id99_regions(key: int, led_mgr: bool = False,
                  base_image: bytes | None = None,
                  min_power: str = "1024",
                  overdrive_level: str = "1.1") -> list[tuple[int, bytes, bytes, str]]:
    inj_code, lay = _build_id99_injection(
        key, led_mgr=led_mgr, base_image=base_image,
        min_power=min_power, overdrive_level=overdrive_level,
    )

    def _bw(src: int, dst: int, pad: int = 0) -> bytes:
        asm = x3pro_family._Asm(src)
        asm.b_w(dst)
        for _ in range(pad):
            asm.nop()
        return asm.build()

    regs = [
        (SPEC.tx4, SPEC.tx4_orig, _bw(SPEC.tx4, lay["inj_tx4"]), "TX4 -> inj_tx4 (id99)"),
        (SPEC.tx2, SPEC.tx2_orig, _bw(SPEC.tx2, lay["inj_tx2"]), "TX2 -> inj_tx2 (id99)"),
        (SPEC.rf_pump_c0, SPEC.rf_pump_c0_orig, _bw(SPEC.rf_pump_c0, lay["inj_pump_c0"]), "RF_PUMP c0 (id99)"),
        (SPEC.rf_pump_c3, SPEC.rf_pump_c3_orig, _bw(SPEC.rf_pump_c3, lay["inj_pump_c3"], 2), "RF_PUMP c3 (id99)"),
        (SPEC.sync_patch_addr, SPEC.sync_orig_10, _bw(SPEC.sync_patch_addr, lay["inj_sync"], 3), "SYNC -> KEY^99 (id99)"),
    ]
    if not led_mgr:
        import x3pro_led_prog
        regs += x3pro_led_prog.modeling_regions(SPEC.extras.ver_id)
    if led_mgr:
        regs += x3pro_family.build_led_mgr_strings(
            SPEC.fm_str_patches,
            SPEC.fm_menu_cn_addr, SPEC.fm_menu_cn_orig, SPEC.fm_menu_cn_after,
            SPEC.fm_menu_en_addr, SPEC.fm_menu_en_orig, SPEC.fm_menu_en_after,
        )
        for fid, orig_gl, gl_lit, orig_gd, gd_lit, orig_n, n_insn in (
            (33, SPEC.font33_glist, SPEC.font33_glist_lit, SPEC.font33_gdata,
             SPEC.font33_gdata_lit, SPEC.font33_n, SPEC.font33_n_insn),
            (43, SPEC.font43_glist, SPEC.font43_glist_lit, SPEC.font43_gdata,
             SPEC.font43_gdata_lit, SPEC.font43_n, SPEC.font43_n_insn),
        ):
            gl, gd, n_new = lay["font_meta"][fid]
            regs += [
                (gl_lit, struct.pack("<I", orig_gl), struct.pack("<I", gl), "Font[%d] glyphs" % fid),
                (gd_lit, struct.pack("<I", orig_gd), struct.pack("<I", gd), "Font[%d] gdata" % fid),
                (n_insn, bytes([orig_n, 0x22]), bytes([n_new, 0x22]), "Font[%d] n" % fid),
            ]
    orig_img = base_image if base_image is not None else x3pro_family._load_firmware_from_relpath(SPEC.image)
    regs += x3pro_family.build_extras_regions(
        SPEC.extras, orig_img, SPEC.base, SPEC.tgfx_get_text, lay["extras"],
        touch_ui=False, power_ext=True,
        min_power=min_power, overdrive_level=overdrive_level,
    )
    regs.append((SPEC.inj_base, b"\xff" * len(inj_code), inj_code, "id99 注入区 (%d B)" % len(inj_code)))
    from families import shoot_x3
    if SPEC.inj_base + len(inj_code) > shoot_x3.PRO:
        raise ValueError("X3 Pro All-Shoot overlaps ID99")
    regs.extend(shoot_x3.regions(SPEC))
    return regs


def _detect_mode(patched: bytes) -> str:
    if len(patched) != SPEC.image_size:
        return "keybtn"
    o_inj = SPEC.inj_base - SPEC.base
    if bytes(patched[o_inj:o_inj + 2]) == b"AR":
        return "keybtn"
    o_ks = SPEC.keyscan_fn - SPEC.base
    if bytes(patched[o_ks:o_ks + 4]) != SPEC.keyscan_orig:
        return "keybtn"
    o_ui = SPEC.ui_dist_set_fn - SPEC.base
    if bytes(patched[o_ui:o_ui + len(SPEC.ui_dist_set_orig)]) != SPEC.ui_dist_set_orig:
        return "keybtn"
    return "id99"


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    key = common.validate_key(key)
    opts = common.normalize_options(DEVICE, options)
    controls = opts.pop("group_controls")
    battery = opts.pop("devinfo_batt")
    patched, log = _apply_base(data, key, opts)
    if battery:
        patched = x3pro_battery.install(SPEC, patched, log)
    patched = x3pro_panel.install(SPEC, patched, log)
    patched = x3pro_scene.install(SPEC, patched, log, x3pro_panel.ENTRIES["panel_main_screen"])
    if controls:
        patched = x3pros_group.apply(patched, log)
    return patched, log


def _apply_base(data: bytes, key: int, opts: dict) -> tuple[bytes, list[dict]]:
    if opts["mode"] == "keybtn":
        fam_opts = {k: v for k, v in opts.items() if k != "mode"}
        return x3pro_family.apply(SPEC, data, key, options=fam_opts)
    # id99 兼容模式
    if len(data) != SPEC.image_size:
        raise ValueError("固件长度不符")
    if common.sha256_hex(data) != SPEC.sha256:
        raise ValueError("固件 sha256 不符")
    led_mgr = bool(opts.get("led_mgr", False))
    led_prog = led_mgr
    min_power = str(opts.get("min_power", "1024"))
    overdrive_level = str(opts.get("overdrive_level", "1.1"))
    buf = bytearray(data)
    log: list[dict] = []
    kp_regions = _id99_regions(
        key, led_mgr=led_mgr, base_image=data,
        min_power=min_power, overdrive_level=overdrive_level,
    )
    for addr, before, after, desc in kp_regions:
        o = addr - SPEC.base
        if bytes(data[o:o + len(before)]) != before:
            raise ValueError("id99 补丁点 0x%08X 原始字节不符" % addr)
        buf[o:o + len(after)] = after
        log.append({"addr": addr, "offset": o, "before": before[:4].hex(" "), "after": after[:4].hex(" "), "desc": desc})
    patched = bytes(buf)
    if led_mgr and led_prog:
        patched = x3pro_family.overlay_led_prog(patched, SPEC.extras.ver_id, log, kp_regions, base=SPEC.base)
    return patched, log


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    key = common.validate_key(key)
    opts = common.normalize_options(DEVICE, options) if options is not None else None
    controls = opts.pop("group_controls") if opts is not None else None
    base, checks = x3pros_group.verify_and_restore(patched, controls)
    if not all(ok for ok, _ in checks):
        return checks
    base, scene_checks = x3pro_scene.restore(SPEC, base, x3pro_panel.ENTRIES["panel_main_screen"])
    checks.extend(scene_checks)
    if not all(ok for ok, _ in scene_checks):
        return checks
    base, panel_checks = x3pro_panel.restore(SPEC, base)
    checks.extend(panel_checks)
    if not all(ok for ok, _ in panel_checks):
        return checks
    battery = opts.pop("devinfo_batt") if opts is not None else None
    base, level = x3pro_battery.restore(SPEC, base, battery)
    if not all(ok for ok, _ in level):
        return checks + level
    return checks + level + _verify_base(base, key, opts)


def _verify_base(patched: bytes, key: int, opts: dict | None) -> list[tuple[bool, str]]:
    if opts is None:
        mode = _detect_mode(patched)
        if mode == "keybtn":
            return x3pro_family.verify(SPEC, patched, key, options=None)
        led_mgr = x3pro_family._detect_led_mgr(SPEC, patched)
        led_prog = x3pro_family.detect_led_prog(patched, base=SPEC.base)
        min_power, overdrive_level = x3pro_family._detect_power_ext(SPEC, patched)
    else:
        mode = opts["mode"]
        if mode == "keybtn":
            fam_opts = {k: v for k, v in opts.items() if k != "mode"}
            return x3pro_family.verify(SPEC, patched, key, options=fam_opts)
        led_mgr = bool(opts.get("led_mgr", False))
        led_prog = led_mgr
        min_power = str(opts.get("min_power", "1024"))
        overdrive_level = str(opts.get("overdrive_level", "1.1"))

    # id99 兼容模式离线 + Unicorn 验证
    eff_lp = bool(led_mgr and led_prog)
    out: list[tuple[bool, str]] = []
    out.append((len(patched) == SPEC.image_size, "固件长度 %d B (mode=id99 led_mgr=%s led_prog=%s min=1/%s od=%s)" % (len(patched), led_mgr, eff_lp, min_power, overdrive_level)))
    if len(patched) != SPEC.image_size:
        return out
    cur = x3pro_family.unpatch_led_prog(patched, SPEC.extras.ver_id, base=SPEC.base) if eff_lp else patched
    buf = bytearray(cur)
    regs = _id99_regions(
        key, led_mgr=led_mgr, base_image=cur,
        min_power=min_power, overdrive_level=overdrive_level,
    )
    for addr, before, after, desc in regs:
        o = addr - SPEC.base
        got = bytes(cur[o:o + len(after)])
        out.append((got == after, "id99 补丁点 0x%08X (%s)" % (addr, desc)))
        buf[o:o + len(before)] = before
    orig = bytes(buf)
    out.append((common.sha256_hex(orig) == SPEC.sha256, "id99 还原后与原版 sha256 精确匹配"))
    out += x3pro_family.check_power_ext_common(
        patched, SPEC.base, SPEC.extras, tgfx_get_text=SPEC.tgfx_get_text,
        min_power=min_power, overdrive_level=overdrive_level,
    )
    out.append(x3pro_family._check_rf_pump_common(
        patched, SPEC.base, key, SPEC.rf_pump, SPEC.rf_enq, SPEC.write_reg, SPEC.strobe, SPEC.gpio_write,
        SPEC.settings, SPEC.busy_flag, SPEC.rf_head_ram, SPEC.rf_fifo, SPEC.rf_dual_ram,
        SPEC.pa6_key_on_flag_ram, False, ident=99, key_on=1, pkt=b"\xd5\x89\x00\x00",
        patched_mode=True, dual_send=SPEC.dual_send, id99_mode=True, ord_sync_override=ORD_SYNC_ID99,
        desc_prefix="[id99] ",
    ))
    if eff_lp:
        out += x3pro_family.check_led_prog_joint_common(
            patched, orig, SPEC.base, key, SPEC.extras.ver_id,
            SPEC.settings, SPEC.busy_flag, SPEC.tx_buf,
            SPEC.write_reg, SPEC.strobe, SPEC.delay_us, SPEC.gpio_write,
            SPEC.rf_pump, SPEC.rf_enq, SPEC.rf_head_ram, SPEC.rf_fifo, SPEC.rf_dual_ram,
            SPEC.pa6_key_on_flag_ram, touch_ui=False, dual_send=SPEC.dual_send, fixed_key_id=99,
        )
    return out
