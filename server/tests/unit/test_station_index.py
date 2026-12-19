import sqlite3

import pytest


def test_search_ranks_exact_prefix_contains(sample_index):
    ids = [s.id for s in sample_index.search("서울", 20)]
    assert ids == ["서울", "서울대입구", "서울숲", "강변"]


def test_search_tie_breaks_by_line_count_then_name(sample_index):
    ids = [s.id for s in sample_index.search("입구", 20)]
    assert ids == ["홍대입구", "서울대입구", "총신대입구"]


def test_chosung_search_and_limit(sample_index):
    assert [s.id for s in sample_index.search("ㅎㄷㅇㄱ", 20)] == ["홍대입구"]
    assert len(sample_index.search("ㅅ", 2)) == 2


def test_lines_are_ordered_numbered_first(sample_index):
    assert sample_index.get("홍대입구").lines == ("2호선", "경의중앙선", "공항철도")


@pytest.mark.parametrize(
    "raw, line, expected",
    [
        ("홍대입구역", None, "홍대입구"),
        ("이수", None, "이수"),
        ("총신대입구(이수)", None, "총신대입구"),
        ("동서울터미널", None, "강변"),
        ("서울역", "1호선", "서울"),
        ("양평", "경의중앙선", "양평(경의중앙선)"),
        ("양평", "5호선", "양평"),
        ("양평", None, "양평"),
        # 실시간 API는 4호선 총신대입구와 7호선 이수를 한 이름으로 부른다. 호선이 역을 정한다.
        ("총신대입구(이수)", "4호선", "총신대입구"),
        ("총신대입구(이수)", "7호선", "이수"),
    ],
)
def test_resolve(sample_index, raw, line, expected):
    assert sample_index.resolve(raw, line).id == expected


def test_resolve_unknown_is_none(sample_index):
    assert sample_index.resolve("없는역") is None


@pytest.mark.parametrize(
    "raw, line", [("총신대입구", "7호선"), ("이수", "4호선"), ("양평", "2호선")]
)
def test_resolve_never_answers_with_a_station_of_another_line(sample_index, raw, line):
    # 이름만 같은 다른 노선의 역을 돌려주면 이웃 역과 도착 묶음이 엉뚱한 역으로 이어진다.
    assert sample_index.resolve(raw, line) is None


@pytest.mark.parametrize(
    "station_id, line",
    [
        # 역사마스터는 선로를 적어 이 호선들이 없다. 서울시 역 정보에서 채운다(build_stations).
        ("창동", "1호선"),
        ("까치산", "2호선"),
        ("대곡", "경의중앙선"),
        ("왕십리", "수인분당선"),
        # 두 자료에 모두 없지만 ITX-청춘이 떠나는 역
        ("용산", "경춘선"),
    ],
)
def test_real_resolve_knows_lines_missing_from_the_station_master(real_index, station_id, line):
    assert real_index.resolve(station_id, line).id == station_id


@pytest.mark.parametrize(
    "station_id, lines",
    [
        # 역사마스터는 선로를 적어 이 역들의 호선이 빠져 있었다(모두 27개, 2026-12-19).
        ("창동", ("1호선", "4호선")),
        ("회기", ("1호선", "경의중앙선", "경춘선")),
        ("까치산", ("2호선", "5호선")),
        ("대곡", ("3호선", "GTX-A", "경의중앙선", "서해선")),
        ("청량리", ("1호선", "경의중앙선", "경춘선", "수인분당선")),
        ("오이도", ("4호선", "수인분당선")),
        # ITX-청춘이 떠나는 경춘선은 넣지 않는다(이유는 station_index.EXTRA_STOPS)
        ("용산", ("1호선", "경의중앙선")),
    ],
)
def test_real_lines_are_the_lines_people_ride(real_index, station_id, lines):
    assert real_index.get(station_id).lines == lines


