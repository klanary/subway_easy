"""같은 열차 번호가 하루에 여러 번 오가는 노선(신분당선)의 운행을 원본 응답에서 나눈다.

이벤트 표는 (운행일, 호선, 열차 번호, 역, 상태)마다 한 줄만 남긴다. 신분당선은 열차 하나가
같은 번호로 하루 여러 번 오가서(회차) 두 번째 운행부터 기록이 사라진다(2026-12-17 확인).
그래서 이 노선은 수집 DB의 원본 응답(14일 보관)을 다시 읽어, 방향이 바뀌거나 30분 넘게
끊기면 새 운행으로 나눈다. 운행 이름(`14-07`)은 열차 번호 자리에 들어가지만 실제 번호가
아니므로 서버와 앱에 보내지 않는다.
"""

import json
import statistics
import zlib
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import replace
from datetime import date, datetime, time
from pathlib import Path

from app.core.clock import KST
from ml.dataset import ARRIVE, DEPART, Obs, Run, _open_ro, build_runs, load_events
from ml.parse import CODE_OK, Event, parse_rows, service_day_bounds

PASS_LINES: frozenset[str] = frozenset({"신분당선"})

PASS_GAP_SEC = 1_800  # 같은 방향이어도 이만큼 넘게 끊기면 새 운행이다
EARLY_FIRST_SEC = 5 * 3600 + 15 * 60  # 이보다 먼저 처음 보인 운행은 빈 차로 나온 것이다
EARLY_KEEP_SEC = 5 * 3600 + 25 * 60  # 그런 운행은 이 뒤의 기록만 남긴다
MIN_PASS_STATIONS = 3  # 도착·출발이 찍힌 역이 이보다 적은 운행은 버린다

_MOVES = frozenset({ARRIVE, DEPART})


def split_day(events: Iterable[Event], day: date) -> list[Obs]:
    """그 운행일의 기록을 운행으로 나눈다. 열차 번호 자리에는 운행 이름(`14-07`)이 들어간다.

    `events`는 받은 순서대로 준다. 시각·역·상태가 같은 기록이 여럿이면 먼저 받은 것을 쓴다.
    이상값 표시가 달린 기록과 다른 운행일의 기록은 뺀다.
    """
    start = datetime.combine(day, time(0), tzinfo=KST)
    seen: dict[str, dict[tuple[datetime, str, int], Event]] = defaultdict(dict)
    for e in events:
        if e.service_date == day and e.flag is None:
            seen[e.train_no].setdefault((e.event_at, e.statn_id, e.status), e)
    out: list[Obs] = []
    for train_no in sorted(seen):
        number, direction, last, ended = 0, None, None, False
        passes: dict[int, dict[tuple[str, int], Event]] = defaultdict(dict)
        for (at, statn, status), e in sorted(seen[train_no].items(), key=lambda kv: kv[0]):
            if e.direction != direction or (at - last).total_seconds() > PASS_GAP_SEC:
                number, direction, ended = number + 1, e.direction, False
            last = at
            if ended and statn != e.dest_statn_id:
                continue  # 행선지에 닿은 뒤 같은 방향으로 다른 역에 찍힌 기록은 잘못 온 것이다
            ended = ended or (statn == e.dest_statn_id and status == ARRIVE)
            passes[number].setdefault((statn, status), e)
        for number, kept in passes.items():
            out += _observations(start, f"{train_no}-{number:02d}", list(kept.values()))
    return out


def _observations(start: datetime, name: str, kept: list[Event]) -> list[Obs]:
    """한 운행의 기록. 첫차 전 빈 차 구간을 덜고, 너무 짧으면 버리고, 행선지를 하나로 맞춘다."""
    timed = [(round((e.event_at - start).total_seconds()), e) for e in kept]
    moves = [secs for secs, e in timed if e.status in _MOVES]
    if moves and min(moves) < EARLY_FIRST_SEC:
        timed = [(secs, e) for secs, e in timed if secs >= EARLY_KEEP_SEC]
    if len({e.statn_id for _, e in timed if e.status in _MOVES}) < MIN_PASS_STATIONS:
        return []
    counts = Counter((e.dest_statn_id, e.dest_name) for _, e in timed)
    dest_statn_id, dest_name = counts.most_common(1)[0][0]
    return [
        Obs(
            service_date=e.service_date,
            day_type=e.day_type,
            line=e.line,
            direction=e.direction,
            train_no=name,
            statn_id=e.statn_id,
            station_id=None,  # 운행을 만들 때는 쓰지 않는다
            status=e.status,
            secs=secs,
            dest_statn_id=dest_statn_id,
            dest_name=dest_name,
            express=e.express,
            last_train=e.last_train,
            flag=None,
        )
        for secs, e in timed
    ]


def _window(day: date) -> tuple[str, str]:
    """그 운행일에 받은 원본의 시각 범위(01:00부터 다음 날 01:00 전), 수집 DB와 같은 꼴."""
    _, start, end = service_day_bounds(day)
    return start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds")


