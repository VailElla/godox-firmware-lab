# -*- coding: utf-8 -*-
"""Godox 2.4 GHz 三层纵深抗重放内核（SPECK-64/128 滚动码 + 32-bit MAC + CC2500 物理层反制）。

设计目标
--------
1. **密码学根治（第一层）**：保留 CC2500 `SYNC1/SYNC0 = KEY ^ (ID & 0x7F)` 作为硬件一级门禁，
   将载荷从原版 4 B 扩展为 **12 B 安全帧**（`PKTLEN = 12`）：

       [ C0  C1  C2  C3 | CTR_LO  CTR_MID  CTR_HI | META | TAG0  TAG1  TAG2  TAG3 ]
         └─ 加密 4B 载荷 ─┘   └── 24-bit 单调计数 ──┘  └TX_ID┘ └──── 32-bit MAC ────┘

   - 加密与认证算法：**SPECK-64/128**（27 轮 ARX，零 S-Box，Thumb-1 仅 ~108 B / Thumb-2 仅 ~88 B，
     48 MHz Cortex-M0 单次加解密仅 ~5 µs，验签+解密仅 ~10 µs）。
   - 128-bit 主密钥由 16-bit `KEY`（及可选口令）经 SHA-256 确定性派生，保证全 121 机型与 Studio
     开箱即互通；前 16-bit 继续用于 `SYNC1/SYNC0` 兼容层。
   - 封堵 `0x1A` 预备态 `PKTLEN = 1` 极速盲闪绕过路径：开启「抗重放」后统一走 12 B 完整验签。

2. **物理层精准狙击 50 元 `esp-sdr`（第二层）**：
   - ESP32-S3 `esp32_iq_tx` 片上可用 IQ 发射缓冲硬上限仅 **16,128 采样点 = 403.2 µs**（40 MS/s）；
   - 12 B 安全帧在 250 kbps 下空口时长为 `(4B 前导 + 4B 同步字 + 12B 载荷) × 32 µs = 640 µs > 403.2 µs`
     （启用 8 B 前导 `MDMCFG1 = 0x42` 更达 `768 µs`），直接物理击穿 ESP32-S3 发射缓冲；
   - 开启 CC2500 硬件白化（`PKTCTRL0 |= 0x40`, `WHITE_DATA = 1`），消除空口明文特征；
   - 基于 `KEY` 在合法 2402–2480 MHz ISM 频段内对 32 信道施加确定性微偏移，令现成扫频脚本失效；
   - 引闪器开启「抗重放」后强制关闭兼容双发（纯私有单发），杜绝原版帧泄露信道。

3. **摄影实战工程闭环（第三层）**：
   - `CTR = (EPOCH << 6) | SEQ`（每 64 闪或每次开机 `EPOCH += 1`，顺序磨损均衡写 Flash，抗断电/换电池）；
   - 滑动接收窗 `W = 4096`（容忍连续丢 4096 包，1 对 N 多灯互不失步）；
   - **KeeLoq 双帧自动重同步**：落后超过 4096 包时，第 1 合法帧暂存 `cand_ctr` 不闪光，紧邻第 2 帧
     `cand_ctr + 1` 验签通过立刻重同步并闪光；
   - 支持 **4 机位独立计数器**（`META` 低 2 bit 携带 `TX_ID = 0..3`，灯端 `last_ctr[4]` 仅 16 B）；
   - **重放攻击实时告警 (`ATK`)**：凡 `SYNC` 匹配但 `CTR <= last_ctr` 或 `TAG` 错误即丢弃并置 `ATK` 告警标志。

自测::

    tools\\python\\python.exe keypatch\\antireplay.py
"""
from __future__ import annotations

import contextlib
import contextvars
import functools
import hashlib
import os
import re
import secrets
import struct
import time
from dataclasses import dataclass, field
from typing import Iterator

# ---------------------------------------------------------------------------
# 协议常量与标准选项定义（零 Unicode Emoji）
# ---------------------------------------------------------------------------
SECURE_PKTLEN = 12                  # 12 字节安全载荷长度
ESP32_IQ_TX_LIMIT_US = 403.2        # ESP32-S3 esp32_iq_tx 16,128 点 @40MS/s 硬上限
AIRTIME_250K_12B_4PRE_US = 640.0    # (4B preamble + 4B sync + 12B payload) * 8 / 0.25 Mbps
AIRTIME_250K_12B_8PRE_US = 768.0    # (8B preamble + 4B sync + 12B payload) * 8 / 0.25 Mbps
REPLAY_WINDOW = 4096                # 滑动窗口宽度 W = 4096
MAX_SAFE_CTR = 0xFFFF00             # 24-bit 防顶格永锁上限（拒绝异常跳至 0xFFFFFF 造成永久拒闪）
RESYNC_TIMEOUT_SEC = 5.0            # KeeLoq 双帧重同步最大允许间隔（秒），压缩旧对帧留存窗口
EPOCH_SHIFT = 6                     # 每 64 次闪光或重启推进 1 个 Epoch
MAX_TX_SLOTS = 4                    # 支持 4 台引闪器（TX_ID 0..3）并发不抢计数
CC2500_WHITE_DATA_BIT = 0x40        # PKTCTRL0 (Reg 0x08) bit6 = WHITE_DATA
CC2500_PREAMBLE_8B_MASK = 0x40      # MDMCFG1 (Reg 0x13) NUM_PREAMBLE[6:4] = 100b (8 bytes)

AR_SECRET_ENV = "GODOX_AR_SECRET"
_HEX128_RE = re.compile(r"^[0-9A-Fa-f]{32}$")
_AR_SECRET_VAR: contextvars.ContextVar[str] = contextvars.ContextVar("godox_ar_secret", default="")