def test_real_lines_cover_the_station_info():
    """서울시 역 정보에 있는 (역, 호선)은 모두 그 역의 호선이다."""
    con = sqlite3.connect("file:data/stations.sqlite?mode=ro", uri=True)
    try:
        missing = con.execute(
            """
            SELECT station_id, line_name FROM station_codes
            EXCEPT SELECT station_id, line_name FROM station_lines
            """
        ).fetchall()
    finally:
        con.close()
    assert missing == []


def test_same_station(sample_index):
    assert sample_index.same_station("서울역", "서울")
    assert not sample_index.same_station("이수", "총신대입구")


def test_same_station_on_a_line(sample_index):
    # 방면 "총신대입구(이수)"는 7호선에서는 이수, 4호선에서는 총신대입구다.
    assert sample_index.same_station("총신대입구(이수)", "이수", "7호선")
    assert not sample_index.same_station("총신대입구(이수)", "이수", "4호선")
    assert sample_index.same_station("총신대입구(이수)", "총신대입구", "4호선")


def test_nearest_within_2km(sample_index):
    station, dist = sample_index.nearest(37.5575, 126.9260)
    assert station.id == "홍대입구" and dist < 200
    assert sample_index.nearest(37.0, 125.0) is None


def test_shares_api_name(sample_index):
    assert sample_index.shares_api_name(sample_index.get("양평"))
    assert not sample_index.shares_api_name(sample_index.get("홍대입구"))


def test_real_data_resolves_names_from_other_sources(real_index):
    """실제 역 데이터(655개): 카카오 경로의 괄호 이름과 실시간 API의 이름이 같은 역으로 풀린다."""
    assert real_index.resolve("경복궁(정부서울청사)").id == "경복궁"
    assert real_index.resolve("서울").id == real_index.resolve("서울역").id == "서울"
    assert "1호선" in real_index.get("수원").lines and "경의중앙선" in real_index.get("옥수").lines
    assert real_index.get("천호").api_name == "천호(풍납토성)"
    assert real_index.resolve("운정").id == "운정" and real_index.get("운정중앙").lines == (
        "GTX-A",
    )


def test_real_api_names_verified_against_the_live_api(real_index):
    """2026-11-12 낮에 실시간 API로 전 역을 조회해 확인한 조회 이름(api-verification.md §2)."""
    assert real_index.get("군자").api_name == "군자(능동)"
    assert real_index.get("남한산성입구").api_name == "남한산성입구(성남법원,검찰청)"
    assert real_index.get("상도").api_name == "상도(중앙대앞)"
    # 스펙의 "대모산"은 조회되지 않았다
    assert real_index.get("대모산입구").api_name == "대모산입구"
    # 7호선 이수와 4호선 총신대입구는 한 이름으로 조회되고 두 호선이 함께 온다.
    shared = "총신대입구(이수)"
    assert real_index.get("이수").api_name == real_index.get("총신대입구").api_name == shared
    assert real_index.shares_api_name(real_index.get("이수"))


@pytest.mark.parametrize(
    "raw, line, expected",
    [
        ("성수종착", "2호선", "성수"),
        ("세종왕릉", "경강선", "세종대왕릉"),
        ("한국항공대", "경의중앙선", "화전"),
        ("시우", "서해선", "원곡"),
        ("4.19 민주묘지", "우이신설선", "4.19민주묘지"),
    ],
)
def test_real_table_resolves_position_api_names(raw, line, expected):
    # 위치 API가 쓰는 이름(2026-11-15 수집에서 잇지 못한 다섯 개)이 실제 역 표에서 이어진다.
    from app.services.station_index import StationIndex

    station = StationIndex.load("data/stations.sqlite").resolve(raw, line)
    assert station is not None and station.id == expected and line in station.lines


