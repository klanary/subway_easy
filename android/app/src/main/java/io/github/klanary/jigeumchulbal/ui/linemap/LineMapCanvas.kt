package io.github.klanary.jigeumchulbal.ui.linemap

import android.os.SystemClock
import androidx.compose.ui.graphics.PathOperation
import androidx.compose.ui.geometry.RoundRect
import androidx.compose.animation.core.Animatable
import kotlinx.coroutines.flow.collectLatest
import androidx.compose.runtime.snapshotFlow
import android.graphics.Paint
import android.graphics.Picture
import androidx.compose.animation.core.animate
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.drawIntoCanvas
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay

/** 누르기 판정 반경(재설계 스펙 8): 화면에서 24dp. */
private val HIT_RADIUS = 24.dp

/** 처음 보일 배율과 최대 배율(화면 px / 노선도 px를 dp 기준으로). 역 이름(노선도 20px)이 약 9dp, 24dp가 된다. */
private const val INITIAL_SCALE_PER_DENSITY = 0.45f
private const val MAX_SCALE_PER_DENSITY = 1.2f

/** 경로에 맞출 때의 최대 배율. 한두 정거장 경로에서 주변이 사라지지 않게 한다. */
private const val ROUTE_SCALE_PER_DENSITY = 0.7f

/** 위의 설정 버튼 줄. 고른 역이 그 아래에 오게 한다. */
private val TOP_INSET = 96.dp
private val ROUTE_MARGIN = 48.dp
private const val CAMERA_MS = 400
private const val SHEET_SETTLE_MS = 60L
private const val RIPPLE_MS = 700

/**
 * 끌기·확대·누르기가 되는 노선도. [route]를 그 위에 그리고 나머지는 흐리게 한다.
 * [camera]의 역이 바뀌면 시트([coveredPx])와 위쪽 버튼에 가리지 않는 자리로 옮긴다. 이미 보이는 역 하나면 움직이지 않는다.
 */
