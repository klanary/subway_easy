package io.github.klanary.jigeumchulbal.ui.linemap

import io.github.klanary.jigeumchulbal.ui.common.SheetLayout
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.foundation.layout.imeAnimationTarget
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import io.github.klanary.jigeumchulbal.ui.search.SearchViewModel
import io.github.klanary.jigeumchulbal.ui.search.SearchSheet
import androidx.compose.runtime.derivedStateOf
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.TransformOrigin
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.EnterExitState
import io.github.klanary.jigeumchulbal.ui.session.rememberStartSession
import io.github.klanary.jigeumchulbal.ui.session.SessionSection
import io.github.klanary.jigeumchulbal.ui.session.SessionAlerts
import io.github.klanary.jigeumchulbal.ui.routeedit.RouteFlowViewModel
import io.github.klanary.jigeumchulbal.ui.routedetail.waitingStart
import io.github.klanary.jigeumchulbal.ui.routedetail.subwaySteps
import io.github.klanary.jigeumchulbal.ui.routedetail.routeJson
import io.github.klanary.jigeumchulbal.ui.routedetail.TrainPickActions
import io.github.klanary.jigeumchulbal.ui.routedetail.SessionButtons
import io.github.klanary.jigeumchulbal.ui.routedetail.RouteSheet
import io.github.klanary.jigeumchulbal.ui.routedetail.RouteActions
import io.github.klanary.jigeumchulbal.ui.home.toTrip
import io.github.klanary.jigeumchulbal.ui.home.DailyRouteViewModel
import io.github.klanary.jigeumchulbal.ui.common.rememberNow
import io.github.klanary.jigeumchulbal.ui.common.pickedTime
import io.github.klanary.jigeumchulbal.ui.common.TimeWheelDialog
import io.github.klanary.jigeumchulbal.ui.OnOpenSession
import io.github.klanary.jigeumchulbal.routine.RoutineDraft
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.App
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.animation.core.tween
import androidx.compose.animation.togetherWith
import androidx.compose.animation.fadeOut
import androidx.compose.animation.fadeIn
import androidx.compose.animation.AnimatedContent
import java.time.ZoneId
import androidx.lifecycle.repeatOnLifecycle
import androidx.lifecycle.createSavedStateHandle
import androidx.activity.compose.BackHandler
import androidx.compose.ui.graphics.toArgb
import androidx.compose.foundation.shape.CircleShape
import io.github.klanary.jigeumchulbal.ui.home.todayRoutines
import io.github.klanary.jigeumchulbal.ui.home.HomePanel
import io.github.klanary.jigeumchulbal.ui.RoutinesDest
import android.graphics.Picture
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.compose.foundation.Image
import androidx.compose.material3.SnackbarDuration
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.SnackbarResult
import androidx.compose.runtime.DisposableEffect
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.LifecycleOwner
import androidx.activity.compose.LocalActivity
import androidx.lifecycle.compose.LocalLifecycleOwner
import io.github.klanary.jigeumchulbal.ui.common.StateKind
import io.github.klanary.jigeumchulbal.ui.common.StateLoading
import io.github.klanary.jigeumchulbal.ui.common.StateMessage
import io.github.klanary.jigeumchulbal.ui.common.StateSize
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavBackStackEntry
import androidx.navigation.NavController
import io.github.klanary.jigeumchulbal.location.rememberLocationPermissionRequest
import io.github.klanary.jigeumchulbal.session.SessionState
import io.github.klanary.jigeumchulbal.ui.SettingsDest
import io.github.klanary.jigeumchulbal.ui.RoutineEditDest
import io.github.klanary.jigeumchulbal.ui.routine.RoutineListViewModel
import java.time.LocalDate
import java.time.LocalTime
import io.github.klanary.jigeumchulbal.ui.common.Copy
import io.github.klanary.jigeumchulbal.ui.common.appViewModel
import io.github.klanary.jigeumchulbal.ui.home.HomeViewModel
import io.github.klanary.jigeumchulbal.ui.session.SessionViewModel
import io.github.klanary.jigeumchulbal.ui.session.sessionViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * 홈 = 노선도 + 시트 한 장. 역을 고르고 경로를 보고 알림을 켜는 동안 노선도는 그대로 있고 시트의 내용만 바뀐다([homeStep]).
 */
