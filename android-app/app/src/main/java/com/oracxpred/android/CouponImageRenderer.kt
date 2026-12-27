package com.oracxpred.android

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import org.json.JSONArray
import org.json.JSONObject
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.text.SimpleDateFormat
import java.time.Instant
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.util.Date
import java.util.Locale

/**
 * Reproduit la maquette « LUNA ✦ ORACXPRED » utilisée par la page coupon du site.
 *
 * Le rendu est volontairement identique pour les coupons et pour les images
 * générées depuis la page match : 1080 px de large, en-tête dégradé, cartes
 * blanches, logos des équipes et de la compétition, cotes 1X2 et signature.
 */
internal object CouponImageRenderer {
    private const val WIDTH = 1080f
    private const val ROW_HEIGHT = 174f
    private const val HEADER_HEIGHT = 330f
    private const val FOOTER_HEIGHT = 108f
    private const val CARD_TOP = 266f
    private const val CARD_HEIGHT = 154f

    private val BG = 0xFFF3F4FB.toInt()
    private val OUTER_CARD = 0xFFFFFFFF.toInt()
    private val OUTER_STROKE = 0xFFE5E7F0.toInt()
    private val CARD = 0xFFF8F8FC.toInt()
    private val CARD_STROKE = 0xFFE9EAF3.toInt()
    private val INK = 0xFF303954.toInt()
    private val MUTED = 0xFF7B8498.toInt()
    private val ODD_MUTED = 0xFF707B91.toInt()
    private val BLUE = 0xFF596BD2.toInt()
    private val RIGHT_BLUE = 0xFF5364C9.toInt()
    private val WHITE = 0xFFFFFFFF.toInt()

    fun render(data: JSONObject, logos: Map<String, Bitmap> = emptyMap()): Bitmap {
        val picks = data.optJSONArray("picks") ?: JSONArray()
        val pesCoupon = picks.length() > 0 &&
            (0 until picks.length()).all { picks.optJSONObject(it)?.optBoolean("is_pes") == true }
        val segaCoupon = picks.length() > 0 &&
            (0 until picks.length()).all { picks.optJSONObject(it)?.optBoolean("is_sega") == true }
        val height = (HEADER_HEIGHT + picks.length() * ROW_HEIGHT + FOOTER_HEIGHT).toInt().coerceAtLeast(438)
        val bitmap = Bitmap.createBitmap(WIDTH.toInt(), height, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bitmap)
        canvas.drawColor(BG)

        // Carte extérieure blanche et en-tête dégradé, comme sur le site.
        val outer = RectF(28f, 26f, WIDTH - 28f, height - 26f)
        canvas.drawRoundRect(outer, 28f, 28f, fill(OUTER_CARD))
        canvas.drawRoundRect(outer, 28f, 28f, stroke(OUTER_STROKE, 2f))

        val header = RectF(32f, 30f, WIDTH - 32f, 240f)
        val gradient = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            shader = LinearGradient(
                32f, 28f, WIDTH - 32f, 236f,
                if (segaCoupon) 0xFF007DF3.toInt() else 0xFF667EEA.toInt(),
                if (segaCoupon) 0xFF0057B8.toInt() else 0xFF764BA2.toInt(),
                Shader.TileMode.CLAMP
            )
        }
        canvas.drawRoundRect(header, 24f, 24f, gradient)
        canvas.drawCircle(946f, 110f, 126f, fill(0x1FFFFFFF))
        canvas.drawCircle(1020f, 48f, 75f, fill(0x1FFFFFFF))

