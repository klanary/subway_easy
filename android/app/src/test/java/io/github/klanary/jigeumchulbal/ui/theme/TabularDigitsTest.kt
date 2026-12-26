package io.github.klanary.jigeumchulbal.ui.theme

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.text.TextMeasurer
import androidx.compose.ui.text.rememberTextMeasurer
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** 남은 분과 시각이 바뀌어도 줄이 흔들리지 않는다(디자인 원칙 1): 어느 글자 단계에서든 숫자의 폭이 같다. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35])
class TabularDigitsTest {
    @get:Rule val rule = createComposeRule()

    @Test fun everyTextStyleHasDigitsOfOneWidth() {
        lateinit var measurer: TextMeasurer
        rule.setContent { measurer = rememberTextMeasurer() }
        rule.waitForIdle()
        val styles = with(AppTypography) {
            mapOf(
                "headlineMedium" to headlineMedium, "headlineSmall" to headlineSmall, "titleLarge" to titleLarge, "titleMedium" to titleMedium,
                "titleSmall" to titleSmall, "bodyLarge" to bodyLarge, "bodyMedium" to bodyMedium, "bodySmall" to bodySmall,
                "labelLarge" to labelLarge, "labelMedium" to labelMedium, "labelSmall" to labelSmall,
            )
        }
        val uneven = styles.filterValues { measurer.measure("11:11", it).size.width != measurer.measure("08:48", it).size.width }
        assertEquals(emptySet<String>(), uneven.keys)
    }
}
