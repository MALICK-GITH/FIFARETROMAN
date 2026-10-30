package com.oracxpred.android

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.widget.Toast

/**
 * Reçoit le résultat de la session PackageInstaller.
 *
 * Android renvoie d'abord STATUS_PENDING_USER_ACTION : l'application doit
 * ouvrir l'écran de confirmation fourni dans EXTRA_INTENT. Sans cela,
 * l'installation reste bloquée en attente.
 */
class UpdateInstallReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != ACTION_INSTALL_STATUS) return
        when (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val confirmation = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT)
                if (confirmation == null) {
                    Toast.makeText(
                        context,
                        "Android n’a pas pu ouvrir l’installateur. Réessayez.",
                        Toast.LENGTH_LONG,
                    ).show()
                    return
                }
                confirmation.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                runCatching { context.startActivity(confirmation) }
                    .onFailure {
                        Toast.makeText(
                            context,
                            "Ouvrez l’installateur depuis les notifications Android.",
                            Toast.LENGTH_LONG,
                        ).show()
                    }
            }
            PackageInstaller.STATUS_SUCCESS -> Unit
            else -> {
                val message = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)
                    ?.takeIf { it.isNotBlank() }
                Toast.makeText(
                    context,
                    "Installation impossible" + if (message != null) " · $message" else ".",
                    Toast.LENGTH_LONG,
                ).show()
            }
        }
    }

    companion object {
        const val ACTION_INSTALL_STATUS = "com.oracxpred.android.action.INSTALL_STATUS"
    }
}
