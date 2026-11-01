package com.oracxpred.android

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import com.google.firebase.messaging.FirebaseMessaging
import org.json.JSONArray
import org.json.JSONObject
import java.net.CookieManager
import java.net.CookiePolicy
import java.net.URL
import java.text.SimpleDateFormat
import java.time.Instant
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneOffset
import java.util.Locale
import java.util.TimeZone
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

internal const val NOTIFICATION_PREFS = "oracxpred_notifications"
internal const val EXTRA_NOTIFICATION_ROUTE = "com.oracxpred.android.NOTIFICATION_ROUTE"
internal const val EXTRA_NOTIFICATION_ID = "com.oracxpred.android.NOTIFICATION_ID"
internal const val LOW_CREDIT_THRESHOLD = 2

internal const val ROUTE_TRACKING = "tracking"
internal const val ROUTE_HISTORY = "history"
internal const val ROUTE_SUBSCRIPTION = "subscription"
internal const val ROUTE_NOTIFICATIONS = "notifications"

private const val KEY_PERMISSION_PROMPTED = "permission_prompted"
private const val KEY_AUTO_START_PROMPTED = "auto_start_prompted"
private const val KEY_FOLLOWED = "followed_matches"
private const val KEY_KICKOFF_NOTIFIED = "kickoff_notified"
private const val KEY_COUPONS = "tracked_coupons"
private const val KEY_CREDITS = "last_credit_balance"
private const val KEY_LOW_CREDIT_ALERTED = "low_credit_alerted"
private const val KEY_ANALYSIS_IDS = "seen_analysis_ids"
private const val KEY_ANALYSIS_INITIALIZED = "analysis_initialized"
private const val KEY_HANDLED_EVENTS = "handled_push_events"
private const val KEY_PUSH_PREFERENCES = "push_preferences"
private const val KEY_LAST_CHECK = "last_check_epoch"
private const val KEY_LAST_DEVICE_REGISTER = "last_device_register_epoch"
private const val KEY_LAST_PREFS_SYNC = "last_prefs_sync_epoch"
private const val KEY_LAST_CREDITS_CHECK = "last_credits_check_epoch"
private const val HANDLED_EVENT_TTL_MS = 7L * 24L * 60L * 60L * 1000L
private const val HANDLED_EVENT_LIMIT = 400
private val PUSH_PREFERENCE_KEYS = listOf(
    "coupon_results", "credits", "analyses", "kickoffs", "match_results", "announcements"
)

internal data class FollowedMatch(
    val matchId: String,
    val home: String,
    val away: String,
    val league: String,
    val kickoffEpoch: Long
)

