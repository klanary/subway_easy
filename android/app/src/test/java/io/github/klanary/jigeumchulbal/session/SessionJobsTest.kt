package io.github.klanary.jigeumchulbal.session

import android.content.pm.ServiceInfo
import io.github.klanary.jigeumchulbal.fakes.FakeAlarmScheduler
import io.github.klanary.jigeumchulbal.fakes.FakeLauncher
import io.github.klanary.jigeumchulbal.fakes.FakeNotifier
import io.github.klanary.jigeumchulbal.fakes.FakeStationRepository
import io.github.klanary.jigeumchulbal.fakes.testSessionStore
import io.github.klanary.jigeumchulbal.data.local.AppSettings
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

/** 세션 서비스가 지금 상태에서 할 일과 서비스 유형(재설계 스펙 5.5, 7). */
class SessionJobsTest {
    private val target = WaitTarget("광화문", "광화문", "5호선", "서대문", null)
    private val waiting = SessionState.Waiting(target, WaitMode.DEPARTURE_TIMING, null, 420, 60, 180, 120, 0, 1_800_000)
    private val riding = SessionState.Riding(listOf(AlightPoint("공덕", false, PointKind.FINAL, 600_000, 480_000, 3)))

    @Test fun onlyWaitingNeedsTheService() {
        assertEquals(SessionJob.WAIT, sessionJob(waiting))
        assertEquals(SessionJob.NONE, sessionJob(riding))
        assertEquals(SessionJob.NONE, sessionJob(SessionState.Idle))
    }

    @Test fun serviceTypeIsDataSyncOnly() {
        assertEquals(ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC, sessionServiceType(sdkInt = 34))
        assertEquals(0, sessionServiceType(sdkInt = 28))
    }

    /** 세션을 시작해 첫 조회까지 돌리고, 서버에 물은 "이만큼 뒤까지"를 돌려준다. */
    @OptIn(ExperimentalCoroutinesApi::class)
    private fun firstReach(mode: WaitMode, chosen: ChosenTrain? = null): Int? {
        val stations = FakeStationRepository()
        runTest {
            val c = SessionController(testSessionStore(), FakeAlarmScheduler(), FakeNotifier(), FakeLauncher()) { 0L }
            c.start(SessionEvent.StartWaiting(target, mode, null, travelSec = 600, settings = AppSettings(), chosen = chosen), inAppOnly = false)
            val job = launch { runSessionWork(c, stations) { 0L } }
            runCurrent()
            job.cancel()
        }
        return stations.reachCalls.single()
    }

    @Test fun departureTimingAsksForATrainThatCanBeCaught() = // 걷기 10분 + 여유 1분
        assertEquals(660, firstReach(WaitMode.DEPARTURE_TIMING))

    @Test fun otherWaitsAskForTheNextTrainsOnly() {
        assertEquals(null, firstReach(WaitMode.MINUTES_BEFORE)) // 이미 역에 있다
        assertEquals(null, firstReach(WaitMode.DEPARTURE_TIMING, ChosenTrain("5101", 900_000))) // 고른 열차만 따라간다
    }
}
