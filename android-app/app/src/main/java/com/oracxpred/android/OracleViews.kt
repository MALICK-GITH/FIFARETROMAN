package com.oracxpred.android

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorFilter
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.RadialGradient
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import android.graphics.drawable.Drawable
import android.os.Build
import android.provider.Settings
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.animation.DecelerateInterpolator
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/*
 * Thème « Oracle » : vues dessinées à la main pour la disposition en orbite.
 * Elles ne lisent aucune préférence : la palette leur est transmise par
 * MainActivity, et les autres apparences ne les instancient jamais.
 */

/** Couleurs du thème actif, figées au moment de la construction de l'écran. */
internal class OracleColors(
    val background: Int,
    val panel: Int,
    val text: Int,
    val muted: Int,
    val border: Int,
    val accent: Int,
    val gradientStart: Int,
    val gradientEnd: Int,
    val live: Int,
    val onGradient: Int,
    val soft: Int,
    val light: Boolean = false,
)

/** Un match posé sur une orbite ou sur l'horizon Nexus : deux logos et une légende courte.
 *  [edge] est la part implicite du favori (0 si les cotes manquent). Seul Nexus l'affiche. */
internal data class OracleNode(
    val id: String,
    val home: String,
    val away: String,
    val homeLogo: String,
    val awayLogo: String,
    val caption: String,
    val live: Boolean,
    val edge: Float = 0f,
    val odds: String = "",
)

/** Surface commune à l'orbe Oracle et au prisme Nexus : mêmes matchs, même charge. */
internal interface CouponStage {
    var logoProvider: (String) -> Bitmap?
    var onCoreTap: (() -> Unit)?
    var onNodeTap: ((Int) -> Unit)?
    var coreTitle: String
    var coreSubtitle: String
    var selectedIndex: Int
    fun setNodes(list: List<OracleNode>)
    fun charge(onDone: () -> Unit)
    fun redraw()
}

/** Les animateurs système coupés (accessibilité) : rendu fixe, aucune boucle. */
internal fun oracleReducedMotion(context: Context): Boolean = runCatching {
    Settings.Global.getFloat(context.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f
}.getOrDefault(false)

private fun withAlpha(color: Int, alpha: Float): Int =
    Color.argb((alpha.coerceIn(0f, 1f) * 255).toInt(), Color.red(color), Color.green(color), Color.blue(color))

private fun initials(name: String): String {
    val words = name.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }
    return when {
        words.isEmpty() -> "?"
        words.size == 1 -> words[0].take(2).uppercase()
        else -> (words[0].take(1) + words[1].take(1)).uppercase()
    }
}

/**
 * Accueil du thème Oracle : un orbe central qui génère le coupon, et les
 * matchs du moment en orbite sur deux anneaux inclinés. La profondeur est
 * simulée (taille, opacité, ordre de dessin) : les nœuds de l'arrière
 * passent derrière l'orbe, ceux de l'avant devant.
 */
internal class OracleOrbitView(context: Context, private val colors: OracleColors) : View(context), CouponStage {

    override var logoProvider: (String) -> Bitmap? = { null }
    override var onCoreTap: (() -> Unit)? = null
    override var onNodeTap: ((Int) -> Unit)? = null
    override var coreTitle = "GÉNÉRER"
        set(value) { field = value; invalidate() }
    override var coreSubtitle = "le coupon"
        set(value) { field = value; invalidate() }
    override var selectedIndex = -1
        set(value) { field = value; invalidate() }

    private var nodes: List<OracleNode> = emptyList()
    private val reducedMotion = oracleReducedMotion(context)
    private val density = resources.displayMetrics.density

    // Phases des deux anneaux, intégrées image par image pour que la
    // charge puisse accélérer la rotation sans saut.
    private var innerPhase = 0f
    private var outerPhase = 0f
    private var clock = 0f
    private var lastFrame = 0L
    private var looping = false

    private var charging = false
    private var chargeStart = 0L
    private var chargeDone: (() -> Unit)? = null
    private var chargeFired = false

