"""서울시 실시간 도착 API의 알려진 함정(개발자 댓글 1년치 요약, 2026-11-22 실제 응답으로 확인).

- 같은 역도 노선마다 조회 이름이 다르다:
  서울역 GTX-A는 "서울역", 신촌 경의중앙선은 "신촌(경의중앙선)".
- 서울역·신촌 경의중앙선 응답에 그 역을 지나지 않는 본선 열차(팔당·지평행 등)가 섞여 온다.
- 조회한 역이 아닌 역의 행이 섞여 올 수 있다(인천 예술회관에서 김포공항·신창 열차).
- 이 역에서 끝나는 열차(서울역 공항철도 "서울행")는 탈 수 없다.
- 같은 열차가 두 행(도착·출발 등)으로 올 수 있다.
- 예전 종착역(인천공항1터미널·종합운동장)은 연장 구간 쪽 열차의 방면을 그 역 자신으로 준다
  (2026-12-18 실제 응답 "인천공항2터미널행 - 인천공항1터미널방면").
- 4호선 총신대입구와 7호선 이수를 한 이름 "총신대입구(이수)"로 부른다. 호선을 보아야 역을 안다.
"""

import json
import re
from datetime import datetime, timedelta
from urllib.parse import quote

import httpx
import pytest

from app.clients.endpoints import SEOUL_OPENAPI_BASE, SEOUL_REALTIME_BASE
from app.core.clock import KST
from app.services.trips import TripsData
from tests.helpers import FIXTURES_DIR, fixture_response

ARRIVALS = "/v1/stations/{}/arrivals"
NOW = datetime(2026, 11, 22, 11, 30, 0, tzinfo=KST)


@pytest.fixture(autouse=True)
def at_now(clock):
    clock.set(NOW.timestamp())


@pytest.fixture(autouse=True)
def no_timetable(respx_mock):
    respx_mock.get(url__startswith=SEOUL_OPENAPI_BASE).mock(
        return_value=fixture_response("seoul_timetable_nodata.json")
    )


def item(subway_id, updn, dest, statn, msg="3분 후", no="1234", ago=10):
    return {
        "subwayId": subway_id,
        "updnLine": updn,
        "trainLineNm": f"{dest}행 - 다음방면",
        "statnNm": statn,
        "btrainNo": no,
        "bstatnNm": dest,
        "recptnDt": (NOW - timedelta(seconds=ago)).strftime("%Y-%m-%d %H:%M:%S"),
        "arvlMsg2": msg,
        "arvlMsg3": "어딘가",
        "barvlDt": "0",
        "lstcarAt": "0",
        "btrainSttus": "일반",
    }


def answer(respx_mock, name, items):
    body = {
        "errorMessage": {"status": 200, "code": "INFO-000", "total": len(items)},
        "realtimeArrivalList": items,
    }
    return respx_mock.get(
        url__regex=re.escape(SEOUL_REALTIME_BASE) + ".*/" + re.escape(quote(name)) + "$"
    ).mock(return_value=httpx.Response(200, json=body))


def trains(body, line, direction):
    return [
        t["destination"]
        for g in body["groups"]
        if (g["line"], g["direction"], g["source"]) == (line, direction, "realtime")
        for t in g["trains"]
    ]


async def test_seoul_station_also_asks_gtx_name(client, respx_mock):
    answer(respx_mock, "서울", [item("1001", "상행", "광운대", "서울")])
    gtx = answer(respx_mock, "서울역", [item("1032", "상행", "운정중앙", "서울역", no="G1")])
    body = (await client.get(ARRIVALS.format("서울"))).json()
    assert gtx.called
    assert trains(body, "GTX-A", "상행") == ["운정중앙"]
    assert trains(body, "1호선", "상행") == ["광운대"]


async def test_sinchon_gyeongui_uses_own_name(client, respx_mock):
    answer(respx_mock, "신촌", [item("1002", "내선", "성수", "신촌")])
    answer(
        respx_mock,
        "신촌(경의중앙선)",
        [item("1063", "상행", "문산", "신촌(경의중앙선)", no="K1")],
    )
    body = (await client.get(ARRIVALS.format("신촌"))).json()
    assert trains(body, "경의중앙선", "상행") == ["문산"]
    assert trains(body, "2호선", "내선") == ["성수"]


async def test_renamed_stations_ask_the_realtime_name(client, respx_mock):
    # 실시간 도착 API는 세종대왕릉을 "세종왕릉", 올림픽공원 5호선을 "올림픽공원(한국체대)"으로만
    # 안다(2026-12-18 실제 응답). 화면 이름으로 물으면 자료가 없다고 답한다.
    answer(respx_mock, "세종대왕릉", [])
    answer(respx_mock, "세종왕릉", [item("1081", "하행", "여주", "세종왕릉", no="K7")])
    answer(respx_mock, "올림픽공원", [item("1009", "상행", "중앙보훈병원", "올림픽공원", no="N2")])
    answer(
        respx_mock,
        "올림픽공원(한국체대)",
        [item("1005", "하행", "마천", "올림픽공원(한국체대)", no="F1")],
    )
    sejong = (await client.get(ARRIVALS.format("세종대왕릉"))).json()
    olympic = (await client.get(ARRIVALS.format("올림픽공원"))).json()
    assert trains(sejong, "경강선", "하행") == ["여주"]
    assert trains(olympic, "5호선", "하행") == ["마천"]
    assert trains(olympic, "9호선", "상행") == ["중앙보훈병원"]