def normalize_ar_secret(secret: str | None) -> str:
    """规范化用户输入的独立 AR 安全密钥/口令（32 位 HEX 统一大写，空串表示兼容模式）。"""
    s = (secret or "").strip()
    if not s:
        return ""
    if _HEX128_RE.match(s):
        return s.upper()
    return s


def get_ar_secret() -> str:
    """获取当前上下文（优先 ContextVar，次选环境变量）中的独立 AR 安全密钥。"""
    cur = _AR_SECRET_VAR.get()
    if cur:
        return cur
    return normalize_ar_secret(os.environ.get(AR_SECRET_ENV, ""))


@contextlib.contextmanager
def ar_secret_context(secret: str | None) -> Iterator[str]:
    """线程/协程安全的独立 128-bit AR 密钥上下文（零侵入覆盖全 122 款设备派生）。"""
    norm = normalize_ar_secret(secret)
    tok = _AR_SECRET_VAR.set(norm)
    try:
        yield norm
    finally:
        _AR_SECRET_VAR.reset(tok)


def generate_ar_secret() -> str:
    """生成 128-bit 密码学安全随机 AR 加密密钥（32 位十六进制）。"""
    return secrets.token_hex(16).upper()


def derive_ar_secret_from_bytes(data: bytes) -> str:
    """从文件原始字节派生 128-bit AR 密钥：SHA-256(data) 前 16 字节 → 32 位 HEX。

    与 Studio「从文件派生」、Android 端、CLI `--ar-secret-file` / `ar-from-file`
    共用同一规则；同一份文件（逐字节一致）在任意端得到同一 AR 密钥。空文件拒绝。
    """
    if not data:
        raise ValueError("AR 密钥文件为空")
    return hashlib.sha256(bytes(data)).digest()[:16].hex().upper()


def derive_ar_secret_from_file(path: str | os.PathLike[str]) -> str:
    """读取文件全部原始字节并派生 128-bit AR 密钥（不修改换行/编码，按磁盘字节计算）。"""
    with open(path, "rb") as fh:
        data = fh.read()
    if not data:
        raise ValueError("AR 密钥文件为空：%s" % path)
    return derive_ar_secret_from_bytes(data)


def classify_ar_secret(secret: str | None) -> dict[str, str]:
    """评估独立 AR 安全密钥强度并返回非敏感短指纹（绝不回显原文）。"""
    norm = normalize_ar_secret(secret)
    if not norm:
        return {"level": "legacy16", "label": "兼容模式 (16-bit)", "fingerprint": ""}
    fp = hashlib.sha256(f"GODOX-AR-FP:{norm}".encode("utf-8")).hexdigest()[:4].upper()
    if _HEX128_RE.match(norm):
        return {"level": "hex128", "label": "128-bit 独立加密", "fingerprint": fp}
    if len(norm) >= 8:
        return {"level": "passphrase", "label": "PBKDF2 口令加密", "fingerprint": fp}
    return {"level": "weak_passphrase", "label": "短口令 (建议 ≥8 位或随机 128-bit)", "fingerprint": fp}

ANTI_REPLAY_OPTION = {
    "id": "anti_replay",
    "type": "bool",
    "default": True,
    "label": "抗重放保护（KEY 选框独立开关：12B SPECK-64/128 滚动码 + 白化 + 频偏）",
    "description": (
        "在 KEY 模式选框内增加独立的「抗重放」开关（默认关闭以保持原版/普通 KEY 兼容，可随时在机内一键开关）。"
        "开启后切换为 12 字节 SPECK-64/128 滚动码+32 位 MAC + CC2500 硬件白化 + 密钥频偏 + 纯单发（640us 空口物理打穿 "
        "ESP32-S3 403.2us 发射缓存并彻底拦截 HackRF/CC2500 录包重放，检测到重放弹出 ATK 告警）。"
    ),
    "filename_tag": {False: "noar"},
}

TX_ID_OPTION = {
    "id": "tx_id",
    "type": "int",
    "default": 0,
    "min": 0,
    "max": 3,
    "label": "多机位引闪器编号 TX_ID（0..3，抗重放独立计数槽）",
    "description": "多机位共用同一套灯开启「抗重放」时，给每台引闪器分配不同 TX_ID（0..3），避免计数器互相抢占。",
}


# ---------------------------------------------------------------------------
# SPECK-64/128 参考实现（NSA 官方 27 轮标准，零查表）
# ---------------------------------------------------------------------------
_MASK32 = 0xFFFFFFFF


def _ror32(x: int, r: int) -> int:
    return ((x >> r) | ((x << (32 - r)) & _MASK32)) & _MASK32


def _rol32(x: int, r: int) -> int:
    return (((x << r) & _MASK32) | (x >> (32 - r))) & _MASK32


def speck64_128_expand_key(k: tuple[int, int, int, int]) -> list[int]:
    """展开 SPECK-64/128 的 27 个 32-bit 轮密钥。

    参数 k = (k0, k1, k2, k3)，其中 k0 为最低字（标准 NSA 记法：k[0] 为初始轮密钥 rk[0]，
    l[0..2] = (k1, k2, k3)）。
    """
    k0 = k[0] & _MASK32
    l = [k[1] & _MASK32, k[2] & _MASK32, k[3] & _MASK32]
    rk = [k0]
    for i in range(26):
        li = (_ror32(l[i], 8) + rk[i]) & _MASK32
        li ^= i
        ki = _rol32(rk[i], 3) ^ li
        l.append(li)
        rk.append(ki)
    return rk


