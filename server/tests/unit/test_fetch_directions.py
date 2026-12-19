"""scripts.fetch_directions: 실시간 행에서 (역, 호선, 방향, 다음 역)을 모으기."""

from app.services.station_index import StationIndex
from scripts.fetch_directions import collect

INDEX = StationIndex.load("data/stations.sqlite")


def row(subway_id, updn, line_nm, statn_id=None):
    return {"subwayId": subway_id, "updnLine": updn, "trainLineNm": line_nm, "statnId": statn_id}


def test_collect_uses_corrected_directions():
    # 용답(성수지선)은 도착 API가 방향을 반대로 준다. 신림선은 subwayId 1094로 온다.
    rows = {
        "용답": [row("1002", "외선", "성수행 - 성수방면", "1002002111")],
        "신림": [row("1094", "상행", "샛강행 - 당곡방면")],
    }
    assert collect(INDEX, rows) == [
        {"stationId": "신림", "line": "신림선", "direction": "상행", "nextId": "당곡"},
        {"stationId": "용답", "line": "2호선", "direction": "내선", "nextId": "성수"},
    ]


def test_collect_can_be_limited_to_lines():
    # 신림선만 모으려고 신림을 물으면 2호선 행도 같이 온다. 고른 호선만 남긴다.
    rows = {
        "신림": [
            row("1002", "외선", "성수행 - 봉천방면", "1002000230"),
            row("1094", "상행", "샛강행 - 당곡방면", "1094000408"),
        ]
    }
    assert collect(INDEX, rows, lines=frozenset({"신림선"})) == [
        {"stationId": "신림", "line": "신림선", "direction": "상행", "nextId": "당곡"},
    ]


def test_collect_fills_the_side_whose_heading_is_the_station_itself():
    # 인천공항1터미널·종합운동장은 예전 종착역이라, 연장된 쪽으로 가는 열차의 방면이 그 역
    # 자신으로 온다(2026-12-18 실제 응답). 반대 방향으로 이 역에 닿는 이웃 역이 다음 역이다.
    # 한 역만 다시 물을 때는 그 이웃의 기록이 이전 결과(known)에 있다.
    rows = {
        "인천공항1터미널": [
            row("1065", "상행", "인천공항2터미널행 - 인천공항1터미널방면", "1065006510")
        ],
        "종합운동장": [row("1009", "상행", "중앙보훈병원행 - 종합운동장방면 (급행)", "1009000930")],
    }
    known = [
        {"stationId": "삼전", "line": "9호선", "direction": "하행", "nextId": "종합운동장"},
        {
            "stationId": "인천공항2터미널",
            "line": "공항철도",
            "direction": "상행",
            "nextId": "인천공항1터미널",
        },
    ]
    assert collect(INDEX, rows, known=known) == [
        {
            "stationId": "인천공항1터미널",
            "line": "공항철도",
            "direction": "하행",
            "nextId": "인천공항2터미널",
        },
        {"stationId": "종합운동장", "line": "9호선", "direction": "상행", "nextId": "삼전"},
    ]


def test_collect_uses_neighbors_found_in_the_same_run():
    # 전 역을 처음 모을 때는 이전 결과가 없다. 같은 실행에서 모은 이웃의 기록을 쓴다.
    rows = {
        "인천공항1터미널": [
            row("1065", "상행", "인천공항2터미널행 - 인천공항1터미널방면", "1065006510")
        ],
        "인천공항2터미널": [row("1065", "하행", "서울행 - 인천공항1터미널방면", "1065006511")],
    }
    assert collect(INDEX, rows) == [
        {
            "stationId": "인천공항1터미널",
            "line": "공항철도",
            "direction": "하행",
            "nextId": "인천공항2터미널",
        },
        {
            "stationId": "인천공항2터미널",
            "line": "공항철도",
            "direction": "상행",
            "nextId": "인천공항1터미널",
        },
    ]


def test_collect_does_not_guess_past_a_terminus_or_between_two_neighbors():
    # 이 역에서 끝나는 열차는 다음 역이 없다. 방향 이름이 엇갈린 기록이 끝 역 너머를 가리켜도
    # 붙이지 않는다. 반대 방향으로 이 역에 닿는 역이 둘이면 어느 쪽인지 고르지 않는다.
    rows = {
        "인천공항2터미널": [
            row("1065", "상행", "인천공항2터미널행 - 인천공항2터미널방면", "1065006511")
        ],
        "종합운동장": [row("1009", "상행", "중앙보훈병원행 - 종합운동장방면", "1009000930")],
    }
    known = [
        {
            "stationId": "인천공항1터미널",
            "line": "공항철도",
            "direction": "상행",
            "nextId": "인천공항2터미널",
        },
        {"stationId": "삼전", "line": "9호선", "direction": "하행", "nextId": "종합운동장"},
        {"stationId": "봉은사", "line": "9호선", "direction": "하행", "nextId": "종합운동장"},
    ]
    assert collect(INDEX, rows, known=known) == []


