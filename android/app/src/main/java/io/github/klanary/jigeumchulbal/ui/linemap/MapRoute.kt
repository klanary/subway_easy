package io.github.klanary.jigeumchulbal.ui.linemap

import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.lineColor
import io.github.klanary.jigeumchulbal.ui.routedetail.subwaySteps

/** 노선도 위에 그리는 여정: 구간마다 호선 색 선, 고른 역마다 이름표 달린 점. */
data class MapRoute(val lines: List<MapLine> = emptyList(), val pins: List<MapPin> = emptyList()) {
    val points: List<MapStation> get() = (lines.flatMap { it.points } + pins.map { it.at }).distinct()
}

data class MapLine(val color: Long, val points: List<MapStation>)

/** [selected]: 지금 시트를 연 역. 다른 점보다 크게 그린다. */
data class MapPin(val at: MapStation, val label: String, val selected: Boolean = false)

/** [route]가 아직 없으면 고른 역의 점만 있다. 노선도에 없는 역은 건너뛴다. */
fun mapRoute(map: LineMapStations, trip: TripDraft, route: RouteDto?): MapRoute {
    fun pin(station: StationRef?, label: String) = station?.let { map.find(it.id) }?.let { MapPin(it, "$label ${it.name}") }
    val lines = route?.let(::subwaySteps).orEmpty().mapNotNull { step ->
        val points = (step.stops ?: listOfNotNull(step.boardStationId, step.alightStationId)).mapNotNull { map.findByName(it, step.lineName) }
        MapLine(lineColor(step.lineName), points).takeIf { points.size >= 2 }
    }
    return MapRoute(lines, listOfNotNull(pin(trip.from, Copy.ORIGIN), pin(trip.via, Copy.VIA), pin(trip.to, Copy.DEST)))
}

/** 시트를 연 역을 도드라지게 한다. 여정에 이미 있는 역이면 그 이름표("출발 시청")를 키운다. 겹쳐도 보이게 맨 뒤에 그린다. */
fun MapRoute.select(station: MapStation?): MapRoute {
    if (station == null) return this
    val pin = pins.find { it.at == station } ?: MapPin(station, station.name)
    return copy(pins = pins.filter { it.at != station } + pin.copy(selected = true))
}
