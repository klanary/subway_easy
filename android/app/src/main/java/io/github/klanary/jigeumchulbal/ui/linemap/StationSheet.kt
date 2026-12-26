package io.github.klanary.jigeumchulbal.ui.linemap

import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material.icons.filled.Close
import io.github.klanary.jigeumchulbal.ui.common.StarOutlineIcon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Icon
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.Icons
import io.github.klanary.jigeumchulbal.ui.common.lineColor
import androidx.compose.runtime.setValue
import androidx.compose.runtime.remember
import io.github.klanary.jigeumchulbal.ui.common.InlineTimeWheels
import androidx.compose.runtime.mutableStateOf
import io.github.klanary.jigeumchulbal.ui.theme.ButtonShape
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.Alignment
import androidx.compose.ui.graphics.Color
import io.github.klanary.jigeumchulbal.ui.common.StaleNotice
import io.github.klanary.jigeumchulbal.ui.common.StateKind
import io.github.klanary.jigeumchulbal.ui.common.StateLoading
import io.github.klanary.jigeumchulbal.ui.common.StateMessage
import io.github.klanary.jigeumchulbal.ui.common.StateSize
import io.github.klanary.jigeumchulbal.ui.common.LineBadge
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.UiState
import io.github.klanary.jigeumchulbal.ui.common.appViewModel
import io.github.klanary.jigeumchulbal.ui.common.pickedTime
import java.time.LocalTime

