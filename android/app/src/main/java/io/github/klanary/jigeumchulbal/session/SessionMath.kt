package io.github.klanary.jigeumchulbal.session

import io.github.klanary.jigeumchulbal.data.remote.continues
import io.github.klanary.jigeumchulbal.data.remote.ArrivalGroupDto
import io.github.klanary.jigeumchulbal.data.remote.FollowedTrainDto
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.data.remote.StepDto
import io.github.klanary.jigeumchulbal.data.remote.StepMode
import io.github.klanary.jigeumchulbal.data.remote.TrainDto
import io.github.klanary.jigeumchulbal.session.CommuteSession.Companion.MINUTE_MS
import kotlin.math.abs

// 통학 세션의 계산 함수(스펙 8.2, 8.3). 안드로이드에 의존하지 않고 시각을 인자로 받아 단위 테스트한다.

private const val SECOND_MS = 1_000L

/**
 * 출발 타이밍(⑦): 역까지 걸어가는 시간([travelSec])과 여유([marginSec])를 더해도 탈 수 있는 첫 열차.
 * 그 열차에 맞추려면 "지금 출발해야 하는 시각"에 알린다. 탈 수 있는 열차가 없으면 null.
 *
 * [previous]는 아직 알리지 않은 지난 계획이다. 그 열차의 예측이 당겨져 여유가 모자라도 지금 나서면 탈 수 있으면
 * 다음 열차로 넘어가지 않고 그 열차로 정한다. 이때 알릴 시각은 이미 지난 때다.
 */
fun departurePlan(
    trains: List<TrainDto>,
    receivedAt: Long,
    travelSec: Int,
    marginSec: Int,
    previous: TrainPlan? = null,
): TrainPlan? {
    val coming = trains.withRemaining()
    val movedUp = previous?.let { coming.sameTrain(it, receivedAt) }
        ?.takeIf { (_, sec) -> sec >= travelSec && sec < travelSec + marginSec }
    val (dto, sec) = movedUp ?: coming.firstOrNull { (_, sec) -> sec >= travelSec + marginSec } ?: return null
    return TrainPlan(
        alertAt = receivedAt + (sec - travelSec - marginSec) * SECOND_MS,
        trainArrivalAt = receivedAt + sec * SECOND_MS,
        destination = dto.destination,
        trainNo = dto.trainNo,
        basis = dto.basis,
    )
}

/**
 * 고른 열차의 출발 타이밍(열차 고르기 설계 §5.4). 어느 실시간 열차가 그 열차인지는 서버가 찾아 [answer]로 준다.
 * 아직 안 보이면(실시간 범위 밖, 실측 노선, 예전 서버) 고른 출발 시각으로 정한다.
 * 따라가던 열차가 떠났거나 목록에서 빠졌으면 [previous]를 그대로 돌려준다. 다음 열차로 슬쩍 넘어가지 않고,
 * 늦게 오는 열차를 처음 고른 시각으로 되돌려 놓쳤다고 하지도 않는다.
 */
fun chosenPlan(
    answer: FollowedTrainDto?,
    receivedAt: Long,
    chosen: ChosenTrain,
    previous: TrainPlan?,
    travelSec: Int,
    marginSec: Int,
): TrainPlan {
    val live = answer?.remainingSec?.let { receivedAt + it * SECOND_MS }
    if (live == null && previous?.liveNo != null) return previous
    val arrival = live ?: chosen.departsAt
    return TrainPlan(
        alertAt = arrival - (travelSec + marginSec) * SECOND_MS,
        trainArrivalAt = arrival,
        destination = answer?.destination,
        trainNo = chosen.trainNo,
        liveNo = answer?.liveNo,
        basis = if (live != null) "realtime" else chosen.basis,
    )
}

/**
 * 이미 알린 열차([plan])가 지금 언제 오는지. 번호가 같은 열차만 그 열차로 본다(시각으로 찾으면 다음 열차를 따라간다).
 * 목록에 없으면 null.
 */
fun followPlan(trains: List<TrainDto>, receivedAt: Long, plan: TrainPlan): TrainPlan? {
    val key = bareTrainNo(plan.trainNo) ?: return null
    val (dto, sec) = trains.withRemaining().firstOrNull { (dto, _) -> bareTrainNo(dto.trainNo) == key } ?: return null
    return plan.copy(trainArrivalAt = receivedAt + sec * SECOND_MS, basis = dto.basis)
}

