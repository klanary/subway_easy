package io.github.klanary.jigeumchulbal.ui.routedetail

import io.github.klanary.jigeumchulbal.data.remote.CandidateDto
import io.github.klanary.jigeumchulbal.data.remote.LegDto
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.data.remote.StepDto
import io.github.klanary.jigeumchulbal.data.remote.StepMode
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** 환승역 열차 줄. 서버가 보낸 후보 열차에서 고른다(2026-12-24). */
class TransferLineTest {
    private fun at(hhmm: String) = "2026-11-13T$hhmm:00+09:00"

    private fun train(no: String, departs: String, dest: String, source: String = "official") =
        CandidateDto(no, at(departs), at("08:40"), destination = dest, source = source)

    private val first = StepDto(
        mode = StepMode.SUBWAY, durationSec = 600, distanceM = 0, lineName = "2호선", trainNo = "2101",
        stops = listOf("시청", "을지로3가"), departsAt = at("08:05"), arrivesAt = at("08:15"),
    )
    private val trains = listOf(
        train("3099", "08:12", "오금"), train("3101", "08:18", "대화"), train("3103", "08:21", "구파발"), train("3105", "08:25", "대화"),
    )

    private fun second(candidates: List<CandidateDto>?, rides: String = "08:18") = StepDto(
        mode = StepMode.SUBWAY, durationSec = 330, distanceM = 0, lineName = "3호선", trainNo = "3101",
        stops = listOf("을지로3가", "종로3가", "안국"), departsAt = at(rides), arrivesAt = at("08:40"), candidates = candidates,
    )

    private fun lines(vararg legs: LegDto): List<String?> {
        val route = RouteDto("r", "SUBWAY", 0, 0, 1, legs = legs.toList())
        return subwaySteps(route).zip(route.transfers()) { step, transfer -> transfer?.let { transferLine(step, it) } }
    }

    @Test fun showsTheTrainToTakeAndTheNextOne() = assertEquals(
        listOf(null, "을지로3가 도착 08:15 · 환승 열차 08:18 대화행 · 그다음 08:21 구파발행"),
        lines(LegDto(listOf(first, second(trains)))),
    )

    @Test fun startsAtThePickedTrain() = assertEquals(
        "을지로3가 도착 08:15 · 환승 열차 08:21 구파발행 · 그다음 08:25 대화행",
        lines(LegDto(listOf(first, second(trains, rides = "08:21"))))[1],
    )

    @Test fun pickedTrainThatLeavesTooEarlyIsNotShown() = assertEquals(
        "을지로3가 도착 08:15 · 환승 열차 08:18 대화행 · 그다음 08:21 구파발행",
        lines(LegDto(listOf(first, second(trains, rides = "08:12"))))[1],
    )

    @Test fun lastTrainHasNoNextOne() = assertEquals(
        "을지로3가 도착 08:15 · 환승 열차 08:18 대화행",
        lines(LegDto(listOf(first, second(trains.take(2)))))[1],
    )

    @Test fun measuredTrainsAreMarked() = assertEquals(
        "을지로3가 도착 08:15 · 환승 열차 08:18 대화행(운행 기록)",
        lines(LegDto(listOf(first, second(listOf(train("3101", "08:18", "대화", "measured"))))))[1],
    )

    @Test fun transferAtTheViaStationIsShown() = assertEquals(
        "을지로3가 도착 08:15 · 환승 열차 08:18 대화행 · 그다음 08:21 구파발행",
        lines(LegDto(listOf(first)), LegDto(listOf(second(trains))))[1],
    )

    @Test fun stayingOnTheSameTrainIsNotATransfer() =
        assertNull(lines(LegDto(listOf(first)), LegDto(listOf(second(trains).copy(lineName = "2호선", trainNo = "2101"))))[1])

    @Test fun noCandidatesNoLine() { // 저장한 루틴의 경로와 옛 서버
        assertNull(lines(LegDto(listOf(first, second(null))))[1])
        assertNull(lines(LegDto(listOf(first.copy(arrivesAt = null), second(trains))))[1])
    }
}
