package io.github.shengmojiaogexing.openflashtrigger

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat

/**
 * Aurora Studio 极简主中枢（零 Emoji · 全 Vector SVG · 零副标题）：
 * - 顶栏：品牌 + 实时引闪器连接状态胶囊
 * - 主区：SHOOT 去拍摄 / AURORA LIGHT 灯光协同 / DREAM AI 去修图
 * - 底栏：引闪器管理 + 三项权限状态灯
 */
class MainActivity : AppCompatActivity() {

    private lateinit var connDot: View
    private lateinit var tvConnLabel: TextView
    private lateinit var tvDelayReadout: TextView
    private lateinit var tvLightReadout: TextView
    private lateinit var dotOverlay: View
    private lateinit var dotAcc: View
    private lateinit var dotMedia: View

    private val statusListener: (String, Boolean) -> Unit = { msg, ok ->
        runOnUiThread {
            val label = when {
                ok && msg.contains("X3 Pro", ignoreCase = true) ->
                    if (TriggerHub.mirrorActive) "X3PRO 2WAY" else "X3PRO BLE"
                ok && msg.contains("X3", ignoreCase = true) ->
                    if (TriggerHub.mirrorActive) "X3 2WAY" else "X3 USB"
                else -> "OFFLINE"
            }
            tvConnLabel.text = label
            tvConnLabel.setTextColor(Color.parseColor(if (ok) CyberUi.GREEN else CyberUi.SUBTEXT))
            connDot.background = CyberUi.box(this, if (ok) CyberUi.GREEN else CyberUi.MUTED, if (ok) CyberUi.GREEN else CyberUi.MUTED, 99, 0)
        }
    }

    private val lightStateListener: () -> Unit = {
        runOnUiThread { refreshLightReadout() }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        window.statusBarColor = Color.parseColor(CyberUi.BG)
        window.navigationBarColor = Color.parseColor(CyberUi.BG)
        LightSynergyEngine.init(applicationContext)
        buildUi()
        UpdateManager.ensureChecked(this)
        TriggerHub.addListener(statusListener)
        LightSynergyEngine.addListener(lightStateListener)
        BleLightManager.addListener(lightStateListener)
        handleUsbIntent(intent)
        TriggerHub.autoDetectAndConnect(this, force = true)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleUsbIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        TriggerHub.autoDetectAndConnect(this)
        refreshStatus()
    }

    override fun onDestroy() {
        TriggerHub.removeListener(statusListener)
        LightSynergyEngine.removeListener(lightStateListener)
        BleLightManager.removeListener(lightStateListener)
        super.onDestroy()
    }

