package io.github.klanary.jigeumchulbal.ui.routedetail

import io.github.klanary.jigeumchulbal.ui.linemap.TripActions
import io.github.klanary.jigeumchulbal.ui.linemap.TripRole
import io.github.klanary.jigeumchulbal.ui.linemap.TripDraft
import io.github.klanary.jigeumchulbal.ui.home.departsIn
import org.junit.Assert.assertNull
import java.time.Instant
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.Box
import androidx.compose.ui.unit.dp
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.performClick
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.data.remote.LegDto
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.data.remote.RoutesDto
import io.github.klanary.jigeumchulbal.data.remote.StepDto
import io.github.klanary.jigeumchulbal.data.remote.StepMode
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.UiState
import io.github.klanary.jigeumchulbal.ui.routeedit.RouteFlowState
import io.github.klanary.jigeumchulbal.ui.theme.AppTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** 경로 시트: 찾은 경로의 답과 거기서 할 수 있는 일. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35])
class RouteSheetTest {
    @get:Rule val rule = createComposeRule()

    private val step = StepDto(mode = StepMode.SUBWAY, durationSec = 240, distanceM = 0, lineName = "5호선", stops = listOf("마포", "공덕"))
    private val route = RouteDto(id = "r", type = "SUBWAY", totalSec = 240, distanceM = 0, transfers = 0, legs = listOf(LegDto(listOf(step))))
    private val trip = TripDraft(from = StationRef("마포", "마포"), to = StationRef("공덕", "공덕"))
    private fun found(vararg routes: RouteDto) = RouteFlowState(
        trip = trip, results = UiState.Content(RoutesDto("2026-11-18T08:00:00+09:00", routes = routes.toList())), selectedRouteId = routes.first().id,
    )
    private val state = found(route)

    @Test fun favoriteIconToggles() {
        var toggled = 0
        rule.setContent { AppTheme(darkTheme = false) { RouteSheet(trip, state, actions = RouteActions(toggleFavorite = { toggled++ })) } }
        rule.onNodeWithContentDescription(Copy.FAVORITE_ADD_ACTION).performClick()
        assertEquals(1, toggled)
    }

    @Test fun routineIconMakesRoutine() {
        val made = mutableListOf<String>()
        rule.setContent { AppTheme(darkTheme = false) { RouteSheet(trip, state, actions = RouteActions(makeRoutine = { made += it.id })) } }
        rule.onNodeWithContentDescription(Copy.MAKE_ROUTINE).performClick()
        assertEquals(listOf("r"), made)
    }

    /** 이미 넣은 경로는 "빼기"로 읽힌다(상태를 색이 아니라 모양·이름으로도 알린다, 최종 리뷰). */
    @Test fun favoritedRouteOffersRemove() {
        rule.setContent { AppTheme(darkTheme = false) { RouteSheet(trip, state.copy(isFavorite = true)) } }
        rule.onNodeWithContentDescription(Copy.FAVORITE_REMOVE_ACTION).assertExists()
    }

    @Test fun otherRouteIsOneTapAway() {
        val picked = mutableListOf<String>()
        val slower = route.copy(id = "slow", totalSec = 900, legs = listOf(LegDto(listOf(step.copy(lineName = "6호선")))))
        rule.setContent { AppTheme { RouteSheet(trip, found(route, slower), actions = RouteActions(select = { picked += it })) } }
        rule.onNodeWithText("6호선", substring = true).performClick()
        assertEquals(listOf("slow"), picked)
    }

    /** 경로를 보는 중에도 출발·경유·도착을 눌러 다시 검색하고, 경유를 취소한다. */
    @Test fun tripCanBeChangedFromTheRoute() {
        val picked = mutableListOf<TripRole>()
        var swapped = 0
        var removed = 0
        var cleared = 0
        val via = trip.copy(via = StationRef("애오개", "애오개"))
        val change = TripActions(pick = { picked += it }, swap = { swapped++ }, removeVia = { removed++ }, clear = { cleared++ })
        rule.setContent { AppTheme { RouteSheet(via, state.copy(trip = via), tripActions = change) } }
        for (slot in listOf(Copy.ORIGIN, Copy.VIA, Copy.DEST)) rule.onNodeWithText(slot).performClick()
        assertEquals(listOf(TripRole.FROM, TripRole.VIA, TripRole.TO), picked)
        rule.onNodeWithContentDescription(Copy.REMOVE_VIA).performClick()
        rule.onNodeWithContentDescription(Copy.SWAP).performClick()
        assertEquals(1 to 1, removed to swapped)
        rule.onNodeWithContentDescription(Copy.CLEAR_TRIP).performClick()
        assertEquals(1, cleared)
    }