/** Petites préférences locales, limitées aux alertes et jamais aux identifiants. */
internal class NotificationStore(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences(NOTIFICATION_PREFS, Context.MODE_PRIVATE)

    fun permissionPrompted(): Boolean = prefs.getBoolean(KEY_PERMISSION_PROMPTED, false)
    fun markPermissionPrompted() = prefs.edit().putBoolean(KEY_PERMISSION_PROMPTED, true).apply()

    fun autoStartPrompted(): Boolean = prefs.getBoolean(KEY_AUTO_START_PROMPTED, false)
    fun markAutoStartPrompted() = prefs.edit().putBoolean(KEY_AUTO_START_PROMPTED, true).apply()

    fun lastCheckEpoch(): Long = prefs.getLong(KEY_LAST_CHECK, 0L)
    fun markCheck(epoch: Long) = prefs.edit().putLong(KEY_LAST_CHECK, epoch).apply()

    fun lastDeviceRegisterEpoch(): Long = prefs.getLong(KEY_LAST_DEVICE_REGISTER, 0L)
    fun markDeviceRegistered(epoch: Long) = prefs.edit().putLong(KEY_LAST_DEVICE_REGISTER, epoch).apply()

    fun lastPrefsSyncEpoch(): Long = prefs.getLong(KEY_LAST_PREFS_SYNC, 0L)
    fun markPrefsSynced(epoch: Long) = prefs.edit().putLong(KEY_LAST_PREFS_SYNC, epoch).apply()

    fun lastCreditsCheckEpoch(): Long = prefs.getLong(KEY_LAST_CREDITS_CHECK, 0L)
    fun markCreditsChecked(epoch: Long) = prefs.edit().putLong(KEY_LAST_CREDITS_CHECK, epoch).apply()

    fun followedMatches(): List<FollowedMatch> {
        val raw = prefs.getString(KEY_FOLLOWED, "[]").orEmpty()
        val array = runCatching { JSONArray(raw) }.getOrElse { JSONArray() }
        val result = ArrayList<FollowedMatch>()
        for (index in 0 until array.length()) {
            val item = array.optJSONObject(index) ?: continue
            val matchId = item.optString("match_id").takeIf(String::isNotBlank) ?: continue
            result.add(FollowedMatch(
                matchId = matchId,
                home = item.optString("home", "Domicile"),
                away = item.optString("away", "Extérieur"),
                league = item.optString("league", "Football virtuel"),
                kickoffEpoch = item.optLong("kickoff", 0L)
            ))
        }
        return result
    }

    fun replaceFollows(items: List<FollowedMatch>) {
        val array = JSONArray()
        items.distinctBy { it.matchId }.forEach { item ->
            array.put(JSONObject()
                .put("match_id", item.matchId)
                .put("home", item.home)
                .put("away", item.away)
                .put("league", item.league)
                .put("kickoff", item.kickoffEpoch))
        }
        prefs.edit().putString(KEY_FOLLOWED, array.toString()).apply()
    }

    fun upsertFollow(item: FollowedMatch) {
        val items = followedMatches().filterNot { it.matchId == item.matchId }.toMutableList()
        items.add(item)
        replaceFollows(items)
    }

    fun removeFollow(matchId: String) {
        replaceFollows(followedMatches().filterNot { it.matchId == matchId })
    }

    fun kickoffNotified(matchId: String, kickoffEpoch: Long): Boolean {
        val map = runCatching { JSONObject(prefs.getString(KEY_KICKOFF_NOTIFIED, "{}").orEmpty()) }
            .getOrElse { JSONObject() }
        return map.optLong(matchId, 0L) == kickoffEpoch
    }

    fun markKickoffNotified(matchId: String, kickoffEpoch: Long) {
        val map = runCatching { JSONObject(prefs.getString(KEY_KICKOFF_NOTIFIED, "{}").orEmpty()) }
            .getOrElse { JSONObject() }
        map.put(matchId, kickoffEpoch)
        prefs.edit().putString(KEY_KICKOFF_NOTIFIED, map.toString()).apply()
    }

    fun couponStatuses(): Map<String, String> {
        val map = runCatching { JSONObject(prefs.getString(KEY_COUPONS, "{}").orEmpty()) }
            .getOrElse { JSONObject() }
        val result = LinkedHashMap<String, String>()
        map.keys().forEach { code -> result[code] = map.optString(code, "pending") }
        return result
    }

    fun trackCoupon(code: String, status: String) {
        if (code.isBlank() || code == "null") return
        val map = runCatching { JSONObject(prefs.getString(KEY_COUPONS, "{}").orEmpty()) }
            .getOrElse { JSONObject() }
        if (!map.has(code)) {
            map.put(code, status.ifBlank { "pending" })
            prefs.edit().putString(KEY_COUPONS, map.toString()).apply()
        }
    }

    fun updateCouponStatus(code: String, status: String) {
        val map = runCatching { JSONObject(prefs.getString(KEY_COUPONS, "{}").orEmpty()) }
            .getOrElse { JSONObject() }
        if (!map.has(code)) return
        map.put(code, status)
        prefs.edit().putString(KEY_COUPONS, map.toString()).apply()
    }

    fun creditBalance(): Int? = if (prefs.contains(KEY_CREDITS)) prefs.getInt(KEY_CREDITS, -1) else null
    fun setCreditBalance(balance: Int) = prefs.edit().putInt(KEY_CREDITS, balance).apply()

    fun lowCreditAlerted(): Boolean = prefs.getBoolean(KEY_LOW_CREDIT_ALERTED, false)
    fun setLowCreditAlerted(value: Boolean) = prefs.edit().putBoolean(KEY_LOW_CREDIT_ALERTED, value).apply()

    fun analysisInitialized(): Boolean = prefs.getBoolean(KEY_ANALYSIS_INITIALIZED, false)
    fun markAnalysisInitialized() = prefs.edit().putBoolean(KEY_ANALYSIS_INITIALIZED, true).apply()

    fun seenAnalysisIds(): Set<String> =
        prefs.getStringSet(KEY_ANALYSIS_IDS, emptySet()).orEmpty().toSet()

    fun saveSeenAnalysisIds(ids: Set<String>) {
        // Le suivi ne renvoie que les 500 dernières lignes : on conserve donc un
        // ensemble borné pour éviter une préférence qui grandit indéfiniment.
        val bounded = LinkedHashSet<String>()
        ids.toList().takeLast(600).forEach { bounded.add(it) }
        prefs.edit().putStringSet(KEY_ANALYSIS_IDS, bounded).apply()
    }

    /** Un événement déjà affiché (push distant ou alerte locale) reste ignoré. */
    fun wasHandled(key: String): Boolean {
        if (key.isBlank()) return false
        val stamp = handledEvents().optLong(key, 0L)
        return stamp > 0L && System.currentTimeMillis() - stamp <= HANDLED_EVENT_TTL_MS
    }

    fun markHandled(key: String) {
        if (key.isBlank()) return
        val now = System.currentTimeMillis()
        val source = handledEvents()
        val fresh = JSONObject()
        val names = source.keys()
        while (names.hasNext()) {
            val name = names.next()
            val stamp = source.optLong(name, 0L)
            if (now - stamp <= HANDLED_EVENT_TTL_MS) fresh.put(name, stamp)
        }
        fresh.put(key, now)
        if (fresh.length() > HANDLED_EVENT_LIMIT) {
            val oldest = fresh.keys().asSequence().toList()
                .sortedBy { fresh.optLong(it, 0L) }
                .take(fresh.length() - HANDLED_EVENT_LIMIT)
            oldest.forEach { fresh.remove(it) }
        }
        prefs.edit().putString(KEY_HANDLED_EVENTS, fresh.toString()).apply()
    }

    private fun handledEvents(): JSONObject =
        runCatching { JSONObject(prefs.getString(KEY_HANDLED_EVENTS, "{}").orEmpty()) }
            .getOrElse { JSONObject() }

    fun pushPreference(key: String): Boolean {
        val raw = prefs.getString(KEY_PUSH_PREFERENCES, null) ?: return true
        return runCatching { JSONObject(raw).optBoolean(key, true) }.getOrDefault(true)
    }

    fun setPushPreference(key: String, value: Boolean) {
        if (key !in PUSH_PREFERENCE_KEYS) return
        val values = storedPreferences()
        values.put(key, value)
        prefs.edit().putString(KEY_PUSH_PREFERENCES, values.toString()).apply()
    }

    /** Applique les préférences faisant autorité renvoyées par le serveur. */
    fun applyPushPreferences(values: JSONObject) {
        val merged = storedPreferences()
        var changed = false
        PUSH_PREFERENCE_KEYS.forEach { key ->
            if (values.has(key)) {
                merged.put(key, values.optBoolean(key, true))
                changed = true
            }
        }
        if (changed) prefs.edit().putString(KEY_PUSH_PREFERENCES, merged.toString()).apply()
    }

    fun pushPreferencesJson(): JSONObject {
        val stored = storedPreferences()
        return JSONObject().also { out ->
            PUSH_PREFERENCE_KEYS.forEach { key -> out.put(key, stored.optBoolean(key, true)) }
        }
    }

    private fun storedPreferences(): JSONObject =
        runCatching { JSONObject(prefs.getString(KEY_PUSH_PREFERENCES, "{}").orEmpty()) }
            .getOrElse { JSONObject() }

    fun clearAccountData() {
        prefs.edit()
            .remove(KEY_FOLLOWED)
            .remove(KEY_KICKOFF_NOTIFIED)
            .remove(KEY_COUPONS)
            .remove(KEY_CREDITS)
            .remove(KEY_LOW_CREDIT_ALERTED)
            .remove(KEY_ANALYSIS_IDS)
            .remove(KEY_ANALYSIS_INITIALIZED)
            .remove(KEY_HANDLED_EVENTS)
            .remove(KEY_PUSH_PREFERENCES)
            .remove(KEY_LAST_CHECK)
            .remove(KEY_LAST_DEVICE_REGISTER)
            .remove(KEY_LAST_PREFS_SYNC)
            .remove(KEY_LAST_CREDITS_CHECK)
            .apply()
    }
}

