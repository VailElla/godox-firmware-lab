package io.github.shengmojiaogexing.openflashtrigger

import android.app.AlertDialog
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Color
import android.graphics.Typeface
import android.hardware.usb.UsbDevice
import android.hardware.usb.UsbManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.OpenableColumns
import android.text.Editable
import android.text.InputType
import android.text.TextUtils
import android.text.TextWatcher
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.CheckBox
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * OpenFlash 固件定制与 OTG 刷机台（1:1 对齐电脑工作台全功能）：
 * - 内嵌 Chaquopy 真 Python keypatch 引擎：完整支持全部 124+ 机型、统一功率范围设定、
 *   以及每台设备全部增强选项（抗重放/1/512/1/1024/1.1-1.3超频/1/8192实验档/UI重构/USB协同/常亮灯编程/多机位TX_ID等）
 * - 支持多机批量生成、单独导出、以及免导出内存一键 USB-C OTG 直刷（G1/G2/G3 防变砖联锁）
 */
class FlashStudioActivity : AppCompatActivity() {

    companion object {
        private const val ACTION_USB_PERMISSION = "io.github.shengmojiaogexing.openflashtrigger.FLASH_USB_PERM"
        private val MIN_POWER_CHOICES = listOf(
            "stock" to "原厂默认",
            "256" to "1/256",
            "512" to "1/512",
            "1024" to "1/1024 (默认)",
            "2048" to "1/2048 (实验)",
            "4096" to "1/4096 (高风险)",
            "8192" to "1/8192 (高风险)"
        )
        private val MAX_POWER_CHOICES = listOf(
            "stock" to "1/1 (原厂)",
            "1.1" to "1.1/1 (默认)",
            "1.3" to "1.3/1 (高风险)"
        )
    }

    private lateinit var usbManager: UsbManager
    private val worker = Executors.newSingleThreadExecutor()
    private val busyFlag = AtomicBoolean(false)
    private val cancelFlag = AtomicBoolean(false)
    private val timeFmt = SimpleDateFormat("HH:mm:ss", Locale.US)

    private var allDevices: List<MobileKeypatchBridge.FullDeviceMeta> = emptyList()
    private var filteredDevices: List<MobileKeypatchBridge.FullDeviceMeta> = emptyList()
    private var deviceFilterTag: String = "ALL"
    private var activeWorkspace: Int = 0
    private var selectedDeviceIds: MutableList<String> = mutableListOf()
    private var focusedDevice: MobileKeypatchBridge.FullDeviceMeta? = null

    // 与电脑工作台一致的选项状态
    private var globalMinPower: String = "1024"
    private var globalMaxPower: String = "1.1"
    private var makeG3Container: Boolean = false
    private var showOptionDetails: Boolean = false
    private val perDeviceOptions = LinkedHashMap<String, MutableMap<String, Any>>()

    private var currentDevice: GodoxUsbDeviceInfo? = null
    private var currentFirmware: FirmwareProbe.FirmwareInfo? = null
    private var generatedList: MutableList<FirmwarePatcher.GeneratedFirmware> = mutableListOf()
    private var pendingExportTarget: FirmwarePatcher.GeneratedFirmware? = null
    private var presets: MutableList<FirmwarePatcher.KeyPreset> = mutableListOf()

    // UI refs
    private lateinit var btnTabCustom: TextView
    private lateinit var btnTabFlasher: TextView
    private lateinit var paneCustom: LinearLayout
    private lateinit var paneFlasher: LinearLayout
    private lateinit var tvUsbPill: TextView
    private lateinit var filterRow: LinearLayout
    private lateinit var etSearch: EditText
    private lateinit var spDevice: Spinner
    private lateinit var selectedChipsRow: LinearLayout
    private lateinit var tvStockStatus: TextView
    private lateinit var etKey16: EditText
    private lateinit var tvKeyStatus: TextView
    private lateinit var tvSync1: TextView
    private lateinit var tvSync0: TextView
    private lateinit var tvSyncDec: TextView
    private lateinit var etArSecret: EditText
    private lateinit var tvArStatus: TextView
    private lateinit var presetContainer: LinearLayout
    private lateinit var swG3Container: Switch
    private lateinit var spMinPower: Spinner
    private lateinit var spMaxPower: Spinner
    private lateinit var tvPowerBadge: TextView
    private lateinit var btnToggleDetail: TextView
    private lateinit var optionsContainer: LinearLayout
    private lateinit var btnGenerate: TextView
    private lateinit var generatedResultsBox: LinearLayout

    // 刷机台 UI refs
    private lateinit var tvUsbDetail: TextView
    private lateinit var tvFwBadge: TextView
    private lateinit var tvFwDetail: TextView
    private lateinit var btnDirectMemFlash: TextView
    private lateinit var tvSafetyBanner: TextView
    private lateinit var cbManualConfirm: CheckBox
    private lateinit var swVerify: Switch
    private lateinit var swDryRun: Switch
    private lateinit var tvStage: TextView
    private lateinit var pbProgress: ProgressBar
    private lateinit var btnFlash: TextView
    private lateinit var btnCancel: TextView
    private lateinit var tvLog: TextView
    private lateinit var svLog: ScrollView

