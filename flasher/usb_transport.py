# -*- coding: utf-8 -*-
"""Godox G1 / G2 / G3 零第三方依赖 USB 传输层与设备枚举器。

Windows 平台纯标准库 ctypes 直连系统 DLL / 原厂驱动 IOCTL：
- G3 (0483:572B):  hid.dll + setupapi.dll + kernel32.dll（100% 免驱，支持 Overlapped 超时）
- G2 (0483:DF11):  原厂 STTub30.sys IOCTL（0x222014 / 0x22200C / 0x222010 / 0x222030）
                   + WinUSB (winusb.dll) + 可选 pyusb
- G1 (03EB:2FEA /  原厂 libusb0.sys IOCTL（0x222004 / 0x222018 / 0x222030 / 0x222034）
      03EB:2FED):  + WinUSB (winusb.dll) + 可选 pyusb

Linux / macOS 平台自动检测并回退可选 `hidapi` (`hid`) 与 `pyusb` (`usb.core`)。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import hashlib
import os
import re
import struct
import sys
import time
import uuid
from abc import ABC, abstractmethod
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

# 目标设备 VID/PID 常量（经 G1/G2/G3 官方包静态解包核实）
G1_VID = 0x03EB
G1_PIDS: dict[int, str] = {
    0x2FEA: "atxmega128b1",
    0x2FED: "atxmega128a1u",
}
G2_VID = 0x0483
G2_PID = 0xDF11
G3_VID = 0x0483
G3_PID = 0x572B

KNOWN_TARGETS: dict[tuple[int, int], tuple[str, str]] = {
    (G1_VID, 0x2FEA): ("G1", "ATxmega128B1 USB DFU"),
    (G1_VID, 0x2FED): ("G1", "ATxmega128A1U USB DFU"),
    (G2_VID, G2_PID): ("G2", "STM32 DfuSe Bootloader"),
    (G3_VID, G3_PID): ("G3", "Godox G3 USB HID IAP"),
}


class TransportError(RuntimeError):
    """USB 底层打开或收发错误。"""


@contextmanager
def usb_step(label: str):
    """保留失败的具体 USB 操作及等待时长。写入结果不明时不重发。"""
    started = time.monotonic()
    try:
        yield
    except (TransportError, OSError) as exc:
        raise TransportError(f"{label}（耗时 {time.monotonic() - started:.3f}s）：{exc}") from exc


@dataclass
class DeviceInfo:
    """扫描到的神牛刷机目标设备描述。"""

    id: str                         # 唯一标识（用于 CLI/API 选择设备）
    protocol: str                   # "G1" | "G2" | "G3"
    vid: int
    pid: int
    backend: str                    # "win_hid" | "sttub30" | "winusb" | "libusb0" | "pyusb" | "hidapi" | "none"
    path: str                       # OS 设备路径
    description: str                # 人类可读描述
    driver_service: str = ""        # Windows 内核服务名（如 STTub30 / WINUSB / libusb0 / HidUsb）
    driver_status: str = "ready"    # "ready" | "missing_driver" | "error"
    driver_message: str = ""
    mcu_hint: str = ""
    g3_v2: bool = False
    g3_device_id: str = ""
    product_string: str = ""
    manufacturer: str = ""
    serial_number: str = ""
    bcd_device: int = 0
    flash_layout: str = ""
    hardware_key: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "protocol": self.protocol,
            "vid": f"0x{self.vid:04X}",
            "pid": f"0x{self.pid:04X}",
            "vid_int": self.vid,
            "pid_int": self.pid,
            "backend": self.backend,
            "path": self.path,
            "description": self.description,
            "driver_service": self.driver_service,
            "driver_status": self.driver_status,
            "driver_message": self.driver_message,
            "mcu_hint": self.mcu_hint,
            "g3_v2": self.g3_v2,
            "g3_device_id": self.g3_device_id,
            "product_string": self.product_string,
            "manufacturer": self.manufacturer,
            "serial_number": self.serial_number,
            "bcd_device": f"0x{self.bcd_device:04X}" if self.bcd_device else "",
            "flash_layout": self.flash_layout,
            "hardware_key": self.hardware_key or f"{self.protocol}:{self.vid:04X}:{self.pid:04X}:{self.serial_number or self.path}",
        }


# ---------------------------------------------------------------------------
# 传输抽象接口（生产后端与单元测试 Mock 设备共用）
# ---------------------------------------------------------------------------


class HidTransport(ABC):
    """G3 USB HID 报告传输抽象接口。"""

    @abstractmethod
    def write_report(self, data: bytes) -> int:
        """发送 65 字节输出报告（含首字节 ReportID 0x00）。"""

    @abstractmethod
    def read_report(self, timeout_ms: int = 1000) -> bytes:
        """读取设备返回报告（超时返回空 bytes）。"""

    @abstractmethod
    def close(self) -> None:
        """释放底层句柄。"""

    def __enter__(self) -> "HidTransport":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()


class DfuControlTransport(ABC):
    """G1 / G2 USB Control Transfer 抽象接口。"""

    @abstractmethod
    def control_out(
        self,
        bm_request_type: int,
        b_request: int,
        w_value: int,
        w_index: int,
        data: bytes = b"",
        *,
        timeout_ms: int = 5000,
    ) -> int:
        """发送主机到设备的 USB Control OUT 传输，返回发送字节数。"""

    @abstractmethod
    def control_in(
        self,
        bm_request_type: int,
        b_request: int,
        w_value: int,
        w_index: int,
        length: int,
        *,
        timeout_ms: int = 5000,
    ) -> bytes:
        """发送设备到主机的 USB Control IN 传输，返回读取数据。"""

    def get_string_descriptor(self, index: int, lang_id: int = 0x0409) -> str:
        """读取 USB 字符串描述符（默认走标准 GET_DESCRIPTOR 控制请求）。"""
        raw = self.control_in(0x80, 0x06, (0x03 << 8) | (index & 0xFF), lang_id, 255, timeout_ms=2000)
        if len(raw) < 2 or raw[1] != 0x03:
            return ""
        n = min(len(raw), raw[0])
        return raw[2:n].decode("utf-16-le", errors="ignore").rstrip("\x00")

    def checked_dnload(self, request: int, value: int, interface: int, data: bytes, timeout_ms: int) -> int:
        sent = self.control_out(0x21, request, value, interface, data, timeout_ms=timeout_ms)
        if sent != len(data):
            raise TransportError(f"DFU 短写（实际 {sent}/{len(data)} 字节），已停止传输")
        return sent

    def get_dfu_transfer_size(self) -> int:
        """尝试从配置描述符里的 DFU Functional Descriptor (type 0x21) 解析 wTransferSize。"""
        try:
            hdr = self.control_in(0x80, 0x06, 0x0200, 0, 9, timeout_ms=1500)
            if len(hdr) < 4 or hdr[1] != 0x02:
                return 2048
            total_len = struct.unpack_from("<H", hdr, 2)[0]
            cfg = self.control_in(0x80, 0x06, 0x0200, 0, min(total_len, 512), timeout_ms=1500)
            pos = 0
            while pos + 2 <= len(cfg):
                blen = cfg[pos]
                btype = cfg[pos + 1]
                if blen < 2 or pos + blen > len(cfg):
                    break
                if btype == 0x21 and blen >= 7:
                    return struct.unpack_from("<H", cfg, pos + 5)[0]
                pos += blen
        except TransportError:
            pass
        return 2048

    def get_dfu_interface_string_index(self, alt_setting: int = 0) -> int | None:
        """从配置描述符里的 Interface Descriptor (type 0x04) 提取对应 AltSetting 的 iInterface 字符串索引。"""
        try:
            hdr = self.control_in(0x80, 0x06, 0x0200, 0, 9, timeout_ms=1500)
            if len(hdr) < 4 or hdr[1] != 0x02:
                return None
            total_len = struct.unpack_from("<H", hdr, 2)[0]
            cfg = self.control_in(0x80, 0x06, 0x0200, 0, min(total_len, 512), timeout_ms=1500)
            pos = 0
            fallback: int | None = None
            while pos + 2 <= len(cfg):
                blen = cfg[pos]
                btype = cfg[pos + 1]
                if blen < 2 or pos + blen > len(cfg):
                    break
                if btype == 0x04 and blen >= 9:
                    b_alt = cfg[pos + 3]
                    b_cls = cfg[pos + 5]
                    b_sub = cfg[pos + 6]
                    i_iface = cfg[pos + 8]
                    if b_alt == alt_setting and i_iface > 0:
                        if b_cls == 0xFE and b_sub == 0x01:
                            return int(i_iface)
                        if fallback is None:
                            fallback = int(i_iface)
                pos += blen
            return fallback
        except TransportError:
            return None

    @abstractmethod
    def close(self) -> None:
        """释放底层句柄。"""

    def __enter__(self) -> "DfuControlTransport":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()


# ---------------------------------------------------------------------------
# Windows 原生 Win32 / SetupAPI / HID / WinUSB / STTub30 / libusb0 实现
# ---------------------------------------------------------------------------

if sys.platform == "win32":
    _IS_64BIT = ctypes.sizeof(ctypes.c_void_p) == 8
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    GENERIC_READ = 0x80000000
    GENERIC_WRITE = 0x40000000
    FILE_SHARE_READ = 0x00000001
    FILE_SHARE_WRITE = 0x00000002
    OPEN_EXISTING = 3
    FILE_FLAG_OVERLAPPED = 0x40000000
    ERROR_IO_PENDING = 997
    WAIT_OBJECT_0 = 0x00000000
    WAIT_TIMEOUT = 0x00000102
    DIGCF_PRESENT = 0x00000002
    DIGCF_ALLCLASSES = 0x00000004
    DIGCF_DEVICEINTERFACE = 0x00000010
    SPDRP_DEVICEDESC = 0x00000000
    SPDRP_HARDWAREID = 0x00000001
    SPDRP_SERVICE = 0x00000004
    DICS_FLAG_GLOBAL = 0x00000001
    DIREG_DEV = 0x00000001
    KEY_READ = 0x20019

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wt.DWORD),
            ("Data2", wt.WORD),
            ("Data3", wt.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

        @classmethod
        def from_string(cls, text: str) -> "GUID":
            u = uuid.UUID(text)
            g = cls()
            ctypes.memmove(ctypes.byref(g), u.bytes_le, 16)
            return g

    class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.DWORD),
            ("InterfaceClassGuid", GUID),
            ("Flags", wt.DWORD),
            ("Reserved", ctypes.c_size_t),
        ]

    class SP_DEVINFO_DATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wt.DWORD),
            ("ClassGuid", GUID),
            ("DevInst", wt.DWORD),
            ("Reserved", ctypes.c_size_t),
        ]

    class HIDD_ATTRIBUTES(ctypes.Structure):
        _fields_ = [
            ("Size", wt.ULONG),
            ("VendorID", wt.USHORT),
            ("ProductID", wt.USHORT),
            ("VersionNumber", wt.USHORT),
        ]

    class OVERLAPPED(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_size_t),
            ("InternalHigh", ctypes.c_size_t),
            ("Offset", wt.DWORD),
            ("OffsetHigh", wt.DWORD),
            ("hEvent", wt.HANDLE),
        ]

    class WINUSB_SETUP_PACKET(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("RequestType", ctypes.c_ubyte),
            ("Request", ctypes.c_ubyte),
            ("Value", wt.USHORT),
            ("Index", wt.USHORT),
            ("Length", wt.USHORT),
        ]

    # GUID 常量
    GUID_DEVINTERFACE_USB_DEVICE = GUID.from_string("A5DCBF10-6530-11D2-901F-00C04FB951ED")
    # 反汇编 FirmwareUpgrade.exe @ 0x1A8600 实证的原厂 STTub30 接口 GUID
    GUID_DEVINTERFACE_STTUB30 = GUID.from_string("3FE809AB-FB91-4CB5-A643-69670D52366E")
    # libusb-win32 设备接口 GUID
    GUID_DEVINTERFACE_LIBUSB0 = GUID.from_string("EB781AAF-9C70-4523-A5DF-642A87ECA567")

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
    _hid = ctypes.WinDLL("hid", use_last_error=True)
    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    # kernel32 签名声明（避免 64 位 HANDLE 截断）
    _kernel32.CreateFileW.argtypes = [
        wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE
    ]
    _kernel32.CreateFileW.restype = wt.HANDLE
    _kernel32.CloseHandle.argtypes = [wt.HANDLE]
    _kernel32.CloseHandle.restype = wt.BOOL
    _kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
    _kernel32.CreateEventW.restype = wt.HANDLE
    _kernel32.ResetEvent.argtypes = [wt.HANDLE]
    _kernel32.ResetEvent.restype = wt.BOOL
    _kernel32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    _kernel32.WaitForSingleObject.restype = wt.DWORD
    _kernel32.CancelIo.argtypes = [wt.HANDLE]
    _kernel32.CancelIo.restype = wt.BOOL
    _kernel32.WriteFile.argtypes = [
        wt.HANDLE, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.POINTER(OVERLAPPED)
    ]
    _kernel32.WriteFile.restype = wt.BOOL
    _kernel32.ReadFile.argtypes = [
        wt.HANDLE, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.POINTER(OVERLAPPED)
    ]
    _kernel32.ReadFile.restype = wt.BOOL
    _kernel32.GetOverlappedResult.argtypes = [
        wt.HANDLE, ctypes.POINTER(OVERLAPPED), ctypes.POINTER(wt.DWORD), wt.BOOL
    ]
    _kernel32.GetOverlappedResult.restype = wt.BOOL
    _kernel32.DeviceIoControl.argtypes = [
        wt.HANDLE, wt.DWORD, ctypes.c_void_p, wt.DWORD,
        ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.POINTER(OVERLAPPED)
    ]
    _kernel32.DeviceIoControl.restype = wt.BOOL

    # setupapi 签名声明
    _setupapi.SetupDiGetClassDevsW.argtypes = [
        ctypes.POINTER(GUID), wt.LPCWSTR, wt.HWND, wt.DWORD
    ]
    _setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    _setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID), wt.DWORD,
        ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)
    ]
    _setupapi.SetupDiEnumDeviceInterfaces.restype = wt.BOOL
    _setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
        ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.POINTER(SP_DEVINFO_DATA)
    ]
    _setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wt.BOOL
    _setupapi.SetupDiEnumDeviceInfo.argtypes = [
        ctypes.c_void_p, wt.DWORD, ctypes.POINTER(SP_DEVINFO_DATA)
    ]
    _setupapi.SetupDiEnumDeviceInfo.restype = wt.BOOL
    _setupapi.SetupDiGetDeviceRegistryPropertyW.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(SP_DEVINFO_DATA), wt.DWORD,
        ctypes.POINTER(wt.DWORD), ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)
    ]
    _setupapi.SetupDiGetDeviceRegistryPropertyW.restype = wt.BOOL
    _setupapi.SetupDiOpenDevRegKey.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(SP_DEVINFO_DATA), wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD
    ]
    _setupapi.SetupDiOpenDevRegKey.restype = wt.HKEY
    _setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    _setupapi.SetupDiDestroyDeviceInfoList.restype = wt.BOOL

    # advapi32 签名声明
    _advapi32.RegQueryValueExW.argtypes = [
        wt.HKEY, wt.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(wt.DWORD),
        ctypes.c_void_p, ctypes.POINTER(wt.DWORD)
    ]
    _advapi32.RegQueryValueExW.restype = wt.LONG
    _advapi32.RegCloseKey.argtypes = [wt.HKEY]
    _advapi32.RegCloseKey.restype = wt.LONG

    # hid.dll 签名声明
    _hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
    _hid.HidD_GetHidGuid.restype = None
    _hid.HidD_GetAttributes.argtypes = [wt.HANDLE, ctypes.POINTER(HIDD_ATTRIBUTES)]
    _hid.HidD_GetAttributes.restype = wt.BOOLEAN
    _hid.HidD_GetProductString.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.ULONG]
    _hid.HidD_GetProductString.restype = wt.BOOLEAN
    _hid.HidD_GetManufacturerString.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.ULONG]
    _hid.HidD_GetManufacturerString.restype = wt.BOOLEAN
    _hid.HidD_GetSerialNumberString.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.ULONG]
    _hid.HidD_GetSerialNumberString.restype = wt.BOOLEAN

    def _read_win_hid_metadata(handle: Any) -> tuple[str, str, str, int]:
        """读取 Windows HID 设备的 Product / Manufacturer / SerialNumber 与 VersionNumber。"""
        prod, mfg, serial, ver = "", "", "", 0
        try:
            attr = HIDD_ATTRIBUTES()
            attr.Size = ctypes.sizeof(HIDD_ATTRIBUTES)
            if _hid.HidD_GetAttributes(handle, ctypes.byref(attr)):
                ver = int(attr.VersionNumber)
        except Exception:
            pass
        buf = ctypes.create_unicode_buffer(256)
        try:
            if _hid.HidD_GetProductString(handle, buf, ctypes.sizeof(buf)):
                prod = buf.value.strip()
        except Exception:
            pass
        try:
            buf.value = ""
            if _hid.HidD_GetManufacturerString(handle, buf, ctypes.sizeof(buf)):
                mfg = buf.value.strip()
        except Exception:
            pass
        try:
            buf.value = ""
            if _hid.HidD_GetSerialNumberString(handle, buf, ctypes.sizeof(buf)):
                serial = buf.value.strip()
        except Exception:
            pass
        return prod, mfg, serial, ver

    # winusb.dll 懒加载（Windows 8/10/11 原生内置）
    _winusb_dll: Any = None

    def _get_winusb() -> Any:
        global _winusb_dll
        if _winusb_dll is None:
            dll = ctypes.WinDLL("winusb", use_last_error=True)
            dll.WinUsb_Initialize.argtypes = [wt.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
            dll.WinUsb_Initialize.restype = wt.BOOL
            dll.WinUsb_Free.argtypes = [ctypes.c_void_p]
            dll.WinUsb_Free.restype = wt.BOOL
            dll.WinUsb_ControlTransfer.argtypes = [
                ctypes.c_void_p, WINUSB_SETUP_PACKET, ctypes.c_void_p,
                wt.ULONG, ctypes.POINTER(wt.ULONG), ctypes.POINTER(OVERLAPPED)
            ]
            dll.WinUsb_ControlTransfer.restype = wt.BOOL
            dll.WinUsb_SetPipePolicy.argtypes = [
                ctypes.c_void_p, ctypes.c_ubyte, wt.ULONG, wt.ULONG, ctypes.c_void_p
            ]
            dll.WinUsb_SetPipePolicy.restype = wt.BOOL
            _winusb_dll = dll
        return _winusb_dll

    def _enum_interface_paths(class_guid: GUID) -> list[tuple[str, str, str]]:
        """枚举指定设备接口 GUID 下的全部现存设备路径，返回 [(path, service, desc), ...]。"""
        hinfo = _setupapi.SetupDiGetClassDevsW(
            ctypes.byref(class_guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE
        )
        if not hinfo or hinfo == INVALID_HANDLE_VALUE:
            return []
        results: list[tuple[str, str, str]] = []
        try:
            idx = 0
            detail_cb = 8 if _IS_64BIT else 6
            while True:
                if_data = SP_DEVICE_INTERFACE_DATA()
                if_data.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
                if not _setupapi.SetupDiEnumDeviceInterfaces(
                    hinfo, None, ctypes.byref(class_guid), idx, ctypes.byref(if_data)
                ):
                    break
                idx += 1

                req_size = wt.DWORD(0)
                _setupapi.SetupDiGetDeviceInterfaceDetailW(
                    hinfo, ctypes.byref(if_data), None, 0, ctypes.byref(req_size), None
                )
                if req_size.value < detail_cb + 2:
                    continue
                buf = ctypes.create_string_buffer(req_size.value)
                struct.pack_into("<I", buf, 0, detail_cb)
                dev_data = SP_DEVINFO_DATA()
                dev_data.cbSize = ctypes.sizeof(SP_DEVINFO_DATA)
                if not _setupapi.SetupDiGetDeviceInterfaceDetailW(
                    hinfo, ctypes.byref(if_data), buf, req_size.value, None, ctypes.byref(dev_data)
                ):
                    continue
                path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
                service = _get_dev_reg_str(hinfo, dev_data, SPDRP_SERVICE)
                desc = _get_dev_reg_str(hinfo, dev_data, SPDRP_DEVICEDESC)
                results.append((path, service, desc))
        finally:
            _setupapi.SetupDiDestroyDeviceInfoList(hinfo)
        return results

    def _get_dev_reg_str(hinfo: Any, dev_data: SP_DEVINFO_DATA, prop: int) -> str:
        buf = ctypes.create_unicode_buffer(512)
        req = wt.DWORD(0)
        ok = _setupapi.SetupDiGetDeviceRegistryPropertyW(
            hinfo, ctypes.byref(dev_data), prop, None, buf, ctypes.sizeof(buf), ctypes.byref(req)
        )
        return buf.value if ok else ""

    def _get_dev_reg_multi_str(hinfo: Any, dev_data: SP_DEVINFO_DATA, prop: int) -> list[str]:
        buf = ctypes.create_unicode_buffer(1024)
        req = wt.DWORD(0)
        ok = _setupapi.SetupDiGetDeviceRegistryPropertyW(
            hinfo, ctypes.byref(dev_data), prop, None, buf, ctypes.sizeof(buf), ctypes.byref(req)
        )
        if not ok:
            return []
        raw = ctypes.wstring_at(buf, req.value // 2)
        return [s for s in raw.split("\x00") if s]

    def _get_winusb_interface_guids(hinfo: Any, dev_data: SP_DEVINFO_DATA) -> list[str]:
        """读取设备注册表键里的 DeviceInterfaceGUIDs / DeviceInterfaceGUID（适配 Zadig WinUSB）。"""
        hkey = _setupapi.SetupDiOpenDevRegKey(
            hinfo, ctypes.byref(dev_data), DICS_FLAG_GLOBAL, 0, DIREG_DEV, KEY_READ
        )
        if not hkey or hkey == INVALID_HANDLE_VALUE:
            return []
        guids: list[str] = []
        try:
            for val_name in ("DeviceInterfaceGUIDs", "DeviceInterfaceGUID"):
                buf = ctypes.create_unicode_buffer(512)
                cb = wt.DWORD(ctypes.sizeof(buf))
                vtype = wt.DWORD(0)
                rc = _advapi32.RegQueryValueExW(
                    hkey, val_name, None, ctypes.byref(vtype), buf, ctypes.byref(cb)
                )
                if rc == 0 and cb.value >= 2:
                    raw = ctypes.wstring_at(buf, cb.value // 2)
                    for item in raw.split("\x00"):
                        item = item.strip()
                        if item.startswith("{") and item.endswith("}"):
                            guids.append(item)
        finally:
            _advapi32.RegCloseKey(hkey)
        return guids

    def _parse_vid_pid(text: str) -> tuple[int, int] | None:
        m = re.search(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})", text, re.IGNORECASE)
        if not m:
            return None
        return int(m.group(1), 16), int(m.group(2), 16)

    class WinHidTransport(HidTransport):
        """Windows 原生免驱 HID 传输实现（基于 Overlapped I/O，精确支持读写超时）。"""

        def __init__(self, path: str):
            self.path = path
            h = _kernel32.CreateFileW(
                path,
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                FILE_FLAG_OVERLAPPED,
                None,
            )
            if not h or h == INVALID_HANDLE_VALUE:
                err = ctypes.get_last_error()
                raise TransportError(f"无法打开 G3 HID 设备 ({path}), Win32 错误码 {err}")
            self._handle = h
            self._ev_read = _kernel32.CreateEventW(None, True, False, None)
            self._ev_write = _kernel32.CreateEventW(None, True, False, None)

        def write_report(self, data: bytes) -> int:
            if not self._handle:
                raise TransportError("HID 句柄已关闭")
            _kernel32.ResetEvent(self._ev_write)
            ov = OVERLAPPED()
            ov.hEvent = self._ev_write
            buf = ctypes.create_string_buffer(data, len(data))
            written = wt.DWORD(0)
            ok = _kernel32.WriteFile(
                self._handle, buf, len(data), ctypes.byref(written), ctypes.byref(ov)
            )
            if not ok:
                err = ctypes.get_last_error()
                if err != ERROR_IO_PENDING:
                    raise TransportError(f"HID 写入失败，Win32 错误码 {err}")
                wres = _kernel32.WaitForSingleObject(self._ev_write, 3000)
                if wres != WAIT_OBJECT_0:
                    _kernel32.CancelIo(self._handle)
                    # 取消也是异步的，等系统释放 OVERLAPPED 与缓冲区再返回。
                    _kernel32.GetOverlappedResult(self._handle, ctypes.byref(ov), ctypes.byref(written), True)
                    raise TransportError("HID 写入超时" if wres == WAIT_TIMEOUT else f"HID 写入等待异常: {wres}")
                if not _kernel32.GetOverlappedResult(
                    self._handle, ctypes.byref(ov), ctypes.byref(written), False
                ):
                    err = ctypes.get_last_error()
                    raise TransportError(f"HID 写入完成查询失败，Win32 错误码 {err}")
            return int(written.value)

        def read_report(self, timeout_ms: int = 1000) -> bytes:
            if not self._handle:
                raise TransportError("HID 句柄已关闭")
            _kernel32.ResetEvent(self._ev_read)
            ov = OVERLAPPED()
            ov.hEvent = self._ev_read
            buf = ctypes.create_string_buffer(65)
            nread = wt.DWORD(0)
            ok = _kernel32.ReadFile(
                self._handle, buf, 65, ctypes.byref(nread), ctypes.byref(ov)
            )
            if not ok:
                err = ctypes.get_last_error()
                if err != ERROR_IO_PENDING:
                    raise TransportError(f"HID 读取失败，Win32 错误码 {err}")
                wres = _kernel32.WaitForSingleObject(self._ev_read, max(1, int(timeout_ms)))
                if wres == WAIT_TIMEOUT:
                    _kernel32.CancelIo(self._handle)
                    ok2 = _kernel32.GetOverlappedResult(
                        self._handle, ctypes.byref(ov), ctypes.byref(nread), True
                    )
                    if ok2 and nread.value > 0:
                        return buf.raw[: nread.value]
                    return b""
                if wres != WAIT_OBJECT_0:
                    _kernel32.CancelIo(self._handle)
                    _kernel32.GetOverlappedResult(self._handle, ctypes.byref(ov), ctypes.byref(nread), True)
                    raise TransportError(f"HID 等待事件异常: {wres}")
                if not _kernel32.GetOverlappedResult(
                    self._handle, ctypes.byref(ov), ctypes.byref(nread), False
                ):
                    err = ctypes.get_last_error()
                    raise TransportError(f"HID 读取完成查询失败，Win32 错误码 {err}")
            return buf.raw[: nread.value]

        def close(self) -> None:
            for attr in ("_ev_read", "_ev_write", "_handle"):
                h = getattr(self, attr, None)
                if h and h != INVALID_HANDLE_VALUE:
                    _kernel32.CloseHandle(h)
                setattr(self, attr, None)

    class WinUsbControlTransport(DfuControlTransport):
        """Windows 原生 WinUSB (winusb.dll) Control Transfer 实现，兼容 Zadig WinUSB 驱动。"""

        def __init__(self, path: str):
            self.path = path
            self._winusb = _get_winusb()
            h = _kernel32.CreateFileW(
                path,
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                FILE_FLAG_OVERLAPPED,
                None,
            )
            if not h or h == INVALID_HANDLE_VALUE:
                err = ctypes.get_last_error()
                raise TransportError(f"无法打开 WinUSB 设备 ({path}), Win32 错误码 {err}")
            self._file = h
            self._iface = ctypes.c_void_p(0)
            if not self._winusb.WinUsb_Initialize(h, ctypes.byref(self._iface)):
                err = ctypes.get_last_error()
                _kernel32.CloseHandle(h)
                self._file = None
                raise TransportError(f"WinUsb_Initialize 失败，Win32 错误码 {err}")
            self._timeout_ms = -1
            self._set_timeout(5000)

        def _set_timeout(self, timeout_ms: int) -> None:
            t = max(200, int(timeout_ms))
            if t == self._timeout_ms:
                return
            val = wt.ULONG(t)
            # PIPE_TRANSFER_TIMEOUT = 0x03 on default control pipe 0x00
            if self._winusb.WinUsb_SetPipePolicy(self._iface, 0x00, 0x03, ctypes.sizeof(val), ctypes.byref(val)):
                self._timeout_ms = t

        def control_out(
            self,
            bm_request_type: int,
            b_request: int,
            w_value: int,
            w_index: int,
            data: bytes = b"",
            *,
            timeout_ms: int = 5000,
        ) -> int:
            self._set_timeout(timeout_ms)
            pkt = WINUSB_SETUP_PACKET(
                bm_request_type & 0xFF, b_request & 0xFF, w_value & 0xFFFF, w_index & 0xFFFF, len(data)
            )
            buf = ctypes.create_string_buffer(data, len(data)) if data else None
            xfer = wt.ULONG(0)
            ok = self._winusb.WinUsb_ControlTransfer(
                self._iface, pkt, buf, len(data), ctypes.byref(xfer), None
            )
            if not ok:
                err = ctypes.get_last_error()
                raise TransportError(f"WinUSB Control OUT 失败（req=0x{b_request:02X}, err={err}）")
            return int(xfer.value)

        def control_in(
            self,
            bm_request_type: int,
            b_request: int,
            w_value: int,
            w_index: int,
            length: int,
            *,
            timeout_ms: int = 5000,
        ) -> bytes:
            self._set_timeout(timeout_ms)
            pkt = WINUSB_SETUP_PACKET(
                bm_request_type & 0xFF, b_request & 0xFF, w_value & 0xFFFF, w_index & 0xFFFF, length
            )
            buf = ctypes.create_string_buffer(max(1, length))
            xfer = wt.ULONG(0)
            ok = self._winusb.WinUsb_ControlTransfer(
                self._iface, pkt, buf, length, ctypes.byref(xfer), None
            )
            if not ok:
                err = ctypes.get_last_error()
                raise TransportError(f"WinUSB Control IN 失败（req=0x{b_request:02X}, err={err}）")
            return buf.raw[: xfer.value]

        def close(self) -> None:
            if getattr(self, "_iface", None):
                self._winusb.WinUsb_Free(self._iface)
                self._iface = None
            if getattr(self, "_file", None):
                _kernel32.CloseHandle(self._file)
                self._file = None

    class WinStTub30Transport(DfuControlTransport):
        """原生对接神牛原厂 G2 `STTub30.sys` 驱动（无需闭源 STDFU.dll）。

        IOCTL 控制码与 20 字节 `CNTRPIPE_RQ` 结构均与 ST 官方 `STTubeDevice/IoCode.h`、
        `STDevice.cpp` 及 `STDFU.cpp` 逐字节核对：
        - 0x00222004: PU_GET_CONFIG_DESCRIPTOR (输入 1B config_idx)
        - 0x00222008: PU_GET_DEVICE_DESCRIPTOR (输入空，输出 18B)
        - 0x0022200C: PU_GET_STRING_DESCRIPTOR (输入 3B [idx, lang])
        - 0x00222010: PU_CONFIG / SELECT_INTERFACE (输入 3B [cfg, iface, alt])
        - 0x00222014: PU_VENDOR_REQUEST / CONTROL_PIPE_REQUEST (输入 20B CNTRPIPE_RQ + OUT data)
        - 0x0022201C: PU_SET_TIMEOUT (输入 4B ULONG ms，防止擦除/卡死时驱动永久挂起)
        """

        IOCTL_GET_CONFIG_DESC = 0x00222004
        IOCTL_GET_DEVICE_DESC = 0x00222008
        IOCTL_GET_STRING_DESC = 0x0022200C
        IOCTL_SELECT_INTERFACE = 0x00222010
        IOCTL_CONTROL_PIPE_RQ = 0x00222014
        IOCTL_SET_TIMEOUT = 0x0022201C
        # 保留向后兼容别名（旧常量 0x222030 实为 PU_NB_FRAMES_BUFFER，已修正指向 PU_GET_CONFIG_DESCRIPTOR）
        IOCTL_GET_DESCRIPTOR = IOCTL_GET_CONFIG_DESC

        # URB_FUNCTION 映射（对照 STDFU.dll: Class Interface = 0x001B）
        URB_FUNC_CLASS_DEVICE = 0x001A
        URB_FUNC_CLASS_INTERFACE = 0x001B
        URB_FUNC_CLASS_ENDPOINT = 0x001C
        URB_FUNC_VENDOR_DEVICE = 0x0017
        URB_FUNC_VENDOR_INTERFACE = 0x0018

        def __init__(self, path: str):
            self.path = path
            self._overlapped = True
            h = _kernel32.CreateFileW(
                path,
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                FILE_FLAG_OVERLAPPED,
                None,
            )
            if not h or h == INVALID_HANDLE_VALUE:
                # 极少数旧版 STTub30 环境退回同步句柄（配合 PU_SET_TIMEOUT 驱动层超时）
                self._overlapped = False
                h = _kernel32.CreateFileW(
                    path,
                    GENERIC_READ | GENERIC_WRITE,
                    FILE_SHARE_READ | FILE_SHARE_WRITE,
                    None,
                    OPEN_EXISTING,
                    0,
                    None,
                )
            if not h or h == INVALID_HANDLE_VALUE:
                err = ctypes.get_last_error()
                raise TransportError(f"无法打开 STTub30 设备 ({path}), Win32 错误码 {err}")
            self._handle = h
            self._ev = _kernel32.CreateEventW(None, True, False, None) if self._overlapped else None
            self._driver_timeout_ms = -1
            self._set_driver_timeout(5000)
            # 选择 Configuration 0 / Interface 0 / AltSetting 0（Internal Flash）
            self._select_interface(0, 0, 0)

        def _ioctl(
            self,
            code: int,
            in_bytes: bytes | None,
            out_len: int,
            *,
            timeout_ms: int = 5000,
            op_desc: str = "IOCTL",
        ) -> tuple[bool, bytes, int]:
            in_buf = ctypes.create_string_buffer(in_bytes, len(in_bytes)) if in_bytes else None
            in_len = len(in_bytes) if in_bytes else 0
            out_buf = ctypes.create_string_buffer(max(1, out_len)) if out_len > 0 else None
            ret = wt.DWORD(0)

            if not self._overlapped or not self._ev:
                ok = _kernel32.DeviceIoControl(
                    self._handle, code, in_buf, in_len, out_buf, out_len, ctypes.byref(ret), None
                )
                if not ok:
                    return False, b"", int(ctypes.get_last_error())
                return True, (out_buf.raw[: ret.value] if out_buf is not None else b""), 0

            _kernel32.ResetEvent(self._ev)
            ov = OVERLAPPED()
            ov.hEvent = self._ev
            ok = _kernel32.DeviceIoControl(
                self._handle, code, in_buf, in_len, out_buf, out_len, ctypes.byref(ret), ctypes.byref(ov)
            )
            if not ok:
                err = int(ctypes.get_last_error())
                if err != ERROR_IO_PENDING:
                    return False, b"", err
                wait_ms = max(200, int(timeout_ms))
                wres = _kernel32.WaitForSingleObject(self._ev, wait_ms)
                if wres == WAIT_TIMEOUT:
                    _kernel32.CancelIo(self._handle)
                    # 短暂等待驱动回收被取消的 IRP
                    _kernel32.WaitForSingleObject(self._ev, 250)
                    raise TransportError(
                        f"STTub30 {op_desc} 超时（{wait_ms}ms 内设备无响应；请检查是否已拆下电池并关机、"
                        f"使用 USB-A 转 Type-C 数据线直插后置 USB 2.0 口，或用 Zadig 将 DFU 驱动切至 WinUSB）"
                    )
                if wres != WAIT_OBJECT_0:
                    _kernel32.CancelIo(self._handle)
                    return False, b"", int(wres)
                if not _kernel32.GetOverlappedResult(self._handle, ctypes.byref(ov), ctypes.byref(ret), False):
                    return False, b"", int(ctypes.get_last_error())
            return True, (out_buf.raw[: ret.value] if out_buf is not None else b""), 0

        def _set_driver_timeout(self, timeout_ms: int) -> None:
            t = max(500, int(timeout_ms))
            if t == self._driver_timeout_ms:
                return
            try:
                ok, _data, _err = self._ioctl(
                    self.IOCTL_SET_TIMEOUT,
                    struct.pack("<I", t),
                    0,
                    timeout_ms=1000,
                    op_desc="PU_SET_TIMEOUT",
                )
                if ok:
                    self._driver_timeout_ms = t
            except TransportError:
                pass

        def _select_interface(self, cfg_idx: int, iface_idx: int, alt_idx: int) -> None:
            try:
                self._ioctl(
                    self.IOCTL_SELECT_INTERFACE,
                    bytes([cfg_idx & 0xFF, iface_idx & 0xFF, alt_idx & 0xFF]),
                    0,
                    timeout_ms=2000,
                    op_desc="PU_CONFIG",
                )
            except TransportError:
                pass

        @classmethod
        def _urb_function_from_bmreq(cls, bm_request_type: int) -> int:
            req_type = (bm_request_type >> 5) & 0x03
            recipient = bm_request_type & 0x1F
            if req_type == 1:  # Class
                return {
                    0: cls.URB_FUNC_CLASS_DEVICE,
                    1: cls.URB_FUNC_CLASS_INTERFACE,
                    2: cls.URB_FUNC_CLASS_ENDPOINT,
                }.get(recipient, cls.URB_FUNC_CLASS_INTERFACE)
            if req_type == 2:  # Vendor
                return {
                    0: cls.URB_FUNC_VENDOR_DEVICE,
                    1: cls.URB_FUNC_VENDOR_INTERFACE,
                }.get(recipient, cls.URB_FUNC_VENDOR_INTERFACE)
            return cls.URB_FUNC_CLASS_INTERFACE

        def _pack_cntrpipe_rq(
            self,
            bm_request_type: int,
            direction: int,
            b_request: int,
            w_value: int,
            w_index: int,
            length: int,
        ) -> bytes:
            # 20 字节 CNTRPIPE_RQ（与 ST 官方 STDevice.cpp & STDFU.dll 逐字段核对）
            w_func = self._urb_function_from_bmreq(bm_request_type)
            return struct.pack(
                "<HHIBBHHHI",
                w_func,
                0,
                direction,
                b_request & 0xFF,
                0,
                w_value & 0xFFFF,
                w_index & 0xFFFF,
                0,
                length & 0xFFFFFFFF,
            )

        def control_out(
            self,
            bm_request_type: int,
            b_request: int,
            w_value: int,
            w_index: int,
            data: bytes = b"",
            *,
            timeout_ms: int = 5000,
        ) -> int:
            self._set_driver_timeout(timeout_ms)
            hdr = self._pack_cntrpipe_rq(bm_request_type, 0, b_request, w_value, w_index, len(data))
            payload = hdr + data
            ok, _out, err = self._ioctl(
                self.IOCTL_CONTROL_PIPE_RQ,
                payload,
                0,
                timeout_ms=timeout_ms,
                op_desc=f"Control OUT (req=0x{b_request:02X})",
            )
            if not ok:
                raise TransportError(f"STTub30 Control OUT 失败（req=0x{b_request:02X}, err={err}）")
            return len(data)

        def control_in(
            self,
            bm_request_type: int,
            b_request: int,
            w_value: int,
            w_index: int,
            length: int,
            *,
            timeout_ms: int = 5000,
        ) -> bytes:
            # 拦截标准 GET_DESCRIPTOR 走 STTub30 专用 IOCTL（与 STDevice.cpp 一致）
            if bm_request_type == 0x80 and b_request == 0x06:
                desc_type = (w_value >> 8) & 0xFF
                desc_idx = w_value & 0xFF
                if desc_type == 0x03:
                    return b""  # 改由 get_string_descriptor 处理
                if desc_type == 0x01:
                    ok, raw, err = self._ioctl(
                        self.IOCTL_GET_DEVICE_DESC,
                        None,
                        max(18, length),
                        timeout_ms=timeout_ms,
                        op_desc="PU_GET_DEVICE_DESCRIPTOR",
                    )
                    if not ok:
                        raise TransportError(f"STTub30 GET_DEVICE_DESCRIPTOR 失败 (err={err})")
                    return raw[:length]
                if desc_type == 0x02:
                    # STDevice.cpp: PU_GET_CONFIG_DESCRIPTOR (0x222004), 输入 1 字节 config_idx
                    ok, raw, err = self._ioctl(
                        self.IOCTL_GET_CONFIG_DESC,
                        bytes([desc_idx & 0xFF]),
                        max(512, length),
                        timeout_ms=timeout_ms,
                        op_desc="PU_GET_CONFIG_DESCRIPTOR",
                    )
                    if not ok:
                        raise TransportError(f"STTub30 GET_CONFIG_DESCRIPTOR 失败 (err={err})")
                    return raw[:length]

            self._set_driver_timeout(timeout_ms)
            hdr = self._pack_cntrpipe_rq(bm_request_type, 1, b_request, w_value, w_index, length)
            ok, raw, err = self._ioctl(
                self.IOCTL_CONTROL_PIPE_RQ,
                hdr,
                max(1, length),
                timeout_ms=timeout_ms,
                op_desc=f"Control IN (req=0x{b_request:02X})",
            )
            if not ok:
                raise TransportError(f"STTub30 Control IN 失败（req=0x{b_request:02X}, err={err}）")
            return raw

        def get_string_descriptor(self, index: int, lang_id: int = 0x0409) -> str:
            # ST 官方 STDevice.cpp 发送 [idx, 0x04, 0x09] (>BH)，部分新版封装发送 [idx, 0x09, 0x04] (<BH)；
            # 双字节序依次尝试，确保各版 STTub30 驱动均可准确读出 @Internal Flash 分区表。
            for fmt in (">BH", "<BH"):
                try:
                    ok, raw, _err = self._ioctl(
                        self.IOCTL_GET_STRING_DESC,
                        struct.pack(fmt, index & 0xFF, lang_id),
                        512,
                        timeout_ms=2000,
                        op_desc=f"PU_GET_STRING_DESCRIPTOR({index})",
                    )
                except TransportError:
                    continue
                if not ok or len(raw) <= 2:
                    continue
                if raw[1] == 0x03:
                    text = raw[2 : min(len(raw), raw[0])].decode("utf-16-le", errors="ignore").rstrip("\x00")
                else:
                    text = raw.decode("utf-16-le", errors="ignore").rstrip("\x00")
                if text:
                    return text
            return ""

        def close(self) -> None:
            if getattr(self, "_ev", None):
                _kernel32.CloseHandle(self._ev)
                self._ev = None
            if getattr(self, "_handle", None):
                _kernel32.CloseHandle(self._handle)
                self._handle = None

    class WinLibusb0Transport(DfuControlTransport):
        """原生对接神牛原厂 G1 `libusb0.sys` 驱动（纯 IOCTL，无需捆绑 libusb0.dll）。

        IOCTL 与 24 字节 `libusb_request` 结构由反汇编原厂 `libusb0.dll` (x64 @ 0x404A3C) 实证：
        - 0x00222004: SET_CONFIGURATION
        - 0x00222018: CLAIM_INTERFACE
        - 0x0022201C: RELEASE_INTERFACE
        - 0x00222030: VENDOR/CLASS WRITE (OUT)
        - 0x00222034: VENDOR/CLASS READ  (IN)
        - 0x00222020: GET_DESCRIPTOR
        """

        IOCTL_SET_CONFIG = 0x00222004
        IOCTL_CLAIM_INTERFACE = 0x00222018
        IOCTL_RELEASE_INTERFACE = 0x0022201C
        IOCTL_GET_DESCRIPTOR = 0x00222020
        IOCTL_VENDOR_WRITE = 0x00222030
        IOCTL_VENDOR_READ = 0x00222034

        def __init__(self, path: str, *, interface: int = 0):
            self.path = path
            self.interface = interface
            h = _kernel32.CreateFileW(
                path,
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                None,
                OPEN_EXISTING,
                0,
                None,
            )
            if not h or h == INVALID_HANDLE_VALUE:
                err = ctypes.get_last_error()
                raise TransportError(f"无法打开 libusb0 设备 ({path}), Win32 错误码 {err}")
            self._handle = h
            self._claimed = False
            # SetConfiguration(1) + ClaimInterface(0)
            self._simple_ioctl(self.IOCTL_SET_CONFIG, struct.pack("<II", 5000, 1) + b"\x00" * 16)
            if self._simple_ioctl(
                self.IOCTL_CLAIM_INTERFACE, struct.pack("<II", 5000, interface) + b"\x00" * 16
            ):
                self._claimed = True

        def _simple_ioctl(self, code: int, req24: bytes) -> bool:
            in_buf = ctypes.create_string_buffer(req24, len(req24))
            ret = wt.DWORD(0)
            return bool(
                _kernel32.DeviceIoControl(
                    self._handle, code, in_buf, len(req24), None, 0, ctypes.byref(ret), None
                )
            )

        def control_out(
            self,
            bm_request_type: int,
            b_request: int,
            w_value: int,
            w_index: int,
            data: bytes = b"",
            *,
            timeout_ms: int = 5000,
        ) -> int:
            req_type = (bm_request_type >> 5) & 0x03
            recipient = bm_request_type & 0x1F
            hdr = struct.pack(
                "<IIIIII",
                timeout_ms,
                req_type,
                recipient,
                b_request & 0xFF,
                w_value & 0xFFFF,
                w_index & 0xFFFF,
            )
            payload = hdr + data
            in_buf = ctypes.create_string_buffer(payload, len(payload))
            ret = wt.DWORD(0)
            ok = _kernel32.DeviceIoControl(
                self._handle,
                self.IOCTL_VENDOR_WRITE,
                in_buf,
                len(payload),
                None,
                0,
                ctypes.byref(ret),
                None,
            )
            if not ok:
                err = ctypes.get_last_error()
                raise TransportError(f"libusb0 Control OUT 失败（req=0x{b_request:02X}, err={err}）")
            return len(data)

        def control_in(
            self,
            bm_request_type: int,
            b_request: int,
            w_value: int,
            w_index: int,
            length: int,
            *,
            timeout_ms: int = 5000,
        ) -> bytes:
            req_type = (bm_request_type >> 5) & 0x03
            recipient = bm_request_type & 0x1F
            hdr = struct.pack(
                "<IIIIII",
                timeout_ms,
                req_type,
                recipient,
                b_request & 0xFF,
                w_value & 0xFFFF,
                w_index & 0xFFFF,
            )
            in_buf = ctypes.create_string_buffer(hdr, len(hdr))
            out_buf = ctypes.create_string_buffer(max(1, length))
            ret = wt.DWORD(0)
            ok = _kernel32.DeviceIoControl(
                self._handle,
                self.IOCTL_VENDOR_READ,
                in_buf,
                len(hdr),
                out_buf,
                length,
                ctypes.byref(ret),
                None,
            )
            if not ok:
                err = ctypes.get_last_error()
                raise TransportError(f"libusb0 Control IN 失败（req=0x{b_request:02X}, err={err}）")
            return out_buf.raw[: ret.value]

        def close(self) -> None:
            if getattr(self, "_handle", None):
                if getattr(self, "_claimed", False):
                    self._simple_ioctl(
                        self.IOCTL_RELEASE_INTERFACE,
                        struct.pack("<II", 2000, self.interface) + b"\x00" * 16,
                    )
                    self._claimed = False
                _kernel32.CloseHandle(self._handle)
                self._handle = None

    def _find_libusb0_symbolic_path(vid: int, pid: int) -> str | None:
        """扫描原厂 libusb0-0001..0064 符号链接，返回匹配 VID/PID 的设备路径。"""
        for i in range(1, 65):
            path = f"\\\\.\\libusb0-{i:04d}"
            h = _kernel32.CreateFileW(
                path, GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE, None, OPEN_EXISTING, 0, None
            )
            if not h or h == INVALID_HANDLE_VALUE:
                continue
            try:
                # IOCTL_GET_DESCRIPTOR(Device=1, idx=0, lang=0)
                req = struct.pack("<IIIIII", 1000, 1, 0, 0, 0, 0)
                in_b = ctypes.create_string_buffer(req, 24)
                out_b = ctypes.create_string_buffer(18)
                ret = wt.DWORD(0)
                if _kernel32.DeviceIoControl(
                    h, WinLibusb0Transport.IOCTL_GET_DESCRIPTOR,
                    in_b, 24, out_b, 18, ctypes.byref(ret), None
                ) and ret.value >= 12:
                    d_vid, d_pid = struct.unpack_from("<HH", out_b.raw, 8)
                    if d_vid == vid and d_pid == pid:
                        return path
            finally:
                _kernel32.CloseHandle(h)
        return None


# ---------------------------------------------------------------------------
# 跨平台可选后端（Linux / macOS 或用户已安装 pyusb / hidapi 时自动启用）
# ---------------------------------------------------------------------------


def _get_pyusb_backend() -> Any:
    """为 macOS / Linux / 冻结态应用自动定位 libusb-1.0 动态库，避免 No backend available。"""
    try:
        import usb.backend.libusb1 as libusb1  # type: ignore[import-not-found]
    except ImportError:
        return None
    bundle_root = getattr(sys, "_MEIPASS", None)
    search_dirs: list[str] = []
    if bundle_root:
        search_dirs.append(bundle_root)
    if sys.platform == "darwin":
        search_dirs.extend(["/opt/homebrew/lib", "/usr/local/lib", "/opt/local/lib"])

    def _find_lib(name: str) -> str | None:
        for d in search_dirs:
            for cand in (f"lib{name}.dylib", f"lib{name}.0.dylib", f"lib{name}.so", f"lib{name}.so.0"):
                full = os.path.join(d, cand)
                if os.path.isfile(full):
                    return full
        return None

    be = libusb1.get_backend(find_library=_find_lib)
    return be or libusb1.get_backend()


def _scan_id(protocol: str, vid: int, pid: int, path: str, serial: str) -> str:
    # scan 和 flash 会分别枚举。序号会随其它设备插拔而改变，不能用作刷写目标。
    identity = f"{vid:04X}:{pid:04X}\0{path}\0{serial}".encode("utf-8")
    return f"{protocol.lower()}:{hashlib.sha256(identity).hexdigest()[:20]}"


def _pyusb_path(dev: Any) -> str:
    return f"bus{getattr(dev, 'bus', None)}:addr{getattr(dev, 'address', None)}"


def _pyusb_serial(dev: Any) -> str:
    try:
        return str(dev.serial_number or "").strip()
    except (AttributeError, ValueError, OSError, NotImplementedError):
        return ""


def _select_pyusb_device(devices, path: str, serial: str):
    # VID/PID 只确定引导程序类型。扫描后即使枚举顺序发生变化，也必须使用选中的端点。
    matches = [d for d in devices if not path or _pyusb_path(d) == path]
    if serial:
        matches = [d for d in matches if _pyusb_serial(d) == serial]
    if len(matches) != 1:
        raise TransportError("原 USB 设备已断开、发生变化或无法唯一识别，请重新扫描并选择设备")
    return matches[0]


class PyUsbControlTransport(DfuControlTransport):
    """基于可选第三方 `pyusb` (usb.core) 的跨平台 DFU 控制传输。"""

    def __init__(self, vid: int, pid: int, *, interface: int = 0, path: str = "", serial: str = ""):
        try:
            import usb.core  # type: ignore[import-not-found]
            import usb.util  # type: ignore[import-not-found]
        except ImportError as exc:
            raise TransportError("未安装 pyusb") from exc
        backend = _get_pyusb_backend()
        devices = usb.core.find(find_all=True, idVendor=vid, idProduct=pid, backend=backend)
        dev = _select_pyusb_device(devices, path, serial)
        self._usb_util = usb.util
        self._dev = dev
        self._interface = interface
        self._detached = False
        try:
            if dev.is_kernel_driver_active(interface):
                dev.detach_kernel_driver(interface)
                self._detached = True
        except Exception:
            pass
        try:
            dev.set_configuration()
        except Exception:
            pass
        try:
            usb.util.claim_interface(dev, interface)
        except Exception as exc:
            self._dispose()
            raise TransportError(f"无法独占 DFU 接口，请关闭其他升级程序并检查 USB 权限：{exc}") from exc

    def control_out(
        self, bm_request_type: int, b_request: int, w_value: int, w_index: int,
        data: bytes = b"", *, timeout_ms: int = 5000
    ) -> int:
        try:
            return int(
                self._dev.ctrl_transfer(
                    bm_request_type, b_request, w_value, w_index, data, timeout=timeout_ms
                )
            )
        except Exception as exc:
            raise TransportError(f"pyusb Control OUT 失败: {exc}") from exc

    def control_in(
        self, bm_request_type: int, b_request: int, w_value: int, w_index: int,
        length: int, *, timeout_ms: int = 5000
    ) -> bytes:
        try:
            res = self._dev.ctrl_transfer(
                bm_request_type, b_request, w_value, w_index, length, timeout=timeout_ms
            )
            return bytes(res)
        except Exception as exc:
            raise TransportError(f"pyusb Control IN 失败: {exc}") from exc

    def close(self) -> None:
        if getattr(self, "_dev", None) is not None:
            try:
                self._usb_util.release_interface(self._dev, self._interface)
            except Exception:
                pass
            self._dispose()

    def _dispose(self) -> None:
        dev, self._dev = self._dev, None
        if self._detached:
            try:
                dev.attach_kernel_driver(self._interface)
            except (OSError, NotImplementedError):
                pass  # 复位后设备可能已经断开
        try:
            self._usb_util.dispose_resources(dev)
        except OSError:
            pass


class HidApiTransport(HidTransport):
    """基于可选 `hidapi` (`hid`) 的跨平台 HID 传输（兼容 cython-hidapi 与 pyhidapi）。"""

    def __init__(self, path: bytes | str):
        try:
            import hid  # type: ignore[import-not-found]
        except ImportError as exc:
            raise TransportError("未安装 hidapi") from exc
        raw_path = path.encode("utf-8") if isinstance(path, str) else path
        if hasattr(hid, "device"):
            dev = hid.device()
            dev.open_path(raw_path)
            self._api_style = "cython"
            self._dev = dev
        elif hasattr(hid, "Device"):
            self._api_style = "pyhidapi"
            self._dev = hid.Device(path=raw_path)
        else:
            raise TransportError("未知 hid 库接口，请安装 cython-hidapi (`pip install hidapi`)")

    def write_report(self, data: bytes) -> int:
        n = self._dev.write(data)
        if n < 0:
            raise TransportError("hidapi 写入失败")
        return int(n)

    def read_report(self, timeout_ms: int = 1000) -> bytes:
        if self._api_style == "pyhidapi":
            res = self._dev.read(65, timeout=timeout_ms)
        else:
            res = self._dev.read(65, timeout_ms)
        return bytes(res) if res else b""

    def close(self) -> None:
        if getattr(self, "_dev", None) is not None:
            try:
                self._dev.close()
            except Exception:
                pass
            self._dev = None


# ---------------------------------------------------------------------------
# 统一设备扫描与传输打开工厂
# ---------------------------------------------------------------------------


# G3 已探测设备路径缓存（避免 2s 自动热插拔轮询反复向同一已连接设备发 A0 探针）
# key = path.lower(), val = (ts_monotonic, g3_v2, g3_dev_id, prod_str, mfg_str, serial_str, bcd_ver, driver_status, driver_msg)
# 关键防变砖规则：
# - 正向命中 (g3_v2=True 且型号有效) 在设备拔出或 force_probe 前持续有效；
# - 负向未命中 (g3_v2=False) 仅短时缓存 2.5 秒，避免刚插入的 V2.0 设备因枚举延迟被永久错判为 Legacy！
_G3_PROBE_CACHE: dict[str, tuple[float, bool, str, str, str, str, int, str, str]] = {}
_G3_NEG_CACHE_TTL = 2.5

# G2 DfuSe Flash 分区表缓存（避免 2s 静默轮询反复打开 STTub30/WinUSB 句柄干扰 Bootloader）
# key = path.lower(), val = (flash_layout, product_string, serial_number)
_G2_META_CACHE: dict[str, tuple[str, str, str]] = {}


def clear_probe_caches() -> None:
    """清空 G3/G2 设备探测缓存（在强刷前或测试隔离时调用）。"""
    _G3_PROBE_CACHE.clear()
    _G2_META_CACHE.clear()


def _scan_windows_devices(*, probe_g3: bool = True, force_probe: bool = False) -> list[DeviceInfo]:
    """Windows 原生全协议设备扫描（同步覆盖 G1 / G2 / G3，并汇报驱动状态）。"""
    devices: list[DeviceInfo] = []
    seen_paths: set[str] = set()

    # 1. 扫描 G3 HID (VID=0x0483, PID=0x572B) —— 100% 免驱
    hid_guid = GUID()
    _hid.HidD_GetHidGuid(ctypes.byref(hid_guid))
    g3_raw_hits: list[tuple[str, str, str]] = []
    live_g3_paths: set[str] = set()
    for path, service, desc in _enum_interface_paths(hid_guid):
        vp = _parse_vid_pid(path)
        if vp != (G3_VID, G3_PID):
            continue
        norm_p = path.lower()
        if norm_p in seen_paths:
            continue
        seen_paths.add(norm_p)
        live_g3_paths.add(norm_p)
        g3_raw_hits.append((path, service, desc))

    # 清理已拔出设备的探针缓存，确保拔出重插同一 USB 口时立即重新探测
    for stale in list(_G3_PROBE_CACHE.keys()):
        if stale not in live_g3_paths:
            _G3_PROBE_CACHE.pop(stale, None)

    for path, service, desc in g3_raw_hits:
        norm_p = path.lower()
        g3_v2 = False
        g3_dev_id = ""
        prod_str = ""
        mfg_str = ""
        serial_str = ""
        bcd_ver = 0
        driver_status = "ready"
        driver_msg = "Windows 免驱 HID 就绪"
        if probe_g3:
            cached = None if force_probe else _G3_PROBE_CACHE.get(norm_p)
            if cached is not None:
                c_ts, c_v2, c_id, c_prod, c_mfg, c_ser, c_bcd, c_st, c_msg = cached
                if (c_v2 and c_id) or (time.monotonic() - c_ts) < _G3_NEG_CACHE_TTL:
                    g3_v2, g3_dev_id, prod_str, mfg_str, serial_str, bcd_ver, driver_status, driver_msg = (
                        c_v2, c_id, c_prod, c_mfg, c_ser, c_bcd, c_st, c_msg
                    )
                else:
                    cached = None
            if cached is None:
                try:
                    from flasher.proto_g3 import probe_g3_device
                    with WinHidTransport(path) as tx:
                        prod_str, mfg_str, serial_str, bcd_ver = _read_win_hid_metadata(tx._handle)
                        g3_v2, g3_dev_id = probe_g3_device(tx, timeout_ms=420, retries=2)
                except TransportError as exc:
                    driver_status = "error"
                    driver_msg = f"HID 打开受阻（请关闭官方 G3 等占用软件）: {exc}"
                if driver_status == "ready":
                    _G3_PROBE_CACHE[norm_p] = (
                        time.monotonic(), g3_v2, g3_dev_id, prod_str, mfg_str, serial_str, bcd_ver, driver_status, driver_msg
                    )

        _generic_g3_prods = ("godox", "godox_iap", "hid iap interface", "st", "stm", "stm32", "custom hid", "usb 输入设备")
        label = f"Godox G3 V2.0 ({g3_dev_id})" if (g3_v2 and g3_dev_id) else (
            "Godox G3 V2.0 HID" if g3_v2 else (
                f"Godox G3 HID ({prod_str})" if prod_str and prod_str.lower() not in _generic_g3_prods else "Godox G3 Legacy HID"
            )
        )
        hw_sig = f"v2={int(g3_v2)}:{g3_dev_id or prod_str}:{serial_str}:{bcd_ver:04X}"
        devices.append(DeviceInfo(
            id=_scan_id("G3", G3_VID, G3_PID, norm_p, serial_str),
            protocol="G3",
            vid=G3_VID,
            pid=G3_PID,
            backend="win_hid",
            path=path,
            description=label,
            driver_service=service or "HidUsb",
            driver_status=driver_status,
            driver_message=driver_msg,
            mcu_hint="STM32 / AT32",
            g3_v2=g3_v2,
            g3_device_id=g3_dev_id,
            product_string=prod_str,
            manufacturer=mfg_str,
            serial_number=serial_str,
            bcd_device=bcd_ver,
            hardware_key=f"G3:{G3_VID:04X}:{G3_PID:04X}:{hw_sig}:{norm_p}",
        ))

    # 2. 扫描原厂 G2 STTub30 接口（GUID {3FE809AB-FB91-4CB5-A643-69670D52366E}）
    sttub_paths_by_vp: dict[tuple[int, int], list[str]] = {}
    for path, _srv, _desc in _enum_interface_paths(GUID_DEVINTERFACE_STTUB30):
        vp = _parse_vid_pid(path)
        if vp:
            sttub_paths_by_vp.setdefault(vp, []).append(path)

    # 3. 扫描所有现存 USB 设备节点，精准定位 G1 (03EB:2FEA/2FED) 与 G2 (0483:DF11)
    hinfo = _setupapi.SetupDiGetClassDevsW(None, "USB", None, DIGCF_PRESENT | DIGCF_ALLCLASSES)
    if hinfo and hinfo != INVALID_HANDLE_VALUE:
        try:
            idx = 0
            while True:
                dev_data = SP_DEVINFO_DATA()
                dev_data.cbSize = ctypes.sizeof(SP_DEVINFO_DATA)
                if not _setupapi.SetupDiEnumDeviceInfo(hinfo, idx, ctypes.byref(dev_data)):
                    break
                idx += 1

                hw_ids = _get_dev_reg_multi_str(hinfo, dev_data, SPDRP_HARDWAREID)
                vp: tuple[int, int] | None = None
                for hwid in hw_ids:
                    parsed = _parse_vid_pid(hwid)
                    if parsed in ((G1_VID, 0x2FEA), (G1_VID, 0x2FED), (G2_VID, G2_PID)):
                        vp = parsed
                        break
                if vp is None:
                    continue

                vid, pid = vp
                proto, default_desc = KNOWN_TARGETS[vp]
                service = _get_dev_reg_str(hinfo, dev_data, SPDRP_SERVICE)
                desc = _get_dev_reg_str(hinfo, dev_data, SPDRP_DEVICEDESC) or default_desc
                srv_low = service.lower()

                backend = "none"
                dev_path = ""
                driver_status = "missing_driver"
                driver_msg = ""

                # A. G2 原厂 STTub30 驱动
                if srv_low == "sttub30":
                    cands = sttub_paths_by_vp.get(vp, [])
                    if cands:
                        dev_path = cands.pop(0)
                        backend = "sttub30"
                        driver_status = "ready"
                        driver_msg = "原厂 G2 STTub30 驱动就绪"

                # B. WinUSB 驱动（Zadig 或系统内置）
                if backend == "none" and srv_low == "winusb":
                    for gstr in _get_winusb_interface_guids(hinfo, dev_data):
                        try:
                            g = GUID.from_string(gstr)
                        except ValueError:
                            continue
                        for p, _s, _d in _enum_interface_paths(g):
                            if _parse_vid_pid(p) == vp and p.lower() not in seen_paths:
                                dev_path = p
                                backend = "winusb"
                                driver_status = "ready"
                                driver_msg = "WinUSB 驱动就绪"
                                break
                        if backend != "none":
                            break
                    if backend == "none":
                        # 兜底查标准 USB Device 接口
                        for p, _s, _d in _enum_interface_paths(GUID_DEVINTERFACE_USB_DEVICE):
                            if _parse_vid_pid(p) == vp and p.lower() not in seen_paths:
                                dev_path = p
                                backend = "winusb"
                                driver_status = "ready"
                                driver_msg = "WinUSB 驱动就绪"
                                break

                # C. G1 原厂 libusb0 驱动
                if backend == "none" and srv_low == "libusb0":
                    for p, _s, _d in _enum_interface_paths(GUID_DEVINTERFACE_LIBUSB0):
                        if _parse_vid_pid(p) == vp and p.lower() not in seen_paths:
                            dev_path = p
                            backend = "libusb0"
                            driver_status = "ready"
                            driver_msg = "原厂 G1 libusb0 驱动就绪"
                            break
                    if backend == "none":
                        sym_p = _find_libusb0_symbolic_path(vid, pid)
                        if sym_p:
                            dev_path = sym_p
                            backend = "libusb0"
                            driver_status = "ready"
                            driver_msg = "原厂 G1 libusb0 驱动就绪"

                # C2. 兜底：服务名未识别时，仍尝试符号链接 / WinUSB 接口直连
                if backend == "none" and proto == "G1":
                    sym_p = _find_libusb0_symbolic_path(vid, pid)
                    if sym_p:
                        dev_path = sym_p
                        backend = "libusb0"
                        driver_status = "ready"
                        driver_msg = "G1 libusb0 驱动就绪（符号链接兜底）"
                if backend == "none":
                    for p, _s, _d in _enum_interface_paths(GUID_DEVINTERFACE_USB_DEVICE):
                        if _parse_vid_pid(p) == vp and p.lower() not in seen_paths:
                            tx = None
                            try:
                                tx = WinUsbControlTransport(p)
                                tx.close()
                                dev_path = p
                                backend = "winusb"
                                driver_status = "ready"
                                driver_msg = "WinUSB 驱动就绪（接口兜底）"
                                break
                            except Exception:
                                if tx is not None:
                                    try:
                                        tx.close()
                                    except Exception:
                                        pass
                                continue

                # D. 若缺少受支持驱动，给出精准中文提示
                if backend == "none":
                    if proto == "G1":
                        driver_msg = (
                            f"当前驱动 '{service or '未安装'}' 无法直连，请安装神牛 G1 驱动 "
                            "(libusb0) 或使用 Zadig 将该设备设为 WinUSB"
                        )
                    else:
                        driver_msg = (
                            f"当前驱动 '{service or '未安装'}' 无法直连，请安装神牛 G2 驱动 "
                            "(STTub30) 或使用 Zadig 将该设备设为 WinUSB"
                        )
                    dev_path = f"usb://{vid:04X}:{pid:04X}#{idx}"

                if dev_path.lower() in seen_paths:
                    continue
                seen_paths.add(dev_path.lower())

                mcu_hint = G1_PIDS.get(pid, "STM32") if proto == "G1" else "STM32 (ST DfuSe)"
                flash_layout = ""
                g2_prod = ""
                g2_serial = ""
                norm_dev_p = dev_path.lower()
                if proto == "G2" and driver_status == "ready" and probe_g3:
                    cached_g2 = None if force_probe else _G2_META_CACHE.get(norm_dev_p)
                    if cached_g2 is not None:
                        flash_layout, g2_prod, g2_serial = cached_g2
                    else:
                        # 非侵入式读取 STM32 DfuSe Flash 分区描述与字符串，用于校验容量边界与设备唯一性
                        try:
                            tmp_dev = DeviceInfo(
                                id="tmp", protocol="G2", vid=vid, pid=pid,
                                backend=backend, path=dev_path, description=desc, driver_status="ready",
                            )
                            with open_device_transport(tmp_dev) as g2tx:
                                if isinstance(g2tx, DfuControlTransport):
                                    s_order: list[int] = []
                                    iface_idx = g2tx.get_dfu_interface_string_index(0)
                                    if iface_idx and iface_idx > 0:
                                        s_order.append(iface_idx)
                                    for sidx in (4, 5, 6, 3):
                                        if sidx not in s_order:
                                            s_order.append(sidx)
                                    for sidx in s_order:
                                        sval = g2tx.get_string_descriptor(sidx)
                                        if sval and sval.startswith("@") and "0x08" in sval.lower():
                                            flash_layout = sval.strip()
                                            break
                                    p2 = g2tx.get_string_descriptor(2).strip()
                                    if p2 and not p2.startswith("@"):
                                        g2_prod = p2
                                    p3 = g2tx.get_string_descriptor(3).strip()
                                    if p3 and not p3.startswith("@"):
                                        g2_serial = p3
                            if flash_layout or g2_prod or g2_serial:
                                _G2_META_CACHE[norm_dev_p] = (flash_layout, g2_prod, g2_serial)
                        except Exception:
                            pass

                hw_key = (
                    f"{proto}:{vid:04X}:{pid:04X}:{flash_layout}:{g2_serial}:{norm_dev_p}"
                    if proto == "G2"
                    else f"{proto}:{vid:04X}:{pid:04X}:{norm_dev_p}"
                )
                devices.append(DeviceInfo(
                    id=_scan_id(proto, vid, pid, norm_dev_p, g2_serial),
                    protocol=proto,
                    vid=vid,
                    pid=pid,
                    backend=backend,
                    path=dev_path,
                    description=desc,
                    driver_service=service,
                    driver_status=driver_status,
                    driver_message=driver_msg,
                    mcu_hint=mcu_hint,
                    flash_layout=flash_layout,
                    product_string=g2_prod,
                    serial_number=g2_serial,
                    hardware_key=hw_key,
                ))
        finally:
            _setupapi.SetupDiDestroyDeviceInfoList(hinfo)

    # 清理已拔出 G2 设备的分区缓存
    live_g2 = {d.path.lower() for d in devices if d.protocol == "G2"}
    for stale_g2 in list(_G2_META_CACHE.keys()):
        if stale_g2 not in live_g2:
            _G2_META_CACHE.pop(stale_g2, None)

    return devices


def _scan_posix_devices(*, probe_g3: bool = True, force_probe: bool = False,
                        diagnostics: list[str] | None = None) -> list[DeviceInfo]:
    """Linux / macOS 扫描（基于可选 hidapi 与 pyusb，带探针缓存与硬件描述符提取）。"""
    devices: list[DeviceInfo] = []
    # 1. G3 via hidapi (兼容 cython-hidapi `hid.device` 与 pyhidapi `hid.Device`)
    try:
        import hid  # type: ignore[import-not-found]
        raw_items = list(hid.enumerate(G3_VID, G3_PID) or [])
        live_paths: set[str] = set()
        for item in raw_items:
            pb = item.get("path", b"")
            ps = pb.decode("utf-8", errors="replace") if isinstance(pb, bytes) else str(pb)
            live_paths.add(ps.lower())
        for stale in list(_G3_PROBE_CACHE.keys()):
            if stale not in live_paths:
                _G3_PROBE_CACHE.pop(stale, None)

        for item in raw_items:
            path_bytes = item.get("path", b"")
            path_str = path_bytes.decode("utf-8", errors="replace") if isinstance(path_bytes, bytes) else str(path_bytes)
            norm_p = path_str.lower()
            prod_str = str(item.get("product_string") or "").strip()
            mfg_str = str(item.get("manufacturer_string") or "").strip()
            serial_str = str(item.get("serial_number") or "").strip()
            bcd_ver = int(item.get("release_number") or 0)
            g3_v2, g3_id = False, ""
            status, msg = "ready", "macOS / POSIX HID 就绪"
            if probe_g3:
                cached = None if force_probe else _G3_PROBE_CACHE.get(norm_p)
                if cached is not None:
                    c_ts, c_v2, c_id, c_prod, c_mfg, c_ser, c_bcd, c_st, c_msg = cached
                    if (c_v2 and c_id) or (time.monotonic() - c_ts) < _G3_NEG_CACHE_TTL:
                        g3_v2, g3_id, prod_str, mfg_str, serial_str, bcd_ver, status, msg = (
                            c_v2, c_id, c_prod, c_mfg, c_ser, c_bcd, c_st, c_msg
                        )
                    else:
                        cached = None
                if cached is None:
                    try:
                        from flasher.proto_g3 import probe_g3_device
                        with HidApiTransport(path_bytes) as tx:
                            g3_v2, g3_id = probe_g3_device(tx, timeout_ms=420, retries=2)
                    except Exception as exc:
                        status, msg = "error", f"HID 打开受阻（请关闭官方 G3 或授权输入监控）: {exc}"
                    if status == "ready":
                        _G3_PROBE_CACHE[norm_p] = (
                            time.monotonic(), g3_v2, g3_id, prod_str, mfg_str, serial_str, bcd_ver, status, msg
                        )
            _generic_g3_prods = ("godox", "godox_iap", "hid iap interface", "st", "stm", "stm32", "custom hid", "usb 输入设备")
            label = f"Godox G3 V2.0 ({g3_id})" if (g3_v2 and g3_id) else (
                "Godox G3 V2.0 HID" if g3_v2 else (
                    f"Godox G3 HID ({prod_str})" if prod_str and prod_str.lower() not in _generic_g3_prods else "Godox G3 Legacy HID"
                )
            )
            hw_sig = f"v2={int(g3_v2)}:{g3_id or prod_str}:{serial_str}:{bcd_ver:04X}"
            devices.append(DeviceInfo(
                id=_scan_id("G3", G3_VID, G3_PID, path_str, serial_str),
                protocol="G3",
                vid=G3_VID,
                pid=G3_PID,
                backend="hidapi",
                path=path_str,
                description=label,
                driver_status=status,
                driver_message=msg,
                mcu_hint="STM32 / AT32",
                g3_v2=g3_v2,
                g3_device_id=g3_id,
                product_string=prod_str,
                manufacturer=mfg_str,
                serial_number=serial_str,
                bcd_device=bcd_ver,
                hardware_key=f"G3:{G3_VID:04X}:{G3_PID:04X}:{hw_sig}:{norm_p}",
            ))
    except (ImportError, OSError) as exc:
        if diagnostics is not None:
            diagnostics.append(f"G3 扫描不可用，请检查 hidapi 和 USB 访问权限（{exc}）")

    # 2. G1 / G2 via pyusb (libusb-1.0)
    try:
        import usb.core  # type: ignore[import-not-found]
        backend = _get_pyusb_backend()
        for (vid, pid), (proto, desc) in KNOWN_TARGETS.items():
            if proto == "G3":
                continue
            found_devs = (
                usb.core.find(find_all=True, idVendor=vid, idProduct=pid, backend=backend)
                if backend
                else usb.core.find(find_all=True, idVendor=vid, idProduct=pid)
            )
            for dev in found_devs or []:
                bus_path = _pyusb_path(dev)
                serial = _pyusb_serial(dev)
                prod_str = ""
                try:
                    prod_str = str(getattr(dev, "product", "") or "").strip()
                except Exception:
                    pass
                devices.append(DeviceInfo(
                    id=_scan_id(proto, vid, pid, bus_path, serial),
                    protocol=proto,
                    vid=vid,
                    pid=pid,
                    backend="pyusb",
                    path=bus_path,
                    description=prod_str or desc,
                    driver_status="ready",
                    driver_message="pyusb/libusb 就绪",
                    mcu_hint=G1_PIDS.get(pid, "STM32"),
                    product_string=prod_str,
                    serial_number=serial,
                    hardware_key=f"{proto}:{vid:04X}:{pid:04X}:{bus_path}" + (f":{serial}" if serial else ""),
                ))
    except (ImportError, OSError, ValueError) as exc:
        if diagnostics is not None:
            diagnostics.append(f"G1/G2 扫描不可用，请检查 pyusb、libusb 和 USB 访问权限（{exc}）")
    return devices


def scan_devices(*, probe_g3: bool = True, force_probe: bool = False,
                 diagnostics: list[str] | None = None) -> list[DeviceInfo]:
    """扫描当前连接至电脑的全部 Godox G1 / G2 / G3 设备。"""
    if sys.platform == "win32":
        return _scan_windows_devices(probe_g3=probe_g3, force_probe=force_probe)
    return _scan_posix_devices(probe_g3=probe_g3, force_probe=force_probe, diagnostics=diagnostics)


def open_device_transport(dev: DeviceInfo) -> HidTransport | DfuControlTransport:
    """按 DeviceInfo 的后端类型打开对应的底层 USB 传输通道。"""
    if dev.driver_status != "ready":
        raise TransportError(dev.driver_message or f"设备驱动未就绪: {dev.driver_status}")

    if sys.platform == "win32":
        if dev.backend == "win_hid":
            return WinHidTransport(dev.path)
        if dev.backend == "sttub30":
            return WinStTub30Transport(dev.path)
        if dev.backend == "winusb":
            return WinUsbControlTransport(dev.path)
        if dev.backend == "libusb0":
            return WinLibusb0Transport(dev.path)

    if dev.backend == "hidapi":
        return HidApiTransport(dev.path)
    if dev.backend == "pyusb":
        return PyUsbControlTransport(dev.vid, dev.pid, path=dev.path, serial=dev.serial_number)

    raise TransportError(f"不支持的传输后端: {dev.backend}")