@pytest.mark.parametrize(
    "station_id, expected",
    [
        ("세종대왕릉", [("세종왕릉", None)]),
        ("화전", [("한국항공대", None)]),
        ("원곡", [("시우", None)]),
        ("4.19민주묘지", [("4.19 민주묘지", None)]),
        (
            "올림픽공원",
            [
                ("올림픽공원", frozenset({"9호선"})),
                ("올림픽공원(한국체대)", frozenset({"5호선"})),
            ],
        ),
    ],
)
def test_real_realtime_names_of_renamed_stations(real_index, station_id, expected):
    # 실시간 도착 API는 이 이름으로만 답한다(2026-12-18 21:05 실제 응답). 화면 이름으로 물으면
    # 자료가 없다(INFO-200)고 하고, 올림픽공원은 9호선 열차만 준다.
    assert real_index.realtime_queries(real_index.get(station_id)) == expected


def test_real_neighbors_in_each_direction(real_index):
    """역 시트의 이전역·다음역(수동 검토 2026-11-22): 반대 방향의 다음 역이 이전 역."""
    assert real_index.neighbor("시청", "1호선", "상행") == "종각"
    assert real_index.neighbor("시청", "1호선", "하행") == "서울"
    assert real_index.neighbor("시청", "2호선", "내선") == "을지로입구"
    assert real_index.neighbor("시청", "2호선", "모름") is None


def test_real_neighbors_match_the_timetable_side(real_index):
    """도착 API가 반대로 주던 방향을 바로잡은 뒤의 이웃 역(2026-12-18).

    공항철도는 서울 쪽이 상행, 성수지선은 성수 쪽이 내선이다(시간표·위치 API와 같은 쪽).
    """
    n = real_index.neighbor
    assert (n("홍대입구", "공항철도", "상행"), n("홍대입구", "공항철도", "하행")) == (
        "공덕",
        "디지털미디어시티",
    )
    assert (n("용답", "2호선", "내선"), n("용답", "2호선", "외선")) == ("성수", "신답")
    assert n("신설동", "2호선", "내선") == "용두"
    assert (n("신림", "신림선", "상행"), n("신림", "신림선", "하행")) == ("당곡", "서원")
    # 바뀌면 안 되는 것: 2호선 본선과 까치산지선
    assert (n("성수", "2호선", "내선"), n("성수", "2호선", "외선")) == ("건대입구", "뚝섬")
    assert (n("신도림", "2호선", "내선"), n("신도림", "2호선", "외선")) == ("문래", "대림")
    assert n("도림천", "2호선", "외선") == "신도림"


def test_real_neighbors_at_former_terminals(real_index):
    """예전 종착역도 양쪽 이웃 역이 있다(2026-12-18).

    연장된 쪽으로 가는 열차의 방면이 그 역 자신으로 와서 그쪽 이웃이 비어 있었다.
    """
    n = real_index.neighbor
    assert (n("인천공항1터미널", "공항철도", "상행"), n("인천공항1터미널", "공항철도", "하행")) == (
        "공항화물청사",
        "인천공항2터미널",
    )
    assert (n("종합운동장", "9호선", "상행"), n("종합운동장", "9호선", "하행")) == (
        "삼전",
        "봉은사",
    )


@pytest.mark.parametrize(
    "station_id, line, up, down",
    [
        # 실시간 조회 이름을 바로잡은 뒤 다시 모아 채운 역(2026-12-18 21시대)
        ("세종대왕릉", "경강선", "부발", "여주"),
        ("화전", "경의중앙선", "강매", "수색"),
        ("원곡", "서해선", "초지", "원시"),
        ("4.19민주묘지", "우이신설선", "가오리", "솔밭공원"),
        ("올림픽공원", "5호선", "둔촌동", "방이"),
    ],
)
def test_real_neighbors_after_recollecting(real_index, station_id, line, up, down):
    n = real_index.neighbor
    assert (n(station_id, line, "상행"), n(station_id, line, "하행")) == (up, down)


