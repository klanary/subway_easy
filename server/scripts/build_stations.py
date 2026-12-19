"""서울시 역사마스터 원본으로 역 기준 데이터(stations.sqlite)를 만든다 (스펙 6.5).

사용법 (server/에서):
    python -m scripts.build_stations data/raw/station_master.json data/stations.sqlite \\
        data/raw/station_info.json data/raw/realtime_directions.json

- 입력은 내려받은 CSV나 OpenAPI(subwayStationMaster)의 JSON이다. 열 이름은 둘 다 읽는다.
- 세 번째는 서울시 역 정보(역 코드, 역사마스터에 없는 호선), 네 번째는 scripts.fetch_directions가
  모은 이웃 역이다. 빼면 그 표가 비고, 역 정보를 빼면 창동 1호선 같은 호선도 빠진다.
- 같은 입력이면 같은 결과를 낸다. 생성된 파일도 저장소에 커밋한다.
"""

import csv
import json
import sqlite3
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from app.services.geo import haversine_m
from app.services.normalize import normalize_line, normalize_station_name, to_chosung
from app.services.station_index import StationIndex

# 칸마다 받아들이는 열 이름. 앞은 내려받은 파일, 뒤는 OpenAPI다
# (2026-11-11 확인, api-verification.md §2).
COLUMNS: dict[str, tuple[str, ...]] = {
    "master_id": ("역사_ID", "BLDN_ID"),
    "name": ("역사명", "BLDN_NM"),
    "line": ("호선", "ROUTE"),
    "lat": ("위도", "LAT"),
    "lng": ("경도", "LOT"),
}

# 역 id → 서울시 실시간 API에 넣을 조회 이름.
# 2026-11-12 낮에 전 역(655개)을 실제로 조회해 확인했다(api-verification.md §2).
# 괄호까지 붙인 원래 이름이어야 조회되는 역이 많고, 스펙 6.5의 공식 목록과 다른 곳도 있다
# (대모산입구는 그냥 이름으로 조회된다). 세종대왕릉·화전·원곡·4.19민주묘지는 실시간 API가 예전
# 이름으로만 답한다(2026-12-18 실제 응답, 화면 이름은 INFO-200).
API_NAME_EXCEPTIONS: dict[str, str] = {
    "4.19민주묘지": "4.19 민주묘지",
    "공릉": "공릉(서울산업대입구)",
    "광나루": "광나루(장신대)",
    "군자": "군자(능동)",
    "굽은다리": "굽은다리(강동구민회관앞)",
    "남한산성입구": "남한산성입구(성남법원,검찰청)",
    "대흥": "대흥(서강대앞)",
    "몽촌토성": "몽촌토성(평화의문)",
    "상도": "상도(중앙대앞)",
    "상월곡": "상월곡(한국과학기술연구원)",
    "새절": "새절(신사)",
    "세종대왕릉": "세종왕릉",
    "숭실대입구": "숭실대입구(살피재)",
    "신정": "신정(은행정)",
    "쌍용": "쌍용(나사렛대)",
    "아차산": "아차산(어린이대공원후문)",
    "안암": "안암(고대병원앞)",
    "어린이대공원": "어린이대공원(세종대)",
    "오목교": "오목교(목동운동장앞)",
    "원곡": "시우",
    "월곡": "월곡(동덕여대)",
    "월드컵경기장": "월드컵경기장(성산)",
    "응암": "응암순환(상선)",
    "이수": "총신대입구(이수)",
    "증산": "증산(명지대앞)",
    "천호": "천호(풍납토성)",
    "총신대입구": "총신대입구(이수)",
    "화랑대": "화랑대(서울여대입구)",
    "화전": "한국항공대",
}

# (정규화 이름, 호선) → 따로 나눌 역 id. 이름은 같지만 1km 넘게 떨어진 역이다.
SEPARATE_STATIONS: dict[tuple[str, str], str] = {("양평", "경의중앙선"): "양평(경의중앙선)"}

# (원본 역명, 원본 호선) → (고친 역명, 고친 호선). 원본이 실제와 다른 행만 적는다.
# - 경원선의 용산~청량리 구간 역에는 1호선이 아니라 경의중앙선이 선다.
# - GTX-A의 "운정"은 경의중앙선 운정과 3.6km 떨어진 다른 역(운정중앙)이다.
ROW_FIXES: dict[tuple[str, str], tuple[str, str]] = {
    **{
        (name, "경원선"): (name, "경의중앙선")
        for name in (
            "이촌(국립중앙박물관)",
            "서빙고",
            "한남",
            "옥수",
            "응봉",
            "왕십리(성동구청)",
            "청량리(서울시립대입구)",
        )
    },
    ("운정", "수도권 광역급행철도"): ("운정중앙", "수도권 광역급행철도"),
}

