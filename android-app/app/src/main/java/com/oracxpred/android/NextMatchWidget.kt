package com.oracxpred.android

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.widget.RemoteViews
import org.json.JSONArray
import org.json.JSONObject
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/**
 * Widget « Prochain match » : match suivi en direct, sinon prochain match suivi,
 * sinon prochain match des ligues du suivi, sinon dernier match terminé. Les
 * données viennent du cache écrit à chaque synchronisation, y compris par le
 * worker de notifications, donc le widget reste à jour app fermée.
 */
internal object NextMatchWidget {
    private const val PREFS = "widget_next_match"
    private const val KEY_HOME = "home"
    private const val KEY_AWAY = "away"
    private const val KEY_LEAGUE = "league"
    private const val KEY_KICKOFF = "kickoff"
    private const val KEY_STATUS = "status"
    private const val KEY_HOME_SCORE = "home_score"
    private const val KEY_AWAY_SCORE = "away_score"

    private data class WidgetMatch(
        val home: String,
        val away: String,
        val league: String,
        val kickoff: Long,
        val status: String,
        val homeScore: Int,
        val awayScore: Int
    )

    fun storeFromTracking(context: Context, tracking: JSONObject?) {
        if (tracking == null) return
        val match = bestMatch(tracking)
        val editor = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
        if (match == null) {
            editor.clear().apply()
        } else {
            editor.putString(KEY_HOME, match.home)
                .putString(KEY_AWAY, match.away)
                .putString(KEY_LEAGUE, match.league)
                .putLong(KEY_KICKOFF, match.kickoff)
                .putString(KEY_STATUS, match.status)
                .putInt(KEY_HOME_SCORE, match.homeScore)
                .putInt(KEY_AWAY_SCORE, match.awayScore)
                .apply()
        }
        refresh(context)
    }

    fun clear(context: Context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().clear().apply()
        refresh(context)
    }

    /** Repeint tous les widgets posés, sans accès réseau. */
    fun refresh(context: Context) {
        val manager = AppWidgetManager.getInstance(context)
        val ids = manager.getAppWidgetIds(ComponentName(context, NextMatchWidgetProvider::class.java))
        if (ids.isEmpty()) return
        val views = buildViews(context)
        ids.forEach { manager.updateAppWidget(it, views) }
    }

    private fun bestMatch(tracking: JSONObject): WidgetMatch? {
        val followed = tracking.optJSONArray("followed_matches") ?: JSONArray()
        var live: WidgetMatch? = null
        var upcoming: WidgetMatch? = null
        var finished: WidgetMatch? = null
        for (index in 0 until followed.length()) {
            val item = followed.optJSONObject(index) ?: continue
            val match = normalize(item) ?: continue
            when (match.status) {
                "live" -> if (live == null || match.kickoff < live.kickoff) live = match
                "upcoming" -> if (upcoming == null || match.kickoff < upcoming.kickoff) upcoming = match
                "finished" -> if (finished == null || match.kickoff > finished.kickoff) finished = match
            }
        }
        if (live != null) return live
        if (upcoming != null) return upcoming
        // Aucun match suivi individuellement : on affiche le prochain coup
        // d'envoi des ligues du suivi, comme le fait le bilan par ligue.
        val leagueNext = earliestLeagueNext(tracking.optJSONArray("by_league"))
        if (leagueNext != null) return leagueNext
        return finished
    }

    private fun normalize(item: JSONObject): WidgetMatch? {
        val home = item.optString("home").takeIf(String::isNotBlank) ?: return null
        val away = item.optString("away").takeIf(String::isNotBlank) ?: return null
        var status = item.optString("status")
        val kickoff = parseKickoffEpoch(item.optString("kickoff"))
        if (status !in setOf("live", "upcoming", "finished")) {
            status = if (kickoff > System.currentTimeMillis() / 1000L) "upcoming" else "finished"
        }
        return WidgetMatch(
            home = home,
            away = away,
            league = item.optString("league", "Football virtuel"),
            kickoff = kickoff,
            status = status,
            homeScore = item.optInt("home_score", -1),
            awayScore = item.optInt("away_score", -1)
        )
    }

