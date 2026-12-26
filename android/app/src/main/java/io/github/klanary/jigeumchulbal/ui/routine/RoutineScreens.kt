package io.github.klanary.jigeumchulbal.ui.routine

import io.github.klanary.jigeumchulbal.routine.ownName
import io.github.klanary.jigeumchulbal.ui.theme.Spacing
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.draw.clip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.border
import androidx.compose.foundation.background
import io.github.klanary.jigeumchulbal.ui.common.appBarColors
import io.github.klanary.jigeumchulbal.ui.RoutineEditDest
import io.github.klanary.jigeumchulbal.ui.theme.ButtonShape
import io.github.klanary.jigeumchulbal.ui.common.StateSize
import io.github.klanary.jigeumchulbal.ui.common.StateMessage
import io.github.klanary.jigeumchulbal.ui.common.StateKind
import android.Manifest
import android.app.AlarmManager
import android.app.NotificationManager
import android.app.TimePickerDialog
import android.content.Context
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewModelScope
import androidx.navigation.NavController
import io.github.klanary.jigeumchulbal.routine.RoutineEntity
import io.github.klanary.jigeumchulbal.routine.RoutineRepository
import io.github.klanary.jigeumchulbal.routine.atSameTime
import io.github.klanary.jigeumchulbal.routine.dayBit
import io.github.klanary.jigeumchulbal.routine.daysLabel
import io.github.klanary.jigeumchulbal.routine.minuteLabel
import io.github.klanary.jigeumchulbal.session.AndroidAlarmScheduler
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.SwitchRow
import io.github.klanary.jigeumchulbal.ui.common.UiState
import io.github.klanary.jigeumchulbal.ui.common.appViewModel
import io.github.klanary.jigeumchulbal.ui.settings.PermissionRow
import io.github.klanary.jigeumchulbal.ui.settings.permissionSettingsIntent
import java.time.DayOfWeek
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch

fun notificationsEnabled(context: Context): Boolean =
    context.getSystemService(NotificationManager::class.java).areNotificationsEnabled()

/**
 * 알림 권한이 있으면 바로 true로, 없으면 요청한 뒤 결과로 [onResult]를 부른다(Android 13 미만은 앱 알림 설정만 본다).
 */
@Composable
fun rememberNotificationPermission(onResult: (Boolean) -> Unit): () -> Unit {
    val context = LocalContext.current
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { onResult(it) }
    return remember(launcher) {
        {
            if (notificationsEnabled(context)) {
                onResult(true)
            } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                launcher.launch(Manifest.permission.POST_NOTIFICATIONS)
            } else {
                onResult(false)
            }
        }
    }
}

/**
 * 루틴을 저장하거나 켤 때 필요한 권한을 차례로 묻는다: 알림, 그다음 정확한 알람(알람 및 리마인더).
 * Android 14부터는 새로 깔면 정확한 알람이 꺼져 있다. 그러면 정한 시각에 세션 서비스를 켤 수 없어 루틴이 저절로
 * 시작하지 못한다. 허용하지 않아도 루틴은 저장하므로 [onResult]의 값은 알림 권한만 뜻한다.
 */
@Composable
fun rememberRoutinePermission(onResult: (Boolean) -> Unit): () -> Unit {
    val context = LocalContext.current
    var asking by rememberSaveable { mutableStateOf(false) }
    val settings = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { onResult(true) }
    val askNotification = rememberNotificationPermission { granted ->
        if (granted && !canScheduleExact(context)) asking = true else onResult(granted)
    }
    if (asking) {
        val later = {
            asking = false
            onResult(true)
        }
        AlertDialog(
            onDismissRequest = later,
            text = { Text(Copy.ROUTINE_EXACT_ASK) },
            confirmButton = {
                TextButton(onClick = {
                    asking = false
                    settings.launch(exactAlarmSettings(context))
                }) { Text(Copy.OPEN_SETTINGS) }
            },
            dismissButton = { TextButton(onClick = later) { Text(Copy.LATER) } },
        )
    }
    return askNotification
}

private fun canScheduleExact(context: Context): Boolean =
    AndroidAlarmScheduler(context, context.getSystemService(AlarmManager::class.java)).canScheduleExact()

