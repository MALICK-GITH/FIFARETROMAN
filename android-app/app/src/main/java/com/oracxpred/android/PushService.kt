package com.oracxpred.android

import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import java.net.CookieManager
import java.net.CookiePolicy
import java.net.URL

/** Reçoit les messages FCM et affiche les alertes avec la bonne destination. */
class PushService : FirebaseMessagingService() {
    override fun onNewToken(token: String) {
        DeviceRegistrar.storeFcmToken(this, token)
        Thread {
            val cookies = CookieManager(null, CookiePolicy.ACCEPT_ORIGINAL_SERVER)
            runCatching { CookieVault(this).restore(cookies, URL(SERVER_ORIGIN)) }
            if (cookies.cookieStore.getCookies().none { it.name == "persistent_session_token" || it.name == "session" }) return@Thread
            runCatching { DeviceRegistrar.registerWithToken(this, ApiClient(cookies), token) }
        }.start()
    }

    override fun onMessageReceived(message: RemoteMessage) {
        val data = message.data
        val title = data["title"]?.takeIf { it.isNotBlank() }
            ?: message.notification?.title?.takeIf { it.isNotBlank() }
            ?: return
        val body = data["body"]?.takeIf { it.isNotBlank() }
            ?: data["message"]?.takeIf { it.isNotBlank() }
            ?: message.notification?.body.orEmpty()
        NotificationHelper.showRemote(
            context = this,
            title = title,
            message = body,
            route = data["route"].orEmpty(),
            channel = data["channel"].orEmpty(),
            messageId = data["id"].orEmpty(),
            dedupeKey = data["dedupe_key"].orEmpty(),
            notificationId = data["notification_id"].orEmpty()
        )
    }
}
