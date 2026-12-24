"""열차 위치 + 구간 시간으로 이 역 도착 시각 계산(설계 2026-11-22 §6)."""

from datetime import datetime, timedelta

from app.core.clock import KST
from app.services.measured import MeasuredData
from app.services.position_eta import estimate_arrival, lead_sec
from app.services.position_service import TrainPosition
from app.services.trips import TripsData

T = datetime(2026, 11, 18, 8, 0, 0, tzinfo=KST)  # 수요일(평일)
STATIONS = ["A", "B", "C", "D", "X"]


def trips(*patterns) -> TripsData:
    """patterns: (정차 id 목록, [(행선지, 급행)]) — 시각은 계산기가 쓰지 않아 0으로 둔다."""
    day = []
    for stops, metas in patterns:
        idx = [STATIONS.index(s) for s in stops]
        rows = [[None, express, dest, 0, False, [0] * (2 * len(idx))] for dest, express in metas]
        day.append({"line": "2호선", "direction": "내선", "stops": idx, "trips": rows})
    return TripsData.from_artifact(
        {
            "kind": "trips-server",
            "version": 1,
            "built_on": "2026-11-18",
            "stations": STATIONS,
            "day_types": {"1": day},
        }
    )


def measured(hops: dict[str, float]) -> MeasuredData:
    return MeasuredData.from_artifacts(
        {
            "kind": "b1-server",
            "version": 1,
            "as_of": "2026-11-17",
            "built_at": "",
            "modes": {},
            "dests": [],
            "cells": {},
            "stations": {f"2호선|s{s}": {"station_id": s, "name": s} for s in STATIONS},
            "scopes": {},
        },
        {"kind": "b2-server", "version": 1, "hops": hops},
    )


LOCAL = {"2호선|0|sA|sB|0": 90, "2호선|0|sB|sC|0": 100, "2호선|0|sC|sD|0": 110}
LINE = trips((["A", "B", "C", "D"], [("D", False)]))


def pos(station="A", status=1, dest="D", express=False, seen=T) -> TrainPosition:
    return TrainPosition("2호선", "내선", "2001", station, status, seen, dest, express)


def eta(p, target, *, t=LINE, m=None, now=T):
    return estimate_arrival(p, target, trips=t, measured=m or measured(LOCAL), now=now)


def test_sums_hops_from_current_station():
    assert eta(pos(), "C") == T + timedelta(seconds=190)


def test_status_leads():
    assert eta(pos(status=0), "C") == T + timedelta(seconds=20 + 190)
    assert eta(pos(status=3), "C") == T + timedelta(seconds=60 + 190)


def test_departed_train_does_not_count_the_stop_again():
    """구간 시간은 도착 → 다음 도착이라 정차가 들어 있다. 떠난 열차에는 정차를 빼야 한다.

    2026-12-24 정자: 앞 역을 떠난 신분당선 열차가 2분 늦게 보여, 믿으면 놓칠 뻔했다.
    """
    assert eta(pos(status=2), "C") == T + timedelta(seconds=190 - 76)  # 2호선 정차 76초


def test_leaving_a_station_does_not_move_the_estimate():
    """도착했을 때의 예상과, 보통만큼 서 있다가 떠난 뒤의 예상이 같다."""
    left = T + timedelta(seconds=76)
    assert eta(pos(status=2, seen=left), "C", now=left) == eta(pos(status=1), "C")


def test_status_leads_follow_the_line():
    assert lead_sec("신분당선", 2) == -90
    assert lead_sec("신림선", 2) == -43
    assert lead_sec("6호선", 3) == 40
    assert lead_sec("모르는 노선", 2) == -60


def test_train_at_target():
    assert eta(pos(station="C", status=0), "C") == T + timedelta(seconds=20)
    assert eta(pos(station="C", status=2), "C") is None


def test_missing_hop_is_none():
    hops = {k: v for k, v in LOCAL.items() if "sB|sC" not in k}
    assert eta(pos(), "C", m=measured(hops)) is None


def test_train_ending_before_target_is_none():
    t = trips((["A", "B"], [("B", False)]), (["A", "B", "C", "D"], [("D", False)]))
    assert eta(pos(dest="B"), "C", t=t) is None


def test_train_ending_at_target_is_none():
    t = trips((["A", "B", "C"], [("C", False)]))
    assert eta(pos(dest="C"), "C", t=t) is None


def test_ambiguous_branch_is_none():
    t = trips((["A", "B", "C"], [("D", False)]), (["A", "X", "C"], [("D", False)]))
    assert eta(pos(), "C", t=t) is None


def test_one_run_with_a_missing_station_does_not_block_the_path():
    """한 대의 기록에 역이 빠졌다고 갈래로 보지 않는다(2026-12-24 정자 하행: 판교가 빠진 1대)."""
    usual = (["A", "B", "C", "D"], [("D", False)] * 19)
    t = trips(usual, (["A", "C", "D"], [("D", False)]))
    assert eta(pos(), "C", t=t) == T + timedelta(seconds=190)


def test_a_rare_real_branch_is_still_none():
    """드물어도 다른 역을 지나는 길이면 진짜 갈래다."""
    usual = (["A", "B", "C", "D"], [("D", False)] * 19)
    t = trips(usual, (["A", "X", "C", "D"], [("D", False)]))
    assert eta(pos(), "C", t=t) is None


def test_often_skipped_station_is_none():
    """역을 건너뛰는 열차가 흔하면(급행 등) 어느 쪽인지 모른다."""
    t = trips((["A", "B", "C"], [("D", False)] * 8), (["A", "C"], [("D", False)] * 2))
    assert eta(pos(), "C", t=t) is None


def test_express_uses_express_pattern_and_hops():
    t = trips((["A", "B", "C", "D"], [("D", False)]), (["A", "C", "D"], [("D", True)]))
    m = measured({**LOCAL, "2호선|0|sA|sC|1": 150})
    assert eta(pos(express=True), "C", t=t, m=m) == T + timedelta(seconds=150)


def test_never_earlier_than_now():
    assert eta(pos(seen=T - timedelta(seconds=500)), "C", now=T) == T


def test_path_between_is_cached():
    """같은 질문의 경로는 다시 찾지 않는다(요청마다 열차 수 × 패턴을 돌지 않게)."""
    from app.services.position_eta import path_between

    day = LINE.day(1)
    first = path_between(day, "2호선", "내선", "A", "C", dest_name="D", express=False)
    again = path_between(day, "2호선", "내선", "A", "C", dest_name="D", express=False)
    assert first == ["A", "B", "C"] and again is first
