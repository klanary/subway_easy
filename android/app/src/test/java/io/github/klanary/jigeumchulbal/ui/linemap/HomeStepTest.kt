package io.github.klanary.jigeumchulbal.ui.linemap

import io.github.klanary.jigeumchulbal.data.model.StationRef
import io.github.klanary.jigeumchulbal.data.remote.LegDto
import io.github.klanary.jigeumchulbal.data.remote.RouteDto
import io.github.klanary.jigeumchulbal.data.remote.StepDto
import io.github.klanary.jigeumchulbal.data.remote.StepMode
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class HomeStepTest {
    private val mapo = StationRef("마포", "마포")
    private val gongdeok = StationRef("공덕", "공덕")
    private val half = TripDraft(from = mapo)
    private val full = TripDraft(from = mapo, to = gongdeok)

    @Test fun startsIdle() = assertEquals(HomeStep.Idle, homeStep(null, TripDraft(), sessionActive = false))
    @Test fun oneEndMeansChoosing() = assertEquals(HomeStep.Choosing(half), homeStep(null, half, false))
    @Test fun bothEndsMeanRoutes() = assertEquals(HomeStep.Routes(full), homeStep(null, full, false))
    @Test fun runningSessionReplacesIdle() = assertEquals(HomeStep.Session, homeStep(null, TripDraft(), true))

    /** 알림이 도는 중에도 다른 역을 보거나 새 경로를 찾을 수 있다. */
    @Test fun whatTheUserJustDidComesBeforeTheSession() {
        assertEquals(HomeStep.Routes(full), homeStep(null, full, true))
        assertEquals(HomeStep.Station("시청"), homeStep("시청", full, true))
    }

    /** 검색은 어느 단계 위에서든 열리고, 닫으면 하던 단계로 돌아간다. */
    @Test fun openSearchComesFirst() {
        val search = HomeStep.Search(TripRole.VIA)
        assertEquals(search, homeStep(null, half, false, search))
        assertEquals(search, homeStep(null, full, true, search))
    }

    @Test fun pickingTheSameStationMovesItInsteadOfDuplicating() {
        assertEquals(TripDraft(to = mapo), half.put(TripRole.TO, mapo))
        assertEquals(TripDraft(from = gongdeok), full.put(TripRole.FROM, gongdeok))
    }

    private val map = LineMapStations(100f, 100f, listOf(MapStation("마포", 0f, 0f), MapStation("공덕", 10f, 0f), MapStation("애오개", 20f, 0f)))
    private fun route(vararg stops: String) = RouteDto(
        id = "r", type = "SUBWAY", totalSec = 60, distanceM = 0, transfers = 0,
        legs = listOf(LegDto(listOf(StepDto(StepMode.WALK, 60, 10), StepDto(StepMode.SUBWAY, 60, 0, lineName = "5호선", stops = stops.toList())))),
    )

    @Test fun routeIsDrawnThroughItsStops() {
        val drawn = mapRoute(map, full, route("마포", "공덕", "애오개"))
        assertEquals(listOf("마포", "공덕", "애오개"), drawn.lines.single().points.map { it.id })
        assertEquals(listOf("출발 마포", "도착 공덕"), drawn.pins.map { it.label })
    }

    @Test fun stationsMissingFromTheMapAreSkipped() {
        assertEquals(listOf("마포", "애오개"), mapRoute(map, full, route("마포", "없는역", "애오개")).lines.single().points.map { it.id })
        assertTrue(mapRoute(map, full, route("없는역", "공덕")).lines.isEmpty())
    }

    @Test fun fitKeepsEveryPointInsideTheMargin() {
        val points = listOf(MapStation("a", 100f, 200f), MapStation("b", 900f, 700f))
        val t = fitPoints(points, 400f, 600f, margin = 40f, maxScale = 2f)!!
        points.map { t.toScreen(it.x, it.y) }.forEach { (x, y) ->
            assertTrue("$x", x in 39.9f..360.1f)
            assertTrue("$y", y in 39.9f..560.1f)
        }
    }

    @Test fun fitOfOnePointUsesTheLargestScale() = assertEquals(2f, fitPoints(map.stations.take(1), 400f, 600f, 40f, 2f)!!.scale)
    @Test fun nothingToFitOrNoRoomLeft() {
        assertNull(fitPoints(emptyList(), 400f, 600f, 40f, 2f))
        assertNull(fitPoints(map.stations, 400f, 60f, 40f, 2f))
    }

    @Test fun openedStationStandsOutAndKeepsItsRole() {
        val plain = mapRoute(map, full, null)
        assertEquals(MapPin(map.find("애오개")!!, "애오개", selected = true), plain.select(map.find("애오개")).pins.last())
        val origin = plain.select(map.find("마포")).pins
        assertEquals(listOf("도착 공덕" to false, "출발 마포" to true), origin.map { it.label to it.selected })
        assertEquals(plain, plain.select(null))
    }
}
