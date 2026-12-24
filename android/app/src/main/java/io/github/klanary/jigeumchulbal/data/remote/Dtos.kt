package io.github.klanary.jigeumchulbal.data.remote

import kotlinx.serialization.Serializable

// 서버 응답 형식(스펙 6.2). 필드 이름은 JSON 키와 같다. 앱은 서울시 형식을 모른다.

@Serializable
data class StationDto(
    val id: String,
    val name: String,
    val lines: List<String>,
    val lat: Double,
    val lng: Double,
)

@Serializable
data class StationSearchDto(val items: List<StationDto>)

@Serializable
data class TrainDto(
    val destination: String? = null,
    val remainingSec: Int? = null,
    val message: String = "",
    val isLast: Boolean = false,
    val isExpress: Boolean = false,
    /** 열차 번호. 예전 서버에는 없다. */
    val trainNo: String? = null,
    /** 열차가 지금 있는 역 이름. 예전 서버에는 없다(수동 검토 2026-11-22). */
    val currentStation: String? = null,
    /** 시각의 근거: realtime, position(열차 위치 계산), timetable, measured. 예전 서버에는 없다(2026-11-22). */
    val basis: String = "realtime",
)

@Serializable
data class ArrivalGroupDto(
    val line: String,
    /** 상행·하행·내선·외선. 비서울 노선([source] "none")은 null이다. */
    val direction: String? = null,
    val towards: String? = null,
    val trains: List<TrainDto>,
    /** 열차 정보 출처(재설계 스펙 5.1): "realtime", "timetable"(실시간이 없는 방향), "none"(비서울 노선). */
    val source: String = "realtime",
    /** 이 방향으로 볼 때 이전역·다음역 이름. 예전 서버에는 없다(수동 검토 2026-11-22). */
    val prevStation: String? = null,
    val nextStation: String? = null,
)

@Serializable
data class ArrivalsDto(
    val stationId: String,
    val updatedAt: String,
    val stale: Boolean = false,
    val groups: List<ArrivalGroupDto>,
    /** 고른 열차를 물었을 때의 답. 묻지 않았거나 예전 서버면 null. */
    val chosen: FollowedTrainDto? = null,
)

/**
 * 고른 열차가 지금 어떻게 오고 있는지. [state]: "live"(실시간에서 찾음), "scheduled"(아직 안 보임, 고른 출발 시각을 쓴다),
 * "left"(따라가던 열차가 떠남, 지난 예상 시각을 그대로 둔다).
 */
@Serializable
data class FollowedTrainDto(
    val state: String,
    val remainingSec: Int? = null,
    val destination: String? = null,
    val liveNo: String? = null,
)

@Serializable
data class NearestStationDto(val id: String, val name: String, val distanceM: Int)

/** 반경 2km 안에 역이 없으면 [station]이 null이다. */
@Serializable
data class NearestDto(val station: NearestStationDto? = null)

/** 시간표 열차(재설계 스펙 6). [departsAt]은 ISO 시각. */
@Serializable
data class TimetableTrainDto(
    val departsAt: String,
    val destination: String? = null,
    val isExpress: Boolean = false,
    val trainNo: String? = null,
)

@Serializable
data class TimetableDto(
    val stationId: String,
    val line: String,
    val direction: String,
    val trains: List<TimetableTrainDto>,
    /** "official"(서울시 시간표), "measured"(VM 실측, 시간표 API가 없는 노선), "none". */
    val source: String = "official",
)

@Serializable
enum class StepMode { WALK, SUBWAY, BUS }

@Serializable
data class StepDto(
    val mode: StepMode,
    val durationSec: Int,
    val distanceM: Int,
    val guidance: String = "",
    /** [위도, 경도] 목록 */
    val path: List<List<Double>> = emptyList(),
    val lineName: String? = null,
    val routeName: String? = null,
    val stops: List<String>? = null,
    val boardStationId: String? = null,
    val alightStationId: String? = null,
    /** 환승해서 타는 지하철 단계만: 이 역에 걸어 도착하는 예상 시각(ISO)과 그 뒤 열차 2대. */
    val boardAfter: String? = null,
    val transferTrains: List<TransferTrainDto>? = null,
    /** 운행표로 고른 열차(경로 설계 2026-11-18): 탈 역 출발·내릴 역 도착(ISO), 번호, 급행, 행선지. */
    val departsAt: String? = null,
    val arrivesAt: String? = null,
    val trainNo: String? = null,
    val isExpress: Boolean = false,
    val destination: String? = null,
    /** "official"(서울시 시간표) 또는 "measured"(실측). */
    val source: String? = null,
    /** 구간 시간으로 어림한 시각(열차 번호로 못 묶는 노선). */
    val estimated: Boolean = false,
    /** 이 구간에서 고를 수 있는 열차(출발 순, 열차 고르기 설계 2026-11-18). 옛 서버·저장본은 null. */
    val candidates: List<CandidateDto>? = null,
)

/** 구간에서 탈 수 있는 열차 하나: 탈 역 출발, 내릴 역 도착(ISO). */
@Serializable
data class CandidateDto(
    val trainNo: String? = null,
    val departsAt: String,
    val arrivesAt: String? = null,
    val isExpress: Boolean = false,
    val destination: String? = null,
    val source: String? = null,
    val estimated: Boolean = false,
)

/** 환승역에서 타고 온 열차가 도착한 뒤 출발하는 열차. 첫째와 그다음 열차. */
@Serializable
data class TransferTrainDto(
    val departsAt: String,
    val destination: String? = null,
    val source: String = "timetable",
)

@Serializable
data class LegDto(val steps: List<StepDto>)

@Serializable
data class FirstBoardingDto(
    val stationId: String? = null,
    val lineName: String,
    val towards: String? = null,
    val secToBoarding: Int,
    val allWalkBeforeBoarding: Boolean,
    val nextTrains: List<TrainDto>? = null,
)

@Serializable
data class RouteDto(
    val id: String,
    /** SUBWAY, BUS, MIXED, WALK */
    val type: String,
    val totalSec: Int,
    val distanceM: Int,
    val transfers: Int,
    val fare: Int? = null,
    val legs: List<LegDto>,
    val firstBoarding: FirstBoardingDto? = null,
    /** 출발 시각을 지정했을 때만: 첫 열차 출발 시각과 도착 예상(ISO). */
    val departAt: String? = null,
    val arriveAt: String? = null,
)

@Serializable
data class RoutesDto(
    val updatedAt: String,
    val stale: Boolean = false,
    val routes: List<RouteDto>,
)

@Serializable
data class ErrorBodyDto(val error: ErrorDto)

@Serializable
data class ErrorDto(val code: String, val reason: String? = null, val message: String)
