package io.github.shengmojiaogexing.openflashtrigger

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothProfile
import android.bluetooth.le.AdvertiseCallback
import android.bluetooth.le.AdvertiseData
import android.bluetooth.le.AdvertiseSettings
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.ParcelUuid
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

enum class LightBrand(val code: String, val label: String) {
    GODOX_MESH("GODOX", "神牛"),
    ZHIYUN_ZYBL("ZHIYUN", "智云"),
    SIDANDE_SIS("SIDANDE", "斯丹德"),
    SIDANDE_NOR("NOR", "斯丹德旧"),
    AMARAN_MESH("AMARAN", "爱图仕"),
    INKEE_GC("INKEE", "影器")
}

data class ScannedLight(
    val mac: String,
    val name: String,
    val brand: LightBrand,
    val rssi: Int,
    val isLcp: Boolean = false,
    val lastSeenMs: Long = System.currentTimeMillis()
)

enum class LightConnState(val label: String) {
    DISCONNECTED("OFFLINE"),
    CONNECTING("LINKING"),
    CONNECTED("ONLINE")
}

/**
 * 四品牌原生 BLE 多连接常亮灯控制器（Godox Mesh Proxy / Zhiyun ZYBL / Sidande SIS & Nor_Photo / Amaran Telink Mesh）。
 * 每盏灯维护独立串行写队列，防止 Android BLE 并发写丢包，并支持低延迟单次爆闪与定时回暗。
 */
@SuppressLint("MissingPermission")
object BleLightManager {

    private var appCtx: Context? = null
    private val mainHandler = Handler(Looper.getMainLooper())
    private val pulseScheduler = Executors.newScheduledThreadPool(2)

    private val scannedMap = ConcurrentHashMap<String, ScannedLight>()
    private val sessions = ConcurrentHashMap<String, LightSession>()
    private val inkeeSeq = AtomicInteger(1)
    private var activeAdvCb: AdvertiseCallback? = null
    private val listeners = CopyOnWriteArrayList<() -> Unit>()
    private val scanning = AtomicBoolean(false)
    private val zySeq = AtomicInteger(1)

    fun init(ctx: Context) {
        if (appCtx == null) appCtx = ctx.applicationContext
    }

    fun addListener(l: () -> Unit) {
        if (!listeners.contains(l)) listeners.add(l)
    }

    fun removeListener(l: () -> Unit) {
        listeners.remove(l)
    }

    private fun notifyChanged() {
        mainHandler.post { listeners.forEach { runCatching { it() } } }
    }

    fun isScanning(): Boolean = scanning.get()

    fun getScannedLights(): List<ScannedLight> =
        scannedMap.values.sortedWith(compareByDescending<ScannedLight> { getConnState(it.mac) == LightConnState.CONNECTED }.thenByDescending { it.rssi })

    fun getConnState(mac: String): LightConnState =
        sessions[mac.uppercase()]?.state ?: LightConnState.DISCONNECTED

    fun getConnectedCount(): Int =
        sessions.values.count { it.state == LightConnState.CONNECTED }

    private fun adapter(): BluetoothAdapter? {
        val ctx = appCtx ?: return null
        val bm = ctx.getSystemService(Context.BLUETOOTH_SERVICE) as? BluetoothManager
        return bm?.adapter
    }

    private val scanCallback = object : ScanCallback() {
        override fun onScanResult(callbackType: Int, result: ScanResult) {
            handleScanResult(result)
        }

        override fun onBatchScanResults(results: MutableList<ScanResult>) {
            results.forEach { handleScanResult(it) }
        }

        override fun onScanFailed(errorCode: Int) {
            scanning.set(false)
            notifyChanged()
        }
    }

    private fun handleScanResult(result: ScanResult) {
        val dev = result.device ?: return
        val mac = dev.address?.uppercase() ?: return
        val name = (result.scanRecord?.deviceName ?: dev.name ?: "").trim()
        val uuids = result.scanRecord?.serviceUuids ?: emptyList()

        // 避开 X3 Pro 引闪器自身 (GDBH-*)，避免误当常亮灯连入
        if (name.startsWith("GDBH-", ignoreCase = true)) return

        val brand = detectBrand(name, uuids) ?: return
        val displayName = name.ifBlank { "${brand.label}-${mac.takeLast(5)}" }
        val isLcp = brand == LightBrand.SIDANDE_SIS &&
            displayName.startsWith("SISFS", ignoreCase = true) &&
            displayName.contains("LCP", ignoreCase = true)

        scannedMap[mac] = ScannedLight(
            mac = mac,
            name = displayName,
            brand = brand,
            rssi = result.rssi,
            isLcp = isLcp,
            lastSeenMs = System.currentTimeMillis()
        )
        notifyChanged()
    }

