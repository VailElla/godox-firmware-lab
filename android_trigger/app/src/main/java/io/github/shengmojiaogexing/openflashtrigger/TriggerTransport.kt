package io.github.shengmojiaogexing.openflashtrigger

import android.content.Context
import android.hardware.usb.UsbManager
import java.util.concurrent.CopyOnWriteArrayList

enum class DeviceMode {
    X3_USB,
    X3PRO_BLE
}

interface TriggerTransport {
    val mode: DeviceMode
    val isConnected: Boolean
    val isMirrorActive: Boolean
    val statusText: String

    fun connect(onStatus: (String, Boolean) -> Unit)
    fun disconnect()
    fun fire(repeat: Int = 1): Boolean
    fun setGroupPower(groupIndex: Int, powerDecimal: Int): Boolean
    fun setGroupPowerRaw(groupIndex: Int, powerRaw: Int): Boolean =
        setGroupPower(groupIndex, BleLightProtocols.GodoxPowerCodec.powerRawToDecimal(powerRaw).coerceAtLeast(0))
    fun setGroupCct(groupIndex: Int, kelvin: Int): Boolean = false
    fun setModelingLamp(on: Boolean): Boolean
    fun setChannelId(channel: Int, id: Int): Boolean
}

/**
 * 全局引闪器与蓝牙常亮灯双向协同总线：
 * - 自动检测 X3 Type-C USB 热插拔与 X3 Pro BLE 重连；
 * - 正向：手机 App / 悬浮窗操作引闪器时同步驱动绑定的三品牌蓝牙常亮灯；
 * - 反向：接收 X3 USB HID IN / X3 Pro BLE Notify 的机身调参与热靴快门事件，实时驱动常亮灯跟随或爆闪。
 */
object TriggerHub {
    @Volatile
    var activeTransport: TriggerTransport? = null

    @Volatile
    var lastStatus: String = "未连接引闪器"

    @Volatile
    var connected: Boolean = false

    @Volatile
    var mirrorActive: Boolean = false

    @Volatile
    private var lastAutoAttemptMs: Long = 0L

    private val listeners = CopyOnWriteArrayList<(String, Boolean) -> Unit>()

    fun addListener(l: (String, Boolean) -> Unit) {
        listeners.add(l)
        l(lastStatus, connected)
    }

    fun removeListener(l: (String, Boolean) -> Unit) {
        listeners.remove(l)
    }

    fun notifyStatus(text: String, isConn: Boolean) {
        lastStatus = text
        connected = isConn
        if (!isConn) mirrorActive = false
        listeners.forEach { it(text, isConn) }
    }

    fun disconnect() {
        activeTransport?.disconnect()
        activeTransport = null
        mirrorActive = false
        notifyStatus("已断开引闪器（刷机模式）", false)
    }

    fun switchTo(transport: TriggerTransport) {
        activeTransport?.disconnect()
        mirrorActive = false
        activeTransport = transport
        transport.connect { msg, ok -> notifyStatus(msg, ok) }
    }

    /**
     * 自动检测并连接引闪器（同时确保常亮灯协同引擎已初始化）：
     * 1. 若检测到 USB 总线上已插着 X3 (0x0483:0x572B)，优先自动连接 X3 Type-C USB；
     * 2. 否则若用户上次选择的是 X3 Pro BLE，自动尝试蓝牙扫描连接。
     */
    fun autoDetectAndConnect(context: Context, force: Boolean = false) {
        val appCtx = context.applicationContext
        LightSynergyEngine.init(appCtx)
        if (connected && activeTransport?.isConnected == true) return

        val now = System.currentTimeMillis()
        if (!force && now - lastAutoAttemptMs < 3500L) return
        lastAutoAttemptMs = now

        val usbMgr = appCtx.getSystemService(Context.USB_SERVICE) as? UsbManager
        val hasX3Usb = usbMgr?.deviceList?.values?.any {
            it.vendorId == TriggerProtocol.X3_USB_VID && it.productId == TriggerProtocol.X3_USB_PID
        } == true

        if (hasX3Usb) {
            Prefs.setMode(appCtx, DeviceMode.X3_USB)
            val cur = activeTransport
            if (cur is X3UsbTransport) {
                cur.connect { msg, ok -> notifyStatus(msg, ok) }
            } else {
                switchTo(X3UsbTransport(appCtx))
            }
            return
        }

        if (Prefs.getMode(appCtx) == DeviceMode.X3PRO_BLE) {
            val cur = activeTransport
            if (cur !is X3ProBleTransport) {
                switchTo(X3ProBleTransport(appCtx, Prefs.getBleCode(appCtx)))
            }
        }
    }

    /** 联合引闪：同时触发引闪器 + 所有绑定的蓝牙常亮灯闪光脉冲 */
    fun fire(repeat: Int = 1): Boolean {
        val ok = activeTransport?.fire(repeat) ?: false
        LightSynergyEngine.onLocalFireTriggered()
        return ok
    }

    /** 联合调组功率（App 0..100 标度） */
    fun setGroupPower(groupIndex: Int, powerDecimal: Int): Boolean {
        val raw = BleLightProtocols.GodoxPowerCodec.powerDecimalToRaw(powerDecimal)
        LightSynergyEngine.setGroupPowerRaw(groupIndex, raw, sendToTrigger = false)
        return activeTransport?.setGroupPowerRaw(groupIndex, raw) ?: false
    }

    /** 仅下发给引闪器硬件（避免 LightSynergyEngine 递归回调） */
    fun sendGroupPowerRawOnly(groupIndex: Int, powerRaw: Int): Boolean =
        activeTransport?.setGroupPowerRaw(groupIndex, powerRaw) ?: false

    fun sendGroupCctOnly(groupIndex: Int, kelvin: Int): Boolean =
        activeTransport?.setGroupCct(groupIndex, kelvin) ?: false

    fun setModelingLamp(on: Boolean): Boolean {
        val ok = activeTransport?.setModelingLamp(on) ?: false
        LightSynergyEngine.onLocalModelingLampChanged(on)
        return ok
    }

    /** 接收 X3 USB HID IN / X3 Pro BLE Notify 的物理机身事件 */
    fun dispatchRemoteMirrorEvent(ev: BleLightProtocols.TriggerMirrorEvent) {
        if (ev is BleLightProtocols.TriggerMirrorEvent.HandshakePong) {
            mirrorActive = ev.mirrorEnabled
            listeners.forEach { it(lastStatus, connected) }
        } else if (!mirrorActive) {
            mirrorActive = true
            listeners.forEach { it(lastStatus, connected) }
        }
        LightSynergyEngine.onRemoteTriggerEvent(ev)
    }
}
