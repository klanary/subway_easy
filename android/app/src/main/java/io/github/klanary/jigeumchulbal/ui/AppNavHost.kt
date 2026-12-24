package io.github.klanary.jigeumchulbal.ui

import io.github.klanary.jigeumchulbal.ui.routine.RoutinesScreen
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.navigation.NavController
import androidx.navigation.NavGraphBuilder
import androidx.navigation.NavHostController
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.toRoute
import io.github.klanary.jigeumchulbal.ui.linemap.LineMapScreen
import io.github.klanary.jigeumchulbal.ui.routine.RoutineEditScreen
import io.github.klanary.jigeumchulbal.ui.settings.SettingsScreen
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.emptyFlow

/** [openSessionRequests]: 알림·알람 아이콘을 누를 때마다 홈 시트에 진행 중인 알림을 보인다(스펙 8.5). */
@Composable
fun AppNavHost(
    navController: NavHostController = rememberNavController(),
    openSessionRequests: Flow<Unit> = emptyFlow(),
) {
    NavHost(navController = navController, startDestination = HomeDest) { appGraph(navController) }
    LaunchedEffect(navController, openSessionRequests) {
        openSessionRequests.collect {
            navController.openSession()
        }
    }
}

/** 앱의 모든 화면. 역·검색·경로·알림은 화면이 아니라 홈 시트의 단계다([io.github.klanary.jigeumchulbal.ui.linemap.HomeStep]). */
fun NavGraphBuilder.appGraph(navController: NavController) {
    composable<HomeDest> { entry -> LineMapScreen(navController, entry) }
    composable<SettingsDest> { SettingsScreen(navController) }
    composable<RoutinesDest> { RoutinesScreen(navController) }
    composable<RoutineEditDest> { entry -> RoutineEditScreen(entry.toRoute<RoutineEditDest>().routineId, navController) }
}
