package io.github.klanary.jigeumchulbal.ui.routedetail

import io.github.klanary.jigeumchulbal.ui.routes.RouteCardUi
import io.github.klanary.jigeumchulbal.data.remote.continues
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.material.icons.filled.Close
import androidx.compose.foundation.layout.offset
import androidx.compose.material3.HorizontalDivider
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.layout.sizeIn
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.clickable
import androidx.compose.foundation.border
import io.github.klanary.jigeumchulbal.ui.common.SwapIcon
import io.github.klanary.jigeumchulbal.ui.linemap.TripSlots
import io.github.klanary.jigeumchulbal.data.remote.StepDto
import io.github.klanary.jigeumchulbal.ui.home.departsIn
import io.github.klanary.jigeumchulbal.ui.routes.toCardUi
import io.github.klanary.jigeumchulbal.ui.theme.Spacing
import io.github.klanary.jigeumchulbal.ui.common.formatClock
import io.github.klanary.jigeumchulbal.ui.common.StateContainer
import io.github.klanary.jigeumchulbal.ui.common.SheetLayout
import io.github.klanary.jigeumchulbal.ui.linemap.TripActions
import io.github.klanary.jigeumchulbal.ui.linemap.TripDraft
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import io.github.klanary.jigeumchulbal.ui.common.StarOutlineIcon
import androidx.compose.foundation.shape.RoundedCornerShape
import io.github.klanary.jigeumchulbal.ui.common.ClockIcon
import androidx.compose.material.icons.filled.Star
import io.github.klanary.jigeumchulbal.ui.theme.ButtonShape
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import io.github.klanary.jigeumchulbal.data.local.AppSettings
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.data.remote.StepMode
import io.github.klanary.jigeumchulbal.session.SessionEvent
import io.github.klanary.jigeumchulbal.session.hasTransit
import io.github.klanary.jigeumchulbal.session.waitStartFromRoute
import io.github.klanary.jigeumchulbal.session.withoutPaths
import kotlinx.serialization.json.Json
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.basisLabel
import io.github.klanary.jigeumchulbal.ui.common.SwitchRow
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.ui.text.font.FontWeight
import io.github.klanary.jigeumchulbal.ui.common.LineBadge
import io.github.klanary.jigeumchulbal.ui.common.StateSize
import io.github.klanary.jigeumchulbal.ui.common.UiState
import io.github.klanary.jigeumchulbal.ui.common.color
import io.github.klanary.jigeumchulbal.ui.routeedit.RouteFlowState

/** 경로 시트의 동작. */
internal class RouteActions(
    val departNow: () -> Unit = {},
    val pickTime: () -> Unit = {},
    val retry: () -> Unit = {},
    val select: (String) -> Unit = {},
    val toggleFavorite: () -> Unit = {},
    val makeRoutine: (RouteDto) -> Unit = {},
)

/** 열차 고르기 줄의 동작(구간 번호를 받는다). */
internal class TrainPickActions(
    val move: (Int, Int) -> Unit = { _, _ -> },
    val loadLater: (Int) -> Unit = {},
    val filter: (Int, ExpressFilter) -> Unit = { _, _ -> },
    val unpin: (Int) -> Unit = {},
)

