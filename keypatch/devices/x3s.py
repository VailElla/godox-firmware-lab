# -*- coding: utf-8 -*-
"""Godox X3-S（X3 S 引闪器）V1.25 —— 私有密钥补丁模块。

两种模式
--------
1. **keybtn（默认，v2）** —— 机内开关 + 双发核心（对应 X3-C 的 keybtn 方案）：
   * **长按拨轮/M/C ≈1.5s 切换密钥模式**（KEY_ON 标志字节 0x20001080 取反）；
   * 密钥模式（KEY_ON=1）下，每个要发的帧发两次：
       ① 写 CC2500 SYNC = 私有 KEY → 发送（密钥灯收到）
       ② 现算并写 SYNC = floor(50024/(当前ID+1)) → 再发送（同 CH/同 ID 的普通灯收到）
     发完同步字停留在普通同步字（= 原版同 ID 状态）。
   * 关闭密钥模式（KEY_ON=0）→ 完全原版单发。
   * 兼容旧触发条件：ID == 99 且 ID-OFF 标志 == 0 时也算密钥模式（与 X3-C v3 一致）。
2. **fixed（v1，历史）** —— 固定 KEY：同步字恒等于私有 KEY（无开关、无双发）。

实现（全部原位字节补丁，文件长度不变 1,012,268 B）
--------------------------------------------------
* 核心（双发）：把两个「组帧函数」入口改成 4 字节 B.W，跳到 0x080EE000 注入代码：
      send_short(cmd)              0x0801184C -> INJ_SHORT
      send_property(group,key,val) 0x080117E8 -> INJ_PROP
  注入代码用「蹦床」重建被覆盖的 4 字节序言（push + ldr r4,=0x40020414）再 B.W 回
  原函数 +4，原版组帧/发送逻辑 100% 保留。
* 按键（开关）：把按键扫描函数根 0x0800CBD0 入口改成 B.W，跳到 0x080EE400 注入：
  先执行原序言 `2de9f05f`，再跑手势检测（读键 API 0x08022D9C；PA9 mask 0x200 =
  拨轮/M/C），长按 30 次扫描 → `KEY_ON ^= 1`；松开清零。之后 B.W 回原函数体 +4。
  **不修改**原版长按阈值（PA9 本身无原版长按动作），短按/其它键逻辑完全不动。

证据（详见 keypatch/dev/x3s/NOTES.md、devices/x3s/README.md）
-------------------------------------------------------------
* X3-S 与 X3-C 是同一套代码的机型构建，关键函数逐字节相同、地址分段平移：
      send_short   0x080118B0 -> 0x0801184C (-0x64)
      send_property 0x0801184C -> 0x080117E8 (-0x64)
      set_sync/set_channel/写寄存器/延时/按键扫描/读键/低层发送 -> 统一 -0x118
        （set_sync 0x08014864->0x0801474C、按键扫描 0x0800CC30->0x0800CBD0、
          读键 0x08022EB4->0x08022D9C、WriteReg 0x08023540->0x08023428、
          低层发2字节 0x0801712C->0x08017014、低层发4字节 0x0801708C->0x08016F74）
* 注入区取主固件尾部擦除态 0x080EE000（core，1 KiB）与 0x080EE400（按键，2 KiB）：
  该区间（0x080ECE04 起约 0xB1FC 字节）全 0xFF，全镜像无字面量/分支引用。
* KEY_ON=0x20001080 及手势计数 0x20001096..0x20001099 在 X3-S 全镜像无字面量引用；
  **用 X3-C 的 Unicorn 整机模拟机加载 X3-S 原版镜像实测**：启动 BSS 清零只在
  PC=0x08004A88 写一次 0（之后 30 万条指令内再无其它写），是安全 RAM 字节。

风险 / 未确认
-------------
1. 无实机验证：静态 + Unicorn 调用级 + 整机模拟器（X3-C 模拟机加载 X3-S）验证。
   刷机前请确认官方 G3 工具能识别设备，保留原版 bin。
2. 键位映射沿用 X3-C 实机结论（PA9=拨轮/M/C），X3-S 按键扫描代码与 X3-C 逐字节相同，
   若实机手感/键位不符，改 BTN0_PORT/BTN0_MASK 一个常量重生成即可。
3. KEY_ON 是 **RAM 版**：关机/换电池后复位为 0（= 普通模式），需要重新长按开启。
4. 长按阈值为 30 次扫描（按主循环节奏估算 ≈1.5s，与 X3-C 相同），可改常量后重生成。
5. 双发是顺序发送，密钥模式下每帧耗时约 2 倍；普通模式无额外开销。
6. 硬件同步字不是密码学认证：SDR 抓包理论上可克隆。
"""
from __future__ import annotations

import os
import struct
import sys

# 允许 `import common`（keypatch 目录），与 keypatch.py 的加载方式一致。
_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

import common  # noqa: E402
from families import x3_family, x3_shutter  # noqa: E402

RAM_DIST = x3_family.RAM_DIST          # 0x20000056: 原版引闪距离(0=1-100m->KEY OFF, 1=0-30m->KEY ON)
LEGACY_KEY_ON_FLAG_RAM = x3_family.LEGACY_KEY_ON_FLAG_RAM  # 0x20001080
KEY_ON_VAL = x3_family.KEY_ON_VAL      # 1
KEY_OFF_VAL = x3_family.KEY_OFF_VAL    # 0