    private val particleCount = 70
    private val particleAngle = FloatArray(particleCount)
    private val particleRadius = FloatArray(particleCount)
    private val particleSpeed = FloatArray(particleCount)
    private val particleSize = FloatArray(particleCount)

    private val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val stroke = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val corePaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val glowPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val beamPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND }
    private val bitmapPaint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
    private val titlePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create("sans-serif-condensed", Typeface.BOLD)
    }
    private val subtitlePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create("sans-serif", Typeface.NORMAL)
    }
    private val captionPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create("sans-serif-condensed", Typeface.BOLD)
    }
    private val initialsPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create("sans-serif-condensed", Typeface.BOLD)
    }
    private val oval = RectF()
    private val capsule = RectF()
    private val logoRect = RectF()
    private val visibleRect = Rect()

    // Positions calculées à chaque image, réutilisées par le test de toucher.
    private val nodeX = FloatArray(8)
    private val nodeY = FloatArray(8)
    private val nodeDepth = FloatArray(8)
    private val nodeScale = FloatArray(8)
    private val nodeHalfW = FloatArray(8)
    private val nodeHalfH = FloatArray(8)
    private val drawOrder = IntArray(8)

    private var unit = 1f
    private var cx = 0f
    private var cy = 0f
    private val tiltDeg = -10f
    private val tiltRad = (tiltDeg * PI / 180.0).toFloat()

    private val touchSlop = ViewConfiguration.get(context).scaledTouchSlop
    private var downX = 0f
    private var downY = 0f

    init {
        isClickable = true
        isFocusable = true
        val random = java.util.Random(7L)
        for (i in 0 until particleCount) {
            particleAngle[i] = (random.nextFloat() * 2 * PI).toFloat()
            particleRadius[i] = 0.17f + random.nextFloat() * 0.33f
            particleSpeed[i] = 0.05f + random.nextFloat() * 0.12f
            particleSize[i] = 0.6f + random.nextFloat() * 1.4f
        }
        updateDescription()
    }

    override fun setNodes(list: List<OracleNode>) {
        nodes = list.take(8)
        if (selectedIndex > nodes.lastIndex) selectedIndex = if (nodes.isEmpty()) -1 else 0
        updateDescription()
        invalidate()
    }

    /** Charge de l'orbe : rotation accélérée, particules aspirées, puis onde
     *  de choc. [onDone] part une seule fois, à la fin de la charge. */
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
        if (reducedMotion) { charging = false; invalidate() }
    }

    private fun updateDescription() {
        contentDescription = if (nodes.isEmpty())
            "Orbe Oracle. Touchez pour générer le coupon."
        else "Orbe Oracle, ${nodes.size} match${if (nodes.size > 1) "s" else ""} en orbite. Touchez l'orbe pour générer le coupon."
    }

    override fun performClick(): Boolean {
        super.performClick()
        onCoreTap?.invoke()
        return true
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val width = MeasureSpec.getSize(widthMeasureSpec).coerceAtLeast((240 * density).toInt())
        // Paysage ou tablette : l'orbite garde une hauteur raisonnable.
        val height = min(width * 0.80f, 430 * density).toInt()
        setMeasuredDimension(width, resolveSize(height, heightMeasureSpec))
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        unit = min(w.toFloat(), h / 0.80f)
        cx = w / 2f
        cy = h / 2f
        val coreR = unit * 0.14f
        corePaint.shader = LinearGradient(cx - coreR, cy - coreR, cx + coreR, cy + coreR,
            colors.gradientStart, colors.gradientEnd, Shader.TileMode.CLAMP)
        glowPaint.shader = RadialGradient(cx, cy, coreR * 2.3f,
            intArrayOf(withAlpha(colors.gradientEnd, 0.42f), withAlpha(colors.gradientStart, 0.12f), Color.TRANSPARENT),
            floatArrayOf(0f, 0.55f, 1f), Shader.TileMode.CLAMP)
        titlePaint.textSize = unit * 0.052f
        subtitlePaint.textSize = unit * 0.034f
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        startLoop()
    }

    override fun onDetachedFromWindow() {
        looping = false
        super.onDetachedFromWindow()
    }

    override fun onWindowVisibilityChanged(visibility: Int) {
        super.onWindowVisibilityChanged(visibility)
        if (visibility == VISIBLE) startLoop() else looping = false
    }

    private fun startLoop() {
        if (reducedMotion) { invalidate(); return }
        if (looping) return
        looping = true
        lastFrame = 0L
        postInvalidateOnAnimation()
    }

    private val resumeCheck = Runnable { if (isAttachedToWindow) startLoop() }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        if (width == 0 || height == 0) return
        val now = System.nanoTime()
        val dt = if (lastFrame == 0L) 0f else ((now - lastFrame) / 1e9f).coerceIn(0f, 0.05f)
        lastFrame = now

        val chargeT = if (charging) (now - chargeStart) / 1e9f else 0f
        val chargeP = (chargeT / 1.1f).coerceIn(0f, 1f)
        val shockP = ((chargeT - 1.1f) / 0.38f).coerceIn(0f, 1f)
        val speed = if (charging) 1f + 5f * chargeP * chargeP else 1f
        if (!reducedMotion) {
            clock += dt
            innerPhase += dt * speed * (2 * PI / 55.0).toFloat()
            outerPhase -= dt * speed * (2 * PI / 90.0).toFloat()
        }

        val innerRx = unit * 0.25f
        val outerRx = unit * 0.37f
        val ryFactor = 0.42f
        val coreBase = unit * 0.14f
        val breath = if (reducedMotion) 1f else 1f + 0.025f * sin(clock * 2f * PI.toFloat() / 3.2f)
        val coreR = coreBase * breath * (1f + 0.07f * chargeP)

        layoutNodes(innerRx, outerRx, ryFactor)

        // 1. Halo de l'orbe.
        canvas.drawCircle(cx, cy, coreR * 2.3f, glowPaint)

        // 2. Particules du plan orbital, aspirées vers l'orbe pendant la charge.
        drawParticles(canvas, dt * speed, chargeP, back = true)

        // 3. Moitiés arrière des anneaux.
        drawRings(canvas, innerRx, outerRx, ryFactor, front = false, chargeP)

        // 4. Nœuds de l'arrière.
        for (k in 0 until nodes.size) {
            val i = drawOrder[k]
            if (nodeDepth[i] < 0f) drawNode(canvas, i, chargeP)
        }

        // 5. Faisceaux vers l'orbe : le match choisi, ou tous pendant la charge.
        drawBeams(canvas, chargeP)

        // 6. L'orbe et son libellé.
        drawCore(canvas, coreR, chargeP)

        // 7. Moitiés avant des anneaux, particules et nœuds de l'avant.
        drawRings(canvas, innerRx, outerRx, ryFactor, front = true, chargeP)
        drawParticles(canvas, 0f, chargeP, back = false)
        for (k in 0 until nodes.size) {
            val i = drawOrder[k]
            if (nodeDepth[i] >= 0f) drawNode(canvas, i, chargeP)
        }

        // 8. Onde de choc à la fin de la charge.
        if (charging && chargeP >= 1f) {
            if (!chargeFired) post { fireCharge() }
            if (shockP > 0f) {
                stroke.color = withAlpha(colors.gradientStart, 1f - shockP)
                stroke.strokeWidth = (3f + 6f * (1f - shockP)) * density
                canvas.drawCircle(cx, cy, coreR + unit * 0.42f * shockP, stroke)
            }
            if (shockP >= 1f) charging = false
        }

        if (looping) {
            // Hors de l'écran (défilement), on vérifie seulement de temps en
            // temps au lieu de redessiner à chaque image.
            if (!charging && !getLocalVisibleRect(visibleRect)) {
                looping = false
                removeCallbacks(resumeCheck)
                postDelayed(resumeCheck, 300L)
            } else postInvalidateOnAnimation()
        }
    }

    private fun layoutNodes(innerRx: Float, outerRx: Float, ryFactor: Float) {
        val innerCount = min(3, nodes.size)
        val outerCount = nodes.size - innerCount
        val cosT = cos(tiltRad)
        val sinT = sin(tiltRad)
        for (i in nodes.indices) {
            val inner = i < innerCount
            val slot = if (inner) i else i - innerCount
            val count = if (inner) innerCount else outerCount
            val base = (2 * PI * slot / max(1, count)).toFloat() + if (inner) 0.6f else 0.15f
            val theta = base + if (inner) innerPhase else outerPhase
            val rx = if (inner) innerRx else outerRx
            val lx = rx * cos(theta)
            val ly = rx * ryFactor * sin(theta)
            nodeX[i] = cx + lx * cosT - ly * sinT
            nodeY[i] = cy + lx * sinT + ly * cosT
            val depth = sin(theta)
            nodeDepth[i] = depth
            nodeScale[i] = 0.70f + 0.30f * (depth + 1f) / 2f
            nodeHalfW[i] = unit * 0.125f * nodeScale[i]
            nodeHalfH[i] = unit * 0.046f * nodeScale[i]
        }
        // Tri par profondeur croissante : l'arrière d'abord.
        for (i in nodes.indices) drawOrder[i] = i
        for (a in 1 until nodes.size) {
            val v = drawOrder[a]
            var b = a - 1
            while (b >= 0 && nodeDepth[drawOrder[b]] > nodeDepth[v]) { drawOrder[b + 1] = drawOrder[b]; b-- }
            drawOrder[b + 1] = v
        }
    }

    private fun drawRings(canvas: Canvas, innerRx: Float, outerRx: Float, ryFactor: Float, front: Boolean, chargeP: Float) {
        canvas.save()
        canvas.rotate(tiltDeg, cx, cy)
        ringPaint.strokeWidth = (if (front) 1.4f else 1f) * density
        for (rx in floatArrayOf(innerRx, outerRx)) {
            oval.set(cx - rx, cy - rx * ryFactor, cx + rx, cy + rx * ryFactor)
            val base = if (front) 0.55f else 0.22f
            ringPaint.color = withAlpha(if (front) colors.gradientStart else colors.border, base + 0.35f * chargeP)
            // Angles écran (y vers le bas) : 0→180° = moitié basse = avant.
            canvas.drawArc(oval, if (front) 0f else 180f, 180f, false, ringPaint)
        }
        canvas.restore()
    }

    private fun drawParticles(canvas: Canvas, step: Float, chargeP: Float, back: Boolean) {
        val cosT = cos(tiltRad)
        val sinT = sin(tiltRad)
        val pull = 1f - 0.85f * chargeP * chargeP
        for (i in 0 until particleCount) {
            if (back && step > 0f) particleAngle[i] += step * particleSpeed[i] * 2f
            val a = particleAngle[i]
            val depth = sin(a)
            if (back != (depth < 0f)) continue
            val r = unit * particleRadius[i] * pull
            val lx = r * cos(a)
            val ly = r * 0.42f * depth
            val x = cx + lx * cosT - ly * sinT
            val y = cy + lx * sinT + ly * cosT
            val twinkle = if (reducedMotion) 0.8f else 0.6f + 0.4f * sin(clock * 1.7f + i)
            fill.color = withAlpha(if (i % 3 == 0) colors.gradientEnd else colors.gradientStart,
                (0.25f + 0.45f * (depth + 1f) / 2f) * twinkle + 0.3f * chargeP)
            canvas.drawCircle(x, y, particleSize[i] * density * (0.8f + 0.4f * (depth + 1f) / 2f), fill)
        }
    }

    private fun drawBeams(canvas: Canvas, chargeP: Float) {
        if (nodes.isEmpty()) return
        beamPaint.strokeWidth = 1.5f * density
        for (i in nodes.indices) {
            val alpha = when {
                chargeP > 0f -> 0.15f + 0.6f * chargeP
                i == selectedIndex -> 0.55f
                else -> 0f
            }
            if (alpha <= 0f) continue
            beamPaint.shader = LinearGradient(nodeX[i], nodeY[i], cx, cy,
                withAlpha(colors.gradientStart, alpha), withAlpha(colors.gradientEnd, alpha * 0.2f), Shader.TileMode.CLAMP)
            canvas.drawLine(nodeX[i], nodeY[i], cx, cy, beamPaint)
        }
        beamPaint.shader = null
    }

    private fun drawCore(canvas: Canvas, coreR: Float, chargeP: Float) {
        canvas.drawCircle(cx, cy, coreR, corePaint)
        // Reflet : la sphère prend du volume sans texture.
        fill.shader = RadialGradient(cx - coreR * 0.35f, cy - coreR * 0.4f, coreR * 0.9f,
            withAlpha(Color.WHITE, 0.38f), Color.TRANSPARENT, Shader.TileMode.CLAMP)
        canvas.drawCircle(cx, cy, coreR, fill)
        fill.shader = null
        stroke.color = withAlpha(Color.WHITE, 0.35f)
        stroke.strokeWidth = 1f * density
        canvas.drawCircle(cx, cy, coreR, stroke)
        if (chargeP > 0f) {
            stroke.color = withAlpha(colors.text, 0.95f)
            stroke.strokeWidth = 3f * density
            stroke.strokeCap = Paint.Cap.ROUND
            oval.set(cx - coreR - 6 * density, cy - coreR - 6 * density, cx + coreR + 6 * density, cy + coreR + 6 * density)
            canvas.drawArc(oval, -90f, 360f * chargeP, false, stroke)
            stroke.strokeCap = Paint.Cap.BUTT
        }
        titlePaint.color = colors.onGradient
        subtitlePaint.color = withAlpha(colors.onGradient, 0.78f)
        val title = if (charging) "ANALYSE" else coreTitle
        val sub = if (charging) "en cours…" else coreSubtitle
        canvas.drawText(title, cx, cy + titlePaint.textSize * 0.18f, titlePaint)
        canvas.drawText(sub, cx, cy + titlePaint.textSize * 0.18f + subtitlePaint.textSize * 1.35f, subtitlePaint)
    }

    private fun drawNode(canvas: Canvas, i: Int, chargeP: Float) {
        val node = nodes[i]
        val s = nodeScale[i]
        val depthAlpha = 0.5f + 0.5f * (nodeDepth[i] + 1f) / 2f
        val hw = nodeHalfW[i]
        val hh = nodeHalfH[i]
        val x = nodeX[i]
        val y = nodeY[i]
        capsule.set(x - hw, y - hh, x + hw, y + hh)
        fill.color = withAlpha(colors.panel, 0.92f)
        canvas.drawRoundRect(capsule, hh, hh, fill)
        val selected = i == selectedIndex
        stroke.strokeWidth = (if (selected) 2f else 1f) * density
        stroke.color = if (selected) colors.gradientStart else withAlpha(colors.border, 0.9f)
        canvas.drawRoundRect(capsule, hh, hh, stroke)

        // Deux logos qui se chevauchent, puis la légende.
        val logoR = hh * 0.72f
        val firstX = capsule.left + hh
        drawLogo(canvas, node.homeLogo, node.home, firstX, y, logoR, depthAlpha)
        drawLogo(canvas, node.awayLogo, node.away, firstX + logoR * 1.45f, y, logoR, depthAlpha)
        captionPaint.textSize = unit * 0.036f * s
        captionPaint.color = withAlpha(if (node.live) colors.live else colors.text, depthAlpha)
        val textLeft = firstX + logoR * 1.45f + logoR + 4 * density
        val textX = (textLeft + capsule.right - hh * 0.5f) / 2f
        canvas.drawText(node.caption, textX, y + captionPaint.textSize * 0.36f, captionPaint)
        if (node.live) {
            val pulse = if (reducedMotion) 1f else 0.55f + 0.45f * sin(clock * 5f)
            fill.color = withAlpha(colors.live, pulse * depthAlpha)
            canvas.drawCircle(capsule.right - hh * 0.35f, capsule.top + hh * 0.35f, 2.6f * density * s, fill)
        }
        if (nodeDepth[i] < 0f && chargeP == 0f) {
            // Voile de profondeur sur l'arrière-plan.
            fill.color = withAlpha(colors.background, 0.35f * (-nodeDepth[i]))
            canvas.drawRoundRect(capsule, hh, hh, fill)
        }
    }

    private fun drawLogo(canvas: Canvas, url: String, name: String, x: Float, y: Float, r: Float, alpha: Float) {
        fill.color = withAlpha(colors.soft, 1f)
        canvas.drawCircle(x, y, r, fill)
        stroke.strokeWidth = 1f * density
        stroke.color = withAlpha(colors.border, 1f)
        canvas.drawCircle(x, y, r, stroke)
        val bitmap = if (url.isNotBlank()) logoProvider(url) else null
        if (bitmap != null && !bitmap.isRecycled && bitmap.width > 0 && bitmap.height > 0) {
            val inset = r * 0.78f
            val ratio = bitmap.width.toFloat() / bitmap.height
            val halfW = if (ratio >= 1f) inset else inset * ratio
            val halfH = if (ratio >= 1f) inset / ratio else inset
            logoRect.set(x - halfW, y - halfH, x + halfW, y + halfH)
            bitmapPaint.alpha = (alpha * 255).toInt()
            canvas.drawBitmap(bitmap, null, logoRect, bitmapPaint)
        } else {
            initialsPaint.textSize = r * 0.85f
            initialsPaint.color = withAlpha(colors.muted, alpha)
            canvas.drawText(initials(name), x, y + initialsPaint.textSize * 0.36f, initialsPaint)
        }
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                downX = event.x
                downY = event.y
                return true
            }
            MotionEvent.ACTION_UP -> {
                if (abs(event.x - downX) > touchSlop || abs(event.y - downY) > touchSlop) return true
                val hit = hitTest(event.x, event.y)
                when {
                    hit == CORE -> performClick()
                    hit >= 0 -> {
                        playSoundEffect(android.view.SoundEffectConstants.CLICK)
                        performHapticFeedback(HapticFeedbackConstants.VIRTUAL_KEY)
                        onNodeTap?.invoke(hit)
                    }
                }
                return true
            }
        }
        return super.onTouchEvent(event)
    }

    /** Avant-plan d'abord, puis l'orbe, puis l'arrière-plan qu'il masque. */
    private fun hitTest(x: Float, y: Float): Int {
        val minHalf = 24 * density
        fun inside(i: Int): Boolean =
            abs(x - nodeX[i]) <= max(nodeHalfW[i], minHalf) && abs(y - nodeY[i]) <= max(nodeHalfH[i], minHalf)
        for (k in nodes.indices.reversed()) {
            val i = drawOrder[k]
            if (nodeDepth[i] >= 0f && inside(i)) return i
        }
        if (hypot(x - cx, y - cy) <= unit * 0.14f + 10 * density) return CORE
        for (k in nodes.indices.reversed()) {
            val i = drawOrder[k]
            if (nodeDepth[i] < 0f && inside(i)) return i
        }
        return NONE
    }

    private companion object {
        const val CORE = -2
        const val NONE = -1
    }
}

