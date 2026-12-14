package io.github.shengmojiaogexing.openflashtrigger

import android.Manifest
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat

/**
 * Aurora Studio 灯光协同中控台（零 Emoji · 全 Vector SVG · 零副标题）。
 * 3 个核心视图：
 *   0 = 分组协同 (引闪器 Group A-F 绑定与联动调参/爆闪)
 *   1 = 蓝牙灯具 (神牛 / 智云 / 斯丹德原生 BLE 扫描、连接与固定分组绑定)
 *   2 = 16步编程 (时间轴编排、预设与快门联动)
 */
class LightStudioActivity : AppCompatActivity() {

    private var activeTab = 0
    private var selectedGroup = 0
    private var isSeekingCct = false
    private var lastCctSendMs = 0L

    private lateinit var tvTriggerPill: TextView
    private lateinit var dotTrigger: View
    private lateinit var chipSynergy: LinearLayout
    private lateinit var tabGroup: LinearLayout
    private lateinit var tabLights: LinearLayout
    private lateinit var tabTimeline: LinearLayout
    private lateinit var contentHost: LinearLayout

    private var modelingOn = false

    private val triggerListener: (String, Boolean) -> Unit = { msg, ok ->
        runOnUiThread {
            val label = when {
                ok && msg.contains("X3 Pro", ignoreCase = true) ->
                    if (TriggerHub.mirrorActive) "X3PRO 2WAY" else "X3PRO BLE"
                ok && msg.contains("X3", ignoreCase = true) ->
                    if (TriggerHub.mirrorActive) "X3 2WAY" else "X3 USB"
                else -> "OFFLINE"
            }
            tvTriggerPill.text = label
            val c = if (ok) CyberUi.GREEN else CyberUi.MUTED
            tvTriggerPill.setTextColor(Color.parseColor(if (ok) CyberUi.GREEN else CyberUi.SUBTEXT))
            dotTrigger.background = CyberUi.box(this, c, c, 99, 0)
        }
    }

    private val stateListener: () -> Unit = {
        runOnUiThread {
            if (!isSeekingCct) renderActiveTab()
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        window.statusBarColor = Color.parseColor(CyberUi.BG)
        window.navigationBarColor = Color.parseColor(CyberUi.BG)
        LightSynergyEngine.init(applicationContext)
        selectedGroup = Prefs.getActiveGroup(this)

        buildShell()
        TriggerHub.addListener(triggerListener)
        LightSynergyEngine.addListener(stateListener)
        BleLightManager.addListener(stateListener)
        TriggerHub.autoDetectAndConnect(this)
        renderActiveTab()
    }

    override fun onDestroy() {
        BleLightManager.stopScan()
        TriggerHub.removeListener(triggerListener)
        LightSynergyEngine.removeListener(stateListener)
        BleLightManager.removeListener(stateListener)
        super.onDestroy()
    }

    private fun buildShell() {
        val outer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor(CyberUi.BG))
        }

