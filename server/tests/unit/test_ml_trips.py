"""VM 운행표(설계 2026-11-18 §5.1): 공식 시간표 캐시와 실측 결과물로 열차 운행을 만든다."""

import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

import pytest

from app.core.clock import KST
from app.services.raptor import search
from app.services.trips import TripsData
from ml.trips import TRIP_GAP_SEC, build_trips, min_ride_sec

STATIONS_DB = Path(__file__).parents[2] / "data" / "stations.sqlite"


def row(train_no, arr, dep, *, express="G", dest="방화", inout="1"):
    return {"TRAIN_NO": train_no, "ARRIVETIME": arr, "LEFTTIME": dep, "EXPRESS_YN": express,
            "SUBWAYENAME": dest, "INOUT_TAG": inout}  # fmt: skip


def write_cache(tmp_path: Path, files: dict[str, list[dict]]) -> Path:
    cache = tmp_path / "timetable_cache"
    cache.mkdir()
    for name, rows in files.items():
        (cache / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return cache


def entry(secs, train_no=None, dest="문산", express=0):
    return {"secs": secs, "train_no": train_no, "n_days": 3, "dest_name": dest, "express": express}


B1 = {
    "version": 2, "kind": "b1", "as_of": "2026-11-17",
    "modes": {"경의중앙선": "train_no", "신분당선": "slots"},
    "stations": {
        "경의중앙선|K1": {"station_id": "공덕", "name": "공덕"},
        "경의중앙선|K2": {"station_id": "서강대", "name": "서강대"},
        "신분당선|S1": {"station_id": "강남", "name": "강남"},
        "신분당선|S2": {"station_id": "양재", "name": "양재"},
        "신분당선|S3": {"station_id": "양재시민의숲", "name": "양재시민의숲"},
    },
    "cells": {
        "1|경의중앙선|1|K1": [entry(28800, "K123")],
        "1|경의중앙선|1|K2": [entry(29160, "K123")],
        "1|신분당선|1|S1": [entry(25200, dest="광교"), entry(25800, dest="광교")],
    },
}  # fmt: skip
B2 = {
    "version": 1, "kind": "b2",
    "hops": {"신분당선|1|S1|S2|0": {"median": 120, "n": 9},
             "신분당선|1|S2|S3|0": {"median": 150, "n": 9}},
    "dwell": {"경의중앙선|K2": {"median": 40, "n": 9}, "신분당선|S2": {"median": 20, "n": 9}},
}  # fmt: skip


@pytest.fixture
def trips(tmp_path):
    cache = write_cache(
        tmp_path,
        {
            # 5호선 마포(2529)→여의나루(2528)→여의도(2527), 평일 상행. 5101이 세 역을 지난다.
            "2529_1_1": [row("5101", "08:00:00", "08:00:30"), row("5103", "08:10:00", "08:10:30")],
            "2528_1_1": [row("5101", "08:02:00", "08:02:30"), row("5103", "08:12:00", "08:12:30")],
            "2527_1_1": [row("5101", "08:04:00", "08:04:30"), row("5103", "08:14:00", "08:14:30")],
            # 9호선 여의도(4115)→샛강(4116)→노량진(4117)
            # 일반 9001은 셋 다, 급행 9501은 샛강을 건너뜀
            "4115_1_1": [
                row("9001", "08:00:00", "08:00:20"),
                row("9501", "08:01:00", "08:01:20", express="D"),
            ],
            "4116_1_1": [row("9001", "08:01:30", "08:01:50")],
            "4117_1_1": [
                row("9001", "08:03:00", "08:03:20"),
                row("9501", "08:03:30", "08:03:50", express="D"),
            ],
            # 2호선 을지로3가(0203)→을지로4가(0204): 같은 번호 2001이 아침·저녁 두 번(사이 10시간)
            "0203_1_1": [row("2001", "07:00:00", "07:00:30"), row("2001", "17:00:00", "17:00:30")],
            "0204_1_1": [row("2001", "07:02:00", "07:02:30"), row("2001", "17:02:00", "17:02:30")],
            # 자정 넘김
            "0203_1_2": [row("2333", "24:10:00", "24:20:00", inout="2")],
            "0204_1_2": [row("2333", "24:12:00", "24:22:00", inout="2")],
            # 모르는 역 코드
            "9999_1_1": [row("5101", "08:06:00", "08:06:30")],
        },
    )
    return build_trips(cache, STATIONS_DB, B1, B2, built_on=date(2026, 11, 18))


def find(data, line, train_no=None, day="1"):
    out = []
    for pattern in data["day_types"][day]:
        if pattern["line"] != line:
            continue
        names = [data["stations"][i] for i in pattern["stops"]]
        for trip in pattern["trips"]:
            if train_no is None or trip[0] == train_no:
                out.append((names, trip))
    return out


def test_official_rows_group_into_trips_by_train_no(trips):
    ((names, trip),) = find(trips, "5호선", "5101")
    assert names == ["마포", "여의나루", "여의도"]
    assert trip[5] == [28800, 28830, 28920, 28950, 29040, 29070]
    assert trip[1] == 0 and trip[3] == 0 and trip[4] == 0  # 일반, 공식, 어림 아님
    assert trips["kind"] == "trips-server" and trips["built_on"] == "2026-11-18"


def test_express_trip_has_only_its_stops(trips):
    ((names, trip),) = find(trips, "9호선", "9501")
    assert names == ["여의도", "노량진"] and trip[1] == 1
    ((local_names, _),) = find(trips, "9호선", "9001")
    assert local_names == ["여의도", "샛강", "노량진"]


def test_line_1_express_does_not_stop_where_only_a_passing_time_is_given(tmp_path):
    """1호선 급행은 지나가는 역(구일)에도 줄이 있다. 도착이 비어 있고 시작역이 아니다."""
    run = {"express": "D", "dest": "개봉"}
    from_guro = {"ORIGINSTATION": "1701"}  # 구로(1701) → 구일(1813) → 개봉(1801)
    cache = write_cache(
        tmp_path,
        {
            "1701_1_2": [{**row("K1089", "00:00:00", "16:41:30", **run), **from_guro}],
            "1813_1_2": [{**row("K1089", "00:00:00", "16:43:00", **run), **from_guro}],
            "1801_1_2": [{**row("K1089", "16:44:30", "00:00:00", **run), **from_guro}],
        },
    )
    data = build_trips(cache, STATIONS_DB, None, None, built_on=date(2026, 12, 26))
    ((names, trip),) = find(data, "1호선", "K1089")
    assert names == ["구로", "개봉"]
    assert trip[5] == [60_090, 60_090, 60_270, 60_270]


def test_same_train_no_twice_a_day_splits(trips):
    runs = find(trips, "2호선", "2001")
    assert sorted(trip[5][0] for _, trip in runs) == [25200, 61200]
    assert TRIP_GAP_SEC == 1800


def test_after_midnight_seconds_kept(trips):
    ((names, trip),) = find(trips, "2호선", "2333")
    assert trip[5][:2] == [87000, 87600]


def test_measured_train_no_line_builds_trips(trips):
    ((names, trip),) = find(trips, "경의중앙선", "K123")
    assert names == ["공덕", "서강대"]
    assert trip[3] == 1 and trip[4] == 0  # 실측, 어림 아님
    assert trip[5] == [28770, 28800, 29120, 29160]  # 도착 = 출발 - 정차(기본 30, 서강대 40)


def test_slots_line_builds_estimated_trips_from_hops(trips):
    runs = find(trips, "신분당선")
    assert len(runs) == 2
    names, trip = runs[0]
    assert names == ["강남", "양재", "양재시민의숲"]
    assert trip[0] is None and trip[3] == 1 and trip[4] == 1
    # 강남 출발 25200(도착 25170) → 양재 도착 25170+120, 출발 +20 → 시민의숲 도착 +150
    assert trip[5] == [25170, 25200, 25290, 25310, 25440, 25440]


def test_unknown_station_code_is_skipped(trips):
    ((names, _),) = find(trips, "5호선", "5101")
    assert len(names) == 3


def test_line_end_without_realtime_is_reached_and_left(tmp_path):
    """실시간이 없는 진접도 공식 시간표만으로 타고 내린다(시각은 2026-12-19 실제 응답).

    그 역에서 끝나는 열차는 출발이, 그 역에서 떠나는 열차는 도착이 00:00:00으로 온다.
    """
    up, down = {"dest": "진접"}, {"dest": "사당", "inout": "2"}
    cache = write_cache(
        tmp_path,
        {
            # 불암산(0409) → 별내별가람(0408) → 오남(0406) → 진접(0405)
            "0409_1_1": [row("4016", "07:52:30", "07:53:00", **up)],
            "0408_1_1": [row("4016", "07:58:00", "07:58:30", **up)],
            "0406_1_1": [row("4016", "08:05:00", "08:05:30", **up)],
            "0405_1_1": [row("4016", "08:08:00", "00:00:00", **up)],
            "0405_1_2": [row("4045", "00:00:00", "08:03:00", **down)],
            "0406_1_2": [row("4045", "08:05:30", "08:06:00", **down)],
            "0408_1_2": [row("4045", "08:12:30", "08:13:00", **down)],
            "0409_1_2": [row("4045", "08:18:00", "08:18:30", **down)],
        },
    )
    built = build_trips(cache, STATIONS_DB, None, None, built_on=date(2026, 12, 19))
    table = TripsData.from_artifact(built)

    def rides(origin: str, dest: str) -> list[tuple[str, str, str]]:
        found = search(table, origin, dest, datetime(2026, 12, 18, 7, 50, tzinfo=KST))  # 금요일
        return [
            (ride.train_no, f"{ride.departs_at:%H:%M:%S}", f"{ride.arrives_at:%H:%M:%S}")
            for journey in found
            for ride in journey.rides
        ]

    assert rides("불암산", "진접") == [("4016", "07:53:00", "08:08:00")]
    assert rides("진접", "불암산") == [("4045", "08:03:00", "08:18:00")]


def test_overtaking_trips_go_to_separate_patterns(tmp_path):
    cache = write_cache(
        tmp_path,
        {
            "2529_1_1": [row("A", "08:00:00", "08:00:30"), row("B", "08:01:00", "08:01:30")],
            "2528_1_1": [row("A", "08:10:00", "08:10:30"), row("B", "08:05:00", "08:05:30")],
        },
    )
    data = build_trips(cache, STATIONS_DB, None, None, built_on=date(2026, 11, 18))
    patterns = [p for p in data["day_types"]["1"] if p["line"] == "5호선"]
    assert len(patterns) == 2  # B가 A를 앞지르므로 같은 패턴에 둘 수 없다


def test_measured_trip_reaches_its_terminal(tmp_path):
    # B1에는 종착역 출발이 없다(종착역은 반대 방향에만 나온다). 행선지까지 B2 구간으로 이어 붙인다
    # (최종 리뷰 #1: 인천공항2터미널·춘천 같은 종착역으로 가는 경로가 없던 문제).
    b1 = {
        "version": 2, "kind": "b1", "as_of": "2026-11-17", "modes": {"경의중앙선": "train_no"},
        "stations": {
            "경의중앙선|K1": {"station_id": "공덕", "name": "공덕"},
            "경의중앙선|K2": {"station_id": "서강대", "name": "서강대"},
            "경의중앙선|K3": {"station_id": "홍대입구", "name": "홍대입구"},
        },
        "cells": {
            "1|경의중앙선|1|K1": [entry(28800, "K7", dest="홍대입구")],
            "1|경의중앙선|1|K2": [entry(29160, "K7", dest="홍대입구")],
        },
    }  # fmt: skip
    b2 = {"version": 1, "kind": "b2",
          "hops": {"경의중앙선|1|K2|K3|0": {"median": 150, "n": 9}}, "dwell": {}}  # fmt: skip
    data = build_trips(None, STATIONS_DB, b1, b2, built_on=date(2026, 11, 18))
    ((names, trip),) = find(data, "경의중앙선", "K7")
    assert names == ["공덕", "서강대", "홍대입구"]
    assert trip[5][-2:] == [
        29130 + 150,
        29130 + 150,
    ]  # 서강대 도착(출발-30) + 구간 → 종착 도착=출발


def test_terminal_hop_falls_back_to_reverse_direction(tmp_path):
    # 종착역에 들어오는 구간은 관측이 거의 없다(종착 도착이 잘 안 찍힘).
    # 반대 방향 같은 구간 시간을 쓴다.
    b1 = {
        "version": 2, "kind": "b1", "as_of": "2026-11-17", "modes": {"경의중앙선": "train_no"},
        "stations": {
            "경의중앙선|K1": {"station_id": "공덕", "name": "공덕"},
            "경의중앙선|K2": {"station_id": "서강대", "name": "서강대"},
            "경의중앙선|K3": {"station_id": "홍대입구", "name": "홍대입구"},
        },
        "cells": {
            "1|경의중앙선|1|K1": [entry(28800, "K7", dest="홍대입구")],
            "1|경의중앙선|1|K2": [entry(29160, "K7", dest="홍대입구")],
        },
    }  # fmt: skip
    b2 = {"version": 1, "kind": "b2",
          "hops": {"경의중앙선|0|K3|K2|0": {"median": 140, "n": 9}}, "dwell": {}}  # fmt: skip
    data = build_trips(None, STATIONS_DB, b1, b2, built_on=date(2026, 11, 18))
    ((names, trip),) = find(data, "경의중앙선", "K7")
    assert names == ["공덕", "서강대", "홍대입구"] and trip[5][-1] == 29130 + 140


def test_terminal_without_any_hop_uses_distance(tmp_path):
    # 공항철도처럼 종착역이 든 구간이 양방향 모두 관측되지 않으면 직선거리 ÷ 평균 속도로 어림한다.
    b1 = {
        "version": 2, "kind": "b1", "as_of": "2026-11-17", "modes": {"경의중앙선": "train_no"},
        "stations": {
            "경의중앙선|K1": {"station_id": "공덕", "name": "공덕"},
            "경의중앙선|K2": {"station_id": "서강대", "name": "서강대"},
            "경의중앙선|K3": {"station_id": "홍대입구", "name": "홍대입구"},
        },
        "cells": {
            "1|경의중앙선|1|K1": [entry(28800, "K7", dest="홍대입구")],
            "1|경의중앙선|1|K2": [entry(29160, "K7", dest="홍대입구")],
        },
    }  # fmt: skip
    data = build_trips(None, STATIONS_DB, b1, {"version": 1, "kind": "b2", "hops": {}, "dwell": {}},
                       built_on=date(2026, 11, 18))  # fmt: skip
    ((names, trip),) = find(data, "경의중앙선", "K7")
    assert names == ["공덕", "서강대", "홍대입구"]
    assert 29130 + 60 <= trip[5][-1] <= 29130 + 600


def test_destination_behind_the_train_is_not_the_next_stop():
    # 종점에 닿은 열차는 이미 돌아 나갈 행선지를 달고 있다(우이신설선 신설동의 "북한산우이"행).
    # 그 행선지로 곧장 이으면 두 역짜리 가짜 운행이 생겨 22분 거리를 12분으로 안내한다.
    b1 = {
        "version": 2, "kind": "b1", "as_of": "2026-12-19", "modes": {"경의중앙선": "train_no"},
        "stations": {
            "경의중앙선|K1": {"station_id": "공덕", "name": "공덕"},
            "경의중앙선|K2": {"station_id": "서강대", "name": "서강대"},
            "경의중앙선|K3": {"station_id": "홍대입구", "name": "홍대입구"},
        },
        "cells": {
            "1|경의중앙선|1|K1": [entry(28800, "K7", dest="홍대입구")],
            "1|경의중앙선|1|K2": [entry(28950, "K7", dest="홍대입구")],
            "1|경의중앙선|1|K3": [entry(29100, "K7", dest="공덕"), entry(36000, "K9", dest="공덕")],
        },
    }  # fmt: skip
    hop = {"median": 150, "n": 9}
    b2 = {"version": 1, "kind": "b2", "dwell": {},
          "hops": {"경의중앙선|1|K1|K2|0": hop, "경의중앙선|1|K2|K3|0": hop}}  # fmt: skip
    data = build_trips(None, STATIONS_DB, b1, b2, built_on=date(2026, 12, 22))
    ((names, trip),) = find(data, "경의중앙선", "K7")
    assert names == ["공덕", "서강대", "홍대입구"]
    assert trip[2] == "홍대입구"  # 손님에게는 이 운행이 끝나는 역이 행선지다
    assert find(data, "경의중앙선", "K9") == []  # 종점에서만 보인 열차는 운행이 아니다


def test_same_train_no_an_hour_later_is_another_trip(tmp_path):
    # 정차 사이가 30분 넘게 비면 같은 번호라도 다른 운행이다(역 사이는 길어야 몇 분).
    cache = write_cache(
        tmp_path,
        {
            "2529_1_1": [row("A", "08:00:00", "08:00:30"), row("A", "09:00:00", "09:00:30")],
            "2528_1_1": [row("A", "08:02:00", "08:02:30"), row("A", "09:02:00", "09:02:30")],
        },
    )
    data = build_trips(cache, STATIONS_DB, None, None, built_on=date(2026, 11, 18))
    assert len(find(data, "5호선", "A")) == 2


SLOTS_B1 = {
    "version": 2, "kind": "b1", "as_of": "2026-11-17", "modes": {"신분당선": "slots"},
    "stations": {
        "신분당선|S1": {"station_id": "강남", "name": "강남"},
        "신분당선|S2": {"station_id": "양재", "name": "양재"},
        "신분당선|S3": {"station_id": "양재시민의숲", "name": "양재시민의숲"},
    },
}  # fmt: skip


def slots_b2(**extra):
    hops = {"신분당선|1|S1|S2|0": {"median": 400, "n": 9},  # 출발역 오래 서 있던 것이 섞임
            "신분당선|1|S2|S3|0": {"median": 150, "n": 9}, **extra}  # fmt: skip
    return {"version": 1, "kind": "b2", "hops": hops, "dwell": {"신분당선|S2": {"median": 20}}}


def test_slots_skips_express_departures():
    b1 = {**SLOTS_B1, "cells": {"1|신분당선|1|S1": [entry(25200, dest="양재시민의숲", express=1)]}}
    data = build_trips(None, STATIONS_DB, b1, slots_b2(), built_on=date(2026, 11, 18))
    assert find(data, "신분당선") == []


def test_slots_stops_at_train_destination():
    b1 = {**SLOTS_B1, "cells": {"1|신분당선|1|S1": [entry(25200, dest="양재")]}}
    data = build_trips(None, STATIONS_DB, b1, slots_b2(), built_on=date(2026, 11, 18))
    ((names, _),) = find(data, "신분당선")
    assert names == ["강남", "양재"]


def test_slots_first_hop_uses_reverse_to_avoid_origin_dwell():
    # 반대 방향 양재→강남 130초(양재 정차 20초 포함) → 강남 출발 뒤 110초에 양재 도착.
    b1 = {**SLOTS_B1, "cells": {"1|신분당선|1|S1": [entry(25200, dest="양재시민의숲")]}}
    b2 = slots_b2(**{"신분당선|0|S2|S1|0": {"median": 130, "n": 9}})
    data = build_trips(None, STATIONS_DB, b1, b2, built_on=date(2026, 11, 18))
    ((_, trip),) = find(data, "신분당선")
    assert trip[5][2] == 25200 + 110


# --- 신분당선: 여러 날을 묶은 운행(세 노선 계획 Task 10) ---

PASSES_B1 = {**SLOTS_B1, "modes": {"신분당선": "passes"}}


def test_pass_line_builds_one_trip_per_group():
    cells = {
        "1|신분당선|1|S1": [
            entry(25200, "000", "양재시민의숲"),
            entry(25800, "001", "양재시민의숲"),
        ],
        "1|신분당선|1|S2": [
            entry(25350, "000", "양재시민의숲"),
            entry(25950, "001", "양재시민의숲"),
        ],
    }
    b1 = {**PASSES_B1, "cells": cells}
    data = build_trips(None, STATIONS_DB, b1, slots_b2(), built_on=date(2026, 11, 18))
    runs = find(data, "신분당선")
    assert len(runs) == 2
    assert {(trip[0], trip[3], trip[4]) for _, trip in runs} == {(None, 1, 0)}  # 번호 없음, 실측
    names, trip = runs[0]
    assert names == ["강남", "양재", "양재시민의숲"]
    # 출발은 칸의 값 그대로, 도착은 출발 - 정차(기본 30, 양재 20), 종착역은 B2 구간으로 잇는다.
    assert trip[5] == [25170, 25200, 25330, 25350, 25480, 25480]


def test_last_train_stops_at_its_own_destination():
    b1 = {
        "version": 2, "kind": "b1", "as_of": "2026-11-17", "modes": {"신분당선": "passes"},
        "stations": {
            "신분당선|S1": {"station_id": "판교", "name": "판교"},
            "신분당선|S2": {"station_id": "정자", "name": "정자"},
            "신분당선|S3": {"station_id": "광교", "name": "광교"},  # 사이 역은 줄였다
        },
        "cells": {
            "1|신분당선|1|S1": [entry(84000, "000", "광교"), entry(87000, "001", "정자")],
            "1|신분당선|1|S2": [entry(84200, "000", "광교")],
        },
    }  # fmt: skip
    b2 = {"version": 1, "kind": "b2", "dwell": {},
          "hops": {"신분당선|1|S1|S2|0": {"median": 170, "n": 9},
                   "신분당선|1|S2|S3|0": {"median": 600, "n": 9}}}  # fmt: skip
    data = build_trips(None, STATIONS_DB, b1, b2, built_on=date(2026, 11, 18))
    runs = find(data, "신분당선")
    assert {trip[2]: names for names, trip in runs} == {
        "광교": ["판교", "정자", "광교"],
        "정자": ["판교", "정자"],
    }
    assert {trip[4] for _, trip in runs} == {0}


def gangnam(times, *, dest="광교", hops=None):
    """신논현 → 강남 → 양재를 가는 신분당선 하행 한 대. 강남의 정차는 93초로 길게 재인다."""
    names = {"S1": "신논현", "S2": "강남", "S3": "양재"}
    b1 = {
        "version": 2, "kind": "b1", "as_of": "2026-12-23", "modes": {"신분당선": "passes"},
        "stations": {f"신분당선|{k}": {"station_id": v, "name": v} for k, v in names.items()},
        "cells": {f"1|신분당선|1|{k}": [entry(t, "p1", dest=dest)] for k, t in times.items()},
    }  # fmt: skip
    b2 = {"version": 1, "kind": "b2", "hops": hops or {},
          "dwell": {"신분당선|S2": {"median": 93}, "신분당선|S3": {"median": 90}}}  # fmt: skip
    data = build_trips(None, STATIONS_DB, b1, b2, built_on=date(2026, 12, 23))
    ((stops, trip),) = find(data, "신분당선")
    return stops, trip[5]


def test_min_ride_is_a_stop_to_stop_run_at_full_power():
    assert min_ride_sec("신분당선", 0) == 0
    assert 50 <= min_ride_sec("신분당선", 840) <= 55  # 신논현 → 강남. 최고 속도까지 못 올린다
    assert min_ride_sec("신분당선", 5_000) > 5_000 / 34
    assert min_ride_sec("GTX-A", 10_000) < min_ride_sec("신분당선", 10_000)


def test_arrival_is_not_earlier_than_the_fastest_ride():
    # 위치 API가 신분당선의 도착을 일찍 알려 정차가 길게 재인다. "출발 - 정차"가 앞 역 출발보다
    # 이르거나, 역 사이를 몇 초에 달린 것이 된다. 출발은 맞으므로 도착만 늦춘다.
    stops, t = gangnam({"S1": 28_800, "S2": 28_890, "S3": 29_100})
    assert stops == ["신논현", "강남", "양재"]
    assert 28_800 + 50 <= t[2] <= 28_800 + 55
    assert (t[1], t[3], t[5]) == (28_800, 28_890, 29_100)
    assert t[4] == 29_100 - 90  # 넉넉한 구간은 그대로 둔다


def test_arrival_leaves_a_short_stop_and_never_precedes_the_previous_departure():
    _, t = gangnam({"S1": 28_800, "S2": 28_860, "S3": 29_100})
    assert t[2] == 28_860 - 15  # 가장 빠른 주행보다도 짧은 간격이면 짧게라도 서게 한다
    _, t = gangnam({"S1": 28_800, "S2": 28_803, "S3": 29_100})
    assert t[2] == 28_800


def test_terminal_arrival_also_takes_the_fastest_ride():
    # 종착역은 출발이 없어 "앞 역 도착 + 구간"으로 잇는다. 그 값이 앞 역 출발보다 이를 수 있다.
    hops = {"신분당선|1|S2|S3|0": {"median": 100, "n": 9}}
    _, t = gangnam({"S1": 28_800, "S2": 28_890}, dest="양재", hops=hops)
    assert 28_890 + 65 <= t[4] <= 28_890 + 85 and t[4] == t[5]
    # 구간이 넉넉하면 늦춘 도착이 아니라 관측된 도착(출발 - 정차)에서 잰다.
    hops = {"신분당선|1|S2|S3|0": {"median": 240, "n": 9}}
    _, t = gangnam({"S1": 28_800, "S2": 28_890}, dest="양재", hops=hops)
    assert t[4] == 28_890 - 93 + 240


def test_estimated_trips_also_take_the_fastest_ride():
    b1 = {**B1, "cells": {"1|신분당선|1|S1": [entry(25_200, dest="양재시민의숲")]}}
    b2 = slots_b2()
    b2["dwell"] = {"신분당선|S2": {"median": 100}}
    b2["hops"]["신분당선|1|S1|S2|0"] = {"median": 40, "n": 9}
    b2["hops"]["신분당선|1|S2|S3|0"] = {"median": 110, "n": 9}
    data = build_trips(None, STATIONS_DB, b1, b2, built_on=date(2026, 12, 23))
    ((_, trip),) = find(data, "신분당선")
    t = trip[5]
    assert t[2] - t[1] >= 65 and t[4] - t[3] >= 65


def test_line_4_express_trip_is_marked(tmp_path):
    # 오이도 → 정왕. 공식 시간표의 급행 표시는 G(일반)다.
    con = sqlite3.connect(STATIONS_DB)
    codes = dict(
        con.execute(
            "SELECT station_id, station_cd FROM station_codes"
            " WHERE line_name = '4호선' AND station_id IN ('오이도', '정왕')"
        )
    )
    con.close()
    cache = write_cache(
        tmp_path,
        {
            f"{codes['오이도']}_1_1": [
                row("K4402", "06:35:00", "06:35:00"), row("K4502", "06:45:00", "06:45:00"),
            ],
            f"{codes['정왕']}_1_1": [
                row("K4402", "06:38:00", "06:38:30"), row("K4502", "06:48:00", "06:48:30"),
            ],
        },
    )  # fmt: skip
    data = build_trips(cache, STATIONS_DB, None, None, built_on=date(2026, 12, 23))
    assert [t[1] for _, t in find(data, "4호선", "K4402")] == [1]
    assert [t[1] for _, t in find(data, "4호선", "K4502")] == [0]


def test_midnight_typo_does_not_break_a_morning_trip(tmp_path):
    # 공식 자료의 K4310: 안산(1759) 출발 07:32:30의 도착이 24:00:00이고, 안산 앞의 오이도(1762)에
    # 24:00:00 출발 줄이 있다. 안산부터의 운행 하나만 남아야 한다.
    ansan = row("K4310", "24:00:00", "07:32:30") | {"ORIGINSTATION": "1759"}
    choji = row("K4310", "07:34:30", "07:35:00") | {"ORIGINSTATION": "1759"}
    stray = row("K4310", "00:00:00", "24:00:00") | {"ORIGINSTATION": "1759"}
    files = {"1762_1_1": [stray], "1759_1_1": [ansan], "1758_1_1": [choji]}
    cache = write_cache(tmp_path, files)
    data = build_trips(cache, STATIONS_DB, None, None, built_on=date(2026, 12, 23))
    ((names, trip),) = find(data, "4호선", "K4310")
    assert len(names) == 2 and trip[5] == [27150, 27150, 27270, 27300]


def line_of_four(cells, hops=(), express_hops=()):
    """경의중앙선 공덕(K1) → 서강대(K2) → 홍대입구(K3) → 가좌(K4)."""
    names = {"K1": "공덕", "K2": "서강대", "K3": "홍대입구", "K4": "가좌"}
    b1 = {
        "version": 2, "kind": "b1", "as_of": "2026-12-23", "modes": {"경의중앙선": "train_no"},
        "stations": {f"경의중앙선|{k}": {"station_id": n, "name": n} for k, n in names.items()},
        "cells": {f"1|경의중앙선|1|{k}": v for k, v in cells.items()},
    }  # fmt: skip
    hop = {"median": 150, "n": 9}
    b2 = {"hops": {f"경의중앙선|1|{a}|{b}|0": hop for a, b in hops}, "dwell": {}}
    b2["hops"] |= {f"경의중앙선|1|{a}|{b}|1": {"median": t, "n": 9} for a, b, t in express_hops}
    return build_trips(None, STATIONS_DB, b1, b2, built_on=date(2026, 12, 24))


HOPS = (("K1", "K2"), ("K2", "K3"), ("K3", "K4"))


def test_express_is_carried_to_its_terminal_without_new_stops():
    # 급행이 지나가는 역까지 정차로 이어, 금곡에 서지 않는 ITX를 금곡에서 타라고 했다(2026-12-24).
    cells = {"K1": [entry(28800, "K7", "가좌", 1)], "K2": [entry(29000, "K7", "가좌", 1)]}
    ((names, trip),) = find(line_of_four(cells, HOPS), "경의중앙선", "K7")
    assert names == ["공덕", "서강대", "가좌"]
    assert trip[5][-2:] == [28970 + 300] * 2  # 지나가는 역까지의 구간 시간은 그대로 쓴다


def test_express_reaches_its_terminal_in_express_time():
    cells = {"K1": [entry(28800, "K7", "가좌", 1)], "K2": [entry(29000, "K7", "가좌", 1)]}
    data = line_of_four(cells, HOPS, [("K2", "K4", 260)])
    ((_, trip),) = find(data, "경의중앙선", "K7")
    assert trip[5][-1] == 28970 + 260


def test_express_only_segment_beats_the_distance_guess():
    # ITX만 다니는 청량리 → 용산은 일반 열차의 구간이 없어 직선거리로 7분 이르게 어림했다.
    cells = {"K1": [entry(28800, "K7", "가좌", 1)], "K2": [entry(29000, "K7", "가좌", 1)]}
    ((_, trip),) = find(line_of_four(cells, (), [("K2", "K4", 1061)]), "경의중앙선", "K7")
    assert trip[5][-1] == 28970 + 1061


def test_train_seen_at_one_station_is_not_a_trip():
    # 북한산우이에서만 보인 신설동행: 돌아 나가는 열차의 옛 번호라 실제 열차와 겹친다.
    assert find(line_of_four({"K1": [entry(28800, "K7", "가좌")]}, HOPS), "경의중앙선") == []


def test_one_station_before_the_terminal_is_still_a_trip():
    data = line_of_four({"K3": [entry(28800, "K7", "가좌")]}, HOPS)
    ((names, _),) = find(data, "경의중앙선", "K7")
    assert names == ["홍대입구", "가좌"]


def test_long_ride_without_stops_is_one_trip():
    # 직통은 서울에서 인천공항1터미널까지 40분 넘게 서지 않는다(직선 47km).
    b1 = {
        "version": 2, "kind": "b1", "as_of": "2026-12-23", "modes": {"공항철도": "train_no"},
        "stations": {f"공항철도|{n}": {"station_id": n, "name": n}
                     for n in ("서울", "인천공항1터미널", "인천공항2터미널")},
        "cells": {
            "1|공항철도|1|서울": [entry(28800, "A1", "인천공항2터미널", 1)],
            "1|공항철도|1|인천공항1터미널": [entry(28800 + 2700, "A1", "인천공항2터미널", 1)],
        },
    }  # fmt: skip
    data = build_trips(None, STATIONS_DB, b1, None, built_on=date(2026, 12, 24))
    ((names, _),) = find(data, "공항철도", "A1")
    assert names == ["서울", "인천공항1터미널", "인천공항2터미널"]
