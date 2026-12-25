import java.util.Properties
import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
    alias(libs.plugins.ksp)
    alias(libs.plugins.roborazzi)
    alias(libs.plugins.androidx.baselineprofile)
}

// 서버 주소와 지도 키는 커밋하지 않는 local.properties에서 읽는다(스펙 7.5).
// 파일이나 값이 없으면(CI 등) 기본값으로 빌드한다.
val localProperties = Properties().apply {
    val file = rootProject.file("local.properties")
    if (file.exists()) file.inputStream().use { load(it) }
}

fun localProperty(name: String, default: String): String =
    localProperties.getProperty(name)?.trim()?.takeIf { it.isNotEmpty() } ?: default

fun quoted(value: String): String = "\"" + value.replace("\\", "\\\\").replace("\"", "\\\"") + "\""

// 배포용 키는 저장소 밖에 있다. android/release.ps1이 위치와 비밀번호를 환경 변수로 넘긴다.
// 없으면(CI·평소 개발) 배포용 빌드는 서명되지 않은 채로 만들어진다.
val releaseKeystore: String? = System.getenv("JIGEUM_KEYSTORE")

android {
    namespace = "io.github.klanary.jigeumchulbal"
    compileSdk = 36

    defaultConfig {
        applicationId = "io.github.klanary.jigeumchulbal"
        minSdk = 26
        targetSdk = 36
        versionCode = 6
        versionName = "0.1.5"

        buildConfigField(
            "String", "SERVER_BASE_URL",
            quoted(localProperty("server.baseUrl", "http://10.0.2.2:8000/")),
        )
    }

    signingConfigs {
        if (releaseKeystore != null) {
            create("release") {
                storeFile = file(releaseKeystore)
                storePassword = System.getenv("JIGEUM_KEY_PASSWORD")
                keyAlias = "jigeumchulbal"
                keyPassword = System.getenv("JIGEUM_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.findByName("release")
            // 안 쓰는 코드와 리소스를 뺀다(R8)
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }

    // 앱은 한국어만 쓴다. 라이브러리에 든 다른 언어의 번역은 뺀다
    androidResources {
        localeFilters += "ko"
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    testOptions {
        unitTests.isIncludeAndroidResources = true
    }
}

// 재는 앱은 이름을 달리해, 깔려 있는 앱(다른 키로 서명됨)을 덮거나 지우지 않는다.
androidComponents {
    onVariants { variant ->
        if (variant.buildType in setOf("benchmarkRelease", "nonMinifiedRelease")) {
            variant.applicationId.set("io.github.klanary.jigeumchulbal.bench")
        }
    }
}

// 상태별 스크린샷 기준 이미지는 저장소에 남긴다(화면 다듬기 스펙 5.3).
roborazzi {
    outputDir.set(file("src/test/screenshots"))
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
    }
}

dependencies {
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.ui.tooling.preview)
    implementation(libs.androidx.compose.material3)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.navigation.compose)
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.androidsvg)
    implementation(libs.androidx.core.splashscreen)
    implementation(libs.retrofit)
    implementation(libs.retrofit.converter.kotlinx.serialization)
    implementation(libs.okhttp)
    implementation(libs.okhttp.logging.interceptor)
    implementation(libs.androidx.room.runtime)
    implementation(libs.androidx.room.ktx)
    ksp(libs.androidx.room.compiler)
    implementation(libs.androidx.datastore.preferences)
    implementation(libs.play.services.location)
    implementation(libs.kotlinx.coroutines.play.services)
    implementation(libs.androidx.profileinstaller)
    baselineProfile(project(":baselineprofile"))
    debugImplementation(libs.androidx.compose.ui.tooling)

    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.robolectric)
    testImplementation(libs.androidx.test.core)
    testImplementation(platform(libs.androidx.compose.bom))
    testImplementation(libs.androidx.compose.ui.test.junit4)
    testImplementation(libs.roborazzi)
    testImplementation(libs.roborazzi.compose)
    testImplementation(libs.roborazzi.junit.rule)
    debugImplementation(libs.androidx.compose.ui.test.manifest)
}
