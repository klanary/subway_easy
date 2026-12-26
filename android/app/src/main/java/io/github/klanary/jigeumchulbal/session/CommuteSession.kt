package io.github.klanary.jigeumchulbal.session

import io.github.klanary.jigeumchulbal.data.local.AppSettings
import io.github.klanary.jigeumchulbal.data.remote.FollowedTrainDto
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.data.remote.TrainDto
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** 조회가 이만큼 연달아 실패하면 연결이 끊긴 것으로 본다(스펙 8.2). */
const val DISCONNECTED_AFTER_FAILURES = 3

/** 세션 상태(스펙 8.1). 바뀔 때마다 DataStore에 JSON으로 저장해 앱 재시작·재부팅 뒤 복원한다(8.7). */
@Serializable
sealed interface SessionState {
    @Serializable
    @SerialName("idle")
    data object Idle : SessionState

    /** 승차 전 알림(⑦): 30초마다 실시간 도착을 받아 알림 시각을 다시 계산한다. */
    @Serializable
    @SerialName("waiting")
    data class Waiting(
        val target: WaitTarget,
        val mode: WaitMode,
        val route: RouteDto?,
        val travelSec: Int,
        val marginSec: Int,
        val leadSec: Int,
        val alightLeadSec: Int,
        val startedAt: Long,
        val deadlineAt: Long,
        val plan: TrainPlan? = null,
        /** 출발 알림 뒤 이 시각(그 열차 도착 + 60초)까지는 예약을 바꾸지 않는다. */
        val lockedUntil: Long? = null,
        val failures: Int = 0,
        val updatedAt: Long? = null,
        /**
         * [탑승했어요] 뒤 환승·하차 진동 알림을 이어 갈지(재설계 스펙 D2, 5.4). 사용자가 켰을 때만 true다.
         * 이 칸이 없던 예전 저장분은 false로 읽는다.
         */
        val alightAlerts: Boolean = false,
        /** 경로 시트에서 고른 첫 열차. 있으면 그 열차에만 맞추고, 놓치면 알린 뒤 끝낸다. 예전 저장분은 null. */
        val chosen: ChosenTrain? = null,
        /** 출발(도착 N분 전) 알림을 한 번이라도 울렸는지. 못 울리고 끝나면 그렇다고 알린다. 예전 저장분은 false. */
        val alerted: Boolean = false,
        /** 이때까지는 서버에 묻지 않고 알람만 걸어 둔다. 한참 뒤에 떠나는 열차를 골랐을 때만 있다. */
        val watchFrom: Long? = null,
        /** 이 알림을 켠 루틴. 그 루틴을 끄거나 지우면 함께 끝난다. 사용자가 직접 켰으면 null. */
        val routineId: Long? = null,
    ) : SessionState {
        /** 열차 정보를 받지 못하고 있는지: 첫 응답도 없거나 잇달아 실패했다(스펙 8.2). */
        val disconnected: Boolean get() = updatedAt == null || failures >= DISCONNECTED_AFTER_FAILURES

        /**
         * 기다림을 끝낼 때. [deadlineAt]이지만, 곧 알릴 열차를 정해 두었거나 방금 알린 열차를 기다리는 중이면 그 열차가
         * 지나갈 때까지 늘린다. 막차 뒤에 다음 날 첫차까지 켜 두지는 않는다.
         */
        val endsAt: Long
            get() {
                val planned = plan?.takeIf { it.alertAt <= deadlineAt + CommuteSession.WATCH_MS }
                return maxOf(deadlineAt, lockedUntil ?: planned?.let { it.trainArrivalAt + CommuteSession.MISS_GRACE_MS } ?: 0L)
            }

        /** 대기를 시작하거나 이어 갈 때 할 일. 아는 알람은 조회 결과를 기다리지 않고 먼저 건다. */
        internal fun startEffects(now: Long): List<SessionEffect> = buildList {
            add(watchFrom?.let { SessionEffect.Schedule(AlarmId.Watch, it) } ?: SessionEffect.StartSessionService)
            // 알릴 때가 이미 지났으면 다음 조회가 정한다. 늦게 오는 열차일 수 있다.
            if (plan != null && lockedUntil == null && plan.alertAt > now) add(SessionEffect.Schedule(AlarmId.PreBoarding, plan.alertAt))
            add(SessionEffect.Schedule(AlarmId.SessionEnd, endsAt))
            add(SessionEffect.UpdateOngoing)
        }
    }

