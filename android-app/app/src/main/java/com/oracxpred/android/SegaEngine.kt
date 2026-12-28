package com.oracxpred.android

import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Callable
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors

/**
 * Moteur SEGA Football embarqué dans l'application :
 * flux 1xBet cyber (sport 276), oracle public Sega, probabilités du modèle,
 * sélection des coupons et calcul des scores de mi-temps.
 *
 * L'autorisation, les crédits et l'enregistrement des coupons passent par
 * le serveur ORACXPRED ; le calcul du modèle reste local à l'application.
 */
internal object SegaEngine {
    private const val FEED_PATH =
        "/cyber-api/mainfeedlive/web/cyber/v3/topGames/virtual?cfView=3&count=10&fcountry=96&gr=455&lng=fr&ref=1&sport=276"
    private val FEED_HOSTS = listOf("1x-bet.com", "1xbet.com", "1xbet.ci", "1xbet.cm")
    const val IMAGE_BASE = "https://v3.traincdn.com/resized/size40"
    private const val ORACLE_API = "https://sega-match-oracle.lovable.app/api/public/predict"

    const val FEED_UNAVAILABLE = "Le flux est indisponible pour le moment."
    const val ORACLE_MATCH_ERROR = "Pronostic indisponible pour ce match."
    const val ORACLE_NETWORK_ERROR = "Pronostic indisponible pour le moment."
    const val NO_GAMES_MESSAGE = "Aucun match SEGA en cours pour le moment."
    const val NO_BET_MESSAGE = "Aucun pari ouvert dans ces marchés pour le moment."
    const val MIN_ODD = 1.2
    private const val FIRST_HALF_SHARE = 0.45
    private const val FORM_WEIGHT = 0.15
    private const val PREDICTION_CACHE_MS = 30_000L

    /** Ordre d'affichage des groupes de marchés du flux Sega. */
    val MARKET_NAMES: Map<Int, String> = linkedMapOf(
        1 to "Résultat du match (1X2)",
        8 to "Double chance",
        17 to "Total de buts",
        2 to "Handicap",
        15 to "Total de buts équipe 1",
        62 to "Total de buts équipe 2",
        19 to "Les deux équipes marquent",
        14 to "Total de buts pair / impair",
        136 to "Score exact",
    )

    data class PredictionResult(val data: JSONObject?, val error: String?)
    data class Selection(val gameId: String, val groupId: Int, val outcomeKey: String)
    data class Pick(
        val selection: Selection,
        val match: String,
        val market: String,
        val label: String,
        val odd: Double,
        val probability: Double?,
    )
    data class FoundOutcome(val marketName: String, val outcome: JSONObject)
    data class Combined(val odd: Double, val probability: Double?)

    private data class CachedPrediction(val data: JSONObject?, val error: String?, val at: Long)
    private val predictionCache = ConcurrentHashMap<String, CachedPrediction>()

    // ───────────────────────────── Flux 1xBet ─────────────────────────────

    /** Flux normalisé au format interne de l'application (Success / Value). */
    fun fetchFeed(): JSONObject {
        val raw = fetchRawFeed() ?: return JSONObject()
            .put("Success", false)
            .put("Error", FEED_UNAVAILABLE)
        val games = JSONArray()
        val nowSec = System.currentTimeMillis() / 1000
        for (i in 0 until raw.length()) {
            val game = raw.optJSONObject(i) ?: continue
            normalizeGame(game, nowSec)?.let { games.put(it) }
        }
        return JSONObject().put("Success", true).put("Value", games)
    }

    private fun fetchRawFeed(): JSONArray? {
        for (host in FEED_HOSTS) {
            val parsed = fetchFromHost(host)
            if (parsed != null) return parsed
        }
        return null
    }

    private fun fetchFromHost(host: String): JSONArray? {
        var connection: HttpURLConnection? = null
        return try {
            val url = URL("https://$host$FEED_PATH")
            connection = (url.openConnection() as HttpURLConnection).apply {
                connectTimeout = 8000
                readTimeout = 8000
                requestMethod = "GET"
                instanceFollowRedirects = true
                setRequestProperty("User-Agent", "Mozilla/5.0")
                setRequestProperty("Accept", "application/json")
            }
            if (connection.responseCode !in 200..299) return null
            val text = connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            JSONArray(text)
        } catch (_: Exception) {
            null
        } finally {
            runCatching { connection?.disconnect() }
        }
    }

    private fun imageUrl(path: String?): String =
        if (path.isNullOrEmpty()) "" else IMAGE_BASE + path

