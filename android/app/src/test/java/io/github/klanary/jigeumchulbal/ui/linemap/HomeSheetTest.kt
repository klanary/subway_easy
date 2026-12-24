package io.github.klanary.jigeumchulbal.ui.linemap

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipe
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** 시트 손잡이: 누르거나 끌면 펼쳐지고 접히며, 끄는 동안 따라오고, 역 시트는 아래로 끌어 닫는다. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], qualifiers = "w360dp-h800dp")
class HomeSheetTest {
    @get:Rule val rule = createComposeRule()
    private var dismissed = 0

    private fun show(content: Dp = 2000.dp, dismissable: Boolean = true) = rule.setContent {
        AppTheme {
            Box(Modifier.fillMaxSize()) {
                HomeSheet("시청", 0.5f, Modifier.align(Alignment.BottomCenter).testTag("sheet"), onDismiss = if (dismissable) ({ dismissed++ }) else null) {
                    Column {
                        Box(Modifier.fillMaxWidth().height(48.dp).testTag("header"))
                        Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState())) { Box(Modifier.height(content)) }
                    }
                }
            }
        }
    }

    private val height get() = rule.onNodeWithTag("sheet").getUnclippedBoundsInRoot().run { bottom - top }
    private fun drag(by: Dp, millis: Long = 1500) = rule.onNodeWithTag("header").performTouchInput { swipe(center, center + Offset(0f, by.toPx()), millis) }

    @Test fun handleTapExpandsAndCollapses() {
        show()
        assertEquals(400f, height.value, 1f)
        rule.onNodeWithContentDescription(Copy.EXPAND).performClick()
        assertEquals(720f, height.value, 1f)
        rule.onNodeWithContentDescription(Copy.COLLAPSE).performClick()
        assertEquals(400f, height.value, 1f)
    }

    @Test fun sheetFollowsTheFinger() {
        show()
        // 시트가 움직이므로 화면 전체를 기준으로 끈다. 손잡이 줄(위에서 약 436dp)을 잡는다.
        rule.onRoot().performTouchInput { down(Offset(180.dp.toPx(), 436.dp.toPx())) }
        for (y in 421 downTo 286 step 15) rule.onRoot().performTouchInput { moveTo(Offset(180.dp.toPx(), y.dp.toPx())) }
        // 손을 떼기 전에 이미 커졌다. 이 환경은 움직임을 두 번에 한 번만 전해 거리까지는 못 잰다(에뮬레이터에서는 1:1, 2026-12-25).
        assertTrue("$height", height > 450.dp && height < 560.dp)
        rule.onRoot().performTouchInput { up() }
        assertEquals(720f, height.value, 1f)
    }

    @Test fun slowDragOfTheHeaderExpandsThenCollapses() {
        show()
        drag((-120).dp)
        assertEquals(720f, height.value, 1f)
        drag(120.dp)
        assertEquals(400f, height.value, 1f)
        assertEquals(0, dismissed)
    }

    @Test fun pullingTheCollapsedSheetDownDismissesIt() {
        show()
        drag(150.dp)
        assertEquals(1, dismissed)
    }

    @Test fun aSmallPullSpringsBack() {
        show()
        drag(35.dp)
        assertEquals(0, dismissed)
        assertEquals(400f, height.value, 1f)
        rule.onNodeWithTag("sheet").assertIsDisplayed()
    }

    /** 더 보일 것이 없으면 펼치기를 내놓지 않는다. */
    @Test fun shortSheetHasNothingToExpand() {
        show(content = 100.dp, dismissable = false)
        rule.onNodeWithContentDescription(Copy.EXPAND).assertDoesNotExist()
        drag((-120).dp)
        assertEquals(172f, height.value, 1f)
    }
}