async def test_mainline_trains_dropped_at_seoul_and_sinchon(client, respx_mock):
    """관리자 안내: 1063의 서울역·신촌에서 덕소·팔당·용문·지평·청량리·용산행은 오지 않는 열차다."""
    answer(
        respx_mock,
        "서울",
        [
            item("1063", "하행", "팔당", "서울", no="K2"),
            item("1063", "하행", "지평", "서울", no="K3"),
            item("1063", "상행", "문산", "서울", no="K4"),
        ],
    )
    answer(respx_mock, "서울역", [])
    body = (await client.get(ARRIVALS.format("서울"))).json()
    assert trains(body, "경의중앙선", "하행") == []
    assert trains(body, "경의중앙선", "상행") == ["문산"]


async def test_rows_of_another_station_dropped(client, respx_mock):
    answer(
        respx_mock,
        "시청",
        [
            item("1001", "하행", "인천", "시청", no="A1"),
            item("1001", "하행", "신창", "김포공항", no="A2"),
        ],
    )
    body = (await client.get(ARRIVALS.format("시청"))).json()
    assert trains(body, "1호선", "하행") == ["인천"]


async def test_trains_ending_here_dropped(client, respx_mock):
    answer(
        respx_mock,
        "서울",
        [
            item("1065", "하행", "서울", "서울", msg="전역 출발", no="B1"),
            item("1065", "상행", "인천공항2터미널", "서울", no="B2"),
        ],
    )
    answer(respx_mock, "서울역", [])
    body = (await client.get(ARRIVALS.format("서울"))).json()
    # 도착 API의 공항철도 방향은 반대다: "상행"으로 온 인천공항행이 실제로는 하행이다.
    assert trains(body, "공항철도", "상행") == []
    assert trains(body, "공항철도", "하행") == ["인천공항2터미널"]


async def test_same_train_twice_shown_once_latest(client, respx_mock):
    answer(
        respx_mock,
        "시청",
        [
            item("1001", "하행", "인천", "시청", msg="전역 출발", no="0145", ago=40),
            item("1001", "하행", "인천", "시청", msg="시청 도착", no="0145", ago=5),
        ],
    )
    body = (await client.get(ARRIVALS.format("시청"))).json()
    group = next(g for g in body["groups"] if (g["line"], g["direction"]) == ("1호선", "하행"))
    assert [t["message"] for t in group["trains"]] == ["시청 도착"]


async def test_sillim_line_trains_are_shown(client, respx_mock):
    # 신림선 실시간은 subwayId 1094로 온다(2026-12-17 확인). 모르는 번호라고 버리면 안 된다.
    answer(respx_mock, "신림", [item("1094", "상행", "샛강", "신림", no="S1")])
    body = (await client.get(ARRIVALS.format("신림"))).json()
    assert trains(body, "신림선", "상행") == ["샛강"]


def measured_with(services, cells: dict, stations: dict) -> None:
    """실측 픽스처에 칸과 역 연결을 더해 서버에 넣는다."""
    from app.services.measured import MeasuredData
    from ml.publish import server_b1, server_b2

    def load(name: str) -> dict:
        return json.loads((FIXTURES_DIR / "measured" / name).read_text(encoding="utf-8"))

    b1 = load("b1_small.json")
    b1["cells"].update(cells)
    b1["stations"].update(stations)
    data = MeasuredData.from_artifacts(server_b1(b1), server_b2(load("b2_small.json")))
    services.measured.replace(data)


def measured_run(secs: int, dest: str) -> dict:
    return {
        "secs": secs,
        "train_no": None,
        "n_days": 3,
        "dest_name": dest,
        "express": 0,
        "first_seen": "2026-11-16",
        "last_seen": "2026-11-18",
        "official": False,
    }


async def test_airport_line_fills_only_the_missing_side(client, respx_mock, services):
    # "하행"으로 온 서울행은 실제로 상행이다. 바로잡지 않으면 상행(실측)과 하행(실시간)이
    # 둘 다 서울행을 보여 준다. 빠진 하행만 실측의 인천공항행으로 채워야 한다.
    measured_with(
        services,
        cells={
            "3|공항철도|0|HD": [measured_run(41_760, "서울")],
            "3|공항철도|1|HD": [measured_run(41_760, "인천공항2터미널")],
        },
        stations={"공항철도|HD": {"station_id": "홍대입구", "name": "홍대입구"}},
    )
    answer(respx_mock, "홍대입구", [item("1065", "하행", "서울", "홍대입구", no="A1")])
    body = (await client.get(ARRIVALS.format("홍대입구"))).json()
    airport = {g["direction"]: g for g in body["groups"] if g["line"] == "공항철도"}
    assert airport["상행"]["source"] == "realtime"
    assert [t["destination"] for t in airport["상행"]["trains"]] == ["서울"]
    assert airport["하행"]["source"] == "measured"
    assert [t["destination"] for t in airport["하행"]["trains"]] == ["인천공항2터미널"]


def toward(subway_id, updn, dest, statn, towards, no, **ids):
    """방면을 정해 준 실시간 행(성수·신도림처럼 한 방향에 방면이 둘인 역)."""
    row = item(subway_id, updn, dest, statn, no=no)
    row["trainLineNm"] = f"{dest}행 - {towards}방면"
    row.update(ids)
    return row


def neighbors(body, towards):
    group = next(g for g in body["groups"] if g["towards"] == towards)
    return group["prevStation"], group["nextStation"]


SEONGSU_ROWS = [
    toward(
        "1002", "내선", "신설동", "성수", "용답", "B1", statnId="1002000211", statnTid="1002002111"
    ),
    toward(
        "1002", "외선", "시청", "성수", "뚝섬", "M1", statnId="1002000211", statnTid="1002000210"
    ),
]
SINDORIM_ROWS = [
    toward("1002", "내선", "까치산", "신도림", "도림천", "B2"),
    toward("1002", "내선", "시청", "신도림", "문래", "M2"),
]