    fun detectBrand(name: String, uuids: List<ParcelUuid>): LightBrand? {
        val uuidSet = uuids.map { it.uuid }.toSet()
        if (BleLightProtocols.SidandeSis.UUID_SIS_SERVICE in uuidSet || name.startsWith("SIS", ignoreCase = true)) {
            return LightBrand.SIDANDE_SIS
        }
        if (BleLightProtocols.SidandeSis.UUID_NOR_SERVICE in uuidSet || name.startsWith("Nor_Photo", ignoreCase = true)) {
            return LightBrand.SIDANDE_NOR
        }
        if (BleLightProtocols.ZhiyunZybl.UUID_SERVICE in uuidSet || isZhiyunName(name)) {
            return LightBrand.ZHIYUN_ZYBL
        }
        if (name.startsWith("GD_LED", ignoreCase = true) ||
            name.startsWith("Godox", ignoreCase = true)
        ) {
            return LightBrand.GODOX_MESH
        }
        // 爱图仕 / Amaran (Pano 60c 等) 同样广播 0x1828 Mesh Proxy，必须优先于 0x1828 兜底识别
        if (BleLightProtocols.AmaranMesh.isAmaranName(name)) {
            return LightBrand.AMARAN_MESH
        }
        val lowName = name.trim().lowercase()
        if (lowName.startsWith("inkee") || lowName.startsWith("gold crow") || lowName.startsWith("goldcrow") ||
            lowName.startsWith("gc30") || lowName.startsWith("gc60") || lowName.startsWith("gc150") ||
            lowName.startsWith("gca") || lowName.startsWith("cc700")
        ) {
            return LightBrand.INKEE_GC
        }
        if (BleLightProtocols.GodoxMesh.UUID_PROXY_SERVICE in uuidSet ||
            BleLightProtocols.GodoxMesh.UUID_PROV_SERVICE in uuidSet
        ) {
            return LightBrand.GODOX_MESH
        }
        return null
    }

    private fun isZhiyunName(name: String): Boolean {
        if (name.isBlank()) return false
        val up = name.uppercase()
        return up.startsWith("PL10") || up.startsWith("PLG1") || up.startsWith("PL01") ||
            up.startsWith("PLX1") || up.startsWith("PLM1") || up.startsWith("PL11") ||
            up.contains("MOLUS") || up.contains("FIVERAY") || up.contains("CINEPEER") || up.startsWith("ZY_")
    }

    fun startScan(ctx: Context, durationMs: Long = 10_000L): Boolean {
        init(ctx)
        val adp = adapter() ?: return false
        if (!adp.isEnabled) return false
        val scanner = adp.bluetoothLeScanner ?: return false
        stopScan()
        scannedMap.clear()
        // 保留已连接设备在列表顶部
        sessions.values.forEach { s ->
            if (s.state == LightConnState.CONNECTED) {
                scannedMap[s.mac] = ScannedLight(s.mac, s.name, s.brand, -50, s.isLcp)
            }
        }
        scanning.set(true)
        notifyChanged()
        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
            .build()
        runCatching { scanner.startScan(null, settings, scanCallback) }
            .onFailure {
                scanning.set(false)
                notifyChanged()
                return false
            }
        mainHandler.postDelayed({ stopScan() }, durationMs)
        return true
    }

    fun stopScan() {
        if (scanning.compareAndSet(true, false)) {
            runCatching { adapter()?.bluetoothLeScanner?.stopScan(scanCallback) }
            notifyChanged()
        }
    }

    fun connect(ctx: Context, mac: String, name: String, brand: LightBrand, isLcp: Boolean = false) {
        init(ctx)
        val key = mac.uppercase()
        val adp = adapter() ?: return
        if (!adp.isEnabled) return
        val existing = sessions[key]
        if (existing != null && (existing.state == LightConnState.CONNECTED || existing.state == LightConnState.CONNECTING)) {
            return
        }
        existing?.close()

        val dev: BluetoothDevice = runCatching { adp.getRemoteDevice(key) }.getOrNull() ?: return
        val session = LightSession(key, name, brand, isLcp)
        sessions[key] = session
        if (brand == LightBrand.INKEE_GC) {
            // 影器 INKEE 为无连接 BLE 广播协议 (0x004E)，无需 GATT 建连，立即可控！
            session.state = LightConnState.CONNECTED
            notifyChanged()
            return
        }
        session.state = LightConnState.CONNECTING
        notifyChanged()
        session.gatt = dev.connectGatt(ctx.applicationContext, false, session.callback, BluetoothDevice.TRANSPORT_LE)
    }

    fun disconnect(mac: String) {
        val key = mac.uppercase()
        sessions.remove(key)?.close()
        notifyChanged()
    }

