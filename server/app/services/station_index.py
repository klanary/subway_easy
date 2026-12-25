"""역 기준 데이터(stations.sqlite)를 메모리에 올려 찾기·검색·가까운 역을 제공한다 (스펙 6.5)."""

import re
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from app.services.geo import haversine_m
from app.services.normalize import is_chosung_query, normalize_station_name

_NUMBERED_LINE = re.compile(r"^(\d+)호선$")

# 서울시 실시간 도착·시간표가 다루지 않는 노선(재설계 스펙 D4). 노선도에는 그리되 열차 정보는 없다.
NON_SEOUL_LINES: frozenset[str] = frozenset(
    {"인천1호선", "인천2호선", "에버라인선", "의정부선", "김포골드라인"}
)

# 역 번호(FR_CODE)가 커지는 쪽의 방향. 2026-11-12 실시간 전 역 조회(1,237개)와 대조했다.
# 대부분 하행, 2호선은 내선(순환이라 번호가 크게 뛰면 반대), 9호선·우이신설선은 상행.
# 경의중앙선·공항철도는 구간마다 달라 규칙을 쓰지 않는다(실시간 조회 표에만 의존).
_INCREASING: dict[str, tuple[str, str]] = {"2호선": ("내선", "외선")}
_INCREASING_UP = frozenset({"9호선", "우이신설선"})
_NO_RULE = frozenset({"경의중앙선", "공항철도"})
_FR_CODE = re.compile(r"^([A-Z]*)(\d+)$")
_WRAP_GAP = 30  # 순환선에서 이보다 크게 번호가 뛰면 한 바퀴를 넘은 것
_OPPOSITE = {"상행": "하행", "하행": "상행", "내선": "외선", "외선": "내선"}


@dataclass(frozen=True)
class Station:
    id: str
    name: str  # 화면에 보이는 이름(display_name)
    lines: tuple[str, ...]
    lat: float
    lng: float
    chosung: str
    api_name: str


def _line_order(line: str) -> tuple[int, int, str]:
    """숫자 호선을 번호순으로 먼저, 나머지는 이름순."""
    match = _NUMBERED_LINE.match(line)
    return (0, int(match.group(1)), "") if match else (1, 0, line)


def _rank(key: str, q: str) -> int | None:
    """0 완전 일치, 1 앞부분 일치, 2 포함. 맞지 않으면 None."""
    if key == q:
        return 0
    if key.startswith(q):
        return 1
    return 2 if q in key else None


# (역 id, 호선) → 그 호선만의 실시간 조회 이름(2026-11-22 실제 응답으로 확인. 올림픽공원 5호선은
# 2026-12-18: "올림픽공원"으로 물으면 9호선 열차만 온다).
LINE_API_NAMES: dict[tuple[str, str], str] = {
    ("서울", "GTX-A"): "서울역",
    ("신촌", "경의중앙선"): "신촌(경의중앙선)",
    ("올림픽공원", "5호선"): "올림픽공원(한국체대)",
}

# 역사마스터에도 서울시 역 정보에도 없지만 열차가 서는 (역 id, 호선). ITX-청춘은 용산에서 떠나고,
# 실시간 API가 경춘선으로 준다(2026-12-18 실제 응답). 이름 찾기에만 쓰고, 검색과 역 화면의 호선
# 목록(`Station.lines`)에는 넣지 않는다(2026-12-19 판단): 용산에는 승차권을 따로 사는 ITX-청춘만
# 서서 경춘선 전철을 타는 역으로 잘못 알게 되고, 실시간 도착 API도 용산에서는 경춘선 열차를 주지
# 않아 역 화면에 보여 줄 실시간 열차와 다음 역이 없다.
EXTRA_STOPS: frozenset[tuple[str, str]] = frozenset({("용산", "경춘선")})

# 실시간 방면이 그 묶음 열차의 실제 다음 역과 다른 곳: (역 id, 호선, 방향) → 실제 다음 역 id.
# 6호선 응암 순환(응암 → 역촌 → … → 구산 → 응암, 한 방향. 2026-12-18 열차 번호·위치·공식
# 시간표로 확인): 새절에서 오는 열차는 상행 "응암순환(상선)행"으로 와서 응암에서 번호를 바꿔
# 역촌으로 들어간다(공식 시간표도 이 출발을 응암 상행에 둔다). 하행은 늘 "역촌방면"으로 오지만
# 그 열차는 순환을 돌아 구산에서 와서 새절로 나간다(공식 시간표 응암 하행도 그렇다).
# 이웃 역 모으기(scripts/fetch_directions.py)와 도착 묶음의 방면이 함께 쓴다.
NEXT_STATION_FIXES: dict[tuple[str, str, str], str] = {
    ("응암", "6호선", "상행"): "역촌",
    ("응암", "6호선", "하행"): "새절",
}


