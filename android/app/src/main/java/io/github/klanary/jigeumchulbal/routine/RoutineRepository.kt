package io.github.klanary.jigeumchulbal.routine

import java.time.ZonedDateTime
import kotlinx.coroutines.flow.Flow

/** 루틴의 다음 실행 시각 하나를 정확한 알람으로 건다(재설계 스펙 5.4). */
interface RoutineAlarmScheduler {
    fun schedule(routineId: Long, atMillis: Long)

    fun cancel(routineId: Long)

    /** 정확한 알람을 쓸 수 있는지. 없으면 알람이 몇 분 늦게 울린다. */
    fun canScheduleExact(): Boolean
}

interface RoutineRepository {
    val routines: Flow<List<RoutineEntity>>

    suspend fun get(id: Long): RoutineEntity?

    /** 새로 만들거나 고친다. 돌려주는 값은 루틴 id. 저장한 뒤 다음 실행을 다시 예약한다. 끄거나 지우면 이미 켜진 알림도 끝난다. */
    suspend fun save(routine: RoutineEntity): Long

    suspend fun setEnabled(id: Long, enabled: Boolean)

    suspend fun delete(id: Long)

    /** 이 루틴의 다음 실행을 예약한다(켜져 있고 요일이 있으면). 루틴이 울린 뒤에도 부른다. */
    suspend fun reschedule(id: Long)

    /** 재부팅·앱 업데이트·시간 변경 때 켜진 루틴을 모두 다시 예약한다. */
    suspend fun rescheduleAll()

    /**
     * 앱을 열 때 부른다. 강제 중지되거나 새 폰으로 복원되면 켜져 보여도 알람이 없어 다시 건다.
     * 정확한 알람 권한이 없으면 방금 울릴 때가 된 루틴은 그대로 둔다: 아직 안 울린 오늘 알람일 수 있다.
     */
    suspend fun rescheduleOnOpen()
}

/** 정확하지 않은 알람이 늦게 울릴 수 있다고 보는 시간. */
private const val LATE_ALARM_MIN = 30L

class DefaultRoutineRepository(
    private val dao: RoutineDao,
    private val scheduler: RoutineAlarmScheduler,
    /** 루틴을 끄거나 지웠다. */
    private val onOff: suspend (Long) -> Unit = {},
    private val now: () -> ZonedDateTime = { ZonedDateTime.now() },
) : RoutineRepository {
    override val routines: Flow<List<RoutineEntity>> = dao.observeAll()

    override suspend fun get(id: Long): RoutineEntity? = dao.get(id)

    override suspend fun save(routine: RoutineEntity): Long {
        val id = dao.upsert(routine)
        apply(routine.copy(id = id))
        if (!routine.enabled) onOff(id)
        return id
    }

    override suspend fun setEnabled(id: Long, enabled: Boolean) {
        dao.setEnabled(id, enabled)
        dao.get(id)?.let(::apply)
        if (!enabled) onOff(id)
    }

    override suspend fun delete(id: Long) {
        scheduler.cancel(id)
        dao.delete(id)
        onOff(id)
    }

    override suspend fun reschedule(id: Long) {
        dao.get(id)?.let(::apply) ?: scheduler.cancel(id)
    }

    override suspend fun rescheduleAll() {
        dao.all().forEach(::apply)
    }

    override suspend fun rescheduleOnOpen() {
        val now = now()
        dao.all().forEach { routine ->
            val due = nextOccurrence(routine.days, routine.minuteOfDay, now.minusMinutes(LATE_ALARM_MIN))
            if (!routine.enabled || due == null || due.isAfter(now) || scheduler.canScheduleExact()) apply(routine)
        }
    }

    private fun apply(routine: RoutineEntity) {
        val next = if (routine.enabled) nextOccurrence(routine.days, routine.minuteOfDay, now()) else null
        if (next == null) scheduler.cancel(routine.id) else scheduler.schedule(routine.id, next.toInstant().toEpochMilli())
    }
}