    fun disconnectAll() {
        sessions.values.forEach { it.close() }
        sessions.clear()
        notifyChanged()
    }

    // =========================================================================
    // 高层三品牌统一控灯原语
    // =========================================================================

    fun applyLightState(light: BoundLight) {
        val session = sessions[light.mac.uppercase()] ?: return
        if (session.state != LightConnState.CONNECTED) return
        val dim = if (light.powerOn) light.dim.coerceIn(0, 100) else 0
        when (light.brand) {
            LightBrand.GODOX_MESH -> sendGodoxState(session, light, dim)
            LightBrand.ZHIYUN_ZYBL -> sendZhiyunState(session, light, dim)
            LightBrand.SIDANDE_SIS -> sendSidandeSisState(session, light, dim)
            LightBrand.SIDANDE_NOR -> sendSidandeNorState(session, light, dim)
            LightBrand.AMARAN_MESH -> sendAmaranState(session, light, dim)
            LightBrand.INKEE_GC -> sendInkeeState(light, dim)
        }
    }

    private fun broadcastInkeeAdv(mfr16: ByteArray, durationMs: Long = 120L) {
        val adv = adapter()?.bluetoothLeAdvertiser ?: return
        activeAdvCb?.let { runCatching { adv.stopAdvertising(it) } }
        val settings = AdvertiseSettings.Builder()
            .setAdvertiseMode(AdvertiseSettings.ADVERTISE_MODE_LOW_LATENCY)
            .setTxPowerLevel(AdvertiseSettings.ADVERTISE_TX_POWER_HIGH)
            .setConnectable(false)
            .setTimeout(durationMs.toInt().coerceIn(50, 500))
            .build()
        val data = AdvertiseData.Builder()
            .setIncludeDeviceName(false)
            .addManufacturerData(BleLightProtocols.InkeeGc.COMPANY_ID, mfr16)
            .build()
        val cb = object : AdvertiseCallback() {}
        activeAdvCb = cb
        runCatching { adv.startAdvertising(settings, data, cb) }
    }

    private fun sendInkeeState(light: BoundLight, dim: Int) {
        if (!light.powerOn) {
            broadcastInkeeAdv(BleLightProtocols.InkeeGc.encodePower(false, seq = inkeeSeq.incrementAndGet() and 0xFF))
            return
        }
        when (light.mode) {
            LightWorkMode.HSI -> broadcastInkeeAdv(
                BleLightProtocols.InkeeGc.encodeHsi(light.hue, light.sat, dim, seq = inkeeSeq.incrementAndGet() and 0xFF)
            )
            else -> {
                broadcastInkeeAdv(BleLightProtocols.InkeeGc.encodeCct(light.cctKelvin, seq = inkeeSeq.incrementAndGet() and 0xFF), 80L)
                pulseScheduler.schedule({
                    broadcastInkeeAdv(BleLightProtocols.InkeeGc.encodeBrightness(dim, seq = inkeeSeq.incrementAndGet() and 0xFF), 100L)
                }, 90L, TimeUnit.MILLISECONDS)
            }
        }
    }

    fun armFlashStandby(light: BoundLight) {
        val session = sessions[light.mac.uppercase()] ?: return
        if (session.state != LightConnState.CONNECTED) return
        val baseDim = light.flashBaseDim.coerceIn(0, 100)
        when (light.brand) {
            LightBrand.GODOX_MESH -> {
                sendGodoxAccess(session, light, BleLightProtocols.GodoxMesh.cmdSmoothness(0))
                val fxArmed = BleLightProtocols.GodoxMesh.cmdFxV3Flash(
                    brightness = light.dim.coerceIn(1, 100).toDouble(),
                    speed = 100,
                    trigger = BleLightProtocols.GodoxMesh.FX_TRIGGER_MANUAL_ARMED,
                    mode = 1,
                    option = 0,
                    optionValue = (light.cctKelvin / 100).coerceIn(18, 100)
                )
                sendGodoxAccess(session, light, fxArmed)
            }
            LightBrand.ZHIYUN_ZYBL -> {
                val prof = BleLightProtocols.ZhiyunZybl.profileForDeviceName(light.name)
                session.enqueueWrite(BleLightProtocols.ZhiyunZybl.cmdCct(light.cctKelvin, zySeq.incrementAndGet(), prof))
                session.enqueueWrite(BleLightProtocols.ZhiyunZybl.cmdBrightness(baseDim.toFloat(), zySeq.incrementAndGet(), prof))
            }
            LightBrand.SIDANDE_SIS -> {
                val gmScale = (light.gm + 50).coerceIn(0, 100)
                session.enqueueWrite(BleLightProtocols.SidandeSis.cmdCct(baseDim, light.cctKelvin, gmScale, light.isLcp))
            }
            LightBrand.SIDANDE_NOR -> {
                BleLightProtocols.SidandeSis.norSetCct(light.cctKelvin).forEach { session.enqueueWrite(it) }
                BleLightProtocols.SidandeSis.norSetBrightness(baseDim, BleLightProtocols.SidandeSis.MODE_CCT)
                    .forEach { session.enqueueWrite(it) }
            }
            LightBrand.AMARAN_MESH -> {
                val gmAmaran = (light.gm / 5).coerceIn(-10, 10)
                sendAmaranAccess(
                    session,
                    light,
                    BleLightProtocols.AmaranMesh.cmdCct(baseDim.toDouble(), light.cctKelvin.coerceIn(2300, 10000), gmAmaran)
                )
            }
            LightBrand.INKEE_GC -> {
                broadcastInkeeAdv(BleLightProtocols.InkeeGc.encodeBrightness(baseDim, seq = inkeeSeq.incrementAndGet() and 0xFF))
            }
        }
    }