UI_SPEC = x3_family.X3Spec(
    device_id="x3s",
    name="Godox X3-S (X3 S trigger)",
    model="X3-S",
    firmware_version="V9.1.2",
    image="devices/x3s/firmware/X3_S_v1.25_app.bin",
    sha256="3cd40ef3f91369d3147c538cf6745f9308d82e14ad94c9bad9c8f129e0753e4d",
    out_name="X3_S_v1.25_app_key{key:04X}.bin",
    container_name="X3S_v1.25_app_key{key:04X}_container.bin",
    image_size=1_012_268,
    sync_fn=0x0801474C,
    set_channel=0x080146FC,
    send_short=0x0801184C,
    send_prop=0x080117E8,
    write_reg=0x08023428,
    write_cmd=0x08023408,
    delay=0x0802319E,
    low_send_short=0x08017014,
    low_send_prop=0x08016F74,
    keyscan_fn=0x0800CBD0,
    keyscan_long1_cmp=0x0800CCB4,
    keyscan_long2_cmp=0x0800CD16,
    read_key=0x08022D9C,
    hotshoe_fire=0x0800926C,
    hotshoe_prearm=0x08016FC0,
    hotshoe_prearm_chk=0x080092F2,
    hotshoe_fallback_19=0x0800934E,
    prearm_flag_ram=0x20000149,
    id_ram=0x20000055,
    id_off_flag_ram=0x20000143,
    tx_gate_ram=0x20000146,
    tx_buf_ram=0x20000152,
    key_on_flag_ram=0x20000E09,
    legacy_key_on_flag_ram=LEGACY_KEY_ON_FLAG_RAM,
    ram_dist=RAM_DIST,
    btn_cnt16_ram=0x20001096,
    btn_streak_ram=0x20001098,
    dist_cb=0x080117B4,
    lv_get_idx=0x0802EC7A,
    ui_busy_ram=0x200004C4,
    dist_pa_fn=0x0801286C,
    dist_pa_patch=0x080128A0,
    dist_pa_orig=bytes.fromhex("4621"),
    save_wrap=0x08013A68,
    save_flag_ram=0x20000134,
    save_shadow_ram=0x20000D80,
    cc2500_tx_prep=0x08010B08,
    cc2500_write_txfifo=0x0802341E,
    cc2500_rx_restore=0x08010AC0,
    freq_table_addr=0x08045270,
    lv_font_get_dsc_fn=0x0802AE01,
    lv_font_get_bmp_fn=0x0802AD19,
    lv_font_get_glyph_dsc_api=0x0802AD52,
    boot_clamp_pop=0x08026532,
    version_table_addr=0x080073D0,
    version_table_orig=b"v0.98\x00\x00\x00v1.37\x00\x00\x00v1.25\x00\x00\x00v1.27\x00\x00\x00v1.21\x00\x00\x00v1.11\x00\x00\x00",
    str_en_addr=0x080ECB14,
    str_cn_addr=0x080ECBF4,
    str_on_addr=0x080114F4,
    str_off_addr=0x0801150C,
    font_cn_addr=0x08067AF8,
    font_en_addr=0x0804EC30,
    page_switch=0x08006F10,
    set_menu_build=0x08014790,
    set_menu_hook=0x08014980,
    set_menu_cb=0x08015958,
    set_menu_cb_cmp=0x08015974,
    obj_card_fn=0x08006224,
    obj_rect_fn=0x08010A68,
    lbl_create_fn=0x08025426,
    lv_obj_set_bg_color=0x08031464,
    lv_obj_set_bg_opa=0x0803147C,
    lv_obj_set_radius=0x0803157E,
    lv_color_rgb=0x08027C20,
    lv_color_white=0x08027EA0,
    lv_obj_add_event_cb=0x0802D862,
    lv_label_set_text=0x0802D224,
    font_big45_addr=0x0805C8D4,
    # ---- 主屏顶栏电量纯数字显示（**已停用，2026-12-11 用户要求移除**）----
    # 顶栏数字经实机前评估后放弃，改为只在「设置 → 设备信息」页显示一行
    # `Battery: NN%`（见下方 devinfo_* 配置）。此处把 batt_ratio_hook 置 0
    # 使 has_batt_num=False，顶栏注入段与顶栏几何/去抖断言一并退出构建；
    # **batt_snprintf / batt_txt_lo / batt_txt_hi 必须保留**——设备信息页共用它们。
    # 若要恢复顶栏显示：把下面这一行改回 0x08005E94 即可（其余字段仍完整保留）。
    batt_ratio_hook=0,                           # 0 = 停用顶栏电量（原值 0x08005E94）
    batt_ratio_hook_orig=bytes.fromhex("43490a78"),
    batt_ratio_resume=0x08005E98,
    batt_gate_ram=0x20000068,                    # 原版 0x08005E94 的 pool 目标（门控字节）
    batt_permille_ram=0x20001244,                # 该 32-bit word 在全镜像无真实 PC 相对引用
    batt_lbl_ram=0x20001248,
    batt_last_ram=0x2000124C,
    batt_buf_ram=0x20001250,                     # 8B 文本缓冲
    batt_x_ofs=332,                              # 电池图标 ink 299..329 之后，右侧留白 12.5px
    batt_font_addr=0x08048880,                   # font_16（16px，比顶栏 CH/30 小一号）
    batt_snprintf=0x08004C48,
    batt_txt_lo=630,                             # 低电关机门限 0x276
    batt_txt_hi=820,                             # 满格门限 table[3]
    batt_inj_base=0x080F5200,
    batt_inj_size=0x800,
    # ---- 设备信息页「电池电量」行（Battery: NN%）----
    # 建标挂载点：0x08007348 = `add sp,#0x10` + `mov r0,r4`（合计 4B），
    # 它是设备信息页构建函数 0x08006FD8 在「创建升级按钮 + 设定背景」之后的收尾。
    # ★★★ parent 必须取寄存器 r7（原版全函数 18 处 `mov r0,r7` 同源），
    #     绝不可读 [devinfo_page_ram]=0x2000050C —— 该对象在 0x08014B6E 被
    #     lv_obj_clean 清空，属屏幕级对象，挂错层级会让升级按钮消失（2026-12-13 真机回归）。
    # 注入后重放两条原指令，再 B.W 回 0x0800734C（`pop.w {r4,r5,r6,r7,r8,lr}`）续跑。
    devinfo_build_fn=0x08006FD8,                  # 页面构建函数入口（端到端守卫完整跑它）
    devinfo_parent_reg=7,                         # ★ 显式声明：0x08006FDC `mov r7,r0`（不依赖类默认值）
    devinfo_build_hook=0x08007348,
    devinfo_build_hook_orig=bytes.fromhex("04b02046"),
    devinfo_build_resume=0x0800734C,
    # 刷新挂载点：page 13（设备信息页）每帧段的**唯一出口**——全镜像 22 处分支
    # （08014B8C/08014C08/08014C78/…/08015248）全部汇入 0x0801526C，
    # 因此挂这里可覆盖所有分支。原版结构：
    #   0801526C  ldrb r0,[r6,#7]     <- 被替换的 4B 对
    #   0801526E  cmp  r0,#0
    #   08015270  beq.w 0x8014b0a
    #   08015274  ldr r0,[pc,#0x78] …
    devinfo_frame_hook=0x0801526C,
    devinfo_frame_hook_orig=bytes.fromhex("f0790028"),
    devinfo_frame_resume=0x08015274,              # r0 != 0 -> 原版 `ldr r0,[pc,#0x78]` 处
    devinfo_frame_zero_target=0x08014B0A,         # r0 == 0 -> 原版 `beq.w 0x8014b0a`
    # page 13 根容器句柄槽：全镜像仅 1 处字面量引用（0x08014E3C 的 pool）
    devinfo_page_ram=0x2000050C,
    # RAM 槽：0x20012B00.. 位于 0x20012709（唯一引用来自我们自己的 USB 注入区）
    # 与 0x20014010 之间 6.4 KB 的空档内，相邻既有字面量基址均 > 0x400 之外，
    # 不可能被「基址 + 寄存器索引」的表访问波及。
    devinfo_lbl_ram=0x20012B00,                  # 电量 label 句柄
    devinfo_last_ram=0x20012B04,                 # 上次写入的百分比（0xFF=必刷新）
    devinfo_buf_ram=0x20012B08,                  # 24B 文本缓冲
    devinfo_permille_ram=0x20012B20,             # permille 快照（顶栏未启用时也要有源）
    # 顶栏电量与设备信息页电量都要 permille，但同一 4B 挂载点不能挂两条远跳转。
    # 这里让设备信息页**独占**自己的落盘钩（与顶栏同址、同源语义），
    # 顶栏关闭时就由本钩提供数据，互不覆盖。
    devinfo_permille_hook=0x08005E94,
    devinfo_permille_hook_orig=bytes.fromhex("43490a78"),
    devinfo_permille_resume=0x08005E98,
    devinfo_x_ofs=20,                            # 与「Model: 」「Firmware: 」同列
    devinfo_y_ofs=144,                           # Firmware 行(y=104) 下方，升级按钮(y=364) 之上
    devinfo_font_addr=0x0804EC30,                # font_en（29px，与同页两行信息一致）
    devinfo_inj_base=0x080F5A00,                 # 全 0xFF 空闲区，止于 0x080F5FFF
    devinfo_inj_size=0x600,
    led_inj_base=0x080EF000,
    inj_base=0x080EE000,
    btn_inj_base=0x080EE400,
    ui_inj_base=0x080F3000,
    ui_inj_size=0x1000,
    topbar_hook_bw=0x0800E27A,
    topbar_hook_bw_orig=bytes.fromhex("2af037b8"),
    topbar_update=0x080382EC,
    topbar_update_pop=0x08038488,
    lv_obj_is_valid=0x080302A0,
    lv_obj_add_flag=0x0802D90A,
    lv_obj_clear_flag=0x0802E1BA,
    lv_roller_set_options=0x08031DC8,
    lv_roller_set_selected=0x08031EA2,
    lv_roller_get_selected=0x08031D30,
    lv_obj_set_style_text_font=0x080315B4,
    font_16_addr=0x08048880,
    font_pwr59_addr=0x080DFC50,
    format_power=0x0800779C,
    power_step=0x0801A274,
    bar_max=0x0800AE58,
    bar_max_orig=bytes.fromhex("07490a78"),
    bar_pos=0x0800AE80,
    bar_pos_orig=bytes.fromhex("0f490978"),
    slider_val2pwr=0x0800AD30,
    multi_fmt=0x0800FF18,
    multi_lbl_set1=0x0800FB28,
    multi_lbl_set1_orig=bytes.fromhex("1df07cfb"),
    multi_lbl_set2=0x0801084C,
    multi_lbl_set2_orig=bytes.fromhex("1cf0eafc"),
    minpwr_opts_hook=0x08015C58,
    minpwr_sel_bl=0x08015EA6,
    minpwr_sel_bl_orig=bytes.fromhex("1bf0fcff"),
    min_power_cb=0x08015F1C,
    step_cb=0x08015FA0,
    reset_settings=0x08007420,
    boot_clamp_fn=0x08026278,
    boot_clamp_pwr=0x08026318,
    boot_clamp_step=0x08026424,
    all_dec_chk=0x0801B5B6,
    all_inc_chk=0x0801B67E,
    all_step_top1=0x0800A52E,
    all_step_top1_orig=bytes.fromhex("49b20ff0a0fe88f80100"),
    all_step_top2=0x0800A766,
    calc_all_headroom=0x080095B0,
    all_step_top2_orig=bytes.fromhex("49b20ff084fd88f80100"),
    # ---- 顶栏图标区间收紧重排（消除 KEY 徽章与 ic138 的 12px 重叠）----
    # ★ 原版电池图标 batt 位置**冻结**在 x=299，永不参与重排（用户明确要求）。
    # 5 个图标在窗口 [KEY_R=150, BATT_L=299) 内右端锚定、**相邻 ink 间隙恒为 8px** 布排
    # （含喇叭 ic267 → 电池 batt 这一对，全链同值）。以下坐标为**实测**值：
    #   隐 ic172（稳态最紧，4 个）  ic138=176  —[隐]        ic204=208  ic239=244  ic267=268  batt=299
    #   隐 ic204（稳态，4 个）      ic138=181  ic172=213    —[隐]      ic239=244  ic267=268  batt=299
    #   隐两者（稳态，3 个）        ic138=211  —[隐]        —[隐]      ic239=244  ic267=268  batt=299
    #   5 图标（瞬时态，不重排）    回退原版：138/172/204/239/267/batt=299
    # ★ 原版可见性互斥：ic138 可见要求 [0x2000005A]==0，ic172 可见要求 !=0
    #   => 稳态最多 4 个图标（不存在「ic172 与 ic204 都在」的 4 图标组合，
    #      因为 ic138 恒显 + ic172 显 + ic204 显 + ic239 + ic267 就是 5 个）。
    #   若运行期出现 5 个同时可见（create 期 5A==1 之后被写成 0，
    #   而 update 从不隐藏 ic172），g=8 会越界 KEY => 该帧**回退原版、不重排**。
    # 稳态最紧组合 ink 区间：ic138 176..201 / ic204 209..235 / ic239 245..260 / ic267 269..291 / batt 299..328
    # 左端呼吸位（KEY 右缘 150 → ic138 ink 176）= 26px；补位时空档全部堆到左端。
    # CH(43)/30(78)/KEY(112)/batt(299) 四者零改动。详见 docs/PLAN-TOPBAR-REFLOW.md。
    # 置 False = 保持原版左端固定（逐字节一致），供考古/调试与 verify 切换。
    topbar_reflow=True,
    # 度量真源：(name, slot_off, orig_x, box_w, ofs_x)；slot_off 对应 [0x200422F8 + off]。
    # ★ 槽位顺序**不是**从左到右（ic204 在 +0x08，ic138 在 +0x0c，ic172 在 +0x10）。
    topbar_icon_geom=(
        ("ic138", 0x0C, 138, 25, 0),
        ("ic172", 0x10, 172, 22, 1),
        ("ic204", 0x08, 204, 27, 1),
        ("ic239", 0x14, 239, 16, 0),
        ("ic267", 0x18, 267, 23, 0),
    ),
    topbar_batt_x=299,                           # 冻结：batt ink 299..329，永不移动
    topbar_batt_box_w=30,
    topbar_key_x=112,                            # KEY 徽章 ink 112..150
    topbar_key_w=38,
    # ★ 相邻图标的 **ink 边缘** 间距（含 ic267→batt）。不用 x 坐标 pitch：
    #   各 box_w/ofs_x 不同，那样 ink 间隙必然发散（旧方案实测 7/7/4/9/3）。
    #   ★★ 单档设计（2026-12-13 定稿）：原版 ic138 与 ic172 的可见性互斥
    #     （[0x2000005A]==0 才显 ic138、!=0 才显 ic172），「5 图标满载」物理不可达，
    #     两档的前提不成立且方向相反（可达的 4 图标态反而拿更紧的档）。
    #     => 统一 8px。任一可达组合下 ic138 左缘 >= 176，距 KEY 右缘 150 有 26px 余量。
    #   预算：Σbox_w=113，5 图标窗口 149 → 5g 后剩余 36-5g；g=8 时为 -4 => 故 5 图标回退原版。
    topbar_icon_gap=8,                           # 唯一档位（等 ink 间隙）
    topbar_gap_to_key=3,                         # 左端呼吸位下限（构建期校验，不参与布排）
    topbar_reflow_align_fn=0x0802DA2C,           # lv_obj_align(obj, align, x, y)
    # 脏检测快照：0x20012B40 经索引感知扫描确认零字面量引用、零「基址+索引」可达，
    # 且紧邻 devinfo 段（止于 0x20012B23）之后的连续无引用带。
    topbar_reflow_ram=0x20012B40,
    topbar_handle_tab=0x200422F8,                # 顶栏 8 个对象句柄表（8 槽 x 32 位）
    # ★★ 这两个字段名的数字/字母**不代表它们控制的图标**（旧命名，已订正归属）。
    #   语义权威来自顶栏创建函数的反汇编（0x08015xxx 区，见 _emit_topbar_reflow 注释）：
    #     topbar_hide68_flag = 0x2000005A  -> 实际控制 **ic172**，隐藏条件 `== 0`（!=0 显示）
    #     topbar_hideB_flag  = 0x200003DC  -> 实际控制 **ic204**（读 [+0xb]），隐藏条件 `== 1`
    #   字段名保留仅为兼容既有 spec 与考古脚本；任何判定一律按上述语义。
    topbar_hide68_flag=0x2000005A,               # 实测控制 ic172：==0 隐藏（!=0 显示）
    topbar_hideB_flag=0x200003DC,                # 实测控制 ic204（[+0xb]）：==1 隐藏
)

