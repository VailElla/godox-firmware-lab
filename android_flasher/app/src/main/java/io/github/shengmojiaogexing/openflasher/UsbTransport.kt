package io.github.shengmojiaogexing.openflasher

import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import java.io.Closeable

class TransportError(message: String, cause: Throwable? = null) : RuntimeException(message, cause)

interface HidTransport : Closeable {
    /**
     * 发送 65 字节逻辑 G3 HID 报告（第 0 字节为 ReportID=0x00，后 64 字节为 HID 载荷）。
     * Android USB Host 底层自动剥离前导 ReportID=0x00 后发送 64 字节 USB Interrupt/Control 报文。
     */
    fun writeReport(report65: ByteArray)

    /** 读取一包 HID 输入报告（返回 64B 或 65B，超时返回空数组）。 */
    fun readReport(timeoutMs: Int = 500): ByteArray
}

interface DfuControlTransport : Closeable {
    fun controlOut(bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int, data: ByteArray, timeoutMs: Int = 5000): Int
    fun controlIn(bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int, length: Int, timeoutMs: Int = 5000): ByteArray
    fun getStringDescriptor(index: Int): String
    fun getDfuTransferSize(): Int
    fun getDfuInterfaceStringIndex(altSetting: Int = 0): Int?
}

data class GodoxUsbDeviceInfo(
    val deviceName: String,
    val vid: Int,
    val pid: Int,
    val protocol: String,      // "G1" | "G2" | "G3"
    val description: String,
    val usbDevice: UsbDevice?,
    val g3V2: Boolean = false,
    val g3DeviceId: String = ""
) {
    val vidPidHex: String
        get() = String.format("0x%04X:0x%04X", vid, pid)

    fun displayTitle(): String = when {
        protocol == "G3" && g3V2 && g3DeviceId.isNotEmpty() -> "G3 V2.0 · $g3DeviceId ($vidPidHex)"
        protocol == "G3" && g3V2 -> "G3 V2.0 设备 ($vidPidHex)"
        protocol == "G3" -> "G3 Legacy 设备 ($vidPidHex)"
        protocol == "G2" -> "G2 STM32 DFU ($vidPidHex)"
        protocol == "G1" -> "G1 Atmel XMEGA DFU ($vidPidHex)"
        else -> "$description ($vidPidHex)"
    }
}

object GodoxUsbCatalog {
    const val VID_STM = 0x0483
    const val PID_G3_HID = 0x572B
    const val PID_G2_DFU = 0xDF11

    const val VID_SILABS = 0x10C4
    const val PID_G3_SILABS = 0x82CD

    const val VID_ATMEL = 0x03EB
    const val PID_G1_B1 = 0x2FEA
    const val PID_G1_A1U = 0x2FED

    fun classify(dev: UsbDevice): GodoxUsbDeviceInfo? {
        val vid = dev.vendorId
        val pid = dev.productId
        return when {
            vid == VID_STM && pid == PID_G3_HID -> GodoxUsbDeviceInfo(
                deviceName = dev.deviceName,
                vid = vid,
                pid = pid,
                protocol = "G3",
                description = dev.productName?.takeIf { it.isNotBlank() } ?: "Godox G3 USB HID IAP",
                usbDevice = dev
            )
            vid == VID_SILABS && pid == PID_G3_SILABS -> GodoxUsbDeviceInfo(
                deviceName = dev.deviceName,
                vid = vid,
                pid = pid,
                protocol = "G3",
                description = dev.productName?.takeIf { it.isNotBlank() } ?: "Godox G3 (SiLabs HID)",
                usbDevice = dev
            )
            vid == VID_STM && pid == PID_G2_DFU -> GodoxUsbDeviceInfo(
                deviceName = dev.deviceName,
                vid = vid,
                pid = pid,
                protocol = "G2",
                description = dev.productName?.takeIf { it.isNotBlank() } ?: "STM32 Bootloader (DfuSe)",
                usbDevice = dev
            )
            vid == VID_ATMEL && pid == PID_G1_B1 -> GodoxUsbDeviceInfo(
                deviceName = dev.deviceName,
                vid = vid,
                pid = pid,
                protocol = "G1",
                description = "Atmel ATxmega128B1 DFU",
                usbDevice = dev
            )
            vid == VID_ATMEL && pid == PID_G1_A1U -> GodoxUsbDeviceInfo(
                deviceName = dev.deviceName,
                vid = vid,
                pid = pid,
                protocol = "G1",
                description = "Atmel ATxmega128A1U DFU",
                usbDevice = dev
            )
            else -> null
        }
    }
}

/**
 * Android USB Host 原生 G3 HID 传输层（基于 UsbDeviceConnection.bulkTransfer on Interrupt EP / Control SET_REPORT）。
 *
 * 关键细节：Windows HidD/WriteFile 要求前导 1 字节 ReportID=0x00（总长 65B），而 Linux/Android
 * USB Host 直接操作 USB Interrupt 端点时，无 ReportID 的 HID 报告恰好为 64 字节！
 */
