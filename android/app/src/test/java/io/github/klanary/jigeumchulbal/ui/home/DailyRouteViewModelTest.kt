package io.github.klanary.jigeumchulbal.ui.home

import io.github.klanary.jigeumchulbal.MainDispatcherRule
import io.github.klanary.jigeumchulbal.data.local.FavoriteRouteEntity
import io.github.klanary.jigeumchulbal.data.remote.ApiError
import io.github.klanary.jigeumchulbal.data.remote.ApiResult
import io.github.klanary.jigeumchulbal.data.remote.RoutesDto
import io.github.klanary.jigeumchulbal.fakes.FakeRouteRepository
import io.github.klanary.jigeumchulbal.fixtures.specRoute
import java.time.Instant
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Rule
import org.junit.Test

/** 홈 첫머리의 매일 가는 길: 1분마다 다시 찾는 동안 한 번 실패해도 카드가 사라지지 않는다(디자인 원칙 5). */
@OptIn(ExperimentalCoroutinesApi::class)
class DailyRouteViewModelTest {
    @get:Rule val main = MainDispatcherRule()
    private val start = Instant.parse("2026-11-12T23:10:00Z").toEpochMilli() // 08:10 KST
    private var elapsedMs = 0L
    private val route = specRoute().copy(departAt = "2026-11-13T08:14:00+09:00", arriveAt = "2026-11-13T08:46:30+09:00")
    private val routes = FakeRouteRepository().apply { result = ApiResult.Ok(RoutesDto("2026-11-13T08:10:00+09:00", routes = listOf(route))) }
    private val favorite = FavoriteRouteEntity(1, "마포", "마포", null, null, "강남", "강남", 0)

    private fun TestScope.following(): DailyRouteViewModel {
        val vm = DailyRouteViewModel(routes) { start + elapsedMs }
        backgroundScope.launch { vm.follow(favorite) }
        runCurrent()
        return vm
    }

    private fun TestScope.minutesLater(minutes: Int) {
        elapsedMs = minutes * 60_000L
        advanceTimeBy(60_000)
        runCurrent()
    }

    @Test fun oneFailedRefreshKeepsTheAnswerAndMarksItLate() = runTest {
        val vm = following()
        assertEquals(DailyRoute(1, route, start), vm.state.value)
        routes.result = ApiResult.Err(ApiError.Network)
        minutesLater(1)
        assertEquals(DailyRoute(1, route, start, stale = true), vm.state.value)
    }

    @Test fun aTrainThatHasLeftIsNotKept() = runTest {
        val vm = following()
        routes.result = ApiResult.Err(ApiError.Network)
        minutesLater(5)
        assertNull(vm.state.value)
    }

    @Test fun noRouteAnyMoreRemovesTheCard() = runTest {
        val vm = following()
        routes.result = ApiResult.Ok(RoutesDto("2026-11-13T08:11:00+09:00", routes = emptyList()))
        minutesLater(1)
        assertNull(vm.state.value)
    }
}
