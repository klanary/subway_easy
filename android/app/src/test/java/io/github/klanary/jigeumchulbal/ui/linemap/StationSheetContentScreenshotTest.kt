package io.github.klanary.jigeumchulbal.ui.linemap

import androidx.activity.ComponentActivity
import androidx.compose.material3.Surface
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.UiState
import io.github.klanary.jigeumchulbal.ui.screenshot.snapBothThemes
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

/** 역 시트의 상태별 모습(화면 다듬기 Task 4). 시트 틀(ModalBottomSheet)은 팝업 창이라 안쪽만 찍는다. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "w411dp-h914dp-xxhdpi")
class StationSheetContentScreenshotTest {
    @get:Rule val rule = createAndroidComposeRule<ComponentActivity>()

    private val now = StationSheetUi(
        name = "시청",
        lines = listOf("1호선", "2호선"),
        groups = listOf(
            DirectionTrains("1호선", "상행", "종각", listOf(TrainLine("청량리", "곧 도착", isExpress = true), TrainLine("광운대", "1분")), prevStation = "서울역", nextStation = "종각", progress = 0.9f),
            DirectionTrains("2호선", "외선", "충정로", listOf(TrainLine("성수", "1분", arriveAt = "19:01"), TrainLine("성수", "2분", arriveAt = "19:02")), prevStation = "을지로입구", nextStation = "충정로", progress = 0.5f),
            DirectionTrains("2호선", "내선", "을지로입구", listOf(TrainLine("성수", "곧 도착"), TrainLine("성수", "5분", isLast = true))),
            DirectionTrains("1호선", "하행", "서울", listOf(TrainLine("인천", "6분", isLast = true), TrainLine("인천", "9분")), prevStation = "종각", nextStation = "서울역", progress = 0f, farAway = "동묘앞"),
        ),
        unsupportedLines = emptyList(),
    )

    private fun snap(name: String, state: UiState<StationSheetUi>, draft: TripDraft = TripDraft(), station: String = "시청", fontScale: Float = 1f) =
        rule.snapBothThemes("sheet_$name", fontScale) { Surface { StationSheetContent(station, state, draft, nowTime = { java.time.LocalTime.of(8, 30) }) } } // 앱에서는 시트(Surface) 안

    @Test fun loading() = snap("loading", UiState.Loading)
    @Test fun realtime() = snap("realtime", UiState.Content(now))
    @Test fun realtimeLargeFont() = snap("realtime_font130", UiState.Content(now), fontScale = 1.3f)
    @Test fun stale() = snap("stale", UiState.Content(now, stale = true))
    @Test fun error() = snap("error", UiState.Error(Copy.SERVER_PROBLEM))
    @Test fun offline() = snap("offline", UiState.Offline)
    @Test fun noTrains() = snap("no_trains", UiState.Error(Copy.NO_TRAIN_INFO))

    /** 같은 방향이라도 행선지와 급행이 갈린다: 이번·다음 열차에 똑같이 붙는다. */
    private val branches = now.copy(
        name = "강동",
        lines = listOf("5호선", "9호선"),
        groups = listOf(
            DirectionTrains("5호선", "하행", "길동", listOf(TrainLine("하남검단산", "3분", arriveAt = "23:41"), TrainLine("하남검단산", "9분", arriveAt = "23:47"), TrainLine("마천", "15분", arriveAt = "23:53", isLast = true)), prevStation = "천호", nextStation = "길동", progress = 0.3f),
            DirectionTrains("9호선", "하행", "봉은사", listOf(TrainLine("중앙보훈병원", "59분", arriveAt = "05:40", basis = Copy.BY_POSITION), TrainLine("중앙보훈병원", "4시간 5분", arriveAt = "08:46", isExpress = true, isLast = true)), prevStation = "선정릉", nextStation = "봉은사", progress = 0f),
        ),
    )
    @Test fun branchingTrains() = snap("branches", UiState.Content(branches), station = "강동")
    @Test fun branchingTrainsLargeFont() = snap("branches_font200", UiState.Content(branches), station = "강동", fontScale = 2f)

    @Test fun mixedBasis() = snap(
        "mixed",
        UiState.Content(
            now.copy(
                name = "김포공항",
                lines = listOf("5호선", "9호선", "공항철도", "김포골드라인"),
                groups = listOf(
                    DirectionTrains("5호선", "상행", null, listOf(TrainLine("방화", "3분"), TrainLine("방화", "11분")), basis = Copy.BY_TIMETABLE),
                    DirectionTrains("공항철도", "하행", "계양", listOf(TrainLine("인천공항2터미널", "6분"), TrainLine("인천공항2터미널", "18분")), basis = Copy.BY_MEASURED),
                ),
                unsupportedLines = listOf("김포골드라인"),
            ),
        ),
        station = "김포공항",
    )

    @Test fun plusHour() = snap(
        "plus_1h",
        UiState.Content(
            now.copy(
                time = SheetTime.PLUS_1H,
                groups = listOf(
                    DirectionTrains(
                        "1호선", "상행", null,
                        listOf("19:32" to "청량리", "19:38" to "광운대", "19:44" to "청량리", "19:51" to "소요산").map { TrainLine(it.second, it.first, clock = true) },
                        basis = Copy.BY_TIMETABLE,
                    ),
                    DirectionTrains(
                        "2호선", "외선", null,
                        listOf("19:30", "19:35", "19:40", "19:45").map { TrainLine("성수", it, clock = true) },
                        basis = Copy.BY_TIMETABLE,
                    ),
                ),
                linesWithoutTrains = listOf("경의중앙선"), failedLines = listOf("공항철도"),
            ),
        ),
    )

    @Test fun customTime() = snap("custom", UiState.Content(now.copy(time = SheetTime.CUSTOM, customLabel = "19:30")))
    @Test fun originAlreadyHere() = snap("origin_here", UiState.Content(now), draft = TripDraft(from = StationRef("시청", "시청")))
    @Test fun viaAvailable() = snap(
        "via",
        UiState.Content(now),
        draft = TripDraft(from = StationRef("마포", "마포"), to = StationRef("강남", "강남")),
    )

    // 열차마다 근거 표식(설계 2026-11-22): 위치 계산 열차와 시간표로 채운 열차가 섞인 [시각 선택]
    @Test fun positionBasis() = snap(
        "position_basis",
        UiState.Content(
            now.copy(
                time = SheetTime.CUSTOM,
                customLabel = "19:30",
                groups = listOf(
                    DirectionTrains(
                        "1호선", "상행", "종각",
                        listOf(
                            TrainLine("청량리", "19:31", clock = true, basis = Copy.BY_POSITION),
                            TrainLine("광운대", "19:36", clock = true, basis = Copy.BY_POSITION),
                            TrainLine("청량리", "19:44", clock = true, basis = Copy.BY_TIMETABLE),
                        ),
                    ),
                ),
            ),
        ),
    )
}
