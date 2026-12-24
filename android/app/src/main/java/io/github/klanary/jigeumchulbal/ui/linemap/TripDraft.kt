package io.github.klanary.jigeumchulbal.ui.linemap

import io.github.klanary.jigeumchulbal.data.model.StationRef
import kotlinx.serialization.Serializable

enum class TripRole { FROM, VIA, TO }

/** 노선도에서 고르는 중인 출발·경유·도착 역(재설계 스펙 4.1, 4.2). */
@Serializable
data class TripDraft(val from: StationRef? = null, val via: StationRef? = null, val to: StationRef? = null) {
    /** 출발·도착이 있고 셋이 서로 다르면 경로를 찾을 수 있다. */
    val ready: Boolean
        get() {
            val ids = listOfNotNull(from?.id, via?.id, to?.id)
            return from != null && to != null && ids.toSet().size == ids.size
        }

    val isEmpty: Boolean get() = from == null && via == null && to == null

    /** 이 역을 이 역할로 정할 수 있는지. 셋은 서로 달라야 한다(경유는 언제든, 수동 검토 2026-11-22). */
    fun canSet(role: TripRole, station: StationRef): Boolean {
        val others = when (role) {
            TripRole.FROM -> listOf(via, to)
            TripRole.VIA -> listOf(from, to)
            TripRole.TO -> listOf(from, via)
        }
        return others.none { it?.id == station.id }
    }

    /** 역을 칸에 넣는다. 같은 역이 다른 칸에 있었으면 그 칸은 비운다(셋은 늘 서로 다르다). */
    fun put(role: TripRole, station: StationRef): TripDraft {
        fun StationRef?.unlessSame() = takeIf { it?.id != station.id }
        val rest = TripDraft(from.unlessSame(), via.unlessSame(), to.unlessSame())
        return when (role) {
            TripRole.FROM -> rest.copy(from = station)
            TripRole.VIA -> rest.copy(via = station)
            TripRole.TO -> rest.copy(to = station)
        }
    }

    fun swapped(): TripDraft = copy(from = to, to = from)
}
