package com.oracxpred.android

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.view.View
import kotlin.math.max
import kotlin.math.min

/**
 * Vues propres au complément FotMob de la fiche réelle.
 *
 * Elles ne portent aucune donnée par elles-mêmes : l'activité leur passe des
 * listes déjà filtrées et se charge du texte. Le dessin reste ici pour que la
 * fiche garde la même épaisseur de code qu'avant l'ajout.
 */

/** Momentum d'un match : pression domicile au-dessus du centre, extérieure
 *  en dessous. Une valeur positive pousse vers le haut, une valeur négative
 *  vers le bas ; la courbe est découpée en segments pour que le changement
 *  de camp se lise sans interpolation trompeuse. */
class MomentumView(context: Context) : View(context) {

    private val density = resources.displayMetrics.density
    private var points: List<Pair<Float, Float>> = emptyList()

    var homeColor: Int = Color.rgb(142, 224, 74)
    var awayColor: Int = Color.rgb(122, 160, 255)
    var surfaceColor: Int = Color.TRANSPARENT
    var lineColor: Int = Color.rgb(215, 220, 232)

    fun setPoints(values: List<Pair<Float, Float>>) {
        points = values
        if (values.isNotEmpty()) {
            contentDescription = "Momentum minute par minute, ${values.size} relevés entre " +
                "${values.first().first.toInt()} et ${values.last().first.toInt()} minutes"
        }
        invalidate()
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val width = MeasureSpec.getSize(widthMeasureSpec)
        setMeasuredDimension(width, (92 * density).toInt())
    }

    override fun onDraw(canvas: Canvas) {
        val pad = 8f * density
        val left = pad
        val right = width - pad
        val top = pad
        val bottom = height - pad
        val middle = (top + bottom) / 2f
        val half = (bottom - top) / 2f

        if (surfaceColor != Color.TRANSPARENT) {
            val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = surfaceColor }
            canvas.drawRoundRect(RectF(0f, 0f, width.toFloat(), height.toFloat()), 12f * density, 12f * density, paint)
        }

        // Repères verticaux toutes les quinze minutes : une grille discrète,
        // assez pâle pour ne pas concurrencer la courbe.
        val maxMinute = points.lastOrNull()?.first?.coerceAtLeast(1f) ?: 1f
        val grid = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = lineColor
            alpha = 34
            strokeWidth = density
        }
        var tick = 15f
        while (tick < maxMinute) {
            val x = left + (tick / maxMinute) * (right - left)
            canvas.drawLine(x, top, x, bottom, grid)
            tick += 15f
        }

        val center = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = lineColor
            alpha = 120
            strokeWidth = density
            pathEffect = DashPathEffect(floatArrayOf(4f * density, 5f * density), 0f)
        }
        canvas.drawLine(left, middle, right, middle, center)

        if (points.size < 2) return

        val homeFill = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = homeColor; alpha = 58 }
        val awayFill = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = awayColor; alpha = 58 }
        val homeStroke = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = homeColor
            strokeWidth = 2f * density
            style = Paint.Style.STROKE
            strokeCap = Paint.Cap.ROUND
        }
        val awayStroke = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = awayColor
            strokeWidth = 2f * density
            style = Paint.Style.STROKE
            strokeCap = Paint.Cap.ROUND
        }

        fun xOf(minute: Float) = left + (minute / maxMinute) * (right - left)
        fun yOf(value: Float) = middle - (value.coerceIn(-100f, 100f) / 100f) * half

        for (index in 1 until points.size) {
            val (minuteA, valueA) = points[index - 1]
            val (minuteB, valueB) = points[index]
            val xA = xOf(minuteA)
            val xB = xOf(minuteB)
            val homeA = max(valueA, 0f)
            val homeB = max(valueB, 0f)
            val awayA = min(valueA, 0f)
            val awayB = min(valueB, 0f)
            if (homeA > 0f || homeB > 0f) {
                val quad = Path().apply {
                    moveTo(xA, middle)
                    lineTo(xA, yOf(homeA))
                    lineTo(xB, yOf(homeB))
                    lineTo(xB, middle)
                    close()
                }
                canvas.drawPath(quad, homeFill)
                canvas.drawLine(xA, yOf(homeA), xB, yOf(homeB), homeStroke)
            }
            if (awayA < 0f || awayB < 0f) {
                val quad = Path().apply {
                    moveTo(xA, middle)
                    lineTo(xA, yOf(awayA))
                    lineTo(xB, yOf(awayB))
                    lineTo(xB, middle)
                    close()
                }
                canvas.drawPath(quad, awayFill)
                canvas.drawLine(xA, yOf(awayA), xB, yOf(awayB), awayStroke)
            }
        }
    }
}