/** Anneau 1X2 : trois arcs proportionnels et la part la plus haute au centre. */
internal class OracleRingView(
    context: Context,
    private val shares: FloatArray,
    private val sideColors: IntArray,
    private val trackColor: Int,
    private val textColor: Int,
    private val mutedColor: Int,
    private val caption: String,
) : View(context) {
    private var progress = if (oracleReducedMotion(context)) 1f else 0f
    private var animator: ValueAnimator? = null
    private val density = resources.displayMetrics.density
    private val arcPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.BUTT }
    private val valuePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create("sans-serif-condensed", Typeface.BOLD)
    }
    private val captionPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create("sans-serif", Typeface.NORMAL)
    }
    private val oval = RectF()

    init {
        val best = shares.maxOrNull() ?: 0f
        contentDescription = "Part la plus probable selon les cotes : ${(best * 100).toInt()} %, $caption"
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val size = (148 * density).toInt()
        setMeasuredDimension(resolveSize(size, widthMeasureSpec), resolveSize(size, heightMeasureSpec))
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        if (progress >= 1f) return
        animator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 760L
            interpolator = DecelerateInterpolator(1.6f)
            addUpdateListener { progress = it.animatedValue as Float; invalidate() }
            start()
        }
    }

    override fun onDetachedFromWindow() {
        animator?.cancel()
        animator = null
        progress = 1f
        super.onDetachedFromWindow()
    }

    override fun onDraw(canvas: Canvas) {
        val side = min(width, height).toFloat()
        if (side <= 0f) return
        val thickness = side * 0.11f
        val inset = thickness / 2f + density
        val left = (width - side) / 2f
        val top = (height - side) / 2f
        oval.set(left + inset, top + inset, left + side - inset, top + side - inset)
        arcPaint.strokeWidth = thickness
        arcPaint.color = trackColor
        canvas.drawArc(oval, 0f, 360f, false, arcPaint)
        val total = shares.sum().takeIf { it > 0f } ?: 1f
        val gap = 3f
        var start = -90f
        for (i in shares.indices) {
            val sweep = 360f * shares[i] / total
            val drawn = (sweep - gap).coerceAtLeast(0.5f) * progress
            arcPaint.color = sideColors[i % sideColors.size]
            canvas.drawArc(oval, start + gap / 2f, drawn, false, arcPaint)
            start += sweep
        }
        val best = (shares.maxOrNull() ?: 0f) / total
        valuePaint.color = textColor
        valuePaint.textSize = side * 0.2f
        captionPaint.color = mutedColor
        captionPaint.textSize = side * 0.085f
        val cyText = height / 2f
        canvas.drawText("${(best * 100 * progress).toInt()} %", width / 2f, cyText + valuePaint.textSize * 0.2f, valuePaint)
        canvas.drawText(caption, width / 2f, cyText + valuePaint.textSize * 0.2f + captionPaint.textSize * 1.5f, captionPaint)
    }
}

