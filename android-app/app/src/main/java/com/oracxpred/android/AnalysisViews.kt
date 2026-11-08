package com.oracxpred.android

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Typeface
import android.view.View
import android.view.animation.DecelerateInterpolator
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/**
 * Une ligne de la preuve Pitch Oracle : marché, cote réelle, probabilité
 * estimée et écart mesuré par rapport au prix du bookmaker.
 */
internal data class PitchEdge(
    val name: String,
    val odds: String,
    val probability: String,
    val margin: String,
)

/**
 * Échantillon de tracé pour la légende du radar : la couleur seule ne suffit
 * pas, le style de ligne (plein ou pointillé) doit être visible.
 */
internal class LegendLineView(
    context: Context,
    private val lineColor: Int,
    dashed: Boolean,
) : View(context) {

    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = dp(2.5f)
        strokeCap = Paint.Cap.ROUND
        color = lineColor
        if (dashed) pathEffect = android.graphics.DashPathEffect(floatArrayOf(dp(5f), dp(4f)), 0f)
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        setMeasuredDimension(
            resolveSize(dp(22f).toInt(), widthMeasureSpec),
            resolveSize(dp(10f).toInt(), heightMeasureSpec)
        )
    }

    override fun onDraw(canvas: Canvas) {
        val y = height / 2f
        canvas.drawLine(dp(1f), y, width - dp(1f), y, paint)
    }

    private fun dp(value: Float): Float = value * resources.displayMetrics.density
}

/**
 * Anneau de confiance du verdict : la probabilité du conseil en un coup d'œil.
 * Dessiné à la main pour rester léger et suivre le thème clair/sombre.
 */
internal class ConfidenceRingView(
    context: Context,
    percentage: Float,
    private val accent: Int,
    private val track: Int,
    private val textColor: Int,
) : View(context) {

    private val clamped = percentage.coerceIn(0f, 100f)
    private var progress = 0f

    private val stroke = dp(6f)
    private val arcBounds = RectF()
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = stroke; strokeCap = Paint.Cap.ROUND }
    private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = textColor
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
        textSize = dp(17f)
    }

    init {
        paint.isDither = true
        contentDescription = "Probabilité estimée : ${clamped.toInt()} pour cent"
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        if (progress > 0f) return
        ValueAnimator.ofFloat(0f, clamped).apply {
            duration = 900L
            interpolator = DecelerateInterpolator()
            addUpdateListener {
                progress = it.animatedValue as Float
                invalidate()
            }
            start()
        }
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val size = dp(64f).toInt()
        setMeasuredDimension(resolveSize(size, widthMeasureSpec), resolveSize(size, heightMeasureSpec))
    }

    override fun onDraw(canvas: Canvas) {
        val inset = stroke / 2f + dp(1f)
        arcBounds.set(inset, inset, width - inset, height - inset)
        paint.color = track
        canvas.drawArc(arcBounds, 0f, 360f, false, paint)
        paint.color = accent
        canvas.drawArc(arcBounds, -90f, 360f * (progress / 100f), false, paint)
        val centerX = width / 2f
        val centerY = height / 2f - (textPaint.descent() + textPaint.ascent()) / 2f
        canvas.drawText("${clamped.toInt()}%", centerX, centerY, textPaint)
    }

    private fun dp(value: Float): Float = value * resources.displayMetrics.density
}

/**
 * Profil de force des deux équipes, construit uniquement à partir des indices
 * déjà calculés par les modèles (même échelle 0-100 que la page du site).
 */
