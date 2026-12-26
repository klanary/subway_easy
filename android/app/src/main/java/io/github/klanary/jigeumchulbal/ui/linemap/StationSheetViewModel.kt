package io.github.klanary.jigeumchulbal.ui.linemap

import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.flow.SharingStarted
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.data.repository.FavoriteStationRepository
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import io.github.klanary.jigeumchulbal.data.remote.ApiResult
import io.github.klanary.jigeumchulbal.data.remote.ArrivalGroupDto
import io.github.klanary.jigeumchulbal.data.remote.ArrivalsDto
import io.github.klanary.jigeumchulbal.data.remote.TimetableDto
import io.github.klanary.jigeumchulbal.data.repository.StationRepository
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.UiState
import io.github.klanary.jigeumchulbal.ui.common.basisLabel
import io.github.klanary.jigeumchulbal.ui.common.formatRemaining
import io.github.klanary.jigeumchulbal.ui.common.toUiState
import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

enum class SheetTime { NOW, PLUS_1H, PLUS_2H, CUSTOM }

/**
 * 열차 한 대. [time]은 남은 시간("3분", "곧 도착") 또는 출발 시각("19:32").
 * [clock]이면 시간표 열차(시각이 앞에 온다), 아니면 실시간 열차(남은 시간).
 */
data class TrainLine(
    val destination: String?,
    val time: String,
    val clock: Boolean = false,
    val isLast: Boolean = false,
    val isExpress: Boolean = false,
    /** 실시간 열차의 도착 시각("19:03"). 남은 시간 옆에 함께 보인다(수동 검토 2026-11-22). */
    val arriveAt: String? = null,
    /** 이 열차 시각의 근거 표식(위치 계산·시간표·운행 기록). 실시간이면 null(2026-11-22). */
    val basis: String? = null,
)

/** 한 방향의 열차 줄. [basis]는 실시간이 아닐 때의 근거("시간표", "운행 기록"), 실시간이면 null. */
data class DirectionTrains(
    val line: String,
    val direction: String?,
    val towards: String?,
    val trains: List<TrainLine>,
    val basis: String? = null,
    /** 선로 그림(수동 검토 2026-11-22): 이전역·다음역, 첫 열차의 위치(0=이전역, 1=이번 역), 더 먼 곳이면 그 역. */
    val prevStation: String? = null,
    val nextStation: String? = null,
    val progress: Float? = null,
    val farAway: String? = null,
)

data class StationSheetUi(
    val name: String,
    val lines: List<String>,
    val groups: List<DirectionTrains>,
    /** 실시간도 시간표도 없는 비서울 노선(재설계 스펙 D4). */
    val unsupportedLines: List<String>,
    val time: SheetTime = SheetTime.NOW,
    /** 그 시각 뒤에 아는 열차가 없는 노선. 막차가 끝났거나 시간표가 없다. */
    val linesWithoutTrains: List<String> = emptyList(),
    /** 두 방향 가운데 하나라도 불러오지 못한 노선. */
    val failedLines: List<String> = emptyList(),
    /** [SheetTime.CUSTOM]일 때 고른 시각("19:30"). */
    val customLabel: String? = null,
)

/** 비서울 5개 노선(서버 NON_SEOUL_LINES와 같다). 시간표를 묻지 않는다. */
private val NON_SEOUL_LINES = setOf("인천1호선", "인천2호선", "에버라인선", "의정부선", "김포골드라인")

private fun directionsOf(line: String) = if (line == "2호선") listOf("내선", "외선") else listOf("상행", "하행")

/**
 * 역 시트(재설계 스펙 4.2): 지금은 방향별 다음 열차 2대(실시간, 없으면 시간표), +1시간·+2시간·시각 선택은
 * 그 시각 이후 시간표 열차를 방향별 4대. 갈라지는 방향은 빠진 행선지의 첫 열차가 더 온다(2026-12-25).
 */
