package io.github.klanary.jigeumchulbal.ui.common

import io.github.klanary.jigeumchulbal.data.remote.ApiError
import io.github.klanary.jigeumchulbal.data.remote.ApiResult
import org.junit.Assert.assertEquals
import org.junit.Test

class UiStateTest {
    @Test fun okEmptyIsEmpty() =
        assertEquals(UiState.Empty, ApiResult.Ok(emptyList<Int>()).toUiState(isEmpty = { it.isEmpty() }))

    @Test fun okStaleIsStaleContent() =
        assertEquals(UiState.Content(listOf(1), stale = true), ApiResult.Ok(listOf(1)).toUiState(isStale = { true }))

    @Test fun offlineMapsToOffline() =
        assertEquals(UiState.Offline, ApiResult.Err(ApiError.Offline).toUiState<Int>())

    @Test fun serverMessageShownAsIs() =
        assertEquals(
            UiState.Error("지하철로 갈 수 있는 경로가 없어요."),
            ApiResult.Err(ApiError.Server("NO_ROUTE", "NO_SUBWAY", "지하철로 갈 수 있는 경로가 없어요.")).toUiState<Int>(),
        )

    @Test fun networkErrorUsesCopy() =
        assertEquals(UiState.Error(Copy.NETWORK_ERROR), ApiResult.Err(ApiError.Network).toUiState<Int>())
}
