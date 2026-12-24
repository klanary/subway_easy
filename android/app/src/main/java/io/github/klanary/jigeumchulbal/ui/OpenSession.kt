package io.github.klanary.jigeumchulbal.ui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavBackStackEntry
import androidx.navigation.NavController

private const val OPEN_SESSION_KEY = "open_session"

/** 알림을 눌러 들어왔다: 홈으로 돌아가 진행 중인 알림을 보이게 한다. */
fun NavController.openSession() {
    popBackStack<HomeDest>(inclusive = false)
    currentBackStackEntry?.savedStateHandle?.set(OPEN_SESSION_KEY, "1")
}

/** 돌아온 요청을 한 번만 전달한다(꺼낸 뒤 지운다). */
@Composable
fun NavBackStackEntry.OnOpenSession(onOpen: () -> Unit) {
    val value by savedStateHandle.getStateFlow<String?>(OPEN_SESSION_KEY, null).collectAsStateWithLifecycle()
    LaunchedEffect(value) {
        if (value == null) return@LaunchedEffect
        savedStateHandle.remove<String>(OPEN_SESSION_KEY)
        onOpen()
    }
}
