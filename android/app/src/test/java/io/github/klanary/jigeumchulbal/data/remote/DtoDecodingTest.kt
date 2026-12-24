package io.github.klanary.jigeumchulbal.data.remote

import io.github.klanary.jigeumchulbal.fixtures.SPEC_ARRIVALS_JSON
import io.github.klanary.jigeumchulbal.fixtures.SPEC_ROUTES_JSON
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DtoDecodingTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test fun routesExampleFromSpecDecodes() {
        val route = json.decodeFromString<RoutesDto>(SPEC_ROUTES_JSON).routes.single()
        assertEquals(1980, route.totalSec)
        assertEquals(StepMode.SUBWAY, route.legs[0].steps[1].mode)
        assertEquals(listOf(37.5550, 126.9200), route.legs[0].steps[0].path[0])
        assertEquals(180, route.firstBoarding!!.nextTrains!![0].remainingSec)
    }

    @Test fun arrivalsExampleFromSpecDecodes() {
        val group = json.decodeFromString<ArrivalsDto>(SPEC_ARRIVALS_JSON).groups.single()
        assertEquals("내선", group.direction)
        assertEquals(2, group.trains.size)
    }

    @Test fun candidatesDecode() {
        val step = json.decodeFromString<StepDto>(
            """{"mode":"SUBWAY","durationSec":240,"distanceM":1000,"candidates":[
              {"trainNo":"5301","departsAt":"2026-11-18T08:05:00+09:00","arrivesAt":"2026-11-18T08:09:00+09:00",
               "isExpress":false,"destination":"마천","source":"official","estimated":false},
              {"trainNo":null,"departsAt":"2026-11-18T08:15:00+09:00","arrivesAt":"2026-11-18T08:19:00+09:00",
               "isExpress":true,"destination":null,"source":"measured","estimated":true}]}""",
        )
        val candidates = step.candidates!!
        assertEquals(2, candidates.size)
        assertEquals("2026-11-18T08:09:00+09:00", candidates[0].arrivesAt)
        assertTrue(candidates[1].isExpress && candidates[1].estimated)
        assertNull(candidates[1].trainNo)
    }

    @Test fun nullsAndUnknownFieldsDecode() {
        val dto = json.decodeFromString<NearestDto>("""{"station":null,"extra":1}""")
        assertNull(dto.station)
    }
}