    private fun normalizeGame(raw: JSONObject, nowSec: Long): JSONObject? {
        if (!raw.has("id") || raw.isNull("id")) return null
        val id = raw.optLong("id", 0L)
        if (id == 0L) return null
        val liga = raw.optJSONObject("liga") ?: return null
        val leagueName = liga.optString("name")
        if (leagueName.isBlank()) return null
        val opp1 = raw.optJSONObject("opponent1") ?: return null
        val opp2 = raw.optJSONObject("opponent2") ?: return null
        val home = opp1.optString("fullName")
        val away = opp2.optString("fullName")
        val homeEn = opp1.optString("nameEng").ifBlank { home }
        val awayEn = opp2.optString("nameEng").ifBlank { away }
        val leagueLogo = imageUrl(liga.optString("image").takeIf { it.isNotEmpty() })
        val homeLogo = imageUrl(opp1.optJSONArray("opps")?.optJSONObject(0)?.optString("image"))
        val awayLogo = imageUrl(opp2.optJSONArray("opps")?.optJSONObject(0)?.optString("image"))

        val scores = raw.optJSONObject("scores")
        val period = scores?.optString("currentPeriodName").orEmpty()
        val timerSec = scores?.optJSONObject("timer")?.let { timer ->
            if (timer.has("timeSec") && !timer.isNull("timeSec")) timer.optDouble("timeSec", Double.NaN) else null
        }
        val statusText = if (period.isNotEmpty()) {
            if (timerSec != null && !timerSec.isNaN()) "$period · ${Math.floor(timerSec / 60.0).toInt()}'" else period
        } else scores?.optString("info").orEmpty()

        val live = !raw.optBoolean("nonStarted", false)
        val scoreHome = if (scores != null && scores.has("scoreOpp1") && !scores.isNull("scoreOpp1")) scores.optInt("scoreOpp1") else 0
        val scoreAway = if (scores != null && scores.has("scoreOpp2") && !scores.isNull("scoreOpp2")) scores.optInt("scoreOpp2") else 0
        val scoreText = if (live) "$scoreHome - $scoreAway" else ""
        val startRaw = if (raw.has("startTs") && !raw.isNull("startTs")) raw.optLong("startTs", 0L) else 0L
        // Un direct dont l'heure de coup d'envoi serait dans le futur (décalage
        // d'horloge) reste un direct : on borne l'heure affichée.
        val displayStart = if (live && startRaw > nowSec) nowSec - 1 else startRaw

        val markets = extractMarkets(raw)
        val odds = mainOdds(raw)

        val sc = JSONObject()
        if (live) {
            sc.put("FS", JSONObject().put("S1", scoreHome).put("S2", scoreAway))
            sc.put("I", statusText)
            sc.put("SLS", "")
        } else {
            sc.put("SLS", statusText.ifBlank { "Paris d'avant-match" })
            sc.put("I", statusText)
        }

        val e = JSONArray()
        odds?.optString("home")?.takeIf { it.isNotBlank() && it != "null" }?.let {
            e.put(JSONObject().put("G", 1).put("T", 1).put("C", it))
        }
        odds?.optString("draw")?.takeIf { it.isNotBlank() && it != "null" }?.let {
            e.put(JSONObject().put("G", 1).put("T", 2).put("C", it))
        }
        odds?.optString("away")?.takeIf { it.isNotBlank() && it != "null" }?.let {
            e.put(JSONObject().put("G", 1).put("T", 3).put("C", it))
        }

        return JSONObject()
            .put("I", "sega-$id")
            .put("SEGA", true)
            .put("REAL", false)
            .put("PES", false)
            .put("SEGAID", id)
            .put("SEGALIVE", live)
            .put("SEGASCORE", scoreText)
            .put("SEGASTATUS", statusText)
            .put("SEGAMARKETS", markets)
            .put("L", leagueName)
            .put("LE", leagueName)
            .put("LI", "sega")
            .put("CHIMG", leagueLogo)
            .put("O1", home)
            .put("O2", away)
            .put("O1E", homeEn)
            .put("O2E", awayEn)
            .put("O1IMG", homeLogo)
            .put("O2IMG", awayLogo)
            .put("O1I", "sega-$id-1")
            .put("O2I", "sega-$id-2")
            .put("S", displayStart)
            .put("SC", sc)
            .put("E", e)
    }

    private fun mainOdds(raw: JSONObject): JSONObject? {
        val groups = raw.optJSONArray("eventGroups") ?: return null
        for (i in 0 until groups.length()) {
            val group = groups.optJSONObject(i) ?: continue
            if (group.optInt("groupId", -1) != 1) continue
            val odds = JSONObject()
            val events = group.optJSONArray("events") ?: return JSONObject()
            for (e in 0 until events.length()) {
                val batch = events.optJSONArray(e) ?: continue
                for (o in 0 until batch.length()) {
                    val odd = batch.optJSONObject(o) ?: continue
                    val type = odd.optInt("type", -1)
                    if (type !in 1..3 || !odd.has("cfView") || odd.isNull("cfView")) continue
                    val value = odd.opt("cfView")?.toString()?.takeIf { it.isNotBlank() }
                    if (value == null) continue
                    val key = when (type) { 1 -> "home"; 2 -> "draw"; else -> "away" }
                    if (!odds.has(key)) odds.put(key, value)
                }
            }
            return odds
        }
        return null
    }

