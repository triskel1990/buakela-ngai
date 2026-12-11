import java.io.File
import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Même numéro de version que la version PC (update.py) : une seule source.
val appVersion: String = Regex("VERSION = \"([0-9.]+)\"").find(rootProject.file("../update.py").readText())!!.groupValues[1]
val parts = appVersion.split(".").map { it.toInt() }

// Clé de signature hors du dépôt (variables d'environnement) ; sans elle, signature de débogage.
val keystorePath: String? = System.getenv("ANDROID_KEYSTORE_PATH")?.takeIf { File(it).isFile }

android {
    namespace = "io.github.triskel1990.buakela"
    compileSdk = 34

    defaultConfig {
        applicationId = "io.github.triskel1990.buakela"
        minSdk = 29
        targetSdk = 34
        versionCode = parts[0] * 10000 + parts[1] * 100 + parts[2]
        versionName = appVersion
    }

    signingConfigs {
        if (keystorePath != null) {
            create("release") {
                storeFile = File(keystorePath)
                storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ANDROID_KEY_ALIAS") ?: "buakela"
                keyPassword = System.getenv("ANDROID_KEY_PASSWORD") ?: System.getenv("ANDROID_KEYSTORE_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName(if (keystorePath != null) "release" else "debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
        unitTests.all { it.environment("RELAY_PORT", System.getenv("RELAY_PORT") ?: "") }
    }
}

kotlin {
    compilerOptions { jvmTarget.set(JvmTarget.JVM_17) }
}

dependencies {
    implementation("com.github.mwiede:jsch:2.28.9") // tunnel SSH : un téléphone peut aussi servir de serveur
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303") // le vrai org.json (celui d'android.jar est vide en test)
}