/** Enregistre l’appareil auprès de l’API mobile et permet de tester le parcours. */
internal object DeviceRegistrar {
    private const val PREFS = "oracxpred_device"
    private const val KEY_TOKEN = "device_token"
    private const val KEY_FCM_TOKEN = "fcm_token"
    private const val KEY_INSTALL_ID = "install_id"
    private val tokenExecutor = Executors.newSingleThreadExecutor()

    private fun prefs(context: Context) =
        context.applicationContext.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    fun fcmToken(context: Context): String? =
        prefs(context).getString(KEY_FCM_TOKEN, null)?.takeIf { it.isNotBlank() }

    fun storeFcmToken(context: Context, token: String) {
        if (token.isBlank()) return
        prefs(context).edit().putString(KEY_FCM_TOKEN, token).apply()
    }

    /** Jeton réel si FCM est disponible, sinon identifiant d’installation. */
    fun token(context: Context): String {
        fcmToken(context)?.let { return it }
        val prefs = prefs(context)
        prefs.getString(KEY_TOKEN, null)?.takeIf { it.isNotBlank() }?.let { return it }
        val generated = UUID.randomUUID().toString()
        prefs.edit().putString(KEY_TOKEN, generated).apply()
        return generated
    }

    /** Identifiant stable de cette installation, indépendant du jeton FCM qui tourne. */
    fun installId(context: Context): String {
        val prefs = prefs(context)
        prefs.getString(KEY_INSTALL_ID, null)?.takeIf { it.isNotBlank() }?.let { return it }
        val generated = UUID.randomUUID().toString()
        prefs.edit().putString(KEY_INSTALL_ID, generated).apply()
        return generated
    }

    fun register(context: Context, api: ApiClient): ApiResult? = runCatching {
        postDevice(context, api, token(context))
    }.getOrNull()

    fun registerWithToken(context: Context, api: ApiClient, token: String): ApiResult? = runCatching {
        postDevice(context, api, token)
    }.getOrNull()

    private fun postDevice(context: Context, api: ApiClient, token: String): ApiResult {
        val (versionName, versionCode) = installedVersion(context)
        return api.post("/api/devices/register", JSONObject()
            .put("token", token)
            .put("platform", "android")
            .put("device_name", "${Build.MANUFACTURER} ${Build.MODEL}".trim())
            .put("app_version", versionName)
            .put("app_version_code", versionCode))
    }

    /** Version installée : le serveur n'annonce pas une mise à jour déjà faite. */
    private fun installedVersion(context: Context): Pair<String, Long> = runCatching {
        val manager = context.packageManager
        val info = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            manager.getPackageInfo(context.packageName, PackageManager.PackageInfoFlags.of(0))
        } else {
            @Suppress("DEPRECATION")
            manager.getPackageInfo(context.packageName, 0)
        }
        val code = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            info.longVersionCode
        } else {
            @Suppress("DEPRECATION")
            info.versionCode.toLong()
        }
        info.versionName.orEmpty() to code
    }.getOrDefault("" to 0L)

    /**
     * Récupère le jeton FCM sans bloquer l’appelant. Dès qu’il est disponible,
     * il est enregistré pour la session courante afin que le serveur puisse
     * envoyer un push même après une réinstallation ou un renouvellement.
     */
    fun refresh(context: Context) {
        runCatching {
            FirebaseMessaging.getInstance().token.addOnCompleteListener { task ->
                if (!task.isSuccessful) return@addOnCompleteListener
                val token = task.result?.takeIf { it.isNotBlank() } ?: return@addOnCompleteListener
                val appContext = context.applicationContext
                if (token == fcmToken(appContext)) return@addOnCompleteListener
                storeFcmToken(appContext, token)
                tokenExecutor.execute { registerCurrentSession(appContext, token) }
            }
        }
    }

    private fun registerCurrentSession(context: Context, token: String) {
        val cookies = CookieManager(null, CookiePolicy.ACCEPT_ORIGINAL_SERVER)
        runCatching { CookieVault(context).restore(cookies, URL(SERVER_ORIGIN)) }
        if (cookies.cookieStore.getCookies().none { it.name == "persistent_session_token" || it.name == "session" }) return
        registerWithToken(context, ApiClient(cookies), token)
    }

    fun test(context: Context, api: ApiClient): ApiResult? = runCatching {
        api.post("/api/devices/test", JSONObject().put("token", token(context)))
    }.getOrNull()
}

internal object NotificationHelper {
    const val CHANNEL_KICKOFF = "oracxpred_kickoff"
    const val CHANNEL_COUPON = "oracxpred_coupon"
    const val CHANNEL_CREDITS = "oracxpred_credits"
    const val CHANNEL_ANALYSIS = "oracxpred_analysis"
    const val CHANNEL_MATCH = "oracxpred_match"
    const val CHANNEL_UPDATE = "oracxpred_update"
    const val CHANNEL_GENERAL = "oracxpred_general"

