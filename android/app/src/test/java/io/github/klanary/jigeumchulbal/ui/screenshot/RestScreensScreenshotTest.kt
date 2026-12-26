package io.github.klanary.jigeumchulbal.ui.screenshot

import io.github.klanary.jigeumchulbal.ui.common.SheetLayout
import io.github.klanary.jigeumchulbal.ui.routedetail.SessionButtons
import io.github.klanary.jigeumchulbal.ui.routedetail.RouteSheet
import io.github.klanary.jigeumchulbal.ui.linemap.TripDraft
import androidx.activity.ComponentActivity
import androidx.compose.material3.Surface
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import io.github.klanary.jigeumchulbal.data.local.AppSettings
import io.github.klanary.jigeumchulbal.data.local.RecentSearchEntity
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.data.remote.CandidateDto
import io.github.klanary.jigeumchulbal.data.remote.LegDto
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.data.remote.RoutesDto
import io.github.klanary.jigeumchulbal.data.remote.StationDto
import io.github.klanary.jigeumchulbal.data.remote.StepDto
import io.github.klanary.jigeumchulbal.data.remote.StepMode
import io.github.klanary.jigeumchulbal.routine.RoutineEntity
import io.github.klanary.jigeumchulbal.session.AlightPoint
import io.github.klanary.jigeumchulbal.session.PointKind
import io.github.klanary.jigeumchulbal.session.SessionState
import io.github.klanary.jigeumchulbal.session.TrainPlan
import io.github.klanary.jigeumchulbal.session.WaitMode
import io.github.klanary.jigeumchulbal.session.WaitTarget
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.UiState
import io.github.klanary.jigeumchulbal.ui.routeedit.RouteFlowState
import io.github.klanary.jigeumchulbal.ui.routine.RoutineEditContent
import io.github.klanary.jigeumchulbal.ui.routine.TrainPreview
import io.github.klanary.jigeumchulbal.ui.routine.RoutineEditUi
import io.github.klanary.jigeumchulbal.ui.routine.RoutineListContent
import io.github.klanary.jigeumchulbal.ui.search.SearchContent
import io.github.klanary.jigeumchulbal.ui.search.SearchUiState
import io.github.klanary.jigeumchulbal.ui.session.SessionContent
import io.github.klanary.jigeumchulbal.ui.settings.PermissionRow
import io.github.klanary.jigeumchulbal.ui.settings.SettingsContent
import io.github.klanary.jigeumchulbal.ui.settings.SettingsUiState
import java.time.OffsetDateTime
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/**
 * 남은 화면(검색·경로 편집·경로 결과·경로 상세·루틴·세션·설정)의 상태별 현재 모습(화면 다듬기 Task 5~10, 한꺼번에 합의용).
 * 시각은 2026-11-18 08:00 KST에 고정한다.
 */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "w411dp-h914dp-xxhdpi")
class RestScreensScreenshotTest {
    @get:Rule val rule = createAndroidComposeRule<ComponentActivity>()

    private fun t(hhmm: String) = "2026-11-18T$hhmm:00+09:00"
    private val now = OffsetDateTime.parse(t("08:00")).toInstant().toEpochMilli()

    // --- 검색
    private val stations = listOf(
        StationDto("시청", "시청", listOf("1호선", "2호선"), 37.56, 126.97),
        StationDto("신촌", "신촌", listOf("2호선"), 37.55, 126.93),
        StationDto("신촌(경의중앙선)", "신촌(경의중앙선)", listOf("경의중앙선"), 37.55, 126.94),
    )
    private val recents = listOf(RecentSearchEntity(1, "마포", "마포", 0), RecentSearchEntity(2, "강남", "강남", 0))

    @Test fun searchEmpty() = rule.snapBothThemes("search_empty") { Surface { SearchContent(SearchUiState()) } }
    @Test fun searchRecents() = rule.snapBothThemes("search_recents") { Surface { SearchContent(SearchUiState(recents = recents)) } }
    @Test fun searchLoading() = rule.snapBothThemes("search_loading") { Surface { SearchContent(SearchUiState(query = "ㅅㅊ", stations = UiState.Loading)) } }
    @Test fun searchResults() = rule.snapBothThemes("search_results") { Surface { SearchContent(SearchUiState(query = "ㅅㅊ", stations = UiState.Content(stations))) } }
    @Test fun searchNone() = rule.snapBothThemes("search_none") { Surface { SearchContent(SearchUiState(query = "qqq", stations = UiState.Empty)) } }
    @Test fun searchOffline() = rule.snapBothThemes("search_offline") { Surface { SearchContent(SearchUiState(query = "시청", stations = UiState.Offline)) } }

    // --- 경로
    private fun c(no: String, dep: String, arr: String, express: Boolean = false) =
        CandidateDto(trainNo = no, departsAt = t(dep), arrivesAt = t(arr), isExpress = express)

    private val five = listOf(c("5301", "08:05", "08:09"), c("5303", "08:15", "08:20"))
    private val nine = listOf(c("9101", "08:10", "08:14"), c("9501", "08:20", "08:24", express = true), c("9103", "08:30", "08:34"))

    private fun subway(line: String, from: String, to: String, train: CandidateDto, candidates: List<CandidateDto>) = StepDto(
        mode = StepMode.SUBWAY, durationSec = 240, distanceM = 3000, lineName = line, boardStationId = from, alightStationId = to,
        stops = listOf(from, to), departsAt = train.departsAt, arrivesAt = train.arrivesAt, trainNo = train.trainNo,
        destination = "종점", candidates = candidates, source = "official",
    )

    private val walk = StepDto(mode = StepMode.WALK, durationSec = 60, distanceM = 80, guidance = "환승 통로로 1분")

