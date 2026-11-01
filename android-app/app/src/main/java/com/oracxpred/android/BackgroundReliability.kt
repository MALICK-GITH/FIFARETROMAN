package com.oracxpred.android

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings

/**
 * Accès aux réglages qui autorisent l'application à se relancer seule.
 *
 * Sur Infinix/TECNO (HiOS), un redémarrage ne rend pas le BOOT_COMPLETED à
 * l'application tant que « Démarrage automatique » n'est pas accordé dans
 * Phone Master ; la batterie doit aussi rester non optimisée.
 */
internal object BackgroundReliability {
    fun batteryOptimized(context: Context): Boolean {
        val manager = context.getSystemService(Context.POWER_SERVICE) as? PowerManager
            ?: return false
        return !manager.isIgnoringBatteryOptimizations(context.packageName)
    }

    /** Écran du constructeur, sinon fiche Android de l'application. */
    fun openAutoStartSettings(context: Context) {
        val brand = Build.MANUFACTURER.lowercase()
        val transsion = brand.contains("infinix") || brand.contains("tecno") || brand.contains("itel")
        val components = when {
            transsion -> listOf(
                "com.transsion.phonemaster/com.cyin.himgr.autostart.AutoStartActivity",
                "com.transsion.phonemaster/com.transsion.phonemaster.ui.autostart.AutoStartActivity",
                "com.transsion.phonemaster/.powerboot.PowerBootActivity",
                "com.transsion.phonemaster/com.cyin.himgr.powerboot.PowerBootActivity"
            )
            brand.contains("xiaomi") || brand.contains("redmi") || brand.contains("poco") -> listOf(
                "com.miui.securitycenter/com.miui.permcenter.autostart.AutoStartManagementActivity"
            )
            brand.contains("oppo") || brand.contains("realme") || brand.contains("oneplus") -> listOf(
                "com.coloros.safecenter/com.coloros.safecenter.permission.startup.StartupAppListActivity",
                "com.oplus.safecenter/com.oplus.safecenter.startupapp.StartupAppListActivity"
            )
            brand.contains("vivo") || brand.contains("iqoo") -> listOf(
                "com.vivo.permissionmanager/com.vivo.permissionmanager.activity.BgStartUpManagerActivity"
            )
            brand.contains("huawei") || brand.contains("honor") -> listOf(
                "com.huawei.systemmanager/com.huawei.systemmanager.startupmgr.ui.StartupNormalAppListActivity"
            )
            else -> emptyList()
        }
        for (component in components) {
            val name = ComponentName.unflattenFromString(component) ?: continue
            if (start(context, Intent().setComponent(name))) return
        }
        if (transsion) {
            val launcher = context.packageManager.getLaunchIntentForPackage("com.transsion.phonemaster")
            if (launcher != null && start(context, launcher)) return
        }
        openAppDetails(context)
    }

    /** Demande directe « Ne pas optimiser », sinon la liste système. */
    fun openBatterySettings(context: Context) {
        val direct = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS)
            .setData(Uri.fromParts("package", context.packageName, null))
        if (batteryOptimized(context) && start(context, direct)) return
        if (start(context, Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))) return
        openAppDetails(context)
    }

    fun openAppDetails(context: Context) {
        start(context, Intent(
            Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
            Uri.fromParts("package", context.packageName, null)
        ))
    }

    private fun start(context: Context, intent: Intent): Boolean = runCatching {
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        true
    }.getOrDefault(false)
}
