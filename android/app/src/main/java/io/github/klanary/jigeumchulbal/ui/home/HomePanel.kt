package io.github.klanary.jigeumchulbal.ui.home

import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import io.github.klanary.jigeumchulbal.routine.ownName
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.ui.common.SheetLayout
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.LocationOn
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Star
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.klanary.jigeumchulbal.data.local.FavoriteRouteEntity
import io.github.klanary.jigeumchulbal.routine.RoutineEntity
import io.github.klanary.jigeumchulbal.routine.minuteLabel
import io.github.klanary.jigeumchulbal.ui.common.ClockIcon
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.StateKind
import io.github.klanary.jigeumchulbal.ui.common.StateMessage
import io.github.klanary.jigeumchulbal.ui.common.StateSize
import io.github.klanary.jigeumchulbal.ui.theme.ButtonShape
import io.github.klanary.jigeumchulbal.ui.theme.Spacing

/**
 * 홈 시트의 처음 단계(한 손 배치): 검색과 현재 위치, 가장 자주 가는 경로의 지금 답([daily]), 오늘 루틴, 자주 가는 경로.
 */
@Composable
internal fun HomePanel(
    todayRoutines: List<RoutineEntity>,
    favorites: List<FavoriteRouteEntity>,
    onSearch: () -> Unit = {},
    onLocate: () -> Unit = {},
    onRoutine: (RoutineEntity) -> Unit = {},
    onAllRoutines: () -> Unit = {},
    onFavorite: (FavoriteRouteEntity) -> Unit = {},
    daily: DailyRoute? = null,
    now: Long = System.currentTimeMillis(),
    onDailyAlert: (RouteDto) -> Unit = {},
) {
    SheetLayout {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Spacing.s)) {
            SearchField(onSearch, Modifier.weight(1f))
            FilledTonalIconButton(onClick = onLocate, modifier = Modifier.size(52.dp), shape = ButtonShape) {
                Icon(Icons.Filled.LocationOn, contentDescription = Copy.LOCATE)
            }
        }
        val answered = favorites.firstOrNull { it.id == daily?.favoriteId }
        if (daily != null && answered != null) {
            DailyRouteCard("${Copy.FAVORITE_ROUTES} · ${favoriteRouteTitle(answered)}", daily, now, { onFavorite(answered) }) { onDailyAlert(daily.route) }
        }
        if (todayRoutines.isEmpty() && favorites.isEmpty()) {
            StateMessage(StateKind.Empty, Copy.HOME_EMPTY_HINT, StateSize.Inline, onRetry = null)
        }
        if (todayRoutines.isNotEmpty()) {
            PanelSection(Copy.TODAY_ROUTINES) {
                todayRoutines.forEach { PanelRow(ClockIcon, "${minuteLabel(it.minuteOfDay)} ${it.title}", it.ownName) { onRoutine(it) } }
            }
        }
        val rest = favorites.filter { it != answered }
        if (rest.isNotEmpty()) {
            PanelSection(Copy.FAVORITE_ROUTES) {
                rest.forEach { PanelRow(Icons.Filled.Star, favoriteRouteTitle(it)) { onFavorite(it) } }
            }
        }
        TextButton(onClick = onAllRoutines) { Text(Copy.ALL_ROUTINES) }
    }
}

@Composable
private fun PanelSection(title: String, rows: @Composable () -> Unit) {
    Column {
        Text(title, Modifier.semantics { heading() }, style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        rows()
    }
}

/** "출발 → 도착", 경유지가 있으면 "출발 → 경유 → 도착". */
fun favoriteRouteTitle(route: FavoriteRouteEntity): String =
    listOfNotNull(route.fromName, route.viaName, route.toName).joinToString(" → ")

/** 검색 칸처럼 보이는 버튼: 누르면 역 검색이 열린다. */
@Composable
private fun SearchField(onSearch: () -> Unit, modifier: Modifier = Modifier) {
    Row(
        modifier.heightIn(min = 52.dp).clip(ButtonShape).background(MaterialTheme.colorScheme.surfaceVariant)
            .clickable(role = Role.Button, onClick = onSearch).padding(horizontal = Spacing.m),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Spacing.s),
    ) {
        Icon(Icons.Filled.Search, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(Copy.SEARCH_BAR, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

@Composable
private fun PanelRow(icon: ImageVector, text: String, note: String? = null, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable(onClick = onClick).padding(vertical = Spacing.s),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Spacing.m),
    ) {
        Icon(icon, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.size(20.dp))
        Column(Modifier.weight(1f)) {
            Text(text, style = MaterialTheme.typography.bodyLarge, maxLines = 2, overflow = TextOverflow.Ellipsis)
            note?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis) }
        }
        Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