# 다른 출처가 쓰는 이름 → 역 id. 괄호 이름에서 저절로 나오지 않는 별칭만 적는다.
# 2026-11-15 열차 위치 API 수집에서 잇지 못한 이름들이다
# (docs/ml/2026-11-15-first-run-observations.md §4).
# - 한국항공대(옛 화전), 시우(옛 원곡)는 역 이름이 바뀌었는데 역사마스터는 옛 이름을 쓴다.
# - 성수종착은 2호선 성수지선 열차가 성수에 설 때의 표기다.
EXTRA_ALIASES: dict[str, str] = {
    "성수종착": "성수",
    "세종왕릉": "세종대왕릉",
    "한국항공대": "화전",
    "시우": "원곡",
    "4.19 민주묘지": "4.19민주묘지",
    "평택지제": "지제",  # 서울시 역 정보(시간표 역 코드)의 이름
    "당고개": "불암산",  # 2024년 역 이름 변경(서울시 관리자 안내). 옛 이름으로도 찾는다
}

MAX_SAME_STATION_M = 1_000


class BuildError(Exception):
    pass


@dataclass(frozen=True)
class MasterRow:
    master_id: str
    name: str
    line: str  # 정규화된 호선
    lat: float
    lng: float


@dataclass(frozen=True)
class StationRow:
    id: str
    display_name: str
    lat: float
    lng: float
    chosung: str
    api_name: str


@dataclass(frozen=True)
class StationLineRow:
    station_id: str
    line_name: str
    master_id: str


@dataclass
class BuildResult:
    stations: list[StationRow]
    lines: list[StationLineRow]
    aliases: list[tuple[str, str]]


def _to_rows(records: list[dict]) -> tuple[list[MasterRow], int]:
    """열 이름을 맞춰 행으로 바꾼다. 좌표가 빈 행은 건너뛰고 그 수를 함께 돌려준다."""
    if not records:
        return [], 0
    header = list(records[0].keys())
    names: dict[str, str] = {}
    for field, candidates in COLUMNS.items():
        found = next((c for c in candidates if c in records[0]), None)
        if found is None:
            raise BuildError(f"{field} 열을 찾지 못했어요. 원본의 열: {header}")
        names[field] = found

    rows: list[MasterRow] = []
    skipped = 0
    for record in records:
        lat, lng = str(record[names["lat"]]).strip(), str(record[names["lng"]]).strip()
        if not lat or not lng:
            skipped += 1
            continue
        name = " ".join(str(record[names["name"]]).split())
        raw_line = " ".join(str(record[names["line"]]).split())
        name, raw_line = ROW_FIXES.get((name, raw_line), (name, raw_line))
        rows.append(
            MasterRow(
                master_id=str(record[names["master_id"]]).strip(),
                name=name,
                line=normalize_line(raw_line),
                lat=float(lat),
                lng=float(lng),
            )
        )
    return rows, skipped


def read_master_csv(path: Path) -> tuple[list[MasterRow], int]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = path.read_text(encoding="cp949")
    return _to_rows(list(csv.DictReader(text.splitlines())))


