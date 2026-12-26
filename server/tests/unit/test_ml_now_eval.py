"""[지금] 재생 평가(docs/ml/2026-12-25-now-eval.md): 받은 응답을 서버에 그대로 넣어 채점한다."""

import json
import zlib
from datetime import datetime, time, timedelta

from app.core.clock import KST
from app.services.station_index import StationIndex
from app.services.trips import TripsData
from ml.dataset import build_runs
from ml.now_eval import DayScore, Snapshot, render, score_day
from ml.position_eval import measured_from_runs
from tests.ml_helpers import trip, weekdays

LINE = "8호선"
STATIONS = ("암사", "천호", "강동구청", "몽촌토성")
STATN = {(LINE, s): s for s in STATIONS}
H7 = 7 * 3600
LEARN_DAY, DAY = weekdays(2)
INDEX = StationIndex.load("data/stations.sqlite")


def trains(day, starts, *, hop, dwell=30):
    """starts마다 암사를 떠나 몽촌토성까지 가는 열차들의 기록."""
    return [
        o
        for k, start in enumerate(starts)
        for o in trip(
            day, start, train_no=str(100 + k), line=LINE, stations=STATIONS, hop=hop, dwell=dwell
        )
    ]


def feed(obs, seconds, *, late=0):
    """seconds마다 받은 응답. late초 늦게 와서, 그때까지의 마지막 상태만 보인다."""
    base = datetime.combine(DAY, time(0), tzinfo=KST)
    out = []
    for now in seconds:
        last = {}
        for o in sorted(obs, key=lambda o: o.secs):
            if o.secs <= now - late:
                last[o.train_no] = o
        rows = [
            {
                "statnNm": o.statn_id,
                "trainNo": o.train_no,
                "updnLine": "0",
                "trainSttus": str(o.status),
                "directAt": str(o.express),
                "statnTnm": STATIONS[-1],
                "recptnDt": f"{base + timedelta(seconds=o.secs):%Y-%m-%d %H:%M:%S}",
            }
            for o in last.values()
            if o.statn_id != STATIONS[-1]
        ]
        body = json.dumps({"realtimePositionList": rows}).encode()
        out.append(Snapshot(base + timedelta(seconds=now), zlib.compress(body)))
    return out


def score(obs, *, hop, seconds=(H7,), late=0, stations=STATIONS):
    """07:00에 한 번 묻는다. 구간 시간은 하루 전의 같은 운행으로 배운다."""
    learned = build_runs(trains(LEARN_DAY, range(H7, H7 + 3600, 300), hop=hop))
    row = [None, False, STATIONS[-1], 1, False, [0] * 8]
    pattern = {"line": LINE, "direction": "상행", "stops": [0, 1, 2, 3], "trips": [row]}
    trips = TripsData.from_artifact(
        {"kind": "trips-server", "version": 1, "built_on": str(DAY),
         "stations": list(STATIONS), "day_types": {"1": [pattern]}}
    )  # fmt: skip
    return score_day(
        feed(obs, seconds, late=late),
        [r for r in build_runs(obs)],
        line=LINE,
        day=DAY,
        index=INDEX,
        measured=measured_from_runs(learned, STATN),
        trips=trips,
        statn_to_station={k: v for k, v in STATN.items() if v in stations},
        hours=(7, 7 + 1 / 6),
    )


def test_replays_what_the_server_would_answer():
    """90초 구간을 달리는 열차. 문구 어림은 역마다 120초로 세어 늦게 보고, 위치 계산은 맞힌다."""
    obs = trains(DAY, [H7 - 40], hop=90)  # 07:00에는 암사를 떠난 지 10초
    got = score(obs, hop=90, stations=("강동구청",))
    assert len(got.app) == len(got.text) == 1
    assert abs(got.app[0]) <= 35  # 떠난 열차는 노선의 평소 정차(59초)를 뺀다. 실제 정차는 30초
    assert got.text[0] == 240 - (90 * 2 - 40)


def test_train_at_the_platform_is_not_counted_as_an_answer():
    """07:00에 천호에 서 있는 열차는 빼고, 그다음 열차를 묻는다."""
    standing = H7 - 10 - 90
    obs = trains(DAY, [standing, H7 - 20], hop=90)
    got = score(obs, hop=90, stations=("천호",))
    assert len(got.app) == 1
    assert abs(got.app[0]) <= 5  # 다음 열차는 암사에 서 있고 70초 뒤에 온다


def test_an_express_running_through_is_not_the_train_that_came():
    """급행은 서지 않는 역에도 기록을 남긴다. 그 역의 실제 도착은 서는 열차로 센다."""
    local = trains(DAY, [H7 - 20], hop=90)  # 천호에 70초 뒤에 온다
    express = trip(
        DAY, H7 - 40, train_no="900", line=LINE, stations=STATIONS, hop=60, dwell=5, express=1
    )  # 천호를 20초 뒤에 5초 만에 지나간다
    got = score([*local, *express], hop=90, stations=("천호",))
    assert len(got.app) == 1
    assert abs(got.app[0]) <= 5


def test_question_without_a_coming_train_is_unanswered():
    """서 있는 열차뿐이면 맞은 것이 아니라 답이 없는 것이다."""
    later = H7 + 300  # 07:00에는 아직 응답에 없는 열차
    obs = trains(DAY, [H7 - 100, later], hop=90)
    got = score(obs, hop=90, stations=("천호",))
    assert got.app == [] and got.text == [] and got.unanswered == 1


def test_old_position_falls_back_to_the_text_estimate():
    """서버는 300초가 지난 위치를 쓰지 않는다. 그 열차는 문구 어림으로 채점한다."""
    obs = trains(DAY, [H7 - 30 - 301], hop=600)  # 암사를 떠난 지 301초
    got = score(obs, hop=600, stations=("천호",))
    assert got.app == got.text == [90 - (600 - 331)]


def test_late_response_is_part_of_the_error():
    """응답이 늦으면 앱은 열차가 아직 오는 줄 안다. 실제로 서 있으면 실제는 지금이다."""
    obs = trains(DAY, [H7 - 90 - 5], hop=90)  # 천호에 5초 전에 도착해 25초 더 선다
    got = score(obs, hop=90, late=20, stations=("천호",))
    assert len(got.app) == 1
    assert 0 <= got.app[0] <= 60


def test_skips_questions_while_collection_was_down():
    obs = trains(DAY, [H7 - 40], hop=90)
    got = score(obs, hop=90, seconds=(H7 - 300,), stations=("강동구청",))
    assert got.app == [] and got.unanswered == 0


def test_report_pools_every_line_and_picks_the_better_ones():
    """크게 틀린 것도 적고, 문구보다 나은 노선만 켜자고 한다."""
    good = DayScore(app=[0, 10], text=[100, 10], by_position=2)
    bad = DayScore(app=[500, -500], text=[500, 500])
    report = render({"8호선": {DAY: good}, "5호선": {DAY: bad}})
    assert (
        "| 8호선 | 2 | 50% | 55초 | 55초 | 100% | 5초 | 5초 | 0.0% | 0.0% | 100% | 0% |" in report
    )
    assert "| **전부 2개 노선** | 4 | 25% |" in report
    assert "| 50% | 255초 | 252초 | 25.0% | 25.0% | 50% | 0% |" in report
    assert 'position_now_lines = ["8호선"]' in report