    private fun extractMarkets(raw: JSONObject): JSONArray {
        val result = JSONArray()
        val groups = raw.optJSONArray("eventGroups") ?: return result
        for (i in 0 until groups.length()) {
            val group = groups.optJSONObject(i) ?: continue
            val gid = group.optInt("groupId", -1)
            val name = MARKET_NAMES[gid] ?: continue
            val outcomes = JSONArray()
            val events = group.optJSONArray("events") ?: continue
            for (e in 0 until events.length()) {
                val batch = events.optJSONArray(e) ?: continue
                for (o in 0 until batch.length()) {
                    val odd = batch.optJSONObject(o) ?: continue
                    if (!odd.has("cfView") || odd.isNull("cfView")) continue
                    val type = odd.optInt("type", -1)
                    if (type < 0) continue
                    val hasParam = odd.has("parameter") && !odd.isNull("parameter")
                    val paramRaw = if (hasParam) odd.opt("parameter")?.toString().orEmpty() else ""
                    val lineValue = if (hasParam) odd.optDouble("parameter", Double.NaN) else Double.NaN
                    val params = odd.optJSONObject("eventParams")?.optJSONArray("params")
                    val exact = if (type == 731 && params != null && params.length() == 2) {
                        "${params.optString(0)}:${params.optString(1)}"
                    } else null
                    val outcome = JSONObject()
                        .put("key", "$type-$paramRaw")
                        .put("type", type)
                        .put("label", outcomeLabel(odd))
                        .put("odd", odd.opt("cfView")?.toString().orEmpty())
                        .put("blocked", odd.optBoolean("blocked", false))
                    if (!lineValue.isNaN()) outcome.put("line", lineValue) else outcome.put("line", JSONObject.NULL)
                    if (exact != null) outcome.put("exact", exact) else outcome.put("exact", JSONObject.NULL)
                    outcomes.put(outcome)
                }
            }
            if (outcomes.length() > 0) {
                result.put(JSONObject().put("groupId", gid).put("name", name).put("outcomes", outcomes))
            }
        }
        return result
    }

    private fun parameterText(odd: JSONObject): String? =
        if (odd.has("parameter") && !odd.isNull("parameter")) odd.opt("parameter")?.toString() else null

    private fun paramSuffix(odd: JSONObject): String =
        parameterText(odd)?.let { " $it" } ?: ""

    private fun outcomeLabel(odd: JSONObject): String {
        val type = odd.optInt("type", 0)
        return when (type) {
            1 -> "1"
            2 -> "X"
            3 -> "2"
            4 -> "1X"
            5 -> "12"
            6 -> "X2"
            7 -> "1 (${parameterText(odd) ?: "0"})"
            8 -> "2 (${parameterText(odd) ?: "0"})"
            9, 11, 13 -> "Plus de${paramSuffix(odd)}"
            10, 12, 14 -> "Moins de${paramSuffix(odd)}"
            180 -> "Oui"
            181 -> "Non"
            182 -> "Pair"
            183 -> "Impair"
            731 -> {
                val ps = odd.optJSONObject("eventParams")?.optJSONArray("params")
                if (ps != null && ps.length() == 2) "${ps.optString(0)} - ${ps.optString(1)}" else "Score"
            }
            else -> type.toString()
        }
    }

    // ───────────────────────────── Oracle Sega ─────────────────────────────

    fun predictionInput(match: JSONObject): JSONObject {
        val home = match.optString("O1E").ifBlank { match.optString("O1") }
        val away = match.optString("O2E").ifBlank { match.optString("O2") }
        val input = JSONObject().put("home", home).put("away", away)
        val rawScore = match.optString("SEGASCORE")
        if (rawScore.isNotBlank()) {
            val score = rawScore.replace(" - ", ":")
            if (Regex("^\\d{1,2}:\\d{1,2}$").matches(score)) {
                input.put("score", score)
                val minute = Regex("(\\d+)'").find(match.optString("SEGASTATUS"))?.groupValues?.getOrNull(1)?.toIntOrNull()
                if (minute != null) {
                    val remaining = (1.0 - minute / 90.0).coerceIn(0.0, 1.0)
                    input.put("remaining", remaining)
                }
            }
        }
        return input
    }

    private fun encode(value: String): String = URLEncoder.encode(value, "UTF-8")

    fun fetchPrediction(match: JSONObject, force: Boolean = false): PredictionResult {
        val key = predictionKey(match)
        val now = System.currentTimeMillis()
        if (!force) {
            predictionCache[key]?.takeIf { now - it.at < PREDICTION_CACHE_MS }?.let {
                return PredictionResult(it.data, it.error)
            }
        }
        val result = requestPrediction(predictionInput(match))
        if (predictionCache.size > 240) predictionCache.clear()
        predictionCache[key] = CachedPrediction(result.data, result.error, System.currentTimeMillis())
        return result
    }

    fun predictionKey(match: JSONObject): String {
        val input = predictionInput(match)
        return listOf(
            match.optString("I"),
            input.optString("home"),
            input.optString("away"),
            input.optString("score"),
            if (input.has("remaining")) String.format(Locale.US, "%.2f", input.optDouble("remaining")) else "",
        ).joinToString("|")
    }