def read_master_json(path: Path) -> tuple[list[MasterRow], int]:
    """OpenAPI 응답 그대로({"subwayStationMaster": {"row": [...]}})이거나 행 목록만 있는 JSON."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("subwayStationMaster", data).get("row", [])
    return _to_rows(data)


def read_master(path: Path) -> tuple[list[MasterRow], int]:
    return read_master_json(path) if path.suffix.lower() == ".json" else read_master_csv(path)


def build(
    rows: list[MasterRow],
    separate: dict[tuple[str, str], str] = SEPARATE_STATIONS,
    api_names: dict[str, str] = API_NAME_EXCEPTIONS,
    extra_aliases: dict[str, str] = EXTRA_ALIASES,
) -> BuildResult:
    groups: dict[str, list[MasterRow]] = defaultdict(list)
    base_names: dict[str, str] = {}
    candidate_aliases: list[tuple[str, str]] = []
    for row in rows:
        normalized = normalize_station_name(row.name)
        station_id = separate.get((normalized.id, row.line), normalized.id)
        groups[station_id].append(row)
        base_names.setdefault(station_id, normalized.id)
        candidate_aliases.extend((alias, station_id) for alias in normalized.aliases)

    stations: list[StationRow] = []
    lines: set[StationLineRow] = set()
    for station_id, members in groups.items():
        for i, a in enumerate(members):
            for b in members[i + 1 :]:
                if haversine_m(a.lat, a.lng, b.lat, b.lng) > MAX_SAME_STATION_M:
                    raise BuildError(
                        f"'{station_id}'의 {a.line}과 {b.line}이 1km 넘게 떨어져 있어요. "
                        "SEPARATE_STATIONS에 더해 다른 역으로 나누세요."
                    )
        base = base_names[station_id]
        stations.append(
            StationRow(
                id=station_id,
                display_name=members[0].name,
                lat=round(sum(m.lat for m in members) / len(members), 6),
                lng=round(sum(m.lng for m in members) / len(members), 6),
                chosung=to_chosung(base),
                api_name=api_names.get(station_id, base),
            )
        )
        lines.update(StationLineRow(station_id, m.line, m.master_id) for m in members)

    # 별칭이 어떤 역의 id와 같으면 만들지 않는다(id가 우선). 같은 별칭은 먼저 나온 것이 이긴다.
    aliases: dict[str, str] = {}
    for alias, station_id in candidate_aliases:
        if alias not in groups:
            aliases.setdefault(alias, station_id)
    # 손으로 적은 별칭은 가리키는 역이 있을 때만 넣는다(표본 데이터에는 그 역이 없을 수 있다).
    for alias, station_id in extra_aliases.items():
        if alias not in groups and station_id in groups:
            aliases.setdefault(alias, station_id)

    return BuildResult(
        stations=sorted(stations, key=lambda s: s.id),
        lines=sorted(lines, key=lambda r: (r.station_id, r.line_name, r.master_id)),
        aliases=sorted(aliases.items()),
    )


SCHEMA = """
CREATE TABLE stations (id TEXT PRIMARY KEY, display_name TEXT NOT NULL, lat REAL NOT NULL,
                       lng REAL NOT NULL, chosung TEXT NOT NULL, api_name TEXT NOT NULL);
CREATE TABLE station_lines (station_id TEXT NOT NULL, line_name TEXT NOT NULL,
                            master_id TEXT NOT NULL,
                            PRIMARY KEY (station_id, line_name, master_id));
CREATE TABLE aliases (alias TEXT PRIMARY KEY, station_id TEXT NOT NULL);
CREATE TABLE station_codes (station_id TEXT NOT NULL, line_name TEXT NOT NULL,
                            station_cd TEXT NOT NULL, fr_code TEXT,
                            PRIMARY KEY (station_id, line_name));
CREATE TABLE station_directions (station_id TEXT NOT NULL, line_name TEXT NOT NULL,
                                 direction TEXT NOT NULL, next_id TEXT NOT NULL,
                                 PRIMARY KEY (station_id, line_name, next_id));