/** 도착 N분 전(역 상세에서 시작): 남은 시간을 아는 첫 열차가 [leadSec] 전이 되는 시각. 이미 지났으면 지금. */
fun minutesBeforePlan(trains: List<TrainDto>, receivedAt: Long, leadSec: Int, now: Long): TrainPlan? {
    val (dto, sec) = trains.withRemaining().firstOrNull() ?: return null
    return TrainPlan(
        alertAt = maxOf(now, receivedAt + (sec - leadSec) * SECOND_MS),
        trainArrivalAt = receivedAt + sec * SECOND_MS,
        destination = dto.destination,
        trainNo = dto.trainNo,
        basis = dto.basis,
    )
}

/** 견줄 때 쓰는 열차 번호: 글자와 앞의 0을 뗀다("E9730" = "9730", "K142" = "0142"). 숫자가 없으면 null. */
private fun bareTrainNo(no: String?): String? = no?.filter(Char::isDigit)?.trimStart('0')?.ifEmpty { null }

/** 맞추던 도착 시각에서 이만큼 안에 오는 열차만 그 열차로 본다. */
private const val NEAR_MS = 4 * MINUTE_MS

/**
 * [plan]의 열차를 새 목록에서 찾는다. 번호가 같으면 그 열차, 없으면 도착 시각이 가장 가까운 열차다.
 * 시간표로 정한 열차가 실시간에 나타나면 번호가 다를 수 있다(2호선).
 */
private fun List<Pair<TrainDto, Int>>.sameTrain(plan: TrainPlan, receivedAt: Long): Pair<TrainDto, Int>? {
    fun shift(sec: Int) = abs(receivedAt + sec * SECOND_MS - plan.trainArrivalAt)
    val near = filter { (_, sec) -> shift(sec) <= NEAR_MS }
    val key = bareTrainNo(plan.trainNo)
    return near.firstOrNull { (dto, _) -> key != null && bareTrainNo(dto.trainNo) == key } ?: near.minByOrNull { (_, sec) -> shift(sec) }
}

private fun List<TrainDto>.withRemaining(): List<Pair<TrainDto, Int>> =
    mapNotNull { train -> train.remainingSec?.let { train to it } }.sortedBy { it.second }

/**
 * 하차·환승 지점(⑤). 탑승 시각부터 단계 소요 시간을 차례로 더해(사이의 도보 포함) 대중교통 단계마다 내릴 시각을 구한다.
 * 같은 열차로 지나가는 경유역은 내리지 않으므로 지점이 아니다.
 * 알림은 내리기 [leadSec] 전이지만, 소요 시간이 그보다 짧은 구간(한 정거장 등)은 탑승 즉시 알린다.
 */
fun alightPoints(route: RouteDto, boardedAt: Long, from: StartFrom, leadSec: Int): List<AlightPoint> {
    data class Indexed(val step: StepDto, val leg: Int)

    val steps = route.legs.flatMapIndexed { leg, l -> l.steps.map { Indexed(it, leg) } }
    val start = steps.indexOfFirst { it.step.isStartOf(from) }
    if (start < 0) return emptyList()

    val transit = steps.drop(start).filter { it.step.isTransit() }
    val lastTransit = transit.lastOrNull()
    // 경유지가 있으면(구간 2개) 첫 구간의 마지막 대중교통 하차가 경유지 하차다.
    val viaStep = if (route.legs.size == 2 && steps.any { it.leg == 1 && it.step.isTransit() }) {
        transit.lastOrNull { it.leg == 0 }
    } else {
        null
    }

    var passedStops = 0 // 지점으로 치지 않고 지나온 정거장. 그 열차에서 내릴 지점에 더한다.
    val points = mutableListOf<AlightPoint>()
    val late = steps[start].step.departsAt?.let(::epochMs)?.let { boardedAt - it } // 계획한 첫 열차보다 얼마나 늦게 탔는지
    var alightAt = boardedAt
    steps.drop(start).forEach { indexed ->
        val step = indexed.step
        alightAt = step.endsAt(alightAt, late)
        if (!step.isTransit()) return@forEach
        val next = transit.getOrNull(transit.indexOf(indexed) + 1)?.step
        val stops = passedStops + ((step.stops?.size ?: 1) - 1).coerceAtLeast(0)
        if (next?.continues(step) == true) {
            passedStops = stops
            return@forEach
        }
        passedStops = 0
        val kind = when {
            indexed === lastTransit -> PointKind.FINAL
            indexed === viaStep -> PointKind.VIA
            else -> PointKind.TRANSFER
        }
        val subway = step.mode == StepMode.SUBWAY
        points += AlightPoint(
            name = step.stops?.lastOrNull() ?: step.lineName ?: step.routeName.orEmpty(),
            isBus = step.mode == StepMode.BUS,
            kind = kind,
            alightAt = alightAt,
            alertAt = maxOf(boardedAt, alightAt - leadSec * SECOND_MS),
            stopsToGo = stops,
            nextLine = if (kind == PointKind.TRANSFER) next?.let { it.lineName ?: it.routeName } else null,
            // 탄 열차를 따라가는 데 쓰는 값(위치 결합 스펙 7.2). 버스 단계는 따라가지 않는다.
            line = if (subway) step.lineName else null,
            boardStationId = if (subway) step.boardStationId else null,
            alightStationId = if (subway) step.alightStationId else null,
            nextStop = if (subway) step.stops?.getOrNull(1) else null,
        )
    }
    return points
}