    /**
     * 하차 알림(⑤): 하차·환승 지점마다 알람을 걸어 두고, 울릴 때마다 다음 지점으로 넘어간다.
     * 탑승 단계에는 세션 서비스를 쓰지 않는다(재설계 스펙 5.5). 예전 저장분의 추적 칸(tracking)은 읽을 때 무시한다.
     */
    @Serializable
    @SerialName("riding")
    data class Riding(
        val points: List<AlightPoint>,
        val nextIndex: Int = 0,
        val endAt: Long? = null,
        val alightLeadSec: Int = 120,
    ) : SessionState
}

@Serializable
sealed interface AlarmId {
    @Serializable
    @SerialName("pre_boarding")
    data object PreBoarding : AlarmId

    /** 한참 뒤에 떠나는 열차를 기다릴 때, 실시간 조회를 시작할 때. */
    @Serializable
    @SerialName("watch")
    data object Watch : AlarmId

    @Serializable
    @SerialName("alight")
    data class Alight(val index: Int) : AlarmId

    /** 세션이 끝날 때. 대기 단계에서는 조회가 멈췄어도(앱이 꺼졌거나 서비스를 못 켰다) 말없이 남지 않게 한다. */
    @Serializable
    @SerialName("session_end")
    data object SessionEnd : AlarmId
}

sealed interface SessionEvent {
    data class StartWaiting(
        val target: WaitTarget,
        val mode: WaitMode,
        val route: RouteDto?,
        val travelSec: Int,
        val settings: AppSettings,
        /** [탑승했어요] 뒤 환승·하차 진동 알림을 이어 갈지. 사용자가 켰을 때만 true. */
        val alightAlerts: Boolean = false,
        /** 경로 시트에서 고른 첫 열차(열차 고르기 설계 §5.4). */
        val chosen: ChosenTrain? = null,
        val routineId: Long? = null,
    ) : SessionEvent

    /** [followed]: 고른 열차를 물었을 때 서버의 답. */
    data class ArrivalsUpdated(
        val trains: List<TrainDto>,
        val receivedAt: Long,
        val followed: FollowedTrainDto? = null,
    ) : SessionEvent

    data object ArrivalsFailed : SessionEvent

    data object Boarded : SessionEvent

    data class StartRiding(val route: RouteDto, val settings: AppSettings) : SessionEvent

    data class AlarmFired(val id: AlarmId) : SessionEvent

    data object Cancel : SessionEvent

    data object Timeout : SessionEvent
}

sealed interface AlertContent {
    /** "지금 출발하세요: N분 뒤 OO행 열차". [basis]는 그 시각의 근거([TrainPlan.basis]). */
    data class LeaveNow(val minutes: Int, val destination: String?, val basis: String = "realtime") : AlertContent

    /** "N분 뒤 OO행 열차가 도착해요" */
    data class TrainSoon(val minutes: Int, val destination: String?, val basis: String = "realtime") : AlertContent

    /** "열차 정보를 받지 못하고 있어요": 아는 열차가 없는데 조회도 잇달아 실패했다. 기다리는 시간이 다 가기 전에 말한다. */
    data object NoConnection : AlertContent

    /** "다음 열차 기준으로 다시 안내할게요" */
    data object Replanned : AlertContent

    /** "곧 OO역이에요. 내릴 준비를 하세요" */
    data class AlightSoon(val point: AlightPoint) : AlertContent

    /** "대기 알림이 중단됐어요"(재부팅 등) */
    data object WaitingInterrupted : AlertContent

    /** "진행 중인 통학 알림이 있어 루틴을 건너뛰었어요"(재설계 스펙 5.4) */
    data class RoutineSkipped(val name: String) : AlertContent