/**
 * 출발·도착이 정해진 단계(상태만 받는다): 여정, 출발 시각, 찾은 경로들, 고른 경로의 답과 단계. 알림 버튼은 아래에 고정한다.
 * 알림 시작은 권한·대화상자를 다뤄 [sessionButtons] 자리로 받는다.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun RouteSheet(
    trip: TripDraft,
    state: RouteFlowState,
    now: Long = System.currentTimeMillis(),
    tripActions: TripActions = TripActions(),
    actions: RouteActions = RouteActions(),
    picks: TrainPickActions = TrainPickActions(),
    sessionButtons: @Composable (RouteDto, Boolean) -> Unit = { _, _ -> },
) {
    val route = state.pickedRoute
    // 도보만인 경로는 알림을 걸지 않는다.
    val footer: (@Composable () -> Unit)? = route?.takeIf { it.hasTransit() }?.let { { sessionButtons(it, state.followsTrain) } }
    SheetLayout(footer) {
        // 닫기는 역 패널·검색과 같은 왼쪽 위에 둔다. 여정을 모두 지우고 처음으로 간다.
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = tripActions.clear, Modifier.offset(x = -Spacing.m)) { Icon(Icons.Filled.Close, contentDescription = Copy.CLEAR_TRIP) }
            FlowRow(Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(Spacing.s)) {
                FilterChip(state.departAt == null, actions.departNow, { Text(Copy.SHEET_NOW) })
                FilterChip(state.departAt != null, actions.pickTime, { Text(state.departAt?.let { Copy.leavesAt(formatClock(it.toEpochMilli())) } ?: Copy.SHEET_PICK_TIME) })
            }
            IconButton(onClick = tripActions.swap) { Icon(SwapIcon, contentDescription = Copy.SWAP) }
        }
        TripSlots(trip, tripActions)
        StateContainer(
            state = state.results ?: UiState.Loading,
            onRetry = actions.retry,
            emptyText = if (state.departAt != null) Copy.NO_ROUTES_AT_TIME else Copy.NO_ROUTES_HINT,
            size = StateSize.Inline,
        ) { found ->
            Column(verticalArrangement = Arrangement.spacedBy(Spacing.m)) {
                if (found.routes.size > 1) RouteChoices(found.routes, state.selectedRouteId, actions.select)
                if (route != null) {
                    RouteAnswer(route, state, now, actions)
                    HorizontalDivider()
                    RouteSteps(route, viaName = trip.via?.name) { k ->
                        state.picks.getOrNull(k)?.let {
                            val filter = state.choices.getOrNull(k)?.filter ?: ExpressFilter.ALL
                            TrainPickRow(
                                it.copy(needsMore = it.needsMore && k !in state.exhausted), k, filter,
                                state.loadingMore, k in state.exhausted, failed = k == state.laterFailed, now, picks,
                            )
                        }
                    }
                }
            }
        }
    }
}

/** 찾은 경로가 여럿일 때: 도착 시각, 걸리는 시간, 탈 호선을 카드로 견주어 하나를 고른다. 옆으로 민다. */
@Composable
private fun RouteChoices(routes: List<RouteDto>, selected: String?, onSelect: (String) -> Unit) {
    val colors = MaterialTheme.colorScheme
    Row(Modifier.horizontalScroll(rememberScrollState()).selectableGroup(), horizontalArrangement = Arrangement.spacedBy(Spacing.s)) {
        routes.forEach { route ->
            val ui = remember(route) { route.toCardUi(0, 0) }
            val on = route.id == selected
            val look = if (on) Modifier.background(colors.primaryContainer).border(2.dp, colors.primary, ButtonShape) else Modifier.border(1.dp, colors.outline, ButtonShape)
            Column(
                Modifier.clip(ButtonShape).then(look).selectable(on, role = Role.RadioButton) { onSelect(route.id) }.padding(Spacing.m),
                verticalArrangement = Arrangement.spacedBy(Spacing.xs),
            ) {
                Text(arrivalText(route) ?: ui.totalText, style = MaterialTheme.typography.titleMedium)
                Text("${ui.totalText} · ${ui.transfersText}", style = MaterialTheme.typography.bodySmall, color = colors.onSurfaceVariant)
                Row(horizontalArrangement = Arrangement.spacedBy(Spacing.xs)) { ui.lines.forEach { LineBadge(it) } }
            }
        }
    }
}