DEVICE = x3_family.make_device_dict(UI_SPEC)

BTN_BEEP_CMD = 0x00                # 无闪光提示短帧 [D5 00]：密钥灯收到后蜂鸣器响一声、不闪光

# ---- 镜像 -------------------------------------------------------------------
BASE = 0x08004800
IMAGE_SIZE = 1012268

# ---- v1「固定 KEY」补丁点（保留给 fixed 模式/历史对照） ----------------------
SYNC_FN = 0x0801474C               # void rf_set_id(uint8_t id)：写 CC2500 SYNC1/SYNC0
PATCH_MOVW_ADDR = 0x0801474E       # movw r1, #0xC368 -> movw r1, #KEY
PATCH_DIV_ADDR = 0x08014752        # adds r0, r0, #1 -> movs r0, #1
ORIG_MOVW = bytes.fromhex("4cf26831")
ORIG_DIV = bytes.fromhex("401c")
NEW_DIV = bytes.fromhex("0120")

ORIG_FN_HEAD = bytes.fromhex(
    "10b54cf26831401cb1fbf0f4210a0420"
    "0ef064fee1b205200ef060fe14200ef0"
)
assert len(ORIG_FN_HEAD) == 32

# ---- 组帧函数（核心双发入口跳转点） ----------------------------------------
SEND_SHORT = 0x0801184C            # send_short(cmd)
SEND_PROP = 0x080117E8             # send_property(group, key, value)
SEND_SHORT_ENTRY = bytes.fromhex("10b50a4c")    # push {r4,lr}; ldr r4,[pc,#0x28]
SEND_PROP_ENTRY = bytes.fromhex("70b50b4c")     # push {r4,r5,r6,lr}; ldr r4,[pc,#0x2c]
SEND_SHORT_RESUME = 0x08011850     # 原函数体（跳过前 4 字节）
SEND_PROP_RESUME = 0x080117EC

