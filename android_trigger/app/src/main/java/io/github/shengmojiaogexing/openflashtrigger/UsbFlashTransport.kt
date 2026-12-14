package io.github.shengmojiaogexing.openflashtrigger

import android.hardware.usb.UsbConstants
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbDeviceConnection
import android.hardware.usb.UsbEndpoint
import android.hardware.usb.UsbInterface
import android.hardware.usb.UsbManager
import java.io.Closeable

class FlashTransportError(message: String, cause: Throwable? = null) : RuntimeException(message, cause)

interface FlashHidTransport : Closeable {
    fun writeReport(report65: ByteArray)
    fun readReport(timeoutMs: Int = 500): ByteArray
}

interface FlashDfuTransport : Closeable {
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
                dev.deviceName, vid, pid, "G3",
                dev.productName?.takeIf { it.isNotBlank() } ?: "Godox G3 USB HID IAP", dev
            )
            vid == VID_SILABS && pid == PID_G3_SILABS -> GodoxUsbDeviceInfo(
                dev.deviceName, vid, pid, "G3",
                dev.productName?.takeIf { it.isNotBlank() } ?: "Godox G3 (SiLabs HID)", dev
            )
            vid == VID_STM && pid == PID_G2_DFU -> GodoxUsbDeviceInfo(
                dev.deviceName, vid, pid, "G2",
                dev.productName?.takeIf { it.isNotBlank() } ?: "STM32 Bootloader (DfuSe)", dev
            )
            vid == VID_ATMEL && pid == PID_G1_B1 -> GodoxUsbDeviceInfo(
                dev.deviceName, vid, pid, "G1", "Atmel ATxmega128B1 DFU", dev
            )
            vid == VID_ATMEL && pid == PID_G1_A1U -> GodoxUsbDeviceInfo(
                dev.deviceName, vid, pid, "G1", "Atmel ATxmega128A1U DFU", dev
            )
            else -> null
        }
    }
}

class AndroidFlashHidTransport(
    private val usbManager: UsbManager,
    private val device: UsbDevice
) : FlashHidTransport {

    private var connection: UsbDeviceConnection? = null
    private var usbInterface: UsbInterface? = null
    private var epOut: UsbEndpoint? = null
    private var epIn: UsbEndpoint? = null

    init {
        val conn = usbManager.openDevice(device)
            ?: throw FlashTransportError("无法打开 USB 设备（请先授予 Android USB OTG 权限）")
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
            throw FlashTransportError("未找到可用的 HID USB 接口")
        }
        if (!conn.claimInterface(iface, true)) {
            conn.close()
            throw FlashTransportError("声明 HID 接口失败，请重插 OTG 线")
        }
        connection = conn
        usbInterface = iface
        epOut = chosenOut
        epIn = chosenIn
    }

    override fun writeReport(report65: ByteArray) {
        val conn = connection ?: throw FlashTransportError("USB HID 连接已关闭")
        val iface = usbInterface ?: throw FlashTransportError("USB HID 接口未打开")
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
            if (sent < 0) throw FlashTransportError("USB HID 写入失败 (rc=$sent)")
        } else {
            val rc = conn.controlTransfer(0x21, 0x09, 0x0200, iface.id, payload64, payload64.size, 3000)
            if (rc < 0) throw FlashTransportError("USB HID SET_REPORT 失败 (rc=$rc)")
        }
    }

    override fun readReport(timeoutMs: Int): ByteArray {
        val conn = connection ?: throw FlashTransportError("USB HID 连接已关闭")
        val inEp = epIn ?: return ByteArray(0)
        val buf = ByteArray(maxOf(64, inEp.maxPacketSize))
        val n = conn.bulkTransfer(inEp, buf, buf.size, maxOf(10, timeoutMs))
        return if (n <= 0) ByteArray(0) else buf.copyOf(n)
    }

    override fun close() {
        val conn = connection
        val iface = usbInterface
        connection = null
        usbInterface = null
        epOut = null
        epIn = null
        runCatching { if (conn != null && iface != null) conn.releaseInterface(iface) }
        runCatching { conn?.close() }
    }
}

