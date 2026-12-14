package io.github.shengmojiaogexing.openflashtrigger

import android.annotation.SuppressLint
import android.app.Dialog
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.PointF
import android.graphics.Typeface
import android.view.GestureDetector
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import android.view.ViewGroup
import android.view.Window
import android.view.WindowManager
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView

/**
 * 全屏高清预览看图器：
 * - 双指捏合无级缩放（1x ~ 6x）+ 单指拖拽平移
 * - 双击快速切换 1x 适配 / 2.6x 局部放大
 * - 长按任意位置即时对比原图 (BEFORE)，松手切回生成图 (AFTER)
 */
object ZoomImageDialog {

    @SuppressLint("ClickableViewAccessibility")
    fun show(
        ctx: Context,
        sourceBitmap: Bitmap?,
        resultBitmap: Bitmap?,
        onSave: (() -> Unit)? = null
    ) {
        val displayBmp = resultBitmap ?: sourceBitmap ?: return
        val hasCompare = sourceBitmap != null && resultBitmap != null

        val dlg = Dialog(ctx, android.R.style.Theme_Black_NoTitleBar_Fullscreen)
        dlg.requestWindowFeature(Window.FEATURE_NO_TITLE)

        val root = FrameLayout(ctx).apply {
            setBackgroundColor(Color.parseColor("#05070B"))
            layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        }

        val matrix = Matrix()
        val savedMatrix = Matrix()
        var currentScale = 1f
        var minScale = 1f
        val maxScale = 6f
        val lastTouch = PointF()
        var dragging = false
        var showingBefore = false

        lateinit var tvBadge: TextView

        val imageView = object : ImageView(ctx) {
            private var initialized = false
            override fun onLayout(changed: Boolean, left: Int, top: Int, right: Int, bottom: Int) {
                super.onLayout(changed, left, top, right, bottom)
                if (!initialized && width > 0 && height > 0) {
                    initialized = true
                    fitToScreen(this, displayBmp, matrix) { s ->
                        minScale = s
                        currentScale = s
                    }
                    imageMatrix = matrix
                }
            }
        }.apply {
            scaleType = ImageView.ScaleType.MATRIX
            setImageBitmap(displayBmp)
            layoutParams = FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        }

        fun updateCompareVisual(before: Boolean) {
            showingBefore = before
            if (!hasCompare) return
            imageView.setImageBitmap(if (before) sourceBitmap else resultBitmap)
            tvBadge.text = if (before) "原图 BEFORE" else "生成图 AFTER · 长按对比"
            tvBadge.setTextColor(Color.parseColor(if (before) CyberUi.BG else CyberUi.CYAN))
            tvBadge.background = CyberUi.box(
                ctx,
                if (before) CyberUi.AMBER else "#CC0B0D12",
                if (before) CyberUi.AMBER else CyberUi.CYAN,
                99
            )
        }

        val scaleDetector = ScaleGestureDetector(ctx, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
            override fun onScale(detector: ScaleGestureDetector): Boolean {
                val factor = detector.scaleFactor
                val target = (currentScale * factor).coerceIn(minScale * 0.9f, maxScale * minScale)
                val applied = target / currentScale
                currentScale = target
                matrix.postScale(applied, applied, detector.focusX, detector.focusY)
                imageView.imageMatrix = matrix
                return true
            }
        })

        val gestureDetector = GestureDetector(ctx, object : GestureDetector.SimpleOnGestureListener() {
            override fun onDoubleTap(e: MotionEvent): Boolean {
                if (currentScale > minScale * 1.4f) {
                    fitToScreen(imageView, displayBmp, matrix) { s ->
                        minScale = s
                        currentScale = s
                    }
                } else {
                    val target = minScale * 2.6f
                    val applied = target / currentScale
                    currentScale = target
                    matrix.postScale(applied, applied, e.x, e.y)
                }
                imageView.imageMatrix = matrix
                return true
            }

            override fun onLongPress(e: MotionEvent) {
                if (hasCompare) {
                    imageView.performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
                    updateCompareVisual(true)
                }
            }
        })