# ---- 注入区：主固件尾部擦除态 0xFF（全镜像无字面量/分支引用） ---------------
INJ_BASE = 0x080EE000
INJ_SIZE = 0x400                   # 预留 1 KiB（实际注入约 0x150 字节）
INJ_END = INJ_BASE + INJ_SIZE
INJ_ORIG = b"\xff" * INJ_SIZE

# ---- 辅助函数（Unicorn 验证里替换为记录/跳过桩） ----------------------------
WRITE_REG = 0x08023428             # CC2500_WriteReg(reg=r0, value=r1)
WRITE_CMD = 0x08023408             # CC2500_Strobe(cmd=r0)
DELAY = 0x0802319E                 # delay(n=r0)
LOW_SEND_SHORT = 0x08017014        # 低层：发送 2 字节 FIFO 帧
LOW_SEND_PROP = 0x08016F74         # 低层：发送 4 字节 FIFO 帧
SET_CHANNEL = 0x080146FC           # 设置信道（0-based）
SET_SYNC = 0x0801474C              # 按 ID 设置同步字（原版；广播后恢复用）

# ---- RAM 变量（与 X3-C 同布局；均由 X3-C 模拟器实证/本模块验证） -------------
ID_RAM = 0x20000055                # 当前 ID 字节（0..99）
ID_OFF_FLAG_RAM = 0x20000143       # ID-OFF/特殊状态标志
KEY_ON_FLAG_RAM = UI_SPEC.persisted_key_ram  # 机内密钥开关：独立持久化影子字节 0x20000E09 (save_shadow+0x89)，0=KEY OFF，1=KEY ON
TX_GATE_RAM = 0x20000146           # 组帧发送门控（本补丁不写，仅测试时清零）
TX_BUF_RAM = 0x20000152            # 组帧缓冲区（SEND_SHORT 0x08011880 / LOW_SEND_SHORT 0x08017064 实证）
SAVE_FLAG_RAM = 0x20000134         # 主循环 Flash 设置保存请求标志
SAVE_SHADOW_RAM = 0x20000D80       # 设置结构内存影子基址（+0x76 对应 RAM_DIST）
SAVE_SHADOW_DIST_OFFSET = 0x76

ID_KEY_MODE = 99                   # 兼容旧方案：ID == 99（且 ID-OFF==0）也算密钥模式
SYNC_NUMERATOR = common.ID_NUMERATOR   # 50024 = 0xC368

# ---- 物理按键（长按开关） ----------------------------------------------------
KEYSCAN_FN = 0x0800CBD0            # 按键扫描（main 0x08034202 每主循环调用一次）
KEYSCAN_RESUME = 0x0800CBD4
KEYSCAN_ENTRY_BEFORE = bytes.fromhex("2de9f05f")  # push.w {r4..r8,sb,sl,fp,ip,lr}
KEYSCAN_LONG1_CMP = 0x0800CCB4     # cmp r0,#0x28（bit1 原版长按阈值，本补丁不改）
KEYSCAN_LONG2_CMP = 0x0800CD16     # cmp r0,#0x1E（bit2 原版长按阈值，本补丁不改）
KEYSCAN_CMP_BEFORE = bytes.fromhex("2828")
KEYSCAN_CMP2_BEFORE = bytes.fromhex("1e28")

BTN_INJ_BASE = 0x080EE400          # core 用 0x080EE000..0x080EE150
BTN_INJ_SIZE = 0x800               # 0x080EE400..0x080EEC00
BTN_INJ_ORIG = b"\xff" * BTN_INJ_SIZE

GPIOA_BASE = 0x40020000
BTN0_PORT, BTN0_MASK = GPIOA_BASE, 0x0200     # PA9 = 拨轮/M/C（X3-C 实机结论）
READ_KEY = 0x08022D9C              # gpio_read_key(port, mask)：返回 0=按下

BTN_RAM5_CNT16 = 0x20001096        # u16 长按计数
BTN_RAM5_STREAK = 0x20001098       # u8 连续按下次数（去抖）
BTN_KEYBTN5_TICKS1 = 30            # 1.5s：长按阈值（扫描次数）
BTN_KEYBTN5_WATCHDOG = 600         # 30s：异常一直按下时强制清零（防卡死）
BTN_KEYBTN5_DEBOUNCE = 3           # 连续 3 次同状态才计数（去抖）

# ---- Unicorn 测试用内存布局 -------------------------------------------------
UC_FLASH_ALIGN = 0x08004000
UC_FLASH_SIZE = 0x100000
UC_RAM = 0x20000000
UC_RAM_SIZE = 0x80000
UC_PERIPH = 0x40000000
UC_PERIPH_SIZE = 0x100000
UC_STACK = 0x20047000
UC_SENTINEL = 0x20046000


