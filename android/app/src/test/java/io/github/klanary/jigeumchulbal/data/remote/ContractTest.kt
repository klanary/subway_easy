package io.github.klanary.jigeumchulbal.data.remote

import java.io.File
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.encodeToJsonElement
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Test
import retrofit2.HttpException
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory

/**
 * 앱이 서버와 같은 말을 하는지 본다. 예시(src/test/resources/contract/)는 서버의 시험(test_contract.py)이 만들고,
 * 서버의 답이 예시와 달라지면 그쪽이 실패한다. 여기서는 앱이 보내는 주소가 예시와 같은지, 답을 빠짐없이 읽는지 본다.
 */
@OptIn(ExperimentalSerializationApi::class)
class ContractTest {
    // 앱은 모르는 필드를 버리고 없는 필드를 기본값으로 채운다. 여기서는 기본값까지 다시 써서 원본과 견준다.
    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
    }

    /** 예시 이름과, 앱이 그 답을 받는 호출. 받은 것을 다시 JSON으로 바꿔 돌려준다. */
    private val calls: Map<String, suspend (ApiService) -> JsonElement> = mapOf(
        "health" to { json.encodeToJsonElement(it.health()) },
        "search" to { json.encodeToJsonElement(it.searchStations("마포구청")) },
        "nearest" to { json.encodeToJsonElement(it.nearestStation(37.5665, 126.978)) },
        "nearest_none" to { json.encodeToJsonElement(it.nearestStation(37.1, 125.1)) },
        "arrivals" to { json.encodeToJsonElement(it.arrivals("시청", line = null, towards = null)) },
        "arrivals_chosen" to {
            val answer = it.arrivals(
                "시청", line = "1호선", towards = "종각", reachSec = 660,
                trainNo = "K147", departsAt = "2026-11-03T08:10:00+09:00",
                liveNo = "0147", expectedAt = "2026-11-03T08:11:00+09:00",
            )
            json.encodeToJsonElement(answer)
        },
        "arrivals_at" to {
            json.encodeToJsonElement(it.arrivals("마포", line = "5호선", towards = null, at = "2026-11-03T08:04:00+09:00"))
        },
        "arrivals_no_trains" to { json.encodeToJsonElement(it.arrivals("계양", line = "인천1호선", towards = null)) },
        "timetable" to { json.encodeToJsonElement(it.timetable("마포", "5호선", "하행", from = AT_8, count = 2)) },
        "routes" to { json.encodeToJsonElement(it.routes("마포", "노량진", via = null, departAt = null)) },
        "routes_depart_at" to { json.encodeToJsonElement(it.routes("마포", "노량진", via = null, departAt = AT_8)) },
        "routes_via" to { json.encodeToJsonElement(it.routes("마포", "노량진", via = "여의도", departAt = null)) },
        "error_same_station" to {
            val error = runCatching { it.routes("마포", "마포", via = null, departAt = null) }.exceptionOrNull() as HttpException
            json.encodeToJsonElement(json.decodeFromString<ErrorBodyDto>(error.response()!!.errorBody()!!.string()))
        },
    )

    @Test fun appSendsWhatTheServerExpectsAndReadsEveryField() = runTest {
        calls.forEach { (name, call) ->
            val sample = sample(name)
            var asked: HttpUrl? = null
            val read = call(api(sample) { asked = it })
            assertEquals(name, sample.getValue("path").jsonPrimitive.content, "/" + asked!!.pathSegments.joinToString("/"))
            val query = sample.getValue("query").jsonObject.mapValues { it.value.jsonPrimitive.content }
            assertEquals(name, query, asked!!.queryParameterNames.associateWith { asked!!.queryParameter(it) })
            val sent = fields(withoutUnused(name, sample.getValue("body")))
            val got = fields(read)
            assertEquals("$name: 서버가 보냈는데 앱이 못 읽은 것", emptySet<String>(), sent - got)
            assertEquals("$name: 앱에는 있는데 서버가 안 보낸 것", emptySet<String>(), got - sent)
        }
    }

    @Test fun everySampleIsRead() {
        val files = File(javaClass.classLoader!!.getResource("contract")!!.toURI()).list()!!
        assertEquals(files.map { it.removeSuffix(".json") }.toSet(), calls.keys)
    }

    /** "groups[0].line=\"5호선\"" 꼴로 편다. 어긋났을 때 다른 필드만 보이게 한다. */
    private fun fields(value: JsonElement, at: String = ""): Set<String> = when {
        value is JsonObject && value.isNotEmpty() -> value.flatMap { (key, v) -> fields(v, "$at.$key") }.toSet()
        value is JsonArray && value.isNotEmpty() -> value.flatMapIndexed { i, v -> fields(v, "$at[$i]") }.toSet()
        else -> setOf("$at=$value")
    }

    /** 앱이 일부러 읽지 않는 필드를 뺀다: 시간표의 출처는 열차마다가 아니라 전체 것만 쓴다. */
    private fun withoutUnused(name: String, body: JsonElement): JsonElement {
        if (name != "timetable") return body
        val trains = body.jsonObject.getValue("trains").jsonArray.map { JsonObject(it.jsonObject - "source") }
        return JsonObject(body.jsonObject + ("trains" to JsonArray(trains)))
    }

    private fun sample(name: String): JsonObject =
        json.parseToJsonElement(javaClass.classLoader!!.getResource("contract/$name.json")!!.readText()).jsonObject

    /** 앱과 같은 Retrofit 호출. 네트워크 대신 [sample]의 답을 준다. */
    private fun api(sample: JsonObject, asked: (HttpUrl) -> Unit): ApiService {
        val type = "application/json".toMediaType()
        val client = OkHttpClient.Builder().addInterceptor { chain ->
            asked(chain.request().url)
            Response.Builder().request(chain.request()).protocol(Protocol.HTTP_1_1).message("")
                .code((sample.getValue("status") as JsonPrimitive).int)
                .body(sample.getValue("body").toString().toResponseBody(type)).build()
        }.build()
        return Retrofit.Builder().baseUrl("https://server.test/").client(client)
            .addConverterFactory(json.asConverterFactory(type)).build().create(ApiService::class.java)
    }

    private companion object {
        const val AT_8 = "2026-11-03T08:00:00+09:00"
    }
}