/** 고른 경로의 답: 언제 떠나는지가 가장 크고, 그 아래에 도착 시각, 걸리는 시간, 무엇을 몇 분 타는지. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RouteAnswer(route: RouteDto, state: RouteFlowState, now: Long, actions: RouteActions) {
    val ui = route.toCardUi(state.receivedAt ?: now, now)
    val head = departsIn(route, now) ?: ui.totalText
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(head, Modifier.weight(1f), style = MaterialTheme.typography.headlineMedium)
            // 넣은 상태는 채운 별·강조색, 아니면 빈 별(모양과 이름으로도 상태를 알린다)
            IconAction(
                if (state.isFavorite) Icons.Filled.Star else StarOutlineIcon, Copy.FAVORITE_SHORT,
                if (state.isFavorite) Copy.FAVORITE_REMOVE_ACTION else Copy.FAVORITE_ADD_ACTION,
                if (state.isFavorite) MaterialTheme.colorScheme.primary else muted, onClick = actions.toggleFavorite,
            )
            if (route.hasTransit()) IconAction(ClockIcon, Copy.ROUTINE_SHORT, Copy.MAKE_ROUTINE, muted) { actions.makeRoutine(route) }
        }
        RouteFacts(route, ui, head)
    }
}

/** 큰 글([head]) 아래에 붙는 사실: 도착 시각, 걸리는 시간·환승·시각의 출처, 호선마다의 분. 홈 카드와 함께 쓴다. */
@Composable
internal fun RouteFacts(route: RouteDto, ui: RouteCardUi, head: String) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        val leave = route.departAt
        val arrives = arrivalText(route)
        if (leave != null && arrives != null) {
            // 큰 글이 이미 출발 시각이면 되풀이하지 않는다.
            val leaves = Copy.leavesAt(clockTime(leave))
            Text(listOfNotNull(leaves.takeIf { it != head }, arrives).joinToString(" → "), style = MaterialTheme.typography.titleMedium)
        } else {
            ui.boardingText?.let { Text(it, style = MaterialTheme.typography.titleMedium) }
        }
        val sources = subwaySteps(route).mapNotNull { basisLabel(it.source) }.distinct()
        Text((listOf(ui.totalText, ui.transfersText) + sources).joinToString(" · "), style = MaterialTheme.typography.bodyMedium, color = muted)
        FlowRow(
            Modifier.padding(top = Spacing.xs).semantics(mergeDescendants = true) {},
            horizontalArrangement = Arrangement.spacedBy(Spacing.s), verticalArrangement = Arrangement.spacedBy(Spacing.xs),
        ) {
            ui.parts.forEach { (label, minutes) ->
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Spacing.xs)) {
                    if (label in ui.lines) LineBadge(label) else Text(label, style = MaterialTheme.typography.bodySmall, color = muted)
                    Text(Copy.minutes(minutes), style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
}

/** 그림 아래에 짧은 이름을 단 버튼. 화면 읽기는 [description]만 읽는다. */
@Composable
private fun IconAction(icon: ImageVector, label: String, description: String, tint: Color, enabled: Boolean = true, onClick: () -> Unit) {
    val color = if (enabled) tint else MaterialTheme.colorScheme.onSurface.copy(alpha = 0.38f)
    Column(
        Modifier.clip(ButtonShape).clickable(enabled, role = Role.Button, onClick = onClick).sizeIn(minWidth = 56.dp, minHeight = 48.dp).padding(Spacing.xs),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Icon(icon, contentDescription = description, tint = color)
        Text(label, Modifier.clearAndSetSemantics {}, style = MaterialTheme.typography.labelSmall, color = color)
    }
}

/** [출발할 때 알려 주기]이 시작할 일. 첫 탑승역의 열차 정보가 없으면 null이다. */
internal fun waitingStart(route: RouteDto, vibration: Boolean, followsTrain: Boolean): ((AppSettings) -> SessionEvent)? =
    waitStartFromRoute(route)?.let { start ->
        { settings ->
            SessionEvent.StartWaiting(
                start.target, start.mode, route.withoutPaths(), start.travelSec, settings, alightAlerts = vibration,
                chosen = start.chosen.takeIf { followsTrain },
            )
        }
    }

/**
 * [출발할 때 알려 주기](첫 탑승역의 열차 정보가 있을 때만)과 "환승·하차 진동 알림" 스위치(기본 끔). 스위치를 켜면 이미 탄 사람을 위한
 * [하차 알림 시작]도 나온다. 끈 채 시작한 알림은 [탑승했어요]에서 끝난다(재설계 스펙 D2, 4.5).
 */
@Composable
internal fun SessionButtons(route: RouteDto, followsTrain: Boolean, startSession: ((AppSettings) -> SessionEvent) -> Unit) {
    var vibration by rememberSaveable { mutableStateOf(false) }
    val waiting = remember(route, vibration, followsTrain) { waitingStart(route, vibration, followsTrain) }
    Column(Modifier.fillMaxWidth().padding(horizontal = Spacing.l, vertical = Spacing.s), verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        SwitchRow(Copy.VIBRATION_ALERTS, vibration, { vibration = it })
        Row(horizontalArrangement = Arrangement.spacedBy(Spacing.s)) {
            if (vibration) {
                OutlinedButton(
                    onClick = { startSession { settings -> SessionEvent.StartRiding(route.withoutPaths(), settings) } },
                    Modifier.weight(1f).heightIn(min = 52.dp), shape = ButtonShape,
                ) { Text(Copy.START_ALIGHT_ALERT) }
            }
            Button(
                onClick = { waiting?.let(startSession) }, Modifier.weight(1.4f).heightIn(min = 52.dp),
                shape = ButtonShape, enabled = waiting != null, contentPadding = PaddingValues(horizontal = Spacing.m),
            ) { Text(Copy.PRE_BOARDING_ALERT) }
        }
        if (waiting == null) Text(Copy.NO_REALTIME_FOR_ROUTE, style = MaterialTheme.typography.bodySmall)
    }
}

@Composable
private fun RouteSteps(route: RouteDto, viaName: String?, pickRow: @Composable (Int) -> Unit) {
    var subway = 0
    val transfers = route.transfers()
    val rides = subwaySteps(route)
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.m)) {
        route.legs.forEachIndexed { legIndex, leg ->
            if (legIndex > 0) {
                // 여정의 경유 칸과 같은 색이라 어디서 들르는지 바로 짝지어진다.
                Row(
                    Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.primaryContainer, ButtonShape).padding(horizontal = Spacing.m, vertical = Spacing.s),
                    horizontalArrangement = Arrangement.spacedBy(Spacing.s), verticalAlignment = Alignment.CenterVertically,
                ) {
                    val on = MaterialTheme.colorScheme.onPrimaryContainer
                    Text(Copy.VIA, style = MaterialTheme.typography.labelMedium, color = on)
                    viaName?.let { Text(it, style = MaterialTheme.typography.titleMedium, color = on) }
                }
            }
            leg.steps.forEach { step ->
                // 지하철 단계의 구간 번호(열차 고르기 상태의 위치)
                val segment = if (step.mode == StepMode.SUBWAY) subway++ else null
                val stays = segment != null && rides.getOrNull(segment - 1)?.let(step::continues) == true
                val note = if (stays) Copy.SAME_TRAIN else segment?.let(transfers::getOrNull)?.let { transferLine(step, it) }
                StepRow(step, note, segment?.let { { pickRow(it) } })
            }
        }
    }
}

