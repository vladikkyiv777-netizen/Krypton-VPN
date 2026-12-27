plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}
android {
    namespace = "com.kokon.vpn"
    compileSdk = 36
    defaultConfig {
        applicationId = "com.kryptonvpn.app"   // замените на свой уникальный ID до загрузки в Play
        minSdk = 26
        targetSdk = 36
        versionCode = 1
        versionName = "0.1"
        // Ставьте true только когда приложение действительно шифрует трафик.
        buildConfigField("boolean", "VPN_READY", "false")
        // Адрес вашей админки. Можно несколько через запятую: запасные на случай блокировки.
        buildConfigField("String", "API_URLS", "\"https://vpn.example.com/api/servers\"")
    }
    buildFeatures { buildConfig = true }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
}
dependencies {
    implementation(files("libs/libv2ray.aar"))
    implementation("com.android.billingclient:billing-ktx:9.2.1")
}

kotlin {
    compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) }
}
