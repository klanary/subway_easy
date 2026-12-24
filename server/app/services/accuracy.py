"""VM이 밤마다 채점한 정확도(ml/accuracy.py)를 노선별 비율로 모은다. 외부 호출 없는 순수 모듈."""

from datetime import date

from app.models.schemas import AccuracyResponse, AccuracyRow

KIND, VERSION = "accuracy", 1
_COUNTS = ("n", "unknown", "within60", "within180", "late300")


def _row(line: str | None, counts: list[dict]) -> AccuracyRow | None:
    total = {name: sum(c[name] for c in counts) for name in _COUNTS}
    n = total["n"]
    if n == 0:
        return None
    return AccuracyRow(
        line=line,
        asked=n,
        unknown=total["unknown"],
        within1m=round(total["within60"] / n, 3),
        within3m=round(total["within180"] / n, 3),
        late5m=round(total["late300"] / n, 3),
    )


def summarize(data: dict) -> AccuracyResponse:
    """날마다의 건수를 더해 비율을 낸다. 형식이 다르면 ValueError."""
    if data.get("kind") != KIND or data.get("version") != VERSION:
        raise ValueError("정확도 형식이 다릅니다")
    days = data["days"]
    names = sorted({line for d in days for line in d["lines"]})
    rows = [_row(line, [d["lines"][line] for d in days if line in d["lines"]]) for line in names]
    return AccuracyResponse(
        days=len(days),
        date_from=date.fromisoformat(days[0]["date"]) if days else None,
        date_to=date.fromisoformat(days[-1]["date"]) if days else None,
        total=_row(None, [c for d in days for c in d["lines"].values()]),
        lines=[r for r in rows if r is not None],
    )
