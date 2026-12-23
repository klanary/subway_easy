package io.github.klanary.jigeumchulbal.session

import io.github.klanary.jigeumchulbal.data.remote.ArrivalGroupDto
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
    )
}

/**
 * 고른 열차의 출발 타이밍(열차 고르기 설계 §5.4). 실시간에 번호([bareTrainNo])가 같은 열차가 있으면 그 남은 시간으로,
 * 없으면(아직 실시간 범위 밖, 실측 노선) 고른 출발 시각으로 정한다.
 */
fun chosenPlan(trains: List<TrainDto>, receivedAt: Long, chosen: ChosenTrain, travelSec: Int, marginSec: Int): TrainPlan {
    val key = bareTrainNo(chosen.trainNo)
    val live = trains.firstOrNull { key != null && bareTrainNo(it.trainNo) == key && it.remainingSec != null }
    val arrival = live?.let { receivedAt + it.remainingSec!! * SECOND_MS } ?: chosen.departsAt
    return TrainPlan(
        alertAt = arrival - (travelSec + marginSec) * SECOND_MS,
        trainArrivalAt = arrival,
        destination = live?.destination,
        trainNo = chosen.trainNo,
    )
}

/**
 * 견줄 때 쓰는 열차 번호: 글자와 앞의 0을 뗀다("E9730" = "9730", "K142" = "0142"). 숫자가 없으면 null.
 * 운행표 번호에만 글자가 붙는 노선이 있다(1·3·4·9호선). 한 노선 안에서 숫자가 겹치는 열차는 없다(2026-12-22 운행표).
 */
private fun bareTrainNo(no: String?): String? = no?.filter(Char::isDigit)?.trimStart('0')?.ifEmpty { null }

/** 고른 시각(맞추던 도착 시각)에서 이만큼 안에 오는 열차만 그 열차로 본다. 2호선 본선은 평일 엿새 기록의 82~91%가 4분 안이다. */
private const val NEAR_MS = 4 * MINUTE_MS

/**
 * 번호 대신 시각으로 따라갈 열차인지: 2호선 본선(시간표 번호가 2로 시작).
 * 실시간 번호가 낮부터 시간표와 10분 넘게 어긋나고 첫 자리도 자주 바뀐다(2026-12-22). 지선(1·5로 시작)은 번호가 맞는다.
 */
fun ChosenTrain.isFollowedByTime(line: String): Boolean = line == "2호선" && trainNo?.startsWith("2") == true

/**
 * 고른 시각에 가장 가까운 실시간 열차의 출발 타이밍. 가까운 열차가 없으면 따라가던 열차, 그것도 없으면 고른 출발 시각으로 정한다.
 * [previous]의 열차가 떠났으면 그 계획을 그대로 돌려준다. 다음 열차로 슬쩍 넘어가지 않고 놓친 것으로 판단하게 한다.
 */
fun nearestPlan(
    trains: List<TrainDto>,
    receivedAt: Long,
    chosen: ChosenTrain,
    previous: TrainPlan?,
    travelSec: Int,
    marginSec: Int,
): TrainPlan {
    val live = trains.withRemaining().map { (dto, sec) -> dto to receivedAt + sec * SECOND_MS }
    // 첫 자리는 운행 중에도 바뀌므로 뒤 세 자리로 알아본다.
    val following = previous?.liveNo?.takeLast(3)
    val followed = live.firstOrNull { (dto, _) -> following != null && dto.trainNo?.takeLast(3) == following }
    // 도착 직전에 목록에서 빠지기도 해서 1분 전부터는 온 것으로 본다.
    if (previous != null && following != null && followed == null && receivedAt >= previous.trainArrivalAt - MINUTE_MS) return previous

    // 실시간에는 두 대쯤만 나온다. 마지막 열차가 고른 시각보다 1분 넘게 이르면 더 가까운 열차가 아직 안 보이는 것일 수 있다.
    val seenEnough = live.any { (_, at) -> at >= chosen.departsAt - MINUTE_MS }
    val nearest = live.minByOrNull { (_, at) -> abs(at - chosen.departsAt) }
        ?.takeIf { (_, at) -> seenEnough && abs(at - chosen.departsAt) <= NEAR_MS }
    val train = nearest ?: followed
    val arrival = train?.second ?: chosen.departsAt
    return TrainPlan(
        alertAt = arrival - (travelSec + marginSec) * SECOND_MS,
        trainArrivalAt = arrival,
        destination = train?.first?.destination,
        trainNo = chosen.trainNo,
        liveNo = train?.first?.trainNo,
    )
}

