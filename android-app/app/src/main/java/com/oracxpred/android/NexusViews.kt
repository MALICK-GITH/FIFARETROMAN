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
import android.os.Bundle
import android.os.SystemClock
import android.view.HapticFeedbackConstants
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.accessibility.AccessibilityNodeInfo
import android.view.animation.DecelerateInterpolator
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sin

/**
 * Accueil du thème Nexus : un prisme de verre forge le coupon, et les matchs
 * restent posés sur un horizon en perspective devant lui.
 *
 * Tout ce que la scène dessine est calculé ici, sans dépendance aux moteurs :
 * glissement horizontal pour changer de rencontre, anneau gradué de la part
 * implicite du favori, rais réfractés, facettes 3D, grille d'horizon, haptique
 * progressive et veille automatique quand plus personne ne touche l'écran.
 *
 * Accessibilité : la scène expose « match précédent », « match suivant »,
 * « forger » et « ouvrir la fiche » comme actions, répond aux flèches du
 * clavier et annonce chaque changement de sélection.
 */
internal class NexusStageView(context: Context, private val colors: OracleColors) : View(context), CouponStage {

    override var logoProvider: (String) -> Bitmap? = { null }
    override var onCoreTap: (() -> Unit)? = null
    override var onNodeTap: ((Int) -> Unit)? = null

