package io.github.klanary.jigeumchulbal.ui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasStateDescription
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isToggleable
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performSemanticsAction
import io.github.klanary.jigeumchulbal.routine.RoutineEntity
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.InlineTimeWheels
import io.github.klanary.jigeumchulbal.ui.common.SwitchRow
import io.github.klanary.jigeumchulbal.ui.routine.RoutineEditContent
import io.github.klanary.jigeumchulbal.ui.routine.RoutineEditUi
import io.github.klanary.jigeumchulbal.ui.routine.RoutineListContent
import io.github.klanary.jigeumchulbal.ui.search.SearchContent
import io.github.klanary.jigeumchulbal.ui.search.SearchUiState
import io.github.klanary.jigeumchulbal.ui.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** 디자인 원칙 6: 화면 읽기만으로도 핵심 일을 끝낼 수 있다. 여기서는 화면 읽기가 받는 정보만 본다. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
class ScreenReaderTest {
    @get:Rule val rule = createComposeRule()

    private fun show(content: @Composable () -> Unit) = rule.setContent { AppTheme(darkTheme = false) { content() } }

    /** 화면 읽기에서 위아래로 쓸어 값을 바꾸는 것과 같다. */
    private fun move(name: String, to: Float) {
        rule.onNodeWithContentDescription(name).performSemanticsAction(SemanticsActions.SetProgress) { it(to) }
        rule.waitForIdle()
    }

    private fun assertReads(name: String, value: String) =
        rule.onNode(hasContentDescription(name) and hasStateDescription(value)).assertExists()

    @Test fun timeCanBeReadAndChanged() {
        var got: Pair<Int, Int>? = null
        show { InlineTimeWheels(8, 30, onChange = { h, m -> got = h to m }) }
        assertReads("오전·오후", "오전")
        assertReads("시", "8")
        assertReads("분", "30")
        move("오전·오후", 0.05f) // 두 칸짜리도 한 번에 바뀐다(안드로이드는 폭의 1/20만 옮기라고 한다)
        move("시", 9f)
        move("분", 29f)
        assertReads("오전·오후", "오후")
        assertEquals(21 to 29, got)
        rule.onAllNodesWithText("10").assertCountEquals(0) // 옆 숫자를 따로 읽지 않는다
    }

    @Test fun switchReadsItsNameAndTurnsOnFromTheWholeRow() {
        var on by mutableStateOf(false)
        show { SwitchRow(Copy.VIBRATION_ALERTS, on, { on = it }) }
        val row = rule.onNode(isToggleable() and hasText(Copy.VIBRATION_ALERTS))
        row.assertIsOff().performClick()
        row.assertIsOn()
    }

    @Test fun recentRoutesButtonHasAName() {
        show { SearchContent(SearchUiState()) }
        rule.onNodeWithContentDescription(Copy.RECENT_ROUTES).performClick()
        rule.onNodeWithContentDescription(Copy.FIND_STATION).assertExists()
    }

    @Test fun walkSliderReadsMinutes() {
        show { RoutineEditContent(RoutineEditUi(walkMin = 5)) }
        assertReads(Copy.ROUTINE_WALK, "5분")
    }

    @Test fun routineInTheListSaysWhichOneTheSwitchIsForAndHowToDelete() {
        val routine = RoutineEntity(
            id = 1, name = "출근", fromId = "마포", fromName = "마포", viaId = null, viaName = null,
            toId = "공덕", toName = "공덕", routeJson = "", days = 1, minuteOfDay = 8 * 60,
        )
        show { RoutineListContent(listOf(routine), exactAlarm = true) }
        rule.onNode(isToggleable() and hasContentDescription("08:00 마포 → 공덕")).assertExists()
        rule.onNode(SemanticsMatcher("길게 누르면 삭제") { it.config.getOrNull(SemanticsActions.OnLongClick)?.label == Copy.DELETE }).assertExists()
    }
}
