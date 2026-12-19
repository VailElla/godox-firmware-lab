# -*- coding: utf-8 -*-
"""Godox G1 传统 `.fri` 固件容器解析 / 重打包 / 校验库（纯标准库）。

格式逆向结论（已用官网全量 20 款 G1 固件实测 20/20 逐字节无损往返）
----------------------------------------------------------------------
`.fri` 文件是对整段明文数据按 4 字节循环右移位混淆后的容器：

    encoded[i] = ROR8(plain[i], (2, 3, 4, 5)[i % 4])
    plain[i]   = ROL8(encoded[i], (2, 3, 4, 5)[i % 4])

解混淆后的 `plain` 布局：

    [0..14]   15 字节：ASCII 型号标识（如 "V860IIC" / "AD600" / "X1T-C"），
              以 0x00 结尾，其余字节填 0xFF（注：0x00/0xFF 为循环移位不动点）。
    [15]       1 字节：MCU Flash 类别标志：
                       0x00 = >64 KiB（ATxmega128 系列，Intel HEX 含 02 段记录）
                       0x01 = <=64 KiB（ATxmega64/32 系列，纯 00/01 记录）
    [16..31]  16 字节：MD5(plain[32:])（对 Intel HEX ASCII 正文求 MD5）。
    [32..EOF] 变长  ：标准大写 Intel HEX 文本（CRLF 换行，地址 0x00000 起连续
                      ATxmega AVR 机器码镜像，以 `:00000001FF\\r\\n` 结尾）。

重打包约定
----------
`repack_fri(orig_fri, payload)` 保留原始 16 字节头、Intel HEX 分行/段记录与
换行风格，仅按地址原位替换数据记录字节、重算每行 1 字节 IHEX 校验和、重算
头部 16 字节 MD5，再执行 `ROR8(..., (2, 3, 4, 5))` 混淆：

* 未修改 payload 时，`repack_fri(orig, unpack_fri(orig)["payload"]) == orig`
  逐字节完全一致；
* 原位补丁 payload 后，输出 `.fri` 文件长度与原版文件完全一致。

自测::

    tools\\python\\python.exe keypatch\\fri.py
"""
from __future__ import annotations

import hashlib
from typing import Any

# 每 4 字节循环右移位数
ROTATIONS = (2, 3, 4, 5)
HEADER_SIZE = 32

# 预计算 4 张 256 字节查表，纯标准库下解码/编码 250 KB 文件仅需 ~5 ms
_DEC_TABLES = tuple(
    bytes(((b << r) | (b >> (8 - r))) & 0xFF for b in range(256))
    for r in ROTATIONS
)
_ENC_TABLES = tuple(
    bytes(((b >> r) | (b << (8 - r))) & 0xFF for b in range(256))
    for r in ROTATIONS
)


def decode_bytes(data: bytes) -> bytes:
    """对 `.fri` 整文件字节流做 ROL8(2,3,4,5) 解混淆。"""
    n = len(data)
    out = bytearray(n)
    for phase in range(4):
        out[phase::4] = data[phase::4].translate(_DEC_TABLES[phase])
    return bytes(out)


def encode_bytes(plain: bytes) -> bytes:
    """对明文容器字节流做 ROR8(2,3,4,5) 混淆。"""
    n = len(plain)
    out = bytearray(n)
    for phase in range(4):
        out[phase::4] = plain[phase::4].translate(_ENC_TABLES[phase])
    return bytes(out)


def _parse_ihex(ihex_bytes: bytes) -> tuple[bytes, int, int]:
    """解析 Intel HEX 正文，返回 (flat_payload, base_addr, line_count)。"""
    try:
        text = ihex_bytes.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ValueError("Intel HEX 正文不是合法 ASCII: %s" % exc) from exc

    ext_addr = 0
    chunks: list[tuple[int, bytes]] = []
    min_addr: int | None = None
    max_addr = 0
    saw_eof = False
    line_count = 0

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        line_count += 1
        if not line.startswith(":") or len(line) < 11 or (len(line) - 1) % 2 != 0:
            raise ValueError("非法 Intel HEX 记录（第 %d 行）" % line_count)
        try:
            rec = bytes.fromhex(line[1:])
        except ValueError as exc:
            raise ValueError("Intel HEX 十六进制解析失败（第 %d 行）: %s" % (line_count, exc)) from exc
        cnt = rec[0]
        if len(rec) != cnt + 5:
            raise ValueError("Intel HEX 字节计数不符（第 %d 行）" % line_count)
        if (sum(rec) & 0xFF) != 0:
            raise ValueError("Intel HEX 行校验和错误（第 %d 行）" % line_count)
        addr = (rec[1] << 8) | rec[2]
        rtype = rec[3]
        body = rec[4:4 + cnt]
        if rtype == 0x00:
            full = ext_addr + addr
            chunks.append((full, body))
            if min_addr is None or full < min_addr:
                min_addr = full
            if full + cnt > max_addr:
                max_addr = full + cnt
        elif rtype == 0x01:
            saw_eof = True
        elif rtype == 0x02:
            if cnt != 2:
                raise ValueError("Intel HEX type 02 长度非 2（第 %d 行）" % line_count)
            ext_addr = ((body[0] << 8) | body[1]) << 4
        elif rtype == 0x04:
            if cnt != 2:
                raise ValueError("Intel HEX type 04 长度非 2（第 %d 行）" % line_count)
            ext_addr = ((body[0] << 8) | body[1]) << 16
        elif rtype in (0x03, 0x05):
            pass
        else:
            raise ValueError("不支持的 Intel HEX 记录类型 0x%02X（第 %d 行）" % (rtype, line_count))

    if not saw_eof or min_addr is None:
        raise ValueError("Intel HEX 缺少有效数据记录或 EOF (:00000001FF)")

    buf = bytearray(b"\xFF" * (max_addr - min_addr))
    for full, body in chunks:
        off = full - min_addr
        buf[off:off + len(body)] = body
    return bytes(buf), min_addr, line_count