    private fun handleUsbIntent(intent: Intent?) {
        if (intent?.action == android.hardware.usb.UsbManager.ACTION_USB_DEVICE_ATTACHED) {
            @Suppress("DEPRECATION")
            val dev = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                intent.getParcelableExtra(android.hardware.usb.UsbManager.EXTRA_DEVICE, android.hardware.usb.UsbDevice::class.java)
            } else {
                intent.getParcelableExtra(android.hardware.usb.UsbManager.EXTRA_DEVICE)
            }
            val info = dev?.let { GodoxUsbCatalog.classify(it) }
            if (info != null && (info.protocol == "G1" || info.protocol == "G2")) {
                startActivity(Intent(this, FlashStudioActivity::class.java))
                return
            }
            Prefs.setMode(this, DeviceMode.X3_USB)
            TriggerHub.switchTo(X3UsbTransport(applicationContext))
        }
    }

    private fun buildUi() {
        val scroll = ScrollView(this).apply {
            setBackgroundColor(Color.parseColor(CyberUi.BG))
            isFillViewport = true
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(18), CyberUi.dp(20), CyberUi.dp(18), CyberUi.dp(24))
        }

        // ==================== 顶栏 ====================
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, CyberUi.dp(20))
        }
        val brandCol = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        brandCol.addView(TextView(this).apply {
            text = "OPENFLASH // STUDIO"
            textSize = 10.5f
            letterSpacing = 0.22f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.CYAN))
        })
        brandCol.addView(TextView(this).apply {
            text = "神牛全能工作站"
            textSize = 22f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
        })

        val connPill = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = CyberUi.box(this@MainActivity, CyberUi.SURFACE, CyberUi.BORDER, 99)
            setPadding(CyberUi.dp(12), CyberUi.dp(7), CyberUi.dp(12), CyberUi.dp(7))
            setOnClickListener { startActivity(Intent(this@MainActivity, TriggerManageActivity::class.java)) }
        }
        connDot = CyberUi.statusDot(this, CyberUi.MUTED, 8).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(7)
        }
        tvConnLabel = TextView(this).apply {
            text = "OFFLINE"
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
        }
        connPill.addView(connDot)
        connPill.addView(tvConnLabel)

        topBar.addView(brandCol, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        topBar.addView(connPill)
        root.addView(topBar)

        // ==================== 主卡 1：FIRMWARE STUDIO / 刷固件与定制 ====================
        val flashCard = buildHeroCard(
            eyebrow = "FIRMWARE STUDIO",
            title = "固件定制与刷机",
            iconRes = R.drawable.ic_cyber_usb,
            cardStart = "#122620",
            cardEnd = CyberUi.SURFACE,
            strokeHex = CyberUi.GREEN,
            iconStart = CyberUi.GREEN,
            iconEnd = CyberUi.CYAN,
            iconTint = CyberUi.BG,
            eyebrowColor = CyberUi.GREEN
        ) { startActivity(Intent(this@MainActivity, FlashStudioActivity::class.java)) }
        flashCard.second.text = "124 机型 · G1/G2/G3 OTG"
        root.addView(flashCard.first)

        // ==================== 主卡 2：SHOOT / 引闪拍摄 ====================
        val shootCard = buildHeroCard(
            eyebrow = "SHOOT & TRIGGER",
            title = "引闪拍摄",
            iconRes = R.drawable.ic_cyber_camera,
            cardStart = "#13262A",
            cardEnd = CyberUi.SURFACE,
            strokeHex = CyberUi.ACCENT,
            iconStart = CyberUi.ACCENT,
            iconEnd = CyberUi.BLUE,
            iconTint = CyberUi.BG,
            eyebrowColor = CyberUi.CYAN
        ) { openCameraWithFloatingTrigger() }
        tvDelayReadout = shootCard.second
        tvDelayReadout.text = "SYNC 120ms"
        root.addView(shootCard.first)

        // ==================== 主卡 3：ZHUANG AI / AI 修图 ====================
        val aiCard = buildHeroCard(
            eyebrow = "ZHUANG AI · QUICK",
            title = "AI 快速修图",
            iconRes = R.drawable.ic_cyber_spark,
            cardStart = "#241925",
            cardEnd = CyberUi.SURFACE,
            strokeHex = CyberUi.MAGENTA,
            iconStart = CyberUi.MAGENTA,
            iconEnd = CyberUi.VIOLET,
            iconTint = CyberUi.BG,
            eyebrowColor = CyberUi.MAGENTA
        ) { startActivity(Intent(this@MainActivity, AiRetouchActivity::class.java)) }
        aiCard.second.text = "5 渠道 · 38 快修 · 69 预设"
        root.addView(aiCard.first)

        // ==================== 主卡 4：AURORA LIGHT / 灯光协同 ====================
        val lightCard = buildHeroCard(
            eyebrow = "LIGHT SYNERGY",
            title = "五品牌灯光协同",
            iconRes = R.drawable.ic_aurora_layers,
            cardStart = "#14222B",
            cardEnd = CyberUi.SURFACE,
            strokeHex = CyberUi.CYAN,
            iconStart = CyberUi.CYAN,
            iconEnd = CyberUi.ACCENT,
            iconTint = CyberUi.BG,
            eyebrowColor = CyberUi.CYAN
        ) { startActivity(Intent(this@MainActivity, LightStudioActivity::class.java)) }
        tvLightReadout = lightCard.second
        root.addView(lightCard.first)

        // ==================== 底卡 4：TRIGGER / 引闪器管理 ====================
        val trigCard = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = CyberUi.box(this@MainActivity, CyberUi.SURFACE, CyberUi.BORDER, 16)
            setPadding(CyberUi.dp(16), CyberUi.dp(15), CyberUi.dp(16), CyberUi.dp(15))
            setOnClickListener { startActivity(Intent(this@MainActivity, TriggerManageActivity::class.java)) }
        }
        val trigIcon = CyberUi.icon(this, R.drawable.ic_cyber_bolt, 20, CyberUi.CYAN).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(12)
        }
        val trigTitle = TextView(this).apply {
            text = "引闪器管理"
            textSize = 15f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
        }
        val permDots = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        dotOverlay = CyberUi.statusDot(this, CyberUi.MUTED, 7).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(5)
        }
        dotAcc = CyberUi.statusDot(this, CyberUi.MUTED, 7).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(5)
        }
        dotMedia = CyberUi.statusDot(this, CyberUi.MUTED, 7)
        permDots.addView(dotOverlay)
        permDots.addView(dotAcc)
        permDots.addView(dotMedia)

        trigCard.addView(trigIcon)
        trigCard.addView(trigTitle, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        trigCard.addView(permDots)
        root.addView(trigCard)

        scroll.addView(root)
        setContentView(scroll)
    }

    private fun buildHeroCard(
        eyebrow: String,
        title: String,
        iconRes: Int,
        cardStart: String,
        cardEnd: String,
        strokeHex: String,
        iconStart: String,
        iconEnd: String,
        iconTint: String,
        eyebrowColor: String,
        onClick: () -> Unit
    ): Pair<LinearLayout, TextView> {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = CyberUi.gradientBox(this@MainActivity, cardStart, cardEnd, 18, strokeHex)
            setPadding(CyberUi.dp(18), CyberUi.dp(22), CyberUi.dp(18), CyberUi.dp(22))
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = CyberUi.dp(12) }
            setOnClickListener { onClick() }
        }
        val iconWrap = LinearLayout(this).apply {
            gravity = Gravity.CENTER
            background = CyberUi.gradientBox(this@MainActivity, iconStart, iconEnd, 14)
            val s = CyberUi.dp(52)
            layoutParams = LinearLayout.LayoutParams(s, s).apply { marginEnd = CyberUi.dp(16) }
            addView(CyberUi.icon(this@MainActivity, iconRes, 25, iconTint))
        }
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(TextView(this).apply {
            text = eyebrow
            textSize = 10.5f
            letterSpacing = 0.2f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(eyebrowColor))
        })
        col.addView(TextView(this).apply {
            text = title
            textSize = 21f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
        })
        val readout = TextView(this).apply {
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            setPadding(0, CyberUi.dp(4), 0, 0)
        }
        col.addView(readout)
        card.addView(iconWrap)
        card.addView(col, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        return Pair(card, readout)
    }

    private fun refreshLightReadout() {
        val bound = LightSynergyEngine.getBoundLights().size
        val online = BleLightManager.getConnectedCount()
        val syncTag = if (LightSynergyEngine.synergyEnabled) "A-F SYNC" else "SOLO"
        tvLightReadout.text = "$syncTag · BLE $online/$bound"
    }

    private fun refreshStatus() {
        tvDelayReadout.text = "SYNC ${Prefs.getDelayMs(this)}ms"
        refreshLightReadout()
        val ov = Settings.canDrawOverlays(this)
        val ac = ShutterAccessibilityService.isRunning()
        val perm = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            Manifest.permission.READ_MEDIA_IMAGES
        } else Manifest.permission.READ_EXTERNAL_STORAGE
        val md = ContextCompat.checkSelfPermission(this, perm) == PackageManager.PERMISSION_GRANTED

        fun setDot(v: View, ok: Boolean) {
            v.background = CyberUi.box(this, if (ok) CyberUi.GREEN else CyberUi.RED, if (ok) CyberUi.GREEN else CyberUi.RED, 99, 0)
        }
        setDot(dotOverlay, ov)
        setDot(dotAcc, ac)
        setDot(dotMedia, md)
    }

    private fun openCameraWithFloatingTrigger() {
        if (!Settings.canDrawOverlays(this)) {
            Toast.makeText(this, "需开启悬浮窗权限", Toast.LENGTH_SHORT).show()
            startActivity(Intent(this, TriggerManageActivity::class.java))
            return
        }
        TriggerHub.autoDetectAndConnect(this)
        ContextCompat.startForegroundService(this, Intent(this, FloatingTriggerService::class.java))
        runCatching { startActivity(Intent(MediaStore.INTENT_ACTION_STILL_IMAGE_CAMERA)) }
    }
}