    private fun requestPrediction(input: JSONObject): PredictionResult {
        val home = input.optString("home")
        val away = input.optString("away")
        if (home.isBlank() || away.isBlank()) return PredictionResult(null, ORACLE_MATCH_ERROR)
        val params = StringBuilder()
            .append("home=").append(encode(home))
            .append("&away=").append(encode(away))
        if (input.has("score")) params.append("&score=").append(encode(input.optString("score")))
        if (input.has("remaining")) {
            params.append("&remaining=").append(String.format(Locale.US, "%.2f", input.optDouble("remaining")))
        }
        var connection: HttpURLConnection? = null
        try {
            val url = URL("$ORACLE_API?$params")
            connection = (url.openConnection() as HttpURLConnection).apply {
                connectTimeout = 10_000
                readTimeout = 10_000
                requestMethod = "GET"
                instanceFollowRedirects = true
                setRequestProperty("User-Agent", "Mozilla/5.0")
                setRequestProperty("Accept", "application/json")
            }
            if (connection.responseCode !in 200..299) return PredictionResult(null, ORACLE_MATCH_ERROR)
            val text = connection.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
            val json = runCatching { JSONObject(text) }.getOrNull()
                ?: return PredictionResult(null, ORACLE_MATCH_ERROR)
            if (!validPrediction(json)) return PredictionResult(null, ORACLE_MATCH_ERROR)
            return PredictionResult(json, null)
        } catch (_: Exception) {
            return PredictionResult(null, ORACLE_NETWORK_ERROR)
        } finally {
            runCatching { connection?.disconnect() }
        }
    }

    private fun validPrediction(json: JSONObject): Boolean {
        val model = json.optJSONObject("model") ?: return false
        val pr = json.optJSONObject("prediction") ?: return false
        if (!model.has("league") || !model.has("matches") || !model.has("avgGoals") ||
            !model.has("from") || !model.has("to")) return false
        val backtest = model.optJSONObject("backtest") ?: return false
        if (!backtest.has("tested") || !backtest.has("accuracy") ||
            !backtest.has("logloss") || !backtest.has("baseline")) return false
        val coverage = model.optJSONObject("marketCoverage") ?: return false
        if (!coverage.has("availability") || coverage.optJSONArray("supported") == null) return false
        if (!pr.has("home") || !pr.has("away") || !pr.has("pick") || !pr.has("confidence") ||
            !pr.has("bothTeamsScore")) return false
        val eg = pr.optJSONObject("expectedGoals") ?: return false
        if (!eg.has("home") || !eg.has("away")) return false
        val probs = pr.optJSONObject("probabilities") ?: return false
        if (!probs.has("home") || !probs.has("draw") || !probs.has("away")) return false
        if (pr.optJSONArray("overUnder") == null || pr.optJSONArray("topScores") == null) return false
        return true
    }

    /** Interroge l'oracle pour chaque match (petit pool) et renvoie les objets `prediction`. */
    fun fetchPredictions(games: List<JSONObject>): Pair<Map<String, JSONObject?>, JSONObject?> {
        if (games.isEmpty()) return emptyMap<String, JSONObject?>() to null
        val pool = Executors.newFixedThreadPool(minOf(4, games.size))
        return try {
            val tasks = games.map { game ->
                Callable {
                    val id = game.optString("I")
                    id to fetchPrediction(game)
                }
            }
            val futures = pool.invokeAll(tasks)
            val models = LinkedHashMap<String, JSONObject?>()
            var modelInfo: JSONObject? = null
            futures.forEachIndexed { index, future ->
                val id = games[index].optString("I")
                val result = runCatching { future.get() }.getOrNull()
                val data = result?.second?.data
                val prediction = data?.optJSONObject("prediction")
                models[id] = prediction
                if (modelInfo == null) modelInfo = data?.optJSONObject("model")
            }
            models to modelInfo
        } finally {
            pool.shutdownNow()
        }
    }

    // ─────────────────────── Probabilités & coupons ───────────────────────

    private fun num(obj: JSONObject?, key: String): Double? {
        if (obj == null || !obj.has(key) || obj.isNull(key)) return null
        val value = obj.optDouble(key, Double.NaN)
        return if (value.isNaN() || value.isInfinite()) null else value
    }

    private fun outcomeLine(outcome: JSONObject): Double? = num(outcome, "line")

    private fun lineAt(rows: JSONArray?, line: Double?): JSONObject? {
        if (rows == null || line == null) return null
        for (i in 0 until rows.length()) {
            val row = rows.optJSONObject(i) ?: continue
            val value = num(row, "line") ?: continue
            if (Math.abs(value - line) < 0.001) return row
        }
        return null
    }

