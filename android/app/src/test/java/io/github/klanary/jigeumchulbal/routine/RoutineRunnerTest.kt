package io.github.klanary.jigeumchulbal.routine

import io.github.klanary.jigeumchulbal.data.local.AppSettings
import io.github.klanary.jigeumchulbal.fakes.FakeAlarmScheduler
import io.github.klanary.jigeumchulbal.fakes.FakeLauncher
import io.github.klanary.jigeumchulbal.fakes.FakeNotifier
import io.github.klanary.jigeumchulbal.fakes.testSessionStore
import io.github.klanary.jigeumchulbal.fixtures.specRoute
import io.github.klanary.jigeumchulbal.session.AlertContent
import io.github.klanary.jigeumchulbal.session.SessionController
import io.github.klanary.jigeumchulbal.session.SessionEvent
import io.github.klanary.jigeumchulbal.session.SessionState
import io.github.klanary.jigeumchulbal.session.WaitMode
import io.github.klanary.jigeumchulbal.session.WaitTarget
import java.time.DayOfWeek
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FakeRoutineRepository(vararg initial: RoutineEntity) : RoutineRepository {
    override val routines = MutableStateFlow(initial.toList())
    val rescheduled = mutableListOf<Long>()

    override suspend fun get(id: Long) = routines.value.find { it.id == id }
    override suspend fun save(routine: RoutineEntity): Long {
        val id = if (routine.id == 0L) (routines.value.maxOfOrNull { it.id } ?: 0) + 1 else routine.id
        routines.value = routines.value.filterNot { it.id == id } + routine.copy(id = id)
        return id
    }
    override suspend fun setEnabled(id: Long, enabled: Boolean) {
        routines.value = routines.value.map { if (it.id == id) it.copy(enabled = enabled) else it }
    }
    override suspend fun delete(id: Long) {
        routines.value = routines.value.filterNot { it.id == id }
    }
    override suspend fun reschedule(id: Long) {
        rescheduled += id
    }
    override suspend fun rescheduleAll() = Unit
    override suspend fun rescheduleOnOpen() = Unit
}

class RoutineRunnerTest {
    private val json = Json { ignoreUnknownKeys = true }
    private var t = 0L
    private val notifier = FakeNotifier()
    private val controller = SessionController(testSessionStore(), FakeAlarmScheduler(), notifier, FakeLauncher()) { t }
    private val routine = RoutineEntity(
        id = 7, name = "등교", fromId = "홍대입구", fromName = "홍대입구", viaId = null, viaName = null,
        toId = "시청", toName = "시청", routeJson = json.encodeToString(specRoute()),
        days = dayBit(DayOfWeek.FRIDAY), minuteOfDay = 490, walkMin = 5, alightAlerts = true,
    )
    private val repo = FakeRoutineRepository(routine)
    private fun runner() = RoutineRunner(controller, repo, notifier, flowOf(AppSettings()), json)

    @Test fun routineStartsDepartureTimingSession() = runTest {
        runner().run(7)
        val state = controller.state.value as SessionState.Waiting
        assertEquals(WaitMode.DEPARTURE_TIMING, state.mode)
        assertEquals(300, state.travelSec) // 걷는 시간 5분
        assertTrue(state.alightAlerts)
        assertEquals("홍대입구", state.target.stationId)
    }

    @Test fun routineIgnoresTrainChosenWhenSaved() = runTest {
        // 저장한 경로의 열차 시각은 만든 날의 것이다. 루틴은 그날 실시간으로 다시 고른다(열차 고르기 설계 §3 비목표).
        val saved = specRoute().let { r ->
            r.copy(legs = r.legs.map { leg -> leg.copy(steps = leg.steps.map { it.copy(trainNo = "2201", departsAt = "2026-11-01T08:05:00+09:00") }) })
        }
        repo.save(routine.copy(routeJson = json.encodeToString(saved)))
        runner().run(7)
        assertNull((controller.state.value as SessionState.Waiting).chosen)
    }