@Composable
fun LineMapScreen(
    navController: NavController,
    entry: NavBackStackEntry,
    viewModel: LineMapViewModel = lineMapViewModel(),
    home: HomeViewModel = appViewModel { HomeViewModel(it.favoriteRepository, it.serverRepository) },
    sessionViewModel: SessionViewModel = sessionViewModel(),
    flow: RouteFlowViewModel = appViewModel {
        RouteFlowViewModel(it.routeRepository, it.stationRepository, it.locationProvider, it.favoriteRepository, it.recentRouteRepository, createSavedStateHandle())
    },
    daily: DailyRouteViewModel = appViewModel { DailyRouteViewModel(it.routeRepository) },
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val routeState by flow.state.collectAsStateWithLifecycle()

    fun showTrip(trip: TripDraft) {
        viewModel.closeSheet()
        flow.setTrip(trip)
    }

    fun fill(role: TripRole, station: StationRef) {
        viewModel.closeSheet()
        flow.put(role, station)
    }

    fun showSession() {
        viewModel.closeSheet()
        flow.clear()
    }
    entry.OnOpenSession(::showSession)
    val search = appViewModel { SearchViewModel(it.stationRepository, it.recentSearchRepository, it.favoriteStationRepository, it.recentRouteRepository) }

    fun openSearch(slot: TripRole?) {
        search.onQueryChange("")
        viewModel.openSearch(slot)
    }

    fun picked(station: StationRef) {
        state.search?.slot?.let { fill(it, station) } ?: viewModel.selectStation(station.id)
    }
    val homeState by home.state.collectAsStateWithLifecycle()
    val session by sessionViewModel.state.collectAsStateWithLifecycle()
    val requestLocation = rememberLocationPermissionRequest { granted ->
        if (granted) viewModel.locate() else viewModel.onLocationDenied()
    }
    val originFromHere = rememberLocationPermissionRequest { flow.useCurrentLocation() }
    val startSession = rememberStartSession(onStarted = ::showSession)
    SessionAlerts(sessionViewModel)
    val context = LocalContext.current
    // 노선도 그림은 App.onCreate에서 미리 해석을 시작한다. 그동안은 저장해 둔 마지막 화면을 보인다(Task 3 합의).
    LaunchedEffect(Unit) { LineMapPictureLoader.preload(context) }
    val mapPicture by LineMapPictureLoader.state.collectAsStateWithLifecycle()
    val picture = (mapPicture as? MapPicture.Ready)?.picture
    val snapshotStore = remember {
        LineMapSnapshotStore(context.cacheDir, snapshotVersionKey(context)).also { store ->
            // 노선도가 자리를 잡기 전에 마지막으로 보던 위치·배율을 넘긴다(그림은 아래에서 따로 읽는다).
            store.loadTransform()?.let(viewModel::restoreTransform)
        }
    }
    // 저장본 그림은 진짜 노선도가 아직 없을 때만 읽는다(이미 준비됐으면 10MB를 쓸데없이 들고 있지 않는다).
    val snapshot by produceState<LineMapSnapshot?>(null, mapPicture is MapPicture.Ready) {
        value = if (mapPicture is MapPicture.Ready) null else withContext(Dispatchers.IO) { snapshotStore.load() }
    }
    val snapshotImage = remember(snapshot) { snapshot?.image?.asImageBitmap() }
    // 화면(Activity)이 백그라운드로 갈 때만 저장한다. 홈에서 검색·설정으로 갈 때마다 저장하지 않는다(최종 리뷰).
    val mapBackground = MaterialTheme.colorScheme.background.toArgb()
    val lifecycleOwner = LocalActivity.current as? LifecycleOwner ?: LocalLifecycleOwner.current
    DisposableEffect(lifecycleOwner, picture) {
        val observer = LifecycleEventObserver { _, event ->
            val drawn = picture
            val transform = viewModel.savedTransform
            if (event == Lifecycle.Event.ON_STOP && drawn != null && transform != null) {
                LineMapPictureLoader.saveSnapshot(snapshotStore, drawn, transform, viewModel.viewportWidth, viewModel.viewportHeight, mapBackground)
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    val routines by appViewModel { RoutineListViewModel(it.routineRepository) }.list.collectAsStateWithLifecycle()

    val trip = routeState.trip
    val step = homeStep(state.selected, trip, session != SessionState.Idle, state.search)
    BackHandler(enabled = step is HomeStep.Station || step is HomeStep.Search || step is HomeStep.Choosing || step is HomeStep.Routes) {
        if (state.selected != null || state.search != null) viewModel.closeSheet() else flow.back()
    }
    // 매일 가는 길: 처음 단계가 보이는 동안만 다시 찾는다.
    val dailyRoute by daily.state.collectAsStateWithLifecycle()
    val screenLifecycle = LocalLifecycleOwner.current
    val dailyFavorite = homeState.favoriteRoutes.firstOrNull().takeIf { step == HomeStep.Idle }
    LaunchedEffect(dailyFavorite, screenLifecycle) {
        dailyFavorite?.let { screenLifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) { daily.follow(it) } }
    }
    var pickingTime by remember { mutableStateOf(false) }
    if (pickingTime) {
        val base = LocalTime.now(ZoneId.of("Asia/Seoul"))
        TimeWheelDialog(base.hour, base.minute, onConfirm = { h, m ->
            pickingTime = false
            flow.setDepartAt(pickedTime(h, m))
        }, onDismiss = { pickingTime = false })
    }

    val sessionRoute = session.route
    val tripRoute = remember(state.map, trip, routeState.pickedRoute, sessionRoute, step) {
        state.map?.let { map -> if (step == HomeStep.Session) mapRoute(map, sessionRoute.ends(), sessionRoute) else mapRoute(map, trip, routeState.pickedRoute) } ?: MapRoute()
    }
    val opened = (step as? HomeStep.Station)?.let { state.map?.find(it.stationId) }
    val drawn = tripRoute.select(opened)
    val camera = if (step is HomeStep.Station) listOfNotNull(opened) else drawn.points
    val tripActions = TripActions(
        pick = ::openSearch, swap = flow::swap, removeVia = flow::removeVia, clear = flow::clear,
    )

    LineMapContent(
        state = state,
        picture = picture,
        mapFailed = state.mapFailed || mapPicture == MapPicture.Failed,
        snapshot = snapshotImage,
        initialTransform = viewModel.savedTransform,
        step = step,
        route = drawn,
        camera = camera,
        // 누른 역의 시트에서 출발·경유·도착을 고른다. 칸을 눌러 검색을 연 동안에는 그 칸을 채운다.
        onStationTap = { picked(StationRef(it.id, it.name)) },
        onTransformChanged = viewModel::saveTransform,
        onViewport = viewModel::saveViewport,
        onRetryMap = {
            viewModel.retryMap()
            if (mapPicture == MapPicture.Failed) LineMapPictureLoader.retry(context)
        },
        onMessageAction = { action ->
            when (action) {
                MessageAction.OPEN_SETTINGS -> context.startActivity(
                    Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", context.packageName, null)),
                )
            }
        },
        onSettings = { navController.navigate(SettingsDest) },
        onConsumeMessage = viewModel::consumeMessage,
        onDismiss = viewModel::closeSheet,
    ) { shown ->
        when (shown) {
            // 알림이 도는 동안에는 언제 출발하고 내리는지만 보인다. 다른 역은 노선도에서 누른다.
            HomeStep.Session -> SheetLayout { SessionSection(sessionViewModel) }
            HomeStep.Idle -> HomePanel(
                todayRoutines = LocalTime.now().let { todayRoutines(routines, it.hour * 60 + it.minute, LocalDate.now().dayOfWeek) },
                favorites = homeState.favoriteRoutes,
                onSearch = { openSearch(null) },
                onLocate = requestLocation,
                onRoutine = { showTrip(it.toTrip()) },
                onAllRoutines = { navController.navigate(RoutinesDest) },
                onFavorite = { showTrip(it.toTrip()) },
                daily = dailyRoute,
                now = rememberNow(),
                onDailyAlert = { route -> waitingStart(route, vibration = false, followsTrain = false)?.let(startSession) },
            )
            is HomeStep.Station -> StationSheet(shown.stationId, trip, onRole = ::fill, onDismiss = viewModel::closeSheet)
            is HomeStep.Search -> SearchSheet(
                shown.slot, search, onClose = viewModel::closeSheet,
                onPick = { if (state.search != null) picked(it) }, // 빠르게 두 번 눌러도 한 번만
                onPickRoute = ::showTrip,
            )
            is HomeStep.Choosing -> ChoosingSheet(shown.trip, routeState.originHint, tripActions, { openSearch(null) }, originFromHere)
            is HomeStep.Routes -> RouteSheet(
                trip = shown.trip,
                state = routeState,
                now = rememberNow(),
                tripActions = tripActions,
                actions = RouteActions(
                    departNow = { flow.setDepartAt(null) },
                    pickTime = { pickingTime = true },
                    retry = flow::search,
                    select = flow::select,
                    toggleFavorite = flow::toggleFavorite,
                    makeRoutine = { picked ->
                        val from = trip.from
                        val to = trip.to
                        if (from != null && to != null) {
                            // 루틴 편집 화면에 이 경로를 넘긴다(재설계 스펙 4.5, 4.6).
                            (context.applicationContext as App).container.pendingRoutine = RoutineDraft(from, trip.via, to, routeJson(picked))
                            navController.navigate(RoutineEditDest())
                        }
                    },
                ),
                picks = TrainPickActions(flow::moveTrain, flow::loadLater, flow::setExpressFilter, flow::unpin),
                sessionButtons = { picked, followsTrain -> SessionButtons(picked, followsTrain, startSession) },
            )
        }
    }
}

/** 진행 중인 알림의 경로(노선도에 그린다). */
private val SessionState.route: RouteDto?
    get() = when (this) {
        SessionState.Idle -> null
        is SessionState.Waiting -> route
        is SessionState.Riding -> null
    }

private fun RouteDto?.ends(): TripDraft {
    val steps = this?.let(::subwaySteps).orEmpty()
    fun ref(id: String?) = id?.let { StationRef(it, stationName(it)) }
    return TripDraft(from = ref(steps.firstOrNull()?.boardStationId), to = ref(steps.lastOrNull()?.alightStationId))
}

/** 노선도 홈을 그린다(상태만 받는다). ViewModel·내비게이션은 [LineMapScreen]이 잇고, 시트 안쪽은 [sheet]가 그린다. */
@Composable
internal fun LineMapContent(
    state: LineMapUiState,
    picture: Picture?,
    mapFailed: Boolean,
    snapshot: ImageBitmap?,
    initialTransform: MapTransform?,
    step: HomeStep = HomeStep.Idle,
    route: MapRoute = MapRoute(),
    camera: List<MapStation> = route.points,
    onStationTap: (MapStation) -> Unit = {},
    onTransformChanged: (MapTransform) -> Unit = {},
    onViewport: (Int, Int) -> Unit = { _, _ -> },
    onRetryMap: () -> Unit = {},
    onMessageAction: (MessageAction) -> Unit = {},
    onSettings: () -> Unit = {},
    onConsumeMessage: () -> Unit = {},
    onDismiss: () -> Unit = {},
    sheet: @Composable (HomeStep) -> Unit,
) {
    // Surface라야 안쪽 글자색이 테마를 따른다(Box 바탕만 칠하면 다크에서 검정 글자, 최종 리뷰).
    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.surface) {
        Box(Modifier.fillMaxSize()) {
            var sheetHeight by remember { mutableIntStateOf(0) }
            var transform by remember { mutableStateOf(initialTransform) }
            var viewport by remember { mutableStateOf(IntSize.Zero) }
            val map = state.map
            if (mapFailed) {
                // 시트가 [다시 시도]를 가리지 않게 위쪽 절반에 둔다. 검색과 경로는 노선도 없이도 된다.
                Box(Modifier.fillMaxHeight(0.5f)) { StateMessage(StateKind.Error, Copy.MAP_FAILED, StateSize.Screen, onRetry = onRetryMap) }
            } else if (map == null || picture == null) {
                if (snapshot != null) {
                    // 진짜 노선도가 준비될 때까지 마지막으로 보던 화면을 그대로 보인다.
                    Image(snapshot, contentDescription = null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
                } else {
                    Box(Modifier.fillMaxHeight(0.5f)) { StateLoading(StateSize.Screen, text = Copy.MAP_PREPARING) }
                }
            } else {
                LineMapCanvas(
                    map, picture, route, camera, { sheetHeight }, onStationTap, initialTransform,
                    onTransformChanged = { transform = it; onTransformChanged(it) },
                    onViewport = { w, h -> viewport = IntSize(w, h); onViewport(w, h) },
                )
            }
            Surface(Modifier.align(Alignment.TopEnd).statusBarsPadding().padding(12.dp), shape = CircleShape, shadowElevation = 2.dp) {
                IconButton(onClick = onSettings) { Icon(Icons.Filled.Settings, contentDescription = Copy.SETTINGS) }
            }
            // 잠깐 뜨는 안내는 시트 바로 위 스낵바(Task 3 합의).
            val snackbar = remember { SnackbarHostState() }
            LaunchedEffect(state.message) {
                val message = state.message ?: return@LaunchedEffect
                val action = state.messageAction
                val result = snackbar.showSnackbar(
                    message,
                    actionLabel = action?.let { Copy.OPEN_SETTINGS },
                    // 찾는 중이라는 말은 결과가 나올 때까지 둔다.
                    duration = if (message == Copy.LOCATING) SnackbarDuration.Indefinite else SnackbarDuration.Short,
                )
                if (result == SnackbarResult.ActionPerformed && action != null) onMessageAction(action)
                onConsumeMessage()
            }
            Column(Modifier.align(Alignment.BottomCenter)) {
                SnackbarHost(snackbar)
                // 역 패널은 누른 역에서 튀어나오고 닫으면 그 역으로 들어간다. 나머지 단계는 한 시트를 나눠 쓰고, 그동안 아래로 비킨다.
                AnimatedContent(
                    step,
                    transitionSpec = { EnterTransition.None togetherWith ExitTransition.None using null },
                    contentAlignment = Alignment.BottomCenter,
                    contentKey = { it.sheetKey },
                    label = "home sheet",
                ) { shown ->
                    val onHeight = Modifier.onSizeChanged { if (shown.sheetKey == step.sheetKey) sheetHeight = it.height }
                    if (shown is HomeStep.Station) {
                        val progress by transition.animateFloat({ if (targetState == EnterExitState.Visible) PanelOut else tween(PANEL_IN_MS) }, label = "panel") {
                            if (it == EnterExitState.Visible) 1f else 0f
                        }
                        val station = map?.find(shown.stationId)
                        val floating by remember { derivedStateOf { progress < 1f } }
                        HomeSheet(
                            shown.title, shown.maxFraction,
                            onHeight.graphicsLayer {
                                if (progress == 1f) return@graphicsLayer
                                val at = station?.let { transform?.toScreen(it.x, it.y) }
                                val from = panelFrom(at, viewport.width.toFloat(), viewport.height.toFloat(), size.height, progress)
                                transformOrigin = TransformOrigin(0.5f, 0f)
                                translationX = from.x
                                translationY = from.y
                                scaleX = from.scale
                                scaleY = from.scale
                                alpha = (progress * 4).coerceIn(0f, 1f)
                            },
                            floating,
                            onDismiss = onDismiss,
                        ) { sheet(shown) }
                    } else {
                        val hidden by transition.animateFloat({ tween(PANEL_IN_MS) }, label = "sheet") { if (it == EnterExitState.Visible) 0f else 1f }
                        HomeSheet(
                            shown.title, if (shown is HomeStep.Search) searchFraction() else shown.maxFraction,
                            onHeight.graphicsLayer { translationY = size.height * hidden },
                            onDismiss = onDismiss.takeIf { shown is HomeStep.Search },
                        ) {
                            // 높이는 시트가 맞추므로 여기서는 내용만 겹쳐 바꾼다.
                            AnimatedContent(
                                shown,
                                transitionSpec = { fadeIn(tween(180, delayMillis = 60)) togetherWith fadeOut(tween(60)) using null },
                                contentKey = { it.title },
                                label = "home step",
                            ) { sheet(it) }
                        }
                    }
                }
            }
        }
    }
}

/** 튀어나올 때는 살짝 지나쳤다가 자리를 잡는다. */
private val PanelOut = spring<Float>(dampingRatio = 0.72f, stiffness = 260f)
private const val PANEL_IN_MS = 220

/** 역마다 제 패널이 있고, 나머지 단계는 시트 하나를 나눠 쓴다. */
private val HomeStep.sheetKey: String get() = if (this is HomeStep.Station) stationId else ""

private val HomeStep.title: String
    get() = when (this) {
        HomeStep.Idle -> Copy.HOME_SHEET
        is HomeStep.Station -> stationId
        is HomeStep.Search -> Copy.SEARCH_STATION
        is HomeStep.Choosing -> Copy.CHOOSING_SHEET
        is HomeStep.Routes -> Copy.ROUTE_SHEET
        HomeStep.Session -> Copy.SESSION_TITLE
    }

/** 처음과 검색은 노선도가 절반 보인다. 답을 읽는 단계는 조금 더 높다. */
private val HomeStep.maxFraction: Float get() = if (this == HomeStep.Idle) HALF else 0.6f
private const val HALF = 0.5f

/** 검색은 노선도의 절반만 가린다. 자판이 떠 있는 동안에는 그 위로 결과 두세 줄이 보일 만큼만 높아진다. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun searchFraction(): Float {
    val density = LocalDensity.current
    val keyboard = with(density) { WindowInsets.imeAnimationTarget.getBottom(density).toDp() }
    if (keyboard == 0.dp) return HALF
    return ((keyboard + SEARCH_ABOVE_KEYBOARD) / LocalConfiguration.current.screenHeightDp.dp).coerceIn(HALF, 0.9f)
}

private val SEARCH_ABOVE_KEYBOARD = 280.dp

@Composable
private fun lineMapViewModel(): LineMapViewModel {
    val context = LocalContext.current
    return appViewModel {
        LineMapViewModel(
            loadStations = {
                parseLineMapStations(context.assets.open(LINEMAP_STATIONS_ASSET).bufferedReader().use { r -> r.readText() })
            },
            stations = it.stationRepository,
            location = it.locationProvider,
        )
    }
}

/** 저장본을 언제 버릴지 정하는 열쇠. 앱을 새로 설치·업데이트하면 바뀐다(노선도 파일이 바뀌었을 수 있다). */
private fun snapshotVersionKey(context: Context): String =
    context.packageManager.getPackageInfo(context.packageName, 0).lastUpdateTime.toString()
