package io.github.klanary.jigeumchulbal.ui.session

import io.github.klanary.jigeumchulbal.session.CommuteSession.Companion.MINUTE_MS
import io.github.klanary.jigeumchulbal.session.timeToAlight
import io.github.klanary.jigeumchulbal.session.indexAt
import io.github.klanary.jigeumchulbal.ui.common.LineBadge
import io.github.klanary.jigeumchulbal.session.WaitMode
import io.github.klanary.jigeumchulbal.session.DISCONNECTED_AFTER_FAILURES
import androidx.compose.ui.semantics.semantics
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.heightIn
import io.github.klanary.jigeumchulbal.ui.theme.Spacing
import io.github.klanary.jigeumchulbal.ui.theme.ButtonShape
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.filled.Check
import android.content.Context
import android.os.VibrationEffect
import android.os.Vibrator
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.repeatOnLifecycle
import io.github.klanary.jigeumchulbal.session.AlertContent
import io.github.klanary.jigeumchulbal.session.AlightPoint
import io.github.klanary.jigeumchulbal.session.PointKind
import io.github.klanary.jigeumchulbal.session.SessionAction
import io.github.klanary.jigeumchulbal.session.SessionState
import io.github.klanary.jigeumchulbal.session.SessionUiEvent
import io.github.klanary.jigeumchulbal.session.alertText
import io.github.klanary.jigeumchulbal.session.sessionHeadline
import io.github.klanary.jigeumchulbal.session.stopLabel
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.basisLabel
import io.github.klanary.jigeumchulbal.ui.common.formatClock

/** 홈이 보이는 동안 앱 안 알림을 띄우고, 알림 권한이 없으면 알람·조회도 대신 돌린다(스펙 8.6). */
@Composable
fun SessionAlerts(viewModel: SessionViewModel) {
    val inAppOnly by viewModel.inAppOnly.collectAsStateWithLifecycle()
    val context = LocalContext.current
    var inAppAlert by remember { mutableStateOf<AlertContent?>(null) }
    val lifecycleOwner = LocalLifecycleOwner.current
    LaunchedEffect(viewModel, lifecycleOwner) {
        lifecycleOwner.repeatOnLifecycle(Lifecycle.State.STARTED) {
            viewModel.events.collect { event ->
                when (event) {
                    is SessionUiEvent.Finished -> Unit // 상태가 비면 시트가 처음 단계로 돌아간다
                    is SessionUiEvent.InAppAlert -> {
                        inAppAlert = event.content
                        vibrateOnce(context)
                    }
                }
            }
        }
    }
    LaunchedEffect(viewModel, lifecycleOwner, inAppOnly) {
        if (inAppOnly) lifecycleOwner.repeatOnLifecycle(Lifecycle.State.STARTED) { viewModel.runInAppLoop() }
    }
    inAppAlert?.let { content ->
        val (title, text) = alertText(content)
        AlertDialog(
            onDismissRequest = { inAppAlert = null },
            title = { Text(title) },
            text = { Text(text) },
            confirmButton = { TextButton(onClick = { inAppAlert = null }) { Text(Copy.OK) } },
        )
    }
}

/** 진행 중인 알림. 1초 시계는 이 조각만 다시 그린다. */
@Composable
fun SessionSection(viewModel: SessionViewModel) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val inAppOnly by viewModel.inAppOnly.collectAsStateWithLifecycle()
    val now by viewModel.now.collectAsStateWithLifecycle()
    var exactAlarms by remember { mutableStateOf(viewModel.exactAlarms()) }
    LifecycleResumeEffect(Unit) {
        exactAlarms = viewModel.exactAlarms() // "알람 및 리마인더" 설정에서 돌아오면 다시 읽는다
        onPauseOrDispose {}
    }
    SessionContent(state, now, inAppOnly, exactAlarms, onBoarded = viewModel::boarded, onCancel = viewModel::cancel)
}

/**
 * 진행 중인 알림을 그린다(상태만 받는다): 대기 단계는 "N분 뒤에 출발하세요"와 탈 열차, [탑승했어요] [알림 끄기],
 * 탑승 단계는 "○○역에서 내리세요"와 하차·환승 지점 목록, [알림 끄기](스펙 4.2).
 */
@Composable
internal fun SessionContent(
    state: SessionState,
    now: Long,
    inAppOnly: Boolean,
    exactAlarms: Boolean,
    onBoarded: () -> Unit = {},
    onCancel: () -> Unit = {},
) {
    val headline = sessionHeadline(state, now) ?: return
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.m)) {
        val notice = when {
            inAppOnly -> Copy.IN_APP_ONLY
            !exactAlarms -> Copy.MAY_BE_LATE
            else -> null
        }
        notice?.let { NoticeBand(it) }
        when (state) {
            SessionState.Idle -> Unit
            is SessionState.Waiting -> WaitingSection(state, headline, now, inAppOnly, onBoarded, onCancel)
            is SessionState.Riding -> RidingSection(state, headline, now, inAppOnly, onCancel)
        }
    }
}

@Composable
private fun NoticeBand(text: String) {
    Surface(
        color = MaterialTheme.colorScheme.secondaryContainer,
        shape = MaterialTheme.shapes.small,
        modifier = Modifier.fillMaxWidth(),
    ) {
        Text(text, Modifier.padding(12.dp), style = MaterialTheme.typography.bodyMedium)
    }
}

