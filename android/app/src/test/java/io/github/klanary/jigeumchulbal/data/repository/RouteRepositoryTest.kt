package io.github.klanary.jigeumchulbal.data.repository

import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.data.remote.ApiCaller
import io.github.klanary.jigeumchulbal.data.remote.ApiService
import io.github.klanary.jigeumchulbal.data.remote.ArrivalsDto
import io.github.klanary.jigeumchulbal.data.remote.NearestDto
import io.github.klanary.jigeumchulbal.data.remote.NetworkMonitor
import io.github.klanary.jigeumchulbal.data.remote.RoutesDto
import io.github.klanary.jigeumchulbal.data.remote.StationSearchDto
import io.github.klanary.jigeumchulbal.data.remote.TimetableDto
import java.time.Instant
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Test

data class RoutesArgs(val from: String, val to: String, val via: String?, val departAt: String?)

data class TimetableArgs(val id: String, val line: String, val direction: String, val from: String?, val count: Int)

/** 마지막 호출의 인자를 기록하는 테스트용 ApiService. 다른 호출은 쓰지 않는다. */
class RecordingApiService : ApiService {
    var lastRoutes: RoutesArgs? = null
    var lastTimetable: TimetableArgs? = null
    var lastNearest: Pair<Double, Double>? = null

    override suspend fun routes(from: String, to: String, via: String?, departAt: String?): RoutesDto {
        lastRoutes = RoutesArgs(from, to, via, departAt)
        return RoutesDto(updatedAt = "2026-11-03T08:00:00+09:00", routes = emptyList())
    }

    override suspend fun timetable(id: String, line: String, direction: String, from: String?, count: Int): TimetableDto {
        lastTimetable = TimetableArgs(id, line, direction, from, count)
        return TimetableDto(id, line, direction, emptyList())
    }

    override suspend fun nearestStation(lat: Double, lng: Double): NearestDto {
        lastNearest = lat to lng
        return NearestDto(null)
    }

    override suspend fun health(): Map<String, String> = error("not used")
    override suspend fun searchStations(q: String, limit: Int): StationSearchDto = error("not used")
    var lastArrivalsAt: String? = null
    var lastReach: Int? = null
    var lastFollow: List<String?> = emptyList()
    override suspend fun arrivals(
        id: String,
        line: String?,
        towards: String?,
        at: String?,
        reachSec: Int?,
        trainNo: String?,
        departsAt: String?,
        liveNo: String?,
        expectedAt: String?,
    ): ArrivalsDto {
        lastFollow = listOf(trainNo, departsAt, liveNo, expectedAt)
        lastReach = reachSec
        lastArrivalsAt = at
        return ArrivalsDto(id, "2026-11-13T19:00:00+09:00", groups = emptyList())
    }
}

class RouteRepositoryTest {
    private val api = RecordingApiService()
    private val caller = ApiCaller(Json, NetworkMonitor { true })
    private val mapo = StationRef("마포", "마포")
    private val gongdeok = StationRef("공덕", "공덕")
    private val hongdae = StationRef("홍대입구", "홍대입구")

    @Test fun sendsStationIds() = runTest {
        DefaultRouteRepository(api, caller).routes(mapo, hongdae, via = gongdeok)
        assertEquals(RoutesArgs("마포", "홍대입구", "공덕", null), api.lastRoutes)
    }

    @Test fun arrivalsAtIsKstIsoWithSeconds() = runTest { // 다른 시각 인자와 같은 형식(isoKst)
        DefaultStationRepository(api, caller).arrivals("시청", at = java.time.Instant.parse("2026-11-13T10:30:00Z"))
        assertEquals("2026-11-13T19:30:00+09:00", api.lastArrivalsAt)
    }

    @Test fun departAtIsKstIso() = runTest {
        DefaultRouteRepository(api, caller).routes(mapo, gongdeok, departAt = Instant.parse("2026-11-12T23:00:00.123Z"))
        assertEquals("2026-11-13T08:00:00+09:00", api.lastRoutes!!.departAt)
    }

    @Test fun timetableSendsLineDirectionAndTime() = runTest {
        DefaultStationRepository(api, caller).timetable("영등포구청", "5호선", "상행", Instant.parse("2026-11-12T23:00:00Z"), 4)
        assertEquals(TimetableArgs("영등포구청", "5호선", "상행", "2026-11-13T08:00:00+09:00", 4), api.lastTimetable)
    }

    /** 보안 원칙 2: 정확한 위치는 폰 밖으로 나가지 않는다. 소수점 3자리(약 100m)만 보낸다. */
    @Test fun nearestSendsOnlyRoughLocation() = runTest {
        DefaultStationRepository(api, caller).nearest(37.566826, 126.9778123)
        assertEquals(37.567 to 126.978, api.lastNearest)
    }

    @Test fun arrivalsPassesHowFarToReach() = runTest {
        DefaultStationRepository(api, caller).arrivals("시청", line = "1호선", towards = "종각", reachSec = 660)
        assertEquals(660, api.lastReach)
        DefaultStationRepository(api, caller).arrivals("시청")
        assertEquals(null, api.lastReach)
        assertEquals(listOf(null, null, null, null), api.lastFollow)
    }

    @Test fun arrivalsPassesTheChosenTrain() = runTest {
        val departs = Instant.parse("2026-11-12T23:00:00Z")
        val follow = TrainFollow("2187", departs, liveNo = "3187", expectedAt = departs.plusSeconds(90))
        DefaultStationRepository(api, caller).arrivals("성수", line = "2호선", follow = follow)
        assertEquals(listOf("2187", "2026-11-13T08:00:00+09:00", "3187", "2026-11-13T08:01:30+09:00"), api.lastFollow)
    }
}
