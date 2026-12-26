package io.github.klanary.jigeumchulbal.ui.linemap

import io.github.klanary.jigeumchulbal.MainDispatcherRule
import io.github.klanary.jigeumchulbal.data.model.GeoPoint
import io.github.klanary.jigeumchulbal.data.remote.ApiError
import io.github.klanary.jigeumchulbal.data.remote.ApiResult
import io.github.klanary.jigeumchulbal.data.remote.NearestStationDto
import io.github.klanary.jigeumchulbal.fakes.FakeLocationProvider
import io.github.klanary.jigeumchulbal.fakes.FakeStationRepository
import io.github.klanary.jigeumchulbal.ui.common.Copy
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Rule
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class LineMapViewModelTest {
    @get:Rule val main = MainDispatcherRule()
    private val data = LineMapStations(100f, 100f, listOf(MapStation("시청", 10f, 20f), MapStation("서울", 30f, 40f)))
    private val stations = FakeStationRepository()
    private val here = GeoPoint(37.5665, 126.978)

    private fun vm(permission: Boolean = true) =
        LineMapViewModel({ data }, stations, FakeLocationProvider(permission, here), Dispatchers.Main)

    @Test fun loadsStationTable() = runTest {
        val vm = vm()
        advanceUntilIdle()
        assertEquals(data, vm.state.value.map)
    }

    @Test fun locateOpensTheNearestStation() = runTest {
        stations.nearestResult = ApiResult.Ok(NearestStationDto("시청", "시청", 90))
        val vm = vm()
        advanceUntilIdle()
        vm.locate()
        advanceUntilIdle()
        assertEquals("시청", vm.state.value.selected)
        vm.closeSheet()
        assertNull(vm.state.value.selected)
    }

    @Test fun noStationNearbyShowsMessage() = runTest {
        stations.nearestResult = ApiResult.Ok(null)
        val vm = vm()
        advanceUntilIdle()
        vm.locate()
        advanceUntilIdle()
        assertNull(vm.state.value.selected)
        assertEquals(Copy.NO_STATION_NEARBY, vm.state.value.message)
    }

    @Test fun locateSaysItIsLookingThenWhyItFailed() = runTest {
        stations.nearestResult = ApiResult.Err(ApiError.Offline)
        val vm = vm()
        advanceUntilIdle()
        vm.locate()
        assertEquals(Copy.LOCATING, vm.state.value.message)
        advanceUntilIdle()
        assertEquals(Copy.OFFLINE, vm.state.value.message)
    }

    /** 노선도에 없어도 열차 시각은 볼 수 있다. */
    @Test fun stationMissingFromTheMapStillOpens() = runTest {
        stations.nearestResult = ApiResult.Ok(NearestStationDto("원곡", "원곡", 300))
        val vm = vm()
        advanceUntilIdle()
        vm.locate()
        advanceUntilIdle()
        assertEquals("원곡", vm.state.value.selected)
    }

    @Test fun mapPositionSurvivesReturningHome() = runTest { // 리뷰 사소한 문제 5
        val vm = vm()
        advanceUntilIdle()
        assertNull(vm.savedTransform)
        vm.saveTransform(MapTransform(1.5f, -10f, -20f))
        assertEquals(MapTransform(1.5f, -10f, -20f), vm.savedTransform)
    }
    @Test fun stationTableFailureShowsMapError() = runTest {
        val vm = LineMapViewModel({ error("asset missing") }, stations, FakeLocationProvider(true, here), Dispatchers.Main)
        advanceUntilIdle()
        assertNull(vm.state.value.map)
        assertEquals(true, vm.state.value.mapFailed)
    }

    @Test fun retryMapReloadsStationTable() = runTest {
        var calls = 0
        val vm = LineMapViewModel({ if (calls++ == 0) error("first fails") else data }, stations, FakeLocationProvider(true, here), Dispatchers.Main)
        advanceUntilIdle()
        vm.retryMap()
        advanceUntilIdle()
        assertEquals(data, vm.state.value.map)
        assertEquals(false, vm.state.value.mapFailed)
    }

    @Test fun locationDeniedOffersSettings() = runTest {
        val vm = vm()
        advanceUntilIdle()
        vm.onLocationDenied()
        assertEquals(Copy.LOCATION_DENIED, vm.state.value.message)
        assertEquals(MessageAction.OPEN_SETTINGS, vm.state.value.messageAction)
        vm.consumeMessage()
        assertNull(vm.state.value.message)
        assertNull(vm.state.value.messageAction)
    }
}