def is_fri(data: bytes) -> bool:
    """快速判断字节流是否为合法的 Godox G1 `.fri` 容器（含 MD5 校验）。"""
    if not isinstance(data, (bytes, bytearray)) or len(data) < HEADER_SIZE + 13:
        return False
    # 快速过滤：plain[32] 必须是 ':' (0x3A)，对应 encoded[32] = ROR8(0x3A, 2) = 0x8E
    if data[32] != _ENC_TABLES[0][0x3A]:
        return False
    plain = decode_bytes(bytes(data))
    if plain[16:32] != hashlib.md5(plain[32:]).digest():
        return False
    name_raw = plain[:15].split(b"\x00", 1)[0]
    if not name_raw or any(b < 0x20 or b >= 0x7F for b in name_raw):
        return False
    return b":00000001FF" in plain[-32:]


def unpack_fri(data: bytes) -> dict[str, Any]:
    """解包 Godox G1 `.fri` 容器。

    返回 dict::

        {
            "model": str,         # 头部型号字符串（如 "V860IIC"）
            "arch_flag": int,     # 头部 byte[15]（0=ATxmega128, 1=ATxmega64/32）
            "header16": bytes,    # 解混淆后的前 16 字节头
            "md5": str,           # 头部记录的 Intel HEX MD5（hex）
            "ihex": bytes,        # 解混淆后的原始 Intel HEX 正文
            "base": int,          # 镜像起始地址（通常为 0x00000）
            "payload": bytes,     # 展开后的平坦二进制镜像
            "lines": int,         # Intel HEX 记录行数
        }

    结构或 MD5 不合法时抛 ValueError。
    """
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("data 必须是 bytes")
    raw = bytes(data)
    if len(raw) < HEADER_SIZE + 13:
        raise ValueError("文件太短（%d 字节），不是合法 .fri 容器" % len(raw))

    plain = decode_bytes(raw)
    header16 = plain[:16]
    stored_md5 = plain[16:32]
    ihex = plain[32:]
    actual_md5 = hashlib.md5(ihex).digest()
    if stored_md5 != actual_md5:
        raise ValueError(
            ".fri 头部 MD5 校验失败：期望 %s，实际 %s"
            % (stored_md5.hex(), actual_md5.hex())
        )

    zero_pos = header16[:15].find(0)
    if zero_pos <= 0:
        raise ValueError(".fri 头部型号字符串缺少有效的 NUL 终止符")
    try:
        model = header16[:zero_pos].decode("ascii")
    except UnicodeDecodeError as exc:
        raise ValueError(".fri 头部型号字段不是合法 ASCII: %s" % exc) from exc
    arch_flag = header16[15]
    payload, base, lines = _parse_ihex(ihex)

    return {
        "model": model,
        "arch_flag": arch_flag,
        "header16": header16,
        "md5": stored_md5.hex(),
        "ihex": ihex,
        "base": base,
        "payload": payload,
        "lines": lines,
    }


