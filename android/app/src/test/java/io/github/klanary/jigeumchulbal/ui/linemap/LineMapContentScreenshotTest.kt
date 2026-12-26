package io.github.klanary.jigeumchulbal.ui.linemap

import io.github.klanary.jigeumchulbal.ui.search.SearchUiState
import io.github.klanary.jigeumchulbal.ui.search.SearchContent
import io.github.klanary.jigeumchulbal.ui.routedetail.SessionButtons
import io.github.klanary.jigeumchulbal.ui.routedetail.RouteSheet
import io.github.klanary.jigeumchulbal.ui.common.UiState
import io.github.klanary.jigeumchulbal.ui.routeedit.RouteFlowState
import io.github.klanary.jigeumchulbal.data.remote.FirstBoardingDto
import io.github.klanary.jigeumchulbal.data.remote.LegDto
import io.github.klanary.jigeumchulbal.data.remote.StepMode
import io.github.klanary.jigeumchulbal.data.remote.StepDto
import io.github.klanary.jigeumchulbal.data.remote.RoutesDto
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.ui.home.DailyRoute
import io.github.klanary.jigeumchulbal.ui.home.HomePanel
import androidx.compose.runtime.Composable
import android.content.Context
import android.graphics.Picture
import androidx.test.core.app.ApplicationProvider
import com.caverock.androidsvg.SVG
import io.github.klanary.jigeumchulbal.data.local.FavoriteRouteEntity
import io.github.klanary.jigeumchulbal.routine.RoutineEntity
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.screenshot.snapBothThemes
import androidx.activity.ComponentActivity
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** 노선도 홈의 상태별 모습(화면 다듬기 Task 3). */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "w411dp-h914dp-xxhdpi")
class LineMapContentScreenshotTest {
    @get:Rule val rule = createAndroidComposeRule<ComponentActivity>()
    private val context = ApplicationProvider.getApplicationContext<Context>()
    private val map: LineMapStations by lazy {
        parseLineMapStations(context.assets.open(LINEMAP_STATIONS_ASSET).bufferedReader().use { it.readText() })
    }
    private val picture: Picture by lazy { SVG.getFromAsset(context.assets, LINEMAP_SVG_ASSET).renderToPicture() }
    private val ready get() = LineMapUiState(map = map)

    private val favorites = listOf(
        FavoriteRouteEntity(1, "마포", "마포", null, null, "노량진", "노량진", 0),
        FavoriteRouteEntity(2, "홍대입구", "홍대입구", "시청", "시청", "잠실", "잠실", 0),
    )

    private val routines = listOf(
        RoutineEntity(1, "통학", "마포", "마포", null, null, "공덕", "공덕", "", 0b1111111, 8 * 60 + 10),
        RoutineEntity(2, "", "홍대입구", "홍대입구", null, null, "시청", "시청", "", 0b1111111, 18 * 60),
    )

    private fun snap(
        name: String,
        state: LineMapUiState = ready,
        picture: Picture? = this.picture,
        step: HomeStep = HomeStep.Idle,
        route: MapRoute = MapRoute(),
        failed: Boolean = false,
        fontScale: Float = 1f,
        sheet: @Composable () -> Unit = { HomePanel(emptyList(), emptyList()) },
    ) = rule.snapBothThemes("linemap_$name", fontScale) {
        LineMapContent(state, picture, failed, snapshot = null, initialTransform = null, step = step, route = route) { sheet() }
    }

