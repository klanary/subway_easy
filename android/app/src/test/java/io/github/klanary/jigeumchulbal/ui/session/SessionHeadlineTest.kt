package io.github.klanary.jigeumchulbal.ui.session

import io.github.klanary.jigeumchulbal.ui.common.formatClock
import io.github.klanary.jigeumchulbal.session.AlightPoint
import io.github.klanary.jigeumchulbal.session.PointKind
import io.github.klanary.jigeumchulbal.session.SessionState
import io.github.klanary.jigeumchulbal.session.TrainPlan
import io.github.klanary.jigeumchulbal.session.WaitMode
import io.github.klanary.jigeumchulbal.session.WaitTarget
import io.github.klanary.jigeumchulbal.session.ongoingContent
import io.github.klanary.jigeumchulbal.session.sessionHeadline
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class SessionHeadlineTest {
    private val target = WaitTarget("홍대입구", "홍대입구", "2호선", "합정", null)
    private val p = AlightPoint("홍대입구", false, PointKind.FINAL, alightAt = 300_000, alertAt = 180_000, stopsToGo = 2)

    private fun waiting(plan: TrainPlan?, mode: WaitMode = WaitMode.DEPARTURE_TIMING, updatedAt: Long? = 0) =
        SessionState.Waiting(target, mode, null, 420, 60, 180, 120, 0, 1_800_000, plan = plan, updatedAt = updatedAt)

    @Test fun waitingHeadline() {
        val s = SessionState.Waiting(target, WaitMode.DEPARTURE_TIMING, null, 420, 60, 180, 120, 0, 1_800_000,
            plan = TrainPlan(120_000, 600_000, "성수"))
        assertEquals("2분 뒤에 출발하세요", sessionHeadline(s, now = 0))
    }

    @Test fun timeToLeave() =
        assertEquals("지금 출발하세요", sessionHeadline(waiting(TrainPlan(120_000, 600_000, "성수")), now = 120_000))

    @Test fun stationWaitingWithoutDestination() =
        assertEquals("10분 뒤 열차가 도착해요", sessionHeadline(waiting(TrainPlan(120_000, 600_000, null), WaitMode.MINUTES_BEFORE), 0))

    @Test fun stationWaitingSaysWhenTheTrainComes() = assertEquals(
        "4분 뒤 성수행 열차가 도착해요",
        sessionHeadline(waiting(TrainPlan(60_000, 240_000, "성수"), WaitMode.MINUTES_BEFORE), 0),
    )

    /** 화면과 진행 중 알림이 같은 분을 말하고, 남은 시간을 실제보다 길게 말하지 않는다. */
    @Test fun minutesToLeaveNeverPromiseMoreTimeThanThereIs() {
        val s = waiting(TrainPlan(179_000, 239_000, "광운대"))
        val train = "${formatClock(239_000)} 광운대행 열차"
        fun said(now: Long) = sessionHeadline(s, now) to ongoingContent(s, now, exactAlarms = true)!!.text
        assertEquals("2분 뒤에 출발하세요" to "2분 뒤 출발 · $train", said(now = 0))
        assertEquals("1분 뒤에 출발하세요" to "1분 뒤 출발 · $train", said(now = 60_000))
        assertEquals("곧 출발하세요" to "곧 출발 · $train", said(now = 120_000))
        assertEquals("지금 출발하세요" to "지금 출발하세요 · $train", said(now = 179_000))
    }

    @Test fun underAMinuteIsSoon() =
        assertEquals("열차가 곧 도착해요", sessionHeadline(waiting(TrainPlan(0, 59_000, "성수")), now = 0))

    @Test fun trainAlreadyDue() =
        assertEquals("열차가 곧 도착해요", sessionHeadline(waiting(TrainPlan(60_000, 240_000, "성수")), now = 240_000))

    @Test fun waitingWithoutPlan() = assertEquals("탈 수 있는 열차 정보가 없어요", sessionHeadline(waiting(null), 0))

    @Test fun waitingBeforeTheFirstUpdate() =
        assertEquals("열차 정보를 불러오고 있어요", sessionHeadline(waiting(null, updatedAt = null), 0))

    @Test fun ridingSaysWhereToGetOff() =
        assertEquals("홍대입구역에서 내리세요", sessionHeadline(SessionState.Riding(listOf(p)), now = 0))

    /** 내리기 전에 미리 알려도(nextIndex가 넘어가도) 그 역에 닿을 때까지는 그 역을 말한다. */
    @Test fun keepsTheTransferUntilTheTrainArrives() {
        val transfer = AlightPoint("시청", false, PointKind.TRANSFER, alightAt = 200_000, alertAt = 80_000, stopsToGo = 3, nextLine = "2호선")
        val riding = SessionState.Riding(listOf(transfer, p), nextIndex = 1)
        assertEquals("시청역에서 2호선 열차로 갈아타세요", sessionHeadline(riding, now = 199_000))
        assertEquals("홍대입구역에서 내리세요", sessionHeadline(riding, now = 200_000))
        assertEquals("홍대입구역에서 내리세요", sessionHeadline(riding, now = 400_000))
    }

    @Test fun idleHasNoHeadline() = assertNull(sessionHeadline(SessionState.Idle, 0))
}
