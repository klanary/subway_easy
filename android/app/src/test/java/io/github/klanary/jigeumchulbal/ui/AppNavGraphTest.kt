package io.github.klanary.jigeumchulbal.ui

import org.junit.Assert.assertTrue
import androidx.navigation.NavDestination.Companion.hasRoute
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.LifecycleRegistry
import androidx.lifecycle.ViewModelStore
import androidx.navigation.NavHostController
import androidx.navigation.compose.ComposeNavigator
import androidx.navigation.createGraph
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

/** 기기 없이 내비게이션 그래프를 확인한다. 인자 타입을 지원하지 않으면 앱이 켜질 때 그래프를 만들다 죽는다. */
@RunWith(RobolectricTestRunner::class)
class AppNavGraphTest {
    /** back stack entry의 SavedStateHandle을 쓰려면 생명주기와 ViewModelStore가 있어야 한다. */
    private val owner = object : LifecycleOwner {
        override val lifecycle = LifecycleRegistry.createUnsafe(this).apply { currentState = Lifecycle.State.RESUMED }
    }

    private fun navController() = NavHostController(ApplicationProvider.getApplicationContext()).apply {
        setLifecycleOwner(owner)
        setViewModelStore(ViewModelStore())
        navigatorProvider.addNavigator(ComposeNavigator())
        graph = createGraph(startDestination = HomeDest) { appGraph(this@apply) }
    }

    /** 어느 화면에 있었든 알림을 누르면 홈 시트의 알림으로 간다. */
    @Test fun openingTheSessionGoesHomeFromAnywhere() {
        val nav = navController()
        val home = nav.currentBackStackEntry!!
        nav.navigate(RoutinesDest)
        nav.navigate(SettingsDest)
        nav.openSession()
        assertEquals(home, nav.currentBackStackEntry)
        assertEquals(true, home.savedStateHandle.contains("open_session"))
    }

    /** 홈에서 [루틴 전체 보기]로 여는 루틴 목록 화면(2차 다듬기 Task 3). */
    @Test fun routinesDestRoundTrips() {
        val nav = navController()
        nav.navigate(RoutinesDest)
        assertTrue(nav.currentBackStackEntry!!.destination.hasRoute(RoutinesDest::class))
    }
}
