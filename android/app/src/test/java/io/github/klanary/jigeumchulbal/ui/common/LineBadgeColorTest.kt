package io.github.klanary.jigeumchulbal.ui.common

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** 호선 배지의 글자는 작으므로 모든 호선에서 바탕과의 대비가 4.5:1 이상이어야 한다(WCAG AA). */
class LineBadgeColorTest {
    private fun contrast(a: Color, b: Color): Float {
        val (hi, lo) = listOf(a.luminance(), b.luminance()).sortedDescending()
        return (hi + 0.05f) / (lo + 0.05f)
    }

    @Test fun everyLineIsReadable() {
        (LINE_COLORS.keys + "모르는 호선").forEach {
            val ratio = contrast(Color(lineColor(it)), badgeTextColor(lineColor(it)))
            assertTrue("$it 대비 $ratio", ratio >= 4.5f)
        }
    }

    @Test fun darkLinesKeepWhiteText() {
        listOf("1호선", "신분당선", "경강선").forEach {
            assertEquals(it, Color.White, badgeTextColor(lineColor(it)))
        }
    }
}
