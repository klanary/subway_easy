package io.github.klanary.jigeumchulbal.ui.linemap

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/** 노선도 위 역의 위치(노선도 SVG 좌표). [id]는 서버의 역 id다. */
@Serializable
data class MapStation(val id: String, val x: Float, val y: Float) {
    val name: String get() = stationName(id)
}

/** 화면에 쓰는 역 이름. id에 "역"이 빠진 곳은 서울역뿐이다. */
fun stationName(id: String): String = if (id == "서울") "서울역" else id.substringBefore("(")

/** assets/linemap/stations.json: server/scripts/build_linemap.py가 만든다(재설계 스펙 8). */
@Serializable
data class LineMapStations(val width: Float, val height: Float, val stations: List<MapStation>) {
    fun find(id: String): MapStation? = stations.firstOrNull { it.id == id }

    /**
     * 서버가 경로에 적는 역 이름으로 찾는다. 이름은 id와 다를 수 있다: "잠실(송파구청)"은 잠실, "서울역"은 서울,
     * 경의중앙선의 "양평"은 "양평(경의중앙선)".
     */
    fun findByName(name: String, line: String?): MapStation? {
        val bare = name.substringBefore("(")
        return find("$name($line)") ?: find(name) ?: find(bare) ?: find(bare.removeSuffix("역"))
    }
}

private val json = Json { ignoreUnknownKeys = true }

fun parseLineMapStations(text: String): LineMapStations = json.decodeFromString(text)

const val LINEMAP_SVG_ASSET = "linemap/linemap.svg"
const val LINEMAP_STATIONS_ASSET = "linemap/stations.json"