    /** Second appui sur le même match : ouvre sa fiche complète. */
    var onNodeOpen: ((Int) -> Unit)? = null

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
            if (changed) {
                updateDescription()
                announceSelection()
            }
            invalidate()
        }

    /** Nombre total de rencontres disponibles, au-delà des huit posées. */
    var totalMatches: Int = 0
        set(value) {
            field = value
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
    private var visible = true
    private var lastInteraction = SystemClock.uptimeMillis()
    private var glide: ValueAnimator? = null

    private var charging = false
    private var chargeStart = 0L
    private var chargeDone: (() -> Unit)? = null
    private var chargeFired = false
    private var lastHapticStep = 0
    private var forgedAt = 0L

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
        fontFeatureSettings = "tnum"
    }
    private val subPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create("sans-serif", Typeface.NORMAL)
        fontFeatureSettings = "tnum"
    }
    private val bitmapPaint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
    private val layerPaint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
    private val hex = Path()
    private val facetPath = Path()
    private val ribbon = Path()
    private val oval = RectF()
    private val logoRect = RectF()
    private val nodeRect = RectF()
    private val visibleRect = Rect()

    private val nodeX = FloatArray(8)
    private val nodeY = FloatArray(8)
    private val nodeScale = FloatArray(8)
    private val nodeAlpha = FloatArray(8)
    private var nodeOrder = IntArray(0)
    private var orderFocus = Float.NaN

    // Shaders construits une seule fois par taille : plus aucune allocation de
    // dégradé à chaque image.
    private var washShader: RadialGradient? = null
    private var prismShader: LinearGradient? = null
    private var highlightShader: RadialGradient? = null
    private var horizonShader: LinearGradient? = null
    private var staticLayer: Bitmap? = null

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
    private var lastTapIndex = -1
    private var lastTapAt = 0L

    private val dustCount = 36
    private val dustA = FloatArray(dustCount)
    private val dustR = FloatArray(dustCount)
    private val dustS = FloatArray(dustCount)

    init {
        isClickable = true
        isFocusable = true
        isFocusableInTouchMode = true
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
        orderFocus = Float.NaN
        updateDescription()
        invalidate()
    }

    override fun redraw() = invalidate()

    // ───────────────────────────── Charge ─────────────────────────────

    override fun charge(onDone: () -> Unit) {
        if (charging) return
        charging = true
        chargeFired = false
        chargeDone = onDone
        chargeStart = System.nanoTime()
        lastHapticStep = 0
        touch()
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
        forgedAt = System.nanoTime()
        performHapticFeedback(
            if (Build.VERSION.SDK_INT >= 30) HapticFeedbackConstants.CONFIRM else HapticFeedbackConstants.LONG_PRESS
        )
        announceForAccessibility("Coupon forgé.")
        val done = chargeDone
        chargeDone = null
        // Petit temps de forge : le prisme pulse avant que le coupon prenne
        // l'écran, au lieu d'une disparition sèche.
        if (reducedMotion) {
            done?.invoke()
        } else {
            postDelayed({ done?.invoke() }, 320L)
        }
        if (reducedMotion) {
            charging = false
            invalidate()
        }
    }

    private fun updateDescription() {
        contentDescription = when {
            nodes.isEmpty() -> "Prisme Nexus en veille. Aucun match sur l'horizon. Touchez pour forger le coupon."
            else -> "Prisme Nexus, ${nodes.size} match${if (nodes.size > 1) "s" else ""} sur l'horizon" +
                (if (totalMatches > nodes.size) " sur $totalMatches" else "") +
                ". Glissez ou utilisez les flèches pour changer de match, touchez le prisme pour forger le coupon, " +
                "double-touchez un match pour ouvrir sa fiche."
        }
    }

    private fun announceSelection() {
        val node = nodes.getOrNull(selectedIndex) ?: return
        if (!isAttachedToWindow) return
        announceForAccessibility(
            "${node.home} contre ${node.away}, ${node.caption}" +
                (if (node.edge > 0.01f) ", favori ${(node.edge * 100).roundToInt()} pour cent" else "")
        )
    }

    override fun performClick(): Boolean {
        super.performClick()
        onCoreTap?.invoke()
        return true
    }

    // ───────────────────────────── Mesure ─────────────────────────────

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        // Aucun plancher de largeur : sur un écran de 320 dp la scène doit
        // tenir dans la largeur réelle que le parent lui donne.
        val measured = MeasureSpec.getSize(widthMeasureSpec)
        val width = if (measured > 0) measured else (320 * density).toInt()
        val height = (width * 1.08f)
            .coerceAtMost(560 * density)
            .coerceAtLeast(230 * density)
            .toInt()
        setMeasuredDimension(
            resolveSize(width, widthMeasureSpec),
            resolveSize(height, heightMeasureSpec)
        )
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        unit = min(w.toFloat(), h / 1.08f)
        cx = w / 2f
        prismY = h * 0.34f
        prismR = unit * 0.145f
        horizonY = h * 0.74f
        buildShaders()
        buildStaticLayer(w, h)
        textPaint.textSize = prismR * 0.30f
        subPaint.textSize = prismR * 0.20f
    }

    private fun buildShaders() {
        val washEdge = if (colors.light) 0.10f else 0.16f
        val washCore = if (colors.light) 0.04f else 0.05f
        washShader = RadialGradient(
            cx, prismY, unit * 0.78f,
            intArrayOf(
                withAlpha(colors.gradientEnd, washEdge),
                withAlpha(colors.gradientStart, washCore),
                Color.TRANSPARENT
            ),
            floatArrayOf(0f, 0.45f, 1f),
            Shader.TileMode.CLAMP
        )
        prismShader = LinearGradient(
            cx - prismR, prismY - prismR, cx + prismR, prismY + prismR,
            colors.gradientStart, colors.gradientEnd, Shader.TileMode.CLAMP
        )
        highlightShader = RadialGradient(
            cx - prismR * 0.25f, prismY - prismR * 0.32f, prismR,
            withAlpha(Color.WHITE, if (colors.light) 0.55f else 0.28f),
            Color.TRANSPARENT,
            Shader.TileMode.CLAMP
        )
        horizonShader = LinearGradient(
            0f, horizonY, width.toFloat(), horizonY,
            intArrayOf(
                Color.TRANSPARENT,
                withAlpha(colors.gradientStart, 0.85f),
                withAlpha(colors.gradientEnd, 0.85f),
                Color.TRANSPARENT
            ),
            floatArrayOf(0f, 0.18f, 0.82f, 1f),
            Shader.TileMode.CLAMP
        )
    }

    /** Fond statique : halo, grille en perspective et ligne d'horizon. Il est
     *  prérendu une fois, ce qui supprime six couches de dessin par image. */
    private fun buildStaticLayer(w: Int, h: Int) {
        if (w <= 0 || h <= 0) return
        staticLayer?.recycle()
        val bitmap = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bitmap)
        washShader?.let { shader ->
            fill.shader = shader
            canvas.drawRect(0f, 0f, w.toFloat(), h.toFloat(), fill)
            fill.shader = null
        }
        // Grille de sol : les verticales convergent vers le point de fuite,
        // les horizontales se resserrent avec la distance.
        stroke.shader = null
        stroke.strokeWidth = 1f * density
        val vanishX = cx
        val vanishY = horizonY
        val bottom = h.toFloat()
        for (i in -7..7) {
            val xBottom = cx + i * (w / 8.2f)
            stroke.color = withAlpha(colors.gradientEnd, if (colors.light) 0.10f else 0.13f)
            canvas.drawLine(vanishX + (xBottom - vanishX) * 0.08f, vanishY, xBottom, bottom, stroke)
        }
        for (i in 0..6) {
            val t = i / 6f
            val y = vanishY + (bottom - vanishY) * (t * t)
            stroke.color = withAlpha(colors.gradientStart, (if (colors.light) 0.10f else 0.14f) * (0.35f + 0.65f * t))
            canvas.drawLine(0f, y, w.toFloat(), y, stroke)
        }
        // Ligne d'horizon courbe et son halo.
        horizonShader?.let { shader ->
            stroke.shader = shader
            stroke.strokeWidth = 1.2f * density
            ribbon.reset()
            ribbon.moveTo(0f, horizonY + unit * 0.12f)
            val steps = 32
            for (i in 0..steps) {
                val t = i / steps.toFloat()
                val theta = (t - 0.5f) * 2.2f
                ribbon.lineTo(w * t, horizonY + (1f - cos(theta)) * unit * 0.10f)
            }
            canvas.drawPath(ribbon, stroke)
            stroke.shader = null
        }
        staticLayer = bitmap
    }

    // ───────────────────────────── Cycle de vie ─────────────────────────────

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        visible = true
        startLoop()
    }

    override fun onDetachedFromWindow() {
        looping = false
        glide?.cancel()
        super.onDetachedFromWindow()
    }

    override fun onWindowVisibilityChanged(visibility: Int) {
        super.onWindowVisibilityChanged(visibility)
        this.visible = visibility == VISIBLE
        if (this.visible) startLoop() else looping = false
    }

    override fun onVisibilityChanged(changedView: View, visibility: Int) {
        super.onVisibilityChanged(changedView, visibility)
        this.visible = visibility == VISIBLE
        if (this.visible) startLoop() else looping = false
    }

    private fun touch() {
        lastInteraction = SystemClock.uptimeMillis()
        startLoop()
    }

    private fun startLoop() {
        if (reducedMotion) {
            invalidate()
            return
        }
        if (looping || !visible || !isAttachedToWindow) return
        looping = true
        lastFrame = 0L
        postInvalidateOnAnimation()
    }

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

    // ───────────────────────────── Dessin ─────────────────────────────

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        if (width == 0 || height == 0) return
        val now = System.nanoTime()
        val dt = if (lastFrame == 0L) 0f else ((now - lastFrame) / 1e9f).coerceIn(0f, 0.05f)
        lastFrame = now
        val chargeT = if (charging) (now - chargeStart) / 1e9f else 0f
        val chargeP = (chargeT / 1.05f).coerceIn(0f, 1f)
        val shockP = ((chargeT - 1.05f) / 0.42f).coerceIn(0f, 1f)
        val forgedP = if (forgedAt == 0L) 1f else ((now - forgedAt) / 1e9f / 1.1f).coerceIn(0f, 1f)
        if (!reducedMotion) {
            clock += dt
            facet += dt * (if (charging) 2.4f else 0.35f)
        }
        layoutNodes()

        staticLayer?.let { canvas.drawBitmap(it, 0f, 0f, layerPaint) } ?: drawWash(canvas)
        drawRibbons(canvas)
        drawDust(canvas, chargeP)
        if (nodes.isEmpty()) {
            drawSleepingPrism(canvas)
        } else {
            drawBeam(canvas, chargeP)
            ensureOrder()
            for (i in nodeOrder) drawNode(canvas, i)
            drawPrism(canvas, chargeP, forgedP)
            drawRefraction(canvas, chargeP)
            drawRingAndFavorite(canvas, chargeP)
            drawIndicators(canvas)
        }

        // Haptique progressive : un cran à chaque quart de la charge.
        if (charging && !reducedMotion) {
            val step = (chargeP * 4f).toInt().coerceIn(0, 3)
            if (step > lastHapticStep) {
                lastHapticStep = step
                performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
            }
        }
        if (charging && chargeP >= 1f) {
            if (!chargeFired) post { fireCharge() }
            if (shockP > 0f) {
                stroke.shader = null
                stroke.color = withAlpha(colors.gradientStart, 1f - shockP)
                stroke.strokeWidth = (2.5f + 5f * (1f - shockP)) * density
                canvas.drawCircle(cx, prismY, prismR + unit * 0.52f * shockP, stroke)
                stroke.color = withAlpha(colors.gradientEnd, (1f - shockP) * 0.7f)
                stroke.strokeWidth = 1.4f * density
                canvas.drawCircle(cx, prismY, prismR + unit * 0.34f * shockP, stroke)
            }
            if (shockP >= 1f) charging = false
        }

        if (looping) {
            val idle = !charging && glide?.isRunning != true &&
                SystemClock.uptimeMillis() - lastInteraction > IDLE_MS
            if (!visible || idle) {
                looping = false
            } else {
                postInvalidateOnAnimation()
            }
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

    private fun ensureOrder() {
        if (nodeOrder.size == nodes.size && abs(orderFocus - focus) < 0.001f) return
        orderFocus = focus
        nodeOrder = nodes.indices.sortedByDescending { abs(it - focus) }.toIntArray()
    }

    private fun drawWash(canvas: Canvas) {
        washShader?.let { shader ->
            fill.shader = shader
            canvas.drawRect(0f, 0f, width.toFloat(), height.toFloat(), fill)
            fill.shader = null
        }
    }

    private fun drawRibbons(canvas: Canvas) {
        stroke.strokeWidth = 1.4f * density
        val dim = if (colors.light) 0.5f else 1f
        ribbon(canvas, height * 0.10f, unit * 0.035f, clock * 0.7f, colors.gradientStart, 0.28f * dim)
        ribbon(canvas, height * 0.18f, unit * 0.028f, -clock * 0.5f + 1.2f, colors.gradientEnd, 0.22f * dim)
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
        val dim = if (colors.light) 0.6f else 1f
        for (i in 0 until dustCount) {
            if (!reducedMotion) dustA[i] += 0.004f * dustS[i] * (1f + 3f * chargeP)
            val a = dustA[i]
            val rad = prismR * (1.35f + dustR[i] * 2.2f) * pull
            val x = cx + cos(a) * rad * 1.15f
            val y = prismY + sin(a) * rad * 0.62f
            val twinkle = if (reducedMotion) 0.7f else 0.45f + 0.55f * sin(clock * 1.8f + i)
            fill.color = withAlpha(
                if (i % 2 == 0) colors.gradientStart else colors.gradientEnd,
                (0.35f * twinkle + 0.25f * chargeP) * dim
            )
            canvas.drawCircle(x, y, (1.1f + dustS[i] * 0.6f) * density, fill)
        }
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
        val selected = i == selectedIndex
        val hw = unit * (if (selected) 0.155f else 0.145f) * s
        val hh = unit * (if (selected) 0.058f else 0.052f) * s
        val x = nodeX[i]
        val y = nodeY[i]
        nodeRect.set(x - hw, y - hh, x + hw, y + hh)
        fill.color = withAlpha(colors.panel, 0.94f * alpha)
        canvas.drawRoundRect(nodeRect, hh, hh, fill)
        stroke.shader = null
        stroke.strokeWidth = (if (selected) 2.2f else 1f) * density
        stroke.color = withAlpha(if (selected) colors.gradientStart else colors.border, alpha)
        canvas.drawRoundRect(nodeRect, hh, hh, stroke)
        if (selected) {
            stroke.color = withAlpha(colors.gradientEnd, 0.45f * alpha)
            stroke.strokeWidth = 1f * density
            canvas.drawRoundRect(
                RectF(nodeRect.left - 3f * density, nodeRect.top - 3f * density,
                    nodeRect.right + 3f * density, nodeRect.bottom + 3f * density),
                hh, hh, stroke
            )
        }
        val logoR = hh * 0.70f
        val first = nodeRect.left + hh
        drawLogo(canvas, node.homeLogo, node.home, first, y, logoR, alpha)
        drawLogo(canvas, node.awayLogo, node.away, first + logoR * 1.5f, y, logoR, alpha)
        textPaint.textSize = maxOf(11f * density, unit * 0.034f * s)
        textPaint.color = withAlpha(if (node.live) colors.gradientEnd else colors.text, alpha)
        val textLeft = first + logoR * 2.6f
        canvas.drawText(node.caption, (textLeft + nodeRect.right - hh * 0.4f) / 2f, y + textPaint.textSize * 0.35f, textPaint)
        if (selected) {
            subPaint.textSize = maxOf(10f * density, unit * 0.030f)
            subPaint.color = withAlpha(colors.muted, alpha)
            val names = shorten(node.home) + "  ·  " + shorten(node.away)
            canvas.drawText(names, x, nodeRect.top - 6f * density, subPaint)
            // Cote et probabilité implicite directement sous le nœud actif.
            val detail = node.odds.ifBlank {
                if (node.edge > 0f) "favori ${(node.edge * 100).roundToInt()} %" else "cotes indisponibles"
            }
            subPaint.textSize = maxOf(10f * density, unit * 0.028f)
            subPaint.color = withAlpha(if (node.edge > 0f) colors.gradientEnd else colors.muted, alpha)
            canvas.drawText(detail, x, nodeRect.bottom + 13f * density, subPaint)
        }
        if (node.live) {
            val pulse = if (reducedMotion) 1f else 0.5f + 0.5f * sin(clock * 5f)
            fill.color = withAlpha(colors.gradientEnd, pulse * alpha)
            canvas.drawCircle(nodeRect.right - hh * 0.32f, nodeRect.top + hh * 0.32f, 2.8f * density * s, fill)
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
            textPaint.textSize = maxOf(9f * density, r * 0.8f)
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

    /** Prisme de verre : ombre portée, face arrière, facettes latérales,
     *  face avant en dégradé, arête lumineuse et triangle intérieur. */
    private fun drawPrism(canvas: Canvas, chargeP: Float, forgedP: Float) {
        val breath = if (reducedMotion) 1f else 1f + 0.02f * sin(clock * 2.1f)
        val r = prismR * breath * (1f + 0.06f * chargeP)
        val rotation = facet * 0.35f

        // Ombre portée sur le sol.
        fill.shader = null
        fill.color = withAlpha(Color.BLACK, if (colors.light) 0.10f else 0.30f)
        oval.set(cx - r * 0.85f, prismY + r * 1.02f, cx + r * 0.85f, prismY + r * 1.34f)
        canvas.drawOval(oval, fill)

        // Face arrière, décalée : donne l'épaisseur du cristal.
        polygon(hex, cx - r * 0.10f, prismY - r * 0.09f, r, rotation, 6)
        fill.color = withAlpha(colors.border, if (colors.light) 0.45f else 0.60f)
        canvas.drawPath(hex, fill)

        // Facettes latérales entre la face arrière et la face avant.
        val backX = cx - r * 0.10f
        val backY = prismY - r * 0.09f
        for (i in 0 until 6) {
            val a0 = rotation + (2.0 * PI * i / 6) - PI / 2.0
            val a1 = rotation + (2.0 * PI * (i + 1) / 6) - PI / 2.0
            facetPath.reset()
            facetPath.moveTo(cx + (r * cos(a0)).toFloat(), prismY + (r * sin(a0)).toFloat())
            facetPath.lineTo(cx + (r * cos(a1)).toFloat(), prismY + (r * sin(a1)).toFloat())
            facetPath.lineTo(backX + (r * cos(a1)).toFloat(), backY + (r * sin(a1)).toFloat())
            facetPath.lineTo(backX + (r * cos(a0)).toFloat(), backY + (r * sin(a0)).toFloat())
            facetPath.close()
            val tint = if (i % 2 == 0) colors.gradientStart else colors.gradientEnd
            fill.color = withAlpha(tint, if (colors.light) 0.16f else 0.22f)
            canvas.drawPath(facetPath, fill)
        }

        // Face avant en dégradé or → teal.
        polygon(hex, cx, prismY, r, rotation, 6)
        corePaint.shader = prismShader
        canvas.drawPath(hex, corePaint)
        corePaint.shader = null

        // Arête lumineuse.
        stroke.shader = null
        stroke.color = if (colors.light) withAlpha(colors.onGradient, 0.55f) else withAlpha(Color.WHITE, 0.40f)
        stroke.strokeWidth = 1.2f * density
        canvas.drawPath(hex, stroke)

        // Triangle intérieur : la réfraction continue de tourner.
        polygon(hex, cx, prismY, r * 0.62f, -facet * 0.8f, 3)
        stroke.color = withAlpha(colors.onGradient, 0.55f + 0.35f * chargeP)
        stroke.strokeWidth = 1.4f * density
        canvas.drawPath(hex, stroke)

        // Reflet en haut à gauche.
        polygon(hex, cx, prismY, r, rotation, 6)
        fill.shader = highlightShader
        canvas.drawPath(hex, fill)
        fill.shader = null

        // Pulsation de forge : deux halos qui s'éloignent.
        if (forgedP < 1f) {
            val ease = 1f - forgedP
            stroke.color = withAlpha(colors.gradientStart, ease * 0.8f)
            stroke.strokeWidth = 2.5f * density
            canvas.drawCircle(cx, prismY, r + unit * 0.30f * forgedP, stroke)
            stroke.color = withAlpha(colors.gradientEnd, ease * 0.6f)
            stroke.strokeWidth = 1.5f * density
            canvas.drawCircle(cx, prismY, r + unit * 0.16f * forgedP, stroke)
        }

        // Anneau de charge.
        if (chargeP > 0f) {
            stroke.color = withAlpha(colors.text, 0.95f)
            stroke.strokeWidth = 3f * density
            oval.set(cx - r - 7f * density, prismY - r - 7f * density, cx + r + 7f * density, prismY + r + 7f * density)
            canvas.drawArc(oval, -90f, 360f * chargeP, false, stroke)
        }

        textPaint.textSize = maxOf(12f * density, r * 0.30f)
        textPaint.color = colors.onGradient
        subPaint.textSize = maxOf(10f * density, r * 0.20f)
        subPaint.color = withAlpha(colors.onGradient, 0.78f)
        val title = if (charging) "ANALYSE" else coreTitle
        val sub = if (charging) "en cours…" else coreSubtitle
        canvas.drawText(title, cx, prismY + textPaint.textSize * 0.05f, textPaint)
        canvas.drawText(sub, cx, prismY + textPaint.textSize * 0.15f + subPaint.textSize * 1.35f, subPaint)
    }

    /** Prisme en veille quand l'horizon est vide : aucune action, mais une
     *  présence calme qui explique pourquoi il n'y a rien à forger. */
    private fun drawSleepingPrism(canvas: Canvas) {
        val r = prismR * 0.82f
        val rotation = if (reducedMotion) 0f else facet * 0.12f
        fill.shader = null
        fill.color = withAlpha(Color.BLACK, if (colors.light) 0.06f else 0.22f)
        oval.set(cx - r * 0.8f, prismY + r * 1.02f, cx + r * 0.8f, prismY + r * 1.30f)
        canvas.drawOval(oval, fill)
        polygon(hex, cx, prismY, r, rotation, 6)
        fill.color = withAlpha(colors.panel, 0.55f)
        canvas.drawPath(hex, fill)
        stroke.shader = null
        stroke.color = withAlpha(colors.border, 0.8f)
        stroke.strokeWidth = 1.2f * density
        canvas.drawPath(hex, stroke)
        polygon(hex, cx, prismY, r * 0.55f, -rotation, 3)
        stroke.color = withAlpha(colors.muted, 0.6f)
        canvas.drawPath(hex, stroke)

        textPaint.textSize = maxOf(12f * density, r * 0.26f)
        textPaint.color = colors.muted
        subPaint.textSize = maxOf(10f * density, r * 0.17f)
        subPaint.color = withAlpha(colors.muted, 0.8f)
        canvas.drawText("AUCUN MATCH", cx, prismY + textPaint.textSize * 0.1f, textPaint)
        canvas.drawText("sur l'horizon", cx, prismY + textPaint.textSize * 0.1f + subPaint.textSize * 1.6f, subPaint)
    }

    /** Trois rais traversent la face et se séparent or → teal : la réfraction
     *  rend le prisme « optique » plutôt que décoratif. */
    private fun drawRefraction(canvas: Canvas, chargeP: Float) {
        val r = prismR * (1f + 0.06f * chargeP)
        val strength = 0.35f + 0.65f * chargeP
        stroke.strokeWidth = 1.2f * density
        // Rai entrant, depuis la gauche.
        val inY = prismY + sin(clock * 1.3f) * r * 0.18f
        stroke.color = withAlpha(colors.gradientStart, 0.42f * strength)
        canvas.drawLine(cx - r * 2.5f, inY - r * 0.25f, cx - r * 0.72f, inY, stroke)
        // Rais sortants, séparés en éventail.
        for (i in -1..1) {
            val spread = i * r * 0.26f
            val outY = prismY + spread + sin(clock * 1.1f + i) * r * 0.06f
            val color = when (i) {
                -1 -> colors.gradientStart
                1 -> colors.gradientEnd
                else -> colors.text
            }
            stroke.color = withAlpha(color, 0.30f * strength)
            stroke.strokeWidth = (if (i == 0) 1.8f else 1.1f) * density
            canvas.drawLine(cx + r * 0.58f, outY * 0.35f + prismY * 0.65f, cx + r * 2.6f, prismY + spread * 2.6f, stroke)
        }
        // Éclat de sortie.
        fill.shader = null
        fill.color = withAlpha(colors.gradientEnd, 0.18f * strength)
        canvas.drawCircle(cx + r * 0.62f, prismY, r * 0.24f, fill)
    }

    /** Anneau gradué : la part implicite du favori, en crans lisibles. */
    private fun drawRingAndFavorite(canvas: Canvas, chargeP: Float) {
        val node = nodes.getOrNull(selectedIndex) ?: return
        val edge = node.edge
        val r = prismR * (1f + 0.06f * chargeP)
        val pad = 8f * density
        val ringR = r + pad
        val ticks = 28
        val filled = (edge * ticks).roundToInt()
        for (i in 0 until ticks) {
            val angle = -PI / 2.0 + (2.0 * PI * i / ticks)
            val outer = ringR + 5f * density
            val inner = ringR + 1.5f * density
            stroke.shader = null
            stroke.strokeWidth = 2f * density
            stroke.color = if (i < filled) withAlpha(colors.gradientEnd, 0.95f) else withAlpha(colors.border, 0.45f)
            canvas.drawLine(
                cx + (inner * cos(angle)).toFloat(), prismY + (inner * sin(angle)).toFloat(),
                cx + (outer * cos(angle)).toFloat(), prismY + (outer * sin(angle)).toFloat(),
                stroke
            )
        }
        textPaint.textSize = maxOf(11f * density, unit * 0.034f)
        subPaint.textSize = maxOf(9f * density, unit * 0.024f)
        val labelY = prismY + ringR + 26f * density
        if (edge > 0.01f) {
            textPaint.color = colors.gradientStart
            canvas.drawText("${(edge * 100).roundToInt()} %", cx, labelY, textPaint)
            subPaint.color = colors.muted
            canvas.drawText("part implicite du favori", cx, labelY + subPaint.textSize * 1.5f, subPaint)
        } else {
            subPaint.color = colors.muted
            canvas.drawText("cotes indisponibles", cx, labelY, subPaint)
        }
    }

    /** Position dans l'horizon : segments pleins, match actif allongé. */
    private fun drawIndicators(canvas: Canvas) {
        val count = nodes.size
        if (count <= 1) return
        val y = height - 16f * density
        val gap = 6f * density
        val dotW = 9f * density
        val activeW = 20f * density
        val total = dotW * (count - 1) + activeW + gap * (count - 1)
        var x = cx - total / 2f
        fill.shader = null
        for (i in 0 until count) {
            val w = if (i == selectedIndex) activeW else dotW
            fill.color = if (i == selectedIndex) colors.gradientStart else withAlpha(colors.border, 0.9f)
            nodeRect.set(x, y - 2f * density, x + w, y + 2f * density)
            canvas.drawRoundRect(nodeRect, 2f * density, 2f * density, fill)
            x += w + gap
        }
        if (totalMatches > count) {
            subPaint.textSize = maxOf(9f * density, 10f * density)
            subPaint.textAlign = Paint.Align.RIGHT
            subPaint.color = withAlpha(colors.muted, 0.9f)
            canvas.drawText("+${totalMatches - count}", width - 14f * density, y + subPaint.textSize * 0.35f, subPaint)
            subPaint.textAlign = Paint.Align.CENTER
        }
    }

    private fun polygon(path: Path, x: Float, y: Float, r: Float, rotation: Float, sides: Int) {
        path.reset()
        for (i in 0 until sides) {
            val a = rotation + (2.0 * PI * i / sides) - PI / 2.0
            val px = x + (r * cos(a)).toFloat()
            val py = y + (r * sin(a)).toFloat()
            if (i == 0) path.moveTo(px, py) else path.lineTo(px, py)
        }
        path.close()
    }

    // ───────────────────────────── Toucher ─────────────────────────────

    override fun onTouchEvent(event: MotionEvent): Boolean {
        touch()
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
                        in nodes.indices -> handleNodeTap(hit)
                    }
                }
                dragging = false
                return true
            }
        }
        return super.onTouchEvent(event)
    }

    private fun handleNodeTap(index: Int) {
        val now = SystemClock.uptimeMillis()
        val double = index == lastTapIndex && now - lastTapAt <= DOUBLE_TAP_MS
        lastTapIndex = index
        lastTapAt = now
        playSoundEffect(android.view.SoundEffectConstants.CLICK)
        performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
        selectedIndex = index
        onNodeTap?.invoke(index)
        if (double) {
            performHapticFeedback(
                if (Build.VERSION.SDK_INT >= 30) HapticFeedbackConstants.CONFIRM else HapticFeedbackConstants.LONG_PRESS
            )
            onNodeOpen?.invoke(index)
        }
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

    // ───────────────────────────── Clavier & accessibilité ─────────────────────────────

    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean {
        if (nodes.isNotEmpty()) {
            when (keyCode) {
                KeyEvent.KEYCODE_DPAD_LEFT -> { step(-1); return true }
                KeyEvent.KEYCODE_DPAD_RIGHT -> { step(1); return true }
            }
        }
        when (keyCode) {
            KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_SPACE -> {
                performClick()
                return true
            }
        }
        return super.onKeyDown(keyCode, event)
    }

    private fun step(delta: Int) {
        if (nodes.isEmpty()) return
        val index = ((selectedIndex.takeIf { it >= 0 } ?: 0) + delta).coerceIn(0, nodes.lastIndex)
        if (index == selectedIndex) return
        touch()
        selectedIndex = index
        onNodeTap?.invoke(index)
    }

    override fun onInitializeAccessibilityNodeInfo(info: AccessibilityNodeInfo) {
        super.onInitializeAccessibilityNodeInfo(info)
        info.className = View::class.java.name
        if (nodes.isNotEmpty()) {
            info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_PREV, "Match précédent"))
            info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_NEXT, "Match suivant"))
            info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_OPEN, "Ouvrir la fiche du match"))
        }
        info.addAction(AccessibilityNodeInfo.AccessibilityAction(ACTION_FORGE, "Forger le coupon"))
    }

    override fun performAccessibilityAction(action: Int, arguments: Bundle?): Boolean {
        when (action) {
            ACTION_PREV -> { step(-1); return true }
            ACTION_NEXT -> { step(1); return true }
            ACTION_FORGE -> { performClick(); return true }
            ACTION_OPEN -> {
                val index = selectedIndex.takeIf { it in nodes.indices } ?: return false
                onNodeOpen?.invoke(index)
                return true
            }
        }
        return super.performAccessibilityAction(action, arguments)
    }

    private companion object {
        const val CORE = -2
        const val ACTION_PREV = 0x01020001
        const val ACTION_NEXT = 0x01020002
        const val ACTION_FORGE = 0x01020003
        const val ACTION_OPEN = 0x01020004
        const val IDLE_MS = 9_000L
        const val DOUBLE_TAP_MS = 480L
    }
}

/**
 * Part implicite du favori à partir des trois cotes 1X2 : chaque cote est
 * inversée, puis normalisée par la somme. La marge du bookmaker est donc
 * retirée. Le résultat vaut 0 si une des trois cotes manque, est incohérente
 * (≤ 1) ou si la somme est nulle.
 */
internal fun nexusFavoriteShare(prices: List<Double>): Float {
    if (prices.size != 3 || prices.any { it <= 1.0 }) return 0f
    val inverse = prices.map { 1.0 / it }
    val total = inverse.sum()
    if (total <= 0.0) return 0f
    return (inverse.max() / total).toFloat().coerceIn(0f, 1f)
}

private fun withAlpha(color: Int, alpha: Float): Int =
    Color.argb((alpha.coerceIn(0f, 1f) * 255).toInt(), Color.red(color), Color.green(color), Color.blue(color))