async def test_branch_train_shows_branch_neighbors(client, respx_mock):
    # 성수·신도림에서 출발하는 지선 열차는 본선과 같은 방향 이름을 쓴다. 방향만 보고 이웃 역을
    # 붙이면 다음 역이 본선 역(뚝섬·문래)으로 나온다. 지선 열차는 이 역에서 출발해 이전 역이 없다.
    answer(respx_mock, "성수", SEONGSU_ROWS)
    answer(respx_mock, "신도림", SINDORIM_ROWS)
    seongsu = (await client.get(ARRIVALS.format("성수"))).json()
    sindorim = (await client.get(ARRIVALS.format("신도림"))).json()
    assert neighbors(seongsu, "용답") == (None, "용답")
    assert neighbors(sindorim, "도림천") == (None, "도림천")


async def test_mainline_neighbors_at_branch_stations_unchanged(client, respx_mock):
    # 지선 규칙이 같은 응답의 본선 열차까지 바꾸면 안 된다.
    answer(respx_mock, "성수", SEONGSU_ROWS)
    answer(respx_mock, "신도림", SINDORIM_ROWS)
    seongsu = (await client.get(ARRIVALS.format("성수"))).json()
    sindorim = (await client.get(ARRIVALS.format("신도림"))).json()
    assert neighbors(seongsu, "뚝섬") == ("건대입구", "뚝섬")
    assert neighbors(sindorim, "문래") == ("대림", "문래")


async def test_time_picker_keeps_mainline_neighbors_at_branch_stations(client, respx_mock):
    # 지선 열차의 행이 먼저 와도 본선 묶음이 앞이고, 방면과 이웃 역은 본선 것이어야 한다
    # (2026-12-18 최종 리뷰). 지선 열차는 자기 묶음에만 있다.
    exact = {"barvlDt": "300"}  # 초 단위 열차라야 [시각 선택] 묶음에 들어간다
    answer(respx_mock, "성수", [{**row, **exact} for row in SEONGSU_ROWS])
    answer(respx_mock, "신도림", [{**row, **exact} for row in SINDORIM_ROWS])
    at = {"at": (NOW + timedelta(minutes=2)).isoformat()}
    seongsu = (await client.get(ARRIVALS.format("성수"), params=at)).json()
    sindorim = (await client.get(ARRIVALS.format("신도림"), params=at)).json()

    def group(body, direction):
        return next(
            g for g in body["groups"] if (g["line"], g["direction"]) == ("2호선", direction)
        )

    outer, inner = group(seongsu, "외선"), group(sindorim, "내선")
    assert trains(seongsu, "2호선", "외선") == ["시청", "신설동"]
    assert [t["destination"] for t in outer["trains"]] == ["시청"]
    assert neighbors(seongsu, "용답") == (None, "용답")
    assert (outer["towards"], outer["prevStation"], outer["nextStation"]) == (
        "뚝섬",
        "건대입구",
        "뚝섬",
    )
    assert trains(sindorim, "2호선", "내선") == ["시청", "까치산"]
    assert [t["destination"] for t in inner["trains"]] == ["시청"]
    assert neighbors(sindorim, "도림천") == (None, "도림천")
    assert (inner["towards"], inner["prevStation"], inner["nextStation"]) == (
        "문래",
        "대림",
        "문래",
    )


# 연장 전 종착역이라 연장 구간 쪽 열차의 방면이 그 역 자신으로 온다(2026-12-18 실제 응답).
# 공항철도 응답의 상행은 실제 하행이다.
FORMER_TERMINAL_ROWS = {
    "인천공항1터미널": toward(
        "1065", "상행", "인천공항2터미널", "인천공항1터미널", "인천공항1터미널", "A2"
    ),
    "종합운동장": toward("1009", "상행", "중앙보훈병원", "종합운동장", "종합운동장", "N1"),
}


def heading(body, line, direction):
    group = next(g for g in body["groups"] if (g["line"], g["direction"]) == (line, direction))
    return group["towards"], group["prevStation"], group["nextStation"]


async def test_heading_at_former_terminals_is_the_next_station(client, respx_mock):
    # 묶음 제목이 "인천공항1터미널 방면"처럼 그 역 자신이면 어느 쪽 열차인지 알 수 없다.
    for name, row in FORMER_TERMINAL_ROWS.items():
        answer(respx_mock, name, [row])
    airport = (await client.get(ARRIVALS.format("인천공항1터미널"))).json()
    sports = (await client.get(ARRIVALS.format("종합운동장"))).json()
    assert heading(airport, "공항철도", "하행") == (
        "인천공항2터미널",
        "공항화물청사",
        "인천공항2터미널",
    )
    assert heading(sports, "9호선", "상행") == ("삼전", "봉은사", "삼전")


async def test_waiting_from_a_route_finds_trains_at_former_terminals(client, respx_mock):
    # 경로의 첫 탈 곳은 방면을 다음 정차역 이름으로 보낸다. 묶음의 방면이 그 역 자신이면
    # 방면 거르기에서 빠져 기다리는 화면에 열차가 하나도 나오지 않는다.
    for name, row in FORMER_TERMINAL_ROWS.items():
        answer(respx_mock, name, [row])
    airport = await client.get(
        ARRIVALS.format("인천공항1터미널"),
        params={"line": "공항철도", "towards": "인천공항2터미널"},
    )
    sports = await client.get(
        ARRIVALS.format("종합운동장"), params={"line": "9호선", "towards": "삼전"}
    )
    assert trains(airport.json(), "공항철도", "하행") == ["인천공항2터미널"]
    assert trains(sports.json(), "9호선", "상행") == ["중앙보훈병원"]