    /**
     * 单次爆闪同步脉冲：
     * - FLASH 模式：闪完回到 flashBaseDim (默认 0%)
     * - BOTH 模式：闪完恢复当前常亮状态 (light.dim)
     */
    fun triggerFlashPulse(light: BoundLight, peakDimOverride: Int? = null, cctOverride: Int? = null) {
        val session = sessions[light.mac.uppercase()] ?: return
        if (session.state != LightConnState.CONNECTED) return
        val peak = (peakDimOverride ?: light.dim).coerceIn(10, 100)
        val cct = (cctOverride ?: light.cctKelvin).coerceIn(2300, 10000)
        val pulseMs = light.flashPulseMs.coerceIn(30, 400).toLong()
        val restoreDim = if (light.policy == SyncPolicy.BOTH && light.powerOn) light.dim.coerceIn(0, 100) else light.flashBaseDim.coerceIn(0, 100)

        when (light.brand) {
            LightBrand.GODOX_MESH -> {
                if (light.policy == SyncPolicy.FLASH) {
                    // 优先用神牛硬件 V3 0xF7 单次触发闪光（硬件内部爆闪并自动回暗）
                    val fxFire = BleLightProtocols.GodoxMesh.cmdFxV3Flash(
                        brightness = peak.toDouble(),
                        speed = 100,
                        trigger = BleLightProtocols.GodoxMesh.FX_TRIGGER_MANUAL_FIRE_ONCE,
                        mode = 1,
                        option = 0,
                        optionValue = (cct / 100).coerceIn(18, 100)
                    )
                    sendGodoxAccess(session, light, fxFire)
                } else {
                    sendGodoxAccess(session, light, BleLightProtocols.GodoxMesh.cmdCct(peak.toDouble(), cct, light.gm, light.gm != 0))
                    pulseScheduler.schedule({
                        sendGodoxAccess(session, light, BleLightProtocols.GodoxMesh.cmdCct(restoreDim.toDouble(), cct, light.gm, light.gm != 0))
                    }, pulseMs, TimeUnit.MILLISECONDS)
                }
            }
            LightBrand.ZHIYUN_ZYBL -> {
                val prof = BleLightProtocols.ZhiyunZybl.profileForDeviceName(light.name)
                session.enqueueWrite(BleLightProtocols.ZhiyunZybl.cmdBrightness(peak.toFloat(), zySeq.incrementAndGet(), prof))
                pulseScheduler.schedule({
                    session.enqueueWrite(BleLightProtocols.ZhiyunZybl.cmdBrightness(restoreDim.toFloat(), zySeq.incrementAndGet(), prof))
                }, pulseMs, TimeUnit.MILLISECONDS)
            }
            LightBrand.SIDANDE_SIS -> {
                val gmScale = (light.gm + 50).coerceIn(0, 100)
                session.enqueueWrite(BleLightProtocols.SidandeSis.cmdCct(peak, cct.coerceIn(2500, 9900), gmScale, light.isLcp))
                pulseScheduler.schedule({
                    session.enqueueWrite(BleLightProtocols.SidandeSis.cmdCct(restoreDim, cct.coerceIn(2500, 9900), gmScale, light.isLcp))
                }, pulseMs, TimeUnit.MILLISECONDS)
            }
            LightBrand.SIDANDE_NOR -> {
                BleLightProtocols.SidandeSis.norSetBrightness(peak, BleLightProtocols.SidandeSis.MODE_CCT)
                    .forEach { session.enqueueWrite(it) }
                pulseScheduler.schedule({
                    BleLightProtocols.SidandeSis.norSetBrightness(restoreDim, BleLightProtocols.SidandeSis.MODE_CCT)
                        .forEach { session.enqueueWrite(it) }
                }, pulseMs, TimeUnit.MILLISECONDS)
            }
            LightBrand.AMARAN_MESH -> {
                // 使用 0x8F 纯亮度单包 11B 非分片指令执行极速拉升与回暗
                sendAmaranAccess(session, light, BleLightProtocols.AmaranMesh.cmdBrightness(peak.toDouble()))
                pulseScheduler.schedule({
                    sendAmaranAccess(session, light, BleLightProtocols.AmaranMesh.cmdBrightness(restoreDim.toDouble()))
                }, pulseMs, TimeUnit.MILLISECONDS)
            }
            LightBrand.INKEE_GC -> {
                broadcastInkeeAdv(BleLightProtocols.InkeeGc.encodeBrightness(peak, seq = inkeeSeq.incrementAndGet() and 0xFF), pulseMs)
                pulseScheduler.schedule({
                    broadcastInkeeAdv(BleLightProtocols.InkeeGc.encodeBrightness(restoreDim, seq = inkeeSeq.incrementAndGet() and 0xFF), 100L)
                }, pulseMs, TimeUnit.MILLISECONDS)
            }
        }
    }