private fun exactAlarmSettings(context: Context) =
    permissionSettingsIntent(context, PermissionRow(Copy.PERMISSION_EXACT_ALARM, false))

/** 루틴 등록·편집 화면(재설계 스펙 4.6). */
@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun RoutineEditScreen(routineId: Long?, navController: NavController) {
    val context = LocalContext.current
    val viewModel = appViewModel(key = "routine-${routineId ?: "new"}") {
        val draft = it.pendingRoutine.also { _ -> it.pendingRoutine = null }
        RoutineEditViewModel(routineId, draft, it.routineRepository, it.routeRepository, it.json)
    }
    val state by viewModel.state.collectAsStateWithLifecycle()
    val askPermission = rememberRoutinePermission { granted -> viewModel.save(granted) }
    var deleting by rememberSaveable { mutableStateOf(false) }
    LaunchedEffect(state.saved, state.message) {
        if (state.saved && state.message == null) navController.popBackStack()
    }
    state.message?.let { message ->
        AlertDialog(
            onDismissRequest = { viewModel.consumeMessage() },
            text = { Text(message) },
            confirmButton = {
                TextButton(onClick = {
                    viewModel.consumeMessage()
                    if (state.saved) navController.popBackStack()
                }) { Text(Copy.OK) }
            },
        )
    }

    RoutineEditContent(
        state = state,
        onBack = { navController.popBackStack() },
        onName = viewModel::setName,
        onDay = viewModel::toggleDay,
        onPickTime = {
            TimePickerDialog(context, { _, h, m -> viewModel.setTime(h * 60 + m) }, state.minuteOfDay / 60, state.minuteOfDay % 60, true).show()
        },
        onWalk = viewModel::setWalk,
        onAlightAlerts = viewModel::setAlightAlerts,
        onRetryPreview = viewModel::refreshPreview,
        onSave = askPermission,
        onDelete = { deleting = true },
    )
    if (deleting) DeleteRoutineDialog(onDismiss = { deleting = false }) { deleting = false; viewModel.delete() }
}