    fun modelProbability(groupId: Int, outcome: JSONObject, model: JSONObject): Double? {
        val probs = model.optJSONObject("probabilities")
        val type = outcome.optInt("type", -1)
        if (groupId == 1 || groupId == 8) {
            val home = num(probs, "home") ?: return null
            val draw = num(probs, "draw") ?: return null
            val away = num(probs, "away") ?: return null
            return when (type) {
                1 -> home
                2 -> draw
                3 -> away
                4 -> home + draw
                5 -> home + away
                6 -> draw + away
                else -> null
            }
        }
        val markets = model.optJSONObject("markets")
        val line = outcomeLine(outcome)
        return when (groupId) {
            2 -> {
                if (markets == null) return null
                val handicaps = markets.optJSONObject("handicaps") ?: return null
                val rows = when (type) {
                    7 -> handicaps.optJSONArray("home")
                    8 -> handicaps.optJSONArray("away")
                    else -> return null
                }
                num(lineAt(rows, line), "win")
            }
            14 -> {
                val parity = markets?.optJSONObject("parity") ?: return null
                when (type) {
                    182 -> num(parity, "even")
                    183 -> num(parity, "odd")
                    else -> null
                }
            }
            15, 62 -> {
                if (markets == null) return null
                val teamTotals = markets.optJSONObject("teamTotals") ?: return null
                val rows = teamTotals.optJSONArray(if (groupId == 15) "home" else "away") ?: return null
                val row = lineAt(rows, line) ?: return null
                val overType = if (groupId == 15) 11 else 13
                val underType = if (groupId == 15) 12 else 14
                when (type) {
                    overType -> num(row, "over")
                    underType -> num(row, "under")
                    else -> null
                }
            }
            19 -> {
                val btts = num(model, "bothTeamsScore") ?: return null
                when (type) {
                    180 -> btts
                    181 -> 1.0 - btts
                    else -> null
                }
            }
            17 -> {
                val rows = model.optJSONArray("overUnder") ?: return null
                val row = lineAt(rows, line) ?: return null
                when (type) {
                    9 -> num(row, "over")
                    10 -> num(row, "under")
                    else -> null
                }
            }
            136 -> {
                if (!outcome.has("exact") || outcome.isNull("exact")) return null
                val exact = outcome.optString("exact")
                if (exact.isBlank()) return null
                val parts = exact.split(":")
                if (parts.size != 2) return null
                val home = parts[0].trim().toIntOrNull() ?: return null
                val away = parts[1].trim().toIntOrNull() ?: return null
                val cells = model.optJSONArray("scoreDistribution")
                if (cells != null) {
                    for (i in 0 until cells.length()) {
                        val cell = cells.optJSONObject(i) ?: continue
                        if (cell.optInt("home", -1) == home && cell.optInt("away", -1) == away) {
                            return num(cell, "p")
                        }
                    }
                }
                val top = model.optJSONArray("topScores") ?: return null
                for (i in 0 until top.length()) {
                    val row = top.optJSONObject(i) ?: continue
                    if (row.optString("score") == exact) return num(row, "p")
                }
                null
            }
            else -> null
        }
    }

    fun combine(picks: List<Pick>): Combined {
        var odd = 1.0
        var probability: Double? = 1.0
        for (pick in picks) {
            odd *= pick.odd
            probability = if (probability == null || pick.probability == null) null else probability * pick.probability
        }
        return Combined(odd, probability)
    }

    fun isValue(odd: Double, probability: Double?): Boolean =
        probability != null && probability * odd > 1.0

    fun findOutcome(game: JSONObject, s: Selection): FoundOutcome? {
        val markets = game.optJSONArray("SEGAMARKETS") ?: return null
        for (i in 0 until markets.length()) {
            val market = markets.optJSONObject(i) ?: continue
            if (market.optInt("groupId", -1) != s.groupId) continue
            val outcomes = market.optJSONArray("outcomes") ?: return null
            for (j in 0 until outcomes.length()) {
                val outcome = outcomes.optJSONObject(j) ?: continue
                if (outcome.optString("key") == s.outcomeKey) {
                    return FoundOutcome(market.optString("name"), outcome)
                }
            }
        }
        return null
    }

    fun toPick(game: JSONObject, s: Selection, model: JSONObject?): Pick? {
        val found = findOutcome(game, s) ?: return null
        if (found.outcome.optBoolean("blocked", false)) return null
        val odd = found.outcome.optString("odd").toDoubleOrNull() ?: return null
        if (odd.isNaN() || odd <= 0.0) return null
        return Pick(
            selection = s,
            match = "${game.optString("O1")} - ${game.optString("O2")}",
            market = found.marketName,
            label = found.outcome.optString("label"),
            odd = odd,
            probability = model?.let { modelProbability(s.groupId, found.outcome, it) },
        )
    }

    fun legParam(outcome: JSONObject): Double {
        if (!outcome.has("exact") || outcome.isNull("exact")) return outcomeLine(outcome) ?: 0.0
        val exact = outcome.optString("exact")
        if (exact.isBlank()) return outcomeLine(outcome) ?: 0.0
        val parts = exact.split(":")
        if (parts.size != 2) return outcomeLine(outcome) ?: 0.0
        val home = parts[0].trim().toIntOrNull() ?: return outcomeLine(outcome) ?: 0.0
        val away = parts[1].trim().toIntOrNull() ?: return outcomeLine(outcome) ?: 0.0
        return encodeScore(home, away)
    }

    fun encodeScore(home: Int, away: Int): Double = home + away / 1000.0

    private fun outcomeOdd(outcome: JSONObject): Double? =
        outcome.optString("odd").toDoubleOrNull()?.takeIf { !it.isNaN() && it.isFinite() }

