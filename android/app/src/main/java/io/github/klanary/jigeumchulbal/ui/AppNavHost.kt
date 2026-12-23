package io.github.klanary.jigeumchulbal.ui

import io.github.klanary.jigeumchulbal.ui.routine.RoutinesScreen
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.navigation.NavBackStackEntry
import androidx.navigation.NavController
import androidx.navigation.NavGraphBuilder
import androidx.navigation.NavHostController
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.navigation
import androidx.navigation.compose.rememberNavController
import androidx.navigation.toRoute
import io.github.klanary.jigeumchulbal.ui.common.appViewModel
import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.ui.linemap.LineMapScreen
import io.github.klanary.jigeumchulbal.ui.routine.RoutineEditScreen
import io.github.klanary.jigeumchulbal.ui.linemap.TripDraft
import io.github.klanary.jigeumchulbal.ui.routedetail.RouteDetailScreen
import io.github.klanary.jigeumchulbal.ui.routeedit.RouteEditScreen
import androidx.lifecycle.createSavedStateHandle
import io.github.klanary.jigeumchulbal.ui.routeedit.RouteFlowViewModel
import io.github.klanary.jigeumchulbal.ui.routes.RoutesScreen
import io.github.klanary.jigeumchulbal.ui.search.SearchScreen
import io.github.klanary.jigeumchulbal.ui.session.SessionScreen
import io.github.klanary.jigeumchulbal.ui.settings.SettingsScreen
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.emptyFlow

/** [openSessionRequests]: 알림·알람 아이콘을 누를 때마다 통학 세션 화면으로 간다(스펙 8.5). */
@Composable
fun AppNavHost(
    navController: NavHostController = rememberNavController(),
    openSessionRequests: Flow<Unit> = emptyFlow(),
) {
    NavHost(navController = navController, startDestination = HomeDest) { appGraph(navController) }
    LaunchedEffect(navController, openSessionRequests) {
        openSessionRequests.collect {
            navController.navigate(SessionDest) { launchSingleTop = true }
        }
    }
}

/** 앱의 모든 화면. 아직 만들지 않은 화면은 제목만 있는 자리 표시 화면이고, 각 작업이 바꾼다. */
fun NavGraphBuilder.appGraph(navController: NavController) {
    composable<HomeDest> { entry -> LineMapScreen(navController, entry) }
    navigation<RouteFlowGraph>(startDestination = RouteEditDest) {
        composable<RouteEditDest> { entry ->
            val flow = routeFlowEntry(navController, entry)
            val viewModel = routeFlowViewModel(flow)
            entry.OnPickResult(viewModel::apply)
            val args = flow.toRoute<RouteFlowGraph>()
            RouteEditScreen(viewModel, navController, favoriteRouteId = args.favoriteRouteId, trip = args.trip())
        }
        composable<RoutesDest> { entry ->
            RoutesScreen(routeFlowViewModel(routeFlowEntry(navController, entry)), navController)
        }
        composable<RouteDetailDest> { entry ->
            RouteDetailScreen(
                routeFlowViewModel(routeFlowEntry(navController, entry)),
                entry.toRoute<RouteDetailDest>().routeId,
                navController,
            )
        }
    }
    composable<SearchDest> { entry -> SearchScreen(entry.toRoute<SearchDest>().slot, navController) }
    composable<SettingsDest> { SettingsScreen(navController) }
    composable<RoutinesDest> { RoutinesScreen(navController) }
    composable<RoutineEditDest> { entry -> RoutineEditScreen(entry.toRoute<RoutineEditDest>().routineId, navController) }
    composable<SessionDest> { SessionScreen(navController) }
}

/** 경로 흐름(편집·결과·상세)이 공유하는 중첩 그래프의 back stack entry. */
@Composable
private fun routeFlowEntry(navController: NavController, entry: NavBackStackEntry): NavBackStackEntry =
    remember(entry) { navController.getBackStackEntry<RouteFlowGraph>() }

@Composable
private fun routeFlowViewModel(flow: NavBackStackEntry): RouteFlowViewModel =
    appViewModel(flow) { RouteFlowViewModel(it.routeRepository, it.stationRepository, it.locationProvider, it.favoriteRepository, it.recentRouteRepository, createSavedStateHandle()) }

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun PlaceholderScreen(title: String) {
    Scaffold(topBar = { TopAppBar(title = { Text(title) }) }) { padding ->
        Box(Modifier.fillMaxSize().padding(padding), contentAlignment = Alignment.Center) {
            Text("준비 중인 화면이에요")
        }
    }
}

/** 노선도에서 고른 여정. 출발·도착이 없으면 null. */
private fun RouteFlowGraph.trip(): TripDraft? {
    val from = fromId?.let { StationRef(it, fromName ?: it) } ?: return null
    val to = toId?.let { StationRef(it, toName ?: it) } ?: return null
    return TripDraft(from, viaId?.let { StationRef(it, viaName ?: it) }, to)
}

/** 여정으로 경로 흐름을 연다. */
fun TripDraft.toGraph(): RouteFlowGraph =
    RouteFlowGraph(fromId = from?.id, fromName = from?.name, viaId = via?.id, viaName = via?.name, toId = to?.id, toName = to?.name)