    private val route = RouteDto(
        id = "r1", type = "SUBWAY", totalSec = 540, distanceM = 6000, transfers = 1,
        legs = listOf(LegDto(listOf(subway("5호선", "마포", "여의도", five[0], five), walk, subway("9호선", "여의도", "노량진", nine[0], nine)))),
        departAt = t("08:05"), arriveAt = t("08:14"),
    )
    private val route2 = route.copy(id = "r2", totalSec = 300, transfers = 0, departAt = t("08:15"), arriveAt = t("08:20"), legs = listOf(LegDto(listOf(subway("5호선", "마포", "노량진", five[1], five)))))

    private val ends = TripDraft(StationRef("마포", "마포"), null, StationRef("노량진", "노량진"))
    private val trip = RouteFlowState(trip = ends)
    private fun routeSheet(name: String, state: RouteFlowState) = rule.snapBothThemes(name) {
        Surface { RouteSheet(state.trip, state, now) { route, picks -> SessionButtons(route, picks) {} } }
    }

    private val found = UiState.Content(RoutesDto(t("08:00"), routes = listOf(route, route2)))
    @Test fun routesLoading() = routeSheet("routes_loading", trip.copy(results = UiState.Loading))
    @Test fun routesFound() = routeSheet("routes_found", trip.copy(results = found, receivedAt = now, selectedRouteId = "r1"))
    @Test fun routesVia() = routeSheet("routes_via", trip.copy(trip = ends.copy(via = StationRef("여의도", "여의도")), results = found, receivedAt = now, selectedRouteId = "r1"))
    @Test fun routesNone() = routeSheet("routes_none", trip.copy(results = UiState.Empty))
    @Test fun routesError() = routeSheet("routes_error", trip.copy(results = UiState.Error(Copy.SERVER_PROBLEM)))
    @Test fun routesOffline() = routeSheet("routes_offline", trip.copy(results = UiState.Offline))

    // --- 루틴
    private fun routine(id: Long, minute: Int, enabled: Boolean) = RoutineEntity(
        id = id, name = "통학", fromId = "마포", fromName = "마포", viaId = null, viaName = null, toId = "노량진", toName = "노량진",
        routeJson = "", days = 0b0011111, minuteOfDay = minute, enabled = enabled,
    )

    @Test fun routinesEmpty() = rule.snapBothThemes("routines_empty") { Surface { RoutineListContent(emptyList(), exactAlarm = true) } }
    @Test fun routinesList() = rule.snapBothThemes("routines_list") {
        Surface { RoutineListContent(listOf(routine(1, 7 * 60 + 30, true), routine(2, 18 * 60, false)), exactAlarm = false) }
    }

    private val edit = RoutineEditUi(name = "통학", from = StationRef("마포", "마포"), to = StationRef("노량진", "노량진"), preview = UiState.Content(TrainPreview(listOf("08:14", "08:22"), Copy.BY_TIMETABLE)))
    @Test fun routineEdit() = rule.snapBothThemes("routine_edit") { RoutineEditContent(edit) }
    @Test fun routineEditNoDays() = rule.snapBothThemes("routine_edit_nodays") { RoutineEditContent(edit.copy(days = 0, preview = UiState.Offline)) }

    // --- 세션
    private val target = WaitTarget("마포", "마포", "5호선", "여의도", "하행")
    private fun waiting(plan: TrainPlan?, failures: Int = 0, updatedAt: Long? = now) = SessionState.Waiting(
        target, WaitMode.DEPARTURE_TIMING, null, 420, 60, 180, 120, startedAt = now, deadlineAt = now + 1_800_000,
        plan = plan, failures = failures, updatedAt = updatedAt,
    )

    @Test fun sessionWaiting() = rule.snapBothThemes("session_waiting") {
        Surface { SheetLayout { SessionContent(waiting(TrainPlan(now + 420_000, now + 900_000, "방화")), now, inAppOnly = false, exactAlarms = true) } }
    }
    @Test fun sessionLoading() = rule.snapBothThemes("session_loading") {
        Surface { SheetLayout { SessionContent(waiting(null, updatedAt = null), now, inAppOnly = true, exactAlarms = true) } }
    }
    @Test fun sessionDisconnected() = rule.snapBothThemes("session_disconnected") {
        Surface { SheetLayout { SessionContent(waiting(TrainPlan(now + 420_000, now + 900_000, null), failures = 3), now, inAppOnly = false, exactAlarms = false) } }
    }
    private val stops = listOf(
        AlightPoint("여의도", false, PointKind.TRANSFER, alightAt = now + 540_000, alertAt = now + 420_000, stopsToGo = 3, nextLine = "9호선", line = "5호선"),
        AlightPoint("노량진", false, PointKind.FINAL, alightAt = now + 840_000, alertAt = now + 720_000, stopsToGo = 2, line = "9호선"),
    )

    @Test fun sessionRiding() = rule.snapBothThemes("session_riding") {
        Surface { SheetLayout { SessionContent(SessionState.Riding(stops), now, inAppOnly = false, exactAlarms = true) } }
    }

    @Test fun sessionRidingAfterTransfer() = rule.snapBothThemes("session_riding_last") {
        Surface { SheetLayout { SessionContent(SessionState.Riding(stops, nextIndex = 1), now + 600_000, inAppOnly = false, exactAlarms = true) } }
    }

    // --- 설정
    @Test fun settings() = rule.snapBothThemes("settings") {
        SettingsContent(
            SettingsUiState(AppSettings()),
            listOf(PermissionRow(Copy.PERMISSION_LOCATION, true), PermissionRow(Copy.PERMISSION_NOTIFICATIONS, false), PermissionRow(Copy.PERMISSION_EXACT_ALARM, false)),
        )
    }
}
