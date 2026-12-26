package io.github.klanary.jigeumchulbal.session

import io.github.klanary.jigeumchulbal.session.CommuteSession.Companion.MINUTE_MS
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.formatMinutes

/** 시스템 설정에 보이는 알림 종류의 이름. */
const val ONGOING_CHANNEL_NAME = "진행 중인 통학"
const val ALERTS_CHANNEL_NAME = "출발·하차 알림"

const val LEAVE_NOW = "지금 출발하세요"
private const val LEAVE_SOON = "곧 출발하세요"
private const val TRAIN_SOON = "열차가 곧 도착해요"

/** 출발·하차 알림의 제목과 본문(스펙 8.2, 8.3, 8.7). 앱 안 모드의 대화상자도 같은 문구를 쓴다. */
fun alertText(content: AlertContent): Pair<String, String> = when (content) {
    is AlertContent.LeaveNow -> LEAVE_NOW to trainText(content.minutes, content.destination, content.basis)
    is AlertContent.TrainSoon -> TRAIN_SOON to trainText(content.minutes, content.destination, content.basis)
    AlertContent.NoConnection ->
        "열차 정보를 받지 못하고 있어요" to "지금은 출발할 때를 알려 드릴 수 없어요. 연결되면 다시 알려 드려요"
    AlertContent.Replanned -> "다음 열차 기준으로 다시 안내할게요" to "출발할 시각이 되면 다시 알려 드려요"
    is AlertContent.AlightSoon -> "곧 ${stopLabel(content.point)}이에요" to alightText(content.point)
    AlertContent.WaitingInterrupted ->
        "대기 알림이 중단됐어요" to "기기가 다시 켜져 승차 전 알림을 멈췄어요. 필요하면 다시 시작해 주세요"
    is AlertContent.RoutineSkipped -> "루틴을 건너뛰었어요" to "진행 중인 통학 알림이 있어 '${content.name}' 루틴을 시작하지 않았어요"
    AlertContent.RoutineFailed -> "루틴을 시작하지 못했어요" to "저장된 경로를 읽지 못했어요. 경로를 다시 골라 루틴을 만들어 주세요"
    AlertContent.ChosenMissed -> "고른 열차를 놓쳤어요" to "이미 타셨다면 무시하세요. 아니면 경로에서 다른 열차를 골라 다시 시작해 주세요"
    is AlertContent.NotAlerted -> "통학 알림을 드리지 못했어요" to
        (if (content.noData) "열차 정보를 받지 못했어요" else "기다리는 동안 맞출 열차를 찾지 못했어요") + ". 앱에서 열차를 확인해 주세요"
    AlertContent.TapToStart -> "통학 알림을 시작하려면 누르세요" to "앱을 열면 열차 정보를 받아 출발할 때를 알려 드려요"
}

/** 0분은 열차가 이미 들어오는 때다(예측이 당겨졌거나 알림이 늦었다). */
private fun trainText(minutes: Int, destination: String?, basis: String): String {
    val whenText = if (minutes < 1) "곧 도착하는" else "${formatMinutes(minutes.toLong())} 뒤"
    return listOfNotNull(whenText, destination?.let(Copy::boundFor), trainWord(basis)).joinToString(" ")
}

private fun alightText(point: AlightPoint): String = when (point.kind) {
    PointKind.TRANSFER -> point.nextLine?.let { "$it 환승 준비를 하세요" } ?: "환승 준비를 하세요"
    PointKind.VIA, PointKind.FINAL -> "내릴 준비를 하세요"
}

/** 알림 문구의 지점 이름: 버스는 "OO 정류장", 지하철은 "역"을 한 번만 붙인다("서울역역" 방지). */
fun stopLabel(point: AlightPoint): String = when {
    point.isBus -> "${point.name} 정류장"
    point.name.endsWith("역") -> point.name
    else -> "${point.name}역"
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
    // 남은 시간은 formatRemaining처럼 내림하고 1분 미만은 "곧"이다.
    val minutes = secondsUntil(plan.trainArrivalAt, now) / 60
    if (minutes < 1) return TRAIN_SOON
    return when (mode) {
        WaitMode.DEPARTURE_TIMING -> {
            val left = plan.alertAt - now
            when {
                left >= MINUTE_MS -> "${formatMinutes(left / MINUTE_MS)} 뒤에 출발하세요"
                left > 0 -> LEAVE_SOON
                else -> LEAVE_NOW
            }
        }
        // 역 상세에서 시작한 세션은 이미 역에 있으므로 열차가 오는 시각만 알린다.
        WaitMode.MINUTES_BEFORE -> "${formatMinutes(minutes.toLong())} 뒤 ${plan.destination?.let { "${Copy.boundFor(it)} 열차" } ?: "열차"}가 도착해요"
    }
}