    /** 어림한 시각은 가장 먼저 읽는 줄에서도 어림이라고 말한다(제품 원칙 2). */
    @Test fun roughTimesSayTheyAreRough() {
        fun answer(rough: Boolean) = found(
            route.copy(
                departAt = "2026-11-18T08:05:00+09:00", arriveAt = "2026-11-18T08:09:00+09:00",
                legs = listOf(LegDto(listOf(step.copy(departsAt = "2026-11-18T08:05:00+09:00", arrivesAt = "2026-11-18T08:09:00+09:00", estimated = rough)))),
            ),
        )
        var shown by mutableStateOf(answer(rough = true))
        rule.setContent { AppTheme { RouteSheet(trip, shown, eight) } }
        rule.onNodeWithText("08:05 출발 → 08:09 도착 (어림)").assertExists()
        shown = answer(rough = false)
        rule.onNodeWithText("08:05 출발 → 08:09 도착").assertExists()
    }

    /** 제품 원칙 2: 어디서 온 시각인지 숨기지 않는다. */
    @Test fun answerSaysWhereTheTimesComeFrom() {
        val two = route.copy(
            departAt = "2026-11-18T08:05:00+09:00", arriveAt = "2026-11-18T08:09:00+09:00",
            legs = listOf(LegDto(listOf(step.copy(source = "official"), step.copy(source = "measured")))),
        )
        rule.setContent { AppTheme { RouteSheet(trip, found(two), eight) } }
        rule.onNodeWithText("· ${Copy.BY_TIMETABLE} · ${Copy.BY_MEASURED}", substring = true).assertExists()
    }

    @Test fun laterTrainsThatFailedToLoadAreMentioned() {
        val timed = route.copy(legs = listOf(LegDto(listOf(step.copy(departsAt = "2026-11-18T08:05:00+09:00", arrivesAt = "2026-11-18T08:09:00+09:00")))))
        rule.setContent { AppTheme { RouteSheet(trip, found(timed).copy(laterFailed = 0), eight) } }
        rule.onNodeWithText(Copy.LATER_FAILED).assertExists()
    }

    @Test fun failedSearchKeepsTheTripAndOffersRetry() {
        var retried = 0
        rule.setContent { AppTheme { RouteSheet(trip, RouteFlowState(trip = trip, results = UiState.Offline), actions = RouteActions(retry = { retried++ })) } }
        rule.onNodeWithText("마포").assertExists()
        rule.onNodeWithText(Copy.RETRY).performClick()
        assertEquals(1, retried)
    }

    @Test fun alertButtonStaysVisibleBelowALongRoute() {
        val long = route.copy(legs = listOf(LegDto(List(12) { step })))
        rule.setContent {
            AppTheme { Box(Modifier.height(500.dp)) { RouteSheet(trip, found(long), sessionButtons = { _, _ -> Text("알림 버튼") }) } }
        }
        rule.onNodeWithText("알림 버튼").assertIsDisplayed()
    }

    /** 이미 탄 사람을 위한 버튼은 진동 알림을 켰을 때만 나온다. */
    @Test fun alightAlertAppearsWithVibration() {
        rule.setContent { AppTheme { SessionButtons(route, followsTrain = false, startSession = {}) } }
        rule.onNodeWithText(Copy.START_ALIGHT_ALERT).assertDoesNotExist()
        rule.onNodeWithText(Copy.VIBRATION_ALERTS).performClick()
        rule.onNodeWithText(Copy.START_ALIGHT_ALERT).assertExists()
    }

    private fun leaving(at: String) = route.copy(departAt = "2026-11-18T$at+09:00")
    private val eight = Instant.parse("2026-11-17T23:00:00Z").toEpochMilli()

    @Test fun departureCountsDownThenStops() {
        assertEquals("6분 뒤 출발", departsIn(leaving("08:06:30"), eight))
        assertEquals(Copy.DEPARTS_SOON, departsIn(leaving("08:00:59"), eight))
        assertEquals("09:30 출발", departsIn(leaving("09:30:00"), eight))
        assertNull(departsIn(leaving("07:59:00"), eight))
        assertNull(departsIn(route, eight))
    }
}