async def test_time_picker_heading_at_former_terminals(client, respx_mock):
    exact = {"barvlDt": "300"}  # 초 단위 열차라야 [시각 선택] 묶음에 들어간다
    for name, row in FORMER_TERMINAL_ROWS.items():
        answer(respx_mock, name, [{**row, **exact}])
    at = {"at": (NOW + timedelta(minutes=2)).isoformat()}
    airport = (await client.get(ARRIVALS.format("인천공항1터미널"), params=at)).json()
    sports = (await client.get(ARRIVALS.format("종합운동장"), params=at)).json()
    assert heading(airport, "공항철도", "하행") == (
        "인천공항2터미널",
        "공항화물청사",
        "인천공항2터미널",
    )
    assert heading(sports, "9호선", "상행") == ("삼전", "봉은사", "삼전")


# 6호선 응암 순환(2026-12-18 실제 응답·열차 번호): 실시간 API는 응암을 "응암순환(상선)"으로
# 부른다. 응암의 상행은 새절에서 와서 번호를 바꿔 역촌으로 들어가는 열차이고, 하행("역촌방면")은
# 순환을 돌아 구산에서 와서 새절로 나가는 열차다.
EUNGAM_LOOP_ROWS = {
    "응암순환(상선)": [
        toward("1006", "상행", "응암순환(상선)", "응암순환(상선)", "응암순환(상선)", "6290"),
        toward("1006", "하행", "신내", "응암순환(상선)", "역촌", "6297"),
    ],
    "새절(신사)": [
        toward("1006", "상행", "응암순환(상선)", "새절(신사)", "응암순환(상선)", "6290"),
        toward("1006", "하행", "신내", "새절(신사)", "증산(명지대앞)", "6297"),
    ],
    "구산": [toward("1006", "하행", "신내", "구산", "응암순환(상선)", "6297")],
}


async def test_eungam_loop_headings_follow_the_trains(client, respx_mock):
    # 전에는 응암 하행이 "역촌 방면"(실제로는 새절로 간다), 새절·구산이 "응암순환(상선) 방면"이었고
    # 이전·다음 역이 비거나 틀렸다.
    for name, rows in EUNGAM_LOOP_ROWS.items():
        answer(respx_mock, name, rows)
    eungam = (await client.get(ARRIVALS.format("응암"))).json()
    saejeol = (await client.get(ARRIVALS.format("새절"))).json()
    gusan = (await client.get(ARRIVALS.format("구산"))).json()
    assert heading(eungam, "6호선", "상행") == ("역촌", "새절", "역촌")
    assert heading(eungam, "6호선", "하행") == ("새절(신사)", "구산", "새절")
    assert heading(saejeol, "6호선", "상행") == ("응암", "증산", "응암")
    assert heading(saejeol, "6호선", "하행") == ("증산(명지대앞)", "응암", "증산")
    assert heading(gusan, "6호선", "하행") == ("응암", "연신내", "응암")


async def test_loop_train_coming_round_keeps_its_seconds_at_eungam(client, respx_mock):
    # 응암에서 번호를 바꿔 순환으로 들어가는 열차의 하행 행은 "응암순환(상선) 도착"으로 오지만,
    # 초 단위 값은 순환을 돌아 응암에 다시 올 때까지다(2026-12-18 6299·6305·6307: 720~900초).
    # 그 뒤 새절로 나가므로 "새절 방면" 묶음의 그 시간 뒤 열차가 맞다. 문구로 읽거나 빼지 않는다.
    coming_round = toward("1006", "하행", "봉화산", "응암순환(상선)", "역촌", "6305")
    coming_round.update(
        arvlMsg2="응암순환(상선) 도착", arvlMsg3="응암순환(상선)", arvlCd="1", barvlDt="900"
    )
    answer(respx_mock, "응암순환(상선)", [*EUNGAM_LOOP_ROWS["응암순환(상선)"], coming_round])
    body = (await client.get(ARRIVALS.format("응암"))).json()
    group = next(g for g in body["groups"] if (g["line"], g["direction"]) == ("6호선", "하행"))
    assert group["towards"] == "새절(신사)"
    assert [(t["destination"], t["remainingSec"]) for t in group["trains"]] == [
        ("신내", 180),
        ("봉화산", 890),
    ]


async def test_waiting_on_the_eungam_loop_finds_the_right_trains(client, respx_mock):
    # 경로의 첫 탈 곳은 방면을 다음 정차역 이름으로 보낸다. 전에는 응암에서 역촌 쪽을 기다리면
    # 새절로 나가는 열차가 나왔고, 나머지는 열차가 하나도 나오지 않았다.
    for name, rows in EUNGAM_LOOP_ROWS.items():
        answer(respx_mock, name, rows)

    async def wait(station, towards):
        params = {"line": "6호선", "towards": towards}
        body = (await client.get(ARRIVALS.format(station), params=params)).json()
        return [
            (g["direction"], [t["destination"] for t in g["trains"]])
            for g in body["groups"]
            if g["source"] == "realtime"
        ]

    assert await wait("응암", "역촌") == [("상행", ["응암순환(상선)"])]
    assert await wait("응암", "새절(신사)") == [("하행", ["신내"])]
    assert await wait("새절", "응암") == [("상행", ["응암순환(상선)"])]
    assert await wait("구산", "응암") == [("하행", ["신내"])]


