package io.github.shengmojiaogexing.openflasher

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.OpenableColumns
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.CheckBox
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.Switch
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * OpenFlash 刷机台（Android USB-C OTG G1 / G2 / G3 三代合一防变砖刷固件工具）。
 */
class MainActivity : AppCompatActivity() {

    companion object {
        private const val ACTION_USB_PERMISSION = "io.github.shengmojiaogexing.openflasher.USB_PERMISSION"
        private const val COLOR_BG = 0xFF0B1018.toInt()
        private const val COLOR_CARD = 0xFF131B27.toInt()
        private const val COLOR_BORDER = 0xFF233044.toInt()
        private const val COLOR_TEXT = 0xFFE6EEF8.toInt()
        private const val COLOR_SUB = 0xFF94A3B8.toInt()
        private const val COLOR_ACCENT = 0xFF38BDF8.toInt()
        private const val COLOR_OK = 0xFF34D399.toInt()
        private const val COLOR_WARN = 0xFFFBBF24.toInt()
        private const val COLOR_BAD = 0xFFF87171.toInt()
    }

    private lateinit var usbManager: UsbManager
    private val worker = Executors.newSingleThreadExecutor()
    private val flashing = AtomicBoolean(false)
    private val cancelRequested = AtomicBoolean(false)

    private var currentDevice: GodoxUsbDeviceInfo? = null
    private var currentFirmware: FirmwareProbe.FirmwareInfo? = null

    // UI refs
    private lateinit var tvUsbBadge: TextView
    private lateinit var tvUsbDetail: TextView
    private lateinit var btnScanUsb: Button
    private lateinit var tvFwBadge: TextView
    private lateinit var tvFwDetail: TextView
    private lateinit var btnPickFw: Button
    private lateinit var tvSafetyBanner: TextView
    private lateinit var cbManualConfirm: CheckBox
    private lateinit var swVerify: Switch
    private lateinit var swDryRun: Switch
    private lateinit var pbProgress: ProgressBar
    private lateinit var tvStage: TextView
    private lateinit var btnFlash: Button
    private lateinit var btnCancel: Button
    private lateinit var tvLog: TextView
    private lateinit var svLog: ScrollView

    private val timeFmt = SimpleDateFormat("HH:mm:ss", Locale.US)