/** 어느 역에서 타는지, 지금 할 일(가장 크게), 출발할 시각과 탈 열차를 차례로 보인다. */
@Composable
private fun WaitingSection(
    state: SessionState.Waiting, headline: String, now: Long, inAppOnly: Boolean, onBoarded: () -> Unit, onCancel: () -> Unit,
) {
    if (state.failures >= DISCONNECTED_AFTER_FAILURES) NoticeBand(Copy.DISCONNECTED)
    val target = state.target
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(Spacing.s), itemVerticalAlignment = Alignment.CenterVertically) {
            LineBadge(target.line)
            Text(
                listOfNotNull(target.stationName, target.towards?.let(Copy::towards)).joinToString(" · "),
                style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        Text(headline, style = MaterialTheme.typography.headlineMedium)
    }
    state.plan?.let { plan ->
        Surface(color = MaterialTheme.colorScheme.surfaceVariant, shape = MaterialTheme.shapes.medium, modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(Spacing.l), verticalArrangement = Arrangement.spacedBy(Spacing.s)) {
                TimeRow(if (state.mode == WaitMode.DEPARTURE_TIMING) Copy.LEAVE_AT else Copy.ALERT_AT, formatClock(plan.alertAt))
                val train = listOfNotNull(formatClock(plan.trainArrivalAt), plan.destination?.let(Copy::boundFor)).joinToString(" ")
                TimeRow(Copy.TRAIN_TO_TAKE, listOfNotNull(train, basisLabel(plan.basis)).joinToString(" · "))
            }
        }
        if (!inAppOnly && plan.alertAt > now) {
            Text(Copy.WILL_ALERT, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
    // [탑승했어요]는 화면 폭 큰 버튼(Task 9 합의).
    Button(onClick = onBoarded, shape = ButtonShape, modifier = Modifier.fillMaxWidth().heightIn(min = 56.dp)) {
        Text(SessionAction.BOARDED.label, style = MaterialTheme.typography.titleMedium)
    }
    OutlinedButton(onClick = onCancel, shape = ButtonShape, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text(SessionAction.CANCEL.label) }
}

@Composable
private fun TimeRow(label: String, value: String) {
    Row(Modifier.fillMaxWidth().semantics(mergeDescendants = true) {}, horizontalArrangement = Arrangement.spacedBy(Spacing.m), verticalAlignment = Alignment.CenterVertically) {
        Text(label, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(value, style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.onSurface)
    }
}

/** 어디서 내리는지를 가장 크게, 그 아래에 남은 시간과 하차·환승 지점마다의 도착 시각. */
@Composable
private fun RidingSection(state: SessionState.Riding, headline: String, now: Long, inAppOnly: Boolean, onCancel: () -> Unit) {
    val current = state.indexAt(now)
    val point = state.points[current]
    Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        point.line?.let { LineBadge(it) }
        Text(headline, style = MaterialTheme.typography.headlineMedium)
        val left = timeToAlight(point, now)
        Text(
            if (point.alightAt - now >= MINUTE_MS) Copy.arrivesIn(left, formatClock(point.alightAt)) else left,
            style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.primary,
        )
    }
    // 내릴 곳이 하나면 위에서 다 말했다.
    if (state.points.size > 1) {
        Surface(color = MaterialTheme.colorScheme.surfaceVariant, shape = MaterialTheme.shapes.medium, modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(Spacing.l), verticalArrangement = Arrangement.spacedBy(Spacing.m)) {
                state.points.forEachIndexed { i, stop -> StopRow(stop, passed = i < current, next = i == current) }
            }
        }
    }
    if (!inAppOnly && point.alertAt > now) {
        Text(Copy.alightAlert(state.alightLeadSec / 60), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    OutlinedButton(onClick = onCancel, shape = ButtonShape, modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text(SessionAction.CANCEL.label) }
}

/** 하차·환승 지점 한 줄. 지난 지점은 ✓, 다음 지점은 파란 점과 굵은 글씨(Task 9 합의). */
@Composable
private fun StopRow(point: AlightPoint, passed: Boolean, next: Boolean) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val main = if (passed) muted else MaterialTheme.colorScheme.onSurface
    val style = if (next) MaterialTheme.typography.titleMedium else MaterialTheme.typography.bodyLarge
    Row(Modifier.fillMaxWidth().semantics(mergeDescendants = true) {}, horizontalArrangement = Arrangement.spacedBy(Spacing.m), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(20.dp), contentAlignment = Alignment.Center) {
            if (passed) {
                Icon(Icons.Filled.Check, contentDescription = Copy.PASSED, tint = muted)
            } else {
                Box(Modifier.size(if (next) 14.dp else 10.dp).background(if (next) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outline, CircleShape))
            }
        }
        Column(Modifier.weight(1f)) {
            Text(stopLabel(point), style = style, color = main)
            Text(pointKindLabel(point), style = MaterialTheme.typography.bodyMedium, color = muted)
        }
        Text(formatClock(point.alightAt), style = style, color = main)
    }
}

/** 앱 안 모드 알림의 진동 한 번. 보통 모드에서는 알림 채널이 진동을 맡는다. */
private fun vibrateOnce(context: Context) {
    context.getSystemService(Vibrator::class.java)
        ?.vibrate(VibrationEffect.createOneShot(500, VibrationEffect.DEFAULT_AMPLITUDE))
}

private fun pointKindLabel(point: AlightPoint): String = when (point.kind) {
    PointKind.TRANSFER -> point.nextLine?.let { "$it ${Copy.TRANSFER}" } ?: Copy.TRANSFER
    PointKind.VIA -> Copy.VIA_POINT
    PointKind.FINAL -> Copy.FINAL_POINT
}