class AndroidHidTransport(
    private val usbManager: UsbManager,
    private val device: UsbDevice
) : HidTransport {

    private var connection: UsbDeviceConnection? = null
    private var usbInterface: UsbInterface? = null
    private var epOut: UsbEndpoint? = null
    private var epIn: UsbEndpoint? = null
    private var packetSize: Int = 64

    init {
        open()
    }

    private fun open() {
        val conn = usbManager.openDevice(device)
            ?: throw TransportError("无法打开 USB 设备（请先授予 Android USB OTG 访问权限）")
        var chosenIf: UsbInterface? = null
        var chosenOut: UsbEndpoint? = null
        var chosenIn: UsbEndpoint? = null

        for (i in 0 until device.interfaceCount) {
            val iface = device.getInterface(i)
            var curOut: UsbEndpoint? = null
            var curIn: UsbEndpoint? = null
            for (e in 0 until iface.endpointCount) {
                val ep = iface.getEndpoint(e)
                if (ep.type == UsbConstants.USB_ENDPOINT_XFER_INT || ep.type == UsbConstants.USB_ENDPOINT_XFER_BULK) {
                    if (ep.direction == UsbConstants.USB_DIR_OUT && curOut == null) curOut = ep
                    if (ep.direction == UsbConstants.USB_DIR_IN && curIn == null) curIn = ep
                }
            }
            if (iface.interfaceClass == UsbConstants.USB_CLASS_HID || curIn != null) {
                chosenIf = iface
                chosenOut = curOut
                chosenIn = curIn
                if (iface.interfaceClass == UsbConstants.USB_CLASS_HID && curIn != null) break
            }
        }
        val iface = chosenIf ?: run {
            conn.close()
            throw TransportError("未找到可用的 HID USB 接口")
        }
        if (!conn.claimInterface(iface, true)) {
            conn.close()
            throw TransportError("声明 HID 接口失败（可能被其他应用占用，请重插 OTG 线）")
        }
        connection = conn
        usbInterface = iface
        epOut = chosenOut
        epIn = chosenIn
        packetSize = chosenOut?.maxPacketSize?.takeIf { it > 0 } ?: 64
    }

    override fun writeReport(report65: ByteArray) {
        val conn = connection ?: throw TransportError("USB HID 连接已关闭")
        val iface = usbInterface ?: throw TransportError("USB HID 接口未打开")
        // 剥离 Windows 兼容的前导 0x00 ReportID，取 64 字节载荷
        val payload64 = if (report65.size == 65 && report65[0] == 0x00.toByte()) {
            report65.copyOfRange(1, 65)
        } else if (report65.size >= 64) {
            report65.copyOfRange(0, 64)
        } else {
            ByteArray(64).also { System.arraycopy(report65, 0, it, 0, report65.size) }
        }

        val outEp = epOut
        if (outEp != null) {
            val sent = conn.bulkTransfer(outEp, payload64, payload64.size, 3000)
            if (sent < 0) {
                throw TransportError("USB HID 写入失败 (bulkTransfer rc=$sent)，请检查 OTG 连接")
            }
        } else {
            // 无 Interrupt OUT 端点时退回标准 HID SET_REPORT (Output Report, ID=0)
            val rc = conn.controlTransfer(
                0x21,       // Host-to-Device | Class | Interface
                0x09,       // HID SET_REPORT
                0x0200,     // Report Type=Output(2), Report ID=0
                iface.id,
                payload64,
                payload64.size,
                3000
            )
            if (rc < 0) {
                throw TransportError("USB HID SET_REPORT 失败 (rc=$rc)")
            }
        }
    }

    override fun readReport(timeoutMs: Int): ByteArray {
        val conn = connection ?: throw TransportError("USB HID 连接已关闭")
        val inEp = epIn ?: return ByteArray(0)
        val buf = ByteArray(maxOf(64, inEp.maxPacketSize))
        val n = conn.bulkTransfer(inEp, buf, buf.size, maxOf(10, timeoutMs))
        if (n <= 0) return ByteArray(0)
        return buf.copyOf(n)
    }

    override fun close() {
        val conn = connection
        val iface = usbInterface
        connection = null
        usbInterface = null
        epOut = null
        epIn = null
        try {
            if (conn != null && iface != null) conn.releaseInterface(iface)
        } catch (_: Throwable) {
        }
        try {
            conn?.close()
        } catch (_: Throwable) {
        }
    }
}

/**
 * Android USB Host 原生 DFU Control 传输层（覆盖 G1 Atmel XMEGA DFU 与 G2 STM32 ST DfuSe）。
 */