@Composable
internal fun LineMapCanvas(
    map: LineMapStations,
    picture: Picture,
    route: MapRoute,
    camera: List<MapStation>,
    coveredPx: () -> Int,
    onStationTap: (MapStation) -> Unit,
    initial: MapTransform? = null,
    onTransformChanged: (MapTransform) -> Unit = {},
    onViewport: (Int, Int) -> Unit = { _, _ -> },
) {
    val density = LocalDensity.current
    val hitRadiusPx = with(density) { HIT_RADIUS.toPx() }
    val tap by rememberUpdatedState(onStationTap)
    var size by remember { mutableStateOf(IntSize.Zero) }
    var transform by remember { mutableStateOf(initial) }
    var touched by remember { mutableStateOf(false) }
    LaunchedEffect(transform) { transform?.let(onTransformChanged) }
    // 시트 위에 남은 좁은 자리에 긴 경로를 맞출 수 있게 전체 보기의 절반까지 줄인다.
    val minScale = if (size == IntSize.Zero) 0f else fitScale(map.width, map.height, size.width.toFloat(), size.height.toFloat()) / 2
    val maxScale = MAX_SCALE_PER_DENSITY * density.density

    LaunchedEffect(size) {
        if (size != IntSize.Zero && transform == null) {
            // 처음에는 서울 도심(시청)을 가운데에 둔다.
            val center = map.find("시청") ?: MapStation("", map.width / 2, map.height / 2)
            transform = MapTransform(INITIAL_SCALE_PER_DENSITY * density.density, 0f, 0f)
                .centerOn(center.x, center.y, size.width.toFloat(), size.height.toFloat())
        }
    }
    LaunchedEffect(camera, size) {
        if (camera.isEmpty() || size == IntSize.Zero) return@LaunchedEffect
        touched = false
        var moving = false
        // 단계가 바뀌거나 열차가 도착하면 시트 높이가 변한다. 높이가 멈출 때마다 맞추되, 사용자가 노선도를 직접 움직이면 그만둔다.
        snapshotFlow { coveredPx() }.collectLatest { covered ->
            delay(SHEET_SETTLE_MS)
            val from = transform ?: return@collectLatest
            val top = with(density) { TOP_INSET.toPx() }
            val margin = with(density) { ROUTE_MARGIN.toPx() }
            val to = cameraFor(camera, from, size, top, covered.toFloat(), margin, density.density, moving) ?: return@collectLatest
            moving = true // 옮기는 중에 시트 높이가 또 변해도 끝까지 간다
            animate(0f, 1f, animationSpec = tween(CAMERA_MS)) { t, _ -> if (!touched) transform = between(from, to, t) }
            moving = false
        }
    }

    val dim = MaterialTheme.colorScheme.background.copy(alpha = 0.6f)
    val lightDim = MaterialTheme.colorScheme.background.copy(alpha = 0.4f)
    val pinColor = MaterialTheme.colorScheme.primary
    val pinText = MaterialTheme.colorScheme.onPrimary
    val labelPaint = remember(density, pinText) { labelPaint(with(density) { 13.sp.toPx() }, pinText) }
    val selectedPaint = remember(density, pinText) { labelPaint(with(density) { 18.sp.toPx() }, pinText) }
    val selected = route.pins.find { it.selected }
    // 고른 순간 역에서 고리가 한 번 퍼진다.
    val ripple = remember { Animatable(1f) }
    LaunchedEffect(selected?.at) {
        if (selected == null) return@LaunchedEffect
        ripple.snapTo(0f)
        ripple.animateTo(1f, tween(RIPPLE_MS))
    }
    Canvas(
        Modifier
            .fillMaxSize()
            .onSizeChanged {
                size = it
                onViewport(it.width, it.height)
            }
            .pointerInput(map, minScale, maxScale) {
                detectTransformGestures { centroid, pan, zoom, _ ->
                    touched = true
                    transform = transform?.zoomAround(centroid.x, centroid.y, zoom, minScale, maxScale)?.pan(pan.x, pan.y)
                }
            }
            .pointerInput(map, minScale, maxScale) {
                fun stationAt(at: Offset): MapStation? {
                    val t = transform ?: return null
                    val (x, y) = t.toMap(at.x, at.y)
                    return hitStation(map.stations, x, y, hitRadiusPx / t.scale)
                }
                var last: MapStation? = null
                var lastAt = 0L
                detectTapGestures(
                    // onTap은 두 번 누르기인지 보느라 0.3초 늦다. 역은 손을 떼자마자 연다. 같은 역을 연달아 누른 것은 한 번으로 친다.
                    onPress = { at ->
                        val station = stationAt(at)
                        if (tryAwaitRelease() && station != null) {
                            val now = SystemClock.uptimeMillis()
                            if (station != last || now - lastAt > viewConfiguration.doubleTapTimeoutMillis) tap(station)
                            last = station
                            lastAt = now
                        }
                    },
                    onDoubleTap = { at ->
                        if (stationAt(at) == null) {
                            touched = true
                            transform = transform?.zoomAround(at.x, at.y, 2f, minScale, maxScale)
                        }
                    },
                )
            },
    ) {
        val t = transform ?: return@Canvas
        drawIntoCanvas { canvas ->
            val native = canvas.nativeCanvas
            native.save()
            native.translate(t.offsetX, t.offsetY)
            native.scale(t.scale, t.scale)
            native.drawPicture(picture)
            native.restore()
        }
        if (route.lines.isNotEmpty()) drawRect(dim) else if (selected != null) drawRect(lightDim)
        route.lines.forEach { drawLine(it, t) }
        route.pins.forEach {
            if (it.selected) drawSelectedPin(it, t, pinColor, selectedPaint, ripple.value) else drawPin(it, t, pinColor, labelPaint)
        }
    }
}

/** 역 하나면 보일 때는 그대로(null), 안 보이면 가운데로. 여럿이면 모두 들어오게 맞춘다. */
private fun cameraFor(
    points: List<MapStation>, from: MapTransform, size: IntSize, top: Float, covered: Float, margin: Float, density: Float, moving: Boolean,
): MapTransform? {
    val width = size.width.toFloat()
    val height = size.height - top - covered
    val one = points.singleOrNull() ?: return fitPoints(points, width, height, margin, ROUTE_SCALE_PER_DENSITY * density)?.pan(0f, top)
    val readable = maxOf(from.scale, INITIAL_SCALE_PER_DENSITY * density)
    val (x, y) = from.toScreen(one.x, one.y)
    val visible = x in margin..(width - margin) && y in (top + margin / 2)..(top + height - margin / 2)
    if (height <= 0 || (!moving && visible && readable == from.scale)) return null
    return from.copy(scale = readable).centerOn(one.x, one.y, width, height).pan(0f, top)
}