    private val pickExternalFwLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri: Uri? -> if (uri != null) loadExternalFirmware(uri) }

    private val pickStockFwLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri: Uri? -> if (uri != null) importStockFirmware(uri) }

    private val exportFwLauncher = registerForActivityResult(
        ActivityResultContracts.CreateDocument("application/octet-stream")
    ) { uri: Uri? ->
        val gen = pendingExportTarget ?: return@registerForActivityResult
        if (uri != null) {
            worker.execute {
                try {
                    contentResolver.openOutputStream(uri)?.use { it.write(gen.bytes) }
                    appendLog("已导出固件: ${gen.filename} (${gen.bytes.size}B)")
                    runOnUiThread { Toast.makeText(this, "已保存 ${gen.filename}", Toast.LENGTH_SHORT).show() }
                } catch (e: Throwable) {
                    appendLog("导出失败: ${e.message}")
                }
            }
        }
    }

    private val usbReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            when (intent.action) {
                ACTION_USB_PERMISSION -> {
                    val granted = intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)
                    appendLog(if (granted) "已获取 USB OTG 刷机权限" else "用户拒绝了 USB OTG 权限")
                    if (granted) scanUsbDevices(requestPermissionIfMissing = false)
                }
                UsbManager.ACTION_USB_DEVICE_ATTACHED -> {
                    appendLog("检测到 USB OTG 设备接入，自动扫描识别中...")
                    scanUsbDevices(requestPermissionIfMissing = true)
                }
                UsbManager.ACTION_USB_DEVICE_DETACHED -> {
                    appendLog("USB OTG 设备已断开")
                    if (!busyFlag.get()) {
                        currentDevice = null
                        refreshUi()
                    }
                }
            }
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.statusBarColor = Color.parseColor(CyberUi.BG)
        window.navigationBarColor = Color.parseColor(CyberUi.BG)
        usbManager = getSystemService(Context.USB_SERVICE) as UsbManager
        runCatching { TriggerHub.disconnect() }

        presets = FirmwarePatcher.loadPresets(this).toMutableList()
        buildUi()

        val (lastKey, lastAr) = FirmwarePatcher.loadLastKeys(this)
        etKey16.setText(lastKey)
        etArSecret.setText(lastAr)
        renderPresets()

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

        appendLog("正在初始化手机端真 Python keypatch 全功能引擎...")
        worker.execute {
            try {
                val devs = MobileKeypatchBridge.loadAllDevices(this)
                runOnUiThread {
                    allDevices = devs
                    filteredDevices = devs
                    if (selectedDeviceIds.isEmpty()) {
                        devs.firstOrNull { it.id == "ad100" }?.let { selectDevice(it.id, addToList = true) }
                            ?: devs.firstOrNull()?.let { selectDevice(it.id, addToList = true) }
                    }
                    updateDeviceSpinner("")
                    renderDeviceOptionsPanel()
                    appendLog("Python keypatch 引擎就绪：已加载全部 ${devs.size} 款机型与完整桌面级增强选项！")
                    scanUsbDevices(requestPermissionIfMissing = true)
                }
            } catch (e: Throwable) {
                appendLog("Python 引擎初始化失败: ${e.message}")
            }
        }
    }

    override fun onDestroy() {
        runCatching { unregisterReceiver(usbReceiver) }
        worker.shutdownNow()
        super.onDestroy()
    }

    private fun makeCard(title: String, rightBadge: View? = null): LinearLayout {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 16)
            setPadding(CyberUi.dp(14), CyberUi.dp(12), CyberUi.dp(14), CyberUi.dp(14))
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = CyberUi.dp(12) }
        }
        val hdr = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = CyberUi.dp(8) }
        }
        hdr.addView(
            TextView(this).apply {
                text = title
                textSize = 14.5f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(Color.parseColor(CyberUi.TEXT))
            },
            LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
        )
        if (rightBadge != null) hdr.addView(rightBadge)
        card.addView(hdr)
        return card
    }

    private fun makePillBtn(label: String, bgHex: String, textHex: String = CyberUi.TEXT, borderHex: String = CyberUi.BORDER): TextView =
        TextView(this).apply {
            text = label
            textSize = 13f
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor(textHex))
            background = CyberUi.box(this@FlashStudioActivity, bgHex, borderHex, 10)
            setPadding(CyberUi.dp(12), CyberUi.dp(9), CyberUi.dp(12), CyberUi.dp(9))
        }

    private fun buildUi() {
        val scroll = ScrollView(this).apply {
            setBackgroundColor(Color.parseColor(CyberUi.BG))
            isFillViewport = true
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(14), CyberUi.dp(14), CyberUi.dp(14), CyberUi.dp(28))
        }
        scroll.addView(root)

        // ==================== 顶栏 ====================
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, CyberUi.dp(12))
        }
        val btnBack = makePillBtn("返回", CyberUi.SURFACE, CyberUi.CYAN, CyberUi.BORDER).apply {
            setOnClickListener { finish() }
        }
        val titleCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(10), 0, CyberUi.dp(8), 0)
        }
        titleCol.addView(TextView(this).apply {
            text = "OPENFLASH // FULL PYTHON ENGINE"
            textSize = 9.5f
            letterSpacing = 0.16f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.CYAN))
        })
        titleCol.addView(TextView(this).apply {
            text = "固件定制与 OTG 刷机"
            textSize = 17f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
        })
        tvUsbPill = TextView(this).apply {
            text = "USB 未连接"
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE_ALT, CyberUi.BORDER, 99)
            setPadding(CyberUi.dp(10), CyberUi.dp(5), CyberUi.dp(10), CyberUi.dp(5))
            setOnClickListener { scanUsbDevices(requestPermissionIfMissing = true) }
        }
        topBar.addView(btnBack)
        topBar.addView(titleCol, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        topBar.addView(tvUsbPill)
        root.addView(topBar)

        // ==================== 桌面版同款双工作区切换栏 ====================
        val tabBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(4), CyberUi.dp(4), CyberUi.dp(4), CyberUi.dp(4))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(12)
            }
        }
        btnTabCustom = makePillBtn("01 固件定制 (全选项)", CyberUi.ACCENT, CyberUi.BG, CyberUi.ACCENT).apply {
            setOnClickListener { switchWorkspace(0) }
        }
        btnTabFlasher = makePillBtn("02 G1-G3 USB 直刷台", CyberUi.SURFACE, CyberUi.SUBTEXT, CyberUi.SURFACE).apply {
            setOnClickListener { switchWorkspace(1) }
        }
        tabBar.addView(btnTabCustom, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(4) })
        tabBar.addView(btnTabFlasher, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        root.addView(tabBar)

        paneCustom = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        paneFlasher = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; visibility = View.GONE }
        root.addView(paneCustom)
        root.addView(paneFlasher)

        // ==================== 工作区 1：01 设备多选 ====================
        val devCard = makeCard("01 · 设备选择（支持多选批量定制）")
        val filterScroll = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false }
        filterRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        filterScroll.addView(filterRow)
        devCard.addView(filterScroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
            bottomMargin = CyberUi.dp(8)
        })
        renderFilterChips()

        etSearch = EditText(this).apply {
            hint = "搜索型号，如 AD100 / X3Pro / iT30 / V100 / AD600..."
            setHintTextColor(Color.parseColor(CyberUi.MUTED))
            setTextColor(Color.parseColor(CyberUi.TEXT))
            textSize = 13.5f
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(10), CyberUi.dp(8), CyberUi.dp(10), CyberUi.dp(8))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(8)
            }
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
                override fun afterTextChanged(s: Editable?) { updateDeviceSpinner(s?.toString().orEmpty()) }
            })
        }
        devCard.addView(etSearch)

        val devPickRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(8)
            }
        }
        spDevice = Spinner(this).apply {
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE_ALT, CyberUi.BORDER, 10)
            onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                    focusedDevice = filteredDevices.getOrNull(position)
                    refreshStockStatus()
                }
                override fun onNothingSelected(parent: AdapterView<*>?) {}
            }
        }
        val btnAddDev = makePillBtn("+ 选中", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply {
            setOnClickListener {
                focusedDevice?.let {
                    selectDevice(it.id, addToList = true)
                    renderDeviceOptionsPanel()
                }
            }
        }
        devPickRow.addView(spDevice, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(6) })
        devPickRow.addView(btnAddDev)
        devCard.addView(devPickRow)

        val selScroll = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false }
        selectedChipsRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        selScroll.addView(selectedChipsRow)
        devCard.addView(selScroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
            bottomMargin = CyberUi.dp(6)
        })

        tvStockStatus = TextView(this).apply {
            textSize = 11.5f
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            setPadding(0, 0, 0, CyberUi.dp(6))
        }
        devCard.addView(tvStockStatus)
        val btnImportStock = makePillBtn("导入当前机型原厂固件 (离线备用)", CyberUi.SURFACE_ALT, CyberUi.SUBTEXT).apply {
            textSize = 12f
            setOnClickListener { pickStockFwLauncher.launch(arrayOf("*/*")) }
        }
        devCard.addView(btnImportStock)
        paneCustom.addView(devCard)

        // ==================== 工作区 1：02 私有密钥 & AR 密钥 & 预设 ====================
        val keyCard = makeCard("02 · 私有密钥 & 128-bit AR 独立加密")
        val keyRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        etKey16 = EditText(this).apply {
            hint = "4位 HEX (如 25FB)"
            setHintTextColor(Color.parseColor(CyberUi.MUTED))
            setTextColor(Color.parseColor(CyberUi.TEXT))
            textSize = 18f
            typeface = Typeface.MONOSPACE
            inputType = InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(12), CyberUi.dp(9), CyberUi.dp(12), CyberUi.dp(9))
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
                override fun afterTextChanged(s: Editable?) { validateKeyUi() }
            })
        }
        val btnRandKey = makePillBtn("随机", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply {
            setOnClickListener {
                val k = FirmwarePatcher.randomKey16()
                etKey16.setText(String.format(Locale.US, "%04X", k))
                if (etArSecret.text.isNullOrBlank()) etArSecret.setText(FirmwarePatcher.generateArSecret())
            }
        }
        val btnPassKey = makePillBtn("口令", CyberUi.SURFACE_ALT, CyberUi.TEXT).apply {
            setOnClickListener { showPassphraseDialog() }
        }
        keyRow.addView(etKey16, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(6) })
        keyRow.addView(btnRandKey, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { marginEnd = CyberUi.dp(6) })
        keyRow.addView(btnPassKey)
        keyCard.addView(keyRow)

        tvKeyStatus = TextView(this).apply { textSize = 12f; typeface = Typeface.MONOSPACE; setPadding(0, CyberUi.dp(5), 0, CyberUi.dp(6)) }
        keyCard.addView(tvKeyStatus)

        val syncRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(10)
            }
        }
        fun makeStatCell(label: String): Pair<LinearLayout, TextView> {
            val box = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 8)
                setPadding(CyberUi.dp(8), CyberUi.dp(6), CyberUi.dp(8), CyberUi.dp(6))
            }
            box.addView(TextView(this).apply { text = label; textSize = 9.5f; typeface = Typeface.MONOSPACE; setTextColor(Color.parseColor(CyberUi.MUTED)) })
            val v = TextView(this).apply { text = "—"; textSize = 13f; typeface = Typeface.MONOSPACE; setTextColor(Color.parseColor(CyberUi.CYAN)) }
            box.addView(v)
            return box to v
        }
        val (cS1, vS1) = makeStatCell("SYNC1"); val (cS0, vS0) = makeStatCell("SYNC0"); val (cDec, vDec) = makeStatCell("DEC")
        tvSync1 = vS1; tvSync0 = vS0; tvSyncDec = vDec
        syncRow.addView(cS1, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(6) })
        syncRow.addView(cS0, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(6) })
        syncRow.addView(cDec, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        keyCard.addView(syncRow)

        val arRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        etArSecret = EditText(this).apply {
            hint = "AR 独立密钥 (32位HEX / 留空兼容)"
            setHintTextColor(Color.parseColor(CyberUi.MUTED))
            setTextColor(Color.parseColor(CyberUi.GREEN))
            textSize = 12.5f
            typeface = Typeface.MONOSPACE
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(10), CyberUi.dp(8), CyberUi.dp(10), CyberUi.dp(8))
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
                override fun afterTextChanged(s: Editable?) { validateKeyUi() }
            })
        }
        val btnRandAr = makePillBtn("随机128位", CyberUi.SURFACE_ALT, CyberUi.GREEN).apply {
            setOnClickListener { etArSecret.setText(FirmwarePatcher.generateArSecret()) }
        }
        val btnClearAr = makePillBtn("清空", CyberUi.SURFACE_ALT, CyberUi.SUBTEXT).apply {
            setOnClickListener { etArSecret.setText("") }
        }
        arRow.addView(etArSecret, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(6) })
        arRow.addView(btnRandAr, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { marginEnd = CyberUi.dp(6) })
        arRow.addView(btnClearAr)
        keyCard.addView(arRow)

        tvArStatus = TextView(this).apply { textSize = 11.5f; setTextColor(Color.parseColor(CyberUi.SUBTEXT)); setPadding(0, CyberUi.dp(4), 0, CyberUi.dp(8)) }
        keyCard.addView(tvArStatus)

        val presetBar = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        presetContainer = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        val btnSavePreset = makePillBtn("+ 存预设", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply { setOnClickListener { showSavePresetDialog() } }
        presetBar.addView(presetContainer, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        presetBar.addView(btnSavePreset)
        keyCard.addView(presetBar)
        paneCustom.addView(keyCard)

        // ==================== 工作区 1：03 选项面板（1:1 复刻电脑工作台右侧选项！） ====================
        btnToggleDetail = makePillBtn("显示详情", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply {
            textSize = 11.5f
            setPadding(CyberUi.dp(9), CyberUi.dp(5), CyberUi.dp(9), CyberUi.dp(5))
            setOnClickListener {
                showOptionDetails = !showOptionDetails
                text = if (showOptionDetails) "简洁样式" else "显示详情"
                renderDeviceOptionsPanel()
            }
        }
        val optsCard = makeCard("03 · 选项 & 设备增强配置（与电脑工作台一致）", btnToggleDetail)

        swG3Container = Switch(this).apply {
            text = "G3 容器备用件（自动打包 G3 V2.0 容器）"
            isChecked = false
            setTextColor(Color.parseColor(CyberUi.TEXT))
            textSize = 13f
            setPadding(0, 0, 0, CyberUi.dp(8))
            setOnCheckedChangeListener { _, checked -> makeG3Container = checked }
        }
        optsCard.addView(swG3Container)

        // 统一功率范围设定子卡
        val pwrBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(10)
            }
        }
        val pwrHdr = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        pwrHdr.addView(TextView(this).apply {
            text = "功率范围设定"; textSize = 13f; typeface = Typeface.DEFAULT_BOLD; setTextColor(Color.parseColor(CyberUi.TEXT))
        }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        tvPowerBadge = TextView(this).apply {
            text = "1/1024 ~ 1.1/1"; textSize = 11f; typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.CYAN))
            background = CyberUi.box(this@FlashStudioActivity, "#0C2135", CyberUi.CYAN, 99)
            setPadding(CyberUi.dp(8), CyberUi.dp(2), CyberUi.dp(8), CyberUi.dp(2))
        }
        pwrHdr.addView(tvPowerBadge)
        pwrBox.addView(pwrHdr)

        val pwrSpinRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, CyberUi.dp(8), 0, 0)
        }
        val colMin = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        colMin.addView(TextView(this).apply { text = "最低功率"; textSize = 11f; setTextColor(Color.parseColor(CyberUi.SUBTEXT)) })
        spMinPower = Spinner(this).apply {
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE_ALT, CyberUi.BORDER, 8)
            adapter = ArrayAdapter(this@FlashStudioActivity, android.R.layout.simple_spinner_item, MIN_POWER_CHOICES.map { it.second }).apply {
                setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
            }
            setSelection(3) // 1/1024 (默认)
            onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                    val v = MIN_POWER_CHOICES[position].first
                    if (globalMinPower != v) {
                        globalMinPower = v
                        applyUnifiedPowerToAllSelected()
                    }
                }
                override fun onNothingSelected(parent: AdapterView<*>?) {}
            }
        }
        colMin.addView(spMinPower)

        val colMax = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        colMax.addView(TextView(this).apply { text = "最高功率"; textSize = 11f; setTextColor(Color.parseColor(CyberUi.SUBTEXT)) })
        spMaxPower = Spinner(this).apply {
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE_ALT, CyberUi.BORDER, 8)
            adapter = ArrayAdapter(this@FlashStudioActivity, android.R.layout.simple_spinner_item, MAX_POWER_CHOICES.map { it.second }).apply {
                setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
            }
            setSelection(1) // 1.1/1 (默认)
            onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                    val v = MAX_POWER_CHOICES[position].first
                    if (globalMaxPower != v) {
                        globalMaxPower = v
                        applyUnifiedPowerToAllSelected()
                    }
                }
                override fun onNothingSelected(parent: AdapterView<*>?) {}
            }
        }
        colMax.addView(spMaxPower)

        pwrSpinRow.addView(colMin, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(8) })
        pwrSpinRow.addView(colMax, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        pwrBox.addView(pwrSpinRow)
        pwrBox.addView(TextView(this).apply {
            text = "即时同步已选设备与「G1-G3 直刷」台；下方单机选项仍可独立微调。"
            textSize = 10.5f; setTextColor(Color.parseColor(CyberUi.MUTED)); setPadding(0, CyberUi.dp(6), 0, 0)
        })
        optsCard.addView(pwrBox)

        // 动态每台已选设备专属增强选项容器
        optionsContainer = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        optsCard.addView(optionsContainer)

        btnGenerate = makePillBtn("一键生成定制固件", CyberUi.ACCENT, CyberUi.BG, CyberUi.ACCENT).apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = CyberUi.dp(10)
            }
            setOnClickListener { generateAllSelectedFirmwares() }
        }
        optsCard.addView(btnGenerate)

        generatedResultsBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, CyberUi.dp(8), 0, 0)
        }
        optsCard.addView(generatedResultsBox)
        paneCustom.addView(optsCard)

        // ==================== 工作区 2：G1-G3 USB 直刷台 ====================
        tvFwBadge = TextView(this).apply {
            text = "待载入"
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE_ALT, CyberUi.BORDER, 99)
            setPadding(CyberUi.dp(9), CyberUi.dp(3), CyberUi.dp(9), CyberUi.dp(3))
        }
        val flashCard = makeCard("G1-G3 USB-C OTG 防变砖刷机台", tvFwBadge)
        tvUsbDetail = TextView(this).apply { textSize = 12.5f; setTextColor(Color.parseColor(CyberUi.SUBTEXT)); setPadding(0, 0, 0, CyberUi.dp(6)) }
        flashCard.addView(tvUsbDetail)
        tvFwDetail = TextView(this).apply {
            text = "支持免导出内存直刷（直接按你在上面调好的开关现场生成并刷入），或导入外部 .bin/.dfu/.fri/.zip。"
            textSize = 12.5f; setTextColor(Color.parseColor(CyberUi.SUBTEXT)); setPadding(0, 0, 0, CyberUi.dp(8))
        }
        flashCard.addView(tvFwDetail)

        val usbBtnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(8)
            }
        }
        val btnScanUsb = makePillBtn("扫描 USB & A0 探测", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply {
            setOnClickListener { scanUsbDevices(requestPermissionIfMissing = true) }
        }
        val btnPickExt = makePillBtn("导入外部固件", CyberUi.SURFACE_ALT, CyberUi.TEXT).apply {
            setOnClickListener { pickExternalFwLauncher.launch(arrayOf("*/*")) }
        }
        usbBtnRow.addView(btnScanUsb, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(8) })
        usbBtnRow.addView(btnPickExt, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        flashCard.addView(usbBtnRow)

        btnDirectMemFlash = makePillBtn("按上方当前配置 · 现场内存生成并载入", "#0C2135", CyberUi.CYAN, CyberUi.CYAN).apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(10)
            }
            setOnClickListener { generateDirectForFlasher() }
        }
        flashCard.addView(btnDirectMemFlash)

        tvSafetyBanner = TextView(this).apply {
            textSize = 12.5f
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(10), CyberUi.dp(8), CyberUi.dp(10), CyberUi.dp(8))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(8)
            }
        }
        flashCard.addView(tvSafetyBanner)

        cbManualConfirm = CheckBox(this).apply {
            text = "我已人工核对机身型号与卡口，确认与待刷固件完全一致"
            setTextColor(Color.parseColor(CyberUi.AMBER))
            textSize = 12.5f
            visibility = View.GONE
            setOnCheckedChangeListener { _, _ -> refreshUi() }
        }
        flashCard.addView(cbManualConfirm)

        val optRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = CyberUi.dp(4); bottomMargin = CyberUi.dp(8)
            }
        }
        swVerify = Switch(this).apply { text = "G1/G2 回读校验  "; isChecked = true; setTextColor(Color.parseColor(CyberUi.TEXT)); textSize = 12.5f }
        swDryRun = Switch(this).apply {
            text = "模拟演练(不写硬件)"; isChecked = false; setTextColor(Color.parseColor(CyberUi.SUBTEXT)); textSize = 12.5f
            setOnCheckedChangeListener { _, _ -> refreshUi() }
        }
        optRow.addView(swVerify); optRow.addView(swDryRun)
        flashCard.addView(optRow)

        tvStage = TextView(this).apply { text = "待命"; textSize = 12f; setTextColor(Color.parseColor(CyberUi.SUBTEXT)); setPadding(0, 0, 0, CyberUi.dp(4)) }
        flashCard.addView(tvStage)

        pbProgress = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 1000; progress = 0
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, CyberUi.dp(9)).apply { bottomMargin = CyberUi.dp(10) }
        }
        flashCard.addView(pbProgress)

        val actRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        btnFlash = makePillBtn("一键刷入固件", CyberUi.GREEN, CyberUi.BG, CyberUi.GREEN).apply { setOnClickListener { startFlashing() } }
        btnCancel = makePillBtn("中止", "#3B1B22", CyberUi.RED, CyberUi.RED).apply {
            isEnabled = false; alpha = 0.45f
            setOnClickListener { cancelFlag.set(true); appendLog("已请求中止刷写...") }
        }
        actRow.addView(btnFlash, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.5f).apply { marginEnd = CyberUi.dp(8) })
        actRow.addView(btnCancel, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.7f))
        flashCard.addView(actRow)
        paneFlasher.addView(flashCard)

        // ==================== 日志卡 ====================
        val logCard = makeCard("运行日志")
        svLog = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, CyberUi.dp(160))
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(8), CyberUi.dp(6), CyberUi.dp(8), CyberUi.dp(6))
        }
        tvLog = TextView(this).apply { setTextColor(Color.parseColor(CyberUi.SUBTEXT)); textSize = 11f; typeface = Typeface.MONOSPACE; setTextIsSelectable(true) }
        svLog.addView(tvLog)
        logCard.addView(svLog)
        root.addView(logCard)

        setContentView(scroll)
    }

    private fun appendLog(msg: String) {
        val line = "[${timeFmt.format(Date())}] $msg\n"
        runOnUiThread {
            tvLog.append(line)
            svLog.post { svLog.fullScroll(View.FOCUS_DOWN) }
        }
    }

    private fun switchWorkspace(ws: Int) {
        activeWorkspace = ws
        paneCustom.visibility = if (ws == 0) View.VISIBLE else View.GONE
        paneFlasher.visibility = if (ws == 1) View.VISIBLE else View.GONE
        btnTabCustom.background = CyberUi.box(this, if (ws == 0) CyberUi.ACCENT else CyberUi.SURFACE, if (ws == 0) CyberUi.ACCENT else CyberUi.SURFACE, 10)
        btnTabCustom.setTextColor(Color.parseColor(if (ws == 0) CyberUi.BG else CyberUi.SUBTEXT))
        btnTabFlasher.background = CyberUi.box(this, if (ws == 1) CyberUi.GREEN else CyberUi.SURFACE, if (ws == 1) CyberUi.GREEN else CyberUi.SURFACE, 10)
        btnTabFlasher.setTextColor(Color.parseColor(if (ws == 1) CyberUi.BG else CyberUi.SUBTEXT))
    }

    private fun selectDevice(deviceId: String, addToList: Boolean) {
        val meta = allDevices.firstOrNull { it.id == deviceId } ?: return
        if (addToList && deviceId !in selectedDeviceIds) {
            selectedDeviceIds.add(deviceId)
        }
        if (deviceId !in perDeviceOptions) {
            val defaults = LinkedHashMap<String, Any>()
            for (opt in meta.options) {
                if (opt.defaultVal != null) defaults[opt.id] = opt.defaultVal
            }
            perDeviceOptions[deviceId] = defaults
            // 同步当前统一功率范围
            runCatching {
                val mapped = MobileKeypatchBridge.mapUnifiedPower(this, deviceId, globalMinPower, globalMaxPower)
                defaults.putAll(mapped)
            }
        }
        renderSelectedChips()
    }

    private fun renderSelectedChips() {
        selectedChipsRow.removeAllViews()
        if (selectedDeviceIds.isEmpty()) {
            selectedChipsRow.addView(TextView(this).apply {
                text = "未选择设备，请在上方下拉选中后点「+ 选中」"
                textSize = 11.5f; setTextColor(Color.parseColor(CyberUi.MUTED))
            })
        } else {
            selectedDeviceIds.forEach { did ->
                val meta = allDevices.firstOrNull { it.id == did }
                val lbl = "${meta?.model ?: did} ×"
                selectedChipsRow.addView(
                    CyberUi.chip(this, lbl, null, "#0C2135", CyberUi.CYAN, CyberUi.CYAN) {
                        selectedDeviceIds.remove(did)
                        renderSelectedChips()
                        renderDeviceOptionsPanel()
                    }.apply {
                        layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                            marginEnd = CyberUi.dp(5)
                        }
                    }
                )
            }
        }
        btnGenerate.text = if (selectedDeviceIds.isEmpty()) "请先选择设备" else "一键生成定制固件 (${selectedDeviceIds.size} 台)"
    }

    private fun applyUnifiedPowerToAllSelected() {
        val minLbl = if (globalMinPower == "stock") "原厂" else "1/$globalMinPower"
        val maxLbl = if (globalMaxPower == "stock") "1/1" else "$globalMaxPower/1"
        tvPowerBadge.text = "$minLbl ~ $maxLbl"
        if (allDevices.isEmpty()) return
        worker.execute {
            for (did in selectedDeviceIds.toList()) {
                val mapped = runCatching {
                    MobileKeypatchBridge.mapUnifiedPower(this, did, globalMinPower, globalMaxPower)
                }.getOrDefault(emptyMap())
                val cur = perDeviceOptions.getOrPut(did) { LinkedHashMap() }
                cur.putAll(mapped)
            }
            runOnUiThread { renderDeviceOptionsPanel() }
        }
    }

    private fun renderDeviceOptionsPanel() {
        optionsContainer.removeAllViews()
        if (selectedDeviceIds.isEmpty()) {
            optionsContainer.addView(TextView(this).apply {
                text = "请先在步骤 01 选择至少 1 台设备以配置专属增强选项。"
                textSize = 12f; setTextColor(Color.parseColor(CyberUi.MUTED)); setPadding(0, CyberUi.dp(6), 0, CyberUi.dp(6))
            })
            return
        }

        for (did in selectedDeviceIds) {
            val meta = allDevices.firstOrNull { it.id == did } ?: continue
            val curOpts = perDeviceOptions.getOrPut(did) {
                LinkedHashMap<String, Any>().apply {
                    meta.options.forEach { o -> if (o.defaultVal != null) put(o.id, o.defaultVal) }
                }
            }

            val devBox = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 12)
                setPadding(CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(6))
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = CyberUi.dp(8)
                }
            }
            val dh = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
                setPadding(0, 0, 0, CyberUi.dp(6))
            }
            dh.addView(TextView(this).apply {
                text = meta.model; textSize = 13.5f; typeface = Typeface.DEFAULT_BOLD; setTextColor(Color.parseColor(CyberUi.CYAN))
            }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            dh.addView(TextView(this).apply {
                text = "${meta.protocol} · ${meta.version.ifEmpty { meta.id }}"; textSize = 11f; typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            })
            devBox.addView(dh)

            if (meta.options.isEmpty()) {
                devBox.addView(TextView(this).apply {
                    text = "该机型采用标准私有密钥补丁（无额外开关）"; textSize = 11.5f
                    setTextColor(Color.parseColor(CyberUi.MUTED)); setPadding(0, 0, 0, CyberUi.dp(6))
                })
            }

            for (opt in meta.options) {
                val itemBox = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 9)
                    setPadding(CyberUi.dp(10), CyberUi.dp(8), CyberUi.dp(10), CyberUi.dp(8))
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                        bottomMargin = CyberUi.dp(6)
                    }
                }
                val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                val lblCol = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
                val titleLine = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                titleLine.addView(TextView(this).apply {
                    text = opt.label; textSize = 12.5f; setTextColor(Color.parseColor(CyberUi.TEXT))
                }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
                if (opt.risk.equals("high", ignoreCase = true)) {
                    titleLine.addView(TextView(this).apply {
                        text = "高风险"; textSize = 9.5f; typeface = Typeface.DEFAULT_BOLD
                        setTextColor(Color.parseColor(CyberUi.RED))
                        background = CyberUi.box(this@FlashStudioActivity, "#3B1B22", CyberUi.RED, 6)
                        setPadding(CyberUi.dp(5), CyberUi.dp(2), CyberUi.dp(5), CyberUi.dp(2))
                        layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                            marginStart = CyberUi.dp(5); marginEnd = CyberUi.dp(5)
                        }
                    })
                }
                lblCol.addView(titleLine)
                row.addView(lblCol, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))

                when (opt.type.lowercase(Locale.US)) {
                    "bool" -> {
                        val curBool = (curOpts[opt.id] as? Boolean) ?: (opt.defaultVal as? Boolean) ?: false
                        val sw = Switch(this).apply {
                            isChecked = curBool
                            setOnCheckedChangeListener { _, checked -> curOpts[opt.id] = checked }
                        }
                        row.addView(sw)
                    }
                    "enum", "select" -> {
                        val curStr = curOpts[opt.id]?.toString() ?: opt.defaultVal?.toString().orEmpty()
                        val labels = opt.choices.map { it.label }
                        val selIdx = opt.choices.indexOfFirst { it.value == curStr }.coerceAtLeast(0)
                        val sp = Spinner(this).apply {
                            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE_ALT, CyberUi.BORDER, 8)
                            adapter = ArrayAdapter(this@FlashStudioActivity, android.R.layout.simple_spinner_item, labels).apply {
                                setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
                            }
                            if (labels.isNotEmpty()) setSelection(selIdx)
                            onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                                override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                                    opt.choices.getOrNull(position)?.let { curOpts[opt.id] = it.value }
                                }
                                override fun onNothingSelected(parent: AdapterView<*>?) {}
                            }
                        }
                        row.addView(sp, LinearLayout.LayoutParams(CyberUi.dp(140), ViewGroup.LayoutParams.WRAP_CONTENT))
                    }
                    "int" -> {
                        val vals = (opt.minVal..opt.maxVal).toList()
                        val curInt = (curOpts[opt.id] as? Number)?.toInt() ?: (opt.defaultVal as? Number)?.toInt() ?: opt.minVal
                        val sp = Spinner(this).apply {
                            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE_ALT, CyberUi.BORDER, 8)
                            adapter = ArrayAdapter(this@FlashStudioActivity, android.R.layout.simple_spinner_item, vals.map { it.toString() }).apply {
                                setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
                            }
                            setSelection(vals.indexOf(curInt).coerceAtLeast(0))
                            onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                                override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                                    vals.getOrNull(position)?.let { curOpts[opt.id] = it }
                                }
                                override fun onNothingSelected(parent: AdapterView<*>?) {}
                            }
                        }
                        row.addView(sp, LinearLayout.LayoutParams(CyberUi.dp(88), ViewGroup.LayoutParams.WRAP_CONTENT))
                    }
                }
                itemBox.addView(row)
                if (showOptionDetails && opt.description.isNotEmpty()) {
                    itemBox.addView(TextView(this).apply {
                        text = opt.description; textSize = 11f
                        setTextColor(Color.parseColor(CyberUi.SUBTEXT))
                        setPadding(0, CyberUi.dp(5), 0, 0)
                    })
                }
                devBox.addView(itemBox)
            }
            optionsContainer.addView(devBox)
        }
    }

    private fun renderFilterChips() {
        filterRow.removeAllViews()
        val tags = listOf("ALL" to "全部", "FLASH" to "闪光灯", "TRIGGER" to "引闪器", "G3" to "G3", "G2" to "G2", "G1" to "G1")
        tags.forEach { (code, label) ->
            val on = deviceFilterTag == code
            filterRow.addView(
                CyberUi.chip(
                    this, label, null,
                    if (on) "#0C2135" else CyberUi.BG,
                    if (on) CyberUi.CYAN else CyberUi.BORDER,
                    if (on) CyberUi.CYAN else CyberUi.SUBTEXT
                ) {
                    deviceFilterTag = code
                    renderFilterChips()
                    updateDeviceSpinner(etSearch.text?.toString().orEmpty())
                }.apply {
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                        marginEnd = CyberUi.dp(5)
                    }
                }
            )
        }
    }

    private fun validateKeyUi(): Int? {
        val raw = etKey16.text?.toString().orEmpty().trim()
        val k = FirmwarePatcher.parseKeyText(raw)
        val ar = etArSecret.text?.toString().orEmpty()
        tvArStatus.text = "AR 状态: ${FirmwarePatcher.arSecurityLabel(ar)}"
        if (k == null) {
            tvKeyStatus.text = "请输入 4 位十六进制密钥 (0-9, A-F)"
            tvKeyStatus.setTextColor(Color.parseColor(CyberUi.AMBER))
            tvSync1.text = "—"; tvSync0.text = "—"; tvSyncDec.text = "—"
            return null
        }
        val err = FirmwarePatcher.validateKey16(k)
        if (err != null) {
            tvKeyStatus.text = "冲突: $err"
            tvKeyStatus.setTextColor(Color.parseColor(CyberUi.RED))
            tvSync1.text = "—"; tvSync0.text = "—"; tvSyncDec.text = "—"
            return null
        }
        val s1 = (k ushr 8) and 0xFF; val s0 = k and 0xFF
        tvKeyStatus.text = "密钥有效 · 全 ID 物理隔离通过"
        tvKeyStatus.setTextColor(Color.parseColor(CyberUi.GREEN))
        tvSync1.text = String.format(Locale.US, "0x%02X", s1)
        tvSync0.text = String.format(Locale.US, "0x%02X", s0)
        tvSyncDec.text = k.toString()
        FirmwarePatcher.saveLastKeys(this, String.format(Locale.US, "%04X", k), FirmwarePatcher.normalizeArSecret(ar))
        return k
    }

    private fun showPassphraseDialog() {
        val inp = EditText(this).apply { hint = "输入任意口令（确定性派生 16-bit 密钥）" }
        AlertDialog.Builder(this)
            .setTitle("从口令派生私有密钥")
            .setView(inp)
            .setPositiveButton("派生") { _, _ ->
                val p = inp.text?.toString()?.trim().orEmpty()
                if (p.isNotEmpty()) {
                    val k = FirmwarePatcher.deriveKey16FromPassphrase(p)
                    etKey16.setText(String.format(Locale.US, "%04X", k))
                }
            }
            .setNegativeButton("取消", null).show()
    }

    private fun showSavePresetDialog() {
        val k = validateKeyUi() ?: run { Toast.makeText(this, "请先输入合法的 4 位 HEX 密钥", Toast.LENGTH_SHORT).show(); return }
        val inp = EditText(this).apply { hint = "预设名称（如：主力棚灯 / 朋友A）" }
        AlertDialog.Builder(this)
            .setTitle("保存密钥预设")
            .setView(inp)
            .setPositiveButton("保存") { _, _ ->
                val name = inp.text?.toString()?.trim().orEmpty().ifEmpty { "预设 ${presets.size + 1}" }
                val kHex = String.format(Locale.US, "%04X", k)
                val ar = FirmwarePatcher.normalizeArSecret(etArSecret.text?.toString())
                presets.add(0, FirmwarePatcher.KeyPreset("kp_${System.currentTimeMillis()}", name, kHex, ar))
                FirmwarePatcher.savePresets(this, presets)
                renderPresets()
            }
            .setNegativeButton("取消", null).show()
    }

    private fun renderPresets() {
        presetContainer.removeAllViews()
        if (presets.isEmpty()) {
            presetContainer.addView(TextView(this).apply { text = "暂无预设"; textSize = 11.5f; setTextColor(Color.parseColor(CyberUi.MUTED)) })
            return
        }
        for (p in presets.take(3)) {
            val tag = makePillBtn("${p.name} 0x${p.keyHex}", CyberUi.BG, CyberUi.CYAN, CyberUi.BORDER).apply {
                textSize = 11f; setPadding(CyberUi.dp(8), CyberUi.dp(5), CyberUi.dp(8), CyberUi.dp(5))
                setOnClickListener { etKey16.setText(p.keyHex); etArSecret.setText(p.arSecret) }
                setOnLongClickListener {
                    presets.removeAll { it.id == p.id }; FirmwarePatcher.savePresets(this@FlashStudioActivity, presets); renderPresets(); true
                }
            }
            presetContainer.addView(tag, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                marginEnd = CyberUi.dp(6)
            })
        }
    }

    private fun updateDeviceSpinner(query: String) {
        val q = query.trim().lowercase(Locale.US)
        filteredDevices = allDevices.filter { item ->
            val tagOk = when (deviceFilterTag) {
                "FLASH" -> item.role.lowercase(Locale.US) != "trigger"
                "TRIGGER" -> item.role.lowercase(Locale.US) == "trigger"
                "G1", "G2", "G3" -> item.protocol == deviceFilterTag
                else -> true
            }
            val qOk = q.isEmpty() || item.model.lowercase(Locale.US).contains(q) ||
                item.id.lowercase(Locale.US).contains(q) || item.protocol.lowercase(Locale.US).contains(q)
            tagOk && qOk
        }
        val labels = filteredDevices.map { item ->
            val cached = if (FirmwarePatcher.hasCachedStock(this, item.toCatalogItem())) "★" else ""
            "$cached[${item.protocol}] ${item.model} (${item.id}) ${item.version}"
        }
        spDevice.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_item, labels).apply {
            setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        }
        focusedDevice = filteredDevices.firstOrNull()
        refreshStockStatus()
    }

    private fun refreshStockStatus() {
        val item = focusedDevice ?: run { tvStockStatus.text = "无匹配机型"; return }
        val cat = item.toCatalogItem()
        val cached = FirmwarePatcher.hasCachedStock(this, cat)
        tvStockStatus.text = "原厂: ${item.expectedFilename} · " + when {
            cached -> "本机已缓存（离线秒生）"
            item.urls.isNotEmpty() -> "生成时自动从官网下载并缓存"
            else -> "请手动导入本地原厂文件"
        }
        tvStockStatus.setTextColor(Color.parseColor(if (cached) CyberUi.GREEN else CyberUi.SUBTEXT))
    }

    private fun queryDisplayName(uri: Uri): String {
        contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) { val n = c.getString(0); if (!TextUtils.isEmpty(n)) return n }
        }
        return uri.lastPathSegment?.substringAfterLast('/') ?: "firmware.bin"
    }

    private fun importStockFirmware(uri: Uri) {
        val item = focusedDevice ?: return
        val fname = queryDisplayName(uri)
        appendLog("正在导入 ${item.model} 原厂固件: $fname ...")
        worker.execute {
            try {
                val raw = contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: throw IllegalStateException("无法读取文件")
                FirmwarePatcher.saveImportedStock(this, item.toCatalogItem(), raw, fname)
                appendLog("${item.model} 原厂固件校验通过并已缓存！")
                runOnUiThread { refreshStockStatus(); Toast.makeText(this, "原厂固件已缓存", Toast.LENGTH_SHORT).show() }
            } catch (e: Throwable) {
                appendLog("导入原厂固件失败: ${e.message}")
            }
        }
    }

    private fun generateAllSelectedFirmwares() {
        if (busyFlag.get()) return
        if (selectedDeviceIds.isEmpty()) {
            Toast.makeText(this, "请先在步骤 01 选择至少 1 台设备", Toast.LENGTH_SHORT).show()
            return
        }
        val key16 = validateKeyUi() ?: run { Toast.makeText(this, "请先输入合法的 16-bit 私有密钥", Toast.LENGTH_SHORT).show(); return }
        val arSecret = FirmwarePatcher.normalizeArSecret(etArSecret.text?.toString())
        val targets = selectedDeviceIds.toList()
        val optsSnapshot = targets.associateWith { perDeviceOptions[it]?.toMap() ?: emptyMap() }
        val wantContainer = makeG3Container

        busyFlag.set(true)
        refreshUi()
        appendLog("开始调用真 Python keypatch 批量生成 ${targets.size} 台设备定制固件...")

        worker.execute {
            val out = mutableListOf<FirmwarePatcher.GeneratedFirmware>()
            try {
                for (did in targets) {
                    val meta = allDevices.firstOrNull { it.id == did } ?: continue
                    appendLog("-> 处理 ${meta.model} (${meta.id}) ...")
                    val stockRaw = FirmwarePatcher.fetchOrLoadStock(this, meta.toCatalogItem()) { appendLog(it) }
                    val gen = MobileKeypatchBridge.generateFirmware(
                        this, did, stockRaw, key16, arSecret, optsSnapshot[did] ?: emptyMap(), wantContainer
                    )
                    out.add(gen)
                    appendLog("✓ 生成成功: ${gen.filename} (${gen.bytes.size}B, SHA256=${gen.info.sha256.take(12)}...)")
                }
                runOnUiThread {
                    generatedList.clear()
                    generatedList.addAll(out)
                    out.firstOrNull()?.let {
                        currentFirmware = it.info
                        cbManualConfirm.isChecked = false
                    }
                    renderGeneratedResults()
                    refreshStockStatus()
                    Toast.makeText(this, "已生成 ${out.size} 台定制固件！", Toast.LENGTH_SHORT).show()
                }
            } catch (e: Throwable) {
                appendLog("生成失败: ${e.message}")
            } finally {
                busyFlag.set(false)
                runOnUiThread { refreshUi() }
            }
        }
    }

    private fun renderGeneratedResults() {
        generatedResultsBox.removeAllViews()
        if (generatedList.isEmpty()) return
        for (gen in generatedList) {
            val box = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = CyberUi.box(this@FlashStudioActivity, "#0E201B", CyberUi.GREEN, 10)
                setPadding(CyberUi.dp(10), CyberUi.dp(8), CyberUi.dp(10), CyberUi.dp(8))
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = CyberUi.dp(6)
                }
            }
            box.addView(TextView(this).apply {
                text = "${gen.model} · ${gen.filename}"
                textSize = 12.5f; typeface = Typeface.DEFAULT_BOLD; setTextColor(Color.parseColor(CyberUi.GREEN))
            })
            box.addView(TextView(this).apply {
                text = "${gen.info.protocol} · ${gen.bytes.size}B · SHA256 ${gen.info.sha256.take(14)}..."
                textSize = 10.5f; typeface = Typeface.MONOSPACE; setTextColor(Color.parseColor(CyberUi.SUBTEXT))
                setPadding(0, CyberUi.dp(2), 0, CyberUi.dp(6))
            })
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            val btnSave = makePillBtn("导出保存", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply {
                textSize = 12f
                setOnClickListener {
                    pendingExportTarget = gen
                    exportFwLauncher.launch(gen.filename)
                }
            }
            val btnToFlash = makePillBtn("直达 OTG 刷机台 →", CyberUi.GREEN, CyberUi.BG, CyberUi.GREEN).apply {
                textSize = 12f
                setOnClickListener {
                    currentFirmware = gen.info
                    cbManualConfirm.isChecked = false
                    switchWorkspace(1)
                    refreshUi()
                }
            }
            row.addView(btnSave, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(6) })
            row.addView(btnToFlash, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.3f))
            box.addView(row)
            generatedResultsBox.addView(box)
        }
    }

    private fun generateDirectForFlasher() {
        if (busyFlag.get()) return
        val key16 = validateKeyUi() ?: run { Toast.makeText(this, "请先在「01 固件定制」设置合法密钥", Toast.LENGTH_SHORT).show(); return }
        val arSecret = FirmwarePatcher.normalizeArSecret(etArSecret.text?.toString())
        val dev = currentDevice
        // 优先使用 G3 V2.0 硬件直报匹配的机型，否则用步骤 01 已选第一台设备
        val targetMeta = (if (dev != null && dev.g3V2 && dev.g3DeviceId.isNotEmpty()) {
            allDevices.firstOrNull { FirmwareProbe.g3DeviceIdMatchesText(dev.g3DeviceId, it.expectedFilename.ifEmpty { it.id }) }
        } else null) ?: selectedDeviceIds.firstOrNull()?.let { id -> allDevices.firstOrNull { it.id == id } } ?: focusedDevice

        if (targetMeta == null) {
            Toast.makeText(this, "请先在步骤 01 选择目标机型", Toast.LENGTH_SHORT).show()
            return
        }
        val opts = perDeviceOptions[targetMeta.id]?.toMap() ?: emptyMap()
        busyFlag.set(true); refreshUi()
        appendLog("免导出直刷生成：${targetMeta.model} (${targetMeta.id})，已应用全部自定义选项...")
        worker.execute {
            try {
                val stockRaw = FirmwarePatcher.fetchOrLoadStock(this, targetMeta.toCatalogItem()) { appendLog(it) }
                val gen = MobileKeypatchBridge.generateFirmware(
                    this, targetMeta.id, stockRaw, key16, arSecret, opts, makeG3Container
                )
                runOnUiThread {
                    currentFirmware = gen.info
                    cbManualConfirm.isChecked = false
                    appendLog("内存固件已就绪: ${gen.filename} (${gen.bytes.size}B)，核对防变砖状态后即可点击刷入！")
                }
            } catch (e: Throwable) {
                appendLog("内存生成失败: ${e.message}")
            } finally {
                busyFlag.set(false)
                runOnUiThread { refreshUi() }
            }
        }
    }

    private fun loadExternalFirmware(uri: Uri) {
        val fname = queryDisplayName(uri)
        appendLog("正在解析外部固件: $fname ...")
        worker.execute {
            try {
                val bytes = contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: throw IllegalStateException("无法读取文件")
                val info = FirmwareProbe.inspect(bytes, fname)
                runOnUiThread {
                    currentFirmware = info
                    cbManualConfirm.isChecked = false
                    appendLog("已载入外部固件: ${info.filename} (${info.protocol} · ${info.payloadSize}B · valid=${info.valid})")
                    refreshUi()
                }
            } catch (e: Throwable) {
                appendLog("解析外部固件失败: ${e.message}")
            }
        }
    }

    private fun requestUsbPermission(device: UsbDevice) {
        val flags = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE
        } else PendingIntent.FLAG_UPDATE_CURRENT
        val pi = PendingIntent.getBroadcast(this, 0, Intent(ACTION_USB_PERMISSION).setPackage(packageName), flags)
        usbManager.requestPermission(device, pi)
    }

    private fun scanUsbDevices(requestPermissionIfMissing: Boolean) {
        if (busyFlag.get()) return
        val list = usbManager.deviceList.values.mapNotNull { GodoxUsbCatalog.classify(it) }
        if (list.isEmpty()) {
            currentDevice = null
            appendLog("未检测到神牛 G1/G2/G3 USB OTG 设备")
            refreshUi()
            return
        }
        val first = list.first()
        val usbDev = first.usbDevice!!
        if (!usbManager.hasPermission(usbDev)) {
            currentDevice = first
            appendLog("发现 ${first.displayTitle()}，正在申请 USB OTG 权限...")
            refreshUi()
            if (requestPermissionIfMissing) requestUsbPermission(usbDev)
            return
        }
        if (first.protocol == "G3") {
            appendLog("发现 G3 HID (${first.vidPidHex})，执行 A0 握手探测硬件 ID...")
            worker.execute {
                val probed = try {
                    AndroidFlashHidTransport(usbManager, usbDev).use { hid ->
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
                        if (probed.g3V2) "探测结果: G3 V2.0 直报 ID = '${probed.g3DeviceId}'"
                        else "探测结果: G3 Legacy（不上报型号，开刷前需勾选人工确认）"
                    )
                    if (probed.g3V2 && probed.g3DeviceId.isNotEmpty()) {
                        val hit = allDevices.firstOrNull {
                            FirmwareProbe.g3DeviceIdMatchesText(probed.g3DeviceId, it.expectedFilename.ifEmpty { it.id })
                        }
                        if (hit != null) {
                            selectDevice(hit.id, addToList = true)
                            renderDeviceOptionsPanel()
                            appendLog("已自动选中匹配机型: ${hit.model} (${hit.id})")
                        }
                    }
                    refreshUi()
                }
            }
        } else {
            currentDevice = first
            cbManualConfirm.isChecked = false
            appendLog("已连接 ${first.displayTitle()}")
            refreshUi()
        }
    }

    private data class SafetyCheck(val canFlash: Boolean, val needManual: Boolean, val text: String, val colorHex: String)

    private fun evaluateSafety(): SafetyCheck {
        val fw = currentFirmware
        val dry = swDryRun.isChecked
        val dev = currentDevice
        if (fw == null) return SafetyCheck(false, false, "请点上方「按当前配置现场内存生成」或「导入外部固件」。", CyberUi.SUBTEXT)
        if (!fw.valid) return SafetyCheck(false, false, "固件校验未通过：${fw.errors.joinToString("；")}", CyberUi.RED)
        if (dry) return SafetyCheck(true, false, "模拟演练模式：演练 ${fw.protocol} 协议流程，不写真实硬件。", CyberUi.CYAN)
        if (dev == null) return SafetyCheck(false, false, "未连接 ${fw.protocol} USB OTG 设备（可开启模拟演练或接入设备）。", CyberUi.AMBER)
        if (dev.usbDevice != null && !usbManager.hasPermission(dev.usbDevice)) {
            return SafetyCheck(false, false, "已检测到 ${dev.displayTitle()}，请点「扫描 USB」授权 OTG 访问。", CyberUi.AMBER)
        }
        if (dev.protocol != fw.protocol) return SafetyCheck(false, false, "跨代协议冲突（严禁刷写）：硬件 ${dev.protocol} ≠ 固件 ${fw.protocol}！", CyberUi.RED)
        if (dev.protocol == "G1" && fw.expectedPid != null && dev.pid != fw.expectedPid) {
            return SafetyCheck(false, false, "G1 芯片架构不匹配，已阻止刷写防变砖！", CyberUi.RED)
        }
        if (dev.protocol == "G3") {
            if (dev.g3V2) {
                if (dev.g3DeviceId.isNotEmpty() && FirmwareProbe.g3DeviceIdMatchesFirmware(dev.g3DeviceId, fw)) {
                    return SafetyCheck(true, false, "防变砖校验通过：G3 V2.0 直报 '${dev.g3DeviceId}' 与固件精确匹配！", CyberUi.GREEN)
                }
                return SafetyCheck(false, false, "型号冲突（已防砖拦截）：硬件 '${dev.g3DeviceId}' ≠ 固件 '${fw.g3ContainerName.ifEmpty { fw.filename }}'！", CyberUi.RED)
            } else if (fw.g3IsV2Container) {
                return SafetyCheck(false, false, "降级拦截：固件为 G3 V2.0 容器，但硬件表现为 Legacy，已阻止写入！", CyberUi.RED)
            }
        }
        val ok = cbManualConfirm.isChecked
        return SafetyCheck(
            ok, true,
            if (ok) "已人工确认型号与卡口一致，可以开始刷入 ${fw.protocol} 固件。"
            else "${dev.protocol} 底层不上报机型/卡口，请确认「${fw.filename}」与机身完全一致后勾选下方确认框。",
            if (ok) CyberUi.GREEN else CyberUi.AMBER
        )
    }

    private fun refreshUi() {
        val dev = currentDevice
        if (dev == null) {
            tvUsbPill.text = "USB 未连接"; tvUsbPill.setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            tvUsbDetail.text = "USB 设备：未连接（关机/拆电池后用 OTG 线接手机）"
        } else {
            val perm = dev.usbDevice?.let { usbManager.hasPermission(it) } ?: true
            tvUsbPill.text = if (perm) dev.protocol else "待授权"
            tvUsbPill.setTextColor(Color.parseColor(if (perm) CyberUi.GREEN else CyberUi.AMBER))
            tvUsbDetail.text = "USB 设备：${dev.displayTitle()}"
        }
        val fw = currentFirmware
        if (fw == null) {
            tvFwBadge.text = "待载入"
            tvFwDetail.text = "支持按上方全部自定义开关现场内存生成，或导入外部固件。"
        } else {
            tvFwBadge.text = if (fw.valid) "${fw.protocol} 就绪" else "无效"
            tvFwBadge.setTextColor(Color.parseColor(if (fw.valid) CyberUi.GREEN else CyberUi.RED))
            tvFwDetail.text = "待刷固件：${fw.filename} · ${fw.protocol} (${fw.formatId}) · ${fw.payloadSize}B"
        }
        val safety = evaluateSafety()
        tvSafetyBanner.text = safety.text
        tvSafetyBanner.setTextColor(Color.parseColor(safety.colorHex))
        cbManualConfirm.visibility = if (safety.needManual) View.VISIBLE else View.GONE

        val busy = busyFlag.get()
        btnGenerate.isEnabled = !busy; btnGenerate.alpha = if (busy) 0.45f else 1f
        btnDirectMemFlash.isEnabled = !busy; btnDirectMemFlash.alpha = if (busy) 0.45f else 1f
        val canFlash = !busy && safety.canFlash
        btnFlash.isEnabled = canFlash; btnFlash.alpha = if (canFlash) 1f else 0.45f
        btnCancel.isEnabled = busy; btnCancel.alpha = if (busy) 1f else 0.45f
    }

    private fun startFlashing() {
        val fw = currentFirmware ?: return
        val dev = currentDevice
        val dry = swDryRun.isChecked
        val verify = swVerify.isChecked
        if (!evaluateSafety().canFlash) return

        busyFlag.set(true); cancelFlag.set(false); pbProgress.progress = 0
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        refreshUi()

        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        val wakeLock = runCatching { pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "OpenFlashStudio:UsbFlashLock").apply { acquire(5 * 60 * 1000L) } }.getOrNull()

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
            runOnUiThread { pbProgress.progress = pct; tvStage.text = "$msg (${pct / 10}%)" }
            if (stage != "write" && stage != "verify") appendLog(msg)
        }

        worker.execute {
            try {
                if (dry) {
                    onProgress("init", 0, fw.payloadSize, "[演练] 预检通过"); Thread.sleep(200)
                    onProgress("erase", 1, 1, "[演练] 模拟擦除 Flash..."); Thread.sleep(300)
                    for (s in 1..20) {
                        if (cancelFlag.get()) throw RuntimeException("用户中止了演练")
                        Thread.sleep(50)
                        onProgress("write", fw.payloadSize * s / 20, fw.payloadSize, "[演练] 模拟写入 ($s/20)")
                    }
                    onProgress("done", fw.payloadSize, fw.payloadSize, "[演练] 完成（未触碰真实硬件）")
                } else {
                    val usbDev = dev?.usbDevice ?: throw FlashTransportError("未找到 USB 设备句柄")
                    when (fw.protocol) {
                        "G3" -> AndroidFlashHidTransport(usbManager, usbDev).use { hid ->
                            G3Flasher(hid).flash(fw, dev.g3V2, dev.g3DeviceId, false, onProgress) { cancelFlag.get() }
                        }
                        "G2" -> AndroidFlashDfuTransport(usbManager, usbDev, fw.g2Targets.firstOrNull()?.altSetting ?: 0).use { dfu ->
                            G2Flasher(dfu).flash(fw, verify, onProgress) { cancelFlag.get() }
                        }
                        "G1" -> AndroidFlashDfuTransport(usbManager, usbDev, 0).use { dfu ->
                            G1Flasher(dfu).flash(fw, verify, onProgress) { cancelFlag.get() }
                        }
                        else -> throw IllegalStateException("不支持的协议: ${fw.protocol}")
                    }
                }
                appendLog("刷写全部完成！可安全拔线并开机。")
            } catch (e: Throwable) {
                appendLog("刷写失败: ${e.message}")
                runOnUiThread { tvStage.text = "失败: ${e.message}" }
            } finally {
                runCatching { if (wakeLock?.isHeld == true) wakeLock.release() }
                busyFlag.set(false)
                runOnUiThread { window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); refreshUi() }
            }
        }
    }
}