class AndroidDfuTransport(
    private val usbManager: UsbManager,
    private val device: UsbDevice,
    private val altSetting: Int = 0
) : DfuControlTransport {

    private var connection: UsbDeviceConnection? = null
    private var usbInterface: UsbInterface? = null
    private var rawDescriptors: ByteArray = ByteArray(0)

    init {
        open()
    }

    private fun open() {
        val conn = usbManager.openDevice(device)
            ?: throw TransportError("无法打开 DFU USB 设备（请先授予 USB OTG 权限）")
        var chosen: UsbInterface? = null
        for (i in 0 until device.interfaceCount) {
            val iface = device.getInterface(i)
            if (iface.alternateSetting == altSetting &&
                (iface.interfaceClass == 0xFE || chosen == null)
            ) {
                chosen = iface
                if (iface.interfaceClass == 0xFE) break
            }
        }
        val iface = chosen ?: device.getInterface(0)
        if (!conn.claimInterface(iface, true)) {
            conn.close()
            throw TransportError("声明 DFU USB 接口失败")
        }
        try {
            conn.setInterface(iface)
        } catch (_: Throwable) {
        }
        connection = conn
        usbInterface = iface
        rawDescriptors = try {
            conn.rawDescriptors ?: ByteArray(0)
        } catch (_: Throwable) {
            ByteArray(0)
        }
    }

    override fun controlOut(
        bmRequestType: Int,
        bRequest: Int,
        wValue: Int,
        wIndex: Int,
        data: ByteArray,
        timeoutMs: Int
    ): Int {
        val conn = connection ?: throw TransportError("DFU USB 连接已关闭")
        val rc = conn.controlTransfer(
            bmRequestType,
            bRequest,
            wValue,
            wIndex,
            if (data.isEmpty()) null else data,
            data.size,
            timeoutMs
        )
        if (rc < 0) {
            throw TransportError("DFU controlOut 失败 (req=0x${bRequest.toString(16)}, wVal=$wValue, rc=$rc)")
        }
        return rc
    }

    override fun controlIn(
        bmRequestType: Int,
        bRequest: Int,
        wValue: Int,
        wIndex: Int,
        length: Int,
        timeoutMs: Int
    ): ByteArray {
        val conn = connection ?: throw TransportError("DFU USB 连接已关闭")
        val buf = ByteArray(length)
        val rc = conn.controlTransfer(
            bmRequestType,
            bRequest,
            wValue,
            wIndex,
            buf,
            length,
            timeoutMs
        )
        if (rc < 0) {
            throw TransportError("DFU controlIn 失败 (req=0x${bRequest.toString(16)}, wVal=$wValue, rc=$rc)")
        }
        return buf.copyOf(rc)
    }

    override fun getStringDescriptor(index: Int): String {
        if (index <= 0) return ""
        val conn = connection ?: return ""
        val buf = ByteArray(256)
        val rc = conn.controlTransfer(
            0x80,                   // Device-to-Host | Standard | Device
            0x06,                   // GET_DESCRIPTOR
            (0x03 shl 8) or (index and 0xFF),
            0x0409,                 // English (US)
            buf,
            buf.size,
            1500
        )
        if (rc < 4 || buf[1] != 0x03.toByte()) return ""
        val byteLen = minOf(rc, buf[0].toInt() and 0xFF)
        if (byteLen <= 2) return ""
        return String(buf, 2, byteLen - 2, Charsets.UTF_16LE).trimEnd('\u0000')
    }

    override fun getDfuTransferSize(): Int {
        // 解析原始 USB 配置描述符中的 DFU Functional Descriptor (bDescriptorType = 0x21, len >= 9)
        var pos = 0
        while (pos + 2 <= rawDescriptors.size) {
            val len = rawDescriptors[pos].toInt() and 0xFF
            if (len < 2 || pos + len > rawDescriptors.size) break
            val dtype = rawDescriptors[pos + 1].toInt() and 0xFF
            if (dtype == 0x21 && len >= 7) {
                val wTransferSize = (rawDescriptors[pos + 5].toInt() and 0xFF) or
                    ((rawDescriptors[pos + 6].toInt() and 0xFF) shl 8)
                if (wTransferSize in 64..4096) return wTransferSize
            }
            pos += len
        }
        return 2048
    }

    override fun getDfuInterfaceStringIndex(altSetting: Int): Int? {
        // 从原始配置描述符查找 Interface Descriptor (bDescriptorType = 0x04, bAlternateSetting == altSetting)
        var pos = 0
        while (pos + 9 <= rawDescriptors.size) {
            val len = rawDescriptors[pos].toInt() and 0xFF
            if (len < 2 || pos + len > rawDescriptors.size) break
            val dtype = rawDescriptors[pos + 1].toInt() and 0xFF
            if (dtype == 0x04 && len >= 9) {
                val bAlt = rawDescriptors[pos + 3].toInt() and 0xFF
                val bClass = rawDescriptors[pos + 5].toInt() and 0xFF
                val iInterface = rawDescriptors[pos + 8].toInt() and 0xFF
                if (bAlt == altSetting && bClass == 0xFE && iInterface > 0) {
                    return iInterface
                }
            }
            pos += len
        }
        return null
    }

    override fun close() {
        val conn = connection
        val iface = usbInterface
        connection = null
        usbInterface = null
        try {
            if (conn != null && iface != null) conn.releaseInterface(iface)
        } catch (_: Throwable) {
        }
        try {
            conn?.close()
        } catch (_: Throwable) {
        }
    }
}