        // ==================== 顶栏 ====================
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(CyberUi.dp(14), CyberUi.dp(14), CyberUi.dp(14), CyberUi.dp(10))
        }
        topBar.addView(CyberUi.iconBtn(this, R.drawable.ic_cyber_back, CyberUi.TEXT) { finish() })
        topBar.addView(TextView(this).apply {
            text = "AURORA LIGHT"
            textSize = 16.5f
            letterSpacing = 0.14f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.TEXT))
            setPadding(CyberUi.dp(12), 0, 0, 0)
        }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))

        chipSynergy = CyberUi.chip(
            this, "SYNC", R.drawable.ic_aurora_link,
            CyberUi.SURFACE, CyberUi.BORDER, CyberUi.CYAN, true
        ) {
            LightSynergyEngine.setSynergyEnabled(!LightSynergyEngine.synergyEnabled)
            refreshSynergyChip()
        }
        topBar.addView(chipSynergy, LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
            marginEnd = CyberUi.dp(6)
        })

        val trigPill = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = CyberUi.box(this@LightStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 99)
            setPadding(CyberUi.dp(10), CyberUi.dp(6), CyberUi.dp(10), CyberUi.dp(6))
            setOnClickListener { startActivity(Intent(this@LightStudioActivity, TriggerManageActivity::class.java)) }
        }
        dotTrigger = CyberUi.statusDot(this, CyberUi.MUTED, 7).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(6)
        }
        tvTriggerPill = TextView(this).apply {
            text = "OFFLINE"
            textSize = 11f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
        }
        trigPill.addView(dotTrigger)
        trigPill.addView(tvTriggerPill)
        topBar.addView(trigPill)
        outer.addView(topBar)

        // ==================== 三段 Tab 切换栏 ====================
        val tabBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            background = CyberUi.box(this@LightStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(4), CyberUi.dp(4), CyberUi.dp(4), CyberUi.dp(4))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                marginStart = CyberUi.dp(14)
                marginEnd = CyberUi.dp(14)
                bottomMargin = CyberUi.dp(10)
            }
        }
        tabGroup = makeTab("分组 A-F", R.drawable.ic_aurora_layers, 0)
        tabLights = makeTab("蓝牙灯具", R.drawable.ic_cyber_ble, 1)
        tabTimeline = makeTab("16步编程", R.drawable.ic_aurora_play, 2)
        tabBar.addView(tabGroup, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        tabBar.addView(tabLights, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        tabBar.addView(tabTimeline, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        outer.addView(tabBar)

        val scroll = ScrollView(this).apply { isFillViewport = true }
        contentHost = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(CyberUi.dp(14), CyberUi.dp(2), CyberUi.dp(14), CyberUi.dp(28))
        }
        scroll.addView(contentHost)
        outer.addView(scroll, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f))

        setContentView(outer)
        refreshSynergyChip()
        refreshTabs()
    }

    private fun makeTab(label: String, iconRes: Int, idx: Int): LinearLayout =
        CyberUi.chip(this, label, iconRes, CyberUi.SURFACE, CyberUi.SURFACE, CyberUi.SUBTEXT, false) {
            activeTab = idx
            refreshTabs()
            renderActiveTab()
        }.apply { gravity = Gravity.CENTER }

    private fun refreshTabs() {
        listOf(tabGroup, tabLights, tabTimeline).forEachIndexed { idx, tab ->
            val on = idx == activeTab
            tab.background = CyberUi.box(
                this,
                if (on) CyberUi.SURFACE_ALT else CyberUi.SURFACE,
                if (on) CyberUi.ACCENT else CyberUi.SURFACE,
                9
            )
            (tab.getChildAt(0) as? android.widget.ImageView)?.setColorFilter(
                Color.parseColor(if (on) CyberUi.CYAN else CyberUi.SUBTEXT)
            )
            (tab.getChildAt(1) as? TextView)?.setTextColor(
                Color.parseColor(if (on) CyberUi.TEXT else CyberUi.SUBTEXT)
            )
        }
    }

    private fun refreshSynergyChip() {
        val on = LightSynergyEngine.synergyEnabled
        chipSynergy.background = CyberUi.box(
            this,
            if (on) "#132928" else CyberUi.SURFACE,
            if (on) CyberUi.ACCENT else CyberUi.BORDER,
            99
        )
        (chipSynergy.getChildAt(0) as? android.widget.ImageView)?.setColorFilter(
            Color.parseColor(if (on) CyberUi.CYAN else CyberUi.MUTED)
        )
        (chipSynergy.getChildAt(1) as? TextView)?.apply {
            text = if (on) "SYNC" else "SOLO"
            setTextColor(Color.parseColor(if (on) CyberUi.CYAN else CyberUi.MUTED))
        }
    }

    private fun renderActiveTab() {
        refreshSynergyChip()
        contentHost.removeAllViews()
        when (activeTab) {
            0 -> renderGroupSynergyTab()
            1 -> renderBleLightsTab()
            else -> renderTimelineTab()
        }
    }

    // =========================================================================
    // TAB 0: 引闪器分组协同 A-F
    // =========================================================================

    private fun renderGroupSynergyTab() {
        val groups = LightSynergyEngine.getGroups()
        val allLights = LightSynergyEngine.getBoundLights()

        // 快捷总控行：联合 TEST / 闪光待命 / 造型灯 / 实时反向读数
        val actionBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(10)
            }
        }
        val btnFire = CyberUi.neonButton(this, "TEST", R.drawable.ic_cyber_bolt) {
            TriggerHub.fire(1)
        }
        val btnArm = CyberUi.chip(this, "ARM", R.drawable.ic_cyber_target, CyberUi.SURFACE, CyberUi.BORDER, CyberUi.CYAN, true) {
            LightSynergyEngine.armAllFlashLights()
            Toast.makeText(this, "闪光组已待命", Toast.LENGTH_SHORT).show()
        }.apply { gravity = Gravity.CENTER }
        val btnLamp = CyberUi.chip(
            this, if (modelingOn) "LAMP ON" else "LAMP",
            R.drawable.ic_cyber_lamp,
            if (modelingOn) "#2A2112" else CyberUi.SURFACE,
            if (modelingOn) CyberUi.AMBER else CyberUi.BORDER,
            if (modelingOn) CyberUi.AMBER else CyberUi.SUBTEXT,
            true
        ) {
            modelingOn = !modelingOn
            TriggerHub.setModelingLamp(modelingOn)
            renderActiveTab()
        }.apply { gravity = Gravity.CENTER }

        actionBar.addView(btnFire, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.15f).apply { marginEnd = CyberUi.dp(6) })
        actionBar.addView(btnArm, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.9f).apply { marginEnd = CyberUi.dp(6) })
        actionBar.addView(btnLamp, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.0f))
        contentHost.addView(actionBar)

        // 双向镜像实时读数单行条
        val mirrorStrip = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = CyberUi.box(this@LightStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(12), CyberUi.dp(8), CyberUi.dp(12), CyberUi.dp(8))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(10)
            }
        }
        mirrorStrip.addView(CyberUi.statusDot(this, if (TriggerHub.mirrorActive) CyberUi.GREEN else CyberUi.MUTED, 7).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(8)
        })
        mirrorStrip.addView(TextView(this).apply {
            text = LightSynergyEngine.lastMirrorLog
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.CYAN))
        }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        mirrorStrip.addView(TextView(this).apply {
            text = "BLE ${BleLightManager.getConnectedCount()}/${allLights.size}"
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
        })
        contentHost.addView(mirrorStrip)

        // Group A-F 2x3 网格
        for (rowIdx in 0 until 2) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = CyberUi.dp(8)
                }
            }
            for (colIdx in 0 until 3) {
                val gi = rowIdx * 3 + colIdx
                val gs = groups[gi]
                val bound = allLights.filter { it.boundGroup == gi }
                val onlineCnt = bound.count { BleLightManager.getConnState(it.mac) == LightConnState.CONNECTED }
                val sel = gi == selectedGroup

                val card = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    background = CyberUi.box(
                        this@LightStudioActivity,
                        if (sel) "#15252B" else CyberUi.SURFACE,
                        if (sel) CyberUi.ACCENT else CyberUi.BORDER,
                        14
                    )
                    setPadding(CyberUi.dp(11), CyberUi.dp(10), CyberUi.dp(11), CyberUi.dp(10))
                    setOnClickListener {
                        selectedGroup = gi
                        Prefs.setActiveGroup(this@LightStudioActivity, gi)
                        renderActiveTab()
                    }
                }
                val head = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                }
                head.addView(TextView(this).apply {
                    text = gs.label
                    textSize = 16f
                    typeface = Typeface.DEFAULT_BOLD
                    setTextColor(Color.parseColor(if (sel) CyberUi.CYAN else CyberUi.TEXT))
                }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
                if (bound.isNotEmpty()) {
                    head.addView(CyberUi.statusDot(this, if (onlineCnt > 0) CyberUi.GREEN else CyberUi.AMBER, 6).apply {
                        (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(4)
                    })
                    head.addView(TextView(this).apply {
                        text = "${bound.size}"
                        textSize = 11f
                        typeface = Typeface.MONOSPACE
                        setTextColor(Color.parseColor(CyberUi.CYAN))
                    })
                }
                card.addView(head)

                card.addView(TextView(this).apply {
                    text = gs.powerText
                    textSize = 17f
                    typeface = Typeface.MONOSPACE
                    setTextColor(Color.parseColor(if (gs.powerRaw == 0xFF) CyberUi.MUTED else CyberUi.TEXT))
                    setPadding(0, CyberUi.dp(4), 0, CyberUi.dp(2))
                })
                card.addView(TextView(this).apply {
                    text = "${gs.dimPercent}% · ${gs.cctKelvin}K"
                    textSize = 10.5f
                    typeface = Typeface.MONOSPACE
                    setTextColor(Color.parseColor(CyberUi.SUBTEXT))
                })

                row.addView(card, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                    if (colIdx < 2) marginEnd = CyberUi.dp(8)
                })
            }
            contentHost.addView(row)
        }

        // ==================== 当前选中组精调玻璃卡 ====================
        val cur = groups[selectedGroup]
        val boundInCur = allLights.filter { it.boundGroup == selectedGroup }

        val detailCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@LightStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 16)
            setPadding(CyberUi.dp(14), CyberUi.dp(14), CyberUi.dp(14), CyberUi.dp(14))
        }

        val dHead = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, CyberUi.dp(10))
        }
        dHead.addView(TextView(this).apply {
            text = "GROUP ${cur.label}"
            textSize = 14f
            letterSpacing = 0.12f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.CYAN))
        }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        dHead.addView(TextView(this).apply {
            text = "${cur.powerText} (${cur.dimPercent}%)"
            textSize = 14f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.TEXT))
        })
        detailCard.addView(dHead)

        // 功率步进排：-1.0 / -0.3 / +0.3 / +1.0 / OFF
        val pwrRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(12)
            }
        }
        listOf(
            Pair("-1.0", -10),
            Pair("-0.3", -3),
            Pair("+0.3", 3),
            Pair("+1.0", 10)
        ).forEach { (lbl, step) ->
            val btn = CyberUi.chip(this, lbl, null, CyberUi.SURFACE_INPUT, CyberUi.BORDER, CyberUi.TEXT, true) {
                LightSynergyEngine.adjustGroupPowerStep(selectedGroup, step)
            }.apply { gravity = Gravity.CENTER }
            pwrRow.addView(btn, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginEnd = CyberUi.dp(6)
            })
        }
        val btnOff = CyberUi.chip(
            this, if (cur.powerRaw == 0xFF) "ON" else "OFF", null,
            if (cur.powerRaw == 0xFF) "#132928" else "#2A151B",
            if (cur.powerRaw == 0xFF) CyberUi.ACCENT else CyberUi.RED,
            if (cur.powerRaw == 0xFF) CyberUi.CYAN else CyberUi.RED,
            true
        ) {
            val next = if (cur.powerRaw == 0xFF) 0x1E else 0xFF
            LightSynergyEngine.setGroupPowerRaw(selectedGroup, next)
        }.apply { gravity = Gravity.CENTER }
        pwrRow.addView(btnOff, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.9f))
        detailCard.addView(pwrRow)

        // 色温调节行（2500K - 9900K）
        val cctHead = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        cctHead.addView(TextView(this).apply {
            text = "CCT"
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
        }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        val tvCctReadout = TextView(this).apply {
            text = "${cur.cctKelvin}K"
            textSize = 12.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.CYAN))
        }
        cctHead.addView(tvCctReadout)
        detailCard.addView(cctHead)

        val sbCct = SeekBar(this).apply {
            max = 74 // 2500..9900 (步进 100K)
            progress = ((cur.cctKelvin - 2500) / 100).coerceIn(0, 74)
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(seekBar: SeekBar?, p: Int, fromUser: Boolean) {
                    val k = 2500 + p * 100
                    tvCctReadout.text = "${k}K"
                    if (fromUser) {
                        val now = System.currentTimeMillis()
                        if (now - lastCctSendMs >= 55L) {
                            lastCctSendMs = now
                            LightSynergyEngine.setGroupCct(selectedGroup, k, sendToTrigger = true, notifyUi = false)
                        }
                    }
                }
                override fun onStartTrackingTouch(seekBar: SeekBar?) {
                    isSeekingCct = true
                }
                override fun onStopTrackingTouch(seekBar: SeekBar?) {
                    isSeekingCct = false
                    val k = 2500 + (seekBar?.progress ?: 31) * 100
                    LightSynergyEngine.setGroupCct(selectedGroup, k, sendToTrigger = true, notifyUi = true)
                }
            })
        }
        detailCard.addView(sbCct, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
            topMargin = CyberUi.dp(4)
            bottomMargin = CyberUi.dp(8)
        })

        // 快捷色温胶囊
        val cctPresets = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(12)
            }
        }
        listOf(2700, 3200, 4500, 5600, 6500).forEachIndexed { idx, k ->
            val on = cur.cctKelvin == k
            val c = CyberUi.chip(
                this, "${k}K", null,
                if (on) "#132928" else CyberUi.SURFACE_INPUT,
                if (on) CyberUi.ACCENT else CyberUi.BORDER,
                if (on) CyberUi.CYAN else CyberUi.SUBTEXT,
                true
            ) {
                LightSynergyEngine.setGroupCct(selectedGroup, k)
            }.apply { gravity = Gravity.CENTER }
            cctPresets.addView(c, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                if (idx < 4) marginEnd = CyberUi.dp(5)
            })
        }
        detailCard.addView(cctPresets)

        // HSI 快捷色相条（驱动组内全彩常亮灯）
        val hsiRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(12)
            }
        }
        hsiRow.addView(TextView(this).apply {
            text = "HSI"
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            setPadding(0, 0, CyberUi.dp(8), 0)
        })
        listOf(
            Pair("R", 0), Pair("Y", 48), Pair("G", 120),
            Pair("C", 185), Pair("B", 230), Pair("M", 300)
        ).forEachIndexed { idx, (lbl, hue) ->
            val c = CyberUi.chip(this, lbl, null, CyberUi.SURFACE_INPUT, CyberUi.BORDER, CyberUi.MAGENTA, true) {
                LightSynergyEngine.setGroupModeAndHsi(selectedGroup, LightWorkMode.HSI, hue = hue, sat = 100)
            }.apply { gravity = Gravity.CENTER }
            hsiRow.addView(c, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                if (idx < 5) marginEnd = CyberUi.dp(5)
            })
        }
        detailCard.addView(hsiRow)

        // 本组已固定绑定的蓝牙常亮灯
        val bHead = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, CyberUi.dp(2), 0, CyberUi.dp(8))
        }
        bHead.addView(TextView(this).apply {
            text = "BOUND LIGHTS (${boundInCur.size})"
            textSize = 11f
            letterSpacing = 0.1f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
        }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        bHead.addView(CyberUi.chip(this, "绑定灯具", R.drawable.ic_aurora_plus, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.CYAN, false) {
            activeTab = 1
            refreshTabs()
            renderActiveTab()
        })
        detailCard.addView(bHead)

        if (boundInCur.isEmpty()) {
            detailCard.addView(TextView(this).apply {
                text = "NO BOUND BLE LIGHT"
                textSize = 11.5f
                typeface = Typeface.MONOSPACE
                gravity = Gravity.CENTER
                setTextColor(Color.parseColor(CyberUi.MUTED))
                background = CyberUi.box(this@LightStudioActivity, CyberUi.SURFACE_INPUT, CyberUi.BORDER, 10)
                setPadding(CyberUi.dp(12), CyberUi.dp(14), CyberUi.dp(12), CyberUi.dp(14))
            })
        } else {
            boundInCur.forEach { light ->
                detailCard.addView(buildCompactBoundLightRow(light))
            }
        }
        contentHost.addView(detailCard)
    }

    private fun buildCompactBoundLightRow(light: BoundLight): View {
        val state = BleLightManager.getConnState(light.mac)
        val dotColor = when (state) {
            LightConnState.CONNECTED -> CyberUi.GREEN
            LightConnState.CONNECTING -> CyberUi.AMBER
            LightConnState.DISCONNECTED -> CyberUi.MUTED
        }
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = CyberUi.box(this@LightStudioActivity, CyberUi.SURFACE_INPUT, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(10), CyberUi.dp(9), CyberUi.dp(10), CyberUi.dp(9))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(6)
            }
        }
        row.addView(CyberUi.statusDot(this, dotColor, 7).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(8)
        })
        val info = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        info.addView(TextView(this).apply {
            text = light.name
            textSize = 12.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
        })
        info.addView(TextView(this).apply {
            text = "${light.brand.code} · ${light.policy.label} · ${light.flashPulseMs}ms"
            textSize = 10.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
        })
        row.addView(info, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))

        // 循环切换策略：常亮 -> 闪光 -> 协同
        row.addView(CyberUi.chip(this, light.policy.label, null, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.CYAN, false) {
            val next = when (light.policy) {
                SyncPolicy.FOLLOW -> SyncPolicy.FLASH
                SyncPolicy.FLASH -> SyncPolicy.BOTH
                SyncPolicy.BOTH -> SyncPolicy.FOLLOW
            }
            LightSynergyEngine.updateLightPolicy(light.mac, next)
        }.apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                marginEnd = CyberUi.dp(6)
            }
        })
        row.addView(CyberUi.iconBtn(this, R.drawable.ic_cyber_bolt, CyberUi.CYAN, sizeDp = 32, iconDp = 15) {
            BleLightManager.triggerFlashPulse(light)
        })
        return row
    }

    // =========================================================================
    // TAB 1: 三品牌蓝牙常亮灯扫描与固定分组绑定
    // =========================================================================

    private fun renderBleLightsTab() {
        val scanning = BleLightManager.isScanning()
        val scanBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(12)
            }
        }
        val btnScan = CyberUi.neonButton(
            this,
            if (scanning) "停止扫描" else "扫描常亮灯",
            R.drawable.ic_cyber_radar
        ) {
            if (scanning) {
                BleLightManager.stopScan()
            } else if (ensureBlePermissions()) {
                if (!BleLightManager.startScan(this)) {
                    Toast.makeText(this, "请先开启手机蓝牙", Toast.LENGTH_SHORT).show()
                }
            }
        }
        scanBar.addView(btnScan, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.3f).apply { marginEnd = CyberUi.dp(6) })
        val btnReconn = CyberUi.chip(this, "重连", R.drawable.ic_aurora_link, CyberUi.SURFACE, CyberUi.BORDER, CyberUi.CYAN, false) {
            if (ensureBlePermissions()) {
                LightSynergyEngine.getBoundLights().forEach { l ->
                    BleLightManager.connect(this, l.mac, l.name, l.brand, l.isLcp)
                }
            }
        }.apply { gravity = Gravity.CENTER }
        val btnManual = CyberUi.chip(this, "手动", R.drawable.ic_aurora_plus, CyberUi.SURFACE, CyberUi.BORDER, CyberUi.TEXT, false) {
            showManualAddLightDialog()
        }.apply { gravity = Gravity.CENTER }
        scanBar.addView(btnReconn, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.75f).apply { marginEnd = CyberUi.dp(6) })
        scanBar.addView(btnManual, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.75f))
        contentHost.addView(scanBar)

        // 已保存/绑定的常亮灯列表
        val saved = LightSynergyEngine.getBoundLights()
        contentHost.addView(sectionHeader("MY LIGHTS", "${BleLightManager.getConnectedCount()}/${saved.size}"))
        if (saved.isEmpty()) {
            contentHost.addView(emptyGlassBox("NONE"))
        } else {
            saved.forEach { light -> contentHost.addView(buildSavedLightCard(light)) }
        }

        // 附近扫描到的常亮灯
        val savedMacs = saved.map { it.mac.uppercase() }.toSet()
        val nearby = BleLightManager.getScannedLights().filter { it.mac.uppercase() !in savedMacs }
        contentHost.addView(sectionHeader("NEARBY BLE", if (scanning) "SCANNING" else "${nearby.size}"))
        if (nearby.isEmpty()) {
            contentHost.addView(emptyGlassBox(if (scanning) "SCANNING GODOX / ZHIYUN / SIDANDE / AMARAN..." else "EMPTY"))
        } else {
            nearby.forEach { dev -> contentHost.addView(buildScannedLightCard(dev)) }
        }
    }

    private fun buildSavedLightCard(light: BoundLight): View {
        val connState = BleLightManager.getConnState(light.mac)
        val dotHex = when (connState) {
            LightConnState.CONNECTED -> CyberUi.GREEN
            LightConnState.CONNECTING -> CyberUi.AMBER
            LightConnState.DISCONNECTED -> CyberUi.MUTED
        }
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = CyberUi.box(this@LightStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 14)
            setPadding(CyberUi.dp(12), CyberUi.dp(12), CyberUi.dp(12), CyberUi.dp(12))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(10)
            }
        }

        // 行 1：灯名 + 品牌 + 连接/断开 + Mesh配置 + 删除
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(0, 0, 0, CyberUi.dp(10))
        }
        top.addView(CyberUi.statusDot(this, dotHex, 8).apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(8)
        })
        val titleCol = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        titleCol.addView(TextView(this).apply {
            text = light.name
            textSize = 14f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
        })
        titleCol.addView(TextView(this).apply {
            text = "${light.brand.label} · ${light.mac}"
            textSize = 10.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
        })
        top.addView(titleCol, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))

        top.addView(CyberUi.chip(
            this,
            if (connState == LightConnState.CONNECTED) "断开" else "连接",
            null,
            if (connState == LightConnState.CONNECTED) "#132928" else CyberUi.SURFACE_ALT,
            if (connState == LightConnState.CONNECTED) CyberUi.ACCENT else CyberUi.BORDER,
            if (connState == LightConnState.CONNECTED) CyberUi.CYAN else CyberUi.TEXT,
            false
        ) {
            if (connState == LightConnState.CONNECTED) {
                BleLightManager.disconnect(light.mac)
            } else if (ensureBlePermissions()) {
                BleLightManager.connect(this, light.mac, light.name, light.brand, light.isLcp)
            }
        }.apply {
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                marginEnd = CyberUi.dp(6)
            }
        })
        top.addView(CyberUi.iconBtn(this, R.drawable.ic_cyber_settings, CyberUi.SUBTEXT, sizeDp = 32, iconDp = 15) {
            showLightConfigDialog(light)
        }.apply {
            (layoutParams as LinearLayout.LayoutParams).marginEnd = CyberUi.dp(6)
        })
        top.addView(CyberUi.iconBtn(this, R.drawable.ic_aurora_trash, CyberUi.RED, sizeDp = 32, iconDp = 15) {
            LightSynergyEngine.removeLight(light.mac)
        })
        card.addView(top)

        // 行 2：固定绑定到引闪器组别 A / B / C / D / E / F / —
        val grpRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(8)
            }
        }
        val groupChoices = listOf(0 to "A", 1 to "B", 2 to "C", 3 to "D", 4 to "E", 5 to "F", -1 to "-")
        groupChoices.forEachIndexed { idx, (gi, lbl) ->
            val on = light.boundGroup == gi
            val c = CyberUi.chip(
                this, lbl, null,
                if (on) "#132928" else CyberUi.SURFACE_INPUT,
                if (on) CyberUi.ACCENT else CyberUi.BORDER,
                if (on) CyberUi.CYAN else CyberUi.SUBTEXT,
                true
            ) {
                LightSynergyEngine.bindLightToGroup(light.mac, gi)
            }.apply { gravity = Gravity.CENTER }
            grpRow.addView(c, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                if (idx < groupChoices.lastIndex) marginEnd = CyberUi.dp(4)
            })
        }
        card.addView(grpRow)

        // 行 3：协同模式（常亮 / 闪光 / 协同）+ 试闪
        val polRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        SyncPolicy.values().forEach { pol ->
            val on = light.policy == pol
            val c = CyberUi.chip(
                this, pol.label, null,
                if (on) "#18292F" else CyberUi.SURFACE_INPUT,
                if (on) CyberUi.CYAN else CyberUi.BORDER,
                if (on) CyberUi.CYAN else CyberUi.SUBTEXT,
                false
            ) {
                LightSynergyEngine.updateLightPolicy(light.mac, pol)
            }.apply { gravity = Gravity.CENTER }
            polRow.addView(c, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                marginEnd = CyberUi.dp(6)
            })
        }
        polRow.addView(CyberUi.chip(this, "闪", R.drawable.ic_cyber_bolt, CyberUi.SURFACE_ALT, CyberUi.BORDER, CyberUi.CYAN, false) {
            BleLightManager.triggerFlashPulse(light)
        })
        card.addView(polRow)

        return card
    }

    private fun buildScannedLightCard(dev: ScannedLight): View {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = CyberUi.box(this@LightStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(12), CyberUi.dp(10), CyberUi.dp(12), CyberUi.dp(10))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(8)
            }
        }
        val info = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        info.addView(TextView(this).apply {
            text = dev.name
            textSize = 13.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
        })
        info.addView(TextView(this).apply {
            text = "${dev.brand.label} · ${dev.rssi}dBm · ${dev.mac}"
            textSize = 10.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(CyberUi.SUBTEXT))
        })
        row.addView(info, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        row.addView(CyberUi.chip(this, "绑定 ${('A' + selectedGroup)}", R.drawable.ic_aurora_plus, "#132928", CyberUi.ACCENT, CyberUi.CYAN, false) {
            val light = BoundLight(
                mac = dev.mac,
                name = dev.name,
                brand = dev.brand,
                boundGroup = selectedGroup,
                policy = SyncPolicy.BOTH,
                meshDstAddr = if (dev.brand == LightBrand.AMARAN_MESH) BleLightProtocols.AmaranMesh.GROUP_ALL else 0x0002,
                meshIvIndex = if (dev.brand == LightBrand.AMARAN_MESH) 0 else BleLightProtocols.GodoxMesh.TELINK_DEFAULT_IV_INDEX,
                meshNetKeyHex = if (dev.brand == LightBrand.AMARAN_MESH) BleLightProtocols.bytesToHex(BleLightProtocols.AmaranMesh.DEMO_NET_KEY) else "a1d7364cd842ad18c17c74656c696e6b",
                meshAppKeyHex = if (dev.brand == LightBrand.AMARAN_MESH) BleLightProtocols.bytesToHex(BleLightProtocols.AmaranMesh.DEMO_APP_KEY) else "a2964771734fbd76e3b474656c696e6b",
                isLcp = dev.isLcp
            )
            LightSynergyEngine.upsertLight(light)
            if (ensureBlePermissions()) {
                BleLightManager.connect(this, dev.mac, dev.name, dev.brand, dev.isLcp)
            }
        })
        return row
    }

    // =========================================================================
    // TAB 2: 16 步灯光编程时间轴
    // =========================================================================

    private fun renderTimelineTab() {
        val steps = LightSynergyEngine.getTimelineSteps()
        val playing = LightSynergyEngine.timelinePlaying

        // 顶部播放控制
        val ctrlRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(10)
            }
        }
        val btnPlay = CyberUi.neonButton(
            this,
            if (playing) "停止" else "运行",
            if (playing) R.drawable.ic_aurora_stop else R.drawable.ic_aurora_play
        ) {
            if (playing) LightSynergyEngine.stopTimeline() else LightSynergyEngine.startTimeline()
        }
        val btnLoop = CyberUi.chip(
            this, if (LightSynergyEngine.timelineLoop) "LOOP" else "1X", null,
            if (LightSynergyEngine.timelineLoop) "#132928" else CyberUi.SURFACE,
            if (LightSynergyEngine.timelineLoop) CyberUi.ACCENT else CyberUi.BORDER,
            if (LightSynergyEngine.timelineLoop) CyberUi.CYAN else CyberUi.SUBTEXT,
            true
        ) {
            LightSynergyEngine.timelineLoop = !LightSynergyEngine.timelineLoop
            renderActiveTab()
        }.apply { gravity = Gravity.CENTER }
        val btnAdd = CyberUi.chip(this, "新增", R.drawable.ic_aurora_plus, CyberUi.SURFACE, CyberUi.BORDER, CyberUi.TEXT, false) {
            if (steps.size >= LightSynergyEngine.MAX_TIMELINE_STEPS) {
                Toast.makeText(this, "最多 16 步", Toast.LENGTH_SHORT).show()
            } else {
                LightSynergyEngine.addTimelineStep(TimelineStep(selectedGroup, LightWorkMode.CCT, 80, 5600, durationMs = 1200))
            }
        }.apply { gravity = Gravity.CENTER }

        ctrlRow.addView(btnPlay, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1.2f).apply { marginEnd = CyberUi.dp(6) })
        ctrlRow.addView(btnLoop, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.8f).apply { marginEnd = CyberUi.dp(6) })
        ctrlRow.addView(btnAdd, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 0.9f))
        contentHost.addView(ctrlRow)

        // 4 套内置场景预设
        val preRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(12)
            }
        }
        listOf("暖冷", "霓虹", "爆闪", "日出").forEachIndexed { idx, lbl ->
            val c = CyberUi.chip(this, lbl, null, CyberUi.SURFACE, CyberUi.BORDER, CyberUi.SUBTEXT, false) {
                LightSynergyEngine.loadPreset(idx)
            }.apply { gravity = Gravity.CENTER }
            preRow.addView(c, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f).apply {
                if (idx < 3) marginEnd = CyberUi.dp(6)
            })
        }
        contentHost.addView(preRow)

        contentHost.addView(sectionHeader("TIMELINE", "${steps.size}/${LightSynergyEngine.MAX_TIMELINE_STEPS}"))
        steps.forEachIndexed { idx, step ->
            val active = playing && LightSynergyEngine.timelineActiveStep == idx
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = CyberUi.box(
                    this@LightStudioActivity,
                    if (active) "#152B2B" else CyberUi.SURFACE,
                    if (active) CyberUi.CYAN else CyberUi.BORDER,
                    12
                )
                setPadding(CyberUi.dp(12), CyberUi.dp(10), CyberUi.dp(10), CyberUi.dp(10))
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    bottomMargin = CyberUi.dp(8)
                }
                setOnClickListener { showEditStepDialog(idx, step) }
            }
            card.addView(TextView(this).apply {
                text = String.format("%02d", idx + 1)
                textSize = 14f
                typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(if (active) CyberUi.CYAN else CyberUi.SUBTEXT))
                setPadding(0, 0, CyberUi.dp(10), 0)
            })
            val mid = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            val gLbl = if (step.targetGroup < 0) "ALL" else "GRP ${('A' + step.targetGroup)}"
            val paramStr = when (step.mode) {
                LightWorkMode.CCT -> "CCT ${step.cctKelvin}K · ${step.dim}%"
                LightWorkMode.HSI -> "HSI ${step.hue}° S${step.sat} · ${step.dim}%"
                LightWorkMode.FX -> "FX ${step.fxGrp}-${step.fxSub} · ${step.dim}%"
            }
            mid.addView(TextView(this).apply {
                text = "$gLbl · $paramStr"
                textSize = 13f
                typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(CyberUi.TEXT))
            })
            mid.addView(TextView(this).apply {
                text = if (step.waitTrigger) "WAIT SHUTTER" else "${step.durationMs} ms"
                textSize = 11f
                typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(if (step.waitTrigger) CyberUi.MAGENTA else CyberUi.SUBTEXT))
            })
            card.addView(mid, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            card.addView(CyberUi.iconBtn(this, R.drawable.ic_aurora_trash, CyberUi.RED, sizeDp = 30, iconDp = 14) {
                LightSynergyEngine.removeTimelineStep(idx)
            })
            contentHost.addView(card)
        }
    }

    // =========================================================================
    // 弹窗编辑器（深空主题高对比度：单灯配置 / 手动添加 / 编程步骤）
    // =========================================================================

    private fun makeDarkDialogBox(): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setBackgroundColor(Color.parseColor(CyberUi.SURFACE))
        setPadding(CyberUi.dp(18), CyberUi.dp(14), CyberUi.dp(18), CyberUi.dp(10))
    }

    private fun makeDarkLabel(textStr: String): TextView = TextView(this).apply {
        text = textStr
        textSize = 11.5f
        typeface = Typeface.MONOSPACE
        setTextColor(Color.parseColor(CyberUi.SUBTEXT))
        setPadding(0, CyberUi.dp(8), 0, CyberUi.dp(4))
    }

    private fun makeDarkInput(value: String, hintStr: String = "", inputTypeFlag: Int = InputType.TYPE_CLASS_TEXT): EditText =
        EditText(this).apply {
            inputType = inputTypeFlag
            hint = hintStr
            setText(value)
            setTextColor(Color.parseColor(CyberUi.TEXT))
            setHintTextColor(Color.parseColor(CyberUi.MUTED))
            typeface = Typeface.MONOSPACE
            textSize = 13.5f
            background = CyberUi.box(this@LightStudioActivity, CyberUi.SURFACE_INPUT, CyberUi.BORDER, 10)
            setPadding(CyberUi.dp(12), CyberUi.dp(9), CyberUi.dp(12), CyberUi.dp(9))
        }

    private fun showManualAddLightDialog() {
        val box = makeDarkDialogBox()
        val etMac = makeDarkInput("", "AA:BB:CC:DD:EE:FF")
        val etName = makeDarkInput("Godox LED", "灯具名称")
        val etBrand = makeDarkInput("GODOX", "GODOX / ZHIYUN / SIDANDE / NOR / AMARAN")
        box.addView(makeDarkLabel("MAC"))
        box.addView(etMac)
        box.addView(makeDarkLabel("NAME"))
        box.addView(etName)
        box.addView(makeDarkLabel("BRAND (GODOX / ZHIYUN / SIDANDE / NOR / AMARAN)"))
        box.addView(etBrand)
        AlertDialog.Builder(this)
            .setTitle("手动绑定灯具")
            .setView(box)
            .setPositiveButton("绑定") { _, _ ->
                val mac = etMac.text.toString().trim().uppercase()
                if (mac.length < 11) {
                    Toast.makeText(this, "MAC 格式不正确", Toast.LENGTH_SHORT).show()
                    return@setPositiveButton
                }
                val b = when (etBrand.text.toString().trim().uppercase()) {
                    "ZHIYUN" -> LightBrand.ZHIYUN_ZYBL
                    "SIDANDE" -> LightBrand.SIDANDE_SIS
                    "NOR" -> LightBrand.SIDANDE_NOR
                    "AMARAN", "PANO", "PANO60C", "APUTURE" -> LightBrand.AMARAN_MESH
                    "INKEE", "GC60", "GC150", "GOLDCROW", "影器" -> LightBrand.INKEE_GC
                    else -> LightBrand.GODOX_MESH
                }
                val nm = etName.text.toString().trim().ifBlank { "${b.label}-${mac.takeLast(5)}" }
                LightSynergyEngine.upsertLight(
                    BoundLight(
                        mac = mac,
                        name = nm,
                        brand = b,
                        boundGroup = selectedGroup,
                        meshDstAddr = if (b == LightBrand.AMARAN_MESH) BleLightProtocols.AmaranMesh.GROUP_ALL else 0x0002,
                        meshIvIndex = if (b == LightBrand.AMARAN_MESH) 0 else BleLightProtocols.GodoxMesh.TELINK_DEFAULT_IV_INDEX,
                        meshNetKeyHex = if (b == LightBrand.AMARAN_MESH) BleLightProtocols.bytesToHex(BleLightProtocols.AmaranMesh.DEMO_NET_KEY) else "a1d7364cd842ad18c17c74656c696e6b",
                        meshAppKeyHex = if (b == LightBrand.AMARAN_MESH) BleLightProtocols.bytesToHex(BleLightProtocols.AmaranMesh.DEMO_APP_KEY) else "a2964771734fbd76e3b474656c696e6b"
                    )
                )
            }
            .setNegativeButton("取消", null)
            .show()
    }

    private fun showLightConfigDialog(light: BoundLight) {
        val box = makeDarkDialogBox()
        val etPulse = makeDarkInput(light.flashPulseMs.toString(), "30-400", InputType.TYPE_CLASS_NUMBER)
        val etBase = makeDarkInput(light.flashBaseDim.toString(), "0-100", InputType.TYPE_CLASS_NUMBER)
        val etDst = makeDarkInput(String.format("%04X", light.meshDstAddr), "0002 / C000 / C001")
        val etNet = makeDarkInput(light.meshNetKeyHex, "32 HEX")
        val etApp = makeDarkInput(light.meshAppKeyHex, "32 HEX")
        box.addView(makeDarkLabel("FLASH PULSE (ms)"))
        box.addView(etPulse)
        box.addView(makeDarkLabel("STANDBY DIM (%)"))
        box.addView(etBase)
        if (light.brand == LightBrand.GODOX_MESH || light.brand == LightBrand.AMARAN_MESH) {
            box.addView(makeDarkLabel("MESH DST (HEX)"))
            box.addView(etDst)
            box.addView(makeDarkLabel("MESH NETKEY (32 HEX)"))
            box.addView(etNet)
            box.addView(makeDarkLabel("MESH APPKEY (32 HEX)"))
            box.addView(etApp)
        }
        AlertDialog.Builder(this)
            .setTitle(light.name)
            .setView(box)
            .setPositiveButton("保存") { _, _ ->
                val pulse = etPulse.text.toString().toIntOrNull() ?: light.flashPulseMs
                val base = etBase.text.toString().toIntOrNull() ?: light.flashBaseDim
                val dst = etDst.text.toString().trim().toIntOrNull(16) ?: light.meshDstAddr
                LightSynergyEngine.updateLightParams(
                    mac = light.mac,
                    flashPulseMs = pulse,
                    flashBaseDim = base,
                    meshDstAddr = dst,
                    meshNetKeyHex = etNet.text.toString().trim(),
                    meshAppKeyHex = etApp.text.toString().trim()
                )
            }
            .setNegativeButton("取消", null)
            .show()
    }

    private fun showEditStepDialog(index: Int, step: TimelineStep) {
        val box = makeDarkDialogBox()
        val etGrp = makeDarkInput(if (step.targetGroup < 0) "ALL" else ('A' + step.targetGroup).toString(), "ALL / A-F")
        val etMode = makeDarkInput(step.mode.name, "CCT / HSI / FX")
        val etDim = makeDarkInput(step.dim.toString(), "0-100", InputType.TYPE_CLASS_NUMBER)
        val etCct = makeDarkInput(step.cctKelvin.toString(), "2500-9900", InputType.TYPE_CLASS_NUMBER)
        val etHue = makeDarkInput(step.hue.toString(), "0-360", InputType.TYPE_CLASS_NUMBER)
        val etDur = makeDarkInput(if (step.waitTrigger) "0" else step.durationMs.toString(), "0=快门触发", InputType.TYPE_CLASS_NUMBER)
        box.addView(makeDarkLabel("GROUP (ALL / A-F)")); box.addView(etGrp)
        box.addView(makeDarkLabel("MODE (CCT / HSI / FX)")); box.addView(etMode)
        box.addView(makeDarkLabel("DIM (0-100%)")); box.addView(etDim)
        box.addView(makeDarkLabel("CCT (2500-9900K)")); box.addView(etCct)
        box.addView(makeDarkLabel("HUE (0-360)")); box.addView(etHue)
        box.addView(makeDarkLabel("DURATION ms (0=WAIT SHUTTER)")); box.addView(etDur)

        AlertDialog.Builder(this)
            .setTitle("STEP ${String.format("%02d", index + 1)}")
            .setView(box)
            .setPositiveButton("保存") { _, _ ->
                val gRaw = etGrp.text.toString().trim().uppercase()
                val tg = if (gRaw.length == 1 && gRaw[0] in 'A'..'F') gRaw[0] - 'A' else -1
                val mode = runCatching { LightWorkMode.valueOf(etMode.text.toString().trim().uppercase()) }
                    .getOrDefault(step.mode)
                val dim = (etDim.text.toString().toIntOrNull() ?: step.dim).coerceIn(0, 100)
                val cct = (etCct.text.toString().toIntOrNull() ?: step.cctKelvin).coerceIn(2500, 9900)
                val hue = (etHue.text.toString().toIntOrNull() ?: step.hue).coerceIn(0, 360)
                val durInput = etDur.text.toString().toIntOrNull() ?: step.durationMs
                val waitTrig = durInput <= 0
                LightSynergyEngine.updateTimelineStep(
                    index,
                    step.copy(
                        targetGroup = tg,
                        mode = mode,
                        dim = dim,
                        cctKelvin = cct,
                        hue = hue,
                        durationMs = if (waitTrig) 1000 else durInput.coerceIn(100, 60_000),
                        waitTrigger = waitTrig
                    )
                )
            }
            .setNegativeButton("取消", null)
            .show()
    }

    private fun sectionHeader(title: String, meta: String): LinearLayout =
        LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(CyberUi.dp(2), CyberUi.dp(6), CyberUi.dp(2), CyberUi.dp(8))
            addView(TextView(this@LightStudioActivity).apply {
                text = title
                textSize = 11f
                letterSpacing = 0.14f
                typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(CyberUi.SUBTEXT))
            }, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
            addView(TextView(this@LightStudioActivity).apply {
                text = meta
                textSize = 11f
                typeface = Typeface.MONOSPACE
                setTextColor(Color.parseColor(CyberUi.CYAN))
            })
        }

    private fun emptyGlassBox(textLabel: String): TextView =
        TextView(this).apply {
            text = textLabel
            textSize = 11.5f
            typeface = Typeface.MONOSPACE
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor(CyberUi.MUTED))
            background = CyberUi.box(this@LightStudioActivity, CyberUi.SURFACE, CyberUi.BORDER, 12)
            setPadding(CyberUi.dp(12), CyberUi.dp(16), CyberUi.dp(12), CyberUi.dp(16))
            layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = CyberUi.dp(10)
            }
        }

    private fun ensureBlePermissions(): Boolean {
        val perms = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            arrayOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        } else arrayOf(Manifest.permission.ACCESS_FINE_LOCATION)
        val missing = perms.filter { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }
        if (missing.isNotEmpty()) {
            ActivityCompat.requestPermissions(this, missing.toTypedArray(), 3001)
            return false
        }
        return true
    }
}