    private fun sendGodoxState(session: LightSession, light: BoundLight, dim: Int) {
        if (!light.powerOn) {
            session.lastPowerOn = false
            sendGodoxAccess(session, light, BleLightProtocols.GodoxMesh.cmdPower(false))
            return
        }
        if (!session.lastPowerOn) {
            session.lastPowerOn = true
            sendGodoxAccess(session, light, BleLightProtocols.GodoxMesh.cmdPower(true))
        }
        val frame = when (light.mode) {
            LightWorkMode.CCT -> BleLightProtocols.GodoxMesh.cmdCct(dim.toDouble(), light.cctKelvin, light.gm, light.gm != 0)
            LightWorkMode.HSI -> BleLightProtocols.GodoxMesh.cmdHsi(dim.toDouble(), light.hue, light.sat)
            LightWorkMode.FX -> BleLightProtocols.GodoxMesh.cmdFxV2(dim, (light.fxGrp - 1).coerceAtLeast(0), light.fxSub)
        }
        sendGodoxAccess(session, light, frame)
    }

    private fun sendGodoxAccess(session: LightSession, light: BoundLight, vendorFrame: ByteArray) {
        val ctx = appCtx ?: return
        val netKey = runCatching { BleLightProtocols.hexToBytes(light.meshNetKeyHex) }
            .getOrNull()?.takeIf { it.size == 16 } ?: BleLightProtocols.GodoxMesh.TELINK_DEFAULT_NET_KEY
        val appKey = runCatching { BleLightProtocols.hexToBytes(light.meshAppKeyHex) }
            .getOrNull()?.takeIf { it.size == 16 } ?: BleLightProtocols.GodoxMesh.TELINK_DEFAULT_APP_KEY
        val acc = BleLightProtocols.GodoxMesh.wrapAccessPayload(vendorFrame)
        val segCount = if (acc.size <= 11) 1 else ((acc.size + 4 + 11) / 12)
        val seq = Prefs.nextMeshSeq(ctx, segCount)
        val pdus = BleLightProtocols.GodoxMesh.meshPackProxyPdus(
            accessPayload = acc,
            netKey = netKey,
            appKey = appKey,
            ivIndex = light.meshIvIndex,
            seq = seq,
            src = 0x0001,
            dst = light.meshDstAddr,
            ttl = 10
        )
        pdus.forEach { session.enqueueWrite(it) }
    }

    private fun sendZhiyunState(session: LightSession, light: BoundLight, dim: Int) {
        val prof = BleLightProtocols.ZhiyunZybl.profileForDeviceName(light.name)
        when (light.mode) {
            LightWorkMode.CCT -> {
                session.enqueueWrite(BleLightProtocols.ZhiyunZybl.cmdCct(light.cctKelvin, zySeq.incrementAndGet(), prof))
                session.enqueueWrite(BleLightProtocols.ZhiyunZybl.cmdBrightness(dim.toFloat(), zySeq.incrementAndGet(), prof))
            }
            LightWorkMode.HSI -> {
                session.enqueueWrite(BleLightProtocols.ZhiyunZybl.cmdHsi(light.hue.toFloat(), light.sat.toFloat(), dim, zySeq.incrementAndGet(), prof))
            }
            LightWorkMode.FX -> {
                session.enqueueWrite(BleLightProtocols.ZhiyunZybl.cmdNativeFxMode(light.fxGrp.coerceAtLeast(0), zySeq.incrementAndGet()))
                session.enqueueWrite(BleLightProtocols.ZhiyunZybl.cmdBrightness(dim.toFloat(), zySeq.incrementAndGet(), prof))
            }
        }
    }