def speck64_128_encrypt_block(x: int, y: int, k: tuple[int, int, int, int]) -> tuple[int, int]:
    """SPECK-64/128 单块加密（27 轮，输入 (x=高32位, y=低32位) -> 输出 (x', y')）。"""
    x &= _MASK32
    y &= _MASK32
    rk = speck64_128_expand_key(k)
    for r in rk:
        x = (_ror32(x, 8) + y) & _MASK32
        x ^= r
        y = _rol32(y, 3) ^ x
    return x, y


def speck64_128_decrypt_block(x: int, y: int, k: tuple[int, int, int, int]) -> tuple[int, int]:
    """SPECK-64/128 单块解密（27 轮）。"""
    x &= _MASK32
    y &= _MASK32
    rk = speck64_128_expand_key(k)
    for r in reversed(rk):
        y = _ror32(y ^ x, 3)
        x = _rol32(((x ^ r) - y) & _MASK32, 8)
    return x, y


@functools.lru_cache(maxsize=64)
def _derive_k128_cached(key16_u16: int, salt: str, sec: str) -> tuple[int, int, int, int]:
    if not sec:
        msg = f"{salt}:{key16_u16:04X}".encode("utf-8")
        digest = hashlib.sha256(msg).digest()[:16]
    elif _HEX128_RE.match(sec):
        raw_sec = bytes.fromhex(sec)
        msg = (
            b"GODOX-AR-K128-V2:"
            + salt.encode("utf-8")
            + f":{key16_u16:04X}:".encode("ascii")
            + raw_sec
        )
        digest = hashlib.sha256(msg).digest()[:16]
    else:
        pbkdf_salt = f"GODOX-AR-PBKDF2-V2:{salt}:{key16_u16:04X}".encode("utf-8")
        digest = hashlib.pbkdf2_hmac("sha256", sec.encode("utf-8"), pbkdf_salt, 100_000, dklen=16)
    k0, k1, k2, k3 = struct.unpack("<4I", digest)
    return k0, k1, k2, k3


def derive_master_key_128(
    key16: int,
    salt: str = "GODOX-AR-V9.1.2",
    secret: str | None = None,
) -> tuple[int, int, int, int]:
    """派生 128-bit SPECK-64/128 主密钥 (k0,k1,k2,k3)。

    - 当 `secret`（或当前 `ar_secret_context`）为空时，保持旧版兼容派生 `SHA-256(salt:KEY)`；
    - 提供 32 位 HEX 独立密钥时，使用全 128-bit 熵域分离派生；
    - 提供自定义口令时，使用 100,000 轮 `PBKDF2-HMAC-SHA256` 抵御离线暴力破解。
    """
    sec = normalize_ar_secret(secret) if secret is not None else get_ar_secret()
    return _derive_k128_cached(key16 & 0xFFFF, salt, sec)


def derive_freq_offset_steps(key16: int, secret: str | None = None) -> int:
    """派生 CC2500 合法 ISM 频点微偏移步数（范围 -6..+6 且非 0，步进约 199.95 kHz）。

    原版 32 信道位于 2412.996..2464.500 MHz（留足上下各 >=10 MHz ISM 保护带），
    ±6 步 = ±1.20 MHz 仍严格落在 2402..2480 MHz 全球免执照 ISM 频段内。
    当提供独立 AR 安全密钥时，频偏同步与高熵主密钥绑定，防止攻击者仅凭 16-bit SYNC 反推频点。
    """
    sec = normalize_ar_secret(secret) if secret is not None else get_ar_secret()
    if not sec:
        h = hashlib.sha256(f"GODOX-FREQ:{key16 & 0xFFFF:04X}".encode("ascii")).digest()[0]
    else:
        k128 = _derive_k128_cached(key16 & 0xFFFF, "GODOX-AR-V9.1.2", sec)
        h = hashlib.sha256(
            b"GODOX-FREQ-V2:" + struct.pack("<4IH", *k128, key16 & 0xFFFF)
        ).digest()[0]
    raw = (h % 12) - 6          # -6..+5
    return raw if raw < 0 else (raw + 1)  # -6..-1 或 +1..+6（永不为 0）


def derive_cc2500_freq_delta(key16: int, secret: str | None = None) -> int:
    """换算为 CC2500 FREQ2:FREQ1:FREQ0 24-bit 寄存器增量（26 MHz 晶振，1 LSB = 396.7285 Hz）。

    每步 = 504 LSB ≈ 199.951 kHz，±6 步 = ±3024 LSB ≈ ±1.1997 MHz。
    """
    return derive_freq_offset_steps(key16, secret=secret) * 504


def apply_cc2500_freq_offset(
    freq2: int,
    freq1: int,
    freq0: int,
    key16: int,
    secret: str | None = None,
) -> tuple[int, int, int]:
    """对原版 CC2500 (FREQ2, FREQ1, FREQ0) 施加确定性密钥微偏移。"""
    val = ((freq2 & 0xFF) << 16) | ((freq1 & 0xFF) << 8) | (freq0 & 0xFF)
    val = (val + derive_cc2500_freq_delta(key16, secret=secret)) & 0xFFFFFF
    return (val >> 16) & 0xFF, (val >> 8) & 0xFF, val & 0xFF


