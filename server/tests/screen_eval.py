"""역 화면에 맨 앞으로 보인 열차가 실제로 언제 왔나, 그리고 그 앞에 빠뜨린 열차가 있나.

녹화한 전 역 응답을 서버에 그대로 넣고(`tests/replay.py`) 수집 기록의 실제 도착과 견준다.
위치가 있는 열차만 재는 `ml/now_eval.py`와 달리, 서울시의 초 단위 시간과 시간표로 답한 열차도
모두 들어간다.

- 질문: 역·호선·방향마다 하나. 이미 와 있는 열차를 뺀 맨 앞 열차가 언제 온다고 했나.
- 실제: 그 방향에서 아직 떠나지 않은 첫 열차의 도착. 화면에서 뺀 와 있는 열차는 실제에서도 뺀다.
  그 열차가 운행을 시작하는 역이면 출발로 견준다. 시간표가 알려 주는 것도 출발이다.
- 노선: 그날의 수집 기록이 있는 노선 전부.
- 건너뜀: 이번 열차와 다음 열차보다 1분 넘게 먼저 왔는데 화면에 없던 열차가 있는 칸. 이 표의 오차는
  순서가 아니라 같은 번호의 열차가 온 때와 견준다.

    python -m tests.screen_eval --db 새.sqlite [녹화본.json.xz ...]      (server/에서)

녹화본을 주지 않으면 재생 시험의 녹화본으로 잰다. DB에는 그날의 수집 기록이 있어야 한다.
"""

import argparse
import asyncio
import csv
import logging
import statistics
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from itertools import zip_longest
from pathlib import Path
from typing import NamedTuple

from app.core.container import AppServices
from app.models.schemas import Train
from app.services.measured import direction_name
from app.services.normalize import bare_no
from app.services.timetable import week_tag
from app.services.trips import TripsData
from ml.b1 import is_pass, passed_stations
from ml.dataset import station_ids
from ml.now_eval import ACTUAL_WITHIN_SEC
from ml.parse import service_day_bounds
from ml.passes import load_runs
from tests.replay import load, recording_path, recordings, services_at

SOURCES = {
    "position": "위치 계산",
    "realtime": "서울시의 초 단위 시간",
    "timetable": "시간표",
    "measured": "시간표",
}
Way = tuple[str, str, str]  # 호선, 방향, 역
SAME_TIME_SEC = 60  # 이보다 가까이 온 두 열차는 어느 쪽이 먼저인지 따지지 않는다


class Stop(NamedTuple):
    """실제로 역에 선 열차. 시각은 운행일 0시부터 센 초다."""

    arr: int
    dep: int | None
    due: int  # 타려는 사람이 기다리는 때. 첫 역이면 출발, 나머지는 도착
    train_no: str


@dataclass(frozen=True)
class Shown:
    """맨 앞에 보인 열차. 시간은 녹화한 순간부터 센 초다."""

    recording: str
    line: str
    direction: str
    station: str
    train_no: str
    source: str
    said: int
    came: int | None = None  # 실제 첫 열차. None이면 30분 안에 오지 않았다

    @property
    def late(self) -> int:
        """안내가 실제보다 늦은 초. 음수면 이르게 안내했다."""
        assert self.came is not None
        return self.said - self.came


@dataclass(frozen=True)
class Slot:
    """화면의 이번 열차(`order` 0)나 다음 열차(1) 한 칸."""

    line: str
    order: int
    skipped: bool
    late: int | None  # 같은 번호의 열차가 온 때와 견준다. 오지 않았으면 None


