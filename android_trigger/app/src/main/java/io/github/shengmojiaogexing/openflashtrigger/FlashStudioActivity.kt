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
 * OpenFlash 固件定制生成 + USB-C OTG G1/G2/G3 一键直刷工作台（124 款全系覆盖）。
 */
class FlashStudioActivity : AppCompatActivity() {

    companion object {
        private const val ACTION_USB_PERMISSION = "io.github.shengmojiaogexing.openflashtrigger.FLASH_USB_PERM"
    }

    private lateinit var usbManager: UsbManager
    private val worker = Executors.newSingleThreadExecutor()
    private val busyFlag = AtomicBoolean(false)
    private val cancelFlag = AtomicBoolean(false)
    private val timeFmt = SimpleDateFormat("HH:mm:ss", Locale.US)

    private var allCatalog: List<FirmwarePatcher.DeviceCatalogItem> = emptyList()
    private var filteredCatalog: List<FirmwarePatcher.DeviceCatalogItem> = emptyList()
    private var deviceFilterTag: String = "ALL"
    private var activeWorkspace: Int = 0 // 0=固件定制, 1=G1-G3直刷
    private var selectedItem: FirmwarePatcher.DeviceCatalogItem? = null
    private var currentDevice: GodoxUsbDeviceInfo? = null
    private var currentFirmware: FirmwareProbe.FirmwareInfo? = null
    private var generatedOutput: FirmwarePatcher.GeneratedFirmware? = null
    private var presets: MutableList<FirmwarePatcher.KeyPreset> = mutableListOf()

