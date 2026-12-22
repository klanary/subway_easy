package io.github.klanary.jigeumchulbal.data.remote

import io.github.klanary.jigeumchulbal.ui.common.Copy
import java.io.IOException
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.Json
import retrofit2.HttpException

/** 화면이 구분해서 보여줄 오류 종류(스펙 4.5). */
sealed interface ApiError {
    /** 기기가 인터넷에 연결돼 있지 않다. */
    data object Offline : ApiError

    /** 연결은 있지만 서버에 닿지 못했다(시간 초과 등). */
    data object Network : ApiError

    /** 서버가 스펙 6.3 형식으로 돌려준 오류. message는 사용자에게 그대로 보여준다. */
    data class Server(val code: String, val reason: String?, val message: String) : ApiError

    data class Unexpected(val cause: Throwable) : ApiError
}

sealed interface ApiResult<out T> {
    data class Ok<T>(val value: T) : ApiResult<T>

    data class Err(val error: ApiError) : ApiResult<Nothing>
}

/**
 * 서버 호출을 [ApiResult]로 바꾼다. 코루틴 취소는 오류가 아니므로 그대로 다시 던진다
 * (화면을 떠날 때 오류가 뜨거나 자동 갱신이 멈추지 않는 문제를 막는다).
 */
suspend fun <T> safeApiCall(json: Json, network: NetworkMonitor, block: suspend () -> T): ApiResult<T> =
    try {
        ApiResult.Ok(block())
    } catch (e: CancellationException) {
        throw e
    } catch (e: HttpException) {
        ApiResult.Err(e.toServerError(json))
    } catch (e: IOException) {
        ApiResult.Err(if (network.isOnline()) ApiError.Network else ApiError.Offline)
    } catch (e: Exception) {
        ApiResult.Err(ApiError.Unexpected(e))
    }

private fun HttpException.toServerError(json: Json): ApiError.Server {
    val body = runCatching { response()?.errorBody()?.string() }.getOrNull()
    val error = body?.let { runCatching { json.decodeFromString<ErrorBodyDto>(it).error }.getOrNull() }
        ?: return ApiError.Server("HTTP_${code()}", null, Copy.SERVER_PROBLEM)
    return ApiError.Server(error.code, error.reason, error.message)
}

/** 잠든 서버를 기다리며 다시 묻기까지 쉬는 시간. 모두 더해 90초(깨어나는 데 1분 가까이 걸린다). */
private val WAKE_DELAYS_MS = listOf(5_000L, 10_000L, 15_000L, 20_000L, 20_000L, 20_000L)

/** 서버 앞단(Render)이 대신 답하는 코드. 서버가 스스로 낸 오류는 본문이 스펙 6.3 형식이라 여기 걸리지 않는다. */
private val WAKING_CODES = setOf("HTTP_429", "HTTP_502", "HTTP_503", "HTTP_504", "ROUTES_NOT_READY")

/**
 * 모든 저장소가 함께 쓰는 [safeApiCall] 감싸개. 서버가 잠들었다 깨어나는 중이면 잠시 쉬었다 다시 묻는다.
 * Render 무료 서버가 잠들면 앞단이 앱의 요청을 429 화면으로 바로 돌려보내기도 한다(2026-12-22).
 *
 * @param wakeDelaysMs 다시 묻기 전에 쉬는 시간들. 비우면 한 번만 묻는다.
 */
class ApiCaller(
    private val json: Json,
    private val network: NetworkMonitor,
    private val wakeDelaysMs: List<Long> = WAKE_DELAYS_MS,
) {
    private val _waking = MutableStateFlow(false)
    private val lock = Any()
    private var waiting = 0

    /** 지금 서버가 깨어나기를 기다리는 요청이 있는지. */
    val waking: StateFlow<Boolean> = _waking.asStateFlow()

    suspend operator fun <T> invoke(block: suspend () -> T): ApiResult<T> {
        val first = safeApiCall(json, network, block)
        if (!first.isWaking() || wakeDelaysMs.isEmpty()) return first
        changeWaiting(1)
        try {
            var result = first
            for (pause in wakeDelaysMs) {
                delay(pause)
                result = safeApiCall(json, network, block)
                if (!result.isWaking()) break
            }
            return result
        } finally {
            changeWaiting(-1)
        }
    }

    private fun changeWaiting(by: Int) = synchronized(lock) {
        waiting += by
        _waking.value = waiting > 0
    }

    private fun ApiResult<*>.isWaking() = ((this as? ApiResult.Err)?.error as? ApiError.Server)?.code in WAKING_CODES
}
