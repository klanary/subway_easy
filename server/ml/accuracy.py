"""어제 안내한 도착 시각을 실제 운행과 견준다(정확도 표).

질문은 앱의 질문 그대로다: "시각 t에 A역에 있으면, 갈아타지 않고 B역에 언제 닿나?"

- 안내: 그 운행일에 서버가 쓰던 운행표(그날 새벽에 이미 올린 것)의 가장 이른 도착.
- 실제: 수집기가 본 열차 가운데 t 이후 A를 떠나 B에 가장 먼저 닿은 것.

그날이 되기 전에 만든 운행표만 채점하므로 답을 미리 보고 맞힐 수 없다. 안내한 열차가 오지 않았으면
틀린 것이다. 다만 수집기가 놓친 기록 때문에 실제를 모를 수 있는 질문은 `unknown`으로 따로 센다.

`late300`(안내보다 5분 넘게 늦음)을 따로 세는 까닭: 떠난 줄 알았던 앞 열차가 조금 늦게 와서 더 일찍
닿기도 한다. 그것도 안내와 다르지만 이용자에게 해로운 것은 늦는 쪽이다.

사용법 (server/에서. 내보내기가 운행표를 새로 올리기 전에 부른다):
    python -m ml.accuracy
"""

import argparse
import gzip
import json
import os
import sys
from bisect import bisect_left
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from app.core.clock import KST
from app.services.accuracy import KIND, VERSION
from app.services.timetable import week_tag
from app.services.trips import DayTrips, TripsData
from ml.b1 import departure_points, is_pass, passed_stations
from ml.changes import DEFAULT
from ml.dataset import Run, station_ids
from ml.passes import load_runs
from ml.points import PointStore
from ml.scopes import band_of

ASK_FROM, ASK_TO, ASK_STEP = 6 * 3600, 23 * 3600, 600
SPAN = 8  # A에서 B까지 정거장 수(짧은 노선은 노선의 절반)
PAIRS_PER_LINE = 30
MIN_TRIPS = 10  # 하루에 이보다 적게 다니는 정차 순서에서는 묻지 않는다
WITHIN = (60, 180)
LATE_SEC = 300
KEEP_DAYS = 28
CATCH_UP_DAYS = 14  # 신분당선을 읽는 원본 응답이 남아 있는 날
_INF = 10**9

Coverage = Callable[[str, date], dict[int, int] | None]


@dataclass(frozen=True)
class Pair:
    start: str
    end: str
    before: frozenset[str]  # 어느 열차든 start 앞에 서는 역
    after: frozenset[str]  # 어느 열차든 end 뒤에 서는 역


class Rides:
    """A를 떠나 B에 닿는 열차들. `first(t)`는 t 이후 떠나는 것 가운데 가장 이른 도착."""

    def __init__(self, rides: Iterable[tuple[int, int]]):
        self._rides = sorted(rides)
        self._best: list[tuple[int, int]] = []  # 이 열차부터 뒤에서 가장 이른 (도착, 출발)
        best = (_INF, _INF)
        for dep, arr in reversed(self._rides):
            best = min(best, (arr, dep))
            self._best.append(best)
        self._best.reverse()

    def first(self, t: int) -> tuple[int, int] | None:
        i = bisect_left(self._rides, (t,))
        return self._best[i] if i < len(self._rides) else None


@dataclass(frozen=True)
class SeenTrain:
    """수집기가 본 열차 하나. 서지 않고 지나간 역은 넣지 않는다."""

    dep: dict[str, int]
    arr: dict[str, int]
    express: bool
    dest: str | None