    fun ensureChannels(context: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return
        val channels = listOf(
            NotificationChannel(CHANNEL_KICKOFF, "Coup d’envoi des matchs suivis", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "Vous prévient au coup d’envoi d’un match ajouté à votre suivi."
                setShowBadge(true)
                enableVibration(true)
            },
            NotificationChannel(CHANNEL_COUPON, "Résultats de coupons", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "Vous alerte lorsqu’un coupon enregistré est gagné, perdu ou remboursé."
                setShowBadge(true)
            },
            NotificationChannel(CHANNEL_CREDITS, "Crédits faibles", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "Vous prévient quand votre solde de prédictions devient faible."
                setShowBadge(true)
                enableVibration(true)
            },
            NotificationChannel(CHANNEL_ANALYSIS, "Nouvelles analyses", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "Vous signale les nouvelles analyses automatiques disponibles."
                setShowBadge(true)
            },
            NotificationChannel(CHANNEL_MATCH, "Résultats des matchs suivis", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "Vous donne le score final des matchs ajoutés à votre suivi."
                setShowBadge(true)
                enableVibration(true)
            },
            NotificationChannel(CHANNEL_UPDATE, "Mises à jour de l’application", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "Vous prévient quand une nouvelle version d’ORACXPRED est disponible."
                setShowBadge(true)
            },
            NotificationChannel(CHANNEL_GENERAL, "Alertes générales", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "Alertes de test et informations générales ORACXPRED."
                setShowBadge(true)
            }
        )
        channels.forEach { manager.createNotificationChannel(it) }
    }

    fun notificationsEnabled(context: Context): Boolean {
        if (Build.VERSION.SDK_INT >= 33 &&
            context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            return false
        }
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return false
        return Build.VERSION.SDK_INT < 24 || manager.areNotificationsEnabled()
    }