# 7호선 이수의 양옆 역. 이수 쪽 방면이 "총신대입구(이수)"로 온다(2026-12-18 실제 응답).
ISU_NEIGHBOR_ROWS = {
    "내방": [
        toward("1007", "상행", "도봉산", "내방", "고속터미널", "7001"),
        toward("1007", "하행", "석남", "내방", "총신대입구(이수)", "7002"),
    ],
    "남성": [
        toward("1007", "상행", "장암", "남성", "총신대입구(이수)", "7003"),
        toward("1007", "하행", "온수", "남성", "숭실대입구(살피재)", "7004"),
    ],
}


async def test_next_station_towards_isu_is_the_line_7_station(client, respx_mock):
    # 전에는 다음 역이 4호선 총신대입구였다. 방면 글자는 열차 안내와 같은 이름 그대로 둔다.
    for name, rows in ISU_NEIGHBOR_ROWS.items():
        answer(respx_mock, name, rows)
    naebang = (await client.get(ARRIVALS.format("내방"))).json()
    namseong = (await client.get(ARRIVALS.format("남성"))).json()
    assert heading(naebang, "7호선", "하행") == ("총신대입구(이수)", "고속터미널", "이수")
    assert heading(namseong, "7호선", "상행") == ("총신대입구(이수)", "숭실대입구", "이수")


async def test_waiting_towards_isu_finds_the_line_7_trains(client, respx_mock):
    # 경로의 첫 탈 곳은 방면을 다음 정차역 이름("이수")으로 보낸다. 전에는 방면
    # "총신대입구(이수)"를 4호선 역으로 읽어 기다리는 화면에 열차가 하나도 나오지 않았다.
    for name, rows in ISU_NEIGHBOR_ROWS.items():
        answer(respx_mock, name, rows)
    params = {"line": "7호선", "towards": "이수"}
    naebang = (await client.get(ARRIVALS.format("내방"), params=params)).json()
    namseong = (await client.get(ARRIVALS.format("남성"), params=params)).json()
    assert (trains(naebang, "7호선", "하행"), trains(naebang, "7호선", "상행")) == (["석남"], [])
    assert (trains(namseong, "7호선", "상행"), trains(namseong, "7호선", "하행")) == (["장암"], [])


# 급행으로 시작하는 경로(2026-12-19): 첫 탈 곳의 방면은 다음 "정차역"이라 급행이면 옆 역이 아니다.
# 실시간 방면은 급행도 옆 역 이름이다. 그래서 운행표의 정차 순서로 그 역을 지나는 열차를 가린다.
def load_runs(services, line, *runs):
    """(방향, 정차역들, 운행 수)로 운행표를 만들어 넣는다. 시각은 보지 않으므로 0으로 둔다."""
    stations = sorted({s for _, stops, _ in runs for s in stops})
    patterns = [
        {
            "line": line,
            "direction": direction,
            "stops": [stations.index(s) for s in stops],
            "trips": [[str(i), 0, stops[-1], 0, 0, [0, 0] * len(stops)] for i in range(n)],
        }
        for direction, stops, n in runs
    ]
    services.measured.replace_trips(
        TripsData.from_artifact(
            {
                "kind": "trips-server",
                "version": 1,
                "built_on": "2026-11-21",
                "stations": stations,
                "day_types": {"1": patterns},
            }
        )
    )


async def waiting(client, station, line, towards):
    """기다리는 화면이 받는 묶음들: (방향, [행선지들])."""
    params = {"line": line, "towards": towards}
    body = (await client.get(ARRIVALS.format(station), params=params)).json()
    return [(g["direction"], [t["destination"] for t in g["trains"]]) for g in body["groups"]]


LINE_9_RUNS = [
    ("상행", ["여의도", "노량진", "동작", "중앙보훈병원"], 3),
    ("상행", ["여의도", "샛강", "노량진", "노들", "흑석", "동작", "중앙보훈병원"], 5),
    ("하행", ["중앙보훈병원", "동작", "노량진", "여의도", "당산", "김포공항"], 3),
]
YEOUIDO_ROWS = [
    toward("1009", "하행", "김포공항", "여의도", "국회의사당", "9001"),
    {**toward("1009", "상행", "중앙보훈병원", "여의도", "샛강", "9002"), "btrainSttus": "급행"},
]


async def test_waiting_towards_an_express_stop_finds_the_trains(client, respx_mock, services):
    load_runs(services, "9호선", *LINE_9_RUNS)
    answer(respx_mock, "여의도", YEOUIDO_ROWS)
    assert await waiting(client, "여의도", "9호선", "노량진") == [("상행", ["중앙보훈병원"])]


async def test_waiting_towards_an_express_stop_without_trips_stays_empty(client, respx_mock):
    answer(respx_mock, "여의도", YEOUIDO_ROWS)  # 서버가 막 켜져 운행표를 아직 못 받았다
    assert await waiting(client, "여의도", "9호선", "노량진") == []


LINE_1_RUNS = [
    ("하행", ["영등포", "신도림", "구로", "구일", "인천"], 50),
    ("하행", ["영등포", "신도림", "구로", "금천구청", "석수", "안양", "신창"], 50),
    ("하행", ["영등포", "금천구청", "안양", "천안"], 1),
]


async def test_express_wait_skips_the_other_branch(client, respx_mock, services):
    # 앞의 두 대가 다른 지선(인천) 열차여도 뒤에 오는 맞는 열차가 나와야 한다.
    # 광명은 운행표에 없다. 금천구청까지는 같은 길이다.
    load_runs(services, "1호선", *LINE_1_RUNS)
    dests = ["인천", "인천", "신창", "광명"]
    rows = [toward("1001", "하행", d, "영등포", "신도림", f"K{i}") for i, d in enumerate(dests)]
    answer(respx_mock, "영등포", rows)
    assert await waiting(client, "영등포", "1호선", "금천구청") == [("하행", ["신창", "광명"])]