/** 루틴 편집을 그린다(상태만 받는다). */
@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
internal fun RoutineEditContent(
    state: RoutineEditUi,
    onBack: () -> Unit = {},
    onName: (String) -> Unit = {},
    onDay: (DayOfWeek) -> Unit = {},
    onPickTime: () -> Unit = {},
    onWalk: (Int) -> Unit = {},
    onAlightAlerts: (Boolean) -> Unit = {},
    onRetryPreview: () -> Unit = {},
    onSave: () -> Unit = {},
    onDelete: () -> Unit = {},
) {
    Scaffold(
        topBar = {
            TopAppBar(
                colors = appBarColors(),
                title = { Text(if (state.id == 0L) Copy.ROUTINE_NEW else Copy.ROUTINE_EDIT) },
                actions = { if (state.id != 0L) TextButton(onClick = onDelete) { Text(Copy.DELETE) } },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = Copy.BACK)
                    }
                },
            )
        },
        // 저장은 늘 보인다. 눌리지 않을 때는 왜인지 말한다.
        bottomBar = {
            Column(Modifier.navigationBarsPadding().padding(horizontal = Spacing.l, vertical = Spacing.s), verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
                if (state.days == 0) Text(Copy.PICK_A_DAY, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium)
                Button(onClick = onSave, shape = ButtonShape, enabled = state.canSave, modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp)) {
                    Text(Copy.ROUTINE_SAVE)
                }
            }
        },
    ) { padding ->
        Column(
            Modifier.fillMaxSize().padding(padding).verticalScroll(rememberScrollState()).padding(Spacing.l),
            verticalArrangement = Arrangement.spacedBy(24.dp),
        ) {
            Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
                Text(listOfNotNull(state.from?.name, state.via?.name, state.to?.name).joinToString(" → "), style = MaterialTheme.typography.headlineSmall)
                Help(Copy.ROUTINE_ABOUT)
            }
            Column(verticalArrangement = Arrangement.spacedBy(Spacing.s)) {
                Text(Copy.ROUTINE_DAYS, style = MaterialTheme.typography.titleMedium)
                Row(horizontalArrangement = Arrangement.spacedBy(Spacing.xs)) {
                    DayOfWeek.entries.forEachIndexed { i, day -> DayToggle(Copy.WEEKDAYS[i], state.days and dayBit(day) != 0, Modifier.weight(1f)) { onDay(day) } }
                }
            }
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Spacing.m)) {
                Column(Modifier.weight(1f)) {
                    Text(Copy.ROUTINE_TIME, style = MaterialTheme.typography.titleMedium)
                    Help(Copy.ROUTINE_TIME_HELP)
                }
                OutlinedButton(onClick = onPickTime, shape = ButtonShape) { Text(minuteLabel(state.minuteOfDay), style = MaterialTheme.typography.titleLarge) }
            }
            Column(verticalArrangement = Arrangement.spacedBy(Spacing.s)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Spacing.xs)) {
                    Text(Copy.ROUTINE_WALK, Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
                    WalkStep("−", Copy.ROUTINE_WALK_LESS, state.walkMin > 0) { onWalk(state.walkMin - 1) }
                    Text(
                        Copy.minutes(state.walkMin),
                        Modifier.widthIn(min = 56.dp).semantics {
                            contentDescription = Copy.ROUTINE_WALK
                            stateDescription = Copy.minutes(state.walkMin)
                            liveRegion = LiveRegionMode.Polite
                        },
                        textAlign = TextAlign.Center, style = MaterialTheme.typography.titleLarge,
                    )
                    WalkStep("+", Copy.ROUTINE_WALK_MORE, state.walkMin < RoutineEntity.MAX_WALK_MIN) { onWalk(state.walkMin + 1) }
                }
                // 자주 쓰는 값은 바로 고른다(수동 검토 2026-11-22)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(Spacing.s)) {
                    WALK_CHOICES.forEach { min ->
                        FilterChip(state.walkMin == min, { onWalk(min) }, { Text(Copy.minutes(min)) })
                    }
                }
            }
            TrainPreviewCard(state.preview, onRetryPreview)
            SwitchRow(Copy.VIBRATION_ALERTS, state.alightAlerts, onAlightAlerts, help = Copy.VIBRATION_HELP)
            // 입력은 이 칸이 바로 들고 있는다: 상태가 한 박자 늦게 돌아와 덮으면 한국어 조합이 깨진다(수동 검토 2026-11-22).
            var name by remember { mutableStateOf(state.name) }
            val sent = remember { mutableSetOf(state.name) } // 이 칸이 보낸 값들(늦게 돌아와도 무시)
            if (state.name !in sent) {
                name = state.name // 불러온 루틴처럼 밖에서 바뀐 이름만 받는다
                sent += state.name
            }
            OutlinedTextField(name, { name = it; sent += it; onName(it) }, label = { Text(Copy.ROUTINE_NAME) }, singleLine = true, modifier = Modifier.fillMaxWidth())
        }
    }
}

/** 고른 시각에 탈 수 있는 열차. 불러오지 못했으면 그렇게 말한다. 시각을 옮기는 동안 아래가 흔들리지 않게 자리를 지킨다. */
@Composable
private fun TrainPreviewCard(preview: UiState<TrainPreview>, onRetry: () -> Unit) {
    when (preview) {
        is UiState.Error -> StateMessage(StateKind.Error, preview.message, StateSize.Inline, onRetry)
        UiState.Offline -> StateMessage(StateKind.Offline, Copy.OFFLINE, StateSize.Inline, onRetry)
        UiState.Loading, UiState.Empty, is UiState.Content -> Surface(
            color = MaterialTheme.colorScheme.primaryContainer, shape = MaterialTheme.shapes.medium, modifier = Modifier.fillMaxWidth(),
        ) {
            Row(Modifier.padding(Spacing.l), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Spacing.m)) {
                val shown = (preview as? UiState.Content)?.data
                Text(listOfNotNull(Copy.ROUTINE_PREVIEW, shown?.basis).joinToString(" · "), Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge)
                if (shown != null) {
                    Text(shown.times.joinToString(", "), style = MaterialTheme.typography.titleMedium)
                } else {
                    Text(if (preview == UiState.Loading) Copy.LOADING else Copy.NO_LATER_TRAIN, style = MaterialTheme.typography.bodyMedium)
                }
            }
        }
    }
}

@Composable
private fun Help(text: String) = Text(text, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)