    private val pickFirmwareLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri: Uri? ->
        if (uri != null) loadFirmwareFromUri(uri)
    }

    private val usbReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            when (intent.action) {
                ACTION_USB_PERMISSION -> {
                    val dev = getParcelableUsbDevice(intent)
                    val granted = intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)
                    if (granted && dev != null) {
                        appendLog("已获取 USB OTG 权限: ${dev.deviceName}")
                        scanUsbDevices(requestPermissionIfMissing = false)
                    } else {
                        appendLog("用户拒绝了 USB OTG 访问权限")
                    }
                }
                UsbManager.ACTION_USB_DEVICE_ATTACHED -> {
                    appendLog("检测到 USB OTG 设备接入，自动扫描中...")
                    scanUsbDevices(requestPermissionIfMissing = true)
                }
                UsbManager.ACTION_USB_DEVICE_DETACHED -> {
                    appendLog("USB OTG 设备已断开")
                    if (!flashing.get()) {
                        currentDevice = null
                        refreshUiState()
                    }
                }
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun getParcelableUsbDevice(intent: Intent): UsbDevice? =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            intent.getParcelableExtra(UsbManager.EXTRA_DEVICE, UsbDevice::class.java)
        } else {
            intent.getParcelableExtra(UsbManager.EXTRA_DEVICE)
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        usbManager = getSystemService(Context.USB_SERVICE) as UsbManager
        setContentView(buildContentView())

        val filter = IntentFilter().apply {
            addAction(ACTION_USB_PERMISSION)
            addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED)
            addAction(UsbManager.ACTION_USB_DEVICE_DETACHED)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver(usbReceiver, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            @Suppress("UnspecifiedRegisterReceiverFlag")
            registerReceiver(usbReceiver, filter)
        }

        appendLog("OpenFlash 刷机台 v1.0.0 就绪（支持神牛 G1 / G2 / G3 USB-C OTG 直刷）")
        scanUsbDevices(requestPermissionIfMissing = true)
    }

    override fun onDestroy() {
        runCatching { unregisterReceiver(usbReceiver) }
        worker.shutdownNow()
        super.onDestroy()
    }

    private fun dp(v: Int): Int =
        TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics).toInt()

    private fun makeCardBg(strokeColor: Int = COLOR_BORDER, fillColor: Int = COLOR_CARD, radiusDp: Int = 14): GradientDrawable =
        GradientDrawable().apply {
            setColor(fillColor)
            setStroke(dp(1), strokeColor)
            cornerRadius = dp(radiusDp).toFloat()
        }

    private fun makePill(text: String, bgColor: Int, textColor: Int = COLOR_TEXT): TextView =
        TextView(this).apply {
            this.text = text
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            setTypeface(Typeface.DEFAULT_BOLD)
            setTextColor(textColor)
            setPadding(dp(10), dp(4), dp(10), dp(4))
            background = GradientDrawable().apply {
                setColor(bgColor)
                cornerRadius = dp(99).toFloat()
            }
        }

    private fun makeButton(label: String, bgColor: Int, textColor: Int = COLOR_BG): Button =
        Button(this).apply {
            text = label
            isAllCaps = false
            setTextColor(textColor)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 14f)
            setTypeface(Typeface.DEFAULT_BOLD)
            background = GradientDrawable().apply {
                setColor(bgColor)
                cornerRadius = dp(10).toFloat()
            }
            setPadding(dp(14), dp(10), dp(14), dp(10))
        }

    private fun makeCard(title: String, badge: TextView? = null): LinearLayout {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = makeCardBg()
            setPadding(dp(14), dp(12), dp(14), dp(14))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(12) }
        }
        val hdr = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(8) }
        }
        val tvTitle = TextView(this).apply {
            text = title
            setTextColor(COLOR_TEXT)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
            setTypeface(Typeface.DEFAULT_BOLD)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        hdr.addView(tvTitle)
        if (badge != null) hdr.addView(badge)
        card.addView(hdr)
        return card
    }

    private fun buildContentView(): View {
        val outer = ScrollView(this).apply {
            setBackgroundColor(COLOR_BG)
            isFillViewport = true
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), dp(16), dp(14), dp(24))
        }
        outer.addView(root)

        // Header
        root.addView(TextView(this).apply {
            text = "OpenFlash 手机刷机台"
            setTextColor(COLOR_TEXT)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 21f)
            setTypeface(Typeface.DEFAULT_BOLD)
        })
        root.addView(TextView(this).apply {
            text = "神牛全系闪光灯 / 引闪器 USB-C OTG 直刷（G1 .fri · G2 .dfu · G3 .bin/.zip）"
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12.5f)
            setPadding(0, dp(2), 0, dp(14))
        })

        // Card 1: USB OTG 设备
        tvUsbBadge = makePill("未连接", 0xFF334155.toInt(), COLOR_TEXT)
        val usbCard = makeCard("1. USB-C OTG 设备检测", tvUsbBadge)
        tvUsbDetail = TextView(this).apply {
            text = "请用 USB-C OTG 数据线连接已进入升级模式的闪光灯/引闪器（部分设备需拆下电池）。"
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setPadding(0, 0, 0, dp(10))
        }
        usbCard.addView(tvUsbDetail)
        btnScanUsb = makeButton("重新扫描 USB 设备 & A0 探测", 0xFF1E293B.toInt(), COLOR_ACCENT).apply {
            setOnClickListener { scanUsbDevices(requestPermissionIfMissing = true) }
        }
        usbCard.addView(btnScanUsb)
        root.addView(usbCard)

        // Card 2: 固件文件
        tvFwBadge = makePill("未选择", 0xFF334155.toInt(), COLOR_TEXT)
        val fwCard = makeCard("2. 固件选择与防砖预检", tvFwBadge)
        tvFwDetail = TextView(this).apply {
            text = "支持直接导入 .bin / .dfu / .fri 或官方 .zip 压缩包，自动校验 MD5 / CRC32 / ARM 向量表。"
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setPadding(0, 0, 0, dp(10))
        }
        fwCard.addView(tvFwDetail)
        btnPickFw = makeButton("选择固件文件 (.bin / .dfu / .fri / .zip)", 0xFF1E293B.toInt(), COLOR_ACCENT).apply {
            setOnClickListener {
                pickFirmwareLauncher.launch(arrayOf("*/*"))
            }
        }
        fwCard.addView(btnPickFw)
        root.addView(fwCard)

        // Card 3: 防变砖联锁 & 刷写控制
        val flashCard = makeCard("3. 防变砖联锁与一键刷写")
        tvSafetyBanner = TextView(this).apply {
            text = "等待连接 USB 设备并选择固件..."
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setPadding(dp(10), dp(8), dp(10), dp(8))
            background = makeCardBg(COLOR_BORDER, 0xFF0F172A.toInt(), 10)
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(10) }
        }
        flashCard.addView(tvSafetyBanner)

        cbManualConfirm = CheckBox(this).apply {
            text = "我已人工核对机身型号与卡口，确认与所选固件完全一致"
            setTextColor(COLOR_WARN)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            visibility = View.GONE
            setOnCheckedChangeListener { _, _ -> refreshUiState() }
        }
        flashCard.addView(cbManualConfirm)

        val optsRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { topMargin = dp(4); bottomMargin = dp(10) }
        }
        swVerify = Switch(this).apply {
            text = "G1/G2 回读校验  "
            isChecked = true
            setTextColor(COLOR_TEXT)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
        }
        swDryRun = Switch(this).apply {
            text = "模拟演练(不写硬件)"
            isChecked = false
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 13f)
            setOnCheckedChangeListener { _, _ -> refreshUiState() }
        }
        optsRow.addView(swVerify)
        optsRow.addView(swDryRun)
        flashCard.addView(optsRow)

        tvStage = TextView(this).apply {
            text = "待命"
            setTextColor(COLOR_SUB)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12.5f)
            setPadding(0, 0, 0, dp(4))
        }
        flashCard.addView(tvStage)

        pbProgress = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 1000
            progress = 0
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                dp(10)
            ).apply { bottomMargin = dp(12) }
        }
        flashCard.addView(pbProgress)

        val btnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        btnFlash = makeButton("开始刷入固件", COLOR_OK, COLOR_BG).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginEnd = dp(8)
            }
            setOnClickListener { startFlashing() }
        }
        btnCancel = makeButton("中止", 0xFF3F1D24.toInt(), COLOR_BAD).apply {
            isEnabled = false
            setOnClickListener {
                cancelRequested.set(true)
                appendLog("已请求中止刷写...")
            }
        }
        btnRow.addView(btnFlash)
        btnRow.addView(btnCancel)
        flashCard.addView(btnRow)
        root.addView(flashCard)

        // Card 4: 实时刷写日志
        val logCard = makeCard("刷写日志")
        svLog = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                dp(190)
            )
            background = makeCardBg(COLOR_BORDER, 0xFF070B12.toInt(), 8)
            setPadding(dp(8), dp(6), dp(8), dp(6))
        }
        tvLog = TextView(this).apply {
            setTextColor(0xFFCBD5E1.toInt())
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 11.5f)
            typeface = Typeface.MONOSPACE
            setTextIsSelectable(true)
        }
        svLog.addView(tvLog)
        logCard.addView(svLog)
        root.addView(logCard)

        refreshUiState()
        return outer
    }

    private fun appendLog(msg: String) {
        val line = "[${timeFmt.format(Date())}] $msg\n"
        runOnUiThread {
            tvLog.append(line)
            svLog.post { svLog.fullScroll(View.FOCUS_DOWN) }
        }
    }

    private fun requestUsbPermission(device: UsbDevice) {
        val flags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE
        } else {
            PendingIntent.FLAG_UPDATE_CURRENT
        }
        val pi = PendingIntent.getBroadcast(
            this,
            0,
            Intent(ACTION_USB_PERMISSION).setPackage(packageName),
            flags
        )
        usbManager.requestPermission(device, pi)
    }

    private fun scanUsbDevices(requestPermissionIfMissing: Boolean) {
        if (flashing.get()) return
        val list = usbManager.deviceList.values.mapNotNull { dev ->
            GodoxUsbCatalog.classify(dev)
        }
        if (list.isEmpty()) {
            currentDevice = null
            appendLog("未检测到神牛 G1/G2/G3 USB 设备（请确认手机已开启 OTG 供电且设备已进入升级模式）")
            refreshUiState()
            return
        }
        val first = list.first()
        val usbDev = first.usbDevice!!
        if (!usbManager.hasPermission(usbDev)) {
            currentDevice = first
            appendLog("发现 ${first.displayTitle()}，正在申请 Android USB 权限...")
            refreshUiState()
            if (requestPermissionIfMissing) requestUsbPermission(usbDev)
            return
        }

        // 若是 G3，在后台执行实时 A0 -> A1 握手识别硬件自报 ID
        if (first.protocol == "G3") {
            appendLog("已发现 G3 HID 设备 (${first.vidPidHex})，正在执行 A0 握手探测 V2.0 硬件 ID...")
            worker.execute {
                val probed = try {
                    AndroidHidTransport(usbManager, usbDev).use { hid ->
                        val (isV2, devId) = G3Flasher.probeDevice(hid, timeoutMs = 480, retries = 2)
                        first.copy(g3V2 = isV2, g3DeviceId = devId)
                    }
                } catch (e: Throwable) {
                    appendLog("G3 A0 探测异常: ${e.message}")
                    first
                }
                runOnUiThread {
                    currentDevice = probed
                    cbManualConfirm.isChecked = false
                    appendLog(
                        if (probed.g3V2) "探测结果：G3 V2.0 硬件直报 ID = '${probed.g3DeviceId}'"
                        else "探测结果：G3 Legacy（底层不上报具体型号，开刷前需人工核对型号）"
                    )
                    refreshUiState()
                }
            }
        } else {
            currentDevice = first
            cbManualConfirm.isChecked = false
            appendLog("已连接 ${first.displayTitle()}")
            refreshUiState()
        }
    }

    private fun queryDisplayName(uri: Uri): String {
        contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) {
                val name = c.getString(0)
                if (!TextUtils.isEmpty(name)) return name
            }
        }
        return uri.lastPathSegment?.substringAfterLast('/') ?: "firmware.bin"
    }

    private fun loadFirmwareFromUri(uri: Uri) {
        val fname = queryDisplayName(uri)
        appendLog("正在解析固件: $fname ...")
        worker.execute {
            try {
                val bytes = contentResolver.openInputStream(uri)?.use { it.readBytes() }
                    ?: throw IllegalStateException("无法读取所选文件")
                if (bytes.size > 16 * 1024 * 1024) {
                    throw IllegalArgumentException("文件体积超过 16MB 上限")
                }
                val info = FirmwareProbe.inspect(bytes, fname)
                runOnUiThread {
                    currentFirmware = info
                    cbManualConfirm.isChecked = false
                    appendLog(
                        "固件解析完成: ${info.filename} | 协议=${info.protocol} (${info.formatId}) | " +
                            "载荷=${info.payloadSize}B | valid=${info.valid}"
                    )
                    if (info.g3ContainerName.isNotEmpty()) {
                        appendLog("G3 V2.0 容器内嵌名: ${info.g3ContainerName}")
                    }
                    info.warnings.forEach { appendLog("警告: $it") }
                    info.errors.forEach { appendLog("错误: $it") }
                    refreshUiState()
                }
            } catch (e: Throwable) {
                appendLog("固件解析失败: ${e.message}")
            }
        }
    }

    private data class SafetyCheck(
        val canFlash: Boolean,
        val needManualConfirm: Boolean,
        val bannerText: String,
        val bannerColor: Int
    )

    private fun evaluateSafety(): SafetyCheck {
        val fw = currentFirmware
        val dryRun = swDryRun.isChecked
        val dev = currentDevice

        if (fw == null) {
            return SafetyCheck(false, false, "请先选择需要刷入的固件文件（.bin / .dfu / .fri / .zip）。", COLOR_SUB)
        }
        if (!fw.valid) {
            return SafetyCheck(false, false, "固件校验未通过：${fw.errors.joinToString("；")}", COLOR_BAD)
        }
        if (dryRun) {
            return SafetyCheck(true, false, "模拟演练模式已开启：将完整演练 ${fw.protocol} 协议流程，不向真实硬件写入任何数据。", COLOR_ACCENT)
        }
        if (dev == null) {
            return SafetyCheck(false, false, "未检测到已连接的 ${fw.protocol} USB OTG 设备。", COLOR_WARN)
        }
        val usbDev = dev.usbDevice
        if (usbDev != null && !usbManager.hasPermission(usbDev)) {
            return SafetyCheck(false, false, "已发现 ${dev.displayTitle()}，但尚未授予 USB 权限，请点上方重新扫描授权。", COLOR_WARN)
        }
        // 1. 严禁跨代刷写（G1/G2/G3 绝不放行）
        if (dev.protocol != fw.protocol) {
            return SafetyCheck(
                false, false,
                "跨代协议冲突（严禁刷写）：硬件是 ${dev.protocol} (${dev.vidPidHex})，固件是 ${fw.protocol} (${fw.formatId})！",
                COLOR_BAD
            )
        }
        // 2. G1 PID (atxmega128b1 vs atxmega128a1u) 强核验
        if (dev.protocol == "G1" && fw.expectedPid != null && dev.pid != fw.expectedPid) {
            return SafetyCheck(
                false, false,
                "G1 芯片架构不匹配：硬件 PID=0x${dev.pid.toString(16)}，固件期望 0x${fw.expectedPid.toString(16)} (${fw.targetMcu})，已禁止写入防变砖！",
                COLOR_BAD
            )
        }
        // 3. G3 V2.0 硬件自报 ID 严格主干匹配
        if (dev.protocol == "G3") {
            if (dev.g3V2) {
                if (dev.g3DeviceId.isNotEmpty() && FirmwareProbe.g3DeviceIdMatchesFirmware(dev.g3DeviceId, fw)) {
                    return SafetyCheck(
                        true, false,
                        "防变砖校验通过：G3 V2.0 硬件直报 '${dev.g3DeviceId}' 与固件 '${fw.g3ContainerName.ifEmpty { fw.filename }}' 精确匹配！",
                        COLOR_OK
                    )
                }
                return SafetyCheck(
                    false, false,
                    "型号不匹配（已防砖拦截）：G3 V2.0 硬件直报 '${dev.g3DeviceId.ifEmpty { "未知" }}'，与所选固件 '${fw.g3ContainerName.ifEmpty { fw.filename }}' 冲突！",
                    COLOR_BAD
                )
            } else if (fw.g3IsV2Container) {
                return SafetyCheck(
                    false, false,
                    "协议降级拦截：所选固件为 G3 V2.0 容器，但当前设备未响应 V2.0 握手（表现为 Legacy），已阻止写入！",
                    COLOR_BAD
                )
            }
        }
        // 4. G1 / G2 / G3 Legacy 底层不上报具体机身型号，必须勾选人工确认
        val ok = cbManualConfirm.isChecked
        return SafetyCheck(
            canFlash = ok,
            needManualConfirm = true,
            bannerText = if (ok) {
                "已人工确认型号与卡口一致，可以开始刷入 ${fw.protocol} 固件。"
            } else {
                "${dev.protocol} 底层不上报机身型号/卡口，请仔细核对「${fw.filename}」与机身完全一致后勾选下方确认框。"
            },
            bannerColor = if (ok) COLOR_OK else COLOR_WARN
        )
    }

    private fun refreshUiState() {
        val dev = currentDevice
        if (dev == null) {
            tvUsbBadge.text = "未连接"
            (tvUsbBadge.background as GradientDrawable).setColor(0xFF334155.toInt())
            tvUsbDetail.text = "请用 USB-C OTG 线连接已进入升级模式的闪光灯 / 引闪器。"
        } else {
            val hasPerm = dev.usbDevice?.let { usbManager.hasPermission(it) } ?: true
            tvUsbBadge.text = if (hasPerm) dev.protocol else "待授权"
            (tvUsbBadge.background as GradientDrawable).setColor(if (hasPerm) 0xFF065F46.toInt() else 0xFF92400E.toInt())
            tvUsbDetail.text = buildString {
                append(dev.displayTitle())
                append("\n设备路径: ${dev.deviceName}")
                if (!hasPerm) append("\n状态: 等待授予 USB OTG 访问权限")
            }
        }

        val fw = currentFirmware
        if (fw == null) {
            tvFwBadge.text = "未选择"
            (tvFwBadge.background as GradientDrawable).setColor(0xFF334155.toInt())
            tvFwDetail.text = "支持直接导入 .bin / .dfu / .fri 或官方 .zip 压缩包。"
        } else {
            tvFwBadge.text = if (fw.valid) "${fw.protocol} · 有效" else "校验失败"
            (tvFwBadge.background as GradientDrawable).setColor(if (fw.valid) 0xFF065F46.toInt() else 0xFF7F1D1D.toInt())
            tvFwDetail.text = buildString {
                append("文件: ${fw.filename}")
                if (fw.fromZip) append("（提取自 ZIP: ${fw.zipMember}）")
                append("\n协议: ${fw.protocol} (${fw.formatId}) · 载荷: ${fw.payloadSize} 字节")
                if (fw.modelHint.isNotEmpty()) append("\n识别型号: ${fw.modelHint}")
                if (fw.g3ContainerName.isNotEmpty()) append(" · 容器内嵌: ${fw.g3ContainerName}")
                if (fw.targetMcu.isNotEmpty()) append("\n目标芯片: ${fw.targetMcu}")
                if (fw.baseAddr != null) append(" · 基址: 0x${fw.baseAddr.toString(16).uppercase(Locale.US)}")
                append("\nSHA-256: ${fw.sha256.take(16)}...")
            }
        }

        val safety = evaluateSafety()
        tvSafetyBanner.text = safety.bannerText
        tvSafetyBanner.setTextColor(safety.bannerColor)
        cbManualConfirm.visibility = if (safety.needManualConfirm) View.VISIBLE else View.GONE

        val busy = flashing.get()
        btnScanUsb.isEnabled = !busy
        btnPickFw.isEnabled = !busy
        swVerify.isEnabled = !busy
        swDryRun.isEnabled = !busy
        cbManualConfirm.isEnabled = !busy
        btnFlash.isEnabled = !busy && safety.canFlash
        btnCancel.isEnabled = busy
    }

    private fun startFlashing() {
        val fw = currentFirmware ?: return
        val dev = currentDevice
        val dryRun = swDryRun.isChecked
        val verify = swVerify.isChecked
        val safety = evaluateSafety()
        if (!safety.canFlash) return

        flashing.set(true)
        cancelRequested.set(false)
        pbProgress.progress = 0
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        refreshUiState()

        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        val wakeLock = runCatching {
            pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "OpenFlasher:UsbFlashLock").apply {
                acquire(5 * 60 * 1000L)
            }
        }.getOrNull()

        val onProgress: (String, Int, Int, String) -> Unit = { stage, done, total, msg ->
            val pct = when (stage) {
                "init" -> 30
                "erase" -> if (total > 0) 50 + (done * 150 / maxOf(1, total)) else 120
                "write" -> 200 + (done * (if (verify && fw.protocol != "G3") 600 else 780) / maxOf(1, total))
                "verify" -> 800 + (done * 180 / maxOf(1, total))
                "boot" -> 990
                "done" -> 1000
                else -> 0
            }.coerceIn(0, 1000)
            runOnUiThread {
                pbProgress.progress = pct
                tvStage.text = "$msg (${pct / 10}%)"
            }
            if (stage != "write" && stage != "verify") {
                appendLog(msg)
            }
        }

        worker.execute {
            try {
                if (dryRun) {
                    appendLog("开始模拟演练 ${fw.protocol} 刷写 (${fw.filename}, ${fw.payloadSize}B)...")
                    onProgress("init", 0, fw.payloadSize, "[演练] 协议预检与安全联锁通过")
                    Thread.sleep(250)
                    onProgress("erase", 1, 1, "[演练] 模拟擦除 Flash...")
                    Thread.sleep(350)
                    val steps = 20
                    for (s in 1..steps) {
                        if (cancelRequested.get()) throw RuntimeException("用户中止了演练")
                        Thread.sleep(60)
                        onProgress("write", fw.payloadSize * s / steps, fw.payloadSize, "[演练] 模拟写入 ($s/$steps)")
                    }
                    onProgress("done", fw.payloadSize, fw.payloadSize, "[演练] 完成（未向真实硬件写入任何数据）")
                } else {
                    val usbDev = dev?.usbDevice ?: throw TransportError("未找到 USB 设备句柄")
                    when (fw.protocol) {
                        "G3" -> {
                            AndroidHidTransport(usbManager, usbDev).use { hid ->
                                G3Flasher(hid).flash(
                                    fw = fw,
                                    expectedV2 = dev.g3V2,
                                    expectedDeviceId = dev.g3DeviceId,
                                    force = false,
                                    progressCb = onProgress,
                                    cancelCheck = { cancelRequested.get() }
                                )
                            }
                        }
                        "G2" -> {
                            val alt = fw.g2Targets.firstOrNull()?.altSetting ?: 0
                            AndroidDfuTransport(usbManager, usbDev, altSetting = alt).use { dfu ->
                                G2Flasher(dfu).flash(
                                    fw = fw,
                                    verify = verify,
                                    progressCb = onProgress,
                                    cancelCheck = { cancelRequested.get() }
                                )
                            }
                        }
                        "G1" -> {
                            AndroidDfuTransport(usbManager, usbDev, altSetting = 0).use { dfu ->
                                G1Flasher(dfu).flash(
                                    fw = fw,
                                    verify = verify,
                                    progressCb = onProgress,
                                    cancelCheck = { cancelRequested.get() }
                                )
                            }
                        }
                        else -> throw IllegalStateException("不支持的协议: ${fw.protocol}")
                    }
                }
                appendLog("刷写任务全部完成！现在可以安全拔下 OTG 数据线并开机使用。")
            } catch (e: Throwable) {
                appendLog("刷写失败: ${e.message}")
                runOnUiThread {
                    tvStage.text = "失败：${e.message}"
                }
            } finally {
                runCatching { if (wakeLock?.isHeld == true) wakeLock.release() }
                flashing.set(false)
                runOnUiThread {
                    window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                    refreshUiState()
                }
            }
        }
    }
}