# ===========================================================================
# 极小 Thumb-2 汇编器（只覆盖本补丁用到的指令）
# ===========================================================================
def _pack16(hw: int) -> bytes:
    return struct.pack("<H", hw & 0xFFFF)


_COND = {
    "beq": 0xD000,
    "bne": 0xD100,
    "bcs": 0xD200,
    "bcc": 0xD300,
    "bhi": 0xD800,
}


class _Asm:
    """带标签/回填的两遍式 Thumb 汇编器。"""

    def __init__(self, base: int):
        self.base = base
        self.buf = bytearray()
        self.labels: dict[str, int] = {}
        self.fix: list[tuple[str, int, object]] = []

    def here(self) -> int:
        return self.base + len(self.buf)

    def label(self, name: str) -> None:
        if name in self.labels:
            raise ValueError("重复标签 %s" % name)
        self.labels[name] = self.here()

    def emit(self, b: bytes) -> None:
        self.buf += b

    # --- 指令 -----------------------------------------------------------
    def movs(self, rd: int, imm: int) -> None:
        if not (0 <= rd <= 7 and 0 <= imm <= 0xFF):
            raise ValueError("movs imm8 越界 rd=%r imm=%r" % (rd, imm))
        self.emit(_pack16(0x2000 | (rd << 8) | imm))

    def mov(self, rd: int, rm: int) -> None:
        if not (0 <= rd <= 7 and 0 <= rm <= 7):
            raise ValueError("mov reg T1 只支持 r0-r7")
        self.emit(_pack16(0x4600 | (((rd >> 3) & 1) << 7) | ((rm & 0xF) << 3) | (rd & 7)))

    def cmp_imm(self, rn: int, imm: int) -> None:
        if not (0 <= rn <= 7 and 0 <= imm <= 0xFF):
            raise ValueError("cmp imm8 越界")
        self.emit(_pack16(0x2800 | (rn << 8) | imm))

    def cmp_reg(self, rn: int, rm: int) -> None:
        self.emit(_pack16(0x4280 | ((rm & 7) << 3) | (rn & 7)))

    def ldrb(self, rd: int, rn: int, imm5: int = 0) -> None:
        self.emit(_pack16(0x7800 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rd & 7)))

    def strb_imm(self, rt: int, rn: int, imm5: int = 0) -> None:
        self.emit(_pack16(0x7000 | ((imm5 & 0x1F) << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldrh(self, rt: int, rn: int, byte_off: int) -> None:
        imm5 = byte_off // 2
        if byte_off % 2 or not (0 <= imm5 <= 0x1F):
            raise ValueError("ldrh 偏移需为 0..62 的偶数")
        self.emit(_pack16(0x8800 | (imm5 << 6) | ((rn & 7) << 3) | (rt & 7)))

    def strh(self, rt: int, rn: int, byte_off: int) -> None:
        imm5 = byte_off // 2
        if byte_off % 2 or not (0 <= imm5 <= 0x1F):
            raise ValueError("strh 偏移需为 0..62 的偶数")
        self.emit(_pack16(0x8000 | (imm5 << 6) | ((rn & 7) << 3) | (rt & 7)))

    def ldr(self, rt: int, rn: int, byte_off: int) -> None:
        imm5 = byte_off // 4
        if byte_off % 4 or not (0 <= imm5 <= 0x1F):
            raise ValueError("ldr 偏移需为 0..124 的 4 的倍数")
        self.emit(_pack16(0x6800 | (imm5 << 6) | ((rn & 7) << 3) | (rt & 7)))

    def str(self, rt: int, rn: int, byte_off: int) -> None:
        imm5 = byte_off // 4
        if byte_off % 4 or not (0 <= imm5 <= 0x1F):
            raise ValueError("str 偏移需为 0..124 的 4 的倍数")
        self.emit(_pack16(0x6000 | (imm5 << 6) | ((rn & 7) << 3) | (rt & 7)))

    def adds_imm(self, rd: int, rn: int, imm: int) -> None:
        if not (0 <= imm <= 7):
            raise ValueError("adds_imm T1 立即数 0..7")
        self.emit(_pack16(0x1C00 | (imm << 6) | ((rn & 7) << 3) | (rd & 7)))

    def subs_imm(self, rd: int, rn: int, imm: int) -> None:
        if not (0 <= imm <= 7):
            raise ValueError("subs_imm T1 立即数 0..7")
        self.emit(_pack16(0x1E00 | (imm << 6) | ((rn & 7) << 3) | (rd & 7)))

    def eors(self, rdn: int, rm: int) -> None:
        self.emit(_pack16(0x4040 | ((rm & 7) << 3) | (rdn & 7)))

    def ands(self, rdn: int, rm: int) -> None:
        self.emit(_pack16(0x4000 | ((rm & 7) << 3) | (rdn & 7)))

    def lsrs_imm(self, rd: int, rm: int, imm5: int) -> None:
        if not (1 <= imm5 <= 31):
            raise ValueError("lsrs_imm 1..31")
        self.emit(_pack16(0x0800 | (imm5 << 6) | ((rm & 7) << 3) | (rd & 7)))

    def uxtb(self, rd: int, rm: int) -> None:
        self.emit(_pack16(0xB2C0 | ((rm & 7) << 3) | (rd & 7)))

    def udiv(self, rd: int, rn: int, rm: int) -> None:
        self.emit(struct.pack("<HH", 0xFBB0 | (rn & 0xF), 0xF0F0 | ((rd & 0xF) << 8) | (rm & 0xF)))

    def bx_lr(self) -> None:
        self.emit(_pack16(0x4770))

    # --- 分支（8 位条件 + 32 位 B/BL） ---------------------------------
    def _cond(self, kind: str, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00")
        self.fix.append((kind, off, target))

    def beq(self, target) -> None:
        self._cond("beq", target)

    def bne(self, target) -> None:
        self._cond("bne", target)

    def bcc(self, target) -> None:
        self._cond("bcc", target)

    def bcs(self, target) -> None:
        self._cond("bcs", target)

    def _far_cond(self, cond, target) -> None:
        inv = {"beq": "bne", "bne": "beq", "bcs": "bcc", "bcc": "bcs"}[cond]
        lbl = "__far_%d" % len(self.buf)
        getattr(self, inv)(lbl)
        self.b_w(target)
        self.label(lbl)

    def beq_far(self, target) -> None:
        self._far_cond("beq", target)

    def bne_far(self, target) -> None:
        self._far_cond("bne", target)

    def bcs_far(self, target) -> None:
        self._far_cond("bcs", target)

    def movw(self, rd: int, imm16: int) -> None:
        imm4 = (imm16 >> 12) & 0xF
        i = (imm16 >> 11) & 1
        imm3 = (imm16 >> 8) & 0x7
        imm8 = imm16 & 0xFF
        self.emit(struct.pack("<HH", 0xF240 | (i << 10) | imm4,
                              (imm3 << 12) | ((rd & 0xF) << 8) | imm8))

    def movt(self, rd: int, imm16: int) -> None:
        imm4 = (imm16 >> 12) & 0xF
        i = (imm16 >> 11) & 1
        imm3 = (imm16 >> 8) & 0x7
        imm8 = imm16 & 0xFF
        self.emit(struct.pack("<HH", 0xF2C0 | (i << 10) | imm4,
                              (imm3 << 12) | ((rd & 0xF) << 8) | imm8))

    def push(self, low_regs: int, lr: bool = False) -> None:
        self.emit(_pack16(0xB400 | (0x100 if lr else 0) | (low_regs & 0xFF)))

    def pop(self, low_regs: int, pc: bool = False) -> None:
        self.emit(_pack16(0xBC00 | (0x100 if pc else 0) | (low_regs & 0xFF)))

    def b_w(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00\x00\x00")
        self.fix.append(("bw", off, target))

    def bl(self, target) -> None:
        off = len(self.buf)
        self.emit(b"\x00\x00\x00\x00")
        self.fix.append(("bl", off, target))

    # --- 回填 -----------------------------------------------------------
    def _resolve(self, target) -> int:
        if isinstance(target, str):
            if target not in self.labels:
                raise ValueError("未定义标签 %s" % target)
            return self.labels[target]
        return int(target)

    @staticmethod
    def _branch_imm(addr: int, target: int) -> int:
        off = target - (addr + 4)
        if off % 2:
            raise ValueError("分支目标未按 2 字节对齐: 0x%08X -> 0x%08X" % (addr, target))
        if not (-(1 << 24) <= off < (1 << 24)):
            raise ValueError("分支超出 ±16MB: 0x%08X -> 0x%08X" % (addr, target))
        return off

    @staticmethod
    def _enc_bl(off: int) -> bytes:
        s = 1 if off < 0 else 0
        imm = off & 0x1FFFFFF
        i1 = (imm >> 23) & 1
        i2 = (imm >> 22) & 1
        imm10 = (imm >> 12) & 0x3FF
        imm11 = (imm >> 1) & 0x7FF
        j1 = (1 - i1) ^ s
        j2 = (1 - i2) ^ s
        return struct.pack("<HH", 0xF000 | (s << 10) | imm10,
                           0xD000 | (j1 << 13) | (j2 << 11) | imm11)

    @staticmethod
    def _enc_bw(off: int) -> bytes:
        s = 1 if off < 0 else 0
        imm = off & 0x1FFFFFF
        i1 = (imm >> 23) & 1
        i2 = (imm >> 22) & 1
        imm10 = (imm >> 12) & 0x3FF
        imm11 = (imm >> 1) & 0x7FF
        j1 = (1 - i1) ^ s
        j2 = (1 - i2) ^ s
        return struct.pack("<HH", 0xF000 | (s << 10) | imm10,
                           0x9000 | (j1 << 13) | (j2 << 11) | imm11)

    def build(self) -> bytes:
        for kind, off, target in self.fix:
            tgt = self._resolve(target)
            addr = self.base + off
            if kind in _COND:
                imm = tgt - (addr + 4)
                if imm % 2 or not (-256 <= imm <= 254):
                    raise ValueError("%s 越界: 0x%08X -> 0x%08X (%d)" % (kind, addr, tgt, imm))
                self.buf[off:off + 2] = _pack16(_COND[kind] | ((imm // 2) & 0xFF))
            else:
                imm = self._branch_imm(addr, tgt)
                enc = self._enc_bw(imm) if kind == "bw" else self._enc_bl(imm)
                self.buf[off:off + 4] = enc
        return bytes(self.buf)


def _off(addr: int) -> int:
    return addr - BASE


def _movw(imm16: int, rd: int = 1) -> bytes:
    """Thumb-2 `movw rd, #imm16` 编码（T3，4 字节）。"""
    imm16 &= 0xFFFF
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 0x7
    imm8 = imm16 & 0xFF
    return struct.pack("<HH", 0xF240 | (i << 10) | imm4,
                       (imm3 << 12) | ((rd & 0xF) << 8) | imm8)


# ===========================================================================
# 注入代码生成：核心双发（0x080EE000）
# ===========================================================================
def build_injection(key: int, flag_ram: int | None = None,
                    led_mgr: bool = True) -> tuple[bytes, dict]:
    """生成核心注入区字节（INJ_BASE 起，KEY^eff_id + 原版同步字双发）与布局信息。"""
    return x3_family.build_core_injection(UI_SPEC, key, flag_ram=flag_ram, led_mgr=led_mgr)


def _core_patched_regions(key: int, flag_ram: int | None = None,
                          led_mgr: bool = True) -> list[tuple[int, bytes, bytes, str]]:
    return x3_family._core_patched_regions(UI_SPEC, key, flag_ram=flag_ram, led_mgr=led_mgr)


def build_btn_injection(key: int, flag_ram: int | None = None,
                        sync_save: bool = True) -> tuple[bytes, dict]:
    """生成按键注入区字节（BTN_INJ_BASE 起，以 KEY^eff_id 发 [D5 00] 提示短帧）与布局信息。"""
    return x3_family.build_btn_injection(UI_SPEC, key, flag_ram=flag_ram, sync_save=sync_save)


def _btn_patched_regions(key: int, flag_ram: int | None = None,
                         sync_save: bool = True) -> list[tuple[int, bytes, bytes, str]]:
    return x3_family._btn_patched_regions(UI_SPEC, key, flag_ram=flag_ram, sync_save=sync_save)


# ===========================================================================
# 打补丁
# ===========================================================================
def _original_image() -> bytes:
    path = os.path.normpath(os.path.join(os.environ.get("GODOX_DATA_DIR") or os.path.dirname(_KEYPATCH_DIR), DEVICE["image"]))
    with open(path, "rb") as f:
        data = f.read()
    want = DEVICE.get("sha256")
    if want and common.sha256_hex(data) != want:
        raise ValueError("原版固件 sha256 不匹配（%s）" % path)
    return data


def _check_len(data: bytes) -> None:
    if len(data) != IMAGE_SIZE:
        raise ValueError("Godox X3-S V1.25 固件长度应为 %d 字节，实际 %d 字节（版本不符，拒绝打补丁）"
                         % (IMAGE_SIZE, len(data)))


def _patch_regions(data: bytes, regions: list[tuple[int, bytes, bytes, str]]) -> tuple[bytes, list[dict]]:
    buf = bytearray(data)
    log: list[dict] = []
    for addr, before, after, desc in regions:
        o = _off(addr)
        got = bytes(buf[o:o + len(before)])
        if got != before:
            raise ValueError("补丁点 0x%08X 原始字节不匹配：期望 %s 实际 %s"
                             % (addr, before.hex(" "), got.hex(" ")))
        buf[o:o + len(after)] = after
        log.append({
            "addr": addr,
            "offset": o,
            "before": (before.hex(" ") if len(before) <= 8 else
                       before[:4].hex(" ") + " …(%d B)" % len(before)),
            "after": (after.hex(" ") if len(after) <= 8 else
                      after[:4].hex(" ") + " …(%d B)" % len(after)),
            "desc": desc,
        })
    patched = bytes(buf)
    if len(patched) != len(data):
        raise ValueError("原位补丁改变了长度（%d -> %d）" % (len(data), len(patched)))
    return patched, log


def apply_fixed(data: bytes, key: int) -> tuple[bytes, list[dict]]:
    """v1「固定 KEY」补丁：同步字恒为私有 KEY（无开关、无双发）。"""
    key = common.validate_key(key)
    _check_len(data)
    got = bytes(data[_off(SYNC_FN):_off(SYNC_FN) + len(ORIG_FN_HEAD)])
    if got != ORIG_FN_HEAD:
        raise ValueError("0x%08X 函数头与原版不符（固件版本不对）：期望 %s 实际 %s"
                         % (SYNC_FN, ORIG_FN_HEAD[:16].hex(" "), got[:16].hex(" ")))
    regions = [
        (PATCH_MOVW_ADDR, ORIG_MOVW, _movw(key, rd=1),
         "0x0801474E movw r1,#0xC368(50024) -> movw r1,#0x%04X(KEY)" % key),
        (PATCH_DIV_ADDR, ORIG_DIV, NEW_DIV,
         "0x08014752 adds r0,r0,#1(除数 ID+1) -> movs r0,#1(除数 1)"),
    ]
    return _patch_regions(data, regions)


def apply_core(data: bytes, key: int, flag_ram: int | None = None,
               led_mgr: bool = False) -> tuple[bytes, list[dict]]:
    """只打核心双发补丁（不含按键开关；密钥模式可由 KEY_ON 或 ID=99 触发）。"""
    key = common.validate_key(key)
    _check_len(data)
    patched, log = _patch_regions(data, _core_patched_regions(
        key, flag_ram=flag_ram, led_mgr=led_mgr))
    return patched, log


def apply(data: bytes, key: int, mode: str = "keybtn",
          options: dict | None = None) -> tuple[bytes, list[dict]]:
    """默认 keybtn：核心双发(KEY^eff_id) + 触屏 KEY Mode / 长按拨轮 + PA 满功率，常亮灯管理默认关闭。"""
    if mode == "fixed":
        return apply_fixed(data, key)
    key = common.validate_key(key)
    norm = x3_family.normalize_x3_options(DEVICE, options)
    touch_ui = bool(norm.get("touch_ui", True))
    led_mgr = bool(norm.get("led_mgr", False))
    flag_ram = UI_SPEC.persisted_key_ram if touch_ui else LEGACY_KEY_ON_FLAG_RAM
    if mode == "core":
        _check_len(data)
        return _patch_regions(data, _core_patched_regions(
            key, flag_ram=flag_ram, led_mgr=led_mgr))
    if mode != "keybtn":
        raise ValueError("未知补丁模式 %r（keybtn/core/fixed）" % mode)
    return x3_shutter.apply(UI_SPEC, data, key, options=norm)


# ===========================================================================
# 通用小工具
# ===========================================================================
def _decode_bw(data: bytes, addr: int) -> int | None:
    """解码 addr 处的 Thumb-2 B.W，返回目标地址；不是 B.W 返回 None。"""
    o = _off(addr)
    if o < 0 or o + 4 > len(data):
        return None
    hw1, hw2 = struct.unpack_from("<HH", data, o)
    if (hw1 & 0xF800) != 0xF000 or (hw2 & 0xD000) != 0x9000:
        return None
    s = (hw1 >> 10) & 1
    imm10 = hw1 & 0x3FF
    j1 = (hw2 >> 13) & 1
    j2 = (hw2 >> 11) & 1
    i1 = 1 - (j1 ^ s)
    i2 = 1 - (j2 ^ s)
    imm = ((s << 24) | (i1 << 23) | (i2 << 22) | (imm10 << 12) | ((hw2 & 0x7FF) << 1))
    if imm & (1 << 24):
        imm -= 1 << 25
    return addr + 4 + imm


def _diff_offsets(orig: bytes, patched: bytes) -> set[int]:
    return {i for i in range(min(len(orig), len(patched))) if orig[i] != patched[i]}


def _expected_diff_offsets(regions: list[tuple[int, bytes, bytes, str]]) -> set[int]:
    offs: set[int] = set()
    for addr, before, after, _desc in regions:
        base_off = _off(addr)
        for i, (b, a) in enumerate(zip(before, after)):
            if b != a:
                offs.add(base_off + i)
    return offs


# ===========================================================================
# Unicorn 调用级验证
# ===========================================================================
def _uc_core_run(image: bytes, entry: int, args: tuple, ident: int,
                 id_off: int = 0, key_on: int = 0, count: int = 200000,
                 flag_ram: int | None = None) -> dict:
    """执行（注入后的）send_short / send_property 入口，记录 SYNC 写与低层发送。"""
    from unicorn import (Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
                         UC_HOOK_CODE)
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                                   UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP,
                                   UC_ARM_REG_CPSR)
    ram = KEY_ON_FLAG_RAM if flag_ram is None else flag_ram
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
    uc.mem_map(UC_RAM, UC_RAM_SIZE)
    uc.mem_map(UC_PERIPH, UC_PERIPH_SIZE)
    uc.mem_write(BASE, image)
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
    uc.mem_write(ID_RAM, bytes([ident & 0xFF]))
    uc.mem_write(ID_OFF_FLAG_RAM, bytes([id_off & 0xFF]))
    uc.mem_write(ram, bytes([key_on & 0xFF]))
    uc.mem_write(TX_GATE_RAM, b"\x00")

    calls: list[tuple] = []
    state = {"error": None}

    def hook(_uc, address, _size, _user):
        if address == UC_SENTINEL:
            _uc.emu_stop()
            return
        if address == WRITE_REG:
            calls.append(("wreg", _uc.reg_read(UC_ARM_REG_R0), _uc.reg_read(UC_ARM_REG_R1)))
        elif address == LOW_SEND_SHORT:
            calls.append(("send_short", None, None))
        elif address == LOW_SEND_PROP:
            calls.append(("send_prop", None, None))
        elif address == DELAY:
            calls.append(("delay", _uc.reg_read(UC_ARM_REG_R0), None))
        else:
            return
        _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    arg_regs = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2)
    for i, v in enumerate(args):
        uc.reg_write(arg_regs[i], v)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    try:
        uc.emu_start(entry | 1, 0, count=count)
    except UcError as exc:  # noqa: BLE001
        state["error"] = "%s (pc=0x%08X lr=0x%08X)" % (
            exc, uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_LR))
    return {"calls": calls, "error": state["error"]}


def _fmt_calls(calls: list[tuple]) -> str:
    parts = []
    for k, a, _b in calls:
        if k == "wreg":
            parts.append("WriteReg(%d,0x%02X)" % (a, _b))
        elif k == "send_short":
            parts.append("SEND_SHORT")
        elif k == "send_prop":
            parts.append("SEND_PROP")
        else:
            parts.append("delay(%d)" % a)
    return " -> ".join(parts)


def _uc_btn_env(image: bytes, ident: int = 5, flag_ram: int | None = None):
    """构建按键扫描注入的 Unicorn 环境（读键/写同步字/低层发帧均打桩，停在原函数体入口）。"""
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR,
                                   UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    ram = KEY_ON_FLAG_RAM if flag_ram is None else flag_ram
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
    uc.mem_map(UC_RAM, UC_RAM_SIZE)
    uc.mem_map(UC_PERIPH, UC_PERIPH_SIZE)
    uc.mem_write(BASE, image)
    uc.mem_write(UC_SENTINEL, bytes.fromhex("fee7"))
    for r in (BTN_RAM5_CNT16, BTN_RAM5_CNT16 + 1, BTN_RAM5_STREAK, ram,
              SAVE_FLAG_RAM, SAVE_SHADOW_RAM + SAVE_SHADOW_DIST_OFFSET):
        uc.mem_write(r, b"\x00")
    uc.mem_write(ID_RAM, bytes([ident & 0xFF]))
    uc.mem_write(ID_OFF_FLAG_RAM, b"\x00")
    uc.mem_write(TX_BUF_RAM, b"\xAB\xCD")
    state = {"pressed": False, "stopped": False, "wregs": [], "beeps": []}

    def hook(_uc, address, _size, _user):
        if address == READ_KEY:
            _uc.reg_write(UC_ARM_REG_R0, 0 if state["pressed"] else 1)
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))
        elif address == WRITE_REG:
            state["wregs"].append((_uc.reg_read(UC_ARM_REG_R0) & 0xFF,
                                   _uc.reg_read(UC_ARM_REG_R1) & 0xFF))
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))
        elif address == LOW_SEND_SHORT:
            state["beeps"].append(bytes(_uc.mem_read(TX_BUF_RAM, 2)))
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))
        elif address == KEYSCAN_RESUME:
            _uc.emu_stop()
            state["stopped"] = True

    uc.hook_add(UC_HOOK_CODE, hook)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    return uc, state


