package io.github.klanary.jigeumchulbal.ui.linemap

import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.unit.Density
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.UiState
import io.github.klanary.jigeumchulbal.ui.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** 글씨를 200%로 키워도 막차·급행 표식과 [도착으로]가 한 줄로 온전히 보여야 한다. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "w360dp-h914dp-xxhdpi")
class StationSheetLargeFontTest {
    @get:Rule val rule = createComposeRule()

    @Test fun marksAndButtonsAreNotCut() {
        val train = TrainLine("인천공항2터미널", "12분", arriveAt = "23:41", isLast = true, isExpress = true, basis = Copy.BY_POSITION)
        val ui = StationSheetUi(
            name = "김포공항",
            lines = listOf("공항철도"),
            groups = listOf(DirectionTrains("공항철도", "하행", "계양", listOf(train))),
            unsupportedLines = emptyList(),
        )
        rule.setContent {
            CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density, 2f)) {
                AppTheme { StationSheetContent("김포공항", UiState.Content(ui), TripDraft()) }
            }
        }
        val screen = rule.onRoot().getUnclippedBoundsInRoot()
        for (mark in listOf(Copy.LAST_TRAIN, Copy.EXPRESS, Copy.AS_TO)) {
            val node = rule.onNodeWithText(mark, useUnmergedTree = true)
            val bounds = node.getUnclippedBoundsInRoot()
            assertTrue("$mark 오른쪽 ${bounds.right}", bounds.right <= screen.right)
            val layout = mutableListOf<TextLayoutResult>()
            node.fetchSemanticsNode().config[SemanticsActions.GetTextLayoutResult].action!!(layout)
            assertEquals("$mark 줄 수", 1, layout.single().lineCount)
            val needed = layout.single().multiParagraph.maxIntrinsicWidth
            assertTrue("$mark 폭 ${layout.single().size.width} < $needed", layout.single().size.width + 1 >= needed)
        }
    }
}