    private fun sendSidandeSisState(session: LightSession, light: BoundLight, dim: Int) {
        val gmScale = (light.gm + 50).coerceIn(0, 100)
        val frame = when (light.mode) {
            LightWorkMode.CCT -> BleLightProtocols.SidandeSis.cmdCct(dim, light.cctKelvin, gmScale, light.isLcp)
            LightWorkMode.HSI -> BleLightProtocols.SidandeSis.cmdHsi(dim, light.hue, light.sat, light.isLcp)
            LightWorkMode.FX -> BleLightProtocols.SidandeSis.cmdFx(dim, light.fxGrp.coerceIn(1, 9), light.fxSub.coerceIn(1, 4), light.isLcp)
        }
        session.enqueueWrite(frame)
    }

    private fun sendSidandeNorState(session: LightSession, light: BoundLight, dim: Int) {
        val devMode = when (light.mode) {
            LightWorkMode.CCT -> BleLightProtocols.SidandeSis.MODE_CCT
            LightWorkMode.HSI -> BleLightProtocols.SidandeSis.MODE_HSI
            LightWorkMode.FX -> BleLightProtocols.SidandeSis.MODE_FX
        }
        BleLightProtocols.SidandeSis.norSetBrightness(dim, devMode).forEach { session.enqueueWrite(it) }
        when (light.mode) {
            LightWorkMode.CCT -> BleLightProtocols.SidandeSis.norSetCct(light.cctKelvin).forEach { session.enqueueWrite(it) }
            LightWorkMode.HSI -> {
                BleLightProtocols.SidandeSis.norSetHue(light.hue).forEach { session.enqueueWrite(it) }
                BleLightProtocols.SidandeSis.norSetSaturation(light.sat).forEach { session.enqueueWrite(it) }
            }
            LightWorkMode.FX -> {
                session.enqueueWrite(BleLightProtocols.SidandeSis.norPackFrame(BleLightProtocols.SidandeSis.NOR_CMD_SUB_SELECT, light.fxGrp.toLong()))
                session.enqueueWrite(BleLightProtocols.SidandeSis.norPackFrame(BleLightProtocols.SidandeSis.NOR_CMD_SUB_VALUE, light.fxSub.toLong()))
            }
        }
    }

    private fun sendAmaranState(session: LightSession, light: BoundLight, dim: Int) {
        if (!light.powerOn) {
            session.lastPowerOn = false
            sendAmaranAccess(session, light, BleLightProtocols.AmaranMesh.cmdPower(false))
            return
        }
        if (!session.lastPowerOn) {
            session.lastPowerOn = true
            sendAmaranAccess(session, light, BleLightProtocols.AmaranMesh.cmdPower(true))
        }
        val gmAmaran = (light.gm / 5).coerceIn(-10, 10)
        val telink10b = when (light.mode) {
            LightWorkMode.CCT -> BleLightProtocols.AmaranMesh.cmdCct(dim.toDouble(), light.cctKelvin.coerceIn(2300, 10000), gmAmaran)
            LightWorkMode.HSI -> BleLightProtocols.AmaranMesh.cmdHsi(dim.toDouble(), light.hue, light.sat)
            LightWorkMode.FX -> BleLightProtocols.AmaranMesh.cmdCct(dim.toDouble(), light.cctKelvin.coerceIn(2300, 10000), 0)
        }
        sendAmaranAccess(session, light, telink10b)
    }

    private fun resolveAmaranNetKey(light: BoundLight?): ByteArray =
        light?.let {
            runCatching { BleLightProtocols.hexToBytes(it.meshNetKeyHex) }
                .getOrNull()?.takeIf { bytes -> bytes.size == 16 }
        } ?: BleLightProtocols.AmaranMesh.DEMO_NET_KEY

    private fun resolveAmaranAppKey(light: BoundLight?): ByteArray =
        light?.let {
            runCatching { BleLightProtocols.hexToBytes(it.meshAppKeyHex) }
                .getOrNull()?.takeIf { bytes -> bytes.size == 16 }
        } ?: BleLightProtocols.AmaranMesh.DEMO_APP_KEY

    private fun sendAmaranProxyHandshake(session: LightSession, light: BoundLight?, ivIndex: Int) {
        val ctx = appCtx ?: return
        val netKey = resolveAmaranNetKey(light)
        val seq = Prefs.nextMeshSeq(ctx, 2)
        val pdus = BleLightProtocols.AmaranMesh.buildProxyHandshakePdus(
            netKey = netKey,
            ivIndex = ivIndex,
            seqStart = seq,
            src = BleLightProtocols.AmaranMesh.LOCAL_SRC
        )
        pdus.forEach { session.enqueueWrite(it) }
        session.proxyHandshakeSent = true
        session.handshakeNetKeyHex = light?.meshNetKeyHex ?: ""
        session.handshakeIvIndex = ivIndex
    }

