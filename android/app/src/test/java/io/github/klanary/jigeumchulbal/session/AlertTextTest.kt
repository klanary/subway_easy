package io.github.klanary.jigeumchulbal.session

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AlertTextTest {
    @Test fun leaveNow() = assertEquals("지금 출발하세요" to "8분 뒤 성수행 열차", alertText(AlertContent.LeaveNow(8, "성수")))

    @Test fun leaveNowWithoutDestination() = assertEquals("8분 뒤 열차", alertText(AlertContent.LeaveNow(8, null)).second)

    /** 예측이 당겨져 열차가 이미 들어오는 때. "0분 뒤"라고 하지 않는다. */
    @Test fun trainArrivingNow() {
        assertEquals("지금 출발하세요" to "곧 도착하는 광운대행 열차", alertText(AlertContent.LeaveNow(0, "광운대")))
        assertEquals("곧 도착하는 열차", alertText(AlertContent.TrainSoon(0, null)).second)
    }

    @Test fun trainSoon() = assertEquals("열차가 곧 도착해요" to "3분 뒤 성수행 열차", alertText(AlertContent.TrainSoon(3, "성수")))

    @Test fun transferAlight() = assertEquals(
        "곧 시청역이에요" to "1호선 환승 준비를 하세요",
        alertText(AlertContent.AlightSoon(AlightPoint("시청", false, PointKind.TRANSFER, 0, 0, 3, nextLine = "1호선"))),
    )

    @Test fun transferWithoutNextLine() = assertEquals(
        "환승 준비를 하세요",
        alertText(AlertContent.AlightSoon(AlightPoint("시청", false, PointKind.TRANSFER, 0, 0, 3))).second,
    )

    @Test fun busFinalAlight() = assertEquals(
        "곧 신촌오거리 정류장이에요" to "내릴 준비를 하세요",
        alertText(AlertContent.AlightSoon(AlightPoint("신촌오거리", true, PointKind.FINAL, 0, 0, 4))),
    )

    @Test fun viaAlight() = assertEquals(
        "곧 강남역이에요" to "내릴 준비를 하세요",
        alertText(AlertContent.AlightSoon(AlightPoint("강남", false, PointKind.VIA, 0, 0, 2))),
    )

    @Test fun replanned() = assertEquals(
        "다음 열차 기준으로 다시 안내할게요" to "출발할 시각이 되면 다시 알려 드려요",
        alertText(AlertContent.Replanned),
    )

    @Test fun waitingInterrupted() = assertEquals(
        "대기 알림이 중단됐어요" to "기기가 다시 켜져 승차 전 알림을 멈췄어요. 필요하면 다시 시작해 주세요",
        alertText(AlertContent.WaitingInterrupted),
    )


    @Test fun chosenMissed() = assertEquals(
        "고른 열차를 놓쳤어요" to "이미 타셨다면 무시하세요. 아니면 경로에서 다른 열차를 골라 다시 시작해 주세요",
        alertText(AlertContent.ChosenMissed),
    )

    @Test fun notAlertedTellsWhy() {
        assertEquals(
            "통학 알림을 드리지 못했어요" to "열차 정보를 받지 못했어요. 앱에서 열차를 확인해 주세요",
            alertText(AlertContent.NotAlerted(noData = true)),
        )
        assertEquals(
            "통학 알림을 드리지 못했어요" to "기다리는 동안 맞출 열차를 찾지 못했어요. 앱에서 열차를 확인해 주세요",
            alertText(AlertContent.NotAlerted(noData = false)),
        )
    }

    @Test fun aTrainKnownOnlyFromTheTimetableSaysSo() { // 제품 원칙 2
        assertEquals("지금 출발하세요" to "2분 뒤 성수행 열차(시간표)", alertText(AlertContent.LeaveNow(2, "성수", "timetable")))
        assertEquals("열차가 곧 도착해요" to "2분 뒤 열차(운행 기록)", alertText(AlertContent.TrainSoon(2, null, "measured")))
    }

    @Test fun noConnectionSaysWhatHappensNext() {
        val (title, text) = alertText(AlertContent.NoConnection)
        assertEquals("열차 정보를 받지 못하고 있어요", title)
        assertTrue("다시 알려 드려요" in text)
    }
}
