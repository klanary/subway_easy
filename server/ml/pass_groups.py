"""신분당선: 여러 날의 운행을 통째로 묶어 운행표의 열차 한 대로 만든다(설계 §6.4).

운행 이름(`14-07`)은 날마다 다르고, 실제 열차도 날마다 1~3분씩 다르게 다닌다. 열차 번호로는
묶을 수 없고, 역마다 2분 칸으로 묶으면 운행이 실제보다 1.5배로 불어난다. 그래서 운행마다
기준 시각을 구하고, 운행 수가 가장 보통인 날을 뼈대로 다른 날의 운행을 240초 안에서 가장
가까운 묶음에 붙인다. 그래도 날마다 둘 중 하나만 다닌 이웃 묶음이 남으면 한 대로 줄인다
(2026-12-24 정자, 오지 않는 10:06 열차). 같은 값이 겹치면 역 번호, 날짜, 운행 이름 순으로 고른다.

`ml.b1`이 이 모듈을 부르므로 여기서는 `ml.b1`을 실행 중에 불러오지 않는다.
"""

import statistics
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence, Set
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ml.b1 import Departure

MIN_PASS_DEPARTURES = 3  # 출발이 이보다 적은 운행은 뺀다
SAME_RUN_SEC = 240  # 기준 시각이 이 안이면 같은 운행으로 본다
RECENT_DAYS = 5  # 역과 그 시각, 행선지는 묶음이 보인 최근 이만큼의 날로 정한다
LONELY_SEC = 1_800  # 앞뒤 묶음이 모두 이보다 멀면 따로 떨어진 운행으로 보고 뺀다

RunKey = tuple[date, str]  # (운행일, 운행 이름)
Member = tuple[float, date, str]  # (기준 시각, 운행일, 운행 이름)


@dataclass(frozen=True)
class PassGroup:
    base: float  # 기준 시각(초): 묶음에 든 운행들의 기준 시각 중앙값
    days: tuple[date, ...]  # 보인 날, 오름차순
    dest_name: str | None
    stations: dict[str, int]  # statn_id → 출발 시각(초)


def group_passes(
    points: Sequence["Departure"],
    *,
    min_days: int,
    stale_days: int | None,
    active: Callable[[float], Set[date]] | None = None,
) -> list[PassGroup]:
    """한 요일 구분·한 방향의 출발을 묶음으로 만든다. 기준 시각 순서로 준다.

    `active(기준 시각)`는 그 시간대에 수집이 정상이었던 날이다. 주지 않으면 운행이 있는
    모든 날을 센다. 수집이 빠진 날은 그 운행이 안 보였어도 세지 않는다.
    """
    runs = _runs(points)
    by_day: dict[date, list[tuple[float, str]]] = defaultdict(list)
    for (day, name), base in _base_times(runs).items():
        by_day[day].append((base, name))
    if not by_day:
        return []
    every_day = set(by_day)
    kept: list[PassGroup] = []
    for members in _join_days(by_day):
        base = statistics.median(t for t, _, _ in members)
        days = sorted({day for _, day, _ in members})
        counted = (set(active(base)) if active is not None else every_day) | set(days)
        if len(days) < min_days:
            continue
        if len(days) * 2 < sum(d >= days[0] for d in counted):
            continue  # 처음 보인 날부터 센 날의 절반도 안 보였다
        if stale_days is not None and sum(d > days[-1] for d in counted) >= stale_days:
            continue  # 마지막으로 보인 뒤 내리 안 보였다
        stations, dest_name = _shape(members, runs)
        kept.append(PassGroup(base, tuple(days), dest_name, stations))
    kept.sort(key=lambda g: g.base)
    return _drop_lonely(_drop_alternates(kept))


def _runs(points: Sequence["Departure"]) -> dict[RunKey, dict[str, "Departure"]]:
    """운행마다 역 → 출발. 출발이 세 역이 안 되는 운행은 뺀다."""
    runs: dict[RunKey, dict[str, Departure]] = defaultdict(dict)
    for p in sorted(points, key=lambda p: (p.service_date, p.train_no, p.statn_id, p.secs)):
        runs[(p.service_date, p.train_no)].setdefault(p.statn_id, p)
    return {key: stops for key, stops in runs.items() if len(stops) >= MIN_PASS_DEPARTURES}


def _base_times(runs: dict[RunKey, dict[str, "Departure"]]) -> dict[RunKey, float]:
    """운행마다 기준 시각: 역 시각에서 기준역부터 평소 걸리는 시간을 뺀 값의 중앙값.

    기준역은 가장 많이 나온 역이다. 평소 걸리는 시간을 알 수 있는 역이 하나도 없는 운행은 뺀다.
    """
    counts = Counter(statn for stops in runs.values() for statn in stops)
    if not counts:
        return {}
    ref = min(counts, key=lambda statn: (-counts[statn], statn))
    gaps: dict[str, list[int]] = defaultdict(list)
    for stops in runs.values():
        if ref in stops:
            for statn, p in stops.items():
                gaps[statn].append(p.secs - stops[ref].secs)
    offset = {statn: statistics.median(values) for statn, values in gaps.items()}
    out: dict[RunKey, float] = {}
    for key, stops in runs.items():
        shifted = [p.secs - offset[statn] for statn, p in stops.items() if statn in offset]
        if shifted:
            out[key] = statistics.median(shifted)
    return out


