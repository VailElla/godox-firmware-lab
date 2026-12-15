package io.github.shengmojiaogexing.openflashtrigger

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.IBinder
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.app.NotificationCompat
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.abs

/**
 * 赛博朋克悬浮窗引闪服务 v2.0.0（零 Emoji · 全 Vector SVG · 防休眠 · 自动重连）
 */
class FloatingTriggerService : Service() {

    companion object {
        private const val CH_ID = "godox_floating_trigger"
        private const val NOTIF_ID = 10086
    }

    private lateinit var wm: WindowManager
    private lateinit var photoMonitor: PhotoSyncMonitor

    private var panelView: View? = null
    private lateinit var panelParams: WindowManager.LayoutParams

    private var bigShutterView: View? = null
    private lateinit var bigShutterParams: WindowManager.LayoutParams
    private lateinit var bigShutterCore: FrameLayout

    private var crosshairView: View? = null

    private val scheduler = Executors.newSingleThreadScheduledExecutor()
    private val worker = Executors.newSingleThreadExecutor()
    private val sweeping = AtomicBoolean(false)
    private val shotLock = AtomicBoolean(false)
    @Volatile
    private var lastShotElapsedMs: Long = 0L

    @Volatile
    private var cachedBaseline: SyncAnalyzer.ZoneMetrics? = null

    private var delayMs: Int = 120
    private var activeGroup: Int = 0
    private var modelingOn: Boolean = false
    private var autoMonitorOn: Boolean = true
    private var doubleFlashOn: Boolean = false
    private var expandedSettings: Boolean = false
    private var minimized: Boolean = false

    private lateinit var fullCard: LinearLayout
    private lateinit var miniOrb: LinearLayout
    private lateinit var statusDot: View
    private lateinit var tvStatus: TextView
    private lateinit var tvOrientBadge: TextView
    private lateinit var tvDelay: TextView
    private lateinit var tvAutoChip: TextView
    private lateinit var tvDoubleChip: TextView
    private lateinit var tvDiag: TextView
    private lateinit var tvPower: TextView
    private lateinit var btnSweep: LinearLayout
    private lateinit var tvSweepLabel: TextView
    private lateinit var ivSweepIcon: ImageView
    private lateinit var tvCalibLabel: TextView
    private lateinit var btnLamp: LinearLayout
    private lateinit var extraPanel: LinearLayout

    private val statusListener: (String, Boolean) -> Unit = { msg, ok ->
        panelView?.post {
            val shortMsg = when {
                ok && msg.contains("X3 Pro", ignoreCase = true) ->
                    if (TriggerHub.mirrorActive) "X3P 2WAY" else "X3PRO BLE"
                ok && msg.contains("X3", ignoreCase = true) ->
                    if (TriggerHub.mirrorActive) "X3 2WAY" else "X3 USB"
                else -> "OFFLINE"
            }
            tvStatus.text = shortMsg
            val c = if (ok) CyberUi.GREEN else CyberUi.AMBER
            tvStatus.setTextColor(Color.parseColor(c))
            (statusDot.background as? GradientDrawable)?.setColor(Color.parseColor(c))
        }
    }