    /** Traduit les libellés de marché du formulaire (communs à PES/SEGA) en groupes SEGA. */
    fun marketGroups(market: String?, autoType: String?): Set<Int>? {
        val rawMarket = market.orEmpty().trim()
        val rawAuto = autoType.orEmpty().trim()
        val label = if (rawMarket.equals("Auto", ignoreCase = true) && rawAuto.isNotBlank() &&
            !rawAuto.lowercase(Locale.ROOT).startsWith("automatique")) rawAuto else rawMarket
        val key = label.lowercase(Locale.FRENCH)
        return when {
            key.isBlank() || key.startsWith("jouables") || key.startsWith("auto") ||
                key.startsWith("automatique") -> null
            key == "1x2" || key.contains("vainqueur") -> setOf(1)
            key.contains("double chance") -> setOf(8)
            key.contains("individuel domicile") -> setOf(15)
            key.contains("individuel extérieur") || key.contains("individuel exterieur") -> setOf(62)
            key.contains("pair") || key.contains("impair") -> setOf(14)
            key.contains("marquent") -> setOf(19)
            key.contains("handicap") -> setOf(2)
            key.contains("score exact") -> setOf(136)
            key.contains("over / under") || key == "total de buts" -> setOf(17)
            else -> null
        }
    }

    private fun bestWithChance(
        game: JSONObject,
        model: JSONObject,
        groups: Set<Int>?,
        minProbability: Double? = null,
    ): Pair<Selection, Double>? {
        var best: Pair<Selection, Double>? = null
        val markets = game.optJSONArray("SEGAMARKETS") ?: return null
        val gameId = game.optString("I")
        for (i in 0 until markets.length()) {
            val market = markets.optJSONObject(i) ?: continue
            val groupId = market.optInt("groupId", -1)
            if (groups != null && !groups.contains(groupId)) continue
            val outcomes = market.optJSONArray("outcomes") ?: continue
            for (j in 0 until outcomes.length()) {
                val outcome = outcomes.optJSONObject(j) ?: continue
                if (outcome.optBoolean("blocked", false)) continue
                val p = modelProbability(groupId, outcome, model) ?: continue
                if (minProbability != null && p < minProbability) continue
                val odd = outcomeOdd(outcome) ?: continue
                if (odd < MIN_ODD) continue
                if (best == null || p > best.second) {
                    val selection = Selection(gameId, groupId, outcome.optString("key"))
                    best = selection to p
                }
            }
        }
        return best
    }

    private fun fallbackSelection(game: JSONObject, groups: Set<Int>?): Selection? {
        var best: Pair<Selection, Double>? = null
        val markets = game.optJSONArray("SEGAMARKETS") ?: return null
        val gameId = game.optString("I")
        for (i in 0 until markets.length()) {
            val market = markets.optJSONObject(i) ?: continue
            val groupId = market.optInt("groupId", -1)
            if (groups != null && !groups.contains(groupId)) continue
            val outcomes = market.optJSONArray("outcomes") ?: continue
            for (j in 0 until outcomes.length()) {
                val outcome = outcomes.optJSONObject(j) ?: continue
                if (outcome.optBoolean("blocked", false)) continue
                val odd = outcomeOdd(outcome) ?: continue
                if (odd < MIN_ODD) continue
                if (best == null || odd < best.second) {
                    best = Selection(gameId, groupId, outcome.optString("key")) to odd
                }
            }
        }
        return best?.first
    }

    fun modelCoupon(
        games: List<JSONObject>,
        models: Map<String, JSONObject?>,
        count: Int,
        groups: Set<Int>?,
        minProbability: Double? = null,
    ): List<Selection> {
        val found = ArrayList<Pair<Selection, Double>>()
        val fallback = ArrayList<Selection>()
        for (game in games) {
            val model = models[game.optString("I")]
            if (model != null) {
                val best = bestWithChance(game, model, groups, minProbability)
                if (best != null) found.add(best)
                continue
            }
            fallbackSelection(game, groups)?.let(fallback::add)
        }
        found.sortByDescending { it.second }
        val wanted = count.coerceAtLeast(0)
        val chosen = found.take(wanted).map { it.first }
        return chosen + fallback.take((wanted - chosen.size).coerceAtLeast(0))
    }

    fun pruneSelections(
        selections: List<Selection>,
        games: List<JSONObject>,
        groups: Set<Int>?,
    ): List<Selection> {
        val byId = games.associateBy { it.optString("I") }
        return selections.filter { s ->
            val game = byId[s.gameId]
            if (game == null || (groups != null && !groups.contains(s.groupId))) return@filter false
            val found = findOutcome(game, s) ?: return@filter false
            !found.outcome.optBoolean("blocked", false)
        }
    }

    fun extendCoupon(
        games: List<JSONObject>,
        models: Map<String, JSONObject?>,
        count: Int,
        groups: Set<Int>?,
        keep: List<Selection>,
    ): List<Selection> {
        val used = keep.map { it.gameId }.toSet()
        val ranked = modelCoupon(games, models, games.size, groups).filter { it.gameId !in used }
        return keep + ranked.take((count - keep.size).coerceAtLeast(0))
    }

    // ─────────────────────── Mi-temps, libellés, formats ───────────────────────

    private fun poisson(k: Int, lambda: Double): Double {
        var f = 1.0
        for (i in 2..k) f *= i
        return Math.exp(-lambda) * Math.pow(lambda, k.toDouble()) / f
    }

    fun formFactor(form: String?): Double {
        if (form.isNullOrEmpty()) return 0.0
        var pts = 0
        for (c in form) {
            if (c == 'W') pts += 3 else if (c == 'D') pts += 1
        }
        return pts.toDouble() / form.length / 1.5 - 1.0
    }