/**
 * Rail de la ligne du temps : un fil vertical continu et un point par match.
 * En direct, le point est plein et pulse ; à venir, il est creux ; terminé,
 * il s'éteint.
 */
internal class OracleRailView(
    context: Context,
    private val state: Int,
    private val lineColor: Int,
    private val accentColor: Int,
    private val liveColor: Int,
    private val mutedColor: Int,
    private val holeColor: Int,
    private val dotOffsetDp: Float = 22f,
) : View(context) {
    private val density = resources.displayMetrics.density
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private var pulse = 0f
    private var animator: ValueAnimator? = null

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        if (state != STATE_LIVE || oracleReducedMotion(context)) return
        animator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 1400L
            repeatCount = ValueAnimator.INFINITE
            addUpdateListener { pulse = it.animatedValue as Float; invalidate() }
            start()
        }
    }

    override fun onDetachedFromWindow() {
        animator?.cancel()
        animator = null
        super.onDetachedFromWindow()
    }

    override fun onDraw(canvas: Canvas) {
        val x = width / 2f
        val y = dotOffsetDp * density
        paint.style = Paint.Style.FILL
        paint.color = lineColor
        canvas.drawRect(x - density, 0f, x + density, height.toFloat(), paint)
        val r = 5f * density
        when (state) {
            STATE_LIVE -> {
                if (pulse > 0f) {
                    paint.color = withAlpha(liveColor, 0.5f * (1f - pulse))
                    canvas.drawCircle(x, y, r + 7f * density * pulse, paint)
                }
                paint.color = liveColor
                canvas.drawCircle(x, y, r, paint)
            }
            STATE_UPCOMING -> {
                paint.color = holeColor
                canvas.drawCircle(x, y, r + density, paint)
                paint.style = Paint.Style.STROKE
                paint.strokeWidth = 2f * density
                paint.color = accentColor
                canvas.drawCircle(x, y, r - density * 0.5f, paint)
            }
            else -> {
                paint.color = mutedColor
                canvas.drawCircle(x, y, r * 0.75f, paint)
            }
        }
    }

    companion object {
        const val STATE_LIVE = 0
        const val STATE_UPCOMING = 1
        const val STATE_FINISHED = 2
    }
}

