package io.github.klanary.jigeumchulbal.ui.home

import io.github.klanary.jigeumchulbal.data.remote.FirstBoardingDto
import io.github.klanary.jigeumchulbal.data.remote.LegDto
import io.github.klanary.jigeumchulbal.data.remote.StepMode
import io.github.klanary.jigeumchulbal.data.remote.StepDto
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.ui.linemap.HomeSheet
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.unit.dp
import io.github.klanary.jigeumchulbal.data.local.FavoriteRouteEntity
import io.github.klanary.jigeumchulbal.routine.RoutineEntity
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** 홈 아래 패널(2차 다듬기 Task 3, 스펙 4.2). */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], qualifiers = "w411dp-h914dp-xxhdpi")
class HomePanelTest {
    @get:Rule val rule = createComposeRule()

    private val routine = RoutineEntity(
        id = 7, name = "통학", fromId = "마포", fromName = "마포", viaId = null, viaName = null,
        toId = "공덕", toName = "공덕", routeJson = "", days = 0b1111111, minuteOfDay = 8 * 60 + 10,
    )
    private fun fav(id: Long) = FavoriteRouteEntity(id, "a$id", "출발$id", null, null, "b$id", "도착$id", 0)

    private fun set(
        routines: List<RoutineEntity> = listOf(routine), favorites: List<FavoriteRouteEntity> = emptyList(),
        onRoutine: (RoutineEntity) -> Unit = {}, onAll: () -> Unit = {}, daily: DailyRoute? = null, onAlert: (RouteDto) -> Unit = {},
    ) = rule.setContent {
        AppTheme(darkTheme = false) {
            Box(Modifier.fillMaxSize()) {
                HomeSheet("홈", 0.5f, Modifier.align(Alignment.BottomCenter).testTag("panel")) {
                    HomePanel(routines, favorites, onRoutine = onRoutine, onAllRoutines = onAll, daily = daily, now = 0, onDailyAlert = onAlert)
                }
            }
        }
    }

    private val step = StepDto(mode = StepMode.SUBWAY, durationSec = 240, distanceM = 0, lineName = "5호선", stops = listOf("마포", "공덕"))
    private val route = RouteDto(
        id = "r", type = "SUBWAY", totalSec = 240, distanceM = 0, transfers = 0, legs = listOf(LegDto(listOf(step))),
        firstBoarding = FirstBoardingDto(stationId = "마포", lineName = "5호선", secToBoarding = 0, allWalkBeforeBoarding = true), departAt = "1970-01-01T09:07:00+09:00", arriveAt = "1970-01-01T09:11:00+09:00",
    )

    /** 매일 가는 길은 열자마자 답이 보이고, 한 번에 알림이 켜진다. */
    @Test fun dailyRouteAnswersAndStartsTheAlertInOneTap() {
        val started = mutableListOf<String>()
        set(favorites = listOf(fav(1), fav(2)), daily = DailyRoute(1, route, 0), onAlert = { started += it.id })
        rule.onNodeWithText("7분 뒤 출발").assertExists()
        rule.onNodeWithText(Copy.PRE_BOARDING_ALERT).performClick()
        assertEquals(listOf("r"), started)
        rule.onAllNodesWithText("출발1 → 도착1", substring = true).assertCountEquals(1) // 카드와 줄에 두 번 나오지 않는다
    }

    @Test fun aLateAnswerSaysItIsLate() {
        set(favorites = listOf(fav(1)), daily = DailyRoute(1, route, 0, stale = true))
        rule.onNodeWithText("7분 뒤 출발").assertExists()
        rule.onNodeWithText(Copy.STALE).assertExists()
    }

    /** 눌리지 않는 버튼은 까닭을 말한다. */
    @Test fun anAlertThatCannotStartSaysWhy() {
        set(favorites = listOf(fav(1)), daily = DailyRoute(1, route.copy(firstBoarding = null), 0))
        rule.onNodeWithText(Copy.PRE_BOARDING_ALERT).assertIsNotEnabled()
        rule.onNodeWithText(Copy.NO_REALTIME_FOR_ROUTE).assertExists()
    }

    @Test fun tappingRoutineCallsOnRoutine() {
        val tapped = mutableListOf<Long>()
        set(onRoutine = { tapped += it.id })
        rule.onNodeWithText("통학").performClick()
        assertEquals(listOf(7L), tapped)
    }

    @Test fun allRoutinesLinkOpens() {
        var opened = 0
        set(onAll = { opened++ })
        rule.onNodeWithText(Copy.ALL_ROUTINES).performClick()
        assertEquals(1, opened)
    }

    /** 즐겨찾는 경로가 많아도 패널이 노선도를 절반 넘게 덮지 않는다(Review Focus 5). */
    @Test fun panelNeverCoversHalfTheScreen() {
        set(favorites = (1L..10L).map(::fav))
        val b = rule.onNodeWithTag("panel").getUnclippedBoundsInRoot()
        val h = b.bottom - b.top
        assertTrue("panel height $h", h <= 457.dp)
    }
}
