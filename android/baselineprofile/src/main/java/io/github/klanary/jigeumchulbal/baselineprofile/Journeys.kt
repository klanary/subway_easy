package io.github.klanary.jigeumchulbal.baselineprofile

import androidx.benchmark.macro.MacrobenchmarkScope
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.BySelector
import androidx.test.uiautomator.UiObject2
import androidx.test.uiautomator.Until

val targetApp: String
    get() = InstrumentationRegistry.getArguments().getString("targetAppId") ?: error("targetAppId가 없습니다")

private const val WAIT_MS = 20_000L

private fun MacrobenchmarkScope.find(selector: BySelector): UiObject2 =
    device.wait(Until.findObject(selector), WAIT_MS)
        ?: error("화면에 없습니다: $selector. 보이는 글자: ${device.findObjects(By.textContains("")).map { it.text }}")

/** 시트가 움직이는 동안 누르면 빗나가므로 멈춘 뒤에 누른다. */
private fun MacrobenchmarkScope.tap(selector: BySelector) {
    find(selector)
    device.waitForIdle()
    find(selector).click()
}

fun MacrobenchmarkScope.openHome() {
    pressHome()
    startActivityAndWait()
    find(By.text("어디로 갈까요?"))
}

/** 검색해서 역 시트를 연다. 검색 칸에도 같은 글자가 있어 결과는 마지막 것을 누른다. */
private fun MacrobenchmarkScope.pickStation(name: String, line: String) {
    find(By.clazz("android.widget.EditText")).text = name
    find(By.textContains(line))
    device.waitForIdle()
    device.findObjects(By.text(name)).last().click()
}

/** 매일 쓰는 길: 역을 찾아 다음 열차를 보고, 출발과 도착을 정해 경로까지 본다. */
fun MacrobenchmarkScope.findRoute() {
    tap(By.text("어디로 갈까요?"))
    pickStation("강남", "신분당선")
    tap(By.text("도착으로"))
    find(By.text("역 검색"))
    tap(By.text("출발"))
    pickStation("마포", "5호선")
    find(By.text("출발할 때 알려 주기"))
    device.waitForIdle()
}