/** Barre fine des trois issues, proportionnelle aux probabilités des cotes. */
internal class OracleSplitBar(
    context: Context,
    private val shares: FloatArray,
    private val sideColors: IntArray,
) : View(context) {
    private val density = resources.displayMetrics.density
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val rect = RectF()

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        setMeasuredDimension(MeasureSpec.getSize(widthMeasureSpec), resolveSize((4 * density).toInt(), heightMeasureSpec))
    }

    override fun onDraw(canvas: Canvas) {
        val total = shares.sum().takeIf { it > 0f } ?: return
        val gap = 2f * density
        val usable = width - gap * (shares.size - 1)
        var x = 0f
        val h = height.toFloat()
        for (i in shares.indices) {
            val w = usable * shares[i] / total
            rect.set(x, 0f, x + w, h)
            paint.color = sideColors[i % sideColors.size]
            canvas.drawRoundRect(rect, h / 2f, h / 2f, paint)
            x += w + gap
        }
    }
}

/**
 * Fond du bandeau d'analyse : deux moitiés teintées aux couleurs des camps,
 * séparées par une bande diagonale en dégradé.
 */
internal class OracleHeroDrawable(
    private val panel: Int,
    private val border: Int,
    private val homeColor: Int,
    private val awayColor: Int,
    private val bandStart: Int,
    private val bandEnd: Int,
    private val radius: Float,
) : Drawable() {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val clip = Path()
    private val shape = Path()
    private val box = RectF()

    override fun draw(canvas: Canvas) {
        val w = bounds.width().toFloat()
        val h = bounds.height().toFloat()
        if (w <= 0f || h <= 0f) return
        box.set(0f, 0f, w, h)
        clip.reset()
        clip.addRoundRect(box, radius, radius, Path.Direction.CW)
        canvas.save()
        canvas.clipPath(clip)
        paint.shader = null
        paint.style = Paint.Style.FILL
        paint.color = panel
        canvas.drawRect(box, paint)
        val topSplit = w * 0.60f
        val bottomSplit = w * 0.40f
        val band = w * 0.022f
        paint.shader = LinearGradient(0f, 0f, topSplit, h, withAlpha(homeColor, 0.30f), withAlpha(homeColor, 0.06f), Shader.TileMode.CLAMP)
        shape.reset()
        shape.moveTo(0f, 0f); shape.lineTo(topSplit - band, 0f); shape.lineTo(bottomSplit - band, h); shape.lineTo(0f, h); shape.close()
        canvas.drawPath(shape, paint)
        paint.shader = LinearGradient(w, h, bottomSplit, 0f, withAlpha(awayColor, 0.30f), withAlpha(awayColor, 0.06f), Shader.TileMode.CLAMP)
        shape.reset()
        shape.moveTo(topSplit + band, 0f); shape.lineTo(w, 0f); shape.lineTo(w, h); shape.lineTo(bottomSplit + band, h); shape.close()
        canvas.drawPath(shape, paint)
        paint.shader = LinearGradient(topSplit, 0f, bottomSplit, h, bandStart, bandEnd, Shader.TileMode.CLAMP)
        shape.reset()
        shape.moveTo(topSplit - band * 0.45f, 0f); shape.lineTo(topSplit + band * 0.45f, 0f)
        shape.lineTo(bottomSplit + band * 0.45f, h); shape.lineTo(bottomSplit - band * 0.45f, h); shape.close()
        canvas.drawPath(shape, paint)
        paint.shader = null
        canvas.restore()
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = 1f
        paint.color = border
        box.inset(0.5f, 0.5f)
        canvas.drawRoundRect(box, radius, radius, paint)
    }

    override fun setAlpha(alpha: Int) { paint.alpha = alpha }
    override fun setColorFilter(colorFilter: ColorFilter?) { paint.colorFilter = colorFilter }
    @Suppress("DEPRECATION")
    override fun getOpacity(): Int = PixelFormat.TRANSLUCENT
}
