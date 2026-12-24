package io.github.klanary.jigeumchulbal.data.repository

import io.github.klanary.jigeumchulbal.data.remote.ApiCaller
import io.github.klanary.jigeumchulbal.data.remote.ApiResult
import io.github.klanary.jigeumchulbal.data.remote.ApiService
import io.github.klanary.jigeumchulbal.data.remote.ArrivalsDto
import io.github.klanary.jigeumchulbal.data.remote.NearestStationDto
import io.github.klanary.jigeumchulbal.data.remote.StationDto
import io.github.klanary.jigeumchulbal.data.remote.TimetableDto
import java.time.Instant
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter

private val KST: ZoneOffset = ZoneOffset.ofHours(9)

/** 서버에 보내는 시각. 한국 시간 오프셋을 붙인 ISO 형식("2026-11-13T08:00:00+09:00"). */
fun isoKst(at: Instant): String = DateTimeFormatter.ISO_OFFSET_DATE_TIME.format(at.atOffset(KST).withNano(0))

/** 서버에 어디쯤 오는지 물을 고른 열차. [liveNo]와 [expectedAt]은 지난 답에서 받은 값이다(서버는 기억하지 않는다). */
data class TrainFollow(val trainNo: String?, val departsAt: Instant, val liveNo: String? = null, val expectedAt: Instant? = null)

interface StationRepository {
    suspend fun search(q: String, limit: Int = 20): ApiResult<List<StationDto>>

    /**
     * 다음 열차. [reachSec]을 주면 그만큼(초) 뒤에 오는 열차가 나올 때까지 이어서 받는다(통학 알림).
     * [follow]를 주면 그 열차가 언제 오는지도 답한다.
     */
    suspend fun arrivals(
        stationId: String,
        line: String? = null,
        towards: String? = null,
        at: Instant? = null,
        reachSec: Int? = null,
        follow: TrainFollow? = null,
    ): ApiResult<ArrivalsDto>

    /** [from] 이후 시간표 열차 [count]대(재설계 스펙 D11). [from]이 null이면 지금부터. */
    suspend fun timetable(
        stationId: String,
        line: String,
        direction: String,
        from: Instant? = null,
        count: Int = 4,
    ): ApiResult<TimetableDto>

    /** 반경 2km 안의 가장 가까운 역. 없으면 Ok(null). 서버에는 약 100m로 줄인 좌표만 보낸다(보안 원칙 2). */
    suspend fun nearest(lat: Double, lng: Double): ApiResult<NearestStationDto?>
}

class DefaultStationRepository(
    private val api: ApiService,
    private val call: ApiCaller,
) : StationRepository {
    override suspend fun search(q: String, limit: Int): ApiResult<List<StationDto>> =
        call { api.searchStations(q, limit).items }

    override suspend fun arrivals(
        stationId: String,
        line: String?,
        towards: String?,
        at: Instant?,
        reachSec: Int?,
        follow: TrainFollow?,
    ): ApiResult<ArrivalsDto> = call {
        api.arrivals(
            stationId, line, towards, at?.let(::isoKst), reachSec,
            follow?.trainNo, follow?.departsAt?.let(::isoKst), follow?.liveNo, follow?.expectedAt?.let(::isoKst),
        )
    }

    override suspend fun timetable(
        stationId: String,
        line: String,
        direction: String,
        from: Instant?,
        count: Int,
    ): ApiResult<TimetableDto> = call { api.timetable(stationId, line, direction, from?.let(::isoKst), count) }

    override suspend fun nearest(lat: Double, lng: Double): ApiResult<NearestStationDto?> =
        call { api.nearestStation(rough(lat), rough(lng)).station }

    /** 소수점 3자리로 줄인 좌표. */
    private fun rough(degrees: Double): Double = Math.round(degrees * 1000) / 1000.0
}
