package io.github.klanary.jigeumchulbal.ui.linemap

import kotlinx.coroutines.launch
import kotlin.math.abs
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.Orientation
import androidx.compose.foundation.gestures.draggable
import androidx.compose.foundation.gestures.rememberDraggableState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.paneTitle
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import io.github.klanary.jigeumchulbal.ui.common.Copy

/**
 * 노선도 아래에 늘 있는 시트 한 장. 단계가 바뀌면 내용과 높이만 바뀐다. [maxFraction]보다 길면 안에서 스크롤하고,
 * 손잡이를 누르거나 시트에서 스크롤하지 않는 곳을 끌면 화면 거의 전체로 펼쳐진다. 끄는 동안 손가락을 따라간다.
 * [onDismiss]가 있으면 접힌 시트를 아래로 끌어 닫는다. 펼칠 것도 닫을 것도 없으면 손잡이를 보이지 않는다.
 * [title]은 단계가 바뀔 때 화면 읽기 프로그램이 읽는다. [floating]: 역에서 나오는 중이라 아직 화면 아래에 닿지 않았다.
 */
@Composable
internal fun HomeSheet(
    title: String,
    maxFraction: Float,
    modifier: Modifier = Modifier,
    floating: Boolean = false,
    onDismiss: (() -> Unit)? = null,
    content: @Composable () -> Unit,
) {
    val density = LocalDensity.current
    val screen = with(density) { LocalConfiguration.current.screenHeightDp.dp.toPx() }
    val collapsed = screen * maxFraction
    var expanded by rememberSaveable(title) { mutableStateOf(false) }
    val target = if (expanded) screen * EXPANDED_FRACTION else collapsed
    val limit = remember { Animatable(target) } // 시트가 가질 수 있는 높이
    val pulled = remember { Animatable(0f) } // 접힌 시트를 아래로 끌어내린 만큼
    var height by remember { mutableIntStateOf(0) }
    var dragging by remember { mutableStateOf(false) }
    var moved by remember { mutableFloatStateOf(0f) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(target) { if (!dragging) limit.animateTo(target) }

    val canExpand = expanded || height >= collapsed.toInt()
    val drag = rememberDraggableState { delta ->
        moved += delta
        scope.launch {
            val grown = limit.value - delta
            val lowered = pulled.value + delta
            when {
                pulled.value > 0f -> pulled.snapTo(lowered.coerceAtLeast(0f))
                grown < collapsed && onDismiss != null -> {
                    limit.snapTo(collapsed)
                    pulled.snapTo(collapsed - grown)
                }
                canExpand -> limit.snapTo(grown.coerceIn(collapsed, screen * EXPANDED_FRACTION))
            }
        }
    }
    Surface(
        modifier.graphicsLayer { translationY = pulled.value }
            .fillMaxWidth().heightIn(max = with(density) { limit.value.toDp() })
            .onSizeChanged { height = it.height }
            .semantics { paneTitle = title },
        shape = if (floating) RoundedCornerShape(20.dp) else RoundedCornerShape(topStart = 20.dp, topEnd = 20.dp),
        shadowElevation = 8.dp,
    ) {
        // 끌거나 펼치는 동안에는 높이를 이미 직접 움직인다. 내용이 바뀔 때만 여기서 부드럽게 바꾼다.
        val resizing = dragging || limit.isRunning
        Column(
            (if (resizing) Modifier else Modifier.animateContentSize()).draggable(
                drag, Orientation.Vertical,
                enabled = canExpand || onDismiss != null,
                onDragStarted = {
                    dragging = true
                    moved = 0f
                    // 내용이 짧아 끝까지 안 펼쳐졌으면 지금 높이에서 시작한다. 그래야 끌자마자 움직인다.
                    limit.snapTo(limit.value.coerceAtMost(height.toFloat()).coerceAtLeast(collapsed))
                },
                onDragStopped = { velocity ->
                    dragging = false
                    val flick = with(density) { FLICK_PER_SECOND.toPx() }
                    val far = with(density) { SWIPE_DISTANCE.toPx() }
                    val direction = if (abs(velocity) > flick) velocity else moved.takeIf { abs(it) > far } ?: 0f
                    if (pulled.value > 0f) {
                        if (direction > 0f) onDismiss?.invoke() else pulled.animateTo(0f)
                    } else {
                        if (direction != 0f) expanded = direction < 0f && canExpand
                        limit.animateTo(if (expanded) screen * EXPANDED_FRACTION else collapsed)
                    }
                },
            ),
        ) {
            Box(
                Modifier.fillMaxWidth().height(HANDLE_HEIGHT).then(
                    if (!canExpand) Modifier
                    else Modifier.clickable(null, indication = null, role = Role.Button) { expanded = !expanded }
                        .semantics { contentDescription = if (expanded) Copy.COLLAPSE else Copy.EXPAND },
                ),
                contentAlignment = Alignment.Center,
            ) {
                if (canExpand || onDismiss != null) {
                    Box(Modifier.size(width = 36.dp, height = 4.dp).background(MaterialTheme.colorScheme.outline, RoundedCornerShape(2.dp)))
                }
            }
            content()
        }
    }
}

private const val EXPANDED_FRACTION = 0.9f
private val HANDLE_HEIGHT = 24.dp
private val SWIPE_DISTANCE = 48.dp
private val FLICK_PER_SECOND = 400.dp