    private fun sendAmaranAccess(session: LightSession, light: BoundLight, telink10b: ByteArray) {
        val ctx = appCtx ?: return
        val netKey = resolveAmaranNetKey(light)
        val appKey = resolveAmaranAppKey(light)
        val ivIndex = session.liveIvIndex ?: light.meshIvIndex
        if (!session.proxyHandshakeSent ||
            session.handshakeNetKeyHex != light.meshNetKeyHex ||
            session.handshakeIvIndex != ivIndex
        ) {
            sendAmaranProxyHandshake(session, light, ivIndex)
        }
        val seq = Prefs.nextMeshSeq(ctx, 1)
        val pdu = BleLightProtocols.AmaranMesh.packProxyPdu(
            telink10b = telink10b,
            netKey = netKey,
            appKey = appKey,
            ivIndex = ivIndex,
            seq = seq,
            src = BleLightProtocols.AmaranMesh.LOCAL_SRC,
            dst = light.meshDstAddr,
            ttl = BleLightProtocols.AmaranMesh.DEFAULT_TTL
        )
        session.enqueueWrite(pdu)
    }

    // =========================================================================
    // 单灯 GATT 会话与串行写队列
    // =========================================================================

    private class LightSession(
        val mac: String,
        val name: String,
        val brand: LightBrand,
        val isLcp: Boolean
    ) {
        @Volatile
        var state: LightConnState = LightConnState.DISCONNECTED

        @Volatile
        var lastPowerOn: Boolean = true

        @Volatile
        var liveIvIndex: Int? = null

        @Volatile
        var proxyHandshakeSent: Boolean = false

        @Volatile
        var handshakeNetKeyHex: String = ""

        @Volatile
        var handshakeIvIndex: Int = 0

        var gatt: BluetoothGatt? = null
        private var writeChar: BluetoothGattCharacteristic? = null
        private val writeQueue = ConcurrentLinkedQueue<ByteArray>()
        private val writing = AtomicBoolean(false)

        private fun handleNotify(value: ByteArray) {
            if (brand != LightBrand.AMARAN_MESH) return
            val parsedIv = BleLightProtocols.AmaranMesh.parseIvIndexFromProxy(value) ?: return
            if (liveIvIndex != parsedIv) {
                liveIvIndex = parsedIv
                val bound = LightSynergyEngine.getBoundLights().firstOrNull { it.mac.equals(mac, ignoreCase = true) }
                sendAmaranProxyHandshake(this, bound, parsedIv)
            }
        }

        val callback = object : BluetoothGattCallback() {
            override fun onConnectionStateChange(g: BluetoothGatt, status: Int, newState: Int) {
                if (newState == BluetoothProfile.STATE_CONNECTED) {
                    val wantMtu = if (brand == LightBrand.SIDANDE_SIS) 512 else 247
                    val req = runCatching { g.requestMtu(wantMtu) }.getOrDefault(false)
                    if (!req) g.discoverServices()
                } else if (newState == BluetoothProfile.STATE_DISCONNECTED) {
                    state = LightConnState.DISCONNECTED
                    writeChar = null
                    writeQueue.clear()
                    writing.set(false)
                    proxyHandshakeSent = false
                    liveIvIndex = null
                    runCatching { g.close() }
                    notifyChanged()
                }
            }

            override fun onMtuChanged(g: BluetoothGatt, mtu: Int, status: Int) {
                g.discoverServices()
            }

            override fun onServicesDiscovered(g: BluetoothGatt, status: Int) {
                if (status != BluetoothGatt.GATT_SUCCESS) {
                    state = LightConnState.DISCONNECTED
                    notifyChanged()
                    return
                }
                val (svcUuid, wrUuid, nfUuid) = when (brand) {
                    LightBrand.GODOX_MESH -> Triple(
                        BleLightProtocols.GodoxMesh.UUID_PROXY_SERVICE,
                        BleLightProtocols.GodoxMesh.UUID_PROXY_DATA_IN,
                        BleLightProtocols.GodoxMesh.UUID_PROXY_DATA_OUT
                    )
                    LightBrand.ZHIYUN_ZYBL -> Triple(
                        BleLightProtocols.ZhiyunZybl.UUID_SERVICE,
                        BleLightProtocols.ZhiyunZybl.UUID_WRITE,
                        BleLightProtocols.ZhiyunZybl.UUID_NOTIFY
                    )
                    LightBrand.SIDANDE_SIS -> Triple(
                        BleLightProtocols.SidandeSis.UUID_SIS_SERVICE,
                        BleLightProtocols.SidandeSis.UUID_SIS_WRITE,
                        BleLightProtocols.SidandeSis.UUID_SIS_NOTIFY
                    )
                    LightBrand.SIDANDE_NOR -> Triple(
                        BleLightProtocols.SidandeSis.UUID_NOR_SERVICE,
                        BleLightProtocols.SidandeSis.UUID_NOR_WRITE,
                        BleLightProtocols.SidandeSis.UUID_NOR_NOTIFY
                    )
                    LightBrand.AMARAN_MESH -> Triple(
                        BleLightProtocols.AmaranMesh.UUID_PROXY_SERVICE,
                        BleLightProtocols.AmaranMesh.UUID_PROXY_DATA_IN,
                        BleLightProtocols.AmaranMesh.UUID_PROXY_DATA_OUT
                    )
                    LightBrand.INKEE_GC -> return
                }

                val svc = g.getService(svcUuid)
                writeChar = svc?.getCharacteristic(wrUuid)
                val notifyChar = svc?.getCharacteristic(nfUuid)
                if (notifyChar != null) {
                    g.setCharacteristicNotification(notifyChar, true)
                    val cccd = notifyChar.getDescriptor(TriggerProtocol.UUID_CCCD)
                    if (cccd != null) {
                        writeDescriptorCompat(g, cccd, BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE)
                    }
                }
                if (writeChar != null) {
                    state = LightConnState.CONNECTED
                    notifyChanged()
                    if (brand == LightBrand.AMARAN_MESH) {
                        val bound = LightSynergyEngine.getBoundLights()
                            .firstOrNull { it.mac.equals(mac, ignoreCase = true) }
                        val iv = liveIvIndex ?: bound?.meshIvIndex ?: 0
                        sendAmaranProxyHandshake(this@LightSession, bound, iv)
                    }
                    drainQueue()
                } else {
                    state = LightConnState.DISCONNECTED
                    notifyChanged()
                }
            }

            override fun onCharacteristicChanged(
                g: BluetoothGatt,
                c: BluetoothGattCharacteristic,
                value: ByteArray
            ) {
                handleNotify(value)
            }

            @Deprecated("Deprecated in Java")
            override fun onCharacteristicChanged(g: BluetoothGatt, c: BluetoothGattCharacteristic) {
                @Suppress("DEPRECATION")
                val v = c.value ?: return
                handleNotify(v)
            }

            override fun onCharacteristicWrite(g: BluetoothGatt, c: BluetoothGattCharacteristic, status: Int) {
                writing.set(false)
                drainQueue()
            }
        }

        fun enqueueWrite(payload: ByteArray) {
            if (writeQueue.size > 24) writeQueue.poll() // 防止高频滑动时队列积压
            writeQueue.offer(payload)
            drainQueue()
        }

        private fun drainQueue() {
            val g = gatt ?: return
            val ch = writeChar ?: return
            if (!writing.compareAndSet(false, true)) return
            val next = writeQueue.poll()
            if (next == null) {
                writing.set(false)
                return
            }
            val writeType = if ((ch.properties and BluetoothGattCharacteristic.PROPERTY_WRITE_NO_RESPONSE) != 0) {
                BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE
            } else {
                BluetoothGattCharacteristic.WRITE_TYPE_DEFAULT
            }
            val ok = runCatching {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    g.writeCharacteristic(ch, next, writeType) == android.bluetooth.BluetoothStatusCodes.SUCCESS
                } else {
                    @Suppress("DEPRECATION")
                    ch.writeType = writeType
                    @Suppress("DEPRECATION")
                    ch.value = next
                    @Suppress("DEPRECATION")
                    g.writeCharacteristic(ch)
                }
            }.getOrDefault(false)

            if (!ok) {
                writing.set(false)
                mainHandler.postDelayed({ drainQueue() }, 25L)
            } else if (writeType == BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE) {
                // 部分手机 WRITE_NO_RESPONSE 回调快或缺失，20ms 兜底推进
                mainHandler.postDelayed({
                    if (writing.compareAndSet(true, false)) drainQueue()
                }, 22L)
            }
        }

        fun close() {
            state = LightConnState.DISCONNECTED
            writeQueue.clear()
            writing.set(false)
            proxyHandshakeSent = false
            liveIvIndex = null
            runCatching { gatt?.disconnect() }
            runCatching { gatt?.close() }
            gatt = null
            writeChar = null
        }

        private fun writeDescriptorCompat(g: BluetoothGatt, d: BluetoothGattDescriptor, value: ByteArray) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                g.writeDescriptor(d, value)
            } else {
                @Suppress("DEPRECATION")
                d.value = value
                @Suppress("DEPRECATION")
                g.writeDescriptor(d)
            }
        }
    }
}