def _join_days(by_day: dict[date, list[tuple[float, str]]]) -> list[list[Member]]:
    """운행 수가 가장 보통인 날을 뼈대로 삼고 나머지 날을 날짜순으로 붙인다. 한 묶음에 하루 하나."""
    size = statistics.median(len(runs) for runs in by_day.values())
    seed = min(by_day, key=lambda day: (abs(len(by_day[day]) - size), day))
    groups: list[list[Member]] = [[(t, seed, name)] for t, name in sorted(by_day[seed])]
    for day in sorted(by_day):
        if day == seed:
            continue
        mids = [statistics.median(t for t, _, _ in g) for g in groups]
        pairs = sorted(
            (abs(t - m), i, name, t)
            for t, name in by_day[day]
            for i, m in enumerate(mids)
            if abs(t - m) <= SAME_RUN_SEC
        )
        taken: set[int] = set()
        placed: set[str] = set()
        for _, i, name, t in pairs:
            if i not in taken and name not in placed:
                groups[i].append((t, day, name))
                taken.add(i)
                placed.add(name)
        groups += [[(t, day, name)] for t, name in sorted(by_day[day]) if name not in placed]
    return groups


def _shape(
    members: list[Member], runs: dict[RunKey, dict[str, "Departure"]]
) -> tuple[dict[str, int], str | None]:
    """묶음의 역별 출발 시각과 행선지를 묶음이 보인 최근 5일로 정한다(설계 §6.4 넷째 규칙).

    그 5일의 절반이 안 되는 날에만 보인 역은 뺀다. 역도 행선지와 같은 날들로 정해야, 행선지가
    바뀐 뒤(광교행 → 정자행) 새 종착역 너머의 역이 옛 시각으로 남지 않는다(최종 리뷰).
    """
    recent = sorted(members, key=lambda m: m[1])[-RECENT_DAYS:]
    seen: dict[str, list[int]] = defaultdict(list)  # 역 → 출발 시각(하루 하나)
    for _, day, name in recent:
        for statn, p in runs[(day, name)].items():
            seen[statn].append(p.secs)
    stations = {
        statn: round(statistics.median(secs))
        for statn, secs in sorted(seen.items())
        if len(secs) * 2 >= len(recent)
    }
    dests = Counter(_common_dest(runs[(day, name)]) for _, day, name in recent)
    return stations, dests.most_common(1)[0][0]


def _common_dest(stops: dict[str, "Departure"]) -> str | None:
    return Counter(p.dest_name for p in stops.values()).most_common(1)[0][0]


def _drop_alternates(groups: list[PassGroup]) -> list[PassGroup]:
    """날마다 둘 가운데 하나만 다닌 이웃 묶음은 한 대로 본다.

    240초 안의 이웃인데, 둘 중 하나라도 다닌 날의 절반도 함께 다니지 않았으면 많이 보인 쪽만
    (같으면 최근에 보인 쪽만) 남긴다. 뒤에 생긴 묶음의 첫날부터 센다. 가장 덜 겹친 쌍부터 뺀다.
    """
    kept = list(groups)
    while True:
        pairs = [
            (_shared_days(a, b), i)
            for i, (a, b) in enumerate(zip(kept, kept[1:], strict=False))
            if b.base - a.base <= SAME_RUN_SEC
        ]
        share, i = min(pairs, default=(1.0, 0))
        if share >= 0.5:
            return kept
        weaker = min((i, i + 1), key=lambda j: (len(kept[j].days), kept[j].days[-1]))
        del kept[weaker]


def _shared_days(a: PassGroup, b: PassGroup) -> float:
    """뒤에 생긴 묶음의 첫날부터, 하나라도 다닌 날 가운데 둘 다 다닌 날의 비율."""
    since = max(a.days[0], b.days[0])
    first, second = ({day for day in g.days if day >= since} for g in (a, b))
    return len(first & second) / len(first | second)


def _drop_lonely(groups: list[PassGroup]) -> list[PassGroup]:
    """앞뒤 묶음이 모두 30분 넘게 떨어진 묶음은 뺀다. 묶음이 하나뿐이면 남긴다."""
    if len(groups) < 2:
        return groups
    kept: list[PassGroup] = []
    for i, g in enumerate(groups):
        near_before = i > 0 and g.base - groups[i - 1].base <= LONELY_SEC
        near_after = i + 1 < len(groups) and groups[i + 1].base - g.base <= LONELY_SEC
        if near_before or near_after:
            kept.append(g)
    return kept
