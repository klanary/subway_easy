package io.github.klanary.jigeumchulbal.ui.common

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Test

/** 디자인 원칙 8: 화면의 말은 Copy.kt에, 알림의 말은 session의 두 파일에 모은다. 흩어지면 같은 뜻에 다른 말이 생긴다. */
class WordingPlaceTest {
    private val wordingFiles = setOf("Copy.kt", "Format.kt", "AlertText.kt", "OngoingContent.kt")

    /** 말이 아닌 한글: 노선·방향·역 이름, 서버의 글을 읽는 자리, 개발자만 보는 오류. */
    private val names = mapOf(
        "LineColors.kt" to "호선 경의중앙선 공항철도 경춘선 수인분당선 신분당선 우이신설선 서해선 신림선 경강선",
        "LineMapCanvas.kt" to "시청",
        "LineMapData.kt" to "서울 서울역 역",
        "TrainTrack.kt" to "역",
        "StationSheetViewModel.kt" to "인천 호선 에버라인선 의정부선 김포골드라인 내선 외선 상행 하행",
        "RoutineEditViewModel.kt" to "출발",
        "SettingsViewModel.kt" to "은 는 선택지 에 없어요",
        "AndroidServiceLauncher.kt" to "세션 서비스를 시작하지 못했어요",
    )

    @Test fun wordingLivesInTheWordingFiles() {
        val sources = File("src/main/java").walk().filter { it.extension == "kt" }.toList()
        assertEquals("말을 모으는 파일", wordingFiles, sources.map { it.name }.toSet() intersect wordingFiles)
        val scattered = sources.filter { it.name !in wordingFiles }.flatMap { file ->
            val known = names[file.name].orEmpty().split(" ").toSet()
            HANGUL.findAll(COMMENT_OR_STRING.replace(file.readText()) { it.value.takeIf { text -> text.startsWith('"') }.orEmpty() })
                .map { it.value }.filter { it !in known }.map { "${file.name}: $it" }
        }
        assertEquals(emptyList<String>(), scattered)
    }

    private companion object {
        val HANGUL = Regex("[가-힣]+")

        /** 문자열을 함께 찾아야 문자열 안의 "//"를 주석으로 보지 않는다. */
        val COMMENT_OR_STRING = Regex("""//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\\n])*"""")
    }
}