/** 요일 하나. 일곱 개가 한 줄에 들어가게 폭을 나눠 쓴다. */
@Composable
private fun DayToggle(label: String, on: Boolean, modifier: Modifier, onToggle: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    Box(
        modifier.heightIn(min = 48.dp).clip(ButtonShape)
            .background(if (on) colors.primary else Color.Transparent)
            .border(1.dp, if (on) colors.primary else colors.outline, ButtonShape)
            .toggleable(on, role = Role.Checkbox) { onToggle() },
        contentAlignment = Alignment.Center,
    ) {
        Text(label, style = MaterialTheme.typography.titleMedium, color = if (on) colors.onPrimary else colors.onSurface)
    }
}

@Composable
private fun WalkStep(sign: String, description: String, enabled: Boolean, onClick: () -> Unit) {
    FilledTonalIconButton(onClick = onClick, enabled = enabled, shape = ButtonShape, modifier = Modifier.size(48.dp).semantics { contentDescription = description }) {
        Text(sign, Modifier.clearAndSetSemantics {}, style = MaterialTheme.typography.titleLarge)
    }
}

@Composable
private fun DeleteRoutineDialog(onDismiss: () -> Unit, onDelete: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        text = { Text(Copy.DELETE_ROUTINE_ASK) },
        confirmButton = { TextButton(onClick = onDelete) { Text(Copy.DELETE) } },
        dismissButton = { TextButton(onClick = onDismiss) { Text(Copy.CANCEL) } },
    )
}

/** 루틴 목록 화면(2차 다듬기 스펙 4.2): 전체 루틴 관리. 홈 패널의 [루틴 전체 보기]로 연다. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RoutinesScreen(navController: NavController) {
    Scaffold(
        topBar = {
            TopAppBar(
                colors = appBarColors(),
                title = { Text(Copy.ROUTINES) },
                navigationIcon = {
                    IconButton(onClick = { navController.popBackStack() }) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = Copy.BACK)
                    }
                },
            )
        },
    ) { padding ->
        Column(Modifier.fillMaxSize().padding(padding).verticalScroll(rememberScrollState())) {
            RoutineList(onEdit = { navController.navigate(RoutineEditDest(it)) })
        }
    }
}

class RoutineListViewModel(private val routines: RoutineRepository) : ViewModel() {
    val list: StateFlow<List<RoutineEntity>> =
        routines.routines.stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    private val _message = MutableStateFlow<String?>(null)
    val message: StateFlow<String?> = _message.asStateFlow()

    fun consumeMessage() {
        _message.value = null
    }

    /** 켤 때 같은 요일·시각의 켜진 루틴이 있으면 켜지 않고 알린다. */
    fun setEnabled(id: Long, enabled: Boolean) {
        viewModelScope.launch {
            val routine = if (enabled) routines.get(id) else null
            val clash = routine?.let { routines.routines.first().atSameTime(id, it.days, it.minuteOfDay) }
            if (clash != null) _message.value = Copy.sameTimeRoutine(clash.name) else routines.setEnabled(id, enabled)
        }
    }

    fun delete(id: Long) {
        viewModelScope.launch { routines.delete(id) }
    }
}

/**
 * 노선도 아래 패널의 [루틴] 탭(재설계 스펙 4.6): 알람 앱처럼 시각, 요일, "마포 → 공덕", 켜기·끄기. 길게 누르면 삭제.
 * 정확한 알람 권한이 없으면 위에 그 권한이 필요하다는 안내와 [설정 열기].
 */