        imageView.setOnTouchListener { _, ev ->
            scaleDetector.onTouchEvent(ev)
            gestureDetector.onTouchEvent(ev)
            when (ev.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    savedMatrix.set(matrix)
                    lastTouch.set(ev.x, ev.y)
                    dragging = true
                }
                MotionEvent.ACTION_MOVE -> {
                    if (dragging && !scaleDetector.isInProgress && !showingBefore && currentScale > minScale * 1.05f) {
                        val dx = ev.x - lastTouch.x
                        val dy = ev.y - lastTouch.y
                        matrix.set(savedMatrix)
                        matrix.postTranslate(dx, dy)
                        imageView.imageMatrix = matrix
                    }
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    dragging = false
                    if (showingBefore) updateCompareVisual(false)
                }
            }
            true
        }

        root.addView(imageView)

        // 顶部浮层工具栏
        val topBar = LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(CyberUi.dp(14), CyberUi.dp(16), CyberUi.dp(14), CyberUi.dp(10))
            layoutParams = FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.TOP)
        }
        tvBadge = TextView(ctx).apply {
            text = if (hasCompare) "生成图 AFTER · 长按对比" else "${displayBmp.width}×${displayBmp.height} · 双击/双指缩放"
            textSize = 11.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.CYAN))
            background = CyberUi.box(ctx, "#CC0B0D12", CyberUi.CYAN, 99)
            setPadding(CyberUi.dp(12), CyberUi.dp(6), CyberUi.dp(12), CyberUi.dp(6))
        }
        topBar.addView(tvBadge)
        topBar.addView(View(ctx), LinearLayout.LayoutParams(0, 1, 1f))
        if (onSave != null) {
            topBar.addView(TextView(ctx).apply {
                text = "保存"
                textSize = 12.5f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(Color.parseColor(CyberUi.GREEN))
                background = CyberUi.box(ctx, "#CC0B0D12", CyberUi.GREEN, 99)
                setPadding(CyberUi.dp(12), CyberUi.dp(6), CyberUi.dp(12), CyberUi.dp(6))
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT).apply {
                    marginEnd = CyberUi.dp(8)
                }
                setOnClickListener { onSave() }
            })
        }
        topBar.addView(TextView(ctx).apply {
            text = "关闭 ×"
            textSize = 12.5f
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(Color.parseColor(CyberUi.TEXT))
            background = CyberUi.box(ctx, "#CC141821", CyberUi.BORDER, 99)
            setPadding(CyberUi.dp(12), CyberUi.dp(6), CyberUi.dp(12), CyberUi.dp(6))
            setOnClickListener { dlg.dismiss() }
        })
        root.addView(topBar)

        // 底部轻提示
        root.addView(TextView(ctx).apply {
            text = if (hasCompare) "双击缩放 · 双指捏合放大 · 长按画面切换原图/生成图" else "双击缩放 · 双指捏合放大 · 拖拽平移"
            textSize = 11f
            gravity = Gravity.CENTER
            setTextColor(Color.parseColor("#B0CBD5E1"))
            background = CyberUi.box(ctx, "#990B0D12", "#33FFFFFF", 99)
            setPadding(CyberUi.dp(14), CyberUi.dp(6), CyberUi.dp(14), CyberUi.dp(6))
            layoutParams = FrameLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL).apply {
                bottomMargin = CyberUi.dp(22)
            }
        })

        dlg.setContentView(root)
        dlg.window?.apply {
            setLayout(WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT)
            setBackgroundDrawableResource(android.R.color.black)
        }
        dlg.show()
    }

    private fun fitToScreen(iv: ImageView, bmp: Bitmap, matrix: Matrix, onScale: (Float) -> Unit) {
        val vw = iv.width.toFloat().coerceAtLeast(1f)
        val vh = iv.height.toFloat().coerceAtLeast(1f)
        val bw = bmp.width.toFloat().coerceAtLeast(1f)
        val bh = bmp.height.toFloat().coerceAtLeast(1f)
        val scale = minOf(vw / bw, vh / bh)
        val dx = (vw - bw * scale) * 0.5f
        val dy = (vh - bh * scale) * 0.5f
        matrix.reset()
        matrix.postScale(scale, scale)
        matrix.postTranslate(dx, dy)
        onScale(scale)
    }
}