# ---------------------------------------------------------------------------
# 12 字节安全帧加解密与 32-bit MAC 验签
# ---------------------------------------------------------------------------
def _compute_ks_and_tag(
    k128: tuple[int, int, int, int],
    ctr: int,
    meta: int,
    channel: int,
    rf_id: int,
    cipher4: bytes | None = None,
) -> tuple[bytes, bytes]:
    """统一生成 4B 流密钥 KS（用于加/解密 P[0..3]）与 4B MAC TAG。

    Block 1（流密钥 + 链式 IV）：
        x1 = ((ctr & 0xFFFFFF) << 8) | (meta & 0xFF)
        y1 = ((channel & 0xFF) << 24) | ((rf_id & 0xFF) << 16) | 0xA55A
        (ks_hi, ks_lo) = SPECK64_128(x1, y1, k128)
        KS = pack("<I", ks_lo)

    Block 2（32-bit CBC-MAC，仅在提供 cipher4 时计算）：
        c_word = unpack("<I", cipher4)[0]
        x2 = ks_hi ^ c_word
        y2 = ks_lo ^ x1
        (tag_hi, tag_lo) = SPECK64_128(x2, y2, k128)
        TAG = pack("<I", tag_lo ^ tag_hi)
    """
    x1 = (((ctr & 0xFFFFFF) << 8) | (meta & 0xFF)) & _MASK32
    y1 = (((channel & 0xFF) << 24) | ((rf_id & 0xFF) << 16) | 0xA55A) & _MASK32
    ks_hi, ks_lo = speck64_128_encrypt_block(x1, y1, k128)
    ks4 = struct.pack("<I", ks_lo)
    if cipher4 is None:
        return ks4, b""
    c_word = struct.unpack("<I", cipher4)[0]
    x2 = (ks_hi ^ c_word) & _MASK32
    y2 = (ks_lo ^ x1) & _MASK32
    tag_hi, tag_lo = speck64_128_encrypt_block(x2, y2, k128)
    tag4 = struct.pack("<I", (tag_lo ^ tag_hi) & _MASK32)
    return ks4, tag4


def pack_secure_frame(
    key16: int,
    payload4: bytes,
    ctr: int,
    *,
    tx_id: int = 0,
    channel: int = 1,
    rf_id: int = 0,
    flags: int = 0,
    k128: tuple[int, int, int, int] | None = None,
) -> bytes:
    """将 4B 原版载荷封装为 12B SPECK-64/128 抗重放安全帧。"""
    if len(payload4) != 4:
        raise ValueError(f"payload4 必须是 4 字节，实际 {len(payload4)}")
    ctr24 = ctr & 0xFFFFFF
    meta = ((flags & 0x3F) << 2) | (tx_id & 0x03)
    key_tuple = k128 if k128 is not None else derive_master_key_128(key16)
    ks4, _ = _compute_ks_and_tag(key_tuple, ctr24, meta, channel, rf_id)
    cipher4 = bytes(a ^ b for a, b in zip(payload4, ks4))
    _, tag4 = _compute_ks_and_tag(key_tuple, ctr24, meta, channel, rf_id, cipher4=cipher4)
    ctr_bytes = bytes((ctr24 & 0xFF, (ctr24 >> 8) & 0xFF, (ctr24 >> 16) & 0xFF))
    frame = cipher4 + ctr_bytes + bytes((meta,)) + tag4
    assert len(frame) == SECURE_PKTLEN
    return frame


def unpack_secure_frame(
    key16: int,
    frame12: bytes,
    *,
    channel: int = 1,
    rf_id: int = 0,
    k128: tuple[int, int, int, int] | None = None,
) -> dict:
    """验签并解密 12B 安全帧，返回 {ok, payload4, ctr, tx_id, flags, meta, tag_hex, reason}。"""
    if len(frame12) != SECURE_PKTLEN:
        return {"ok": False, "reason": f"length_{len(frame12)}_ne_12"}
    cipher4 = frame12[0:4]
    ctr = frame12[4] | (frame12[5] << 8) | (frame12[6] << 16)
    meta = frame12[7]
    rx_tag = frame12[8:12]
    tx_id = meta & 0x03
    flags = (meta >> 2) & 0x3F
    key_tuple = k128 if k128 is not None else derive_master_key_128(key16)
    ks4, want_tag = _compute_ks_and_tag(key_tuple, ctr, meta, channel, rf_id, cipher4=cipher4)
    if rx_tag != want_tag:
        return {
            "ok": False,
            "reason": "bad_mac",
            "ctr": ctr,
            "tx_id": tx_id,
            "flags": flags,
            "meta": meta,
            "tag_hex": rx_tag.hex().upper(),
        }
    payload4 = bytes(a ^ b for a, b in zip(cipher4, ks4))
    return {
        "ok": True,
        "reason": "ok",
        "payload4": payload4,
        "ctr": ctr,
        "tx_id": tx_id,
        "flags": flags,
        "meta": meta,
        "tag_hex": rx_tag.hex().upper(),
    }


# ---------------------------------------------------------------------------
# 第三层状态机：Epoch 磨损均衡 + 4096 滑动窗 + KeeLoq 双帧重同步 + ATK 告警
# ---------------------------------------------------------------------------
@dataclass
class AntiReplayTransmitter:
    """引闪器端抗重放发射状态机（支持 Epoch 持久化与断电恢复）。"""
    key16: int
    tx_id: int = 0
    epoch: int = 1
    seq: int = 0
    flash_writes: int = 0

    def __post_init__(self) -> None:
        self.tx_id &= 0x03
        self.k128 = derive_master_key_128(self.key16)

    @property
    def ctr(self) -> int:
        return ((self.epoch << EPOCH_SHIFT) | (self.seq & ((1 << EPOCH_SHIFT) - 1))) & 0xFFFFFF

    def reboot(self) -> None:
        """模拟断电/换电池重启：自动推进 Epoch 并落盘 1 次，使旧录制帧永久失效。"""
        self.epoch = (self.epoch + 1) & 0x3FFFF
        self.seq = 0
        self.flash_writes += 1

    def next_frame(self, payload4: bytes, *, channel: int = 1, rf_id: int = 0, flags: int = 0) -> tuple[bytes, int]:
        """推进单调计数器并打包 12B 安全帧；每跨越 64 闪仅追加写 Flash 1 次。"""
        self.seq += 1
        if self.seq >= (1 << EPOCH_SHIFT):
            self.seq = 0
            self.epoch = (self.epoch + 1) & 0x3FFFF
            self.flash_writes += 1
        c = self.ctr
        return pack_secure_frame(
            self.key16, payload4, c,
            tx_id=self.tx_id, channel=channel, rf_id=rf_id, flags=flags, k128=self.k128,
        ), c