@Composable
fun RoutineList(onEdit: (Long) -> Unit) {
    val context = LocalContext.current
    val viewModel = appViewModel { RoutineListViewModel(it.routineRepository) }
    val routines by viewModel.list.collectAsStateWithLifecycle()
    var exact by remember { mutableStateOf(canScheduleExact(context)) }
    LifecycleResumeEffect(Unit) {
        exact = canScheduleExact(context) // "알람 및 리마인더" 설정에서 돌아오면 다시 읽는다
        onPauseOrDispose {}
    }
    var deleting by remember { mutableStateOf<RoutineEntity?>(null) }
    var enabling by remember { mutableStateOf<Long?>(null) }
    val askPermission = rememberRoutinePermission { granted ->
        enabling?.let { id -> if (granted) viewModel.setEnabled(id, true) }
        enabling = null
    }

    RoutineListContent(
        routines = routines,
        exactAlarm = exact,
        onOpenExactSettings = {
            context.startActivity(exactAlarmSettings(context))
        },
        onEdit = onEdit,
        onDelete = { deleting = it },
        onEnabled = { routine, on ->
            if (on) {
                enabling = routine.id
                askPermission()
            } else {
                viewModel.setEnabled(routine.id, false)
            }
        },
    )
    val message by viewModel.message.collectAsStateWithLifecycle()
    message?.let {
        AlertDialog(
            onDismissRequest = viewModel::consumeMessage,
            text = { Text(it) },
            confirmButton = { TextButton(onClick = viewModel::consumeMessage) { Text(Copy.OK) } },
        )
    }
    deleting?.let { routine ->
        DeleteRoutineDialog(onDismiss = { deleting = null }) {
            viewModel.delete(routine.id)
            deleting = null
        }
    }
}

/** 루틴 목록을 그린다(상태만 받는다). */
@Composable
internal fun RoutineListContent(
    routines: List<RoutineEntity>,
    exactAlarm: Boolean,
    onOpenExactSettings: () -> Unit = {},
    onEdit: (Long) -> Unit = {},
    onDelete: (RoutineEntity) -> Unit = {},
    onEnabled: (RoutineEntity, Boolean) -> Unit = { _, _ -> },
) {
    Column {
        if (!exactAlarm) {
            Surface(color = MaterialTheme.colorScheme.secondaryContainer, modifier = Modifier.fillMaxWidth()) {
                Row(Modifier.padding(start = 16.dp, top = Spacing.s, bottom = Spacing.s), verticalAlignment = Alignment.CenterVertically) {
                    Text(Copy.ROUTINE_EXACT_OFF, Modifier.weight(1f))
                    TextButton(onClick = onOpenExactSettings) { Text(Copy.OPEN_SETTINGS) }
                }
            }
        }
        if (routines.isEmpty()) {
            StateMessage(StateKind.Empty, Copy.NO_ROUTINES_HINT, StateSize.Inline, null, Modifier.padding(horizontal = 16.dp, vertical = 8.dp))
        }
        routines.forEach { routine ->
            RoutineRow(routine, { onEdit(routine.id) }, { onDelete(routine) }) { on -> onEnabled(routine, on) }
            HorizontalDivider(Modifier.padding(horizontal = Spacing.l))
        }
        if (routines.isNotEmpty()) Box(Modifier.padding(Spacing.l)) { Help(Copy.ROUTINE_LIST_HELP) }
    }
}

/** 언제(시각·요일), 어떤 루틴인지, 어디로 가는지 차례로. 꺼진 루틴은 옅은 글씨와 "꺼짐"으로 알린다. */
@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun RoutineRow(routine: RoutineEntity, onEdit: () -> Unit, onDelete: () -> Unit, onEnabled: (Boolean) -> Unit) {
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val main = if (routine.enabled) MaterialTheme.colorScheme.onSurface else muted
    Row(
        Modifier.fillMaxWidth().combinedClickable(onClick = onEdit, onLongClickLabel = Copy.DELETE, onLongClick = onDelete)
            .padding(horizontal = Spacing.l, vertical = Spacing.m),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Spacing.m),
    ) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(Spacing.s), itemVerticalAlignment = Alignment.CenterVertically) {
                Text(minuteLabel(routine.minuteOfDay), style = MaterialTheme.typography.headlineSmall, color = main)
                Text(daysLabel(routine.days), style = MaterialTheme.typography.titleMedium, color = main)
                if (!routine.enabled) Text(Copy.ROUTINE_OFF, style = MaterialTheme.typography.titleMedium, color = muted)
            }
            Text(routine.title, style = MaterialTheme.typography.bodyLarge, color = main)
            routine.ownName?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = muted) }
        }
        Switch(
            checked = routine.enabled,
            onCheckedChange = onEnabled,
            modifier = Modifier.semantics { contentDescription = "${minuteLabel(routine.minuteOfDay)} ${routine.title}" },
        )
    }
}

/** 역까지 걷는 시간에서 바로 고르는 값(분). */
private val WALK_CHOICES = listOf(0, 3, 5, 10, 15)
