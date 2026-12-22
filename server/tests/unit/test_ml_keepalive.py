"""배포 서버를 깨워 두는 작업(Render 무료 서버는 15분 동안 요청이 없으면 잠든다)."""

import httpx

from ml.keepalive import ATTEMPTS, WAIT_SEC, ping

URL = "https://server.test/health"


def run(*replies):
    """응답(또는 예외)을 차례로 주고 (성공했나, 쉰 시간들, 부른 횟수)를 돌려준다."""
    left, waits, calls = list(replies), [], []

    def handler(request):
        calls.append(str(request.url))
        reply = left.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        ok = ping(http, URL, sleep=waits.append)
    return ok, waits, len(calls)


def alive():
    return httpx.Response(200, json={"status": "ok"})


def challenge():
    return httpx.Response(429, headers={"cf-mitigated": "challenge"}, html="Just a moment...")


def test_one_answer_is_enough():
    assert run(alive()) == (True, [], 1)


def test_asks_again_when_the_front_blocks_the_request(caplog):
    caplog.set_level("INFO", logger="ml.keepalive")
    assert run(challenge(), httpx.ConnectTimeout("늦음"), alive()) == (True, [WAIT_SEC] * 2, 3)
    # 얼마나 자주 막히는지 나중에 셀 수 있게 적는다
    assert "429" in caplog.text and "challenge" in caplog.text and "ConnectTimeout" in caplog.text


def test_gives_up_after_a_few_tries():
    ok, waits, calls = run(*[challenge() for _ in range(ATTEMPTS)])
    assert (ok, len(waits), calls) == (False, ATTEMPTS - 1, ATTEMPTS)


def test_a_page_that_is_not_ours_is_not_alive():
    page = httpx.Response(200, html="<html>SERVICE WAKING UP</html>")
    assert run(page, alive()) == (True, [WAIT_SEC], 2)