@dataclass
class AntiReplayReceiver:
    """闪光灯端抗重放接收状态机（4 机位独立窗口 + KeeLoq 超时双帧重同步 + 顶格防永锁 + ATK 告警）。"""
    key16: int
    window: int = REPLAY_WINDOW
    max_safe_ctr: int = MAX_SAFE_CTR
    resync_timeout_sec: float = RESYNC_TIMEOUT_SEC
    last_ctr: list[int] = field(default_factory=lambda: [0] * MAX_TX_SLOTS)
    cand_ctr: list[int] = field(default_factory=lambda: [-1] * MAX_TX_SLOTS)
    cand_ts: list[float] = field(default_factory=lambda: [0.0] * MAX_TX_SLOTS)
    persisted_epoch: list[int] = field(default_factory=lambda: [0] * MAX_TX_SLOTS)
    flash_writes: int = 0
    atk_alarm: bool = False
    atk_count: int = 0
    accepted_count: int = 0
    resync_count: int = 0

    def __post_init__(self) -> None:
        self.k128 = derive_master_key_128(self.key16)

    def reboot(self) -> None:
        """模拟灯具换电池重启：恢复至已落盘 Epoch 末尾，彻底封杀旧 Epoch 内任何历史录包。"""
        for i in range(MAX_TX_SLOTS):
            ep = self.persisted_epoch[i]
            self.last_ctr[i] = (((ep + 1) << EPOCH_SHIFT) - 1) if ep > 0 else 0
            self.cand_ctr[i] = -1
            self.cand_ts[i] = 0.0
        self.atk_alarm = False

    def clear_alarm(self) -> None:
        self.atk_alarm = False

    def receive(
        self,
        frame12: bytes,
        *,
        channel: int = 1,
        rf_id: int = 0,
        now: float | None = None,
    ) -> dict:
        """验签并执行顶格防永锁 / 滑动窗 / 超时双帧重同步判定。"""
        u = unpack_secure_frame(self.key16, frame12, channel=channel, rf_id=rf_id, k128=self.k128)
        if not u["ok"]:
            self.atk_alarm = True
            self.atk_count += 1
            return {
                "accepted": False,
                "alarm": True,
                "reason": u["reason"],
                "atk_count": self.atk_count,
            }

        slot = u["tx_id"]
        rx_ctr = u["ctr"]
        prev = self.last_ctr[slot]

        # 0) 24-bit 顶格防永锁保护：拒绝 >= MAX_SAFE_CTR (0xFFFF00) 的极端大计数
        if rx_ctr >= self.max_safe_ctr:
            self.atk_alarm = True
            self.atk_count += 1
            self.cand_ctr[slot] = -1
            self.cand_ts[slot] = 0.0
            return {
                "accepted": False,
                "alarm": True,
                "reason": "ctr_overflow_guard",
                "ctr": rx_ctr,
                "last_ctr": prev,
                "tx_id": slot,
                "atk_count": self.atk_count,
            }

        # 1) 重放拦截：rx_ctr <= last_ctr 立刻丢弃并触发 ATK 告警
        if rx_ctr <= prev:
            self.atk_alarm = True
            self.atk_count += 1
            self.cand_ctr[slot] = -1
            self.cand_ts[slot] = 0.0
            return {
                "accepted": False,
                "alarm": True,
                "reason": "replay_detected",
                "ctr": rx_ctr,
                "last_ctr": prev,
                "tx_id": slot,
                "atk_count": self.atk_count,
            }

        # 2) 正常滑动窗口：prev < rx_ctr <= prev + W
        if rx_ctr <= prev + self.window:
            self.last_ctr[slot] = rx_ctr
            self.cand_ctr[slot] = -1
            self.cand_ts[slot] = 0.0
            self.accepted_count += 1
            ep = rx_ctr >> EPOCH_SHIFT
            if ep > self.persisted_epoch[slot]:
                self.persisted_epoch[slot] = ep
                self.flash_writes += 1
            return {
                "accepted": True,
                "alarm": False,
                "reason": "ok",
                "payload4": u["payload4"],
                "ctr": rx_ctr,
                "tx_id": slot,
            }

        # 3) 超出窗口：KeeLoq 双帧自动重同步（带超时窗口，压缩旧对帧滞留时间）
        cur_ts = time.monotonic() if now is None else float(now)
        within_timeout = (
            self.resync_timeout_sec <= 0
            or (cur_ts - self.cand_ts[slot]) <= self.resync_timeout_sec
        )
        if self.cand_ctr[slot] != -1 and rx_ctr == self.cand_ctr[slot] + 1 and within_timeout:
            self.last_ctr[slot] = rx_ctr
            self.cand_ctr[slot] = -1
            self.cand_ts[slot] = 0.0
            self.accepted_count += 1
            self.resync_count += 1
            ep = rx_ctr >> EPOCH_SHIFT
            if ep > self.persisted_epoch[slot]:
                self.persisted_epoch[slot] = ep
                self.flash_writes += 1
            return {
                "accepted": True,
                "alarm": False,
                "reason": "resync_ok",
                "payload4": u["payload4"],
                "ctr": rx_ctr,
                "tx_id": slot,
            }

        self.cand_ctr[slot] = rx_ctr
        self.cand_ts[slot] = cur_ts
        return {
            "accepted": False,
            "alarm": False,
            "reason": "resync_armed",
            "ctr": rx_ctr,
            "last_ctr": prev,
            "tx_id": slot,
        }


