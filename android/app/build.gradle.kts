plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.picoslot.app"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.picoslot.app"
        minSdk = 23
        targetSdk = 34
        // GitHub passes in its build number so every build gets a new version (1.0.<number>).
        val build = (project.findProperty("buildNumber") as String?)?.toIntOrNull() ?: 1
        versionCode = build
        versionName = "1.0.$build"
    }

    // A fixed signing key kept in the repo. Without it, GitHub makes a new random key on every
    // build and Android refuses to install an update over the old app.
    signingConfigs {
        getByName("debug") {
            storeFile = file("debug.keystore")
            storePassword = "android"
            keyAlias = "androiddebugkey"
            keyPassword = "android"
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    // The one-Pico controller program ships inside the app, so "Install controller" always matches this repo.
    sourceSets["main"].assets.srcDirs("../../combined", "build/generated/picoAssets")   // slot.mpy: made by CI

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}
