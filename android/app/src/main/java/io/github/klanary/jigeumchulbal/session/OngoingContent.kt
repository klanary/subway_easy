package io.github.klanary.jigeumchulbal.session

import io.github.klanary.jigeumchulbal.session.CommuteSession.Companion.MINUTE_MS
import io.github.klanary.jigeumchulbal.ui.common.formatClock
import io.github.klanary.jigeumchulbal.ui.common.formatMinutes
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.basisLabel

/** 진행 중 알림의 버튼(스펙 8.5). 대기 단계는 [탑승했어요] [알림 끄기], 탑승 단계는 [알림 끄기]. */
enum class SessionAction(val label: String) {
    BOARDED("탑승했어요"),
    CANCEL("알림 끄기"),
}

/** 진행 중 알림 한 장. [countdownTo]가 있으면 시스템이 그 시각까지 남은 시간을 직접 센다(스펙 8.3). */
data class OngoingContent(
    val title: String,
    val text: String,
    val subText: String?,
    val countdownTo: Long?,
    val actions: List<SessionAction>,
)

/** 세션이 그새 끝났어도 대기 서비스가 띄워야 하는 알림. */
val CLEARING_UP = OngoingContent(Copy.SESSION_TITLE, "알림을 정리하고 있어요", null, null, emptyList())

/** 진행 중 알림 문구(스펙 8.2~8.4). 세션이 없으면 null이다. */
fun ongoingContent(state: SessionState, now: Long, exactAlarms: Boolean): OngoingContent? {
    val lost = state is SessionState.Waiting && state.plan != null && state.failures >= DISCONNECTED_AFTER_FAILURES
    val subText = listOfNotNull(Copy.CONNECTION_LOST.takeIf { lost }, Copy.MAY_BE_LATE.takeIf { !exactAlarms }).joinToString(" · ").ifEmpty { null }
    return when (state) {
        SessionState.Idle -> null
        is SessionState.Waiting -> OngoingContent(
            title = waitingTitle(state.target),
            text = waitingText(state, now),
            subText = subText,
            countdownTo = null,
            actions = listOf(SessionAction.BOARDED, SessionAction.CANCEL),
        )
        is SessionState.Riding -> {
            val point = state.currentPoint() ?: return null
            OngoingContent(
                title = "${stopLabel(point)}까지 ${point.stopsToGo}정거장",
                text = timeToAlight(point, now),
                subText = subText,
                // 하차 예정 시각이 지나면 카운트다운이 음수로 넘어가지 않게 멈춘다.
                countdownTo = point.alightAt.takeIf { it > now },
                actions = listOf(SessionAction.CANCEL),
            )
        }
    }
}

/** 열차 계획이 없을 때: 첫 응답 전에는 아직 모르고(서버가 깨어나는 데 1분 가까이 걸릴 수 있다), 응답 뒤에는 탈 열차가 없다. */
fun noPlanText(state: SessionState.Waiting): String =
    if (state.updatedAt == null) "열차 정보를 불러오고 있어요" else "탈 수 있는 열차 정보가 없어요"

/** 지점까지 남은 시간(내림). 1분이 안 남았거나 지났으면 "곧 도착해요". */
fun timeToAlight(point: AlightPoint, now: Long): String {
    val left = point.alightAt - now
    return if (left >= MINUTE_MS) "약 ${formatMinutes(left / MINUTE_MS)}" else "곧 도착해요"
}

private fun waitingTitle(target: WaitTarget): String =
    listOfNotNull(target.stationName, target.line, target.towards?.let(Copy::towards)).joinToString(" ")

private fun waitingText(state: SessionState.Waiting, now: Long): String {
    val plan = state.plan ?: return if (state.failures >= DISCONNECTED_AFTER_FAILURES) Copy.CONNECTION_LOST else noPlanText(state)
    // 탈 열차만 말한다. 그보다 먼저 오는 열차까지 적으면 언제 나가야 하는지 헷갈린다.
    val train = listOfNotNull(formatClock(plan.trainArrivalAt), plan.destination?.let(Copy::boundFor), trainWord(plan.basis)).joinToString(" ")
    val left = plan.alertAt - now
    return when {
        state.mode == WaitMode.MINUTES_BEFORE -> "$train · ${state.leadSec / 60}분 전에 알려 드려요"
        // 조회를 시작할 때까지는 이 알림을 고쳐 쓰지 않으므로, 줄어드는 분 대신 시각을 적는다.
        state.watchFrom != null -> "${formatClock(plan.alertAt)}에 알려 드려요 · $train"
        left >= MINUTE_MS -> "${formatMinutes(left / MINUTE_MS)} 뒤 출발 · $train"
        left > 0 -> "${Copy.DEPARTS_SOON} · $train"
        else -> "$LEAVE_NOW · $train"
    }
}

/** "열차", 실시간이 아니면 "열차(시간표)"(제품 원칙 2). 위치로 계산한 시각은 실시간이라 표시하지 않는다. */
internal fun trainWord(basis: String): String = "열차" + basisLabel(basis)?.takeIf { basis != "position" }?.let { "($it)" }.orEmpty()