        canvas.drawText("LUNA  ✦  ORACXPRED", 66f, 78f, paint(24f, WHITE, true))
        canvas.drawText("COUPON DE MATCHS · PRÉDICTIONS IA", 66f, 111f, paint(15f, 0xFFE9E9FF.toInt(), true))
        canvas.drawText("VOTRE SÉLECTION", 66f, 166f, paint(34f, WHITE, true))
        canvas.drawText(generatedLabel(data), 66f, 204f, paint(15f, 0xFFF1EFFF.toInt()))
        drawEllipsized(
            canvas,
            if (segaCoupon) "Probabilités du modèle SEGA · cotes du flux"
            else if (pesCoupon) "Probabilités Solana PES · cotes du flux"
            else "Modèles · ${modelNames(data, picks)}",
            66f, 226f, 690f,
            paint(11f, 0xFFE9E9FF.toInt())
        )

        val oddsPendingLine = (0 until picks.length()).any {
            picks.optJSONObject(it)?.optString("bookmaker_market_status") == "line_required"
        }
        val realTotal = realTotal(data, picks)
        val oddsBox = RectF(788f, 72f, 992f, 164f)
        canvas.drawRoundRect(oddsBox, 17f, 17f, fill(0x2BFFFFFF))
        canvas.drawRoundRect(oddsBox, 17f, 17f, stroke(0x51FFFFFF, 2f))
        canvas.drawText(
            if (segaCoupon || pesCoupon) "COTE FLUX COMBINÉE" else "COTE RÉELLE COMBINÉE",
            810f, 105f, paint(13f, 0xFFF1EFFF.toInt(), true)
        )
        when {
            realTotal != null -> canvas.drawText("× ${decimal2(realTotal)}", 810f, 143f, paint(29f, WHITE, true))
            oddsPendingLine -> canvas.drawText("LIGNE À PRÉCISER", 810f, 143f, paint(17f, WHITE, true))
            else -> canvas.drawText("—", 810f, 143f, paint(29f, WHITE, true))
        }

        var top = CARD_TOP
        for (i in 0 until picks.length()) {
            val pick = picks.optJSONObject(i) ?: continue
            drawPick(canvas, pick, i, top, logos)
            top += ROW_HEIGHT
        }