    /** "루틴을 시작하지 못했어요": 저장된 경로를 읽지 못했다. 루틴을 다시 만들어야 한다. */
    data object RoutineFailed : AlertContent

    /** 백그라운드에서 세션 서비스를 켜지 못했다: 눌러서 앱을 열면 이어 간다(재설계 스펙 13). */
    data object TapToStart : AlertContent

    /** "고른 열차를 놓쳤어요"(열차 고르기 설계 §5.4): 다음 열차로 넘어가지 않고 세션을 끝낸다. */
    data object ChosenMissed : AlertContent

    /** 기다리는 시간이 끝날 때까지 한 번도 알리지 못했다. [noData]: 열차 정보를 받지 못해서인지. */
    data class NotAlerted(val noData: Boolean) : AlertContent
}

enum class EndReason { CANCELLED, TIMEOUT, ARRIVED, BOARDED_AT_STATION, INTERRUPTED, MISSED_CHOSEN }

/** 상태 머신이 돌려주는 "할 일". SessionController가 안드로이드 구성 요소로 실행한다. */
sealed interface SessionEffect {
    data class Schedule(val id: AlarmId, val at: Long) : SessionEffect

    data class CancelAlarm(val id: AlarmId) : SessionEffect

    data object CancelAllAlarms : SessionEffect

    data class Alert(val content: AlertContent) : SessionEffect

    /** 이미 띄운 출발·하차 알림을 지운다. */
    data object ClearAlerts : SessionEffect

    data object UpdateOngoing : SessionEffect

    data object ClearOngoing : SessionEffect

    data object StartSessionService : SessionEffect

    data object StopSessionService : SessionEffect

    data class Finished(val reason: EndReason) : SessionEffect
}

/**
 * 통학 세션 상태 머신(스펙 8.1~8.3). 안드로이드 API를 쓰지 않고 현재 시각을 주입받는다.
 * 이벤트를 받아 상태를 바꾸고 할 일(효과) 목록을 돌려준다. 정의되지 않은 조합은 무시한다.
 */
