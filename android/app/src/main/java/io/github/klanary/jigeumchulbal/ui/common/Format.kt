package io.github.klanary.jigeumchulbal.ui.common

import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

private val CLOCK = DateTimeFormatter.ofPattern("HH:mm", Locale.KOREA)

private val SEOUL = ZoneId.of("Asia/Seoul")

/** 시각(예: 하차 예정 "08:42"). 열차 시각이라 휴대폰의 시간대와 상관없이 늘 서울 시각이다. */
fun formatClock(epochMs: Long): String =
    Instant.ofEpochMilli(epochMs).atZone(SEOUL).format(CLOCK)

/** 시각의 근거를 말로(제품 원칙 2). 서울시가 준 실시간이거나 근거를 모르면 null. */
fun basisLabel(basis: String?): String? = when (basis) {
    "timetable", "official" -> Copy.BY_TIMETABLE
    "measured" -> Copy.BY_MEASURED
    "position" -> Copy.BY_POSITION
    else -> null
}

/** 분을 읽기 쉽게: 60분부터는 시간으로("4시간 5분", "1시간"). */
fun formatMinutes(minutes: Long): String {
    val hours = minutes / 60
    val rest = minutes % 60
    return when {
        hours == 0L -> "${rest}분"
        rest == 0L -> "${hours}시간"
        else -> "${hours}시간 ${rest}분"
    }
}

/** 초까지 말해야 하는 짧은 시간: 0 → "0초", 90 → "1분 30초", 120 → "2분". */
fun formatSeconds(sec: Int): String {
    val min = sec / 60
    val rest = sec % 60
    return when {
        min == 0 -> "${rest}초"
        rest == 0 -> "${min}분"
        else -> "${min}분 ${rest}초"
    }
}

/** 소요 시간. 분은 올림이고 최소 1분이다(예: 59초 → "1분", 3900초 → "1시간 5분"). */
fun formatDuration(sec: Int): String = formatMinutes(maxOf(1, (sec + 59) / 60).toLong())

/** 열차 도착까지 남은 시간. 1분 미만은 "곧 도착", 분은 내림이다(곧 올 열차를 늦게 보이게 하지 않는다). */
fun formatRemaining(sec: Int?): String = when {
    sec == null -> Copy.NO_INFO
    sec < 60 -> Copy.ARRIVING
    else -> formatMinutes(sec / 60L)
}