/** 도착 N분 전(역 상세에서 시작): 남은 시간을 아는 첫 열차가 [leadSec] 전이 되는 시각. 이미 지났으면 지금. */
fun minutesBeforePlan(trains: List<TrainDto>, receivedAt: Long, leadSec: Int, now: Long): TrainPlan? {
    val (dto, sec) = trains.withRemaining().firstOrNull() ?: return null
    return TrainPlan(
        alertAt = maxOf(now, receivedAt + (sec - leadSec) * SECOND_MS),
        trainArrivalAt = receivedAt + sec * SECOND_MS,
        destination = dto.destination,
        trainNo = dto.trainNo,
    )
}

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

    var elapsedMs = 0L
    val points = mutableListOf<AlightPoint>()
    // 운행표 경로(2026-11-18)는 구간마다 실제 열차 시각이 있다. 첫 열차 출발부터 그 구간 도착까지로 재야
    // 환승역에서 기다리는 시간이 들어간다(최종 리뷰 #4). 시각이 없는 옛 경로는 단계 소요를 더한다.
    val firstDepart = steps[start].step.departsAt?.let(::epochMs)
    steps.drop(start).forEach { indexed ->
        val step = indexed.step
        elapsedMs += step.durationSec * SECOND_MS
        if (!step.isTransit()) return@forEach
        val arrives = step.arrivesAt?.let(::epochMs)
        val alightAt = if (firstDepart != null && arrives != null) boardedAt + (arrives - firstDepart) else boardedAt + elapsedMs
        val kind = when {
            indexed === lastTransit -> PointKind.FINAL
            indexed === viaStep -> PointKind.VIA
            else -> PointKind.TRANSFER
        }
        val next = transit.getOrNull(transit.indexOf(indexed) + 1)?.step
        val subway = step.mode == StepMode.SUBWAY
        points += AlightPoint(
            name = step.stops?.lastOrNull() ?: step.lineName ?: step.routeName.orEmpty(),
            isBus = step.mode == StepMode.BUS,
            kind = kind,
            alightAt = alightAt,
            alertAt = maxOf(boardedAt, alightAt - leadSec * SECOND_MS),
            stopsToGo = ((step.stops?.size ?: 1) - 1).coerceAtLeast(0),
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

private fun epochMs(iso: String): Long? =
    runCatching { java.time.OffsetDateTime.parse(iso).toInstant().toEpochMilli() }.getOrNull()

private fun StepDto.isTransit() = mode == StepMode.SUBWAY || mode == StepMode.BUS

/** 하차 알림을 걸 대중교통 단계가 있는지. 도보만인 경로는 알릴 지점이 없다. */
fun RouteDto.hasTransit(): Boolean = legs.any { leg -> leg.steps.any { it.isTransit() } }

/** 진행 중 알림과 세션 화면이 보일 지점: 다음 지점, 다 지났으면 마지막 지점. */
fun SessionState.Riding.currentPoint(): AlightPoint? = points.getOrNull(nextIndex) ?: points.lastOrNull()

/** 남은 시간을 분으로 올린다(1초만 남아도 1분). */
fun ceilMinutes(ms: Long): Long = (ms + MINUTE_MS - 1) / MINUTE_MS

private fun StepDto.isStartOf(from: StartFrom) = when (from) {
    StartFrom.FIRST_SUBWAY -> mode == StepMode.SUBWAY
    StartFrom.FIRST_TRANSIT -> isTransit()
}

/** 알림 문구의 지점 이름: 버스는 "OO 정류장", 지하철은 "역"을 한 번만 붙인다("서울역역" 방지). */
fun stopLabel(point: AlightPoint): String = when {
    point.isBus -> "${point.name} 정류장"
    point.name.endsWith("역") -> point.name
    else -> "${point.name}역"
}

/** 실시간 도착 그룹 중 기다리는 호선(과 방향)의 첫 그룹. 방면은 서버가 이미 걸러서 돌려준다. */
fun pickGroup(groups: List<ArrivalGroupDto>, target: WaitTarget): ArrivalGroupDto? =
    groups.firstOrNull { it.line == target.line && (target.direction == null || it.direction == target.direction) }

/** 경로 좌표와 후보 열차 목록을 뺀 사본. 세션·루틴 저장 크기를 줄인다(알림 계산에는 둘 다 필요 없다). */
fun RouteDto.withoutPaths(): RouteDto =
    copy(legs = legs.map { leg -> leg.copy(steps = leg.steps.map { it.copy(path = emptyList(), candidates = null) }) })
