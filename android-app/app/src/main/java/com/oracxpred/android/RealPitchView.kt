package com.oracxpred.android

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PointF
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import android.text.TextPaint
import android.text.TextUtils
import android.view.View
import java.util.Locale
import kotlin.math.min

/**
 * Terrain de composition dessiné en perspective, sans image ni bibliothèque.
 *
 * Le point de vue reprend la fiche web : le bord haut est plus étroit et
 * légèrement remonté, le bas reste large. Chaque joueur est une pastille
 * numérotée avec son nom dans une pilule sombre ; la note FotMob, quand elle
 * existe, apparaît dans une petite pastille ambre. Un nom ne recouvre jamais
 * une pastille ni un autre nom : il est décalé de part et d'autre, et reste
 * absent dans les zones trop denses, où le numéro et la liste suffisent.
 */
class RealPitchView(context: Context) : View(context) {

    data class Player(
        val number: String,
        val name: String,
        val short: String,
        val x: Float,
        val y: Float,
        val rating: String?
    )

    data class Team(
        val side: String,
        val name: String,
        val formation: String,
        val players: List<Player>
    )

    var homeTeam: Team? = null
        set(value) {
            field = value
            refreshDescription()
            invalidate()
        }

    var awayTeam: Team? = null
        set(value) {
            field = value
            refreshDescription()
            invalidate()
        }

    private val density = resources.displayMetrics.density
    private val scaled = resources.configuration.fontScale * density

    private fun dp(value: Float): Float = value * density

    private val homeFill = Color.rgb(142, 224, 74)
    private val homeInk = Color.rgb(15, 42, 18)
    private val awayFill = Color.rgb(122, 160, 255)
    private val awayInk = Color.rgb(16, 26, 51)
    private val turfTop = Color.rgb(30, 138, 76)
    private val turfBottom = Color.rgb(18, 98, 52)
    private val lineColor = Color.argb(104, 255, 255, 255)
    private val labelFill = Color.argb(196, 6, 20, 9)
    private val ratingFill = Color.rgb(245, 181, 68)
    private val ratingInk = Color.rgb(46, 28, 4)

