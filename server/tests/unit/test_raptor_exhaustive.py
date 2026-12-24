"""빠른 검색이 아무것도 건너뛰지 않는지: 무작위 노선망에서, 모든 승하차를 다 보는 계산과 견준다."""

import random
from datetime import datetime

from app.core.clock import KST
from app.services.raptor import MAX_ROUNDS, search
from app.services.trips import TripsData, place_of

STATIONS = [*"ABCDEFGHIJ", "총신대입구", "이수"]
MIDNIGHT = datetime(2026, 11, 18, tzinfo=KST)  # 수요일


def random_network(rnd: random.Random) -> list[dict]:
    """앞지르지 않는 운행들. 같은 역을 두 번 지나는 순환과 내리기만 하는 역도 섞는다."""
    patterns = []
    for line in range(rnd.randint(3, 9)):
        stops = rnd.sample(range(len(STATIONS)), rnd.randint(2, 7))
        if len(stops) > 3 and rnd.random() < 0.3:
            stops.append(stops[0])
        starts = sorted(rnd.randint(8 * 60, 11 * 60) * 60 for _ in range(rnd.randint(1, 8)))
        trips, before = [], [0] * (2 * len(stops))
        for n, start in enumerate(starts):
            t, times = start, []
            for pos in range(len(stops)):
                # 열차마다 걸리는 시간이 다르다. 앞 열차를 따라잡으면 그 뒤에 붙는다
                arrives = max(t, before[2 * pos])
                leaves = max(arrives + rnd.choice([0, 30, 60]), before[2 * pos + 1])
                times += [arrives, leaves]
                t = leaves + rnd.randint(1, 9) * 60
            trips.append([f"{line}-{n}", 0, "끝", 0, 0, times])
            before = times
        pattern = {"line": f"{line}호선", "direction": "하행", "stops": stops, "trips": trips}
        if rnd.random() < 0.3:
            pattern["last_board"] = rnd.randint(0, len(stops) - 1)
        patterns.append(pattern)
    return patterns


def best_by_trying_all(patterns: list[dict], start: str, end: str, t0: int) -> list[tuple]:
    """(갈아탄 횟수, 도착 초). 횟수를 늘려 더 빨라지는 것만."""
    reached = {place_of(start): t0}
    found: list[tuple] = []
    for transfers in range(MAX_ROUNDS):
        after = dict(reached)
        for p in patterns:
            places = [place_of(STATIONS[s]) for s in p["stops"]]
            for *_, times in p["trips"]:
                for i in range(p.get("last_board", len(places) - 1) + 1):
                    if places[i] in reached and reached[places[i]] <= times[2 * i + 1]:
                        for j in range(i + 1, len(places)):
                            after[places[j]] = min(times[2 * j], after.get(places[j], 10**9))
        reached = after
        at = reached.get(place_of(end))
        if at is not None and (not found or at < found[-1][1]):
            found.append((transfers, at))
    return found


def check_network(seed: int) -> None:
    rnd = random.Random(seed)
    patterns = random_network(rnd)
    trips = TripsData.from_artifact(
        {
            "kind": "trips-server",
            "version": 1,
            "built_on": "2026-11-18",
            "stations": STATIONS,
            "day_types": {"1": patterns},
        }
    )
    for _ in range(10):
        start, end = rnd.sample(STATIONS, 2)
        if place_of(start) == place_of(end):
            continue
        t0 = rnd.randint(8 * 60, 11 * 60) * 60
        # 그날 갈 수 없으면 `search`는 다음 날 첫차를 찾는다
        expected = best_by_trying_all(patterns, start, end, t0) or [
            (n, at + 86_400) for n, at in best_by_trying_all(patterns, start, end, 0)
        ]
        found = search(trips, start, end, datetime.fromtimestamp(MIDNIGHT.timestamp() + t0, KST))
        assert [
            (j.transfers, int((j.arrives_at - MIDNIGHT).total_seconds())) for j in found
        ] == expected, f"노선망 {seed}: {start} → {end}, {t0}초"


def test_same_answers_as_trying_every_ride():
    for seed in range(300):
        check_network(seed)
