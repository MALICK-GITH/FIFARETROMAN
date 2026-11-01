package com.oracxpred.android

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import com.google.firebase.messaging.FirebaseMessaging

/**
 * Rallume le suivi sans que l'utilisateur ouvre l'application : après un
 * redémarrage du téléphone, une mise à jour ou une réinstallation, le travail
 * périodique est replanifié et le jeton FCM courant réenregistré.
 */
class AutoStartReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED,
            Intent.ACTION_MY_PACKAGE_REPLACED,
            "android.intent.action.QUICKBOOT_POWERON",
            "com.htc.intent.action.QUICKBOOT_POWERON" -> Unit
            else -> return
        }
        NotificationScheduler.initialize(context)
        NotificationScheduler.scheduleImmediate(context)
        TrackingService.start(context)
        // Un jeton FCM qui a tourné pendant l'arrêt serait sinon périmé côté
        // serveur : le worker immédiat réenregistre celui qui vient d'être lu.
        val pending = goAsync()
        runCatching {
            FirebaseMessaging.getInstance().token
                .addOnSuccessListener { token ->
                    if (!token.isNullOrBlank()) DeviceRegistrar.storeFcmToken(context, token)
                }
                .addOnCompleteListener { pending.finish() }
        }.onFailure { pending.finish() }
    }
}
