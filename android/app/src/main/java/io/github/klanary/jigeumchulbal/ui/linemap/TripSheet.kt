package io.github.klanary.jigeumchulbal.ui.linemap

import androidx.compose.foundation.layout.size
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.border
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.LocationOn
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.SheetLayout
import io.github.klanary.jigeumchulbal.ui.theme.ButtonShape
import io.github.klanary.jigeumchulbal.ui.theme.Spacing

/** 여정을 고치는 동작. 칸을 누르면 그 칸을 채울 역 검색이 열린다. */
class TripActions(
    val pick: (TripRole) -> Unit = {},
    val swap: () -> Unit = {},
    val removeVia: () -> Unit = {},
    val clear: () -> Unit = {},
)

/** 여정을 고르는 단계: 출발·경유·도착 칸에 정한 역이 차 있다. 빈 칸은 노선도나 검색에서 고른 역으로 채운다. */
@Composable
internal fun ChoosingSheet(trip: TripDraft, hint: String?, actions: TripActions, onSearch: () -> Unit, onUseLocation: () -> Unit) {
    SheetLayout {
        TripSlots(trip, actions)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Spacing.s)) {
            Row(
                Modifier.weight(1f).heightIn(min = 52.dp).background(MaterialTheme.colorScheme.surfaceVariant, ButtonShape)
                    .clickable(role = Role.Button, onClick = onSearch).padding(horizontal = Spacing.m),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(Spacing.s),
            ) {
                Icon(Icons.Filled.Search, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
                Text(Copy.SEARCH_STATION, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            TextButton(onClick = actions.clear) { Text(Copy.CANCEL) }
        }
        if (trip.from == null) {
            TextButton(onClick = onUseLocation) {
                Icon(Icons.Filled.LocationOn, contentDescription = null)
                Text(Copy.FROM_HERE, Modifier.padding(start = Spacing.s))
            }
        }
        Text(
            hint ?: Copy.CHOOSE_STATION,
            style = MaterialTheme.typography.bodyMedium,
            color = if (hint == null || hint == Copy.LOCATING) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.error,
        )
    }
}

/**
 * 출발 → 경유 → 도착. 칸을 누르면 그 칸에 넣을 역을 검색하고, 찬 경유 칸은 X로 비운다. 여정을 고를 때와 경로를 볼 때 같은 모습이다.
 * 좁은 화면에서 글씨를 크게 키우면 위아래로 쌓는다.
 */
@Composable
internal fun TripSlots(trip: TripDraft, actions: TripActions) {
    val slots = listOf(
        Triple(TripRole.FROM, Copy.ORIGIN, trip.from), Triple(TripRole.VIA, Copy.VIA, trip.via), Triple(TripRole.TO, Copy.DEST, trip.to),
    )

    @Composable
    fun Slot(role: TripRole, label: String, station: StationRef?, modifier: Modifier, wide: Boolean) {
        val via = role == TripRole.VIA
        TripSlot(
            label, station, if (via) Copy.ADD_VIA else Copy.PICK_STATION, modifier, wide,
            onRemove = actions.removeVia.takeIf { via && station != null },
        ) { actions.pick(role) }
    }
    if (LocalConfiguration.current.screenWidthDp / LocalDensity.current.fontScale < MIN_ROW_WIDTH) {
        Column(verticalArrangement = Arrangement.spacedBy(Spacing.s)) {
            slots.forEach { (role, label, station) -> Slot(role, label, station, Modifier.fillMaxWidth(), wide = true) }
        }
    } else {
        Row(Modifier.height(IntrinsicSize.Min), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Spacing.xs)) {
            slots.forEachIndexed { i, (role, label, station) ->
                if (i > 0) Text("→", Modifier.clearAndSetSemantics {}, color = MaterialTheme.colorScheme.onSurfaceVariant)
                // 지우기 버튼이 들어가는 칸은 그만큼 넓힌다.
                val width = if (role == TripRole.VIA && station != null) 1.4f else 1f
                Slot(role, label, station, Modifier.weight(width).fillMaxHeight(), wide = false)
            }
        }
    }
}

/** 글씨를 키운 만큼 나눈 화면 너비(dp)가 이보다 좁으면 세 칸이 나란히 들어가지 않는다. */
private const val MIN_ROW_WIDTH = 270

/** 한 칸. 찬 칸은 색을 채우고, 빈 칸([empty])은 테두리만 둔다. 돋보기는 누르면 검색이 열린다는 표시다. [wide]: 한 줄에 이름표와 역을 나란히 둔다. */
@Composable
private fun TripSlot(label: String, station: StationRef?, empty: String, modifier: Modifier, wide: Boolean, onRemove: (() -> Unit)?, onClick: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    val look = if (station == null) Modifier.border(1.dp, colors.outline, ButtonShape) else Modifier.background(colors.primaryContainer, ButtonShape)
    val onColor = if (station == null) colors.onSurfaceVariant else colors.onPrimaryContainer
    Row(modifier.clip(ButtonShape).then(look), verticalAlignment = Alignment.CenterVertically) {
        val name = @Composable {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Spacing.xs)) {
                Icon(Icons.Filled.Search, contentDescription = null, Modifier.size(14.dp), tint = onColor)
                Text(label, style = MaterialTheme.typography.labelMedium, color = onColor)
            }
            Text(
                station?.name ?: empty, style = MaterialTheme.typography.titleMedium, color = onColor,
                textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis,
            )
        }
        val touch = Modifier.weight(1f)
            .clickable(onClickLabel = if (station == null) Copy.PICK_STATION else Copy.CHANGE, role = Role.Button, onClick = onClick)
        if (wide) {
            Row(
                touch.heightIn(min = 52.dp).padding(horizontal = Spacing.m, vertical = Spacing.xs),
                horizontalArrangement = Arrangement.spacedBy(Spacing.m), verticalAlignment = Alignment.CenterVertically,
            ) { name() }
        } else {
            Column(
                touch.fillMaxHeight().heightIn(min = 64.dp).padding(start = Spacing.s, end = if (onRemove == null) Spacing.s else 0.dp, top = Spacing.s, bottom = Spacing.s),
                verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally,
            ) { name() }
        }
        if (onRemove != null) {
            IconButton(onClick = onRemove) { Icon(Icons.Filled.Close, contentDescription = Copy.REMOVE_VIA, Modifier.size(20.dp), tint = onColor) }
        }
    }
}