    @Test fun routineSkippedWhenSessionRunning() = runTest {
        controller.start(SessionEvent.StartRiding(specRoute(), AppSettings()), inAppOnly = false)
        val before = controller.state.value
        runner().run(7)
        assertEquals(before, controller.state.value)
        assertEquals(listOf<AlertContent>(AlertContent.RoutineSkipped("등교")), notifier.alerts)
    }

    @Test fun runReschedulesNextOccurrence() = runTest {
        runner().run(7)
        assertEquals(listOf(7L), repo.rescheduled)
    }

    @Test fun deletedOrDisabledRoutineDoesNothing() = runTest {
        repo.setEnabled(7, false)
        runner().run(7)
        assertEquals(SessionState.Idle, controller.state.value)
        runner().run(99)
        assertEquals(SessionState.Idle, controller.state.value)
    }

    @Test fun unreadableRouteTellsTheUser() = runTest { // 리뷰 사소한 문제 7
        repo.save(routine.copy(routeJson = "{망가진"))
        runner().run(7)
        assertEquals(SessionState.Idle, controller.state.value)
        assertEquals(listOf<AlertContent>(AlertContent.RoutineFailed), notifier.alerts)
    }

    // --- 앱이 강제로 꺼져 남은 세션(2026-12-23 조사: 앱을 열 때까지 날마다 루틴을 막았다) ---

    /** 어제 저장된 세션을 앱이 꺼졌다가 루틴 알람으로 깨어난 컨트롤러가 이어받는다. */
    private suspend fun nextDayAfter(event: SessionEvent): SessionController {
        val store = testSessionStore()
        SessionController(store, FakeAlarmScheduler(), FakeNotifier(), FakeLauncher()) { 0L }.start(event, inAppOnly = false)
        t = 86_400_000L
        return SessionController(store, FakeAlarmScheduler(), notifier, FakeLauncher()) { t }
    }

    private suspend fun assertRoutineStartsOn(next: SessionController) {
        RoutineRunner(next, repo, notifier, flowOf(AppSettings()), json).run(7)
        assertEquals(emptyList<AlertContent>(), notifier.alerts)
        assertEquals(t, (next.state.value as SessionState.Waiting).startedAt)
    }

    @Test fun yesterdaysUnfinishedWaitDoesNotBlockTheRoutine() = runTest {
        val target = WaitTarget("홍대입구", "홍대입구", "2호선", "합정", null)
        assertRoutineStartsOn(nextDayAfter(SessionEvent.StartWaiting(target, WaitMode.DEPARTURE_TIMING, null, 300, AppSettings())))
    }

    @Test fun yesterdaysUnfinishedRideDoesNotBlockTheRoutine() = runTest {
        assertRoutineStartsOn(nextDayAfter(SessionEvent.StartRiding(specRoute(), AppSettings())))
    }

    @Test fun waitStillInProgressAfterRestartIsNotReplaced() = runTest {
        val target = WaitTarget("홍대입구", "홍대입구", "2호선", "합정", null)
        val next = nextDayAfter(SessionEvent.StartWaiting(target, WaitMode.DEPARTURE_TIMING, null, 300, AppSettings()))
        t = 600_000L // 10분 뒤: 아직 기다리는 중이다
        RoutineRunner(next, repo, notifier, flowOf(AppSettings()), json).run(7)
        assertEquals(listOf<AlertContent>(AlertContent.RoutineSkipped("등교")), notifier.alerts)
        assertEquals(0L, (next.state.value as SessionState.Waiting).startedAt)
    }

    // --- 끄거나 지운 루틴은 이미 켜진 알림도 끝낸다(제품 원칙 6: 사용자가 켠 알림만 울린다) ---

    @Test fun turningTheRoutineOffEndsItsWaiting() = runTest {
        runner().run(7)
        controller.endRoutine(8) // 다른 루틴
        assertEquals(7L, (controller.state.value as SessionState.Waiting).routineId)
        controller.endRoutine(7)
        assertEquals(SessionState.Idle, controller.state.value)
    }

    @Test fun turningTheRoutineOffKeepsTheRide() = runTest { // 이미 탔으면 내릴 때는 알린다
        runner().run(7)
        controller.dispatch(SessionEvent.Boarded)
        controller.endRoutine(7)
        assertTrue(controller.state.value is SessionState.Riding)
    }
}
