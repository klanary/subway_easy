package io.github.klanary.jigeumchulbal.ui.routeedit

import io.github.klanary.jigeumchulbal.ui.routes.fastest
import io.github.klanary.jigeumchulbal.ui.linemap.TripDraft
import io.github.klanary.jigeumchulbal.ui.linemap.TripRole
import io.github.klanary.jigeumchulbal.data.repository.RecentRouteRepository
import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.data.remote.ApiResult
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.data.remote.RoutesDto
import io.github.klanary.jigeumchulbal.data.remote.StepMode
import io.github.klanary.jigeumchulbal.data.repository.FavoriteRepository
import io.github.klanary.jigeumchulbal.data.repository.RouteRepository
import io.github.klanary.jigeumchulbal.data.repository.StationRepository
import io.github.klanary.jigeumchulbal.data.repository.from
import io.github.klanary.jigeumchulbal.data.repository.to
import io.github.klanary.jigeumchulbal.data.repository.via
import io.github.klanary.jigeumchulbal.location.LocationProvider
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.UiState
import io.github.klanary.jigeumchulbal.ui.common.text
import io.github.klanary.jigeumchulbal.ui.common.toUiState
import io.github.klanary.jigeumchulbal.ui.routedetail.ExpressFilter
import io.github.klanary.jigeumchulbal.ui.routedetail.PickedSegment
import io.github.klanary.jigeumchulbal.ui.routedetail.SegmentChoice
import io.github.klanary.jigeumchulbal.ui.routedetail.move
import io.github.klanary.jigeumchulbal.ui.routedetail.pickTrains
import io.github.klanary.jigeumchulbal.ui.routedetail.setFilter
import io.github.klanary.jigeumchulbal.ui.routedetail.subwaySteps
import io.github.klanary.jigeumchulbal.ui.routedetail.unpin
import io.github.klanary.jigeumchulbal.ui.routedetail.withPicks
import java.time.OffsetDateTime
import java.time.Instant
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/** 고르는 여정과 그 경로. [results]가 null이면 아직 출발·도착이 다 정해지지 않았다. */
data class RouteFlowState(
    val trip: TripDraft = TripDraft(),
    /** [현재 위치에서]로 출발역을 못 찾은 까닭. */
    val originHint: String? = null,
    /** null이면 지금 출발(재설계 스펙 4.4). */
    val departAt: Instant? = null,
    val results: UiState<RoutesDto>? = null,
    val receivedAt: Long? = null,
    val selectedRouteId: String? = null,
    val isFavorite: Boolean = false,
    /** 경로 시트에서 구간마다 고른 열차(열차 고르기 설계 2026-11-18). 경로를 고르거나 다시 찾으면 비운다. */
    val choices: List<SegmentChoice> = emptyList(),
    /** "더 늦은 열차 불러오기" 중. */
    val loadingMore: Boolean = false,
    /** 더 늦은 열차를 불러와도 새 열차가 없던 구간(최종 리뷰 #4). [다음]을 끈다. */
    val exhausted: Set<Int> = emptySet(),
    /** 더 늦은 열차를 불러오지 못한 구간. 다시 누를 수 있다. */
    val laterFailed: Int? = null,
) {
    /**
     * 알림을 화면에 보이는 그 열차에 맞출지: 열차를 직접 바꿨거나(고정 또는 급행 필터) 출발 시각을 정했다.
     * 아니면 "지금 출발"이라 알림은 실시간 첫 열차로 한다(설계 §5.4).
     */
    val followsTrain: Boolean
        get() = departAt != null || choices.any { it.pinned != null || it.filter != ExpressFilter.ALL }

    val selectedRoute: RouteDto?
        get() = (results as? UiState.Content)?.data?.routes?.find { it.id == selectedRouteId }

    /** 구간마다 계산한 열차(고정·자동 맞춤·경고). */
    val picks: List<PickedSegment> by lazy { selectedRoute?.let { pickTrains(it, choices) }.orEmpty() }

    /** 고른 열차로 바꾼 경로. 제목·알림·루틴이 쓴다. */
    val pickedRoute: RouteDto? by lazy { selectedRoute?.withPicks(picks) }
}

