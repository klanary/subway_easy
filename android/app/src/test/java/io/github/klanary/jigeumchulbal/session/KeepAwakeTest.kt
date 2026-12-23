package io.github.klanary.jigeumchulbal.session

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.shadows.ShadowPowerManager

/** 화면이 꺼져도 대기 조회가 이어지도록 일하는 동안만 CPU를 깨워 둔다. */
@OptIn(ExperimentalCoroutinesApi::class)
@RunWith(RobolectricTestRunner::class)
class KeepAwakeTest {
    private val context = ApplicationProvider.getApplicationContext<Context>()

    @Test fun cpuStaysAwakeOnlyWhileWorking() = runTest {
        val finish = CompletableDeferred<Unit>()
        launch { keepingAwake(context) { finish.await() } }
        runCurrent()
        assertTrue(ShadowPowerManager.getLatestWakeLock().isHeld)
        finish.complete(Unit)
        runCurrent()
        assertFalse(ShadowPowerManager.getLatestWakeLock().isHeld)
    }

    @Test fun cancelledWorkLetsTheCpuSleep() = runTest {
        val job = launch { keepingAwake(context) { CompletableDeferred<Unit>().await() } }
        runCurrent()
        job.cancelAndJoin()
        assertFalse(ShadowPowerManager.getLatestWakeLock().isHeld)
    }
}