def test_collect_fills_the_way_out_of_a_terminus():
    # 끝 역에는 들어오는 열차만 오고 되돌아 나가는 열차는 오지 않는다(2호선 까치산, 2026-12-19
    # 실제 응답). 그 열차가 떠나온 이웃 역이 나가는 방향의 다음 역이다. 이미 알면 더하지 않는다.
    rows = {"까치산": [row("1002", "내선", "까치산행 - 까치산방면")]}
    known = [{"stationId": "신정네거리", "line": "2호선", "direction": "내선", "nextId": "까치산"}]
    way_out = {"stationId": "까치산", "line": "2호선", "direction": "외선", "nextId": "신정네거리"}
    assert collect(INDEX, rows, known=known) == [way_out]
    assert collect(INDEX, rows, known=[*known, way_out]) == []


def test_collect_uses_line_specific_query_names():
    # 서울역 GTX-A는 "서울역", 신촌 경의중앙선은 "신촌(경의중앙선)"으로 물어야 온다
    # (2026-11-22 실제 응답). 기본 이름의 응답은 나머지 호선에 쓴다.
    rows = {
        "서울역": [row("1032", "상행", "운정중앙행 - 연신내방면")],
        "신촌(경의중앙선)": [row("1063", "상행", "문산행 - 가좌방면")],
        "신촌": [row("1002", "내선", "성수행 - 이대방면")],
    }
    assert collect(INDEX, rows) == [
        {"stationId": "서울", "line": "GTX-A", "direction": "상행", "nextId": "연신내"},
        {"stationId": "신촌", "line": "2호선", "direction": "내선", "nextId": "이대"},
        {"stationId": "신촌", "line": "경의중앙선", "direction": "상행", "nextId": "가좌"},
    ]


def test_collect_skips_rows_of_another_station():
    # 도착 API는 조회한 역이 아닌 역의 행을 섞어 줄 때가 있다. 그 행의 방면은 이 역의 다음
    # 역이 아니다.
    rows = {"신림": [{**row("1002", "외선", "성수행 - 서울대입구방면"), "statnNm": "봉천"}]}
    assert collect(INDEX, rows) == []


def test_collect_picks_the_station_on_the_same_line():
    # 실시간 API는 4호선 총신대입구와 7호선 이수를 모두 "총신대입구(이수)"로 부른다. 7호선
    # 내방·남성의 방면은 이수다(2026-12-18 실제 응답, 다음 역 번호 1007000736).
    rows = {
        "내방": [row("1007", "하행", "석남행 - 총신대입구(이수)방면")],
        "남성": [row("1007", "상행", "장암행 - 총신대입구(이수)방면")],
        "동작": [row("1004", "하행", "오이도행 - 총신대입구(이수)방면")],
    }
    assert collect(INDEX, rows) == [
        {"stationId": "남성", "line": "7호선", "direction": "상행", "nextId": "이수"},
        {"stationId": "내방", "line": "7호선", "direction": "하행", "nextId": "이수"},
        {"stationId": "동작", "line": "4호선", "direction": "하행", "nextId": "총신대입구"},
    ]


def test_collect_keeps_a_neighbor_whose_line_is_missing_from_the_station_master():
    # 역사마스터는 선로를 적어 창동에 1호선이 없다. 호선이 안 맞는다고 버리면 맞는 줄이 사라진다.
    rows = {"녹천": [row("1001", "상행", "의정부행 - 창동방면")]}
    assert collect(INDEX, rows) == [
        {"stationId": "녹천", "line": "1호선", "direction": "상행", "nextId": "창동"},
    ]


def test_collect_reads_eungam_by_its_realtime_name():
    # 실시간 API는 응암을 "응암순환(상선)"으로 부른다. 새절 상행·구산 하행의 방면이 이 이름이다
    # (2026-12-18 실제 응답, 다음 역 번호도 응암).
    rows = {
        "새절(신사)": [row("1006", "상행", "응암순환(상선)행 - 응암순환(상선)방면")],
        "구산": [row("1006", "하행", "봉화산행 - 응암순환(상선)방면")],
    }
    assert collect(INDEX, rows) == [
        {"stationId": "구산", "line": "6호선", "direction": "하행", "nextId": "응암"},
        {"stationId": "새절", "line": "6호선", "direction": "상행", "nextId": "응암"},
    ]


def test_collect_follows_the_trains_at_eungam():
    # 응암의 하행은 늘 "역촌방면"으로 오지만 그 열차는 순환을 돌아 구산에서 와서 새절로 나간다.
    # 상행(응암순환(상선)행)은 응암에서 번호를 바꿔 역촌으로 들어간다(2026-12-18 열차 번호로 확인).
    rows = {
        "응암순환(상선)": [
            row("1006", "하행", "신내행 - 역촌방면"),
            row("1006", "상행", "응암순환(상선)행 - 응암순환(상선)방면"),
        ]
    }
    assert collect(INDEX, rows) == [
        {"stationId": "응암", "line": "6호선", "direction": "상행", "nextId": "역촌"},
        {"stationId": "응암", "line": "6호선", "direction": "하행", "nextId": "새절"},
    ]