def _uc_scan(uc, state, pressed: bool) -> bool:
    """执行一次按键扫描（真实补丁后的入口 + 注入手势逻辑）。返回是否正常返回。"""
    from unicorn import UcError
    from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_SP,
                                   UC_ARM_REG_PC, UC_ARM_REG_CPSR)
    state["pressed"] = pressed
    state["stopped"] = False
    uc.reg_write(UC_ARM_REG_SP, UC_STACK)
    uc.reg_write(UC_ARM_REG_LR, UC_SENTINEL | 1)
    uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
    try:
        uc.emu_start(KEYSCAN_FN | 1, 0, count=60000)
    except UcError:
        return False
    return state["stopped"]


def _uc_key_on(uc, flag_ram: int | None = None) -> int:
    ram = KEY_ON_FLAG_RAM if flag_ram is None else flag_ram
    return uc.mem_read(ram, 1)[0]


# ===========================================================================
# 离线验证
# ===========================================================================
def verify_fixed(patched: bytes, key: int) -> list[tuple[bool, str]]:
    """v1 固定 KEY 模式的验证（静态 + Unicorn）。"""
    results: list[tuple[bool, str]] = []
    key = common.validate_key(key)
    results.append((len(patched) == IMAGE_SIZE,
                    "输出长度 %d 与原版 %d 一致" % (len(patched), IMAGE_SIZE)))
    o = _off(PATCH_MOVW_ADDR)
    want_movw = _movw(key, rd=1)
    results.append((bytes(patched[o:o + 4]) == want_movw,
                    "0x%08X movw r1,#0x%04X 编码 = %s"
                    % (PATCH_MOVW_ADDR, key, want_movw.hex(" "))))
    o = _off(PATCH_DIV_ADDR)
    results.append((bytes(patched[o:o + 2]) == NEW_DIV,
                    "0x%08X 除数为 1（movs r0,#1 = %s）" % (PATCH_DIV_ADDR, NEW_DIV.hex(" "))))
    try:
        orig = _original_image()
    except Exception as exc:  # noqa: BLE001
        results.append((False, "读取原版镜像失败：%s" % exc))
        return results
    expected = _expected_diff_offsets([
        (PATCH_MOVW_ADDR, ORIG_MOVW, _movw(key, rd=1), ""),
        (PATCH_DIV_ADDR, ORIG_DIV, NEW_DIV, ""),
    ])
    diffs = _diff_offsets(orig, patched)
    results.append((diffs == expected,
                    "差异字节 %d 个 = 预期 %d 个（offset %s）"
                    % (len(diffs), len(expected), ", ".join("0x%05X" % d for d in sorted(diffs)))))
    results.append((_uc_sync_probe(orig, key, "原版") and _uc_sync_probe(patched, key, "补丁"),
                    "Unicorn：原版公式自证 + 补丁恒为 KEY（详见 unicorn_sync_test.py）"))
    return results