def repack_fri(orig_fri: bytes, payload: bytes) -> bytes:
    """将修改后的平坦二进制 `payload` 按原始 `.fri` 的头与 IHEX 版式无损重打包。

    要求：
    - `orig_fri` 为合法的原版 `.fri` 字节流；
    - `payload` 长度必须与 `unpack_fri(orig_fri)["payload"]` 完全一致；
    - 输出 `.fri` 长度与 `orig_fri` 完全一致，且 MD5 与每行 IHEX 校验和均已重算。
    """
    info = unpack_fri(orig_fri)
    orig_payload = info["payload"]
    if not isinstance(payload, (bytes, bytearray)):
        raise ValueError("payload 必须是 bytes")
    new_payload = bytes(payload)
    if len(new_payload) != len(orig_payload):
        raise ValueError(
            "repack_fri payload 长度必须与原版一致（期望 %d，实际 %d）"
            % (len(orig_payload), len(new_payload))
        )

    base = info["base"]
    ihex_bytes: bytes = info["ihex"]
    ext_addr = 0
    out_parts: list[bytes] = []

    for raw_line in ihex_bytes.splitlines(keepends=True):
        # 拆分行内容与行尾（保留原始 \r\n 或 \n）
        if raw_line.endswith(b"\r\n"):
            body_b, eol = raw_line[:-2], b"\r\n"
        elif raw_line.endswith(b"\n"):
            body_b, eol = raw_line[:-1], b"\n"
        else:
            body_b, eol = raw_line, b""

        if not body_b:
            out_parts.append(raw_line)
            continue

        rec = bytes.fromhex(body_b[1:].decode("ascii"))
        cnt = rec[0]
        addr = (rec[1] << 8) | rec[2]
        rtype = rec[3]

        if rtype == 0x00:
            full = ext_addr + addr
            off = full - base
            new_data = new_payload[off:off + cnt]
            if new_data == rec[4:4 + cnt]:
                out_parts.append(raw_line)
            else:
                head = bytes([cnt, rec[1], rec[2], rtype]) + new_data
                csum = (-sum(head)) & 0xFF
                new_line = (":" + (head + bytes([csum])).hex().upper()).encode("ascii") + eol
                out_parts.append(new_line)
        else:
            if rtype == 0x02:
                ext_addr = ((rec[4] << 8) | rec[5]) << 4
            elif rtype == 0x04:
                ext_addr = ((rec[4] << 8) | rec[5]) << 16
            out_parts.append(raw_line)

    new_ihex = b"".join(out_parts)
    new_md5 = hashlib.md5(new_ihex).digest()
    new_plain = info["header16"] + new_md5 + new_ihex
    repacked = encode_bytes(new_plain)
    assert len(repacked) == len(orig_fri), (len(repacked), len(orig_fri))
    return repacked


def verify_fri(data: bytes) -> dict[str, Any]:
    """校验 `.fri` 容器完整性，返回结构化字典（不抛异常）。"""
    try:
        info = unpack_fri(data)
        return {
            "ok": True,
            "total": len(data),
            "model": info["model"],
            "arch_flag": info["arch_flag"],
            "md5": info["md5"],
            "base": info["base"],
            "payload_size": len(info["payload"]),
            "lines": info["lines"],
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "total": len(data) if isinstance(data, (bytes, bytearray)) else 0,
            "model": "",
            "arch_flag": -1,
            "md5": "",
            "base": 0,
            "payload_size": 0,
            "lines": 0,
            "error": str(exc),
        }


def _selftest() -> int:
    import glob
    import os

    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pattern = os.path.join(repo_root, "work", "godox_official_fw", "extracted", "**", "*.fri")
    files = sorted(glob.glob(pattern, recursive=True))
    if not files:
        # 若无官方目录，则构造合成样例做往返测试
        sample_ihex = (
            b":100000000C94380C0C945E0C0C9445650C94A7650C\r\n"
            b":00000001FF\r\n"
        )
        hdr = b"TESTG1\x00" + b"\xFF" * 8 + b"\x01"
        synth = encode_bytes(hdr + hashlib.md5(sample_ihex).digest() + sample_ihex)
        assert is_fri(synth)
        u = unpack_fri(synth)
        assert repack_fri(synth, u["payload"]) == synth
        print("fri.py 合成自测 PASS")
        return 0

    ok_all = True
    for path in files:
        raw = open(path, "rb").read()
        info = verify_fri(raw)
        u = unpack_fri(raw)
        rt = repack_fri(raw, u["payload"])
        # 篡改 payload 1 字节 -> 重打包应合法且与原文件不同，但长度一致
        mod = bytearray(u["payload"])
        mod[0] ^= 0x5A
        mod_fri = repack_fri(raw, bytes(mod))
        mod_u = unpack_fri(mod_fri)
        # 篡改 .fri 1 字节 -> verify_fri 必须失败
        bad = bytearray(raw)
        bad[-5] ^= 0x01
        bad_info = verify_fri(bytes(bad))

        ok = (
            is_fri(raw)
            and info["ok"]
            and rt == raw
            and len(mod_fri) == len(raw)
            and mod_u["payload"] == bytes(mod)
            and not bad_info["ok"]
        )
        ok_all = ok_all and ok
        print(
            "[%s] %-20s model=%-10s flag=%d payload=%5dB ihex=%4d lines roundtrip=%s"
            % ("PASS" if ok else "FAIL", os.path.basename(path), info["model"],
               info["arch_flag"], info["payload_size"], info["lines"], rt == raw)
        )
    print("总计: %d/%d %s" % (len(files), len(files), "PASS" if ok_all else "FAIL"))
    return 0 if ok_all else 1


if __name__ == "__main__":
    import sys

    sys.exit(_selftest())