/** 단계 하나. 왼쪽 막대는 그 호선 색이고, 지하철 구간에는 열차 고르기 줄([pickRow])이 붙는다. */
@Composable
private fun StepRow(step: StepDto, transfer: String?, pickRow: (@Composable () -> Unit)?) {
    Row(Modifier.height(IntrinsicSize.Min), horizontalArrangement = Arrangement.spacedBy(Spacing.m)) {
        Box(Modifier.width(4.dp).fillMaxHeight().background(Color(step.color()), RoundedCornerShape(2.dp)))
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Spacing.s)) {
                if (step.mode == StepMode.SUBWAY) step.lineName?.let { LineBadge(it) }
                Text(stepHead(step), style = MaterialTheme.typography.titleMedium)
            }
            stepDetail(step)?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            step.guidance.takeIf { shouldShowGuidance(step) }?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
            pickRow?.invoke()
            // 환승역에서 타고 온 열차가 도착한 뒤 출발하는 열차 두 대
            transfer?.let { Text(it, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall) }
        }
    }
}

/**
 * 구간 하나의 열차 고르기(열차 고르기 설계 §5.3):
 * [◀ 이전] 08:05 출발 → 08:09 도착 · 5301 [다음 ▶], 급행과 일반이 함께 다니면 전체/급행/일반,
 * 고정했으면 📌 고정됨 [고정 풀기], 어긋나면 ⚠ 경고, 맞는 열차가 없으면 더 늦은 열차 불러오기.
 */