def _pairs(day: DayTrips, line: str) -> list[Pair]:
    stops = [
        [day.station_id(s) for s in p.stops[: p.last_board + 1]]
        for p in day.patterns
        if p.line == line and p.n_trips >= MIN_TRIPS and len(set(p.stops)) == len(p.stops)
    ]
    found: dict[tuple[str, str], tuple[set[str], set[str]]] = {}
    for names in stops:
        span = min(SPAN, len(names) // 2)
        if span == 0:
            continue
        for i in range(len(names) - span):
            found.setdefault((names[i], names[i + span]), (set(), set()))
    for (start, end), (before, after) in found.items():
        for names in stops:
            if start in names and end in names and names.index(start) < names.index(end):
                before.update(names[: names.index(start)])
                after.update(names[names.index(end) + 1 :])
    keys = sorted(found)
    stride = max(1, -(-len(keys) // PAIRS_PER_LINE))
    return [
        Pair(a, b, frozenset(found[a, b][0]), frozenset(found[a, b][1])) for a, b in keys[::stride]
    ]


def _guided(day: DayTrips, line: str, pair: Pair) -> Rides:
    start, end = day.stop_index(pair.start), day.stop_index(pair.end)
    rides = []
    for p in day.patterns:
        if p.line != line or start not in p.stops[: p.last_board + 1]:
            continue
        a = p.stops.index(start)
        if end in p.stops[a + 1 :]:
            b = p.stops.index(end, a + 1)
            rides += [(p.dep(trip, a), p.arr(trip, b)) for trip in range(p.n_trips)]
    return Rides(rides)


def _seen_trains(runs: list[Run], ids: dict[str, str | None]) -> list[SeenTrain]:
    passed = passed_stations(runs)
    leaves: dict[tuple[int, str], dict[str, int]] = {}
    for d in departure_points(runs):
        leaves.setdefault((d.direction, d.train_no), {})[d.statn_id] = d.secs
    out = []
    for run in runs:
        dep = leaves.get((run.direction, run.train_no), {})
        out.append(
            SeenTrain(
                dep={sid: t for statn, t in dep.items() if (sid := ids.get(statn))},
                arr={
                    sid: v.arr
                    for v in run.visits
                    if v.arr is not None
                    and (sid := ids.get(v.statn_id))
                    and not is_pass(run, v, passed)
                },
                express=bool(run.express),
                dest=ids.get(run.dest_statn_id) if run.dest_statn_id else None,
            )
        )
    return out


def _actual(trains: list[SeenTrain], pair: Pair) -> tuple[Rides, list[int], list[int]]:
    """실제로 A에서 B까지 간 열차들과, B를(A를) 지났지만 그 기록이 빠진 열차의 A 출발(B 도착)."""
    rides, no_end, no_start = [], [], []
    for train in trains:
        dep, arr = train.dep.get(pair.start), train.arr.get(pair.end)
        if dep is not None and arr is not None:
            if dep < arr:
                rides.append((dep, arr))
        elif train.express:
            continue  # 급행은 그 역에 서지 않은 것일 수 있다
        elif dep is not None:
            if train.dest == pair.end or any(train.arr.get(s, 0) > dep for s in pair.after):
                no_end.append(dep)
        elif arr is not None and any(train.arr.get(s, _INF) < arr for s in pair.before):
            no_start.append(arr)
    return Rides(rides), sorted(no_end), sorted(no_start)


def _any_between(values: list[int], low: int, high: int) -> bool:
    i = bisect_left(values, low)
    return i < len(values) and values[i] < high


def score_line(
    runs: list[Run],
    ids: dict[str, str | None],
    day: DayTrips,
    line: str,
    coverage: dict[int, int],
) -> dict[str, int] | None:
    """한 노선의 하루. {n, unknown, within60, within180, late300}, 물을 것이 없으면 None.

    `ids`는 statnId → 우리 역 id, `coverage`는 시간대 → 정상 응답 수다.
    """
    trains = _seen_trains(runs, ids)
    left = {s for t in trains for s in t.dep}
    reached = {s for t in trains for s in t.arr}
    counts = {"n": 0, "unknown": 0, "within60": 0, "within180": 0, "late300": 0}
    for pair in _pairs(day, line):
        if pair.start not in left or pair.end not in reached:
            continue  # 실시간 정보가 없는 역(진접 등)
        guided = _guided(day, line, pair)
        actual, no_end, no_start = _actual(trains, pair)
        for t in range(ASK_FROM, ASK_TO, ASK_STEP):
            told = guided.first(t)
            if told is None:
                continue
            arrived, departed = actual.first(t) or (_INF, _INF)
            until = max(told[0], arrived if arrived < _INF else 0)
            if (
                any(
                    coverage.get(band, 0) < DEFAULT.min_coverage
                    for band in range(band_of(t), band_of(until) + 1)
                )
                or _any_between(no_end, t, departed)
                or _any_between(no_start, t, arrived)
            ):
                counts["unknown"] += 1
                continue
            counts["n"] += 1
            for w in WITHIN:
                counts[f"within{w}"] += abs(told[0] - arrived) <= w
            counts["late300"] += arrived - told[0] > LATE_SEC
    return counts if counts["n"] or counts["unknown"] else None


def score_days(
    db: str | Path, trips: dict, history: list[dict], *, today: date, coverage: Coverage
) -> list[dict]:
    """`trips`(마지막으로 올린 운행표)로 안내한 날들을 채점해 `history`에 더한다.

    운행표를 올리지 못한 날은 그 앞의 것으로 안내했으므로 만든 날부터 어제까지 본다.
    이미 채점한 날은 건너뛴다. 한 번에 한 노선만 메모리에 올린다.
    """
    built_on = date.fromisoformat(trips["built_on"])
    done = {d["date"] for d in history}
    first = max(built_on, today - timedelta(days=CATCH_UP_DAYS))
    days = [first + timedelta(days=n) for n in range((today - first).days)]
    days = [d for d in days if d.isoformat() not in done]
    if not days:
        return history
    data = TripsData.from_artifact(trips)
    ids: dict[str, dict[str, str | None]] = {}
    for (line, statn), sid in station_ids(db).items():
        ids.setdefault(line, {})[statn] = sid
    scored = []
    for day in days:
        table = data.day(week_tag(day))
        lines = {}
        for line in sorted({p.line for p in table.patterns}):
            seen = coverage(line, day)
            if seen is None:
                continue
            runs = load_runs(db, line=line, date_from=day, date_to=day)
            counts = score_line(runs, ids.get(line, {}), table, line, seen)
            if counts is not None:
                lines[line] = counts
        if lines:
            scored.append(
                {"date": day.isoformat(), "built_on": built_on.isoformat(), "lines": lines}
            )
    return sorted(history + scored, key=lambda d: d["date"])[-KEEP_DAYS:]


def load_history(path: str | Path) -> list[dict]:
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8"))["days"] if path.is_file() else []


def save_history(path: str | Path, days: list[dict]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(artifact(days), ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def artifact(days: list[dict]) -> dict:
    return {"kind": KIND, "version": VERSION, "days": days}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="어제 안내한 도착을 실제와 견주기")
    parser.add_argument("--db", default="ml_data/collector.sqlite")
    parser.add_argument("--points", default="ml_data/points.sqlite")
    parser.add_argument("--trips", default="ml_data/artifacts/trips_published.json.gz")
    parser.add_argument("--out", default="ml_data/artifacts/accuracy.json")
    parser.add_argument("--day", default="", help="오늘 날짜 대신 쓸 날짜(YYYY-MM-DD)")
    args = parser.parse_args(argv)
    for path in (args.db, args.points, args.trips):
        if not Path(path).is_file():
            print(f"채점할 자료가 없습니다: {path}", file=sys.stderr)
            return 2
    today = date.fromisoformat(args.day) if args.day else datetime.now(KST).date()
    trips = json.loads(gzip.decompress(Path(args.trips).read_bytes()))
    history = load_history(args.out)
    store = PointStore(args.points)
    try:
        days = score_days(args.db, trips, history, today=today, coverage=store.coverage)
    finally:
        store.close()
    save_history(args.out, days)
    print(f"채점: {len(days)}일치, 마지막 {days[-1]['date'] if days else '없음'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
