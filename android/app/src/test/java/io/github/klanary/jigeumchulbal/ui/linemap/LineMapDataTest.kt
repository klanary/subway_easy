package io.github.klanary.jigeumchulbal.ui.linemap

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class LineMapDataTest {
    @Test fun parsesStationTable() {
        val data = parseLineMapStations("""{"width":100,"height":200,"stations":[{"id":"공덕","x":1.5,"y":2}]}""")
        assertEquals(100f to 200f, data.width to data.height)
        assertEquals(listOf(MapStation("공덕", 1.5f, 2f)), data.stations)
    }

    /** 앱에 넣은 역 위치표(server/scripts/build_linemap.py가 만든 것)가 노선도 안의 600개 넘는 역을 갖는다. */
    @Test fun bundledMapCoversStations() {
        val data = parseLineMapStations(File("src/main/assets/linemap/stations.json").readText())
        assertTrue(data.stations.size > 600)
        assertTrue(data.stations.all { it.x in 0f..data.width && it.y in 0f..data.height })
        assertTrue(data.stations.any { it.id == "시청" })
    }

    /** 서버는 지나는 역을 id가 아니라 이름으로 준다(2026-12-24: 잠실·양재·서울역이 노선도의 길에서 빠졌다). */
    @Test fun findsStationsByTheNamesTheServerSends() {
        val data = parseLineMapStations(File("src/main/assets/linemap/stations.json").readText())
        fun id(name: String, line: String) = data.findByName(name, line)?.id
        assertEquals("잠실", id("잠실(송파구청)", "2호선"))
        assertEquals("총신대입구", id("총신대입구(이수)", "4호선"))
        assertEquals("서울", id("서울역", "1호선"))
        assertEquals("양평", id("양평", "5호선"))
        assertEquals("양평(경의중앙선)", id("양평", "경의중앙선"))
        assertEquals(null, id("없는역", "1호선"))
        assertEquals("서울역", data.find("서울")!!.name)
    }
}