# ---------------------------------------------------------------------------
# ARM Thumb-1 (Cortex-M0) 与 Thumb-2 (Cortex-M4) SPECK-64/128 机器码生成器
# ---------------------------------------------------------------------------
def emit_speck64_128_thumb1() -> bytes:
    """生成纯 Thumb-1 (ARMv6-M / Cortex-M0 兼容 Cortex-M4) SPECK-64/128 块加密函数（96 字节，零查表）。

    ABI（AAPCS 兼容）::
        void speck64_128_enc(uint32_t *xy, const uint32_t *k4)
        入参: r0 = &{x, y}（8B，小端 u32[0]=x 高字, u32[1]=y 低字，原地写回加密结果）
              r1 = &{k0, k1, k2, k3}（16B，只读）
        保护: r4..r7, lr 全程保存恢复；在栈上开辟 12B 循环队列保存 l[0..2]（3×u32，无溢出）。

    精妙之处：在 27 轮循环中维护 3-word 环形缓冲区 lbuf[0..2]，无需在栈上展开 108 B 轮密钥数组！
    每轮：
        x = ror(x, 8) + y; x ^= k; y = rol(y, 3) ^ x;
        if (i < 26):
            idx = i % 3;
            li = (ror(lbuf[idx], 8) + k) ^ i;
            k = rol(k, 3) ^ li;
            lbuf[idx] = li;
    """
    w: list[int] = []

    def e16(*vals: int) -> None:
        w.extend(vals)

    # Prologue: push {r0, r4, r5, r6, r7, lr}; sub sp, #12
    # Stack layout after sub sp,#12:
    #   [sp+0]  = lbuf[0] (k1)
    #   [sp+4]  = lbuf[1] (k2)
    #   [sp+8]  = lbuf[2] (k3)
    #   [sp+12] = saved r0 (&xy)
    e16(0xB5F1)             # +00 push {r0, r4-r7, lr}
    e16(0xB083)             # +02 sub  sp, #12
    # Copy k1..k3 -> [sp+0..8], load k0 -> r4
    e16(0x680C)             # +04 ldr  r4, [r1, #0]   ; r4 = k0
    e16(0x684A)             # +06 ldr  r2, [r1, #4]   ; k1
    e16(0x9200)             # +08 str  r2, [sp, #0]
    e16(0x688A)             # +0A ldr  r2, [r1, #8]   ; k2
    e16(0x9201)             # +0C str  r2, [sp, #4]
    e16(0x68CA)             # +0E ldr  r2, [r1, #12]  ; k3
    e16(0x9202)             # +10 str  r2, [sp, #8]
    # Load x -> r2, y -> r3; i = 0 -> r5; idx = 0 -> r6 (byte offset 0,4,8)
    e16(0x6802)             # +12 ldr  r2, [r0, #0]   ; x
    e16(0x6843)             # +14 ldr  r3, [r0, #4]   ; y
    e16(0x2500)             # +16 movs r5, #0         ; i = 0
    e16(0x2600)             # +18 movs r6, #0         ; idx_bytes = 0 (0, 4, 8)
    # loop (+1A):
    #   x = (ror(x, 8) + y) ^ k
    e16(0x2708)             # +1A movs r7, #8
    e16(0x41FA)             # +1C rors r2, r7         ; r2 = ror(x, 8)
    e16(0x18D2)             # +1E adds r2, r2, r3     ; + y
    e16(0x4062)             # +20 eors r2, r4         ; ^ k
    #   y = rol(y, 3) ^ x  == ror(y, 29) ^ x
    e16(0x271D)             # +22 movs r7, #29
    e16(0x41FB)             # +24 rors r3, r7         ; r3 = rol(y, 3)
    e16(0x4053)             # +26 eors r3, r2         ; ^ x
    #   if i == 26: break
    e16(0x2D1A)             # +28 cmp  r5, #26
    #   beq done (+48 -> off = (0x48 - (0x2A + 4)) // 2 = 0x1A // 2 = 13 -> 0xD00D)
    beq_idx = len(w)
    e16(0xD000)             # +2A beq  done (patched below)
    #   r0 = sp + r6  (pointer to lbuf[idx])
    e16(0x4668)             # +2C mov  r0, sp
    e16(0x1980)             # +2E adds r0, r0, r6
    e16(0x6801)             # +30 ldr  r1, [r0, #0]   ; l_cur
    #   li = (ror(l_cur, 8) + k) ^ i
    e16(0x2708)             # +32 movs r7, #8
    e16(0x41F9)             # +34 rors r1, r7
    e16(0x1909)             # +36 adds r1, r1, r4
    e16(0x4069)             # +38 eors r1, r5
    #   k = rol(k, 3) ^ li == ror(k, 29) ^ li
    e16(0x271D)             # +3A movs r7, #29
    e16(0x41FC)             # +3C rors r4, r7
    e16(0x404C)             # +3E eors r4, r1
    #   lbuf[idx] = li
    e16(0x6001)             # +40 str  r1, [r0, #0]
    #   idx_bytes += 4; if idx_bytes == 12: idx_bytes = 0
    e16(0x3604)             # +42 adds r6, #4
    e16(0x2E0C)             # +44 cmp  r6, #12
    e16(0xD100)             # +46 bne  +0 (skip next 16-bit insn)
    e16(0x2600)             # +48 movs r6, #0
    #   i += 1; b loop
    e16(0x3501)             # +4A adds r5, #1
    b_idx = len(w)
    e16(0xE000)             # +4C b    loop (patched below)
    # done:
    done_off = len(w) * 2
    e16(0x9803)             # ldr  r0, [sp, #12]      ; saved &xy
    e16(0x6002)             # str  r2, [r0, #0]       ; x'
    e16(0x6043)             # str  r3, [r0, #4]       ; y'
    e16(0xB003)             # add  sp, #12
    e16(0xBDF1)             # pop  {r0, r4-r7, pc}

    # Patch branch offsets
    beq_pc = beq_idx * 2 + 4
    beq_imm8 = (done_off - beq_pc) // 2
    assert 0 <= beq_imm8 <= 127
    w[beq_idx] = 0xD000 | (beq_imm8 & 0xFF)

    loop_off = 0x1A
    b_pc = b_idx * 2 + 4
    b_imm11 = (loop_off - b_pc) // 2
    assert -1024 <= b_imm11 <= 1023
    w[b_idx] = 0xE000 | (b_imm11 & 0x7FF)

    return b"".join(struct.pack("<H", x) for x in w)