    fun openNotificationSettings(context: Context) {
        val intent = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
        } else {
            Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${context.packageName}"))
        }
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        runCatching { context.startActivity(intent) }
    }

    /** Une catégorie désactivée dans l'app ou sur le serveur n'affiche rien. */
    private fun alertsEnabled(context: Context, preference: String): Boolean =
        NotificationStore(context).pushPreference(preference)

    private fun preferenceForChannel(channel: String): String = when (channel) {
        "kickoff" -> "kickoffs"
        "coupon" -> "coupon_results"
        "credits" -> "credits"
        "analysis" -> "analyses"
        "match" -> "match_results"
        else -> "announcements"
    }

    /** Évite qu'un push FCM et une vérification locale affichent le même événement. */
    private fun alreadyHandled(context: Context, dedupeKey: String): Boolean =
        dedupeKey.isNotBlank() && NotificationStore(context).wasHandled(dedupeKey)

    private fun rememberHandled(context: Context, dedupeKey: String, shown: Boolean) {
        if (shown && dedupeKey.isNotBlank()) NotificationStore(context).markHandled(dedupeKey)
    }

    fun showKickoff(context: Context, follow: FollowedMatch): Boolean {
        if (!alertsEnabled(context, "kickoffs")) return false
        val dedupeKey = "kickoff:${follow.matchId}:${follow.kickoffEpoch}"
        if (alreadyHandled(context, dedupeKey)) return false
        val shown = post(
            context = context,
            channel = CHANNEL_KICKOFF,
            tag = "kickoff",
            notificationId = stableId(dedupeKey),
            title = "Coup d’envoi · ${follow.home} vs ${follow.away}",
            message = "Le match ${follow.home} vs ${follow.away} (${follow.league}) commence maintenant. Ouvrez le suivi pour suivre le score.",
            route = ROUTE_TRACKING,
            highPriority = true
        )
        rememberHandled(context, dedupeKey, shown)
        return shown
    }

    fun showCouponResult(context: Context, code: String, status: String): Boolean {
        if (!alertsEnabled(context, "coupon_results")) return false
        val dedupeKey = "coupon:$code:$status"
        if (alreadyHandled(context, dedupeKey)) return false
        val label = when (status) {
            "won" -> "gagné"
            "lost" -> "perdu"
            "void" -> "remboursé / nul"
            "unknown" -> "à vérifier"
            else -> "mis à jour"
        }
        val shown = post(
            context = context,
            channel = CHANNEL_COUPON,
            tag = "coupon",
            notificationId = stableId(dedupeKey),
            title = "Coupon $code : $label",
            message = "Votre coupon $code est $label. Consultez l’historique pour voir le détail des sélections et les scores.",
            route = ROUTE_HISTORY,
            highPriority = status == "won" || status == "lost"
        )
        rememberHandled(context, dedupeKey, shown)
        return shown
    }

    fun showMatchResult(
        context: Context,
        matchId: String,
        home: String,
        away: String,
        homeScore: Int,
        awayScore: Int,
        league: String
    ): Boolean {
        if (!alertsEnabled(context, "match_results")) return false
        val dedupeKey = "match:$matchId:$homeScore-$awayScore"
        if (alreadyHandled(context, dedupeKey)) return false
        val shown = post(
            context = context,
            channel = CHANNEL_MATCH,
            tag = "match",
            notificationId = stableId(dedupeKey),
            title = "Match terminé · $home $homeScore–$awayScore $away",
            message = "$league. Score final $homeScore–$awayScore. Ouvrez le suivi pour voir le détail de votre match.",
            route = ROUTE_TRACKING,
            highPriority = true
        )
        rememberHandled(context, dedupeKey, shown)
        return shown
    }

    fun showLowCredits(context: Context, balance: Int): Boolean {
        if (!alertsEnabled(context, "credits")) return false
        val dedupeKey = "credits:$balance"
        if (alreadyHandled(context, dedupeKey)) return false
        val message = if (balance <= 0) {
            "Votre solde de prédictions est épuisé. Rechargez des crédits pour continuer à générer des coupons."
        } else {
            "Il vous reste $balance prédiction${if (balance > 1) "s" else ""}. Pensez à recharger vos crédits pour continuer."
        }
        val shown = post(
            context = context,
            channel = CHANNEL_CREDITS,
            tag = "credits",
            notificationId = stableId(dedupeKey),
            title = "Solde de crédits faible",
            message = message,
            route = ROUTE_SUBSCRIPTION,
            highPriority = true
        )
        rememberHandled(context, dedupeKey, shown)
        return shown
    }

    fun showNewAnalyses(context: Context, count: Int, sample: FollowedMatch?, dedupeKey: String): Boolean {
        if (!alertsEnabled(context, "analyses")) return false
        if (alreadyHandled(context, dedupeKey)) return false
        val title = if (count == 1) "Nouvelle analyse disponible" else "$count nouvelles analyses disponibles"
        val message = when {
            count == 1 && sample != null -> "Une nouvelle analyse est prête pour ${sample.home} vs ${sample.away}. Consultez le suivi pour la découvrir."
            count == 1 -> "Une nouvelle analyse automatique est prête. Consultez le suivi pour la découvrir."
            else -> "$count nouvelles analyses automatiques sont prêtes. Consultez le suivi pour les découvrir."
        }
        val shown = post(
            context = context,
            channel = CHANNEL_ANALYSIS,
            tag = "analysis",
            notificationId = stableId(dedupeKey.ifBlank { "analysis:${System.currentTimeMillis() / 60_000}" }),
            title = title,
            message = message,
            route = ROUTE_TRACKING,
            highPriority = false
        )
        rememberHandled(context, dedupeKey, shown)
        return shown
    }

    /** Affiche un message reçu par FCM en respectant la route et le canal demandés. */
    fun showRemote(
        context: Context,
        title: String,
        message: String,
        route: String,
        channel: String,
        messageId: String,
        dedupeKey: String = "",
        notificationId: String = ""
    ): Boolean {
        if (title.isBlank()) return false
        if (!alertsEnabled(context, preferenceForChannel(channel))) return false
        val key = dedupeKey.ifBlank { if (messageId.isNotBlank()) "remote:$messageId" else "" }
        if (alreadyHandled(context, key)) return false
        val safeRoute = when (route) {
            ROUTE_TRACKING, ROUTE_HISTORY, ROUTE_SUBSCRIPTION, ROUTE_NOTIFICATIONS,
            "home", "coupon", "profile", "update" -> route
            else -> ROUTE_NOTIFICATIONS
        }
        val channelId = when (channel) {
            "kickoff" -> CHANNEL_KICKOFF
            "coupon" -> CHANNEL_COUPON
            "credits" -> CHANNEL_CREDITS
            "analysis" -> CHANNEL_ANALYSIS
            "match" -> CHANNEL_MATCH
            "update" -> CHANNEL_UPDATE
            else -> CHANNEL_GENERAL
        }
        val shown = post(
            context = context,
            channel = channelId,
            tag = "remote",
            notificationId = stableId("remote:${messageId.ifBlank { title + message }}:${System.currentTimeMillis() / 60_000}"),
            title = title,
            message = message.ifBlank { "Ouvrez ORACXPRED pour consulter le détail." },
            route = safeRoute,
            highPriority = channelId == CHANNEL_KICKOFF || channelId == CHANNEL_CREDITS ||
                channelId == CHANNEL_MATCH,
            messageNotificationId = notificationId
        )
        rememberHandled(context, key, shown)
        return shown
    }

    /** Rappel persistant tant que la version publiée n'est pas installée. */
    fun showUpdateAvailable(context: Context, version: String): Boolean = post(
        context = context,
        channel = CHANNEL_UPDATE,
        tag = "update",
        notificationId = stableId("update"),
        title = "Mise à jour ORACXPRED $version",
        message = "Une nouvelle version est prête. Touchez pour l’installer.",
        route = "update",
        highPriority = false
    )

    fun cancelUpdate(context: Context) {
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return
        runCatching { manager.cancel("update", stableId("update")) }
    }

    fun showTest(context: Context): Boolean = post(
        context = context,
        channel = CHANNEL_GENERAL,
        tag = "test",
        notificationId = stableId("test"),
        title = "Alertes ORACXPRED activées",
        message = "Ceci est une alerte de test. Vous recevrez les coups d’envoi, les résultats de vos matchs suivis, les résultats de coupons, les crédits faibles et les nouvelles analyses.",
        route = ROUTE_NOTIFICATIONS,
        highPriority = false
    )

    private fun post(
        context: Context,
        channel: String,
        tag: String,
        notificationId: Int,
        title: String,
        message: String,
        route: String,
        highPriority: Boolean,
        messageNotificationId: String = ""
    ): Boolean {
        if (!notificationsEnabled(context)) return false
        ensureChannels(context)
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return false
        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(EXTRA_NOTIFICATION_ROUTE, route)
            if (messageNotificationId.isNotBlank()) {
                // Le message stocké côté serveur s'ouvre directement, pas l'écran générique.
                putExtra(EXTRA_NOTIFICATION_ID, messageNotificationId)
            }
        }
        val pendingIntent = PendingIntent.getActivity(
            context,
            notificationId,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(context, channel)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(context)
        }
        builder.setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(title)
            .setContentText(message)
            .setStyle(Notification.BigTextStyle().bigText(message))
            .setContentIntent(pendingIntent)
            .setAutoCancel(true)
            .setShowWhen(true)
            .setWhen(System.currentTimeMillis())
            .setColor(0xFF5B64D8.toInt())
            .setCategory(if (route == ROUTE_HISTORY) Notification.CATEGORY_STATUS else Notification.CATEGORY_REMINDER)
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
            @Suppress("DEPRECATION")
            builder.setPriority(if (highPriority) Notification.PRIORITY_HIGH else Notification.PRIORITY_DEFAULT)
        }
        return runCatching {
            manager.notify(tag, notificationId, builder.build())
            true
        }.getOrDefault(false)
    }

    private fun stableId(value: String): Int = value.hashCode() and 0x7fffffff
}

