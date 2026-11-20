package com.oracxpred.android

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import android.os.Build
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.animation.DecelerateInterpolator
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin

/**
 * Accueil du thème Nexus : un prisme au premier plan forge le coupon, et les
 * matchs restent sur un horizon devant lui. Rien ne passe derrière le centre,
 * contrairement à l'orbite Oracle. Un glissement horizontal change le match
 * choisi ; l'anneau autour du prisme montre la part implicite du favori.
 */
internal class NexusStageView(context: Context, private val colors: OracleColors) : View(context), CouponStage {

    override var logoProvider: (String) -> Bitmap? = { null }
    override var onCoreTap: (() -> Unit)? = null
    override var onNodeTap: ((Int) -> Unit)? = null
    override var coreTitle = "FORGER"
        set(value) { field = value; invalidate() }
    override var coreSubtitle = "le coupon"
        set(value) { field = value; invalidate() }
    override var selectedIndex = -1
        set(value) {
            val next = value
            val changed = field != next
            field = next
            if (changed && !dragging) glideTo(next.toFloat())
            updateDescription()
            invalidate()
        }

    private var nodes: List<OracleNode> = emptyList()
    private val reducedMotion = oracleReducedMotion(context)
    private val density = resources.displayMetrics.density

    private var focus = 0f
    private var clock = 0f
    private var facet = 0f
    private var lastFrame = 0L
    private var looping = false
    private var glide: ValueAnimator? = null

