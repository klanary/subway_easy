package io.github.klanary.jigeumchulbal.ui.routine

import io.github.klanary.jigeumchulbal.MainDispatcherRule
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.data.remote.ApiError
import io.github.klanary.jigeumchulbal.data.remote.ApiResult
import io.github.klanary.jigeumchulbal.data.remote.RoutesDto
import io.github.klanary.jigeumchulbal.data.remote.TrainDto
import io.github.klanary.jigeumchulbal.fakes.FakeRouteRepository
import io.github.klanary.jigeumchulbal.fixtures.specRoute
import io.github.klanary.jigeumchulbal.routine.FakeRoutineRepository
import io.github.klanary.jigeumchulbal.routine.RoutineDraft
import io.github.klanary.jigeumchulbal.routine.RoutineEntity
import io.github.klanary.jigeumchulbal.routine.dayBit
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.UiState
import java.time.DayOfWeek
import java.time.ZoneId
import java.time.ZonedDateTime
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class RoutineEditViewModelTest {
    @get:Rule val main = MainDispatcherRule()
    private val json = Json { ignoreUnknownKeys = true }
    private val kst = ZoneId.of("Asia/Seoul")
    private val now = ZonedDateTime.of(2026, 11, 13, 7, 0, 0, 0, kst) // 금요일 07:00
    private val route = specRoute() // 첫 탑승까지 걷는 시간 420초
    private val draft = RoutineDraft(StationRef("홍대입구", "홍대입구"), null, StationRef("시청", "시청"), json.encodeToString(route))
    private val repo = FakeRoutineRepository()
    private val routes = FakeRouteRepository().apply {
        val fb = route.firstBoarding!!
        val scheduled = route.copy(
            firstBoarding = fb.copy(nextTrains = listOf(TrainDto("성수", 0, "08:14 출발"), TrainDto("성수", 0, "08:22 출발"))),
            legs = route.legs.map { leg -> leg.copy(steps = leg.steps.map { it.copy(source = "official") }) },
        )
        result = ApiResult.Ok(RoutesDto("2026-11-13T07:00:00+09:00", routes = listOf(scheduled)))
    }

    private fun vm(id: Long? = null) = RoutineEditViewModel(id, draft, repo, routes, json) { now }

    @Test fun newRoutineDefaultsToWeekdaysAt8() = runTest {
        val vm = vm()
        advanceUntilIdle()
        val s = vm.state.value
        assertEquals(480, s.minuteOfDay)
        assertEquals(5, s.walkMin)
        assertEquals(DayOfWeek.entries.take(5).sumOf { dayBit(it) }, s.days)
        assertFalse(s.alightAlerts)
    }

    @Test fun previewShowsTrainsAfterWalk() = runTest {
        val vm = vm()
        vm.setTime(490)
        advanceUntilIdle()
        // 오늘(금) 08:10 + 걷기 5분 = 08:15에 역에 닿게: 서버는 departAt + 탑승 전 시간(420초) 이후 열차를 준다.
        val expected = now.withHour(8).withMinute(15).minusSeconds(420).toInstant()
        assertEquals(expected, routes.calls.last().departAt)
        assertEquals(UiState.Content(TrainPreview(listOf("08:14", "08:22"), Copy.BY_TIMETABLE)), vm.state.value.preview)
    }

    @Test fun previewThatFailedSaysSoAndCanBeTriedAgain() = runTest {
        val ok = routes.result
        routes.result = ApiResult.Err(ApiError.Offline)
        val vm = vm()
        advanceUntilIdle()
        assertEquals(UiState.Offline, vm.state.value.preview)
        routes.result = ok
        vm.refreshPreview()
        assertEquals(UiState.Loading, vm.state.value.preview)
        advanceUntilIdle()
        assertTrue(vm.state.value.preview is UiState.Content)
    }

    /** 앞에 고른 시각의 열차가 새 시각의 열차처럼 남아 있지 않는다. */
    @Test fun previewOfAnotherTimeIsNotShown() = runTest {
        val vm = vm()
        advanceUntilIdle()
        routes.result = ApiResult.Ok(RoutesDto("2026-11-13T07:00:00+09:00", routes = emptyList()))
        vm.setTime(1430)
        assertEquals(UiState.Loading, vm.state.value.preview)
        advanceUntilIdle()
        assertEquals(UiState.Empty, vm.state.value.preview)
    }

    @Test fun cannotEnableWithoutNotificationPermission() = runTest {
        val vm = vm()
        advanceUntilIdle()
        vm.save(hasNotificationPermission = false)
        advanceUntilIdle()
        assertFalse(repo.routines.value.single().enabled)
        assertEquals(io.github.klanary.jigeumchulbal.ui.common.Copy.NEED_NOTIFICATION_PERMISSION, vm.state.value.message)
    }

    @Test fun savingWithPermissionEnables() = runTest {
        val vm = vm()
        advanceUntilIdle()
        vm.toggleDay(DayOfWeek.SATURDAY)
        vm.setWalk(40)
        vm.setAlightAlerts(true)
        vm.save(hasNotificationPermission = true)
        advanceUntilIdle()
        val saved = repo.routines.value.single()
        assertTrue(saved.enabled && saved.alightAlerts)
        assertEquals(30, saved.walkMin) // 0~30분으로 제한
        assertTrue(saved.days and dayBit(DayOfWeek.SATURDAY) != 0)
        assertTrue(vm.state.value.saved)
    }

    @Test fun editingLoadsExistingRoutine() = runTest {
        val id = vm().let { it.save(true); advanceUntilIdle(); repo.routines.value.single().id }
        repo.save(repo.routines.value.single().copy(minuteOfDay = 600))
        val vm = vm(id)
        advanceUntilIdle()
        assertEquals(600, vm.state.value.minuteOfDay)
    }

    @Test fun previewIsDebouncedAndSkipsSameValue() = runTest { // 리뷰 사소한 문제 4
        val vm = vm()
        advanceUntilIdle()
        val before = routes.calls.size
        vm.setWalk(6)
        vm.setWalk(7)
        vm.setWalk(8)
        advanceUntilIdle()
        assertEquals(before + 1, routes.calls.size)
        vm.setWalk(8)
        advanceUntilIdle()
        assertEquals(before + 1, routes.calls.size)
    }

    @Test fun routineWithoutDaysIsNotSaved() = runTest { // 리뷰 사소한 문제 6
        val vm = vm()
        advanceUntilIdle()
        DayOfWeek.entries.take(5).forEach(vm::toggleDay)
        assertFalse(vm.state.value.canSave)
        vm.save(hasNotificationPermission = true)
        advanceUntilIdle()
        assertTrue(repo.routines.value.isEmpty())
        assertEquals(io.github.klanary.jigeumchulbal.ui.common.Copy.PICK_A_DAY, vm.state.value.message)
    }

    private suspend fun saveOther(minuteOfDay: Int = 480, days: Int = dayBit(DayOfWeek.MONDAY), enabled: Boolean = true) =
        repo.save(
            RoutineEntity(
                name = "등교", fromId = "마포", fromName = "마포", viaId = null, viaName = null, toId = "공덕", toName = "공덕",
                routeJson = "", days = days, minuteOfDay = minuteOfDay, enabled = enabled,
            ),
        )

    // 알림은 한 번에 하나만 돌아, 같은 요일·시각의 두 루틴은 하나가 늘 건너뛰어진다.
    @Test fun sameDayAndTimeAsAnotherRoutineIsNotSaved() = runTest {
        saveOther()
        val vm = vm()
        advanceUntilIdle()
        vm.save(hasNotificationPermission = true)
        advanceUntilIdle()
        assertEquals(1, repo.routines.value.size)
        assertFalse(vm.state.value.saved)
        assertEquals(Copy.sameTimeRoutine("등교"), vm.state.value.message)
    }

    @Test fun otherDayOtherTimeOrTurnedOffRoutineIsNoConflict() = runTest {
        saveOther(days = dayBit(DayOfWeek.SUNDAY))
        saveOther(minuteOfDay = 481)
        saveOther(enabled = false)
        val vm = vm()
        advanceUntilIdle()
        vm.save(hasNotificationPermission = true)
        advanceUntilIdle()
        assertTrue(vm.state.value.saved)
        assertEquals(4, repo.routines.value.size)
    }

    @Test fun editingARoutineDoesNotConflictWithItself() = runTest {
        val vm = vm(saveOther())
        advanceUntilIdle()
        vm.save(hasNotificationPermission = true)
        advanceUntilIdle()
        assertTrue(vm.state.value.saved)
    }

    @Test fun editingATurnedOffRoutineKeepsItOff() = runTest {
        val vm = vm(saveOther(enabled = false))
        advanceUntilIdle()
        vm.setTime(500)
        vm.save(hasNotificationPermission = true)
        advanceUntilIdle()
        val saved = repo.routines.value.single()
        assertEquals(500, saved.minuteOfDay)
        assertFalse(saved.enabled)
        assertEquals(null, vm.state.value.message)
    }

    @Test fun turningOnARoutineAtTheSameTimeIsRefused() = runTest {
        saveOther()
        val off = saveOther(enabled = false)
        val list = RoutineListViewModel(repo)
        list.setEnabled(off, true)
        advanceUntilIdle()
        assertFalse(repo.get(off)!!.enabled)
        assertEquals(Copy.sameTimeRoutine("등교"), list.message.value)
        list.consumeMessage()
        assertEquals(null, list.message.value)
    }
}