    private val mapo = StationRef("마포", "마포")
    private val noryangjin = StationRef("노량진", "노량진")
    private fun step(line: String, departs: String, arrives: String, vararg stops: String) = StepDto(
        mode = StepMode.SUBWAY, durationSec = 240, distanceM = 0, lineName = line, stops = stops.toList(),
        departsAt = "2026-11-18T08:$departs:00+09:00", arrivesAt = "2026-11-18T08:$arrives:00+09:00", source = "official",
    )
    private val found = RouteDto(
        id = "r", type = "SUBWAY", totalSec = 540, distanceM = 0, transfers = 1,
        legs = listOf(LegDto(listOf(step("5호선", "05", "09", "마포", "여의나루", "여의도"), step("9호선", "10", "14", "여의도", "샛강", "노량진")))),
        firstBoarding = FirstBoardingDto(stationId = "마포", lineName = "5호선", secToBoarding = 0, allWalkBeforeBoarding = true),
        departAt = "2026-11-18T08:05:00+09:00", arriveAt = "2026-11-18T08:14:00+09:00",
    )
    private val eight = java.time.Instant.parse("2026-11-17T23:00:00Z").toEpochMilli()

    @Test fun loadingStations() = snap("loading", state = LineMapUiState())
    @Test fun loadingPicture() = snap("loading_picture", picture = null)
    @Test fun ready() = snap("ready")
    @Test fun mapFailed() = snap("failed", state = LineMapUiState(), failed = true)
    @Test fun locationDenied() = snap("denied", state = ready.copy(message = Copy.LOCATION_DENIED, messageAction = MessageAction.OPEN_SETTINGS))
    @Test fun message() = snap("message", state = ready.copy(message = Copy.LOCATION_UNAVAILABLE))
    @Test fun tripOriginPicked() {
        val trip = TripDraft(from = mapo)
        snap("trip_origin", step = HomeStep.Choosing(trip), route = mapRoute(map, trip, null)) { ChoosingSheet(trip, null, TripActions(), {}, {}) }
    }

    @Test fun originAndVia() {
        val trip = TripDraft(from = mapo, via = StationRef("시청", "시청"))
        snap("trip_via", step = HomeStep.Choosing(trip), route = mapRoute(map, trip, null)) { ChoosingSheet(trip, null, TripActions(), {}, {}) }
    }

    @Test fun originLargeFont() {
        val trip = TripDraft(from = mapo)
        snap("trip_origin_font200", step = HomeStep.Choosing(trip), route = mapRoute(map, trip, null), fontScale = 2f) { ChoosingSheet(trip, null, TripActions(), {}, {}) }
    }

    /** 검색은 노선도를 절반만 가린다. */
    @Test fun searchCoversHalf() = snap("search", step = HomeStep.Search(TripRole.TO)) { SearchContent(SearchUiState(), TripRole.TO) }

    @Test fun stationOpened() = snap("station", step = HomeStep.Station("시청"), route = MapRoute().select(map.find("시청"))) {
        StationSheetContent("시청", UiState.Loading, TripDraft(), lines = listOf("1호선", "2호선"), onToggleFavorite = {})
    }

    /** 경로를 그리고, 시트에 가리지 않게 맞춘다. */
    private fun routeSnap(name: String, fontScale: Float = 1f) {
        val trip = TripDraft(from = mapo, to = noryangjin)
        val state = RouteFlowState(trip, results = UiState.Content(RoutesDto("2026-11-18T08:00:00+09:00", routes = listOf(found))), selectedRouteId = "r", receivedAt = eight)
        snap(name, step = HomeStep.Routes(trip), route = mapRoute(map, trip, found), fontScale = fontScale) {
            RouteSheet(trip, state, eight) { r, picks -> SessionButtons(r, picks) {} }
        }
    }
    @Test fun routeFound() = routeSnap("route")
    @Test fun routeFoundLargeFont() = routeSnap("route_font200", fontScale = 2f)

    @Test fun panelDaily() = snap("home_panel_daily") {
        HomePanel(routines, favorites, daily = DailyRoute(1, found, eight), now = eight)
    }
    @Test fun panelRoutinesAndFavorites() = snap("home_panel_routines") { HomePanel(routines, favorites) }
    @Test fun panelEmpty() = snap("home_panel_empty")
    @Test fun panelLargeFont() = snap("home_panel_font130", fontScale = 1.3f) { HomePanel(routines, favorites) }
}
