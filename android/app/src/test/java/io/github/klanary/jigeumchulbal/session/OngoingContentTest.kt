package io.github.klanary.jigeumchulbal.session

import io.github.klanary.jigeumchulbal.ui.common.formatClock
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class OngoingContentTest {
    private val target = WaitTarget("홍대입구", "홍대입구", "2호선", "합정", null)

    private fun waiting(
        plan: TrainPlan?,
        failures: Int = 0,
        mode: WaitMode = WaitMode.DEPARTURE_TIMING,
        updatedAt: Long? = 0,
        target: WaitTarget = this.target,
    ) = SessionState.Waiting(
        target, mode, null, 420, 60, 180, 120, startedAt = 0, deadlineAt = 1_800_000,
        plan = plan, failures = failures, updatedAt = updatedAt,
    )

    private fun point(name: String, alightAt: Long, stops: Int = 2) =
        AlightPoint(name, false, PointKind.FINAL, alightAt = alightAt, alertAt = alightAt - 120_000, stopsToGo = stops)

    @Test fun waitingDepartureText() {
        val c = ongoingContent(waiting(TrainPlan(420_000, 900_000, "성수")), now = 0, exactAlarms = true)!!
        assertEquals("홍대입구 2호선 합정 방면" to "7분 뒤 출발 · ${formatClock(900_000)} 성수행 열차", c.title to c.text)
        assertEquals(listOf(SessionAction.BOARDED, SessionAction.CANCEL), c.actions)
        assertNull(c.subText)
        assertNull(c.countdownTo)
    }

    @Test fun waitingWithoutPlan() = assertEquals("탈 수 있는 열차 정보가 없어요", ongoingContent(waiting(null), 0, true)!!.text)

    /** 연결이 끊겨도 알던 열차는 지우지 않고, 끊겼다는 말을 함께 보인다(디자인 원칙 5). */
    @Test fun threeFailuresKeepTheLastTrain() {
        val c = ongoingContent(waiting(TrainPlan(420_000, 900_000, null), failures = 3), 0, exactAlarms = false)!!
        assertEquals("7분 뒤 출발 · ${formatClock(900_000)} 열차", c.text)
        assertEquals("실시간 정보 연결 끊김 · 알림이 늦을 수 있어요", c.subText)
        assertEquals("실시간 정보 연결 끊김", ongoingContent(waiting(null, failures = 3), 0, true)!!.text)
    }

    @Test fun beforeTheFirstUpdateSaysLoading() =
        assertEquals("열차 정보를 불러오고 있어요", ongoingContent(waiting(null, updatedAt = null), 0, true)!!.text)

    @Test fun departureTimePassedSaysLeaveNow() =
        assertEquals(
            "지금 출발하세요 · ${formatClock(900_000)} 성수행 열차",
            ongoingContent(waiting(TrainPlan(420_000, 900_000, "성수"), updatedAt = 420_000), now = 420_000, exactAlarms = true)!!.text,
        )

    /** 조회와 조회 사이에도 줄어든다. */
    @Test fun countsDownBetweenUpdates() =
        assertEquals(
            "6분 뒤 출발 · ${formatClock(900_000)} 열차",
            ongoingContent(waiting(TrainPlan(420_000, 900_000, null)), now = 60_000, exactAlarms = true)!!.text,
        )

    @Test fun minutesBeforeText() =
        assertEquals(
            "${formatClock(240_000)} 성수행 열차 · 3분 전에 알려 드려요",
            ongoingContent(waiting(TrainPlan(60_000, 240_000, "성수"), mode = WaitMode.MINUTES_BEFORE), 0, true)!!.text,
        )

    @Test fun titleWithoutTowards() =
        assertEquals(
            "홍대입구 2호선",
            ongoingContent(waiting(null, target = target.copy(towards = null)), 0, true)!!.title,
        )

    @Test fun ridingCountdown() {
        val p = AlightPoint("홍대입구", false, PointKind.FINAL, alightAt = 300_000, alertAt = 180_000, stopsToGo = 2)
        val c = ongoingContent(SessionState.Riding(listOf(p)), now = 0, exactAlarms = false)!!
        assertEquals(listOf("홍대입구역까지 2정거장", "약 5분", "알림이 늦을 수 있어요"), listOf(c.title, c.text, c.subText))
        assertEquals(300_000L, c.countdownTo)
        assertEquals(listOf(SessionAction.CANCEL), c.actions)
    }

    @Test fun ridingNeverPromisesMoreTimeThanThereIs() {
        fun left(now: Long) = ongoingContent(SessionState.Riding(listOf(point("홍대입구", 300_000))), now, true)!!.text
        assertEquals(listOf("약 4분", "약 1분", "곧 도착해요"), listOf(left(1_000), left(240_000), left(241_000)))
    }

    @Test fun ridingShowsTheNextPointThenTheLast() {
        val points = listOf(point("신도림", 300_000, stops = 3), point("홍대입구", 900_000, stops = 5))
        assertEquals("홍대입구역까지 5정거장", ongoingContent(SessionState.Riding(points, nextIndex = 1), 0, true)!!.title)
        assertEquals("홍대입구역까지 5정거장", ongoingContent(SessionState.Riding(points, nextIndex = 2), 0, true)!!.title)
    }

    @Test fun ridingPastTheAlightTimeStopsTheCountdown() {
        val c = ongoingContent(SessionState.Riding(listOf(point("홍대입구", 300_000)), nextIndex = 1), now = 300_000, exactAlarms = true)!!
        assertEquals("곧 도착해요", c.text)
        assertNull(c.countdownTo)
    }

    @Test fun idleHasNoOngoingNotification() = assertNull(ongoingContent(SessionState.Idle, 0, true))

    @Test fun aTrainKnownOnlyFromTheTimetableSaysSo() { // 제품 원칙 2
        fun text(basis: String) = ongoingContent(waiting(TrainPlan(420_000, 900_000, "성수", basis = basis)), 0, true)!!.text
        assertEquals("7분 뒤 출발 · ${formatClock(900_000)} 성수행 열차(시간표)", text("timetable"))
        assertEquals("7분 뒤 출발 · ${formatClock(900_000)} 성수행 열차(운행 기록)", text("measured"))
        assertEquals("7분 뒤 출발 · ${formatClock(900_000)} 성수행 열차", text("position"))
    }

    /** 조회를 시작할 때까지는 이 알림을 고쳐 쓰지 않는다. 줄어드는 분 대신 시각을 적는다. */
    @Test fun aTrainHoursAwayShowsWhenItWillRing() {
        val state = waiting(TrainPlan(25_140_000, 25_200_000, null, basis = "timetable"), updatedAt = null).copy(watchFrom = 23_340_000)
        assertEquals("${formatClock(25_140_000)}에 알려 드려요 · ${formatClock(25_200_000)} 열차(시간표)", ongoingContent(state, 0, true)!!.text)
    }
}