async def test_express_wait_skips_trains_that_end_before_the_stop(client, respx_mock, services):
    # 광명행은 금천구청에서 갈라진다. 구로행은 이미 지난 역으로 가는 행이 잘못 적혀 온 것이다.
    load_runs(services, "1호선", *LINE_1_RUNS)
    dests = ["광명", "구로", "신창"]
    rows = [toward("1001", "하행", d, "금천구청", "석수", f"K{i}") for i, d in enumerate(dests)]
    answer(respx_mock, "금천구청", rows)
    assert await waiting(client, "금천구청", "1호선", "안양") == [("하행", ["신창"])]


async def test_wait_at_gangdong_follows_the_destination(client, respx_mock, services):
    # 강동 하행은 마천행도 "길동방면"으로 온다(2026-12-18 실제 응답).
    load_runs(
        services,
        "5호선",
        ("하행", ["강동", "길동", "상일동", "하남검단산"], 50),
        ("하행", ["강동", "둔촌동", "마천"], 50),
    )
    dests = ["마천", "하남검단산"]
    rows = [toward("1005", "하행", d, "강동", "길동", f"5{i}") for i, d in enumerate(dests)]
    answer(respx_mock, "강동", rows)
    assert await waiting(client, "강동", "5호선", "둔촌동") == [("하행", ["마천"])]
    assert await waiting(client, "강동", "5호선", "상일동") == [("하행", ["하남검단산"])]


async def test_express_wait_ignores_a_broken_run(client, respx_mock, services):
    # 실측 운행 하나가 역 순서를 뒤집어 적었다(경의중앙선 5053). 그 하나로 반대쪽을 믿지 않는다.
    load_runs(
        services,
        "경의중앙선",
        ("상행", ["공덕", "서강대", "홍대입구", "문산"], 50),
        ("하행", ["홍대입구", "서강대", "공덕", "용문"], 50),
        ("하행", ["공덕", "홍대입구", "서강대", "용문"], 1),
    )
    rows = [
        toward("1063", "하행", "용문", "공덕", "효창공원앞", "K1"),
        toward("1063", "상행", "문산", "공덕", "서강대", "K2"),
    ]
    answer(respx_mock, "공덕", rows)
    assert await waiting(client, "공덕", "경의중앙선", "홍대입구") == [("상행", ["문산"])]


async def test_wait_on_the_loop_does_not_show_trains_going_the_long_way(
    client, respx_mock, services
):
    # 2호선 내선도 한 바퀴를 돌면 뚝섬에 가지만, 시청행은 그 전에 끝난다. 외선이 끊겼다고
    # 그 열차를 보이면 안 된다.
    load_runs(
        services,
        "2호선",
        ("내선", ["성수", "건대입구", "시청", "뚝섬", "성수"], 50),
        ("외선", ["성수", "뚝섬", "시청", "건대입구", "성수"], 50),
    )
    answer(respx_mock, "성수", [toward("1002", "내선", "시청", "성수", "건대입구", "2001")])
    assert await waiting(client, "성수", "2호선", "뚝섬") == []


async def test_express_wait_uses_the_measured_timetable(client, respx_mock, services):
    # 실시간이 없는 방향은 실측으로 채운 묶음에서 고른다.
    load_runs(services, "공항철도", ("하행", ["홍대입구", "김포공항", "인천공항2터미널"], 5))
    measured_with(
        services,
        cells={"3|공항철도|1|HD": [measured_run(41_760, "인천공항2터미널")]},
        stations={"공항철도|HD": {"station_id": "홍대입구", "name": "홍대입구"}},
    )
    answer(respx_mock, "홍대입구", [])
    expected = [("하행", ["인천공항2터미널"])]
    assert await waiting(client, "홍대입구", "공항철도", "김포공항") == expected


# ── 성수(2026-12-22): 2호선 본선은 모두 "성수행"으로 온다. 성수에서 번호만 바꾸고 계속 달린다 ──
LOOP_ROWS = [
    toward("1002", "외선", "성수", "성수", "뚝섬", "3363", statnId="1002000211"),
    toward("1002", "내선", "성수", "성수", "건대입구", "8332", statnId="1002000211"),
]


def seongsu_runs(services, clock_minutes):
    """성수를 떠나는 본선 운행(분). 요일은 NOW(일요일)와 같은 3이다."""
    patterns = [
        {
            "line": "2호선",
            "direction": direction,
            "stops": [0, 1, 0],
            "trips": [[f"2{i:03}", 0, "성수", 0, 0, [m * 60, m * 60, m * 60 + 60] * 2]],
        }
        for direction in ("내선", "외선")
        for i, m in enumerate(clock_minutes)
    ]
    services.measured.replace_trips(
        TripsData.from_artifact(
            {
                "kind": "trips-server",
                "version": 1,
                "built_on": "2026-11-21",
                "stations": ["성수", "시청"],
                "day_types": {"3": patterns},
            }
        )
    )


