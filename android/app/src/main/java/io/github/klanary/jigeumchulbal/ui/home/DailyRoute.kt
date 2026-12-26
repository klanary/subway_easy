package io.github.klanary.jigeumchulbal.ui.home

import io.github.klanary.jigeumchulbal.ui.routedetail.RouteFacts
import androidx.compose.foundation.layout.PaddingValues
import io.github.klanary.jigeumchulbal.ui.routes.fastest
import io.github.klanary.jigeumchulbal.ui.common.formatClock
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import io.github.klanary.jigeumchulbal.data.local.FavoriteRouteEntity
import io.github.klanary.jigeumchulbal.data.remote.ApiResult
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.data.repository.RouteRepository
import io.github.klanary.jigeumchulbal.session.waitStartFromRoute
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.routes.toCardUi
import io.github.klanary.jigeumchulbal.ui.theme.ButtonShape
import io.github.klanary.jigeumchulbal.ui.theme.Spacing
import java.time.OffsetDateTime
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update

/** 즐겨찾는 경로의 지금 답. [receivedAt]은 받은 시각이고, [stale]이면 그 뒤로 새로 고치지 못했다. */
data class DailyRoute(val favoriteId: Long, val route: RouteDto, val receivedAt: Long, val stale: Boolean = false)

/**
 * 홈 첫머리의 매일 가는 길. 홈이 보이는 동안 1분마다 다시 찾는다. 새로 고침이 실패하면 아직 떠나지 않은 답은
 * 늦어졌다고 표시해 두고, 보일 답이 없으면 null이라 보통 줄로 보인다.
 */
class DailyRouteViewModel(
    private val routes: RouteRepository,
    private val clock: () -> Long = System::currentTimeMillis,
) : ViewModel() {
    private val _state = MutableStateFlow<DailyRoute?>(null)
    val state: StateFlow<DailyRoute?> = _state.asStateFlow()

    suspend fun follow(favorite: FavoriteRouteEntity) {
        while (true) {
            val trip = favorite.toTrip()
            val result = routes.routes(trip.from!!, trip.to!!, trip.via, null)
            val now = clock()
            _state.update { shown ->
                when (result) {
                    is ApiResult.Ok -> result.value.routes.fastest()?.let { DailyRoute(favorite.id, it, now) }
                    is ApiResult.Err -> shown?.takeIf { it.favoriteId == favorite.id && departsIn(it.route, now) != null }?.copy(stale = true)
                }
            }
            delay(REFRESH_MS)
        }
    }
}

private const val REFRESH_MS = 60_000L

/** 열차가 떠날 때까지: "6분 뒤 출발", 1분 미만은 "곧 출발", 1시간 이상은 "08:05 출발". 시각을 모르거나 이미 떠났으면 null. */
fun departsIn(route: RouteDto, now: Long): String? {
    val at = route.departAt?.let { OffsetDateTime.parse(it).toInstant().toEpochMilli() } ?: return null
    val sec = (at - now).floorDiv(1_000L)
    return when {
        sec < 0 -> null
        sec < 60 -> Copy.DEPARTS_SOON
        sec >= 3_600 -> Copy.leavesAt(formatClock(at))
        else -> Copy.leavesIn(sec / 60)
    }
}

/** 매일 가는 길 카드: 언제 떠나는 열차인지가 가장 크고, 알림은 한 번에 켠다. */
@Composable
internal fun DailyRouteCard(title: String, daily: DailyRoute, now: Long, onOpen: () -> Unit, onAlert: () -> Unit) {
    val ui = daily.route.toCardUi(daily.receivedAt, now)
    OutlinedCard(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(Spacing.l), verticalArrangement = Arrangement.spacedBy(Spacing.s)) {
            Text(title, style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            if (daily.stale) Text(Copy.STALE, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.tertiary)
            val head = departsIn(daily.route, now) ?: ui.totalText
            Text(head, style = MaterialTheme.typography.headlineMedium)
            RouteFacts(daily.route, ui, head)
            val canAlert = waitStartFromRoute(daily.route) != null
            Row(horizontalArrangement = Arrangement.spacedBy(Spacing.s)) {
                OutlinedButton(onClick = onOpen, Modifier.weight(1f).heightIn(min = 48.dp), shape = ButtonShape) { Text(Copy.SEE_TRAINS) }
                Button(
                    onClick = onAlert, Modifier.weight(1.4f).heightIn(min = 48.dp), shape = ButtonShape,
                    contentPadding = PaddingValues(horizontal = Spacing.m),
                    enabled = canAlert,
                ) { Text(Copy.PRE_BOARDING_ALERT) }
            }
            if (!canAlert) Text(Copy.NO_REALTIME_FOR_ROUTE, style = MaterialTheme.typography.bodySmall)
        }
    }
}
