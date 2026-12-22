"""배포 서버를 깨워 둔다. VM 타이머가 10분마다 한 번 돌린다.

Render 무료 서버는 15분 동안 요청이 없으면 잠든다. 깨어나는 데 1분 가까이 걸리고, 그동안
Render 앞단이 브라우저가 아닌 요청을 429로 막기도 한다(2026-12-22). 앱은 그 화면을 지나갈 수
없으므로 잠들지 않게 한다.

막히면 1분 간격으로 몇 번만 더 묻는다. 막힘을 피해 가려고 하지 않고 횟수만 적어 둔다.
세는 법: `journalctl -u subway-server-keepalive | grep "응답 없음"`
"""

import logging
import sys
import time
from collections.abc import Callable

import httpx

from app.core.logging import quiet_http_loggers

logger = logging.getLogger("ml.keepalive")

URL = "https://jigeumchulbal-server.onrender.com/health"
TIMEOUT_SEC = 70.0  # 잠들었다면 깨어날 때까지 기다린다
ATTEMPTS = 4
WAIT_SEC = 60.0


def _is_ours(response: httpx.Response) -> bool:
    """우리 서버의 답인가. 앞단의 "깨우는 중" 화면은 200으로 와도 HTML이다."""
    if response.status_code != 200:
        return False
    try:
        return response.json().get("status") == "ok"
    except (ValueError, AttributeError):
        return False


def ping(http: httpx.Client, url: str, *, sleep: Callable[[float], None] = time.sleep) -> bool:
    for attempt in range(1, ATTEMPTS + 1):
        if attempt > 1:
            sleep(WAIT_SEC)
        started = time.monotonic()
        try:
            response = http.get(url)
        except httpx.HTTPError as e:
            what = type(e).__name__
        else:
            if _is_ours(response):
                logger.info("서버 깨어 있음(%d번째, %.1f초)", attempt, time.monotonic() - started)
                return True
            what = f"{response.status_code} {response.headers.get('cf-mitigated', '')}".strip()
        logger.warning("응답 없음(%d번째): %s", attempt, what)
    return False


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    quiet_http_loggers()
    with httpx.Client(timeout=TIMEOUT_SEC) as http:
        return 0 if ping(http, URL) else 1


if __name__ == "__main__":
    sys.exit(main())
