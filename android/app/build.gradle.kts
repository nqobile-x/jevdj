import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

fun readEnvOrLocalProp(key: String, altKey: String? = null): String {
    val rootEnv = rootProject.file("../.env")
    if (rootEnv.exists()) {
        val props = Properties()
        rootEnv.inputStream().use { props.load(it) }
        val v = props.getProperty(key)?.trim()?.trim('"')
            ?: altKey?.let { props.getProperty(it)?.trim()?.trim('"') }
        if (!v.isNullOrBlank()) return v
    }
    val localPropsFile = rootProject.file("local.properties")
    if (localPropsFile.exists()) {
        val lp = Properties()
        localPropsFile.inputStream().use { lp.load(it) }
        val v = lp.getProperty(key)?.trim()?.trim('"')
            ?: altKey?.let { lp.getProperty(it)?.trim()?.trim('"') }
        if (!v.isNullOrBlank()) return v
    }
    return ""
}

val groqKey = readEnvOrLocalProp("GROQ_API_KEY", "Groq_Api_Key")
val jevKey = readEnvOrLocalProp("TYPESAFE_API_KEY", "Jev_Api_key")

android {
    namespace = "com.nqdj.app"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.nqdj.app"
        minSdk = 26
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        buildConfigField("String", "GROQ_API_KEY", "\"$groqKey\"")
        buildConfigField("String", "JEV_API_KEY", "\"$jevKey\"")
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
    }

    packaging {
        resources {
            excludes += "/META-INF/{AL2.0,LGPL2.1}"
        }
    }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2025.02.00")
    implementation(composeBom)
    androidTestImplementation(composeBom)

    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")

    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")

    debugImplementation("androidx.compose.ui:ui-tooling")
    debugImplementation("androidx.compose.ui:ui-test-manifest")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.9.0")
    testImplementation("org.json:json:20240303")

    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
}
