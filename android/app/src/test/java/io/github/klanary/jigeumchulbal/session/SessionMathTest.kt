package io.github.klanary.jigeumchulbal.session

import io.github.klanary.jigeumchulbal.data.remote.CandidateDto
import io.github.klanary.jigeumchulbal.data.remote.ArrivalGroupDto
import io.github.klanary.jigeumchulbal.data.remote.FollowedTrainDto
import io.github.klanary.jigeumchulbal.data.remote.LegDto
import io.github.klanary.jigeumchulbal.data.remote.StepDto
import io.github.klanary.jigeumchulbal.data.remote.StepMode
import io.github.klanary.jigeumchulbal.data.remote.TrainDto
import io.github.klanary.jigeumchulbal.fixtures.specRoute
import io.github.klanary.jigeumchulbal.ui.common.formatClock
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.OffsetDateTime

class SessionMathTest {
    private fun t(sec: Int?, dest: String = "성수") = TrainDto(dest, sec)

    private fun step(mode: StepMode, sec: Int, line: String? = null, stops: Int = 2, route: String? = null) =
        StepDto(
            mode, sec, 0, lineName = line, routeName = route,
            stops = if (mode == StepMode.WALK) null else List(stops) { "역$it" },
        )

    private fun route(vararg legs: List<StepDto>) = specRoute().copy(legs = legs.map { LegDto(it) })

    private val twoLines = route(
        listOf(
            step(StepMode.WALK, 300), step(StepMode.SUBWAY, 600, "2호선", 3),
            step(StepMode.WALK, 120), step(StepMode.SUBWAY, 900, "3호선", 5), step(StepMode.WALK, 200),
        ),
    )

    @Test fun departurePicksFirstCatchableTrain() =
        assertEquals(
            TrainPlan(alertAt = 120_000, trainArrivalAt = 600_000, destination = "성수"),
            departurePlan(listOf(t(300), t(600), t(900)), receivedAt = 0, travelSec = 420, marginSec = 60),
        )

    @Test fun noCatchableTrain() {
        assertNull(departurePlan(listOf(t(300), t(null)), 0, 420, 60))
        assertNull(departurePlan(emptyList(), 0, 420, 60))
    }

    @Test fun minutesBeforeAlertsAtLeadOrImmediately() {
        assertEquals(TrainPlan(420_000, 600_000, "성수"), minutesBeforePlan(listOf(t(600)), 0, leadSec = 180, now = 0))
        assertEquals(5_000L, minutesBeforePlan(listOf(t(120)), 0, 180, now = 5_000)!!.alertAt)
    }

    @Test fun planKeepsTrainNo() = assertEquals(
        "5123",
        departurePlan(listOf(TrainDto("하남검단산", 600, trainNo = "5123")), receivedAt = 0, travelSec = 420, marginSec = 60)!!.trainNo,
    )

    @Test fun alightPointsFromFirstTransit() {
        val p = alightPoints(twoLines, boardedAt = 0, from = StartFrom.FIRST_TRANSIT, leadSec = 120)
        assertEquals(listOf(600_000L, 1_620_000L), p.map { it.alightAt })
        assertEquals(listOf(480_000L, 1_500_000L), p.map { it.alertAt })
        assertEquals(listOf(PointKind.TRANSFER, PointKind.FINAL), p.map { it.kind })
        assertEquals(listOf(2, 4), p.map { it.stopsToGo })
        assertEquals("3호선", p[0].nextLine)
    }

    @Test fun firstSubwaySkipsEarlierBus() {
        val r = route(
            listOf(step(StepMode.BUS, 300, route = "7016"), step(StepMode.WALK, 60), step(StepMode.SUBWAY, 600, "2호선")),
        )
        assertEquals(listOf(600_000L), alightPoints(r, 0, StartFrom.FIRST_SUBWAY, 120).map { it.alightAt })
    }

