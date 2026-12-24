package io.github.klanary.jigeumchulbal.ui.search

import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.Alignment
import androidx.compose.material3.ListItemDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material.icons.filled.Close
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.layout.union
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Arrangement
import io.github.klanary.jigeumchulbal.ui.linemap.TripDraft
import io.github.klanary.jigeumchulbal.ui.common.StarOutlineIcon
import io.github.klanary.jigeumchulbal.data.local.RecentRouteEntity
import androidx.compose.material.icons.filled.Star
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.runtime.setValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import io.github.klanary.jigeumchulbal.ui.theme.ButtonShape
import androidx.compose.ui.graphics.Color
import androidx.compose.material3.TextFieldDefaults
import androidx.compose.material.icons.filled.Search
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextField
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.data.model.toRef
import io.github.klanary.jigeumchulbal.ui.linemap.TripRole
import io.github.klanary.jigeumchulbal.ui.common.ClockIcon
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.LineBadges
import io.github.klanary.jigeumchulbal.ui.common.StateKind
import io.github.klanary.jigeumchulbal.ui.common.StateLoading
import io.github.klanary.jigeumchulbal.ui.common.StateMessage
import io.github.klanary.jigeumchulbal.ui.common.StateSize
import io.github.klanary.jigeumchulbal.ui.common.UiState

/** 홈 시트의 역 검색 단계(재설계 스펙 4.3). [slot]은 고른 역을 넣을 칸이고, 없으면 그 역을 둘러본다. */
@Composable
fun SearchSheet(slot: TripRole?, viewModel: SearchViewModel, onClose: () -> Unit, onPick: (StationRef) -> Unit, onPickRoute: (TripDraft) -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val focus = remember { FocusRequester() }
    LaunchedEffect(Unit) { focus.requestFocus() }
    SearchContent(
        state = state,
        slot = slot,
        onClose = onClose,
        onQueryChange = viewModel::onQueryChange,
        onRetry = viewModel::retry,
        onPick = { viewModel.record(it); onPick(it) },
        focus = focus,
        onToggleFavorite = viewModel::toggleFavorite,
        onPickRoute = { r ->
            // 최근 경로를 누르면 홈 시트가 바로 그 경로를 보인다.
            onPickRoute(
                TripDraft(
                    StationRef(r.fromId, r.fromName),
                    r.viaId.takeIf { it.isNotEmpty() }?.let { StationRef(it, r.viaName) },
                    StationRef(r.toId, r.toName),
                ),
            )
        },
    )
}

