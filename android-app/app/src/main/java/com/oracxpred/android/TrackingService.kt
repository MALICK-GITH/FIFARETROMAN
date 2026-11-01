package com.oracxpred.android

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import java.net.CookieManager
import java.net.CookiePolicy
import java.net.URL

/**
 * Garde le suivi actif en permanence, même application fermée.
 *
 * Le service empêche le système de geler l'application : les alertes FCM
 * arrivent tout de suite et la vérification périodique continue de tourner.
 * Il est relancé au démarrage du téléphone et reste accroché à la tâche.
 */
class TrackingService : Service() {
    companion object {
        private const val CHANNEL_ID = "oracxpred_tracking"
        private const val NOTIFICATION_ID = 7301

        fun start(context: Context) {
            val intent = Intent(context, TrackingService::class.java)
            runCatching {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    context.startForegroundService(intent)
                } else {
                    context.startService(intent)
                }
            }
        }

        fun stop(context: Context) {
            runCatching { context.stopService(Intent(context, TrackingService::class.java)) }
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        ensureChannel()
        val shown = runCatching { startForeground(NOTIFICATION_ID, notification()) }.isSuccess
        if (!shown) {
            // Démarrage refusé par le système (batterie ou OEM) : WorkManager
            // reprend la main sans laisser un service fantôme.
            stopSelf()
            return START_NOT_STICKY
        }
        // Sans session locale, il n'y a rien à suivre : le démarrage au boot
        // ne doit pas laisser une notification permanente à un compte déconnecté.
        if (!hasSession()) {
            stopSelf()
            return START_NOT_STICKY
        }
        NotificationScheduler.initialize(this)
        NotificationScheduler.scheduleImmediate(this)
        return START_STICKY
    }

    private fun hasSession(): Boolean = runCatching {
        val cookies = CookieManager(null, CookiePolicy.ACCEPT_ORIGINAL_SERVER)
        CookieVault(this).restore(cookies, URL(SERVER_ORIGIN))
        cookies.cookieStore.getCookies().any {
            it.name == "persistent_session_token" || it.name == "session"
        }
    }.getOrDefault(false)

    private fun ensureChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val manager = getSystemService(NotificationManager::class.java) ?: return
        if (manager.getNotificationChannel(CHANNEL_ID) != null) return
        val channel = NotificationChannel(
            CHANNEL_ID, "Suivi permanent", NotificationManager.IMPORTANCE_LOW
        ).apply {
            description = "Matchs suivis et coupons vérifiés en arrière-plan"
            setShowBadge(false)
            enableVibration(false)
            setSound(null, null)
        }
        manager.createNotificationChannel(channel)
    }

    private fun notification(): Notification {
        val open = PendingIntent.getActivity(
            this, 0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, CHANNEL_ID)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }
        builder
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Suivi ORACXPRED actif")
            .setContentText("Matchs suivis et coupons vérifiés en continu")
            .setContentIntent(open)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setCategory(Notification.CATEGORY_SERVICE)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            builder.setChannelId(CHANNEL_ID)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            builder.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
        }
        return builder.build()
    }
}