@Composable
private fun TrainPickRow(
    pick: PickedSegment,
    k: Int,
    current: ExpressFilter,
    loadingMore: Boolean,
    exhausted: Boolean,
    failed: Boolean,
    now: Long,
    actions: TrainPickActions,
) {
    Column {
        // 열차 고르기 줄(Task 7 합의): 아이콘 버튼, 가운데 시각을 크게, 번호·급행·떠남은 작게.
        Row(verticalAlignment = Alignment.CenterVertically) {
            val tint = MaterialTheme.colorScheme.primary
            IconAction(Icons.AutoMirrored.Filled.KeyboardArrowLeft, Copy.PREV_SHORT, Copy.PREV_TRAIN, tint, enabled = pick.canPrev) { actions.move(k, -1) }
            // 이미 떠난 열차는 흐리게(고르면 알림이 바로 "놓쳤어요"가 된다)
            val train = pick.train
            val departed = train?.let { isDeparted(it, now) } == true
            Column(Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally) {
                Text(
                    train?.let { pickTimes(it) } ?: Copy.NO_LATER_TRAIN,
                    color = if (departed) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.primary,
                    style = if (train != null) MaterialTheme.typography.titleMedium else MaterialTheme.typography.bodyMedium,
                    fontWeight = if (train != null) FontWeight.Bold else null,
                )
                val meta = listOfNotNull(train?.let { pickMeta(it) }?.takeIf { it.isNotEmpty() }, Copy.DEPARTED.takeIf { departed })
                if (meta.isNotEmpty()) Text(meta.joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            IconAction(
                Icons.AutoMirrored.Filled.KeyboardArrowRight, Copy.NEXT_SHORT, Copy.NEXT_TRAIN, tint,
                enabled = pick.canNext || (pick.needsMore && !loadingMore),
            ) { if (pick.canNext) actions.move(k, 1) else actions.loadLater(k) }
        }
        if (pick.hasExpress && pick.hasLocal) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf(ExpressFilter.ALL to Copy.FILTER_ALL, ExpressFilter.EXPRESS to Copy.FILTER_EXPRESS, ExpressFilter.LOCAL to Copy.FILTER_LOCAL)
                    .forEach { (filter, label) ->
                        FilterChip(selected = current == filter, onClick = { actions.filter(k, filter) }, label = { Text(label) })
                    }
            }
        }
        if (pick.pinned) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(Copy.PINNED, style = MaterialTheme.typography.bodySmall)
                TextButton(onClick = { actions.unpin(k) }) { Text(Copy.UNPIN) }
            }
        }
        pick.warning?.let {
            Text("⚠ $it", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        }
        if (failed) Text(Copy.LATER_FAILED, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
        // 더 불러와도 새 열차가 없었다: 마지막 열차(최종 리뷰 #4)
        if (exhausted && pick.train != null && !pick.canNext) {
            Text(Copy.NO_LATER_TRAIN, style = MaterialTheme.typography.bodySmall)
        }
        if (pick.train == null && pick.needsMore) {
            TextButton(enabled = !loadingMore, onClick = { actions.loadLater(k) }) { Text(Copy.LOAD_LATER) }
        }
    }
}

private val routeJsonFormat = Json { encodeDefaults = false }

/** 루틴에 저장할 경로: 지도 좌표(path)를 뺀 JSON. */
internal fun routeJson(route: RouteDto): String = routeJsonFormat.encodeToString(route.withoutPaths())