def _uc_sync_probe(image: bytes, key: int, label: str) -> bool:
    """调用 sync 函数，检查写入的 SYNC 是否符合期望（原版公式或 KEY）。"""
    from unicorn import (Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS,
                         UC_HOOK_CODE)
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_LR,
                                   UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_CPSR)
    sentinel = UC_SENTINEL
    for ident in (0, 5, 37, 99):
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.mem_map(UC_FLASH_ALIGN, UC_FLASH_SIZE)
        uc.mem_map(UC_RAM, UC_RAM_SIZE)
        uc.mem_write(BASE, image)
        uc.mem_write(sentinel, bytes.fromhex("fee7"))
        calls = []

        def hook(_uc, address, _size, _user):
            if address == sentinel:
                _uc.emu_stop()
                return
            if address in (WRITE_REG, WRITE_CMD, DELAY):
                calls.append((address, _uc.reg_read(UC_ARM_REG_R0),
                              _uc.reg_read(UC_ARM_REG_R1)))
            else:
                return
            _uc.reg_write(UC_ARM_REG_PC, _uc.reg_read(UC_ARM_REG_LR))

        uc.hook_add(UC_HOOK_CODE, hook)
        uc.reg_write(UC_ARM_REG_SP, UC_STACK)
        uc.reg_write(UC_ARM_REG_LR, sentinel | 1)
        uc.reg_write(UC_ARM_REG_R0, ident)
        uc.reg_write(UC_ARM_REG_CPSR, 0x01000000)
        try:
            uc.emu_start(SYNC_FN | 1, 0, count=50000)
        except UcError:
            return False
        regs = {a: b for (addr, a, b) in calls if addr == WRITE_REG}
        got = ((regs.get(4, 0) << 8) | regs.get(5, 0)) if (4 in regs and 5 in regs) else None
        want = key if label == "补丁" else SYNC_NUMERATOR // (ident + 1)
        if got != want:
            return False
    return True


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    """自动识别补丁模式并验证（studio / CLI 共用）。"""
    key = common.validate_key(key)
    # 1) 先看是否 keybtn（核心双发 + 按键注入）：两个组帧入口被改成 B.W 即为注入模式
    t_short = _decode_bw(patched, SEND_SHORT)
    if t_short is not None and t_short != SEND_SHORT:
        return verify_keybtn(patched, key, options=options)
    # 2) 再看 fixed（movw 补丁）
    if (bytes(patched[_off(PATCH_MOVW_ADDR):_off(PATCH_MOVW_ADDR) + 4]) == _movw(key, rd=1)
            and bytes(patched[_off(PATCH_DIV_ADDR):_off(PATCH_DIV_ADDR) + 2]) == NEW_DIV):
        return verify_fixed(patched, key)
    return [(False, "未识别的补丁（既不是 keybtn 双发/按键补丁，也不是 fixed 固定密钥补丁）")]


def verify_keybtn(patched: bytes, key: int,
                  options: dict | None = None) -> list[tuple[bool, str]]:
    """keybtn 模式验证：静态补丁点/差异 + CH+ID 双区分(KEY^eff_id) + 长按开关 + 触屏 UI + 常亮灯管理。"""
    return x3_shutter.verify(UI_SPEC, patched, key, options=options)