    // UI refs
    private lateinit var btnTabCustom: TextView
    private lateinit var btnTabFlasher: TextView
    private lateinit var paneCustom: LinearLayout
    private lateinit var paneFlasher: LinearLayout
    private lateinit var filterRow: LinearLayout
    private lateinit var tvSync1: TextView
    private lateinit var tvSync0: TextView
    private lateinit var tvSyncDec: TextView
    private lateinit var tvUsbPill: TextView
    private lateinit var tvUsbDetail: TextView
    private lateinit var etKey16: EditText
    private lateinit var tvKeyStatus: TextView
    private lateinit var etArSecret: EditText
    private lateinit var tvArStatus: TextView
    private lateinit var presetContainer: LinearLayout
    private lateinit var etSearch: EditText
    private lateinit var spDevice: Spinner
    private lateinit var tvStockStatus: TextView
    private lateinit var btnGenerate: TextView
    private lateinit var btnExportFw: TextView
    private lateinit var tvFwBadge: TextView
    private lateinit var tvFwDetail: TextView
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
    ) { uri: Uri? ->
        if (uri != null) loadExternalFirmware(uri)
    }

    private val pickStockFwLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri: Uri? ->
        if (uri != null) importStockFirmware(uri)
    }

    private val exportFwLauncher = registerForActivityResult(
        ActivityResultContracts.CreateDocument("application/octet-stream")
    ) { uri: Uri? ->
        val gen = generatedOutput ?: return@registerForActivityResult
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
                    appendLog("检测到 USB OTG 设备接入，正在自动识别...")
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

        // 进入刷机台先释放引闪器模式可能占用的 USB HID 句柄，防止 G3 刷机争抢
        runCatching { TriggerHub.disconnect() }

        presets = FirmwarePatcher.loadPresets(this).toMutableList()
        allCatalog = runCatching { FirmwarePatcher.loadCatalog(this) }.getOrDefault(emptyList())
        filteredCatalog = allCatalog

        buildUi()

        val (lastKey, lastAr) = FirmwarePatcher.loadLastKeys(this)
        etKey16.setText(lastKey)
        etArSecret.setText(lastAr)
        renderPresets()
        updateDeviceSpinner("")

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

        appendLog("固件定制与刷机台就绪：已加载 ${allCatalog.size} 款神牛设备蓝图（G1 / G2 / G3）")
        scanUsbDevices(requestPermissionIfMissing = true)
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
            setPadding(CyberUi.dp(14), CyberUi.dp(14), CyberUi.dp(14), CyberUi.dp(24))
        }
        scroll.addView(root)

        // ==================== 顶栏 ====================
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, CyberUi.dp(14))
        }
        val btnBack = makePillBtn("返回", CyberUi.SURFACE, CyberUi.CYAN, CyberUi.BORDER).apply {
            setOnClickListener { finish() }
        }
        val titleCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(10), 0, CyberUi.dp(8), 0)
        }
        titleCol.addView(TextView(this).apply {
            text = "FIRMWARE STUDIO"
            textSize = 10f
            letterSpacing = 0.18f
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

        // ==================== 桌面版同款工作区切换栏（固件定制 | G1-G3 直刷） ====================
        val tabBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(4), CyberUi.dp(4), CyberUi.dp(4), CyberUi.dp(4))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(12)
            }
        }
        btnTabCustom = makePillBtn("01 固件定制 (124 机型)", CyberUi.ACCENT, CyberUi.BG, CyberUi.ACCENT).apply {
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

        // ==================== 卡 1：密钥与 AR 安全配置（对齐桌面版步骤 02） ====================
        val keyCard = makeCard("02 · 私有密钥 & 128-bit AR 独立加密")
        val keyRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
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
                if (etArSecret.text.isNullOrBlank()) {
                    etArSecret.setText(FirmwarePatcher.generateArSecret())
                }
                appendLog("已生成随机 16-bit 密钥 0x${String.format(Locale.US, "%04X", k)}")
            }
        }
        val btnPassKey = makePillBtn("口令", CyberUi.SURFACE_ALT, CyberUi.TEXT).apply {
            setOnClickListener { showPassphraseDialog() }
        }
        keyRow.addView(etKey16, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(6) })
        keyRow.addView(btnRandKey, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { marginEnd = CyberUi.dp(6) })
        keyRow.addView(btnPassKey)
        keyCard.addView(keyRow)

        tvKeyStatus = TextView(this).apply {
            textSize = 12f
            typeface = Typeface.MONOSPACE
            setPadding(0, CyberUi.dp(5), 0, CyberUi.dp(6))
        }
        keyCard.addView(tvKeyStatus)

        // 桌面版同款 SYNC1 / SYNC0 / DEC 三联读数格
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
            box.addView(TextView(this).apply {
                text = label; textSize = 9.5f; typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(CyberUi.MUTED))
            })
            val v = TextView(this).apply {
                text = "—"; textSize = 13f; typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(CyberUi.CYAN))
            }
            box.addView(v)
            return box to v
        }
        val (cS1, vS1) = makeStatCell("SYNC1")
        val (cS0, vS0) = makeStatCell("SYNC0")
        val (cDec, vDec) = makeStatCell("DEC")
        tvSync1 = vS1; tvSync0 = vS0; tvSyncDec = vDec
        syncRow.addView(cS1, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(6) })
        syncRow.addView(cS0, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(6) })
        syncRow.addView(cDec, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        keyCard.addView(syncRow)

        // AR 128-bit 密钥
        val arRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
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

        tvArStatus = TextView(this).apply {
            textSize = 11.5f
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            setPadding(0, CyberUi.dp(4), 0, CyberUi.dp(8))
        }
        keyCard.addView(tvArStatus)

        // 预设栏
        val presetBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        presetContainer = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val btnSavePreset = makePillBtn("+ 存预设", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply {
            setOnClickListener { showSavePresetDialog() }
        }
        presetBar.addView(presetContainer, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        presetBar.addView(btnSavePreset)
        keyCard.addView(presetBar)

        // ==================== 卡 2：01 设备选择与生成（对齐桌面版步骤 01 + 03） ====================
        val genCard = makeCard("01 · 选择机型与生成定制固件 (${allCatalog.size} 款全系)")
        val filterScroll = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false }
        filterRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        filterScroll.addView(filterRow)
        genCard.addView(filterScroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
            bottomMargin = CyberUi.dp(8)
        })
        renderFilterChips()
        etSearch = EditText(this).apply {
            hint = "搜索型号，如 AD100 / X3 / iT30 / V100 / AD600..."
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
        genCard.addView(etSearch)

        spDevice = Spinner(this).apply {
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE_ALT, CyberUi.BORDER, 10)
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(8)
            }
            onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
                override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                    this@FlashStudioActivity.selectedItem = filteredCatalog.getOrNull(position)
                    refreshStockStatus()
                }
                override fun onNothingSelected(parent: AdapterView<*>?) {}
            }
        }
        genCard.addView(spDevice)

        tvStockStatus = TextView(this).apply {
            textSize = 12f
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            setPadding(0, 0, 0, CyberUi.dp(10))
        }
        genCard.addView(tvStockStatus)

        val genBtnRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        btnGenerate = makePillBtn("生成定制固件", CyberUi.ACCENT, CyberUi.BG, CyberUi.ACCENT).apply {
            setOnClickListener { generateSelectedFirmware() }
        }
        val btnImportStock = makePillBtn("导入原厂", CyberUi.SURFACE_ALT, CyberUi.TEXT).apply {
            setOnClickListener { pickStockFwLauncher.launch(arrayOf("*/*")) }
        }
        btnExportFw = makePillBtn("导出保存", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply {
            isEnabled = false
            alpha = 0.45f
            setOnClickListener {
                val gen = generatedOutput ?: return@setOnClickListener
                exportFwLauncher.launch(gen.filename)
            }
        }
        genBtnRow.addView(btnGenerate, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.4f).apply { marginEnd = CyberUi.dp(6) })
        genBtnRow.addView(btnImportStock, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.9f).apply { marginEnd = CyberUi.dp(6) })
        genBtnRow.addView(btnExportFw, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.9f))
        genCard.addView(genBtnRow)
        val btnGoFlash = makePillBtn("生成后直达「G1-G3 USB 直刷台」 →", "#122620", CyberUi.GREEN, CyberUi.GREEN).apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = CyberUi.dp(8)
            }
            setOnClickListener { switchWorkspace(1) }
        }
        genCard.addView(btnGoFlash)
        paneCustom.addView(genCard)
        paneCustom.addView(keyCard)

        // ==================== 卡 3：USB-C OTG 三代合一刷机台 ====================
        tvFwBadge = TextView(this).apply {
            text = "待载入"
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE_ALT, CyberUi.BORDER, 99)
            setPadding(CyberUi.dp(9), CyberUi.dp(3), CyberUi.dp(9), CyberUi.dp(3))
        }
        val flashCard = makeCard("3. USB-C OTG 刷机台 (G1 / G2 / G3)", tvFwBadge)

        tvUsbDetail = TextView(this).apply {
            textSize = 12.5f
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            setPadding(0, 0, 0, CyberUi.dp(6))
        }
        flashCard.addView(tvUsbDetail)

        tvFwDetail = TextView(this).apply {
            text = "可在上方一键生成定制固件，或点下方导入任意 .bin / .dfu / .fri / .zip 刷入。"
            textSize = 12.5f
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            setPadding(0, 0, 0, CyberUi.dp(8))
        }
        flashCard.addView(tvFwDetail)

        val usbBtnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(10)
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
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = CyberUi.dp(4); bottomMargin = CyberUi.dp(8)
            }
        }
        swVerify = Switch(this).apply {
            text = "G1/G2 回读校验  "
            isChecked = true
            setTextColor(Color.parseColor(CyberUi.TEXT))
            textSize = 12.5f
        }
        swDryRun = Switch(this).apply {
            text = "模拟演练(不写硬件)"
            isChecked = false
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            textSize = 12.5f
            setOnCheckedChangeListener { _, _ -> refreshUi() }
        }
        optRow.addView(swVerify)
        optRow.addView(swDryRun)
        flashCard.addView(optRow)

        tvStage = TextView(this).apply {
            text = "待命"
            textSize = 12f
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            setPadding(0, 0, 0, CyberUi.dp(4))
        }
        flashCard.addView(tvStage)

        pbProgress = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 1000
            progress = 0
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, CyberUi.dp(9)).apply {
                bottomMargin = CyberUi.dp(10)
            }
        }
        flashCard.addView(pbProgress)

        val actRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        btnFlash = makePillBtn("一键刷入固件", CyberUi.GREEN, CyberUi.BG, CyberUi.GREEN).apply {
            setOnClickListener { startFlashing() }
        }
        btnCancel = makePillBtn("中止", "#3B1B22", CyberUi.RED, CyberUi.RED).apply {
            isEnabled = false
            alpha = 0.45f
            setOnClickListener {
                cancelFlag.set(true)
                appendLog("已请求中止刷写...")
            }
        }
        actRow.addView(btnFlash, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.5f).apply { marginEnd = CyberUi.dp(8) })
        actRow.addView(btnCancel, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.7f))
        flashCard.addView(actRow)
        paneFlasher.addView(flashCard)

        // ==================== 卡 4：实时控制台日志 ====================
        val logCard = makeCard("运行日志")
        svLog = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, CyberUi.dp(170))
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(8), CyberUi.dp(6), CyberUi.dp(8), CyberUi.dp(6))
        }
        tvLog = TextView(this).apply {
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            textSize = 11f
            typeface = Typeface.MONOSPACE
            setTextIsSelectable(true)
        }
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
        val s1 = (k ushr 8) and 0xFF
        val s0 = k and 0xFF
        tvKeyStatus.text = "密钥有效 · 100% 全 ID 物理隔离通过"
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
                    appendLog("口令派生成功 -> 0x${String.format(Locale.US, "%04X", k)}")
                }
            }
            .setNegativeButton("取消", null)
            .show()
    }

    private fun showSavePresetDialog() {
        val k = validateKeyUi() ?: run {
            Toast.makeText(this, "请先输入合法的 4 位 HEX 密钥", Toast.LENGTH_SHORT).show()
            return
        }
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
                appendLog("已保存密钥预设「$name」(0x$kHex)")
            }
            .setNegativeButton("取消", null)
            .show()
    }

    private fun renderPresets() {
        presetContainer.removeAllViews()
        if (presets.isEmpty()) {
            presetContainer.addView(TextView(this).apply {
                text = "暂无预设"
                textSize = 11.5f
                setTextColor(Color.parseColor(CyberUi.MUTED))
            })
            return
        }
        for (p in presets.take(3)) {
            val tag = makePillBtn("${p.name} 0x${p.keyHex}", CyberUi.BG, CyberUi.CYAN, CyberUi.BORDER).apply {
                textSize = 11f
                setPadding(CyberUi.dp(8), CyberUi.dp(5), CyberUi.dp(8), CyberUi.dp(5))
                setOnClickListener {
                    etKey16.setText(p.keyHex)
                    etArSecret.setText(p.arSecret)
                    appendLog("已切换预设「${p.name}」(0x${p.keyHex})")
                }
                setOnLongClickListener {
                    presets.removeAll { it.id == p.id }
                    FirmwarePatcher.savePresets(this@FlashStudioActivity, presets)
                    renderPresets()
                    true
                }
            }
            presetContainer.addView(tag, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                marginEnd = CyberUi.dp(6)
            })
        }
    }

    private fun updateDeviceSpinner(query: String) {
        val q = query.trim().lowercase(Locale.US)
        filteredCatalog = allCatalog.filter { item ->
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
        val labels = filteredCatalog.map { item ->
            val cached = if (FirmwarePatcher.hasCachedStock(this, item)) "★" else ""
            "$cached[${item.protocol}] ${item.model} (${item.id}) ${item.version}"
        }
        val adapter = ArrayAdapter(this, android.R.layout.simple_spinner_item, labels).apply {
            setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item)
        }
        spDevice.adapter = adapter
        selectedItem = filteredCatalog.firstOrNull()
        refreshStockStatus()
    }

    private fun refreshStockStatus() {
        val item = selectedItem
        if (item == null) {
            tvStockStatus.text = "无匹配设备"
            return
        }
        val cached = FirmwarePatcher.hasCachedStock(this, item)
        tvStockStatus.text = buildString {
            append("原厂固件: ${item.expectedFilename.ifEmpty { item.id + item.ext }}")
            append(if (cached) " · 本机已缓存（离线秒生）" else if (item.urls.isNotEmpty()) " · 生成时自动从神牛官网下载" else " · 需手动导入原厂文件")
        }
        tvStockStatus.setTextColor(Color.parseColor(if (cached) CyberUi.GREEN else CyberUi.SUBTEXT))
    }

    private fun queryDisplayName(uri: Uri): String {
        contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) {
                val n = c.getString(0)
                if (!TextUtils.isEmpty(n)) return n
            }
        }
        return uri.lastPathSegment?.substringAfterLast('/') ?: "firmware.bin"
    }

    private fun importStockFirmware(uri: Uri) {
        val item = selectedItem ?: return
        val fname = queryDisplayName(uri)
        appendLog("正在导入 ${item.model} 原厂固件: $fname ...")
        worker.execute {
            try {
                val raw = contentResolver.openInputStream(uri)?.use { it.readBytes() }
                    ?: throw IllegalStateException("无法读取文件")
                FirmwarePatcher.saveImportedStock(this, item, raw, fname)
                appendLog("${item.model} 原厂固件校验通过并已缓存！")
                runOnUiThread {
                    refreshStockStatus()
                    Toast.makeText(this, "原厂固件已缓存", Toast.LENGTH_SHORT).show()
                }
            } catch (e: Throwable) {
                appendLog("导入原厂固件失败: ${e.message}")
            }
        }
    }

    private fun generateSelectedFirmware() {
        if (busyFlag.get()) return
        val item = selectedItem ?: return
        val key16 = validateKeyUi() ?: run {
            Toast.makeText(this, "请先输入合法的 16-bit 私有密钥", Toast.LENGTH_SHORT).show()
            return
        }
        val arSecret = FirmwarePatcher.normalizeArSecret(etArSecret.text?.toString())
        busyFlag.set(true)
        refreshUi()
        appendLog("开始为 ${item.model} (${item.id}) 生成定制固件 (KEY=0x${String.format(Locale.US, "%04X", key16)})...")

        worker.execute {
            try {
                val bp = FirmwarePatcher.loadBlueprint(this, item.id)
                    ?: throw IllegalStateException("蓝图包中未找到 ${item.id}")
                val stockRaw = FirmwarePatcher.fetchOrLoadStock(this, item) { appendLog(it) }
                val gen = FirmwarePatcher.applyBlueprint(stockRaw, bp, key16, arSecret)
                runOnUiThread {
                    generatedOutput = gen
                    currentFirmware = gen.info
                    cbManualConfirm.isChecked = false
                    refreshStockStatus()
                    appendLog("定制固件生成成功: ${gen.filename} (${gen.bytes.size}B, SHA256=${gen.info.sha256.take(12)}...)")
                    Toast.makeText(this, "已生成 ${gen.filename}，可直接刷入或导出", Toast.LENGTH_SHORT).show()
                }
            } catch (e: Throwable) {
                appendLog("生成固件失败: ${e.message}")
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
                val bytes = contentResolver.openInputStream(uri)?.use { it.readBytes() }
                    ?: throw IllegalStateException("无法读取文件")
                val info = FirmwareProbe.inspect(bytes, fname)
                runOnUiThread {
                    generatedOutput = null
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
        } else {
            PendingIntent.FLAG_UPDATE_CURRENT
        }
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
                    // 若硬件直报了 G3 V2.0 ID，自动把上方机型搜索框精准定位过去！
                    if (probed.g3V2 && probed.g3DeviceId.isNotEmpty()) {
                        val hit = allCatalog.firstOrNull {
                            FirmwareProbe.g3DeviceIdMatchesText(probed.g3DeviceId, it.expectedFilename.ifEmpty { it.id })
                        }
                        if (hit != null) {
                            etSearch.setText(hit.id)
                            appendLog("已自动匹配机型目录: ${hit.model} (${hit.id})")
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
        if (fw == null) return SafetyCheck(false, false, "请先在上方「生成定制固件」或点「导入外部固件」。", CyberUi.SUBTEXT)
        if (!fw.valid) return SafetyCheck(false, false, "固件校验未通过：${fw.errors.joinToString("；")}", CyberUi.RED)
        if (dry) return SafetyCheck(true, false, "模拟演练模式：演练 ${fw.protocol} 协议流程，不写真实硬件。", CyberUi.CYAN)
        if (dev == null) return SafetyCheck(false, false, "未连接 ${fw.protocol} USB OTG 设备（可打开模拟演练或接入设备）。", CyberUi.AMBER)
        if (dev.usbDevice != null && !usbManager.hasPermission(dev.usbDevice)) {
            return SafetyCheck(false, false, "已检测到 ${dev.displayTitle()}，请点击「扫描 USB」授权 OTG 访问。", CyberUi.AMBER)
        }
        if (dev.protocol != fw.protocol) {
            return SafetyCheck(false, false, "跨代协议冲突（严禁刷写）：硬件 ${dev.protocol} ≠ 固件 ${fw.protocol}！", CyberUi.RED)
        }
        if (dev.protocol == "G1" && fw.expectedPid != null && dev.pid != fw.expectedPid) {
            return SafetyCheck(false, false, "G1 芯片架构不匹配（期望 PID 0x${fw.expectedPid.toString(16)}），已阻止刷写防变砖！", CyberUi.RED)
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
            else "${dev.protocol} 底层不上报具体机型/卡口，请确认「${fw.filename}」与机身一致后勾选下方确认框。",
            if (ok) CyberUi.GREEN else CyberUi.AMBER
        )
    }

    private fun refreshUi() {
        val dev = currentDevice
        if (dev == null) {
            tvUsbPill.text = "USB 未连接"
            tvUsbPill.setTextColor(Color.parseColor(CyberUi.SUBTEXT))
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
            tvFwDetail.text = "可在上方一键生成定制固件，或导入任意 .bin / .dfu / .fri / .zip。"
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
        btnGenerate.isEnabled = !busy
        btnGenerate.alpha = if (busy) 0.45f else 1f
        val canExport = !busy && generatedOutput != null
        btnExportFw.isEnabled = canExport
        btnExportFw.alpha = if (canExport) 1f else 0.45f
        val canFlash = !busy && safety.canFlash
        btnFlash.isEnabled = canFlash
        btnFlash.alpha = if (canFlash) 1f else 0.45f
        btnCancel.isEnabled = busy
        btnCancel.alpha = if (busy) 1f else 0.45f
    }

    private fun startFlashing() {
        val fw = currentFirmware ?: return
        val dev = currentDevice
        val dry = swDryRun.isChecked
        val verify = swVerify.isChecked
        if (!evaluateSafety().canFlash) return

        busyFlag.set(true)
        cancelFlag.set(false)
        pbProgress.progress = 0
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        refreshUi()

        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        val wakeLock = runCatching {
            pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "OpenFlashStudio:UsbFlashLock").apply { acquire(5 * 60 * 1000L) }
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
            if (stage != "write" && stage != "verify") appendLog(msg)
        }

        worker.execute {
            try {
                if (dry) {
                    onProgress("init", 0, fw.payloadSize, "[演练] 预检通过")
                    Thread.sleep(200)
                    onProgress("erase", 1, 1, "[演练] 模拟擦除 Flash...")
                    Thread.sleep(300)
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
                runOnUiThread {
                    window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                    refreshUi()
                }
            }
        }
    }
}