class AndroidFlashDfuTransport(
    private val usbManager: UsbManager,
    private val device: UsbDevice,
    private val altSetting: Int = 0
) : FlashDfuTransport {

    private var connection: UsbDeviceConnection? = null
    private var usbInterface: UsbInterface? = null
    private var rawDescriptors: ByteArray = ByteArray(0)

    init {
        val conn = usbManager.openDevice(device)
            ?: throw FlashTransportError("无法打开 DFU USB 设备（请先授予 USB OTG 权限）")
        var chosen: UsbInterface? = null
        for (i in 0 until device.interfaceCount) {
            val iface = device.getInterface(i)
            if (iface.alternateSetting == altSetting && (iface.interfaceClass == 0xFE || chosen == null)) {
                chosen = iface
                if (iface.interfaceClass == 0xFE) break
            }
        }
        val iface = chosen ?: device.getInterface(0)
        if (!conn.claimInterface(iface, true)) {
            conn.close()
            throw FlashTransportError("声明 DFU USB 接口失败")
        }
        runCatching { conn.setInterface(iface) }
        connection = conn
        usbInterface = iface
        rawDescriptors = runCatching { conn.rawDescriptors ?: ByteArray(0) }.getOrDefault(ByteArray(0))
    }

    override fun controlOut(bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int, data: ByteArray, timeoutMs: Int): Int {
        val conn = connection ?: throw FlashTransportError("DFU 连接已关闭")
        val rc = conn.controlTransfer(bmRequestType, bRequest, wValue, wIndex, if (data.isEmpty()) null else data, data.size, timeoutMs)
        if (rc < 0) throw FlashTransportError("DFU controlOut 失败 (req=0x${bRequest.toString(16)}, rc=$rc)")
        return rc
    }

    override fun controlIn(bmRequestType: Int, bRequest: Int, wValue: Int, wIndex: Int, length: Int, timeoutMs: Int): ByteArray {
        val conn = connection ?: throw FlashTransportError("DFU 连接已关闭")
        val buf = ByteArray(length)
        val rc = conn.controlTransfer(bmRequestType, bRequest, wValue, wIndex, buf, length, timeoutMs)
        if (rc < 0) throw FlashTransportError("DFU controlIn 失败 (req=0x${bRequest.toString(16)}, rc=$rc)")
        return buf.copyOf(rc)
    }

    override fun getStringDescriptor(index: Int): String {
        if (index <= 0) return ""
        val conn = connection ?: return ""
        val buf = ByteArray(256)
        val rc = conn.controlTransfer(0x80, 0x06, (0x03 shl 8) or (index and 0xFF), 0x0409, buf, buf.size, 1500)
        if (rc < 4 || buf[1] != 0x03.toByte()) return ""
        val byteLen = minOf(rc, buf[0].toInt() and 0xFF)
        if (byteLen <= 2) return ""
        return String(buf, 2, byteLen - 2, Charsets.UTF_16LE).trimEnd('\u0000')
    }

    override fun getDfuTransferSize(): Int {
        var pos = 0
        while (pos + 2 <= rawDescriptors.size) {
            val len = rawDescriptors[pos].toInt() and 0xFF
            if (len < 2 || pos + len > rawDescriptors.size) break
            if ((rawDescriptors[pos + 1].toInt() and 0xFF) == 0x21 && len >= 7) {
                val wXfer = (rawDescriptors[pos + 5].toInt() and 0xFF) or ((rawDescriptors[pos + 6].toInt() and 0xFF) shl 8)
                if (wXfer in 64..4096) return wXfer
            }
            pos += len
        }
        return 2048
    }

    override fun getDfuInterfaceStringIndex(altSetting: Int): Int? {
        var pos = 0
        while (pos + 9 <= rawDescriptors.size) {
            val len = rawDescriptors[pos].toInt() and 0xFF
            if (len < 2 || pos + len > rawDescriptors.size) break
            if ((rawDescriptors[pos + 1].toInt() and 0xFF) == 0x04 && len >= 9) {
                val bAlt = rawDescriptors[pos + 3].toInt() and 0xFF
                val bClass = rawDescriptors[pos + 5].toInt() and 0xFF
                val iStr = rawDescriptors[pos + 8].toInt() and 0xFF
                if (bAlt == altSetting && bClass == 0xFE && iStr > 0) return iStr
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
        runCatching { if (conn != null && iface != null) conn.releaseInterface(iface) }
        runCatching { conn?.close() }
    }
}
