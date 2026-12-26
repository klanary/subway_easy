package io.github.klanary.jigeumchulbal.ui.routes

import io.github.klanary.jigeumchulbal.data.remote.continues
import java.time.OffsetDateTime
import io.github.klanary.jigeumchulbal.data.remote.StepMode
import io.github.klanary.jigeumchulbal.data.remote.StepDto
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.formatDuration
import io.github.klanary.jigeumchulbal.ui.common.formatRemaining

data class RouteCardUi(
    val id: String,
    val totalText: String,
    val transfersText: String,
    /** "5호선 마포 승차 · 다음 열차 3분". 떠나고 닿는 시각을 모르는 경로에만 보인다. */
    val boardingText: String?,
    /** 탈 호선(·버스) 순서. 도보는 빼고 이어지는 같은 호선은 한 번만(Task 6 합의). */
    val lines: List<String> = emptyList(),
    /** (이름, 분): 도보 2분, 2호선 10분, 환승 4분, 5호선 15분. 합이 [totalText]다(수동 검토 2026-11-22). */
    val parts: List<Pair<String, Int>> = emptyList(),
)

/**
 * 경로 카드에 보일 문구. 다음 열차까지 남은 시간은 서버 응답을 받은 시각([receivedAt])부터
 * 지금([now])까지 지난 시간을 빼서 줄어든다(남은 초는 응답 시점 기준이다 — 스펙 6.2).
 */
fun RouteDto.toCardUi(receivedAt: Long, now: Long): RouteCardUi {
    val steps = legs.flatMap { it.steps }
    val elapsedSec = ((now - receivedAt) / 1000).toInt()
    val rides = steps.joinSameTrain()
    val parts = breakdownParts(rides)
    // 서버가 센 횟수는 처음 고른 열차 기준이다. 경유역에서 같은 열차를 계속 타는지는 지금 고른 열차로 다시 본다.
    val changes = if (legs.size > 1) rides.count { it.mode != StepMode.WALK } - 1 else transfers
    val partsMin = parts.sumOf { it.second }
    // 서버 총 시간이 나눈 시간의 합보다 길면 그 차이는 열차를 기다리는 시간이다.
    val totalMin = maxOf(partsMin, (totalSec + 30) / 60)
    val shown = parts + listOfNotNull((Copy.WAITING to totalMin - partsMin).takeIf { it.second > 0 })
    return RouteCardUi(
        id = id,
        totalText = formatDuration(totalMin * 60),
        transfersText = if (changes <= 0) Copy.NO_TRANSFER else Copy.transfers(changes),
        boardingText = boardingLine(elapsedSec),
        lines = steps.mapNotNull { it.lineName ?: it.routeName }.fold(emptyList()) { acc, l -> if (acc.lastOrNull() == l) acc else acc + l },
        parts = shown,
    )
}

/** 처음 골라 둘 경로: 가장 먼저 도착하는 것, 같으면 앞의 것(서버는 환승이 적은 순서로 준다). 시각을 모르면 걸리는 시간으로 고른다. */
fun List<RouteDto>.fastest(): RouteDto? =
    if (all { it.arriveAt != null }) minByOrNull { OffsetDateTime.parse(it.arriveAt).toInstant() } else minByOrNull { it.totalSec }

/** 같은 열차로 이어지는 구간을 한 번 탄 것으로 합친다. 경유역에 서 있는 시간도 타는 시간이다. */
private fun List<StepDto>.joinSameTrain(): List<StepDto> = fold(emptyList()) { out, step ->
    val before = out.lastOrNull()
    if (before == null || !step.continues(before)) return@fold out + step
    val stopped = secondsBetween(before.arrivesAt, step.departsAt)?.coerceAtLeast(0) ?: 0
    out.dropLast(1) + before.copy(durationSec = before.durationSec + stopped + step.durationSec, arrivesAt = step.arrivesAt)
}

/** 단계를 (이름, 분)으로: 처음·끝 걷기는 "도보", 사이 걷기는 "환승", 이어지는 같은 이름은 합친다. */
private fun breakdownParts(steps: List<StepDto>): List<Pair<String, Int>> {
    val out = mutableListOf<Pair<String, Int>>()
    steps.forEachIndexed { i, step ->
        val label = when {
            step.mode == StepMode.WALK && (i == 0 || i == steps.lastIndex) -> Copy.ON_FOOT
            step.mode == StepMode.WALK -> Copy.TRANSFER
            else -> step.lineName ?: step.routeName ?: Copy.SUBWAY
        }
        // 지하철끼리 걷기 단계 없이 이어지면 앞 열차 도착 ~ 이 열차 출발이 환승(걷기 + 기다림)이다.
        val before = steps.getOrNull(i - 1)
        if (step.mode == StepMode.SUBWAY && before?.mode == StepMode.SUBWAY) {
            val gap = gapMinutes(before.arrivesAt, step.departsAt)
            if (gap != null && gap > 0) out += Copy.TRANSFER to gap
        }
        val min = maxOf(1, (step.durationSec + 30) / 60)
        val last = out.lastOrNull()
        if (last != null && last.first == label) out[out.lastIndex] = label to last.second + min else out += label to min
    }
    return out
}

private fun RouteDto.boardingLine(elapsedSec: Int): String? {
    val boarding = firstBoarding ?: return null
    val board = Copy.boardAt(listOfNotNull(boarding.lineName, boarding.stationId).joinToString(" "))
    val next = boarding.nextTrains?.firstOrNull()?.remainingSec?.let { Copy.nextTrainIn(formatRemaining(it - elapsedSec)) }
    return listOfNotNull(board, next).joinToString(" · ")
}

/** 두 ISO 시각 사이 분(반올림). 하나라도 없거나 읽지 못하면 null. */
private fun gapMinutes(fromIso: String?, toIso: String?): Int? = secondsBetween(fromIso, toIso)?.let { (it + 30) / 60 }

private fun secondsBetween(fromIso: String?, toIso: String?): Int? {
    if (fromIso == null || toIso == null) return null
    return runCatching { java.time.Duration.between(OffsetDateTime.parse(fromIso), OffsetDateTime.parse(toIso)).seconds.toInt() }.getOrNull()
}
