"""서버로 보내기 전에 실측 시간표(B1)의 틀린 출발을 바로잡는다(2026-12-24).

- 시발역: 위치 API가 출발을 알리지 않는 노선(경춘선·경의중앙선 등)은 "도착 + 정차"로 어림하는데,
  시발역에서는 열차가 길게는 한 시간 서 있다. 다음 역 도착에서 달리는 시간을 빼 다시 셈한다.
- 공항철도 직통: 서지 않는 역에서도 도착·출발이 와서 일부가 정차로 남는다. 서는 역만 남긴다.

`points.sqlite`에 쌓인 지난 날의 관측에도 바로 듣도록 관측을 모을 때가 아니라 여기서 고친다.
"""

from collections import defaultdict

from app.services.geo import haversine_m

DEFAULT_DWELL_SEC = 30
AVG_SPEED_MPS = 12.5  # 구간 관측이 없을 때의 평균 속도(시속 45km, 정차 포함)
# 셈한 출발이 이보다 늦을 때만 고친다. 출발이 찍히는 노선에서 같은 셈은 실제 출발보다
# 중앙값 4~16초 일렀다(2026-11-16, 1,278편).
FIRST_WAIT_SEC = 120
# 급행이 서는 역이 정해진 노선. 12-23까지의 실측에서 직통 84편이 모두 잡힌 역은 이 셋뿐이다.
EXPRESS_STOPS: dict[str, frozenset[str]] = {
    "공항철도": frozenset({"서울", "인천공항1터미널", "인천공항2터미널"})
}


def correct_departures(b1: dict, b2: dict | None, coords: dict[str, tuple[float, float]]) -> None:
    """`b1`의 칸을 그 자리에서 고친다(VM 메모리가 작아 복사하지 않는다)."""
    _drop_passing(b1)
    _fix_first_departures(b1, b2 or {}, coords)


def _station_id(b1: dict, line: str, statn: str) -> str | None:
    return (b1["stations"].get(f"{line}|{statn}") or {}).get("station_id")


def _drop_passing(b1: dict) -> None:
    for key, entries in b1["cells"].items():
        _, line, _, statn = key.split("|")
        stops = EXPRESS_STOPS.get(line)
        if stops is not None and _station_id(b1, line, statn) not in stops:
            entries[:] = [e for e in entries if not e.get("express")]


def _fix_first_departures(b1: dict, b2: dict, coords: dict[str, tuple[float, float]]) -> None:
    dwells, hops = b2.get("dwell") or {}, b2.get("hops") or {}
    # 정차 시간은 도착·출발이 둘 다 찍혀야 나온다. 출발을 알리는 노선은 모든 역에서 알리므로
    # 관측한 출발을 그대로 믿는다(2026-11-16: 공항철도·GTX-A·신림선·우이신설선).
    reports_departure = {key.split("|")[0] for key in dwells}
    runs: dict[tuple[str, str, str, str], list[tuple[int, str, dict]]] = defaultdict(list)
    for key, entries in b1["cells"].items():
        day_type, line, code, statn = key.split("|")
        if b1["modes"].get(line) != "train_no" or line in reports_departure:
            continue
        for e in entries:
            if e.get("train_no"):
                runs[(day_type, line, code, e["train_no"])].append((e["secs"], statn, e))

    def ride_sec(line: str, code: str, first: str, second: str) -> float | None:
        """첫 역 → 다음 역. 같은 방향의 구간 시간에는 첫 역에서 기다린 시간이 섞여 반대로 본다."""
        back = hops.get(f"{line}|{1 - int(code)}|{second}|{first}|0")
        if back is not None:
            return back["median"] - DEFAULT_DWELL_SEC
        a = coords.get(_station_id(b1, line, first) or "")
        b = coords.get(_station_id(b1, line, second) or "")
        return haversine_m(*a, *b) / AVG_SPEED_MPS if a and b else None

    changed = set()
    for (day_type, line, code, _), stops in runs.items():
        if len(stops) < 2:
            continue
        (first_secs, first, entry), (second_secs, second, _) = sorted(stops, key=lambda s: s[0])[:2]
        ride = ride_sec(line, code, first, second)
        if ride is None:
            continue
        leaves = round(second_secs - DEFAULT_DWELL_SEC - ride)
        if leaves - first_secs > FIRST_WAIT_SEC:
            entry["secs"] = leaves
            changed.add(f"{day_type}|{line}|{code}|{first}")
    for key in changed:
        b1["cells"][key].sort(key=lambda e: (e["secs"], e.get("train_no") or ""))
