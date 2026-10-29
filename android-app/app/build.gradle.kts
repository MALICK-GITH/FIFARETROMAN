plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.google.gms.google-services")
}

android {
    namespace = "com.oracxpred.android"
    compileSdk = 35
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
        versionCode = 11
        versionName = "1.5.1"
    }
}

dependencies {
    implementation("org.jsoup:jsoup:1.23.2")
    implementation("com.caverock:androidsvg-aar:1.4")
    implementation("androidx.work:work-runtime-ktx:2.10.0")
    implementation("com.google.firebase:firebase-messaging:24.1.0")
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.0.3")
}
