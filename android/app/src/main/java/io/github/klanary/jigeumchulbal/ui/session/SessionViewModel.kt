package io.github.klanary.jigeumchulbal.ui.session

import io.github.klanary.jigeumchulbal.session.PointKind
import io.github.klanary.jigeumchulbal.session.AlightPoint
import io.github.klanary.jigeumchulbal.session.indexAt
import io.github.klanary.jigeumchulbal.session.ceilMinutes
import io.github.klanary.jigeumchulbal.ui.common.formatMinutes
import androidx.compose.runtime.Composable
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import io.github.klanary.jigeumchulbal.data.repository.StationRepository
import io.github.klanary.jigeumchulbal.session.SessionController
import io.github.klanary.jigeumchulbal.session.SessionEvent
import io.github.klanary.jigeumchulbal.session.SessionState
import io.github.klanary.jigeumchulbal.session.SessionUiEvent
import io.github.klanary.jigeumchulbal.session.TrainPlan
import io.github.klanary.jigeumchulbal.session.WaitMode
import io.github.klanary.jigeumchulbal.session.dueAlarms
import io.github.klanary.jigeumchulbal.session.noPlanText
import io.github.klanary.jigeumchulbal.session.runSessionWork
import io.github.klanary.jigeumchulbal.session.secondsUntil
import io.github.klanary.jigeumchulbal.session.stopLabel
import io.github.klanary.jigeumchulbal.ui.common.appViewModel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.filter
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch

/** 홈 시트의 통학 알림이 쓴다. 세션 자체는 앱 전체에 하나인 [SessionController]가 들고 있다. */
class SessionViewModel(
    private val controller: SessionController,
    private val clock: () -> Long,
    private val stations: StationRepository,
    exactAlarms: () -> Boolean = { true },
) : ViewModel() {
    private val readExactAlarms = exactAlarms

    val state: StateFlow<SessionState> = controller.state
    val inAppOnly: StateFlow<Boolean> = controller.inAppOnly
    val events: SharedFlow<SessionUiEvent> = controller.uiEvents

    /** 남은 분을 다시 그리는 1초 시계. 보는 화면이 있을 때만 돈다. */
    val now: StateFlow<Long> = flow {
        while (true) {
            emit(clock())
            delay(1_000)
        }
    }.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), clock())

    /** 정확한 알람이 안 되면 화면에 "알림이 늦을 수 있어요"를 띄운다(스펙 8.4). */
    fun exactAlarms(): Boolean = readExactAlarms()

    fun boarded() {
        viewModelScope.launch { controller.dispatch(SessionEvent.Boarded) }
    }

    fun cancel() {
        viewModelScope.launch { controller.dispatch(SessionEvent.Cancel) }
    }

    /**
     * 앱 안 모드(알림 권한 없음, 스펙 8.6): 알람과 세션 서비스 대신 이 화면이 보이는 동안 1초마다 울릴 알람을 확인하고,
     * 서비스가 할 일(대기 조회)도 돌린다.
     * 통학 알림 시트가 STARTED인 동안, 앱 안 모드일 때만 부른다.
     */
    suspend fun runInAppLoop(): Unit = coroutineScope {
        launch {
            // 할 일이 바뀔 때만 다시 시작한다(조회 결과로 상태가 바뀔 때마다 다시 시작하지 않게 할 일의 종류만 본다).
            // 직접 고르기로 추적이 다시 생겨도 여기서 이어서 돈다.
            // 대기 단계가 될 때마다 실시간 도착 조회를 돌린다. 대기가 끝나면 조회가 스스로 멈춘다.
            controller.state.filter { it is SessionState.Waiting }.collect {
                runSessionWork(controller, stations, clock)
            }
        }
        while (true) {
            dueAlarms(controller.state.value, clock()).forEach { controller.dispatch(SessionEvent.AlarmFired(it)) }
            delay(1_000)
        }
    }
}

@Composable
fun sessionViewModel(): SessionViewModel = appViewModel {
    SessionViewModel(
        it.sessionController,
        System::currentTimeMillis,
        it.sessionStationRepository,
        it.alarmScheduler::canScheduleExact,
    )
}

/** 통학 알림 시트 머리글(스펙 4.2). 세션이 없으면 null이다. */
fun sessionHeadline(state: SessionState, now: Long): String? = when (state) {
    SessionState.Idle -> null
    is SessionState.Waiting -> state.plan?.let { waitingHeadline(state.mode, it, now) } ?: noPlanText(state)
    is SessionState.Riding -> state.points.getOrNull(state.indexAt(now))?.let(::ridingHeadline)
}

/** 어디서 무엇을 할지. 같은 열차로 지나가는 경유역은 지점에 없다(alightPoints). */
private fun ridingHeadline(point: AlightPoint): String = when (point.kind) {
    PointKind.TRANSFER -> "${stopLabel(point)}에서 ${point.nextLine?.let { "$it 열차로 " }.orEmpty()}갈아타세요"
    PointKind.VIA, PointKind.FINAL -> "${stopLabel(point)}에서 내리세요"
}

/** 지금 할 일을 말한다. 어느 열차인지는 바로 아래 "탈 열차" 줄에 있다. */
private fun waitingHeadline(mode: WaitMode, plan: TrainPlan, now: Long): String {
    // 열차까지 남은 시간은 formatRemaining처럼 내림하고 1분 미만은 "곧"이다.
    val minutes = secondsUntil(plan.trainArrivalAt, now) / 60
    if (minutes < 1) return "열차가 곧 도착해요"
    return when (mode) {
        WaitMode.DEPARTURE_TIMING -> {
            val left = plan.alertAt - now
            if (left > 0) "${formatMinutes(ceilMinutes(left))} 뒤에 출발하세요" else "지금 출발하세요"
        }
        // 역 상세에서 시작한 세션은 이미 역에 있으므로 열차가 오는 시각만 알린다.
        WaitMode.MINUTES_BEFORE -> "${formatMinutes(minutes.toLong())} 뒤 ${plan.destination?.let { "${it}행 열차" } ?: "열차"}가 도착해요"
    }
}
