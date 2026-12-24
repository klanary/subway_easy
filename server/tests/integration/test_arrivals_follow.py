"""도착 조회에 고른 열차를 실어 물으면 그 열차가 언제 오는지 답한다."""

import pytest

from tests.position_helpers import answer_arrivals, arrival

URL = "/v1/stations/시청/arrivals"
ASK = {
    "line": "1호선",
    "towards": "종각",
    "trainNo": "K105",
    "departsAt": "2026-11-03T08:10:00+09:00",
}


def live(sec, no):
    return arrival(barvl=str(sec), msg=f"{sec // 60}분 후", no=no)


async def test_followed_train_is_found_beyond_the_two_shown(client, respx_mock):
    answer_arrivals(respx_mock, [live(125, "0101"), live(305, "0103"), live(665, "0105")])
    body = (await client.get(URL, params=ASK)).json()
    assert [t["trainNo"] for t in body["groups"][0]["trains"]] == ["0101", "0103"]
    assert body["chosen"] == {
        "state": "live", "remainingSec": 660, "destination": "광운대", "liveNo": "0105",
    }  # fmt: skip


async def test_unseen_train_is_scheduled(client, respx_mock):
    answer_arrivals(respx_mock, [live(125, "0101")])
    body = (await client.get(URL, params=ASK)).json()
    assert body["chosen"]["state"] == "scheduled" and body["chosen"]["remainingSec"] is None


async def test_without_a_chosen_train_there_is_no_answer(client, respx_mock):
    answer_arrivals(respx_mock, [live(125, "0101")])
    body = (await client.get(URL, params={"line": "1호선", "towards": "종각"})).json()
    assert body["chosen"] is None


@pytest.mark.parametrize("bad", [{"departsAt": "어제"}, {"expectedAt": "어제"}])
async def test_bad_times_are_rejected(client, bad):
    assert (await client.get(URL, params=ASK | bad)).status_code == 400
