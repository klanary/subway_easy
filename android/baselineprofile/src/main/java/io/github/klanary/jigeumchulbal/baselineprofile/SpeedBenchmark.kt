package io.github.klanary.jigeumchulbal.baselineprofile

import androidx.benchmark.macro.CompilationMode
import androidx.benchmark.macro.ExperimentalMetricApi
import androidx.benchmark.macro.StartupMode
import androidx.benchmark.macro.StartupTimingMetric
import androidx.benchmark.macro.TraceSectionMetric
import androidx.benchmark.macro.junit4.MacrobenchmarkRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * 막 설치한 상태(미리 컴파일한 코드 없음)와, 폰이 쉬는 동안 프로필대로 컴파일해 둔 상태를 잰다.
 * GitHub에서 받은 설치 파일은 앞의 상태로 시작해 뒤의 상태가 된다.
 */
@RunWith(AndroidJUnit4::class)
class SpeedBenchmark {
    @get:Rule
    val rule = MacrobenchmarkRule()

    @Test
    fun startJustInstalled() = start(CompilationMode.None())

    @Test
    fun startWithProfile() = start(CompilationMode.Partial())

    @Test
    fun findRouteJustInstalled() = route(CompilationMode.None())

    @Test
    fun findRouteWithProfile() = route(CompilationMode.Partial())

    private fun start(compiled: CompilationMode) = rule.measureRepeated(
        packageName = targetApp,
        metrics = listOf(StartupTimingMetric()),
        compilationMode = compiled,
        startupMode = StartupMode.COLD,
        iterations = 10,
    ) {
        openHome()
    }

    /**
     * 화면을 구성하고 배치하는 데 쓴 시간의 합. 화면 한 장의 시간(FrameTimingMetric)은 쓰지 않는다. 에뮬레이터에서는
     * 그래픽 처리에 묶여, 앱을 어떻게 컴파일해도 같은 값이 나왔다(2026-12-25).
     */
    @OptIn(ExperimentalMetricApi::class)
    private fun route(compiled: CompilationMode) = rule.measureRepeated(
        packageName = targetApp,
        metrics = listOf("Recomposer:recompose", "AndroidOwner:measureAndLayout").map {
            TraceSectionMetric(it, TraceSectionMetric.Mode.Sum)
        },
        compilationMode = compiled,
        iterations = 5,
        // StartupMode.COLD는 여기서 연 앱을 재기 직전에 끈다. 켜는 시간은 빼고 재려고 직접 끄고 연다.
        setupBlock = {
            killProcess()
            openHome()
        },
    ) {
        findRoute()
    }
}
