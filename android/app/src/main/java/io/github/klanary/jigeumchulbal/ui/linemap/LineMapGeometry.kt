package io.github.klanary.jigeumchulbal.ui.linemap

import kotlin.math.hypot
import kotlin.math.min

// 노선도 화면의 좌표 계산(재설계 스펙 4.1, 8). 안드로이드 API 없이 테스트한다.
// 화면 좌표 = 지도 좌표 × scale + offset. 지도 좌표는 노선도 SVG의 좌표다.

data class MapTransform(val scale: Float, val offsetX: Float, val offsetY: Float) {
    fun toMap(screenX: Float, screenY: Float): Pair<Float, Float> =
        (screenX - offsetX) / scale to (screenY - offsetY) / scale

    fun toScreen(mapX: Float, mapY: Float): Pair<Float, Float> = mapX * scale + offsetX to mapY * scale + offsetY

    /** 화면의 한 점(손가락 사이 등)을 그대로 둔 채 [factor]배 확대·축소한다. 배율은 [min]~[max]로 제한한다. */
    fun zoomAround(focusX: Float, focusY: Float, factor: Float, min: Float = 0.5f, max: Float = 4f): MapTransform {
        val next = (scale * factor).coerceIn(min, max)
        val (mapX, mapY) = toMap(focusX, focusY)
        return MapTransform(next, focusX - mapX * next, focusY - mapY * next)
    }

    fun pan(dx: Float, dy: Float): MapTransform = copy(offsetX = offsetX + dx, offsetY = offsetY + dy)

    /** 지도의 (x, y)를 화면 가운데에 둔다. */
    fun centerOn(x: Float, y: Float, viewW: Float, viewH: Float): MapTransform =
        copy(offsetX = viewW / 2 - x * scale, offsetY = viewH / 2 - y * scale)
}

/** 노선도 전체가 화면에 들어가는 배율. 축소의 하한이다. */
fun fitScale(mapW: Float, mapH: Float, viewW: Float, viewH: Float): Float = min(viewW / mapW, viewH / mapH)

/** 누른 점(지도 좌표)에서 [radiusMap] 안의 가장 가까운 역. 없으면 null. */
fun hitStation(stations: List<MapStation>, mapX: Float, mapY: Float, radiusMap: Float): MapStation? =
    stations
        .map { it to hypot(it.x - mapX, it.y - mapY) }
        .filter { it.second <= radiusMap }
        .minByOrNull { it.second }
        ?.first

/** [points]가 모두 보이는 가운데 위치와 배율. 가장자리에 [margin]px을 남기고 [maxScale]보다 키우지 않는다. */
fun fitPoints(points: List<MapStation>, viewW: Float, viewH: Float, margin: Float, maxScale: Float): MapTransform? {
    if (points.isEmpty() || viewW <= 2 * margin || viewH <= 2 * margin) return null
    val left = points.minOf { it.x }
    val right = points.maxOf { it.x }
    val top = points.minOf { it.y }
    val bottom = points.maxOf { it.y }
    val scale = minOf(maxScale, (viewW - 2 * margin) / maxOf(right - left, 1f), (viewH - 2 * margin) / maxOf(bottom - top, 1f))
    return MapTransform(scale, 0f, 0f).centerOn((left + right) / 2, (top + bottom) / 2, viewW, viewH)
}

/** 두 위치 사이([t] 0~1). 역을 고르면 노선도가 어디로 옮겨 가는지 보이게 한다. */
fun between(from: MapTransform, to: MapTransform, t: Float) = MapTransform(
    from.scale + (to.scale - from.scale) * t,
    from.offsetX + (to.offsetX - from.offsetX) * t,
    from.offsetY + (to.offsetY - from.offsetY) * t,
)

/** 제자리에서 얼마나 옮기고 줄여 그리나(위쪽 가운데가 기준). */
data class PanelPose(val x: Float, val y: Float, val scale: Float)

private const val PANEL_SEED_SCALE = 0.12f

/**
 * 화면 아래에 놓인 높이 [panelHeight]의 패널이 역([station], 화면 좌표)에서 나온 정도 [progress](0 = 역, 1 = 제자리)의 모습.
 * 역이 화면 밖이거나 모르면 아래에서 올라온다. 1을 넘으면 조금 더 내려갔다 돌아오되 커지지는 않는다.
 */
fun panelFrom(station: Pair<Float, Float>?, width: Float, height: Float, panelHeight: Float, progress: Float): PanelPose {
    val left = 1f - progress
    val seen = station?.takeIf { (x, y) -> x in 0f..width && y in 0f..height } ?: return PanelPose(0f, panelHeight * left.coerceAtLeast(0f), 1f)
    val scale = (PANEL_SEED_SCALE + (1f - PANEL_SEED_SCALE) * progress).coerceAtMost(1f)
    return PanelPose((seen.first - width / 2) * left, (seen.second - (height - panelHeight)) * left, scale)
}
