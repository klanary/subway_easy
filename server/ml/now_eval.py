"""역 화면의 [지금]이 얼마나 맞나. 받아 둔 응답을 서버 코드에 그대로 넣어 채점한다.

재는 방법과 결과는 docs/ml/2026-12-25-now-eval.md에 있다.

- 앱: 시각 t까지 받은 마지막 응답으로 `PositionService`와 `now_eta`가 낸 도착. 못 내면 문구 어림.
- 문구 어림: 서울시 문구("[N]번째 전역" 등)만으로 본 도착. 위치 계산을 넣기 전의 방식이다.
- 실제: 수집 기록에서 t에 아직 떠나지 않은 열차 가운데 가장 이른 도착.
- 응답에 이미 이 역 도착·출발로 찍힌 열차는 안내와 실제에서 모두 뺀다.

구간 시간은 시험하는 날의 앞 7일로만 배운다. 수집 DB는 읽기만 한다.
원본 응답이 남은 날만 잴 수 있다.

사용법 (server/에서):
    python -m ml.now_eval --db ml_data/collector.sqlite --trips <운행표 결과물> \\
        --days 2026-12-14,2026-12-15 --workers 4 --out ml_data/now_eval.md
"""

import argparse
import asyncio
import json
import statistics
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from itertools import repeat
from pathlib import Path
from typing import NamedTuple

from app.cache.ttl_cache import TtlCache
from app.clients.http import rows_of
from app.core.clock import KST
from app.core.config import Settings
from app.core.metrics import Metrics
from app.services.measured import MeasuredData, direction_name
from app.services.normalize import normalize_station_name
from app.services.position_eta import now_eta, path_between
from app.services.position_service import POSITIONS_TTL_SEC, PositionService, TrainPosition
from app.services.remaining_time import compute_remaining_sec
from app.services.station_index import StationIndex
from app.services.timetable import week_tag
from app.services.trips import DayTrips, TripsData
from ml.b1 import is_pass, passed_stations
from ml.dataset import APPROACH, ARRIVE, DEPART, ENTER, Run, station_ids
from ml.passes import load_runs, raw_bodies, unpack
from ml.position_eval import load_artifact, measured_from_runs
from ml.publish import PUBLISH_B2_DAYS

HOURS = (5, 25)  # 자정 넘은 막차까지(운행일 0시부터 시)
STEP_SEC = 600
STATIONS_PER_LINE = 20
ACTUAL_WITHIN_SEC = 1800  # 실제 도착이 이보다 늦으면(운행 끝 등) 그 질문은 세지 않는다
FRESH_SEC = 60  # 마지막 응답이 이보다 오래됐으면 수집이 끊긴 때라 묻지 않는다
FAR_OFF_SEC = 180  # 이보다 크게 틀린 안내는 이른 것과 늦은 것을 따로 센다


class Snapshot(NamedTuple):
    received_at: datetime
    blob: bytes  # 압축한 원본 응답


@dataclass
class DayScore:
    """안내 − 실제(초). `app`과 `text`는 같은 질문의 값이라 길이가 같다."""

    app: list[int] = field(default_factory=list)
    text: list[int] = field(default_factory=list)
    by_position: int = 0  # 앱의 답이 위치 계산인 질문
    unanswered: int = 0  # 열차는 왔는데 안내가 없던 질문


class _Recorded:
    """서울시 대신 받아 둔 응답을 돌려준다."""

    rows: list[dict] = []

    async def fetch_positions(self, line: str) -> list[dict]:
        return self.rows


# 앞 역에 있는 열차와 이 역에 들어오는 열차의 문구
_AT_PREVIOUS = {ENTER: "전역 진입", ARRIVE: "전역 도착", DEPART: "전역 출발"}
_AT_TARGET = {ENTER: "진입", APPROACH: "전역 출발"}


def text_eta(
    pos: TrainPosition, target: str, day_trips: DayTrips, now: datetime
) -> datetime | None:
    """이 열차에 서울시가 붙일 문구를 만들어, 서버가 문구를 읽는 함수로 어림한다."""
    path = path_between(
        day_trips, pos.line, pos.direction, pos.station_id, target,
        dest_name=pos.dest_name, express=pos.express,
    )  # fmt: skip
    if pos.station_id == target:
        message = _AT_TARGET.get(pos.status)
    elif path is None:
        return None
    else:
        stops = len(path) - 1 + (pos.status == APPROACH)
        message = _AT_PREVIOUS[pos.status] if stops == 1 else f"[{stops}]번째 전역"
    left = compute_remaining_sec({"arvlMsg2": message}, now)
    return None if left is None else now + timedelta(seconds=left)


def _ends_at(pos: TrainPosition, target: str) -> bool:
    return pos.dest_name is not None and normalize_station_name(pos.dest_name).id == target