internal class RadarChartView(
    context: Context,
    private val axes: List<String>,
    private val home: FloatArray,
    private val away: FloatArray,
    private val homeColor: Int,
    private val awayColor: Int,
    private val gridColor: Int,
    private val labelColor: Int,
) : View(context) {

    private val gridPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = dp(1f); color = gridColor }
    private val homePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = dp(2f); color = homeColor }
    private val awayPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = dp(2f)
        color = awayColor
        // Le tracé pointillé distingue l'équipe extérieur même sans percevoir
        // la couleur : deux séries ne doivent jamais dépendre d'une seule teinte.
        pathEffect = android.graphics.DashPathEffect(floatArrayOf(dp(6f), dp(4f)), 0f)
    }
    private val homeFill = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL; color = withAlpha(homeColor, 56) }
    private val awayFill = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL; color = withAlpha(awayColor, 42) }
    private val labelPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = labelColor
        textSize = dp(9.5f)
        typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
    }
    private var revealed = 0f

    init {
        contentDescription = "Profil comparatif des deux équipes sur ${axes.size} indicateurs"
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        if (revealed > 0f) return
        ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 850L
            interpolator = DecelerateInterpolator()
            addUpdateListener {
                revealed = it.animatedValue as Float
                invalidate()
            }
            start()
        }
    }

    override fun onDraw(canvas: Canvas) {
        if (axes.size < 3) return
        val radius = min(width, height) / 2f - dp(30f)
        val cx = width / 2f
        val cy = height / 2f

        for (level in 1..4) {
            val path = polygonPath(cx, cy, radius * level / 4f, 1f)
            canvas.drawPath(path, gridPaint)
        }
        for (index in axes.indices) {
            val x = cx + cos(angleOf(index)) * radius
            val y = cy + sin(angleOf(index)) * radius
            canvas.drawLine(cx, cy, x, y, gridPaint)
        }

        drawSeries(canvas, cx, cy, radius, home, homeFill, homePaint)
        drawSeries(canvas, cx, cy, radius, away, awayFill, awayPaint)

        axes.forEachIndexed { index, labelName ->
            val angle = angleOf(index)
            val x = cx + cos(angle) * (radius + dp(16f))
            val y = cy + sin(angle) * (radius + dp(16f)) + dp(3f)
            labelPaint.textAlign = when {
                cos(angle) > 0.35 -> Paint.Align.LEFT
                cos(angle) < -0.35 -> Paint.Align.RIGHT
                else -> Paint.Align.CENTER
            }
            canvas.drawText(labelName, x, y, labelPaint)
        }
    }

    private fun drawSeries(canvas: Canvas, cx: Float, cy: Float, radius: Float, values: FloatArray, fill: Paint, stroke: Paint) {
        if (values.isEmpty()) return
        val path = polygonPath(cx, cy, radius, revealed, values)
        canvas.drawPath(path, fill)
        canvas.drawPath(path, stroke)
    }

    private fun polygonPath(cx: Float, cy: Float, radius: Float, scale: Float, values: FloatArray? = null): Path {
        val path = Path()
        axes.indices.forEach { index ->
            val ratio = ((values?.getOrNull(index) ?: 100f) / 100f).coerceIn(0f, 1f) * scale
            val x = cx + cos(angleOf(index)) * radius * ratio
            val y = cy + sin(angleOf(index)) * radius * ratio
            if (index == 0) path.moveTo(x, y) else path.lineTo(x, y)
        }
        path.close()
        return path
    }

    private fun angleOf(index: Int): Float = (-Math.PI / 2 + 2 * Math.PI * index / axes.size).toFloat()

    private fun withAlpha(color: Int, alpha: Int): Int = Color.argb(alpha, Color.red(color), Color.green(color), Color.blue(color))

    private fun dp(value: Float): Float = value * resources.displayMetrics.density
}

/** Courbe historique des buts marqués et encaissés par match. */
internal class HistoryLineChartView(
    context: Context,
    private val scored: List<Float>,
    private val conceded: List<Float>,
    private val scoredColor: Int,
    private val concededColor: Int,
    private val gridColor: Int,
) : View(context) {

    private val grid = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = gridColor
        strokeWidth = dp(1f)
    }
    private val scoredPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = scoredColor
        style = Paint.Style.STROKE
        strokeWidth = dp(2.5f)
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val concededPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = concededColor
        style = Paint.Style.STROKE
        strokeWidth = dp(2.5f)
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
        pathEffect = android.graphics.DashPathEffect(floatArrayOf(dp(5f), dp(4f)), 0f)
    }
    private val dot = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }

    init {
        contentDescription = "Courbe historique : buts marqués et encaissés sur ${min(scored.size, conceded.size)} matchs"
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        setMeasuredDimension(
            resolveSize(dp(116f).toInt(), widthMeasureSpec),
            resolveSize(dp(112f).toInt(), heightMeasureSpec)
        )
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val count = min(scored.size, conceded.size)
        if (count < 2) return
        val left = dp(8f)
        val right = width - dp(8f)
        val top = dp(8f)
        val bottom = height - dp(9f)
        canvas.drawLine(left, top, right, top, grid)
        canvas.drawLine(left, (top + bottom) / 2f, right, (top + bottom) / 2f, grid)
        canvas.drawLine(left, bottom, right, bottom, grid)
        val maxGoals = max(1f, (scored.take(count) + conceded.take(count)).maxOrNull() ?: 1f)

        fun drawSeries(values: List<Float>, paint: Paint) {
            val path = Path()
            val points = (0 until count).map { index ->
                val x = left + (right - left) * index / (count - 1).toFloat()
                val y = bottom - (bottom - top) * values[index].coerceAtLeast(0f) / maxGoals
                x to y
            }
            points.forEachIndexed { index, (x, y) ->
                if (index == 0) path.moveTo(x, y) else path.lineTo(x, y)
            }
            canvas.drawPath(path, paint)
            dot.color = paint.color
            points.forEach { (x, y) -> canvas.drawCircle(x, y, dp(2.5f), dot) }
        }
        drawSeries(scored, scoredPaint)
        drawSeries(conceded, concededPaint)
    }

    private fun dp(value: Float): Float = value * resources.displayMetrics.density
}