"""


# 역 정보와 역사마스터의 이름이 다른 역(새 이름 → 역사마스터 이름, 2026-11-12 실제 데이터 비교)
INFO_NAME_EXCEPTIONS: dict[str, str] = {
    "자양": "뚝섬유원지",
    "용인중앙시장": "김량장",
    "4·19민주묘지": "4.19민주묘지",
}


@dataclass(frozen=True)
class StationCodeRow:
    station_id: str
    line_name: str
    station_cd: str
    fr_code: str | None


def link_station_codes(
    info: list[dict], index: StationIndex
) -> tuple[list[StationCodeRow], list[str]]:
    """서울시 지하철역 정보 행을 우리 역 id·호선에 잇는다.

    호선이 맞는 역을 먼저 고른다. 역사마스터는 운영 호선이 아니라 선로를 적어서(4호선 선로를
    달리는 수인분당선 등) 우리 역에 그 호선이 없을 수 있다. 그때는 이름이 같은 역에 잇는다.
    돌려주는 두 번째 값은 잇지 못한 "이름(호선)" 목록이다.
    """
    rows: dict[tuple[str, str], StationCodeRow] = {}
    unmatched: list[str] = []
    for item in info:
        line = normalize_line(item["LINE_NUM"])
        name = INFO_NAME_EXCEPTIONS.get(item["STATION_NM"], item["STATION_NM"])
        station = index.resolve(name, line) or index.resolve(name)
        if station is None:
            unmatched.append(f"{item['STATION_NM']}({line})")
            continue
        rows.setdefault(
            (station.id, line),
            StationCodeRow(station.id, line, item["STATION_CD"], item.get("FR_CODE")),
        )
    return sorted(rows.values(), key=lambda r: (r.station_id, r.line_name)), unmatched


def write_station_directions(rows: list[dict], out: Path) -> int:
    """scripts.fetch_directions의 결과. 같은 (역, 호선, 다음 역)이 두 방향이면 둘 다 뺀다."""
    seen: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for r in rows:
        seen[(r["stationId"], r["line"], r["nextId"])].add(r["direction"])
    clean = [(*k, next(iter(v))) for k, v in sorted(seen.items()) if len(v) == 1]
    con = sqlite3.connect(out)
    try:
        con.execute("DELETE FROM station_directions")
        con.executemany(
            "INSERT INTO station_directions (station_id, line_name, next_id, direction) "
            "VALUES (?, ?, ?, ?)",
            clean,
        )
        con.commit()
    finally:
        con.close()
    return len(clean)


def write_station_codes(rows: list[StationCodeRow], out: Path) -> None:
    con = sqlite3.connect(out)
    try:
        con.execute("DELETE FROM station_codes")
        con.executemany(
            "INSERT INTO station_codes VALUES (?, ?, ?, ?)",
            [(r.station_id, r.line_name, r.station_cd, r.fr_code) for r in rows],
        )
        con.commit()
    finally:
        con.close()


def add_lines_from_codes(out: Path) -> int:
    """역 정보(station_codes)에만 있는 (역, 호선)을 역의 호선에도 넣고 그 수를 돌려준다.

    역사마스터는 운영 호선이 아니라 선로를 적어 창동 1호선, 왕십리 수인분당선 등이 빠져 있다.
    이렇게 더한 줄은 역사 ID가 없으므로 master_id를 비워 둔다. 역 정보의 역 코드를 대신 넣지
    않는다: 회기 1호선의 코드 1015는 회기 경의중앙선의 역사 ID와 같아서 잘못 읽힐 수 있다.
    """
    con = sqlite3.connect(out)
    try:
        added = con.execute(
            """
            INSERT INTO station_lines (station_id, line_name, master_id)
            SELECT station_id, line_name, '' FROM station_codes
            WHERE (station_id, line_name) NOT IN (SELECT station_id, line_name FROM station_lines)
            ORDER BY station_id, line_name
            """
        ).rowcount
        con.commit()
    finally:
        con.close()
    return added


def write_sqlite(result: BuildResult, out: Path) -> None:
    out.unlink(missing_ok=True)
    con = sqlite3.connect(out)
    try:
        con.executescript(SCHEMA)
        con.executemany(
            "INSERT INTO stations VALUES (?, ?, ?, ?, ?, ?)",
            [(s.id, s.display_name, s.lat, s.lng, s.chosung, s.api_name) for s in result.stations],
        )
        con.executemany(
            "INSERT INTO station_lines VALUES (?, ?, ?)",
            [(r.station_id, r.line_name, r.master_id) for r in result.lines],
        )
        con.executemany("INSERT INTO aliases VALUES (?, ?)", result.aliases)
        con.commit()
    finally:
        con.close()


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) not in (2, 3, 4):
        print(
            "사용법: python -m scripts.build_stations <원본 CSV 또는 JSON> <stations.sqlite>"
            " [역 정보 JSON] [방향 JSON]"
        )
        return 2
    rows, skipped = read_master(Path(args[0]))
    try:
        result = build(rows)
    except BuildError as e:
        print(f"실패: {e}")
        return 1
    write_sqlite(result, Path(args[1]))
    print(
        f"역 {len(result.stations)}개, 호선 연결 {len(result.lines)}개, "
        f"별칭 {len(result.aliases)}개, 좌표가 없어 건너뛴 행 {skipped}개"
    )
    if len(args) >= 3:
        info = json.loads(Path(args[2]).read_text(encoding="utf-8"))
        codes, unmatched = link_station_codes(info, StationIndex.load(args[1]))
        write_station_codes(codes, Path(args[1]))
        print(f"역 코드 {len(codes)}개, 잇지 못한 행 {len(unmatched)}개: {', '.join(unmatched)}")
        print(f"역사마스터에 없어 역 정보로 더한 호선 {add_lines_from_codes(Path(args[1]))}개")
    if len(args) == 4:
        rows = json.loads(Path(args[3]).read_text(encoding="utf-8"))
        print(f"방향 {write_station_directions(rows, Path(args[1]))}개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