/**
 * 역 시트(재설계 스펙 4.2): 역 이름·호선, 방향별 다음 열차, 시각 버튼, [출발로] [도착으로] [경유로].
 * [draft]로 어느 버튼을 누를 수 있는지 정한다(같은 역은 두 역할을 못 한다, 경유는 출발·도착 뒤에만).
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun StationSheet(
    stationId: String,
    draft: TripDraft,
    onRole: (TripRole, StationRef) -> Unit,
    onDismiss: () -> Unit,
) {
    val viewModel = appViewModel(key = "sheet-$stationId") {
        StationSheetViewModel(stationId, it.stationRepository, favorites = it.favoriteStationRepository)
    }
    val favorite by viewModel.isFavorite.collectAsStateWithLifecycle()
    val state by viewModel.state.collectAsStateWithLifecycle()
    val lines by viewModel.lines.collectAsStateWithLifecycle()
    val lifecycleOwner = LocalLifecycleOwner.current
    LaunchedEffect(viewModel, lifecycleOwner) {
        lifecycleOwner.repeatOnLifecycle(Lifecycle.State.STARTED) { viewModel.runAutoRefresh() }
    }
    val station = StationRef(stationId, stationName(stationId))
    StationSheetContent(
        stationId = stationId,
        state = state,
        lines = lines,
        draft = draft,
        onRole = { role -> onRole(role, station) },
        onRetry = viewModel::retry,
        onTime = { viewModel.select(it) },
        onPickTime = { h, m -> viewModel.select(SheetTime.CUSTOM, pickedTime(h, m)) },
        onDismiss = onDismiss,
        isFavorite = favorite,
        onToggleFavorite = viewModel::toggleFavorite,
    )
}

/**
 * 역 시트 안쪽을 그린다(상태만 받는다). 시트 틀·ViewModel·시각 고르기 대화상자는 [StationSheet]가 잇는다.
 * 화면 다듬기 Task 4 합의: 호선 색 배지 아래 방향을 묶고, 첫 열차의 남은 시간을 크게, 막차·급행·근거는 작은 표식.
 */

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun StationSheetContent(
    stationId: String,
    state: UiState<StationSheetUi>,
    draft: TripDraft,
    lines: List<String> = (state as? UiState.Content)?.data?.lines.orEmpty(),
    onRole: (TripRole) -> Unit = {},
    onTime: (SheetTime) -> Unit = {},
    onPickTime: (hour: Int, minute: Int) -> Unit = { _, _ -> },
    nowTime: () -> LocalTime = { LocalTime.now(java.time.ZoneId.of("Asia/Seoul")) }, // 열차 시각은 늘 서울 시각
    onRetry: () -> Unit = {},
    onDismiss: () -> Unit = {},
    isFavorite: Boolean = false,
    onToggleFavorite: (() -> Unit)? = null,
) {
    val station = StationRef(stationId, stationName(stationId))
    val content = (state as? UiState.Content)?.data
    val time = content?.time ?: SheetTime.NOW
    Column(Modifier.fillMaxWidth().navigationBarsPadding()) {
        // 닫기 · 역 이름 · 호선 · 별. 내용을 내려도 그대로 있고, 이 줄을 잡고 시트를 끌 수 있다.
        // 호선이 많은 역·큰 글꼴에서는 넘치는 것만 다음 줄로 간다.
        Row(Modifier.padding(start = 4.dp, end = 16.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onDismiss) { Icon(Icons.Filled.Close, contentDescription = Copy.CLOSE) }
            FlowRow(
                Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp), itemVerticalAlignment = Alignment.CenterVertically,
            ) {
                Text(stationName(stationId), style = MaterialTheme.typography.headlineSmall, modifier = Modifier.padding(end = 4.dp))
                lines.forEach { LineBadge(it) }
            }
            if (onToggleFavorite != null) {
                IconButton(onClick = onToggleFavorite) {
                    Icon(
                        if (isFavorite) Icons.Filled.Star else StarOutlineIcon,
                        contentDescription = if (isFavorite) Copy.REMOVE_FAVORITE_STATION else Copy.ADD_FAVORITE_STATION,
                        tint = if (isFavorite) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
        // 열차 줄이 많으면 스크롤한다(2026-11-12 실기기).
        Column(
            Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState()).padding(horizontal = 16.dp).padding(bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { onRole(TripRole.FROM) }, shape = ButtonShape, enabled = draft.canSet(TripRole.FROM, station)) {
                    Text(Copy.AS_FROM)
                }
                // 출발로 · 경유로 · 도착으로(경유는 언제든 고를 수 있다, 수동 검토 2026-11-22)
                OutlinedButton(onClick = { onRole(TripRole.VIA) }, shape = ButtonShape, enabled = draft.canSet(TripRole.VIA, station)) {
                    Text(Copy.AS_VIA)
                }
                Button(onClick = { onRole(TripRole.TO) }, shape = ButtonShape, enabled = draft.canSet(TripRole.TO, station)) {
                    Text(Copy.AS_TO)
                }
            }
            // 시각(수동 검토 2026-11-22): [지금] [시각 선택]. 시각 선택을 누르면 이 자리에서 오전·오후·시·분 휠이 열리고,
            // [적용]을 눌러야 그 시각으로 다시 불러온다(스크롤하다 휠을 건드려도 바뀌지 않게).
            var picking by remember { mutableStateOf(false) }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(time == SheetTime.NOW, { picking = false; onTime(SheetTime.NOW) }, { Text(Copy.SHEET_NOW) })
                val picked = content?.customLabel?.takeIf { time == SheetTime.CUSTOM }
                FilterChip(time == SheetTime.CUSTOM || picking, { picking = !picking }, { Text(picked?.let { "$it ${Copy.SHEET_AT}" } ?: Copy.SHEET_PICK_TIME) })
            }
            if (picking) {
                val start = remember { content?.customLabel?.takeIf { time == SheetTime.CUSTOM }?.let(LocalTime::parse) ?: nowTime() }
                var chosen by remember { mutableStateOf(start.hour to start.minute) }
                Row(
                    Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.surfaceVariant, ButtonShape).padding(horizontal = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    InlineTimeWheels(start.hour, start.minute, onChange = { h, m -> chosen = h to m }, Modifier.weight(1f))
                    Column(horizontalAlignment = Alignment.End) {
                        Button(onClick = { picking = false; onPickTime(chosen.first, chosen.second) }, shape = ButtonShape) { Text(Copy.APPLY) }
                        TextButton(onClick = { picking = false }) { Text(Copy.CANCEL) }
                    }
                }
            }
            when (state) {
                UiState.Loading -> StateLoading(StateSize.Inline)
                is UiState.Content -> {
                    if (state.stale) StaleNotice(onRetry)
                    SheetTrains(state.data, onRetry)
                }
                is UiState.Error -> StateMessage(
                    if (state.message == Copy.NO_TRAIN_INFO) StateKind.Empty else StateKind.Error,
                    state.message,
                    StateSize.Inline,
                    onRetry,
                )
                UiState.Offline -> StateMessage(StateKind.Offline, Copy.OFFLINE, StateSize.Inline, onRetry)
                UiState.Empty -> StateMessage(StateKind.Empty, Copy.NO_TRAIN_INFO, StateSize.Inline, onRetry = null)
            }
        }
    }
}

/** 근거를 알리는 작은 표식: [시간표] [위치 계산]. */
@Composable
private fun Tag(text: String, color: Color) {
    Text(
        text,
        color = color,
        style = MaterialTheme.typography.labelSmall,
        modifier = Modifier.border(1.dp, color, RoundedCornerShape(4.dp)).padding(horizontal = 4.dp, vertical = 1.dp),
    )
}

/** 열차의 속성: [급행] [막차]. 골라 타는 데 쓰이므로 근거 표식보다 눈에 띄게 색을 채운다. */
@Composable
private fun TrainMark(text: String, color: Color, onColor: Color) {
    Text(
        text,
        color = onColor,
        style = MaterialTheme.typography.labelMedium,
        modifier = Modifier.background(color, RoundedCornerShape(4.dp)).padding(horizontal = 6.dp, vertical = 2.dp),
    )
}