    private var charging = false
    private var chargeStart = 0L
    private var chargeDone: (() -> Unit)? = null
    private var chargeFired = false

    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val stroke = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val corePaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create("sans-serif-condensed", Typeface.BOLD)
    }
    private val subPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create("sans-serif", Typeface.NORMAL)
    }
    private val bitmapPaint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
    private val hex = Path()
    private val ribbon = Path()
    private val oval = RectF()
    private val logoRect = RectF()
    private val visibleRect = Rect()

    private val nodeX = FloatArray(8)
    private val nodeY = FloatArray(8)
    private val nodeScale = FloatArray(8)
    private val nodeAlpha = FloatArray(8)

    private var unit = 1f
    private var cx = 0f
    private var prismY = 0f
    private var prismR = 1f
    private var horizonY = 0f

    private val touchSlop = ViewConfiguration.get(context).scaledTouchSlop
    private var downX = 0f
    private var downY = 0f
    private var downFocus = 0f
    private var dragging = false

    private val dustCount = 36
    private val dustA = FloatArray(dustCount)
    private val dustR = FloatArray(dustCount)
    private val dustS = FloatArray(dustCount)

    init {
        isClickable = true
        isFocusable = true
        val random = java.util.Random(11L)
        for (i in 0 until dustCount) {
            dustA[i] = random.nextFloat() * (2 * PI).toFloat()
            dustR[i] = 0.22f + random.nextFloat() * 0.55f
            dustS[i] = 0.4f + random.nextFloat() * 1.1f
        }
        updateDescription()
    }

    override fun setNodes(list: List<OracleNode>) {
        nodes = list.take(8)
        if (selectedIndex > nodes.lastIndex) selectedIndex = if (nodes.isEmpty()) -1 else 0
        if (selectedIndex >= 0 && abs(focus - selectedIndex) > nodes.size) focus = selectedIndex.toFloat()
        updateDescription()
        invalidate()
    }

    override fun redraw() = invalidate()

    override fun charge(onDone: () -> Unit) {
        if (charging) return
        charging = true
        chargeFired = false
        chargeDone = onDone
        chargeStart = System.nanoTime()
        performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
        if (reducedMotion) {
            invalidate()
            postDelayed({ fireCharge() }, 120L)
            return
        }
        startLoop()
    }

    private fun fireCharge() {
        if (chargeFired) return
        chargeFired = true
        performHapticFeedback(
            if (Build.VERSION.SDK_INT >= 30) HapticFeedbackConstants.CONFIRM else HapticFeedbackConstants.LONG_PRESS
        )
        val done = chargeDone
        chargeDone = null
        done?.invoke()
        if (reducedMotion) {
            charging = false
            invalidate()
        }
    }

    private fun updateDescription() {
        contentDescription = if (nodes.isEmpty())
            "Prisme Nexus. Touchez pour forger le coupon."
        else "Prisme Nexus, ${nodes.size} match${if (nodes.size > 1) "s" else ""} sur l'horizon. Glissez pour changer de match, touchez le prisme pour forger le coupon."
    }

    override fun performClick(): Boolean {
        super.performClick()
        onCoreTap?.invoke()
        return true
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val width = MeasureSpec.getSize(widthMeasureSpec).coerceAtLeast((240 * density).toInt())
        val height = min(width * 1.08f, 560 * density).toInt()
        setMeasuredDimension(width, resolveSize(height, heightMeasureSpec))
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        unit = min(w.toFloat(), h / 1.08f)
        cx = w / 2f
        prismY = h * 0.34f
        prismR = unit * 0.145f
        horizonY = h * 0.74f
        corePaint.shader = LinearGradient(
            cx - prismR, prismY - prismR, cx + prismR, prismY + prismR,
            colors.gradientStart, colors.gradientEnd, Shader.TileMode.CLAMP
        )
        textPaint.textSize = prismR * 0.30f
        subPaint.textSize = prismR * 0.20f
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        startLoop()
    }

    override fun onDetachedFromWindow() {
        looping = false
        glide?.cancel()
        super.onDetachedFromWindow()
    }

    override fun onWindowVisibilityChanged(visibility: Int) {
        super.onWindowVisibilityChanged(visibility)
        if (visibility == VISIBLE) startLoop() else looping = false
    }

    private fun startLoop() {
        if (reducedMotion) {
            invalidate()
            return
        }
        if (looping) return
        looping = true
        lastFrame = 0L
        postInvalidateOnAnimation()
    }

    private val resumeCheck = Runnable { if (isAttachedToWindow) startLoop() }

    private fun glideTo(target: Float) {
        if (nodes.isEmpty()) {
            focus = 0f
            return
        }
        val clamped = target.coerceIn(0f, nodes.lastIndex.toFloat())
        glide?.cancel()
        if (reducedMotion || !isAttachedToWindow) {
            focus = clamped
            invalidate()
            return
        }
        glide = ValueAnimator.ofFloat(focus, clamped).apply {
            duration = 280L
            interpolator = DecelerateInterpolator()
            addUpdateListener {
                focus = it.animatedValue as Float
                invalidate()
            }
            start()
        }
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        if (width == 0 || height == 0) return
        val now = System.nanoTime()
        val dt = if (lastFrame == 0L) 0f else ((now - lastFrame) / 1e9f).coerceIn(0f, 0.05f)
        lastFrame = now
        val chargeT = if (charging) (now - chargeStart) / 1e9f else 0f
        val chargeP = (chargeT / 1.05f).coerceIn(0f, 1f)
        val shockP = ((chargeT - 1.05f) / 0.36f).coerceIn(0f, 1f)
        if (!reducedMotion) {
            clock += dt
            facet += dt * (if (charging) 2.4f else 0.35f)
        }
        layoutNodes()
        drawWash(canvas)
        drawRibbons(canvas)
        drawDust(canvas, chargeP)
        drawHorizon(canvas)
        drawBeam(canvas, chargeP)
        val order = nodes.indices.sortedByDescending { abs(it - focus) }
        for (i in order) drawNode(canvas, i)
        drawPrism(canvas, chargeP)
        if (charging && chargeP >= 1f) {
            if (!chargeFired) post { fireCharge() }
            if (shockP > 0f) {
                stroke.shader = null
                stroke.color = withAlpha(colors.gradientStart, 1f - shockP)
                stroke.strokeWidth = (2.5f + 5f * (1f - shockP)) * density
                canvas.drawCircle(cx, prismY, prismR + unit * 0.46f * shockP, stroke)
            }
            if (shockP >= 1f) charging = false
        }
        if (looping) {
            if (!charging && glide?.isRunning != true && !getLocalVisibleRect(visibleRect)) {
                looping = false
                removeCallbacks(resumeCheck)
                postDelayed(resumeCheck, 300L)
            } else postInvalidateOnAnimation()
        }
    }

    private fun layoutNodes() {
        val spacing = 0.62f
        val reach = width * 0.46f
        for (i in nodes.indices) {
            val delta = i - focus
            val theta = delta * spacing
            nodeX[i] = cx + sin(theta) * reach
            nodeY[i] = horizonY + (1f - cos(theta)) * unit * 0.10f
            val dist = abs(delta).coerceAtMost(3f)
            nodeScale[i] = 1.18f - 0.16f * dist
            nodeAlpha[i] = (1f - dist / 3.4f).coerceIn(0.18f, 1f)
        }
    }

    private fun drawWash(canvas: Canvas) {
        fill.shader = RadialGradient(
            cx, prismY, unit * 0.72f,
            intArrayOf(withAlpha(colors.gradientEnd, 0.16f), withAlpha(colors.gradientStart, 0.05f), Color.TRANSPARENT),
            floatArrayOf(0f, 0.45f, 1f),
            Shader.TileMode.CLAMP
        )
        canvas.drawRect(0f, 0f, width.toFloat(), height.toFloat(), fill)
        fill.shader = null
    }

    private fun drawRibbons(canvas: Canvas) {
        stroke.strokeWidth = 1.4f * density
        ribbon(canvas, height * 0.10f, unit * 0.035f, clock * 0.7f, colors.gradientStart, 0.28f)
        ribbon(canvas, height * 0.18f, unit * 0.028f, -clock * 0.5f + 1.2f, colors.gradientEnd, 0.22f)
    }

    private fun ribbon(canvas: Canvas, y0: Float, amp: Float, phase: Float, color: Int, alpha: Float) {
        ribbon.reset()
        val steps = 28
        for (i in 0..steps) {
            val x = width * i / steps.toFloat()
            val y = y0 + amp * sin(phase + i * 0.42f)
            if (i == 0) ribbon.moveTo(x, y) else ribbon.lineTo(x, y)
        }
        stroke.shader = null
        stroke.color = withAlpha(color, alpha)
        canvas.drawPath(ribbon, stroke)
    }

    private fun drawDust(canvas: Canvas, chargeP: Float) {
        val pull = 1f - 0.72f * chargeP
        for (i in 0 until dustCount) {
            if (!reducedMotion) dustA[i] += 0.004f * dustS[i] * (1f + 3f * chargeP)
            val a = dustA[i]
            val rad = prismR * (1.35f + dustR[i] * 2.2f) * pull
            val x = cx + cos(a) * rad * 1.15f
            val y = prismY + sin(a) * rad * 0.62f
            val twinkle = if (reducedMotion) 0.7f else 0.45f + 0.55f * sin(clock * 1.8f + i)
            fill.color = withAlpha(if (i % 2 == 0) colors.gradientStart else colors.gradientEnd, 0.35f * twinkle + 0.25f * chargeP)
            canvas.drawCircle(x, y, (1.1f + dustS[i] * 0.6f) * density, fill)
        }
    }

    private fun drawHorizon(canvas: Canvas) {
        stroke.shader = LinearGradient(
            0f, horizonY, width.toFloat(), horizonY,
            intArrayOf(Color.TRANSPARENT, withAlpha(colors.gradientStart, 0.85f), withAlpha(colors.gradientEnd, 0.85f), Color.TRANSPARENT),
            floatArrayOf(0f, 0.18f, 0.82f, 1f),
            Shader.TileMode.CLAMP
        )
        stroke.strokeWidth = 1.2f * density
        ribbon.reset()
        ribbon.moveTo(0f, horizonY + unit * 0.12f)
        val steps = 32
        for (i in 0..steps) {
            val t = i / steps.toFloat()
            val x = width * t
            val theta = (t - 0.5f) * 2.2f
            val y = horizonY + (1f - cos(theta)) * unit * 0.10f
            ribbon.lineTo(x, y)
        }
        canvas.drawPath(ribbon, stroke)
        stroke.shader = null
    }

    private fun drawBeam(canvas: Canvas, chargeP: Float) {
        val i = selectedIndex
        if (i !in nodes.indices) return
        val alpha = if (chargeP > 0f) 0.25f + 0.6f * chargeP else 0.55f
        stroke.shader = LinearGradient(
            nodeX[i], nodeY[i], cx, prismY,
            withAlpha(colors.gradientEnd, alpha), withAlpha(colors.gradientStart, alpha * 0.15f),
            Shader.TileMode.CLAMP
        )
        stroke.strokeWidth = (1.6f + 2.2f * chargeP) * density
        canvas.drawLine(nodeX[i], nodeY[i] - 18f * density * nodeScale[i], cx, prismY + prismR * 0.85f, stroke)
        stroke.shader = null
    }

    private fun drawNode(canvas: Canvas, i: Int) {
        val node = nodes[i]
        val s = nodeScale[i]
        val alpha = nodeAlpha[i]
        if (alpha <= 0.05f) return
        val hw = unit * 0.145f * s
        val hh = unit * 0.052f * s
        val x = nodeX[i]
        val y = nodeY[i]
        val rect = RectF(x - hw, y - hh, x + hw, y + hh)
        fill.color = withAlpha(colors.panel, 0.94f * alpha)
        canvas.drawRoundRect(rect, hh, hh, fill)
        val selected = i == selectedIndex
        stroke.shader = null
        stroke.strokeWidth = (if (selected) 2.2f else 1f) * density
        stroke.color = withAlpha(if (selected) colors.gradientStart else colors.border, alpha)
        canvas.drawRoundRect(rect, hh, hh, stroke)
        val logoR = hh * 0.70f
        val first = rect.left + hh
        drawLogo(canvas, node.homeLogo, node.home, first, y, logoR, alpha)
        drawLogo(canvas, node.awayLogo, node.away, first + logoR * 1.5f, y, logoR, alpha)
        textPaint.textSize = unit * 0.034f * s
        textPaint.color = withAlpha(if (node.live) colors.live else colors.text, alpha)
        val textLeft = first + logoR * 2.6f
        canvas.drawText(node.caption, (textLeft + rect.right - hh * 0.4f) / 2f, y + textPaint.textSize * 0.35f, textPaint)
        if (selected) {
            subPaint.textSize = unit * 0.030f
            subPaint.color = withAlpha(colors.muted, alpha)
            val names = shorten(node.home) + "  ·  " + shorten(node.away)
            canvas.drawText(names, x, rect.top - 6f * density, subPaint)
        }
        if (node.live) {
            val pulse = if (reducedMotion) 1f else 0.5f + 0.5f * sin(clock * 5f)
            fill.color = withAlpha(colors.live, pulse * alpha)
            canvas.drawCircle(rect.right - hh * 0.32f, rect.top + hh * 0.32f, 2.8f * density * s, fill)
        }
    }

    private fun shorten(name: String): String {
        val clean = name.trim()
        return if (clean.length <= 14) clean else clean.take(13).trimEnd() + "…"
    }

    private fun drawLogo(canvas: Canvas, url: String, name: String, x: Float, y: Float, r: Float, alpha: Float) {
        fill.color = withAlpha(colors.soft, alpha)
        canvas.drawCircle(x, y, r, fill)
        val bitmap = if (url.isNotBlank()) logoProvider(url) else null
        if (bitmap != null && !bitmap.isRecycled && bitmap.width > 0 && bitmap.height > 0) {
            val inset = r * 0.76f
            val ratio = bitmap.width.toFloat() / bitmap.height
            val halfW = if (ratio >= 1f) inset else inset * ratio
            val halfH = if (ratio >= 1f) inset / ratio else inset
            logoRect.set(x - halfW, y - halfH, x + halfW, y + halfH)
            bitmapPaint.alpha = (alpha.coerceIn(0f, 1f) * 255).toInt()
            canvas.drawBitmap(bitmap, null, logoRect, bitmapPaint)
        } else {
            textPaint.textSize = r * 0.8f
            textPaint.color = withAlpha(colors.muted, alpha)
            canvas.drawText(initialsOf(name), x, y + textPaint.textSize * 0.35f, textPaint)
        }
    }

    private fun initialsOf(name: String): String {
        val words = name.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }
        return when {
            words.isEmpty() -> "?"
            words.size == 1 -> words[0].take(2).uppercase()
            else -> (words[0].take(1) + words[1].take(1)).uppercase()
        }
    }

    private fun drawPrism(canvas: Canvas, chargeP: Float) {
        val breath = if (reducedMotion) 1f else 1f + 0.02f * sin(clock * 2.1f)
        val r = prismR * breath * (1f + 0.06f * chargeP)
        val edge = nodes.getOrNull(selectedIndex)?.edge ?: 0f
        if (edge > 0.05f) {
            stroke.shader = null
            stroke.color = withAlpha(colors.gradientEnd, 0.9f)
            stroke.strokeWidth = 3.2f * density
            val pad = 8f * density
            oval.set(cx - r - pad, prismY - r - pad, cx + r + pad, prismY + r + pad)
            canvas.drawArc(oval, -90f, 360f * edge.coerceIn(0f, 1f), false, stroke)
            stroke.color = withAlpha(colors.border, 0.45f)
            stroke.strokeWidth = 1.2f * density
            canvas.drawArc(oval, -90f + 360f * edge, 360f * (1f - edge), false, stroke)
        }
        polygon(cx, prismY, r, facet * 0.35f, 6)
        canvas.drawPath(hex, corePaint)
        stroke.shader = null
        stroke.color = withAlpha(Color.WHITE, 0.40f)
        stroke.strokeWidth = 1.2f * density
        canvas.drawPath(hex, stroke)
        polygon(cx, prismY, r * 0.62f, -facet * 0.8f, 3)
        stroke.color = withAlpha(colors.onGradient, 0.55f + 0.35f * chargeP)
        stroke.strokeWidth = 1.4f * density
        canvas.drawPath(hex, stroke)
        fill.shader = RadialGradient(
            cx - r * 0.25f, prismY - r * 0.32f, r,
            withAlpha(Color.WHITE, 0.28f), Color.TRANSPARENT, Shader.TileMode.CLAMP
        )
        polygon(cx, prismY, r, facet * 0.35f, 6)
        canvas.drawPath(hex, fill)
        fill.shader = null
        if (chargeP > 0f) {
            stroke.color = withAlpha(colors.text, 0.95f)
            stroke.strokeWidth = 3f * density
            oval.set(cx - r - 7f * density, prismY - r - 7f * density, cx + r + 7f * density, prismY + r + 7f * density)
            canvas.drawArc(oval, -90f, 360f * chargeP, false, stroke)
        }
        textPaint.textSize = r * 0.30f
        textPaint.color = colors.onGradient
        subPaint.textSize = r * 0.20f
        subPaint.color = withAlpha(colors.onGradient, 0.78f)
        val title = if (charging) "ANALYSE" else coreTitle
        val sub = if (charging) "en cours…" else coreSubtitle
        canvas.drawText(title, cx, prismY + textPaint.textSize * 0.05f, textPaint)
        canvas.drawText(sub, cx, prismY + textPaint.textSize * 0.15f + subPaint.textSize * 1.35f, subPaint)
    }

    private fun polygon(x: Float, y: Float, r: Float, rotation: Float, sides: Int) {
        hex.reset()
        for (i in 0 until sides) {
            val a = rotation + (2.0 * PI * i / sides) - PI / 2.0
            val px = x + (r * cos(a)).toFloat()
            val py = y + (r * sin(a)).toFloat()
            if (i == 0) hex.moveTo(px, py) else hex.lineTo(px, py)
        }
        hex.close()
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                downX = event.x
                downY = event.y
                downFocus = focus
                dragging = false
                glide?.cancel()
                return true
            }
            MotionEvent.ACTION_MOVE -> {
                val dx = event.x - downX
                val dy = event.y - downY
                if (!dragging && abs(dx) > touchSlop && abs(dx) > abs(dy)) {
                    dragging = true
                    parent?.requestDisallowInterceptTouchEvent(true)
                }
                if (dragging && nodes.isNotEmpty()) {
                    focus = (downFocus - dx / (width * 0.22f)).coerceIn(-0.35f, nodes.lastIndex + 0.35f)
                    invalidate()
                }
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                parent?.requestDisallowInterceptTouchEvent(false)
                if (dragging && nodes.isNotEmpty()) {
                    val target = focus.roundToInt().coerceIn(0, nodes.lastIndex)
                    glideTo(target.toFloat())
                    if (target != selectedIndex) {
                        selectedIndex = target
                        playSoundEffect(android.view.SoundEffectConstants.CLICK)
                        performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                        onNodeTap?.invoke(target)
                    }
                } else if (event.actionMasked == MotionEvent.ACTION_UP &&
                    abs(event.x - downX) <= touchSlop && abs(event.y - downY) <= touchSlop
                ) {
                    when (val hit = hitTest(event.x, event.y)) {
                        CORE -> performClick()
                        in nodes.indices -> {
                            playSoundEffect(android.view.SoundEffectConstants.CLICK)
                            performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                            selectedIndex = hit
                            onNodeTap?.invoke(hit)
                        }
                    }
                }
                dragging = false
                return true
            }
        }
        return super.onTouchEvent(event)
    }

    private fun hitTest(x: Float, y: Float): Int {
        if (hypot(x - cx, y - prismY) <= prismR * 1.25f) return CORE
        var best = -1
        var bestD = unit * 0.20f
        for (i in nodes.indices) {
            if (nodeAlpha[i] < 0.4f) continue
            val d = hypot(x - nodeX[i], y - nodeY[i])
            if (d < bestD) {
                best = i
                bestD = d
            }
        }
        return best
    }

    private companion object {
        const val CORE = -2
    }
}

private fun withAlpha(color: Int, alpha: Float): Int =
    Color.argb((alpha.coerceIn(0f, 1f) * 255).toInt(), Color.red(color), Color.green(color), Color.blue(color))
