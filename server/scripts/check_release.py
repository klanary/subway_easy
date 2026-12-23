"""VM이 매일 올리는 결과물이 제때 올라왔는지 본다. GitHub Actions가 매일 아침 돌린다.

VM이 통째로 멈추면 VM 안의 알림도 함께 멈추므로 밖에서 본다. 늦었으면 종료 코드 1로 끝나고,
GitHub가 실패한 작업을 메일로 알린다. 표준 라이브러리와 app.core.clock만 쓴다.
"""

import json
import sys
import urllib.request
from datetime import datetime, timedelta

from app.core.clock import KST

URL = "https://github.com/klanary/subway_easy/releases/download/measured-timetable/manifest.json"
MAX_AGE = timedelta(hours=26)  # 매일 03:30에 올린다. 작업이 길어지거나 검사가 늦게 도는 만큼 더한다


def problem(manifest: object, now: datetime) -> str | None:
    """문제가 있으면 그 설명, 없으면 None."""
    built = manifest.get("built_at") if isinstance(manifest, dict) else None
    try:
        at = datetime.fromisoformat(built)
        age = now - at
    except (TypeError, ValueError):
        return f"manifest.json의 built_at을 읽을 수 없습니다: {built!r}"
    if age <= MAX_AGE:
        return None
    return (
        f"VM이 {at.astimezone(KST):%Y-%m-%d %H:%M} 뒤로 결과물을 올리지 않았습니다"
        f"({age.total_seconds() / 3600:.0f}시간 전). VM이 켜져 있는지 봅니다."
    )


def main() -> int:
    with urllib.request.urlopen(URL, timeout=60) as response:
        manifest = json.load(response)
    said = problem(manifest, datetime.now(KST))
    print(said or f"정상: {manifest['built_at']}에 올라왔습니다.")
    return 1 if said else 0


if __name__ == "__main__":
    sys.exit(main())