    @Test fun shortRideAlertsImmediately() {
        val r = route(listOf(step(StepMode.SUBWAY, 90, "2호선")))
        assertEquals(
            10_000L,
            alightPoints(r, boardedAt = 10_000, from = StartFrom.FIRST_TRANSIT, leadSec = 120).single().alertAt,
        )
    }

    @Test fun viaLegEndIsViaPoint() {
        val r = route(
            listOf(step(StepMode.SUBWAY, 600, "2호선")),
            listOf(step(StepMode.WALK, 60), step(StepMode.SUBWAY, 300, "6호선")),
        )
        assertEquals(listOf(PointKind.VIA, PointKind.FINAL), alightPoints(r, 0, StartFrom.FIRST_TRANSIT, 120).map { it.kind })
    }

    /** 같은 열차로 지나가는 경유역에서는 내리지 않으므로 알리지 않는다. 다른 열차로 갈아타면 알린다. */
    @Test fun ridingThroughTheViaIsNotAPoint() {
        fun ride(no: String?, dep: String, arr: String, stops: Int) = step(StepMode.SUBWAY, 240, "1호선", stops).copy(
            trainNo = no, departsAt = "2026-12-25T$dep+09:00", arrivesAt = "2026-12-25T$arr+09:00",
        )
        val first = ride("K802", "05:23:00", "05:27:00", 3)
        val boarded = at("12-25T05:23")
        fun points(second: StepDto) = alightPoints(route(listOf(first), listOf(second)), boarded, StartFrom.FIRST_SUBWAY, 120)

        val only = points(ride("K802", "05:27:30", "05:29:00", 2)).single()
        assertEquals(PointKind.FINAL, only.kind)
        assertEquals(listOf(360_000L, 240_000L, 3L), listOf(only.alightAt - boarded, only.alertAt - boarded, only.stopsToGo.toLong()))
        assertEquals(listOf(PointKind.VIA, PointKind.FINAL), points(ride("S904", "05:30:00", "05:31:30", 2)).map { it.kind })
    }

    @Test fun alightUsesTrainArrivalTimesIncludingTransferWait() {
        // 운행표 경로(2026-11-18): 08:00→08:10 탄 뒤 환승역에서 10분 기다려 08:20→08:30.
        // 단계 소요만 더하면 둘째 하차가 08:20으로 10분 일찍 울린다(최종 리뷰 #4).
        fun ride(dep: String, arr: String) = step(StepMode.SUBWAY, 600, line = "5호선").copy(
            departsAt = "2026-11-18T$dep:00+09:00", arrivesAt = "2026-11-18T$arr:00+09:00",
        )
        val r = route(listOf(ride("08:00", "08:10"), step(StepMode.WALK, 120), ride("08:20", "08:30")))
        fun alights(boarded: String) = alightPoints(r, at(boarded), StartFrom.FIRST_SUBWAY, leadSec = 120).map { clock(it.alightAt) }
        assertEquals(listOf("08:10", "08:30"), alights("11-18T08:00"))
        assertEquals(listOf("08:08", "08:28"), alights("11-18T07:58")) // 앞 열차를 탔으면 갈아탈 열차도 그만큼 이르다고 본다
        // 늦게 타도 갈아탈 열차가 같으면 도착은 그대로다(2026-12-25 점검: 5분 늦게 타면 5분 늦게 울렸다).
        assertEquals(listOf("08:15", "08:30"), alights("11-18T08:05"))
        // 그 열차도 놓치면 바로 다음 열차를 탄다고 본다: 늦게 울리는 것보다 일찍 울리는 편이 낫다.
        assertEquals(listOf("08:20", "08:32"), alights("11-18T08:10"))
        // 루틴은 만든 날의 경로로 다른 날 탄다: 그날의 기다림을 모르니 더하지 않는다.
        assertEquals(listOf("08:10", "08:22"), alights("11-20T08:00"))
        assertEquals(listOf("18:10", "18:22"), alights("11-17T18:00"))
    }

