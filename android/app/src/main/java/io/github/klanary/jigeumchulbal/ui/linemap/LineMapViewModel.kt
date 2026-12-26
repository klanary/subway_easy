package io.github.klanary.jigeumchulbal.ui.linemap

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import io.github.klanary.jigeumchulbal.data.remote.ApiResult
import io.github.klanary.jigeumchulbal.data.repository.StationRepository
import io.github.klanary.jigeumchulbal.location.LocationProvider
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.text
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/**
 * [message]: 잠깐 보일 안내("가까운 역이 없어요" 등).
 * [selected]: 역 시트를 연 역. 고르는 여정은 RouteFlowViewModel이 갖는다.
 */
/** 안내에 붙는 버튼. */
enum class MessageAction { OPEN_SETTINGS }

data class LineMapUiState(
    val map: LineMapStations? = null,
    val message: String? = null,
    val messageAction: MessageAction? = null,
    val mapFailed: Boolean = false,
    val selected: String? = null,
    /** 열어 둔 역 검색. */
    val search: HomeStep.Search? = null,
)

/** 노선도 홈(재설계 스펙 4.1). 역 위치표를 읽고, 현재 위치에서 가장 가까운 역을 찾는다. */
class LineMapViewModel(
    private val loadStations: () -> LineMapStations,
    private val stations: StationRepository,
    private val location: LocationProvider,
    private val loadDispatcher: CoroutineDispatcher = Dispatchers.Default,
) : ViewModel() {
    private val _state = MutableStateFlow(LineMapUiState())
    val state: StateFlow<LineMapUiState> = _state.asStateFlow()

    init {
        loadMap()
    }

    /** 역 위치표를 읽는다. 실패하면 앱을 끄지 않고 [LineMapUiState.mapFailed]로 알린다. */
    private fun loadMap() {
        viewModelScope.launch(loadDispatcher) {
            val map = runCatching { loadStations() }.getOrNull()
            _state.update { it.copy(map = map, mapFailed = map == null) }
        }
    }

    /** 노선도 실패 화면의 [다시 시도]. */
    fun retryMap() {
        _state.update { it.copy(mapFailed = false) }
        loadMap()
    }

    /** [현재 위치]에서 위치 권한을 거부했다: 설정을 열 수 있는 안내를 띄운다. */
    fun onLocationDenied() {
        _state.update { it.copy(message = Copy.LOCATION_DENIED, messageAction = MessageAction.OPEN_SETTINGS) }
    }

    /** [현재 위치]: 권한을 받은 뒤 부른다. 가까운 역의 시트를 연다. */
    fun locate() {
        _state.update { it.copy(message = Copy.LOCATING, messageAction = null) }
        viewModelScope.launch {
            val point = if (location.hasPermission()) location.current() else null
            if (point == null) {
                _state.update { it.copy(message = Copy.LOCATION_UNAVAILABLE) }
                return@launch
            }
            val nearest = when (val result = stations.nearest(point.lat, point.lng)) {
                is ApiResult.Ok -> result.value
                is ApiResult.Err -> {
                    _state.update { it.copy(message = result.error.text()) }
                    return@launch
                }
            }
            _state.update { if (nearest == null) it.copy(message = Copy.NO_STATION_NEARBY) else it.copy(selected = nearest.id, message = null) }
        }
    }

    /** 홈을 떠났다 돌아와도 보던 위치·배율 그대로 노선도를 보이게 한다. */
    var savedTransform: MapTransform? = null
        private set

    /** 저장해 둔 마지막 화면에서 위치·배율을 이어받는다(이미 보던 위치가 있으면 그대로 둔다). */
    fun restoreTransform(transform: MapTransform) {
        if (savedTransform == null) savedTransform = transform
    }

    fun saveTransform(transform: MapTransform) {
        savedTransform = transform
    }

    /** 노선도 화면 크기(px). 마지막 화면을 저장할 때 쓴다. */
    var viewportWidth = 0
        private set
    var viewportHeight = 0
        private set

    fun saveViewport(width: Int, height: Int) {
        viewportWidth = width
        viewportHeight = height
    }

    /** 역을 누르거나 검색했다: 그 역의 시트를 연다. 노선도에 없는 역도 시트는 열린다. */
    fun selectStation(stationId: String) {
        _state.update { it.copy(selected = stationId, search = null) }
    }

    /** 역 시트나 검색을 닫는다. */
    fun closeSheet() {
        _state.update { it.copy(selected = null, search = null) }
    }

    fun openSearch(slot: TripRole?) {
        _state.update { it.copy(selected = null, search = HomeStep.Search(slot)) }
    }

    fun consumeMessage() {
        _state.update { it.copy(message = null, messageAction = null) }
    }
}
