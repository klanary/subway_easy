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
