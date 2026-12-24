package io.github.klanary.jigeumchulbal.ui.linemap

/** 홈 시트가 지금 보일 단계. 노선도는 그대로 두고 아래 시트의 내용만 바뀐다. */
sealed interface HomeStep {
    /** 검색, 매일 가는 길, 오늘 루틴. */
    data object Idle : HomeStep

    /** 누른 역의 다음 열차와 [출발로] [도착으로]. */
    data class Station(val stationId: String) : HomeStep

    /** 출발·도착 가운데 하나가 비어 있다. */
    data class Choosing(val trip: TripDraft) : HomeStep

    /** 출발·도착이 정해졌다: 경로와 열차, 알림 버튼. */
    data class Routes(val trip: TripDraft) : HomeStep

    /** 역 검색. [slot]이 있으면 고른 역이 여정의 그 칸에 들어가고, 없으면 그 역의 시트가 열린다. */
    data class Search(val slot: TripRole?) : HomeStep

    /** 진행 중인 출발·하차 알림. */
    data object Session : HomeStep
}

/** 방금 한 일이 먼저다: 연 검색 > 누른 역 > 고르는 여정 > 진행 중인 알림 > 처음. */
fun homeStep(selected: String?, trip: TripDraft, sessionActive: Boolean, search: HomeStep.Search? = null): HomeStep = when {
    search != null -> search
    selected != null -> HomeStep.Station(selected)
    trip.ready -> HomeStep.Routes(trip)
    !trip.isEmpty -> HomeStep.Choosing(trip)
    sessionActive -> HomeStep.Session
    else -> HomeStep.Idle
}