    private fun earliestLeagueNext(byLeague: JSONArray?): WidgetMatch? {
        if (byLeague == null) return null
        var best: WidgetMatch? = null
        for (index in 0 until byLeague.length()) {
            val league = byLeague.optJSONObject(index) ?: continue
            val next = league.optJSONObject("next_match") ?: continue
            val kickoff = parseKickoffEpoch(next.optString("kickoff"))
            if (kickoff <= 0) continue
            if (best != null && kickoff >= best.kickoff) continue
            val home = next.optString("home").takeIf(String::isNotBlank) ?: continue
            val away = next.optString("away").takeIf(String::isNotBlank) ?: continue
            best = WidgetMatch(
                home = home,
                away = away,
                league = league.optString("league", "Football virtuel"),
                kickoff = kickoff,
                status = "upcoming",
                homeScore = -1,
                awayScore = -1
            )
        }
        return best
    }

    private fun buildViews(context: Context): RemoteViews {
        val views = RemoteViews(context.packageName, R.layout.widget_next_match)
        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(EXTRA_NOTIFICATION_ROUTE, "tracking")
        }
        val pending = PendingIntent.getActivity(
            context, 0, intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        views.setOnClickPendingIntent(R.id.widget_root, pending)

        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val home = prefs.getString(KEY_HOME, null)
        if (home.isNullOrBlank()) {
            views.setTextViewText(R.id.widget_match, "Aucun match suivi")
            views.setTextViewText(R.id.widget_meta, "Touchez pour ouvrir le suivi")
            views.setTextViewText(R.id.widget_status, "")
            return views
        }
        val away = prefs.getString(KEY_AWAY, "").orEmpty()
        val league = prefs.getString(KEY_LEAGUE, "").orEmpty()
        val status = prefs.getString(KEY_STATUS, "").orEmpty()
        val kickoffLabel = kickoffLabel(prefs.getLong(KEY_KICKOFF, 0L))
        val homeScore = prefs.getInt(KEY_HOME_SCORE, -1)
        val awayScore = prefs.getInt(KEY_AWAY_SCORE, -1)
        val score = if (homeScore >= 0 && awayScore >= 0) "$homeScore : $awayScore" else ""

        views.setTextViewText(R.id.widget_match, "$home – $away")
        views.setTextViewText(
            R.id.widget_meta,
            listOf(league, kickoffLabel).filter(String::isNotBlank).joinToString(" · ")
        )
        views.setTextViewText(
            R.id.widget_status,
            when (status) {
                "live" -> listOf("En direct", score).filter(String::isNotBlank).joinToString(" · ")
                "finished" -> listOf("Terminé", score).filter(String::isNotBlank).joinToString(" · ")
                else -> "Prochain coup d'envoi"
            }
        )
        return views
    }

    private fun kickoffLabel(epochSeconds: Long): String {
        if (epochSeconds <= 0L) return ""
        val zone = ZoneId.systemDefault()
        val moment = Instant.ofEpochSecond(epochSeconds).atZone(zone)
        val time = moment.format(DateTimeFormatter.ofPattern("HH:mm"))
        val today = LocalDate.now(zone)
        return when (moment.toLocalDate()) {
            today -> "aujourd'hui à $time"
            today.plusDays(1) -> "demain à $time"
            else -> moment.format(DateTimeFormatter.ofPattern("EEE d MMM", Locale.FRENCH)) + " à $time"
        }
    }
}

class NextMatchWidgetProvider : AppWidgetProvider() {
    override fun onUpdate(
        context: Context,
        appWidgetManager: AppWidgetManager,
        appWidgetIds: IntArray
    ) {
        NextMatchWidget.refresh(context)
        // Un widget tout juste posé doit se remplir vite : on relance la
        // synchronisation du suivi plutôt que d'attendre le cycle de 15 min.
        NotificationScheduler.scheduleImmediate(context)
    }
}
