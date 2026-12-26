package io.github.klanary.jigeumchulbal.ui.routedetail

import io.github.klanary.jigeumchulbal.data.remote.CandidateDto
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.assertFalse
import org.junit.Test

/** 열차의 떠나는 시각을 읽고 견준다(미뤄 둔 문제 #8, #11). */
class TrainLineTest {
    @Test fun departedWhenBeforeNow() {
        val train = CandidateDto(trainNo = "5301", departsAt = "2026-11-18T08:05:00+09:00", arrivesAt = "2026-11-18T08:09:00+09:00")
        val now = java.time.Instant.parse("2026-11-17T23:06:00Z").toEpochMilli() // 08:06 KST
        assertTrue(isDeparted(train, now))
        assertFalse(isDeparted(train, now - 120_000))
    }

    @Test fun clockTimeParsesIsoWithoutFixedLayout() {
        assertEquals("08:05", clockTime("2026-11-18T08:05+09:00"))
        assertEquals("08:05", clockTime("2026-11-18T08:05:30.5+09:00"))
    }
}