    private fun at(time: String) = OffsetDateTime.parse("2026-$time:00+09:00").toInstant().toEpochMilli()
    private fun clock(at: Long) = formatClock(at)

    @Test fun stopLabels() {
        fun pt(name: String, bus: Boolean) = AlightPoint(name, bus, PointKind.FINAL, 0, 0, 1)
        assertEquals("홍대입구역", stopLabel(pt("홍대입구", false)))
        assertEquals("서울역", stopLabel(pt("서울역", false)))
        assertEquals("신촌오거리 정류장", stopLabel(pt("신촌오거리", true)))
    }

    @Test fun pickGroupByLineAndDirection() {
        val inner = ArrivalGroupDto("2호선", "내선", "신촌", emptyList())
        val outer = ArrivalGroupDto("2호선", "외선", "합정", emptyList())
        assertEquals(outer, pickGroup(listOf(inner, outer), WaitTarget("홍대입구", "홍대입구", "2호선", "합정", "외선")))
        assertEquals(inner, pickGroup(listOf(inner, outer), WaitTarget("홍대입구", "홍대입구", "2호선", "신촌", null)))
    }

    @Test fun hasTransitOnlyWhenThereIsARide() {
        assertTrue(twoLines.hasTransit())
        assertFalse(route(listOf(step(StepMode.WALK, 300))).hasTransit())
    }

    @Test fun withoutPathsDropsCoordinatesOnly() {
        val stripped = twoLines.withoutPaths()
        assertEquals(emptyList<List<Double>>(), stripped.legs.flatMap { it.steps }.flatMap { it.path })
        assertEquals(twoLines.legs.flatMap { it.steps }.map { it.durationSec }, stripped.legs.flatMap { it.steps }.map { it.durationSec })
    }

    @Test fun withoutPathsDropsCandidates() {
        // 세션·루틴 저장본에는 후보 열차 목록을 남기지 않는다(DataStore 크기).
        val candidate = CandidateDto(trainNo = "5301", departsAt = "2026-11-18T08:05:00+09:00")
        val withCandidates = twoLines.copy(
            legs = twoLines.legs.map { leg -> leg.copy(steps = leg.steps.map { it.copy(candidates = listOf(candidate)) }) },
        )
        assertTrue(withCandidates.withoutPaths().legs.flatMap { it.steps }.all { it.candidates == null })
    }

    // ── 고른 열차로 출발 알림(열차 고르기 설계 §5.4) ──
    private val chosen = ChosenTrain(trainNo = "5301", departsAt = 900_000L)

    @Test fun chosenPlanUsesTheTrainTheServerFound() {
        val found = FollowedTrainDto("live", remainingSec = 840, destination = "마천", liveNo = "05301")
        val plan = chosenPlan(found, receivedAt = 100_000, chosen = chosen, previous = null, travelSec = 0, marginSec = 60)
        assertEquals(TrainPlan(880_000, 940_000, "마천", trainNo = "5301", liveNo = "05301"), plan)
    }

    @Test fun chosenPlanUsesTheChosenTimeWhenTheTrainIsNotSeen() {
        listOf(FollowedTrainDto("scheduled"), null).forEach { answer -> // null: 이 답을 모르는 예전 서버
            val plan = chosenPlan(answer, 100_000, chosen, previous = null, travelSec = 120, marginSec = 60)
            assertEquals(TrainPlan(720_000, 900_000, null, trainNo = "5301", basis = "timetable"), plan)
        }
    }

    @Test fun chosenPlanKeepsTheLastTimeOfATrainThatLeft() {
        val previous = TrainPlan(810_000, 870_000, "성수", trainNo = "5301", liveNo = "05301")
        assertEquals(previous, chosenPlan(FollowedTrainDto("left"), 880_000, chosen, previous, 0, 60))
    }
}