class StationIndex:
    def __init__(
        self,
        stations: list[Station],
        aliases: dict[str, str],
        codes: dict[tuple[str, str], str] | None = None,
        fr_codes: dict[tuple[str, str], str] | None = None,
        directions: dict[tuple[str, str, str], str] | None = None,
    ):
        self._by_id = {s.id: s for s in stations}
        self._codes = codes or {}
        self._fr_codes = fr_codes or {}
        self._directions = directions or {}
        # (역 id, 호선, 방향) → 다음 역 id. 둘 이상이면 표에서 앞선 것.
        self._next: dict[tuple[str, str, str], str] = {}
        # (역 id, 호선, 방향) → 그 방향으로 이 역에 닿는 역들
        self._before: dict[tuple[str, str, str], set[str]] = defaultdict(set)
        for (station_id, line, next_id), direction in self._directions.items():
            self._next.setdefault((station_id, line, direction), next_id)
            self._before[(next_id, line, direction)].add(station_id)
        self._aliases = aliases
        # 정규화한 화면 이름 → 그 이름을 쓰는 역들(나뉜 역 포함, id순)
        self._by_name: dict[str, list[Station]] = defaultdict(list)
        # 역 id → 검색 키(정규화 이름과 별칭들)
        self._search_keys: dict[str, list[str]] = defaultdict(list)
        api_name_counts: dict[str, int] = defaultdict(int)
        for station in sorted(stations, key=lambda s: s.id):
            base = normalize_station_name(station.name).id
            self._by_name[base].append(station)
            self._search_keys[station.id].append(base)
            api_name_counts[station.api_name] += 1
        for alias, station_id in aliases.items():
            self._search_keys[station_id].append(alias)
        self._shared_api_names = {name for name, n in api_name_counts.items() if n > 1}
        # 실시간 조회 이름 → 역(여러 역이 같이 쓰는 이름은 뺀다)
        self._by_api_name = {
            s.api_name: s for s in stations if s.api_name not in self._shared_api_names
        }

    @classmethod
    def load(cls, db_path: str | Path) -> "StationIndex":
        con = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)
        try:
            lines: dict[str, set[str]] = defaultdict(set)
            for station_id, line_name in con.execute(
                "SELECT station_id, line_name FROM station_lines"
            ):
                lines[station_id].add(line_name)
            stations = [
                Station(
                    id=id_,
                    name=name,
                    lines=tuple(sorted(lines[id_], key=_line_order)),
                    lat=lat,
                    lng=lng,
                    chosung=chosung,
                    api_name=api_name,
                )
                for id_, name, lat, lng, chosung, api_name in con.execute(
                    "SELECT id, display_name, lat, lng, chosung, api_name FROM stations"
                )
            ]
            aliases = dict(con.execute("SELECT alias, station_id FROM aliases"))
            codes: dict[tuple[str, str], str] = {}
            fr_codes: dict[tuple[str, str], str] = {}
            for station_id, line, code, fr in con.execute(
                "SELECT station_id, line_name, station_cd, fr_code FROM station_codes"
            ):
                codes[(station_id, line)] = code
                if fr:
                    fr_codes[(station_id, line)] = fr
            directions = {
                (station_id, line, next_id): direction
                for station_id, line, next_id, direction in con.execute(
                    "SELECT station_id, line_name, next_id, direction FROM station_directions"
                )
            }
        finally:
            con.close()
        return cls(stations, aliases, codes, fr_codes, directions)

    def get(self, station_id: str) -> Station | None:
        return self._by_id.get(station_id)

    def all(self) -> list[Station]:
        return list(self._by_id.values())

    def station_code(self, station_id: str, line: str) -> str | None:
        """서울시 시간표 API의 역 코드(STATION_CD). 없으면 None."""
        return self._codes.get((station_id, line))

    def neighbor(self, station_id: str, line: str, direction: str) -> str | None:
        """이 역에서 `direction` 방향으로 가면 닿는 바로 다음 역 id. 모르면 None.

        역 시트의 이전역·다음역 표시에 쓴다(수동 검토 2026-11-22).
        이전 역은 반대 방향의 다음 역이다.
        """
        return self._next.get((station_id, line, direction))

    def previous(self, station_id: str, line: str, direction: str) -> str | None:
        """`direction` 방향 열차가 이 역 바로 앞에 서는 역 id. 모르면 None.

        같은 방향으로 이 역에 닿는 역이 하나면 그 역이다(반대 방향이 없는 6호선 응암 순환).
        없거나 둘 이상(지선이 갈리는 역)이면 반대 방향의 다음 역을 쓴다.
        """
        back = self._before.get((station_id, line, direction), ())
        if len(back) == 1:
            return next(iter(back))
        opposite = _OPPOSITE.get(direction)
        return self.neighbor(station_id, line, opposite) if opposite else None

    def direction(self, station_id: str, line: str, next_id: str) -> str | None:
        """이 역에서 `next_id` 역 쪽으로 가는 열차의 방향(상행·하행·내선·외선). 모르면 None.

        실시간 조회 표를 먼저 보고, 없으면 역 번호 순서 규칙을 쓴다(이웃 역일 때만).
        """
        found = self._directions.get((station_id, line, next_id))
        if found or line in _NO_RULE or not self.realtime_supported(line):
            return found
        here = _FR_CODE.match(self._fr_codes.get((station_id, line), ""))
        there = _FR_CODE.match(self._fr_codes.get((next_id, line), ""))
        if not (here and there) or here.group(1) != there.group(1):
            return None
        diff = int(there.group(2)) - int(here.group(2))
        if line in _INCREASING and abs(diff) > _WRAP_GAP:
            diff = -diff
        if diff == 0 or abs(diff) > 2:  # 이웃 역(번호 하나 건너뜀까지)만 믿는다
            return None
        up, down = _INCREASING.get(line, ("하행", "상행"))
        if line in _INCREASING_UP:
            up, down = "상행", "하행"
        return up if diff > 0 else down

    @staticmethod
    def realtime_supported(line: str) -> bool:
        return line not in NON_SEOUL_LINES

    def _serves(self, station: Station, line: str) -> bool:
        """`line` 열차가 이 역에 서는지. 호선 목록에 넣지 않은 곳(`EXTRA_STOPS`)도 선다고 본다."""
        return line in station.lines or (station.id, line) in EXTRA_STOPS

    def resolve(self, raw_name: str, line: str | None = None) -> Station | None:
        """다른 출처(경로 응답, 실시간 응답)의 역 이름을 역으로 바꾼다. 못 찾으면 None.

        `line`을 주면 그 호선의 역만 답한다. 이름만 같은 다른 호선의 역은 답이 아니다:
        "총신대입구(이수)"는 4호선에서는 총신대입구, 7호선에서는 이수다.
        """
        normalized = normalize_station_name(raw_name)
        for key in (normalized.id, *normalized.aliases):
            candidates = list(self._by_name.get(key, ()))
            if not candidates and key in self._aliases:
                candidates = [self._by_id[self._aliases[key]]]
            for station in candidates:
                if line is None or self._serves(station, line):
                    return station
        return None

    def resolve_towards(self, raw_name: str, line: str | None = None) -> Station | None:
        """실시간 방면 이름을 역으로 바꾼다. 화면 이름으로 못 찾으면 실시간 조회 이름으로 찾는다.

        응암은 실시간에서 "응암순환(상선)"으로만 불린다(새절 상행·구산 하행의 방면, 2026-12-18).
        행선에는 쓰지 않는다: 순환으로 들어가는 상행 열차의 행선도 이 이름인데, 응암에서 끝나지
        않고 번호를 바꿔 역촌으로 간다.
        """
        found = self.resolve(raw_name, line)
        if found is not None:
            return found
        station = self._by_api_name.get(raw_name)
        if station is not None and (line is None or self._serves(station, line)):
            return station
        return None

    def same_station(self, a: str, b: str, line: str | None = None) -> bool:
        """두 이름이 같은 역인지. 한 이름을 두 역이 쓰면(총신대입구(이수)) 호선을 줘야 안다."""
        first, second = self.resolve(a, line), self.resolve(b, line)
        if first is not None and second is not None:
            return first.id == second.id
        return normalize_station_name(a).id == normalize_station_name(b).id

    def search(self, q: str, limit: int) -> list[Station]:
        if is_chosung_query(q):
            query = "".join(q.split())
            keys_of = lambda s: [s.chosung]  # noqa: E731
        else:
            query = normalize_station_name(q).id
            keys_of = lambda s: self._search_keys[s.id]  # noqa: E731
        ranked: list[tuple[int, int, str, Station]] = []
        for station in self._by_id.values():
            ranks = [r for key in keys_of(station) if (r := _rank(key, query)) is not None]
            if ranks:
                ranked.append((min(ranks), -len(station.lines), station.name, station))
        ranked.sort(key=lambda item: item[:3])
        return [item[3] for item in ranked[:limit]]

    def nearest(self, lat: float, lng: float, max_m: float = 2000) -> tuple[Station, int] | None:
        best: tuple[Station, float] | None = None
        for station in self._by_id.values():
            distance = haversine_m(lat, lng, station.lat, station.lng)
            if distance <= max_m and (best is None or distance < best[1]):
                best = (station, distance)
        return (best[0], round(best[1])) if best else None

    def realtime_queries(self, station: Station) -> list[tuple[str, frozenset[str] | None]]:
        """실시간 조회 이름과 그 응답에서 받을 호선(None이면 모두).

        같은 역도 노선마다 조회 이름이 다르다(2026-11-22 실제 응답): 서울역 GTX-A는 "서울역",
        신촌 경의중앙선은 "신촌(경의중앙선)"으로만 온다.
        """
        special = {
            line: name
            for (sid, line), name in LINE_API_NAMES.items()
            if sid == station.id and line in station.lines
        }
        if not special:
            return [(station.api_name, None)]
        rest = frozenset(x for x in station.lines if x not in special)
        return [(station.api_name, rest)] + [(n, frozenset({x})) for x, n in special.items()]

    def shares_api_name(self, station: Station) -> bool:
        """같은 조회 이름을 쓰는 역이 또 있는지(양평). 실시간 응답에서 호선으로 걸러야 한다."""
        return station.api_name in self._shared_api_names