private fun MapStation.on(t: MapTransform): Offset = t.toScreen(x, y).let { (x, y) -> Offset(x, y) }

/** 호선 색 선에 흰 테두리와 역 점. */
private fun DrawScope.drawLine(line: MapLine, t: MapTransform) {
    val points = line.points.map { it.on(t) }
    val path = Path().apply {
        moveTo(points[0].x, points[0].y)
        points.drop(1).forEach { lineTo(it.x, it.y) }
    }
    val width = 6.dp.toPx()
    fun stroke(w: Float) = Stroke(w, cap = StrokeCap.Round, join = StrokeJoin.Round)
    drawPath(path, Color.White, style = stroke(width + 4.dp.toPx()))
    drawPath(path, Color(line.color), style = stroke(width))
    points.forEach { drawCircle(Color.White, 2.dp.toPx(), it) }
}

/** 고른 역: 테두리 있는 점과 그 위의 이름표. */
private fun DrawScope.drawPin(pin: MapPin, t: MapTransform, color: Color, text: Paint) {
    val at = pin.at.on(t)
    drawCircle(Color.White, 9.dp.toPx(), at)
    drawCircle(color, 6.dp.toPx(), at)
    val w = text.measureText(pin.label) + 16.dp.toPx()
    val h = text.textSize + 10.dp.toPx()
    val topLeft = Offset(at.x - w / 2, at.y - 14.dp.toPx() - h)
    drawRoundRect(color, topLeft, Size(w, h), CornerRadius(h / 2))
    drawIntoCanvas { it.nativeCanvas.drawText(pin.label, at.x, topLeft.y + h / 2 - (text.ascent() + text.descent()) / 2, text) }
}

private fun labelPaint(size: Float, color: Color) = Paint(Paint.ANTI_ALIAS_FLAG).apply {
    textSize = size
    textAlign = Paint.Align.CENTER
    isFakeBoldText = true
    this.color = color.toArgb()
}

/** 시트를 연 역: 큰 과녁 점과, 꼬리가 그 점을 가리키는 큰 이름표. 흰 테두리로 노선 색과 떼어 놓는다. */
private fun DrawScope.drawSelectedPin(pin: MapPin, t: MapTransform, color: Color, text: Paint, ripple: Float) {
    val at = pin.at.on(t)
    if (ripple < 1f) drawCircle(color.copy(alpha = 0.45f * (1f - ripple)), 14.dp.toPx() + 34.dp.toPx() * ripple, at)
    drawCircle(Color.White, 14.dp.toPx(), at)
    drawCircle(color, 11.dp.toPx(), at)
    drawCircle(Color.White, 4.5.dp.toPx(), at)
    val w = text.measureText(pin.label) + 28.dp.toPx()
    val h = text.textSize + 16.dp.toPx()
    val tail = 8.dp.toPx()
    val bottom = at.y - 17.dp.toPx() - tail
    // 화면 가장자리의 역도 이름이 잘리지 않게 이름표만 안쪽으로 민다.
    val edge = 8.dp.toPx()
    val left = if (w + 2 * edge < size.width) (at.x - w / 2).coerceIn(edge, size.width - w - edge) else at.x - w / 2
    val bubble = Path().apply {
        addRoundRect(RoundRect(left, bottom - h, left + w, bottom, CornerRadius(h / 2)))
        val tip = Path().apply {
            moveTo(at.x - tail, bottom - 1f)
            lineTo(at.x + tail, bottom - 1f)
            lineTo(at.x, bottom + tail)
            close()
        }
        op(this, tip, PathOperation.Union)
    }
    drawPath(bubble, Color.White, style = Stroke(5.dp.toPx(), join = StrokeJoin.Round))
    drawPath(bubble, color)
    drawIntoCanvas { it.nativeCanvas.drawText(pin.label, left + w / 2, bottom - h / 2 - (text.ascent() + text.descent()) / 2, text) }
}