/** 여정의 주인. 홈에 하나만 있다. 출발·도착이 정해지는 순간 경로를 찾고 가장 먼저 도착하는 경로를 고른다. */
class RouteFlowViewModel(
    private val routes: RouteRepository,
    private val stations: StationRepository,
    private val location: LocationProvider,
    private val favorites: FavoriteRepository,
    private val recentRoutes: RecentRouteRepository? = null,
    private val saved: SavedStateHandle = SavedStateHandle(),
    private val clock: () -> Long = System::currentTimeMillis,
) : ViewModel() {
    private val _state = MutableStateFlow(RouteFlowState())
    val state: StateFlow<RouteFlowState> = _state.asStateFlow()

    private val history = mutableListOf<TripDraft>()
    private var searchJob: Job? = null
    private var loadJob: Job? = null
    private var locateJob: Job? = null

    init {
        restore()
        viewModelScope.launch { state.collect(::save) }
    }

    /** 시스템이 앱을 정리했다가 되살린 화면이면 고른 역을 되돌리고, 결과를 보던 중이었으면 다시 찾는다. */
    private fun restore() {
        val before = saved.get<String>(SAVED_KEY)?.let { Json.decodeFromString<SavedFlow>(it) } ?: return
        _state.value = RouteFlowState(trip = before.trip, departAt = before.departAtSec?.let(Instant::ofEpochSecond))
        search()
    }

    private fun save(s: RouteFlowState) {
        saved[SAVED_KEY] = Json.encodeToString(SavedFlow(s.trip, s.departAt?.epochSecond))
    }

    /** 여정을 바꾼다. 이전 결과는 맞지 않으므로 지우고, 출발·도착이 다 있으면 바로 찾는다. */
    fun setTrip(trip: TripDraft) {
        val before = _state.value.trip
        if (trip == before) return
        history += before
        show(trip)
    }

    /** 뒤로: 바로 앞의 여정으로 돌아간다. 처음까지 왔으면 [clear]와 같다. */
    fun back() {
        val before = history.let { if (it.isEmpty()) null else it.removeAt(it.lastIndex) } ?: TripDraft()
        if (before.isEmpty) clear() else show(before)
    }

    private fun show(trip: TripDraft) {
        cancelJobs()
        _state.update { RouteFlowState(trip = trip, departAt = it.departAt) }
        search()
    }

    fun put(role: TripRole, station: StationRef) = setTrip(_state.value.trip.put(role, station))

    fun removeVia() = setTrip(_state.value.trip.copy(via = null))

    /** 경유지는 그대로 두고 출발과 도착만 바꾼다. */
    fun swap() = setTrip(_state.value.trip.swapped())

    /** 처음으로: 여정과 출발 시각을 모두 지운다. */
    fun clear() {
        cancelJobs()
        history.clear()
        _state.value = RouteFlowState()
    }

    private fun cancelJobs() {
        searchJob?.cancel()
        loadJob?.cancel()
        locateJob?.cancel()
    }

    /** [현재 위치에서]: 권한을 물은 뒤 부른다. 가장 가까운 역이 출발이 되고, 못 찾으면 까닭을 말한다. */
    fun useCurrentLocation() {
        locateJob?.cancel()
        fun say(hint: String) = _state.update { it.copy(originHint = hint) }
        if (!location.hasPermission()) return say(Copy.LOCATION_DENIED)
        say(Copy.LOCATING)
        locateJob = viewModelScope.launch {
            val point = location.current() ?: return@launch say(Copy.LOCATION_UNAVAILABLE)
            when (val result = stations.nearest(point.lat, point.lng)) {
                is ApiResult.Err -> say(result.error.text())
                is ApiResult.Ok -> result.value?.let { put(TripRole.FROM, StationRef(it.id, it.name)) } ?: say(Copy.NO_STATION_NEARBY)
            }
        }
    }

    /** 출발 시각을 바꾸고 다시 검색한다. null이면 지금 출발. */
    fun setDepartAt(at: Instant?) {
        _state.update { it.copy(departAt = at) }
        search()
    }

    fun search() {
        val current = _state.value
        if (!current.trip.ready) return
        val origin = current.trip.from ?: return
        val dest = current.trip.to ?: return
        searchJob?.cancel()
        loadJob?.cancel()
        _state.update { it.copy(results = UiState.Loading, selectedRouteId = null, choices = emptyList(), loadingMore = false, exhausted = emptySet(), laterFailed = null) }
        searchJob = viewModelScope.launch {
            val result = routes.routes(origin, dest, current.trip.via, current.departAt)
            val at = clock()
            if (result is ApiResult.Ok) {
                favorites.recordUsageIfFavorite(origin, current.trip.via, dest, at)
                recentRoutes?.record(origin, current.trip.via, dest) // 역 검색의 [최근 경로](수동 검토 2026-11-22)
            }
            val favorite = favorites.find(origin, current.trip.via, dest) != null
            _state.update {
                it.copy(
                    results = result.toUiState(isEmpty = { dto -> dto.routes.isEmpty() }, isStale = { dto -> dto.stale }),
                    receivedAt = at,
                    selectedRouteId = (result as? ApiResult.Ok)?.value?.routes?.fastest()?.id,
                    isFavorite = favorite,
                )
            }
        }
    }

    /** 경로 시트의 [★]. 지금 출발·경유·도착을 즐겨찾는 경로에 넣거나 뺀다. */
    fun toggleFavorite() {
        val current = _state.value
        val origin = current.trip.from ?: return
        val dest = current.trip.to ?: return
        viewModelScope.launch {
            val existing = favorites.find(origin, current.trip.via, dest)
            if (existing != null) favorites.remove(existing.id) else favorites.add(origin, current.trip.via, dest)
            _state.update { it.copy(isFavorite = existing == null) }
        }
    }

    fun select(routeId: String) {
        loadJob?.cancel() // 앞 경로의 "더 늦은 열차" 응답이 새 선택에 섞이지 않게
        _state.update { it.copy(selectedRouteId = routeId, choices = emptyList(), loadingMore = false, exhausted = emptySet(), laterFailed = null) }
    }

    /** 구간 [segment]의 열차를 [delta](−1 이전, +1 다음)만큼 옮기고 고정한다. */
    fun moveTrain(segment: Int, delta: Int) = updateChoices { route, choices -> move(route, choices, segment, delta) }

    fun setExpressFilter(segment: Int, filter: ExpressFilter) = updateChoices { _, choices -> setFilter(choices, segment, filter) }

    fun unpin(segment: Int) = updateChoices { _, choices -> unpin(choices, segment) }

    private fun updateChoices(change: (RouteDto, List<SegmentChoice>) -> List<SegmentChoice>) {
        _state.update { s -> s.selectedRoute?.let { s.copy(choices = change(it, s.choices)) } ?: s }
    }

    /**
     * 구간 [segment]의 후보 끝을 넘을 때: 그 구간 마지막 후보 출발 + 1분으로 경로를 다시 받아, 지하철 구간 열
     * (노선·탄 역·내릴 역)이 같은 경로의 후보를 구간마다 합친다. 검색 조건(출발 시각)과 결과 목록 순서는 그대로 둔다.
     */
    fun loadLater(segment: Int) {
        val current = _state.value
        val route = current.selectedRoute ?: return
        val origin = current.trip.from ?: return
        val dest = current.trip.to ?: return
        if (current.loadingMore) return
        val step = subwaySteps(route).getOrNull(segment) ?: return
        val last = step.candidates?.lastOrNull()?.departsAt ?: step.departsAt ?: return
        // 경로는 출발역에서 찾으므로, 이 구간을 타기까지 걸리는 시간만큼 앞당겨 묻는다(최종 리뷰 #3).
        val offset = if (step.departsAt != null && route.departAt != null) {
            java.time.Duration.between(OffsetDateTime.parse(route.departAt).toInstant(), OffsetDateTime.parse(step.departsAt).toInstant())
                .coerceAtLeast(java.time.Duration.ZERO)
        } else {
            java.time.Duration.ZERO
        }
        val at = OffsetDateTime.parse(last).toInstant().plusSeconds(60).minus(offset)
        _state.update { it.copy(loadingMore = true, laterFailed = null) }
        loadJob = viewModelScope.launch {
            val result = routes.routes(origin, dest, current.trip.via, at)
            val later = (result as? ApiResult.Ok)?.value?.routes?.firstOrNull { it.segmentKey() == route.segmentKey() }
            _state.update { s ->
                val content = s.results as? UiState.Content
                if (content == null || result !is ApiResult.Ok) return@update s.copy(loadingMore = false, laterFailed = segment)
                val before = subwaySteps(route).getOrNull(segment)?.candidates?.size ?: 0
                val mergedRoute = later?.let { route.mergeCandidates(it) }
                val after = mergedRoute?.let { subwaySteps(it).getOrNull(segment)?.candidates?.size } ?: before
                // 같은 경로가 없거나 새 열차가 없으면 이 구간은 더 불러올 수 없다(최종 리뷰 #4)
                val exhausted = if (after > before) s.exhausted else s.exhausted + segment
                val routesNow = content.data.routes.map { if (it.id == route.id && mergedRoute != null) mergedRoute else it }
                s.copy(results = content.copy(data = content.data.copy(routes = routesNow)), loadingMore = false, exhausted = exhausted)
            }
        }
    }

}

