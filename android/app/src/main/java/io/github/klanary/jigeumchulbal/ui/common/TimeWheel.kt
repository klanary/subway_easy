package io.github.klanary.jigeumchulbal.ui.common

import androidx.compose.foundation.gestures.snapping.rememberSnapFlingBehavior
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.setProgress
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.Dp
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

private val ROW = 48.dp

/**
 * 시각 고르기(수동 검토 2026-11-22): 지금 시각에서 시작해 시·분을 위아래로 굴려 맞춘다.
 * 가운데 줄이 고른 값이다.
 */
@Composable
fun TimeWheelDialog(initialHour: Int, initialMinute: Int, onConfirm: (hour: Int, minute: Int) -> Unit, onDismiss: () -> Unit) {
    var hour by remember { mutableIntStateOf(initialHour) }
    var minute by remember { mutableIntStateOf(initialMinute) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(Copy.PICK_TIME_TITLE) },
        text = {
            // 오전·오후 + 12시간(12, 1~11시) 휠: 역 시트와 같은 방식(수동 검토 2026-11-22)
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.Center) {
                InlineTimeWheels(initialHour, initialMinute, onChange = { h, m -> hour = h; minute = m })
            }
        },
        confirmButton = { TextButton(onClick = { onConfirm(hour, minute) }) { Text(Copy.OK) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text(Copy.CANCEL) } },
    )
}

/**
 * 화면 안 시각 휠(수동 검토 2026-11-22): 오전·오후, 시(12시간), 분을 위아래로 굴린다.
 * 처음에는 [initialHour]:[initialMinute](0~23시)에서 시작하고, 바뀔 때마다 [onChange]로 24시간 값을 넘긴다.
 * 고른 값을 실제로 쓰는 건 부르는 쪽의 [적용] 버튼이다(굴리기만으로 다시 불러오지 않는다).
 */
@Composable
fun InlineTimeWheels(initialHour: Int, initialMinute: Int, onChange: (hour: Int, minute: Int) -> Unit, modifier: Modifier = Modifier) {
    var pm by remember { mutableIntStateOf(if (initialHour >= 12) 1 else 0) }
    var hour12 by remember { mutableIntStateOf(initialHour % 12) }
    var minute by remember { mutableIntStateOf(initialMinute) }
    val hour = hour12 + pm * 12
    LaunchedEffect(hour, minute) { onChange(hour, minute) }
    Row(modifier, verticalAlignment = Alignment.CenterVertically) {
        Wheel(Copy.AM_PM, listOf(Copy.AM, Copy.PM), pm, { pm = it }, "inline-ampm", INLINE_ROW, 56.dp, MaterialTheme.typography.titleMedium)
        Wheel(Copy.HOUR, List(12) { if (it == 0) "12" else "$it" }, hour12, { hour12 = it }, "inline-hour", INLINE_ROW, 44.dp, MaterialTheme.typography.titleMedium)
        Text(":", style = MaterialTheme.typography.titleMedium)
        Wheel(Copy.MINUTE, List(60) { "%02d".format(it) }, initialMinute, { minute = it }, "inline-minute", INLINE_ROW, 44.dp, MaterialTheme.typography.titleMedium)
    }
}

private val INLINE_ROW = 36.dp

@Composable
private fun Wheel(
    name: String,
    labels: List<String>,
    initial: Int,
    onSelected: (Int) -> Unit,
    tag: String,
    row: Dp = ROW,
    width: Dp = 72.dp,
    bigStyle: TextStyle = MaterialTheme.typography.headlineMedium,
) {
    val count = labels.size
    val state = rememberLazyListState(initialFirstVisibleItemIndex = initial)
    val rowPx = with(LocalDensity.current) { row.toPx() }
    // 위아래 여백이 한 줄씩이라 맨 위에 보이는 줄이 곧 가운데 줄이다.
    val centered by remember {
        derivedStateOf { state.firstVisibleItemIndex + if (state.firstVisibleItemScrollOffset > rowPx / 2) 1 else 0 }
    }
    LaunchedEffect(centered) { onSelected(centered.coerceIn(0, count - 1)) }
    val scope = rememberCoroutineScope()
    LazyColumn(
        // 화면 읽기에는 값 하나를 가진 막대로 보인다: "시, 8"이라고 읽고 위아래로 쓸어 한 칸씩 바꾼다.
        Modifier.width(width).height(row * 3).testTag(tag).semantics {
            contentDescription = name
            stateDescription = labels[centered.coerceIn(0, count - 1)]
            progressBarRangeInfo = ProgressBarRangeInfo(centered.toFloat(), 0f..(count - 1).toFloat(), steps = count - 2)
            setProgress { target ->
                // 두 칸짜리는 1/20칸만 옮기라고 오므로, 조금이라도 움직이면 한 칸은 간다.
                val to = when {
                    target > centered -> maxOf(target.roundToInt(), centered + 1)
                    target < centered -> minOf(target.roundToInt(), centered - 1)
                    else -> centered
                }.coerceIn(0, count - 1)
                if (to != centered) scope.launch { state.scrollToItem(to) }
                to != centered
            }
        },
        state = state,
        flingBehavior = rememberSnapFlingBehavior(state),
        contentPadding = PaddingValues(vertical = row),
    ) {
        items(count) { i ->
            Box(Modifier.fillMaxWidth().height(row).clearAndSetSemantics {}, contentAlignment = Alignment.Center) {
                Text(
                    labels[i],
                    style = if (i == centered) bigStyle else MaterialTheme.typography.bodyLarge,
                    color = if (i == centered) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}