def raw_rows(db_path: str | Path, line: str, day: date) -> int:
    """그 운행일에 받은 그 호선의 정상 응답 수."""
    start, end = _window(day)
    con = _open_ro(db_path)
    try:
        (n,) = con.execute(
            "SELECT COUNT(*) FROM raw_snapshots"
            " WHERE line = ? AND received_at >= ? AND received_at < ? AND code = ?",
            (line, start, end, CODE_OK),
        ).fetchone()
    finally:
        con.close()
    return n


def _raw_events(db_path: str | Path, line: str, day: date) -> Iterator[Event]:
    """그 운행일의 정상 응답에서 읽은 기록, 받은 순서대로. 깨진 응답은 건너뛴다."""
    start, end = _window(day)
    con = _open_ro(db_path)
    try:
        rows = con.execute(
            "SELECT received_at, body FROM raw_snapshots"
            " WHERE line = ? AND received_at >= ? AND received_at < ? AND code = ?"
            " ORDER BY received_at, id",
            (line, start, end, CODE_OK),
        ).fetchall()
    finally:
        con.close()
    for received_at, blob in rows:
        try:
            body = json.loads(zlib.decompress(blob))
        except (zlib.error, ValueError):
            continue
        if isinstance(body, dict):
            yield from parse_rows(body, line, datetime.fromisoformat(received_at))[0]


def pass_runs(db_path: str | Path, line: str, day: date) -> list[Run]:
    """그 운행일의 원본 응답에서 나눈 운행. 원본이 없으면 []."""
    return origin_departures(build_runs(split_day(_raw_events(db_path, line, day), day)))


def origin_departures(runs: list[Run]) -> list[Run]:
    """첫 역 출발이 안 찍힌 운행은 다음 역 출발에서 그날 같은 구간의 평소 시간을 빼 둔다.

    시발역에 일찍 들어와 선 열차(신사 첫차는 길게 13분)는 출발이 안 찍히곤 해, 도착 + 정차로
    어림하면 몇 분 이르다. 2026-11-27~12-17 원본에서 출발이 찍힌 운행으로 견주면 그날 첫
    운행의 차이가 중앙값 105~270초 이름에서 4초 안으로 줄었다(docs/ml/2026-12-shinbundang-trips.md).
    평소 시간은 그날 두 역 출발이 모두 찍힌 운행의 출발→출발 중앙값이다. 그 값이 없거나
    도착보다 앞서게 되면 그대로 둔다.
    """
    gaps: dict[tuple[int, str, str], list[int]] = defaultdict(list)
    for run in runs:
        for a, b in zip(run.visits, run.visits[1:], strict=False):
            if a.dep is not None and b.dep is not None:
                gaps[(run.direction, a.statn_id, b.statn_id)].append(b.dep - a.dep)
    out: list[Run] = []
    for run in runs:
        if len(run.visits) >= 2:
            first, second = run.visits[0], run.visits[1]
            hop = gaps.get((run.direction, first.statn_id, second.statn_id))
            if first.dep is None and first.arr is not None and second.dep is not None and hop:
                dep = second.dep - round(statistics.median(hop))
                if dep >= first.arr:
                    run = replace(run, visits=(replace(first, dep=dep), *run.visits[1:]))
        out.append(run)
    return out


def _event_dates(
    db_path: str | Path, line: str, date_from: date | None, date_to: date | None
) -> list[date]:
    """이벤트 표에 그 호선 기록이 있는 운행일(양 끝 포함), 오름차순."""
    conditions, params = ["line = ?"], [line]
    if date_from is not None:
        conditions.append("service_date >= ?")
        params.append(date_from.isoformat())
    if date_to is not None:
        conditions.append("service_date <= ?")
        params.append(date_to.isoformat())
    con = _open_ro(db_path)
    try:
        rows = con.execute(
            f"SELECT DISTINCT service_date FROM events WHERE {' AND '.join(conditions)} ORDER BY 1",
            params,
        ).fetchall()
    finally:
        con.close()
    return [date.fromisoformat(d) for (d,) in rows]


def load_runs(
    db_path: str | Path,
    *,
    line: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[Run]:
    """분석이 운행을 읽는 유일한 입구. 날짜는 양 끝을 포함한다.

    `PASS_LINES`는 이벤트 표에 기록이 있는 운행일마다 원본 응답에서 나눈다. 나머지 노선은
    `build_runs(load_events(...))`와 똑같다. 순서도 `build_runs`처럼 (날짜, 호선, 방향, 번호)다.
    """
    runs: list[Run] = []
    if line not in PASS_LINES:
        events = load_events(db_path, date_from=date_from, date_to=date_to, line=line)
        if line is None:
            events = [o for o in events if o.line not in PASS_LINES]
        runs = build_runs(events)
    for pass_line in sorted(PASS_LINES if line is None else PASS_LINES & {line}):
        for day in _event_dates(db_path, pass_line, date_from, date_to):
            runs += pass_runs(db_path, pass_line, day)
    return sorted(runs, key=lambda r: (r.service_date, r.line, r.direction, r.train_no))
