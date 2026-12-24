package io.github.klanary.jigeumchulbal.ui.linemap

import android.graphics.Picture
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.click
import androidx.compose.ui.test.doubleClick
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipe
import androidx.compose.ui.unit.dp
import io.github.klanary.jigeumchulbal.ui.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

/** 노선도 누르기: 역은 바로 열리고, 확대(두 번 누르기)와 끌기는 역을 열지 않는다. */
@RunWith(RobolectricTestRunner::class)
class LineMapCanvasTapTest {
    @get:Rule val rule = createComposeRule()
    private val tapped = mutableListOf<String>()
    private var transform = MapTransform(1f, 0f, 0f)
    private val station = Offset(100f, 100f)
    private val empty = Offset(220f, 220f)

    @Before fun show() = rule.setContent {
        AppTheme {
            Box(Modifier.size(300.dp).testTag("map")) {
                LineMapCanvas(
                    LineMapStations(300f, 300f, listOf(MapStation("시청", 100f, 100f))), Picture(), MapRoute(), emptyList(), { 0 },
                    onStationTap = { tapped += it.id }, initial = transform, onTransformChanged = { transform = it },
                )
            }
        }
    }

    @Test fun stationOpensWithoutWaitingForASecondTap() {
        rule.mainClock.autoAdvance = false
        rule.onNodeWithTag("map").performTouchInput { click(station) }
        rule.mainClock.advanceTimeByFrame()
        assertEquals(listOf("시청"), tapped)
    }

    @Test fun doubleTapOnAStationOpensItOnceAndDoesNotZoom() {
        rule.onNodeWithTag("map").performTouchInput { doubleClick(station) }
        rule.waitForIdle()
        assertEquals(listOf("시청"), tapped)
        assertEquals(1f, transform.scale)
    }

    @Test fun doubleTapOnEmptyMapZooms() {
        rule.onNodeWithTag("map").performTouchInput { doubleClick(empty) }
        rule.waitForIdle()
        assertTrue(tapped.isEmpty())
        assertTrue("${transform.scale}", transform.scale > 1f)
    }

    @Test fun draggingFromAStationOnlyMovesTheMap() {
        rule.onNodeWithTag("map").performTouchInput { swipe(station, Offset(200f, 200f)) }
        rule.waitForIdle()
        assertTrue(tapped.isEmpty())
        assertTrue(transform.offsetX > 0f)
    }
}