class CommuteSession(
    private val clock: () -> Long,
    initial: SessionState = SessionState.Idle,
) {
    var state: SessionState = initial
        private set

    fun handle(event: SessionEvent): List<SessionEffect> = when (val current = state) {
        SessionState.Idle -> onIdle(event)
        is SessionState.Waiting -> onWaiting(current, event)
        is SessionState.Riding -> onRiding(current, event)
    }

    private fun onIdle(event: SessionEvent): List<SessionEffect> = when (event) {
        is SessionEvent.StartWaiting -> {
            val now = clock()
            // 이미 떠난 고른 열차(오래된 검색 결과로 시작)는 고르지 않은 것으로 본다: 예전처럼 다음 열차로 안내(최종 리뷰 #2).
            val chosen = event.chosen?.takeIf { it.departsAt + MISS_GRACE_MS >= now }
            // 최대 대기보다 늦은 열차를 골랐으면 그 열차를 놓쳤다고 판단할 때까지 기다린다(최종 리뷰 #1).
            val deadline = maxOf(
                now + event.settings.maxWaitMin * MINUTE_MS,
                chosen?.let { it.departsAt + 2 * MISS_GRACE_MS } ?: 0L,
            )
            val waiting = SessionState.Waiting(
                target = event.target,
                mode = event.mode,
                route = event.route,
                travelSec = event.travelSec,
                marginSec = event.settings.departMarginSec,
                leadSec = event.settings.stationLeadSec,
                alightLeadSec = event.settings.alightLeadSec,
                startedAt = now,
                deadlineAt = deadline,
                alightAlerts = event.alightAlerts,
                chosen = chosen,
                routineId = event.routineId,
            )
            // 고른 열차는 떠나는 시각을 이미 안다.
            val plan = chosen?.takeIf { event.mode == WaitMode.DEPARTURE_TIMING }
                ?.let { chosenPlan(null, now, it, previous = null, event.travelSec, event.settings.departMarginSec) }
            val started = waiting.copy(plan = plan, watchFrom = plan?.let { it.alertAt - WATCH_MS }?.takeIf { it > now })
            state = started
            started.startEffects(now)
        }
        is SessionEvent.StartRiding -> {
            val lead = event.settings.alightLeadSec
            val points = alightPoints(event.route, clock(), StartFrom.FIRST_TRANSIT, lead)
            startRiding(points, lead, before = emptyList())
        }
        else -> emptyList()
    }

    private fun onWaiting(current: SessionState.Waiting, event: SessionEvent): List<SessionEffect> {
        val now = clock()
        return when (event) {
            is SessionEvent.ArrivalsUpdated -> onArrivals(current, event, now)
            SessionEvent.ArrivalsFailed -> onFailure(current.copy(failures = current.failures + 1), now)
            is SessionEvent.AlarmFired -> when (event.id) {
                AlarmId.PreBoarding ->
                    if (current.plan == null || current.lockedUntil != null) emptyList() else alertBoarding(current, current.plan, now)
                AlarmId.Watch -> {
                    state = current.copy(watchFrom = null)
                    listOf(SessionEffect.StartSessionService, SessionEffect.UpdateOngoing)
                }
                AlarmId.SessionEnd ->
                    if (now < current.endsAt) listOf(SessionEffect.Schedule(AlarmId.SessionEnd, current.endsAt)) else timeOut(current)
                is AlarmId.Alight -> emptyList()
            }
            // 탔거나 알림을 끈 사람에게 "지금 출발하세요"가 남지 않게 한다.
            SessionEvent.Boarded -> listOf(SessionEffect.ClearAlerts) + board(current, now)
            SessionEvent.Timeout -> timeOut(current)
            SessionEvent.Cancel -> listOf(SessionEffect.ClearAlerts) + end(EndReason.CANCELLED, stopService = true)
            else -> emptyList()
        }
    }

    private fun timeOut(current: SessionState.Waiting): List<SessionEffect> {
        val missed = if (current.alerted) emptyList() else listOf(SessionEffect.Alert(AlertContent.NotAlerted(current.disconnected)))
        return missed + end(EndReason.TIMEOUT, stopService = true)
    }

    private fun onFailure(current: SessionState.Waiting, now: Long): List<SessionEffect> {
        state = current
        val plan = current.plan
        return when {
            // 알릴 때가 지났는데 확인할 길이 없다: 아는 시각으로 바로 알린다.
            plan != null && current.lockedUntil == null && plan.alertAt <= now ->
                listOf(SessionEffect.CancelAlarm(AlarmId.PreBoarding)) + alertBoarding(current, plan, now)
            plan == null && current.failures == DISCONNECTED_AFTER_FAILURES ->
                listOf(SessionEffect.Alert(AlertContent.NoConnection), SessionEffect.UpdateOngoing)
            else -> listOf(SessionEffect.UpdateOngoing)
        }
    }

    /** 출발(또는 도착 N분 전) 알림을 울리고, 그 열차가 지나갈 때까지 계획을 잠근다. */
    private fun alertBoarding(current: SessionState.Waiting, plan: TrainPlan, now: Long): List<SessionEffect> {
        state = current.copy(lockedUntil = plan.trainArrivalAt + MISS_GRACE_MS, alerted = true)
        val minutes = ((plan.trainArrivalAt - now + ALARM_LATE_MS) / MINUTE_MS).toInt().coerceAtLeast(0)
        val content = when (current.mode) {
            WaitMode.DEPARTURE_TIMING -> AlertContent.LeaveNow(minutes, plan.destination, plan.basis)
            WaitMode.MINUTES_BEFORE -> AlertContent.TrainSoon(minutes, plan.destination, plan.basis)
        }
        return listOf(SessionEffect.Alert(content), SessionEffect.UpdateOngoing)
    }

    /**
     * 대기에서 탑승으로(⑤⑦). 진동 알림을 켰고 경로가 있으면 첫 지하철 단계부터 하차 지점 알람을 건다.
     * 아니면 세션을 끝낸다(재설계 스펙 D2, 5.4). 탑승 단계에는 세션 서비스를 쓰지 않으므로 멈춘다.
     */
    private fun board(current: SessionState.Waiting, now: Long): List<SessionEffect> {
        val route = current.route
        if (route == null || !current.alightAlerts) return end(EndReason.BOARDED_AT_STATION, stopService = true)
        val points = alightPoints(route, now, StartFrom.FIRST_SUBWAY, current.alightLeadSec)
        val before = listOf(SessionEffect.StopSessionService, SessionEffect.CancelAllAlarms)
        return startRiding(points, current.alightLeadSec, before)
    }

    private fun onArrivals(current: SessionState.Waiting, event: SessionEvent.ArrivalsUpdated, now: Long): List<SessionEffect> {
        val refreshed = current.copy(
            failures = 0, // 연속 실패만 세므로 성공하면 0으로 돌린다
            updatedAt = event.receivedAt,
        )
        val locked = current.lockedUntil
        val chosen = current.chosen
        if (chosen != null && current.mode == WaitMode.DEPARTURE_TIMING) return onChosenArrivals(current, refreshed, chosen, event, now)
        if (locked != null && now < locked) {
            // 출발 알림대로 역으로 걸어가는 중: 다음 열차 기준으로 바꾸지 않고, 그 열차가 늦어지면 그만큼 더 기다린다(스펙 8.2).
            val late = current.plan?.let { followPlan(event.trains, event.receivedAt, it) }
            state = if (late == null) refreshed else refreshed.copy(plan = late, lockedUntil = late.trainArrivalAt + MISS_GRACE_MS)
            return listOf(SessionEffect.UpdateOngoing)
        }
        val plan = when (current.mode) {
            WaitMode.DEPARTURE_TIMING -> departurePlan(
                event.trains, event.receivedAt, current.travelSec, current.marginSec,
                previous = current.plan.takeIf { locked == null },
            )
            WaitMode.MINUTES_BEFORE -> minutesBeforePlan(event.trains, event.receivedAt, current.leadSec, now)
        }
        val next = refreshed.copy(plan = plan, lockedUntil = null)
        state = next
        if (current.mode == WaitMode.DEPARTURE_TIMING && plan != null && plan.alertAt < event.receivedAt) {
            // 맞추던 열차가 당겨져 나설 때가 지났다: 다음 조회나 알람을 기다리지 않고 바로 알린다.
            return listOf(SessionEffect.CancelAlarm(AlarmId.PreBoarding)) + alertBoarding(next, plan, now)
        }
        return buildList {
            if (plan == null) {
                add(SessionEffect.CancelAlarm(AlarmId.PreBoarding)) // 탈 수 있는 열차가 없다(막차 이후 등)
            } else {
                // 잠금이 풀렸는데 아직 타지 않았으면 그 열차를 놓친 것: 다음 열차로 한 번 다시 안내한다.
                if (locked != null) add(SessionEffect.Alert(AlertContent.Replanned))
                add(SessionEffect.Schedule(AlarmId.PreBoarding, plan.alertAt))
            }
            add(SessionEffect.UpdateOngoing)
        }
    }

    /**
     * 고른 열차로 기다릴 때(열차 고르기 설계 §5.4): 서버가 실시간에서 찾았으면 그 시각, 없으면 고른 출발 시각.
     * 그 열차가 지나갔으면(도착 + 60초) 다음 열차로 넘어가지 않고 알린 뒤 끝낸다(고른 계획이 깨졌다).
     * 출발하라고 알린 뒤에는 다시 울리지 않고, 그 열차가 언제 오는지만 고쳐 보인다.
     */
    private fun onChosenArrivals(
        current: SessionState.Waiting,
        refreshed: SessionState.Waiting,
        chosen: ChosenTrain,
        event: SessionEvent.ArrivalsUpdated,
        now: Long,
    ): List<SessionEffect> {
        val plan = chosenPlan(event.followed, event.receivedAt, chosen, current.plan, current.travelSec, current.marginSec)
        if (now > plan.trainArrivalAt + MISS_GRACE_MS) {
            return listOf(SessionEffect.Alert(AlertContent.ChosenMissed)) + end(EndReason.MISSED_CHOSEN, stopService = true)
        }
        if (current.lockedUntil != null) {
            state = refreshed.copy(plan = plan, lockedUntil = plan.trainArrivalAt + MISS_GRACE_MS)
            return listOf(SessionEffect.UpdateOngoing)
        }
        state = refreshed.copy(plan = plan)
        return listOf(SessionEffect.Schedule(AlarmId.PreBoarding, plan.alertAt), SessionEffect.UpdateOngoing)
    }

    private fun onRiding(current: SessionState.Riding, event: SessionEvent): List<SessionEffect> = when (event) {
        is SessionEvent.AlarmFired -> when (val id = event.id) {
            is AlarmId.Alight -> {
                val point = current.points.getOrNull(id.index)
                if (point == null || id.index < current.nextIndex) {
                    emptyList() // 없는 지점이거나 이미 지난 지점(늦게 울린 알람, 복원과 겹친 알람)
                } else {
                    val isLast = id.index == current.points.lastIndex
                    val endAt = if (isLast) clock() + END_AFTER_LAST_MS else current.endAt
                    state = current.copy(nextIndex = id.index + 1, endAt = endAt)
                    buildList {
                        add(SessionEffect.Alert(AlertContent.AlightSoon(point)))
                        if (isLast && endAt != null) add(SessionEffect.Schedule(AlarmId.SessionEnd, endAt))
                        add(SessionEffect.UpdateOngoing)
                    }
                }
            }
            AlarmId.SessionEnd -> if (current.endAt == null) {
                emptyList() // 대기 단계의 알람이 막 타는 순간 울렸다
            } else {
                state = SessionState.Idle
                listOf(SessionEffect.ClearOngoing, SessionEffect.Finished(EndReason.ARRIVED))
            }
            AlarmId.PreBoarding, AlarmId.Watch -> emptyList()
        }
        SessionEvent.Cancel -> listOf(SessionEffect.ClearAlerts) + end(EndReason.CANCELLED, stopService = false)
        else -> emptyList()
    }

    private fun startRiding(
        points: List<AlightPoint>,
        alightLeadSec: Int,
        before: List<SessionEffect>,
    ): List<SessionEffect> {
        if (points.isEmpty()) {
            // 대중교통 단계가 없는 경로(도보만)는 알릴 지점이 없다.
            state = SessionState.Idle
            return before + listOf(SessionEffect.CancelAllAlarms, SessionEffect.ClearOngoing, SessionEffect.Finished(EndReason.ARRIVED))
        }
        state = SessionState.Riding(points, alightLeadSec = alightLeadSec)
        return before + points.mapIndexed { i, p -> SessionEffect.Schedule(AlarmId.Alight(i), p.alertAt) } +
            SessionEffect.UpdateOngoing
    }

    /** 세션을 끝낸다. [stopService]: 세션 서비스가 돌고 있을 수 있으면(대기 단계) 멈춘다. */
    private fun end(reason: EndReason, stopService: Boolean): List<SessionEffect> {
        state = SessionState.Idle
        return buildList {
            if (stopService) add(SessionEffect.StopSessionService)
            add(SessionEffect.CancelAllAlarms)
            add(SessionEffect.ClearOngoing)
            add(SessionEffect.Finished(reason))
        }
    }

    companion object {
        const val MINUTE_MS = 60_000L
        const val MISS_GRACE_MS = 60_000L

        /** 정확한 알람도 조금 늦게 울린다. 그만큼으로 "3분 뒤"를 "2분 뒤"로 깎지 않는다. */
        const val ALARM_LATE_MS = 5_000L

        /** 알릴 때가 이만큼 안으로 들어왔을 때만 서비스를 켜고 실시간을 지켜본다. */
        const val WATCH_MS = 30 * MINUTE_MS
        const val END_AFTER_LAST_MS = 300_000L
        const val SECOND_MS = 1_000L
    }
}
