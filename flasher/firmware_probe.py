# -*- coding: utf-8 -*-
"""统一固件格式识别、容器编解码与安全预检模块。

支持自动识别以下全部神牛固件格式（含直接从 .zip 压缩包中提取）：
1. G1_FRI       : Godox G1 `.fri`（ROL8 混淆 + 16B 头 + MD5 + Intel HEX）
2. G2_DFU       : Godox G2 `.dfu`（ST DfuSe v1.1a 容器 + CRC32）
3. G3_CONTAINER : Godox G3 V2.0 `.bin`（payload + MD5 + UTF-8 name + u16le + AA55669977882233）
4. G3_RAW_BIN   : Godox G3 Legacy 裸 `.bin`（ARM Cortex-M 向量表镜像）
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import struct
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_KP_DIR = str(
    Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "keypatch"
)
if os.path.isdir(_KP_DIR) and _KP_DIR not in sys.path:
    sys.path.insert(0, _KP_DIR)

try:
    from dfuse import DfuSeError, is_dfuse, unpack_dfu  # type: ignore[import-not-found]
    from fri import is_fri, unpack_fri  # type: ignore[import-not-found]
except ImportError:
    from keypatch.dfuse import DfuSeError, is_dfuse, unpack_dfu
    from keypatch.fri import is_fri, unpack_fri

# G3 V2.0 容器尾部 8 字节魔数（USB 通信与容器格式互操作实证）
G3_CONTAINER_MAGIC = bytes.fromhex("AA55669977882233")

# G1 arch_flag -> 目标 Atmel XMEGA 芯片与 VID/PID（DFU 协议实测对照）
G1_ARCH_MAP: dict[int, dict[str, Any]] = {
    1: {
        "mcu": "atxmega128b1",
        "vid": 0x03EB,
        "pid": 0x2FEA,
        "flash_size": 0x20000,
        "boot_size": 0x2000,
        "page_size": 0x100,
    },
    0: {
        "mcu": "atxmega128a1u",
        "vid": 0x03EB,
        "pid": 0x2FED,
        "flash_size": 0x20000,
        "boot_size": 0x2000,
        "page_size": 0x100,
    },
}


@dataclass
class FirmwareInfo:
    """统一固件解析结果。"""

    protocol: str                  # "G1" | "G2" | "G3"
    format_id: str                 # "G1_FRI" | "G2_DFU" | "G3_CONTAINER" | "G3_RAW_BIN"
    filename: str
    file_size: int
    payload_size: int
    sha256: str
    md5: str
    valid: bool = True
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    # 识别出的元数据
    model_hint: str = ""           # 从容器头/文件名提取的型号
    expected_vid: int | None = None
    expected_pid: int | None = None
    target_mcu: str = ""
    base_addr: int | None = None
    g3_container_name: str = ""    # G3 V2.0 容器内嵌文件名
    g3_is_v2_container: bool = False
    g1_arch_flag: int | None = None
    arm_vector_ok: bool | None = None
    arm_initial_sp: int | None = None
    arm_reset_handler: int | None = None
    from_zip: bool = False
    zip_member: str = ""

    # 原始数据（不序列化到 JSON）
    raw_bytes: bytes = field(default=b"", repr=False)
    payload: bytes = field(default=b"", repr=False)
    g2_targets: list[dict[str, Any]] = field(default_factory=list, repr=False)

    def to_dict(self) -> dict[str, Any]:
        """转为可 JSON 序列化的摘要字典（剔除大二进制 payload）。"""
        d: dict[str, Any] = {
            "protocol": self.protocol,
            "format_id": self.format_id,
            "filename": self.filename,
            "file_size": self.file_size,
            "payload_size": self.payload_size,
            "sha256": self.sha256,
            "md5": self.md5,
            "valid": self.valid,
            "warnings": list(self.warnings),
            "errors": list(self.errors),
            "model_hint": self.model_hint,
            "expected_vid": f"0x{self.expected_vid:04X}" if self.expected_vid is not None else None,
            "expected_pid": f"0x{self.expected_pid:04X}" if self.expected_pid is not None else None,
            "target_mcu": self.target_mcu,
            "base_addr": f"0x{self.base_addr:08X}" if self.base_addr is not None else None,
            "g3_is_v2_container": self.g3_is_v2_container,
            "g3_container_name": self.g3_container_name,
            "g1_arch_flag": self.g1_arch_flag,
            "arm_vector_ok": self.arm_vector_ok,
            "from_zip": self.from_zip,
            "zip_member": self.zip_member,
        }
        if self.g2_targets:
            d["g2_targets"] = [
                {
                    "alt_setting": t["alt_setting"],
                    "name": t["name"],
                    "elements": [
                        {"address": f"0x{e['address']:08X}", "size": e["size"]}
                        for e in t["elements"]
                    ],
                }
                for t in self.g2_targets
            ]
        return d


def unpack_g3_v2_container(data: bytes | bytearray) -> dict[str, Any] | None:
    """尝试解析 G3 V2.0 容器（与标准 G3 V2.0 容器尾结构逐字节一致）。

    容器布局::

        payload                     N 字节
        MD5(payload)                16 字节
        name_utf8                   L 字节
        L                           u16 小端
        AA 55 66 99 77 88 22 33     8 字节魔数

    若文件末尾不含魔数，返回 None；若含魔数但损坏（长度非法或 MD5 不符），
    抛出 ValueError。
    """
    raw = bytes(data)
    if not raw.endswith(G3_CONTAINER_MAGIC):
        return None
    if len(raw) < 10:
        raise ValueError("G3 V2.0 容器尾部不完整")

    name_len = struct.unpack_from("<H", raw, len(raw) - 10)[0]
    footer_len = name_len + 26
    if name_len == 0 or len(raw) <= footer_len:
        raise ValueError(
            f"G3 V2.0 容器尾部长度非法（name_len={name_len}, file_size={len(raw)}）"
        )

    payload_len = len(raw) - footer_len
    payload = raw[:payload_len]
    stored_md5 = raw[payload_len : payload_len + 16]
    name_bytes = raw[payload_len + 16 : payload_len + 16 + name_len]
    actual_md5 = hashlib.md5(payload).digest()

    if stored_md5 != actual_md5:
        raise ValueError(
            f"G3 V2.0 容器 MD5 校验失败：期望 {stored_md5.hex()}，实际 {actual_md5.hex()}"
        )

    try:
        name = name_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"G3 V2.0 容器嵌入文件名不是合法 UTF-8: {exc}") from exc

    return {
        "payload": payload,
        "payload_size": payload_len,
        "footer_size": footer_len,
        "md5": stored_md5.hex(),
        "name": name,
    }


def pack_g3_v2_container(payload: bytes | bytearray, name: str) -> bytes:
    """将裸 G3 固件 payload 封装为官方 Godox G3 V2.0 容器。"""
    body = bytes(payload)
    if not body:
        raise ValueError("G3 V2.0 容器的固件内容不能为空")
    name_bytes = name.encode("utf-8")
    if not (1 <= len(name_bytes) <= 0xFFFF):
        raise ValueError("容器文件名长度必须在 1..65535 字节之间")
    md5 = hashlib.md5(body).digest()
    return body + md5 + name_bytes + struct.pack("<H", len(name_bytes)) + G3_CONTAINER_MAGIC


def _arm_vector_info(payload: bytes) -> tuple[int | None, int | None, int | None]:
    """按 Cortex-M 向量表推断应用基址并返回 SP、Reset_Handler。"""
    if len(payload) < 16:
        return None, None, None
    sp, reset, nmi, fault = struct.unpack_from("<IIII", payload, 0)
    # X3 Pro 五个卡口的初始 SP 均为 0x20270000，复位入口在向量表之后约 64 KiB。
    # 同时核对三个 Thumb 入口及镜像范围，不能把复位入口所在页当作应用基址。
    if sp == 0x20270000:
        base = 0x08020000
        limit = min(base + len(payload), 0x08040000)
        if all(0x08030000 <= addr < limit and addr & 1 for addr in (reset, nmi, fault)):
            return base, sp, reset
    # 典型 MCU SRAM: 0x20000000..0x20200000（4 字节对齐）或 CCMRAM 0x10000000..0x10020000
    sp_ok = ((0x20000000 <= sp <= 0x20200000) or (0x10000000 <= sp <= 0x10040000)) and (sp & 3) == 0
    # 典型 Flash Reset_Handler: 0x08000000..0x08400000（Thumb 模式 bit0 == 1）
    reset_ok = (0x08000000 <= reset <= 0x08400000) and (reset & 1) == 1
    return (reset & ~0x3FF) if sp_ok and reset_ok else None, sp, reset


def _guess_model_from_filename(filename: str) -> str:
    """从文件名提取干净的型号线索（去除版本号、扩展名与补丁后缀）。"""
    stem = Path(filename).stem
    # 版本号必须跟在分隔符后，否则 V100S、V860IIIS 本身会被当成版本号。
    model = re.split(
        r"[_\s-]+(?:v\d|rf\d+v\d|(?:app|patched|patch|keypatch|key[0-9a-f]{4}|mod|container)(?=$|[_\s-]))",
        stem, maxsplit=1, flags=re.I,
    )[0].strip("_- ")
    # iT30Pro S V1.07 的内嵌名拼接了三个型号。演练只模拟首个型号的 A1 回复，
    # 保留原始容器名供正式握手独立核对。
    if model.casefold() == "it30prosit30sv480s":
        return "iT30ProS"
    return model or stem


def _extract_from_zip(raw: bytes, zip_name: str) -> tuple[bytes, str, str]:
    """若输入为 .zip，自动定位内部的 .fri / .dfu / .bin 固件文件。"""
    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        candidates = []
        for member in zf.infolist():
            path = Path(member.filename.replace("\\", "/"))
            if member.is_dir() or path.suffix.lower() not in (".fri", ".dfu", ".bin"):
                continue
            if path.name.startswith("._") or "__MACOSX" in path.parts:
                continue
            candidates.append((member, path.name))
        if not candidates:
            raise ValueError(f"压缩包 {zip_name} 中未找到 .fri / .dfu / .bin 固件文件")
        # X2T-S 标准版和 Z01 的原厂文件甚至同名，不能按文件名或大小代选。
        if len(candidates) != 1:
            raise ValueError(f"压缩包 {zip_name} 包含 {len(candidates)} 个固件文件，请解压后按机型、卡口和硬件版本选择单个文件")
        member, basename = candidates[0]
        return zf.read(member), basename, member.filename


def inspect_firmware(
    source: str | os.PathLike[str] | bytes | bytearray,
    *,
    filename: str = "",
) -> FirmwareInfo:
    """统一解析任意神牛固件文件或字节流（支持 .fri / .dfu / .bin / .zip）。"""
    if isinstance(source, (str, os.PathLike)):
        p = Path(source)
        if not p.is_file():
            raise FileNotFoundError(f"固件文件不存在: {p}")
        raw = p.read_bytes()
        fname = filename or p.name
    elif isinstance(source, (bytes, bytearray)):
        raw = bytes(source)
        fname = filename or "firmware.bin"
    else:
        raise TypeError(f"不支持的固件输入类型: {type(source).__name__}")

    from_zip = False
    zip_member = ""
    if raw.startswith((b"PK\x03\x04", b"PK\x05\x06")) or Path(fname).suffix.lower() == ".zip":
        try:
            raw, fname, zip_member = _extract_from_zip(raw, fname)
        except (zipfile.BadZipFile, RuntimeError) as exc:
            raise ValueError(f"无法读取 ZIP 固件包 {fname}: {exc}") from exc
        from_zip = True

    ext = Path(fname).suffix.lower()
    file_size = len(raw)
    sha256 = hashlib.sha256(raw).hexdigest()
    md5 = hashlib.md5(raw).hexdigest()

    # 1. 检测 G2 ST DfuSe (.dfu)
    if raw[:5] == b"DfuSe" or ext == ".dfu":
        try:
            dfu = unpack_dfu(raw, verify_crc=True)
        except DfuSeError as exc:
            return FirmwareInfo(
                protocol="G2",
                format_id="G2_DFU",
                filename=fname,
                file_size=file_size,
                payload_size=0,
                sha256=sha256,
                md5=md5,
                valid=False,
                errors=[f"G2 DfuSe 容器校验失败: {exc}"],
                model_hint=_guess_model_from_filename(fname),
                expected_vid=0x0483,
                expected_pid=0xDF11,
                from_zip=from_zip,
                zip_member=zip_member,
                raw_bytes=raw,
            )

        sfx = dfu["suffix"]
        vid = sfx["id_vendor"] if sfx["id_vendor"] not in (0, 0xFFFF) else 0x0483
        pid = sfx["id_product"] if sfx["id_product"] not in (0, 0xFFFF) else 0xDF11
        total_payload = sum(
            el["size"] for t in dfu["targets"] for el in t["elements"]
        )
        tname = dfu["targets"][0]["name"] if dfu["targets"] else ""
        return FirmwareInfo(
            protocol="G2",
            format_id="G2_DFU",
            filename=fname,
            file_size=file_size,
            payload_size=total_payload,
            sha256=sha256,
            md5=md5,
            valid=True,
            model_hint=_guess_model_from_filename(fname) or tname,
            expected_vid=vid,
            expected_pid=pid,
            target_mcu="STM32 (ST DfuSe)",
            base_addr=dfu["base_addr"],
            from_zip=from_zip,
            zip_member=zip_member,
            raw_bytes=raw,
            payload=dfu["payload"],
            g2_targets=dfu["targets"],
        )

    # 2. 检测 G1 .fri 容器
    if is_fri(raw) or ext == ".fri":
        try:
            fri = unpack_fri(raw)
        except ValueError as exc:
            return FirmwareInfo(
                protocol="G1",
                format_id="G1_FRI",
                filename=fname,
                file_size=file_size,
                payload_size=0,
                sha256=sha256,
                md5=md5,
                valid=False,
                errors=[f"G1 .fri 容器校验失败: {exc}"],
                model_hint=_guess_model_from_filename(fname),
                expected_vid=0x03EB,
                from_zip=from_zip,
                zip_member=zip_member,
                raw_bytes=raw,
            )

        arch_flag = int(fri["arch_flag"])
        arch = G1_ARCH_MAP.get(arch_flag, G1_ARCH_MAP[0])
        warnings: list[str] = []
        if len(fri["payload"]) > arch["flash_size"] - arch["boot_size"]:
            warnings.append(
                f"镜像大小 {len(fri['payload'])}B 超出常规应用区上限 "
                f"{arch['flash_size'] - arch['boot_size']}B，请确认设备 Flash 容量"
            )
        return FirmwareInfo(
            protocol="G1",
            format_id="G1_FRI",
            filename=fname,
            file_size=file_size,
            payload_size=len(fri["payload"]),
            sha256=sha256,
            md5=fri["md5"],
            valid=True,
            warnings=warnings,
            model_hint=fri["model"],
            expected_vid=arch["vid"],
            expected_pid=arch["pid"],
            target_mcu=arch["mcu"],
            base_addr=fri["base"],
            g1_arch_flag=arch_flag,
            from_zip=from_zip,
            zip_member=zip_member,
            raw_bytes=raw,
            payload=fri["payload"],
        )

    # 3. 检测 G3 V2.0 容器 (.bin 尾部带 AA55669977882233)
    if raw.endswith(G3_CONTAINER_MAGIC):
        try:
            cinfo = unpack_g3_v2_container(raw)
        except ValueError as exc:
            return FirmwareInfo(
                protocol="G3",
                format_id="G3_CONTAINER",
                filename=fname,
                file_size=file_size,
                payload_size=0,
                sha256=sha256,
                md5=md5,
                valid=False,
                errors=[str(exc)],
                model_hint=_guess_model_from_filename(fname),
                expected_vid=0x0483,
                expected_pid=0x572B,
                g3_is_v2_container=True,
                from_zip=from_zip,
                zip_member=zip_member,
                raw_bytes=raw,
            )

        assert cinfo is not None
        base, sp, reset = _arm_vector_info(cinfo["payload"])
        vec_ok = base is not None
        warnings = []
        if not vec_ok:
            warnings.append("容器 payload 头部非标准 Cortex-M 向量表（部分加密/自定义引导机型属正常现象）")
        return FirmwareInfo(
            protocol="G3",
            format_id="G3_CONTAINER",
            filename=fname,
            file_size=file_size,
            payload_size=cinfo["payload_size"],
            sha256=sha256,
            md5=cinfo["md5"],
            valid=True,
            warnings=warnings,
            model_hint=_guess_model_from_filename(cinfo["name"]),
            expected_vid=0x0483,
            expected_pid=0x572B,
            target_mcu="STM32 / AT32 (G3 V2.0 HID)",
            base_addr=base,
            g3_container_name=cinfo["name"],
            g3_is_v2_container=True,
            arm_vector_ok=vec_ok,
            arm_initial_sp=sp,
            arm_reset_handler=reset,
            from_zip=from_zip,
            zip_member=zip_member,
            raw_bytes=raw,
            payload=cinfo["payload"],
        )

    # 4. 检测 G3 裸 .bin
    base, sp, reset = _arm_vector_info(raw)
    vec_ok = base is not None
    warnings = []
    errors = []
    valid = True
    if file_size == 0:
        valid = False
        errors.append("固件文件为空（0 字节）")
    elif file_size > 4 * 1024 * 1024:
        warnings.append(f"文件体积较大（{file_size} 字节），请确认是否为神牛固件")
    if not vec_ok:
        warnings.append(
            "未检测到标准 ARM Cortex-M 向量表（SP/Reset_Handler）；若为非 G3 加密包或压缩包请核实"
        )
    if ext not in (".bin", ""):
        warnings.append(f"文件扩展名为 {ext}，已按 G3 裸镜像解析，请核对文件来源")

    return FirmwareInfo(
        protocol="G3",
        format_id="G3_RAW_BIN",
        filename=fname,
        file_size=file_size,
        payload_size=file_size,
        sha256=sha256,
        md5=md5,
        valid=valid,
        warnings=warnings,
        errors=errors,
        model_hint=_guess_model_from_filename(fname),
        expected_vid=0x0483,
        expected_pid=0x572B,
        target_mcu="STM32 / AT32 (G3 HID)",
        base_addr=base,
        g3_is_v2_container=False,
        arm_vector_ok=vec_ok,
        arm_initial_sp=sp,
        arm_reset_handler=reset,
        from_zip=from_zip,
        zip_member=zip_member,
        raw_bytes=raw,
        payload=raw,
    )


def _norm_model_token(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def extract_model_stem(name: str) -> str:
    """从固件文件名或 G3 V2.0 容器内嵌名中提取精确归一化的型号主干。

    例如：
    - ``iT30ProC_V1.02.bin`` -> ``it30proc``
    - ``X3pro_S_v1.11_app_keyD798.bin`` -> ``x3pros``
    - ``iT32_V1.18_王者荣耀.bin`` -> ``it32``
    - ``X2TC_Z02_V1.01.bin`` -> ``x2tcz02``
    - ``XR_V1.04.bin`` -> ``xr`` / ``XRS_V1.04.bin`` -> ``xrs``
    """
    base = Path((name or "").strip()).name
    # 剥离扩展名
    base = re.sub(r"\.(bin|dfu|fri|zip)$", "", base, flags=re.IGNORECASE)
    # 剥离常见补丁/版本/构建后缀（保留型号与卡口字母及 Z01/Z02 硬件版本）
    cut = re.split(
        r"(?:[_\-\s]+(?:v\d[\d._]*|rf\d+v\d[\d._]*|key[0-9a-f]{1,4}|app|container|mask|stock|patched|s[0-9a-f]{6,}|ar|wz)\b|[\u4e00-\u9fff])",
        base,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    cut = cut.strip(" _-")
    return _norm_model_token(cut)


def g3_device_id_matches_text(hw_device_id: str, target_text: str) -> bool:
    """严格比对硬件上报的 G3 V2.0 device_id 与固件文件名/容器内嵌名。

    彻底杜绝脆弱的 ``dev_id in target_text`` 子串误匹配：
    - ``XR`` 绝不匹配 ``XRS_V1.04.bin``
    - ``X3Pro`` 绝不匹配 ``X3pro_S_v1.11_app.bin``
    - ``AD200`` 绝不匹配 ``AD200ProII_V1.05.bin``
    - ``V480S`` 绝不匹配 ``iT30ProSiT30SV480S_V1.07.bin``
    同时合法兼容：
    - ``X3ProS`` <-> ``X3pro_S_v1.11_app.bin``
    - ``iT32`` <-> ``iT32_V1.18_王者荣耀.bin``
    - ``iT30ProS`` <-> ``iT30ProSiT30SV480S_V1.07.bin``（仅允许首部复合主型号，不匹配尾部 V480S）
    - ``X2TC`` <-> ``X2TC_Z02_V1.01.bin``（仅当硬件未带 Z 编号且目标名紧跟 ``_Z\\d+``）
    """
    raw_hw = (hw_device_id or "").strip()
    raw_tgt = Path((target_text or "").strip()).name
    hw_norm = _norm_model_token(raw_hw)
    if len(hw_norm) < 2 or not raw_tgt:
        return False

    tgt_stem = extract_model_stem(raw_tgt)
    if not tgt_stem:
        return False
    if hw_norm == tgt_stem:
        return True

    # 兼容神牛官方复合容器名（如 iT30ProSiT30SV480S_V1.07.bin）：仅匹配首部主型号且后接新词边界
    raw_stem = re.sub(r"\.(bin|dfu|fri|zip)$", "", raw_tgt, flags=re.IGNORECASE)
    if raw_stem.lower().startswith(raw_hw.lower()):
        rest = raw_stem[len(raw_hw):]
        if rest == "":
            return True
        if rest[0] in ("_", "-", " "):
            # 若紧跟 _C/_N/_S/_F/_O/_L/_P 单字母卡口后缀（如 X3pro_S），则 hw='X3pro' 绝不能匹配 X3pro_S！
            if re.match(r"^[_\-\s]+[cnsfolp](?:$|[_\-\s])", rest, flags=re.IGNORECASE):
                return False
            # 若紧跟版本/Zxx/app/key/中文后缀，则是合法匹配
            if re.match(r"^[_\-\s]+(?:v\d|z\d+|app\b|key[0-9a-f]+|container\b|mask\b|[\u4e00-\u9fff])", rest, flags=re.IGNORECASE):
                return True
        # 针对 iT30ProS 后直接拼接 iT30S（小写 i 开头的新产品前缀）
        if re.match(r"^iT\d", rest):
            return True

    return False


def g3_device_id_matches_firmware(hw_device_id: str, fw: FirmwareInfo) -> bool:
    """结合容器内嵌名与文件名双重核验 G3 V2.0 硬件 ID 是否精确匹配当前固件。"""
    hw_clean = (hw_device_id or "").strip()
    if not hw_clean:
        return False
    if fw.g3_is_v2_container and fw.g3_container_name:
        if not g3_device_id_matches_text(hw_clean, fw.g3_container_name):
            return False
        # 若文件名本身包含明确的不同型号主干（非临时名如 bad_v2 / firmware），同样不得冲突
        fn_stem = extract_model_stem(fw.filename)
        hw_norm = _norm_model_token(hw_clean)
        if fn_stem and fn_stem not in ("firmware", "fw", "out", "temp", "tmp", "test", "patched", "stock"):
            cn_stem = extract_model_stem(fw.g3_container_name)
            if fn_stem != hw_norm and fn_stem != cn_stem and not g3_device_id_matches_text(hw_clean, fw.filename):
                # 允许标准改名（如 ad100_v2.bin 封装 AD100Pro_V1.2.bin，仅当文件名主干与容器主干不一致但硬件与容器精确相等）
                if hw_norm != cn_stem:
                    return False
        return True
    return g3_device_id_matches_text(hw_clean, fw.filename)


def check_compatibility(
    fw: FirmwareInfo,
    dev: Any,
    *,
    force: bool = False,
    expected_g3_v2: bool | None = None,
) -> dict[str, Any]:
    """刷写前安全兼容性预检：核对协议代际、VID/PID、G2 Flash 边界与 G3 V2.0/Legacy 设备 ID。

    返回::

        {
            "compatible": bool,
            "level": "ok" | "warning" | "error",
            "reasons": list[str],
            "warnings": list[str],
        }
    """
    reasons: list[str] = []
    warnings: list[str] = list(fw.warnings)

    if not fw.valid:
        reasons.extend(fw.errors or ["固件文件校验未通过"])
        return {"compatible": False, "level": "error", "reasons": reasons, "warnings": warnings}

    # 1. 协议代际必须严格匹配（G1 / G2 / G3 绝不允许跨代混刷）
    if fw.protocol != dev.protocol:
        reasons.append(
            f"协议不匹配：所选固件为 {fw.protocol} ({fw.format_id})，"
            f"但当前连接设备为 {dev.protocol} (VID=0x{dev.vid:04X}, PID=0x{dev.pid:04X})。"
            "严禁跨代刷写！"
        )
        return {"compatible": False, "level": "error", "reasons": reasons, "warnings": warnings}

    # 2. G1 芯片型号 PID 严格匹配（ATxmega128B1 0x2FEA vs ATxmega128A1U 0x2FED）
    if fw.protocol == "G1":
        if fw.expected_pid is not None and dev.pid != fw.expected_pid:
            msg = (
                f"G1 MCU 型号不匹配：固件目标为 {fw.target_mcu} (PID 0x{fw.expected_pid:04X}, "
                f"arch_flag={fw.g1_arch_flag})，但连接设备 PID 为 0x{dev.pid:04X}"
            )
            if force:
                warnings.append(f"[强制模式] {msg}")
            else:
                reasons.append(msg)

    # 2.5 G2 STM32 Flash 容量与只读 Bootloader 边界硬校验（即使 force 也不允许覆盖 Bootloader 或越界写入）
    if fw.protocol == "G2":
        layout_str = str(getattr(dev, "flash_layout", "") or "").strip()
        if layout_str and fw.g2_targets:
            from flasher.proto_g2 import G2ProtocolError, parse_dfuse_memory_layout, validate_g2_range_against_sectors
            sectors = parse_dfuse_memory_layout(layout_str)
            if sectors:
                for tgt in fw.g2_targets:
                    for el in tgt.get("elements") or []:
                        if el.get("size", 0) <= 0:
                            continue
                        try:
                            validate_g2_range_against_sectors(sectors, el["address"], el["size"])
                        except G2ProtocolError as exc:
                            reasons.append(f"G2 Flash 分区安全校验失败：{exc}（设备分区表：{layout_str}）")
        if not reasons:
            warnings.append(
                "G2 STM32 DFU 底层协议不上报具体机型/卡口，请务必核对机身型号与卡口一致后再刷写"
            )

    # 3. G3 V2.0 与 Legacy 双向互锁核对
    if fw.protocol == "G3":
        dev_is_v2 = bool(getattr(dev, "g3_v2", False))
        dev_id = (getattr(dev, "g3_device_id", "") or "").strip()

        if dev_is_v2:
            if not dev_id and not force:
                reasons.append("G3 V2.0 设备未返回有效型号 ID，请重新扫描设备")
            elif expected_g3_v2 is False and not force:
                reasons.append(
                    f"硬件协议代次冲突：当前连接的硬件为 G3 V2.0 设备（硬件直报 ID: '{dev_id or '未知'}'），"
                    f"但所选目标机型属于 G3 Legacy 系列（'{fw.filename}'），严禁跨代混刷！"
                )
            elif fw.g3_is_v2_container:
                if dev_id and not g3_device_id_matches_firmware(dev_id, fw):
                    msg = (
                        f"G3 V2.0 设备 ID 不匹配：硬件直报 '{dev_id}'，"
                        f"固件容器内嵌名为 '{fw.g3_container_name}'（文件 '{fw.filename}'）"
                    )
                    if force:
                        warnings.append(f"[强制模式] {msg}")
                    else:
                        reasons.append(msg)
            else:
                # V2.0 设备 + 裸 .bin（例如用户自己改的裸补丁 bin）
                if force:
                    warnings.append(
                        f"设备为 G3 V2.0 ('{dev_id or '未知'}')，已启用强制裸镜像模式直发 payload（cmd=0x08）"
                    )
                else:
                    if dev_id and g3_device_id_matches_text(dev_id, fw.filename):
                        warnings.append(
                            f"设备为 G3 V2.0 ('{dev_id}')，所选为裸 .bin（文件名主干精确命中设备 ID），"
                            "将以 V2.0 协议直接发送 payload"
                        )
                    else:
                        reasons.append(
                            f"设备为 G3 V2.0（硬件直报 ID: '{dev_id or '未知'}'），"
                            f"但所选裸 .bin 文件 '{fw.filename}' 既无 V2.0 容器头，文件名主干也与设备 ID 不一致。"
                            "请核对型号无误后打包 V2.0 容器或勾选强制刷写。"
                        )
        else:
            if expected_g3_v2 is True:
                msg = (
                    f"G3 V2.0 握手未通过：目标机型 '{fw.filename}' 为原生 G3 V2.0 硬件，"
                    "但当前连接的 USB 设备表现为 G3 Legacy（未回复 0xA1 型号 ID）。"
                    "这通常意味着错插了 G3 Legacy 机型，或设备刚接入握手未就绪；已禁止降级写入以防变砖！"
                )
                if force:
                    warnings.append(f"[强制模式] {msg}")
                else:
                    reasons.append(msg)
            elif fw.g3_is_v2_container:
                msg = (
                    f"固件 '{fw.filename}' 带有 G3 V2.0 容器（内嵌名 '{fw.g3_container_name}'），"
                    "但当前设备未响应 V2.0 握手（表现为 G3 Legacy）。"
                    "若当前实际插的是 V2.0 设备，降级按 Legacy 写入会导致变砖！请重新插拔扫描，或确认确为 Legacy 设备再勾选「强制同代写入」。"
                )
                if force:
                    warnings.append(f"[强制模式] {msg}（已剥离容器尾部写入 {fw.payload_size}B 净 payload）")
                else:
                    reasons.append(msg)
            else:
                warnings.append(
                    "G3 Legacy 设备底层协议不校验设备型号，请务必确认所选固件与当前机身型号及卡口完全一致"
                )

    # 4. 驱动可用性检查
    if getattr(dev, "driver_status", "ready") != "ready":
        reasons.append(
            f"USB 驱动未就绪 ({getattr(dev, 'driver_message', dev.driver_status)})"
        )

    if reasons:
        return {"compatible": False, "level": "error", "reasons": reasons, "warnings": warnings}
    return {
        "compatible": True,
        "level": "warning" if warnings else "ok",
        "reasons": [],
        "warnings": warnings,
    }
