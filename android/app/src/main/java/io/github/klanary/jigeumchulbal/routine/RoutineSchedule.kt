package io.github.klanary.jigeumchulbal.routine

import io.github.klanary.jigeumchulbal.ui.common.Copy
import java.time.DayOfWeek
import java.time.ZonedDateTime

// 루틴 반복 시각 계산(재설계 스펙 5.4). 안드로이드 API 없이 테스트한다.

/** 요일 비트: 월 = 1, 화 = 2, … 일 = 64. */
fun dayBit(day: DayOfWeek): Int = 1 shl (day.value - 1)

const val ALL_DAYS = 0b111_1111

/** "월 수 금", 7일 모두면 "매일". */
fun daysLabel(days: Int): String = when (days and ALL_DAYS) {
    ALL_DAYS -> Copy.EVERY_DAY
    WEEKDAYS -> Copy.MON_TO_FRI
    ALL_DAYS - WEEKDAYS -> Copy.WEEKEND
    else -> DayOfWeek.entries.filter { days and dayBit(it) != 0 }.joinToString(" ") { Copy.WEEKDAYS[it.value - 1] }
}

/** 월~금. */
val WEEKDAYS: Int = DayOfWeek.entries.take(5).sumOf { dayBit(it) }

/**
 * [after] 이후 처음 오는 실행 시각. 고른 요일의 [minuteOfDay](0~1439분)이다. 같은 분이면 다음 주기다.
 * 요일을 하나도 고르지 않았으면 null.
 */
fun nextOccurrence(days: Int, minuteOfDay: Int, after: ZonedDateTime): ZonedDateTime? {
    if (days and ALL_DAYS == 0) return null
    val start = after.toLocalDate()
    for (offset in 0..7) {
        val date = start.plusDays(offset.toLong())
        if (days and dayBit(date.dayOfWeek) == 0) continue
        val candidate = date.atTime(minuteOfDay / 60, minuteOfDay % 60).atZone(after.zone)
        if (candidate.isAfter(after)) return candidate
    }
    return null
}

/**
 * 켜져 있는 다른 루틴 가운데 같은 요일·시각에 울리는 것. 알림은 한 번에 하나만 돌아서(스펙 8.1)
 * 둘을 함께 켜면 하나는 늘 건너뛰어진다.
 */
fun List<RoutineEntity>.atSameTime(id: Long, days: Int, minuteOfDay: Int): RoutineEntity? =
    find { it.enabled && it.id != id && it.minuteOfDay == minuteOfDay && it.days and days and ALL_DAYS != 0 }

/** "08:10" */
fun minuteLabel(minuteOfDay: Int): String = "%02d:%02d".format(minuteOfDay / 60, minuteOfDay % 60)

/** 사용자가 지은 이름. 비었거나 경로를 그대로 적은 이름은 경로 줄과 겹치므로 null이다. */
val RoutineEntity.ownName: String?
    get() = name.takeIf { it.isNotBlank() && it != title && it != "$fromName → $toName" }
