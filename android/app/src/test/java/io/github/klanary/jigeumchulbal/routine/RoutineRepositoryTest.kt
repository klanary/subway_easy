package io.github.klanary.jigeumchulbal.routine

import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import io.github.klanary.jigeumchulbal.data.local.AppDatabase
import java.time.DayOfWeek
import java.time.ZoneId
import java.time.ZonedDateTime
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.test.runTest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

class FakeRoutineScheduler : RoutineAlarmScheduler {
    val scheduled = mutableMapOf<Long, Long>()
    var exact = false

    override fun canScheduleExact() = exact

    override fun schedule(routineId: Long, atMillis: Long) {
        scheduled[routineId] = atMillis
    }

    override fun cancel(routineId: Long) {
        scheduled.remove(routineId)
    }
}

@RunWith(RobolectricTestRunner::class)
class RoutineRepositoryTest {
    private lateinit var db: AppDatabase
    private val scheduler = FakeRoutineScheduler()
    private val ended = mutableListOf<Long>()
    private val kst = ZoneId.of("Asia/Seoul")
    private var now = ZonedDateTime.of(2026, 11, 13, 7, 0, 0, 0, kst) // 금요일
    private lateinit var repo: RoutineRepository

    @Before fun setUp() {
        db = Room.inMemoryDatabaseBuilder(ApplicationProvider.getApplicationContext(), AppDatabase::class.java)
            .allowMainThreadQueries().build()
        repo = DefaultRoutineRepository(db.routineDao(), scheduler, onOff = { ended += it }) { now }
    }

    @After fun tearDown() = db.close()

    private fun routine(enabled: Boolean = true) = RoutineEntity(
        name = "등교", fromId = "마포", fromName = "마포", viaId = null, viaName = null, toId = "공덕", toName = "공덕",
        routeJson = "{}", days = dayBit(DayOfWeek.FRIDAY), minuteOfDay = 490, enabled = enabled,
    )

    @Test fun savingEnabledRoutineSchedulesIt() = runTest {
        val id = repo.save(routine())
        assertEquals(now.withHour(8).withMinute(10).toInstant().toEpochMilli(), scheduler.scheduled[id])
        assertEquals(listOf("등교"), repo.routines.first().map { it.name })
    }

    @Test fun disablingCancelsAndEnablingReschedules() = runTest {
        val id = repo.save(routine())
        repo.setEnabled(id, false)
        assertFalse(id in scheduler.scheduled)
        assertFalse(repo.routines.first().single().enabled)
        repo.setEnabled(id, true)
        assertTrue(id in scheduler.scheduled)
    }

    @Test fun deletingCancels() = runTest {
        val id = repo.save(routine())
        repo.delete(id)
        assertTrue(scheduler.scheduled.isEmpty())
        assertTrue(repo.routines.first().isEmpty())
    }

    @Test fun disabledRoutineIsNotScheduled() = runTest {
        val id = repo.save(routine(enabled = false))
        assertFalse(id in scheduler.scheduled)
    }

    @Test fun rescheduleAllRestoresEveryEnabledRoutine() = runTest {
        val a = repo.save(routine())
        val b = repo.save(routine(enabled = false))
        scheduler.scheduled.clear()
        repo.rescheduleAll()
        assertEquals(setOf(a), scheduler.scheduled.keys)
        assertFalse(b in scheduler.scheduled)
    }

    // --- 앱을 열 때(강제 중지·새 폰 복원 뒤에는 켜져 보여도 알람이 없다) ---

    @Test fun openingTheAppRestoresLostAlarms() = runTest {
        val on = repo.save(routine())
        repo.save(routine(enabled = false))
        scheduler.scheduled.clear()
        repo.rescheduleOnOpen()
        assertEquals(mapOf(on to now.withHour(8).withMinute(10).toInstant().toEpochMilli()), scheduler.scheduled)
    }

    @Test fun openingTheAppKeepsAnAlarmThatIsRunningLate() = runTest { // 정확한 알람 권한이 없으면 몇 분 늦게 울린다
        val id = repo.save(routine())
        val today = scheduler.scheduled.getValue(id)
        now = now.withHour(8).withMinute(12)
        repo.rescheduleOnOpen()
        assertEquals(today, scheduler.scheduled[id])
        now = now.withMinute(41) // 30분이 지나면 다음 주로 다시 건다
        repo.rescheduleOnOpen()
        assertEquals(now.plusDays(7).withMinute(10).toInstant().toEpochMilli(), scheduler.scheduled[id])
    }

    /** 정확한 알람은 늦지 않는다. 울릴 때가 막 지났는데 앱을 열었다면 알람이 사라진 것이라 다음 주로 건다. */
    @Test fun openingTheAppRestoresAnExactAlarmLostMinutesAgo() = runTest {
        val id = repo.save(routine())
        scheduler.exact = true
        scheduler.scheduled.clear()
        now = now.withHour(8).withMinute(12)
        repo.rescheduleOnOpen()
        assertEquals(now.plusDays(7).withMinute(10).toInstant().toEpochMilli(), scheduler.scheduled[id])
    }

    @Test fun turningOffOrDeletingEndsTheRunningAlert() = runTest {
        val id = repo.save(routine())
        assertEquals(emptyList<Long>(), ended)
        repo.setEnabled(id, false)
        repo.setEnabled(id, true)
        repo.save(repo.get(id)!!.copy(enabled = false))
        repo.delete(id)
        assertEquals(listOf(id, id, id), ended)
    }
}