    fun firstHalfScores(model: JSONObject, count: Int = 2): List<Pair<String, Double>> {
        val expected = model.optJSONObject("expectedGoals") ?: return emptyList()
        val form = model.optJSONObject("form")
        val home = expected.optDouble("home", 0.0) * FIRST_HALF_SHARE *
            (1.0 + FORM_WEIGHT * formFactor(form?.optString("home")))
        val away = expected.optDouble("away", 0.0) * FIRST_HALF_SHARE *
            (1.0 + FORM_WEIGHT * formFactor(form?.optString("away")))
        val all = ArrayList<Pair<String, Double>>()
        for (h in 0..5) for (a in 0..5) {
            all.add("$h:$a" to poisson(h, home) * poisson(a, away))
        }
        return all.sortedByDescending { it.second }.take(count)
    }

    fun pickLabel(pick: String, home: String, away: String): String = when (pick) {
        "1" -> "Victoire $home"
        "2" -> "Victoire $away"
        else -> "Match nul"
    }

    fun pct(value: Double): String = "${Math.round(value * 100)} %"

    fun pctInt(value: Double): Int = Math.round(value * 100).toInt()

    fun oddText(value: Double): String {
        val plain = java.math.BigDecimal.valueOf(value).stripTrailingZeros().toPlainString()
        return plain
    }

    fun fixed2(value: Double): String = String.format(Locale.US, "%.2f", value)

    fun fixed1(value: Double): String = String.format(Locale.US, "%.1f", value)

    fun fixed3(value: Double): String = String.format(Locale.US, "%.3f", value)

    fun kickoffLabel(seconds: Long): String {
        if (seconds <= 0) return ""
        return runCatching {
            SimpleDateFormat("HH:mm", Locale.FRENCH).format(Date(seconds * 1000))
        }.getOrDefault("")
    }

    /** Cotes 1X2 d'un match Sega au format des coupons existants. */
    fun odds1x2Json(match: JSONObject): JSONArray {
        val result = JSONArray()
        val found = LinkedHashMap<Int, String>()
        val e = match.optJSONArray("E") ?: return result
        for (i in 0 until e.length()) {
            val row = e.optJSONObject(i) ?: continue
            if (row.optInt("G", -1) != 1) continue
            val type = row.optInt("T", -1)
            if (type !in 1..3) continue
            val value = row.opt("C")?.toString()?.takeIf { it.isNotBlank() } ?: continue
            if (!found.containsKey(type)) found[type] = value
        }
        listOf(1 to "1", 2 to "X", 3 to "2").forEach { (type, label) ->
            found[type]?.let { result.put(JSONObject().put("label", label).put("cote", it)) }
        }
        return result
    }