class StationSheetViewModel(
    private val stationId: String,
    private val stations: StationRepository,
    private val clock: () -> Long = System::currentTimeMillis,
    private val favorites: FavoriteStationRepository? = null,
) : ViewModel() {
    private val _state = MutableStateFlow<UiState<StationSheetUi>>(UiState.Loading)
    val state: StateFlow<UiState<StationSheetUi>> = _state.asStateFlow()

    /** 이 역이 즐겨찾는 역인지(수동 검토 2026-11-22). */
    val isFavorite: StateFlow<Boolean> =
        (favorites?.favorites?.map { list -> list.any { it.stationId == stationId } } ?: flowOf(false))
            .stateIn(viewModelScope, SharingStarted.Eagerly, false)

    fun toggleFavorite() {
        val repo = favorites ?: return
        viewModelScope.launch { repo.toggle(StationRef(stationId, stationName(stationId))) }
    }

    private val _lines = MutableStateFlow<List<String>>(emptyList())

    /** 이 역의 호선. 열차 조회가 실패해도 시트 머리에 남는다. */
    val lines: StateFlow<List<String>> = _lines.asStateFlow()
    private var lineNames: List<String>
        get() = _lines.value
        set(value) {
            _lines.value = value
        }
    private var time = SheetTime.NOW
    private var custom: Instant? = null
    private var job: Job? = null
    private var loads = 0

    /** 마지막으로 받은 [지금] 답과 받은 시각. 새로 고침이 늦거나 실패하면 이것으로 버틴다. */
    private var lastAnswer: Pair<ArrivalsDto, Long>? = null

    init {
        job = viewModelScope.launch { load() }
    }

    /**
     * 시트가 보이는 동안 부른다. 다시 연 시트가 예전 분을 그대로 보이지 않게, 새 답이 올 때까지 지난 시간을 뺀 것을 보인다.
     * [지금]이면 30초마다 새로 고친다.
     */
    suspend fun runAutoRefresh() {
        val answeredAt = lastAnswer?.second
        if (time == SheetTime.NOW && answeredAt != null && clock() - answeredAt > REFRESH_MS) {
            _state.value = agedSheet(stale = false) ?: UiState.Loading
        }
        while (true) {
            if (time == SheetTime.NOW) load()
            delay(REFRESH_MS)
        }
    }

    /** 오류·오프라인·오래된 정보의 [다시 시도]: 지금 고른 시각 그대로 다시 불러온다. */
    fun retry() = select(time, custom)

    fun select(time: SheetTime, custom: Instant? = null) {
        this.time = time
        this.custom = custom
        job?.cancel()
        _state.value = UiState.Loading
        job = viewModelScope.launch { load() }
    }

    private suspend fun load() {
        // 호선 목록은 처음 조회가 실패했거나 취소됐어도 다음 불러오기에서 다시 묻는다.
        var lookupFailure: ApiResult.Err? = null
        if (lineNames.isEmpty()) {
            when (val found = stations.search(stationId)) {
                is ApiResult.Ok -> lineNames = found.value.firstOrNull { it.id == stationId }?.lines.orEmpty()
                is ApiResult.Err -> lookupFailure = found
            }
        }
        // 늦게 끝난 불러오기(예: [+1시간]을 누르기 전에 시작한 "지금" 새로 고침)가 새 결과를 덮지 않게 한다.
        val generation = ++loads
        val requested = time
        // 호선을 모르면 시간표를 물을 수 없다: "정보 없음" 대신 그 오류와 [다시 시도]를 보인다(최종 리뷰).
        val failure = lookupFailure
        val result = when {
            requested == SheetTime.NOW -> loadNow { generation == loads && time == SheetTime.NOW }
            requested == SheetTime.CUSTOM && withinPositionWindow() -> loadAt(startAt())
            lineNames.isEmpty() && failure != null -> failure.toUiState()
            else -> loadTimetable(startAt())
        }
        if (generation == loads && requested == time) _state.value = result
    }

    private fun startAt(): Instant {
        val now = Instant.ofEpochMilli(clock())
        return when (time) {
            SheetTime.NOW -> now
            SheetTime.PLUS_1H -> now.plusSeconds(3600)
            SheetTime.PLUS_2H -> now.plusSeconds(7200)
            SheetTime.CUSTOM -> custom ?: now
        }
    }

    private suspend fun loadNow(isLatest: () -> Boolean): UiState<StationSheetUi> = coroutineScope {
        val waiting = launch {
            while (true) {
                delay(SLOW_MS)
                if (lastAnswer != null && isLatest()) _state.value = agedSheet(stale = true) ?: UiState.Loading
            }
        }
        val result = stations.arrivals(stationId)
        waiting.cancel()
        when (result) {
            is ApiResult.Ok -> nowSheet(result.value.also { lastAnswer = it to clock() })
            is ApiResult.Err -> agedSheet(stale = true) ?: result.toUiState()
        }
    }

    /** [gone]은 마지막 답에서 알던 열차가 모두 떠난 노선. 열차가 없는 것이 아니라 아직 새로 듣지 못한 것이다. */
    private fun nowSheet(dto: ArrivalsDto, gone: Set<String> = emptySet()): UiState<StationSheetUi> {
        val groups = dto.groups.filter { it.source != "none" && it.trains.isNotEmpty() }.map { it.toDirectionTrains() }
        val withoutTrains = if (groups.isEmpty()) emptyList() else withoutTrains(groups) - gone
        return sheet(groups, unsupported(dto), withoutTrains, if (dto.stale) gone.toList() else emptyList(), stale = dto.stale)
    }

    private fun agedSheet(stale: Boolean): UiState<StationSheetUi>? {
        val aged = lastAnswerNow() ?: return null
        val gone = linesWithTrains(lastAnswer?.first) - linesWithTrains(aged)
        return nowSheet(aged.copy(stale = stale), gone)
    }

    private fun linesWithTrains(dto: ArrivalsDto?): Set<String> =
        dto?.groups.orEmpty().filter { it.trains.isNotEmpty() }.map { it.line }.toSet()

    /** 마지막 답에서 지난 시간을 뺀 것. 이미 떠났을 열차와 언제 올지 모르는 열차는 뺀다. 남는 열차가 없으면 null. */
    private fun lastAnswerNow(): ArrivalsDto? {
        val (dto, at) = lastAnswer ?: return null
        val passed = ((clock() - at) / 1000).toInt()
        val groups = dto.groups.map { group ->
            group.copy(
                trains = group.trains.mapNotNull { train ->
                    val left = (train.remainingSec ?: -1) - passed
                    // 그새 열차가 움직였으므로 어디 있는지는 모른다.
                    train.copy(remainingSec = left, currentStation = null).takeIf { left >= 0 }
                },
            )
        }
        return dto.copy(groups = groups).takeIf { groups.any { it.trains.isNotEmpty() } }
    }

    private fun unsupported(dto: ArrivalsDto): List<String> =
        (dto.groups.filter { it.source == "none" }.map { it.line } + lineNames.filter { it in NON_SEOUL_LINES }).distinct()

    private fun withoutTrains(groups: List<DirectionTrains>): List<String> {
        val withTrains = groups.map { it.line }.toSet()
        return lineNames.filter { it !in NON_SEOUL_LINES && it !in withTrains }
    }

    /** 고른 시각이 60분 안이면 서버가 실시간·열차 위치로 계산한다(설계 2026-11-22). */
    private fun withinPositionWindow(): Boolean {
        val at = custom ?: return false
        return Duration.between(Instant.ofEpochMilli(clock()), at) <= POSITION_WINDOW
    }

    private suspend fun loadAt(at: Instant): UiState<StationSheetUi> {
        val dto = when (val result = stations.arrivals(stationId, at = at)) {
            is ApiResult.Ok -> result.value
            is ApiResult.Err -> return result.toUiState()
        }
        val now = Instant.ofEpochMilli(clock())
        val groups = dto.groups.filter { it.source != "none" && it.trains.isNotEmpty() }.map { g ->
            val trains = g.trains.map { t ->
                val time = t.remainingSec?.let { CLOCK.format(now.plusSeconds(it.toLong()).atZone(SEOUL)) } ?: "?"
                TrainLine(t.destination, time, clock = true, isLast = t.isLast, isExpress = t.isExpress, basis = basisLabel(t.basis))
            }
            DirectionTrains(
                line = g.line,
                direction = g.direction,
                towards = g.towards,
                trains = trains,
                // 모든 열차의 근거가 같으면 방향 줄에 한 번만 표시한다(열차마다 되풀이하지 않게)
                basis = trains.map { it.basis }.distinct().singleOrNull(),
                prevStation = g.prevStation,
                nextStation = g.nextStation,
            )
        }
        return sheet(groups, unsupported(dto), withoutTrains(groups), stale = dto.stale)
    }

    private suspend fun loadTimetable(from: Instant): UiState<StationSheetUi> = coroutineScope {
        val seoul = lineNames.filter { it !in NON_SEOUL_LINES }
        val results = seoul.flatMap { line -> directionsOf(line).map { line to it } }.map { (line, direction) ->
            async { line to stations.timetable(stationId, line, direction, from, TIMETABLE_COUNT) }
        }.awaitAll()
        val groups = results.mapNotNull { (_, result) -> (result as? ApiResult.Ok)?.value?.toDirectionTrains() }
        val failures = results.mapNotNull { (line, result) -> (result as? ApiResult.Err)?.let { line to it } }
        if (groups.isEmpty() && failures.isNotEmpty()) return@coroutineScope failures.first().second.toUiState()
        val failed = failures.map { it.first }.distinct()
        sheet(groups, lineNames.filter { it in NON_SEOUL_LINES }, withoutTrains(groups) - failed.toSet(), failed)
    }

    private fun sheet(
        groups: List<DirectionTrains>,
        unsupported: List<String>,
        withoutTrains: List<String>,
        failed: List<String> = emptyList(),
        stale: Boolean = false,
    ): UiState<StationSheetUi> {
        if (groups.isEmpty() && unsupported.isEmpty() && withoutTrains.isEmpty()) return UiState.Error(Copy.NO_TRAIN_INFO)
        val label = custom?.takeIf { time == SheetTime.CUSTOM }?.let { CLOCK.format(it.atZone(SEOUL)) }
        return UiState.Content(StationSheetUi(stationName(stationId), lineNames, groups, unsupported, time, withoutTrains, failed, label), stale)
    }

    private fun ArrivalGroupDto.toDirectionTrains() = DirectionTrains(
        line = line,
        direction = direction,
        towards = towards,
        trains = trains.map { train -> // 몇 대를 보일지는 서버가 정한다(갈라지는 방향은 셋 이상)
            val at = train.remainingSec?.let { CLOCK.format(Instant.ofEpochMilli(clock()).plusSeconds(it.toLong()).atZone(SEOUL)) }
            TrainLine(train.destination, formatRemaining(train.remainingSec), isLast = train.isLast, isExpress = train.isExpress, arriveAt = at, basis = basisLabel(train.basis))
        },
        basis = basisLabel(source),
        prevStation = prevStation,
        nextStation = nextStation,
        // 시간표나 운행 기록으로 계산한 시각이면 열차가 지금 어디 있는지 모르므로 선로에 그리지 않는다.
        progress = trains.firstOrNull()?.takeIf { it.basis in SEEN_ON_THE_LINE }?.let { trainProgress(it.remainingSec, it.currentStation, prevStation, stationId) },
        farAway = trains.firstOrNull()?.let { trainFarAway(it.currentStation, prevStation, stationId) },
    )

    private fun TimetableDto.toDirectionTrains(): DirectionTrains? {
        if (trains.isEmpty()) return null
        return DirectionTrains(
            line = line,
            direction = direction,
            towards = null,
            trains = trains.map { TrainLine(it.destination, it.departsAt.substring(11, 16), clock = true, isExpress = it.isExpress) },
            basis = basisLabel(if (source == "measured") "measured" else "timetable"),
        )
    }

    private companion object {
        val SEOUL: ZoneId = ZoneId.of("Asia/Seoul")
        val CLOCK: DateTimeFormatter = DateTimeFormatter.ofPattern("HH:mm")
        const val REFRESH_MS = 30_000L

        /** 답이 이보다 늦으면 지난 답을 늦어졌다고 표시해 보인다. */
        const val SLOW_MS = 5_000L
        val SEEN_ON_THE_LINE = setOf("realtime", "position")
        const val TIMETABLE_COUNT = 4
        val POSITION_WINDOW: Duration = Duration.ofMinutes(60)
    }
}
