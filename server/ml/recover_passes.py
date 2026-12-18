"""신분당선의 지난 기록을 원본 응답에서 다시 만든다(설계 2026-12-18 6.6, 한 번 쓰는 명령).

    python -m ml.recover_passes --source ml_data/collector.sqlite \\
        --source /tmp/collector-20261211.sqlite

원본이 남은 날마다 정상 응답이 가장 많은 수집 DB에서 그 날의 신분당선 출발과 수집 횟수를
다시 뽑는다. 원본이 없는 날의 신분당선 기록(첫 운행만 담긴 예전 기록)은 지운다. 새 기록과
섞이면 여러 날을 묶는 방식이 틀어진다. 빠진 기록으로 내린 예전 변경 판단도 지운다.
다른 노선의 기록과 판단은 건드리지 않고, 수집 DB는 읽기만 한다. 오늘(`--day`)은 아직
수집 중이라 넣지 않는다. 밤 작업(01:00~04:00)과 겹치지 않게 낮에 돌린다.
"""

import argparse
import sys
from collections import Counter
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

from app.core.clock import KST
from ml.changes import ChangeState, CorruptState
from ml.dataset import service_dates
from ml.passes import PASS_LINES, raw_rows
from ml.points import PointStore

_STATUS_NAMES = (("confirmed", "확정"), ("cleared", "해제"), ("suspect", "의심"))


def best_sources(sources: Sequence[Path], line: str, *, before: date) -> dict[date, Path]:
    """`before` 전 운행일마다 그 호선의 정상 응답이 가장 많은 수집 DB. 같으면 앞의 것."""
    best: dict[date, tuple[int, Path]] = {}
    for source in sources:
        for day in service_dates(source, date_from=date.min, date_to=before - timedelta(days=1)):
            n = raw_rows(source, line, day)
            if n > best.get(day, (0, source))[0]:
                best[day] = (n, source)
    return {day: source for day, (_, source) in sorted(best.items())}


def forget(state: ChangeState, line: str) -> Counter[str]:
    """그 호선의 변경 판단(기록·후보·판단한 날·평소 지연)을 지운다. 지운 기록 수(상태별)."""
    removed = Counter(record.status for record in state.records if record.scope[1] == line)
    state.records = [r for r in state.records if r.scope[1] != line]
    state.candidates = [c for c in state.candidates if c.scope[1] != line]
    state.checked = {k: v for k, v in state.checked.items() if k.rsplit("|", 1)[0] != line}
    state.delays = {k: v for k, v in state.delays.items() if k.rsplit("|", 1)[0] != line}
    return removed


def _stored_dates(store: PointStore, line: str) -> set[date]:
    # n=-1: SQLite의 LIMIT -1은 개수 제한이 없다.
    return {d for day_type in (1, 2, 3) for d in store.dates(line, day_type, upto=date.max, n=-1)}


def recover(sources: Sequence[Path], points_path: Path, state_path: Path, *, today: date) -> int:
    """종료 코드: 0 되살림, 2 시작할 수 없음(아무것도 바꾸지 않음)."""
    missing = [str(source) for source in sources if not source.is_file()]
    if missing:
        print(f"수집 DB가 없습니다: {', '.join(missing)}", file=sys.stderr)
        return 2
    try:
        state = ChangeState.load(state_path)
    except CorruptState as e:
        print(f"상태 파일을 읽을 수 없어 멈춥니다(덮어쓰지 않음): {e}", file=sys.stderr)
        return 2
    plans = {line: best_sources(sources, line, before=today) for line in sorted(PASS_LINES)}
    plans = {line: plan for line, plan in plans.items() if plan}
    if not plans:
        print(f"{today.isoformat()} 전에 원본이 남은 날이 없어 바꾸지 않습니다.", file=sys.stderr)
        return 2
    before = state.to_json()
    report: list[str] = []
    store = PointStore(points_path)
    try:
        for line, plan in plans.items():
            stale = _stored_dates(store, line) - set(plan)
            added = sum(store.extract_day(src, day, lines=[line]) for day, src in plan.items())
            removed = store.keep_only(line, set(plan))
            judged = forget(state, line)
            days = sorted(plan)
            statuses = "·".join(f"{name} {judged[status]}" for status, name in _STATUS_NAMES)
            report.append(
                f"{line}: 되살린 날 {len(days)}일({days[0].isoformat()}~{days[-1].isoformat()})"
                f" 출발 {added}개, 지운 날 {len(stale)}일(출발 {removed}개),"
                f" 지운 판단 {sum(judged.values())}개({statuses})"
            )
    finally:
        store.close()
    if state.to_json() != before:
        state.save(state_path)
    print("\n".join(report))
    return 0


def main(argv: list[str] | None = None, *, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description="신분당선 지난 기록을 원본 응답에서 되살리기")
    parser.add_argument(
        "--source", action="append", required=True, help="수집 DB(푼 백업이면 되풀이해 준다)"
    )
    parser.add_argument("--points", default="ml_data/points.sqlite")
    parser.add_argument("--state", default="ml_data/change_state.json")
    parser.add_argument("--day", default="", help="오늘 날짜 대신 쓸 날짜(YYYY-MM-DD)")
    args = parser.parse_args(argv)
    when = (now or datetime.now(KST)).astimezone(KST)
    today = date.fromisoformat(args.day) if args.day else when.date()
    return recover([Path(s) for s in args.source], Path(args.points), Path(args.state), today=today)


if __name__ == "__main__":
    raise SystemExit(main())