def slots(line: str, trains: Iterable[Train], stops: Iterable[Stop], t: int) -> list[Slot]:
    """`t`에 보인 앞의 두 대를, 실제로 선 열차와 견준다."""
    coming = sorted((s for s in stops if s.due > t - SAME_TIME_SEC), key=lambda s: s.due)
    came = {s.train_no: s.due for s in reversed(coming)}
    timed = sorted(
        (x.remaining_sec, bare_no(x.train_no)) for x in trains if x.remaining_sec is not None
    )
    numbers = {no for _, no in timed}
    out = []
    for order, (sec, no) in enumerate(timed[:2]):
        said, own = t + sec, came.get(no)
        until = min(said, said if own is None else own) - SAME_TIME_SEC
        skipped = any(t < s.due <= until and s.train_no not in numbers for s in coming)
        out.append(Slot(line, order, skipped, None if own is None else said - own))
    return out


async def shown_trains(services: AppServices, lines: set[str]) -> dict[Way, list[Train]]:
    """녹화한 순간 역·호선·방향마다 보인, 시각을 아는 열차들."""
    ways: dict[Way, list[Train]] = defaultdict(list)
    try:
        for station in services.stations.all():
            answer, _ = await services.arrivals.get_arrivals(station.id)
            for group in answer.groups:
                if group.line in lines and group.direction:
                    # 방면이 갈라져 묶음이 나뉘어도 실제는 방향으로만 안다
                    ways[(group.line, group.direction, station.id)] += [
                        t for t in group.trains if t.remaining_sec is not None
                    ]
    finally:
        await services.http.aclose()
    return ways


def first_train(name: str, way: Way, trains: Sequence[Train]) -> tuple[Shown, bool] | None:
    """맨 앞 열차와, 그 앞에 와 있는 열차가 있었는지."""
    coming = [t for t in trains if t.remaining_sec or t.current_station != way[2]]
    if not coming:
        return None
    first = min(coming, key=lambda t: t.remaining_sec or 0)
    shown = Shown(name, *way, first.train_no or "", first.basis, first.remaining_sec or 0)
    return shown, len(coming) < len(trains)


def actual_stops(db: str, day: date, trips: TripsData) -> dict[Way, list[Stop]]:
    """그 운행일에 역마다 선 열차. 그 역이 종착이거나 서지 않고 지나간 열차는 탈 수 없어 뺀다.

    코레일 노선은 출발을 알려 주지 않는다. 그 첫 역의 출발은 다음 역에 도착한 때에서
    운행표의 운행 시간을 빼서 얻는다.
    """
    ids, plan = station_ids(db), trips.day(week_tag(day))
    stops: dict[Way, list[Stop]] = defaultdict(list)
    runs = load_runs(db, date_from=day, date_to=day)
    passed = passed_stations(runs)
    for run in runs:
        direction = direction_name(run.line, run.direction)
        planned = plan.run_by_no(run.line, direction, run.train_no)
        for v, following in zip_longest(run.visits, run.visits[1:]):
            sid = ids.get((run.line, v.statn_id))
            if sid is None or v.arr is None or v.statn_id == run.dest_statn_id:
                continue
            if is_pass(run, v, passed):
                continue
            dep, due = v.dep, v.arr
            if planned is not None and sid == planned.stops[0]:
                after = following and ids.get((run.line, following.statn_id))
                if dep is None and after == planned.stops[1] and following.arr is not None:
                    dep = following.arr - (planned.arrs[1] - planned.deps[0])
                due = max(v.arr, dep or 0)
            stops[(run.line, direction, sid)].append(
                Stop(v.arr, dep, due, bare_no(run.train_no.split("-")[0]))
            )
    return stops


def next_due(stops: Iterable[Stop], t: int, *, standing_known: bool) -> int | None:
    """t에 아직 떠나지 않은 첫 열차를 탈 때. `standing_known`이면 이미 온 열차는 뺀다."""
    coming = [s for s in stops if s.arr > t or (not standing_known and (s.dep or s.arr) >= t)]
    return max(t, min(s.due for s in coming)) if coming else None


