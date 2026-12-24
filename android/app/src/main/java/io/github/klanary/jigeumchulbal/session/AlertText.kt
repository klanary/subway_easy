package io.github.klanary.jigeumchulbal.session

import io.github.klanary.jigeumchulbal.ui.common.formatMinutes
/** 출발·하차 알림의 제목과 본문(스펙 8.2, 8.3, 8.7). 앱 안 모드의 대화상자도 같은 문구를 쓴다. */
fun alertText(content: AlertContent): Pair<String, String> = when (content) {
    is AlertContent.LeaveNow -> "지금 출발하세요" to trainText(content.minutes, content.destination)
    is AlertContent.TrainSoon -> "열차가 곧 도착해요" to trainText(content.minutes, content.destination)
    AlertContent.Replanned -> "다음 열차 기준으로 다시 안내할게요" to "출발할 시각이 되면 다시 알려드려요"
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
private fun trainText(minutes: Int, destination: String?): String {
    val whenText = if (minutes < 1) "곧 도착하는" else "${formatMinutes(minutes.toLong())} 뒤"
    return listOfNotNull(whenText, destination?.let { "${it}행" }, "열차").joinToString(" ")
}

private fun alightText(point: AlightPoint): String = when (point.kind) {
    PointKind.TRANSFER -> point.nextLine?.let { "$it 환승 준비를 하세요" } ?: "환승 준비를 하세요"
    PointKind.VIA, PointKind.FINAL -> "내릴 준비를 하세요"
}