        drawFooter(canvas, height, logos["signature"], pesCoupon, segaCoupon)
        return bitmap
    }

    private fun drawPick(canvas: Canvas, pick: JSONObject, index: Int, top: Float, logos: Map<String, Bitmap>) {
        val card = RectF(52f, top, WIDTH - 52f, top + CARD_HEIGHT)
        canvas.drawRoundRect(card, 17f, 17f, fill(CARD))
        canvas.drawRoundRect(card, 17f, 17f, stroke(CARD_STROKE, 2f))

        val league = pick.optString("league").ifBlank { "Football virtuel" }
        drawLeagueLogo(canvas, logos["league_logo:$index"], 68f, top + 13f, 22f, league)
        val kickoff = pick.optString("kickoff").takeIf { it.isNotBlank() && it != "null" }
        val leagueLine = league.uppercase(Locale.FRENCH) + if (kickoff != null) "  ·  $kickoff" else ""
        drawEllipsized(canvas, leagueLine, 98f, top + 30f, 850f, paint(13f, MUTED, true))

        val home = pick.optString("home").ifBlank { "Équipe domicile" }
        val away = pick.optString("away").ifBlank { "Équipe extérieur" }
        drawTeamLogo(canvas, logos["home_logo:$index"], 93f, top + 66f, home)
        drawTeamLogo(canvas, logos["away_logo:$index"], 568f, top + 66f, away)
        drawEllipsized(canvas, home, 118f, top + 73f, 405f, paint(21f, INK, true))
        canvas.drawText("VS", 530f, top + 73f, paint(21f, INK, true).apply { textAlign = Paint.Align.CENTER })
        drawEllipsized(canvas, away, 590f, top + 73f, 390f, paint(21f, INK, true))

        val market = pick.optString("market").ifBlank { "Marché" }
        val selection = pick.optString("selection").ifBlank { "Sélection" }
        val line = pick.opt("line")?.toString()?.takeIf { it != "null" && it.isNotBlank() }
        val selectedLine = if (line != null && market.lowercase(Locale.ROOT).contains("handicap")) {
            val numeric = line.replace(',', '.').toDoubleOrNull()
            val prefix = if (numeric != null && numeric > 0) "+" else ""
            val bare = "(${prefix}${numeric?.let(::number) ?: line})"
            // La sélection du serveur peut déjà porter la ligne : ne pas l'écrire deux fois.
            if (selection.contains(bare) || selection.contains(bare.replace('.', ','))) "" else " $bare"
        } else ""
        drawEllipsized(
            canvas,
            "$market  ·  $selection$selectedLine",
            76f, top + 106f, 900f,
            paint(14f, BLUE, true)
        )

        val indicator = pick.optString("bookmaker_market_indicator")
            .takeIf { it.isNotBlank() && it != "null" }
        val status = pick.optString("bookmaker_market_status")
        val relay = when {
            indicator != null -> "STARZ RELAY · $indicator"
            status == "line_required" -> "STARZ RELAY · ligne à préciser pour $market"
            else -> null
        }
        if (relay != null) drawEllipsized(canvas, relay, 76f, top + 126f, 650f, paint(11f, BLUE, true))

        val odds = oddsText(pick).ifBlank { "indisponibles" }
        drawEllipsized(
            canvas,
            "Cotes 1X2  $odds",
            76f,
            top + if (relay != null) 148f else 132f,
            650f,
            paint(13f, ODD_MUTED, true)
        )

        val probability = pick.opt("probability")?.toString()
            ?.removeSuffix("%")
            ?.takeIf { it.isNotBlank() && it != "null" } ?: "—"
        val agreement = pick.optString("agreement")
            .replace(Regex("\\s+(moteurs?|modèles?)\\s*$", RegexOption.IGNORE_CASE), "")
            .takeIf { it.isNotBlank() && it != "null" } ?: "—"
        val pesPick = pick.optBoolean("is_pes")
        val segaPick = pick.optBoolean("is_sega")
        if (segaPick) {
            val rightPaint = paint(15f, RIGHT_BLUE, true).apply { textAlign = Paint.Align.RIGHT }
            val segaText = if (probability != "—") "$probability%  ·  SEGA"
                           else "Modèle SEGA indisponible · cote seule"
            drawEllipsized(canvas, segaText, WIDTH - 78f, top + 72f, 270f, rightPaint)
        } else if (pesPick) {
            val rightPaint = paint(15f, RIGHT_BLUE, true).apply { textAlign = Paint.Align.RIGHT }
            val pesText = if (probability != "—") "$probability%  ·  Solana PES"
                          else "Moteur PES indisponible · cote seule"
            drawEllipsized(canvas, pesText, WIDTH - 78f, top + 72f, 270f, rightPaint)
        } else if (probability != "—" || agreement != "—") {
            val rightPaint = paint(15f, RIGHT_BLUE, true).apply { textAlign = Paint.Align.RIGHT }
            drawEllipsized(canvas, "$probability%  ·  $agreement moteurs", WIDTH - 78f, top + 72f, 270f, rightPaint)
        }

        val bookOdds = pick.opt("book_odds")?.toString()
            ?.takeIf { it.isNotBlank() && it != "null" && (it.replace(',', '.').toDoubleOrNull() ?: 0.0) > 0 }
        if (bookOdds != null) {
            val bookPaint = paint(13f, ODD_MUTED, true).apply { textAlign = Paint.Align.RIGHT }
            val label = if (pesPick || segaPick) "Cote du flux" else "Cote réelle"
            drawEllipsized(canvas, "$label $bookOdds", WIDTH - 78f, top + 105f, 270f, bookPaint)
        }
    }

    private fun drawFooter(canvas: Canvas, height: Int, signature: Bitmap?, pesCoupon: Boolean = false, segaCoupon: Boolean = false) {
        val bottom = height.toFloat()
        val signatureRect = RectF(64f, bottom - 94f, 94f, bottom - 64f)
        if (signature != null && !signature.isRecycled) {
            canvas.drawBitmap(signature, null, signatureRect, bitmapPaint())
        } else {
            canvas.drawCircle(signatureRect.centerX(), signatureRect.centerY(), 15f, fill(0xFF667EEA.toInt()))
            val star = paint(15f, WHITE, true).apply { textAlign = Paint.Align.CENTER }
            canvas.drawText("✦", signatureRect.centerX(), signatureRect.centerY() + 5f, star)
        }
        canvas.drawText("LUNA · ORACXPRED", 104f, bottom - 73f, paint(12f, 0xFF6672C8.toInt(), true))
        canvas.drawText(
            if (segaCoupon) "Probabilités du modèle SEGA · cotes du flux · sans garantie de résultat"
            else if (pesCoupon) "Probabilités Solana PES · cotes du flux · sans garantie de résultat"
            else "Probabilités issues des moteurs de prédiction · Sans garantie de résultat",
            64f, bottom - 47f, paint(12f, 0xFFA0A6B6.toInt())
        )
        canvas.drawText(
            "Signature officielle",
            WIDTH - 64f, bottom - 47f,
            paint(12f, 0xFFA0A6B6.toInt()).apply { textAlign = Paint.Align.RIGHT }
        )
    }

    private fun drawTeamLogo(canvas: Canvas, bitmap: Bitmap?, cx: Float, cy: Float, name: String) {
        canvas.drawCircle(cx, cy, 17f, fill(0xFFECEEF9.toInt()))
        if (bitmap != null && !bitmap.isRecycled) {
            val save = canvas.save()
            val clip = Path().apply { addCircle(cx, cy, 15f, Path.Direction.CW) }
            canvas.clipPath(clip)
            val rect = RectF(cx - 15f, cy - 15f, cx + 15f, cy + 15f)
            canvas.drawBitmap(bitmap, null, rect, bitmapPaint())
            canvas.restoreToCount(save)
        } else {
            val initial = name.trim().firstOrNull()?.uppercaseChar()?.toString() ?: "?"
            val text = paint(14f, 0xFF5965B7.toInt(), true).apply { textAlign = Paint.Align.CENTER }
            canvas.drawText(initial, cx, cy + 5f, text)
        }
    }

    private fun drawLeagueLogo(canvas: Canvas, bitmap: Bitmap?, x: Float, y: Float, size: Float, name: String) {
        if (bitmap != null && !bitmap.isRecycled) {
            val save = canvas.save()
            val clip = Path().apply {
                addRoundRect(RectF(x, y, x + size, y + size), 5f, 5f, Path.Direction.CW)
            }
            canvas.clipPath(clip)
            canvas.drawBitmap(bitmap, null, RectF(x, y, x + size, y + size), bitmapPaint())
            canvas.restoreToCount(save)
        } else {
            canvas.drawCircle(x + size / 2f, y + size / 2f, size / 2f, fill(0xFFE9EBF5.toInt()))
            val initial = name.trim().firstOrNull()?.uppercaseChar()?.toString() ?: "?"
            val text = paint(10f, 0xFF5965B7.toInt(), true).apply { textAlign = Paint.Align.CENTER }
            canvas.drawText(initial, x + size / 2f, y + size / 2f + 3.5f, text)
        }
    }

    private fun oddsText(pick: JSONObject): String {
        val odds = pick.optJSONArray("odds_1x2") ?: return ""
        val parts = ArrayList<String>()
        for (i in 0 until odds.length()) {
            val odd = odds.optJSONObject(i) ?: continue
            val label = odd.optString("label").takeIf { it.isNotBlank() } ?: continue
            val cote = odd.opt("cote")?.toString()?.takeIf { it.isNotBlank() && it != "null" } ?: continue
            parts.add("$label $cote")
        }
        return parts.joinToString("   ·   ")
    }

    private fun modelNames(data: JSONObject, picks: JSONArray): String {
        val names = LinkedHashSet<String>()
        for (i in 0 until picks.length()) {
            val providers = picks.optJSONObject(i)?.optJSONArray("providers") ?: continue
            for (j in 0 until providers.length()) {
                providerName(providers.opt(j))?.let(names::add)
            }
        }
        if (names.isEmpty()) {
            val providers = data.optJSONArray("providers") ?: JSONArray()
            for (i in 0 until providers.length()) providerName(providers.opt(i))?.let(names::add)
        }
        return names.joinToString(" · ").ifBlank { "Modules concordants" }
    }

    private fun providerName(value: Any?): String? = when (value) {
        is JSONObject -> value.optString("name").takeIf { it.isNotBlank() }
        null, JSONObject.NULL -> null
        else -> value.toString().trim().takeIf { it.isNotBlank() && it != "null" }
    }

    private fun realTotal(data: JSONObject, picks: JSONArray): Double? {
        if (picks.length() > 0) {
            var product = 1.0
            var complete = true
            for (i in 0 until picks.length()) {
                val pick = picks.optJSONObject(i) ?: continue
                val value = pick.opt("book_odds")?.toString()
                    ?.replace(',', '.')?.toDoubleOrNull()
                if (value == null || value <= 0) {
                    complete = false
                    break
                }
                product *= value
            }
            if (complete) return product
        }
        return data.optString("total_odds").replace(',', '.').toDoubleOrNull()?.takeIf { it > 0 }
    }

    private fun generatedLabel(data: JSONObject): String {
        val raw = data.optString("generated_at").takeIf { it.isNotBlank() && it != "null" }
            ?: data.optJSONObject("feed")?.optString("analysis_calculated_at")
                ?.takeIf { it.isNotBlank() && it != "null" }
        val date = parseDate(raw) ?: Date()
        return "Générée le " + SimpleDateFormat("d MMM yyyy, HH:mm", Locale.FRENCH).format(date)
    }

    private fun parseDate(value: String?): Date? {
        if (value.isNullOrBlank()) return null
        val trimmed = value.trim()
        trimmed.toLongOrNull()?.let { raw ->
            val millis = if (raw < 10_000_000_000L) raw * 1000 else raw
            return Date(millis)
        }
        runCatching { OffsetDateTime.parse(trimmed).toInstant() }.getOrNull()?.let { return Date.from(it) }
        runCatching { Instant.parse(trimmed) }.getOrNull()?.let { return Date.from(it) }
        runCatching { LocalDateTime.parse(trimmed).atZone(ZoneId.systemDefault()).toInstant() }
            .getOrNull()?.let { return Date.from(it) }
        return runCatching { SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).parse(trimmed) }.getOrNull()
    }

    private fun paint(size: Float, color: Int, bold: Boolean = false) = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textSize = size
        this.color = color
        typeface = Typeface.create("sans-serif", if (bold) Typeface.BOLD else Typeface.NORMAL)
    }

    private fun bitmapPaint() = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)

    private fun fill(color: Int) = Paint(Paint.ANTI_ALIAS_FLAG).apply { this.color = color }

    private fun stroke(color: Int, width: Float) = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        this.color = color
        style = Paint.Style.STROKE
        strokeWidth = width
    }

    private fun drawEllipsized(canvas: Canvas, text: String, x: Float, y: Float, width: Float, paint: Paint) {
        if (width <= 0) return
        var shown = text
        while (shown.isNotEmpty() && paint.measureText("$shown…") > width) shown = shown.dropLast(1)
        canvas.drawText(if (shown == text) text else "$shown…", x, y, paint)
    }

    private fun number(value: Double): String =
        DecimalFormat("0.###", DecimalFormatSymbols(Locale.US)).format(value)

    private fun decimal2(value: Double): String =
        DecimalFormat("0.00", DecimalFormatSymbols(Locale.US)).format(value)
}
