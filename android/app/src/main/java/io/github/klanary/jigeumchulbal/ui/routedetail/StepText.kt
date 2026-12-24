package io.github.klanary.jigeumchulbal.ui.routedetail

import io.github.klanary.jigeumchulbal.data.remote.CandidateDto
import io.github.klanary.jigeumchulbal.data.remote.StepDto
import io.github.klanary.jigeumchulbal.data.remote.StepMode
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.formatDuration
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter

/**
 * 운행표로 고른 열차 줄(경로 설계 2026-11-18): "08:03 출발 → 08:17 도착 · 5101 열차 · 급행".
 * 번호로 못 묶는 노선은 구간 시간으로 어림한 시각이라 "(어림)"을 붙인다. 시각이 없으면 null.
 */
fun trainLine(step: StepDto): String? {
    val departs = step.departsAt ?: return null
    val arrives = step.arrivesAt ?: return null
    val times = "${clockTime(departs)} 출발 → ${clockTime(arrives)} 도착"
    return listOfNotNull(
        times + if (step.estimated) " (어림)" else "",
        step.trainNo?.let { "$it 열차" },
        "급행".takeIf { step.isExpress },
    ).joinToString(" · ")
}

/** 열차 고르기 줄(열차 고르기 설계 §5.3): "08:05 출발 → 08:09 도착 · 5301 · 급행". 버튼 사이라 짧게 쓴다. */
fun pickLine(train: CandidateDto): String {
    val arrives = train.arrivesAt?.let { " → ${clockTime(it)} 도착" }.orEmpty()
    val times = "${clockTime(train.departsAt)} 출발$arrives"
    return listOfNotNull(
        times + if (train.estimated) " (어림)" else "",
        train.trainNo,
        "급행".takeIf { train.isExpress },
    ).joinToString(" · ")
}

/** ISO 시각의 "HH:mm"(그 시각의 오프셋 기준). 초·소수점이 있든 없든 읽는다. */
fun clockTime(iso: String): String = OffsetDateTime.parse(iso).format(HH_MM)

private val HH_MM = DateTimeFormatter.ofPattern("HH:mm")

/** 후보 열차가 [nowMs]보다 먼저 떠났는지(이미 떠난 열차는 흐리게 보인다). */
fun isDeparted(train: CandidateDto, nowMs: Long): Boolean =
    OffsetDateTime.parse(train.departsAt).toInstant().toEpochMilli() < nowMs

/** 단계 안내의 제목. 정거장 수는 탄 역을 뺀 정차 역 수다. */
fun stepTitle(step: StepDto): String {
    val stops = step.stops.orEmpty()
    val rides = (stops.size - 1).coerceAtLeast(0)
    return when (step.mode) {
        StepMode.WALK -> "도보 ${formatDuration(step.durationSec)}"
        StepMode.SUBWAY -> {
            val line = step.lineName ?: "지하철"
            // "5호선 마포 → 공덕 · 공덕 방면 · 1정거장 · 2분"(재설계 스펙 4.5: 탈 역과 방향, 정거장 수, 단계별 시간)
            if (stops.size >= 2) {
                "$line ${stops.first()} → ${stops.last()} · ${stops[1]} 방면 · ${rides}정거장 · ${formatDuration(step.durationSec)}"
            } else {
                line
            }
        }
        StepMode.BUS -> {
            val bus = "${step.routeName ?: ""}번 버스"
            if (stops.size >= 2) "$bus · ${rides}정거장" else bus
        }
    }
}

/**
 * 환승역 열차 줄(2026-11-12 사용자 요청): "을지로3가 도착 08:15 · 환승 열차 08:18 대화행 · 그다음 08:21 구파발행".
 */
fun transferLine(step: StepDto, transfer: Transfer): String {
    fun train(t: CandidateDto) =
        listOfNotNull(clockTime(t.departsAt), t.destination?.let { "${it}행" }).joinToString(" ") +
            if (t.source == "measured") "(${Copy.BY_MEASURED})" else ""
    return listOfNotNull(
        "${step.stops?.firstOrNull().orEmpty()} 도착 ${clockTime(transfer.arrivesAt)}".trim(),
        "환승 열차 ${train(transfer.trains[0])}",
        transfer.trains.getOrNull(1)?.let { "그다음 ${train(it)}" },
    ).joinToString(" · ")
}

/** 단계 줄의 큰 글: 지하철은 "마포 → 애오개", 그 밖은 [stepTitle] 그대로(Task 7 합의). */
fun stepHead(step: StepDto): String {
    val stops = step.stops.orEmpty()
    return if (step.mode == StepMode.SUBWAY && stops.size >= 2) "${stops.first()} → ${stops.last()}" else stepTitle(step)
}

/** 단계 줄의 작은 글: 지하철은 "공덕 방면 · 2정거장 · 4분", 그 밖은 null. */
fun stepDetail(step: StepDto): String? {
    val stops = step.stops.orEmpty()
    if (step.mode != StepMode.SUBWAY || stops.size < 2) return null
    return "${stops[1]} 방면 · ${stops.size - 1}정거장 · ${formatDuration(step.durationSec)}"
}

/** 열차 고르기 줄의 큰 글: "08:20 → 08:24"(도착을 모르면 출발만). */
fun pickTimes(train: CandidateDto): String =
    clockTime(train.departsAt) + train.arrivesAt?.let { " → ${clockTime(it)}" }.orEmpty() + if (train.estimated) " (어림)" else ""

/** 열차 고르기 줄의 작은 글: "9501 · 급행 · 시간표". 없으면 빈 글. */
fun pickMeta(train: CandidateDto): String =
    listOfNotNull(train.trainNo, "급행".takeIf { train.isExpress }, sourceLabel(train.source)).joinToString(" · ")

/** 경로의 열차 시각이 어디서 왔는지(제품 원칙 2). 옛 저장본처럼 모르면 null. */
fun sourceLabel(source: String?): String? = when (source) {
    "official" -> Copy.BY_TIMETABLE
    "measured" -> Copy.BY_MEASURED
    else -> null
}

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
