package io.github.klanary.jigeumchulbal.data.remote

import io.github.klanary.jigeumchulbal.ui.common.Copy
import java.io.IOException
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.currentTime
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import retrofit2.HttpException
import retrofit2.Response

/** 잠든 무료 서버가 깨어날 때까지 다시 묻기(2026-12-22 Render 앞단 429 조사). */
@OptIn(ExperimentalCoroutinesApi::class)
class ApiCallerTest {
    private val caller = ApiCaller(Json { ignoreUnknownKeys = true }, NetworkMonitor { true })
    private var calls = 0

    private fun httpError(code: Int, body: String) =
        HttpException(Response.error<Any>(code, body.toResponseBody("text/html".toMediaType())))

    private fun ourError(code: String) = """{"error":{"code":"$code","message":"서버 문구"}}"""

    /** 처음 [failures]번은 [error]를 던지고 그다음부터 값을 준다. */
    private fun answer(failures: Int, error: () -> Exception): String {
        calls++
        if (calls <= failures) throw error()
        return "값"
    }

    @Test fun asksAgainWhileTheFrontBlocksTheSleepingServer() = runTest {
        val result = caller { answer(3) { httpError(429, "<!DOCTYPE html>Just a moment...") } }
        assertEquals(ApiResult.Ok("값"), result)
        assertEquals(4, calls)
        assertFalse(caller.waking.value)
    }

    @Test fun asksAgainWhileRoutesAreNotReady() = runTest {
        assertEquals(ApiResult.Ok("값"), caller { answer(1) { httpError(503, ourError("ROUTES_NOT_READY")) } })
    }

    @Test fun saysWakingOnlyWhileWaiting() = runTest {
        val job = launch { caller { answer(1) { httpError(503, "<html>") } } }
        runCurrent()
        assertTrue(caller.waking.value)
        job.join()
        assertFalse(caller.waking.value)
    }

    @Test fun leavingTheScreenStopsWaiting() = runTest {
        val job = launch { caller { answer(99) { httpError(503, "<html>") } } }
        runCurrent()
        job.cancel()
        job.join()
        assertFalse(caller.waking.value)
        assertEquals(1, calls)
    }

    @Test fun waitsOutATwoMinuteBlock() = runTest {
        // 2026-12-22에 잰 막힘은 2분쯤 이어졌고, 막힌 요청으로는 서버가 깨어나지 않았다.
        val result = caller { answer(if (currentTime < 125_000) 99 else 0) { httpError(429, "<html>") } }
        assertEquals(ApiResult.Ok("값"), result)
    }

    @Test fun givesUpWithinThreeMinutes() = runTest {
        val result = caller { answer(99) { httpError(429, "<html>") } }
        assertEquals(ApiResult.Err(ApiError.Server("HTTP_429", null, Copy.SERVER_PROBLEM)), result)
        assertTrue("$currentTime ms", currentTime in 120_000..180_000)
    }

    @Test fun realAnswersAreNotAskedAgain() = runTest {
        val errors = listOf(
            httpError(429, ourError("RATE_LIMITED")), // 우리 서버의 요청 제한: 다시 물으면 더 나빠진다
            httpError(503, ourError("QUOTA_EXCEEDED")),
            httpError(404, ourError("NO_ROUTE")),
            httpError(500, "<html>"),
            IOException("끊김"),
        )
        errors.forEach { e -> caller { answer(99) { e } } }
        assertEquals(errors.size, calls)
        assertEquals(0, currentTime)
    }

    @Test fun backgroundCallerAnswersAtOnce() = runTest {
        // 통학 알림의 대기 조회는 스스로 주기적으로 다시 묻는다. 여기서 붙잡으면 알림이 늦는다.
        val once = ApiCaller(Json, NetworkMonitor { true }, wakeDelaysMs = emptyList())
        once { answer(99) { httpError(429, "<html>") } }
        assertEquals(1, calls)
        assertEquals(0, currentTime)
    }
}