@pytest.mark.parametrize(
    "station_id, line, up, down",
    [
        # 역사마스터에 없던 27개 호선의 이웃 역(2026-12-19 낮에 다시 모음). 노선 끝의 바깥쪽은 None.
        ("창동", "1호선", "방학", "녹천"),
        ("회기", "1호선", "외대앞", "청량리"),
        ("용산", "경의중앙선", "효창공원앞", "이촌"),
        ("대곡", "경의중앙선", "곡산", "능곡"),
        ("청량리", "경춘선", None, "회기"),
        ("회기", "경춘선", "청량리", "중랑"),
        ("중랑", "경춘선", "회기", "상봉"),
        ("상봉", "경춘선", "중랑", "망우"),
        ("망우", "경춘선", "상봉", "신내"),
        ("일산", "서해선", None, "풍산"),
        ("대곡", "서해선", "곡산", "능곡"),
        ("능곡", "서해선", "대곡", "김포공항"),
        ("청량리", "수인분당선", None, "왕십리"),
        ("왕십리", "수인분당선", "청량리", "서울숲"),
        ("한대앞", "수인분당선", "사리", "중앙"),
        ("중앙", "수인분당선", "한대앞", "고잔"),
        ("고잔", "수인분당선", "중앙", "초지"),
        ("초지", "수인분당선", "고잔", "안산"),
        ("안산", "수인분당선", "초지", "신길온천"),
        ("신길온천", "수인분당선", "안산", "정왕"),
        ("정왕", "수인분당선", "신길온천", "오이도"),
        ("오이도", "수인분당선", "정왕", "달월"),
    ],
)
def test_real_neighbors_on_lines_missing_from_the_master(real_index, station_id, line, up, down):
    n = real_index.neighbor
    assert (n(station_id, line, "상행"), n(station_id, line, "하행")) == (up, down)


@pytest.mark.parametrize(
    "station_id, before, after",
    [("곡산", "대곡", "백마"), ("백마", "곡산", "풍산"), ("풍산", "백마", "일산")],
)
def test_real_seohae_line_north_of_daegok(real_index, station_id, before, after):
    """실시간 API는 서해선 곡산·백마·풍산에 상행 열차만 준다(2026-12-19에 99분 동안 확인).

    하행 이웃은 모으지 못했지만, 화면에 나오는 상행의 이전·다음 역은 모두 안다.
    """
    assert real_index.previous(station_id, "서해선", "상행") == before
    assert real_index.neighbor(station_id, "서해선", "상행") == after


def test_real_neighbor_at_the_kkachisan_end(real_index):
    """2호선 까치산(신정지선 끝)은 신정네거리 쪽만 있다. 그쪽이 외선이다.

    방향을 알아야 까치산에서 2호선을 처음 타는 경로가 시간표 열차를 찾는다.
    """
    n = real_index.neighbor
    assert (n("까치산", "2호선", "내선"), n("까치산", "2호선", "외선")) == (None, "신정네거리")
    assert real_index.direction("까치산", "2호선", "신정네거리") == "외선"


def test_real_neighbors_at_line_specific_names_and_a_terminal(real_index):
    # 노선 전용 이름으로만 오는 서울역 GTX-A·신촌 경의중앙선, 출발 열차가 보인 끝 역 신창
    assert real_index.neighbor("서울", "GTX-A", "상행") == "연신내"
    assert real_index.neighbor("신촌", "경의중앙선", "하행") == "서울"
    assert real_index.neighbor("신창", "1호선", "상행") == "온양온천"


def test_real_neighbors_are_stations_of_the_same_line():
    """이웃 역 표의 역과 다음 역은 모두 그 호선의 역이다(서울시 역 정보 기준).

    전에는 7호선 내방·남성의 다음 역이 4호선 총신대입구였다(2026-12-18).
    """
    con = sqlite3.connect("file:data/stations.sqlite?mode=ro", uri=True)
    try:
        wrong = con.execute(
            """
            SELECT station_id, line_name, direction, next_id FROM station_directions
            WHERE (station_id, line_name) NOT IN (SELECT station_id, line_name FROM station_codes)
               OR (next_id, line_name) NOT IN (SELECT station_id, line_name FROM station_codes)
            """
        ).fetchall()
    finally:
        con.close()
    assert wrong == []


