# -*- coding: utf-8 -*-
"""Godox iT32R V1.02 —— 基于 T.hiery (@ggssghatsys-beep) Test5 增强基线融合私有密钥与 7 份 X5 同步字。

输入基线为 T.hiery 开发的 ``iT32R_V1.02.bin``（``it32r-v1.02-test5`` · commit ``05b370c``）：
包含 ``1/1024``、主控/从属 16 组 ``A–F/0–9``、左缘快选闪光、下拉菜单提前居中与双列滚轮预设、
Gr 主控 TTL 快慢拖动、模式定向刷新、``E6`` 补偿从灯同步、待机计时修正与 Direct EV TTL (``0xE0..0xE6``)。

本工坊在其主 Flash 末尾仅剩的 180 B 零引用纯 ``0xFF`` 空洞 ``0x080ABF4C..0x080AC000`` 中无损叠加：
* 将 **Trigger Dist** 改为 **引闪 KEY**：``KEY ON`` -> CC2500 同步字 = 私有 ``KEY ^ (ID & 0x7F)``；``KEY OFF`` -> 标准 ``50024 // (ID + 1)``；
* 旁路 PA 衰减分支保持满功率射频输出；主循环 TX/RX 轮询毫秒级即时切换；
* 同步通过磁吸 pogo-pin（ID 字节 bit7）联动全部 7 份内嵌 X5 无线热靴子固件（``Sub#0..#6``），主控与离机链路 100% 一致；
* 标准 G3 V2.0 容器（内嵌名 ``iT32R_V1.02.bin``）等长重算 MD5 封回（``container_builtin=True``）。

共用引擎：``keypatch/families/cm4_proii.py``（Cortex-M4 真实基址 ``0x0800C000``）。
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_KEYPATCH_DIR = os.path.dirname(_HERE)
if _KEYPATCH_DIR not in sys.path:
    sys.path.insert(0, _KEYPATCH_DIR)

from families import it32_panel  # noqa: E402
from families.cm4_proii import (  # noqa: E402
    BASE,
    ORIG_S1_10,
    ORIG_S2_10,
    IT30ProSpec,
    SyncSite10,
    X5SubSpec,
    apply_spec,
    verify_spec,
)

DEVICE = {
    "id": "it32r",
    "name": "Godox iT32R",
    "kind": "flash",
    "model": "iT32R",
    "firmware_version": "V9.1.2",
    "contributor": "T.hiery",
    "image": "devices/it32r/firmware/iT32R_V1.02.bin",
    "base": BASE,
    "sha256": "f5588eb1e835592c3bb5a7fbd596b5dacbb1b2859b55942c1d4aca3a2cdc0213",
    "out_name": "iT32R_V1.02_key{key:04X}.bin",
    "container_builtin": True,
    "notes": (
        "T.hiery (@ggssghatsys-beep) 开发的圆头版 iT32R V1.02 Test5 基线（it32r-v1.02-test5 · commit 05b370c："
        "1/1024、主控/从属 16 组 A–F/0–9、左缘快选闪光、下拉菜单提前居中与双列预设、Gr 主控 TTL 快慢拖动、"
        "模式定向刷新、E6 补偿从灯同步、待机计时修正与 Direct EV TTL 0xE0..0xE6）"
        "融合本工坊私有密钥（CC2500 16 位硬件同步字）+ 7 份内嵌 X5 子固件同步字："
        "因 iT32R 主 Flash 已被圆头环灯素材与 T.hiery 完整功能占满（仅余 180 B 空洞 0x080ABF4C..0x080AC000），"
        "将引闪距离改为引闪 KEY（KEY ON=私有密钥 KEY^(ID&0x7F)，KEY OFF=标准 50024/(ID+1)）并旁路 PA 衰减保持满功率发射，"
        "磁吸 pogo-pin 自动同步 bit7 与全部 7 份 X5 子固件；标准 G3 V2.0 容器等长重算 MD5 封回。"
    ),
    "options": [],
    "usage": {
        "on": "设置 → 引闪 KEY（Wireless KEY）→ KEY ON",
        "tip": "由 T.hiery (@ggssghatsys-beep) 开发圆头版 iT32R V1.02 Test5 功能基线（1/1024、16 组、左缘快选、双列预设、TTL 快慢拖动、模式刷新、E6 从灯同步与待机修复）；本工坊在剩余 180 B 空洞无损叠加私有密钥 + 7 份 X5 子固件同步字（支持一键从 T.hiery 仓库拉取基线）",
        "toggle": "选择 KEY ON 启用私有密钥，选择 KEY OFF 切回标准模式。保留原有选择。",
        "on_state": "CC2500 同步字 = KEY^(ID&0x7F)（保留 CH 与 ID 00–99 双维度隔离），磁吸 X5 自动同步 bit7 与 7 份 X5 子固件",
        "off_state": "恢复标准 50024/(ID+1) 同步字，完整保留 T.hiery 开发的全部 iT32R Test5 增强功能",
        "indicator": "引闪 KEY 菜单中的勾选标记表示当前状态。旧版 0-30m 对应 KEY ON，1-80m 对应 KEY OFF。",
        "side_effect": "沿用引闪距离的存储位，切换时不改变射频功率。iT32R 不提供 AR 开关。",
        "persistence": "随其他机内设置自动保存。",
    },
}

SPEC = IT30ProSpec(
    device_id="it32r",
    model="iT32R",
    version="V1.02",
    file_size=921641,
    payload_size=921600,
    file_sha256="f5588eb1e835592c3bb5a7fbd596b5dacbb1b2859b55942c1d4aca3a2cdc0213",
    payload_sha256="2c65d2ef56d80df6141399fa7ba2f95d28c962ae2170923889cac66b378fe474",
    embedded_name="iT32R_V1.02.bin",
    s1=SyncSite10(
        fn=0x08022F00,
        movw=0x08022F10,
        resume=0x08022F1A,
        orig10=ORIG_S1_10,
        pre_bl=0x080231EC,
    ),
    s2=SyncSite10(
        fn=0x0802EAA8,
        movw=0x0802EAAA,
        resume=0x0802EAB4,
        orig10=ORIG_S2_10,
    ),
    write_reg=0x0803E3B0,
    delay_us=0x08036BE0,
    cs_wait=0x0803E4EC,
    strobe=0x0803E468,
    post_fn=0x0803D926,
    settings_addr=0x20001570,
    dist_idx_addr=0x200000D0,
    pa_setter_fn=0x08026894,
    pa_cbz_va=0x080268BA,
    pa_cbz_target=0x080268E8,
    poll_tx_va=0x08027512,
    poll_rx_va=0x08027552,
    poll_orig_4b=bytes.fromhex("f97af878"),
    poll_base_reg=7,
    poll_cache_off=0x0B,
    poll_mode_off=0x17,
    rf_state_addr=0x20000828,
    # 主 Flash 末尾零引用纯 0xFF 空洞 0x080ABF4C..0x080AC000 (180 B)，零触碰 X5 子固件校验区间
    cave_addr=0x080ABF4C,
    power_note="由 T.hiery (@ggssghatsys-beep) 开发内置 iT32R V1.02 Test5 全功能基线（1/1024、16 组、左缘快选、双列预设、TTL 快慢拖动、模式刷新、E6 补偿从灯同步与待机修复）。",
    pogo_id_va=0x08028682,
    pogo_id_orig=bytes.fromhex("ae480078"),
    id_ram_addr=0x2000082B,
    x5_subs=(
        X5SubSpec("Sub#0", 0x0A0000, 0x8000, 0x08006740, 0x080022D8, 0x080089B2, 0x08008758, "0c4a10b5411c1046fbf7c6fd0446010a042002f02ef9e1b2052002f02af9142001f0faff332002f083f97d20c00001f0f3ff10bd68c30000", 0x08005EEA),
        X5SubSpec("Sub#1", 0x0A8000, 0x8000, 0x08006B90, 0x080022D8, 0x08008E42, 0x08008BE6, "0c4a10b5411c1046fbf79efb0446010a042002f04ef9e1b2052002f04af9142002f019f8332002f0a3f97d20c00002f012f810bd68c30000", 0x08005FC6),
        X5SubSpec("Sub#2", 0x0B0000, 0x8000, 0x0800617C, 0x080022F4, 0x080084F6, 0x0800829A, "0c4a10b5411c1046fcf7b6f80446010a042002f0b2f9e1b2052002f0aef9142002f07df8332002f007fa7d20c00002f076f810bd68c30000", 0x08005F1E),
        X5SubSpec("Sub#3", 0x0B8000, 0x9000, 0x080071BC, 0x080022F4, 0x0800A246, 0x08009FEA, "0c4a10b5411c1046fbf796f80446010a042003f03af8e1b2052003f036f8142002f005ff332003f08ff87d20c00002f0fefe10bd68c30000", 0x080065D2),
        X5SubSpec("Sub#4", 0x0C1000, 0xA000, 0x08007D74, 0x080022D8, 0x0800B3BE, 0x0800B154, "0c4a10b5411c1046faf7acfa0446010a042003f01afbe1b2052003f016fb142003f0def9332003f077fb7d20c00003f0d7f910bd68c30000", 0x08006ADA),
        X5SubSpec("Sub#5", 0x0CB000, 0x8000, 0x08006B80, 0x080022D8, 0x08008A2A, 0x080087D0, "0c4a10b5411c1046fbf7a6fb0446010a042001f04affe1b2052001f046ff142001f016fe332001f09fff7d20c00001f00ffe10bd68c30000", 0x0800621A),
        X5SubSpec("Sub#6", 0x0D3000, 0x9800, 0x080072E0, 0x080022F4, 0x0800A71E, 0x0800A4C2, "0c4a10b5411c1046fbf704f80446010a042003f014fae1b2052003f010fa142003f0dff8332003f069fa7d20c00003f0d8f810bd68c30000", 0x080066F6),
    ),
    ext=None,
)


def apply(data: bytes, key: int, options: dict | None = None) -> tuple[bytes, list[dict]]:
    """在 T.hiery 开发的 iT32R V1.02 Test5 基线上叠加私有密钥与 7 份 X5 子固件同步字。"""
    patched, log = apply_spec(SPEC, DEVICE, data, key, options=options)
    patched, controls = it32_panel.transform(SPEC, patched)
    return patched, log + controls


def verify(patched: bytes, key: int, options: dict | None = None) -> list[tuple[bool, str]]:
    """静态校验 + Unicorn Cortex-M4/M0 全路径验证（含 7 份 X5 子固件）。"""
    image, checks = it32_panel.restore(SPEC, patched)
    if not all(ok for ok, _ in checks):
        return checks
    return checks + verify_spec(SPEC, DEVICE, image, key, options=options)
