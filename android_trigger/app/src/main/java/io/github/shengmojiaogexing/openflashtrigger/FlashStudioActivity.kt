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
import android.widget.CheckBox
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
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
 * OpenFlash 固件工坊（三步聚焦向导 + 底部固定主操作栏 + 全功能真 Python keypatch + G1/G2/G3 OTG 直刷）
 *
 * Step 1 · 选设备   : 2 列可视化机型卡片一键点选（支持搜索/分类/多选/USB 自动识别定位）
 * Step 2 · 配密钥与功能 : 超大焦点密钥卡 + 功率范围选择器 + 清爽精简的每机型全部真实开关（支持展开详情）
 * Step 3 · 生成与刷机 : 固件结果卡（导出/直刷）+ USB-C OTG 防变砖刷机台 + 外部固件导入
 */
class FlashStudioActivity : AppCompatActivity() {

    companion object {
        private const val ACTION_USB_PERMISSION = "io.github.shengmojiaogexing.openflashtrigger.FLASH_USB_PERM"

        private val MIN_POWER_CHOICES = listOf(
            "stock" to "原版默认",
            "256" to "1/256",
            "512" to "1/512",
            "1024" to "1/1024（推荐）",
            "2048" to "1/2048（实验）",
            "4096" to "1/4096（高风险）",
            "8192" to "1/8192（高风险）"
        )
        private val MAX_POWER_CHOICES = listOf(
            "stock" to "1/1（原版）",
            "1.1" to "1.1/1（推荐）",
            "1.3" to "1.3/1（高风险）"
        )
    }

    private lateinit var usbManager: UsbManager
    private val worker = Executors.newSingleThreadExecutor()
    private val busyFlag = AtomicBoolean(false)
    private val cancelFlag = AtomicBoolean(false)
    private val timeFmt = SimpleDateFormat("HH:mm:ss", Locale.US)

    private var activeStep: Int = 0 // 0=选设备, 1=配密钥与功能, 2=生成与刷机
    private var allDevices: List<MobileKeypatchBridge.FullDeviceMeta> = emptyList()
    private var deviceFilterTag: String = "ALL"
    private var searchQuery: String = ""
    private val selectedDeviceIds = mutableListOf<String>()
    private var importStockTarget: MobileKeypatchBridge.FullDeviceMeta? = null

    private val appliedPower = mutableMapOf<String, String>()
    private var globalMinPower: String = "1024"
    private var globalMaxPower: String = "1.1"
    private var makeG3Container: Boolean = false
    private var showOptionDetails: Boolean = false
    private val perDeviceOptions = LinkedHashMap<String, MutableMap<String, Any>>()

    private var currentDevice: GodoxUsbDeviceInfo? = null
    private var currentFirmware: FirmwareProbe.FirmwareInfo? = null
    private val generatedList = mutableListOf<FirmwarePatcher.GeneratedFirmware>()
    private var pendingExportTarget: FirmwarePatcher.GeneratedFirmware? = null
    private var presets: MutableList<FirmwarePatcher.KeyPreset> = mutableListOf()
    private val logLines = mutableListOf<String>()

    // 顶栏与步骤条
    private lateinit var tvUsbPill: TextView
    private val stepPills = arrayOfNulls<TextView>(3)
    private val stepPanes = arrayOfNulls<View>(3)
    private lateinit var tvBottomHint: TextView
    private lateinit var btnBottomPrimary: TextView

    // Step 1
    private lateinit var usbAutoBanner: LinearLayout
    private lateinit var tvUsbAutoText: TextView
    private lateinit var filterRow: LinearLayout
    private lateinit var etSearch: EditText
    private lateinit var deviceGrid: LinearLayout

    // Step 2
    private lateinit var etKey16: EditText
    private lateinit var tvKeyStatus: TextView
    private lateinit var tvArSummary: TextView
    private lateinit var presetRow: LinearLayout
    private lateinit var tvPowerRangeBadge: TextView
    private lateinit var tvMinPowerVal: TextView
    private lateinit var tvMaxPowerVal: TextView
    private lateinit var btnToggleDetail: TextView
    private lateinit var optionsContainer: LinearLayout
    private lateinit var swG3Container: Switch

    // Step 3
    private lateinit var tvFlashUsbTitle: TextView
    private lateinit var tvFlashUsbSub: TextView
    private lateinit var generatedListBox: LinearLayout
    private lateinit var tvSelectedFwCard: TextView
    private lateinit var tvSafetyBanner: TextView
    private lateinit var cbManualConfirm: CheckBox
    private lateinit var swVerify: Switch
    private lateinit var swDryRun: Switch
    private lateinit var progressPanel: LinearLayout
    private lateinit var tvStage: TextView
    private lateinit var tvPct: TextView
    private lateinit var pbProgress: ProgressBar
    private lateinit var btnCancelFlash: TextView