internal object NotificationScheduler {
    private const val PERIODIC_WORK = "oracxpred-notifications-periodic"
    private const val IMMEDIATE_WORK = "oracxpred-notifications-now"
    private const val KICKOFF_PREFIX = "oracxpred-kickoff-"
    private const val KICKOFF_MATCH_ID = "match_id"
    private const val KICKOFF_EPOCH = "kickoff_epoch"
    private const val KICKOFF_VALIDITY_MS = 45L * 60L * 1000L
    private const val IMMEDIATE_MIN_GAP_MS = 10L * 60L * 1000L
    internal const val DEVICE_REGISTER_INTERVAL_MS = 6L * 60L * 60L * 1000L
    internal const val PREFS_SYNC_INTERVAL_MS = 24L * 60L * 60L * 1000L
    internal const val CREDITS_CHECK_INTERVAL_MS = 30L * 60L * 1000L

    private val networkConstraints = Constraints.Builder()
        .setRequiredNetworkType(NetworkType.CONNECTED)
        .build()

    fun initialize(context: Context) {
        NotificationHelper.ensureChannels(context)
        schedulePeriodic(context)
    }

    fun onLogin(context: Context) {
        // On conserve les coupons et suivis locaux : une session expirée ne doit
        // pas faire perdre une alerte de résultat encore en attente. La
        // déconnexion explicite, elle, efface ces données.
        NotificationHelper.ensureChannels(context)
        schedulePeriodic(context)
        scheduleImmediate(context)
        TrackingService.start(context)
    }

    fun onLogout(context: Context) {
        val store = NotificationStore(context)
        store.followedMatches().forEach { cancelKickoff(context, it.matchId) }
        store.clearAccountData()
        NextMatchWidget.clear(context)
        WorkManager.getInstance(context).cancelUniqueWork(IMMEDIATE_WORK)
        TrackingService.stop(context)
    }

    fun schedulePeriodic(context: Context) {
        val request = PeriodicWorkRequestBuilder<NotificationWorker>(15, TimeUnit.MINUTES)
            .setConstraints(networkConstraints)
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 15, TimeUnit.MINUTES)
            .build()
        WorkManager.getInstance(context).enqueueUniquePeriodicWork(
            PERIODIC_WORK,
            ExistingPeriodicWorkPolicy.UPDATE,
            request
        )
    }

    fun scheduleImmediate(context: Context) {
        // Chaque ouverture de l'application, chaque retour au premier plan et
        // chaque redémarrage du service relançait une vérification complète
        // (quatre appels réseau). Un passage toutes les dix minutes suffit :
        // les push FCM restent immédiats et le cycle périodique continue.
        val store = NotificationStore(context)
        val now = System.currentTimeMillis()
        val last = store.lastCheckEpoch()
        if (last > 0L && now - last < IMMEDIATE_MIN_GAP_MS) return
        store.markCheck(now)
        val request = OneTimeWorkRequestBuilder<NotificationWorker>()
            .setConstraints(networkConstraints)
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork(IMMEDIATE_WORK, ExistingWorkPolicy.REPLACE, request)
    }

    fun scheduleKickoff(context: Context, follow: FollowedMatch) {
        if (follow.kickoffEpoch <= 0) return
        val now = System.currentTimeMillis()
        val kickoffMs = follow.kickoffEpoch * 1000L
        if (kickoffMs + KICKOFF_VALIDITY_MS < now) return
        // Un match qui commence dans la minute est traité par la vérification
        // périodique ou par le worker immédiat, sans créer un doublon.
        if (kickoffMs <= now + 60_000L) return
        val delay = (kickoffMs - now).coerceAtLeast(0L)
        val request = OneTimeWorkRequestBuilder<KickoffWorker>()
            .setInputData(workDataOf(
                KICKOFF_MATCH_ID to follow.matchId,
                KICKOFF_EPOCH to follow.kickoffEpoch
            ))
            .setInitialDelay(delay, TimeUnit.MILLISECONDS)
            .setConstraints(networkConstraints)
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork(
            KICKOFF_PREFIX + follow.matchId,
            ExistingWorkPolicy.REPLACE,
            request
        )
    }

    fun cancelKickoff(context: Context, matchId: String) {
        WorkManager.getInstance(context).cancelUniqueWork(KICKOFF_PREFIX + matchId)
    }

    fun syncKickoffSchedules(context: Context) {
        NotificationStore(context).followedMatches().forEach { scheduleKickoff(context, it) }
    }

    /** Remplace le cache local par la liste faisant autorité du serveur. */
    fun syncFollowedMatches(context: Context, followed: JSONArray) {
        val store = NotificationStore(context)
        val previousIds = store.followedMatches().map { it.matchId }.toSet()
        val items = ArrayList<FollowedMatch>()
        for (index in 0 until followed.length()) {
            val item = followed.optJSONObject(index) ?: continue
            val matchId = item.optString("match_id").takeIf(String::isNotBlank) ?: continue
            items.add(FollowedMatch(
                matchId = matchId,
                home = item.optString("home", "Domicile"),
                away = item.optString("away", "Extérieur"),
                league = item.optString("league", "Football virtuel"),
                kickoffEpoch = parseKickoffEpoch(item.optString("kickoff"))
            ))
        }
        store.replaceFollows(items)
        val currentIds = items.map { it.matchId }.toSet()
        (previousIds - currentIds).forEach { cancelKickoff(context, it) }
        items.forEach { scheduleKickoff(context, it) }
    }

    fun handleCreditBalance(context: Context, balance: Int) {
        val store = NotificationStore(context)
        store.setCreditBalance(balance)
        if (balance <= LOW_CREDIT_THRESHOLD) {
            // Le drapeau persistant évite une alerte à chaque vérification tant
            // que le solde reste bas. Il est réarmé après une recharge.
            if (!store.lowCreditAlerted()) {
                NotificationHelper.showLowCredits(context, balance)
                store.setLowCreditAlerted(true)
            }
        } else {
            store.setLowCreditAlerted(false)
        }
    }
}

