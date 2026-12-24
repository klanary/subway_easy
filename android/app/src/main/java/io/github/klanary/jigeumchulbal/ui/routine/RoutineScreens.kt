package io.github.klanary.jigeumchulbal.ui.routine

import io.github.klanary.jigeumchulbal.ui.common.appBarColors
import io.github.klanary.jigeumchulbal.ui.RoutineEditDest
import io.github.klanary.jigeumchulbal.ui.theme.ButtonShape
import io.github.klanary.jigeumchulbal.ui.common.StateSize
import io.github.klanary.jigeumchulbal.ui.common.StateMessage
import io.github.klanary.jigeumchulbal.ui.common.StateKind
import androidx.compose.ui.draw.alpha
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
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Slider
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

private val DAY_LABELS = listOf("월", "화", "수", "목", "금", "토", "일")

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
        onSave = askPermission,
    )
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
    onSave: () -> Unit = {},
) {
    Scaffold(
        topBar = {
            TopAppBar(
                colors = appBarColors(),
                title = { Text(Copy.ROUTINE_TITLE) },
                navigationIcon = {
                    IconButton(onClick = onBack) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = Copy.BACK)
                    }
                },
            )
        },
    ) { padding ->
        Column(
            Modifier.fillMaxSize().padding(padding).verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Text(listOfNotNull(state.from?.name, state.via?.name, state.to?.name).joinToString(" → "), style = MaterialTheme.typography.titleLarge)
            // 입력은 이 칸이 바로 들고 있는다: 상태가 한 박자 늦게 돌아와 덮으면 한국어 조합이 깨진다(수동 검토 2026-11-22).
            var name by remember { mutableStateOf(state.name) }
            val sent = remember { mutableSetOf(state.name) } // 이 칸이 보낸 값들(늦게 돌아와도 무시)
            if (state.name !in sent) {
                name = state.name // 불러온 루틴처럼 밖에서 바뀐 이름만 받는다
                sent += state.name
            }
            OutlinedTextField(name, { name = it; sent += it; onName(it) }, label = { Text(Copy.ROUTINE_NAME) }, singleLine = true, modifier = Modifier.fillMaxWidth())
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                DayOfWeek.entries.forEachIndexed { i, day ->
                    FilterChip(state.days and dayBit(day) != 0, { onDay(day) }, { Text(DAY_LABELS[i]) })
                }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(Copy.ROUTINE_TIME, Modifier.weight(1f))
                OutlinedButton(onClick = onPickTime, shape = ButtonShape) { Text(minuteLabel(state.minuteOfDay)) }
            }
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("${Copy.ROUTINE_WALK} ${state.walkMin}분")
                // 자주 쓰는 값은 바로 고르고, 그 밖은 막대로(수동 검토 2026-11-22)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    WALK_CHOICES.forEach { min ->
                        FilterChip(state.walkMin == min, { onWalk(min) }, { Text("${min}분") })
                    }
                }
                Slider(
                    value = state.walkMin.toFloat(),
                    onValueChange = { onWalk(it.toInt()) },
                    valueRange = 0f..RoutineEntity.MAX_WALK_MIN.toFloat(),
                    steps = RoutineEntity.MAX_WALK_MIN - 1,
                    modifier = Modifier.semantics {
                        contentDescription = Copy.ROUTINE_WALK
                        stateDescription = "${state.walkMin}분"
                    },
                )
            }
            SwitchRow(Copy.VIBRATION_ALERTS, state.alightAlerts, onAlightAlerts)
            if (state.preview.isNotEmpty()) {
                Text("${Copy.ROUTINE_PREVIEW}: ${state.preview.joinToString(", ")}", style = MaterialTheme.typography.bodyLarge)
            }
            Button(onClick = onSave, shape = ButtonShape, enabled = state.canSave, modifier = Modifier.fillMaxWidth()) {
                Text(Copy.ROUTINE_SAVE)
            }
        }
    }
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
@OptIn(ExperimentalFoundationApi::class)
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
        AlertDialog(
            onDismissRequest = { deleting = null },
            text = { Text(Copy.DELETE_ROUTINE_ASK) },
            confirmButton = {
                TextButton(onClick = {
                    viewModel.delete(routine.id)
                    deleting = null
                }) { Text(Copy.DELETE) }
            },
            dismissButton = { TextButton(onClick = { deleting = null }) { Text(Copy.CANCEL) } },
        )
    }
}

/** 루틴 목록을 그린다(상태만 받는다). */
@OptIn(ExperimentalFoundationApi::class)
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
                Row(Modifier.padding(start = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(Copy.ROUTINE_EXACT_OFF, Modifier.weight(1f))
                    TextButton(onClick = onOpenExactSettings) { Text(Copy.OPEN_SETTINGS) }
                }
            }
        }
        if (routines.isEmpty()) {
            StateMessage(StateKind.Empty, Copy.NO_ROUTINES_HINT, StateSize.Inline, null, Modifier.padding(horizontal = 16.dp, vertical = 8.dp))
        }
        routines.forEach { routine ->
            ListItem(
                // 꺼진 루틴은 흐리게(Task 8 합의)
                headlineContent = {
                    Text(minuteLabel(routine.minuteOfDay), style = MaterialTheme.typography.titleLarge, modifier = Modifier.alpha(if (routine.enabled) 1f else 0.4f))
                },
                supportingContent = {
                    Text("${daysLabel(routine.days)} · ${routine.title}", modifier = Modifier.alpha(if (routine.enabled) 1f else 0.4f))
                },
                trailingContent = {
                    Switch(
                        checked = routine.enabled,
                        onCheckedChange = { on -> onEnabled(routine, on) },
                        modifier = Modifier.semantics { contentDescription = "${minuteLabel(routine.minuteOfDay)} ${routine.title}" },
                    )
                },
                modifier = Modifier.combinedClickable(
                    onClick = { onEdit(routine.id) },
                    onLongClickLabel = Copy.DELETE,
                    onLongClick = { onDelete(routine) },
                ),
            )
        }
    }
}

/** 접힌 패널에 보일 오늘의 다음 루틴 한 줄("08:10 마포 → 공덕"). */
fun nextRoutineLine(routines: List<RoutineEntity>, nowMinute: Int, today: DayOfWeek): String? =
    routines.filter { it.enabled && it.days and dayBit(today) != 0 && it.minuteOfDay > nowMinute }
        .minByOrNull { it.minuteOfDay }
        ?.let { "${minuteLabel(it.minuteOfDay)} ${it.title}" }

/** 역까지 걷는 시간에서 바로 고르는 값(분). */
private val WALK_CHOICES = listOf(0, 3, 5, 7, 10, 15, 20)