/** 계획한 첫 열차보다 이보다 일찍 탔으면 그 계획의 열차가 아니다(다른 날 타는 루틴). */
private const val SAME_PLAN_MS = 30 * MINUTE_MS

/**
 * [at]에 이 단계를 시작하면 끝나는 시각. 운행표 경로(2026-11-18)는 구간마다 계획한 열차 시각이 있어, 갈아탈 열차를 기다리는
 * 시간까지 들어간다. 늦게 탔으면([late]) 갈아탈 열차까지 남은 만큼만 기다리고, 조금 일찍 탔으면 갈아탈 열차도 그만큼 이르다고 본다.
 * 다른 날의 계획이면 기다리지 않는다고 본다. 모를 때는 늦게 알리기보다 일찍 알린다(제품 원칙 3).
 */
private fun StepDto.endsAt(at: Long, late: Long?): Long {
    val departs = departsAt?.let(::epochMs)
    val arrives = arrivesAt?.let(::epochMs)
    if (departs == null || arrives == null || late == null) return at + durationSec * SECOND_MS
    val train = if (late < -SAME_PLAN_MS) at else departs + minOf(late, 0)
    return maxOf(at, train) + (arrives - departs)
}

private fun epochMs(iso: String): Long? =
    runCatching { java.time.OffsetDateTime.parse(iso).toInstant().toEpochMilli() }.getOrNull()

private fun StepDto.isTransit() = mode == StepMode.SUBWAY || mode == StepMode.BUS

/** 하차 알림을 걸 대중교통 단계가 있는지. 도보만인 경로는 알릴 지점이 없다. */
fun RouteDto.hasTransit(): Boolean = legs.any { leg -> leg.steps.any { it.isTransit() } }

/** 진행 중 알림과 통학 알림 시트가 보일 지점: 다음 지점, 다 지났으면 마지막 지점. */
fun SessionState.Riding.currentPoint(): AlightPoint? = points.getOrNull(nextIndex) ?: points.lastOrNull()

/**
 * 화면에 보일 지점의 자리: 아직 도착하지 않은 첫 지점, 다 지났으면 마지막 지점.
 * [SessionState.Riding.nextIndex]는 미리 알릴 때 넘어가므로, 그것을 쓰면 내리기 직전에 다음 역이 보인다.
 */
fun SessionState.Riding.indexAt(now: Long): Int = points.indexOfFirst { it.alightAt > now }.takeIf { it >= 0 } ?: points.lastIndex

/** [at]까지 남은 초(내림). 지났으면 음수다. */
fun secondsUntil(at: Long, now: Long): Int = (at - now).floorDiv(SECOND_MS).toInt()

private fun StepDto.isStartOf(from: StartFrom) = when (from) {
    StartFrom.FIRST_SUBWAY -> mode == StepMode.SUBWAY
    StartFrom.FIRST_TRANSIT -> isTransit()
}

/** 실시간 도착 그룹 중 기다리는 호선(과 방향)의 첫 그룹. 방면은 서버가 이미 걸러서 돌려준다. */
fun pickGroup(groups: List<ArrivalGroupDto>, target: WaitTarget): ArrivalGroupDto? =
    groups.firstOrNull { it.line == target.line && (target.direction == null || it.direction == target.direction) }

/** 경로 좌표와 후보 열차 목록을 뺀 사본. 세션·루틴 저장 크기를 줄인다(알림 계산에는 둘 다 필요 없다). */
fun RouteDto.withoutPaths(): RouteDto =
    copy(legs = legs.map { leg -> leg.copy(steps = leg.steps.map { it.copy(path = emptyList(), candidates = null) }) })
