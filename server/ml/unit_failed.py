"""systemd가 실패로 본 작업을 Discord로 알린다(`subway-alert@.service`, 각 유닛의 `OnFailure=`).

작업은 실패를 스스로 알리지만(`alerts.run_with_alert`), 메모리 한도로 강제 종료되거나 시작도 못 하면
알릴 수 없다. 그때 systemd가 이 모듈을 부른다. 작업이 이미 알린 실행이면 다시 알리지 않는다.
"""

import logging
import os
import sys
import time
from collections.abc import Mapping
from pathlib import Path

from app.core.logging import quiet_http_loggers
from ml import alerts
from ml.alerts import notifier_from_env

logger = logging.getLogger("ml.unit_failed")

REPEAT_SEC = 6 * 3600  # 10분마다 도는 작업이 계속 실패해도 이만큼에 한 번만 알린다

# systemd의 SERVICE_RESULT → 쉬운 말
REASONS = {
    "oom-kill": "메모리가 모자라 강제로 꺼졌습니다",
    "timeout": "시간 안에 끝나지 않아 꺼졌습니다",
    "signal": "강제로 꺼졌습니다",
    "core-dump": "강제로 꺼졌습니다",
}


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def _last_sent(path: Path) -> float:
    try:
        return float(_read(path))
    except ValueError:
        return 0.0


def run(
    unit: str,
    told_dir: Path,
    environ: Mapping[str, str],
    *,
    env_file: str | None,
    now: float,
) -> int:
    invocation = environ.get("MONITOR_INVOCATION_ID", "")
    if invocation and _read(told_dir / unit) == invocation:
        logger.info("%s: 작업이 이미 알린 실패", unit)
        return 0
    sent_at = told_dir / f"{unit}.sent"
    if now - _last_sent(sent_at) < REPEAT_SEC:
        logger.info("%s: 얼마 전에 알려 건너뜀", unit)
        return 0
    notify = notifier_from_env(env_file, environ)
    if notify is None:
        logger.warning("%s 실패. 웹훅이 없어 알리지 못함", unit)
        return 0
    result = environ.get("MONITOR_SERVICE_RESULT", "")
    notify(
        f"⚠️ 지금출발 {unit}: {REASONS.get(result, '실패했습니다')}({result or '이유 모름'})."
        f" VM에서 `journalctl -u {unit} -n 50`으로 확인하세요."
    )
    told_dir.mkdir(parents=True, exist_ok=True)
    sent_at.write_text(str(now), encoding="utf-8")
    return 0


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    quiet_http_loggers()
    if len(argv) != 1:
        print("쓰는 법: python -m ml.unit_failed <유닛 이름>", file=sys.stderr)
        return 2
    return run(argv[0], alerts.TOLD_DIR, os.environ, env_file=".env", now=time.time())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