    private val synergyListener: () -> Unit = {
        panelView?.post { refreshActiveGroupReadout() }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        wm = getSystemService(WINDOW_SERVICE) as WindowManager
        photoMonitor = PhotoSyncMonitor(applicationContext)
        LightSynergyEngine.init(applicationContext)
        delayMs = Prefs.getDelayMs(this)
        activeGroup = Prefs.getActiveGroup(this)
        autoMonitorOn = Prefs.isAutoMonitorEnabled(this)
        doubleFlashOn = Prefs.isDoubleFlashEnabled(this)

        runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                startForeground(NOTIF_ID, buildNotification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
            } else {
                startForeground(NOTIF_ID, buildNotification())
            }
        }
        createControlPanel()
        createBigShutterButton()
        TriggerHub.addListener(statusListener)
        LightSynergyEngine.addListener(synergyListener)
        TriggerHub.autoDetectAndConnect(this, force = true)
        scheduler.scheduleAtFixedRate({
            if (!TriggerHub.connected) {
                TriggerHub.autoDetectAndConnect(this@FloatingTriggerService)
            }
        }, 2500L, 2500L, TimeUnit.MILLISECONDS)
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        val land = newConfig.orientation == Configuration.ORIENTATION_LANDSCAPE || Prefs.isLandscape(this)
        panelView?.post {
            refreshOrientationBadge(land)
            val dm = resources.displayMetrics
            panelParams.x = panelParams.x.coerceIn(dp(6), (dm.widthPixels - dp(230)).coerceAtLeast(dp(6)))
            panelParams.y = panelParams.y.coerceIn(dp(20), (dm.heightPixels - dp(120)).coerceAtLeast(dp(20)))
            panelView?.let { runCatching { wm.updateViewLayout(it, panelParams) } }

            val (bx, by) = Prefs.getBigBtnPos(this, land)
            bigShutterParams.x = bx.coerceIn(dp(6), (dm.widthPixels - dp(84)).coerceAtLeast(dp(6)))
            bigShutterParams.y = by.coerceIn(dp(20), (dm.heightPixels - dp(84)).coerceAtLeast(dp(20)))
            bigShutterView?.let { runCatching { wm.updateViewLayout(it, bigShutterParams) } }

            setDiag(if (land) "ORIENT: H" else "ORIENT: V", CyberUi.CYAN)
        }
    }

    override fun onDestroy() {
        sweeping.set(false)
        TriggerHub.removeListener(statusListener)
        LightSynergyEngine.removeListener(synergyListener)
        removeCrosshair()
        panelView?.let { runCatching { wm.removeView(it) } }
        bigShutterView?.let { runCatching { wm.removeView(it) } }
        panelView = null
        bigShutterView = null
        scheduler.shutdownNow()
        worker.shutdownNow()
        super.onDestroy()
    }

    private fun buildNotification(): Notification {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(CH_ID, "GODOX X3 TRIGGER", NotificationManager.IMPORTANCE_LOW)
            (getSystemService(NOTIFICATION_SERVICE) as NotificationManager).createNotificationChannel(ch)
        }
        return NotificationCompat.Builder(this, CH_ID)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle("GODOX X3 / X3 PRO")
            .setContentText("OVERLAY ACTIVE")
            .setOngoing(true)
            .build()
    }

    private fun overlayWindowType(): Int =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
        } else {
            @Suppress("DEPRECATION")
            WindowManager.LayoutParams.TYPE_PHONE
        }

    private fun dp(v: Int): Int = CyberUi.dp(this, v)

    /**
     * 窗口 2：独立 76dp 霓虹圆形快门键（全 SVG 闪电，短按同步拍摄，长按 TEST 试闪，拖动定位）
     */
    private fun createBigShutterButton() {
        val land = Prefs.isLandscape(this)
        val (bx, by) = Prefs.getBigBtnPos(this, land)
        bigShutterParams = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            overlayWindowType(),
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
                WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = bx
            y = by
        }

        val outerRing = FrameLayout(this).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(Color.parseColor("#8806080F"))
                setStroke(dp(2), Color.parseColor("#CC00F0FF"))
            }
            setPadding(dp(6), dp(6), dp(6), dp(6))
        }

        bigShutterCore = FrameLayout(this).apply {
            background = GradientDrawable(
                GradientDrawable.Orientation.TL_BR,
                intArrayOf(Color.parseColor(CyberUi.CYAN), Color.parseColor(CyberUi.BLUE))
            ).apply {
                shape = GradientDrawable.OVAL
                setStroke(dp(2), Color.parseColor("#E0F2FE"))
            }
            layoutParams = FrameLayout.LayoutParams(dp(64), dp(64))
            addView(
                CyberUi.icon(this@FloatingTriggerService, R.drawable.ic_cyber_bolt, 28, CyberUi.BG).apply {
                    layoutParams = FrameLayout.LayoutParams(dp(28), dp(28), Gravity.CENTER)
                }
            )
        }
        outerRing.addView(bigShutterCore)

        var initX = 0
        var initY = 0
        var touchX = 0f
        var touchY = 0f
        var downTime = 0L
        var moved = false

        outerRing.setOnTouchListener { _, ev ->
            when (ev.action) {
                MotionEvent.ACTION_DOWN -> {
                    initX = bigShutterParams.x
                    initY = bigShutterParams.y
                    touchX = ev.rawX
                    touchY = ev.rawY
                    downTime = System.currentTimeMillis()
                    moved = false
                    bigShutterCore.scaleX = 0.90f
                    bigShutterCore.scaleY = 0.90f
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = (ev.rawX - touchX).toInt()
                    val dy = (ev.rawY - touchY).toInt()
                    if (abs(dx) > 10 || abs(dy) > 10) moved = true
                    if (moved) {
                        bigShutterParams.x = initX + dx
                        bigShutterParams.y = initY + dy
                        wm.updateViewLayout(outerRing, bigShutterParams)
                    }
                    true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    bigShutterCore.scaleX = 1.0f
                    bigShutterCore.scaleY = 1.0f
                    if (moved) {
                        Prefs.setBigBtnPos(this, bigShutterParams.x, bigShutterParams.y, Prefs.isLandscape(this))
                    } else if (ev.action == MotionEvent.ACTION_UP) {
                        val heldMs = System.currentTimeMillis() - downTime
                        if (heldMs >= 550) {
                            val ok = TriggerHub.fire(1)
                            setDiag(if (ok) "TEST FIRE OK" else "TRIGGER OFFLINE", if (ok) CyberUi.GREEN else CyberUi.RED)
                        } else {
                            triggerSyncedShot()
                        }
                    }
                    true
                }
                else -> false
            }
        }

        bigShutterView = outerRing
        wm.addView(outerRing, bigShutterParams)
    }

    /**
     * 窗口 1：赛博朋克紧凑悬浮控制台
     */
    private fun createControlPanel() {
        panelParams = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            overlayWindowType(),
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
                WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = dp(10)
            y = dp(64)
        }

        val wrapper = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

        miniOrb = LinearLayout(this).apply {
            gravity = Gravity.CENTER
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(Color.parseColor("#E606080F"))
                setStroke(dp(1), Color.parseColor(CyberUi.CYAN))
            }
            layoutParams = LinearLayout.LayoutParams(dp(42), dp(42))
            visibility = View.GONE
            addView(CyberUi.icon(this@FloatingTriggerService, R.drawable.ic_cyber_settings, 20, CyberUi.CYAN))
            setOnClickListener { setMinimized(false) }
        }
        enableDrag(miniOrb, panelParams, wrapper, allowClick = true)
        wrapper.addView(miniOrb)

        fullCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@FloatingTriggerService, "#E606080F", "#8800F0FF", 14, 1)
            setPadding(dp(9), dp(7), dp(9), dp(8))
        }

        // 顶栏
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        statusDot = CyberUi.statusDot(this, if (TriggerHub.connected) CyberUi.GREEN else CyberUi.AMBER, 7).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = dp(5)
        }
        tvStatus = TextView(this).apply {
            text = if (TriggerHub.connected) "X3 READY" else "OFFLINE"
            textSize = 10.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(if (TriggerHub.connected) CyberUi.GREEN else CyberUi.AMBER))
            isSingleLine = true
        }
        tvOrientBadge = TextView(this).apply {
            textSize = 10f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.CYAN))
            background = CyberUi.box(this@FloatingTriggerService, "#0C2135", CyberUi.CYAN, 5, 1)
            setPadding(dp(5), dp(1), dp(5), dp(1))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply {
                marginStart = dp(6)
                marginEnd = dp(6)
            }
        }
        header.addView(statusDot)
        header.addView(tvStatus, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        header.addView(tvOrientBadge)
        header.addView(makeSvgMiniBtn(R.drawable.ic_cyber_min, CyberUi.SUBTEXT) { setMinimized(true) })
        header.addView(makeSvgMiniBtn(R.drawable.ic_cyber_settings, CyberUi.CYAN) {
            expandedSettings = !expandedSettings
            extraPanel.visibility = if (expandedSettings) View.VISIBLE else View.GONE
        })
        header.addView(makeSvgMiniBtn(R.drawable.ic_cyber_close, CyberUi.RED, marginEndDp = 0) { stopSelf() })
        enableDrag(header, panelParams, wrapper)
        fullCard.addView(header)

        // 工具行：SYNC + TEST + 2X + AUTO
        val toolRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(7), 0, dp(6))
        }
        ivSweepIcon = CyberUi.icon(this, R.drawable.ic_cyber_radar, 14, CyberUi.BG).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = dp(4)
        }
        tvSweepLabel = TextView(this).apply {
            text = "SYNC"
            textSize = 11f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.BG))
        }
        btnSweep = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            background = CyberUi.gradientBox(this@FloatingTriggerService, CyberUi.CYAN, CyberUi.BLUE, 8)
            setPadding(dp(9), dp(5), dp(9), dp(5))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { marginEnd = dp(4) }
            addView(ivSweepIcon)
            addView(tvSweepLabel)
            setOnClickListener { toggleAutoSweep() }
        }
        val btnTest = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            background = CyberUi.box(this@FloatingTriggerService, CyberUi.SURFACE_ALT, CyberUi.BORDER, 8)
            setPadding(dp(7), dp(5), dp(7), dp(5))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { marginEnd = dp(4) }
            addView(CyberUi.icon(this@FloatingTriggerService, R.drawable.ic_cyber_bolt, 13, CyberUi.CYAN).apply {
                (layoutParams as LinearLayout.LayoutParams).marginEnd = dp(3)
            })
            addView(TextView(this@FloatingTriggerService).apply {
                text = "TEST"
                textSize = 10.5f
                typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(CyberUi.TEXT))
            })
            setOnClickListener {
                val ok = TriggerHub.fire(1)
                setDiag(if (ok) "TEST OK" else "TRIGGER OFFLINE", if (ok) CyberUi.GREEN else CyberUi.RED)
            }
        }
        tvDoubleChip = TextView(this).apply {
            textSize = 10.5f
            typeface = Typeface.MONOSPACE
            setPadding(dp(7), dp(5), dp(7), dp(5))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { marginEnd = dp(4) }
            setOnClickListener {
                doubleFlashOn = !doubleFlashOn
                Prefs.setDoubleFlashEnabled(this@FloatingTriggerService, doubleFlashOn)
                refreshChips()
                setDiag(if (doubleFlashOn) "2X FLASH ON (+16ms)" else "1X FLASH", CyberUi.AMBER)
            }
        }
        tvAutoChip = TextView(this).apply {
            textSize = 10.5f
            typeface = Typeface.MONOSPACE
            setPadding(dp(7), dp(5), dp(7), dp(5))
            setOnClickListener {
                autoMonitorOn = !autoMonitorOn
                Prefs.setAutoMonitorEnabled(this@FloatingTriggerService, autoMonitorOn)
                refreshChips()
            }
        }
        toolRow.addView(btnSweep)
        toolRow.addView(btnTest)
        toolRow.addView(tvDoubleChip)
        toolRow.addView(tvAutoChip)
        fullCard.addView(toolRow)

        // 延迟微调行
        val delayRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        tvDelay = TextView(this).apply {
            text = "Δt ${delayMs}ms"
            textSize = 12f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.CYAN))
            setPadding(dp(6), 0, dp(6), 0)
        }
        delayRow.addView(makeMonoBtn("-50") { adjustDelay(-50) })
        delayRow.addView(makeMonoBtn("-10") { adjustDelay(-10) })
        delayRow.addView(tvDelay)
        delayRow.addView(makeMonoBtn("+10") { adjustDelay(10) })
        delayRow.addView(makeMonoBtn("+50", marginEndDp = 0) { adjustDelay(50) })
        fullCard.addView(delayRow)

        // 单行极简状态读数
        tvDiag = TextView(this).apply {
            text = "READY"
            textSize = 10f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            setPadding(dp(2), dp(5), dp(2), 0)
            maxWidth = dp(248)
            isSingleLine = true
        }
        fullCard.addView(tvDiag)

        // 折叠扩展区
        extraPanel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
            setPadding(0, dp(7), 0, 0)
        }

        val quickRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        tvCalibLabel = TextView(this).apply {
            textSize = 11.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.CYAN))
        }
        val btnCalib = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            background = CyberUi.box(this@FloatingTriggerService, "#0C2135", CyberUi.CYAN, 8)
            setPadding(dp(10), dp(7), dp(10), dp(7))
            addView(CyberUi.icon(this@FloatingTriggerService, R.drawable.ic_cyber_target, 15, CyberUi.CYAN).apply {
                (layoutParams as LinearLayout.LayoutParams).marginEnd = dp(5)
            })
            addView(tvCalibLabel)
            setOnClickListener { showCrosshairCalibrator() }
        }
        val btnAi = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            background = CyberUi.box(this@FloatingTriggerService, "#240C1E", CyberUi.MAGENTA, 8)
            setPadding(dp(10), dp(7), dp(10), dp(7))
            addView(CyberUi.icon(this@FloatingTriggerService, R.drawable.ic_cyber_spark, 15, CyberUi.MAGENTA).apply {
                (layoutParams as LinearLayout.LayoutParams).marginEnd = dp(5)
            })
            addView(TextView(this@FloatingTriggerService).apply {
                text = "AI 修图"
                textSize = 11.5f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(Color.parseColor(CyberUi.MAGENTA))
            })
            setOnClickListener {
                startActivity(Intent(this@FloatingTriggerService, AiRetouchActivity::class.java).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                })
            }
        }
        quickRow.addView(btnCalib, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = dp(6) })
        quickRow.addView(btnAi, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        extraPanel.addView(quickRow)

        val pwrRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, dp(6), 0, 0)
        }
        tvPower = TextView(this).apply {
            text = formatActiveGroupText()
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.CYAN))
            background = CyberUi.box(this@FloatingTriggerService, CyberUi.SURFACE_INPUT, CyberUi.BORDER, 7)
            setPadding(dp(8), dp(4), dp(8), dp(4))
            setOnClickListener {
                activeGroup = (activeGroup + 1) % 6
                Prefs.setActiveGroup(this@FloatingTriggerService, activeGroup)
                refreshActiveGroupReadout()
            }
        }
        val btnLightStudio = makeSvgMiniBtn(R.drawable.ic_aurora_layers, CyberUi.CYAN, marginEndDp = 4) {
            startActivity(Intent(this@FloatingTriggerService, LightStudioActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            })
        }
        btnLamp = makeSvgMiniBtn(R.drawable.ic_cyber_lamp, CyberUi.SUBTEXT, marginEndDp = 0) {
            modelingOn = !modelingOn
            TriggerHub.setModelingLamp(modelingOn)
            refreshLampBtn()
            setDiag(if (modelingOn) "LAMP ON" else "LAMP OFF", CyberUi.AMBER)
        }
        pwrRow.addView(makeMonoBtn("-") { adjustActiveGroupPower(-10) })
        pwrRow.addView(tvPower, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
            marginEnd = dp(4)
        })
        pwrRow.addView(makeMonoBtn("+") { adjustActiveGroupPower(10) })
        pwrRow.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
        pwrRow.addView(btnLightStudio)
        pwrRow.addView(btnLamp)
        extraPanel.addView(pwrRow)

        fullCard.addView(extraPanel)
        wrapper.addView(fullCard)
        panelView = wrapper
        wm.addView(wrapper, panelParams)

        refreshChips()
        refreshLampBtn()
        refreshOrientationBadge(Prefs.isLandscape(this))
    }

    private fun refreshOrientationBadge(landscape: Boolean) {
        tvOrientBadge.text = if (landscape) "H" else "V"
        tvCalibLabel.text = if (landscape) "横屏标定" else "竖屏标定"
    }

    private fun setMinimized(min: Boolean) {
        minimized = min
        fullCard.visibility = if (min) View.GONE else View.VISIBLE
        miniOrb.visibility = if (min) View.VISIBLE else View.GONE
    }

    private fun refreshChips() {
        tvAutoChip.text = if (autoMonitorOn) "AUTO" else "MAN"
        tvAutoChip.setTextColor(Color.parseColor(if (autoMonitorOn) CyberUi.GREEN else CyberUi.MUTED))
        tvAutoChip.background = CyberUi.box(this, if (autoMonitorOn) "#072617" else CyberUi.SURFACE_ALT, if (autoMonitorOn) CyberUi.GREEN else CyberUi.BORDER, 8)

        tvDoubleChip.text = if (doubleFlashOn) "2X" else "1X"
        tvDoubleChip.setTextColor(Color.parseColor(if (doubleFlashOn) CyberUi.AMBER else CyberUi.MUTED))
        tvDoubleChip.background = CyberUi.box(this, if (doubleFlashOn) "#2B1E05" else CyberUi.SURFACE_ALT, if (doubleFlashOn) CyberUi.AMBER else CyberUi.BORDER, 8)
    }

    private fun refreshLampBtn() {
        btnLamp.background = CyberUi.box(this, if (modelingOn) "#2B1E05" else CyberUi.SURFACE_ALT, if (modelingOn) CyberUi.AMBER else CyberUi.BORDER, 7)
        (btnLamp.getChildAt(0) as? ImageView)?.setColorFilter(Color.parseColor(if (modelingOn) CyberUi.AMBER else CyberUi.SUBTEXT))
    }

    private fun makeSvgMiniBtn(resId: Int, tintHex: String, marginEndDp: Int = 4, onClick: () -> Unit): LinearLayout =
        LinearLayout(this).apply {
            gravity = Gravity.CENTER
            background = CyberUi.box(this@FloatingTriggerService, CyberUi.SURFACE_ALT, CyberUi.BORDER, 7)
            layoutParams = LinearLayout.LayoutParams(dp(26), dp(26)).apply { marginEnd = dp(marginEndDp) }
            addView(CyberUi.icon(this@FloatingTriggerService, resId, 14, tintHex))
            setOnClickListener { onClick() }
        }

    private fun makeMonoBtn(label: String, marginEndDp: Int = 4, onClick: () -> Unit): TextView =
        TextView(this).apply {
            text = label
            textSize = 11f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.TEXT))
            gravity = Gravity.CENTER
            background = CyberUi.box(this@FloatingTriggerService, CyberUi.SURFACE_ALT, CyberUi.BORDER, 7)
            setPadding(dp(8), dp(4), dp(8), dp(4))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { marginEnd = dp(marginEndDp) }
            setOnClickListener { onClick() }
        }

    private fun adjustDelay(delta: Int) = setDelayAbsolute(delayMs + delta)

    private fun setDelayAbsolute(newMs: Int) {
        delayMs = newMs.coerceIn(0, 1000)
        Prefs.setDelayMs(this, delayMs)
        panelView?.post { tvDelay.text = "Δt ${delayMs}ms" }
    }

    private fun adjustActiveGroupPower(stepEvTenths: Int) {
        LightSynergyEngine.adjustGroupPowerStep(activeGroup, stepEvTenths, sendToTrigger = true)
        refreshActiveGroupReadout()
    }

    private fun refreshActiveGroupReadout() {
        if (::tvPower.isInitialized) {
            tvPower.text = formatActiveGroupText()
        }
    }

    private fun formatActiveGroupText(): String {
        val gs = LightSynergyEngine.getGroup(activeGroup)
        return "${gs.label} ${gs.powerText}"
    }

    private fun setDiag(msg: String, colorHex: String = CyberUi.CYAN) {
        panelView?.post {
            tvDiag.text = msg
            tvDiag.setTextColor(Color.parseColor(colorHex))
        }
    }

    private fun setOverlaysTouchable(touchable: Boolean) {
        fun applyFlag(v: View?, lp: WindowManager.LayoutParams?) {
            if (v == null || lp == null || !v.isAttachedToWindow) return
            val newFlags = if (touchable) {
                lp.flags and WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE.inv()
            } else {
                lp.flags or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
            }
            if (newFlags != lp.flags) {
                lp.flags = newFlags
                runCatching { wm.updateViewLayout(v, lp) }
            }
        }
        applyFlag(bigShutterView, if (::bigShutterParams.isInitialized) bigShutterParams else null)
        applyFlag(panelView, if (::panelParams.isInitialized) panelParams else null)
    }

    /**
     * 穿透式无障碍快门点击（修复 Issue #27）：
     * 注入点击前临时给悬浮快门球与悬浮面板加上 FLAG_NOT_TOUCHABLE，确保即使用户把悬浮球直接
     * 叠在系统相机快门正上方，无障碍手势也能 100% 穿透命中下层真实相机快门，绝不会误点自身导致
     * 递归自激连闪或 FIRED (NO MEDIA)。手势完成/取消或 450ms 超时兜底后自动恢复可触控。
     */
    private fun tapShutterPassthrough(
        acc: ShutterAccessibilityService,
        sx: Float,
        sy: Float,
        onCompleted: (() -> Unit)? = null,
        onCancelled: (() -> Unit)? = null
    ): Boolean {
        val restored = AtomicBoolean(false)
        val restore = {
            if (restored.compareAndSet(false, true)) {
                val host = panelView ?: bigShutterView
                if (host != null) {
                    host.post { setOverlaysTouchable(true) }
                } else {
                    setOverlaysTouchable(true)
                }
            }
        }
        setOverlaysTouchable(false)
        val dispatched = acc.tapShutter(
            sx,
            sy,
            onCompleted = {
                restore()
                onCompleted?.invoke()
            },
            onCancelled = {
                restore()
                onCancelled?.invoke()
            }
        )
        if (!dispatched) {
            restore()
        } else {
            scheduler.schedule({ restore() }, 450L, TimeUnit.MILLISECONDS)
        }
        return dispatched
    }

    private fun triggerSyncedShot() {
        if (sweeping.get()) {
            setDiag("SWEEPING...", CyberUi.AMBER)
            return
        }
        val now = android.os.SystemClock.elapsedRealtime()
        if (now - lastShotElapsedMs < 350L || !shotLock.compareAndSet(false, true)) {
            return
        }
        lastShotElapsedMs = now
        val releaseLock = { shotLock.set(false) }

        val acc = ShutterAccessibilityService.instance
        if (acc == null) {
            releaseLock()
            setDiag("NEED ACCESSIBILITY", CyberUi.RED)
            return
        }
        val land = Prefs.isLandscape(this)
        val (sx, sy) = Prefs.getShutterPos(this, land)
        val prevPhotoId = if (autoMonitorOn) (photoMonitor.queryLatestPhoto()?.id ?: -1L) else -1L
        val curDelay = delayMs.toLong()
        setDiag("${if (land) "H" else "V"}(${sx.toInt()},${sy.toInt()}) Δt=${curDelay}ms", CyberUi.AMBER)

        val dispatched = tapShutterPassthrough(
            acc,
            sx,
            sy,
            onCancelled = {
                releaseLock()
                setDiag("GESTURE CANCELLED", CyberUi.RED)
            }
        )
        if (!dispatched) {
            releaseLock()
            setDiag("TAP FAILED", CyberUi.RED)
            return
        }

        // 兜底释放防重入锁，避免用户短时间内重复误触或异常自激连闪
        scheduler.schedule({ releaseLock() }, (curDelay + 350L).coerceAtLeast(400L), TimeUnit.MILLISECONDS)

        scheduler.schedule({
            val ok = TriggerHub.fire(1)
            if (ok && doubleFlashOn) {
                scheduler.schedule({ TriggerHub.fire(1) }, 16L, TimeUnit.MILLISECONDS)
            }
            if (!ok) {
                setDiag("SHOT OK / NO TRIGGER", CyberUi.AMBER)
                return@schedule
            }
            if (!autoMonitorOn) {
                setDiag("FIRED Δt=${curDelay}ms", CyberUi.GREEN)
                return@schedule
            }
            setDiag("ANALYZING...", CyberUi.CYAN)
            worker.execute {
                val analysis = photoMonitor.waitForNewPhotoAndAnalyze(
                    previousId = prevPhotoId,
                    baseline = cachedBaseline,
                    timeoutMs = 2600L
                )
                if (analysis == null) {
                    setDiag("FIRED (NO MEDIA)", CyberUi.SUBTEXT)
                } else {
                    if (analysis.suggestedDeltaMs != 0) {
                        setDelayAbsolute(delayMs + analysis.suggestedDeltaMs)
                    }
                    val color = when (analysis.verdict) {
                        SyncAnalyzer.SyncVerdict.PERFECT -> CyberUi.GREEN
                        SyncAnalyzer.SyncVerdict.NO_FLASH -> CyberUi.RED
                        else -> CyberUi.AMBER
                    }
                    setDiag(analysis.summary, color)
                }
            }
        }, curDelay, TimeUnit.MILLISECONDS)
    }

    private fun toggleAutoSweep() {
        if (sweeping.get()) {
            sweeping.set(false)
            setDiag("SWEEP STOPPED", CyberUi.SUBTEXT)
            panelView?.post { tvSweepLabel.text = "SYNC" }
            return
        }
        val acc = ShutterAccessibilityService.instance
        if (acc == null) {
            setDiag("NEED ACCESSIBILITY", CyberUi.RED)
            return
        }
        if (!TriggerHub.connected) {
            setDiag("TRIGGER OFFLINE", CyberUi.RED)
            return
        }
        sweeping.set(true)
        panelView?.post { tvSweepLabel.text = "STOP" }
        val land = Prefs.isLandscape(this)
        val (sx, sy) = Prefs.getShutterPos(this, land)

        fun shootWithPulseOffsets(fireTimesMs: List<Int>): SyncAnalyzer.ZoneMetrics? {
            val prevId = photoMonitor.queryLatestPhoto()?.id ?: -1L
            val latch = CountDownLatch(1)
            var dispatched = false
            panelView?.post {
                dispatched = tapShutterPassthrough(acc, sx, sy)
                if (dispatched && fireTimesMs.isNotEmpty()) {
                    val lastIdx = fireTimesMs.lastIndex
                    fireTimesMs.forEachIndexed { idx, tMs ->
                        scheduler.schedule({
                            TriggerHub.fire(1)
                            if (idx == lastIdx) latch.countDown()
                        }, tMs.toLong().coerceAtLeast(0L), TimeUnit.MILLISECONDS)
                    }
                } else {
                    latch.countDown()
                }
            }
            latch.await(2000, TimeUnit.MILLISECONDS)
            if (!dispatched) return null
            return photoMonitor.waitForNewPhotoZones(prevId, timeoutMs = 2800L)
        }

        worker.execute {
            try {
                setDiag("[0/2] BASELINE...", CyberUi.CYAN)
                val baseZones = shootWithPulseOffsets(emptyList())
                if (baseZones == null) {
                    setDiag("NO PHOTO / CALIBRATE", CyberUi.RED)
                    return@execute
                }
                cachedBaseline = baseZones
                Thread.sleep(380)

                var hitStartMs: Int? = null
                var bestCoarseDelta = -999.0
                val starts = SyncAnalyzer.WIDE_PROBE_STARTS_MS
                for ((idx, startMs) in starts.withIndex()) {
                    if (!sweeping.get()) break
                    setDiag("[1/2] PROBE ${idx + 1}/${starts.size} ${startMs}ms", CyberUi.CYAN)
                    val pulses = SyncAnalyzer.WIDE_PROBE_OFFSETS_MS.map { startMs + it }
                    val zones = shootWithPulseOffsets(pulses)
                    if (zones != null) {
                        val a = SyncAnalyzer.analyzeWithBaseline(zones, baseZones)
                        if (a.deltaLuma > bestCoarseDelta) bestCoarseDelta = a.deltaLuma
                        if (a.verdict != SyncAnalyzer.SyncVerdict.NO_FLASH) {
                            hitStartMs = startMs
                            setDiag("HIT ${startMs}~${startMs + 40}ms Δ+${a.deltaLuma.toInt()}", CyberUi.GREEN)
                            Thread.sleep(450)
                            break
                        }
                    }
                    Thread.sleep(450)
                }

                if (hitStartMs == null) {
                    val msg = "NO FLASH 0~720ms (MAX Δ${bestCoarseDelta.toInt()})"
                    Prefs.setLastCalibSummary(this, msg)
                    setDiag(msg, CyberUi.RED)
                    return@execute
                }

                val fineSamples = mutableListOf<SyncAnalyzer.SweepSample>()
                val fineList = SyncAnalyzer.buildFineSweep(hitStartMs)
                for ((idx, tMs) in fineList.withIndex()) {
                    if (!sweeping.get()) break
                    setDiag("[2/2] FINE ${idx + 1}/${fineList.size} ${tMs}ms", CyberUi.CYAN)
                    val zones = shootWithPulseOffsets(listOf(tMs))
                    if (zones != null) {
                        val a = SyncAnalyzer.analyzeWithBaseline(zones, baseZones)
                        fineSamples.add(SyncAnalyzer.SweepSample(tMs, a))
                        if (a.verdict == SyncAnalyzer.SyncVerdict.PERFECT && fineSamples.count { it.analysis.verdict == SyncAnalyzer.SyncVerdict.PERFECT } >= 2) {
                            break
                        }
                    }
                    Thread.sleep(420)
                }

                val hasPerfectAlready = fineSamples.any { it.analysis.verdict == SyncAnalyzer.SyncVerdict.PERFECT }
                val lastSample = fineSamples.maxByOrNull { it.delayMs }
                if (sweeping.get() && !hasPerfectAlready && lastSample != null && lastSample.analysis.verdict == SyncAnalyzer.SyncVerdict.TOO_EARLY) {
                    val extList = SyncAnalyzer.buildExtendRightSweep(lastSample.delayMs)
                    for ((idx, tMs) in extList.withIndex()) {
                        if (!sweeping.get()) break
                        setDiag("[EXT] ${idx + 1}/${extList.size} ${tMs}ms", CyberUi.CYAN)
                        val zones = shootWithPulseOffsets(listOf(tMs))
                        if (zones != null) {
                            val a = SyncAnalyzer.analyzeWithBaseline(zones, baseZones)
                            fineSamples.add(SyncAnalyzer.SweepSample(tMs, a))
                            if (a.verdict == SyncAnalyzer.SyncVerdict.PERFECT) break
                        }
                        Thread.sleep(420)
                    }
                }

                val best = SyncAnalyzer.pickBestFromSweep(fineSamples)
                if (best != null && best.hitFlash) {
                    setDelayAbsolute(best.bestDelayMs)
                    val a = best.bestSample.analysis
                    val tag = if (best.hasPerfectFrame) "LOCKED" else "PUSHED"
                    val msg = "$tag Δt=${best.bestDelayMs}ms (Δ+${a.deltaLuma.toInt()} ${(a.uniformity * 100).toInt()}%)"
                    Prefs.setLastCalibSummary(this, msg)
                    setDiag(msg, if (best.hasPerfectFrame) CyberUi.GREEN else CyberUi.AMBER)
                } else {
                    val fallback = hitStartMs + 45
                    setDelayAbsolute(fallback)
                    val msg = "EST Δt=${fallback}ms"
                    Prefs.setLastCalibSummary(this, msg)
                    setDiag(msg, CyberUi.AMBER)
                }
            } finally {
                sweeping.set(false)
                panelView?.post { tvSweepLabel.text = "SYNC" }
            }
        }
    }

    private fun showCrosshairCalibrator() {
        if (crosshairView != null) {
            removeCrosshair()
            return
        }
        val land = Prefs.isLandscape(this)
        val (sx, sy) = Prefs.getShutterPos(this, land)
        val cp = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            overlayWindowType(),
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
                WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON,
            PixelFormat.TRANSLUCENT
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = (sx - dp(28)).toInt()
            y = (sy - dp(28)).toInt()
        }

        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
        }
        val target = FrameLayout(this).apply {
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(Color.parseColor("#55FF2A85"))
                setStroke(dp(2), Color.parseColor(CyberUi.MAGENTA))
            }
            layoutParams = LinearLayout.LayoutParams(dp(56), dp(56))
            addView(CyberUi.icon(this@FloatingTriggerService, R.drawable.ic_cyber_target, 28, CyberUi.TEXT).apply {
                layoutParams = FrameLayout.LayoutParams(dp(28), dp(28), Gravity.CENTER)
            })
        }
        val btnLock = TextView(this).apply {
            text = if (land) "LOCK H" else "LOCK V"
            textSize = 11f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.TEXT))
            background = CyberUi.box(this@FloatingTriggerService, CyberUi.MAGENTA, CyberUi.MAGENTA, 8)
            setPadding(dp(10), dp(4), dp(10), dp(4))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { topMargin = dp(4) }
            setOnClickListener {
                val curLand = Prefs.isLandscape(this@FloatingTriggerService)
                val loc = IntArray(2)
                target.getLocationOnScreen(loc)
                val cx = loc[0] + target.width / 2f
                val cy = loc[1] + target.height / 2f
                Prefs.setShutterPos(this@FloatingTriggerService, cx, cy, curLand)
                removeCrosshair()
                setDiag("LOCKED ${if (curLand) "H" else "V"}(${cx.toInt()},${cy.toInt()})", CyberUi.GREEN)
            }
        }
        box.addView(target)
        box.addView(btnLock)
        enableDrag(target, cp, box)
        crosshairView = box
        wm.addView(box, cp)
    }

    private fun removeCrosshair() {
        crosshairView?.let { runCatching { wm.removeView(it) } }
        crosshairView = null
    }

    private fun enableDrag(
        handle: View,
        params: WindowManager.LayoutParams,
        movedView: View,
        allowClick: Boolean = false
    ) {
        var initX = 0
        var initY = 0
        var touchX = 0f
        var touchY = 0f
        var moved = false
        handle.setOnTouchListener { v, ev ->
            when (ev.action) {
                MotionEvent.ACTION_DOWN -> {
                    initX = params.x
                    initY = params.y
                    touchX = ev.rawX
                    touchY = ev.rawY
                    moved = false
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = (ev.rawX - touchX).toInt()
                    val dy = (ev.rawY - touchY).toInt()
                    if (abs(dx) > 6 || abs(dy) > 6) moved = true
                    params.x = initX + dx
                    params.y = initY + dy
                    wm.updateViewLayout(movedView, params)
                    true
                }
                MotionEvent.ACTION_UP -> {
                    if (allowClick && !moved) v.performClick()
                    true
                }
                else -> false
            }
        }
    }
}