@Composable
private fun SheetTrains(ui: StationSheetUi, onRetry: () -> Unit) {
    // 호선별로 묶는다(서버가 주는 순서에서 처음 나온 호선 순서대로).
    val byLine = ui.groups.groupBy { it.line }
    Column(verticalArrangement = Arrangement.spacedBy(16.dp)) {
        byLine.forEach { (line, groups) ->
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                LineBadge(line)
                groups.forEach { DirectionRow(it, ui.name) }
            }
        }
        ui.failedLines.forEach { line ->
            Column {
                LineBadge(line)
                StateMessage(StateKind.Error, Copy.LINE_FAILED, StateSize.Inline, onRetry)
            }
        }
        (ui.linesWithoutTrains.map { it to Copy.NO_LATER_TRAIN } + ui.unsupportedLines.map { it to Copy.UNSUPPORTED_LINE })
            .forEach { (line, message) ->
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    LineBadge(line)
                    Text(message, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
    }
}

@Composable
private fun DirectionRow(group: DirectionTrains, here: String) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(Modifier.padding(start = 4.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            val head = listOfNotNull(group.direction, group.towards?.let(Copy::towards)).joinToString(" · ")
            Text(head, style = MaterialTheme.typography.labelLarge, color = muted)
            group.basis?.let { Tag(it, MaterialTheme.colorScheme.tertiary) }
        }
        // 이전역·이번 역·다음역과 다가오는 열차(수동 검토 2026-11-22)
        if (group.prevStation != null || group.nextStation != null) {
            TrainTrack(
                group.prevStation, here, group.nextStation, group.progress, group.farAway,
                Color(lineColor(group.line)), Modifier.padding(top = 2.dp, bottom = 6.dp),
            )
        }
        group.trains.forEachIndexed { i, train ->
            if (i > 0) HorizontalDivider()
            TrainRow(train, order = i, basis = train.basis.takeIf { it != group.basis }) // 방향 줄에 있는 표식은 되풀이하지 않는다
        }
    }
}

/**
 * 열차 한 대. 왼쪽은 어떤 열차인지(행선지, 급행·막차, 도착 시각), 오른쪽 끝은 언제인지. 한 방향이라도 행선지가 갈리므로
 * (5호선 하남검단산행·마천행) 다음 열차도 이번 열차와 똑같이 보인다. 글씨를 크게 키우면 위아래로 쌓는다.
 */
@Composable
private fun TrainRow(train: TrainLine, order: Int, basis: String?) {
    val time = @Composable {
        Text(train.time, style = if (order == 0) MaterialTheme.typography.headlineMedium else MaterialTheme.typography.titleLarge)
    }
    val row = Modifier.fillMaxWidth().padding(vertical = 8.dp).semantics(mergeDescendants = true) {}
    if (LocalDensity.current.fontScale >= STACK_FONT_SCALE) {
        Column(row, verticalArrangement = Arrangement.spacedBy(2.dp)) {
            WhichTrain(train, order, basis)
            time()
        }
    } else {
        Row(row, horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
            WhichTrain(train, order, basis, Modifier.weight(1f))
            time()
        }
    }
}

private const val STACK_FONT_SCALE = 1.5f

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun WhichTrain(train: TrainLine, order: Int, basis: String?, modifier: Modifier = Modifier) {
    val colors = MaterialTheme.colorScheme
    // 글씨를 키우면 표식을 다음 줄로 넘긴다(한 줄에 두면 막차·급행이 잘렸다).
    Column(modifier, verticalArrangement = Arrangement.spacedBy(2.dp)) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), itemVerticalAlignment = Alignment.CenterVertically) {
            train.destination?.let { Text(Copy.boundFor(it), style = MaterialTheme.typography.titleMedium) }
            if (train.isExpress) TrainMark(Copy.EXPRESS, colors.primary, colors.onPrimary)
            if (train.isLast) TrainMark(Copy.LAST_TRAIN, colors.error, colors.onError)
        }
        // 시각을 고른 목록은 시각이 이미 오른쪽에 크게 있고 여러 대라, 몇 번째인지 적지 않는다.
        val detail = if (train.clock) null else listOfNotNull(
            // 셋째부터는 갈라지는 다른 행선지의 첫 열차라 바로 다음 열차가 아니다.
            when (order) { 0 -> Copy.THIS_TRAIN; 1 -> Copy.NEXT_TRAIN; else -> null }, train.arriveAt?.let { "$it ${Copy.ARRIVES}" },
        ).joinToString(" · ")
        if (detail != null || basis != null) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), itemVerticalAlignment = Alignment.CenterVertically) {
                detail?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = colors.onSurfaceVariant) }
                basis?.let { Tag(it, colors.tertiary) }
            }
        }
    }
}