/** Vérifie périodiquement les quatre familles d’alertes. */
internal class NotificationWorker(appContext: Context, params: WorkerParameters) : Worker(appContext, params) {
    override fun doWork(): Result {
        val context = applicationContext
        NotificationHelper.ensureChannels(context)
        val store = NotificationStore(context)

        val cookies = CookieManager(null, CookiePolicy.ACCEPT_ORIGINAL_SERVER)
        runCatching { CookieVault(context).restore(cookies, URL(SERVER_ORIGIN)) }
        if (!cookies.cookieStore.getCookies().any { it.name == "persistent_session_token" || it.name == "session" }) {
            return Result.success()
        }
        val api = ApiClient(cookies)
        val now = System.currentTimeMillis()
        store.markCheck(now)
        // Le jeton est stable par installation : le serveur peut ainsi rattacher
        // l'appareil au compte même après une reconnexion ou un redémarrage.
        // L'enregistrement et les préférences changeaient rarement : les
        // renvoyer toutes les quinze minutes réveillait la radio pour rien.
        if (now - store.lastDeviceRegisterEpoch() >= NotificationScheduler.DEVICE_REGISTER_INTERVAL_MS) {
            DeviceRegistrar.register(context, api)
            store.markDeviceRegistered(now)
        }
        if (now - store.lastPrefsSyncEpoch() >= NotificationScheduler.PREFS_SYNC_INTERVAL_MS) {
            syncPreferences(store, api)
            store.markPrefsSynced(now)
        }

        val tracking = runCatching { api.get("/api/tracking/data?status=all&limit=500") }.getOrNull()
        val trackingJson = tracking?.takeIf { it.ok }?.jsonOrNull()
        if (trackingJson?.optBoolean("success") == true) {
            val followed = trackingJson.optJSONArray("followed_matches")
            if (followed != null) {
                NotificationScheduler.syncFollowedMatches(context, followed)
                NextMatchWidget.storeFromTracking(context, trackingJson)
                checkFollowedResults(context, followed)
            }
            checkKickoffNotifications(context, store)
            checkNewAnalyses(context, store, trackingJson.optJSONArray("rows") ?: JSONArray())
        } else {
            // Même si le serveur est momentanément indisponible, le cache local
            // permet de déclencher un coup d’envoi déjà planifié.
            checkKickoffNotifications(context, store)
        }

        checkCouponResults(context, store, api)
        // Le solde ne bouge qu'à l'utilisation d'une prédiction : inutile de le
        // demander à chaque réveil. Les alertes de crédit restent dans la demi-heure.
        if (now - store.lastCreditsCheckEpoch() >= NotificationScheduler.CREDITS_CHECK_INTERVAL_MS) {
            checkCreditBalance(context, store, api)
            store.markCreditsChecked(now)
        }
        NotificationScheduler.syncKickoffSchedules(context)
        return Result.success()
    }

    private fun checkKickoffNotifications(context: Context, store: NotificationStore) {
        val now = System.currentTimeMillis() / 1000L
        store.followedMatches().forEach { follow ->
            if (follow.kickoffEpoch <= 0) return@forEach
            val inWindow = now >= follow.kickoffEpoch - 60L && now <= follow.kickoffEpoch + 45L * 60L
            if (inWindow && !store.kickoffNotified(follow.matchId, follow.kickoffEpoch)) {
                NotificationHelper.showKickoff(context, follow)
                store.markKickoffNotified(follow.matchId, follow.kickoffEpoch)
            }
        }
    }

    /**
     * Rattrapage local : alerte chaque match suivi terminé depuis moins de 12 h.
     * La clé d'événement est celle du serveur, donc un push déjà reçu n'est
     * jamais répété, et une vieille ligne « terminé » ne réveille personne.
     */
    private fun checkFollowedResults(context: Context, followed: JSONArray) {
        val now = System.currentTimeMillis() / 1000L
        val window = 12L * 60L * 60L
        for (index in 0 until followed.length()) {
            val item = followed.optJSONObject(index) ?: continue
            if (item.optString("status") != "finished") continue
            if (item.isNull("home_score") || item.isNull("away_score")) continue
            val homeScore = item.optInt("home_score", -1)
            val awayScore = item.optInt("away_score", -1)
            if (homeScore < 0 || awayScore < 0) continue
            val finishedAt = resultObservedEpoch(item)
            if (finishedAt <= 0L || now - finishedAt > window) continue
            val matchId = item.optString("match_id").takeIf { it.isNotBlank() } ?: continue
            NotificationHelper.showMatchResult(
                context = context,
                matchId = matchId,
                home = item.optString("home", "Domicile"),
                away = item.optString("away", "Extérieur"),
                homeScore = homeScore,
                awayScore = awayScore,
                league = item.optString("league", "Football virtuel")
            )
        }
    }

    private fun resultObservedEpoch(item: JSONObject): Long {
        val timeline = item.optJSONArray("timeline")
        if (timeline != null) {
            for (index in timeline.length() - 1 downTo 0) {
                val event = timeline.optJSONObject(index) ?: continue
                val epoch = parseKickoffEpoch(event.optString("observed_at"))
                if (epoch > 0L) return epoch
            }
        }
        return parseKickoffEpoch(item.optString("kickoff"))
    }

