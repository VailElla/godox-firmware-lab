package io.github.shengmojiaogexing.openflashtrigger

import android.annotation.SuppressLint
import android.app.AlertDialog
import android.content.ContentUris
import android.content.Intent
import android.content.res.ColorStateList
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Bundle
import android.provider.MediaStore
import android.text.Editable
import android.text.InputType
import android.text.TextWatcher
import android.view.GestureDetector
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONObject
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 幻梦 AI 修图工作台 v2.1.0（100% Android 原生 Kotlin · 零 H5 / 零 WebView · 合并自作者自有项目模块）
 * - 左侧固定导航栏（生成 / 画廊 / 记录 / 设置 / 引闪 / 返回）
 * - 主工作区完全沿用幻梦 AI 卡片顺序与交互：
 *   画布舞台（长按原图对比）-> 渲染 + 张数(1~4) -> 提示词 + 分组/预设(完整 yushe.json + 自定义保存/删除)
 *   -> 可折叠图像输入(2x2 四槽参考图) -> 平台与模型 2x2 网格(仅 GRS 云端 / New API)
 */
class AiRetouchActivity : AppCompatActivity() {

    private enum class Tab { QUICK, IMG2IMG, GALLERY, LOGS, SETTINGS }

    private val worker = Executors.newSingleThreadExecutor()
    private val busy = AtomicBoolean(false)

    private var activeTab = Tab.QUICK
    private var provider = AiRetouchClient.Provider.GRS
    private var selectedModel = "nano-banana-3"
    private var selectedRes = "auto"
    private var selectedRatio = "auto"
    private var batchCount = 1
    private val fetchedModelsByProvider = mutableMapOf<AiRetouchClient.Provider, List<String>>()

    private var presets: List<AiRetouchClient.Preset> = emptyList()
    private var quickPack: AiRetouchClient.QuickPresetPack = AiRetouchClient.QuickPresetPack(emptyList(), emptyList())
    private var quickCatId: String = "bg"
    private var selectedQuickPreset: AiRetouchClient.QuickPreset? = null
    private var selectedCategory = ""
    private var selectedPresetName = ""

    private var sourceBitmap: Bitmap? = null
    private var resultBitmap: Bitmap? = null
    private var resultRawBytes: ByteArray? = null
    private val refBitmaps = mutableListOf<Bitmap>()
    private var refExpanded = false

    // 侧边栏 Tab 视图
    private val sidebarTabs = mutableMapOf<Tab, LinearLayout>()
    private val tabContainers = mutableMapOf<Tab, View>()

    // 快速工作台（ZHUANG-AI Lumina 三段式）控件
    private lateinit var ivQuickStage: ImageView
    private lateinit var tvQuickEmpty: TextView
    private lateinit var tvQuickCompareBadge: TextView
    private lateinit var tvQuickInfo: TextView
    private lateinit var quickRootCol: LinearLayout
    private lateinit var quickCatRow: LinearLayout
    private lateinit var quickPresetGrid: LinearLayout
    private lateinit var tvQuickPresetSummary: TextView
    private lateinit var quickParamsBox: LinearLayout
    private lateinit var etQuickExtra: EditText
    private lateinit var quickChannelRow: LinearLayout
    private lateinit var tvQuickModelChip: TextView
    private lateinit var tvQuickResChip: TextView
    private lateinit var tvQuickRatioChip: TextView
    private lateinit var pbQuick: ProgressBar
    private lateinit var tvQuickRunLabel: TextView

    // 每条 NB3 预设独立的滑块与填空记忆 + 无头 JS 编译器
    private val quickParamValues = mutableMapOf<String, MutableMap<String, Double>>()
    private val quickFieldValues = mutableMapOf<String, MutableMap<String, String>>()
    private var nb3CompilerWebView: WebView? = null
    private var nb3JsReady: Boolean = false
    private lateinit var mainWorkspaceFrame: FrameLayout

    // 生成页核心控件
    private lateinit var ivStage: ImageView
    private lateinit var tvStageEmpty: TextView
    private lateinit var tvCompareBadge: TextView
    private lateinit var tvStageInfo: TextView
    private lateinit var progressBar: ProgressBar
    private lateinit var tvRenderLabel: TextView
    private lateinit var btnRender: LinearLayout
    private lateinit var tvCountChip: TextView
    private lateinit var tvCatSelect: TextView
    private lateinit var tvPresetSelect: TextView
    private lateinit var etPrompt: EditText
    private lateinit var tvCharCount: TextView
    private lateinit var etPresetName: EditText
    private lateinit var tvRefToggle: TextView
    private lateinit var refBody: LinearLayout
    private lateinit var refSlotViews: List<FrameLayout>
    private lateinit var tvRefCount: TextView
    private lateinit var tvProviderBadge: TextView
    private lateinit var tvGridProvider: TextView
    private lateinit var tvGridModel: TextView
    private lateinit var tvGridRes: TextView
    private lateinit var tvGridRatio: TextView

    // 画廊页控件
    private lateinit var tvGallerySummary: TextView
    private lateinit var galleryGrid: LinearLayout

    // 记录页控件
    private lateinit var etLogSearch: EditText
    private lateinit var logContainer: LinearLayout

    // 设置页控件（五渠道独立配置）
    private val settingsUrlInputs = mutableMapOf<AiRetouchClient.Provider, EditText>()
    private val settingsKeyInputs = mutableMapOf<AiRetouchClient.Provider, EditText>()
    private val settingsStatusTvs = mutableMapOf<AiRetouchClient.Provider, TextView>()

    private val pickPrimaryLauncher =
        registerForActivityResult(ActivityResultContracts.GetContent()) { uri: Uri? ->
            if (uri != null) loadPrimaryFromUri(uri)
        }

    private val pickRefLauncher =
        registerForActivityResult(ActivityResultContracts.GetContent()) { uri: Uri? ->
            if (uri != null) loadRefFromUri(uri)
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        window.statusBarColor = Color.parseColor(CyberUi.BG)
        window.navigationBarColor = Color.parseColor(CyberUi.BG)

        provider = Prefs.getAiProvider(this)
        selectedModel = Prefs.getAiModel(this, provider)
        presets = AiRetouchClient.loadPresets(this)
        quickPack = AiRetouchClient.loadQuickPresets(this)
        quickCatId = quickPack.categories.firstOrNull()?.id ?: "bg"
        selectedQuickPreset = quickPack.presets.firstOrNull { it.category == quickCatId } ?: quickPack.presets.firstOrNull()

        buildRootUi()
        initNb3JsCompiler()
        switchTab(Tab.QUICK)
        refreshPlatformGrid()
        autoLoadLatestPhoto()
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun initNb3JsCompiler() {
        runCatching {
            val jsCode = assets.open("nb3-presets-data.js").bufferedReader(Charsets.UTF_8).use { it.readText() }
            val wv = WebView(this).apply {
                visibility = View.INVISIBLE
                isFocusable = false
                isFocusableInTouchMode = false
                settings.javaScriptEnabled = true
                webViewClient = object : WebViewClient() {
                    override fun onPageFinished(view: WebView?, url: String?) {
                        nb3JsReady = true
                    }
                }
                loadDataWithBaseURL(
                    "https://local.nb3/",
                    "<!doctype html><html><head><meta charset='utf-8'><script>$jsCode</script></head><body></body></html>",
                    "text/html",
                    "UTF-8",
                    null
                )
            }
            if (::mainWorkspaceFrame.isInitialized) {
                mainWorkspaceFrame.addView(wv, FrameLayout.LayoutParams(1, 1))
            }
            nb3CompilerWebView = wv
        }
    }

    override fun onDestroy() {
        runCatching { nb3CompilerWebView?.destroy() }
        nb3CompilerWebView = null
        worker.shutdownNow()
        super.onDestroy()
    }

    private fun buildRootUi() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setBackgroundColor(Color.parseColor(CyberUi.BG))
        }