/** Plan de tir d'une équipe : demi-terrain horizontal, but à droite, un point
 *  par tir. Le rayon suit le xG du tir, donc la surface lue est la surface
 *  attendue, pas un comptage de tirs. */
class ShotMapView(context: Context) : View(context) {

    data class Shot(
        val x: Float,
        val y: Float,
        val xg: Float,
        val goal: Boolean,
        val onTarget: Boolean,
    )

    private val density = resources.displayMetrics.density
    private var shots: List<Shot> = emptyList()

    var pitchColor: Int = Color.rgb(22, 112, 60)
    var markerColor: Int = Color.rgb(198, 245, 110)

    fun setShots(values: List<Shot>) {
        shots = values
        contentDescription = "Plan de tir, ${values.size} tirs"
        invalidate()
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val width = MeasureSpec.getSize(widthMeasureSpec)
        // Le terrain garde ses proportions réelles (105 m sur 68 m).
        setMeasuredDimension(width, (width * 68f / 105f).toInt())
    }

    override fun onDraw(canvas: Canvas) {
        val radius = 12f * density
        val board = RectF(0f, 0f, width.toFloat(), height.toFloat())
        val pitch = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = pitchColor }
        canvas.drawRoundRect(board, radius, radius, pitch)

        canvas.save()
        val clip = Path().apply { addRoundRect(board, radius, radius, Path.Direction.CW) }
        canvas.clipPath(clip)

        val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.WHITE
            alpha = 90
            strokeWidth = density
        }
        fun px(metres: Float) = metres / 105f * width
        fun py(metres: Float) = metres / 68f * height

        // Surface de réparation (16,5 m), surface de but (5,5 m) et point de penalty (11 m).
        canvas.drawRect(px(88.5f), py(13.85f), px(105f), py(54.15f), line)
        canvas.drawRect(px(99.5f), py(24.84f), px(105f), py(43.16f), line)
        canvas.drawCircle(px(94f), py(34f), 2.2f * density, line)
        // But (7,32 m), tracé plus franc.
        val goal = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.WHITE
            alpha = 190
            strokeWidth = 1.6f * density
        }
        canvas.drawLine(px(105f), py(30.34f), px(105f), py(37.66f), goal)

        for (shot in shots) {
            val cx = px(shot.x.coerceIn(0f, 105f))
            val cy = py(shot.y.coerceIn(0f, 68f))
            val r = (2.2f + min(shot.xg, 1.4f) * 5.6f) * density
            if (shot.goal) {
                canvas.drawCircle(cx, cy, r, Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    color = markerColor
                    style = Paint.Style.FILL
                })
                canvas.drawCircle(cx, cy, r, Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    color = Color.argb(150, 10, 40, 10)
                    style = Paint.Style.STROKE
                    strokeWidth = density
                })
            } else if (shot.onTarget) {
                canvas.drawCircle(cx, cy, r, Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    color = Color.WHITE
                    style = Paint.Style.FILL
                })
            } else {
                canvas.drawCircle(cx, cy, r, Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    color = Color.WHITE
                    style = Paint.Style.STROKE
                    strokeWidth = 1.3f * density
                    this.alpha = 200
                })
            }
        }
        canvas.restore()
    }
}