async def score(db: str, paths: Iterable[Path]) -> tuple[list[Shown], list[Slot]]:
    firsts, places = [], []
    for path in paths:
        recording = load(path)
        services = services_at(recording)
        trips = services.measured.current_trips()
        assert trips is not None
        now = datetime.fromisoformat(recording["at"])
        day = (now - timedelta(hours=1)).date()  # 운행일은 01시에 바뀐다
        t = round((now - service_day_bounds(day)[0]).total_seconds())
        stops = actual_stops(db, day, trips)
        lines = {line for line, _, _ in stops}
        name = path.name.removesuffix(".json.xz")
        for way, trains in (await shown_trains(services, lines)).items():
            real = stops.get(way, [])
            if real:
                places += slots(way[0], trains, real, t)
            if (first := first_train(name, way, trains)) is None:
                continue
            shown, standing = first
            at = next_due(real, t, standing_known=standing)
            came = at - t if at is not None and at - t <= ACTUAL_WITHIN_SEC else None
            firsts.append(replace(shown, came=came))
    return firsts, places


def _row(name: str, late: Sequence[int], total: int) -> str:
    if not late:
        return f"| {name} | 0 | - | - | - | - | - | - |"
    sizes = [abs(x) for x in late]
    cells = [
        f"{len(late):,} ({len(late) / total:.0%})",
        f"{sum(x <= 60 for x in sizes) / len(late):.0%}",
        f"{sum(x <= 180 for x in sizes) / len(late):.0%}",
        f"{statistics.median(sizes):.0f}초",
        f"{statistics.fmean(sizes):.0f}초",
        f"{sum(x < -180 for x in late) / len(late):.1%}",
        f"{sum(x > 180 for x in late) / len(late):.1%}",
    ]
    return f"| {name} | " + " | ".join(cells) + " |"


def render(shown: Sequence[Shown]) -> str:
    known = [s for s in shown if s.came is not None]
    lines = [
        "| | 열차 | 1분 안 | 3분 안 | 오차 중앙값 | 오차 평균 | 3분 넘게 이름 | 3분 넘게 늦음 |",
        "|---|---|---|---|---|---|---|---|",
        _row("**전부**", [s.late for s in known], len(known)),
    ]
    for key in (lambda s: SOURCES[s.source], lambda s: s.line, lambda s: s.recording):
        groups: dict[str, list[int]] = defaultdict(list)
        for s in known:
            groups[key(s)].append(s.late)
        lines += [_row(name, groups[name], len(known)) for name in sorted(groups)]
    lines += ["", f"30분 안에 실제로 온 열차가 없어 재지 못한 것: {len(shown) - len(known)}"]
    return "\n".join(lines)


def render_slots(places: Sequence[Slot]) -> str:
    lines = ["| | 칸 | 건너뜀 | 번호를 찾은 칸 | 1분 안 | 3분 안 |", "|---|---|---|---|---|---|"]
    for order, name in enumerate(("이번 열차", "다음 열차")):
        mine = [s for s in places if s.order == order]
        late = [abs(s.late) for s in mine if s.late is not None]
        lines.append(
            f"| {name} | {len(mine):,} | {sum(s.skipped for s in mine) / len(mine):.1%}"
            f" | {len(late):,} | {sum(x <= 60 for x in late) / len(late):.0%}"
            f" | {sum(x <= 180 for x in late) / len(late):.0%} |"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="역 화면의 첫 열차를 실제 도착과 견준다.")
    parser.add_argument("--db", required=True, help="그날의 수집 기록이 든 DB(읽기만 한다)")
    parser.add_argument("--rows", type=Path, help="열차마다 한 줄씩 적을 CSV")
    parser.add_argument("recordings", nargs="*", type=Path)
    args = parser.parse_args()
    logging.disable(logging.WARNING)
    paths = args.recordings or [recording_path(name) for name in recordings()]
    shown, places = asyncio.run(score(args.db, paths))
    print(render(shown), render_slots(places), sep="\n\n")
    if args.rows:
        with args.rows.open("w", encoding="utf-8", newline="") as f:
            rows = csv.DictWriter(f, list(asdict(shown[0])))
            rows.writeheader()
            rows.writerows(map(asdict, shown))


if __name__ == "__main__":
    main()
