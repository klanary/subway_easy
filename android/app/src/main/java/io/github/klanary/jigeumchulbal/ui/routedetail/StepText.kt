package io.github.klanary.jigeumchulbal.ui.routedetail

import io.github.klanary.jigeumchulbal.data.remote.CandidateDto
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.data.remote.StepDto
import io.github.klanary.jigeumchulbal.data.remote.StepMode
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.basisLabel
import io.github.klanary.jigeumchulbal.ui.common.formatDuration
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter

/** 경로가 끝나는 시각: "08:14 도착". 구간 시간으로 어림한 열차가 하나라도 있으면 "(어림)"을 붙인다. 시각을 모르면 null. */
fun arrivalText(route: RouteDto): String? =
    route.arriveAt?.let { Copy.arrivesAt(clockTime(it)) + if (subwaySteps(route).any { step -> step.estimated }) " ${Copy.ROUGH}" else "" }

/** ISO 시각의 "HH:mm"(그 시각의 오프셋 기준). 초·소수점이 있든 없든 읽는다. */
fun clockTime(iso: String): String = OffsetDateTime.parse(iso).format(HH_MM)

private val HH_MM = DateTimeFormatter.ofPattern("HH:mm")

/** 후보 열차가 [nowMs]보다 먼저 떠났는지(이미 떠난 열차는 흐리게 보인다). */
fun isDeparted(train: CandidateDto, nowMs: Long): Boolean =
    OffsetDateTime.parse(train.departsAt).toInstant().toEpochMilli() < nowMs

/**
 * 환승역 열차 줄(2026-11-12 사용자 요청): "을지로3가 도착 08:15 · 환승 열차 08:18 대화행 · 그다음 08:21 구파발행".
 */
fun transferLine(step: StepDto, transfer: Transfer): String {
    fun train(t: CandidateDto) =
        listOfNotNull(clockTime(t.departsAt), t.destination?.let(Copy::boundFor)).joinToString(" ") +
            if (t.source == "measured") "(${Copy.BY_MEASURED})" else ""
    return listOfNotNull(
        Copy.arrivedAt(step.stops?.firstOrNull().orEmpty(), clockTime(transfer.arrivesAt)).trim(),
        Copy.transferTrain(train(transfer.trains[0])),
        transfer.trains.getOrNull(1)?.let { Copy.andThen(train(it)) },
    ).joinToString(" · ")
}

/** 단계 줄의 큰 글: 지하철은 "마포 → 애오개", 걷기는 "도보 4분"(Task 7 합의). */
fun stepHead(step: StepDto): String {
    val stops = step.stops.orEmpty()
    return when {
        step.mode == StepMode.WALK -> "${Copy.ON_FOOT} ${formatDuration(step.durationSec)}"
        stops.size >= 2 -> "${stops.first()} → ${stops.last()}"
        else -> step.lineName ?: Copy.SUBWAY
    }
}

/** 단계 줄의 작은 글: 지하철은 "공덕 방면 · 2정거장 · 4분", 그 밖은 null. */
fun stepDetail(step: StepDto): String? {
    val stops = step.stops.orEmpty()
    if (step.mode != StepMode.SUBWAY || stops.size < 2) return null
    return listOf(Copy.towards(stops[1]), Copy.stops(stops.size - 1), formatDuration(step.durationSec)).joinToString(" · ")
}

/** 열차 고르기 줄의 큰 글: "08:20 → 08:24"(도착을 모르면 출발만). */
fun pickTimes(train: CandidateDto): String =
    clockTime(train.departsAt) + train.arrivesAt?.let { " → ${clockTime(it)}" }.orEmpty() + if (train.estimated) " ${Copy.ROUGH}" else ""

/** 열차 고르기 줄의 작은 글: "9501 열차 · 급행 · 시간표". 없으면 빈 글. */
fun pickMeta(train: CandidateDto): String =
    listOfNotNull(train.trainNo?.let(Copy::trainNumber), Copy.EXPRESS.takeIf { train.isExpress }, basisLabel(train.source)).joinToString(" · ")

/**
 * 서버 안내 문구를 보일지. 지하철 단계는 새 단계 줄("1호선 · 시청 → 종로3가")과 같은 내용("1호선 (시청 > 종로3가)")이면
 * 숨긴다(2차 다듬기 Task 4). 빈 문구도 숨긴다.
 */
fun shouldShowGuidance(step: StepDto): Boolean {
    val text = step.guidance.trim()
    if (text.isEmpty()) return false
    if (step.mode != StepMode.SUBWAY) return true
    val stops = step.stops.orEmpty()
    if (stops.size < 2) return true
    return !(text.contains(stops.first()) && text.contains(stops.last()))
}