    /**
     * Construit le résultat de coupon Sega au format attendu par l'écran de
     * résultat natif (picks, cotes, probabilités, total, valeur).
     */
    fun buildCouponResult(
        games: List<JSONObject>,
        models: Map<String, JSONObject?>,
        modelInfo: JSONObject?,
        wanted: Int,
        groups: Set<Int>?,
        replay: JSONObject,
        forcedSelections: List<Selection>? = null,
        market: String? = null,
        autoType: String? = null,
        riskThreshold: Int? = null,
        minLeadMinutes: Int? = null,
    ): JSONObject {
        val marketSet = marketGroups(market, autoType)
        val effectiveGroups = when {
            marketSet == null -> groups
            groups == null -> marketSet
            else -> marketSet.intersect(groups)
        }
        val riskPct = (riskThreshold ?: 55).let { if (it in setOf(40, 55, 70)) it else 55 }
        val minProbability = riskPct / 100.0
        val requestedLead = (minLeadMinutes ?: 0).coerceAtLeast(0)
        val appliedLead = if (requestedLead > 0) maxOf(5, requestedLead) else 0
        val nowSec = System.currentTimeMillis() / 1000
        // Le flux cyber mêle directs et pré-matchs très proches : la règle de
        // coup d'envoi ne s'applique qu'aux matchs pas encore commencés, les
        // directs restent éligibles comme sur le flux virtuel.
        val eligibleGames = if (appliedLead <= 0) games else games.filter { game ->
            val live = game.optBoolean("SEGALIVE", false)
            val rawStart = game.optLong("S", 0L)
            val start = if (rawStart > 10_000_000_000L) rawStart / 1000 else rawStart
            live || start <= 0L || start >= nowSec + appliedLead * 60L
        }
        val selections = forcedSelections ?: modelCoupon(
            eligibleGames, models, wanted, effectiveGroups, minProbability)
        val byId = games.associateBy { it.optString("I") }
        val picks = ArrayList<Pick>()
        val pickRows = JSONArray()
        for (s in selections) {
            val game = byId[s.gameId] ?: continue
            val pick = toPick(game, s, models[s.gameId]) ?: continue
            val found = findOutcome(game, s) ?: continue
            picks.add(pick)
            val outcome = found.outcome
            val probability = pick.probability
            val probabilityPct = probability?.let { pctInt(it) }?.toString().orEmpty()
            val edge = probability?.let { it * pick.odd - 1.0 }
            val gameId = game.optLong("SEGAID", 0L)
            val side = when (outcome.optInt("type", -1)) {
                1 -> "HOME"; 2 -> "DRAW"; 3 -> "AWAY"; 4 -> "1X"; 5 -> "12"; 6 -> "X2"
                7 -> "HOME"; 8 -> "AWAY"; 9, 11, 13 -> "OVER"; 10, 12, 14 -> "UNDER"
                180 -> "YES"; 181 -> "NO"; 182 -> "PAIR"; 183 -> "IMPAIR"; else -> ""
            }
            val isExactScore = s.groupId == 136 || (outcome.has("exact") && !outcome.isNull("exact"))
            val line = if (isExactScore) legParam(outcome) else outcomeLine(outcome)
            val row = JSONObject()
                .put("is_sega", true)
                .put("is_pes", false)
                .put("match_id", if (gameId > 0) gameId.toString() else game.optString("I"))
                .put("sega_match_id", game.optString("I"))
                .put("game_id", gameId)
                .put("home", game.optString("O1"))
                .put("away", game.optString("O2"))
                .put("league", game.optString("L"))
                .put("league_logo", game.optString("CHIMG"))
                .put("home_logo", game.optString("O1IMG"))
                .put("away_logo", game.optString("O2IMG"))
                .put("kickoff", kickoffLabel(game.optLong("S", 0)))
                .put("kickoff_ts", game.optLong("S", 0))
                .put("market", pick.market)
                .put("market_key", when (s.groupId) {
                    1 -> "1x2"; 8 -> "dc"; 17 -> "total"; 2 -> "handicap"
                    15 -> "tt_home"; 62 -> "tt_away"; 19 -> "btts"; 14 -> "parity"; 136 -> "cs"
                    else -> ""
                })
                .put("selection", pick.label)
                .put("raw_selection", side)
                .put("display_selection", pick.label)
                .put("side", side)
                .put("group_id", s.groupId)
                .put("book_odds", oddText(pick.odd))
                .put("coef", pick.odd)
                .put("fair_odds", if (probability != null && probability > 0) fixed2(1.0 / probability) else "")
                .put("probability", if (probability == null) "" else probabilityPct)
                .put("confidence", probabilityPct)
                .put("agreement", "SEGA")
                .put("prediction_engine", "SEGA")
                .put("requested_engine", "sega")
                .put("actual_engine", "sega")
                .put("providers", JSONArray().put("Modèle SEGA"))
                .put("odds_1x2", odds1x2Json(game))
                .put("odd_value", isValue(pick.odd, probability))
            if (edge != null) row.put("edge", edge)
            if (line != null) row.put("line", line)
            if (outcome.has("exact") && !outcome.isNull("exact")) row.put("exact_score", outcome.optString("exact"))
            pickRows.put(row)
        }
        val combined = combine(picks)
        val covered = picks.count { it.probability != null }
        val edge = combined.probability?.let { Math.round((it * combined.odd - 1.0) * 100).toInt() }
        val result = JSONObject()
            .put("success", true)
            .put("is_sega", true)
            .put("selections_count", picks.size)
            .put("picks", pickRows)
            .put("total_odds", fixed2(combined.odd))
            .put("total_odds_source", "Cotes du flux SEGA")
            .put("covered_count", covered)
            .put("covered_total", picks.size)
            .put("wanted_count", wanted)
            .put("generated_at", System.currentTimeMillis().toString())
            .put("risk_threshold_requested", riskPct)
            .put("risk_threshold_applied", riskPct)
            .put("risk_threshold_adapted", false)
            .put("kickoff_rule", JSONObject()
                .put("requested_min_lead_minutes", requestedLead)
                .put("applied_min_lead_minutes", appliedLead)
                // Le flux cyber ne publie que les prochains créneaux (10 min
                // d'écart) : l'horizon réel est d'environ 30 minutes.
                .put("horizon_minutes", 30))
            .put("engine", JSONObject()
                .put("requested_engine", "sega")
                .put("actual_engines", JSONArray().put("SEGA"))
                .put("engine_mix", JSONArray().put(JSONObject().put("label", "SEGA").put("legs", picks.size)))
                .put("fallback_used", false))
            .put("_replay", JSONObject(replay.toString()))
        if (combined.probability != null && combined.probability > 0) {
            result.put("fair_total_odds", fixed2(1.0 / combined.probability))
        }
        if (edge != null) {
            result.put("value_edge", edge)
            result.put("value", combined.probability != null && combined.probability * combined.odd > 1.0)
        }
        if (modelInfo != null) {
            val summary = StringBuilder()
            val league = modelInfo.optString("league")
            if (league.isNotBlank()) summary.append(league)
            if (modelInfo.has("matches")) {
                val matches = modelInfo.optLong("matches", 0)
                if (summary.isNotEmpty()) summary.append(" · ")
                summary.append(String.format(Locale.FRENCH, "%,d", matches)).append(" matchs")
            }
            val accuracy = num(modelInfo.optJSONObject("backtest"), "accuracy")
            if (accuracy != null) {
                if (summary.isNotEmpty()) summary.append(" · ")
                summary.append("précision ").append(pct(accuracy))
            }
            if (summary.isNotEmpty()) result.put("model_summary", summary.toString())
        }
        if (picks.isEmpty()) {
            result.put("message", if (games.isEmpty()) NO_GAMES_MESSAGE else NO_BET_MESSAGE)
        }
        return result
    }
}
