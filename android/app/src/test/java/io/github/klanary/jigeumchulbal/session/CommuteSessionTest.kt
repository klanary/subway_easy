package io.github.klanary.jigeumchulbal.session

import io.github.klanary.jigeumchulbal.data.local.AppSettings
import io.github.klanary.jigeumchulbal.data.remote.FollowedTrainDto
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.data.remote.TrainDto
import io.github.klanary.jigeumchulbal.fixtures.specRoute
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CommuteSessionTest {
    private var now = 0L
    private val settings = AppSettings()
    private fun t(sec: Int) = TrainDto("성수", sec)
    private val target = WaitTarget("홍대입구", "홍대입구", "2호선", "합정", null)

    private fun waiting(route: RouteDto? = specRoute(), alightAlerts: Boolean = true) = CommuteSession({ now }).also {
        it.handle(
            SessionEvent.StartWaiting(target, WaitMode.DEPARTURE_TIMING, route, travelSec = 420, settings = settings, alightAlerts = alightAlerts),
        )
    }

    @Test fun staleAlightAlarmIsIgnored() {
        val points = listOf(
            AlightPoint("합정", false, PointKind.TRANSFER, 300_000, 180_000, 1, nextLine = "6호선"),
            AlightPoint("당산", false, PointKind.FINAL, 900_000, 780_000, 2),
        )
        val s = CommuteSession({ now }, SessionState.Riding(points, nextIndex = 1))
        assertEquals(emptyList<SessionEffect>(), s.handle(SessionEvent.AlarmFired(AlarmId.Alight(0))))
        assertEquals(1, (s.state as SessionState.Riding).nextIndex)
    }

    @Test fun startWaitingStartsServiceAndSetsDeadline() {
        val s = CommuteSession({ now })
        assertEquals(
            listOf(SessionEffect.StartSessionService, SessionEffect.UpdateOngoing),
            s.handle(SessionEvent.StartWaiting(target, WaitMode.DEPARTURE_TIMING, null, 420, settings)),
        )
        assertEquals(1_800_000L, (s.state as SessionState.Waiting).deadlineAt)
    }

    @Test fun arrivalsScheduleDepartureAlarm() =
        assertTrue(
            SessionEffect.Schedule(AlarmId.PreBoarding, 120_000) in
                waiting().handle(SessionEvent.ArrivalsUpdated(listOf(t(300), t(600)), receivedAt = 0)),
        )

    @Test fun noCatchableTrainCancelsAlarm() {
        val s = waiting()
        s.handle(SessionEvent.ArrivalsUpdated(listOf(t(600)), 0))
        assertTrue(SessionEffect.CancelAlarm(AlarmId.PreBoarding) in s.handle(SessionEvent.ArrivalsUpdated(listOf(t(100)), 0)))
        assertNull((s.state as SessionState.Waiting).plan)
    }

    @Test fun departureAlarmLocksPlanUntilTrainArrivalPlus60s() {
        val s = waiting()
        s.handle(SessionEvent.ArrivalsUpdated(listOf(t(600)), 0))
        now = 120_000
        assertEquals(
            SessionEffect.Alert(AlertContent.LeaveNow(8, "성수")),
            s.handle(SessionEvent.AlarmFired(AlarmId.PreBoarding)).first(),
        )
        now = 150_000
        assertEquals(listOf(SessionEffect.UpdateOngoing), s.handle(SessionEvent.ArrivalsUpdated(listOf(t(450), t(750)), now)))
    }

    @Test fun missedTrainReplansOnceAfterLock() {
        val s = waiting()
        s.handle(SessionEvent.ArrivalsUpdated(listOf(t(600)), 0))
        now = 120_000
        s.handle(SessionEvent.AlarmFired(AlarmId.PreBoarding))
        now = 660_001
        val effects = s.handle(SessionEvent.ArrivalsUpdated(listOf(t(600)), now))
        assertEquals(
            listOf(
                SessionEffect.Alert(AlertContent.Replanned),
                SessionEffect.Schedule(AlarmId.PreBoarding, 780_001),
                SessionEffect.UpdateOngoing,
            ),
            effects,
        )
        assertFalse(SessionEffect.Alert(AlertContent.Replanned) in s.handle(SessionEvent.ArrivalsUpdated(listOf(t(570)), now + 30_000)))
    }

    @Test fun threeFailuresAreCounted() {
        val s = waiting()
        repeat(3) { s.handle(SessionEvent.ArrivalsFailed) }
        assertEquals(3, (s.state as SessionState.Waiting).failures)
    }

    @Test fun successResetsFailuresEvenWhileLocked() {
        val s = waiting()
        s.handle(SessionEvent.ArrivalsUpdated(listOf(t(600)), 0))
        now = 120_000
        s.handle(SessionEvent.AlarmFired(AlarmId.PreBoarding))
        repeat(2) { s.handle(SessionEvent.ArrivalsFailed) }
        s.handle(SessionEvent.ArrivalsUpdated(listOf(t(450)), now))
        assertEquals(0, (s.state as SessionState.Waiting).failures)
    }

    @Test fun boardedFromRouteStartsRidingFromFirstSubway() {
        val s = waiting()
        now = 500_000
        val effects = s.handle(SessionEvent.Boarded)
        assertEquals(SessionEffect.StopSessionService, effects.first())
        assertEquals(500_000L + 600_000L, (s.state as SessionState.Riding).points.single().alightAt) // 스펙 예시: 지하철 600초
    }

    @Test fun boardedWithoutAlightAlertsEndsSession() { // 재설계 스펙 D2: 진동 알림을 켰을 때만 이어 간다
        val s = waiting(alightAlerts = false)
        val effects = s.handle(SessionEvent.Boarded)
        assertEquals(SessionEffect.Finished(EndReason.BOARDED_AT_STATION), effects.last())
        assertTrue(effects.none { it is SessionEffect.Schedule })
        assertEquals(SessionState.Idle, s.state)
    }

    @Test fun boardedWithAlightAlertsStartsRiding() {
        val s = waiting(alightAlerts = true)
        val effects = s.handle(SessionEvent.Boarded)
        assertTrue(s.state is SessionState.Riding)
        assertTrue(SessionEffect.Schedule(AlarmId.Alight(0), (s.state as SessionState.Riding).points[0].alertAt) in effects)
    }

    @Test fun ridingNeverUsesSessionService() { // 재설계 스펙 5.5
        val s = CommuteSession({ now })
        val start = s.handle(SessionEvent.StartRiding(specRoute(), settings))
        assertTrue(start.none { it == SessionEffect.StartSessionService })
        assertTrue(s.handle(SessionEvent.Cancel).none { it == SessionEffect.StopSessionService })
    }

    @Test fun oldWaitingJsonDefaultsToNoAlerts() {
        val json = Json { ignoreUnknownKeys = true }
        val encoded = json.encodeToString<SessionState>(waiting().state).replace(",\"alightAlerts\":true", "")
        assertFalse(encoded.contains("alightAlerts"))
        assertFalse((json.decodeFromString<SessionState>(encoded) as SessionState.Waiting).alightAlerts)
    }

    @Test fun oldRidingJsonWithTrackingStillLoads() { // 2026-11-05 형식: tracking 칸이 있다
        val old = """{"type":"riding","points":[{"name":"공덕","isBus":false,"kind":"FINAL","alightAt":600000,""" +
            """"alertAt":480000,"stopsToGo":3,"line":"5호선"}],"nextIndex":0,"alightLeadSec":120,""" +
            """"tracking":{"pointIndex":0,"line":"5호선","alightStationId":"공덕","trainNo":"5123","source":"AUTO"}}"""
        val state = Json { ignoreUnknownKeys = true }.decodeFromString<SessionState>(old)
        assertEquals("공덕", (state as SessionState.Riding).points.single().name)
    }

    @Test fun boardedFromStationEnds() {
        val s = waiting(route = null)
        assertEquals(SessionEffect.Finished(EndReason.BOARDED_AT_STATION), s.handle(SessionEvent.Boarded).last())
        assertEquals(SessionState.Idle, s.state)
    }

    @Test fun timeoutAndCancelEnd() {
        assertEquals(SessionEffect.Finished(EndReason.TIMEOUT), waiting().handle(SessionEvent.Timeout).last())
        assertEquals(SessionEffect.Finished(EndReason.CANCELLED), waiting().handle(SessionEvent.Cancel).last())
    }

    @Test fun ridingAlertsEachPointThenEndsFiveMinutesAfterLast() {
        val s = CommuteSession({ now })
        s.handle(SessionEvent.StartRiding(specRoute(), settings))
        now = 480_000
        val effects = s.handle(SessionEvent.AlarmFired(AlarmId.Alight(0)))
        assertTrue(SessionEffect.Schedule(AlarmId.SessionEnd, 780_000) in effects)
        now = 780_000
        assertEquals(SessionEffect.Finished(EndReason.ARRIVED), s.handle(SessionEvent.AlarmFired(AlarmId.SessionEnd)).last())
    }

    @Test fun unrelatedEventsAreIgnored() = assertTrue(CommuteSession({ now }).handle(SessionEvent.Boarded).isEmpty())

    @Test fun stateRoundTripsThroughJson() {
        val s = waiting()
        s.handle(SessionEvent.ArrivalsUpdated(listOf(t(600)), 0))
        val json = Json { ignoreUnknownKeys = true }
        assertEquals(s.state, json.decodeFromString<SessionState>(json.encodeToString<SessionState>(s.state)))
    }

    // ── 고른 열차로 출발 알림(열차 고르기 설계 §5.4) ──
    private fun waitingFor(chosen: ChosenTrain) = CommuteSession({ now }).also {
        it.handle(
            SessionEvent.StartWaiting(target, WaitMode.DEPARTURE_TIMING, specRoute(), travelSec = 0, settings = settings, chosen = chosen),
        )
    }

    @Test fun chosenTrainSchedulesPreBoardingForThatTrain() {
        val s = waitingFor(ChosenTrain("2201", departsAt = 900_000))
        // 실시간 첫 열차(2199)가 아니라 고른 2201(시간표 900초)에 맞춘다.
        val effects = s.handle(SessionEvent.ArrivalsUpdated(listOf(TrainDto("성수", 300, trainNo = "2199")), receivedAt = 0))
        val margin = settings.departMarginSec * 1000L
        assertTrue(SessionEffect.Schedule(AlarmId.PreBoarding, 900_000 - margin) in effects)
        assertEquals("2201", (s.state as SessionState.Waiting).plan?.trainNo)
    }

    @Test fun chosenTrainFollowsTheServersAnswer() {
        val s = waitingFor(ChosenTrain("2201", departsAt = 900_000))
        val found = FollowedTrainDto("live", remainingSec = 960, destination = "성수", liveNo = "3187")
        val effects = s.handle(SessionEvent.ArrivalsUpdated(emptyList(), 0, found))
        assertTrue(SessionEffect.Schedule(AlarmId.PreBoarding, 960_000 - settings.departMarginSec * 1000L) in effects)
        assertEquals("3187", (s.state as SessionState.Waiting).plan?.liveNo)
    }

    @Test fun chosenTrainThatLeftIsMissedAMinuteLater() {
        val s = waitingFor(ChosenTrain("2201", departsAt = 900_000))
        s.handle(SessionEvent.ArrivalsUpdated(emptyList(), 0, FollowedTrainDto("live", 870, "성수", "3187")))
        now = 880_000 // 다음 열차가 고른 시각에 가까워도 넘어가지 않는다
        s.handle(SessionEvent.ArrivalsUpdated(listOf(t(170)), now, FollowedTrainDto("left")))
        assertEquals(870_000L, (s.state as SessionState.Waiting).plan?.trainArrivalAt)
        now = 940_000
        val effects = s.handle(SessionEvent.ArrivalsUpdated(listOf(t(110)), now, FollowedTrainDto("left")))
        assertEquals(SessionEffect.Alert(AlertContent.ChosenMissed), effects.first())
    }

    @Test fun chosenMissedEndsSession() {
        val s = waitingFor(ChosenTrain("2201", departsAt = 900_000))
        now = 961_000
        val effects = s.handle(SessionEvent.ArrivalsUpdated(listOf(TrainDto("성수", 300, trainNo = "2203")), receivedAt = now))
        assertEquals(SessionEffect.Alert(AlertContent.ChosenMissed), effects.first())
        assertTrue(SessionEffect.Finished(EndReason.MISSED_CHOSEN) in effects)
        assertEquals(SessionState.Idle, s.state)
    }

    @Test fun chosenStillComingDoesNotReplan() {
        val s = waitingFor(ChosenTrain("2201", departsAt = 900_000))
        s.handle(SessionEvent.ArrivalsUpdated(emptyList(), 0))
        now = 900_000 - settings.departMarginSec * 1000L
        s.handle(SessionEvent.AlarmFired(AlarmId.PreBoarding))
        now += 30_000
        val effects = s.handle(SessionEvent.ArrivalsUpdated(listOf(TrainDto("성수", 30, trainNo = "2201")), now))
        assertFalse(SessionEffect.Alert(AlertContent.Replanned) in effects)
    }

    @Test fun withoutChosenBehavesAsBefore() {
        val s = waiting()
        assertNull((s.state as SessionState.Waiting).chosen)
        assertTrue(
            SessionEffect.Schedule(AlarmId.PreBoarding, 120_000) in s.handle(SessionEvent.ArrivalsUpdated(listOf(t(300), t(600)), receivedAt = 0)),
        )
    }

    @Test fun oldSavedWaitingWithoutChosenDecodes() {
        val json = Json { ignoreUnknownKeys = true; encodeDefaults = false }
        val old = SessionState.Waiting(target, WaitMode.DEPARTURE_TIMING, null, 0, 0, 0, 0, 0, 0)
        val text = json.encodeToString<SessionState>(old)
        assertFalse("chosen" in text)
        assertNull((json.decodeFromString<SessionState>(text) as SessionState.Waiting).chosen)
    }

    // ── 최종 리뷰 #1, #2 ──
    @Test fun chosenLaterThanMaxWaitExtendsDeadline() {
        val departs = 90 * 60_000L // 최대 대기(30분)보다 늦은 열차
        val s = waitingFor(ChosenTrain("2201", departsAt = departs))
        assertTrue((s.state as SessionState.Waiting).deadlineAt > departs + CommuteSession.MISS_GRACE_MS)
    }

    @Test fun staleChosenAtStartIsDropped() {
        // 08:05 열차 경로를 08:07에 시작: 이미 떠난 열차는 고르지 않은 것으로 보고 예전처럼 다음 열차로 안내한다.
        now = 1_000_000
        val s = waitingFor(ChosenTrain("2201", departsAt = 880_000))
        assertNull((s.state as SessionState.Waiting).chosen)
    }

    // --- 맞추던 열차의 예측이 당겨질 때(2026-12-23 조사: 30초 사이 30초 넘게 당겨진 일이 19%) ---

    private fun train(no: String, sec: Int) = TrainDto("성수", sec, trainNo = no)

    /** 걷기 420초 + 여유 60초. 처음 조회에서 500초 뒤 열차에 맞춘 세션. */
    private fun waitingForTrainIn500() = waiting().also {
        it.handle(SessionEvent.ArrivalsUpdated(listOf(train("2101", 500), train("2103", 900)), 0))
        now = 10_000
    }

    @Test fun trainThatMovesUpIntoTheMarginAlertsAtOnce() {
        val s = waitingForTrainIn500()
        val effects = s.handle(SessionEvent.ArrivalsUpdated(listOf(train("2101", 450), train("2103", 890)), now))
        assertTrue(SessionEffect.Alert(AlertContent.LeaveNow(8, "성수")) in effects)
        assertTrue(SessionEffect.CancelAlarm(AlarmId.PreBoarding) in effects) // 예약해 둔 알람이 한 번 더 울리지 않게
        now = 40_000
        assertEquals(listOf(SessionEffect.UpdateOngoing), s.handle(SessionEvent.ArrivalsUpdated(listOf(train("2101", 420), train("2103", 860)), now)))
    }

    @Test fun trainThatMovesUpIsFoundByTimeWhenItsNumberChanges() { // 시간표 번호와 실시간 번호가 다른 2호선
        val s = waitingForTrainIn500()
        val effects = s.handle(SessionEvent.ArrivalsUpdated(listOf(train("6101", 450), train("6103", 890)), now))
        assertTrue(SessionEffect.Alert(AlertContent.LeaveNow(8, "성수")) in effects)
    }

    @Test fun trainThatCannotBeCaughtAnymoreGivesWayToTheNext() {
        val s = waitingForTrainIn500()
        val effects = s.handle(SessionEvent.ArrivalsUpdated(listOf(train("2101", 400), train("2103", 890)), now))
        assertTrue(effects.none { it is SessionEffect.Alert })
        assertTrue(SessionEffect.Schedule(AlarmId.PreBoarding, 420_000) in effects)
    }

    @Test fun trainThatWasAlreadyTooCloseIsNotTakenForTheWaitedOne() {
        val s = waiting()
        s.handle(SessionEvent.ArrivalsUpdated(listOf(train("2101", 470), train("2103", 900)), 0)) // 900초 열차에 맞춘다
        now = 10_000
        val effects = s.handle(SessionEvent.ArrivalsUpdated(listOf(train("2101", 465), train("2103", 890)), now))
        assertTrue(effects.none { it is SessionEffect.Alert })
        assertTrue(SessionEffect.Schedule(AlarmId.PreBoarding, 420_000) in effects)
    }

    // --- 한 번도 알리지 못하고 끝날 때(2026-12-23 조사: 아무 말 없이 끝났다) ---

    private fun CommuteSession.timeoutAlerts() =
        handle(SessionEvent.Timeout).filterIsInstance<SessionEffect.Alert>().map { it.content }

    @Test fun timeoutWithoutAnyArrivalsSaysSo() {
        val s = waiting()
        repeat(3) { s.handle(SessionEvent.ArrivalsFailed) }
        assertEquals(listOf<AlertContent>(AlertContent.NotAlerted(noData = true)), s.timeoutAlerts())
    }

    @Test fun timeoutAfterTheConnectionDropsSaysSo() {
        val s = waiting()
        s.handle(SessionEvent.ArrivalsUpdated(listOf(t(100)), 0))
        repeat(3) { s.handle(SessionEvent.ArrivalsFailed) }
        assertEquals(listOf<AlertContent>(AlertContent.NotAlerted(noData = true)), s.timeoutAlerts())
    }

    @Test fun timeoutWithoutACatchableTrainSaysSo() {
        val s = waiting()
        s.handle(SessionEvent.ArrivalsUpdated(listOf(t(100)), 0))
        assertEquals(listOf<AlertContent>(AlertContent.NotAlerted(noData = false)), s.timeoutAlerts())
    }

    @Test fun timeoutAfterAnAlertStaysQuiet() {
        val s = waiting()
        s.handle(SessionEvent.ArrivalsUpdated(listOf(t(600)), 0))
        now = 120_000
        s.handle(SessionEvent.AlarmFired(AlarmId.PreBoarding))
        now = 700_000
        s.handle(SessionEvent.ArrivalsUpdated(listOf(t(900)), now)) // 그 열차를 놓쳐 다음 열차에 맞춘다
        assertEquals(emptyList<AlertContent>(), s.timeoutAlerts())
    }

    @Test fun cancellingStaysQuiet() =
        assertTrue(waiting().handle(SessionEvent.Cancel).none { it is SessionEffect.Alert })
}