    private val turfPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val stripePaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val glossPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val linePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = dp(1.2f)
        color = lineColor
    }
    private val shadowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.argb(72, 0, 0, 0)
    }
    private val chipPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = dp(1.4f)
    }
    private val labelPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = labelFill }
    private val numberPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create(Typeface.SANS_SERIF, Typeface.BOLD)
    }
    private val namePaint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
        typeface = Typeface.create(Typeface.SANS_SERIF, Typeface.BOLD)
        color = Color.WHITE
        textSize = 7.4f * scaled
    }
    private val ratingPaint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create(Typeface.SANS_SERIF, Typeface.BOLD)
    }
    private val clipPath = Path()
    private val boardPath = Path()
    private val bandPath = Path()
    private val ovalRect = RectF()
    private val labelRect = RectF()
    private val placedLabels = ArrayList<RectF>(24)

    private var viewWidth = 0f
    private var viewHeight = 0f

    // Fractions de la hauteur du terrain, pas des dp.
    private val topInset = 0.055f
    private val bottomInset = 0.02f
    private val sideInset = 0.012f

    init {
        isClickable = false
        importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_YES
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val width = MeasureSpec.getSize(widthMeasureSpec)
        // Un terrain plus haut que large laisse respirer les noms des deux
        // équipes, sans rendre la carte interminable.
        val target = (width * 1.22f).toInt().coerceIn(dp(270f).toInt(), dp(440f).toInt())
        setMeasuredDimension(width, resolveSize(target, heightMeasureSpec))
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        viewWidth = w.toFloat()
        viewHeight = h.toFloat()
        clipPath.reset()
        clipPath.addRoundRect(
            RectF(0f, 0f, viewWidth, viewHeight),
            dp(14f), dp(14f), Path.Direction.CW
        )
    }

    private fun refreshDescription() {
        val home = homeTeam
        val away = awayTeam
        contentDescription = when {
            home != null && away != null ->
                "Terrain de composition : ${home.name} ${home.formation}, face à ${away.name} ${away.formation}"
            home != null -> "Terrain de composition : ${home.name}"
            away != null -> "Terrain de composition : ${away.name}"
            else -> "Terrain de composition"
        }
    }

    /** y : 0 en haut du terrain, 1 en bas ; x : 0 à gauche, 1 à droite. */
    private fun project(x: Float, y: Float): PointF {
        val usable = viewHeight * (1f - topInset - bottomInset)
        val screenY = viewHeight * topInset + y * usable
        // Le bord haut est plus étroit : c'est la perspective du plateau.
        val scale = 1f - 0.135f * y
        val inner = viewWidth * (1f - 2f * sideInset)
        return PointF(viewWidth / 2f + (x - 0.5f) * inner * scale, screenY)
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        if (viewWidth <= 0f || viewHeight <= 0f) return
        canvas.save()
        canvas.clipPath(clipPath)
        drawBoard(canvas)
        drawMarkings(canvas)
        drawPlayers(canvas)
        canvas.restore()
    }

    private fun drawBoard(canvas: Canvas) {
        val topLeft = project(0f, 0f)
        val topRight = project(1f, 0f)
        val bottomRight = project(1f, 1f)
        val bottomLeft = project(0f, 1f)

        // Ombre portée sous le plateau, puis la pelouse elle-même.
        boardPath.reset()
        boardPath.moveTo(topLeft.x + dp(2f), topLeft.y + dp(3f))
        boardPath.lineTo(topRight.x + dp(2f), topRight.y + dp(3f))
        boardPath.lineTo(bottomRight.x + dp(1f), bottomRight.y + dp(3f))
        boardPath.lineTo(bottomLeft.x + dp(1f), bottomLeft.y + dp(3f))
        boardPath.close()
        canvas.drawPath(boardPath, shadowPaint)

        turfPaint.shader = LinearGradient(
            0f, topLeft.y, 0f, bottomLeft.y,
            turfTop, turfBottom, Shader.TileMode.CLAMP
        )
        boardPath.reset()
        boardPath.moveTo(topLeft.x, topLeft.y)
        boardPath.lineTo(topRight.x, topRight.y)
        boardPath.lineTo(bottomRight.x, bottomRight.y)
        boardPath.lineTo(bottomLeft.x, bottomLeft.y)
        boardPath.close()
        canvas.drawPath(boardPath, turfPaint)

        // Bandes de tonte, coupées dans la même projection.
        canvas.save()
        canvas.clipPath(boardPath)
        stripePaint.color = Color.argb(16, 255, 255, 255)
        for (band in 0 until 12 step 2) {
            val y0 = band / 12f
            val y1 = (band + 1) / 12f
            bandPath.reset()
            val a = project(0f, y0)
            val b = project(1f, y0)
            val c = project(1f, y1)
            val d = project(0f, y1)
            bandPath.moveTo(a.x, a.y)
            bandPath.lineTo(b.x, b.y)
            bandPath.lineTo(c.x, c.y)
            bandPath.lineTo(d.x, d.y)
            bandPath.close()
            canvas.drawPath(bandPath, stripePaint)
        }
        // Léger vernis sombre en haut pour donner la profondeur du plateau.
        glossPaint.shader = LinearGradient(
            0f, topLeft.y, 0f, bottomLeft.y,
            Color.argb(46, 0, 0, 0), Color.TRANSPARENT, Shader.TileMode.CLAMP
        )
        canvas.drawRect(0f, 0f, viewWidth, viewHeight * 0.36f, glossPaint)
        canvas.restore()
    }

    private fun drawMarkings(canvas: Canvas) {
        val inset = 0.035f
        // Limite du terrain, dans la projection.
        drawQuad(canvas, inset, 1f - inset, inset, 1f - inset)

        // Ligne médiane.
        val midLeft = project(inset, 0.5f)
        val midRight = project(1f - inset, 0.5f)
        canvas.drawLine(midLeft.x, midLeft.y, midRight.x, midRight.y, linePaint)

        // Rond central, légèrement aplati par la perspective.
        val center = project(0.5f, 0.5f)
        val usable = viewHeight * (1f - topInset - bottomInset)
        ovalRect.set(
            center.x - viewWidth * 0.13f,
            center.y - usable * 0.105f,
            center.x + viewWidth * 0.13f,
            center.y + usable * 0.105f
        )
        canvas.drawOval(ovalRect, linePaint)
        linePaint.style = Paint.Style.FILL
        canvas.drawCircle(center.x, center.y, dp(1.6f), linePaint)
        linePaint.style = Paint.Style.STROKE

        // Surfaces de réparation et petits rectangles de but.
        for (top in listOf(true, false)) {
            val edge = if (top) inset else 1f - inset
            val boxY = if (top) 0.175f else 0.825f
            drawQuad(canvas, 0.22f, 0.78f, edge, boxY)
            val smallY = if (top) 0.085f else 0.915f
            drawQuad(canvas, 0.365f, 0.635f, edge, smallY)
            val spot = project(0.5f, if (top) 0.115f else 0.885f)
            linePaint.style = Paint.Style.FILL
            canvas.drawCircle(spot.x, spot.y, dp(1.4f), linePaint)
            linePaint.style = Paint.Style.STROKE
        }

        // Bouche de but : un trait plus épais derrière chaque ligne.
        linePaint.strokeWidth = dp(3f)
        linePaint.color = Color.argb(150, 245, 250, 255)
        val goalTopL = project(0.43f, inset)
        val goalTopR = project(0.57f, inset)
        canvas.drawLine(goalTopL.x, goalTopL.y, goalTopR.x, goalTopR.y, linePaint)
        val goalBottomL = project(0.43f, 1f - inset)
        val goalBottomR = project(0.57f, 1f - inset)
        canvas.drawLine(goalBottomL.x, goalBottomL.y, goalBottomR.x, goalBottomR.y, linePaint)
        linePaint.strokeWidth = dp(1.2f)
        linePaint.color = lineColor
    }

    private fun drawQuad(canvas: Canvas, x0: Float, x1: Float, y0: Float, y1: Float) {
        val a = project(x0, y0)
        val b = project(x1, y0)
        val c = project(x1, y1)
        val d = project(x0, y1)
        boardPath.reset()
        boardPath.moveTo(a.x, a.y)
        boardPath.lineTo(b.x, b.y)
        boardPath.lineTo(c.x, c.y)
        boardPath.lineTo(d.x, d.y)
        boardPath.close()
        canvas.drawPath(boardPath, linePaint)
    }

    /** Pastilles, numéros, notes puis noms : les noms passent au-dessus. */
    private fun drawPlayers(canvas: Canvas) {
        val teams = listOfNotNull(homeTeam, awayTeam)
        if (teams.isEmpty()) return
        val radius = min(dp(11f), viewWidth * 0.033f)
        val anchors = ArrayList<Triple<Player, PointF, Boolean>>(22)
        val chips = ArrayList<RectF>(22)
        placedLabels.clear()

        for (team in teams) {
            for (player in team.players) {
                val position = project(player.x / 100f, player.y / 100f)
                val home = team.side == "home"
                drawPlayer(canvas, player, position, radius, home)
                // Surface réservée autour de chaque joueur : un nom posé plus
                // tard ne doit jamais mordre sur une pastille voisine ni sur
                // la note ambre, qui déborde en haut à droite.
                val pad = radius + dp(1.2f)
                val badgeReach = radius * 1.44f
                val rated = player.rating?.trim()?.replace(',', '.')?.toDoubleOrNull()?.let { it > 0 } == true
                chips.add(
                    RectF(
                        position.x - pad,
                        position.y - if (rated) maxOf(pad, badgeReach) else pad,
                        position.x + if (rated) maxOf(pad, badgeReach) else pad,
                        position.y + pad
                    )
                )
                anchors.add(Triple(player, position, home))
            }
        }

        // Homonymes : l'initiale suffit presque toujours ; quand deux joueurs
        // partagent même initiale et même nom (deux « A. Rodríguez »), trois
        // lettres du prénom tranchent sans allonger la pilule.
        val shorts = anchors.map { it.first.label() }
        val shortCount = shorts.groupingBy { it }.eachCount()
        val initials = anchors.indices.map { index ->
            val base = shorts[index]
            if ((shortCount[base] ?: 0) > 1) anchors[index].first.initialed(base) else base
        }
        val initialCount = initials.groupingBy { it }.eachCount()
        val names = anchors.indices.map { index ->
            val ini = initials[index]
            if ((initialCount[ini] ?: 0) > 1) anchors[index].first.abbreviated(shorts[index]) else ini
        }
        // Les joueurs du haut choisissent leur place en premier : la lecture
        // du terrain va de l'attaque adverse vers la défense.
        for (index in anchors.indices.sortedBy { anchors[it].second.y }) {
            val (_, position, _) = anchors[index]
            drawName(canvas, names[index], position, radius, chips, index)
        }
    }

    private fun drawPlayer(canvas: Canvas, player: Player, position: PointF, radius: Float, home: Boolean) {
        // Ombre au sol, puis la pastille avec un dégradé radial.
        canvas.drawOval(
            RectF(
                position.x - radius * 0.92f, position.y + radius * 0.72f,
                position.x + radius * 0.92f, position.y + radius * 1.28f
            ),
            shadowPaint
        )
        val fill = if (home) homeFill else awayFill
        val ink = if (home) homeInk else awayInk
        chipPaint.shader = RadialGradient(
            position.x - radius * 0.35f, position.y - radius * 0.42f, radius * 1.7f,
            intArrayOf(lighten(fill), fill), null, Shader.TileMode.CLAMP
        )
        canvas.drawCircle(position.x, position.y, radius, chipPaint)
        chipPaint.shader = null
        ringPaint.color = Color.argb(170, 255, 255, 255)
        canvas.drawCircle(position.x, position.y, radius - dp(0.4f), ringPaint)

        numberPaint.color = ink
        numberPaint.textSize = radius * 0.98f
        val metrics = numberPaint.fontMetrics
        val baseline = position.y - (metrics.ascent + metrics.descent) / 2f
        val number = player.number.ifBlank { player.name.take(1).uppercase(Locale.FRENCH) }
        canvas.drawText(number, position.x, baseline, numberPaint)

        val note = player.rating?.trim()?.replace(',', '.')?.toDoubleOrNull()
        if (note != null && note > 0) {
            val badge = radius * 0.62f
            val bx = position.x + radius * 0.82f
            val by = position.y - radius * 0.82f
            chipPaint.color = ratingFill
            chipPaint.shader = null
            canvas.drawCircle(bx, by, badge, chipPaint)
            ratingPaint.textSize = badge * 1.02f
            ratingPaint.color = ratingInk
            val m = ratingPaint.fontMetrics
            val rating = if (note % 1.0 == 0.0) note.toInt().toString() else String.format(Locale.US, "%.1f", note)
            canvas.drawText(rating, bx, by - (m.ascent + m.descent) / 2f, ratingPaint)
        }
    }

    private fun drawName(
        canvas: Canvas,
        text: String,
        position: PointF,
        radius: Float,
        chips: List<RectF>,
        own: Int
    ) {
        if (text.isEmpty()) return
        val maxWidth = min(viewWidth * 0.24f, dp(76f))
        val shown = TextUtils.ellipsize(text, namePaint, maxWidth, TextUtils.TruncateAt.END).toString()
        val textWidth = namePaint.measureText(shown)
        val pillWidth = textWidth + dp(7f)
        val height = namePaint.textSize + dp(4.2f)

        // Dessous puis dessus, en glissant de part et d'autre : le premier
        // emplacement libre est retenu. La pastille du joueur lui-même ne
        // compte pas, sinon aucun nom ne pourrait jamais se poser.
        val gap = radius + dp(1.2f)
        val shifts = floatArrayOf(0f, -0.28f, 0.28f, -0.56f, 0.56f, -0.84f, 0.84f)
        var chosen: RectF? = null
        for (above in booleanArrayOf(false, true)) {
            val base = if (above) position.y - gap - height else position.y + gap
            for (shift in shifts) {
                val left = (position.x - pillWidth / 2f + shift * pillWidth)
                    .coerceIn(dp(2f), viewWidth - pillWidth - dp(2f))
                val top = base.coerceIn(dp(2f), viewHeight - height - dp(2f))
                val rect = RectF(left, top, left + pillWidth, top + height)
                val free = placedLabels.none { RectF.intersects(it, rect) } &&
                    chips.withIndex().none { (index, chip) ->
                        index != own && RectF.intersects(chip, rect)
                    }
                if (free) {
                    chosen = rect
                    break
                }
            }
            if (chosen != null) break
        }
        // Zone trop dense : le numéro reste lisible et la liste donne le nom.
        val rect = chosen ?: return
        placedLabels.add(RectF(rect))

        canvas.drawRoundRect(rect, height / 2f, height / 2f, labelPaint)
        val baseline = rect.top + height / 2f - (namePaint.ascent() + namePaint.descent()) / 2f
        namePaint.textAlign = Paint.Align.LEFT
        canvas.drawText(shown, rect.left + dp(3.5f), baseline, namePaint)
        namePaint.textAlign = Paint.Align.CENTER
    }

    /** Nom court ; à défaut, le dernier mot du nom complet. */
    private fun Player.label(): String = short.trim().ifBlank {
        name.trim().split(" ").lastOrNull().orEmpty().ifBlank { name.trim() }
    }

    /** Deux homonymes sur le terrain reçoivent leur initiale : « A. Rodríguez ». */
    private fun Player.initialed(short: String): String {
        val initial = name.trim().firstOrNull()?.uppercaseChar()?.toString().orEmpty()
        return if (initial.isEmpty()) short else "$initial. $short"
    }

    /** Même initiale chez deux joueurs : trois lettres du prénom (« Adr. »). */
    private fun Player.abbreviated(short: String): String {
        val first = name.trim().split(" ").firstOrNull().orEmpty().take(3)
        val lead = first.replaceFirstChar { it.uppercaseChar() }
        return if (lead.isEmpty()) short else "$lead. $short"
    }

    private fun lighten(color: Int): Int = Color.rgb(
        min(255, Color.red(color) + 34),
        min(255, Color.green(color) + 34),
        min(255, Color.blue(color) + 34)
    )
}