def seongsu_timetable(respx_mock, code="0211", tag=2, branch="신설동"):
    """본선은 3분마다, 지선은 10분마다 떠난다(공식 시간표 모양)."""

    def row(no, minute, dest_code, dest):
        return {
            "TRAIN_NO": no,
            "ARRIVETIME": "00:00:00",
            "LEFTTIME": f"11:{minute:02}:00",
            "ORIGINSTATION": code,
            "DESTSTATION": dest_code,
            "SUBWAYENAME": dest,
            "EXPRESS_YN": "G",
        }

    rows = [row(f"2{m:03}", m, "0211", "성수") for m in range(31, 60, 3)]
    rows += [row(f"1{m:03}", m, "0245", branch) for m in (35, 45, 55)]
    body = {
        "SearchSTNTimeTableByIDService": {
            "list_total_count": len(rows),
            "RESULT": {"CODE": "INFO-000", "MESSAGE": "정상"},
            "row": rows,
        }
    }

    def reply(request):
        if str(request.url).endswith(f"/{code}/3/{tag}/"):
            return httpx.Response(200, json=body)
        return fixture_response("seoul_timetable_nodata.json")

    # no_timetable과 같은 주소라 그 가짜 응답을 덮어쓴다
    respx_mock.get(url__startswith=SEOUL_OPENAPI_BASE).mock(side_effect=reply)


async def test_loop_trains_at_seongsu_are_shown(client, respx_mock):
    answer(respx_mock, "성수", LOOP_ROWS)
    body = (await client.get(ARRIVALS.format("성수"))).json()
    shown = {(g["towards"], g["source"], g["trains"][0]["trainNo"]) for g in body["groups"]}
    assert shown == {("뚝섬", "realtime", "3363"), ("건대입구", "realtime", "8332")}
    assert neighbors(body, "뚝섬") == ("건대입구", "뚝섬")


async def test_other_stations_still_drop_trains_that_end_there(client, respx_mock):
    # 구로·사당에서 정말 끝나는 열차도 그 너머의 방면을 달고 온다. 성수만 다르다.
    answer(respx_mock, "사당", [toward("1004", "하행", "사당", "사당", "남태령", "4001")])
    body = (await client.get(ARRIVALS.format("사당"))).json()
    assert body["groups"] == []


async def test_late_trains_that_end_at_seongsu_are_dropped(client, respx_mock, services):
    # 막차 무렵에는 성수에서 정말 끝난다. 그 시각 앞뒤로 떠나는 본선 운행이 없으면 끝나는 것이다.
    answer(respx_mock, "성수", LOOP_ROWS)
    seongsu_runs(services, [11 * 60 + 20, 11 * 60 + 50])
    assert (await client.get(ARRIVALS.format("성수"))).json()["groups"] == []


async def test_loop_trains_stay_when_a_run_leaves_about_then(client, respx_mock, services):
    answer(respx_mock, "성수", LOOP_ROWS)
    seongsu_runs(services, [11 * 60 + 35])
    body = (await client.get(ARRIVALS.format("성수"))).json()
    assert {g["direction"] for g in body["groups"]} == {"내선", "외선"}


async def test_branch_trains_missing_from_realtime_come_from_the_timetable(client, respx_mock):
    # 신설동행은 실시간에 오지 않는다. 같은 외선의 본선이 실시간에 있어도 따로 채운다.
    answer(respx_mock, "성수", LOOP_ROWS)
    seongsu_timetable(respx_mock)
    body = (await client.get(ARRIVALS.format("성수"))).json()
    (branch,) = [g for g in body["groups"] if g["towards"] == "용답"]
    assert (branch["direction"], branch["source"]) == ("외선", "timetable")
    assert [t["destination"] for t in branch["trains"]] == ["신설동", "신설동"]
    assert (branch["prevStation"], branch["nextStation"]) == (None, "용답")
    assert await waiting(client, "성수", "2호선", "용답") == [("외선", ["신설동", "신설동"])]


async def test_seongsu_timetable_keeps_mainline_and_branch_apart(client, respx_mock):
    # 실시간이 하나도 없을 때: 뚝섬으로 가는 사람에게 신설동행을 보이지 않는다.
    answer(respx_mock, "성수", [])
    seongsu_timetable(respx_mock)
    assert await waiting(client, "성수", "2호선", "뚝섬") == [("외선", ["성수", "성수"])]
    assert await waiting(client, "성수", "2호선", "용답") == [("외선", ["신설동", "신설동"])]


async def test_sindorim_branch_is_filled_too(client, respx_mock):
    answer(respx_mock, "신도림", [toward("1002", "내선", "성수", "신도림", "문래", "2350")])
    seongsu_timetable(respx_mock, code="0234", tag=1, branch="까치산")
    assert await waiting(client, "신도림", "2호선", "도림천") == [("내선", ["까치산", "까치산"])]


async def leaving_at(client, station, minutes):
    at = (NOW + timedelta(minutes=minutes)).isoformat()
    body = (await client.get(ARRIVALS.format(station), params={"at": at})).json()
    return [
        (g["direction"], g["nextStation"], g["source"], [t["destination"] for t in g["trains"]])
        for g in body["groups"]
        if g["line"] == "2호선"
    ]


async def test_chosen_time_keeps_mainline_and_branch_apart(client, respx_mock):
    # 5분 뒤: 본선은 실시간과 시간표가 섞이고, 신설동행은 용답 묶음에만 있다.
    row = toward("1002", "외선", "성수", "성수", "뚝섬", "2375", barvlDt="360")
    answer(respx_mock, "성수", [row])
    seongsu_timetable(respx_mock)
    assert await leaving_at(client, "성수", 5) == [
        ("외선", "뚝섬", "realtime", ["성수"] * 4),
        ("외선", "용답", "timetable", ["신설동"] * 3),
    ]


async def test_chosen_time_without_realtime_keeps_them_apart(client, respx_mock):
    answer(respx_mock, "신도림", [])
    seongsu_timetable(respx_mock, code="0234", tag=1, branch="까치산")
    assert await leaving_at(client, "신도림", 1) == [
        ("내선", "문래", "timetable", ["성수"] * 4),
        ("내선", "도림천", "timetable", ["까치산"] * 3),
    ]