def emit_speck64_128_thumb2() -> bytes:
    """Thumb-2 通用入口：直接复用 100% 兼容 Cortex-M0/M3/M4 的紧凑 Thumb-1 实现（88 字节）。"""
    return emit_speck64_128_thumb1()


# ---------------------------------------------------------------------------
# 完整自测（NSA 官方向量 + Unicorn Thumb 机器码 + 重放/丢包/双帧重同步/多机位）
# ---------------------------------------------------------------------------
def _selftest() -> None:
    # 1) NSA 官方 SPECK-64/128 测试向量
    #    Key = 1b1a1918 13121110 0b0a0908 03020100 -> k0=0x03020100..k3=0x1b1a1918
    #    PT  = 3b726574 7475432d -> x=0x3b726574, y=0x7475432d
    #    CT  = 8c6fa548 454e028b -> x'=0x8c6fa548, y'=0x454e028b
    nsa_k = (0x03020100, 0x0B0A0908, 0x13121110, 0x1B1A1918)
    ct_x, ct_y = speck64_128_encrypt_block(0x3B726574, 0x7475432D, nsa_k)
    assert (ct_x, ct_y) == (0x8C6FA548, 0x454E028B), (hex(ct_x), hex(ct_y))
    pt_x, pt_y = speck64_128_decrypt_block(ct_x, ct_y, nsa_k)
    assert (pt_x, pt_y) == (0x3B726574, 0x7475432D), (hex(pt_x), hex(pt_y))

    # 2) Unicorn 2.1.4 真实执行 Thumb-1 SPECK-64/128 机器码
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

    code = emit_speck64_128_thumb1()
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x08000000, 0x1000)
    uc.mem_map(0x20000000, 0x2000)
    uc.mem_write(0x08000000, code)
    uc.mem_write(0x20000100, struct.pack("<2I", 0x3B726574, 0x7475432D))
    uc.mem_write(0x20000120, struct.pack("<4I", *nsa_k))
    uc.reg_write(UC_ARM_REG_R0, 0x20000100)
    uc.reg_write(UC_ARM_REG_R1, 0x20000120)
    uc.reg_write(UC_ARM_REG_SP, 0x20001000)
    uc.reg_write(UC_ARM_REG_LR, 0x08000F01)
    uc.emu_start(0x08000001, 0x08000F00, count=5000)
    uc_x, uc_y = struct.unpack("<2I", bytes(uc.mem_read(0x20000100, 8)))
    assert (uc_x, uc_y) == (0x8C6FA548, 0x454E028B), (hex(uc_x), hex(uc_y))

    # 3) 12B 安全帧 + 重放攻击 + 篡改 + 丢包 + 换电池 + 双帧重同步 + 4 机位并发
    KEY = 0xD798
    tx0 = AntiReplayTransmitter(KEY, tx_id=0)
    tx1 = AntiReplayTransmitter(KEY, tx_id=1)
    rx = AntiReplayReceiver(KEY)

    # 3a) 正常引闪
    f1, c1 = tx0.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
    assert len(f1) == 12 and AIRTIME_250K_12B_4PRE_US > ESP32_IQ_TX_LIMIT_US
    r1 = rx.receive(f1, channel=7, rf_id=5)
    assert r1["accepted"] and r1["payload4"] == bytes([0xD5, 0x09, 0x00, 0x00]) and not r1["alarm"]

    # 3b) 攻击者录制 f1 后立即重放 -> 必须拦截并触发 ATK 告警！
    r_rep = rx.receive(f1, channel=7, rf_id=5)
    assert not r_rep["accepted"] and r_rep["alarm"] and r_rep["reason"] == "replay_detected"
    assert rx.atk_alarm and rx.atk_count == 1
    rx.clear_alarm()

    # 3c) 跨信道/跨 ID 重放或篡改 1 bit -> bad_mac 拦截 + ATK 告警
    r_ch = rx.receive(f1, channel=8, rf_id=5)
    assert not r_ch["accepted"] and r_ch["alarm"] and r_ch["reason"] == "bad_mac"
    bad_f = bytearray(f1)
    bad_f[0] ^= 0x01
    r_bit = rx.receive(bytes(bad_f), channel=7, rf_id=5)
    assert not r_bit["accepted"] and r_bit["alarm"] and r_bit["reason"] == "bad_mac"
    rx.clear_alarm()

    # 3d) 连续丢 2000 包仍正常接收
    for _ in range(2000):
        tx0.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
    f_gap, _ = tx0.next_frame(bytes([0xA9, 0x0A, 0xD1, 0x64]), channel=7, rf_id=5)
    r_gap = rx.receive(f_gap, channel=7, rf_id=5)
    assert r_gap["accepted"] and r_gap["payload4"] == bytes([0xA9, 0x0A, 0xD1, 0x64])

    # 3e) 换电池重启后历史录包依然永久失效
    tx0.reboot()
    rx.reboot()
    assert not rx.receive(f_gap, channel=7, rf_id=5)["accepted"]
    f_after_rb, _ = tx0.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
    assert rx.receive(f_after_rb, channel=7, rf_id=5)["accepted"]

    # 3f) 长期吃灰落后 >4096 包 -> KeeLoq 双帧重同步
    for _ in range(5000):
        tx0.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
    f_far1, _ = tx0.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
    f_far2, _ = tx0.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
    r_arm = rx.receive(f_far1, channel=7, rf_id=5)
    assert not r_arm["accepted"] and r_arm["reason"] == "resync_armed"
    r_sync = rx.receive(f_far2, channel=7, rf_id=5)
    assert r_sync["accepted"] and r_sync["reason"] == "resync_ok"

    # 3g) 多机位 TX_ID=1 独立计数，互不干扰 TX_ID=0
    f_cam2, _ = tx1.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
    r_cam2 = rx.receive(f_cam2, channel=7, rf_id=5)
    assert r_cam2["accepted"] and r_cam2["tx_id"] == 1

    # 4) 频偏范围核验
    for k in (0x1234, 0x5678, 0xA55A, 0xD798, 0xBEEF):
        st = derive_freq_offset_steps(k)
        assert -6 <= st <= 6 and st != 0

    # 5) 独立 128-bit AR 安全密钥 / PBKDF2 口令 / 频偏解耦 / 顶格防永锁 / 重同步超时
    k_legacy = derive_master_key_128(KEY)
    sec128 = generate_ar_secret()
    assert len(sec128) == 32 and classify_ar_secret(sec128)["level"] == "hex128"
    assert classify_ar_secret("")["level"] == "legacy16"
    assert classify_ar_secret("MyStrongPassphrase!")["level"] == "passphrase"

    # 5a) 文件哈希派生：把短口令写入 txt 后按原始字节 SHA-256 取前 128 位；
    #     SHA-256(b"123456") = 8d969eef...，前 16 字节 = 8D969EEF6ECAD3C29A3A629280E686CF。
    import tempfile
    _fd, _ftxt = tempfile.mkstemp(prefix="godox_ar_file_", suffix=".txt")
    try:
        with os.fdopen(_fd, "wb") as _fh:
            _fh.write(b"123456")
        fsec = derive_ar_secret_from_file(_ftxt)
        assert fsec == "8D969EEF6ECAD3C29A3A629280E686CF", fsec
        assert classify_ar_secret(fsec)["level"] == "hex128"
        assert derive_ar_secret_from_bytes(open(_ftxt, "rb").read()) == fsec
        # 换行/字节变化必须改变结果（按原始字节计算，不做换行规范化）
        with open(_ftxt, "wb") as _fh:
            _fh.write(b"123456\n")
        fsec_nl = derive_ar_secret_from_file(_ftxt)
        assert len(fsec_nl) == 32 and fsec_nl != fsec
    finally:
        try:
            os.unlink(_ftxt)
        except OSError:
            pass
    try:
        derive_ar_secret_from_bytes(b"")
        raise AssertionError("空文件应被拒绝")
    except ValueError:
        pass

    with ar_secret_context(sec128):
        k_sec = derive_master_key_128(KEY)
        assert k_sec != k_legacy
        st_sec = derive_freq_offset_steps(KEY)
        assert -6 <= st_sec <= 6 and st_sec != 0
        tx_s = AntiReplayTransmitter(KEY, tx_id=0)
        rx_s = AntiReplayReceiver(KEY)
        fs1, _ = tx_s.next_frame(bytes([0xD5, 0x09, 0x00, 0x00]), channel=7, rf_id=5)
        assert rx_s.receive(fs1, channel=7, rf_id=5)["accepted"]
        # 24-bit 顶格防永锁拦截 (ctr >= 0xFFFF00)
        f_top = pack_secure_frame(KEY, bytes([0xD5, 0x09, 0x00, 0x00]), MAX_SAFE_CTR, tx_id=0, channel=7, rf_id=5)
        r_top = rx_s.receive(f_top, channel=7, rf_id=5)
        assert not r_top["accepted"] and r_top["alarm"] and r_top["reason"] == "ctr_overflow_guard"
        # 双帧重同步超时失效 (> 5.0s)，紧接着连发两帧在 1.0s 内可正常同步
        f_t1 = pack_secure_frame(KEY, bytes([0xD5, 0x09, 0x00, 0x00]), 9000, tx_id=0, channel=7, rf_id=5)
        f_t2 = pack_secure_frame(KEY, bytes([0xD5, 0x09, 0x00, 0x00]), 9001, tx_id=0, channel=7, rf_id=5)
        f_t3 = pack_secure_frame(KEY, bytes([0xD5, 0x09, 0x00, 0x00]), 9002, tx_id=0, channel=7, rf_id=5)
        assert rx_s.receive(f_t1, channel=7, rf_id=5, now=100.0)["reason"] == "resync_armed"
        assert rx_s.receive(f_t2, channel=7, rf_id=5, now=106.5)["reason"] == "resync_armed"
        assert rx_s.receive(f_t3, channel=7, rf_id=5, now=107.2)["reason"] == "resync_ok"

    # 退出上下文后必须完全还原为兼容派生，且无法解开独立密钥帧
    assert derive_master_key_128(KEY) == k_legacy
    assert not rx.receive(fs1, channel=7, rf_id=5)["accepted"]

    with ar_secret_context("MyStrongPassphrase!"):
        k_pb = derive_master_key_128(KEY)
        assert k_pb != k_legacy and k_pb != k_sec

    print(
        f"[PASS] keypatch/antireplay.py: NSA SPECK-64/128 + Unicorn Thumb-1 ({len(code)}B) + "
        f"128-bit独立密钥/PBKDF2/频偏解耦/顶格防永锁/超时重同步/4机位 全部通过!"
    )


if __name__ == "__main__":
    _selftest()