        // ==================== 左侧固定侧边栏（56dp，与幻梦 .app-sidebar 一致） ====================
        val sidebar = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setBackgroundColor(Color.parseColor(CyberUi.SURFACE))
            setPadding(CyberUi.dp(5), CyberUi.dp(10), CyberUi.dp(5), CyberUi.dp(10))
        }

        val logo = TextView(this).apply {
            text = "DM"
            textSize = 14f
            typeface = Typeface.MONOSPACE
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor(CyberUi.BG))
            background = CyberUi.gradientBox(this@AiRetouchActivity, CyberUi.CYAN, CyberUi.BLUE, 10)
            layoutParams = LinearLayout.LayoutParams(CyberUi.dp(38), CyberUi.dp(38)).apply {
                bottomMargin = CyberUi.dp(12)
            }
        }
        sidebar.addView(logo)

        val navCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
        }
        navCol.addView(makeSidebarTab(Tab.QUICK, R.drawable.ic_cyber_bolt, "快速"))
        navCol.addView(makeSidebarTab(Tab.IMG2IMG, R.drawable.ic_cyber_spark, "生图"))
        navCol.addView(makeSidebarTab(Tab.GALLERY, R.drawable.ic_cyber_image, "画廊"))
        navCol.addView(makeSidebarTab(Tab.LOGS, R.drawable.ic_cyber_radar, "记录"))
        navCol.addView(makeSidebarTab(Tab.SETTINGS, R.drawable.ic_cyber_settings, "设置"))
        sidebar.addView(navCol, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))

        sidebar.addView(View(this).apply {
            setBackgroundColor(Color.parseColor(CyberUi.BORDER))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, CyberUi.dp(1)).apply {
                bottomMargin = CyberUi.dp(8)
            }
        })
        sidebar.addView(makeSidebarAction(R.drawable.ic_cyber_bolt, "引闪", CyberUi.CYAN) {
            startActivity(Intent(this, TriggerManageActivity::class.java))
        })
        sidebar.addView(makeSidebarAction(R.drawable.ic_cyber_back, "返回", CyberUi.SUBTEXT) {
            finish()
        })

        root.addView(sidebar, LinearLayout.LayoutParams(CyberUi.dp(56), ViewGroup.LayoutParams.MATCH_PARENT))
        root.addView(View(this).apply {
            setBackgroundColor(Color.parseColor(CyberUi.BORDER))
            layoutParams = LinearLayout.LayoutParams(CyberUi.dp(1), ViewGroup.LayoutParams.MATCH_PARENT)
        })

        // ==================== 右侧主工作区 ====================
        val mainFrame = FrameLayout(this).apply {
            setBackgroundColor(Color.parseColor(CyberUi.BG))
        }
        mainWorkspaceFrame = mainFrame
        val vQuick = buildQuickTab()
        val vImg = buildImg2ImgTab()
        val vGal = buildGalleryTab()
        val vLog = buildLogsTab()
        val vSet = buildSettingsTab()
        tabContainers[Tab.QUICK] = vQuick
        tabContainers[Tab.IMG2IMG] = vImg
        tabContainers[Tab.GALLERY] = vGal
        tabContainers[Tab.LOGS] = vLog
        tabContainers[Tab.SETTINGS] = vSet
        mainFrame.addView(vQuick)
        mainFrame.addView(vImg)
        mainFrame.addView(vGal)
        mainFrame.addView(vLog)
        mainFrame.addView(vSet)

        root.addView(mainFrame, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1f))
        setContentView(root)
    }

    private fun makeSidebarTab(tab: Tab, iconRes: Int, label: String): LinearLayout {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, CyberUi.dp(48)).apply {
                bottomMargin = CyberUi.dp(4)
            }
            addView(CyberUi.icon(this@AiRetouchActivity, iconRes, 17, CyberUi.SUBTEXT))
            addView(TextView(this@AiRetouchActivity).apply {
                text = label
                textSize = 9.5f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(Color.parseColor(CyberUi.SUBTEXT))
                setPadding(0, CyberUi.dp(3), 0, 0)
            })
            setOnClickListener { switchTab(tab) }
        }
        sidebarTabs[tab] = box
        return box
    }

    private fun makeSidebarAction(iconRes: Int, label: String, tintHex: String, onClick: () -> Unit): LinearLayout =
        LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, CyberUi.dp(44)).apply {
                topMargin = CyberUi.dp(2)
            }
            addView(CyberUi.icon(this@AiRetouchActivity, iconRes, 16, tintHex))
            addView(TextView(this@AiRetouchActivity).apply {
                text = label
                textSize = 9.5f
                setTextColor(Color.parseColor(tintHex))
                setPadding(0, CyberUi.dp(2), 0, 0)
            })
            setOnClickListener { onClick() }
        }

    private fun switchTab(tab: Tab) {
        activeTab = tab
        tabContainers.forEach { (k, v) -> v.visibility = if (k == tab) View.VISIBLE else View.GONE }
        sidebarTabs.forEach { (k, box) ->
            val on = k == tab
            box.background = if (on) CyberUi.box(this, "#0C2135", CyberUi.CYAN, 9) else null
            val fg = if (on) CyberUi.CYAN else CyberUi.SUBTEXT
            (box.getChildAt(0) as? ImageView)?.setColorFilter(Color.parseColor(fg))
            (box.getChildAt(1) as? TextView)?.setTextColor(Color.parseColor(fg))
        }
        if (tab == Tab.GALLERY) refreshGallery()
        if (tab == Tab.LOGS) refreshLogs()
        if (tab == Tab.QUICK) refreshQuickUi()
    }

    // =========================================================================
    // TAB 0: 快速（ZHUANG-AI Lumina 三段式工作台：画面 → 意图 → 生成）
    // =========================================================================
    @SuppressLint("ClickableViewAccessibility")
    private fun buildQuickTab(): View {
        val scroll = ScrollView(this).apply { isFillViewport = true }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            // 阻止进入快速页或刷新控件时自动把焦点落到下方 EditText，
            // 避免拖动上方滑块触发 relayout 时 ScrollView 自动滚回下方输入框。
            isFocusable = true
            isFocusableInTouchMode = true
            descendantFocusability = ViewGroup.FOCUS_BEFORE_DESCENDANTS
            setPadding(CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(24))
        }
        quickRootCol = col

        // ---- 1. 画面（双击全屏缩放 · 长按切换原图/生成图） ----
        val stageCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(8), CyberUi.dp(8), CyberUi.dp(8), CyberUi.dp(8))
        }
        val stageFrame = FrameLayout(this).apply {
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.BG, CyberUi.BORDER, 9)
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, CyberUi.dp(230))
        }
        ivQuickStage = ImageView(this).apply {
            scaleType = ImageView.ScaleType.FIT_CENTER
            layoutParams = FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        }
        tvQuickEmpty = TextView(this).apply {
            text = "点击选图 / 自动载入最新拍摄照片"
            textSize = 12f
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor(CyberUi.MUTED))
            layoutParams = FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        }
        tvQuickCompareBadge = TextView(this).apply {
            text = "AFTER · 长按对比"
            textSize = 10f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.BG))
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.CYAN, CyberUi.CYAN, 6)
            setPadding(CyberUi.dp(7), CyberUi.dp(2), CyberUi.dp(7), CyberUi.dp(2))
            visibility = View.GONE
            layoutParams = FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.END
            ).apply { topMargin = CyberUi.dp(8); marginEnd = CyberUi.dp(8) }
        }
        stageFrame.addView(ivQuickStage)
        stageFrame.addView(tvQuickEmpty)
        stageFrame.addView(tvQuickCompareBadge)
        attachStageGestures(stageFrame, ivQuickStage, tvQuickCompareBadge)
        stageCard.addView(stageFrame)

        val stageBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, CyberUi.dp(7), 0, 0)
        }
        tvQuickInfo = TextView(this).apply {
            text = "LUMINA QUICK · 38 原子精修"
            textSize = 10.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            isSingleLine = true
        }
        stageBar.addView(tvQuickInfo, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        stageBar.addView(CyberUi.chip(this, "选图", null, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.CYAN) {
            pickPrimaryLauncher.launch("image/*")
        }.apply { layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { marginEnd = CyberUi.dp(5) } })
        stageBar.addView(CyberUi.chip(this, "最新", null, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.TEXT) {
            autoLoadLatestPhoto(forceToast = true)
        }.apply { layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { marginEnd = CyberUi.dp(5) } })
        stageBar.addView(CyberUi.chip(this, "保存", null, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.GREEN) {
            saveCurrentResult()
        })
        stageCard.addView(stageBar)
        col.addView(stageCard)

        // ---- 2. 意图（9 大 PS 实修分类 + 38 条 NB3 原子预设 + 7 个专业短语 + 补充要求） ----
        val intentCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = CyberUi.dp(10)
            }
        }
        val intentHead = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, CyberUi.dp(8))
        }
        intentHead.addView(TextView(this).apply {
            text = "意图 · NB3 原子精修"
            textSize = 12.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
        }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        intentHead.addView(CyberUi.chip(this, "转到专业生图", null, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.CYAN) {
            compileQuickPromptAsync { compiled ->
                if (compiled.isNotEmpty()) etPrompt.setText(compiled)
                switchTab(Tab.IMG2IMG)
            }
        })
        intentCard.addView(intentHead)

        // 9 分类横向滚动条
        val catScroll = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false }
        quickCatRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        catScroll.addView(quickCatRow)
        intentCard.addView(catScroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
            bottomMargin = CyberUi.dp(8)
        })

        // 原子预设 2 列网格
        quickPresetGrid = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        intentCard.addView(quickPresetGrid)

        tvQuickPresetSummary = TextView(this).apply {
            textSize = 11f
            setTextColor(Color.parseColor(CyberUi.CYAN))
            setPadding(0, CyberUi.dp(6), 0, CyberUi.dp(6))
        }
        intentCard.addView(tvQuickPresetSummary)

        // 参数滑块 & 填空微调区（实时编译为 NB3 提示词）
        quickParamsBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(6)
            }
        }
        intentCard.addView(quickParamsBox)

        // 7 个专业快捷短语 Chips 横向条
        val chipScroll = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false }
        val chipRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        AiRetouchClient.QUICK_CHIPS.forEach { (label, phrase) ->
            chipRow.addView(CyberUi.chip(this, "+ $label", null, CyberUi.BG, CyberUi.BORDER, CyberUi.SUBTEXT) {
                val cur = etQuickExtra.text.toString().trim()
                val next = if (cur.isEmpty()) phrase else "$cur；$phrase"
                etQuickExtra.setText(next)
            }.apply {
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    marginEnd = CyberUi.dp(5)
                }
            })
        }
        chipScroll.addView(chipRow)
        intentCard.addView(chipScroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
            bottomMargin = CyberUi.dp(6)
        })

        etQuickExtra = EditText(this).apply {
            hint = "补充要求 / 自由修图指令（留空直接执行上方选中的原子精修）..."
            textSize = 12f
            minLines = 2
            maxLines = 4
            gravity = Gravity.TOP or Gravity.START
            setTextColor(Color.parseColor(CyberUi.TEXT))
            setHintTextColor(Color.parseColor(CyberUi.MUTED))
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.BG, CyberUi.BORDER, 8)
            setPadding(CyberUi.dp(9), CyberUi.dp(7), CyberUi.dp(9), CyberUi.dp(7))
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            )
        }
        intentCard.addView(etQuickExtra)
        col.addView(intentCard)

        // ---- 3. 生成（5 渠道快切 + 模型/画质/比例 + 立即出图） ----
        val genCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = CyberUi.dp(10)
            }
        }
        val chScroll = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false }
        quickChannelRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        chScroll.addView(quickChannelRow)
        genCard.addView(chScroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
            bottomMargin = CyberUi.dp(8)
        })

        val paramRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(8)
            }
        }
        tvQuickModelChip = makeSelectPill(selectedModel) { showModelPicker() }.apply { maxWidth = CyberUi.dp(170) }
        tvQuickResChip = makeSelectPill(selectedRes) { showResPicker() }
        tvQuickRatioChip = makeSelectPill(selectedRatio) { showRatioPicker() }
        paramRow.addView(tvQuickModelChip, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.5f).apply { marginEnd = CyberUi.dp(5) })
        paramRow.addView(tvQuickResChip, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { marginEnd = CyberUi.dp(5) })
        paramRow.addView(tvQuickRatioChip)
        genCard.addView(paramRow)

        pbQuick = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, CyberUi.dp(6)).apply {
                bottomMargin = CyberUi.dp(8)
            }
        }
        genCard.addView(pbQuick)

        val btnQuickGo = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            background = CyberUi.gradientBox(this@AiRetouchActivity, CyberUi.CYAN, CyberUi.BLUE, 10)
            setPadding(CyberUi.dp(14), CyberUi.dp(12), CyberUi.dp(14), CyberUi.dp(12))
            setOnClickListener { runRenderBatch(fromQuick = true) }
        }
        btnQuickGo.addView(CyberUi.icon(this, R.drawable.ic_cyber_bolt, 16, CyberUi.BG).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(6)
        })
        tvQuickRunLabel = TextView(this).apply {
            text = "立即快速出图"
            textSize = 14f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.BG))
        }
        btnQuickGo.addView(tvQuickRunLabel)
        genCard.addView(btnQuickGo)
        col.addView(genCard)

        scroll.addView(col)
        refreshQuickUi()
        return scroll
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun attachStageGestures(stageFrame: FrameLayout, imageView: ImageView, badgeTv: TextView) {
        var holdingBefore = false
        val detector = GestureDetector(this, object : GestureDetector.SimpleOnGestureListener() {
            override fun onDown(e: MotionEvent): Boolean = true

            override fun onSingleTapConfirmed(e: MotionEvent): Boolean {
                if (sourceBitmap == null && resultBitmap == null) {
                    pickPrimaryLauncher.launch("image/*")
                }
                return true
            }

            override fun onDoubleTap(e: MotionEvent): Boolean {
                if (sourceBitmap != null || resultBitmap != null) {
                    ZoomImageDialog.show(this@AiRetouchActivity, sourceBitmap, resultBitmap) {
                        saveCurrentResult()
                    }
                }
                return true
            }

            override fun onLongPress(e: MotionEvent) {
                val src = sourceBitmap
                val res = resultBitmap
                if (src != null && res != null) {
                    holdingBefore = true
                    stageFrame.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
                    imageView.setImageBitmap(src)
                    badgeTv.visibility = View.VISIBLE
                    badgeTv.text = "原图 BEFORE"
                    badgeTv.background = CyberUi.box(this@AiRetouchActivity, CyberUi.AMBER, CyberUi.AMBER, 6)
                }
            }
        })
        stageFrame.setOnTouchListener { _, ev ->
            detector.onTouchEvent(ev)
            if (holdingBefore && (ev.actionMasked == MotionEvent.ACTION_UP || ev.actionMasked == MotionEvent.ACTION_CANCEL)) {
                holdingBefore = false
                resultBitmap?.let { res ->
                    imageView.setImageBitmap(res)
                    badgeTv.visibility = View.VISIBLE
                    badgeTv.text = "生成图 AFTER"
                    badgeTv.background = CyberUi.box(this@AiRetouchActivity, CyberUi.CYAN, CyberUi.CYAN, 6)
                }
            }
            true
        }
    }

    private fun buildQuickComposedPrompt(): String {
        val base = selectedQuickPreset?.prompt?.trim().orEmpty()
        val extra = etQuickExtra.text?.toString()?.trim().orEmpty()
        return when {
            base.isNotEmpty() && extra.isNotEmpty() -> "$base\n\nAdditional instructions: $extra"
            extra.isNotEmpty() -> extra
            else -> base
        }
    }

    private fun compileQuickPromptAsync(attempt: Int = 0, onCompiled: (String) -> Unit) {
        val preset = selectedQuickPreset
        val extra = etQuickExtra.text?.toString()?.trim().orEmpty()
        val wv = nb3CompilerWebView
        if (preset == null || wv == null) {
            onCompiled(buildQuickComposedPrompt())
            return
        }
        // WebView 首次 loadDataWithBaseURL 可能尚未触发 onPageFinished；短暂等待重试，
        // 避免在 JS 未就绪时静默回退为空提示词导致「选完预设调完滑块却不出图」。
        if (!nb3JsReady) {
            if (attempt < 30) {
                wv.postDelayed({ compileQuickPromptAsync(attempt + 1, onCompiled) }, 80L)
            } else {
                onCompiled(buildQuickComposedPrompt())
            }
            return
        }
        val pMap = quickParamValues.getOrPut(preset.id) {
            mutableMapOf<String, Double>().apply { preset.params.forEach { put(it.key, it.defaultValue) } }
        }
        val fMap = quickFieldValues.getOrPut(preset.id) {
            mutableMapOf<String, String>().apply { preset.fields.forEach { put(it.name, it.defaultValue) } }
        }
        val pJson = JSONObject().apply { pMap.forEach { (k, v) -> put(k, v) } }.toString()
        val fJson = JSONObject().apply { fMap.forEach { (k, v) -> put(k, v) } }.toString()
        val idJson = JSONObject.quote(preset.id)
        // 正确桥接 LuminaNb3PresetsData：按 id 找到真实 preset 对象，再用官方
        // compileNb3Prompt(preset, NB3_MARKER, parseParams, parseFields) 编译。
        // 旧实现把 id/参数/填空直接当成它的 4 个入参，签名不符导致恒返回 null。
        val js = """
            (function(){
              try{
                var D=window.LuminaNb3PresetsData;
                if(!D||typeof D.compileNb3Prompt!=='function') return '__NB3_NOT_READY__';
                var id=$idJson, P=$pJson, F=$fJson, arr=D.PRESETS||[], preset=null;
                for(var i=0;i<arr.length;i++){ if(arr[i]&&arr[i].id===id){ preset=arr[i]; break; } }
                if(!preset) return '';
                var pp=[],ff=[],k;
                for(k in P){ if(Object.prototype.hasOwnProperty.call(P,k)) pp.push({name:k,value:Number(P[k])||0}); }
                for(k in F){ if(Object.prototype.hasOwnProperty.call(F,k)) ff.push({name:k,value:(F[k]==null?'':String(F[k]))}); }
                var out=D.compileNb3Prompt(preset, D.NB3_MARKER,
                  function(){ return {params: pp}; },
                  function(){ return ff; });
                return out||'';
              }catch(e){ return ''; }
            })()
        """.trimIndent()
        wv.evaluateJavascript(js) { rawResult ->
            val decoded = runCatching {
                if (rawResult == null || rawResult == "null") "" else JSONObject("{\"v\":$rawResult}").optString("v", "")
            }.getOrDefault("").trim()
            if (decoded == "__NB3_NOT_READY__" && attempt < 30) {
                wv.postDelayed({ compileQuickPromptAsync(attempt + 1, onCompiled) }, 80L)
                return@evaluateJavascript
            }
            val cleanDecoded = if (decoded == "__NB3_NOT_READY__") "" else decoded
            val core = cleanDecoded.ifEmpty { preset.prompt.trim() }
            val full = when {
                core.isNotEmpty() && extra.isNotEmpty() -> "$core\n\nAdditional instructions: $extra"
                extra.isNotEmpty() -> extra
                else -> core
            }
            onCompiled(full)
        }
    }

    private fun renderQuickParamsBox() {
        if (!::quickParamsBox.isInitialized) return
        quickParamsBox.removeAllViews()
        val preset = selectedQuickPreset ?: return
        if (preset.params.isEmpty() && preset.fields.isEmpty()) return

        val pMap = quickParamValues.getOrPut(preset.id) {
            mutableMapOf<String, Double>().apply { preset.params.forEach { put(it.key, it.defaultValue) } }
        }
        val fMap = quickFieldValues.getOrPut(preset.id) {
            mutableMapOf<String, String>().apply { preset.fields.forEach { put(it.name, it.defaultValue) } }
        }

        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.BG, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(10), CyberUi.dp(8), CyberUi.dp(10), CyberUi.dp(8))
        }
        val hdr = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, CyberUi.dp(6))
        }
        hdr.addView(TextView(this).apply {
            text = "提示词参数微调"
            textSize = 11.5f; typeface = Typeface.DEFAULT_BOLD; setTextColor(Color.parseColor(CyberUi.CYAN))
        }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        hdr.addView(CyberUi.chip(this, "重置默认", null, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.SUBTEXT) {
            preset.params.forEach { pMap[it.key] = it.defaultValue }
            preset.fields.forEach { fMap[it.name] = it.defaultValue }
            renderQuickParamsBox()
        })
        card.addView(hdr)

        // 1. 填空字段 + 快捷选项胶囊
        for (field in preset.fields) {
            card.addView(TextView(this).apply {
                text = field.name
                textSize = 11.5f; typeface = Typeface.DEFAULT_BOLD; setTextColor(Color.parseColor(CyberUi.TEXT))
                setPadding(0, CyberUi.dp(4), 0, CyberUi.dp(4))
            })
            val etField = EditText(this).apply {
                setText(fMap[field.name] ?: field.defaultValue)
                hint = field.hint.ifEmpty { field.defaultValue }
                textSize = 12f
                isSingleLine = true
                setTextColor(Color.parseColor(CyberUi.TEXT))
                setHintTextColor(Color.parseColor(CyberUi.MUTED))
                background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, CyberUi.BORDER, 8)
                setPadding(CyberUi.dp(9), CyberUi.dp(6), CyberUi.dp(9), CyberUi.dp(6))
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT
                )
                addTextChangedListener(object : TextWatcher {
                    override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
                    override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {}
                    override fun afterTextChanged(s: Editable?) { fMap[field.name] = s?.toString().orEmpty() }
                })
            }
            card.addView(etField)

            if (field.options.isNotEmpty()) {
                val optScroll = HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false }
                val optRow = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    setPadding(0, CyberUi.dp(5), 0, CyberUi.dp(4))
                }
                field.options.forEach { (optLabel, optVal) ->
                    optRow.addView(
                        CyberUi.chip(this, optLabel, null, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.CYAN) {
                            fMap[field.name] = optVal
                            etField.setText(optVal)
                        }.apply {
                            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                                marginEnd = CyberUi.dp(5)
                            }
                        }
                    )
                }
                optScroll.addView(optRow)
                card.addView(optScroll)
            }
        }

        // 2. 0~100% 强度滑块（SeekBar）
        for (param in preset.params) {
            val curVal = (pMap[param.key] ?: param.defaultValue).coerceIn(0.0, 1.0)
            val pctInit = (curVal * 100.0).toInt().coerceIn(0, 100)

            val pRow = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
                setPadding(0, CyberUi.dp(6), 0, CyberUi.dp(2))
            }
            pRow.addView(TextView(this).apply {
                text = param.label
                textSize = 12f; setTextColor(Color.parseColor(CyberUi.TEXT))
            }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            val tvVal = TextView(this).apply {
                text = if (pctInit == 0) "关闭" else "$pctInit%"
                textSize = 11.5f; typeface = Typeface.MONOSPACE
                gravity = Gravity.END
                isSingleLine = true
                setTextColor(Color.parseColor(if (pctInit == 0) CyberUi.MUTED else CyberUi.CYAN))
                // 固定宽度：拖动时「关闭」↔「100%」宽度不变，彻底杜绝触发 ScrollView relayout 跳动
                layoutParams = LinearLayout.LayoutParams(CyberUi.dp(50), ViewGroup.LayoutParams.WRAP_CONTENT)
            }
            pRow.addView(tvVal)
            card.addView(pRow)

            val cyanTint = ColorStateList.valueOf(Color.parseColor(CyberUi.CYAN))
            val trackBgTint = ColorStateList.valueOf(Color.parseColor(CyberUi.BORDER))
            val sb = SeekBar(this).apply {
                max = 100
                progress = pctInit
                // 关键修复 1：必须显式 MATCH_PARENT 宽度（垂直 LinearLayout 默认 WRAP_CONTENT 会导致
                // SeekBar 轨道缩窄、滑块与手指严重错位），且关闭 splitTrack 防止圆点与轨道错层。
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT
                )
                splitTrack = false
                minimumHeight = CyberUi.dp(40)
                setPadding(CyberUi.dp(12), CyberUi.dp(10), CyberUi.dp(12), CyberUi.dp(10))
                thumbTintList = cyanTint
                progressTintList = cyanTint
                progressBackgroundTintList = trackBgTint
                // 关键修复 2：按下/拖动时清除下方 EditText 焦点并禁止 ScrollView 拦截手势，
                // 彻底消除「划上来的滑块条一拖动就自己滚回下面」的聚焦回弹与手势抢占问题。
                isFocusable = false
                isFocusableInTouchMode = false
                setOnTouchListener { v, event ->
                    when (event.actionMasked) {
                        MotionEvent.ACTION_DOWN -> {
                            val focused = currentFocus
                            if (focused is EditText) {
                                focused.clearFocus()
                                if (::quickRootCol.isInitialized) quickRootCol.requestFocus()
                            }
                            v.parent?.requestDisallowInterceptTouchEvent(true)
                        }
                        MotionEvent.ACTION_MOVE ->
                            v.parent?.requestDisallowInterceptTouchEvent(true)
                        MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL ->
                            v.parent?.requestDisallowInterceptTouchEvent(false)
                    }
                    false
                }
                setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                    override fun onProgressChanged(seekBar: SeekBar?, progress: Int, fromUser: Boolean) {
                        pMap[param.key] = progress / 100.0
                        tvVal.text = if (progress == 0) "关闭" else "$progress%"
                        tvVal.setTextColor(Color.parseColor(if (progress == 0) CyberUi.MUTED else CyberUi.CYAN))
                    }
                    override fun onStartTrackingTouch(seekBar: SeekBar?) {
                        val focused = currentFocus
                        if (focused is EditText) {
                            focused.clearFocus()
                            if (::quickRootCol.isInitialized) quickRootCol.requestFocus()
                        }
                        seekBar?.parent?.requestDisallowInterceptTouchEvent(true)
                    }
                    override fun onStopTrackingTouch(seekBar: SeekBar?) {
                        seekBar?.parent?.requestDisallowInterceptTouchEvent(false)
                    }
                })
            }
            card.addView(sb)

            if (param.desc.isNotEmpty()) {
                card.addView(TextView(this).apply {
                    text = param.desc
                    textSize = 10.5f; setTextColor(Color.parseColor(CyberUi.MUTED))
                    setPadding(0, 0, 0, CyberUi.dp(2))
                })
            }
        }
        quickParamsBox.addView(card)
    }

    private fun refreshQuickUi() {
        if (!::quickCatRow.isInitialized) return
        // 1. 9 大分类胶囊
        quickCatRow.removeAllViews()
        quickPack.categories.forEach { cat ->
            val on = cat.id == quickCatId
            quickCatRow.addView(
                CyberUi.chip(
                    this, cat.name, null,
                    if (on) "#0C2135" else CyberUi.BG,
                    if (on) CyberUi.CYAN else CyberUi.BORDER,
                    if (on) CyberUi.CYAN else CyberUi.SUBTEXT
                ) {
                    quickCatId = cat.id
                    selectedQuickPreset = quickPack.presets.firstOrNull { it.category == cat.id }
                    refreshQuickUi()
                }.apply {
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                        marginEnd = CyberUi.dp(5)
                    }
                }
            )
        }

        // 2. 当前分类下的原子预设 2 列网格
        quickPresetGrid.removeAllViews()
        val items = quickPack.presets.filter { it.category == quickCatId }
        var row: LinearLayout? = null
        items.forEachIndexed { idx, p ->
            if (idx % 2 == 0) {
                row = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                        bottomMargin = CyberUi.dp(6)
                    }
                }
                quickPresetGrid.addView(row)
            }
            val active = selectedQuickPreset?.id == p.id
            val star = if (p.verified) "★ " else ""
            val btn = TextView(this).apply {
                text = "$star${p.name}"
                textSize = 11.5f
                typeface = if (active) Typeface.DEFAULT_BOLD else Typeface.DEFAULT
                isSingleLine = true
                setTextColor(Color.parseColor(if (active) CyberUi.CYAN else CyberUi.TEXT))
                background = CyberUi.box(
                    this@AiRetouchActivity,
                    if (active) "#0C2135" else CyberUi.BG,
                    if (active) CyberUi.CYAN else CyberUi.BORDER,
                    8
                )
                setPadding(CyberUi.dp(9), CyberUi.dp(8), CyberUi.dp(9), CyberUi.dp(8))
                setOnClickListener {
                    selectedQuickPreset = p
                    refreshQuickUi()
                }
            }
            row?.addView(btn, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                if (idx % 2 == 0) marginEnd = CyberUi.dp(6)
            })
        }
        if (items.size % 2 == 1) row?.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))

        tvQuickPresetSummary.text = selectedQuickPreset?.let {
            "已选：${it.name} · ${it.summary.ifEmpty { "NB3 原子精修" }}"
        } ?: "未选预设（自由输入模式）"
        renderQuickParamsBox()

        // 3. 5 大渠道快切条
        quickChannelRow.removeAllViews()
        AiRetouchClient.Provider.values().forEach { prov ->
            val on = prov == provider
            val hasKey = Prefs.getAiApiKey(this, prov).isNotBlank()
            val dot = if (hasKey) "● " else ""
            quickChannelRow.addView(
                CyberUi.chip(
                    this, "$dot${prov.shortTitle}", null,
                    if (on) "#0C2135" else CyberUi.BG,
                    if (on) CyberUi.GREEN else CyberUi.BORDER,
                    if (on) CyberUi.GREEN else CyberUi.SUBTEXT
                ) {
                    provider = prov
                    Prefs.setAiProvider(this, prov)
                    selectedModel = Prefs.getAiModel(this, prov)
                    refreshPlatformGrid()
                    refreshQuickUi()
                }.apply {
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                        marginEnd = CyberUi.dp(5)
                    }
                }
            )
        }
        tvQuickModelChip.text = selectedModel
        tvQuickResChip.text = if (selectedRes == "auto") "画质:自适应" else selectedRes
        tvQuickRatioChip.text = if (selectedRatio == "auto") "比例:自适应" else selectedRatio
    }

    // =========================================================================
    // TAB 1: 生成（幻梦 #img2img 卡片顺序与交互）
    // =========================================================================
    @SuppressLint("ClickableViewAccessibility")
    private fun buildImg2ImgTab(): View {
        val scroll = ScrollView(this).apply { isFillViewport = true }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(22))
        }

        // 1. 画布舞台卡 (.tt-stage-card)
        val stageCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(8), CyberUi.dp(8), CyberUi.dp(8), CyberUi.dp(8))
        }
        val stageFrame = FrameLayout(this).apply {
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.BG, CyberUi.BORDER, 10)
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, CyberUi.dp(210))
        }
        ivStage = ImageView(this).apply {
            scaleType = ImageView.ScaleType.FIT_CENTER
            layoutParams = FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        }
        tvStageEmpty = TextView(this).apply {
            text = "点击选择主图"
            textSize = 12f
            typeface = Typeface.MONOSPACE
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor(CyberUi.MUTED))
            layoutParams = FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        }
        tvCompareBadge = TextView(this).apply {
            text = "AFTER"
            textSize = 10f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.BG))
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.CYAN, CyberUi.CYAN, 6)
            setPadding(CyberUi.dp(7), CyberUi.dp(2), CyberUi.dp(7), CyberUi.dp(2))
            visibility = View.GONE
            layoutParams = FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.END
            ).apply {
                topMargin = CyberUi.dp(8)
                marginEnd = CyberUi.dp(8)
            }
        }
        stageFrame.addView(ivStage)
        stageFrame.addView(tvStageEmpty)
        stageFrame.addView(tvCompareBadge)

        // 双击全屏缩放看图；长按对比原图/生成图；无图时单击选图
        attachStageGestures(stageFrame, ivStage, tvCompareBadge)
        stageCard.addView(stageFrame)

        val stageFooter = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(CyberUi.dp(2), CyberUi.dp(7), CyberUi.dp(2), 0)
        }
        tvStageInfo = TextView(this).apply {
            text = "NO IMAGE"
            textSize = 10.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            isSingleLine = true
        }
        stageFooter.addView(tvStageInfo, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        stageFooter.addView(
            CyberUi.chip(this, "选图", R.drawable.ic_cyber_image, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.TEXT) {
                pickPrimaryLauncher.launch("image/*")
            }.apply {
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    marginEnd = CyberUi.dp(6)
                }
            }
        )
        stageFooter.addView(
            CyberUi.chip(this, "保存", R.drawable.ic_cyber_save, "#072617", CyberUi.GREEN, CyberUi.GREEN) {
                saveCurrentResult()
            }
        )
        stageCard.addView(stageFooter)

        progressBar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            progress = 0
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, CyberUi.dp(4)).apply {
                topMargin = CyberUi.dp(6)
            }
        }
        stageCard.addView(progressBar)
        col.addView(stageCard)

        // 2. 渲染主按钮 + 张数行 (.tt-render-row)
        val renderRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = CyberUi.dp(10)
            }
        }
        tvRenderLabel = TextView(this).apply {
            text = "渲染"
            textSize = 14f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.BG))
        }
        btnRender = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            background = CyberUi.gradientBox(this@AiRetouchActivity, CyberUi.CYAN, CyberUi.BLUE, 10)
            setPadding(CyberUi.dp(12), CyberUi.dp(11), CyberUi.dp(12), CyberUi.dp(11))
            addView(CyberUi.icon(this@AiRetouchActivity, R.drawable.ic_cyber_spark, 16, CyberUi.BG).apply {
                (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(6)
            })
            addView(tvRenderLabel)
            setOnClickListener { runRenderBatch() }
        }
        tvCountChip = TextView(this).apply {
            text = "${batchCount}张"
            textSize = 13f
            typeface = Typeface.MONOSPACE
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor(CyberUi.CYAN))
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, CyberUi.CYAN, 10)
            setPadding(CyberUi.dp(12), CyberUi.dp(11), CyberUi.dp(12), CyberUi.dp(11))
            setOnClickListener {
                batchCount = (batchCount % 4) + 1
                text = "${batchCount}张"
            }
        }
        renderRow.addView(btnRender, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
            marginEnd = CyberUi.dp(8)
        })
        renderRow.addView(tvCountChip, LinearLayout.LayoutParams(CyberUi.dp(62), ViewGroup.LayoutParams.WRAP_CONTENT))
        col.addView(renderRow)

        // 3. 提示词与预设卡 (.tt-prompt-card)
        val promptCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = CyberUi.dp(10)
            }
        }
        val promptHead = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        promptHead.addView(TextView(this).apply {
            text = "提示词"
            textSize = 12.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
        })
        promptHead.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
        tvCatSelect = makeSelectPill("-分组-") { showCategoryPicker() }
        tvPresetSelect = makeSelectPill("-预设-") { showPresetPicker() }
        promptHead.addView(tvCatSelect, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
            marginEnd = CyberUi.dp(6)
        })
        promptHead.addView(tvPresetSelect)
        promptCard.addView(promptHead)

        etPrompt = EditText(this).apply {
            hint = "输入修图提示词，或从上方选择预设..."
            textSize = 12.5f
            setTextColor(Color.parseColor(CyberUi.TEXT))
            setHintTextColor(Color.parseColor(CyberUi.MUTED))
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.BG, CyberUi.BORDER, 9)
            setPadding(CyberUi.dp(10), CyberUi.dp(8), CyberUi.dp(10), CyberUi.dp(8))
            minLines = 3
            maxLines = 6
            gravity = Gravity.TOP or Gravity.START
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = CyberUi.dp(8)
            }
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                    tvCharCount.text = "${s?.length ?: 0} / 5000"
                }
                override fun afterTextChanged(s: Editable?) {}
            })
        }
        promptCard.addView(etPrompt)

        val editorFooter = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, CyberUi.dp(6), 0, 0)
        }
        editorFooter.addView(
            CyberUi.iconBtn(this, R.drawable.ic_cyber_camera, CyberUi.CYAN, CyberUi.SURFACE_ALT, CyberUi.BORDER, 30, 15) {
                autoLoadLatestPhoto(forceToast = true)
            }.apply {
                (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(6)
            }
        )
        editorFooter.addView(
            CyberUi.iconBtn(this, R.drawable.ic_cyber_close, CyberUi.SUBTEXT, CyberUi.SURFACE_ALT, CyberUi.BORDER, 30, 14) {
                etPrompt.setText("")
            }
        )
        editorFooter.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
        tvCharCount = TextView(this).apply {
            text = "0 / 5000"
            textSize = 10f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.MUTED))
        }
        editorFooter.addView(tvCharCount)
        promptCard.addView(editorFooter)

        // 自定义预设保存/删除行
        val presetSaveRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, CyberUi.dp(8), 0, 0)
        }
        etPresetName = EditText(this).apply {
            hint = "预设名称"
            textSize = 11.5f
            isSingleLine = true
            setTextColor(Color.parseColor(CyberUi.TEXT))
            setHintTextColor(Color.parseColor(CyberUi.MUTED))
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.BG, CyberUi.BORDER, 8)
            setPadding(CyberUi.dp(8), CyberUi.dp(6), CyberUi.dp(8), CyberUi.dp(6))
        }
        presetSaveRow.addView(etPresetName, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
            marginEnd = CyberUi.dp(6)
        })
        presetSaveRow.addView(
            CyberUi.chip(this, "保存", null, CyberUi.SURFACE_ALT, CyberUi.CYAN, CyberUi.CYAN) {
                val n = etPresetName.text.toString().trim()
                val p = etPrompt.text.toString().trim()
                if (n.isEmpty() || p.isEmpty()) {
                    Toast.makeText(this, "请填写预设名和提示词", Toast.LENGTH_SHORT).show()
                } else {
                    AiRetouchClient.saveCustomPreset(this, n, p)
                    presets = AiRetouchClient.loadPresets(this)
                    selectedCategory = "自定义"
                    selectedPresetName = n
                    tvCatSelect.text = "自定义"
                    tvPresetSelect.text = n
                    Toast.makeText(this, "已保存预设", Toast.LENGTH_SHORT).show()
                }
            }.apply {
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    marginEnd = CyberUi.dp(5)
                }
            }
        )
        presetSaveRow.addView(
            CyberUi.chip(this, "删除", null, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.RED) {
                val target = etPresetName.text.toString().trim().ifEmpty { selectedPresetName }
                if (target.isNotEmpty() && AiRetouchClient.deleteCustomPreset(this, target)) {
                    presets = AiRetouchClient.loadPresets(this)
                    selectedPresetName = ""
                    tvPresetSelect.text = "-预设-"
                    Toast.makeText(this, "已删除", Toast.LENGTH_SHORT).show()
                }
            }
        )
        promptCard.addView(presetSaveRow)
        col.addView(promptCard)

        // 4. 图像输入 / 参考图折叠卡 (.tt-image-input-card，2x2 四槽)
        val refCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = CyberUi.dp(10)
            }
        }
        val refHead = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setOnClickListener {
                refExpanded = !refExpanded
                refBody.visibility = if (refExpanded) View.VISIBLE else View.GONE
                refreshRefSlots()
            }
        }
        refHead.addView(TextView(this).apply {
            text = "图像输入"
            textSize = 12.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
        })
        refHead.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
        tvRefCount = TextView(this).apply {
            text = "0/4"
            textSize = 11f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.CYAN))
            setPadding(0, 0, CyberUi.dp(8), 0)
        }
        tvRefToggle = TextView(this).apply {
            text = "参考图 · 收起"
            textSize = 11f
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE_ALT, CyberUi.BORDER, 7)
            setPadding(CyberUi.dp(8), CyberUi.dp(4), CyberUi.dp(8), CyberUi.dp(4))
        }
        refHead.addView(tvRefCount)
        refHead.addView(tvRefToggle)
        refCard.addView(refHead)

        refBody = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
            setPadding(0, CyberUi.dp(8), 0, 0)
        }
        val slots = mutableListOf<FrameLayout>()
        for (rowIdx in 0..1) {
            val r = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    if (rowIdx == 1) topMargin = CyberUi.dp(6)
                }
            }
            for (colIdx in 0..1) {
                val slotIdx = rowIdx * 2 + colIdx
                val slot = FrameLayout(this).apply {
                    background = CyberUi.box(this@AiRetouchActivity, CyberUi.BG, CyberUi.BORDER, 8)
                    layoutParams = LinearLayout.LayoutParams(0, CyberUi.dp(84), 1f).apply {
                        if (colIdx == 0) marginEnd = CyberUi.dp(6)
                    }
                    setOnClickListener {
                        if (slotIdx < refBitmaps.size) {
                            refBitmaps.removeAt(slotIdx)
                            refreshRefSlots()
                        } else if (refBitmaps.size < 4) {
                            pickRefLauncher.launch("image/*")
                        }
                    }
                }
                slots.add(slot)
                r.addView(slot)
            }
            refBody.addView(r)
        }
        refSlotViews = slots
        refCard.addView(refBody)
        col.addView(refCard)
        refreshRefSlots()

        // 5. 平台与模型 2x2 网格卡 (.tt-platform-card，仅 GRS / New API)
        val platCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = CyberUi.dp(10)
            }
        }
        val platHead = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, CyberUi.dp(8))
        }
        platHead.addView(TextView(this).apply {
            text = "平台与模型"
            textSize = 12.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
        })
        platHead.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
        tvProviderBadge = TextView(this).apply {
            textSize = 10.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.CYAN))
            setOnClickListener { switchTab(Tab.SETTINGS) }
        }
        platHead.addView(tvProviderBadge)
        platCard.addView(platHead)

        val row1 = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val (cProv, vProv) = makeGridCell("平台 / 渠道") { showProviderPicker() }
        val (cMod, vMod) = makeGridCell("模型") { showModelPicker() }
        tvGridProvider = vProv
        tvGridModel = vMod
        row1.addView(cProv, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(6) })
        row1.addView(cMod, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        platCard.addView(row1)

        val row2 = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, CyberUi.dp(6), 0, 0)
        }
        val (cRes, vRes) = makeGridCell("画质") { showResPicker() }
        val (cRat, vRat) = makeGridCell("比例") { showRatioPicker() }
        tvGridRes = vRes
        tvGridRatio = vRat
        row2.addView(cRes, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(6) })
        row2.addView(cRat, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        platCard.addView(row2)
        col.addView(platCard)

        scroll.addView(col)
        return scroll
    }

    private fun makeSelectPill(initial: String, onClick: () -> Unit): TextView =
        TextView(this).apply {
            text = initial
            textSize = 11f
            setTextColor(Color.parseColor(CyberUi.CYAN))
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE_ALT, CyberUi.BORDER, 7)
            setPadding(CyberUi.dp(8), CyberUi.dp(4), CyberUi.dp(8), CyberUi.dp(4))
            maxWidth = CyberUi.dp(105)
            isSingleLine = true
            setOnClickListener { onClick() }
        }

    private fun makeGridCell(label: String, onClick: () -> Unit): Pair<LinearLayout, TextView> {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.BG, CyberUi.BORDER, 9)
            setPadding(CyberUi.dp(9), CyberUi.dp(7), CyberUi.dp(9), CyberUi.dp(7))
            setOnClickListener { onClick() }
        }
        box.addView(TextView(this).apply {
            text = label
            textSize = 10f
            setTextColor(Color.parseColor(CyberUi.MUTED))
        })
        val valueTv = TextView(this).apply {
            textSize = 12f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.TEXT))
            isSingleLine = true
            setPadding(0, CyberUi.dp(3), 0, 0)
        }
        box.addView(valueTv)
        return Pair(box, valueTv)
    }

    // =========================================================================
    // TAB 2: 画廊（#gallery）
    // =========================================================================
    private fun buildGalleryTab(): View {
        val scroll = ScrollView(this).apply { isFillViewport = true }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(20))
        }
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(10), CyberUi.dp(8), CyberUi.dp(10), CyberUi.dp(8))
        }
        tvGallerySummary = TextView(this).apply {
            text = "GALLERY 0"
            textSize = 12f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.CYAN))
        }
        bar.addView(tvGallerySummary, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        bar.addView(
            CyberUi.chip(this, "清空", null, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.RED) {
                AiRetouchClient.clearLocalGallery(this)
                refreshGallery()
            }
        )
        col.addView(bar)

        galleryGrid = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, CyberUi.dp(10), 0, 0)
        }
        col.addView(galleryGrid)
        scroll.addView(col)
        return scroll
    }

    private fun refreshGallery() {
        galleryGrid.removeAllViews()
        val files = AiRetouchClient.listLocalGallery(this)
        tvGallerySummary.text = "GALLERY · ${files.size}"
        if (files.isEmpty()) {
            galleryGrid.addView(TextView(this).apply {
                text = "NO OUTPUTS"
                textSize = 12f
                typeface = Typeface.MONOSPACE
                gravity = Gravity.CENTER
                setTextColor(Color.parseColor(CyberUi.MUTED))
                setPadding(0, CyberUi.dp(40), 0, 0)
            })
            return
        }
        var row: LinearLayout? = null
        files.forEachIndexed { idx, file ->
            if (idx % 2 == 0) {
                row = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                        bottomMargin = CyberUi.dp(8)
                    }
                }
                galleryGrid.addView(row)
            }
            val card = buildGalleryItemCard(file)
            row?.addView(card, LinearLayout.LayoutParams(0, CyberUi.dp(170), 1f).apply {
                if (idx % 2 == 0) marginEnd = CyberUi.dp(8)
            })
        }
        if (files.size % 2 == 1) {
            row?.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
        }
    }

    private fun buildGalleryItemCard(file: File): FrameLayout {
        val card = FrameLayout(this).apply {
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(3), CyberUi.dp(3), CyberUi.dp(3), CyberUi.dp(3))
        }
        val iv = ImageView(this).apply {
            scaleType = ImageView.ScaleType.CENTER_CROP
            layoutParams = FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        }
        val opts = BitmapFactory.Options().apply { inSampleSize = 2 }
        runCatching { BitmapFactory.decodeFile(file.absolutePath, opts) }.getOrNull()?.let { iv.setImageBitmap(it) }
        card.addView(iv)
        card.setOnClickListener {
            val full = BitmapFactory.decodeFile(file.absolutePath) ?: return@setOnClickListener
            resultBitmap = full
            ivStage.setImageBitmap(full)
            tvStageEmpty.visibility = View.GONE
            tvCompareBadge.visibility = if (sourceBitmap != null) View.VISIBLE else View.GONE
            tvStageInfo.text = "${full.width}x${full.height} · GALLERY"
            switchTab(Tab.IMG2IMG)
        }
        return card
    }

    // =========================================================================
    // TAB 3: 记录（#logs）
    // =========================================================================
    private fun buildLogsTab(): View {
        val scroll = ScrollView(this).apply { isFillViewport = true }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(20))
        }
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        etLogSearch = EditText(this).apply {
            hint = "搜索模型 / 提示词..."
            textSize = 12f
            isSingleLine = true
            setTextColor(Color.parseColor(CyberUi.TEXT))
            setHintTextColor(Color.parseColor(CyberUi.MUTED))
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, CyberUi.BORDER, 9)
            setPadding(CyberUi.dp(10), CyberUi.dp(7), CyberUi.dp(10), CyberUi.dp(7))
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) { refreshLogs() }
                override fun afterTextChanged(s: Editable?) {}
            })
        }
        bar.addView(etLogSearch, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = CyberUi.dp(6) })
        bar.addView(CyberUi.chip(this, "清空", null, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.RED) {
            AiRetouchClient.clearLogs(this)
            refreshLogs()
        })
        col.addView(bar)

        logContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, CyberUi.dp(10), 0, 0)
        }
        col.addView(logContainer)
        scroll.addView(col)
        return scroll
    }

    private fun refreshLogs() {
        logContainer.removeAllViews()
        val q = etLogSearch.text.toString().trim().lowercase()
        val logs = AiRetouchClient.loadLogs(this).filter {
            q.isEmpty() || it.prompt.lowercase().contains(q) || it.model.lowercase().contains(q) || it.status.lowercase().contains(q)
        }
        if (logs.isEmpty()) {
            logContainer.addView(TextView(this).apply {
                text = "NO RECORDS"
                textSize = 12f
                typeface = Typeface.MONOSPACE
                gravity = Gravity.CENTER
                setTextColor(Color.parseColor(CyberUi.MUTED))
                setPadding(0, CyberUi.dp(40), 0, 0)
            })
            return
        }
        logs.forEach { item ->
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, CyberUi.BORDER, 10)
                setPadding(CyberUi.dp(10), CyberUi.dp(8), CyberUi.dp(10), CyberUi.dp(8))
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = CyberUi.dp(8)
                }
                setOnClickListener {
                    etPrompt.setText(item.prompt)
                    switchTab(Tab.IMG2IMG)
                }
            }
            val top = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            top.addView(TextView(this).apply {
                text = "${item.time} · ${item.provider}/${item.model}"
                textSize = 10.5f
                typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(CyberUi.CYAN))
            }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            top.addView(TextView(this).apply {
                text = if (item.ok) "OK" else "ERR"
                textSize = 10f
                typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(if (item.ok) CyberUi.GREEN else CyberUi.RED))
            })
            card.addView(top)
            card.addView(TextView(this).apply {
                text = item.prompt.take(120)
                textSize = 11.5f
                setTextColor(Color.parseColor(CyberUi.TEXT))
                setPadding(0, CyberUi.dp(4), 0, 0)
            })
            card.addView(TextView(this).apply {
                text = item.status
                textSize = 10f
                typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(CyberUi.SUBTEXT))
                setPadding(0, CyberUi.dp(3), 0, 0)
            })
            logContainer.addView(card)
        }
    }

    // =========================================================================
    // TAB 4: 设置（#settings — ZHUANG-AI 全五渠道独立配置）
    // =========================================================================
    private fun buildSettingsTab(): View {
        val scroll = ScrollView(this).apply { isFillViewport = true }
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(24))
        }

        val accentFor = mapOf(
            AiRetouchClient.Provider.GRS to CyberUi.CYAN,
            AiRetouchClient.Provider.MOMO to CyberUi.GREEN,
            AiRetouchClient.Provider.GOOGLE to CyberUi.BLUE,
            AiRetouchClient.Provider.VERTEX to CyberUi.VIOLET,
            AiRetouchClient.Provider.NEWAPI to CyberUi.MAGENTA
        )

        AiRetouchClient.Provider.values().forEachIndexed { idx, prov ->
            val accent = accentFor[prov] ?: CyberUi.CYAN
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = CyberUi.box(this@AiRetouchActivity, CyberUi.SURFACE, accent, 12)
                setPadding(CyberUi.dp(12), CyberUi.dp(12), CyberUi.dp(12), CyberUi.dp(12))
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    if (idx > 0) topMargin = CyberUi.dp(10)
                }
            }
            val head = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
            }
            head.addView(TextView(this).apply {
                text = prov.title
                textSize = 13.5f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(Color.parseColor(accent))
            }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))

            if (prov == AiRetouchClient.Provider.GRS) {
                head.addView(CyberUi.chip(this, "国内", null, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.TEXT) {
                    settingsUrlInputs[prov]?.setText("https://grsai.dakka.com.cn")
                }.apply { layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply { marginEnd = CyberUi.dp(5) } })
                head.addView(CyberUi.chip(this, "海外", null, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.TEXT) {
                    settingsUrlInputs[prov]?.setText("https://grsaiapi.com")
                })
            }
            card.addView(head)

            val etUrl = makeSettingsInput("Base URL (${prov.defaultUrl})", Prefs.getAiBaseUrl(this, prov), false)
            val etKey = makeSettingsInput("${prov.shortTitle} API Key", Prefs.getAiApiKey(this, prov), true)
            settingsUrlInputs[prov] = etUrl
            settingsKeyInputs[prov] = etKey
            card.addView(etUrl)
            card.addView(etKey)

            val act = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, CyberUi.dp(8), 0, 0)
            }
            val tvSt = TextView(this).apply {
                text = if (Prefs.getAiApiKey(this@AiRetouchActivity, prov).isNotBlank()) "KEY SAVED" else "READY"
                textSize = 10.5f
                typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            }
            settingsStatusTvs[prov] = tvSt
            act.addView(tvSt, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))

            act.addView(CyberUi.chip(this, if (prov == AiRetouchClient.Provider.GRS) "查积分" else "测连通", null, "#0C2135", accent, accent) {
                saveSettings()
                tvSt.text = "CHECKING..."
                worker.execute {
                    val (ok, msg) = AiRetouchClient.testConnection(prov, etUrl.text.toString(), etKey.text.toString())
                    runOnUiThread {
                        tvSt.text = msg
                        tvSt.setTextColor(Color.parseColor(if (ok) CyberUi.GREEN else CyberUi.RED))
                    }
                }
            }.apply {
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    marginEnd = CyberUi.dp(5)
                }
            })

            if (prov == AiRetouchClient.Provider.MOMO || prov == AiRetouchClient.Provider.NEWAPI) {
                act.addView(CyberUi.chip(this, "拉模型", null, "#240C1E", accent, accent) {
                    saveSettings()
                    tvSt.text = "FETCHING..."
                    worker.execute {
                        val list = AiRetouchClient.fetchModels(prov, etUrl.text.toString(), etKey.text.toString())
                        runOnUiThread {
                            fetchedModelsByProvider[prov] = list
                            tvSt.text = "MODELS: ${list.size}"
                            tvSt.setTextColor(Color.parseColor(CyberUi.GREEN))
                        }
                    }
                })
            }
            card.addView(act)
            col.addView(card)
        }

        col.addView(
            CyberUi.neonButton(this, "保存全部五渠道设置", R.drawable.ic_cyber_check, CyberUi.CYAN, CyberUi.BLUE, CyberUi.BG) {
                saveSettings()
                refreshPlatformGrid()
                refreshQuickUi()
                Toast.makeText(this, "已保存全部渠道配置", Toast.LENGTH_SHORT).show()
            }.apply {
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    topMargin = CyberUi.dp(14)
                }
            }
        )

        scroll.addView(col)
        return scroll
    }

    private fun makeSettingsInput(hintText: String, initial: String, secret: Boolean): EditText =
        EditText(this).apply {
            hint = hintText
            setText(initial)
            textSize = 12f
            isSingleLine = true
            typeface = Typeface.MONOSPACE
            inputType = if (secret) {
                InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            } else {
                InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            }
            setTextColor(Color.parseColor(CyberUi.TEXT))
            setHintTextColor(Color.parseColor(CyberUi.MUTED))
            background = CyberUi.box(this@AiRetouchActivity, CyberUi.BG, CyberUi.BORDER, 8)
            setPadding(CyberUi.dp(10), CyberUi.dp(8), CyberUi.dp(10), CyberUi.dp(8))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                topMargin = CyberUi.dp(8)
            }
        }

    private fun saveSettings() {
        Prefs.setAiProvider(this, provider)
        Prefs.setAiModel(this, provider, selectedModel)
        AiRetouchClient.Provider.values().forEach { prov ->
            settingsUrlInputs[prov]?.let { Prefs.setAiBaseUrl(this, prov, it.text.toString().trim()) }
            settingsKeyInputs[prov]?.let { Prefs.setAiApiKey(this, prov, it.text.toString().trim()) }
        }
    }

    // =========================================================================
    // 选择器与业务交互
    // =========================================================================
    private fun showCategoryPicker() {
        val cats = listOf("全部") + presets.map { it.category }.distinct()
        AlertDialog.Builder(this)
            .setTitle("预设分组")
            .setItems(cats.toTypedArray()) { _, idx ->
                selectedCategory = if (idx == 0) "" else cats[idx]
                tvCatSelect.text = cats[idx]
                tvPresetSelect.text = "-预设-"
            }
            .show()
    }

    private fun showPresetPicker() {
        val filtered = if (selectedCategory.isEmpty()) presets else presets.filter { it.category == selectedCategory }
        if (filtered.isEmpty()) return
        val names = filtered.map { it.name }.toTypedArray()
        AlertDialog.Builder(this)
            .setTitle("选择预设")
            .setItems(names) { _, idx ->
                val p = filtered[idx]
                selectedPresetName = p.name
                tvPresetSelect.text = p.name
                etPrompt.setText(p.prompt)
                if (p.custom) etPresetName.setText(p.name)
            }
            .show()
    }

    private fun showProviderPicker() {
        val providers = AiRetouchClient.Provider.values()
        val items = providers.map { it.title }.toTypedArray()
        AlertDialog.Builder(this)
            .setTitle("平台 / 渠道")
            .setItems(items) { _, idx ->
                provider = providers[idx]
                Prefs.setAiProvider(this, provider)
                selectedModel = Prefs.getAiModel(this, provider)
                refreshPlatformGrid()
                refreshQuickUi()
            }
            .show()
    }

    private fun showModelPicker() {
        val models = fetchedModelsByProvider[provider]?.takeIf { it.isNotEmpty() }
            ?: AiRetouchClient.defaultModelsFor(provider)
        AlertDialog.Builder(this)
            .setTitle("选择模型（${provider.shortTitle}）")
            .setItems(models.toTypedArray()) { _, idx ->
                selectedModel = models[idx]
                Prefs.setAiModel(this, provider, selectedModel)
                refreshPlatformGrid()
                refreshQuickUi()
            }
            .show()
    }

    private fun showResPicker() {
        val items = AiRetouchClient.RESOLUTIONS
        AlertDialog.Builder(this)
            .setTitle("画质")
            .setItems(items.toTypedArray()) { _, idx ->
                selectedRes = items[idx]
                refreshPlatformGrid()
                refreshQuickUi()
            }
            .show()
    }

    private fun showRatioPicker() {
        val items = AiRetouchClient.ASPECT_RATIOS
        AlertDialog.Builder(this)
            .setTitle("比例")
            .setItems(items.toTypedArray()) { _, idx ->
                selectedRatio = items[idx]
                refreshPlatformGrid()
                refreshQuickUi()
            }
            .show()
    }

    private fun refreshPlatformGrid() {
        tvProviderBadge.text = provider.title
        tvGridProvider.text = provider.title
        tvGridModel.text = selectedModel
        tvGridRes.text = if (selectedRes == "auto") "自适应" else selectedRes
        tvGridRatio.text = if (selectedRatio == "auto") "自适应" else selectedRatio
    }

    private fun refreshRefSlots() {
        tvRefCount.text = "${refBitmaps.size}/4"
        tvRefToggle.text = if (refExpanded) "参考图 · 展开" else "参考图 · 收起"
        refSlotViews.forEachIndexed { idx, slot ->
            slot.removeAllViews()
            if (idx < refBitmaps.size) {
                slot.addView(ImageView(this).apply {
                    scaleType = ImageView.ScaleType.CENTER_CROP
                    setImageBitmap(refBitmaps[idx])
                    layoutParams = FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                })
                slot.addView(TextView(this).apply {
                    text = "×"
                    textSize = 12f
                    gravity = Gravity.CENTER
                    setTextColor(Color.WHITE)
                    background = CyberUi.box(this@AiRetouchActivity, "#AA06080F", CyberUi.RED, 10)
                    layoutParams = FrameLayout.LayoutParams(CyberUi.dp(20), CyberUi.dp(20), Gravity.TOP or Gravity.END).apply {
                        topMargin = CyberUi.dp(4)
                        marginEnd = CyberUi.dp(4)
                    }
                })
            } else {
                slot.addView(TextView(this).apply {
                    text = "+"
                    textSize = 20f
                    gravity = Gravity.CENTER
                    setTextColor(Color.parseColor(CyberUi.MUTED))
                    layoutParams = FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                })
            }
        }
    }

    private fun autoLoadLatestPhoto(forceToast: Boolean = false) {
        worker.execute {
            val latest = PhotoSyncMonitor(applicationContext).queryLatestPhoto()
            val bmp = latest?.let { item ->
                val uri = ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, item.id)
                runCatching {
                    contentResolver.openInputStream(uri)?.use { it.readBytes() }
                        ?.let { AiRetouchClient.decodeBytesDownsampled(it, maxSide = 2048) }
                }.getOrNull()
            }
            runOnUiThread {
                if (bmp != null) {
                    setPrimaryBitmap(bmp, "${bmp.width}x${bmp.height} · 双击放大")
                } else if (forceToast) {
                    Toast.makeText(this, "未读取到最新照片", Toast.LENGTH_SHORT).show()
                }
            }
        }
    }

    private fun loadPrimaryFromUri(uri: Uri) {
        worker.execute {
            val bmp = runCatching {
                contentResolver.openInputStream(uri)?.use { it.readBytes() }
                    ?.let { AiRetouchClient.decodeBytesDownsampled(it, maxSide = 2048) }
            }.getOrNull()
            runOnUiThread {
                if (bmp != null) setPrimaryBitmap(bmp, "${bmp.width}x${bmp.height} · 双击放大")
            }
        }
    }

    private fun loadRefFromUri(uri: Uri) {
        worker.execute {
            val bmp = runCatching {
                contentResolver.openInputStream(uri)?.use { it.readBytes() }
                    ?.let { AiRetouchClient.decodeBytesDownsampled(it, maxSide = 1280) }
            }.getOrNull()
            runOnUiThread {
                if (bmp != null && refBitmaps.size < 4) {
                    refBitmaps.add(bmp)
                    refreshRefSlots()
                }
            }
        }
    }

    private fun setPrimaryBitmap(bmp: Bitmap, info: String) {
        sourceBitmap = bmp
        resultBitmap = null
        resultRawBytes = null
        ivStage.setImageBitmap(bmp)
        tvStageEmpty.visibility = View.GONE
        tvCompareBadge.visibility = View.GONE
        tvStageInfo.text = info
        if (::ivQuickStage.isInitialized) {
            ivQuickStage.setImageBitmap(bmp)
            tvQuickEmpty.visibility = View.GONE
            tvQuickCompareBadge.visibility = View.GONE
            tvQuickInfo.text = info
        }
    }

    private fun runRenderBatch(fromQuick: Boolean = false) {
        if (busy.get()) return
        val src = sourceBitmap
        if (src == null) {
            Toast.makeText(this, "请先选择主图", Toast.LENGTH_SHORT).show()
            return
        }
        val apiKey = Prefs.getAiApiKey(this, provider)
        if (apiKey.isBlank()) {
            Toast.makeText(this, "请先在设置页填写 ${provider.title} 的 API Key", Toast.LENGTH_SHORT).show()
            switchTab(Tab.SETTINGS)
            return
        }
        if (fromQuick) {
            compileQuickPromptAsync { compiled ->
                if (busy.get()) return@compileQuickPromptAsync
                if (compiled.isBlank()) {
                    Toast.makeText(this, "当前参数滑块均为关闭，请调高至少一项滑块或填写补充要求", Toast.LENGTH_SHORT).show()
                } else {
                    executeRenderWithPrompt(src, compiled, count = 1)
                }
            }
        } else {
            val prompt = etPrompt.text.toString().trim()
            if (prompt.isEmpty()) {
                Toast.makeText(this, "请输入提示词或选预设", Toast.LENGTH_SHORT).show()
                return
            }
            executeRenderWithPrompt(src, prompt, count = batchCount)
        }
    }

    private fun executeRenderWithPrompt(src: Bitmap, prompt: String, count: Int) {
        val apiKey = Prefs.getAiApiKey(this, provider)
        val baseUrl = Prefs.getAiBaseUrl(this, provider)
        val refsCopy = refBitmaps.toList()

        busy.set(true)
        progressBar.visibility = View.VISIBLE
        progressBar.progress = 5
        tvRenderLabel.text = "渲染中..."
        if (::pbQuick.isInitialized) {
            pbQuick.visibility = View.VISIBLE
            pbQuick.progress = 5
            tvQuickRunLabel.text = "出图中..."
        }

        worker.execute {
            try {
                for (i in 1..count) {
                    val res = AiRetouchClient.retouchImage(
                        provider = provider,
                        baseUrl = baseUrl,
                        apiKey = apiKey,
                        model = selectedModel,
                        imageSize = selectedRes,
                        aspectRatio = selectedRatio,
                        sourceBitmap = src,
                        extraRefBitmaps = refsCopy,
                        prompt = prompt
                    ) { pct, stage ->
                        runOnUiThread {
                            progressBar.progress = pct
                            val lbl = if (count > 1) "[$i/$count] $stage $pct%" else "$stage $pct%"
                            tvRenderLabel.text = lbl
                            if (::pbQuick.isInitialized) {
                                pbQuick.progress = pct
                                tvQuickRunLabel.text = lbl
                            }
                        }
                    }
                    AiRetouchClient.appendLog(this, provider.title, selectedModel, res.ok, res.message, prompt)
                    if (res.ok && res.bitmap != null) {
                        AiRetouchClient.saveToLocalGallery(this, res.bitmap)
                        runOnUiThread {
                            resultBitmap = res.bitmap
                            resultRawBytes = res.rawImageBytes
                            ivStage.setImageBitmap(res.bitmap)
                            tvStageEmpty.visibility = View.GONE
                            tvCompareBadge.visibility = View.VISIBLE
                            tvCompareBadge.text = "生成图 AFTER"
                            tvCompareBadge.background = CyberUi.box(this, CyberUi.CYAN, CyberUi.CYAN, 6)
                            tvStageInfo.text = "DONE ${res.bitmap.width}x${res.bitmap.height} · 双击放大 · 长按对比"
                            if (::ivQuickStage.isInitialized) {
                                ivQuickStage.setImageBitmap(res.bitmap)
                                tvQuickEmpty.visibility = View.GONE
                                tvQuickCompareBadge.visibility = View.VISIBLE
                                tvQuickCompareBadge.text = "生成图 AFTER"
                                tvQuickCompareBadge.background = CyberUi.box(this, CyberUi.CYAN, CyberUi.CYAN, 6)
                                tvQuickInfo.text = "DONE ${res.bitmap.width}x${res.bitmap.height} · 双击放大 · 长按对比"
                            }
                        }
                    } else {
                        runOnUiThread {
                            tvStageInfo.text = res.message
                            if (::tvQuickInfo.isInitialized) tvQuickInfo.text = res.message
                            Toast.makeText(this, res.message, Toast.LENGTH_LONG).show()
                        }
                        break
                    }
                }
            } finally {
                busy.set(false)
                runOnUiThread {
                    progressBar.visibility = View.GONE
                    tvRenderLabel.text = "渲染"
                    if (::pbQuick.isInitialized) {
                        pbQuick.visibility = View.GONE
                        tvQuickRunLabel.text = "立即快速出图"
                    }
                }
            }
        }
    }

    private fun saveCurrentResult() {
        val bmp = resultBitmap ?: sourceBitmap
        if (bmp == null) {
            Toast.makeText(this, "暂无图片可保存", Toast.LENGTH_SHORT).show()
            return
        }
        val raw = if (resultBitmap != null) resultRawBytes else null
        worker.execute {
            val ok = AiRetouchClient.saveBitmapToGallery(this, bmp, raw)
            runOnUiThread {
                Toast.makeText(this, if (ok) "已保存原画质至 Pictures/OpenFlashAI" else "保存失败", Toast.LENGTH_SHORT).show()
            }
        }
    }
}