@pytest.mark.parametrize(
    "station_id, line, direction, expected",
    [
        ("내방", "7호선", "하행", "이수"),
        ("남성", "7호선", "상행", "이수"),
        # 같은 이름의 4호선 쪽은 그대로 총신대입구다
        ("동작", "4호선", "하행", "총신대입구"),
        ("사당", "4호선", "상행", "총신대입구"),
        # 다음 역의 이 호선이 역사마스터에만 없는 줄. 처음부터 맞았으니 사라지면 안 된다.
        ("녹천", "1호선", "상행", "창동"),
        ("방학", "1호선", "하행", "창동"),
        ("외대앞", "1호선", "하행", "회기"),
        ("청량리", "1호선", "상행", "회기"),
        ("신정네거리", "2호선", "내선", "까치산"),
        ("곡산", "경의중앙선", "하행", "대곡"),
        ("능곡", "경의중앙선", "상행", "대곡"),
        ("이촌", "경의중앙선", "상행", "용산"),
        ("효창공원앞", "경의중앙선", "하행", "용산"),
        ("신내", "경춘선", "상행", "망우"),
        ("김포공항", "서해선", "상행", "능곡"),
        ("달월", "수인분당선", "상행", "오이도"),
        ("사리", "수인분당선", "하행", "한대앞"),
        ("서울숲", "수인분당선", "상행", "왕십리"),
    ],
)
def test_real_neighbors_where_names_or_lines_are_shared(
    real_index, station_id, line, direction, expected
):
    assert real_index.neighbor(station_id, line, direction) == expected


def test_eungam_realtime_name_resolves_only_as_a_heading(real_index):
    # 실시간 API는 응암을 "응암순환(상선)"으로 부른다(새절 상행·구산 하행의 방면, 2026-12-18).
    # 행선으로는 바꾸지 않는다: 순환으로 들어가는 상행 열차의 행선도 이 이름인데, 응암에서
    # 끝나지 않고 번호를 바꿔 역촌으로 간다(바꾸면 "이 역에서 끝나는 열차"로 빠진다).
    assert real_index.resolve_towards("응암순환(상선)", "6호선").id == "응암"
    assert real_index.resolve("응암순환(상선)") is None
    assert real_index.resolve_towards("증산(명지대앞)", "6호선").id == "증산"


def test_real_neighbors_on_the_eungam_loop(real_index):
    """6호선 응암 순환(응암 → 역촌 → … → 구산 → 응암, 한 방향)의 이웃 역(2026-12-18).

    새절에서 온 열차는 응암에서 번호를 바꿔 역촌으로 들어가고(공식 시간표도 이 출발을 응암
    상행에 둔다), 구산에서 돌아 나온 열차는 응암에서 새절로 간다(열차 번호·위치로 확인).
    """
    n = real_index.neighbor
    assert (n("응암", "6호선", "상행"), n("응암", "6호선", "하행")) == ("역촌", "새절")
    assert (n("새절", "6호선", "상행"), n("구산", "6호선", "하행")) == ("응암", "응암")
    assert real_index.direction("응암", "6호선", "역촌") == "상행"
    assert real_index.direction("구산", "6호선", "응암") == "하행"


def test_previous_station_on_the_eungam_loop(real_index):
    # 한 방향 순환에는 반대 방향이 없다. 같은 방향으로 이 역에 닿는 역이 이전 역이다.
    p = real_index.previous
    assert (p("응암", "6호선", "상행"), p("응암", "6호선", "하행")) == ("새절", "구산")
    loop = [p(s, "6호선", "하행") for s in ("불광", "독바위", "연신내", "구산")]
    assert loop == ["역촌", "불광", "독바위", "연신내"]
    assert p("새절", "6호선", "하행") == "응암"
    # 바뀌면 안 되는 것: 양방향 노선, 지선이 갈리는 역(같은 방향으로 닿는 역이 둘)
    assert p("종합운동장", "9호선", "상행") == "봉은사"
    assert (p("신도림", "2호선", "내선"), p("신도림", "2호선", "외선")) == ("대림", "문래")
