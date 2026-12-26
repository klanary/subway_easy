package io.github.klanary.jigeumchulbal.ui.session

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import io.github.klanary.jigeumchulbal.session.AlightPoint
import io.github.klanary.jigeumchulbal.session.PointKind
import io.github.klanary.jigeumchulbal.session.SessionState
import io.github.klanary.jigeumchulbal.ui.common.formatClock
import io.github.klanary.jigeumchulbal.ui.theme.AppTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
class SessionContentTest {
    @get:Rule val rule = createComposeRule()

    @Test fun ridingSaysSoonInTheLastMinute() {
        val point = AlightPoint("홍대입구", false, PointKind.FINAL, alightAt = 300_000, alertAt = 180_000, stopsToGo = 2)
        var now by mutableLongStateOf(1_000)
        rule.setContent {
            AppTheme { SessionContent(SessionState.Riding(listOf(point)), now, inAppOnly = false, exactAlarms = true) }
        }
        rule.onNodeWithText("약 4분 뒤 · ${formatClock(300_000)} 도착 예정").assertExists()
        now = 241_000
        rule.onNodeWithText("곧 도착해요").assertExists()
    }
}