    private val pickExternalFwLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri: Uri? -> if (uri != null) loadExternalFirmware(uri) }

    private val pickStockFwLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri: Uri? -> if (uri != null) importStockFirmware(uri) }

    // 选择包含口令的 txt/key 文件：按原始字节 SHA-256 前 128 位派生 AR 密钥并自动填入。
    private val pickArSecretLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument()
    ) { uri: Uri? -> if (uri != null) importArSecretFile(uri) }

    private val exportFwLauncher = registerForActivityResult(
        ActivityResultContracts.CreateDocument("application/octet-stream")
    ) { uri: Uri? ->
        val gen = pendingExportTarget ?: return@registerForActivityResult
        if (uri != null) {
            worker.execute {
                try {
                    contentResolver.openOutputStream(uri)?.use { it.write(gen.bytes) }
                    appendLog("已导出: ${gen.filename} (${gen.bytes.size}B)")
                    runOnUiThread { Toast.makeText(this, "已保存 ${gen.filename}", Toast.LENGTH_SHORT).show() }
                } catch (e: Throwable) {
                    appendLog("导出失败: ${e.message}")
                    runOnUiThread { Toast.makeText(this, "导出失败: ${e.message}", Toast.LENGTH_SHORT).show() }
                }
            }
        }
    }

    private val usbReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            when (intent.action) {
                ACTION_USB_PERMISSION -> {
                    val granted = intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false)
                    appendLog(if (granted) "已获取 USB OTG 权限" else "用户拒绝了 USB OTG 权限")
                    if (granted) scanUsbDevices(requestPermissionIfMissing = false)
                }
                UsbManager.ACTION_USB_DEVICE_ATTACHED -> {
                    appendLog("检测到 USB OTG 接入")
                    scanUsbDevices(requestPermissionIfMissing = true)
                }
                UsbManager.ACTION_USB_DEVICE_DETACHED -> {
                    appendLog("USB OTG 已断开")
                    if (!busyFlag.get()) {
                        currentDevice = null
                        refreshAllUi()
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
        buildRootUi()
        UpdateManager.ensureChecked(this)

        val (lastKey, lastAr) = FirmwarePatcher.loadLastKeys(this)
        etKey16.setText(lastKey)
        currentArSecret = lastAr
        validateKeyUi()
        renderPresets()
        switchStep(0)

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

        appendLog("正在初始化内置 Python 3.12 keypatch 引擎...")
        worker.execute {
            try {
                val devs = MobileKeypatchBridge.loadAllDevices(this)
                runOnUiThread {
                    allDevices = devs
                    if (selectedDeviceIds.isEmpty()) {
                        devs.firstOrNull { it.id == "ad100" }?.let { ensureDeviceSelected(it.id, select = true) }
                            ?: devs.firstOrNull()?.let { ensureDeviceSelected(it.id, select = true) }
                    }
                    renderDeviceGrid()
                    renderDeviceOptionsPanel()
                    refreshAllUi()
                    appendLog("就绪：已加载 ${devs.size} 款Godox设备")
                    scanUsbDevices(requestPermissionIfMissing = true)
                }
            } catch (e: Throwable) {
                appendLog("引擎初始化失败: ${e.message}")
                runOnUiThread { Toast.makeText(this, "引擎初始化失败: ${e.message}", Toast.LENGTH_LONG).show() }
            }
        }
    }

    private var currentArSecret: String = ""

    override fun onDestroy() {
        runCatching { unregisterReceiver(usbReceiver) }
        worker.shutdownNow()
        super.onDestroy()
    }

    // =========================================================================
    // 根骨架：顶栏 + 3 步聚焦导航条 + 内容区 + 固定底部主操作栏
    // =========================================================================
    private fun buildRootUi() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor(CyberUi.BG))
        }

        // 1. 极简单行顶栏 (52dp)
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(CyberUi.dp(14), CyberUi.dp(10), CyberUi.dp(14), CyberUi.dp(8))
        }
        val btnBack = makeCompactBtn("←", CyberUi.SURFACE, CyberUi.TEXT).apply {
            setPadding(CyberUi.dp(12), CyberUi.dp(6), CyberUi.dp(12), CyberUi.dp(6))
            setOnClickListener {
                if (activeStep > 0 && !busyFlag.get()) switchStep(activeStep - 1) else finish()
            }
        }
        val tvTitle = TextView(this).apply {
            text = "固件工坊"
            textSize = 18f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
            setPadding(CyberUi.dp(10), 0, 0, 0)
        }
        tvUsbPill = TextView(this).apply {
            text = "USB 未连"
            textSize = 11f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 99)
            setPadding(CyberUi.dp(10), CyberUi.dp(5), CyberUi.dp(10), CyberUi.dp(5))
            setOnClickListener {
                scanUsbDevices(requestPermissionIfMissing = true)
                switchStep(2)
            }
        }
        val btnLog = makeCompactBtn("日志", CyberUi.SURFACE, CyberUi.SUBTEXT).apply {
            textSize = 11.5f
            setPadding(CyberUi.dp(9), CyberUi.dp(5), CyberUi.dp(9), CyberUi.dp(5))
            setOnClickListener { showLogDialog() }
        }
        topBar.addView(btnBack)
        topBar.addView(tvTitle, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        topBar.addView(tvUsbPill, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { marginEnd = CyberUi.dp(6) })
        topBar.addView(btnLog)
        root.addView(topBar)

        // 2. 三步聚焦导航条（1 选设备 · 2 配密钥与功能 · 3 生成与刷机）
        val stepper = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(4), CyberUi.dp(4), CyberUi.dp(4), CyberUi.dp(4))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                marginStart = CyberUi.dp(14); marginEnd = CyberUi.dp(14); bottomMargin = CyberUi.dp(10)
            }
        }
        val labels = arrayOf("1 选设备", "2 配密钥与功能", "3 刷机与导出")
        for (i in 0..2) {
            val pill = TextView(this).apply {
                text = labels[i]
                textSize = 12.5f
                typeface = Typeface.DEFAULT_BOLD
                gravity = Gravity.CENTER
                setPadding(CyberUi.dp(6), CyberUi.dp(8), CyberUi.dp(6), CyberUi.dp(8))
                setOnClickListener { if (!busyFlag.get()) switchStep(i) }
            }
            stepPills[i] = pill
            stepper.addView(pill, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        }
        root.addView(stepper)

        // 3. 中部可滚动内容容器（每次只显示当前 1 步，绝不堆叠杂乱长页！）
        val bodyFrame = FrameLayout(this)
        val p0 = buildStep1DevicePane()
        val p1 = buildStep2ConfigPane()
        val p2 = buildStep3FlashPane()
        stepPanes[0] = p0; stepPanes[1] = p1; stepPanes[2] = p2
        bodyFrame.addView(p0); bodyFrame.addView(p1); bodyFrame.addView(p2)
        root.addView(bodyFrame, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))

        // 4. 固定底部主操作栏（拇指区唯一视觉焦点）
        val bottomBar = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor(CyberUi.SURFACE))
            setPadding(CyberUi.dp(14), CyberUi.dp(10), CyberUi.dp(14), CyberUi.dp(14))
        }
        bottomBar.addView(View(this).apply {
            setBackgroundColor(Color.parseColor(CyberUi.BORDER))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, CyberUi.dp(1)).apply { bottomMargin = CyberUi.dp(8) }
        })
        tvBottomHint = TextView(this).apply {
            textSize = 11.5f
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            isSingleLine = true
            ellipsize = TextUtils.TruncateAt.END
            setPadding(0, 0, 0, CyberUi.dp(8))
        }
        btnBottomPrimary = TextView(this).apply {
            textSize = 15f
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor(CyberUi.BG))
            background = CyberUi.gradientBox(this@FlashStudioActivity, CyberUi.CYAN, CyberUi.ACCENT, 12)
            setPadding(CyberUi.dp(16), CyberUi.dp(13), CyberUi.dp(16), CyberUi.dp(13))
            setOnClickListener { onPrimaryCtaClicked() }
        }
        bottomBar.addView(tvBottomHint)
        bottomBar.addView(btnBottomPrimary)
        root.addView(bottomBar)

        setContentView(root)
    }

    // =========================================================================
    // STEP 1: 选设备（直观 2 列卡片网格，点一下即选中）
    // =========================================================================
    private fun buildStep1DevicePane(): View {
        val scroll = ScrollView(this).apply { isFillViewport = true }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(14), CyberUi.dp(2), CyberUi.dp(14), CyberUi.dp(18))
        }

        // USB 自动识别快捷横幅（仅接入设备时显示）
        usbAutoBanner = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            visibility = View.GONE
            background = CyberUi.box(this@FlashStudioActivity, "#0E251F", CyberUi.GREEN, 12)
            setPadding(CyberUi.dp(12), CyberUi.dp(10), CyberUi.dp(12), CyberUi.dp(10))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(10)
            }
        }
        tvUsbAutoText = TextView(this).apply {
            textSize = 12.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.GREEN))
        }
        val btnQuickJump = makeCompactBtn("去刷机 →", CyberUi.GREEN, CyberUi.BG).apply {
            textSize = 11.5f
            setOnClickListener { switchStep(2) }
        }
        usbAutoBanner.addView(tvUsbAutoText, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(8) })
        usbAutoBanner.addView(btnQuickJump)
        col.addView(usbAutoBanner)

        // 搜索框
        etSearch = EditText(this).apply {
            hint = "搜索型号：AD100 / X3Pro / V100 / iT30..."
            setHintTextColor(Color.parseColor(CyberUi.MUTED))
            setTextColor(Color.parseColor(CyberUi.TEXT))
            textSize = 14f
            isSingleLine = true
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(14), CyberUi.dp(11), CyberUi.dp(14), CyberUi.dp(11))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(10)
            }
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
                override fun afterTextChanged(s: Editable?) {
                    searchQuery = s?.toString().orEmpty()
                    renderDeviceGrid()
                }
            })
        }
        col.addView(etSearch)

        // 精简分类胶囊 + 跳过生成直接刷外部固件入口
        val catRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(10)
            }
        }
        val fScroll = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false }
        filterRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        fScroll.addView(filterRow)
        catRow.addView(fScroll, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        col.addView(catRow)
        renderFilterChips()

        col.addView(TextView(this).apply {
            text = "轻点卡片勾选设备（可多选）；长按卡片可导入离线原版固件"
            textSize = 11f
            setTextColor(Color.parseColor(CyberUi.MUTED))
            setPadding(CyberUi.dp(2), 0, 0, CyberUi.dp(8))
        })

        // 2 列可视化设备卡片网格
        deviceGrid = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(deviceGrid)

        scroll.addView(col)
        return scroll
    }

    // =========================================================================
    // STEP 2: 配密钥与功能（大号焦点密钥 + 清晰功率范围 + 精简高级开关）
    // =========================================================================
    private fun buildStep2ConfigPane(): View {
        val scroll = ScrollView(this).apply { isFillViewport = true }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(14), CyberUi.dp(2), CyberUi.dp(14), CyberUi.dp(20))
        }

        // ---- 焦点卡 A：私有密钥 ----
        val keyCard = makeSectionCard("私有密钥")
        val keyHero = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 14)
            setPadding(CyberUi.dp(14), CyberUi.dp(8), CyberUi.dp(10), CyberUi.dp(8))
        }
        keyHero.addView(TextView(this).apply {
            text = "0x"
            textSize = 18f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.MUTED))
            setPadding(0, 0, CyberUi.dp(4), 0)
        })
        etKey16 = EditText(this).apply {
            hint = "25FB"
            setHintTextColor(Color.parseColor(CyberUi.MUTED))
            setTextColor(Color.parseColor(CyberUi.CYAN))
            textSize = 26f
            typeface = Typeface.create(Typeface.MONOSPACE, Typeface.BOLD)
            background = null
            isSingleLine = true
            inputType = InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
                override fun afterTextChanged(s: Editable?) { validateKeyUi() }
            })
        }
        val btnRand = makeCompactBtn("随机", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply {
            setOnClickListener {
                val k = FirmwarePatcher.randomKey16()
                etKey16.setText(String.format(Locale.US, "%04X", k))
                if (currentArSecret.isBlank()) currentArSecret = FirmwarePatcher.generateArSecret()
                validateKeyUi()
            }
        }
        val btnPass = makeCompactBtn("口令", CyberUi.SURFACE_ALT, CyberUi.TEXT).apply {
            setOnClickListener { showPassphraseDialog() }
        }
        keyHero.addView(etKey16, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        keyHero.addView(btnRand, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { marginEnd = CyberUi.dp(6) })
        keyHero.addView(btnPass)
        keyCard.addView(keyHero)

        tvKeyStatus = TextView(this).apply {
            textSize = 12f
            setPadding(CyberUi.dp(2), CyberUi.dp(6), 0, CyberUi.dp(8))
        }
        keyCard.addView(tvKeyStatus)

        // 紧凑 AR 独立密钥状态行（点击弹窗编辑/随机/清空，绝不占满屏！）
        val arBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(10), CyberUi.dp(8), CyberUi.dp(10), CyberUi.dp(8))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(8)
            }
            setOnClickListener { showArSecretDialog() }
        }
        tvArSummary = TextView(this).apply {
            textSize = 12f
            setTextColor(Color.parseColor(CyberUi.TEXT))
        }
        val btnArFile = TextView(this).apply {
            text = "文件派生"
            textSize = 11.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.CYAN))
            setPadding(0, 0, CyberUi.dp(10), 0)
            setOnClickListener { pickArSecretLauncher.launch(arrayOf("*/*")) }
        }
        val btnEditAr = TextView(this).apply {
            text = "配置 →"
            textSize = 11.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.CYAN))
        }
        arBar.addView(tvArSummary, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        arBar.addView(btnArFile)
        arBar.addView(btnEditAr)
        keyCard.addView(arBar)

        // 密钥预设横向胶囊条
        val pBar = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        val pScroll = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false }
        presetRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        pScroll.addView(presetRow)
        val btnSaveP = makeCompactBtn("+ 存预设", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply {
            textSize = 11.5f
            setOnClickListener { showSavePresetDialog() }
        }
        pBar.addView(pScroll, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(6) })
        pBar.addView(btnSaveP)
        keyCard.addView(pBar)
        col.addView(keyCard)

        // ---- 焦点卡 B：功率范围设定（美观双胶囊选择器） ----
        tvPowerRangeBadge = TextView(this).apply {
            text = "1/1024 ~ 1.1/1"
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.CYAN))
            background = CyberUi.box(this@FlashStudioActivity, "#0C2135", CyberUi.CYAN, 99)
            setPadding(CyberUi.dp(9), CyberUi.dp(3), CyberUi.dp(9), CyberUi.dp(3))
        }
        val pwrCard = makeSectionCard("功率范围", tvPowerRangeBadge)
        val pwrRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }

        val (minBox, minTv) = makeSelectorTile("最低功率", "1/1024") {
            val labels = MIN_POWER_CHOICES.map { it.second }.toTypedArray()
            AlertDialog.Builder(this).setTitle("选择最低功率").setItems(labels) { _, idx ->
                previewPower("min_power", MIN_POWER_CHOICES[idx].first)
            }.show()
        }
        val (maxBox, maxTv) = makeSelectorTile("最高功率", "1.1/1") {
            val labels = MAX_POWER_CHOICES.map { it.second }.toTypedArray()
            AlertDialog.Builder(this).setTitle("选择最高功率").setItems(labels) { _, idx ->
                previewPower("max_power", MAX_POWER_CHOICES[idx].first)
            }.show()
        }
        tvMinPowerVal = minTv; tvMaxPowerVal = maxTv
        pwrRow.addView(minBox, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(8) })
        pwrRow.addView(maxBox, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        pwrCard.addView(pwrRow)
        col.addView(pwrCard)

        // ---- 焦点卡 C：设备专属增强功能（清爽开关 + 详情可切换） ----
        btnToggleDetail = makeCompactBtn("详情", CyberUi.SURFACE_ALT, CyberUi.SUBTEXT).apply {
            textSize = 11.5f
            setOnClickListener {
                showOptionDetails = !showOptionDetails
                text = if (showOptionDetails) "收起详情" else "详情"
                renderDeviceOptionsPanel()
            }
        }
        val optCard = makeSectionCard("设备功能开关", btnToggleDetail)
        optionsContainer = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        optCard.addView(optionsContainer)

        swG3Container = Switch(this).apply {
            text = "同时打包 G3 V2.0 容器文件"
            textSize = 12.5f
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            setPadding(0, CyberUi.dp(6), 0, 0)
            setOnCheckedChangeListener { _, checked -> makeG3Container = checked }
        }
        optCard.addView(swG3Container)
        col.addView(optCard)

        scroll.addView(col)
        return scroll
    }

    // =========================================================================
    // STEP 3: 生成结果 & USB-C OTG 一键直刷
    // =========================================================================
    private fun buildStep3FlashPane(): View {
        val scroll = ScrollView(this).apply { isFillViewport = true }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(14), CyberUi.dp(2), CyberUi.dp(14), CyberUi.dp(20))
        }

        // ---- 卡 A：USB OTG 硬件连接状态 ----
        val btnScan = makeCompactBtn("重新扫描", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply {
            textSize = 11.5f
            setOnClickListener { scanUsbDevices(requestPermissionIfMissing = true) }
        }
        val usbCard = makeSectionCard("USB-C OTG 硬件", btnScan)
        tvFlashUsbTitle = TextView(this).apply {
            text = "未连接设备"
            textSize = 16f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
        }
        tvFlashUsbSub = TextView(this).apply {
            text = "请将设备关机（部分灯具需拆电池），用支持数据传输的 OTG 线连接手机。"
            textSize = 12f
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            setPadding(0, CyberUi.dp(4), 0, 0)
        }
        usbCard.addView(tvFlashUsbTitle)
        usbCard.addView(tvFlashUsbSub)
        col.addView(usbCard)

        // ---- 卡 B：固件队列（已生成列表 + 导入外部固件） ----
        val btnPickExt = makeCompactBtn("导入本地文件", CyberUi.SURFACE_ALT, CyberUi.TEXT).apply {
            textSize = 11.5f
            setOnClickListener { pickExternalFwLauncher.launch(arrayOf("*/*")) }
        }
        val fwCard = makeSectionCard("待刷固件", btnPickExt)
        tvSelectedFwCard = TextView(this).apply {
            text = "尚未载入固件，可返回前一步生成，或右上角导入 .bin / .dfu / .fri / .zip"
            textSize = 12.5f
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(11), CyberUi.dp(9), CyberUi.dp(11), CyberUi.dp(9))
        }
        fwCard.addView(tvSelectedFwCard)

        generatedListBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, CyberUi.dp(8), 0, 0)
        }
        fwCard.addView(generatedListBox)
        col.addView(fwCard)

        // ---- 卡 C：防变砖安全核验与刷写控制 ----
        val safeCard = makeSectionCard("安全核验")
        tvSafetyBanner = TextView(this).apply {
            textSize = 13f
            typeface = Typeface.DEFAULT_BOLD
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(11), CyberUi.dp(10), CyberUi.dp(11), CyberUi.dp(10))
        }
        safeCard.addView(tvSafetyBanner)

        cbManualConfirm = CheckBox(this).apply {
            text = "我已人工核对机身型号与卡口完全一致"
            setTextColor(Color.parseColor(CyberUi.AMBER))
            textSize = 12.5f
            visibility = View.GONE
            setPadding(0, CyberUi.dp(6), 0, 0)
            setOnCheckedChangeListener { _, _ -> refreshAllUi() }
        }
        safeCard.addView(cbManualConfirm)

        val swRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, CyberUi.dp(10), 0, 0)
        }
        swVerify = Switch(this).apply { text = "G1/G2 回读校验  "; isChecked = true; setTextColor(Color.parseColor(CyberUi.TEXT)); textSize = 12.5f }
        swDryRun = Switch(this).apply {
            text = "模拟演练"; isChecked = false; setTextColor(Color.parseColor(CyberUi.SUBTEXT)); textSize = 12.5f
            setOnCheckedChangeListener { _, _ -> refreshAllUi() }
        }
        swRow.addView(swVerify); swRow.addView(swDryRun)
        safeCard.addView(swRow)

        // 刷写实时进度面板（仅刷写中/完成后展示）
        progressPanel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.CYAN, 10)
            setPadding(CyberUi.dp(12), CyberUi.dp(10), CyberUi.dp(12), CyberUi.dp(10))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = CyberUi.dp(10)
            }
        }
        val pTop = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        tvStage = TextView(this).apply { text = "准备中..."; textSize = 12.5f; setTextColor(Color.parseColor(CyberUi.TEXT)) }
        tvPct = TextView(this).apply { text = "0%"; textSize = 14f; typeface = Typeface.MONOSPACE; setTextColor(Color.parseColor(CyberUi.CYAN)) }
        pTop.addView(tvStage, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        pTop.addView(tvPct)
        progressPanel.addView(pTop)

        pbProgress = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 1000; progress = 0
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, CyberUi.dp(8)).apply {
                topMargin = CyberUi.dp(6); bottomMargin = CyberUi.dp(8)
            }
        }
        progressPanel.addView(pbProgress)

        btnCancelFlash = makeCompactBtn("中止刷写", "#3B1B22", CyberUi.RED).apply {
            setOnClickListener { cancelFlag.set(true); appendLog("已请求中止刷写") }
        }
        progressPanel.addView(btnCancelFlash)
        safeCard.addView(progressPanel)
        col.addView(safeCard)

        scroll.addView(col)
        return scroll
    }

    // =========================================================================
    // UI 组件辅助
    // =========================================================================
    private fun makeSectionCard(title: String, rightAction: View? = null): LinearLayout {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 16)
            setPadding(CyberUi.dp(14), CyberUi.dp(12), CyberUi.dp(14), CyberUi.dp(14))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(12)
            }
        }
        val hdr = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(10)
            }
        }
        hdr.addView(TextView(this).apply {
            text = title; textSize = 14.5f; typeface = Typeface.DEFAULT_BOLD; setTextColor(Color.parseColor(CyberUi.TEXT))
        }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        if (rightAction != null) hdr.addView(rightAction)
        card.addView(hdr)
        return card
    }

    private fun makeCompactBtn(label: String, bgHex: String, fgHex: String): TextView =
        TextView(this).apply {
            text = label
            textSize = 12.5f
            typeface = Typeface.DEFAULT_BOLD
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor(fgHex))
            background = CyberUi.box(this@FlashStudioActivity, bgHex, CyberUi.BORDER, 9)
            setPadding(CyberUi.dp(11), CyberUi.dp(7), CyberUi.dp(11), CyberUi.dp(7))
        }

    private fun makeSelectorTile(label: String, initialValue: String, onClick: () -> Unit): Pair<LinearLayout, TextView> {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(12), CyberUi.dp(10), CyberUi.dp(12), CyberUi.dp(10))
            setOnClickListener { onClick() }
        }
        box.addView(TextView(this).apply {
            text = label; textSize = 11f; setTextColor(Color.parseColor(CyberUi.SUBTEXT))
        })
        val valRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            setPadding(0, CyberUi.dp(4), 0, 0)
        }
        val tv = TextView(this).apply {
            text = initialValue; textSize = 15f; typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
        }
        val arrow = TextView(this).apply {
            text = "▾"; textSize = 13f; setTextColor(Color.parseColor(CyberUi.CYAN))
        }
        valRow.addView(tv, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        valRow.addView(arrow)
        box.addView(valRow)
        return box to tv
    }

    /** 精简桌面版冗长括号文案，让手机端主标题一眼看清重点 */
    private fun shortOptionTitle(raw: String): String {
        val idx = raw.indexOfAny(charArrayOf('（', '('))
        val clean = if (idx > 2) raw.substring(0, idx).trim() else raw.trim()
        return clean.ifEmpty { raw }
    }

    private fun appendLog(msg: String) {
        val line = "[${timeFmt.format(Date())}] $msg"
        synchronized(logLines) {
            logLines.add(line)
            if (logLines.size > 120) logLines.removeAt(0)
        }
    }

    private fun showLogDialog() {
        val text = synchronized(logLines) {
            if (logLines.isEmpty()) "暂无日志" else logLines.joinToString("\n")
        }
        val sv = ScrollView(this).apply { setPadding(CyberUi.dp(16), CyberUi.dp(10), CyberUi.dp(16), CyberUi.dp(10)) }
        sv.addView(TextView(this).apply {
            this.text = text; textSize = 11.5f; typeface = Typeface.MONOSPACE; setTextIsSelectable(true)
        })
        AlertDialog.Builder(this)
            .setTitle("运行日志")
            .setView(sv)
            .setPositiveButton("关闭", null)
            .setNeutralButton("清空") { _, _ -> synchronized(logLines) { logLines.clear() } }
            .show()
    }

    // =========================================================================
    // 步骤切换与底部主操作栏驱动
    // =========================================================================
    private fun switchStep(step: Int) {
        activeStep = step.coerceIn(0, 2)
        for (i in 0..2) {
            stepPanes[i]?.visibility = if (i == activeStep) View.VISIBLE else View.GONE
            val on = i == activeStep
            stepPills[i]?.apply {
                background = if (on) CyberUi.box(this@FlashStudioActivity, CyberUi.ACCENT, CyberUi.ACCENT, 9) else null
                setTextColor(Color.parseColor(if (on) CyberUi.BG else CyberUi.SUBTEXT))
            }
        }
        if (activeStep == 1) renderDeviceOptionsPanel()
        refreshAllUi()
    }

    private fun onPrimaryCtaClicked() {
        if (busyFlag.get()) return
        when (activeStep) {
            0 -> {
                if (selectedDeviceIds.isEmpty()) {
                    Toast.makeText(this, "请先轻点至少 1 台设备卡片", Toast.LENGTH_SHORT).show()
                    return
                }
                switchStep(1)
            }
            1 -> generateAllSelectedFirmwares()
            2 -> startFlashing()
        }
    }

    // =========================================================================
    // Step 1 逻辑：2 列设备卡片网格
    // =========================================================================
    private fun renderFilterChips() {
        filterRow.removeAllViews()
        val tags = listOf("ALL" to "全部", "FLASH" to "闪光灯", "TRIGGER" to "引闪器", "CACHED" to "已缓存", "G3" to "G3", "G2" to "G2", "G1" to "G1")
        tags.forEach { (code, label) ->
            val on = deviceFilterTag == code
            filterRow.addView(
                CyberUi.chip(
                    this, label, null,
                    if (on) "#0C2135" else CyberUi.SURFACE,
                    if (on) CyberUi.CYAN else CyberUi.BORDER,
                    if (on) CyberUi.CYAN else CyberUi.SUBTEXT
                ) {
                    deviceFilterTag = code
                    renderFilterChips()
                    renderDeviceGrid()
                }.apply {
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                        marginEnd = CyberUi.dp(6)
                    }
                }
            )
        }
    }

    private fun ensureDeviceSelected(deviceId: String, select: Boolean) {
        val meta = allDevices.firstOrNull { it.id == deviceId } ?: return
        if (select) {
            if (deviceId !in selectedDeviceIds) selectedDeviceIds.add(deviceId)
            if (deviceId !in perDeviceOptions) {
                val defaults = LinkedHashMap<String, Any>()
                meta.options.forEach { o -> if (o.defaultVal != null) defaults[o.id] = o.defaultVal }
                perDeviceOptions[deviceId] = defaults
                for ((axis, value) in appliedPower) {
                    defaults.putAll(MobileKeypatchBridge.powerChange(meta, axis, value).patch)
                }
            }
        } else {
            selectedDeviceIds.remove(deviceId)
        }
    }

    private fun renderDeviceGrid() {
        deviceGrid.removeAllViews()
        if (allDevices.isEmpty()) {
            deviceGrid.addView(TextView(this).apply {
                text = "正在加载全系 125 款设备库..."
                textSize = 13f; gravity = Gravity.CENTER; setTextColor(Color.parseColor(CyberUi.SUBTEXT))
                setPadding(0, CyberUi.dp(32), 0, CyberUi.dp(32))
            })
            return
        }
        val q = searchQuery.trim().lowercase(Locale.US)
        val list = allDevices.filter { item ->
            val tagOk = when (deviceFilterTag) {
                "FLASH" -> item.role.lowercase(Locale.US) != "trigger"
                "TRIGGER" -> item.role.lowercase(Locale.US) == "trigger"
                "CACHED" -> FirmwarePatcher.hasCachedStock(this, item.toCatalogItem())
                "G1", "G2", "G3" -> item.protocol == deviceFilterTag
                else -> true
            }
            val qOk = q.isEmpty() || item.model.lowercase(Locale.US).contains(q) ||
                item.id.lowercase(Locale.US).contains(q) || item.protocol.lowercase(Locale.US).contains(q)
            tagOk && qOk
        }
        if (list.isEmpty()) {
            deviceGrid.addView(TextView(this).apply {
                text = "未找到匹配机型"; textSize = 13f; gravity = Gravity.CENTER
                setTextColor(Color.parseColor(CyberUi.MUTED)); setPadding(0, CyberUi.dp(28), 0, CyberUi.dp(28))
            })
            return
        }

        // 已选机型置顶展示，方便核对
        val ordered = list.sortedByDescending { it.id in selectedDeviceIds }
        var row: LinearLayout? = null
        ordered.forEachIndexed { idx, meta ->
            if (idx % 2 == 0) {
                row = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                        bottomMargin = CyberUi.dp(8)
                    }
                }
                deviceGrid.addView(row)
            }
            val isSel = meta.id in selectedDeviceIds
            val cached = FirmwarePatcher.hasCachedStock(this, meta.toCatalogItem())
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = CyberUi.box(
                    this@FlashStudioActivity,
                    if (isSel) "#102728" else CyberUi.SURFACE,
                    if (isSel) CyberUi.CYAN else CyberUi.BORDER,
                    12
                )
                setPadding(CyberUi.dp(11), CyberUi.dp(10), CyberUi.dp(11), CyberUi.dp(10))
                setOnClickListener {
                    ensureDeviceSelected(meta.id, select = !isSel)
                    renderDeviceGrid()
                    refreshAllUi()
                }
                setOnLongClickListener {
                    importStockTarget = meta
                    Toast.makeText(this@FlashStudioActivity, "选择 ${meta.model} 原版固件文件", Toast.LENGTH_SHORT).show()
                    pickStockFwLauncher.launch(arrayOf("*/*"))
                    true
                }
            }
            val top = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
            top.addView(TextView(this).apply {
                text = meta.model
                textSize = 13.5f
                typeface = Typeface.DEFAULT_BOLD
                isSingleLine = true
                ellipsize = TextUtils.TruncateAt.END
                setTextColor(Color.parseColor(if (isSel) CyberUi.CYAN else CyberUi.TEXT))
            }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            if (isSel) {
                top.addView(TextView(this).apply {
                    text = "✓"; textSize = 13f; typeface = Typeface.DEFAULT_BOLD; setTextColor(Color.parseColor(CyberUi.CYAN))
                })
            }
            card.addView(top)

            val sub = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
                setPadding(0, CyberUi.dp(5), 0, 0)
            }
            sub.addView(TextView(this).apply {
                text = "${meta.protocol} · ${meta.version.ifEmpty { meta.id }}"
                textSize = 10.5f; typeface = Typeface.MONOSPACE; setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            if (cached) {
                sub.addView(TextView(this).apply {
                    text = "● 已缓存"; textSize = 10f; setTextColor(Color.parseColor(CyberUi.GREEN))
                })
            }
            card.addView(sub)

            row?.addView(card, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                if (idx % 2 == 0) marginEnd = CyberUi.dp(8)
            })
        }
        if (ordered.size % 2 == 1) row?.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
    }

    // =========================================================================
    // Step 2 逻辑：密钥、AR 弹窗、功率范围、清爽选项列表
    // =========================================================================
    private fun validateKeyUi(): Int? {
        val raw = etKey16.text?.toString().orEmpty().trim()
        val k = FirmwarePatcher.parseKeyText(raw)
        val arLabel = FirmwarePatcher.arSecurityLabel(currentArSecret)
        tvArSummary.text = "AR 抗重放密钥：$arLabel"

        if (k == null) {
            tvKeyStatus.text = "请输入 4 位十六进制密钥（0-9, A-F）"
            tvKeyStatus.setTextColor(Color.parseColor(CyberUi.AMBER))
            return null
        }
        val err = FirmwarePatcher.validateKey16(k)
        if (err != null) {
            tvKeyStatus.text = "冲突：$err"
            tvKeyStatus.setTextColor(Color.parseColor(CyberUi.RED))
            return null
        }
        val s1 = (k ushr 8) and 0xFF; val s0 = k and 0xFF
        tvKeyStatus.text = String.format(Locale.US, "● 有效 · SYNC1=0x%02X · SYNC0=0x%02X · DEC=%d", s1, s0, k)
        tvKeyStatus.setTextColor(Color.parseColor(CyberUi.GREEN))
        FirmwarePatcher.saveLastKeys(this, String.format(Locale.US, "%04X", k), FirmwarePatcher.normalizeArSecret(currentArSecret))
        return k
    }

    private fun showArSecretDialog() {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(18), CyberUi.dp(12), CyberUi.dp(18), CyberUi.dp(6))
        }
        val inp = EditText(this).apply {
            hint = "32位 HEX 或自定义口令（留空兼容 16-bit）"
            setText(currentArSecret)
            typeface = Typeface.MONOSPACE
            textSize = 13f
        }
        box.addView(inp)
        AlertDialog.Builder(this)
            .setTitle("128-bit AR 独立加密密钥")
            .setMessage("开启抗重放时生效；同一套引闪器与闪光灯需使用相同的 16-bit 密钥与 AR 安全密钥。\n可点上方「文件派生」选择包含口令的 txt：对文件原始字节做 SHA-256，取前 128 位自动填入（同一文件各端一致，勿改换行）。")
            .setView(box)
            .setPositiveButton("确定") { _, _ ->
                currentArSecret = FirmwarePatcher.normalizeArSecret(inp.text?.toString())
                validateKeyUi()
            }
            .setNeutralButton("随机 128-bit") { _, _ ->
                currentArSecret = FirmwarePatcher.generateArSecret()
                validateKeyUi()
                Toast.makeText(this, "已生成 128-bit 随机 AR 密钥", Toast.LENGTH_SHORT).show()
            }
            .setNegativeButton("清空兼容") { _, _ ->
                currentArSecret = ""
                validateKeyUi()
            }
            .show()
    }

    private fun showPassphraseDialog() {
        val inp = EditText(this).apply { hint = "输入任意口令（确定性派生 16-bit 密钥）" }
        AlertDialog.Builder(this)
            .setTitle("从口令派生私有密钥")
            .setView(inp)
            .setPositiveButton("派生") { _, _ ->
                val p = inp.text?.toString()?.trim().orEmpty()
                if (p.isNotEmpty()) {
                    etKey16.setText(String.format(Locale.US, "%04X", FirmwarePatcher.deriveKey16FromPassphrase(p)))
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
                presets.add(0, FirmwarePatcher.KeyPreset("kp_${System.currentTimeMillis()}", name, kHex, currentArSecret))
                FirmwarePatcher.savePresets(this, presets)
                renderPresets()
            }
            .setNegativeButton("取消", null).show()
    }

    private fun renderPresets() {
        presetRow.removeAllViews()
        if (presets.isEmpty()) {
            presetRow.addView(TextView(this).apply { text = "暂无预设"; textSize = 11.5f; setTextColor(Color.parseColor(CyberUi.MUTED)) })
            return
        }
        presets.forEach { p ->
            val arTag = if (p.arSecret.isNotBlank()) " · AR" else ""
            presetRow.addView(
                CyberUi.chip(this, "${p.name} 0x${p.keyHex}$arTag", null, CyberUi.BG, CyberUi.BORDER, CyberUi.CYAN) {
                    etKey16.setText(p.keyHex)
                    currentArSecret = p.arSecret
                    validateKeyUi()
                }.apply {
                    setOnLongClickListener {
                        presets.removeAll { it.id == p.id }
                        FirmwarePatcher.savePresets(this@FlashStudioActivity, presets)
                        renderPresets()
                        true
                    }
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                        marginEnd = CyberUi.dp(6)
                    }
                }
            )
        }
    }

    private fun previewPower(axis: String, value: String) {
        val changes = allDevices.filter { it.id in selectedDeviceIds }.associateWith {
            MobileKeypatchBridge.powerChange(it, axis, value)
        }
        val lines = changes.map { (device, change) -> "${device.name} · ${change.summary}" }
        val title = if (axis == "min_power") "最低功率" else "最高功率"
        AlertDialog.Builder(this).setTitle("预览$title")
            .setMessage(lines.joinToString("\n").ifEmpty { "应用于随后选择的设备" })
            .setNegativeButton("取消", null)
            .setPositiveButton("应用") { _, _ ->
                appliedPower[axis] = value
                if (axis == "min_power") globalMinPower = value else globalMaxPower = value
                for ((device, change) in changes) {
                    perDeviceOptions[device.id]?.putAll(change.patch)
                }
                val minLbl = if (globalMinPower == "stock") "原生" else "1/$globalMinPower"
                val maxLbl = if (globalMaxPower == "stock") "1/1" else "$globalMaxPower/1"
                tvMinPowerVal.text = minLbl
                tvMaxPowerVal.text = maxLbl
                tvPowerRangeBadge.text = "$minLbl ~ $maxLbl"
                renderDeviceOptionsPanel()
            }.show()
    }

    private fun renderDeviceOptionsPanel() {
        optionsContainer.removeAllViews()
        if (selectedDeviceIds.isEmpty()) {
            optionsContainer.addView(TextView(this).apply {
                text = "请先在步骤 1 选择设备"; textSize = 12f; setTextColor(Color.parseColor(CyberUi.MUTED))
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

            // 设备标题分组线
            val devHdr = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
                setPadding(CyberUi.dp(2), CyberUi.dp(6), CyberUi.dp(2), CyberUi.dp(6))
            }
            devHdr.addView(TextView(this).apply {
                text = meta.model; textSize = 13.5f; typeface = Typeface.DEFAULT_BOLD; setTextColor(Color.parseColor(CyberUi.CYAN))
            }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            devHdr.addView(TextView(this).apply {
                text = "${meta.protocol} · ${meta.version.ifEmpty { meta.id }}"; textSize = 11f; typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(CyberUi.MUTED))
            })
            optionsContainer.addView(devHdr)

            if (meta.options.isEmpty()) {
                optionsContainer.addView(TextView(this).apply {
                    text = "标准私有密钥补丁（无额外开关）"; textSize = 11.5f; setTextColor(Color.parseColor(CyberUi.MUTED))
                    setPadding(CyberUi.dp(4), 0, 0, CyberUi.dp(8))
                })
                continue
            }

            for (opt in meta.options) {
                val item = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    background = CyberUi.box(this@FlashStudioActivity, CyberUi.BG, CyberUi.BORDER, 10)
                    setPadding(CyberUi.dp(11), CyberUi.dp(9), CyberUi.dp(11), CyberUi.dp(9))
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                        bottomMargin = CyberUi.dp(6)
                    }
                }
                val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                val titleRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
                titleRow.addView(TextView(this).apply {
                    text = shortOptionTitle(opt.label)
                    textSize = 13f
                    setTextColor(Color.parseColor(CyberUi.TEXT))
                })
                if (opt.risk.equals("high", ignoreCase = true)) {
                    titleRow.addView(TextView(this).apply {
                        text = "高风险"; textSize = 9.5f; typeface = Typeface.DEFAULT_BOLD
                        setTextColor(Color.parseColor(CyberUi.RED))
                        background = CyberUi.box(this@FlashStudioActivity, "#3B1B22", CyberUi.RED, 6)
                        setPadding(CyberUi.dp(5), CyberUi.dp(1), CyberUi.dp(5), CyberUi.dp(1))
                        layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                            marginStart = CyberUi.dp(6)
                        }
                    })
                }
                row.addView(titleRow, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(8) })

                when (opt.type.lowercase(Locale.US)) {
                    "bool" -> {
                        val cur = (curOpts[opt.id] as? Boolean) ?: (opt.defaultVal as? Boolean) ?: false
                        row.addView(Switch(this).apply {
                            isChecked = cur
                            setOnCheckedChangeListener { _, checked -> curOpts[opt.id] = checked }
                        })
                    }
                    "enum", "select" -> {
                        val curStr = curOpts[opt.id]?.toString() ?: opt.defaultVal?.toString().orEmpty()
                        val curLabel = opt.choices.firstOrNull { it.value == curStr }?.label ?: curStr
                        val pill = makeCompactBtn("${shortOptionTitle(curLabel)} ▾", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply {
                            textSize = 12f
                            setOnClickListener {
                                val labels = opt.choices.map { it.label }.toTypedArray()
                                AlertDialog.Builder(this@FlashStudioActivity)
                                    .setTitle(shortOptionTitle(opt.label))
                                    .setItems(labels) { _, idx ->
                                        opt.choices.getOrNull(idx)?.let {
                                            curOpts[opt.id] = it.value
                                            renderDeviceOptionsPanel()
                                        }
                                    }.show()
                            }
                        }
                        row.addView(pill)
                    }
                    "int" -> {
                        val vals = (opt.minVal..opt.maxVal).toList()
                        val curInt = (curOpts[opt.id] as? Number)?.toInt() ?: (opt.defaultVal as? Number)?.toInt() ?: opt.minVal
                        val pill = makeCompactBtn("$curInt ▾", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply {
                            textSize = 12f
                            setOnClickListener {
                                AlertDialog.Builder(this@FlashStudioActivity)
                                    .setTitle(shortOptionTitle(opt.label))
                                    .setItems(vals.map { it.toString() }.toTypedArray()) { _, idx ->
                                        curOpts[opt.id] = vals[idx]
                                        renderDeviceOptionsPanel()
                                    }.show()
                            }
                        }
                        row.addView(pill)
                    }
                }
                item.addView(row)
                if (showOptionDetails && opt.description.isNotEmpty()) {
                    item.addView(TextView(this).apply {
                        text = opt.description; textSize = 11f
                        setTextColor(Color.parseColor(CyberUi.SUBTEXT))
                        setPadding(0, CyberUi.dp(5), 0, 0)
                    })
                }
                optionsContainer.addView(item)
            }
        }
    }

    // =========================================================================
    // 固件生成 / 导入 / USB OTG 探测与刷写
    // =========================================================================
    private fun queryDisplayName(uri: Uri): String {
        contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) { val n = c.getString(0); if (!TextUtils.isEmpty(n)) return n }
        }
        return uri.lastPathSegment?.substringAfterLast('/') ?: "firmware.bin"
    }

    private fun importArSecretFile(uri: Uri) {
        val name = queryDisplayName(uri)
        worker.execute {
            try {
                val raw = contentResolver.openInputStream(uri)?.use { it.readBytes() }
                    ?: throw IllegalStateException("无法读取文件")
                if (raw.isEmpty()) throw IllegalArgumentException("文件为空")
                val sec = FirmwarePatcher.deriveArSecretFromFileBytes(raw)
                runOnUiThread {
                    currentArSecret = sec
                    validateKeyUi()
                    appendLog("AR 密钥文件派生: $name -> SHA-256 前 128 位 ${sec.take(8)}…（完整值已填入 AR 密钥）")
                    Toast.makeText(this, "已从 $name 派生 128-bit AR 密钥并自动填入", Toast.LENGTH_LONG).show()
                }
            } catch (e: Throwable) {
                appendLog("AR 密钥文件派生失败: ${e.message}")
                runOnUiThread { Toast.makeText(this, "AR 密钥文件派生失败: ${e.message}", Toast.LENGTH_LONG).show() }
            }
        }
    }

    private fun importStockFirmware(uri: Uri) {
        val item = importStockTarget ?: return
        val fname = queryDisplayName(uri)
        appendLog("导入 ${item.model} 原版固件: $fname")
        worker.execute {
            try {
                val raw = contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: throw IllegalStateException("无法读取文件")
                FirmwarePatcher.saveImportedStock(this, item.toCatalogItem(), raw, fname)
                appendLog("${item.model} 原版固件校验通过并已缓存")
                runOnUiThread { renderDeviceGrid(); Toast.makeText(this, "${item.model} 原版固件已缓存", Toast.LENGTH_SHORT).show() }
            } catch (e: Throwable) {
                appendLog("导入原版失败: ${e.message}")
                runOnUiThread { Toast.makeText(this, "校验失败: ${e.message}", Toast.LENGTH_LONG).show() }
            }
        }
    }

    private fun generateAllSelectedFirmwares() {
        if (busyFlag.get()) return
        if (selectedDeviceIds.isEmpty()) { switchStep(0); return }
        val key16 = validateKeyUi() ?: run { Toast.makeText(this, "请先输入合法的 4 位 HEX 密钥", Toast.LENGTH_SHORT).show(); return }
        val arSecret = FirmwarePatcher.normalizeArSecret(currentArSecret)
        val targets = selectedDeviceIds.toList()
        val optsSnapshot = targets.associateWith { perDeviceOptions[it]?.toMap() ?: emptyMap() }
        val wantContainer = makeG3Container

        busyFlag.set(true)
        refreshAllUi()
        appendLog("开始生成 ${targets.size} 台设备定制固件 (KEY=0x${String.format(Locale.US, "%04X", key16)})")

        worker.execute {
            val out = mutableListOf<FirmwarePatcher.GeneratedFirmware>()
            try {
                for (did in targets) {
                    val meta = allDevices.firstOrNull { it.id == did } ?: continue
                    runOnUiThread { tvBottomHint.text = "正在生成 ${meta.model}..." }
                    val stockRaw = FirmwarePatcher.fetchOrLoadStock(this, meta.toCatalogItem()) { appendLog(it) }
                    val gen = MobileKeypatchBridge.generateFirmware(
                        this, did, stockRaw, key16, arSecret, optsSnapshot[did] ?: emptyMap(), wantContainer
                    )
                    out.add(gen)
                    appendLog("✓ 生成成功: ${gen.filename} (${gen.bytes.size}B)")
                }
                runOnUiThread {
                    generatedList.clear()
                    generatedList.addAll(out)
                    out.firstOrNull()?.let {
                        currentFirmware = it.info
                        cbManualConfirm.isChecked = false
                    }
                    renderGeneratedList()
                    switchStep(2)
                    Toast.makeText(this, "已生成 ${out.size} 台定制固件", Toast.LENGTH_SHORT).show()
                }
            } catch (e: Throwable) {
                appendLog("生成失败: ${e.message}")
                runOnUiThread { Toast.makeText(this, "生成失败: ${e.message}", Toast.LENGTH_LONG).show() }
            } finally {
                busyFlag.set(false)
                runOnUiThread { refreshAllUi() }
            }
        }
    }

    private fun renderGeneratedList() {
        generatedListBox.removeAllViews()
        if (generatedList.isEmpty()) return
        for (gen in generatedList) {
            val isCur = currentFirmware?.sha256 == gen.info.sha256
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = CyberUi.box(
                    this@FlashStudioActivity,
                    if (isCur) "#0E251F" else CyberUi.BG,
                    if (isCur) CyberUi.GREEN else CyberUi.BORDER,
                    10
                )
                setPadding(CyberUi.dp(10), CyberUi.dp(8), CyberUi.dp(10), CyberUi.dp(8))
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = CyberUi.dp(6)
                }
                setOnClickListener {
                    currentFirmware = gen.info
                    cbManualConfirm.isChecked = false
                    renderGeneratedList()
                    refreshAllUi()
                }
            }
            val infoCol = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            infoCol.addView(TextView(this).apply {
                text = "${if (isCur) "● " else ""}${gen.model} (${gen.info.protocol})"
                textSize = 13f; typeface = Typeface.DEFAULT_BOLD
                setTextColor(Color.parseColor(if (isCur) CyberUi.GREEN else CyberUi.TEXT))
            })
            infoCol.addView(TextView(this).apply {
                text = "${gen.filename} · ${gen.bytes.size / 1024}KB"
                textSize = 10.5f; typeface = Typeface.MONOSPACE; setTextColor(Color.parseColor(CyberUi.SUBTEXT))
                isSingleLine = true; ellipsize = TextUtils.TruncateAt.MIDDLE
            })
            val btnSave = makeCompactBtn("导出", CyberUi.SURFACE_ALT, CyberUi.CYAN).apply {
                textSize = 11.5f
                setOnClickListener {
                    pendingExportTarget = gen
                    exportFwLauncher.launch(gen.filename)
                }
            }
            row.addView(infoCol, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(8) })
            row.addView(btnSave)
            generatedListBox.addView(row)
        }
    }

    private fun loadExternalFirmware(uri: Uri) {
        val fname = queryDisplayName(uri)
        appendLog("解析外部固件: $fname")
        worker.execute {
            try {
                val bytes = contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: throw IllegalStateException("无法读取文件")
                val info = FirmwareProbe.inspect(bytes, fname)
                runOnUiThread {
                    currentFirmware = info
                    cbManualConfirm.isChecked = false
                    renderGeneratedList()
                    refreshAllUi()
                    Toast.makeText(this, "已载入 ${info.filename}", Toast.LENGTH_SHORT).show()
                }
            } catch (e: Throwable) {
                appendLog("解析失败: ${e.message}")
                runOnUiThread { Toast.makeText(this, "解析失败: ${e.message}", Toast.LENGTH_LONG).show() }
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
            refreshAllUi()
            return
        }
        val first = list.first()
        val usbDev = first.usbDevice!!
        if (!usbManager.hasPermission(usbDev)) {
            currentDevice = first
            refreshAllUi()
            if (requestPermissionIfMissing) requestUsbPermission(usbDev)
            return
        }
        if (first.protocol == "G3") {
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
                    if (probed.g3V2 && probed.g3DeviceId.isNotEmpty()) {
                        val hit = allDevices.firstOrNull {
                            FirmwareProbe.g3DeviceIdMatchesText(probed.g3DeviceId, it.expectedFilename.ifEmpty { it.id })
                        }
                        if (hit != null) {
                            ensureDeviceSelected(hit.id, select = true)
                            renderDeviceGrid()
                            appendLog("USB 自动匹配机型: ${hit.model} (${probed.g3DeviceId})")
                        }
                    }
                    refreshAllUi()
                }
            }
        } else {
            currentDevice = first
            cbManualConfirm.isChecked = false
            refreshAllUi()
        }
    }

    private data class SafetyCheck(val canFlash: Boolean, val needManual: Boolean, val text: String, val colorHex: String)

    private fun evaluateSafety(): SafetyCheck {
        val fw = currentFirmware
        val dry = swDryRun.isChecked
        val dev = currentDevice
        if (fw == null) return SafetyCheck(false, false, "尚未载入待刷固件", CyberUi.SUBTEXT)
        if (!fw.valid) return SafetyCheck(false, false, "固件校验失败：${fw.errors.joinToString("；")}", CyberUi.RED)
        if (dry) return SafetyCheck(true, false, "模拟演练已开启 · 不向硬件写入真实数据", CyberUi.CYAN)
        if (dev == null) return SafetyCheck(false, false, "等待接入 ${fw.protocol} USB-C OTG 设备", CyberUi.AMBER)
        if (dev.usbDevice != null && !usbManager.hasPermission(dev.usbDevice)) {
            return SafetyCheck(false, false, "请点击「重新扫描」授予 USB OTG 访问权限", CyberUi.AMBER)
        }
        if (dev.protocol != fw.protocol) return SafetyCheck(false, false, "跨代协议冲突（严禁刷写）：硬件 ${dev.protocol} ≠ 固件 ${fw.protocol}", CyberUi.RED)
        if (dev.protocol == "G1" && fw.expectedPid != null && dev.pid != fw.expectedPid) {
            return SafetyCheck(false, false, "G1 芯片架构不匹配，已阻止刷写防变砖", CyberUi.RED)
        }
        if (dev.protocol == "G3") {
            if (dev.g3V2) {
                if (dev.g3DeviceId.isNotEmpty() && FirmwareProbe.g3DeviceIdMatchesFirmware(dev.g3DeviceId, fw)) {
                    return SafetyCheck(true, false, "✓ 防变砖校验通过：硬件 '${dev.g3DeviceId}' 精确匹配", CyberUi.GREEN)
                }
                return SafetyCheck(false, false, "型号冲突拦截：硬件 '${dev.g3DeviceId}' ≠ 固件 '${fw.g3ContainerName.ifEmpty { fw.filename }}'", CyberUi.RED)
            } else if (fw.g3IsV2Container) {
                return SafetyCheck(false, false, "降级拦截：固件为 G3 V2.0 容器，硬件表现为 Legacy", CyberUi.RED)
            }
        }
        val ok = cbManualConfirm.isChecked
        return SafetyCheck(
            ok, true,
            if (ok) "✓ 已人工确认型号与卡口一致，可以开始刷入" else "${dev.protocol} 不上报机身型号，请核对后勾选下方确认框",
            if (ok) CyberUi.GREEN else CyberUi.AMBER
        )
    }

    private fun refreshAllUi() {
        val dev = currentDevice
        val hasPerm = dev?.usbDevice?.let { usbManager.hasPermission(it) } ?: true
        if (dev == null) {
            tvUsbPill.text = "USB 未连"
            tvUsbPill.setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            usbAutoBanner.visibility = View.GONE
            tvFlashUsbTitle.text = "未连接 USB OTG 设备"
            tvFlashUsbTitle.setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            tvFlashUsbSub.text = "将设备关机（部分灯具需拆电池），用支持数据传输的 USB-C OTG 线连接手机。"
        } else {
            tvUsbPill.text = if (hasPerm) dev.protocol else "待授权"
            tvUsbPill.setTextColor(Color.parseColor(if (hasPerm) CyberUi.GREEN else CyberUi.AMBER))
            usbAutoBanner.visibility = View.VISIBLE
            tvUsbAutoText.text = "已接入 ${dev.displayTitle()}"
            tvFlashUsbTitle.text = dev.displayTitle()
            tvFlashUsbTitle.setTextColor(Color.parseColor(if (hasPerm) CyberUi.GREEN else CyberUi.AMBER))
            tvFlashUsbSub.text = if (hasPerm) "USB 链路就绪 · ${dev.vidPidHex}" else "点击右上角「重新扫描」授予 USB 权限"
        }

        val fw = currentFirmware
        tvSelectedFwCard.text = if (fw == null) {
            "尚未载入固件（可在步骤 2 生成，或点右上角导入本地文件）"
        } else {
            "当前待刷：${fw.filename}\n${fw.protocol} (${fw.formatId}) · ${fw.payloadSize} 字节 · SHA256 ${fw.sha256.take(12)}..."
        }
        tvSelectedFwCard.setTextColor(Color.parseColor(if (fw != null && fw.valid) CyberUi.TEXT else CyberUi.SUBTEXT))

        val safety = evaluateSafety()
        tvSafetyBanner.text = safety.text
        tvSafetyBanner.setTextColor(Color.parseColor(safety.colorHex))
        cbManualConfirm.visibility = if (safety.needManual) View.VISIBLE else View.GONE

        val busy = busyFlag.get()
        // 根据当前步骤更新底部唯一主操作栏
        when (activeStep) {
            0 -> {
                val names = selectedDeviceIds.mapNotNull { id -> allDevices.firstOrNull { it.id == id }?.model }
                tvBottomHint.text = if (names.isEmpty()) "请轻点上方卡片选择至少 1 台设备"
                else "已选 ${names.size} 台：${names.joinToString("、")}"
                btnBottomPrimary.text = "下一步：配置密钥与功能 (${names.size} 台) →"
                val en = !busy && names.isNotEmpty()
                btnBottomPrimary.isEnabled = en
                btnBottomPrimary.alpha = if (en) 1f else 0.45f
                btnBottomPrimary.background = CyberUi.gradientBox(this, CyberUi.CYAN, CyberUi.ACCENT, 12)
            }
            1 -> {
                val minLbl = if (globalMinPower == "stock") "原版" else "1/$globalMinPower"
                val maxLbl = if (globalMaxPower == "stock") "1/1" else "$globalMaxPower/1"
                tvBottomHint.text = "将用真 Python keypatch 为 ${selectedDeviceIds.size} 台设备生成固件 · 功率 $minLbl~$maxLbl"
                btnBottomPrimary.text = if (busy) "正在生成定制固件..." else "生成定制固件 (${selectedDeviceIds.size} 台) →"
                val en = !busy && selectedDeviceIds.isNotEmpty()
                btnBottomPrimary.isEnabled = en
                btnBottomPrimary.alpha = if (en) 1f else 0.45f
                btnBottomPrimary.background = CyberUi.gradientBox(this, CyberUi.CYAN, CyberUi.ACCENT, 12)
            }
            2 -> {
                tvBottomHint.text = fw?.let { "待刷：${it.filename} (${it.protocol})" } ?: "请先生成或导入待刷固件"
                btnBottomPrimary.text = if (busy) "正在刷写，请勿拔线..." else if (swDryRun.isChecked) "开始模拟演练刷写" else "一键 USB-C OTG 刷入固件"
                val en = !busy && safety.canFlash
                btnBottomPrimary.isEnabled = en
                btnBottomPrimary.alpha = if (en) 1f else 0.45f
                btnBottomPrimary.background = CyberUi.gradientBox(this, CyberUi.GREEN, CyberUi.CYAN, 12)
            }
        }
    }

    private fun startFlashing() {
        val fw = currentFirmware ?: return
        val dev = currentDevice
        val dry = swDryRun.isChecked
        val verify = swVerify.isChecked
        if (!evaluateSafety().canFlash) return

        busyFlag.set(true); cancelFlag.set(false)
        progressPanel.visibility = View.VISIBLE
        pbProgress.progress = 0; tvPct.text = "0%"; tvStage.text = "准备刷写..."
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        refreshAllUi()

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
            runOnUiThread {
                pbProgress.progress = pct
                tvPct.text = "${pct / 10}%"
                tvStage.text = msg
            }
            if (stage != "write" && stage != "verify") appendLog(msg)
        }

        worker.execute {
            try {
                if (dry) {
                    onProgress("init", 0, fw.payloadSize, "[演练] 防变砖校验通过"); Thread.sleep(200)
                    onProgress("erase", 1, 1, "[演练] 模拟擦除 Flash..."); Thread.sleep(300)
                    for (s in 1..20) {
                        if (cancelFlag.get()) throw RuntimeException("用户中止了演练")
                        Thread.sleep(50)
                        onProgress("write", fw.payloadSize * s / 20, fw.payloadSize, "[演练] 模拟写入 ($s/20)")
                    }
                    onProgress("done", fw.payloadSize, fw.payloadSize, "[演练] 全部完成（未写硬件）")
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
                runOnUiThread { Toast.makeText(this, "固件刷写成功！", Toast.LENGTH_LONG).show() }
            } catch (e: Throwable) {
                appendLog("刷写失败: ${e.message}")
                runOnUiThread {
                    tvStage.text = "失败：${e.message}"
                    Toast.makeText(this, "刷写失败: ${e.message}", Toast.LENGTH_LONG).show()
                }
            } finally {
                runCatching { if (wakeLock?.isHeld == true) wakeLock.release() }
                busyFlag.set(false)
                runOnUiThread {
                    window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                    refreshAllUi()
                }
            }
        }
    }
}
