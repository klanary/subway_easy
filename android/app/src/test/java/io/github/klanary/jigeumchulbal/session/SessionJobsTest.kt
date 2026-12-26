package io.github.klanary.jigeumchulbal.session

import android.content.pm.ServiceInfo
import io.github.klanary.jigeumchulbal.data.remote.ApiResult
import io.github.klanary.jigeumchulbal.data.remote.ArrivalsDto
import io.github.klanary.jigeumchulbal.data.remote.FollowedTrainDto
import io.github.klanary.jigeumchulbal.data.repository.TrainFollow
import io.github.klanary.jigeumchulbal.fakes.FakeAlarmScheduler
import io.github.klanary.jigeumchulbal.fakes.FakeLauncher
import io.github.klanary.jigeumchulbal.fakes.FakeNotifier
import io.github.klanary.jigeumchulbal.fakes.FakeStationRepository
import io.github.klanary.jigeumchulbal.fakes.testSessionStore
import io.github.klanary.jigeumchulbal.data.local.AppSettings
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import java.time.Instant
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
        assertEquals(SessionJob.NONE, sessionJob(waiting.copy(watchFrom = 600_000))) // 아직 물을 때가 아니다
    }

    @Test fun serviceTypeIsDataSyncOnly() {
        assertEquals(ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC, sessionServiceType(sdkInt = 34))
        assertEquals(0, sessionServiceType(sdkInt = 28))
    }

    /** 세션을 시작해 첫 조회까지 돌리고, 서버에 물은 "이만큼 뒤까지"를 돌려준다. */
    private fun firstReach(mode: WaitMode, chosen: ChosenTrain? = null): Int? = firstCall(mode, chosen).reachCalls.single()

    @OptIn(ExperimentalCoroutinesApi::class)
    private fun firstCall(mode: WaitMode, chosen: ChosenTrain?, answer: FollowedTrainDto? = null, afterFirst: Long = 0): FakeStationRepository {
        val stations = FakeStationRepository()
        stations.arrivalsResult = ApiResult.Ok(ArrivalsDto("광화문", "t", groups = emptyList(), chosen = answer))
        runTest {
            val c = SessionController(testSessionStore(), FakeAlarmScheduler(), FakeNotifier(), FakeLauncher()) { 0L }
            c.start(SessionEvent.StartWaiting(target, mode, null, travelSec = 600, settings = AppSettings(), chosen = chosen), inAppOnly = false)
            val job = launch { runSessionWork(c, stations) { 0L } }
            runCurrent()
            advanceTimeBy(afterFirst)
            job.cancel()
        }
        return stations
    }

    @Test fun departureTimingAsksForATrainThatCanBeCaught() = // 걷기 10분 + 여유 1분
        assertEquals(660, firstReach(WaitMode.DEPARTURE_TIMING))

    @Test fun otherWaitsAskForTheNextTrainsOnly() {
        assertEquals(null, firstReach(WaitMode.MINUTES_BEFORE)) // 이미 역에 있다
        assertEquals(null, firstReach(WaitMode.DEPARTURE_TIMING, ChosenTrain("5101", 900_000))) // 고른 열차만 따라간다
    }

    @Test fun chosenTrainIsFollowedWithTheLastAnswer() {
        val found = FollowedTrainDto("live", remainingSec = 960, destination = "방화", liveNo = "5103")
        val calls = firstCall(WaitMode.DEPARTURE_TIMING, ChosenTrain("5101", 900_000), found, afterFirst = 30_001).followCalls
        val departs = Instant.ofEpochMilli(900_000)
        assertEquals(TrainFollow("5101", departs, liveNo = null, expectedAt = null), calls[0])
        assertEquals(TrainFollow("5101", departs, liveNo = "5103", expectedAt = Instant.ofEpochMilli(960_000)), calls[1])
    }

    @Test fun waitingAtTheStationFollowsNoTrain() =
        assertEquals(null, firstCall(WaitMode.MINUTES_BEFORE, ChosenTrain("5101", 900_000)).followCalls.single())
}
