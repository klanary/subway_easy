"""역·호선 이름 정규화와 초성 변환 (스펙 6.5). 역 데이터 빌드 스크립트와 서버가 함께 쓴다."""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache

# 출처마다 다른 호선 표기를 하나로 맞춘다. P1 §2·§3의 호선 표기 목록으로 보탠다.
LINE_ALIASES: dict[str, str] = {
    "공항철도1호선": "공항철도",
    "인천국제공항철도": "공항철도",
    "경의선": "경의중앙선",
    "중앙선": "경의중앙선",
    "경의·중앙선": "경의중앙선",
    "분당선": "수인분당선",
    "수인선": "수인분당선",
    "수인·분당선": "수인분당선",
    "우이신설경전철": "우이신설선",
    "신림경전철": "신림선",
    # 서울시 지하철역 정보(SearchInfoBySubwayNameService)의 표기(2026-11-12 실제 데이터)
    "인천선": "인천1호선",
    "용인경전철": "에버라인선",
    "의정부경전철": "의정부선",
    "김포도시철도": "김포골드라인",
    # 서울시 역사마스터는 운영 호선이 아니라 선로 이름을 쓴다(2026-11-11 실제 데이터).
    # 실시간 API와 경로 API가 쓰는 운영 호선으로 맞춘다.
    # 경원선의 일부 역은 빌드 스크립트(ROW_FIXES)가 따로 고친다.
    "경부선": "1호선",
    "경인선": "1호선",
    "장항선": "1호선",
    "경원선": "1호선",
    "일산선": "3호선",
    "과천선": "4호선",
    "안산선": "4호선",
    "진접선": "4호선",
    "별내선": "8호선",
    "9호선(연장)": "9호선",
    "7호선(인천)": "7호선",
    "신분당선(연장)": "신분당선",
    "신분당선(연장2)": "신분당선",
    "수도권광역급행철도": "GTX-A",
    "광역급행철도": "GTX-A",
}

# 서울시 실시간 도착 API의 subwayId → 정규화된 호선 이름. P1 §1 코드표로 확정한다.
SUBWAY_ID_TO_LINE: dict[str, str] = {
    **{f"100{n}": f"{n}호선" for n in range(1, 10)},
    "1061": "경의중앙선",
    "1063": "경의중앙선",
    "1065": "공항철도",
    "1067": "경춘선",
    "1075": "수인분당선",
    "1077": "신분당선",
    "1081": "경강선",
    "1092": "우이신설선",
    "1093": "서해선",
    "1094": "신림선",
    "1032": "GTX-A",
}

# 도착 API(realtimeStationArrival)는 공항철도 전체와 2호선 성수지선(용답·신답·용두·신설동,
# 역 번호가 10020021로 시작)의 방향을 시간표·위치 API와 반대로 준다(2026-12-17 전 구간 대조).
_AIRPORT_RAILROAD_ID = "1065"
_LINE2_ID = "1002"
_SEONGSU_BRANCH_PREFIX = "10020021"
_OPPOSITE = {"상행": "하행", "하행": "상행", "내선": "외선", "외선": "내선"}


def arrival_direction(item: Mapping[str, object]) -> str:
    """도착 정보 한 줄의 방향(상행·하행·내선·외선). 없으면 ""."""
    direction = str(item.get("updnLine") or "")
    subway_id = str(item.get("subwayId") or "")
    on_branch = any(
        str(item.get(key) or "").startswith(_SEONGSU_BRANCH_PREFIX)
        for key in ("statnId", "statnFid", "statnTid")
    )
    if subway_id == _AIRPORT_RAILROAD_ID or (subway_id == _LINE2_ID and on_branch):
        return _OPPOSITE.get(direction, direction)
    return direction


CHOSUNG = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"

_LINE_PREFIXES = ("수도권", "서울지하철", "서울")  # 긴 것부터 확인한다("서울지하철" > "서울")
_NUMBERED_LINE = re.compile(r"^0*(\d+)호선$")
_PAREN_NAME = re.compile(r"^(.*?)\((.+)\)$")
_HANGUL_FIRST, _HANGUL_LAST = ord("가"), ord("힣")
_SYLLABLES_PER_CHOSUNG = 21 * 28  # 중성 21개 × 종성 28개


@dataclass(frozen=True)
class NormalizedName:
    id: str
    aliases: tuple[str, ...]


def _collapse_spaces(text: str) -> str:
    """규칙 1: 앞뒤 공백을 지우고 연속된 공백을 하나로 줄인다."""
    return " ".join(text.split())


def _strip_station_suffix(name: str) -> str:
    """규칙 2: 끝의 "역"을 지운다. 지운 뒤 1자 이하만 남으면 지우지 않는다."""
    if name.endswith("역") and len(name) - 1 > 1:
        return name[:-1]
    return name


@lru_cache(maxsize=4096)  # 실시간 응답의 줄마다 같은 몇백 개 이름을 다시 묻는다
def normalize_station_name(raw: str) -> NormalizedName:
    """규칙 1 → 3 → 2 순서로 정규화한다. 괄호를 먼저 떼야 "OO역(XX)"의 끝 "역"을 지울 수 있다."""
    full = _collapse_spaces(raw)
    match = _PAREN_NAME.match(full)
    base = match.group(1).strip() if match else ""
    if not base:  # 괄호가 없거나 괄호 앞이 비어 있으면 나누지 않는다(빈 id 방지)
        return NormalizedName(_strip_station_suffix(full), ())
    inner = _collapse_spaces(match.group(2))
    return NormalizedName(_strip_station_suffix(base), (_strip_station_suffix(inner), full))


def normalize_line(raw: str) -> str:
    name = "".join(raw.split())
    if name in LINE_ALIASES:
        return LINE_ALIASES[name]
    for prefix in _LINE_PREFIXES:
        if name.startswith(prefix) and len(name) > len(prefix):
            name = name[len(prefix) :]
            break
    if name in LINE_ALIASES:  # "수도권 분당선"처럼 접두어 뒤에 별칭이 오는 표기
        return LINE_ALIASES[name]
    if name.startswith("인천"):
        return name
    match = _NUMBERED_LINE.match(name)
    if match:
        return f"{int(match.group(1))}호선"
    return name


def to_chosung(text: str) -> str:
    """한글 음절(가~힣)은 초성으로 바꾸고, 그 밖의 글자는 그대로 둔다."""
    out = []
    for ch in text:
        code = ord(ch)
        if _HANGUL_FIRST <= code <= _HANGUL_LAST:
            out.append(CHOSUNG[(code - _HANGUL_FIRST) // _SYLLABLES_PER_CHOSUNG])
        else:
            out.append(ch)
    return "".join(out)


def is_chosung_query(q: str) -> bool:
    """공백을 뺀 검색어가 비어 있지 않고 모두 한글 자음(초성)이면 초성 검색이다."""
    compact = "".join(q.split())
    return bool(compact) and all(ch in CHOSUNG for ch in compact)


@lru_cache(maxsize=8192)  # 한 번 답하는 동안 같은 번호를 수십 번 다시 묻는다
def bare_no(train_no: str | None) -> str:
    """견줄 때 쓰는 번호: 글자와 앞의 0을 뗀다("E9730" = "9730", "K142" = "0142").

    운행표 번호에만 글자가 붙는 노선이 있다(1·3·4·9호선). 한 노선 안에서 숫자가 겹치는 열차는
    없다(2026-12-22 운행표).
    """
    return "".join(c for c in train_no or "" if c.isdigit()).lstrip("0")