private const val SAVED_KEY = "trip"

/** 앱이 정리돼도 남기는 것. 결과는 크고 금방 낡으므로 남기지 않고 다시 찾는다. */
@Serializable
private data class SavedFlow(
    val trip: TripDraft,
    val departAtSec: Long?,
)

/** 같은 경로인지 비교하는 열: 지하철 구간마다 노선·탄 역·내릴 역. */
private fun RouteDto.segmentKey() = subwaySteps(this).map { Triple(it.lineName, it.boardStationId, it.alightStationId) }

/** 구간마다 [other]의 후보를 더한다(번호+출발로 중복 제거, 출발 순). */
private fun RouteDto.mergeCandidates(other: RouteDto): RouteDto {
    val extra = subwaySteps(other).map { it.candidates.orEmpty() }
    var k = 0
    return copy(
        legs = legs.map { leg ->
            leg.copy(
                steps = leg.steps.map { step ->
                    if (step.mode != StepMode.SUBWAY) return@map step
                    val more = extra.getOrNull(k++).orEmpty()
                    val all = (step.candidates.orEmpty() + more)
                        .distinctBy { it.trainNo to it.departsAt }
                        .sortedBy { OffsetDateTime.parse(it.departsAt).toInstant() }
                    step.copy(candidates = all)
                },
            )
        },
    )
}
