package io.github.klanary.jigeumchulbal.session

import android.content.pm.ServiceInfo
import android.os.Build
import io.github.klanary.jigeumchulbal.data.repository.StationRepository
import io.github.klanary.jigeumchulbal.data.repository.TrainFollow
import java.time.Instant

// 세션 서비스가 지금 상태에서 할 일. 안드로이드 서비스와 떼어 순수 함수로 테스트한다.

/** 대기 조회, 할 일 없음. 탑승 단계에는 서비스를 쓰지 않는다(재설계 스펙 5.5). */
enum class SessionJob { NONE, WAIT }

fun sessionJob(state: SessionState): SessionJob = when (state) {
    is SessionState.Waiting -> if (state.watchFrom == null) SessionJob.WAIT else SessionJob.NONE
    SessionState.Idle, is SessionState.Riding -> SessionJob.NONE
}

/** 세션 서비스 유형: dataSync만 쓴다(재설계 스펙 7). Android 10 미만은 유형을 쓰지 않는다. */
fun sessionServiceType(sdkInt: Int): Int =
    if (sdkInt < Build.VERSION_CODES.Q) 0 else ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC

/**
 * 서버에 물을 "이만큼 뒤까지"(초). 출발할 때를 알리려면 걸어가서 탈 수 있는 열차가 보여야 한다. 기본으로 오는 두 대는
 * 배차가 짧으면 모두 걸어가는 동안 떠난다. 역에서 기다리거나 고른 열차만 따라갈 때는 필요 없다.
 */
private fun SessionState.Waiting.reachSec(): Int? =
    if (mode == WaitMode.DEPARTURE_TIMING && chosen == null) travelSec + marginSec else null

/** 고른 열차에 맞춰 출발할 때를 알리는 세션이면, 서버에 그 열차를 찾아 달라고 한다. */
private fun SessionState.Waiting.follow(): TrainFollow? =
    chosen?.takeIf { mode == WaitMode.DEPARTURE_TIMING }?.let {
        val found = plan?.takeIf { last -> last.liveNo != null }
        TrainFollow(it.trainNo, Instant.ofEpochMilli(it.departsAt), found?.liveNo, found?.trainArrivalAt?.let(Instant::ofEpochMilli))
    }

/** 대기 단계의 실시간 도착 조회(⑦). */
fun waitingPoller(controller: SessionController, stations: StationRepository, clock: () -> Long) = WaitingPoller(
    fetch = { stations.arrivals(it.target.stationId, it.target.line, it.target.towards, reachSec = it.reachSec(), follow = it.follow()) },
    dispatch = controller::dispatch,
    state = { controller.state.value },
    clock = clock,
)

/** 세션 서비스와 앱 안 모드가 함께 쓴다. 대기 단계가 끝나면 돌아온다. */
suspend fun runSessionWork(controller: SessionController, stations: StationRepository, clock: () -> Long) {
    if (sessionJob(controller.state.value) == SessionJob.WAIT) waitingPoller(controller, stations, clock).run()
}
