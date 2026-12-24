"""실측 시간표 바로잡기: 시발역의 이른 출발과 직통이 지나가는 역(2026-12-24)."""

from ml.corrections import correct_departures

COORDS = {"춘천": (37.8846, 127.7168), "남춘천": (37.8640, 127.7239)}  # 약 2.4km


def entry(secs, train_no, *, express=0, dest="상봉"):
    return {"secs": secs, "train_no": train_no, "dest_name": dest, "express": express}


def b1_of(line, cells, *, mode="train_no"):
    names = {key.split("|")[3] for key in cells}
    return {
        "modes": {line: mode},
        "stations": {f"{line}|{n}": {"station_id": n, "name": n} for n in names},
        "cells": cells,
    }


def departures(b1, key):
    return [(e["train_no"], e["secs"]) for e in b1["cells"].get(key, [])]


def test_first_departure_is_counted_back_from_the_next_station():
    # 시발역에는 출발이 안 찍혀 "도착 + 30초"로 들어온다. 2018은 12:12에 닿고 한 시간쯤 서 있었다.
    b1 = b1_of("경춘선", {
        "1|경춘선|0|춘천": [entry(43_976, "2018"), entry(45_000, "8048")],
        "1|경춘선|0|남춘천": [entry(45_300, "8048"), entry(47_589, "2018")],
    })  # fmt: skip
    # 남춘천 도착 → 춘천 도착 270초에는 남춘천 정차 30초가 들어 있다: 달리는 시간 240초
    b2 = {"hops": {"경춘선|1|남춘천|춘천|0": {"median": 270, "n": 9}}, "dwell": {}}
    correct_departures(b1, b2, COORDS)
    # 남춘천 출발 47,589 - 정차 30 - 주행 240. 여유가 2분 안인 8048은 그대로 두고 시각순을 지킨다.
    assert departures(b1, "1|경춘선|0|춘천") == [("8048", 45_000), ("2018", 47_319)]
    assert departures(b1, "1|경춘선|0|남춘천") == [("8048", 45_300), ("2018", 47_589)]


def test_without_a_reverse_hop_distance_gives_the_ride():
    b1 = b1_of("경춘선", {
        "1|경춘선|0|춘천": [entry(43_976, "2018")],
        "1|경춘선|0|남춘천": [entry(47_589, "2018")],
    })  # fmt: skip
    correct_departures(b1, {"hops": {}, "dwell": {}}, COORDS)
    ((_, secs),) = departures(b1, "1|경춘선|0|춘천")
    assert 47_589 - 30 - 300 < secs < 47_589 - 30 - 120


def test_a_wait_in_the_middle_is_left_alone():
    # 중간역의 틈은 급행을 먼저 보내는 등 실제 정차일 수 있고, 출발도 다음 역까지 이어 관측된다.
    b1 = b1_of("경춘선", {
        "1|경춘선|0|춘천": [entry(1_000, "1")],
        "1|경춘선|0|남춘천": [entry(1_270, "1")],
        "1|경춘선|0|김유정": [entry(3_000, "1")],
    })  # fmt: skip
    hop = {"median": 270, "n": 9}
    b2 = {"hops": {"경춘선|1|남춘천|춘천|0": hop, "경춘선|1|김유정|남춘천|0": hop}, "dwell": {}}
    correct_departures(b1, b2, COORDS)
    assert departures(b1, "1|경춘선|0|남춘천") == [("1", 1_270)]


def test_line_that_reports_departures_keeps_them():
    # 정차 시간이 있다 = 출발이 찍힌다. 관측한 출발이 셈한 값보다 정확하다.
    b1 = b1_of("GTX-A", {
        "1|GTX-A|0|춘천": [entry(1_000, "1")], "1|GTX-A|0|남춘천": [entry(2_000, "1")],
    })  # fmt: skip
    b2 = {"hops": {}, "dwell": {"GTX-A|남춘천": {"median": 50, "n": 9}}}
    correct_departures(b1, b2, COORDS)
    assert departures(b1, "1|GTX-A|0|춘천") == [("1", 1_000)]


def test_airport_express_stays_only_where_it_stops():
    # 2026-12-23까지의 실측: 직통 84편이 모두 서는 곳은 세 역뿐이고, 나머지는 통과를 잘못 본 것이다.
    b1 = b1_of("공항철도", {
        "1|공항철도|1|서울": [entry(100, "A1031", express=1), entry(200, "A2131")],
        "1|공항철도|1|공덕": [entry(280, "A1031", express=1), entry(400, "A2131")],
        "1|공항철도|1|인천공항1터미널": [entry(2_800, "A1031", express=1)],
    })  # fmt: skip
    correct_departures(b1, {"hops": {}, "dwell": {}}, {})
    assert departures(b1, "1|공항철도|1|공덕") == [("A2131", 400)]
    assert departures(b1, "1|공항철도|1|서울") == [("A1031", 100), ("A2131", 200)]
    assert departures(b1, "1|공항철도|1|인천공항1터미널") == [("A1031", 2_800)]


def test_lines_without_real_train_numbers_are_left_alone():
    # 신분당선의 묶음은 여러 날을 합친 것이라 이미 출발이 찍혀 있다.
    b1 = b1_of("신분당선", {
        "1|신분당선|0|춘천": [entry(1_000, "14-07")],
        "1|신분당선|0|남춘천": [entry(9_000, "14-07")],
    }, mode="passes")  # fmt: skip
    correct_departures(b1, {"hops": {}, "dwell": {}}, COORDS)
    assert departures(b1, "1|신분당선|0|춘천") == [("14-07", 1_000)]