class _Stops:
    """한 역·한 방향에 선 열차들."""

    def __init__(self, stops: Iterable[tuple[int, int | None]]):
        self._stops = sorted(stops, key=lambda s: s[0])
        self._arrivals = [arr for arr, _ in self._stops]

    def next_after(self, t: int, *, standing_known: bool) -> int | None:
        """t에 아직 떠나지 않은 첫 열차의 도착. `standing_known`이면 이미 온 열차는 뺀다."""
        if standing_known:
            i = bisect_right(self._arrivals, t)
        else:
            i = bisect_left(self._arrivals, t)
            if i and (self._stops[i - 1][1] or 0) > t:
                return t
        return self._arrivals[i] if i < len(self._arrivals) else None


def score_day(
    snapshots: Sequence[Snapshot],
    runs: list[Run],
    *,
    line: str,
    day: date,
    index: StationIndex,
    measured: MeasuredData,
    trips: TripsData,
    statn_to_station: dict[tuple[str, str], str],
    watched: bool = False,
    hours: tuple[float, float] = HOURS,
) -> DayScore:
    """한 노선의 하루. `watched`는 서버가 쉬지 않고 지켜보는 노선이다(`position_watch_lines`)."""
    stops: dict[str, dict[str, list[tuple[int, int | None]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    passed = passed_stations(runs)
    for run in runs:
        for v in run.visits:
            sid = statn_to_station.get((line, v.statn_id))
            if sid is None or v.arr is None or v.statn_id == run.dest_statn_id:
                continue
            if not is_pass(run, v, passed):
                stops[direction_name(line, run.direction)][sid].append((v.arr, v.dep))
    asked: dict[str, dict[str, _Stops]] = {}
    for direction, by_station in stops.items():
        names = sorted(by_station)
        chosen = names[:: max(1, len(names) // STATIONS_PER_LINE)][:STATIONS_PER_LINE]
        asked[direction] = {sid: _Stops(by_station[sid]) for sid in chosen}
    day_trips = trips.day(week_tag(day))
    base = datetime.combine(day, time(0), tzinfo=KST)
    out = DayScore()

    async def replay() -> None:
        now = base
        source = _Recorded()

        def clock() -> float:
            return now.timestamp()

        service = PositionService(
            source, index, TtlCache(POSITIONS_TTL_SEC, clock=clock, metrics=Metrics(base)), clock
        )
        received = [s.received_at for s in snapshots]
        shown = 0  # 지켜보는 노선에서 서버가 이미 본 응답 수
        for t in range(round(hours[0] * 3600), round(hours[1] * 3600), STEP_SEC):
            asked_at = base + timedelta(seconds=t)
            last = bisect_right(received, asked_at)
            if not last or (asked_at - received[last - 1]).total_seconds() > FRESH_SEC:
                continue
            for snapshot in snapshots[shown if watched else last - 1 : last]:
                source.rows = rows_of((unpack(snapshot.blob) or {}).get("realtimePositionList"))
                if watched:
                    now = snapshot.received_at
                    await service.positions(line)
            shown = last
            now = asked_at
            trains = await service.positions(line)
            for direction, targets in asked.items():
                there = [p for p in trains if p.direction == direction]
                for target, actual_stops in targets.items():
                    _ask(out, there, target, actual_stops, t, now, day_trips, trips, measured)

    asyncio.run(replay())
    return out


def _ask(
    out: DayScore,
    trains: list[TrainPosition],
    target: str,
    actual_stops: _Stops,
    t: int,
    now: datetime,
    day_trips: DayTrips,
    trips: TripsData,
    measured: MeasuredData,
) -> None:
    came = False
    answers: list[tuple[datetime, bool]] = []  # (앱이 보일 도착, 위치 계산인가)
    texts: list[datetime] = []
    for p in trains:
        if _ends_at(p, target):
            continue
        if p.station_id == target and p.status in (ARRIVE, DEPART):
            came = True
            continue
        text = text_eta(p, target, day_trips, now)
        if text is None:
            continue
        texts.append(text)
        eta = now_eta(p, target, trips=trips, measured=measured, now=now)
        answers.append((text, False) if eta is None else (eta, True))
    actual = actual_stops.next_after(t, standing_known=came)
    if actual is None or actual - t > ACTUAL_WITHIN_SEC:
        return
    if not answers:
        out.unanswered += 1
        return
    first, by_position = min(answers)
    out.app.append(round((first - now).total_seconds()) + t - actual)
    out.text.append(round((min(texts) - now).total_seconds()) + t - actual)
    out.by_position += by_position


def score_line(
    line: str, db: str, trips_path: str, stations_db: str, days: Sequence[date]
) -> dict[date, DayScore]:
    trips = TripsData.from_artifact(load_artifact(trips_path))
    index = StationIndex.load(stations_db)
    statn = {key: sid for key, sid in station_ids(db).items() if key[0] == line and sid}
    learn = timedelta(days=PUBLISH_B2_DAYS)
    runs = load_runs(db, line=line, date_from=min(days) - learn, date_to=max(days))
    out = {}
    for day in days:
        before = [r for r in runs if day - learn <= r.service_date < day]
        out[day] = score_day(
            [Snapshot(*row) for row in raw_bodies(db, line, day)],
            [r for r in runs if r.service_date == day],
            line=line,
            day=day,
            index=index,
            measured=measured_from_runs(before, statn),
            trips=trips,
            statn_to_station=statn,
            watched=line in Settings(_env_file=None).position_watch_lines,
        )
    return out


Results = dict[str, dict[date, DayScore]]  # 노선 → 시험한 날 → 점수


def _pool(results: Results, day: date | None = None) -> DayScore:
    """노선들의 점수를 합친다. `day`를 주면 그날만."""
    out = DayScore()
    for s in (s for days in results.values() for d, s in days.items() if day in (None, d)):
        out.app += s.app
        out.text += s.text
        out.by_position += s.by_position
        out.unanswered += s.unanswered
    return out


def _within(errors: Sequence[int], sec: int = 60) -> float:
    return sum(abs(e) <= sec for e in errors) / len(errors)


def _row(name: str, score: DayScore) -> str:
    if not score.app:
        return f"| {name} | 0 |" + " - |" * 10
    cells = [name, f"{len(score.app):,}"]
    for errors in (score.text, score.app):
        sizes = [abs(e) for e in errors]
        cells += [
            f"{_within(errors):.0%}",
            f"{statistics.median(sizes):.0f}초",
            f"{statistics.fmean(sizes):.0f}초",
        ]
    cells.append(f"{sum(e < -FAR_OFF_SEC for e in score.app) / len(score.app):.1%}")
    cells.append(f"{sum(e > FAR_OFF_SEC for e in score.app) / len(score.app):.1%}")
    cells.append(f"{score.by_position / len(score.app):.0%}")
    cells.append(f"{score.unanswered / (score.unanswered + len(score.app)):.0%}")
    return "| " + " | ".join(cells) + " |"


def render(results: Results) -> str:
    lines = [
        "| 노선 | 질문 | 문구 1분 안 | 문구 중앙값 | 문구 평균 | 앱 1분 안 | 앱 중앙값 | 앱 평균"
        " | 앱 3분 넘게 이름 | 앱 3분 넘게 늦음 | 위치로 답함 | 안내 없음 |",
        "|" + "---|" * 12,
    ]
    for line in sorted(results):
        lines.append(_row(line, _pool({line: results[line]})))
    lines.append(_row(f"**전부 {len(results)}개 노선**", _pool(results)))
    lines += ["", "| 시험한 날 | 질문 | 문구 1분 안 | 앱 1분 안 |", "|---|---|---|---|"]
    for day in sorted({day for days in results.values() for day in days}):
        score = _pool(results, day)
        if score.app:
            lines.append(
                f"| {day} ({'월화수목금토일'[day.weekday()]}) | {len(score.app):,}"
                f" | {_within(score.text):.0%} | {_within(score.app):.0%} |"
            )
    better = [
        line
        for line in sorted(results)
        if (s := _pool({line: results[line]})).app
        and statistics.fmean(map(abs, s.app)) < statistics.fmean(map(abs, s.text))
        and _within(s.app) >= _within(s.text)
    ]
    lines += ["", f"position_now_lines = {json.dumps(better, ensure_ascii=False)}", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="[지금] 도착을 받아 둔 응답으로 되돌려 보기")
    parser.add_argument("--db", default="ml_data/collector.sqlite")
    parser.add_argument("--trips", required=True, help="운행표 결과물(trips-server, json 또는 gz)")
    parser.add_argument("--stations-db", default="data/stations.sqlite")
    parser.add_argument("--days", required=True, help="시험할 운행일(쉼표로 나눔)")
    parser.add_argument("--workers", type=int, default=1, help="노선을 동시에 몇 개 잴지")
    parser.add_argument("--out", default="ml_data/now_eval.md")
    args = parser.parse_args(argv)
    days = sorted(date.fromisoformat(d) for d in args.days.split(","))
    lines = Settings(_env_file=None).position_now_lines
    with ProcessPoolExecutor(args.workers) as pool:
        scores = pool.map(
            score_line, lines, repeat(args.db), repeat(args.trips), repeat(args.stations_db),
            repeat(days),
        )  # fmt: skip
        report = render(dict(zip(lines, scores, strict=True)))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(report, encoding="utf-8")
    print(f"→ {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