    private fun checkCouponResults(context: Context, store: NotificationStore, api: ApiClient) {
        val tracked = store.couponStatuses()
        if (tracked.isEmpty()) return
        val response = runCatching { api.get("/api/coupon/history?page=1&per_page=20") }.getOrNull() ?: return
        val json = response.takeIf { it.ok }?.jsonOrNull() ?: return
        if (!json.optBoolean("success")) return
        val coupons = json.optJSONArray("coupons") ?: return
        for (index in 0 until coupons.length()) {
            val coupon = coupons.optJSONObject(index) ?: continue
            val code = coupon.optString("code")
            val oldStatus = tracked[code] ?: continue
            val newStatus = coupon.optString("status", "pending").ifBlank { "pending" }
            if (newStatus == oldStatus) continue
            if (newStatus in setOf("won", "lost", "void")) {
                NotificationHelper.showCouponResult(context, code, newStatus)
            }
            store.updateCouponStatus(code, newStatus)
        }
    }

    private fun checkCreditBalance(context: Context, store: NotificationStore, api: ApiClient) {
        // L’API JSON est prioritaire ; l’ancienne page HTML reste un repli pour
        // les serveurs qui n’exposent pas encore /api/account/credits.
        val response = runCatching { api.get("/api/account/credits") }.getOrNull()
        val json = response?.takeIf { it.ok }?.jsonOrNull()
        if (json?.optBoolean("success") == true && json.has("available")) {
            NotificationScheduler.handleCreditBalance(context, json.optInt("available", 0))
            return
        }
        val fallback = runCatching { api.get("/subscription") }.getOrNull() ?: return
        if (!fallback.ok) return
        val text = runCatching {
            org.jsoup.Jsoup.parse(fallback.body).selectFirst(".balance")?.text()
        }.getOrNull() ?: return
        val balance = Regex("(\\d+)\\s+pr[ée]diction", RegexOption.IGNORE_CASE)
            .find(text)?.groupValues?.getOrNull(1)?.toIntOrNull() ?: return
        NotificationScheduler.handleCreditBalance(context, balance)
    }

    private fun checkNewAnalyses(context: Context, store: NotificationStore, rows: JSONArray) {
        val fresh = ArrayList<JSONObject>()
        val ids = LinkedHashSet<String>()
        for (index in 0 until rows.length()) {
            val row = rows.optJSONObject(index) ?: continue
            if (row.optString("source") != "auto") continue
            val id = row.optString("id").takeIf { it.isNotBlank() && it != "null" } ?: continue
            ids.add(id)
            fresh.add(row)
        }
        if (!store.analysisInitialized()) {
            store.saveSeenAnalysisIds(ids)
            store.markAnalysisInitialized()
            return
        }
        val seen = store.seenAnalysisIds()
        val newRows = fresh.filter { row ->
            val id = row.optString("id")
            id.isNotBlank() && id !in seen
        }
        if (newRows.isEmpty()) {
            if (ids.isNotEmpty()) store.saveSeenAnalysisIds(seen + ids)
            return
        }
        val sampleRow = newRows.firstOrNull()
        val sample = sampleRow?.let {
            FollowedMatch(
                matchId = it.optString("match_id"),
                home = it.optString("home", "Domicile"),
                away = it.optString("away", "Extérieur"),
                league = it.optString("league", "Football virtuel"),
                kickoffEpoch = 0L
            )
        }
        val dedupeKey = sampleRow?.optString("id").orEmpty().takeIf { it.isNotBlank() }
            ?.let { "analysis:$it" }.orEmpty()
        NotificationHelper.showNewAnalyses(context, newRows.size, sample, dedupeKey)
        store.saveSeenAnalysisIds(seen + ids)
    }

    /** Le serveur reste la source de vérité ; à défaut, on lui envoie le choix local. */
    private fun syncPreferences(store: NotificationStore, api: ApiClient) {
        val result = runCatching { api.get("/api/push/preferences") }.getOrNull() ?: return
        val json = result.takeIf { it.ok }?.jsonOrNull() ?: return
        val preferences = json.optJSONObject("preferences") ?: return
        if (preferences.optBoolean("stored")) {
            store.applyPushPreferences(preferences)
        } else {
            runCatching { api.post("/api/push/preferences", store.pushPreferencesJson()) }
        }
    }
}

/** Alerte planifiée à l’heure exacte du coup d’envoi. */
internal class KickoffWorker(appContext: Context, params: WorkerParameters) : Worker(appContext, params) {
    override fun doWork(): Result {
        val context = applicationContext
        val matchId = inputData.getString("match_id") ?: return Result.success()
        val requestedKickoff = inputData.getLong("kickoff_epoch", 0L)
        val store = NotificationStore(context)
        val follow = store.followedMatches().firstOrNull { it.matchId == matchId } ?: return Result.success()
        val kickoff = if (requestedKickoff > 0) requestedKickoff else follow.kickoffEpoch
        if (kickoff <= 0) return Result.success()
        val now = System.currentTimeMillis() / 1000L
        if (now < kickoff - 120L) {
            NotificationScheduler.scheduleKickoff(context, follow)
            return Result.success()
        }
        if (now <= kickoff + 45L * 60L && !store.kickoffNotified(matchId, kickoff)) {
            NotificationHelper.showKickoff(context, follow)
            store.markKickoffNotified(matchId, kickoff)
        }
        return Result.success()
    }
}

internal fun parseKickoffEpoch(value: String?): Long {
    val text = value?.trim().orEmpty()
    if (text.isBlank() || text == "null") return 0L
    return runCatching {
        when {
            text.endsWith("Z", ignoreCase = true) -> Instant.parse(text).epochSecond
            Regex(".*[+-]\\d\\d:\\d\\d$").matches(text) -> OffsetDateTime.parse(text).toInstant().epochSecond
            else -> LocalDateTime.parse(text).toInstant(ZoneOffset.UTC).epochSecond
        }
    }.recoverCatching {
        SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US).apply {
            timeZone = TimeZone.getTimeZone("UTC")
        }.parse(text)?.time?.div(1000L) ?: 0L
    }.getOrDefault(0L)
}
