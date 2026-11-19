import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.google.gms.google-services")
}

// Version unique partagée avec le serveur Flask (app_version.py).
val appVersion = Properties().apply {
    rootProject.file("version.properties").reader(Charsets.UTF_8).use { load(it) }
}

android {
    namespace = "com.oracxpred.android"
    compileSdk = 35
    buildFeatures {
        compose = true
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
        isCoreLibraryDesugaringEnabled = true
    }
    kotlinOptions { jvmTarget = "17" }
    defaultConfig {
        applicationId = "com.oracxpred.android"
        minSdk = 23
        targetSdk = 35
        versionCode = appVersion.getProperty("versionCode").trim().toInt()
        versionName = appVersion.getProperty("versionName").trim()
    }
}

dependencies {
    // Compose est disponible pour les futurs écrans, sans remplacer les vues actuelles.
    implementation(platform("androidx.compose:compose-bom:2025.02.00"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.activity:activity-compose:1.10.1")

    implementation("org.jsoup:jsoup:1.23.2")
    implementation("com.caverock:androidsvg-aar:1.4")
    implementation("androidx.work:work-runtime-ktx:2.10.0")
    implementation("com.google.firebase:firebase-messaging:24.1.0")
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.0.3")
}