/** 역 검색을 그린다(상태만 받는다). 결과가 바뀌어도 시트가 오르내리지 않게 높이를 늘 다 쓴다. */
@Composable
internal fun SearchContent(
    state: SearchUiState,
    slot: TripRole? = null,
    onClose: () -> Unit = {},
    onQueryChange: (String) -> Unit = {},
    onRetry: () -> Unit = {},
    onPick: (StationRef) -> Unit = {},
    focus: FocusRequester = remember { FocusRequester() },
    onToggleFavorite: ((StationRef) -> Unit)? = null,
    onPickRoute: (RecentRouteEntity) -> Unit = {},
) {
    // "역 찾기" ↔ "최근 경로"(수동 검토 2026-11-22)
    var showRoutes by rememberSaveable { mutableStateOf(false) }
    val favoriteIds = state.favorites.map { it.stationId }.toSet()

    @Composable
    fun Star(station: StationRef) {
        val toggle = onToggleFavorite ?: return
        val on = station.id in favoriteIds
        IconButton(onClick = { toggle(station) }) {
            Icon(
                if (on) Icons.Filled.Star else StarOutlineIcon,
                contentDescription = if (on) Copy.REMOVE_FAVORITE_STATION else Copy.ADD_FAVORITE_STATION,
                tint = if (on) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
    // 목록을 내리면 자판을 접어 결과를 더 보인다.
    val list = rememberLazyListState()
    val keyboard = LocalSoftwareKeyboardController.current
    LaunchedEffect(list.isScrollInProgress) { if (list.isScrollInProgress) keyboard?.hide() }
    Column(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.navigationBars.union(WindowInsets.ime))) {
        Row(Modifier.padding(start = 4.dp, end = 16.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onClose) { Icon(Icons.Filled.Close, contentDescription = Copy.CLOSE) }
            // 입력은 이 칸이 바로 들고 있는다: 상태(StateFlow)가 한 박자 늦게 돌아와 덮으면
            // 키보드가 조합 중인 글자가 깨진다("방이"가 조합되지 않음, 수동 검토 2026-11-22).
            var text by rememberSaveable { mutableStateOf(state.query) }
            TextField(
                value = text,
                onValueChange = { text = it; onQueryChange(it) },
                placeholder = { Text(slot?.let { Copy.searchFor(it.label) } ?: Copy.SEARCH_HINT) },
                singleLine = true,
                // 홈 검색 칸과 같은 모양(둥근 회색 칸 + 돋보기, 2차 다듬기 Task 4 합의)
                leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null) },
                shape = ButtonShape,
                colors = TextFieldDefaults.colors(
                    focusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                    unfocusedContainerColor = MaterialTheme.colorScheme.surfaceVariant,
                    focusedIndicatorColor = Color.Transparent,
                    unfocusedIndicatorColor = Color.Transparent,
                ),
                modifier = Modifier.weight(1f).focusRequester(focus),
            )
        }
        // 찾는 중에는 결과에 자리를 준다.
        if (state.query.isBlank()) {
            Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(!showRoutes, { showRoutes = false }, { Text(Copy.FIND_STATION) })
                FilterChip(showRoutes, { showRoutes = true }, { Text(Copy.RECENT_ROUTES) })
            }
        }
        if (showRoutes && state.query.isBlank()) {
            LazyColumn(Modifier.fillMaxSize(), list, contentPadding = PaddingValues(bottom = 16.dp)) {
                if (state.recentRoutes.isEmpty()) {
                    item { StateMessage(StateKind.Empty, Copy.NO_RECENT_ROUTES, StateSize.Inline, null, Modifier.padding(16.dp)) }
                }
                items(state.recentRoutes, key = { "route-${it.id}" }) { r ->
                    ListItem(
                        colors = rowColors(),
                        leadingContent = { Icon(ClockIcon, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant) },
                        headlineContent = { Text(listOf(r.fromName, r.viaName, r.toName).filter { it.isNotEmpty() }.joinToString(" → ")) },
                        modifier = Modifier.clickable { onPickRoute(r) },
                    )
                }
            }
            return@Column
        }
        LazyColumn(Modifier.fillMaxSize(), list, contentPadding = PaddingValues(bottom = 16.dp)) {
            if (state.query.isBlank() && state.favorites.isNotEmpty()) {
                sectionHeader(Copy.FAVORITE_STATIONS)
                items(state.favorites, key = { "fav-${it.stationId}" }) { fav ->
                    val ref = StationRef(fav.stationId, fav.name)
                    ListItem(
                        colors = rowColors(),
                        headlineContent = { Text(fav.name, style = MaterialTheme.typography.titleMedium) },
                        trailingContent = { Star(ref) },
                        modifier = Modifier.clickable { onPick(ref) },
                    )
                }
            }
            if (state.query.isBlank() && state.recents.isEmpty() && state.favorites.isEmpty()) {
                // 처음 화면: 무엇을 입력하면 되는지 알려 준다(Task 5 합의).
                item { StateMessage(StateKind.Empty, Copy.SEARCH_START, StateSize.Inline, null, Modifier.padding(horizontal = 16.dp, vertical = 8.dp)) }
            }
            if (state.recents.isNotEmpty()) {
                sectionHeader(Copy.RECENT_SEARCHES)
                items(state.recents, key = { "recent-${it.id}" }) { recent ->
                    ListItem(
                        colors = rowColors(),
                        leadingContent = { Icon(ClockIcon, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant) },
                        headlineContent = { Text(recent.name, style = MaterialTheme.typography.titleMedium) },
                        trailingContent = { Star(StationRef(recent.stationId, recent.name)) },
                        modifier = Modifier.clickable { onPick(StationRef(recent.stationId, recent.name)) },
                    )
                }
            }
            if (state.query.isNotBlank()) {
                sectionHeader(Copy.STATIONS)
                resultSection(state.stations, onRetry) { stations ->
                    items(stations, key = { "station-${it.id}" }) { station ->
                        ListItem(
                        colors = rowColors(),
                            headlineContent = { Text(station.name, style = MaterialTheme.typography.titleMedium) },
                            supportingContent = { LineBadges(station.lines, modifier = Modifier.padding(top = 4.dp)) },
                            trailingContent = { Star(station.toRef()) },
                            modifier = Modifier.clickable { onPick(station.toRef()) },
                        )
                    }
                }
            }
        }
    }
}

private val TripRole.label: String
    get() = when (this) {
        TripRole.FROM -> Copy.ORIGIN
        TripRole.VIA -> Copy.VIA
        TripRole.TO -> Copy.DEST
    }

private fun LazyListScope.sectionHeader(title: String) {
    item(key = "header-$title") {
        Text(
            text = title,
            style = MaterialTheme.typography.titleSmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(start = 16.dp, top = 16.dp, bottom = 4.dp).semantics { heading() },
        )
    }
}

/** 목록 안의 한 구역이라 전체 화면용 StateContainer 대신 한 줄짜리 상태 표시를 쓴다. */
private fun <T> LazyListScope.resultSection(
    state: UiState<List<T>>,
    onRetry: () -> Unit,
    content: LazyListScope.(List<T>) -> Unit,
) {
    when (state) {
        UiState.Loading -> item { StateLoading(StateSize.Inline, Modifier.padding(horizontal = 16.dp)) }
        UiState.Empty -> item { MessageRow(StateKind.Empty, Copy.NO_RESULTS_HINT, onRetry = null) }
        is UiState.Error -> item { MessageRow(StateKind.Error, state.message, onRetry) }
        UiState.Offline -> item { MessageRow(StateKind.Offline, Copy.OFFLINE, onRetry) }
        is UiState.Content -> content(state.data)
    }
}

@Composable
private fun MessageRow(kind: StateKind, text: String, onRetry: (() -> Unit)?) {
    StateMessage(kind, text, StateSize.Inline, onRetry, Modifier.padding(horizontal = 16.dp))
}

/** 목록 줄의 바탕을 시트와 같게 한다. */
@Composable
private fun rowColors() = ListItemDefaults.colors(containerColor = Color.Transparent)