# ── 역에 오기 전에 끝나는 열차(2026-12-18·23 실제 응답): 이 역의 다음 열차로 섞여 온다 ──
def path_runs(services, line, direction, *paths):
    """`paths`(지나는 역 이름들)로 달리는 운행표. 요일은 NOW(일요일)와 같은 3이다."""
    names = list(dict.fromkeys(name for path in paths for name in path))
    patterns = [
        {
            "line": line,
            "direction": direction,
            "stops": [names.index(name) for name in path],
            "trips": [["2001", 0, path[-1], 0, 0, [m * 60 for m in range(2 * len(path))]]],
        }
        for path in paths
    ]
    artifact = {"kind": "trips-server", "version": 1, "built_on": "2026-11-21"}
    artifact |= {"stations": names, "day_types": {"3": patterns}}
    services.measured.replace_trips(TripsData.from_artifact(artifact))


def at(row, current):
    return {**row, "arvlMsg3": current}


async def test_trains_that_end_before_this_station_are_dropped(client, respx_mock, services):
    # 외선 삼성행 8517은 사당에 있었고 성수에 오기 전에 삼성에서 끝난다. 성수의 다음 열차가 아니다.
    path_runs(services, "2호선", "외선", ["성수", "뚝섬", "사당", "삼성", "건대입구", "성수"])
    ends = at(toward("1002", "외선", "삼성", "성수", "뚝섬", "8517"), "사당")
    boardable = at(toward("1002", "외선", "삼성", "뚝섬", "사당", "8525"), "성수")
    answer(respx_mock, "성수", [ends])
    answer(respx_mock, "뚝섬", [boardable])
    assert await waiting(client, "성수", "2호선", "뚝섬") == []
    # 이 역을 지나 삼성까지 가는 열차는 그대로 보인다.
    assert await waiting(client, "뚝섬", "2호선", "사당") == [("외선", ["삼성"])]


async def test_trains_already_at_their_last_stop_are_dropped(client, respx_mock, services):
    # 구로에 닿은 구로행이 의정부에 "[31]번째 전역"으로 온다.
    path_runs(services, "1호선", "상행", ["구로", "용산", "의정부", "소요산"])
    rows = [
        at(toward("1001", "상행", "구로", "의정부", "가능", "1264"), "구로"),
        at(toward("1001", "상행", "소요산", "의정부", "가능", "1266"), "구로"),
    ]
    answer(respx_mock, "의정부", rows)
    assert await waiting(client, "의정부", "1호선", "가능") == [("상행", ["소요산"])]


@pytest.mark.parametrize("current", ["뚝섬", "성수"])
async def test_loop_trains_past_seongsu_stay(client, respx_mock, services, current):
    # 내선 "성수행"은 성수에서 번호만 바꾸고 건대입구로 계속 간다. 운행표에서도 성수를 떠나
    # 한 바퀴 돌아 다시 성수로 온다.
    path_runs(services, "2호선", "내선", ["성수", "건대입구", "시청", "뚝섬", "성수"])
    row = toward("1002", "내선", "성수", "건대입구", "구의", "7496")
    answer(respx_mock, "건대입구", [at(row, current)])
    assert await waiting(client, "건대입구", "2호선", "구의") == [("내선", ["성수"])]


async def test_right_row_shows_when_the_newer_row_ends_too_early(client, respx_mock, services):
    # 0490은 광운대행인데 청량리에 1분 뒤 "동묘앞행"으로도 왔다(12-18). 8분 뒤 회기에 닿았다.
    path_runs(services, "1호선", "상행", ["동묘앞", "청량리", "회기", "광운대"])
    right = at(toward("1001", "상행", "광운대", "청량리", "회기", "0490"), "동묘앞")
    wrong = at(toward("1001", "상행", "동묘앞", "청량리", "회기", "0490"), "동묘앞")
    right["recptnDt"] = (NOW - timedelta(seconds=70)).strftime("%Y-%m-%d %H:%M:%S")
    answer(respx_mock, "청량리", [right, wrong])
    assert await waiting(client, "청량리", "1호선", "회기") == [("상행", ["광운대"])]


async def test_trains_that_branch_off_before_this_station_are_dropped(client, respx_mock, services):
    # 광명행은 금천구청에서 갈라지는데 석수·관악에도 "[3]번째 전역"으로 온다(2026-12-18).
    path_runs(
        services,
        "1호선",
        "하행",
        ["가산디지털단지", "금천구청", "석수", "신창"],
        ["가산디지털단지", "금천구청", "광명"],
    )
    rows = [
        at(toward("1001", "하행", "광명", "석수", "관악", "7035"), "가산디지털단지"),
        at(toward("1001", "하행", "신창", "석수", "관악", "0703"), "가산디지털단지"),
    ]
    answer(respx_mock, "석수", rows)
    assert await waiting(client, "석수", "1호선", "관악") == [("하행", ["신창"])]


async def test_trains_stay_when_runs_do_not_know_this_station(client, respx_mock, services):
    # 경의중앙선 운행표에는 능곡이 없다. 모르는 역에서는 오는 열차로 본다.
    path_runs(services, "경의중앙선", "상행", ["행신", "일산", "문산"])
    row = at(toward("1063", "상행", "문산", "능곡", "대곡", "5136"), "행신")
    answer(respx_mock, "능곡", [row])
    assert await waiting(client, "능곡", "경의중앙선", "대곡") == [("상행", ["문산"])]
