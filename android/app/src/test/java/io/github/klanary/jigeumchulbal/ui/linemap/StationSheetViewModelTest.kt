package io.github.klanary.jigeumchulbal.ui.linemap

import io.github.klanary.jigeumchulbal.MainDispatcherRule
import io.github.klanary.jigeumchulbal.data.local.FavoriteStationEntity
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.data.remote.ApiError
import io.github.klanary.jigeumchulbal.data.remote.ApiResult
import io.github.klanary.jigeumchulbal.data.remote.ArrivalGroupDto
import io.github.klanary.jigeumchulbal.data.remote.ArrivalsDto
import io.github.klanary.jigeumchulbal.data.remote.StationDto
import io.github.klanary.jigeumchulbal.data.remote.TimetableDto
import io.github.klanary.jigeumchulbal.data.remote.TimetableTrainDto
import io.github.klanary.jigeumchulbal.data.remote.TrainDto
import io.github.klanary.jigeumchulbal.data.repository.FavoriteStationRepository
import io.github.klanary.jigeumchulbal.fakes.FakeStationRepository
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.UiState
import java.time.Instant
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class StationSheetViewModelTest {
    @get:Rule val main = MainDispatcherRule()
    private val now = Instant.parse("2026-11-13T10:00:00Z") // 19:00 KST

    private fun group(direction: String, source: String = "realtime", vararg secs: Int) = ArrivalGroupDto(
        line = "5호선", direction = direction, towards = null,
        trains = secs.map { TrainDto("방화", it) }, source = source,
    )

    private val stations = FakeStationRepository().apply {
        searchByQuery = mapOf("영등포구청" to listOf(StationDto("영등포구청", "영등포구청", listOf("2호선", "5호선"), 37.5, 126.9)))
        arrivalsResult = ApiResult.Ok(
            ArrivalsDto("영등포구청", "2026-11-13T19:00:00+09:00", groups = listOf(group("상행", "realtime", 180, 660), group("하행", "realtime", 60))),
        )
        timetableResult = { call ->
            ApiResult.Ok(
                TimetableDto(
                    call.stationId, call.line, call.direction,
                    listOf(TimetableTrainDto("2026-11-13T20:01:00+09:00", "방화"), TimetableTrainDto("2026-11-13T20:05:00+09:00", "방화")),
                ),
            )
        }
    }

    /** 시험을 시작한 뒤 흐른 시간. */
    private var elapsedMs = 0L

    /** 화면의 한 방향을 글로: "방화행 3분 · 그다음 마천행 11분" / "20:01 방화행, 20:05 방화행". */
    private fun DirectionTrains.text(): String {
        val words = trains.map { t -> listOfNotNull(t.time.takeIf { t.clock }, t.destination?.let { "${it}행" }, t.time.takeIf { !t.clock }).joinToString(" ") }
        return words.joinToString(if (trains.first().clock) ", " else " · 그다음 ")
    }

    private fun vm() = StationSheetViewModel("영등포구청", stations, clock = { now.toEpochMilli() + elapsedMs })

    private fun content(vm: StationSheetViewModel) = (vm.state.value as UiState.Content).data

    @Test fun nowShowsTwoTrainsPerDirection() = runTest {
        val vm = vm()
        advanceUntilIdle()
        val ui = content(vm)
        assertEquals(listOf("2호선", "5호선"), ui.lines)
        assertEquals(listOf("방화행 3분 · 그다음 방화행 11분", "방화행 1분"), ui.groups.map { it.text() })
        assertEquals(listOf<String?>(null, null), ui.groups.map { it.basis })
    }

    /** 갈라지는 방향은 서버가 셋 이상을 준다: 모두 보인다(2026-12-25). */
    @Test fun everyTrainTheServerPicksIsShown() = runTest {
        val trains = listOf(TrainDto("하남검단산", 180), TrainDto("하남검단산", 600), TrainDto("마천", 900))
        stations.arrivalsResult = ApiResult.Ok(
            ArrivalsDto("군자", "2026-11-13T19:00:00+09:00", groups = listOf(ArrivalGroupDto("5호선", "하행", null, trains))),
        )
        val vm = vm()
        advanceUntilIdle()
        assertEquals(listOf("하남검단산", "하남검단산", "마천"), content(vm).groups.single().trains.map { it.destination })
    }

    @Test fun plusOneHourUsesTimetable() = runTest {
        val vm = vm()
        advanceUntilIdle()
        vm.select(SheetTime.PLUS_1H)
        advanceUntilIdle()
        val ui = content(vm)
        assertEquals(listOf(Copy.BY_TIMETABLE), ui.groups.mapNotNull { it.basis }.distinct())
        val calls = stations.timetableCalls
        assertEquals(setOf("2호선" to "내선", "2호선" to "외선", "5호선" to "상행", "5호선" to "하행"), calls.map { it.line to it.direction }.toSet())
        assertTrue(calls.all { it.from == now.plusSeconds(3600) && it.count == 4 })
        assertEquals("20:01 방화행, 20:05 방화행", ui.groups.first().text())
    }

    @Test fun unsupportedLineMessage() = runTest {
        stations.searchByQuery = mapOf("계양" to listOf(StationDto("계양", "계양", listOf("공항철도", "인천1호선"), 37.5, 126.7)))
        stations.arrivalsResult = ApiResult.Ok(
            ArrivalsDto("계양", "2026-11-13T19:00:00+09:00", groups = listOf(ArrivalGroupDto("인천1호선", null, null, emptyList(), "none"))),
        )
        val vm = StationSheetViewModel("계양", stations, clock = { now.toEpochMilli() })
        advanceUntilIdle()
        assertEquals(listOf("인천1호선"), content(vm).unsupportedLines)
    }

    @Test fun noTrainsMessage() = runTest {
        stations.arrivalsResult = ApiResult.Ok(ArrivalsDto("영등포구청", "2026-11-13T19:00:00+09:00", groups = emptyList()))
        val vm = vm()
        advanceUntilIdle()
        assertEquals(UiState.Error(Copy.NO_TRAIN_INFO), vm.state.value)
    }

    @Test fun linesRecoverWhenFirstSearchFailedOrWasCancelled() = runTest { // 리뷰 Important 4(a)
        val saved = stations.searchByQuery
        stations.searchByQuery = emptyMap()
        stations.result = ApiResult.Err(io.github.klanary.jigeumchulbal.data.remote.ApiError.Network)
        val vm = vm()
        vm.select(SheetTime.PLUS_1H) // 첫 호선 조회가 끝나기 전에 누름
        advanceUntilIdle()
        stations.searchByQuery = saved
        stations.result = null
        vm.select(SheetTime.PLUS_1H)
        advanceUntilIdle()
        assertEquals(listOf("2호선", "5호선"), content(vm).lines)
        assertTrue(stations.timetableCalls.isNotEmpty())
    }

    @Test fun autoRefreshLoadsImmediately() = runTest { // 리뷰 Important 4(b): 다시 연 시트가 옛 시각을 보이지 않게
        val vm = vm()
        advanceUntilIdle()
        val before = stations.arrivalCalls.size
        backgroundScope.launch { vm.runAutoRefresh() }
        runCurrent()
        assertEquals(before + 1, stations.arrivalCalls.size)
    }

    @Test fun lineWithoutTrainsAtThatTimeIsNamed() = runTest {
        stations.timetableResult = { call ->
            val trains = if (call.line == "2호선") listOf(TimetableTrainDto("2026-11-13T20:01:00+09:00", "성수")) else emptyList()
            ApiResult.Ok(TimetableDto(call.stationId, call.line, call.direction, trains))
        }
        stations.searchByQuery = mapOf("시청" to listOf(StationDto("시청", "시청", listOf("1호선", "2호선"), 37.5, 126.9)))
        val vm = StationSheetViewModel("시청", stations, clock = { now.toEpochMilli() })
        advanceUntilIdle()
        vm.select(SheetTime.PLUS_1H)
        advanceUntilIdle()
        assertEquals(listOf("1호선"), content(vm).linesWithoutTrains)
        assertEquals(emptyList<String>(), content(vm).failedLines)
    }

    @Test fun lateNowRefreshDoesNotOverwriteLaterTime() = runTest { // 리뷰 사소한 문제 3
        val vm = vm()
        advanceUntilIdle()
        stations.arrivalsDelayMs = 5_000
        backgroundScope.launch { vm.runAutoRefresh() }
        runCurrent() // "지금" 새로 고침이 응답을 기다리는 중
        vm.select(SheetTime.PLUS_1H)
        advanceTimeBy(10_000)
        runCurrent()
        assertEquals(listOf(Copy.BY_TIMETABLE), content(vm).groups.mapNotNull { it.basis }.distinct())
        assertEquals(SheetTime.PLUS_1H, content(vm).time)
    }

    @Test fun measuredGroupsShowMeasuredBasis() = runTest {
        stations.arrivalsResult = ApiResult.Ok(
            ArrivalsDto("영등포구청", "2026-11-13T19:00:00+09:00", groups = listOf(group("상행", "measured", 300))),
        )
        val vm = vm()
        advanceUntilIdle()
        assertEquals(listOf(Copy.BY_MEASURED), content(vm).groups.mapNotNull { it.basis }.distinct())
    }

    @Test fun mixedTimetableShowsBothBasesAndMeasuredLineIsNotMissing() = runTest {
        stations.timetableResult = { call ->
            val source = if (call.line == "5호선") "measured" else "official"
            ApiResult.Ok(
                TimetableDto(call.stationId, call.line, call.direction, listOf(TimetableTrainDto("2026-11-13T20:01:00+09:00", "방화")), source),
            )
        }
        val vm = vm()
        advanceUntilIdle()
        vm.select(SheetTime.PLUS_1H)
        advanceUntilIdle()
        assertEquals(listOf(Copy.BY_TIMETABLE, Copy.BY_MEASURED), content(vm).groups.mapNotNull { it.basis }.distinct())
        assertEquals(emptyList<String>(), content(vm).linesWithoutTrains)
    }

    /** 불러오지 못한 것과 열차가 없는 것은 다르다(제품 원칙 2). */
    @Test fun aLineThatFailedIsNotCalledALineWithoutTrains() = runTest {
        val ok = stations.timetableResult
        stations.timetableResult = { call -> if (call.line == "2호선") ApiResult.Err(ApiError.Network) else ok(call) }
        val vm = vm()
        advanceUntilIdle()
        vm.select(SheetTime.PLUS_1H)
        advanceUntilIdle()
        assertEquals(listOf("2호선"), content(vm).failedLines)
        assertEquals(emptyList<String>(), content(vm).linesWithoutTrains)
    }

    /** 막차가 끝난 노선이 말없이 사라지지 않는다. */
    @Test fun aLineWithoutTrainsNowIsNamed() = runTest {
        val vm = vm()
        advanceUntilIdle()
        assertEquals(listOf("2호선"), content(vm).linesWithoutTrains)
    }
    @Test fun lastAndExpressAreKept() = runTest {
        stations.arrivalsResult = ApiResult.Ok(
            ArrivalsDto(
                "영등포구청", "2026-11-13T19:00:00+09:00",
                groups = listOf(ArrivalGroupDto("5호선", "상행", null, listOf(TrainDto("방화", 180, isLast = true, isExpress = true)))),
            ),
        )
        val vm = vm()
        advanceUntilIdle()
        val train = content(vm).groups.single().trains.single()
        assertTrue(train.isLast)
        assertTrue(train.isExpress)
        assertEquals("방화", train.destination)
        assertEquals("3분", train.time)
    }

    @Test fun staleArrivalsAreMarkedStale() = runTest {
        stations.arrivalsResult = ApiResult.Ok(
            ArrivalsDto("영등포구청", "2026-11-13T19:00:00+09:00", stale = true, groups = listOf(group("상행", "realtime", 180))),
        )
        val vm = vm()
        advanceUntilIdle()
        assertTrue((vm.state.value as UiState.Content).stale)
    }

    // --- 새로 고침이 실패하거나 늦을 때: 늦어진 정보는 지우지 않고 늦어졌다고 표시한다(디자인 원칙 5) ---

    @Test fun aFailedRefreshKeepsTheTrainsMinusTheTimeThatPassed() = runTest {
        val vm = vm()
        advanceUntilIdle()
        stations.arrivalsResult = ApiResult.Err(ApiError.Network)
        elapsedMs = 61_000
        backgroundScope.launch { vm.runAutoRefresh() }
        runCurrent()
        assertTrue((vm.state.value as UiState.Content).stale)
        // 3분, 11분, 1분 뒤에 온다던 열차에서 61초가 지났다. 1분 뒤 열차는 이미 떠났다.
        assertEquals(listOf("방화행 1분 · 그다음 방화행 9분"), content(vm).groups.map { it.text() })
    }

    @Test fun aRefreshThatHangsDoesNotLeaveOldMinutesUnmarked() = runTest {
        val vm = vm()
        advanceUntilIdle()
        stations.arrivalsDelayMs = 60_000
        elapsedMs = 30_000
        backgroundScope.launch { vm.runAutoRefresh() }
        runCurrent()
        assertFalse((vm.state.value as UiState.Content).stale)
        elapsedMs = 60_000
        advanceTimeBy(30_000)
        assertTrue((vm.state.value as UiState.Content).stale)
        assertEquals("방화행 2분 · 그다음 방화행 10분", content(vm).groups.first().text())
        advanceTimeBy(31_000)
        assertFalse((vm.state.value as UiState.Content).stale)
    }

    @Test fun aLineWhoseKnownTrainsHaveLeftIsNotCalledALineWithoutTrains() = runTest {
        stations.arrivalsResult = ApiResult.Ok(
            ArrivalsDto(
                "영등포구청", "2026-11-13T19:00:00+09:00",
                groups = listOf(group("상행", "realtime", 180), group("내선", "realtime", 60).copy(line = "2호선")),
            ),
        )
        val vm = vm()
        advanceUntilIdle()
        stations.arrivalsResult = ApiResult.Err(ApiError.Network)
        elapsedMs = 61_000
        backgroundScope.launch { vm.runAutoRefresh() }
        runCurrent()
        assertEquals(listOf("2호선") to emptyList<String>(), content(vm).failedLines to content(vm).linesWithoutTrains)
    }

    @Test fun onceEveryKnownTrainHasLeftTheFailureIsShown() = runTest {
        val vm = vm()
        advanceUntilIdle()
        stations.arrivalsResult = ApiResult.Err(ApiError.Offline)
        elapsedMs = 661_000
        backgroundScope.launch { vm.runAutoRefresh() }
        runCurrent()
        assertEquals(UiState.Offline, vm.state.value)
    }

    @Test fun aReopenedSheetDoesNotShowOldMinutesWhileItWaits() = runTest {
        val vm = vm()
        advanceUntilIdle()
        stations.arrivalsDelayMs = 5_000
        elapsedMs = 120_000
        backgroundScope.launch { vm.runAutoRefresh() }
        runCurrent()
        assertEquals("방화행 1분 · 그다음 방화행 9분", content(vm).groups.first().text())
        elapsedMs = 3_600_000
        backgroundScope.launch { vm.runAutoRefresh() }
        runCurrent()
        assertEquals(UiState.Loading, vm.state.value)
    }

    /** 시간표나 운행 기록으로 계산한 시각이면 열차가 지금 어디 있는지 모른다. */
    @Test fun onlyATrainSeenOnTheLineIsDrawnOnTheTrack() = runTest {
        fun drawn(basis: String): Boolean {
            stations.arrivalsResult = ApiResult.Ok(
                ArrivalsDto(
                    "영등포구청", "2026-11-13T19:00:00+09:00",
                    groups = listOf(
                        ArrivalGroupDto("5호선", "상행", null, listOf(TrainDto("방화", 60, basis = basis)), prevStation = "영등포시장", nextStation = "양평"),
                    ),
                ),
            )
            val vm = vm()
            advanceUntilIdle()
            return content(vm).groups.single().progress != null
        }
        assertEquals(listOf(true, true, false, false), listOf("realtime", "position", "timetable", "measured").map(::drawn))
    }

    @Test fun theSheetUsesTheNameInItsTitleEverywhere() = runTest {
        val saved = mutableListOf<StationRef>()
        val favorites = object : FavoriteStationRepository {
            override val favorites = flowOf(emptyList<FavoriteStationEntity>())
            override suspend fun toggle(station: StationRef) {
                saved += station
            }
        }
        val vm = StationSheetViewModel("서울", stations, clock = { now.toEpochMilli() }, favorites = favorites)
        vm.toggleFavorite()
        advanceUntilIdle()
        assertEquals("서울역", content(vm).name)
        assertEquals(listOf(StationRef("서울", "서울역")), saved)
    }

    @Test fun retryReloadsAfterError() = runTest {
        val ok = stations.arrivalsResult
        stations.arrivalsResult = ApiResult.Err(ApiError.Network)
        val vm = vm()
        advanceUntilIdle()
        assertTrue(vm.state.value !is UiState.Content)
        stations.arrivalsResult = ok
        vm.retry()
        advanceUntilIdle()
        assertTrue(vm.state.value is UiState.Content)
    }

    @Test fun linesStayKnownWhenTrainsFail() = runTest {
        stations.arrivalsResult = ApiResult.Err(ApiError.Network)
        val vm = vm()
        advanceUntilIdle()
        assertEquals(listOf("2호선", "5호선"), vm.lines.value)
    }

    @Test fun customTimeShowsPickedClock() = runTest {
        val vm = vm()
        advanceUntilIdle()
        vm.select(SheetTime.CUSTOM, Instant.parse("2026-11-13T10:30:00Z"))
        advanceUntilIdle()
        assertEquals("19:30", content(vm).customLabel)
    }

    /** 호선 조회가 실패하면 "정보 없음"이 아니라 그 오류와 [다시 시도]를 보인다(최종 리뷰 Minor 3, 중요로 올림). */
    @Test fun lineLookupFailureIsAnErrorNotNoInfo() = runTest {
        stations.searchByQuery = emptyMap()
        stations.result = ApiResult.Err(ApiError.Network)
        val vm = vm()
        advanceUntilIdle()
        vm.select(SheetTime.PLUS_1H)
        advanceUntilIdle()
        assertEquals(UiState.Error(Copy.NETWORK_ERROR), vm.state.value)
    }

    /** 남은 시간 옆에 도착 시각(지금 19:00 KST + 3분 → 19:03, 수동 검토 2026-11-22). */
    @Test fun realtimeTrainShowsArrivalClock() = runTest {
        val vm = vm()
        advanceUntilIdle()
        assertEquals("19:03", content(vm).groups.first().trains.first().arriveAt)
    }

    // --- 열차 위치 계산(설계 2026-11-22): 고른 시각 60분 안은 arrivals?at=, 열차마다 근거 ---

    @Test fun customWithin60MinutesUsesArrivalsAt() = runTest {
        stations.arrivalsResult = ApiResult.Ok(
            ArrivalsDto(
                "영등포구청", "2026-11-13T19:00:00+09:00",
                groups = listOf(ArrivalGroupDto("5호선", "상행", null, listOf(TrainDto("방화", 1800, basis = "position"), TrainDto("방화", 2400, basis = "timetable")))),
            ),
        )
        val vm = vm()
        advanceUntilIdle()
        val at = now.plusSeconds(1500)
        vm.select(SheetTime.CUSTOM, at)
        advanceUntilIdle()
        assertEquals(listOf(at), stations.arrivalAtCalls)
        val trains = content(vm).groups.first().trains
        assertEquals(listOf("19:30", "19:40"), trains.map { it.time })
        assertEquals(listOf(Copy.BY_POSITION, Copy.BY_TIMETABLE), trains.map { it.basis })
        assertTrue(trains.all { it.clock })
    }

    @Test fun customBeyond60MinutesUsesTimetable() = runTest {
        val vm = vm()
        advanceUntilIdle()
        vm.select(SheetTime.CUSTOM, now.plusSeconds(5400))
        advanceUntilIdle()
        assertTrue(stations.arrivalAtCalls.isEmpty())
        assertTrue(stations.timetableCalls.isNotEmpty())
    }

    @Test fun nowModeShowsPositionBasisPerTrain() = runTest {
        stations.arrivalsResult = ApiResult.Ok(
            ArrivalsDto(
                "영등포구청", "2026-11-13T19:00:00+09:00",
                groups = listOf(ArrivalGroupDto("5호선", "상행", null, listOf(TrainDto("방화", 90, basis = "position"), TrainDto("방화", 300)))),
            ),
        )
        val vm = vm()
        advanceUntilIdle()
        assertEquals(listOf(Copy.BY_POSITION, null), content(vm).groups.first().trains.map { it.basis })
    }

    @Test fun allTimetableGroupTagsOnceOnGroup() = runTest { // 열차마다 같은 [시간표]를 되풀이하지 않게
        stations.arrivalsResult = ApiResult.Ok(
            ArrivalsDto(
                "영등포구청", "2026-11-13T19:00:00+09:00",
                groups = listOf(ArrivalGroupDto("5호선", "상행", null, listOf(TrainDto("방화", 1800, basis = "timetable"), TrainDto("방화", 2400, basis = "timetable")), source = "timetable")),
            ),
        )
        val vm = vm()
        advanceUntilIdle()
        vm.select(SheetTime.CUSTOM, now.plusSeconds(1500))
        advanceUntilIdle()
        assertEquals(Copy.BY_TIMETABLE, content(vm).groups.first().basis)
    }
}
